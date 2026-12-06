r"""돈타쿠 '장대양봉 뒤 횡보 = 롱 자리' 15분봉 시험 (2026-12-06, 연구 기록 — 규칙 변경 제안 아님).

원문: 텔레그램 t.me/dontak00 #7184(2026-08-24), #7173(2026-08-20), 차트 #7230(15분봉, MA50·WMA20·거래량 SMA9).

장대양봉(i): 양봉, 몸통 >= 직전 N봉 평균 몸통 x k, 거래량 >= 직전 9봉 거래량 평균 x m.
횡보 확인(S): i+1..i+W 저가가 모두 (종가 - 몸통 x r) 이상 → i+W 종가에 롱.
대조군 A: i 종가에 바로 숏 (조건 없음).
대조군 B: 같은 W봉 안에 저가가 (종가 - 몸통 x r) 아래로 내려감(되돌림 깊음) → i+W 종가에 롱.
참고 ALL: 장대양봉 뒤 W봉 종가 롱 (S+B, 횡보 조건 없음). 참고 BASE: 아무 봉 종가 롱(같은 기간 기본 흐름).

비용: 수수료 0.05% + 미끄러짐 0.02% (한 번 매매마다, 왕복 0.14%) + 펀딩(롱은 냄, 숏은 받음).
거래 단위: 롱 손절 = 장대양봉 저가, 숏(A) 손절 = 종가 + 몸통, 익절 = 위험 x R(1.5, 2), 32봉 지나면 종가 청산.
같은 봉에서 손절·익절 둘 다 닿으면 손절로 침. 종목마다 한 번에 하나만 보유.
시장 구간: 신호 시점 직전 30일(2880봉) 수익률 > +10% 상승, < -10% 하락, 그 사이 횡보.

실행: python research/dontaku_squeeze/bt.py  → 표 출력 + result.json
"""
import bisect
import csv
import itertools
import json
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
DATA = r"D:\Ellie\trading\data\research\dontaku_squeeze"
SYMS = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
MS = 900_000
COST = 0.0007  # 한쪽 수수료 0.05% + 미끄러짐 0.02%
HS = [4, 8, 16, 32]
N_BODY = 20
GRID = dict(k=[2, 3, 5], m=[2, 3, 5], W=[4, 8, 12], r=[0.38, 0.5])
RS = [1.5, 2.0]
TIMEOUT = 32
REG_LB = 2880


def load(sym):
    with open(os.path.join(DATA, f"{sym}_15m.csv")) as f:
        a = np.array([list(map(float, r)) for r in list(csv.reader(f))[1:]])
    with open(os.path.join(DATA, f"{sym}_funding.csv")) as f:
        fr = [(int(r[0]), float(r[1])) for r in list(csv.reader(f))[1:]]
    return {"t": a[:, 0].astype(np.int64), "o": a[:, 1], "h": a[:, 2], "l": a[:, 3], "c": a[:, 4], "v": a[:, 5],
            "ft": [x[0] for x in fr], "fcum": np.concatenate([[0.0], np.cumsum([x[1] for x in fr])])}


def fund(d, t0, t1):
    """t0 < 펀딩시각 <= t1 펀딩률 합."""
    a = bisect.bisect_right(d["ft"], t0)
    b = bisect.bisect_right(d["ft"], t1)
    return d["fcum"][b] - d["fcum"][a]


def prep(d):
    o, c, v = d["o"], d["c"], d["v"]
    body = np.abs(c - o)
    n = len(c)
    avg_body = np.full(n, np.nan)
    cs = np.concatenate([[0.0], np.cumsum(body)])
    avg_body[N_BODY:] = (cs[N_BODY:n] - cs[:n - N_BODY]) / N_BODY  # i-N..i-1
    cv = np.concatenate([[0.0], np.cumsum(v)])
    vsma = np.full(n, np.nan)
    vsma[9:] = (cv[9:n] - cv[:n - 9]) / 9
    ret30 = np.full(n, np.nan)
    ret30[REG_LB:] = c[REG_LB:] / c[:n - REG_LB] - 1
    reg = np.where(np.isnan(ret30), "", np.where(ret30 > 0.10, "상승", np.where(ret30 < -0.10, "하락", "횡보")))
    d.update(body=body, avg_body=avg_body, vsma=vsma, reg=reg)


def big_candles(d, k, m):
    o, c, v = d["o"], d["c"], d["v"]
    with np.errstate(invalid="ignore"):
        ok = (c > o) & (d["body"] >= k * d["avg_body"]) & (v >= m * d["vsma"])
    return np.nonzero(ok)[0]


def fixed_ret(d, j, side, h):
    """j 봉 종가 진입, j+h 봉 종가 청산 순수익(비용·펀딩 포함). side 1 롱, -1 숏."""
    c, t = d["c"], d["t"]
    g = side * (c[j + h] / c[j] - 1) - COST * (1 + c[j + h] / c[j])
    return g - side * fund(d, t[j] + MS, t[j + h] + MS)


