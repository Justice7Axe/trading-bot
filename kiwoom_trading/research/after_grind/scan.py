"""비나텍(126340) 2026-12-01 닮은꼴 찾기 — 전일 대비 거래대금 급증 + 애프터(18~20시) 꾸준한 상승 (2026-12-03 사용자).

자료: minute_history.duckdb minute_ohlcv (통합 AL 1분봉, 날짜별 대금 상위 + 다음 날 ≈ 550종목/일), daily_regular(정규장 값).
대금 = 1분봉 종가×거래량 합(08:00~20:00 통합). 전일이 1분봉 자료에 없으면 '전일 상위 밖'(전일 대금 작음)으로 봄.
실행: python -m kiwoom_trading.research.after_grind.scan [시작일] [끝일]
"""
from __future__ import annotations

import sys

import duckdb
import numpy as np
import pandas as pd

from kiwoom_trading.common.daily_store import PROJECT_ROOT

MH = f"{PROJECT_ROOT}/data/minute_history.duckdb"
REG = f"{PROJECT_ROOT}/data/daily_regular.duckdb"

VALUE_MULT = 3.0        # 당일 대금 ≥ 전일 × 3
MIN_VALUE = 500e8       # 당일 대금 500억↑
MIN_CHG = 0.05          # 정규장 종가 전일 대비 +5%↑
AFTER_UP = 0.01         # 19:59 가격 ≥ 정규장 종가 +1%, 18:00→19:59 +1%↑
GRIND_R2 = 0.5          # 19:00~19:59 1분봉 종가 직선 맞춤 R² (꾸준함)
GRIND_DD = 0.015        # 19~20시 고점 대비 최대 되밀림
NEAR_HIGH = 0.005       # 19:59 가격이 19~20시 고가 −0.5% 안


def fit(y):
    x = np.arange(len(y))
    if len(y) < 20:
        return 0.0, 0.0
    b, a = np.polyfit(x, y, 1)
    pred = a + b * x
    ss = ((y - y.mean()) ** 2).sum()
    return b, 1 - ((y - pred) ** 2).sum() / ss if ss > 0 else 0.0


def main(start="2026-11-02", end="2026-12-31"):
    sys.stdout.reconfigure(encoding="utf-8")
    c = duckdb.connect(MH, read_only=True)
    m = c.execute("""SELECT code, ts, open, high, low, close, volume FROM minute_ohlcv
                     WHERE exchange='AL' AND ts >= ?::DATE - INTERVAL 7 DAY AND ts < ?::DATE + INTERVAL 7 DAY""",
                  [start, end]).df()
    names = dict(c.execute("SELECT code, name FROM stocks").fetchall())
    c.close()
    r = duckdb.connect(REG, read_only=True)
    reg = r.execute("SELECT code, date, open, high, close, value FROM daily_regular").df()
    r.close()
    m["d"] = m.ts.dt.date
    m["hm"] = m.ts.dt.hour * 100 + m.ts.dt.minute
    m["val"] = m.close * m.volume
    days = sorted(m.d.unique())
    dval = m.groupby(["code", "d"]).val.sum()
    reg["date"] = pd.to_datetime(reg.date).dt.date
    regi = reg.set_index(["code", "date"])
    rows = []
    for (code, d), g in m.groupby(["code", "d"]):
        if not (pd.Timestamp(start).date() <= d <= pd.Timestamp(end).date()):
            continue
        v = dval[(code, d)]
        if v < MIN_VALUE:
            continue
        i = days.index(d)
        pd_ = days[i - 1] if i else None
        pv = dval.get((code, pd_)) if pd_ else None
        if pv is not None and v < VALUE_MULT * pv:
            continue
        try:
            rc = regi.loc[(code, d)].close
            prc = regi.loc[(code, pd_)].close
        except KeyError:
            continue
        chg = rc / prc - 1
        if chg < MIN_CHG:
            continue
        aft = g[g.hm >= 1800].sort_values("ts")
        last = g[g.hm >= 1900].sort_values("ts")
        if len(last) < 30 or aft.empty:
            continue
        p18, p20 = aft.open.iloc[0], last.close.iloc[-1]
        hi19 = last.high.max()
        y = last.close.values.astype(float)
        slope, r2 = fit(y)
        dd = (y / np.maximum.accumulate(y) - 1).min()
        ok = (p20 >= rc * (1 + AFTER_UP) and p20 / p18 - 1 >= AFTER_UP and slope > 0 and r2 >= GRIND_R2
              and dd >= -GRIND_DD and p20 >= hi19 * (1 - NEAR_HIGH))
        nd = days[i + 1] if i + 1 < len(days) else None
        nx = m[(m.code == code) & (m.d == nd)].sort_values("ts") if nd else pd.DataFrame()
        out = {}
        if not nx.empty:
            reg_n = nx[(nx.hm >= 900) & (nx.hm < 1531)]
            out = {"프리시가": nx.open.iloc[0] / rc - 1,
                   "9시": reg_n.open.iloc[0] / rc - 1 if len(reg_n) else np.nan,
                   "다음날고가": reg_n.high.max() / rc - 1 if len(reg_n) else np.nan,
                   "다음날종가": reg_n.close.iloc[-1] / rc - 1 if len(reg_n) else np.nan}
        rows.append(dict(날짜=d, 코드=code, 종목=names.get(code, code), 대금억=v / 1e8,
                         대금배수=(v / pv) if pv else np.nan, 등락=chg, 애프터=p20 / rc - 1,
                         _18to20=p20 / p18 - 1, R2=r2, 되밀림=dd, 닮음=ok, **out))
    df = pd.DataFrame(rows).sort_values(["닮음", "날짜"], ascending=[False, True])
    pct = ["등락", "애프터", "_18to20", "되밀림", "프리시가", "9시", "다음날고가", "다음날종가"]
    show = df.copy()
    for k in pct:
        if k in show:
            show[k] = (show[k] * 100).round(1)
    show["대금억"] = show["대금억"].round(0)
    show["대금배수"] = show["대금배수"].round(1)
    show["R2"] = show["R2"].round(2)
    print(f"대금 급증·정규장 +5%↑ 후보 {len(df)}건 (대금 ≥ 전일×{VALUE_MULT:.0f}·{MIN_VALUE / 1e8:.0f}억↑), 그중 애프터 꾸준한 상승 닮음 {int(df.닮음.sum())}건")
    print(show.to_string(index=False))
    show.to_csv(f"{PROJECT_ROOT}/data/research/after_grind_scan.csv", index=False, encoding="utf-8-sig")
    return df


if __name__ == "__main__":
    main(*sys.argv[1:])
