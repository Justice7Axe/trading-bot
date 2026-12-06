"""상승장 무기 찾기 — KODEX 200·KODEX 레버리지 10분봉, 하락장 인버스 역복기(research/inverse_review)와 같은 방식.
큰 틀 관문(전날 코스피 일봉) × 매매법. 롱만, 신호 봉 종가 체결(10분봉), 비용 왕복 0.05%.
아침 한 번 = 5️⃣ 약세장 인버스를 뒤집은 것: 09:11 시가 매수, +5%·−3%(같은 봉이면 손절 먼저), 아니면 다음 날 09:00 시가."""
import sys, itertools, warnings; warnings.filterwarnings("ignore")
from pathlib import Path
import duckdb, numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[2]
CODE = sys.argv[1] if len(sys.argv) > 1 else "069500"
COST = 0.0005
m = pd.read_parquet(ROOT / f"data/bull_review/{CODE}.parquet").set_index("ts").sort_index().between_time("09:00", "15:30")
m["d"] = m.index.date
b = m.resample("10min", label="left", closed="left").agg(dict(open="first", high="max", low="min", close="last", volume="sum")).dropna()
b["d"] = b.index.date
for n in (5, 10, 20, 60, 120):
    b[f"ma{n}"] = b.close.rolling(n).mean()
day = b.groupby("d").agg(dh=("high", "max"))
b = b.join(day.dh.shift(1).rename("pdh"), on="d")
b["last"] = b.index.time == pd.Timestamp("15:30").time()
b["first"] = (b["d"] != b["d"].shift(1))

con = duckdb.connect(str(ROOT / "data/index.duckdb"), read_only=True)
k = con.sql("select date, close from idx_daily where code='001' order by date").df(); k["date"] = pd.to_datetime(k.date).dt.date
c = k.close
for n in (5, 20, 60, 120): k[f"ma{n}"] = c.rolling(n).mean()
k["hi250"] = c.rolling(250, min_periods=120).max(); k["ret"] = c.pct_change(); k["sig"] = k.ret.rolling(20).std()
G = {
    "관문 없음": pd.Series(True, k.index),
    "코스피 > 60일선": c > k.ma60,
    "코스피 > 20일선": c > k.ma20,
    "20일선 > 60일선": k.ma20 > k.ma60,
    "5일선 > 20일선": k.ma5 > k.ma20,
    "52주 고점 −10% 안": c >= k.hi250 * 0.9,
    "60일선 위 & 52주 −10% 안": (c > k.ma60) & (c >= k.hi250 * 0.9),
}
gate = {n: dict(zip(k.date, g.shift(1).fillna(False).astype(bool))) for n, g in G.items()}
prev = k.shift(1).set_index(k.date)
ix = con.sql("select ts, close from idx_min where code='001' and strftime(ts,'%H:%M')='09:10'").df(); ix["d"] = pd.to_datetime(ix.ts).dt.date
z = {r.d: (r.close / prev.at[r.d, "close"] - 1) / prev.at[r.d, "sig"] for r in ix.itertuples() if r.d in prev.index and pd.notna(prev.at[r.d, "sig"])}
days = sorted(set(b["d"]))

def run_bar(entry, exit_, intraday, g):
    ok = b["d"].map(g).fillna(False).to_numpy(); first = b["first"].to_numpy()
    pos, tr = False, []; cl = b.close.to_numpy(); e = entry.to_numpy(); x = exit_.to_numpy(); last = b["last"].to_numpy(); idx = b.index
    for i in range(len(b)):
        if pos and (x[i] or (intraday and last[i]) or (first[i] and not ok[i])):
            tr.append((t0, idx[i], cl[i] / px - 1 - COST)); pos = False; continue
        if not pos and ok[i] and e[i] and not (intraday and last[i]):
            pos, px, t0 = True, cl[i], idx[i]
    if pos: tr.append((t0, idx[-1], cl[-1] / px - 1 - COST))
    return pd.DataFrame(tr, columns=["t0", "t1", "r"])

