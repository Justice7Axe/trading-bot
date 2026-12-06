"""🔥 M3 15분 골든크로스 Freqtrade 봇을 OKX 모의거래 계좌에서 돌리는 실행기 (2026-12-07~, ETH-USDT-SWAP · MU-USDT-SWAP).

오너 지시 (2026-12-07): "ETH로 Freqtrade 모의 매매 나란히 돌려봐", "MU도 Freqtrade로 같이 돌려봐".
종목마다 봇 하나 (몫 1,000 USDT · 1배 · 격리 마진). 같은 모의 계좌의 기존 okx_bulljang(BTC·MU, 교차 3배)과 안 섞이게
- Freqtrade 는 ETH-USDT-SWAP · MU-USDT-SWAP 만, 격리(isolated) 마진만 씀. BTC 는 안 건드림. 포지션 모드는 안 바꿈.
- MU 는 기존 봇(교차)과 같은 종목 → OKX 가 교차·격리 포지션을 따로 둠 (2026-12-07 모의 계좌에서 확인).
  Freqtrade 가 종목 이름 하나로 포지션을 묶어 읽는 곳(지갑·청산가·펀딩)이 기존 봇 교차 포지션을 섞지 않게 격리 포지션만 보도록 거름.

안전장치
- 키는 .env.local 의 OKX_DEMO_API_KEY · OKX_DEMO_SECRET · OKX_DEMO_PASSPHRASE 만 읽어 환경 변수(FREQTRADE__EXCHANGE__*)로 넘김.
  설정 파일에는 키가 없음. 실전 키 이름은 읽지 않음.
- 뜨기 전에 점검: (1) 모의 헤더를 붙인 요청은 통과, (2) 같은 키로 헤더 없이 보낸 요청은 50101(환경 불일치)로 거절 = 모의 키임,
  (3) 계정 포지션 모드가 롱/숏(long_short_mode). 하나라도 아니면 봇을 띄우지 않음.
- ccxt 를 모의 모드(set_sandbox_mode)로 바꿔 REST 는 모의 헤더, 웹소켓은 모의 주소(wspap)로만 붙음. 아니면 멈춤.
- 텔레그램은 끔 (다른 봇의 메시지를 빼앗음). API(FreqUI)는 127.0.0.1 에만, 비밀번호는 .env.local FREQTRADE_API_PASSWORD.

스위치 (.env.local)
- FREQTRADE_OKX_ON=1 이면 돎. 다른 값이면 시작하지 않고, 돌고 있으면 1분 안에 스스로 멈춤.
- FREQTRADE_OKX_INST (선택): 돌릴 종목 쉼표 목록, 비우면 ETH-USDT-SWAP,MU-USDT-SWAP.

    .ftvenv\\Scripts\\python.exe -X utf8 freqtrade_strategies\\okx_demo\\run.py --inst ETH-USDT-SWAP          # 봇 실행
    .ftvenv\\Scripts\\python.exe -X utf8 freqtrade_strategies\\okx_demo\\run.py --inst ETH-USDT-SWAP --check  # 점검만
    상시 실행 등록: scripts\\register_freqtrade_okx_task.ps1 (docs/wiki/bulljang/freqtrade.md)
"""
from __future__ import annotations

import argparse
import logging
import msvcrt
import os
import secrets
import sys
import threading
import time
import _thread

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, REPO)

from kiwoom_trading.execution import okx_demo  # noqa: E402  (표준 라이브러리만 씀)

INSTS = {
    "ETH-USDT-SWAP": {"pair": "ETH/USDT:USDT", "config": "config.eth.json"},
    "MU-USDT-SWAP": {"pair": "MU/USDT:USDT", "config": "config.mu.json"},
}
SWITCH = "FREQTRADE_OKX_ON"
INST_ENV = "FREQTRADE_OKX_INST"
KEY_ENV = okx_demo.KEY_ENV                      # OKX_DEMO_API_KEY · OKX_DEMO_SECRET · OKX_DEMO_PASSPHRASE
MARGIN_MODE = "isolated"
WATCH_SEC = 60

log = logging.getLogger("okx_demo_run")


class NotDemo(RuntimeError):
    pass


# ── .env.local ────────────────────────────────────────────────────
def read_env(root: str) -> dict:
    """.env.local 을 매번 새로 읽음 (스위치를 끄면 돌던 봇도 멈추게)."""
    from dotenv import dotenv_values
    return {k: (v or "").strip() for k, v in dotenv_values(os.path.join(root, ".env.local")).items()}


def wanted(env: dict) -> list[str]:
    raw = env.get(INST_ENV, "")
    out = [x.strip().upper() for x in raw.split(",") if x.strip()] or list(INSTS)
    return [x for x in out if x in INSTS]


def is_on(env: dict, inst: str) -> bool:
    return env.get(SWITCH, "") == "1" and inst in wanted(env)


