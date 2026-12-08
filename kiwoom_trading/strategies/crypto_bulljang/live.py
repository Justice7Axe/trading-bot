"""🔥 불장단타왕 SOXLUSDT 선물 가상 매매 — 한 번 실행하면 지난번 다음 1분봉부터 끝난 봉을 모두 순서대로 재생한다.

작업 스케줄러 EllieTrading_CryptoAlign(15분마다)이 부르는 crypto_align.live 가 이 run() 을 함께 부른다 (새 예약 작업 없음).
    python -m kiwoom_trading.strategies.crypto_bulljang.live                 # 재생 + 알림 + 리포트 (+ 09시 뒤 첫 실행이면 일지)
    python -m kiwoom_trading.strategies.crypto_bulljang.live --no-telegram
    python -m kiwoom_trading.strategies.crypto_bulljang.live --check 2       # 확인용: 최근 2일 1분봉을 새 장부로 돌려 기법별 신호 수만 출력 (저장·알림 없음)

2026-12-08 오너 '이 숏만 켬': 새 진입은 rules.SOXL_ACTIVE(📰 N1 뉴스 급등 숏)만. 다른 기법은 들고 있던 포지션만 규칙대로 청산.
실제 주문은 내지 않는다 (가상 장부: data/crypto_paper/bulljang_SOXLUSDT/state.json·trades.csv·klines_1m.csv).
첫 실행 때는 그 시각 이후 1분봉부터 시작한다.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

from kiwoom_trading.strategies.crypto_bulljang import core
from kiwoom_trading.strategies.crypto_bulljang.rules import BY_CODE, RULES, SOXL_ACTIVE

KST = timezone(timedelta(hours=9))
TRADE_COLS = ["code", "side", "signal_t", "entry_t", "entry", "stop", "exit_t", "exit", "reason", "parts",
              "frac1", "frac2", "fund", "net1", "net2", "cash1", "cash2", "liq2", "note", "logged_t"]
TEXT_COLS = {"code", "reason", "parts", "note"}


def kst(ms: int, fmt: str = "%m-%d %H:%M") -> str:
    return datetime.fromtimestamp(ms / 1000, KST).strftime(fmt)


def side_txt(side: int) -> str:
    return "롱" if side > 0 else "숏"


def label(code: str) -> str:
    r = BY_CODE.get(code)
    return r.label if r else f"🔥 {code}"


def trades_path() -> str:
    return os.path.join(core.data_dir(), "trades.csv")


def state_path() -> str:
    return os.path.join(core.data_dir(), "state.json")


def load_trades() -> list[dict]:
    path = trades_path()
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = {}
            for k, v in r.items():
                if k in TEXT_COLS:
                    d[k] = v
                elif k.endswith("_t") or k in ("side", "liq2"):
                    d[k] = int(float(v))
                else:
                    d[k] = float(v)
            out.append(d)
    return out


def _append_trades(trades: list[dict]) -> None:
    path = trades_path()
    new = not os.path.exists(path)
    now = int(time.time() * 1000)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(TRADE_COLS)
        for t in trades:
            t = {**t, "logged_t": now}
            w.writerow([t[k] for k in TRADE_COLS])


def _p(x: float) -> str:
    return f"{x * 100:+.2f}%"


def event_line(e: dict) -> str:
    """텔레그램 한 줄 (진입·청산·중단만)."""
    name = label(e["code"])
    if e["type"] == "open":
        r = BY_CODE.get(e["code"])
        if getattr(r, "no_stop", False):
            return (f"{name} {side_txt(e['side'])} 진입 {kst(e['t'], '%H:%M')} {e['price']:,.3f} "
                    f"(손절 없음 · 1시간 뒤 청산 · 재난 손절 {e['stop']:,.3f})")
        return f"{name} {side_txt(e['side'])} 진입 {kst(e['t'], '%H:%M')} {e['price']:,.3f} (손절 {e['stop']:,.3f})"
    if e["type"] == "partial":
        return f"{name} {side_txt(e['side'])} 일부 청산 {e['name']} {e['frac'] * 100:.0f}% {kst(e['t'], '%H:%M')} {e['price']:,.3f}"
    if e["type"] == "close":
        return (f"{name} {side_txt(e['side'])} 청산 {kst(e['t'], '%H:%M')} ({e['reason']}) {e['entry']:,.3f} → {e['exit']:,.3f} · "
                f"1배 {_p(e['net1'])} · 2배 {_p(e['net2'])}")
    if e["type"] == "halt":
        return f"{name} 오늘 새 진입 중단 ({e['why']})"
    return ""


def load_state(bars: list[core.Bar]) -> core.State:
    sp = state_path()
    if os.path.exists(sp):
        with open(sp, encoding="utf-8") as f:
            return core.State.from_json(json.load(f))
    st = core.State(last_t=bars[-1].t, started_t=bars[-1].t + core.MIN_MS)
    for r in RULES:
        st.book(r.code)
    logging.info("🔥 불장단타왕 가상 매매 시작 — %s 1분봉 다음부터", kst(bars[-1].t))
    return st


def save_state(st: core.State) -> None:
    tmp = state_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st.to_json(), f, ensure_ascii=False, indent=1)
    os.replace(tmp, state_path())


def load_peers() -> dict[str, list[core.Bar]]:
    """🔥 B16 방향 거르기용 NVDA·AMD 1분봉 (캐시 data/crypto_paper/bulljang_<종목>/). 받기 실패한 종목은 빠짐 → B16 새 진입 없음."""
    out = {}
    for sym in core.PEERS:
        try:
            out[sym] = core.load_1m(sym)
        except Exception as e:                       # 네트워크 등 — 다른 기법은 계속
            logging.warning("🔥 B16 함께 보는 종목 %s 1분봉 못 받음: %s", sym, e)
    return out


def run(telegram: bool = True, send_report: bool = False) -> core.State:
    from kiwoom_trading.strategies.crypto_align.core import load_funding
    bars = core.load_1m(core.SYMBOL)
    rates = load_funding(core.SYMBOL)
    st = load_state(bars)
    if not st.journal_day:
        st.journal_day = (datetime.fromtimestamp(st.started_t / 1000, timezone.utc).date() - timedelta(days=1)).isoformat()
    ctx = core.Context(bars, peers=load_peers())
    new_bars = sum(1 for b in bars if b.t > st.last_t)
    trades = core.replay(ctx, st, rates, allow=SOXL_ACTIVE)
    if trades:
        _append_trades(trades)
    save_state(st)
    logging.info("🔥 불장단타왕 1분봉 %d개 재생 (마지막 %s)", new_bars, kst(bars[-1].t))
    for e in st.events:
        if e["type"] != "skip":
            logging.info("🔥 %s", e)

    late_min = (time.time() * 1000 - (bars[-1].t + core.MIN_MS)) / 60000
    lines = [event_line(e) for e in st.events]
    lines = [x for x in lines if x]
    if telegram and lines:
        from kiwoom_trading.common.telegram import send_telegram_message
        text = f"🔥 불장단타왕 {core.SYMBOL} 가상\n" + "\n".join(lines)
        if late_min > 20:
            text += f"\n(판정 {late_min:.0f}분 늦음 — PC 꺼짐·절전)"
        send_telegram_message(text)

    from kiwoom_trading.strategies.crypto_bulljang import report
    all_tr = load_trades()
    path = report.build(ctx, st, all_tr)

    # 일지: 끝난 하루(00:00~24:00 UTC = 한국 09:00~다음 날 09:00)마다 한 번, 빠진 날은 차례로
    sent = False
    last_done = datetime.fromisoformat(st.journal_day).date()
    today_utc = datetime.fromtimestamp((bars[-1].t + core.MIN_MS) / 1000, timezone.utc).date()
    day = last_done + timedelta(days=1)
    while day < today_utc:
        jpath = report.write_day(day, ctx, st, all_tr, send=telegram)
        logging.info("🔥 불장단타왕 일지 %s → %s", day, jpath)
        st.journal_day = day.isoformat()
        save_state(st)
        day += timedelta(days=1)
        sent = sent or telegram
    if telegram and (sent or send_report):
        from kiwoom_trading.common.telegram import send_telegram_document
        send_telegram_document(path, caption=f"🔥 불장단타왕 {core.SYMBOL} 가상 매매 리포트 (기법별 1배·2배)")
    return st


def check(days: float) -> dict:
    """확인용: 최근 days 일 1분봉을 새 장부로 재생해 기법별 신호·진입·청산·거른 수를 센다 (저장·알림 없음, 성과 주장용 아님)."""
    from kiwoom_trading.strategies.crypto_align.core import load_funding
    now = int(time.time() * 1000)
    start = now - int((days + 36) * core.DAY_MS)           # 4시간봉 SMA200 준비용 36일 더
    bars = [b for b in core.fetch_1m(core.SYMBOL, start) if b.t + core.MIN_MS <= now]
    rates = load_funding(core.SYMBOL)
    peers = {sym: [b for b in core.fetch_1m(sym, now - int((days + 3) * core.DAY_MS)) if b.t + core.MIN_MS <= now]
             for sym in core.PEERS}                  # B16 거르기용 (15분봉 VWMA100 = 25시간 + 여유)
    ctx = core.Context(bars, peers=peers)
    t0 = now - int(days * core.DAY_MS)
    st = core.State(last_t=t0 - 1, started_t=t0)
    trades = core.replay(ctx, st, rates, allow=SOXL_ACTIVE)
    cnt: dict[str, Counter] = {r.code: Counter() for r in RULES}
    skip_why: dict[str, Counter] = {r.code: Counter() for r in RULES}
    for e in st.events:
        cnt[e["code"]][e["type"]] += 1
        if e["type"] == "skip":
            skip_why[e["code"]][e["why"].split(" ")[0] if e["why"].startswith("손") else e["why"]] += 1
    print(f"확인용 재생: {kst(t0)} ~ {kst(bars[-1].t + core.MIN_MS)} (한국 시각), 1분봉 {sum(1 for b in bars if b.t >= t0):,}개")
    print(f"{'기법':<28}{'신호':>5}{'진입':>5}{'청산':>5}{'거름':>6}  거른 이유")
    for r in RULES:
        c = cnt[r.code]
        why = ", ".join(f"{k} {v}" for k, v in skip_why[r.code].most_common(3))
        print(f"{r.label:<28}{c['signal']:>5}{c['open']:>5}{c['close']:>5}{c['skip']:>6}  {why}")
    open_now = [b.code for b in st.books.values() if b.pos]
    print(f"끝난 매매 {len(trades)}건 · 지금 들고 있는 기법 {open_now or '없음'} (확인용 — 성과 판단에 쓰지 않음)")
    return {"counts": {k: dict(v) for k, v in cnt.items()}, "trades": trades}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-telegram", action="store_true")
    ap.add_argument("--send-report", action="store_true")
    ap.add_argument("--check", type=float, help="확인용: 최근 N일 신호 수만 출력")
    a = ap.parse_args()
    if a.check:
        check(a.check)
        return
    from kiwoom_trading.common.daily_store import PROJECT_ROOT
    log_dir = os.path.join(PROJECT_ROOT, "data", "logs")
    os.makedirs(log_dir, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(os.path.join(log_dir, f"crypto_align_{datetime.now():%Y%m}.log"), encoding="utf-8"),
                  logging.StreamHandler()])
    run(telegram=not a.no_telegram, send_report=a.send_report)


if __name__ == "__main__":
    main()
