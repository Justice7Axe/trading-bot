"""🇺🇸 저녁 미국 카드 — 국장 애프터(NXT 15:40~20:00) 때 보는 미국 시장·종목·뉴스·오늘 밤 일정 (알림·기록만, 매매 없음).

2026-12-03 사용자: '저녁 프리장 때 참고할 수 있는 미국 시장 및 뉴스 파악 루틴을 좀 더 디테일하게 추가해줘.
미국 시장의 동향과 종목별 움직임이 매우 중요해.'
쓰임: 🔗 미국 짝 종가배팅(15:40~18:00 사서 다음 날 09:00)·🌙 종가 재돌파(17~18시)·🌙 애프터 꾸준 상승(19시대) 의 밤 넘김 판단 참고.

보내는 때 (장중 스캐너 run_intraday 가 books 와 같이 tick):
  ① 미국 프리마켓 시작(뉴욕 04:00) + 5분 = 겨울 18:05 / 서머타임 17:05 (zoneinfo America/New_York 로 계산)
  ② 19:40 (애프터 끝 20:00 전 — 2026-12-03 19:30 → 19:40, 겹치는 시간 끝까지 보려고)
  스캐너가 늦게 켜져 두 때가 다 지났으면 늦은 것 하나만. 20:00 넘으면 안 보냄. 보낸 카드는 us_evening_cards 표(스캐너 DB)에 기록.
기준 시각: 미국 정규장 마지막 마감(뉴욕 16:00 = 겨울 06:00 / 여름 05:00 KST). 그 뒤 등락만 봄.

2026-12-03 사용자 '겹치는 시간을 최대한 집중': 18:00~20:00 은 국장 NXT 애프터(20:00 까지)와 미국 프리마켓(겨울 18:00~)이
겹치는 유일한 때 → 시차 순위·대형주 따로 놀기·장 마감 뒤 일정 표시 추가 (모두 알림만, 매매 규칙 안 바꿈).

카드 내용:
  0. ⚠️ 국장 닫힌 뒤 큰 일정 (맨 위 한 줄, 있을 때만): 20:00 뒤 CPI·FOMC·고용·PCE 같은 큰 지표, 시총 5천억 달러↑ 또는 우리 짝 미국 종목 실적
  1. 📊 지수·시장: 나스닥100·S&P500 선물(야후 NQ=F·ES=F, 못 받으면 바이낸스 QQQ·SPY), VIX, 미 10년 금리(^TNX), 달러/원 + 방향 한 줄
  2. 🔥·🧊 종목별: 바이낸스 USDT 주식 선물(us_kr_pairs.us_symbols) 기준 마감 뒤 등락·나스닥(QQQ) 대비, 오른 8·내린 5 (레버리지는 기초 종목 표시)
  3. 🔗 짝 미국 종목: status '확정' 짝은 늘, '후보' 짝은 ±5%↑ 만
  3-1. ⏱ 시차 순위 (미국 짝 ↔ 국장 짝): 확정 짝 + 미국 ±5%↑ 후보 짝, 미국 마감 뒤 등락(나스닥 대비) vs 국장 애프터(통합 _AL) 정규장 종가 대비,
       차 = 미국 − 국장 애프터, 차 큰 순 8개 + 'KR 아직 반응 안 함' / 'KR 이미 반영' / 'US 꺾임 — 넘기기 주의' (gap_tag)
       → 🇰🇷 나머지 짝 국장 종목은 시차 칸에 안 나온 것만 (정규장 등락 → 애프터 종가 대비)
  3-2. 🏭 대형주 따로 놀기: SK하이닉스·삼성전자·SK스퀘어·한미반도체 애프터(정규장 종가 대비) vs 같은 15:30 뒤 나스닥100 선물·
       미국 반도체(바이낸스 SOXX → SMH → MU 순서로 있는 것 하나가 기준, MU·SKHY·SOXL 함께 표시) → 차 ≥ 1.5%p 면 따로 놂 표시
  4. 📰 뉴스: 큰 움직임 종목 6개까지 구글 뉴스 RSS 24시간 제목 1~2개 (us_news.kind_of 재료 종류)
  5. 📅 오늘 밤: 미국 경제 지표(faireconomy 주간 달력, USD 중요·보통) 한국 시각 + 실적 발표(나스닥 API, 시총 200억 달러↑ 또는 바이낸스 종목)
     — 20:00 전(애프터에서 대응 가능) / 🌃 국장 닫힌 뒤(대응 불가) 로 나눠 표시
  원천마다 실패하면 그 칸에 '못 받음' 한 줄만 — 카드 때문에 스캐너가 멈추면 안 됨.
요청 한도: 바이낸스 요청 사이 0.5초↑ · 418/429 나오면 15분 멈춤, 시세는 한 번에 받는 ticker/price, 기준가는 us_bars → 없을 때만 klines 1개씩.
구글 뉴스 1초↑ 간격.

    python -m kiwoom_trading.common.us_evening --dry-run           # 지금 카드 출력만 (안 보냄·기록 안 함)
    python -m kiwoom_trading.common.us_evening --dry-run --no-kr   # 키움 시세 없이
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import threading
import time as _time
import urllib.error
import urllib.request
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from kiwoom_trading.common.config import KST
from kiwoom_trading.common.daily_store import PROJECT_ROOT
from kiwoom_trading.common import us_kr_pairs as P

TAG = "🇺🇸 저녁 미국 카드"
NY = ZoneInfo("America/New_York")
UTC = timezone.utc
US_CLOSE, US_PRE_OPEN = time(16, 0), time(4, 0)
PRE_DELAY = timedelta(minutes=5)
SLOT_PRE, SLOT_LATE = "프리마켓", "19:40"
LATE_AT, SEND_UNTIL = time(19, 40), time(20, 0)     # SEND_UNTIL = 국장 NXT 애프터 끝
KR_CLOSE = time(15, 30)                             # 국장 정규장 마감 (대형주 따로 놀기 기준 시각)
TOP_UP, TOP_DOWN, NEWS_N, BIG = 8, 5, 6, 0.05
KR_MAX = 20
BINANCE_GAP, YAHOO_GAP, NEWS_GAP = 0.5, 0.3, 1.1
BINANCE_BUDGET = 150.0          # 기준가 klines 받기 최대 초 (넘으면 받은 것까지만)
MIN_CAP = 20e9                  # 실적 발표: 시총 200억 달러↑ (또는 바이낸스 종목)
# ⏱ 시차 순위 (미국 짝 ↔ 국장 짝)
GAP_N = 8                       # 차 큰 순 몇 줄
GAP_PER_US = 2                  # 미국 종목 하나에 국장 짝 몇 줄까지 (한 종목이 칸을 다 차지하지 않게, 나머지는 아래 목록)
GAP_US_BIG = 0.03               # 미국이 ±3%↑ 움직였는데
GAP_KR_FLAT = 0.01              #   국장 애프터가 ±1% 안이면 'KR 아직 반응 안 함'
GAP_US_TURN = -0.01             # 미국 −1%↓ 인데 국장은 오른 채(정규 + · 애프터 종가 위) → 'US 꺾임 — 넘기기 주의'
GAP_REFLECT = 0.5               # 국장 하루(정규+애프터)가 같은 방향으로 미국 움직임의 절반↑ → 'KR 이미 반영'
# 🏭 대형주 따로 놀기
BIGCAPS = [("000660", "SK하이닉스"), ("005930", "삼성전자"), ("402340", "SK스퀘어"), ("042700", "한미반도체")]
SEMI_REF = ("SOXXUSDT", "SMHUSDT", "MUUSDT")        # 앞에서부터 있는 것 하나가 미국 반도체 기준
SEMI_SHOW = ("SOXXUSDT", "SMHUSDT", "MUUSDT", "SKHYUSDT", "SOXLUSDT")
DECOUPLE = 0.015                # 국장 대형주 애프터 − 미국 반도체 기준 ≤ −1.5%p 국장만 약함 / ≥ +1.5%p 국장만 버팀
# ⚠️ 국장 닫힌 뒤 큰 일정
HIGH_KEYS = ("CPI", "FOMC", "Federal Funds Rate", "Non-Farm", "Unemployment Rate", "PCE")   # 중요(🔴) 지표 중 이 이름
MEGA_CAP = 500e9                # 실적: 시총 5천억 달러↑ 또는 우리 짝 미국 종목
FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
FF_CACHE = os.path.join(PROJECT_ROOT, "data", "ff_calendar_thisweek.json")
EARN_URL = "https://api.nasdaq.com/api/calendar/earnings?date={}"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{}"
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"

# 레버리지·인버스 상품 → 기초 종목 (2026-12-03 구글 뉴스로 상품 이름 확인한 것만)
LEVERAGED = {"NVDL": "엔비디아 2배", "AMDL": "AMD 2배", "TSLL": "테슬라 2배", "MSTU": "스트래티지 2배", "MUU": "마이크론 2배",
             "MVLL": "마벨 2배", "SNXX": "샌디스크 2배", "SKUU": "SK하이닉스 2배", "SKDD": "SK하이닉스 하락 베팅",
             "SOXL": "반도체 3배", "SOXS": "반도체 −3배", "TQQQ": "나스닥100 3배", "SQQQ": "나스닥100 −3배", "TZA": "러셀2000 −3배",
             "TMF": "미 장기채 3배", "TBT": "미 장기채 −2배", "UVXY": "VIX 선물 1.5배", "KORU": "한국 3배", "RAM": "D램 2배"}
INVERSE = {"SOXS", "SQQQ", "TZA", "TBT", "SKDD", "UVXY"}      # 하락·변동성 상품은 오른/내린 순위에서 뺌 (지수 반대 그림)
KO = {"NVDA": "엔비디아", "AAPL": "애플", "MSFT": "마이크로소프트", "AMZN": "아마존", "GOOGL": "알파벳", "META": "메타", "TSLA": "테슬라",
      "AVGO": "브로드컴", "MU": "마이크론", "INTC": "인텔", "TSM": "TSMC", "ARM": "암", "QCOM": "퀄컴", "ORCL": "오라클",
      "PLTR": "팔란티어", "COIN": "코인베이스", "MSTR": "스트래티지", "HOOD": "로빈후드", "NFLX": "넷플릭스", "BE": "블룸에너지",
      "IONQ": "아이온큐", "RKLB": "로켓랩", "CRWV": "코어위브", "LITE": "루멘텀", "MRVL": "마벨", "SNDK": "샌디스크",
      "WDC": "웨스턴디지털", "SMCI": "슈퍼마이크로", "CRCL": "서클", "GDX": "금광주 ETF", "SPCX": "스페이스X", "SKHY": "SK하이닉스(미국)",
      "DRAM": "메모리 ETF", "OKLO": "오클로", "SMR": "뉴스케일", "CEG": "컨스텔레이션", "VST": "비스트라", "GEV": "GE버노바",
      "ANET": "아리스타", "CIEN": "시에나", "COHR": "코히런트", "ALAB": "아스테라랩스", "CRDO": "크레도", "LRCX": "램리서치",
      "AMAT": "어플라이드머티", "KLAC": "KLA", "DELL": "델", "NBIS": "네비우스", "IREN": "아이렌", "APLD": "어플라이드디지털",
      "ASTS": "AST스페이스", "BABA": "알리바바", "EWY": "한국 ETF", "QQQ": "나스닥100", "SPY": "S&P500", "IWM": "러셀2000",
      "SMH": "반도체 ETF", "SOXX": "반도체 ETF", "IBIT": "비트코인 ETF", "ANT": "앤트로픽", "SNOW": "스노우플레이크",
      "CRM": "세일즈포스", "ADBE": "어도비", "NOW": "서비스나우", "UBER": "우버", "SHOP": "쇼피파이", "JPM": "JP모건",
      "LLY": "일라이릴리", "NVO": "노보노디스크", "XOM": "엑손모빌", "CCJ": "카메코", "VRT": "버티브", "ETN": "이튼",
      "GLW": "코닝", "STM": "ST마이크로", "TXN": "TI", "ASML": "ASML", "AMD": "AMD", "IBM": "IBM", "HPE": "HPE", "BMNR": "비트마인"}
# 경제 지표 이름 → 우리말 (앞에서부터 첫 번째 맞는 것)
EVENTS_KO = [("Core PCE", "근원 PCE 물가"), ("Core CPI", "근원 소비자물가"), ("CPI", "소비자물가"), ("Core PPI", "근원 생산자물가"),
             ("PPI", "생산자물가"), ("ADP Non-Farm", "ADP 민간 고용"), ("Non-Farm Employment", "비농업 고용"),
             ("Unemployment Claims", "신규 실업수당 청구"), ("Unemployment Rate", "실업률"), ("Average Hourly Earnings", "시간당 임금"),
             ("JOLTS", "구인 건수"), ("Retail Sales", "소매판매"), ("ISM Manufacturing PMI", "ISM 제조업"), ("ISM Services PMI", "ISM 서비스업"),
             ("Manufacturing PMI", "제조업 PMI"), ("Services PMI", "서비스업 PMI"), ("FOMC Meeting Minutes", "FOMC 회의록"),
             ("FOMC Statement", "FOMC 성명"), ("Federal Funds Rate", "기준금리 결정"), ("FOMC Press Conference", "FOMC 기자회견"),
             ("Fed Chair", "연준 의장 발언"), ("FOMC Member", "연준 위원 발언"), ("Advance GDP", "GDP 속보"), ("GDP", "GDP"),
             ("UoM Consumer Sentiment", "미시간대 소비심리"), ("CB Consumer Confidence", "소비자신뢰"), ("Trade Balance", "무역수지"),
             ("Crude Oil Inventories", "원유 재고"), ("Natural Gas Storage", "천연가스 재고"), ("Factory Orders", "공장 주문"),
             ("Durable Goods", "내구재 주문"), ("Philly Fed", "필라델피아 연은 제조업"), ("Empire State", "뉴욕 연은 제조업"),
             ("Building Permits", "건축 허가"), ("Housing Starts", "주택 착공"), ("Pending Home Sales", "주택 판매 계약"),
             ("Existing Home Sales", "기존 주택 판매"), ("New Home Sales", "신규 주택 판매"), ("Prelim Nonfarm Productivity", "노동 생산성"),
             ("Unit Labor Costs", "단위 노동비용"), ("Industrial Production", "산업생산"), ("Challenger Job Cuts", "기업 감원 계획"),
             ("Bank Holiday", "휴장"), ("Speaks", "발언")]

_BANNED_UNTIL = 0.0                     # 바이낸스 418·429 받은 뒤 이 시각(monotonic)까지 안 부름
_REF_CACHE: dict[tuple[str, int], float] = {}
_UNIVERSE: dict = {"t": 0.0, "syms": []}


# ------------------------------------------------------------------ 시각
def last_us_close(now: datetime) -> datetime:
    """now 직전의 미국 정규장 마감(뉴욕 16:00, 주말 건너뜀 — 미국 공휴일은 모름 → 그날 마감가 = 전날 값이라 등락은 맞음)."""
    ny = now.astimezone(NY)
    d = ny.date() if ny.time() >= US_CLOSE else ny.date() - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return datetime.combine(d, US_CLOSE, NY)


def premarket_open(day: date) -> datetime:
    """한국 날짜 day 저녁의 미국 프리마켓 시작 (뉴욕 같은 날 04:00) — 한국 시각으로. 겨울 18:00 / 서머타임 17:00."""
    return datetime.combine(day, US_PRE_OPEN, NY).astimezone(KST)


def card_times(day: date) -> list[tuple[str, time]]:
    return [(SLOT_PRE, (premarket_open(day) + PRE_DELAY).time()), (SLOT_LATE, LATE_AT)]


def due_slot(day: date, tm: time, sent: set) -> Optional[str]:
    """지금 보낼 카드. 지난 때 중 가장 늦은 것 하나만 (늦게 켜져 둘 다 지났으면 19:40 만). 20:00 뒤엔 없음."""
    if tm >= SEND_UNTIL:
        return None
    passed = [s for s, at in card_times(day) if tm >= at]
    if not passed or passed[-1] in sent:
        return None
    return passed[-1]


# ------------------------------------------------------------------ 받기
def _json(url: str, ua: str = "Mozilla/5.0", timeout: int = 15, accept_json: bool = False):
    h = {"User-Agent": ua}
    if accept_json:
        h["Accept"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
        return json.load(r)


def _binance(path: str):
    global _BANNED_UNTIL
    if _time.monotonic() < _BANNED_UNTIL:
        raise RuntimeError("바이낸스 요청 쉬는 중 (418/429 받음)")
    try:
        return _json(f"{P.FAPI}/{path}", ua="kline-client")
    except urllib.error.HTTPError as e:
        if e.code in (418, 429):                 # IP 차단·과다 요청 → 15분 멈춤 (SOXL 가상 매매와 같은 IP)
            _BANNED_UNTIL = _time.monotonic() + 900
            logging.warning("저녁 미국 카드: 바이낸스 %s — 15분 쉼", e.code)
        raise


def universe() -> list[str]:
    """바이낸스 USDT 주식 선물 심볼 (12시간 캐시)."""
    if _UNIVERSE["syms"] and _time.time() - _UNIVERSE["t"] < 12 * 3600:
        return _UNIVERSE["syms"]
    d = _binance("exchangeInfo")
    syms = sorted(s["symbol"] for s in d["symbols"] if s.get("underlyingType") == "EQUITY" and s["status"] == "TRADING"
                  and s["symbol"].endswith("USDT"))
    _UNIVERSE.update(t=_time.time(), syms=syms)
    return syms


def binance_prices(symbols: list[str]) -> dict[str, float]:
    """지금 가격 — 전체를 한 번에 (ticker/price)."""
    _time.sleep(BINANCE_GAP)
    want = set(symbols)
    return {x["symbol"]: float(x["price"]) for x in _binance("ticker/price") if x["symbol"] in want}


def ref_prices(symbols: list[str], ref: datetime) -> dict[str, float]:
    """기준 시각(미국 마감) 가격 = 그 시각에 끝난 1시간봉 종가. us_bars 에 있으면 그것, 없으면 klines 1개씩 (0.5초 간격·시간 한도)."""
    ref_ms = int(ref.timestamp() * 1000)
    bar_t = ref_ms - 3_600_000
    out = {s: _REF_CACHE[(s, ref_ms)] for s in symbols if (s, ref_ms) in _REF_CACHE}
    need = [s for s in symbols if s not in out]
    if need:
        try:
            c = P.connect()
            try:
                rows = c.execute("SELECT symbol, close FROM us_bars WHERE t = ? AND symbol IN (SELECT unnest(?))", [bar_t, need]).fetchall()
            finally:
                c.close()
            out.update({s: float(v) for s, v in rows})
        except Exception:
            logging.warning("저녁 미국 카드: us_bars 읽기 실패 — 바이낸스에서 받음")
    start = _time.monotonic()
    for s in [s for s in symbols if s not in out]:
        if _time.monotonic() - start > BINANCE_BUDGET:
            logging.warning("저녁 미국 카드: 기준가 받기 시간 한도 — %s종목 빠짐", len([x for x in symbols if x not in out]))
            break
        _time.sleep(BINANCE_GAP)
        try:
            k = _binance(f"klines?symbol={s}&interval=1h&startTime={bar_t}&limit=1")
        except Exception as e:
            if _time.monotonic() < _BANNED_UNTIL:
                break
            logging.warning("저녁 미국 카드: %s 기준가 실패 %s", s, e)
            continue
        if k and int(k[0][0]) == bar_t:
            out[s] = float(k[0][4])
    for s, v in out.items():
        _REF_CACHE[(s, ref_ms)] = v
    return out


def binance_since(symbols: list[str], at: datetime) -> dict[str, float]:
    """at(15분 단위) 시각 가격 = 그 시각에 끝난 15분봉 종가. 몇 종목만 (0.5초 간격), 같은 시각은 메모리 캐시."""
    at_ms = int(at.timestamp() * 1000)
    bar_t = at_ms - 900_000
    out = {}
    for s in symbols:
        if (s, -at_ms) in _REF_CACHE:
            out[s] = _REF_CACHE[(s, -at_ms)]
            continue
        _time.sleep(BINANCE_GAP)
        try:
            k = _binance(f"klines?symbol={s}&interval=15m&startTime={bar_t}&limit=1")
        except Exception as e:
            if _time.monotonic() < _BANNED_UNTIL:
                break
            logging.warning("저녁 미국 카드: %s 15:30 가격 실패 %s", s, e)
            continue
        if k and int(k[0][0]) == bar_t:
            out[s] = _REF_CACHE[(s, -at_ms)] = float(k[0][4])
    return out


def yahoo_since(symbol: str, ref: datetime) -> Optional[dict]:
    """야후 15분봉으로 기준 시각 뒤 등락. 기준 뒤 봉이 없으면(금리처럼 정규장만) 일봉 전날 대비로 stale=True."""
    import requests
    r = requests.get(YAHOO.format(symbol), params={"range": "5d", "interval": "15m", "includePrePost": "true"},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    ts, cl = res.get("timestamp") or [], res["indicators"]["quote"][0]["close"]
    bars = [(t, c) for t, c in zip(ts, cl) if c is not None]
    if not bars:
        return None
    ref_s = ref.timestamp()
    before = [c for t, c in bars if t < ref_s]
    last_t, last = bars[-1]
    if before and last_t >= ref_s:
        return {"last": last, "ref": before[-1], "chg": last / before[-1] - 1, "diff": last - before[-1], "stale": False}
    _time.sleep(YAHOO_GAP)
    r = requests.get(YAHOO.format(symbol), params={"range": "5d", "interval": "1d"}, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    d = [c for c in res["indicators"]["quote"][0]["close"] if c is not None]
    if len(d) < 2:
        return None
    return {"last": d[-1], "ref": d[-2], "chg": d[-1] / d[-2] - 1, "diff": d[-1] - d[-2], "stale": True}


INDEXES = [("NQ=F", "나스닥100 선물"), ("ES=F", "S&P500 선물"), ("^VIX", "VIX"), ("^TNX", "미 10년 금리"), ("KRW=X", "달러/원")]


def fetch_indexes(ref: datetime) -> dict:
    out = {}
    for sym, name in INDEXES:
        try:
            v = yahoo_since(sym, ref)
            if v:
                out[name] = v
        except Exception as e:
            logging.warning("저녁 미국 카드: 야후 %s 실패 %s", sym, e)
        _time.sleep(YAHOO_GAP)
    return out


def direction(nq: Optional[float], es: Optional[float], flat: float = 0.003) -> str:
    v = [x for x in (nq, es) if x is not None]
    if not v:
        return "모름"
    if all(abs(x) < flat for x in v):
        return "보합"
    if all(x > 0 for x in v):
        return "상승"
    if all(x < 0 for x in v):
        return "하락"
    return "혼조"


def fetch_calendar(now: datetime, hours: int = 15) -> list[dict]:
    """미국(USD) 경제 지표 중요·보통, now ~ now+hours. faireconomy 주간 달력 (파일 캐시 3시간 — 그 사이트도 요청 한도 있음)."""
    data = None
    if os.path.exists(FF_CACHE) and _time.time() - os.path.getmtime(FF_CACHE) < 3 * 3600:
        data = json.load(open(FF_CACHE, encoding="utf-8"))
    if data is None:
        data = _json(FF_URL, ua=BROWSER_UA)
        json.dump(data, open(FF_CACHE, "w", encoding="utf-8"), ensure_ascii=False)
    return parse_calendar(data, now, hours)


def parse_calendar(data: list, now: datetime, hours: int = 15) -> list[dict]:
    end = now + timedelta(hours=hours)
    out = []
    for e in data:
        if e.get("country") != "USD" or e.get("impact") not in ("High", "Medium"):
            continue
        try:
            at = datetime.fromisoformat(e["date"]).astimezone(KST)
        except Exception:
            continue
        if now - timedelta(minutes=30) <= at <= end:
            out.append({"at": at, "title": e.get("title", ""), "ko": event_ko(e.get("title", "")), "impact": e["impact"],
                        "forecast": e.get("forecast") or "", "previous": e.get("previous") or ""})
    return sorted(out, key=lambda x: x["at"])


def event_ko(title: str) -> str:
    for k, ko in EVENTS_KO:
        if k.lower() in title.lower():
            return ko if ko not in ("발언",) else f"{title.replace(' Speaks', '')} 발언"
    return title


def _cap(s: str) -> float:
    try:
        return float(re.sub(r"[^\d.]", "", s or "") or 0)
    except ValueError:
        return 0.0


def fetch_earnings(day: date, universe_set: set) -> list[dict]:
    d = _json(EARN_URL.format(day.isoformat()), ua=BROWSER_UA, accept_json=True)
    return parse_earnings((d.get("data") or {}).get("rows") or [], universe_set)


def parse_earnings(rows: list, universe_set: set) -> list[dict]:
    out = []
    for r in rows:
        sym = (r.get("symbol") or "").upper()
        cap = _cap(r.get("marketCap"))
        if cap < MIN_CAP and f"{sym}USDT" not in universe_set:
            continue
        when = {"time-pre-market": "장 전", "time-after-hours": "장 뒤"}.get(r.get("time"), "시간 미정")
        out.append({"symbol": sym, "name": r.get("name", ""), "cap": cap, "when": when, "eps": r.get("epsForecast") or ""})
    return sorted(out, key=lambda x: -x["cap"])


def fetch_news(symbols: list[str], now: datetime) -> dict[str, list]:
    from kiwoom_trading.common import us_news
    names = us_news.company_names()
    since = now.astimezone(UTC).replace(tzinfo=None) - timedelta(hours=24)
    out = {}
    for s in symbols:
        tk = s.removesuffix("USDT")
        # 회사 이름만으로 찾으면 'Strategy' 같은 흔한 낱말에 엉뚱한 기사가 붙음 → 심볼도 같이 (12-03 시험: MSTR 에 영국 폭염 기사)
        q = f'"{us_news.clean_name(names[tk])}" ({tk} OR stock OR shares)' if tk in names else f"{tk} stock"
        try:
            items = [x for x in us_news.google_news(q, 1) if x[0] and x[0] >= since and not JUNK.search(x[1])]
        except Exception as e:
            logging.warning("저녁 미국 카드: 뉴스 %s 실패 %s", s, e)
            items = []
        items.sort(key=lambda x: (us_news.kind_of(x[1]) == "", -x[0].timestamp()))
        picked, seen = [], set()
        for ts, t, src, _ in items:
            key = re.sub(r"\W+", " ", t.lower())[:35]         # 같은 기사 여러 매체 → 하나
            if key in seen:
                continue
            seen.add(key)
            picked.append({"ts": ts, "title": t, "source": src, "kind": us_news.kind_of(t)})
            if len(picked) == 2:
                break
        out[s] = picked
        _time.sleep(NEWS_GAP)
    return out


# 시세 화면·옵션 종목 페이지 같은 기사 아닌 것
JUNK = re.compile(r"(stock price, news|price and chart|interactive stock chart|quote and history|quote & history|"
                  r"\b[A-Z]{1,5}\d{6}[CP]\d{8}\b|\b\d+(\.\d+)? (call|put)\b)", re.I)


# ------------------------------------------------------------------ 고르기
def label(sym: str) -> str:
    tk = sym.removesuffix("USDT")
    if tk in LEVERAGED:
        return f"{tk}({LEVERAGED[tk]})"
    return f"{tk} {KO[tk]}" if tk in KO and KO[tk] != tk else tk


def pick_movers(moves: dict[str, float], index_sym: str = P.INDEX) -> tuple[list, list]:
    q = moves.get(index_sym, 0.0)
    xs = [(s, m) for s, m in moves.items() if s.removesuffix("USDT") not in INVERSE and s not in (index_sym, "SPYUSDT")]
    up = [(s, m, m - q) for s, m in sorted(xs, key=lambda x: -x[1]) if m > 0][:TOP_UP]
    down = [(s, m, m - q) for s, m in sorted(xs, key=lambda x: x[1]) if m < 0][:TOP_DOWN]
    return up, down


def pair_rows(pairs: dict, moves: dict, shown: set) -> list[tuple[str, float, list, str]]:
    """짝 칸에 넣을 미국 종목: 확정 짝은 늘, 후보 짝은 ±5%↑ 또는 오른/내린 순위에 든 것. [(심볼, 등락, [(code,name,status)], 표시)]"""
    rows = []
    for s, krs in pairs.items():
        m = moves.get(s)
        has_fix = any(st == "확정" for _, _, st, _ in krs)
        if m is None:
            if has_fix:
                rows.append((s, None, krs, "확정"))
            continue
        if has_fix or abs(m) >= BIG or s in shown:
            rows.append((s, m, krs, "확정" if has_fix else "후보"))
    return sorted(rows, key=lambda r: (r[3] != "확정", -abs(r[1] or 0)))


def kr_targets(rows: list) -> list[tuple[str, str, str]]:
    """시세 볼 국장 종목 (확정 먼저, 미국 종목당 후보는 2개까지, 최대 KR_MAX). [(code, name, 미국 심볼)]"""
    out, seen = [], set()
    for s, m, krs, _ in rows:
        fixed = [k for k in krs if k[2] == "확정"]
        cands = [k for k in krs if k[2] != "확정"][: (0 if fixed else 2)]
        for code, name, st, corr in fixed + cands:
            if code not in seen:
                seen.add(code)
                out.append((code, name, s))
    return out[:KR_MAX]


def load_pairs() -> dict[str, list]:
    c = P.connect()
    try:
        rows = c.execute("""SELECT us_symbol, kr_code, kr_name, status, corr FROM pairs WHERE status IN ('후보', '확정')
                            ORDER BY us_symbol, status = '확정' DESC, corr DESC""").fetchall()
    finally:
        c.close()
    out: dict[str, list] = {}
    for us, code, name, st, corr in rows:
        out.setdefault(us, []).append((code, name, st, corr))
    return out


def gap_tag(us: float, kr_chg: Optional[float], kr_after: float) -> str:
    """⏱ 시차 표시. us = 미국 마감 뒤 등락, kr_chg = 국장 정규장 등락, kr_after = 애프터 정규장 종가 대비."""
    chg = kr_chg or 0.0
    day = (1 + chg) * (1 + kr_after) - 1            # 국장 하루 전체 (정규 + 애프터) — 미국 마감 뒤 움직임은 국장 낮에도 반영될 수 있음
    if us <= GAP_US_TURN and chg > 0 and kr_after >= 0:
        return "US 꺾임 — 넘기기 주의"
    if abs(us) >= GAP_KR_FLAT and us * day > 0 and abs(day) >= GAP_REFLECT * abs(us):
        return "KR 이미 반영"
    if abs(us) >= GAP_US_BIG and abs(kr_after) < GAP_KR_FLAT:
        return "KR 아직 반응 안 함"
    return ""


def gap_rows(data: dict) -> list[dict]:
    """⏱ 시차 순위: 확정 짝 + 미국 ±5%↑ 후보 짝. 차 = 미국 − 국장 애프터, 절댓값 큰 순 GAP_N 개."""
    moves = data.get("moves") or {}
    q = moves.get(P.INDEX, 0.0)
    kind = {s: k for s, _, _, k in data.get("pair_rows") or []}
    out = []
    for k in data.get("kr") or []:
        us = moves.get(k["us"])
        if us is None or k.get("after") is None:
            continue
        if kind.get(k["us"]) != "확정" and abs(us) < BIG:
            continue
        out.append({**k, "us_chg": us, "vs_q": us - q, "gap": us - k["after"], "kind": kind.get(k["us"], ""),
                    "tag": gap_tag(us, k.get("chg"), k["after"])})
    picked, per = [], {}
    for r in sorted(out, key=lambda r: -abs(r["gap"])):
        if per.get(r["us"], 0) < GAP_PER_US:
            per[r["us"]] = per.get(r["us"], 0) + 1
            picked.append(r)
    return picked[:GAP_N]


def semi_ref(semi: dict) -> tuple[Optional[str], Optional[float]]:
    for s in SEMI_REF:
        if s in semi:
            return s, semi[s]
    return None, None


def decouple_tag(kr_after: Optional[float], ref: Optional[float]) -> str:
    if kr_after is None or ref is None:
        return ""
    d = kr_after - ref
    if d <= -DECOUPLE:
        return "국장만 약함 (나스닥·반도체는 그대로)"
    if d >= DECOUPLE:
        return "국장만 버팀 (미국 반도체 밀림)"
    return ""


def night_items(data: dict) -> list[dict]:
    """📅 오늘 밤 일정 한 줄씩 (경제 지표 + 실적), 한국 시각과 20:00(국장 닫힘) 뒤인지. 실적 시간 미정은 at=None."""
    now = data["now"]
    close = datetime.combine(now.date(), SEND_UNTIL, KST)
    pairs = data.get("pairs") or {}
    out = []
    for e in data.get("events") or []:
        fx = " · ".join(x for x in (f"예상 {e['forecast']}" if e["forecast"] else "", f"이전 {e['previous']}" if e["previous"] else "") if x)
        big = e["impact"] == "High" and any(k.lower() in e["title"].lower() for k in HIGH_KEYS)
        out.append({"at": e["at"], "text": f"{e['at']:%H:%M} {'🔴' if e['impact'] == 'High' else '🟠'} {e['ko']}" + (f" ({fx})" if fx else ""),
                    "short": f"{e['at']:%H:%M} {e['ko']}", "big": big, "event": True})
    ea = data.get("earnings") or []
    d0 = data.get("earn_day") or now.astimezone(NY).date()
    when_at = {"장 전": datetime.combine(d0, time(7, 0), NY).astimezone(KST), "장 뒤": datetime.combine(d0, time(16, 5), NY).astimezone(KST)}
    for when in ("장 전", "장 뒤", "시간 미정"):
        xs = [e for e in ea if e["when"] == when][:8]
        if not xs:
            continue
        at = when_at.get(when)
        span = "" if at is None else (f" {at:%H}~{(at + timedelta(hours=2)):%H}시" if when == "장 전" else f" {at:%H}시 무렵")
        nm = [f"{e['symbol']}{'(' + KO[e['symbol']] + ')' if e['symbol'] in KO else ''}" for e in xs]
        bigs = [n for e, n in zip(xs, nm) if e["cap"] >= MEGA_CAP or f"{e['symbol']}USDT" in pairs]
        out.append({"at": at, "text": f"실적 {when}{span}: " + ", ".join(nm),
                    "short": (f"{at:%H:%M} " + "·".join(bigs) + " 실적") if at and bigs else "", "big": bool(at and bigs),
                    "event": False})
    for x in out:
        x["after_close"] = x["at"] is not None and x["at"] >= close
    return sorted(out, key=lambda x: (x["at"] is None, x["at"] or close))


# ------------------------------------------------------------------ 모으기 (네트워크, 스캐너에선 뒤쪽 스레드)
def gather(now: datetime, pairs: Optional[dict] = None) -> dict:
    ref = last_us_close(now)
    data: dict = {"now": now, "ref": ref, "errors": {}}
    try:
        data["indexes"] = fetch_indexes(ref)
    except Exception as e:
        data["indexes"], data["errors"]["indexes"] = {}, str(e)
    try:
        pairs = pairs if pairs is not None else load_pairs()
    except Exception as e:
        pairs, data["errors"]["pairs"] = {}, str(e)
    data["pairs"] = pairs
    moves: dict[str, float] = {}
    try:
        syms = universe()
        now_px = binance_prices(syms)
        data["_px"] = now_px
        ref_px = ref_prices(syms, ref)
        moves = {s: now_px[s] / ref_px[s] - 1 for s in syms if s in now_px and ref_px.get(s)}
        data["binance_n"] = (len(syms), len(moves))
    except Exception as e:
        data["errors"]["binance"] = str(e)
    data["moves"] = moves
    up, down = pick_movers(moves) if moves else ([], [])
    data["up"], data["down"] = up, down
    shown = {s for s, _, _ in up + down}
    data["pair_rows"] = pair_rows(pairs, moves, shown) if pairs else []
    # 뉴스: 확정 짝 ±3%↑ → 오른 3·내린 2 → 후보 짝 ±5%↑ 순서로 6종목
    rows_ = data["pair_rows"]
    cand = [(s, abs(m)) for s, m, _, k in rows_ if k == "확정" and m is not None and abs(m) >= 0.03]
    cand += [(s, abs(x)) for s, _, x in up[:3] + down[:2]]
    cand += [(s, abs(m)) for s, m, _, k in rows_ if k != "확정" and m is not None and abs(m) >= BIG]
    try:
        from kiwoom_trading.common import us_news
        known = us_news.company_names()
    except Exception:
        known = {}
    picks: list[str] = []
    for s, _ in cand:
        tk = s.removesuffix("USDT")
        if s not in picks and tk not in LEVERAGED and (tk in known or not known):   # ETF·레버리지는 회사 이름이 없어 엉뚱한 기사만 나옴 → 뺌
            picks.append(s)
    try:
        data["news"] = fetch_news(picks[:NEWS_N], now) if picks else {}
    except Exception as e:
        data["news"], data["errors"]["news"] = {}, str(e)
    # 🏭 대형주 따로 놀기: 국장 정규장 마감(15:30) 뒤 미국 반도체·나스닥 움직임 (국장 애프터와 같은 시간대)
    kr_close = datetime.combine(now.date(), KR_CLOSE, KST)
    data["kr_close"] = kr_close
    if now > kr_close:
        try:
            syms = [s for s in SEMI_SHOW + (P.INDEX,) if s in set(_UNIVERSE["syms"])]
            now_px = data.get("_px") or (binance_prices(syms) if syms else {})
            base = binance_since(syms, kr_close)
            data["semi"] = {s: now_px[s] / base[s] - 1 for s in syms if s in now_px and base.get(s)}
        except Exception as e:
            data["semi"], data["errors"]["semi"] = {}, str(e)
        try:
            v = yahoo_since("NQ=F", kr_close)
            data["nq_kr"] = None if not v or v["stale"] else v["chg"]
        except Exception as e:
            data["nq_kr"] = None
            logging.warning("저녁 미국 카드: 야후 NQ=F 15:30 뒤 실패 %s", e)
    try:
        data["events"] = fetch_calendar(now)
    except Exception as e:
        data["events"], data["errors"]["events"] = [], str(e)
    try:
        us_day = now.astimezone(NY).date() if now.astimezone(NY).time() < US_CLOSE else now.astimezone(NY).date() + timedelta(days=1)
        data["earn_day"] = us_day
        data["earnings"] = fetch_earnings(us_day, set(_UNIVERSE["syms"]))
    except Exception as e:
        data["earnings"], data["errors"]["earnings"] = [], str(e)
    return data


def add_kr(data: dict, market, value_top=()) -> None:
    """🇰🇷 짝 국장 종목: 정규장 등락(KRX) + 애프터 종가 대비(통합 _AL). 키움 시세 — 스캐너 본 스레드에서."""
    targets = kr_targets(data.get("pair_rows") or [])
    data["kr"] = []
    if market is None or not targets:
        if market is None:
            data["errors"]["kr"] = "키움 시세 연결 없음"
        return
    rank = {r.code: r for r in value_top or ()}
    for code, name, us in targets:
        try:
            r = rank.get(code)
            if r is not None and r.price and r.change_rate is not None:
                close, chg = float(r.price), r.change_rate
            else:
                k = market.quote(code, integrated=False)
                if not k or not k.price:
                    continue
                close, chg = float(k.price), (k.price / k.base_price - 1) if k.base_price else None
            a = market.quote(code, integrated=True)
            after = (a.price / close - 1) if a and a.price and close else None
            data["kr"].append({"code": code, "name": name, "us": us, "close": close, "chg": chg, "after": after,
                               "after_px": a.price if a else None})
        except Exception as e:
            logging.warning("저녁 미국 카드: %s 시세 실패 %s", code, e)


def add_bigcaps(data: dict, market, value_top=()) -> None:
    """🏭 대형주 애프터(정규장 종가 대비). 짝 칸에서 이미 받은 종목은 다시 안 받음. 키움 시세 — 본 스레드."""
    data["bigcap"] = []
    if market is None:
        return
    have = {k["code"]: k for k in data.get("kr") or []}
    rank = {r.code: r for r in value_top or ()}
    for code, name in BIGCAPS:
        try:
            if code in have:
                k = have[code]
                data["bigcap"].append({"code": code, "name": name, "chg": k["chg"], "after": k["after"]})
                continue
            r = rank.get(code)
            if r is not None and r.price and r.change_rate is not None:
                close, chg = float(r.price), r.change_rate
            else:
                q = market.quote(code, integrated=False)
                if not q or not q.price:
                    continue
                close, chg = float(q.price), (q.price / q.base_price - 1) if q.base_price else None
            a = market.quote(code, integrated=True)
            data["bigcap"].append({"code": code, "name": name, "chg": chg,
                                   "after": (a.price / close - 1) if a and a.price and close else None})
        except Exception as e:
            logging.warning("저녁 미국 카드: 대형주 %s 시세 실패 %s", code, e)


# ------------------------------------------------------------------ 글
def _p(x: Optional[float]) -> str:
    return "—" if x is None else f"{x * 100:+.1f}%"


def _short(t: str, n: int = 80) -> str:
    return t if len(t) <= n else t[: n - 1] + "…"


def compose(data: dict, slot: str = "") -> str:
    now, ref = data["now"], data["ref"]
    ny = now.astimezone(NY)
    pre = premarket_open(now.date())
    phase = ("미국 프리마켓 진행 중" if ny.time() >= US_PRE_OPEN and ny.weekday() < 5 and ny.time() < time(9, 30)
             else "미국 정규장 진행 중" if time(9, 30) <= ny.time() < US_CLOSE and ny.weekday() < 5 else "미국 장 쉬는 시간")
    err = data.get("errors", {})
    L = [f"{TAG} {now:%m-%d %H:%M}" + (f" ({slot})" if slot else ""),
         f"기준: 미국 정규장 마감 {ref.astimezone(KST):%m-%d %H:%M} 뒤 · {phase} (뉴욕 {ny:%H:%M}, 프리마켓 시작 {pre:%H:%M})"]
    night = night_items(data)
    big_night = [x["short"] for x in night if x["after_close"] and x["big"]]
    if big_night:
        L.append("⚠️ 국장 닫힌 뒤 큰 일정: " + " · ".join(big_night))
    ix = data.get("indexes") or {}
    nq, es = (ix.get("나스닥100 선물") or {}).get("chg"), (ix.get("S&P500 선물") or {}).get("chg")
    qqq = (data.get("moves") or {}).get(P.INDEX)
    spy = (data.get("moves") or {}).get("SPYUSDT")
    src = ""
    if nq is None and es is None and (qqq is not None or spy is not None):
        nq, es, src = qqq, spy, " (야후 못 받아 바이낸스 QQQ·SPY)"
    L.append(f"\n📊 지수·시장 — {direction(nq, es)}{src}")
    if ix or qqq is not None:
        a = [f"나스닥100 선물 {_p(nq)}", f"S&P500 선물 {_p(es)}"]
        if qqq is not None and not src:
            a.append(f"QQQ(바이낸스) {_p(qqq)}")
        L.append(" " + " · ".join(a))
        b = []
        if "VIX" in ix:
            v = ix["VIX"]
            b.append(f"VIX {v['last']:.1f} ({_p(v['chg'])}{', 전날' if v['stale'] else ''})")
        if "미 10년 금리" in ix:
            v = ix["미 10년 금리"]
            b.append(f"미 10년 {v['last']:.2f}% ({v['diff'] * 100:+.1f}bp{', 전날' if v['stale'] else ''})")
        if "달러/원" in ix:
            v = ix["달러/원"]
            b.append(f"달러/원 {v['last']:,.1f} ({_p(v['chg'])})")
        if b:
            L.append(" " + " · ".join(b))
    else:
        L.append(" 못 받음" + (f" ({err.get('indexes', '')[:60]})" if err.get("indexes") else ""))
    moves = data.get("moves") or {}
    pairs = data.get("pairs") or {}
    if not moves:
        L.append(f"\n🔥 종목별 움직임 — 못 받음 (바이낸스: {err.get('binance', '자료 없음')[:60]})")
    else:
        n_all, n_ok = data.get("binance_n", (len(moves), len(moves)))
        L.append(f"\n🔥 오른 종목 (마감 뒤 · 나스닥 대비, 바이낸스 {n_ok}/{n_all}종목)")
        for s, m, x in data["up"]:
            L.append(f" {label(s)} {_p(m)} ({x * 100:+.1f}%p){' 🔗' if s in pairs else ''}")
        L.append("🧊 내린 종목")
        for s, m, x in data["down"]:
            L.append(f" {label(s)} {_p(m)} ({x * 100:+.1f}%p){' 🔗' if s in pairs else ''}")
    rows = data.get("pair_rows") or []
    if rows:
        L.append("\n🔗 짝 미국 종목 (확정 = 늘 · 후보 = ±5%↑·순위 든 것)")
        for s, m, krs, kind in rows:
            names = [n for _, n, st, _ in krs if st == "확정"] if kind == "확정" else [n for _, n, _, _ in krs[:2]]
            L.append(f" {'✅' if kind == '확정' else '·'} {label(s)} {_p(m)} → {', '.join(names)}")
    elif err.get("pairs"):
        L.append("\n🔗 짝 — 못 받음")
    kr = data.get("kr")
    gaps = gap_rows(data)
    if gaps:
        L.append("\n⏱ 미국 짝 ↔ 국장 짝 시차 (미국 마감 뒤·나스닥 대비 ↔ 국장 정규·애프터, 차 = 미국 − 애프터)")
        icon = {"KR 아직 반응 안 함": "🟢", "KR 이미 반영": "✔️", "US 꺾임 — 넘기기 주의": "⚠️"}
        for g in gaps:
            L.append(f" {icon.get(g['tag'], '·')} {g['us'].removesuffix('USDT')} {_p(g['us_chg'])}({g['vs_q'] * 100:+.1f}%p) ↔ {g['name']} "
                     f"정규 {_p(g['chg'])}·애프터 {_p(g['after'])} | 차 {g['gap'] * 100:+.1f}%p" + (f" {g['tag']}" if g["tag"] else ""))
    in_gap = {g["code"] for g in gaps}
    rest = [k for k in kr or [] if k["code"] not in in_gap and k["code"] not in dict(BIGCAPS)]   # 대형주는 🏭 칸에
    if rest:
        L.append(f"\n🇰🇷 {'나머지 ' if gaps else ''}짝 국장 종목 (정규장 등락 → 애프터 종가 대비)")
        for k in rest:
            mark = "" if k["after"] is None else (" ✅지킴" if k["after"] >= 0 else " ⚠️종가 아래")
            L.append(f" {k['name']} 정규 {_p(k['chg'])} → 애프터 {_p(k['after'])}{mark} ({k['us'].removesuffix('USDT')} {_p(moves.get(k['us']))})")
    elif rows and not kr:
        L.append(f"\n🇰🇷 짝 국장 종목 — 못 받음 ({err.get('kr', '시세 없음')})")
    # 🏭 대형주 따로 놀기
    bc, semi = data.get("bigcap"), data.get("semi") or {}
    if bc is not None or semi:
        rs, rv = semi_ref(semi)
        L.append(f"\n🏭 대형주 따로 놀기 (15:30 정규장 마감 뒤, 미국 반도체 기준 {rs.removesuffix('USDT') if rs else '없음'})")
        us_l = [f"나스닥100 선물 {_p(data.get('nq_kr'))}"] if data.get("nq_kr") is not None else (
            [f"QQQ {_p(semi[P.INDEX])}"] if P.INDEX in semi else [])
        us_l += [f"{s.removesuffix('USDT')} {_p(semi[s])}" for s in SEMI_SHOW if s in semi]
        L.append(" 미국: " + (" · ".join(us_l) if us_l else f"못 받음 ({err.get('semi', '자료 없음')[:40]})"))
        if not bc:
            L.append(f" 국장: 못 받음 ({err.get('kr', '시세 없음')})")
        for b in bc or []:
            t = decouple_tag(b["after"], rv)
            d = "" if b["after"] is None or rv is None else f" ({(b['after'] - rv) * 100:+.1f}%p)"
            L.append(f" {'⚠️ ' if t else ''}{b['name']} 정규 {_p(b['chg'])}·애프터 {_p(b['after'])}{d}" + (f" {t}" if t else ""))
    news = data.get("news") or {}
    L.append("\n📰 뉴스 (24시간, 구글 뉴스)")
    if not news and err.get("news"):
        L.append(" 못 받음")
    for s, items in news.items():
        if not items:
            L.append(f" {label(s)} — 기사 없음")
            continue
        for it in items:
            L.append(f" {label(s)} {'[' + it['kind'] + '] ' if it['kind'] else ''}{_short(it['title'])} ({it['source']}, "
                     f"{(it['ts'] + timedelta(hours=9)):%H:%M})")
    if not news and not err.get("news"):
        L.append(" 볼 종목 없음")
    L.append("\n📅 오늘 밤 (한국 시각)")
    if err.get("events"):
        L.append(" 경제 지표 못 받음")
    elif not data.get("events"):
        L.append(" 경제 지표: 중요·보통 일정 없음")
    if err.get("earnings"):
        L.append(" 실적 발표 못 받음")
    elif data.get("earnings") is not None and not data.get("earnings"):
        L.append(f" 실적: {data.get('earn_day', '')} 큰 회사 발표 없음")
    ev_n = 0
    for head, xs in ((" 20:00 전 (애프터에서 대응 가능)", [x for x in night if x["at"] is not None and not x["after_close"]]),
                     (" 🌃 국장 닫힌 뒤 — 대응 불가", [x for x in night if x["after_close"]]),
                     (" 시간 미정", [x for x in night if x["at"] is None])):
        if not xs:
            continue
        L.append(head)
        for x in xs:
            if x["event"]:
                ev_n += 1
                if ev_n > 10:
                    continue
            L.append(f"  {x['text']}")
    return "\n".join(L)


def record(conn, day: date, slot: str, data: dict, text: str) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS us_evening_cards (date DATE, slot VARCHAR, ts TIMESTAMP, ref_close TIMESTAMP,
                    direction VARCHAR, nq DOUBLE, es DOUBLE, data VARCHAR, text VARCHAR, PRIMARY KEY (date, slot))""")
    ix = data.get("indexes") or {}
    nq, es = (ix.get("나스닥100 선물") or {}).get("chg"), (ix.get("S&P500 선물") or {}).get("chg")
    keep = {"indexes": ix, "qqq": (data.get("moves") or {}).get(P.INDEX), "up": data.get("up"), "down": data.get("down"),
            "pairs": [(s, m, kind) for s, m, _, kind in data.get("pair_rows") or []], "kr": data.get("kr"),
            "news": data.get("news"), "events": data.get("events"), "earnings": data.get("earnings"), "errors": data.get("errors"),
            "moves": data.get("moves"), "gaps": gap_rows(data), "bigcap": data.get("bigcap"), "semi": data.get("semi"),
            "nq_kr": data.get("nq_kr")}
    conn.execute("INSERT OR REPLACE INTO us_evening_cards VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 [day, slot, data["now"].replace(tzinfo=None), data["ref"].astimezone(KST).replace(tzinfo=None),
                  direction(nq, es), nq, es, json.dumps(keep, ensure_ascii=False, default=str), text])


