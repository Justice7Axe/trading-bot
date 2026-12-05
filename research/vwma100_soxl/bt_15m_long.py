"""15분봉 VWMA100 돌파 — 상장(2026-05-15)부터 전체 기간 (수수료 0.05%/회 + 펀딩 포함)."""
import csv, sys, time
from collections import defaultdict
sys.path.insert(0, r"D:\Ellie\trading")
from kiwoom_trading.strategies.crypto_align.core import load_funding, funding_sum

FEE = 0.0005
rows = list(csv.DictReader(open(r"D:\Ellie\trading\data\crypto_paper\SOXLUSDT\klines_15m.csv")))
t = [int(r["t"]) for r in rows]; o = [float(r["o"]) for r in rows]; c = [float(r["c"]) for r in rows]; v = [float(r["v"]) for r in rows]
N = 100
vw = [None] * len(c); pv = vv = 0.0
for i in range(len(c)):
    pv += c[i] * v[i]; vv += v[i]
    if i >= N: pv -= c[i - N] * v[i - N]; vv -= v[i - N]
    if i >= N - 1: vw[i] = pv / vv
rates = load_funding("SOXLUSDT")
mon = lambda ms: time.strftime("%Y-%m", time.gmtime(ms / 1000 + 9 * 3600))

def run(mode):
    pos = 0; ent = et = 0; tr = []
    for j in range(N, len(c) - 1):
        up = c[j - 1] <= vw[j - 1] and c[j] > vw[j]
        dn = c[j - 1] >= vw[j - 1] and c[j] < vw[j]
        px, tt = o[j + 1], t[j + 1]
        if pos and ((pos == 1 and dn) or (pos == -1 and up)):
            f = funding_sum(rates, et, tt) * pos
            tr.append((tt, pos * (px / ent - 1) - FEE * (1 + px / ent) - f)); pos = 0
        if not pos:
            if up and mode in ("long", "both"): pos, ent, et = 1, px, tt
            elif dn and mode in ("short", "both"): pos, ent, et = -1, px, tt
    return tr

def summ(tr):
    eq = peak = 1.0; mdd = 0
    for _, g in tr:
        eq *= 1 + g; peak = max(peak, eq); mdd = min(mdd, eq / peak - 1)
    w = [g for _, g in tr if g > 0]; l = [g for _, g in tr if g <= 0]
    return len(tr), eq - 1, len(w) / max(1, len(tr)), (sum(w) / -sum(l) if l else 0), mdd

print(f"기간 {mon(t[N])} ~ {mon(t[-1])}, 가격 {c[N]:.2f} → {c[-1]:.2f}")
for mode in ["long", "short", "both"]:
    tr = run(mode); n, r, w, pf, mdd = summ(tr)
    print(f"\n[{mode}] {n}건 복리 {r*100:+.1f}% 승률 {w*100:.0f}% PF {pf:.2f} 최대낙폭 {mdd*100:.1f}%")
    bym = defaultdict(list)
    for x in tr: bym[mon(x[0])].append(x)
    for m in sorted(bym):
        n, r, w, pf, mdd = summ(bym[m]); print(f"  {m} {n:3}건 {r*100:+7.1f}% 승률 {w*100:3.0f}% PF {pf:.2f}")
