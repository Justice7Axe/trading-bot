"""🔥 M3 15분 골든크로스 — Freqtrade(2026.11) 이식판.

원본: kiwoom_trading/strategies/crypto_bulljang/rules.py 의 M3 + core.replay 체결 규칙 (2026-11-30 사용자 '응').
숫자는 원본 그대로 옮김. 원본 규칙·장부는 건드리지 않음. Freqtrade 구조상 똑같이 못 하는 점은 README.md '옮기지 못한 부분'.

규칙 (원본 rules.M3)
- 1분봉 → 15분봉(UTC 15분 단위로 묶음). 15분봉 마감에 SMA25 가 SMA50 위로 넘음(직전 봉은 같거나 아래)
  & 종가 > SMA200 & SMA200 > 20봉 전 SMA200 & 15분봉 번호 ≥ 230 → 다음 1분봉 시가 롱.
- 손절 = 최근 15분봉 10개 저점 × 0.999. 1분봉 저가가 닿으면 체결, 시가가 이미 아래면 시가.
- 15분봉 종가 < SMA50 → 다음 1분봉 시가 청산. 최대 14일 → 진입 14일 뒤 1분봉 시가 청산.
- 공통 거르기(core._filter): 신호 종가 기준 손절폭 ≤ 0.05% 또는 > 8% 면 버림, 4시간 안 ±0.5% 같은 자리 세 번째 진입 안 함.
- 진입 봉 시가 기준 손절폭 ≤ 0.05% 또는 > 8% 면 진입 취소.
- 수량: 명목 = 잔고 × min(레버리지, 2% ÷ 손절폭). 장부 레버리지 1(1배 장부) 또는 2(2배 장부), config `bulljang.book_leverage`.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

import numpy as np
from pandas import DataFrame

from freqtrade.persistence import Trade
from freqtrade.strategy import IStrategy, stoploss_from_absolute

logger = logging.getLogger(__name__)

# ── 원본 숫자 (rules.M3 · core.py) ──
FAST, SLOW, TREND = 25, 50, 200       # 15분봉 SMA
TREND_LOOKBACK = 20                    # SMA200 > 20봉 전
MIN_BAR15 = 230                        # rules.M3: j < 230 이면 신호 없음
STOP_BARS = 10                         # 최근 15분봉 10개 저점
STOP_MULT = 0.999                      # 저점 −0.1%
MAX_HOLD = timedelta(days=14)          # 최대 14일
RISK = 0.02                            # core.RISK
MIN_STOP = 0.0005                      # core.MIN_STOP
MAX_STOP = 0.08                        # core.MAX_STOP
SAME_SPOT_PCT = 0.005                  # core.SAME_SPOT_PCT
SAME_SPOT = timedelta(hours=4)         # core.SAME_SPOT_MS
BAR15 = timedelta(minutes=15)
M1 = timedelta(minutes=1)


def m3_frame(df: DataFrame, inf15: DataFrame) -> DataFrame:
    """1분봉 df 에 15분봉(inf15: date=15분봉 시작·open·high·low·close·volume) 지표·신호를 붙임.

    값은 그 15분봉을 마감하는 1분봉 줄(15분봉 시작 + 14분)에만 붙임 = 원본 core.Context.closes 시점.
    15분봉 번호 j 는 inf15 첫 줄부터 셈 (원본은 1분봉 캐시 첫 봉이 든 15분봉부터 셈).
    붙는 칸: m3_b15(15분봉 시작) · m3_close15 · m3_stop · m3_signal(공통 손절폭 거르기 통과) · m3_exit15(종가 < SMA50).
    """
    T = DataFrame({"l": inf15["low"].to_numpy(), "c": inf15["close"].to_numpy()}, index=inf15["date"])
    T["sma25"] = T["c"].rolling(FAST).mean()
    T["sma50"] = T["c"].rolling(SLOW).mean()
    T["sma200"] = T["c"].rolling(TREND).mean()
    j = np.arange(len(T))
    cross = (T["sma25"] > T["sma50"]) & (T["sma25"].shift(1) <= T["sma50"].shift(1))
    trend = (T["c"] > T["sma200"]) & (T["sma200"] > T["sma200"].shift(TREND_LOOKBACK))
    T["stop"] = T["l"].rolling(STOP_BARS).min() * STOP_MULT
    dist = (T["c"] - T["stop"]) / T["c"]
    T["signal"] = (j >= MIN_BAR15) & cross & trend & (dist > MIN_STOP) & (dist <= MAX_STOP)
    T["exit15"] = T["c"] < T["sma50"]

    out = df.copy()
    b15 = out["date"] - BAR15 + M1                      # 이 1분봉이 마감하는 15분봉의 시작 (마감 줄일 때만 맞음)
    last_min = (out["date"].dt.minute % 15 == 14) & b15.isin(T.index)
    m = b15[last_min]
    out["m3_b15"] = None
    out.loc[last_min, "m3_b15"] = m
    out["m3_close15"] = np.nan
    out.loc[last_min, "m3_close15"] = T["c"].reindex(m).to_numpy()
    out["m3_stop"] = np.nan
    out.loc[last_min, "m3_stop"] = T["stop"].reindex(m).to_numpy()
    out["m3_signal"] = False
    out.loc[last_min, "m3_signal"] = T["signal"].reindex(m).fillna(False).to_numpy(dtype=bool)
    out["m3_exit15"] = False
    out.loc[last_min, "m3_exit15"] = T["exit15"].reindex(m).fillna(False).to_numpy(dtype=bool)
    return out


class BulljangM3(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1m"
    can_short = False
    process_only_new_candles = True
    # 15분봉은 보조 시간봉(informative)으로 따로 받음 — 바이낸스 1분봉은 Freqtrade 가 최대 2,494개만 받아
    # 15분봉 SMA200(=1분봉 3,000개)을 1분봉으로는 못 만듦. 1분봉은 신호 시각·체결용이라 앞선 봉이 필요 없음
    startup_candle_count = 0

    # 이익 실현(ROI) 안 씀 — 14일 청산은 custom_exit 에서 (손절보다 먼저 판정되게)
    minimal_roi: dict = {}
    # 진입 직후 custom_stoploss 가 규칙 손절가로 바꿈 (after_fill). 이 값은 그 전 자리표시
    stoploss = -0.99
    use_custom_stoploss = True
    trailing_stop = False
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    order_types = {
        "entry": "market",
        "exit": "market",
        "emergency_exit": "market",
        "force_entry": "market",
        "force_exit": "market",
        "stoploss": "market",
        "stoploss_on_exchange": False,
    }

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        # 짝별 {15분봉 마감 1분봉 시작 시각: (15분봉 시작, 15분봉 종가, 손절가, 종가<SMA50)}
        self._m3: dict[str, dict[datetime, tuple]] = {}

    # ── 설정 ──
    @property
    def book_leverage(self) -> float:
        return float(self.config.get("bulljang", {}).get("book_leverage", 1))

    @staticmethod
    def _signal_time(current_time: datetime) -> datetime:
        """지금 막 끝난 1분봉 시작 시각. 백테스트 current_time = 이번 봉 시작, 실시간 = 지금."""
        return current_time.replace(second=0, microsecond=0) - M1

    # ── 지표·신호 ──
    def informative_pairs(self):
        return [(p, "15m") for p in self.dp.current_whitelist()] if self.dp else []

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        inf15 = self.dp.get_pair_dataframe(pair=metadata["pair"], timeframe="15m")
        if metadata["pair"] not in self._m3:                # 첫 계산 때 한 번: 15분봉 개수 (230개 미만이면 신호 없음)
            logger.info("M3 %s 15m candles %d (signal needs >= %d)", metadata["pair"], len(inf15), MIN_BAR15 + 1)
        df = m3_frame(dataframe, inf15)
        rows = df[df["m3_b15"].notna()]
        self._m3[metadata["pair"]] = {
            d.to_pydatetime(): (b.to_pydatetime(), c, s, bool(x))
            for d, b, c, s, x in zip(rows["date"], rows["m3_b15"], rows["m3_close15"],
                                     rows["m3_stop"], rows["m3_exit15"])
        }
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[dataframe["m3_signal"], ["enter_long", "enter_tag"]] = (1, "M3")
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 청산은 전부 custom_exit — 진입 신호와 같은 봉이어도 청산되게 (Freqtrade 는 진입·청산 신호가 겹치면 청산 신호를 버림)
        dataframe["exit_long"] = 0
        return dataframe

    # ── 진입 ──
    def _row(self, pair: str, t: datetime):
        return self._m3.get(pair, {}).get(t)

    def confirm_trade_entry(self, pair: str, order_type: str, amount: float, rate: float,
                            time_in_force: str, current_time: datetime, entry_tag: str | None,
                            side: str, **kwargs) -> bool:
        sig_t = self._signal_time(current_time)
        row = self._row(pair, sig_t)
        if row is None:
            return False
        _, level, stop, _ = row
        # 진입 봉 시가가 손절선과 0.05% 안·8% 밖이면 취소 (core.replay 3번)
        dist = (rate - stop) / rate
        if dist <= MIN_STOP or dist > MAX_STOP:
            return False
        # 같은 자리 세 번째 (core._filter): 신호 시각 4시간 안 진입 중 가격대 ±0.5% 가 이미 2번
        same = 0
        for tr in Trade.get_trades_proxy(pair=pair):
            if tr.open_date_utc > sig_t or sig_t - tr.open_date_utc > SAME_SPOT:
                continue
            lv = tr.get_custom_data("m3_level")
            if lv is not None and abs(lv / level - 1) <= SAME_SPOT_PCT:
                same += 1
        return same < 2

    def leverage(self, pair: str, current_time: datetime, current_rate: float,
                 proposed_leverage: float, max_leverage: float, entry_tag: str | None,
                 side: str, **kwargs) -> float:
        return min(self.book_leverage, max_leverage)

    def custom_stake_amount(self, pair: str, current_time: datetime, current_rate: float,
                            proposed_stake: float, min_stake: float | None, max_stake: float,
                            leverage: float, entry_tag: str | None, side: str, **kwargs) -> float:
        row = self._row(pair, self._signal_time(current_time))
        if row is None:
            return 0
        stop = row[2]
        dist = (current_rate - stop) / current_rate
        if dist <= 0:
            return 0
        cash = self.wallets.get_total_stake_amount() if self.wallets else proposed_stake
        notional = cash * min(self.book_leverage, RISK / dist)
        return min(notional / leverage, max_stake)      # Freqtrade 금액 = 증거금 = 명목 ÷ 레버리지

    def order_filled(self, pair: str, trade: Trade, order, current_time: datetime, **kwargs) -> None:
        if order.ft_order_side != trade.entry_side or trade.get_custom_data("m3_stop") is not None:
            return
        # 신호 봉 = 진입 1분봉 바로 앞 1분봉 (실시간은 진입 시각에 초가 붙어 있어 분 단위로 내림)
        row = self._row(pair, self._signal_time(trade.open_date_utc))
        if row is not None:
            trade.set_custom_data("m3_stop", float(row[2]))
            trade.set_custom_data("m3_level", float(row[1]))

    # ── 손절·청산 ──
    def custom_stoploss(self, pair: str, trade: Trade, current_time: datetime, current_rate: float,
                        current_profit: float, after_fill: bool, **kwargs) -> float | None:
        stop = trade.get_custom_data("m3_stop")
        if stop is None:
            return None
        return stoploss_from_absolute(stop, current_rate, is_short=trade.is_short, leverage=trade.leverage)

    def custom_exit(self, pair: str, trade: Trade, current_time: datetime, current_rate: float,
                    current_profit: float, **kwargs) -> str | bool | None:
        # 원본 순서: 종가 청산 대기(SMA50 이탈·14일)는 봉 시가에 먼저, 그다음 봉 안 손절
        row = self._row(pair, self._signal_time(current_time))
        if row is not None:
            b15, _, _, below50 = row
            # rules.M3.manage: 진입 뒤(진입 1분봉 −14분 이후 시작한) 15분봉만 봄
            if below50 and b15 >= trade.open_date_utc - timedelta(minutes=14):
                return "15분봉 SMA50 이탈"
        if current_time - trade.open_date_utc >= MAX_HOLD:
            return "시간 끝 (336시간)"
        # 시가가 이미 손절선 아래면 시가에 손절 (core.replay: 손절 체결가 = min(시가, 손절가))
        stop = trade.get_custom_data("m3_stop")
        if stop is not None and current_rate <= stop:
            return "손절"
        return None
