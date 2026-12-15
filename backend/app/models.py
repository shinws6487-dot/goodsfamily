"""ORM 모델 (수업 21: models.py) — DB 의 표 ↔ 파이썬 클래스.

알림 부분(1·2단계)은 docs/create.sql 과 같은 표·같은 칸입니다. (tests/test_backend.py 가 확인)
구매대행 부분(3단계)은 orders 로 시작하는 표들입니다.
비유: create.sql 은 '설계도', 이 파일은 그 설계도를 파이썬이 알아듣는 말로 옮긴 것.
"""
import json
from datetime import date, datetime, timezone

from sqlalchemy import (BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint,
                        Integer, SmallInteger, String, Text, TypeDecorator, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow():
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """시각은 항상 UTC 로 저장하고, 읽을 때 'UTC 입니다' 표시(+00:00)를 붙입니다.
    SQLite 는 시간대 정보를 버려서, 표시가 없으면 화면(브라우저)이 한국 시각으로 잘못 읽음 (9시간 차이)"""
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return value.astimezone(timezone.utc) if value is not None and value.tzinfo else value

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def now_col():
    return mapped_column(UTCDateTime, default=utcnow, nullable=False)


# ════════════════════════════════════════ 사용자
class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nickname: Mapped[str] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(200), unique=True)         # 소셜 로그인에서 받은 이메일
    provider: Mapped[str] = mapped_column(String(10), default="dev")           # dev / kakao / google / telegram
    provider_id: Mapped[str | None] = mapped_column(String(100))               # 카카오·구글의 회원 번호
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    telegram_chat_id: Mapped[str | None] = mapped_column(String(30), unique=True)
    telegram_link_nonce: Mapped[str | None] = mapped_column(String(16))      # 텔레그램 연결 코드의 한 번용 값
    discord_webhook: Mapped[str | None] = mapped_column(String(300))
    quiet_start: Mapped[int | None] = mapped_column(SmallInteger)              # 조용한 시간 (예: 0시~7시)
    quiet_end: Mapped[int | None] = mapped_column(SmallInteger)
    # 알림 채널 켜고 끄기 {"telegram": true, "discord": false, ...}. 연결만 되어 있고 여기서 끄면 안 보냄
    channel_prefs: Mapped[str] = mapped_column(Text, default="{}")
    # 알림 종류 켜고 끄기 {"new": true, "restock": true, "price": false, "notice": true, "release": true}
    alert_prefs: Mapped[str] = mapped_column(Text, default="{}")
    inbox_read_at: Mapped[datetime | None] = mapped_column(UTCDateTime)        # 알림함을 여기까지 읽음 (이후 알림 = 안 읽음)
    phone_enc: Mapped[str | None] = mapped_column(Text)                        # 카카오 알림톡 받을 번호 (암호문)
    kakao_consent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)     # 알림톡 수신 동의 시각
    created_at: Mapped[datetime] = now_col()
    __table_args__ = (UniqueConstraint("provider", "provider_id"),)

    subscriptions = relationship("Subscription", cascade="all, delete-orphan", back_populates="user")
    push_subscriptions = relationship("PushSubscription", cascade="all, delete-orphan", back_populates="user")
    brand_subscriptions = relationship("BrandSubscription", cascade="all, delete-orphan", back_populates="user")
    watches = relationship("Watch", cascade="all, delete-orphan", back_populates="user")
    memos = relationship("CalendarMemo", cascade="all, delete-orphan", order_by="CalendarMemo.day")
    collection = relationship("CollectionItem", cascade="all, delete-orphan", order_by="CollectionItem.bought_on.desc()")


# ════════════════════════════════════════ 브랜드·캐릭터·상점
class Franchise(Base):
    __tablename__ = "franchises"
    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    name_ko: Mapped[str] = mapped_column(String(30))
    characters = relationship("Character", back_populates="franchise", order_by="Character.sort")


class Character(Base):
    __tablename__ = "characters"
    franchise_code: Mapped[str] = mapped_column(ForeignKey("franchises.code"), primary_key=True)
    code: Mapped[str] = mapped_column(String(30), primary_key=True)            # 복합 키 (브랜드, 코드)
    name_ko: Mapped[str] = mapped_column(String(30))
    name_original: Mapped[str] = mapped_column(String(50))
    color: Mapped[str] = mapped_column(String(7))
    sort: Mapped[int] = mapped_column(Integer, default=0)                      # 화면에 보일 순서
    franchise = relationship("Franchise", back_populates="characters")

    @property
    def key(self):
        return f"{self.franchise_code}:{self.code}"


