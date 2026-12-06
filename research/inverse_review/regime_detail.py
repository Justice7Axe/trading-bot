import pandas as pd, warnings; warnings.filterwarnings("ignore")
from pathlib import Path
exec(open(Path(__file__).parent / "regime.py", encoding="utf-8").read().split("S[\"그냥 들고 있기\"]")[0])
gd = gate_day["코스피 < 60일선"]
days = pd.Series([d for d in b["d"].unique() if gd.get(d)]); print("관문 열린 달:", pd.to_datetime(days).dt.to_period("M").value_counts().sort_index().to_dict())
for sn in ["전날 고가 돌파 사고 20선 이탈 팖", "전날 고가 돌파 사고 60선 이탈 팖"]:
    en, ex, intra = S[sn]
    for cost in (0.0005, 0.001, 0.002):
        globals()["COST"] = cost
        t = run_g(en, ex, intra, gd); t = t[t.t0 >= "2025-12-08"]
        print(sn, f"비용 {cost*100:.2f}%: 합계 {((1+t.r).prod()-1)*100:+.1f}%")
    globals()["COST"] = 0.0005
    t = run_g(en, ex, intra, gd); t = t[t.t0 >= "2025-12-08"]
    print("  달별 %:", t.groupby(t.t0.dt.to_period("M")).r.apply(lambda x: round(((1+x).prod()-1)*100, 1)).to_dict(),
          "최고5건 빼면:", round(((1+t.r.sort_values().iloc[:-5]).prod()-1)*100, 1))
