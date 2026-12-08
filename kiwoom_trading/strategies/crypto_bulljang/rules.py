"""🔥 불장단타왕 기법별 규칙 — 문서 docs/lectures/bulljang_trading_strategy.md 3절을 코드로 옮김.

표시: (문서) = 문서에 있는 숫자·규칙 그대로, (정의) = 문서에 숫자가 없어 2026-11-29 정한 값.
모든 신호는 '1분봉 k 가 끝난 시점'까지의 정보만 씀. 큰 시간봉 기법은 그 시간봉이 끝나는 1분봉에서만 판정.
signal(ctx, k) → dict | None
  side +1/−1 · stop · targets [(종류 'px'|'R', 값, 비율, 이름)] · rr_target(손익비 거르기용, 없으면 None)
  · level(같은 자리 판정용 가격대) · max_hold_min · note
manage(ctx, k, pos) → 종가 기준 청산 이유 | ''  (다음 1분봉 시가에 청산)
"""
from __future__ import annotations

from kiwoom_trading.strategies.crypto_bulljang.core import Context, Position

LADDER = [("R", 1, 0.25, "1R"), ("R", 2, 0.25, "2R"), ("R", 3, 0.25, "3R"), ("R", 4, 0.25, "4R")]   # 익절 4번 25% (정의: 1~4R)


def _ok(*xs) -> bool:
    return all(x is not None for x in xs)


def _bars_since(ctx: Context, k: int, t0: int, m: int) -> list[int]:
    """m분봉 중 t0 이후 시작해 1분봉 k 시점까지 끝난 봉 번호들."""
    T = ctx.tf[m]
    j = ctx.at(m, k)
    out = []
    while j >= 0 and T.t[j] >= t0:
        out.append(j)
        j -= 1
    return out[::-1]


class Rule:
    code = ""
    name = ""
    side_txt = "롱"
    ma_based = False
    paused = False         # True = 새 진입 안 함 (들고 있던 포지션은 규칙대로 청산)
    summary = ""

    @property
    def label(self) -> str:
        return f"🔥 {self.code} {self.name}"

    def signal(self, ctx: Context, k: int):
        return None

    def manage(self, ctx: Context, k: int, p: Position) -> str:
        return ""


# ── B1 분봉 VWMA100 밟기 (L) ─────────────────────────────────────
class B1(Rule):
    code, name, ma_based = "B1", "분봉 VWMA100 밟기", True
    summary = ("1시간봉 SMA50>SMA200(상승 흐름, 정의)이면 5분봉, 아니면 1분봉 VWMA100 기준. 직전 3봉 종가가 선 위(정의) → "
               "이 봉 저가가 선 +0.05% 안에 닿고 종가가 선 위, 종가가 선에서 0.3% 안(추격 금지, 정의), 선이 5봉 전보다 높음(정의) → 매수. "
               "손절 선 −0.1%(1분)·−0.2%(5분)(정의 '바로 아래'), 캔들 2개 뒤 다음 봉 시가 청산(문서 1~2개)")

    def signal(self, ctx, k):
        H = ctx.tf[60]
        j1 = ctx.at(60, k)
        up = j1 >= 0 and _ok(H.sma50[j1], H.sma200[j1]) and H.sma50[j1] > H.sma200[j1]
        m = 5 if up else 1
        if not ctx.closes(m, k):
            return None
        T = ctx.tf[m]
        j = ctx.at(m, k)
        if j < 6:
            return None
        line = T.vwma100
        if not _ok(*(line[j - i] for i in range(6))):
            return None
        L = line[j]
        if not all(T.c[j - i] > line[j - i] for i in (1, 2, 3)):
            return None
        if not (T.l[j] <= L * 1.0005 and T.c[j] > L and T.c[j] <= L * 1.003 and L > line[j - 5]):
            return None
        stop = L * (1 - (0.002 if m == 5 else 0.001))
        return {"side": 1, "stop": stop, "targets": [], "rr_target": None, "level": L,
                "max_hold_min": 2 * m, "note": f"{m}분봉 VWMA100 {L:,.3f} 밟음"}


# ── B3 급락 반등 (L) ──────────────────────────────────────────────
class B3(Rule):
    code, name = "B3", "급락 반등"
    summary = ("1분봉 30봉 안 고점→저점 −4%↓(정의, 국장 🪃 값) & 저점이 VWMA100 아래 → 저점 15봉 안(정의 '빠르게')에 "
               "종가가 VWMA100 위로 되찾고 그 봉 거래량 ≥ 20봉 평균×2(정의 '거래량 수평선') → 매수. 손절 급락 저점 −0.5%(🪃 값). "
               "익절 50% 되돌림에 절반(문서)·급락 고점에 나머지(정의). 진입 뒤 2봉 안 종가가 진입가 +0.2% 못 넘으면 청산(문서 '1~2분 비비면'). 최대 30분(정의)")

    def signal(self, ctx, k):
        T = ctx.m1
        j = k
        if j < 130:
            return None
        vw = T.vwma100
        if not _ok(vw[j], vw[j - 1], T.vavg20[j - 1]):
            return None
        if not (T.c[j] > vw[j] and T.c[j - 1] <= vw[j - 1]):
            return None
        if T.v[j] < 2 * T.vavg20[j - 1]:
            return None
        lo_i = min(range(j - 15, j + 1), key=lambda i: T.l[i])
        lo = T.l[lo_i]
        if not _ok(vw[lo_i]) or lo >= vw[lo_i]:
            return None
        hi_i = max(range(max(0, lo_i - 30), lo_i + 1), key=lambda i: T.h[i])
        hi = T.h[hi_i]
        if lo / hi - 1 > -0.04:
            return None
        stop = lo * 0.995
        t1 = lo + 0.5 * (hi - lo)
        tg = [("px", t1, 0.5, "50% 되돌림"), ("px", hi, 0.5, "급락 고점")] if t1 > T.c[j] * 1.001 else [("px", hi, 1.0, "급락 고점")]
        return {"side": 1, "stop": stop, "targets": tg, "rr_target": hi, "level": lo,
                "max_hold_min": 30, "note": f"급락 {lo / hi * 100 - 100:.1f}% 뒤 VWMA100 되찾음"}

    def manage(self, ctx, k, p):
        js = _bars_since(ctx, k, p.entry_t, 1)
        if len(js) == 2 and max(ctx.m1.c[i] for i in js) <= p.entry * 1.002:
            return "못 뚫고 비빔"
        return ""