class Store(Base):
    __tablename__ = "stores"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    base_url: Mapped[str] = mapped_column(String(200), unique=True)
    currency: Mapped[str] = mapped_column(String(3), default="JPY")
    platform: Mapped[str] = mapped_column(String(20), default="shopify")       # 수집기 종류 (shopify / jsonld)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    options: Mapped[str] = mapped_column(Text, default="{}")                   # 수집기 설정 JSON (product_prefix 등)
    franchise_links = relationship("StoreFranchise", cascade="all, delete-orphan")

    @property
    def franchise_codes(self):
        return [link.franchise_code for link in self.franchise_links]

    @property
    def opts(self):
        return json.loads(self.options or "{}")

    @property
    def note(self):                      # 연결 상태 설명 (예: "사이트맵이 403 이라 자동 확인 불가")
        return self.opts.get("note")

    @property
    def kind(self):                      # shop(공식 판매몰) / brand(판매 없는 브랜드 사이트)
        return self.opts.get("kind", "shop")

    @property
    def site_url(self):                  # 사람이 여는 주소 (테스트용 file: 상점은 shop_url)
        return self.opts.get("shop_url", self.base_url).rstrip("/")


class StoreFranchise(Base):
    __tablename__ = "store_franchises"
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), primary_key=True)
    franchise_code: Mapped[str] = mapped_column(ForeignKey("franchises.code"), primary_key=True)


# ════════════════════════════════════════ 상품·옵션
class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"))
    handle: Mapped[str] = mapped_column(String(100))
    shop_product_id: Mapped[int | None] = mapped_column(BigInteger)
    title: Mapped[str | None] = mapped_column(String(200))
    tags: Mapped[str | None] = mapped_column(String(500))
    published_at: Mapped[str | None] = mapped_column(String(40))               # 공식몰 공개 시각 (지연 측정)
    # AI(또는 규칙)가 정리한 상품 정보 — backend/app/ai.py
    name_ko: Mapped[str | None] = mapped_column(String(200))                   # 한국어 상품명
    summary_ko: Mapped[str | None] = mapped_column(String(300))                # 한 줄 소개
    category: Mapped[str | None] = mapped_column(String(20))                   # plush / keychain / apparel …
    weight_kg: Mapped[float | None] = mapped_column()                          # 예상 무게 (구매대행 견적용)
    ai_source: Mapped[str | None] = mapped_column(String(10))                  # ai / rule
    first_seen_at: Mapped[datetime] = now_col()
    last_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    __table_args__ = (UniqueConstraint("store_id", "handle"),)

    store = relationship("Store")
    variants = relationship("Variant", cascade="all, delete-orphan", back_populates="product")
    character_links = relationship("ProductCharacter", cascade="all, delete-orphan")


class Variant(Base):
    __tablename__ = "variants"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    shop_variant_id: Mapped[str] = mapped_column(String(64))                   # JSON-LD 몰은 SKU 라서 문자열
    title: Mapped[str | None] = mapped_column(String(100))
    price_minor: Mapped[int | None] = mapped_column(Integer)                   # 100배 정수 (¥1,980 → 198000)
    available: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = now_col()
    __table_args__ = (UniqueConstraint("product_id", "shop_variant_id"),)
    product = relationship("Product", back_populates="variants")
    price_history = relationship("PriceHistory", cascade="all, delete-orphan", order_by="PriceHistory.id")


class PriceHistory(Base):
    """옵션 가격이 바뀔 때마다 한 줄 (같은 가격이면 쌓지 않음) → '지금이 최저가인지' 알려 줌"""
    __tablename__ = "price_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    variant_id: Mapped[int] = mapped_column(ForeignKey("variants.id", ondelete="CASCADE"), index=True)
    price_minor: Mapped[int] = mapped_column(Integer)
    recorded_at: Mapped[datetime] = now_col()


class ProductCharacter(Base):
    __tablename__ = "product_characters"
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    franchise_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    character_code: Mapped[str] = mapped_column(String(30), primary_key=True)
    __table_args__ = (ForeignKeyConstraint(["franchise_code", "character_code"],
                                           ["characters.franchise_code", "characters.code"]),)


