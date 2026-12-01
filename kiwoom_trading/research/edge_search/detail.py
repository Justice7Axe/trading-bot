"""후보 3개 종목별 상세 — 건당·★·최악 1건·보유 중 최대 역행(SOXL)."""
import os, pickle, sys
from collections import defaultdict
import numpy as np
from kiwoom_trading.research.edge_search.data import OUT
from kiwoom_trading.research.edge_search.scan import COST, ev, D

sys.stdout.reconfigure(encoding="utf-8")
res = pickle.load(open(os.path.join(OUT, "scan.pkl"), "rb"))
for k in ["주말 롱 (금 마감→월 시작)", "갭 −1%↓ 따라 숏", "1시간 돈치안 20 추세 롱만"]:
    print(f"■ {k}")
    wk = defaultdict(list)
    for s, tr in res[k].items():
        e = ev(tr)
        r = np.array([x[1] for x in tr]) - COST
        print(f"  {s[:-4]:<6} 건 {e['n']:>3} 건당 {e['mean']:+.2f}% 합 {e['sum']:+6.1f}% 앞 {e['a']:+6.1f} 뒤 {e['b']:+6.1f} 최고5일빼면 {e['ex5']:+6.1f} 최악 {r.min()*100:+.1f}% {'★' if e['star'] else ''}")
        for t, x in tr:
            wk[t // (7 * 86_400_000)].append(x - COST)
    w = np.array([np.mean(v) for v in wk.values() if len(v) >= 5])
    print(f"  주 단위 바스켓: 주 {len(w)} 평균 {w.mean()*100:+.2f}% t {w.mean()/(w.std(ddof=1)/np.sqrt(len(w))):.1f}")
# SOXL 주말 보유 중 최대 역행
d = D("SOXLUSDT")
mae = []
for t, x in res["주말 롱 (금 마감→월 시작)"]["SOXLUSDT"]:
    i = int(np.searchsorted(d.t, t))
    j = i + 1
    while j < d.n and not (d.wd[j] == 0 and d.mins[j] >= 570):
        j += 1
    mae.append((d.l[i:j].min() / d.o[i] - 1) * 100)
print("SOXL 주말 보유 중 최대 역행(%):", np.round(sorted(mae)[:5], 1), "중앙", round(float(np.median(mae)), 1))
