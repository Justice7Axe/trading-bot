"""🔥 불장단타왕 OKX 모의거래 — 서명·모의 헤더 강제·주문 본문·수량·할 일·장부 시험 (네트워크·키 없음, 가짜 클라이언트).

    python -m tests.test_okx_demo        # pytest 없이
"""
import base64
import hashlib
import hmac
import inspect
import json
import os
import tempfile

from kiwoom_trading.execution import okx_demo
from kiwoom_trading.strategies.crypto_bulljang import core
from kiwoom_trading.strategies.okx_bulljang import live

KEYS = ("demo-key", "demo-secret", "demo-pass")
BTC = {"ctVal": 0.01, "lotSz": 0.01, "minSz": 0.01, "tickSz": 0.1, "ctValCcy": "BTC"}


class Capture:
    """okx_demo._http 를 바꿔 끼워 나가는 요청을 기록."""

    def __init__(self, reply=None):
        self.calls, self.reply = [], reply or {"code": "0", "data": [{"sCode": "0", "ordId": "1"}]}

    def __enter__(self):
        self._old = okx_demo._http
        okx_demo._http = self
        return self

    def __exit__(self, *a):
        okx_demo._http = self._old

    def __call__(self, method, url, headers, body, timeout=15):
        self.calls.append((method, url, dict(headers), body))
        return self.reply


def _raises(exc, fn, *a, **kw):
    try:
        fn(*a, **kw)
    except exc as e:
        return e
    raise AssertionError(f"{exc.__name__} 안 남")


# ── 서명 ──────────────────────────────────────────────────────────
def test_sign_matches_okx_formula():
    ts, path, body = "2020-12-08T09:08:57.715Z", "/api/v5/account/balance?ccy=BTC", ""
    exp = base64.b64encode(hmac.new(b"22582BD0CFF14C41EDBF1AB98506286D", (ts + "GET" + path).encode(), hashlib.sha256).digest()).decode()
    assert okx_demo.sign("22582BD0CFF14C41EDBF1AB98506286D", ts, "get", path, body) == exp


def test_iso_timestamp_format():
    assert okx_demo.iso_ts(1607418537.715) == "2020-12-08T09:08:57.715Z"


def test_request_signature_covers_query_and_body():
    c = okx_demo.OkxDemoClient(KEYS)
    with Capture() as cap:
        c.request("GET", "/api/v5/account/balance", {"ccy": "USDT"})
        c.request("POST", "/api/v5/trade/order", body={"instId": "BTC-USDT-SWAP", "sz": "1"})
    (m1, u1, h1, b1), (m2, u2, h2, b2) = cap.calls
    assert u1 == "https://www.okx.com/api/v5/account/balance?ccy=USDT" and b1 is None
    assert h1["OK-ACCESS-SIGN"] == okx_demo.sign("demo-secret", h1["OK-ACCESS-TIMESTAMP"], "GET", "/api/v5/account/balance?ccy=USDT")
    assert b2 == '{"instId":"BTC-USDT-SWAP","sz":"1"}'
    assert h2["OK-ACCESS-SIGN"] == okx_demo.sign("demo-secret", h2["OK-ACCESS-TIMESTAMP"], "POST", "/api/v5/trade/order", b2)
    assert h2["OK-ACCESS-KEY"] == "demo-key" and h2["OK-ACCESS-PASSPHRASE"] == "demo-pass"


# ── 모의 헤더 강제 ────────────────────────────────────────────────
def test_every_private_call_has_simulated_header():
    c = okx_demo.OkxDemoClient(KEYS)
    with Capture() as cap:
        c.account_config()
        c.balance()
        c.positions("BTC-USDT-SWAP")
        c.set_position_mode()
        c.set_leverage("BTC-USDT-SWAP", 3)
        c.place_order(inst_id="BTC-USDT-SWAP", side="buy", sz="1", pos_side="long", sl_trigger="90000", algo_cl_id="a")
        c.place_order(inst_id="BTC-USDT-SWAP", side="sell", sz="1", ord_type="limit", px="100000", pos_side="long")
        c.get_order("BTC-USDT-SWAP", ord_id="1")
        c.fills("BTC-USDT-SWAP", "1")
        c.get_algo("a")
        c.cancel_algo("BTC-USDT-SWAP", "a")
    assert len(cap.calls) == 11
    for _, url, h, _ in cap.calls:
        assert h["x-simulated-trading"] == "1", url
        assert url.startswith("https://www.okx.com/api/v5/")


