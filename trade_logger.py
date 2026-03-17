"""
trade_logger.py — Trade Journal

Every trade (paper or live) is logged to data/trades.csv immediately.
Without this data you cannot improve your strategy.

Fields logged per trade:
    timestamp             UTC time of order send
    symbol                e.g. XYZUSDT
    entry_price           Mid-market price at moment order was placed
    fill_price            Actual price returned by exchange (paper: same as entry)
    exit_price            Price at close of position
    profit_pct            (exit - fill) / fill * 100
    execution_latency_ms  detection_event → order sent (milliseconds)
    slippage_pct          (fill - entry) / entry * 100  (negative = better)
    liquidity_real        Was bid-wall real? (True/False)
    exit_reason           stop_loss | take_profit | timed_exit | manual
    notes                 Optional free-text tag
"""

import csv
import os
import threading
import logging
from datetime import datetime
from typing import Optional

import config

log = logging.getLogger("trade_logger")

# Thread lock so concurrent collectors don't corrupt the CSV
_write_lock = threading.Lock()

CSV_COLUMNS = [
    "timestamp",
    "symbol",
    "entry_price",
    "fill_price",
    "exit_price",
    "profit_pct",
    "execution_latency_ms",
    "slippage_pct",
    "liquidity_real",
    "bid_depth_t0_usd",
    "bid_depth_t5_usd",
    "pull_ratio",
    "exit_reason",
    "notes",
]


def _ensure_header():
    """Create trades.csv with header if it doesn't exist."""
    if not os.path.isfile(config.TRADES_CSV) or os.path.getsize(config.TRADES_CSV) == 0:
        with open(config.TRADES_CSV, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
            writer.writeheader()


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
    notes:                str = "",
):
    """
    Compute derived fields and append one row to trades.csv.

    Args:
        symbol:               Trading pair, e.g. "XYZUSDT"
        entry_price:          The price we *intended* to buy at
        fill_price:           The price we actually got filled at
        exit_price:           The price we sold at
        execution_latency_ms: How long from detection → order sent (ms)
        liquidity_real:       Was the orderbook real?
        bid_depth_t0_usd:     Bid-side depth in USD at t+0s
        bid_depth_t5_usd:     Bid-side depth in USD at t+5s
        pull_ratio:           (t0 - t5) / t0
        exit_reason:          stop_loss | take_profit | timed_exit | manual
        notes:                Any extra context
    """
    _ensure_header()

    # Derived fields
    profit_pct = 0.0
    if fill_price > 0:
        profit_pct = (exit_price - fill_price) / fill_price * 100

    slippage_pct = 0.0
    if entry_price > 0:
        slippage_pct = (fill_price - entry_price) / entry_price * 100

    row = {
        "timestamp":             datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
        "symbol":                symbol,
        "entry_price":           f"{entry_price:.8f}",
        "fill_price":            f"{fill_price:.8f}",
        "exit_price":            f"{exit_price:.8f}",
        "profit_pct":            f"{profit_pct:.4f}",
        "execution_latency_ms":  f"{execution_latency_ms:.1f}",
        "slippage_pct":          f"{slippage_pct:.4f}",
        "liquidity_real":        str(liquidity_real),
        "bid_depth_t0_usd":      f"{bid_depth_t0_usd:.2f}",
        "bid_depth_t5_usd":      f"{bid_depth_t5_usd:.2f}",
        "pull_ratio":            f"{pull_ratio:.4f}",
        "exit_reason":           exit_reason,
        "notes":                 notes,
    }

    with _write_lock:
        with open(config.TRADES_CSV, "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
            writer.writerow(row)

    log.info(
        "TRADE | %s fill=%.8f exit=%.8f profit=%.2f%% slippage=%.2f%% latency=%.0fms liq=%s",
        symbol, fill_price, exit_price, profit_pct, slippage_pct,
        execution_latency_ms, liquidity_real,
    )

    # Console summary
    color = "\033[92m" if profit_pct >= 0 else "\033[91m"
    reset = "\033[0m"
    print(
        f"\n  {'─'*50}\n"
        f"  💰 TRADE LOG | {symbol}\n"
        f"  entry      : ${entry_price:.8f}\n"
        f"  fill       : ${fill_price:.8f}  (slippage {slippage_pct:+.2f}%)\n"
        f"  exit       : ${exit_price:.8f}  [{exit_reason}]\n"
        f"  profit     : {color}{profit_pct:+.2f}%{reset}\n"
        f"  latency    : {execution_latency_ms:.0f} ms\n"
        f"  liq_real   : {liquidity_real}\n"
        f"  {'─'*50}"
    )
