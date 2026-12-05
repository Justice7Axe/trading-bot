---
name: bulljang
description: Ellie trading 🔥 불장단타왕 SOXLUSDT 선물 가상 매매 (2026-11-29~, 지금 도는 유일한 매매) — 불장단타왕 채널 기법 10개 + 과거 차트에서 찾은 M3 15분 골든크로스(B1 분봉 VWMA100 밟기·B3 급락 반등·B4 ㄴ자·B5 권총 눌림·B6 1시간 RSI 바닥+5분봉 50선·B10 거래량 터질 때·B11 투매 거래량 바닥·B12 박스 끝단·S1 1시간 VWMA100 저항 숏·X1 5분봉 50선·VWMA100 돌파 · M3 15분봉 25·50 골든크로스)를 바이낸스 공개 시세로 기법별 1,000 USDT 1배·2배 가상 장부에 돌림. 1분봉 재생 엔진, 체결 규칙, 공통 원칙(2% 위험 수량·손익비 3, 연속 손절 중단은 11-30 끔), 2배 강제청산, 텔레그램·일지·리포트, 시험·확인 방법. 불장단타왕·SOXL 선물·코인 가상 매매를 묻거나 상태 확인·수정·재실행할 때 사용.
---

# 🔥 불장단타왕 SOXLUSDT 선물 가상 매매

- ⏹ 국장 쪽 2026-12-05 사용자 '손실낸 22개 매매 모두를 빼줘': 🪃 급락 반등(모의 22건 −130,131원) 접음 — `run_intraday` 가 `CrashWatcher` 를 안 돌리고 모의·🧾 새 매수 0 (`common/retired.py`). 🌀 프랙탈 바닥은 끝난 기록이 없어 그대로. 코인 🔥 M3 15분 골든크로스와는 무관.
- 결정: 2026-11-29 사용자 "모든 매매를 멈추고 오로지 SOXL 선물 가상 매매만 불장단타왕 매매 전략으로 진행" → '코드로 옮길 수 있는 기법 전부, 기법별 장부', '기법별 1,000 USDT · 1배·2배 두 잔고'.
- **2026-11-30 사용자 '이제 부터는 M3 15분 골든크로스 으로만 해줘' → 새 진입은 🔥 M3 15분 골든크로스만** (`rules.ACTIVE = {"M3"}`, 나머지 10기법 `paused` = 새 진입 안 함, 들고 있던 포지션은 규칙대로 청산·장부·리포트 표는 그대로). 다시 켜려면 `ACTIVE` 에 코드 추가 (사용자 말 있을 때만).
- 2026-11-30 사용자 '응' → 🔥 M3 15분 골든크로스 장부 추가 (채널 기법 아님, SOXL 05-15~11-30 과거 차트 840조합에서 고름, `research/edge_search/ma_long_1m.py` 와 같은 매매 82건 확인). 규칙: 15분봉 SMA25 가 SMA50 위로 넘음 & 종가 > SMA200 & SMA200 20봉 전보다 높음 → 롱, 손절 15분봉 10개 저점 −0.1%, 15분봉 종가 SMA50 아래면 청산, 최대 14일. 이평선 꼬임 거르기 안 씀(찾을 때와 같게).
- 원본 문서: `docs/lectures/bulljang_trading_strategy.md` (채널 기법 B1~B14·원칙). **기법별 숫자 규칙 표·정의값은 위키 `docs/wiki/bulljang/README.md` '🔥 SOXLUSDT 가상 매매' 절** — 규칙을 바꾸면 이 스킬·위키·`rules.py` 를 같은 PR 에서 고침.
- 실제 주문 없음. 바이낸스 USDT 무기한 공개 시세(`fapi/v1/klines` 1분봉·`fundingRate`)만 읽음. 계정·API 키 없음.
- 사용자 원칙: 결과는 실제 가상 매매 건으로만 보고(백테스트 근거로 규칙 바꾸자고 하지 않음), 20~30건 쌓이기 전 규칙 변경 제안 금지 (메모리 `backtest-trust-1110`·`executor-role`).

## 코드
- `kiwoom_trading/strategies/crypto_bulljang/core.py` — 1분봉 캐시(`data/crypto_paper/bulljang_SOXLUSDT/klines_1m.csv`, 최근 45일), `Context`(1분봉 → 3·5·15·60·240분봉, `at(m,k)` = 1분봉 k 시점에 이미 끝난 m분봉 번호, `closes(m,k)`), 지표(SMA25·50·200·VWMA100·거래량 평균·RSI14), 장부 `State`/`Book`/`Position`, 재생 `replay(ctx, st, rates)`.
- `rules.py` — 기법 클래스 `signal(ctx,k)`·`manage(ctx,k,pos)`, `RULES` 목록, 각 `summary` 에 (문서)/(정의) 표시.
- `live.py` — `run()`: 캐시 이어 받기 → 지난번 다음 1분봉부터 재생 → `trades.csv`·`state.json` 저장 → 진입·일부 청산·청산·중단만 텔레그램 한 통 → 리포트 HTML → 00:00 UTC(한국 09:00) 넘은 첫 실행에서 끝난 날 일지·기법별 표 텔레그램 + 리포트 파일. `--check N` = 최근 N일을 새 장부로 돌려 기법별 신호 수만 출력(확인용, 저장·알림 없음).
- `report.py` — `data/reports/crypto_bulljang_SOXLUSDT.html`(기법별 표·5분봉 차트·매매 목록·규칙 표, 게시 안 함), 일지 `docs/journal/crypto/bulljang-SOXLUSDT-YYYY-MM-DD.md`. 다시 만들기 `python -m kiwoom_trading.strategies.crypto_bulljang.report [YYYY-MM-DD] [--send]`.
- 실행: 새 예약 작업 없음. 작업 `EllieTrading_CryptoAlign`(15분마다 :00:40, WakeToRun)이 부르는 `crypto_align.live.main` 끝에서 `crypto_bulljang.live.run` 을 부름. 메인 폴더 코드를 돌리므로 머지 뒤 메인 폴더 `git pull` 필요.