class FakeUrlopen:
    """urllib.request.urlopen 을 바꿔 끼워 실제로 나가는 Request 의 헤더를 기록 (_http 까지 진짜로 지남)."""

    def __init__(self):
        self.reqs = []

    def __enter__(self):
        import urllib.request
        self._old = urllib.request.urlopen
        urllib.request.urlopen = self
        return self

    def __exit__(self, *a):
        import urllib.request
        urllib.request.urlopen = self._old

    def __call__(self, req, timeout=15):
        import io
        self.reqs.append(req)
        return io.BytesIO(b'{"code":"0","data":[{"sCode":"0","ordId":"1"}]}')


def test_every_request_has_user_agent():
    """2026-12-06: 서명 요청에 User-Agent 가 없어 Python-urllib 기본값 → OKX(Cloudflare) 403. 모든 요청에 붙는지 확인."""
    c = okx_demo.OkxDemoClient(KEYS)
    with FakeUrlopen() as fu:
        c.account_config()
        c.balance()
        c.place_order(inst_id="BTC-USDT-SWAP", side="buy", sz="1", pos_side="long")
        c.cancel_algo("BTC-USDT-SWAP", "a")
        okx_demo.public_get("/api/v5/public/instruments", {"instType": "SWAP"})
        okx_demo._http("GET", "https://www.okx.com/api/v5/public/time", {}, None)     # 헤더를 안 줘도
    assert len(fu.reqs) == 6
    for r in fu.reqs:
        ua = r.get_header("User-agent")
        assert ua == okx_demo.USER_AGENT and "urllib" not in ua.lower(), (r.full_url, ua)
    signed = fu.reqs[:4]
    assert all(r.get_header("X-simulated-trading") == "1" for r in signed)


def test_send_refuses_without_simulated_header_or_other_host():
    with Capture() as cap:
        _raises(okx_demo.DemoOnly, okx_demo.OkxDemoClient._send, "POST", "https://www.okx.com/api/v5/trade/order", {}, "{}")
        _raises(okx_demo.DemoOnly, okx_demo.OkxDemoClient._send, "POST", "https://www.okx.com/api/v5/trade/order",
                {"x-simulated-trading": "0"}, "{}")
        _raises(okx_demo.DemoOnly, okx_demo.OkxDemoClient._send, "GET", "https://evil.example/api/v5/x",
                {"x-simulated-trading": "1"}, None)
    assert cap.calls == []                       # 하나도 안 나감


def test_no_way_to_turn_off_demo_flag():
    params = inspect.signature(okx_demo.OkxDemoClient.__init__).parameters
    assert list(params) == ["self", "keys"]
    src = inspect.getsource(okx_demo)
    assert src.count("urlopen(") == 1            # 네트워크는 _http 한 곳
    assert src.count("_http(") == 3              # 정의 + _send + public_get
    assert okx_demo.SIM_VALUE == "1" and okx_demo.BASE_URL == "https://www.okx.com"


def test_real_key_env_mismatch_50101_stops():
    c = okx_demo.OkxDemoClient(KEYS)
    with Capture({"code": "50101", "msg": "APIKey does not match current environment."}):
        _raises(okx_demo.DemoOnly, c.balance)


def test_public_get_has_no_auth_and_no_trade_path():
    with Capture({"code": "0", "data": []}) as cap:
        okx_demo.public_get("/api/v5/market/history-candles", {"instId": "BTC-USDT-SWAP"})
        _raises(okx_demo.DemoOnly, okx_demo.public_get, "/api/v5/trade/order")
    (m, url, h, body), = cap.calls
    assert m == "GET" and body is None
    assert not any(k.startswith("OK-ACCESS") for k in h) and "x-simulated-trading" not in h


def test_load_keys_missing_and_real_key_guard():
    old_env, old_load = dict(os.environ), okx_demo._load_env
    okx_demo._load_env = lambda: None
    try:
        for k in okx_demo.KEY_ENV + okx_demo.REAL_KEY_ENV:
            os.environ.pop(k, None)
        e = _raises(okx_demo.MissingKeys, okx_demo.load_keys)
        assert "OKX_DEMO_API_KEY" in str(e) and "OKX_DEMO_PASSPHRASE" in str(e)
        os.environ.update(OKX_DEMO_API_KEY="k", OKX_DEMO_SECRET="s", OKX_DEMO_PASSPHRASE="p")
        assert okx_demo.load_keys() == ("k", "s", "p")
        os.environ["OKX_API_KEY"] = "k"           # 실전 키를 모의 칸에 넣은 경우
        _raises(okx_demo.DemoOnly, okx_demo.load_keys)
        _raises(okx_demo.DemoOnly, okx_demo.OkxDemoClient)
    finally:
        os.environ.clear()
        os.environ.update(old_env)
        okx_demo._load_env = old_load


