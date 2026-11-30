"""🔥 불장단타왕 노션 '매매 전략·사례' DB(라이브 10/19~11/25, 92항목) 기법 백테스트.

2026-11-30 사용자: 노션 '불장단타왕 매매 정리' 기법 백테스트 요청 → '응 진행해줘'.
- 노션 DB 대부분은 재량 대응(분할·축소·본절)·관점이라 숫자가 없음. 차트 숫자로 옮길 수 있는 자리만 골라
  N1~N8 로 정의함 (숫자는 전부 정의값, 노션 근거는 각 summary).
- 엔진·체결·공통 원칙은 가상 매매와 똑같이 `crypto_bulljang.core.replay` 를 씀 (다음 1분봉 시가 체결, 손절 먼저,
  잔고 2% 위험, 수수료 0.05%/쪽, 펀딩비, 3연속 손실 중단, 같은 자리 세 번째 금지).
- 비교용으로 이미 가상 매매 중인 10개 기법(B1~X1)도 같은 기간에 함께 돌림.
- 자료: 바이낸스 SOXLUSDT 1분봉 상장 첫날부터 (캐시 data/research/bulljang_notion/klines_1m.csv, 가상 매매 캐시와 별도).

실행: python -m kiwoom_trading.research.bulljang_notion.bt
"""
from __future__ import annotations

import csv
import os
import sys
import time

from kiwoom_trading.common.daily_store import PROJECT_ROOT
from kiwoom_trading.strategies.crypto_bulljang import core
from kiwoom_trading.strategies.crypto_bulljang.core import Bar, Context, MIN_MS, rsi
from kiwoom_trading.strategies.crypto_bulljang.rules import LADDER, RULES, Rule, _bars_since, _ok

OUT = os.path.join(PROJECT_ROOT, "data", "research", "bulljang_notion")
LIST_MS = 1767225600000   # 2026-01-01 UTC — 상장 전부터 물어 첫 봉부터 받음


def load_all() -> list[Bar]:
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "klines_1m.csv")
    bars: list[Bar] = []
    if os.path.exists(path):
        with open(path, newline="") as f:
            bars = [Bar(int(r["t"]), float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]), float(r["v"]))
                    for r in csv.DictReader(f)]
    now = int(time.time() * 1000)
    start = bars[-1].t + MIN_MS if bars else LIST_MS
    if not bars:
        # 첫 봉 찾기: 일봉으로 상장일 확인
        d = core._get(f"{core.FAPI}/klines?symbol={core.SYMBOL}&interval=1d&limit=1000&startTime={LIST_MS}")
        start = int(d[0][0])
    new = [b for b in core.fetch_1m(core.SYMBOL, start) if b.t + MIN_MS <= now]
    if new:
        bars += new
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t", "o", "h", "l", "c", "v"])
            for b in bars:
                w.writerow([b.t, b.o, b.h, b.l, b.c, b.v])
    return bars


# ── 노션 기법 N1~N8 (숫자는 정의값) ─────────────────────────────────
class N1(Rule):
    code, name, ma_based = "N1", "1분봉 25선 급한 눌림", True
    summary = ("노션 10/20 '살아 있는 상승 추세에서 1~2개 캔들로 빠르게 25선에 닿는 눌림, 완만한 하락·눕는 이평 제외'. "
               "1분봉 SMA25>SMA50>SMA200 & SMA25 가 10봉 전보다 0.2%↑ 높음 → 직전 3봉 고가가 SMA25 +0.4%↑ 였다가 "
               "이 봉 저가가 SMA25 +0.05% 안 닿고 종가 SMA25 위 → 롱. 손절 min(이 봉 저가, SMA50) −0.1%, 익절 1~4R 25%씩, 최대 60분")

    def signal(self, ctx, k):
        T = ctx.m1
        j = k
        if j < 210:
            return None
        a, b, c = T.sma25, T.sma50, T.sma200
        if not _ok(a[j], b[j], c[j], a[j - 10]):
            return None
        if not (a[j] > b[j] > c[j] and a[j] > a[j - 10] * 1.002):
            return None
        if max(T.h[j - 3:j]) < a[j] * 1.004:
            return None
        if not (T.l[j] <= a[j] * 1.0005 and T.c[j] > a[j]):
            return None
        stop = min(T.l[j], b[j]) * 0.999
        return {"side": 1, "stop": stop, "targets": LADDER, "rr_target": None, "level": a[j],
                "max_hold_min": 60, "note": f"1분봉 SMA25 {a[j]:,.3f} 급한 눌림"}


