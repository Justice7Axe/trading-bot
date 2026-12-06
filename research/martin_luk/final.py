"""고친 뒤 최종 표: 단계별·연도별·계좌(3·10종목), 시총 3천억/5천억, 2023~ 만."""
import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
import bt
stocks, px, k = bt.load()
F = bt.features(px, stocks, k)
F = F[F.date >= pd.Timestamp("2022-07-01")].reset_index(drop=True)
F["rs"] = F.r126_x - F.r126_y
out = []
P = lambda *a: (print(*a, flush=True), out.append(" ".join(map(str, a))))
for mcap in (3e11, 5e11):
    bt.MCAP = mcap
    f = F
    mk = f.kospi > f.ma60; nolim = f.chg <= 0.15
    lead = lambda g, n: (f.rs >= g) & (f.close >= f.hi250 * n)
    s0 = bt.base_signal(f, 0.7)
    P(f"\n===== 시총 {mcap/1e8:,.0f}억↑ =====")
    steps = [("원본", s0, "orig"), ("+①주도주", s0 & lead(.3, .9), "orig"), ("+②코스피60일선", s0 & lead(.3, .9) & mk, "orig"),
             ("+③+15%제외", s0 & lead(.3, .9) & mk & nolim, "orig"), ("+④종가손절", s0 & lead(.3, .9) & mk & nolim, "close10"),
             ("+⑤20일선=국장판", s0 & lead(.3, .9) & mk & nolim, "kor"),
             ("잘나온칸(수축1.0·RS0·고점95)", bt.base_signal(f, 1.0) & lead(0, .95) & mk & nolim, "kor")]
    for name, sg, mode in steps:
        tr = bt.simulate_mode(f, sg, mode)
        P(bt.fmt(name, bt.summary(tr)))
        t23 = tr[pd.to_datetime(tr.date) >= "2023-01-01"]
        P("   2023~:", bt.fmt("", bt.summary(t23)))
        if name in ("원본", "+⑤20일선=국장판", "잘나온칸(수축1.0·RS0·고점95)"):
            tr["y"] = pd.to_datetime(tr.date).dt.year
            P("   연도 평균%:", tr.groupby("y").ret.mean().mul(100).round(2).to_dict(), "건수:", tr.groupby("y").size().to_dict())
            for slots in (3, 10):
                acc, c = bt.account(tr, f, slots)
                P(f"   계좌 3천만·{slots}종목: 최종 {acc['final']/1e4:,.0f}만 · 연 {acc['cagr']:+.1f}% · 낙폭 {acc['mdd']:.1f}% · 매매 {acc['n']}건 · 연말 {(c.groupby(c.index.year).last()/1e4).round().astype(int).to_dict()}")
kd = k.set_index("date").kospi
P(f"\n코스피 같은 기간 {kd.asof(pd.Timestamp('2022-07-01')):.0f} → {kd.iloc[-1]:.0f} ({kd.iloc[-1]/kd.asof(pd.Timestamp('2022-07-01')):.2f}배)")
(Path(bt.OUT) / "final.txt").write_text("\n".join(out), encoding="utf-8")
