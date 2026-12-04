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

## 전 세계 공식몰 후보 확인 (2026-12-04, 직접 요청해서 확인)
후보마다 robots.txt·sitemap.xml 2번만 요청(요청 사이 2초). Shopify이고 상품 사이트맵이 있으면 지금 감시기 방식(사이트맵 + 상품 `.js`)이 통합니다.

| 공식몰 | 브랜드 | 결과 |
|---|---|---|
| chiikawamarket.jp | 치이카와 | ✅ Shopify, 상품 사이트맵 11개 |
| nagano-market.jp | 나가노 캐릭터즈 | ✅ Shopify, 3개 (상품명 앞에 `ナガノキャラクターズ`) |
| chiikawamogumogu.shop | 치이카와 | ✅ Shopify, 1개 (상품명 끝에 캐릭터, 브랜드 접두어 없음) |
| www.sanrio.com | 산리오(미국) | ✅ Shopify, 4개, USD. 태그 `Character:Hello Kitty` |
| www.tokidoki.it | 토키도키 | ✅ Shopify, 1개, USD(`/meta.json`: country US). 헬로키티 콜라보 상품 많음 |
| store.linefriends.com | BT21·라인프렌즈 | ✅ Shopify, 2개, USD. 미니니·K팝 콜라보 많음 |
| www.squishmallows.com | 스퀴시멜로우 | ⚠️ Shopify지만 상품 사이트맵 없음 |
| shop.sanrio.co.jp | 산리오(일본) | ❌ Shopify 아님 |
| www.jellycat.com | 젤리캣 | ❌ 사이트맵 404 |
| www.smiski.com · www.sonnyangel.com | 스미스키·소니엔젤 | ❌ Shopify 아님 |
| www.popmart.com | 팝마트(라부부) | ❌ Shopify 아님 |
| www.pokemoncenter.com | 포켓몬 | ❌ Shopify 아님 |
| www.loungefly.com | 라운지플라이 | ❌ 사이트맵 404 |

## Shopify 가 아닌 몰 — 실제 확인 결과 (2026-12-04)
몰마다 robots.txt·sitemap.xml 을 요청해 확인했습니다(요청 사이 2초, 젤리캣은 robots.txt 의 Crawl-delay 10초).

| 몰 | 결과 | 처리 |
|---|---|---|
| jellycat.com | ✅ `Sitemap: /xmlsitemap.php` → `?type=products` 상품 2,016개, 상품 페이지에 schema.org Product JSON-LD(sku·GBP 가격·availability) | **연결** (GBP, 요청 간격 10초, 한 회차 신상품 5개) |
| www.smiski.com | WordPress 브랜드 사이트(판매 없음), `/feed/` RSS 있음 | **발매 소식 피드**로 연결 |
| www.sonnyangel.com | WordPress 브랜드 사이트(판매 없음), `/feed/` RSS 있음 (예: Cat Christmas Series 11/13 발매) | **발매 소식 피드**로 연결 |
| shop.sanrio.co.jp | robots.txt·sitemap.xml 주소가 일반 웹페이지(HTML)를 돌려줌 | 바로가기만 |
| www.pokemoncenter-online.com | robots.txt 는 허용, sitemap.xml 은 **403** | 바로가기만 (우회하지 않음) |
| www.popmart.com | robots.txt 에 사이트맵이 있지만 자동 프로그램에는 웹페이지(HTML)를 돌려줌 | 바로가기만 |
| www.san-x.co.jp | robots.txt·sitemap.xml 모두 404 | 바로가기만 |

아래는 처음에 설정한 추정값(참고용)입니다.
robots.txt(상품 경로·사이트맵 허용 여부) → 사이트맵에 상품 주소가 있는지 → 상품 페이지에 schema.org `Product` JSON-LD 가 있는지 → 이용 약관의 자동 수집 조항.

| 공식몰 | 브랜드 | 설정한 상품 주소 앞부분 (추정) |
|---|---|---|
| shop.sanrio.co.jp | 산리오 일본 | `/item/` |
| www.pokemoncenter-online.com | 포켓몬 | `/` |
| www.popmart.com | 팝마트(라부부) | `/us/products/` |
| www.jellycat.com | 젤리캣 | `/` |
| www.smiski.com · www.sonnyangel.com | 스미스키 · 소니엔젤 | `/products/` |
| www.san-x.co.jp | 산엑스(리락쿠마·스밋코) | `/products/` |

## 미국 공식몰의 한국 배송·배대지 (가정 — 실제 확인 필요)
| 몰 | 한국 직배송 | 우리 서비스의 기본 경로 |
|---|---|---|
| 산리오 미국 | 확인 필요 (국제 배송 국가 목록은 결제 화면에서 확인) | 오리건 파트너 창고 → 항공 → 한국 |
| 토키도키 | 확인 필요 | 같음 |
| 라인프렌즈 미국 | 확인 필요 (한국은 국내 라인프렌즈 스토어가 따로 있음) | 같음 |
- 오리건주는 판매세가 없어 배대지로 흔히 쓰임 → 가상 창고를 오리건으로 둠 (`backend/app/data/warehouses.json`).
- 미국발 목록통관 면세 한도 $200 (일반 $150). 같은 날 들어온 물건은 합산될 수 있음.
- 비용 표(현지 배송비 $8, $75 이상 무료 / 국제 배송 0.5kg 18,000원~)는 `backend/app/data/pricing.json`의 **가정값**.

## 공식 공지 수집
- 공식 X(트위터) API 는 유료·제한이 많아서, 공식몰 **블로그 RSS/Atom** 으로 대신함. Shopify 블로그는 `/blogs/{블로그이름}.atom` 형식 (치이카와 마켓 공지: `/blogs/info.atom` — 실제 요청은 아직 안 함).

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

**빈틈(차별점 후보):** 치이카와처럼 "캐릭터 단위로 구독하는 한국어 재입고 알림"은 찾지 못함. 특히 **일본·미국 여러 공식몰을 한곳에서, 캐릭터별로** 모아 주는 한국어 서비스는 없음.
