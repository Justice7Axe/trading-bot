"""🔥 불장단타왕 SOXLUSDT 가상 매매 — 엔진·기법 시험 (네트워크 없음, 가짜 1분봉).

    python -m tests.test_crypto_bulljang        # pytest 없이
"""
import json
import random

from kiwoom_trading.strategies.crypto_bulljang import core, rules
from kiwoom_trading.strategies.crypto_bulljang.rules import Rule

T0 = 1_780_000_000_000 // core.DAY_MS * core.DAY_MS   # 어떤 날 00:00 UTC
M = core.MIN_MS


def bars_from(ohlc, vol=1.0):
    return [core.Bar(T0 + i * M, o, h, l, c, vol) for i, (o, h, l, c) in enumerate(ohlc)]


def flat(n, px=100.0):
    return [(px, px, px, px)] * n


class Stub(Rule):
    """정해 둔 1분봉 번호에서만 신호를 내는 시험용 기법."""
    ma_based = False

    def __init__(self, code, at, sig, exit_at=None):
        self.code, self.name, self.at_k, self.sig, self.exit_at = code, "시험", set(at), sig, exit_at or {}

    def signal(self, ctx, k):
        if k not in self.at_k:
            return None
        s = dict(self.sig)
        if s.get("level") == "k":                       # 신호마다 다른 가격대 (같은 자리 규칙 피함)
            s["level"] = 100.0 + k
        return s

    def manage(self, ctx, k, p):
        return self.exit_at.get(k, "")


LONG = {"side": 1, "stop": 99.0, "targets": [("px", 103.0, 1.0, "목표")], "rr_target": None, "level": 0.0, "max_hold_min": 600}


def run(ohlc, rule, rates=None):
    ctx = core.Context(bars_from(ohlc))
    st = core.State(last_t=-1)
    tr = core.replay(ctx, st, rates, rules=[rule])
    return tr, st


def test_entry_next_open_and_take_profit():
    o = flat(30)
    o[11] = (100.0, 100.2, 99.8, 100.1)
    o[15] = (100.5, 103.5, 100.4, 103.2)
    tr, st = run(o, Stub("T", [10], LONG))
    t = tr[0]
    assert t["signal_t"] == T0 + 10 * M and t["entry_t"] == T0 + 11 * M and t["entry"] == 100.0
    assert t["exit_t"] == T0 + 15 * M and abs(t["exit"] - 103.0) < 1e-9 and t["reason"] == "익절 목표"
    # 손절폭 1% → 1배 잔고 명목 = 잔고 × min(1, 2%/1%) = 1배, 2배 잔고 = 2배
    assert abs(t["frac1"] - 1.0) < 1e-9 and abs(t["frac2"] - 2.0) < 1e-9
    exp1 = 0.03 - 0.0005 - 0.0005 * 1.03
    assert abs(t["net1"] - exp1) < 1e-9 and abs(t["net2"] - 2 * exp1) < 1e-9
    assert abs(st.books["T"].cash[0] - 1000 * (1 + exp1)) < 1e-6


def test_stop_first_when_both_hit_same_bar():
    o = flat(30)
    o[14] = (100.0, 104.0, 98.0, 100.0)       # 목표 103·손절 99 둘 다 닿음
    tr, _ = run(o, Stub("T", [10], LONG))
    assert tr[0]["reason"] == "손절" and abs(tr[0]["exit"] - 99.0) < 1e-9 and tr[0]["net1"] < 0


def test_gap_stop_fills_at_open():
    o = flat(30)
    o[14] = (97.0, 97.5, 96.0, 97.2)          # 시가가 이미 손절선 아래
    tr, _ = run(o, Stub("T", [10], LONG))
    assert tr[0]["reason"] == "손절" and tr[0]["exit"] == 97.0


def test_short_profit_and_ladder():
    sig = {"side": -1, "stop": 101.0, "targets": rules.LADDER, "rr_target": None, "level": 0.0, "max_hold_min": 600}
    o = flat(40)
    o[13] = (100.0, 100.1, 98.9, 99.0)       # 1R(99) 닿음
    o[16] = (99.0, 99.1, 96.5, 97.0)         # 2R(98)·3R(97) 닿음, 4R(96) 못 닿음
    o[20] = (97.0, 97.1, 95.5, 96.0)         # 4R(96) 닿음
    tr, _ = run(o, Stub("T", [10], sig))
    t = tr[0]
    assert t["side"] == -1 and t["reason"] == "익절 4R" and t["parts"] == "1R 25%·2R 25%·3R 25%·4R 25%"
    assert abs(t["exit"] - 97.5) < 1e-9 and t["net1"] > 0


