---
name: bulljang
description: Ellie trading 🔥 불장단타왕 SOXLUSDT 선물 가상 매매 (2026-11-29~, 지금 도는 유일한 매매) — 불장단타왕 채널 기법 10개 + 과거 차트에서 찾은 M3 15분 골든크로스(B1 분봉 VWMA100 밟기·B3 급락 반등·B4 ㄴ자·B5 권총 눌림·B6 1시간 RSI 바닥+5분봉 50선·B10 거래량 터질 때·B11 투매 거래량 바닥·B12 박스 끝단·S1 1시간 VWMA100 저항 숏·X1 5분봉 50선·VWMA100 돌파 · M3 15분봉 25·50 골든크로스 · V1·V2 15분 VWMA100 돌파 · 12-06 B16 15분 VWMA100 되돌림 저항 숏·M3H·V1H 4시간 50선 보유 중단·B12S 박스 상단 15분 이탈 확인 숏)를 바이낸스 공개 시세로 기법별 1,000 USDT 1배·2배 가상 장부에 돌림. 1분봉 재생 엔진, 체결 규칙, 공통 원칙(2% 위험 수량·손익비 3, 연속 손절 중단은 11-30 끔), 2배 강제청산, 텔레그램·일지·리포트, 시험·확인 방법. 불장단타왕·SOXL 선물·코인 가상 매매를 묻거나 상태 확인·수정·재실행할 때 사용.
---

# 🔥 불장단타왕 SOXLUSDT 선물 가상 매매

