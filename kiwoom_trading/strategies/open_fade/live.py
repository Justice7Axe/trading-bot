"""↩️ 10분 반대 걸기 — KODEX 200 장 초 10분 움직임의 반대쪽 ETF 를 하루 한 번 가상 매수 (주문 없음, 2026-12-08 사용자 '10분 반대 걸기 가상 장부로 돌려줘').

장부 '10분 반대 걸기', 시작 1천만 원, 비용 왕복 0.05% (ETF 라 거래세 없음).
⏸ TRADING_HALT(국장 매매 전부 멈춤) 중에도 이 장부만 가상 매수 (Ledger(ignore_halt=True)) — 키움 모의·실전 주문은 없음.
시장 상황(60일선 등) 거르기 없음, 모든 날 판정. 스킬 open-fade, 위키 docs/wiki/open-fade.

규칙 (KRX 정규장 1분봉, fetch_minute_bars(..., "KRX")):
- 09:10 (09:09 1분봉이 끝난 뒤) KODEX 200(069500) r = 09:09 1분봉 종가 / 09:00 첫 1분봉 시가 − 1
- r ≥ +0.5% → KODEX 인버스(114800) 가상 매수 / r ≤ −0.5% → KODEX 200(069500) 가상 매수 / 그 사이 → 안 삼
- 매수가 = 고른 ETF 의 09:10 1분봉 시가 (늦게 확인해도 09:10 봉 시가). 09:20 넘어서야 처음 보면 그날은 건너뜀 (로그)
- 수량 = 장부 잔고 전부 (정수 주)
- 매도 = 같은 날 종가 (15:30 단일가 1분봉 종가). 손절·익절 없음, 날 넘겨 보유 없음
  (스캐너가 마감 때 꺼져 있어 못 판 보유는 다음 확인에서 그 날 15:30 봉 종가로 정리)
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from typing import Callable, Optional

from kiwoom_trading.execution.ledger import Ledger, Plan
from kiwoom_trading.strategies.inverse_split.live import ETF_COST, _safe

BOOK = "10분 반대 걸기"
TAG = "↩️ 10분 반대 걸기"
START_CASH = 10_000_000
KODEX200, KODEX200_NAME = "069500", "KODEX 200"
INVERSE, INVERSE_NAME = "114800", "KODEX 인버스"
BAND = 0.005                         # ±0.5%
OPEN_T = time(9, 0)
JUDGE_BAR = time(9, 9)               # r 을 재는 마지막 1분봉
ENTRY_BAR = time(9, 10)              # 매수가 = 이 1분봉 시가
JUDGE_AT = time(9, 10, 15)          # 09:09 봉이 끝나고 15초 뒤부터 판정
LATE_LIMIT = time(9, 20)             # 이 시각 넘어서야 처음 보면 건너뜀
CLOSE_BAR = time(15, 30)             # 종가 = 15:30 단일가 1분봉 종가
EXIT_AT = time(15, 31, 15)           # 단일가 봉이 들어온 뒤 판정
EXIT_FALLBACK = time(15, 40)         # 15:30 봉이 이때까지 없으면 15:30 전 마지막 정규장 1분봉 종가
RETRY = timedelta(seconds=50)        # 매도 쪽 1분봉 다시 받는 간격


def _bar(bars: list, t: time) -> Optional[dict]:
    for b in bars:
        if b["ts"].time().replace(second=0, microsecond=0) == t:
            return b
    return None


def signal(m1_200: list) -> Optional[tuple[float, float, float]]:
    """KODEX 200 KRX 1분봉 → (r, 시가, 09:09 종가). 09:00 봉이나 09:09 봉이 없으면 None."""
    bars = sorted(m1_200, key=lambda b: b["ts"])
    first = _bar(bars, OPEN_T)
    last = _bar(bars, JUDGE_BAR)
    if not first or not last or not first.get("open") or not last.get("close"):
        return None
    o, c = float(first["open"]), float(last["close"])
    return c / o - 1, o, c


def pick(r: float) -> Optional[tuple[str, str]]:
    if r >= BAND:
        return INVERSE, INVERSE_NAME
    if r <= -BAND:
        return KODEX200, KODEX200_NAME
    return None


def close_price(bars: list, allow_fallback: bool) -> Optional[float]:
    """15:30 단일가 1분봉 종가. allow_fallback 이면 그 봉이 없을 때 15:30 전 마지막 1분봉 종가."""
    b = _bar(bars, CLOSE_BAR)
    if b and b.get("close"):
        return float(b["close"])
    if allow_fallback:
        reg = [x for x in sorted(bars, key=lambda x: x["ts"]) if OPEN_T <= x["ts"].time() < CLOSE_BAR and x.get("close")]
        if reg:
            return float(reg[-1]["close"])
    return None


class OpenFadeBook:
    """↩️ 10분 반대 걸기 — 하루 한 번 09:10 판정·09:10 봉 시가 매수, 그날 15:30 종가 매도."""

    def __init__(self, store, market, today: date, notify: Optional[Callable[[str], object]] = None,
                 fetch_m1: Optional[Callable[[str, date], list]] = None) -> None:
        self.market = market
        self.today = today
        self.notify = _safe(notify)
        self.ledger = Ledger(store.conn, BOOK, TAG, today, START_CASH, 1, notify=self.notify,
                             cost_of=lambda code: ETF_COST, ignore_halt=True)
        self.fetch_m1 = fetch_m1 or self._fetch_m1
        self.done = self.ledger.reported()           # 오늘 판정 끝 (매수·안 삼·건너뜀)
        self.seen = False                            # 오늘 판정 시각 뒤 한 번이라도 봤는지 (09:20 넘어 처음 보면 건너뜀)
        self.next_exit_try: Optional[datetime] = None

    def cash(self) -> float:
        return self.ledger.cash()

    def open_trades(self):
        return self.ledger.open_trades()

    def _fetch_m1(self, code: str, day: date) -> list:
        from kiwoom_trading.ingestion.collectors.minute_collector import fetch_minute_bars
        return fetch_minute_bars(self.market.client, code, day, "KRX")

    def tick(self, now: datetime, value_top=()) -> None:
        nn = now.replace(tzinfo=None)
        self._exit(nn)
        if not self.done:
            self._entry(nn)

    # ------------------------------------------------------------ 매수
    def _entry(self, nn: datetime) -> None:
        tm = nn.time()
        if tm < JUDGE_AT:
            return
        if not self.seen and tm > LATE_LIMIT:
            self.done = True
            self.ledger.mark_reported("늦게 확인 — 건너뜀")
            logging.info("%s: %s 에 처음 확인 (09:20 넘음) — 오늘은 건너뜀", TAG, f"{tm:%H:%M}")
            return
        self.seen = True
        if tm > LATE_LIMIT:                          # 09:20 전에 봤지만 자료를 끝내 못 받음
            self.done = True
            self.ledger.mark_reported("09:20 까지 1분봉 못 받음 — 건너뜀")
            logging.warning("%s: 09:20 까지 1분봉을 못 받아 오늘은 건너뜀", TAG)
            return
        try:
            sig = signal(self.fetch_m1(KODEX200, self.today) or [])
        except Exception:
            logging.exception("%s: KODEX 200 1분봉 받기 실패 — 다음 확인에서 다시", TAG)
            return
        if sig is None:
            logging.info("%s: KODEX 200 09:00·09:09 1분봉이 아직 없음 — 다음 확인에서 다시", TAG)
            return
        r, o, c = sig
        choice = pick(r)
        why = f"KODEX 200 09:10 {r:+.2%} (시가 {o:,.0f} → 09:09 종가 {c:,.0f})"
        if choice is None:
            self.done = True
            self.ledger.mark_reported(f"안 삼 — {why}")
            logging.info("%s: %s, ±%.1f%% 안이라 안 삼", TAG, why, BAND * 100)
            return
        code, name = choice
        try:
            bars = self.fetch_m1(code, self.today) or []
        except Exception:
            logging.exception("%s: %s 1분봉 받기 실패 — 다음 확인에서 다시", TAG, name)
            return
        b = _bar(bars, ENTRY_BAR)
        if not b or not b.get("open"):
            logging.info("%s: %s 09:10 1분봉이 아직 없음 — 다음 확인에서 다시", TAG, name)
            return
        p = float(b["open"])
        self.done = True
        if any(t["code"] == code for t in self.ledger.open_trades()) or self.ledger.full():
            self.ledger.mark_reported("보유 남음 — 안 삼")
            logging.warning("%s: 정리 못 한 보유가 남아 오늘은 안 삼", TAG)
            return
        side = "올라서 반대로 인버스" if code == INVERSE else "내려서 반대로 KODEX 200"
        note = f"{why} → {side}"
        at = datetime.combine(self.today, ENTRY_BAR)
        tid = self.ledger.buy(at, code, name, p, Plan(next_day=False), note=note, quiet=True)
        self.ledger.mark_reported("매수" if tid else "못 삼(수량 0)")
        if not tid:
            logging.warning("%s: 가상 매수 못 함 (수량 0)", TAG)
            return
        qty = self.ledger.open_trades()[-1]["qty"]
        late = "" if nn - at < timedelta(minutes=3) else f" (늦게 처리 — {nn:%H:%M}, 09:10 봉 시가 기준)"
        self.notify(f"{TAG} 가상 매수 {name}({code}) {qty}주 × {p:,.0f}원{late}\n  {note}\n"
                    f"  오늘 15:30 종가에 매도, 손절·익절 없음, 날 안 넘김 (주문 없는 가상 기록, 장부 {START_CASH / 1e4:,.0f}만)\n"
                    f"{self.ledger.summary_line()}")

    # ------------------------------------------------------------ 매도
    def _exit(self, nn: datetime) -> None:
        held = self.ledger.open_trades()
        if not held:
            return
        if self.next_exit_try is not None and nn < self.next_exit_try:
            return
        for t in held:
            day = t["date"] if isinstance(t["date"], date) else t["buy_ts"].date()
            if day >= self.today and nn.time() < EXIT_AT:
                continue
            self.next_exit_try = nn + RETRY
            late = day < self.today
            try:
                bars = self.fetch_m1(t["code"], day) or []
            except Exception:
                logging.exception("%s: %s 1분봉 받기 실패 — 다음 확인에서 다시", TAG, t["name"])
                continue
            p = close_price(bars, allow_fallback=late or nn.time() >= EXIT_FALLBACK)
            if not p:
                logging.info("%s: %s %s 15:30 종가 1분봉이 아직 없음 — 다음 확인에서 다시", TAG, t["name"], day)
                continue
            reason = "그날 15:30 종가" + (" (스캐너가 마감 때 꺼져 있어 늦게 정리)" if late else "")
            self.ledger._close(datetime.combine(day, CLOSE_BAR), t, p, reason)
