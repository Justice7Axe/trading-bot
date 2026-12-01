"""바이낸스 주식 선물(TradFi) 5분봉·펀딩 받기 — 과거 차트에서 먹히는 전략 찾기(2026-11-30 사용자 '과거 차트를 보고 먹힐만한 매매 전략을 찾아봐')."""
from __future__ import annotations

import csv
import json
import os
import time
import urllib.request
from zoneinfo import ZoneInfo

import numpy as np

from kiwoom_trading.common.daily_store import PROJECT_ROOT

FAPI = "https://fapi.binance.com/fapi/v1"
OUT = os.path.join(PROJECT_ROOT, "data", "research", "edge_search")
NY = ZoneInfo("America/New_York")
BASKET = ["SOXLUSDT", "NVDAUSDT", "AMDUSDT", "MUUSDT", "TSMUSDT", "AVGOUSDT", "SNDKUSDT", "INTCUSDT",
          "TSLAUSDT", "MSTRUSDT", "QQQUSDT", "PLTRUSDT", "COINUSDT", "HOODUSDT"]


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "kline-client"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def load(sym: str, interval: str = "5m") -> dict:
    """{t,o,h,l,c,v} numpy 배열. 캐시 이어 받기, 끝난 봉만."""
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, f"{sym}_{interval}.csv")
    rows = []
    if os.path.exists(path):
        with open(path) as f:
            rows = [list(map(float, r)) for r in list(csv.reader(f))[1:]]
    ms = {"5m": 300_000, "1h": 3_600_000}[interval]
    start = int(rows[-1][0]) + ms if rows else 1700000000000
    now = int(time.time() * 1000)
    new = []
    while True:
        d = _get(f"{FAPI}/klines?symbol={sym}&interval={interval}&limit=1500&startTime={start}")
        if not d:
            break
        new += [[float(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])] for k in d]
        start = int(d[-1][0]) + ms
        if len(d) < 1500:
            break
        time.sleep(0.2)
    new = [r for r in new if r[0] + ms <= now]
    if new:
        rows += new
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t", "o", "h", "l", "c", "v"])
            w.writerows([[int(r[0])] + r[1:] for r in rows])
    a = np.array(rows)
    return {"t": a[:, 0].astype(np.int64), "o": a[:, 1], "h": a[:, 2], "l": a[:, 3], "c": a[:, 4], "v": a[:, 5]}


def funding(sym: str) -> list[tuple[int, float]]:
    out, start = [], 0
    while True:
        d = _get(f"{FAPI}/fundingRate?symbol={sym}&limit=1000&startTime={start}")
        out += [(int(x["fundingTime"]), float(x["fundingRate"])) for x in d]
        if len(d) < 1000:
            return out
        start = int(d[-1]["fundingTime"]) + 1


def ny_session(t_ms: np.ndarray):
    """각 봉의 뉴욕 날짜 번호·정규장 여부·정규장 시작 후 분."""
    from datetime import datetime, timezone
    day, mins, wd = [], [], []
    for t in t_ms:
        d = datetime.fromtimestamp(t / 1000, tz=timezone.utc).astimezone(NY)
        day.append(d.toordinal())
        mins.append(d.hour * 60 + d.minute)
        wd.append(d.weekday())
    day, mins, wd = np.array(day), np.array(mins), np.array(wd)
    reg = (wd < 5) & (mins >= 570) & (mins < 960)
    return day, mins, wd, reg


if __name__ == "__main__":
    for s in BASKET:
        d = load(s)
        print(s, len(d["t"]), time.strftime("%Y-%m-%d", time.gmtime(d["t"][0] / 1000)), d["c"][0], "->", d["c"][-1])
