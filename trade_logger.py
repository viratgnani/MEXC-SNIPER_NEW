"""
trade_logger.py — Trade Journal (Reality Mode)

Every trade (paper or live) is logged to data/trades.csv immediately.
Tracks real-money metrics: position size, USD P&L, fees, and capital curve.

Fields logged per trade:
    timestamp             UTC time of order send
    symbol                e.g. XYZUSDT
    entry_price           Intended buy price
    fill_price            Simulated fill price (entry after limit logic)
    exit_price            Price at close of position
    profit_pct            (exit - fill) / fill * 100  (gross, before fees)
    net_profit_pct        Gross profit - entry fee - exit fee
    position_usd          Dollar size of this trade (e.g. $50)
    pnl_usd               Net dollar profit/loss (position × net_profit_pct)
    capital_after_usd     Running virtual capital after this trade
    execution_latency_ms  detection_event → order sent (milliseconds)
    slippage_pct          (fill - entry) / entry * 100
    liquidity_real        Was bid-wall real? (True/False)
    exit_reason           trailing_stop | hard_stop | limit_timeout | timed_exit
    skip_reason           Why trade was skipped (if applicable)
    notes                 Optional free-text tag
"""

import csv
import json
import os
import threading
import logging
from datetime import datetime
from typing import Optional

import config

log = logging.getLogger("trade_logger")

# Thread lock so concurrent collectors don't corrupt the CSV
_write_lock = threading.Lock()

# ─────────────────────────────────────────────
# CAPITAL TRACKER (persistent across trades)
# ─────────────────────────────────────────────
CAPITAL_FILE = os.path.join(config.DATA_DIR, "capital.json")

def _load_capital() -> float:
    """Load current virtual capital from disk."""
    try:
        if os.path.isfile(CAPITAL_FILE):
            with open(CAPITAL_FILE) as f:
                return float(json.load(f).get("balance", config.VIRTUAL_CAPITAL_USD))
    except Exception:
        pass
    return config.VIRTUAL_CAPITAL_USD


def _save_capital(balance: float):
    """Save current virtual capital to disk."""
    try:
        with open(CAPITAL_FILE, "w") as f:
            json.dump({"balance": round(balance, 4), "updated": datetime.utcnow().isoformat()}, f)
    except Exception as e:
        log.warning("Failed to save capital: %s", e)


CSV_COLUMNS = [
    "timestamp",
    "symbol",
    "entry_price",
    "fill_price",
    "exit_price",
    "profit_pct",
    "net_profit_pct",
    "position_usd",
    "pnl_usd",
    "capital_after_usd",
    "execution_latency_ms",
    "slippage_pct",
    "liquidity_real",
    "bid_depth_t0_usd",
    "bid_depth_t5_usd",
    "pull_ratio",
    "exit_reason",
    "skip_reason",
    "notes",
]


def _ensure_header():
    """Create trades.csv with header if it doesn't exist."""
    if not os.path.isfile(config.TRADES_CSV) or os.path.getsize(config.TRADES_CSV) == 0:
        with open(config.TRADES_CSV, "w", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=CSV_COLUMNS).writeheader()


def log_skip(symbol: str, reason: str, notes: str = ""):
    """
    Log a skipped trade to the CSV for analysis.
    Skips don't affect capital but are important for win-rate calculations.
    """
    _ensure_header()
    row = {col: "" for col in CSV_COLUMNS}
    row["timestamp"]   = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    row["symbol"]      = symbol
    row["skip_reason"] = reason
    row["notes"]       = notes
    with _write_lock:
        with open(config.TRADES_CSV, "a", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=CSV_COLUMNS).writerow(row)
    log.info("SKIP | %s | reason=%s", symbol, reason)


