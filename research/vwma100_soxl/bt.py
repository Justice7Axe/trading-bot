"""SOXLUSDT 선물 VWMA100(불장단타왕) 한 달 백테스트 — 2026-12-05 사용자 요청.
A) 기존 🔥 불장단타왕 VWMA100 기법(B1·B4·S1·X1)을 엔진 그대로 재생 (새 장부, 수수료·펀딩 포함)
B) 단순 VWMA100 돌파 변형: m분봉 종가가 선 위로 넘으면 다음 봉 시가 진입, 반대로 넘으면 다음 봉 시가 청산
"""
import copy, json, sys, time
sys.path.insert(0, r"D:\Ellie\trading")
from kiwoom_trading.strategies.crypto_bulljang import core
from kiwoom_trading.strategies.crypto_bulljang.rules import BY_CODE
from kiwoom_trading.strategies.crypto_align.core import load_funding

FEE = 0.0005
DAYS = 30
import csv, os
bars = []
with open(os.path.join(core.data_dir(core.SYMBOL), "klines_1m.csv")) as f:
    for r in csv.DictReader(f):
        bars.append(core.Bar(int(r["t"]), float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]), float(r["v"])))
end = bars[-1].t + core.MIN_MS
t0 = end - DAYS * core.DAY_MS
kst = lambda ms: time.strftime("%m-%d %H:%M", time.gmtime(ms / 1000 + 9 * 3600))
print(f"기간 {kst(t0)} ~ {kst(end)} KST, 가격 {next(b.o for b in bars if b.t >= t0):.2f} → {bars[-1].c:.2f}")
rates = load_funding(core.SYMBOL)
ctx = core.Context(bars)

out = {"period": [kst(t0), kst(end)], "engine": {}, "simple": {}}
for code in ["B1", "B4", "S1", "X1"]:
    r = copy.deepcopy(BY_CODE[code]); r.paused = False
    st = core.State(last_t=t0 - 1, started_t=t0)
    tr = core.replay(ctx, st, rates, rules=[r])
    bk = st.book(code)
    rets = [t.get("ret1", t.get("net1")) for t in tr]
    out["engine"][code] = {"name": r.name, "n": len(tr), "cash1": bk.cash[0], "cash2": bk.cash[1],
                           "open": bool(bk.pos), "sample": tr[:1], "win": sum(1 for x in tr if x["net1"] > 0) / len(tr) if tr else 0, "avg": sum(x["net1"] for x in tr) / len(tr) if tr else 0}
    print(code, r.name, len(tr), round(out["engine"][code]["win"]*100), round(out["engine"][code]["avg"]*100,3), [round(c, 1) for c in bk.cash], "보유중" if bk.pos else "")

def simple(m, side_mode):
    T = ctx.tf[m]
    o, c, t, vw = T.o, T.c, T.t, T.vwma100
    pos, ent, eq, trades, peak, mdd = 0, 0.0, 1.0, [], 1.0, 0.0
    for j in range(1, len(c) - 1):
        if t[j + 1] < t0 or vw[j] is None or vw[j - 1] is None:
            continue
        up = c[j - 1] <= vw[j - 1] and c[j] > vw[j]
        dn = c[j - 1] >= vw[j - 1] and c[j] < vw[j]
        px = o[j + 1]
        if pos and ((pos == 1 and dn) or (pos == -1 and up)):
            g = pos * (px / ent - 1) - FEE * (1 + px / ent)
            eq *= 1 + g; trades.append(g); pos = 0
            peak = max(peak, eq); mdd = min(mdd, eq / peak - 1)
        if not pos:
            if up and side_mode in ("long", "both"): pos, ent = 1, px
            elif dn and side_mode in ("short", "both"): pos, ent = -1, px
    if pos:
        px = c[-1]; g = pos * (px / ent - 1) - FEE * (1 + px / ent); eq *= 1 + g; trades.append(g)
    w = [x for x in trades if x > 0]; l = [x for x in trades if x <= 0]
    pf = sum(w) / -sum(l) if l and sum(l) else None
    return {"n": len(trades), "ret": eq - 1, "win": len(w) / len(trades) if trades else 0,
            "avg": sum(trades) / len(trades) if trades else 0, "pf": pf, "mdd": mdd}

for m in [1, 5, 15, 60, 240]:
    if m not in ctx.tf: continue
    for sm in ["long", "short", "both"]:
        s = simple(m, sm); out["simple"][f"{m}m_{sm}"] = s
        print(f"{m}분 {sm:5} n={s['n']:4} 수익 {s['ret']*100:+7.1f}% 승률 {s['win']*100:4.0f}% 건당 {s['avg']*100:+.2f}% PF {s['pf'] and round(s['pf'],2)} 낙폭 {s['mdd']*100:.1f}%")
json.dump(out, open(r"D:\Ellie\trading\research\vwma100_soxl\result.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
