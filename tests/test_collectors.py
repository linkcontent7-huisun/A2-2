"""수집기 두 종과 HTTP 공통 처리."""

from __future__ import annotations

import pytest

from conftest import ARTICLE_HTML, ARTICLE_HTML_OFFTOPIC, LIST_HTML, RSS_XML, FakeHttp
from news_insight.collectors import crawler, rss
from news_insight.collectors.http import FetchError, HttpClient, _ascii_safe

# ---------------------------------------------------------------------------
# RSS
# ---------------------------------------------------------------------------


def test_RSS_항목을_레코드로_바꾼다(rss_source):
    client = FakeHttp({rss_source.url: RSS_XML})
    records = rss.collect(client, rss_source, limit=10)

    assert len(records) == 2  # 링크 없는 항목은 버린다
    assert records[0]["method"] == "rss"
    assert records[0]["category"] == "성지순례"
    assert records[0]["payload"]["title"] == "칠곡 한티 순례길 걷기 행사"


def test_구글뉴스가_제목에_붙인_언론사명을_떼어_낸다(rss_source):
    records = rss.collect(FakeHttp({rss_source.url: RSS_XML}), rss_source, limit=10)
    assert records[0]["payload"]["publisher"] == "대구일보"
    assert "대구일보" not in records[0]["payload"]["title"]


def test_description_의_HTML_태그를_걷어_낸다(rss_source):
    records = rss.collect(FakeHttp({rss_source.url: RSS_XML}), rss_source, limit=10)
    assert "<p>" not in records[0]["payload"]["body"]


def test_본문이_제목을_되풀이하지_않게_붙인다(rss_source):
    """RSS 는 본문을 안 준다. 가진 정보(제목+요약)를 한 번만 담는다."""
    records = rss.collect(FakeHttp({rss_source.url: RSS_XML}), rss_source, limit=10)
    body = records[0]["payload"]["body"]
    assert body.count("칠곡 한티 순례길 걷기 행사") == 1


@pytest.mark.parametrize("index,expected", [(0, "2026-08-14"), (1, "2026-08-13")])
def test_RSS_날짜_형식_두_가지를_모두_읽는다(rss_source, index, expected):
    records = rss.collect(FakeHttp({rss_source.url: RSS_XML}), rss_source, limit=10)
    assert records[index]["payload"]["published_at"] == expected


def test_limit_을_넘겨_가져오지_않는다(rss_source):
    records = rss.collect(FakeHttp({rss_source.url: RSS_XML}), rss_source, limit=1)
    assert len(records) == 1


def test_피드를_못_가져오면_빈_목록을_돌려준다(rss_source):
    """한 소스가 죽어도 다른 소스 수집은 계속돼야 한다."""
    client = FakeHttp({}, error=FetchError("타임아웃"))
    assert rss.collect(client, rss_source, limit=10) == []


def test_XML_이_깨져_있어도_죽지_않는다(rss_source):
    client = FakeHttp({rss_source.url: "<rss><channel><item>깨진"})
    assert rss.collect(client, rss_source, limit=10) == []


# ---------------------------------------------------------------------------
# 크롤링
# ---------------------------------------------------------------------------


def _crawl_pages(base: str) -> dict[str, str]:
    return {
        base: LIST_HTML,
        f"{base[:base.rfind('/')]}/news/policyNewsView.do?newsId=1": ARTICLE_HTML,
        f"{base[:base.rfind('/')]}/news/policyNewsView.do?newsId=2": ARTICLE_HTML_OFFTOPIC,
    }


def test_목록에서_중복_링크를_한_번만_센다(crawl_source):
    client = FakeHttp(_crawl_pages(crawl_source.url))
    records = crawler.collect(client, crawl_source, limit=10)
    assert len(records) == 2  # 목록에는 링크가 3개지만 두 개는 같은 기사다


def test_기사에서_제목_날짜_본문을_뽑는다(crawl_source):
    client = FakeHttp(_crawl_pages(crawl_source.url))
    records = crawler.collect(client, crawl_source, limit=10)
    payload = records[0]["payload"]

    assert payload["title"] == "지리산 국립공원 순례길 재조명"
    assert payload["published_at"] == "2026-08-12"  # 시간대 부분을 잘라 낸다
    assert "지리산" in payload["body"]


