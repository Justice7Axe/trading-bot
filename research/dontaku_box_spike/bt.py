r"""돈타쿠 '박스권 횡보 → 위로 스파이크 → 숏' 15분봉 시험 (2026-12-07, 연구 기록 — 규칙 변경 제안 아님).

원문: 텔레그램 t.me/dontak00 #7221(2026-09-22), 실제 사례 화면 #7230(2026-09-25, 15분봉 MA50·WMA20·거래량 SMA9),
숏 접는 조건 #7184.

박스: 스파이크 봉 i 직전 N봉(i-N..i-1) 고가 최대 = 상단, 저가 최소 = 하단, (상단-하단)/평균 종가 <= X.
스파이크: i 봉 고가 >= 상단 x (1+Y). 직전 신호 뒤 COOLDOWN 봉 안에 나온 스파이크는 뺌.
진입 (숏):
  a  = 스파이크 봉 i 종가가 박스 상단 아래로 마감(윗꼬리 실패) → i 종가
  bK = i..i+K 중 처음으로 종가가 박스 상단 아래로 마감한 봉 j 종가 (K=1, 4)
필터: 거래량(스파이크 봉 거래량 >= 직전 9봉 평균 x m), 추세(진입 종가 < MA50 또는 < WMA20),
     펀딩(진입 때 마지막 정산 펀딩률 >= 0.01% / > 0.01%).
대조군:
  BRK  = 스파이크 봉 i 종가에 바로 숏 (복귀 확인 없음)
  LONG = 스파이크 봉 i 종가에 롱 (돌파 추종)
  RND  = 신호마다 같은 종목·같은 하루 중 시각(15분 칸)·앞뒤 90일 안 무작위 20봉에 같은 손절·목표 비율로 숏
청산 (숏 손절 = 진입까지 나온 최고가, 위험 최소 0.15%):
  R15·R2 = 위험 x 1.5·2 익절, 32봉 지나면 종가
  BOX    = 박스 하단 익절, 96봉 지나면 종가
  MA50   = 종가가 MA50 위로 마감하면 그 종가, 96봉 지나면 종가
  고정 보유 4·8·16·32봉 종가
  같은 봉에서 손절·익절 둘 다 닿으면 손절로 침. 시가가 손절가를 넘어 열리면 시가에 손절.
  BRK·LONG 손절: BRK = 스파이크 봉 고가, LONG = 스파이크 봉 저가 (위험 최소 0.15%).
비용: 매매 한 번마다 수수료 0.05% + 미끄러짐 0.02% (왕복 0.14%) + 실제 펀딩(숏은 받음, 롱은 냄).
시장 구간: 신호 직전 30일(2880봉) 수익률 > +10% 상승, < -10% 하락, 그 사이 횡보.
기본안(결과 보기 전에 정함): N=96, X=3%, Y=0.2%, 진입 b4, 필터 없음, 청산 R2.

실행: python research/dontaku_box_spike/bt.py  → 표 출력 + result.json (같은 폴더, 커밋 안 함)
"""
import bisect
import itertools
import json
import os
import sys

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
DATA = r"D:\Ellie\trading\data\research\dontaku_box_spike"
SYMS = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
COST = 0.0007
START = pd.Timestamp("2021-01-01", tz="UTC").value // 10**6
HS = [4, 8, 16, 32]
GRID = dict(N=[48, 96, 192], X=[0.02, 0.03, 0.04], Y=[0.002, 0.005], E=["a", "b1", "b4"],
            vol=[0, 2], trend=["none", "ma50", "wma20"], fund=["none", "ge", "gt"])
BASE = dict(N=96, X=0.03, Y=0.002, E="b4", vol=0, trend="none", fund="none")
EXITS = ["R15", "R2", "BOX", "MA50"]
COOLDOWN = 32
MIN_RISK = 0.0015
N_RND = 20
REG_LB = 2880
CASE_T = pd.Timestamp("2026-09-25 11:00", tz="UTC").value // 10**6  # #7230 스파이크 봉 (UTC)
RNG = np.random.default_rng(7)


