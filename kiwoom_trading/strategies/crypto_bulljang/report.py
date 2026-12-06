"""🔥 불장단타왕 SOXLUSDT 가상 매매 — 기법별 표 HTML 리포트와 매일 일지.

- 리포트: data/reports/crypto_bulljang_SOXLUSDT.html (게시는 하지 않음, 텔레그램 파일로만)
- 일지: docs/journal/crypto/bulljang-SOXLUSDT-YYYY-MM-DD.md (하루 = 한국 09:00 ~ 다음 날 09:00), 텔레그램 기법별 표
    python -m kiwoom_trading.strategies.crypto_bulljang.report              # 리포트만 다시 만들기
    python -m kiwoom_trading.strategies.crypto_bulljang.report 2026-11-30   # 그날 일지 다시 만들기 (전송 안 함)
- 문서는 '~임/~됨/~함' 문체, 끝에 약어 풀이.
"""
from __future__ import annotations

import argparse
import html
import json
import os
from datetime import date, datetime, timedelta, timezone

from kiwoom_trading.common.daily_store import PROJECT_ROOT
from kiwoom_trading.strategies.crypto_bulljang import core
from kiwoom_trading.strategies.crypto_bulljang.rules import OKX_ACTIVE, RULES

KST = timezone(timedelta(hours=9))
DOC_DIR = os.path.join(PROJECT_ROOT, "docs", "journal", "crypto")
ABBR = ("약어 풀이 — SOXL: Direxion Daily Semiconductor Bull 3X, 미국 반도체 지수를 하루 3배로 따라가는 ETF · "
        "USDT: 테더, 1달러에 맞춘 코인 · ETF: Exchange Traded Fund, 거래소에서 사고파는 지수 펀드 · "
        "VWMA: Volume Weighted Moving Average, 거래량 가중 이동평균 · SMA: Simple Moving Average, 단순 이동평균 · "
        "RSI: Relative Strength Index, 과매수·과매도 지표 · R: 1회 손절폭(진입가−손절가) 한 칸 · UTC: 세계 표준시 (한국 시각 −9시간)")
ABBR_OKX = ("BTC: 비트코인 · SWAP: 만기 없는 무기한 선물 · TP/SL: Take Profit / Stop Loss, 거래소에 미리 걸어 두는 익절·손절 주문")


def _k(ms: int, fmt: str = "%m-%d %H:%M") -> str:
    return datetime.fromtimestamp(ms / 1000, KST).strftime(fmt)


def _label(code: str) -> str:
    return next((r.label for r in RULES if r.code == code), f"🔥 {code}")


def _p(x: float) -> str:
    return f"{x * 100:+.2f}%"


def _day_ms(day: date) -> tuple[int, int]:
    s = int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() * 1000)
    return s, s + core.DAY_MS


def stats(trades: list[dict]) -> dict:
    """끝난 매매 목록 → 건수·승률·잔고·최대 낙폭 (1배·2배)."""
    out = {"n": len(trades), "win": 0.0, "cash1": core.SEED, "cash2": core.SEED, "mdd1": 0.0, "mdd2": 0.0, "stops": 0}
    if not trades:
        return out
    out["win"] = sum(1 for t in trades if t["net1"] > 0) / len(trades)
    for key, ck, mk in (("net1", "cash1", "mdd1"), ("net2", "cash2", "mdd2")):
        eq, pk, mdd = core.SEED, core.SEED, 0.0
        for t in trades:
            eq *= 1 + t[key]
            pk = max(pk, eq)
            mdd = min(mdd, eq / pk - 1)
        out[ck], out[mk] = eq, mdd
    out["stops"] = sum(1 for t in trades if t["reason"].startswith("손절"))
    return out


