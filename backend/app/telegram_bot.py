"""텔레그램 봇 (1단계) — 가입·구독·찜을 텔레그램 대화로.

  python -m backend.app.telegram_bot      # .env 의 TELEGRAM_BOT_TOKEN 필요 (BotFather 에서 발급)

명령
  /start            가입 (이 대화방으로 알림을 받음)
  /brands           브랜드 버튼 → 캐릭터 버튼을 눌러 구독/취소
  /list             내 구독·찜 보기
  /quiet 0 7        밤 0시~7시 알림은 모았다가 7시에 (/quiet off 로 끄기)
  /today            오늘·내일 발매 일정
  /delete           회원 탈퇴 (버튼으로 한 번 더 확인)
  상품 주소 보내기   그 상품 찜 (재입고 알림)

'긴 폴링(long polling)': 봇이 텔레그램 서버에 "새 메시지 있어?" 하고 최대 30초 기다리며 묻는 방식.
웹후크 방식(텔레그램이 우리 서버로 보내 줌)보다 공개 주소가 필요 없어 개발에 편함.
"""
import time

from sqlalchemy import select

from . import crud, notifier
from .database import SessionLocal
from .models import Franchise, User

HELP = ("콕알림이에요 🎀 좋아하는 캐릭터 굿즈가 공식몰에 들어오면 바로 알려 드려요.\n"
        "/brands — 캐릭터 고르기\n/list — 내 구독·찜\n/quiet 0 7 — 밤에는 조용히\n"
        "/today — 오늘·내일 발매 일정\n/delete — 탈퇴하기\n"
        "상품 주소를 보내면 재입고 알림을 걸어 드려요.")


BAD_CODE = "연결 코드가 틀렸거나, 이미 썼거나, 10분이 지났어요. 콕알림 화면에서 다시 '텔레그램 연결'을 눌러 주세요."


def get_user(db, chat_id, name="친구"):
    user = db.scalar(select(User).where(User.telegram_chat_id == str(chat_id)))
    if not user:
        user = User(nickname=(name or "친구")[:30], provider="telegram", provider_id=str(chat_id),
                    telegram_chat_id=str(chat_id))
        db.add(user)
        db.commit()
    return user


def brand_buttons(db):
    rows = [[{"text": f.name_ko, "callback_data": f"b:{f.code}"}] for f in crud.list_franchises(db)]
    return {"inline_keyboard": rows}


def character_buttons(db, user, fcode):
    mine = set(crud.subscription_keys(user))
    f = db.get(Franchise, fcode)
    buttons = [{"text": ("💗 " if c.key in mine else "") + c.name_ko, "callback_data": f"s:{c.key}"}
               for c in f.characters]
    rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    all_key = f"{fcode}:*"
    rows.append([{"text": ("💗 " if all_key in mine else "") + f"{f.name_ko} 신상품 전부", "callback_data": f"s:{all_key}"}])
    return {"inline_keyboard": rows}


def handle_text(db, chat_id, name, text):
    """메시지 하나에 대한 답장 (글, 버튼). 테스트하기 쉽게 텔레그램 API 와 분리"""
    text = (text or "").strip()
    parts = text.split()
    if parts[:1] == ["/start"] and len(parts) == 2:       # 웹에서 받은 연결 코드: /start 12-1765000000-ab12cd34-…
        # 바로 연결하지 않고 대화방 주인에게 "누구 계정에 연결할지" 보여 주고 버튼으로 확인받음
        # (남이 보낸 링크를 눌러 내 대화방이 남의 계정에 묶이는 일을 막기 위해)
        user = crud.user_for_link_code(db, parts[1])
        if not user:
            return BAD_CODE, None
        owner = crud.chat_owner(db, chat_id)
        msg = f"콕알림 계정 '{user.nickname}' 에 이 대화방을 연결할까요?"
        if owner and owner.id != user.id and owner.provider != "telegram":
            msg += f"\n지금은 '{owner.nickname}' 계정에 연결되어 있어요. 바꾸면 그 계정 알림은 이 대화방으로 오지 않아요."
        msg += "\n본인이 콕알림 화면에서 누른 링크가 아니면 '취소'를 눌러 주세요."
        buttons = {"inline_keyboard": [[{"text": "💗 연결하기", "callback_data": f"link:{parts[1]}"},
                                        {"text": "취소", "callback_data": "nolink"}]]}
        return msg, buttons
    user = get_user(db, chat_id, name)
    if text.startswith("/start") or text.startswith("/help"):
        return HELP, None
    if text.startswith("/brands"):
        return "어느 브랜드를 볼까요?", brand_buttons(db)
    if text.startswith("/list"):
        subs = ", ".join(crud.subscription_keys(user)) or "없음"
        watches = "\n".join(f"· {crud.product_url(w.product)}" for w in user.watches) or "없음"
        return f"구독: {subs}\n찜:\n{watches}", None
    if text.startswith("/today"):
        return crud.day_digest(db, user, crud.today_kst()) or "오늘·내일은 구독한 브랜드의 발매 일정이 없어요.", None
    if text.startswith("/delete"):
        return (f"콕알림 계정 '{user.nickname}' 을 탈퇴할까요?\n구독·찜·일정·컬렉션·알림 연결이 모두 지워지고 되돌릴 수 없어요.",
                {"inline_keyboard": [[{"text": "탈퇴하기", "callback_data": f"del:{user.id}"},
                                      {"text": "취소", "callback_data": "nodel"}]]})
    if text.startswith("/quiet"):
        parts = text.split()[1:]
        if parts == ["off"]:
            user.quiet_start = user.quiet_end = None
            db.commit()
            return "조용한 시간을 껐어요.", None
        try:
            start, end = int(parts[0]), int(parts[1])
            assert 0 <= start <= 23 and 0 <= end <= 23
        except (IndexError, ValueError, AssertionError):
            return "예) /quiet 0 7  (밤 0시~아침 7시)", None
        user.quiet_start, user.quiet_end = start, end
        db.commit()
        return f"{start}시~{end}시 알림은 모아 두었다가 {end}시에 보내 드릴게요 🌙", None
    if text.startswith("http"):
        try:
            product = crud.add_watch(db, user, text)
        except crud.Invalid as e:
            return f"앗, {e}", None
        return f"찜했어요 💗 {product.store.name}에 재입고되면 바로 알려 드릴게요.", None
    return HELP, None


