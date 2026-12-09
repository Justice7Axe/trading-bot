---
name: index-prevhigh
description: Ellie trading 🚪 지수 전일 고가 돌파 — 키움 실계좌 실전 주문 (2026-12-07 사용자 직접 지시, 12-08~). 전날 코스피 60일선 위면 KODEX 삼성전자SK하이닉스채권혼합50(0177N0, 12-09~; 12-08 KODEX 200TR, 그 전 KODEX 200)만, 아니면 KODEX 인버스(114800)만, 전 거래일 KRX 정규장 고가를 뚫으면 계좌 총평가(추정예탁자산) 100% 매수(12-08 사용자, 처음 30%). 손절 −2%, +3% 뒤 고점 −1% 트레일링, 익절 없음, 날 넘겨 보유. KIWOOM_REAL_TRADING=off·TRADING_HALT 와 따로, 자체 스위치 INDEX_PREVHIGH_REAL. 이 매매 규칙·상태·실전 기록 확인·수정을 물을 때 사용.
---

# 🚪 지수 전일 고가 돌파 (실전)

위키 `docs/wiki/index-prevhigh/README.md` 와 함께 고침. 규칙을 바꾸면 이 문서·위키·`docs/wiki/playbook.md` 를 같은 PR 에서 고침.

## 0. 지금 상태 (2026-12-07)
- **🔴 실전 주문** — 사용자 "이 매매만 실전 주문". 전역 실전 중지(`.env.local` `KIWOOM_REAL_TRADING=off`)·⏸ 국장 매매 멈춤(`TRADING_HALT=1`)을 무시하고 돎. 12-08 07:50 스캐너부터.
- 스위치 `.env.local` `INDEX_PREVHIGH_REAL=on` (지금 on). off·없음이면 새 매수 안 함, 손절·트레일링 매도는 계속 (보유 없으면 실행기도 안 만듦). 텔레그램 '실전 쉼' 도 새 매수만 멈춤. 실전 자동 멈춤(5연패·주 −3%)은 적용 안 하고 셈에도 안 넣음.
- ⚠️ 12-07 조회 때 실계좌 추정예탁자산·주문 가능 금액 0원 → 입금 전에는 신호가 와도 "1주도 못 삼" 알림만.
- 실행 담당 역할(메모리 executor-role) — 숫자를 먼저 바꾸자고 하지 않음. 답변·텔레그램에서 백테스트 숫자를 근거로 내세우지 않음(메모리 backtest-trust-1110).

## 1. 규칙 — `kiwoom_trading/strategies/index_prevhigh/live.py`
| 정의값 | 값 | 뜻 |
|---|---|---|
| `UP_CODE`·`DOWN_CODE` | 0177N0 · 114800 | KODEX 삼성전자SK하이닉스채권혼합50(12-09 사용자 지정, 12,365원 — 절반 채권이라 움직임은 삼성전자·하이닉스의 약 절반) · 같은 날 잠깐 SOL AI반도체TOP2플러스 0167A0 — 그 전 KODEX 200TR 278530(12-08), 처음 KODEX 200 069500 · KODEX 인버스 (이 둘만 주문, `ALLOWED_CODES`) |
| `MA_DAYS` | 60 | 전 거래일 코스피 종가 > 그날 포함 60일 평균 → 상승장(KODEX 삼성전자SK하이닉스채권혼합50), 같거나 아래 → 하락장(KODEX 인버스) |
| `STALE_DAYS` | 7 | 전 거래일이 7일 넘게 앞이면 자료가 낡았다고 보고 그날 안 삼 |
| 빠진 거래일 확인 | — | 코스피 일봉 마지막 날과 오늘 사이 평일에 KODEX 인버스 KRX 1분봉이 있으면(= 코스피 자료가 빠짐) 판정 안 하고 새로 안 삼, 1분마다 다시 읽음 (`_later_trading_day`, 12-08 오류: 키움 일봉 실패 → index.duckdb 에 12-07 없어 12-04 고가 1,256원으로 삼) |
| 전일 고가 | — | 전 거래일 KRX 1분봉 09:00~15:30(15:30 단일가 봉 포함) 고가 최고 (`prev_high`) |
| `OPEN`·`END` | 09:00 · 15:20 | 매수·매도 감시 시간 |
| `SIZE` | 1.00 | 계좌 총평가(`RealClient.total_eval`) × 100% (12-08 사용자 "비중을 100%로", 처음 30%), 주문 가능 금액(`cash`) 안에서 |
| ① 갭 돌파 실패 (`_gap_fail_step`, `GAP_LOOK_UNTIL` 09:05 · `FAIL_UNTIL` 09:30) | — | 판정 ETF 시가(첫 체결)가 전일 고가 위였는데 09:30 전에 현재가가 전일 고가 이하 → 들고 있으면 시장가 매도, 그날 그 ETF 안 삼 → 반대 ETF(인버스↔200TR) 총평가 100% 매수, 하루 한 번 (12-08 사용자) |
| `LIMIT_UP`·`FILL_WAIT_SEC` | 1% · 120초 | 현재가 +1% 지정가(호가 올림·상한가 자름), 2분 미체결 남은 수량 취소 |
| `RETRY_GAP_SEC` | 60 | 매수 실패·미체결은 1분 뒤 한 번만 다시, 매도 실패는 1분마다 |
| `STOP` | 0.02 | 평균 체결가 −2% 손절 |
| `TRAIL_ON`·`TRAIL` | 0.03 · 0.01 | 최고가 ≥ 체결가 +3% 이면 기준 = max(체결가 × 0.98, 최고가 × 0.99) (`stop_level`) |

