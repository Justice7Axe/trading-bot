"""🚪 지수 전일 고가 돌파 — 키움 실계좌 실전 주문 (2026-12-07 사용자 직접 지시, 12-08 부터).

사용자 원문: "KODEX 200와 KODEX 인버스 각각 전일 고가를 뚫으면 30% 실전 매수", "하락장에서는 KODEX 인버스만, 상승장에서는 KODEX 200만",
30% = "계좌 총평가의 30%"(12-08 사용자가 100% 로 바꿈), "이 매매만 실전 주문". 매도는 같은 날 최종 결정으로 바뀜: 익절 없음 · 손절 −2% · +3% 넘게 오른 뒤 고점 −1% · 날 넘겨 보유.

- 전역 실전 중지(.env.local KIWOOM_REAL_TRADING=off)·⏸ 국장 매매 멈춤(TRADING_HALT=1)과 상관없이 이 매매만 실전 주문을 냄 (사용자 직접 지시).
  real_auto_stop(자동 멈춤)·REAL_ON 목록·엄격 선정·🌀 무너지는 국면·☕ 카페 종목 제한 같은 기존 실전 관문은 적용하지 않음.
  자체 스위치 .env.local INDEX_PREVHIGH_REAL: on = 돎, off·없음 = 새 매수 안 함 (손절·트레일링 매도는 늘 계속). 스캐너 시작 때 읽음.
  텔레그램 '실전 쉼'(real_pause) 이면 새 매수만 멈춤 (매도는 계속).
- 시장 판정 (하루 한 번, 시작할 때): 전 거래일 코스피(001) 종가 > 그날 포함 60일 평균 → 상승장 → KODEX 삼성전자SK하이닉스채권혼합50(0177N0, 12-09~)만 새로 삼,
  아니면(같거나 아래) 하락장 → KODEX 인버스(114800)만 새로 삼. 코스피 종가는 ✂️ 5·10선 교차 인버스의 load_kospi_closes (키움 ka20006, 안 되면 index.duckdb).
- 전일 고가 = 전 거래일 KRX 정규장 1분봉(09:00~15:30, 15:30 종가 단일가 봉 포함) 고가 중 최고 (fetch_minute_bars(client, 코드, 날짜, "KRX")).
- 매수: 09:00~15:20 사이 그 종목 KRX 현재가가 전일 고가보다 높으면 삼 (장 시작부터 위에 있어도 첫 확인 때 삼). 종목마다 하루 한 번만,
  그 종목을 들고 있는 동안은 같은 종목을 또 사지 않음. 다른 종목(예: 상승장 ETF 보유 중 하락장이 된 날의 KODEX 인버스)은 그날 판정이 허락하면 삼.
  금액 = 계좌 총평가(추정예탁자산, RealClient.total_eval = kt00004 prsm_dpst_aset_amt) × SIZE(100%), 주문 가능 금액(RealClient.cash) 안에서.
  1주도 못 사면 건너뛰고 알림. 주문 = 현재가 +1% 지정가(호가 올림, 상한가로 자름), 2분 안에 다 안 채워지면 남은 수량 취소.
- ① 갭 돌파 실패 → 반대 ETF (12-08 사용자 "①번 갭 돌파 실패 반대 규칙 넣어줘"): 판정 ETF 시가(첫 체결)가 전일 고가 위였는데 09:30 전에 현재가가
  전일 고가 이하 → 들고 있으면 시장가 매도·그날 그 ETF 안 삼 → 반대 ETF(인버스 ↔ 200)를 총평가 100% 로 삼 (하루 한 번, 매도 규칙 같음).
- 매도 (09:00~15:20 매 확인, 시장 판정이 바뀌어도 그대로):
  손절 = 평균 체결가 −2% 에 닿으면 바로 전량 시장가.
  트레일링 = 체결 뒤 최고가(상태 파일에 저장, 날을 넘겨 이어짐)가 체결가 +3% 이상이 된 뒤에는 기준 = max(체결가 × 0.98, 최고가 × 0.99),
  현재가가 기준 이하면 전량 시장가. 익절 없음. 다음 날 09:00 강제 매도 없음 — 손절·트레일링에 닿을 때까지 날을 넘겨 들고 감
  (다음 날 첫 확인에서 이미 기준 아래면 바로 매도). 최고가 = 확인 때 본 KRX 현재가, 체결 다음 거래일부터는 그날 KRX 고가도 반영.
- 안전장치: 주문 직전 상태 파일에 'sending' 저장 → 재시작 때 'sending' 이면 다시 보내지 않고 '확인 필요' 알림
  (체결가를 모르므로 다음 거래일 09:00 에 계좌 보유가 매수 전보다 늘어 있으면 그만큼 매도해 정리), 주문 실패·미체결은 알림 뒤 1분 지나 한 번만 다시,
  두 종목만 주문(RealClient.allowed), 팔 수량 = min(이 매매가 산 수량, 계좌 보유 − 매수 전 보유), 계좌 보유보다 많이 팔지 않음.
- 기록: real_trades (kind = '지수 전일 고가 돌파', id = IPH-YYYYMMDD-종목[b]). RealTrader·자동 멈춤 셈은 이 kind 를 안 봄 (real.SELF_MANAGED_KINDS).
  상태 파일: data/index_prevhigh/state.json (git 제외).

시험: .venv\\Scripts\\python.exe tests\\test_index_prevhigh.py (가짜 클라이언트·시세, 실주문 없음)
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import date, datetime, time, timedelta
from typing import Any, Callable, Optional

from kiwoom_trading.common.daily_store import PROJECT_ROOT
from kiwoom_trading.common.krx import upper_limit
from kiwoom_trading.execution.real import INDEX_PH_KIND as KIND, PLAYS, SCHEMA, _cost, tick_up

LABEL = PLAYS[KIND][0]                     # '🚪 지수 전일 고가 돌파'
UP_CODE, DOWN_CODE = "0177N0", "114800"     # 상승장 쪽 KODEX 삼성전자SK하이닉스채권혼합50 (12-09 사용자 "코덱스 삼성전자 하이닉스 채권혼합 50 종목을 상승장 종목으로", 12,365원) · 같은 날 잠깐 SOL AI반도체TOP2플러스 0167A0 · 그 전 KODEX 200TR 278530(12-08) · 처음 KODEX 200 069500
NAMES = {UP_CODE: "KODEX 삼성전자SK하이닉스채권혼합50", DOWN_CODE: "KODEX 인버스"}
ALLOWED_CODES = set(NAMES)                 # 이 두 종목만 주문
ENV_FLAG = "INDEX_PREVHIGH_REAL"
STATE_PATH = os.path.join(PROJECT_ROOT, "data", "index_prevhigh", "state.json")
SIZE = 1.00                                # 계좌 총평가의 100% (12-08 사용자 "비중을 100%로 바꿔줘", 처음 12-07 은 30%)
STOP = 0.02                                # 손절 −2%
TRAIL_ON = 0.03                            # 최고가가 +3% 이상 된 뒤부터
TRAIL = 0.01                               # 최고가 −1%
LIMIT_UP = 0.01
FILL_WAIT_SEC = 120
RETRY_GAP_SEC = 60
SETUP_RETRY_SEC = 60
TICK_GAP_SEC = 4                           # 5초 on_tick + 1분 run_once 에서 불려도 4초에 한 번만
MA_DAYS = 60
STALE_DAYS = 7                             # 전 거래일이 오늘보다 7일 넘게 앞이면 (코스피 자료가 낡음) 오늘은 안 삼
OPEN, END = time(9, 0), time(15, 20)
GAP_LOOK_UNTIL = time(9, 5)                # ① 시가(첫 체결) 확인은 09:05 까지 — 못 보면 그날은 갭 아님
FAIL_UNTIL = time(9, 30)                   # ① 갭 돌파 실패(전일 고가 아래로 되돌아옴) 판단은 09:30 전까지
SESSION_END = time(15, 30)
SELL_RETRY_NOTE_EVERY = 5
LIVE = ("sending", "ordered", "retry", "open", "unknown")


def _iso(ts: Optional[datetime]) -> Optional[str]:
    return ts.isoformat(timespec="seconds") if ts else None


def _dt(text: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(text) if text else None


def switch_on() -> bool:
    """.env.local INDEX_PREVHIGH_REAL 이 on·1·true·yes 면 True (없으면 꺼짐)."""
    try:
        from kiwoom_trading.common.daily_store import load_env
        load_env()
    except Exception:
        logging.exception("%s: .env.local 읽기 실패 — 환경변수만 봄", LABEL)
    return os.getenv(ENV_FLAG, "").strip().lower() in ("on", "1", "true", "yes")


def decide_regime(closes: list[tuple[date, float]], today: date) -> Optional[tuple[bool, date, float, float]]:
    """(상승장?, 전 거래일, 전 거래일 코스피 종가, 60일선). 자료가 60일 안 되거나 낡았으면 None."""
    closes = [(d, v) for d, v in closes if d < today]
    if len(closes) < MA_DAYS:
        return None
    prev_day, last = closes[-1]
    if (today - prev_day).days > STALE_DAYS:
        return None
    ma = sum(v for _, v in closes[-MA_DAYS:]) / MA_DAYS
    return last > ma, prev_day, last, ma


def prev_high(bars: list[dict]) -> Optional[int]:
    """KRX 정규장(09:00~15:30, 15:30 단일가 봉 포함) 1분봉 고가 중 최고."""
    highs = [int(b["high"]) for b in bars if b.get("high") and OPEN <= b["ts"].time() <= SESSION_END]
    return max(highs) if highs else None


def stop_level(fill: float, peak: float) -> tuple[float, bool]:
    """(지금 매도 기준가, 트레일링 켜짐?). 최고가가 체결가 +3% 이상이면 max(체결가 −2%, 최고가 −1%), 아니면 체결가 −2%."""
    hard = fill * (1 - STOP)
    if peak >= fill * (1 + TRAIL_ON):
        return max(hard, peak * (1 - TRAIL)), True
    return hard, False


def _paused(conn, day: date) -> bool:
    """텔레그램 '실전 쉼'만 봄 (실전 자동 멈춤 real_auto_stop 은 적용하지 않음 — 사용자 직접 지시)."""
    try:
        r = conn.execute("SELECT paused FROM real_pause WHERE date = ?", [day]).fetchone()
    except Exception:
        return False
    return bool(r and r[0])


def _load_state(path: str) -> dict:
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            st = json.load(f)
    else:
        st = {}
    st.setdefault("positions", {})
    st.setdefault("done", {})
    st.setdefault("noted", {})
    st.setdefault("history", [])
    return st


class IndexPrevHighRunner:
    label = LABEL

    def __init__(self, client, market, conn, today: date, notify: Optional[Callable[[str], Any]] = None,
                 kospi_fn: Optional[Callable[[], list]] = None, bars_fn: Optional[Callable[[str, date], list]] = None,
                 pause_fn: Optional[Callable[[], bool]] = None, switch_fn: Optional[Callable[[], bool]] = None,
                 now: Optional[datetime] = None, state_path: str = STATE_PATH) -> None:
        self.client, self.market, self.conn, self.today = client, market, conn, today
        self._notify = notify or (lambda text: None)
        self.state_path = state_path
        self.kospi_fn = kospi_fn or self._kospi
        self.bars_fn = bars_fn or self._bars
        self.pause_fn = pause_fn or (lambda: _paused(self.conn, self.today))
        self.switch_fn = switch_fn or switch_on
        self.regime: Optional[tuple[bool, date, float, float]] = None
        self.code: Optional[str] = None
        self.high: Optional[int] = None
        self._setup_try: Optional[datetime] = None
        self._last_tick: Optional[datetime] = None
        self._err_notes = 0
        if hasattr(self.client, "allowed"):
            self.client.allowed = set(ALLOWED_CODES)
        self.conn.execute(SCHEMA)
        self.st = _load_state(state_path)
        self.today_s = f"{today:%Y-%m-%d}"
        self.st["done"] = {d: v for d, v in self.st["done"].items() if d >= f"{today - timedelta(days=10):%Y-%m-%d}"}
        self.st["noted"] = {d: v for d, v in self.st["noted"].items() if d == self.today_s}
        self.st["reverse"] = {d: v for d, v in self.st.get("reverse", {}).items() if d == self.today_s}
        for p in self.st["positions"].values():
            if p.get("status") == "sending":         # 주문 보내다 꺼졌으면 다시 보내지 않음
                p["status"] = "unknown"
                self.notify(f"⚠️ {LABEL} {p.get('name')}({p.get('code')}) 매수 주문을 보내는 중에 스캐너가 꺼졌던 기록 — 다시 주문하지 않음, "
                            f"키움에서 주문·체결 직접 확인 필요 (다음 거래일 09:00 에 계좌 보유가 매수 전보다 늘어 있으면 그만큼 매도해 정리)")
        self._save()
        now = (now or datetime.now()).replace(tzinfo=None)
        try:
            self._setup(now)
        except Exception:
            logging.exception("%s 시작 준비 실패 — 확인 때 다시", LABEL)

    # ------------------------------------------------------------ 기본
    def notify(self, text: str) -> None:
        try:
            self._notify(text)
        except Exception:
            logging.exception("%s 알림 실패", LABEL)

    def _save(self) -> None:
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.st, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.state_path)

    def _kospi(self) -> list:
        from kiwoom_trading.strategies.inverse_split.live import load_kospi_closes
        return load_kospi_closes(getattr(self.market, "client", None), self.today)

    def _bars(self, code: str, day: date) -> list:
        from kiwoom_trading.ingestion.collectors.minute_collector import fetch_minute_bars
        return fetch_minute_bars(self.market.client, code, day, "KRX")

    def _later_trading_day(self, pday: date) -> Optional[date]:
        """pday 와 오늘 사이 평일 중 KODEX 인버스 KRX 1분봉이 있는 날(= 코스피 자료가 빠진 거래일). 없으면 None."""
        d = pday + timedelta(days=1)
        while d < self.today:
            if d.weekday() < 5 and self.bars_fn(DOWN_CODE, d):
                return d
            d += timedelta(days=1)
        return None

    def _done_today(self) -> dict:
        return self.st["done"].setdefault(self.today_s, {})

    def _note_once(self, key: str, text: str) -> None:
        noted = self.st["noted"].setdefault(self.today_s, [])
        if key in noted:
            return
        noted.append(key)
        self._save()
        self.notify(text)

    @property
    def positions(self) -> dict:
        return self.st["positions"]

    def has_position(self) -> bool:
        return any(p.get("status") in LIVE for p in self.positions.values())

    def card_line(self) -> str:
        sw = "켜짐" if self.switch_fn() else "꺼짐(새 매수 안 함)"
        holds = []
        for p in self.positions.values():
            if p.get("status") == "open" and p.get("fill_price"):
                lv, trail = stop_level(p["fill_price"], p.get("peak") or p["fill_price"])
                holds.append(f"{p['name']} {p['fill_qty']}주 보유 (평균 {p['fill_price']:,.0f}원 · 최고 {p.get('peak') or p['fill_price']:,.0f}원 · "
                             f"{'트레일링' if trail else '손절'} 기준 {lv:,.0f}원)")
            elif p.get("status") == "unknown":
                holds.append(f"⚠️ {p['name']} 주문 확인 필요")
        hold = (" · " + " · ".join(holds)) if holds else ""
        rule = f"익절 없음 · 손절 −{STOP:.0%} · +{TRAIL_ON:.0%} 넘게 오른 뒤엔 고점 −{TRAIL:.0%} 매도 · 그 전까지 날 넘겨 보유"
        if self.regime is None or self.high is None:
            return f"🚪 오늘 실전: 지수 전일 고가 돌파 (스위치 {sw}) — 시장 판정·전일 고가는 장 전에 다시 읽음 · {rule}{hold}"
        up, pday, last, ma = self.regime
        return (f"🚪 오늘 실전: 지수 전일 고가 돌파 (스위치 {sw}) — {'상승장' if up else '하락장'}"
                f"(전날 코스피 {last:,.2f} {'>' if up else '≤'} 60일선 {ma:,.2f}) → {NAMES[self.code]}({self.code})만 새로 삼, "
                f"전일({pday:%m-%d}) 고가 {self.high:,}원 위로 가면 계좌 총평가 {SIZE:.0%} 매수 · {rule}. 전역 실전은 계속 중지{hold}")

    # ------------------------------------------------------------ 시장 판정·전일 고가
    def _setup(self, now: datetime) -> bool:
        if self.high is not None:
            return True
        if self._setup_try and (now - self._setup_try).total_seconds() < SETUP_RETRY_SEC:
            return False
        self._setup_try = now
        why = None
        try:
            if self.regime is None:
                closes = self.kospi_fn() or []
                self.regime = decide_regime(closes, self.today)
                if self.regime is None:
                    why = f"코스피 일봉 {len(closes)}일 (60일선 못 구함 또는 자료가 낡음)"
            if self.regime is not None:
                up, pday, last, ma = self.regime
                self.code = UP_CODE if up else DOWN_CODE
                gap = self._later_trading_day(pday)
                h = None if gap is not None else prev_high(self.bars_fn(self.code, pday) or [])
                if gap is not None:   # 12-08 오류: 키움 일봉 실패 → index.duckdb 에 12-07 이 없어 12-04 를 전 거래일로 씀 — 코스피 자료가 빠지면 새로 안 삼
                    self.regime = None
                    why = f"코스피 일봉이 {pday} 까지만 있음 ({gap} 거래 자료 빠짐)"
                elif h is None:
                    why = f"{NAMES[self.code]} 전 거래일({pday}) KRX 1분봉 없음"
                else:
                    self.high = h
                    logging.info("%s: 전날(%s) 코스피 %.2f %s 60일선 %.2f → %s, %s(%s) 전일 고가 %s원", LABEL, pday, last,
                                 ">" if up else "≤", ma, "상승장" if up else "하락장", NAMES[self.code], self.code, f"{h:,}")
                    return True
        except Exception as exc:
            logging.exception("%s 시장 판정·전일 고가 읽기 실패", LABEL)
            why = f"조회 실패 — {exc}"
        logging.warning("%s: 오늘 판정 못 함 (%s) — %s초 뒤 다시", LABEL, why, SETUP_RETRY_SEC)
        if now.time() >= OPEN:
            self._note_once("setup", f"⚠️ {LABEL} 오늘 시장 판정·전일 고가를 못 읽음 ({why})"[:300] + " — 1분마다 다시 읽고, 읽히기 전엔 새로 안 삼 (보유 매도 감시는 그대로)")
        return False

    # ------------------------------------------------------------ 한 번 확인
    def tick(self, now: datetime) -> None:
        now = now.replace(tzinfo=None)
        if self._last_tick and (now - self._last_tick).total_seconds() < TICK_GAP_SEC:
            return
        self._last_tick = now
        try:
            self._tick(now)
        except Exception as exc:
            logging.exception("%s 확인 실패", LABEL)
            self._err_notes += 1
            if self._err_notes in (1, 10, 50):
                self.notify(f"⚠️ {LABEL} 확인 실패 — {exc}"[:400])

    def _tick(self, now: datetime) -> None:
        tm = now.time()
        for p in list(self.positions.values()):
            if p.get("status") == "ordered":
                self._check_buy_order(now, p)
        for p in list(self.positions.values()):
            if p.get("exit", {}).get("status") == "selling":
                self._check_sell(now, p)
        if not (OPEN <= tm < END):
            if tm < OPEN:
                self._setup(now)
            return
        for p in list(self.positions.values()):
            ex = p.get("exit", {}).get("status")
            if ex == "selling":
                continue
            if ex == "pending":                      # 매도하기로 했는데 주문이 실패한 상태 — 1분마다 매도만 다시
                self._exit(now, p, p["exit"]["reason"])
                continue
            st = p["status"]
            if st == "retry" and p["day"] < self.today_s:   # 어제 못 다시 보낸 주문 — 오늘은 오늘 판정대로 새로
                del self.positions[p["code"]]
                self._save()
                continue
            if st in ("ordered", "sending") and p["day"] < self.today_s:   # 전날 주문이 체결 확인 없이 남음 (그날 조회 안 됨)
                p["status"] = st = "unknown"
                self._save()
            if st == "unknown":
                if p["day"] < self.today_s:
                    self._settle_unknown(now, p)
                continue                             # 오늘 주문이 확인 필요면 오늘은 이 종목 더 안 삼
            if st == "open":
                self._stop_check(now, p)
                continue
            if st == "retry" and (now - _dt(p["last_fail_ts"])).total_seconds() >= RETRY_GAP_SEC:
                why = self._blocked()
                if why:
                    del self.positions[p["code"]]
                    self._save()
                    self.notify(f"⏭ {LABEL} {p['name']} 다시 주문 안 함 — {why}")
                    continue
                self._order(now, p["code"], p.get("signal_price"), (p.get("why") or "") + " · 다시 주문", retry=p)
        self._gap_fail_step(now)
        self._buy_step(now)

    # ------------------------------------------------------------ ① 갭 돌파 실패 → 반대 ETF (12-08 사용자)
    def _rev(self) -> dict:
        return self.st.setdefault("reverse", {}).setdefault(self.today_s, {})

    def _gap_fail_step(self, now: datetime) -> None:
        """시가가 전일 고가 위(갭 돌파)였는데 09:30 전에 KRX 현재가가 전일 고가 이하로 내려오면 → 그날 판정 ETF 를 정리(들고 있으면 시장가 매도)하고
        반대 ETF(KODEX 인버스 ↔ 상승장 ETF)를 계좌 총평가 100% 로 삼. 하루 한 번, 매도 규칙은 같음 (12-08 사용자 '①번 갭 돌파 실패 반대 규칙 넣어줘')."""
        if self.high is None or self.code is None:
            return
        rev = self._rev()
        if rev.get("status") == "done":
            return
        tm = now.time()
        code, opp = self.code, (DOWN_CODE if self.code == UP_CODE else UP_CODE)
        if "gap" not in rev:                         # 시가 = 오늘 첫 체결이 있는 시세에서 (장 전 낡은 시세 거름)
            q = self.market.quote(code, integrated=False)
            o = int(getattr(q, "open", 0) or 0) if q else 0
            if q and o and int(getattr(q, "volume", 0) or 0) > 0:
                rev["gap"], rev["open"] = o > self.high, o
                self._save()
            elif tm >= GAP_LOOK_UNTIL:
                rev["gap"] = False
                self._save()
            return
        if not rev["gap"]:
            return
        if rev.get("status") is None:
            if tm >= FAIL_UNTIL:
                rev["status"] = "done"
                self._save()
                return
            q = self.market.quote(code, integrated=False)
            if not q or not q.price or float(q.price) > self.high:
                return
            rev.update(status="pending", ts=_iso(now), price=float(q.price))
            self._done_today().setdefault(code, "gap_fail")      # 오늘 판정 ETF 는 더 안 삼
            self._save()
            self.notify(f"↪️ {LABEL} 갭 돌파 실패 — {NAMES[code]} 시가 {rev['open']:,}원이 전일 고가 {self.high:,}원 위였는데 "
                        f"{tm:%H:%M} 지금 {float(q.price):,.0f}원으로 내려옴 → {NAMES[code]} 정리하고 {NAMES[opp]} 로 바꿈")
        p = self.positions.get(code)
        if p:
            st, ex = p.get("status"), p.get("exit", {}).get("status")
            if st == "retry":
                del self.positions[code]
                self._save()
            elif st == "open" and ex in (None, "none"):
                self._exit(now, p, f"갭 돌파 실패 — 전일 고가 {self.high:,}원 아래로 (반대 {NAMES[opp]} 로 바꿈)")
            return                                   # 매도·주문 정리가 끝난 뒤에 반대 ETF 삼
        if opp in self.positions or self._done_today().get(opp):
            rev["status"] = "done"
            self._save()
            return
        blocked = self._blocked()
        if blocked:
            self._note_once(f"rev_blocked:{blocked}", f"⏭ {LABEL} 갭 돌파 실패 반대 매수 안 함 — {NAMES[opp]} · 이유: {blocked}")
            return
        q = self.market.quote(opp, integrated=False)
        if not q or not q.price:
            return
        self._order(now, opp, float(q.price), f"갭 돌파 실패 반대 — {NAMES[code]} 가 전일 고가 {self.high:,}원 아래로 내려옴 → {NAMES[opp]}")
        if opp in self.positions or self._done_today().get(opp):
            rev["status"] = "done"
            self._save()

    # ------------------------------------------------------------ 매수
    def _blocked(self) -> Optional[str]:
        if not self.switch_fn():
            return f"스위치 꺼짐 (.env.local {ENV_FLAG}=off)"
        if self.pause_fn():
            return "텔레그램 '실전 쉼'"
        return None

    def _buy_step(self, now: datetime) -> None:
        if not self._setup(now):
            return
        code = self.code
        if code in self.positions or code in self._done_today():
            return                                   # 들고 있는 동안·오늘 이미 산 종목은 안 삼
        q = self.market.quote(code, integrated=False)
        if not q or not q.price or float(q.price) <= self.high:
            return
        price = float(q.price)
        why = f"KRX 현재가 {price:,.0f}원이 전일 고가 {self.high:,}원 위 ({'상승장' if self.regime[0] else '하락장'} → {NAMES[code]})"
        blocked = self._blocked()
        if blocked:
            self._note_once(f"blocked:{code}:{blocked}", f"⏭ {LABEL} 신호 왔지만 안 삼 — {NAMES[code]}({code}) {why} · 이유: {blocked} "
                                                          f"(새 매수만 멈춤, 풀리면 그때도 고가 위면 삼)")
            logging.info("%s 신호 왔지만 안 삼: %s", LABEL, blocked)
            return
        self._order(now, code, price, why)

    def _order(self, now: datetime, code: str, signal_price: Optional[float], why: str, retry: Optional[dict] = None) -> None:
        if code not in ALLOWED_CODES:
            logging.error("%s 허용 종목 아님 %s — 주문 안 함", LABEL, code)
            return
        name = NAMES[code]
        q = self.market.quote(code, integrated=False)
        if not q or not q.price:
            logging.info("%s: 시세 없음 — 다음 확인 때", LABEL)
            return
        price = float(q.price)
        limit = tick_up(price * (1 + LIMIT_UP))
        base = float(getattr(q, "base_price", 0) or 0)
        cap = upper_limit(base) if base else 0
        if cap and limit > cap:
            limit = cap
        total = int(self.client.total_eval())
        cash = int(self.client.cash())
        budget = int(total * SIZE)
        qty = int(min(budget, cash) // limit)
        done = self._done_today()
        if qty < 1:
            done[code] = "skipped"
            self.positions.pop(code, None)
            self._save()
            note = f"총평가 {total:,}원 × {SIZE:.0%} = {budget:,}원 · 주문 가능 {cash:,}원 < 1주 지정가 {limit:,}원"
            self.notify(f"⏭ {LABEL} {name}({code}) 매수 건너뜀 — 1주도 못 삼 ({note})\n  {why}")
            logging.info("%s 건너뜀: %s", LABEL, note)
            return
        baseline = retry["baseline_qty"] if retry else int(self.client.holding_qty(code))
        attempt = int(retry.get("attempts", 1)) + 1 if retry else 1
        p = {"code": code, "name": name, "day": self.today_s, "status": "sending", "attempts": attempt,
             "signal_price": signal_price, "why": why, "baseline_qty": baseline, "total_eval": total, "budget": budget,
             "exit": {"status": "none", "fails": 0}}
        done[code] = "bought"
        self.positions[code] = p
        self._save()                                 # 주문 직전 저장 — 꺼졌다 켜져도 두 번 주문 안 함
        ask1, bid1 = self._book(code)
        try:
            try:
                no = self.client.limit_buy(code, qty, limit)
            except RuntimeError as exc:               # '[2000](855056:매수증거금이 부족합니다. 46주 매수가능)'
                m = re.search(r"(\d+)주 매수가능", str(exc))
                if not m or not 0 < int(m.group(1)) < qty:
                    raise
                qty = int(m.group(1))
                no = self.client.limit_buy(code, qty, limit)
        except Exception as exc:
            logging.exception("%s 매수 주문 실패", LABEL)
            self._fail(now, p, f"매수 주문 실패 — {exc}")
            return
        tid = f"IPH-{self.today:%Y%m%d}-{code}" + ("" if attempt == 1 else "b")
        p.update(status="ordered", order_no=no, qty=qty, limit=limit, price=price, order_ts=_iso(now), tid=tid)
        self._save()
        self.conn.execute("""INSERT OR REPLACE INTO real_trades (id, date, code, name, kind, qty, buy_order_no, buy_ts, buy_price, status, note,
                                                                 signal_price, order_price, ask1, bid1)
                             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'ordered', ?, ?, ?, ?, ?)""",
                          [tid, self.today, code, name, KIND, qty, no, now, price,
                           f"{why} · 총평가 {total:,}원의 {SIZE:.0%} · 익절 없음 · 손절 −{STOP:.0%} · +{TRAIL_ON:.0%} 뒤 고점 −{TRAIL:.0%} · 날 넘겨 보유 (사용자 직접 지시 12-07)",
                           signal_price, float(limit), ask1, bid1])
        self.notify(f"🔴 실전 매수 주문 [{LABEL}] {name}({code}) {qty}주 × 약 {price:,.0f}원 = {qty * price:,.0f}원 "
                    f"(지정가 {limit:,}원, 주문 {no}) · 총평가 {total:,}원의 {SIZE:.0%}\n  {why}")
        logging.info("%s 매수 주문 %s %s주 지정가 %s (주문 %s)", LABEL, code, qty, limit, no)

    def _fail(self, now: datetime, p: dict, msg: str) -> None:
        again = int(p.get("attempts", 1)) < 2 and now.time() < END
        if again:
            p.update(status="retry", last_fail_ts=_iso(now), note=msg[:200])
        else:
            self.positions.pop(p["code"], None)
        self._save()
        self.notify(f"⚠️ {LABEL} {p['name']} {msg}"[:300] + (" — 1분 뒤 한 번 다시 주문" if again else " — 오늘 이 종목은 안 삼"))

    def _book(self, code: str) -> tuple[Optional[float], Optional[float]]:
        fn = getattr(self.client, "best_quote", None)
        if fn is None:
            return None, None
        try:
            return fn(code)
        except Exception:
            logging.warning("%s 호가 조회 실패 (체결 차이 기록만 빠짐)", LABEL)
            return None, None

    # ------------------------------------------------------------ 체결 확인
    def _check_buy_order(self, now: datetime, p: dict) -> None:
        if _dt(p["order_ts"]).date() != self.today:
            return
        got, px = self.client.fill_info(p["order_no"], p["code"])
        waited = (now - _dt(p["order_ts"])).total_seconds()
        if got < p["qty"] and waited >= FILL_WAIT_SEC:
            try:
                self.client.cancel(p["order_no"], p["code"])
            except Exception:
                logging.exception("%s 남은 수량 취소 실패", LABEL)
            got, px = self.client.fill_info(p["order_no"], p["code"])
            if not got:
                self.conn.execute("UPDATE real_trades SET status = 'failed', note = coalesce(note, '') || ? WHERE id = ?",
                                  [f" · 지정가 {FILL_WAIT_SEC // 60}분 미체결 → 취소", p["tid"]])
                self._fail(now, p, f"지정가 {p['limit']:,}원 {FILL_WAIT_SEC // 60}분 안에 체결 안 됨 → 취소")
                return
            if got < p["qty"]:
                self.notify(f"🔴 {LABEL} {p['name']} 일부만 체결 {got}/{p['qty']}주 — 남은 수량 취소")
        elif got < p["qty"] or not px:
            return
        p.update(status="open", fill_qty=int(got), fill_price=float(px), fill_ts=_iso(now), peak=float(px))
        self._save()
        self.conn.execute("UPDATE real_trades SET qty = ?, buy_price = ?, fill_price = ?, peak = ?, status = 'open' WHERE id = ?",
                          [int(got), float(px), float(px), float(px), p["tid"]])
        self.notify(f"🔴 실전 매수 체결 [{LABEL}] {p['name']} {got}주 × {px:,.0f}원 · 손절 {px * (1 - STOP):,.0f}원(−{STOP:.0%}) · "
                    f"{px * (1 + TRAIL_ON):,.0f}원(+{TRAIL_ON:.0%}) 넘게 오르면 고점 −{TRAIL:.0%} 매도 · 익절 없음 · 날 넘겨 보유")
        logging.info("%s 체결 %s주 × %s", LABEL, got, px)

    # ------------------------------------------------------------ 손절·트레일링·매도
    def _stop_check(self, now: datetime, p: dict) -> bool:
        fill = float(p["fill_price"])
        q = self.market.quote(p["code"], integrated=False)
        if not q or not q.price:
            return False
        px = float(q.price)
        peak = float(p.get("peak") or fill)
        new_peak = max(peak, px)
        if p["day"] < self.today_s and getattr(q, "high", None):   # 체결 다음 거래일부터는 그날 KRX 고가도 (확인 사이에 친 고점)
            new_peak = max(new_peak, float(q.high))
        if new_peak > peak:
            p["peak"] = new_peak
            self._save()
            if p.get("tid"):
                self.conn.execute("UPDATE real_trades SET peak = ? WHERE id = ?", [new_peak, p["tid"]])
        level, trail = stop_level(fill, new_peak)
        if px <= level:
            why = (f"트레일링 — 최고 {new_peak:,.0f}원(+{new_peak / fill - 1:.1%}) 에서 −{TRAIL:.0%} 기준 {level:,.0f}원 이하 (평균 {fill:,.0f}원 → 지금 {px:,.0f}원)"
                   if trail else f"손절 −{STOP:.0%} (평균 {fill:,.0f}원 → 지금 {px:,.0f}원)")
            self._exit(now, p, why, px)
            return True
        return False

    def _settle_unknown(self, now: datetime, p: dict) -> None:
        """확인 필요였던 매수(주문 중 꺼짐·전날 체결 확인 못 함) — 체결가를 모르므로 다음 거래일 09:00 에 계좌 보유가 매수 전보다 늘었으면 그만큼 매도."""
        held = int(self.client.holding_qty(p["code"]))
        extra = min(held, max(0, held - int(p.get("baseline_qty") or 0)))
        if extra < 1:
            self._close_record(p, None, None, "확인 필요였던 주문 — 계좌에 늘어난 수량 없음 (체결 안 된 것으로 봄)")
            self.notify(f"🔴 {LABEL} {p['name']} 확인 필요였던 주문 정리 — 계좌 보유 {held}주 (매수 전 {p.get('baseline_qty')}주), 팔 것 없음")
            return
        tid = p.get("tid") or f"IPH-{p['day'].replace('-', '')}-{p['code']}"
        p.update(status="open", fill_qty=extra, tid=tid)
        if not self.conn.execute("SELECT count(*) FROM real_trades WHERE id = ?", [tid]).fetchone()[0]:
            self.conn.execute("""INSERT INTO real_trades (id, date, code, name, kind, qty, buy_ts, status, note)
                                 VALUES (?, ?, ?, ?, ?, ?, ?, 'open', '확인 필요였던 주문 — 계좌에 늘어난 수량으로 정리')""",
                              [tid, date.fromisoformat(p["day"]), p["code"], p["name"], KIND, extra, now])
        else:
            self.conn.execute("UPDATE real_trades SET qty = ?, status = 'open' WHERE id = ?", [extra, tid])
        self._save()
        self._exit(now, p, f"확인 필요였던 주문 — 체결가를 몰라 계좌에 늘어난 {extra}주 다음 거래일 09:00 매도")

    def _exit(self, now: datetime, p: dict, reason: str, sig_px: Optional[float] = None) -> None:
        ex = p.setdefault("exit", {"status": "none", "fails": 0})
        if ex.get("last_fail_ts") and (now - _dt(ex["last_fail_ts"])).total_seconds() < RETRY_GAP_SEC:
            return
        if ex.get("status") != "pending":
            ex.update(status="pending", reason=reason)   # 한 번 매도하기로 하면 되돌리지 않음
            self._save()
        held = int(self.client.holding_qty(p["code"]))
        base = int(p.get("baseline_qty") or 0)
        qty = min(int(p["fill_qty"]), held, max(0, held - base))
        if qty < 1:
            self._close_record(p, None, None, f"팔 수량 없음 (계좌 {held}주, 매수 전 {base}주)")
            self.notify(f"⚠️ {LABEL} 매도 못 함 — {p['name']} 계좌 매도 가능 {held}주 (매수 전 {base}주), 기록상 {p['fill_qty']}주 · 직접 확인 필요")
            return
        if sig_px is None:
            try:
                q = self.market.quote(p["code"], integrated=False)
                sig_px = float(q.price) if q and q.price else None
            except Exception:
                sig_px = None
        sask, sbid = self._book(p["code"])
        try:
            no = self.client.market_order("sell", p["code"], qty)
        except Exception as exc:
            logging.exception("%s 매도 주문 실패", LABEL)
            ex["fails"] = int(ex.get("fails", 0)) + 1
            ex["last_fail_ts"] = _iso(now)
            self._save()
            if ex["fails"] == 1 or ex["fails"] % SELL_RETRY_NOTE_EVERY == 0:
                self.notify(f"⚠️ {LABEL} 매도 주문 실패 {ex['fails']}번째 ({reason}) — {exc}"[:300] + " · 1분마다 다시 시도")
            return
        ex.update(status="selling", order_no=no, qty=qty, reason=reason, ts=_iso(now), signal_price=sig_px)
        self._save()
        self.conn.execute("""UPDATE real_trades SET status = 'selling', sell_order_no = ?, sell_ts = ?, reason = ?, sell_signal_price = ?,
                             sell_order_price = NULL, sell_ask1 = ?, sell_bid1 = ? WHERE id = ?""",
                          [no, now, reason, sig_px, sask, sbid, p.get("tid")])
        self.notify(f"🔴 실전 매도 주문 [{LABEL}] {p['name']}({p['code']}) {qty}주 시장가 — {reason} (주문 {no})")
        logging.info("%s 매도 주문 %s %s주 %s (주문 %s)", LABEL, p["code"], qty, reason, no)

    def _check_sell(self, now: datetime, p: dict) -> None:
        ex = p["exit"]
        got, px = self.client.fill_info(ex["order_no"], p["code"])
        if not px or got < ex["qty"]:
            return
        fill = p.get("fill_price")
        pnl = ex["qty"] * (px - fill) - ex["qty"] * fill * _cost(p["code"]) if fill else None
        ex.update(status="closed", price=float(px), pnl=pnl, filled_ts=_iso(now))
        self._close_record(p, float(px), pnl, ex["reason"])
        self.notify(f"🔴 실전 매도 체결 [{LABEL}] {p['name']} {ex['qty']}주 × {px:,.0f}원 — "
                    + (f"{pnl:+,.0f}원" if pnl is not None else "손익 모름(매수가 확인 필요)") + f" ({ex['reason']})")
        logging.info("%s 매도 체결 %s주 × %s, 손익 %s", LABEL, ex["qty"], px, pnl)

    def _close_record(self, p: dict, px: Optional[float], pnl: Optional[float], reason: str) -> None:
        if p.get("tid"):
            self.conn.execute("UPDATE real_trades SET sell_price = ?, pnl = ?, status = 'closed', reason = coalesce(reason, ?) WHERE id = ?",
                              [px, pnl, reason, p["tid"]])
        p["closed_reason"] = reason
        p["status"] = "closed"
        self.st["history"] = (self.st["history"] + [p])[-50:]
        self.positions.pop(p["code"], None)
        self._save()


# ------------------------------------------------------------ 스캐너가 부르는 곳
def load_runner(today: date, market, conn, notify=None, client_factory: Optional[Callable[[], Any]] = None,
                now: Optional[datetime] = None, state_path: str = STATE_PATH, switch_fn: Optional[Callable[[], bool]] = None,
                **kw) -> Optional[IndexPrevHighRunner]:
    """스위치가 켜져 있거나 정리할 보유가 있으면 실행기 (실계좌 클라이언트 만듦), 아니면 None.
    ⏸ TRADING_HALT·KIWOOM_REAL_TRADING=off 는 보지 않음 (사용자 직접 지시 예외)."""
    switch_fn = switch_fn or switch_on
    st = _load_state(state_path)
    held = any(p.get("status") in LIVE for p in st["positions"].values())
    if not switch_fn() and not held:
        logging.info("%s: 스위치 꺼짐 (%s) · 보유 없음 — 실행 안 함", LABEL, ENV_FLAG)
        return None
    if client_factory is None:
        from kiwoom_trading.execution.real import build_real_client
        client_factory = build_real_client
    r = IndexPrevHighRunner(client_factory(), market, conn, today, notify=notify, now=now, state_path=state_path,
                            switch_fn=switch_fn, **kw)
    logging.info("%s 실행기: %s", LABEL, r.card_line())
    return r