def test_partial_then_stop():
    sig = dict(LONG, targets=[("px", 101.0, 0.5, "절반"), ("px", 103.0, 0.5, "끝")])
    o = flat(30)
    o[13] = (100.0, 101.2, 99.9, 101.0)
    o[16] = (100.0, 100.1, 98.5, 99.0)
    tr, st = run(o, Stub("T", [10], sig))
    t = tr[0]
    assert t["reason"] == "손절" and t["parts"] == "절반 50%·손절 50%" and abs(t["exit"] - 100.0) < 1e-9
    ev = [e["type"] for e in st.events if e["code"] == "T"]
    assert ev == ["signal", "open", "partial", "close"]


def test_close_based_exit_next_open_and_time_limit():
    o = [(100.0 + i * 0.01,) * 4 for i in range(40)]
    tr, _ = run(o, Stub("T", [10], LONG, exit_at={14: "이평선 이탈"}))
    assert tr[0]["reason"] == "이평선 이탈" and tr[0]["exit_t"] == T0 + 15 * M and tr[0]["exit"] == o[15][0]
    tr, _ = run(o, Stub("T", [10], dict(LONG, max_hold_min=2)))
    # 11분 시가 진입 → 11·12분봉 2개 끝나면 13분 시가 청산 (B1 '캔들 2개')
    assert tr[0]["exit_t"] == T0 + 13 * M and tr[0]["reason"].startswith("시간 끝")


def test_liquidation_2x_on_gap():
    sig = dict(LONG, stop=98.0)              # 손절폭 2% → 1배 명목 1배, 2배 명목 1배(위험 2%), 증거금 = 명목/2
    o = flat(30)
    o[14] = (40.0, 41.0, 39.0, 40.0)         # 청산가(100×0.505=50.5) 아래로 갭
    tr, st = run(o, Stub("T", [10], sig))
    t = tr[0]
    assert t["liq2"] == 1 and "강제청산" in t["reason"]
    assert abs(t["net1"] - (-0.6 - 0.0005 - 0.0005 * 0.4)) < 1e-9
    assert abs(t["net2"] - (-0.5 - 0.0005)) < 1e-9          # 2배 잔고 = 증거금(명목 절반) 전부 + 진입 수수료
    assert any(e["type"] == "liquidation" for e in st.events)


def test_streak_halt_then_next_day():
    n = 1440 + 60
    o = flat(n)
    for k in (15, 35, 55):
        o[k] = (100.0, 100.0, 98.0, 99.0)    # 손절 3번
    tr, st = run(o, Stub("T", [10, 25, 45, 65, 1450], dict(LONG, level="k")))
    opens = [e["t"] for e in st.events if e["type"] == "open"]
    assert len(tr) >= 3 and all(t["reason"] == "손절" for t in tr[:3])
    # 2026-11-30 사용자 '쉬지 말고' → 연속 손절 중단 끔: 4번째 신호도 사고 halt 없음
    assert T0 + 66 * M in opens
    assert not any(e["type"] == "halt" for e in st.events)
    assert T0 + 1451 * M in opens                       # 다음 날(00:00 UTC 넘어)도 삼


def test_funding_paid_while_holding():
    o = flat(1440 + 30)
    sig = dict(LONG, targets=[], max_hold_min=2000)
    rates = [(T0 + 480 * M + 3, 0.001)]                  # 08:00 UTC 펀딩 0.1% (ms 어긋남도 분으로 맞춤)
    tr, st = run(o, Stub("T", [10], sig), rates)
    p = st.books["T"].pos
    assert p is not None and abs(p.fund - 0.001) < 1e-12
    assert abs(p.pnl[0] - (-0.5 - 1.0)) < 1e-9         # 진입 수수료 0.5 + 펀딩 1000×0.1%


def test_same_spot_third_skipped():
    o = flat(80)
    sig = dict(LONG, level=100.0, targets=[], max_hold_min=2)
    tr, st = run(o, Stub("T", [10, 20, 30], sig))
    skips = [e for e in st.events if e["type"] == "skip"]
    assert len([e for e in st.events if e["type"] == "open"]) == 2 and skips and skips[0]["why"] == "같은 자리 세 번째"


def test_rr_filter():
    o = flat(40)
    sig = dict(LONG, rr_target=101.5)                   # (101.5−100)/(100−99)=1.5 < 3
    tr, st = run(o, Stub("T", [10], sig))
    assert not tr and st.events[0]["type"] == "skip" and st.events[0]["why"].startswith("손익비")