def load(sym):
    k = pd.read_csv(os.path.join(DATA, f"{sym}_15m.csv"))
    f = pd.read_csv(os.path.join(DATA, f"{sym}_funding.csv"))
    d = {c: k[c].to_numpy(float) for c in "ohlcv"}
    d["t"] = k["t"].to_numpy(np.int64)
    d["ft"] = f["t"].to_numpy(np.int64)
    d["fr"] = f["rate"].to_numpy(float)
    d["fcum"] = np.concatenate([[0.0], np.cumsum(d["fr"])])
    c = pd.Series(d["c"])
    d["ma50"] = c.rolling(50).mean().to_numpy()
    w = np.arange(1, 21, dtype=float)
    wma = np.convolve(d["c"], w[::-1] / w.sum(), mode="valid")  # 마지막 봉 무게 20
    d["wma20"] = np.concatenate([np.full(19, np.nan), wma])
    d["vsma9"] = pd.Series(d["v"]).rolling(9).mean().shift(1).to_numpy()  # i-9..i-1
    ret30 = c / c.shift(REG_LB) - 1
    d["reg"] = np.where(ret30.isna(), "", np.where(ret30 > 0.10, "상승", np.where(ret30 < -0.10, "하락", "횡보")))
    d["year"] = pd.to_datetime(d["t"], unit="ms").year.to_numpy()
    d["box"] = {}
    for n in GRID["N"]:
        hi = pd.Series(d["h"]).rolling(n).max().shift(1).to_numpy()
        lo = pd.Series(d["l"]).rolling(n).min().shift(1).to_numpy()
        mc = c.rolling(n).mean().shift(1).to_numpy()
        d["box"][n] = (hi, lo, (hi - lo) / mc)
    d["memo"] = {}
    return d


def fund(d, t0, t1):
    """t0 < 펀딩시각 <= t1 펀딩률 합."""
    a = bisect.bisect_right(d["ft"], t0)
    b = bisect.bisect_right(d["ft"], t1)
    return d["fcum"][b] - d["fcum"][a]


def last_fund(d, t):
    i = bisect.bisect_right(d["ft"], t) - 1
    return d["fr"][i] if i >= 0 else np.nan


def pnl(d, j, x_i, x_px, side):
    e = d["c"][j]
    r = (x_px - e) / e * side - 2 * COST
    return r - side * fund(d, d["t"][j], d["t"][x_i])


def trade(d, j, side, stop, target, H, ma_exit=False):
    """j 종가 진입. side -1 숏 / 1 롱. 결과 (순수익, 청산 봉)."""
    o, h, l, c, n = d["o"], d["h"], d["l"], d["c"], len(d["c"])
    end = min(j + H, n - 1)
    for k in range(j + 1, end + 1):
        if side < 0:
            if h[k] >= stop:
                return pnl(d, j, k, max(stop, o[k]), side), k
            if target is not None and l[k] <= target:
                return pnl(d, j, k, min(target, o[k]), side), k
            if ma_exit and c[k] > d["ma50"][k]:
                return pnl(d, j, k, c[k], side), k
        else:
            if l[k] <= stop:
                return pnl(d, j, k, min(stop, o[k]), side), k
            if target is not None and h[k] >= target:
                return pnl(d, j, k, max(target, o[k]), side), k
    return pnl(d, j, end, c[end], side), end


def exits_for(d, j, side, risk, box_tgt):
    """같은 손절 비율로 모든 청산 규칙 돌림. box_tgt 는 진입가 대비 하락 비율(숏 기준). 같은 입력은 저장해 둠."""
    key = (j, side, risk, box_tgt)
    if key not in d["memo"]:
        d["memo"][key] = _exits(d, j, side, risk, box_tgt)
    return d["memo"][key]


def _exits(d, j, side, risk, box_tgt):
    e = d["c"][j]
    stop = e * (1 - side * risk)
    out = {}
    out["R15"] = trade(d, j, side, stop, e * (1 + side * 1.5 * risk), 32)[0]
    out["R2"] = trade(d, j, side, stop, e * (1 + side * 2 * risk), 32)[0]
    out["BOX"] = trade(d, j, side, stop, e * (1 + side * box_tgt) if box_tgt > 0 else None, 96)[0]
    out["MA50"] = trade(d, j, side, stop, None, 96, ma_exit=(side < 0))[0]
    n = len(d["c"])
    for H in HS:
        k = min(j + H, n - 1)
        out[f"h{H}"] = pnl(d, j, k, d["c"][k], side)
    return out


