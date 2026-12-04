"""웹 푸시 — 브라우저(크롬·엣지·사파리 16.4+)로 알림 보내기. 앱 설치 없이 바탕화면·휴대폰 알림창에 뜸.

흐름 (비유: 우체국 사서함)
  1) 화면이 서버의 '공개 열쇠'(VAPID public key)를 받아 브라우저에 "알림 받을래요" 등록
  2) 브라우저가 사서함 주소(endpoint)와 암호 열쇠(p256dh, auth)를 줌 → push_subscriptions 표에 저장
  3) 알림이 생기면 서버가 '비밀 열쇠'로 서명해 그 사서함에 보냄 → 브라우저의 서비스 워커(frontend/sw.js)가 알림을 띄움
열쇠 파일: .env 의 VAPID_PRIVATE_KEY_FILE. 개발 모드에서 없으면 프로젝트 폴더에 vapid_private.pem 을 만듦(git 제외).
"""
import base64
import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from .settings import ROOT, settings

DEV_KEY_FILE = ROOT / "vapid_private.pem"


class PushGone(Exception):
    """브라우저가 구독을 취소했거나 사서함이 사라짐(404/410) → 저장된 구독을 지워야 함"""


def key_file():
    path = Path(settings.vapid_private_key_file) if settings.vapid_private_key_file else DEV_KEY_FILE
    if not path.exists():
        if not settings.dev_login:
            raise RuntimeError("VAPID_PRIVATE_KEY_FILE(웹 푸시 비밀 열쇠 파일)을 준비해 주세요 (배포 모드)")
        key = ec.generate_private_key(ec.SECP256R1())        # 웹 푸시 표준 곡선 P-256
        path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    return path


def public_key():
    """브라우저에 줄 공개 열쇠 (압축하지 않은 점 65바이트를 base64url 로)"""
    key = serialization.load_pem_private_key(key_file().read_bytes(), password=None)
    raw = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def send(sub, title, body, url=None):
    """구독 하나로 알림 보내기. 성공 True. 구독이 사라졌으면 PushGone"""
    from pywebpush import WebPushException, webpush
    payload = json.dumps({"title": title, "body": body[:300], "url": url or "/"}, ensure_ascii=False)
    try:
        webpush({"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}}, data=payload,
                vapid_private_key=str(key_file()), vapid_claims={"sub": settings.vapid_subject}, ttl=60 * 60)
        return True
    except WebPushException as e:
        if e.response is not None and e.response.status_code in (404, 410):
            raise PushGone() from e
        return False