## 체결·재생 규칙
- 1분봉 하나씩 시간 순서대로, 기법마다: ① 종가 청산 대기 → 이 봉 시가 청산 ② 펀딩(이 봉 시작 = 펀딩 시각, 그 전부터 보유) ③ 진입 대기 → 이 봉 시가 진입(시가가 손절선과 0.05% 안·8% 밖이면 취소) ④ 봉 안 손절(강제청산) 먼저 → 익절(가까운 목표부터) ⑤ 봉 마감 종가 청산 판정(`manage`·최대 보유 시간) ⑥ 봉 마감 새 신호(보유 없음·이 봉 청산 없음·중단 아님) → 공통 거르기 → 다음 봉 시가 대기.
- 큰 시간봉 기법은 그 시간봉이 끝나는 1분봉에서만 판정. 작업이 늦게 돌거나 PC 가 꺼졌다 켜져도 같은 결과 (시험 `test_chunked_replay_equals_full_replay`).
- 손절 체결가 = min(시가, 손절가)(롱), 익절 = max(시가, 목표가)(롱). 숏은 반대.

## 공통 원칙 (정의값)
- 수량: 명목 = 잔고 × min(레버리지, 2% ÷ 손절폭). 1배 잔고(레버리지 1)·2배 잔고(레버리지 2).
- 손익비 ≥ 3 거르기: 문서 목표가 있는 기법(B3·B4·B6·B10·B12)만. 분할 매수 → 한 번에(단순화). 목표 없는 기법(B5·B11·S1) 익절 1·2·3·4R 25%씩. 부분 익절 뒤 손절선 그대로.
- ~~기법별 하루(00:00 UTC) 손실 매매 3번 연속 → 그날 중단. 하루 −10%·한 달 −30% → 중단.~~ **2026-11-30 사용자 지시로 끔** (텔레그램 'soxl 매매는 계속해줘 쉬지 말고' → `core.py` STREAK_HALT=10**9·DAY_LOSS_HALT=MONTH_LOSS_HALT=−1.01, 예전 값 3·−10%·−30%).
- 같은 자리(±0.5%, 4시간 안) 세 번째 진입 안 함. 5분봉 SMA25·50·200·VWMA100 차이 ≤ 0.5% 면 이평선 기법(B1·B4·B5·B6·X1) 쉼.
- 비용: 수수료 0.05%/쪽, 펀딩비 8시간마다. 2배 강제청산: 청산가 = 진입가 × 0.505(롱)·1.495(숏), 넘으면 2배 잔고는 그 증거금 전부 잃음.

## 시험·확인
- `python -m tests.test_crypto_bulljang` — 진입(다음 봉 시가)·익절·손절 먼저·갭 손절·숏 사다리·부분 익절 뒤 손절·종가 청산·시간 끝·2배 강제청산·연속 손절에도 안 멈춤(11-30)·펀딩·같은 자리 세 번째·손익비 거르기·조각 재생 = 한 번에 재생·기법별 신호 10개·이평선 꼬임·🪜 새 진입 멈춤.
- `python -m kiwoom_trading.strategies.crypto_bulljang.live --check 2` — 최근 2일 신호 수 (확인용, 성과 주장 금지).
- 로그 `data/logs/crypto_align_YYYYMM.log`, `data/logs/crypto_align_task.log`.

## 한계
- 문서 숫자가 없는 자리는 정의값(위키 표에 표시). 3분봉·15분봉 일부는 5분봉으로 단순화(B4·B11). 문서 '쉬는 날(주말·횡보장·이벤트 전)'은 안 넣음.
- 못 옮긴 기법: B2 이슈 첫 눌림·B7~B9 일봉·B13 숏스퀴즈·B14 순납매, 숏 기법 중 다이버전스·매물대·청산맵·주말 갭.
- 알림은 작업 주기(15분) 만큼 늦을 수 있음 (체결 시각·가격은 1분봉 기준 정확).

---
약어 풀이 — SOXL: Direxion Daily Semiconductor Bull 3X, 미국 반도체 지수를 하루 3배로 따라가는 ETF · USDT: 테더, 1달러에 맞춘 코인 · VWMA: Volume Weighted Moving Average, 거래량 가중 이동평균 · RSI: Relative Strength Index, 과매수·과매도 지표 · SMA: Simple Moving Average, 단순 이동평균 · UTC: 세계 표준시 (한국 시각 −9시간) · R: 1회 손절폭 한 칸 · ETF: Exchange Traded Fund, 거래소에서 사고파는 지수 펀드
