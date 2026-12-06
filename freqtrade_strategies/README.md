# 🔥 M3 15분 골든크로스 — Freqtrade 이식판

- 2026-12-07 코디네이터 작업: 불장단타왕 SOXLUSDT 가상 매매의 🔥 M3 15분 골든크로스 규칙을 Freqtrade 2026.11 전략으로 그대로 옮김.
- 상태: 2026-12-07~ OKX 모의 계좌 ETH-USDT-SWAP · MU-USDT-SWAP 에서 상시 실행 (`okx_demo/run.py`, 격리 1배, 키는 .env.local 에서 환경 변수로) — 운영 방법·안전장치·비교는 위키 `docs/wiki/bulljang/freqtrade.md` '모의 운영'. 바이낸스 예시 설정(`config.example.json`)은 키 없는 dry-run 그대로. 원본 가상 장부(`kiwoom_trading/strategies/crypto_bulljang/`)·`rules.py`·`ACTIVE` 는 그대로임.
- 파일
  - `BulljangM3.py` — 전략 (`IStrategy`, `enter_tag` = `"M3"`)
  - `config.example.json` — 최소 설정 (dry_run, 선물, 격리 마진, 키 비움)
  - 대조 스크립트 `research/freqtrade_m3/compare.py`, 결과 `research/freqtrade_m3/RESULT.md`

## 1. M3 정의 (원본 `rules.M3` · `core.replay` 그대로)
| 항목 | 값 |
|---|---|
| 봉 | 바이낸스 USDT 무기한 SOXLUSDT 1분봉 → UTC 15분 단위로 묶은 15분봉 (신호), 체결은 1분봉 |
| 이동평균 | 15분봉 종가 SMA25 · SMA50 · SMA200 (단순 이동평균) |
| 진입 (롱만) | 15분봉 마감에 SMA25 > SMA50 이고 직전 봉 SMA25 ≤ SMA50, 종가 > SMA200, SMA200 > 20봉 전 SMA200, 15분봉 번호 ≥ 230 |
| 거르기 | 신호 종가 기준 손절폭 ≤ 0.05% 또는 > 8% 면 버림. 4시간 안 ±0.5% 같은 가격대에 이미 2번 들어갔으면 버림. 이평선 꼬임 거르기는 안 씀 |
| 체결 | 신호 15분봉을 마감하는 1분봉 다음 1분봉 시가. 그 시가가 손절선과 0.05% 안·8% 밖이면 진입 취소 |
| 손절 | 최근 15분봉 10개 저점 × 0.999. 1분봉 저가가 닿으면 손절가, 시가가 이미 아래면 시가 |
| 청산 | 진입 뒤 15분봉 종가 < SMA50 → 다음 1분봉 시가. 최대 14일 → 진입 14일 뒤 1분봉 시가 |
| 같은 봉 순서 | 종가 청산 대기(시가) → 봉 안 손절 |
| 수량 | 명목 = 잔고 × min(장부 레버리지, 2% ÷ 손절폭). 1배 장부·2배 장부, 시작 잔고 1,000 USDT |
| 비용 | 수수료 0.05%/쪽, 펀딩 8시간마다 |

## 2. 옮긴 방식
| 원본 | Freqtrade |
|---|---|
| 15분봉 지표·신호 | `informative_pairs` 로 15분봉을 받아 `m3_frame()` 이 계산, 15분봉을 마감하는 1분봉 줄(시작 +14분)에만 붙임 |
| 다음 1분봉 시가 진입 | `populate_entry_trend` 의 `enter_long` (Freqtrade 가 신호 봉 다음 봉 시가에 체결) |
| 진입 시가 손절폭 취소 · 같은 자리 세 번째 | `confirm_trade_entry` |
| 수량 | `custom_stake_amount` (Freqtrade 금액 = 증거금 = 명목 ÷ 레버리지) · `leverage` (`bulljang.book_leverage`) |
| 손절가 | `order_filled` 에서 신호 봉 손절가를 거래에 저장 → `custom_stoploss` 가 `stoploss_from_absolute` 로 그 값을 씀 |
| SMA50 이탈 · 14일 · 시가가 손절선 아래 | `custom_exit` (봉 시가에 판정, 손절보다 먼저) |
| 이익 실현(ROI) | 안 씀 (`minimal_roi = {}`) |

