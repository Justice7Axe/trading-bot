"""상위 후보 달별·비용 민감도 (관문 = 플레이북 상승장: 코스피 60일선 위 & 52주 고점 −10% 안)."""
import sys, warnings; warnings.filterwarnings("ignore")
from pathlib import Path
src = open(Path(__file__).parent / "study.py", encoding="utf-8").read().split("rows = []")[0]
for code in ("069500", "122630"):
    sys.argv = ["x", code]; exec(src)
    g = gate["60일선 위 & 52주 −10% 안"]
    cands = {k: T[k] for k in ("그냥 들고 있기", "5·60선 교차", "10·120선 교차", "5·120선 교차", "종가 60선 위 보유", "종가 120선 위 보유")}
    print(f"\n== {code}")
    for name, (en, ex, intra) in list(cands.items()) + [("아침 한 번(모든 날)", (None, None, None))]:
        out = []
        for cost in (0.0005, 0.001, 0.002):
            globals()["COST"] = cost
            t = morning(g, M["아침 한 번(모든 날)"]) if en is None else run_bar(en, ex, intra, g)
            t = t[t.t0 >= "2025-12-08"]; out.append(round(((1 + t.r).prod() - 1) * 100, 1))
        globals()["COST"] = 0.0005
        t = morning(g, M["아침 한 번(모든 날)"]) if en is None else run_bar(en, ex, intra, g); t = t[t.t0 >= "2025-12-08"]
        mm = t.groupby(t.t0.dt.to_period("M")).r.apply(lambda x: round(((1 + x).prod() - 1) * 100, 1))
        print(f"{name}: 비용 0.05/0.1/0.2% → {out} · 건수 {len(t)} · 달별 " + " ".join(f"{p.month}월{v:+}" for p, v in mm.items()))
