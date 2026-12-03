"""🇺🇸↔🇰🇷 미국·한국 종목 커플 데이터베이스 (2026-12-03 사용자: '미국 시장, 한국 시장 종목 커플 또는 테마를 잘 데이터베이스화 해서
해당 미국 주식이 전날 상승을 하면 커플링된 한국 시장 종목을 종가 베팅하는 전략으로').

DB: data/us_kr_pairs.duckdb
  us_bars   (symbol, t, close)                       미국 종목 1시간봉 (바이낸스 USDT 무기한 주식 선물 — 24시간·공개 시세, 키 없음)
  pairs     (us_symbol, kr_code, kr_name, theme, corr, beta, n, hit, source, evidence, status, updated)
            source: '데이터'(자동 계산) / '근거'(기사·리포트로 확인) · status: '후보' / '확정' / '제외'
  themes    (theme, us_symbols, kr_codes, note)       커플 묶음 이름 (예: 연료전지 = BE ↔ 비나텍·두산퓨얼셀)

커플 찾기 (build):
  국장 하루 등락 r_kr(D) = 일봉 종가 D / D−1 − 1 (daily_ohlcv), 미국 r_us(D) = 선물 가격 D 08:00 / D−1 08:00 − 1 (한국 시각, 미국 밤 장 포함)
  둘 다 나스닥(QQQUSDT) 같은 구간 등락으로 회귀해 뺀 나머지(시장 전체 영향을 뺀 움직임)끼리 상관 = corr.
  국장 종목: 최근 60일 평균 대금 30억↑, 함께 있는 날 ≥ 60. corr ≥ 0.35 이고 그 국장 종목의 상위 3개 미국 짝만 '후보'로 저장.
  hit = 미국 종목 ±5%↑ 밤 다음 날 국장 종목이 같은 방향으로 끝난 비율.
실행: python -m kiwoom_trading.common.us_kr_pairs build   /   show [미국심볼|국장코드]
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from datetime import datetime

import duckdb
import numpy as np
import pandas as pd

from kiwoom_trading.common.daily_store import DEFAULT_DB_PATH, PROJECT_ROOT

DB = os.path.join(PROJECT_ROOT, "data", "us_kr_pairs.duckdb")
FAPI = "https://fapi.binance.com/fapi/v1"
INDEX = "QQQUSDT"
MIN_CORR, MIN_DAYS, TOP_PER_KR, MIN_VALUE = 0.35, 60, 3, 30e8
BIG_MOVE = 0.05

SCHEMA = """
CREATE TABLE IF NOT EXISTS us_bars (symbol VARCHAR, t BIGINT, close DOUBLE, PRIMARY KEY (symbol, t));
CREATE TABLE IF NOT EXISTS pairs (us_symbol VARCHAR, kr_code VARCHAR, kr_name VARCHAR, theme VARCHAR, corr DOUBLE, beta DOUBLE,
    n INTEGER, hit DOUBLE, source VARCHAR, evidence VARCHAR, status VARCHAR, updated TIMESTAMP, PRIMARY KEY (us_symbol, kr_code));
