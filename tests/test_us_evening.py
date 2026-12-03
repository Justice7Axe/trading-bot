"""🇺🇸 저녁 미국 카드 시험 (네트워크 없음) — python -m tests.test_us_evening"""
import time as _t
from datetime import date, datetime, time

import duckdb

from kiwoom_trading.common import us_evening as E
from kiwoom_trading.common.config import KST
from kiwoom_trading.screener.market_data import Quote, RankItem


def test_us_close_and_card_times_follow_dst():
    # 겨울(EST): 미국 마감 = 06:00 KST, 프리마켓 18:00 → 카드 18:05
    assert E.last_us_close(datetime(2026, 12, 3, 21, 20, tzinfo=KST)).astimezone(KST) == datetime(2026, 12, 3, 6, 0, tzinfo=KST)
    assert dict(E.card_times(date(2026, 12, 3)))[E.SLOT_PRE] == time(18, 5)
    # 여름(EDT): 05:00 KST, 프리마켓 17:00 → 카드 17:05
    assert E.last_us_close(datetime(2026, 7, 15, 18, 0, tzinfo=KST)).astimezone(KST) == datetime(2026, 7, 15, 5, 0, tzinfo=KST)
    assert dict(E.card_times(date(2026, 7, 15)))[E.SLOT_PRE] == time(17, 5)
    # 월요일 저녁 → 금요일 마감 (주말 건너뜀)
    assert E.last_us_close(datetime(2026, 12, 7, 18, 5, tzinfo=KST)).astimezone(KST) == datetime(2026, 12, 5, 6, 0, tzinfo=KST)


def test_due_slot():
    d = date(2026, 12, 3)
    assert E.due_slot(d, time(18, 4), set()) is None
    assert E.due_slot(d, time(18, 5), set()) == E.SLOT_PRE
    assert E.due_slot(d, time(18, 30), {E.SLOT_PRE}) is None
    assert E.due_slot(d, time(19, 40), set()) == E.SLOT_LATE          # 늦게 켜지면 늦은 것 하나만
    assert E.due_slot(d, time(20, 0), set()) is None


def test_movers_skip_inverse_and_label_leveraged():
    mv = {"QQQUSDT": -0.01, "SQQQUSDT": 0.03, "BEUSDT": 0.08, "NVDLUSDT": -0.06, "MUUSDT": 0.01}
    up, down = E.pick_movers(mv)
    assert [s for s, _, _ in up] == ["BEUSDT", "MUUSDT"] and abs(up[0][2] - 0.09) < 1e-9
    assert [s for s, _, _ in down] == ["NVDLUSDT"]
    assert E.label("NVDLUSDT") == "NVDL(엔비디아 2배)" and E.label("BEUSDT") == "BE 블룸에너지"
    assert E.direction(-0.012, -0.011) == "하락" and E.direction(0.004, -0.002) == "혼조" and E.direction(0.001, 0.002) == "보합"


def test_pair_rows_fixed_always_candidate_only_big():
    pairs = {"BEUSDT": [("126340", "비나텍", "확정", 0.43)], "MSFTUSDT": [("035720", "카카오", "후보", 0.4)],
             "NFLXUSDT": [("005180", "빙그레", "후보", 0.4)]}
    rows = E.pair_rows(pairs, {"BEUSDT": 0.001, "MSFTUSDT": 0.06, "NFLXUSDT": 0.01}, set())
    assert [(r[0], r[3]) for r in rows] == [("BEUSDT", "확정"), ("MSFTUSDT", "후보")]
    assert E.kr_targets(rows) == [("126340", "비나텍", "BEUSDT"), ("035720", "카카오", "MSFTUSDT")]