def morning(g, dayok):
    tr = []
    for i, d in enumerate(days):
        if not (g.get(d, False) and dayok(d)): continue
        x = m[m.d == d]; x = x[x.index.time >= pd.Timestamp("09:11").time()]
        if x.empty: continue
        px = x.open.iloc[0]; out = None
        for ts, r in x.iterrows():
            if r.low <= px * 0.97: out = (ts, -0.03); break
            if r.high >= px * 1.05: out = (ts, 0.05); break
        if out is None and i + 1 < len(days):
            nx = m[m.d == days[i + 1]]; out = (nx.index[0], nx.open.iloc[0] / px - 1)
        if out: tr.append((x.index[0], out[0], out[1] - COST))
    return pd.DataFrame(tr, columns=["t0", "t1", "r"])

cross = lambda a, s: (b[a] > b[s]) & (b[a].shift(1) <= b[s].shift(1))
under = lambda a, s: (b[a] < b[s]) & (b[a].shift(1) >= b[s].shift(1))
align = (b.ma5 > b.ma10) & (b.ma10 > b.ma20) & (b.ma20 > b.ma60) & (b.ma60 > b.ma120)
T = {"그냥 들고 있기": (pd.Series(True, b.index), pd.Series(False, b.index), False)}
for a, s in itertools.combinations([5, 10, 20, 60, 120], 2):
    T[f"{a}·{s}선 교차"] = (cross(f"ma{a}", f"ma{s}"), under(f"ma{a}", f"ma{s}"), False)
for n in (20, 60, 120):
    T[f"종가 {n}선 위 보유"] = (b.close > b[f"ma{n}"], b.close < b[f"ma{n}"], False)
T["전날 고가 돌파→20선 이탈"] = (b.close > b.pdh, b.close < b.ma20, False)
T["전날 고가 돌파→60선 이탈"] = (b.close > b.pdh, b.close < b.ma60, False)
T["전날 고가 돌파 당일 단타"] = (b.close > b.pdh, b.close < b.ma20, True)
T["정배열→20선 이탈"] = (align, b.close < b.ma20, False)
T["정배열→60선 이탈"] = (align, b.close < b.ma60, False)
M = {"아침 한 번(보통 날)": lambda d: -1 < z.get(d, 9) < 1, "아침 한 번(강한 상승장 ≥+1σ)": lambda d: z.get(d, -9) >= 1,
     "아침 한 번(모든 날)": lambda d: d in z}

def st(t):
    t = t[t.t0 >= "2025-12-08"]
    if t.empty: return dict(건수=0, 합계=0, 앞반년=0, 뒤반년=0, 낙폭=0, 최고5뺌=0, 승률=0)
    eq = (1 + t.r).cumprod(); f = t[t.t0 < "2026-06-08"]; s = t[t.t0 >= "2026-06-08"]
    comp = lambda x: round(((1 + x.r).prod() - 1) * 100, 1)
    return dict(건수=len(t), 합계=comp(t), 앞반년=comp(f), 뒤반년=comp(s), 낙폭=round((eq / eq.cummax() - 1).min() * 100, 1),
                최고5뺌=round(((1 + t.r.sort_values().iloc[:-5]).prod() - 1) * 100, 1), 승률=round((t.r > 0).mean() * 100))
rows = []
for gn, g in gate.items():
    nd = sum(g.get(d, False) for d in days)
    for name, (en, ex, intra) in T.items():
        rows.append(dict(관문=gn, 매매=name, 허용일=nd, **st(run_bar(en, ex, intra, g))))
    for name, f in M.items():
        rows.append(dict(관문=gn, 매매=name, 허용일=nd, **st(morning(g, f))))
R = pd.DataFrame(rows); R.to_csv(ROOT / f"data/bull_review/study_{CODE}.csv", index=False)
pd.set_option("display.width", 300); pd.set_option("display.max_rows", 300); pd.set_option("display.max_columns", 20)
print(f"== {CODE} 그냥 들고 있기 1년:", R[(R.관문 == '관문 없음') & (R.매매 == '그냥 들고 있기')].합계.iloc[0], "% · 허용일", R.drop_duplicates('관문').set_index('관문').허용일.to_dict())
print(R.pivot(index="매매", columns="관문", values="합계")[list(G)].to_string())
print("\n[앞·뒤 반년 둘 다 + , 합계 상위 15]")
print(R[(R.앞반년 > 0) & (R.뒤반년 > 0)].sort_values("합계", ascending=False).head(15).to_string(index=False))
