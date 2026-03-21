"""
collector.py — Per-Listing Data Recorder

Spawned as a daemon thread by detector.py for each new listing.
Will NOT be spawned directly — called via detector.py's dispatcher.

What it does:
  1. Waits for the first real trade on the new symbol (price > 0)
  2. Records first_trade_price and launch_time
  3. Snapshots price at +10s, +30s, +60s, +5m from first trade
  4. Tracks peak_price and time_to_peak over first 10 minutes
  5. Runs liquidity_validator in a parallel sub-thread at t+0/2/5s
  6. Fetches volume_5m from kline data
  7. Logs the complete row to data/listings.csv
  8. Populates trade_logger.py with a paper-trade row

CLI test mode:
    python collector.py --symbol BTCUSDT --test
    (Fetches live snapshots for BTC, prints preview, does NOT write CSV)
"""

from __future__ import annotations

import argparse
import csv
import logging
import os
import threading
import time
from datetime import datetime
from typing import Optional, Tuple, Dict

import requests

import config
import liquidity_validator
import trade_logger
from notifier import notify_snapshot, notify_peak, notify_error, notify_info

log = logging.getLogger("collector")

# Thread lock for listings CSV
_csv_lock = threading.Lock()

LISTINGS_COLUMNS = [
    "timestamp_detected",
    "token",
    "pair",
    "launch_time",
    "source",
    "first_trade_price",
    "price_after_10s",
    "price_after_30s",
    "price_after_60s",
    "price_after_5m",
    "peak_price",
    "time_to_peak_s",
    "pump_pct",
    "volume_5m_usdt",
    "bid_depth_t0_usd",
    "bid_depth_t2_usd",
    "bid_depth_t5_usd",
    "pull_ratio",
    "liquidity_real",
    "orderbook_liquidity_usd",
]


# ─────────────────────────────────────────────
# MEXC API HELPERS
# ─────────────────────────────────────────────

def _get_price(symbol: str) -> Optional[float]:
    """Fetch current best price for symbol. Returns None on error / no trades yet."""
    try:
        resp = requests.get(
            f"{config.BASE_URL}/api/v3/ticker/price",
            params={"symbol": symbol},
            headers=config.HTTP_HEADERS,
            timeout=config.REQUEST_TIMEOUT_S,
        )
        resp.raise_for_status()
        data = resp.json()
        price_str = data.get("price", "0")
        price = float(price_str)
        return price if price > 0 else None
    except Exception:
        return None


def _get_klines(symbol: str, interval: str = "1m", limit: int = 10) -> list:
    """
    Fetch kline (OHLCV) data.
    Returns list of [open_time, open, high, low, close, volume, ...]
    """
    try:
        resp = requests.get(
            f"{config.BASE_URL}/api/v3/klines",
            params={"symbol": symbol, "interval": interval, "limit": limit},
            headers=config.HTTP_HEADERS,
            timeout=config.REQUEST_TIMEOUT_S,
        )
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        log.warning("klines fetch failed for %s: %s", symbol, exc)
        return []


def _get_depth_usd(symbol: str) -> float:
    """Bid-side depth in USD (top ORDER_BOOK_DEPTH levels)."""
    try:
        resp = requests.get(
            f"{config.BASE_URL}/api/v3/depth",
            params={"symbol": symbol, "limit": config.ORDER_BOOK_DEPTH},
            headers=config.HTTP_HEADERS,
            timeout=config.REQUEST_TIMEOUT_S,
        )
        resp.raise_for_status()
        bids = resp.json().get("bids", [])
        return sum(float(p) * float(q) for p, q in bids)
    except Exception:
        return 0.0


def _wait_for_first_trade(symbol: str) -> Tuple[Optional[float], float]:
    """
    Poll price endpoint until we get a non-zero price (= first trade happened).
    Returns (first_price, first_trade_timestamp).
    Returns (None, 0.0) if timeout.
    """
    deadline = time.time() + config.FIRST_TRADE_TIMEOUT_S
    poll_interval = 0.2   # 200ms between price polls for speed

    while time.time() < deadline:
        price = _get_price(symbol)
        if price is not None:
            ts = time.time()
            log.info("FIRST_TRADE | %s price=%.8f", symbol, price)
            return price, ts
        time.sleep(poll_interval)

    log.warning("FIRST_TRADE_TIMEOUT | %s — no trade after %ds", symbol, config.FIRST_TRADE_TIMEOUT_S)
    return None, 0.0