- ⏹ 국장 쪽 2026-12-05 사용자 '손실낸 22개 매매 모두를 빼줘': 🪃 급락 반등(모의 22건 −130,131원) 접음 — `run_intraday` 가 `CrashWatcher` 를 안 돌리고 모의·🧾 새 매수 0 (`common/retired.py`). 🌀 프랙탈 바닥은 끝난 기록이 없어 그대로. 코인 🔥 M3 15분 골든크로스와는 무관.
- 결정: 2026-11-29 사용자 "모든 매매를 멈추고 오로지 SOXL 선물 가상 매매만 불장단타왕 매매 전략으로 진행" → '코드로 옮길 수 있는 기법 전부, 기법별 장부', '기법별 1,000 USDT · 1배·2배 두 잔고'.
- **2026-12-08 오너 '이 숏만 켬 (나머지 코인 기법은 멈춘 채)' → SOXL 장부 새 진입은 📰 N1 뉴스 급등 숏만** (`rules.SOXL_ACTIVE = {"N1"}`, `live.run`·`check` 가 `core.replay(..., allow=SOXL_ACTIVE)`; allow 밖 기법은 새 신호·대기 신호 없음, 들고 있던 포지션은 규칙대로 청산). `ACTIVE`·`paused`·`OKX_ACTIVE` 는 OKX 모의가 같이 보므로 안 바꿈(N1 만 `ACTIVE` 에 더함, `OKX_ACTIVE` 에 없어 `okx_rules()` 에 안 들어감) — 같은 날 오너 'okx 가상 매매는 다시 다 살려줘'. N1 규칙(`rules.N1`·`news_spike`): 15분봉 종가 ≥ 직전 종가 +3% & 거래대금(1분봉 거래량×(고가+저가+종가)/3 합, `_qv15`) ≥ 직전 96봉 평균×5 = 급등봉, 직전 4봉 안 급등이면 처음 것만 → 급등봉 +2 봉 마감에 신호 → 다음 1분봉 시가 숏(급등봉 +3 시가) → `max_hold_min=60` 으로 1시간 뒤 다음 1분봉 시가 청산. 손절 없음(재난 손절 +30% 계산용), 신호 `size=1.0` = 잔고 1배 명목(엔진: `size` 있으면 2% 위험 계산·손절폭 8%·같은 자리 거르기 안 씀). 텔레그램 진입 줄은 '손절 없음 · 1시간 뒤 청산'. 근거 12-07 돈타쿠 연구 `dontaku_bt/ext.py` v4 '진입=급등봉+3,보유=4봉,손절=없음'(SOXL 47건 +0.68%/건), 캐시 1분봉 재생이 연구 SOXL 9건과 같음. 위키 `docs/wiki/bulljang/README.md` 규칙 표·`docs/wiki/dontaku/README.md` 끝.
- **2026-12-06 오너 'PR #265 규칙 후보 3개 붙여줘' → 🔥 B16 15분 VWMA100 되돌림 저항 숏 · 🔥 M3H 15분 골든크로스·4시간 50선 보유 중단 · 🔥 V1H 15분 VWMA100 돌파 롱·4시간 50선 보유 중단 · 🔥 B12S 박스 상단 15분 이탈 확인 숏 추가** (`ACTIVE` 7개, 기존 M3·V1·V2·B12 규칙·장부는 그대로, 새 장부 기법별 1,000 USDT 1배·2배). B16: 15분봉 VWMA100 위 8봉 → 아래 마감(이탈) → 16봉 안 첫 되돌림 고가가 선 −0.1% 안 닿고 다시 아래 마감 → 숏, NVDAUSDT·AMDUSDT 15분봉 종가 둘 다 각자 VWMA100 아래일 때만(`core.PEERS`, `Context(bars, peers=...)`·`ctx.peer(sym,k)` — 끝난 15분봉만, 1시간 넘게 묵거나 못 받으면 안 함), 손절 max(봉 고가, 선)+0.3%, 2R 절반·15분봉 종가 선 위 또는 NVDA·AMD 둘 다 선 위면 청산, 24시간. M3H·V1H: 진입·청산 M3·V1 그대로 + 4시간봉 마감 종가 < SMA50 & SMA50 < 직전 봉이면 청산(`_h4_sma50_break`). B12S: B12 박스(1시간봉 24봉 몸통, 3~15%, 끝단 20%) 상단 끝단 15분봉 8개 안 터치 → 15분봉 종가가 직전 4봉 저점 아래 첫 마감 & 가운데 위·천장 아래 → 숏, 손절 터치 뒤 최고가 +0.2%, 가운데 절반·바닥 나머지, 손익비 3. 숫자 대부분 (정의) — 위키 규칙 표. **OKX 모의는 그대로 M3·V1·V2 만** (`rules.OKX_ACTIVE`, `okx_bulljang.live.okx_rules()`).
- **2026-12-05 사용자 '15분봉 VWMA100 돌파 가상 매매 붙여줘' → 🔥 V1 15분 VWMA100 돌파 롱 · 🔥 V2 15분 VWMA100 돌파 숏 추가** (`ACTIVE = {"M3", "V1", "V2"}`, 장부 따로). 규칙: 15분봉 마감 종가가 VWMA100 위로(V1)·아래로(V2) 넘으면(직전 봉은 반대편·같음) 다음 1분봉 시가 진입, 15분봉 종가가 반대로 넘으면 다음 1분봉 시가 청산. 안전 손절 신호 종가 ∓2%(`V_STOP`, 1배 장부는 잔고 전부·2배 장부도 1배만큼), 최대 14일. 근거 `research/vwma100_soxl/` — 단순 돌파(수수료·펀딩 포함) 11-05~12-05 롱 +23.5%·숏 +14.9%였지만 05-15~12-05 7달은 롱 −23%·숏 +18.5%·롱숏 −9%(PF 1.0~1.1, 달마다 들쭉날쭉). 엔진 재생 30일 손절 2%: V1 1,354·V2 747 USDT.
- **2026-11-30 사용자 '이제 부터는 M3 15분 골든크로스 으로만 해줘' → 새 진입은 🔥 M3 15분 골든크로스만** (`rules.ACTIVE = {"M3"}`, 나머지 10기법 `paused` = 새 진입 안 함, 들고 있던 포지션은 규칙대로 청산·장부·리포트 표는 그대로). 다시 켜려면 `ACTIVE` 에 코드 추가 (사용자 말 있을 때만).
- 2026-11-30 사용자 '응' → 🔥 M3 15분 골든크로스 장부 추가 (채널 기법 아님, SOXL 05-15~11-30 과거 차트 840조합에서 고름, `research/edge_search/ma_long_1m.py` 와 같은 매매 82건 확인). 규칙: 15분봉 SMA25 가 SMA50 위로 넘음 & 종가 > SMA200 & SMA200 20봉 전보다 높음 → 롱, 손절 15분봉 10개 저점 −0.1%, 15분봉 종가 SMA50 아래면 청산, 최대 14일. 이평선 꼬임 거르기 안 씀(찾을 때와 같게).
- **🔌 2026-12-06 OKX 모의거래 연결 (BTC-USDT-SWAP · MU-USDT-SWAP, 종목은 `OKX_DEMO_INST` 쉼표 목록)** — 오너: OKX 모의에 SOXL 없음 → BTC 로 시작, 같은 날 MU-USDT-SWAP(마이크론)도 같이 돌림. 종목마다 `run()` 을 `run_all()` 이 차례로 부르고 한 종목이 실패해도 다음 종목은 돎(`MissingKeys`·`DemoOnly` 만 바로 멈춤), 비우면 BTC 만. 몫은 종목마다·기법마다 1,000 USDT(종목 2개면 몫 합계 6,000 > 모의 잔고 5,000, 3배 증거금은 약 2,000 이라 주문은 안 거절됨 — `setup` 이 경고, 선택지는 위키 2장). MU 특성(1계약 1 MU, 최대 50배, 24시간 거래, 평일 대금 절반이 미국 정규장)은 위키 3장, 규칙·시간 필터는 안 바꿈. 2026-12-07 주문 실패 처리: 청산 거절·실패·일부 체결이면 남은 수량에 손절(`place_stop` 조건부 주문)을 바로 다시 걸고 다음 실행에 남은 수량만 새 주문 번호(`r1`…)로 닫음, 일부 체결 진입은 체결 수량으로 적고 손절도 그 수량으로 다시 걺, 체결 없이 취소된 주문은 다시 안 읽음(`_find_order`), 매 실행 `reconcile()` 로 거래소 포지션 ↔ 장부 남은 수량 대조해 어긋나면 로그·텔레그램 경고. 코드 `kiwoom_trading/execution/okx_demo.py`(모의 전용 클라이언트: 모든 로그인 요청 `_send()` 한 곳, `x-simulated-trading: 1` 없으면 안 보냄, 키 `OKX_DEMO_API_KEY`·`OKX_DEMO_SECRET`·`OKX_DEMO_PASSPHRASE` 만, 50101 이면 멈춤) · `strategies/okx_bulljang/live.py`(OKX 실전 공개 1분봉으로 같은 `core.replay`·`RULES`·`ACTIVE` 재생 → `pending` 이면 시장가 진입 + 거래소 손절, `pending_exit`·신호 장부 청산이면 손절 주문 취소 뒤 시장가 청산, 거래소 손절 먼저 체결되면 그 값으로 닫고 같은 신호 재진입 없음, 진입 20분 지난 신호는 건너뜀). 기법별 1,000 USDT 몫·명목 ≤ 몫(1배 공식), 롱/숏 포지션 모드·레버리지 3배 cross(`setup`). 장부 `data/okx_demo/bulljang_<종목>/`(신호 `trades.csv` + 모의 체결 `demo_trades.csv`), 리포트 `data/reports/okx_demo_bulljang_<종목>.html`(report.build 의 `demo=`). 상시 실행: `.env.local` `OKX_DEMO_ON=1` 이면 `crypto_align.live` 끝에서 함께 부름(새 예약 작업 없음). 키 없으면 `MissingKeys` 로 멈춤. 시험 `python -m tests.test_okx_demo`. 시작 절차·한계 → 위키 `docs/wiki/bulljang/okx-demo.md`.
- 원본 문서: `docs/lectures/bulljang_trading_strategy.md` (채널 기법 B1~B17·원칙, 라이브 매매 사례는 위키 `docs/wiki/bulljang/cases/`). **기법별 숫자 규칙 표·정의값은 위키 `docs/wiki/bulljang/README.md` '🔥 SOXLUSDT 가상 매매' 절** — 규칙을 바꾸면 이 스킬·위키·`rules.py` 를 같은 PR 에서 고침.
- 실제 주문 없음. 바이낸스 USDT 무기한 공개 시세(`fapi/v1/klines` 1분봉·`fundingRate`)만 읽음. 계정·API 키 없음.
- 사용자 원칙: 결과는 실제 가상 매매 건으로만 보고(백테스트 근거로 규칙 바꾸자고 하지 않음), 20~30건 쌓이기 전 규칙 변경 제안 금지 (메모리 `backtest-trust-1110`·`executor-role`).

