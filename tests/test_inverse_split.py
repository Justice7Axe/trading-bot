"""하락장 인버스 두 무기 반씩 시험 (오프라인, 키움·텔레그램 안 부름) — python -m tests.test_inverse_split

5️⃣ 약세장 인버스(가상) · ✂️ 5·10선 교차 인버스 가상 장부."""
import os as _os
_os.environ.setdefault("VIRTUAL_HALT", "0")   # .env.local 의 ⏹ VIRTUAL_HALT=1(12-08) 이 시험 장부 매수를 막지 않게
import os
from datetime import date, datetime, time, timedelta

import duckdb
import pandas as pd

from kiwoom_trading.screener.market_data import Quote, RankItem
from kiwoom_trading.screener.market_regime import CHECKS
from kiwoom_trading.strategies.inverse_split import live as L

D0, D1, D2 = date(2026, 12, 4), date(2026, 12, 7), date(2026, 12, 8)


class Store:
    def __init__(self):
        self.conn = duckdb.connect()


# ------------------------------------------------------------ 10분봉 만들기
def starts(d):
    """하루 10분봉 시작 시각: 09:00 ~ 15:10 (38개) + 15:30 단일가."""
    return [datetime.combine(d, time(9, 0)) + timedelta(minutes=10 * k) for k in range(38)] + [datetime.combine(d, time(15, 30))]


def m1_day(d, closes):
    """10분봉 종가 목록 → 그 봉들을 이루는 가짜 KRX 1분봉 (봉마다 10개, 마지막 1분봉 종가 = 봉 종가). 15:30 봉은 1분봉 하나."""
    out = []
    for s, c in zip(starts(d), closes):
        n = 1 if s.time() == time(15, 30) else 10
        for k in range(n):
            out.append({"ts": s + timedelta(minutes=k), "close": c + (5 if k < n - 1 else 0)})   # 봉 중간 값은 달라도 종가만 씀
    return out


def kospi(gate_open: bool, n=70, last=D0):
    """전날(last)까지 코스피 일봉: 60일 동안 2,500, 전날 종가만 2,400(60일선 아래 → 열림) 또는 2,600(위 → 닫힘)."""
    days = [last - timedelta(days=n - 1 - k) for k in range(n)]
    vals = [2500.0] * (n - 1) + [2400.0 if gate_open else 2600.0]
    return list(zip(days, vals))


def cross_book(st, today, m1, gate=True):
    prev = max(d for d in m1 if d < today)                   # 전 거래일 = 1분봉이 있는 가장 최근 날
    return L.InverseCrossBook(st, None, today, notify=SENT.append, fetch_m1=lambda d: m1.get(d, []),
                              kospi_closes=lambda: kospi(gate, last=prev))


SENT: list = []


def ref_trades(series, gates, firsts):
    """연구 코드(research/inverse_review/regime.py run_g + review.py cross/under)를 pandas 로 그대로 옮긴 기준."""
    s = pd.Series(series)
    m5, m10 = s.rolling(5).mean(), s.rolling(10).mean()
    up = (m5 > m10) & (m5.shift(1) <= m10.shift(1))
    dn = (m5 < m10) & (m5.shift(1) >= m10.shift(1))
    pos, out = False, []
    for i in range(len(s)):
        if pos and (dn[i] or (firsts[i] and not gates[i])):
            out.append(("sell", i)); pos = False; continue
        if not pos and gates[i] and up[i]:
            out.append(("buy", i)); pos = True
    return out


# ------------------------------------------------------------ 순수 함수
def test_ten_min_bars():
    bars = [{"ts": datetime(2026, 12, 7, 9, m), "close": 100 + m} for m in range(0, 12)]
    bars += [{"ts": datetime(2026, 12, 7, 15, 19), "close": 7}, {"ts": datetime(2026, 12, 7, 15, 30), "close": 8},
             {"ts": datetime(2026, 12, 7, 15, 35), "close": 9}, {"ts": datetime(2026, 12, 7, 8, 59), "close": 1}]
    b = L.ten_min_bars(bars)
    assert [(s.strftime("%H:%M"), c) for s, c, _ in b] == [("09:00", 109), ("09:10", 111), ("15:10", 7), ("15:30", 8)], b
    assert L.bar_end(datetime(2026, 12, 7, 15, 30)) == datetime(2026, 12, 7, 15, 31)
    assert L.bar_end(datetime(2026, 12, 7, 9, 0)) == datetime(2026, 12, 7, 9, 10)


