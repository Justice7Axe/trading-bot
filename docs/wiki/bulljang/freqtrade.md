# 🔥 M3 15분 골든크로스 Freqtrade 이식·운영 메모 (2026-12-07~)

- 무엇: 🔥 M3 15분 골든크로스 규칙을 Freqtrade 2026.11 전략으로 그대로 옮김. 원본 가상 장부·`rules.py`·`ACTIVE`·`OKX_ACTIVE` 는 안 바꿈.
- 2026-12-07 오너 "ETH로 Freqtrade 모의 매매 나란히 돌려봐" · "MU도 Freqtrade로 같이 돌려봐" → OKX 모의 계좌 ETH-USDT-SWAP · MU-USDT-SWAP 에서 상시 실행 (아래 '모의 운영').
- 어디
  - 전략 `freqtrade_strategies/BulljangM3.py` (`enter_tag` = `M3`), 예시 설정 `freqtrade_strategies/config.example.json` (dry_run·선물·격리 마진·키 없음, 페어 바이낸스 `SOXL/USDT:USDT` = 원본 시세 출처)
  - 설명·옮기지 못한 부분 전체 `freqtrade_strategies/README.md`
  - 대조 `research/freqtrade_m3/compare.py`, 결과 표 `research/freqtrade_m3/RESULT.md`
- 같은 점: 같은 1분봉(10-22 ~ 12-06)으로 원본 엔진과 Freqtrade 백테스트 둘 다 21건. 신호 시각·방향·진입가·청산 시각·청산 이유 21건 모두 같음, 16건은 청산가까지 같음. 1배·2배 장부 둘 다 같음. 가짜 갭 시세로 '시가가 손절선 아래면 시가 손절'도 같음.
- 다른 점
  - 손절 5건 청산가가 0.01 안에서 다름 — Freqtrade 가 손절가를 가격 단위로 올림. 전략에서 못 끔.
  - 1배·2배 장부는 봇 두 개로 나눠야 함. 2배 강제청산 공식·펀딩 금액 공식이 다름 (신호에는 영향 없음).
  - 실시간(dry-run)은 몇 초마다 현재가로 체결·손절을 판정해 원본 1분봉 체결과 다를 수 있음. 원본과 같은 체결은 백테스트만.
  - 바이낸스 1분봉은 Freqtrade 가 최대 2,494개만 받아 15분봉을 보조 시간봉으로 따로 받음.
  - 진입 시가 손절폭 취소·14일 청산·같은 자리 세 번째는 이번 데이터에 안 나와 코드로만 옮김.
- 원칙: 대조는 옮김 확인용. 성과 숫자로 규칙을 바꾸자고 하지 않음.

## 모의 운영 (2026-12-07~)

### 무엇을 돌리나
| 항목 | 값 |
|---|---|
| 종목 | ETH-USDT-SWAP · MU-USDT-SWAP (종목마다 봇 하나). BTC 는 안 건드림 |
| 계좌 | 기존 okx_bulljang 과 같은 OKX 모의 계좌. 포지션 모드(롱/숏)는 안 바꿈 |
| 마진·레버리지 | 격리(isolated) 1배. 기존 봇은 교차(cross) 3배 |
| 몫·수량 | `available_capital` 1,000 USDT (+ 닫힌 매매 손익), 명목 = 몫 × min(1, 2% ÷ 손절폭) = 기존 M3 1배 장부와 같은 공식 |
| 주문 | 실제 모의 주문(`dry_run: false`), 시장가 진입·청산, 손절은 거래소 손절(`stoploss_on_exchange`, 최근가 기준) |
| 코드 | 실행기 `freqtrade_strategies/okx_demo/run.py`, 설정 `config.okx_demo.json`(공통)·`config.eth.json`·`config.mu.json` (키 없음) |
| 장부·로그 | `data/okx_demo/freqtrade_<종목>/` — `tradesv3.sqlite`(거래 기록)·`freqtrade.log`·`run.log`, 예약 작업 출력 `data/logs/freqtrade_okx_<ETH·MU>.log` (data/ 라 커밋 안 함) |
| FreqUI·REST API | 127.0.0.1 만, ETH 8091 · MU 8092, 아이디 `FREQTRADE_API_USER`(기본 ellie)·비밀번호 `FREQTRADE_API_PASSWORD` (.env.local) |
| 텔레그램 | Freqtrade 텔레그램은 끔 (봇 토큰을 같이 쓰면 다른 세션 메시지를 빼앗음). 알림은 하루 한 번 비교 리포트로 |

