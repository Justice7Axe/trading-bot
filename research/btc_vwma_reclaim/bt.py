r"""BTCUSDT 무기한 15분봉 VWMA100 이탈 후 재돌파 롱 · 돌파 후 재이탈 숏 (2026-12-06, 연구 기록 — 규칙 변경 제안 아님).

오너 요청: "15분봉 vwma 100 선 아래를 뚫었다가 btcusdt perpetual 오를 때 매매 하는 것 백테스트 해줘봐" + 숏 대칭도 함께.

VWMA100: 15분봉 종가 x 거래량 100봉 합 / 거래량 100봉 합 (kiwoom_trading.strategies.crypto_bulljang.core.vwma 와 같음).
롱(side=+1): 종가가 선 아래(이하)로 마감한 봉이 dur 개 이어진 뒤 종가가 다시 선 위로 마감한 봉 r → 롱.
숏(side=-1): 종가가 선 위(이상)로 마감한 봉이 dur 개 이어진 뒤 종가가 다시 선 아래로 마감한 봉 r → 숏.
  - 재돌파(기본 L=8): dur <= L. 🔥 V1·V2 방식 대조군 = dur 제한 없음 (모든 상향·하향 돌파).
  - 깊이: 이탈 구간(r 포함) 저가가 그 봉 VWMA 대비 -depth 이하로 내려갔었음 (숏은 고가 +depth 이상).
  - 기울기: VWMA100 이 4봉 전보다 높음 (숏은 낮음).
  - 거래량: r 봉 거래량 > 직전 20봉 평균.
  - 진입: r 봉 종가(기본) 또는 r+1 봉 시가.
청산 7가지: 이탈 구간 최저가(숏은 최고가) 손절 + 1.5R/2R 익절(96봉 지나면 종가), VWMA100 반대편 종가 마감 → 다음 봉 시가(최대 1344봉),
  고정 보유 4·8·16·32봉 종가. 같은 봉에서 손절·익절 둘 다 닿으면 손절로 침. 한 번에 하나만 보유(겹치는 신호 건너뜀).
비용: 한쪽 0.07%(수수료 0.05% + 미끄러짐 0.02%, 왕복 0.14%) + 실제 펀딩(롱은 + 펀딩을 냄, 숏은 받음).
대조군: V = dur 제한 없음, RND = 신호와 같은 UTC 시각(시)의 무작위 봉에 같은 방향 진입(20번 뽑아 평균, 고정 보유만).
시장 구간: 신호 직전 30일(2880봉) 수익률 > +10% 상승, < -10% 하락, 그 사이 횡보. 시험 기간 2021-01-01 ~.

실행: python research/btc_vwma_reclaim/fetch.py  (데이터) → python research/btc_vwma_reclaim/bt.py → 표 출력 + result.json
"""
import bisect
import csv
import itertools
import json
import os
import sys
import time

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from kiwoom_trading.strategies.crypto_bulljang.core import vwma  # noqa: E402

DATA = r"D:\Ellie\trading\data\research\btc_vwma_reclaim"
MS = 900_000
COST = 0.0007
START = 1609459200000  # 2021-01-01 UTC
HS = [4, 8, 16, 32]
RS = [1.5, 2.0]
R_TIMEOUT = 96
VW_MAX = 1344
EXITS = ["R1.5", "R2", "VW"] + [f"H{h}" for h in HS]
GRID = dict(L=[4, 8, 16, 32, None], depth=[0.0, 0.003, 0.007], slope=[False, True], vol=[False, True],
            entry=["close", "open"])
BASE = dict(L=8, depth=0.0, slope=False, vol=False, entry="close")
REG_LB = 2880


