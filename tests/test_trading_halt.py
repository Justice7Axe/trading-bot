"""⏸ 국장 매매 전부 멈춤 스위치 (TRADING_HALT, 2026-11-29 사용자) 시험 — 임시 DB·가짜 시세·가짜 주문만 씀 (실서버·data/*.duckdb 안 건드림).

켜면: 키움 모의·매매별 가상 계좌·실전·🧪 수동 계획·가상 장부의 새 매수 0, 장부별 매수 판정 안 돎, 📈 켈·🕯 30분은 보유 매도 판정만.
이미 든 보유는 원래 매도 규칙대로 정리, 장중 자료 저장(순위·수급)은 그대로. 끄면 예전과 같음.

    .venv\\Scripts\\python.exe tests\\test_trading_halt.py
"""
import os as _os
_os.environ.setdefault("VIRTUAL_HALT", "0")   # .env.local 의 ⏹ VIRTUAL_HALT=1(12-08) 이 시험 장부 매수를 막지 않게
import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from types import SimpleNamespace

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

import duckdb

from kiwoom_trading.common import halt
from kiwoom_trading.common import retired

retired.clear_for_tests()   # 2026-12-05 접은 매매(2️⃣·☕·🏄·🐢·📕 상따 밖 등)도 코드는 남음 → 이 파일은 규칙 자체를 시험하므로 목록을 비우고 돌림 (막히는지는 tests/test_retired.py)


class Halt:
    """with Halt(True): ... — 시험 동안만 TRADING_HALT 를 바꾸고 원래 값으로 돌려놓음."""

    def __init__(self, on: bool):
        self.on = on

    def __enter__(self):
        halt.halted()                                    # .env.local 을 먼저 한 번 읽혀 두고 (뒤에 덮어쓰지 않게)
        self.old = os.environ.get(halt.ENV_FLAG)
        os.environ[halt.ENV_FLAG] = "1" if self.on else "0"
        return self

    def __exit__(self, *exc):
        if self.old is None:
            os.environ.pop(halt.ENV_FLAG, None)
        else:
            os.environ[halt.ENV_FLAG] = self.old


def test_flag_values():
    for v, want in (("1", True), ("true", True), ("ON", True), ("yes", True), ("0", False), ("", False), ("off", False)):
        old = os.environ.get(halt.ENV_FLAG)
        halt.halted()
        os.environ[halt.ENV_FLAG] = v
        try:
            assert halt.halted() is want, (v, halt.halted())
        finally:
            if old is None:
                os.environ.pop(halt.ENV_FLAG, None)
            else:
                os.environ[halt.ENV_FLAG] = old
    assert "멈춤" in halt.HALT_LINE and "SOXL" in halt.HALT_LINE and "11-29" in halt.HALT_LINE


