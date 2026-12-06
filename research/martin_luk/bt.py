"""🦅 마틴 룩 국장판 일봉 백테스트 (주식비급 영상 2026-12-05).

종목 고르기부터 영상 규칙대로 한다.
- 대상: KOSPI·KOSDAQ 보통주(스팩·우선주·ETN 뺌), 시총 3천억↑(현재 상장 주식 수 × 그날 종가, 근사), 상장 60거래일↑
- 정배열: 10일선 > 20일선 > 50일선 (신호 날 종가 기준)
- 수축: 직전 10거래일 폭(최고 ÷ 최저 − 1) ≤ 그 전 10거래일 폭 × CONTRACT, 직전 10일 평균 거래량 < 50일 평균
- 돌파: 종가 > 직전 10거래일 최고가, 거래량 ≥ 20일 평균 × 1.5
- 국장판 ①주도주: 126일 상승률 − 코스피 126일 상승률 ≥ RS_GAP, 종가 ≥ 250일 최고가 × NEAR_HIGH (영상은 숫자 비공개 → 여러 값)
- 국장판 ②코스피 종가 > 60일선, ③그날 상승률 ≤ +15%
- 매수: 신호 날 종가
- 매도(종가 판정은 모두 다음 날 시가에 팜 — 사용자 규칙 '종가 매도 없음'):
  국장판 = 종가 < 산 날 저가(④) 또는 종가 < 20일선(⑤) → 다음 날 시가
  원본   = 장중 저가 ≤ 산 날 저가 → 그 값(갭이면 시가)에 즉시, 종가 < 10일선 → 다음 날 시가
- 같은 종목은 들고 있는 동안 새 신호 안 셈. 비용 왕복 0.25%
"""
from __future__ import annotations

import itertools
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "martin_luk"
OUT.mkdir(parents=True, exist_ok=True)
COST = 0.0025


def load():
    d = duckdb.connect(str(ROOT / "data" / "daily_ohlcv.duckdb"), read_only=True)
    stocks = d.sql("select code, name, market, list_date, listed_shares from stocks").df()
    bad = stocks.name.str.contains("스팩|ETN|리츠", regex=True) | (stocks.code.str[-1] != "0")  # 우선주는 코드 끝자리가 0 이 아님
    stocks = stocks[~bad & stocks.listed_shares.notna()]
    px = d.sql("select code, date, open, high, low, close, volume, value from daily_ohlcv "
               "where open>0 and high>0 and low>0 and close>0 and volume>0 order by code, date").df()
    px = px[px.code.isin(stocks.code)]
    i = duckdb.connect(str(ROOT / "data" / "index.duckdb"), read_only=True)
    k = i.sql("select date, close from idx_daily where code='001' order by date").df()
    k["ma60"] = k.close.rolling(60).mean()
    k["r126"] = k.close / k.close.shift(126) - 1
    k = k.rename(columns={"close": "kospi"})
    return stocks, px, k


def features(px, stocks, k):
    g = px.groupby("code", group_keys=False)
    px = px.copy()
    for n in (10, 20, 50):
        px[f"ma{n}"] = g.close.transform(lambda s: s.rolling(n).mean())
    px["hh10"] = g.high.transform(lambda s: s.rolling(10).max().shift(1))
    px["ll10"] = g.low.transform(lambda s: s.rolling(10).min().shift(1))
    px["hh10p"] = g.high.transform(lambda s: s.rolling(10).max().shift(11))
    px["ll10p"] = g.low.transform(lambda s: s.rolling(10).min().shift(11))
    px["v10"] = g.volume.transform(lambda s: s.rolling(10).mean().shift(1))
    px["v20"] = g.volume.transform(lambda s: s.rolling(20).mean().shift(1))
    px["v50"] = g.volume.transform(lambda s: s.rolling(50).mean().shift(1))
    px["hi250"] = g.high.transform(lambda s: s.rolling(250, min_periods=120).max())
    px["r126"] = g.close.transform(lambda s: s / s.shift(126) - 1)
    px["chg"] = g.close.transform(lambda s: s / s.shift(1) - 1)
    # 수정주가 섞임·이상치: 최근 60일 안에 ±30.5% 넘는 날이 있으면 뺌
    px["jump"] = px.groupby("code").chg.transform(lambda s: (s.abs() > 0.305).astype(int).rolling(60, min_periods=1).max())
    px["nday"] = g.cumcount()
    px = px.merge(stocks[["code", "name", "listed_shares"]], on="code").merge(k, on="date", how="left")
    px["mcap"] = px.listed_shares * px.close
    px["rng"] = px.hh10 / px.ll10 - 1
    px["rngp"] = px.hh10p / px.ll10p - 1
    return px


MCAP = 3e11


def base_signal(f, contract):
    return ((f.nday >= 60) & (f.jump == 0) & (f.mcap >= MCAP)
            & (f.ma10 > f.ma20) & (f.ma20 > f.ma50)
            & (f.rng <= f.rngp * contract) & (f.v10 < f.v50)
            & (f.close > f.hh10) & (f.volume >= 1.5 * f.v20))


