-- 콕알림 물리 모델 (1단계: 알림 서비스, 전 세계 여러 공식몰·여러 브랜드) — docs/db-design.md 의 "4. 물리적 모델링" 을 SQL 로 옮긴 것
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
    quiet_start      SMALLINT,                               -- 조용한 시간 시작(시). 예: 0
    quiet_end        SMALLINT,                               -- 조용한 시간 끝(시). 예: 7 → 0시~7시 알림은 모았다가 7시에
    telegram_link_nonce VARCHAR(16),                         -- 텔레그램 연결 코드의 한 번용 값 (쓰면 지움)
    channel_prefs    TEXT         NOT NULL DEFAULT '{}',     -- 채널 켜고 끄기 {"telegram": true, "kakao": false}
    alert_prefs      TEXT         NOT NULL DEFAULT '{}',     -- 알림 종류 켜고 끄기 {"new": true, "price": false}
    inbox_read_at    TIMESTAMP,                              -- 알림함을 어디까지 읽었는지 (이후 알림 = 안 읽음)
    phone_enc        TEXT,                                   -- 카카오 알림톡 번호 (암호문)
    kakao_consent_at TIMESTAMP,                              -- 알림톡 수신 동의 시각
    created_at       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP   -- 자동 날짜 도장
);

-- 브랜드(작품): 치이카와, 산리오, BT21 … (monitor/franchises.json 과 같은 내용)
CREATE TABLE franchises (
    code    VARCHAR(20) PRIMARY KEY,                         -- 예: sanrio
    name_ko VARCHAR(30) NOT NULL                             -- 예: 산리오
);

-- 캐릭터: 브랜드 + 코드 둘이 짝으로 하나를 가리킴 (다른 브랜드에 같은 코드가 있어도 OK)
CREATE TABLE characters (
    franchise_code VARCHAR(20) NOT NULL REFERENCES franchises(code),
    code           VARCHAR(30) NOT NULL,                     -- 예: kuromi
    name_ko        VARCHAR(30) NOT NULL,                     -- 예: 쿠로미
    name_original  VARCHAR(50) NOT NULL,                     -- 예: Kuromi (상품명에서 찾을 대표 글자)
    color          CHAR(7)     NOT NULL,                     -- 화면의 색 동그라미 (공식 그림 대신)
    PRIMARY KEY (franchise_code, code)
);

-- 공식몰
CREATE TABLE stores (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     VARCHAR(50)  NOT NULL,
    base_url VARCHAR(200) NOT NULL UNIQUE,                   -- 예: https://www.sanrio.com
    currency CHAR(3)      NOT NULL DEFAULT 'JPY',            -- 가격 통화 (JPY, USD …)
    platform VARCHAR(20)  NOT NULL DEFAULT 'shopify',        -- 수집기 종류: shopify / jsonld (monitor/collectors/)
    enabled  BOOLEAN      NOT NULL DEFAULT 1                 -- 0 이면 감시하지 않음 (확인 전인 몰)
);

-- 상점 ↔ 브랜드 (N:N): 어느 공식몰이 어느 브랜드를 파는지. 예: 토키도키 몰 = 토키도키 + 산리오 콜라보
CREATE TABLE store_franchises (
    store_id       INTEGER     NOT NULL REFERENCES stores(id) ON DELETE CASCADE,
    franchise_code VARCHAR(20) NOT NULL REFERENCES franchises(code),
    PRIMARY KEY (store_id, franchise_code)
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
    name_ko         VARCHAR(200),                            -- AI(또는 규칙)가 정리한 한국어 이름
    summary_ko      VARCHAR(300),                            -- 한 줄 소개
    category        VARCHAR(20),                             -- 품목 (plush, keychain, apparel …) → 관세율·무게
    weight_kg       REAL,                                    -- 예상 무게 (구매대행 견적)
    ai_source       VARCHAR(10),                             -- ai / rule
    UNIQUE (store_id, handle)                                -- 같은 상점에 같은 상품은 한 줄만
);

