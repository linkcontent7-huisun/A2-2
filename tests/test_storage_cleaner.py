"""저장소와 정제.

명세가 못박은 두 가지를 여기서 지킨다.
  - raw 와 clean 을 분리 저장한다
  - 중복은 정책(skip/upsert)에 따라 처리한다
"""

from __future__ import annotations

import pytest

from conftest import make_clean, make_raw
from news_insight import cleaner
from news_insight.storage import url_hash

# ---------------------------------------------------------------------------
# 중복 판정 키
# ---------------------------------------------------------------------------


def test_추적_파라미터가_달라도_같은_기사로_본다():
    """utm_source 하나 붙었다고 다른 기사로 세면 중복이 그대로 쌓인다."""
    plain = "https://news.test/article/1"
    tracked = "https://news.test/article/1?utm_source=naver&utm_medium=rss"
    assert url_hash(plain) == url_hash(tracked)


def test_끝의_슬래시와_대소문자를_무시한다():
    assert url_hash("https://News.Test/A/") == url_hash("https://news.test/A")


def test_진짜_다른_기사는_다른_키다():
    assert url_hash("https://news.test/1") != url_hash("https://news.test/2")


def test_의미_있는_쿼리는_구분한다():
    """newsId 같은 파라미터를 지우면 서로 다른 기사가 하나로 뭉친다."""
    assert url_hash("https://news.test/v?newsId=1") != url_hash("https://news.test/v?newsId=2")


# ---------------------------------------------------------------------------
# raw / clean 분리
# ---------------------------------------------------------------------------


def test_raw_는_중복도_그대로_쌓는다(storage):
    """같은 기사를 두 번 수집한 것도 사실이다. raw 에서는 지우지 않는다."""
    storage.insert_raw(make_raw())
    storage.insert_raw(make_raw())
    assert storage.raw_count() == 2


def test_정제하지_않은_raw_만_가져온다(storage):
    storage.insert_raw(make_raw("https://example.test/a1"))
    storage.insert_raw(make_raw("https://example.test/a2"))
    cleaner.clean_all(storage, policy="skip", min_body_chars=10)
    assert storage.fetch_raw(only_uncleaned=True) == []


def test_reset_하면_raw_에서_다시_정제할_수_있다(storage):
    """정제 규칙이 틀렸다는 걸 나중에 알아도, 다시 수집할 필요가 없어야 한다.
    raw/clean 을 나눠 둔 이유가 이것이다."""
    storage.insert_raw(make_raw())
    cleaner.clean_all(storage, policy="skip", min_body_chars=10)

    assert storage.reset_clean() == 1
    stats = cleaner.clean_all(storage, policy="skip", min_body_chars=10)
    assert stats.inserted == 1


def test_이미_정제한_raw_는_다시_보지_않는다(storage):
    storage.insert_raw(make_raw())
    cleaner.clean_all(storage, policy="skip", min_body_chars=10)
    assert cleaner.clean_all(storage, policy="skip", min_body_chars=10).total == 0


def test_버린_raw_도_다시_보지_않는다(storage):
    """버린 것을 표시하지 않으면 clean 을 돌릴 때마다 같은 경고가 되풀이된다."""
    storage.insert_raw(make_raw(payload={"body": "짧다"}))
    assert cleaner.clean_all(storage, policy="skip", min_body_chars=50).dropped == 1
    assert cleaner.clean_all(storage, policy="skip", min_body_chars=50).total == 0


# ---------------------------------------------------------------------------
# 중복 정책
# ---------------------------------------------------------------------------


def test_skip_은_기존_요약을_지키지_않고_두었던_것을_그대로_둔다(storage):
    article_id = make_clean(storage)
    storage.save_summary(article_id, "먼저 붙인 요약")

    storage.insert_raw(make_raw(payload={"title": "제목이 바뀌었다"}))
    stats = cleaner.clean_all(storage, policy="skip", min_body_chars=10)

    assert stats.skipped == 1
    row = storage.select_articles(article_id=article_id)[0]
    assert row["summary"] == "먼저 붙인 요약"  # 요약을 잃지 않는다


def test_upsert_는_본문과_제목을_새_값으로_덮는다(storage):
    article_id = make_clean(storage)
    storage.insert_raw(make_raw(payload={"title": "수정된 제목", "body": "새 본문 " * 20}))
    stats = cleaner.clean_all(storage, policy="upsert", min_body_chars=10)

    assert stats.updated == 1
    assert storage.select_articles(article_id=article_id)[0]["title"] == "수정된 제목"


