"""🔥 M3 15분 골든크로스 — 기존 엔진(core.replay) ↔ Freqtrade 백테스트 대조 (옮김이 맞는지만 봄, 성과 비교 아님).

같은 1분봉 파일로
  (a) 기존 엔진: M3 하나만 새 장부로 처음부터 재생 (rules.M3 · core.replay, 숫자 그대로)
  (b) Freqtrade: freqtrade_strategies/BulljangM3.py 백테스트 (장부 레버리지 1·2)
를 돌려 신호 시각·방향·진입가·청산 시각·청산가·청산 이유·명목 비율을 줄마다 맞춰 봄.

필요: freqtrade 2026.11 + duckdb + python-dotenv 가 깔린 파이썬 (엔진 import 용).
실행 예 (가상환경 파이썬으로):
  python -m research.freqtrade_m3.compare --klines D:/Ellie/trading/data/crypto_paper/bulljang_SOXLUSDT/klines_1m.csv \
      --funding D:/Ellie/trading/data/crypto_paper/SOXLUSDT/funding.csv --work <작업 폴더>
결과: <작업 폴더>/compare.md (표) · engine.json · ft_lev1.json · ft_lev2.json
네트워크: Freqtrade 가 바이낸스 선물 종목 정보(exchangeInfo)를 한 번 읽음. 시세는 파일에서만 읽음.
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import os
import subprocess
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

PAIR = "SOXL/USDT:USDT"
MIN = 60_000


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%m-%d %H:%M")


def load_bars(path: str):
    from kiwoom_trading.strategies.crypto_bulljang import core
    with open(path, newline="") as f:
        return [core.Bar(int(r["t"]), float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]), float(r["v"]))
                for r in csv.DictReader(f)]


def load_rates(path: str) -> list[tuple[int, float]]:
    with open(path, newline="") as f:
        return [(int(r["t"]), float(r["rate"])) for r in csv.DictReader(f)]


# ── (a) 기존 엔진 ──
def run_engine(bars, rates) -> list[dict]:
    from kiwoom_trading.strategies.crypto_bulljang import core, rules
    ctx = core.Context(bars)
    m3 = copy.deepcopy(rules.BY_CODE["M3"])
    m3.paused = False
    st = core.State(last_t=bars[0].t - 1, started_t=bars[0].t)
    trades = core.replay(ctx, st, rates, rules=[m3])
    bk = st.book("M3")
    out = [{k: t[k] for k in ("signal_t", "entry_t", "entry", "stop", "exit_t", "exit", "reason", "frac1", "frac2",
                              "net1", "net2")} for t in trades]
    if bk.pos is not None:
        p = bk.pos
        out.append({"signal_t": p.signal_t, "entry_t": p.entry_t, "entry": p.entry, "stop": p.stop, "exit_t": None,
                    "exit": None, "reason": "보유 중", "frac1": p.notional[0] / p.eq0[0], "frac2": p.notional[1] / p.eq0[1],
                    "net1": None, "net2": None})
    cancels = [e for e in st.events if e["type"] in ("cancel", "skip")]
    return out, cancels


# ── (b) Freqtrade ──
def write_ft_data(bars, rates, datadir: str):
    import pandas as pd
    from freqtrade.data.history import get_datahandler
    from freqtrade.enums import CandleType
    from pathlib import Path
    os.makedirs(os.path.join(datadir, "futures"), exist_ok=True)
    dh = get_datahandler(Path(datadir), "feather")
    df = pd.DataFrame({"date": pd.to_datetime([b.t for b in bars], unit="ms", utc=True),
                       "open": [b.o for b in bars], "high": [b.h for b in bars], "low": [b.l for b in bars],
                       "close": [b.c for b in bars], "volume": [b.v for b in bars]})
    dh.ohlcv_store(PAIR, "1m", df, CandleType.FUTURES)
    # 15분봉: 원본 core.TF 와 똑같이 1분봉을 UTC 15분 단위로 묶음 (첫 묶음이 모자라도 한 봉)
    g = df.groupby(df["date"].dt.floor("15min"), sort=True)
    d15 = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
                        "close": g["close"].last(), "volume": g["volume"].sum()}).reset_index()
    dh.ohlcv_store(PAIR, "15m", d15, CandleType.FUTURES)
    # 펀딩: 원본 엔진과 같은 바이낸스 fundingRate. 표시 가격(mark)은 없어서 그 시각 1분봉 시가로 대신함
    {b.t: b.o for b in bars}
    fr = [(round(t / MIN) * MIN, r) for t, r in rates]
    fr = [(t, r) for t, r in fr if bars[0].t - 8 * 3600_000 <= t <= bars[-1].t]
    fdf = pd.DataFrame({"date": pd.to_datetime([t for t, _ in fr], unit="ms", utc=True),
                        "funding_rate": [r for _, r in fr]})
    # Freqtrade 의 바이낸스 펀딩·표시 가격 시간봉은 1h. 펀딩 줄은 펀딩 시각에만, 표시 가격은 매시 1분봉 시가
    dh.ohlcv_store(PAIR, "1h", fdf, CandleType.FUNDING_RATE)
    mk = [(b.t, b.o) for b in bars if b.t % 3600_000 == 0]
    mdf = pd.DataFrame({"date": pd.to_datetime([t for t, _ in mk], unit="ms", utc=True),
                        "open": [o for _, o in mk], "high": [o for _, o in mk], "low": [o for _, o in mk],
                        "close": [o for _, o in mk], "volume": 0.0})
    dh.ohlcv_store(PAIR, "1h", mdf, CandleType.MARK)


def run_freqtrade(work: str, lev: int, bars) -> list[dict]:
    with open(os.path.join(ROOT, "freqtrade_strategies", "config.example.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    cfg["bulljang"]["book_leverage"] = lev
    cfg["strategy_path"] = os.path.join(ROOT, "freqtrade_strategies")
    cfg["datadir"] = os.path.join(work, "data", "binance")
    cfg["user_data_dir"] = work
    cfg["dataformat_ohlcv"] = "feather"
    path = os.path.join(work, f"config_lev{lev}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=True, indent=2)
    start = datetime.fromtimestamp(bars[0].t / 1000, tz=timezone.utc).strftime("%Y%m%d")
    out = os.path.join(work, f"bt_lev{lev}")
    os.makedirs(out, exist_ok=True)
    cmd = [sys.executable, "-m", "freqtrade", "backtesting", "-c", path, "--timerange", f"{start}-",
           "--export", "trades", "--backtest-directory", out, "--cache", "none"]
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    with open(os.path.join(work, f"bt_lev{lev}.log"), "w", encoding="utf-8") as f:
        f.write(r.stdout + "\n" + r.stderr)
    if r.returncode != 0:
        raise SystemExit(f"freqtrade 실패 (레버리지 {lev}) — {out}.log\n{r.stderr[-2000:]}")
    from freqtrade.data.btanalysis import load_backtest_data
    df = load_backtest_data(out)
    rows = []
    for _, t in df.iterrows():
        ent = int(t["open_date"].timestamp() * 1000)
        ext = int(t["close_date"].timestamp() * 1000)
        rows.append({"signal_t": ent - MIN, "entry_t": ent, "entry": float(t["open_rate"]),
                     "exit_t": ext, "exit": float(t["close_rate"]), "reason": t["exit_reason"],
                     "notional": float(t["amount"]) * float(t["open_rate"]), "stake": float(t["stake_amount"]),
                     "lev": float(t["leverage"]), "profit_abs": float(t["profit_abs"]),
                     "stop": float(t["stop_loss_abs"]),
                     "is_open": bool(t.get("is_open", False))})
    return rows


def same_reason(e: str, f: str) -> bool:
    if e == f:
        return True
    return (e == "손절" and f in ("stop_loss", "손절")) or (e == "보유 중" and f == "force_exit")


def compare(eng: list[dict], ft: list[dict], lev: int) -> tuple[list[str], int, int, int]:
    """엔진 매매와 Freqtrade 매매를 신호 시각으로 짝지어 표 줄 만들기."""
    by = {t["signal_t"]: t for t in ft}
    lines, ok, tick, bad = [], 0, 0, 0
    used = set()
    cash = 1000.0                      # Freqtrade 잔고 (dry_run_wallet) — 명목 ÷ 잔고 비교용
    for i, e in enumerate(eng, 1):
        f = by.get(e["signal_t"])
        frac_e = e["frac1"] if lev == 1 else e["frac2"]
        if f is None:
            bad += 1
            lines.append(f"| {i} | {iso(e['signal_t'])} | 롱 / – | {e['entry']:.2f} / – | {e['stop']:.4f} / – | "
                         f"{iso(e['exit_t']) if e['exit_t'] else '–'} / – | {e['exit'] or 0:.4f} / – | {e['reason']} / 없음 | {frac_e:.3f} / – | ✗ Freqtrade 에 없음 |")
            continue
        used.add(e["signal_t"])
        frac_f = f["notional"] / cash if cash else 0
        checks = []
        if abs(f["entry"] - e["entry"]) > 1e-9:
            checks.append("진입가")
        if e["exit_t"] is not None and f["exit_t"] != e["exit_t"]:
            checks.append("청산 시각")
        if e["exit"] is not None and abs(f["exit"] - e["exit"]) > 1e-6:
            checks.append("청산가")
        if not same_reason(e["reason"], f["reason"]):
            checks.append("청산 이유")
        tick_up = (checks == ["청산가"] and e["reason"] == "손절"
                   and abs(f["exit"] - math.ceil(round(e["exit"] * 100, 6)) / 100) < 1e-9)
        verdict = ("✓ 같음" if not checks else
                   "△ 청산가만 다름 (FT 손절가 0.01 단위 올림)" if tick_up else "✗ " + "·".join(checks) + " 다름")
        if not checks:
            ok += 1
        elif tick_up:
            tick += 1
        else:
            bad += 1
        lines.append(f"| {i} | {iso(e['signal_t'])} | 롱 / {'롱' if f['lev'] else '?'} | {e['entry']:.2f} / {f['entry']:.2f} | {e['stop']:.4f} / {f['stop']:.2f} | "
                     f"{iso(e['exit_t']) if e['exit_t'] else '보유 중'} / {iso(f['exit_t'])} | "
                     f"{(e['exit'] or 0):.4f} / {f['exit']:.4f} | {e['reason']} / {f['reason']} | {frac_e:.3f} / {frac_f:.3f} | {verdict} |")
        cash += f["profit_abs"]
    for f in ft:
        if f["signal_t"] not in used:
            bad += 1
            lines.append(f"| – | {iso(f['signal_t'])} | – / 롱 | – / {f['entry']:.2f} | – / {f['stop']:.2f} | – / {iso(f['exit_t'])} | – / {f['exit']:.4f} | – / {f['reason']} | – | ✗ 엔진에 없음 |")
    return lines, ok, tick, bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--klines", required=True)
    ap.add_argument("--funding", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--gap-test", action="store_true",
                    help="손절로 끝난 매매마다 그 1분봉 시가를 손절선 −1%로 바꿔 '갭 손절(시가 체결)' 경로도 대조 (가짜 시세, 확인용)")
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    bars = load_bars(a.klines)
    rates = load_rates(a.funding)
    eng, cancels = run_engine(bars, rates)
    note = ""
    if a.gap_test:
        idx = {b.t: i for i, b in enumerate(bars)}
        hit = [t for t in eng if t["reason"] == "손절"]
        for t in hit:
            b = bars[idx[t["exit_t"]]]
            b.o = round(t["stop"] * 0.99, 2)
            b.l = min(b.l, b.o)
            b.h = max(b.h, b.o)
        eng, cancels = run_engine(bars, rates)
        note = f"- ⚠ 갭 시험: 손절 매매 {len(hit)}건의 손절 1분봉 시가를 손절선 −1%로 바꾼 가짜 시세"
    json.dump({"trades": eng, "cancels": cancels}, open(os.path.join(a.work, "engine.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    write_ft_data(bars, rates, os.path.join(a.work, "data", "binance"))
    md = ["# 🔥 M3 15분 골든크로스 엔진 ↔ Freqtrade 대조", "",
          f"- 1분봉 {len(bars):,}개 ({iso(bars[0].t)} ~ {iso(bars[-1].t)} UTC, 바이낸스 SOXLUSDT)",
          f"- 엔진 매매 {len(eng)}건 · 엔진 거른 신호·취소 {len(cancels)}건", *([note] if note else []), ""]
    for lev in (1, 2):
        ft = run_freqtrade(a.work, lev, bars)
        json.dump(ft, open(os.path.join(a.work, f"ft_lev{lev}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        lines, ok, tick, bad = compare(eng, ft, lev)
        md += [f"## 장부 레버리지 {lev}배 — 모두 같음 {ok}건 · 청산가만 1틱 안 다름 {tick}건 · 그 밖에 다름 {bad}건", "",
               "| # | 신호(UTC) | 방향 엔진/FT | 진입가 엔진/FT | 손절가 엔진/FT | 청산 시각 엔진/FT | 청산가 엔진/FT | 청산 이유 엔진/FT | 명목÷잔고 엔진/FT | 판정 |",
               "|---|---|---|---|---|---|---|---|---|---|", *lines, ""]
    open(os.path.join(a.work, "compare.md"), "w", encoding="utf-8").write("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
