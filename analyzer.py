"""
analyzer.py — MEXC Listing Pattern Analyzer

Reads data/listings.csv and data/trades.csv (built up over 2-3 weeks)
and generates charts + a printed summary table.

Usage:
    python analyzer.py                          # Use default CSV paths
    python analyzer.py --csv data/listings.csv  # Custom path
    python analyzer.py --trades data/trades.csv
    python analyzer.py --csv data/sample.csv --no-charts   # Text only
"""

import argparse
import os
import sys
import logging
from datetime import datetime

import pandas as pd
import matplotlib
matplotlib.use("Agg")   # Non-interactive backend — safe for VPS/headless
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
from scipy import stats

import config

log = logging.getLogger("analyzer")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")


ASIA_HOURS   = range(0, 8)     # UTC 00:00–07:59
EUROPE_HOURS = range(8, 16)    # UTC 08:00–15:59
US_HOURS     = range(16, 24)   # UTC 16:00–23:59


def _session(utc_hour: int) -> str:
    if utc_hour in ASIA_HOURS:   return "Asia"
    if utc_hour in EUROPE_HOURS: return "Europe"
    return "US"


# ─────────────────────────────────────────────
# LOAD DATA
# ─────────────────────────────────────────────

def load_listings(csv_path: str) -> pd.DataFrame:
    if not os.path.isfile(csv_path):
        print(f"[ERROR] listings CSV not found: {csv_path}")
        sys.exit(1)

    df = pd.read_csv(csv_path)

    # Coerce numeric columns
    numeric_cols = [
        "first_trade_price", "price_after_10s", "price_after_30s",
        "price_after_60s", "price_after_5m", "peak_price",
        "time_to_peak_s", "pump_pct", "volume_5m_usdt",
        "bid_depth_t0_usd", "bid_depth_t5_usd", "pull_ratio",
        "orderbook_liquidity_usd",
    ]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    # Parse timestamp
    if "timestamp_detected" in df.columns:
        df["timestamp_dt"] = pd.to_datetime(df["timestamp_detected"], errors="coerce")
        df["utc_hour"]     = df["timestamp_dt"].dt.hour
        df["session"]      = df["utc_hour"].map(_session)
    else:
        df["utc_hour"] = 0
        df["session"]  = "Unknown"

    # Make sure pump_pct is computed if missing
    if "pump_pct" not in df.columns or df["pump_pct"].isna().all():
        if "peak_price" in df.columns and "first_trade_price" in df.columns:
            df["pump_pct"] = (df["peak_price"] - df["first_trade_price"]) / df["first_trade_price"] * 100

    # liquidity_real as bool
    if "liquidity_real" in df.columns:
        df["liquidity_real"] = df["liquidity_real"].map(
            lambda x: True if str(x).strip().lower() == "true" else False
        )

    print(f"[INFO] Loaded {len(df)} listings from {csv_path}")
    return df


def load_trades(csv_path: str) -> pd.DataFrame:
    if not os.path.isfile(csv_path):
        print(f"[WARN] trades CSV not found: {csv_path} — skipping trade analysis")
        return pd.DataFrame()

    df = pd.read_csv(csv_path)
    numeric_cols = ["entry_price", "fill_price", "exit_price", "profit_pct",
                    "execution_latency_ms", "slippage_pct", "pull_ratio"]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    df["liquidity_real"] = df["liquidity_real"].map(
        lambda x: True if str(x).strip().lower() == "true" else False
    ) if "liquidity_real" in df.columns else True

    print(f"[INFO] Loaded {len(df)} trade records from {csv_path}")
    return df


# ─────────────────────────────────────────────
# SUMMARY TABLE
# ─────────────────────────────────────────────