def _rand_bars(n, seed=3):
    random.seed(seed)
    c, out = 100.0, []
    for i in range(n):
        o = c
        c = max(1.0, c * (1 + random.gauss(0, 0.004) + (random.random() < 0.01) * random.choice([-0.03, 0.03])))
        h, l = max(o, c) * (1 + abs(random.gauss(0, 0.001))), min(o, c) * (1 - abs(random.gauss(0, 0.001)))
        v = random.lognormvariate(0, 0.6) * (8 if random.random() < 0.02 else 1)
        out.append(core.Bar(T0 + i * M, o, h, l, c, v))
    return out


def test_chunked_replay_equals_full_replay():
    """작업이 15분(또는 들쭉날쭉)마다 돌며 그동안 끝난 1분봉만 받아 재생해도 한 번에 재생한 것과 같아야 함."""
    from kiwoom_trading.strategies.crypto_bulljang.rules import RULES
    paused = {r.code: r.paused for r in RULES}
    for r in RULES:                       # 멈춘 기법도 켜서 재생 엔진 자체를 시험
        r.paused = False
    try:
        _chunked_vs_full()
    finally:
        for r in RULES:
            r.paused = paused[r.code]


def _chunked_vs_full():
    bars = _rand_bars(5200)
    full_st = core.State(last_t=T0 + 2000 * M)
    full = core.replay(core.Context(bars), full_st)
    st = core.State(last_t=T0 + 2000 * M)
    inc = []
    k = 2001
    random.seed(11)
    while k < len(bars):
        k = min(len(bars), k + random.choice([1, 7, 15, 15, 15, 60, 240]))
        inc += core.replay(core.Context(bars[:k]), st)
        st = core.State.from_json(json.loads(json.dumps(st.to_json())))     # 실행 사이 state.json 저장·읽기
    key = lambda t: (t["code"], t["entry_t"], t["exit_t"], round(t["net1"], 10), round(t["net2"], 10))
    assert [key(t) for t in inc] == [key(t) for t in full]
    assert len(full) >= 5, len(full)
    assert {k: (b.pos is None) for k, b in st.books.items()} == {k: (b.pos is None) for k, b in full_st.books.items()}


# ── 기법별 신호 (가짜 시간봉 값을 직접 넣어 조건을 만듦) ──────────────
N = 240 * 8
K = N - 1                                               # 1·3·5·15·60·240분봉이 모두 끝나는 1분봉


def ctx_flat():
    return core.Context(bars_from(flat(N)))


def test_rule_b1_vwma_touch_and_no_chase():
    ctx = ctx_flat()
    T = ctx.m1
    j = K
    for i in range(6):
        T.vwma100[j - i] = 100.0
    T.vwma100[j - 5] = 99.9
    for i in (1, 2, 3):
        T.c[j - i] = 100.2
    T.l[j], T.c[j] = 100.0, 100.2
    s = rules.B1().signal(ctx, K)
    assert s and s["side"] == 1 and abs(s["stop"] - 99.9) < 1e-9 and s["max_hold_min"] == 2
    T.c[j] = 100.5                                      # 선에서 0.5% 위 → 추격 금지
    assert rules.B1().signal(ctx, K) is None


def test_rule_b3_crash_rebound():
    ctx = ctx_flat()
    T = ctx.m1
    j = K
    T.c[j], T.c[j - 1], T.v[j] = 100.5, 99.5, 5.0
    T.l[j - 5] = 95.0
    T.h[j - 20] = 104.0
    s = rules.B3().signal(ctx, K)
    assert s and abs(s["stop"] - 95 * 0.995) < 1e-9 and s["targets"] == [("px", 104.0, 1.0, "급락 고점")]
    assert rules.B3().manage(ctx, K, core.Position("B3", 1, 0, T0 + (K - 1) * M, 100.4, 95, [], 30, [1, 1], [1, 1])) == "못 뚫고 비빔"


def test_rule_b4_l_shape():
    ctx = ctx_flat()
    T = ctx.tf[5]
    j = ctx.at(5, K)
    T.sma25[j], T.sma50[j], T.sma25[j - 1], T.sma50[j - 1], T.sma200[j] = 100.5, 100.4, 100.3, 100.4, 103.0
    T.c[j] = 101.0
    T.h[j - 40], T.v[j - 40] = 110.0, 100.0
    s = rules.B4().signal(ctx, K)
    assert s and abs(s["stop"] - 99.9) < 1e-9 and s["targets"][-1][1] == 103.0 and s["rr_target"] == 103.0


