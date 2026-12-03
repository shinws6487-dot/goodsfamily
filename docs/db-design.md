# DB 설계 (1단계: 알림 서비스)

수업 06번 "DB 설계(모델링)와 프로젝트 기획 순서"의 순서대로 정리했습니다.
**업무 분석 → 개념적 모델링 → 논리적 모델링 → 물리적 모델링 → SQL(`docs/create.sql`)**

> 비유: 집 짓기. 현실 관찰(업무 분석) → 스케치(개념) → 설계도(논리) → 시공 도면(물리) → 완공(create.sql)

지금 감시기(`monitor/monitor.py`)는 DB 없이 JSON 상태 파일을 씁니다. 로드맵 1단계의 "감시기를 DB 저장 방식으로 변경" 때 이 설계를 씁니다.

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
| 캐릭터 | 우사기, 하치와레 … | `CHARACTERS` 사전 |
| 상점 | 치이카와 마켓 등 공식몰 | `config.json`의 `stores` |
| 상품 | 공식몰의 상품 하나 | 상태 파일의 `known` (handle 목록) |
| 옵션 | 상품의 사이즈·종류별 재고 | 상태 파일의 `variants` |
| 구독 | 사용자가 고른 캐릭터 | `characters` 목록 |
| 찜 | 사용자가 고른 상품 | `watch` 목록 |
| 입고 이벤트 | 감시기가 찾은 신상품·재입고 | `make_event()`가 만드는 dict |
| 알림 | 이벤트를 누구에게 어떻게 보냈나 | 상태 파일의 `_outbox` (실패한 것만) |

---

## 3. 논리적 모델링 (설계도) — 무엇과 무엇이 어떻게 연결되나

| 관계 | 종류 | 예 | 풀어 쓰는 방법 |
|---|---|---|---|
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
```

---

## 4. 물리적 모델링 (시공 도면) — 실제 표 이름·칸 이름·자료형

개발은 **SQLite**, 배포는 **PostgreSQL** (CLAUDE.md 기술 스택). 수업 21번에서는 MariaDB를 썼지만 SQL 문법은 거의 같습니다.

| 표 | 주요 칸 | 기본 키(PK) | 참조 키(FK) / 규칙 |
|---|---|---|---|
| `users` | nickname, telegram_chat_id, discord_webhook, created_at | id | telegram_chat_id 중복 금지 |
| `characters` | name_ko, name_ja | code | — |
| `stores` | name, base_url, platform | id | base_url 중복 금지 |
| `products` | handle, shop_product_id, title, tags, first_seen_at, last_checked_at | id | store_id → stores, (store_id, handle) 중복 금지 |
| `variants` | shop_variant_id, title, price_yen, available, updated_at | id | product_id → products |
| `product_characters` | — | (product_id, character_code) | 둘 다 FK |
| `subscriptions` | created_at | (user_id, character_code) | 둘 다 FK |
| `watches` | created_at | (user_id, product_id) | 둘 다 FK |
| `stock_events` | kind(`new`/`restock`), detected_at | id | product_id, variant_id(없어도 됨) |
| `notifications` | channel, status(`pending`/`sent`/`failed`/`expired`), created_at, sent_at | id | event_id, user_id, (event_id, user_id, channel) 중복 금지 |

### 설계하면서 정한 것
- **상품 번호를 우리가 따로 매김(`id`)**: 사용자가 찜할 때는 주소의 handle만 알고 공식몰 상품 번호는 모르기 때문. 공식몰 번호는 `shop_product_id`에 나중에 채웁니다.
- **가격은 엔 단위 정수 `price_yen`**: 상품 `.js`는 100배 정수로 주므로 나눠서 저장합니다.
- **알림 지연 측정**: `stock_events.detected_at`(감지 시각)과 `notifications.sent_at`(보낸 시각)의 차이로 잽니다. 로드맵의 "알림 지연 측정"이 이 두 칸으로 해결됩니다.
- **같은 알림 두 번 금지**: `notifications`의 `UNIQUE (event_id, user_id, channel)`.
- **개인정보 최소 수집**: 1단계는 닉네임과 알림 채널 주소만. `discord_webhook`은 비밀값이라 배포 전에 암호화 저장으로 바꿉니다. 구매대행(주소·통관부호)은 3단계에서 별도 표 + 암호화.

---

## 5. SQL

[`docs/create.sql`](create.sql) — 표 10개, 인덱스 2개, 기본 데이터(캐릭터 8개, 치이카와 마켓).
`tests/test_db_schema.py`가 이 SQL이 실제로 실행되는지, 규칙(외래 키·CHECK·UNIQUE)이 동작하는지, 캐릭터 목록이 `monitor.py`와 같은지 확인합니다.

```powershell
# 직접 만들어 보기 (프로젝트 폴더에서) → kokalim.db 파일이 생김 (git 에는 안 올라감)
python -c "import sqlite3; sqlite3.connect('kokalim.db').executescript(open('docs/create.sql', encoding='utf-8').read())"
```

## ✅ 복습 체크
- [ ] 구독·찜·상품-캐릭터 표가 왜 따로 있는지(N:N) 설명할 수 있다
- [ ] 상품 표에 우리 번호(`id`)와 공식몰 번호(`shop_product_id`)를 따로 둔 이유를 안다
- [ ] 알림 지연을 어떤 두 칸으로 재는지 안다