# ------------------------------------------------------------------ 스캐너 연결
class UsEveningCard:
    """run_intraday books 에 끼워 tick(now, value_top). 받기(네트워크·바이낸스 기준가)는 뒤쪽 스레드, 키움 시세·기록·보내기는 본 스레드."""

    def __init__(self, store, market, today: date, notify: Optional[Callable[[str], object]] = None) -> None:
        self.conn = store.conn
        self.market = market
        self.today = today
        self.notify = notify or (lambda text: None)
        self.sent: set[str] = set()
        try:
            self.conn.execute("""CREATE TABLE IF NOT EXISTS us_evening_cards (date DATE, slot VARCHAR, ts TIMESTAMP, ref_close TIMESTAMP,
                    direction VARCHAR, nq DOUBLE, es DOUBLE, data VARCHAR, text VARCHAR, PRIMARY KEY (date, slot))""")
            self.sent = {r[0] for r in self.conn.execute("SELECT slot FROM us_evening_cards WHERE date = ?", [today]).fetchall()}
        except Exception:
            logging.exception("저녁 미국 카드: 기록 표 준비 실패")
        self.job: Optional[tuple[str, threading.Thread, dict]] = None
        logging.info("저녁 미국 카드: %s", ", ".join(f"{s} {t:%H:%M}" for s, t in card_times(today)))

    def tick(self, now: datetime, value_top=()) -> None:
        if self.job is not None:
            slot, th, box = self.job
            if th.is_alive():
                return
            self.job = None
            self._finish(slot, box, value_top)
            return
        slot = due_slot(self.today, now.time(), self.sent)
        if slot is None:
            return
        self.sent.add(slot)
        box: dict = {}

        def run() -> None:
            try:
                box["data"] = gather(now)
            except Exception as e:
                logging.exception("저녁 미국 카드: 모으기 실패")
                box["error"] = str(e)

        th = threading.Thread(target=run, name="us-evening", daemon=True)
        th.start()
        self.job = (slot, th, box)
        logging.info("저녁 미국 카드(%s) 모으기 시작", slot)

    def _finish(self, slot: str, box: dict, value_top) -> None:
        data = box.get("data")
        if data is None:
            self.notify(f"{TAG} ({slot}) — 자료 받기 실패 ({box.get('error', '')[:80]}), 로그 확인")
            return
        try:
            add_kr(data, self.market, value_top)
        except Exception:
            logging.exception("저녁 미국 카드: 국장 시세 실패")
        try:
            add_bigcaps(data, self.market, value_top)
        except Exception:
            logging.exception("저녁 미국 카드: 대형주 시세 실패")
        text = compose(data, slot)
        try:
            record(self.conn, self.today, slot, data, text)
        except Exception:
            logging.exception("저녁 미국 카드: 기록 실패")
        self.notify(text)
        logging.info("저녁 미국 카드(%s) 보냄 %s자 · 못 받은 원천 %s", slot, len(text), list(data.get("errors", {})) or "없음")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="지금 카드 출력만 (안 보냄·기록 안 함)")
    ap.add_argument("--no-kr", action="store_true", help="키움 국장 시세 안 봄")
    args = ap.parse_args()
    if not args.dry_run:
        ap.error("지금은 --dry-run 만 지원 (보내기는 장중 스캐너가 함)")
    now = datetime.now(KST)
    t0 = _time.monotonic()
    data = gather(now)
    mkt = None
    if not args.no_kr:
        try:
            from kiwoom_trading.ingestion.collectors.daily_backfill import build_client
            from kiwoom_trading.screener.market_data import KiwoomMarket
            mkt = KiwoomMarket(build_client())
        except Exception as e:
            logging.warning("키움 연결 실패 %s", e)
    add_kr(data, mkt)
    add_bigcaps(data, mkt)
    print(compose(data, "시험"))
    print(f"\n[걸린 시간 {_time.monotonic() - t0:.0f}초 · 못 받은 원천: {data.get('errors') or '없음'}]")