-- 옵션(variant): 사이즈·종류별 재고. 재입고는 이 표의 available 이 false → true 로 바뀌는 것
CREATE TABLE variants (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id      INTEGER      NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    shop_variant_id BIGINT       NOT NULL UNIQUE,            -- 장바구니 링크 /cart/{이 번호}:1 에 쓰임
    title           VARCHAR(100),                            -- 예: M, L, Default Title
    price_minor     INTEGER,                                 -- .js 가격 그대로(100배 정수). ¥1,980 → 198000, $55.00 → 5500. 통화는 stores.currency
    available       BOOLEAN      NOT NULL,
    updated_at      TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 가격 기록: 옵션 가격이 바뀔 때마다 한 줄. 옵션 1 : N. 같은 가격이면 쌓지 않음
CREATE TABLE price_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    variant_id  INTEGER   NOT NULL REFERENCES variants(id) ON DELETE CASCADE,
    price_minor INTEGER   NOT NULL,                          -- 100배 정수
    recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 상품 ↔ 캐릭터 (N:N 을 풀어 주는 가운데 표). 상품 하나에 캐릭터 여럿이 나올 수 있음
CREATE TABLE product_characters (
    product_id     INTEGER     NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    franchise_code VARCHAR(20) NOT NULL,
    character_code VARCHAR(30) NOT NULL,
    PRIMARY KEY (product_id, franchise_code, character_code),
    FOREIGN KEY (franchise_code, character_code) REFERENCES characters(franchise_code, code)
);

-- 캐릭터 구독 (사용자 ↔ 캐릭터, N:N) → 신상품 알림
CREATE TABLE subscriptions (
    user_id        INTEGER     NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    franchise_code VARCHAR(20) NOT NULL,
    character_code VARCHAR(30) NOT NULL,
    created_at     TIMESTAMP   NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, franchise_code, character_code),
    FOREIGN KEY (franchise_code, character_code) REFERENCES characters(franchise_code, code)
);

-- 브랜드 전체 구독 (사용자 ↔ 브랜드, N:N) → 그 브랜드 신상품 전부 (설정의 'sanrio:*')
CREATE TABLE brand_subscriptions (
    user_id        INTEGER     NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    franchise_code VARCHAR(20) NOT NULL REFERENCES franchises(code),
    created_at     TIMESTAMP   NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, franchise_code)
);

-- 찜 (사용자 ↔ 상품, N:N) → 재입고 알림
CREATE TABLE watches (
    user_id    INTEGER   NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    product_id INTEGER   NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    target_minor INTEGER,                                    -- 목표 가격(100배 정수). 있으면 이 값 이하일 때만 가격 알림
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, product_id)
);

-- 입고 이벤트: 감시기가 찾은 '신상품'·'재입고'·'가격 인하' 한 건
CREATE TABLE stock_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        VARCHAR(10) NOT NULL CHECK (kind IN ('new', 'restock', 'price')),
    product_id  INTEGER     NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    variant_id  INTEGER     REFERENCES variants(id) ON DELETE SET NULL,   -- 재입고는 어떤 옵션인지
    old_price_minor INTEGER,                                 -- 가격 인하일 때 내리기 전 가격
    detected_at TIMESTAMP   NOT NULL DEFAULT CURRENT_TIMESTAMP           -- 알림 지연 측정의 시작 시각
);

-- 알림: 이벤트 하나를 사용자 한 명에게 보낸 기록. (지금 상태 파일의 _outbox 를 대신함)
CREATE TABLE notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id   INTEGER     NOT NULL REFERENCES stock_events(id) ON DELETE CASCADE,
    user_id    INTEGER     NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    channel    VARCHAR(10) NOT NULL CHECK (channel IN ('console', 'discord', 'telegram', 'webpush', 'kakao')),
    link       VARCHAR(500),                                 -- 웹 푸시를 눌렀을 때 열 주소
    order_id   INTEGER,                                      -- 구매대행 진행 알림이면 주문 번호 (orders 표는 ORM: backend/app/models.py)
    status     VARCHAR(10) NOT NULL DEFAULT 'pending'
               CHECK (status IN ('pending', 'held', 'sent', 'failed', 'expired')),   -- held = 조용한 시간이라 미룸
    created_at TIMESTAMP   NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at    TIMESTAMP,                                    -- 보낸 시각 (detected_at 과의 차이 = 알림 지연)
    UNIQUE (event_id, user_id, channel)                      -- 같은 알림을 두 번 보내지 않게
);

