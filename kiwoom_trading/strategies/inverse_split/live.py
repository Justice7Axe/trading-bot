"""하락장 인버스 두 무기 반씩 — KODEX 인버스(114800) 가상 장부 2개 (주문 없음, 2026-12-06 사용자 '둘 다 반씩 시작').

인버스 몫 1천만 원을 반씩 나눠 무기마다 500만 원. 비용 왕복 0.05% (ETF 라 거래세 없음).
⏸ TRADING_HALT(국장 매매 전부 멈춤) 중에도 두 장부만 가상 매수 (Ledger(ignore_halt=True)) — 키움 모의·실전 주문은 없음.
스킬 inverse-split, 위키 docs/wiki/inverse-split. 연구 코드 research/inverse_review/ (regime.py·ma_only.py·vs_weak.py).

1) 5️⃣ 약세장 인버스(가상) — 장부 '약세장 인버스(가상)'. 지금 5️⃣ 규칙 그대로 (strategies/inverse/live.py WeakInverseWatcher, 실주문 경로는 멈춤 그대로):
   09:10 판정이 보통 날(강한 상승장·하락장 아님)이고 큰 흐름이 조정·약세장(전날 코스피 52주 고점 −10% 밖)인 날,
   09:11~09:16 첫 확인에서 한 번 KRX 지금 가격에 500만 어치 매수. +5% 익절 · −3% 손절(정규장 매분 시세), 못 닿으면 다음 날 09:00 매도.
   판정은 MarketRegime 을 그대로 씀 (09:10 판정 전에 다시 켜져 판정 기록이 없으면 그날은 안 삼 — 기존 5️⃣ 와 같음).

2) ✂️ 5·10선 교차 인버스 — 장부 '5·10선 교차 인버스'. research/inverse_review/ma_only.py '5·10선 교차' + 관문 '코스피 < 60일선':
   관문: 전날 코스피(001) 일봉 종가 < 60일 이동평균(전날 종가 포함 60일)인 날만 새로 삼.
   10분봉: KODEX 인버스 KRX 1분봉 09:00~15:30 을 10분 단위로 묶음(봉 시작 시각 이름, 09:00 봉 = 09:00~09:09 1분봉, 15:30 단일가 봉은 따로).
   이평: 10분봉 종가 5봉·10봉 평균, 전날 봉들과 이어서 계산 (하루 안에서 끊지 않음).
   - 보유 없음 & 관문 열림 & 5봉 평균이 10봉 평균을 아래에서 위로 넘은 봉(직전 봉 5 ≤ 10, 이번 봉 5 > 10) → 그 봉 종가에 500만 어치 매수
   - 보유 중 & 5봉 평균이 10봉 평균 아래로 내려간 봉(직전 5 ≥ 10, 이번 5 < 10) → 그 봉 종가에 매도
   - 보유 중 & 관문이 닫힌 날 → 그날 첫 봉(09:00 봉) 종가에 정리. 판 봉에서는 다시 사지 않음
   - 장 마감 뒤에도 들고 넘어감 (15:30 단일가 봉 포함, 다음 날 이어서 판정)
   판정 시각 = 봉이 끝난 뒤 첫 확인 (봉 끝 + 15초, 15:30 단일가 봉은 15:31). 스캐너가 중간에 다시 켜지면 못 본 오늘 봉을 순서대로 처리함
   (처리한 마지막 봉은 inverse_cross_state 표). 첫날은 보유 없이 시작해 다음 위로 교차부터 삼.
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, time, timedelta
from typing import Callable, Iterable, Optional

from kiwoom_trading.execution.ledger import Ledger, Plan, price_source
from kiwoom_trading.strategies.inverse.live import WEAK_END, WEAK_START, WEAK_STOP, WEAK_TP

CODE, NAME = "114800", "KODEX 인버스"
ETF_COST = 0.0005                 # 왕복 0.05% (ETF 거래세 없음)
HALF_CASH = 5_000_000             # 인버스 몫 1천만 ÷ 2

# ---------------------------------------------------------------- 1) 5️⃣ 약세장 인버스(가상)
WEAK_BOOK = "약세장 인버스(가상)"
WEAK_TAG = "5️⃣ 약세장 인버스(가상)"

# ---------------------------------------------------------------- 2) ✂️ 5·10선 교차 인버스
CROSS_BOOK = "5·10선 교차 인버스"
CROSS_TAG = "✂️ 5·10선 교차 인버스"
FAST, SLOW = 5, 10                # 10분봉 종가 5봉·10봉 평균
BAR_MIN = 10
GATE_MA = 60                      # 전날 코스피 종가 < 60일선 인 날만
OPEN_T, CLOSE_T = time(9, 0), time(15, 30)
CLOSE_LAG = timedelta(seconds=15)  # 봉 끝 + 15초 뒤 첫 확인에서 판정 (마지막 1분봉이 다 들어오게)
STALE_RETRY = timedelta(minutes=3)  # 막 끝난 봉의 마지막 1분봉이 아직 없으면 3분까지는 다음 확인에서 다시 받음
HIST_DAYS_MAX = 3                 # 이평 이어 붙일 전 거래일 최대 며칠 (보통 하루면 40봉)
KOSPI = "001"


def _num(x) -> float:
    return abs(float(str(x).replace(",", "") or 0)) / 100      # 지수는 100배 정수, 부호 붙어 옴 (market_regime 과 같음)


def load_kospi_closes(client, today: date) -> list[tuple[date, float]]:
    """전날까지 코스피 일봉 종가 (오래된 → 최근). 키움 ka20006, 실패하면 data/index.duckdb idx_daily."""
    out: list[tuple[date, float]] = []
    if client is not None:
        try:
            payload, _, _ = client._post("/api/dostk/chart", "ka20006", {"inds_cd": KOSPI, "base_dt": f"{today:%Y%m%d}"})
            for r in payload.get("inds_dt_pole_qry") or []:
                dt = str(r.get("dt", ""))
                if len(dt) == 8 and dt < f"{today:%Y%m%d}":
                    out.append((datetime.strptime(dt, "%Y%m%d").date(), _num(r["cur_prc"])))
        except Exception:
            logging.exception("5·10선 교차 인버스: 코스피 일봉(ka20006) 조회 실패 — index.duckdb 로 대신")
            out = []
    if len(out) < GATE_MA:
        try:
            import duckdb
            from kiwoom_trading.common.daily_store import PROJECT_ROOT
            c = duckdb.connect(os.path.join(PROJECT_ROOT, "data", "index.duckdb"), read_only=True)
            try:
                out = [(d, float(v)) for d, v in c.execute(
                    "SELECT date, close FROM idx_daily WHERE code = ? AND date < ? ORDER BY date", [KOSPI, today]).fetchall()]
            finally:
                c.close()
        except Exception:
            logging.exception("5·10선 교차 인버스: index.duckdb 코스피 일봉 읽기 실패")
    return sorted(set(out))


def gate_open(closes: list[tuple[date, float]]) -> Optional[tuple[bool, float, float]]:
    """(관문 열림?, 전날 종가, 60일선). 전날 종가 < 전날 포함 60일 평균이면 열림. 자료가 60일 안 되면 None."""
    if len(closes) < GATE_MA:
        return None
    last = [v for _, v in closes[-GATE_MA:]]
    ma = sum(last) / GATE_MA
    return last[-1] < ma, last[-1], ma


def ten_min_bars(m1: Iterable[dict]) -> list[tuple[datetime, float, datetime]]:
    """KRX 1분봉 → 정규장 10분봉 [(봉 시작, 종가, 그 봉의 마지막 1분봉 시각)], 오름차순.
    09:00~15:30 1분봉만 (15:35 시간외 종가 봉 등은 뺌), 봉 시작 = 분을 10 단위로 내림 (pandas resample('10min', label/closed='left') 와 같음)."""
    groups: dict[datetime, tuple[float, datetime]] = {}
    for b in sorted(m1, key=lambda x: x["ts"]):
        ts, close = b["ts"], b.get("close")
        if not close or not (OPEN_T <= ts.time() <= CLOSE_T):
            continue
        start = ts.replace(minute=ts.minute // BAR_MIN * BAR_MIN, second=0, microsecond=0)
        groups[start] = (float(close), ts)
    return [(s, c, last) for s, (c, last) in sorted(groups.items())]


def bar_end(start: datetime) -> datetime:
    """봉이 끝나는 시각. 15:30 단일가 봉은 15:31, 나머지는 시작 + 10분."""
    return start + (timedelta(minutes=1) if start.time() >= CLOSE_T else timedelta(minutes=BAR_MIN))


def cross_at(closes: list[float], i: int) -> Optional[str]:
    """i 번째 봉에서 5봉 평균이 10봉 평균을 'up'(아래→위) / 'down'(위→아래) 으로 넘었는지. 평균 비교는 합으로 정확히 (2×합5 vs 합10)."""
    if i < SLOW or i >= len(closes):
        return None

    def diff(k: int) -> float:       # (5봉 평균 − 10봉 평균) × 10
        return 2 * sum(closes[k - FAST + 1:k + 1]) - sum(closes[k - SLOW + 1:k + 1])
    now, prev = diff(i), diff(i - 1)
    if now > 0 >= prev:
        return "up"
    if now < 0 <= prev:
        return "down"
    return None


def _safe(notify: Optional[Callable[[str], object]]) -> Callable[[str], None]:
    """알림이 실패해도(텔레그램 끊김 등) 장부 기록·처리는 이어지게."""
    def send(text: str) -> None:
        try:
            if notify is not None:
                notify(text)
        except Exception:
            logging.exception("인버스 가상 장부 알림 실패 (기록은 됨)")
    return send


def _ma(closes: list[float], i: int, n: int) -> float:
    return sum(closes[i - n + 1:i + 1]) / n


class WeakInverseBook:
    """5️⃣ 약세장 인버스 가상판 — MarketRegime 의 09:10 판정을 그대로 받아 09:11~09:16 한 번 가상 매수, Ledger 가 +5%·−3%·다음 날 09:00 매도."""

    def __init__(self, store, market, today: date, regime, notify: Optional[Callable[[str], object]] = None, us=None) -> None:
        self.market = market
        self.regime = regime
        self.us = us
        self.notify = _safe(notify)
        self.ledger = Ledger(store.conn, WEAK_BOOK, WEAK_TAG, today, HALF_CASH, 1, notify=self.notify,
                             cost_of=lambda code: ETF_COST, ignore_halt=True)
        self.done = self.ledger.reported()

    def cash(self) -> float:
        return self.ledger.cash()

    def open_trades(self):
        return self.ledger.open_trades()

    def tick(self, now: datetime, value_top=()) -> None:
        price_of = price_source(self.market, value_top)
        self.ledger.manage(now, price_of)                       # +5% 익절 · −3% 손절 · 다음 날 09:00 매도
        if self.done or not (WEAK_START <= now.time() <= WEAK_END):
            return
        r = self.regime
        if r is None:
            return
        from kiwoom_trading.screener.market_regime import CHECKS
        if r.strong_up or r.strong_down:
            self.done = True
            self.ledger.mark_reported("강한 상승장" if r.strong_up else "강한 하락장")
            return
        if CHECKS[0] not in r.done:                              # 09:10 판정 전 (또는 판정 기록 없이 다시 켜짐)
            return
        self.done = True
        if not r.trend_weak:
            self.ledger.mark_reported(f"상승 흐름 보통 날 — {r.trend_text()}")
            return
        if any(t["code"] == CODE for t in self.ledger.open_trades()):
            self.ledger.mark_reported("이미 보유")
            logging.info("%s: 이미 보유 중이라 안 삼", WEAK_TAG)
            return
        p = price_of(CODE, False)
        if not p:
            self.done = False                                    # 시세 못 받음 → 09:16 까지 다음 확인에서 다시
            logging.warning("%s: %s 시세 조회 실패", WEAK_TAG, NAME)
            return
        plan = Plan(stop=p * (1 - WEAK_STOP), target=p * (1 + WEAK_TP), next_day=True)
        note = f"하락 흐름 보통 날 ({r.trend_text()})"
        tid = self.ledger.buy(now, CODE, NAME, p, plan, note=note, quiet=True)
        self.ledger.mark_reported("매수" if tid else "못 삼(수량 0)")
        if not tid:
            return
        qty = self.ledger.open_trades()[-1]["qty"]
        lines = [f"{WEAK_TAG} 가상 매수 {NAME}({CODE}) {qty}주 × {p:,.0f}원 — {note}",
                 f"  +{WEAK_TP:.0%} 익절 {plan.target:,.0f} · −{WEAK_STOP:.0%} 손절 {plan.stop:,.0f} · 못 닿으면 다음 날 09:00 매도 "
                 f"(주문 없는 가상 기록, 인버스 몫 반 {HALF_CASH / 1e4:,.0f}만)"]
        if self.us is not None:
            try:
                lines.append(f"  {self.us.text()}")
            except Exception:
                pass
        lines.append(self.ledger.summary_line())
        self.notify("\n".join(lines))


class InverseCrossBook:
    """✂️ 5·10선 교차 인버스 — KODEX 인버스 KRX 10분봉 5·10선 교차, 전날 코스피 < 60일선 관문. 하루 여러 번 사고팔 수 있고 날을 넘겨 들고 감."""

    def __init__(self, store, market, today: date, notify: Optional[Callable[[str], object]] = None,
                 fetch_m1: Optional[Callable[[date], list]] = None,
                 kospi_closes: Optional[Callable[[], list]] = None) -> None:
        self.conn = store.conn
        self.market = market
        self.today = today
        self.notify = _safe(notify)
        self.ledger = Ledger(self.conn, CROSS_BOOK, CROSS_TAG, today, HALF_CASH, 1, notify=self.notify,
                             cost_of=lambda code: ETF_COST, ignore_halt=True)
        self.fetch_m1 = fetch_m1 or self._fetch_m1
        self.kospi_closes = kospi_closes or (lambda: load_kospi_closes(getattr(market, "client", None), today))
        self.conn.execute("CREATE TABLE IF NOT EXISTS inverse_cross_state (book VARCHAR PRIMARY KEY, last_bar TIMESTAMP)")
        row = self.conn.execute("SELECT last_bar FROM inverse_cross_state WHERE book = ?", [CROSS_BOOK]).fetchone()
        self.last_bar: Optional[datetime] = row[0] if row else None
        self.gate: Optional[tuple[bool, float, float]] = None
        self.days: list[date] = []                 # 전 거래일들 (최근 먼저)
        self.hist: Optional[list[tuple[datetime, float, datetime]]] = None
        self.fetched_end: Optional[datetime] = None

    def cash(self) -> float:
        return self.ledger.cash()

    def open_trades(self):
        return self.ledger.open_trades()

    def _fetch_m1(self, day: date) -> list:
        from kiwoom_trading.ingestion.collectors.minute_collector import fetch_minute_bars
        return fetch_minute_bars(self.market.client, CODE, day, "KRX")

    # ------------------------------------------------------------ 준비
    def _load_gate(self) -> bool:
        closes = self.kospi_closes() or []
        g = gate_open(closes)
        if g is None:
            logging.warning("%s: 코스피 일봉 %s일 — 60일선을 못 구해 오늘은 판정 안 함", CROSS_TAG, len(closes))
            return False
        self.gate = g
        self.days = [d for d, _ in reversed(closes)][:HIST_DAYS_MAX]
        logging.info("%s 관문: 전날(%s) 코스피 %s %s 60일선 %s → %s", CROSS_TAG, self.days[0], f"{g[1]:,.2f}", "<" if g[0] else "≥", f"{g[2]:,.2f}",
                     "열림(오늘 새로 삼)" if g[0] else "닫힘(오늘 안 삼, 보유는 첫 봉에 정리)")
        return True

    def _load_hist(self) -> bool:
        """이평을 이어 붙일 전 거래일 10분봉 — 10봉+1 이 될 때까지 하루씩 거슬러 받음."""
        bars: list = []
        for d in self.days:
            try:
                day_bars = ten_min_bars(self.fetch_m1(d) or [])
            except Exception:
                logging.exception("%s: 전 거래일(%s) 1분봉 받기 실패 — 다음 확인에서 다시", CROSS_TAG, d)
                return False
            bars = day_bars + bars
            if len(bars) > SLOW:
                break
        if len(bars) <= SLOW:
            logging.warning("%s: 전 거래일 10분봉 %s개 — 이평을 못 이어 붙여 다음 확인에서 다시", CROSS_TAG, len(bars))
            return False
        self.hist = bars
        return True

    # ------------------------------------------------------------ 매분
    def _due_end(self, now: datetime) -> Optional[datetime]:
        """지금 판정할 수 있는 가장 최근 봉 끝 시각 (봉 끝 + 15초 ≤ 지금)."""
        day0 = datetime.combine(self.today, OPEN_T)
        ends = [day0 + timedelta(minutes=BAR_MIN * k) for k in range(1, 40)] + [datetime.combine(self.today, time(15, 31))]
        nn = now.replace(tzinfo=None)
        ok = [e for e in ends if e + CLOSE_LAG <= nn and e.time() <= time(15, 31)]
        return ok[-1] if ok else None

    def tick(self, now: datetime, value_top=()) -> None:
        nn = now.replace(tzinfo=None)
        due = self._due_end(nn)
        if due is None or (self.fetched_end is not None and due <= self.fetched_end):
            return
        if self.gate is None and not self._load_gate():
            return
        if not self.gate[0] and not self.ledger.open_trades():
            self.fetched_end = due                               # 관문 닫힘 & 보유 없음 → 할 일 없음
            return
        if self.hist is None and not self._load_hist():
            return
        try:
            today_bars = ten_min_bars(self.fetch_m1(self.today) or [])
        except Exception:
            logging.exception("%s: 오늘 1분봉 받기 실패 — 다음 확인에서 다시", CROSS_TAG)
            return
        closed = [b for b in today_bars if bar_end(b[0]) + CLOSE_LAG <= nn]
        # 끝난 봉 중 1분봉이 하나도 없는 봉 (15:20 봉은 단일가 시간이라 보통 비어 있음) — 막 끝난 봉뿐 아니라 중간 봉도 봄.
        # 10분까지는 다음 확인에서 다시 받고, 그래도 없으면 연구 코드(빈 봉은 dropna)처럼 빼고 이어 감 (경고 로그)
        have = {b[0] for b in closed}
        day0 = datetime.combine(self.today, OPEN_T)
        expect = [day0 + timedelta(minutes=BAR_MIN * k) for k in range(38)] + [datetime.combine(self.today, CLOSE_T)]
        missing = [x for x in expect if bar_end(x) <= due and x not in have and (self.last_bar is None or x > self.last_bar)]
        if missing:
            if nn < bar_end(missing[-1]) + timedelta(minutes=BAR_MIN):     # 빈 봉이 끝난 뒤 10분까지만 기다림
                logging.info("%s: %s 봉 1분봉이 아직 없음 — 다음 확인에서 다시", CROSS_TAG, ", ".join(f"{x:%H:%M}" for x in missing))
                return
            logging.warning("%s: %s 봉 1분봉이 끝내 없음 — 빼고 이어 감", CROSS_TAG, ", ".join(f"{x:%H:%M}" for x in missing))
        if closed:
            s, _, last = closed[-1]
            if s.time() < CLOSE_T and last < s + timedelta(minutes=BAR_MIN - 1) and nn < bar_end(s) + STALE_RETRY:
                logging.info("%s: %s 봉 마지막 1분봉(%s)이 아직 안 들어옴 — 다음 확인에서 다시", CROSS_TAG, f"{s:%H:%M}", f"{last:%H:%M}")
                return
        series = self.hist + closed
        closes = [c for _, c, _ in series]
        first_today = len(self.hist)
        for i in range(first_today, len(series)):
            s, c, _ = series[i]
            if self.last_bar is not None and s <= self.last_bar:
                continue
            self._process(i, s, c, closes, first=(i == first_today), now=nn)
            self.last_bar = s
            self.conn.execute("INSERT OR REPLACE INTO inverse_cross_state VALUES (?, ?)", [CROSS_BOOK, s])
        self.fetched_end = due

    def _process(self, i: int, s: datetime, c: float, closes: list[float], first: bool, now: datetime) -> None:
        held = [t for t in self.ledger.open_trades() if t["code"] == CODE]
        ev = cross_at(closes, i)
        at = bar_end(s)                                          # 판정 시각 = 봉이 끝난 때
        ma_txt = (f"5봉 평균 {_ma(closes, i, FAST):,.1f} · 10봉 평균 {_ma(closes, i, SLOW):,.1f}" if i >= SLOW - 1 else "")
        if held and (ev == "down" or (first and not self.gate[0])):
            reason = (f"5·10선 아래로 교차 ({s:%H:%M} 봉 종가, {ma_txt})" if ev == "down"
                      else f"관문 닫힘 — 전날 코스피 {self.gate[1]:,.2f} ≥ 60일선 {self.gate[2]:,.2f}, 첫 봉 종가 정리")
            for t in held:
                self.ledger._close(at, t, c, reason)
            return                                               # 판 봉에서는 다시 사지 않음 (연구 코드와 같음)
        if not held and self.gate[0] and ev == "up":
            note = f"{s:%H:%M} 봉 종가 {c:,.0f} — 5봉 평균이 10봉 평균 위로 교차 ({ma_txt}) · 관문 전날 코스피 {self.gate[1]:,.2f} < 60일선 {self.gate[2]:,.2f}"
            tid = self.ledger.buy(at, CODE, NAME, c, Plan(next_day=False), note=note, quiet=True, repeat=True)
            if not tid:
                logging.warning("%s: 가상 매수 못 함 (수량 0)", CROSS_TAG)
                return
            qty = self.ledger.open_trades()[-1]["qty"]
            late = "" if now - at < timedelta(minutes=5) else f" (늦게 처리 — {at:%H:%M} 봉 끝 기준)"
            self.notify(f"{CROSS_TAG} 가상 매수 {NAME}({CODE}) {qty}주 × {c:,.0f}원{late}\n  {note}\n"
                        f"  5봉 평균이 10봉 평균 아래로 내려가는 봉 종가에 매도, 손절·익절 없음, 날 넘겨 보유 "
                        f"(주문 없는 가상 기록, 인버스 몫 반 {HALF_CASH / 1e4:,.0f}만)\n{self.ledger.summary_line()}")
