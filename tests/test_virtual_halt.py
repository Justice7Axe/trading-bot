"""⏹ VIRTUAL_HALT=1 (2026-12-08 사용자 '모든 매매 중단, 실전 지수 매매만') — ignore_halt 장부도 새 가상 매수 0."""
import os
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import duckdb  # noqa: E402

from kiwoom_trading.execution.ledger import Ledger, Plan  # noqa: E402


def _buy(flag: str):
    os.environ["VIRTUAL_HALT"] = flag
    os.environ["TRADING_HALT"] = "1"
    led = Ledger(duckdb.connect(":memory:"), "시험", "🧪", date(2026, 12, 9), 1_000_000, 5, ignore_halt=True)
    return led.buy(datetime(2026, 12, 9, 10, 0), "005930", "삼성전자", 50_000.0, Plan(stop=0.97), quiet=True)


def test_virtual_halt_blocks_ignore_halt_ledger():
    assert _buy("1") is None
    assert _buy("0") is not None


if __name__ == "__main__":
    test_virtual_halt_blocks_ignore_halt_ledger()
    print("ok")