# ── B4 ㄴ자 (L) ──────────────────────────────────────────────────
class B4(Rule):
    code, name, ma_based = "B4", "ㄴ자", True
    summary = ("5분봉(3분봉은 단순화로 뺌). 직전 6시간 고점→저점 −5%↓(초안 D2 값, 시가 대신 6시간 고점) 를 2시간 안에(정의 '질질 흘러내림 제외') & "
               "그 사이 거래량 ≥ 20봉 평균×3 봉(D2) → 30분(6봉) 폭 ≤ 3%(D2 ±1.5%) 횡보 & SMA200 이 SMA50 보다 2%↑ 위(D2) → "
               "SMA25 가 SMA50 골든크로스 & 종가 > SMA50 → 매수. 손절 횡보 저점 −0.1%·5분봉 종가 SMA50 이탈(문서). "
               "익절 하락폭 50%에 절반, 나머지 SMA200(신호 때 값)(문서). 최대 24시간(정의)")

    def signal(self, ctx, k):
        if not ctx.closes(5, k):
            return None
        T = ctx.tf[5]
        j = ctx.at(5, k)
        if j < 300:
            return None
        s25, s50, s200 = T.sma25, T.sma50, T.sma200
        if not _ok(s25[j], s50[j], s25[j - 1], s50[j - 1], s200[j]):
            return None
        if not (s25[j] > s50[j] and s25[j - 1] <= s50[j - 1] and T.c[j] > s50[j]):
            return None
        if s200[j] / s50[j] - 1 < 0.02:
            return None
        side_lo = min(T.l[j - 6:j])
        side_hi = max(T.h[j - 6:j])
        if side_hi / side_lo - 1 > 0.03:
            return None
        hi_i = max(range(j - 78, j - 6), key=lambda i: T.h[i])
        hi = T.h[hi_i]
        lo_i = min(range(hi_i, j), key=lambda i: T.l[i])
        lo = T.l[lo_i]
        if lo / hi - 1 > -0.05 or lo_i - hi_i > 24:
            return None
        if not any(_ok(T.vavg20[i - 1]) and T.v[i] >= 3 * T.vavg20[i - 1] for i in range(hi_i, lo_i + 1)):
            return None
        stop = side_lo * 0.999
        t1, t2 = lo + 0.5 * (hi - lo), s200[j]
        c = T.c[j]
        if t2 <= c:
            return None
        tg = [("px", t1, 0.5, "하락폭 50%"), ("px", t2, 0.5, "SMA200")] if c * 1.001 < t1 < t2 else [("px", t2, 1.0, "SMA200")]
        return {"side": 1, "stop": stop, "targets": tg, "rr_target": t2, "level": side_lo,
                "max_hold_min": 24 * 60, "note": f"하락 {lo / hi * 100 - 100:.1f}% 뒤 5분봉 25·50 골든크로스"}

    def manage(self, ctx, k, p):
        if ctx.closes(5, k):
            T = ctx.tf[5]
            j = ctx.at(5, k)
            if T.t[j] >= p.entry_t - 4 * 60_000 and _ok(T.sma50[j]) and T.c[j] < T.sma50[j]:
                return "5분봉 SMA50 이탈"
        return ""


# ── B5 권총 눌림 (L) ─────────────────────────────────────────────
class B5(Rule):
    code, name, ma_based = "B5", "권총 눌림", True
    summary = ("1시간·4시간봉 SMA50 > SMA200 (문서 정배열) & 15분봉 또는 5분봉 SMA50 > SMA200 → 직전 6봉 종가가 SMA50 위(정의 '눌림'), "
               "이 봉 저가가 SMA50 +0.1% 안에 닿고 종가가 그 위 → 매수. 손절 = 그 시간봉 SMA200 과 최근 12봉 저점 중 진입가에 가까운 쪽 −0.1%(문서 'SMA200·단기 저점'). "
               "익절 1·2·3·4R 25%씩(정의). 최대 12시간(정의)")

    def signal(self, ctx, k):
        for name, m in (("H1", 60), ("H4", 240)):
            T = ctx.tf[m]
            j = ctx.at(m, k)
            if j < 0 or not _ok(T.sma50[j], T.sma200[j]) or T.sma50[j] <= T.sma200[j]:
                return None
        for m in (15, 5):
            if not ctx.closes(m, k):
                continue
            T = ctx.tf[m]
            j = ctx.at(m, k)
            if j < 12:
                continue
            s50, s200 = T.sma50, T.sma200
            if not _ok(*(s50[j - i] for i in range(7)), s200[j]) or s50[j] <= s200[j]:
                continue
            if not all(T.c[j - i] > s50[j - i] for i in range(1, 7)):
                continue
            if not (T.l[j] <= s50[j] * 1.001 and T.c[j] > s50[j]):
                continue
            c = T.c[j]
            swing = min(T.l[j - 11:j + 1])
            cands = [x for x in (s200[j], swing) if x < c * 0.999]
            if not cands:
                continue
            stop = max(cands) * 0.999
            return {"side": 1, "stop": stop, "targets": LADDER, "rr_target": None, "level": s50[j],
                    "max_hold_min": 12 * 60, "note": f"{m}분봉 SMA50 {s50[j]:,.3f} 눌림"}
        return None


