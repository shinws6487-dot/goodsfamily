"""콕알림 앱 아이콘 만들기 (PWA·아이폰 홈 화면용). 한 번 만들어 frontend/icons/ 에 넣어 둠.

  python scripts/make_icons.py

캐릭터 그림·로고는 쓰지 않는다(CLAUDE.md 원칙) → 핑크 바탕에 흰 글자 '콕' 만.
글꼴: 윈도우의 맑은 고딕 굵게. 없으면 글자 없이 흰 동그라미.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "frontend" / "icons"
PINK, DEEP = (255, 126, 176), (224, 53, 122)
FONTS = ["C:/Windows/Fonts/malgunbd.ttf", "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"]


def icon(size, maskable=False):
    img = Image.new("RGB", (size, size), PINK)
    d = ImageDraw.Draw(img)
    # maskable: 안드로이드가 동그랗게·네모나게 잘라도 글자가 안 잘리게 가운데 80% 안에만 그림
    pad = size * (0.2 if maskable else 0.1)
    d.ellipse([pad, pad, size - pad, size - pad], fill=DEEP)
    font_file = next((f for f in FONTS if Path(f).exists()), None)
    if font_file:
        font = ImageFont.truetype(font_file, int(size * (0.34 if maskable else 0.44)))
        d.text((size / 2, size / 2), "콕", font=font, fill="white", anchor="mm")
    else:
        r = size * 0.12
        d.ellipse([size / 2 - r, size / 2 - r, size / 2 + r, size / 2 + r], fill="white")
    return img


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, size, mask in [("icon-192.png", 192, False), ("icon-512.png", 512, False),
                             ("maskable-512.png", 512, True), ("apple-touch-icon.png", 180, False)]:
        icon(size, mask).save(OUT / name, optimize=True)
        print("만듦:", OUT / name)
