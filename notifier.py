"""
notifier.py — Console (colored) + Telegram alerts for MEXC Sniper

Usage:
    from notifier import notify_detection, notify_error, notify_info
"""

import logging
import requests
from datetime import datetime
from colorama import Fore, Style, init as colorama_init

import config

colorama_init(autoreset=True)
log = logging.getLogger("notifier")


# ─────────────────────────────────────────────
# CONSOLE HELPERS
# ─────────────────────────────────────────────

def _ts() -> str:
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")


def notify_detection(symbol: str, pair: str, source: str, launch_time: str = "unknown"):
    """Fire when a new listing is detected."""
    line = (
        f"\n{'═'*55}\n"
        f"  🚨 NEW LISTING DETECTED\n"
        f"  timestamp_detected : {_ts()}\n"
        f"  token_symbol       : {symbol}\n"
        f"  pair               : {pair}\n"
        f"  launch_time        : {launch_time}\n"
        f"  source             : {source}\n"
        f"{'═'*55}"
    )
    print(Fore.GREEN + Style.BRIGHT + line)
    log.info("DETECTION | symbol=%s pair=%s source=%s launch=%s", symbol, pair, source, launch_time)
    _telegram(f"🚨 *NEW LISTING*\nToken: `{symbol}`\nPair: `{pair}`\nSource: {source}\nTime: {_ts()}")


def notify_liquidity(symbol: str, bid_t0: float, bid_t5: float, pull_ratio: float, real: bool):
    """Fire after liquidity validation."""
    verdict = (Fore.GREEN + "✅ REAL LIQUIDITY") if real else (Fore.RED + "⚠️  FAKE LIQUIDITY DETECTED")
    print(
        f"  {verdict}"
        + Style.RESET_ALL
        + f" | {symbol} | t0=${bid_t0:,.0f}  t5=${bid_t5:,.0f}  pull={pull_ratio:.1%}"
    )
    if not real:
        log.warning("FAKE_LIQUIDITY | symbol=%s pull_ratio=%.2f bid_t0=%.2f bid_t5=%.2f",
                    symbol, pull_ratio, bid_t0, bid_t5)
        _telegram(
            f"⚠️ *FAKE LIQUIDITY*\nSymbol: `{symbol}`\n"
            f"Bid wall dropped {pull_ratio:.1%} in 5s\n"
            f"t0=${bid_t0:,.0f} → t5=${bid_t5:,.0f}"
        )


def notify_snapshot(symbol: str, offset_s: int, price: float):
    """Print a price snapshot."""
    print(f"  📊 {symbol} t+{offset_s}s → ${price:.8f}")
    log.debug("SNAPSHOT | symbol=%s t+%ds price=%.8f", symbol, offset_s, price)


def notify_peak(symbol: str, peak_price: float, first_price: float, time_to_peak_s: int):
    """Print peak summary."""
    pump_pct = (peak_price - first_price) / first_price * 100 if first_price > 0 else 0
    color = Fore.CYAN if pump_pct > 0 else Fore.RED
    print(
        color + Style.BRIGHT
        + f"  🏆 {symbol} PEAK ${peak_price:.8f}  (+{pump_pct:.1f}%)  at t+{time_to_peak_s}s"
    )
    log.info("PEAK | symbol=%s peak=%.8f pump_pct=%.2f time_to_peak=%ds",
             symbol, peak_price, pump_pct, time_to_peak_s)


def notify_info(msg: str):
    print(Fore.BLUE + f"  ℹ  {msg}")
    log.info(msg)


def notify_error(msg: str):
    print(Fore.RED + f"  ✖  {msg}")
    log.error(msg)


def notify_heartbeat(symbol_count: int, upcoming_count: int):
    print(
        Fore.WHITE + Style.DIM
        + f"  [{_ts()}] scanning... {symbol_count:,} symbols known | {upcoming_count} upcoming"
    )


def notify_trade(symbol: str, entry: float, exit: float, profit: float, reason: str, is_open: bool = False):
    """Send a trade alert (Entry or Exit) to Telegram."""
    emoji = "💰" if profit >= 0 else "📉"
    status = "ENTRY" if is_open else "EXIT"
    
    if is_open:
        msg = (
            f"🚀 *TRADE {status}* | `{symbol}`\n"
            f"Entry: `${entry:.8f}`\n"
            f"Reason: {reason}"
        )
    else:
        msg = (
            f"{emoji} *TRADE {status}* | `{symbol}`\n"
            f"Exit: `${exit:.8f}`\n"
            f"Profit: *{profit:+.2f}%*\n"
            f"Reason: {reason}"
        )
    
    _telegram(msg)


# ─────────────────────────────────────────────
# TELEGRAM
# ─────────────────────────────────────────────

def _telegram(text: str):
    """Send a message via Telegram Bot API (silently skips if not configured)."""
    if not config.TELEGRAM_ENABLED or not config.TELEGRAM_BOT_TOKEN:
        return
    try:
        url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
        requests.post(
            url,
            json={
                "chat_id":    config.TELEGRAM_CHAT_ID,
                "text":       text,
                "parse_mode": "Markdown",
            },
            timeout=5,
        )
    except Exception as exc:
        log.warning("Telegram send failed: %s", exc)
