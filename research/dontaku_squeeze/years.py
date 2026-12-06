"""대표 파라미터 연도별·표준오차 확인 (bt.py 와 같은 정의). 실행: python research/dontaku_squeeze/years.py"""
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import bt  # noqa: E402

D = {s: bt.load(s) for s in bt.SYMS}
for d in D.values():
    bt.prep(d)
for p in [(3, 3, 8, 0.5), (5, 5, 4, 0.38), (5, 5, 8, 0.5), (5, 5, 12, 0.38)]:
    print("\nk m W r =", p)
    for g in ["S", "A", "B"]:
        xs, yrs = [], {}
        for s, d in D.items():
            for j, side, _, i in bt.events(d, *p)[g]:
                x = bt.fixed_ret(d, j, side, 32)
                xs.append(x)
                yrs.setdefault(time.gmtime(d["t"][i] / 1000).tm_year, []).append(x)
        xs = np.array(xs)
        se = xs.std() / np.sqrt(len(xs))
        gross = xs.mean() + 2 * bt.COST
        print(g, f"n={len(xs)} 32봉 {xs.mean()*100:+.2f}% 비용 전 {gross*100:+.2f}% 표준오차 {se*100:.2f}% t={gross/se:.1f} |",
              " ".join(f"{y}:{len(v)}건 {np.mean(v)*100:+.2f}%" for y, v in sorted(yrs.items())))
