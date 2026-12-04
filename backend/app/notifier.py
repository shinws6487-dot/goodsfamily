"""알림 보내기 (텔레그램·디스코드·콘솔). 워커와 텔레그램 봇이 같이 씁니다."""
import json
import urllib.request

from .mon import monitor
from .settings import settings

TELEGRAM_API = "https://api.telegram.org/bot{token}/{method}"


def telegram(method, **params):
    """텔레그램 봇 API 호출. 토큰은 .env 의 TELEGRAM_BOT_TOKEN"""
    if not settings.telegram_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN 이 없어요")
    req = urllib.request.Request(TELEGRAM_API.format(token=settings.telegram_token, method=method),
                                 data=json.dumps(params).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode())


def channels_for(user):
    """이 사용자에게 보낼 채널들. 텔레그램 > 개인 디스코드 > 공용 디스코드 > 콘솔"""
    found = []
    if user.telegram_chat_id:
        found.append("telegram")
    if user.discord_webhook or settings.discord_webhook:
        found.append("discord")
    return found or ["console"]


def send(channel, user, text):
    """성공하면 True. 실패해도 예외를 밖으로 던지지 않음 (알림 하나 실패가 워커 전체를 멈추면 안 됨)"""
    try:
        if channel == "telegram":
            return bool(telegram("sendMessage", chat_id=user.telegram_chat_id, text=text,
                                 disable_web_page_preview=True).get("ok"))
        if channel == "discord":
            return monitor.try_send(user.discord_webhook or settings.discord_webhook, text)
        monitor.log(f"→ {user.nickname} 님에게 알림\n{text}\n")
        return True
    except Exception as e:
        monitor.log(f"{channel} 전송 실패: {e}")
        return False
