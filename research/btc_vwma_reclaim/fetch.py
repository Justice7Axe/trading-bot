r"""바이낸스 USDT-M BTCUSDT 15분봉·펀딩 받기 — VWMA100 이탈 후 재돌파 롱 연구 (2026-12-06).

캐시: D:\Ellie\trading\data\research\btc_vwma_reclaim\BTCUSDT_15m.csv (이어 받기, 끝난 봉만).
2020-09-01 부터 받아 2021-01-01 전에 VWMA100·30일 구간 판정이 준비되게 함.
받는 방식은 research/dontaku_squeeze/fetch.py 와 같음.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "dontaku_squeeze"))
import fetch as base  # noqa: E402

base.OUT = r"D:\Ellie\trading\data\research\btc_vwma_reclaim"
base.START = 1598918400000  # 2020-09-01 UTC

if __name__ == "__main__":
    print(base.klines("BTCUSDT"), base.funding("BTCUSDT"))
