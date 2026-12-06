"""국장판 계좌 시뮬 여러 갈래: 동시 종목 수·고르는 순서(대금·RS·무작위 20번)."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, "research/martin_luk")
import bt
stocks, px, k = bt.load()
f = bt.features(px, stocks, k)
f = f[f.date >= pd.Timestamp("2022-07-01")].reset_index(drop=True)
f["rs"] = f.r126_x - f.r126_y
mk = f.kospi > f.ma60; nolim = f.chg <= 0.15
rsmap = f.set_index(["code", "date"]).rs
def sig(ct, gap, near): return bt.base_signal(f, ct) & (f.rs >= gap) & (f.close >= f.hi250 * near) & mk & nolim
rows = []
for label, prm in {"기본(수축0.7·RS+30·고점90)": (0.7, .3, .9), "잘나온칸(수축1.0·RS0·고점95)": (1.0, 0, .95)}.items():
    tr = bt.simulate(f, sig(*prm), "kor")
    tr["rs"] = [rsmap.get((c, d), 0) for c, d in zip(tr.code, tr.date)]
    for slots in (3, 5, 10):
        for order in ("value", "rs", "random"):
            fin, mdd = [], []
            for r in range(20 if order == "random" else 1):
                t = tr.copy()
                if order == "random": t["rk"] = np.random.default_rng(r).random(len(t))
                acc, _ = bt.account(t, f, slots, key=None if order == "value" else ("rs" if order == "rs" else "rk"))
                fin.append(acc["final"] / 1e4); mdd.append(acc["mdd"])
            rows.append(dict(set=label, slots=slots, order=order, 최종중앙=round(np.median(fin)), 최소=round(min(fin)), 최대=round(max(fin)), 낙폭중앙=round(np.median(mdd), 1)))
            print(rows[-1], flush=True)
pd.DataFrame(rows).to_csv("data/martin_luk/account.csv", index=False)
