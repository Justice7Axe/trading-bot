"""하루 끝내기(5️⃣ 약세장 인버스) ↔ 계속 가져가기(5·10선 교차)를 전날 코스피 일봉 기준으로 날마다 하나만 고르는 합친 매매."""
import warnings, os; warnings.filterwarnings("ignore")
from pathlib import Path
import numpy as np, pandas as pd
ROOT_ = Path(__file__).resolve().parents[2]
os.chdir(ROOT_)
__file__ = str(ROOT_ / "research" / "inverse_review" / "vs_weak.py")
exec(open(__file__, encoding="utf-8").read().split("cases = {")[0])
kk["ma60"] = kk.close.rolling(60).mean()
kk["er10"] = (kk.close - kk.close.shift(10)).abs() / kk.close.diff().abs().rolling(10).sum()
kk["er20"] = (kk.close - kk.close.shift(20)).abs() / kk.close.diff().abs().rolling(20).sum()
kk["volr"] = kk.sig / kk.sig.rolling(120, min_periods=60).median()
kk["gap60"] = kk.close / kk.ma60 - 1
kk["slope20"] = kk.ma20 / kk.ma20.shift(5) - 1
P = kk.shift(1).set_index(kk.date)  # 전날 값
def comp(t): return (1 + t.r).prod() - 1
def stats(t):
    t = t[t.t0 >= "2025-12-08"].sort_values("t0")
    if t.empty: return dict(건수=0)
    eq = (1 + t.r).cumprod(); h1 = t[t.t0 < "2026-10-01"]; h2 = t[t.t0 >= "2026-10-01"]
    return dict(건수=len(t), 합계=round(comp(t) * 100, 1), 낙폭=round((eq / eq.cummax() - 1).min() * 100, 1),
                 앞_7_9월=round(comp(h1) * 100, 1), 뒤_10_12월=round(comp(h2) * 100, 1),
                 최고5뺌=round(((1 + t.r.sort_values().iloc[:-5]).prod() - 1) * 100, 1))
A = (cross("ma5", "ma10"), under("ma5", "ma10"))
def combo(selA):   # selA: dict day->True(계속 가져가기) / False(하루 끝내기)
    gA = {d: gate60.get(d, False) and selA.get(d, False) for d in days}
    gW = {d: weak52.get(d, False) and not selA.get(d, True) for d in days}
    return pd.concat([run_g(*A, False, gA), weak_inverse(gW)])
rows = []
tA, tW = run_g(*A, False, gate60), weak_inverse(weak52)
rows.append(dict(방법="5·10선 교차만 (전액)", **stats(tA)))
rows.append(dict(방법="5️⃣ 약세장 인버스만 (전액)", **stats(tW)))
half = pd.concat([tA.assign(r=tA.r / 2), tW.assign(r=tW.r / 2)])  # 반씩 (어림: 각 매매 손익의 절반)
rows.append(dict(방법="반씩 따로 (어림)", **stats(half)))
crit = {
    "변동성(20일σ÷평소)": "volr", "추세 효율 10일": "er10", "추세 효율 20일": "er20",
    "60선 아래 깊이": "gap60", "20선 기울기(5일)": "slope20",
}
for cn, col in crit.items():
    v = P[col]
    for q in (0.33, 0.5, 0.67):
        th = v[(P.index >= pd.Timestamp("2025-06-01").date())].quantile(q)  # 기준값은 분포에서 고름(사후 선택 주의)
        for hi_is_A in (True, False):
            sel = {d: (bool(v.get(d) >= th) if hi_is_A else bool(v.get(d) < th)) if pd.notna(v.get(d)) else True for d in days}
            nA = sum(sel[d] and (gate60.get(d) or weak52.get(d)) for d in days)
            rows.append(dict(방법=f"{cn} {'≥' if hi_is_A else '<'} {th:.3f} → 계속 가져가기", A일=nA, **stats(combo(sel))))
R = pd.DataFrame(rows)
pd.set_option("display.width", 250); pd.set_option("display.max_rows", 100)
print(R.head(3).to_string(index=False))
print(R.iloc[3:].sort_values("합계", ascending=False).head(12).to_string(index=False))
print("\n앞·뒤 둘 다 두 무기 반씩보다 좋은 것:")
hb = R.iloc[2]
print(R.iloc[3:][(R.앞_7_9월 > hb.앞_7_9월) & (R.뒤_10_12월 > hb.뒤_10_12월)].sort_values("합계", ascending=False).to_string(index=False))
R.to_csv(ROOT_ / "data" / "inverse_review" / "switch.csv", index=False)

# 단순 기준: 전날 코스피가 60일선 대비 th 아래면 계속 가져가기(✂️), 위인데 52주 −10% 밖 조정장이면 하루 끝내기(5️⃣)
g = P.gap60
for th in (0.0, 0.01, 0.02, 0.032, 0.05):
    sel = {d: bool(g.get(d) < th) if pd.notna(g.get(d)) else True for d in days}
    print(f"60선 대비 < {th:+.0%} → 계속 가져가기:", stats(combo(sel)))
