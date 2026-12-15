# DB 설계 (1단계: 알림 서비스 — 전 세계 여러 공식몰·여러 브랜드)

수업 06번 "DB 설계(모델링)와 프로젝트 기획 순서"의 순서대로 정리했습니다.
**업무 분석 → 개념적 모델링 → 논리적 모델링 → 물리적 모델링 → SQL(`docs/create.sql`)**

> 비유: 집 짓기. 현실 관찰(업무 분석) → 스케치(개념) → 설계도(논리) → 시공 도면(물리) → 완공(create.sql)

감시기를 혼자 돌릴 때(`monitor/monitor.py`)는 JSON 상태 파일을 쓰고, 백엔드 워커(`python -m backend.app.worker`)는 이 설계대로 만든 DB 를 씁니다.
이 설계를 파이썬 클래스로 옮긴 것이 `backend/app/models.py`(ORM)이고, `tests/test_backend.py`가 둘의 표·칸이 같은지 확인합니다.
2단계에서 `announcements`(공식 공지) 표, 조용한 시간 칸(`users.quiet_start/quiet_end`), 알림 상태 `held`(미룸)를 더했습니다.
5단계에서 `push_subscriptions`(웹 푸시, 사용자 1:N 브라우저), `users.channel_prefs/phone_enc/kakao_consent_at`(채널 켜고 끄기·알림톡 번호 암호문·동의 시각), `products.name_ko/summary_ko/category/weight_kg/ai_source`(AI 정리 결과), `notifications.link`, 알림 채널 `webpush`·`kakao`를 더했습니다. 구매대행 진행 알림은 `notifications.order_id`로 남깁니다(이벤트·공지·주문 중 하나를 가리킴). 3단계 구매대행 표는 아래 6절에 있습니다.

---

## 1. 업무 분석 (현실 관찰)

| 번호 | 업무 | 누가 | 언제 | 읽는 데이터 | 만드는 데이터 |
|---|---|---|---|---|---|
| 1 | 가입 (텔레그램 `/start`) | 사용자 | 처음 한 번 | — | 사용자 |
| 2 | 캐릭터 구독 (예: 우사기) | 사용자 | 아무 때나 | 캐릭터 | 구독 |
| 3 | 상품 찜 (상품 링크 붙여넣기) | 사용자 | 아무 때나 | 상점, 상품 | 상품(없으면 새로), 찜 |
| 4 | 신상품 확인 | 감시기 | 2분마다 | 상점(사이트맵) | 상품, 상품-캐릭터, 입고 이벤트(신상품) |
| 5 | 찜 상품 재고 확인 | 감시기 | 2분마다 | 찜, 상품 | 옵션(재고), 입고 이벤트(재입고) |
| 6 | 알림 보내기 | 감시기 | 이벤트가 생기면 | 입고 이벤트, 구독, 찜 | 알림 |
| 7 | 못 보낸 알림 다시 보내기 | 감시기 | 다음 회차 | 알림(실패) | 알림(보냄/만료) |
| (나중) | 구매대행 신청 | 사용자 | 3단계 | 상품 | 신청서 — 주소·통관부호는 **암호화** |

---

## 2. 개념적 모델링 (스케치) — 어떤 '것'들이 있나

| 엔티티 | 설명 | 지금 코드에서는 |
|---|---|---|
| 사용자 | 알림 받는 사람 | `config.json`의 `subscribers` |
| 브랜드 | 치이카와, 산리오, BT21, 토키도키 … | `monitor/franchises.json` |
| 캐릭터 | 우사기, 쿠로미, 코야 … (브랜드에 속함) | `franchises.json`의 `characters` |
| 상점 | 치이카와 마켓, 산리오 미국 등 공식몰 (통화가 다름) | `config.json`의 `stores` |
| 상품 | 공식몰의 상품 하나 | 상태 파일의 `known` (handle 목록) |
| 옵션 | 상품의 사이즈·종류별 재고 | 상태 파일의 `variants` |
| 구독 | 사용자가 고른 캐릭터, 또는 브랜드 전체 | `characters` 목록 (`sanrio:kuromi`, `sanrio:*`) |
| 찜 | 사용자가 고른 상품 | `watch` 목록 |
| 입고 이벤트 | 감시기가 찾은 신상품·재입고 | `make_event()`가 만드는 dict |
| 알림 | 이벤트를 누구에게 어떻게 보냈나 | 상태 파일의 `_outbox` (실패한 것만) |

