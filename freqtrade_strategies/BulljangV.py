"""🔥 V1 15분 VWMA100 돌파 롱 · 🔥 V2 15분 VWMA100 돌파 숏 — Freqtrade(2026.11) 이식판.

원본: kiwoom_trading/strategies/crypto_bulljang/rules.py 의 V1·V2 + core.replay 체결 규칙 (2026-12-05 사용자
'15분봉 VWMA100 돌파 가상 매매 붙여줘'). 숫자는 원본 그대로 옮김. 원본 규칙·장부는 건드리지 않음.

원본은 V1·V2 를 장부 두 개로 따로 돌림 → 여기서도 전략 두 개(BulljangV1 롱 전용 · BulljangV2 숏 전용)로 나눠
봇(또는 백테스트)을 따로 돌림. 한 봇에 합치면 V1 청산 1분봉 = V2 진입 1분봉일 때 Freqtrade 가 진입을 먼저 보고
'포지션 있음'으로 건너뛰어 V2 진입을 놓침 (README '7. V1·V2 구조 선택').

규칙 (원본 rules.V1 · rules.V2)
- 1분봉 → 15분봉(UTC 15분 단위로 묶음). 15분봉 VWMA100(종가×거래량 100봉 합 ÷ 거래량 100봉 합).
- 15분봉 번호 j ≥ 101 에서 직전 봉 종가 ≤ VWMA100 이고 이 봉 종가 > VWMA100 = 위로 돌파,
  직전 봉 종가 ≥ VWMA100 이고 이 봉 종가 < VWMA100 = 아래로 돌파.
- V1: 위로 돌파 → 다음 1분봉 시가 롱. 아래로 돌파 → 다음 1분봉 시가 청산. 안전 손절 신호 종가 −2%.
- V2: 아래로 돌파 → 다음 1분봉 시가 숏. 위로 돌파 → 다음 1분봉 시가 청산. 안전 손절 신호 종가 +2%.
- 손절: 1분봉 저가(롱)·고가(숏)가 닿으면 손절가, 시가가 이미 넘어 있으면 시가. 최대 14일 → 진입 14일 뒤 1분봉 시가 청산.
- 공통 거르기(core._filter): 신호 종가 기준 손절폭 ≤ 0.05% 또는 > 8% 면 버림(V 는 늘 2%라 통과),
  4시간 안 ±0.5% 같은 자리(가격대 = 신호 15분봉 VWMA100) 세 번째 진입 안 함.
- 진입 봉 시가 기준 손절폭 ≤ 0.05% 또는 > 8% 면 진입 취소.
- 수량: 명목 = 잔고 × min(레버리지, 2% ÷ 손절폭). 장부 레버리지 1·2, config `bulljang.book_leverage`.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
from pandas import DataFrame

from freqtrade.persistence import Trade
from freqtrade.strategy import IStrategy, stoploss_from_absolute

# ── 원본 숫자 (rules.V1·V2 · core.py) ──
VWMA_N = 100                           # 15분봉 VWMA100
MIN_BAR15 = 101                        # rules.V1._cross: j < 101 이면 신호 없음
V_STOP = 0.02                          # rules.V_STOP: 신호 종가 ±2% 안전 손절
MAX_HOLD = timedelta(days=14)          # 최대 14일
RISK = 0.02                            # core.RISK
MIN_STOP = 0.0005                      # core.MIN_STOP
MAX_STOP = 0.08                        # core.MAX_STOP
SAME_SPOT_PCT = 0.005                  # core.SAME_SPOT_PCT
SAME_SPOT = timedelta(hours=4)         # core.SAME_SPOT_MS
BAR15 = timedelta(minutes=15)
M1 = timedelta(minutes=1)


def v_frame(df: DataFrame, inf15: DataFrame) -> DataFrame:
    """1분봉 df 에 15분봉(inf15) VWMA100 돌파 신호를 붙임. 값은 15분봉을 마감하는 1분봉 줄(시작 +14분)에만.

    붙는 칸: v_b15(15분봉 시작) · v_close15 · v_vwma · v_up(위로 돌파) · v_dn(아래로 돌파).
    """
    c = inf15["close"].to_numpy(dtype=float)
    v = inf15["volume"].to_numpy(dtype=float)
    T = DataFrame({"c": c, "v": v}, index=inf15["date"])
    # core.vwma 와 같게: 거래량 합이 0 이면 종가
    pv = (T["c"] * T["v"]).rolling(VWMA_N).sum()
    vv = T["v"].rolling(VWMA_N).sum()
    T["vwma"] = (pv / vv).where(vv > 0, T["c"]).where(vv.notna())
    j = np.arange(len(T))
    ok = (j >= MIN_BAR15) & T["vwma"].notna() & T["vwma"].shift(1).notna()
    T["up"] = ok & (T["c"].shift(1) <= T["vwma"].shift(1)) & (T["c"] > T["vwma"])
    T["dn"] = ok & (T["c"].shift(1) >= T["vwma"].shift(1)) & (T["c"] < T["vwma"])

    out = df.copy()
    b15 = out["date"] - BAR15 + M1
    last_min = (out["date"].dt.minute % 15 == 14) & b15.isin(T.index)
    m = b15[last_min]
    out["v_b15"] = None
    out.loc[last_min, "v_b15"] = m
    for col, src in (("v_close15", "c"), ("v_vwma", "vwma")):
        out[col] = np.nan
        out.loc[last_min, col] = T[src].reindex(m).to_numpy()
    for col, src in (("v_up", "up"), ("v_dn", "dn")):
        out[col] = False
        out.loc[last_min, col] = T[src].reindex(m).fillna(False).to_numpy(dtype=bool)
    return out


def _side(is_short: bool) -> int:
    return -1 if is_short else 1


class BulljangV1(IStrategy):
    """🔥 V1 15분 VWMA100 돌파 롱. BulljangV2 는 같은 코드에 방향만 바꿈."""
    INTERFACE_VERSION = 3
    timeframe = "1m"
    can_short = False
    process_only_new_candles = True
    # 15분봉은 보조 시간봉으로 받음 (BulljangM3 와 같은 이유: 바이낸스 1분봉 최대 2,494개)
    startup_candle_count = 0

    minimal_roi: dict = {}
    stoploss = -0.99                   # 진입 직후 custom_stoploss 가 규칙 손절가로 바꿈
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

    TAG = "V1"

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        # 짝별 {15분봉 마감 1분봉 시작 시각: (15분봉 시작, 15분봉 종가, VWMA100, 위로 돌파, 아래로 돌파)}
        self._v: dict[str, dict[datetime, tuple]] = {}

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
        df = v_frame(dataframe, inf15)
        rows = df[df["v_b15"].notna()]
        self._v[metadata["pair"]] = {
            d.to_pydatetime(): (b.to_pydatetime(), c, w, bool(u), bool(n))
            for d, b, c, w, u, n in zip(rows["date"], rows["v_b15"], rows["v_close15"], rows["v_vwma"],
                                        rows["v_up"], rows["v_dn"])
        }
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[dataframe["v_up"], ["enter_long", "enter_tag"]] = (1, self.TAG)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # 청산은 전부 custom_exit (BulljangM3 와 같은 이유)
        dataframe["exit_long"] = 0
        dataframe["exit_short"] = 0
        return dataframe

    # ── 진입 ──
    def _row(self, pair: str, t: datetime):
        return self._v.get(pair, {}).get(t)

    @staticmethod
    def _stop(close15: float, side: int) -> float:
        return close15 * (1 - side * V_STOP)

    def confirm_trade_entry(self, pair: str, order_type: str, amount: float, rate: float,
                            time_in_force: str, current_time: datetime, entry_tag: str | None,
                            side: str, **kwargs) -> bool:
        sig_t = self._signal_time(current_time)
        row = self._row(pair, sig_t)
        if row is None:
            return False
        s = _side(side == "short")
        _, close15, level, _, _ = row
        stop = self._stop(close15, s)
        # 신호 종가 기준 손절폭 (core._filter) — V 는 늘 2% 라 통과하지만 원본 순서대로 둠
        d0 = (close15 - stop) / close15 * s
        if d0 <= MIN_STOP or d0 > MAX_STOP:
            return False
        # 진입 봉 시가 기준 손절폭 (core.replay 3번)
        dist = (rate - stop) / rate * s
        if dist <= MIN_STOP or dist > MAX_STOP:
            return False
        # 같은 자리 세 번째 (core._filter): 신호 시각 4시간 안 진입 중 가격대 ±0.5% 가 이미 2번
        same = 0
        for tr in Trade.get_trades_proxy(pair=pair):
            if tr.open_date_utc > sig_t or sig_t - tr.open_date_utc > SAME_SPOT:
                continue
            lv = tr.get_custom_data("v_level")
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
        s = _side(side == "short")
        stop = self._stop(row[1], s)
        dist = (current_rate - stop) / current_rate * s
        if dist <= 0:
            return 0
        cash = self.wallets.get_total_stake_amount() if self.wallets else proposed_stake
        notional = cash * min(self.book_leverage, RISK / dist)
        return min(notional / leverage, max_stake)      # Freqtrade 금액 = 증거금 = 명목 ÷ 레버리지

    def order_filled(self, pair: str, trade: Trade, order, current_time: datetime, **kwargs) -> None:
        if order.ft_order_side != trade.entry_side or trade.get_custom_data("v_stop") is not None:
            return
        row = self._row(pair, self._signal_time(trade.open_date_utc))
        if row is not None:
            trade.set_custom_data("v_stop", float(self._stop(row[1], _side(trade.is_short))))
            trade.set_custom_data("v_level", float(row[2]))

    # ── 손절·청산 ──
    def custom_stoploss(self, pair: str, trade: Trade, current_time: datetime, current_rate: float,
                        current_profit: float, after_fill: bool, **kwargs) -> float | None:
        stop = trade.get_custom_data("v_stop")
        if stop is None:
            return None
        return stoploss_from_absolute(stop, current_rate, is_short=trade.is_short, leverage=trade.leverage)

    def custom_exit(self, pair: str, trade: Trade, current_time: datetime, current_rate: float,
                    current_profit: float, **kwargs) -> str | bool | None:
        # 원본 순서: 종가 청산 대기(되돌아옴·14일)는 봉 시가에 먼저, 그다음 봉 안 손절
        s = _side(trade.is_short)
        row = self._row(pair, self._signal_time(current_time))
        if row is not None:
            _, _, _, up, dn = row
            if (dn if s > 0 else up):
                return f"15분봉 VWMA100 {'아래로' if s > 0 else '위로'} 되돌아옴"
        if current_time - trade.open_date_utc >= MAX_HOLD:
            return "시간 끝 (336시간)"
        # 시가가 이미 손절선 밖이면 시가에 손절 (core.replay: 손절 체결가 = min(시가, 손절가) 롱 · max 숏)
        stop = trade.get_custom_data("v_stop")
        if stop is not None and (current_rate - stop) * s <= 0:
            return "손절"
        return None


class BulljangV2(BulljangV1):
    """🔥 V2 15분 VWMA100 돌파 숏: 아래로 돌파 → 숏, 위로 되돌아오면 청산, 안전 손절 신호 종가 +2%."""
    can_short = True
    TAG = "V2"

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[dataframe["v_dn"], ["enter_short", "enter_tag"]] = (1, self.TAG)
        return dataframe