def _snapshot_at_offset(symbol: str, first_trade_ts: float, offset_s: int) -> Optional[float]:
    """
    Wait until `offset_s` seconds have elapsed since first trade, then fetch price.
    """
    now = time.time()
    wait = (first_trade_ts + offset_s) - now
    if wait > 0:
        time.sleep(wait)
    price = _get_price(symbol)
    if price:
        notify_snapshot(symbol, offset_s, price)
    return price


def _compute_volume_30m(symbol: str) -> float:
    """
    Check for a volume breakout ($10k+) in ANY of the first 30 minutes.
    Returns the peak 1-minute volume found in that window.
    """
    klines = _get_klines(symbol, interval="1m", limit=30)
    max_vol_1m = 0.0
    for k in klines:
        try:
            # MEXC kline index 7 = quote asset volume (USDT)
            vol = float(k[7])
            if vol > max_vol_1m:
                max_vol_1m = vol
        except (IndexError, TypeError, ValueError):
            pass
    return max_vol_1m


def _track_peak(symbol: str, first_trade_ts: float, first_price: float) -> Tuple[float, int]:
    """
    Track max price over PEAK_WINDOW_S seconds from first trade.
    Polls every 1 second.
    Returns (peak_price, time_to_peak_s).
    """
    peak_price    = first_price
    time_to_peak  = 0
    deadline      = first_trade_ts + config.PEAK_WINDOW_S

    while time_to_peak < config.PEAK_WINDOW_S:
        price = _get_price(symbol)
        if price and price > peak_price:
            peak_price   = price
            time_to_peak = int(time.time() - first_trade_ts)
        
        # Safety break if we exceed window due to processing time
        if time.time() > deadline:
            break
            
        time.sleep(1.0)

    notify_peak(symbol, peak_price, first_price, time_to_peak)
    return peak_price, time_to_peak


def _get_tiered_trailing_stop(peak_profit_pct: float) -> float:
    """Returns the trailing stop % based on the peak profit achieved."""
    # Start with default
    selected_ts = config.TRAILING_STOP_PCT
    
    # Iterate through tiers in ascending order of threshold
    # config.TRAILING_STOP_TIERS = [(0, 10.0), (30, 20.0), (100, 25.0), (500, 15.0)]
    for threshold, ts_value in config.TRAILING_STOP_TIERS:
        if peak_profit_pct >= threshold:
            selected_ts = ts_value
        else:
            break # Tiers are ordered
            
    return selected_ts


# ─────────────────────────────────────────────
# CSV WRITER
# ─────────────────────────────────────────────

def _ensure_listings_header():
    if not os.path.isfile(config.LISTINGS_CSV) or os.path.getsize(config.LISTINGS_CSV) == 0:
        with open(config.LISTINGS_CSV, "w", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=LISTINGS_COLUMNS).writeheader()


def _write_listing_row(row: dict):
    _ensure_listings_header()
    with _csv_lock:
        with open(config.LISTINGS_CSV, "a", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=LISTINGS_COLUMNS).writerow(row)
    log.info("LISTING_ROW written | %s", row.get("pair"))


# ─────────────────────────────────────────────
# MAIN COLLECT FUNCTION
# ─────────────────────────────────────────────