def test_rule_b5_pistol_pullback():
    ctx = ctx_flat()
    for m in (60, 240):
        T = ctx.tf[m]
        j = ctx.at(m, K)
        T.sma50[j], T.sma200[j] = 101.0, 100.0
    T = ctx.tf[15]
    j = ctx.at(15, K)
    T.sma200[j] = 99.0
    for i in range(1, 7):
        T.c[j - i] = 100.5
    T.l[j], T.c[j] = 100.05, 100.3
    s = rules.B5().signal(ctx, K)
    assert s and s["targets"] == rules.LADDER and abs(s["stop"] - 99.9) < 1e-9 and "15분봉" in s["note"]
    ctx.tf[240].sma50[ctx.at(240, K)] = 99.0           # 4시간봉 역배열 → 안 삼
    assert rules.B5().signal(ctx, K) is None


def test_rule_b6_rsi_bottom():
    ctx = ctx_flat()
    H = ctx.tf[60]
    j1 = ctx.at(60, K)
    H.rsi14[j1], H.rsi14[j1 - 1], H.rsi14[j1 - 2] = 40.0, 25.0, 40.0
    T = ctx.tf[5]
    j = ctx.at(5, K)
    T.sma50[j], T.sma50[j - 3], T.vwma100[j], T.sma200[j] = 100.0, 99.8, 101.0, 102.0
    T.l[j], T.c[j] = 100.0, 100.3
    s = rules.B6().signal(ctx, K)
    assert s and [x[1] for x in s["targets"]] == [101.0, 102.0] and s["rr_target"] == 102.0
    H.rsi14[j1 - 1] = 35.0
    assert rules.B6().signal(ctx, K) is None


def test_rule_b10_volume_burst():
    ctx = ctx_flat()
    T = ctx.tf[5]
    j = ctx.at(5, K)
    T.sma25[j], T.sma25[j - 3] = 101.0, 102.0
    T.o[j], T.h[j], T.l[j], T.c[j], T.v[j] = 100.0, 100.0, 98.0, 99.0, 100.0
    ctx.tf[15].sma25[ctx.at(15, K)] = 104.0
    s = rules.B10().signal(ctx, K)
    assert s and s["targets"][0][1] == 104.0 and abs(s["stop"] - 98 * 0.999) < 1e-9


def test_rule_b11_capitulation_retest():
    ctx = ctx_flat()
    T = ctx.tf[5]
    j = ctx.at(5, K)
    T.c[j - 10], T.v[j - 10] = 98.0, 100.0
    T.c[j - 3] = 100.5
    for i in (1, 2):
        T.l[j - i], T.c[j - i] = 100.5, 100.8
    T.l[j], T.c[j] = 100.1, 100.4
    s = rules.B11().signal(ctx, K)
    assert s and s["level"] == 100.0 and abs(s["stop"] - 100.1 * 0.997) < 1e-9


def _box(ctx):
    H = ctx.tf[60]
    j1 = ctx.at(60, K)
    H.c[j1 - 5] = 106.0                                  # 몸통 박스 100~106
    return ctx.tf[5], ctx.at(5, K)


def test_rule_b12_box_long_and_short():
    ctx = ctx_flat()
    T, j = _box(ctx)
    T.l[j], T.o[j], T.c[j] = 100.5, 100.6, 100.8
    T.l[j - 5], T.h[j - 5], T.v[j - 5] = 100.3, 100.9, 100.0
    T.c[j - 3] = 101.0
    s = rules.B12().signal(ctx, K)
    assert s and s["side"] == 1 and [x[1] for x in s["targets"]] == [103.0, 106.0] and abs(s["stop"] - 99.8) < 1e-9

    ctx = ctx_flat()
    T, j = _box(ctx)
    T.h[j], T.o[j], T.c[j] = 105.5, 105.3, 105.0
    T.h[j - 5], T.l[j - 5], T.v[j - 5] = 105.6, 105.0, 100.0
    T.c[j - 3] = 104.9
    s = rules.B12().signal(ctx, K)
    assert s and s["side"] == -1 and [x[1] for x in s["targets"]] == [103.0, 100.0] and abs(s["stop"] - 105.6 * 1.002) < 1e-9


def test_rule_s1_hourly_vwma_short():
    ctx = ctx_flat()
    H = ctx.tf[60]
    j1 = ctx.at(60, K)
    H.vwma100[j1 - 3] = 101.0                           # 1시간봉 32개라 VWMA100 은 직접 넣음
    for i in range(3):
        H.c[j1 - i], H.vwma100[j1 - i] = 99.0, 100.0
    T = ctx.tf[5]
    j = ctx.at(5, K)
    T.h[j], T.o[j], T.c[j] = 99.95, 99.8, 99.5
    s = rules.S1().signal(ctx, K)
    assert s and s["side"] == -1 and abs(s["stop"] - 100.2) < 1e-9