# ── B6 1시간 RSI 바닥 + 5분봉 50선 (L) ───────────────────────────
class B6(Rule):
    code, name, ma_based = "B6", "1시간 RSI 바닥+5분봉 50선", True
    summary = ("불단왕 RSI 비공개 → 표준 RSI(14) 1시간봉 최근 3봉 중 ≤ 30 을 바닥으로 정의. 5분봉 SMA50 이 3봉 전보다 높고(위로 향함, 문서) "
               "저가가 SMA50 +0.1% 안에 닿고 양봉 종가가 SMA50 위 → 매수. 손절 최근 12봉 저점 −0.1%(문서 '직전 저점'). "
               "익절 1차 VWMA100 절반·2차 SMA200(문서, 신호 때 값). 최대 24시간(정의)")

    def signal(self, ctx, k):
        if not ctx.closes(5, k):
            return None
        H = ctx.tf[60]
        j1 = ctx.at(60, k)
        if j1 < 3 or H.rsi14 is None:
            return None
        rs = [H.rsi14[j1 - i] for i in range(3)]
        if not _ok(*rs) or min(rs) > 30:
            return None
        T = ctx.tf[5]
        j = ctx.at(5, k)
        if j < 12:
            return None
        s50 = T.sma50
        if not _ok(s50[j], s50[j - 3], T.vwma100[j], T.sma200[j]):
            return None
        c = T.c[j]
        if not (s50[j] > s50[j - 3] and T.l[j] <= s50[j] * 1.001 and c > s50[j] and c > T.o[j]):
            return None
        stop = min(T.l[j - 11:j + 1]) * 0.999
        ups = sorted([(T.vwma100[j], "VWMA100"), (T.sma200[j], "SMA200")])
        ups = [(px, n) for px, n in ups if px > c * 1.001]
        if not ups:
            return None
        tg = [("px", ups[0][0], 0.5, ups[0][1]), ("px", ups[1][0], 0.5, ups[1][1])] if len(ups) == 2 else [("px", ups[0][0], 1.0, ups[0][1])]
        return {"side": 1, "stop": stop, "targets": tg, "rr_target": ups[-1][0], "level": s50[j],
                "max_hold_min": 24 * 60, "note": f"1시간 RSI {min(rs):.0f}, 5분봉 SMA50 밟음"}


# ── B10 거래량 터질 때 떨어지는 쪽 매수 (L) ─────────────────────
class B10(Rule):
    code, name = "B10", "거래량 터질 때"
    summary = ("5분봉 종가 < SMA25 이고 SMA25 가 3봉 전보다 낮음(떨어지는 쪽, 정의) & 음봉 거래량 ≥ 20봉 평균×3(정의 '터짐') & "
               "아래꼬리로 버팀: 종가가 봉 폭 아래에서 30%↑(정의) → 매수. 손절 그 봉 저가 −0.1%(정의), "
               "반대(파는 쪽) 거래량 터진 5분봉이 진입가 아래 마감하면 청산(문서). 익절 15분봉 SMA25(문서, 신호 때 값). 최대 12시간(정의)")

    @staticmethod
    def _spike(T, j) -> bool:
        return _ok(T.vavg20[j - 1]) and T.c[j] < T.o[j] and T.v[j] >= 3 * T.vavg20[j - 1]

    def signal(self, ctx, k):
        if not ctx.closes(5, k):
            return None
        T = ctx.tf[5]
        j = ctx.at(5, k)
        if j < 30 or not _ok(T.sma25[j], T.sma25[j - 3]):
            return None
        if not (T.c[j] < T.sma25[j] and T.sma25[j] < T.sma25[j - 3] and self._spike(T, j)):
            return None
        rng = T.h[j] - T.l[j]
        if rng <= 0 or (T.c[j] - T.l[j]) < 0.3 * rng:
            return None
        Q = ctx.tf[15]
        jq = ctx.at(15, k)
        if jq < 0 or not _ok(Q.sma25[jq]) or Q.sma25[jq] <= T.c[j]:
            return None
        return {"side": 1, "stop": T.l[j] * 0.999, "targets": [("px", Q.sma25[jq], 1.0, "15분봉 SMA25")],
                "rr_target": Q.sma25[jq], "level": T.l[j], "max_hold_min": 12 * 60,
                "note": f"5분봉 거래량 {T.v[j] / T.vavg20[j - 1]:.1f}배 터짐"}

    def manage(self, ctx, k, p):
        if ctx.closes(5, k):
            T = ctx.tf[5]
            j = ctx.at(5, k)
            if T.t[j] >= p.entry_t and j >= 1 and self._spike(T, j) and T.c[j] < p.entry:
                return "반대 거래량 터짐"
        return ""


# ── B11 투매 거래량 바닥 확인 (L) ────────────────────────────────
class B11(Rule):
    code, name = "B11", "투매 거래량 바닥"
    summary = ("5분봉(3·15분은 단순화로 뺌). 최근 2시간 안 음봉 거래량 ≥ 50봉 평균×4(정의 '평균을 크게 넘는 투매') → "
               "그 뒤 3봉 고점 = 저항(정의), 종가로 저항 돌파 → 돌파 뒤 12봉 안 첫 되돌림이 저항 +0.2% 안에 닿고 종가가 저항 위 → 매수(문서). "
               "1분봉 추격 안 함. 손절 되돌림 저가 −0.3%(정의). 익절 1·2·3·4R 25%씩(정의). 최대 12시간(정의)")

    def signal(self, ctx, k):
        if not ctx.closes(5, k):
            return None
        T = ctx.tf[5]
        j = ctx.at(5, k)
        if j < 80:
            return None
        cap = None
        for i in range(j - 5, j - 25, -1):
            if _ok(T.vavg50[i - 1]) and T.c[i] < T.o[i] and T.v[i] >= 4 * T.vavg50[i - 1]:
                cap = i
                break
        if cap is None:
            return None
        R = max(T.h[cap + 1:cap + 4])
        ib = next((i for i in range(cap + 4, j) if T.c[i] > R), None)
        if ib is None or j - ib > 12:
            return None
        for i in range(ib + 1, j):
            if T.l[i] <= R * 1.002 or T.c[i] <= R:
                return None          # 첫 되돌림이 아니거나 돌파 실패
        if not (T.l[j] <= R * 1.002 and T.c[j] > R):
            return None
        return {"side": 1, "stop": T.l[j] * 0.997, "targets": LADDER, "rr_target": None, "level": R,
                "max_hold_min": 12 * 60, "note": f"투매 뒤 저항 {R:,.3f} 돌파·되돌림"}