def test_같은_실행_안에서도_중복이_걸린다(storage):
    """한 번의 fetch 로 같은 기사가 여러 소스에서 들어오는 일이 흔하다."""
    storage.insert_raw(make_raw())
    storage.insert_raw(make_raw())
    stats = cleaner.clean_all(storage, policy="skip", min_body_chars=10)
    assert (stats.inserted, stats.skipped) == (1, 1)


# ---------------------------------------------------------------------------
# 정제 규칙
# ---------------------------------------------------------------------------


def test_제목이_없으면_버린다(storage):
    storage.insert_raw(make_raw(payload={"title": "   "}))
    stats = cleaner.clean_all(storage, policy="skip", min_body_chars=10)
    assert stats.dropped == 1
    assert "제목 없음" in stats.drop_reasons


def test_본문이_짧으면_버리고_사유를_남긴다(storage):
    """요약해도 원문보다 나을 게 없고, 분석 재료로도 못 쓴다."""
    storage.insert_raw(make_raw(payload={"body": "짧다"}))
    stats = cleaner.clean_all(storage, policy="skip", min_body_chars=50)
    assert stats.dropped == 1
    assert "본문 50자 미만" in stats.drop_reasons


def test_전각_문자와_제로폭_문자를_정리한다():
    """눈에 안 보이는 문자가 남으면 중복 판정과 글자 수가 어긋난다."""
    assert cleaner.normalize_text("ＡＢＣ　１２３") == "ABC 123"
    assert cleaner.normalize_text("성지​순례") == "성지순례"


def test_줄바꿈과_연속_공백을_한_칸으로_만든다():
    assert cleaner.normalize_text("가\n\n나\t\t다   라") == "가 나 다 라"


def test_저작권_문구와_기자_이메일을_걷어_낸다():
    text = cleaner.normalize_text("본문입니다. 무단전재 및 재배포 금지 reporter@news.co.kr")
    assert "무단전재" not in text and "@" not in text


@pytest.mark.parametrize(
    "given,expected",
    [
        ("2026-08-14", "2026-08-14"),
        ("2026.08.14", "2026-08-14"),
        ("2026/08/14", "2026-08-14"),
        ("2026-08-12T09:07:00Z", "2026-08-12"),
        ("2026-08-14 09:30:00", "2026-08-14"),
    ],
)
def test_날짜_형식을_하나로_통일한다(given, expected):
    """통일하지 않으면 기간 필터와 일자별 차트가 조용히 빈 결과를 낸다."""
    assert cleaner.normalize_date(given) == expected


@pytest.mark.parametrize("given", ["", None, "어제", "20260814090000"])
def test_읽을_수_없는_날짜는_None_이다(given):
    assert cleaner.normalize_date(given) is None


# ---------------------------------------------------------------------------
# 조회와 집계
# ---------------------------------------------------------------------------


def test_카테고리와_기간으로_거른다(storage):
    make_clean(storage, "https://t/1", category="성지순례", published_at="2026-08-01")
    make_clean(storage, "https://t/2", category="종교관광", published_at="2026-08-10")

    assert len(storage.select_articles(category="성지순례")) == 1
    assert len(storage.select_articles(date_from="2026-08-05")) == 1
    assert len(storage.select_articles(date_from="2026-08-01", date_to="2026-08-10")) == 2


def test_요약_여부로_거른다(storage):
    first = make_clean(storage, "https://t/1")
    make_clean(storage, "https://t/2")
    storage.save_summary(first, "요약문")

    assert len(storage.select_articles(status="summarized")) == 1
    assert len(storage.select_articles(status="unsummarized")) == 1


def test_키워드는_제목과_본문을_함께_본다(storage):
    make_clean(storage, "https://t/1", title="전혀 다른 제목", body="여기에 순례길 이야기가 있다")
    assert len(storage.select_articles(keyword="순례길")) == 1


def test_페이지네이션이_겹치지_않는다(storage):
    for index in range(5):
        make_clean(storage, f"https://t/{index}")
    first = storage.select_articles(limit=2, offset=0)
    second = storage.select_articles(limit=2, offset=2)
    assert {row["id"] for row in first}.isdisjoint({row["id"] for row in second})


def test_품질_지표가_실제_수치와_맞는다(storage):
    first = make_clean(storage, "https://t/1")
    make_clean(storage, "https://t/2")
    storage.save_summary(first, "요약")

    metrics = storage.quality_metrics()
    assert metrics["clean_total"] == 2
    assert metrics["summarized"] == 1
    assert metrics["summary_rate"] == pytest.approx(50.0)


def test_기사가_없어도_지표_계산이_죽지_않는다(storage):
    """0으로 나누는 자리가 두 군데 있다."""
    metrics = storage.quality_metrics()
    assert metrics["clean_total"] == 0
    assert metrics["clean_rate"] == 0.0
    assert metrics["summary_rate"] == 0.0
