"""raw → clean 정제.

정제가 하는 일은 "버릴 것을 버리고, 남길 것의 모양을 통일하는" 것이다.
raw 는 손대지 않으므로, 규칙이 틀렸다는 걸 나중에 알아도 다시 수집할 필요가 없다.
`clean` 테이블을 비우고 이 단계만 다시 돌리면 된다.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime

from .storage import Storage, url_hash

logger = logging.getLogger(__name__)

# 본문에 흔히 섞이는 군더더기. 요약 품질을 떨어뜨려서 뺀다.
NOISE_PATTERNS = (
    re.compile(r"(무단전재|재배포)[^.]{0,20}(금지|금합니다)"),
    re.compile(r"^\s*\[[^\]]{1,20}\]\s*"),  # 앞머리의 [속보] [단독] 같은 말머리
    re.compile(r"\S+@\S+\.\S+"),  # 기자 이메일
    re.compile(r"저작권자\s*[ⓒ©].{0,40}"),
)

DATE_PATTERNS = (
    "%Y-%m-%d",
    "%Y.%m.%d",
    "%Y/%m/%d",
    "%Y년 %m월 %d일",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
)


@dataclass
class CleanStats:
    """정제 결과 집계. 리포트의 품질 지표로 그대로 쓴다."""

    total: int = 0
    inserted: int = 0
    updated: int = 0
    skipped: int = 0
    dropped: int = 0
    drop_reasons: dict[str, int] = field(default_factory=dict)

    def drop(self, reason: str) -> None:
        self.dropped += 1
        self.drop_reasons[reason] = self.drop_reasons.get(reason, 0) + 1


def normalize_text(text: str) -> str:
    """텍스트 정규화.

    - 유니코드 정규화(NFKC): 전각 문자와 반각 문자가 섞여 오는 걸 한쪽으로 모은다.
    - 제로폭 문자 제거: 눈에 안 보이면서 중복 판정과 글자 수를 어긋나게 한다.
    - 공백 정리: 줄바꿈·탭·연속 공백을 한 칸으로.
    """
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("​", "").replace("﻿", "").replace("\xa0", " ")
    for pattern in NOISE_PATTERNS:
        text = pattern.sub(" ", text)
    return " ".join(text.split())


def normalize_date(value: object) -> str | None:
    """날짜 형식을 YYYY-MM-DD 하나로 통일한다.

    수집원마다 형식이 다르다. 통일해 두지 않으면 기간 필터와 일자별 차트가
    조용히 틀린 결과를 낸다 — 오류가 아니라 '빈 결과'로 나와서 알아채기 어렵다.
    """
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    for pattern in DATE_PATTERNS:
        try:
            return datetime.strptime(text[: len(datetime.now().strftime(pattern))], pattern).date().isoformat()
        except ValueError:
            continue
    # ISO 형식에 시간대가 붙은 경우 (2026-08-12T09:07:00Z)
    match = re.match(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", text)
    if match:
        year, month, day = (int(part) for part in match.groups())
        try:
            return datetime(year, month, day).date().isoformat()
        except ValueError:
            pass
    logger.warning("날짜를 읽지 못했습니다: %r", text[:30])
    return None


def clean_all(storage: Storage, *, policy: str, min_body_chars: int, limit: int | None = None) -> CleanStats:
    """아직 정제하지 않은 raw 를 모두 clean 으로 옮긴다."""
    rows = storage.fetch_raw(only_uncleaned=True, limit=limit)
    stats = CleanStats(total=len(rows))
    logger.info("정제 대상: %d건 (중복 정책=%s)", stats.total, policy)

    for row in rows:
        # 버렸든 넣었든, 이 raw 는 정제 단계를 거쳤다고 표시한다.
        # 그래야 clean 을 다시 돌릴 때 같은 행을 되풀이해 보지 않는다.
        storage.mark_raw_processed(row["id"])
        payload = json.loads(row["payload"])

        title = normalize_text(payload.get("title", ""))
        body = normalize_text(payload.get("body", ""))
        article_url = (row["article_url"] or "").strip()

        # -- 필수 필드 검증 -------------------------------------------------
        if not title:
            stats.drop("제목 없음")
            logger.warning("제목이 없어 버립니다: raw_id=%s", row["id"])
            continue
        if not article_url:
            stats.drop("링크 없음")
            continue
        if len(body) < min_body_chars:
            # 본문이 너무 짧으면 요약해도 원문보다 나을 게 없고, 분석 재료로도 못 쓴다.
            stats.drop(f"본문 {min_body_chars}자 미만")
            logger.warning("본문이 %d자뿐이라 버립니다: %s", len(body), title[:30])
            continue

        record = {
            "raw_id": row["id"],
            "url_hash": url_hash(article_url),
            "title": title,
            "article_url": article_url,
            "source": row["source"],
            "method": row["method"],
            "category": row["category"],
            "published_at": normalize_date(payload.get("published_at")),
            "body": body,
        }

        result = storage.upsert_clean(record, policy)
        if result == "inserted":
            stats.inserted += 1
        elif result == "updated":
            stats.updated += 1
        else:
            stats.skipped += 1

    logger.info(
        "정제 완료: 신규 %d건, 갱신 %d건, 중복 스킵 %d건, 버림 %d건",
        stats.inserted,
        stats.updated,
        stats.skipped,
        stats.dropped,
    )
    for reason, count in sorted(stats.drop_reasons.items(), key=lambda item: -item[1]):
        logger.info("  버린 사유 — %s: %d건", reason, count)
    return stats