# ── B12 박스·채널 끝단 (L/S) ─────────────────────────────────────
class B12(Rule):
    code, name, side_txt = "B12", "박스 끝단", "롱·숏"
    summary = ("1시간봉 최근 24봉 몸통(꼬리 뺌) 최저·최고 = 박스 바닥·천장(문서), 높이 3~15%(정의). 끝단 = 높이의 20%(정의). "
               "5분봉: 최근 12봉 안 끝단에서 거래량 ≥ 20봉 평균×2(정의) 봉 → 그 봉 고가 위 종가로 반등(롱) → 지금 봉이 다시 끝단을 밟고 "
               "바닥 위 양봉 마감, 종가도 끝단 안(가운데 진입 금지, 문서) → 롱. 천장은 반대로 숏. 손절 그 사이 최저가 −0.2%(정의). "
               "익절 가운데에서 절반(문서)·나머지 반대쪽 끝(정의). 최대 24시간(정의)")

    def signal(self, ctx, k):
        if not ctx.closes(5, k):
            return None
        H = ctx.tf[60]
        j1 = ctx.at(60, k)
        if j1 < 24:
            return None
        bot = min(min(H.o[i], H.c[i]) for i in range(j1 - 23, j1 + 1))
        top = max(max(H.o[i], H.c[i]) for i in range(j1 - 23, j1 + 1))
        hgt = top - bot
        if not (0.03 <= hgt / bot <= 0.15):
            return None
        zone = 0.2 * hgt
        mid = (top + bot) / 2
        T = ctx.tf[5]
        j = ctx.at(5, k)
        if j < 30:
            return None
        c = T.c[j]
        vol = lambda i: _ok(T.vavg20[i - 1]) and T.v[i] >= 2 * T.vavg20[i - 1]
        # 롱: 바닥 끝단
        if T.l[j] <= bot + zone and bot < c <= bot + zone and c > T.o[j]:
            for s in range(j - 2, j - 13, -1):
                if T.l[s] <= bot + zone and vol(s) and any(T.c[r] > T.h[s] for r in range(s + 1, j)):
                    stop = min(T.l[s:j + 1]) * 0.998
                    return {"side": 1, "stop": stop, "targets": [("px", mid, 0.5, "박스 가운데"), ("px", top, 0.5, "박스 천장")],
                            "rr_target": top, "level": bot, "max_hold_min": 24 * 60,
                            "note": f"박스 {bot:,.3f}~{top:,.3f} 바닥 다시 밟음"}
        # 숏: 천장 끝단
        if T.h[j] >= top - zone and top - zone <= c < top and c < T.o[j]:
            for s in range(j - 2, j - 13, -1):
                if T.h[s] >= top - zone and vol(s) and any(T.c[r] < T.l[s] for r in range(s + 1, j)):
                    stop = max(T.h[s:j + 1]) * 1.002
                    return {"side": -1, "stop": stop, "targets": [("px", mid, 0.5, "박스 가운데"), ("px", bot, 0.5, "박스 바닥")],
                            "rr_target": bot, "level": top, "max_hold_min": 24 * 60,
                            "note": f"박스 {bot:,.3f}~{top:,.3f} 천장 다시 닿음"}
        return None


# ── S1 1시간봉 VWMA100 저항 숏 (S) ───────────────────────────────
class S1(Rule):
    code, name, side_txt = "S1", "1시간 VWMA100 저항 숏", "숏"
    summary = ("1시간봉 종가가 최근 3봉 모두 VWMA100 아래 & VWMA100 이 3봉 전보다 낮음(정의 '저항') → 5분봉 고가가 1시간 VWMA100 −0.1% 안까지 "
               "닿고 음봉 종가가 선 아래 → 숏. 손절 max(그 봉 고가, 선) +0.2%(정의). 익절 1·2·3·4R 25%씩(정의). 최대 12시간(정의). "
               "문서 숏 기법 중 다이버전스·매물대·청산맵·주말 갭은 차트 숫자로 못 옮겨 뺌")

    def signal(self, ctx, k):
        if not ctx.closes(5, k):
            return None
        H = ctx.tf[60]
        j1 = ctx.at(60, k)
        if j1 < 4:
            return None
        vw = H.vwma100
        if not _ok(*(vw[j1 - i] for i in range(4))):
            return None
        if not (all(H.c[j1 - i] < vw[j1 - i] for i in range(3)) and vw[j1] < vw[j1 - 3]):
            return None
        line = vw[j1]
        T = ctx.tf[5]
        j = ctx.at(5, k)
        if j < 1:
            return None
        if not (T.h[j] >= line * 0.999 and T.c[j] < line and T.c[j] < T.o[j]):
            return None
        stop = max(T.h[j], line) * 1.002
        return {"side": -1, "stop": stop, "targets": LADDER, "rr_target": None, "level": line,
                "max_hold_min": 12 * 60, "note": f"1시간 VWMA100 {line:,.3f} 저항"}


