"""↩️ 10분 반대 걸기 가상 장부 시험 (오프라인, 키움·텔레그램 안 부름) — python -m tests.test_open_fade"""
import os as _os
_os.environ.setdefault("VIRTUAL_HALT", "0")   # .env.local 의 ⏹ VIRTUAL_HALT=1(12-08) 이 시험 장부 매수를 막지 않게
from datetime import date, datetime, time, timedelta

import duckdb

from kiwoom_trading.common import halt
from kiwoom_trading.strategies.open_fade import live as L

D1, D2 = date(2026, 12, 8), date(2026, 12, 9)


class Store:
    def __init__(self):
        self.conn = duckdb.connect()


def day_bars(d, open_, c909, o910, close, upto=time(15, 30)):
    """가짜 KRX 1분봉: 09:00 시가 open_, 09:09 종가 c909, 09:10 시가 o910, 15:30 단일가 종가 close. upto 까지만."""
    out = []
    t = datetime.combine(d, time(9, 0))
    end = datetime.combine(d, time(15, 19))
    while t <= end:
        tm = t.time()
        o = open_ if tm == time(9, 0) else (o910 if tm == time(9, 10) else 100.0)
        c = c909 if tm == time(9, 9) else 100.0
        out.append({"ts": t, "open": o, "close": c})
        t += timedelta(minutes=1)
    out.append({"ts": datetime.combine(d, time(15, 30)), "open": close, "close": close})
    return [b for b in out if b["ts"].time() <= upto]


def make(st, data, today=D1, sent=None):
    """data = {(code, day): bars}"""
    return L.OpenFadeBook(st, None, today, notify=(sent.append if sent is not None else None),
                          fetch_m1=lambda code, d: data.get((code, d), []))


def at(d, h, m, s=0):
    return datetime(d.year, d.month, d.day, h, m, s)


def run_day(book, d, start=(9, 10, 20), end=(15, 45)):
    t = at(d, *start)
    while t <= at(d, *end):
        book.tick(t)
        t += timedelta(minutes=1)


def closed(st):
    return st.conn.execute("SELECT code, buy_ts, buy_price, qty, sell_ts, sell_price, pnl FROM ledger_trades WHERE book = ? AND status = 'closed'",
                           [L.BOOK]).fetchall()


def test_up_buys_inverse_and_sells_at_close():
    st, sent = Store(), []
    data = {(L.KODEX200, D1): day_bars(D1, 30000, 30200, 30210, 30300),        # +0.67% → 인버스
            (L.INVERSE, D1): day_bars(D1, 5000, 4980, 4975, 4950)}
    b = make(st, data, sent=sent)
    run_day(b, D1)
    rows = closed(st)
    assert len(rows) == 1, rows
    code, buy_ts, buy, qty, sell_ts, sell, pnl = rows[0]
    assert code == L.INVERSE and buy == 4975 and buy_ts == at(D1, 9, 10)
    assert qty == int(L.START_CASH // 4975)
    assert sell == 4950 and sell_ts == at(D1, 15, 30)
    assert abs(pnl - (qty * (4950 - 4975) - qty * 4975 * 0.0005)) < 1e-6
    assert any("가상 매수" in m and "↩️ 10분 반대 걸기" in m for m in sent)
    assert any("매도" in m and "↩️ 10분 반대 걸기" in m for m in sent)


def test_down_buys_kodex200():
    st = Store()
    data = {(L.KODEX200, D1): day_bars(D1, 30000, 29800, 29790, 30100)}         # −0.67% → KODEX 200
    b = make(st, data)
    run_day(b, D1)
    rows = closed(st)
    assert len(rows) == 1 and rows[0][0] == L.KODEX200 and rows[0][2] == 29790 and rows[0][5] == 30100, rows
    assert rows[0][6] > 0


def test_band_no_trade():
    st = Store()
    data = {(L.KODEX200, D1): day_bars(D1, 30000, 30140, 30150, 30300),         # +0.47% → 안 삼
            (L.INVERSE, D1): day_bars(D1, 5000, 4990, 4990, 4950)}
    b = make(st, data)
    run_day(b, D1)
    assert not closed(st) and not b.open_trades()
    assert b.ledger.reported()
    b2 = make(st, data)                                      # 다시 켜져도 다시 판정 안 함
    assert b2.done


def test_exact_band_edge_buys():
    assert L.pick(0.005) == (L.INVERSE, L.INVERSE_NAME)
    assert L.pick(-0.005) == (L.KODEX200, L.KODEX200_NAME)
    assert L.pick(0.0049) is None


def test_late_check_uses_0910_open():
    st, sent = Store(), []
    data = {(L.KODEX200, D1): day_bars(D1, 30000, 30200, 30210, 30300),
            (L.INVERSE, D1): day_bars(D1, 5000, 4980, 4975, 4950)}
    b = make(st, data, sent=sent)
    b.tick(at(D1, 9, 17))                                    # 09:17 에 처음 봄 → 09:10 봉 시가로 삼
    t = b.open_trades()
    assert len(t) == 1 and t[0]["buy_price"] == 4975 and t[0]["buy_ts"] == at(D1, 9, 10)
    assert "늦게 처리" in sent[0]


def test_after_0920_skips():
    st = Store()
    data = {(L.KODEX200, D1): day_bars(D1, 30000, 30200, 30210, 30300),
            (L.INVERSE, D1): day_bars(D1, 5000, 4980, 4975, 4950)}
    b = make(st, data)
    b.tick(at(D1, 9, 25))
    run_day(b, D1, start=(9, 26))
    assert not b.open_trades() and not closed(st)
    assert b.ledger.reported()


def test_waits_for_bars_before_judging():
    st = Store()
    data = {(L.KODEX200, D1): day_bars(D1, 30000, 30200, 30210, 30300, upto=time(9, 8)),
            (L.INVERSE, D1): day_bars(D1, 5000, 4980, 4975, 4950)}
    b = make(st, data)
    b.tick(at(D1, 9, 5))                                     # 판정 전 시각
    b.tick(at(D1, 9, 10, 20))                                # 09:09 봉이 아직 없음 → 다음에 다시
    assert not b.done and not b.open_trades()
    data[(L.KODEX200, D1)] = day_bars(D1, 30000, 30200, 30210, 30300)
    b.tick(at(D1, 9, 11, 20))
    assert len(b.open_trades()) == 1


def test_exit_waits_for_close_bar_and_carries_late():
    st = Store()
    data = {(L.KODEX200, D1): day_bars(D1, 30000, 29800, 29790, 30100),
            (L.KODEX200, D2): day_bars(D2, 30000, 30000, 30000, 30000)}
    b = make(st, data)
    run_day(b, D1, end=(15, 20))                            # 마감 전 스캐너 꺼짐
    assert len(b.open_trades()) == 1
    b2 = make(st, data, today=D2)                           # 다음 날 켜짐 → 전날 15:30 종가로 정리
    b2.tick(at(D2, 8, 0))
    rows = closed(st)
    assert len(rows) == 1 and rows[0][5] == 30100 and rows[0][4] == at(D1, 15, 30), rows


def test_runs_during_halt():
    old = halt.halted
    halt.halted = lambda: True
    try:
        st = Store()
        data = {(L.KODEX200, D1): day_bars(D1, 30000, 29800, 29790, 30100)}
        b = make(st, data)
        run_day(b, D1)
        assert len(closed(st)) == 1
    finally:
        halt.halted = old


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("통과", name)