-- 웹 푸시 구독: 브라우저(기기) 하나 = 한 줄. 사용자 1 : N
CREATE TABLE push_subscriptions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    endpoint   VARCHAR(600) NOT NULL UNIQUE,                 -- 브라우저 푸시 서비스의 '사서함 주소'
    p256dh     VARCHAR(200) NOT NULL,                        -- 메시지 암호화 열쇠 (브라우저가 줌)
    auth       VARCHAR(100) NOT NULL,
    created_at TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 공식 공지: 공식몰 블로그 RSS/Atom 의 새 글 (예약·추첨 안내). 상품이 아니라서 stock_events 와 따로
CREATE TABLE announcements (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    feed_name      VARCHAR(50)  NOT NULL,                    -- 예: 치이카와 마켓 공지
    guid           VARCHAR(300) NOT NULL UNIQUE,             -- 피드의 글 번호 (같은 글은 한 번만)
    franchise_code VARCHAR(20)  REFERENCES franchises(code),
    title          VARCHAR(300) NOT NULL,
    url            VARCHAR(500),
    release_on     DATE,                                     -- 제목에서 찾은 발매·접수일 → 발매 캘린더
    detected_at    TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 내 일정: 캘린더에 직접 적은 메모. 사용자 1 : N
CREATE TABLE calendar_memos (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day     DATE         NOT NULL,
    title   VARCHAR(100) NOT NULL
);

-- 내 컬렉션: 소장한 굿즈와 쓴 돈. 사용자 1 : N
CREATE TABLE collection_items (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title         VARCHAR(200) NOT NULL,
    character_key VARCHAR(55),                               -- 예: sanrio:kuromi (직접 적은 굿즈라 참조키는 걸지 않음)
    price_krw     INTEGER      NOT NULL DEFAULT 0,
    bought_on     DATE         NOT NULL
);

CREATE INDEX idx_stock_events_detected ON stock_events (detected_at);
CREATE INDEX idx_notifications_status  ON notifications (status);

-- 기본 데이터 (monitor/franchises.json, monitor/config.example.json 에서 만든 것 — 둘을 고치면 여기도 같이)
INSERT INTO franchises (code, name_ko) VALUES
    ('chiikawa', '치이카와'),
    ('nagano', '나가노 캐릭터즈'),
    ('sanrio', '산리오'),
    ('tokidoki', '토키도키'),
    ('bt21', 'BT21'),
    ('linefriends', '라인프렌즈'),
    ('pokemon', '포켓몬'),
    ('popmart', '팝마트'),
    ('jellycat', '젤리캣'),
    ('smiski', '스미스키'),
    ('sonnyangel', '소니엔젤'),
    ('sanx', '산엑스');

INSERT INTO characters (franchise_code, code, name_ko, name_original, color) VALUES
    ('chiikawa', 'chiikawa', '치이카와', 'ちいかわ', '#fff1f4'),
    ('chiikawa', 'hachiware', '하치와레', 'ハチワレ', '#cfe6fb'),
    ('chiikawa', 'usagi', '우사기', 'うさぎ', '#fff0b8'),
    ('chiikawa', 'momonga', '모몽가', 'モモンガ', '#e6defa'),
    ('chiikawa', 'kurimanju', '쿠리만쥬', 'くりまんじゅう', '#f1d9bd'),
    ('chiikawa', 'rakko', '랏코', 'ラッコ', '#dfe5ea'),
    ('chiikawa', 'shisa', '시사', 'シーサー', '#ffd8b8'),
    ('chiikawa', 'furuhonya', '후루혼야', '古本屋', '#d6eed2'),
    ('nagano', 'kuma', '농담곰', 'くま', '#f4f1ec'),
    ('nagano', 'pug', '퍼그', 'パグ', '#f0dcc2'),
    ('nagano', 'azarashi', '물범', 'アザラシ', '#e3ecf3'),
    ('nagano', 'mogura', '두더지 고로케', 'もぐら', '#ead9c9'),
    ('nagano', 'chupacabra', '추파카브라', 'チュパカブラ', '#dff0e1'),
    ('sanrio', 'hello_kitty', '헬로키티', 'Hello Kitty', '#ffd6e0'),
    ('sanrio', 'my_melody', '마이멜로디', 'My Melody', '#ffe0ec'),
    ('sanrio', 'kuromi', '쿠로미', 'Kuromi', '#e2d7f5'),
    ('sanrio', 'cinnamoroll', '시나모롤', 'Cinnamoroll', '#d9efff'),
    ('sanrio', 'pompompurin', '폼폼푸린', 'Pompompurin', '#fff1b8'),
    ('sanrio', 'pochacco', '포차코', 'Pochacco', '#e8f4ff'),
    ('sanrio', 'keroppi', '케로피', 'Keroppi', '#d8f2d0'),
    ('sanrio', 'badtz_maru', '배드바츠마루', 'Badtz-Maru', '#e5e5ea'),
    ('sanrio', 'little_twin_stars', '키키라라', 'Little Twin Stars', '#fde3f6'),
    ('sanrio', 'gudetama', '구데타마', 'Gudetama', '#fff4c7'),
    ('tokidoki', 'unicorno', '유니코르노', 'Unicorno', '#fbe3ff'),
    ('tokidoki', 'mermicorno', '메르미코르노', 'Mermicorno', '#d8f4f4'),
    ('tokidoki', 'donutella', '도넛텔라', 'Donutella', '#ffdfe8'),
    ('tokidoki', 'bambino', '밤비노', 'Bambino', '#e9f0d6'),
    ('bt21', 'koya', '코야', 'KOYA', '#dbe4ff'),
    ('bt21', 'rj', '알제이', 'RJ', '#fff6ea'),
    ('bt21', 'shooky', '슈키', 'SHOOKY', '#f3e2cf'),
    ('bt21', 'mang', '망', 'MANG', '#e9e0f7'),
    ('bt21', 'chimmy', '치미', 'CHIMMY', '#fff3c4'),
    ('bt21', 'tata', '타타', 'TATA', '#ffd9de'),
    ('bt21', 'cooky', '쿠키', 'COOKY', '#ffe1ef'),
    ('bt21', 'van', '반', 'VAN', '#e4e7ec'),
    ('linefriends', 'brown', '브라운', 'BROWN', '#ecd9c6'),
    ('linefriends', 'cony', '코니', 'CONY', '#fafafa'),
    ('linefriends', 'sally', '샐리', 'SALLY', '#fff4b0'),
    ('linefriends', 'minini', '미니니', 'minini', '#ffe6f0'),
    ('pokemon', 'pikachu', '피카츄', 'ピカチュウ', '#fff3a8'),
    ('pokemon', 'eevee', '이브이', 'イーブイ', '#f1dcc0'),
    ('pokemon', 'snorlax', '잠만보', 'カビゴン', '#d7e6ea'),
    ('pokemon', 'psyduck', '고라파덕', 'コダック', '#fff0b0'),
    ('pokemon', 'gengar', '팬텀', 'ゲンガー', '#e2d6f2'),
    ('pokemon', 'mimikyu', '따라큐', 'ミミッキュ', '#fbf0cf'),
    ('popmart', 'labubu', '라부부', 'Labubu', '#f6dccf'),
    ('popmart', 'skullpanda', '스컬판다', 'Skullpanda', '#e4e4ec'),
    ('popmart', 'crybaby', '크라이베이비', 'Crybaby', '#ffdbe6'),
    ('popmart', 'hirono', '히로노', 'Hirono', '#e6e1d8'),
    ('popmart', 'molly', '몰리', 'Molly', '#fde1d6'),
    ('popmart', 'dimoo', '디무', 'Dimoo', '#dbeafb'),
    ('jellycat', 'bunny', '버니', 'Bunny', '#f3e6da'),
    ('jellycat', 'bartholomew', '바솔로뮤 베어', 'Bartholomew', '#ead3b8'),
    ('jellycat', 'amuseable', '어뮤저블', 'Amuseable', '#fff0d0'),
    ('smiski', 'smiski', '스미스키', 'Smiski', '#e3f5d4'),
    ('sonnyangel', 'sonny_angel', '소니엔젤', 'Sonny Angel', '#ffe7d6'),
    ('sonnyangel', 'hipper', '히퍼', 'Hipper', '#e0eefc'),
    ('sanx', 'rilakkuma', '리락쿠마', 'リラックマ', '#f1d9b5'),
    ('sanx', 'korilakkuma', '코리락쿠마', 'コリラックマ', '#fdf6f0'),
    ('sanx', 'kiiroitori', '키이로이토리', 'キイロイトリ', '#fff3a0'),
    ('sanx', 'sumikko', '스밋코구라시', 'すみっコぐらし', '#e8f2e0');

-- enabled = 0 인 몰: 자동 확인이 막혀 있거나(사이트맵 없음·403) 판매하지 않는 브랜드 사이트 (2026-12-04 확인, config 의 note)
INSERT INTO stores (name, base_url, currency, platform, enabled) VALUES
    ('치이카와 마켓', 'https://chiikawamarket.jp', 'JPY', 'shopify', 1),
    ('나가노 마켓', 'https://nagano-market.jp', 'JPY', 'shopify', 1),
    ('치이카와 모구모구 혼포', 'https://chiikawamogumogu.shop', 'JPY', 'shopify', 1),
    ('산리오 미국', 'https://www.sanrio.com', 'USD', 'shopify', 1),
    ('토키도키', 'https://www.tokidoki.it', 'USD', 'shopify', 1),
    ('라인프렌즈 미국', 'https://store.linefriends.com', 'USD', 'shopify', 1),
    ('산리오 일본', 'https://shop.sanrio.co.jp', 'JPY', 'jsonld', 0),
    ('포켓몬센터 온라인', 'https://www.pokemoncenter-online.com', 'JPY', 'jsonld', 0),
    ('팝마트 미국', 'https://www.popmart.com', 'USD', 'jsonld', 0),
    ('젤리캣 (영국)', 'https://jellycat.com', 'GBP', 'jsonld', 1),
    ('스미스키', 'https://www.smiski.com', 'USD', 'jsonld', 0),
    ('소니엔젤', 'https://www.sonnyangel.com', 'JPY', 'jsonld', 0),
    ('산엑스 넷숍', 'https://www.san-x.co.jp', 'JPY', 'jsonld', 0);

INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'chiikawa' FROM stores WHERE base_url = 'https://chiikawamarket.jp';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'nagano' FROM stores WHERE base_url = 'https://nagano-market.jp';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'chiikawa' FROM stores WHERE base_url = 'https://nagano-market.jp';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'chiikawa' FROM stores WHERE base_url = 'https://chiikawamogumogu.shop';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'sanrio' FROM stores WHERE base_url = 'https://www.sanrio.com';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'tokidoki' FROM stores WHERE base_url = 'https://www.tokidoki.it';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'sanrio' FROM stores WHERE base_url = 'https://www.tokidoki.it';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'bt21' FROM stores WHERE base_url = 'https://store.linefriends.com';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'linefriends' FROM stores WHERE base_url = 'https://store.linefriends.com';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'sanrio' FROM stores WHERE base_url = 'https://shop.sanrio.co.jp';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'pokemon' FROM stores WHERE base_url = 'https://www.pokemoncenter-online.com';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'popmart' FROM stores WHERE base_url = 'https://www.popmart.com';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'jellycat' FROM stores WHERE base_url = 'https://jellycat.com';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'smiski' FROM stores WHERE base_url = 'https://www.smiski.com';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'sonnyangel' FROM stores WHERE base_url = 'https://www.sonnyangel.com';
INSERT INTO store_franchises (store_id, franchise_code) SELECT id, 'sanx' FROM stores WHERE base_url = 'https://www.san-x.co.jp';