def excursion(d, j, side, h=32):
    """j 종가 진입 후 h봉 최대 유리·불리 이동(비용 빼기 전)."""
    hi = d["h"][j + 1:j + 1 + h].max() / d["c"][j] - 1
    lo = d["l"][j + 1:j + 1 + h].min() / d["c"][j] - 1
    return (hi, lo) if side == 1 else (-lo, -hi)


def trade(d, j, side, stop, R):
    """j 종가 진입, 손절·익절·32봉 시간 청산. 수익률 반환 (위험 0 이하면 None)."""
    e = d["c"][j]
    risk = (e - stop) * side
    if risk <= 0:
        return None
    tp = e + side * risk * R
    n = len(d["c"])
    x = None
    for q in range(j + 1, min(j + 1 + TIMEOUT, n)):
        hi, lo = d["h"][q], d["l"][q]
        if side == 1:
            if lo <= stop:
                x = (q, min(stop, d["o"][q]))  # 갭으로 넘으면 시가
                break
            if hi >= tp:
                x = (q, max(tp, d["o"][q]))
                break
        else:
            if hi >= stop:
                x = (q, max(stop, d["o"][q]))
                break
            if lo <= tp:
                x = (q, min(tp, d["o"][q]))
                break
    if x is None:
        q = min(j + TIMEOUT, n - 1)
        x = (q, d["c"][q])
    q, px = x
    g = side * (px / e - 1) - COST * (1 + px / e)
    return q, g - side * fund(d, d["t"][j] + MS, d["t"][q] + MS)


def events(d, k, m, W, r):
    """그룹별 (진입봉, 방향, 손절가, 장대양봉 인덱스) 목록."""
    o, c, l, h = d["o"], d["c"], d["l"], d["h"]
    n = len(c)
    out = {"S": [], "A": [], "B": [], "ALL": []}
    last = -10**9
    for i in big_candles(d, k, m):
        if i - last <= W:  # 직전 장대양봉 확인 구간 안에서 또 나오면 겹침이라 뺌
            continue
        last = i
        if i + W + max(HS) >= n:
            continue
        floor = c[i] - r * d["body"][i]
        side_ok = l[i + 1:i + W + 1].min() >= floor
        j = i + W
        out["A"].append((i, -1, c[i] + d["body"][i], i))
        out["ALL"].append((j, 1, l[i], i))
        out["S" if side_ok else "B"].append((j, 1, l[i], i))
    return out


def stats(xs):
    xs = np.asarray(xs)
    if len(xs) == 0:
        return {"n": 0}
    return {"n": int(len(xs)), "mean": float(xs.mean()), "med": float(np.median(xs)), "win": float((xs > 0).mean())}


def trade_stats(d, evs, R):
    gs, busy = [], -1
    for j, side, stop, i in evs:
        if j <= busy:
            continue
        res = trade(d, j, side, stop, R)
        if res is None:
            continue
        busy, g = res
        gs.append(g)
    if not gs:
        return {"n": 0}
    gs = np.array(gs)
    w, lz = gs[gs > 0], gs[gs <= 0]
    eq = np.cumprod(1 + gs)
    mdd = float((eq / np.maximum.accumulate(eq) - 1).min())
    return {"n": int(len(gs)), "mean": float(gs.mean()), "win": float((gs > 0).mean()),
            "pf": float(w.sum() / -lz.sum()) if len(lz) and lz.sum() < 0 else None,
            "sum": float(gs.sum()), "mdd": mdd}


