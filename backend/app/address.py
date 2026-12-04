"""한국 주소·이름 → 해외 배송용 영문 변환.

1순위: 행정안전부 '도로명주소 영문 API' (.env 의 JUSO_ENG_API_KEY 가 있을 때) — 공식 영문 주소라 정확함
2순위: 간이 변환 (국어의 로마자 표기법을 글자 단위로 적용) — 승인키가 없거나 API 가 안 될 때
"""
import json
import re
import urllib.parse
import urllib.request

from .settings import settings

JUSO_URL = "https://business.juso.go.kr/addrlink/addrEngApi.do"

# 한글 한 글자 = 초성 + 중성 + 종성. 유니코드 번호로 계산해서 나눔 (가 = 0xAC00)
INITIAL = ["g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s", "ss", "", "j", "jj", "ch", "k", "t", "p", "h"]
MEDIAL = ["a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae", "oe", "yo", "u", "wo", "we", "wi",
          "yu", "eu", "ui", "i"]
FINAL = ["", "k", "k", "k", "n", "n", "n", "t", "l", "k", "m", "l", "l", "l", "p", "l", "m", "p", "p", "t", "t",
         "ng", "t", "t", "k", "t", "p", "t"]
SURNAMES = {"김": "KIM", "이": "LEE", "박": "PARK", "최": "CHOI", "정": "JUNG", "강": "KANG", "조": "CHO", "윤": "YOON",
            "장": "JANG", "임": "LIM", "한": "HAN", "오": "OH", "서": "SEO", "신": "SHIN", "권": "KWON", "황": "HWANG",
            "안": "AHN", "송": "SONG", "류": "RYU", "전": "JEON", "홍": "HONG", "고": "KO", "문": "MOON", "양": "YANG",
            "손": "SON", "배": "BAE", "백": "BAEK", "허": "HEO", "노": "NOH", "남": "NAM"}
CITIES = {"서울": "Seoul", "부산": "Busan", "대구": "Daegu", "인천": "Incheon", "광주": "Gwangju", "대전": "Daejeon",
          "울산": "Ulsan", "세종": "Sejong", "경기": "Gyeonggi", "강원": "Gangwon", "충청북": "Chungcheongbuk",
          "충청남": "Chungcheongnam", "전라북": "Jeollabuk", "전북": "Jeonbuk", "전라남": "Jeollanam",
          "경상북": "Gyeongsangbuk", "경상남": "Gyeongsangnam", "제주": "Jeju"}
# 뒤에 붙는 행정구역 말 → 영문 (긴 것부터 확인)
SUFFIXES = [("특별자치시", ""), ("특별자치도", "-do"), ("특별시", ""), ("광역시", ""), ("대로", "-daero"), ("시", "-si"),
            ("도", "-do"), ("군", "-gun"), ("구", "-gu"), ("읍", "-eup"), ("면", "-myeon"), ("동", "-dong"),
            ("로", "-ro"), ("길", "-gil")]


def romanize(text):
    out = []
    for ch in text:
        code = ord(ch) - 0xAC00
        if 0 <= code <= 11171:
            out.append(INITIAL[code // 588] + MEDIAL[code % 588 // 28] + FINAL[code % 28])
        else:
            out.append(ch)
    return "".join(out)


def english_name(name):
    """'홍길동' → 'HONG GILDONG' (성은 여권에 흔히 쓰는 표기)"""
    name = name.strip()
    if not re.fullmatch(r"[가-힣]{2,5}", name):
        return name.upper()
    return f"{SURNAMES.get(name[0], romanize(name[0]).upper())} {romanize(name[1:]).upper()}"


def _street(word):
    for ko, en in (("대로", "-daero"), ("로", "-ro"), ("길", "-gil")):
        if word.endswith(ko) and len(word) > len(ko):
            return romanize(word[: -len(ko)]).capitalize() + en
    return romanize(word).capitalize()


def _token(word):
    m = re.fullmatch(r"([가-힣]+?)(\d+)(번?길)", word)                 # 한강대로23길, 중앙로12번길
    if m:
        return f"{_street(m.group(1))} {m.group(2)}" + ("beon-gil" if m.group(3) == "번길" else "-gil")
    for ko, en in SUFFIXES:
        if word.endswith(ko) and len(word) > len(ko):
            stem = word[: -len(ko)]
            return CITIES.get(stem, romanize(stem).capitalize()) + en
    return romanize(word).capitalize() if re.fullmatch(r"[가-힣]+", word) else word


def _detail(detail):
    d = detail.strip()
    d = re.sub(r"(\d+)\s*동", r"Bldg \1", d)
    d = re.sub(r"(\d+)\s*층", r"\1F", d)
    d = re.sub(r"(\d+)\s*호", r"#\1", d)
    return romanize(d)


def simple_english(address, detail=""):
    """'서울특별시 용산구 한강대로23길 55', '3층' → '3F, 55, Hangang-daero 23-gil, Yongsan-gu, Seoul'
    영문 주소는 한국과 반대로 '작은 단위 → 큰 단위' 순서입니다."""
    tokens = [_token(t) for t in address.split()]
    ordered = tokens[-2:][::-1] + tokens[:-2][::-1]
    parts = ([_detail(detail)] if detail.strip() else []) + ordered
    return ", ".join(parts)


def juso_english(address):
    """행정안전부 영문 주소 API 로 도로명주소를 영문으로. 실패하면 None"""
    if not settings.juso_api_key:
        return None
    query = urllib.parse.urlencode({"confmKey": settings.juso_api_key, "currentPage": 1, "countPerPage": 1,
                                    "keyword": address, "resultType": "json"})
    try:
        with urllib.request.urlopen(f"{JUSO_URL}?{query}", timeout=5) as r:
            data = json.loads(r.read().decode("utf-8"))
        juso = data["results"]["juso"]
        return {"address": juso[0]["roadAddr"], "postal_code": juso[0]["zipNo"]} if juso else None
    except Exception:
        return None


def to_english(name, address, detail="", postal_code=""):
    """화면·주문서에 쓸 영문 받는 분 정보. source 는 'juso'(공식 API) 또는 'simple'(간이 변환)"""
    official = juso_english(address)
    if official:
        line = (_detail(detail) + ", " if detail.strip() else "") + official["address"]
        postal_code = official["postal_code"] or postal_code
        source = "juso"
    else:
        line, source = simple_english(address, detail), "simple"
    return {"name": english_name(name), "address": line, "postal_code": postal_code,
            "country": "REPUBLIC OF KOREA", "source": source}