def table_rows(all_tr: list[dict], upto_ms: int | None = None, day_rng: tuple[int, int] | None = None) -> list[dict]:
    rows = []
    for r in RULES:
        tr = [t for t in all_tr if t["code"] == r.code and (upto_ms is None or t["exit_t"] <= upto_ms)]
        s = stats(tr)
        s["code"], s["label"], s["side"] = r.code, r.label, r.side_txt
        if day_rng:
            dt = [t for t in tr if day_rng[0] < t["exit_t"] <= day_rng[1]]
            s["day_n"] = len(dt)
            s["day1"] = sum(t["net1"] for t in dt)
            s["day2"] = sum(t["net2"] for t in dt)
        rows.append(s)
    return rows


# ── 일지 ────────────────────────────────────────────────────────────
def build_day(day: date, ctx: core.Context, st: core.State, all_tr: list[dict]) -> tuple[str, str]:
    s, e = _day_ms(day)
    rows = table_rows(all_tr, upto_ms=e, day_rng=(s, e))
    exits = [t for t in all_tr if s < t["exit_t"] <= e]
    seg = [b for b in ctx.bars if s <= b.t < e]
    L = [f"# 📓 🔥 불장단타왕 {core.SYMBOL} 가상 매매일지 {day:%Y-%m-%d}", "",
         f"- 기간: {day:%m-%d} 09:00 ~ {day + timedelta(days=1):%m-%d} 09:00 (한국 시각) · 실제 주문 없는 가상 장부",
         "- 기법마다 1,000 USDT 1배 잔고·2배 잔고를 따로 둠. 신호 봉 다음 1분봉 시가 체결, 손절·익절은 1분봉 고가·저가(같은 봉이면 손절 먼저), "
         "1회 손실 한도 잔고 2%로 수량, 수수료 0.05%×2·펀딩비 포함", ""]
    L += ["## 시장", ""]
    if seg:
        o, c = seg[0].o, seg[-1].c
        hi, lo = max(b.h for b in seg), min(b.l for b in seg)
        L.append(f"- {core.SYMBOL}: 시가 {o:,.3f} → 종가 {c:,.3f} ({_p(c / o - 1)}), 고가 {hi:,.3f} · 저가 {lo:,.3f} (하루 폭 {_p(hi / lo - 1)})")
    L.append("")
    L += ["## 기법별 표 (시작부터 이날까지)", "",
          "| 기법 | 방향 | 이날 건수 | 이날 1배 합 | 누적 건수 | 승률 | 1배 잔고 | 2배 잔고 | 최대 낙폭 1배 / 2배 |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        win = f"{r['win'] * 100:.0f}%" if r["n"] else "—"
        L.append(f"| {r['label']} | {r['side']} | {r['day_n']} | {_p(r['day1'])} | {r['n']} | "
                 f"{win} | {r['cash1']:,.1f} | {r['cash2']:,.1f} | {_p(r['mdd1'])} / {_p(r['mdd2'])} |")
    L.append("")
    L += ["## 매매 한 건씩", ""]
    if not exits:
        L += ["- 이날 끝난 매매 없음.", ""]
    for n, t in enumerate(exits, 1):
        L += [f"### {n}. {next(r['label'] for r in rows if r['code'] == t['code'])} {'롱' if t['side'] > 0 else '숏'} "
              f"{_k(t['entry_t'])} → {_k(t['exit_t'])} ({t['reason']})", "",
              f"- 신호: {_k(t['signal_t'])} 봉 마감 · {t['note']}",
              f"- 진입 {t['entry']:,.3f} · 손절선 {t['stop']:,.3f} · 평균 청산 {t['exit']:,.3f} · 청산 나눔: {t['parts'] or '—'}",
              f"- 명목 비율 1배 {t['frac1']:.2f} · 2배 {t['frac2']:.2f} (잔고 대비) · 펀딩 {t['fund'] * 100:+.4f}%",
              f"- 손익: **1배 {_p(t['net1'])} · 2배 {_p(t['net2'])}**" + (" · 2배 잔고 강제청산" if t["liq2"] else ""), ""]
    held = [(b.code, b.pos) for b in st.books.values() if b.pos and b.pos.entry_t < e]
    if held:
        L += ["## 지금 들고 있음", ""]
        for code, p in held:
            L.append(f"- {_label(code)} {'롱' if p.side > 0 else '숏'} {_k(p.entry_t)} {p.entry:,.3f} · 손절 {p.stop:,.3f} · 남은 비율 {p.rem * 100:.0f}%")
        L.append("")
    halts = [b for b in st.books.values() if b.halted]
    if halts:
        L += ["- 그날 중단: " + ", ".join(f"{_label(b.code)} ({b.halted})" for b in halts), ""]
    L += ["---", ABBR]
    md = "\n".join(L) + "\n"

    # 텔레그램: 기법마다 한 줄 (번호 옆에 항상 이름 — CLAUDE.md 3번)
    tg = [f"📓 🔥 불장단타왕 {core.SYMBOL} 가상 {day:%m-%d} 09시~다음 날 09시 (기법별 1,000 USDT)"]
    for r in rows:
        win = f"{r['win'] * 100:.0f}%" if r["n"] else "—"
        tg.append(f"{r['label']}: 오늘 {r['day_n']} · 누적 {r['n']} · 승률 {win} · 1배 {r['cash1']:,.1f} · 2배 {r['cash2']:,.1f}"
                  f" · 최대 낙폭 {r['mdd1'] * 100:.1f}%/{r['mdd2'] * 100:.1f}%")
    if held:
        tg.append("보유: " + ", ".join(f"{_label(c)} {'롱' if p.side > 0 else '숏'} {p.entry:,.3f}" for c, p in held))
    return md, "\n".join(tg)


def write_day(day: date, ctx: core.Context, st: core.State, all_tr: list[dict], send: bool = False) -> str:
    md, tg = build_day(day, ctx, st, all_tr)
    os.makedirs(DOC_DIR, exist_ok=True)
    path = os.path.join(DOC_DIR, f"bulljang-{core.SYMBOL}-{day:%Y-%m-%d}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(md)
    if send:
        from kiwoom_trading.common.telegram import send_telegram_message
        send_telegram_message(tg)
    return path


# ── HTML 리포트 ─────────────────────────────────────────────────────
def demo_rows(demo: list[dict]) -> list[dict]:
    """OKX 모의 체결 장부 → 기법별 건수·승률·손익(USDT)·수수료·펀딩·몫 잔고·신호 대비 진입 차이."""
    rows = []
    for r in RULES:
        tr = [t for t in demo if t["code"] == r.code]
        if not tr and (r.paused or r.code not in OKX_ACTIVE):
            continue
        slip = [t["side"] * (t["entry"] / t["sig_entry"] - 1) for t in tr if t.get("sig_entry")]
        rows.append({"code": r.code, "label": r.label, "side": r.side_txt, "n": len(tr),
                     "win": sum(1 for t in tr if t["pnl"] > 0) / len(tr) if tr else 0.0,
                     "pnl": sum(t["pnl"] for t in tr), "fee": sum(t["fee"] for t in tr), "fund": sum(t["fund"] for t in tr),
                     "cash": tr[-1]["cash"] if tr else core.SEED, "slip": sum(slip) / len(slip) if slip else None})
    return rows


def build(ctx: core.Context | None, st: core.State | None, all_tr: list[dict], symbol: str | None = None,
          source: str | None = None, demo: list[dict] | None = None, demo_held: list[dict] | None = None,
          out_name: str | None = None) -> str:
    """기법별 표 HTML. symbol·demo 를 주면 OKX 모의거래 장부(okx_bulljang)도 같이 보여 줌 (안 주면 SOXL 그대로)."""
    symbol = symbol or core.SYMBOL
    rows = table_rows(all_tr)
    cut = (ctx.bars[-1].t - 5 * core.DAY_MS) if ctx and ctx.bars else 0
    candles = []
    if ctx:
        T = ctx.tf[5]
        candles = [[T.t[i] // 1000 + 9 * 3600, round(T.o[i], 3), round(T.h[i], 3), round(T.l[i], 3), round(T.c[i], 3)]
                   for i in range(len(T)) if T.t[i] >= cut]
    trs = [{"code": t["code"], "side": t["side"], "e": t["entry_t"] // 1000 + 9 * 3600, "x": t["exit_t"] // 1000 + 9 * 3600,
            "ek": _k(t["entry_t"]), "xk": _k(t["exit_t"]), "ep": t["entry"], "xp": t["exit"], "why": t["reason"],
            "parts": t["parts"], "r1": round(t["net1"] * 100, 2), "r2": round(t["net2"] * 100, 2)} for t in all_tr]
    held = []
    if st:
        for b in st.books.values():
            if b.pos:
                p = b.pos
                held.append({"code": b.code, "side": p.side, "ek": _k(p.entry_t), "ep": p.entry, "stop": p.stop,
                             "rem": round(p.rem * 100), "e": p.entry_t // 1000 + 9 * 3600})
    dtr = [{"code": t["code"], "side": t["side"], "ek": _k(t["entry_t"]), "xk": _k(t["exit_t"]), "ep": t["entry"],
            "sp": t.get("sig_entry"), "xp": t["exit"], "sz": t["sz"], "qty": t["qty"], "why": t["reason"], "fee": t["fee"],
            "fund": t["fund"], "pnl": t["pnl"], "net": round(t["net"] * 100, 2)} for t in (demo or [])]
    dheld = [{"code": p["code"], "side": p["side"], "ek": _k(p["entry_t"]), "ep": p["entry"], "sz": p["sz"], "stop": p["stop"]}
             for p in (demo_held or [])]
    payload = {"symbol": symbol, "source": source or "바이낸스 공개 시세, 실제 주문 없음", "rows": rows,
               "demo": demo_rows(demo) if demo is not None else None, "dtrades": dtr, "dheld": dheld, "trades": trs, "held": held, "candles": candles,
               "rules": [{"code": r.code, "label": r.label, "side": r.side_txt, "summary": r.summary} for r in RULES],
               "start": _k(st.started_t, "%Y-%m-%d %H:%M") if st and st.started_t else "",
               "halts": [{"code": b.code, "why": b.halted} for b in (st.books.values() if st else []) if b.halted],
               "built": datetime.now(KST).strftime("%Y-%m-%d %H:%M")}
    abbr = ABBR if demo is None else ABBR + " · " + ABBR_OKX
    body = (TEMPLATE.replace("__DATA__", json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
            .replace("__ABBR__", html.escape(abbr)).replace("__SYMBOL__", html.escape(symbol)))
    out_dir = os.path.join(PROJECT_ROOT, "data", "reports")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, out_name or f"crypto_bulljang_{symbol}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write("<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\">"
                "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"></head><body>" + body + "</body></html>")
    return path


TEMPLATE = r"""<title>🔥 불장단타왕 __SYMBOL__ 가상 매매</title>
<style>
:root{--bg:#f3f5f7;--panel:#fff;--fg:#17202a;--muted:#5d6b7a;--line:#d9dfe6;--accent:#c2410c;--up:#14935f;--down:#d0443a;--grid:#e8ecf0;
  --f-body:system-ui,-apple-system,"Malgun Gothic",sans-serif;--f-num:ui-monospace,Consolas,monospace}
@media (prefers-color-scheme: dark){:root{--bg:#0f1419;--panel:#161d24;--fg:#e4e9ee;--muted:#8b98a6;--line:#26313b;--accent:#fb923c;
  --up:#3cc48a;--down:#f06a5f;--grid:#1d262f;color-scheme:dark}}
*{box-sizing:border-box} body{background:var(--bg);color:var(--fg);font-family:var(--f-body);font-size:14px;line-height:1.55;margin:0}
.wrap{max-width:1180px;margin:0 auto;padding:20px 16px 40px;display:flex;flex-direction:column;gap:16px}
h1{font-size:22px;margin:0} .sub{color:var(--muted);margin:4px 0 0;max-width:90ch}
.sec{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:14px;min-width:0}
.sec h2{font-size:15px;margin:0 0 8px}
.tbl{overflow-x:auto} table{border-collapse:collapse;width:100%;font-size:12.5px;font-variant-numeric:tabular-nums}
th,td{padding:6px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th{color:var(--muted);font-weight:500} td.l,th.l{text-align:left} td.num{font-family:var(--f-num)} td.wrap{white-space:normal;text-align:left;min-width:320px}
.pos{color:var(--up)} .neg{color:var(--down)} #chart{height:460px;width:100%} .empty{color:var(--muted)}
footer{font-size:12px;color:var(--muted);border-top:1px solid var(--line);padding-top:10px}
</style>
<div class="wrap">
<header><h1>🔥 불장단타왕 · __SYMBOL__ 선물 가상 매매</h1>
<p class="sub" id="sub"></p></header>
<section class="sec"><h2>기법별 표</h2><div class="tbl"><table><thead><tr><th class="l">기법</th><th class="l">방향</th><th>건수</th><th>승률</th>
<th>손절</th><th>1배 잔고</th><th>2배 잔고</th><th>최대 낙폭 1배</th><th>최대 낙폭 2배</th></tr></thead><tbody id="rows"></tbody></table></div>
<p class="empty" id="held"></p></section>
<section class="sec" id="demo" hidden><h2>OKX 모의거래 체결 (기법별 1,000 USDT 몫)</h2><div class="tbl"><table><thead><tr><th class="l">기법</th><th class="l">방향</th><th>건수</th><th>승률</th>
<th>손익 USDT</th><th>수수료</th><th>펀딩</th><th>몫 잔고</th><th>신호 대비 진입 차이</th></tr></thead><tbody id="drows"></tbody></table></div>
<p class="empty" id="dheld"></p>
<div class="tbl"><table><thead><tr><th class="l">기법</th><th class="l">방향</th><th class="l">진입 (한국 시각)</th><th>모의 체결가</th><th>신호 체결가</th><th>계약</th>
<th class="l">청산</th><th>청산가</th><th class="l">이유</th><th>수수료</th><th>펀딩</th><th>손익 USDT</th><th>몫 대비</th></tr></thead><tbody id="dtrs"></tbody></table></div>
<p class="sub">신호 체결가 = OKX 실전 공개 1분봉 시가(신호 장부), 모의 체결가 = OKX 모의 계좌 실제 체결 평균가. 펀딩은 OKX 실제 펀딩 비율 × 진입 명목으로 추정함.</p></section>
<section class="sec"><h2>5분봉 차트와 가상 매매 (최근 5일)</h2><div id="chart" role="img" aria-label="5분봉 차트와 진입·청산 표시"></div></section>
<section class="sec"><h2>끝난 매매</h2><div class="tbl"><table><thead><tr><th class="l">기법</th><th class="l">방향</th><th class="l">진입 (한국 시각)</th><th>진입가</th>
<th class="l">청산</th><th>평균 청산가</th><th class="l">이유 · 나눔</th><th>1배</th><th>2배</th></tr></thead><tbody id="trs"></tbody></table></div></section>
<section class="sec"><h2>기법별 숫자 규칙 (문서 = 영상 그대로, 정의 = 숫자가 없어 정한 값)</h2><div class="tbl"><table><thead><tr><th class="l">기법</th><th class="l">방향</th><th class="l">규칙</th></tr></thead><tbody id="rules"></tbody></table></div>
<p class="sub">공통: 1회 손실 한도 잔고 2%로 수량(명목 ≤ 잔고×레버리지), 손익비 3 미만 거름(목표가 있는 기법), 하루(한국 09시 기준) 손실 3번 연속·하루 −10%·한 달 −30%면 중단, 같은 자리(±0.5%, 4시간) 세 번째 안 들어감, 5분봉 이평선 꼬임(≤0.5%)이면 이평선 기법 쉼, 분할 매수는 한 번에로 단순화. 2배 잔고는 격리 증거금 기준 강제청산 계산.</p></section>
<footer><p id="built"></p><p>__ABBR__</p></footer>
</div>
<script src="https://unpkg.com/lightweight-charts@4.1.3/dist/lightweight-charts.standalone.production.js"></script>
<script>
const D=__DATA__; const $=id=>document.getElementById(id);
const fmt=(x,d=2)=>Number(x).toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d});
const pct=x=>(x>0?'+':'')+fmt(x,2)+'%'; const cls=x=>x>0?'pos':(x<0?'neg':'');
const LB=Object.fromEntries(D.rules.map(r=>[r.code,r.label.replace('🔥 ','')]));
const esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
$('sub').textContent=`기법마다 1,000 USDT 1배·2배 가상 잔고. ${D.start?D.start+' (한국 시각) 시작. ':''}${D.source}. 신호 봉 다음 1분봉 시가 체결, 손절·익절은 1분봉 고가·저가(같은 봉이면 손절 먼저).`;
$('built').textContent=`리포트 만든 때 ${D.built}`;
$('rows').innerHTML=D.rows.map(r=>`<tr><td class="l">${esc(r.label)}</td><td class="l">${r.side}</td><td class="num">${r.n}</td><td class="num">${r.n?fmt(r.win*100,0)+'%':'—'}</td><td class="num">${r.stops}</td>
<td class="num ${cls(r.cash1-1000)}">${fmt(r.cash1,1)}</td><td class="num ${cls(r.cash2-1000)}">${fmt(r.cash2,1)}</td><td class="num neg">${pct(r.mdd1*100)}</td><td class="num neg">${pct(r.mdd2*100)}</td></tr>`).join('');
$('held').textContent=(D.held.length?'지금 들고 있음: '+D.held.map(h=>`${esc(LB[h.code]||h.code)} ${h.side>0?'롱':'숏'} ${h.ek} ${fmt(h.ep,3)} (손절 ${fmt(h.stop,3)}, 남은 ${h.rem}%)`).join(' · '):'지금 들고 있는 포지션 없음.')
  +(D.halts.length?' · 오늘 중단: '+D.halts.map(h=>`${esc(LB[h.code]||h.code)} (${h.why})`).join(', '):'');
$('trs').innerHTML=D.trades.length?D.trades.slice().reverse().map(t=>`<tr><td class="l">${esc(LB[t.code]||t.code)}</td><td class="l">${t.side>0?'롱':'숏'}</td><td class="l">${t.ek}</td><td class="num">${fmt(t.ep,3)}</td>
<td class="l">${t.xk}</td><td class="num">${fmt(t.xp,3)}</td><td class="l">${esc(t.why)}${t.parts?' · '+esc(t.parts):''}</td><td class="num ${cls(t.r1)}">${pct(t.r1)}</td><td class="num ${cls(t.r2)}">${pct(t.r2)}</td></tr>`).join('')
  :'<tr><td colspan="9" class="l empty">아직 끝난 가상 매매 없음.</td></tr>';
if(D.demo){$('demo').hidden=false;
  $('drows').innerHTML=D.demo.map(r=>`<tr><td class="l">${esc(r.label)}</td><td class="l">${r.side}</td><td class="num">${r.n}</td><td class="num">${r.n?fmt(r.win*100,0)+'%':'—'}</td>
<td class="num ${cls(r.pnl)}">${fmt(r.pnl,2)}</td><td class="num">${fmt(r.fee,2)}</td><td class="num ${cls(r.fund)}">${fmt(r.fund,2)}</td><td class="num ${cls(r.cash-1000)}">${fmt(r.cash,1)}</td>
<td class="num">${r.slip==null?'—':pct(r.slip*100)}</td></tr>`).join('');
  $('dheld').textContent=D.dheld.length?'모의 계좌에 들고 있음: '+D.dheld.map(h=>`${esc(LB[h.code]||h.code)} ${h.side>0?'롱':'숏'} ${h.ek} ${fmt(h.ep,1)} · ${h.sz}계약 (거래소 손절 ${fmt(h.stop,1)})`).join(' · '):'모의 계좌에 들고 있는 포지션 없음.';
  $('dtrs').innerHTML=D.dtrades.length?D.dtrades.slice().reverse().map(t=>`<tr><td class="l">${esc(LB[t.code]||t.code)}</td><td class="l">${t.side>0?'롱':'숏'}</td><td class="l">${t.ek}</td><td class="num">${fmt(t.ep,1)}</td>
<td class="num">${t.sp==null?'—':fmt(t.sp,1)}</td><td class="num">${t.sz}</td><td class="l">${t.xk}</td><td class="num">${fmt(t.xp,1)}</td><td class="l">${esc(t.why)}</td><td class="num">${fmt(t.fee,2)}</td>
<td class="num ${cls(t.fund)}">${fmt(t.fund,2)}</td><td class="num ${cls(t.pnl)}">${fmt(t.pnl,2)}</td><td class="num ${cls(t.net)}">${pct(t.net)}</td></tr>`).join('')
    :'<tr><td colspan="13" class="l empty">아직 끝난 모의 매매 없음.</td></tr>';}
$('rules').innerHTML=D.rules.map(r=>`<tr><td class="l">${esc(r.label)}</td><td class="l">${r.side}</td><td class="wrap">${esc(r.summary)}</td></tr>`).join('');
if(window.LightweightCharts&&D.candles.length){
  const css=n=>getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const ch=LightweightCharts.createChart($('chart'),{autoSize:true,layout:{background:{type:'solid',color:css('--panel')},textColor:css('--muted')},
    grid:{vertLines:{color:css('--grid')},horzLines:{color:css('--grid')}},timeScale:{timeVisible:true,secondsVisible:false}});
  const s=ch.addCandlestickSeries({upColor:css('--up'),downColor:css('--down'),borderVisible:false,wickUpColor:css('--up'),wickDownColor:css('--down')});
  s.setData(D.candles.map(c=>({time:c[0],open:c[1],high:c[2],low:c[3],close:c[4]})));
  const t0=D.candles[0][0], snap=x=>x-x%300, m=[];
  D.trades.filter(t=>t.e>=t0).forEach(t=>{const c=t.r1>0?css('--up'):css('--down');
    m.push({time:snap(t.e),position:t.side>0?'belowBar':'aboveBar',color:c,shape:t.side>0?'arrowUp':'arrowDown',text:LB[t.code]||t.code});
    m.push({time:snap(t.x),position:t.side>0?'aboveBar':'belowBar',color:c,shape:'circle',text:pct(t.r1)});});
  D.held.filter(h=>h.e>=t0).forEach(h=>m.push({time:snap(h.e),position:h.side>0?'belowBar':'aboveBar',color:css('--accent'),shape:h.side>0?'arrowUp':'arrowDown',text:(LB[h.code]||h.code)+' 보유'}));
  s.setMarkers(m.sort((a,b)=>a.time-b.time));
}else{$('chart').innerHTML='<p class="empty">차트 라이브러리를 못 불러왔거나 봉이 없음.</p>';}
</script>
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("day", nargs="?", help="YYYY-MM-DD (한국 09시 시작일) — 주면 그날 일지")
    ap.add_argument("--send", action="store_true")
    a = ap.parse_args()
    from kiwoom_trading.strategies.crypto_bulljang.live import load_trades, state_path
    bars = core.load_1m(core.SYMBOL)
    ctx = core.Context(bars)
    st = None
    if os.path.exists(state_path()):
        with open(state_path(), encoding="utf-8") as f:
            st = core.State.from_json(json.load(f))
    all_tr = load_trades()
    if a.day:
        print(write_day(date.fromisoformat(a.day), ctx, st or core.State(), all_tr, send=a.send))
    else:
        print(build(ctx, st, all_tr))


if __name__ == "__main__":
    main()
