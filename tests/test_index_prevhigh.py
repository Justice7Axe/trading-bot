"""🚪 지수 전일 고가 돌파 (strategies/index_prevhigh/live.py) 시나리오 시험 — 임시 폴더·임시 DB·가짜 키움 클라이언트·가짜 시세만 씀 (실주문·실서버 없음).

    .venv\\Scripts\\python.exe tests\\test_index_prevhigh.py
"""
import os
os.environ["TRADING_HALT"] = "1"            # ⏸ 국장 멈춤이 켜져 있어도 이 매매는 돎 (사용자 직접 지시 예외)
os.environ["KIWOOM_REAL_TRADING"] = "off"   # 전역 실전 중지여도 돎
import sys
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import duckdb

from kiwoom_trading.execution import real as R
from kiwoom_trading.strategies.index_prevhigh import live as L

D0, D1, D2 = date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9)
UP, DN = L.UP_CODE, L.DOWN_CODE


def at(d: date, hm: str, s: int = 0) -> datetime:
    h, m = map(int, hm.split(":"))
    return datetime(d.year, d.month, d.day, h, m, s)


def closes(up: bool, last_day: date = D0) -> list:
    """60일 코스피 종가 — 마지막 날만 평균 위(상승장) 또는 아래(하락장)."""
    out = [(last_day - timedelta(days=100 - i), 2_500.0) for i in range(59)]
    out.append((last_day, 2_600.0 if up else 2_400.0))
    return out


def bar(d, hm, h):
    return {"ts": at(d, hm), "open": h - 10, "high": h, "low": h - 20, "close": h - 5, "volume": 100}


# 전 거래일 1분봉: 08:40 시간외(무시) 50,000 · 정규장 최고 40,000 · 15:30 단일가 봉 40,100 · 16:00 시간외(무시) 45,000
BARS = {UP: [bar(D0, "08:40", 50_000), bar(D0, "09:00", 39_800), bar(D0, "11:00", 40_000), bar(D0, "15:30", 40_100), bar(D0, "16:00", 45_000)],
        DN: [bar(D0, "09:00", 4_950), bar(D0, "10:00", 5_000), bar(D0, "15:30", 4_990)]}


@dataclass
class Q:
    price: int
    base_price: int = 40_000
    volume: int = 1_000
    high: int = 0
    open: int = 0


class FakeMarket:
    def __init__(self):
        self.px = {UP: 39_900, DN: 4_900}
        self.hi = {UP: 0, DN: 0}
        self.op = {UP: 0, DN: 0}
        self.client = None

    def quote(self, code, integrated=False):
        assert code in (UP, DN) and integrated is False
        return Q(self.px[code], base_price=self.px[code], high=self.hi[code], open=self.op[code])


class FakeClient:
    def __init__(self, market, total=10_000_000, cash=10_000_000, hold=None):
        self.market = market
        self.allowed = set()
        self.orders, self.fills = [], {}
        self.total, self.cash_amt = total, cash
        self.hold = dict(hold or {})
        self.fill_mode = "full"
        self.fail_next = 0

    def total_eval(self):
        return self.total

    def cash(self):
        return self.cash_amt

    def holding_qty(self, code):
        return self.hold.get(code, 0)

    def limit_buy(self, code, qty, price, exchange="KRX"):
        assert code in self.allowed, f"허용 안 된 종목 {code}"
        if self.fail_next:
            self.fail_next -= 1
            raise RuntimeError("주문 거부: 가짜 오류")
        no = f"B{len(self.orders) + 1}"
        self.orders.append(("buy", code, qty, price, no))
        if self.fill_mode == "full":
            px = self.market.px[code]
            self.fills[no] = (qty, float(px))
            self.cash_amt -= qty * px
            self.hold[code] = self.hold.get(code, 0) + qty
        return no

    def market_order(self, side, code, qty):
        assert code in self.allowed, f"허용 안 된 종목 {code}"
        assert side == "sell"
        assert qty <= self.hold.get(code, 0), "계좌 보유보다 많이 팜"
        if self.fail_next:
            self.fail_next -= 1
            raise RuntimeError("주문 거부: 가짜 매도 오류")
        no = f"S{len(self.orders) + 1}"
        self.orders.append((side, code, qty, None, no))
        self.fills[no] = (qty, float(self.market.px[code]))
        self.hold[code] -= qty
        return no

    def fill_info(self, no, code):
        return self.fills.get(no, (0, None))

    def best_quote(self, code):
        return float(self.market.px[code] + 5), float(self.market.px[code])

    def cancel(self, *a, **k):
        return "C"

    def buys(self):
        return [o for o in self.orders if o[0] == "buy"]

    def sells(self):
        return [o for o in self.orders if o[0] == "sell"]


