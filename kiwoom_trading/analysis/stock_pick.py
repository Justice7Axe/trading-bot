"""🔎 종목 포착 리포트 자료 — 햄버거 → 1년 신고가 → 재료(기사) (2026-12-27 사용자 '매일 장전, 매일 저녁 종목 포착 리포트에 이 내용 추가해줘').

    .venv\\Scripts\\python.exe -m kiwoom_trading.analysis.stock_pick                       # 저녁: 오늘 포착 + 기사
    .venv\\Scripts\\python.exe -m kiwoom_trading.analysis.stock_pick --premarket           # 장전: 직전 거래일 + 최근 5거래일, 지금 시세
    .venv\\Scripts\\python.exe -m kiwoom_trading.analysis.stock_pick --date 2026-12-24 --no-news

관찰 종목을 고르는 자료일 뿐 매수 신호가 아니다. 주문·DB 쓰기 없음, 결과만 data/stock_pick/<날짜>.json 에 저장.
포착 = 1분봉(통합 KRX+NXT)이 햄버거1(또는 2) 조건에 맞고 그 봉의 고가가 전날까지 250거래일 최고가를 넘은 첫 시각.
재료가 이어지는지·진행형인지는 기사 제목을 읽는 쪽(Orca 자동화)이 판단한다. 기준: docs/wiki/sihwang-flow/stock-pick.md 5장.
"""
import argparse
import html
import json
import logging
import os
import time as _time
from datetime import date, datetime, time, timedelta
from typing import Any, Optional

import duckdb
import requests

from kiwoom_trading.common.config import KST
from kiwoom_trading.common.daily_store import DEFAULT_DB_PATH, PROJECT_ROOT

OUT_DIR = os.path.join(PROJECT_ROOT, "data", "stock_pick")
REGULAR_DB = os.path.join(PROJECT_ROOT, "data", "daily_regular.duckdb")
MINUTE_DB = os.path.join(PROJECT_ROOT, "data", "minute_history.duckdb")

MIN_CAP = 4_000e8                                   # 시가총액 4,000억↑ (2026-12-27 사용자: 작은 종목은 진폭이 커서 뺌)
MAX_DAY_PCT = 0.24
T_FROM, H1_TO, H2_TO = time(9, 10), time(15, 20), time(15, 10)
H1_VALUE, H1_HIGH = 10e8, 0.004                     # 햄버거1: 1분 대금 10억↑, 전봉 종가 대비 고가 +0.4%↑
H2_VALUE, H2_HIGH = 25e8, 0.006                     # 햄버거2: 25억↑, +0.6%↑
HIGH_DAYS = 250
NEWS_DAYS, RECENT_DAYS = 30, 3
NEWS_URL = "https://m.stock.naver.com/api/news/stock/{code}?pageSize=20&page={page}"


def regular(bars: list[dict]) -> list[dict]:
    """정규장(09:00~15:30) 체결 있는 봉만."""
    return [b for b in bars if b["volume"] and time(9, 0) <= b["ts"].time() <= time(15, 30)]


def find_capture(prev_bars: list[dict], bars: list[dict], shares: int, high_250: float, prev_close: Optional[float] = None) -> Optional[dict]:
    """첫 햄버거1 + 1년 신고가 봉과 첫 햄버거2 + 1년 신고가 시각. 없으면 None."""
    prev, today = regular(prev_bars), regular(bars)
    pc = prev[-1]["close"] if prev else prev_close
    if not today or not pc:
        return None
    seq, start, cum = prev + today, len(prev), 0.0
    out: Optional[dict] = None
    for i in range(start, len(seq)):
        b = seq[i]
        value = b["volume"] * (b["high"] + b["low"] + b["close"]) / 3
        cum += value
        c1 = seq[i - 1]["close"] if i else pc
        top20 = max(x["close"] for x in seq[max(0, i - 19):i + 1])
        t, rate = b["ts"].time(), b["close"] / pc - 1
        if not (T_FROM <= t <= H1_TO and shares * b["close"] >= MIN_CAP and b["high"] >= top20 and rate <= MAX_DAY_PCT):
            continue
        up = b["high"] / c1 - 1
        if value < H1_VALUE or up < H1_HIGH or b["high"] <= high_250:
            continue
        if out is None:
            out = {"ts": b["ts"], "price": b["close"], "rate": rate, "cum_value": cum, "h2_ts": None}
        if value >= H2_VALUE and up >= H2_HIGH and t <= H2_TO:
            out["h2_ts"] = b["ts"]
            break
    return out


def trading_days(conn, until: date, n: int) -> list[date]:
    """until 이하 최근 n 거래일 (오래된 순)."""
    rows = conn.execute("SELECT DISTINCT date FROM daily_ohlcv WHERE code = '005930' AND date <= ? ORDER BY date DESC LIMIT ?", [until, n]).fetchall()
    return [r[0] for r in rows][::-1]


