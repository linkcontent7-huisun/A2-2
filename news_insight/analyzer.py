"""AI 인사이트 분석.

기사 하나를 요약하는 것과, 기사 여러 건을 **묶어서** 보는 것은 다른 일이다.
여기서는 기간·카테고리로 고른 기사 묶음을 한 번에 넘겨
트렌드·핵심 키워드·공통점과 차이점·시사점을 뽑는다.

명세는 분석 항목 2개 이상을 요구한다. 네 가지를 모두 낸다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .ai import AiCallError
from .storage import Storage

logger = logging.getLogger(__name__)

# 한 번에 넘길 기사 수. 너무 많이 넣으면 모델이 앞쪽만 보고 뒤를 흘린다.
MAX_ARTICLES = 40
# 기사당 넘길 글자 수. 요약이 있으면 요약을, 없으면 본문 앞부분을 쓴다.
MAX_CHARS_PER_ARTICLE = 400

ANALYSIS_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "trends": {"type": "ARRAY", "items": {"type": "STRING"}},
        "keywords": {"type": "ARRAY", "items": {"type": "STRING"}},
        "commonalities": {"type": "STRING"},
        "implications": {"type": "STRING"},
    },
    "required": ["trends", "keywords", "commonalities", "implications"],
}


class AnalysisError(Exception):
    """분석할 기사가 없거나 결과가 쓸모없을 때."""


@dataclass
class AnalysisResult:
    article_count: int
    trends: list[str]
    keywords: list[str]
    commonalities: str
    implications: str
    model: str
    date_from: str | None = None
    date_to: str | None = None
    category: str | None = None

    def to_record(self) -> dict:
        return {
            "article_count": self.article_count,
            "trends": self.trends,
            "keywords": self.keywords,
            "commonalities": self.commonalities,
            "implications": self.implications,
            "model": self.model,
            "date_from": self.date_from,
            "date_to": self.date_to,
            "category": self.category,
        }


def _build_corpus(rows) -> str:
    """모델에 넘길 기사 묶음 텍스트를 만든다.

    요약이 붙어 있으면 요약을 쓴다. 같은 토큰으로 더 많은 기사를 볼 수 있고,
    이미 군더더기가 걷힌 상태라 트렌드가 더 또렷하게 보인다.
    """
    blocks = []
    for row in rows[:MAX_ARTICLES]:
        text = (row["summary"] or row["body"] or "")[:MAX_CHARS_PER_ARTICLE]
        date = row["published_at"] or "날짜 미상"
        blocks.append(f"- ({date} / {row['category']}) {row['title']}\n  {text}")
    return "\n".join(blocks)


def _prompt(corpus: str, count: int, scope: str) -> str:
    return (
        "당신은 뉴스 분석가입니다. 아래 기사 묶음을 종합해 분석하세요.\n\n"
        f"[분석 대상] {scope} · 총 {count}건\n\n"
        f"[기사 목록]\n{corpus}\n\n"
        "[요청]\n"
        "- trends: 이 기간에 드러나는 주요 트렌드 3~5개. 각각 한 문장.\n"
        "- keywords: 반복해서 등장하는 핵심 키워드 5~8개. 명사로만.\n"
        "- commonalities: 기사들의 공통점과 눈에 띄는 차이점을 2~3문장으로.\n"
        "- implications: 이 흐름이 뜻하는 바와 시사점을 2~3문장으로.\n"
        "- 기사에 없는 사실이나 수치를 지어내지 않습니다.\n"
        "- 근거가 얕으면 단정하지 말고 '~로 보인다'로 씁니다.\n\n"
        '[출력 형식]\n'
        '{"trends": ["트렌드"], "keywords": ["키워드"], '
        '"commonalities": "공통점과 차이점", "implications": "시사점"}'
    )


def analyze(
    storage: Storage,
    client,
    *,
    date_from: str | None = None,
    date_to: str | None = None,
    category: str | None = None,
) -> AnalysisResult:
    """조건에 맞는 기사를 모아 AI 분석을 요청하고 결과를 저장한다."""
    rows = storage.select_articles(date_from=date_from, date_to=date_to, category=category)
    if not rows:
        raise AnalysisError(
            "조건에 맞는 기사가 없습니다. fetch·clean 을 먼저 실행했는지 확인하세요."
        )

    scope_parts = []
    if date_from or date_to:
        scope_parts.append(f"{date_from or '처음'} ~ {date_to or '현재'}")
    if category:
        scope_parts.append(f"카테고리 {category}")
    scope = ", ".join(scope_parts) or "전체 기간"

    logger.info("분석 대상: %d건 (%s)", len(rows), scope)
    if len(rows) > MAX_ARTICLES:
        # 잘라 낸 사실을 조용히 넘기면 "전체를 봤다"고 오해하게 된다.
        logger.warning(
            "기사가 %d건이라 최신 %d건만 분석에 넣습니다.", len(rows), MAX_ARTICLES
        )

    logger.info("AI 분석 요청 중...")
    try:
        data = client.complete_json(_prompt(_build_corpus(rows), len(rows), scope), ANALYSIS_SCHEMA)
    except AiCallError as exc:
        raise AnalysisError(f"AI 분석에 실패했습니다: {exc}") from None

    trends = [str(item).strip() for item in (data.get("trends") or []) if str(item).strip()]
    keywords = [str(item).strip() for item in (data.get("keywords") or []) if str(item).strip()]
    if not trends or not keywords:
        raise AnalysisError("분석 결과에 트렌드나 키워드가 비어 있습니다.")

    result = AnalysisResult(
        article_count=len(rows),
        trends=trends[:5],
        keywords=keywords[:8],
        commonalities=str(data.get("commonalities") or "").strip(),
        implications=str(data.get("implications") or "").strip(),
        model=getattr(client, "last_model", "") or client.name,
        date_from=date_from,
        date_to=date_to,
        category=category,
    )
    analysis_id = storage.save_analysis(result.to_record())
    logger.info("분석 완료 — 저장 ID=%d", analysis_id)
    return result


def format_result(result: AnalysisResult) -> str:
    """콘솔에 그대로 찍을 수 있는 형태로 만든다."""
    lines = ["", "=== AI 인사이트 분석 결과 ===", ""]
    lines.append("[주요 트렌드]")
    lines += [f"- {item}" for item in result.trends]
    lines.append("")
    lines.append("[핵심 키워드]")
    lines.append(", ".join(result.keywords))
    lines.append("")
    lines.append("[공통점 / 차이점]")
    lines.append(result.commonalities or "-")
    lines.append("")
    lines.append("[시사점]")
    lines.append(result.implications or "-")
    lines.append("")
    return "\n".join(lines)