class Env:
    def __init__(self, up=True, total=10_000_000, cash=10_000_000, hold=None):
        self.dir = tempfile.mkdtemp()
        self.state = os.path.join(self.dir, "state.json")
        self.conn = duckdb.connect(os.path.join(self.dir, "s.duckdb"))
        self.market = FakeMarket()
        self.client = FakeClient(self.market, total, cash, hold)
        self.msgs = []
        self.paused = False
        self.switch = True
        self.up = up
        self.bars = dict(BARS)

    def runner(self, today, now, up=None):
        u = self.up if up is None else up
        last = {D1: D0, D2: D1}.get(today, D0)
        bars = {UP: [dict(b, ts=b["ts"].replace(year=last.year, month=last.month, day=last.day)) for b in self.bars[UP]],
                DN: [dict(b, ts=b["ts"].replace(year=last.year, month=last.month, day=last.day)) for b in self.bars[DN]]}
        return L.load_runner(today, self.market, self.conn, notify=self.msgs.append, client_factory=lambda: self.client,
                             now=now, state_path=self.state, switch_fn=lambda: self.switch,
                             kospi_fn=lambda: closes(u, last), bars_fn=lambda c, d: bars[c] if d == last else [],
                             pause_fn=lambda: self.paused)

    def rows(self):
        return self.conn.execute("SELECT id, kind, code, qty, status, fill_price, sell_price, pnl, reason, peak FROM real_trades ORDER BY id").fetchall()


def tick(r, now):
    r._last_tick = None
    r.tick(now)


# ------------------------------------------------------------ 순수 함수
def test_regime_and_prev_high():
    up = L.decide_regime(closes(True), D1)
    dn = L.decide_regime(closes(False), D1)
    assert up[0] is True and up[1] == D0
    assert dn[0] is False
    flat = [(D0 - timedelta(days=60 - i), 2_500.0) for i in range(60)]
    assert L.decide_regime(flat, D1)[0] is False          # 같으면 하락장
    assert L.decide_regime(closes(True)[:30], D1) is None   # 60일 안 됨
    assert L.decide_regime(closes(True, D0 - timedelta(days=20)), D1) is None   # 자료 낡음
    assert L.prev_high(BARS[UP]) == 40_100                  # 15:30 단일가 봉 포함, 08:40·16:00 시간외 뺌
    lv, trail = L.stop_level(10_000, 10_200)
    assert round(lv) == 9_800 and not trail
    lv, trail = L.stop_level(10_000, 10_300)
    assert round(lv) == 10_197 and trail
    lv, trail = L.stop_level(10_000, 10_500)
    assert round(lv) == 10_395 and trail


