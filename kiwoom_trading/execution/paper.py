"""🎯 매수 신호 모의투자 — 키움 모의 서버(mockapi.kiwoom.com) 정규장 실주문 + NXT 프리·애프터장 가상 체결.

규칙 (2026-10-15 사용자 확정):
- 매수: 품질 필터를 통과해 알림한 🎯 신호만, 시장가. 현재가가 신호가(신호 봉 종가)보다 +1% 넘게 올랐으면 추격하지 않는다.
- 금액: 종목당 100만 원 안에서 살 수 있는 만큼. 1주 가격이 100만 원을 넘으면 1주 (상한 없음).
- 동시 보유 최대 10종목(눌림 돌파는 2종목), 이미 보유한 종목은 추가 매수 안 함.
- 하루 손실 한도: 실현 + 평가 손익이 그날 시작 자산의 -3% 에 닿으면 새로 사지 않는다.
- 🎯 눌림 돌파는 사지 않는다(알림만). 🎯 주도주 모양은 강한 상승장 + 전날 외인·기관 둘 다 순매수 종목만 (2026-10-24 사용자, 1년 조건 겹치기 검증).
- 09:10 시장 분위기 판정 전(정규장 09:00~09:10, 판정 스냅샷이 늦으면 늦어도 09:15)에는 차트 신호를 사지 않는다.
  대형주 수급·인버스 갭과 NXT 가상 체결은 예외 (2026-10-24 사용자).
- Nada 손실 관리 (2026-10-24 사용자, nada-trading-kr 스킬 1절 3항): 매수 신호·매도 규칙은 그대로 두고 금액만 줄인다.
    · 그날 손익 -2% 이하 또는 이번 주(월요일~) 손익 -3% 이하 → 이후 매수 금액 절반
    · 오늘 손실로 끝난 종목을 다시 사면 → 금액 절반 (복수 매매 방지). 두 조건이 겹치면 1/4
    · 1주 가격이 줄인 금액보다 크면 1주
- 매도:
    · 돈이 평소 5배↑ 붙은 신호('추적'): 처음 손절 -5%, +5% 도달 뒤 고점 대비 -3% 에 청산
    · 그 밖('기본'): 신호 손절가
    · 15:19 남은 종목은 모두 시장가 정리 (15:20 부터는 장 마감 동시호가)
- 가상 체결 (2026-10-15 사용자 선택 1번): 모의 서버가 지원하지 않는 NXT 프리장(08:00~08:50)·애프터장(15:30~20:00)은
  주문 없이 그 시점 통합(_AL) 시세로 사고판 것으로 기록한다. 매도 규칙은 같고, 프리장 물량은 08:49, 애프터장 물량은 19:50 에 정리.
  (신호 박스 고점은 09:00 이후로 잡으므로 프리장 신호는 사실상 나오지 않는다. 애프터장 신호는 15:30~19:30 만 통과)
- 텔레그램 리포트 두 번 (2026-10-15 사용자): 15:40 정규장 마감, 19:55 최종(애프터장 포함). 당일 결과 + 누적 결과 (실주문·가상 구분).

모의 서버 제약 (2026-10-15 확인): NXT·SOR 주문, KRX 시간외(장전·장후·단일가) 주문 모두 미지원 → 09:00~15:30 정규장만 실주문.
주문 API 는 초당 1회 제한이 있어 모의 서버 호출은 1.05초 간격으로 보낸다.
시세는 실서버 클라이언트(KiwoomMarket, KRX 시세)로 본다. 주문·잔고만 모의 서버.

    .venv\\Scripts\\python.exe -m kiwoom_trading.execution.paper --status            # 모의 계좌 잔고·예수금
    .venv\\Scripts\\python.exe -m kiwoom_trading.execution.paper --report [YYYYMMDD] # 리포트 콘솔 미리보기
"""
import argparse
import html
import logging
import os
import sys
import time as _time
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Callable, Optional

import duckdb

from kiwoom_trading.common import cafe_universe, halt, retired
from kiwoom_trading.common.daily_store import DEFAULT_DB_PATH, load_env
from kiwoom_trading.ingestion.collectors.daily_backfill import KiwoomDailyClient, _to_int
from kiwoom_trading.screener.daily_summary import _pct, _table
from kiwoom_trading.screener.intraday_signals import Signal
from kiwoom_trading.ingestion.collectors.minute_collector import fetch_minute_bars
from kiwoom_trading.execution import hold_manage, strict_select
from kiwoom_trading.execution.hold_manage import HOLD_MODES
from kiwoom_trading.strategies.bigcap_flow.live import KIND as BIGCAP_KIND, TARGET as BIGCAP_TARGET
from kiwoom_trading.strategies.early_nine.live import KIND as NINE_KIND
from kiwoom_trading.strategies.hamburger.live import KIND as BURGER_KIND
from kiwoom_trading.strategies.inverse.live import KIND as INVERSE_KIND, WEAK_KIND, WEAK_TP
from kiwoom_trading.strategies.contra_close.live import KIND as CONTRA_KIND
from kiwoom_trading.strategies.danswer.rebreak import KIND as REBREAK_KIND
from kiwoom_trading.strategies.danswer.close import KIND as DANSWER_KIND
from kiwoom_trading.strategies.resistance_retest.live import RETEST_KIND, RETEST_TP
from kiwoom_trading.strategies.regime_plays.live import BLOCK_KIND, NEWHIGH_KIND, UP_BUDGET, UP_HALF_TP, UP_KIND, UP_MAX_PREV_GAIN, UP_STOP, UP_TOP_N, UP_TRAIL
from kiwoom_trading.strategies.cafe_leader.live import HALF_TP as CAFE_HALF_TP, KIND as CAFE_KIND, STOP as CAFE_STOP
from kiwoom_trading.strategies.premarket_reclaim.live import HALF_R as RECLAIM_HALF_R, KIND as RECLAIM_KIND, TRAIL as RECLAIM_TRAIL
from kiwoom_trading.strategies.centerline.live import BUDGET as CENTER_BUDGET, KIND as CENTER_KIND, POOL as CENTER_POOL, TP as CENTER_TP
from kiwoom_trading.strategies.event_scenario.live import HOLD as TRUST_HOLD, TRUST_KIND, is_trading
from kiwoom_trading.strategies.fractal_cycle.live import KIND as FRACTAL_KIND
from kiwoom_trading.strategies.kell_squeeze.live import KIND_D as KELL_D_KIND, KIND_M as KELL_M_KIND
from kiwoom_trading.strategies.heikin_ashi.live import KIND_D as HA_D_KIND, KIND_M as HA_M_KIND, RR as HA_RR, TP_FRAC as HA_TP_FRAC
from kiwoom_trading.strategies.crash_rebound.live import (ADD_TAG as CRASH_ADD, EXIT_AT as CRASH_EXIT_AT, FIRST_FRAC as CRASH_FIRST_FRAC, FULL_TAG as CRASH_FULL,
                                                          HALF_TAG as CRASH_HALF, KIND as CRASH_KIND, SECOND_LEGS as CRASH_SECOND, TP_FRAC as CRASH_TP_FRAC,
                                                          TP_TAG as CRASH_TP_TAG, leg_of as crash_leg, tp_of as crash_tp)
from kiwoom_trading.strategies.vol_breakout.live import KIND as VB_KIND, LABEL as VB_LABEL, plan_text as vb_plan
from kiwoom_trading.strategies.turtle import live as turtle
from kiwoom_trading.strategies.turtle.live import KIND as TURTLE_KIND, LABEL as TURTLE_LABEL
from kiwoom_trading.strategies.after_align.live import BUDGET as ALIGN_BUDGET, KIND as ALIGN_KIND, POOL as ALIGN_POOL, STOP as ALIGN_STOP
from kiwoom_trading.strategies.trend_hold.live import BUDGET as TREND_BUDGET, BUY_END as TREND_BUY_END, KIND as TREND_KIND, MAX_HOLD as TREND_MAX, TREND_POOL
from kiwoom_trading.screener.market_regime import BIGCAP_MAX_WHEN_DOWN, CHECKS, CONSERVATIVE_LOSS_LIMIT, UP_ONLY_KINDS, WINDOW_MIN
from kiwoom_trading.strategies.leader_shape.live import KIND as LEADER_KIND, big_red_exit
from kiwoom_trading.strategies.pullback_breakout.live import KIND as PULLBACK_KIND, exit_reason as pullback_exit
from kiwoom_trading.screener.market_data import KiwoomMarket, _code
from kiwoom_trading.screener.store import ScreenerStore


MOCK_BASE_URL = "https://mockapi.kiwoom.com"
BUDGET_PER_STOCK = 1_000_000
LEAD_MULT, NONLEAD_MULT = 2.0, 0.5   # 🏆 주도주 신고가 금액: 테마 대장 / 아님 (홍인기·카페 '종목 고르기', 2026-10-27)
MAX_POSITIONS = 10            # 키움 제한이 아니라 우리 규칙. 모의 계좌 약 1천만 원 ÷ 종목당 100만 원 (2026-10-20, 10-19 복기: 5종목 한도로 신호 85건 건너뜀)
# 규칙상 이 신호는 매매 대상이 아님(알림만·시장 상황상 쉼·수급 조건 등) → 알림 없이 기록만. 그 밖의 건너뜀(잔고·보유 한도·추격·시세)은 알림.
RULE_SKIPS = (cafe_universe.TAG, "매수 시간 아님", "시장 분위기 판정", "강한 하락장", "하락 흐름 보통 날", "눌림 돌파는", "[디앤서]", "강한 상승장 아님",
              "전날 외인", "이미 보유 중", "전일 대비", "모의 안 삼", "엄격 선정", "🐢 같은 업종")
MOCK_OFF = (BLOCK_KIND,)   # 2026-10-29 사용자 '권장대로': 3️⃣ 는 건당 수익이 작은데 아침 현금을 먼저 차지해 6️⃣·1️⃣ 를 못 삼 → 모의에서 뺌 (1년 1천만 7,837만 → 2.2억, 앞·뒤 반기 모두 개선, research/account_alloc)
RECLAIM_POOL = 1_000_000   # 2026-10-29 사용자 '🔁 만 쓰는 몫': 🔁 는 이 몫(종목당 100만 → 동시 1종목) 안에서만 모의로 사고, 넘는 신호는 잔고 밖 가상. 보유 한도 칸은 안 씀.
                           # 1년 시험(research/account_alloc/reclaim_pool): 몫 100만 2억 367만(뺐을 때 2억 2,192만의 −8%, 뒤 반기는 +240→+264%) — 몫이 클수록 더 나빠짐
NEXT_DAY_KINDS = (RETEST_KIND, UP_KIND, BLOCK_KIND, NEWHIGH_KIND, CONTRA_KIND, WEAK_KIND, REBREAK_KIND, DANSWER_KIND, RECLAIM_KIND, CAFE_KIND, LEADER_KIND, CENTER_KIND, ALIGN_KIND, VB_KIND)   # '다음날' 매도: 익절가 / 손절가 / 다음 날 09:00 (2026-10-25 시장 상황별 매매표)
NEXT_DAY_TP = {CENTER_KIND: CENTER_TP, ALIGN_KIND: None, LEADER_KIND: None, CAFE_KIND: None, RECLAIM_KIND: None, UP_KIND: None, NEWHIGH_KIND: None, WEAK_KIND: WEAK_TP, REBREAK_KIND: None, DANSWER_KIND: None, VB_KIND: None}   # '다음날' 익절가 — 기본 +7%. 📈 상승장 장 초·🏆 주도주 신고가·🌙 종가 재돌파·🧭 디앤서 종가는 익절 없음, 약세장 인버스 +5% (2026-10-25)
OVERNIGHT_VIRTUAL = (REBREAK_KIND,)   # NXT 애프터장에 가상으로 사서 밤을 넘기는 신호 (모의 서버는 애프터장 주문 불가)
KIND_BUDGET = {UP_KIND: UP_BUDGET, TREND_KIND: TREND_BUDGET, CENTER_KIND: CENTER_BUDGET, ALIGN_KIND: ALIGN_BUDGET, TURTLE_KIND: turtle.UNIT_WON}   # 📈 상승장 장 초: 종목당 25만 원, 보유 한도(10종목) 예외로 40종목까지 (2026-10-25 사용자)
# 2026-10-28 사용자 "가상 매매는 잔고와 무관하게 포착된 종목 모두": 정규장에 이 이유로 모의를 못 사면 같은 규칙으로 가상 매매 (overflow)
OVERFLOW_SKIPS = ("주문 가능 금액 부족", "최대 ", "7️⃣ 몫", "🔁 몫", "📍 몫", "🪜 몫", "하루 손실 한도")
KIND_LIMIT = {PULLBACK_KIND: 2}  # 눌림 돌파는 장 초부터 자주 나와 자리를 차지 → 동시 2종목까지 (1년 −0.34%, 10-19 유일한 마이너스 −0.08%)
DAILY_LOSS_LIMIT = 0.03
NADA_DAY_DD = 0.02            # Nada: 그날 손익 -2% 부터 매수 금액 절반
NADA_WEEK_DD = 0.03           # Nada: 이번 주 손익 -3% 부터 매수 금액 절반
MAX_CHASE = 0.01              # 신호가 대비 +1% 넘게 오르면 추격 안 함
STRONG_FLOW = 5.0             # 평소 5배↑ → '추적' 방식
STRONG_STOP = 0.05            # 추적: 처음 손절 -5%
TRAIL_START = 0.05            # 추적: +5% 도달 뒤
TRAIL_GAP = 0.03              # 추적: 고점 대비 -3%
COST = 0.0025                 # 추정 왕복 비용 (수수료+세금, 백테스트와 같은 값)
HALF_TP = 0.02                # '반반'(🎯 주도주 모양): +2% 에서 절반 매도, 나머지는 손절 또는 15:19 (2026-10-17 사용자)

SESSION_OPEN = time(9, 0)
REGIME_FIRST = CHECKS[0]      # 09:10 강한 하락장 첫 판정 — 그 전에는 차트 신호를 사지 않는다 (2026-10-24 사용자, 10-23 09:07·09:08 매수 −2% 손절)
REGIME_WAIT_END = time(REGIME_FIRST.hour, REGIME_FIRST.minute + WINDOW_MIN)
LIQUIDATE_AT = time(15, 19)   # 15:20 부터 장 마감 동시호가
SESSION_CLOSE = time(15, 30)
PRE = (time(8, 0), time(8, 45), time(8, 49))        # NXT 프리장 가상 체결: 시작, 매수 마감, 정리
AFTER = (time(15, 30), time(19, 45), time(19, 50))  # NXT 애프터장 가상 체결
CLOSE_REPORT_AT = time(15, 40)   # 정규장 마감 리포트
REPORT_AT = time(19, 55)         # 최종 리포트 (애프터장 가상 체결 포함)
FILL_TIMEOUT_SEC = 300        # 시장가 주문이 5분 안에 체결 확인되지 않으면 실패 처리
TICK_SECONDS = 15             # 보유 종목 가격 확인 주기

ACTIVE = ("ordered", "open", "selling")


def session(t: time) -> Optional[str]:
    """'real' = KRX 정규장(실주문), 'pre'/'after' = NXT 프리·애프터장(가상 체결), None = 매매 없음."""
    if SESSION_OPEN <= t < SESSION_CLOSE:
        return "real"
    if PRE[0] <= t < SESSION_OPEN:
        return "pre"
    if AFTER[0] <= t < time(20, 0):
        return "after"
    return None