def test_스크립트와_사진설명은_본문에서_뺀다(crawl_source):
    """요약 품질을 떨어뜨리는 군더더기다."""
    client = FakeHttp(_crawl_pages(crawl_source.url))
    body = crawler.collect(client, crawl_source, limit=10)[0]["payload"]["body"]
    assert "noise" not in body and "사진 설명" not in body


def test_키워드는_제목뿐_아니라_본문도_본다(crawl_source):
    """정책브리핑 제목은 주제어를 안 쓰는 경우가 흔하다."""
    client = FakeHttp(_crawl_pages(crawl_source.url))
    records = crawler.collect(client, crawl_source, limit=10, keywords=["순례"])
    assert len(records) == 1
    assert records[0]["payload"]["title"] == "지리산 국립공원 순례길 재조명"


def test_키워드와_무관한_기사는_버린다(crawl_source):
    client = FakeHttp(_crawl_pages(crawl_source.url))
    records = crawler.collect(client, crawl_source, limit=10, keywords=["반도체"])
    assert [record["payload"]["title"] for record in records] == ["반도체 수출 실적 발표"]


def test_목록을_못_가져오면_빈_목록을_돌려준다(crawl_source):
    client = FakeHttp({}, error=FetchError("503"))
    assert crawler.collect(client, crawl_source, limit=10) == []


def test_링크가_하나도_없으면_경고하고_멈춘다(crawl_source, caplog):
    """사이트가 개편되면 선택자가 깨진다. 조용히 0건을 돌려주면 원인을 못 찾는다."""
    client = FakeHttp({crawl_source.url: "<html><body>목록이 없다</body></html>"})
    assert crawler.collect(client, crawl_source, limit=10) == []
    assert any("링크를 찾지 못했습니다" in record.message for record in caplog.records)


def test_같은_목록이_반복되면_페이지_넘기기를_멈춘다(crawl_source):
    """페이징 파라미터를 안 받는 사이트에서 무한히 요청하지 않게 한다."""
    client = FakeHttp(_crawl_pages(crawl_source.url))
    crawler.collect(client, crawl_source, limit=10)
    list_requests = [url for url in client.requested if "policyNewsView" not in url]
    assert len(list_requests) <= 2


# ---------------------------------------------------------------------------
# HTTP 공통
# ---------------------------------------------------------------------------


def test_헤더에_못_넣는_문자를_걷어_낸다():
    """HTTP 헤더는 latin-1 만 보낼 수 있다.
    config.json 의 user_agent 에 한글을 적으면 요청하는 순간 죽었다."""
    assert "코디세이" not in _ascii_safe("Bot/1.0 (코디세이 A2-2)")
    assert "Bot/1.0" in _ascii_safe("Bot/1.0 (코디세이 A2-2)")


def test_영문만_있으면_그대로_둔다():
    value = "Mozilla/5.0 (compatible; Bot/1.0)"
    assert _ascii_safe(value) == value


class _Response:
    def __init__(self, status_code, text="ok", encoding="utf-8"):
        self.status_code = status_code
        self.text = text
        self.encoding = encoding
        self.apparent_encoding = "utf-8"


def test_404_는_재시도하지_않는다(monkeypatch):
    """다시 불러도 404 다. 재시도는 시간만 버린다."""
    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        return _Response(404)

    client = HttpClient(user_agent="Bot/1.0", delay_sec=0)
    monkeypatch.setattr(client._session, "get", fake_get)
    with pytest.raises(FetchError, match="404"):
        client.get("https://example.test/x")
    assert len(calls) == 1


def test_503_은_재시도한다(monkeypatch):
    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        return _Response(503) if len(calls) == 1 else _Response(200, "본문")

    client = HttpClient(user_agent="Bot/1.0", delay_sec=0)
    monkeypatch.setattr(client._session, "get", fake_get)
    monkeypatch.setattr("news_insight.collectors.http.time.sleep", lambda _s: None)
    assert client.get("https://example.test/x") == "본문"
    assert len(calls) == 2


def test_인코딩이_없으면_추정값을_쓴다(monkeypatch):
    """한국 사이트는 인코딩을 안 주거나 틀리게 주는 곳이 많다. 두면 본문이 깨진다."""
    response = _Response(200, "한글 본문", encoding="ISO-8859-1")
    client = HttpClient(user_agent="Bot/1.0", delay_sec=0)
    monkeypatch.setattr(client._session, "get", lambda url, **kwargs: response)
    client.get("https://example.test/x")
    assert response.encoding == "utf-8"
