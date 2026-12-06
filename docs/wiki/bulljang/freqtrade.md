# 🔥 M3 15분 골든크로스 Freqtrade 이식 메모 (2026-12-07)

- 무엇: 🔥 M3 15분 골든크로스 규칙을 Freqtrade 2026.11 전략으로 그대로 옮김. 원본 가상 장부·`rules.py`·`ACTIVE` 는 안 바꿈. 상시 실행 없음, 실제 주문 없음.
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
- 🔥 V1 15분 VWMA100 돌파 롱·🔥 V2 15분 VWMA100 돌파 숏 이식은 [freqtrade-v1v2.md](freqtrade-v1v2.md) (2026-12-07).

---
약어 풀이 — SOXL: Direxion Daily Semiconductor Bull 3X, 미국 반도체 지수를 하루 3배로 따라가는 ETF · ETF: Exchange Traded Fund, 거래소에서 사고파는 지수 펀드 · USDT: 테더, 1달러에 맞춘 코인