# ── 주문 본문 ─────────────────────────────────────────────────────
def test_order_body_market_with_attached_stop():
    b = okx_demo.OkxDemoClient.order_body("BTC-USDT-SWAP", "buy", "1.00", pos_side="long", cl_ord_id="bjM3o",
                                         sl_trigger="98000.0", algo_cl_id="bjM3s")
    assert b == {"instId": "BTC-USDT-SWAP", "tdMode": "cross", "side": "buy", "ordType": "market", "sz": "1.00",
                 "posSide": "long", "clOrdId": "bjM3o",
                 "attachAlgoOrds": [{"attachAlgoClOrdId": "bjM3s", "slTriggerPx": "98000.0", "slOrdPx": "-1",
                                     "slTriggerPxType": "last"}]}


def test_order_body_limit_and_checks():
    b = okx_demo.OkxDemoClient.order_body("BTC-USDT-SWAP", "sell", "2", ord_type="limit", px="101000", pos_side="short",
                                         tp_trigger="95000")
    assert b["px"] == "101000" and b["ordType"] == "limit" and b["attachAlgoOrds"][0]["tpOrdPx"] == "-1"
    _raises(ValueError, okx_demo.OkxDemoClient.order_body, "X", "buy", "1", ord_type="limit")
    _raises(ValueError, okx_demo.OkxDemoClient.order_body, "X", "long", "1")
    _raises(ValueError, okx_demo.OkxDemoClient.order_body, "X", "buy", "1", ord_type="stop")


def test_place_order_raises_on_scode():
    c = okx_demo.OkxDemoClient(KEYS)
    with Capture({"code": "0", "data": [{"sCode": "51008", "sMsg": "잔고 부족"}]}):
        e = _raises(okx_demo.OkxError, c.place_order, inst_id="BTC-USDT-SWAP", side="buy", sz="1")
    assert e.code == "51008"


# ── 수량 ──────────────────────────────────────────────────────────
def test_size_contracts():
    assert live.size_contracts(1000, 100000, 98000, 1, BTC)[1] == "1.00"     # 손절 2% → 명목 1,000 = 0.01 BTC
    assert live.size_contracts(1000, 100000, 99500, 1, BTC)[1] == "1.00"     # 손절 0.5% → 1배 상한
    assert live.size_contracts(1000, 100000, 104000, -1, BTC)[1] == "0.50"   # 숏 손절 4% → 명목 500
    assert live.size_contracts(1000, 100000, 90000, 1, BTC)[1] == ""         # 10% > 8% 버림
    assert live.size_contracts(0.5, 100000, 98000, 1, BTC)[1] == ""          # 최소 수량 미만
    assert live._cl("M3", 1796523240000, "o") == "bjM329942054o" and len(live._cl("V2", 1796523240000, "s")) <= 32


# ── 할 일 (신호 장부 → 모의 주문) ─────────────────────────────────
NOW = 1_796_000_000_000


def _st():
    st = core.State(last_t=NOW)
    for c in ("M3", "V1", "V2"):
        st.book(c)
    return st


def _pos(code, side=1, signal_t=NOW - 120_000, entry_t=NOW - 60_000):
    return core.Position(code=code, side=side, signal_t=signal_t, entry_t=entry_t, entry=100000.0, stop=98000.0, targets=[],
                         max_hold_min=60, notional=[1000, 2000], eq0=[1000, 1000])


def test_plan_open_on_pending():
    st = _st()
    st.books["M3"].pending = {"side": 1, "stop": 98000.0, "signal_t": NOW - 60_000, "note": "골든크로스"}
    acts = live.plan(st, live.DemoState(), NOW)
    assert acts == [{"act": "open", "code": "M3", "signal_t": NOW - 60_000, "side": 1, "stop": 98000.0, "note": "골든크로스",
                     "late_min": 0.0}]