# ── X1 5분봉 SMA50·VWMA100 동시 돌파 (L) — 문서 보조 규칙 ────────
class X1(Rule):
    code, name, ma_based = "X1", "5분봉 50선·VWMA100 돌파", True
    summary = ("문서 보조 규칙 '5분봉 50선과 VWMA100 모두 뚫으면 롱, 손익비 3 넘으면 절반 익절'. 5분봉 종가가 두 선 중 높은 쪽을 위로 넘고 "
               "(직전 종가는 그 아래) 최근 6봉 저가가 낮은 쪽 선 아래였음(정의 '아래에서 뚫음') → 매수. 손절 최근 6봉 저점 −0.1%(정의). "
               "3R 에 절반(문서), 나머지는 5분봉 종가 SMA50 이탈(정의). 최대 12시간(정의)")

    def signal(self, ctx, k):
        if not ctx.closes(5, k):
            return None
        T = ctx.tf[5]
        j = ctx.at(5, k)
        if j < 10:
            return None
        s50, vw = T.sma50, T.vwma100
        if not _ok(s50[j], vw[j], s50[j - 1], vw[j - 1]):
            return None
        hi, lo = max(s50[j], vw[j]), min(s50[j], vw[j])
        if not (T.c[j] > hi and T.c[j - 1] <= max(s50[j - 1], vw[j - 1]) and min(T.l[j - 5:j + 1]) < lo):
            return None
        stop = min(T.l[j - 5:j + 1]) * 0.999
        return {"side": 1, "stop": stop, "targets": [("R", 3, 0.5, "3R")], "rr_target": None, "level": hi,
                "max_hold_min": 12 * 60, "note": "5분봉 SMA50·VWMA100 모두 뚫음"}

    def manage(self, ctx, k, p):
        if ctx.closes(5, k):
            T = ctx.tf[5]
            j = ctx.at(5, k)
            if T.t[j] >= p.entry_t - 4 * 60_000 and _ok(T.sma50[j]) and T.c[j] < T.sma50[j]:
                return "5분봉 SMA50 이탈"
        return ""


# ── M3 15분봉 25·50 골든크로스 (L) — 과거 차트에서 찾은 기법 ─────────
class M3(Rule):
    code, name = "M3", "15분 골든크로스"
    summary = ("2026-11-30 SOXL 과거 차트(05-15~11-30)에서 VWMA·이평선 롱 840조합 중 고름 (research/edge_search/ma_long_1m.py, 문서 기법 아님). "
               "15분봉 마감에 SMA25 가 SMA50 위로 넘고(직전 봉은 아래) 종가 > SMA200 & SMA200 이 20봉 전보다 높음 → 매수. "
               "손절 최근 15분봉 10개 저점 −0.1%, 15분봉 종가 SMA50 아래면 다음 1분봉 시가 청산. 최대 14일")

    def signal(self, ctx, k):
        if not ctx.closes(15, k):
            return None
        T = ctx.tf[15]
        j = ctx.at(15, k)
        if j < 230:
            return None
        if not _ok(T.sma25[j], T.sma50[j], T.sma25[j - 1], T.sma50[j - 1], T.sma200[j], T.sma200[j - 20]):
            return None
        if not (T.sma25[j] > T.sma50[j] and T.sma25[j - 1] <= T.sma50[j - 1]
                and T.c[j] > T.sma200[j] and T.sma200[j] > T.sma200[j - 20]):
            return None
        stop = min(T.l[j - 9:j + 1]) * 0.999
        return {"side": 1, "stop": stop, "targets": [], "rr_target": None, "level": T.c[j],
                "max_hold_min": 14 * 24 * 60, "note": "15분봉 SMA25·50 골든크로스 (200선 위·상승)"}

    def manage(self, ctx, k, p):
        if ctx.closes(15, k):
            T = ctx.tf[15]
            j = ctx.at(15, k)
            if T.t[j] >= p.entry_t - 14 * 60_000 and _ok(T.sma50[j]) and T.c[j] < T.sma50[j]:
                return "15분봉 SMA50 이탈"
        return ""


# ── V1·V2 15분봉 VWMA100 돌파 (롱·숏 따로 장부) — 2026-12-05 사용자 '15분봉 VWMA100 돌파 가상 매매 붙여줘' ──
V_STOP = 0.02    # 안전 손절 (정의): 신호 종가에서 2% — 1배 장부는 잔고 전부(위험 2%÷손절 2%), 2배 장부도 1배만큼 들어감


class V1(Rule):
    code, name = "V1", "15분 VWMA100 돌파 롱"
    side = 1
    summary = ("불장단타왕 '가장 많이 쓰는 지표' VWMA100 을 15분봉에 씀 (research/vwma100_soxl). 15분봉 마감 종가가 VWMA100 위로 넘으면"
               "(직전 봉 종가는 선 아래·같음) 다음 1분봉 시가 매수. 15분봉 종가가 VWMA100 아래로 내려가면 다음 1분봉 시가 청산. "
               "안전 손절 신호 종가 −2%(정의), 최대 14일")

    def _cross(self, ctx, k):
        if not ctx.closes(15, k):
            return 0
        T = ctx.tf[15]
        j = ctx.at(15, k)
        if j < 101 or not _ok(T.vwma100[j], T.vwma100[j - 1]):
            return 0
        if T.c[j - 1] <= T.vwma100[j - 1] and T.c[j] > T.vwma100[j]:
            return 1
        if T.c[j - 1] >= T.vwma100[j - 1] and T.c[j] < T.vwma100[j]:
            return -1
        return 0

    def signal(self, ctx, k):
        if self._cross(ctx, k) != self.side:
            return None
        T = ctx.tf[15]
        j = ctx.at(15, k)
        c = T.c[j]
        return {"side": self.side, "stop": c * (1 - self.side * V_STOP), "targets": [], "rr_target": None,
                "level": T.vwma100[j], "max_hold_min": 14 * 24 * 60,
                "note": f"15분봉 VWMA100 {T.vwma100[j]:,.3f} {'위로' if self.side > 0 else '아래로'} 돌파"}

    def manage(self, ctx, k, p):
        if self._cross(ctx, k) == -self.side:
            return f"15분봉 VWMA100 {'아래로' if self.side > 0 else '위로'} 되돌아옴"
        return ""


