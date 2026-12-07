"""주도주 스크리너 — 장중 실시간 포착 (1분마다).

    .venv\\Scripts\\python.exe -m kiwoom_trading.screener.run_intraday              # 08:00~20:00 반복 (NXT 프리·애프터마켓 포함)
    .venv\\Scripts\\python.exe -m kiwoom_trading.screener.run_intraday --once --force --no-telegram   # 1회 점검

- 매 주기: 실시간 조회 순위(1분, 당일 누적) + 거래대금 상위 100 → 후보 → 조건 판정
- 새로 조건을 만족한 종목만 텔레그램으로 알림 (같은 날 같은 종목은 1회)
- 텔레그램으로 '멈춰'(또는 중지/정지/stop)를 보내면 5초 안에 스캐너 종료
- 텔레그램으로 '정리'(또는 요약/현황)를 보내면 오늘 포착 종목·테마·매수 신호를 표로 전송 (daily_summary.py)
- 매수 신호: 전일 '다음 거래일 관심 종목' + 전일 '쉬어 가는 주도주' + 장중 포착 종목 + 조기 트리거 종목의
  1분봉에서 지지 반등/돌파 후 눌림 → 🎯 알림
- 테마 특징주 트랙(theme_track.py): 🔥 조회 상위 + 7% + 대금 100억 / 🧩 같은 테마 2종목↑ 급등 → 즉시 알림 + 감시
- 조기 발굴(early_watch.py): ②조회 급등 → 감시 추가(30분마다 👀 요약), ③대금 가속 → 🚀, ⑤조기 주도주(09:15 전 500억&+3%) → 🏁 즉시 알림 + 감시 추가 → 장중 외국인·기관 잠정치로 🏁✅ 수급 확인, ④08:50 🌅 프리마켓 주목
- 순위 스냅샷과 포착 기록, 장중 외국인·기관 잠정치(5분마다 확인, 바뀔 때만)는 data/screener.duckdb 에 저장 (추후 백테스트용)
- 🎯 신호 모의투자(paper_trader.py): 키움 모의 서버로 시장가 매수 → 손절·추적·15:19 정리 (NXT 프리·애프터장은 가상 체결) → 15:40·19:55 당일·누적 리포트
  (실주문은 KRX 정규장만, --once 또는 --no-paper 면 주문하지 않음)
- 로그: data/logs/screener_YYYYMMDD.log
"""
import argparse
import logging
import os
import sys
import time
from datetime import datetime, time as dtime, timedelta
from typing import Optional

import duckdb

if __package__ is None or __package__ == "":
    sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from kiwoom_trading.common.config import KST
from kiwoom_trading.common.daily_store import DEFAULT_DB_PATH, PROJECT_ROOT, load_env
from kiwoom_trading.common.keep_awake import prevent_sleep_until_exit
from kiwoom_trading.common.telegram import peek_messages, send_telegram_message
from kiwoom_trading.ingestion.collectors.daily_backfill import build_client
from kiwoom_trading.screener.conditions import format_evaluation
from kiwoom_trading.screener.daily_summary import SUMMARY_WORDS, PriceBoard, build_summary
from kiwoom_trading.screener.early_watch import EarlyDetector, EarlyHit, format_premarket, format_watch_adds
from kiwoom_trading.screener.engine import Screener
from kiwoom_trading.screener.market_data import KiwoomMarket
from kiwoom_trading.execution.paper import PaperTrader, build_mock_client, mock_configured
from kiwoom_trading.common import cafe_universe, halt, retired
from dataclasses import replace
from kiwoom_trading.screener.intraday_signals import QualityConfig, Signal
from kiwoom_trading.strategies.bigcap_flow.live import KIND as BIGCAP_KIND, BigcapFlowWatcher
from kiwoom_trading.strategies.early_nine.live import KIND as NINE_KIND, EarlyNineWatcher
from kiwoom_trading.strategies.inverse.live import KIND as INVERSE_KIND, WEAK_KIND, InverseGapWatcher, WeakInverseWatcher
from kiwoom_trading.strategies.contra_close.live import KIND as CONTRA_KIND, ContraCloseWatcher
from kiwoom_trading.strategies.danswer.rebreak import KIND as REBREAK_KIND, ClosingRebreakWatcher
from kiwoom_trading.strategies.danswer.watch import DanswerWatch
from kiwoom_trading.strategies.danswer.close import KIND as DANSWER_KIND, DanswerCloseWatcher, load_danswer_context
from kiwoom_trading.strategies.resistance_retest.live import RETEST_KIND, RetestWatcher, find_retest
from kiwoom_trading.screener.early_leader_log import EarlyLeaderLog, load_universe as load_early_universe
from kiwoom_trading.strategies.premarket_reclaim.live import KIND as RECLAIM_KIND, ReclaimWatcher, load_candidates as load_reclaim_cands
from kiwoom_trading.strategies.regime_plays.live import (BLOCK_KIND, NEWHIGH_KIND, UP_KIND, BlockedHighWatcher, NewHighWatcher, UpOpenWatcher,
                                                  load_block_candidates, load_newhigh_candidates)
from kiwoom_trading.strategies.centerline.live import KIND as CENTER_KIND, CenterlineWatcher, load_picks as load_center_picks
from kiwoom_trading.strategies.after_align.live import KIND as ALIGN_KIND, AfterAlignWatcher, load_picks as load_align_picks
from kiwoom_trading.strategies.fractal_cycle.live import KIND as FRACTAL_KIND, FractalContext, FractalWatcher
from kiwoom_trading.strategies.crash_rebound.live import ADD_TAG as CRASH_ADD, HALF_TAG as CRASH_HALF, KIND as CRASH_KIND, CrashContext, CrashWatcher
from kiwoom_trading.strategies.kell_squeeze.live import (KIND_D as KELL_D_KIND, KIND_M as KELL_M_KIND, KellDailyContext, KellDailyWatcher,
                                                         KellMinuteWatcher, KellSelector)
from kiwoom_trading.strategies.heikin_ashi.live import KIND_D as HA_D_KIND, KIND_M as HA_M_KIND, HaDailyContext, HaDailyWatcher, HaMinuteWatcher
from kiwoom_trading.strategies.vol_breakout.live import KIND as VB_KIND, VbContext, VbWatcher
from kiwoom_trading.strategies.turtle.live import KIND as TURTLE_KIND, TurtleContext, TurtleWatcher, trade_stats as turtle_stats
from kiwoom_trading.strategies.trend_hold.live import KIND as TREND_KIND, TrendHoldWatcher, load_trend_picks, ma_breaks
from kiwoom_trading.execution.small import SmallAccount
from kiwoom_trading.execution import real as real_inverse
from kiwoom_trading.screener.playbook_card import build_card
from kiwoom_trading.common import us_market
from kiwoom_trading.strategies.jeonhwang.live import JeonhwangAccount, load_jh_context
from kiwoom_trading.strategies.hong_limitup.live import HONG_KIND, HongAccount, load_prev_limitups
from kiwoom_trading.execution.experiment_report import build as build_experiment_report
from kiwoom_trading.strategies.cafe_leader.live import KIND as CAFE_KIND, STOP as CAFE_STOP, CafeLeaderWatcher, load_cafe_context
from kiwoom_trading.strategies.hong_styles.live import HongStylesAccount, load_hs_context
from kiwoom_trading.strategies.event_scenario.live import TRUST_KIND, EventScenarioBooks, load_event_context
from kiwoom_trading.strategies.after_grind.live import AfterGrindBook
from kiwoom_trading.strategies.us_couple.live import UsCoupleBook
from kiwoom_trading.strategies.flow_after_dip.live import FlowAfterDipBook
from kiwoom_trading.strategies.inverse_split.live import InverseCrossBook, WeakInverseBook
from kiwoom_trading.strategies.open_fade.live import OpenFadeBook
from kiwoom_trading.strategies.qullamaggie.live import QullaBook, QullaContext, rank_universe as qulla_rank
from kiwoom_trading.screener.market_regime import MarketRegime
from kiwoom_trading.screener.surge_groups import SurgeGroups
from kiwoom_trading.strategies.leader_shape.live import KIND as LEADER_KIND, LeaderShapeWatcher
from kiwoom_trading.strategies.pullback_breakout.live import KIND as PULLBACK_KIND, PullbackWatcher
from kiwoom_trading.strategies.hamburger.live import KIND as BURGER_KIND, HamburgerWatcher
from kiwoom_trading.screener.signal_watch import SignalWatcher, format_signals
from kiwoom_trading.screener.store import ScreenerStore
from kiwoom_trading.screener.strong_list import StrongListWatcher
from kiwoom_trading.screener.theme_track import ThemeTracker, build_peer_graph, format_clusters, format_features


MARKET_OPEN = dtime(8, 0)          # NXT 프리마켓 시작 (KRX 정규장 09:00)
MARKET_SCAN_END = dtime(20, 0)     # NXT 애프터마켓 종료 (KRX 정규장 15:30)
HOLIDAY_CHECK_AFTER = dtime(8, 10)


def _setup_logging(now: datetime) -> None:
    log_dir = os.path.join(PROJECT_ROOT, "data", "logs")
    os.makedirs(log_dir, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(os.path.join(log_dir, f"screener_{now:%Y%m%d}.log"), encoding="utf-8"), logging.StreamHandler()],
    )


STOP_WORDS = {"멈춰", "중지", "정지", "stop"}
PAUSE_WORDS = {"실전 쉼", "실전쉼", "실전 쉬어", "실전 꺼"}      # 그날 실전 새 매수만 멈춤 (2026-11-10 사용자 '1번')
RESUME_WORDS = {"실전 재개", "실전재개", "실전 켜"}
STOP_CHECK_SECONDS = 5


