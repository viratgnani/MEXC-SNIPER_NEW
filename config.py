"""
config.py — Centralized configuration for MEXC Sniper Bot
All tunable values live here. Sensitive secrets come from .env
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ─────────────────────────────────────────────
# MEXC REST API
# ─────────────────────────────────────────────
BASE_URL          = "https://api.mexc.com"
NEWLISTING_URL    = "https://www.mexc.com/api/platform/new/listing/info"

# Optional: API key/secret only needed if you add live trading later
MEXC_API_KEY      = os.getenv("MEXC_API_KEY", "")
MEXC_API_SECRET   = os.getenv("MEXC_API_SECRET", "")

# ─────────────────────────────────────────────
# DETECTION
# ─────────────────────────────────────────────
POLL_INTERVAL_S      = 1.0    # REST symbol-list poll frequency (seconds)
NEWLISTING_POLL_S    = 30.0   # New-listing calendar poll frequency (seconds)
SYMBOL_ENDPOINT      = "/api/v3/defaultSymbols"   # Real-time symbol list
EXCHANGE_INFO_EP     = "/api/v3/exchangeInfo"      # Full exchange metadata
QUOTE_CURRENCIES     = ["USDT", "USDC", "BTC", "ETH"]  # Pairs we care about

# ─────────────────────────────────────────────
# DATA COLLECTION (post-detection)
# ─────────────────────────────────────────────
# Seconds after FIRST TRADE to snapshot price
SNAPSHOT_OFFSETS_S   = [0, 10, 30, 60, 300]

# How long to track peak price after launch
PEAK_WINDOW_S        = 1800     # 30 minutes

# How many order-book levels to fetch for liquidity checks
ORDER_BOOK_DEPTH     = 50

# ─────────────────────────────────────────────
# HYBRID STRATEGY (Simulation)
# ─────────────────────────────────────────────
# If volume/price is dead at 5m, we extend hold to PEAK_WINDOW_S
EXTEND_HOLD_THRESHOLD_VOL_USDT = 500.0   # If 5m vol is below this, it's a 'dead zone'
HYBRID_BREAKOUT_VOL_LIMIT_USDT  = 10000.0 # 'Engine start' breakout volume (1m)
# Tiered Trailing Stop: [(Profit_Threshold_%, Trailing_Stop_Pct), ...]
# This gives the coin more room to breathe as it pumps higher.
TRAILING_STOP_TIERS = [
    (0,   10.0),  # Under 30% profit: keep it tight (10% stop)
    (30,  20.0),  # 30% - 100% profit: give it more room (20% stop)
    (100, 25.0),  # 100% - 500% profit: moonshot mode (25% stop)
    (500, 15.0),  # Above 500% profit: start locking in (15% stop)
]
# Legacy/Default if tiers are disabled
TRAILING_STOP_PCT = 15.0

# ─────────────────────────────────────────────
# REALITY MODE SIMULATION
# Treat paper trades as if they were real money.
# This makes paper results directly predictive of live outcomes.
# ─────────────────────────────────────────────

# Virtual starting balance ($)
VIRTUAL_CAPITAL_USD      = 1000.0

# Fixed % of capital per trade (5% → $50 per trade on $1k balance)
POSITION_SIZE_PCT        = 5.0

# Hard stop: exit immediately if price drops this % below ENTRY (not peak)
# This prevents a sudden dump from wiping the trade before trailing stop kicks in
HARD_STOP_PCT            = 10.0

# Skip trade if the price has ALREADY pumped more than this % from first_price
# (We would be exit liquidity for early buyers)
SKIP_IF_ALREADY_PUMPED_PCT = 35.0

# Skip trade if the order book spread is wider than this %
# Wide spread = dangerous, illiquid market
MAX_SPREAD_PCT           = 3.0

# Limit order simulation: place buy at X% BELOW current price (pullback entry)
# If price never comes back down within LIMIT_ORDER_TIMEOUT_S, cancel trade
LIMIT_ORDER_PULLBACK_PCT = 2.0
LIMIT_ORDER_TIMEOUT_S    = 60

# MEXC taker fee (0.2% per trade — entry AND exit)
TRADER_FEE_PCT           = 0.2

# Max seconds to wait for first trade after symbol appears.
# MEXC adds symbols to defaultSymbols BEFORE trading opens (sometimes many hours early).
# 86400s = 24 hours wait — functionally "forever" to ensure no listing is missed.
FIRST_TRADE_TIMEOUT_S = 86400

# ─────────────────────────────────────────────
# LIQUIDITY VALIDATION
# ─────────────────────────────────────────────
# Times after detection to snapshot depth (seconds)
LIQUIDITY_CHECK_TIMES_S    = [0, 2, 5]

# If bid-side USD depth drops by this fraction from t0→t5 → flag FAKE
LIQUIDITY_PULL_THRESHOLD   = 0.50

# Minimum bid depth (USD) to count as "real" for any listing
MIN_REAL_BID_DEPTH_USD     = 5_000.0

# ─────────────────────────────────────────────
# FILE PATHS
# ─────────────────────────────────────────────
ROOT_DIR      = os.path.dirname(os.path.abspath(__file__))
DATA_DIR      = os.path.join(ROOT_DIR, "data")
LOG_DIR       = os.path.join(ROOT_DIR, "logs")
CHARTS_DIR    = os.path.join(DATA_DIR, "charts")

LISTINGS_CSV  = os.path.join(DATA_DIR, "listings.csv")
TRADES_CSV    = os.path.join(DATA_DIR, "trades.csv")
DETECTOR_LOG  = os.path.join(LOG_DIR, "detector.log")

# Auto-create directories
for _d in (DATA_DIR, LOG_DIR, CHARTS_DIR):
    os.makedirs(_d, exist_ok=True)

# ─────────────────────────────────────────────
# TELEGRAM ALERTS (optional)
# ─────────────────────────────────────────────
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID", "")
TELEGRAM_ENABLED   = bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)

# ─────────────────────────────────────────────
# HTTP
# ─────────────────────────────────────────────
REQUEST_TIMEOUT_S = 10
HTTP_HEADERS = {
    "User-Agent": "MEXC-Sniper/1.0 (data collection bot)",
    "Accept":     "application/json",
}

# ─────────────────────────────────────────────
# LOGGING
# ─────────────────────────────────────────────
LOG_MAX_BYTES   = 10 * 1024 * 1024   # 10 MB per log file
LOG_BACKUP_COUNT = 5