class MockClient(KiwoomDailyClient):
    """모의 서버 전용 클라이언트. 실서버 주소면 만들지 않는다 (실계좌 주문 방지)."""

    MIN_GAP = 1.05

    def __init__(self, base_url: str, app_key: str, secret_key: str) -> None:
        if "mockapi" not in base_url:
            raise RuntimeError(f"모의투자는 모의 서버에서만 실행합니다: {base_url}")
        super().__init__(base_url, app_key, secret_key)
        self._last_mock = 0.0

    def _post(self, path: str, api_id: str, body: dict[str, Any], cont_yn: str = "N", next_key: str = ""):
        wait = self.MIN_GAP - (_time.monotonic() - self._last_mock)
        if wait > 0:
            _time.sleep(wait)
        try:
            return super()._post(path, api_id, body, cont_yn, next_key)
        finally:
            self._last_mock = _time.monotonic()

    # ------------------------------------------------------------ 계좌·주문
    def account(self) -> tuple[int, dict[str, tuple[int, float, int, str]]]:
        """kt00018 → (추정 예탁자산, {코드: (보유수량, 매입단가, 주문가능수량, 이름)})"""
        payload, _, _ = self._post("/api/dostk/acnt", "kt00018", {"qry_tp": "1", "dmst_stex_tp": "KRX"})
        holdings = {}
        for row in payload.get("acnt_evlt_remn_indv_tot") or []:
            qty = _to_int(row.get("rmnd_qty")) or 0
            if qty > 0:
                holdings[_code(row.get("stk_cd"))] = (qty, float(_to_int(row.get("pur_pric")) or 0),
                                                      _to_int(row.get("trde_able_qty")) or 0, str(row.get("stk_nm") or "").strip())
        return _to_int(payload.get("prsm_dpst_aset_amt")) or 0, holdings

    def cash(self) -> int:
        """kt00001 주문 가능 금액."""
        payload, _, _ = self._post("/api/dostk/acnt", "kt00001", {"qry_tp": "3"})
        return _to_int(payload.get("ord_alow_amt")) or 0

    def market_order(self, side: str, code: str, qty: int) -> str:
        """시장가 주문 → 주문번호. side: 'buy' | 'sell'"""
        api = {"buy": "kt10000", "sell": "kt10001"}[side]
        payload, _, _ = self._post("/api/dostk/ordr", api, {"dmst_stex_tp": "KRX", "stk_cd": code, "ord_qty": str(qty),
                                                            "ord_uv": "", "trde_tp": "3", "cond_uv": ""})
        return str(payload.get("ord_no") or "")

    def fill_price(self, order_no: str, code: str) -> Optional[float]:
        """ka10076 체결 내역(그 종목만)에서 주문번호의 평균 체결가."""
        payload, _, _ = self._post("/api/dostk/acnt", "ka10076", {"stk_cd": code, "qry_tp": "1", "sell_tp": "0", "ord_no": "", "stex_tp": "0"})
        qty = amount = 0
        for row in payload.get("cntr") or []:
            if str(row.get("ord_no") or "").lstrip("0") == order_no.lstrip("0"):
                q, p = _to_int(row.get("cntr_qty")) or 0, _to_int(row.get("cntr_pric")) or 0
                qty, amount = qty + q, amount + q * p
        return amount / qty if qty else None


def build_mock_client() -> MockClient:
    load_env()
    app_key, secret = os.getenv("KIWOOM_MOCK_APP_KEY", ""), os.getenv("KIWOOM_MOCK_SECRET_KEY", "")
    if not app_key or not secret:
        raise RuntimeError("KIWOOM_MOCK_APP_KEY / KIWOOM_MOCK_SECRET_KEY 를 .env.local 에 설정해주세요.")
    return MockClient(os.getenv("KIWOOM_MOCK_BASE_URL", MOCK_BASE_URL), app_key, secret)


def mock_configured() -> bool:
    load_env()
    return bool(os.getenv("KIWOOM_MOCK_APP_KEY") and os.getenv("KIWOOM_MOCK_SECRET_KEY"))


def load_prev_flow(day: date, db_path: str = DEFAULT_DB_PATH) -> dict[str, tuple[Optional[int], Optional[int]]]:
    """day 전 거래일의 종목별 (외인, 기관) 순매수 금액 — 20:00 일봉 업데이트가 넣은 investor_daily. 못 읽으면 빈 dict(주도주 모양은 안 삼)."""
    try:
        conn = duckdb.connect(db_path, read_only=True)
        try:
            prev = conn.execute("SELECT max(date) FROM investor_daily WHERE date < ?", [day]).fetchone()[0]
            rows = conn.execute("SELECT code, foreign_, institution FROM investor_daily WHERE date = ?", [prev]).fetchall()
        finally:
            conn.close()
        logging.info("전날 외인·기관 수급 %s종목 (%s)", len(rows), prev)
        return {c: (f, i) for c, f, i in rows}
    except Exception:
        logging.exception("전날 외인·기관 수급 읽기 실패 — 오늘 주도주 모양은 사지 않음")
        return {}


def _next_day_how(tp: Optional[float], stop: Optional[float], kind: str = "") -> str:
    if kind == UP_KIND and UP_HALF_TP:
        return (f"+{UP_HALF_TP:.0%} 에 절반 익절 → 남은 절반 고점 −{UP_TRAIL:.0%} 트레일링 / 처음 손절 {stop:,.0f}원, "
                f"못 닿으면 다음 날 09:00 매도")
    tp_txt = f"+{tp:.0%} 익절" if tp is not None else "익절 없음"
    return f"{tp_txt} / 손절 {stop:,.0f}원, 못 닿으면 다음 날 09:00 매도" if stop else f"{tp_txt}, 손절 없이 다음 날 09:00 매도"


def _kell_how(t) -> str:
    """📈 켈 수축 매도 설명 — t.stop 에 매수 때 돌파선(hiN)을 저장해 재시작해도 남는다."""
    unit = "일봉" if t.mode == "KELL_D" else "30분봉"
    line = f"돌파선 {t.stop:,.0f}" if t.stop else "돌파선"
    when = "다음 거래일부터 09:00 에 판정" if t.mode == "KELL_D" else "30분봉이 끝날 때마다 판정, 15:19 정리 없이 들고 감"
    return f"손절·익절 없음, {unit} 종가가 {line} 아래면 손절·EMA20 아래면 정리 ({when})"


def _ha_how(t) -> str:
    """🕯 하이킨아시 매도 설명 — t.stop = 최근 20봉 최저가 S, 익절선(매수가 + 2R)은 note 의 '익절선 N'."""
    tp = crash_tp(t.note)
    unit = "일봉" if t.mode == "HA_D" else "30분봉"
    return ((f"손절 {t.stop:,.0f}원(20봉 최저가) · " if t.stop else "") + (f"{tp:,.0f}원(+{HA_RR:g}R)에서 절반 익절 · " if tp else "")
            + f"{unit} 색이 보라로 바뀌면 남은 물량 전부 매도"
            + (" (다음 거래일부터 09:00 판정)" if t.mode == "HA_D" else " (30분봉 끝날 때마다 판정)") + ", 15:19 정리 없이 들고 감")


def _crash_how(t) -> str:
    """🪃 급락 반등 매도 설명 — t.stop = 급락 저점 −0.5%, 익절선은 note 의 '익절선 N'."""
    tp = crash_tp(t.note)
    return ((f"손절 {t.stop:,.0f}원(급락 저점 −0.5%) · " if t.stop else "") + (f"{tp:,.0f}원에서 {CRASH_TP_FRAC:.0%} 익절 → 남은 물량 " if tp else "익절선 없음 → ")
            + f"1분봉 5개 연속 VWAP 아래 마감이면 매도 · {CRASH_EXIT_AT:%H:%M} 전부 정리")


def _crash_budget(t) -> float:
    """🪃 첫 매수(A·D1)는 종목당 금액의 1/2, C 로 처음 사면 전부. 다른 매매는 1."""
    return CRASH_FIRST_FRAC if t.kind == CRASH_KIND and crash_leg(t.source) != "C" else 1.0


def _crash_tag(t, s) -> str:
    """🪃 note 표시: 첫 매수 크기 + 익절선 (재시작해도 paper_trades.note 에서 다시 읽음)."""
    leg = crash_leg(t.source)
    size = CRASH_FULL if leg == "C" else CRASH_HALF
    return f"{size} ({leg})" + (f" · {CRASH_TP_TAG}{s.level:,.0f}" if s.level else "")


def _vb_tag(s, price) -> str:
    """📏 note 표시: 기준선·어제 폭·오늘 시가·산 값 (주문 체결가는 buy_price 에 따로 남음). 어제 폭 = (기준선 − 시가) ÷ 0.5."""
    return (f"기준선 {s.level:,.0f} · 어제 폭 {2 * (s.level - s.stop):,.0f} · 오늘 시가(손절) {s.stop:,.0f}"
            + (f" · 산 값 약 {price:,.0f}({price / s.level - 1:+.2%})" if price else ""))


def _turtle_open(t, s, price) -> str:
    """🐢 첫 매수: 손절선 = 산 값 − 2N (모의 주문은 체결 뒤 _reconcile 이 체결가로 다시 맞춤), note 에 진입 종류·N·돌파선."""
    n = (s.level - s.stop) / turtle.STOP_N
    if price:
        t.stop = turtle.stop_line(price, n)
    return turtle.entry_tag(turtle.entry_of(t.source), n, s.level) + (f" · 산 값 약 {price:,.0f}({price / s.level - 1:+.2%})" if price else "")


def _prev_gain(q) -> float:
    """전일 종가 대비 지금 등락 (기준가 없으면 0)."""
    base = getattr(q, "base_price", None) if q else None
    return (q.price / base - 1) if base and q.price else 0.0


def _flow_txt(x: Optional[int]) -> str:
    return "자료 없음" if x is None else f"{x / 1e8:+,.0f}억"