def main():
    D = {s: load(s) for s in SYMS}
    for d in D.values():
        prep(d)
    res = {"base": {}, "grid": []}
    # 기본 흐름: 아무 봉 종가 롱 h봉 (비용 포함)
    for s, d in D.items():
        n = len(d["c"])
        idx = np.arange(REG_LB, n - max(HS), 16)
        res["base"][s] = {h: stats([fixed_ret(d, j, 1, h) for j in idx]) for h in HS}
    for k, m, W, r in itertools.product(GRID["k"], GRID["m"], GRID["W"], GRID["r"]):
        row = {"k": k, "m": m, "W": W, "r": r, "sym": {}}
        pooled = {g: {h: [] for h in HS} for g in ["S", "A", "B", "ALL"]}
        pooled_mfe = {g: [] for g in ["S", "A", "B", "ALL"]}
        pooled_reg = {g: {rg: [] for rg in ["상승", "하락", "횡보"]} for g in ["S", "A", "B", "ALL"]}
        for s, d in D.items():
            ev = events(d, k, m, W, r)
            sr = {}
            for g, lst in ev.items():
                hr = {h: [fixed_ret(d, j, side, h) for j, side, _, _ in lst] for h in HS}
                for h in HS:
                    pooled[g][h] += hr[h]
                exc = [excursion(d, j, side) for j, side, _, _ in lst]
                pooled_mfe[g] += exc
                for (j, side, _, i), x in zip(lst, hr[16]):
                    if d["reg"][i]:
                        pooled_reg[g][d["reg"][i]].append(x)
                sr[g] = {"h": {h: stats(hr[h]) for h in HS},
                         "trade": {R: trade_stats(d, lst, R) for R in RS}}
            row["sym"][s] = sr
        row["pooled"] = {}
        for g in pooled:
            exc = np.array(pooled_mfe[g]) if pooled_mfe[g] else np.zeros((0, 2))
            row["pooled"][g] = {
                "h": {h: stats(pooled[g][h]) for h in HS},
                "mfe_med": float(np.median(exc[:, 0])) if len(exc) else None,
                "mae_med": float(np.median(exc[:, 1])) if len(exc) else None,
                "reg16": {rg: stats(v) for rg, v in pooled_reg[g].items()},
                "trade": {R: {"n": sum(row["sym"][s][g]["trade"][R]["n"] for s in SYMS),
                              "sum": sum(row["sym"][s][g]["trade"][R].get("sum", 0) for s in SYMS)} for R in RS},
            }
        res["grid"].append(row)
    with open(os.path.join(os.path.dirname(__file__), "result.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, separators=(",", ":"), default=str)
    report(res)


def pct(x):
    return "-" if x is None else f"{x*100:+.2f}%"


def report(res):
    print("## 기본 흐름 (아무 봉 롱, 비용 포함) 평균 / 승률")
    for s, b in res["base"].items():
        print(s, " ".join(f"{h}봉 {pct(b[h]['mean'])}/{b[h]['win']*100:.0f}%" for h in HS))
    print("\n## 파라미터별 3종목 합산: 16봉 평균(승률) / 32봉 평균 — S 횡보 롱 · A 직후 숏 · B 깊은 되돌림 롱 · ALL")
    print("k m W r | nS nB nA | S16 S32 | A16 A32 | B16 B32 | ALL16 | S거래R2 합 | A거래R2 합 | B거래R2 합")
    for row in res["grid"]:
        P = row["pooled"]
        f = lambda g, h: f"{pct(P[g]['h'][h].get('mean'))}({P[g]['h'][h].get('win', 0)*100:.0f})"
        print(f"{row['k']} {row['m']} {row['W']:2} {row['r']} | {P['S']['h'][4]['n']:4} {P['B']['h'][4]['n']:4} {P['A']['h'][4]['n']:4} | "
              f"{f('S',16)} {f('S',32)} | {f('A',16)} {f('A',32)} | {f('B',16)} {f('B',32)} | {f('ALL',16)} | "
              f"{P['S']['trade'][2.0]['n']}건 {pct(P['S']['trade'][2.0]['sum'])} | {P['A']['trade'][2.0]['n']}건 {pct(P['A']['trade'][2.0]['sum'])} | "
              f"{P['B']['trade'][2.0]['n']}건 {pct(P['B']['trade'][2.0]['sum'])}")


def detail(res, k, m, W, r):
    row = next(x for x in res["grid"] if (x["k"], x["m"], x["W"], x["r"]) == (k, m, W, r))
    P = row["pooled"]
    print(f"\n### 상세 k={k} m={m} W={W} r={r}")
    for g in ["S", "A", "B", "ALL"]:
        hs = " ".join(f"{h}봉 {pct(P[g]['h'][h].get('mean'))}/중앙 {pct(P[g]['h'][h].get('med'))}/승 {P[g]['h'][h].get('win', 0)*100:.0f}%" for h in HS)
        print(f"{g:3} n={P[g]['h'][4]['n']} | {hs} | 32봉 최대유리 중앙 {pct(P[g]['mfe_med'])} 최대불리 중앙 {pct(P[g]['mae_med'])}")
        print("    시장구간(16봉): " + " ".join(f"{rg} {v['n']}건 {pct(v.get('mean'))}/{v.get('win', 0)*100:.0f}%" for rg, v in P[g]["reg16"].items()))
        for s in SYMS:
            t = row["sym"][s][g]
            tr = " ".join(f"R{R}: {t['trade'][R]['n']}건 평균 {pct(t['trade'][R].get('mean'))} 승 {t['trade'][R].get('win', 0)*100:.0f}% PF {t['trade'][R].get('pf') or 0:.2f} 낙폭 {pct(t['trade'][R].get('mdd'))}" for R in RS)
            print(f"    {s} 16봉 {t['h'][16]['n']}건 {pct(t['h'][16].get('mean'))} | {tr}")


if __name__ == "__main__":
    main()
    with open(os.path.join(os.path.dirname(__file__), "result.json"), encoding="utf-8") as f:
        R = json.load(f)
    for h in R["base"].values():
        for kk in list(h):
            h[int(kk)] = h.pop(kk)
    for row in R["grid"]:
        for P in [row["pooled"]] + [row["sym"][s] for s in SYMS]:
            for g in P.values():
                g["h"] = {int(a): b for a, b in g["h"].items()}
                g["trade"] = {float(a): b for a, b in g["trade"].items()}
    for args in [(3, 3, 8, 0.5), (5, 5, 8, 0.5), (5, 5, 4, 0.38), (2, 2, 8, 0.5)]:
        detail(R, *args)
