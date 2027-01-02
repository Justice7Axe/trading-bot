"""🌙 애프터 꾸준 상승 — 비나텍(126340) 2026-12-01 닮은꼴 종가배팅 가상 장부 (주문 없음).

2026-12-03 사용자: '비나텍 12월 1일 처럼 전일 대비 거래대금이 확 늘어나면서 주가가 7시~8시 사이에도 꾸준히 조금씩 올라가는 종목을
포착' → '종가 배팅 종목 선별 요건으로' → '응 다 해줘' (매일 19:55 이 요건으로 골라 알리고 가상 매수).
요건은 스킬 closing-bet 7장, 같은 모양 찾기는 research/after_grind/scan.py.

15:36 후보 (정규장 마감 뒤 한 번, 통합 KRX+NXT 거래대금 순위 200위):
  1. 정규장 통합 거래대금 ≥ 전일 정규장 대금 × 3, 500억↑  (전일 = daily_regular, 없으면 daily_ohlcv)
  2. 정규장 등락 +5%↑, 상한가(+29.5%↑) 제외, 주식만, 상장 20거래일 안 제외
15:40~19:55 매 확인마다 통합 시세를 적어 둠 →
  3. 15:40~18:00 가격이 정규장 종가 −2% 아래로 안 내려감 (종가를 지킴, 비나텍 −1.3%)
  4. 18:00 첫 가격 → 지금 +1%↑, 지금 ≥ 정규장 종가 +1%
  5. 19:00~지금 가격: 직선 맞춤 R² ≥ 0.5, 고점 대비 되밀림 ≤ 1.5%, 지금이 19시 이후 고가 −0.5% 안 ('꾸준히 조금씩')
19:55~19:59 첫 확인에서 판정 → 통과하면 그 가격(통합 애프터)에 가상 매수, 손절·익절 없이 다음 날 09:00 첫 확인 가격에 매도.
장부 1천만 원, 하루 최대 3종목, 건당 잔고 ÷ 3, 비용 0.25%.
⏸ TRADING_HALT(2026-11-29 국장 매매 전부 멈춤) 중에도 이 장부만 가상 매수 (2026-12-03 사용자 '다 해줘' — 주문 없는 가상 기록).
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, time
from typing import Callable, Iterable, Optional

import duckdb
import numpy as np

from kiwoom_trading.common.daily_store import DEFAULT_DB_PATH, PROJECT_ROOT
from kiwoom_trading.execution.ledger import Ledger, Plan, price_source

TAG = "🌙 애프터 꾸준 상승"
BOOK = "애프터 꾸준 상승"
START_CASH, SLOTS = 10_000_000, 3
FREEZE_AT = time(15, 36)
AFTER_FROM, HOLD_UNTIL, GRIND_FROM = time(15, 40), time(18, 0), time(19, 0)
BUY_FROM, BUY_UNTIL = time(19, 55), time(19, 59, 59)
VALUE_MULT, MIN_VALUE = 3.0, 500e8
MIN_CHG, LIMIT_UP = 0.05, 0.295
HOLD_DD = 0.02
AFTER_UP = 0.01
GRIND_R2, GRIND_DD, NEAR_HIGH = 0.5, 0.015, 0.005
MIN_LISTED_DAYS = 0    # 2027-01-02 사용자 '상장 20거래일 안 제외 … 이제 조건만 맞으면 매매' → 0 = 제외 끔 (전에는 20)
REGULAR_DB = os.path.join(PROJECT_ROOT, "data", "daily_regular.duckdb")


def r2_of(y: list[float]) -> float:
    if len(y) < 10:
        return 0.0
    x = np.arange(len(y))
    a = np.array(y, dtype=float)
    b, c = np.polyfit(x, a, 1)
    ss = ((a - a.mean()) ** 2).sum()
    return float(1 - ((a - (c + b * x)) ** 2).sum() / ss) if ss > 0 and b > 0 else 0.0


def judge(close: float, samples: list[tuple[time, float]]) -> tuple[bool, str]:
    """요건 3~5. samples = [(시각, 통합 가격)] 15:40 이후. 돌려줌 (통과, 설명)."""
    if not samples:
        return False, "애프터 시세 없음"
    hold = [p for t, p in samples if t < HOLD_UNTIL]
    after18 = [p for t, p in samples if t >= HOLD_UNTIL]
    grind = [p for t, p in samples if t >= GRIND_FROM]
    now = samples[-1][1]
    if hold and min(hold) < close * (1 - HOLD_DD):
        return False, f"18시 전 종가 −{HOLD_DD:.0%} 아래로 밀림 (저가 {min(hold):,.0f})"
    if not after18 or len(grind) < 20:
        return False, f"18시 뒤 시세 부족 ({len(grind)}개)"
    if now < close * (1 + AFTER_UP) or now < after18[0] * (1 + AFTER_UP):
        return False, f"애프터 상승 부족 (종가 대비 {now / close - 1:+.1%}, 18시 대비 {now / after18[0] - 1:+.1%})"
    r2 = r2_of(grind)
    peak = np.maximum.accumulate(grind)
    dd = float((np.array(grind) / peak - 1).min())
    hi = max(grind)
    desc = f"종가 대비 {now / close - 1:+.1%} · 18시 대비 {now / after18[0] - 1:+.1%} · 19시대 R² {r2:.2f} · 되밀림 {dd:+.1%}"
    if r2 < GRIND_R2 or dd < -GRIND_DD or now < hi * (1 - NEAR_HIGH):
        return False, "19시대 꾸준하지 않음 (" + desc + ")"
    return True, desc


class AfterGrindBook:
    def __init__(self, store, market, today: date, stock_codes: Iterable[str],
                 notify: Optional[Callable[[str], object]] = None, db_path: str = DEFAULT_DB_PATH) -> None:
        self.conn = store.conn
        self.market = market
        self.today = today
        self.stocks = set(stock_codes)
        self.db_path = db_path
        self.notify = notify or (lambda text: None)
        self.ledger = Ledger(self.conn, BOOK, TAG, today, START_CASH, SLOTS, notify=self.notify, ignore_halt=True)
        self.cands: Optional[dict[str, dict]] = None      # code → {name, close, value, prev, chg}
        self.samples: dict[str, list[tuple[time, float]]] = {}
        self.judged = self.ledger.reported()
        self.summary_sink = None

    def cash(self) -> float:
        return self.ledger.cash()

    def open_trades(self):
        return self.ledger.open_trades()

    # ------------------------------------------------------------ 후보
    def _prev_values(self, codes: list[str]) -> tuple[dict[str, float], dict[str, int]]:
        prev: dict[str, float] = {}
        days: dict[str, int] = {}
        if not codes:
            return prev, days
        try:
            c = duckdb.connect(REGULAR_DB, read_only=True)
            for code, v in c.execute("""SELECT code, arg_max(value, date) FROM daily_regular WHERE date < ? AND code IN (SELECT unnest(?))
                                        GROUP BY code""", [self.today, codes]).fetchall():
                prev[code] = float(v or 0)
            c.close()
        except Exception:
            logging.exception("애프터 꾸준 상승: daily_regular 읽기 실패")
        try:
            c = duckdb.connect(self.db_path, read_only=True)
            rows = c.execute("""SELECT code, count(*), arg_max(value, date) FROM daily_ohlcv WHERE date < ? AND code IN (SELECT unnest(?))
                                GROUP BY code""", [self.today, codes]).fetchall()
            c.close()
            for code, n, v in rows:
                days[code] = int(n)
                prev.setdefault(code, float(v or 0))
        except Exception:
            logging.exception("애프터 꾸준 상승: daily_ohlcv 읽기 실패")
        return prev, days

    def _freeze(self) -> None:
        try:
            top = self.market.value_rank(pages=2, stex_tp="3")      # 통합(KRX+NXT) 정규장 대금
        except Exception:
            logging.exception("애프터 꾸준 상승: 통합 대금 순위 조회 실패")
            return
        pre = [i for i in top if i.code in self.stocks and i.trade_value and i.trade_value >= MIN_VALUE and i.price
               and i.change_rate is not None and MIN_CHG <= i.change_rate < LIMIT_UP]
        prev, days = self._prev_values([i.code for i in pre])
        self.cands = {}
        for i in pre:
            if days.get(i.code, 0) < MIN_LISTED_DAYS:
                logging.info("애프터 꾸준 상승 제외 %s: 상장 %s거래일", i.name, days.get(i.code, 0))
                continue
            p = prev.get(i.code, 0.0)
            if p and i.trade_value < VALUE_MULT * p:
                continue
            self.cands[i.code] = {"name": i.name, "close": float(i.price), "value": i.trade_value, "prev": p, "chg": i.change_rate}
        logging.info("애프터 꾸준 상승 후보 (통합 대금 ≥ 전일×3·500억↑·+5%↑) %s종목: %s", len(self.cands),
                     ", ".join(f"{v['name']} {v['chg']:+.1%} {v['value'] / 1e8:,.0f}억(전일 {v['prev'] / 1e8:,.0f}억)" for v in self.cands.values()))

    # ------------------------------------------------------------ 매분
    def tick(self, now: datetime, value_top=()) -> None:
        tm = now.time()
        self.ledger.manage(now, price_source(self.market, value_top))      # 다음 날 09:00 매도
        if self.judged:
            return
        if self.cands is None and tm >= FREEZE_AT:
            self._freeze()
        if not self.cands or not (AFTER_FROM <= tm <= BUY_UNTIL):
            return
        for code in self.cands:
            try:
                q = self.market.quote(code, integrated=True)
                if q and q.price:
                    self.samples.setdefault(code, []).append((tm, float(q.price)))
            except Exception:
                logging.warning("애프터 꾸준 상승: %s 시세 조회 실패", code)
        if tm >= BUY_FROM:
            self.judged = True
            self._decide(now)

    def _decide(self, now: datetime) -> None:
        passed, failed = [], []
        for code, v in self.cands.items():
            ok, desc = judge(v["close"], self.samples.get(code, []))
            head = f"{v['name']}({code}) 정규장 {v['chg']:+.1%} · 대금 {v['value'] / 1e8:,.0f}억" + \
                   (f"(전일 ×{v['value'] / v['prev']:.1f})" if v["prev"] else "(전일 자료 없음)")
            (passed if ok else failed).append((code, v, head, desc))
        bought = []
        for code, v, head, desc in sorted(passed, key=lambda x: -x[1]["value"]):
            price = self.samples[code][-1][1]
            tid = self.ledger.buy(now, code, v["name"], price, Plan(next_day=True), note=f"{head} · {desc}", quiet=True)
            if tid:
                bought.append(f"  {head}\n    {desc} → {price:,.0f}원 가상 매수")
            else:
                failed.append((code, v, head, "하루 3종목 찼거나 수량 0 — 못 삼"))
        self.ledger.mark_reported(f"후보 {len(self.cands)} · 매수 {len(bought)}")
        if not self.cands:
            return
        lines = [f"{TAG} {now:%H:%M} — 후보 {len(self.cands)}종목 중 {len(bought)}종목 가상 매수 (손절·익절 없이 다음 날 09:00 매도, 주문 없음)"]
        lines += bought
        if failed:
            lines.append("  못 산 후보:")
            lines += [f"  · {head} — {desc}" for _, _, head, desc in failed]
        lines.append(self.ledger.summary_line())
        self.notify("\n".join(lines))