def test_up_regime_buys_kodex200_once_sized_100pct():
    e = Env(up=True)
    r = e.runner(D1, at(D1, "07:50"))
    assert r.code == UP and r.high == 40_100
    assert "상승장" in r.card_line() and "KODEX 200" in r.card_line()
    e.market.px[UP] = 40_100
    tick(r, at(D1, "09:00", 5))                    # 고가와 같으면 안 삼
    assert e.client.buys() == []
    e.market.px[UP] = 40_150
    tick(r, at(D1, "08:59", 50))                   # 09:00 전엔 안 삼
    assert e.client.buys() == []
    tick(r, at(D1, "09:01"))
    b = e.client.buys()
    assert len(b) == 1 and b[0][1] == UP
    limit = R.tick_up(40_150 * 1.01)
    assert b[0][3] == limit and b[0][2] == 10_000_000 // limit, b
    tick(r, at(D1, "09:01", 10))
    assert r.positions[UP]["status"] == "open" and r.positions[UP]["fill_price"] == 40_150
    rows = e.rows()
    assert rows[0][0] == "IPH-20261208-278530" and rows[0][1] == R.INDEX_PH_KIND and rows[0][4] == "open"
    # 인버스는 상승장이라 안 삼 (고가를 넘어도)
    e.market.px[DN] = 6_000
    tick(r, at(D1, "09:02"))
    assert len(e.client.buys()) == 1


def test_size_capped_by_cash_and_skip_under_one_share():
    e = Env(up=True, total=10_000_000, cash=1_000_000)
    r = e.runner(D1, at(D1, "07:50"))
    e.market.px[UP] = 40_150
    tick(r, at(D1, "09:01"))
    limit = R.tick_up(40_150 * 1.01)
    assert e.client.buys()[0][2] == 1_000_000 // limit
    e2 = Env(up=True, total=30_000, cash=30_000)       # 100% = 3만 원 < 1주
    r2 = e2.runner(D1, at(D1, "07:50"))
    e2.market.px[UP] = 40_150
    tick(r2, at(D1, "09:01"))
    tick(r2, at(D1, "09:05"))
    assert e2.client.buys() == [] and any("1주도 못 삼" in m for m in e2.msgs)
    assert sum("1주도 못 삼" in m for m in e2.msgs) == 1   # 한 번만 알림


def test_down_regime_inverse_hard_stop_then_no_rebuy():
    e = Env(up=False)
    r = e.runner(D1, at(D1, "07:50"))
    assert r.code == DN and r.high == 5_000
    e.market.px[DN] = 5_010
    tick(r, at(D1, "10:00"))
    tick(r, at(D1, "10:00", 10))
    p = r.positions[DN]
    assert p["status"] == "open" and p["fill_price"] == 5_010
    e.market.px[DN] = 4_920                        # −1.8% — 아직
    tick(r, at(D1, "10:05"))
    assert e.client.sells() == []
    e.market.px[DN] = 4_909                        # −2.0% 아래
    tick(r, at(D1, "10:06"))
    s = e.client.sells()
    assert len(s) == 1 and s[0][2] == p["fill_qty"]
    tick(r, at(D1, "10:06", 10))
    assert DN not in r.positions
    row = e.rows()[0]
    assert row[4] == "closed" and row[7] < 0 and "손절" in row[8]
    e.market.px[DN] = 5_100                        # 같은 날 또 넘어도 다시 안 삼
    tick(r, at(D1, "11:00"))
    assert len(e.client.buys()) == 1