def load_base(day: date) -> dict[str, dict]:
    """종목별 전날까지 값: 250거래일 최고가(정규장), 고점 뒤 쉰 날 수, 20일 평균 대금, 5일 외국인·기관 순매수, day 일봉(있으면)."""
    conn = duckdb.connect(DEFAULT_DB_PATH, read_only=True)
    try:
        conn.execute(f"ATTACH '{REGULAR_DB.replace(os.sep, '/')}' AS r (READ_ONLY)")
        rows = conn.execute("""
            WITH d AS (
              SELECT d.code, d.date, d.value,
                     CASE WHEN abs(q.close / nullif(d.close, 0)::DOUBLE - 1) < 0.15 THEN q.high ELSE d.high END AS high,
                     CASE WHEN abs(q.close / nullif(d.close, 0)::DOUBLE - 1) < 0.15 THEN q.close ELSE d.close END AS close
              FROM daily_ohlcv d LEFT JOIN r.daily_regular q ON q.code = d.code AND q.date = d.date
              WHERE d.date >= ?::DATE - INTERVAL 420 DAY AND d.date <= ?),
            p AS (SELECT *, row_number() OVER (PARTITION BY code ORDER BY date DESC) rn FROM d WHERE date < ?),
            h AS (SELECT code, max(high) hi, arg_min(rn, (-high, rn)) rest, count(*) n, avg(value) FILTER (WHERE rn <= 20) v20,
                         max(close) FILTER (WHERE rn = 1) pc FROM p WHERE rn <= ? GROUP BY code),
            f AS (SELECT code, sum(foreign_) f5, sum(institution) i5 FROM (
                    SELECT *, row_number() OVER (PARTITION BY code ORDER BY date DESC) rn FROM investor_daily WHERE date < ? AND date >= ?::DATE - INTERVAL 20 DAY)
                  WHERE rn <= 5 GROUP BY code)
            SELECT s.code, s.name, s.listed_shares, h.hi, h.rest, h.v20, h.pc, f.f5, f.i5, t.high, t.close, t.value, i.foreign_, i.institution
            FROM h JOIN stocks s USING (code) LEFT JOIN f USING (code)
            LEFT JOIN d t ON t.code = s.code AND t.date = ? LEFT JOIN investor_daily i ON i.code = s.code AND i.date = ?
            WHERE h.n >= ? AND s.listed_shares > 0 AND right(s.code, 1) = '0' AND NOT regexp_matches(s.name, '스팩|리츠|ETN')""",
                            [day, day, day, HIGH_DAYS, day, day, day, day, HIGH_DAYS]).fetchall()
    finally:
        conn.close()
    keys = ("code", "name", "shares", "high_250", "rest_days", "value_20", "prev_close", "f5", "i5", "day_high", "day_close", "day_value", "f", "i")
    return {r[0]: dict(zip(keys, r)) for r in rows}


def live_new_highs(client, base: dict[str, dict]) -> set[str]:
    """장중·저녁(그날 일봉이 아직 없을 때): 키움 250일 신고가 순위 + 거래대금 상위 가운데 1년 고점 가까운 종목."""
    from kiwoom_trading.screener.market_data import KiwoomMarket

    codes: set[str] = set()
    for stex in ("1", "3"):
        cont, key = "N", ""
        for _ in range(5):
            payload, cont, key = client._post("/api/dostk/stkinfo", "ka10016",
                                              {"mrkt_tp": "000", "ntl_tp": "1", "high_low_close_tp": "1", "stk_cnd": "0", "trde_qty_tp": "00000",
                                               "crd_cnd": "0", "updown_incls": "1", "dt": "250", "stex_tp": stex}, cont, key)
            codes |= {str(r.get("stk_cd") or "").split("_")[0] for r in payload.get("ntl_pric") or []}
            if cont != "Y" or not key:
                break
    for item in KiwoomMarket(client).value_rank(pages=3, stex_tp="3"):   # 고점을 넘었다가 밀린 종목도 놓치지 않게
        b = base.get(item.code)
        if b and item.price and item.price >= b["high_250"] * 0.8:
            codes.add(item.code)
    return codes


