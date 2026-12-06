import warnings; warnings.filterwarnings("ignore")
from pathlib import Path
import pandas as pd
exec(open(Path(__file__).parent / "regime.py", encoding="utf-8").read().split("S[\"그냥 들고 있기\"]")[0])
gd = gate_day["코스피 < 60일선"]
for name, en, ex in [("5·10선 교차", cross("ma5", "ma10"), under("ma5", "ma10")), ("종가 120선 위", b.close > b.ma120, b.close < b.ma120)]:
    out = []
    for cost in (0.0005, 0.001, 0.002):
        globals()["COST"] = cost
        t = run_g(en, ex, False, gd); t = t[t.t0 >= "2025-12-08"]
        out.append(f"비용{cost*100:.2f}% {((1+t.r).prod()-1)*100:+.1f}%")
    globals()["COST"] = 0.0005
    t = run_g(en, ex, False, gd); t = t[t.t0 >= "2025-12-08"]
    m = t.groupby(t.t0.dt.to_period("M")).r.apply(lambda x: round(((1+x).prod()-1)*100, 1)).to_dict()
    print(name, out, "달별", {str(k): v for k, v in m.items()}, "최고5건 빼면", round(((1+t.r.sort_values().iloc[:-5]).prod()-1)*100, 1), "평균보유(봉)", round(((t.t1-t.t0).dt.total_seconds()/600).mean(), 1))
