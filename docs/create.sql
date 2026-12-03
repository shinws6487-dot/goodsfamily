-- 콕알림 물리 모델 (1단계: 알림 서비스) — docs/db-design.md 의 "4. 물리적 모델링" 을 SQL 로 옮긴 것
-- 개발용 SQLite 기준. 배포 때 PostgreSQL 로 옮기면 AUTOINCREMENT → GENERATED ALWAYS AS IDENTITY 등 몇 곳만 바꿈.
--
-- 실행 예 (PowerShell, 프로젝트 폴더에서):
--   python -c "import sqlite3; sqlite3.connect('kokalim.db').executescript(open('docs/create.sql', encoding='utf-8').read())"
-- (*.db 파일은 .gitignore 로 git 에 올라가지 않음)

PRAGMA foreign_keys = ON;   -- SQLite 는 이걸 켜야 외래 키(참조키) 규칙을 지킴

-- 사용자: 알림을 받는 사람. 개인정보는 최소로(닉네임·알림 채널 주소만).
CREATE TABLE users (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,      -- 번호표 기계
    nickname         VARCHAR(30)  NOT NULL,
    telegram_chat_id VARCHAR(30)  UNIQUE,                    -- 텔레그램 봇이 알려 주는 대화방 번호
    discord_webhook  VARCHAR(300),                           -- 비밀값: 배포 전에 암호화 저장으로 바꿀 것
    created_at       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP   -- 자동 날짜 도장
);

-- 캐릭터 사전 (monitor.py 의 CHARACTERS 와 같은 내용)
CREATE TABLE characters (
    code    VARCHAR(20) PRIMARY KEY,                         -- 예: usagi
    name_ko VARCHAR(20) NOT NULL,                            -- 예: 우사기
    name_ja VARCHAR(20) NOT NULL                             -- 예: うさぎ (상품명에서 찾을 글자)
);

-- 공식몰
CREATE TABLE stores (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     VARCHAR(50)  NOT NULL,
    base_url VARCHAR(200) NOT NULL UNIQUE,                   -- 예: https://chiikawamarket.jp
    platform VARCHAR(20)  NOT NULL DEFAULT 'shopify'
);

-- 상품: 사이트맵에서 처음 봤거나, 사용자가 찜하면서 생김 (찜할 때는 handle 만 알고 제목은 나중에 채움)
CREATE TABLE products (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    store_id        INTEGER      NOT NULL REFERENCES stores(id),
    handle          VARCHAR(100) NOT NULL,                   -- 주소의 /products/ 뒷부분 (예: JAN 코드)
    shop_product_id BIGINT,                                  -- 공식몰(Shopify)의 상품 번호
    title           VARCHAR(200),
    tags            VARCHAR(500),                            -- 쉼표로 이은 태그 (예: ぬいぐるみ,数量制限)
    first_seen_at   TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_checked_at TIMESTAMP,
    UNIQUE (store_id, handle)                                -- 같은 상점에 같은 상품은 한 줄만
);

-- 옵션(variant): 사이즈·종류별 재고. 재입고는 이 표의 available 이 false → true 로 바뀌는 것
CREATE TABLE variants (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id      INTEGER      NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    shop_variant_id BIGINT       NOT NULL UNIQUE,            -- 장바구니 링크 /cart/{이 번호}:1 에 쓰임
    title           VARCHAR(100),                            -- 예: M, L, Default Title
    price_yen       INTEGER,                                 -- 엔 단위 (.js 의 100배 정수를 나눠서 저장)
    available       BOOLEAN      NOT NULL,
    updated_at      TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 상품 ↔ 캐릭터 (N:N 을 풀어 주는 가운데 표). 상품 하나에 캐릭터 여럿이 나올 수 있음
CREATE TABLE product_characters (
    product_id     INTEGER     NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    character_code VARCHAR(20) NOT NULL REFERENCES characters(code),
    PRIMARY KEY (product_id, character_code)
);

-- 캐릭터 구독 (사용자 ↔ 캐릭터, N:N) → 신상품 알림
CREATE TABLE subscriptions (
    user_id        INTEGER     NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    character_code VARCHAR(20) NOT NULL REFERENCES characters(code),
    created_at     TIMESTAMP   NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, character_code)
);

-- 찜 (사용자 ↔ 상품, N:N) → 재입고 알림
CREATE TABLE watches (
    user_id    INTEGER   NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    product_id INTEGER   NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, product_id)
);

-- 입고 이벤트: 감시기가 찾은 '신상품'·'재입고' 한 건
CREATE TABLE stock_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        VARCHAR(10) NOT NULL CHECK (kind IN ('new', 'restock')),
    product_id  INTEGER     NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    variant_id  INTEGER     REFERENCES variants(id) ON DELETE SET NULL,   -- 재입고는 어떤 옵션인지
    detected_at TIMESTAMP   NOT NULL DEFAULT CURRENT_TIMESTAMP           -- 알림 지연 측정의 시작 시각
);

-- 알림: 이벤트 하나를 사용자 한 명에게 보낸 기록. (지금 상태 파일의 _outbox 를 대신함)
CREATE TABLE notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id   INTEGER     NOT NULL REFERENCES stock_events(id) ON DELETE CASCADE,
    user_id    INTEGER     NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    channel    VARCHAR(10) NOT NULL CHECK (channel IN ('console', 'discord', 'telegram')),
    status     VARCHAR(10) NOT NULL DEFAULT 'pending'
               CHECK (status IN ('pending', 'sent', 'failed', 'expired')),
    created_at TIMESTAMP   NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at    TIMESTAMP,                                    -- 보낸 시각 (detected_at 과의 차이 = 알림 지연)
    UNIQUE (event_id, user_id, channel)                      -- 같은 알림을 두 번 보내지 않게
);

CREATE INDEX idx_stock_events_detected ON stock_events (detected_at);
CREATE INDEX idx_notifications_status  ON notifications (status);

-- 기본 데이터
INSERT INTO characters (code, name_ko, name_ja) VALUES
    ('chiikawa',  '치이카와', 'ちいかわ'),
    ('hachiware', '하치와레', 'ハチワレ'),
    ('usagi',     '우사기',   'うさぎ'),
    ('momonga',   '모몽가',   'モモンガ'),
    ('kurimanju', '쿠리만쥬', 'くりまんじゅう'),
    ('rakko',     '랏코',     'ラッコ'),
    ('shisa',     '시사',     'シーサー'),
    ('furuhonya', '후루혼야', '古本屋');

INSERT INTO stores (name, base_url) VALUES ('치이카와 마켓', 'https://chiikawamarket.jp');