# ------------------------------------------------------------ 키움 모의 + 매매별 가상 계좌
def test_paper_no_new_buy_but_existing_exits():
    import test_paper_accounts as TA
    from kiwoom_trading.execution import paper as P
    from kiwoom_trading.strategies.resistance_retest.live import RETEST_KIND

    e = TA.Env({"000001": 10_000, "000002": 10_000})
    try:
        now = TA.at(10, 0)
        with Halt(False):                                # 멈추기 전에 산 보유 (정리 대상)
            e.trader.on_signals(now, [TA.sig("000001", RETEST_KIND, now, 10_000, stop=9_500)], {})
        n_mock, n_acc = len(e.trader.trades), len(e.trader.accounts.trades)
        assert any(t.status in P.ACTIVE for t in e.trader.trades) and any(t.status == "open" for t in e.trader.accounts.trades)
        with Halt(True):
            now2 = TA.at(10, 5)
            e.trader.on_signals(now2, [TA.sig("000002", RETEST_KIND, now2, 10_000)], {})
            assert len(e.trader.trades) == n_mock and len(e.trader.accounts.trades) == n_acc, "멈춤 중 새 매수·skipped 기록 0"
            assert e.store.conn.execute("SELECT count(*) FROM paper_trades WHERE code = '000002'").fetchone()[0] == 0
            assert e.store.conn.execute(f"SELECT count(*) FROM {P.ACCOUNT_TABLE} WHERE code = '000002'").fetchone()[0] == 0
            orders_before = list(e.trader.mock.orders)
            # 이미 든 보유는 원래 규칙대로 손절
            e.market.prices["000001"] = 9_400
            e.trader.accounts.tick(TA.at(10, 30))
            a = next(t for t in e.trader.accounts.trades if t.code == "000001")
            assert a.status == "closed" and a.sell_reason == "손절", (a.status, a.sell_reason)
            m = next(t for t in e.trader.trades if t.code == "000001" and t.status in P.ACTIVE)
            m.status, m.buy_price, m.peak = "open", 10_000.0, 10_000.0      # 가짜 모의 서버는 체결을 안 돌려줘서 체결된 것으로 둠
            e.trader._watch(TA.at(10, 30), m, "real")
            assert m.status in ("selling", "closed"), (m.status, m.sell_reason, m.note)
            assert all(o[0] == "sell" for o in e.trader.mock.orders if o not in orders_before), e.trader.mock.orders   # 매수 주문 0
    finally:
        e.close()


def test_paper_report_only_when_touched():
    import test_paper_accounts as TA

    e = TA.Env({"000001": 10_000})
    try:
        sent = []
        e.trader.notify = sent.append
        with Halt(True):
            e.trader.send_report(TA.at(15, 40), final=False)
            assert sent == [] and e.trader.reported_close, "정리 중 보유 없으면 15:40 리포트 안 보냄"
            e.trader.send_report(TA.at(19, 55), final=True)
            assert sent == [] and e.trader.reported
        e2 = TA.Env({"000001": 10_000})
        try:
            from kiwoom_trading.strategies.resistance_retest.live import RETEST_KIND
            now = TA.at(10, 0)
            with Halt(False):
                e2.trader.on_signals(now, [TA.sig("000001", RETEST_KIND, now, 10_000)], {})
            sent2 = []
            e2.trader.notify = sent2.append
            with Halt(True):
                e2.trader.send_report(TA.at(15, 40), final=False)
            assert sent2, "정리 중 보유가 있으면 리포트 보냄"
        finally:
            e2.close()
    finally:
        e.close()


def test_paper_r6_add_blocked_sells_instead():
    import test_paper_accounts as TA
    from kiwoom_trading.execution import hold_manage

    e = TA.Env({"000001": 10_000})
    try:
        t = SimpleNamespace(qty=10, virtual=True, buy_price=10_000, id="x", code="000001", name="가짜", note="", kind="시험")
        with Halt(True):
            why = e.trader._hold_add(TA.at(10, 0), t, 8_000, {"base": None, "added": False, "steps": 0, "r2_date": None})
        assert why == halt.SKIP_REASON and t.qty == 10, why   # 추가 매수 안 함 → _hold_manage 가 R3 대로 매도
    finally:
        e.close()


# ------------------------------------------------------------ 실전
def test_real_no_buy_when_halted():
    import test_real_improve as TR
    from kiwoom_trading.screener.intraday_signals import Signal
    from kiwoom_trading.strategies.after_align.live import KIND as ALIGN_KIND

    store = TR._store()
    t, notes = TR._trader(store)
    t.market.px["111111"] = 10_000
    now = datetime(2026, 11, 16, 9, 45)
    sig = Signal(now, ALIGN_KIND, 9_990.0, 9_900.0, 9_990 * 0.97, "🪜 애프터 정배열 — GC")
    with Halt(True):
        t.on_signals(now, [("111111", "가짜종목", "애프터 정배열", sig)])
    assert t.client.orders == [] and notes == []
    assert store.conn.execute("SELECT count(*) FROM real_trades").fetchone()[0] == 0
    with Halt(False):                                    # 끄면 예전처럼 삼
        t.on_signals(now, [("111111", "가짜종목", "애프터 정배열", sig)])
    assert len([o for o in t.client.orders if o[0] == "buy"]) == 1


