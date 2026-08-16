"""AI 단계, 리포트, 내보내기, 설정."""

from __future__ import annotations

import json

import pytest

from conftest import FakeAi, make_clean, write_config
from news_insight import charts, exporter, report
from news_insight.ai import AiCallError, AiKeyMissingError, GeminiClient, _parse_json_text
from news_insight.analyzer import AnalysisError, analyze
from news_insight.config import ConfigError, load_config
from news_insight.exporter import ExportError
from news_insight.summarizer import analyze_sentiment, summarize

# ---------------------------------------------------------------------------
# AI 응답 해석
# ---------------------------------------------------------------------------


def test_코드펜스가_붙어_와도_JSON_을_읽는다():
    assert _parse_json_text('```json\n{"summary": "요약"}\n```') == {"summary": "요약"}


def test_JSON_이_아니면_실패로_본다():
    with pytest.raises(AiCallError, match="JSON"):
        _parse_json_text("죄송합니다, 답변드릴 수 없습니다")


def test_키가_없으면_발급_주소까지_알려_준다():
    with pytest.raises(AiKeyMissingError, match="aistudio"):
        GeminiClient("")


# ---------------------------------------------------------------------------
# 요약
# ---------------------------------------------------------------------------


def test_요약을_저장하고_글자_수를_기록한다(storage):
    article_id = make_clean(storage)
    stats = summarize(storage, FakeAi({"summary": "요약문입니다."}))

    assert stats.succeeded == 1
    row = storage.select_articles(article_id=article_id)[0]
    assert row["summary"] == "요약문입니다."
    assert row["summary_chars"] == len("요약문입니다.")


def test_이미_요약된_기사는_기본으로_건너뛴다(storage):
    """명세의 요구다. 같은 기사에 돈과 시간을 두 번 쓰지 않는다."""
    article_id = make_clean(storage)
    storage.save_summary(article_id, "먼저 붙인 요약")
    stats = summarize(storage, FakeAi())  # 응답을 준비하지 않았다 = 부르면 안 된다

    assert stats.total == 0


def test_force_를_주면_다시_요약한다(storage):
    article_id = make_clean(storage)
    storage.save_summary(article_id, "예전 요약")
    summarize(storage, FakeAi({"summary": "새 요약"}), force=True)
    assert storage.select_articles(article_id=article_id)[0]["summary"] == "새 요약"


def test_한_건이_실패해도_나머지는_계속_간다(storage):
    """명세: API 실패 시 로깅 후 스킵."""
    make_clean(storage, "https://t/1")
    make_clean(storage, "https://t/2")
    stats = summarize(storage, FakeAi(AiCallError("쿼터 초과"), {"summary": "두 번째 요약"}))

    assert (stats.succeeded, stats.failed) == (1, 1)


def test_빈_요약은_실패로_센다(storage):
    make_clean(storage)
    stats = summarize(storage, FakeAi({"summary": "   "}))
    assert (stats.succeeded, stats.failed) == (0, 1)


def test_id_를_주면_그_기사만_요약한다(storage):
    first = make_clean(storage, "https://t/1")
    make_clean(storage, "https://t/2")
    stats = summarize(storage, FakeAi({"summary": "요약"}), article_id=first)
    assert stats.total == 1


# ---------------------------------------------------------------------------
# 감성 분석 (보너스)
# ---------------------------------------------------------------------------


def test_감성과_점수를_저장한다(storage):
    article_id = make_clean(storage)
    analyze_sentiment(storage, FakeAi({"sentiment": "positive", "score": 0.8, "reason": "-"}))
    row = storage.select_articles(article_id=article_id)[0]
    assert row["sentiment"] == "positive"
    assert row["sentiment_score"] == pytest.approx(0.8)


def test_한국어로_돌려줘도_받아_준다(storage):
    make_clean(storage)
    analyze_sentiment(storage, FakeAi({"sentiment": "긍정", "score": 0.5, "reason": "-"}))
    assert storage.select_articles()[0]["sentiment"] == "positive"


def test_점수를_범위_안으로_묶는다(storage):
    make_clean(storage)
    analyze_sentiment(storage, FakeAi({"sentiment": "positive", "score": 7.5, "reason": "-"}))
    assert storage.select_articles()[0]["sentiment_score"] == pytest.approx(1.0)


