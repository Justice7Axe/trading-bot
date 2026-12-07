"""⏸ 국장 매매 전부 멈춤 스위치 — .env.local 의 TRADING_HALT=1.

2026-11-29 사용자: "모든 매매를 멈추고 오로지 SOXL 선물 가상 매매만 불장단타왕 매매 전략으로 진행" (범위: 매매만 전부 멈추고 자료 수집은 유지).

켜져 있으면 (국장만 — 코인 strategies/crypto_align 은 이 스위치를 보지 않음):
- 실전(real.py)·🧪 수동 실전 계획(manual_plan.py)·키움 모의(paper.py)·매매별 가상 계좌·잔고 밖 가상·가상 장부(ledger.py) 의 새 매수 0
- 장중 스캐너(run_intraday)는 매매 신호 판정을 돌리지 않음 — 자료 수집(순위·1분봉·수급·프로그램·카페 종목)은 그대로
- 이미 들고 있는 보유는 원래 매도 규칙대로 끝까지 정리 (손절·익절·다음 날 09:00 등), 다 정리되면 장부가 조용히 멈춤
- 텔레그램: 매매 신호·포착 알림 없음, 아침 카드 한 줄, 정리 중 보유가 없으면 모의 리포트·성과 페이지 대신 '멈춤 중' 한 줄

끄려면 .env.local 에서 그 줄을 지우거나 TRADING_HALT=0 (다음 스캐너 시작 때 적용).
"""
import logging
import os
from datetime import date, timedelta
from typing import Optional

ENV_FLAG = "TRADING_HALT"
DECIDED = "사용자 11-29"
HALT_LINE = "⏸ 국장 매매 전부 멈춤(사용자 11-29) — 자료 수집만 · 코인 SOXL 🔥 불장단타왕 가상 매매만 진행"
SKIP_REASON = f"국장 매매 전부 멈춤 ({DECIDED}, TRADING_HALT)"

_env_loaded = False


def halted() -> bool:
    """TRADING_HALT 가 1·true·on·yes 면 True. .env.local 은 처음 한 번만 읽음 (이미 있는 환경변수가 먼저)."""
    global _env_loaded
    if not _env_loaded:
        _env_loaded = True
        try:
            from kiwoom_trading.common.daily_store import load_env
            load_env()
        except Exception:
            logging.exception("TRADING_HALT: .env.local 읽기 실패 — 환경변수만 봄")
    return os.getenv(ENV_FLAG, "").strip().lower() in ("1", "true", "on", "yes")


ACTIVE = ("ordered", "open", "selling")
BOOK_LABEL = {"수급 확인": "📕 상한가 풀림(수급 확인)", "수급 없이": "📕 상한가 풀림(수급 없이)",
              "돌파": "📕 상따 밖 돌파", "돌파·대장": "📕 상따 밖 돌파·대장", "강한 쪽": "📕 상따 밖 강한 쪽", "애프터 급락": "📕 상따 밖 애프터 급락",
              "카페 대장": "☕ 카페 테마 대장", "쿨라매기 돌파": "🏄 쿨라매기 돌파", "전황 11시": "📘 전황 11시", "10만 원": "💰 10만 원 계좌",
              "수급 애프터 눌림 종배": "🫳 수급 애프터 눌림 종배",
              "약세장 인버스(가상)": "5️⃣ 약세장 인버스(가상)", "5·10선 교차 인버스": "✂️ 5·10선 교차 인버스",
              "10분 반대 걸기": "↩️ 10분 반대 걸기"}


def open_counts(conn) -> dict[str, int]:
    """지금 정리 중인 국장 보유 건수 (장부별, 0 은 뺌). conn = screener.duckdb 연결."""
    out: dict[str, int] = {}
    q = [("키움 모의", "SELECT count(*) FROM paper_trades WHERE status IN ('ordered', 'open', 'selling') AND NOT coalesce(overflow, false)"),
         ("잔고 밖 가상", "SELECT count(*) FROM paper_trades WHERE status IN ('ordered', 'open', 'selling') AND coalesce(overflow, false)"),
         ("매매별 가상 계좌", "SELECT count(*) FROM paper_account_trades WHERE status IN ('ordered', 'open', 'selling')")]
    # 실전(real_trades)은 뺌: 11-15 부터 KIWOOM_REAL_TRADING=off 라 실전 실행기가 보유를 관리하지 않고, 남은 open 은
    # 11-23 🧪 수동 인버스 3분할 기록(상태 파일 done) 하나뿐 — 키움 실계좌에서 직접 확인할 일 (이 줄로 '정리 중'이 끝나지 않게 되는 것 막음)
    for label, sql in q:
        try:
            n = conn.execute(sql).fetchone()[0] or 0
        except Exception:
            n = 0
        if n:
            out[label] = n
    try:
        for book, n in conn.execute("SELECT book, count(*) FROM ledger_trades WHERE status = 'open' GROUP BY book ORDER BY book").fetchall():
            if n:
                out[BOOK_LABEL.get(book, f"📅 {book}" if book.startswith("일정 ") else f"가상 장부 {book}")] = n
    except Exception:
        pass
    return out


def open_line(conn) -> str:
    c = open_counts(conn)
    if not c:
        return "정리 중 보유 없음"
    return f"정리 중 보유 {sum(c.values())}건 (" + " · ".join(f"{k} {v}" for k, v in c.items()) + ") — 원래 매도 규칙대로 정리, 새 매수 없음"


def activity(conn, start: date, end: Optional[date] = None) -> int:
    """start~end(포함) 사이 국장 매수·매도가 일어난 건수 + 지금 보유 건수. 0 이면 그 기간 국장 매매가 없었던 것."""
    end = end or start
    stop = end + timedelta(days=1)
    n = 0
    for table in ("paper_trades", "paper_account_trades", "real_trades"):
        held = "status IN ('ordered', 'open', 'selling') OR" if table != "real_trades" else ""   # 실전 남은 open 기록은 open_counts 설명 참고
        try:
            n += conn.execute(f"""SELECT count(*) FROM {table}
                                  WHERE {held}
                                        (buy_ts IS NOT NULL AND buy_ts >= ? AND buy_ts < ?)
                                     OR (sell_ts IS NOT NULL AND sell_ts >= ? AND sell_ts < ?)""", [start, stop, start, stop]).fetchone()[0] or 0
        except Exception:
            pass
    try:
        n += conn.execute("""SELECT count(*) FROM ledger_trades
                             WHERE status = 'open' OR (buy_ts >= ? AND buy_ts < ?) OR (sell_ts IS NOT NULL AND sell_ts >= ? AND sell_ts < ?)""",
                          [start, stop, start, stop]).fetchone()[0] or 0
    except Exception:
        pass
    return n


def screener_activity(start: date, end: Optional[date] = None) -> Optional[int]:
    """screener.duckdb(잠겨 있으면 사본)를 읽어 activity. 못 읽으면 None (그러면 부르는 쪽은 예전처럼 동작)."""
    import duckdb
    from kiwoom_trading.common.daily_store import PROJECT_ROOT
    for path in (os.path.join(PROJECT_ROOT, "data", "screener.duckdb"), os.path.join(PROJECT_ROOT, "data", "screener_snapshot.duckdb")):
        if not os.path.exists(path):
            continue
        try:
            conn = duckdb.connect(path, read_only=True)
        except Exception:
            continue
        try:
            return activity(conn, start, end)
        finally:
            conn.close()
    return None
