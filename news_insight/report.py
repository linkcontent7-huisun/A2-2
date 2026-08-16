"""리포트 생성.

명세가 요구하는 것: 품질 지표 2개 이상, TOP N 집계 1개 이상, AI 인사이트 결과.
콘솔 출력과 파일 저장(TXT/MD)을 모두 지원한다.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime
from pathlib import Path

from .storage import Storage

logger = logging.getLogger(__name__)

# 키워드 집계에서 뺄 말. 뉴스에 항상 나오지만 주제를 구분해 주지 못한다.
STOPWORDS = {
    "기자", "뉴스", "오늘", "지난", "이번", "관련", "위해", "대한", "통해", "따르면",
    "밝혔다", "말했다", "있다", "했다", "된다", "대해", "가장", "다시", "모두", "함께",
    "그리고", "하지만", "이날", "지역", "사업", "추진", "계획", "발표", "제공", "진행",
}


def _top_keywords(rows, limit: int = 10) -> list[tuple[str, int]]:
    """제목에서 자주 나온 낱말을 센다.

    형태소 분석기를 쓰지 않는 이유는 설치 부담 때문이다(konlpy 는 자바를 요구한다).
    두 글자 이상 한글 낱말만 세는 단순한 방식이라 정확하진 않지만,
    **AI 가 뽑은 키워드와 비교하는 대조군**으로는 충분하다.
    """
    counter: Counter[str] = Counter()
    for row in rows:
        for word in str(row["title"]).replace("·", " ").split():
            word = "".join(char for char in word if "가" <= char <= "힣")
            if len(word) >= 2 and word not in STOPWORDS:
                counter[word] += 1
    return counter.most_common(limit)


def build_report(storage: Storage, *, chart_paths: list[Path] | None = None) -> str:
    """마크다운 리포트 본문을 만든다."""
    metrics = storage.quality_metrics()
    rows = storage.select_articles()
    analysis = storage.latest_analysis()
    chart_paths = chart_paths or []

    lines: list[str] = []
    add = lines.append

    add("# 뉴스 트렌드 분석 리포트")
    add("")
    add(f"- 생성 시각: {datetime.now().isoformat(timespec='seconds')}")
    add(f"- 대상 기사: {metrics['clean_total']}건")
    add("")

    # -- 품질 지표 (명세: 2개 이상) -----------------------------------------
    add("## 1. 파이프라인 품질 지표")
    add("")
    add("| 지표 | 값 | 뜻 |")
    add("| --- | ---: | --- |")
    add(f"| 수집(raw) | {metrics['raw_total']}건 | 받아 온 그대로 쌓인 원본 |")
    add(f"| 정제(clean) | {metrics['clean_total']}건 | 검증을 통과해 분석에 쓰는 기사 |")
    add(f"| 정제 통과율 | {metrics['clean_rate']:.1f}% | 낮으면 수집원이나 정제 규칙을 봐야 한다 |")
    add(f"| 버려진 건수 | {metrics['dropped']}건 | 중복이거나 필수 필드가 없던 것 |")
    add(f"| 요약 완료율 | {metrics['summary_rate']:.1f}% | {metrics['summarized']}/{metrics['clean_total']}건 |")
    add(f"| 발행일 결측 | {metrics['missing_date']}건 | 일자별 차트에서 빠지는 기사 |")
    add(f"| 평균 본문 길이 | {metrics['avg_body_chars']:.0f}자 | 너무 짧으면 요약 품질이 떨어진다 |")
    add(f"| 평균 요약 길이 | {metrics['avg_summary_chars']:.0f}자 | |")
    add("")

    # -- TOP N 집계 (명세: 1개 이상) ----------------------------------------
    add("## 2. TOP N 집계")
    add("")
    add("### 카테고리별 기사 수")
    add("")
    categories = storage.count_by_category()
    if categories:
        add("| 순위 | 카테고리 | 건수 |")
        add("| ---: | --- | ---: |")
        for rank, (name, count) in enumerate(categories.items(), start=1):
            add(f"| {rank} | {name} | {count} |")
    else:
        add("(데이터 없음)")
    add("")

    add("### 수집원별 기사 수")
    add("")
    top_sources = storage.top_sources()
    if top_sources:
        add("| 순위 | 수집원 | 건수 |")
        add("| ---: | --- | ---: |")
        for rank, (name, count) in enumerate(top_sources, start=1):
            add(f"| {rank} | {name} | {count} |")
    else:
        add("(데이터 없음)")
    add("")

    add("### 제목 빈출 낱말 TOP 10")
    add("")
    keywords = _top_keywords(rows)
    if keywords:
        add("| 순위 | 낱말 | 횟수 |")
        add("| ---: | --- | ---: |")
        for rank, (word, count) in enumerate(keywords, start=1):
            add(f"| {rank} | {word} | {count} |")
        add("")
        add("> 단순 빈도 집계다. 아래 AI 키워드와 견주어 보면 차이가 드러난다.")
    else:
        add("(데이터 없음)")
    add("")

    # -- AI 인사이트 ---------------------------------------------------------
    add("## 3. AI 인사이트 분석")
    add("")
    if analysis:
        scope = []
        if analysis["date_from"] or analysis["date_to"]:
            scope.append(f"{analysis['date_from'] or '처음'} ~ {analysis['date_to'] or '현재'}")
        if analysis["category"]:
            scope.append(f"카테고리 {analysis['category']}")
        add(f"- 분석 시각: {analysis['created_at']}")
        add(f"- 분석 범위: {', '.join(scope) or '전체 기간'} · {analysis['article_count']}건")
        add(f"- 사용 모델: `{analysis['model'] or '-'}`")
        add("")
        add("### 주요 트렌드")
        add("")
        for item in analysis["trends"]:
            add(f"- {item}")
        add("")
        add("### 핵심 키워드")
        add("")
        add(", ".join(f"`{item}`" for item in analysis["keywords"]))
        add("")
        add("### 공통점 / 차이점")
        add("")
        add(analysis["commonalities"] or "-")
        add("")
        add("### 시사점")
        add("")
        add(analysis["implications"] or "-")
    else:
        add("아직 분석 결과가 없습니다. `python main.py analyze` 를 먼저 실행하세요.")
    add("")

    # -- 차트 ----------------------------------------------------------------
    if chart_paths:
        add("## 4. 시각화")
        add("")
        titles = {
            "chart_category.png": "카테고리별 뉴스 수",
            "chart_daily.png": "일자별 수집 추이",
            "chart_sentiment.png": "감성 분포 (보너스)",
        }
        for path in chart_paths:
            add(f"### {titles.get(path.name, path.stem)}")
            add("")
            add(f"![{path.stem}]({path.name})")
            add("")

    # -- 최근 기사 -----------------------------------------------------------
    add("## 5. 최근 기사 10건")
    add("")
    if rows:
        add("| ID | 발행일 | 카테고리 | 제목 |")
        add("| ---: | --- | --- | --- |")
        for row in rows[:10]:
            title = str(row["title"]).replace("|", "\\|")[:60]
            add(f"| {row['id']} | {row['published_at'] or '-'} | {row['category']} | [{title}]({row['article_url']}) |")
    else:
        add("(데이터 없음)")
    add("")

    return "\n".join(lines)


def to_plain_text(markdown: str) -> str:
    """마크다운을 콘솔·TXT 용 평문으로 바꾼다.

    표 기호와 링크 문법을 그대로 두면 터미널에서 읽기 어렵다.
    """
    import re

    lines = []
    for line in markdown.splitlines():
        if re.match(r"^\|[\s\-:|]+\|$", line):  # 표 구분선
            continue
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "[차트 이미지]", line)
        line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)
        line = line.replace("`", "")
        if line.startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            text = line.lstrip("# ").strip()
            lines.append("")
            lines.append(text if level > 1 else text.upper())
            lines.append(("=" if level == 1 else "-") * max(len(text), 4))
            continue
        if line.startswith("|"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            lines.append("  " + "  ".join(cells))
            continue
        lines.append(line)
    return "\n".join(lines)


def save_report(content: str, output_dir: Path, fmt: str = "md") -> Path:
    """리포트를 파일로 저장한다."""
    output_dir.mkdir(parents=True, exist_ok=True)
    if fmt == "txt":
        path = output_dir / "report.txt"
        path.write_text(to_plain_text(content), encoding="utf-8")
    else:
        path = output_dir / "report.md"
        path.write_text(content, encoding="utf-8")
    logger.info("리포트 저장: %s", path)
    return path
