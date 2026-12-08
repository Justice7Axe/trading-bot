"""🌙 애프터 꾸준 상승 시험 — python -m tests.test_after_grind"""
import os as _os
_os.environ.setdefault("VIRTUAL_HALT", "0")   # .env.local 의 ⏹ VIRTUAL_HALT=1(12-08) 이 시험 장부 매수를 막지 않게
import os
import tempfile
from datetime import date, datetime, time

import duckdb

from kiwoom_trading.screener.market_data import Quote, RankItem
from kiwoom_trading.strategies.after_grind import live as ag

DAY = date(2026, 12, 1)
MH = os.path.join(os.path.dirname(__file__), "..", "data", "minute_history.duckdb")


def _samples(code, day=DAY):
    """그날 15:40~19:55 1분봉 종가 (스캐너가 매분 통합 시세를 적는 것과 같음)."""
    c = duckdb.connect(MH, read_only=True)
    rows = c.execute("""SELECT ts, close FROM minute_ohlcv WHERE code = ? AND exchange = 'AL' AND ts >= ? AND ts < ?
                        ORDER BY ts""", [code, datetime.combine(day, time(15, 40)), datetime.combine(day, time(19, 56))]).fetchall()
    c.close()
    return [(t.time(), float(p)) for t, p in rows]


def test_judge_vinatech_1201_passes():
    if not os.path.exists(MH):
        return
    ok, desc = ag.judge(118_100, _samples("126340"))
    assert ok, desc


def test_judge_rejects():
    flat = [(time(15, 40 + i // 60, i % 60) if False else time(16 + i // 60, i % 60), 100.0) for i in range(230)]
    assert not ag.judge(100.0, flat)[0]                                     # 애프터 안 오름
    drop = [(time(16, 0), 97.0)] + [(time(18 + i // 60, i % 60), 101.0 + i * 0.01) for i in range(116)]
    assert not ag.judge(100.0, drop)[0]                                     # 18시 전 −3% 밀림
    jump = [(time(18, i), 100.0) for i in range(60)] + [(time(19, i), 100.0 if i < 55 else 110.0) for i in range(56)]
    assert not ag.judge(100.0, jump)[0]                                     # 마지막에 한 번 뛴 것 (꾸준하지 않음)
    grind = [(time(18, i), 100.0 + i * 0.01) for i in range(60)] + [(time(19, i), 100.6 + i * 0.03) for i in range(56)]
    assert ag.judge(100.0, grind)[0]                                        # 꾸준히 조금씩


class FakeMarket:
    def __init__(self, path):
        self.path, self.k = path, 0

    def value_rank(self, pages=1, stex_tp="1"):
        return [RankItem("111111", "가짜", 1, 0.12, 10_000, 1_000e8), RankItem("222222", "대금적음", 2, 0.12, 10_000, 100e8)]

    def quote(self, code, integrated=True):
        p = self.path[min(self.k, len(self.path) - 1)]
        return Quote(code, "가짜", p, p, p, p, p, 0, None, None)


class Store:
    def __init__(self):
        self.conn = duckdb.connect()


def test_book_buys_at_1955_and_sells_next_day():
    tmp = tempfile.mkdtemp()
    reg, dly = os.path.join(tmp, "r.duckdb"), os.path.join(tmp, "d.duckdb")
    c = duckdb.connect(reg)
    c.execute("CREATE TABLE daily_regular (code VARCHAR, date DATE, value DOUBLE)")
    c.execute("INSERT INTO daily_regular VALUES ('111111', '2026-11-30', 200e8)")
    c.close()
    c = duckdb.connect(dly)
    c.execute("CREATE TABLE daily_ohlcv (code VARCHAR, date DATE, value DOUBLE)")
    c.execute("INSERT INTO daily_ohlcv SELECT '111111', DATE '2026-10-01' + i::INTEGER, 1e8 FROM range(30) t(i)")
    c.close()
    ag.REGULAR_DB = reg
    store = Store()
    path = [10_000 + (0 if i < 140 else (i - 140) * 4) for i in range(260)]   # 15:40~18:00 그대로, 그 뒤 꾸준히 오름
    m = FakeMarket(path)
    sent = []
    b = ag.AfterGrindBook(store, m, DAY, ["111111", "222222"], notify=sent.append, db_path=dly)
    b.tick(datetime(2026, 12, 1, 15, 36))
    assert list(b.cands) == ["111111"]
    for i in range(256):                                    # 15:40 ~ 19:55
        m.k = i
        mins = 15 * 60 + 40 + i
        b.tick(datetime(2026, 12, 1, mins // 60, mins % 60))
    assert len(b.open_trades()) == 1 and sent and "1종목 가상 매수" in sent[-1]
    m.path.append(11_000)                                  # 다음 날 09:00 가격
    m.k = len(m.path) - 1
    nb = ag.AfterGrindBook(store, m, date(2026, 12, 2), ["111111"], notify=sent.append, db_path=dly)
    nb.tick(datetime(2026, 12, 2, 9, 0))
    assert not nb.open_trades()
    r = store.conn.execute("SELECT reason, pnl > 0 FROM ledger_trades WHERE book = ?", [ag.BOOK]).fetchone()
    assert r == ("다음 날 09:00 매도", True)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("통과", name)
