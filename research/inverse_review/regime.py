"""KODEX 인버스 10분봉 매매 + 큰 틀 시장 상황 관문(전날 코스피 일봉으로 판정 → 그날만 매매 허용).
관문이 닫힌 날엔 새로 안 사고, 들고 있던 것은 그날 첫 봉 종가에 정리."""
import sys
from pathlib import Path
import duckdb, numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[2]
src = open(Path(__file__).parent / "review.py", encoding="utf-8").read().split("periods = {")[0]
exec(src)  # b(10분봉), run 아닌 S·cross 등 정의
k = duckdb.connect(str(ROOT / "data/index.duckdb"), read_only=True).sql(
    "select date, close from idx_daily where code='001' order by date").df()
k["date"] = pd.to_datetime(k.date).dt.date
c = k.close
k["ma5"], k["ma20"], k["ma60"], k["ma120"] = c.rolling(5).mean(), c.rolling(20).mean(), c.rolling(60).mean(), c.rolling(120).mean()
k["hi250"] = c.rolling(250, min_periods=120).max()
G = {  # 그날 판정은 전날 종가까지로만 (shift 1)
    "관문 없음": pd.Series(True, k.index),
    "코스피 < 60일선": c < k.ma60,
    "코스피 < 20일선": c < k.ma20,
    "코스피 20일선 < 60일선": k.ma20 < k.ma60,
    "코스피 5일선 < 20일선": k.ma5 < k.ma20,
    "코스피 < 20일선 & 20일선 < 60일선": (c < k.ma20) & (k.ma20 < k.ma60),
    "코스피 52주 고점 −10% 밖": c < k.hi250 * 0.9,
    "코스피 < 120일선": c < k.ma120,
}
gate_day = {n: dict(zip(k.date, g.shift(1).fillna(False).astype(bool))) for n, g in G.items()}

def run_g(entry, exit_, intraday, gate):
    ok = b["d"].map(gate).fillna(False).to_numpy()
    first = (b["d"] != b["d"].shift(1)).to_numpy()
    pos, px, tr = False, 0, []
    cl = b.close.to_numpy(); e = entry.to_numpy(); x = exit_.to_numpy(); last = b["last"].to_numpy(); idx = b.index
    for i in range(len(b)):
        if pos and (x[i] or (intraday and last[i]) or (first[i] and not ok[i])):
            tr.append((t0, idx[i], cl[i] / px - 1 - COST)); pos = False; continue
        if not pos and ok[i] and e[i] and not (intraday and last[i]):
            pos, px, t0 = True, cl[i], idx[i]
    if pos: tr.append((t0, idx[-1], cl[-1] / px - 1 - COST))
    return pd.DataFrame(tr, columns=["t0", "t1", "r"])

S["그냥 들고 있기"] = (pd.Series(True, b.index), pd.Series(False, b.index), False)
start, cut = pd.Timestamp("2025-12-08"), pd.Timestamp("2026-06-08")
rows = []
for gn, gd in gate_day.items():
    ndays = sum(1 for d in b["d"].unique() if gd.get(d, False))
    for sn, (en, ex, intra) in S.items():
        t = run_g(en, ex, intra, gd)
        t = t[t.t0 >= start]
        f, s2 = t[t.t0 < cut], t[t.t0 >= cut]
        comp = lambda x: round(((1 + x.r).prod() - 1) * 100, 1)
        eq = (1 + t.r).cumprod(); mdd = round(((eq / eq.cummax()) - 1).min() * 100, 1) if len(t) else 0
        rows.append(dict(관문=gn, 매매법=sn, 허용일=ndays, 건수=len(t), 합계=comp(t), 앞반년=comp(f), 뒤반년=comp(s2),
                         평균=round(t.r.mean() * 100, 2) if len(t) else 0, 승률=round((t.r > 0).mean() * 100) if len(t) else 0, 낙폭=mdd))
R = pd.DataFrame(rows); R.to_csv(ROOT / "data/inverse_review/regime.csv", index=False)
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 20); pd.set_option("display.max_rows", 200)
print(R.pivot(index="매매법", columns="관문", values="합계").to_string())
print("\n허용일:", R.drop_duplicates("관문").set_index("관문").허용일.to_dict(), "전체", b["d"].nunique())
print("\n[상위 15]"); print(R.sort_values("합계", ascending=False).head(15).to_string(index=False))
print("\n[앞·뒤 반년 둘 다 + 인 것]"); print(R[(R.앞반년 > 0) & (R.뒤반년 > 0)].sort_values("합계", ascending=False).to_string(index=False))
