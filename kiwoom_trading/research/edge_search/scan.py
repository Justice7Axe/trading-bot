"""전략 계열 훑기. 체결 = 신호 다음 봉 시가, 비용 왕복 0.1%(시장가 0.05%/쪽), 레버리지 1배 수익률.
판정 ★ = 앞 반·뒤 반 모두 + & 가장 좋은 5일 빼도 + (backtest-rules). 찾기는 SOXL 앞 60%, 확인은 SOXL 뒤 40% + 다른 종목."""
from __future__ import annotations

import os
import pickle
import sys
from collections import defaultdict

import numpy as np

from kiwoom_trading.research.edge_search.data import BASKET, OUT, load, ny_session

COST = 0.001


def ev(trades):
    """trades: [(entry_t, ret)] → 요약."""
    if not trades:
        return None
    trades = sorted(trades)
    r = np.array([x[1] for x in trades]) - COST
    n = len(r)
    h = n // 2
    days = defaultdict(float)
    for (t, _), x in zip(trades, r):
        days[t // 86_400_000] += x
    top5 = sum(sorted(days.values(), reverse=True)[:5])
    star = r[:h].sum() > 0 and r[h:].sum() > 0 and r.sum() - top5 > 0
    return {"n": n, "mean": r.mean() * 100, "sum": r.sum() * 100, "win": (r > 0).mean() * 100,
            "a": r[:h].sum() * 100, "b": r[h:].sum() * 100, "ex5": (r.sum() - top5) * 100, "star": star}


class D:
    def __init__(self, sym):
        d = load(sym)
        self.sym = sym
        for k, v in d.items():
            setattr(self, k, v)
        # 분할·이상 봉 거름 (한 봉 사이 ±30% 넘는 곳 표시)
        jump = np.abs(np.log(self.o[1:] / self.c[:-1]))
        self.bad = np.concatenate([[False], jump > 0.3])
        self.day, self.mins, self.wd, self.reg = ny_session(self.t)
        self.n = len(self.t)
        self._first = {}
        for i in range(self.n):
            self._first.setdefault(self.day[i], []).append(i)

    def first_at(self, day, minute):
        """그 뉴욕 날짜에서 minute 이상 첫 봉."""
        for i in self._first.get(day, []):
            if self.mins[i] >= minute:
                return i
        return None


def trade_ret(d, i_in, i_out, side):
    """i_in 봉 시가 진입, i_out 봉 시가 청산."""
    if i_out >= d.n or i_in >= d.n or i_out <= i_in or d.bad[i_in:i_out + 1].any():
        return None
    return side * (d.o[i_out] / d.o[i_in] - 1)


# ── 계열 ────────────────────────────────────────────────────────────
def fam_session(d):
    """정규장(09:30→16:00) 롱/숏, 장외(16:00→다음 09:30) 롱/숏, 정규장 시간대별 1시간 롱."""
    out = defaultdict(list)
    days = sorted(set(d.day[d.reg]))
    for i, dy in enumerate(days):
        a, b = d.first_at(dy, 570), d.first_at(dy, 960)
        if a is None or b is None:
            continue
        r = trade_ret(d, a, b, 1)
        if r is not None:
            out["정규장 롱"].append((d.t[a], r))
            out["정규장 숏"].append((d.t[a], -r))
        if i + 1 < len(days):
            c = d.first_at(days[i + 1], 570)
            if c is not None:
                r2 = trade_ret(d, b, c, 1)
                if r2 is not None:
                    out["장외 롱"].append((d.t[b], r2))
                    out["장외 숏"].append((d.t[b], -r2))
        for h0 in range(570, 960, 60):
            x, y = d.first_at(dy, h0), d.first_at(dy, min(h0 + 60, 960))
            if x is not None and y is not None:
                r3 = trade_ret(d, x, y, 1)
                if r3 is not None:
                    out[f"{h0 // 60:02d}:{h0 % 60:02d} 1시간 롱"].append((d.t[x], r3))
                    out[f"{h0 // 60:02d}:{h0 % 60:02d} 1시간 숏"].append((d.t[x], -r3))
    return out


def fam_gap(d):
    """장외 움직임(전날 16:00→09:30) 크기별 따라가기/거스르기, 09:30→16:00."""
    out = defaultdict(list)
    days = sorted(set(d.day[d.reg]))
    for i in range(1, len(days)):
        p, a, b = d.first_at(days[i - 1], 960), d.first_at(days[i], 570), d.first_at(days[i], 960)
        if None in (p, a, b) or d.bad[p:b + 1].any():
            continue
        g = d.o[a] / d.o[p] - 1
        r = d.o[b] / d.o[a] - 1
        for th in (0.01, 0.02, 0.04):
            if g >= th:
                out[f"갭 +{th:.0%}↑ 따라 롱"].append((d.t[a], r))
                out[f"갭 +{th:.0%}↑ 거슬러 숏"].append((d.t[a], -r))
            if g <= -th:
                out[f"갭 −{th:.0%}↓ 거슬러 롱"].append((d.t[a], r))
                out[f"갭 −{th:.0%}↓ 따라 숏"].append((d.t[a], -r))
    return out


def fam_orb(d):
    """장 시작 N분 범위 돌파 → 방향 따라 진입, 손절 반대편, 16:00 청산."""
    out = defaultdict(list)
    for dy in sorted(set(d.day[d.reg])):
        idx = np.array([i for i in d._first[dy] if d.reg[i]])
        if len(idx) < 70 or d.bad[idx].any():
            continue
        end = idx[-1] + 1
        if end >= d.n:
            continue
        for N in (15, 30, 60):
            k = N // 5
            hi, lo = d.h[idx[:k]].max(), d.l[idx[:k]].min()
            for j in idx[k:-1]:
                side = 1 if d.c[j] > hi else (-1 if d.c[j] < lo else 0)
                if not side:
                    continue
                e = d.o[j + 1]
                stop = lo if side > 0 else hi
                ex = d.o[end]
                for m in range(j + 1, end):
                    if (side > 0 and d.l[m] <= stop) or (side < 0 and d.h[m] >= stop):
                        ex = min(d.o[m], stop) if side > 0 else max(d.o[m], stop)
                        break
                r = side * (ex / e - 1)
                out[f"장 시작 {N}분 돌파"].append((d.t[j + 1], r))
                out[f"장 시작 {N}분 돌파 {'롱' if side > 0 else '숏'}만"].append((d.t[j + 1], r))
                break
    return out


def fam_trend(d):
    """1시간봉 돈치안 N 돌파 진입, N/2 반대 채널 이탈 청산 (5분봉 위에서 1시간 = 12봉)."""
    out = defaultdict(list)
    c, h, l = d.c, d.h, d.l
    for N in (20, 50, 100):
        W = N * 12
        X = W // 2
        pos, e, ei = 0, 0.0, 0
        for i in range(W, d.n - 1):
            if d.bad[i]:
                pos = 0
                continue
            if pos == 0:
                hh, ll = h[i - W:i].max(), l[i - W:i].min()
                if c[i] > hh:
                    pos, e, ei = 1, d.o[i + 1], i + 1
                elif c[i] < ll:
                    pos, e, ei = -1, d.o[i + 1], i + 1
            elif (pos > 0 and c[i] < l[i - X:i].min()) or (pos < 0 and c[i] > h[i - X:i].max()):
                r = pos * (d.o[i + 1] / e - 1)
                out[f"1시간 돈치안 {N} 추세"].append((d.t[ei], r))
                out[f"1시간 돈치안 {N} 추세 {'롱' if pos > 0 else '숏'}만"].append((d.t[ei], r))
                pos = 0
    return out


def fam_meanrev(d):
    """L봉 수익률이 −k·σ 아래면 롱 H봉 보유 (위면 숏). σ = 최근 20일 L봉 수익률(겹치지 않게) 표준편차."""
    out = defaultdict(list)
    lc = np.log(d.c)
    W = 288 * 20
    for L in (6, 24, 72):
        r = np.full(d.n, np.nan)
        r[L:] = lc[L:] - lc[:-L]
        sd = np.full(d.n, np.nan)
        for i in range(W, d.n, 12):          # 1시간마다 갱신 (속도)
            sd[i:i + 12] = np.nanstd(r[i - W:i:L])
        z = r / sd
        for kk in (2.5, 3.5):
            for H in (12, 48):
                nxt = 0
                for i in np.where(np.abs(z) >= kk)[0]:
                    if i < nxt or i + H + 1 >= d.n:
                        continue
                    side = 1 if z[i] < 0 else -1
                    x = trade_ret(d, i + 1, i + 1 + H, side)
                    if x is None:
                        continue
                    out[f"{L * 5}분 {kk}σ {'급락 롱' if side > 0 else '급등 숏'} {H * 5}분"].append((d.t[i + 1], x))
                    nxt = i + H
    return out


def fam_weekend(d):
    """금 16:00 → 월 09:30 롱/숏, 월 09:30 → 16:00 주말 움직임 거스르기."""
    out = defaultdict(list)
    for f in sorted(set(d.day[(d.wd == 4) & d.reg])):
        a, b, c = d.first_at(f, 960), d.first_at(f + 3, 570), d.first_at(f + 3, 960)
        if None in (a, b):
            continue
        r = trade_ret(d, a, b, 1)
        if r is None:
            continue
        out["주말 롱 (금 마감→월 시작)"].append((d.t[a], r))
        out["주말 숏"].append((d.t[a], -r))
        if c is not None:
            r2 = trade_ret(d, b, c, 1)
            if r2 is not None:
                out["월요일 주말 움직임 거스르기"].append((d.t[b], -np.sign(r) * r2))
    return out


FAMS = [fam_session, fam_gap, fam_orb, fam_trend, fam_meanrev, fam_weekend]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    res = {}   # 전략 → {종목: trades}
    for s in BASKET:
        d = D(s)
        for f in FAMS:
            for k, v in f(d).items():
                res.setdefault(k, {})[s] = v
        print("done", s, file=sys.stderr)
    pickle.dump(res, open(os.path.join(OUT, "scan.pkl"), "wb"))
    sox = load("SOXLUSDT")
    cut = sox["t"][int(len(sox["t"]) * 0.6)]
    print(f"찾기 구간 SOXL 앞 60% (~{cut}), 비용 왕복 {COST:.1%}")
    print(f"{'전략':<30}{'IS건':>5}{'IS%':>7}{'OOS건':>6}{'OOS%':>7}{'★':>3} | {'타종목+':>8}{'타종목★':>8}{'타종목건당%':>10}")
    rows = []
    for k, per in res.items():
        tr = per.get("SOXLUSDT", [])
        is_ = ev([x for x in tr if x[0] < cut])
        oos = ev([x for x in tr if x[0] >= cut])
        others = [o for o in (ev(v) for s, v in per.items() if s != "SOXLUSDT" and v) if o]
        allr = [x[1] - COST for s, v in per.items() if s != "SOXLUSDT" for x in v]
        rows.append((k, is_, oos, sum(o["sum"] > 0 for o in others), sum(o["star"] for o in others), len(others),
                     np.mean(allr) * 100 if allr else np.nan))
    rows.sort(key=lambda x: -(x[1]["mean"] if x[1] else -99))
    for k, is_, oos, pos, st, no, bm in rows:
        if not is_:
            continue
        o = f"{oos['n']:>6}{oos['mean']:>+7.2f}{'★' if oos['star'] else '':>3}" if oos else f"{'-':>16}"
        print(f"{k:<30}{is_['n']:>5}{is_['mean']:>+7.2f}{o} | {pos:>3}/{no:<4}{st:>3}/{no:<4}{bm:>+10.3f}")


if __name__ == "__main__":
    main()