class N2(Rule):
    code, name = "N2", "급락 첫 반등 짧게"
    summary = ("노션 10/27·11/4·11/10·11/16~18·11/24·11/25 '급락 뒤 첫 반등을 짧게, 반등 약하면 축소, 전저 이탈 정리'. "
               "1분봉 60봉 안 고점→저점 −3%↓, 저점이 최근 5봉 안 → 이 봉 양봉 & 종가 > 직전 봉 고가 & 저가가 저점 안 깸 → 롱. "
               "손절 급락 저점 −0.3%. 익절 하락폭 30% 되돌림 절반(노션 '약 30%부터 줄임')·50% 나머지. "
               "진입 뒤 3봉 안 고가가 진입가 +0.3% 못 넘으면 청산(반등 약함). 최대 30분")

    def signal(self, ctx, k):
        T = ctx.m1
        j = k
        if j < 70:
            return None
        lo_i = min(range(j - 5, j), key=lambda i: T.l[i])
        lo = T.l[lo_i]
        hi = max(T.h[max(0, lo_i - 60):lo_i + 1])
        if lo / hi - 1 > -0.03:
            return None
        if min(T.l[lo_i:j]) < lo or T.l[j] < lo:
            return None
        if not (T.c[j] > T.o[j] and T.c[j] > T.h[j - 1]):
            return None
        stop = lo * 0.997
        t1, t2 = lo + 0.3 * (hi - lo), lo + 0.5 * (hi - lo)
        if t1 <= T.c[j] * 1.001:
            return None
        return {"side": 1, "stop": stop, "targets": [("px", t1, 0.5, "30% 되돌림"), ("px", t2, 0.5, "50% 되돌림")],
                "rr_target": None, "level": lo, "max_hold_min": 30, "note": f"급락 {lo / hi * 100 - 100:.1f}% 첫 반등"}

    def manage(self, ctx, k, p):
        js = _bars_since(ctx, k, p.entry_t, 1)
        if len(js) == 3 and max(ctx.m1.h[i] for i in js) < p.entry * 1.003:
            return "반등 약함"
        return ""


class N3(Rule):
    code, name, side_txt = "N3", "4시간 50선 저항 역방향 숏", "숏"
    summary = ("노션 10/27 '본주 4시간 50선 저항·급등 힘 약화 소량 숏, 저항 뚫리면 손절(98→99)'·11/9·11/10 시간봉 저항 숏. "
               "4시간봉 종가 SMA50 아래 & 직전 2시간 저점→지금 +3%↑ 급등 → 5분봉 고가가 4시간 SMA50 −0.3% 안 닿고 음봉 종가 선 아래 → 숏. "
               "손절 max(고가, 선) +0.5%, 익절 1~4R 25%씩, 최대 12시간")

    def signal(self, ctx, k):
        if not ctx.closes(5, k):
            return None
        H = ctx.tf[240]
        jh = ctx.at(240, k)
        if jh < 1 or not _ok(H.sma50[jh]):
            return None
        line = H.sma50[jh]
        if H.c[jh] >= line:
            return None
        T = ctx.tf[5]
        j = ctx.at(5, k)
        if j < 25:
            return None
        if T.h[j] / min(T.l[j - 24:j + 1]) - 1 < 0.03:
            return None
        if not (T.h[j] >= line * 0.997 and T.c[j] < line and T.c[j] < T.o[j]):
            return None
        stop = max(T.h[j], line) * 1.005
        return {"side": -1, "stop": stop, "targets": LADDER, "rr_target": None, "level": line,
                "max_hold_min": 12 * 60, "note": f"4시간 SMA50 {line:,.3f} 저항"}