def log_trade(
    symbol:               str,
    entry_price:          float,
    fill_price:           float,
    exit_price:           float,
    execution_latency_ms: float,
    liquidity_real:       bool,
    bid_depth_t0_usd:     float = 0.0,
    bid_depth_t5_usd:     float = 0.0,
    pull_ratio:           float = 0.0,
    exit_reason:          str = "timed_exit",
    skip_reason:          str = "",
    notes:                str = "",
):
    """
    Compute derived fields and append one row to trades.csv.
    Updates the running virtual capital balance.
    """
    _ensure_header()

    # ── Gross profit
    profit_pct = 0.0
    if fill_price > 0:
        profit_pct = (exit_price - fill_price) / fill_price * 100

    # ── Fees (entry + exit, both taker)
    total_fee_pct = config.TRADER_FEE_PCT * 2   # pay fee on buy and on sell

    # ── Net profit after fees
    net_profit_pct = profit_pct - total_fee_pct

    # ── Slippage
    slippage_pct = 0.0
    if entry_price > 0:
        slippage_pct = (fill_price - entry_price) / entry_price * 100

    # ── Position size in USD (5% of current capital)
    with _write_lock:
        current_capital = _load_capital()
        position_usd = current_capital * (config.POSITION_SIZE_PCT / 100.0)

        # ── Dollar P&L
        pnl_usd = position_usd * (net_profit_pct / 100.0)

        # ── Update capital
        capital_after = current_capital + pnl_usd
        _save_capital(capital_after)

        row = {
            "timestamp":            datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
            "symbol":               symbol,
            "entry_price":          f"{entry_price:.8f}",
            "fill_price":           f"{fill_price:.8f}",
            "exit_price":           f"{exit_price:.8f}",
            "profit_pct":           f"{profit_pct:.4f}",
            "net_profit_pct":       f"{net_profit_pct:.4f}",
            "position_usd":         f"{position_usd:.2f}",
            "pnl_usd":              f"{pnl_usd:.4f}",
            "capital_after_usd":    f"{capital_after:.4f}",
            "execution_latency_ms": f"{execution_latency_ms:.1f}",
            "slippage_pct":         f"{slippage_pct:.4f}",
            "liquidity_real":       str(liquidity_real),
            "bid_depth_t0_usd":     f"{bid_depth_t0_usd:.2f}",
            "bid_depth_t5_usd":     f"{bid_depth_t5_usd:.2f}",
            "pull_ratio":           f"{pull_ratio:.4f}",
            "exit_reason":          exit_reason,
            "skip_reason":          skip_reason,
            "notes":                notes,
        }

        with open(config.TRADES_CSV, "a", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=CSV_COLUMNS).writerow(row)

    log.info(
        "TRADE | %s fill=%.8f exit=%.8f gross=%.2f%% net=%.2f%% pnl=$%.2f capital=$%.2f",
        symbol, fill_price, exit_price, profit_pct, net_profit_pct, pnl_usd, capital_after,
    )

    # Console summary
    color = "\033[92m" if net_profit_pct >= 0 else "\033[91m"
    reset = "\033[0m"
    print(
        f"\n  {'─'*55}\n"
        f"  💰 TRADE LOG | {symbol}\n"
        f"  entry      : ${entry_price:.8f}\n"
        f"  fill       : ${fill_price:.8f}  (slippage {slippage_pct:+.2f}%)\n"
        f"  exit       : ${exit_price:.8f}  [{exit_reason}]\n"
        f"  gross P&L  : {profit_pct:+.2f}%\n"
        f"  fees       : -{total_fee_pct:.2f}%\n"
        f"  net P&L    : {color}{net_profit_pct:+.2f}%{reset}\n"
        f"  position   : ${position_usd:.2f}  →  P&L: {color}${pnl_usd:+.2f}{reset}\n"
        f"  capital    : ${current_capital:.2f}  →  ${capital_after:.2f}\n"
        f"  latency    : {execution_latency_ms:.0f} ms\n"
        f"  liq_real   : {liquidity_real}\n"
        f"  {'─'*55}"
    )
