"""🔥 M3 Freqtrade OKX 모의 봇 — 실행기 점검(모의 키·50101·포지션 모드)·스위치·비교 맞대기 시험 (네트워크·키 없음).

    python -m tests.test_freqtrade_okx_demo        # pytest 없이
"""
import importlib.util
import os
import sqlite3
import tempfile

from kiwoom_trading.execution import okx_demo
from kiwoom_trading.strategies.okx_bulljang import freqtrade_compare as fc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("ft_okx_run", os.path.join(ROOT, "freqtrade_strategies", "okx_demo", "run.py"))
run = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run)

KEYS = ("demo-key", "demo-secret", "demo-pass")
T0 = 1_796_570_940_000 // 900_000 * 900_000 + 14 * 60_000          # 15분봉 마감 1분봉


def _raises(exc, fn, *a, **kw):
    try:
        fn(*a, **kw)
    except exc as e:
        return e
    raise AssertionError(f"{exc.__name__} 안 남")


# ── 실행기 점검 ───────────────────────────────────────────────────
class Http:
    def __init__(self, no_header_code="50101", pos_mode="long_short_mode", header_code="0"):
        self.calls, self.nh, self.pm, self.hc = [], no_header_code, pos_mode, header_code

    def __call__(self, method, url, headers, body, timeout=15):
        sim = headers.get(okx_demo.SIM_HEADER) == okx_demo.SIM_VALUE
        self.calls.append((method, url, sim))
        if not sim:
            return {"code": self.nh, "msg": "env mismatch", "data": []}
        return {"code": self.hc, "msg": "", "data": [{"acctLv": "2", "posMode": self.pm}]}


def test_precheck_passes_only_for_demo_keys():
    h = Http()
    cfg = run.precheck(KEYS, h)
    assert cfg["posMode"] == "long_short_mode"
    assert [c[2] for c in h.calls] == [True, False] and all(c[0] == "GET" for c in h.calls)   # 읽기만, 주문 없음
    e = _raises(run.NotDemo, run.precheck, KEYS, Http(no_header_code="0"))                    # 헤더 없이도 통과 = 실전 키
    assert "50101" in str(e)
    _raises(run.NotDemo, run.precheck, KEYS, Http(header_code="50101"))                       # 모의 헤더 거절 = 실전 키
    e = _raises(run.NotDemo, run.precheck, KEYS, Http(pos_mode="net_mode"))                   # 모드는 안 바꾸고 멈춤
    assert "바꾸지 않고" in str(e)


def test_switch_and_inst_list():
    assert run.is_on({"FREQTRADE_OKX_ON": "1"}, "ETH-USDT-SWAP") and run.is_on({"FREQTRADE_OKX_ON": "1"}, "MU-USDT-SWAP")
    assert not run.is_on({"FREQTRADE_OKX_ON": "0"}, "ETH-USDT-SWAP") and not run.is_on({}, "ETH-USDT-SWAP")
    env = {"FREQTRADE_OKX_ON": "1", "FREQTRADE_OKX_INST": "eth-usdt-swap, BTC-USDT-SWAP"}
    assert run.wanted(env) == ["ETH-USDT-SWAP"] and not run.is_on(env, "MU-USDT-SWAP")      # BTC 는 목록에 있어도 안 받음
    assert "BTC-USDT-SWAP" not in run.INSTS


def test_demo_keys_only_demo_names():
    _raises(run.NotDemo, run.demo_keys, {"OKX_API_KEY": "x", "OKX_SECRET": "y", "OKX_PASSPHRASE": "z"})
    assert run.demo_keys(dict(zip(okx_demo.KEY_ENV, KEYS))) == KEYS


def test_configs_have_no_keys_and_are_demo_isolated():
    import json
    d = os.path.join(ROOT, "freqtrade_strategies", "okx_demo")
    c = json.load(open(os.path.join(d, "config.okx_demo.json"), encoding="utf-8"))
    ex = c["exchange"]
    assert ex["key"] == ex["secret"] == ex["password"] == "" and c["dry_run"] is False
    assert c["margin_mode"] == "isolated" and c["available_capital"] == 1000 and c["bulljang"]["book_leverage"] == 1
    for k in ("ccxt_config", "ccxt_async_config"):
        assert ex[k]["headers"]["x-simulated-trading"] == "1" and ex[k]["options"]["sandboxMode"] is True
    assert c["order_types"]["stoploss_on_exchange"] is True and c["telegram"]["enabled"] is False
    assert c["api_server"]["listen_ip_address"] == "127.0.0.1" and c["api_server"]["password"] == ""
    pairs = [json.load(open(os.path.join(d, f), encoding="utf-8"))["exchange"]["pair_whitelist"] for f in ("config.eth.json", "config.mu.json")]
    assert pairs == [["ETH/USDT:USDT"], ["MU/USDT:USDT"]]
    for f in os.listdir(d):                                          # Windows cp949 로 읽어도 되게 설정은 영문·숫자만
        if f.endswith(".json"):
            open(os.path.join(d, f), encoding="ascii").read()


