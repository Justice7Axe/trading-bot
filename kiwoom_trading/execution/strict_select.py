"""당일 매매 엄격한 종목 선정 — 모의는 A안, 실전은 B안 (2026-10-30 사용자 '데이 트레이딩은 더 엄격하게 종목 선정을 해서 줄여줘' → '그대로 적용').

모두 매수 전에 아는 정보 (전날 외인·기관 순매수, 전날 대금 순위, 전날 시총, 신호 순간 대금 순위).
1년 백테스트 (research/strict_select, data/strict_select/choose.txt, 1건 100만):
| 매매 | 조건 | 기준 → 거른 뒤 |
|---|---|---|
| 1️⃣ 상승장 장 초 | 신호 순간 대금 20위 안 | 559건 +1.03% → 273건 +1.64% ★ (40→30→20→10위 단조) |
| 2️⃣ 저항 돌파 | 시총 3천억↑ & 전날 기관 순매수 | 73건 +1.77% → 31건 +2.17% (표본 적음) |
| ☕ 카페 대장 | 전날 대금 50위 안 | 601건 +0.24% → 300건 +0.47% ★ (빠지는 301건 +0.02%) |
| 🔁 시가 탈환 | 전날 기관 순매수 | 2,273건 +0.33% → 1,394건 +0.44% |
| 6️⃣ 주도주 신고가 (B만) | 전날 기관 순매수 | 367건 +2.33% → 255건 +2.73% (빠지는 112건도 +1.40%) |
| 📕 상한가 풀림 (B만) | 전날 외인 순매수 | 870건 +1.93% → 405건 +2.81% (빠지는 465건도 +1.17%) |
계좌 1년: 모의 1천만 A 1억 1,871만 → 1억 3,792만 (낙폭 15.1 → 17.8%) / 실전 10만 새 규칙 B 68.9만 → 91.5만 (낙폭 17.9 → 12.9%).
🌙 종가 재돌파 (B만, 2026-10-30 종가배팅 재점검): 전날 시총 20조↑ — 🌙 시총 20조↑ 515건 +0.82% (7월~ +0.78%) / 3조 미만 −0.43% (7월~ −1.68%),
  실전 10만 계좌가 살 수 있는 값싼 🌙 은 135건 −0.02%.
⚠️ 조건 약 150개 중 고른 값 — 우연 섞일 수 있음, 자료는 대부분 상승장 1년.
"""
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

import duckdb

from kiwoom_trading.common.daily_store import DEFAULT_DB_PATH
from kiwoom_trading.strategies.cafe_leader.live import KIND as CAFE_KIND
from kiwoom_trading.strategies.contra_close.live import KIND as CONTRA_KIND, NEAR_HIGH
from kiwoom_trading.strategies.danswer.rebreak import KIND as REBREAK_KIND
from kiwoom_trading.strategies.hong_limitup.live import HONG_KIND
from kiwoom_trading.strategies.inverse.live import KIND as INVERSE_GAP_KIND, WEAK_KIND
from kiwoom_trading.strategies.premarket_reclaim.live import KIND as RECLAIM_KIND
from kiwoom_trading.strategies.regime_plays.live import NEWHIGH_KIND, UP_KIND
from kiwoom_trading.strategies.resistance_retest.live import RETEST_KIND

