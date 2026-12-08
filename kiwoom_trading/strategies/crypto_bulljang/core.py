"""🔥 불장단타왕 (SOXLUSDT 선물) 가상 매매 — 시세·지표·봉 재생 엔진.

2026-11-29 사용자: "모든 매매를 멈추고 오로지 SOXL 선물 가상 매매만 불장단타왕 매매 전략으로 진행".
- 대상: 바이낸스 USDT 무기한 SOXLUSDT, 공개 시세(1분봉·펀딩비)만 읽음. 실제 주문·API 키 없음.
- 기법별 장부(rules.RULES): 기법마다 1,000 USDT 1배 잔고·2배 잔고를 따로 둠.
- 한 번 실행 = 지난번 다음 1분봉부터 끝난 1분봉을 시간 순서대로 하나씩 재생 (작업이 15분마다 돌아도
  체결 시점은 1분봉 기준으로 정확함). 큰 시간봉(3·5·15분·1시간·4시간)은 1분봉을 모아 만들고,
  그 1분봉 시점에 이미 끝난 큰 봉 값만 씀 (미래 정보 없음).

체결 규칙 (사용자 지정):
- 신호는 봉 마감에 판정 → 다음 1분봉 시가에 가상 체결.
- 손절·익절은 1분봉 고가·저가가 닿으면 체결. 같은 봉에서 둘 다 닿으면 손절 먼저.
  손절 체결가 = min(시가, 손절가)(롱) — 시가가 이미 손절선 밖이면 시가. 익절 체결가 = max(시가, 목표가)(롱).
- 종가 기준 청산(이평선 이탈·시간 끝·비빔 등)은 그 봉 마감에 판정 → 다음 1분봉 시가.

공통 원칙 (문서 docs/lectures/bulljang_trading_strategy.md 4절 → 정의값):
- 수량: 1회 손실 한도 = 잔고의 2% (문서 1회 −2,000불을 비율로 바꿈). 명목 금액 = 잔고 × min(레버리지, 2% ÷ 손절폭).
  1배 잔고는 명목 ≤ 잔고, 2배 잔고는 명목 ≤ 잔고×2.
- 하루(00:00 UTC = 한국 09:00 기준) 손실 매매 3번 연속이면 그 기법은 그날 새 진입 안 함.
  하루 손실 −10%, 한 달 손실 −30%(문서 1회 2천:하루 1만:한 달 3만 = 1:5:15 비율)면 그날·그달 중단.
- 손익비 1:3 이상만: 문서에 목표가가 있는 기법(B3·B4·B6·B10·B12)은 (최종 목표 − 신호 종가) ÷ (신호 종가 − 손절) ≥ 3 일 때만.
- 분할 매수(처음 20%)는 단순화 → 한 번에 진입. 익절 4번 25% → 문서 목표가가 없는 기법(B5·B11·S1)은 1R·2R·3R·4R 에 25%씩.
- 같은 자리 세 번째 반등 안 노림: 그 기법이 4시간 안에 ±0.5% 같은 가격대에서 이미 2번 들어갔으면 건너뜀.
- 이평선이 꼬이면(5분봉 SMA25·50·200·VWMA100 최대/최소 차이 ≤ 0.5%) 이평선 기법(B1·B4·B5·B6·X1)은 쉬고 박스(B12)만.
- 비용: 시장가 수수료 0.05%/쪽(명목 기준), 펀딩비 8시간마다(진입 < 펀딩 시각 < 청산, 진입 명목 × 남은 비율).
- 2배 잔고 강제청산: 격리 증거금 = 명목 ÷ 2, 유지 증거금률 0.5% → 청산가 = 진입가 × (1 − 0.5 + 0.005)(롱).
  손절 체결가(갭 포함)가 청산가를 넘어서면 2배 잔고는 그 몫 증거금 전부 잃음 (1배 잔고는 체결가대로).
"""
from __future__ import annotations

import bisect
import csv
import json
import os
import time
import urllib.request
from dataclasses import dataclass, field, asdict

from kiwoom_trading.common.daily_store import PROJECT_ROOT