def test_plan_close_on_pending_exit_and_no_reentry():
    st, demo = _st(), live.DemoState()
    st.books["M3"].pos = _pos("M3")
    st.books["M3"].pending_exit = "15분봉 SMA50 이탈"
    demo.book("M3").pos = {"signal_t": NOW - 120_000}
    demo.book("M3").last_sig = NOW - 120_000
    assert live.plan(st, demo, NOW) == [{"act": "close", "code": "M3", "reason": "15분봉 SMA50 이탈"}]
    st.books["M3"].pending_exit = ""                     # 거래소 손절로 이미 닫힌 뒤: 같은 신호로 다시 안 들어감
    demo.book("M3").pos = None
    assert live.plan(st, demo, NOW) == []


def test_plan_close_when_signal_ledger_closed_and_skip_late():
    st, demo = _st(), live.DemoState()
    demo.book("V2").pos = {"signal_t": NOW - 120_000}
    st.events.append({"type": "close", "code": "V2", "t": NOW, "signal_t": NOW - 120_000, "reason": "손절"})
    st.books["V1"].pos = _pos("V1", entry_t=NOW - 30 * 60_000)
    acts = live.plan(st, demo, NOW)
    assert {"act": "close", "code": "V2", "reason": "손절"} in acts
    skip = next(a for a in acts if a["code"] == "V1")
    assert skip["act"] == "skip" and "30분" in skip["why"]


# ── 주문 실행·장부 (가짜 클라이언트) ─────────────────────────────
class FakeClient:
    def __init__(self, algo_state="live"):
        self.log, self.algo_state, self.n = [], algo_state, 0

    def get_order(self, inst, ord_id=None, cl_ord_id=None):
        if cl_ord_id:
            raise okx_demo.OkxError("51603", "없음")
        px = {"o1": "100050", "o2": "101000", "sl": "97990"}[ord_id]
        fee = {"o1": "-0.5", "o2": "-0.505", "sl": "-0.49"}[ord_id]
        return {"ordId": ord_id, "state": "filled", "avgPx": px, "accFillSz": "1.00", "fee": fee,
                "fillTime": str(NOW + {"o1": 1, "o2": 9 * 3_600_000, "sl": 2 * 3_600_000}[ord_id])}

    wait_filled = lambda self, inst, ord_id: self.get_order(inst, ord_id=ord_id)

    def place_order(self, **kw):
        self.n += 1
        self.log.append(("place", kw))
        return {"ordId": f"o{self.n}", "sCode": "0"}

    def get_algo(self, algo):
        self.log.append(("get_algo", algo))
        return {"state": self.algo_state, "ordIdList": ["sl"] if self.algo_state == "effective" else []}

    def cancel_algo(self, inst, algo):
        self.log.append(("cancel", algo))
        return {"sCode": "0"}


def test_open_then_close_ledger():
    demo, cli = live.DemoState(inst="BTC-USDT-SWAP"), FakeClient()
    a = {"act": "open", "code": "M3", "signal_t": NOW - 60_000, "side": 1, "stop": 98000.04, "note": "n", "late_min": 0.0}
    e = live.open_demo(cli, demo, a, 100000.0, BTC)
    kw = cli.log[0][1]
    assert kw["side"] == "buy" and kw["pos_side"] == "long" and kw["sz"] == "1.00" and kw["sl_trigger"] == "98000.0"
    assert kw["ord_type"] == "market" and kw["algo_cl_id"] == live._cl("M3", NOW - 60_000, "s")
    assert e["type"] == "open" and e["price"] == 100050.0 and demo.book("M3").last_sig == NOW - 60_000
    rates = [(NOW + 8 * 3_600_000, 0.0001)]               # 보유 중 펀딩 한 번 (롱이 냄)
    sig = [{"code": "M3", "signal_t": NOW - 60_000, "entry": 100000.0}]
    e = live.close_demo(cli, demo, "M3", "15분봉 SMA50 이탈", rates, sig)
    names = [x[0] for x in cli.log]
    assert names.index("cancel") < len(names) - 1 and cli.log[-1][1]["side"] == "sell" and cli.log[-1][1]["pos_side"] == "long"
    qty = 0.01
    gross = (101000 - 100050) * qty
    fund = -0.0001 * qty * 100050
    assert abs(e["gross"] - gross) < 1e-9 and abs(e["fee"] - 1.005) < 1e-9 and abs(e["fund"] - fund) < 1e-9
    assert abs(e["pnl"] - (gross - 1.005 + fund)) < 1e-9 and abs(demo.book("M3").cash - (1000 + e["pnl"])) < 1e-9
    assert e["sig_entry"] == 100000.0 and e["reason"] == "15분봉 SMA50 이탈" and demo.book("M3").pos is None


