"""VWMA·이평선 롱 전략 찾기 (2026-11-30 사용자 'vwma 와 이평선 매매로 롱 전략만 해서 가장 적합한 것을 다시 찾아 봐').

조합 = 시간봉 × 진입 × 거르기 × 청산, 14 주식 선물. 찾기 = 2026-09-11 전(앞, SOXL 60%), 확인 = 그 뒤.
체결: 신호 봉 다음 봉 시가, 청산 신호도 다음 봉 시가, 손절·익절은 봉 안(같은 봉이면 손절 먼저). 수수료 왕복 0.1%, 펀딩비 실제 기록, 1배.
"""
from __future__ import annotations

import os
import pickle
import sys
from collections import defaultdict

import numpy as np

from kiwoom_trading.research.edge_search.data import BASKET, OUT, funding, load
from kiwoom_trading.research.edge_search.fractal import resample, roll

COST = 0.001
CUT = 1789167900000          # 2026-09-11 (SOXL 앞 60%)
TFS = {"5분": 5, "15분": 15, "1시간": 60, "4시간": 240}
LINES = ["SMA25", "SMA50", "SMA100", "SMA200", "VWMA100"]


def sma(x, n):
    return roll(x, n, np.mean)


def prep(d, m, fund):
    t, o, h, l, c, v = (np.array(d[k]) for k in "tohlcv") if m == 5 else resample(d, m)
    L = {"SMA25": sma(c, 25), "SMA50": sma(c, 50), "SMA100": sma(c, 100), "SMA200": sma(c, 200),
         "VWMA100": roll(c * v, 100, np.sum) / roll(v, 100, np.sum)}
    bad = np.concatenate([[False], np.abs(np.log(o[1:] / c[:-1])) > 0.3])
    ft = np.array([x for x, _ in fund])
    fv = np.array([x for _, x in fund])
    cumf = np.concatenate([[0.0], np.cumsum(fv)])
    fidx = np.searchsorted(ft, t, side="right")       # 봉 시작까지 지난 펀딩 수
    return dict(t=t, o=o, h=h, l=l, c=c, v=v, L=L, bad=bad, cumf=cumf[fidx], badcum=np.cumsum(bad))


def shift(x, k):
    out = np.full(len(x), np.nan)
    out[k:] = x[:-k]
    return out


def entries(p):
    c, l, L = p["c"], p["l"], p["L"]
    E = {}
    with np.errstate(invalid="ignore"):
        for X in LINES:
            x = L[X]
            E[f"{X} 돌파"] = (c > x) & (shift(c, 1) <= shift(x, 1)), X
            E[f"{X} 밟기"] = ((shift(c, 1) > shift(x, 1)) & (shift(c, 2) > shift(x, 2)) & (shift(c, 3) > shift(x, 3))
                            & (l <= x * 1.001) & (c > x) & (x > shift(x, 5))), X
        s25, s50, s200, vw = L["SMA25"], L["SMA50"], L["SMA200"], L["VWMA100"]
        E["25·50 골든크로스"] = (s25 > s50) & (shift(s25, 1) <= shift(s50, 1)), "SMA50"
        E["50·200 골든크로스"] = (s50 > s200) & (shift(s50, 1) <= shift(s200, 1)), "SMA200"
        al = (s25 > s50) & (s50 > s200) & (c > vw)
        E["정배열+VWMA 위 첫 봉"] = al & ~np.concatenate([[False], al[:-1]]), "VWMA100"
        hi = np.fmax(s50, vw)
        E["50선·VWMA 동시 돌파"] = (c > hi) & (shift(c, 1) <= shift(hi, 1)), "SMA50"
    return E


def filters(p):
    c, L = p["c"], p["L"]
    s50, s200 = L["SMA50"], L["SMA200"]
    with np.errstate(invalid="ignore"):
        return {"거르기 없음": np.ones(len(c), bool),
                "200선 위·상승": (c > s200) & (s200 > shift(s200, 20)),
                "50>200": s50 > s200}


def next_true(cond):
    idx = np.flatnonzero(cond)
    def f(i):
        k = np.searchsorted(idx, i)
        return idx[k] if k < len(idx) else None
    return f


def sim(p, sig, exit_kind, line):
    """겹치지 않게 차례로. 돌려줌 [(진입 t, 수익, 보유 봉)]."""
    t, o, h, l, c, L = p["t"], p["o"], p["h"], p["l"], p["c"], p["L"]
    n = len(c)
    out = []
    if exit_kind in ("같은선", "SMA50", "VWMA100"):
        x = L[line if exit_kind == "같은선" else exit_kind]
        with np.errstate(invalid="ignore"):
            nt = next_true(c < x)
    sig_idx = np.flatnonzero(sig)
    free = 0
    for i in sig_idx:
        if i < free or i + 2 >= n:
            continue
        e = o[i + 1]
        if exit_kind in ("같은선", "SMA50", "VWMA100"):
            j = nt(i + 1)
            if j is None or j + 1 >= n:
                break
            xi, ex = j + 1, o[j + 1]
        else:
            R = {"R2": 2, "R3": 3}[exit_kind]
            stop = l[max(0, i - 9):i + 1].min() * 0.999
            if stop >= e or e / stop - 1 > 0.08:
                continue
            tgt = e + R * (e - stop)
            end = min(n, i + 1 + 300)
            ls, hs = l[i + 1:end], h[i + 1:end]
            js = np.flatnonzero(ls <= stop)
            jt = np.flatnonzero(hs >= tgt)
            a = js[0] if len(js) else 10 ** 9
            b = jt[0] if len(jt) else 10 ** 9
            if a == b == 10 ** 9:
                xi = end - 1 if end < n else None
                if xi is None:
                    break
                ex = o[xi]
            elif a <= b:
                xi = i + 1 + a
                ex = min(o[xi], stop)
            else:
                xi = i + 1 + b
                ex = max(o[xi], tgt)
        if p["badcum"][xi] - p["badcum"][i]:
            free = xi
            continue
        fund = p["cumf"][xi] - p["cumf"][i + 1]
        out.append((int(t[i + 1]), ex / e - 1 - COST - fund, xi - i - 1))
        free = xi
    return out


def summ(tr):
    if not tr:
        return None
    r = np.array([x[1] for x in tr])
    return {"n": len(r), "mean": r.mean() * 100, "sum": r.sum() * 100}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    raw = {s: load(s) for s in BASKET}
    fund = {s: funding(s) for s in BASKET}
    res = {}          # 조합 → 종목 → trades
    for tfn, m in TFS.items():
        for s in BASKET:
            p = prep(raw[s], m, fund[s])
            E, F = entries(p), filters(p)
            for en, (sig, line) in E.items():
                for fn, fm in F.items():
                    for xk in ("같은선", "SMA50", "VWMA100", "R2", "R3"):
                        res.setdefault((tfn, en, fn, xk), {})[s] = sim(p, sig & fm, xk, line)
        print("done", tfn, file=sys.stderr)
    pickle.dump(res, open(os.path.join(OUT, "ma_long.pkl"), "wb"))


if __name__ == "__main__":
    main()