TAG = "엄격 선정"          # 건너뜀 이유 앞머리 — paper.RULE_SKIPS 에 들어 있어 알림 없이 기록만
UP_RANK = 20
RETEST_MCAP = 3e11
CAFE_PREV_RANK = 50
REBREAK_MCAP = 2e13      # 🌙 실전은 시총 20조↑만 (2026-10-30 사용자 '제안대로', research/closing_bet_review)
PLAN_A = (UP_KIND, RETEST_KIND, CAFE_KIND, RECLAIM_KIND, CONTRA_KIND)
# 4️⃣ 고가 부근 마감(≥80%)은 모의(A)만 — 실전(B)은 조건 없이 (2026-10-31 사용자 '조건 없이 복귀', 10만 계좌 1년 161만 → 312만, 8월~ 11.3 → 11.5만)
PLAN_B = (UP_KIND, RETEST_KIND, CAFE_KIND, RECLAIM_KIND, NEWHIGH_KIND, HONG_KIND, REBREAK_KIND)
# 신규 상장 20거래일 안 종목은 모든 매매에서 뺌 (2026-11-04 사용자 '티앤이코리아·래블업 모두 상장된 지 얼마 안 된 종목 — 매매 대상에서 빼고,
# 상장 20거래일 이내 종목은 향후 신규 종목 매매 전략에서 따로 취급'). 상장일 = stocks.list_date(키움 ka10099), 상장일을 1거래일째로 셈.
# 2027-01-02 사용자 '이 경우와 같은 경우가 있을 수 있으므로 이제 조건만 맞으면 매매' (천이요 제논 12-24 상장날 대장 사례) → 0 = 제외 끔.
# 다시 켜려면 20 으로 (상장일 모름 제외도 같이 살아남).
NEW_LISTING_DAYS = 0
ETF_KINDS = (INVERSE_GAP_KIND, WEAK_KIND)   # ETF 를 사는 매매 — stocks 표에 없어도 신규 상장으로 보지 않음


@dataclass
class Context:
    day: Optional[date] = None
    flow: dict = field(default_factory=dict)      # code → (외인, 기관) 순매수 원
    rank: dict = field(default_factory=dict)      # code → 전날 주식 대금 순위
    mcap: dict = field(default_factory=dict)      # code → 전날 종가 × 상장주식수
    listed: dict = field(default_factory=dict)    # code → 오늘이 상장 몇 거래일째인지 (NEW_LISTING_DAYS 안 종목만)
    known: set = field(default_factory=set)       # stocks 표에 있는 종목 (없으면 오늘 상장했을 수 있음)


def load_context(today: date, db_path: str = DEFAULT_DB_PATH) -> Context:
    try:
        conn = duckdb.connect(db_path, read_only=True)
        try:
            prev = conn.execute("SELECT max(date) FROM daily_ohlcv WHERE code='005930' AND date < ?", [today]).fetchone()[0]
            fday = conn.execute("SELECT max(date) FROM investor_daily WHERE date < ?", [today]).fetchone()[0]
            flow = {c: (f, i) for c, f, i in conn.execute("SELECT code, foreign_, institution FROM investor_daily WHERE date = ?", [fday]).fetchall()}
            rows = conn.execute("""SELECT d.code, rank() OVER (ORDER BY d.value DESC), d.close * coalesce(s.listed_shares, 0)
                                   FROM daily_ohlcv d JOIN stocks s USING(code) WHERE d.date = ? AND d.value IS NOT NULL""", [prev]).fetchall()
            # 오늘이 상장 몇 거래일째 = 상장일부터 어제까지 거래일 수 + 1 (거래일은 삼성전자 일봉 날짜)
            listed = {c: int(n) + 1 for c, n in conn.execute("""
                SELECT s.code, (SELECT count(*) FROM daily_ohlcv d WHERE d.code = '005930' AND d.date >= s.list_date AND d.date < ?)
                FROM stocks s WHERE s.list_date > ? - INTERVAL 60 DAY AND NOT coalesce(s.delisted, false)""", [today, today]).fetchall()
                      if int(n) + 1 <= NEW_LISTING_DAYS}
            known = {c for (c,) in conn.execute("SELECT code FROM stocks").fetchall()}
        finally:
            conn.close()
        ctx = Context(prev, flow, {c: int(r) for c, r, _ in rows}, {c: float(m or 0) for c, _, m in rows}, listed, known)
        logging.info("엄격 선정 준비: 전날 %s, 수급 %s종목 (%s), 대금 순위 %s종목, 신규 상장 %s거래일 안 %s종목 뺌", prev, len(flow), fday, len(rows),
                     NEW_LISTING_DAYS, len(listed))
        return ctx
    except Exception:
        logging.exception("엄격 선정 자료 읽기 실패 — 엄격 조건 대상 매매는 사지 않음")
        return Context()