- 매수: 09:00~15:20 KRX 현재가 > 전일 고가 → 바로 (갭 상승이면 첫 확인). 종목마다 하루 한 번, 들고 있는 종목은 또 안 삼. 다른 종목은 그날 판정이 허락하면 삼 (KODEX 200 보유 중 하락장이 된 날 KODEX 인버스 가능 → 두 종목 동시 보유 가능).
- 매도: 손절·트레일링만. 익절 없음, 다음 날 09:00 강제 매도 없음, 시장 판정이 바뀌어도 그대로 들고 감. 다음 날 첫 확인에서 이미 기준 아래면 바로.
- 최고가: 확인 때 KRX 현재가, 체결 다음 거래일부터 그날 KRX 고가(`Quote.high`)도. 상태 파일 `positions[코드].peak`, `real_trades.peak` 에도 적음.
- 계좌 총평가: `RealClient.total_eval()` = kt00004 `prsm_dpst_aset_amt`(추정예탁자산), 0 이면 `cash()` + kt00018 `tot_evlt_amt`.
- 팔 수량 = min(산 수량, 계좌 보유, 계좌 보유 − 매수 전 보유 `baseline_qty`).

## 2. 안전장치·기록
- 상태 파일 `data/index_prevhigh/state.json` (git 제외): `positions`(종목별 status sending/ordered/retry/open/unknown, 체결가·수량·peak·exit), `done`(날짜별 그날 산·건너뛴 종목), `noted`(그날 한 번만 보낸 알림), `history`(끝난 50건).
- 'sending' 에서 꺼졌으면 재시작 때 unknown + '확인 필요' 알림, 다시 안 보냄. 전날 체결 확인 못 한 ordered 도 unknown. unknown 은 다음 거래일 09:00 에 계좌 보유 − 매수 전 보유 만큼 시장가 매도(체결가를 몰라 트레일링 못 함).
- `real_trades` kind `지수 전일 고가 돌파`(`real.INDEX_PH_KIND`), id `IPH-YYYYMMDD-종목`(재주문 b). `real.SELF_MANAGED_KINDS` 로 `RealTrader.actives`·`auto_stop_reason` 에서 뺌, `PLAYS` 에 이름표(익절 None, 손절 0.02) → `REAL_OFF` 라 신호로는 안 삼. `ETF_CODES` 에 069500 추가(비용 0.05%).
- 스캐너 연결: `run_intraday.main` 이 🧪 수동 계획 뒤에 `index_prevhigh.load_runner` → `manual` 튜플에 붙임 (1분 `run_once` + 5초 `wait_tick`, 아침 카드 `card_line`, '멈춰' 때 보유 경고).
- 시험: `.venv\Scripts\python.exe tests\test_index_prevhigh.py` (가짜 클라이언트·시세, 실주문 없음).

## 3. 기록 (사용자 요청 백테스트, 12-07 — 근거로 내세우지 않음)
1천만 시작, 비용 0.05%. 처음 규칙(+2%/−1%/다음 날 09:00): 한 달 하락장 21일 인버스 10건 5승 +2.15% (KODEX 200 보유 +3.87%), 1년 140건 67승 +13.2% (KODEX 200 92건 +104.8만·인버스 48건 +27.2만, KODEX 200 보유 +39.1%).
트레일링 비교 1년/뒤 반년/한 달: 지금 규칙 +29.5%(103건 55승)/+11.2%/+2.4% · 고정 +3/−2 +25.7/+11.6/+1.9 · 고정 +2/−1 +13.2/+4.3/+2.2 · 처음부터 고점 −1~−2.5% 트레일링 +7~21%.
