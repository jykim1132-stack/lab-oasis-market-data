# lab-oasis-market-data

랩오아시스 '주식 동향 아침 보고'용 KODEX 200(069500) 데이터.

- 화~토 07:07 KST에 GitHub Actions가 네이버 금융 차트 데이터에서 일봉을 받아 `data/kodex200.md`, `data/kodex200.json`에 저장한다.
- 07:51 아침 보고(클라우드)는 이 파일을 읽는다. 파일의 '기준일'이 직전 한국 거래일이 아니면 '확인 못 함'으로 처리한다.
- 비공개 저장소. 무료 범위(Actions 월 2,000분) 안에서 하루 1분 미만.

## EWY MACD 크로스 알림 (2026-12-09 추가, 같은 날 5/20 이평에서 MACD로 변경)

- `scripts/ewy_cross.py`, `.github/workflows/ewy_cross.yml`: 미국장 동안 매시 9분에 EWY 1시간·4시간·일·주봉의 MACD(12,26,9) 크로스를 마감 봉 기준으로 확인한다.
- MACD선이 시그널선을 위로 뚫으면 골든크로스, 아래로 뚫으면 데드크로스. 새 크로스가 나올 때만 알린다. 상태는 `data/ewy_cross.json`.
- 알림: ntfy 앱(주제 `lab-oasis-ewy-67c74e951f`, Secrets `NTFY_TOPIC`로 바꿀 수 있음). Secrets에 `TELEGRAM_BOT_TOKEN`·`TELEGRAM_CHAT_ID`를 넣으면 텔레그램으로도 보낸다.
- 읽기 전용, 주문 기능 없음. 사실 알림이며 매매 권유가 아니다.