def test_rule_x1_double_break():
    ctx = ctx_flat()
    T = ctx.tf[5]
    j = ctx.at(5, K)
    T.sma50[j], T.vwma100[j], T.sma50[j - 1], T.vwma100[j - 1] = 100.2, 100.4, 100.2, 100.4
    T.c[j], T.c[j - 1] = 100.6, 100.3
    s = rules.X1().signal(ctx, K)
    assert s and s["targets"] == [("R", 3, 0.5, "3R")] and abs(s["stop"] - 99.9) < 1e-9


def test_tangled_blocks_ma_rules():
    ctx = ctx_flat()                                     # 평평 → 5분봉 이평선 모두 100 → 꼬임
    assert ctx.tangled(K)
    bk = core.Book("B1")
    why = core._filter(ctx, K, rules.B1(), {"side": 1, "stop": 99.0, "level": 100.0}, bk)
    assert why.startswith("이평선 꼬임")
    assert core._filter(ctx, K, rules.B12(), {"side": 1, "stop": 99.0, "level": 100.0}, bk) == ""


def test_crypto_align_no_new_entries_but_closes_position():
    from kiwoom_trading.strategies.crypto_align import core as ca
    closes = [100 - i * 0.1 for i in range(130)] + [87 + i * 0.4 for i in range(120)] + [140.0] * 200
    b = [ca.Bar(T0 + i * ca.BAR_MS, (closes[i - 1] if i else c), max(closes[i - 1] if i else c, c) + 0.01,
                min(closes[i - 1] if i else c, c) - 0.01, c, 1.0) for i, c in enumerate(closes)]
    assert ca.replay(b, ca.State()), "새 진입 켜면 매매 있음"
    assert ca.replay(b, ca.State(), new_entries=False) == []
    st = ca.State(pos=ca.Position(b[300].t, 140.0, 135.8, b[299].t, 1, 1), last_t=b[300].t, pending={"signal_t": 1})
    tr = ca.replay(b, st, new_entries=False)
    assert len(tr) == 1 and tr[0]["reason"] == "다음 날 09:00" and st.pos is None and st.pending is None


def test_paused_rule_no_new_entries_but_closes_position():
    """멈춘 기법(paused)은 새 진입 안 함, 들고 있던 포지션은 규칙대로 청산 (2026-11-30 M3 만)."""
    o = flat(30)
    o[15] = (100.5, 103.5, 100.4, 103.2)
    r = Stub("T", [10], LONG)
    r.paused = True
    tr, st = run(o, r)
    assert tr == [] and st.books["T"].pos is None
    r2 = Stub("T", [10], LONG)
    ctx = core.Context(bars_from(o))
    st = core.State(last_t=-1)
    core.replay(ctx, st, rules=[r2], end_k=12)           # 11번 봉 시가에 진입
    assert st.books["T"].pos is not None
    r2.paused = True
    tr = core.replay(ctx, st, rules=[r2])
    assert len(tr) == 1 and tr[0]["reason"] == "익절 목표"
    from kiwoom_trading.strategies.crypto_bulljang.rules import RULES
    assert [x.code for x in RULES if not x.paused] == ["M3", "V1", "V2", "B16", "M3H", "V1H", "B12S", "N1"]   # 12-05 V1·V2, 12-06 PR #265 후보 3개, 12-08 N1
    assert rules.SOXL_ACTIVE == {"N1"}                                                                     # 12-08 SOXL 장부 새 진입은 N1 만
    from kiwoom_trading.strategies.okx_bulljang.live import okx_rules
    assert [x.code for x in okx_rules() if not x.paused] == ["M3", "V1", "V2"]                       # OKX 모의는 그대로


# ── 12-06 PR #265 규칙 후보 3개 ────────────────────────────────────
def _b16_ctx(peers=True):
    bars = bars_from(flat(N))
    ctx = core.Context(bars, peers={"NVDAUSDT": bars_from(flat(N)), "AMDUSDT": bars_from(flat(N))} if peers else None)
    T = ctx.tf[15]
    j = ctx.at(15, K)
    for x in range(j - 30, j + 1):
        T.vwma100[x] = 100.0
    for x in range(j - 30, j - 5):                       # 선 위를 타고 오름
        T.c[x], T.h[x] = 101.0, 101.2
    for x in range(j - 5, j):                            # j-5 에 이탈, 그 뒤 선 아래 (닿지 않음)
        T.c[x], T.h[x] = 99.0, 99.5
    T.h[j], T.c[j] = 99.95, 99.4                          # 되돌림이 선 −0.1% 안까지 닿고 다시 아래 마감
    if peers:
        for sym in ("NVDAUSDT", "AMDUSDT"):
            P, jp = ctx.peer(sym, K)
            P.vwma100[jp], P.c[jp] = 100.0, 99.0
    return ctx, T, j


