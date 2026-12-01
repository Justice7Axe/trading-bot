"""SOXL 후보 2개를 가상 매매 1분봉 엔진(core.replay)으로 다시 잼 — 2% 위험 수량·1배/2배·3연속 손실 중단·펀딩 그대로."""
import sys, time
from collections import defaultdict
import numpy as np
from kiwoom_trading.strategies.crypto_bulljang import core
from kiwoom_trading.strategies.crypto_bulljang.core import Context
from kiwoom_trading.strategies.crypto_bulljang.rules import Rule, _ok, LADDER
from kiwoom_trading.research.bulljang_notion.bt import load_all, stats
from kiwoom_trading.research.edge_search.ma_long import CUT


class Base(Rule):
    exit_line = "sma50"
    tg = []

    def entry(self, T, j):
        return False

    def signal(self, ctx, k):
        if not ctx.closes(15, k):
            return None
        T = ctx.tf[15]
        j = ctx.at(15, k)
        if j < 230 or not self.entry(T, j):
            return None
        stop = min(T.l[j - 9:j + 1]) * 0.999
        return {"side": 1, "stop": stop, "targets": self.tg, "rr_target": None, "level": T.c[j],
                "max_hold_min": 14 * 24 * 60, "note": self.name}

    def manage(self, ctx, k, p):
        if self.exit_line and ctx.closes(15, k):
            T = ctx.tf[15]
            j = ctx.at(15, k)
            x = getattr(T, self.exit_line)[j]
            if T.t[j] >= p.entry_t - 14 * 60_000 and _ok(x) and T.c[j] < x:
                return f"15분봉 {self.exit_line} 이탈"
        return ""


def align(T, j):
    a = lambda i: _ok(T.sma25[i], T.sma50[i], T.sma200[i], T.vwma100[i]) and T.sma25[i] > T.sma50[i] > T.sma200[i] and T.c[i] > T.vwma100[i]
    return a(j) and not a(j - 1)


def gc_up(T, j):
    if not _ok(T.sma25[j], T.sma50[j], T.sma25[j - 1], T.sma50[j - 1], T.sma200[j], T.sma200[j - 20]):
        return False
    return T.sma25[j] > T.sma50[j] and T.sma25[j - 1] <= T.sma50[j - 1] and T.c[j] > T.sma200[j] and T.sma200[j] > T.sma200[j - 20]


def mk(code, name, fn, exit_line, tg):
    return type(code, (Base,), {"code": code, "name": name, "entry": staticmethod(fn), "exit_line": exit_line, "tg": tg})()


RULES = [mk("M1", "15분 정배열 첫 봉·SMA50 이탈", align, "sma50", []),
         mk("M2", "15분 정배열 첫 봉·1~4R", align, None, LADDER),
         mk("M3", "15분 25·50 GC 200선 위·SMA50 이탈", gc_up, "sma50", []),
         mk("M4", "15분 25·50 GC 200선 위·1~4R", gc_up, None, LADDER)]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    from kiwoom_trading.strategies.crypto_align.core import load_funding
    bars = load_all()
    ctx = Context(bars)
    st = core.State()
    trades = core.replay(ctx, st, load_funding(core.SYMBOL), rules=RULES)
    by = defaultdict(list)
    for t in trades:
        by[t["code"]].append(t)
    for r in RULES:
        trs = by[r.code]
        s = stats(trs)
        if not s["n"]:
            print(r.code, "0건"); continue
        a = [t for t in trs if t["entry_t"] < CUT]; b = [t for t in trs if t["entry_t"] >= CUT]
        mon = defaultdict(float)
        for t in trs:
            mon[time.strftime("%m", time.gmtime(t["entry_t"] / 1000))] += t["net1"] * 100
        print(f"■ {r.code} {r.name}: {s['n']}건 승률 {s['win'] * 100:.0f}% 건당 {s['avg_net'] * 100:+.2f}% 1배 1000→{s['final1']:.0f} 2배 1000→{s['final2']:.0f} "
              f"낙폭 {s['mdd'] * 100:.0f}% 강청 {s['liq']} | 앞 {len(a)}건 {sum(t['net1'] for t in a) * 100:+.1f}% 뒤 {len(b)}건 {sum(t['net1'] for t in b) * 100:+.1f}%")
        print("   달별 1배 합(%): " + " ".join(f"{m}월 {v:+.1f}" for m, v in sorted(mon.items())))


if __name__ == "__main__":
    main()