---

## 3. 논리적 모델링 (설계도) — 무엇과 무엇이 어떻게 연결되나

| 관계 | 종류 | 예 | 풀어 쓰는 방법 |
|---|---|---|---|
| 브랜드 — 캐릭터 | 1:N | 산리오에 헬로키티·쿠로미 … | 캐릭터 표에 `franchise_code` (캐릭터는 브랜드+코드 짝으로 구분) |
| 상점 — 브랜드 | **N:N** | 토키도키 몰은 토키도키+산리오 콜라보, 산리오는 여러 몰에서 | 가운데 표 **상점-브랜드** |
| 사용자 — 브랜드 | **N:N** | "산리오 신상품은 전부 알려줘" | 가운데 표 **브랜드 구독** |
| 상점 — 상품 | 1:N | 치이카와 마켓에 상품 1만 개 | 상품 표에 `store_id` |
| 상품 — 옵션 | 1:N | 파자마 하나에 M·L 옵션 | 옵션 표에 `product_id` |
| 사용자 — 캐릭터 | **N:N** | 한 사람이 여러 캐릭터, 한 캐릭터를 여러 사람이 | 가운데 표 **구독** |
| 사용자 — 상품 | **N:N** | 한 사람이 여러 상품 찜, 한 상품을 여러 사람이 찜 | 가운데 표 **찜** |
| 상품 — 캐릭터 | **N:N** | `（ちいかわ・ハチワレ・うさぎ）` 처럼 상품 하나에 여러 캐릭터 | 가운데 표 **상품-캐릭터** |
| 상품 — 입고 이벤트 | 1:N | 같은 상품이 여러 번 재입고 | 이벤트 표에 `product_id` |
| 입고 이벤트 — 알림 | 1:N | 이벤트 하나를 여러 사람에게 | 알림 표에 `event_id` |
| 사용자 — 알림 | 1:N | 한 사람이 알림을 여러 개 받음 | 알림 표에 `user_id` |

> N:N은 표 두 개만으로는 못 이어서, 수업의 "학생 ↔ 수업 ↔ 가운데 수강신청 표"처럼 가운데 표를 둡니다.

### 논리 ERD (까마귀 발 표기법)
선 끝이 `{`처럼 갈라지면 '여러 개(N)', `|`이면 '하나(1)', `o`는 '없어도 됨'입니다. GitHub에서 그림으로 보입니다.

```mermaid
erDiagram
    FRANCHISES ||--|{ CHARACTERS : "캐릭터를 가진다"
    STORES ||--o{ STORE_FRANCHISES : "브랜드를 판다"
    FRANCHISES ||--o{ STORE_FRANCHISES : "몰에서 팔린다"
    USERS ||--o{ BRAND_SUBSCRIPTIONS : "브랜드 전체 구독"
    FRANCHISES ||--o{ BRAND_SUBSCRIPTIONS : "구독된다"
    USERS ||--o{ SUBSCRIPTIONS : "구독한다"
    CHARACTERS ||--o{ SUBSCRIPTIONS : "구독된다"
    USERS ||--o{ WATCHES : "찜한다"
    PRODUCTS ||--o{ WATCHES : "찜된다"
    STORES ||--o{ PRODUCTS : "판다"
    PRODUCTS ||--|{ VARIANTS : "옵션을 가진다"
    PRODUCTS ||--o{ PRODUCT_CHARACTERS : "등장한다"
    CHARACTERS ||--o{ PRODUCT_CHARACTERS : "나온다"
    PRODUCTS ||--o{ STOCK_EVENTS : "입고된다"
    VARIANTS |o--o{ STOCK_EVENTS : "재입고 옵션"
    STOCK_EVENTS ||--o{ NOTIFICATIONS : "알린다"
    USERS ||--o{ NOTIFICATIONS : "받는다"
    VARIANTS ||--o{ PRICE_HISTORY : "가격이 바뀐다"
    USERS ||--o{ CALENDAR_MEMOS : "일정을 적는다"
    USERS ||--o{ COLLECTION_ITEMS : "소장한다"
```

