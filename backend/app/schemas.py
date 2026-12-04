"""주고받는 데이터 모양 (수업 21: schemas.py, DTO).

models.py 는 'DB 에 저장되는 모양', 이 파일은 'API 로 주고받는 모양'입니다.
둘을 나누는 이유: DB 에는 암호화된 통관부호가 있지만, 화면에는 가린 값만 보내야 하니까요.
"""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)       # ORM 객체에서 바로 만들 수 있게


# ──────────────── 브랜드·상점
class CharacterOut(ORM):
    code: str
    key: str
    name_ko: str
    name_original: str
    color: str


class FranchiseOut(ORM):
    code: str
    name_ko: str
    characters: list[CharacterOut]


class StoreOut(ORM):
    id: int
    name: str
    base_url: str
    currency: str
    platform: str
    enabled: bool
    franchise_codes: list[str]


# ──────────────── 로그인·내 정보
class DevLoginIn(BaseModel):
    nickname: str = Field(min_length=1, max_length=30)
    admin: bool = False


class TokenOut(BaseModel):
    token: str
    user: "UserOut"


class UserOut(ORM):
    id: int
    nickname: str
    provider: str
    is_admin: bool
    telegram_linked: bool = False
    quiet_start: int | None
    quiet_end: int | None


class UserUpdate(BaseModel):
    nickname: str | None = Field(None, min_length=1, max_length=30)
    quiet_start: int | None = Field(None, ge=0, le=23)
    quiet_end: int | None = Field(None, ge=0, le=23)
    quiet_off: bool = False                                   # true 면 조용한 시간 끄기
    discord_webhook: str | None = None

    @field_validator("discord_webhook")
    @classmethod
    def _webhook(cls, v):
        if v and not v.startswith("https://discord.com/api/webhooks/"):
            raise ValueError("디스코드 웹후크 주소가 아니에요")
        return v


# ──────────────── 구독·찜
class SubscriptionIn(BaseModel):
    key: str = Field(examples=["sanrio:kuromi", "sanrio:*"])


class WatchIn(BaseModel):
    url: str = Field(examples=["https://www.sanrio.com/products/kuromi-plush-8in"])


class WatchOut(BaseModel):
    product_id: int
    store: str
    handle: str
    url: str
    title: str | None
    available: bool | None                                    # 아직 확인 전이면 None


# ──────────────── 입고 소식
class EventOut(BaseModel):
    id: int
    kind: str                                                 # new / restock
    store: str
    currency: str
    title: str | None
    handle: str
    product_url: str
    cart_url: str | None
    price_minor: int | None
    characters: list[str]
    detected_at: datetime


class AnnouncementOut(ORM):
    id: int
    feed_name: str
    franchise_code: str | None
    title: str
    url: str | None
    detected_at: datetime


# ──────────────── 구매대행
class QuoteItem(BaseModel):
    price: float = Field(gt=0, description="현지 통화 가격 (엔·달러)")
    quantity: int = Field(1, ge=1, le=20)


class QuoteIn(BaseModel):
    items: list[QuoteItem] = Field(min_length=1)
    currency: str = "JPY"
    weight_kg: float = Field(1.0, gt=0, le=30)
    mode: str = "buy"


class AddressIn(BaseModel):
    name: str
    address: str
    detail: str = ""
    postal_code: str = ""


class OrderItemIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    title: str = Field(min_length=1, max_length=200)
    option: str = ""
    price: float = Field(gt=0)
    quantity: int = Field(1, ge=1, le=20)

    @field_validator("url")
    @classmethod
    def _url(cls, v):
        return check_http_url(v)


def check_http_url(v):
    """http(s) 주소만 허용. 'javascript:alert(1)' 같은 주소가 화면의 링크가 되면 스크립트가 실행되므로"""
    from urllib.parse import urlparse
    u = urlparse(v.strip())
    if u.scheme not in ("http", "https") or not u.netloc:
        raise ValueError("http:// 또는 https:// 로 시작하는 주소를 넣어 주세요")
    return v.strip()


class OrderIn(BaseModel):
    mode: str = Field("buy", pattern="^(buy|ship)$")
    currency: str = Field("JPY", pattern="^(JPY|USD)$")
    weight_kg: float = Field(1.0, gt=0, le=30)
    items: list[OrderItemIn] = Field(min_length=1, max_length=10)
    recipient_name: str = Field(min_length=2, max_length=50)
    phone: str = Field(pattern=r"^01\d-?\d{3,4}-?\d{4}$")
    customs_code: str = Field(pattern=r"^[Pp]\d{12}$", description="개인통관고유부호 P+숫자 12자리")
    postal_code: str = Field(pattern=r"^\d{5}$")
    address: str = Field(min_length=5, max_length=200)
    address_detail: str = Field("", max_length=100)
    memo: str = Field("", max_length=300)


class OrderItemOut(ORM):
    url: str
    title: str
    option: str
    quantity: int
    unit_price_minor: int


class StatusLogOut(ORM):
    from_status: str | None
    to_status: str
    actor: str
    memo: str
    created_at: datetime


class OrderOut(BaseModel):
    id: int
    code: str
    mode: str
    status: str
    status_label: str
    steps: list[str]
    next_statuses: list[str]
    currency: str
    costs: dict
    recipient_name: str
    recipient_name_en: str
    phone: str                                                # 가린 값 (010-****-5678)
    customs_code: str                                         # 가린 값
    postal_code: str
    address_ko: str
    address_en: str
    warehouse: str | None
    tracking_no: str | None
    items: list[OrderItemOut]
    history: list[StatusLogOut]
    photos: list[str]
    paid: bool
    created_at: datetime


class StatusChangeIn(BaseModel):
    to_status: str
    memo: str = ""
    tracking_no: str | None = None
    warehouse_code: str | None = None


class PaymentConfirmIn(BaseModel):
    payment_key: str
    amount: int


TokenOut.model_rebuild()