- 청산을 `populate_exit_trend` 대신 `custom_exit` 로 한 이유: Freqtrade 는 같은 봉에 진입 신호와 청산 신호가 겹치면 청산 신호를 버림. M3 는 보유 중 다시 골든크로스가 나면서 종가 < SMA50 일 수 있어 원본과 달라짐.
- 14일 청산을 ROI(−1) 대신 `custom_exit` 로 한 이유: Freqtrade 는 손절을 ROI 보다 먼저 봄. 원본은 14일째 봉 시가 청산이 먼저임.
- 15분봉을 1분봉에서 직접 묶지 않은 이유: 바이낸스 1분봉은 Freqtrade 가 최대 2,494개만 받음. SMA200(15분봉 200개 = 1분봉 3,000개)을 못 만듦.

## 3. 예시 설정과 페어
- 페어 `SOXL/USDT:USDT` (바이낸스 USDT 무기한). 기존 가상 장부가 읽는 시세가 바이낸스 `fapi` SOXLUSDT 라서 같은 출처로 맞춤. OKX 에는 SOXL 이 없음.
- `dry_run: true`, `trading_mode: futures`, `margin_mode: isolated`, 키 빈칸, `dry_run_wallet: 1000`, `max_open_trades: 1`, `fee: 0.0005`.
- `bulljang.book_leverage`: 1 = 1배 장부, 2 = 2배 장부. 원본은 두 장부를 한 번에 돌리지만 Freqtrade 는 봇 하나에 장부 하나라 두 장부를 보려면 설정을 둘로 나눠 따로 띄움.
- 바이낸스 선물은 시세표(ticker) 가격을 안 줘서 `entry_pricing`·`exit_pricing` 을 호가창(`use_order_book: true`, 1호가)으로 둠.
- 실행: 저장소 루트에서 `freqtrade trade -c freqtrade_strategies/config.example.json` (`strategy_path` 가 상대 경로).

## 4. 대조 결과 (2026-12-07)
- 같은 1분봉 64,799개(2026-10-22 15:01 ~ 12-06 14:59 UTC)로 원본 엔진과 Freqtrade 백테스트를 돌림. 표 전체는 `research/freqtrade_m3/RESULT.md`.
- 1배·2배 장부 모두 21건. 신호 시각·방향·진입가·청산 시각·청산 이유는 21건 모두 같음. 21건 중 16건은 청산가까지 같음.
- 손절로 끝난 5건은 청산가만 0.01 안에서 다름. Freqtrade 가 손절가를 가격 단위(0.01)로 올려 잡기 때문임 (예: 원본 41.6983 → Freqtrade 41.70).
- 원본이 거른 신호 1건(손절폭 8.4%)은 Freqtrade 도 안 들어감. 지금 가상 장부의 M3 실제 5건(11-30 ~ 12-03)은 표 17~21번과 같음.
- 갭 시험(`--gap-test`, 손절 1분봉 시가를 손절선 −1%로 바꾼 가짜 시세): 20건 모두 청산가까지 같음 → '시가가 손절선 아래면 시가 체결' 경로도 맞음.
- 성과 숫자는 옮김 확인용이 아니라서 적지 않음.

