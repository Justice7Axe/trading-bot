"""주말 롱 파고들기 — 펀딩비 포함, 진입·청산 시각 바꾸기, 주말 동안 언제 오르나, 주별 바스켓 t값."""
from __future__ import annotations

import sys
from collections import defaultdict

import numpy as np

from kiwoom_trading.research.edge_search.data import BASKET, funding
from kiwoom_trading.research.edge_search.scan import COST, D

# (요일, 뉴욕 분) — 금=4, 토=5, 일=6, 월=0
POINTS = {"금 12:00": (4, 720), "금 16:00": (4, 960), "금 20:00": (4, 1200), "토 00:00": (5, 0), "토 12:00": (5, 720),
          "일 12:00": (6, 720), "일 18:00": (6, 1080), "월 00:00": (0, 0), "월 04:00": (0, 240), "월 08:00": (0, 480),
          "월 09:30": (0, 570), "월 10:00": (0, 600), "월 12:00": (0, 720), "월 16:00": (0, 960)}
OFF = {4: 0, 5: 1, 6: 2, 0: 3}


def idx_at(d, fri_day, wd, minute):
    return d.first_at(fri_day + OFF[wd], minute)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    weekly = defaultdict(lambda: defaultdict(dict))   # (진입,청산) → 금요일 → 종목 → 수익
    fund_cost = defaultdict(list)
    for s in BASKET:
        d = D(s)
        fr = funding(s)
        ft = np.array([t for t, _ in fr])
        fv = np.array([r for _, r in fr])
        fris = sorted(set(d.day[(d.wd == 4) & d.reg]))
        for f in fris:
            pts = {k: idx_at(d, f, *v) for k, v in POINTS.items()}
            for a in ("금 12:00", "금 16:00", "금 20:00", "토 00:00"):
                for b in ("일 18:00", "월 04:00", "월 08:00", "월 09:30", "월 10:00", "월 12:00", "월 16:00"):
                    i, j = pts[a], pts[b]
                    if i is None or j is None or j <= i or d.bad[i:j + 1].any():
                        continue
                    r = d.o[j] / d.o[i] - 1
                    fsum = fv[(ft > d.t[i]) & (ft <= d.t[j])].sum()     # 롱은 +펀딩이면 냄
                    weekly[(a, b)][f][s] = r - fsum - COST
                    if (a, b) == ("금 16:00", "월 09:30"):
                        fund_cost[s].append(fsum)
        print("done", s, file=sys.stderr)

    print("■ 진입·청산 시각별 (펀딩·수수료 포함). 주 단위 = 그 주 종목 평균, t = 주별 평균/표준오차")
    print(f"{'진입→청산':<22}{'주':>4}{'주 평균%':>9}{'t':>6}{'+주 비율':>8}{'앞반':>8}{'뒤반':>8}{'종목 건당%':>10}{'SOXL 건당%':>10}")
    for (a, b), per in weekly.items():
        fr_ = sorted(per)
        wk = np.array([np.mean(list(per[f].values())) for f in fr_ if len(per[f]) >= 5])
        if len(wk) < 10:
            continue
        allr = [x for f in fr_ for x in per[f].values()]
        sox = [per[f]["SOXLUSDT"] for f in fr_ if "SOXLUSDT" in per[f]]
        h = len(wk) // 2
        t = wk.mean() / (wk.std(ddof=1) / np.sqrt(len(wk)))
        print(f"{a + '→' + b:<22}{len(wk):>4}{wk.mean() * 100:>+9.2f}{t:>6.1f}{(wk > 0).mean() * 100:>7.0f}%"
              f"{wk[:h].sum() * 100:>+8.1f}{wk[h:].sum() * 100:>+8.1f}{np.mean(allr) * 100:>+10.2f}{np.mean(sox) * 100 if sox else np.nan:>+10.2f}")
    print("\n■ 금 16:00→월 09:30 펀딩비 합 평균(%) 종목별:",
          " ".join(f"{s[:-4]} {np.mean(v) * 100:+.3f}" for s, v in fund_cost.items()))

    # 주말 사이 구간별 (금16→토00, 토00→일18, 일18→월09:30) 기여
    print("\n■ 구간별 평균 (비용 없이, 종목 평균의 주 평균)")
    legs = [("금 16:00", "토 00:00"), ("토 00:00", "일 18:00"), ("일 18:00", "월 04:00"), ("월 04:00", "월 09:30"), ("월 09:30", "월 16:00")]
    acc = defaultdict(lambda: defaultdict(list))
    for s in BASKET:
        d = D(s)
        for f in sorted(set(d.day[(d.wd == 4) & d.reg])):
            for a, b in legs:
                i, j = idx_at(d, f, *POINTS[a]) if a in POINTS else None, idx_at(d, f, *POINTS[b])
                if i is None or j is None or j <= i or d.bad[i:j + 1].any():
                    continue
                acc[(a, b)][f].append(d.o[j] / d.o[i] - 1)
    for k, per in acc.items():
        wk = np.array([np.mean(v) for v in per.values() if len(v) >= 5])
        t = wk.mean() / (wk.std(ddof=1) / np.sqrt(len(wk)))
        print(f"  {k[0]}→{k[1]}: 주 {len(wk)} 평균 {wk.mean() * 100:+.2f}% t {t:.1f} +주 {(wk > 0).mean() * 100:.0f}%")


if __name__ == "__main__":
    main()