class V2(V1):
    code, name, side_txt = "V2", "15분 VWMA100 돌파 숏", "숏"
    side = -1
    summary = ("V1 의 거꾸로: 15분봉 마감 종가가 VWMA100 아래로 내려가면 다음 1분봉 시가 숏, 위로 되돌아오면 청산. "
               "안전 손절 신호 종가 +2%(정의), 최대 14일")


# ── PR #265 규칙 후보 3개 — 2026-12-06 오너 '규칙 후보 3개 붙여줘' (기존 M3·V1·V2·B12 장부는 그대로, 새 장부) ──
B16_BREAK_WIN = 16     # 이탈 뒤 되돌림을 기다리는 15분봉 수 (정의 4시간)
B16_RIDE = 8           # 이탈 전 종가가 선 위였던 15분봉 수 (정의 '타고 오르다' 2시간)
B16_TOUCH = 0.001      # 되돌림 고가가 선 −0.1% 안이면 닿음 (정의)
B16_STOP = 0.003       # 손절 = max(되돌림 봉 고가, 선) +0.3% (정의 '꼬리를 생각해 위에')


class B16(Rule):
    code, name, side_txt = "B16", "15분 VWMA100 되돌림 저항 숏", "숏"
    summary = ("문서 B16 (12-02 라이브). 15분봉 종가가 VWMA100 위로 8봉(정의 '타고 오르다') 이어지다 VWMA100 아래로 마감(이탈) → "
               "이탈 뒤 16봉(정의 4시간) 안 첫 되돌림 봉 고가가 선 −0.1% 안(정의)까지 닿고 종가는 다시 선 아래 마감 → 다음 1분봉 시가 숏(문서 '아래에서 머리를 받을 때'). "
               "NVDA·AMD(바이낸스 NVDAUSDT·AMDUSDT 15분봉) 둘 다 종가 < 각자 VWMA100 일 때만(문서 '함께 오르내리는 종목 확인', 기준은 정의). "
               "손절 max(되돌림 봉 고가, 선) +0.3%(정의, 문서에 손절 숫자 없음). 2R 에 절반(정의 '먼저 밀릴 때 절반'), 나머지는 15분봉 종가 VWMA100 위 마감 또는 "
               "NVDA·AMD 둘 다 VWMA100 위 마감이면 다음 1분봉 시가 청산(정의 '숏을 오래 안 봄'). 최대 24시간(정의 '길게 안 끎'). 각도 가팔라짐·분할 숏은 단순화로 뺌")

    @staticmethod
    def _peers_weak(ctx, k) -> bool | None:
        """NVDA·AMD 15분봉 종가 vs 각자 VWMA100. 둘 다 아래 True, 둘 다 위 False, 그 밖 None. 함께 보는 종목 안 씀(peers=None)이면 True."""
        if ctx.peers is None:
            return True
        below = []
        for sym in ("NVDAUSDT", "AMDUSDT"):
            got = ctx.peer(sym, k)
            if got is None:
                return None
            P, jp = got
            if not _ok(P.vwma100[jp]):
                return None
            below.append(P.c[jp] < P.vwma100[jp])
        return True if all(below) else (False if not any(below) else None)

    def signal(self, ctx, k):
        if not ctx.closes(15, k):
            return None
        T = ctx.tf[15]
        j = ctx.at(15, k)
        if j < 100 + B16_BREAK_WIN + B16_RIDE + 1:
            return None
        vw, c = T.vwma100, T.c
        if not _ok(*(vw[x] for x in range(j - B16_BREAK_WIN - B16_RIDE - 1, j + 1))):
            return None
        if not (T.h[j] >= vw[j] * (1 - B16_TOUCH) and c[j] < vw[j]):
            return None
        brk = next((i for i in range(j - 1, j - 1 - B16_BREAK_WIN, -1) if c[i - 1] >= vw[i - 1] and c[i] < vw[i]), None)
        if brk is None or not all(c[x] > vw[x] for x in range(brk - B16_RIDE, brk)):
            return None
        if any(c[x] >= vw[x] or T.h[x] >= vw[x] * (1 - B16_TOUCH) for x in range(brk + 1, j)):
            return None              # 이탈 뒤 첫 되돌림만
        if self._peers_weak(ctx, k) is not True:
            return None
        stop = max(T.h[j], vw[j]) * (1 + B16_STOP)
        return {"side": -1, "stop": stop, "targets": [("R", 2, 0.5, "2R")], "rr_target": None, "level": vw[j],
                "max_hold_min": 24 * 60, "note": f"15분봉 VWMA100 {vw[j]:,.3f} 이탈 뒤 되돌림 저항"
                + ("" if ctx.peers is None else " · NVDA·AMD 약함")}

    def manage(self, ctx, k, p):
        if ctx.closes(15, k):
            T = ctx.tf[15]
            j = ctx.at(15, k)
            if _ok(T.vwma100[j]) and T.c[j] > T.vwma100[j]:
                return "15분봉 VWMA100 위로 마감"
            if ctx.peers is not None and self._peers_weak(ctx, k) is False:
                return "NVDA·AMD 둘 다 VWMA100 위로"
        return ""


def _h4_sma50_break(ctx, k) -> str:
    """4시간봉 마감 종가 < SMA50 & SMA50 이 직전 4시간봉보다 낮음(기울기 하락, 정의) → 청산 이유."""
    if not ctx.closes(240, k):
        return ""
    T = ctx.tf[240]
    j = ctx.at(240, k)
    if j < 1 or not _ok(T.sma50[j], T.sma50[j - 1]):
        return ""
    if T.c[j] < T.sma50[j] and T.sma50[j] < T.sma50[j - 1]:
        return "4시간봉 SMA50 이탈·꺾임"
    return ""


