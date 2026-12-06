# 🔥 불장단타왕 OKX 모의거래 연결 (BTC-USDT-SWAP, 2026-12-06~)

- 결정: 2026-12-06 오너 — OKX 모의거래에는 SOXL 이 없어 BTC 무기한 선물(BTC-USDT-SWAP)로 시작함. 다음 후보는 MU-USDT-SWAP (실전 공개 시세에 종목 있음 확인, 계약 1개 = 1 MU).
- 상태: **코드만 준비됨, 키를 넣기 전까지 안 돎.** 오너가 OKX 모의거래 모드에서 만든 모의 전용 키를 넣고 `OKX_DEMO_ON=1` 을 켜야 시작함.
- 바이낸스 SOXLUSDT 가상 매매(`strategies/crypto_bulljang/`, 장부 `data/crypto_paper/bulljang_SOXLUSDT/`)는 그대로 돌고, 이 연결과 장부를 섞지 않음.

## 1. 무엇을 하는가
- 규칙·재생 엔진은 SOXL 가상 매매와 같음 (`crypto_bulljang/rules.py` · `core.replay`). 새 진입은 `ACTIVE` 그대로 3개:
  - 🔥 M3 15분 골든크로스 (롱)
  - 🔥 V1 15분 VWMA100 돌파 롱
  - 🔥 V2 15분 VWMA100 돌파 숏
- 신호 계산용 시세 = OKX **실전** 공개 1분봉(키 없이 받음). 모의 호가와 다를 수 있어서 신호 체결가와 모의 체결가를 둘 다 장부에 남김.
- 신호가 나면 OKX **모의** 계좌에 실제 모의 주문을 냄:
  - 진입: 신호 봉 마감 뒤 첫 실행에서 시장가 + 거래소 손절(TP/SL, 손절가 닿으면 시장가 청산)을 같이 걺. 손절가 = 규칙의 손절선.
  - 청산: 규칙의 종가 청산(15분봉 SMA50 이탈·VWMA100 되돌아옴·최대 14일) 때 손절 주문을 먼저 취소하고 시장가로 닫음.
  - 거래소 손절이 먼저 체결되면 그 체결가로 장부에 닫고, 같은 신호로는 다시 들어가지 않음.
  - 신호 장부가 이미 진입한 지 20분 넘게 지났으면(PC 꺼짐 등) 모의 주문을 안 넣음 (`LATE_MIN`).
- 수량: 기법마다 모의 계좌 안에서 1,000 USDT 몫을 따로 셈. 명목 금액 = 몫 × min(1, 2% ÷ 손절폭) (SOXL 1배 장부와 같은 공식). 계약 수는 계약 크기(BTC 0.01)·최소 단위로 내림.
- 계정은 롱/숏 포지션 모드(long_short_mode)를 씀. 🔥 M3 15분 골든크로스와 🔥 V2 15분 VWMA100 돌파 숏이 동시에 들고 있어도 서로 상쇄되지 않게 하려는 것임. 같은 방향 두 기법(M3·V1)은 한 롱 포지션에 합쳐지지만 손절 주문은 기법별 수량만큼 따로 걺.
- 거래소 레버리지는 3배(cross)로 맞춤. 증거금만 줄여 줄 뿐 수량은 위 공식으로 정해짐.

## 2. 안전장치 (실전 주문 경로 없음)
- 로그인이 필요한 요청은 `OkxDemoClient._send()` 한 곳으로만 나가고, 헤더 `x-simulated-trading: 1` 이 없으면 보내지 않음. 주소는 `https://www.okx.com/api/v5/` 고정.
- 모의 플래그를 끄는 인자·설정이 아예 없음. 키는 `OKX_DEMO_API_KEY`·`OKX_DEMO_SECRET`·`OKX_DEMO_PASSPHRASE` 만 읽고, 실전 키 이름(`OKX_API_KEY` 등)은 값 비교에만 씀 → 같으면 멈춤.
- OKX 는 실전 키로 모의 요청을 보내면 50101 로 거절함 → 그 경우에도 멈춤.
- 신호용 시세(`public_get`)는 키·서명 없이 GET 만 하고 `/api/v5/market/`·`/api/v5/public/` 경로만 허용함 → 주문이 나갈 수 없음.
- 키가 없으면 시세·장부를 건드리기 전에 `MissingKeys` 로 멈춤 (메시지에 빠진 이름·이 문서 위치).
- 시험 `tests/test_okx_demo.py` 가 위 내용을 모두 확인함 (서명 공식, 모든 로그인 요청에 모의 헤더, 헤더 없거나 다른 주소면 안 보냄, 키 확인, 주문 본문, 수량, 할 일, 장부, 리포트).

## 3. 장부·리포트
- 폴더 `data/okx_demo/bulljang_<종목>/` (기본 `bulljang_BTC-USDT-SWAP`)
  - `klines_1m.csv`·`funding.csv`: OKX 실전 1분봉(최근 45일)·실제 펀딩 비율
  - `state.json`·`trades.csv`: 신호 장부 (SOXL 장부와 같은 형식, 1배·2배 가상 잔고)
  - `demo_state.json`·`demo_trades.csv`: 모의 체결 장부 — 기법 이름, 진입·청산 시각, 모의 체결가, 신호 체결가, 계약 수·코인 수, 명목, 손절가, 청산 이유, 수수료(거래소 값), 펀딩비(실제 비율 × 진입 명목, 추정), 가격 손익, 손익, 몫 대비 %, 몫 잔고, 주문 번호