def signals(d, P, spikes=False):
    """조건 맞는 스파이크마다 dict. spikes=True 면 복귀·추세·펀딩 조건을 못 맞춘 스파이크도 j=None 으로 돌려줌
    (대조군 BRK·LONG 은 나중 복귀 여부를 모르는 시점에 들어가므로 모든 스파이크로 계산함)."""
    hi, lo, wid = d["box"][P["N"]]
    h, c, n = d["h"], d["c"], len(d["c"])
    with np.errstate(invalid="ignore"):
        cand = np.nonzero((d["t"] >= START) & (wid <= P["X"]) & (h >= hi * (1 + P["Y"])))[0]
    K = {"a": 0, "b1": 1, "b4": 4}[P["E"]]
    out, last = [], -10**9
    for i in cand:
        if i - last < COOLDOWN or i + 100 >= n:
            continue
        if P["vol"] and not (d["v"][i] >= P["vol"] * d["vsma9"][i]):
            continue
        top = hi[i]
        last = i  # 스파이크가 나온 뒤 COOLDOWN 동안 새 스파이크 안 셈 (진입 여부와 무관)
        s = dict(i=int(i), j=None, top=top, bot=lo[i], stop=None)
        j = next((x for x in range(i, i + K + 1) if c[x] < top), None)
        ok = j is not None
        if ok and P["trend"] == "ma50":
            ok = c[j] < d["ma50"][j]
        if ok and P["trend"] == "wma20":
            ok = c[j] < d["wma20"][j]
        if ok and P["fund"] != "none":
            fr = last_fund(d, d["t"][j])
            ok = fr >= 0.0001 - 1e-12 if P["fund"] == "ge" else fr > 0.0001 + 1e-12
        if ok:
            s.update(j=int(j), stop=h[i:j + 1].max())
        if ok or spikes:
            out.append(s)
    return out


def run(d, P, controls=False):
    """행마다 SIG(신호 숏) 와, controls=True 면 BRK·LONG(모든 스파이크)·RND(신호마다) 청산 결과."""
    rows = []
    for s in signals(d, P, spikes=controls):
        i, j = s["i"], s["j"]
        r = dict(t=int(d["t"][i]), year=int(d["year"][i]), reg=str(d["reg"][i]))
        if j is not None:
            e = d["c"][j]
            risk = max((s["stop"] - e) / e, MIN_RISK)
            box_tgt = (e - s["bot"]) / e
            r["SIG"] = exits_for(d, j, -1, risk, box_tgt)
        if controls:
            ei = d["c"][i]
            r["BRK"] = exits_for(d, i, -1, max((d["h"][i] - ei) / ei, MIN_RISK), max((ei - s["bot"]) / ei, 0))
            r["LONG"] = exits_for(d, i, 1, max((ei - d["l"][i]) / ei, MIN_RISK), 0)
            if j is not None:
                # 같은 하루 중 시각 칸(96봉 간격), 앞뒤 90일 안 무작위 봉
                offs = RNG.integers(-90, 91, size=N_RND * 3)
                cand = [j + 96 * int(o) for o in offs if o != 0]
                cand = [x for x in cand if REG_LB <= x < len(d["c"]) - 100][:N_RND]
                rr = [exits_for(d, x, -1, risk, box_tgt) for x in cand]
                r["RND"] = {k: float(np.mean([z[k] for z in rr])) for k in rr[0]}
        rows.append(r)
    return rows


def stats(x):
    x = np.asarray(x, float)
    if len(x) == 0:
        return dict(n=0)
    win, loss = x[x > 0].sum(), -x[x < 0].sum()
    eq = np.cumsum(x)
    dd = float((np.maximum.accumulate(np.concatenate([[0], eq])) - np.concatenate([[0], eq])).max())
    t = x.mean() / (x.std(ddof=1) / np.sqrt(len(x))) if len(x) > 1 and x.std() > 0 else 0.0
    return dict(n=int(len(x)), win=float((x > 0).mean()), mean=float(x.mean()), med=float(np.median(x)),
                pf=float(win / loss) if loss > 0 else float("inf"), cum=float(x.sum()), mdd=dd, t=float(t))


def fmt(s):
    if s["n"] == 0:
        return "0건"
    return (f"{s['n']}건 승률 {s['win']*100:.0f}% 평균 {s['mean']*100:+.3f}% 중앙 {s['med']*100:+.3f}% "
            f"PF {s['pf']:.2f} 누적 {s['cum']*100:+.1f}% 낙폭 {s['mdd']*100:.1f}% t {s['t']:.1f}")


def pooled(res, key, g="SIG"):
    xs = []
    for sym in res:
        for r in res[sym]:
            if g in r:
                xs.append((r["t"], r[g][key]))
    xs.sort()
    return [x for _, x in xs]


