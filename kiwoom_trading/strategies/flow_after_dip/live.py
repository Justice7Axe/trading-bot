"""🫳 수급 애프터 눌림 종배 — 외인+기관이 산 대금 상위 종목이 애프터에서 밀렸을 때 사서 다음 날 09:00 파는 가상 장부 (주문 없음).

2026-12-05 사용자 '돌림': 만쥬·침착해 체크리스트 한 달 분석(11-04~12-02 매수 21거래일)에서 가장 좋았던 조합 K3
('외인+기관 순매수 & 애프터 −0.5% 미만', 상위30·1천억↑ 99건 건당 +2.02%·승률 80%, 가장 좋은 5일 빼도 +0.61%)을
실제 기록으로 모으려고 가상 장부로 돌림. 스킬 flow-after-dip, 위키 docs/wiki/flow-after-dip.

15:36 후보 (정규장 마감 뒤 한 번 — 스캐너가 늦게 켜지면 그 첫 확인에서):
  1. 그날 통합(KRX+NXT) 대금 순위에서 보통주만(ETF·ETN·우선주·스팩 빼고, 상장 20거래일 안 빼고) 위에서 30종목
  2. 그중 대금 1,000억↑. 정규장 종가·등락은 KRX 값 (이번 분 KRX 대금 순위, 없으면 KRX 시세 조회)
19:50~19:58 첫 확인에서 한 번 판정:
  3. 그날 외국인+기관 순매수 합 > 0 — 키움 ka10066(장 마감 뒤 투자자별 매매, KRX 확정치)을 그 자리에서 받음.
     ka10066 에는 날짜 칸이 없어, 받은 기준가(현재가 − 전일대비 = 전날 정규장 종가)가 오늘 KRX 기준가와 맞는(±0.1%) 후보가 80%↑ 여야 '오늘 자료'로 씀
     (현재가는 통합 애프터 지금 가격이라 정규장 종가와 다름 — 2026-12-05 12-04 자료로 확인, 외인+기관 부호는 investor_daily 와 40/40 같음). 못 받으면 장중 잠정치(ka10063, 스캐너 investor_intraday 마지막 값)로 대신하고 알림에 적음.
  4. 통합(NXT 애프터) 지금 가격 ≤ 정규장 종가 × (1 − 0.5%) → 그 가격에 가상 매수. 애프터 시세가 없으면(NXT 안 하는 종목) 안 삼
  5. 빼기: 상한가 마감(+29.5%↑), 이미 들고 있는 종목
  6. 하루 5종목, 대금 큰 순. 장부 1천만 원, 건당 잔고 ÷ 5(정수 주), 비용 0.25%(왕복)
손절·익절 없이 다음 날 09:00 첫 확인 가격(정규장 KRX)에 매도 (Ledger next_day — 🔗 미국 짝·🌙 애프터 꾸준 상승과 같음).
⏸ TRADING_HALT(국장 매매 전부 멈춤) 중에도 이 장부만 가상 매수 (2026-12-05 사용자 '돌림' — 주문 없는 가상 기록, Ledger(ignore_halt=True)).
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time
from typing import Callable, Iterable, Optional

import duckdb

from kiwoom_trading.common.daily_store import DEFAULT_DB_PATH
from kiwoom_trading.execution.ledger import Ledger, Plan, price_source

TAG = "🫳 수급 애프터 눌림 종배"
BOOK = "수급 애프터 눌림 종배"
START_CASH, SLOTS = 10_000_000, 5          # 1천만 원, 하루 5종목 (건당 잔고 ÷ 5 ≈ 200만)
TOP_N, MIN_VALUE = 30, 1_000e8             # 통합 대금 위에서 30종목(보통주), 대금 1,000억↑
MIN_LISTED_DAYS = 0                        # 2027-01-02 사용자 '조건만 맞으면 매매' → 0 = 상장일 제외 끔 (전에는 20, 메모리 ipo-first-day)
LIMIT_UP = 0.295                           # 상한가 마감으로 봄
DIP = 0.005                                # 애프터 가격 ≤ 정규장 종가 × (1 − 0.5%)
FREEZE_AT = time(15, 36)
DECIDE_FROM, DECIDE_UNTIL = time(19, 50), time(19, 58, 59)
FLOW_MATCH_MIN, FLOW_BASE_TOL = 0.8, 0.001  # ka10066 기준가가 오늘 KRX 기준가와 ±0.1% 안인 후보 ≥ 80% → 오늘 확정치로 봄
COMMON_TAIL = "0"                          # 보통주 코드 끝자리 — 우선주는 5·7·9·K·L (005935·00088K·33626L, 2026-12-05 stocks 표 확인)
SRC_FINAL = "확정치(ka10066 장 마감 뒤 KRX)"
SRC_PROV = "장중 잠정치(ka10063 마지막 값 — 확정치를 못 받아 대신 씀)"


def common_stock(code: str, name: str) -> bool:
    """보통주만: 우선주(코드 끝이 0 아님)·스팩 빼기. ETF·ETN 은 일봉 DB stocks 에 없어 stock_codes 로 이미 빠짐."""
    return bool(code) and code[-1] == COMMON_TAIL and "스팩" not in (name or "")


def is_dip(close: float, after: Optional[float]) -> bool:
    return bool(after) and bool(close) and after <= close * (1 - DIP)


def _signed(value) -> int:
    text = str(value if value is not None else "").strip().replace(",", "").replace("--", "-")
    try:
        return int(float(text)) if text else 0
    except ValueError:
        return 0


def fetch_after_close_flow(client, max_pages: int = 60) -> dict[str, tuple[int, int, int]]:
    """ka10066 장 마감 뒤 투자자별 매매 (KRX, 금액) 전 종목 → 코드 → (외국인 원, 기관계 원, 기준가).
    기준가 = |현재가| − 전일대비 = 그 자료 날의 전날 정규장 종가 (현재가는 통합 지금 가격). 날짜 칸이 없어 기준가로 오늘 자료인지 확인함. 전 종목 약 30쪽·30초."""
    out: dict[str, tuple[int, int, int]] = {}
    cont, next_key = "N", ""
    for _ in range(max_pages):
        payload, cont, next_key = client._post(
            "/api/dostk/mrkcond", "ka10066", {"mrkt_tp": "000", "amt_qty_tp": "1", "trde_tp": "0", "stex_tp": "1"}, cont, next_key)
        for item in payload.get("opaf_invsr_trde") or []:
            code = str(item.get("stk_cd") or "").split("_")[0]
            if code:
                out[code] = (_signed(item.get("frgnr_invsr")) * 1_000_000, _signed(item.get("orgn")) * 1_000_000,
                             abs(_signed(item.get("cur_prc"))) - _signed(item.get("pred_pre")))
        if cont != "Y" or not next_key:
            break
    return out


class FlowAfterDipBook:
    def __init__(self, store, market, today: date, stock_codes: Iterable[str],
                 notify: Optional[Callable[[str], object]] = None, db_path: str = DEFAULT_DB_PATH,
                 flow_fetch: Optional[Callable[[], dict]] = None) -> None:
        self.conn = store.conn
        self.market = market
        self.today = today
        self.stocks = set(stock_codes)
        self.db_path = db_path
        self.notify = notify or (lambda text: None)
        self.flow_fetch = flow_fetch or (lambda: fetch_after_close_flow(self.market.client))
        self.ledger = Ledger(self.conn, BOOK, TAG, today, START_CASH, SLOTS, notify=self.notify, ignore_halt=True)
        self.cands: Optional[dict[str, dict]] = None      # code → {name, rank, close, chg, value, why}
        self.judged = self.ledger.reported()
        self.summary_sink = None

    def cash(self) -> float:
        return self.ledger.cash()

    def open_trades(self):
        return self.ledger.open_trades()

    # ------------------------------------------------------------ 후보
    def _listed_days(self, codes: list[str]) -> dict[str, int]:
        if not codes:
            return {}
        try:
            c = duckdb.connect(self.db_path, read_only=True)
            rows = c.execute("SELECT code, count(*) FROM daily_ohlcv WHERE date < ? AND code IN (SELECT unnest(?)) GROUP BY code",
                             [self.today, codes]).fetchall()
            c.close()
            return {code: int(n) for code, n in rows}
        except Exception:
            logging.exception("수급 애프터 눌림: daily_ohlcv 읽기 실패")
            return {}

    def _krx_close(self, code: str, krx: dict) -> tuple[Optional[float], Optional[float], Optional[float]]:
        """정규장 종가·등락·기준가(전날 정규장 종가) (KRX). 이번 분 KRX 대금 순위에 없으면 KRX 시세 조회."""
        r = krx.get(code)
        if r is not None and r.price and r.change_rate is not None:
            return float(r.price), r.change_rate, r.price / (1 + r.change_rate)
        try:
            q = self.market.quote(code, integrated=False)
        except Exception:
            logging.warning("수급 애프터 눌림: %s KRX 시세 조회 실패", code)
            return None, None, None
        if not q or not q.price:
            return None, None, None
        return float(q.price), (q.price / q.base_price - 1 if q.base_price else None), (float(q.base_price) if q.base_price else None)

    def _freeze(self, value_top) -> None:
        try:
            top = self.market.value_rank(pages=1, stex_tp="3")      # 통합(KRX+NXT) 대금 순위
        except Exception:
            logging.exception("수급 애프터 눌림: 통합 대금 순위 조회 실패")
            return
        top = sorted([i for i in top if i.trade_value], key=lambda i: -i.trade_value)
        pre = [i for i in top if i.code in self.stocks and common_stock(i.code, i.name)]
        days = self._listed_days([i.code for i in pre])
        uni = [i for i in pre if days.get(i.code, 0) >= MIN_LISTED_DAYS][:TOP_N]
        krx = {r.code: r for r in value_top}
        self.cands = {}
        for k, i in enumerate(uni, 1):
            if i.trade_value < MIN_VALUE:
                continue
            close, chg, base = self._krx_close(i.code, krx)
            why = None
            if not close:
                why = "정규장 종가 못 받음"
            elif chg is not None and chg >= LIMIT_UP:
                why = "상한가 마감"
            self.cands[i.code] = {"name": i.name, "rank": k, "close": close, "chg": chg, "base": base, "value": i.trade_value, "why": why}
        logging.info("수급 애프터 눌림 후보 (통합 대금 보통주 %s위 안·%s억↑) %s종목: %s", TOP_N, f"{MIN_VALUE / 1e8:,.0f}", len(self.cands),
                     ", ".join(f"{v['name']} {v['value'] / 1e8:,.0f}억" + (f"({v['why']})" if v["why"] else "") for v in self.cands.values()))

    # ------------------------------------------------------------ 수급
    def _provisional(self) -> dict[str, tuple[int, int]]:
        """스캐너가 장중에 쌓은 잠정치(investor_intraday) 중 오늘 마지막 스냅샷 — 외국인·기관 따로. 없는 종목은 0 (0 은 저장 안 함)."""
        out: dict[str, list[int]] = {}
        try:
            for inv, code, amt in self.conn.execute("""
                    SELECT investor, code, net_amount FROM investor_intraday i
                    WHERE date = ? AND ts = (SELECT max(ts) FROM investor_intraday WHERE date = i.date AND investor = i.investor)""",
                                                    [self.today]).fetchall():
                out.setdefault(code, [0, 0])[0 if inv == "foreign" else 1] = int(amt or 0)
        except Exception:
            logging.exception("수급 애프터 눌림: 잠정치 읽기 실패")
        return {c: (a, b) for c, (a, b) in out.items()}

    def _flows(self) -> tuple[dict[str, tuple[int, int]], str]:
        try:
            raw = self.flow_fetch() or {}
        except Exception:
            logging.exception("수급 애프터 눌림: ka10066 확정치 받기 실패")
            raw = {}
        checks = [(raw[c][2], v["base"]) for c, v in self.cands.items() if c in raw and v.get("base")]
        hit = sum(1 for b, mine in checks if b and abs(b / mine - 1) <= FLOW_BASE_TOL)
        if checks and hit / len(checks) >= FLOW_MATCH_MIN:
            return {c: (f, i) for c, (f, i, _) in raw.items()}, SRC_FINAL
        logging.warning("수급 애프터 눌림: 확정치가 오늘 것이 아님(기준가 맞는 %s/%s) → 잠정치로 대신", hit, len(checks))
        prov = self._provisional()
        return (prov, SRC_PROV) if prov else ({}, "")

    # ------------------------------------------------------------ 매분
    def tick(self, now: datetime, value_top=()) -> None:
        tm = now.time()
        self.ledger.manage(now, price_source(self.market, value_top))      # 다음 날 09:00 매도
        if self.judged:
            return
        if self.cands is None and FREEZE_AT <= tm <= DECIDE_UNTIL:
            self._freeze(value_top)
        if self.cands is not None and DECIDE_FROM <= tm <= DECIDE_UNTIL:
            self.judged = True
            self._decide(now)

    def _decide(self, now: datetime) -> None:
        live = {c: v for c, v in self.cands.items() if not v["why"]}
        flows, src = self._flows() if live else ({}, "")
        held = {t["code"] for t in self.ledger.open_trades()}
        passed, missed = [], []
        n_held = 0
        for code, v in sorted(self.cands.items(), key=lambda x: -x[1]["value"]):
            head = f"{v['name']}({code}) 대금 {v['rank']}위 {v['value'] / 1e8:,.0f}억 · 정규장 {v['chg']:+.1%}" if v["chg"] is not None \
                else f"{v['name']}({code}) 대금 {v['rank']}위 {v['value'] / 1e8:,.0f}억"
            if v["why"]:
                continue                                            # 상한가 마감 등 — 신호 아님, 로그만
            if not src:
                v["why"] = "수급 자료 없음"
                continue
            f, i = flows.get(code, (0, 0))
            if f + i <= 0:
                v["why"] = f"외인+기관 {(f + i) / 1e8:+,.0f}억 (순매수 아님)"
                continue
            try:
                q = self.market.quote(code, integrated=True)
            except Exception:
                logging.warning("수급 애프터 눌림: %s 통합 시세 조회 실패", code)
                q = None
            after = float(q.price) if q and q.price else None
            if not after:
                v["why"] = "애프터 시세 없음 (NXT 안 함)"
                continue
            if not is_dip(v["close"], after):
                v["why"] = f"애프터 {after / v['close'] - 1:+.1%} (눌림 아님)"
                continue
            desc = f"외인 {f / 1e8:+,.0f}억 · 기관 {i / 1e8:+,.0f}억 · 애프터 {after:,.0f} ({after / v['close'] - 1:+.1%}, 종가 {v['close']:,.0f})"
            if code in held:
                missed.append(f"  · {head} — {desc} → 이미 보유라 안 삼")
                n_held += 1
                continue
            passed.append((code, v, head, desc, after))
        bought = []
        for code, v, head, desc, after in passed:
            tid = self.ledger.buy(now, code, v["name"], after, Plan(next_day=True), note=f"{head} · {desc} · 수급 {src}", quiet=True)
            if tid:
                bought.append(f"  {head}\n    {desc} → {after:,.0f}원 가상 매수")
            else:
                missed.append(f"  · {head} — {desc} → 하루 {SLOTS}종목 찼거나 수량 0이라 못 삼")
        self.ledger.mark_reported(f"후보 {len(self.cands)} · 신호 {len(passed)} · 매수 {len(bought)} · 수급 {src or '없음'}")
        logging.info("수급 애프터 눌림 %s 판정 (수급 %s): 매수 %s · 못 삼 %s · 안 맞음 %s", f"{now:%H:%M}", src or "없음", len(bought), len(missed),
                     ", ".join(f"{v['name']} {v['why']}" for v in self.cands.values() if v["why"]))
        if not bought and not missed:
            return                                                  # 신호 없는 날은 알림 없음 (메모리 alerts-trade-only)
        lines = [f"{TAG} {now:%H:%M} — 대금 상위 {TOP_N}·{MIN_VALUE / 1e8:,.0f}억↑ & 외인+기관 순매수 & 애프터 종가 −{DIP:.1%}↓ "
                 f"{len(passed) + n_held}종목 중 {len(bought)}종목 가상 매수 (손절·익절 없이 다음 날 09:00 매도, 주문 없음)",
                 f"  수급: {src}"]
        lines += bought
        if missed:
            lines.append("  못 산 신호:")
            lines += missed
        lines.append(self.ledger.summary_line())
        self.notify("\n".join(lines))
