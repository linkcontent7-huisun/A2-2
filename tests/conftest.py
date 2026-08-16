"""테스트 공용 준비물.

네트워크도 AI API 도 부르지 않는다. 키가 없는 사람도, CI 도 그대로 돌려야 하고,
부를 때마다 결과가 달라지면 테스트가 무엇을 보장하는지 알 수 없기 때문이다.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from news_insight.config import Source  # noqa: E402
from news_insight.storage import Storage, url_hash  # noqa: E402


class FakeAi:
    """지정한 응답을 차례로 돌려주는 가짜 AI 클라이언트.

    예외 객체를 넣어 두면 그 자리에서 던진다 — 실패 경로를 시험할 때 쓴다.
    """

    name = "fake"

    def __init__(self, *responses):
        self.responses = list(responses)
        self.prompts: list[str] = []
        self.last_model = "fake-model"

    def complete_json(self, prompt: str, schema: dict) -> dict:
        self.prompts.append(prompt)
        if not self.responses:
            raise AssertionError("FakeAi 에 준비된 응답이 없습니다")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class FakeHttp:
    """URL → 본문 사전을 그대로 돌려주는 가짜 HTTP 클라이언트."""

    def __init__(self, pages: dict[str, str], error: Exception | None = None):
        self.pages = pages
        self.error = error
        self.requested: list[str] = []

    def get(self, url: str, *, params: dict | None = None) -> str:
        self.requested.append(url)
        if self.error:
            raise self.error
        if url in self.pages:
            return self.pages[url]
        # 페이징 요청은 같은 목록을 돌려준다 (2쪽부터는 새 링크가 없는 상황)
        for key, value in self.pages.items():
            if url.startswith(key):
                return value
        raise AssertionError(f"준비되지 않은 URL: {url}")


@pytest.fixture
def storage(tmp_path) -> Storage:
    with Storage(tmp_path / "test.db") as store:
        yield store


@pytest.fixture
def rss_source() -> Source:
    return Source(name="테스트피드", method="rss", category="성지순례", url="https://example.test/rss")


@pytest.fixture
def crawl_source() -> Source:
    return Source(name="테스트사이트", method="crawl", category="정책", url="https://example.test/list")


def make_raw(url: str = "https://example.test/a1", **overrides) -> dict:
    """raw 저장소에 넣을 레코드 하나."""
    record = {
        "source": "테스트피드",
        "method": "rss",
        "category": "성지순례",
        "source_url": "https://example.test/rss",
        "article_url": url,
        "payload": {
            "title": "성지순례 기사 제목",
            "published_at": "2026-08-14",
            "body": "본문 " * 30,
        },
    }
    payload_overrides = overrides.pop("payload", {})
    record.update(overrides)
    record["payload"].update(payload_overrides)
    return record


def make_clean(storage: Storage, url: str = "https://example.test/a1", **overrides) -> int:
    """clean 저장소에 기사 하나를 바로 넣는다 (정제 단계를 건너뛰는 테스트용)."""
    raw_id = storage.insert_raw(make_raw(url))
    record = {
        "raw_id": raw_id,
        "url_hash": url_hash(url),
        "title": "성지순례 기사 제목",
        "article_url": url,
        "source": "테스트피드",
        "method": "rss",
        "category": "성지순례",
        "published_at": "2026-08-14",
        "body": "본문입니다. " * 20,
    }
    record.update(overrides)
    storage.upsert_clean(record, "upsert")
    # 파이프라인이 하는 일을 그대로 흉내 낸다. 표시하지 않으면 이 raw 가
    # '아직 정제 안 된 것'으로 남아 뒤이은 clean 테스트의 개수가 어긋난다.
    storage.mark_raw_processed(raw_id)
    return storage.select_articles(article_url=url, limit=1)[0]["id"]


RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item>
    <title>칠곡 한티 순례길 걷기 행사 - 대구일보</title>
    <link>https://example.test/news/1</link>
    <pubDate>Thu, 14 Aug 2026 09:00:00 GMT</pubDate>
    <description>&lt;p&gt;한티 순례길에서 걷기 행사가 열린다&lt;/p&gt;</description>
  </item>
  <item>
    <title>천주교 성지 순례객 증가 - 가톨릭신문</title>
    <link>https://example.test/news/2</link>
    <pubDate>2026-08-13</pubDate>
    <description>순례객이 늘고 있다</description>
  </item>
  <item>
    <title>링크가 없는 기사</title>
    <pubDate>Thu, 14 Aug 2026 09:00:00 GMT</pubDate>
    <description>버려져야 한다</description>
  </item>
</channel></rss>
"""

LIST_HTML = """
<html><body>
  <div class="list_type"><a href="/news/policyNewsView.do?newsId=1">기사 1</a></div>
  <div class="list_type"><a href="/news/policyNewsView.do?newsId=1">기사 1 중복</a></div>
  <div class="list_type"><a href="/news/policyNewsView.do?newsId=2">기사 2</a></div>
</body></html>
"""

ARTICLE_HTML = """
<html><head>
  <meta property="og:title" content="지리산 국립공원 순례길 재조명" />
  <meta property="article:published_time" content="2026-08-12T09:07:00Z" />
</head><body>
  <div class="article_body">
    <script>var noise = 1;</script>
    지리산 국립공원 안의 역사문화자원을 다시 살펴본다. 걷기 좋은 순례 코스로 개발한다.
    <figcaption>사진 설명은 본문이 아니다</figcaption>
  </div>
</body></html>
"""

ARTICLE_HTML_OFFTOPIC = """
<html><head>
  <meta property="og:title" content="반도체 수출 실적 발표" />
  <meta property="article:published_time" content="2026-08-11T09:00:00Z" />
</head><body>
  <div class="article_body">반도체 수출이 늘었다는 내용이며 다른 주제는 담고 있지 않다.</div>
</body></html>
"""


def write_config(tmp_path: Path, **overrides) -> Path:
    """검증용 config.json 을 만든다."""
    data = {
        "sources": [
            {
                "name": "피드",
                "method": "rss",
                "category": "성지순례",
                "url": "https://example.test/rss",
            }
        ],
        "collection": {"dedup_policy": "skip", "request_delay_sec": 1.0},
        "ai": {"provider": "gemini", "api_key_env": "GEMINI_API_KEY"},
    }
    data.update(overrides)
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path