def test_close_uses_exchange_stop_fill_without_new_order():
    demo, cli = live.DemoState(inst="BTC-USDT-SWAP"), FakeClient()
    live.open_demo(cli, demo, {"code": "V1", "signal_t": NOW - 60_000, "side": 1, "stop": 98000.0}, 100000.0, BTC)
    cli.algo_state = "effective"
    e = live.close_demo(cli, demo, "V1", "15분봉 VWMA100 아래로 되돌아옴", [], [])
    assert e["reason"] == "거래소 손절 (모의)" and e["exit"] == 97990.0
    assert sum(1 for x in cli.log if x[0] == "place") == 1 and not any(x[0] == "cancel" for x in cli.log)


def test_run_stops_without_keys_before_touching_ledger():
    old_load, old_1m = okx_demo._load_env, live.load_1m
    old_env = dict(os.environ)
    okx_demo._load_env = lambda: None
    live.load_1m = lambda *a, **k: (_ for _ in ()).throw(AssertionError("시세·장부를 건드리면 안 됨"))
    try:
        for k in okx_demo.KEY_ENV:
            os.environ.pop(k, None)
        _raises(okx_demo.MissingKeys, live.run, "BTC-USDT-SWAP", telegram=False)
    finally:
        okx_demo._load_env, live.load_1m = old_load, old_1m
        os.environ.clear()
        os.environ.update(old_env)


def test_demo_state_roundtrip_and_csv():
    demo = live.DemoState(inst="BTC-USDT-SWAP")
    demo.book("M3").pos = {"signal_t": 1, "sz": "1.00"}
    assert live.DemoState.from_json(json.loads(json.dumps(demo.to_json()))).books["M3"].pos == {"signal_t": 1, "sz": "1.00"}
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "demo_trades.csv")
        row = {k: 0 for k in live.DEMO_COLS} | {"code": "M3", "label": "🔥 M3 15분 골든크로스", "inst": "BTC-USDT-SWAP",
                                               "reason": "손절", "sig_entry": None, "entry_ord": "1", "exit_ord": "2", "note": ""}
        live._append_csv(p, live.DEMO_COLS, [row])
        r = live._read_csv(p, live.DEMO_TEXT)[0]
        assert r["label"] == "🔥 M3 15분 골든크로스" and r["sig_entry"] is None and r["side"] == 0


def test_report_shows_demo_table():
    from kiwoom_trading.strategies.crypto_bulljang import report
    demo = [{"code": "M3", "side": 1, "entry_t": NOW, "exit_t": NOW + 60_000, "entry": 100050.0, "sig_entry": 100000.0,
             "exit": 101000.0, "sz": 1.0, "qty": 0.01, "reason": "15분봉 SMA50 이탈", "fee": 1.0, "fund": -0.1, "pnl": 8.4,
             "net": 0.0084, "cash": 1008.4}]
    rows = report.demo_rows(demo)
    m3 = next(r for r in rows if r["code"] == "M3")
    assert m3["n"] == 1 and m3["win"] == 1.0 and abs(m3["cash"] - 1008.4) < 1e-9 and abs(m3["slip"] - 0.0005) < 1e-9
    assert all(r["code"] in ("M3", "V1", "V2") for r in rows)      # 멈춘 기법은 빈 줄 안 보임
    with tempfile.TemporaryDirectory() as d:
        old = report.PROJECT_ROOT
        report.PROJECT_ROOT = d
        try:
            p = report.build(None, None, [], symbol="BTC-USDT-SWAP", source="OKX", demo=demo, out_name="x.html")
            s = open(p, encoding="utf-8").read()
            assert "BTC-USDT-SWAP 선물 가상 매매" in s and "OKX 모의거래 체결" in s and "TP/SL" in s
            p2 = report.build(None, None, [])
            s2 = open(p2, encoding="utf-8").read()
            assert p2.endswith("crypto_bulljang_SOXLUSDT.html") and "SOXLUSDT 선물 가상 매매" in s2 and '"demo":null' in s2
        finally:
            report.PROJECT_ROOT = old


