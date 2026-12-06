"""5️⃣ 약세장 인버스 vs A(5·10선 교차)·B(전날 고가 돌파→60선 이탈), 같은 KODEX 인버스 1분봉·1년.
5️⃣ 근사: 전날 코스피 52주 고점 −10% 밖 & 09:10 코스피 등락이 ±1σ(20일) 안(보통 날, 대금 상위 중앙값 기준은 생략)
→ 09:11 시가 매수, +5% 익절·−3% 손절(같은 봉이면 손절 먼저), 아니면 다음 날 09:00 시가."""
import warnings; warnings.filterwarnings("ignore")
from pathlib import Path
import duckdb, numpy as np, pandas as pd
exec(open(Path(__file__).parent / "regime.py", encoding="utf-8").read().split("S[\"그냥 들고 있기\"]")[0])
ix = duckdb.connect(str(ROOT / "data/index.duckdb"), read_only=True).sql(
    "select ts, close from idx_min where code='001' and strftime(ts,'%H:%M')='09:10'").df()
ix["d"] = pd.to_datetime(ix.ts).dt.date
kk = k.copy(); kk["ret"] = kk.close.pct_change(); kk["sig"] = kk.ret.rolling(20).std()
prev = kk.shift(1).set_index(kk.date)  # 전날까지 값
weak52 = {d: bool(prev.at[d, "close"] < prev.at[d, "hi250"] * 0.9) for d in kk.date if pd.notna(prev.at[d, "hi250"])}
z = {}
for _, r in ix.iterrows():
    if r.d in prev.index and pd.notna(prev.at[r.d, "sig"]):
        z[r.d] = (r.close / prev.at[r.d, "close"] - 1) / prev.at[r.d, "sig"]
normal = {d: -1 < v < 1 for d, v in z.items()}
m1 = m.copy(); m1["d"] = m1.index.date
days = sorted(set(m1.d))
def weak_inverse(gate):
    tr = []; i = 0
    while i < len(days):
        d = days[i]
        if not (gate.get(d, False) and normal.get(d, False)): i += 1; continue
        x = m1[m1.d == d]; x = x[x.index.time >= pd.Timestamp("09:11").time()]
        if x.empty: i += 1; continue
        px = x.open.iloc[0]; out = None
        for ts, r in x.iterrows():
            if r.low <= px * 0.97: out = (ts, -0.03); break
            if r.high >= px * 1.05: out = (ts, 0.05); break
        if out is None and i + 1 < len(days):
            nx = m1[m1.d == days[i + 1]]
            out = (nx.index[0], nx.open.iloc[0] / px - 1)
        if out: tr.append((x.index[0], out[0], out[1] - COST))
        i += 1  # 다음 날 09:00 에 팔았으면 그날 09:11 에 다시 살 수 있음
    return pd.DataFrame(tr, columns=["t0", "t1", "r"])
gate60 = gate_day["코스피 < 60일선"]
A = (cross("ma5", "ma10"), under("ma5", "ma10")); B = (b.close > b.pdh, b.close < b.ma60)
cases = {
    "5️⃣ 약세장 인버스 (자기 관문: 52주 고점 −10% 밖)": weak_inverse(weak52),
    "5️⃣ 약세장 인버스 + 코스피 < 60일선 관문": weak_inverse(gate60),
    "A 5·10선 교차 + 코스피 < 60일선": run_g(*A, False, gate60),
    "B 전날 고가 돌파→60선 이탈 + 코스피 < 60일선": run_g(*B, False, gate60),
    "A 5·10선 교차 + 52주 고점 −10% 밖": run_g(*A, False, weak52),
    "B 전날 고가 돌파→60선 이탈 + 52주 고점 −10% 밖": run_g(*B, False, weak52),
}
print("허용일: 52주−10%밖", sum(weak52.get(d, False) for d in days), "· 코스피<60일선", sum(gate60.get(d, False) for d in days),
      "· 5️⃣ 실제 판정(52주&보통날)", sum(weak52.get(d, False) and normal.get(d, False) for d in days), "/", len(days))
rows = []
for name, t in cases.items():
    t = t[t.t0 >= "2025-12-08"]
    eq = (1 + t.r).cumprod()
    m_ = t.groupby(t.t0.dt.to_period("M")).r.apply(lambda x: round(((1 + x).prod() - 1) * 100, 1))
    rows.append(dict(매매=name, 건수=len(t), 합계=round((eq.iloc[-1] - 1) * 100, 1), 평균=round(t.r.mean() * 100, 2),
                     승률=round((t.r > 0).mean() * 100), 낙폭=round((eq / eq.cummax() - 1).min() * 100, 1),
                     최고5건뺌=round(((1 + t.r.sort_values().iloc[:-5]).prod() - 1) * 100, 1),
                     차트기간=round(((1 + t[t.t0 >= "2026-11-11"].r).prod() - 1) * 100, 1),
                     달별=" ".join(f"{p.month}월{v:+}" for p, v in m_.items())))
R = pd.DataFrame(rows); R.to_csv(ROOT / "data/inverse_review/vs_weak.csv", index=False)
pd.set_option("display.width", 300); pd.set_option("display.max_colwidth", 120)
print(R.to_string(index=False))