def load():
    with open(os.path.join(DATA, "BTCUSDT_15m.csv")) as f:
        a = np.array([list(map(float, r)) for r in list(csv.reader(f))[1:]])
    with open(os.path.join(DATA, "BTCUSDT_funding.csv")) as f:
        fr = [(int(r[0]), float(r[1])) for r in list(csv.reader(f))[1:]]
    d = {"t": a[:, 0].astype(np.int64), "o": a[:, 1], "h": a[:, 2], "l": a[:, 3], "c": a[:, 4], "v": a[:, 5],
         "ft": [x[0] for x in fr], "fcum": np.concatenate([[0.0], np.cumsum([x[1] for x in fr])])}
    c, v = d["c"], d["v"]
    n = len(c)
    d["vw"] = np.array([np.nan if x is None else x for x in vwma(list(c), list(v), 100)])
    cv = np.concatenate([[0.0], np.cumsum(v)])
    d["vavg"] = np.full(n, np.nan)
    d["vavg"][20:] = (cv[20:n] - cv[:n - 20]) / 20  # i-20..i-1
    ret30 = np.full(n, np.nan)
    ret30[REG_LB:] = c[REG_LB:] / c[:n - REG_LB] - 1
    d["reg"] = np.where(np.isnan(ret30), "", np.where(ret30 > 0.10, "상승", np.where(ret30 < -0.10, "하락", "횡보")))
    d["year"] = np.array([time.gmtime(x / 1000).tm_year for x in d["t"]])
    d["hour"] = (d["t"] // 3_600_000) % 24
    return d


def fund(d, t0, t1):
    """t0 < 펀딩시각 <= t1 펀딩률 합."""
    return d["fcum"][bisect.bisect_right(d["ft"], t1)] - d["fcum"][bisect.bisect_right(d["ft"], t0)]


def crosses(d, side):
    """방향별 모든 반대편→제자리 돌파: (r, dur, 구간 극값, 구간 최대 깊이)."""
    c, vw, lo, hi = d["c"], d["vw"], d["l"], d["h"]
    x = side * (c - vw)
    start = bisect.bisect_left(d["t"], START)
    out = []
    run = 0
    for i in range(101, len(c)):
        if np.isnan(vw[i - 1]):
            continue
        if x[i] > 0 and run > 0:
            seg = slice(i - run, i + 1)
            if side == 1:
                ext = lo[seg].min()
                depth = -(lo[seg] / vw[seg] - 1).min()
            else:
                ext = hi[seg].max()
                depth = (hi[seg] / vw[seg] - 1).max()
            if i >= start:
                out.append((i, run, ext, depth))
        run = run + 1 if x[i] <= 0 else 0
    return out


def select(d, side, cr, L, depth, slope, vol):
    vw, v, va = d["vw"], d["v"], d["vavg"]
    out = []
    for r, dur, ext, dp in cr:
        if L is not None and dur > L:
            continue
        if dp < depth:
            continue
        if slope and not side * (vw[r] - vw[r - 4]) > 0:
            continue
        if vol and not v[r] > va[r]:
            continue
        out.append((r, ext))
    return out


def sim(d, j, side, entry, ext, ex):
    """j 봉 신호 → (청산 봉, 비용·펀딩 뒤 수익률) 또는 None."""
    o, h, l, c, t, vw = d["o"], d["h"], d["l"], d["c"], d["t"], d["vw"]
    n = len(c)
    if entry == "close":
        e, te = c[j], t[j] + MS
    else:
        if j + 1 >= n:
            return None
        e, te = o[j + 1], t[j + 1]
    if ex.startswith("H"):
        q = j + int(ex[1:])
        if q >= n:
            return None
        px, tx = c[q], t[q] + MS
    elif ex == "VW":
        q = None
        for k in range(j + 1, min(j + 1 + VW_MAX, n - 1)):
            if side * (c[k] - vw[k]) < 0:
                q, px, tx = k, o[k + 1], t[k + 1]  # 다음 봉 시가 청산
                break
        if q is None:
            q = min(j + VW_MAX, n - 1)
            px, tx = c[q], t[q] + MS
    else:
        R = float(ex[1:])
        risk = side * (e - ext)
        if risk <= 0:
            return None
        stop, tp = ext, e + side * risk * R
        q = px = None
        for k in range(j + 1, min(j + 1 + R_TIMEOUT, n)):
            if side == 1:
                if l[k] <= stop:
                    q, px = k, min(stop, o[k])
                    break
                if h[k] >= tp:
                    q, px = k, max(tp, o[k])
                    break
            else:
                if h[k] >= stop:
                    q, px = k, max(stop, o[k])
                    break
                if l[k] <= tp:
                    q, px = k, min(tp, o[k])
                    break
        if q is None:
            q = min(j + R_TIMEOUT, n - 1)
            px = c[q]
        tx = t[q] + MS
    g = side * (px / e - 1) - COST * (1 + px / e)
    return q, g - side * fund(d, te, tx)


def summarize(d, trades):
    if not trades:
        return {"n": 0}
    js = np.array([j for j, _ in trades])
    gs = np.array([g for _, g in trades])
    w, lz = gs[gs > 0], gs[gs <= 0]
    eq = np.cumprod(1 + gs)
    mdd = float((eq / np.maximum.accumulate(eq) - 1).min())
    yr = {int(y): float(gs[d["year"][js] == y].sum()) for y in sorted(set(d["year"][js]))}
    reg = {}
    for rg in ["상승", "하락", "횡보"]:
        m = d["reg"][js] == rg
        reg[rg] = {"n": int(m.sum()), "mean": float(gs[m].mean()) if m.any() else None}
    return {"n": int(len(gs)), "win": float((gs > 0).mean()), "mean": float(gs.mean()), "med": float(np.median(gs)),
            "avg_w": float(w.mean()) if len(w) else None, "avg_l": float(lz.mean()) if len(lz) else None,
            "pf": float(w.sum() / -lz.sum()) if len(lz) and lz.sum() < 0 else None,
            "sum": float(gs.sum()), "cum": float(eq[-1] - 1), "mdd": mdd, "year": yr, "reg": reg}


def run_exit(d, sigs, side, entry, ex):
    trades, busy = [], -1
    for j, ext in sigs:
        if j <= busy:
            continue
        res = sim(d, j, side, entry, ext, ex)
        if res is None:
            continue
        busy, g = res
        trades.append((j, g))
    return trades


def all_events_hold(d, sigs, side, entry):
    """겹침 허용, 신호마다 고정 보유 수익률 평균 (무작위 대조군과 비교용)."""
    out = {}
    for h in HS:
        xs = [r[1] for r in (sim(d, j, side, entry, ext, f"H{h}") for j, ext in sigs) if r is not None]
        out[h] = float(np.mean(xs)) if xs else None
    return out


def random_hold(d, sigs, side, rng, draws=20):
    """신호와 같은 UTC 시(hour)의 무작위 봉 진입, 고정 보유 평균 (draws 번 평균)."""
    start = bisect.bisect_left(d["t"], START)
    n = len(d["c"])
    pool = {hr: np.nonzero(d["hour"][start:n - max(HS) - 1] == hr)[0] + start for hr in range(24)}
    out = {h: [] for h in HS}
    for _ in range(draws):
        idx = [int(rng.choice(pool[int(d["hour"][j])])) for j, _ in sigs]
        for h in HS:
            out[h].append(np.mean([sim(d, j, side, "close", 0, f"H{h}")[1] for j in idx]))
    return {h: float(np.mean(v)) for h, v in out.items()}


def main():
    d = load()
    rng = np.random.default_rng(7)
    res = {"meta": {"bars": int(len(d["c"])), "from": "2021-01-01", "to": time.strftime("%Y-%m-%d %H:%M", time.gmtime(d["t"][-1] / 1000)),
                    "px_from": float(d["c"][bisect.bisect_left(d["t"], START)]), "px_to": float(d["c"][-1])},
           "grid": [], "random": {}}
    for side in [1, -1]:
        cr = crosses(d, side)
        sd = "long" if side == 1 else "short"
        for L, depth, slope, vol, entry in itertools.product(*GRID.values()):
            sigs = select(d, side, cr, L, depth, slope, vol)
            row = {"side": sd, "L": L, "depth": depth, "slope": slope, "vol": vol, "entry": entry, "nsig": len(sigs),
                   "ex": {ex: summarize(d, run_exit(d, sigs, side, entry, ex)) for ex in EXITS}}
            if entry == "close" and depth == 0 and not slope and not vol:
                row["hold_all"] = all_events_hold(d, sigs, side, entry)
                res["random"][f"{sd}_L{L}"] = random_hold(d, sigs, side, rng)
            res["grid"].append(row)
        # 기준선: 아무 봉 진입 (16봉 간격)
        start = bisect.bisect_left(d["t"], START)
        idx = range(start, len(d["c"]) - max(HS) - 1, 16)
        res[f"base_{sd}"] = {h: float(np.mean([sim(d, j, side, "close", 0, f"H{h}")[1] for j in idx])) for h in HS}
    with open(os.path.join(os.path.dirname(__file__), "result.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, separators=(",", ":"))
    report(res)


def pct(x, nd=2):
    return "-" if x is None else f"{x*100:+.{nd}f}%"


def find(res, side, **kw):
    q = {**BASE, **kw}
    return next(r for r in res["grid"] if r["side"] == side and all(r[k] == v for k, v in q.items()))


def report(res):
    m = res["meta"]
    print(f"기간 {m['from']} ~ {m['to']} UTC, BTC {m['px_from']:,.0f} → {m['px_to']:,.0f}")
    for sd in ["long", "short"]:
        print(f"\n######## {sd} ########")
        print("기준선 아무 봉 고정 보유 평균:", " ".join(f"{h}봉 {pct(res[f'base_{sd}'][h], 3)}" for h in HS))
        print("\n## 기본안·대조군 청산별 (겹침 없이) 건수 승률 평균 중앙 PF 복리 낙폭")
        for L in [4, 8, 16, 32, None]:
            row = find(res, sd, L=L)
            print(f"-- L={L} 신호 {row['nsig']}건 | 고정 보유(겹침 허용) " +
                  " ".join(f"{h}봉 {pct(row['hold_all'][h], 3)}" for h in HS) +
                  " | 무작위 " + " ".join(f"{h}봉 {pct(res['random'][f'{sd}_L{L}'][h], 3)}" for h in HS))
            for ex in EXITS:
                s = row["ex"][ex]
                yr = " ".join(f"{y % 100}:{pct(v, 0)}" for y, v in s["year"].items())
                print(f"   {ex:5} {s['n']:5} {s['win']*100:3.0f}% {pct(s['mean'], 3)} {pct(s['med'], 3)} PF {s['pf'] or 0:.2f} "
                      f"복리 {pct(s['cum'], 0)} 낙폭 {pct(s['mdd'], 0)} | {yr}")
        print("\n## 변형 격자: 청산별 평균 손익(겹침 없이) — 부호 세기")
        for ex in EXITS:
            rows = [r for r in res["grid"] if r["side"] == sd and r["ex"][ex]["n"] >= 30]
            pos = sum(r["ex"][ex]["mean"] > 0 for r in rows)
            best = max(rows, key=lambda r: r["ex"][ex]["mean"])
            print(f"   {ex:5} {len(rows)}조합 중 + {pos} | 최고 {pct(best['ex'][ex]['mean'], 3)} "
                  f"(L={best['L']} 깊이 {best['depth']} 기울기 {best['slope']} 거래량 {best['vol']} {best['entry']}, {best['ex'][ex]['n']}건)")


if __name__ == "__main__":
    main()