def test_trailing_and_overnight_hold_with_peak_kept():
    e = Env(up=True)
    r = e.runner(D1, at(D1, "07:50"))
    e.market.px[UP] = 40_200
    tick(r, at(D1, "09:01"))
    tick(r, at(D1, "09:01", 10))
    fill = r.positions[UP]["fill_price"]
    e.market.px[UP] = int(fill * 1.025)             # +2.5% — 익절 없음, 트레일링 아직
    tick(r, at(D1, "10:00"))
    e.market.px[UP] = int(fill * 1.016)             # 고점 −0.9%, 트레일링 꺼짐이라 그대로
    tick(r, at(D1, "10:01"))
    assert e.client.sells() == []
    e.market.px[UP] = int(fill * 1.031)             # +3.1% → 트레일링 켜짐
    tick(r, at(D1, "11:00"))
    peak = r.positions[UP]["peak"]
    assert peak == int(fill * 1.031)
    e.market.px[UP] = int(peak * 0.995)             # 고점 −0.5% — 안 팜
    tick(r, at(D1, "11:01"))
    tick(r, at(D1, "15:25"))                        # 15:20 뒤엔 감시 안 함
    assert e.client.sells() == []
    # 다음 날: 강제 매도 없음, 최고가 이어짐 (상태 파일에서 다시 읽음)
    r2 = e.runner(D2, at(D2, "07:50"), up=False)    # 시장 판정이 하락장으로 바뀌어도 KODEX 200 은 계속 보유
    assert r2.has_position() and r2.positions[UP]["peak"] == peak
    e.market.px[UP] = int(peak * 0.995)
    tick(r2, at(D2, "09:00", 5))
    assert e.client.sells() == [], "다음 날 09:00 강제 매도 없음"
    e.market.px[UP] = int(peak * 0.989)             # 고점 −1.1% → 트레일링 매도
    tick(r2, at(D2, "09:30"))
    s = e.client.sells()
    assert len(s) == 1 and s[0][1] == UP
    tick(r2, at(D2, "09:30", 10))
    row = [x for x in e.rows() if x[2] == UP][0]
    assert row[4] == "closed" and row[7] > 0 and "트레일링" in row[8] and row[9] == peak


def test_next_day_open_below_stop_sells_immediately():
    e = Env(up=True)
    r = e.runner(D1, at(D1, "07:50"))
    e.market.px[UP] = 40_200
    tick(r, at(D1, "09:01"))
    tick(r, at(D1, "09:01", 10))
    r2 = e.runner(D2, at(D2, "07:50"))
    e.market.px[UP] = 39_000                        # 갭 하락으로 이미 −2% 아래
    tick(r2, at(D2, "08:59"))
    assert e.client.sells() == []
    tick(r2, at(D2, "09:00", 3))
    assert len(e.client.sells()) == 1


def test_next_day_high_raises_peak():
    e = Env(up=True)
    r = e.runner(D1, at(D1, "07:50"))
    e.market.px[UP] = 40_000 + 200
    tick(r, at(D1, "09:01"))
    tick(r, at(D1, "09:01", 10))
    fill = r.positions[UP]["fill_price"]
    r2 = e.runner(D2, at(D2, "07:50"))
    e.market.hi[UP] = int(fill * 1.05)              # 확인 사이에 +5% 고점을 쳤음
    e.market.px[UP] = int(fill * 1.035)             # 고점 −1.4% → 트레일링 매도
    tick(r2, at(D2, "10:00"))
    assert len(e.client.sells()) == 1


def test_other_etf_bought_while_holding_when_regime_flips():
    e = Env(up=True)
    r = e.runner(D1, at(D1, "07:50"))
    e.market.px[UP] = 40_200
    tick(r, at(D1, "09:01"))
    tick(r, at(D1, "09:01", 10))
    r2 = e.runner(D2, at(D2, "07:50"), up=False)
    e.market.px[UP] = 40_300
    e.market.px[DN] = 5_050
    tick(r2, at(D2, "09:05"))
    tick(r2, at(D2, "09:05", 10))
    b = e.client.buys()
    assert [x[1] for x in b] == [UP, DN]
    assert set(r2.positions) == {UP, DN}


def test_no_rebuy_same_etf_while_held_next_day():
    e = Env(up=True)
    r = e.runner(D1, at(D1, "07:50"))
    e.market.px[UP] = 40_200
    tick(r, at(D1, "09:01"))
    tick(r, at(D1, "09:01", 10))
    r2 = e.runner(D2, at(D2, "07:50"), up=True)     # 전일(D1) 고가 40,100 — 넘어도 들고 있으니 안 삼
    e.market.px[UP] = 40_500
    tick(r2, at(D2, "09:05"))
    assert len(e.client.buys()) == 1