def test_rule_b16_vwma_retest_short():
    ctx, T, j = _b16_ctx()
    s = rules.B16().signal(ctx, K)
    assert s and s["side"] == -1 and abs(s["stop"] - 100.0 * 1.003) < 1e-9 and s["targets"] == [("R", 2, 0.5, "2R")]
    assert "NVDA·AMD" in s["note"]
    P, jp = ctx.peer("AMDUSDT", K)
    P.c[jp] = 101.0                                       # AMD 가 선 위 → 상쇄 → 안 함
    assert rules.B16().signal(ctx, K) is None
    ctx, T, j = _b16_ctx()
    T.h[j - 2] = 99.95                                    # 이미 한 번 되돌림 → 첫 되돌림 아님
    assert rules.B16().signal(ctx, K) is None
    ctx, T, j = _b16_ctx()
    T.c[j - 12] = 99.0                                    # 이탈 전 8봉 중 선 아래 봉 → '타고 오름' 아님
    assert rules.B16().signal(ctx, K) is None
    ctx, T, j = _b16_ctx(peers=False)                     # 함께 보는 종목 없이 (OKX 등) → 거르기 안 씀
    assert rules.B16().signal(ctx, K)
    ctx = core.Context(bars_from(flat(N)), peers={})      # 받기 실패 → 확인 못 하면 안 함
    assert rules.B16._peers_weak(ctx, K) is None


def test_rule_b16_exit_and_peer_lookup():
    ctx, T, j = _b16_ctx()
    pos = core.Position("B16", -1, 0, T0, 99.4, 100.3, [], 1440, [1, 1], [1, 1])
    assert rules.B16().manage(ctx, K, pos) == ""
    for sym in ("NVDAUSDT", "AMDUSDT"):
        P, jp = ctx.peer(sym, K)
        P.c[jp] = 101.0
    assert rules.B16().manage(ctx, K, pos) == "NVDA·AMD 둘 다 VWMA100 위로"
    T.c[j] = 100.5
    assert rules.B16().manage(ctx, K, pos) == "15분봉 VWMA100 위로 마감"
    # 함께 보는 종목 15분봉은 1분봉 k 마감 시점에 이미 끝난 봉만, 1시간 넘게 묵으면 없는 것
    bars = bars_from(flat(120))
    ctx = core.Context(bars, peers={"NVDAUSDT": bars_from(flat(40))})
    P, jp = ctx.peer("NVDAUSDT", 29)
    assert P.end[jp] == T0 + 30 * M and jp == 1
    assert ctx.peer("NVDAUSDT", 28)[1] == 0
    assert ctx.peer("NVDAUSDT", 104) is not None          # 마지막 15분봉 끝 45분 → 105분 시점까진 씀
    assert ctx.peer("NVDAUSDT", 105) is None              # 1시간 넘게 묵음


def test_rule_m3h_v1h_h4_hold_stop():
    ctx = ctx_flat()
    H = ctx.tf[240]
    j4 = ctx.at(240, K)
    H.sma50[j4], H.sma50[j4 - 1], H.c[j4] = 100.5, 100.6, 100.0
    p = core.Position("M3H", 1, 0, T0, 100.0, 99.0, [], 9999, [1, 1], [1, 1])
    T = ctx.tf[15]
    j = ctx.at(15, K)
    T.sma50[j] = 99.0                                    # 15분봉 SMA50 위 → M3 원래 청산 아님
    assert rules.M3().manage(ctx, K, p) == ""
    assert rules.M3H().manage(ctx, K, p) == "4시간봉 SMA50 이탈·꺾임"
    assert rules.V1H().manage(ctx, K, p) == "4시간봉 SMA50 이탈·꺾임"
    assert rules.V1().manage(ctx, K, p) == ""
    H.sma50[j4 - 1] = 100.4                              # 50선이 아직 오름 → 안 던짐
    assert rules.M3H().manage(ctx, K, p) == "" and rules.V1H().manage(ctx, K, p) == ""
    assert rules.M3H().manage(ctx, K - 15, p) == ""      # 4시간봉 마감 아닌 1분봉은 판정 안 함
    T.c[j] = 98.0                                        # 원래 청산(15분봉 SMA50 이탈)은 그대로
    assert rules.M3H().manage(ctx, K, p) == "15분봉 SMA50 이탈"
    # 진입은 원래 기법과 같음
    assert rules.M3H().signal(ctx, K) == rules.M3().signal(ctx, K)


