"""🔥 M3 15분 골든크로스 — Freqtrade OKX 모의 봇 ↔ 기존 엔진 맞대기 (2026-12-07~, ETH-USDT-SWAP · MU-USDT-SWAP).

오너 지시 (2026-12-07): "ETH로 Freqtrade 모의 매매 나란히 돌려봐", "MU도 Freqtrade로 같이 돌려봐".
- ETH: 기존 엔진(crypto_bulljang.core.replay)으로 ETH 15분 M3 만 재생하는 신호 장부 (주문 없음)
  → data/okx_demo/signal_ETH-USDT-SWAP/ (trades.csv·state.json, okx_bulljang 신호 장부와 같은 형식). BTC·MU 장부와 안 섞음.
- MU: 기존 okx_bulljang 의 MU 모의 주문 장부(data/okx_demo/bulljang_MU-USDT-SWAP/demo_trades.csv)의 M3 건.
- Freqtrade 장부: data/okx_demo/freqtrade_<종목>/tradesv3.sqlite (freqtrade_strategies/okx_demo/run.py 가 씀).
- 하루 한 번(UTC 날짜가 바뀐 뒤 첫 실행 = 한국 09:00 뒤) 두 장부를 맞대어 data/okx_demo/freqtrade_compare/compare_<날짜>.md
  를 쓰고 텔레그램으로 보냄: 신호 시각·방향 일치, 진입·청산가 차이(미끄러짐), 청산 사유, 손익, 놓친/추가 신호, 원인 추정.
  성과 숫자로 규칙을 바꾸자고 하지 않음 (옮김·주문 계층 확인용).

부르는 곳: crypto_align.live (작업 EllieTrading_CryptoAlign, 15분마다) — .env.local FREQTRADE_OKX_ON=1 일 때만.

    python -m kiwoom_trading.strategies.okx_bulljang.freqtrade_compare            # ETH 신호 장부 갱신 + (때가 되면) 리포트
    python -m kiwoom_trading.strategies.okx_bulljang.freqtrade_compare --report   # 리포트만 지금 만들기 (텔레그램 없음)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from kiwoom_trading.common.daily_store import PROJECT_ROOT, load_env
from kiwoom_trading.strategies.crypto_bulljang import core
from kiwoom_trading.strategies.crypto_bulljang.live import TRADE_COLS, TEXT_COLS
from kiwoom_trading.strategies.crypto_bulljang.rules import BY_CODE
from kiwoom_trading.strategies.okx_bulljang import live

KST = timezone(timedelta(hours=9))
FT_INSTS = ["ETH-USDT-SWAP", "MU-USDT-SWAP"]
SIGNAL_INSTS = {"ETH-USDT-SWAP"}            # 기존 엔진 신호 장부를 따로 쌓는 종목 (MU 는 okx_bulljang 장부가 이미 있음)
CODE = "M3"
MATCH_MS = 31 * 60_000                       # 신호 시각이 이만큼 안이면 같은 신호로 봄 (15분봉 두 개까지 밀림 허용)
SEED = core.SEED
STALE_MIN = 10                               # Freqtrade 마지막 heartbeat 가 이보다 오래면 '안 도는 중' 경고
ABBR = ("약어 풀이 — M3: 15분봉 25·50 단순 이동평균 골든크로스 기법 · ETH: 이더리움 · MU: 마이크론 테크놀로지(미국 반도체 회사) 무기한 선물 · "
        "USDT: 테더, 1달러에 맞춘 코인 · SWAP: 만기 없는 선물(무기한 선물) · OKX: 코인 거래소 이름 · UTC: 세계 표준시 (한국 시각 −9시간) · "
        "SMA: Simple Moving Average, 단순 이동평균")


def okx_dir(*parts: str) -> str:
    d = os.path.join(PROJECT_ROOT, "data", "okx_demo", *parts)
    os.makedirs(d, exist_ok=True)
    return d


def signal_dir(inst: str) -> str:
    return okx_dir(f"signal_{inst}")


def ft_db(inst: str) -> str:
    return os.path.join(PROJECT_ROOT, "data", "okx_demo", f"freqtrade_{inst}", "tradesv3.sqlite")


def kst(ms: int | None, fmt: str = "%m-%d %H:%M") -> str:
    return datetime.fromtimestamp(ms / 1000, KST).strftime(fmt) if ms else "-"


def enabled_insts() -> list[str]:
    load_env()
    raw = os.getenv("FREQTRADE_OKX_INST", "")
    out = [x.strip().upper() for x in raw.split(",") if x.strip()] or list(FT_INSTS)
    return [x for x in out if x in FT_INSTS]


# ── ETH 신호 장부 (기존 엔진 재생만, 주문 없음) ───────────────────
def update_signal_ledger(inst: str) -> list[dict]:
    d = signal_dir(inst)
    bars = live.load_1m(inst, folder=d)
    rates = live.load_funding(inst, folder=d)
    st = live.load_state(inst, bars, folder=d)
    trades = core.replay(core.Context(bars), st, rates, rules=[BY_CODE[CODE]])
    if trades:
        live._append_csv(os.path.join(d, "trades.csv"), TRADE_COLS, trades)
    live._save_json(os.path.join(d, "state.json"), st.to_json())
    return trades


# ── 장부 읽기 ─────────────────────────────────────────────────────
def _ms(s: str | None) -> int | None:
    if not s:
        return None
    s = s.replace("T", " ").split("+")[0]
    fmt = "%Y-%m-%d %H:%M:%S.%f" if "." in s else "%Y-%m-%d %H:%M:%S"
    return int(datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).timestamp() * 1000)


def ft_reason(r: str | None) -> str:
    """Freqtrade 청산 사유 → 기존 엔진 말로."""
    r = r or ""
    if r in ("stoploss_on_exchange", "stop_loss", "손절", "liquidation"):
        return "손절" if r != "liquidation" else "강제청산"
    if r.startswith("시간 끝"):
        return "시간 끝"
    return r


def ref_reason(r: str | None) -> str:
    r = r or ""
    if "손절" in r:
        return "손절"
    if r.startswith("시간 끝"):
        return "시간 끝"
    return r


def load_ft(inst: str, db: str | None = None) -> list[dict]:
    """Freqtrade 거래 (enter_tag M3). 신호 시각 = 진입 시각을 분으로 내리고 1분 뺀 1분봉 = 기존 엔진 signal_t 와 같은 봉."""
    db = db or ft_db(inst)
    if not os.path.exists(db):
        return []
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        cur = con.execute("select id, is_open, open_date, close_date, open_rate, close_rate, amount, stake_amount, leverage, "
                          "exit_reason, close_profit_abs, funding_fees, fee_open_cost, fee_close_cost, initial_stop_loss, enter_tag "
                          "from trades order by open_date")
        cols = [c[0] for c in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        con.close()
    out, cash = [], SEED
    for r in rows:
        if (r["enter_tag"] or CODE) != CODE:
            continue
        ot = _ms(r["open_date"])
        pnl = r["close_profit_abs"] if not r["is_open"] else None
        out.append({"src": "ft", "id": r["id"], "open": bool(r["is_open"]), "signal_t": ot // 60_000 * 60_000 - 60_000,
                    "entry_t": ot, "entry": r["open_rate"], "exit_t": _ms(r["close_date"]), "exit": r["close_rate"],
                    "stop": r["initial_stop_loss"], "qty": r["amount"], "reason": ft_reason(r["exit_reason"]),
                    "raw_reason": r["exit_reason"] or "", "pnl": pnl, "fund": r["funding_fees"],
                    "fee": (r["fee_open_cost"] or 0) + (r["fee_close_cost"] or 0),
                    "net": pnl / cash if pnl is not None and cash else None})
        if pnl is not None:
            cash += pnl
    return out


def load_ref(inst: str) -> list[dict]:
    """기존 엔진 쪽 M3. ETH = 신호 장부(재생 체결), MU = okx_bulljang 모의 주문 장부(거래소 체결). 보유 중인 것도 넣음."""
    out = []
    if inst in SIGNAL_INSTS:
        d = signal_dir(inst)
        for t in live._read_csv(os.path.join(d, "trades.csv"), TEXT_COLS):
            if t["code"] != CODE:
                continue
            cash_after, net = t.get("cash1") or 0.0, t.get("net1") or 0.0
            pnl = cash_after * net / (1 + net) if 1 + net else None
            out.append({"src": "ref", "open": False, "signal_t": t["signal_t"], "entry_t": t["entry_t"], "entry": t["entry"],
                        "exit_t": t["exit_t"], "exit": t["exit"], "stop": t["stop"], "reason": ref_reason(t["reason"]),
                        "raw_reason": t["reason"], "pnl": pnl, "net": net, "fund": t.get("fund"), "qty": None, "sig_entry": None})
        sp = os.path.join(d, "state.json")
        if os.path.exists(sp):
            with open(sp, encoding="utf-8") as f:
                st = core.State.from_json(json.load(f))
            bk = st.books.get(CODE)
            if bk and bk.pos is not None:
                p = bk.pos
                out.append({"src": "ref", "open": True, "signal_t": p.signal_t, "entry_t": p.entry_t, "entry": p.entry,
                            "exit_t": None, "exit": None, "stop": p.stop, "reason": "", "raw_reason": "", "pnl": None,
                            "net": None, "fund": None, "qty": None, "sig_entry": None})
        return out
    for t in live.load_demo_trades(inst):
        if t["code"] != CODE:
            continue
        out.append({"src": "ref", "open": False, "signal_t": t["signal_t"], "entry_t": t["entry_t"], "entry": t["entry"],
                    "exit_t": t["exit_t"], "exit": t["exit"], "stop": t["stop"], "reason": ref_reason(t["reason"]),
                    "raw_reason": t["reason"], "pnl": t["pnl"], "net": t["net"], "fund": t["fund"], "qty": t["qty"],
                    "fee": t["fee"], "sig_entry": t.get("sig_entry")})
    p = live.load_demo(inst).books.get(CODE)
    if p and p.pos:
        q = p.pos
        out.append({"src": "ref", "open": True, "signal_t": q["signal_t"], "entry_t": q["entry_t"], "entry": q["entry"],
                    "exit_t": None, "exit": None, "stop": q["stop"], "reason": "", "raw_reason": "", "pnl": None, "net": None,
                    "fund": None, "qty": float(q["sz"]) * q["ct_val"], "sig_entry": q.get("sig_entry")})
    return out


# ── 맞대기 ────────────────────────────────────────────────────────
def match(ref: list[dict], ft: list[dict], tol: int = MATCH_MS) -> list[tuple[dict | None, dict | None]]:
    """신호 시각이 가장 가까운 것끼리 짝 (tol 안). 짝 없는 것은 (ref, None) 놓침 · (None, ft) 추가."""
    pairs, used = [], set()
    for r in sorted(ref, key=lambda x: x["signal_t"]):
        best = None
        for i, f in enumerate(ft):
            if i in used:
                continue
            gap = abs(f["signal_t"] - r["signal_t"])
            if gap <= tol and (best is None or gap < best[0]):
                best = (gap, i)
        if best is None:
            pairs.append((r, None))
        else:
            used.add(best[1])
            pairs.append((r, ft[best[1]]))
    pairs += [(None, f) for i, f in enumerate(ft) if i not in used]
    return sorted(pairs, key=lambda p: (p[0] or p[1])["signal_t"])


def pct(a: float | None, b: float | None) -> float | None:
    return (a / b - 1) * 100 if a and b else None


def causes(inst: str, r: dict | None, f: dict | None, alive: callable = lambda t: True) -> list[str]:
    """차이 원인 추정 (규칙으로 정해 둔 문장, 확정 아님)."""
    out = []
    feed = ("Freqtrade 는 OKX 모의 시세로, 기존 엔진은 OKX 실전 공개 시세로 15분봉을 만듦 (두 시세는 0.01~0.02% 다름) — "
            "SMA25·SMA50 이 거의 붙어 있던 봉이면 한쪽만 교차가 남")
    if r is not None and f is None:
        if not alive(r["signal_t"]):
            out.append("그 시각 Freqtrade 봇이 안 돌고 있었음 (heartbeat 없음)")
        out.append(feed)
        out.append("또는 Freqtrade 진입 확인에서 거름 (진입 시가 기준 손절폭 0.05% 이하·8% 초과, 같은 자리 세 번째)")
        return out
    if f is not None and r is None:
        out.append(feed)
        if inst not in SIGNAL_INSTS:
            out.append("또는 기존 봇이 늦게 돌아 모의 주문을 건너뜀 (신호 장부 진입 뒤 20분 넘음) — 신호 장부 trades.csv 와 함께 확인")
        return out
    if r["signal_t"] != f["signal_t"]:
        out.append(f"신호 봉이 {abs(f['signal_t'] - r['signal_t']) // 60000}분 밀림 — " + feed)
    slip = pct(f["entry"], r["entry"])
    if slip is not None and abs(slip) >= 0.02:
        if inst in SIGNAL_INSTS:
            out.append("진입가 차이: 기존 엔진은 신호 다음 1분봉 시가(실전 시세), Freqtrade 는 몇 초 안 모의 호가 시장가 체결")
        else:
            out.append("진입가 차이: 둘 다 모의 시장가지만 기존 봇은 15분봉 마감 40초 뒤 예약 작업에서, Freqtrade 는 몇 초 안에 주문함")
    if r.get("stop") and f.get("stop") and abs(pct(f["stop"], r["stop"]) or 0) >= 0.01:
        out.append("손절가 차이: 15분봉 저점이 두 시세에서 다르거나, Freqtrade 가 손절가를 가격 단위로 올림")
    if not r["open"] and not f["open"] and r["reason"] != f["reason"]:
        out.append(f"청산 사유가 다름 ({r['raw_reason']} ↔ {f['raw_reason']}) — 15분봉 종가·저가가 두 시세에서 다르거나 "
                   "거래소 손절이 봉 안에서 먼저 닿음")
    elif r["reason"] == "손절" and f["reason"] == "손절" and abs(pct(f["exit"], r["exit"]) or 0) >= 0.05:
        out.append("손절 체결가 차이: 거래소 손절은 닿는 순간 시장가 (기존 엔진 재생은 손절가 그대로)")
    return out


# ── Freqtrade 봇 살아 있는지 ──────────────────────────────────────
HB = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ .*Bot heartbeat")


def heartbeats(inst: str) -> list[int]:
    """freqtrade.log 의 heartbeat 시각(ms, 로그는 PC 시각=한국 시각). 회전된 로그(.1)도 읽음."""
    base = os.path.join(PROJECT_ROOT, "data", "okx_demo", f"freqtrade_{inst}", "freqtrade.log")
    out = []
    for p in (base + ".1", base):
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = HB.match(line)
                if m:
                    out.append(int(datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST).timestamp() * 1000))
    return out


def alive_fn(hb: list[int], gap_min: int = 5):
    def f(t: int) -> bool:
        return any(abs(x - t) <= gap_min * 60_000 for x in hb)
    return f


# ── 리포트 ────────────────────────────────────────────────────────
def _f(x, nd=2, sign=False) -> str:
    if x is None:
        return "-"
    return f"{x:+,.{nd}f}" if sign else f"{x:,.{nd}f}"


def section(inst: str, ref: list[dict], ft: list[dict], hb: list[int], now_ms: int) -> tuple[list[str], dict]:
    name = BY_CODE[CODE].label
    ref_txt = "기존 엔진 신호 장부(재생, 주문 없음)" if inst in SIGNAL_INSTS else "기존 okx_bulljang 모의 주문 장부(교차 3배, 1배 수량)"
    pairs = match(ref, ft)
    alive = alive_fn(hb)
    st = {"pairs": len(pairs), "both": sum(1 for r, f in pairs if r and f), "missed": sum(1 for r, f in pairs if r and not f),
          "extra": sum(1 for r, f in pairs if f and not r)}
    last = max(hb) if hb else None
    L = [f"## {inst} — {name}", "",
         f"- 비교 대상: {ref_txt} ↔ Freqtrade OKX 모의 봇(격리 1배, 몫 1,000 USDT)",
         f"- 신호 {st['pairs']}건: 둘 다 {st['both']} · Freqtrade 에 없음 {st['missed']} · Freqtrade 에만 {st['extra']}",
         "- Freqtrade 마지막 heartbeat: " + (f"{kst(last)} ({(now_ms - last) / 60000:.0f}분 전)" if last else "없음")
         + (" ⚠ 봇이 안 도는 것 같음" if not last or now_ms - last > STALE_MIN * 60_000 else ""), ""]
    if not pairs:
        L += ["- 아직 M3 신호 없음 (15분봉 골든크로스는 드묾)", ""]
        return L, st
    L += ["| 신호(한국) | 방향 | 진입 기존→FT (차이) | 손절 기존 / FT | 청산 기존→FT (차이) | 사유 기존 / FT | 손익 기존 / FT (USDT) |",
          "|---|---|---|---|---|---|---|"]
    notes = []
    for r, f in pairs:
        a = r or f
        sig = kst(r["signal_t"]) + (f" / FT {kst(f['signal_t'])}" if r and f and f["signal_t"] != r["signal_t"] else "") if r else f"FT {kst(f['signal_t'])}"
        e = f"{_f(r and r['entry'])} → {_f(f and f['entry'])} ({_f(pct(f and f['entry'], r and r['entry']), 3, True)}%)" if r and f else \
            (f"{_f(r['entry'])} → 없음" if r else f"없음 → {_f(f['entry'])}")
        stop = f"{_f(r and r['stop'])} / {_f(f and f['stop'])}"
        x = (f"{_f(r and r['exit'])} → {_f(f and f['exit'])} ({_f(pct(f and f['exit'], r and r['exit']), 3, True)}%)"
             if r and f and r["exit"] and f["exit"] else f"{'보유 중' if r and r['open'] else _f(r and r['exit'])} → "
             f"{'보유 중' if f and f['open'] else _f(f and f['exit'])}")
        why = f"{(r and (r['raw_reason'] or ('보유 중' if r['open'] else '-'))) or '-'} / {(f and (f['raw_reason'] or ('보유 중' if f['open'] else '-'))) or '-'}"
        pnl = f"{_f(r and r['pnl'], 2, True)} / {_f(f and f['pnl'], 2, True)}"
        L.append(f"| {sig} | {'롱' if a.get('side', 1) > 0 else '숏'} | {e} | {stop} | {x} | {why} | {pnl} |")
        c = causes(inst, r, f, alive)
        if c:
            notes.append(f"- {sig}: " + " · ".join(c))
    L.append("")
    if notes:
        L += ["원인 추정 (확정 아님)", ""] + notes + [""]
    return L, st


def build(now_ms: int | None = None, insts: list[str] | None = None, day: str | None = None) -> tuple[str, list[str]]:
    """리포트 파일을 쓰고 (경로, 텔레그램 요약 줄) 을 돌려줌."""
    now_ms = now_ms or int(time.time() * 1000)
    insts = insts or enabled_insts()
    day = day or datetime.fromtimestamp(now_ms / 1000, KST).strftime("%Y-%m-%d")
    L = [f"# 🔥 M3 15분 골든크로스 — Freqtrade OKX 모의 봇 비교 ({day})", "",
         "- 무엇: 같은 🔥 M3 15분 골든크로스 규칙을 기존 엔진과 Freqtrade 가 각각 냈을 때 신호·체결이 얼마나 같은지 봄. "
         "규칙 변경 제안 아님.", "- 표는 처음부터 쌓인 전체. 가격 차이(%) = Freqtrade ÷ 기존 − 1.", ""]
    summary = []
    for inst in insts:
        try:
            sec, st = section(inst, load_ref(inst), load_ft(inst), heartbeats(inst), now_ms)
        except Exception as e:
            logging.exception("Freqtrade 비교 %s 실패", inst)
            sec, st = [f"## {inst}", "", f"- 비교 실패: {e}", ""], None
        L += sec
        if st:
            summary.append(f"{inst.split('-')[0]}: 신호 {st['pairs']}건 · 둘 다 {st['both']} · FT 에 없음 {st['missed']} · FT 에만 {st['extra']}")
        hb = heartbeats(inst)
        if not hb or now_ms - max(hb) > STALE_MIN * 60_000:
            summary.append(f"⚠ {inst} Freqtrade 봇이 안 도는 것 같음 (마지막 heartbeat {kst(max(hb)) if hb else '없음'})")
    L += ["---", ABBR, ""]
    path = os.path.join(okx_dir("freqtrade_compare"), f"compare_{day}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    return path, summary


def run(telegram: bool = True, now_ms: int | None = None) -> str | None:
    """15분마다: ETH 신호 장부 갱신. UTC 날짜가 바뀐 뒤 첫 실행이면 리포트를 쓰고 보냄 (보낸 경로를 돌려줌)."""
    now_ms = now_ms or int(time.time() * 1000)
    insts = enabled_insts()
    for inst in insts:
        if inst in SIGNAL_INSTS:
            try:
                for t in update_signal_ledger(inst):
                    logging.info("🔥 M3 %s 신호 장부 %s", inst, t)
            except Exception:
                logging.exception("M3 %s 신호 장부 갱신 실패", inst)
    sp = os.path.join(okx_dir("freqtrade_compare"), "state.json")
    state = {}
    if os.path.exists(sp):
        with open(sp, encoding="utf-8") as f:
            state = json.load(f)
    today = datetime.fromtimestamp(now_ms / 1000, timezone.utc).date().isoformat()
    if not state.get("last_day"):                 # 처음: 오늘은 시작만 적고 내일부터 보냄
        state["last_day"] = today
        live._save_json(sp, state)
        return None
    if state["last_day"] >= today:
        return None
    path, summary = build(now_ms, insts)
    if telegram:
        from kiwoom_trading.common.telegram import send_telegram_document, send_telegram_message
        send_telegram_message(f"🔥 M3 15분 골든크로스 Freqtrade OKX 모의 비교\n" + "\n".join(summary))
        send_telegram_document(path, caption="🔥 M3 15분 골든크로스 — Freqtrade ↔ 기존 엔진 비교 (전체 표·원인 추정)")
    state["last_day"] = today
    live._save_json(sp, state)
    return path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true", help="리포트만 지금 만들기 (텔레그램 없음)")
    ap.add_argument("--no-telegram", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if a.report:
        print(build()[0])
    else:
        print(run(telegram=not a.no_telegram))


if __name__ == "__main__":
    main()
