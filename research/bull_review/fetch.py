"""KODEX 200(069500)·KODEX 레버리지(122630) KRX 1분봉 1년치 → data/bull_review/<code>.parquet"""
import sys, time
from datetime import date, timedelta
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from kiwoom_trading.ingestion.collectors.daily_backfill import build_client
from kiwoom_trading.ingestion.collectors.minute_collector import fetch_minute_bars
out = Path(__file__).resolve().parents[2] / "data" / "bull_review"; out.mkdir(parents=True, exist_ok=True)
c = build_client()
for code in sys.argv[1:] or ["069500", "122630"]:
    rows = []; d = date(2025, 12, 8)
    while d <= date(2026, 12, 4):
        if d.weekday() < 5:
            for i in range(3):
                try:
                    rows += fetch_minute_bars(c, code, d, "KRX"); break
                except Exception as e:
                    print(code, d, e); time.sleep(3)
            time.sleep(0.25)
        d += timedelta(days=1)
    df = pd.DataFrame(rows); df.to_parquet(out / f"{code}.parquet")
    print(code, len(df), df.ts.dt.date.nunique(), flush=True)
