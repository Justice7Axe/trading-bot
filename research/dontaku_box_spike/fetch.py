r"""바이낸스 USDT-M BTC·ETH·SOL 15분봉·펀딩 받기 — 돈타쿠 박스권 위 스파이크 숏 연구 (2026-12-07).

캐시: D:\Ellie\trading\data\research\dontaku_box_spike\<SYM>_15m.csv (이어 받기, 끝난 봉만).
2020-09-01 부터 받아 2021-01-01 전에 이동평균·30일 구간 판정이 준비되게 함.
받는 방식은 research/dontaku_squeeze/fetch.py 와 같음. BTC 는 research/btc_vwma_reclaim 캐시를 복사해 이어 받으면 빠름.

롱숏 비율·미결제약정(futures/data/*)은 바이낸스가 최근 30일치만 주므로 받지 않음.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "dontaku_squeeze"))
import fetch as base  # noqa: E402

base.OUT = r"D:\Ellie\trading\data\research\dontaku_box_spike"
base.START = 1598918400000  # 2020-09-01 UTC

if __name__ == "__main__":
    for s in ["BTCUSDT", "ETHUSDT", "SOLUSDT"]:
        print(s, base.klines(s), base.funding(s))
