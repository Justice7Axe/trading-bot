r"""바이낸스 선물 BTC·ETH·SOL 15분봉·펀딩 받기 — 돈타쿠 장대양봉 뒤 횡보 연구 (2026-12-06).

캐시: D:\Ellie\trading\data\research\dontaku_squeeze\<SYM>_15m.csv (이어 받기, 끝난 봉만).
"""
import csv
import json
import os
import time
import urllib.request

FAPI = "https://fapi.binance.com/fapi/v1"
OUT = r"D:\Ellie\trading\data\research\dontaku_squeeze"
SYMS = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
START = 1701388800000  # 2023-12-01 UTC
MS = 900_000


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "kline-client"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def klines(sym):
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, f"{sym}_15m.csv")
    rows = []
    if os.path.exists(path):
        with open(path) as f:
            rows = [r for r in list(csv.reader(f))[1:]]
    start = int(rows[-1][0]) + MS if rows else START
    now = int(time.time() * 1000)
    new = []
    while start + MS <= now:
        d = _get(f"{FAPI}/klines?symbol={sym}&interval=15m&limit=1500&startTime={start}")
        if not d:
            break
        new += [[k[0], k[1], k[2], k[3], k[4], k[5]] for k in d if k[0] + MS <= now]
        start = int(d[-1][0]) + MS
        if len(d) < 1500:
            break
        time.sleep(0.3)
    if new:
        rows += [[str(x) for x in r] for r in new]
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t", "o", "h", "l", "c", "v"])
            w.writerows(rows)
    return path, len(rows)


def funding(sym):
    path = os.path.join(OUT, f"{sym}_funding.csv")
    out, start = [], START
    while True:
        d = _get(f"{FAPI}/fundingRate?symbol={sym}&limit=1000&startTime={start}")
        out += [(int(x["fundingTime"]), float(x["fundingRate"])) for x in d]
        if len(d) < 1000:
            break
        start = int(d[-1]["fundingTime"]) + 1
        time.sleep(0.3)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t", "rate"])
        w.writerows(out)
    return path, len(out)


if __name__ == "__main__":
    for s in SYMS:
        print(s, klines(s), funding(s))