class N4(Rule):
    code, name = "N4", "15분 과매도+1분 거래량"
    summary = ("노션 11/16 '15분봉에서 과매도·환경을 보고 1분봉에서 거래량과 타점'. 15분봉 RSI14 최근 2봉 중 ≤ 30 → "
               "1분봉 양봉 거래량 ≥ 20봉 평균×3 & 종가가 봉 폭 위쪽 50% → 롱. 손절 최근 10봉 저점 −0.1%, 익절 1~4R 25%씩, 최대 2시간")

    def __init__(self):
        self._r15 = None

    def signal(self, ctx, k):
        if self._r15 is None or len(self._r15) != len(ctx.tf[15]):
            self._r15 = rsi(ctx.tf[15].c, 14)
        j15 = ctx.at(15, k)
        if j15 < 2 or not any(x is not None and x <= 30 for x in self._r15[j15 - 1:j15 + 1]):
            return None
        T = ctx.m1
        j = k
        if j < 30 or not _ok(T.vavg20[j - 1]):
            return None
        rng = T.h[j] - T.l[j]
        if not (T.c[j] > T.o[j] and T.v[j] >= 3 * T.vavg20[j - 1] and rng > 0 and (T.c[j] - T.l[j]) / rng >= 0.5):
            return None
        stop = min(T.l[j - 9:j + 1]) * 0.999
        return {"side": 1, "stop": stop, "targets": LADDER, "rr_target": None, "level": T.c[j],
                "max_hold_min": 120, "note": f"15분 RSI {self._r15[j15]:.0f}·1분 거래량"}


class N5(Rule):
    code, name, ma_based = "N5", "5분봉 50선 올라탈 때", True
    summary = ("노션 메모 '캔들이 50선 탈 때 사면 자연스레 손익비가 좋아진다'. 5분봉 직전 종가 SMA50 아래 → 이 봉 종가 SMA50 위 & "
               "SMA50 이 3봉 전보다 낮지 않음 → 롱. 손절 최근 6봉 저점 −0.1%, 익절 1~4R 25%씩, 최대 12시간")

    def signal(self, ctx, k):
        if not ctx.closes(5, k):
            return None
        T = ctx.tf[5]
        j = ctx.at(5, k)
        if j < 10:
            return None
        s = T.sma50
        if not _ok(s[j], s[j - 1], s[j - 3]):
            return None
        if not (T.c[j - 1] <= s[j - 1] and T.c[j] > s[j] and s[j] >= s[j - 3]):
            return None
        stop = min(T.l[j - 5:j + 1]) * 0.999
        return {"side": 1, "stop": stop, "targets": LADDER, "rr_target": None, "level": s[j],
                "max_hold_min": 12 * 60, "note": f"5분봉 SMA50 {s[j]:,.3f} 올라탐"}


class N6(Rule):
    code, name, ma_based = "N6", "5분봉 VWMA100 지지·분할 익절", True
    summary = ("노션 10/19 '5분봉 VWMA 100 지지에서 롱, 1분봉으로 관리, 약한 반등·저항에서 분할 축소, 5분봉 지지 이탈 정리'(첫 실전 익절). "
               "5분봉 직전 3봉 종가 VWMA100 위 & VWMA100 이 5봉 전보다 높음 → 저가가 선 +0.1% 안 닿고 종가 선 위 → 롱. "
               "손절 선 −0.3%, 익절 1~4R 25%씩, 5분봉 종가 선 아래면 청산, 최대 4시간 (B1 과 달리 2봉 뒤 청산 안 함)")

    def signal(self, ctx, k):
        if not ctx.closes(5, k):
            return None
        T = ctx.tf[5]
        j = ctx.at(5, k)
        if j < 6:
            return None
        vw = T.vwma100
        if not _ok(*(vw[j - i] for i in range(6))):
            return None
        L = vw[j]
        if not (all(T.c[j - i] > vw[j - i] for i in (1, 2, 3)) and L > vw[j - 5]):
            return None
        if not (T.l[j] <= L * 1.001 and T.c[j] > L):
            return None
        return {"side": 1, "stop": L * 0.997, "targets": LADDER, "rr_target": None, "level": L,
                "max_hold_min": 240, "note": f"5분봉 VWMA100 {L:,.3f} 지지"}

    def manage(self, ctx, k, p):
        if ctx.closes(5, k):
            T = ctx.tf[5]
            j = ctx.at(5, k)
            if T.t[j] >= p.entry_t - 4 * MIN_MS and _ok(T.vwma100[j]) and T.c[j] < T.vwma100[j]:
                return "5분봉 VWMA100 이탈"
        return ""