def _pos(v) -> bool:
    return v is not None and v > 0


def skip_reason(ctx: Context, kind: str, code: str, reason: str, plan: tuple) -> Optional[str]:
    """엄격 조건에 걸리면 이유, 통과하면 None. plan = PLAN_A(모의) / PLAN_B(실전)."""
    if kind not in ETF_KINDS:
        if code in ctx.listed:
            return f"{TAG} — 신규 상장 {ctx.listed[code]}거래일째 ({NEW_LISTING_DAYS}거래일 안은 신규 종목 매매에서 따로)"
        if NEW_LISTING_DAYS > 0 and ctx.known and code not in ctx.known:
            return f"{TAG} — 상장일 모름 (오늘 상장 등 종목 목록에 없음, 신규 종목 매매에서 따로)"
    if kind not in plan:
        return None
    f, i = ctx.flow.get(code, (None, None))
    if kind == UP_KIND:
        # 전날 외인·기관 둘 다 순매도면 안 삼 — 모의(paper)에만 있던 규칙을 실전에도 (2026-11-04 사용자 '매매 전략에 업데이트', docs/analysis/2026-11-04_up_open_review.md:
        # 실전 조건 1년 417건 +1.25% → 322건 +1.55%, 빠지는 95건 +0.22%(뒤 반기 −0.79%), 10만 계좌 245.2만 → 257.0만)
        if f is not None and i is not None and f < 0 and i < 0:
            return f"{TAG} — 1️⃣ 은 전날 외인·기관 둘 다 순매도면 안 삼 (외인 {_won(f)}, 기관 {_won(i)})"
        m = re.search(r"대금 (\d+)위", reason or "")
        rk = int(m.group(1)) if m else 999
        return None if rk <= UP_RANK else f"{TAG} — 1️⃣ 은 신호 순간 대금 {UP_RANK}위 안만 (지금 {rk}위)"
    if kind == RETEST_KIND:
        mc = ctx.mcap.get(code, 0)
        if mc >= RETEST_MCAP and _pos(i):
            return None
        return f"{TAG} — 2️⃣ 는 시총 3천억↑ & 전날 기관 순매수만 (시총 {mc / 1e8:,.0f}억, 기관 {_won(i)})"
    if kind == CAFE_KIND:
        rk = ctx.rank.get(code, 9999)
        return None if rk <= CAFE_PREV_RANK else f"{TAG} — ☕ 는 전날 대금 {CAFE_PREV_RANK}위 안만 (전날 {rk}위)"
    if kind in (RECLAIM_KIND, NEWHIGH_KIND):
        return None if _pos(i) else f"{TAG} — 전날 기관 순매수 종목만 (기관 {_won(i)})"
    if kind == REBREAK_KIND:
        mc = ctx.mcap.get(code, 0)
        return None if mc >= REBREAK_MCAP else f"{TAG} — 🌙 실전은 시총 20조↑만 (전날 시총 {mc / 1e12:,.1f}조)"
    if kind == CONTRA_KIND:
        m = re.search(r"고가 부근 (\d+)%", reason or "")
        pos = int(m.group(1)) if m else -1
        return None if pos >= NEAR_HIGH * 100 else f"{TAG} — 4️⃣ 모의는 고가 부근 마감({NEAR_HIGH:.0%}↑)만 (지금 {str(pos) + '%' if pos >= 0 else '모름'})"
    if kind == HONG_KIND:
        return None if _pos(f) else f"{TAG} — 📕 는 전날 외인 순매수 종목만 (외인 {_won(f)})"
    return None


def _won(v) -> str:
    return "자료 없음" if v is None else f"{v / 1e8:+,.0f}억"