H4_TXT = ("보유 중 4시간봉 마감 종가가 SMA50 아래이고 SMA50 이 직전 4시간봉보다 낮으면(기울기 하락, 정의) 다음 1분봉 시가 청산 "
          "(문서 B4 보유 중단 '4시간봉이 50선을 이탈하려 하고 50선이 꺾이면 롱을 던짐', '이탈하려 함'은 마감 이탈로 정의). 다시 사는 규칙은 원래 진입 그대로")


class M3H(M3):
    code, name = "M3H", "15분 골든크로스·4시간 50선 보유 중단"
    summary = "🔥 M3 15분 골든크로스와 진입·손절·청산 그대로 + " + H4_TXT

    def manage(self, ctx, k, p):
        return super().manage(ctx, k, p) or _h4_sma50_break(ctx, k)


class V1H(V1):
    code, name = "V1H", "15분 VWMA100 돌파 롱·4시간 50선 보유 중단"
    summary = "🔥 V1 15분 VWMA100 돌파 롱과 진입·손절·청산 그대로 + " + H4_TXT

    def manage(self, ctx, k, p):
        return super().manage(ctx, k, p) or _h4_sma50_break(ctx, k)


B12S_TOUCH_WIN = 8     # 상단 끝단 터치를 찾는 15분봉 수 (정의 2시간)
B12S_SWING = 4         # 구조 = 직전 15분봉 4개 저점 (정의 1시간)


class B12S(Rule):
    code, name, side_txt = "B12S", "박스 상단 15분 이탈 확인 숏", "숏"
    summary = ("문서 B12 숏 쪽(11-30 라이브 '상단 터치만으로 숏 안 함 — 15분봉 구조가 깨지고 내려가기 시작할 때만'). 박스 = 🔥 B12 와 같게 1시간봉 24봉 몸통 "
               "최저·최고(문서), 높이 3~15%(정의), 상단 끝단 = 높이 20%(정의). 최근 15분봉 8개(정의) 안 고가가 상단 끝단에 닿음 → 이 15분봉 종가가 직전 15분봉 4개 "
               "저점 아래로 마감(구조 깨짐, 정의)하고 직전 봉은 아직 안 깨짐(첫 이탈) & 종가가 천장 아래·박스 가운데 위(가운데 숏 금지, 정의) → 다음 1분봉 시가 숏. "
               "손절 터치 뒤 최고가 +0.2%(정의, B12 와 같게). 익절 가운데 절반(문서)·바닥 나머지(정의), 손익비 3 거르기. 최대 24시간(정의)")

    def signal(self, ctx, k):
        if not ctx.closes(15, k):
            return None
        H = ctx.tf[60]
        j1 = ctx.at(60, k)
        if j1 < 24:
            return None
        bot = min(min(H.o[i], H.c[i]) for i in range(j1 - 23, j1 + 1))
        top = max(max(H.o[i], H.c[i]) for i in range(j1 - 23, j1 + 1))
        hgt = top - bot
        if not (0.03 <= hgt / bot <= 0.15):
            return None
        zone, mid = 0.2 * hgt, (top + bot) / 2
        T = ctx.tf[15]
        j = ctx.at(15, k)
        if j < B12S_TOUCH_WIN + B12S_SWING + 2:
            return None
        c = T.c[j]
        if not (mid < c < top):
            return None
        if not (c < min(T.l[j - B12S_SWING:j]) and T.c[j - 1] >= min(T.l[j - 1 - B12S_SWING:j - 1])):
            return None
        touch = next((i for i in range(j, j - B12S_TOUCH_WIN, -1) if T.h[i] >= top - zone), None)
        if touch is None:
            return None
        stop = max(T.h[touch:j + 1]) * 1.002
        return {"side": -1, "stop": stop, "targets": [("px", mid, 0.5, "박스 가운데"), ("px", bot, 0.5, "박스 바닥")],
                "rr_target": bot, "level": top, "max_hold_min": 24 * 60,
                "note": f"박스 {bot:,.3f}~{top:,.3f} 상단 뒤 15분봉 구조 깨짐"}


# ── N1 📰 뉴스 급등 숏 — 2026-12-08 오너 '이 숏만 켬 (나머지 코인 기법은 멈춘 채)' ──
# 근거: 돈타쿠 영상 '뉴스 급등은 15분봉 3개(약 45분)는 오름 → 숏은 그 뒤' 를 바이낸스 15분봉 1년(2025-12~2026-12)으로 시험한
#      12-07 연구 (scratchpad dontaku_bt/ext.py v4, 결과 out_ext/v4_news_short.csv '진입=급등봉+3,보유=4봉,손절=없음').
#      6종목 89건 +0.50%/건(앞 반 +0.51%·뒤 반 +0.50%), SOXLUSDT 47건 +0.68%/건 (수수료 왕복 0.1% 뺌).
N_SPIKE_RET = 0.03     # 급등봉: 15분봉 종가가 직전 15분봉 종가보다 +3% 이상 (연구)
N_SPIKE_QV = 5.0       # 그리고 거래대금이 직전 15분봉 96개(24시간, 본인 제외) 평균의 5배 이상 (연구)
N_QV_WIN = 96
N_GAP = 4              # 직전 15분봉 4개 안에 급등봉이 또 있으면 이어진 급등 → 처음 것만 (연구)
N_WAIT = 2             # 급등봉 뒤 15분봉 2개가 끝나면(그 마감에 판정) 다음 1분봉 시가 숏 = 급등봉 +3번째 봉 시가 (연구 '진입=급등봉+3')
N_HOLD_MIN = 60        # 15분봉 4개(1시간) 들고 다음 1분봉 시가 청산 (연구 '보유=4봉')
N_SAFETY = 0.30        # 연구엔 손절 없음. 엔진 계산용 재난 손절만 신호 종가 +30% (정의) — 2배 장부 강제청산(+49.5%) 전에 끊음
N_SIZE = 1.0           # 손절이 없으니 2% 위험 계산 대신 잔고 1배 명목 (1배·2배 장부 모두, 🔥 V1·V2 와 같은 크기)