SYMBOL = "SOXLUSDT"
NAME = "🔥 불장단타왕"
MIN_MS = 60_000
DAY_MS = 24 * 60 * MIN_MS
FAPI = "https://fapi.binance.com/fapi/v1"
HISTORY_DAYS = 45            # 1분봉 캐시 보관 기간 (4시간봉 SMA200 = 33일 + 여유)

SEED = 1000.0
LEVERAGES = (1, 2)           # 잔고 두 개: 1배 · 2배
RISK = 0.02                  # 1회 손실 한도 = 잔고의 2%
FEE_SIDE = 0.0005
MMR = 0.005                  # 유지 증거금률 (2배 강제청산 계산)
MIN_STOP = 0.0005            # 손절폭 0.05% 보다 좁으면 신호 버림 (잡음)
MAX_STOP = 0.08              # 손절폭 8% 보다 넓으면 신호 버림
MIN_RR = 3.0
# 2026-11-30 사용자 텔레그램 'soxl 매매는 계속해줘 쉬지 말고' → 연속 손절·하루·한 달 손실 중단 끔 (예전 값: 3 · −10% · −30%)
STREAK_HALT = 10**9
DAY_LOSS_HALT = -1.01
MONTH_LOSS_HALT = -1.01
SAME_SPOT_PCT = 0.005
SAME_SPOT_MS = 4 * 60 * MIN_MS
TANGLE_PCT = 0.005


def data_dir(symbol: str = SYMBOL) -> str:
    d = os.path.join(PROJECT_ROOT, "data", "crypto_paper", f"bulljang_{symbol}")
    os.makedirs(d, exist_ok=True)
    return d


# ── 시세 ────────────────────────────────────────────────────────────
@dataclass
class Bar:
    t: int      # 봉 시작 ms (UTC)
    o: float
    h: float
    l: float
    c: float
    v: float


def _get(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "kline-client"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def fetch_1m(symbol: str, start_ms: int, end_ms: int | None = None) -> list[Bar]:
    out: list[Bar] = []
    while True:
        q = f"{FAPI}/klines?symbol={symbol}&interval=1m&limit=1500&startTime={start_ms}"
        if end_ms:
            q += f"&endTime={end_ms}"
        d = _get(q)
        if not d:
            break
        out += [Bar(int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])) for k in d]
        start_ms = int(d[-1][0]) + 1
        if len(d) < 1500 or (end_ms and start_ms > end_ms):
            break
        time.sleep(0.25)
    return out