---

## 4. 물리적 모델링 (시공 도면) — 실제 표 이름·칸 이름·자료형

개발은 **SQLite**, 배포는 **PostgreSQL** (CLAUDE.md 기술 스택). 수업 21번에서는 MariaDB를 썼지만 SQL 문법은 거의 같습니다.

| 표 | 주요 칸 | 기본 키(PK) | 참조 키(FK) / 규칙 |
|---|---|---|---|
| `users` | nickname, telegram_chat_id, discord_webhook, created_at | id | telegram_chat_id 중복 금지 |
| `franchises` | name_ko | code | — |
| `characters` | name_ko, name_original, color | (franchise_code, code) | franchise_code → franchises |
| `stores` | name, base_url, **currency**, platform | id | base_url 중복 금지 |
| `store_franchises` | — | (store_id, franchise_code) | 둘 다 FK |
| `products` | handle, shop_product_id, title, tags, first_seen_at, last_checked_at | id | store_id → stores, (store_id, handle) 중복 금지 |
| `variants` | shop_variant_id, title, price_minor, available, updated_at | id | product_id → products |
| `product_characters` | — | (product_id, franchise_code, character_code) | product_id, (franchise_code, character_code) → characters |
| `subscriptions` | created_at | (user_id, franchise_code, character_code) | user_id, (franchise_code, character_code) → characters |
| `brand_subscriptions` | created_at | (user_id, franchise_code) | 둘 다 FK |
| `watches` | target_minor(목표 가격), created_at | (user_id, product_id) | 둘 다 FK |
| `price_history` | price_minor, recorded_at | id | variant_id → variants. 가격이 **바뀔 때만** 한 줄 |
| `calendar_memos` | day, title | id | user_id → users |
| `collection_items` | title, character_key, price_krw, bought_on | id | user_id → users |
| `stock_events` | kind(`new`/`restock`/`price`), old_price_minor, detected_at | id | product_id, variant_id(없어도 됨) |
| `notifications` | channel, status(`pending`/`sent`/`failed`/`expired`), created_at, sent_at | id | event_id, user_id, (event_id, user_id, channel) 중복 금지 |

### 설계하면서 정한 것
- **상품 번호를 우리가 따로 매김(`id`)**: 사용자가 찜할 때는 주소의 handle만 알고 공식몰 상품 번호는 모르기 때문. 공식몰 번호는 `shop_product_id`에 나중에 채웁니다.
- **가격은 `.js` 값 그대로 `price_minor`**: 몰마다 통화가 달라서(엔·달러) 100배 정수를 그대로 두고, 화면에 보일 때 `stores.currency`로 `¥1,980` / `$55.00`처럼 바꿉니다.
- **캐릭터는 브랜드+코드 짝(복합 키)**: 다른 브랜드에 같은 이름의 캐릭터가 생겨도 섞이지 않게. 예: `('sanrio', 'kuromi')`. 그래서 구독·상품-캐릭터 표도 두 칸을 함께 참조합니다.
- **브랜드 전체 구독을 따로 둠**: "산리오 신상품 전부"는 캐릭터를 못 찾은 상품(예: 로고 굿즈)까지 받고 싶다는 뜻이라, 캐릭터 구독으로는 표현할 수 없어서 표를 나눴습니다.
- **알림 지연 측정**: `stock_events.detected_at`(감지 시각)과 `notifications.sent_at`(보낸 시각)의 차이로 잽니다. 로드맵의 "알림 지연 측정"이 이 두 칸으로 해결됩니다.
- **같은 알림 두 번 금지**: `notifications`의 `UNIQUE (event_id, user_id, channel)`.
- **가격 기록은 바뀔 때만**: 1분마다 확인하므로 매번 쌓으면 상품 하나에 하루 1,440줄. 바뀔 때만 적어도 최저가와 변화는 똑같이 알 수 있습니다.
- **안 읽은 알림은 '시각' 하나로**: 알림마다 읽음 칸을 두지 않고 `users.inbox_read_at` 이후에 온 것을 새 알림으로 봅니다. 채널 여러 개로 보낸 같은 알림도 한꺼번에 읽음이 됩니다.
- **개인정보 최소 수집**: 1단계는 닉네임과 알림 채널 주소만. `discord_webhook`은 비밀값이라 배포 전에 암호화 저장으로 바꿉니다. 구매대행(주소·통관부호)은 3단계에서 별도 표 + 암호화.

