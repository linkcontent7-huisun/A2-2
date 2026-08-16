"""AI 요약과 감성 분석.

명세의 요구가 세 가지다.
  - 요약 대상 선택 옵션 (`--all`, `--id`, `--unsummarized`)
  - API 실패 시 **로깅 후 스킵** — 한 건이 실패해도 나머지는 계속 간다
  - 이미 요약된 뉴스는 기본 스킵 — 같은 기사에 돈과 시간을 두 번 쓰지 않는다
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .ai import AiCallError
from .storage import Storage

logger = logging.getLogger(__name__)

# 기사 본문이 길면 토큰만 쓰고 요약 품질은 나아지지 않는다. 앞부분만 보낸다.
MAX_BODY_CHARS = 4000

SUMMARY_SCHEMA = {
    "type": "OBJECT",
    "properties": {"summary": {"type": "STRING"}},
    "required": ["summary"],
}

SENTIMENT_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "sentiment": {"type": "STRING"},
        "score": {"type": "NUMBER"},
        "reason": {"type": "STRING"},
    },
    "required": ["sentiment", "score", "reason"],
}

VALID_SENTIMENTS = {"positive", "negative", "neutral"}


@dataclass
class SummaryStats:
    total: int = 0
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0


def _summary_prompt(title: str, body: str, max_chars: int) -> str:
    return (
        "당신은 뉴스 편집자입니다. 아래 기사를 한국어로 요약하세요.\n\n"
        f"[제목]\n{title}\n\n"
        f"[본문]\n{body[:MAX_BODY_CHARS]}\n\n"
        "[요청]\n"
        f"- {max_chars}자 이내의 한국어 요약문 한 문단.\n"
        "- 기사에 없는 사실을 덧붙이지 않습니다.\n"
        "- 누가·무엇을·왜가 드러나게 씁니다.\n"
        "- 문장은 '~다'로 끝냅니다.\n\n"
        '[출력 형식]\n{"summary": "요약문"}'
    )


def summarize(
    storage: Storage,
    client,
    *,
    article_id: int | None = None,
    only_unsummarized: bool = True,
    limit: int | None = None,
    max_chars: int = 200,
    force: bool = False,
) -> SummaryStats:
    """조건에 맞는 기사를 요약해 저장한다."""
    status = None if (force or article_id is not None) else ("unsummarized" if only_unsummarized else None)
    rows = storage.select_articles(article_id=article_id, status=status, limit=limit)

    stats = SummaryStats(total=len(rows))
    logger.info("요약 대상: %d건", stats.total)
    if not rows:
        logger.info("요약할 기사가 없습니다.")
        return stats

    for index, row in enumerate(rows, start=1):
        if row["summary"] and not force:
            stats.skipped += 1
            logger.info("[%d/%d] ID=%s 이미 요약됨 — 건너뜁니다", index, stats.total, row["id"])
            continue
        try:
            data = client.complete_json(
                _summary_prompt(row["title"], row["body"], max_chars), SUMMARY_SCHEMA
            )
        except AiCallError as exc:
            # 명세: API 실패 시 로깅 후 스킵. 한 건 때문에 전체를 멈추지 않는다.
            stats.failed += 1
            logger.error("[%d/%d] ID=%s 요약 실패 — %s", index, stats.total, row["id"], exc)
            continue

        summary = str(data.get("summary") or "").strip()
        if not summary:
            stats.failed += 1
            logger.error("[%d/%d] ID=%s 요약이 비어 있습니다", index, stats.total, row["id"])
            continue

        storage.save_summary(row["id"], summary)
        stats.succeeded += 1
        logger.info(
            "[%d/%d] ID=%s 요약 완료 (%d자 → %d자)",
            index,
            stats.total,
            row["id"],
            row["body_chars"],
            len(summary),
        )

    logger.info(
        "요약 완료: %d건 성공, %d건 실패, %d건 스킵", stats.succeeded, stats.failed, stats.skipped
    )
    return stats


def _sentiment_prompt(title: str, body: str) -> str:
    return (
        "아래 뉴스 기사가 다루는 사안의 논조를 판단하세요.\n\n"
        f"[제목]\n{title}\n\n"
        f"[본문]\n{body[:2000]}\n\n"
        "[요청]\n"
        "- sentiment: positive, negative, neutral 중 하나.\n"
        "- score: -1.0(매우 부정) ~ 1.0(매우 긍정) 사이의 숫자.\n"
        "- reason: 그렇게 본 근거를 한국어 한 문장으로.\n"
        "- 사건의 심각성이 아니라 **기사가 전하는 사안의 방향**을 봅니다.\n\n"
        '[출력 형식]\n{"sentiment": "neutral", "score": 0.0, "reason": "근거"}'
    )


def analyze_sentiment(
    storage: Storage, client, *, limit: int | None = None, force: bool = False
) -> SummaryStats:
    """보너스 — 기사의 감성을 분석해 저장한다."""
    rows = storage.select_articles(limit=limit)
    rows = [row for row in rows if force or not row["sentiment"]]

    stats = SummaryStats(total=len(rows))
    logger.info("감성 분석 대상: %d건", stats.total)

    for index, row in enumerate(rows, start=1):
        try:
            data = client.complete_json(_sentiment_prompt(row["title"], row["body"]), SENTIMENT_SCHEMA)
        except AiCallError as exc:
            stats.failed += 1
            logger.error("[%d/%d] ID=%s 감성 분석 실패 — %s", index, stats.total, row["id"], exc)
            continue

        sentiment = str(data.get("sentiment") or "").strip().lower()
        if sentiment not in VALID_SENTIMENTS:
            # 모델이 '긍정' 처럼 한국어로 돌려주는 경우를 받아 준다.
            sentiment = {"긍정": "positive", "부정": "negative", "중립": "neutral"}.get(
                sentiment, ""
            )
        if not sentiment:
            stats.failed += 1
            logger.error("[%d/%d] ID=%s 감성 값을 읽지 못했습니다", index, stats.total, row["id"])
            continue

        try:
            score = max(-1.0, min(1.0, float(data.get("score", 0.0))))
        except (TypeError, ValueError):
            score = 0.0

        storage.save_sentiment(row["id"], sentiment, score)
        stats.succeeded += 1
        logger.info("[%d/%d] ID=%s → %s (%.2f)", index, stats.total, row["id"], sentiment, score)

    logger.info("감성 분석 완료: %d건 성공, %d건 실패", stats.succeeded, stats.failed)
    return stats