# ── 종목 여러 개 (2026-12-06 MU-USDT-SWAP 추가) ──────────────────
def test_parse_insts_list_and_default():
    assert live.parse_insts("BTC-USDT-SWAP,MU-USDT-SWAP") == ["BTC-USDT-SWAP", "MU-USDT-SWAP"]
    assert live.parse_insts(" mu-usdt-swap , BTC-USDT-SWAP,,MU-USDT-SWAP ") == ["MU-USDT-SWAP", "BTC-USDT-SWAP"]
    assert live.parse_insts("") == ["BTC-USDT-SWAP"] and live.parse_insts(None) == ["BTC-USDT-SWAP"]
    assert live.parse_insts(" , ") == ["BTC-USDT-SWAP"]
    old_env, old_load = dict(os.environ), live.load_env
    live.load_env = lambda: None
    try:
        os.environ.pop("OKX_DEMO_INST", None)
        assert live.inst_ids() == ["BTC-USDT-SWAP"] and live.inst_id() == "BTC-USDT-SWAP"     # 기본값은 BTC 만
        os.environ["OKX_DEMO_INST"] = "BTC-USDT-SWAP,MU-USDT-SWAP"
        assert live.inst_ids() == ["BTC-USDT-SWAP", "MU-USDT-SWAP"]
    finally:
        live.load_env = old_load
        os.environ.clear()
        os.environ.update(old_env)


def test_run_all_continues_after_one_inst_fails():
    old_run, seen = live.run, []

    def fake_run(inst, **kw):
        seen.append(inst)
        if inst == "BTC-USDT-SWAP":
            raise okx_demo.OkxError("51008", "증거금 부족")
    live.run = fake_run
    try:
        failed = live.run_all(["BTC-USDT-SWAP", "MU-USDT-SWAP"], telegram=False)
        assert seen == ["BTC-USDT-SWAP", "MU-USDT-SWAP"] and failed == ["BTC-USDT-SWAP"]
        live.run = lambda inst, **kw: (_ for _ in ()).throw(okx_demo.MissingKeys("키 없음"))
        _raises(okx_demo.MissingKeys, live.run_all, ["BTC-USDT-SWAP", "MU-USDT-SWAP"], telegram=False)   # 키 문제는 바로 멈춤
        live.run = lambda inst, **kw: (_ for _ in ()).throw(okx_demo.DemoOnly("실전 키"))
        _raises(okx_demo.DemoOnly, live.run_all, ["MU-USDT-SWAP"], telegram=False)
    finally:
        live.run = old_run


def test_inst_ledgers_are_separate_folders():
    with tempfile.TemporaryDirectory() as d:
        old = live.PROJECT_ROOT
        live.PROJECT_ROOT = d
        try:
            a, b = live.data_dir("BTC-USDT-SWAP"), live.data_dir("MU-USDT-SWAP")
            assert a.endswith(os.path.join("okx_demo", "bulljang_BTC-USDT-SWAP")) and a != b
        finally:
            live.PROJECT_ROOT = old


def test_public_get_retries_on_rate_limit():
    replies = [{"code": "50011", "msg": "Too Many Requests"}, {"code": "0", "data": [1]}]
    old_http, old_sleep = okx_demo._http, okx_demo.time.sleep
    okx_demo._http = lambda *a, **k: replies.pop(0)
    okx_demo.time.sleep = lambda s: None
    try:
        assert okx_demo.public_get("/api/v5/market/ticker", {"instId": "MU-USDT-SWAP"}) == [1] and not replies
        okx_demo._http = lambda *a, **k: {"code": "50011", "msg": "Too Many Requests"}
        assert _raises(okx_demo.OkxError, okx_demo.public_get, "/api/v5/market/ticker").code == "50011"
    finally:
        okx_demo._http, okx_demo.time.sleep = old_http, old_sleep


def test_balance_warnings():
    assert live.margin_need(2, 3) == (6000.0, 2000.0)                 # 명목 6,000 · 3배 증거금 2,000
    assert live.balance_warnings(["BTC-USDT-SWAP"], 3, 5000, 5000) == []
    w = live.balance_warnings(["BTC-USDT-SWAP", "MU-USDT-SWAP"], 3, 5000, 5000)
    assert len(w) == 1 and "몫 합계 6,000" in w[0]                     # 주문은 나감, 몫 합계만 넘음
    w = live.balance_warnings(["BTC-USDT-SWAP", "MU-USDT-SWAP"], 3, 5000, 1500)
    assert len(w) == 2 and "증거금 2,000" in w[0]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("통과", name)
