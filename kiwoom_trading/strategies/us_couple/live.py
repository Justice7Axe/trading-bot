"""🔗 미국 짝 종가배팅 — 전날 밤 크게 오른 미국 종목과 짝지어진 국장 종목을 그날 종가배팅 (가상 장부, 주문 없음).

2026-12-03 사용자: '미국 시장, 한국 시장 종목 커플 또는 테마를 잘 데이터베이스화 해서 해당 미국 주식이 전날 상승을 하면 커플링된 한국 시장
종목을 종가 베팅하는 전략으로' · '뉴스를 인베스팅닷컴 등 외국쪽에서 무료로' · '나머지는 권장하는 것대로'.
사례: 블룸에너지(BE) 11-30 밤 +22%(SpaceX 텍사스 AI 데이터센터 연료전지) → 비나텍 12-01 +24% · 애프터 +4.6% → 12-02 09:25 +15.7%.

짝: data/us_kr_pairs.duckdb pairs (common/us_kr_pairs.py — 나스닥 뺀 일간 상관 ≥ 0.35, status 후보·확정). 미국 시세 = 바이낸스 주식 선물(24시간).
1) 08:00 아침 카드: 미국 짝 종목의 밤사이 등락 = 지금 / 전 거래일 16:00(KST) − 1.
   '전날 상승' = +5%↑ 이고 나스닥(QQQ)보다 +3%p↑ (정의값). 걸린 미국 종목·짝 국장 종목·기사 제목(구글 뉴스 RSS)을 텔레그램 한 통.
2) 15:36 후보: 걸린 미국 종목의 짝 국장 종목 중 KRX 대금 200위 안 · 정규장 상승 마감(+0%초과, 상한가 제외) · 대금 100억↑.
3) 15:40~18:00 통합(NXT 애프터) 가격이 정규장 종가 이상이면 그 가격에 가상 매수 (🌙 종가 재돌파와 같은 '종가를 지키는지').
   18:00 까지 못 지키면 안 삼 → 18:00 산 종목·못 산 후보와 이유, 그 미국 종목의 지금(미국 프리마켓) 등락을 한 통.
4) 손절·익절 없이 다음 날 09:00 첫 확인 가격에 매도. 장부 1천만, 하루 3종목, 건당 잔고 ÷ 3, 비용 0.25%.
⏸ TRADING_HALT 중에도 이 장부만 가상 매수 (사용자가 이 전략으로 가기로 함, 주문 없음).
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from typing import Callable, Iterable, Optional

from kiwoom_trading.common import us_kr_pairs as P
from kiwoom_trading.execution.ledger import Ledger, Plan, price_source

TAG = "🔗 미국 짝 종가배팅"
BOOK = "미국 짝 종가배팅"
START_CASH, SLOTS = 10_000_000, 3
CARD_AT, FREEZE_AT = time(8, 0), time(15, 36)
BUY_FROM, BUY_UNTIL, SUMMARY_UNTIL = time(15, 40), time(18, 0), time(18, 10)
US_UP, US_EXCESS = 0.05, 0.03
MIN_VALUE, LIMIT_UP = 100e8, 0.295


def us_moves(symbols: list[str], prev_day: date, now: datetime) -> dict[str, float]:
    """심볼별 '전 거래일 16:00 → 지금' 등락 (KST). 바이낸스 1시간봉 이어 받아 계산."""
    c = P.connect()
    try:
        P.update_bars(c, list(symbols))
        a = int((datetime.combine(prev_day, time(16, 0)) - timedelta(hours=9)).timestamp() * 1000)
        b = int((now.replace(tzinfo=None) - timedelta(hours=9)).timestamp() * 1000)
        out = {}
        for s in symbols:
            pa = c.execute("SELECT close FROM us_bars WHERE symbol = ? AND t <= ? ORDER BY t DESC LIMIT 1", [s, a]).fetchone()
            pb = c.execute("SELECT close FROM us_bars WHERE symbol = ? AND t <= ? ORDER BY t DESC LIMIT 1", [s, b]).fetchone()
            if pa and pb and pa[0]:
                out[s] = pb[0] / pa[0] - 1
        return out
    finally:
        c.close()


def triggered(moves: dict[str, float]) -> dict[str, float]:
    q = moves.get(P.INDEX, 0.0)
    return {s: m for s, m in moves.items() if s != P.INDEX and m >= US_UP and m - q >= US_EXCESS}


class UsCoupleBook:
    def __init__(self, store, market, today: date, prev_day: Optional[date],
                 notify: Optional[Callable[[str], object]] = None, now: Optional[datetime] = None) -> None:
        self.conn = store.conn
        self.market = market
        self.today = today
        self.prev_day = prev_day
        self.notify = notify or (lambda text: None)
        self.ledger = Ledger(self.conn, BOOK, TAG, today, START_CASH, SLOTS, notify=self.notify, ignore_halt=True)
        self.pairs = self._load_pairs()                     # us → [(kr_code, kr_name, corr)]
        self.trig: Optional[dict[str, float]] = None
        self.carded = False
        self.cands: Optional[dict[str, dict]] = None
        self.done: set[str] = {t["code"] for t in self.ledger.open_trades() if t["date"] == today}
        self.summarized = self.ledger.reported()
        self.summary_sink = None

    def _load_pairs(self) -> dict[str, list]:
        try:
            c = P.connect(read_only=True)
            rows = c.execute("SELECT us_symbol, kr_code, kr_name, corr FROM pairs WHERE status IN ('후보', '확정') ORDER BY corr DESC").fetchall()
            c.close()
        except Exception:
            logging.exception("미국 짝: pairs 읽기 실패")
            return {}
        out: dict[str, list] = {}
        for us, code, name, corr in rows:
            out.setdefault(us, []).append((code, name, corr))
        return out

    def cash(self) -> float:
        return self.ledger.cash()

    def open_trades(self):
        return self.ledger.open_trades()

    # ------------------------------------------------------------ 아침
    def _check_us(self, now: datetime) -> None:
        self.trig = {}
        if not self.pairs or self.prev_day is None:
            return
        try:
            mv = us_moves(list(self.pairs) + [P.INDEX], self.prev_day, now)
        except Exception:
            logging.exception("미국 짝: 밤사이 등락 계산 실패")
            return
        self.trig = triggered(mv)
        self.qqq = mv.get(P.INDEX, 0.0)
        logging.info("미국 짝: 밤사이 +%.0f%%↑·나스닥 대비 +%.0f%%p↑ %s개 %s", US_UP * 100, US_EXCESS * 100, len(self.trig),
                     ", ".join(f"{s[:-4]} {m:+.1%}" for s, m in sorted(self.trig.items(), key=lambda x: -x[1])))

    def _card(self, now: datetime) -> None:
        self.carded = True
        if not self.trig:
            return
        news = {}
        try:
            from kiwoom_trading.common import us_news
            us_news.fetch(list(self.trig), days=2)
            since = (datetime.combine(self.prev_day, time(6, 0)) - timedelta(hours=9)) if self.prev_day else datetime(2000, 1, 1)
            news = {s: us_news.headlines(s, since, 2) for s in self.trig}
        except Exception:
            logging.exception("미국 짝: 뉴스 받기 실패")
        lines = [f"{TAG} {now:%m-%d} 아침 — 간밤 미국 짝 종목 급등 (나스닥 {self.qqq:+.1%}). 오늘 짝 국장 종목이 오르며 끝나고 애프터에서 종가를 지키면 가상 매수"]
        for s, m in sorted(self.trig.items(), key=lambda x: -x[1]):
            krs = ", ".join(f"{n}({c})" for c, n, _ in self.pairs.get(s, [])[:5])
            lines.append(f"\n🇺🇸 {s[:-4]} {m:+.1%} → 🇰🇷 {krs}")
            for ts, title, src, kind in news.get(s, []):
                lines.append(f"   📰 {'[' + kind + '] ' if kind else ''}{title} ({src}, {(ts + timedelta(hours=9)):%m-%d %H:%M})")
        self.notify("\n".join(lines))

    # ------------------------------------------------------------ 오후·애프터
    def _freeze(self, value_top) -> None:
        self.cands = {}
        if not self.trig:
            return
        rank = {r.code: r for r in value_top}
        for s, m in self.trig.items():
            for code, name, corr in self.pairs.get(s, []):
                r = rank.get(code)
                if code in self.cands:
                    continue
                why = None
                if r is None:
                    why = "KRX 대금 200위 밖"
                elif not r.price or r.change_rate is None or r.change_rate <= 0:
                    why = f"정규장 {r.change_rate:+.1%} (상승 마감 아님)" if r and r.change_rate is not None else "등락 없음"
                elif r.change_rate >= LIMIT_UP:
                    why = "상한가 마감"
                elif (r.trade_value or 0) < MIN_VALUE:
                    why = f"대금 {(r.trade_value or 0) / 1e8:,.0f}억 (100억 미만)"
                self.cands[code] = {"name": name, "us": s, "us_move": m, "corr": corr, "why": why,
                                    "close": float(r.price) if r and r.price else None, "chg": r.change_rate if r else None,
                                    "value": r.trade_value if r else None}
        logging.info("미국 짝 후보 %s종목: %s", len(self.cands),
                     ", ".join(f"{v['name']}({v['us'][:-4]}) {v['why'] or '통과'}" for v in self.cands.values()))

    def tick(self, now: datetime, value_top=()) -> None:
        tm = now.time()
        self.ledger.manage(now, price_source(self.market, value_top))      # 다음 날 09:00 매도
        if self.trig is None and tm >= CARD_AT:
            self._check_us(now)
        if not self.carded and self.trig is not None and tm < FREEZE_AT:
            self._card(now)
        if self.summarized:
            return
        if self.cands is None and tm >= FREEZE_AT and self.trig is not None:
            self._freeze(value_top)
        if self.cands and BUY_FROM <= tm < BUY_UNTIL:
            for code, v in self.cands.items():
                if v["why"] or code in self.done:
                    continue
                try:
                    q = self.market.quote(code, integrated=True)
                except Exception:
                    logging.warning("미국 짝: %s 시세 조회 실패", code)
                    continue
                if q and q.price and q.price >= v["close"]:
                    self.done.add(code)
                    note = (f"🇺🇸 {v['us'][:-4]} 밤사이 {v['us_move']:+.1%} 짝(상관 {v['corr']:.2f}) · 정규장 {v['chg']:+.1%} · "
                            f"대금 {v['value'] / 1e8:,.0f}억 · 애프터 {q.price:,} ≥ 종가 {v['close']:,.0f}")
                    self.ledger.buy(now, code, v["name"], float(q.price), Plan(next_day=True), note=note)
        if self.cands is not None and BUY_UNTIL <= tm < SUMMARY_UNTIL:
            self.summarized = True
            self.ledger.mark_reported()
            if not self.cands:
                return
            try:
                now_mv = us_moves(sorted({v["us"] for v in self.cands.values()}), self.today, now)
            except Exception:
                now_mv = {}
            bought = [f"  {v['name']} ← {v['us'][:-4]}" for c, v in self.cands.items() if c in self.done]
            missed = [f"  · {v['name']} ← {v['us'][:-4]} — {v['why'] or '18시까지 애프터가 종가 아래'}" for c, v in self.cands.items() if c not in self.done]
            pre = ", ".join(f"{s[:-4]} {m:+.1%}" for s, m in now_mv.items())
            text = f"{TAG} 18:00 정리 — 후보 {len(self.cands)}종목 중 {len(bought)}종목 가상 매수 (다음 날 09:00 매도)"
            if pre:
                text += f"\n  미국 짝 종목 오늘 16:00 이후(프리마켓): {pre}"
            text += ("\n" + "\n".join(bought) if bought else "") + ("\n  못 산 후보:\n" + "\n".join(missed) if missed else "")
            self.notify(text + "\n" + self.ledger.summary_line())