def stored_bars(day: date, codes: list[str]) -> dict[str, list[dict]]:
    """minute_history 에 저장된 day 통합 1분봉. 21시 전 오늘이나 저장 안 된 종목은 빠진다."""
    out: dict[str, list[dict]] = {}
    try:
        conn = duckdb.connect(MINUTE_DB, read_only=True)
    except duckdb.Error:                            # 20:45 백필이 쓰는 중
        return out
    try:
        for c, ts, h, l, cl, v in conn.execute(
                "SELECT code, ts, high, low, close, volume FROM minute_ohlcv WHERE exchange = 'AL' AND ts >= ? AND ts < ? AND code IN (SELECT unnest(?)) ORDER BY ts",
                [datetime.combine(day, time()), datetime.combine(day + timedelta(days=1), time()), codes]).fetchall():
            out.setdefault(c, []).append({"ts": ts, "high": h, "low": l, "close": cl, "volume": v})
    finally:
        conn.close()
    return out


def capture_day(day: date, client=None) -> list[dict]:
    """day 에 포착된 종목 (시각 순)."""
    base = load_base(day)
    conn = duckdb.connect(DEFAULT_DB_PATH, read_only=True)
    try:
        prev_day = trading_days(conn, day - timedelta(days=1), 1)[0]
    finally:
        conn.close()
    has_daily = base.get("005930", {}).get("day_close") is not None
    if has_daily:
        codes = {c for c, b in base.items() if b["day_high"] and b["day_high"] > b["high_250"]}
    else:
        codes = live_new_highs(client, base)
    codes = sorted(c for c in codes if c in base and base[c]["shares"] * max(base[c]["day_high"] or 0, base[c]["prev_close"] * 1.3) >= MIN_CAP)
    today, prev = stored_bars(day, codes), stored_bars(prev_day, codes)
    rows, failed = [], []
    for code in codes:
        b = base[code]
        try:
            if code not in today or code not in prev:
                from kiwoom_trading.ingestion.collectors.minute_collector import fetch_minute_bars
                today[code] = today.get(code) or fetch_minute_bars(client, code, day)
                prev[code] = prev.get(code) or fetch_minute_bars(client, code, prev_day)
        except Exception as exc:
            logging.warning("1분봉 받기 실패 %s: %s", b["name"], exc)
            failed.append(b["name"])
            continue
        cap = find_capture(prev[code], today[code], b["shares"], b["high_250"], b["prev_close"])
        if cap is None:
            continue
        reg = regular(today[code])
        rows.append({"day": day, "code": code, "name": b["name"], **cap, "market_cap": b["shares"] * cap["price"], "high_250": b["high_250"],
                     "rest_days": b["rest_days"], "value_ratio": cap["cum_value"] / b["value_20"] if b["value_20"] else None,
                     "f5": b["f5"], "i5": b["i5"], "f": b["f"], "i": b["i"], "last": reg[-1]["close"]})
    if failed:
        logging.warning("⚠️ 1분봉을 못 받아 판정 못 한 종목: %s", ", ".join(failed))
    return sorted(rows, key=lambda r: r["ts"])