class StopListener:
    """텔레그램 명령 감지: '멈춰' → 스캐너 종료, '정리' → 오늘 포착 종목·테마·매수 신호 표 전송.

    등록된 채팅방에서, 스캐너 시작 이후에 온 메시지만 본다. '정리' 는 메시지(update_id)당 한 번만 답한다.
    """

    def __init__(self, enabled: bool, on_summary=None, on_tick=None, on_pause=None) -> None:
        load_env()
        self.enabled = enabled
        self.chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
        self.started_at = time.time()
        self._last_check = 0.0
        self.on_summary = on_summary
        self.on_tick = on_tick            # 기다리는 동안 5초마다 호출 (모의투자 보유 종목 감시)
        self.on_pause = on_pause          # '실전 쉼'(True) / '실전 재개'(False)
        self._handled: set = set()

    def requested(self) -> Optional[str]:
        if not self.enabled or not self.chat_id or time.monotonic() - self._last_check < STOP_CHECK_SECONDS:
            return None
        self._last_check = time.monotonic()
        for msg in peek_messages():
            text = msg["text"].strip().lstrip("/").rstrip("!.~ ").lower()
            if msg["chat_id"] != self.chat_id or msg["date"] < self.started_at:
                continue
            if text in STOP_WORDS:
                return msg["text"]
            if (text in PAUSE_WORDS or text in RESUME_WORDS) and self.on_pause and msg["update_id"] not in self._handled:
                self._handled.add(msg["update_id"])
                try:
                    self.on_pause(text in PAUSE_WORDS)
                except Exception:
                    logging.exception("'실전 쉼/재개' 처리 실패")
                continue
            if text in SUMMARY_WORDS and self.on_summary and msg["update_id"] not in self._handled:
                self._handled.add(msg["update_id"])
                try:
                    self.on_summary()
                except Exception:
                    logging.exception("'정리' 응답 실패")
        return None

    def sleep(self, seconds: float) -> Optional[str]:
        """seconds 동안 기다리되, 그 사이 '멈춰'가 오면 즉시 반환."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.on_tick:
                try:
                    self.on_tick()
                except Exception:
                    logging.exception("기다리는 중 작업 실패")
            command = self.requested()
            if command:
                return command
            time.sleep(min(STOP_CHECK_SECONDS, max(0.0, end - time.monotonic())))
        return self.requested()


INVESTOR_EVERY_MINUTES = 5          # 장중 외국인·기관 잠정치 확인 주기 (실제 갱신은 하루 5~6번)
INVESTOR_WINDOW = (dtime(9, 10), dtime(15, 45))
PROGRAM_EVERY_MINUTES = 10          # 종목별 프로그램 매매(ka90004) 저장 주기 — 전 종목 한 번에 약 18초라 10분
PROGRAM_WINDOW = (dtime(9, 0), dtime(15, 45))


class InvestorRecorder:
    """장중 외국인·기관 순매수 잠정치(ka10063)를 5분마다 확인해서 바뀌었을 때만 저장 → 추후 수급 백테스트용.
    종목별 프로그램 순매수(ka90004)도 10분마다 저장한다 (외인 방향 대용, 과거 날짜 조회 불가라 쌓아야 함)."""

    def __init__(self, on_snapshot=None) -> None:
        self.last_check: Optional[datetime] = None
        self.last_program: Optional[datetime] = None
        self.last_sum: dict[str, int] = {}
        self.on_snapshot = on_snapshot          # (now, investor, values) — 새 잠정치가 들어오면 호출

    def step(self, now: datetime, market: KiwoomMarket, store: ScreenerStore) -> None:
        try:
            self.step_program(now, market, store)
        except Exception:
            logging.exception("장중 프로그램 매매 스냅샷 실패")
        self.step_provisional(now, market, store)

    def step_program(self, now: datetime, market: KiwoomMarket, store: ScreenerStore) -> None:
        if not (PROGRAM_WINDOW[0] <= now.time() <= PROGRAM_WINDOW[1]):
            return
        if self.last_program and now - self.last_program < timedelta(minutes=PROGRAM_EVERY_MINUTES):
            return
        self.last_program = now
        values = market.program_intraday(now.strftime("%Y%m%d"))
        store.save_program_intraday(now.replace(tzinfo=None), values)
        logging.info("장중 프로그램 매매 스냅샷 저장: %s종목", len(values))

    def step_provisional(self, now: datetime, market: KiwoomMarket, store: ScreenerStore) -> None:
        if not (INVESTOR_WINDOW[0] <= now.time() <= INVESTOR_WINDOW[1]):
            return
        if self.last_check and now - self.last_check < timedelta(minutes=INVESTOR_EVERY_MINUTES):
            return
        self.last_check = now
        for investor, code in (("foreign", "6"), ("institution", "7")):
            values = market.investor_intraday(code)
            checksum = sum(abs(v) for v in values.values())
            if values and checksum != self.last_sum.get(investor):
                self.last_sum[investor] = checksum
                store.save_investor_intraday(now.replace(tzinfo=None), investor, values)
                logging.info("장중 %s 수급 스냅샷 저장: %s종목", investor, len(values))
                if self.on_snapshot:
                    self.on_snapshot(now, investor, values)


ADD_SUMMARY_MINUTES = 30   # 조회 급등 감시 추가 알림은 30분마다 묶어서 (매수 신호 🎯 는 즉시)
URGENT_HEADERS = {         # 즉시 알림하는 조기 트리거
    "조기 주도주": "🏁 조기 주도주 {now:%H:%M} — 09:15 전 누적 대금 500억 & +3% (그날 주도주 적중 약 38%, 수급 확인은 09:20 이후)",
    "대금 가속": "🚀 거래대금 가속 — 오늘의 주도주 {now:%H:%M} (그날 최종 대금 50위 적중 95%)",
}


class ThemeRunner:
    """테마 특징주 트랙: 🔥 테마 특징주 / 🧩 테마 형성 → 즉시 알림 + 감시 목록 추가 (대형 주도주 트랙과 별도)."""

    def __init__(self, screener: Screener, watcher: SignalWatcher, store: ScreenerStore, now: datetime,
                 board: Optional[PriceBoard] = None) -> None:
        self.board = board
        conn = duckdb.connect(DEFAULT_DB_PATH, read_only=True)
        try:
            peers = build_peer_graph(conn, now.date())
        finally:
            conn.close()
        self.tracker = ThemeTracker(screener.names, screener.sectors, peers, screener.theme_map, store.theme_names())
        self.watcher = watcher
        self.store = store
        self.today = now.date()
        self.tracker.featured = {c for src, c in store.early_alerted(self.today) if src == "테마 특징주"}
        # 재시작해도 오늘 이미 알린 🧩 묶음은 다시 알리지 않도록 (대장별 구성 복원)
        groups: dict[str, set[str]] = {}
        for leader, code in store.conn.execute("SELECT leader, code FROM theme_alerts WHERE date = ?", [self.today]).fetchall():
            groups.setdefault(leader, set()).add(code)
        self.tracker.clusters_alerted = list(groups.values())

    def step(self, now: datetime, market: KiwoomMarket, search_1m: list, telegram: bool) -> None:
        if not (THEME_WINDOW[0] <= now.time() <= THEME_WINDOW[1]):
            return
        movers = market.risers()
        if self.board is not None:
            self.board.update(movers)
        hits, clusters = self.tracker.update(now, search_1m, movers)
        naive = now.replace(tzinfo=None)
        for h in hits:
            self.store.save_early_alert(self.today, h.source, h.code, naive, h.name, h.reason)
            self.watcher.add(h.code, h.name, h.source, h.reason, naive)
        for c in clusters:
            self.store.save_theme_alert(self.today, naive, c.label, c.leader.code, list(c.members.values()))
            for m in c.members.values():
                self.watcher.add(m.code, m.name, "테마 형성", f"[{c.label}] {m.change_rate:+.1%}", naive)
        if hits:
            logging.info("🔥 테마 특징주: %s", ", ".join(h.name for h in hits))
        for c in clusters:
            logging.info("🧩 테마 형성 [%s]: %s", c.label, c.describe())
        if telegram and hits:
            send_telegram_message(_tag(format_features(now, hits)))
        if telegram and clusters:
            send_telegram_message(_tag(format_clusters(now, clusters)))


THEME_WINDOW = (dtime(8, 0), dtime(15, 30))
_REGIME: Optional[MarketRegime] = None   # main 이 넣음 — 포착·신호 알림 끝에 오늘 시장 상황 표시


def _tag(text: str) -> str:
    """포착·신호 알림 끝에 '📍 오늘 시장: …' 한 줄 (2026-10-25 사용자). 판정을 못 읽으면 그대로."""
    if _REGIME is None:
        return text
    try:
        return f"{text}\n\n{_REGIME.day_label()}"
    except Exception:
        logging.exception("시장 상황 표시 실패")
        return text


class EarlyRunner:
    """조기 발굴 트리거(②조회 급등 ③대금 가속 ④프리마켓 주목 ⑤조기 주도주) → 매수 신호 감시 목록에 추가."""

    def __init__(self, screener: Screener, watcher: SignalWatcher, store: ScreenerStore, now: datetime) -> None:
        self.detector = EarlyDetector(screener.hist, screener.names)
        self.watcher = watcher
        self.store = store
        self.today = now.date()
        self.alerted = store.early_alerted(self.today)          # (출처, 코드) — 감시 목록 포함 여부와 무관하게 하루 1회
        self.gate: dict[str, str] = {c: "" for src, c in self.alerted if src == "조기 주도주"}   # 조기 주도주 코드 → 이름
        self.flow_checked: set[tuple[str, str]] = set()          # (investor, code) 수급 확인 알림 보냄
        self.telegram = True
        self.rest = store.previous_rest_leaders(now.date())
        self.added_today = len(store.watch_adds(now.date()))
        self.pending: list[EarlyHit] = []
        self.last_summary = now
        # 08:50 이후에 (재)시작하면 프리마켓 요약은 건너뜀
        self.premarket_sent = now.time() >= self.detector.config.premarket_summary_at

    def step(self, now: datetime, market: KiwoomMarket, search_1m: list, value_top: list, telegram: bool) -> None:
        cfg = self.detector.config
        hits = self.detector.update(now, search_1m, value_top)
        if not self.premarket_sent and now.time() >= cfg.premarket_summary_at:
            self.premarket_sent = True
            focus = self.detector.premarket_focus(market, self.rest)
            for h in focus:
                self._add(h, now)
            if telegram:
                send_telegram_message(_tag(format_premarket(now, focus)))
        self.telegram = telegram
        urgent: dict[str, list[EarlyHit]] = {}
        for h in hits:
            if h.source in URGENT_HEADERS:
                # 즉시 알림은 감시 목록에 이미 있어도(예: 08:50 프리마켓 주목으로 먼저 추가) 보낸다 — 2026-10-14 누락 버그 수정
                if (h.source, h.code) not in self.alerted:
                    self.alerted.add((h.source, h.code))
                    self.store.save_early_alert(self.today, h.source, h.code, now.replace(tzinfo=None), h.name, h.reason)
                    urgent.setdefault(h.source, []).append(h)
                    if h.source == "조기 주도주":
                        self.gate[h.code] = h.name
                if self.added_today < cfg.max_watch_adds:
                    self._add(h, now)
                continue
            if self.added_today >= cfg.max_watch_adds:
                continue
            if self._add(h, now):
                self.pending.append(h)
        if telegram:   # 조기 주도주·대금 가속은 하루 10건 안팎 → 즉시 알림 (매수 신호 아님)
            for source, items in urgent.items():
                send_telegram_message(_tag(URGENT_HEADERS[source].format(now=now) + "\n"
                                      + "\n".join(f"· {h.name}({h.code}) {h.reason}" for h in items)
                                      + "\n(진입 신호 아님: 포착 즉시 매수는 백테스트상 손실)"))
        if self.pending and now - self.last_summary >= timedelta(minutes=ADD_SUMMARY_MINUTES):
            if telegram:
                send_telegram_message(_tag(format_watch_adds(now, self.pending)))
            self.pending, self.last_summary = [], now

    def on_investor_snapshot(self, now: datetime, investor: str, values: dict[str, int]) -> None:
        """장중 외국인(09:20 무렵 첫 갱신)·기관(09:50 무렵) 잠정치가 들어오면 🏁 종목의 수급을 확인해서 알림."""
        label = {"foreign": "외국인", "institution": "기관"}[investor]
        todo = [(c, n) for c, n in self.gate.items() if (investor, c) not in self.flow_checked]
        if not todo:
            return
        buy, sell = [], []
        for code, name in todo:
            self.flow_checked.add((investor, code))
            amount = values.get(code, 0)
            (buy if amount > 0 else sell).append(f"{name or code}({code}) {label} {amount / 1e8:+,.0f}억")
        logging.info("조기 주도주 %s 수급 확인: 순매수 %s / 아님 %s", label, buy, sell)
        if self.telegram:
            lines = [f"🏁✅ 조기 주도주 {label} 수급 확인 {now:%H:%M} (장중 잠정치)",
                     "순매수: " + (", ".join(buy) if buy else "없음")]
            if sell:
                lines.append("순매도/없음: " + ", ".join(sell))
            lines.append("(관문+당일 외국인·기관 순매수: 장 마감 확정치 기준 정밀도 38%→51%, 잠정치로는 검증 중)")
            send_telegram_message(_tag("\n".join(lines)))

    def _add(self, h: EarlyHit, now: datetime) -> bool:
        added = self.watcher.add(h.code, h.name, h.source, h.reason, now.replace(tzinfo=None))
        self.added_today += added
        return added


# 종목 찾기 (⚡ 장중 포착·조기 발굴 🏁🚀🌅·🔥 특징주·🧩 테마 형성 → 감시 목록 → 🎯 지지 반등·돌파 후 눌림) 끔
# (2026-10-25 사용자: "종목 찾기는 매매표의 각 매매 알고리즘과 무관하니 중단"). 매매표는 매매마다 종목을 따로 고르고,
# 거래대금 상위 200 1분 수집·시장 분위기 판정·수급 기록은 그대로 돈다. 다시 켜려면 True.
DISCOVERY = False

LEDGER_SINK: list[str] = []          # 15:40 가상 장부 요약을 모았다가 LEDGER_DIGEST_AT 에 한 통으로
LEDGER_DIGEST_AT = dtime(15, 42)


def _book_open(b) -> int:
    """가상 장부(strategies/*/live.py)의 지금 보유 건수 — ledger 하나 또는 books 여러 개."""
    ledgers = [b.ledger] if hasattr(b, "ledger") else list(getattr(b, "books", {}).values())
    return sum(len(l.open_trades()) for l in ledgers)


def _all_trades(trader, accounts_first: bool = False) -> list:
    """키움 모의 기록 + 매매별 가상 계좌 기록 (매도 판단 재료를 계좌 보유까지 같이 만들 때)."""
    if trader is None:
        return []
    acct = list(trader.accounts.trades) if getattr(trader, "accounts", None) is not None else []
    return acct + list(trader.trades) if accounts_first else list(trader.trades) + acct


def _all_active(trader) -> list:
    return [t for t in _all_trades(trader) if t.status in ("ordered", "open", "selling")]


def _cafe_card_line(now: datetime) -> str:
    """아침 📋 카드 한 줄: '☕ 카페 종목 N개 안에서만 매수' 또는 '☕ 카페 제한 꺼짐(쿠키 없음)'."""
    try:
        u = cafe_universe.load(day=now.date())
        return u.card_line() if u is not None else "☕ 카페 제한 꺼짐(아직 못 가져옴) — 모든 종목 매수 가능"
    except Exception:
        logging.exception("카페 종목 카드 줄 실패")
        return "☕ 카페 제한 꺼짐(읽기 실패)"


def run_once(screener: Screener, market: KiwoomMarket, store: ScreenerStore, telegram: bool,
             watcher: Optional[SignalWatcher] = None, early: Optional[EarlyRunner] = None,
             investors: Optional[InvestorRecorder] = None, themes: Optional[ThemeRunner] = None,
             board: Optional[PriceBoard] = None, trader: Optional[PaperTrader] = None,
             leader: Optional[LeaderShapeWatcher] = None, pullback: Optional[PullbackWatcher] = None,
             nine: Optional[EarlyNineWatcher] = None, bigcap: Optional[BigcapFlowWatcher] = None,
             regime: Optional[MarketRegime] = None, inverse: Optional[InverseGapWatcher] = None,
             contra: Optional[ContraCloseWatcher] = None, retest: Optional[RetestWatcher] = None,
             up: Optional[UpOpenWatcher] = None, block: Optional[BlockedHighWatcher] = None, newhigh: Optional[NewHighWatcher] = None, trend: Optional[TrendHoldWatcher] = None,
             surges: Optional[SurgeGroups] = None, burger: Optional[HamburgerWatcher] = None,
             weak_inv: Optional[WeakInverseWatcher] = None, rebreak: Optional[ClosingRebreakWatcher] = None,
             danswer: Optional[DanswerCloseWatcher] = None, small: Optional[SmallAccount] = None, real: Optional["real_inverse.RealTrader"] = None,
             reclaim=None, center=None, fractal=None, align=None, kell_d=None, kell_m=None, ha_d=None, ha_m=None, crash=None, vb=None, turtle=None, elog=None, dwatch: Optional[DanswerWatch] = None, strong: Optional[StrongListWatcher] = None,
             books: tuple = (), leader_fn=None, hold_check=None, manual: tuple = ()) -> int:
    now = datetime.now(KST)
    for mp in manual:                  # 🧪 사용자 직접 지시 일회성 실전 계획 (manual_plan.py) · 🚪 지수 전일 고가 돌파 (자체 예외 처리) — 5초마다 on_tick 에서도 봄
        mp.tick(now)
    try:
        cafe_universe.maybe_refresh(now)   # ☕ 08:40 에 카페 종목 한 번 더
    except Exception:
        logging.exception("카페 종목 다시 가져오기 실패")
    if real is not None:
        real.tick(now)                 # 🔴 실전 매매(6️⃣2️⃣5️⃣): 체결 확인·익절/손절·다음 날 09:00 매도 (자체 예외 처리)
    if small is not None:
        try:
            small.tick(now)            # 💰 10만 원 가상 계좌: 손절·익절·다음 날 09:00 매도, 15:40 마감 요약
        except Exception:
            logging.exception("10만 원 계좌 확인 실패")
    if trader is not None:
        try:
            trader.tick(now, force=True)
        except Exception:
            logging.exception("모의투자 확인 실패")
    search_1m = market.search_rank("1")
    search_day = market.search_rank("4")
    value_top = market.value_rank(pages=2)   # 200위까지: 대금 가속(③)을 순위 100위 밖에서부터 보기 위해
    store.save_ranks(now, "search_1m", search_1m)
    store.save_ranks(now, "search_day", search_day)
    store.save_ranks(now, "value_krx", value_top)
    try:   # 30초·10분 조회 순위도 쌓음 (2026-10-30 사용자 '조회 급증을 더 일찍 잡기' — ka00198 은 어느 범위든 20위까지만 줌, 1분 20위 진입은 끝물이었음)
        store.save_ranks(now, "search_30s", market.search_rank("5"))
        store.save_ranks(now, "search_10m", market.search_rank("2"))
    except Exception:
        logging.warning("30초·10분 조회 순위 저장 실패")
    store.snapshot()                   # 10분마다 DB 사본 — 장중에도 다른 프로그램이 분석 (본 DB 는 잠김)
    if strong is not None:
        try:
            strong.tick(now)           # 📡 강세 종목 10:00·13:30·15:20·19:50 (알림만)
        except Exception:
            logging.exception("📡 강세 종목 실패")
    if now.time() >= LEDGER_DIGEST_AT:   # 📒 가상 장부 마감 요약 + 🧪 실험 모의 매매를 한 통으로 (2026-10-27 사용자 '5통 → 1통')
        try:
            store.conn.execute("CREATE TABLE IF NOT EXISTS digest_sent (date DATE PRIMARY KEY)")
            if not store.conn.execute("SELECT count(*) FROM digest_sent WHERE date = ?", [now.date()]).fetchone()[0]:
                # ⏸ 멈춤 중엔 정리 중인 가상 장부 요약만 (없으면 안 보냄), 🧪 실험 모의 매매 누적은 뺌
                parts = list(LEDGER_SINK) + ([] if halt.halted() else [build_experiment_report(store.conn, now.date())])
                LEDGER_SINK.clear()
                if telegram and parts:
                    send_telegram_message(_tag(f"📒 가상 장부 마감 {now:%m-%d}\n\n" + "\n\n".join(parts)))
                store.conn.execute("INSERT INTO digest_sent VALUES (?)", [now.date()])
        except Exception:
            logging.exception("가상 장부 마감 묶음 실패")
    for label, book in books:      # 매매법별 가상 장부 (strategies/*/live.py) — tick(now, value_top) 하나로 돈다 (docs/architecture.md)
        try:
            book.tick(now, value_top)
        except Exception:
            logging.exception("%s 확인 실패", label)
    if elog is not None:
        try:
            elog.tick(now, value_top)    # 🔬 당일 주도주 조기 점수 09:05·09:10 기록, 15:45 결과 (알림 없음)
        except Exception:
            logging.exception("조기 주도주 기록 실패")
    if dwatch is not None:
        try:
            dwatch.tick(now, value_top, search_day)    # 📒 디앤서 관심종목 2-2-2 (조회 누적·대금 20위, 14:30 미리 보기·15:35 기록) · 🛡️ 15:15 헤지주
        except Exception:
            logging.exception("디앤서 관심종목 실패")
    if regime is not None:
        try:
            regime.update(now, value_top)    # 강한 하락장 판정 (09:10~10:00) — 판정되면 모의투자가 보수적으로 산다
        except Exception:
            logging.exception("시장 분위기 판정 실패")
    if hold_check is not None:
        try:
            hold_check.tick(now, value_top, trader, real)   # R2 다시 고르기 (09:10 판정 뒤 한 번) → 다음 확인에서 지금가 < 매수가면 매도
        except Exception:
            logging.exception("R2 다시 고르기 실패")
    if up is not None and (real is not None or trader is not None):
        # 1️⃣ 은 09:10 판정 직후 바로 주문 (2026-10-28: 신호 09:10 → 다른 판정·수급 저장을 다 돈 뒤 실전 주문 09:12:33,
        # 1년 기준 1분 늦으면 건당 −0.27%p). 실전 먼저, 그다음 모의. 이 분에 다시 check 해도 이미 판정해 빈 목록이다.
        try:
            fast = up.check(now, value_top)
        except Exception:
            logging.exception("상승장 장 초 판정 실패")
            fast = []
        if fast:
            for code, name, source, s in fast:
                store.save_signal(screener.today, code, name, s, source, True)
            logging.info("매수 신호 %s건 (1️⃣ 바로 주문): %s", len(fast), ", ".join(f"{n} {s.ts:%H:%M}" for _, n, _, s in fast))
            if real is not None:
                real.on_signals(now, fast)
            if trader is not None:
                trader.on_signals(now, fast, {})
    if board is not None:
        board.update(search_1m + value_top)
    if early is not None:
        try:
            early.step(now, market, search_1m, value_top, telegram)
        except Exception:
            logging.exception("조기 발굴 트리거 실패")
    if themes is not None:
        try:
            themes.step(now, market, search_1m, telegram)
        except Exception:
            logging.exception("테마 특징주 트랙 실패")
    if surges is not None:
        try:
            surges.step(now, value_top)        # 🧭 09:10·09:20 오늘의 급등 묶음 (뉴스 제목 공통 단어)
        except Exception:
            logging.exception("급등 묶음 실패")
    if investors is not None:
        try:
            investors.step(now, market, store)
        except Exception:
            logging.exception("장중 수급 스냅샷 실패")

    passed, new = [], []
    if DISCOVERY:
        evaluations = screener.scan_intraday(search_1m, search_day, value_top)
        passed = sorted((e for e in evaluations if e.passed(screener.config)), key=lambda e: -e.score)
        already = store.detected_codes(screener.today, "intraday")
        new = [e for e in passed if e.candidate.code not in already]
        for e in passed:
            store.save_detection(screener.today, "intraday", now, e)
        logging.info("후보 %s → 통과 %s (신규 %s): %s", len(evaluations), len(passed), len(new),
                     ", ".join(f"{e.candidate.name}{'*' if e in new else ''}" for e in passed))
    if new and telegram and not halt.halted():   # ⏸ 멈춤 중엔 포착 알림 안 함 (기록은 남김)
        body = "\n\n".join(format_evaluation(e) for e in new)
        send_telegram_message(_tag(f"⚡ 장중 포착 {now:%H:%M} ({len(new)}종목)\n\n{body}"))

    # 매수 신호: 전일 관심 + 장중 포착 종목의 1분봉 패턴 + 🎯 주도주 모양(09:30~10:30, 대금 100위 안)
    signals = []
    if watcher is not None:
        for e in passed:
            watcher.add(e.candidate.code, e.candidate.name)
        signals = watcher.check(now)
    shared_bars: dict = {}   # 같은 분에 받은 KRX 1분봉을 두 판정이 함께 쓴다
    lead_now: dict = {}      # 👑 지금 테마 대장 (☕ 네이버 테마 안 대금 1위) — 신호 표시·🏆 금액에 씀 (2026-10-27)
    if leader_fn is not None:
        try:
            lead_now = leader_fn(value_top)
        except Exception:
            logging.exception("테마 대장 판단 실패")
    if trader is not None:
        trader.lead_now = lead_now
    own_msgs: list[str] = []  # 자기 알림 문구가 있는 판정(🧭·🌙)은 🎯 묶음과 따로 보낸다
    own_ids: set = set()
    for label, w in (("인버스 갭", inverse), ("장 초 공통점", nine), ("대형주 수급", bigcap), ("주도주 모양", leader), ("눌림 돌파", pullback), ("햄버거", burger), ("역행 강세 종가", contra), ("저항 돌파", retest), ("상승장 장 초", up), ("막힌 고점 돌파", block), ("주도주 신고가", newhigh), ("주도주 추세", trend), ("약세장 인버스", weak_inv), ("[디앤서] 종가 재돌파", rebreak), ("[디앤서] 종가 체크리스트", danswer), ("시가 탈환", reclaim), ("중심선", center), ("애프터 정배열", align), ("프랙탈 바닥", fractal), ("켈 수축 일봉", kell_d), ("켈 수축 30분", kell_m), ("하이킨아시 일봉", ha_d), ("하이킨아시 30분", ha_m), ("급락 반등", crash), ("변동성 돌파", vb), ("터틀 돌파", turtle)):
        if w is not None and hasattr(w, "cache"):
            w.cache = shared_bars
        if w is None:
            continue
        try:
            found = w.check(now, value_top)
        except Exception:
            logging.exception("%s 판정 실패", label)
            found = []
        found = [(c, n, src, replace(s, reason=f"{s.reason} · 👑 테마 대장 '{lead_now[c][0]}'") if c in lead_now else s)
                 for c, n, src, s in found]
        for code, name, source, s in found:
            store.save_signal(screener.today, code, name, s, source, True)
        if found and hasattr(w, "format"):
            try:
                own_msgs.append(w.format(now, found))
                own_ids.update(id(x) for x in found)
            except Exception:
                logging.exception("%s 알림 문구 실패", label)
        signals += found
    if watcher is not None or leader is not None or pullback is not None or nine is not None or bigcap is not None or inverse is not None or burger is not None or contra is not None or retest is not None or up is not None or block is not None or newhigh is not None or trend is not None or weak_inv is not None or rebreak is not None or danswer is not None or center is not None or align is not None or fractal is not None or kell_d is not None or kell_m is not None or ha_d is not None or ha_m is not None or crash is not None or vb is not None or turtle is not None:
        if signals:
            logging.info("매수 신호 %s건: %s", len(signals), ", ".join(f"{n} {s.kind} {s.ts:%H:%M}" for _, n, _, s in signals))
            flow = watcher.flow if watcher is not None else {}
            # 🎯 신호 묶음 알림은 보내지 않는다 (2026-10-27 사용자): 매매가 되면 🟢·🟣·🔴 매수 알림에, 대상인데 못 사면 ⏭ 알림에
            # 포착 이유가 같이 나간다. 매매 대상이 아닌 신호(알림만·규칙상 쉼)는 buy_signals 기록과 로그만.
            if trader is not None:
                trader.on_signals(now, signals, flow)
            if real is not None:
                real.on_signals(now, signals)
            if small is not None:
                try:
                    small.on_signals(now, signals)
                except Exception:
                    logging.exception("10만 원 계좌 매수 실패")
    return len(new)


