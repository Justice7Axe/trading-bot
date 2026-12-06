"""🔥 불장단타왕 OKX 모의거래(Demo Trading) — BTC-USDT-SWAP (2026-12-06~) · MU-USDT-SWAP 추가 (2026-12-06, 종목은 설정값).

SOXL 가상 매매(crypto_bulljang)의 규칙·재생 엔진을 그대로 쓰고, 신호가 나면 OKX 모의 계좌에 실제 모의 주문을 냄.
- 신호: OKX 실전 공개 1분봉(키 없이 받음)을 crypto_bulljang.core.replay 로 재생 → 신호 장부 trades.csv (SOXL 장부와 같은 형식).
  규칙은 rules.py 그대로, 켜는 기법은 rules.OKX_ACTIVE(🔥 M3 15분 골든크로스 · 🔥 V1 15분 VWMA100 돌파 롱 · 🔥 V2 15분 VWMA100 돌파 숏).
- 주문: 재생이 끝난 뒤 '다음 1분봉 시가 진입 대기(pending)'인 기법은 지금 시장가 진입 + 거래소 손절(attachAlgoOrds),
  '다음 1분봉 시가 청산 대기(pending_exit)'이거나 신호 장부에서 닫힌 기법은 지금 시장가 청산(손절 주문 먼저 취소).
  거래소 손절이 먼저 체결되면 그 체결가로 닫고, 같은 신호로는 다시 들어가지 않음.
- 모의 장부 demo_trades.csv: 진입·청산 시각, 모의 체결가, 신호 체결가(실전 캔들 시가), 수량(계약·코인), 수수료(거래소 값),
  펀딩비(OKX 실제 펀딩 비율 × 명목, 추정), 손익, 기법 이름. 기법마다 1,000 USDT 몫(명목 ≤ 몫 = 1배 장부와 같은 수량).
- 롱·숏 기법이 함께 들고 있을 수 있게 계정은 롱/숏 포지션 모드(long_short_mode)를 씀 (setup 이 맞춰 줌).

    python -m kiwoom_trading.strategies.okx_bulljang.live setup            # 키·계정 모드 확인, 포지션 모드·레버리지 맞춤
    python -m kiwoom_trading.strategies.okx_bulljang.live                  # 재생 + 모의 주문 + 텔레그램 + 리포트
    python -m kiwoom_trading.strategies.okx_bulljang.live --dry-run        # 키 없이: 재생하고 낼 주문만 출력 (저장·주문 없음)
    python -m kiwoom_trading.strategies.okx_bulljang.live --inst BTC-USDT-SWAP,MU-USDT-SWAP
    python -m kiwoom_trading.strategies.okx_bulljang.live --report         # 리포트만 다시 만들기

상시 실행: .env.local 에 OKX_DEMO_ON=1 을 넣으면 작업 EllieTrading_CryptoAlign(15분마다)이 부르는
crypto_align.live 끝에서 run_all() 을 함께 부름 (새 예약 작업 없음). 종목은 OKX_DEMO_INST — 쉼표 목록
(예: BTC-USDT-SWAP,MU-USDT-SWAP), 비우면 BTC-USDT-SWAP 만. 종목마다 장부 폴더 data/okx_demo/bulljang_<종목>/ 가 따로 있고,
한 종목이 실패해도 다음 종목은 돎. 기법 몫 1,000 USDT 는 종목마다 따로 (모의 계좌 하나를 함께 씀).
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import math
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

from kiwoom_trading.common.daily_store import PROJECT_ROOT, load_env
from kiwoom_trading.execution import okx_demo
from kiwoom_trading.strategies.crypto_bulljang import core
from kiwoom_trading.strategies.crypto_bulljang.live import TRADE_COLS, TEXT_COLS
from kiwoom_trading.strategies.crypto_bulljang.rules import BY_CODE, OKX_ACTIVE, RULES

KST = timezone(timedelta(hours=9))
DEFAULT_INST = "BTC-USDT-SWAP"
SEED = core.SEED                 # 기법마다 모의 계좌 안의 몫 1,000 USDT
LEV_CAP = 1.0                    # 명목 ≤ 몫 × 1 (SOXL 1배 장부와 같은 수량 공식)
EXCHANGE_LEVER = 3               # 거래소 레버리지(증거금만 줄임, 수량은 LEV_CAP 로 정함)
TD_MODE = "cross"
LATE_MIN = 20                    # 신호 장부가 이미 진입한 지 20분 넘었으면 모의 주문 안 넣음 (PC 꺼짐 등)
DEMO_COLS = ["code", "label", "inst", "side", "signal_t", "sig_entry", "entry_t", "entry", "sz", "qty", "notional", "stop",
             "exit_t", "exit", "reason", "fee", "fund", "gross", "pnl", "net", "cash", "entry_ord", "exit_ord", "note", "logged_t"]
DEMO_TEXT = {"code", "label", "inst", "reason", "entry_ord", "exit_ord", "note"}


def okx_rules() -> list:
    """OKX 모의에서 재생할 기법: rules.OKX_ACTIVE + 멈춘 기법(들고 있던 포지션 청산용). SOXL 장부에만 켠 기법(12-06 B16·M3H·V1H·B12S)은 뺌."""
    return [r for r in RULES if r.code in OKX_ACTIVE or r.paused]


def parse_insts(raw: str | None) -> list[str]:
    """'BTC-USDT-SWAP, mu-usdt-swap' → ['BTC-USDT-SWAP', 'MU-USDT-SWAP'] (빈 칸·중복 뺌, 순서 유지). 비면 BTC 만."""
    out: list[str] = []
    for x in (raw or "").split(","):
        x = x.strip().upper()
        if x and x not in out:
            out.append(x)
    return out or [DEFAULT_INST]


def inst_ids() -> list[str]:
    load_env()
    return parse_insts(os.getenv("OKX_DEMO_INST", ""))


def inst_id() -> str:
    return inst_ids()[0]


def data_dir(inst: str) -> str:
    d = os.path.join(PROJECT_ROOT, "data", "okx_demo", f"bulljang_{inst}")
    os.makedirs(d, exist_ok=True)
    return d


def kst(ms: int, fmt: str = "%m-%d %H:%M") -> str:
    return datetime.fromtimestamp(ms / 1000, KST).strftime(fmt)


def label(code: str) -> str:
    r = BY_CODE.get(code)
    return r.label if r else f"🔥 {code}"


def side_txt(side: int) -> str:
    return "롱" if side > 0 else "숏"


# ── 시세 (OKX 실전 공개 캔들) ─────────────────────────────────────
def load_1m(inst: str, now_ms: int | None = None, folder: str | None = None) -> list[core.Bar]:
    now_ms = now_ms or int(time.time() * 1000)
    path = os.path.join(folder or data_dir(inst), "klines_1m.csv")
    bars: list[core.Bar] = []
    if os.path.exists(path):
        with open(path, newline="") as f:
            bars = [core.Bar(int(r["t"]), float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]), float(r["v"]))
                    for r in csv.DictReader(f)]
    start = bars[-1].t + core.MIN_MS if bars else now_ms - core.HISTORY_DAYS * core.DAY_MS
    new = [core.Bar(*k) for k in okx_demo.candles_1m(inst, start, now_ms)]
    if new:
        bars += [b for b in new if not bars or b.t > bars[-1].t]
        cut = now_ms - core.HISTORY_DAYS * core.DAY_MS
        bars = [b for b in bars if b.t >= cut]
        tmp = path + ".tmp"
        with open(tmp, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t", "o", "h", "l", "c", "v"])
            for b in bars:
                w.writerow([b.t, b.o, b.h, b.l, b.c, b.v])
        os.replace(tmp, path)
    return bars


def load_funding(inst: str, folder: str | None = None) -> list[tuple[int, float]]:
    path = os.path.join(folder or data_dir(inst), "funding.csv")
    rows: list[tuple[int, float]] = []
    if os.path.exists(path):
        with open(path, newline="") as f:
            rows = [(int(r["t"]), float(r["rate"])) for r in csv.DictReader(f)]
    try:
        new = okx_demo.funding_history(inst, rows[-1][0] + 1 if rows else 0)
        if new:
            rows += new
            with open(path, "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["t", "rate"])
                w.writerows(rows)
    except Exception:
        logging.exception("OKX 펀딩 기록 받기 실패 (캐시만 씀)")
    return rows


# ── 신호 장부 (crypto_bulljang 과 같은 형식) ──────────────────────
def _read_csv(path: str, text_cols: set) -> list[dict]:
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = {}
            for k, v in r.items():
                if k in text_cols:
                    d[k] = v
                elif v == "":
                    d[k] = None
                elif k.endswith("_t") or k in ("side", "liq2"):
                    d[k] = int(float(v))
                else:
                    d[k] = float(v)
            out.append(d)
    return out


def _append_csv(path: str, cols: list[str], rows: list[dict]) -> None:
    new = not os.path.exists(path)
    now = int(time.time() * 1000)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(cols)
        for t in rows:
            t = {**t, "logged_t": now}
            w.writerow(["" if t.get(k) is None else t.get(k) for k in cols])


def load_trades(inst: str) -> list[dict]:
    return _read_csv(os.path.join(data_dir(inst), "trades.csv"), TEXT_COLS)


def load_demo_trades(inst: str) -> list[dict]:
    return _read_csv(os.path.join(data_dir(inst), "demo_trades.csv"), DEMO_TEXT)


def load_state(inst: str, bars: list[core.Bar], folder: str | None = None) -> core.State:
    sp = os.path.join(folder or data_dir(inst), "state.json")
    if os.path.exists(sp):
        with open(sp, encoding="utf-8") as f:
            return core.State.from_json(json.load(f))
    st = core.State(last_t=bars[-1].t, started_t=bars[-1].t + core.MIN_MS)
    for r in RULES:
        st.book(r.code)
    st.journal_day = (datetime.fromtimestamp(st.started_t / 1000, timezone.utc).date() - timedelta(days=1)).isoformat()
    logging.info("🔥 불장단타왕 OKX 모의 %s 시작 — %s 1분봉 다음부터", inst, kst(bars[-1].t))
    return st


def _save_json(path: str, obj: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ── 모의 장부 ─────────────────────────────────────────────────────
@dataclass
class DemoBook:
    code: str
    cash: float = SEED
    pos: dict | None = None          # 지금 OKX 모의 계좌에 들고 있는 이 기법 몫
    last_sig: int = 0                # 마지막으로 처리한 신호 시각 (같은 신호로 다시 안 들어감)


@dataclass
class DemoState:
    inst: str = DEFAULT_INST
    books: dict = field(default_factory=dict)

    def book(self, code: str) -> DemoBook:
        if code not in self.books:
            self.books[code] = DemoBook(code)
        return self.books[code]

    def to_json(self) -> dict:
        return {"inst": self.inst, "books": {k: asdict(b) for k, b in self.books.items()}}

    @classmethod
    def from_json(cls, d: dict) -> "DemoState":
        s = cls(inst=d.get("inst", DEFAULT_INST))
        s.books = {k: DemoBook(**v) for k, v in d.get("books", {}).items()}
        return s


def load_demo(inst: str) -> DemoState:
    p = os.path.join(data_dir(inst), "demo_state.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return DemoState.from_json(json.load(f))
    return DemoState(inst=inst)


# ── 무엇을 할지 (순수 함수, 시험 대상) ───────────────────────────
def plan(st: core.State, demo: DemoState, now_ms: int) -> list[dict]:
    """신호 장부 상태 → 모의 주문 할 일 [{'act': open|close|skip, 'code', ...}]."""
    acts = []
    for r in RULES:
        bk = st.books.get(r.code)
        if bk is None:
            continue
        d = demo.book(r.code)
        tgt = None
        if bk.pos is None and bk.pending:
            s = bk.pending
            tgt = {"signal_t": s["signal_t"], "side": s["side"], "stop": s["stop"], "note": s.get("note", ""), "late_min": 0.0}
        elif bk.pos is not None and not bk.pending_exit:
            p = bk.pos
            tgt = {"signal_t": p.signal_t, "side": p.side, "stop": p.stop, "note": p.note,
                   "sig_entry": p.entry, "late_min": (now_ms - p.entry_t) / 60000}
        if d.pos and (tgt is None or d.pos["signal_t"] != tgt["signal_t"]):
            acts.append({"act": "close", "code": r.code, "reason": _close_reason(st, bk, d.pos["signal_t"])})
        if tgt and tgt["signal_t"] != d.last_sig and (d.pos is None or d.pos["signal_t"] != tgt["signal_t"]):
            if tgt["late_min"] > LATE_MIN:
                acts.append({"act": "skip", "code": r.code, "signal_t": tgt["signal_t"],
                             "why": f"신호 장부 진입 뒤 {tgt['late_min']:.0f}분 지남 (PC 꺼짐 등) — 모의 주문 안 넣음"})
            else:
                acts.append({"act": "open", "code": r.code, **tgt})
    return acts


def _close_reason(st: core.State, bk: core.Book, signal_t: int) -> str:
    if bk.pending_exit:
        return bk.pending_exit
    for e in reversed(st.events):
        if e["code"] == bk.code and e["type"] == "close" and e.get("signal_t") == signal_t:
            return e["reason"]
        if e["code"] == bk.code and e["type"] == "cancel":
            return "신호 장부 진입 취소"
    return "신호 장부에서 닫힘"


# ── 주문 실행 ─────────────────────────────────────────────────────
def _round_down(x: float, step: float) -> float:
    return math.floor(x / step + 1e-9) * step


def _fmt(x: float, step: float) -> str:
    dec = max(0, -int(math.floor(math.log10(step)))) if step < 1 else 0
    return f"{x:.{dec}f}"


def size_contracts(cash: float, px: float, stop: float, side: int, info: dict) -> tuple[float, str]:
    """(손절폭, 계약 수 문자열). 명목 = 몫 × min(LEV_CAP, 2% ÷ 손절폭). 너무 작으면 ''."""
    dist = (px - stop) / px * side
    if dist <= core.MIN_STOP or dist > core.MAX_STOP:
        return dist, ""
    notional = cash * min(LEV_CAP, core.RISK / dist)
    n = _round_down(notional / (px * info["ctVal"]), info["lotSz"])
    if n < info["minSz"]:
        return dist, ""
    return dist, _fmt(n, info["lotSz"])


def _cl(code: str, signal_t: int, kind: str) -> str:
    return f"bj{code}{signal_t // 60000}{kind}"           # 영숫자 32자 안


def _fee(o: dict) -> float:
    try:
        return -float(o.get("fee") or 0)                    # OKX fee 는 낸 만큼 음수
    except ValueError:
        return 0.0


def _filled(o: dict) -> float:
    try:
        return float(o.get("accFillSz") or 0)
    except ValueError:
        return 0.0


def _done(o: dict) -> bool:
    return o.get("state") in ("filled", "canceled", "mmp_canceled")


def remaining(p: dict) -> float:
    """이 기법 몫 중 아직 거래소에 남은 계약 수 (원래 수량 − 일부 청산된 수량)."""
    return max(float(p["sz"]) - sum(x["sz"] for x in p.get("exits", [])), 0.0)


def _find_order(cli, inst: str, base: str, skip_ids: set) -> tuple[str, dict]:
    """주문 번호 base, base+'r1', … 중 이어 쓸 주문 (cl, 주문) 또는 새로 낼 번호 (cl, {}).
    체결 없이 취소된 주문·이미 장부에 적은 주문(skip_ids)은 건너뛰고 다음 번호로 감 → 같은 취소 주문을 계속 읽지 않음."""
    for i in range(20):
        cl = base if i == 0 else f"{base}r{i}"
        try:
            o = cli.get_order(inst, cl_ord_id=cl)
        except okx_demo.OkxError:
            o = {}
        if not o.get("ordId"):
            return cl, {}
        if o["ordId"] in skip_ids or (_done(o) and o.get("state") != "filled" and _filled(o) <= 0):
            continue
        return cl, o
    raise RuntimeError(f"주문 번호 {base} 다시 낸 횟수가 너무 많음")


def _restop(cli, inst: str, p: dict, info: dict, cancel_old: bool) -> str:
    """남은 수량만큼 거래소 손절(조건부 주문)을 새로 걺. 새 손절 번호를 p['algo'] 에 적음."""
    if cancel_old:
        try:
            cli.cancel_algo(inst, p["algo"])
        except okx_demo.OkxError as e:
            logging.warning("손절 주문 취소 실패 %s: %s", p["algo"], e)
    rem = remaining(p)
    if rem <= 0:
        return ""
    n = p.get("algo_n", 0) + 1
    algo = f"{_cl(p['code'], p['signal_t'], 's')}{n}"
    cli.place_stop(inst_id=inst, side="sell" if p["side"] > 0 else "buy", pos_side="long" if p["side"] > 0 else "short",
                   sz=_fmt(rem, info["lotSz"]), sl_trigger=_fmt(p["stop"], info["tickSz"]), td_mode=TD_MODE, algo_cl_id=algo)
    p["algo"], p["algo_n"] = algo, n
    return f"거래소 손절 {p['stop']:,.2f} 를 남은 {_fmt(rem, info['lotSz'])}계약만큼 다시 걺"


def open_demo(cli: okx_demo.OkxDemoClient, demo: DemoState, a: dict, px: float, info: dict) -> dict:
    d = demo.book(a["code"])
    side = a["side"]
    dist, sz = size_contracts(d.cash, px, a["stop"], side, info)
    if not sz:
        d.last_sig = a["signal_t"]
        return {"type": "skip", "code": a["code"], "why": f"손절폭 {dist * 100:.2f}% 또는 수량 부족 — 모의 진입 안 함"}
    base = _cl(a["code"], a["signal_t"], "o")
    stop_px = _fmt(round(a["stop"] / info["tickSz"]) * info["tickSz"], info["tickSz"])
    cl, o = _find_order(cli, demo.inst, base, set())        # 지난번 실행이 주문만 내고 끊겼으면 그 주문을 이어 씀
    algo = _cl(a["code"], a["signal_t"], "s") + cl[len(base):]
    if not o:
        r = cli.place_order(inst_id=demo.inst, side="buy" if side > 0 else "sell", sz=sz, ord_type="market",
                            pos_side="long" if side > 0 else "short", td_mode=TD_MODE, cl_ord_id=cl,
                            sl_trigger=stop_px, algo_cl_id=algo)
        o = {"ordId": r["ordId"]}
    o = cli.wait_filled(demo.inst, o["ordId"])
    filled = _filled(o)
    if not _done(o) or filled <= 0:                          # 체결 없이 취소 → 다음 실행은 새 주문 번호로 다시 냄
        return {"type": "error", "code": a["code"], "why": f"진입 주문 상태 {o.get('state')} (ordId {o.get('ordId')})"}
    d.last_sig = a["signal_t"]                               # 실패하면 안 적음 → 다음 실행이 clOrdId 로 이어 받거나 다시 냄
    d.pos = {"code": a["code"], "side": side, "signal_t": a["signal_t"], "sig_entry": a.get("sig_entry"),
             "entry_t": int(o.get("fillTime") or time.time() * 1000), "entry": float(o["avgPx"]),
             "sz": _fmt(filled, info["lotSz"]), "ct_val": info["ctVal"], "stop": float(stop_px), "fee": _fee(o),
             "ord_id": o["ordId"], "algo": algo, "note": a.get("note", ""), "cash0": d.cash}
    e = {"type": "open", "code": a["code"], "side": side, "price": d.pos["entry"], "sz": d.pos["sz"],
         "qty": filled * info["ctVal"], "stop": float(stop_px), "ref": px}
    if o.get("state") != "filled":                           # 가격 제한 등으로 일부만 체결되고 나머지 취소
        e["partial"] = f"{sz}계약 중 {d.pos['sz']}계약만 체결 (나머지 취소)"
        try:
            e["partial"] += " · " + _restop(cli, demo.inst, d.pos, info, cancel_old=True)
        except Exception as ex:
            logging.exception("일부 체결 뒤 손절 다시 걸기 실패")
            e["partial"] += f" · 손절 다시 걸기 실패: {ex}"
    return e


def _algo_fill(cli, inst: str, algo: dict) -> dict | None:
    """거래소 손절이 체결됐으면 그 주문 상세."""
    if algo.get("state") not in ("effective", "partially_effective"):
        return None
    ids = algo.get("ordIdList") or ([algo["ordId"]] if algo.get("ordId") else [])
    if not ids:
        return None
    o = cli.wait_filled(inst, ids[0])
    return o if o.get("state") == "filled" else None


def _add_exit(p: dict, o: dict) -> None:
    """청산 체결(전부·일부)을 포지션에 적음. 같은 주문은 한 번만."""
    ex = p.setdefault("exits", [])
    if o.get("ordId") and any(x["ord"] == o["ordId"] for x in ex):
        return
    f = min(_filled(o) or remaining(p), remaining(p))
    if f > 0:
        ex.append({"sz": f, "px": float(o["avgPx"]), "fee": _fee(o), "t": int(o.get("fillTime") or time.time() * 1000),
                   "ord": o.get("ordId", "")})


def close_demo(cli: okx_demo.OkxDemoClient, demo: DemoState, code: str, reason: str,
               rates: list[tuple[int, float]], sig_trades: list[dict], info: dict | None = None) -> dict | None:
    """기법 몫 청산. 손절 주문을 먼저 취소하고(같은 방향 다른 기법 몫을 닫지 않게) 시장가로 닫음.
    청산이 거절·실패하거나 일부만 체결되면 남은 수량만큼 손절을 다시 걸고 다음 실행에 다시 시도함 → 손절 없이 남지 않음."""
    d = demo.book(code)
    p = d.pos
    if not p:
        return None
    o = None
    try:
        o = _algo_fill(cli, demo.inst, cli.get_algo(p["algo"]))
    except okx_demo.OkxError:
        pass
    if o is not None:
        reason = "거래소 손절 (모의)"
    else:
        try:
            cli.cancel_algo(demo.inst, p["algo"])
        except okx_demo.OkxError as e:
            try:                                         # 손절이 막 바뀐 직후엔 조회가 잠깐 51603(없음)을 줄 수 있음
                o = _algo_fill(cli, demo.inst, cli.get_algo(p["algo"]))
            except okx_demo.OkxError:
                o = None
            if o is None:
                logging.warning("손절 주문 취소 실패 %s: %s", p["algo"], e)
            else:
                reason = "거래소 손절 (모의)"
        if o is None:
            info = info or okx_demo.instrument(demo.inst)
            try:
                cl, o = _find_order(cli, demo.inst, _cl(code, p["signal_t"], "c"), {x["ord"] for x in p.get("exits", [])})
                if not o:
                    r = cli.place_order(inst_id=demo.inst, side="sell" if p["side"] > 0 else "buy",
                                        sz=_fmt(remaining(p), info["lotSz"]), ord_type="market",
                                        pos_side="long" if p["side"] > 0 else "short", td_mode=TD_MODE, cl_ord_id=cl)
                    o = {"ordId": r["ordId"]}
                o = cli.wait_filled(demo.inst, o["ordId"])
                if _done(o) and _filled(o) > 0:
                    _add_exit(p, o)
                why = f"청산 주문 상태 {o.get('state')} (ordId {o.get('ordId')})"
            except Exception as ex:
                logging.exception("OKX 모의 %s 청산 주문 실패", code)
                why = f"청산 주문 실패: {ex}"
            if remaining(p) > 1e-9:                          # 거절·일부 체결 → 남은 수량에 손절 다시 걸고 다음 실행에 다시
                try:
                    stop_txt = _restop(cli, demo.inst, p, info, cancel_old=False)
                except Exception as ex:
                    logging.exception("손절 다시 걸기 실패 %s", code)
                    stop_txt = f"손절 다시 걸기도 실패: {ex} — OKX 모의 화면에서 직접 확인"
                done = sum(x["sz"] for x in p.get("exits", []))
                part = f"{_fmt(done, info['lotSz'])}계약 청산됨, " if done else ""
                return {"type": "error", "code": code, "why": f"{why} — {part}남은 {_fmt(remaining(p), info['lotSz'])}계약 · "
                                                              f"{stop_txt} · 다음 실행에 다시 청산"}
            o = None
    tr = settle(d, o, reason, rates, sig_trades, demo.inst)
    return {"type": "close", "code": code, **tr}


def settle(d: DemoBook, o: dict | None, reason: str, rates: list[tuple[int, float]], sig_trades: list[dict], inst: str) -> dict:
    """청산 체결(여러 번 나눠 체결됐으면 모두) → 모의 장부 한 줄.
    손익 = 가격 차 × 수량 − 수수료 + 펀딩, 청산가는 나눠 체결된 값의 수량 가중 평균, 펀딩은 실제 비율 × 진입 명목 추정."""
    p = d.pos
    if o is not None:
        _add_exit(p, o)
    ex = p.get("exits", [])
    exit_sz = sum(x["sz"] for x in ex)
    exit_px = sum(x["px"] * x["sz"] for x in ex) / exit_sz
    exit_t = max(x["t"] for x in ex)
    qty = exit_sz * p["ct_val"]
    notional = qty * p["entry"]
    gross = p["side"] * (exit_px - p["entry"]) * qty
    fee = p["fee"] + sum(x["fee"] for x in ex)
    fund = -sum(p["side"] * r * notional for t, r in rates if p["entry_t"] < t <= exit_t)
    pnl = gross - fee + fund
    sig_entry = p.get("sig_entry")
    if sig_entry is None:
        sig_entry = next((t["entry"] for t in sig_trades if t["code"] == p["code"] and t["signal_t"] == p["signal_t"]), None)
    cash0 = p.get("cash0", d.cash)
    d.cash = max(d.cash + pnl, 0.0)
    tr = {"code": p["code"], "label": label(p["code"]), "inst": inst, "side": p["side"], "signal_t": p["signal_t"],
          "sig_entry": sig_entry, "entry_t": p["entry_t"], "entry": p["entry"], "sz": exit_sz, "qty": qty,
          "notional": notional, "stop": p["stop"], "exit_t": exit_t, "exit": exit_px, "reason": reason, "fee": fee,
          "fund": fund, "gross": gross, "pnl": pnl, "net": pnl / cash0 if cash0 else 0.0, "cash": d.cash,
          "entry_ord": p["ord_id"], "exit_ord": "+".join(x["ord"] for x in ex), "note": p.get("note", "")}
    d.pos = None
    return tr


def reconcile(cli, demo: DemoState) -> list[str]:
    """거래소 포지션(롱·숏 계약 수)과 모의 장부의 남은 수량 합을 대조 → 어긋나면 경고 문장.
    교차(cross) 포지션만 셈 — 같은 종목의 격리(isolated) 포지션은 Freqtrade 모의 봇 몫이라 뺌 (2026-12-07~ MU)."""
    want = {1: 0.0, -1: 0.0}
    for b in demo.books.values():
        if b.pos:
            want[b.pos["side"]] += remaining(b.pos)
    have = {1: 0.0, -1: 0.0}
    for x in cli.positions(demo.inst):
        if x.get("mgnMode") != TD_MODE:
            continue
        try:
            n = float(x.get("pos") or 0)
        except ValueError:
            continue
        ps = x.get("posSide")
        side = 1 if ps == "long" else -1 if ps == "short" else (1 if n > 0 else -1)
        have[side] += abs(n)
    return [f"⚠ {demo.inst} 거래소 {side_txt(s)} {have[s]:g}계약 ≠ 모의 장부 {want[s]:g}계약 — OKX 모의 화면에서 확인"
            for s in (1, -1) if abs(have[s] - want[s]) > 1e-6]


# ── 알림 ──────────────────────────────────────────────────────────
def event_line(e: dict) -> str:
    if e["type"] == "warn":
        return e["why"]
    name = label(e["code"])
    if e["type"] == "open":
        diff = (e["price"] / e["ref"] - 1) * 100 if e.get("ref") else 0.0
        return (f"{name} {side_txt(e['side'])} OKX 모의 진입 {e['price']:,.1f} · {e['sz']}계약({e['qty']:g}) · "
                f"거래소 손절 {e['stop']:,.1f} (실전 캔들 {e['ref']:,.1f} 대비 {diff:+.3f}%)"
                + (f" · ⚠ {e['partial']}" if e.get("partial") else ""))
    if e["type"] == "close":
        return (f"{name} {side_txt(e['side'])} OKX 모의 청산 ({e['reason']}) {e['entry']:,.1f} → {e['exit']:,.1f} · "
                f"손익 {e['pnl']:+,.2f} USDT ({e['net'] * 100:+.2f}%, 수수료 {e['fee']:.2f}·펀딩 {e['fund']:+.2f}) · 몫 {e['cash']:,.1f}")
    if e["type"] in ("skip", "error"):
        return f"{name} {'⚠ ' if e['type'] == 'error' else ''}{e['why']}"
    return ""


# ── 실행 ──────────────────────────────────────────────────────────
def run(inst: str | None = None, telegram: bool = True, dry_run: bool = False, send_report: bool = False) -> list[dict]:
    inst = inst or inst_id()
    cli = None if dry_run else okx_demo.OkxDemoClient()       # 키 없으면 여기서 MissingKeys 로 멈춤 (장부도 안 건드림)
    bars = load_1m(inst)
    rates = load_funding(inst)
    if dry_run and not os.path.exists(os.path.join(data_dir(inst), "state.json")):
        st = core.State(last_t=bars[-1].t - 2 * core.DAY_MS, started_t=bars[-1].t - 2 * core.DAY_MS)   # 장부가 없으면 최근 2일 재생
    else:
        st = load_state(inst, bars)
    if dry_run:                                                 # 저장 안 하는 복사본으로 재생
        st = core.State.from_json(json.loads(json.dumps(st.to_json())))
    ctx = core.Context(bars)
    trades = core.replay(ctx, st, rates, rules=okx_rules())
    demo = load_demo(inst)
    now_ms = int(time.time() * 1000)
    acts = plan(st, demo, now_ms)
    if dry_run:
        print(f"OKX 모의 {inst} 확인용 (주문·저장 없음) — 1분봉 {len(bars):,}개, 마지막 {kst(bars[-1].t)}")
        for a in acts:
            print(" ", label(a["code"]), a)
        print("  할 일 없음" if not acts else "")
        return acts
    d = data_dir(inst)
    if trades:
        _append_csv(os.path.join(d, "trades.csv"), TRADE_COLS, trades)
    _save_json(os.path.join(d, "state.json"), st.to_json())

    all_sig = load_trades(inst)
    info = okx_demo.instrument(inst)
    px = bars[-1].c
    events, closed = [], []
    for a in acts:                               # 청산 먼저 (같은 기법이 닫고 바로 새로 들어갈 수 있음)
        try:
            if a["act"] == "close":
                e = close_demo(cli, demo, a["code"], a["reason"], rates, all_sig, info)
                if e and e["type"] == "close":
                    closed.append({k: v for k, v in e.items() if k != "type"})
            elif a["act"] == "open":
                e = open_demo(cli, demo, a, px, info)
            else:
                demo.book(a["code"]).last_sig = a["signal_t"]
                e = {"type": "skip", "code": a["code"], "why": a["why"]}
        except okx_demo.DemoOnly:
            raise
        except Exception as ex:                  # 한 기법이 실패해도 장부는 저장하고 다음 기법은 진행
            logging.exception("OKX 모의 %s %s 실패", a["code"], a["act"])
            e = {"type": "error", "code": a["code"], "why": f"{a['act']} 실패: {ex}"}
        if e:
            events.append(e)
        _save_json(os.path.join(d, "demo_state.json"), demo.to_json())
    # 신호 장부는 아직 들고 있는데 거래소 손절이 먼저 체결된 기법
    for code, b in demo.books.items():
        if b.pos and not any(a["code"] == code and a["act"] == "close" for a in acts):
            try:
                o = _algo_fill(cli, inst, cli.get_algo(b.pos["algo"]))
            except okx_demo.OkxError:
                o = None
            if o is not None:
                tr = settle(b, o, "거래소 손절 (모의)", rates, all_sig, inst)
                closed.append(tr)
                events.append({"type": "close", **tr})
    if closed:
        _append_csv(os.path.join(d, "demo_trades.csv"), DEMO_COLS, closed)
    _save_json(os.path.join(d, "demo_state.json"), demo.to_json())
    try:                                         # 매 실행 거래소 포지션 ↔ 장부 수량 대조
        for w in reconcile(cli, demo):
            logging.warning(w)
            events.append({"type": "warn", "code": "", "why": w})
    except Exception:
        logging.exception("OKX 모의 %s 포지션 대조 실패", inst)
    for e in events:
        logging.info("🔥 OKX 모의 %s", e)

    lines = [x for x in (event_line(e) for e in events) if x]
    if telegram and lines:
        from kiwoom_trading.common.telegram import send_telegram_message
        send_telegram_message(f"🔥 불장단타왕 OKX 모의 {inst}\n" + "\n".join(lines))
    path = build_report(inst, ctx, st, demo)
    today = datetime.fromtimestamp(now_ms / 1000, timezone.utc).date()
    if telegram and (send_report or (st.journal_day and datetime.fromisoformat(st.journal_day).date() < today - timedelta(days=1))):
        from kiwoom_trading.common.telegram import send_telegram_document
        send_telegram_document(path, caption=f"🔥 불장단타왕 OKX 모의 {inst} 리포트 (기법별 건수·승률·손익·잔고)")
        st.journal_day = (today - timedelta(days=1)).isoformat()
        _save_json(os.path.join(d, "state.json"), st.to_json())
    return events


def run_all(insts: list[str] | None = None, telegram: bool = True, dry_run: bool = False,
            send_report: bool = False) -> list[str]:
    """종목마다 run(). 한 종목이 실패해도 다음 종목은 돌고, 실패한 종목 목록을 돌려줌.
    키 없음(MissingKeys)·모의 안전장치(DemoOnly)는 모든 종목에 같으니 바로 멈춤."""
    failed = []
    for inst in insts or inst_ids():
        try:
            run(inst, telegram=telegram, dry_run=dry_run, send_report=send_report)
        except (okx_demo.MissingKeys, okx_demo.DemoOnly):
            raise
        except Exception:
            logging.exception("OKX 모의 %s 실행 실패 (다음 종목은 계속)", inst)
            failed.append(inst)
    return failed


def build_report(inst: str, ctx: core.Context | None = None, st: core.State | None = None, demo: DemoState | None = None) -> str:
    from kiwoom_trading.strategies.crypto_bulljang import report
    d = data_dir(inst)
    if st is None and os.path.exists(os.path.join(d, "state.json")):
        with open(os.path.join(d, "state.json"), encoding="utf-8") as f:
            st = core.State.from_json(json.load(f))
    demo = demo or load_demo(inst)
    held = [b.pos for b in demo.books.values() if b.pos]
    return report.build(ctx, st, load_trades(inst), symbol=inst, source="OKX 실전 공개 시세로 신호, OKX 모의거래 계좌에 모의 주문",
                        demo=load_demo_trades(inst), demo_held=held, out_name=f"okx_demo_bulljang_{inst}.html")


def margin_need(n_insts: int, n_rules: int, seed: float = SEED, lever: float = EXCHANGE_LEVER) -> tuple[float, float]:
    """(몫 합계 = 모든 기법이 한꺼번에 들 때 명목 최대, 그때 거래소 증거금). 명목 ≤ 몫 × LEV_CAP."""
    notional = seed * LEV_CAP * n_rules * n_insts
    return notional, notional / lever


def balance_warnings(insts: list[str], n_rules: int, eq: float, avail: float) -> list[str]:
    """모의 잔고가 몫 합계·증거금보다 작을 때 경고 문장 (없으면 빈 목록)."""
    notional, margin = margin_need(len(insts), n_rules)
    out = []
    if avail < margin:
        out.append(f"⚠ 쓸 수 있는 잔고 {avail:,.0f} USDT < 모든 기법 동시 보유 증거금 {margin:,.0f} USDT "
                   f"({EXCHANGE_LEVER}배) — 늦게 온 진입 주문은 OKX 가 증거금 부족(51008 등)으로 거절함")
    if eq < notional:
        out.append(f"⚠ 모의 잔고 {eq:,.0f} USDT < 몫 합계 {notional:,.0f} USDT (종목 {len(insts)}개 × 기법 {n_rules}개 × "
                   f"{SEED:,.0f}) — 몫은 장부 안 숫자라 주문은 나가지만, 손실이 몫 합계 기준으로 쌓이면 잔고가 먼저 바닥남")
    return out


def setup(insts: list[str] | str) -> None:
    """키·계정 모드 확인 → 롱/숏 포지션 모드·종목마다 레버리지 맞춤 (모의 계좌에만) → 잔고 확인."""
    insts = [insts] if isinstance(insts, str) else list(insts)
    cli = okx_demo.OkxDemoClient()
    cfg = cli.account_config()
    lv = str(cfg.get("acctLv"))
    print(f"계정 모드 acctLv={lv} · 포지션 모드 {cfg.get('posMode')}")
    if lv == "1":
        raise SystemExit("현물 모드(acctLv=1)라 선물 주문 불가 — OKX 모의거래 화면 설정에서 계정 모드를 '선물 모드'로 바꾼 뒤 다시 실행")
    if cfg.get("posMode") != "long_short_mode":
        cli.set_position_mode("long_short_mode")
        print("포지션 모드 → long_short_mode (롱·숏 기법이 함께 들고 있을 수 있게)")
    for inst in insts:
        try:
            cli.set_leverage(inst, EXCHANGE_LEVER, TD_MODE)
            info = okx_demo.instrument(inst)
            print(f"{inst} 레버리지 {EXCHANGE_LEVER}배({TD_MODE}) · 계약 1개 = {info['ctVal']:g} {info['ctValCcy']} · "
                  f"최소 {info['minSz']:g}계약")
        except okx_demo.OkxError as e:
            print(f"⚠ {inst} 레버리지 맞추기 실패 — {e} (다른 종목은 계속)")
    bal = cli.balance("USDT")
    print("USDT 잔고:", bal)
    n = len([r for r in okx_rules() if not r.paused])
    notional, margin = margin_need(len(insts), n)
    print(f"종목 {len(insts)}개 × 기법 {n}개 × {SEED:,.0f} USDT 몫 = {notional:,.0f} USDT "
          f"(모두 한꺼번에 들 때 증거금 {margin:,.0f} USDT, {EXCHANGE_LEVER}배)")

    def num(x) -> float:
        try:
            return float(x)
        except (TypeError, ValueError):
            return 0.0
    u = bal.get("USDT", {})
    for w in balance_warnings(insts, n, num(u.get("eq")), num(u.get("availBal"))):
        print(w)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", choices=["setup"])
    ap.add_argument("--inst", help="OKX 종목, 쉼표 목록 가능 (기본 OKX_DEMO_INST 또는 BTC-USDT-SWAP)")
    ap.add_argument("--no-telegram", action="store_true")
    ap.add_argument("--send-report", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    insts = parse_insts(a.inst) if a.inst else inst_ids()
    log_dir = os.path.join(PROJECT_ROOT, "data", "logs")
    os.makedirs(log_dir, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(os.path.join(log_dir, f"okx_demo_{datetime.now():%Y%m}.log"), encoding="utf-8"),
                                  logging.StreamHandler()])
    try:
        if a.cmd == "setup":
            setup(insts)
        elif a.report:
            for inst in insts:
                try:
                    print(build_report(inst))
                except Exception:
                    logging.exception("OKX 모의 %s 리포트 실패 (다음 종목은 계속)", inst)
        else:
            failed = run_all(insts, telegram=not a.no_telegram, dry_run=a.dry_run, send_report=a.send_report)
            if failed:
                raise SystemExit(f"실패한 종목: {failed}")
    except okx_demo.MissingKeys as e:
        raise SystemExit(str(e))


if __name__ == "__main__":
    main()