# ------------------------------------------------------------ 🧪 수동 실전 계획
def test_manual_plan_new_plan_not_loaded_but_holding_plan_exits():
    import test_manual_plan as TM

    with Halt(True):                                     # 오늘 날짜 새 계획 → 실행기도 실계좌 클라이언트도 안 만듦
        e = TM.Env()
        made = []
        rs = TM.M.load_runners(TM.D1, e.market, e.conn, client_factory=lambda: made.append(1) or e.client,
                               plan_dir=e.dir, state_dir=e.dir, now=TM.at(TM.D1, "07:50"))
        assert rs == [] and made == []
    e = TM.Env()
    with Halt(False):
        r = TM.open_day(e)                               # 1차 체결 (멈추기 전 보유)
    assert len(e.client.buys()) == 1
    with Halt(True):
        # 눌림 −0.5% 뒤 반등 봉이 나와도 2차 안 삼
        e.market.px = 1_370
        e.market.bars = [TM.bar(TM.D1, "09:05", 1_380, 1_380, 1_370, 1_372), TM.bar(TM.D1, "09:06", 1_372, 1_378, 1_371, 1_377)]
        TM.tick(r, TM.at(TM.D1, "09:07", 5))
        TM.tick(r, TM.at(TM.D1, "09:08", 5))
        assert len(e.client.buys()) == 1, e.client.buys()
        # 다음 날: 들고 있는 계획은 다시 읽히고 09:00 전량 매도 (원래 규칙)
        r2 = e.runner(TM.D2, TM.at(TM.D2, "07:50"))
        assert r2 is not None and r2.has_position()
        e.market.px = 1_400
        TM.tick(r2, TM.at(TM.D2, "09:00", 5))
        assert len(e.client.sells()) == 1 and e.client.sells()[0][2] == 11, e.client.sells()


# ------------------------------------------------------------ 가상 장부 (ledger)
def test_ledger_buy_blocked_manage_still_closes():
    from kiwoom_trading.execution.ledger import Ledger, Plan

    conn = duckdb.connect(os.path.join(tempfile.mkdtemp(), "l.duckdb"))
    day = date(2026, 11, 30)
    lg = Ledger(conn, "시험", "🧪", day, 1_000_000, 3)
    now = datetime(2026, 11, 30, 10, 0)
    with Halt(False):
        assert lg.buy(now, "000001", "가짜1", 10_000, Plan(stop=9_500)) is not None
    with Halt(True):
        assert lg.buy(now, "000002", "가짜2", 10_000, Plan(stop=9_500)) is None
        assert [t["code"] for t in lg.open_trades()] == ["000001"]
        lg.manage(datetime(2026, 11, 30, 10, 5), lambda code, integrated=False: 9_400)
        assert lg.open_trades() == [] and conn.execute("SELECT reason FROM ledger_trades WHERE code = '000001'").fetchone()[0]
        assert halt.open_counts(conn) == {}
        assert halt.activity(conn, day) == 1                  # 오늘 매수·매도 1건 (보유 0)
        assert halt.activity(conn, day + timedelta(days=1)) == 0


def test_open_counts_and_line():
    conn = duckdb.connect(os.path.join(tempfile.mkdtemp(), "c.duckdb"))
    from kiwoom_trading.execution.ledger import Ledger, Plan
    from kiwoom_trading.execution import paper as P
    from kiwoom_trading.screener.store import ScreenerStore
    st = ScreenerStore(os.path.join(tempfile.mkdtemp(), "s.duckdb"))
    try:
        assert halt.open_line(st.conn) == "정리 중 보유 없음"
        with Halt(False):
            Ledger(st.conn, "돌파", "📕", date(2026, 11, 27), 1_000_000, 3).buy(datetime(2026, 11, 27, 10), "000001", "가짜", 1_000, Plan(next_day=True))
        t = P.Trade("t1", date(2026, 11, 27), "000002", "가짜2", "터틀 돌파", "시험", None, None, None, "TURTLE", "open", qty=1, buy_price=1.0)
        P.save_trade(st, t)
        c = halt.open_counts(st.conn)
        assert c == {"키움 모의": 1, "📕 상따 밖 돌파": 1}, c
        assert "정리 중 보유 2건" in halt.open_line(st.conn)
    finally:
        st.close()
        conn.close()