def handle_callback(db, chat_id, name, data):
    if data.startswith("link:"):                         # '연결하기' 버튼 — 여기서만 실제로 연결
        try:
            user = crud.link_telegram(db, data[5:], chat_id)
        except crud.Invalid:
            return BAD_CODE, None
        return f"{user.nickname} 님 계정과 연결했어요 💗 이제 이 대화방으로 알림을 보내 드릴게요.", None
    if data == "nolink":
        return "연결하지 않았어요.", None
    if data == "nodel":
        return "탈퇴하지 않았어요 💗", None
    if data.startswith("del:"):
        owner = crud.chat_owner(db, chat_id)
        if not owner or str(owner.id) != data[4:]:        # 예전 버튼을 눌렀는데 그 사이 계정이 바뀐 경우
            return "이 버튼은 이제 쓸 수 없어요. /delete 를 다시 보내 주세요.", None
        try:
            crud.delete_account(db, owner)
        except crud.Invalid as e:
            return str(e), None
        return "탈퇴했어요. 그동안 고마웠어요 💗", None
    user = get_user(db, chat_id, name)
    if data.startswith("b:"):
        return "캐릭터를 눌러 구독하거나 취소하세요.", character_buttons(db, user, data[2:])
    if data.startswith("s:"):
        key = data[2:]
        try:
            if key in crud.subscription_keys(user):
                crud.remove_subscription(db, user, key)
                msg = "구독을 취소했어요."
            else:
                crud.add_subscription(db, user, key)
                msg = "구독했어요 💗 신상품이 올라오면 알려 드릴게요."
        except crud.Invalid as e:
            return str(e), None
        return msg, character_buttons(db, user, key.split(":")[0])
    return HELP, None


PRIVATE_ONLY = "콕알림은 1:1 대화에서만 쓸 수 있어요. 저에게 직접 말을 걸어 주세요 💗"


def handle_update(db, update):
    """텔레그램이 준 update 하나 → (chat_id, 답장, 버튼) 또는 None.
    계정을 대화방 번호로 알아보므로 단체방은 받지 않음 (방 사람 누구나 남의 계정을 바꾸거나 탈퇴시킬 수 있어서)"""
    if "message" in update:
        m = update["message"]
        chat, text = m["chat"]["id"], m.get("text", "")
        if m["chat"].get("type") != "private":
            return (chat, PRIVATE_ONLY, None) if text.startswith("/") else None      # 단체방의 잡담에는 답하지 않음
        return chat, *handle_text(db, chat, m["from"].get("first_name", ""), text)
    if "callback_query" in update:
        q = update["callback_query"]
        chat = q["message"]["chat"]["id"]
        if q["message"]["chat"].get("type") != "private":
            return chat, PRIVATE_ONLY, None
        return chat, *handle_callback(db, chat, q["from"].get("first_name", ""), q.get("data", ""))
    return None


def poll_forever():
    from .main import init_db
    init_db()
    offset = 0
    print("텔레그램 봇 시작 (Ctrl+C 로 끝내기)")
    while True:
        try:
            updates = notifier.telegram("getUpdates", offset=offset, timeout=30).get("result", [])
        except Exception as e:
            print(f"텔레그램 연결 오류: {e} — 10초 뒤 다시")
            time.sleep(10)
            continue
        for u in updates:
            offset = u["update_id"] + 1
            with SessionLocal() as db:
                reply = handle_update(db, u)
            if reply:
                chat, text, buttons = reply
                params = {"chat_id": chat, "text": text}
                if buttons:
                    params["reply_markup"] = buttons
                notifier.telegram("sendMessage", **params)


if __name__ == "__main__":
    poll_forever()