def test_cross_at_and_gate():
    flat = [1000.0] * 10
    assert L.cross_at(flat + [1010], 10) == "up"            # 직전 5=10(같음) → 이번 5>10 이면 위로 교차
    assert L.cross_at(flat + [990], 10) == "down"
    assert L.cross_at(flat + [1000], 10) is None
    assert L.cross_at(flat, 9) is None                       # 직전 봉 10봉 평균이 없으면 판정 안 함
    g = L.gate_open(kospi(True))
    assert g[0] is True and g[1] == 2400.0
    assert L.gate_open(kospi(False))[0] is False
    assert L.gate_open(kospi(True, n=59)) is None            # 60일 안 되면 판정 안 함


# ------------------------------------------------------------ ✂️ 교차 장부
def _wave(n, base=1000.0):
    """오르내리는 값 (교차가 여러 번 나게)."""
    import math
    return [round(base + 40 * math.sin(k / 3.0) + 3 * k % 7) for k in range(n)]


def test_cross_matches_research_rule():
    """이틀치(전날 이어 붙임) 결과가 연구 코드 규칙과 봉 단위로 같음 + 산 값·판 값 = 봉 종가, 비용 0.05%."""
    SENT.clear()
    st = Store()
    prev, today = _wave(39), _wave(39, base=1010.0)[::-1]
    m1 = {D0: m1_day(D0, prev), D1: m1_day(D1, today)}
    b = cross_book(st, D1, m1)
    b.tick(datetime(2026, 12, 7, 15, 45))                    # 늦게 켜져도 오늘 봉을 순서대로 처리
    got = st.conn.execute("SELECT buy_ts, buy_price, sell_ts, sell_price, qty, pnl FROM ledger_trades WHERE book = ? ORDER BY buy_ts",
                          [L.CROSS_BOOK]).fetchall()
    series = prev + today
    ref = ref_trades(series, [True] * len(series), [False] * len(series))
    ref = [(k, i) for k, i in ref if i >= 39]                # 오늘 봉만 (전날은 이어 붙이기용)
    if ref and ref[0][0] == "sell":
        ref = ref[1:]
    st_today = starts(D1)
    buys = [(L.bar_end(st_today[i - 39]), series[i]) for k, i in ref if k == "buy"]
    sells = [(L.bar_end(st_today[i - 39]), series[i]) for k, i in ref if k == "sell"]
    assert len(buys) >= 2, ref
    assert [(r[0], r[1]) for r in got] == buys, (got, buys)
    assert [(r[2], r[3]) for r in got if r[2] is not None] == sells
    q, bp, sp, pnl = got[0][4], got[0][1], got[0][3], got[0][5]
    assert q == int(L.HALF_CASH // bp)
    assert abs(pnl - (q * (sp - bp) - q * bp * 0.0005)) < 1e-6
    assert any("가상 매수" in s and "✂️ 5·10선 교차 인버스" in s for s in SENT)


def test_cross_restart_no_double():
    st = Store()
    prev, today = _wave(39), _wave(39, base=1010.0)[::-1]
    m1 = {D0: m1_day(D0, prev), D1: m1_day(D1, today)}
    b = cross_book(st, D1, m1)
    b.tick(datetime(2026, 12, 7, 12, 0, 20))
    n1 = st.conn.execute("SELECT count(*) FROM ledger_trades").fetchone()[0]
    b2 = cross_book(st, D1, m1)                              # 다시 켜짐 → 처리한 봉은 건너뜀
    b2.tick(datetime(2026, 12, 7, 12, 0, 40))
    assert st.conn.execute("SELECT count(*) FROM ledger_trades").fetchone()[0] == n1
    b2.tick(datetime(2026, 12, 7, 15, 45))
    one = Store()
    c = cross_book(one, D1, m1)
    c.tick(datetime(2026, 12, 7, 15, 45))
    q = "SELECT buy_ts, buy_price, sell_ts, sell_price FROM ledger_trades ORDER BY buy_ts"
    assert st.conn.execute(q).fetchall() == one.conn.execute(q).fetchall()   # 나눠 처리해도 한 번에 처리한 것과 같음


def test_cross_waits_for_bar_close():
    st = Store()
    prev = [1000.0] * 39
    today = [1010.0] * 39                                    # 09:00 봉에서 위로 교차
    m1 = {D0: m1_day(D0, prev), D1: m1_day(D1, today)}
    b = cross_book(st, D1, m1)
    b.tick(datetime(2026, 12, 7, 9, 10, 5))                  # 봉 끝 + 15초 전 → 아직 판정 안 함
    assert not b.open_trades()
    b.tick(datetime(2026, 12, 7, 9, 10, 20))
    t = b.open_trades()
    assert len(t) == 1 and t[0]["buy_price"] == 1010.0 and t[0]["buy_ts"] == datetime(2026, 12, 7, 9, 10)


def test_cross_stale_last_minute_retry():
    st = Store()
    prev, today = [1000.0] * 39, [1010.0] * 39
    m1 = {D0: m1_day(D0, prev), D1: [x for x in m1_day(D1, today) if x["ts"] < datetime(2026, 12, 7, 9, 9)]}   # 09:09 1분봉 아직 없음
    b = cross_book(st, D1, m1)
    b.tick(datetime(2026, 12, 7, 9, 10, 20))
    assert not b.open_trades()                               # 다음 확인에서 다시 받음
    m1[D1] = m1_day(D1, today)
    b.tick(datetime(2026, 12, 7, 9, 11, 20))
    assert len(b.open_trades()) == 1


def test_cross_middle_gap_retry_then_skip():
    """중간 봉 1분봉이 통째로 없으면 10분까지 기다렸다가, 끝내 없으면 빼고 이어 감 (연구 코드 dropna 와 같음)."""
    st = Store()
    prev, today = [1000.0] * 39, [1000.0] * 3 + [1010.0] * 36   # 09:30 봉에서 위로 교차
    full = m1_day(D1, today)
    gap = [x for x in full if not (datetime(2026, 12, 7, 9, 10) <= x["ts"] < datetime(2026, 12, 7, 9, 20))]   # 09:10 봉 없음
    m1 = {D0: m1_day(D0, prev), D1: gap}
    b = cross_book(st, D1, m1)
    b.tick(datetime(2026, 12, 7, 9, 10, 20))
    assert b.last_bar == datetime(2026, 12, 7, 9, 0)
    b.tick(datetime(2026, 12, 7, 9, 20, 20))                 # 09:10 봉이 비어 있음 → 기다림
    b.tick(datetime(2026, 12, 7, 9, 25, 0))
    assert b.last_bar == datetime(2026, 12, 7, 9, 0)
    b.tick(datetime(2026, 12, 7, 9, 30, 20))                 # 빈 봉 끝(09:20) + 10분 지나도 없음 → 빼고 09:20 봉 처리
    assert b.last_bar == datetime(2026, 12, 7, 9, 20) and not b.open_trades()
    b.tick(datetime(2026, 12, 7, 9, 40, 20))
    t = b.open_trades()
    assert len(t) == 1 and t[0]["buy_ts"] == datetime(2026, 12, 7, 9, 40) and t[0]["buy_price"] == 1010.0
    old = Store()                                            # 늦게 켜졌는데 옛 봉이 비어 있으면 기다리지 않고 바로 이어 감
    c = cross_book(old, D1, m1)
    c.tick(datetime(2026, 12, 7, 9, 40, 20))
    assert len(c.open_trades()) == 1


def test_notify_failure_keeps_record():
    def boom(text):
        raise RuntimeError("텔레그램 끊김")
    st = Store()
    m1 = {D0: m1_day(D0, [1000.0] * 39), D1: m1_day(D1, [1010.0] * 39)}
    b = L.InverseCrossBook(st, None, D1, notify=boom, fetch_m1=lambda d: m1.get(d, []), kospi_closes=lambda: kospi(True))
    b.tick(datetime(2026, 12, 7, 9, 10, 20))
    assert len(b.open_trades()) == 1 and b.last_bar == datetime(2026, 12, 7, 9, 0)
    st2 = Store()
    w = L.WeakInverseBook(st2, FakeMarket({L.CODE: 1000}), D1, FakeRegime(), notify=boom)
    w.tick(datetime(2026, 12, 7, 9, 11), _rank(1000))
    assert len(w.open_trades()) == 1


def test_gate_closed_first_bar_exit_and_no_buy():
    """보유 중 관문이 닫힌 날: 09:00 봉 종가에 정리, 그날은 위로 교차가 나도 안 삼. 15:30 봉 매수는 날 넘겨 들고 감."""
    st = Store()
    prev = [1000.0] * 38 + [1010.0]                          # 전날 15:30 단일가 봉에서 위로 교차 → 매수, 들고 넘어감
    m1 = {date(2026, 12, 3): m1_day(date(2026, 12, 3), [1000.0] * 39), D0: m1_day(D0, prev)}
    b0 = cross_book(st, D0, m1)
    b0.tick(datetime(2026, 12, 4, 15, 31, 20))
    held = b0.open_trades()
    assert len(held) == 1 and held[0]["buy_price"] == 1010.0 and held[0]["buy_ts"] == datetime(2026, 12, 4, 15, 31)
    today = [1020.0] + [990.0] * 5 + [1050.0] * 33           # 09:00 봉 1020 (교차 아님), 뒤에 다시 위로 교차
    m1[D1] = m1_day(D1, today)
    b1 = cross_book(st, D1, m1, gate=False)
    b1.tick(datetime(2026, 12, 7, 9, 10, 20))
    r = st.conn.execute("SELECT sell_ts, sell_price, reason FROM ledger_trades WHERE book = ?", [L.CROSS_BOOK]).fetchone()
    assert r[0] == datetime(2026, 12, 7, 9, 10) and r[1] == 1020.0 and "관문 닫힘" in r[2], r
    b1.tick(datetime(2026, 12, 7, 15, 45))
    assert not b1.open_trades()
    assert st.conn.execute("SELECT count(*) FROM ledger_trades").fetchone()[0] == 1


def test_gate_closed_no_holding_no_fetch():
    st = Store()
    calls = []
    b = L.InverseCrossBook(st, None, D1, fetch_m1=lambda d: calls.append(d) or [], kospi_closes=lambda: kospi(False))
    b.tick(datetime(2026, 12, 7, 9, 10, 20))
    assert calls == [] and not b.open_trades()


# ------------------------------------------------------------ 5️⃣ 약세장 인버스(가상)
class FakeRegime:
    def __init__(self, strong_up=False, strong_down=False, weak=True, judged=True):
        self.strong_up, self.strong_down, self.trend_weak = strong_up, strong_down, weak
        self.done = {CHECKS[0]} if judged else set()

    def trend_text(self):
        return "코스피 약세장 (52주 고점 대비 −40.0%)" if self.trend_weak else "코스피 상승 추세"


class FakeMarket:
    def __init__(self, px):
        self.px = px

    def quote(self, code, integrated=True):
        assert not integrated
        p = self.px[code]
        return Quote(code, "가짜", p, p, p, p, p, 0)


def _rank(px):
    return [RankItem(L.CODE, L.NAME, 1, 0.0, px, 1e11)]


def test_weak_buy_and_tp():
    from kiwoom_trading.common import halt
    os.environ[halt.ENV_FLAG] = "1"                          # ⏸ 멈춤 중에도 가상 매수
    halt._env_loaded = True
    try:
        SENT.clear()
        st, m = Store(), FakeMarket({L.CODE: 1000})
        b = L.WeakInverseBook(st, m, D1, FakeRegime(), notify=SENT.append)
        b.tick(datetime(2026, 12, 7, 9, 10), _rank(1000))    # 09:11 전 → 안 삼
        assert not b.open_trades()
        b.tick(datetime(2026, 12, 7, 9, 11), _rank(1000))
        t = b.open_trades()
        assert len(t) == 1 and t[0]["qty"] == 5000 and t[0]["buy_price"] == 1000
        assert "5️⃣ 약세장 인버스(가상)" in SENT[0]
        b.tick(datetime(2026, 12, 7, 9, 12), _rank(1000))    # 하루 한 번
        assert len(b.open_trades()) == 1
        b.tick(datetime(2026, 12, 7, 11, 0), _rank(1051))    # +5% 넘음 → 목표가 1,050 에 매도
        r = st.conn.execute("SELECT sell_price, reason, pnl FROM ledger_trades").fetchone()
        assert r[0] == 1050 and r[1] == "목표가" and abs(r[2] - (5000 * 50 - 5000 * 1000 * 0.0005)) < 1e-6
        b2 = L.WeakInverseBook(st, m, D1, FakeRegime(), notify=SENT.append)   # 다시 켜져도 그날 다시 안 삼
        b2.tick(datetime(2026, 12, 7, 9, 13), _rank(1000))
        assert st.conn.execute("SELECT count(*) FROM ledger_trades").fetchone()[0] == 1
    finally:
        os.environ.pop(halt.ENV_FLAG, None)


def test_weak_stop_and_next_day():
    st, m = Store(), FakeMarket({L.CODE: 1000})
    b = L.WeakInverseBook(st, m, D1, FakeRegime())
    b.tick(datetime(2026, 12, 7, 9, 11), _rank(1000))
    b.tick(datetime(2026, 12, 7, 10, 0), _rank(970))         # −3% → 손절
    assert st.conn.execute("SELECT reason, sell_price FROM ledger_trades").fetchone() == ("손절", 970)
    st2 = Store()
    b = L.WeakInverseBook(st2, m, D1, FakeRegime())
    b.tick(datetime(2026, 12, 7, 9, 11), _rank(1000))
    b.tick(datetime(2026, 12, 7, 15, 20), _rank(1020))       # 못 닿음 → 들고 넘어감
    assert b.open_trades()
    nb = L.WeakInverseBook(st2, m, D2, FakeRegime(weak=False))
    nb.tick(datetime(2026, 12, 8, 9, 0), _rank(1030))
    assert st2.conn.execute("SELECT reason, sell_price FROM ledger_trades").fetchone() == ("다음 날 09:00 매도", 1030)
    nb.tick(datetime(2026, 12, 8, 9, 11), _rank(1030))       # 다음 날이 상승 흐름 보통 날이면 안 삼
    assert st2.conn.execute("SELECT count(*) FROM ledger_trades").fetchone()[0] == 1


def test_weak_skips():
    for reg in (FakeRegime(strong_up=True), FakeRegime(strong_down=True), FakeRegime(weak=False), FakeRegime(judged=False)):
        st = Store()
        b = L.WeakInverseBook(st, FakeMarket({L.CODE: 1000}), D1, reg)
        for mm in range(11, 17):
            b.tick(datetime(2026, 12, 7, 9, mm), _rank(1000))
        assert not b.open_trades(), vars(reg)
    st = Store()                                             # 09:16 지나서 판정되면 안 삼
    reg = FakeRegime(judged=False)
    b = L.WeakInverseBook(st, FakeMarket({L.CODE: 1000}), D1, reg)
    b.tick(datetime(2026, 12, 7, 9, 15), _rank(1000))
    reg.done = {CHECKS[0]}
    b.tick(datetime(2026, 12, 7, 9, 17), _rank(1000))
    assert not b.open_trades()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("통과", name)