def load_1m(symbol: str = SYMBOL, now_ms: int | None = None) -> list[Bar]:
    """캐시(klines_1m.csv)에 이어 받아 '끝난' 1분봉만 돌려줌. 캐시는 최근 HISTORY_DAYS 일만 남김."""
    now_ms = now_ms or int(time.time() * 1000)
    path = os.path.join(data_dir(symbol), "klines_1m.csv")
    bars: list[Bar] = []
    if os.path.exists(path):
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                bars.append(Bar(int(r["t"]), float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]), float(r["v"])))
    start = bars[-1].t + MIN_MS if bars else now_ms - HISTORY_DAYS * DAY_MS
    new = [b for b in fetch_1m(symbol, start) if b.t + MIN_MS <= now_ms]
    if new:
        bars += new
        cut = now_ms - HISTORY_DAYS * DAY_MS
        bars = [b for b in bars if b.t >= cut]
        tmp = path + ".tmp"
        with open(tmp, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t", "o", "h", "l", "c", "v"])
            for b in bars:
                w.writerow([b.t, b.o, b.h, b.l, b.c, b.v])
        os.replace(tmp, path)
    return bars


def funding_map(rates: list[tuple[int, float]]) -> dict[int, float]:
    """펀딩 시각을 분 단위로 맞춘 {봉 시작 ms: 비율}."""
    return {round(t / MIN_MS) * MIN_MS: r for t, r in rates}


# ── 지표 ────────────────────────────────────────────────────────────
def sma(vals: list[float], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(vals)
    s = 0.0
    for i, v in enumerate(vals):
        s += v
        if i >= n:
            s -= vals[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def vwma(c: list[float], v: list[float], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(c)
    pv = vv = 0.0
    for i in range(len(c)):
        pv += c[i] * v[i]
        vv += v[i]
        if i >= n:
            pv -= c[i - n] * v[i - n]
            vv -= v[i - n]
        if i >= n - 1:
            out[i] = pv / vv if vv > 0 else c[i]
    return out


def rsi(c: list[float], n: int = 14) -> list[float | None]:
    """표준 RSI (와일더 평균)."""
    out: list[float | None] = [None] * len(c)
    if len(c) <= n:
        return out
    gain = loss = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]
        gain += max(d, 0)
        loss += max(-d, 0)
    ag, al = gain / n, loss / n
    out[n] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


class TF:
    """한 시간봉의 봉·지표 배열. minutes=1 이면 1분봉 그대로."""

    def __init__(self, bars: list[Bar], minutes: int):
        self.m = minutes
        ms = minutes * MIN_MS
        self.t: list[int] = []
        self.o: list[float] = []
        self.h: list[float] = []
        self.l: list[float] = []
        self.c: list[float] = []
        self.v: list[float] = []
        last = None
        for b in bars:
            k = b.t // ms
            if k == last:
                self.h[-1] = max(self.h[-1], b.h)
                self.l[-1] = min(self.l[-1], b.l)
                self.c[-1] = b.c
                self.v[-1] += b.v
            else:
                self.t.append(k * ms)
                self.o.append(b.o)
                self.h.append(b.h)
                self.l.append(b.l)
                self.c.append(b.c)
                self.v.append(b.v)
                last = k
        self.end = [t + ms for t in self.t]
        self.sma25 = sma(self.c, 25)
        self.sma50 = sma(self.c, 50)
        self.sma200 = sma(self.c, 200)
        self.vwma100 = vwma(self.c, self.v, 100)
        self.vavg20 = sma(self.v, 20)
        self.vavg50 = sma(self.v, 50)
        self.rsi14 = rsi(self.c, 14) if minutes >= 60 else None

    def __len__(self) -> int:
        return len(self.t)


TFS = (3, 5, 15, 60, 240)


PEERS = ("NVDAUSDT", "AMDUSDT")    # 🔥 B16 방향 거르기용 — SOXL 과 함께 오르내리는 종목 (바이낸스 TradFi 무기한, 공개 시세)
PEER_STALE_MS = 60 * MIN_MS        # 함께 보는 종목 15분봉이 SOXL 시점보다 1시간 넘게 묵었으면 없는 것으로 봄 (정의)


class Context:
    """1분봉 전체 + 큰 시간봉. at(m, k) = 1분봉 k 가 끝난 시점에 이미 끝난 m분봉 중 마지막 번호.

    peers: {종목: 1분봉} — 함께 보는 종목(NVDA·AMD). 15분봉만 만듦. None 이면 거르기 안 씀(OKX 등 다른 종목)."""

    def __init__(self, bars: list[Bar], peers: dict[str, list[Bar]] | None = None):
        self.bars = bars
        self.peers: dict[str, TF] | None = None if peers is None else {s: TF(b, 15) for s, b in peers.items() if b}
        self.m1 = TF(bars, 1)
        self.tf: dict[int, TF] = {1: self.m1}
        self._lc: dict[int, list[int]] = {}
        for m in TFS:
            T = TF(bars, m)
            self.tf[m] = T
            lc, j = [], -1
            for b in bars:
                e = b.t + MIN_MS
                while j + 1 < len(T) and T.end[j + 1] <= e:
                    j += 1
                lc.append(j)
            self._lc[m] = lc

    def at(self, m: int, k: int) -> int:
        return k if m == 1 else self._lc[m][k]

    def peer(self, sym: str, k: int) -> tuple[TF, int] | None:
        """함께 보는 종목의 15분봉 중 1분봉 k 마감 시점에 이미 끝난 마지막 봉 (TF, 번호). 없거나 묵었으면 None."""
        T = (self.peers or {}).get(sym)
        if T is None:
            return None
        e = self.bars[k].t + MIN_MS
        j = bisect.bisect_right(T.end, e) - 1
        if j < 0 or T.end[j] < e - PEER_STALE_MS:
            return None
        return T, j

    def closes(self, m: int, k: int) -> bool:
        """1분봉 k 마감이 m분봉 마감과 같은 시각인가."""
        return m == 1 or (self.bars[k].t + MIN_MS) % (m * MIN_MS) == 0

    def tangled(self, k: int) -> bool:
        T = self.tf[5]
        j = self.at(5, k)
        if j < 0:
            return False
        vals = [T.sma25[j], T.sma50[j], T.sma200[j], T.vwma100[j]]
        if any(x is None for x in vals):
            return False
        return max(vals) / min(vals) - 1 <= TANGLE_PCT


# ── 장부 ────────────────────────────────────────────────────────────
@dataclass
class Position:
    code: str
    side: int                  # +1 롱, −1 숏
    signal_t: int
    entry_t: int
    entry: float
    stop: float
    targets: list              # [[가격, 비율, 이름], ...] 가까운 것부터
    max_hold_min: int
    notional: list             # 잔고별 명목 금액 [1배, 2배]
    eq0: list                  # 진입 때 잔고 [1배, 2배]
    rem: float = 1.0
    pnl: list = field(default_factory=lambda: [0.0, 0.0])
    fund: float = 0.0          # 남은 비율 반영한 펀딩 비율 합 (기록용)
    exit_val: float = 0.0      # Σ 비율 × 체결가 (평균 청산가 계산)
    parts: list = field(default_factory=list)   # 부분 청산 기록 [이름, 비율, 가격, t]
    liq2: bool = False
    level: float = 0.0
    note: str = ""
    data: dict = field(default_factory=dict)    # 기법별 관리용 값


@dataclass
class Book:
    code: str
    cash: list = field(default_factory=lambda: [SEED, SEED])
    pos: Position | None = None
    pending: dict | None = None          # 다음 1분봉 시가 진입 대기
    pending_exit: str = ""               # 다음 1분봉 시가 청산 대기 (이유)
    day: int = -1
    streak: int = 0                      # 그날 연속 손실 매매 수
    day_start: float = SEED              # 그날 시작 1배 잔고
    month: str = ""
    month_start: float = SEED
    halted: str = ""                     # 그날·그달 중단 이유
    halt_until_month: str = ""
    recent: list = field(default_factory=list)   # [[진입 t, 가격대], ...] 같은 자리 세 번째 확인용

    def to_json(self) -> dict:
        d = asdict(self)
        return d

    @classmethod
    def from_json(cls, d: dict) -> "Book":
        pos = d.pop("pos", None)
        b = cls(**d)
        b.pos = Position(**pos) if pos else None
        return b


@dataclass
class State:
    last_t: int = 0
    books: dict = field(default_factory=dict)
    journal_day: str = ""
    started_t: int = 0
    events: list = field(default_factory=list)   # 이번 실행에서 생긴 일 (저장 안 함)

    def book(self, code: str) -> Book:
        if code not in self.books:
            self.books[code] = Book(code)
        return self.books[code]

    def to_json(self) -> dict:
        return {"last_t": self.last_t, "journal_day": self.journal_day, "started_t": self.started_t,
                "books": {k: b.to_json() for k, b in self.books.items()}}

    @classmethod
    def from_json(cls, d: dict) -> "State":
        s = cls(last_t=d["last_t"], journal_day=d.get("journal_day", ""), started_t=d.get("started_t", 0))
        s.books = {k: Book.from_json(dict(v)) for k, v in d.get("books", {}).items()}
        return s


def _month(t: int) -> str:
    return time.strftime("%Y-%m", time.gmtime(t / 1000))


def liq_price(entry: float, side: int, lev: int) -> float | None:
    if lev <= 1:
        return None
    return entry * (1 - side * (1 / lev - MMR))


# ── 재생 엔진 ──────────────────────────────────────────────────────
def replay(ctx: Context, st: State, rates: list[tuple[int, float]] | None = None,
           rules: list | None = None, end_k: int | None = None, allow: set | None = None) -> list[dict]:
    """st.last_t 다음 1분봉부터 end_k(없으면 끝)까지 봉 순서대로 재생. 끝난 매매 목록을 돌려주고 st 를 고친다.

    allow: 새 진입을 여는 기법 코드 (None 이면 rule.paused 만 봄). SOXL 가상 장부는 rules.SOXL_ACTIVE 를 넘김 (OKX 모의는 안 넘김)."""
    from kiwoom_trading.strategies.crypto_bulljang.rules import RULES
    rules = rules if rules is not None else RULES
    fmap = funding_map(rates or [])
    bars = ctx.bars
    trades: list[dict] = []
    end_k = len(bars) if end_k is None else end_k

    def ev(kind: str, bk: Book, t: int, **kw):
        st.events.append({"type": kind, "code": bk.code, "t": t, **kw})

    def realize(bk: Book, p: Position, frac: float, px: float, t: int, name: str, liq: bool = False):
        frac = min(frac, p.rem)
        if frac <= 0:
            return
        for i, lev in enumerate(LEVERAGES):
            if i == 1 and p.liq2:
                continue
            n = p.notional[i] * frac
            gross = n * p.side * (px / p.entry - 1)
            fee = FEE_SIDE * n * px / p.entry
            if i == 1 and liq:
                gross, fee = -n / lev, 0.0            # 격리 증거금 전부 잃음
            p.pnl[i] += gross - fee
        p.rem -= frac
        p.exit_val += frac * px
        p.parts.append([name, round(frac, 4), px, t])
        if p.rem > 1e-9:
            ev("partial", bk, t, side=p.side, price=px, name=name, frac=frac, rem=p.rem)

    def finish(bk: Book, p: Position, t: int, reason: str):
        nets = [p.pnl[i] / p.eq0[i] if p.eq0[i] > 0 else 0.0 for i in range(2)]
        for i in range(2):
            bk.cash[i] = max(bk.cash[i] + p.pnl[i], 0.0)
        tr = {"code": p.code, "side": p.side, "signal_t": p.signal_t, "entry_t": p.entry_t, "entry": p.entry,
              "stop": p.stop, "exit_t": t, "exit": p.exit_val / max(1e-12, 1 - p.rem) if p.rem < 1 else p.entry,
              "reason": reason, "parts": "·".join(f"{n} {f * 100:.0f}%" for n, f, _, _ in p.parts),
              "frac1": p.notional[0] / p.eq0[0] if p.eq0[0] else 0, "frac2": p.notional[1] / p.eq0[1] if p.eq0[1] else 0,
              "fund": p.fund, "net1": nets[0], "net2": nets[1], "cash1": bk.cash[0], "cash2": bk.cash[1],
              "liq2": int(p.liq2), "note": p.note}
        trades.append(tr)
        ev("close", bk, t, **{k: v for k, v in tr.items() if k not in ("code",)})
        bk.pos = None
        if nets[0] < 0:
            bk.streak += 1
            if bk.streak >= STREAK_HALT and not bk.halted:
                bk.halted = f"손실 {STREAK_HALT}번 연속"
                ev("halt", bk, t, why=bk.halted)
        else:
            bk.streak = 0
        if not bk.halted and bk.cash[0] / bk.day_start - 1 <= DAY_LOSS_HALT:
            bk.halted = "하루 손실 −10%"
            ev("halt", bk, t, why=bk.halted)
        if bk.cash[0] / bk.month_start - 1 <= MONTH_LOSS_HALT and bk.halt_until_month != bk.month:
            bk.halt_until_month = bk.month
            ev("halt", bk, t, why="한 달 손실 −30%")

    for k in range(len(bars)):
        if k >= end_k:
            break
        b = bars[k]
        if b.t <= st.last_t:
            continue
        for rule in rules:
            bk = st.book(rule.code)
            # 하루·한 달 넘어가면 중단 풀기
            day = b.t // DAY_MS
            if day != bk.day:
                bk.day, bk.streak, bk.halted, bk.day_start = day, 0, "", bk.cash[0]
            mo = _month(b.t)
            if mo != bk.month:
                bk.month, bk.month_start = mo, bk.cash[0]
            exited = False
            p = bk.pos
            # 1) 종가 기준 청산 대기 → 이 봉 시가
            if p is not None and bk.pending_exit:
                realize(bk, p, p.rem, b.o, b.t, bk.pending_exit)
                finish(bk, p, b.t, bk.pending_exit)
                bk.pending_exit = ""
                exited, p = True, None
            # 2) 펀딩비 (이 봉 시작 시각이 펀딩 시각이고 그 전부터 들고 있던 포지션)
            if p is not None and b.t in fmap and p.entry_t < b.t:
                r = fmap[b.t]
                for i in range(2):
                    if not (i == 1 and p.liq2):
                        p.pnl[i] -= p.side * r * p.notional[i] * p.rem
                p.fund += p.side * r * p.rem
            # 3) 진입 대기 → 이 봉 시가 (새 진입이 멈춘 기법의 대기 신호는 버림)
            if bk.pending is not None and allow is not None and rule.code not in allow:
                bk.pending = None
                ev("cancel", bk, b.t, why="새 진입 멈춤 (진입 취소)")
            if p is None and bk.pending is not None and not exited:
                sig = bk.pending
                bk.pending = None
                o = b.o
                stop = sig["stop"]
                dist = (o - stop) / o * sig["side"]
                size = sig.get("size")           # 잔고 대비 명목 비율을 기법이 정함 (📰 N1: 손절 없는 연구 규칙 → 1배)
                if dist <= MIN_STOP or (dist > MAX_STOP and size is None):
                    ev("cancel", bk, b.t, why=f"시가 {o:,.3f} 가 손절선 {stop:,.3f} 와 {dist * 100:.2f}% (진입 취소)")
                else:
                    R = abs(o - stop)
                    tg = []
                    for kind, val, frac, name in sig["targets"]:
                        px = o + sig["side"] * val * R if kind == "R" else val
                        tg.append([px, frac, name])
                    tg.sort(key=lambda x: x[0] * sig["side"])
                    notional = [bk.cash[i] * min(lev, RISK / dist if size is None else size) for i, lev in enumerate(LEVERAGES)]
                    p = Position(code=rule.code, side=sig["side"], signal_t=sig["signal_t"], entry_t=b.t, entry=o,
                                 stop=stop, targets=tg, max_hold_min=sig["max_hold_min"], notional=notional,
                                 eq0=list(bk.cash), level=sig.get("level", 0.0), note=sig.get("note", ""),
                                 data=dict(sig.get("data", {})))
                    for i in range(2):
                        p.pnl[i] -= FEE_SIDE * notional[i]
                    bk.pos = p
                    bk.recent = [r for r in bk.recent if b.t - r[0] <= SAME_SPOT_MS] + [[b.t, p.level or o]]
                    ev("open", bk, b.t, side=p.side, price=o, stop=stop, targets=[x[0] for x in tg],
                       frac1=notional[0] / bk.cash[0] if bk.cash[0] else 0, note=p.note, signal_t=p.signal_t)
            # 4) 봉 안: 손절(강제청산) 먼저, 그다음 익절
            if p is not None:
                s = p.side
                hit_stop = (b.l <= p.stop) if s > 0 else (b.h >= p.stop)
                lq = liq_price(p.entry, s, LEVERAGES[1])
                if hit_stop:
                    px = min(b.o, p.stop) if s > 0 else max(b.o, p.stop)
                    liq = lq is not None and not p.liq2 and ((px <= lq) if s > 0 else (px >= lq))
                    if liq:
                        p.liq2 = True
                        realize_liq = True
                    else:
                        realize_liq = False
                    # 2배 잔고 강제청산이면 그 몫은 증거금 전부, 1배는 체결가대로
                    if realize_liq:
                        frac = p.rem
                        for i, lev in enumerate(LEVERAGES):
                            n = p.notional[i] * frac
                            if i == 1:
                                p.pnl[i] += -n / lev
                            else:
                                p.pnl[i] += n * s * (px / p.entry - 1) - FEE_SIDE * n * px / p.entry
                        p.rem = 0.0
                        p.exit_val += frac * px
                        p.parts.append(["손절(2배 강제청산)", round(frac, 4), px, b.t])
                        reason = "손절 · 2배 강제청산"
                        ev("liquidation", bk, b.t, side=s, price=px, liq=lq)
                    else:
                        realize(bk, p, p.rem, px, b.t, "손절")
                        reason = "손절"
                    finish(bk, p, b.t, reason)
                    p = None
                    exited = True
                else:
                    while p.targets and ((b.h >= p.targets[0][0]) if s > 0 else (b.l <= p.targets[0][0])):
                        px_t, frac, name = p.targets.pop(0)
                        px = max(b.o, px_t) if s > 0 else min(b.o, px_t)
                        last = not p.targets
                        realize(bk, p, p.rem if last else frac, px, b.t, name)
                        if p.rem <= 1e-9:
                            finish(bk, p, b.t, f"익절 {name}")
                            p = None
                            exited = True
                            break
            # 5) 봉 마감: 종가 기준 청산 판정 → 다음 봉 시가
            if p is not None and not bk.pending_exit:
                why = rule.manage(ctx, k, p)
                if not why and (b.t + MIN_MS - p.entry_t) >= p.max_hold_min * MIN_MS:
                    why = f"시간 끝 ({_hold_txt(p.max_hold_min)})"
                if why:
                    bk.pending_exit = why
            # 6) 봉 마감: 새 신호 (들고 있지 않고, 이 봉에서 청산하지 않았고, 중단 아님)
            if p is None and bk.pending is None and not exited and not bk.halted and bk.halt_until_month != bk.month \
                    and bk.cash[0] > 1 and bk.cash[1] > 1 and not getattr(rule, "paused", False)                     and (allow is None or rule.code in allow):
                sig = rule.signal(ctx, k)
                if sig:
                    why = _filter(ctx, k, rule, sig, bk)
                    if why:
                        st.events.append({"type": "skip", "code": rule.code, "t": b.t, "why": why})
                    else:
                        sig["signal_t"] = b.t
                        bk.pending = sig
                        ev("signal", bk, b.t, side=sig["side"], close=b.c, stop=sig["stop"], note=sig.get("note", ""))
        st.last_t = b.t
    return trades


def _hold_txt(minutes: int) -> str:
    return f"{minutes}분" if minutes < 60 else f"{minutes // 60}시간"


def _filter(ctx: Context, k: int, rule, sig: dict, bk: Book) -> str:
    """공통 원칙으로 신호 거르기. 걸리면 이유, 통과면 ''."""
    if sig.get("size") is not None:      # 잔고 비율로 크기를 정한 신호(📰 N1)는 연구 규칙 그대로 — 손절폭·같은 자리 거르기 안 씀
        return ""
    c = ctx.bars[k].c
    s = sig["side"]
    dist = (c - sig["stop"]) / c * s
    if dist <= MIN_STOP:
        return f"손절폭 {dist * 100:.3f}% 너무 좁음"
    if dist > MAX_STOP:
        return f"손절폭 {dist * 100:.1f}% 너무 넓음"
    rr_t = sig.get("rr_target")
    if rr_t is not None:
        rr = (rr_t - c) * s / (c - sig["stop"]) / s
        if rr < MIN_RR:
            return f"손익비 {rr:.1f} < 3"
    if getattr(rule, "ma_based", False) and ctx.tangled(k):
        return "이평선 꼬임 (박스로)"
    lvl = sig.get("level") or c
    t = ctx.bars[k].t
    same = [r for r in bk.recent if t - r[0] <= SAME_SPOT_MS and abs(r[1] / lvl - 1) <= SAME_SPOT_PCT]
    if len(same) >= 2:
        return "같은 자리 세 번째"
    return ""
