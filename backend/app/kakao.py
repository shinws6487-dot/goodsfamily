"""카카오 알림톡 — 카카오톡으로 '정보성 메시지'를 보내는 기업용 서비스.

현실의 조건 (그래서 기본은 가상 발송 mock)
  - 사업자 등록 + 카카오톡 채널 + 비즈메시지 대행사(예: 솔라피) 계약
  - 메시지 '템플릿'을 미리 심사받아야 하고, 정해진 틀에 #{변수}만 바꿔 보낼 수 있음
  - 받는 사람의 휴대전화 번호와 수신 동의가 필요
provider=solapi 로 바꾸면 솔라피 메시지 API(v4)로 보냄. 실제 연동 때 대행사 문서로 요청 형식을 다시 확인할 것.
"""
import hashlib
import hmac
import json
import secrets
import urllib.error
import urllib.request
from datetime import datetime, timezone

from .settings import settings

SOLAPI_URL = "https://api.solapi.com/messages/v4/send"


def configured():
    if settings.kakao_provider == "mock":
        return True
    return all([settings.solapi_api_key, settings.solapi_api_secret, settings.kakao_pf_id, settings.kakao_template_id])


def _solapi_auth():
    """솔라피 인증 헤더: 날짜 + 무작위 값(salt)에 비밀 열쇠로 HMAC-SHA256 서명"""
    date = datetime.now(timezone.utc).isoformat(timespec="seconds")
    salt = secrets.token_hex(16)
    sig = hmac.new(settings.solapi_api_secret.encode(), (date + salt).encode(), hashlib.sha256).hexdigest()
    return f"HMAC-SHA256 apiKey={settings.solapi_api_key}, date={date}, salt={salt}, signature={sig}"


def send(phone, title, body, url=None, log=print):
    """알림톡 한 건. 성공 True"""
    if settings.kakao_provider == "mock":
        log(f"[카카오 알림톡(가상)] {phone[:3]}-****-{phone[-4:]} 에게\n{title}\n{body}")
        return True
    message = {"to": phone.replace("-", ""), "from": settings.kakao_sender,
               "kakaoOptions": {"pfId": settings.kakao_pf_id, "templateId": settings.kakao_template_id,
                                "variables": {"#{제목}": title[:50], "#{내용}": body[:500], "#{링크}": url or ""}}}
    req = urllib.request.Request(SOLAPI_URL, data=json.dumps({"message": message}).encode(), method="POST",
                                 headers={"Authorization": _solapi_auth(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return 200 <= r.status < 300
    except (urllib.error.URLError, TimeoutError) as e:
        log(f"알림톡 전송 실패: {e}")
        return False
