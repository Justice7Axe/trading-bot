"""OKX 모의거래(Demo Trading) REST 클라이언트 — 모의 전용, 실전 주문 경로 없음.

2026-12-06 오너 결정: OKX 모의거래에는 SOXL 이 없어 BTC 무기한 선물(BTC-USDT-SWAP)로 시작, 다음 후보 MU-USDT-SWAP.

안전장치 (시험 tests/test_okx_demo.py 가 검증):
- 키는 .env.local 의 OKX_DEMO_API_KEY · OKX_DEMO_SECRET · OKX_DEMO_PASSPHRASE 만 읽음. 실전 키 이름(OKX_API_KEY 등)은 읽지 않음.
  모의 키가 실전 키 값과 같으면 멈춤. 키가 없으면 MissingKeys 로 멈춤.
- 로그인이 필요한 모든 요청은 _send() 한 곳으로만 나가고, _send() 는 헤더 x-simulated-trading: 1 이 없으면 보내지 않음.
  모의 플래그를 끄는 인자·설정이 없음 (DemoOnly 예외). 주소는 https://www.okx.com 고정.
- OKX 는 실전 키로 모의 헤더 요청을 보내면 50101(환경 불일치)로 거절함 → 그 경우도 DemoOnly 로 멈춤.
- 신호용 공개 시세(public_get)는 키·서명 없이 GET 만 함 (주문 불가 경로). 실전 시세를 받으려고 모의 헤더를 안 붙임.

    python -m kiwoom_trading.execution.okx_demo check      # 키·계정 모드·잔고 확인 (주문 없음)
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE_URL = "https://www.okx.com"
WS_PUBLIC = "wss://wspap.okx.com:8443/ws/v5/public"      # 모의 웹소켓 (지금은 안 씀, 15분마다 REST 로 충분)
WS_PRIVATE = "wss://wspap.okx.com:8443/ws/v5/private"
WS_BUSINESS = "wss://wspap.okx.com:8443/ws/v5/business"
SIM_HEADER = "x-simulated-trading"
SIM_VALUE = "1"
USER_AGENT = "okx-demo-client"   # 없으면 Python-urllib 기본값으로 나가 OKX(Cloudflare)가 403 으로 막음 (2026-12-06)
KEY_ENV = ("OKX_DEMO_API_KEY", "OKX_DEMO_SECRET", "OKX_DEMO_PASSPHRASE")
REAL_KEY_ENV = ("OKX_API_KEY", "OKX_SECRET", "OKX_SECRET_KEY", "OKX_PASSPHRASE")   # 비교만, 절대 쓰지 않음


class MissingKeys(RuntimeError):
    pass


class DemoOnly(RuntimeError):
    """모의 플래그 없는 요청·실전 키를 막았을 때."""


class OkxError(RuntimeError):
    def __init__(self, code: str, msg: str, data=None):
        super().__init__(f"OKX 오류 {code}: {msg}")
        self.code, self.msg, self.data = str(code), msg, data


def _load_env() -> None:
    try:
        from kiwoom_trading.common.daily_store import load_env
        load_env()
    except Exception:
        pass


def load_keys() -> tuple[str, str, str]:
    _load_env()
    vals = [os.getenv(k, "").strip() for k in KEY_ENV]
    missing = [k for k, v in zip(KEY_ENV, vals) if not v]
    if missing:
        raise MissingKeys(
            "OKX 모의거래 키가 없음: " + ", ".join(missing) + " — OKX 모의거래(Demo Trading) 모드에서 만든 API 키를 "
            ".env.local 에 넣어야 함 (docs/wiki/bulljang/okx-demo.md). 실전 키는 넣지 말 것.")
    real = {os.getenv(k, "").strip() for k in REAL_KEY_ENV} - {""}
    if vals[0] in real or vals[1] in real:
        raise DemoOnly("OKX_DEMO_* 값이 실전 키(OKX_API_KEY 등)와 같음 — 모의거래 모드에서 따로 만든 키만 씀")
    return vals[0], vals[1], vals[2]


def iso_ts(now: float | None = None) -> str:
    """OK-ACCESS-TIMESTAMP 형식: 2020-12-08T09:08:57.715Z (UTC, 밀리초)."""
    dt = datetime.fromtimestamp(time.time() if now is None else now, timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def sign(secret: str, ts: str, method: str, request_path: str, body: str = "") -> str:
    """OK-ACCESS-SIGN = Base64(HMAC-SHA256(secret, timestamp + METHOD + requestPath(+쿼리) + body))."""
    msg = f"{ts}{method.upper()}{request_path}{body}"
    return base64.b64encode(hmac.new(secret.encode(), msg.encode(), hashlib.sha256).digest()).decode()


def _http(method: str, url: str, headers: dict, body: str | None, timeout: float = 15):
    """실제 네트워크 호출 (시험에서는 이 함수를 바꿔 끼움). 모든 요청에 User-Agent 를 붙임."""
    headers = {**headers, "User-Agent": headers.get("User-Agent") or USER_AGENT}
    req = urllib.request.Request(url, data=body.encode() if body else None, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except Exception:
            raise OkxError(str(e.code), str(e)) from e


def public_get(path: str, params: dict | None = None):
    """공개 시세 (실전 시세). 키·서명·모의 헤더 없음, GET 만 → 주문이 나갈 수 없는 경로."""
    if not path.startswith("/api/v5/market/") and not path.startswith("/api/v5/public/"):
        raise DemoOnly(f"공개 시세 경로만 허용: {path}")
    q = ("?" + urllib.parse.urlencode(params)) if params else ""
    for i in range(4):                     # 50011(요청 너무 많음)·네트워크 끊김이면 잠깐 쉬고 다시 (긴 1분봉 이력을 받을 때)
        try:
            d = _http("GET", BASE_URL + path + q, {"User-Agent": USER_AGENT}, None)
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if i == 3:
                raise
            time.sleep(2.0 * (i + 1))
            continue
        if str(d.get("code")) != "50011" or i == 3:
            break
        time.sleep(1.0 + i)
    if str(d.get("code")) != "0":
        raise OkxError(d.get("code"), d.get("msg", ""), d.get("data"))
    return d.get("data", [])


class OkxDemoClient:
    """OKX 모의거래 전용 클라이언트. 실전으로 바꾸는 방법이 없음 (의도)."""

    def __init__(self, keys: tuple[str, str, str] | None = None):
        self._key, self._secret, self._pass = keys if keys else load_keys()

    # ── 요청 ───────────────────────────────────────────────────────
    def _headers(self, method: str, request_path: str, body: str) -> dict:
        ts = iso_ts()
        return {
            "OK-ACCESS-KEY": self._key,
            "OK-ACCESS-SIGN": sign(self._secret, ts, method, request_path, body),
            "OK-ACCESS-TIMESTAMP": ts,
            "OK-ACCESS-PASSPHRASE": self._pass,
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
            SIM_HEADER: SIM_VALUE,
        }

    @staticmethod
    def _send(method: str, url: str, headers: dict, body: str | None):
        """로그인 요청이 나가는 유일한 길. 모의 헤더·주소를 여기서 한 번 더 확인함."""
        if headers.get(SIM_HEADER) != SIM_VALUE:
            raise DemoOnly("x-simulated-trading: 1 헤더 없는 요청은 보내지 않음 (실전 주문 차단)")
        if not url.startswith(BASE_URL + "/api/v5/"):
            raise DemoOnly(f"허용 안 된 주소: {url}")
        return _http(method, url, headers, body)

    def request(self, method: str, path: str, params: dict | None = None, body=None):
        method = method.upper()
        request_path = path + (("?" + urllib.parse.urlencode(params)) if params else "")
        body_s = json.dumps(body, separators=(",", ":")) if body is not None else ""
        d = self._send(method, BASE_URL + request_path, self._headers(method, request_path, body_s), body_s or None)
        code = str(d.get("code"))
        if code == "50101":
            raise DemoOnly("OKX 50101: 이 키는 모의거래 환경 키가 아님 — OKX 모의거래 모드에서 만든 키를 넣어야 함")
        if code != "0":
            raise OkxError(code, d.get("msg", ""), d.get("data"))
        return d.get("data", [])

    # ── 계정 ───────────────────────────────────────────────────────
    def account_config(self) -> dict:
        return (self.request("GET", "/api/v5/account/config") or [{}])[0]

    def balance(self, ccy: str = "USDT") -> dict:
        """{'totalEq': 계정 전체(USD), 'ccy': {eq, availBal, cashBal}}"""
        d = (self.request("GET", "/api/v5/account/balance", {"ccy": ccy}) or [{}])[0]
        det = next((x for x in d.get("details", []) if x.get("ccy") == ccy), {})
        return {"totalEq": d.get("totalEq", ""), ccy: {k: det.get(k, "") for k in ("eq", "availBal", "cashBal")}}

    def positions(self, inst_id: str) -> list[dict]:
        return self.request("GET", "/api/v5/account/positions", {"instType": "SWAP", "instId": inst_id})

    def set_position_mode(self, mode: str = "long_short_mode"):
        return self.request("POST", "/api/v5/account/set-position-mode", body={"posMode": mode})

    def set_leverage(self, inst_id: str, lever: int | float, mgn_mode: str = "cross", pos_side: str | None = None):
        body = {"instId": inst_id, "lever": str(lever), "mgnMode": mgn_mode}
        if pos_side:
            body["posSide"] = pos_side
        return self.request("POST", "/api/v5/account/set-leverage", body=body)

    # ── 주문 ───────────────────────────────────────────────────────
    @staticmethod
    def order_body(inst_id: str, side: str, sz: str, ord_type: str = "market", px: str | None = None,
                   pos_side: str | None = None, td_mode: str = "cross", cl_ord_id: str | None = None,
                   sl_trigger: str | None = None, tp_trigger: str | None = None, algo_cl_id: str | None = None,
                   reduce_only: bool = False) -> dict:
        """주문 본문. 손절·익절은 attachAlgoOrds 로 거래소 TP/SL(체결되면 시장가) 을 함께 검."""
        if side not in ("buy", "sell"):
            raise ValueError(side)
        if ord_type not in ("market", "limit"):
            raise ValueError(f"시장가·지정가만: {ord_type}")
        if ord_type == "limit" and not px:
            raise ValueError("지정가는 px 필요")
        b = {"instId": inst_id, "tdMode": td_mode, "side": side, "ordType": ord_type, "sz": str(sz)}
        if ord_type == "limit":
            b["px"] = str(px)
        if pos_side:
            b["posSide"] = pos_side
        if cl_ord_id:
            b["clOrdId"] = cl_ord_id
        if reduce_only:
            b["reduceOnly"] = True
        if sl_trigger or tp_trigger:
            a = {}
            if algo_cl_id:
                a["attachAlgoClOrdId"] = algo_cl_id
            if sl_trigger:
                a.update(slTriggerPx=str(sl_trigger), slOrdPx="-1", slTriggerPxType="last")
            if tp_trigger:
                a.update(tpTriggerPx=str(tp_trigger), tpOrdPx="-1", tpTriggerPxType="last")
            b["attachAlgoOrds"] = [a]
        return b

    def place_order(self, **kw) -> dict:
        d = self.request("POST", "/api/v5/trade/order", body=self.order_body(**kw))
        r = (d or [{}])[0]
        if str(r.get("sCode", "0")) != "0":
            raise OkxError(r.get("sCode"), r.get("sMsg", ""), r)
        return r

    def get_order(self, inst_id: str, ord_id: str | None = None, cl_ord_id: str | None = None) -> dict:
        p = {"instId": inst_id}
        if ord_id:
            p["ordId"] = ord_id
        elif cl_ord_id:
            p["clOrdId"] = cl_ord_id
        else:
            raise ValueError("ordId 또는 clOrdId")
        return (self.request("GET", "/api/v5/trade/order", p) or [{}])[0]

    def wait_filled(self, inst_id: str, ord_id: str, tries: int = 10, gap: float = 0.5) -> dict:
        o = {}
        for _ in range(tries):
            o = self.get_order(inst_id, ord_id=ord_id)
            if o.get("state") in ("filled", "canceled", "mmp_canceled"):
                return o
            time.sleep(gap)
        return o

    def fills(self, inst_id: str, ord_id: str) -> list[dict]:
        return self.request("GET", "/api/v5/trade/fills", {"instType": "SWAP", "instId": inst_id, "ordId": ord_id})

    def place_stop(self, inst_id: str, side: str, pos_side: str, sz: str, sl_trigger: str, td_mode: str = "cross",
                   algo_cl_id: str | None = None) -> dict:
        """따로 거는 거래소 손절 (조건부 주문, 손절가 닿으면 시장가로 그 수량만 닫음)."""
        if side not in ("buy", "sell") or pos_side not in ("long", "short"):
            raise ValueError(f"{side} {pos_side}")
        b = {"instId": inst_id, "tdMode": td_mode, "side": side, "posSide": pos_side, "ordType": "conditional",
             "sz": str(sz), "slTriggerPx": str(sl_trigger), "slOrdPx": "-1", "slTriggerPxType": "last"}
        if algo_cl_id:
            b["algoClOrdId"] = algo_cl_id
        r = (self.request("POST", "/api/v5/trade/order-algo", body=b) or [{}])[0]
        if str(r.get("sCode", "0")) != "0":
            raise OkxError(r.get("sCode"), r.get("sMsg", ""), r)
        return r

    def get_algo(self, algo_cl_id: str) -> dict:
        return (self.request("GET", "/api/v5/trade/order-algo", {"algoClOrdId": algo_cl_id}) or [{}])[0]

    def cancel_algo(self, inst_id: str, algo_cl_id: str) -> dict:
        d = self.request("POST", "/api/v5/trade/cancel-algos", body=[{"instId": inst_id, "algoClOrdId": algo_cl_id}])
        return (d or [{}])[0]


# ── 공개 시세 (실전 캔들·펀딩·종목 정보) ───────────────────────────
def instrument(inst_id: str) -> dict:
    """ctVal(계약 1개 크기)·lotSz·minSz·tickSz."""
    d = public_get("/api/v5/public/instruments", {"instType": "SWAP", "instId": inst_id})
    if not d:
        raise OkxError("inst", f"{inst_id} 종목 없음")
    x = d[0]
    return {k: float(x[k]) for k in ("ctVal", "lotSz", "minSz", "tickSz")} | {"ctValCcy": x.get("ctValCcy", "")}


def candles_1m(inst_id: str, start_ms: int, now_ms: int | None = None) -> list[tuple]:
    """start_ms 이후 끝난(confirm=1) 1분봉 [(t, o, h, l, c, 거래량(기초 코인)), ...] 오래된 것부터."""
    now_ms = now_ms or int(time.time() * 1000)
    out: dict[int, tuple] = {}
    after = None
    while True:
        p = {"instId": inst_id, "bar": "1m", "limit": "100"}
        if after:
            p["after"] = str(after)
        d = public_get("/api/v5/market/history-candles", p)
        if not d:
            break
        for k in d:
            t = int(k[0])
            if t >= start_ms and k[8] == "1" and t + 60_000 <= now_ms:
                out[t] = (t, float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[6]))
        oldest = min(int(k[0]) for k in d)
        if oldest <= start_ms:
            break
        after = oldest
        time.sleep(0.11)          # 20회/2초 제한
    return [out[t] for t in sorted(out)]


def funding_history(inst_id: str, start_ms: int = 0) -> list[tuple[int, float]]:
    """실제 펀딩 비율 (fundingTime ms, realizedRate). 최근 3달까지."""
    out: dict[int, float] = {}
    after = None
    for _ in range(10):
        p = {"instId": inst_id, "limit": "400"}
        if after:
            p["after"] = str(after)
        d = public_get("/api/v5/public/funding-rate-history", p)
        if not d:
            break
        for x in d:
            t = int(x["fundingTime"])
            r = x.get("realizedRate") or x.get("fundingRate") or "0"
            if t >= start_ms:
                out[t] = float(r)
        oldest = min(int(x["fundingTime"]) for x in d)
        if oldest <= start_ms or len(d) < 400:
            break
        after = oldest
    return sorted(out.items())


def main() -> None:
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        c = OkxDemoClient()
        cfg = c.account_config()
        lv = {"1": "현물 모드(선물 불가)", "2": "선물 모드", "3": "다중 통화 증거금", "4": "포트폴리오 증거금"}
        print(f"계정 모드 acctLv={cfg.get('acctLv')} ({lv.get(str(cfg.get('acctLv')), '?')}) · 포지션 모드 {cfg.get('posMode')}")
        print("USDT 잔고:", c.balance("USDT"))
        return
    print(__doc__)


if __name__ == "__main__":
    main()
