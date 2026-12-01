"""ma_long 결과 읽기 — 앞(찾기)에서 고른 것이 뒤(확인)에서도 버티나."""
import os, pickle, sys
from collections import defaultdict
import numpy as np
from kiwoom_trading.research.edge_search.data import OUT, BASKET, load
from kiwoom_trading.research.edge_search.ma_long import CUT

sys.stdout.reconfigure(encoding="utf-8")
res = pickle.load(open(os.path.join(OUT, "ma_long.pkl"), "rb"))

def agg(per, lo, hi, only=None):
    r = [x[1] for s, v in per.items() if (only is None or s == only) for x in v if lo <= x[0] < hi]
    return (len(r), np.mean(r) * 100 if r else np.nan, np.sum(r) * 100 if r else 0.0)

def week_t(per, lo, hi):
    wk = defaultdict(list)
    for s, v in per.items():
        for t, r, _ in v:
            if lo <= t < hi:
                wk[t // (7 * 86400000)].append(r)
    w = np.array([np.mean(x) for x in wk.values()])
    return w.mean() / (w.std(ddof=1) / np.sqrt(len(w))) if len(w) > 3 and w.std() > 0 else np.nan

INF = 10 ** 15
rows = []
for k, per in res.items():
    nI, mI, _ = agg(per, 0, CUT)
    nO, mO, _ = agg(per, CUT, INF)
    sI = agg(per, 0, CUT, "SOXLUSDT")
    sO = agg(per, CUT, INF, "SOXLUSDT")
    posO = sum(1 for s in BASKET if agg(per, CUT, INF, s)[2] > 0 and agg(per, CUT, INF, s)[0] > 0)
    hold = np.median([x[2] for v in per.values() for x in v]) if nI else np.nan
    rows.append((k, nI, mI, nO, mO, sI, sO, posO, hold))
ok = [r for r in rows if r[1] >= 60 and r[3] >= 40]
print(f"조합 {len(rows)}개 중 건수 충분 {len(ok)}개. 앞 기간 바스켓 건당 + 비율 {np.mean([r[2] > 0 for r in ok]) * 100:.0f}%, 뒤 기간 + 비율 {np.mean([r[4] > 0 for r in ok]) * 100:.0f}%")
ok.sort(key=lambda r: -r[2])
top = ok[:30]
print(f"앞 기간 상위 30개 중 뒤 기간 바스켓 + : {sum(r[4] > 0 for r in top)}/30, 뒤 SOXL + : {sum((r[6][1] or -1) > 0 for r in top)}/30")
print(f"\n{'시간봉':<5}{'진입':<18}{'거르기':<10}{'청산':<8}{'앞 건':>6}{'앞%':>7}{'뒤 건':>6}{'뒤%':>7} | {'SOXL 앞':>11}{'SOXL 뒤':>11} | 뒤+종목 보유봉")
for k, nI, mI, nO, mO, sI, sO, posO, hold in top[:25]:
    f = lambda x: f"{x[0]}건{x[1]:+.2f}" if x[0] else "0건"
    print(f"{k[0]:<5}{k[1]:<18}{k[2]:<10}{k[3]:<8}{nI:>6}{mI:>+7.2f}{nO:>6}{mO:>+7.2f} | {f(sI):>11}{f(sO):>11} | {posO:>2}/14 {hold:.0f}")
# 양쪽 다 + 이고 SOXL 양쪽 + 인 것
both = [r for r in ok if r[2] > 0 and r[4] > 0 and r[5][0] >= 5 and r[6][0] >= 3 and r[5][1] > 0 and r[6][1] > 0]
both.sort(key=lambda r: -(min(r[2], r[4])))
print(f"\n앞·뒤 바스켓 모두 + & SOXL 앞·뒤 모두 + : {len(both)}개")
for k, nI, mI, nO, mO, sI, sO, posO, hold in both[:15]:
    t = week_t(res[k], 0, INF)
    print(f"  {k[0]:<5}{k[1]:<18}{k[2]:<10}{k[3]:<8} 앞 {nI}건 {mI:+.2f}% · 뒤 {nO}건 {mO:+.2f}% | SOXL 앞 {sI[0]}건 {sI[1]:+.2f}% 뒤 {sO[0]}건 {sO[1]:+.2f}% | 뒤+ {posO}/14 | 주 t {t:.1f} | 보유 {hold:.0f}봉")
# 보유 기준: 앞·뒤 각 기간 바스켓 단순 보유
print("\n단순 보유(1배) 기간 수익: ", end="")
for s in BASKET:
    d = load(s); t, c = d["t"], d["c"]
    i = np.searchsorted(t, CUT)
    print(f"{s[:-4]} 앞{(c[i]/c[0]-1)*100:+.0f}% 뒤{(c[-1]/c[i]-1)*100:+.0f}%", end=" · ")
print()
