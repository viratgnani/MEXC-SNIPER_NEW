# 🎯 MEXC New Listing Sniper & Data Factory

A professional-grade Python suite designed to detect, validate, and trade new spot listings on MEXC within milliseconds of going live. Built as a "Data-First" platform, it captures high-granularity orderbook and kline data to refine trading strategies through backtesting and pattern analysis.

---

## 🚀 The Mission
In the high-stakes world of New Listings, 99% of traders lose to "Fake Liquidity" and "Shakes." This bot was developed to solve those specific problems using quantitative filters and an adaptive exit strategy.

### 📈 Proven Performance
*   **WNX Launch**: Detected **61 minutes early**. Captured the **+1,347%** peak move.
*   **NEOS Launch**: Successfully modeled the "Delayed Breakout" pattern for a **+420%** move after an initial flat period.

---
## 📊 4-Month Paper Trading Performance Report
*Real market conditions · Real slippage · Real fees · No curve fitting*

| Metric | Value |
|--------|-------|
| Period | March 11 – June 21, 2026 |
| Total Listings Scanned | 525 |
| Trades Executed | 49 (9.3% of scans) |
| Win Rate | 51.0% |
| Net Return | +39.68% |
| Starting Capital | $1,000 (simulated) |
| Final Balance | $1,398.68 |
| Best Trade | ATWOUSDT +287.75% |
| Max Loss Per Trade | -10.40% (hard capped) |

**Key insight:** 90.7% of listings rejected by filters. 
Edge comes from selectivity, not frequency.

📄 [Full Performance Report (PDF)](https://drive.google.com/file/d/1Vke7oZuXxufrEC_TDliYQyVaxN3Z4dcB/view)

## 🧠 Advanced Trading Strategies

### 1. Hybrid Entry Logic
The bot doesn't just "buy at start." It analyzes liquidity in real-time and chooses between two modes:
*   **Scenario A (Immediate Buy)**: If real bid-side liquidity exceeds $5,000 at T+0, the bot enters immediately to capture the initial spike.
*   **Scenario B (Breakout Capture)**: If liquidity is low, the bot enters "Stalking Mode" for 30 minutes. It only enters if a volume breakout ($10,000+ per minute) is detected. This captured the **NEOS** pump while skipping dozens of "dead" coins.

### 2. Tiered Trailing Stop (TTS)
Standard trailing stops get "shaken out" during a 1000% moonshot. Our TTS adapts its tightness based on current profit:
*   **0-30% Profit**: Tight protection (10% stop).
*   **30-100% Profit**: Moderate room (20% stop).
*   **100-500% Profit**: **Moonshot Mode** (25% stop) to handle extreme volatility without exiting prematurely.
*   **500%+ Profit**: Aggressive lock-in (15% stop).

### 3. Liquidity Validator (Anti-Scam)
Detects "Bid-Wall Pulling"—a common scam where market makers pull orders milliseconds before you buy.
*   Snapshots orderbook at **T+0, T+2, and T+5 seconds**.
*   Calculates a `pull_ratio`. If >50% of the wall disappears, the trade is flagged as **FAKE** and skipped.

---

## 🛠 Project Architecture

| Component | Responsibility |
| :--- | :--- |
| **`detector.py`** | 24/7 runner. Dual-path detection (REST + Listing Calendar). |
| **`collector.py`** | Spawns per-listing. Manages entry/exit logic and data snapshots. |
| **`liquidity_validator.py`** | Multi-snapshot orderbook depth analysis. |
| **`analyzer.py`** | Generates 6+ visual reports (Latency, Slippage, Pump Distributions). |
| **`trade_logger.py`** | Centralized audit log of every trade with millisecond latency tracking. |

---

## 💻 Tech Stack & Deployment
*   **Language**: Python 3.10+
*   **Async**: Multi-threaded architecture for parallel listing monitoring.
*   **Data**: Pandas, Matplotlib, SciPy for quantitative analysis.
*   **VPS**: Optimized for low-latency detection on AWS EC2 (Singapore Region).
*   **Logging**: Rotating logs for 24/7 stability.

---

## 📊 Sample Insights
The suite includes a built-in `analyzer.py` that generates professional performance charts:
*   **Pump Distribution**: Visualizing the "Average Alpha" of new listings.
*   **Liquidity vs. Performance**: Identifying the "Sweet Spot" for trade entries.
*   **Latency Audit**: Measuring the speed of the MEXC API vs. our execution.

---

## 🛡 Disclaimer
This software is for educational and data collection purposes. Trading cryptocurrencies involves significant risk. Always paper-trade before deploying real capital.

---
*Created by a developer passionate about quantitative finance and high-frequency trading.*
