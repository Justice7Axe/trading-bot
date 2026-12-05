"""일봉 일일 업데이트 진입점 (Windows 작업 스케줄러가 평일 20:00에 실행).

    .venv\\Scripts\\python.exe -m kiwoom_trading.ingestion.run_daily_update
    .venv\\Scripts\\python.exe -m kiwoom_trading.ingestion.run_daily_update --force   # 주말에도 실행

- 마지막 저장일 다음 날부터 오늘까지 채운다 (PC가 꺼져 있어 며칠 밀려도 자동 보충).
- 종목 마스터(신규 상장/상장폐지/상장주식수)도 함께 갱신된다.
- 외국인·기관 등 투자자별 순매수(그날 확정치, ka10066)를 investor_daily 에 저장.
- 코스피·코스닥·코스피200 지수 일봉·1분봉을 data/index.duckdb 에 저장 (index_collector).
- DuckDB가 다른 프로그램(DuckDB UI, DBeaver 등)에 잠겨 있으면 5분 간격으로 재시도.
- 완료 후 65기법 일일 리포트(오늘 포착/매수 대기/보유 중/오늘 청산)와 주도주 스크리너 다음날 관심 종목을
  텔레그램으로 전송, 실패 시 실패 알림 전송.
- 마지막으로 그날 매수 신호 감시 종목의 1분봉(KRX/통합/NXT)을 minute_ohlcv 에 저장.
- 금요일엔 맨 끝에 20:30 까지 기다렸다 전체 매매일지·성과 보고서(full_report, HTML+PDF)를 만들어 텔레그램 파일로 보냄.
- 로그: data/logs/daily_update_YYYYMMDD.log
"""
import argparse
import logging
import os
import sys
import time
from datetime import datetime, time as dtime

import duckdb

if __package__ is None or __package__ == "":
    sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from kiwoom_trading.common.config import KST
from kiwoom_trading.common.daily_store import DEFAULT_DB_PATH, PROJECT_ROOT
from kiwoom_trading.common.keep_awake import prevent_sleep_until_exit
from kiwoom_trading.common.telegram import send_telegram_message
from kiwoom_trading.ingestion.collectors import daily_krx_update


WEEKLY_REPORT_DAY = 4                 # 금요일 (월=0)
WEEKLY_REPORT_AT = dtime(20, 30)      # 일봉 업데이트 흐름이 일찍 끝나면 이 시각까지 기다렸다 만듦
LOCK_RETRY_COUNT = 6
LOCK_RETRY_WAIT_SECONDS = 300


def _setup_logging(now: datetime) -> str:
    log_dir = os.path.join(PROJECT_ROOT, "data", "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, f"daily_update_{now:%Y%m%d}.log")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(log_path, encoding="utf-8"), logging.StreamHandler()],
    )
    return log_path