def demo_keys(env: dict) -> tuple[str, str, str]:
    vals = tuple(env.get(k, "") for k in KEY_ENV)
    missing = [k for k, v in zip(KEY_ENV, vals) if not v]
    if missing:
        raise NotDemo("OKX 모의 키 없음: " + ", ".join(missing))
    return vals  # type: ignore[return-value]


# ── 뜨기 전 점검 ──────────────────────────────────────────────────
def precheck(keys: tuple[str, str, str], http=None) -> dict:
    """모의 헤더 요청은 통과 · 헤더 없는 요청은 50101 · 롱/숏 포지션 모드. 아니면 NotDemo. 계정 설정을 돌려줌."""
    http = http or okx_demo._http
    path = "/api/v5/account/config"
    cli = okx_demo.OkxDemoClient(keys)
    old = okx_demo._http
    okx_demo._http = http
    try:
        cfg = cli.account_config()                                   # 모의 헤더 붙음 (OkxDemoClient._send 가 강제)
    except okx_demo.DemoOnly as e:
        raise NotDemo(f"모의 헤더 요청이 거절됨: {e}") from e
    finally:
        okx_demo._http = old
    ts = okx_demo.iso_ts()
    h = {"OK-ACCESS-KEY": keys[0], "OK-ACCESS-SIGN": okx_demo.sign(keys[1], ts, "GET", path),
         "OK-ACCESS-TIMESTAMP": ts, "OK-ACCESS-PASSPHRASE": keys[2], "Content-Type": "application/json",
         "User-Agent": okx_demo.USER_AGENT}                         # 일부러 모의 헤더 없이 (읽기 요청)
    d = http("GET", okx_demo.BASE_URL + path, h, None)
    code = str(d.get("code"))
    if code != "50101":
        raise NotDemo(f"헤더 없는 요청이 50101 로 거절되지 않음 (code {code}) — 모의 키가 아닐 수 있어 봇을 띄우지 않음")
    if str(cfg.get("acctLv")) == "1":
        raise NotDemo("현물 모드(acctLv=1) — 선물 주문 불가")
    if cfg.get("posMode") != "long_short_mode":
        raise NotDemo(f"포지션 모드 {cfg.get('posMode')} — 기존 봇이 쓰는 롱/숏 모드가 아님. 모드는 바꾸지 않고 멈춤")
    return cfg


def isolated_only(positions: list[dict]) -> list[dict]:
    """ccxt 포지션 중 격리만 (같은 종목 기존 봇 교차 포지션 뺌)."""
    return [p for p in positions if p.get("marginMode") == MARGIN_MODE]


def isolated_funding(rows: list[dict]) -> list[dict]:
    """ccxt 펀딩 내역 중 격리 포지션 것만 (OKX 계정 내역 info.mgnMode)."""
    return [r for r in rows if (r.get("info") or {}).get("mgnMode", MARGIN_MODE) == MARGIN_MODE]


# ── Freqtrade 손보기 (이 프로세스 안에서만) ───────────────────────
def patch_freqtrade(secret_vals: set[str]) -> None:
    import ccxt
    from freqtrade.configuration import environment_vars
    from freqtrade.exchange.exchange import Exchange
    from freqtrade.exchange.okx import Okx

    # 1) 키 값이 숫자처럼 생겨도 문자열로 (Freqtrade 환경 변수는 숫자·true/false 로 바꿔 읽음)
    typed = environment_vars._get_var_typed
    environment_vars._get_var_typed = lambda v: v if v in secret_vals else typed(v)

    # 2) ccxt 를 모의 모드로 → REST 모의 헤더, 웹소켓 모의 주소. 아니면 멈춤
    init = Exchange._init_ccxt

    def _init_ccxt(self, exchange_config, sync, ccxt_kwargs):
        api = init(self, exchange_config, sync, ccxt_kwargs)
        if api.id != "okx":
            raise NotDemo(f"OKX 아닌 거래소 {api.id}")
        api.set_sandbox_mode(True)
        ws = str((api.urls.get("api") or {}).get("ws", ""))
        if api.headers.get(okx_demo.SIM_HEADER) != okx_demo.SIM_VALUE or (ws and "wspap" not in ws):
            raise NotDemo(f"ccxt 모의 모드 확인 실패 (headers {api.headers}, ws {ws})")
        log.info("ccxt %s 모의 모드 확인 — %s · ws %s", "sync" if sync else "async", okx_demo.SIM_HEADER, ws or "-")
        return api

    Exchange._init_ccxt = _init_ccxt

    # 3) 포지션은 격리만 — 같은 종목 기존 봇 교차 포지션을 지갑·청산가 계산에 섞지 않음
    fetch_positions = Okx.fetch_positions

    def _fetch_positions(self, pair=None, params=None):
        return isolated_only(fetch_positions(self, pair, params))

    Okx.fetch_positions = _fetch_positions

    # 4) 펀딩 내역도 격리만 (OKX 계정 내역은 종목 전체라 교차 포지션 펀딩이 섞임)
    ffh = ccxt.okx.fetch_funding_history

    def _ffh(self, symbol=None, since=None, limit=None, params={}):
        return isolated_funding(ffh(self, symbol, since, limit, params))

    ccxt.okx.fetch_funding_history = _ffh


