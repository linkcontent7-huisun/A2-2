"""방법 1 — RSS 피드 수집.

구글 뉴스 RSS 는 검색어 하나로 여러 언론사 기사를 한꺼번에 준다.
카테고리마다 검색어를 다르게 두면 소스 하나로 분류까지 해결된다.

RSS 의 장단점은 크롤링과 정확히 반대다.
  + 구조가 정해져 있어 사이트가 개편돼도 잘 안 깨진다. 서버 부담도 적다.
  − 제목·링크·요약만 준다. **본문 전체를 주지 않는다.**
그래서 이 프로젝트는 두 방법을 함께 쓴다 (README 의 비교표 참고).
"""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime

from ..config import Source
from .http import FetchError, HttpClient

logger = logging.getLogger(__name__)

# 구글 뉴스 RSS 는 제목 끝에 " - 언론사명" 을 붙인다. 분리해서 출처로 쓴다.
TITLE_SOURCE_SEPARATOR = " - "


def _text(element: ET.Element | None) -> str:
    return (element.text or "").strip() if element is not None else ""


def _parse_published(value: str) -> str | None:
    """RFC 822(RSS 표준) 날짜를 YYYY-MM-DD 로 맞춘다.

    피드마다 형식이 조금씩 다르고, 아예 빠진 것도 있다.
    읽지 못하면 None 을 돌려주고 정제 단계에서 결측값으로 다룬다.
    """
    value = (value or "").strip()
    if not value:
        return None
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (TypeError, ValueError):
        pass
    for pattern in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, pattern).date().isoformat()
        except ValueError:
            continue
    logger.warning("발행일을 읽지 못했습니다: %r", value[:40])
    return None


def _strip_html(text: str) -> str:
    """RSS description 에 섞여 오는 태그를 걷어 낸다."""
    from html import unescape
    from re import sub

    return " ".join(unescape(sub(r"<[^>]+>", " ", text or "")).split())


def collect(client: HttpClient, source: Source, limit: int) -> list[dict]:
    """RSS 피드에서 기사 목록을 가져온다.

    돌려주는 것은 raw 저장소에 그대로 넣을 수 있는 dict 목록이다.
    여기서는 판단하지 않는다 — 걸러 내는 일은 정제 단계가 한다.
    """
    logger.info("RSS 수집 시작: source=%s, limit=%d", source.name, limit)
    try:
        body = client.get(source.url)
    except FetchError as exc:
        logger.error("RSS 수집 실패: source=%s — %s", source.name, exc)
        return []

    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        logger.error("RSS 를 XML 로 읽지 못했습니다: source=%s — %s", source.name, exc)
        return []

    items = root.findall(".//item")
    logger.info("RSS 항목 %d건 발견: source=%s", len(items), source.name)

    collected: list[dict] = []
    for item in items[:limit]:
        link = _text(item.find("link"))
        title = _text(item.find("title"))
        if not link or not title:
            logger.warning("제목이나 링크가 없는 항목을 건너뜁니다: source=%s", source.name)
            continue

        publisher = ""
        if TITLE_SOURCE_SEPARATOR in title:
            title, _, publisher = title.rpartition(TITLE_SOURCE_SEPARATOR)

        title = title.strip()
        description = _strip_html(_text(item.find("description")))

        # RSS 는 본문을 주지 않는다. description 은 대개 제목을 되풀이한 40자 안팎이다.
        # 제목을 앞에 붙여 두는 이유는, 이게 이 기사에 대해 가진 정보의 전부이기 때문이다.
        # 크롤링으로 모은 기사와 길이 차이가 크다는 사실은 리포트의 품질 지표로 드러난다.
        body = description if description.startswith(title) else f"{title}. {description}"

        collected.append(
            {
                "source": source.name,
                "method": "rss",
                "category": source.category,
                "source_url": source.url,
                "article_url": link,
                "payload": {
                    "title": title,
                    "publisher": publisher.strip(),
                    "published_at": _parse_published(_text(item.find("pubDate"))),
                    "body": body.strip(),
                },
            }
        )

    logger.info("RSS 수집 완료: source=%s, %d건", source.name, len(collected))
    return collected
