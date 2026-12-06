"""🔥 V1 15분 VWMA100 돌파 롱 · 🔥 V2 15분 VWMA100 돌파 숏 — 기존 엔진(core.replay) ↔ Freqtrade 백테스트 대조.

옮김이 맞는지만 봄 (성과 비교 아님). 같은 1분봉 파일로
  (a) 기존 엔진: V1·V2 를 새 장부로 처음부터 재생 (rules.V1·V2 · core.replay, 숫자 그대로, 장부 두 개)
  (b) Freqtrade: freqtrade_strategies/BulljangV.py 의 BulljangV1·BulljangV2 를 따로 백테스트 (장부 레버리지 1·2)
  (c) 참고: 둘을 can_short 봇 하나로 합친 BulljangV12Combined (장부 레버리지 1) — 구조 선택 근거
를 돌려 신호 시각·방향·진입가·청산 시각·청산가·청산 이유를 줄마다 맞춰 봄.

실행 (freqtrade 2026.11 + duckdb + python-dotenv 가 깔린 파이썬):
  python -m research.freqtrade_v12.compare --klines <1분봉 csv> --funding <펀딩 csv> --work <작업 폴더>
결과: <작업 폴더>/compare.md · engine.json · ft_<전략>_lev<n>.json
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import subprocess
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from research.freqtrade_m3.compare import MIN, iso, load_bars, load_rates, write_ft_data  # noqa: E402

SIDE_TXT = {1: "롱", -1: "숏"}


def run_engine(bars, rates) -> tuple[list[dict], list[dict]]:
    from kiwoom_trading.strategies.crypto_bulljang import core, rules
    ctx = core.Context(bars)
    rs = []
    for code in ("V1", "V2"):
        r = copy.deepcopy(rules.BY_CODE[code])
        r.paused = False
        rs.append(r)
    st = core.State(last_t=bars[0].t - 1, started_t=bars[0].t)
    trades = core.replay(ctx, st, rates, rules=rs)
    keys = ("code", "side", "signal_t", "entry_t", "entry", "stop", "exit_t", "exit", "reason", "frac1", "frac2")
    out = [{k: t[k] for k in keys} for t in trades]
    for code in ("V1", "V2"):
        p = st.book(code).pos
        if p is not None:
            out.append({"code": code, "side": p.side, "signal_t": p.signal_t, "entry_t": p.entry_t, "entry": p.entry,
                        "stop": p.stop, "exit_t": None, "exit": None, "reason": "보유 중",
                        "frac1": p.notional[0] / p.eq0[0], "frac2": p.notional[1] / p.eq0[1]})
    out.sort(key=lambda t: (t["signal_t"], t["code"]))
    cancels = [e for e in st.events if e["type"] in ("cancel", "skip")]
    return out, cancels


def run_freqtrade(work: str, strategy: str, strategy_path: str, lev: int, bars, reuse: bool = False) -> list[dict]:
    saved = os.path.join(work, f"ft_{strategy}_lev{lev}.json")
    if reuse and os.path.exists(saved):
        with open(saved, encoding="utf-8") as f:
            return json.load(f)
    with open(os.path.join(ROOT, "freqtrade_strategies", "config.example.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    cfg["strategy"] = strategy
    cfg["bulljang"]["book_leverage"] = lev
    cfg["strategy_path"] = strategy_path
    cfg["datadir"] = os.path.join(work, "data", "binance")
    cfg["user_data_dir"] = work
    cfg["dataformat_ohlcv"] = "feather"
    cfg["bot_name"] = f"bulljang_{strategy.lower()}"
    tag = f"{strategy}_lev{lev}"
    path = os.path.join(work, f"config_{tag}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=True, indent=2)
    start = datetime.fromtimestamp(bars[0].t / 1000, tz=timezone.utc).strftime("%Y%m%d")
    out = os.path.join(work, f"bt_{tag}")
    os.makedirs(out, exist_ok=True)
    cmd = [sys.executable, "-m", "freqtrade", "backtesting", "-c", path, "--timerange", f"{start}-",
           "--export", "trades", "--backtest-directory", out, "--cache", "none"]
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    with open(os.path.join(work, f"bt_{tag}.log"), "w", encoding="utf-8") as f:
        f.write(r.stdout + "\n" + r.stderr)
    if r.returncode != 0:
        raise SystemExit(f"freqtrade 실패 ({tag}) — {out}.log\n{r.stderr[-2000:]}")
    from freqtrade.data.btanalysis import load_backtest_data
    df = load_backtest_data(out)
    rows = []
    for _, t in df.iterrows():
        ent = int(t["open_date"].timestamp() * 1000)
        rows.append({"signal_t": ent - MIN, "entry_t": ent, "entry": float(t["open_rate"]),
                     "side": -1 if bool(t["is_short"]) else 1, "tag": t.get("enter_tag"),
                     "exit_t": int(t["close_date"].timestamp() * 1000), "exit": float(t["close_rate"]),
                     "reason": t["exit_reason"], "notional": float(t["amount"]) * float(t["open_rate"]),
                     "profit_abs": float(t["profit_abs"]), "stop": float(t["stop_loss_abs"])})
    return rows


def same_reason(e: str, f: str) -> bool:
    return e == f or (e == "손절" and f in ("stop_loss", "손절")) or (e == "보유 중" and f == "force_exit")


def tick_round(px: float, side: int) -> float:
    """Freqtrade 손절가 가격 단위(0.01) 맞춤: 롱 올림 · 숏 내림 (Trade.adjust_stop_loss)."""
    x = round(px * 100, 6)
    return (math.ceil(x) if side > 0 else math.floor(x)) / 100


def early_stop(e: dict, f: dict, bar) -> bool:
    """FT 만 손절: FT 손절 1분봉의 저가(롱)·고가(숏)가 FT 손절가(0.01 맞춤)에는 닿고 원본 손절가에는 안 닿음."""
    if bar is None or f["reason"] != "stop_loss":
        return False
    if e["side"] > 0:
        return bar.l <= f["stop"] + 1e-9 and bar.l > e["stop"]
    return bar.h >= f["stop"] - 1e-9 and bar.h < e["stop"]


def compare(eng: list[dict], ft: list[dict], lev: int | None, bars_by_t: dict | None = None) -> tuple[list[str], dict]:
    """엔진 매매와 Freqtrade 매매를 (신호 시각, 방향)으로 짝지어 표 줄 만들기. lev None = 명목 비교 안 함."""
    by = {(t["signal_t"], t["side"]): t for t in ft}
    lines, used = [], set()
    bars_by_t = bars_by_t or {}
    n = {"ok": 0, "tick": 0, "early": 0, "bad": 0, "miss": 0, "extra": 0}
    cash = 1000.0
    for i, e in enumerate(eng, 1):
        key = (e["signal_t"], e["side"])
        f = by.get(key)
        sd = SIDE_TXT[e["side"]]
        if f is None:
            n["miss"] += 1
            lines.append(f"| {i} | {e['code']} | {iso(e['signal_t'])} | {sd} / – | {e['entry']:.2f} / – | "
                         f"{iso(e['exit_t']) if e['exit_t'] else '보유 중'} / – | {e['exit'] or 0:.4f} / – | "
                         f"{e['reason']} / 없음 | – | ✗ Freqtrade 에 없음 |")
            continue
        used.add(key)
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
                   and abs(f["exit"] - tick_round(e["exit"], e["side"])) < 1e-9)
        early = (not tick_up and "청산 시각" in checks and abs(f["entry"] - e["entry"]) <= 1e-9
                 and early_stop(e, f, bars_by_t.get(f["exit_t"])))
        if not checks:
            n["ok"] += 1
            verdict = "✓ 같음"
        elif tick_up:
            n["tick"] += 1
            verdict = "△ 청산가만 다름 (FT 손절가 0.01 단위 맞춤)"
        elif early:
            n["early"] += 1
            bar = bars_by_t[f["exit_t"]]
            verdict = (f"△ FT 만 먼저 손절 — 그 봉 {'저가' if e['side'] > 0 else '고가'} "
                       f"{bar.l if e['side'] > 0 else bar.h:.2f} 가 FT 손절가 {f['stop']:.2f} 에만 닿음 (원본 {e['stop']:.4f})")
        else:
            n["bad"] += 1
            verdict = "✗ " + "·".join(checks) + " 다름"
        if lev is None:
            fr = "–"
        else:
            frac_e = e["frac1"] if lev == 1 else e["frac2"]
            fr = f"{frac_e:.3f} / {f['notional'] / cash:.3f}"
            cash += f["profit_abs"]
        lines.append(f"| {i} | {e['code']} | {iso(e['signal_t'])} | {sd} / {SIDE_TXT[f['side']]} | "
                     f"{e['entry']:.2f} / {f['entry']:.2f} | "
                     f"{iso(e['exit_t']) if e['exit_t'] else '보유 중'} / {iso(f['exit_t'])} | "
                     f"{(e['exit'] or 0):.4f} / {f['exit']:.4f} | {e['reason']} / {f['reason']} | {fr} | {verdict} |")
    for f in ft:
        if (f["signal_t"], f["side"]) not in used:
            n["extra"] += 1
            lines.append(f"| – | – | {iso(f['signal_t'])} | – / {SIDE_TXT[f['side']]} | – / {f['entry']:.2f} | "
                         f"– / {iso(f['exit_t'])} | – / {f['exit']:.4f} | – / {f['reason']} | – | ✗ 엔진에 없음 |")
    return lines, n


HEAD = ["| # | 기법 | 신호(UTC) | 방향 엔진/FT | 진입가 엔진/FT | 청산 시각 엔진/FT | 청산가 엔진/FT | "
        "청산 이유 엔진/FT | 명목÷잔고 엔진/FT | 판정 |", "|---|---|---|---|---|---|---|---|---|---|"]


def summary(n: dict) -> str:
    return (f"모두 같음 {n['ok']}건 · 청산가만 1틱 안 다름 {n['tick']}건 · FT 만 먼저 손절(손절가 0.01 맞춤) {n['early']}건 · "
            f"그 밖에 다름 {n['bad']}건 · "
            f"FT 에 없음 {n['miss']}건 · 엔진에 없음 {n['extra']}건")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--klines", required=True)
    ap.add_argument("--funding", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--gap-test", action="store_true",
                    help="손절로 끝난 매매마다 그 1분봉 시가를 손절선 밖 1%로 바꿔 '갭 손절(시가 체결)' 경로도 대조 (가짜 시세)")
    ap.add_argument("--skip-combined", action="store_true", help="합친 봇(c) 대조 건너뜀")
    ap.add_argument("--reuse", action="store_true", help="작업 폴더에 ft_<전략>_lev<n>.json 이 있으면 백테스트 다시 안 돌림")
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
            b.o = round(t["stop"] * (1 - 0.01 * t["side"]), 2)
            b.l = min(b.l, b.o)
            b.h = max(b.h, b.o)
        eng, cancels = run_engine(bars, rates)
        note = f"- ⚠ 갭 시험: 손절 매매 {len(hit)}건의 손절 1분봉 시가를 손절선 밖 1%로 바꾼 가짜 시세"
    with open(os.path.join(a.work, "engine.json"), "w", encoding="utf-8") as f:
        json.dump({"trades": eng, "cancels": cancels}, f, ensure_ascii=False, indent=1)
    write_ft_data(bars, rates, os.path.join(a.work, "data", "binance"))
    bt = {b.t: b for b in bars}
    cnt = {c: sum(1 for t in eng if t["code"] == c) for c in ("V1", "V2")}
    md = ["# 🔥 V1 15분 VWMA100 돌파 롱 · 🔥 V2 15분 VWMA100 돌파 숏 엔진 ↔ Freqtrade 대조", "",
          f"- 1분봉 {len(bars):,}개 ({iso(bars[0].t)} ~ {iso(bars[-1].t)} UTC, 바이낸스 SOXLUSDT)",
          f"- 엔진 매매 V1 {cnt['V1']}건 · V2 {cnt['V2']}건 · 엔진 거른 신호·취소 {len(cancels)}건",
          *([note] if note else []), ""]
    sp = os.path.join(ROOT, "freqtrade_strategies")
    for lev in (1, 2):
        for code, strat in (("V1", "BulljangV1"), ("V2", "BulljangV2")):
            ft = run_freqtrade(a.work, strat, sp, lev, bars, a.reuse)
            with open(os.path.join(a.work, f"ft_{strat}_lev{lev}.json"), "w", encoding="utf-8") as f:
                json.dump(ft, f, ensure_ascii=False, indent=1)
            lines, n = compare([t for t in eng if t["code"] == code], ft, lev, bt)
            md += [f"## {code} ({strat}) 장부 레버리지 {lev}배 — {summary(n)}", "", *HEAD, *lines, ""]
    if not a.skip_combined:
        ft = run_freqtrade(a.work, "BulljangV12Combined", os.path.join(ROOT, "research", "freqtrade_v12"), 1, bars,
                           a.reuse)
        with open(os.path.join(a.work, "ft_BulljangV12Combined_lev1.json"), "w", encoding="utf-8") as f:
            json.dump(ft, f, ensure_ascii=False, indent=1)
        lines, n = compare(eng, ft, None, bt)
        # 놓친 엔진 매매 중 다른 기법 청산 1분봉과 진입 1분봉이 같은 건
        exits = {t["exit_t"] for t in eng if t["exit_t"]}
        by = {(t["signal_t"], t["side"]) for t in ft}
        miss = [t for t in eng if (t["signal_t"], t["side"]) not in by]
        same_bar = sum(1 for t in miss if t["entry_t"] in exits)
        md += [f"## 참고: 한 봇으로 합침 (BulljangV12Combined, can_short, 1배) — {summary(n)}", "",
               f"- FT 에 없는 엔진 매매 {len(miss)}건 중 {same_bar}건은 진입 1분봉이 반대 기법 청산 1분봉과 같음", "",
               *HEAD, *lines, ""]
    with open(os.path.join(a.work, "compare.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