## 코드
- `kiwoom_trading/strategies/crypto_bulljang/core.py` — 1분봉 캐시(`data/crypto_paper/bulljang_SOXLUSDT/klines_1m.csv`, 최근 45일), `Context`(1분봉 → 3·5·15·60·240분봉, `at(m,k)` = 1분봉 k 시점에 이미 끝난 m분봉 번호, `closes(m,k)`), 지표(SMA25·50·200·VWMA100·거래량 평균·RSI14), 장부 `State`/`Book`/`Position`, 재생 `replay(ctx, st, rates)`.
- `rules.py` — 기법 클래스 `signal(ctx,k)`·`manage(ctx,k,pos)`, `RULES` 목록, 각 `summary` 에 (문서)/(정의) 표시.
- `live.py` — `run()`: 캐시 이어 받기(+ B16 용 NVDA·AMD 1분봉 `load_peers()`) → 지난번 다음 1분봉부터 재생 → `trades.csv`·`state.json` 저장 → 진입·일부 청산·청산·중단만 텔레그램 한 통 → 리포트 HTML → 00:00 UTC(한국 09:00) 넘은 첫 실행에서 끝난 날 일지·기법별 표 텔레그램 + 리포트 파일. `--check N` = 최근 N일을 새 장부로 돌려 기법별 신호 수만 출력(확인용, 저장·알림 없음).
- `report.py` — `data/reports/crypto_bulljang_SOXLUSDT.html`(기법별 표·5분봉 차트·매매 목록·규칙 표, 게시 안 함), 일지 `docs/journal/crypto/bulljang-SOXLUSDT-YYYY-MM-DD.md`. 다시 만들기 `python -m kiwoom_trading.strategies.crypto_bulljang.report [YYYY-MM-DD] [--send]`.
- 🧪 Freqtrade 이식판(2026-12-07, 상시 실행 없음): `freqtrade_strategies/BulljangM3.py`·`config.example.json`, 대조 `research/freqtrade_m3/` — 🔥 M3 15분 골든크로스 규칙을 바꾸면 이 전략도 같이 고치고 `compare.py` 로 다시 대조. 위키 `docs/wiki/bulljang/freqtrade.md`.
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
- `python -m tests.test_crypto_bulljang` — 진입(다음 봉 시가)·익절·손절 먼저·갭 손절·숏 사다리·부분 익절 뒤 손절·종가 청산·시간 끝·2배 강제청산·연속 손절에도 안 멈춤(11-30)·펀딩·같은 자리 세 번째·손익비 거르기·조각 재생 = 한 번에 재생·기법별 신호 10개·이평선 꼬임·🪜 새 진입 멈춤·12-06 B16(NVDA·AMD 거르기·첫 되돌림·청산·함께 보는 종목 시점)·M3H·V1H(4시간봉 50선 보유 중단)·B12S(상단 이탈 확인)·12-08 N1(급등봉 판정·이어진 급등·+3봉 시가 진입·1시간 청산·SOXL 은 N1 만 새 진입·멈춘 기법 대기 신호 버림·OKX 에 N1 없음).
- `python -m kiwoom_trading.strategies.crypto_bulljang.live --check 2` — 최근 2일 신호 수 (확인용, 성과 주장 금지).
- 로그 `data/logs/crypto_align_YYYYMM.log`, `data/logs/crypto_align_task.log`.

