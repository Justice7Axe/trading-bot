"""🌀 프랙탈 사이클을 작은 시간봉으로 옮겨 주식 선물에 시험 (2026-11-30 사용자 '프렉탈 기법을 사용해봐').

원래 규칙 (strategies/fractal_cycle/live.py, 일봉): 큰 상승(120일 고가 ≥ 그 앞 250일 저가 ×2) 뒤 무너지는 국면 A
(종가 < 고가×0.7, MA50 하락, 종가 < MA50 < VWMA100) → 내려오는 50선에 닿으면 한 번 더 빠짐 → 출발점 회귀.
바닥 B = A 오래(120 중 60↑) 뒤 40봉 좁은 박스·거래량 2배 봉 2번↑, MA50·VWMA100 가까움, 3봉 VWMA100 위, 저가가 선 밟고 종가 위.
영상 '프랙탈' = 같은 모양이 4시간봉이면 스윙, 15분·1시간봉이면 단타.

시간봉 옮기기: 봉 개수(120·250·50·100·40·20·3)는 그대로, 폭(%)은 변동성이 √시간에 비례한다고 보고 줄임
  k = √(봉 분 / 1440): 일봉 1 · 4시간 0.41 · 1시간 0.20 · 15분 0.10
  큰 상승 배수 = 2^k, '고점 −30%' = 상승분의 60% 반납(고점·출발점 사이 40% 아래, 일봉과 같은 비율),
  박스 폭 25%·k, 50선 3%·k, VWMA100 5%·k, 밟기 1%·k.
매매 (선물이라 숏도):
  🌀S 50선 숏: A 국면에서 고가가 MA50 −0.2%·k 안 닿고 종가 MA50 아래 → 다음 봉 시가 숏. 손절 VWMA100 +0.2%(손절폭 8% 넘으면 안 함).
       익절 출발점 P. 종가가 MA50 위면 다음 봉 시가 청산.
  🌀B 바닥 롱: B 조건 → 다음 봉 시가 롱. 손절 40봉 박스 저가 −0.2%. 종가가 VWMA100 아래면 다음 봉 시가 청산 (원래 규칙 C).
체결: 다음 봉 시가, 같은 봉 손절 먼저, 수수료 왕복 0.1%. 펀딩비 안 넣음(보유 수시간~수일, 주말 합 0.05% 안팎).
"""
from __future__ import annotations

import sys
from collections import defaultdict

import numpy as np

from kiwoom_trading.research.edge_search.data import BASKET, load
from kiwoom_trading.research.edge_search.scan import COST, ev

TFS = {"15분": 15, "1시간": 60, "4시간": 240}


def resample(d, m):
    ms = m * 60_000
    key = d["t"] // ms
    idx = np.flatnonzero(np.diff(key, prepend=key[0] - 1))
    end = np.append(idx[1:], len(key))
    t = key[idx] * ms
    o = d["o"][idx]
    c = d["c"][end - 1]
    h = np.maximum.reduceat(d["h"], idx)
    l = np.minimum.reduceat(d["l"], idx)
    v = np.add.reduceat(d["v"], idx)
    return t, o, h, l, c, v


def roll(x, n, f):
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        w = np.lib.stride_tricks.sliding_window_view(x, n)
        out[n - 1:] = f(w, axis=1)
    return out


def features(t, o, h, l, c, v, k):
    ma50 = roll(c, 50, np.mean)
    vw = roll(c * v, 100, np.sum) / roll(v, 100, np.sum)
    h120 = roll(h, 120, np.max)
    lowmin = roll(l, 250, np.min)
    P = np.full(len(c), np.nan)
    P[120:] = lowmin[:-120]                       # 120~370봉 전 최저가
    rise = 2 ** k
    with np.errstate(invalid="ignore"):
        ma50_20 = np.concatenate([np.full(20, np.nan), ma50[:-20]])
        A = (h120 >= P * rise) & (c < P + 0.4 * (h120 - P)) & (ma50 < ma50_20) & (c < ma50) & (ma50 < vw)
        a_days = roll(A.astype(float), 120, np.sum)
        width = (roll(h, 40, np.max) - roll(l, 40, np.min)) / c
        big = roll((v >= roll(v, 20, np.mean) * 2).astype(float), 40, np.sum)
        above = roll((c > vw).astype(float), 3, np.sum)
        B = ((a_days >= 60) & (width <= 0.25 * k) & (big >= 2) & (np.abs(ma50 - c) / c <= 0.03 * k)
             & (np.abs(vw - c) / c <= 0.05 * k) & (above >= 3) & (l <= vw * (1 + 0.01 * k)) & (c > vw))
    return ma50, vw, P, A, B, roll(l, 40, np.min)