def simulate(f, sig, mode):
    """sig: bool Series(인덱스 = f). 종목별로 보유 중 새 신호 무시하며 매매 목록을 만든다."""
    trades = []
    arr = {c: f[c].to_numpy() for c in ("code", "date", "open", "high", "low", "close", "ma10", "ma20", "name")}
    s = sig.to_numpy()
    codes = arr["code"]
    # 종목 경계
    starts = np.r_[0, np.flatnonzero(codes[1:] != codes[:-1]) + 1]
    ends = np.r_[starts[1:], len(codes)]
    for a, b in zip(starts, ends):
        j = a
        while j < b:
            if not s[j]:
                j += 1
                continue
            entry, elow, edate = arr["close"][j], arr["low"][j], arr["date"][j]
            exit_px = exit_date = None
            why = ""
            t = j + 1
            while t < b:
                if mode == "orig":
                    if arr["low"][t] <= elow:
                        exit_px = min(arr["open"][t], elow); exit_date = arr["date"][t]; why = "손절(장중)"; break
                    if arr["close"][t] < arr["ma10"][t] and t + 1 < b:
                        exit_px = arr["open"][t + 1]; exit_date = arr["date"][t + 1]; why = "10일선"; t += 1; break
                else:
                    if arr["close"][t] < elow and t + 1 < b:
                        exit_px = arr["open"][t + 1]; exit_date = arr["date"][t + 1]; why = "손절(종가)"; t += 1; break
                    if arr["close"][t] < arr["ma20"][t] and t + 1 < b:
                        exit_px = arr["open"][t + 1]; exit_date = arr["date"][t + 1]; why = "20일선"; t += 1; break
                t += 1
            if exit_px is None:  # 아직 보유 중 → 마지막 종가로 평가
                exit_px = arr["close"][b - 1]; exit_date = arr["date"][b - 1]; why = "보유중"; t = b
            trades.append(dict(code=codes[j], name=arr["name"][j], date=edate, entry=entry,
                               exit_date=exit_date, exit=exit_px, why=why, days=t - j,
                               ret=exit_px / entry - 1 - COST))
            j = t if why != "보유중" else b  # 판 날 종가에 다시 살 수 있음
    return pd.DataFrame(trades)


def summary(tr):
    if tr.empty:
        return dict(n=0)
    w = tr.ret > 0
    return dict(n=len(tr), avg=tr.ret.mean() * 100, med=tr.ret.median() * 100, win=w.mean() * 100,
                avg_win=tr.ret[w].mean() * 100 if w.any() else 0, avg_loss=tr.ret[~w].mean() * 100 if (~w).any() else 0,
                total=tr.ret.sum() * 100, days=tr.days.mean(),
                top5_out=tr.ret.sort_values().iloc[:-5].mean() * 100 if len(tr) > 5 else np.nan)