# ------------------------------------------------------------ 장부별 매수 판정 (멈춤 중 안 돎 · 매도는 돎)
def _calls():
    log = []

    def rec(name):
        return lambda *a, **k: log.append(name)
    return log, rec


def _check_book(make, now, buy_names, sell_names):
    for on in (True, False):
        log, rec = _calls()
        b = make(rec)
        with Halt(on):
            b.tick(now, [])
        bought = [n for n in log if n in buy_names]
        sold = [n for n in log if n in sell_names]
        assert sold, (type(b).__name__, on, log)          # 매도(보유 정리)는 늘 돎
        if on:
            assert not bought, (type(b).__name__, log)
        else:
            assert bought, (type(b).__name__, log)        # 끄면 예전처럼 매수 판정


def test_books_skip_buy_when_halted():
    from kiwoom_trading.strategies.jeonhwang import live as J
    from kiwoom_trading.strategies.hong_limitup import live as H
    from kiwoom_trading.strategies.hong_styles import live as HS
    from kiwoom_trading.strategies.event_scenario import live as EV
    from kiwoom_trading.strategies.qullamaggie import live as Q
    from kiwoom_trading.strategies.cafe_leader import live as CF

    d = date(2026, 11, 30)

    def jh(rec):
        b = J.JeonhwangAccount.__new__(J.JeonhwangAccount)
        b.ledger = SimpleNamespace(manage=rec("manage"))
        b.market, b.checked, b.reported = None, False, True
        b._buy = lambda *a: rec("buy")() or "note"
        b._mark = lambda *a: None
        return b
    _check_book(jh, datetime(2026, 11, 30, 11, 0), {"buy"}, {"manage"})

    def hong(rec):
        b = H.HongAccount.__new__(H.HongAccount)
        b.books = {"수급 확인": SimpleNamespace(manage=rec("manage"))}
        b.market, b.reported = None, True
        b._watch = rec("buy")
        return b
    _check_book(hong, datetime(2026, 11, 30, 10, 0), {"buy"}, {"manage"})

    def hs(rec):
        b = HS.HongStylesAccount.__new__(HS.HongStylesAccount)
        b.books = {"돌파": SimpleNamespace(manage=rec("manage"))}
        b.market, b.reported, b.pending, b.leaders, b.s_done = None, True, {}, None, False
        b._breakout, b._strong_side, b._after_drop = rec("buy"), rec("buy"), rec("buy")
        return b
    _check_book(hs, datetime(2026, 11, 30, 10, 0), {"buy"}, {"manage"})

    def ev(rec):
        b = EV.EventScenarioBooks.__new__(EV.EventScenarioBooks)
        b.thread, b.ready, b.bought, b.reported = object(), True, False, True
        b._sell, b._buy = rec("sell"), rec("buy")
        return b
    _check_book(ev, datetime(2026, 11, 30, 9, 1), {"buy"}, {"sell"})

    def q(rec):
        b = Q.QullaBook.__new__(Q.QullaBook)
        b.open_trades = lambda: [{"code": "000001"}]
        b.ranks = {"000002": {}}
        b.ctx = SimpleNamespace(info={}, bad={}, prepare=lambda codes, *a: rec("prepare:" + ",".join(codes))())
        b.market, b.client, b.fetch_budget, b.reported = None, None, 0, True
        b.log_candidates = lambda: None
        b._sell, b._buy = rec("sell"), rec("buy")
        return b
    _check_book(q, datetime(2026, 11, 30, 10, 0), {"buy", "prepare:000001,000002"}, {"sell"})

    def cafe(rec):
        b = CF.CafeLeaderWatcher.__new__(CF.CafeLeaderWatcher)
        b.today, b.reported = d, True
        b.ctx = SimpleNamespace(stocks={"000001": None})
        b._manage, b._scan, b._capture_tops = rec("manage"), rec("buy"), rec("tops")
        return b
    _check_book(cafe, datetime(2026, 11, 30, 10, 0), {"buy"}, {"manage", "tops"})   # 👑 테마 1등 기록(자료)은 멈춤 중에도