class N7(Rule):
    code, name, ma_based = "N7", "5분봉 VWMA 돌파 추격·25선 손절", True
    summary = ("노션 10/20 '5분봉 VWMA 상향 돌파를 노렸으나 반복 실패, 돌파 추격은 25선 이탈 시 짧게 손절'. "
               "5분봉 직전 종가 VWMA100 아래 → 이 봉 종가 VWMA100 위 & 종가 > SMA25 → 롱. 손절 SMA25 −0.1%(종가와 0.1% 안이면 봉 저가 −0.1%), "
               "5분봉 종가 SMA25 아래면 청산, 익절 1~4R 25%씩, 최대 12시간")

    def signal(self, ctx, k):
        if not ctx.closes(5, k):
            return None
        T = ctx.tf[5]
        j = ctx.at(5, k)
        if j < 2:
            return None
        vw, s25 = T.vwma100, T.sma25
        if not _ok(vw[j], vw[j - 1], s25[j]):
            return None
        if not (T.c[j - 1] <= vw[j - 1] and T.c[j] > vw[j] and T.c[j] > s25[j]):
            return None
        stop = s25[j] * 0.999
        if (T.c[j] - stop) / T.c[j] < 0.001:
            stop = T.l[j] * 0.999
        return {"side": 1, "stop": stop, "targets": LADDER, "rr_target": None, "level": vw[j],
                "max_hold_min": 12 * 60, "note": f"5분봉 VWMA100 {vw[j]:,.3f} 돌파"}

    def manage(self, ctx, k, p):
        if ctx.closes(5, k):
            T = ctx.tf[5]
            j = ctx.at(5, k)
            if T.t[j] >= p.entry_t - 4 * MIN_MS and _ok(T.sma25[j]) and T.c[j] < T.sma25[j]:
                return "5분봉 SMA25 이탈"
        return ""


class N8(Rule):
    code, name = "N8", "반등 확인 뒤 눌림 롱"
    summary = ("노션 10/20 '양봉 반응 후 다음 눌림, 전저점 기준 진입·이탈 손절'·11/3 '추격보다 더 깊은 눌림'·11/24 '마지막 눌림, 짧은 무효화'. "
               "5분봉 최근 36봉 저점 L → 그 뒤 고점 H 가 L 대비 +2%↑ → H 뒤 저가가 L~H 50% 아래로 눌렸지만 L 은 안 깸 → "
               "이 봉 양봉 & 종가 > 직전 봉 고가 → 롱. 손절 L −0.2%, 익절 H 절반·나머지 3R, 최대 12시간")

    def signal(self, ctx, k):
        if not ctx.closes(5, k):
            return None
        T = ctx.tf[5]
        j = ctx.at(5, k)
        if j < 40:
            return None
        lo_i = min(range(j - 36, j - 2), key=lambda i: T.l[i])
        L = T.l[lo_i]
        hi_i = max(range(lo_i + 1, j), key=lambda i: T.h[i])
        if hi_i >= j - 1:
            return None
        H = T.h[hi_i]
        if H / L - 1 < 0.02:
            return None
        pull = min(T.l[hi_i + 1:j + 1])
        if not (L < pull <= L + 0.5 * (H - L)):
            return None
        if not (T.c[j] > T.o[j] and T.c[j] > T.h[j - 1] and T.c[j] < H * 0.995):
            return None
        stop = L * 0.998
        return {"side": 1, "stop": stop, "targets": [("px", H, 0.5, "반등 고점"), ("R", 3, 0.5, "3R")],
                "rr_target": None, "level": L, "max_hold_min": 12 * 60, "note": f"전저 {L:,.3f} 위 눌림"}