# ════════════════════════════════════════ 구독·찜 (N:N 가운데 표)
class Subscription(Base):
    __tablename__ = "subscriptions"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    franchise_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    character_code: Mapped[str] = mapped_column(String(30), primary_key=True)
    created_at: Mapped[datetime] = now_col()
    __table_args__ = (ForeignKeyConstraint(["franchise_code", "character_code"],
                                           ["characters.franchise_code", "characters.code"]),)
    user = relationship("User", back_populates="subscriptions")


class BrandSubscription(Base):
    __tablename__ = "brand_subscriptions"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    franchise_code: Mapped[str] = mapped_column(ForeignKey("franchises.code"), primary_key=True)
    created_at: Mapped[datetime] = now_col()
    user = relationship("User", back_populates="brand_subscriptions")


class Watch(Base):
    __tablename__ = "watches"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    target_minor: Mapped[int | None] = mapped_column(Integer)                  # 목표 가격(100배 정수). 있으면 이 값 이하일 때만 가격 알림
    created_at: Mapped[datetime] = now_col()
    user = relationship("User", back_populates="watches")
    product = relationship("Product")


# ════════════════════════════════════════ 이벤트·알림·공지
class StockEvent(Base):
    __tablename__ = "stock_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    variant_id: Mapped[int | None] = mapped_column(ForeignKey("variants.id", ondelete="SET NULL"))
    old_price_minor: Mapped[int | None] = mapped_column(Integer)               # 가격 인하(price)일 때 내리기 전 가격
    detected_at: Mapped[datetime] = now_col()
    __table_args__ = (CheckConstraint("kind IN ('new', 'restock', 'price')"),)
    product = relationship("Product")
    variant = relationship("Variant")


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("stock_events.id", ondelete="CASCADE"))
    announcement_id: Mapped[int | None] = mapped_column(ForeignKey("announcements.id", ondelete="CASCADE"))
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))   # 구매대행 진행 알림
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    channel: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10), default="pending")
    text: Mapped[str] = mapped_column(Text, default="")                        # 보낼 메시지 (다시 보낼 때 사용)
    link: Mapped[str | None] = mapped_column(String(500))                      # 웹 푸시를 눌렀을 때 열 주소
    created_at: Mapped[datetime] = now_col()
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    __table_args__ = (
        UniqueConstraint("event_id", "user_id", "channel"),
        UniqueConstraint("announcement_id", "user_id", "channel"),
        CheckConstraint("channel IN ('console', 'discord', 'telegram', 'webpush', 'kakao')"),
        CheckConstraint("status IN ('pending', 'held', 'sent', 'failed', 'expired')"),
    )
    event = relationship("StockEvent")


class Announcement(Base):
    __tablename__ = "announcements"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    feed_name: Mapped[str] = mapped_column(String(50))
    guid: Mapped[str] = mapped_column(String(300), unique=True)
    franchise_code: Mapped[str | None] = mapped_column(ForeignKey("franchises.code"))
    title: Mapped[str] = mapped_column(String(300))
    url: Mapped[str | None] = mapped_column(String(500))
    release_on: Mapped[date | None] = mapped_column(Date, index=True)          # 제목에서 찾은 발매·접수일 (release.py) → 캘린더
    detected_at: Mapped[datetime] = now_col()


class CalendarMemo(Base):
    """캘린더에 내가 직접 적은 일정 (팝업스토어, 예약 마감 등)"""
    __tablename__ = "calendar_memos"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    day: Mapped[date] = mapped_column(Date)
    title: Mapped[str] = mapped_column(String(100))


class CollectionItem(Base):
    """내 컬렉션(소장 굿즈) 한 개. 얼마 썼는지 합계를 보여 주는 '덕질 가계부'"""
    __tablename__ = "collection_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    character_key: Mapped[str | None] = mapped_column(String(55))              # 예: sanrio:kuromi (색 동그라미용)
    price_krw: Mapped[int] = mapped_column(Integer, default=0)
    bought_on: Mapped[date] = mapped_column(Date)


class PushSubscription(Base):
    """웹 푸시 구독 (브라우저 하나 = 한 줄). 브라우저가 준 주소(endpoint)와 암호화 열쇠를 저장"""
    __tablename__ = "push_subscriptions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    endpoint: Mapped[str] = mapped_column(String(600), unique=True)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = now_col()
    user = relationship("User", back_populates="push_subscriptions")


class MonitorState(Base):
    """감시기의 기억(기준선·찜 커서 등). 예전 state.json 파일을 대신하는 '이름 → JSON' 보관함"""
    __tablename__ = "monitor_state"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="{}")


