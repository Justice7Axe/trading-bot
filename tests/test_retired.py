"""⏹ 접은 매매 22개 (2026-12-05 사용자 '손실낸 22개 매매 모두를 빼줘') 시험 — 메모리 DB·가짜 객체만 씀 (실서버·data/*.duckdb 안 건드림).

- common/retired.py 의 종류·장부 이름이 각 strategies 상수와 같은지
- 남기는 매매(1️⃣·🪜·5️⃣·📏·📅·🎯 눌림 돌파·🎯 대형주 수급·📕 수급 확인·🌙 애프터 꾸준 상승·🔗 미국 짝)는 목록에 없는지
- 키움 모의·🧾 매매별 가상 계좌·실전·가상 장부가 접은 매매의 새 매수를 안 받는지, 들고 있던 보유는 원래 매도 규칙대로 파는지

    .venv\\Scripts\\python.exe -m tests.test_retired
"""
import os
from datetime import date, datetime

import duckdb

from kiwoom_trading.common import halt, retired
from kiwoom_trading.screener.intraday_signals import Signal

DAY = date(2026, 12, 7)


class HaltOff:
    """시험 동안 TRADING_HALT·VIRTUAL_HALT 를 끔 (.env.local 의 1 을 덮어씀) — 접은 매매 목록만으로 막히는지 보려고."""
    FLAGS = (halt.ENV_FLAG, "VIRTUAL_HALT")

    def __enter__(self):
        halt.halted()
        self.old = {k: os.environ.get(k) for k in self.FLAGS}
        for k in self.FLAGS:
            os.environ[k] = "0"

    def __exit__(self, *a):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _sig(kind: str, price: float = 10_000.0) -> Signal:
    return Signal(ts=datetime(2026, 12, 7, 10, 0), kind=kind, price=price, level=price, stop=price * 0.97, reason="시험")


def test_names_match_strategy_constants():
    from kiwoom_trading.strategies.cafe_leader.live import BOOK as CAFE_BOOK, KIND as CAFE_KIND
    from kiwoom_trading.strategies.contra_close.live import KIND as CONTRA_KIND
    from kiwoom_trading.strategies.crash_rebound.live import KIND as CRASH_KIND
    from kiwoom_trading.strategies.danswer.rebreak import KIND as REBREAK_KIND
    from kiwoom_trading.strategies.early_nine.live import KIND as NINE_KIND
    from kiwoom_trading.strategies.heikin_ashi.live import KIND_M as HA_M_KIND
    from kiwoom_trading.strategies.hong_limitup.live import BOOKS as HONG_BOOKS, HONG_KIND
    from kiwoom_trading.strategies.hong_styles.live import BOOKS as HS_BOOKS
    from kiwoom_trading.strategies.inverse.live import KIND as INVERSE_KIND
    from kiwoom_trading.strategies.kell_squeeze.live import KIND_M as KELL_M_KIND
    from kiwoom_trading.strategies.leader_shape.live import KIND as LEADER_KIND
    from kiwoom_trading.strategies.premarket_reclaim.live import KIND as RECLAIM_KIND
    from kiwoom_trading.strategies.qullamaggie.live import BOOK as QULLA_BOOK
    from kiwoom_trading.strategies.regime_plays.live import NEWHIGH_KIND
    from kiwoom_trading.strategies.resistance_retest.live import RETEST_KIND
    from kiwoom_trading.strategies.turtle.live import KIND as TURTLE_KIND
    from kiwoom_trading.execution.small import BOOK as SMALL_BOOK
    from kiwoom_trading.screener.market_regime import UP_ONLY_KINDS
    kinds = {CAFE_KIND, CONTRA_KIND, CRASH_KIND, REBREAK_KIND, NINE_KIND, HA_M_KIND, HONG_KIND, INVERSE_KIND, KELL_M_KIND, LEADER_KIND,
             RECLAIM_KIND, NEWHIGH_KIND, RETEST_KIND, TURTLE_KIND, "지지 반등", "돌파 후 눌림"}
    assert set(UP_ONLY_KINDS) >= {"지지 반등", "돌파 후 눌림"}          # 🎯 박스 신호 두 종류 이름 확인
    assert set(retired.RETIRED_KINDS) == kinds, set(retired.RETIRED_KINDS) ^ kinds
    books = {CAFE_BOOK, QULLA_BOOK, SMALL_BOOK, "수급 없이", "강한 쪽", "돌파", "애프터 급락"}
    assert {"수급 없이"} <= set(HONG_BOOKS) and {"강한 쪽", "돌파", "애프터 급락"} <= set(HS_BOOKS)
    assert set(retired.RETIRED_BOOKS) == books, set(retired.RETIRED_BOOKS) ^ books
    # ☕ 카페 테마 대장은 신호 종류·가상 장부 둘 다라 한 매매로 셈 → 22개
    assert len(retired.RETIRED_KINDS) + len(retired.RETIRED_BOOKS) - 1 == 22