def test_rule_b12s_box_top_break_short():
    ctx = ctx_flat()
    H = ctx.tf[60]
    H.c[ctx.at(60, K) - 5] = 106.0                       # 몸통 박스 100~106, 상단 끝단 104.8~
    T = ctx.tf[15]
    j = ctx.at(15, K)
    for x in range(j - 6, j):
        T.l[x], T.c[x] = 104.5, 104.8
    T.h[j - 3] = 105.6                                   # 상단 끝단 터치
    T.l[j], T.c[j] = 103.8, 104.0                         # 직전 4봉 저점 104.5 아래 마감 (첫 이탈)
    s = rules.B12S().signal(ctx, K)
    assert s and s["side"] == -1 and abs(s["stop"] - 105.6 * 1.002) < 1e-9
    assert [x[1] for x in s["targets"]] == [103.0, 100.0] and s["rr_target"] == 100.0
    T.c[j] = 104.6                                       # 안 깨짐 (터치만) → 숏 안 함
    assert rules.B12S().signal(ctx, K) is None
    T.c[j] = 102.5                                       # 가운데 아래 → 늦음
    assert rules.B12S().signal(ctx, K) is None
    T.c[j], T.c[j - 1] = 104.0, 104.0                    # 직전 봉이 이미 깨짐 → 첫 이탈 아님
    T.l[j - 1] = 104.0
    assert rules.B12S().signal(ctx, K) is None
    T.c[j - 1], T.l[j - 1] = 104.8, 104.5
    T.h[j - 3] = 104.0                                   # 터치 없음
    assert rules.B12S().signal(ctx, K) is None


# ── 12-08 📰 N1 뉴스 급등 숏 (SOXL 장부만 새 진입) ─────────────────────
def _m15(rows):
    """15분봉 (종가, 1분봉당 거래량) 목록 → 1분봉 (15분 안은 같은 값, 15분봉 종가 = 그 값)."""
    out = []
    for i, (c, v) in enumerate(rows):
        for m in range(15):
            out.append(core.Bar(T0 + (i * 15 + m) * M, c, c, c, c, v))
    return out


NS = 110                                                 # 급등봉 번호 (직전 96봉 평균 준비 뒤)


def _spike_rows(ret=0.035, vol=10.0, after=101.0):
    rows = [(100.0, 1.0)] * NS + [(100.0 * (1 + ret), vol)]
    rows += [(100.0 * (1 + ret), 1.0)] * 3               # 급등 뒤 3봉 (+1·+2·+3 진입 봉)
    rows += [(after, 1.0)] * 8                            # 그 뒤 내림
    return rows


def _k_close15(j):
    return (j + 1) * 15 - 1                              # 15분봉 j 를 끝내는 1분봉 번호


def test_n1_spike_detection():
    ctx = core.Context(_m15(_spike_rows()))
    assert rules.news_spike(ctx, NS) and not rules.news_spike(ctx, NS - 1) and not rules.news_spike(ctx, NS + 1)
    assert not rules.news_spike(core.Context(_m15(_spike_rows(ret=0.029))), NS)        # +2.9% → 아님
    assert not rules.news_spike(core.Context(_m15(_spike_rows(vol=4.5))), NS)          # 거래대금 4.7배 → 아님
    rows = _spike_rows()
    rows[NS + 2] = (rows[NS][0] * 1.04, 10.0)            # 2봉 뒤 또 급등 → 이어진 급등이라 처음 것만
    ctx = core.Context(_m15(rows))
    assert rules.news_spike(ctx, NS) and not rules.news_spike(ctx, NS + 2)
    # 신호는 급등봉 +2 가 끝나는 1분봉에서만
    ctx = core.Context(_m15(_spike_rows()))
    r = rules.N1()
    assert r.signal(ctx, _k_close15(NS + 1)) is None and r.signal(ctx, _k_close15(NS + 2) - 1) is None
    s = r.signal(ctx, _k_close15(NS + 2))
    assert s and s["side"] == -1 and s["max_hold_min"] == 60 and s["size"] == 1.0 and s["targets"] == []
    assert abs(s["stop"] - 100.0 * 1.035 * 1.3) < 1e-9 and r.signal(ctx, _k_close15(NS + 3)) is None
    assert r.label == "📰 N1 뉴스 급등 숏"