# ════════════════════════════════════════ 3단계: 구매대행
class Warehouse(Base):
    """해외 창고 파트너 (직접 창고를 두지 않고 계약한 파트너 창고를 씀)"""
    __tablename__ = "warehouses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(50))
    country: Mapped[str] = mapped_column(String(2))                             # JP / US
    address: Mapped[str] = mapped_column(String(300))
    note: Mapped[str] = mapped_column(String(300), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)                 # 예: KK261204-0001 (고객에게 보이는 번호)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    mode: Mapped[str] = mapped_column(String(10))                              # buy(구매대행) / ship(배송대행)
    status: Mapped[str] = mapped_column(String(15), default="requested")
    currency: Mapped[str] = mapped_column(String(3))
    country: Mapped[str] = mapped_column(String(2))                            # 물건이 출발하는 나라 (JP / US)
    weight_kg: Mapped[float] = mapped_column(default=1.0)
    # 비용 (원). 신청할 때의 견적을 그대로 저장 → 나중에 환율이 바뀌어도 금액이 안 바뀜
    fx_rate: Mapped[float] = mapped_column(default=0)
    goods_krw: Mapped[int] = mapped_column(Integer, default=0)
    local_shipping_krw: Mapped[int] = mapped_column(Integer, default=0)
    fee_krw: Mapped[int] = mapped_column(Integer, default=0)
    intl_shipping_krw: Mapped[int] = mapped_column(Integer, default=0)
    duty_krw: Mapped[int] = mapped_column(Integer, default=0)
    vat_krw: Mapped[int] = mapped_column(Integer, default=0)
    total_krw: Mapped[int] = mapped_column(Integer, default=0)                 # 고객이 결제할 금액
    # 받는 분 (개인정보: 전화·통관부호는 암호화해서 저장, 화면에는 가려서 보여 줌)
    recipient_name: Mapped[str] = mapped_column(String(50))
    recipient_name_en: Mapped[str] = mapped_column(String(100))
    phone_enc: Mapped[str] = mapped_column(Text)
    customs_code_enc: Mapped[str] = mapped_column(Text)
    postal_code: Mapped[str] = mapped_column(String(5))
    address_ko: Mapped[str] = mapped_column(String(300))
    address_en: Mapped[str] = mapped_column(String(300))
    memo: Mapped[str] = mapped_column(String(300), default="")
    warehouse_id: Mapped[int | None] = mapped_column(ForeignKey("warehouses.id"))
    tracking_no: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = now_col()
    updated_at: Mapped[datetime] = now_col()
    __table_args__ = (CheckConstraint("mode IN ('buy', 'ship')"),)

    user = relationship("User")
    warehouse = relationship("Warehouse")
    items = relationship("OrderItem", cascade="all, delete-orphan", back_populates="order")
    history = relationship("OrderStatusLog", cascade="all, delete-orphan", order_by="OrderStatusLog.id")
    payments = relationship("Payment", cascade="all, delete-orphan", order_by="Payment.id")
    photos = relationship("InspectionPhoto", cascade="all, delete-orphan")


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(String(500))                              # 공식몰에 없는 상품도 링크로 요청 가능
    title: Mapped[str] = mapped_column(String(200))
    option: Mapped[str] = mapped_column(String(100), default="")
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    unit_price_minor: Mapped[int] = mapped_column(Integer)                     # 현지 통화 100배 정수
    order = relationship("Order", back_populates="items")


class OrderStatusLog(Base):
    """주문 상태가 바뀐 기록 (누가·언제·무엇에서 무엇으로). 고객 화면의 '진행 단계'에 씀"""
    __tablename__ = "order_status_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    from_status: Mapped[str | None] = mapped_column(String(15))
    to_status: Mapped[str] = mapped_column(String(15))
    actor: Mapped[str] = mapped_column(String(30))                             # customer / admin:닉네임 / system
    memo: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = now_col()


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(10))                          # mock / toss
    payment_key: Mapped[str | None] = mapped_column(String(200), unique=True)  # PG 가 준 결제 번호
    amount_krw: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="ready")           # ready / paid / refunded / failed
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    refunded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    __table_args__ = (CheckConstraint("status IN ('ready', 'paid', 'refunded', 'failed')"),)


class InspectionPhoto(Base):
    __tablename__ = "inspection_photos"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(100))                         # 서버가 만든 무작위 이름 (원래 이름 안 씀)
    created_at: Mapped[datetime] = now_col()
