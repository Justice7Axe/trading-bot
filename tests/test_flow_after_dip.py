"""🫳 수급 애프터 눌림 종배 시험 (오프라인, 키움·텔레그램 안 부름) — python -m tests.test_flow_after_dip"""
import os as _os
_os.environ.setdefault("VIRTUAL_HALT", "0")   # .env.local 의 ⏹ VIRTUAL_HALT=1(12-08) 이 시험 장부 매수를 막지 않게
import os
import tempfile
from datetime import date, datetime

import duckdb

from kiwoom_trading.common import halt
from kiwoom_trading.screener.market_data import Quote, RankItem
from kiwoom_trading.strategies.flow_after_dip import live as fd

DAY, NEXT = date(2026, 12, 7), date(2026, 12, 8)
PX = 10_000


class FakeMarket:
    """통합 대금 순위·시세만 흉내. after = 코드 → 통합(애프터) 가격, 없으면 정규장 종가 그대로."""

    def __init__(self, ranks, after=None, krx=None):
        self.ranks, self.after, self.krx = ranks, after or {}, krx or {}
        self.client = None

    def value_rank(self, pages=1, stex_tp="1"):
        assert stex_tp == "3"
        return self.ranks

    def quote(self, code, integrated=True):
        p = self.after.get(code, PX) if integrated else self.krx.get(code, PX)
        if p is None:
            return None
        return Quote(code, "가짜", p, p, p, p, PX, 0, None, None)


class Store:
    def __init__(self):
        self.conn = duckdb.connect()


def _daily_db(codes_days):
    path = os.path.join(tempfile.mkdtemp(), "d.duckdb")
    c = duckdb.connect(path)
    c.execute("CREATE TABLE daily_ohlcv (code VARCHAR, date DATE, value DOUBLE)")
    for code, n in codes_days.items():
        c.execute(f"INSERT INTO daily_ohlcv SELECT ?, DATE '2026-09-01' + i::INTEGER, 1e8 FROM range({n}) t(i)", [code])
    c.close()
    return path


def _rank(code, name, value, chg=0.05):
    return RankItem(code, name, 0, chg, PX, value)


def _setup(n_good=34, extra=()):
    """보통주 n_good 개(대금 큰 순 3000억, 2990억 …) + extra. 코드 10xx00."""
    ranks = [_rank(f"10{k:02d}00", f"좋은{k}", 3_000e8 - k * 10e8) for k in range(n_good)] + list(extra)
    stocks = [r.code for r in ranks]
    db = _daily_db({c: 30 for c in stocks})
    return ranks, stocks, db


# ------------------------------------------------------------ 후보 고르기
def test_universe_filter():
    extra = [_rank("005935", "삼성전자우", 9_000e8),               # 우선주 → 빠짐
             _rank("00088K", "한화3우B", 8_000e8),                # 우선주(K) → 빠짐
             _rank("33626L", "두산퓨얼셀2우B", 7_500e8),          # 우선주(L) → 빠짐
             _rank("440010", "어느스팩1호", 7_000e8),              # 스팩 → 빠짐
             _rank("069500", "KODEX 200", 6_500e8),               # ETF: 일봉 DB stocks 에 없음 → 빠짐
             _rank("777770", "새내기", 6_000e8),                   # 상장 20거래일 안 → 빠짐
             _rank("888880", "상한가", 5_000e8, chg=0.30),         # 30위 안이지만 상한가 마감 → why
             _rank("999990", "대금작음", 900e8)]                   # 1천억 미만
    ranks = extra + [_rank(f"10{k:02d}00", f"좋은{k}", 3_000e8 - k * 10e8) for k in range(40)]
    stocks = [r.code for r in ranks if r.code != "069500"]
    db = _daily_db({**{c: 30 for c in stocks}, "777770": 5})
    m = FakeMarket(ranks, krx={"888880": PX})
    b = fd.FlowAfterDipBook(Store(), m, DAY, stocks, db_path=db, flow_fetch=lambda: {})
    krx_top = [RankItem("888880", "상한가", 1, 0.30, PX, 5_000e8)]
    b.tick(datetime(2026, 12, 7, 15, 36), krx_top)
    assert set(b.cands) & {"005935", "00088K", "33626L", "440010", "069500", "777770", "999990"} == set()
    assert b.cands["888880"]["why"] == "상한가 마감"
    assert len(b.cands) == fd.TOP_N and b.cands["888880"]["rank"] == 1    # 상한가 1 + 보통주 29 = 30위까지
    assert "102900" not in b.cands                                         # 31위는 빠짐 (1천억↑이어도)


def test_dip_rule():
    assert fd.is_dip(10_000, 9_950)            # −0.5% 딱 → 삼
    assert not fd.is_dip(10_000, 9_960)        # −0.4% → 안 삼
    assert not fd.is_dip(10_000, None)         # 애프터 시세 없음
    assert fd.common_stock("005930", "삼성전자") and not fd.common_stock("005935", "삼성전자우") and not fd.common_stock("33626L", "두산퓨얼셀2우B")


# ------------------------------------------------------------ 판정·매수
def _run_day(store, m, stocks, db, flow, sent, now=datetime(2026, 12, 7, 19, 50)):
    b = fd.FlowAfterDipBook(store, m, DAY, stocks, notify=sent.append, db_path=db, flow_fetch=flow)
    b.tick(datetime(2026, 12, 7, 15, 36))
    b.tick(datetime(2026, 12, 7, 19, 49))                                   # 판정 전
    assert not b.judged
    b.tick(now)
    return b