def main() -> int:
    parser = argparse.ArgumentParser(description="주도주 스크리너 장중 실시간 포착")
    parser.add_argument("--interval", type=int, default=60, help="확인 주기(초), 기본 60")
    parser.add_argument("--once", action="store_true", help="1회만 실행")
    parser.add_argument("--force", action="store_true", help="장 시간/주말과 무관하게 실행")
    parser.add_argument("--no-telegram", action="store_true")
    parser.add_argument("--no-paper", action="store_true", help="모의투자 주문 안 함 (--once 도 주문 안 함)")
    args = parser.parse_args()

    now = datetime.now(KST)
    _setup_logging(now)
    halted = halt.halted()   # ⏸ 국장 매매 전부 멈춤 (2026-11-29 사용자, .env.local TRADING_HALT=1) — 자료 수집·이미 든 보유 정리만
    if halted:
        logging.info("%s — 매매 신호 판정·새 매수 끔, 자료 수집과 이미 든 보유의 매도 규칙만 돎", halt.HALT_LINE)
    if now.weekday() >= 5 and not args.force:
        logging.info("주말이라 종료")
        return 0
    prevent_sleep_until_exit()  # 08:00~20:00 실행 중 유휴 절전으로 멈추지 않도록
    try:   # ☕ 하승훈 카페 핫이슈 테마 체크 최근 글 2개 종목 (07:50 시작 때 한 번 + 08:40 한 번, run_once 가 maybe_refresh) — 실전·모의 매수 범위
        cafe_universe.refresh(now)
    except Exception:
        logging.exception("카페 종목 가져오기 실패 — 제한 안 함")

    client = build_client()
    market = KiwoomMarket(client)
    screener = Screener(market, now.date())
    store = ScreenerStore()
    watcher: Optional[SignalWatcher] = None if not DISCOVERY else SignalWatcher(client, store, now.date(), prev_close={c: h.last_close for c, h in screener.hist.items()},
                            avg_value={c: h.avg_value_20 for c, h in screener.hist.items() if h.avg_value_20},
                            quality=QualityConfig(allow_after=True))   # 애프터마켓 신호 → 모의투자 가상 체결
    early: Optional[EarlyRunner] = EarlyRunner(screener, watcher, store, now) if DISCOVERY else None
    leader = LeaderShapeWatcher(client, now.date(), prev_close={c: h.last_close for c, h in screener.hist.items()},
                                done={c for c, _, k in store.signal_keys(now.date()) if k == LEADER_KIND})
    # 🎯 눌림 돌파: 1년 5,650건 −0.30% 로 10-24 매수 중단, 알림만 하루 20~40통 → 2026-10-27 사용자 "쓸데없다" — 끔
    pullback: Optional[PullbackWatcher] = None
    try:
        nine: Optional[EarlyNineWatcher] = EarlyNineWatcher(
            client, now.date(), done={c for c, _, k in store.signal_keys(now.date()) if k == NINE_KIND})
    except Exception:
        logging.exception("장 초 공통점 준비 실패 (나머지 신호만 실행)")
        nine = None
    # 🎯 대형주 수급: 16거래일 규칙 168건 −0.07%/건(비용 뺌) — 우위 없어 2026-11-09 사용자 결정으로 모의 매수 중단.
    #   외국인 잠정치 수집(investor_intraday)은 계속함 (제외 조건 검증용).
    bigcap: Optional[BigcapFlowWatcher] = None
    try:
        burger: Optional[HamburgerWatcher] = HamburgerWatcher(
            client, now.date(), seen={(c, ts) for c, ts, k in store.signal_keys(now.date()) if k == BURGER_KIND})
    except Exception:
        logging.exception("햄버거 준비 실패 (나머지 신호만 실행)")
        burger = None
    board = PriceBoard()
    investors = InvestorRecorder(on_snapshot=early.on_investor_snapshot if early is not None else None)
    try:
        themes: Optional[ThemeRunner] = ThemeRunner(screener, watcher, store, now, board) if DISCOVERY else None
    except Exception:
        logging.exception("테마 특징주 트랙 준비 실패 (대형 주도주 트랙만 실행)")
        themes = None
    trader: Optional[PaperTrader] = None
    if not args.once and not args.no_paper and mock_configured():
        notify = (lambda text: None) if args.no_telegram else (
            lambda text: send_telegram_message(text, parse_mode="HTML" if "<pre>" in text else ""))
        try:
            trader = PaperTrader(build_mock_client(), market, store, now.date(), notify)
        except Exception:
            logging.exception("모의투자 준비 실패 (알림만 실행)")
            if not args.no_telegram:
                send_telegram_message("⚠️ 모의투자 준비 실패 — 오늘은 🎯 알림만 보냅니다 (로그 확인)")
    regime = MarketRegime(screener.hist.keys(), notify=None if (args.no_telegram or halted) else send_telegram_message,   # ⏸ 멈춤 중엔 판정 기록만
                          store=store, today=now.date(), client=client)
    global _REGIME
    _REGIME = regime
    try:
        surges: Optional[SurgeGroups] = SurgeGroups(store, now.date(), screener.names, notify=None)   # 2026-10-27 사용자: 실전·모의·가상 매매 대상이 아닌 포착은 알림 안 함 (기록·로그만)
    except Exception:
        logging.exception("급등 묶음 준비 실패")
        surges = None
    kospi_prev = None
    try:   # 전날 코스피 등락 — 인버스 갭 '급락 다음 날 안 삼' (2026-11-09 사용자)
        _ic = duckdb.connect(os.path.join(PROJECT_ROOT, 'data', 'index.duckdb'), read_only=True)
        try:
            _c = [r[0] for r in _ic.execute("SELECT close FROM idx_daily WHERE code='001' AND date < ? ORDER BY date DESC LIMIT 2", [now.date()]).fetchall()]
        finally:
            _ic.close()
        kospi_prev = _c[0] / _c[1] - 1 if len(_c) == 2 else None
        logging.info('전날 코스피 등락 %s', f'{kospi_prev:+.2%}' if kospi_prev is not None else '모름')
    except Exception:
        logging.exception('전날 코스피 등락 읽기 실패 — 인버스 갭 급락 거르기 안 함')
    inverse = InverseGapWatcher(market, screener.hist.keys(), done=any(k == INVERSE_KIND for _, _, k in store.signal_keys(now.date())), prev_chg=kospi_prev)
    contra = ContraCloseWatcher(screener.hist.keys(), regime=regime, done=any(k == CONTRA_KIND for _, _, k in store.signal_keys(now.date())), market=market)
    retest: Optional[RetestWatcher] = None
    block: Optional[BlockedHighWatcher] = None
    newhigh: Optional[NewHighWatcher] = None
    reclaim: Optional[ReclaimWatcher] = None
    elog: Optional[EarlyLeaderLog] = None
    trend: Optional[TrendHoldWatcher] = None
    center: Optional[CenterlineWatcher] = None
    danswer: Optional[DanswerCloseWatcher] = None
    jctx = None
    hlim: set = set()
    cctx = None
    hsctx = None
    ectx = None
    keys = store.signal_keys(now.date())
    up = UpOpenWatcher(market, screener.hist.keys(), regime=regime, done=any(k == UP_KIND for _, _, k in keys))
    us_ov = us_market.fetch(now.date())   # 🇺🇸 간밤 미국 지수 (2026-10-27 사용자)
    if us_ov is not None:
        logging.info("%s", us_ov.text())
        try:
            store.conn.execute("CREATE TABLE IF NOT EXISTS us_overnight (date DATE PRIMARY KEY, us_date DATE, direction VARCHAR, "
                               "nasdaq DOUBLE, dow DOUBLE, ndx DOUBLE, future DOUBLE, ts TIMESTAMP)")
            store.conn.execute("INSERT OR REPLACE INTO us_overnight VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                               [now.date(), us_ov.us_date, us_ov.direction, us_ov.changes.get("나스닥"), us_ov.changes.get("다우"),
                                us_ov.changes.get("나스닥100"), us_ov.future, now.replace(tzinfo=None)])
        except Exception:
            logging.exception("간밤 미국 지수 저장 실패")
    weak_inv = WeakInverseWatcher(market, regime=regime, done=any(k == WEAK_KIND for _, _, k in keys), us=us_ov)
    close_notify = None if args.no_telegram else (lambda text: send_telegram_message(_tag(text)))   # 🧭·🌙 '해당 없음'·18시 정리
    rebreak = ClosingRebreakWatcher(market, screener.hist.keys(), done={c for c, _, k in keys if k == REBREAK_KIND}, notify=close_notify)   # 🌙 17시 이후 정규장 종가 위 → 다음 날 09:00
    try:   # 🧱 전 거래일 장 마감 저항 재시험 후보 → 강한 상승장 날 돌파 시 모의 매수
        dconn = duckdb.connect(DEFAULT_DB_PATH, read_only=True)
        try:
            last = dconn.execute("SELECT max(date) FROM daily_ohlcv WHERE date < ?", [now.date()]).fetchone()[0]
            cands = find_retest(dconn, last) if last else []
            bcands = load_block_candidates(dconn, now.date())
            ncands = load_newhigh_candidates(dconn, now.date())
            rcands = load_reclaim_cands(dconn, now.date())
            euniv = load_early_universe(dconn, now.date())
            tday, tpicks = load_trend_picks(dconn, now.date())
            held = list(dict.fromkeys(t.code for t in _all_active(trader) if t.kind == TREND_KIND and t.date < now.date()))   # 매매별 가상 계좌 보유 포함
            texit = ma_breaks(dconn, held, now.date()) if held else {}
            dctx = load_danswer_context(dconn, now.date())
            jctx = load_jh_context(dconn, now.date())
            hlim = load_prev_limitups(dconn, now.date())
            cctx = load_cafe_context(dconn, now.date())
            hsctx = load_hs_context(dconn, now.date())
            ectx = load_event_context(dconn, now.date())
        finally:
            dconn.close()
        retest = RetestWatcher(market, cands, regime=regime,
                               done={c for c, _, k in store.signal_keys(now.date()) if k == RETEST_KIND})
        logging.info("저항 재시험 후보 %s종목 (기준 %s): %s", len(cands), last, ", ".join(f"{c.name} {c.resistance:,.0f}" for c in cands))
        block = BlockedHighWatcher(market, client, bcands, regime=regime, done={c for c, _, k in keys if k == BLOCK_KIND})
        logging.info("막힌 고점 돌파 감시 %s종목", len(bcands))
        newhigh = NewHighWatcher(market, ncands, screener.hist.keys(), regime=regime, done={c for c, _, k in keys if k == NEWHIGH_KIND})
        reclaim = ReclaimWatcher(market, client, now.date(), rcands, screener.names, done={c for c, _, k in keys if k == RECLAIM_KIND})   # 🔁 시가 탈환 — 시초 흔들기 뒤 시가 회복 (모의)
        logging.info("시가 탈환 감시 후보 %s종목 (전날 대금 200위)", len(rcands))
        elog = EarlyLeaderLog(store, market, now.date(), euniv, screener.names)   # 🔬 조기 주도주 점수 기록 (2026-10-28 사용자)
        logging.info("주도주 신고가 감시 %s종목 (전날 대금 상위 200, 52주 고가)", len(ncands))
        trend = TrendHoldWatcher(market, tpicks, tday, done=any(k == TREND_KIND for _, _, k in keys))   # ⑦ 09:00 시가 매수
        if trader is not None:
            trader.trend_exit = texit
            trader.trend_picks = len(tpicks)
            try:   # R4 시간 손절: 7️⃣ 산 날부터 20거래일 동안 종가가 매수가 +5% 를 못 넘으면 오늘 09:00 매도 (2026-11-13 사용자 '전부')
                from kiwoom_trading.execution.hold_manage import get_state, time_stop_exits
                tholds = {t.id: (t.code, t.date, get_state(store.conn, t.id)["base"] or t.buy_price)
                          for t in _all_active(trader) if t.kind == TREND_KIND and t.date < now.date() and t.buy_price}
                trader.hold_time_exit = time_stop_exits(tholds, now.date())
                logging.info("R4 시간 손절: 7️⃣ 보유 %s건 중 오늘 09:00 매도 %s", len(tholds), ", ".join(trader.hold_time_exit.values()) or "없음")
            except Exception:
                logging.exception("R4 시간 손절 판정 실패")
        logging.info("주도주 추세: 매수 대상 %s종목 (%s 마감 기준) %s · 보유 %s종목 중 20일선 이탈 %s", len(tpicks), tday,
                     ", ".join(f"{p.name} {p.rank}위" for p in tpicks), len(held), ", ".join(texit) or "없음")
        try:   # 📍 중심선 강한 돌파 — 시총 5천억·대금 10위 기준봉 몸통 가운데를 대금 실어 뚫으면 (모의, 2026-10-30 사용자)
            fired = {c for (c,) in store.conn.execute("SELECT DISTINCT code FROM buy_signals WHERE kind = ? AND date >= ? AND date < ?",
                                                       [CENTER_KIND, now.date() - timedelta(days=20), now.date()]).fetchall()}
            cpicks = []
            if not halted:   # ⏸ 멈춤 중엔 후보 고르기(키움 조회)를 안 함
                dconn = duckdb.connect(DEFAULT_DB_PATH, read_only=True)
                try:
                    cpicks = load_center_picks(dconn, client, now.date(), fired)
                finally:
                    dconn.close()
            center = CenterlineWatcher(market, client, now.date(), cpicks, done={c for c, _, k in keys if k == CENTER_KIND})
            logging.info("중심선 강한 돌파 후보 %s종목: %s", len(cpicks), ", ".join(f"{p.name}({p.base_d:%m-%d}) {p.center:,.0f}" for p in cpicks) or "없음")
        except Exception:
            logging.exception("중심선 준비 실패")
        danswer = DanswerCloseWatcher(market, client, dctx, screener.hist.keys(), done=any(k == DANSWER_KIND for _, _, k in keys), notify=None)   # 🧭 14:30 주도주 종가 (기록만 — 매매 대상 아님)
        logging.info("디앤서 종가 준비: 250일 고가 %s종목", len(dctx.hi250))
    except Exception:
        logging.exception("저항 재시험 후보 준비 실패")
    fractal: Optional[FractalWatcher] = None
    fctx: Optional[FractalContext] = None
    if not args.once:
        try:   # 🌀 프랙탈 사이클 (2026-11-11 사용자 '3'): A 무너지는 국면 종목은 실전·모의 매수 제외, B 바닥 매수는 모의만
            fctx = FractalContext(now.date())
            fractal = FractalWatcher(fctx, done={c for c, _, k in store.signal_keys(now.date()) if k == FRACTAL_KIND}, regime=regime)
            if trader is not None:
                trader.fractal = fctx
        except Exception:
            logging.exception("프랙탈 사이클 준비 실패")
    kell_d: Optional[KellDailyWatcher] = None
    kell_m: Optional[KellMinuteWatcher] = None
    ksel: Optional[KellSelector] = None
    if not args.once:
        try:   # 📈 켈 수축 돌파 (2026-11-12 사용자, 모의만): 일봉 15:15 한 번 · 30분봉 봉 끝날 때마다, 선별(대금 100억·100위·수급·테마·09:10 시황) 통과만
            ksel = KellSelector(now.date())
            kctx = KellDailyContext(now.date())
            kkeys = store.signal_keys(now.date())
            kell_d = KellDailyWatcher(kctx, ksel, market, done={c for c, _, k in kkeys if k == KELL_D_KIND}, regime=regime)
            kell_m = KellMinuteWatcher(client, now.date(), ksel, regime=regime, done={(c, ts) for c, ts, k in kkeys if k == KELL_M_KIND},
                                       held=(lambda: [(t.id, t.code, t.stop) for t in _all_active(trader) if t.kind == KELL_M_KIND]) if trader is not None else None)
            if trader is not None:
                kheld = {t.id: (t.code, t.stop) for t in _all_active(trader) if t.kind == KELL_D_KIND and t.date < now.date()}
                trader.kell_d_exit = kctx.exits(kheld) if kheld else {}
                trader.kell_m = kell_m
                logging.info("켈 수축 일봉 보유 %s건 중 오늘 09:00 매도 %s", len(kheld), ", ".join(trader.kell_d_exit.values()) or "없음")
        except Exception:
            logging.exception("켈 수축 돌파 준비 실패")
    ha_d: Optional[HaDailyWatcher] = None
    ha_m: Optional[HaMinuteWatcher] = None
    if not args.once:
        try:   # 🕯 하이킨아시 (2026-11-12 사용자 '둘다', 모의만): 켈과 같은 선별 + 프로그램 순매수 안 줄어듦, 더블 하이킨아시 보라→주황 매수
            hsel = ksel if ksel is not None else KellSelector(now.date())
            hctx = HaDailyContext(now.date())
            hkeys = store.signal_keys(now.date())
            ha_d = HaDailyWatcher(hctx, hsel, market, store=store, done={c for c, _, k in hkeys if k == HA_D_KIND}, regime=regime)
            ha_m = HaMinuteWatcher(client, now.date(), hsel, src=kell_m, store=store, regime=regime,   # 30분봉 캐시는 켈 30분과 같이 씀
                                   done={(c, ts) for c, ts, k in hkeys if k == HA_M_KIND},
                                   held=(lambda: [(t.id, t.code) for t in _all_active(trader) if t.kind == HA_M_KIND]) if trader is not None else None)
            if trader is not None:
                hheld = {t.id: t.code for t in _all_active(trader) if t.kind == HA_D_KIND and t.date < now.date()}
                trader.ha_d_exit = hctx.exits(hheld) if hheld else {}
                trader.ha_m = ha_m
                logging.info("하이킨아시 일봉 보유 %s건 중 오늘 09:00 매도 %s", len(hheld), ", ".join(trader.ha_d_exit.values()) or "없음")
        except Exception:
            logging.exception("하이킨아시 준비 실패")
    crash: Optional[CrashWatcher] = None
    if not args.once:
        try:   # 🪃 급락 반등 (2026-11-12 사용자 '1번', 모의만): 대금 30위·시총 2천억·수급·프로그램·테마 선별 → 1분봉 VWMA100 아래 급락 뒤 A·C·D 신호
            crctx = CrashContext(now.date())
            crash = CrashWatcher(client, crctx, store=store, regime=regime,
                                 done={(c, ts) for c, ts, k in store.signal_keys(now.date()) if k == CRASH_KIND},
                                 held=(lambda day=now.date(): {t.code: ("closed" if t.status not in ("ordered", "open", "selling") else
                                                                       "half" if CRASH_HALF in (t.note or "") and CRASH_ADD not in (t.note or "") and not t.part_qty else "full")
                                                              for t in _all_trades(trader, accounts_first=True) if t.kind == CRASH_KIND and t.date == day and t.buy_ts}) if trader is not None else None)
        except Exception:
            logging.exception("급락 반등 준비 실패")
    vb: Optional[VbWatcher] = None
    if not args.once:
        try:   # 📏 변동성 돌파 (2026-11-13 사용자 '1B 2A 3B 4A', 모의만): 켈 선별(테마 조건 뺌) 통과 종목이 '시가 + 어제 정규장 폭 × 0.5' 에 닿으면 매수
            vsel = ksel if ksel is not None else KellSelector(now.date())
            vb = VbWatcher(market, vsel, VbContext(now.date()), done={c for c, _, k in store.signal_keys(now.date()) if k == VB_KIND})
        except Exception:
            logging.exception("변동성 돌파 준비 실패")
    turtle: Optional[TurtleWatcher] = None
    if not args.once:
        try:   # 🐢 터틀 돌파 (2026-11-15 사용자 '모두 추천값', 모의만): 📏 와 같은 선별 통과 종목이 20일(직전 신호가 이겼으면 건너뜀)·55일 최고가를 넘으면 매수,
               # ½N 마다 최대 4단위 추가, 손절 마지막 산 값 − 2N, 10일(55일 진입은 20일) 최저가 이탈 매도, 여러 날 보유
            tsel = ksel if ksel is not None else KellSelector(now.date())
            tctx = TurtleContext(now.date())
            theld = (lambda: {t.code for t in _all_active(trader) if t.kind == TURTLE_KIND}) if trader is not None else None
            if theld is not None:
                codes = sorted(theld())
                if codes:   # 장 시작 전에 보유 종목 매도선(10·20일 최저가)을 전날 기준으로 다시 계산 — 빈 날 채우기 조회는 넉넉히
                    tctx.prepare(codes, budget=200, client=client)
                    logging.info("터틀 보유 %s종목 매도선: %s", len(codes), ", ".join(
                        f"{c} 10일 {tctx.info[c]['lo10']:,.0f}·20일 {tctx.info[c]['lo20']:,.0f}" if c in tctx.info else f"{c} 못 구함({tctx.bad.get(c, '빈 날 남음')})"
                        for c in codes))

            def _tstats(day=now.date()) -> str:
                a, s1 = turtle_stats(trader.trades, day)
                b, s2 = turtle_stats(trader.accounts.trades, day) if getattr(trader, "accounts", None) is not None else (0, 0)
                return f"추가 매수 {a} · 매도 {s1} (🧾 가상 계좌 추가 {b}·매도 {s2})"
            turtle = TurtleWatcher(market, tsel, tctx, done={c for c, _, k in store.signal_keys(now.date()) if k == TURTLE_KIND},
                                   held=theld, stats=_tstats if trader is not None else None)
            if trader is not None:
                trader.turtle_ctx = tctx
        except Exception:
            logging.exception("터틀 돌파 준비 실패")
    align: Optional[AfterAlignWatcher] = None
    try:   # 🪜 애프터 정배열 — 전날 애프터 +2%↑ 종목의 아침 1분봉 60·120선 골든크로스·정배열 우상향 (모의, 2026-11-04 사용자)
        if not halted:   # ⏸ 멈춤 중엔 후보 고르기(키움 조회)를 안 함
            aconn = duckdb.connect(DEFAULT_DB_PATH, read_only=True)
            try:
                apicks = load_align_picks(aconn, client, now.date())
            finally:
                aconn.close()
            align = AfterAlignWatcher(client, now.date(), apicks, done={c for c, _, k in keys if k == ALIGN_KIND})
            logging.info("애프터 정배열 후보 %s종목: %s", len(apicks), ", ".join(f"{p.name} {p.after:+.1%}" for p in apicks) or "없음")
    except Exception:
        logging.exception("애프터 정배열 준비 실패")
    if halted:
        # ⏸ 국장 매매 전부 멈춤 (2026-11-29 사용자): 매매 신호 판정을 돌리지 않아 조회를 줄임. 이미 든 보유의 매도에 쓰는 것
        # (7️⃣ 20일선 이탈·R4·📈 켈 일봉 exits·🕯 일봉 exits·🐢 매도선·🌀 VWMA100 아래 목록·R2 다시 고르기)은 위에서 그대로 만들었고,
        # 📈 켈 30분·🕯 하이킨아시 30분은 보유 매도 판정(exits)만 돌림.
        leader = nine = burger = inverse = contra = retest = block = newhigh = reclaim = trend = center = danswer = None
        up = weak_inv = rebreak = fractal = kell_d = ha_d = crash = vb = turtle = align = None
        for w in (kell_m, ha_m):
            if w is not None:
                w.exits_only = True
        logging.info("⏸ 매매 신호 판정 전부 끔 — 📈 켈 30분·🕯 하이킨아시 30분은 보유 매도 판정만")
    # ⏹ 2026-12-05 사용자 '손실낸 22개 매매 모두를 빼줘': 접은 매매(common/retired.py)의 신호 판정은 돌리지 않음 (조회 줄이고 알림 없음).
    # 새 매수는 paper·real·ledger 가 같은 목록으로 한 번 더 막음. 보유 매도에 쓰는 것은 남김:
    #  · 🐢 터틀 돌파 감시는 계속 돎 — 보유 종목 매도선(10·20일 최저가) 빈 날 채우기를 이어서 함. 새 돌파 신호는 모의·🧾 가 안 받음(단위 추가도 안 함)
    #  · 📈 켈 수축 30분·🕯 하이킨아시 30분은 보유 매도 판정(exits)만 (🕯 30분봉 캐시도 켈 30분 감시가 받음)
    off = [retired.RETIRED_KINDS[k] for k in (LEADER_KIND, NINE_KIND, INVERSE_KIND, CONTRA_KIND, RETEST_KIND, NEWHIGH_KIND, REBREAK_KIND, RECLAIM_KIND, CRASH_KIND)
           if retired.kind_retired(k)]
    leader = None if retired.kind_retired(LEADER_KIND) else leader
    nine = None if retired.kind_retired(NINE_KIND) else nine
    inverse = None if retired.kind_retired(INVERSE_KIND) else inverse
    contra = None if retired.kind_retired(CONTRA_KIND) else contra
    retest = None if retired.kind_retired(RETEST_KIND) else retest
    newhigh = None if retired.kind_retired(NEWHIGH_KIND) else newhigh
    rebreak = None if retired.kind_retired(REBREAK_KIND) else rebreak      # 🌙 종가 재돌파 '해당 없음'·18시 정리 알림도 안 보냄
    reclaim = None if retired.kind_retired(RECLAIM_KIND) else reclaim
    crash = None if retired.kind_retired(CRASH_KIND) else crash
    for kind, w in ((KELL_M_KIND, kell_m), (HA_M_KIND, ha_m)):
        if retired.kind_retired(kind) and w is not None:
            w.exits_only = True
            off.append(retired.RETIRED_KINDS[kind] + "(보유 매도 판정만)")
    if off:
        logging.info("⏹ 접은 매매 신호 판정 끔 (%s): %s · 🐢 터틀 돌파는 보유 매도선용으로 감시만", retired.DECIDED, ", ".join(off))
    if trader is not None:
        trader.regime = regime
    real: Optional[real_inverse.RealTrader] = None
    real_mode = real_inverse.mode()
    if not args.once and real_mode:
        try:   # 🔴 실전 매매 (.env.local KIWOOM_REAL_TRADING=combo → 6️⃣2️⃣5️⃣, inverse → 5️⃣ 만)
            kinds = None if real_mode == "combo" else (real_inverse.WEAK_KIND,)
            real = real_inverse.RealTrader(real_inverse.build_real_client(), market, store, now.date(),
                                           notify=None if args.no_telegram else send_telegram_message, kinds=kinds)
            logging.info("실전 매매 켜짐(%s): 시드+손익 %s원, 진행 중 %s", real_mode, f"{real_inverse.SEED + real.realized():,.0f}", real.active())
            real.fractal = fctx   # 🌀 무너지는 국면 종목은 실전에서도 안 삼
            if not args.no_telegram:   # 🔴 실전 성과 리포트 15:45 하루 한 번 (2026-10-30 사용자 '실전 성과 리포트가 눈에 안 띈다')
                from kiwoom_trading.execution.real_report import RealReporter
                real.reporter = RealReporter(real, send_telegram_message)
            rheld = [t[2] for t in real.actives() if t[4] == TREND_KIND and t[1] < now.date()]   # 7️⃣ 실전 보유 → 전날 종가 20일선 이탈이면 오늘 09:00 매도
            if rheld:
                rconn = duckdb.connect(DEFAULT_DB_PATH, read_only=True)
                try:
                    real.trend_exit = ma_breaks(rconn, rheld, now.date())
                finally:
                    rconn.close()
                logging.info("실전 7️⃣ 보유 %s종목 중 20일선 이탈 %s", len(rheld), ", ".join(real.trend_exit) or "없음")
            try:   # R4 시간 손절 (실전 7️⃣)
                from kiwoom_trading.execution.hold_manage import time_stop_exits
                rtholds = {t[0]: (t[2], t[1], t[7]) for t in real.actives() if t[4] in real_inverse.REAL_HOLD_KINDS and t[1] < now.date() and t[7]}
                real.hold_time_exit = time_stop_exits(rtholds, now.date())
                if rtholds:
                    logging.info("실전 R4 시간 손절: 보유 %s건 중 오늘 09:00 매도 %s", len(rtholds), ", ".join(real.hold_time_exit.values()) or "없음")
            except Exception:
                logging.exception("실전 R4 시간 손절 판정 실패")
        except Exception:
            logging.exception("실전 매매 준비 실패")
            real_mode = ""
    manual: tuple = ()
    if not args.once:
        try:   # 🧪 사용자 직접 지시 일회성 실전 계획 (data/manual_plans/*.json) — 전역 실전 스위치(KIWOOM_REAL_TRADING=off)와 따로 돎
            from kiwoom_trading.execution import manual_plan
            manual = tuple(manual_plan.load_runners(now.date(), market, store.conn,
                                                    notify=None if args.no_telegram else send_telegram_message))
            logging.info("수동 실전 계획 %s개", len(manual))
        except Exception:
            logging.exception("수동 실전 계획 준비 실패")
            if not args.no_telegram:
                send_telegram_message("⚠️ 🧪 수동 실전 계획 준비 실패 — 로그 확인 필요 (계획 매수·매도가 안 돎)")
        try:   # 🚪 지수 전일 고가 돌파 (2026-12-07 사용자 직접 지시 실전) — KIWOOM_REAL_TRADING=off·⏸ TRADING_HALT 와 따로 돎, 자체 스위치 INDEX_PREVHIGH_REAL
            from kiwoom_trading.strategies.index_prevhigh import live as index_prevhigh
            iph = index_prevhigh.load_runner(now.date(), market, store.conn,
                                             notify=None if args.no_telegram else send_telegram_message)
            if iph is not None:
                manual = manual + (iph,)     # 🧪 수동 계획과 같은 자리에서 돎 (1분 run_once + 5초 on_tick, 아침 카드 한 줄)
        except Exception:
            logging.exception("🚪 지수 전일 고가 돌파 준비 실패")
            if not args.no_telegram:
                send_telegram_message("⚠️ 🚪 지수 전일 고가 돌파 준비 실패 — 로그 확인 필요 (실전 매수·매도가 안 돎)")
    hold_check = None
    if not args.once and (trader is not None or real is not None):
        try:   # R2 다시 고르기 — 09:10 시장 판정 뒤 첫 확인 때 전날 이전 매수 보유 종목을 오늘 기준(대금 100위·전날 수급·프로그램·테마)으로 다시 봄
            from kiwoom_trading.execution.hold_manage import HoldRecheck
            hold_check = HoldRecheck(now.date(), store.conn, selector=ksel, regime=regime)
        except Exception:
            logging.exception("R2 다시 고르기 준비 실패")
    if not args.once and not args.no_telegram:
        try:   # 📋 매일 아침 오늘의 트레이딩 전략 (2026-10-25 사용자, 하루 한 번)
            store.conn.execute("CREATE TABLE IF NOT EXISTS playbook_sent (date DATE PRIMARY KEY)")
            if halted and not store.conn.execute("SELECT count(*) FROM playbook_sent WHERE date = ?", [now.date()]).fetchone()[0]:
                # ⏸ 멈춤 중 아침 카드는 한 줄 위주 + 정리 중 보유 건수 (2026-11-29 사용자)
                send_telegram_message(halt.HALT_LINE + "\n" + halt.open_line(store.conn)
                                      + "".join("\n" + mp.card_line() for mp in manual))   # 🧪 들고 있는 수동 실전 계획만 (정리용)
                store.conn.execute("INSERT INTO playbook_sent VALUES (?)", [now.date()])
            if not store.conn.execute("SELECT count(*) FROM playbook_sent WHERE date = ?", [now.date()]).fetchone()[0]:
                rline = None
                if real is not None:
                    from kiwoom_trading.execution.real_report import one_line
                    rline = one_line(store.conn, real_inverse.SEED)
                    paused = real_inverse.is_paused(store.conn, now.date())
                    rline += ("\n⏸ 오늘 실전: 쉼" if paused else "\n▶️ 오늘 실전: 켜짐") + " — 바꾸려면 '실전 쉼' / '실전 재개' (새 매수만, 손절·매도 감시는 그대로)"
                card = build_card(now.date(), regime.trend_text(), real_mode if real is not None else "",
                                  us_ov.text() if us_ov is not None else None, rline)
                send_telegram_message(card + "\n" + _cafe_card_line(now)   # ☕ 카페 종목 제한 켜짐·꺼짐 한 줄
                                      + "".join("\n" + mp.card_line() for mp in manual))   # 🧪 오늘 실전 수동 계획 한 줄
                store.conn.execute("INSERT INTO playbook_sent VALUES (?)", [now.date()])
        except Exception:
            logging.exception("트레이딩 전략 전송 실패")
    small: Optional[SmallAccount] = None
    if not args.once:
        try:   # 💰 10만 원 가상 계좌 (⑥·②·⑤ 먼저 온 신호에 전액, 주문 없음)
            small = None   # 💰 10만 원 가상 계좌 끔 (2026-10-27 사용자 — 실전 계좌와 하는 일이 같음). 기록(ledger)은 남아 있음
            logging.info("10만 원 가상 계좌: 꺼짐")
        except Exception:
            logging.exception("10만 원 계좌 준비 실패")
    jh: Optional[JeonhwangAccount] = None
    if not args.once and jctx is not None:
        try:   # 📘 전황 11시 주도주 1천만 가상 계좌 (모의 계좌와 현금 따로, 주문 없음)
            jh = JeonhwangAccount(store, market, now.date(), jctx, notify=None if args.no_telegram else send_telegram_message)
            logging.info("전황 계좌: 잔고 %s원, 코스피 %s구간 (%s 마감), 대상 %s종목 %s", f"{jh.cash():,.0f}", jctx.zone, jctx.day,
                         len(jctx.targets), ", ".join(t.name for t in jctx.targets[:15]))
        except Exception:
            logging.exception("전황 계좌 준비 실패")
    hong: Optional[HongAccount] = None
    if not args.once:
        try:   # 📕 홍인기 상한가 풀림 1천만 가상 계좌 (2026-10-27 사용자, 주문 없음)
            def hong_real(t, code, name, price, lim):   # 🔴 실전(6️⃣2️⃣5️⃣📕 그날 먼저 온 신호 하나)으로 넘김
                if real is not None and real_mode == "combo":
                    sig = Signal(ts=t.replace(tzinfo=None), kind=HONG_KIND, price=price, level=lim, stop=0.0, reason="상한가 5분↑ 잠김 뒤 풀림")
                    real.on_signals(t, [(code, name, "홍인기", sig)])
            hong = HongAccount(store, market, now.date(), prev_limitups=hlim, notify=None if args.no_telegram else send_telegram_message,
                               on_real=hong_real)
            logging.info("홍인기 계좌: 잔고 수급 확인 %s원 · 수급 없이 %s원, 보유 %s건, 전날 상한가 %s종목 제외", f"{hong.cash('수급 확인'):,.0f}",
                         f"{hong.cash('수급 없이'):,.0f}", len(hong.open_trades()), len(hlim))
        except Exception:
            logging.exception("홍인기 계좌 준비 실패")
    cafe: Optional[CafeLeaderWatcher] = None
    if not args.once and cctx is not None:
        try:   # ☕ 카페(불개미 '수학은직관력') 테마 대장 체크리스트 + 1천만 가상 장부 (2026-10-27 사용자, 주문 없음)
            def cafe_trade(t, code, name, price):   # ☕ 가상 장부가 산 순간(①③⑥ + 눌림 체결, ④ 박스는 10-30 부터 매수 조건 아님) → 모의 매수 (2026-10-27 사용자 '모의·실전 모두' → 10-30 '☕는 실전에서 빼자', 실전은 REAL_OFF 라 real.on_signals 가 받지 않음)
                sig = Signal(ts=t.replace(tzinfo=None, second=0, microsecond=0), kind=CAFE_KIND, price=price, level=price,
                             stop=price * (1 - CAFE_STOP), reason="☕ 테마 대장 · 프리장 햄버거 · 1분봉 고점 돌파 눌림 체결")
                items = [(code, name, "카페", sig)]
                if trader is not None:
                    try:
                        trader.on_signals(t, items, {})
                    except Exception:
                        logging.exception("카페 → 모의 매수 실패")
                if real is not None and real_mode == "combo":
                    real.on_signals(t, items)
            cafe = CafeLeaderWatcher(store, market, client, now.date(), cctx, notify=None if args.no_telegram else send_telegram_message,
                                     on_trade=cafe_trade)
            logging.info("카페 테마 대장: 전날 %s 기준 일봉 %s종목, 테마 소속 %s종목, 잔고 %s원", cctx.day, len(cctx.stocks), len(cctx.themes), f"{cafe.cash():,.0f}")
        except Exception:
            logging.exception("카페 테마 대장 준비 실패")
    hstyles: Optional[HongStylesAccount] = None
    if not args.once and hsctx is not None:
        try:   # 📕 홍인기 상따 밖 (돌파·강한 쪽·애프터 급락) 1천만 가상 장부 (2026-10-27 사용자, 주문 없음)
            hstyles = HongStylesAccount(store, market, now.date(), hsctx, notify=None if args.no_telegram else send_telegram_message,
                                        leaders=cafe.leaders if cafe is not None else None)
            logging.info("홍인기 상따 밖 장부: 대형주 %s종목(60일 고가) · 시총 5위 %s", len(hsctx.big30), ", ".join(hsctx.big5.values()))
        except Exception:
            logging.exception("홍인기 상따 밖 장부 준비 실패")
    events: Optional[EventScenarioBooks] = None
    if not args.once and ectx is not None:
        try:   # 📅 일정 시나리오 (DART 공시 → 무상 권리락·무상증자·자사주 신탁·고배당) 가상 장부 4개 (2026-10-29 사용자, 주문 없음)
            def trust_trade(t, code, name, price):   # 📅 자사주 신탁 장부가 산 순간 → 모의 매수 (2026-11-10 사용자 '모두 다 해줘', 실전은 아님)
                sig = Signal(ts=t.replace(tzinfo=None, second=0, microsecond=0), kind=TRUST_KIND, price=price, level=price,
                             stop=None, reason="📅 자사주 신탁 계약 체결 공시 다음 날 09:00 · 5거래일 뒤 09:00 매도 (모의는 보유 관리 R2·R3 도 걸림)")
                if trader is not None:
                    trader.on_signals(t, [(code, name, "일정", sig)], {})
            events = EventScenarioBooks(store, market, now.date(), ectx, notify=None if args.no_telegram else send_telegram_message,
                                        on_trade=trust_trade)
            logging.info("일정 가상 장부: 전 거래일 %s, 보유 %s건", events.prev, sum(len(b.open_trades()) for b in events.books.values()))
        except Exception:
            logging.exception("일정 가상 장부 준비 실패")
    qulla: Optional[QullaBook] = None
    if not args.once:
        try:   # 🏄 쿨라매기 돌파 가상 장부 (2026-11-15 사용자, 주문 없음): 1·3·6달 상승률 상위 2% & 쉬는 구간 윗선·5분 고점 돌파, 그날 저가 손절,
               # 5거래일째 09:00 절반·본전 손절, 정규장 종가 < 10일선 다음 날 09:00 (스킬 qullamaggie). 정규장 일봉 빈 날은 매 확인 때 조금씩 채움
            qranks, qn, qprev = qulla_rank(now.date())
            qulla = QullaBook(store, market, now.date(), QullaContext(now.date()), qranks, qn, client=client, regime=regime,
                              notify=None if args.no_telegram else send_telegram_message)
            logging.info("쿨라매기 돌파: %s 기준 상승률 상위 %s종목 (전체 %s종목), 보유 %s건, 잔고 %s원", qprev, len(qranks), qn,
                         len(qulla.open_trades()), f"{qulla.cash():,.0f}")
        except Exception:
            logging.exception("쿨라매기 돌파 준비 실패")
    books = tuple((label, b) for label, b in (("📘 전황 계좌", jh), ("📕 홍인기 계좌", hong), ("☕ 카페 테마 대장", cafe),
                                              ("📕 홍인기 상따 밖 장부", hstyles), ("📅 일정 시나리오", events), ("🏄 쿨라매기 돌파", qulla)) if b is not None)
    for b in (jh, hong, cafe, events, qulla):      # 15:40 마감 요약은 따로 보내지 않고 LEDGER_SINK 에 모아 15:42 한 통으로 (📕 상따 밖은 19:58 이라 따로)
        if b is not None:
            b.summary_sink = LEDGER_SINK
    # ⏹ 2026-12-05 사용자 '손실낸 22개 매매 모두를 빼줘': 장부 전체가 접힌 것(☕ 카페 테마 대장·🏄 쿨라매기 돌파)은 보유가 남았을 때만 정리용으로 돌림.
    # ☕ 카페는 보유가 없어도 돌림 — 👑 테마 1등 기록·leaders()(📕 상따 밖 돌파·대장이 씀)는 자료라 계속, 마감 요약만 안 보냄
    retired_books = {id(b) for b in (cafe, qulla) if b is not None and all(retired.book_retired(l.book) for l in
                                                                                 ([b.ledger] if hasattr(b, "ledger") else list(b.books.values())))}
    if retired_books:
        kept = []
        for label, b in books:
            if id(b) not in retired_books:
                kept.append((label, b))
                continue
            try:
                n = _book_open(b)
            except Exception:
                logging.exception("%s 보유 건수 확인 실패 — 정리용으로 계속 돌림", label)
                n = 1
            if n or b is cafe:
                kept.append((label, b))
                if not n:
                    b.summary_sink = []
            logging.info("⏹ %s 접음: 보유 %s건 → %s", label, n, "정리용으로 돌림" if n else ("👑 테마 1등 기록만" if b is cafe else "안 돌림"))
        books = tuple(kept)
    if halted:
        # ⏸ 멈춤 중: 새 매수는 각 장부가 안 함(halt.halted). 보유가 남은 장부만 돌려 원래 매도 규칙대로 정리하고, 다 정리된 장부는 조용히 멈춤.
        # ☕ 카페는 보유가 없어도 돌림 — 👑 테마 1등 기록(cafe_leader_hits)은 자료 수집이라 계속 (요약은 안 보냄)
        kept = []
        for label, b in books:
            try:
                n = _book_open(b)
            except Exception:
                logging.exception("%s 보유 건수 확인 실패 — 정리용으로 계속 돌림", label)
                n = 1
            if n or b is cafe:
                kept.append((label, b))
                if not n:
                    b.summary_sink = []          # 버리는 묶음 — 정리할 게 없으면 마감 요약 안 보냄
            logging.info("⏸ %s: 보유 %s건 → %s", label, n, "정리용으로 돌림" if n else ("👑 테마 1등 기록만" if b is cafe else "멈춤"))
        books = tuple(kept)
    if not args.once:
        try:   # 🌙 애프터 꾸준 상승 가상 장부 (2026-12-03 사용자 '비나텍 12-01 같은 종목 … 다 해줘', 주문 없음) — ⏸ 멈춤 중에도 돎
            grind = AfterGrindBook(store, market, now.date(), screener.hist.keys(), notify=None if args.no_telegram else send_telegram_message)
            books = books + (("🌙 애프터 꾸준 상승", grind),)
            logging.info("애프터 꾸준 상승 장부: 보유 %s건, 잔고 %s원", len(grind.open_trades()), f"{grind.cash():,.0f}")
        except Exception:
            logging.exception("애프터 꾸준 상승 장부 준비 실패")
        try:   # 🔗 미국 짝 종가배팅 가상 장부 (2026-12-03 사용자 '미국 주식이 전날 상승하면 커플링된 한국 종목을 종가 베팅', 주문 없음) — ⏸ 멈춤 중에도 돎
            import duckdb as _dd
            from kiwoom_trading.common.daily_store import DEFAULT_DB_PATH as _DB
            _c = _dd.connect(_DB, read_only=True)
            _prev = _c.execute("SELECT max(date) FROM daily_ohlcv WHERE code = '005930' AND date < ?", [now.date()]).fetchone()[0]
            _c.close()
            couple = UsCoupleBook(store, market, now.date(), _prev, notify=None if args.no_telegram else send_telegram_message)
            books = books + (("🔗 미국 짝 종가배팅", couple),)
            logging.info("미국 짝 종가배팅: 전 거래일 %s, 짝 미국 종목 %s개, 보유 %s건", _prev, len(couple.pairs), len(couple.open_trades()))
        except Exception:
            logging.exception("미국 짝 종가배팅 준비 실패")
        try:   # 🫳 수급 애프터 눌림 종배 가상 장부 (2026-12-05 사용자 '돌림', 주문 없음) — 15:36 통합 대금 보통주 30위·1천억↑ 후보,
               # 19:50~19:58 첫 확인에서 외인+기관 순매수(ka10066 확정치, 못 받으면 잠정치) & 애프터 ≤ 종가 −0.5% 면 가상 매수, 다음 날 09:00 매도. ⏸ 멈춤 중에도 돎
            dip = FlowAfterDipBook(store, market, now.date(), screener.hist.keys(), notify=None if args.no_telegram else send_telegram_message)
            books = books + (("🫳 수급 애프터 눌림 종배", dip),)
            logging.info("수급 애프터 눌림 종배 장부: 보유 %s건, 잔고 %s원", len(dip.open_trades()), f"{dip.cash():,.0f}")
        except Exception:
            logging.exception("수급 애프터 눌림 종배 장부 준비 실패")
        # 하락장 인버스 두 무기 반씩 (2026-12-06 사용자 '둘 다 반씩 시작', 주문 없음) — KODEX 인버스 114800, 무기마다 500만, ⏸ 멈춤 중에도 돎.
        # 5️⃣ 약세장 인버스(가상): 09:10 하락 흐름 보통 날 09:11~09:16 매수 +5%·−3%·다음 날 09:00 (실주문 5️⃣ 는 멈춤 그대로)
        # ✂️ 5·10선 교차 인버스: 전날 코스피 < 60일선인 날, KRX 10분봉 5·10선 위로 교차 매수 · 아래로 교차 매도 (스킬 inverse-split)
        try:
            weak_v = WeakInverseBook(store, market, now.date(), regime, notify=None if args.no_telegram else send_telegram_message, us=us_ov)
            books = books + (("5️⃣ 약세장 인버스(가상)", weak_v),)
            logging.info("약세장 인버스(가상) 장부: 보유 %s건, 잔고 %s원", len(weak_v.open_trades()), f"{weak_v.cash():,.0f}")
        except Exception:
            logging.exception("약세장 인버스(가상) 장부 준비 실패")
        try:
            icross = InverseCrossBook(store, market, now.date(), notify=None if args.no_telegram else send_telegram_message)
            books = books + (("✂️ 5·10선 교차 인버스", icross),)
            logging.info("5·10선 교차 인버스 장부: 보유 %s건, 잔고 %s원", len(icross.open_trades()), f"{icross.cash():,.0f}")
        except Exception:
            logging.exception("5·10선 교차 인버스 장부 준비 실패")
        try:   # ↩️ 10분 반대 걸기 가상 장부 (2026-12-08 사용자 '10분 반대 걸기 가상 장부로 돌려줘', 주문 없음) — 09:10 KODEX 200 시가 대비 ±0.5% 넘으면
               # 반대쪽(오르면 KODEX 인버스·내리면 KODEX 200) 09:10 봉 시가 가상 매수, 그날 15:30 종가 매도. 1천만, 모든 날, ⏸ 멈춤 중에도 돎 (스킬 open-fade)
            ofade = OpenFadeBook(store, market, now.date(), notify=None if args.no_telegram else send_telegram_message)
            books = books + (("↩️ 10분 반대 걸기", ofade),)
            logging.info("10분 반대 걸기 장부: 보유 %s건, 잔고 %s원", len(ofade.open_trades()), f"{ofade.cash():,.0f}")
        except Exception:
            logging.exception("10분 반대 걸기 장부 준비 실패")
        try:   # 🇺🇸 저녁 미국 카드 (2026-12-03 사용자 '저녁 프리장 때 참고할 미국 시장·뉴스 루틴 디테일하게') — 알림·기록만, 매매 없음.
               # 미국 프리마켓 시작+5분(겨울 18:05·서머타임 17:05)·19:40 두 번 (12-03 사용자 '겹치는 시간 최대한 집중' → 시차 순위·대형주 따로 놀기·장 마감 뒤 일정). 받기는 뒤쪽 스레드 → 스캔을 안 막음. ⏸ 멈춤 중에도 돎
            from kiwoom_trading.common.us_evening import UsEveningCard
            books = books + (("🇺🇸 저녁 미국 카드", UsEveningCard(store, market, now.date(),
                                                               notify=None if args.no_telegram else send_telegram_message)),)
        except Exception:
            logging.exception("저녁 미국 카드 준비 실패")
    strong: Optional[StrongListWatcher] = None
    if not args.once:   # 📡 오늘의 강세 종목 — 대금·상승률 상위 (2026-10-26 사용자, 매수 없음)
        strong = StrongListWatcher(store, market, now.date(), screener.names, notify=None)   # 2026-10-27 사용자: 실전·모의·가상 매매 대상이 아닌 포착은 알림 안 함 (기록·로그만)
    dwatch: Optional[DanswerWatch] = None
    if not args.once:
        try:   # 📒 [디앤서] 관심종목 2-2-2 · 🛡️ 하락장 헤지주 (2026-10-26 사용자, 주문 없음)
            dwatch = DanswerWatch(store, market, client, now.date(), screener.names, screener.sectors, regime=regime,
                                  notify=None,   # 2026-10-27 사용자: 실전·모의·가상 매매 대상이 아닌 포착은 알림 안 함 (기록·로그만)
                                  theme_map=screener.theme_map, theme_names=store.theme_names())
        except Exception:
            logging.exception("디앤서 관심종목 준비 실패")

    def send_summary() -> None:
        messages = build_summary(store, now.date(), board, market)
        if trader is not None:
            messages.append(trader.status_message())
        for message in messages:
            send_telegram_message(message, parse_mode="HTML" if "<pre>" in message else "")
        logging.info("텔레그램 '정리' 응답 전송")

    def set_real_pause(paused: bool) -> None:
        real_inverse.set_pause(store.conn, now.date(), paused)
        logging.info("실전 %s (텔레그램)", "쉼" if paused else "재개")
        held = len(real.actives()) if real is not None else 0
        send_telegram_message(("⏸ 실전 쉼 — 오늘 새 매수만 멈춤. 손절·익절·다음 날 매도는 그대로 감시함" if paused
                               else "▶️ 실전 재개 — 신호가 오면 다시 삼") + f" (보유 {held}종목)")

    def wait_tick() -> None:   # 기다리는 동안 5초마다: 모의 보유 감시 + 🧪 수동 실전 계획 (09:00 첫 체결·손절을 1분 기다리지 않게)
        for mp in manual:
            mp.tick(datetime.now(KST))
        if trader is not None:
            trader.tick(datetime.now(KST))

    listener = StopListener(enabled=not args.no_telegram, on_summary=send_summary, on_pause=set_real_pause,
                            on_tick=wait_tick if (trader or manual) else None)
    stop_command: Optional[str] = None
    try:
        if not args.force:
            while datetime.now(KST).time() < MARKET_OPEN and not stop_command:
                stop_command = listener.sleep(15)
        while not stop_command:
            started = time.monotonic()
            now = datetime.now(KST)
            if not args.force and now.time() >= MARKET_SCAN_END:
                logging.info("장중 스캔 종료 시각")
                break
            try:
                if not args.force and now.time() >= HOLIDAY_CHECK_AFTER:
                    probe = market.search_rank("4")
                    if probe and probe[0].as_of and probe[0].as_of != now.strftime("%Y%m%d"):
                        logging.info("오늘 데이터가 없음(휴장일로 판단, 기준일 %s) → 종료", probe[0].as_of)
                        break
                run_once(screener, market, store, telegram=not args.no_telegram, watcher=watcher, early=early, investors=investors,
                         themes=themes, board=board, trader=trader, leader=leader, pullback=pullback, nine=nine, bigcap=bigcap, regime=regime, inverse=inverse, contra=contra, retest=retest, up=up, block=block, newhigh=newhigh, trend=trend, surges=surges, burger=burger, weak_inv=weak_inv, rebreak=rebreak, danswer=danswer, small=small, real=real, manual=manual, reclaim=reclaim, center=center, align=align, fractal=fractal, kell_d=kell_d, kell_m=kell_m, ha_d=ha_d, ha_m=ha_m, crash=crash, vb=vb, turtle=turtle, elog=elog, dwatch=dwatch, strong=strong, books=books, leader_fn=cafe.leaders if cafe is not None and not halted else None, hold_check=hold_check)
            except Exception:
                logging.exception("스캔 실패 (다음 주기에 재시도)")
            if args.once:
                break
            stop_command = listener.sleep(max(1.0, args.interval - (time.monotonic() - started)))
    finally:
        # 19:55 전에 꺼져도(멈춰·장애) 정규장이 끝났으면 그때까지 결과로 리포트
        if trader is not None and not trader.reported and datetime.now(KST).time() >= dtime(15, 30):
            try:
                trader.send_report(datetime.now(KST))
            except Exception:
                logging.exception("모의투자 리포트 실패")
        store.close()
    if stop_command:
        logging.info("텔레그램 '%s' 명령으로 장중 스캐너 종료", stop_command)
        held = [t.name for t in trader.active()] if trader else []
        send_telegram_message(
            f"🛑 장중 스캐너를 멈췄습니다 ({datetime.now(KST):%H:%M})\n"
            "다시 켜려면 PC에서: Start-ScheduledTask -TaskName EllieTrading_ScreenerIntraday\n"
            "(다음 평일 07:50에는 자동으로 다시 시작됩니다)"
            + (f"\n⚠️ 모의투자 보유 종목이 남아 있습니다: {', '.join(held)} — 손절·정리 감시도 멈춥니다 "
               "(다시 켜면 이어서 감시, 그대로 두면 다음 날 09:00 정리)" if held else "")
            + "".join(f"\n⚠️ {getattr(mp, 'label', '🧪 수동 인버스 3분할')} 실전 보유가 남아 있음 — 스캐너가 꺼져 손절 감시도 멈춤 (다시 켜면 이어서 감시·매도)"
                      for mp in manual if mp.has_position())
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