def fetch_news(code: str, since: datetime, max_pages: int = 60) -> list[dict]:
    """네이버 종목 뉴스 (분 단위 시각), 최신 → since."""
    out: list[dict] = []
    for page in range(1, max_pages + 1):
        res = requests.get(NEWS_URL.format(code=code, page=page), headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
        res.raise_for_status()
        items = [i for g in res.json() for i in g.get("items", [g])]
        out += [{"ts": datetime.strptime(i["datetime"], "%Y%m%d%H%M"), "title": html.unescape(i["title"]), "src": i.get("officeName") or ""} for i in items]
        if not items or out[-1]["ts"] < since:
            break
        _time.sleep(0.15)
    return [n for n in out if n["ts"] >= since]


def split_news(news: list[dict], name: str, ts: datetime, limit: int = 15) -> dict[str, list[dict]]:
    """포착 시각 기준으로 나눔: 4~30일 전(이어짐 판단용, 제목에 이름 있는 것) / 최근 3일~포착 직전 / 포착 뒤."""
    day0 = datetime.combine(ts.date(), time())
    seen, uniq = set(), []
    for n in sorted(news, key=lambda x: x["ts"], reverse=True):
        if n["title"] not in seen:
            seen.add(n["title"])
            uniq.append(n)
    named = lambda ns: sorted(ns, key=lambda n: (name in n["title"], n["ts"]), reverse=True)[:limit]
    cut, first = day0 - timedelta(days=RECENT_DAYS), day0 - timedelta(days=NEWS_DAYS)
    return {"before": sorted([n for n in uniq if first <= n["ts"] < cut and name in n["title"]][:limit], key=lambda n: n["ts"]),
            "recent": sorted(named([n for n in uniq if cut <= n["ts"] < ts]), key=lambda n: n["ts"]),
            "after": sorted(named([n for n in uniq if n["ts"] >= ts]), key=lambda n: n["ts"])}


def _eok(v: Optional[float]) -> str:
    return "모름" if v is None else f"{v / 1e8:+,.0f}억"


def format_rows(rows: list[dict]) -> str:
    out = []
    for r in rows:
        h2 = f" · 햄버거2 {r['h2_ts']:%H:%M}" if r["h2_ts"] else ""
        out.append(f"\n## {r['name']}({r['code']}) — {r['day']:%m-%d} 햄버거1 {r['ts']:%H:%M}{h2}")
        ratio = f"(20일 평균 하루치의 {r['value_ratio']:.1f}배)" if r["value_ratio"] else ""
        out.append(f"포착가 {r['price']:,}원({r['rate']:+.1%}) · 정규장 마지막 {r['last']:,}원(포착가 대비 {r['last'] / r['price'] - 1:+.1%}) · 넘은 1년 고점 {r['high_250']:,.0f}원")
        out.append(f"참고: 시총 {r['market_cap'] / 1e8:,.0f}억 · 포착 때까지 통합 대금 {r['cum_value'] / 1e8:,.0f}억{ratio} · 고점 뒤 {r['rest_days']}거래일 쉼 · "
                   f"직전 5일 외국인 {_eok(r['f5'])}/기관 {_eok(r['i5'])} · 당일 외국인 {_eok(r['f'])}/기관 {_eok(r['i'])}")
        if r.get("now"):
            out.append(f"지금 {r['now']['price']:,}원({r['now']['rate']:+.1%}, 전날 정규장 종가 기준) · 포착가 대비 {r['now']['price'] / r['price'] - 1:+.1%}")
        if r.get("news_error"):
            out.append(f"⚠️ 기사 못 받음: {r['news_error']}")
        for key, label in (("before", "4~30일 전 기사"), ("recent", "최근 3일 ~ 포착 직전 기사"), ("after", "포착 뒤 기사")):
            if "news" in r:
                ns = r["news"][key]
                out.append(f"[{label}] {len(ns)}건" + "".join(f"\n- {n['ts']:%m-%d %H:%M} {n['title']}" for n in ns))
    return "\n".join(out)


def save(day: date, rows: list[dict]) -> str:
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, f"{day:%Y-%m-%d}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1, default=str)
    return path


def main() -> None:
    p = argparse.ArgumentParser(description="종목 포착 리포트 자료 (햄버거 + 1년 신고가 + 기사)")
    p.add_argument("--date", help="YYYY-MM-DD (기본: 저녁은 오늘, 장전은 직전 거래일)")
    p.add_argument("--premarket", action="store_true", help="장전: 직전 거래일과 최근 5거래일 포착, 지금 시세")
    p.add_argument("--days", type=int, default=5, help="장전에 볼 거래일 수")
    p.add_argument("--no-news", action="store_true")
    args = p.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")

    from kiwoom_trading.ingestion.collectors.daily_backfill import build_client
    from kiwoom_trading.ingestion.collectors.minute_collector import fetch_minute_bars
    client, now = build_client(), datetime.now(KST).replace(tzinfo=None)
    is_open = bool(fetch_minute_bars(client, "005930", now.date()))
    print(f"만든 때 {now:%Y-%m-%d %H:%M} · 오늘 장: {'열림' if is_open else '닫힘(체결 없음)'}")
    if not args.date and not is_open:
        print("오늘 체결이 없어 만들지 않음")
        return

    conn = duckdb.connect(DEFAULT_DB_PATH, read_only=True)
    try:
        if args.premarket:
            until = date.fromisoformat(args.date) if args.date else now.date() - timedelta(days=1)
            days = trading_days(conn, until, args.days)
        else:
            days = [date.fromisoformat(args.date) if args.date else now.date()]
    finally:
        conn.close()
    rows: list[dict] = []
    for d in days:
        got = capture_day(d, client)
        print(f"{d:%m-%d} 포착 {len(got)}종목: {', '.join(r['name'] for r in got) or '없음'}")
        if not args.premarket:
            save(d, got)
        rows += got
    if args.premarket:                              # 종목마다 가장 최근 포착만
        rows = sorted({r["code"]: r for r in rows}.values(), key=lambda r: r["ts"], reverse=True)
        from kiwoom_trading.screener.market_data import KiwoomMarket
        market, base = KiwoomMarket(client), load_base(now.date())
        for r in rows:
            q = market.quote(r["code"])
            if q and base.get(r["code"]):
                r["now"] = {"price": q.price, "rate": q.price / base[r["code"]]["prev_close"] - 1}
    if not args.no_news:
        for r in rows:
            try:
                r["news"] = split_news(fetch_news(r["code"], datetime.combine(r["ts"].date(), time()) - timedelta(days=NEWS_DAYS)), r["name"], r["ts"])
            except Exception as exc:
                r["news_error"] = f"{type(exc).__name__}"
        if not args.premarket:
            save(days[0], rows)
    print(format_rows(rows))


if __name__ == "__main__":
    main()
