"""수집기들이 같이 쓰는 도구: 안전한 XML 읽기, 사이트맵에서 상품 handle 꺼내기."""
import urllib.parse
import xml.etree.ElementTree as ET

# 사이트맵 XML 의 이름공간(namespace). 태그 이름 앞에 붙는 긴 주소를 짧게 부르기 위한 표
SITEMAP_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}


def parse_xml(text):
    """XML 문자열을 읽습니다.
    정상적인 사이트맵·RSS 에는 DOCTYPE·ENTITY 선언이 없으므로, 있으면 거부합니다.
    (엔티티를 이용해 메모리를 폭발시키는 'XML 폭탄' 같은 공격을 막기 위해)"""
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("XML 에 DOCTYPE/ENTITY 선언이 있어 읽지 않습니다")
    return ET.fromstring(text)


def product_handles(sitemap_xml, prefix="/products/"):
    """상품 사이트맵에서 상품 handle 목록을 꺼냅니다.
    예: prefix '/products/' 이고 주소가 …/products/4589468448334 → '4589468448334'"""
    root = sitemap_xml if isinstance(sitemap_xml, ET.Element) else parse_xml(sitemap_xml)
    handles = []
    for loc in root.iterfind("sm:url/sm:loc", SITEMAP_NS):
        path = urllib.parse.urlparse(loc.text.strip()).path
        if path.startswith(prefix):
            handle = path[len(prefix):].split("/")[0]
            if handle:
                handles.append(handle)
    return handles
