"""📰 미국 종목 뉴스 무료 받기 (2026-12-03 사용자: '뉴스를 인베스팅닷컴 등 외국쪽에서 무료로 받는 것').

원천 (키 없음·무료, 이 PC 에서 받아짐 확인 2026-12-03):
  - 구글 뉴스 RSS 검색: 회사 이름으로 최근 기사 제목·시각·매체 (로이터·블룸버그·인베스팅닷컴·야후 등이 모여 나옴) — 주 원천
  - 인베스팅닷컴 RSS: 시장 전체 뉴스 (종목 거르기 없음) — 참고
  - SEC EDGAR: 공시(8-K 등) 목록 — 공식 근거
회사 이름은 SEC company_tickers.json (심볼 → 회사명).
뉴스는 판단의 '근거 표시'로만 씀 (메모리 news-secondary: 주된 판단은 주가·차트·수급).
저장: data/us_kr_pairs.duckdb us_news (symbol, ts, title, source, link, kind)
"""
from __future__ import annotations

import email.utils
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html import unescape

from kiwoom_trading.common.daily_store import PROJECT_ROOT
from kiwoom_trading.common import us_kr_pairs as P

UA = os.getenv("SEC_USER_AGENT", "EllieTrading research research@example.com")   # SEC 는 '이름 이메일' 형식을 요구
NAMES_CACHE = os.path.join(PROJECT_ROOT, "data", "us_company_names.json")
SCHEMA = """CREATE TABLE IF NOT EXISTS us_news (symbol VARCHAR, ts TIMESTAMP, title VARCHAR, source VARCHAR, link VARCHAR,
            kind VARCHAR, PRIMARY KEY (symbol, title))"""
# 제목으로 재료 종류 붙이기 (단순 낱말 규칙, 표시용)
KINDS = [("목표가·의견", r"\b(upgrade[sd]?|downgrade[sd]?|price target|rating|initiat\w*|outperform|overweight|buy rating)\b"),
         ("실적", r"\b(earnings|revenue|guidance|results|quarter|beats|misses|profit)\b"),
         ("수주·계약", r"\b(order|contract|deal|agreement|partner\w*|taps|to use|selects|awarded)\b"),
         ("정책·규제", r"\b(tariff|ban|export|policy|government|subsid\w*|regulat\w*|sanction)\b"),
         ("자금·주식", r"\b(offering|convertible|buyback|split|dilut\w*)\b")]


def _get(url: str, ua: str = "Mozilla/5.0") -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def company_names() -> dict[str, str]:
    if os.path.exists(NAMES_CACHE) and time.time() - os.path.getmtime(NAMES_CACHE) < 30 * 86400:
        return json.load(open(NAMES_CACHE, encoding="utf-8"))
    try:
        d = json.loads(_get("https://www.sec.gov/files/company_tickers.json", UA))
    except Exception as e:                 # 못 받으면 심볼로 검색 (fetch 가 '심볼 stock' 으로)
        print("SEC 회사 이름 받기 실패", e, file=sys.stderr)
        return json.load(open(NAMES_CACHE, encoding="utf-8")) if os.path.exists(NAMES_CACHE) else {}
    m = {v["ticker"]: v["title"] for v in d.values()}
    json.dump(m, open(NAMES_CACHE, "w", encoding="utf-8"), ensure_ascii=False)
    return m


def clean_name(title: str) -> str:
    t = re.sub(r"[,.]?\s+(corp(oration)?|inc|incorporated|co|ltd|plc|holdings?|group|technolog(y|ies)|n\.?v|s\.?a|class [ab])\b\.?", "",
               title, flags=re.I)
    return re.sub(r"\s+", " ", t).strip().title() if t.isupper() else re.sub(r"\s+", " ", t).strip()


def kind_of(title: str) -> str:
    for k, pat in KINDS:
        if re.search(pat, title, re.I):
            return k
    return ""


def google_news(query: str, days: int = 3) -> list[tuple[datetime, str, str, str]]:
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": f"{query} when:{days}d", "hl": "en-US", "gl": "US", "ceid": "US:en"})
    s = _get(url).decode("utf-8", "ignore")
    out = []
    for item in re.findall(r"<item>(.*?)</item>", s, re.S):
        title = unescape(re.search(r"<title>(.*?)</title>", item, re.S).group(1))
        link = re.search(r"<link>(.*?)</link>", item, re.S)
        pub = re.search(r"<pubDate>(.*?)</pubDate>", item, re.S)
        src = re.search(r"<source[^>]*>(.*?)</source>", item, re.S)
        ts = email.utils.parsedate_to_datetime(pub.group(1)).astimezone(timezone.utc).replace(tzinfo=None) if pub else None
        if src and title.endswith(" - " + unescape(src.group(1))):
            title = title[: -len(src.group(1)) - 3]
        out.append((ts, title, unescape(src.group(1)) if src else "", link.group(1) if link else ""))
    return out


def fetch(symbols: list[str], days: int = 3) -> int:
    """미국 심볼별 최근 뉴스 저장. 돌려줌: 새로 저장한 건수."""
    names = company_names()
    c = P.connect()
    c.execute(SCHEMA)
    n = 0
    for sym in symbols:
        tk = sym.removesuffix("USDT")
        q = f'"{clean_name(names[tk])}"' if tk in names else f"{tk} stock"
        try:
            items = google_news(q, days)
        except Exception as e:
            print("뉴스 받기 실패", sym, e, file=sys.stderr)
            continue
        for ts, title, src, link in items:
            if ts is None:
                continue
            before = c.execute("SELECT count(*) FROM us_news WHERE symbol = ? AND title = ?", [sym, title]).fetchone()[0]
            if not before:
                c.execute("INSERT INTO us_news VALUES (?, ?, ?, ?, ?, ?)", [sym, ts, title, src, link, kind_of(title)])
                n += 1
        time.sleep(1.0)
    c.close()
    return n


def headlines(symbol: str, since_utc: datetime, limit: int = 3) -> list[tuple]:
    """그 시각 뒤 기사 제목 (재료 종류 있는 것 먼저)."""
    c = P.connect(read_only=True)
    try:
        rows = c.execute("""SELECT ts, title, source, kind FROM us_news WHERE symbol = ? AND ts >= ?
                            ORDER BY (kind = '') , ts DESC LIMIT ?""", [symbol, since_utc, limit]).fetchall()
    except Exception:
        rows = []
    c.close()
    return rows


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    syms = sys.argv[1:] or ["BEUSDT"]
    print("새 기사", fetch(syms))
    for s in syms:
        for r in headlines(s, datetime(2000, 1, 1), 8):
            print(s, r[0], f"[{r[3]}]" if r[3] else "", r[1], "-", r[2])
