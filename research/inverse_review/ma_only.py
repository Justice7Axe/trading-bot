"""차트 이평선(10분봉 5·10·20·60·120)만으로 하는 매매: 두 선 교차 10쌍 + 종가가 한 선 위면 보유 5개.
관문 없음 / 코스피 < 60일선(전날) 두 가지, 차트 기간·1년."""
import itertools, warnings; warnings.filterwarnings("ignore")
from pathlib import Path
import pandas as pd
exec(open(Path(__file__).parent / "regime.py", encoding="utf-8").read().split("S[\"그냥 들고 있기\"]")[0])
MAS = [5, 10, 20, 60, 120]
T = {}
for a, s in itertools.combinations(MAS, 2):
    T[f"{a}·{s}선 교차"] = (cross(f"ma{a}", f"ma{s}"), under(f"ma{a}", f"ma{s}"))
for n in MAS:
    T[f"종가 {n}선 위 보유"] = (b.close > b[f"ma{n}"], b.close < b[f"ma{n}"])
rows = []
for gn in ("관문 없음", "코스피 < 60일선"):
    for name, (en, ex) in T.items():
        t = run_g(en, ex, False, gate_day[gn])
        for pn, a in (("1년", "2025-12-08"), ("차트 11-11~", "2026-11-11")):
            x = t[t.t0 >= a]
            eq = (1 + x.r).cumprod()
            rows.append(dict(관문=gn, 기간=pn, 매매=name, 건수=len(x), 합계=round((eq.iloc[-1] - 1) * 100, 1) if len(x) else 0,
                             승률=round((x.r > 0).mean() * 100) if len(x) else 0, 낙폭=round((eq / eq.cummax() - 1).min() * 100, 1) if len(x) else 0))
R = pd.DataFrame(rows); R.to_csv(ROOT / "data/inverse_review/ma_only.csv", index=False)
pv = R.pivot_table(index="매매", columns=["관문", "기간"], values="합계")
pd.set_option("display.width", 250)
print(pv.sort_values(("코스피 < 60일선", "1년"), ascending=False).to_string())
print(R[(R.관문 == "코스피 < 60일선") & (R.기간 == "1년")].sort_values("합계", ascending=False).head(6).to_string(index=False))