# ---------------------------------------------------------------- 규칙 (순수 함수)
def order_qty(price: float, budget: int = BUDGET_PER_STOCK) -> int:
    """100만 원 안에서 살 수 있는 수량, 1주가 100만 원을 넘으면 1주."""
    return max(1, int(budget // price))


def exit_check(mode: str, buy_price: float, stop: float, peak: float, price: float,
               tp: Optional[float] = RETEST_TP) -> tuple[float, float, Optional[str]]:
    """현재가로 (새 손절가, 새 고점, 매도 사유|None). 추적 방식은 +5% 도달 뒤 손절가를 고점 -3% 로 따라 올린다.
    목표 방식(🎯 대형주 수급)은 +2% 에 전부 판다. '다음날' 방식의 익절가는 tp (None 이면 익절 없음)."""
    peak = max(peak, price)
    if mode == "추적" and peak >= buy_price * (1 + TRAIL_START):
        stop = max(stop, peak * (1 - TRAIL_GAP))
    if mode == "목표" and price >= buy_price * (1 + BIGCAP_TARGET):
        return stop, peak, f"목표 +{BIGCAP_TARGET:.0%}"
    if mode == "다음날" and tp is not None and price >= buy_price * (1 + tp):     # 익절, 못 닿으면 다음 날 09:00
        return stop, peak, f"익절 +{tp:.0%}"
    if price <= stop:
        trailing = mode == "추적" and stop > buy_price * (1 - STRONG_STOP) + 1e-9
        return stop, peak, ("고점 대비 -3%" if trailing else "손절")
    return stop, peak, None


@dataclass
class Trade:
    id: str
    date: date
    code: str
    name: str
    kind: str
    source: str
    signal_ts: Optional[datetime]
    signal_price: Optional[float]
    flow_mult: Optional[float]
    mode: str
    status: str
    qty: int = 0
    buy_ts: Optional[datetime] = None
    buy_order_no: str = ""
    buy_price: Optional[float] = None
    stop: Optional[float] = None
    peak: Optional[float] = None
    sell_ts: Optional[datetime] = None
    sell_order_no: str = ""
    sell_price: Optional[float] = None
    sell_reason: str = ""
    note: str = ""
    virtual: bool = False       # NXT 프리·애프터장 가상 체결 (주문 없음)
    part_qty: int = 0           # '반반' 방식에서 먼저 판 절반 수량
    part_price: Optional[float] = None
    part_order_no: str = ""
    overflow: bool = False      # 잔고·보유 한도로 모의 계좌가 못 사서 정규장 시세로 가상 매매 (계좌·한도 계산에서 뺌)


FIELDS = list(Trade.__dataclass_fields__)


ACCOUNT_TABLE = "paper_account_trades"   # 매매별 가상 계좌 장부 (paper_trades 와 같은 칸, 2026-11-14 사용자)


def save_trade(store: ScreenerStore, t: Trade, table: str = "paper_trades") -> None:
    cols = ", ".join(FIELDS)
    store.conn.execute(f"INSERT OR REPLACE INTO {table} ({cols}) VALUES ({', '.join('?' * len(FIELDS))})",
                       [getattr(t, f) for f in FIELDS])


def load_trades(store: ScreenerStore, where: str, params: list, table: str = "paper_trades") -> list[Trade]:
    rows = store.conn.execute(f"SELECT {', '.join(FIELDS)} FROM {table} WHERE {where} ORDER BY coalesce(buy_ts, signal_ts)", params).fetchall()
    return [Trade(*[(v or "") if FIELDS[k] in ("buy_order_no", "sell_order_no", "sell_reason", "note", "part_order_no")
                    else (v or 0) if FIELDS[k] == "part_qty" else v
                    for k, v in enumerate(r)]) for r in rows]


def net_pnl(t: Trade, price: Optional[float] = None) -> Optional[float]:
    """원 단위 손익 (추정 비용 0.25% 차감). price 를 주면 평가 손익."""
    exit_price = price if price is not None else t.sell_price
    if not t.buy_price or not exit_price or not t.qty:
        return None
    part = min(t.part_qty or 0, t.qty)   # '반반': 먼저 판 절반은 그 체결가로
    gain = (exit_price - t.buy_price) * (t.qty - part) + ((t.part_price or exit_price) - t.buy_price) * part
    return gain - t.buy_price * t.qty * COST


def net_ret(t: Trade) -> Optional[float]:
    pnl = net_pnl(t)
    return pnl / (t.buy_price * t.qty) if pnl is not None else None


# ---------------------------------------------------------------- 실행
class PaperTrader:
    TABLE = "paper_trades"
    ID_PREFIX = ""                # 매매별 가상 계좌는 'A:' — 같은 신호라도 산 뒤 관리(hold_manage) 상태가 섞이지 않게
    mock_off = MOCK_OFF

    def __init__(self, mock: MockClient, market: KiwoomMarket, store: ScreenerStore, today: date,
                 notify: Optional[Callable[[str], Any]] = None) -> None:
        self.mock = mock
        self.market = market
        self.store = store
        self.today = today
        self.notify = notify or (lambda text: None)
        self.lead_now: dict = {}   # 지금 테마 대장 {code: (테마, +4%↑ 수, 등락률)} — run_intraday 가 매분 ☕ cafe_leader 판단으로 채움
        self.halted = False
        self.regime = None                      # MarketRegime (run_intraday 가 넣어 줌) — 강한 하락장이면 보수적 매매
        self.prev_flow = load_prev_flow(today)  # 전날 외인·기관 순매수 (주도주 모양 매수 조건)
        self.strict = strict_select.load_context(today)   # 당일 매매 엄격 선정 A안 (2026-10-30 사용자)
        self.turtle_ctx = None                   # 🐢 터틀 돌파 TurtleContext — 선(10·20일 최저가)·업종 (run_intraday 가 넣어 줌)
        self.trend_picks: int = 0                  # 오늘 ⑦ 매수 대상 수 (run_intraday 가 넣어 줌) — 0 이면 ⑦ 몫을 남겨 두지 않음
        self.kell_d_exit: dict[str, str] = {}    # 📈 켈 수축 일봉: 거래 id → 오늘 09:00 매도 사유 (run_intraday 가 스캐너 시작 때 넣어 줌)
        self.kell_m = None                       # 📈 켈 수축 30분 KellMinuteWatcher — exits[거래 id] 로 매도 (run_intraday 가 넣어 줌)
        self.ha_d_exit: dict[str, str] = {}      # 🕯 하이킨아시 일봉: 거래 id → 오늘 09:00 색 매도 사유 (run_intraday 가 스캐너 시작 때 넣어 줌)
        self.ha_m = None                         # 🕯 하이킨아시 30분 HaMinuteWatcher — exits[거래 id] 로 색 매도 (run_intraday 가 넣어 줌)
        self.trend_exit: dict[str, tuple] = {}   # ⑦ 주도주 추세: 전날 종가가 20일선 아래인 보유 종목 → 오늘 09:00 매도 (run_intraday 가 넣어 줌)
        self.hold_time_exit: dict[str, str] = {} # R4 시간 손절: 7️⃣ 거래 id → 오늘 09:00 매도 사유 (run_intraday 가 스캐너 시작 때 넣어 줌)
        self.r2: dict[str, tuple] = {}           # R2 다시 고르기: 코드 → (탈락 목록, 요약) (HoldRecheck 가 09:10 판정 뒤 넣어 줌)
        self.last_price: dict[str, float] = {}
        self._last_tick = 0.0
        self._chart_checked: dict[str, datetime] = {}   # '차트' 매도: 거래별 마지막으로 본 분
        # 오늘 기록 + 전날 끝나지 않은 기록(장애로 정리 못 한 경우)
        self.trades = load_trades(store, "date = ? OR status IN ('ordered', 'open', 'selling')", [today])
        asset, holdings = mock.account()
        row = store.conn.execute("SELECT asset_start, reported, reported_close FROM paper_days WHERE date = ?", [today]).fetchone()
        if row is None:
            store.conn.execute("INSERT INTO paper_days (date, asset_start) VALUES (?, ?)", [today, asset])
        self.asset_start = row[0] if row else asset
        self.reported = bool(row[1]) if row else False          # 19:55 최종
        self.reported_close = bool(row[2]) if row else False    # 15:40 정규장 마감
        monday = today - timedelta(days=today.weekday())   # 이번 주 앞선 날들의 실현 손익 (Nada 주간 드로다운)
        self.week_prior = sum(net_pnl(t) or 0 for t in load_trades(store, "date >= ? AND date < ? AND status = 'closed'", [monday, today]))
        tracked = {t.code for t in self.active()}
        for code, (qty, avg, _, name) in holdings.items():       # 기록 없이 남아 있는 보유분 → 첫 정규장에 정리
            if code not in tracked:
                t = Trade(f"{today:%Y%m%d}-{code}-carry", today, code, name, "이월", "이월", None, None, None, "이월", "open",
                          qty=qty, buy_ts=datetime.combine(today, SESSION_OPEN), buy_price=avg, stop=None, peak=avg,
                          note="기록 없는 보유분 — 첫 정규장에 정리")
                self.trades.append(t)
                save_trade(store, t)
        logging.info("모의투자 준비: 추정자산 %s원, 보유 %s종목, 오늘 기록 %s건", f"{asset:,}", len(holdings), len(self.trades))
        self.accounts: Optional[AccountTrader] = None   # 매매별 가상 계좌 (각 100만 원, 알림 없음) — 모든 모의 매수 신호를 같은 규칙으로 따로 기록
        try:
            self.accounts = AccountTrader(self)
        except Exception:
            logging.exception("매매별 가상 계좌 준비 실패 (키움 모의 매매는 그대로)")

    def _save(self, t: Trade) -> None:
        save_trade(self.store, t, self.TABLE)

    def active(self) -> list[Trade]:
        return [t for t in self.trades if t.status in ACTIVE]

    def _held(self) -> list[Trade]:
        """모의 계좌 몫 보유 (잔고 밖 가상 매매 overflow 는 빼서 보유 한도·⑦ 몫을 막지 않게)."""
        return [t for t in self.active() if not t.overflow]

    @staticmethod
    def _nxt(t: Trade) -> bool:
        """NXT 통합 시세를 쓰는가 (프리·애프터장 가상만, 잔고 밖 가상은 정규장 KRX 시세)."""
        return t.virtual and not t.overflow

    # ------------------------------------------------------------ 매수
    def on_signals(self, now: datetime, items: list[tuple[str, str, str, Signal]],
                   flow: dict[tuple[str, datetime], tuple[float, Optional[float]]]) -> None:
        # ⏹ 2026-12-05 사용자 '손실낸 22개 매매 모두를 빼줘' — 접은 매매 신호는 키움 모의·잔고 밖 가상·🧾 매매별 가상 계좌 모두 새 매수 안 함 (보유 매도는 그대로)
        items = retired.drop(items, "모의·가상")
        if items and halt.halted():       # ⏸ 국장 매매 전부 멈춤 (2026-11-29 사용자, TRADING_HALT) — 키움 모의·잔고 밖 가상·매매별 가상 계좌 새 매수 0, 기록도 안 남김
            logging.info("%s — 모의·가상 매수 안 함 %s건: %s", halt.SKIP_REASON, len(items), ", ".join(f"{n} {s.kind}" for _, n, _, s in items))
            return
        for code, name, source, s in items:
            mult = (flow.get((code, s.ts)) or (None, None))[1]
            mode = "TURTLE" if s.kind == TURTLE_KIND else "CRASH" if s.kind == CRASH_KIND else "HA_D" if s.kind == HA_D_KIND else "HA_M" if s.kind == HA_M_KIND else "VWMA" if s.kind == FRACTAL_KIND else "KELL_D" if s.kind == KELL_D_KIND else "KELL_M" if s.kind == KELL_M_KIND else "보유일" if s.kind == TRUST_KIND else "추세" if s.kind == TREND_KIND else "다음날" if s.kind in NEXT_DAY_KINDS else "보유" if s.kind == INVERSE_KIND else "목표" if s.kind in (BIGCAP_KIND, BURGER_KIND) else "차트" if s.kind in (LEADER_KIND, NINE_KIND) else "눌림" if s.kind == PULLBACK_KIND else "추적" if mult is not None and mult >= STRONG_FLOW else "기본"
            if s.kind == CRASH_KIND and not self._crash_route(now, code, name, source, s):
                continue                                   # 🪃 나머지 1/2 추가 매수 또는 하루 한 번이라 안 삼
            t = Trade(f"{self.ID_PREFIX}{s.ts:%Y%m%d}-{code}-{s.ts:%H%M}-{s.kind}", self.today, code, name, s.kind, source, s.ts, s.price,
                      mult, mode, "skipped", stop=s.stop)
            if any(x.id == t.id for x in self.trades):
                continue
            try:
                self._buy(now, t, s)
            except Exception as exc:
                logging.exception("모의 매수 실패 %s", name)
                t.status, t.note = "failed", f"주문 오류: {exc}"[:300]
                self.notify(f"⚠️ 모의 매수 실패 {name}({code}) — {t.note}")
            self.trades.append(t)
            self._save(t)
        if self.accounts is not None:     # 같은 신호를 매매별 가상 계좌에도 (키움 모의 계좌 돈·자리와 무관)
            try:
                self.accounts.on_signals(now, items, flow)
            except Exception:
                logging.exception("매매별 가상 계좌 매수 실패")

    def _skip_reason(self, now: datetime, t: Trade) -> Optional[str]:
        """규칙상 대상인지(_rule_skip) → 계좌 자리가 있는지(_slot_skip). 매매별 가상 계좌는 _slot_skip 만 자기 계좌 기준으로 바꿔 씀."""
        return self._rule_skip(now, t) or self._slot_skip(t)

    def _rule_skip(self, now: datetime, t: Trade) -> Optional[str]:
        why = cafe_universe.skip_reason(t.code, t.kind, self.today)   # ☕ 하승훈 카페 핫이슈 종목만 (2026-11-13 사용자, 쿠키 없음·실패·0종목이면 제한 안 함)
        if why:
            return why
        fx = getattr(self, "fractal", None)   # 🌀 무너지는 국면 종목은 사지 않음 (2026-11-11 사용자 '3', ETF 매매 제외)
        if fx is not None and not t.virtual and t.kind not in (INVERSE_KIND, WEAK_KIND):
            why = fx.skip_reason(t.code)
            if why:
                return why
        tm = now.time()
        if not (SESSION_OPEN <= tm < LIQUIDATE_AT or PRE[0] <= tm < PRE[1] or AFTER[0] <= tm < AFTER[1]):
            return "매수 시간 아님 (정규장 09:00~15:19, 가상 08:00~08:45·15:30~19:45)"
        if t.kind in self.mock_off:
            return f"모의 안 삼 — {t.kind}는 아침 현금을 먼저 차지해 건당 수익 큰 매매를 막음 (2026-10-29 계좌 시험)"
        if self.halted:
            return f"하루 손실 한도 -{self._loss_limit():.1%} 도달"
        if not t.virtual and t.kind not in (BIGCAP_KIND, INVERSE_KIND, WEAK_KIND, TREND_KIND, TRUST_KIND, FRACTAL_KIND, KELL_D_KIND, KELL_M_KIND, HA_D_KIND, HA_M_KIND, CRASH_KIND, RECLAIM_KIND, CAFE_KIND, CENTER_KIND, ALIGN_KIND, VB_KIND, TURTLE_KIND) and self._before_regime(tm):   # 📍 는 09:10 전 체결도 삼(백테스트 그대로), 09:10 강한 하락장 뒤엔 아래에서 막힘
            return f"시장 분위기 판정({REGIME_FIRST:%H:%M}) 전 — 차트 신호는 사지 않음"
        if self.regime is not None and self.regime.strong_down and not t.virtual and t.kind not in (RETEST_KIND, CONTRA_KIND, DANSWER_KIND, TREND_KIND, TRUST_KIND, FRACTAL_KIND, KELL_D_KIND, KELL_M_KIND, HA_D_KIND, HA_M_KIND, CRASH_KIND, RECLAIM_KIND, CAFE_KIND, ALIGN_KIND, VB_KIND, TURTLE_KIND):   # 🐢 터틀 돌파도 시장을 거르지 않음(문서 ⑬ A) · 📏 변동성 돌파는 모든 날 (2026-11-13 사용자 4A) · 🪜 애프터 정배열도 1년 모든 날 검증 · 🔁 시가 탈환은 1년 모든 날 검증 · 저항 돌파·디앤서 종가·주도주 추세는 모든 날, 역행 강세 종가는 강한 하락장 날 산다
            if t.kind not in (BIGCAP_KIND, INVERSE_KIND):
                return "강한 하락장 — 차트 신호는 새로 사지 않음 (보수적 매매)"
            bought = sum(1 for x in self.trades if x.date == self.today and x.kind == BIGCAP_KIND and x.buy_ts)
            if bought >= BIGCAP_MAX_WHEN_DOWN:
                return f"강한 하락장 — 대형주 수급은 {BIGCAP_MAX_WHEN_DOWN}종목까지 (보수적 매매)"
        r = self.regime
        if (r is not None and r.trend_weak and not r.strong_up and not t.virtual and t.kind not in (INVERSE_KIND, RETEST_KIND, CONTRA_KIND, WEAK_KIND, DANSWER_KIND, TREND_KIND, TRUST_KIND, FRACTAL_KIND, KELL_D_KIND, KELL_M_KIND, HA_D_KIND, HA_M_KIND, CRASH_KIND, CAFE_KIND, CENTER_KIND, ALIGN_KIND, VB_KIND, TURTLE_KIND)
                and not self._before_regime(tm)):   # 🔁 시가 탈환도 이제 쉼 (2026-11-06 사용자 '응 그렇게 해줘', 약세장 하락 흐름 보통 날 1년 −0.77%/건, docs/analysis/2026-11-06_reclaim_review.md)
            return f"하락 흐름 보통 날 ({r.trend_text()}) — 이 신호는 쉼 (저항 돌파·약세장 인버스만 삼)"
        if t.kind == PULLBACK_KIND:
            return "눌림 돌파는 알림만 — 1년 어떤 조건에서도 손실 (2026-10-24)"
        if t.kind == DANSWER_KIND:
            return ("[디앤서] 14:30 주도주 종가는 알림만 — 단독 1년 +0.96%/건이지만 6️⃣ 주도주 신고가와 같은 종목이 많아 "
                    "계좌 보탬이 작음(+55만, 낙폭 +1.2%p) → 알림으로 쌓아 보고 결정 (2026-10-25)")
        if t.kind in UP_ONLY_KINDS and not t.virtual and not (self.regime is not None and self.regime.strong_up):
            return "강한 상승장 아님 — 이 차트 신호는 강한 상승장에만 삼"
        if t.kind == LEADER_KIND and not t.virtual:
            f, i = self.prev_flow.get(t.code, (None, None))
            if not (f and f > 0 and i and i > 0):
                return ("전날 외인·기관 둘 다 순매수 아님 — 주도주 모양은 둘 다 순매수 종목만 삼 "
                        f"(외인 {_flow_txt(f)}, 기관 {_flow_txt(i)})")
        if t.kind == UP_KIND and not t.virtual:
            f, i = self.prev_flow.get(t.code, (None, None))
            if f is not None and i is not None and f < 0 and i < 0:
                return (f"전날 외인·기관 둘 다 순매도 — {UP_KIND}에서 뺌 (외인 {_flow_txt(f)}, 기관 {_flow_txt(i)}; "
                        "1년 강한 상승장 이런 종목 −0.04%, 나머지 +0.86%)")
        return None

    def _slot_skip(self, t: Trade) -> Optional[str]:
        """키움 모의 계좌 자리: 같은 종목 보유·보유 한도."""
        if any(x.code == t.code and not (t.kind == TREND_KIND and x.status == "selling") for x in self._held()):
            return "이미 보유 중"   # ⑦ 은 09:00 에 파는 중인 같은 종목(전날 '다음날' 매매)은 막지 않는다
        if t.kind == UP_KIND:
            if sum(1 for x in self._held() if x.kind == UP_KIND) >= UP_TOP_N:
                return f"{UP_KIND} 최대 {UP_TOP_N}종목 보유 중"
        elif t.kind == TREND_KIND:
            if sum(1 for x in self._held() if x.kind == TREND_KIND) >= TREND_MAX:
                return f"{TREND_KIND} 최대 {TREND_MAX}종목 보유 중"
        elif t.kind in (RECLAIM_KIND, CENTER_KIND, ALIGN_KIND):
            pass                                   # 🔁·📍·🪜 는 보유 한도 대신 전용 몫(RECLAIM_POOL·CENTER_POOL·ALIGN_POOL)으로 막음 — _buy 에서 금액으로 확인
        elif sum(1 for x in self._held() if x.kind not in (UP_KIND, TREND_KIND, RECLAIM_KIND, CENTER_KIND, ALIGN_KIND)) >= MAX_POSITIONS:
            return f"최대 {MAX_POSITIONS}종목 보유 중"
        cap = KIND_LIMIT.get(t.kind)
        if cap is not None and sum(1 for x in self._held() if x.kind == t.kind) >= cap:
            return f"{t.kind} 동시 {cap}종목 보유 중"
        if t.kind == TURTLE_KIND:
            return self._turtle_sector_skip(t.code)
        return None

    def _before_regime(self, tm: time) -> bool:
        """정규장인데 아직 09:10 강한 하락장 판정을 못 봤는가. 09:10 판정은 09:10~09:15 첫 스냅샷에서 하므로
        그 판정이 끝나기 전(늦어도 09:15)까지는 기다린다."""
        if not SESSION_OPEN <= tm < REGIME_WAIT_END:
            return False
        if tm < REGIME_FIRST:
            return True
        r = self.regime
        return r is not None and not (r.strong_down or r.strong_up) and REGIME_FIRST not in r.done

    def _buy(self, now: datetime, t: Trade, s: Signal) -> None:
        t.virtual = session(now.time()) != "real"   # _skip_reason 이 가상 여부를 보므로 먼저
        reason = self._skip_reason(now, t) or strict_select.skip_reason(self.strict, t.kind, t.code, s.reason, strict_select.PLAN_A)   # 2026-10-30 엄격 선정 A안
        price = None
        if reason is None:
            q = self.market.quote(t.code, integrated=self._nxt(t))   # 가상은 NXT 체결까지 반영한 통합 시세
            price = q.price if q else None
            if not price:
                reason = "시세 조회 실패"
            elif t.kind == RECLAIM_KIND and (not s.stop or price <= s.stop):
                reason = "이미 흔들기 저가(손절선) 아래"
            elif t.kind == UP_KIND and _prev_gain(q) > UP_MAX_PREV_GAIN:   # 1️⃣: 신호가 대비 추격 제한 대신 전일 대비 +15% 넘게 오른 것만 안 삼 (2026-10-28)
                reason = f"전일 대비 {_prev_gain(q):+.1%} — 이미 많이 오름 ({UP_KIND}는 +{UP_MAX_PREV_GAIN:.0%}까지)"
            elif t.kind != UP_KIND and price > s.price * (1 + MAX_CHASE):
                reason = f"현재가 {price:,}원이 신호가보다 {price / s.price - 1:+.1%} — 추격 안 함"
        if reason is None and t.kind == UP_KIND:
            t.stop = float(price) * (1 - UP_STOP)   # 1️⃣ 손절은 신호가가 아니라 매수가 기준 (추격 제한이 없어져 차이가 커질 수 있음, 2026-10-28)
        if reason is None and t.kind == ALIGN_KIND:
            t.stop = float(price) * (1 - ALIGN_STOP)   # 🪜 손절도 매수가 −3% (체결되면 _reconcile 에서 실제 체결가로 다시 맞춤)
        if reason is None:
            factor, why = self._nada_factor(t) if t.kind not in (TREND_KIND, CENTER_KIND, ALIGN_KIND) else (1.0, "")   # ⑦ 은 정한 금액 그대로 (사용자 2026-10-25)
            if t.kind == TURTLE_KIND:   # 🐢 1단위 5만 원 × 계좌 −10% 마다 −20% (이 매매 🧾 가상 계좌 기준, 2026-11-15 사용자)
                f2, why2 = self._turtle_shrink()
                if why2:
                    factor *= f2
                    why = ((why + " · ") if why else "") + why2
            if t.kind == NEWHIGH_KIND:   # 🏆 주도주 신고가: 테마 대장이면 2배, 아니면 절반 (2026-10-27, 1년 계좌 5,048만 → 5,423만, 스킬 hong 8장)
                lead = self.lead_now.get(t.code)
                factor *= LEAD_MULT if lead else NONLEAD_MULT
                why = ((why + " · ") if why else "") + (f"👑 테마 대장 '{lead[0]}' → {LEAD_MULT:g}배" if lead else f"테마 대장 아님 → {NONLEAD_MULT:g}배")
            try:   # R7: 12:00 뒤 오늘 실현 손실이면 금액을 1배 넘게 키우지 않음 (2026-11-13 사용자 '전부')
                factor, why7 = hold_manage.r7_cap(factor, now, self._realized_today())
                if why7:
                    why = ((why + " · ") if why else "") + why7
            except Exception:
                logging.exception("R7 금액 제한 확인 실패 %s", t.name)
            t.qty = order_qty(price, int(KIND_BUDGET.get(t.kind, BUDGET_PER_STOCK) * factor * _crash_budget(t)))
            if t.kind == TURTLE_KIND:   # 🐢 계좌 1% ÷ N 수량이 더 작으면 그쪽 (문서 ⑦ C)
                t.qty = turtle.unit_qty(price, KIND_BUDGET[t.kind] * factor, (s.level - s.stop) / turtle.STOP_N, self._turtle_balance())
            if why:
                t.note = f"금액 {factor:g}배: {why}"
                logging.info("모의 매수 금액 축소 %s: %s", t.name, t.note)
            cash = self.mock.cash() if not t.virtual else t.qty * price
            used = self._trend_used()
            keep = self._trend_keep(now, used)
            if t.kind == TREND_KIND and used + t.qty * price > TREND_POOL:
                reason = f"7️⃣ 몫 {TREND_POOL / 1e4:,.0f}만 원 중 {used / 1e4:,.0f}만 원 사용 중 — {t.qty * price / 1e4:,.0f}만 원 더 못 삼"
            elif t.kind == RECLAIM_KIND and not t.virtual and self._reclaim_used() + t.qty * price > RECLAIM_POOL:
                reason = (f"🔁 몫 {RECLAIM_POOL / 1e4:,.0f}만 원 중 {self._reclaim_used() / 1e4:,.0f}만 원 사용 중 — "
                          f"{t.qty * price / 1e4:,.0f}만 원 더 못 삼")
            elif t.kind == CENTER_KIND and not t.virtual and self._center_used() + t.qty * price > CENTER_POOL:
                reason = (f"📍 몫 {CENTER_POOL / 1e4:,.0f}만 원 중 {self._center_used() / 1e4:,.0f}만 원 사용 중 — "
                          f"{t.qty * price / 1e4:,.0f}만 원 더 못 삼")
            elif t.kind == ALIGN_KIND and not t.virtual and self._align_used() + t.qty * price > ALIGN_POOL:
                reason = (f"🪜 몫 {ALIGN_POOL / 1e4:,.0f}만 원 중 {self._align_used() / 1e4:,.0f}만 원 사용 중 — "
                          f"{t.qty * price / 1e4:,.0f}만 원 더 못 삼")
            elif t.kind != TREND_KIND and not t.virtual and keep and cash - keep < t.qty * price:
                reason = (f"주문 가능 금액 부족 ({cash:,}원 중 7️⃣ 몫 {keep:,.0f}원은 남겨 둠 < {t.qty * price:,}원)")
            elif cash < t.qty * price:
                reason = f"주문 가능 금액 부족 ({cash:,}원 < {t.qty * price:,}원)"
        if reason and not t.virtual and reason.startswith(OVERFLOW_SKIPS) and session(now.time()) == "real":
            if self._overflow_buy(now, t, s, reason, price):
                return
        if reason:
            t.note = reason
            logging.info("모의 매수 건너뜀 %s [%s]: %s — 포착: %s", t.name, t.kind, reason, (s.reason or "")[:200])
            if not reason.startswith(RULE_SKIPS):     # 규칙상 대상 아님 → 기록·로그만. 대상인데 못 산 것(잔고·한도·추격·시세)만 알림 (2026-10-27 사용자)
                self.notify(f"⏭ 모의 매수 못 함 {t.name}({t.code}) [{t.kind} {s.ts:%H:%M}] — {reason}\n  포착: {(s.reason or '')[:300]}")
            return
        if t.kind == CRASH_KIND:
            t.note = ((t.note + " · ") if t.note else "") + _crash_tag(t, s)
        if t.kind in (HA_D_KIND, HA_M_KIND) and s.level:
            t.note = ((t.note + " · ") if t.note else "") + f"{CRASH_TP_TAG}{s.level:,.0f}"   # 🕯 익절선 (재시작해도 note 에서 다시 읽음)
        if t.kind == VB_KIND:
            t.note = ((t.note + " · ") if t.note else "") + _vb_tag(s, price)
        if t.kind == TURTLE_KIND:
            t.note = ((t.note + " · ") if t.note else "") + _turtle_open(t, s, price)
        plan = self._plan(t, s, price)   # R1: 사기 전에 대응 계획 (손절·익절·보유·추가)을 note 에 남김, 못 만들면 안 삼
        if not plan:
            t.note = "대응 계획 없음 (R1)"
            logging.info("모의 매수 건너뜀 %s [%s]: %s", t.name, t.kind, t.note)
            self.notify(f"⏭ 모의 매수 못 함 {t.name}({t.code}) [{t.kind} {s.ts:%H:%M}] — {t.note}")
            return
        t.note = ((t.note + " · ") if t.note else "") + plan
        if t.virtual:
            t.status, t.buy_ts, t.buy_price, t.peak = "open", now.replace(tzinfo=None), float(price), float(price)
            if t.mode == "추적":
                t.stop = t.buy_price * (1 - STRONG_STOP)
            self.last_price[t.code] = price
            logging.info("가상 매수 %s %s주 × %s", t.name, t.qty, price)
            self.notify(f"🟣 가상 매수 {t.name}({t.code}) {t.qty}주 × {price:,}원 = {t.qty * price / 1e4:,.0f}만 원 "
                        f"(NXT {'프리장' if now.time() < SESSION_OPEN else '애프터장'}, 주문 없이 기록만)\n"
                        f"  [{t.kind} {s.ts:%H:%M}] "
                        + (_next_day_how(NEXT_DAY_TP.get(t.kind, RETEST_TP), t.stop, t.kind) if t.mode == "다음날"
                           else f"손절 {t.stop:,.0f}원 ({t.stop / price - 1:+.1%})" if t.stop else "손절 없음") + f" — {t.source}"
                        + (f"\n  📝 {t.note}" if t.note else "") + f"\n  포착: {(s.reason or '')[:300]}")
            return
        t.buy_order_no = self.mock.market_order("buy", t.code, t.qty)
        t.status, t.buy_ts, t.peak = "ordered", now.replace(tzinfo=None), float(price)
        self.last_price[t.code] = price
        how = self._how(t, s, price)
        logging.info("모의 매수 주문 %s %s주 (주문 %s)", t.name, t.qty, t.buy_order_no)
        self.notify(f"🟢 모의 매수 {t.name}({t.code}) {t.qty}주 × 약 {price:,}원 = {t.qty * price / 1e4:,.0f}만 원\n"
                    f"  [{t.kind} {s.ts:%H:%M}] {how} — {t.source}"
                    + (f"\n  📝 {t.note}" if t.note else "") + f"\n  포착: {(s.reason or '')[:300]}")

    def _overflow_buy(self, now: datetime, t: Trade, s: Signal, reason: str, price: Optional[float]) -> bool:
        """잔고·보유 한도로 모의 계좌가 못 산 신호 → 같은 금액·매도 규칙으로 가상 매매 (주문 없음, 정규장 KRX 시세)."""
        if any(x.code == t.code for x in self.active()):
            return False
        if reason.startswith("하루 손실 한도"):     # 손실 한도는 규칙 검사보다 먼저 걸리므로, 한도를 빼고 규칙상 대상인지 다시 본다
            halted, self.halted = self.halted, False
            again = self._skip_reason(now, t)
            self.halted = halted
            if again and not again.startswith(OVERFLOW_SKIPS):
                return False
        if not price:
            q = self.market.quote(t.code, integrated=False)
            price = q.price if q else None
            chase = _prev_gain(q) > UP_MAX_PREV_GAIN if t.kind == UP_KIND else price and price > s.price * (1 + MAX_CHASE)
            if not price or chase or (t.kind == RECLAIM_KIND and (not s.stop or price <= s.stop)):
                return False
        if not t.qty:
            t.qty = (turtle.unit_qty(price, self._turtle_unit_budget(), (s.level - s.stop) / turtle.STOP_N, self._turtle_balance()) if t.kind == TURTLE_KIND
                     else order_qty(price, int(KIND_BUDGET.get(t.kind, BUDGET_PER_STOCK) * _crash_budget(t))))
        if not t.qty:
            return False
        t.virtual = t.overflow = True
        if t.kind == UP_KIND:
            t.stop = float(price) * (1 - UP_STOP)
        if t.kind == ALIGN_KIND:
            t.stop = float(price) * (1 - ALIGN_STOP)
        t.note = f"모의 못 삼({reason[:80]}) → 잔고 밖 가상" + (" · " + _crash_tag(t, s) if t.kind == CRASH_KIND else "")
        if t.kind in (HA_D_KIND, HA_M_KIND) and s.level:
            t.note += f" · {CRASH_TP_TAG}{s.level:,.0f}"   # 🕯 익절선
        if t.kind == VB_KIND:
            t.note += " · " + _vb_tag(s, price)
        if t.kind == TURTLE_KIND:
            t.note += " · " + _turtle_open(t, s, price)
        t.status, t.buy_ts, t.buy_price, t.peak = "open", now.replace(tzinfo=None), float(price), float(price)
        if t.mode == "추적":
            t.stop = t.buy_price * (1 - STRONG_STOP)
        self.last_price[t.code] = price
        how = self._how(t, s, price)
        plan = self._plan(t, s, price)   # R1 대응 계획 (잔고 밖 가상도 같은 계획)
        if not plan:
            t.virtual = t.overflow = False
            t.status, t.buy_ts, t.buy_price, t.peak = "skipped", None, None, None
            t.note = "대응 계획 없음 (R1)"
            return False
        t.note += " · " + plan
        logging.info("잔고 밖 가상 매수 %s %s주 × %s (%s)", t.name, t.qty, price, reason)
        self.notify(f"🟣 가상 매수 {t.name}({t.code}) {t.qty}주 × {price:,}원 = {t.qty * price / 1e4:,.0f}만 원 "
                    f"(모의 못 삼: {reason[:60]} → 주문 없이 기록)\n"
                    f"  [{t.kind} {s.ts:%H:%M}] {how} — {t.source}\n  포착: {(s.reason or '')[:300]}")
        return True

    def _how(self, t: Trade, s: Signal, price: float) -> str:
        """매도 규칙 설명 (매수 알림·R1 계획에 같이 씀)."""
        return (f"손절 -{STRONG_STOP:.0%}, +{TRAIL_START:.0%} 뒤 고점 -{TRAIL_GAP:.0%}" + (f" (평소 {t.flow_mult:.1f}배)" if t.flow_mult else "")
                if t.mode == "추적" else vb_plan(s.level, s.stop, 2 * (s.level - s.stop)) if t.kind == VB_KIND else self._turtle_how(t, s) if t.mode == "TURTLE" else _crash_how(t) if t.mode == "CRASH" else "손절·익절 없음, 종가가 VWMA100 아래로 마감한 다음 날 09:00 매도" if t.mode == "VWMA" else _kell_how(t) if t.mode in ("KELL_D", "KELL_M") else _ha_how(t) if t.mode in ("HA_D", "HA_M") else f"손절·익절 없음, {TRUST_HOLD}거래일 뒤 09:00 매도" if t.mode == "보유일" else "손절·익절 없음, 종가가 20일선 아래면 다음 날 09:00 매도" if t.mode == "추세" else _next_day_how(NEXT_DAY_TP.get(t.kind, RETEST_TP), t.stop, t.kind) if t.mode == "다음날" else "손절 없음, 15:19 정리" if not s.stop else f"손절 {s.stop:,.0f}원 ({s.stop / price - 1:+.1%})")

    def _plan(self, t: Trade, s: Signal, price: Optional[float]) -> Optional[str]:
        """R1 대응 계획 한 줄 (손절가·익절·보유 규칙·추가 매수). 만들다 실패하면 None → 안 삼."""
        try:
            if not price:
                return None
            hold = self._how(t, s, price)
            tp = (f"+{BIGCAP_TARGET:.0%} 전부" if t.mode == "목표" else f"+{HALF_TP:.0%} 절반" if t.mode == "반반"
                  else f"+{TRAIL_START:.0%} 뒤 고점 −{TRAIL_GAP:.0%} 트레일링" if t.mode == "추적" else "")
            if t.mode == "다음날":
                tp_v = NEXT_DAY_TP.get(t.kind, RETEST_TP)
                tp = f"+{UP_HALF_TP:.0%} 절반" if t.kind == UP_KIND and UP_HALF_TP else f"+{tp_v:.0%}" if tp_v is not None else ""
            tp_r, extra = hold_manage.hold_plan_extra(t.mode, t.kind == TREND_KIND, paper=True)
            if extra != "없음":
                hold = f"{hold} · {extra}"
            if t.mode == "TURTLE":     # 🐢 R1 계획: 진입 종류·N·손절선·매도선은 hold(_turtle_how)에, 추가 매수는 ½N 간격
                add = f"마지막 산 값 + ½N({turtle.ADD_N * (s.level - s.stop) / turtle.STOP_N:,.0f}원)마다 1단위, 최대 {turtle.MAX_UNITS}단위"
            else:
                add = "🪃 나머지 1/2 (C·D2 신호)" if t.kind == CRASH_KIND else ("−20% 에 한 번 같은 수량(R6)" if t.mode in HOLD_MODES else "없음")
            return hold_manage.plan_text(t.stop if t.mode != "추적" else float(price) * (1 - STRONG_STOP), ", ".join(x for x in (tp, tp_r) if x), hold, add)
        except Exception:
            logging.exception("R1 대응 계획 만들기 실패 %s", t.name)
            return None

    # ------------------------------------------------------------ 보유·매도
    def tick(self, now: datetime, force: bool = False) -> None:
        """보유 종목 가격 확인 → 손절·추적·15:19 정리(가상은 08:49·19:50), 주문 체결 확인, 19:55 리포트. 15초에 한 번만 실행."""
        if not force and _time.monotonic() - self._last_tick < TICK_SECONDS:
            return
        self._last_tick = _time.monotonic()
        t_now = now.time()
        sess = session(t_now)
        # 체결 확인은 정규장 밖에서도 한다: 15:19 정리 주문은 15:30 동시호가에 체결되므로
        # 15:30 이후에 확인하지 않으면 '매도 중'으로 남아 애프터장 보유 한도를 막는다.
        if any(t.status in ("ordered", "selling") and not t.virtual for t in self.trades):
            self._reconcile(now)
        if sess:
            for t in [x for x in self.trades if x.status == "open" and (self._nxt(x) or sess == "real")]:
                self._watch(now, t, sess)
            self._check_halt()
        if self.accounts is not None:     # 매매별 가상 계좌도 같은 매도 규칙으로 (알림 없음)
            try:
                self.accounts.tick(now)
            except Exception:
                logging.exception("매매별 가상 계좌 확인 실패")
        if t_now >= REPORT_AT and not self.reported:
            self.send_report(now)
        elif t_now >= CLOSE_REPORT_AT and not self.reported_close and not self.reported:
            self.send_report(now, final=False)

    def _watch(self, now: datetime, t: Trade, sess: str) -> None:
        tm = now.time()
        if t.mode == "TURTLE":                                # 🐢 터틀 돌파: 손절선(마지막 산 값 − 2N) → 10일(55일 진입은 20일) 최저가 이탈 → ½N 추가 매수, 익절·15:19 정리 없음
            return self._turtle_watch(now, t)
        if t.mode == "CRASH":                                 # 🪃 급락 반등: 손절 → 30% 익절 → (익절 뒤) VWAP 5봉 이탈 → 15:15 전부 정리
            return self._crash_watch(now, t)
        if t.mode == "VWMA":                                  # 🌀 프랙탈 바닥: 손절·익절·15:19 정리 없음 — 전날 종가가 VWMA100 아래면 09:00 매도
            fx = getattr(self, "fractal", None)
            if t.date < self.today and fx is not None and t.code in fx.below_vwma:
                return self._sell(now, t, "전날 종가 VWMA100 아래 마감 — 시초 매도")
            return self._hold_manage(now, t, sess)            # 원래 규칙으로 안 팔면 산 뒤 관리 R3·R2 (아래도 같음)
        if t.mode in ("HA_D", "HA_M"):                       # 🕯 하이킨아시: 색 매도(일봉 09:00·30분봉 봉 끝) → 손절 S → +2R 절반 익절, 15:19 정리 없음
            before = (t.status, t.part_qty)
            self._ha_watch(now, t)
            if (t.status, t.part_qty) == before:             # 이번 확인에 팔지 않았을 때만
                self._hold_manage(now, t, sess)
            return
        if t.mode == "KELL_D":                                # 📈 켈 수축 일봉: 장중 손절·익절·15:19 정리 없음 — 전날 정규장 종가 < 돌파선 또는 < EMA20 이면 09:00 매도
            why = self.kell_d_exit.get(t.id) if t.date < self.today else None
            if why:
                return self._sell(now, t, why)
            return self._hold_manage(now, t, sess)
        if t.mode == "KELL_M":                                # 📈 켈 수축 30분: 30분봉이 끝날 때 종가 < 돌파선 또는 < EMA20 이면 매도, 15:19 정리 없이 밤을 넘김
            km = self.kell_m
            why = km.exits.get(t.id) if km is not None else None
            if why:
                return self._sell(now, t, why)
            return self._hold_manage(now, t, sess)
        if t.mode == "보유일":                                # 📅 자사주 신탁: 손절·익절·15:19 정리 없음 — 매수일 뒤 5거래일째 09:00 매도
            held = sum(1 for k in range(1, (self.today - t.date).days + 1) if is_trading(t.date + timedelta(days=k)))
            if held >= TRUST_HOLD:
                return self._sell(now, t, f"{TRUST_HOLD}거래일 보유 뒤 09:00 매도")
            return self._hold_manage(now, t, sess)
        if t.mode == "추세":                                  # ⑦ 손절·익절·15:19 정리 없음 — 전날 종가 20일선 이탈 때만 09:00 매도
            brk = self.trend_exit.get(t.code) if t.date < self.today else None
            if brk:
                return self._sell(now, t, f"20일선 이탈 ({brk[0]:%m-%d} 종가 {brk[1]:,.0f} < 20일선 {brk[2]:,.0f}) — 시초 매도")
            return self._hold_manage(now, t, sess)            # R3 → R5 → R2 → R4
        if t.kind == VB_KIND:                                 # 📏 변동성 돌파: 지금가 < 오늘 시가면 바로 손절, 익절 없음, 15:19 정리 없이 다음 날 09:00 시가 전량 매도
            return self._vb_watch(now, t)
        if t.date < self.today or t.mode == "이월":
            if t.kind in OVERNIGHT_VIRTUAL and sess != "real":   # 🌙 애프터장 가상 매수는 다음 날 09:00 정규장 시세로 판다
                return
            return self._sell(now, t, "다음 날 시초 매도" if t.mode == "다음날" else "전날 남은 물량 정리")
        if t.virtual and t.kind in OVERNIGHT_VIRTUAL:
            pass                                               # 19:50 에 정리하지 않고 밤을 넘겨 들고 간다
        elif self._nxt(t):
            bought = session(t.buy_ts.time())
            if bought != sess or tm >= {"pre": PRE[2], "after": AFTER[2]}[sess]:
                return self._sell(now, t, "가상 시간 끝 정리")
        elif tm >= LIQUIDATE_AT and t.mode != "다음날":     # '다음날' 은 15:19 에 팔지 않고 들고 넘어간다
            return self._sell(now, t, "장 마감 정리")
        elif tm >= LIQUIDATE_AT:
            return
        q = self.market.quote(t.code, integrated=self._nxt(t))
        if not q:
            return
        self.last_price[t.code] = q.price
        stop, peak, reason = exit_check(t.mode, t.buy_price, t.stop, t.peak or t.buy_price, q.price, NEXT_DAY_TP.get(t.kind, RETEST_TP))
        if (stop, peak) != (t.stop, t.peak):
            t.stop, t.peak = stop, peak
            self._save(t)
        if reason:
            if t.kind == UP_KIND and t.part_qty and reason == "손절":
                reason = f"트레일링 고점 −{UP_TRAIL:.0%} (절반 익절 뒤)"
            return self._sell(now, t, reason)
        if t.kind == CAFE_KIND and t.mode == "다음날":      # ☕ +2.5% 절반 익절 → 남은 절반 상한가 닿으면 전부 (−2% 손절 그대로)
            if not t.part_qty and q.price >= t.buy_price * (1 + CAFE_HALF_TP):
                return self._sell_half(now, t, q.price, CAFE_HALF_TP, "상한가 닿으면 전부·−2% 손절, 못 닿으면 다음 날 09:00")
            lim = getattr(q, "upper", None)
            if t.part_qty and lim and q.price >= lim:
                return self._sell(now, t, "상한가")
            return
        if t.kind == RECLAIM_KIND and t.mode == "다음날":   # 🔁 +2R 절반 익절 → 남은 절반 고점 −3% 트레일링 (손절선은 매수 뒤 안 바뀌므로 R 은 지금 손절가로)
            if not t.part_qty:
                R = t.buy_price - (t.stop or 0)
                if 0 < R and q.price >= t.buy_price + RECLAIM_HALF_R * R:
                    return self._sell_half(now, t, q.price, (RECLAIM_HALF_R * R) / t.buy_price,
                                           f"고점 −{RECLAIM_TRAIL:.0%} 트레일링(본전 아래로 안 내림), 못 닿으면 다음 날 09:00")
            else:
                new = max(t.stop or 0, (t.peak or t.buy_price) * (1 - RECLAIM_TRAIL), t.buy_price)
                if new > (t.stop or 0) + 1e-9:
                    t.stop = new
                    self._save(t)
            return
        if t.kind == UP_KIND and UP_HALF_TP and t.mode == "다음날":        # 1️⃣: +7% 절반 익절 → 남은 절반 고점 −4% 트레일링 (2026-10-27 사용자 'B 방식')
            if not t.part_qty and q.price >= t.buy_price * (1 + UP_HALF_TP):
                return self._sell_half(now, t, q.price, UP_HALF_TP,
                                       f"고점 −{UP_TRAIL:.0%} 트레일링(본전 아래로 안 내림), 못 닿으면 다음 날 09:00")
            if t.part_qty:
                new = max(t.stop or 0, (t.peak or t.buy_price) * (1 - UP_TRAIL), t.buy_price)
                if new > (t.stop or 0) + 1e-9:
                    t.stop = new
                    self._save(t)
            return
        if t.mode in ("차트", "눌림") and not self._nxt(t):
            why = self._chart_exit(now, t)
            if why:
                return self._sell(now, t, why)
        if t.mode == "반반" and not t.part_qty and q.price >= t.buy_price * (1 + HALF_TP):
            self._sell_half(now, t, q.price)

    def _chart_exit(self, now: datetime, t: Trade) -> Optional[str]:
        """'차트'·'눌림' 매도: 새 1분봉이 마감될 때마다 그 종목 KRX 1분봉을 받아 매도 음봉인지 본다 (1분에 한 번).
        차트(주도주 모양) = 몸통 직전 20봉 평균 3배·대금 2배 음봉, 눌림(눌림 돌파) = 5분선 아래 마감 + 몸통 직전 5봉 평균 2배 음봉."""
        minute = now.replace(second=0, microsecond=0, tzinfo=None)
        if self._chart_checked.get(t.id) == minute:
            return None
        self._chart_checked[t.id] = minute
        try:
            bars = [b for b in fetch_minute_bars(self.market.client, t.code, self.today, "KRX") if b["ts"] < minute]
        except Exception:
            logging.warning("차트 매도 1분봉 조회 실패 %s", t.code)
            return None
        buy_minute = t.buy_ts.replace(second=0, microsecond=0)
        return pullback_exit(bars, buy_minute) if t.mode == "눌림" else big_red_exit(bars, buy_minute)

    # ------------------------------------------------------------ 산 뒤 관리 R2~R6 (며칠 들고 가는 매매, hold_manage.py)
    def r2_codes(self) -> list[str]:
        """R2 대상: 전날 이전에 산 며칠 보유 매매 (지금 들고 있는 것)."""
        mine = [t.code for t in self.trades if t.status == "open" and t.mode in HOLD_MODES and t.date < self.today and t.buy_price]
        if self.accounts is not None:   # 매매별 가상 계좌 보유도 같이 다시 고름 (결과는 코드별이라 계좌가 self.r2 를 같이 봄)
            mine += [c for c in self.accounts.r2_codes() if c not in mine]
        return mine

    def _realized_today(self, before: Optional[time] = None) -> float:
        """오늘 실현 손익 (잔고 밖 가상 빼고, 전날 산 것도 오늘 팔았으면 포함). before 를 주면 그 시각 전에 판 것만."""
        return sum(net_pnl(t) or 0 for t in self.trades
                   if t.status == "closed" and not t.overflow and t.sell_ts and t.sell_ts.date() == self.today
                   and (before is None or t.sell_ts.time() < before))

    def _hold_manage(self, now: datetime, t: Trade, sess: str) -> None:
        """원래 매도 규칙으로 안 팔린 며칠 보유 매매: R3 손실 한도(R6 추가) → R5 나눠 익절(7️⃣) → R2 다시 고르기 → R4 시간 손절(7️⃣).
        하나가 실행되면 끝 (두 번 팔지 않음). 정규장 09:00~15:19 에만."""
        if sess != "real" or not (SESSION_OPEN <= now.time() < LIQUIDATE_AT) or t.status != "open" or not t.buy_price or t.mode not in HOLD_MODES:
            return
        try:
            q = self.market.quote(t.code, integrated=self._nxt(t))
            if not q or not q.price:
                return
            price = float(q.price)
            self.last_price[t.code] = q.price
            st = hold_manage.get_state(self.store.conn, t.id)
            base = st["base"] or t.buy_price
            act = hold_manage.loss_action(price, base, st["added"], paper=True)
            if act:                                                     # R3 (−20% → R6 추가 또는 매도, −33% → 전부 매도)
                kind, why = act
                if kind == "add":
                    blocked = self._hold_add(now, t, price, st)
                    if blocked is None:
                        return
                    why += f" — R6 추가 못 함({blocked}) → 매도"
                return self._sell(now, t, why)
            if t.mode == "추세":                                        # R5 +20·40·60% 에서 처음 수량의 1/4
                lvl = hold_manage.tp_step(price, t.buy_price, st["steps"])
                if lvl is not None:
                    return self._sell_part(now, t, price, lvl, st)
            r2 = self.r2.get(t.code) if t.date < self.today else None
            if r2 is not None and st["r2_date"] != self.today:          # R2 하루 한 번
                fails, text = r2
                st["r2_date"] = self.today
                hold_manage.put_state(self.store.conn, t.id, st)
                logging.info("R2 다시 고르기 %s: %s · 지금가 %s / 매수가 %s", t.name, text, f"{price:,.0f}", f"{t.buy_price:,.0f}")
                t.note = ((t.note + " · ") if t.note else "") + f"R2 {self.today:%m-%d} {text.split(' · ')[0]}"
                self._save(t)
                if len(fails) >= hold_manage.R2_FAILS and price < t.buy_price:
                    return self._sell(now, t, f"R2 다시 고르면 안 삼 — {', '.join(fails)} (지금가 {price:,.0f} < 매수가 {t.buy_price:,.0f})")
            why = self.hold_time_exit.get(t.id) if t.mode == "추세" else None   # R4 (스캐너 시작 때 일봉으로 판정)
            if why:
                return self._sell(now, t, why)
        except Exception:
            logging.exception("산 뒤 관리 확인 실패 %s", t.name)

    def _hold_add(self, now: datetime, t: Trade, price: float, st: dict) -> Optional[str]:
        """R6 사냥꾼 추가 (모의만): 처음 수량만큼 한 번 더 삼. 산 뒤 None, 못 사면 이유 (그러면 R3 대로 매도).
        🪃 _crash_add 처럼 가상은 기록만 합치고, 모의는 시장가 주문 뒤 수량·평균가를 추정으로 합침 (매도 때 _sell 이 계좌 보유로 다시 맞춤)."""
        if self.halted:
            return f"하루 손실 한도 -{self._loss_limit():.1%} 도달"
        if halt.halted():                 # ⏸ 추가 매수도 새 매수 — 막히면 R3 대로 매도
            return halt.SKIP_REASON
        if retired.kind_retired(t.kind):  # ⏹ 2026-12-05 사용자 '손실낸 22개 매매 모두를 빼줘' — 접은 매매는 추가 매수도 안 함 (막히면 R3 대로 매도)
            return retired.SKIP_REASON
        morning = self._realized_today(before=hold_manage.R7_AT)
        if morning < 0:
            return f"오늘 12:00 전 실현 손실 {morning:+,.0f}원 (R7)"
        add = t.qty
        if add < 1:
            return "수량 없음"
        if not t.virtual:
            cash = self.mock.cash()
            if cash < add * price:
                return f"주문 가능 금액 부족 ({cash:,}원 < {add * price:,.0f}원)"
            no = self.mock.market_order("buy", t.code, add)
            logging.info("R6 모의 추가 매수 주문 %s %s주 (주문 %s)", t.name, add, no)
        st["base"] = st["base"] or t.buy_price
        st["added"] = True
        hold_manage.put_state(self.store.conn, t.id, st)
        t.buy_price = (t.buy_price * t.qty + price * add) / (t.qty + add)
        t.qty += add
        t.note = ((t.note + " · ") if t.note else "") + f"R6 추가 {now:%m-%d %H:%M} {add}주 × {price:,.0f} (첫 매수가 {st['base']:,.0f})"
        self._save(t)
        self.notify(f"🟢 {'가상' if t.virtual else '모의'} 추가 매수 {t.name}({t.code}) {add}주 × 약 {price:,.0f}원 = {add * price / 1e4:,.0f}만 원 "
                    f"(R6 −20% 사냥꾼 추가, 이제 {t.qty}주 · 평균 {t.buy_price:,.0f}원)\n"
                    f"  [{t.kind}] 첫 매수가 {st['base']:,.0f}원 × 0.67 = {st['base'] * hold_manage.CUT_AT:,.0f}원 닿으면 전부 매도 (R3), 그 밖은 원래 매도 규칙")
        return None

    def _sell_part(self, now: datetime, t: Trade, price: float, lvl: float, st: dict) -> None:
        """R5 1/4 익절 — 처음 수량(t.qty)의 1/4, 남은 수량이 2주 안 되거나 1/4 이 남은 전부면 전부 매도. 먼저 판 수량·평균가는 part_qty·part_price 에 쌓음."""
        step = st["steps"] + 1
        if t.virtual:
            remaining = t.qty - (t.part_qty or 0)
        else:
            _, holdings = self.mock.account()
            held = holdings.get(t.code)
            if not held or not held[2]:
                return
            if (held[0] + (t.part_qty or 0), held[1]) != (t.qty, t.buy_price):   # R6 추가 등 체결 뒤 수량·평균가를 계좌에 맞춤
                t.qty, t.buy_price = held[0] + (t.part_qty or 0), held[1]
            remaining = min(held[0], held[2])
        n, all_ = hold_manage.tp_qty(t.qty, remaining)
        if all_:
            st["steps"] = step
            hold_manage.put_state(self.store.conn, t.id, st)
            return self._sell(now, t, f"R5 +{lvl:.0%} 나눠 익절 {step}단계 — 남은 {remaining}주 전부")
        px = float(price)
        if not t.virtual:
            try:
                order_no = self.mock.market_order("sell", t.code, n)
                px = self.mock.fill_price(order_no, t.code) or px
            except Exception as exc:
                logging.exception("R5 모의 1/4 매도 실패 %s", t.name)
                self.notify(f"⚠️ 모의 1/4 익절 실패 {t.name}({t.code}) — 다음 확인 때 다시 시도\n  {exc}"[:300])
                return
        old = t.part_qty or 0
        t.part_price = ((t.part_price or px) * old + px * n) / (old + n)
        t.part_qty = old + n
        st["steps"] = step
        hold_manage.put_state(self.store.conn, t.id, st)
        t.note = ((t.note + " · ") if t.note else "") + f"R5단계 {step} {now:%m-%d} {n}주 × {px:,.0f}"
        self._save(t)
        logging.info("R5 %s 1/4 익절 %s단계 %s주 × %s", t.name, step, n, px)
        self.notify(f"💰 {'가상' if t.virtual else '모의'} 1/4 익절 {t.name} {n}주 × {px:,.0f}원 ({px / t.buy_price - 1:+.1%}, R5 {step}단계 +{lvl:.0%}) — "
                    f"나머지 {t.qty - t.part_qty}주는 다음 단계 또는 20일선 이탈 매도")

    # ------------------------------------------------------------ 📏 변동성 돌파 (모의만)
    def _vb_watch(self, now: datetime, t: Trade) -> None:
        if t.date < self.today:
            return self._sell(now, t, f"{VB_LABEL} — 다음 날 09:00 시가 전량 매도")
        if now.time() >= LIQUIDATE_AT:
            return                                            # 15:19 에 팔지 않고 들고 넘어감
        q = self.market.quote(t.code, integrated=False)
        if not q:
            return
        self.last_price[t.code] = q.price
        if q.price > (t.peak or 0):
            t.peak = float(q.price)
            self._save(t)
        if t.stop and q.price < t.stop:
            return self._sell(now, t, f"{VB_LABEL} 손절 — 지금가 {q.price:,}원이 오늘 시가 {t.stop:,.0f}원 아래로 내려옴")

    # ------------------------------------------------------------ 🕯 하이킨아시 (모의만)
    def _ha_watch(self, now: datetime, t: Trade) -> None:
        if t.mode == "HA_D":
            why = self.ha_d_exit.get(t.id) if t.date < self.today else None
        else:
            hm = self.ha_m
            why = hm.exits.get(t.id) if hm is not None else None
        if why:
            return self._sell(now, t, why)
        q = self.market.quote(t.code, integrated=self._nxt(t))
        if not q or not q.price:
            return
        self.last_price[t.code] = q.price
        if t.stop and q.price <= t.stop:
            return self._sell(now, t, f"🕯 손절 — 20봉 최저가 {t.stop:,.0f} 닿음")
        tp = crash_tp(t.note)
        if tp and not t.part_qty and q.price >= tp:
            unit = "일봉" if t.mode == "HA_D" else "30분봉"
            return self._sell_half(now, t, q.price, q.price / t.buy_price - 1,
                                   f"손절 {t.stop:,.0f} 또는 {unit} 색이 보라로 바뀌면 전부 매도 (15:19 정리 없음)", frac=HA_TP_FRAC)

    # ------------------------------------------------------------ 🪃 급락 반등 (모의만)
    def _crash_route(self, now: datetime, code: str, name: str, source: str, s: Signal) -> bool:
        """🪃 신호 → True 면 새 거래로 삼(첫 매수). 한 종목 하루 거래 하나: 오늘 이미 🪃 로 샀으면 나머지 1/2 추가(C·D2)만 하고 False."""
        leg = crash_leg(source)
        mine = [x for x in self.trades if x.kind == CRASH_KIND and x.code == code and x.date == self.today and x.buy_ts]
        if not mine:
            if leg not in ("A", "C", "D1"):
                logging.info("🪃 %s %s: 첫 1/2 없이 온 %s 신호 — 안 삼", name, s.ts.strftime("%H:%M"), leg)
                return False
            return True
        t = mine[-1]
        if t.status == "open" and leg in CRASH_SECOND and CRASH_HALF in (t.note or "") and CRASH_ADD not in (t.note or "") and not t.part_qty:
            try:
                self._crash_add(now, t, s, leg)
            except Exception as exc:
                logging.exception("🪃 추가 매수 실패 %s", name)
                self.notify(f"⚠️ 모의 추가 매수 실패 {name}({code}) [🪃 급락 반등 {leg}] — {exc}"[:300])
        else:
            logging.info("🪃 %s %s %s: 오늘 이미 🪃 거래 있음(%s, %s) — 하루 한 번", name, s.ts.strftime("%H:%M"), leg, t.status, (t.note or "")[:60])
        return False

    def _crash_add(self, now: datetime, t: Trade, s: Signal, leg: str) -> None:
        """🪃 나머지 1/2 — 첫 매수와 같은 금액을 더 삼. 가상은 기록만 합치고, 모의는 시장가 주문 뒤 수량·평균가를 추정으로 합침
        (실제 체결 수량·평균가는 매도 때 _sell 이 계좌 보유로 다시 맞춤)."""
        q = self.market.quote(t.code, integrated=False)
        price = q.price if q else None
        why = None
        if not price:
            why = "시세 조회 실패"
        elif price > s.price * (1 + MAX_CHASE):
            why = f"현재가 {price:,}원이 신호가보다 {price / s.price - 1:+.1%} — 추격 안 함"
        elif not (SESSION_OPEN <= now.time() < LIQUIDATE_AT):
            why = "정규장 밖"
        add = order_qty(price, int(t.qty * t.buy_price)) if price else 0
        if why is None:
            why = self._merge_add(now, t, float(price), add, f"{CRASH_ADD} {leg} {s.ts:%H:%M} {add}주 × {price:,}", "나머지 1/2",
                                  lambda: f"[🪃 급락 반등 {leg} {s.ts:%H:%M}] {_crash_how(t)}\n  포착: {(s.reason or '')[:300]}")
        if why:
            logging.info("🪃 추가 매수 건너뜀 %s [%s]: %s", t.name, leg, why)
            t.note = (t.note or "") + f" · 🪃 {leg} 추가 못 함({why[:40]})"
            self._save(t)

    def _merge_add(self, now: datetime, t: Trade, price: float, add: int, tag: str, head: str, tail: Callable[[], str]) -> Optional[str]:
        """같은 거래 한 줄에 add 주를 더 삼 (🪃 나머지 1/2 · 🐢 추가 단위 공용). 산 뒤 None, 못 사면 이유.
        가상은 기록만 합치고, 모의는 시장가 주문 뒤 수량·평균가를 추정으로 합침 (실제 체결 수량·평균가는 매도 때 _sell 이 계좌 보유로 다시 맞춤)."""
        if add < 1:
            return "수량 없음"
        if not t.virtual:
            cash = self.mock.cash()
            if cash < add * price:
                return f"주문 가능 금액 부족 ({cash:,}원 < {add * price:,.0f}원)"
            no = self.mock.market_order("buy", t.code, add)
            logging.info("모의 추가 매수 주문 [%s] %s %s주 (주문 %s)", t.kind, t.name, add, no)
        t.buy_price = (t.buy_price * t.qty + price * add) / (t.qty + add)
        t.qty += add
        t.note = (t.note or "") + f" · {tag}"
        self.last_price[t.code] = price
        self._save(t)
        self.notify(f"🟢 {'가상' if t.virtual else '모의'} 추가 매수 {t.name}({t.code}) {add}주 × 약 {price:,.0f}원 = {add * price / 1e4:,.0f}만 원 "
                    f"({head}, 이제 {t.qty}주 · 평균 {t.buy_price:,.0f}원)\n  {tail()}")
        return None

    # ------------------------------------------------------------ 🐢 터틀 돌파 (모의만)
    def _turtle_balance(self) -> float:
        """🐢 매매별 가상 계좌 잔고 (끝난 매매 손익 기준) — 키움 모의도 이 계좌로 단위 금액을 줄임."""
        return self.accounts.balance(TURTLE_KIND) if self.accounts is not None else ACCOUNT_START

    def _turtle_shrink(self) -> tuple[float, str]:
        bal = self._turtle_balance()
        f, steps = turtle.shrink(bal, ACCOUNT_START)
        return f, (f"🐢 계좌 {bal / 1e4:,.0f}만(−10% {steps}번) → 단위 {f:.2f}배" if steps else "")

    def _turtle_unit_budget(self) -> float:
        """🐢 추가 1단위 금액 = 5만 원 × 계좌 축소 × Nada 축소(키움 모의 기존 금액 규칙: 그날 −2%·주간 −3% 면 절반)."""
        nada = 1.0
        if self.asset_start:
            day = self._day_pnl()
            if day <= -self.asset_start * NADA_DAY_DD or self.week_prior + day <= -self.asset_start * NADA_WEEK_DD:
                nada = 0.5
        return turtle.UNIT_WON * self._turtle_shrink()[0] * nada

    def _turtle_sector_skip(self, code: str, skip: Optional[str] = None, more: int = 1) -> Optional[str]:
        """같은 네이버 업종 합계 6단위 한도 (이 계좌 안의 🐢 보유 기준, skip = 지금 추가하려는 거래 — more 에 그 거래 단위를 넣어 셈)."""
        tx = self.turtle_ctx
        sec = tx.sector if tx is not None else (lambda c: f"종목 {c}")
        sector = sec(code)
        have = sum(turtle.parse(x.note, x.buy_price)["units"] for x in self.active()
                   if x.kind == TURTLE_KIND and x.id != skip and sec(x.code) == sector)
        if have + more > turtle.SECTOR_UNITS:
            return f"🐢 같은 업종 '{sector}' 합계 {turtle.SECTOR_UNITS}단위 한도 (지금 {have + more - 1}단위)"
        return None

    def _turtle_how(self, t: Trade, s: Signal) -> str:
        n = (s.level - s.stop) / turtle.STOP_N
        entry = turtle.entry_of(t.source)
        tx = self.turtle_ctx
        return turtle.plan_text(entry, s.level, n, tx.exit_line(t.code, entry) if tx is not None else None)

    def _turtle_watch(self, now: datetime, t: Trade) -> None:
        """🐢 09:00~15:19: 지금가 ≤ 손절선 → 전부 매도, < 10일(55일 진입은 20일) 최저가 → 전부 매도, ≥ 마지막 산 값 + ½N → 1단위 추가 (최대 4)."""
        if not (SESSION_OPEN <= now.time() < LIQUIDATE_AT):
            return                                            # 15:19 정리 없이 들고 감, 동시호가·NXT 시간엔 판정 안 함
        q = self.market.quote(t.code, integrated=False)
        if not q or not q.price:
            return
        price = float(q.price)
        self.last_price[t.code] = q.price
        if price > (t.peak or 0):
            t.peak = price
            self._save(t)
        st = turtle.parse(t.note, t.buy_price)
        if t.stop and price <= t.stop:
            return self._sell(now, t, f"{TURTLE_LABEL} 손절 — 지금가 {price:,.0f}원 ≤ 손절선 {t.stop:,.0f}원(마지막 산 값 {st['last'] or 0:,.0f} − 2N, {st['units']}단위)")
        tx = self.turtle_ctx
        ex = tx.exit_line(t.code, st["entry"]) if tx is not None else None
        days = turtle.EXIT_DAYS.get(st["entry"], 10)
        if ex and price < ex:
            return self._sell(now, t, f"{TURTLE_LABEL} {days}일 최저가 이탈 — 지금가 {price:,.0f}원 < {days}일 최저가 {ex:,.0f}원 ({st['entry']}일 진입, {st['units']}단위)")
        n, last = st["n"], st["last"]
        if n and last and st["units"] < turtle.MAX_UNITS and price >= turtle.add_line(last, n):
            self._turtle_add(now, t, price, st)

    def _turtle_add(self, now: datetime, t: Trade, price: float, st: dict) -> None:
        """🐢 1단위 추가 (🪃 와 같은 _merge_add). 하루 손실 한도·업종 6단위·돈이 안 되면 이번엔 안 삼 (다음 확인 때 다시 봄)."""
        units, n = st["units"] + 1, st["n"]
        if self.halted:
            why = f"하루 손실 한도 -{self._loss_limit():.1%} 도달"
        elif halt.halted():               # ⏸ 🐢 단위 추가도 새 매수 — 손절선·최저가 이탈 매도는 그대로
            why = halt.SKIP_REASON
        elif retired.kind_retired(t.kind):   # ⏹ 2026-12-05 사용자 '손실낸 22개 매매 모두를 빼줘' — 🐢 터틀 돌파는 접음: 단위 추가 안 함, 손절선·최저가 이탈 매도는 그대로
            why = retired.SKIP_REASON
        else:
            why = self._turtle_sector_skip(t.code, skip=t.id, more=units)
        add = turtle.unit_qty(price, self._turtle_unit_budget(), n, self._turtle_balance())
        if why is None:
            why = self._merge_add(now, t, price, add, turtle.add_tag(units, now, add, price), f"🐢 {units}단위째",
                                  lambda: f"[{TURTLE_LABEL} {st['entry']}일] 마지막 산 값 {st['last']:,.0f} + ½N {turtle.ADD_N * n:,.0f} 넘음 · "
                                          f"손절선 {turtle.stop_line(price, n):,.0f}원(이 값 − 2N)으로 올림"
                                          + (f" · 다음 추가 {turtle.add_line(price, n):,.0f}원" if units < turtle.MAX_UNITS else " · 최대 4단위 다 참"))
        if why:
            key = (t.id, now.replace(second=0, microsecond=0))
            if getattr(self, "_turtle_add_logged", None) != key:   # 15초마다 같은 줄이 쌓이지 않게 1분에 한 번만
                self._turtle_add_logged = key
                logging.info("🐢 추가 매수 못 함 %s %s단위째: %s", t.name, units, why)
            return
        t.stop = turtle.stop_line(price, n)
        self._save(t)
        logging.info("🐢 추가 매수 [%s] %s %s단위째 %s주 × %s — 손절선 %s", "가상" if t.virtual else "모의", t.name, units, add, f"{price:,.0f}", f"{t.stop:,.0f}")

    def _crash_watch(self, now: datetime, t: Trade) -> None:
        if t.date < self.today:
            return self._sell(now, t, "전날 남은 물량 정리")
        if now.time() >= CRASH_EXIT_AT:
            return self._sell(now, t, f"🪃 {CRASH_EXIT_AT:%H:%M} 정리 (밤 넘기지 않음)")
        q = self.market.quote(t.code, integrated=False)
        if not q or not q.price:
            return
        self.last_price[t.code] = q.price
        if t.stop and q.price <= t.stop:
            return self._sell(now, t, f"손절 — 급락 저점 −0.5% {t.stop:,.0f} 닿음")
        tp = crash_tp(t.note)
        if tp and not t.part_qty and q.price >= tp:
            return self._sell_half(now, t, q.price, q.price / t.buy_price - 1,
                                   f"1분봉 5개 연속 VWAP 아래 마감·손절 {t.stop:,.0f}·{CRASH_EXIT_AT:%H:%M} 정리", frac=CRASH_TP_FRAC)
        if t.part_qty or not tp:                          # 남은 물량: 30% 익절 뒤(익절선 없으면 처음부터) VWAP 규칙
            why = self._crash_vwap(now, t)
            if why:
                return self._sell(now, t, why)

    def _crash_vwap(self, now: datetime, t: Trade) -> Optional[str]:
        """real.vwap_break 와 같은 규칙: 매수 10분 뒤 봉부터 KRX 1분봉 5개 연속 VWAP 아래 마감 (1분에 한 번만 조회)."""
        minute = now.replace(second=0, microsecond=0, tzinfo=None)
        if self._chart_checked.get(t.id) == minute:
            return None
        self._chart_checked[t.id] = minute
        from kiwoom_trading.execution.real import vwap_break
        try:
            bars = fetch_minute_bars(self.market.client, t.code, self.today, "KRX")
        except Exception:
            logging.warning("🪃 VWAP 1분봉 조회 실패 %s", t.code)
            return None
        return vwap_break(bars, t.buy_ts.replace(second=0, microsecond=0), now)

    def _sell_half(self, now: datetime, t: Trade, price: float, tp: float = HALF_TP, rest: str = "", frac: float = 0.5) -> None:
        """절반 매도 ('반반' +2%, 1️⃣ +7%) — frac 를 주면 그 비율 (🪃 30%). 1주뿐이면 전부 판다. 나머지는 rest 설명대로 (기본: 원래 손절가 또는 15:19 정리)."""
        part_name = "절반" if frac == 0.5 else f"{frac:.0%}"
        if t.virtual:
            if t.qty < 2:
                return self._sell(now, t, f"익절 +{tp:.1%}" if frac != 0.5 else f"익절 +{tp:.0%}")
            t.part_qty, t.part_price = max(1, int(t.qty * frac)), float(price)
        else:
            try:
                _, holdings = self.mock.account()
                held = holdings.get(t.code)
                if not held or not held[2]:
                    return
                if held[0] < 2:
                    return self._sell(now, t, f"익절 +{tp:.0%} (1주라 전부)")
                half = max(1, int(held[0] * frac))
                order_no = self.mock.market_order("sell", t.code, half)
                t.part_qty, t.part_order_no = half, order_no
                t.part_price = self.mock.fill_price(order_no, t.code) or float(price)
            except Exception as exc:
                logging.exception("모의 절반 매도 실패 %s", t.name)
                self.notify(f"⚠️ 모의 절반 매도 실패 {t.name}({t.code}) — 다음 확인 때 다시 시도\n  {exc}"[:300])
                return
        self._save(t)
        logging.info("%s %s 매도 %s %s주 × %s", "가상" if t.virtual else "모의", part_name, t.name, t.part_qty, t.part_price)
        self.notify(f"💰 {'가상' if t.virtual else '모의'} {part_name} 익절 {t.name} {t.part_qty}주 × {t.part_price:,.0f}원 "
                    f"({t.part_price / t.buy_price - 1:+.1%}) — 나머지 {t.qty - t.part_qty}주는 " + (rest or (f"손절 {t.stop:,.0f}원 또는 15:19 정리" if t.stop else "15:19 정리")))

    def _sell(self, now: datetime, t: Trade, reason: str) -> None:
        try:   # 매도 직전 시세: 실주문은 체결가를 못 받을 때 쓸 추정가, 가상은 이 값이 체결가
            q = self.market.quote(t.code, integrated=self._nxt(t))
            if q:
                self.last_price[t.code] = q.price
        except Exception:
            logging.warning("매도 전 시세 조회 실패 %s", t.code)
        if t.virtual:
            if t.code not in self.last_price:
                return                                  # 다음 확인 때 다시
            t.status, t.sell_ts, t.sell_reason = "closed", now.replace(tzinfo=None), reason
            t.sell_price = float(self.last_price[t.code])
            self._save(t)
            self._notify_closed(t)
            return
        try:
            _, holdings = self.mock.account()
            held = holdings.get(t.code)
            if not held or not held[2]:
                # 보유가 없으면 이미 팔렸고, 매도 가능 수량이 0 이면 앞서 낸 매도 주문이 아직 걸려 있다
                # (2026-10-16 아모레퍼시픽: 동시호가 중 재주문 → '매도가능수량 부족' 반복).
                # 새로 주문하지 않고 체결 확인(_reconcile)으로 넘긴다.
                if t.status != "selling":
                    t.status, t.sell_ts, t.sell_reason = "selling", now.replace(tzinfo=None), reason
                    self._save(t)
                    logging.info("모의 매도 대기 %s: %s", t.name, "이미 팔림" if not held else "앞선 매도 주문 체결 대기")
                return
            qty = held[2]
            if (held[0] + t.part_qty, held[1]) != (t.qty, t.buy_price):   # 체결 확인 뒤 늘어난 수량·바뀐 평균 단가를 기록에 맞춘다 (먼저 판 절반 포함)
                logging.info("모의 보유 수량 보정 %s: %s주 × %s → %s주 × %s", t.name, t.qty, t.buy_price, held[0] + t.part_qty, held[1])
                t.qty, t.buy_price = held[0] + t.part_qty, held[1]
            t.sell_order_no = self.mock.market_order("sell", t.code, qty)
        except Exception as exc:
            logging.exception("모의 매도 주문 실패 %s", t.name)
            t.note = f"매도 오류: {exc}"[:300]
            self._save(t)
            self.notify(f"⚠️ 모의 매도 실패 {t.name}({t.code}) — {reason}, 다음 확인 때 다시 시도\n  {t.note}")
            return
        t.status, t.sell_ts, t.sell_reason = "selling", now.replace(tzinfo=None), reason
        self._save(t)
        logging.info("모의 매도 주문 %s %s주 (%s, 주문 %s)", t.name, qty, reason, t.sell_order_no)

    def _reconcile(self, now: datetime) -> None:
        """주문 체결 확인: 매수 → 계좌 보유 수량·매입단가, 매도 → 보유 사라짐 + 체결가."""
        _, holdings = self.mock.account()
        naive = now.replace(tzinfo=None)
        for t in [x for x in self.trades if x.status in ("ordered", "selling")]:
            held = holdings.get(t.code)
            if t.status == "ordered":
                timed_out = (naive - t.buy_ts).total_seconds() > FILL_TIMEOUT_SEC
                if held and held[0] < t.qty and not timed_out:
                    continue   # 주문 수량보다 적게 잡히면(일부 체결·잔고 반영 지연) 다 찰 때까지 기다린다 (2026-10-16 하나마이크론 24주 → 2주 기록)
                if held:
                    t.qty, t.buy_price = held[0], held[1]
                    t.peak = t.buy_price
                    if t.mode == "추적":
                        t.stop = t.buy_price * (1 - STRONG_STOP)
                    if t.kind == ALIGN_KIND:
                        t.stop = t.buy_price * (1 - ALIGN_STOP)   # 🪜 손절 = 실제 체결가 −3%
                    from kiwoom_trading.execution.real import PLAYS as REAL_PLAYS
                    sl = REAL_PLAYS.get(t.kind, (None, None, None))[2]
                    if t.kind == TURTLE_KIND:   # 🐢 손절선 = 실제 체결가 − 2N
                        n = turtle.parse(t.note, t.buy_price)["n"]
                        if n:
                            t.stop = turtle.stop_line(t.buy_price, n)
                    if sl and t.mode != "추적":   # 실전처럼 손절선을 체결가 기준으로 (2026-11-10 사용자 '모두 다 해줘' — 신호가 기준이라 실전·모의 손절이 갈렸음)
                        t.stop = t.buy_price * (1 - sl)
                    t.status = "open"
                    self.notify(f"✅ 모의 매수 체결 {t.name} {t.qty}주 × {t.buy_price:,.0f}원, " + (f"손절 {t.stop:,.0f}원" if t.stop else "손절 없음")
                                + (f" [{VB_LABEL}, 기준선 대비 {t.buy_price / t.signal_price - 1:+.2%}]" if t.kind == VB_KIND and t.signal_price else ""))   # 📅 자사주 신탁은 손절 없음 (11-11 None 서식 오류)
                elif timed_out:
                    t.status, t.note = "failed", "5분 안에 체결 확인 안 됨"
                    self.notify(f"⚠️ 모의 매수 미체결 {t.name} — {t.note}")
            elif not held:
                t.sell_price = (self.mock.fill_price(t.sell_order_no, t.code) if t.sell_order_no else None) or self.last_price.get(t.code)
                if t.part_order_no:   # 절반 매도 체결가를 다시 확인 (주문 직후엔 체결 내역이 늦게 잡힐 수 있다)
                    t.part_price = self.mock.fill_price(t.part_order_no, t.code) or t.part_price
                t.status = "closed"
                self._notify_closed(t)
            elif held[2] and (naive - t.sell_ts).total_seconds() > FILL_TIMEOUT_SEC:
                # 매도 가능 수량이 다시 생겼다 = 주문이 취소·거부됐다 → 다시 감시해 다음 확인 때 재주문.
                # 매도 가능 0 이면 주문이 아직 걸려 있으니(15:20~15:30 동시호가 등) 체결될 때까지 기다린다.
                t.status = "open"
                t.note = "매도 미체결 — 재시도"
            self._save(t)

    def _notify_closed(self, t: Trade) -> None:
        pnl, ret = net_pnl(t), net_ret(t)
        icon = "🔴" if (pnl or 0) < 0 else "🔵"
        price = f"{t.sell_price:,.0f}원" if t.sell_price else "체결가 확인 안 됨"
        result = f"{_pct(ret)}% ({pnl:+,.0f}원, 비용 0.25% 포함)" if pnl is not None else "손익 계산 불가"
        part = f" (먼저 판 {t.part_qty}주 × {t.part_price:,.0f}원 포함)" if t.part_qty and t.part_price else ""
        self.notify(f"{icon} {'가상' if t.virtual else '모의'} 매도 {t.name} {t.qty - t.part_qty}주 × {price} — {t.sell_reason}{part}\n"
                    f"  매수 {t.buy_price:,.0f}원 → {result}")

    def _loss_limit(self) -> float:
        return CONSERVATIVE_LOSS_LIMIT if self.regime is not None and self.regime.strong_down else DAILY_LOSS_LIMIT

    def _day_pnl(self) -> float:
        """오늘 실현 + 평가 손익 (추정 비용 0.25% 차감)."""
        today = [t for t in self.trades if t.date == self.today and t.buy_price and not t.overflow]
        return sum((net_pnl(t) or 0) if t.status == "closed" else (net_pnl(t, self.last_price.get(t.code)) or 0) for t in today)

    def _trend_keep(self, now: datetime, used: float) -> float:
        """다른 매매가 남겨 둘 ⑦ 몫. 오늘 ⑦ 매수 대상이 있고 ⑦ 매수 시간(09:00~09:30) 안일 때만 남긴다 —
        대상이 없거나 시간이 지나면 ⑦ 은 오늘 더 못 사므로 다른 매매에 풀어 쓴다 (2026-10-27 사용자 '제안대로')."""
        if not self.trend_picks or now.time() > TREND_BUY_END:
            return 0.0
        return max(0.0, TREND_POOL - used)

    def _trend_used(self) -> float:
        """⑦ 주도주 추세로 들고 있는(주문 중 포함) 원금 합계."""
        return sum((x.buy_price or x.signal_price or 0) * x.qty for x in self._held() if x.kind == TREND_KIND)

    def _center_used(self) -> float:
        """📍 중심선으로 모의 계좌에 들고 있는(주문 중 포함) 원금 합계. 잔고 밖 가상과 09:00 에 파는 중인 것은 뺌."""
        return sum((x.buy_price or x.signal_price or 0) * x.qty for x in self._held() if x.kind == CENTER_KIND and x.status != "selling")

    def _align_used(self) -> float:
        """🪜 애프터 정배열로 모의 계좌에 들고 있는(주문 중 포함) 원금 합계. 잔고 밖 가상과 09:00 에 파는 중인 것은 뺌."""
        return sum((x.buy_price or x.signal_price or 0) * x.qty for x in self._held() if x.kind == ALIGN_KIND and x.status != "selling")

    def _reclaim_used(self) -> float:
        """🔁 시가 탈환으로 모의 계좌에 들고 있는(주문 중 포함) 원금 합계. 잔고 밖 가상과 09:00 에 파는 중인 전날 몫은 뺌."""
        return sum((x.buy_price or x.signal_price or 0) * x.qty for x in self._held() if x.kind == RECLAIM_KIND and x.status != "selling")

    def _nada_factor(self, t: Trade) -> tuple[float, str]:
        """Nada 손실 관리 → (매수 금액 배수, 이유). 드로다운 절반 × 오늘 손실 종목 재매수 절반."""
        factor, why = 1.0, []
        if self.asset_start:
            day = self._day_pnl()
            week = self.week_prior + day
            if day <= -self.asset_start * NADA_DAY_DD:
                why.append(f"오늘 손익 {day / self.asset_start:+.1%} (−{NADA_DAY_DD:.0%} 부터 절반)")
            elif week <= -self.asset_start * NADA_WEEK_DD:
                why.append(f"이번 주 손익 {week / self.asset_start:+.1%} (−{NADA_WEEK_DD:.0%} 부터 절반)")
            if why:
                factor /= 2
        if any(x.code == t.code and x.date == self.today and x.status == "closed" and (net_pnl(x) or 0) < 0 for x in self.trades):
            factor /= 2
            why.append("오늘 손실로 끝난 종목 다시 매수")
        return factor, " · ".join(why)

    def _check_halt(self) -> None:
        if self.halted or not self.asset_start:
            return
        pnl = self._day_pnl()
        if pnl <= -self.asset_start * self._loss_limit():
            self.halted = True
            self.notify(f"⛔ 모의투자 하루 손실 한도 도달 ({pnl:+,.0f}원) — 오늘은 새로 사지 않습니다 (보유 종목 매도 규칙은 계속)")

    # ------------------------------------------------------------ 리포트
    def send_report(self, now: datetime, final: bool = True) -> None:
        """final=False: 15:40 정규장 마감 리포트, True: 19:55 최종 리포트."""
        if halt.halted() and not self._touched_today():   # ⏸ 멈춤 중엔 정리 중인 보유(오늘 들고 있었거나 판 건)가 있을 때만 보냄
            column = "reported" if final else "reported_close"
            self.store.conn.execute(f"UPDATE paper_days SET {column} = true WHERE date = ?", [self.today])
            if final:
                self.reported = True
            else:
                self.reported_close = True
            logging.info("모의투자 %s 리포트 안 보냄 — %s, 정리 중 보유 없음", "최종" if final else "정규장 마감", halt.SKIP_REASON)
            return
        try:
            asset, _ = self.mock.account()
        except Exception:
            logging.exception("모의 계좌 조회 실패 (리포트는 기록만으로 작성)")
            asset = None
        if asset:
            self.store.conn.execute("UPDATE paper_days SET asset_end = ? WHERE date = ?", [asset, self.today])
        for msg in build_report(self.store, self.today, final):
            self.notify(msg)
        column = "reported" if final else "reported_close"
        self.store.conn.execute(f"UPDATE paper_days SET {column} = true WHERE date = ?", [self.today])
        if final:
            self.reported = True
        else:
            self.reported_close = True
        logging.info("모의투자 %s 리포트 전송", "최종" if final else "정규장 마감")

    def _touched_today(self) -> bool:
        """오늘 들고 있었거나 판 모의·가상 매매가 있는가 (키움 모의 + 매매별 가상 계좌)."""
        acct = list(self.accounts.trades) if self.accounts is not None else []
        return any(t.status in ACTIVE or (t.sell_ts is not None and t.sell_ts.date() == self.today) or (t.buy_ts is not None and t.buy_ts.date() == self.today)
                   for t in list(self.trades) + acct)

    def status_message(self) -> str:
        """'정리' 명령에 붙이는 현재 보유 현황."""
        held = [t for t in self.active() if t.buy_price]
        if not held:
            done = [t for t in self.trades if t.date == self.today and t.status == "closed"]
            pnl = sum(net_pnl(t) or 0 for t in done)
            return f"💼 모의투자: 보유 없음 · 오늘 청산 {len(done)}건 {pnl:+,.0f}원"
        rows = []
        for t in held:
            px = self.last_price.get(t.code)
            rows.append((t.buy_ts.strftime("%H:%M") if t.buy_ts else "", t.name,
                         _pct(px / t.buy_price - 1 if px else None), f"{t.stop:,.0f}" if t.stop else "-"))
        return f"💼 모의투자 보유 {len(held)}종목" + _table(rows, ("매수", "종목", "현재%", "손절가"), (5, 14, 6, 9))


# ---------------------------------------------------------------- 매매별 가상 계좌 (2026-11-14 사용자 승인)
# 키움 모의 계좌 하나를 여러 매매가 나눠 써서 돈·보유 한도·다른 매매가 먼저 산 종목 때문에 못 산 신호가 많았음(427건).
# 키움 모의 매매는 그대로 두고, 모든 모의 매수 신호를 매매마다 따로 둔 100만 원 가상 계좌에도 같은 규칙으로 적음.
# 체결 = 신호 때 현재가(잔고 밖 가상과 같은 방식, 주문 없음), 매도 = 그 매매의 모의 매도 규칙 그대로(_watch 재사용), 비용 0.25%.
# 계좌 안에서만 돈·자리를 보고, 다른 매매가 같은 종목을 들고 있어도 막지 않음. 텔레그램 알림 없음 — 19:55 최종 리포트에 표 한 덩어리.
ACCOUNT_START = 1_000_000      # 매매 하나당 시작 금액
ACCOUNT_PER_STOCK = 200_000    # 종목당 금액 = 계좌의 1/5 (키움 모의는 1천만 계좌에 종목당 100만 = 1/10)
ACCOUNT_MAX_POS = 5            # 계좌당 동시 보유 종목 수
ACCOUNT_DDL = f"""CREATE TABLE IF NOT EXISTS {ACCOUNT_TABLE} (   -- 매매별 가상 계좌 (kind 하나 = 계좌 하나, paper_trades 와 같은 칸)
    id VARCHAR PRIMARY KEY, date DATE, code VARCHAR, name VARCHAR, kind VARCHAR, source VARCHAR, signal_ts TIMESTAMP, signal_price DOUBLE,
    flow_mult DOUBLE, mode VARCHAR, status VARCHAR, qty INTEGER, buy_ts TIMESTAMP, buy_order_no VARCHAR, buy_price DOUBLE, stop DOUBLE,
    peak DOUBLE, sell_ts TIMESTAMP, sell_order_no VARCHAR, sell_price DOUBLE, sell_reason VARCHAR, note VARCHAR,
    virtual BOOLEAN DEFAULT false, part_qty INTEGER DEFAULT 0, part_price DOUBLE, part_order_no VARCHAR, overflow BOOLEAN DEFAULT false)"""


def _parent_attr(name: str, empty=None):
    return property(lambda self: getattr(self.parent, name, None) or (empty() if empty else None))


class AccountTrader(PaperTrader):
    """매매별 가상 계좌 — PaperTrader 의 신호 받기·규칙 검사·매도 감시를 그대로 쓰고, 주문·계좌·알림만 뺌.
    시장 분위기·🌀 무너지는 국면·엄격 선정·☕ 카페 종목 같은 규칙과 매도 판단 재료(켈·하이킨아시·20일선·R2·R4)는 키움 모의(parent) 것을 같이 봄."""
    TABLE = ACCOUNT_TABLE
    ID_PREFIX = "A:"
    mock_off = ()          # 3️⃣ 막힌 고점 돌파는 '아침 현금을 먼저 차지' 해서 모의에서 뺐던 것 — 계좌가 따로라 여기선 삼

    regime = _parent_attr("regime")
    fractal = _parent_attr("fractal")
    strict = _parent_attr("strict")
    prev_flow = _parent_attr("prev_flow", dict)
    lead_now = _parent_attr("lead_now", dict)
    trend_picks = _parent_attr("trend_picks", int)
    kell_d_exit = _parent_attr("kell_d_exit", dict)
    kell_m = _parent_attr("kell_m")
    ha_d_exit = _parent_attr("ha_d_exit", dict)
    ha_m = _parent_attr("ha_m")
    trend_exit = _parent_attr("trend_exit", dict)
    hold_time_exit = _parent_attr("hold_time_exit", dict)
    r2 = _parent_attr("r2", dict)
    turtle_ctx = _parent_attr("turtle_ctx")   # 🐢 선·업종 (TurtleContext)

    def __init__(self, parent: PaperTrader) -> None:   # super().__init__ 은 모의 서버 계좌를 읽으므로 부르지 않음
        self.parent = parent
        self.mock = None
        self.market, self.store, self.today = parent.market, parent.store, parent.today
        self.notify = lambda text: None
        self.accounts = None
        self.halted = False
        self.asset_start = None
        self.week_prior = 0.0
        self.reported = self.reported_close = True
        self.last_price: dict[str, float] = {}
        self._last_tick = 0.0
        self._chart_checked: dict[str, datetime] = {}
        self.store.conn.execute(ACCOUNT_DDL)
        self.trades = load_trades(self.store, "date = ? OR status IN ('ordered', 'open', 'selling')", [self.today], self.TABLE)
        ids = {t.id for t in self.trades}
        self.base_realized: dict[str, float] = {}
        for t in load_trades(self.store, "status = 'closed'", [], self.TABLE):
            if t.id not in ids:
                self.base_realized[t.kind] = self.base_realized.get(t.kind, 0.0) + (net_pnl(t) or 0)
        logging.info("매매별 가상 계좌 준비: %s개 계좌 · 보유 %s건 · 오늘 기록 %s건", len(set(self.base_realized) | {t.kind for t in self.trades}),
                     len(self.active()), sum(1 for t in self.trades if t.date == self.today))

    # ------------------------------------------------------------ 계좌
    def balance(self, kind: str) -> float:
        """시작 금액 + 끝난 매매 손익 (들고 있는 것의 평가 손익은 뺌)."""
        return ACCOUNT_START + self.base_realized.get(kind, 0.0) + sum(net_pnl(t) or 0 for t in self.trades if t.kind == kind and t.status == "closed")

    def cash(self, kind: str) -> float:
        """그 매매 계좌에서 지금 쓸 수 있는 돈 = 잔고 − 들고 있는 종목 산 금액."""
        return self.balance(kind) - sum((t.buy_price or 0) * t.qty for t in self.active() if t.kind == kind)

    def _held(self) -> list[Trade]:
        return self.active()

    def _slot_skip(self, t: Trade) -> Optional[str]:
        mine = [x for x in self.active() if x.kind == t.kind]
        if any(x.code == t.code for x in mine):
            return "이미 보유 중 (이 매매 계좌)"
        if len(mine) >= ACCOUNT_MAX_POS:
            return f"계좌 최대 {ACCOUNT_MAX_POS}종목 보유 중"
        if t.kind == TURTLE_KIND:
            return self._turtle_sector_skip(t.code)
        return None

    def _turtle_balance(self) -> float:
        return self.balance(TURTLE_KIND)

    def _turtle_unit_budget(self) -> float:
        """🐢 가상 계좌 1단위 = 5만 원 × 계좌 축소 (Nada 없음 — 계좌 안에서만 봄)."""
        return turtle.UNIT_WON * self._turtle_shrink()[0]

    def _turtle_add(self, now: datetime, t: Trade, price: float, st: dict) -> None:
        add = turtle.unit_qty(price, self._turtle_unit_budget(), st["n"], self._turtle_balance())
        if self.cash(t.kind) < add * price:
            key = (t.id, now.replace(second=0, microsecond=0))
            if getattr(self, "_turtle_add_logged", None) != key:
                self._turtle_add_logged = key
                logging.info("매매별 계좌 🐢 추가 못 함 %s: 계좌 돈 부족 (%s원 < %s원)", t.name, f"{self.cash(t.kind):,.0f}", f"{add * price:,.0f}")
            return
        super()._turtle_add(now, t, price, st)

    def _realized_today(self, before: Optional[time] = None) -> float:
        return sum(net_pnl(t) or 0 for t in self.trades if t.status == "closed" and t.sell_ts and t.sell_ts.date() == self.today
                   and (before is None or t.sell_ts.time() < before))

    def _check_halt(self) -> None:
        return None

    # ------------------------------------------------------------ 매수 (주문 없음)
    def _buy(self, now: datetime, t: Trade, s: Signal) -> None:
        sess = session(now.time())
        t.virtual = sess != "real"     # 규칙 검사가 NXT 가상 여부를 봄 (키움 모의와 같은 판단)
        reason = self._skip_reason(now, t) or strict_select.skip_reason(self.strict, t.kind, t.code, s.reason, strict_select.PLAN_A)
        price = None
        if reason is None:
            q = self.market.quote(t.code, integrated=t.virtual)
            price = q.price if q else None
            if not price:
                reason = "시세 조회 실패"
            elif t.kind == RECLAIM_KIND and (not s.stop or price <= s.stop):
                reason = "이미 흔들기 저가(손절선) 아래"
            elif t.kind == UP_KIND and _prev_gain(q) > UP_MAX_PREV_GAIN:
                reason = f"전일 대비 {_prev_gain(q):+.1%} — 이미 많이 오름 ({UP_KIND}는 +{UP_MAX_PREV_GAIN:.0%}까지)"
            elif t.kind != UP_KIND and price > s.price * (1 + MAX_CHASE):
                reason = f"현재가 {price:,}원이 신호가보다 {price / s.price - 1:+.1%} — 추격 안 함"
        if reason is None:
            if t.kind == UP_KIND:
                t.stop = float(price) * (1 - UP_STOP)
            if t.kind == ALIGN_KIND:
                t.stop = float(price) * (1 - ALIGN_STOP)
            t.qty = (turtle.unit_qty(price, self._turtle_unit_budget(), (s.level - s.stop) / turtle.STOP_N, self._turtle_balance()) if t.kind == TURTLE_KIND   # 🐢 1단위 = min(5만 원 × 계좌 축소, 계좌 1% ÷ N)
                     else order_qty(price, int(ACCOUNT_PER_STOCK * _crash_budget(t))))
            cash = self.cash(t.kind)
            if cash < t.qty * price:
                reason = f"계좌 돈 부족 ({cash:,.0f}원 < {t.qty * price:,.0f}원)"
        if reason:
            t.qty, t.note = 0, reason
            logging.debug("매매별 계좌 안 삼 %s [%s]: %s", t.name, t.kind, reason)
            return
        notes = [_crash_tag(t, s)] if t.kind == CRASH_KIND else []
        if t.kind in (HA_D_KIND, HA_M_KIND) and s.level:
            notes.append(f"{CRASH_TP_TAG}{s.level:,.0f}")
        if t.kind == VB_KIND:
            notes.append(_vb_tag(s, price))
        if t.kind == TURTLE_KIND:
            notes.append(_turtle_open(t, s, price))
        t.note = " · ".join(notes)
        plan = self._plan(t, s, price)
        if not plan:
            t.qty, t.note = 0, "대응 계획 없음 (R1)"
            return
        t.note = ((t.note + " · ") if t.note else "") + plan
        t.virtual, t.overflow = True, sess == "real"   # 정규장 = 잔고 밖 가상과 같은 KRX 시세·매도, 프리·애프터 = NXT 가상 체결과 같음
        t.status, t.buy_ts, t.buy_price, t.peak = "open", now.replace(tzinfo=None), float(price), float(price)
        if t.mode == "추적":
            t.stop = t.buy_price * (1 - STRONG_STOP)
        self.last_price[t.code] = price
        logging.info("매매별 계좌 가상 매수 [%s] %s %s주 × %s (계좌 남은 돈 %s원)", t.kind, t.name, t.qty, price, f"{self.cash(t.kind):,.0f}")

    def _hold_add(self, now: datetime, t: Trade, price: float, st: dict) -> Optional[str]:
        cash = self.cash(t.kind)
        if cash < t.qty * price:
            return f"계좌 돈 부족 ({cash:,.0f}원 < {t.qty * price:,.0f}원)"
        return super()._hold_add(now, t, price, st)

    def _crash_add(self, now: datetime, t: Trade, s: Signal, leg: str) -> None:
        if self.cash(t.kind) < t.qty * (t.buy_price or 0):
            t.note = (t.note or "") + f" · 🪃 {leg} 추가 못 함(계좌 돈 부족)"
            self._save(t)
            return
        super()._crash_add(now, t, s, leg)

    # ------------------------------------------------------------ 매도 감시 (키움 모의 tick 이 15초마다 불러 줌)
    def tick(self, now: datetime, force: bool = False) -> None:
        sess = session(now.time())
        if not sess:
            return
        for t in [x for x in self.trades if x.status == "open" and (self._nxt(x) or sess == "real")]:
            try:
                self._watch(now, t, sess)
            except Exception:
                logging.exception("매매별 계좌 매도 확인 실패 %s [%s]", t.name, t.kind)

    def _notify_closed(self, t: Trade) -> None:
        logging.info("매매별 계좌 가상 매도 [%s] %s × %s — %s · 손익 %s원", t.kind, t.name, t.sell_price, t.sell_reason, f"{net_pnl(t) or 0:+,.0f}")

    def send_report(self, now: datetime, final: bool = True) -> None:
        return None


def account_rows(store: ScreenerStore) -> list[Trade]:
    """매매별 가상 계좌 장부에서 산 기록 전부 (표가 없으면 빈 목록)."""
    try:
        if not store.conn.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [ACCOUNT_TABLE]).fetchone()[0]:
            return []
        return [t for t in load_trades(store, "status IN ('closed', 'open')", [], ACCOUNT_TABLE) if t.buy_price]
    except Exception:
        logging.exception("매매별 가상 계좌 읽기 실패")
        return []


def build_account_report(store: ScreenerStore, day: date) -> Optional[str]:
    """19:55 최종 리포트에 붙이는 '매매별 가상 계좌' 표 (누적: 매매 이름·건수·승률·합계·계좌 잔고)."""
    allt = account_rows(store)
    if not allt:
        return None
    try:
        from kiwoom_trading.execution.journal import label
    except Exception:
        def label(k):
            return k
    rows, tot_pnl, tot_n, today_n, today_pnl = [], 0.0, 0, 0, 0.0
    for k in sorted({t.kind for t in allt}):
        done = [t for t in allt if t.kind == k and t.status == "closed" and t.sell_price]
        held = sum(1 for t in allt if t.kind == k and t.status == "open")
        pnl = sum(net_pnl(t) or 0 for t in done)
        win = sum(1 for t in done if (net_pnl(t) or 0) > 0)
        rows.append((pnl, (label(k) + (f" ({held}보유)" if held else ""), str(len(done)), f"{win / len(done):.0%}" if done else "-", _won(pnl),
                           f"{(ACCOUNT_START + pnl) / 1e4:,.0f}만")))
        tot_pnl, tot_n = tot_pnl + pnl, tot_n + len(done)
        td = [t for t in done if t.sell_ts and t.sell_ts.date() == day]
        today_n, today_pnl = today_n + len(td), today_pnl + sum(net_pnl(t) or 0 for t in td)
    rows.sort(key=lambda r: -r[0])
    head = (f"🧾 매매별 가상 계좌 (매매마다 {ACCOUNT_START / 1e4:,.0f}만 원 · 종목당 {ACCOUNT_PER_STOCK / 1e4:,.0f}만 · 동시 {ACCOUNT_MAX_POS}종목, 주문 없음)\n"
            f"오늘 끝난 {today_n}건 {today_pnl:+,.0f}원 · 누적 {tot_n}건 {tot_pnl:+,.0f}원 (비용 0.25% 포함, 잔고 = 시작 + 끝난 매매 손익)")
    return head + _table([r for _, r in rows], ("매매", "건수", "승률", "합계", "잔고"), (18, 4, 4, 7, 6))


def _won(x: float) -> str:
    return f"{x / 1e4:+,.1f}만"


def build_report(store: ScreenerStore, day: date, final: bool = True) -> list[str]:
    """장 마감 후 리포트: 당일 결과 + 누적 결과 (HTML <pre> 표). final=False 면 15:40 정규장 마감 리포트."""
    today = load_trades(store, "date = ?", [day])
    done = [t for t in today if t.status == "closed" and t.buy_price and t.sell_price]
    skipped = [t for t in today if t.status in ("skipped", "failed")]
    days = dict((d, (a0, a1)) for d, a0, a1 in store.conn.execute("SELECT date, asset_start, asset_end FROM paper_days ORDER BY date").fetchall())
    a0, a1 = days.get(day, (None, None))

    pnl = sum(net_pnl(t) for t in done)
    wins = sum(1 for t in done if net_pnl(t) > 0)
    n_virtual = sum(1 for t in done if t.virtual)
    title = "최종 (애프터장 포함)" if final else "정규장 마감 (애프터장 가상 매매는 19:55 최종 리포트에)"
    lines = [f"📒 모의투자 당일 결과 {day:%m-%d} — {title}",
             f"매매 {len(done)}건" + (f"(가상 {n_virtual})" if n_virtual else "")
             + f" · 이긴 매매 {wins}건 · 손익 {pnl:+,.0f}원 (추정 비용 0.25% 포함)"]
    if a0 and a1:
        lines.append(f"계좌 추정자산 {a0:,} → {a1:,}원 ({a1 - a0:+,}원, {a1 / a0 - 1:+.2%})")
    msgs = ["\n".join(lines)]
    if done:
        rows = [(t.buy_ts.strftime("%H:%M"), ("◆" if t.overflow else "◇" if t.virtual else "") + t.name, _pct(net_ret(t)), _won(net_pnl(t)), t.sell_reason)
                for t in done]
        msgs[-1] += _table(rows, ("매수", "종목", "수익%", "손익", "사유"), (5, 12, 6, 7, 16))
        if any(t.virtual for t in done):
            msgs[-1] += "\n◇ = NXT 프리·애프터장 가상 체결, ◆ = 잔고·한도로 모의 못 사서 가상 (둘 다 주문 없음, 계좌 자산에는 반영 안 됨)"
    if skipped:
        counts: dict[str, int] = {}
        for t in skipped:
            key = t.note.split(" (")[0].split("원이")[0] if t.note else "?"
            key = "추격 안 함 (+1% 초과)" if "추격" in t.note else key
            counts[key] = counts.get(key, 0) + 1
        msgs[-1] += "\n건너뛴 신호 " + str(len(skipped)) + "건: " + ", ".join(f"{k} {n}" for k, n in counts.items())

    allt = [t for t in load_trades(store, "status = 'closed'", []) if t.buy_price and t.sell_price and t.mode != "이월"]
    if allt:
        total = sum(net_pnl(t) for t in allt)
        win = sum(1 for t in allt if net_pnl(t) > 0)
        avg = sum(net_ret(t) for t in allt) / len(allt)
        first = min(days) if days else day
        lines = [f"📚 모의투자 누적 ({first:%m-%d}~{day:%m-%d}, {len({t.date for t in allt})}거래일)",
                 f"매매 {len(allt)}건 · 승률 {win / len(allt):.0%} · 평균 {avg:+.2%} · 합계 {total:+,.0f}원"]
        start_asset = days[first][0] if days else None
        last_asset = next((a for d, (_, a) in sorted(days.items(), reverse=True) if a), None)
        if start_asset and last_asset:
            lines.append(f"계좌 추정자산 {start_asset:,} → {last_asset:,}원 ({last_asset / start_asset - 1:+.2%}, 정규장 주문만·실제 수수료·세금 반영)")
        groups = []
        for label, key in (("거래", lambda t: "잔고 밖 가상" if t.overflow else "가상(NXT)" if t.virtual else "정규장 주문"), ("방식", lambda t: t.mode),
                           ("신호", lambda t: t.kind)):
            for g in sorted({key(t) for t in allt}):
                xs = [t for t in allt if key(t) == g]
                groups.append((label, g, str(len(xs)), f"{sum(1 for t in xs if net_pnl(t) > 0) / len(xs):.0%}",
                               _pct(sum(net_ret(t) for t in xs) / len(xs)), _won(sum(net_pnl(t) for t in xs))))
        table = _table([g[1:] for g in groups], ("구분", "건수", "승률", "평균%", "손익"), (12, 4, 4, 6, 8))
        by_day: dict[date, list[Trade]] = {}
        for t in allt:
            by_day.setdefault(t.date, []).append(t)
        day_rows = [(d.strftime("%m-%d"), str(len(xs)), f"{sum(1 for t in xs if net_pnl(t) > 0)}", _won(sum(net_pnl(t) for t in xs)))
                    for d, xs in sorted(by_day.items())]
        msgs.append("\n".join(lines) + table + "\n날짜별" + _table(day_rows, ("날짜", "건수", "승", "손익"), (5, 4, 4, 8), latest=True))
    if final:
        acct = build_account_report(store, day)   # 매매별 가상 계좌 표 (19:55 최종에만)
        if acct:
            msgs.append(acct)
    return msgs


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="매수 신호 모의투자 점검")
    parser.add_argument("--status", action="store_true", help="모의 계좌 잔고·예수금")
    parser.add_argument("--report", nargs="?", const="", default=None, help="리포트 미리보기 (YYYYMMDD, 기본 오늘)")
    args = parser.parse_args()
    from kiwoom_trading.common.config import KST

    if args.status:
        mock = build_mock_client()
        asset, holdings = mock.account()
        print(f"추정자산 {asset:,}원 · 주문 가능 {mock.cash():,}원")
        for code, (qty, avg, sellable, name) in holdings.items():
            print(f"  {name}({code}) {qty}주 × {avg:,.0f}원 (매도 가능 {sellable})")
    if args.report is not None:
        day = datetime.strptime(args.report, "%Y%m%d").date() if args.report else datetime.now(KST).date()
        store = ScreenerStore()
        try:
            for m in build_report(store, day):
                print(html.unescape(m.replace("<pre>", "\n").replace("</pre>", "\n")), "\n")
        finally:
            store.close()


if __name__ == "__main__":
    sys.exit(main())
