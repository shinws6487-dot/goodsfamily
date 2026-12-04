"""알림 보내기 — 텔레그램 · 디스코드 · 웹 푸시 · 카카오 알림톡 · (아무것도 없으면) 콘솔.
워커·텔레그램 봇·'테스트 알림' API 가 같이 씁니다.

채널마다 두 가지를 봅니다.
  - 연결됐나: 텔레그램 대화방·디스코드 웹후크·웹 푸시 구독·알림톡 번호와 동의가 있는지
  - 켜 뒀나: 사용자가 화면에서 끈 채널은 연결돼 있어도 보내지 않음 (users.channel_prefs)
"""
import json
import urllib.request

from . import kakao, webpush
from .mon import monitor
from .security import decrypt
from .settings import settings

TELEGRAM_API = "https://api.telegram.org/bot{token}/{method}"
CHANNELS = ["telegram", "discord", "webpush", "kakao"]
LABELS = {"telegram": "텔레그램", "discord": "디스코드", "webpush": "웹 푸시", "kakao": "카카오 알림톡", "console": "콘솔"}


def telegram(method, **params):
    """텔레그램 봇 API 호출. 토큰은 .env 의 TELEGRAM_BOT_TOKEN"""
    if not settings.telegram_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN 이 없어요")
    req = urllib.request.Request(TELEGRAM_API.format(token=settings.telegram_token, method=method),
                                 data=json.dumps(params).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode())


def prefs(user):
    try:
        return json.loads(user.channel_prefs or "{}")
    except json.JSONDecodeError:
        return {}


def server_ready(channel):
    """서버 쪽 준비가 됐는지 (토큰·열쇠·대행사 설정)"""
    return {"telegram": bool(settings.telegram_token),
            "discord": True,                               # 사용자마다 웹후크를 넣으므로 서버 설정 불필요
            "webpush": True,                               # 열쇠는 자동으로 만듦(개발) / .env (배포)
            "kakao": kakao.configured()}[channel]


def connected(user, channel):
    if channel == "telegram":
        return bool(user.telegram_chat_id)
    if channel == "discord":
        return bool(user.discord_webhook or settings.discord_webhook)
    if channel == "webpush":
        return bool(user.push_subscriptions)
    if channel == "kakao":
        return bool(user.phone_enc and user.kakao_consent_at)
    return False


def channel_status(user):
    p = prefs(user)
    return [{"channel": c, "label": LABELS[c], "server_ready": server_ready(c), "connected": connected(user, c),
             "enabled": p.get(c, True)} for c in CHANNELS]


def channels_for(user):
    """이 사용자에게 실제로 보낼 채널들. 하나도 없으면 콘솔(개발용 기록)"""
    p = prefs(user)
    found = [c for c in CHANNELS if p.get(c, True) and connected(user, c) and server_ready(c)]
    return found or ["console"]


def title_of(text):
    return text.splitlines()[0] if text else "콕알림"


def send(channel, user, text, link=None, db=None):
    """성공하면 True. 실패해도 예외를 밖으로 던지지 않음 (알림 하나 실패가 워커 전체를 멈추면 안 됨)"""
    try:
        if channel == "telegram":
            return bool(telegram("sendMessage", chat_id=user.telegram_chat_id, text=text,
                                 disable_web_page_preview=True).get("ok"))
        if channel == "discord":
            return monitor.try_send(user.discord_webhook or settings.discord_webhook, text)
        if channel == "webpush":
            ok = False
            body = "\n".join(text.splitlines()[1:])
            for sub in list(user.push_subscriptions):           # 브라우저(기기)마다
                try:
                    ok = webpush.send(sub, title_of(text), body, link) or ok
                except webpush.PushGone:
                    user.push_subscriptions.remove(sub)          # 구독이 사라진 브라우저는 지움
                    if db is not None:
                        db.commit()
            return ok
        if channel == "kakao":
            return kakao.send(decrypt(user.phone_enc), title_of(text), "\n".join(text.splitlines()[1:]), link,
                              log=monitor.log)
        monitor.log(f"→ {user.nickname} 님에게 알림\n{text}\n")
        return True
    except Exception as e:
        monitor.log(f"{LABELS.get(channel, channel)} 전송 실패: {e}")
        return False
