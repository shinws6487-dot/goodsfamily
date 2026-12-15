"""로그인 (4단계).

- 카카오·구글 소셜 로그인 (OAuth 2.0 '인가 코드' 방식)
    1) /api/auth/kakao/login  → 카카오 로그인 화면으로 보냄 (state 에 도장을 찍어 같이 보냄)
    2) 사용자가 동의하면 카카오가 /api/auth/kakao/callback?code=…&state=… 로 돌려보냄
    3) 서버가 code 를 카카오에 주고 access token 을 받아, 회원 번호·이메일을 조회
    4) 우리 사용자로 만들거나 찾아서, 우리 로그인 토큰을 화면에 넘김 (#token=…)
  비유: 놀이공원 입구에서 신분증(카카오) 확인 → 우리 놀이공원 손목밴드(토큰)를 채워 줌
- 개발용 닉네임 로그인: .env 의 DEV_LOGIN=1 일 때만 (배포 때 끄기)
"""
import hmac
import json
import re
import time
import urllib.parse
import urllib.request

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import get_db
from .models import User
from .schemas import DevLoginIn, TokenOut, UserOut
from .security import check_state, make_token, read_token, sign_state
from .settings import settings

router = APIRouter(prefix="/api/auth", tags=["로그인"])

PROVIDERS = {
    "kakao": {
        "authorize": "https://kauth.kakao.com/oauth/authorize",
        "token": "https://kauth.kakao.com/oauth/token",
        "profile": "https://kapi.kakao.com/v2/user/me",
        "scope": "profile_nickname",
    },
    "google": {
        "authorize": "https://accounts.google.com/o/oauth2/v2/auth",
        "token": "https://oauth2.googleapis.com/token",
        "profile": "https://openidconnect.googleapis.com/v1/userinfo",
        "scope": "openid email profile",
    },
}


def client(provider):
    cid = getattr(settings, f"{provider}_client_id")
    secret = getattr(settings, f"{provider}_client_secret")
    if not cid:
        raise HTTPException(503, f"{provider} 로그인이 아직 설정되지 않았어요 (.env 의 {provider.upper()}_CLIENT_ID)")
    return cid, secret


def redirect_uri(provider):
    return f"{settings.base_url}/api/auth/{provider}/callback"


def user_out(user):
    return UserOut.model_validate(user).model_copy(update={"telegram_linked": bool(user.telegram_chat_id)})


# ──────────────── 요청마다 '누구인지' 확인하는 의존성
def current_user(authorization: str = Header(default=""), db: Session = Depends(get_db)) -> User:
    token = authorization.removeprefix("Bearer ").strip()
    user_id = read_token(token)
    user = db.get(User, user_id) if user_id else None
    if not user or user.provider == "deleted":            # 탈퇴한 회원의 예전 토큰은 거절
        raise HTTPException(401, "로그인이 필요해요")
    return user


def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "관리자만 할 수 있어요")
    return user


# ──────────────── 개발용 로그인
@router.post("/dev-login", response_model=TokenOut, summary="개발용 닉네임 로그인 (DEV_LOGIN=1 일 때만)")
def dev_login(body: DevLoginIn, db: Session = Depends(get_db)):
    if not settings.dev_login:
        raise HTTPException(404, "개발용 로그인이 꺼져 있어요")
    user = db.scalar(select(User).where(User.provider == "dev", User.provider_id == body.nickname))
    if not user:
        user = User(nickname=body.nickname, provider="dev", provider_id=body.nickname)
        db.add(user)
    user.is_admin = body.admin
    db.commit()
    return {"token": make_token(user.id), "user": user_out(user)}


# ──────────────── 소셜 로그인
NONCE_RE = re.compile(r"[A-Za-z0-9]{16,64}")
OAUTH_COOKIE = "ck_oauth"
STATE_TTL = 10 * 60          # 로그인 화면에서 10분 안에 돌아와야 함