NOTION_RULES: list[Rule] = [N1(), N2(), N3(), N4(), N5(), N6(), N7(), N8()]


# ── 집계 ────────────────────────────────────────────────────────────
def r_mult(t: dict) -> float:
    risk = abs(t["entry"] - t["stop"])
    return t["side"] * (t["exit"] - t["entry"]) / risk if risk > 0 else 0.0


def stats(trs: list[dict]) -> dict:
    n = len(trs)
    if not n:
        return {"n": 0}
    rs = [r_mult(t) for t in trs]
    nets = [t["net1"] for t in trs]
    wins = [x for x in nets if x > 0]
    loss = [x for x in nets if x <= 0]
    eq, peak, mdd = 1000.0, 1000.0, 0.0
    for t in trs:
        eq = t["cash1"]
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    pf = sum(wins) / -sum(loss) if loss and sum(loss) < 0 else float("inf")
    return {"n": n, "win": len(wins) / n, "avgR": sum(rs) / n, "avg_net": sum(nets) / n,
            "pf": pf, "final1": trs[-1]["cash1"], "final2": trs[-1]["cash2"], "mdd": mdd,
            "liq": sum(t["liq2"] for t in trs)}


def run(rules: list[Rule], bars: list[Bar], rates) -> dict[str, list[dict]]:
    ctx = Context(bars)
    st = core.State()
    trades = core.replay(ctx, st, rates, rules=rules)
    st.events.clear()
    out: dict[str, list[dict]] = {r.code: [] for r in rules}
    for t in trades:
        out[t["code"]].append(t)
    return out


def main():
    from kiwoom_trading.strategies.crypto_align.core import load_funding
    sys.stdout.reconfigure(encoding="utf-8")
    bars = load_all()
    rates = load_funding(core.SYMBOL)
    d0 = time.strftime("%Y-%m-%d", time.gmtime(bars[0].t / 1000))
    d1 = time.strftime("%Y-%m-%d", time.gmtime(bars[-1].t / 1000))
    print(f"SOXLUSDT 1분봉 {len(bars):,}개 {d0} ~ {d1}, 첫 종가 {bars[0].c} → 끝 종가 {bars[-1].c}")
    rules = NOTION_RULES + list(RULES)
    res = run(rules, bars, rates)
    mid = bars[len(bars) // 2].t
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "trades.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = None
        for code, trs in res.items():
            for t in trs:
                row = dict(t, R=round(r_mult(t), 3),
                           entry_kst=time.strftime("%Y-%m-%d %H:%M", time.gmtime(t["entry_t"] / 1000 + 9 * 3600)))
                if w is None:
                    w = csv.DictWriter(f, fieldnames=list(row))
                    w.writeheader()
                w.writerow(row)
    hdr = f"{'기법':<26}{'건':>5}{'승률':>7}{'평균R':>8}{'건당%':>8}{'손익비':>7}{'1배 잔고':>10}{'2배 잔고':>10}{'낙폭':>8}{'강청':>5} | {'앞 절반 평균R':>12}{'뒤 절반 평균R':>12}"
    print(hdr)
    for r in rules:
        trs = res[r.code]
        s = stats(trs)
        if not s["n"]:
            print(f"{r.code + ' ' + r.name:<26}{0:>5}")
            continue
        a = stats([t for t in trs if t["entry_t"] < mid])
        b = stats([t for t in trs if t["entry_t"] >= mid])
        fa = f"{a['avgR']:+.2f}({a['n']})" if a["n"] else "-"
        fb = f"{b['avgR']:+.2f}({b['n']})" if b["n"] else "-"
        print(f"{r.code + ' ' + r.name:<26}{s['n']:>5}{s['win'] * 100:>6.0f}%{s['avgR']:>+8.2f}{s['avg_net'] * 100:>+7.2f}%"
              f"{s['pf']:>7.2f}{s['final1']:>10.0f}{s['final2']:>10.0f}{s['mdd'] * 100:>7.0f}%{s['liq']:>5} | {fa:>12}{fb:>12}")


if __name__ == "__main__":
    sys.exit(main())