def test_restart_with_sending_never_resends_and_settles_next_day():
    e = Env(up=True)
    r = e.runner(D1, at(D1, "07:50"))
    e.market.px[UP] = 40_200
    real_buy = e.client.limit_buy

    def crash(*a, **k):        # 주문은 나갔는데 응답 전에 꺼짐
        real_buy(*a, **k)
        raise KeyboardInterrupt
    e.client.limit_buy = crash
    try:
        r._tick(at(D1, "09:01"))
    except KeyboardInterrupt:
        pass
    e.client.limit_buy = real_buy
    assert r.positions[UP]["status"] == "sending"
    r2 = e.runner(D1, at(D1, "09:02"))               # 같은 날 재시작
    assert r2.positions[UP]["status"] == "unknown" and any("확인 필요" in m for m in e.msgs)
    tick(r2, at(D1, "09:03"))
    tick(r2, at(D1, "10:00"))
    assert len(e.client.buys()) == 1                 # 다시 안 보냄
    r3 = e.runner(D2, at(D2, "07:50"))
    bought = e.client.hold[UP]
    tick(r3, at(D2, "09:00", 5))
    s = e.client.sells()
    assert len(s) == 1 and s[0][2] == bought         # 계좌에 늘어난 수량만큼 정리


def test_retry_once_after_failure_then_give_up():
    e = Env(up=True)
    r = e.runner(D1, at(D1, "07:50"))
    e.market.px[UP] = 40_200
    e.client.fail_next = 2
    tick(r, at(D1, "09:01"))
    assert r.positions[UP]["status"] == "retry"
    tick(r, at(D1, "09:01", 30))                     # 1분 전엔 다시 안 함
    assert e.client.fail_next == 1
    tick(r, at(D1, "09:02", 5))
    assert UP not in r.positions and e.client.fail_next == 0
    tick(r, at(D1, "09:10"))
    assert e.client.buys() == []
    assert any("다시 주문" in m for m in e.msgs) and any("안 삼" in m for m in e.msgs)


def test_unfilled_cancel_then_retry_fills():
    e = Env(up=True)
    r = e.runner(D1, at(D1, "07:50"))
    e.market.px[UP] = 40_200
    e.client.fill_mode = "none"
    tick(r, at(D1, "09:01"))
    tick(r, at(D1, "09:02"))
    assert r.positions[UP]["status"] == "ordered"
    tick(r, at(D1, "09:03", 1))                      # 2분 지나 취소 → 다시 시도 대기
    assert r.positions[UP]["status"] == "retry"
    e.client.fill_mode = "full"
    tick(r, at(D1, "09:04", 5))
    tick(r, at(D1, "09:04", 15))
    assert len(e.client.buys()) == 2 and r.positions[UP]["status"] == "open"
    assert r.positions[UP]["tid"].endswith("b")


def test_pause_and_kill_switch_block_buys_but_exits_continue():
    e = Env(up=True)
    e.paused = True
    r = e.runner(D1, at(D1, "07:50"))
    e.market.px[UP] = 40_200
    tick(r, at(D1, "09:01"))
    tick(r, at(D1, "09:02"))
    assert e.client.buys() == [] and sum("실전 쉼" in m for m in e.msgs) == 1
    e.paused = False                                 # '실전 재개' 뒤 아직 고가 위면 삼
    tick(r, at(D1, "09:03"))
    tick(r, at(D1, "09:03", 10))
    assert len(e.client.buys()) == 1
    e.switch = False                                 # 스위치 꺼도 손절은 계속
    e.paused = True
    e.market.px[UP] = 39_000
    tick(r, at(D1, "09:30"))
    assert len(e.client.sells()) == 1


def test_switch_off_without_position_not_loaded():
    e = Env(up=True)
    e.switch = False
    made = []
    r = L.load_runner(D1, e.market, e.conn, client_factory=lambda: made.append(1) or e.client, state_path=e.state,
                      switch_fn=lambda: False, kospi_fn=lambda: closes(True), bars_fn=lambda c, d: BARS[c])
    assert r is None and made == []