### 같은 MU 를 두 봇이 쓰는데 안 섞이는 이유 (2026-12-07 모의 계좌에서 확인)
1. OKX 는 같은 종목이라도 교차·격리 포지션을 따로 둠 — MU 교차 롱 0.01 + 격리 롱 0.01 을 함께 열자 포지션 두 줄(`mgnMode` cross·isolated)로 잡혔고, 격리만 닫아도 교차는 그대로였음.
2. 기존 봇 주문·청산·손절은 모두 `tdMode=cross` 와 자기 주문 번호(`bj…`)·손절 번호만 다룸 (`okx_bulljang/live.py` `TD_MODE`, `_cl`, `place_stop`·`cancel_algo`·`get_algo`).
3. Freqtrade 가 MU 격리 롱 레버리지를 1로 바꿔도 교차 롱·숏 3배는 그대로 (`leverage-info` 로 전후 확인). Freqtrade OKX 는 레버리지를 `mgnMode=isolated`·`posSide` 로만 바꾸고 포지션 모드는 건드리지 않음.
4. 고친 것: 기존 봇 `reconcile()` 이 종목 전체 포지션을 더해 Freqtrade 격리 포지션을 '장부 밖 포지션'으로 경고했음 → 교차 포지션만 셈 (감시 코드만, 매매 규칙 변경 아님, 시험 `test_reconcile_ignores_isolated_freqtrade_position`).
5. Freqtrade 쪽: 포지션을 종목 이름 하나로 묶어 읽는 곳(지갑 수량 확인·청산가)이 교차 포지션을 읽으면 남의 주문을 자기 거래로 붙이는 복구 경로를 탈 수 있음 → 실행기가 포지션·펀딩 내역을 격리만 남기게 거름 (`isolated_only`·`isolated_funding`).

### 안전장치
- 키: .env.local `OKX_DEMO_API_KEY`·`OKX_DEMO_SECRET`·`OKX_DEMO_PASSPHRASE` 만 읽어 환경 변수(`FREQTRADE__EXCHANGE__KEY` 등)로 넘김. 설정 파일에 키 없음, 실전 키 이름은 읽지 않음. 키가 숫자처럼 생겨도 문자열로 넘김.
- 뜨기 전 점검(하나라도 아니면 봇 안 뜸): 모의 헤더 요청 통과 · 같은 키로 헤더 없이 보낸 읽기 요청이 50101 로 거절(= 모의 키) · 포지션 모드가 롱/숏. `--check` 로 점검만 할 수 있음.
- ccxt 를 모의 모드(`set_sandbox_mode`)로 바꿔 REST 는 `x-simulated-trading: 1`, 웹소켓은 모의 주소 `wspap.okx.com` 으로만 붙음 (설정의 `options.sandboxMode` 만으로는 웹소켓 주소가 안 바뀜 — 실행기가 직접 켜고 확인, 아니면 멈춤).
- 같은 종목 봇이 이미 돌면 새로 안 띄움 (`run.lock`).

### 켜고 끄기 · 등록
- 스위치: `.env.local` `FREQTRADE_OKX_ON=1` 이면 돎. 다른 값으로 바꾸면 새로 안 뜨고, 돌던 봇도 1분 안에 스스로 멈춤 (열린 포지션의 거래소 손절은 남음). 종목만 빼려면 `FREQTRADE_OKX_INST=ETH-USDT-SWAP`.
- 등록: `powershell -ExecutionPolicy Bypass -File scripts\register_freqtrade_okx_task.ps1` → 작업 `EllieTrading_FreqtradeOkx_ETH`·`_MU`. 로그온할 때 + 5분마다 시작 시도, 이미 돌면 그대로, 죽었으면 5분 안에, 재부팅 뒤 로그온하면 다시 뜸. 시간 제한 없음.
- 해제: 같은 스크립트에 `-Unregister` (돌던 봇은 스위치로 멈춤).
- 가상환경: 저장소 `.ftvenv` (gitignore) — `uv venv .ftvenv --python 3.13` → `uv pip install --python .ftvenv/Scripts/python.exe freqtrade==2026.11 python-dotenv`.
- 수동 실행: `.ftvenv\Scripts\python.exe -X utf8 freqtrade_strategies\okx_demo\run.py --inst ETH-USDT-SWAP` (`--root` = 데이터·.env.local 저장소, 기본은 실행기가 든 저장소).