# ------------------------------------------------------------ 📈 켈·🕯 30분: 보유 매도 판정만
def test_minute_watchers_exits_only():
    from kiwoom_trading.strategies.kell_squeeze import live as K
    from kiwoom_trading.strategies.heikin_ashi import live as HA

    for cls in (K.KellMinuteWatcher, HA.HaMinuteWatcher):
        w = cls.__new__(cls)
        w.day, w.last_k, w.morning_done, w.regime, w.done = date(2026, 11, 30), None, False, None, set()
        w.exits, w.exits_only = {}, True
        hit = []
        w._refresh_exits = lambda k, label: hit.append(label) or setattr(w, "exits", {"t1": "매도"})
        w.sel = SimpleNamespace(pick=lambda *a, **k: (_ for _ in ()).throw(AssertionError("멈춤 중 후보 고르기 안 함")))
        out = w.check(datetime(2026, 11, 30, 10, 1), [])
        assert out == [] and hit and w.exits == {"t1": "매도"}, (cls.__name__, out, hit)


# ------------------------------------------------------------ 장중 한 번 돌기: 자료 저장은 그대로, 매수 0
def test_run_once_saves_data_no_trades():
    from kiwoom_trading.screener import run_intraday as RI

    saved, sent, steps, buys, ticks = [], [], [], [], []
    store = SimpleNamespace(conn=duckdb.connect(os.path.join(tempfile.mkdtemp(), "r.duckdb")),
                            save_ranks=lambda now, kind, rows: saved.append(kind), snapshot=lambda: saved.append("snapshot"),
                            save_signal=lambda *a, **k: buys.append("signal"))
    market = SimpleNamespace(search_rank=lambda rng: [], value_rank=lambda pages=1: [])
    trader = SimpleNamespace(tick=lambda now, force=False: ticks.append(1), on_signals=lambda *a, **k: buys.append("paper"), lead_now={})
    investors = SimpleNamespace(step=lambda now, m, s: steps.append("investor"))
    old_send, old_refresh = RI.send_telegram_message, RI.cafe_universe.maybe_refresh
    RI.send_telegram_message = lambda *a, **k: sent.append(a)
    RI.cafe_universe.maybe_refresh = lambda now: None
    RI.LEDGER_SINK.clear()
    try:
        with Halt(True):
            n = RI.run_once(SimpleNamespace(today=date.today()), market, store, telegram=True, investors=investors, trader=trader,
                            regime=SimpleNamespace(update=lambda *a: steps.append("regime")))
        assert n == 0
        assert {"search_1m", "search_day", "value_krx", "search_30s", "search_10m", "snapshot"} <= set(saved), saved
        assert "investor" in steps and "regime" in steps and ticks, steps   # 수급 스냅샷·시장 판정 기록·보유 매도 감시는 돎
        assert buys == [] and sent == [], (buys, sent)                      # 신호·매수·알림 0
    finally:
        RI.send_telegram_message, RI.cafe_universe.maybe_refresh = old_send, old_refresh
        store.conn.close()


if __name__ == "__main__":
    import inspect
    ok = 0
    for name, f in sorted(globals().items()):
        if name.startswith("test_") and inspect.isfunction(f):
            f()
            ok += 1
            print("ok", name)
    print(f"통과 {ok}")
