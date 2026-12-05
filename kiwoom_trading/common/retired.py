"""⏹ 접은 매매 목록 — 새 매수(실전·키움 모의·잔고 밖 가상·🧾 매매별 가상 계좌·🟣 가상 장부)를 받지 않는 매매.

2026-12-05 사용자 '손실낸 22개 매매 모두를 빼줘':
2026-10-16 부터 기록된 실제 결과(실전 + 모의 + 가상) 합계가 손실인 매매 22개를 모두 뺌.
근거: 기록된 658건을 다시 돌려 보니 수익 난 10개 매매만 남긴 쪽이 10만·1천만 계좌, 앞·뒤 기간 모두 전부 남긴 쪽보다 나았음.

- 새 매수만 막음. 이미 들고 있는 보유는 각 매매의 원래 매도 규칙(손절·익절·최저가 이탈·다음 날 09:00 등)대로 끝까지 정리함.
- 🐢 터틀 돌파 단위 추가·R6 추가 매수 같은 '추가 매수'도 새 매수라 막음.
- 다른 매매가 함께 쓰는 감시(☕ 카페 👑 테마 1등 기록, 📕 홍인기 '수급 확인' 장부 등)는 그대로 돌고, 접은 매매의 매수만 막힘.
- 코드는 지우지 않음. 다시 켜려면 아래 목록에서 그 줄을 빼면 됨 (사용자 말이 있을 때만).

이 모듈은 strategies 를 불러오지 않음 (순환 import 방지) — 종류 문자열은 각 strategies/*/live.py 의 KIND·BOOK 과 같아야 함
(tests/test_retired.py 가 맞는지 확인).
"""
import logging

DECIDED = "2026-12-05 사용자 '손실낸 22개 매매 모두를 빼줘'"
SKIP_REASON = f"접은 매매 — 실제 기록 합계 손실 ({DECIDED})"

# 신호 종류 (paper_trades·paper_account_trades·real_trades 의 kind) → 보여 줄 이름
RETIRED_KINDS: dict[str, str] = {
    "카페 테마 대장": "☕ 카페 테마 대장",                 # strategies/cafe_leader KIND (모의·🧾)
    "돌파 후 눌림": "🎯 돌파 후 눌림",                      # screener/intraday_signals
    "장 초 공통점": "🧭 장 초 공통점",                      # strategies/early_nine KIND
    "📕 상한가 풀림": "📕 홍인기 상한가 풀림 (실전에서 쓰던 이름 없는 버전)",   # strategies/hong_limitup HONG_KIND
    "주도주 모양": "🎯 주도주 모양",                        # strategies/leader_shape KIND
    "지지 반등": "🎯 지지 반등",                            # screener/intraday_signals
    "저항 돌파": "2️⃣ 저항 돌파",                            # strategies/resistance_retest RETEST_KIND
    "하이킨아시 30분": "🕯 하이킨아시 30분",                # strategies/heikin_ashi KIND_M
    "[디앤서] 종가 재돌파": "🌙 종가 재돌파",               # strategies/danswer/rebreak KIND
    "급락 반등": "🪃 급락 반등",                            # strategies/crash_rebound KIND
    "시가 탈환": "🔁 시가 탈환",                            # strategies/premarket_reclaim KIND
    "역행 강세 종가": "4️⃣ 역행 강세 종가",                  # strategies/contra_close KIND
    "터틀 돌파": "🐢 터틀 돌파",                            # strategies/turtle KIND
    "주도주 신고가": "6️⃣ 주도주 신고가",                    # strategies/regime_plays NEWHIGH_KIND
    "인버스 갭": "🎯 인버스 갭",                            # strategies/inverse KIND
    "켈 수축 30분": "📈 켈 수축 30분",                      # strategies/kell_squeeze KIND_M
}

# 🟣 가상 장부 이름 (ledger_trades.book) → 보여 줄 이름
RETIRED_BOOKS: dict[str, str] = {
    "카페 대장": "☕ 카페 테마 대장 (가상 장부)",            # strategies/cafe_leader BOOK
    "강한 쪽": "📕 홍인기 상따 밖 · 강한 쪽",               # strategies/hong_styles BOOKS
    "돌파": "📕 홍인기 상따 밖 · 돌파",
    "애프터 급락": "📕 홍인기 상따 밖 · 애프터 급락",
    "수급 없이": "📕 홍인기 상한가 풀림 (수급 없이)",       # strategies/hong_limitup BOOKS
    "쿨라매기 돌파": "🏄 쿨라매기 돌파",                    # strategies/qullamaggie BOOK
    "10만 원": "💰 10만 원 계좌",                           # execution/small BOOK (2026-10-27 부터 꺼져 있음)
}


def kind_retired(kind: str) -> bool:
    return kind in RETIRED_KINDS


def book_retired(book: str) -> bool:
    return book in RETIRED_BOOKS


def clear_for_tests() -> None:
    """시험 전용 — 접은 매매도 코드는 남아 있으므로 그 규칙 시험(tests/test_turtle 등)을 돌릴 때 목록을 비움. 운영 코드에서는 부르지 않음."""
    RETIRED_KINDS.clear()
    RETIRED_BOOKS.clear()


def drop(items: list, where: str) -> list:
    """(code, name, source, Signal) 목록에서 접은 매매 신호를 빼고 돌려줌 (뺀 것은 로그만, 알림 없음)."""
    if not items:
        return items
    keep = [x for x in items if not kind_retired(x[3].kind)]
    if len(keep) != len(items):
        logging.info("%s 매수 안 함 (%s) %s건: %s", where, SKIP_REASON, len(items) - len(keep),
                     ", ".join(f"{x[1]} {RETIRED_KINDS[x[3].kind]}" for x in items if kind_retired(x[3].kind)))
    return keep