def main():
    D = {s: load(s) for s in SYMS}
    print("자료:", {s: (len(D[s]["c"]), str(pd.to_datetime(D[s]["t"][-1], unit="ms"))) for s in SYMS})
    keys = EXITS + [f"h{H}" for H in HS]

    # 1) 기본안 + 대조군
    base = {s: run(D[s], BASE, controls=True) for s in SYMS}
    print("\n=== 기본안", BASE, "===")
    out = {"base": {}}
    for k in keys:
        line = {g: stats(pooled(base, k, g)) for g in ["SIG", "BRK", "LONG", "RND"]}
        out["base"][k] = line
        print(f"[{k}]")
        for g in line:
            print(f"   {g:4s} {fmt(line[g])}")
    # 종목·연도·구간
    out["base_sym"], out["base_year"], out["base_reg"] = {}, {}, {}
    for k in ["R2", "BOX", "MA50", "h16", "h32"]:
        print(f"\n[{k}] 종목별 / 연도별 / 구간별 (신호 vs 무작위)")
        for s in SYMS:
            a, b = stats([r["SIG"][k] for r in base[s] if "SIG" in r]), stats([r["RND"][k] for r in base[s] if "RND" in r])
            out["base_sym"].setdefault(k, {})[s] = (a, b)
            print(f"   {s} {fmt(a)} | RND 평균 {b.get('mean', 0)*100:+.3f}%")
        allr = [r for s in SYMS for r in base[s] if "SIG" in r]
        for y in sorted({r["year"] for r in allr}):
            a = stats([r["SIG"][k] for r in allr if r["year"] == y])
            b = stats([r["RND"][k] for r in allr if r["year"] == y])
            out["base_year"].setdefault(k, {})[y] = (a, b)
            print(f"   {y} {fmt(a)} | RND 평균 {b['mean']*100:+.3f}%")
        for g in ["상승", "하락", "횡보"]:
            a = stats([r["SIG"][k] for r in allr if r["reg"] == g])
            b = stats([r["RND"][k] for r in allr if r["reg"] == g])
            out["base_reg"].setdefault(k, {})[g] = (a, b)
            print(f"   {g} {fmt(a)} | RND 평균 {b.get('mean', 0)*100:+.3f}%")

    # 2) 2026-09-25 사례
    print("\n=== 2026-09-25 #7230 사례 (BTCUSDT) ===")
    d = D["BTCUSDT"]
    ci = int(np.searchsorted(d["t"], CASE_T))
    case = []
    for P in (dict(zip(GRID, v)) for v in itertools.product(*GRID.values())):
        for s in signals(d, P):
            if abs(s["i"] - ci) <= 4:
                e = d["c"][s["j"]]
                risk = max((s["stop"] - e) / e, MIN_RISK)
                ex = exits_for(d, s["j"], -1, risk, (e - s["bot"]) / e)
                case.append(dict(P=P, spike=str(pd.to_datetime(d["t"][s["i"]], unit="ms")),
                                 entry=str(pd.to_datetime(d["t"][s["j"]], unit="ms")), px=e, stop=s["stop"],
                                 top=s["top"], bot=s["bot"], **{k: ex[k] for k in keys}))
    for n in GRID["N"]:
        hi, lo, wid = d["box"][n]
        print(f"   N={n}: 상단 {hi[ci]:.1f} 하단 {lo[ci]:.1f} 폭 {wid[ci]*100:.2f}% 스파이크 고가 {d['h'][ci]:.1f}"
              f" (+{(d['h'][ci]/hi[ci]-1)*100:.2f}%) MA50 {d['ma50'][ci+1]:.1f} WMA20 {d['wma20'][ci+1]:.1f}"
              f" 펀딩 {last_fund(d, d['t'][ci])*100:.4f}% 거래량/SMA9 {d['v'][ci]/d['vsma9'][ci]:.2f}")
    print(f"   잡은 조합 {len(case)} / {np.prod([len(v) for v in GRID.values()])}")
    if case:
        c0 = next((c for c in case if c["P"] == BASE), case[0])
        print("   예:", {k: (round(v * 100, 2) if isinstance(v, float) and abs(v) < 1 else v) for k, v in c0.items()})
    out["case"] = case

    # 3) 전체 격자 부호
    print("\n=== 격자 전체 (청산 R2 / h16 / BOX / MA50, 세 종목 합산·종목별) ===")
    grid = []
    for v in itertools.product(*GRID.values()):
        P = dict(zip(GRID, v))
        res = {s: run(D[s], P) for s in SYMS}
        g = dict(P=P)
        for k in ["R2", "BOX", "MA50", "h16", "h32"]:
            g[k] = stats(pooled(res, k))
            g[k + "_sym"] = {s: stats([r["SIG"][k] for r in res[s]]) for s in SYMS}
            yrs = {}
            for s in SYMS:
                for r in res[s]:
                    yrs.setdefault(r["year"], []).append(r["SIG"][k])
            g[k + "_year"] = {y: float(np.mean(x)) for y, x in yrs.items()}
        grid.append(g)
    out["grid"] = grid
    for k in ["R2", "BOX", "MA50", "h16", "h32"]:
        ok = [g for g in grid if g[k]["n"] >= 30]
        pos = [g for g in ok if g[k]["mean"] > 0]
        ms = [g[k]["mean"] for g in ok]
        print(f"[{k}] 30건 이상 조합 {len(ok)}개 중 평균 + {len(pos)}개, 평균 범위 {min(ms)*100:+.3f}~{max(ms)*100:+.3f}%"
              f", 중앙 {np.median(ms)*100:+.3f}%")
        for s in SYMS:
            ss = [g[k + "_sym"][s] for g in grid if g[k + "_sym"][s]["n"] >= 20]
            print(f"     {s}: 20건 이상 {len(ss)}개 중 + {sum(x['mean'] > 0 for x in ss)}개")
    # 축별 묶음 (R2·h16 평균의 평균)
    print("\n=== 축별 (30건 이상 조합 평균, R2 / h16 / MA50) ===")
    axis = {}
    for ax, vals in GRID.items():
        for val in vals:
            sel = [g for g in grid if g["P"][ax] == val and g["R2"]["n"] >= 30]
            if not sel:
                continue
            a = [np.mean([g[k]["mean"] for g in sel]) for k in ["R2", "h16", "MA50"]]
            p = sum(g["R2"]["mean"] > 0 for g in sel)
            axis[f"{ax}={val}"] = a + [p, len(sel)]
            print(f"   {ax}={val}: R2 {a[0]*100:+.3f}% h16 {a[1]*100:+.3f}% MA50 {a[2]*100:+.3f}% (R2 + {p}/{len(sel)})")
    out["axis"] = axis
    print("\n=== 연도별 부호 (30건 이상 조합 중 그해 평균이 + 인 비율, R2 / h16) ===")
    out["year_sign"] = {}
    for y in range(2021, 2027):
        ok = [g for g in grid if g["R2"]["n"] >= 30 and y in g["R2_year"]]
        a = sum(g["R2_year"][y] > 0 for g in ok)
        b = sum(g["h16_year"][y] > 0 for g in ok)
        out["year_sign"][y] = (a, b, len(ok))
        print(f"   {y}: R2 + {a}/{len(ok)}, h16 + {b}/{len(ok)}")

    # 4) 대조군 BRK·LONG 은 진입 방식·추세·펀딩과 무관 → (N, X, Y, vol) 별로 모든 스파이크
    print("\n=== 대조군 BRK(돌파 봉 종가 숏)·LONG(돌파 봉 종가 롱), 모든 스파이크 ===")
    out["brk"] = []
    for N, X, Y, vol in itertools.product(GRID["N"], GRID["X"], GRID["Y"], GRID["vol"]):
        P = dict(BASE, N=N, X=X, Y=Y, vol=vol)
        res = {s: run(D[s], P, controls=True) for s in SYMS}
        row = dict(P=dict(N=N, X=X, Y=Y, vol=vol))
        for g in ["BRK", "LONG"]:
            for k in ["R2", "h4", "h16"]:
                row[f"{g}_{k}"] = stats(pooled(res, k, g))
        yrs = {}
        for sym in SYMS:
            for r in res[sym]:
                yrs.setdefault(r["year"], []).append(r["BRK"]["h4"])
        row["BRK_h4_year"] = {y: float(np.mean(x)) for y, x in sorted(yrs.items())}
        out["brk"].append(row)
        print(f"   N={N} X={X} Y={Y} vol={vol}: n={row['BRK_h4']['n']} BRK h4 {row['BRK_h4']['mean']*100:+.3f}% "
              f"h16 {row['BRK_h16']['mean']*100:+.3f}% R2 {row['BRK_R2']['mean']*100:+.3f}% | LONG h4 "
              f"{row['LONG_h4']['mean']*100:+.3f}% R2 {row['LONG_R2']['mean']*100:+.3f}% | BRK h4 연도 "
              + " ".join(f"{y % 100}:{m*100:+.2f}" for y, m in row["BRK_h4_year"].items()))

    top = sorted([g for g in grid if g["R2"]["n"] >= 30], key=lambda g: -g["R2"]["mean"])[:10]
    print("\n=== R2 상위 10 (골라 쓰면 부풀려진 값) ===")
    for g in top:
        print("  ", g["P"], fmt(g["R2"]), {y: round(m * 100, 2) for y, m in sorted(g["R2_year"].items())})
    with open(os.path.join(os.path.dirname(__file__), "result.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, default=str)


if __name__ == "__main__":
    main()