def test_감성_값을_못_읽으면_실패로_센다(storage):
    make_clean(storage)
    stats = analyze_sentiment(storage, FakeAi({"sentiment": "그저 그럼", "score": 0, "reason": "-"}))
    assert stats.failed == 1


# ---------------------------------------------------------------------------
# 인사이트 분석
# ---------------------------------------------------------------------------

ANALYSIS_OK = {
    "trends": ["순례길 걷기 관광이 늘고 있다", "지자체가 코스를 개발한다"],
    "keywords": ["순례길", "성지", "걷기"],
    "commonalities": "공통점입니다.",
    "implications": "시사점입니다.",
}


def test_분석_결과를_저장하고_돌려준다(storage):
    make_clean(storage)
    result = analyze(storage, FakeAi(ANALYSIS_OK))

    assert result.article_count == 1
    assert result.keywords == ["순례길", "성지", "걷기"]
    assert storage.latest_analysis()["trends"] == ANALYSIS_OK["trends"]


def test_기사가_없으면_무엇을_먼저_할지_알려_준다(storage):
    with pytest.raises(AnalysisError, match="fetch"):
        analyze(storage, FakeAi(ANALYSIS_OK))


def test_트렌드가_비면_실패로_본다(storage):
    make_clean(storage)
    with pytest.raises(AnalysisError, match="비어"):
        analyze(storage, FakeAi({**ANALYSIS_OK, "trends": []}))


def test_요약이_있으면_요약을_프롬프트에_쓴다(storage):
    """같은 토큰으로 더 많은 기사를 볼 수 있다."""
    article_id = make_clean(storage)
    storage.save_summary(article_id, "이것은 붙여 둔 요약이다")
    client = FakeAi(ANALYSIS_OK)
    analyze(storage, client)
    assert "이것은 붙여 둔 요약이다" in client.prompts[0]


def test_기간과_카테고리가_분석_기록에_남는다(storage):
    make_clean(storage, category="성지순례", published_at="2026-08-14")
    analyze(storage, FakeAi(ANALYSIS_OK), date_from="2026-08-01", category="성지순례")
    saved = storage.latest_analysis()
    assert saved["date_from"] == "2026-08-01" and saved["category"] == "성지순례"


# ---------------------------------------------------------------------------
# 리포트
# ---------------------------------------------------------------------------


def test_리포트에_명세가_요구한_항목이_모두_있다(storage):
    article_id = make_clean(storage)
    storage.save_summary(article_id, "요약")
    analyze(storage, FakeAi(ANALYSIS_OK))

    content = report.build_report(storage)
    for heading in ["품질 지표", "TOP N 집계", "AI 인사이트", "핵심 키워드", "시사점"]:
        assert heading in content


def test_분석_전에는_무엇을_먼저_할지_안내한다(storage):
    make_clean(storage)
    assert "analyze" in report.build_report(storage)


def test_평문_변환이_표와_링크를_읽을_수_있게_바꾼다(storage):
    make_clean(storage)
    plain = report.to_plain_text(report.build_report(storage))
    assert "|" not in plain
    assert "](" not in plain


def test_리포트를_두_형식으로_저장한다(storage, tmp_path):
    make_clean(storage)
    content = report.build_report(storage)
    assert report.save_report(content, tmp_path, "md").name == "report.md"
    assert report.save_report(content, tmp_path, "txt").name == "report.txt"


def test_빈출_낱말에서_불용어를_뺀다(storage):
    make_clean(storage, "https://t/1", title="순례길 관련 기자 소식")
    make_clean(storage, "https://t/2", title="순례길 걷기 행사")
    words = dict(report._top_keywords(storage.select_articles()))
    assert words.get("순례길") == 2
    assert "기자" not in words and "관련" not in words


# ---------------------------------------------------------------------------
# 차트
# ---------------------------------------------------------------------------


def test_차트_PNG_가_실제로_만들어진다(storage, tmp_path):
    make_clean(storage, "https://t/1", published_at="2026-08-14")
    make_clean(storage, "https://t/2", category="종교관광", published_at="2026-08-15")

    paths = charts.build_all(storage, tmp_path)
    assert {path.name for path in paths} == {"chart_category.png", "chart_daily.png"}
    for path in paths:
        assert path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_데이터가_없으면_차트를_만들지_않는다(storage, tmp_path):
    assert charts.build_all(storage, tmp_path) == []