- 리포트 `data/reports/okx_demo_bulljang_<종목>.html`: 신호 장부 기법별 표 + 'OKX 모의거래 체결' 표(기법별 건수·승률·손익·수수료·펀딩·몫 잔고·신호 대비 진입 차이)와 매매 목록. SOXL 리포트와 같은 `crypto_bulljang/report.py` 를 씀.
- 텔레그램: 모의 진입·청산·건너뜀·오류 한 줄씩 (번호 옆에 매매 이름), 하루 한 번(한국 09시 뒤 첫 실행) 리포트 파일.

## 4. 오너가 키를 넣고 시작하는 방법
1. OKX 웹·앱에서 **모의거래(Demo Trading)** 모드로 바꿈 → 프로필의 API 메뉴에서 모의거래용 API 키를 새로 만듦 (권한: 읽기 + 거래, 출금 없음). 실전 모드의 키는 쓰지 않음.
2. 모의거래 모드 설정에서 계정 모드를 **선물 모드**(현물 모드면 선물 주문 불가)로 바꿈. 모의 USDT 잔고가 3,000 USDT(기법 3개 × 1,000) 이상인지 확인함.
3. 메인 폴더 `D:\Ellie\trading\.env.local` 에 세 줄을 넣음 (값은 남에게 보이지 않게):
   `OKX_DEMO_API_KEY=` · `OKX_DEMO_SECRET=` · `OKX_DEMO_PASSPHRASE=`
4. 메인 폴더에서 머지된 코드 받기: `git pull`
5. 확인·준비: `.venv\Scripts\python.exe -X utf8 -m kiwoom_trading.strategies.okx_bulljang.live setup`
   - 계정 모드·포지션 모드를 보여 주고, 롱/숏 포지션 모드와 BTC-USDT-SWAP 레버리지 3배를 맞춤. 잔고도 보여 줌.
6. 미리 보기(주문 없음): `... okx_bulljang.live --dry-run --no-telegram` → 지금 낼 주문이 있으면 출력함.
7. 한 번 직접 실행: `... okx_bulljang.live` → 첫 실행은 그 시각 다음 1분봉부터 신호를 봄 (지난 신호로 들어가지 않음).
8. 상시 실행 켜기: `.env.local` 에 `OKX_DEMO_ON=1` 추가. 이미 15분마다 도는 작업 `EllieTrading_CryptoAlign`(`crypto_align.live`)이 SOXL 가상 매매 뒤에 이 연결을 함께 부름. **새 예약 작업 등록은 필요 없음.** 로그 `data/logs/crypto_align_YYYYMM.log`·`crypto_align_task.log`, 직접 실행 로그 `data/logs/okx_demo_YYYYMM.log`.
9. 끄기: `OKX_DEMO_ON` 줄을 지우거나 0. 들고 있던 모의 포지션은 OKX 모의 화면에서 직접 닫음.
10. 종목 바꾸기(예: MU): `.env.local` 에 `OKX_DEMO_INST=MU-USDT-SWAP` → `setup` 다시 실행. 장부는 종목별 폴더라 섞이지 않음. 바꾸기 전 BTC 모의 포지션이 없는지 확인함.

## 5. 한계
- 실행 주기가 15분(:00:40 등)이라 모의 진입은 신호 봉 마감 뒤 약 40초에 나감. 신호 장부는 다음 1분봉 시가로 적으므로 차이가 생김 → 장부의 '신호 대비 진입 차이'로 봄.
- 거래소 손절은 모의 시세의 마지막 체결가 기준이라 신호 장부(실전 1분봉 고가·저가)의 손절과 시각·가격이 다를 수 있음.
- 부분 익절은 모의 주문으로 안 옮김 (지금 켜진 3기법은 부분 익절이 없음). 다른 기법을 켜면 부분 익절 대응을 먼저 넣어야 함.
- 펀딩비는 OKX 실제 펀딩 비율 × 진입 명목으로 계산한 추정값임 (거래소는 포지션 전체에 한 번에 매김).
- 웹소켓(wss://wspap.okx.com:8443/ws/v5/…)은 주소만 적어 두고 안 씀. 15분마다 REST 로 충분함.
- 사용자 원칙대로 결과는 실제 모의 매매 건으로만 보고하고, 20~30건 쌓이기 전 규칙 변경을 제안하지 않음.

---
약어 풀이 — OKX: 코인 거래소 이름 · BTC: 비트코인 · USDT: 테더, 1달러에 맞춘 코인 · SWAP: 만기 없는 무기한 선물 · SOXL: Direxion Daily Semiconductor Bull 3X, 미국 반도체 지수를 하루 3배로 따라가는 ETF · ETF: Exchange Traded Fund, 거래소에서 사고파는 지수 펀드 · MU: 마이크론 테크놀로지, 미국 메모리 반도체 회사 · SMA: Simple Moving Average, 단순 이동평균 · VWMA: Volume Weighted Moving Average, 거래량 가중 이동평균 · TP/SL: Take Profit / Stop Loss, 거래소에 미리 걸어 두는 익절·손절 주문 · REST: 요청 한 번에 답 한 번 받는 웹 호출 방식 · GET: 조회만 하는 웹 요청 · cross: 계정 전체 잔고를 증거금으로 같이 쓰는 방식 · UTC: 세계 표준시 (한국 시각 −9시간)
