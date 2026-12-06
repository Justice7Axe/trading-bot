"""KODEX 인버스(114800) KRX 1분봉 1년치 → data/inverse_review/m1.parquet"""
import sys, time
from datetime import date, timedelta
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from kiwoom_trading.ingestion.collectors.daily_backfill import build_client
from kiwoom_trading.ingestion.collectors.minute_collector import fetch_minute_bars
out = Path(__file__).resolve().parents[2] / "data" / "inverse_review"; out.mkdir(parents=True, exist_ok=True)
c = build_client(); rows = []
d = date(2025, 12, 8)
while d <= date(2026, 12, 4):
    if d.weekday() < 5:
        for i in range(3):
            try:
                b = fetch_minute_bars(c, "114800", d, "KRX"); rows += b; break
            except Exception as e:
                print(d, e); time.sleep(2)
        time.sleep(0.25)
    d += timedelta(days=1)
df = pd.DataFrame(rows); df.to_parquet(out / "m1.parquet")
print(len(df), df.ts.min(), df.ts.max(), df.ts.dt.date.nunique())
