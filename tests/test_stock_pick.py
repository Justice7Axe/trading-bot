"""🔎 종목 포착 자료 시험 — python -m tests.test_stock_pick"""
from datetime import date, datetime, timedelta

from kiwoom_trading.analysis import stock_pick as sp

SH = 10_000_000                                      # 1천만 주 × 5만원 = 5,000억


def bar(ts, close, volume=100, high=None):
    return {"ts": ts, "high": high or close, "low": close, "close": close, "volume": volume}


def day_bars(last_high, volume=60_000, hhmm=(9, 30)):
    t = datetime(2026, 12, 24, 9, 0)
    quiet = [bar(t + timedelta(minutes=i), 50_000) for i in range(30)]
    return quiet + [bar(datetime(2026, 12, 24, *hhmm), last_high, volume)]


PREV = [bar(datetime(2026, 12, 23, 15, 0) + timedelta(minutes=i), 50_000) for i in range(30)]


def test_capture_needs_new_high():
    assert sp.find_capture(PREV, day_bars(52_000), SH, high_250=51_900)["ts"] == datetime(2026, 12, 24, 9, 30)
    assert sp.find_capture(PREV, day_bars(52_000), SH, high_250=52_000) is None      # 같은 값은 돌파 아님


def test_hamburger2_needs_bigger_value():
    r = sp.find_capture(PREV, day_bars(52_000, 60_000), SH, 51_000)                  # 약 31억
    assert r["h2_ts"] == r["ts"]
    assert sp.find_capture(PREV, day_bars(52_000, 30_000), SH, 51_000)["h2_ts"] is None   # 약 16억 → 햄버거1만
    assert sp.find_capture(PREV, day_bars(52_000, 10_000), SH, 51_000) is None       # 약 5억


def test_limits():
    assert sp.find_capture(PREV, day_bars(52_000), 7_000_000, 51_000) is None        # 시총 3,640억
    assert sp.find_capture(PREV, day_bars(62_500), SH, 51_000) is None               # +25%
    assert sp.find_capture(PREV, day_bars(52_000, hhmm=(15, 25)), SH, 51_000) is None


def test_news_split_by_capture_time():
    ts = datetime(2026, 12, 24, 9, 30)
    n = lambda d, t: {"ts": d, "title": t, "src": ""}
    s = sp.split_news([n(ts - timedelta(days=10), "안랩 강세"), n(ts - timedelta(days=10), "보안주 강세"), n(ts - timedelta(minutes=1), "안랩 급등"),
                       n(ts - timedelta(minutes=1), "안랩 급등"), n(ts + timedelta(minutes=1), "안랩 상한가"), n(ts - timedelta(days=40), "안랩 옛 기사")], "안랩", ts)
    assert [len(s[k]) for k in ("before", "recent", "after")] == [1, 1, 1]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