---

## 5. SQL

[`docs/create.sql`](create.sql) — 표 13개, 인덱스 2개, 기본 데이터(브랜드 6개, 캐릭터 39개, 공식몰 6곳).
`tests/test_db_schema.py`가 이 SQL이 실제로 실행되는지, 규칙(외래 키·CHECK·UNIQUE)이 동작하는지, 기본 데이터가 `monitor/franchises.json`·`monitor/config.example.json`과 같은지 확인합니다. (브랜드를 추가하면 세 곳을 함께 고쳐야 테스트가 통과합니다)

```powershell
# 직접 만들어 보기 (프로젝트 폴더에서) → kokalim.db 파일이 생김 (git 에는 안 올라감)
python -c "import sqlite3; sqlite3.connect('kokalim.db').executescript(open('docs/create.sql', encoding='utf-8').read())"
```

## 6. 3단계 — 구매대행 표 (ORM: `backend/app/models.py`)

| 표 | 하는 일 | 중요한 칸 |
|---|---|---|
| `orders` | 신청서 한 장 | `code`(고객에게 보이는 번호 KK261204-0001), `mode`(buy/ship), `status`, 신청 때 견적(`*_krw`, `fx_rate`), 받는 분(`phone_enc`·`customs_code_enc`는 **암호문**), `warehouse_id`, `tracking_no` |
| `order_items` | 신청서의 상품 줄 (1:N) | `url`(공식몰에 없는 상품도 링크로), `unit_price_minor`(100배 정수) |
| `order_status_logs` | 상태가 바뀐 기록 (1:N) | `from_status → to_status`, `actor`(customer / admin:이름 / system) |
| `payments` | 결제 시도 (1:N) | `provider`(mock/toss), `payment_key`, `status`(ready/paid/refunded/failed) |
| `inspection_photos` | 검수 사진 (1:N) | `filename`(서버가 지은 무작위 이름) |
| `warehouses` | 해외 파트너 창고 | `country`(JP/US) — 통화에 맞춰 자동 배정 |
| `monitor_state` | 감시기의 기억 (상점별 기준선·찜 커서) | `key` → JSON |

```mermaid
erDiagram
    users ||--o{ orders : "신청"
    orders ||--|{ order_items : "상품 줄"
    orders ||--o{ order_status_logs : "상태 기록"
    orders ||--o{ payments : "결제"
    orders ||--o{ inspection_photos : "검수 사진"
    warehouses ||--o{ orders : "보관"
```

### 설계하면서 정한 것 (구매대행)
- **견적을 신청서에 복사해 둠**: 환율·배송비 표는 바뀌지만, 고객이 신청할 때 본 금액은 바뀌면 안 되니까요. (정규화보다 '그 시점의 사실'이 중요한 경우)
- **상태는 칸 하나 + 기록 표**: 지금 상태는 `orders.status` 로 빠르게 찾고, 언제 누가 바꿨는지는 `order_status_logs` 에 남깁니다. 바꿀 수 있는 방향은 `backend/app/order_flow.py` 의 표(상태 기계)로만.
- **개인정보는 칸 단위 암호화**: 통관부호·전화번호만 암호화(`DATA_KEY`). 주소는 배송·검색에 필요해 평문이지만 로그에 남기지 않음.
- **결제는 여러 번 시도할 수 있게 1:N**: 실패한 결제도 기록이 남아야 고객 문의에 답할 수 있음.

## ✅ 복습 체크
- [ ] 구독·찜·상품-캐릭터 표가 왜 따로 있는지(N:N) 설명할 수 있다
- [ ] 상품 표에 우리 번호(`id`)와 공식몰 번호(`shop_product_id`)를 따로 둔 이유를 안다
- [ ] 알림 지연을 어떤 두 칸으로 재는지 안다
- [ ] 캐릭터 표의 기본 키가 왜 (브랜드, 코드) 두 칸인지 설명할 수 있다 (복합 키)
- [ ] 가격을 엔이 아니라 `price_minor`로 저장하는 이유를 안다
