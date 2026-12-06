import sys, numpy as np, pandas as pd
sys.path.insert(0, "research/martin_luk")
import bt
stocks, px, k = bt.load()
f = bt.features(px, stocks, k)
f = f[f.date >= pd.Timestamp("2022-07-01")].reset_index(drop=True)
f["rs"] = f.r126_x - f.r126_y
mk = f.kospi > f.ma60; nolim = f.chg <= 0.15
for label, (ct, gap, near) in {"기본": (0.7, .3, .9), "잘나온칸": (1.0, 0, .95)}.items():
    tr = bt.simulate(f, bt.base_signal(f, ct) & (f.rs >= gap) & (f.close >= f.hi250 * near) & mk & nolim, "kor")
    tr["y"] = pd.to_datetime(tr.date).dt.year
    print("==", label)
    for y, g in tr.groupby("y"): print(bt.fmt(str(y), bt.summary(g)))
    for slots in (3, 10):
        acc, c = bt.account(tr, f, slots)
        print(f" 계좌 {slots}종목 연말(만):", (c.groupby(c.index.year).last() / 1e4).round().astype(int).to_dict(), f"낙폭 {acc['mdd']:.1f}%")
kd = k.set_index("date").kospi
print("코스피", kd.asof(pd.Timestamp("2022-07-01")), "→", kd.iloc[-1], "연말:", kd.groupby(kd.index.year).last().round().to_dict())
