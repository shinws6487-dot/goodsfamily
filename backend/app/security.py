"""보안 도구: 개인정보 암호화, 로그인 토큰, 화면용 가리기.

- 암호화(Fernet): 통관부호·전화번호는 DB 에 '자물쇠 상자'에 넣어 저장합니다. DB 파일이 새어도 열쇠(.env)가 없으면 못 읽음.
- 로그인 토큰: '사용자 번호 + 만료 시각'에 비밀 열쇠로 도장(HMAC 서명)을 찍은 문자열. 도장이 맞아야 믿습니다.
"""
import base64
import hashlib
import hmac
import time

from cryptography.fernet import Fernet, InvalidToken

from .settings import settings

TOKEN_TTL = 14 * 24 * 60 * 60          # 로그인 유지 14일


def _fernet():
    key = settings.data_key or settings.secret_key
    # Fernet 은 32바이트 열쇠가 필요 → 아무 길이의 비밀 문자열을 SHA-256 으로 32바이트로 만듦
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("data:" + key).encode()).digest()))


def encrypt(text):
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token):
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return ""                       # 열쇠가 바뀌었거나 깨진 값


def _sign(message):
    return hmac.new(settings.secret_key.encode(), message.encode(), hashlib.sha256).hexdigest()[:32]


def make_token(user_id, ttl=TOKEN_TTL, now=None):
    expires = int((now or time.time()) + ttl)
    body = f"{user_id}.{expires}"
    return f"{body}.{_sign(body)}"


def read_token(token, now=None):
    """토큰이 진짜이고 만료 전이면 사용자 번호, 아니면 None"""
    try:
        user_id, expires, sig = token.split(".")
    except (AttributeError, ValueError):
        return None
    if not hmac.compare_digest(sig, _sign(f"{user_id}.{expires}")):   # 도장 비교 (시간 차 공격 방지용 비교 함수)
        return None
    if int(expires) < (now or time.time()):
        return None
    return int(user_id)


def sign_state(value):
    """OAuth 로그인의 state 값: 우리가 보낸 요청이 맞는지 돌아왔을 때 확인 (CSRF 방지)"""
    return f"{value}.{_sign('state:' + value)}"


def check_state(state):
    value, _, sig = (state or "").rpartition(".")
    return value if value and hmac.compare_digest(sig, _sign("state:" + value)) else None


def make_link_code(user_id, nonce, ttl=10 * 60, now=None):
    """텔레그램 연결 코드: '사용자번호-만료시각-한번용값-도장'. 텔레그램 start 값에 쓸 수 있는 글자(숫자·영문·-)만 씀.
    nonce(한 번용 값)는 DB 에도 저장해 두고, 한 번 쓰면 지움 → 같은 코드를 두 번 쓸 수 없음"""
    expires = int((now or time.time()) + ttl)
    return f"{user_id}-{expires}-{nonce}-{_sign(f'tg:{user_id}:{expires}:{nonce}')[:20]}"


def read_link_code(code, now=None):
    """도장이 맞고 만료 전이면 (사용자번호, nonce), 아니면 None. (한 번 썼는지는 crud 가 DB 로 확인)"""
    try:
        user_id, expires, nonce, sig = code.split("-")
        if not hmac.compare_digest(sig, _sign(f"tg:{user_id}:{expires}:{nonce}")[:20]):
            return None
        if int(expires) < (now or time.time()):
            return None
        return int(user_id), nonce
    except (AttributeError, ValueError):
        return None


def mask_phone(phone):
    """'010-1234-5678' → '010-****-5678'"""
    digits = "".join(c for c in phone if c.isdigit())
    return f"{digits[:3]}-****-{digits[-4:]}" if len(digits) >= 8 else "****"


def mask_customs(code):
    """'P123456789012' → 'P********9012'"""
    return code[:1] + "*" * 8 + code[-4:] if len(code) == 13 else "*" * len(code)
