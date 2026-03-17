"""
detector.py — MEXC New Listing Detector

Runs 24/7. Uses two parallel methods to detect new listings as fast as possible.

Method A (primary, ~1s latency):
    Polls GET /api/v3/defaultSymbols every POLL_INTERVAL_S seconds.
    Any symbol not in known_symbols → fire detection event immediately.

Method B (secondary, advance notice):
    Polls MEXC new listing calendar API every NEWLISTING_POLL_S seconds.
    Parses upcoming listings so the collector can pre-warm.

Usage:
    python detector.py                   # Run forever
    python detector.py --dry-run --duration 30   # Test for 30s, no CSV writes
"""

import argparse
import logging
import logging.handlers
import queue
import signal
import sys
import threading
import time
from datetime import datetime
from typing import Optional, Set

import requests

import config
from notifier import notify_detection, notify_error, notify_heartbeat, notify_info

# ─────────────────────────────────────────────
# LOGGING SETUP
# ─────────────────────────────────────────────
def _setup_logging():
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    root = logging.getLogger()
    root.setLevel(logging.INFO)

    # Console handler
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(fmt)
    root.addHandler(ch)

    # Rotating file handler
    fh = logging.handlers.RotatingFileHandler(
        config.DETECTOR_LOG,
        maxBytes=config.LOG_MAX_BYTES,
        backupCount=config.LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    fh.setFormatter(fmt)
    root.addHandler(fh)


log = logging.getLogger("detector")

# ─────────────────────────────────────────────
# SHARED STATE
# ─────────────────────────────────────────────

class DetectorState:
    def __init__(self):
        self.known_symbols:  Set[str] = set()
        self.known_lock = threading.Lock()
        self.detection_queue: queue.Queue  = queue.Queue()  # fires to collector
        self.upcoming_listings: dict       = {}             # symbol → launch_time (from calendar)
        self.symbol_count: int             = 0
        self.running: bool                 = True


STATE = DetectorState()


# ─────────────────────────────────────────────
# METHOD A — REST SYMBOL POLL (primary)
# ─────────────────────────────────────────────

def _fetch_all_symbols() -> Optional[Set[str]]:
    """
    Fetch the full set of currently active spot symbols.
    Returns None on error (caller will retry).
    """
    url = f"{config.BASE_URL}{config.SYMBOL_ENDPOINT}"
    try:
        resp = requests.get(url, headers=config.HTTP_HEADERS, timeout=config.REQUEST_TIMEOUT_S)
        resp.raise_for_status()
        data = resp.json()
        # Response is {"code":200,"data":["BTCUSDT","ETHUSDT",...]}
        if isinstance(data, dict) and "data" in data:
            return set(data["data"])
        # Fallback: might be a plain list
        if isinstance(data, list):
            return set(data)
        return None
    except requests.exceptions.RequestException as exc:
        log.warning("symbol fetch error: %s", exc)
        return None


def _init_known_symbols():
    """Load initial symbol set at startup (retry until success)."""
    notify_info("Loading initial symbol list from MEXC...")
    while STATE.running:
        symbols = _fetch_all_symbols()
        if symbols:
            with STATE.known_lock:
                STATE.known_symbols = symbols
                STATE.symbol_count  = len(symbols)
            notify_info(f"Loaded {len(symbols):,} known symbols. Watching for new listings...")
            return
        time.sleep(2)


def _symbol_poll_loop(dry_run: bool):
    """Method A main loop — runs every POLL_INTERVAL_S seconds."""
    consecutive_errors = 0

    while STATE.running:
        start = time.time()
        symbols = _fetch_all_symbols()

        if symbols is None:
            consecutive_errors += 1
            if consecutive_errors >= 5:
                notify_error(f"Symbol poll: {consecutive_errors} consecutive errors")
            time.sleep(config.POLL_INTERVAL_S)
            continue

        consecutive_errors = 0

        with STATE.known_lock:
            new_symbols = symbols - STATE.known_symbols
            if new_symbols:
                for sym in new_symbols:
                    # Determine which quote currency this uses
                    token = _extract_token(sym)
                    if not token:
                        continue

                    detection_ts = time.time()
                    detected_at  = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

                    # Check if we have advance info from calendar
                    launch_info = STATE.upcoming_listings.get(sym, {})
                    launch_time = launch_info.get("launch_time", "unknown")

                    notify_detection(
                        symbol      = token,
                        pair        = sym,
                        source      = "api_poll /api/v3/defaultSymbols",
                        launch_time = launch_time,
                    )

                    if not dry_run:
                        STATE.detection_queue.put({
                            "symbol":       sym,
                            "token":        token,
                            "pair":         sym,
                            "detected_at":  detected_at,
                            "detection_ts": detection_ts,
                            "launch_time":  launch_time,
                            "source":       "api_poll",
                        })

                STATE.known_symbols.update(new_symbols)

            STATE.symbol_count = len(STATE.known_symbols)

        elapsed = time.time() - start
        sleep_for = max(0, config.POLL_INTERVAL_S - elapsed)
        time.sleep(sleep_for)


# ─────────────────────────────────────────────
# METHOD B — NEW LISTING CALENDAR POLL
# ─────────────────────────────────────────────

def _fetch_upcoming_listings() -> dict:
    """
    Scrape MEXC's new listing calendar API.
    Returns dict: {symbol: {launch_time, token, pair}}

    This endpoint is undocumented — we handle failure gracefully.
    """
    try:
        resp = requests.get(
            config.NEWLISTING_URL,
            headers={**config.HTTP_HEADERS, "Referer": "https://www.mexc.com/newlisting"},
            timeout=config.REQUEST_TIMEOUT_S,
        )
        resp.raise_for_status()
        data = resp.json()

        upcoming = {}
        items = []
        # Different response shapes observed in the wild
        if isinstance(data, dict):
            items = data.get("data", data.get("list", []))
        elif isinstance(data, list):
            items = data

        for item in items:
            # Common field names seen in MEXC newlisting API
            symbol      = item.get("vcoinName", item.get("symbol", ""))
            pair        = item.get("symbol", f"{symbol}USDT")
            launch_ts   = item.get("openTime", item.get("launchTime", item.get("startTime", 0)))

            if not symbol:
                continue

            # Convert ms epoch to human string if numeric
            if isinstance(launch_ts, (int, float)) and launch_ts > 1e9:
                launch_str = datetime.utcfromtimestamp(launch_ts / 1000).strftime("%Y-%m-%d %H:%M:%S UTC")
            else:
                launch_str = str(launch_ts) if launch_ts else "unknown"

            upcoming[pair] = {
                "token":       symbol,
                "pair":        pair,
                "launch_time": launch_str,
            }

        return upcoming

    except Exception as exc:
        # Undocumented endpoint — silent failure, no crash
        log.debug("newlisting calendar fetch failed (non-critical): %s", exc)
        return {}


def _calendar_poll_loop():
    """Method B — polls new listing calendar every NEWLISTING_POLL_S seconds."""
    while STATE.running:
        listings = _fetch_upcoming_listings()
        if listings:
            STATE.upcoming_listings.update(listings)
            log.info("Calendar: %d upcoming listings loaded", len(listings))
        time.sleep(config.NEWLISTING_POLL_S)


# ─────────────────────────────────────────────
# HEARTBEAT
# ─────────────────────────────────────────────

def _heartbeat_loop():
    """Print a scanning status line every 10 seconds."""
    while STATE.running:
        time.sleep(10)
        notify_heartbeat(
            symbol_count   = STATE.symbol_count,
            upcoming_count = len(STATE.upcoming_listings),
        )


# ─────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────

def _extract_token(symbol: str) -> Optional[str]:
    """
    Given "XYZUSDT" return "XYZ".
    Returns None if the symbol doesn't end with a known quote currency.
    """
    for quote in config.QUOTE_CURRENCIES:
        if symbol.endswith(quote) and len(symbol) > len(quote):
            return symbol[: -len(quote)]
    return None


# ─────────────────────────────────────────────
# COLLECTOR LAUNCHER
# ─────────────────────────────────────────────

def _start_collector_for(event: dict, dry_run: bool):
    """Spawn a collector thread for a detected listing (import lazy to avoid circular)."""
    from collector import collect_listing
    t = threading.Thread(
        target   = collect_listing,
        args     = (event, dry_run),
        name     = f"collector-{event['symbol']}",
        daemon   = True,
    )
    t.start()


def _queue_dispatch_loop(dry_run: bool):
    """Reads detection_queue and spawns a collector thread per event."""
    while STATE.running:
        try:
            event = STATE.detection_queue.get(timeout=1)
            _start_collector_for(event, dry_run)
        except queue.Empty:
            continue
        except Exception as exc:
            log.error("DISPATCHER_ERROR | Critical failure in dispatch loop: %s", exc, exc_info=True)
            notify_error(f"Dispatcher error: {exc}")
            time.sleep(1) # prevent tight-loop on recurring error


# ─────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="MEXC New Listing Detector")
    parser.add_argument("--dry-run",  action="store_true", help="Log only, don't write CSVs")
    parser.add_argument("--duration", type=int, default=0,  help="Stop after N seconds (0=forever)")
    args = parser.parse_args()

    _setup_logging()

    # Graceful shutdown on Ctrl+C or SIGTERM
    def _shutdown(sig, frame):
        notify_info("Shutting down...")
        STATE.running = False

    signal.signal(signal.SIGINT,  _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    if args.dry_run:
        notify_info("DRY RUN MODE — no data written to CSV")

    _init_known_symbols()

    threads = [
        threading.Thread(target=_symbol_poll_loop,   args=(args.dry_run,), name="poll-symbols",  daemon=True),
        threading.Thread(target=_calendar_poll_loop,                        name="poll-calendar", daemon=True),
        threading.Thread(target=_heartbeat_loop,                            name="heartbeat",     daemon=True),
        threading.Thread(target=_queue_dispatch_loop, args=(args.dry_run,), name="dispatcher",    daemon=True),
    ]

    for t in threads:
        t.start()

    notify_info("Detector running. Press Ctrl+C to stop.")

    if args.duration > 0:
        time.sleep(args.duration)
        STATE.running = False
        notify_info(f"Duration {args.duration}s reached — exiting.")
    else:
        # Block main thread until shutdown signal
        while STATE.running:
            time.sleep(0.5)

    notify_info("Detector stopped.")


if __name__ == "__main__":
    main()