def _qv15(ctx: Context) -> list[float]:
    """15분봉 거래대금(USDT). 1분봉 거래량 × 대표가 (고가+저가+종가)/3 를 15분봉마다 더함 (바이낸스 거래대금 근사)."""
    qv = getattr(ctx, "_n1_qv", None)
    if qv is None or len(qv) != len(ctx.tf[15]):
        qv, last, ms = [], None, 15 * 60_000
        for b in ctx.bars:
            k = b.t // ms
            x = b.v * (b.h + b.l + b.c) / 3
            if k == last:
                qv[-1] += x
            else:
                qv.append(x)
                last = k
        ctx._n1_qv = qv
    return qv


def _spike_raw(ctx: Context, i: int) -> bool:
    """15분봉 i 가 급등 조건(+3% & 거래대금 5배)을 채우는가 (이어진 급등 거르기 전)."""
    T = ctx.tf[15]
    if i < N_QV_WIN or i >= len(T):
        return False
    qv = _qv15(ctx)
    avg = sum(qv[i - N_QV_WIN:i]) / N_QV_WIN
    return T.c[i] / T.c[i - 1] - 1 >= N_SPIKE_RET and avg > 0 and qv[i] >= N_SPIKE_QV * avg


def news_spike(ctx: Context, i: int) -> bool:
    """15분봉 i 가 새 급등봉인가 (직전 4봉 안에 급등 조건 봉이 없을 때만)."""
    return _spike_raw(ctx, i) and not any(_spike_raw(ctx, x) for x in range(i - N_GAP, i))


class N1(Rule):
    code, name, side_txt = "N1", "뉴스 급등 숏", "숏"
    no_stop = True
    summary = ("돈타쿠 '뉴스 급등은 15분봉 3개는 오름 → 그 뒤 숏'을 바이낸스 15분봉 1년으로 시험한 규칙 (12-07 연구, SOXL 47건 +0.68%/건). "
               "15분봉 종가가 직전 종가보다 +3% 이상 & 거래대금(1분봉 거래량×대표가 합)이 직전 15분봉 96개 평균의 5배 이상 = 급등봉 "
               "(직전 4봉 안에 또 있으면 처음 것만). 급등봉 뒤 15분봉 2개가 끝나면 다음 1분봉 시가 숏(급등봉 +3번째 봉 시가), "
               "1시간(15분봉 4개) 뒤 다음 1분봉 시가 청산. 손절 없음(연구) — 재난 손절 +30%만(정의), 잔고 1배 명목")

    @property
    def label(self) -> str:
        return f"📰 {self.code} {self.name}"

    def signal(self, ctx, k):
        if not ctx.closes(15, k):
            return None
        T = ctx.tf[15]
        j = ctx.at(15, k)
        i = j - N_WAIT
        if not news_spike(ctx, i):
            return None
        # 연구: 앞 급등 매매가 아직 안 끝났으면 건너뜀 — 급등봉 −5 의 매매는 이 판정 봉(급등봉+2)에 끝남(청산 = 급등봉+7) → 건너뜀
        if news_spike(ctx, i - 1 - N_HOLD_MIN // 15):
            return None
        c = T.c[j]
        return {"side": -1, "stop": c * (1 + N_SAFETY), "size": N_SIZE, "targets": [], "rr_target": None,
                "level": T.c[i], "max_hold_min": N_HOLD_MIN,
                "note": f"15분봉 급등 {T.c[i] / T.c[i - 1] - 1:+.1%} (거래대금 평균의 {_qv15(ctx)[i] / (sum(_qv15(ctx)[i - N_QV_WIN:i]) / N_QV_WIN):.1f}배) 뒤 2봉"}


RULES: list[Rule] = [B1(), B3(), B4(), B5(), B6(), B10(), B11(), B12(), S1(), X1(), M3(), V1(), V2(),
                     B16(), M3H(), V1H(), B12S(), N1()]
# 2026-11-30 사용자 '이제 부터는 M3 15분 골든크로스 으로만 해줘' → M3 만 새 진입. 나머지는 새 진입 멈춤, 들고 있던 포지션은 규칙대로 청산
# 2026-12-05 사용자 "15분봉 VWMA100 돌파 가상 매매 붙여줘" → V1·V2 추가
# 2026-12-06 오너 'PR #265 규칙 후보 3개 붙여줘' → B16·M3H·V1H·B12S 추가 (SOXL 가상 장부만)
# 2026-12-08 오너 '뉴스 급등 숏 가상 매매' → N1 추가 (SOXL 가상 장부만, OKX_ACTIVE 에 없으니 OKX 모의엔 안 붙음)
ACTIVE = {"M3", "V1", "V2", "B16", "M3H", "V1H", "B12S", "N1"}
# OKX 모의(okx_bulljang)는 그대로 3기법만 — 몫 합계가 모의 잔고 5,000 USDT 를 넘지 않게 (오너가 정하면 늘림)
OKX_ACTIVE = {"M3", "V1", "V2"}
for _r in RULES:
    _r.paused = _r.code not in ACTIVE
# SOXLUSDT 가상 장부(crypto_bulljang.live)에서 새 진입을 여는 기법 — 2026-12-08 오너 '이 숏만 켬 (나머지 코인 기법은 멈춘 채)'
#   → 📰 N1 뉴스 급등 숏만. M3·V1·V2·B16·M3H·V1H·B12S 는 SOXL 장부에서 새 진입 멈춤, 들고 있던 포지션은 각자 규칙대로 청산.
#   paused(위)는 OKX 모의(okx_bulljang)도 같이 보므로 건드리지 않음 → 같은 날 오너 'okx 가상 매매는 다시 다 살려줘', OKX 는 OKX_ACTIVE 그대로.
SOXL_ACTIVE = {"N1"}
BY_CODE = {r.code: r for r in RULES}
