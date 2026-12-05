"""V1·V2 를 가상 매매 엔진(replay)으로 최근 30일 재생 — 안전 손절 폭 비교."""
import copy, csv, os, sys
sys.path.insert(0, r"D:\Ellie\trading")
from kiwoom_trading.strategies.crypto_bulljang import core, rules
from kiwoom_trading.strategies.crypto_align.core import load_funding
bars = [core.Bar(int(r["t"]), *(float(r[x]) for x in "ohlcv")) for r in csv.DictReader(open(os.path.join(core.data_dir(), "klines_1m.csv")))]
ctx = core.Context(bars); rates = load_funding(core.SYMBOL)
t0 = bars[-1].t + core.MIN_MS - 30 * core.DAY_MS
for vs in [0.01, 0.02, 0.03, 0.05, 0.08]:
    rules.V_STOP = vs
    for code in ["V1", "V2"]:
        r = copy.deepcopy(rules.BY_CODE[code]); r.paused = False
        st = core.State(last_t=t0 - 1, started_t=t0)
        tr = core.replay(ctx, st, rates, rules=[r])
        stops = sum(1 for x in tr if x["reason"] == "손절")
        print(f"손절 {vs*100:.0f}% {code} {len(tr)}건 손절 {stops} 1배 {st.book(code).cash[0]:.0f} 2배 {st.book(code).cash[1]:.0f}")