def test_n1_entry_third_bar_open_and_hold_4_bars():
    ctx = core.Context(_m15(_spike_rows()))
    st = core.State(last_t=-1)
    tr = core.replay(ctx, st, rules=[rules.N1()], allow={"N1"})
    assert len(tr) == 1
    t = tr[0]
    assert t["code"] == "N1" and t["side"] == -1
    assert t["signal_t"] == T0 + _k_close15(NS + 2) * M                     # 급등봉 +2 마감에 판정
    px = 100.0 * 1.035
    assert t["entry_t"] == T0 + (NS + 3) * 15 * M and abs(t["entry"] - px) < 1e-9   # 급등봉 +3 시가에 숏
    assert t["exit_t"] == T0 + (NS + 7) * 15 * M and t["exit"] == 101.0     # 4봉(1시간) 뒤 다음 봉 시가 청산
    assert t["reason"] == "시간 끝 (1시간)"
    assert abs(t["frac1"] - 1.0) < 1e-9 and abs(t["frac2"] - 1.0) < 1e-9  # 손절 없음 → 잔고 1배 명목 (2배 장부도 1배)
    gross = (px - 101.0) / px
    fee = core.FEE_SIDE * (1 + 101.0 / px)
    assert abs(t["net1"] - (gross - fee)) < 1e-9
    # 이어진 급등(2봉 뒤 또 급등)도 매매 한 번
    rows = _spike_rows()
    rows[NS + 2] = (rows[NS][0] * 1.04, 10.0)
    tr = core.replay(core.Context(_m15(rows)), core.State(last_t=-1), rules=[rules.N1()], allow={"N1"})
    assert len(tr) == 1 and tr[0]["entry_t"] == T0 + (NS + 3) * 15 * M


def test_n1_no_trade_without_spike_volume():
    tr = core.replay(core.Context(_m15(_spike_rows(vol=4.5))), core.State(last_t=-1), rules=[rules.N1()], allow={"N1"})
    assert tr == []


def test_soxl_only_n1_opens_new_entries():
    """SOXL 장부: 새 진입은 N1 만 (rules.SOXL_ACTIVE). 다른 기법은 새로 안 듦, 들고 있던 포지션·대기 신호는 규칙대로."""
    from kiwoom_trading.strategies.crypto_bulljang.rules import RULES, SOXL_ACTIVE
    assert SOXL_ACTIVE == {"N1"}
    paused = {r.code: r.paused for r in RULES}
    for r in RULES:                                       # 멈춘 기법까지 다 켜도 allow 로 막혀야 함
        r.paused = False
    try:
        st = core.State(last_t=T0 + 2000 * M)
        core.replay(core.Context(_rand_bars(5200)), st, allow=SOXL_ACTIVE)
        opened = {e["code"] for e in st.events if e["type"] in ("open", "signal")}
        assert opened <= {"N1"}, opened
    finally:
        for r in RULES:
            r.paused = paused[r.code]
    # 진입해 있던 다른 기법은 allow 밖이어도 규칙대로 청산
    o = flat(30)
    o[15] = (100.5, 103.5, 100.4, 103.2)
    r2 = Stub("T", [10], LONG)
    ctx = core.Context(bars_from(o))
    st = core.State(last_t=-1)
    core.replay(ctx, st, rules=[r2], end_k=12)
    assert st.books["T"].pos is not None
    tr = core.replay(ctx, st, rules=[r2], allow={"N1"})
    assert len(tr) == 1 and tr[0]["reason"] == "익절 목표"
    # 대기 신호(다음 1분봉 진입 전)는 버림
    r3 = Stub("T", [10], LONG)
    st = core.State(last_t=-1)
    core.replay(ctx, st, rules=[r3], end_k=11)          # 10번 봉 마감 신호 → 대기
    assert st.books["T"].pending is not None
    tr = core.replay(ctx, st, rules=[r3], allow={"N1"})
    assert tr == [] and st.books["T"].pos is None and st.books["T"].pending is None


def test_n1_not_on_okx():
    """OKX 모의는 그대로 M3·V1·V2 — N1 은 안 붙고, SOXL 스위치(SOXL_ACTIVE)는 OKX 에 안 걸림."""
    from kiwoom_trading.strategies.okx_bulljang.live import okx_rules
    codes = [x.code for x in okx_rules()]
    assert "N1" not in codes
    assert [x.code for x in okx_rules() if not x.paused] == ["M3", "V1", "V2"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("통과", name)
