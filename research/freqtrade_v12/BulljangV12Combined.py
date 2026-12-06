"""대조용 (실행 안 함): 🔥 V1 15분 VWMA100 돌파 롱 · 🔥 V2 15분 VWMA100 돌파 숏을 can_short 봇 하나로 합친 판.

구조 선택 근거를 숫자로 보이려고만 둠. 한 봇에 합치면 V1 청산 1분봉 = V2 진입 1분봉일 때 Freqtrade 백테스트가
진입을 청산보다 먼저 보고 '포지션 있음'으로 건너뜀 → 원본(장부 두 개)과 달라짐. 운영 전략은 freqtrade_strategies/BulljangV.py.
"""
from __future__ import annotations

import os
import sys

from pandas import DataFrame

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "freqtrade_strategies"))
from BulljangV import BulljangV1  # noqa: E402


class BulljangV12Combined(BulljangV1):
    can_short = True
    TAG = "V12"

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[dataframe["v_up"], ["enter_long", "enter_tag"]] = (1, "V1")
        dataframe.loc[dataframe["v_dn"], ["enter_short", "enter_tag"]] = (1, "V2")
        return dataframe