def test_sell_never_exceeds_bought_or_account():
    e = Env(up=True, hold={UP: 7})                    # 사용자가 따로 들고 있던 7주
    r = e.runner(D1, at(D1, "07:50"))
    e.market.px[UP] = 40_200
    tick(r, at(D1, "09:01"))
    tick(r, at(D1, "09:01", 10))
    bought = r.positions[UP]["fill_qty"]
    e.client.hold[UP] -= 5                            # 사용자가 5주 팔았음
    e.market.px[UP] = 39_000
    tick(r, at(D1, "09:30"))
    s = e.client.sells()
    assert s[0][2] == bought - 5                     # 팔 수량 = 계좌 보유 − 매수 전 보유 (이 매매가 산 수량보다 많지 않음)
    assert e.client.hold[UP] == 7                    # 매수 전 보유 7주는 건드리지 않음


def test_only_allowed_codes_and_real_trader_excludes_kind():
    e = Env(up=True)
    r = e.runner(D1, at(D1, "07:50"))
    assert e.client.allowed == {UP, DN}
    try:
        r._order(at(D1, "09:01"), "005930", 70_000, "시험")
    except Exception:
        pass
    assert e.client.buys() == []
    e.market.px[UP] = 40_200
    tick(r, at(D1, "09:01"))
    tick(r, at(D1, "09:01", 10))

    class Store:
        conn = e.conn
    t = R.RealTrader.__new__(R.RealTrader)
    t.conn = e.conn
    assert t.actives() == []                           # RealTrader 는 이 kind 를 관리 안 함
    assert R.INDEX_PH_KIND in R.REAL_OFF and R.INDEX_PH_KIND in R.SELF_MANAGED_KINDS
    e.conn.execute("UPDATE real_trades SET status = 'closed', pnl = -1000, sell_ts = ?", [at(D1, "10:00")])
    for i in range(6):
        e.conn.execute("INSERT INTO real_trades (id, date, code, kind, status, pnl, sell_ts) VALUES (?, ?, ?, ?, 'closed', -1, ?)",
                       [f"x{i}", D1, UP, R.INDEX_PH_KIND, at(D1, "10:00") + timedelta(minutes=i)])
    assert R.auto_stop_reason(e.conn, D1) is None      # 자동 멈춤 셈에서도 뺌
    assert R._cost(UP) == 0.0005


def test_setup_failure_retries_and_notifies_once():
    e = Env(up=True)
    calls = []
    r = L.load_runner(D1, e.market, e.conn, notify=e.msgs.append, client_factory=lambda: e.client, state_path=e.state,
                      switch_fn=lambda: True, kospi_fn=lambda: calls.append(1) or [], bars_fn=lambda c, d: [], now=at(D1, "07:50"))
    tick(r, at(D1, "09:01"))
    tick(r, at(D1, "09:01", 30))                     # 60초 안엔 다시 안 읽음
    tick(r, at(D1, "09:02", 5))
    assert len(calls) == 3 and sum("못 읽음" in m for m in e.msgs) == 1
    assert e.client.buys() == []


def test_missing_kospi_day_blocks_until_fixed():
    """12-08 오류 재현: 코스피 자료가 12-04 까지만(12-07 빠짐)인데 12-07 KODEX 1분봉은 있음 → 판정 안 하고 안 삼, 자료가 채워지면 12-07 고가로 삼."""
    e = Env(up=False)
    fri = date(2026, 12, 4)
    kospi = {"c": closes(False, fri)}
    dn07 = [dict(b, ts=b["ts"].replace(day=7)) for b in BARS[DN]]
    dn04 = [bar(fri, "10:00", 4_700)]
    bars = {(DN, D0): dn07, (DN, fri): dn04}
    r = L.load_runner(D1, e.market, e.conn, notify=e.msgs.append, client_factory=lambda: e.client, now=at(D1, "07:50"),
                      state_path=e.state, switch_fn=lambda: True, kospi_fn=lambda: kospi["c"],
                      bars_fn=lambda c, d: bars.get((c, d), []), pause_fn=lambda: False)
    assert r.high is None                          # 12-04 고가(4,700)로 잡지 않음
    e.market.px[DN] = 4_800
    tick(r, at(D1, "09:01"))
    assert e.client.buys() == []
    assert any("빠짐" in m for m in e.msgs)
    kospi["c"] = closes(False, D0)                 # 자료가 채워짐
    r._setup_try = None
    tick(r, at(D1, "09:02"))
    assert r.high == 5_000 and e.client.buys() == []   # 12-07 고가 5,000 — 4,800 이라 안 삼
    e.market.px[DN] = 5_010
    tick(r, at(D1, "09:03"))
    assert len(e.client.buys()) == 1