CREATE TABLE IF NOT EXISTS themes (theme VARCHAR PRIMARY KEY, us_symbols VARCHAR, kr_codes VARCHAR, note VARCHAR);
"""


def connect(read_only: bool = False):
    c = duckdb.connect(DB, read_only=read_only)
    if not read_only:
        c.execute(SCHEMA)
    return c


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "kline-client"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def us_symbols() -> list[str]:
    d = _get(f"{FAPI}/exchangeInfo")
    return sorted(s["symbol"] for s in d["symbols"] if s.get("underlyingType") == "EQUITY" and s["status"] == "TRADING"
                  and s["symbol"].endswith("USDT"))


def update_bars(c, symbols: list[str]) -> None:
    """1시간봉 이어 받기 (끝난 봉만)."""
    now = int(time.time() * 1000)
    for s in symbols:
        last = c.execute("SELECT max(t) FROM us_bars WHERE symbol = ?", [s]).fetchone()[0]
        start = (last + 3_600_000) if last else 1_700_000_000_000
        rows = []
        while True:
            try:
                d = _get(f"{FAPI}/klines?symbol={s}&interval=1h&limit=1500&startTime={start}")
            except Exception as e:
                print("받기 실패", s, e, file=sys.stderr)
                if "418" in str(e) or "429" in str(e):      # 바이낸스 IP 차단·과다 요청 → 바로 멈춤 (SOXL 가상 매매도 같은 IP)
                    return
                break
            if not d:
                break
            rows += [(s, int(k[0]), float(k[4])) for k in d if int(k[0]) + 3_600_000 <= now]
            start = int(d[-1][0]) + 3_600_000
            if len(d) < 1500:
                break
            time.sleep(0.5)
        time.sleep(0.5)
        if rows:
            df = pd.DataFrame(rows, columns=["symbol", "t", "close"])
            c.execute("INSERT OR REPLACE INTO us_bars SELECT * FROM df")


def us_daily(c, symbols, days: list) -> pd.DataFrame:
    """국장 날짜별 미국 등락: D 08:00(KST) / D−1 08:00 − 1. 열 = 심볼, 행 = 국장 날짜."""
    df = c.execute("SELECT symbol, t, close FROM us_bars WHERE symbol IN (SELECT unnest(?))", [list(symbols)]).df()
    df["kst"] = pd.to_datetime(df.t, unit="ms") + pd.Timedelta(hours=9)
    px = df.pivot(index="kst", columns="symbol", values="close").sort_index()
    out = {}
    for i in range(1, len(days)):
        a = pd.Timestamp(days[i - 1]) + pd.Timedelta(hours=8)
        b = pd.Timestamp(days[i]) + pd.Timedelta(hours=8)
        pa, pb = px[px.index <= a].iloc[-1:] if (px.index <= a).any() else None, px[px.index <= b].iloc[-1:] if (px.index <= b).any() else None
        if pa is None or pb is None or pa.index[0] < a - pd.Timedelta(hours=72):
            continue
        out[days[i]] = pb.iloc[0].values / pa.iloc[0].values - 1
    return pd.DataFrame(out, index=px.columns).T


def kr_daily(days_back: int = 200) -> tuple[pd.DataFrame, dict, dict]:
    k = duckdb.connect(DEFAULT_DB_PATH, read_only=True)
    df = k.execute("""SELECT d.code, d.date, d.close, d.value, s.name FROM daily_ohlcv d JOIN stocks s USING (code)
                      WHERE d.date >= current_date - ?::INTEGER AND right(d.code, 1) = '0'""", [days_back]).df()
    k.close()
    names = dict(zip(df.code, df.name))
    piv = df.pivot(index="date", columns="code", values="close").sort_index()
    val = df.pivot(index="date", columns="code", values="value").sort_index().tail(60).mean()
    ret = piv.pct_change(fill_method=None).iloc[1:]
    return ret, names, val.to_dict()


def _resid(y: np.ndarray, x: np.ndarray) -> np.ndarray:
    m = ~np.isnan(y) & ~np.isnan(x)
    out = np.full_like(y, np.nan)
    if m.sum() < 10:
        return out
    b = np.polyfit(x[m], y[m], 1)
    out[m] = y[m] - np.polyval(b, x[m])
    return out


def build() -> pd.DataFrame:
    c = connect()
    syms = us_symbols()
    update_bars(c, syms)
    kr, names, val = kr_daily()
    days = [d for d in kr.index]
    us = us_daily(c, syms, days)
    common = [d for d in kr.index if d in us.index]
    kr, us = kr.loc[common], us.loc[common]
    q = us[INDEX].values.astype(float)
    liquid = [code for code in kr.columns if val.get(code, 0) >= MIN_VALUE]
    KR = np.column_stack([_resid(kr[code].values.astype(float), q) for code in liquid])
    US = np.column_stack([_resid(us[s].values.astype(float), q) for s in us.columns if s != INDEX])
    us_cols = [s for s in us.columns if s != INDEX]
    rows = []
    for j, code in enumerate(liquid):
        y = KR[:, j]
        cand = []
        for i, s in enumerate(us_cols):
            x = US[:, i]
            m = ~np.isnan(x) & ~np.isnan(y)
            if m.sum() < MIN_DAYS:
                continue
            r = np.corrcoef(x[m], y[m])[0, 1]
            if r >= MIN_CORR:
                raw_x, raw_y = us[s].values[m].astype(float), kr[code].values[m].astype(float)
                big = np.abs(raw_x) >= BIG_MOVE
                hit = float(np.mean(np.sign(raw_x[big]) == np.sign(raw_y[big]))) if big.sum() >= 5 else np.nan
                beta = float(np.polyfit(x[m], y[m], 1)[0])
                cand.append((s, code, names.get(code, code), r, beta, int(m.sum()), hit))
        rows += sorted(cand, key=lambda z: -z[3])[:TOP_PER_KR]
    now = datetime.now()
    for s, code, name, r, beta, n, hit in rows:
        old = c.execute("SELECT source, evidence, status, theme FROM pairs WHERE us_symbol = ? AND kr_code = ?", [s, code]).fetchone()
        src, ev, st, th = old if old else ("데이터", "", "후보", "")
        c.execute("INSERT OR REPLACE INTO pairs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  [s, code, name, th, float(r), beta, n, None if np.isnan(hit) else hit, src, ev, st, now])
    out = c.execute("SELECT * FROM pairs ORDER BY corr DESC").df()
    c.close()
    return out


def coupled(us_symbol: str, min_status: tuple = ("후보", "확정")) -> list[tuple[str, str, float]]:
    c = connect(read_only=True)
    rows = c.execute("SELECT kr_code, kr_name, corr FROM pairs WHERE us_symbol = ? AND status IN (SELECT unnest(?)) ORDER BY corr DESC",
                     [us_symbol, list(min_status)]).fetchall()
    c.close()
    return rows


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
    if cmd == "build":
        df = build()
        print(f"커플 후보 {len(df)}쌍 (미국 {df.us_symbol.nunique()} · 국장 {df.kr_code.nunique()})")
    c = connect(read_only=True)
    q = "SELECT us_symbol, kr_code, kr_name, round(corr,2) corr, round(hit,2) hit, n, status, source FROM pairs"
    arg = sys.argv[2] if len(sys.argv) > 2 else None
    df = c.execute(q + (" WHERE us_symbol = ? OR kr_code = ?" if arg else "") + " ORDER BY corr DESC LIMIT 60", [arg, arg] if arg else []).df()
    print(df.to_string(index=False))