@router.get("/{provider}/login", summary="카카오·구글 로그인 화면으로 이동")
def social_login(provider: str, nonce: str = ""):
    """nonce: 화면이 만들어 sessionStorage 에 넣어 둔 무작위 값. 로그인 뒤 그대로 돌려줘서,
    화면은 '내가 시작한 로그인'일 때만 토큰을 받아들입니다. (남이 만든 로그인 링크로 남의 계정에 들어가게 되는 것 방지)"""
    if provider not in PROVIDERS:
        raise HTTPException(404, "지원하지 않는 로그인이에요")
    if not NONCE_RE.fullmatch(nonce):
        raise HTTPException(400, "로그인은 콕알림 화면의 버튼으로 시작해 주세요")
    cid, _ = client(provider)
    # state = 만든 시각 + nonce 에 도장. 같은 nonce 를 이 브라우저의 쿠키에도 넣어 두고 돌아왔을 때 맞춰 봄
    query = {"client_id": cid, "redirect_uri": redirect_uri(provider), "response_type": "code",
             "scope": PROVIDERS[provider]["scope"], "state": sign_state(f"{int(time.time())}-{nonce}")}
    resp = RedirectResponse(f"{PROVIDERS[provider]['authorize']}?{urllib.parse.urlencode(query)}")
    resp.set_cookie(OAUTH_COOKIE, nonce, max_age=STATE_TTL, httponly=True, samesite="lax",
                    secure=settings.base_url.startswith("https"), path="/api/auth")
    return resp


def _post_form(url, data):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(),
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())


def _get_json(url, token):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())


def fetch_profile(provider, code):
    """인가 코드 → (회원 번호, 이메일, 닉네임). 테스트에서는 이 함수를 가짜로 바꿔치기합니다."""
    cid, secret = client(provider)
    p = PROVIDERS[provider]
    token = _post_form(p["token"], {"grant_type": "authorization_code", "client_id": cid, "client_secret": secret,
                                    "redirect_uri": redirect_uri(provider), "code": code})["access_token"]
    info = _get_json(p["profile"], token)
    # 이메일은 카카오·구글이 '본인 확인됨'이라고 한 것만 믿습니다.
    # (확인 안 된 이메일을 믿으면, 남의 관리자 이메일을 적어 넣은 계정이 관리자가 될 수 있음)
    if provider == "kakao":
        account = info.get("kakao_account", {})
        email = account.get("email") if account.get("is_email_verified") is True else None
        return str(info["id"]), email, account.get("profile", {}).get("nickname", "카카오 사용자")
    email = info.get("email") if info.get("email_verified") is True else None
    return info["sub"], email, info.get("name", "구글 사용자")


@router.get("/{provider}/callback", summary="카카오·구글이 로그인 후 돌려보내는 주소")
def social_callback(provider: str, code: str = "", state: str = "", ck_oauth: str = Cookie(default=""),
                    db: Session = Depends(get_db)):
    if provider not in PROVIDERS:
        raise HTTPException(404, "지원하지 않는 로그인이에요")
    checked = check_state(state)
    if not checked:
        raise HTTPException(400, "로그인 요청이 올바르지 않아요 (state 확인 실패)")
    started, _, nonce = checked.partition("-")
    if not started.isdigit() or time.time() - int(started) > STATE_TTL:
        raise HTTPException(400, "로그인 시간이 지났어요. 다시 시도해 주세요")
    if not ck_oauth or not hmac.compare_digest(ck_oauth, nonce):     # 이 브라우저가 시작한 로그인인지
        raise HTTPException(400, "이 브라우저에서 시작한 로그인이 아니에요")
    try:
        pid, email, nickname = fetch_profile(provider, code)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(502, "로그인 서버와 통신하지 못했어요")
    user = db.scalar(select(User).where(User.provider == provider, User.provider_id == pid))
    if not user:
        user = User(nickname=nickname[:30], provider=provider, provider_id=pid,
                    email=email if email and not db.scalar(select(User).where(User.email == email)) else None)
        db.add(user)
    if email and email in settings.admin_emails:
        user.is_admin = True
    db.commit()
    # 토큰은 주소의 # 뒤에 넣음 → 서버 로그·Referer 에 남지 않음. nonce 는 화면이 확인
    resp = RedirectResponse(f"/#token={make_token(user.id)}&nonce={nonce}")
    resp.delete_cookie(OAUTH_COOKIE, path="/api/auth")
    return resp