def run(t, o, h, l, c, v, k):
    ma50, vw, P, A, B, box_lo = features(t, o, h, l, c, v, k)
    jump = np.abs(np.log(o[1:] / c[:-1])) > 0.3
    bad = np.concatenate([[False], jump])
    out = defaultdict(list)
    n = len(c)
    # 🌀S 50선 숏
    i = 0
    while i < n - 2:
        if A[i] and h[i] >= ma50[i] * (1 - 0.002 * k) and c[i] < ma50[i]:
            e, stop, tgt = o[i + 1], vw[i] * 1.002, P[i]
            if stop / e - 1 > 0.08 or stop <= e or tgt >= e:
                i += 1
                continue
            ex, j = None, i + 1
            while j < n:
                if bad[j]:
                    ex = None
                    break
                if h[j] >= stop:
                    ex = max(o[j], stop)
                    break
                if l[j] <= tgt:
                    ex = min(o[j], tgt)
                    break
                if c[j] > ma50[j] and j + 1 < n:
                    ex = o[j + 1]
                    j += 1
                    break
                j += 1
            if ex is not None:
                out["🌀S 50선 숏"].append((int(t[i + 1]), -(ex / e - 1), j - i))
            i = j
            continue
        i += 1
    # 🌀B 바닥 롱
    i = 0
    while i < n - 2:
        if B[i]:
            e, stop = o[i + 1], box_lo[i] * 0.998
            if e <= stop or e / stop - 1 > 0.08:
                i += 1
                continue
            ex, j = None, i + 1
            while j < n:
                if bad[j]:
                    ex = None
                    break
                if l[j] <= stop:
                    ex = min(o[j], stop)
                    break
                if c[j] < vw[j] and j + 1 < n:
                    ex = o[j + 1]
                    j += 1
                    break
                j += 1
            if ex is not None:
                out["🌀B 바닥 롱"].append((int(t[i + 1]), ex / e - 1, j - i))
            i = j
            continue
        i += 1
    return out, int(np.nansum(A)), int(np.nansum(B))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    raw = {s: load(s) for s in BASKET}
    sox_cut = raw["SOXLUSDT"]["t"][int(len(raw["SOXLUSDT"]["t"]) * 0.6)]
    for name, m in TFS.items():
        k = (m / 1440) ** 0.5
        print(f"\n■ {name}봉 (k {k:.2f}: 큰 상승 ×{2 ** k:.2f}, 박스 ≤{25 * k:.1f}%, 50선 ±{3 * k:.1f}%, VWMA ±{5 * k:.1f}%)")
        res = defaultdict(dict)
        for s, d in raw.items():
            bars = resample(d, m)
            out, na, nb = run(*bars, k)
            for kind, tr in out.items():
                res[kind][s] = tr
            res["_A"][s] = na
        for kind in ("🌀S 50선 숏", "🌀B 바닥 롱"):
            per = res.get(kind, {})
            sox = per.get("SOXLUSDT", [])
            allx = [x for v in per.values() for x in v]
            e_all = ev([(a, b) for a, b, _ in allx])
            e_is = ev([(a, b) for a, b, _ in sox if a < sox_cut])
            e_oos = ev([(a, b) for a, b, _ in sox if a >= sox_cut])
            pos = sum(1 for s, v in per.items() if v and ev([(a, b) for a, b, _ in v])["sum"] > 0)
            hold = np.median([x[2] for x in allx]) * m / 60 if allx else 0
            f = lambda e: f"{e['n']}건 {e['mean']:+.2f}%" if e else "0건"
            print(f"  {kind}: 전체 {f(e_all)} (승률 {e_all['win']:.0f}%, 앞 {e_all['a']:+.0f}·뒤 {e_all['b']:+.0f}·최고5일빼면 {e_all['ex5']:+.0f}{' ★' if e_all['star'] else ''}, "
                  f"보유 중앙 {hold:.1f}시간) | SOXL 찾기 {f(e_is)} · 확인 {f(e_oos)} | 합계 + 종목 {pos}/{len([v for v in per.values() if v])}"
                  if e_all else f"  {kind}: 0건")
            for s, v in sorted(per.items(), key=lambda x: -len(x[1])):
                e = ev([(a, b) for a, b, _ in v])
                if e:
                    print(f"      {s[:-4]:<6}{e['n']:>4}건 {e['mean']:+6.2f}% 합 {e['sum']:+6.1f}%")
        print("  A 국면 봉 수:", {s[:-4]: n for s, n in res["_A"].items()})


if __name__ == "__main__":
    main()
