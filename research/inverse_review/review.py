"""KODEX 인버스 10분봉 역복기: 여러 지표·매매법을 차트 기간(11-11~12-04)과 1년 전체로 비교.
롱만(인버스 ETF 매수), 신호 봉 종가에 사고 파는 신호 봉 종가에 팖(10분봉이라 근사), 비용 왕복 0.05%(ETF 거래세 없음)."""
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[2]
m = pd.read_parquet(ROOT / "data/inverse_review/m1.parquet").set_index("ts").sort_index()
m = m.between_time("09:00", "15:30")
b = m.resample("10min", label="left", closed="left").agg(dict(open="first", high="max", low="min", close="last", volume="sum")).dropna()
b["d"] = b.index.date
for n in (5, 10, 20, 60, 120):
    b[f"ma{n}"] = b.close.rolling(n).mean()
day = b.groupby("d").agg(dh=("high", "max"), dl=("low", "min"), dc=("close", "last"), do=("open", "first"))
day["pdh"] = day.dh.shift(1); day["pdl"] = day.dl.shift(1); day["pdc"] = day.dc.shift(1)
b = b.join(day[["pdh", "pdl", "pdc"]], on="d")
b["last"] = b.index.time == pd.Timestamp("15:30").time()   # 그날 마지막 봉(15:30 종가 단일가)
COST = 0.0005

def run(entry, exit_, intraday=False):
    """entry/exit: bool 배열. intraday=True 면 그날 마지막 봉에 정리."""
    pos, px, tr = False, 0, []
    c = b.close.to_numpy(); e = entry.to_numpy(); x = exit_.to_numpy(); last = b["last"].to_numpy(); idx = b.index
    for i in range(len(b)):
        if pos and (x[i] or (intraday and last[i])):
            tr.append((t0, idx[i], c[i] / px - 1 - COST)); pos = False; continue
        if not pos and e[i] and not (intraday and last[i]):
            pos, px, t0 = True, c[i], idx[i]
    if pos: tr.append((t0, idx[-1], c[-1] / px - 1 - COST))
    return pd.DataFrame(tr, columns=["t0", "t1", "r"])

cross = lambda a, s: (b[a] > b[s]) & (b[a].shift(1) <= b[s].shift(1))
under = lambda a, s: (b[a] < b[s]) & (b[a].shift(1) >= b[s].shift(1))
align = (b.ma5 > b.ma10) & (b.ma10 > b.ma20) & (b.ma20 > b.ma60) & (b.ma60 > b.ma120)
S = {
    "그냥 들고 있기": (pd.Series(True, b.index), pd.Series(False, b.index), False),
    "5·20선 골든/데드크로스": (cross("ma5", "ma20"), under("ma5", "ma20"), False),
    "10·60선 골든/데드크로스": (cross("ma10", "ma60"), under("ma10", "ma60"), False),
    "20·60선 골든/데드크로스": (cross("ma20", "ma60"), under("ma20", "ma60"), False),
    "20·120선 골든/데드크로스": (cross("ma20", "ma120"), under("ma20", "ma120"), False),
    "60·120선 골든/데드크로스": (cross("ma60", "ma120"), under("ma60", "ma120"), False),
    "종가 120선 위 보유(아래면 팖)": (b.close > b.ma120, b.close < b.ma120, False),
    "종가 60선 위 보유": (b.close > b.ma60, b.close < b.ma60, False),
    "정배열(5>10>20>60>120) 사고 20선 이탈 팖": (align, b.close < b.ma20, False),
    "정배열 사고 60선 이탈 팖": (align, b.close < b.ma60, False),
    "전날 고가 돌파 사고 20선 이탈 팖": (b.close > b.pdh, b.close < b.ma20, False),
    "전날 고가 돌파 사고 60선 이탈 팖": (b.close > b.pdh, b.close < b.ma60, False),
    "전날 고가 돌파 당일 단타(장 끝 정리)": (b.close > b.pdh, b.close < b.ma20, True),
    "20선 위 5·20 골든 당일 단타": (cross("ma5", "ma20") & (b.close > b.ma60), under("ma5", "ma20"), True),
}
periods = {"차트 기간 11-11~12-04": ("2026-11-11", "2026-12-05"), "1년 전체 25-12~26-12": ("2025-12-01", "2026-12-05"),
           "차트 전 11개월": ("2025-12-01", "2026-11-11")}
rows = []
for name, (en, ex, intra) in S.items():
    tr = run(en, ex, intra)
    for pn, (a, z) in periods.items():
        t = tr[(tr.t0 >= a) & (tr.t0 < z)]
        rows.append(dict(매매법=name, 기간=pn, 건수=len(t), 합계=round(((1 + t.r).prod() - 1) * 100, 1),
                         평균=round(t.r.mean() * 100, 2) if len(t) else 0, 승률=round((t.r > 0).mean() * 100) if len(t) else 0,
                         최대손실=round(t.r.min() * 100, 1) if len(t) else 0))
R = pd.DataFrame(rows)
pv = R.pivot(index="매매법", columns="기간", values="합계")[list(periods)]
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 20)
print("복리 합계 수익(%)\n", pv.sort_values(list(periods)[0], ascending=False))
print(R[R.기간 == list(periods)[0]].sort_values("합계", ascending=False).to_string(index=False))
R.to_csv(ROOT / "data/inverse_review/result.csv", index=False)
# 차트 기간 상위 전략의 매매 목록
for name in pv.sort_values(list(periods)[0], ascending=False).index[:3]:
    en, ex, intra = S[name]; tr = run(en, ex, intra)
    t = tr[(tr.t0 >= "2026-11-11")]
    print("\n==", name); print(t.assign(r=(t.r * 100).round(2)).to_string(index=False))
for pn, (a, z) in periods.items():
    s = b.loc[a:z].close
    print(f"그냥 들고 있기 {pn}: {s.iloc[0]} → {s.iloc[-1]} = {(s.iloc[-1]/s.iloc[0]-1)*100:+.1f}%")
