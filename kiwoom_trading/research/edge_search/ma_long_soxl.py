"""ma_long 결과를 SOXL 만으로 읽기 (2026-11-30 사용자 '오로지 SOXL 만 대상으로 해줘')."""
import os, pickle, sys
from collections import defaultdict
import numpy as np
from kiwoom_trading.research.edge_search.data import OUT
from kiwoom_trading.research.edge_search.ma_long import CUT

sys.stdout.reconfigure(encoding="utf-8")
res = pickle.load(open(os.path.join(OUT, "ma_long.pkl"), "rb"))
S = "SOXLUSDT"

def st(tr):
    if not tr:
        return None
    tr = sorted(tr)
    r = np.array([x[1] for x in tr])
    eq, pk, mdd = 1.0, 1.0, 0.0
    for x in r:
        eq *= 1 + x; pk = max(pk, eq); mdd = min(mdd, eq / pk - 1)
    days = defaultdict(float)
    for t, x, _ in tr:
        days[t // 86400000] += x
    top5 = sum(sorted(days.values(), reverse=True)[:5])
    h = len(r) // 2
    return dict(n=len(r), mean=r.mean() * 100, sum=r.sum() * 100, eq=eq, mdd=mdd * 100, win=(r > 0).mean() * 100,
                ex5=(r.sum() - top5) * 100, star=r[:h].sum() > 0 and r[h:].sum() > 0 and r.sum() - top5 > 0,
                hold=np.median([x[2] for x in tr]))

rows = []
for k, per in res.items():
    tr = per.get(S, [])
    a = st([x for x in tr if x[0] < CUT]); b = st([x for x in tr if x[0] >= CUT]); f = st(tr)
    if a and b and a["n"] >= 8 and b["n"] >= 5:
        rows.append((k, a, b, f))
print(f"SOXL 건수 충분 조합 {len(rows)}개: 앞 + {np.mean([r[1]['mean'] > 0 for r in rows]) * 100:.0f}% · 뒤 + {np.mean([r[2]['mean'] > 0 for r in rows]) * 100:.0f}% · 둘 다 + {np.mean([(r[1]['mean'] > 0) & (r[2]['mean'] > 0) for r in rows]) * 100:.0f}%")
rows.sort(key=lambda r: -r[1]["mean"])
for N in (10, 30, 100):
    top = rows[:N]
    print(f"  앞 상위 {N}개 중 뒤 + : {sum(r[2]['mean'] > 0 for r in top)}/{N} (뒤 평균 {np.mean([r[2]['mean'] for r in top]):+.2f}%)")
bot = rows[-100:]
print(f"  앞 하위 100개 중 뒤 + : {sum(r[2]['mean'] > 0 for r in bot)}/100 (뒤 평균 {np.mean([r[2]['mean'] for r in bot]):+.2f}%)")

good = [r for r in rows if r[1]["mean"] > 0 and r[2]["mean"] > 0 and r[3]["star"]]
good.sort(key=lambda r: -min(r[1]["mean"], r[2]["mean"]))
print(f"\n앞·뒤 모두 + & 전체 ★ : {len(good)}개 (위 = 앞·뒤 중 나쁜 쪽이 큰 순)")
print(f"{'시간봉':<5}{'진입':<18}{'거르기':<10}{'청산':<8}{'앞':>13}{'뒤':>13}{'전체 건':>7}{'복리':>7}{'낙폭':>6}{'승률':>6}{'최고5일빼면':>10}{'보유봉':>6}")
for k, a, b, f in good[:25]:
    print(f"{k[0]:<5}{k[1]:<18}{k[2]:<10}{k[3]:<8}{a['n']:>4}건{a['mean']:>+6.2f}%{b['n']:>4}건{b['mean']:>+6.2f}%{f['n']:>7}{f['eq']:>6.2f}x{f['mdd']:>5.0f}%{f['win']:>5.0f}%{f['ex5']:>+9.1f}%{f['hold']:>6.0f}")
# 진입·거르기 묶음별로 몇 개 청산·시간봉에서 + 인지 (이웃 일관성)
grp = defaultdict(list)
for k, a, b, f in rows:
    grp[(k[1], k[2])].append(a["mean"] > 0 and b["mean"] > 0)
print("\n진입·거르기 묶음별 '앞·뒤 모두 +' 비율 (시간봉×청산 이웃 중), 상위:")
for (en, fl), v in sorted(grp.items(), key=lambda x: -np.mean(x[1]))[:12]:
    print(f"  {en:<18}{fl:<10} {sum(v)}/{len(v)}")