def main() -> int:
    parser = argparse.ArgumentParser(description="일봉 일일 업데이트")
    parser.add_argument("--force", action="store_true", help="주말에도 실행")
    parser.add_argument("--no-telegram", action="store_true", help="텔레그램 전송 안 함")
    args = parser.parse_args()

    now = datetime.now(KST)
    log_path = _setup_logging(now)
    if now.weekday() >= 5 and not args.force:
        logging.info("주말이라 건너뜀")
        return 0

    logging.info("=== 일봉 일일 업데이트 시작 (로그: %s) ===", log_path)
    prevent_sleep_until_exit()  # 업데이트·리포트·1분봉 저장(약 15분) 중 절전 방지
    started = time.monotonic()
    for attempt in range(1, LOCK_RETRY_COUNT + 1):
        try:
            daily_krx_update.main([])
            break
        except duckdb.IOException as exc:
            if attempt == LOCK_RETRY_COUNT:
                logging.error("DB 잠김으로 실패 (%s회 시도): %s", attempt, exc)
                _notify_failure(args, f"DB 잠김으로 실패 ({attempt}회 시도). DuckDB UI/DBeaver 등을 닫아주세요.", log_path)
                return 1
            logging.warning("DB가 다른 프로그램에 잠겨 있음 → %s초 후 재시도 (%s/%s)", LOCK_RETRY_WAIT_SECONDS, attempt, LOCK_RETRY_COUNT)
            time.sleep(LOCK_RETRY_WAIT_SECONDS)
        except Exception as exc:
            logging.exception("일일 업데이트 실패")
            _notify_failure(args, f"{type(exc).__name__}: {exc}", log_path)
            return 1
    elapsed = (time.monotonic() - started) / 60
    logging.info("=== 완료 (%.1f분) ===", elapsed)

    # 외국인·기관 등 투자자별 순매수 (그날 확정치, 전 종목 약 10초)
    try:
        from kiwoom_trading.ingestion.collectors.investor_flow import update_today

        update_today()
    except Exception:
        logging.exception("투자자 수급 저장 실패")

    # 코스피·코스닥·코스피200 지수 일봉·1분봉 → data/index.duckdb (분석·검증용, 1분봉은 키움이 1년치만 줘서 매일 이어 받음)
    try:
        from kiwoom_trading.ingestion.collectors.daily_backfill import build_client
        from kiwoom_trading.ingestion.collectors.index_collector import update_index

        update_index(build_client())
    except Exception:
        logging.exception("지수 저장 실패")
    try:   # 🇺🇸 미국 지수(나스닥·다우·나스닥100·선물) 일봉 → index.duckdb us_daily (2026-10-27)
        from kiwoom_trading.common.us_market import backfill
        from kiwoom_trading.ingestion.collectors.index_collector import INDEX_DB

        backfill(INDEX_DB, rng="1mo")
    except Exception:
        logging.exception("미국 지수 저장 실패")

    # ⏸ 국장 매매 전부 멈춤 (2026-11-29 사용자, TRADING_HALT=1): 자료 수집은 그대로, 매매 후보 리포트는 안 보내고
    # 매매일지·성과 페이지는 그날 국장 매매(보유 정리 포함)가 없으면 '멈춤 중' 한 줄로
    from kiwoom_trading.common import halt
    halted = halt.halted()
    if not args.no_telegram and halted:
        logging.info("%s — 65기법·2️⃣ 저항 돌파 대상 리포트 안 보냄", halt.HALT_LINE)
    if not args.no_telegram and not halted:
        try:
            from kiwoom_trading.strategies.sixty_five.report import build_report

            send_telegram_message(build_report() + f"\n\n(일봉 업데이트 {elapsed:.0f}분 소요)")
        except Exception:
            logging.exception("65기법 리포트 생성/전송 실패")  # 수집은 성공했으므로 종료코드는 0
        try:
            from kiwoom_trading.screener.run_daily import build_daily_report

            text = build_daily_report()
            if text:                       # ⏹ 2026-12-05 2️⃣ 저항 돌파 접은 뒤엔 빈 글 → 안 보냄
                send_telegram_message(text)
        except Exception:
            logging.exception("주도주 스크리너 리포트 생성/전송 실패")

    # 오늘 매수 신호 감시 종목(전일 관심 + 장중 포착)의 1분봉 저장 (KRX / 통합 / NXT)
    try:
        from kiwoom_trading.ingestion.collectors.minute_collector import collect_minutes, watchlist_codes

        conn = duckdb.connect(DEFAULT_DB_PATH, read_only=True)
        try:
            trading_day = conn.execute("SELECT max(date) FROM daily_ohlcv").fetchone()[0]  # 자정을 넘겨 실행돼도 그날 기준
        finally:
            conn.close()
        codes = watchlist_codes(trading_day)
        if codes:
            saved = collect_minutes(codes, trading_day, ["KRX", "AL", "NX"])
            logging.info("감시 종목 1분봉 저장: %s종목, %s봉", len(codes), saved)
    except Exception:
        logging.exception("감시 종목 1분봉 저장 실패")

    # 오늘 포착 종목 복기표 (포착 시점 이후 차트상 수익 여부) — 1분봉 저장 뒤에 실행
    # 장중 종목 찾기를 끈 동안(run_intraday.DISCOVERY = False, 2026-10-25)은 포착이 없으므로 보내지 않는다
    from kiwoom_trading.screener.run_intraday import DISCOVERY
    if not args.no_telegram and DISCOVERY:
        try:
            from kiwoom_trading.screener.capture_review import build_capture_review

            send_telegram_message(build_capture_review())
        except Exception:
            logging.exception("포착 복기표 생성/전송 실패")

    # 오늘 모의투자 매매 타점 차트 (1분봉 + 매수·매도 자리) — 1분봉 저장 뒤에 만들어 텔레그램으로 파일 전송
    try:
        from kiwoom_trading.screener.paper_chart import write_chart

        path, n = write_chart(trading_day)
        logging.info("모의투자 타점 차트: %s (매매 %s건)", path, n)
        if n and not args.no_telegram:
            from kiwoom_trading.common.telegram import send_telegram_document

            send_telegram_document(path, f"📈 {trading_day:%m-%d} 모의투자 매매 타점 차트 ({n}건) — 받아서 브라우저로 여세요")
    except Exception:
        logging.exception("모의투자 타점 차트 생성 실패")

    quiet = False                         # ⏸ 멈춤 중이고 오늘 국장 매매(매수·매도·보유)가 하나도 없으면 True
    if halted:
        try:
            act = halt.screener_activity(trading_day)
            quiet = act == 0
            logging.info("⏸ 오늘(%s) 국장 매매·보유 %s건 → %s", trading_day, act, "매매일지·성과 페이지 대신 '멈춤 중' 한 줄" if quiet else "그대로 만듦")
            if quiet and not args.no_telegram:
                send_telegram_message(f"⏸ 국장 매매 멈춤 중(사용자 11-29) — {trading_day:%m-%d} 국장 매매·보유 없음, 매매일지·성과 페이지 생략 · 자료 수집만")
        except Exception:
            logging.exception("⏸ 오늘 국장 매매 건수 확인 실패 — 예전처럼 만듦")

    # 📓 매매일지 (2026-11-06 사용자 '매매일지를 보고 복기하면서 매매 전략을 개선') — 1분봉 저장 뒤, 금요일엔 주간 묶음도
    try:
        from kiwoom_trading.execution.journal import run_daily as write_journal

        if not quiet:
            write_journal(trading_day, send_tg=not args.no_telegram)
    except Exception:
        logging.exception("매매일지 작성 실패")

    # 📊 운용 성과 페이지 (2026-11-10 사용자 '1번' — 서태준 /performance 틀): 실전·모의 잔고 곡선·손익비·최대 낙폭·매매별
    try:
        from kiwoom_trading.execution.performance_page import write as write_performance

        if not quiet:
            ppath = write_performance(trading_day)
            if not args.no_telegram:
                from kiwoom_trading.common.telegram import send_telegram_document

                send_telegram_document(ppath, f"📊 {trading_day:%m-%d} 운용 성과 페이지 — 받아서 브라우저로 여세요")
    except Exception:
        logging.exception("운용 성과 페이지 생성 실패")

    # 모의투자 하루 복기 — 한도로 못 산 신호까지 같은 규칙으로 가상 매매 (1분봉 저장 뒤), paper_review 에 누적
    # ⏸ 멈춤 중엔 안 함 (못 산 신호 가상 매매도 매매)
    try:
        from kiwoom_trading.screener.paper_review import build_review, review
        from kiwoom_trading.screener.store import ScreenerStore

        if not halted:
            store = ScreenerStore()
            try:
                if review(store, trading_day) and not args.no_telegram:
                    send_telegram_message(build_review(store, trading_day))
            finally:
                store.close()
    except Exception:
        logging.exception("모의투자 복기 실패")

    # 📚 매주 금요일 20:30 전체 매매일지·성과 보고서 (HTML + PDF, '이번 주' 절 포함) → 텔레그램 파일 (2026-11-14 사용자 승인)
    if now.weekday() == WEEKLY_REPORT_DAY:
        try:
            wait = (datetime.combine(now.date(), WEEKLY_REPORT_AT, tzinfo=now.tzinfo) - datetime.now(KST)).total_seconds()
            if wait > 0:
                logging.info("주간 보고서: %s 까지 %.0f분 기다림", WEEKLY_REPORT_AT.strftime("%H:%M"), wait / 60)
                time.sleep(wait)
            from datetime import timedelta
            from kiwoom_trading.execution.full_report import run_weekly

            wact = halt.screener_activity(now.date() - timedelta(days=now.weekday()), now.date()) if halted else None
            if halted and wact == 0:      # ⏸ 이번 주 국장 매매·보유가 하나도 없으면 한 줄로
                logging.info("주간 보고서: %s — 이번 주 국장 매매 없음, 한 줄만", halt.HALT_LINE)
                if not args.no_telegram:
                    send_telegram_message(f"⏸ 국장 매매 멈춤 중(사용자 11-29) — 이번 주 국장 매매·보유 없음, 주간 매매일지·성과 보고서 생략")
            else:
                paths = run_weekly(now.date(), send=not args.no_telegram)
                logging.info("주간 보고서: %s", ", ".join(paths))
        except Exception:
            logging.exception("주간 보고서 생성·전송 실패")
            if not args.no_telegram:
                send_telegram_message("⚠️ 주간 매매일지·성과 보고서 만들기 실패 — 로그 확인 (daily_update 로그)")
    return 0


def _notify_failure(args: argparse.Namespace, reason: str, log_path: str) -> None:
    if not args.no_telegram:
        send_telegram_message(f"⚠️ 일봉 일일 업데이트 실패\n{reason[:500]}\n로그: {log_path}")


if __name__ == "__main__":
    sys.exit(main())
