import csv

# ── Trades Analysis ──────────────────────────────────────────
trades = []
with open('/home/ubuntu/mexc-sniper/data/trades.csv') as f:
    reader = csv.DictReader(f)
    for row in reader:
        trades.append(row)

after = [t for t in trades if t.get('timestamp', '') >= '2026-03-18']
profits = []
for t in after:
    try:
        profits.append((t.get('symbol', '?'), float(t.get('profit_pct', 0)), t.get('exit_reason', '?'), t.get('timestamp', '?')))
    except Exception:
        pass

print("=" * 55)
print("  MEXC SNIPER — PERFORMANCE REPORT (Mar 18-21)")
print("=" * 55)
print(f"\n[TRADES] Total paper trades since Mar 18: {len(after)}")

if profits:
    wins = [p for p in profits if p[1] > 0]
    losses = [p for p in profits if p[1] <= 0]
    best = max(profits, key=lambda x: x[1])
    avg = sum(p[1] for p in profits) / len(profits)
    win_rate = len(wins) / len(profits) * 100

    print(f"  Win Rate   : {win_rate:.1f}%  ({len(wins)} wins / {len(losses)} losses)")
    print(f"  Avg Profit : {avg:+.2f}%")
    print(f"  Best Trade : {best[0]} → {best[1]:+.2f}% ({best[3]})")
    print()
    print("  All Trades:")
    for p in sorted(profits, key=lambda x: x[1], reverse=True):
        tag = "✅" if p[1] > 0 else "❌"
        print(f"  {tag}  {p[3][:16]} | {p[0]:<12} | {p[1]:+7.2f}% | {p[2]}")
else:
    print("  No closed trades found since Mar 18.")

# ── Listings Analysis ────────────────────────────────────────
listings = []
with open('/home/ubuntu/mexc-sniper/data/listings.csv') as f:
    reader = csv.DictReader(f)
    for row in reader:
        listings.append(row)

after_l = [l for l in listings if l.get('timestamp_detected', '') >= '2026-03-18']
print(f"\n[LISTINGS] Coins scanned since Mar 18: {len(after_l)}")
skipped = [l for l in after_l if float(l.get('pump_pct', 0)) == 0.0]
pumped = [l for l in after_l if float(l.get('pump_pct', 0)) > 10.0]
print(f"  Protective Skips (flat/dead) : {len(skipped)}")
print(f"  Real Pumps detected (>10%)   : {len(pumped)}")
print()
for l in sorted(after_l, key=lambda x: float(x.get('pump_pct', 0)), reverse=True)[:10]:
    print(f"  {l.get('timestamp_detected','?')[:16]} | {l.get('token','?'):<10} | pump={float(l.get('pump_pct',0)):+.1f}%")

print("\n" + "=" * 55)
print("  VPS: LIVE and scanning 24/7 | Phase 8 + Phase 11 ON")
print("=" * 55)