def test_calendar_and_earnings_filters():
    now = datetime(2026, 12, 3, 18, 5, tzinfo=KST)
    data = [{"title": "Unemployment Claims", "country": "USD", "date": "2026-12-03T08:30:00-05:00", "impact": "High", "forecast": "220K", "previous": "215K"},
            {"title": "ISM Services PMI", "country": "USD", "date": "2026-12-03T10:00:00-05:00", "impact": "Low"},
            {"title": "German Factory Orders", "country": "EUR", "date": "2026-12-03T02:00:00-05:00", "impact": "High"},
            {"title": "CPI m/m", "country": "USD", "date": "2026-12-10T08:30:00-05:00", "impact": "High"}]
    ev = E.parse_calendar(data, now)
    assert [(e["at"].strftime("%H:%M"), e["ko"]) for e in ev] == [("22:30", "신규 실업수당 청구")]
    rows = [{"symbol": "AVGO", "name": "Broadcom", "marketCap": "$1,500,000,000,000", "time": "time-after-hours"},
            {"symbol": "TINY", "name": "Tiny", "marketCap": "$100,000,000", "time": "time-pre-market"},
            {"symbol": "IONQ", "name": "IonQ", "marketCap": "$9,000,000,000", "time": "time-not-supplied"}]
    ea = E.parse_earnings(rows, {"IONQUSDT"})
    assert [(e["symbol"], e["when"]) for e in ea] == [("AVGO", "장 뒤"), ("IONQ", "시간 미정")]


class FakeMarket:
    def quote(self, code, integrated=True):
        p = 130_000 if integrated else 129_100
        return Quote(code, "비나텍", p, p, p, p, 124_300, 0)


class Store:
    def __init__(self):
        self.conn = duckdb.connect()


def _fake_data(now):
    return {"now": now, "ref": E.last_us_close(now), "errors": {"events": "HTTP 429"},
            "indexes": {"나스닥100 선물": {"last": 1, "ref": 1, "chg": -0.013, "diff": 0, "stale": False},
                        "미 10년 금리": {"last": 5.08, "ref": 5.05, "chg": 0.004, "diff": 0.022, "stale": True}},
            "pairs": {"BEUSDT": [("126340", "비나텍", "확정", 0.43)]}, "moves": {"BEUSDT": 0.08, "QQQUSDT": -0.012},
            "binance_n": (208, 207), "up": [("BEUSDT", 0.08, 0.092)], "down": [],
            "pair_rows": [("BEUSDT", 0.08, [("126340", "비나텍", "확정", 0.43)], "확정")],
            "news": {"BEUSDT": [{"ts": datetime(2026, 12, 3, 9, 0), "title": "Bloom Energy wins order", "source": "Reuters", "kind": "수주·계약"}]},
            "events": [], "earnings": [], "earn_day": date(2026, 12, 3)}


def test_card_flow_records_once_and_never_crashes():
    sent = []
    st = Store()
    card = E.UsEveningCard(st, FakeMarket(), date(2026, 12, 3), notify=sent.append)
    E.gather = lambda now, pairs=None: _fake_data(now)
    card.tick(datetime(2026, 12, 3, 18, 0, tzinfo=KST))
    assert card.job is None
    card.tick(datetime(2026, 12, 3, 18, 5, tzinfo=KST))                  # 뒤쪽 스레드 시작
    card.job[1].join(5)
    top = [RankItem("126340", "비나텍", 5, 0.039, 129_100, 500e8)]
    card.tick(datetime(2026, 12, 3, 18, 6, tzinfo=KST), top)             # 다음 확인 때 국장 시세·기록·보내기
    text = sent[-1]
    assert "BE 블룸에너지 +8.0% (+9.2%p) 🔗" in text and "비나텍 정규 +3.9% → 애프터 +0.7% ✅지킴" in text
    assert "경제 지표 못 받음" in text and "[수주·계약] Bloom Energy wins order (Reuters, 18:00)" in text
    assert st.conn.execute("SELECT slot, direction FROM us_evening_cards").fetchall() == [(E.SLOT_PRE, "하락")]
    card.tick(datetime(2026, 12, 3, 18, 30, tzinfo=KST))
    assert card.job is None and len(sent) == 1
    again = E.UsEveningCard(st, FakeMarket(), date(2026, 12, 3), notify=sent.append)   # 다시 켜져도 같은 카드 안 보냄
    again.tick(datetime(2026, 12, 3, 18, 40, tzinfo=KST))
    assert again.job is None

    def boom(now, pairs=None):
        raise RuntimeError("네트워크 끊김")
    E.gather = boom
    card.tick(datetime(2026, 12, 3, 19, 30, tzinfo=KST))
    card.job[1].join(5)
    card.tick(datetime(2026, 12, 3, 19, 31, tzinfo=KST))
    assert "자료 받기 실패" in sent[-1]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("통과", name)
