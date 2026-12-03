# 조사 노트 (2026-12-03 기준)

시간이 지나면 바뀌는 내용이다. 중요한 결정 전에는 출처를 다시 확인한다.

## 공식 판매처
- **치이카와 마켓** (chiikawamarket.jp) — 공식 온라인샵. Shopify 기반(개인정보처리방침에 Shopify 명시). 한국어 안내 페이지 있음.
  - 2026-12-03 직접 확인: `/products.json`은 429(빈도 제한)로 막힘, `/sitemap.xml`(상품 사이트맵 11개, 약 1만 개)과 `/products/{handle}.js`(상품 1개 정보)는 응답함. 자세한 내용은 `CLAUDE.md` 도메인 메모.
  - robots.txt에 Shopify 공식 에이전트용 API(UCP) 안내가 있음 — 수집 방식을 정할 때 공식 문서로 검토할 후보.
  - 2026-05-13 약관 개정: Global-e 해외 배송 조건, 고객이 직접 배대지를 쓸 때의 면책·반품 규칙 추가 — https://chiikawamarket.jp/blogs/info/20260406
  - 배대지 이용 시: 일본 주소 도착 후 7일 안에 문의해야 반품 가능, 배대지 구간 파손·수량 부족은 책임 안 짐 — https://chiikawamarket.jp/ko/pages/guide
  - 해외 배송은 Global-e와 계약된 DHL, 배송 가능 국가는 결제 화면에서 확인 — https://grayparkaservice.com/ko/pages/international_shipping
  - 2026-10 할로윈 한정 상품에서 결제 후 재고 초과로 주문 취소된 사례, 수량 제한 초과 주문 취소 조항 — https://coki.jp/article/column/94477/
  - 2025-10-03 기사: 신상품 + 18개 상품 재입고를 오전 11시에 한꺼번에 공개, 공식 X 계정에서 안내 — https://animeanime.jp/article/2025/10/03/92979.html
- **치이카와 랜드** (일본 오프라인 13개 점포) — 인기 상품은 LINE 앱 추첨·선착순 예약 — https://www.inside-games.jp/article/2026/03/05/178201.html
- **치이카와 모구모구 혼포 온라인** — 일본 국내 배송만 — https://chiikawamogumogu.shop/pages/faq
- **한국: 용산 치이카와샵** (아이파크몰, 2026-02-27 오픈) — 오픈런·품절이 잦음 — https://popga.co.kr/content/magazine/113

## 되팔이(전매) 분위기
- 메루카리: 2026-05 해피세트 치이카와 장난감 출품 금지, AI+목시 감시 — https://gourmet.watch.impress.co.jp/docs/news/2107145.html
- 야후 플리마/옥션도 출품 금지 — https://ascii.jp/elem/000/004/402/4402496/
→ 우리 서비스는 "팬이 정가로 공식몰에서 사게 돕는 도구"로 포지셔닝. 자동 구매·대량 구매 금지.

## 한국 통관·규정
- 자가사용 $150(미국 $200) 이하 목록통관 면세 — https://www.taxtimes.co.kr/news/article.html?no=264638
- 전자상거래업자 전용 부호 등록 의무화(기존 구매대행업자 포함) — https://www.taxtimes.co.kr/news/article.html?no=275305
- 구매대행업자 등록 고시 개정안(개인정보보호법 적용 등) — https://www.taxtimes.co.kr/news/article.html?no=264746
- 개인통관고유부호 2026년부터 매년 갱신 — https://www.korea.kr/news/policyNewsView.do?newsId=148945198
- 통관부호 검증에 배송지 우편번호 일치 확인 추가(2026-03-02) — https://m.korea.kr/news/reporterView.do?newsId=148959403
- 해외직구 악용(자가사용 위장 판매) 특별단속 2026-11-02~12-27 — https://www.lawtimes.co.kr/news/articleView.html?idxno=228879

## 비슷한 서비스
| 분류 | 서비스 | 메모 |
|---|---|---|
| 재입고 알림 | SnipeWatch (디스코드 봇) | 사이트 감시 → 재입고 시 디스코드 알림 — https://discord.me/xysrae |
| 재입고 알림 | nerys-product-monitor-lite (오픈소스) | Shopify 최적화 키워드 감시기 — https://github.com/snivyn/nerys-product-monitor-lite |
| 재입고 알림 | Inventory Bot (앱) | 재입고 알림 + 유료 자동구매 — https://apps.apple.com/JP/app/id1599747004 |
| 재입고 알림 | 위시버킷 (국내) | 담은 상품 할인·재입고 알림 — https://www.wishbucket.io |
| 일본 구매대행 | Buyee | 30여 개 일본 몰 구매·합배송 — https://apps.apple.com/kr/app/buyee/id1453784165 |
| 일본 구매대행 | Doorzo | 일본 몰 70여 곳 제휴, 한국어 앱 |
| 배대지 | 이하넥스, 쿠로로지 등 | 개인 일본 주소 제공 → 한국 배송 |
| 역직구 | 딜리버드코리아 | 배송대행·구매대행·드롭쉬핑, 2026 상반기 거래 70%+ K팝·K패션 — https://www.delivered.co.kr/about-us |

**빈틈(차별점 후보):** 치이카와처럼 "캐릭터 단위로 구독하는 한국어 재입고 알림"은 찾지 못함.