def print_summary(df: pd.DataFrame, trades_df: pd.DataFrame):
    sep = "=" * 60

    print(f"\n{sep}")
    print("  MEXC NEW LISTING ANALYSIS REPORT")
    print(f"  Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    print(sep)

    # Basic stats
    n = len(df)
    if n == 0:
        print("  No data to analyze yet.")
        return

    pump = df["pump_pct"].dropna()
    print(f"\n  Total listings collected : {n}")
    print(f"  Avg pump (launch→peak)  : {pump.mean():.1f}%")
    print(f"  Median pump             : {pump.median():.1f}%")
    print(f"  Max pump                : {pump.max():.1f}%")
    print(f"  Min pump                : {pump.min():.1f}%")
    print(f"  Listings with >100% pump: {(pump > 100).sum()}")
    print(f"  Listings with >50% pump : {(pump > 50).sum()}")
    print(f"  Listings with <10% pump : {(pump < 10).sum()}")

    # Time to peak
    ttp = df["time_to_peak_s"].dropna()
    if not ttp.empty:
        print(f"\n  ── Time to Peak ──")
        print(f"  Avg time to peak        : {ttp.mean():.0f}s ({ttp.mean()/60:.1f}m)")
        print(f"  Median time to peak     : {ttp.median():.0f}s")
        print(f"  Peak within 60s         : {(ttp <= 60).sum()} / {len(ttp)}")
        print(f"  Peak within 3m          : {(ttp <= 180).sum()} / {len(ttp)}")

    # Session breakdown
    if "session" in df.columns:
        print(f"\n  ── Session Breakdown ──")
        for session in ["Asia", "Europe", "US"]:
            sub = df[df["session"] == session]["pump_pct"].dropna()
            if not sub.empty:
                print(f"  {session:<10}: {len(sub)} listings  avg pump {sub.mean():.1f}%  median {sub.median():.1f}%")

    # Liquidity split
    if "liquidity_real" in df.columns:
        real   = df[df["liquidity_real"] == True]["pump_pct"].dropna()
        fake   = df[df["liquidity_real"] == False]["pump_pct"].dropna()
        print(f"\n  ── Liquidity Quality Split ──")
        print(f"  Real liquidity listings : {len(real)}  avg pump {real.mean():.1f}%" if not real.empty else "  Real liquidity listings : 0")
        print(f"  Fake liquidity listings : {len(fake)}  avg pump {fake.mean():.1f}%" if not fake.empty else "  Fake liquidity listings : 0")
        fake_rate = len(fake) / n * 100 if n > 0 else 0
        print(f"  Fake liquidity rate     : {fake_rate:.1f}% of all listings")

    # Correlation: liquidity depth vs pump
    if "orderbook_liquidity_usd" in df.columns and "pump_pct" in df.columns:
        sub = df[["orderbook_liquidity_usd", "pump_pct"]].dropna()
        if len(sub) >= 5:
            r, p = stats.pearsonr(sub["orderbook_liquidity_usd"], sub["pump_pct"])
            print(f"\n  ── Liquidity vs Pump Correlation ──")
            print(f"  Pearson r = {r:.3f}  (p = {p:.4f})")
            if r < -0.3:
                print("  → Strong negative: low liquidity → bigger pumps ✓")
            elif abs(r) < 0.15:
                print("  → Weak/no correlation")
            else:
                print("  → Positive: higher liquidity → bigger pumps")

    # Volume vs pump
    if "volume_5m_usdt" in df.columns and "pump_pct" in df.columns:
        sub = df[["volume_5m_usdt", "pump_pct"]].dropna()
        if len(sub) >= 5:
            r, p = stats.pearsonr(sub["volume_5m_usdt"], sub["pump_pct"])
            print(f"\n  ── Volume (5m) vs Pump Correlation ──")
            print(f"  Pearson r = {r:.3f}  (p = {p:.4f})")

    # Trade stats
    if not trades_df.empty:
        print(f"\n  ── Trade Journal Stats ──")
        print(f"  Total trades logged     : {len(trades_df)}")
        
        # Exit reason breakdown
        if "exit_reason" in trades_df.columns:
            reasons = trades_df["exit_reason"].value_counts()
            print("\n  Exit Reasons:")
            for reason, count in reasons.items():
                print(f"    - {reason:<25}: {count}")

        latency = trades_df["execution_latency_ms"].dropna()
        if not latency.empty:
            print(f"\n  Avg latency (detect→fill): {latency.mean():.0f}ms")
            print(f"  Median latency           : {latency.median():.0f}ms")
        
        profit = trades_df["profit_pct"].dropna()
        if not profit.empty:
            winners = (profit > 0).sum()
            print(f"  Win rate                 : {winners}/{len(profit)} ({winners/len(profit)*100:.0f}%)")
            print(f"  Avg profit               : {profit.mean():.2f}%")
            print(f"  Best trade               : {profit.max():.2f}%")
            print(f"  Worst trade              : {profit.min():.2f}%")

    print(f"\n{sep}\n")


# ─────────────────────────────────────────────
# CHARTS
# ─────────────────────────────────────────────

COLORS = {
    "primary":   "#00d4aa",
    "secondary": "#ff6b35",
    "real":      "#26de81",
    "fake":      "#fc5c65",
    "bg":        "#1a1a2e",
    "grid":      "#2d2d4e",
    "text":      "#e0e0e0",
}

def _style_ax(ax, title: str):
    ax.set_facecolor(COLORS["bg"])
    ax.tick_params(colors=COLORS["text"])
    ax.xaxis.label.set_color(COLORS["text"])
    ax.yaxis.label.set_color(COLORS["text"])
    ax.title.set_color(COLORS["text"])
    ax.set_title(title, fontsize=11, pad=10)
    ax.grid(True, color=COLORS["grid"], linewidth=0.5)
    for spine in ax.spines.values():
        spine.set_edgecolor(COLORS["grid"])


def generate_charts(df: pd.DataFrame, trades_df: pd.DataFrame, charts_dir: str):
    os.makedirs(charts_dir, exist_ok=True)
    plt.rcParams.update({
        "figure.facecolor": COLORS["bg"],
        "text.color":       COLORS["text"],
        "font.family":      "DejaVu Sans",
        "font.size":        10,
    })

    charts_saved = []

    # ── Chart 1: Pump % Distribution
    pump = df["pump_pct"].dropna()
    if not pump.empty:
        fig, ax = plt.subplots(figsize=(10, 5))
        ax.set_facecolor(COLORS["bg"])
        ax.hist(pump, bins=30, color=COLORS["primary"], edgecolor=COLORS["grid"], alpha=0.85)
        ax.axvline(pump.median(), color=COLORS["secondary"], linestyle="--", linewidth=2,
                   label=f"Median {pump.median():.1f}%")
        ax.axvline(pump.mean(), color="#f7d794", linestyle=":", linewidth=2,
                   label=f"Mean {pump.mean():.1f}%")
        _style_ax(ax, "Pump % Distribution — Launch to Peak")
        ax.set_xlabel("Pump % (launch → peak)")
        ax.set_ylabel("Number of Listings")
        ax.legend(facecolor=COLORS["grid"], labelcolor=COLORS["text"])
        path = os.path.join(charts_dir, "1_pump_distribution.png")
        fig.tight_layout()
        fig.savefig(path, dpi=150)
        plt.close(fig)
        charts_saved.append(path)
        print(f"  [CHART] Saved: {path}")

    # ── Chart 2: Liquidity vs Pump %
    if "orderbook_liquidity_usd" in df.columns and "pump_pct" in df.columns:
        sub = df[["orderbook_liquidity_usd", "pump_pct", "liquidity_real"]].dropna()
        if len(sub) >= 3:
            fig, ax = plt.subplots(figsize=(10, 5))
            ax.set_facecolor(COLORS["bg"])
            real  = sub[sub["liquidity_real"] == True]
            fake  = sub[sub["liquidity_real"] == False]
            ax.scatter(real["orderbook_liquidity_usd"], real["pump_pct"],
                       color=COLORS["real"], alpha=0.75, s=60, label="Real Liquidity")
            ax.scatter(fake["orderbook_liquidity_usd"], fake["pump_pct"],
                       color=COLORS["fake"], alpha=0.75, s=60, marker="x", label="Fake Liquidity")
            # Trend line
            if len(sub) >= 5:
                slope, intercept, *_ = stats.linregress(
                    sub["orderbook_liquidity_usd"], sub["pump_pct"])
                x_range = pd.Series([sub["orderbook_liquidity_usd"].min(),
                                     sub["orderbook_liquidity_usd"].max()])
                ax.plot(x_range, slope * x_range + intercept,
                        color="#f7d794", linewidth=1.5, linestyle="--", label="Trend")
            _style_ax(ax, "Orderbook Liquidity vs Pump %")
            ax.set_xlabel("Bid-side Liquidity at t+5m (USD)")
            ax.set_ylabel("Pump % (launch → peak)")
            ax.legend(facecolor=COLORS["grid"], labelcolor=COLORS["text"])
            path = os.path.join(charts_dir, "2_liquidity_vs_pump.png")
            fig.tight_layout()
            fig.savefig(path, dpi=150)
            plt.close(fig)
            charts_saved.append(path)
            print(f"  [CHART] Saved: {path}")

    # ── Chart 3: Time to Peak Histogram
    ttp = df["time_to_peak_s"].dropna()
    if not ttp.empty:
        fig, ax = plt.subplots(figsize=(10, 5))
        ax.set_facecolor(COLORS["bg"])
        ax.hist(ttp, bins=30, color="#a29bfe", edgecolor=COLORS["grid"], alpha=0.85)
        ax.axvline(60,  color=COLORS["secondary"], linestyle="--", linewidth=1.5, label="60s")
        ax.axvline(180, color="#f7d794",           linestyle="--", linewidth=1.5, label="3m")
        ax.axvline(ttp.median(), color=COLORS["primary"], linestyle="-",
                   linewidth=2, label=f"Median {ttp.median():.0f}s")
        _style_ax(ax, "Time to Peak Histogram")
        ax.set_xlabel("Seconds after launch")
        ax.set_ylabel("Number of Listings")
        ax.legend(facecolor=COLORS["grid"], labelcolor=COLORS["text"])
        path = os.path.join(charts_dir, "3_time_to_peak.png")
        fig.tight_layout()
        fig.savefig(path, dpi=150)
        plt.close(fig)
        charts_saved.append(path)
        print(f"  [CHART] Saved: {path}")

    # ── Chart 4: Session Breakdown
    if "session" in df.columns:
        session_stats = df.groupby("session")["pump_pct"].agg(["mean", "median", "count"]).reset_index()
        session_stats = session_stats.sort_values("mean", ascending=True)
        if not session_stats.empty:
            fig, ax = plt.subplots(figsize=(8, 4))
            ax.set_facecolor(COLORS["bg"])
            colors = [COLORS["primary"], COLORS["secondary"], "#a29bfe"]
            bars = ax.barh(session_stats["session"], session_stats["mean"],
                           color=colors[:len(session_stats)], edgecolor=COLORS["grid"], alpha=0.85)
            for bar, (_, row) in zip(bars, session_stats.iterrows()):
                ax.text(bar.get_width() + 0.5, bar.get_y() + bar.get_height() / 2,
                        f"n={int(row['count'])}  median={row['median']:.0f}%",
                        va="center", color=COLORS["text"], fontsize=9)
            _style_ax(ax, "Avg Pump % by Trading Session")
            ax.set_xlabel("Average Pump %")
            path = os.path.join(charts_dir, "4_session_breakdown.png")
            fig.tight_layout()
            fig.savefig(path, dpi=150)
            plt.close(fig)
            charts_saved.append(path)
            print(f"  [CHART] Saved: {path}")

    # ── Chart 5: Volume vs Pump %
    if "volume_5m_usdt" in df.columns and "pump_pct" in df.columns:
        sub = df[["volume_5m_usdt", "pump_pct", "liquidity_real"]].dropna()
        if len(sub) >= 3:
            fig, ax = plt.subplots(figsize=(10, 5))
            ax.set_facecolor(COLORS["bg"])
            colors_p = [COLORS["real"] if r else COLORS["fake"] for r in sub["liquidity_real"]]
            ax.scatter(sub["volume_5m_usdt"], sub["pump_pct"],
                       c=colors_p, alpha=0.75, s=60)
            from matplotlib.lines import Line2D
            legend_elements = [
                Line2D([0], [0], marker="o", color="w", markerfacecolor=COLORS["real"],  label="Real Liq"),
                Line2D([0], [0], marker="o", color="w", markerfacecolor=COLORS["fake"], label="Fake Liq"),
            ]
            ax.legend(handles=legend_elements, facecolor=COLORS["grid"], labelcolor=COLORS["text"])
            _style_ax(ax, "5m Volume vs Pump %")
            ax.set_xlabel("Volume in first 5 minutes (USDT)")
            ax.set_ylabel("Pump %")
            path = os.path.join(charts_dir, "5_volume_vs_pump.png")
            fig.tight_layout()
            fig.savefig(path, dpi=150)
            plt.close(fig)
            charts_saved.append(path)
            print(f"  [CHART] Saved: {path}")

    # ── Chart 6: Trade Log — Latency & Slippage
    if not trades_df.empty and "execution_latency_ms" in trades_df.columns:
        latency = trades_df["execution_latency_ms"].dropna()
        profit  = trades_df["profit_pct"].dropna()
        if not latency.empty:
            fig, axes = plt.subplots(1, 2, figsize=(14, 5))
            ax1, ax2 = axes
            # Latency distribution
            ax1.set_facecolor(COLORS["bg"])
            ax1.hist(latency, bins=20, color=COLORS["secondary"], edgecolor=COLORS["grid"], alpha=0.85)
            ax1.axvline(latency.median(), color=COLORS["primary"], linestyle="--",
                        linewidth=2, label=f"Median {latency.median():.0f}ms")
            _style_ax(ax1, "Execution Latency Distribution")
            ax1.set_xlabel("Latency (ms)")
            ax1.set_ylabel("Trades")
            ax1.legend(facecolor=COLORS["grid"], labelcolor=COLORS["text"])
            # Profit distribution
            if not profit.empty:
                ax2.set_facecolor(COLORS["bg"])
                colors_p = [COLORS["real"] if p >= 0 else COLORS["fake"] for p in profit]
                ax2.bar(range(len(profit)), profit.values, color=colors_p, alpha=0.8)
                ax2.axhline(0, color=COLORS["text"], linewidth=0.8)
                _style_ax(ax2, "Trade Profit % per Trade")
                ax2.set_xlabel("Trade Index")
                ax2.set_ylabel("Profit %")
            path = os.path.join(charts_dir, "6_trade_log_analysis.png")
            fig.tight_layout()
            fig.savefig(path, dpi=150)
            plt.close(fig)
            charts_saved.append(path)
            print(f"  [CHART] Saved: {path}")

    return charts_saved


# ─────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="MEXC Listing Pattern Analyzer")
    parser.add_argument("--csv",        default=config.LISTINGS_CSV, help="Path to listings.csv")
    parser.add_argument("--trades",     default=config.TRADES_CSV,   help="Path to trades.csv")
    parser.add_argument("--no-charts",  action="store_true",          help="Skip chart generation")
    parser.add_argument("--charts-dir", default=config.CHARTS_DIR,   help="Output dir for charts")
    args = parser.parse_args()

    df       = load_listings(args.csv)
    trades   = load_trades(args.trades)

    print_summary(df, trades)

    if not args.no_charts:
        print("\n  Generating charts...\n")
        saved = generate_charts(df, trades, args.charts_dir)
        if saved:
            print(f"\n  ✅ {len(saved)} charts saved to {args.charts_dir}\n")
        else:
            print("  ⚠️  Not enough data yet for charts (need at least 3–5 listings).\n")


if __name__ == "__main__":
    main()