def test_오래된_날짜는_일자별_차트에서_뺀다(tmp_path):
    """뉴스 검색에는 몇 년 전 기사가 섞인다. 그대로 그리면 최근 흐름이 뭉친다."""
    counts = {"2016-09-27": 1, "2026-08-14": 3, "2026-08-15": 5}
    path = charts.daily_trend_chart(counts, tmp_path / "d.png", last_days=30)
    assert path and path.exists()


# ---------------------------------------------------------------------------
# 내보내기
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["csv", "jsonl", "xlsx"])
def test_세_형식으로_내보낸다(storage, tmp_path, fmt):
    make_clean(storage)
    path = exporter.export(storage.select_articles(), tmp_path, fmt)
    assert path.exists() and path.stat().st_size > 0


def test_CSV_는_엑셀에서_한글이_깨지지_않게_BOM_을_붙인다(storage, tmp_path):
    make_clean(storage)
    raw = exporter.export(storage.select_articles(), tmp_path, "csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")


def test_JSONL_은_한_줄에_한_건이다(storage, tmp_path):
    make_clean(storage, "https://t/1")
    make_clean(storage, "https://t/2")
    lines = exporter.export(storage.select_articles(), tmp_path, "jsonl").read_text(
        encoding="utf-8"
    ).strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["title"]


def test_내보낼_기사가_없으면_알려_준다(storage, tmp_path):
    with pytest.raises(ExportError, match="없습니다"):
        exporter.export([], tmp_path, "csv")


def test_모르는_형식은_거부한다(storage, tmp_path):
    make_clean(storage)
    with pytest.raises(ExportError, match="지원하지 않는"):
        exporter.export(storage.select_articles(), tmp_path, "pdf")


# ---------------------------------------------------------------------------
# 설정
# ---------------------------------------------------------------------------


def test_설정_파일이_없으면_무엇을_복사할지_알려_준다(tmp_path):
    with pytest.raises(ConfigError, match="config.example.json"):
        load_config(tmp_path / "없는파일.json")


def test_API_키는_config_가_아니라_환경_변수에서_읽는다(tmp_path, monkeypatch):
    """config.json 은 저장소에 올라간다. 여기에 키를 적으면 규칙이 무너진다."""
    monkeypatch.setenv("GEMINI_API_KEY", "실제키값")
    monkeypatch.setattr("news_insight.config.ROOT", tmp_path)
    assert load_config(write_config(tmp_path)).llm_api_key == "실제키값"


def test_자리표시자_키는_없는_것으로_친다(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "your-api-key")
    monkeypatch.setattr("news_insight.config.ROOT", tmp_path)
    assert load_config(write_config(tmp_path)).llm_api_key is None


def test_중복_정책_값이_이상하면_거부한다(tmp_path, monkeypatch):
    monkeypatch.setattr("news_insight.config.ROOT", tmp_path)
    with pytest.raises(ConfigError, match="dedup_policy"):
        load_config(write_config(tmp_path, collection={"dedup_policy": "overwrite"}))


def test_요청_간격이_너무_짧으면_거부한다(tmp_path, monkeypatch):
    """명세의 제약이자 상대 서버에 대한 예의다."""
    monkeypatch.setattr("news_insight.config.ROOT", tmp_path)
    with pytest.raises(ConfigError, match="과도한 요청"):
        load_config(write_config(tmp_path, collection={"request_delay_sec": 0.05}))


def test_소스_이름이_겹치면_거부한다(tmp_path, monkeypatch):
    """이름이 겹치면 --source 로 하나만 고를 수 없다."""
    monkeypatch.setattr("news_insight.config.ROOT", tmp_path)
    source = {"name": "같은이름", "method": "rss", "category": "c", "url": "https://t/rss"}
    with pytest.raises(ConfigError, match="중복"):
        load_config(write_config(tmp_path, sources=[source, dict(source)]))


def test_수집_방법으로_소스를_고른다(tmp_path, monkeypatch):
    monkeypatch.setattr("news_insight.config.ROOT", tmp_path)
    sources = [
        {"name": "a", "method": "rss", "category": "c", "url": "https://t/1"},
        {"name": "b", "method": "crawl", "category": "c", "url": "https://t/2"},
        {"name": "c", "method": "rss", "category": "c", "url": "https://t/3", "enabled": False},
    ]
    config = load_config(write_config(tmp_path, sources=sources))
    assert [source.name for source in config.sources_for(method="rss")] == ["a"]
    assert len(config.sources_for()) == 2  # 꺼 둔 소스는 항상 빠진다
