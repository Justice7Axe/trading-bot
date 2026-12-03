"""🔗 미국 짝 종가배팅 지난 기간 맞춰 보기 — 규칙 그대로 (가상 장부 live.py 와 같은 숫자).

미국 짝 종목 '전 거래일 16:00 → 그날 08:00' +5%↑·나스닥 대비 +3%p↑ → 그날 짝 국장 종목이 상승 마감(상한가 제외)·대금 100억↑
→ 정규장 종가 매수 근사(애프터 종가 지킴 확인은 1분봉 있는 날만) → 다음 날 09:00 시가 매도. 비용 0.25%.
자료: us_kr_pairs.duckdb(짝·미국 1시간봉), minute_history(통합 1분봉, 날마다 대금 상위 ≈550종목), daily_regular(정규장 값).
주의: 짝은 같은 기간 자료로 고른 것이라 결과가 부풀 수 있음 (미래 정보 섞임) — 규칙 동작 확인용.
"""
from __future__ import annotations

import sys
from datetime import datetime, time, timedelta

import duckdb
import numpy as np
import pandas as pd

from kiwoom_trading.common import us_kr_pairs as P
from kiwoom_trading.common.daily_store import PROJECT_ROOT
from kiwoom_trading.strategies.us_couple.live import LIMIT_UP, MIN_VALUE, US_EXCESS, US_UP

COST = 0.0025


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    c = P.connect(read_only=True)
    pairs = c.execute("SELECT us_symbol, kr_code, kr_name, corr FROM pairs WHERE status IN ('후보','확정')").df()
    bars = c.execute("SELECT symbol, t, close FROM us_bars WHERE symbol IN (SELECT unnest(?))",
                     [list(set(pairs.us_symbol)) + [P.INDEX]]).df()
    c.close()
    bars["kst"] = pd.to_datetime(bars.t, unit="ms") + pd.Timedelta(hours=9)
    px = bars.pivot(index="kst", columns="symbol", values="close").sort_index()
    r = duckdb.connect(f"{PROJECT_ROOT}/data/daily_regular.duckdb", read_only=True)
    reg = r.execute("SELECT code, date, open, close, value FROM daily_regular").df()
    r.close()
    reg["date"] = pd.to_datetime(reg.date)
    days = sorted(reg.date.unique())
    regi = reg.set_index(["code", "date"])
    m = duckdb.connect(f"{PROJECT_ROOT}/data/minute_history.duckdb", read_only=True)
    rows = []
    for i in range(1, len(days) - 1):
        d, pd_, nd = days[i], days[i - 1], days[i + 1]
        a, b = pd_ + pd.Timedelta(hours=16), d + pd.Timedelta(hours=8)
        if not ((px.index <= a).any()):
            continue
        pa, pb = px[px.index <= a].iloc[-1], px[px.index <= b].iloc[-1]
        mv = pb / pa - 1
        q = mv.get(P.INDEX, 0)
        trig = {s: v for s, v in mv.items() if s != P.INDEX and v >= US_UP and v - q >= US_EXCESS}
        seen = set()
        for s, v in trig.items():
            for _, p in pairs[pairs.us_symbol == s].iterrows():
                code = p.kr_code
                if code in seen or (code, d) not in regi.index or (code, pd_) not in regi.index or (code, nd) not in regi.index:
                    continue
                today, prev, nxt = regi.loc[(code, d)], regi.loc[(code, pd_)], regi.loc[(code, nd)]
                chg = today.close / prev.close - 1
                if not (0 < chg < LIMIT_UP) or today.value < MIN_VALUE:
                    continue
                seen.add(code)
                aft = m.execute("""SELECT max(close) FROM minute_ohlcv WHERE code = ? AND exchange='AL' AND ts >= ? AND ts < ?""",
                                [code, datetime.combine(d.date(), time(15, 40)), datetime.combine(d.date(), time(18, 0))]).fetchone()[0]
                held = None if aft is None else aft >= today.close
                rows.append(dict(날짜=d.date(), 미국=s[:-4], 미국등락=v, 종목=p.kr_name, 상관=p["corr"], 당일=chg,
                                 애프터지킴=held, 다음날9시=nxt.open / today.close - 1 - COST))
    m.close()
    df = pd.DataFrame(rows)
    if df.empty:
        print("걸린 건 없음")
        return
    for lab, x in [("전체(정규장 종가 근사)", df), ("애프터 종가 지킴만", df[df.애프터지킴 == True]),
                   ("애프터 못 지킴", df[df.애프터지킴 == False])]:
        if len(x):
            h = len(x) // 2
            print(f"{lab}: {len(x)}건 승률 {(x.다음날9시 > 0).mean() * 100:.0f}% 건당 {x.다음날9시.mean() * 100:+.2f}% "
                  f"(앞 {x.다음날9시.iloc[:h].mean() * 100:+.2f} / 뒤 {x.다음날9시.iloc[h:].mean() * 100:+.2f}) 날짜 {x.날짜.nunique()}일")
    show = df.copy()
    for k in ("미국등락", "당일", "다음날9시"):
        show[k] = (show[k] * 100).round(1)
    print(show.sort_values("날짜").to_string(index=False))
    show.to_csv(f"{PROJECT_ROOT}/data/research/us_couple_check.csv", index=False, encoding="utf-8-sig")


if __name__ == "__main__":
    main()
