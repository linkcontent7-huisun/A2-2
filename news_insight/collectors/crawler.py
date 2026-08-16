"""방법 2 — 웹 크롤링 수집 (BeautifulSoup).

대상은 **정책브리핑(korea.kr)** 이다. 이 사이트를 고른 이유가 있다.

- `robots.txt` 가 `User-Agent: * / Allow: /` 로 전체를 허용한다.
- 공공누리 라이선스 자료라 본문을 가져다 분석해도 저작권 문제가 없다.
- 언론사 사이트 중에는 `robots.txt` 에서 AI 봇을 명시적으로 막아 둔 곳이 많다
  (가톨릭신문은 GPTBot·ClaudeBot 을 통째로 Disallow 한다). 그런 곳은 대상에서 뺐다.

크롤링의 장단점은 RSS 와 정확히 반대다.
  + **본문 전체**를 가져온다. AI 요약·분석의 재료가 된다.
  − 사이트 구조에 기댄다. 개편되면 선택자가 깨진다. 요청 수도 훨씬 많다
    (목록 1회 + 기사 N회). 그래서 요청 사이에 반드시 쉰다.
"""

from __future__ import annotations

import logging
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..config import Source
from .http import FetchError, HttpClient

logger = logging.getLogger(__name__)

# 목록 페이지에서 기사 링크를 찾는 선택자.
LIST_LINK_SELECTOR = "a[href*=policyNewsView]"

# 기사 페이지 선택자. 사이트가 개편되면 여기만 고치면 된다.
# 앞에서부터 시도해 먼저 걸리는 것을 쓴다 — 한 곳이 바뀌어도 바로 죽지 않게.
TITLE_SELECTORS = ('meta[property="og:title"]', "h1", "h2.tit")
DATE_SELECTORS = ('meta[property="article:published_time"]', "meta[name=date]")
BODY_SELECTORS = (".article_body", ".view_cont", "#article_body")

# 본문에 섞여 들어오는 군더더기. 요약 품질을 떨어뜨려서 미리 뺀다.
NOISE_SELECTORS = ("script", "style", ".btn_area", ".share", ".copyright", "figcaption")


def _pick_text(soup: BeautifulSoup, selectors: tuple[str, ...]) -> str:
    """선택자를 앞에서부터 시도해 처음 찾은 텍스트를 돌려준다."""
    for selector in selectors:
        element = soup.select_one(selector)
        if not element:
            continue
        value = element.get("content") if element.name == "meta" else element.get_text(" ", strip=True)
        if value and value.strip():
            return " ".join(value.split())
    return ""


def _extract_article(html: str) -> dict:
    """기사 페이지 HTML 에서 제목·발행일·본문을 뽑는다."""
    soup = BeautifulSoup(html, "html.parser")

    for selector in NOISE_SELECTORS:
        for element in soup.select(selector):
            element.decompose()

    published = _pick_text(soup, DATE_SELECTORS)
    return {
        "title": _pick_text(soup, TITLE_SELECTORS),
        # '2026-08-12T09:07:00Z' 처럼 오는 값에서 날짜 부분만 남긴다.
        "published_at": published[:10] if len(published) >= 10 else None,
        "body": _pick_text(soup, BODY_SELECTORS),
    }


def _collect_links(html: str, base_url: str, limit: int) -> list[str]:
    """목록 페이지에서 기사 링크를 모은다. 같은 기사가 여러 번 걸리므로 중복을 뺀다."""
    soup = BeautifulSoup(html, "html.parser")
    links: list[str] = []
    seen = set()
    for anchor in soup.select(LIST_LINK_SELECTOR):
        href = anchor.get("href")
        if not href:
            continue
        absolute = urljoin(base_url, href)
        if absolute in seen:
            continue
        seen.add(absolute)
        links.append(absolute)
        if len(links) >= limit:
            break
    return links


# 목록 한 페이지에 20건쯤 걸린다. 키워드로 거르면 대부분 빠지므로 여러 장을 넘긴다.
MAX_LIST_PAGES = 5


def _matches(article: dict, keywords: list[str]) -> bool:
    """기사가 관심 주제에 걸리는지 본다.

    제목만 보면 너무 많이 걸러진다. 정책브리핑 제목은
    '신발 벗고 숲으로… 14.5㎞ 황톳길의 초대' 처럼 주제어를 안 쓰는 경우가 흔하다.
    본문 앞부분까지 함께 본다.
    """
    haystack = f"{article['title']} {article['body'][:1500]}"
    return any(word in haystack for word in keywords)


def collect(client: HttpClient, source: Source, limit: int, keywords: list[str] | None = None) -> list[dict]:
    """목록을 크롤링해 기사 링크를 모으고, 각 기사 본문을 가져온다.

    `keywords` 를 주면 제목이나 본문에 그 말이 들어간 기사만 남긴다.
    정책브리핑 목록은 주제를 가리지 않고 최신순이라, 그대로 두면
    이 프로젝트와 상관없는 기사가 대부분을 차지한다.
    """
    logger.info("크롤링 시작: source=%s, limit=%d", source.name, limit)

    # 목록 페이지를 넘겨 가며 링크를 모은다. 키워드로 거를 걸 감안해 넉넉히.
    link_budget = limit * 4 if keywords else limit
    links: list[str] = []
    seen = set()
    for page in range(1, MAX_LIST_PAGES + 1):
        if len(links) >= link_budget:
            break
        try:
            list_html = client.get(source.url, params={"pageIndex": page})
        except FetchError as exc:
            logger.error("목록 %d쪽을 가져오지 못했습니다: source=%s — %s", page, source.name, exc)
            break
        page_links = _collect_links(list_html, source.url, link_budget)
        fresh = [link for link in page_links if link not in seen]
        if not fresh:
            # 페이지를 넘겨도 같은 목록이면 이 사이트는 페이징 파라미터를 안 받는 것이다.
            logger.info("목록 %d쪽에 새 링크가 없어 멈춥니다.", page)
            break
        seen.update(fresh)
        links.extend(fresh)
        logger.info("목록 %d쪽: 링크 %d개 (누적 %d개)", page, len(fresh), len(links))

    if not links:
        logger.warning(
            "목록에서 링크를 찾지 못했습니다. 사이트 구조가 바뀌었을 수 있습니다: %s", source.url
        )
        return []

    collected: list[dict] = []
    failures = 0
    filtered = 0
    for index, link in enumerate(links, start=1):
        if len(collected) >= limit:
            break
        try:
            article_html = client.get(link)
        except FetchError as exc:
            failures += 1
            logger.error("기사를 가져오지 못했습니다 (%d/%d): %s", index, len(links), exc)
            continue

        article = _extract_article(article_html)
        if not article["title"] or not article["body"]:
            logger.warning("제목이나 본문을 찾지 못해 건너뜁니다: %s", link)
            continue
        if keywords and not _matches(article, keywords):
            filtered += 1
            logger.debug("키워드와 무관해 건너뜁니다: %s", article["title"][:30])
            continue

        collected.append(
            {
                "source": source.name,
                "method": "crawl",
                "category": source.category,
                "source_url": source.url,
                "article_url": link,
                "payload": article,
            }
        )
        logger.info("수집 (%d건째): %s", len(collected), article["title"][:40])

    logger.info(
        "크롤링 완료: source=%s, %d건 성공, %d건 실패, %d건 키워드 불일치",
        source.name,
        len(collected),
        failures,
        filtered,
    )
    return collected