def test_kept_strategies_not_retired():
    from kiwoom_trading.strategies.after_align.live import KIND as ALIGN_KIND
    from kiwoom_trading.strategies.after_grind.live import BOOK as GRIND_BOOK
    from kiwoom_trading.strategies.bigcap_flow.live import KIND as BIGCAP_KIND
    from kiwoom_trading.strategies.event_scenario.live import BOOKS as EV_BOOKS, TRUST_KIND
    from kiwoom_trading.strategies.inverse.live import WEAK_KIND
    from kiwoom_trading.strategies.pullback_breakout.live import KIND as PULLBACK_KIND
    from kiwoom_trading.strategies.regime_plays.live import BLOCK_KIND, UP_KIND
    from kiwoom_trading.strategies.trend_hold.live import KIND as TREND_KIND
    from kiwoom_trading.strategies.us_couple.live import BOOK as COUPLE_BOOK
    from kiwoom_trading.strategies.vol_breakout.live import KIND as VB_KIND
    for k in (UP_KIND, ALIGN_KIND, WEAK_KIND, VB_KIND, TRUST_KIND, PULLBACK_KIND, BIGCAP_KIND, TREND_KIND, BLOCK_KIND):
        assert not retired.kind_retired(k), k
    for b in ["수급 확인", "돌파·대장", GRIND_BOOK, COUPLE_BOOK] + [f"일정 {v}" for v in EV_BOOKS.values()]:
        assert not retired.book_retired(b), b


def test_drop_filters_only_retired():
    items = [("000001", "가", "s", _sig("터틀 돌파")), ("000002", "나", "s", _sig("상승장 장 초")), ("000003", "다", "s", _sig("카페 테마 대장"))]
    assert [x[0] for x in retired.drop(items, "시험")] == ["000002"]
    assert retired.drop([], "시험") == []


def test_ledger_retired_book_no_buy_but_sells():
    from kiwoom_trading.execution.ledger import Ledger, Plan
    conn = duckdb.connect(":memory:")
    with HaltOff():
        cafe = Ledger(conn, "카페 대장", "☕", DAY)
        keep = Ledger(conn, "수급 확인", "📕", DAY)
        assert cafe.buy(datetime(2026, 12, 7, 9, 30), "000001", "가", 10_000, Plan(stop=9_800)) is None     # 접은 장부 → 새 매수 없음
        assert keep.buy(datetime(2026, 12, 7, 9, 30), "000002", "나", 10_000, Plan(stop=9_800)) is not None  # 남긴 장부는 그대로 삼
    # 접기 전에 들고 있던 보유 → 원래 손절 규칙대로 판다
    conn.execute("""INSERT INTO ledger_trades (id, book, date, code, name, buy_ts, buy_price, qty, plan, part_qty, status, note)
                    VALUES ('old', '카페 대장', ?, '000003', '다', ?, 10000, 10, ?, 0, 'open', '')""",
                 [DAY, datetime(2026, 12, 7, 9, 1), Plan(stop=9_800).dumps()])
    cafe.manage(datetime(2026, 12, 7, 10, 0), lambda code, integrated: 9_700.0)
    assert conn.execute("SELECT status, reason FROM ledger_trades WHERE id = 'old'").fetchone() == ("closed", "손절")
    conn.close()


def test_paper_on_signals_drops_retired():
    from kiwoom_trading.execution import paper as P
    tr = P.PaperTrader.__new__(P.PaperTrader)         # 모의 서버를 안 부르게 __init__ 은 건너뜀
    seen, acct = [], []
    tr.trades, tr.today = [], DAY
    tr.accounts = type("A", (), {"on_signals": lambda self, now, items, flow: acct.extend(items)})()
    tr._buy = lambda now, t, s: seen.append(t.kind)
    tr._save = lambda t: None
    items = [("000001", "가", "s", _sig("터틀 돌파")), ("000002", "나", "s", _sig("변동성 돌파")),
             ("000003", "다", "s", _sig("시가 탈환")), ("000004", "라", "s", _sig("인버스 갭"))]
    with HaltOff():
        tr.on_signals(datetime(2026, 12, 7, 10, 0), items, {})
    assert seen == ["변동성 돌파"], seen                                   # 키움 모의·잔고 밖 가상
    assert [x[3].kind for x in acct] == ["변동성 돌파"], acct              # 🧾 매매별 가상 계좌에도 접은 매매는 안 넘어감


def test_paper_turtle_add_blocked():
    from kiwoom_trading.execution import paper as P
    tr = P.PaperTrader.__new__(P.PaperTrader)
    tr.halted = False
    merged = []
    tr._merge_add = lambda *a, **k: merged.append(a) or None
    tr._turtle_unit_budget = lambda: 50_000
    tr._turtle_balance = lambda: 10_000_000
    tr._turtle_sector_skip = lambda *a, **k: None
    t = P.Trade("x", DAY, "000001", "가", "터틀 돌파", "s", None, None, None, "TURTLE", "open", qty=5, buy_price=10_000, stop=9_000)
    with HaltOff():
        tr._turtle_add(datetime(2026, 12, 7, 10, 0), t, 10_600.0, {"units": 1, "n": 500.0, "last": 10_000.0, "entry": 20})
    assert merged == [] and t.stop == 9_000                                # 단위 추가 없음, 손절선도 그대로


def test_real_on_signals_drops_retired():
    from kiwoom_trading.execution import real as R
    rt = R.RealTrader.__new__(R.RealTrader)
    rt.kinds = tuple(R.PLAYS)                                              # 일부러 모든 종류를 받게 해도

    class Boom:
        def execute(self, *a, **k):
            raise AssertionError("접은 매매만 왔는데 실전 매수 단계까지 감")
    rt.conn = Boom()
    rt.today = DAY
    with HaltOff():
        rt.on_signals(datetime(2026, 12, 7, 10, 0), [("000001", "가", "s", _sig("주도주 신고가")), ("000002", "나", "s", _sig("📕 상한가 풀림"))])


if __name__ == "__main__":
    import inspect
    n = 0
    for name, f in list(globals().items()):
        if name.startswith("test_") and inspect.isfunction(f):
            f()
            n += 1
            print("통과", name)
    print(f"모두 통과 {n}")