### 비교
- ETH: 기존 엔진으로 ETH 15분 M3 만 재생하는 신호 장부(주문 없음) `data/okx_demo/signal_ETH-USDT-SWAP/` (`trades.csv`·`state.json`, okx_bulljang 신호 장부와 같은 형식). BTC·MU 장부와 안 섞음.
- MU: 기존 okx_bulljang MU 모의 주문 장부(`data/okx_demo/bulljang_MU-USDT-SWAP/demo_trades.csv`)의 M3 건과 맞댐 = 같은 종목·같은 계좌에서 두 주문 계층 비교.
- 언제·어디: 작업 EllieTrading_CryptoAlign(15분마다)이 `FREQTRADE_OKX_ON=1` 일 때 `okx_bulljang.freqtrade_compare.run()` 을 부름 → ETH 신호 장부 갱신, UTC 날짜가 바뀐 뒤 첫 실행(한국 09:00 뒤)에 `data/okx_demo/freqtrade_compare/compare_<날짜>.md` 를 쓰고 텔레그램으로 요약·파일을 보냄. 처음 켠 날은 시작만 적고 다음 날부터 보냄.
- 내용: 신호 시각·방향 일치, 진입·청산가 차이, 손절가, 청산 사유, 손익, 놓친/추가 신호, Freqtrade 봇 마지막 heartbeat, 원인 추정. 성과 숫자로 규칙을 바꾸자고 하지 않음.
- 지금 리포트만: `python -m kiwoom_trading.strategies.okx_bulljang.freqtrade_compare --report`.

### 차이가 날 수 있는 이유 (원인 추정에 씀)
1. 시세: Freqtrade 는 OKX 모의 시세로, 기존 엔진은 OKX 실전 공개 시세로 15분봉을 만듦. 2026-12-07 확인 때 두 시세 15분봉 종가가 0.01~0.02% 달랐음 → SMA25·50 이 거의 붙은 봉에서는 한쪽만 교차가 날 수 있음.
2. 진입 시각: ETH 기존 엔진은 신호 다음 1분봉 시가(재생), MU 기존 봇은 15분봉 마감 40초 뒤 예약 작업에서 시장가, Freqtrade 는 마감 몇 초 안 시장가.
3. 손절: Freqtrade 는 손절가를 가격 단위로 올림, 거래소 손절은 닿는 순간 시장가.
4. 봇이 꺼져 있던 시간 (PC 꺼짐 등) — 리포트의 heartbeat 로 확인.
5. 펀딩: Freqtrade 는 거래소 펀딩 내역(격리만), 기존 봇은 실제 비율 × 명목 추정.

### 주의점
- 모의 잔고 약 5,000 USDT 를 두 봇이 같이 씀: 기존 봇 종목 2개 × 기법 3개 3배 증거금 약 2,000 + Freqtrade 두 봇 격리 1배 최대 2,000.
- PR 머지 전에는 작업이 이 PR 작업 폴더의 실행기를 가리킴 → 머지 뒤 `D:\Ellie\trading` 에서 등록 스크립트를 다시 돌려 경로를 옮김. 기존 봇 `reconcile()` 수정도 머지 뒤부터 적용 (그 전에 Freqtrade MU 가 포지션을 들면 기존 봇이 거짓 경고를 낼 수 있음).
- Freqtrade 만의 다른 점(손절가 올림, 15분 마감 1분 안에만 SMA50 이탈 청산 등)은 위 '다른 점'과 `freqtrade_strategies/README.md` 5장.

---
약어 풀이 — SOXL: Direxion Daily Semiconductor Bull 3X, 미국 반도체 지수를 하루 3배로 따라가는 ETF · ETF: Exchange Traded Fund, 거래소에서 사고파는 지수 펀드 · USDT: 테더, 1달러에 맞춘 코인 · OKX: 코인 거래소 이름 · ETH: 이더리움 · MU: 마이크론 테크놀로지(미국 반도체 회사) 무기한 선물 · SWAP: 만기 없는 선물(무기한 선물) · FreqUI: Freqtrade 웹 화면 · REST: 주소로 요청하는 웹 API 방식 · ccxt: 거래소 API 를 하나로 묶은 파이썬 라이브러리 · SMA: Simple Moving Average, 단순 이동평균 · UTC: 세계 표준시 (한국 시각 −9시간) · uv: 파이썬 패키지·가상환경 관리 도구