## 한계
- 문서 숫자가 없는 자리는 정의값(위키 표에 표시). 3분봉·15분봉 일부는 5분봉으로 단순화(B4·B11). 문서 '쉬는 날(주말·횡보장·이벤트 전)'은 안 넣음.
- 못 옮긴 기법: B2 이슈 첫 눌림·B7~B9 일봉·B13 숏스퀴즈·B14 순납매, 숏 기법 중 다이버전스·매물대·청산맵·주말 갭.
- 알림은 작업 주기(15분) 만큼 늦을 수 있음 (체결 시각·가격은 1분봉 기준 정확).

---
약어 풀이 — SOXL: Direxion Daily Semiconductor Bull 3X, 미국 반도체 지수를 하루 3배로 따라가는 ETF · USDT: 테더, 1달러에 맞춘 코인 · VWMA: Volume Weighted Moving Average, 거래량 가중 이동평균 · RSI: Relative Strength Index, 과매수·과매도 지표 · SMA: Simple Moving Average, 단순 이동평균 · UTC: 세계 표준시 (한국 시각 −9시간) · R: 1회 손절폭 한 칸 · ETF: Exchange Traded Fund, 거래소에서 사고파는 지수 펀드 · OKX: 코인 거래소 이름 · NVDA: 엔비디아 종목코드 · AMD: Advanced Micro Devices, 미국 반도체 회사