# ── 실행 ──────────────────────────────────────────────────────────
def folder(root: str, inst: str) -> str:
    d = os.path.join(root, "data", "okx_demo", f"freqtrade_{inst}")
    os.makedirs(d, exist_ok=True)
    return d


def single_instance(d: str):
    """같은 종목 봇이 이미 돌면 None (예약 작업 + 손으로 띄운 것 겹침 방지)."""
    f = open(os.path.join(d, "run.lock"), "a+")
    try:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        f.close()
        return None
    return f


def watch_switch(root: str, inst: str) -> None:
    while True:
        time.sleep(WATCH_SEC)
        try:
            on = is_on(read_env(root), inst)
        except Exception:
            continue
        if not on:
            log.warning("스위치 꺼짐 (%s) — %s 봇 멈춤", SWITCH, inst)
            _thread.interrupt_main()
            return


def ft_args(root: str, inst: str) -> list[str]:
    d = folder(root, inst)
    return ["trade",
            "-c", os.path.join(HERE, "config.okx_demo.json"),
            "-c", os.path.join(HERE, INSTS[inst]["config"]),
            "--strategy-path", os.path.join(REPO, "freqtrade_strategies"),
            "--userdir", os.path.join(d, "user_data"),
            "--db-url", "sqlite:///" + os.path.join(d, "tradesv3.sqlite").replace("\\", "/"),
            "--logfile", os.path.join(d, "freqtrade.log")]


def set_env(env: dict, keys: tuple[str, str, str]) -> set[str]:
    os.environ["FREQTRADE__EXCHANGE__KEY"] = keys[0]
    os.environ["FREQTRADE__EXCHANGE__SECRET"] = keys[1]
    os.environ["FREQTRADE__EXCHANGE__PASSWORD"] = keys[2]
    pw = env.get("FREQTRADE_API_PASSWORD", "")
    jwt, ws = secrets.token_hex(32), secrets.token_hex(16)
    if pw:
        os.environ["FREQTRADE__API_SERVER__USERNAME"] = env.get("FREQTRADE_API_USER", "") or "ellie"
        os.environ["FREQTRADE__API_SERVER__PASSWORD"] = pw
        os.environ["FREQTRADE__API_SERVER__JWT_SECRET_KEY"] = jwt
        os.environ["FREQTRADE__API_SERVER__WS_TOKEN"] = ws
    else:
        os.environ["FREQTRADE__API_SERVER__ENABLED"] = "false"
    return {keys[0], keys[1], keys[2], pw, jwt, ws} - {""}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inst", required=True, choices=list(INSTS))
    ap.add_argument("--root", default=REPO, help="데이터·.env.local 이 있는 저장소 (기본: 이 파일의 저장소)")
    ap.add_argument("--check", action="store_true", help="점검만 하고 봇은 안 띄움")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    d = folder(root, a.inst)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(os.path.join(d, "run.log"), encoding="utf-8"), logging.StreamHandler()])
    env = read_env(root)
    if not a.check and not is_on(env, a.inst):
        log.info("%s 꺼짐 또는 %s 가 %s 에 없음 — 시작 안 함", SWITCH, a.inst, INST_ENV)
        return 0
    lock = single_instance(d)
    if lock is None:
        log.info("%s 봇이 이미 돎 — 새로 안 띄움", a.inst)
        return 0
    try:
        keys = demo_keys(env)
        cfg = precheck(keys)
    except (NotDemo, okx_demo.OkxError) as e:
        log.error("점검 실패 — 봇 안 띄움: %s", e)
        return 2
    log.info("점검 통과 — 모의 키(헤더 없으면 50101) · acctLv=%s · posMode=%s", cfg.get("acctLv"), cfg.get("posMode"))
    if a.check:
        return 0
    secret_vals = set_env(env, keys)
    patch_freqtrade(secret_vals)
    from freqtrade.configuration.directory_operations import create_userdata_dir
    create_userdata_dir(os.path.join(d, "user_data"), create_dir=True)
    threading.Thread(target=watch_switch, args=(root, a.inst), daemon=True).start()
    os.chdir(REPO)
    log.info("%s Freqtrade 봇 시작 (%s)", a.inst, INSTS[a.inst]["pair"])
    from freqtrade.main import main as ft_main
    try:
        ft_main(ft_args(root, a.inst))
    except SystemExit as e:
        return int(e.code or 0) if not isinstance(e.code, str) else 1
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