def test_gap_fail_sells_and_reverses_to_opposite_once():
    """① 갭 돌파 실패 (12-08 사용자): 인버스 시가가 전일 고가 위 → 삼 → 09:30 전 고가 아래로 → 팔고 KODEX 200 삼, 하루 한 번."""
    e = Env(up=False, cash=100_000_000)
    r = e.runner(D1, at(D1, "07:50"))
    assert r.code == DN and r.high == 5_000
    e.market.op[DN] = e.market.px[DN] = 5_100
    tick(r, at(D1, "09:00", 5))
    tick(r, at(D1, "09:00", 15))
    assert r.positions[DN]["status"] == "open"
    e.market.px[DN] = 4_990                     # 전일 고가 아래로
    tick(r, at(D1, "09:05"))
    assert [s[1] for s in e.client.sells()] == [DN]
    assert any("갭 돌파 실패" in m for m in e.msgs)
    tick(r, at(D1, "09:05", 10))                # 매도 체결 정리
    tick(r, at(D1, "09:05", 20))                # 반대 매수
    b = e.client.buys()
    assert [x[1] for x in b] == [DN, UP], b
    e.market.px[DN] = 5_200                     # 다시 고가 위로 가도 인버스는 안 삼
    e.market.px[UP] = 39_000                    # (KODEX 200 −2% 손절선 위)
    tick(r, at(D1, "09:20"))
    tick(r, at(D1, "09:40"))
    assert len(e.client.buys()) == 2


def test_no_reverse_without_gap_or_after_0930():
    e = Env(up=False, cash=100_000_000)
    r = e.runner(D1, at(D1, "07:50"))
    e.market.op[DN], e.market.px[DN] = 4_980, 4_980   # 시가는 고가 아래 = 갭 아님
    tick(r, at(D1, "09:00", 5))
    e.market.px[DN] = 5_050
    tick(r, at(D1, "09:10"))
    tick(r, at(D1, "09:10", 10))
    e.market.px[DN] = 4_990
    tick(r, at(D1, "09:15"))
    assert e.client.sells() == [] and [x[1] for x in e.client.buys()] == [DN]
    e2 = Env(up=False, cash=100_000_000)
    r2 = e2.runner(D1, at(D1, "07:50"))
    e2.market.op[DN] = e2.market.px[DN] = 5_100
    tick(r2, at(D1, "09:00", 5))
    tick(r2, at(D1, "09:00", 15))
    e2.market.px[DN] = 4_995                    # 09:30 뒤 되돌림은 ① 아님 (손절선 4,998 아래라 손절만)
    tick(r2, at(D1, "09:31"))
    tick(r2, at(D1, "09:31", 10))
    tick(r2, at(D1, "09:32"))
    assert [x[1] for x in e2.client.buys()] == [DN]


if __name__ == "__main__":
    fails = 0
    for k, f in list(globals().items()):
        if k.startswith("test_") and callable(f):
            try:
                f()
                print("ok  ", k)
            except Exception:
                fails += 1
                import traceback
                traceback.print_exc()
                print("FAIL", k)
    print("실패", fails)
    sys.exit(1 if fails else 0)