def test_position_filter_keeps_isolated_only():
    """Freqtrade 가 종목 이름 하나로 묶어 읽는 포지션·펀딩에서 기존 봇 교차 포지션을 뺌."""
    pos = [{"symbol": "MU/USDT:USDT", "marginMode": "cross", "contracts": 1.0},
           {"symbol": "MU/USDT:USDT", "marginMode": "isolated", "contracts": 1.35}]
    assert run.isolated_only(pos) == [pos[1]]
    fund = [{"amount": -0.1, "info": {"mgnMode": "cross"}}, {"amount": -0.2, "info": {"mgnMode": "isolated"}}]
    assert run.isolated_funding(fund) == [fund[1]]


# ── 맞대기 ────────────────────────────────────────────────────────
def _t(sig, entry, exit_=None, reason="", src="ref", stop=None, open_=False, pnl=None):
    return {"src": src, "open": open_, "signal_t": sig, "entry_t": sig + 60_000, "entry": entry, "exit_t": sig + 3_600_000,
            "exit": exit_, "stop": stop, "reason": fc.ref_reason(reason) if src == "ref" else fc.ft_reason(reason),
            "raw_reason": reason, "pnl": pnl, "net": None}


def test_match_pairs_missed_extra():
    ref = [_t(T0, 100.0, 101, "15분봉 SMA50 이탈"), _t(T0 + 86_400_000, 110.0, 108, "손절")]
    ft = [_t(T0 + 15 * 60_000, 100.05, 101, "15분봉 SMA50 이탈", "ft"), _t(T0 + 3 * 86_400_000, 120.0, src="ft", open_=True)]
    p = fc.match(ref, ft)
    assert [(r is not None, f is not None) for r, f in p] == [(True, True), (True, False), (False, True)]
    assert p[0][1]["entry"] == 100.05
    c = fc.causes("ETH-USDT-SWAP", *p[0])
    assert any("15분 밀림" in x for x in c) and any("다음 1분봉 시가" in x for x in c)
    assert any("heartbeat" in x for x in fc.causes("ETH-USDT-SWAP", p[1][0], None, lambda t: False))
    assert any("20분" in x for x in fc.causes("MU-USDT-SWAP", None, p[2][1]))


def test_reason_mapping():
    assert fc.ft_reason("stoploss_on_exchange") == fc.ref_reason("손절 · 2배 강제청산") == "손절"
    assert fc.ft_reason("시간 끝 (336시간)") == fc.ref_reason("시간 끝 (336시간)") == "시간 끝"
    r, f = _t(T0, 100, 98, "거래소 손절 (모의)"), _t(T0, 100, 98, "stoploss_on_exchange", "ft")
    assert not any("사유가 다름" in x for x in fc.causes("MU-USDT-SWAP", r, f))
    f2 = _t(T0, 100, 101, "15분봉 SMA50 이탈", "ft")
    assert any("사유가 다름" in x for x in fc.causes("MU-USDT-SWAP", r, f2))


def test_load_ft_from_sqlite_and_build():
    with tempfile.TemporaryDirectory() as d:
        db = os.path.join(d, "t.sqlite")
        con = sqlite3.connect(db)
        con.execute("create table trades (id integer, is_open integer, open_date text, close_date text, open_rate real, "
                    "close_rate real, amount real, stake_amount real, leverage real, exit_reason text, close_profit_abs real, "
                    "funding_fees real, fee_open_cost real, fee_close_cost real, initial_stop_loss real, enter_tag text)")
        con.execute("insert into trades values (1,0,'2026-12-07 01:00:03.123000','2026-12-07 03:00:01',2000,2020,0.5,1000,1,"
                    "'15분봉 SMA50 이탈',9.0,-0.1,0.5,0.5,1980,'M3')")
        con.execute("insert into trades values (2,1,'2026-12-08 01:15:02',NULL,2100,NULL,0.5,1000,1,NULL,NULL,0,0.5,0,2080,'M3')")
        con.commit()
        con.close()
        ft = fc.load_ft("ETH-USDT-SWAP", db)
        assert len(ft) == 2 and ft[0]["reason"] == "15분봉 SMA50 이탈" and ft[1]["open"] and ft[1]["pnl"] is None
        assert fc.kst(ft[0]["signal_t"], "%H:%M") == "09:59" and abs(ft[0]["net"] - 0.009) < 1e-12
        ref = [_t(ft[0]["signal_t"], 2000.4, 2019.0, "15분봉 SMA50 이탈", stop=1980.0, pnl=9.5)]
        lines, st = fc.section("ETH-USDT-SWAP", ref, ft, [ft[0]["signal_t"]], ft[0]["signal_t"] + 60_000)
        text = "\n".join(lines)
        assert st == {"pairs": 2, "both": 1, "missed": 0, "extra": 1} and "🔥 M3 15분 골든크로스" in text
        assert "-0.020%" in text and "보유 중" in text


def test_compare_module_never_orders():
    import inspect
    src = inspect.getsource(fc)
    assert "OkxDemoClient" not in src and "place_order" not in src


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("통과", name)
