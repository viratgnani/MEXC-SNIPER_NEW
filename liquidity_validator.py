"""
liquidity_validator.py — Fake Orderbook Detector

Market makers post large bid walls then pull them right before your fill,
causing you to buy the top. This module measures how much of the bid wall
disappears in the first 5 seconds.

Returns:
    LiquidityResult dataclass with bid_depth_t0, bid_depth_t5, pull_ratio,
    liquidity_real (bool), and raw snapshots for CSV logging.
"""

from __future__ import annotations

import time
import logging
from dataclasses import dataclass, field
from typing import List, Tuple

import requests

import config
from notifier import notify_liquidity, notify_error

log = logging.getLogger("liquidity_validator")


@dataclass
class LiquidityResult:
    symbol:          str
    bid_depth_t0:    float = 0.0   # USD depth at detection t+0s
    bid_depth_t2:    float = 0.0   # USD depth at t+2s
    bid_depth_t5:    float = 0.0   # USD depth at t+5s
    pull_ratio:      float = 0.0   # (t0 - t5) / t0
    liquidity_real:  bool  = True
    snapshots:       List[Tuple[int, float]] = field(default_factory=list)
    error:           str   = ""


def _fetch_bid_depth_usd(symbol: str) -> float:
    """
    Fetch order book and compute total USD value on the bid (buy) side.
    Uses top ORDER_BOOK_DEPTH levels.
    Each level: [price_str, qty_str]
    Total bid USD = sum(price * qty) for all bid levels fetched.
    """
    url = f"{config.BASE_URL}/api/v3/depth"
    params = {"symbol": symbol, "limit": config.ORDER_BOOK_DEPTH}
    try:
        resp = requests.get(
            url, params=params,
            headers=config.HTTP_HEADERS,
            timeout=config.REQUEST_TIMEOUT_S,
        )
        resp.raise_for_status()
        data = resp.json()
        bids = data.get("bids", [])   # [[price_str, qty_str], ...]
        total_usd = sum(float(p) * float(q) for p, q in bids)
        return total_usd
    except Exception as exc:
        log.warning("depth fetch failed for %s: %s", symbol, exc)
        return 0.0


def validate(symbol: str, detection_ts: float) -> LiquidityResult:
    """
    Run full liquidity validation for a newly detected symbol.

    Timeline (relative to detection_ts):
        t=0s  → snapshot depth immediately
        t=2s  → snapshot depth again
        t=5s  → final snapshot

    pull_ratio = (bid_t0 - bid_t5) / bid_t0
        > LIQUIDITY_PULL_THRESHOLD  → FAKE
        <= threshold                → REAL

    Args:
        symbol:       e.g. "XYZUSDT"
        detection_ts: time.time() at moment of detection

    Returns:
        LiquidityResult
    """
    result = LiquidityResult(symbol=symbol)
    check_times = config.LIQUIDITY_CHECK_TIMES_S  # [0, 2, 5]
    dict_type = {int: float}
    depth_usd_by_offset: dict = {}

    for offset in check_times:
        # Wait until this offset has passed since detection
        now = time.time()
        elapsed = now - detection_ts
        wait = offset - elapsed
        if wait > 0:
            time.sleep(wait)

        depth_usd = _fetch_bid_depth_usd(symbol)
        depth_usd_by_offset[offset] = depth_usd
        result.snapshots.append((offset, depth_usd))
        log.info("LIQ_SNAP | %s t+%ds bid_usd=%.2f", symbol, offset, depth_usd)

    result.bid_depth_t0 = depth_usd_by_offset.get(0, 0.0)
    result.bid_depth_t2 = depth_usd_by_offset.get(2, 0.0)
    result.bid_depth_t5 = depth_usd_by_offset.get(5, 0.0)

    # pull_ratio: how much of the bid wall was pulled from t0 → t5
    if result.bid_depth_t0 > 0:
        result.pull_ratio = (result.bid_depth_t0 - result.bid_depth_t5) / result.bid_depth_t0
    else:
        result.pull_ratio = 0.0
        result.error = "zero_depth_at_t0"

    # Verdict
    too_low    = result.bid_depth_t0 < config.MIN_REAL_BID_DEPTH_USD
    wall_pulled = result.pull_ratio > config.LIQUIDITY_PULL_THRESHOLD
    result.liquidity_real = not (too_low or wall_pulled)

    notify_liquidity(
        symbol       = symbol,
        bid_t0       = result.bid_depth_t0,
        bid_t5       = result.bid_depth_t5,
        pull_ratio   = result.pull_ratio,
        real         = result.liquidity_real,
    )

    return result