## 5. 옮기지 못한 부분 · 다른 부분
1. 손절가 올림: Freqtrade 는 손절가를 거래소 가격 단위로 올림(롱). 손절 체결가가 최대 0.01 높고, 저가가 원본 손절가와 올린 값 사이에서 멈추는 봉에서는 Freqtrade 만 손절됨 (이번 데이터 0건). 전략 쪽에서 끌 방법이 없음.
2. 두 장부 동시 운영 안 됨: 1배·2배 장부를 봇 두 개로 나눠야 함.
3. 2배 장부 강제청산: 원본은 진입가 × 0.505 에서 그 몫 증거금 전부 잃음으로 셈. Freqtrade 는 바이낸스 단계별 유지 증거금으로 청산가를 셈. 손절폭 상한 8% 라 둘 다 닿지 않지만 공식은 다름.
4. 펀딩: 원본 = 진입 명목 × 비율. Freqtrade = 표시 가격(mark) × 수량 × 비율. 대조 때는 표시 가격 시세가 없어 매시 1분봉 시가로 대신함. 금액이 조금 다르고 신호에는 영향 없음.
5. 잔고: Freqtrade 잔고에는 펀딩·수수료가 원본과 조금 다르게 쌓여 명목 ÷ 잔고가 0.001 정도 다를 수 있음.
6. 실시간(dry-run) 체결: 원본 장부는 1분봉 시가·고가·저가로 체결함. Freqtrade dry-run 은 몇 초마다 현재가로 시장가·손절을 판정해 체결가가 다를 수 있음. 원본과 같은 체결 규칙은 백테스트에서만 맞음.
7. 실시간 15분봉 출처: 백테스트는 1분봉을 묶은 15분봉(원본과 같음), 실시간은 바이낸스 15분봉(보통 같음, 1분봉이 빠진 구간은 다를 수 있음). 15분봉 번호 ≥ 230 조건은 Freqtrade 가 받은 15분봉(실시간 최대 499개) 첫 줄부터 셈.
8. 실시간 청산 시점: `custom_exit` 는 15분봉 마감 다음 1분 안에만 SMA50 이탈 청산을 냄. 그 1분 안에 주문이 안 나가면 다시 안 냄 (원본은 다음 1분봉 시가에 반드시 청산).
9. 이번 데이터에서 실제로 안 나와 대조 못 한 경로: 진입 시가 손절폭 취소, 14일 청산, 같은 자리 세 번째. 코드로만 옮김.
10. 원본에서 이미 꺼진 중단 규칙(연속 손절·하루·한 달 손실)은 옮기지 않음.

## 6. 설치·실행 주의점
- Python 3.13 가상환경에 `freqtrade==2026.11` 로 확인함 (uv: `uv venv ftenv --python 3.13` → `uv pip install --python ftenv/Scripts/python.exe freqtrade==2026.11`). 저장소 기본 Python 3.14 에는 안 깔아 봄.
- 대조 스크립트는 원본 엔진도 불러서 `duckdb`·`python-dotenv` 를 같은 가상환경에 더 깔아야 함.
- Windows 에서 Freqtrade 는 설정 파일을 cp949 로 읽음. 한글·이모지가 들어가면 시작이 안 됨 → 예시 설정은 영문·숫자만 둠. 한글을 넣으려면 `PYTHONUTF8=1` 로 실행.
- 데이터: `freqtrade download-data` 대신 기존 1분봉 캐시를 변환함 (바이낸스 과다 호출로 IP 가 막힌 적이 있어 받기를 줄임). Freqtrade 의 바이낸스 펀딩·표시 가격 시간봉은 1h 라 그 이름으로 저장해야 읽음.
- 백테스트도 바이낸스 종목 정보(exchangeInfo)를 한 번 읽어서 인터넷이 필요함.
- dry-run 확인: 2026-12-07 키 없이 1분 남짓 띄워 시작·종목 목록·전략 불러오기까지 정상 확인함. 주문 없음.

---
약어 풀이 — SOXL: Direxion Daily Semiconductor Bull 3X, 미국 반도체 지수를 하루 3배로 따라가는 ETF · ETF: Exchange Traded Fund, 거래소에서 사고파는 지수 펀드 · USDT: 테더, 1달러에 맞춘 코인 · UTC: 세계 표준시 (한국 시각 −9시간) · SMA: Simple Moving Average, 단순 이동평균 · ROI: Return On Investment, Freqtrade 의 보유 시간별 이익 실현 기준 · OKX: 코인 거래소 이름 · mark: 표시 가격, 거래소가 손익·펀딩 계산에 쓰는 기준 가격 · uv: 파이썬 패키지·가상환경 관리 도구
