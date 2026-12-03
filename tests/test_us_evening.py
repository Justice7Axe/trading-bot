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
    assert E.due_slot(d, time(19, 35), {E.SLOT_PRE}) is None          # 두 번째 카드는 19:40 (12-03 19:30 → 19:40)
    assert E.due_slot(d, time(19, 40), {E.SLOT_PRE}) == E.SLOT_LATE == "19:40"
    assert E.due_slot(d, time(19, 45), set()) == E.SLOT_LATE          # 늦게 켜지면 늦은 것 하나만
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


def test_gap_tags_and_rows():
    assert E.gap_tag(0.08, 0.0, 0.002) == "KR 아직 반응 안 함"          # 미국 +8% · 국장 정규·애프터 거의 0
    assert E.gap_tag(0.08, 0.06, 0.002) == "KR 이미 반영"               # 국장 낮에 이미 +6%
    assert E.gap_tag(-0.03, 0.05, 0.01) == "US 꺾임 — 넘기기 주의"      # 미국 밀리는데 국장은 오른 채
    assert E.gap_tag(0.02, 0.0, 0.0) == ""                               # 미국 작게 움직임
    data = {"moves": {"QQQUSDT": 0.01, "BEUSDT": 0.08, "MSFTUSDT": 0.02, "NFLXUSDT": 0.06, "MUUSDT": -0.02},
            "pair_rows": [("BEUSDT", 0.08, [], "확정"), ("MUUSDT", -0.02, [], "확정"), ("MSFTUSDT", 0.02, [], "후보"),
                          ("NFLXUSDT", 0.06, [], "후보")],
            "kr": [{"code": "126340", "name": "비나텍", "us": "BEUSDT", "chg": 0.0, "after": 0.0},
                   {"code": "000660", "name": "SK하이닉스", "us": "MUUSDT", "chg": 0.02, "after": 0.01},
                   {"code": "035720", "name": "카카오", "us": "MSFTUSDT", "chg": 0.0, "after": 0.0},     # 후보 ±5% 안 → 뺌
                   {"code": "005180", "name": "빙그레", "us": "NFLXUSDT", "chg": 0.0, "after": None}]}  # 애프터 없음 → 뺌
    rows = E.gap_rows(data)
    assert [(r["code"], round(r["gap"], 3), r["tag"]) for r in rows] == [
        ("126340", 0.08, "KR 아직 반응 안 함"), ("000660", -0.03, "US 꺾임 — 넘기기 주의")]
    assert abs(rows[0]["vs_q"] - 0.07) < 1e-9
    many = {"moves": {"QNTXUSDT": 0.14}, "pair_rows": [("QNTXUSDT", 0.14, [], "확정")],
            "kr": [{"code": str(i), "name": f"k{i}", "us": "QNTXUSDT", "chg": 0.3, "after": 0.0} for i in range(4)]}
    assert len(E.gap_rows(many)) == E.GAP_PER_US                                     # 미국 종목 하나는 2줄까지


def test_decouple_and_semi_ref():
    assert E.semi_ref({"MUUSDT": 0.01, "SMHUSDT": 0.004}) == ("SMHUSDT", 0.004)      # SOXX 없으면 SMH
    assert E.decouple_tag(-0.015, 0.002) == "국장만 약함 (나스닥·반도체는 그대로)"
    assert E.decouple_tag(0.005, -0.012) == "국장만 버팀 (미국 반도체 밀림)"
    assert E.decouple_tag(0.0, 0.01) == "" and E.decouple_tag(None, 0.01) == ""


def test_night_split_and_big_warning():
    now = datetime(2026, 12, 3, 18, 5, tzinfo=KST)
    data = {"now": now, "ref": E.last_us_close(now), "errors": {}, "pairs": {"IONQUSDT": []},
            "events": [{"at": datetime(2026, 12, 3, 19, 0, tzinfo=KST), "title": "FOMC Member Speaks", "ko": "연준 위원 발언",
                        "impact": "Medium", "forecast": "", "previous": ""},
                       {"at": datetime(2026, 12, 3, 22, 30, tzinfo=KST), "title": "CPI m/m", "ko": "소비자물가",
                        "impact": "High", "forecast": "0.3%", "previous": "0.2%"},
                       {"at": datetime(2026, 12, 4, 0, 0, tzinfo=KST), "title": "ISM Services PMI", "ko": "ISM 서비스업",
                        "impact": "High", "forecast": "", "previous": ""}],
            "earnings": [{"symbol": "AVGO", "name": "Broadcom", "cap": 1.5e12, "when": "장 뒤", "eps": ""},
                         {"symbol": "IONQ", "name": "IonQ", "cap": 9e9, "when": "장 전", "eps": ""},
                         {"symbol": "LULU", "name": "Lulu", "cap": 3e10, "when": "시간 미정", "eps": ""}],
            "earn_day": date(2026, 12, 3)}
    items = E.night_items(data)
    assert [(x["text"][:5], x["after_close"]) for x in items[:4]] == [("19:00", False), ("실적 장 ", True), ("22:30", True), ("00:00", True)]
    text = E.compose(data)
    assert "⚠️ 국장 닫힌 뒤 큰 일정: 21:00 IONQ(아이온큐) 실적 · 22:30 소비자물가 · 06:05 AVGO(브로드컴) 실적" in text
    assert "ISM 서비스업" in text and "ISM 서비스업 ·" not in text.splitlines()[2]      # 큰 일정 아님 → 맨 위 줄엔 없음
    assert " 20:00 전 (애프터에서 대응 가능)\n  19:00 🟠 연준 위원 발언" in text
    assert " 🌃 국장 닫힌 뒤 — 대응 불가\n  실적 장 전 21~23시: IONQ(아이온큐)\n  22:30 🔴 소비자물가 (예상 0.3% · 이전 0.2%)" in text
    assert " 시간 미정\n  실적 시간 미정: LULU" in text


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
    assert "BE 블룸에너지 +8.0% (+9.2%p) 🔗" in text
    assert "✔️ BE +8.0%(+9.2%p) ↔ 비나텍 정규 +3.9%·애프터 +0.7% | 차 +7.3%p KR 이미 반영" in text
    assert "🇰🇷 나머지" not in text                                     # 시차 칸에 나온 종목은 아래 목록에서 뺌
    assert "🏭 대형주 따로 놀기" in text and "SK하이닉스 정규 +3.9%·애프터 +0.7%" in text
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
    card.tick(datetime(2026, 12, 3, 19, 40, tzinfo=KST))
    card.job[1].join(5)
    card.tick(datetime(2026, 12, 3, 19, 41, tzinfo=KST))
    assert "자료 받기 실패" in sent[-1]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("통과", name)
