"""🔗 미국 짝 종가배팅 시험 — python -m tests.test_us_couple"""
import os as _os
_os.environ.setdefault("VIRTUAL_HALT", "0")   # .env.local 의 ⏹ VIRTUAL_HALT=1(12-08) 이 시험 장부 매수를 막지 않게
import os
import tempfile
from datetime import date, datetime

import duckdb

from kiwoom_trading.common import us_kr_pairs as P
from kiwoom_trading.screener.market_data import Quote, RankItem
from kiwoom_trading.strategies.us_couple import live as uc


def test_triggered_needs_excess_over_nasdaq():
    mv = {"BEUSDT": 0.22, "NVDAUSDT": 0.06, "MUUSDT": 0.03, P.INDEX: 0.04}
    assert uc.triggered(mv) == {"BEUSDT": 0.22}            # NVDA +6% 는 나스닥 +4% 대비 +2%p 라 안 걸림


class FakeMarket:
    def __init__(self):
        self.px = 118_000

    def quote(self, code, integrated=True):
        p = self.px
        return Quote(code, "가짜", p, p, p, p, p, 0, None, None)


class Store:
    def __init__(self):
        self.conn = duckdb.connect()


def test_book_flow():
    tmp = tempfile.mkdtemp()
    P.DB = os.path.join(tmp, "p.duckdb")
    c = P.connect()
    c.execute("INSERT INTO pairs VALUES ('BEUSDT', '126340', '비나텍', '', 0.54, 1.0, 120, 0.86, '데이터', '', '후보', now())")
    c.execute("INSERT INTO pairs VALUES ('BEUSDT', '336260', '두산퓨얼셀', '', 0.57, 1.0, 120, 0.88, '데이터', '', '후보', now())")
    c.close()
    uc.us_moves = lambda syms, prev, now: {"BEUSDT": 0.22, P.INDEX: 0.01}
    sent = []
    m = FakeMarket()
    st = Store()
    b = uc.UsCoupleBook(st, m, date(2026, 12, 1), date(2026, 11, 30), notify=sent.append)
    b._card = lambda now: setattr(b, "carded", True)        # 뉴스 받기(네트워크) 건너뜀
    b.tick(datetime(2026, 12, 1, 8, 0))
    assert b.trig == {"BEUSDT": 0.22}
    top = [RankItem("126340", "비나텍", 5, 0.241, 118_100, 1762e8), RankItem("336260", "두산퓨얼셀", 9, -0.01, 50_000, 900e8)]
    b.tick(datetime(2026, 12, 1, 15, 36), top)
    assert b.cands["126340"]["why"] is None and "상승 마감 아님" in b.cands["336260"]["why"]
    b.tick(datetime(2026, 12, 1, 15, 40), top)                # 애프터 118,000 < 종가 118,100 → 안 삼
    assert not b.open_trades()
    m.px = 118_500
    b.tick(datetime(2026, 12, 1, 15, 41), top)
    assert len(b.open_trades()) == 1
    b.tick(datetime(2026, 12, 1, 18, 0), top)
    assert "1종목 가상 매수" in sent[-1] and "두산퓨얼셀" in sent[-1]
    m.px = 128_000
    nb = uc.UsCoupleBook(st, m, date(2026, 12, 2), date(2026, 12, 1), notify=sent.append)
    nb.tick(datetime(2026, 12, 2, 9, 0))
    r = st.conn.execute("SELECT reason, pnl > 0 FROM ledger_trades WHERE book = ?", [uc.BOOK]).fetchone()
    assert r == ("다음 날 09:00 매도", True)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("통과", name)