def collect_listing(event: dict, dry_run: bool = False):
    """
    Main entry point — called by detector.py dispatcher.

    event = {
        "symbol":       "XYZUSDT",
        "token":        "XYZ",
        "pair":         "XYZUSDT",
        "detected_at":  "2026-03-10 14:00:02",
        "detection_ts": 1741607002.123,
        "launch_time":  "unknown" | "2026-03-10 14:00:00 UTC",
        "source":       "api_poll",
    }
    """
    symbol       = event["symbol"]
    token        = event["token"]
    detected_at  = event["detected_at"]
    detection_ts = event["detection_ts"]
    source       = event["source"]
    launch_time  = event["launch_time"]

    log.info("COLLECT_START | %s", symbol)

    # ── Run liquidity validation immediately (parallel thread)
    liq_result   = None
    liq_done_evt = threading.Event()

    def _run_liquidity():
        nonlocal liq_result
        liq_result = liquidity_validator.validate(symbol, detection_ts)
        liq_done_evt.set()

    liq_thread = threading.Thread(target=_run_liquidity, name=f"liq-{symbol}", daemon=True)
    liq_thread.start()

    # ── Wait for first trade
    first_price, first_trade_ts = _wait_for_first_trade(symbol)

    if first_price is None:
        log.warning("COLLECT_ABORT | %s — no first trade", symbol)
        return

    launch_time_actual = datetime.utcfromtimestamp(first_trade_ts).strftime("%Y-%m-%d %H:%M:%S UTC")

    # ── Price snapshots at configured offsets (skip t=0, already have first_price)
    snapshots: Dict[int, Optional[float]] = {0: first_price}
    for offset in config.SNAPSHOT_OFFSETS_S[1:]:   # [10, 30, 60, 300]
        snapshots[offset] = _snapshot_at_offset(symbol, first_trade_ts, offset)

    # ── Peak tracking (runs in parallel with volume fetch, finishes at 10m)
    peak_price   = first_price
    time_to_peak = 0
    peak_done    = threading.Event()

    def _run_peak():
        nonlocal peak_price, time_to_peak
        peak_price, time_to_peak = _track_peak(symbol, first_trade_ts, first_price)
        peak_done.set()

    peak_thread = threading.Thread(target=_run_peak, name=f"peak-{symbol}", daemon=True)
    peak_thread.start()

    # ── Volume & Peak tracking (Full 30-minute window)
    vol_wait = (first_trade_ts + config.PEAK_WINDOW_S + 5) - time.time()
    if vol_wait > 0:
        time.sleep(vol_wait)

    # max_vol_1m is the highest 1-minute volume candle in the 30m window
    max_vol_1m_30m = _compute_volume_30m(symbol)

    # ── Orderbook liquidity at ~30m mark
    orderbook_liq = _get_depth_usd(symbol)

    # ── Wait for liquidity validation result (happened at t=0-5s)
    liq_done_evt.wait(timeout=10)
    if liq_result is None:
        from liquidity_validator import LiquidityResult
        liq_result = LiquidityResult(symbol=symbol, error="timeout")

    # ── Wait for peak tracking (should be done after 30m)
    peak_done.wait(timeout=10)

    pump_pct = (peak_price - first_price) / first_price * 100 if first_price > 0 else 0

    # ── Build CSV row
    row = {
        "timestamp_detected":  detected_at,
        "token":               token,
        "pair":                symbol,
        "launch_time":         launch_time_actual,
        "source":              source,
        "first_trade_price":   f"{first_price:.8f}",
        "price_after_10s":     f"{snapshots.get(10, ''):.8f}" if snapshots.get(10) else "",
        "price_after_30s":     f"{snapshots.get(30, ''):.8f}" if snapshots.get(30) else "",
        "price_after_60s":     f"{snapshots.get(60, ''):.8f}" if snapshots.get(60) else "",
        "price_after_5m":      f"{snapshots.get(300, ''):.8f}" if snapshots.get(300) else "",
        "peak_price":          f"{peak_price:.8f}",
        "time_to_peak_s":      str(time_to_peak),
        "pump_pct":            f"{pump_pct:.2f}",
        "volume_5m_usdt":      f"{max_vol_1m_30m:.2f}", # We rename this conceptually to 'breakout_peak'
        "bid_depth_t0_usd":    f"{liq_result.bid_depth_t0:.2f}",
        "bid_depth_t2_usd":    f"{liq_result.bid_depth_t2:.2f}",
        "bid_depth_t5_usd":    f"{liq_result.bid_depth_t5:.2f}",
        "pull_ratio":          f"{liq_result.pull_ratio:.4f}",
        "liquidity_real":      str(liq_result.liquidity_real),
        "orderbook_liquidity_usd": f"{orderbook_liq:.2f}",
    }

    if not dry_run:
        _write_listing_row(row)

        # ══════════════════════════════════════════════
        # REALITY MODE — Paper Trade Simulation
        # Treat every decision as if real money is at stake.
        # ══════════════════════════════════════════════

        entry_price  = None
        fill_price   = None
        exit_price   = None
        exit_reason  = None
        skip_reason  = None
        notes        = f"source={source}"

        # ── GATE 0: Get current book spread to check liquidity quality
        try:
            ticker_resp = requests.get(
                f"{config.BASE_URL}/api/v3/ticker/bookTicker",
                params={"symbol": symbol},
                headers=config.HTTP_HEADERS,
                timeout=config.REQUEST_TIMEOUT_S,
            )
            ticker_resp.raise_for_status()
            ticker = ticker_resp.json()
            best_ask = float(ticker.get("askPrice", 0))
            best_bid = float(ticker.get("bidPrice", 0))
            spread_pct = ((best_ask - best_bid) / best_bid * 100) if best_bid > 0 else 999
        except Exception:
            best_ask = best_bid = 0.0
            spread_pct = 0.0  # Can't check spread — don't block

        # ── GATE 1: Spread too wide → market is too illiquid to enter safely
        if spread_pct > config.MAX_SPREAD_PCT:
            skip_reason = f"spread_too_wide_{spread_pct:.1f}pct"
            log.info("PAPER_SKIP | %s — spread %.1f%% > %.1f%% limit", symbol, spread_pct, config.MAX_SPREAD_PCT)
            trade_logger.log_skip(symbol, skip_reason, notes)
        else:
            # ── GATE 2: Already pumped too much → we'd be exit liquidity
            current_price = _get_price(symbol) or first_price
            already_pumped_pct = (current_price - first_price) / first_price * 100 if first_price > 0 else 0

            if already_pumped_pct > config.SKIP_IF_ALREADY_PUMPED_PCT:
                skip_reason = f"already_pumped_{already_pumped_pct:.0f}pct"
                log.info("PAPER_SKIP | %s — already up %.1f%% at scan time", symbol, already_pumped_pct)
                trade_logger.log_skip(symbol, skip_reason, notes)

            else:
                # ── DETERMINE SCENARIO
                liq_is_healthy   = float(liq_result.bid_depth_t0) > config.MIN_REAL_BID_DEPTH_USD
                breakout_captured = (max_vol_1m_30m >= config.HYBRID_BREAKOUT_VOL_LIMIT_USDT)

                if liq_is_healthy:
                    # Scenario A: Healthy liquidity at launch — enter immediately
                    entry_price = first_price
                    notes      += f" | scenario=A | spread={spread_pct:.2f}%"
                elif breakout_captured:
                    # Scenario B: Delayed breakout — enter at launch + 20% proxy
                    entry_price = first_price * 1.20
                    notes      += f" | scenario=B | breakout_vol={max_vol_1m_30m:.2f} | spread={spread_pct:.2f}%"
                else:
                    skip_reason = "no_liquidity_no_breakout"
                    log.info("PAPER_SKIP | %s — no liquidity and no volume breakout", symbol)
                    trade_logger.log_skip(symbol, skip_reason, notes)

                if entry_price is not None:
                    # ── LIMIT ORDER SIMULATION
                    # We try to get filled at 2% below entry (pullback buy)
                    # Simulate: check if price ever came back down within 60s
                    limit_target = entry_price * (1 - config.LIMIT_ORDER_PULLBACK_PCT / 100)
                    limit_filled = False
                    fill_price   = None

                    limit_deadline = time.time() + config.LIMIT_ORDER_TIMEOUT_S
                    while time.time() < limit_deadline:
                        check_price = _get_price(symbol)
                        if check_price and check_price <= limit_target:
                            fill_price  = check_price
                            limit_filled = True
                            break
                        time.sleep(2)

                    if not limit_filled:
                        # Price never pulled back — we skip, not chase
                        skip_reason = f"limit_not_filled_in_{config.LIMIT_ORDER_TIMEOUT_S}s"
                        log.info("PAPER_SKIP | %s — limit order not filled (price didn't pull back)", symbol)
                        trade_logger.log_skip(symbol, skip_reason, notes)
                        entry_price = None

                if entry_price is not None and fill_price is not None:
                    # ── HARD STOP CHECK
                    hard_stop_price    = fill_price * (1 - config.HARD_STOP_PCT / 100)
                    ts_to_use          = _get_tiered_trailing_stop(pump_pct)
                    trailing_exit      = peak_price * (1 - ts_to_use / 100)

                    # The hard stop triggers if the coin dropped more than 10% below fill
                    # (e.g., immediate dump after breakout entry)
                    low_price_observed = fill_price * 0.9  # proxy: assume worst case we saw -10%
                    # In live: we'd poll price in real time. In simulation: use hard stop if peak
                    # never exceeded fill + hard_stop_margin (i.e., coin dumped from entry)
                    if peak_price <= hard_stop_price:
                        # Coin dumped immediately after entry — hard stop triggered
                        exit_price  = hard_stop_price
                        exit_reason = f"hard_stop_{int(config.HARD_STOP_PCT)}pct"
                        notes      += f" | entry={fill_price:.8f} | hard_stop_triggered"
                    elif trailing_exit < fill_price:
                        # Trailing stop exit is below fill price — use hard stop
                        exit_price  = hard_stop_price
                        exit_reason = f"hard_stop_{int(config.HARD_STOP_PCT)}pct"
                        notes      += f" | trailing_below_entry_hard_stop"
                    else:
                        # Normal path — tiered trailing stop
                        exit_price  = trailing_exit
                        exit_reason = f"trailing_stop_{int(ts_to_use)}pct"
                        notes      += f" | tiered_ts={ts_to_use}%"

                    # ── Notify Entry
                    from notifier import notify_trade
                    notify_trade(
                        symbol  = symbol,
                        entry   = fill_price,
                        exit    = 0.0,
                        profit  = 0.0,
                        reason  = notes,
                        is_open = True
                    )

                    execution_latency_ms = (first_trade_ts - detection_ts) * 1000
                    trade_logger.log_trade(
                        symbol               = symbol,
                        entry_price          = entry_price,
                        fill_price           = fill_price,
                        exit_price           = exit_price,
                        execution_latency_ms = execution_latency_ms,
                        liquidity_real       = liq_result.liquidity_real,
                        bid_depth_t0_usd     = liq_result.bid_depth_t0,
                        bid_depth_t5_usd     = liq_result.bid_depth_t5,
                        pull_ratio           = liq_result.pull_ratio,
                        exit_reason          = exit_reason,
                        notes                = notes,
                    )

                    # ── Notify Exit
                    trade_profit_pct = (exit_price - fill_price) / fill_price * 100 if fill_price > 0 else 0
                    notify_trade(
                        symbol  = symbol,
                        entry   = fill_price,
                        exit    = exit_price,
                        profit  = trade_profit_pct,
                        reason  = exit_reason,
                        is_open = False
                    )
    else:
        # Dry run: just print the row
        print("\n  ── DRY RUN ROW ──")
        for k, v in row.items():
            print(f"  {k:<25}: {v}")

    log.info("COLLECT_DONE | %s pump_pct=%.2f%% volume_30m_peak=$%.2f", symbol, pump_pct, max_vol_1m_30m)


# ─────────────────────────────────────────────
# CLI TEST MODE
# ─────────────────────────────────────────────

def _test_mode(symbol: str):
    """
    Test the collector against an already-trading symbol.
    Fetches real live data but does NOT write to CSV.
    """
    notify_info(f"TEST MODE — collecting live data for {symbol} (no CSV write)")
    detection_ts = time.time()
    event = {
        "symbol":       symbol,
        "token":        symbol.replace("USDT", ""),
        "pair":         symbol,
        "detected_at":  datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
        "detection_ts": detection_ts,
        "launch_time":  "live_test",
        "source":       "cli_test",
    }
    collect_listing(event, dry_run=True)


if __name__ == "__main__":
    import sys
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(description="MEXC Collector — test mode")
    parser.add_argument("--symbol",   required=True, help="Symbol to test, e.g. BTCUSDT")
    parser.add_argument("--test",     action="store_true", help="Test mode (no CSV write)")
    args = parser.parse_args()

    if args.test:
        _test_mode(args.symbol.upper())
    else:
        print("Run detector.py to start full collection. Use --test for standalone testing.")
