"""공지 제목에서 발매·접수 날짜 찾기 → 발매 캘린더.

예: '【抽選販売】12月20日(土) 受付開始'   → 12월 20일
    'Cat Series 11월 13일 전 세계 동시 발매' → 11월 13일
    'New arrivals on December 20, 2026'  → 2026년 12월 20일
제목에 연도가 없으면 오늘과 가까운 쪽으로 정합니다 (12월에 본 '1월 5일' = 내년).
shortcut: 제목만 봄 (본문은 안 읽음), 날짜가 본문에만 있는 공지가 많아지면 본문도 확인
"""
import re
import unicodedata
from datetime import date

MONTHS = {name: n for n, names in enumerate(
    ["january jan", "february feb", "march mar", "april apr", "may", "june jun", "july jul", "august aug",
     "september sept sep", "october oct", "november nov", "december dec"], 1) for name in names.split()}
_MONTH = "(" + "|".join(MONTHS) + r")\.?"
# 이름 붙인 조각(y·m·d)으로 연·월·일을 꺼냄. 'M/D' 는 '1/2 스케일' 같은 말과 헷갈리므로 바로 뒤에 (요일) 이 있을 때만
PATTERNS = [re.compile(p, re.I) for p in (
    r"(?P<y>20\d\d)\s*[年년./-]\s*(?P<m>\d{1,2})\s*[月월./-]\s*(?P<d>\d{1,2})(?!\d)",
    r"(?<!\d)(?P<m>\d{1,2})\s*[月월]\s*(?P<d>\d{1,2})\s*[日일]",
    r"(?<![\d/])(?P<m>\d{1,2})/(?P<d>\d{1,2})\s*\([月火水木金土日월화수목금토일]",
    r"\b" + _MONTH.replace("(", "(?P<m>", 1) + r"\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s*(?P<y>20\d\d))?",
    r"\b(?P<d>\d{1,2})(?:st|nd|rd|th)?\s+" + _MONTH.replace("(", "(?P<m>", 1) + r"(?:\s+(?P<y>20\d\d))?\b",
)]


def _to_date(match, today):
    parts = match.groupdict()
    month = MONTHS.get(parts["m"].lower()) or int(parts["m"])
    years = [int(parts["y"])] if parts.get("y") else [today.year, today.year + 1, today.year - 1]
    near = []
    for year in years:
        try:
            near.append(date(year, month, int(parts["d"])))
        except ValueError:                            # 13월 40일, 윤년이 아닌 해의 2월 29일
            continue
    return min(near, key=lambda d: abs((d - today).days), default=None)


def find_release_date(title, today):
    """제목에서 찾은 날짜. 여러 개면 오늘 이후의 첫 날짜, 모두 지났으면 첫 날짜, 없으면 None"""
    text = unicodedata.normalize("NFKC", title or "")
    found, used = [], []
    for pattern in PATTERNS:
        for m in pattern.finditer(text):
            if any(m.start() < end and start < m.end() for start, end in used):
                continue                              # 앞의 더 자세한 규칙이 이미 읽은 부분
            used.append(m.span())
            day = _to_date(m, today)
            if day:
                found.append((m.start(), day))
    days = [d for _, d in sorted(found)]
    return next((d for d in days if d >= today), days[0] if days else None)