def test_five_slots_flow_dip_and_halt_ignored():
    ranks, stocks, db = _setup(n_good=10)
    after = {f"10{k:02d}00": 9_900 for k in range(10)}                     # 전부 −1% 눌림
    after["100100"] = 10_050                                               # 애프터 더 오름 → 안 삼
    after["100300"] = None                                                 # NXT 안 함 → 안 삼
    m = FakeMarket(ranks, after=after)
    flow = {f"10{k:02d}00": (3e8, 1e8, PX) for k in range(10)}
    flow["100200"] = (-5e8, 1e8, PX)                                       # 외인+기관 −4억 → 안 삼
    old = halt.halted
    halt.halted = lambda: True                                             # ⏸ 멈춤 중에도 삼
    try:
        sent = []
        b = _run_day(Store(), m, stocks, db, lambda: flow, sent)
    finally:
        halt.halted = old
    held = b.open_trades()
    assert [t["code"] for t in held] == ["100000", "100400", "100500", "100600", "100700"]   # 대금 큰 순 5종목
    assert all(t["qty"] == int(fd.START_CASH / fd.SLOTS // 9_900) for t in held)            # ≈200만 정수 주
    assert len(sent) == 1
    msg = sent[0]
    assert fd.TAG in msg and "7종목 중 5종목 가상 매수" in msg and "찼거나" in msg and fd.SRC_FINAL in msg
    assert b.cands["100100"]["why"].startswith("애프터 +0.5%") and "NXT" in b.cands["100300"]["why"]
    assert "순매수 아님" in b.cands["100200"]["why"]
    b.tick(datetime(2026, 12, 7, 19, 55))                                  # 하루 한 번만 판정
    assert len(sent) == 1 and len(b.open_trades()) == 5


def test_skip_held_and_no_alert_without_signal():
    ranks, stocks, db = _setup(n_good=3)
    st = Store()
    m = FakeMarket(ranks, after={"100000": 9_900, "100100": 10_000, "100200": 10_000})
    led = fd.Ledger(st.conn, fd.BOOK, fd.TAG, date(2026, 12, 4), fd.START_CASH, fd.SLOTS, ignore_halt=True)
    led.buy(datetime(2026, 12, 4, 19, 50), "100000", "좋은0", 9_000, fd.Plan(next_day=True), quiet=True)   # 다음 날 팔지 못하고 남은 보유
    sent = []
    b = _run_day(st, m, stocks, db, lambda: {c: (1e8, 1e8, PX) for c in stocks}, sent)
    assert len(b.open_trades()) == 1 and "이미 보유" in sent[0]
    sent2 = []                                                              # 신호 없는 날: 알림 없음
    m2 = FakeMarket(ranks)
    _run_day(Store(), m2, stocks, db, lambda: {c: (1e8, 1e8, PX) for c in stocks}, sent2)
    assert sent2 == []


def test_provisional_fallback_when_final_not_today():
    ranks, stocks, db = _setup(n_good=2)
    st = Store()
    st.conn.execute("CREATE TABLE investor_intraday (ts TIMESTAMP, date DATE, investor VARCHAR, code VARCHAR, net_amount BIGINT)")
    st.conn.execute("INSERT INTO investor_intraday VALUES ('2026-12-07 13:10', '2026-12-07', 'foreign', '100000', -9e8)")
    st.conn.execute("INSERT INTO investor_intraday VALUES ('2026-12-07 14:16', '2026-12-07', 'foreign', '100000', 2e8)")   # 마지막 값만 씀
    st.conn.execute("INSERT INTO investor_intraday VALUES ('2026-12-07 14:16', '2026-12-07', 'foreign', '100001', -3e8)")
    m = FakeMarket(ranks, after={"100000": 9_900, "100100": 9_900})
    stale = lambda: {c: (1e8, 1e8, 12_345) for c in stocks}                # 현재가가 오늘 종가와 다름 = 어제 자료
    sent = []
    b = _run_day(st, m, stocks, db, stale, sent)
    assert [t["code"] for t in b.open_trades()] == ["100000"]
    assert fd.SRC_PROV in sent[0]


def test_next_day_0900_sell():
    ranks, stocks, db = _setup(n_good=1)
    st = Store()
    m = FakeMarket(ranks, after={"100000": 9_900})
    _run_day(st, m, stocks, db, lambda: {"100000": (1e8, 0, PX)}, [])
    m.krx["100000"] = 10_300                                               # 다음 날 09:00 KRX 가격
    sent = []
    nb = fd.FlowAfterDipBook(st, m, NEXT, stocks, notify=sent.append, db_path=db, flow_fetch=lambda: {})
    nb.tick(datetime(2026, 12, 8, 8, 59))
    assert nb.open_trades()                                                # 09:00 전엔 안 팖
    nb.tick(datetime(2026, 12, 8, 9, 0))
    assert not nb.open_trades()
    r = st.conn.execute("SELECT reason, sell_price, round(pnl) FROM ledger_trades WHERE book = ?", [fd.BOOK]).fetchone()
    qty = int(fd.START_CASH / fd.SLOTS // 9_900)
    assert r[0] == "다음 날 09:00 매도" and r[1] == 10_300
    assert abs(r[2] - (qty * (10_300 - 9_900) - qty * 9_900 * 0.0025)) <= 1, r     # 비용 0.25%
    assert "매도" in sent[0] and fd.TAG in sent[0]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("통과", name)