def account(tr, f, slots=3, start=30_000_000, key=None):
    """동시 slots 종목, 신호 날 종가에 (그날 자산 ÷ slots)어치. 신호가 많으면 그날 대금 큰 순서."""
    if tr.empty:
        return dict(final=start, mdd=0, cagr=0), None
    val = f.set_index(["code", "date"]).value
    tr = tr.copy()
    tr["value"] = [val.get((c, d), 0) for c, d in zip(tr.code, tr.date)] if key is None else tr[key].to_numpy()
    closes = f.pivot(index="date", columns="code", values="close").ffill()
    dates = closes.index[closes.index >= tr.date.min()]
    cash, pos, curve, taken = start, {}, [], []
    by_day = {d: g.sort_values("value", ascending=False) for d, g in tr.groupby("date")}
    for d in dates:
        for key in [k for k, p in pos.items() if p["exit_date"] <= d]:
            p = pos.pop(key); cash += p["sh"] * p["exit"] * (1 - COST)
        eq = cash + sum(p["sh"] * closes.at[d, p["code"]] for p in pos.values())
        if d in by_day:
            for _, r in by_day[d].iterrows():
                if len(pos) >= slots:
                    break
                if (r.code, ) in [(p["code"],) for p in pos.values()]:
                    continue
                amt = min(eq / slots, cash)
                sh = int(amt // r.entry)
                if sh <= 0:
                    continue
                cash -= sh * r.entry
                pos[(r.code, d)] = dict(code=r.code, sh=sh, exit=r.exit, exit_date=r.exit_date)
                taken.append(r)
        eq = cash + sum(p["sh"] * closes.at[d, p["code"]] for p in pos.values())
        curve.append((d, eq))
    c = pd.Series(dict(curve))
    mdd = (c / c.cummax() - 1).min() * 100
    yrs = (c.index[-1] - c.index[0]).days / 365.25
    return dict(final=c.iloc[-1], mdd=mdd, cagr=((c.iloc[-1] / start) ** (1 / yrs) - 1) * 100, n=len(taken)), c


def main():
    stocks, px, k = load()
    f = features(px, stocks, k)
    f = f[f.date >= pd.Timestamp("2022-07-01")].reset_index(drop=True)
    lines = []
    P = lambda *a: (print(*a), lines.append(" ".join(str(x) for x in a)))

    P(f"기간 {f.date.min().date()} ~ {f.date.max().date()}, 종목 {f.code.nunique()}")
    kospi_on = (f.drop_duplicates("date").set_index("date").eval("kospi > ma60")).mean()
    P(f"코스피 > 60일선 날 비율 {kospi_on*100:.0f}%")

    # 대한광통신 26-02-20 재현 확인
    base = base_signal(f, 0.7)
    row = f[(f.code == "010170") & (f.date == "2026-02-20")]
    P("대한광통신 02-20:", row[["close", "low", "ma10", "ma20", "ma50", "rng", "rngp", "v10", "v50", "volume", "v20", "r126_x", "hi250"]].round(3).to_dict("records"),
      "기본 신호", bool(base[row.index].iloc[0]) if len(row) else None)

    res = []
    # 1) 원본
    for ct in (0.5, 0.7, 1.0):
        tr = simulate(f, base_signal(f, ct), "orig")
        res.append(dict(name=f"원본 수축≤{ct}", **summary(tr)))
    # 2) 단계별 (수축 0.7)
    s0 = base_signal(f, 0.7)
    f["rs"] = f.r126_x - f.r126_y
    def lead(gap, near):
        return (f.rs >= gap) & (f.close >= f.hi250 * near)
    mk = f.kospi > f.ma60
    nolim = f.chg <= 0.15
    steps = [
        ("원본", s0, "orig"),
        ("+①주도주(RS+30%p·고점90%)", s0 & lead(0.3, 0.9), "orig"),
        ("+②코스피60일선", s0 & lead(0.3, 0.9) & mk, "orig"),
        ("+③+15%제외", s0 & lead(0.3, 0.9) & mk & nolim, "orig"),
        ("+④종가손절 (10일선)", s0 & lead(0.3, 0.9) & mk & nolim, "close10"),
        ("+⑤20일선 = 국장판", s0 & lead(0.3, 0.9) & mk & nolim, "kor"),
    ]
    P("\n[단계별, 수축≤0.7]")
    trs = {}
    for name, sg, mode in steps:
        tr = simulate_mode(f, sg, mode)
        trs[name] = tr
        res.append(dict(name=name, **summary(tr)))
        P(fmt(name, summary(tr)))

    # 3) 주도주 숫자·수축 기준 여러 값 (국장판)
    P("\n[국장판 숫자 바꿔 보기]")
    grid = []
    for ct, gap, near in itertools.product((0.5, 0.7, 1.0), (0.0, 0.2, 0.3, 0.5), (0.8, 0.9, 0.95)):
        sg = base_signal(f, ct) & lead(gap, near) & mk & nolim
        tr = simulate(f, sg, "kor")
        sm = summary(tr)
        grid.append(dict(contract=ct, rs=gap, near=near, **sm))
    gd = pd.DataFrame(grid)
    gd.to_csv(OUT / "grid.csv", index=False)
    P(gd.round(2).to_string())

    # 4) 기본 국장판 상세: 연도·청산 사유·계좌
    tr = trs["+⑤20일선 = 국장판"]
    tr.to_csv(OUT / "trades_kor.csv", index=False)
    tr["year"] = pd.to_datetime(tr.date).dt.year
    P("\n[국장판 연도별]")
    for y, g in tr.groupby("year"):
        P(fmt(str(y), summary(g)))
    P("\n[청산 사유]", tr.why.value_counts().to_dict())
    P("\n[가장 큰 수익 10]")
    P(tr.sort_values("ret", ascending=False).head(10)[["date", "name", "entry", "exit_date", "exit", "days", "ret"]].to_string())
    for name in ("원본", "+⑤20일선 = 국장판"):
        acc, curve = account(trs[name], f)
        P(f"\n[계좌 3천만·3종목] {name}: 최종 {acc['final']/1e4:,.0f}만 · 연 {acc['cagr']:.1f}% · 최대 낙폭 {acc['mdd']:.1f}% · 실제 매매 {acc.get('n')}건")
        if curve is not None:
            yr = curve.groupby(curve.index.year).last()
            P("  연말 잔고(만):", (yr / 1e4).round(0).astype(int).to_dict())
    (OUT / "report.txt").write_text("\n".join(lines), encoding="utf-8")


def simulate_mode(f, sg, mode):
    if mode == "close10":  # 종가 손절 + 10일선
        f2 = f.copy(); f2["ma20"] = f2["ma10"]
        return simulate(f2, sg, "kor")
    return simulate(f, sg, mode)


def fmt(name, s):
    if not s.get("n"):
        return f"{name}: 0건"
    return (f"{name}: {s['n']}건 평균 {s['avg']:+.2f}% 중앙 {s['med']:+.2f}% 승률 {s['win']:.0f}% "
            f"이길때 {s['avg_win']:+.1f}% 질때 {s['avg_loss']:+.1f}% 보유 {s['days']:.0f}일 최고5건뺌 {s['top5_out']:+.2f}%")


if __name__ == "__main__":
    main()
