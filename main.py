#!/usr/bin/env python3
"""뉴스 트렌드 분석 CLI (코디세이 A2-2 / Project B).

    python main.py fetch --limit 20
    python main.py clean
    python main.py summarize --unsummarized --limit 10
    python main.py analyze --date-from 2026-08-01 --category 성지순례
    python main.py report --format md
    python main.py export --format xlsx --status summarized

각 서브커맨드는 앞 단계의 결과를 저장소에서 읽는다. 그래서 따로따로,
원하는 순서로, 여러 번 돌려도 된다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from news_insight import charts, cleaner, exporter, report
from news_insight.ai import AiCallError, AiKeyMissingError, build_client
from news_insight.analyzer import AnalysisError, analyze, format_result
from news_insight.collectors import HttpClient, crawler, rss
from news_insight.config import Config, ConfigError, load_config
from news_insight.exporter import ExportError
from news_insight.logging_setup import setup_logging
from news_insight.storage import Storage
from news_insight.summarizer import analyze_sentiment, summarize

# 한국 Windows 콘솔 기본 인코딩은 cp949 라, 이모지나 일부 기호에서 프로그램이 죽는다.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

logger = None  # setup_logging 이 채운다


# ---------------------------------------------------------------------------
# 서브커맨드
# ---------------------------------------------------------------------------


def cmd_fetch(args, config: Config, storage: Storage) -> int:
    """뉴스를 수집해 raw 저장소에 넣는다."""
    sources = config.sources_for(method=args.method, name=args.source)
    if not sources:
        logger.error("조건에 맞는 소스가 없습니다 (method=%s, source=%s)", args.method, args.source)
        return 1

    client = HttpClient(
        user_agent=config.user_agent,
        timeout_sec=config.request_timeout_sec,
        delay_sec=config.request_delay_sec,
    )
    total_ok = 0
    total_fail = 0
    try:
        for source in sources:
            logger.info("뉴스 수집 시작: source=%s, method=%s, limit=%d", source.name, source.method, args.limit)
            if source.method == "rss":
                records = rss.collect(client, source, args.limit)
            else:
                keywords = config._raw.get("collection", {}).get("crawl_keywords") or None
                records = crawler.collect(client, source, args.limit, keywords)

            if not records:
                total_fail += 1
                logger.warning("수집 결과가 없습니다: source=%s", source.name)
                continue
            for record in records:
                storage.insert_raw(record)
            total_ok += len(records)
            logger.info("raw 저장소에 저장 완료: source=%s, %d건", source.name, len(records))
    finally:
        client.close()

    logger.info("수집 완료: %d건 성공, 실패한 소스 %d개", total_ok, total_fail)
    print(f"\n수집 {total_ok}건 → raw 저장소 (총 {storage.raw_count()}건)")
    print("다음 단계: python main.py clean")
    return 0 if total_ok else 1


def cmd_clean(args, config: Config, storage: Storage) -> int:
    """raw 를 정제해 clean 저장소로 옮긴다."""
    policy = args.dedup or config.dedup_policy
    if args.reprocess:
        # 정제 규칙을 고쳤을 때 쓴다. raw 는 그대로라 다시 수집할 필요가 없다.
        removed = storage.reset_clean()
        logger.warning("clean 저장소를 비웠습니다 (%d건). raw 전체를 다시 정제합니다.", removed)
    stats = cleaner.clean_all(
        storage, policy=policy, min_body_chars=config.min_body_chars, limit=args.limit
    )
    print(
        f"\n정제 {stats.total}건 → 신규 {stats.inserted} · 갱신 {stats.updated} · "
        f"중복 스킵 {stats.skipped} · 버림 {stats.dropped}"
    )
    if stats.drop_reasons:
        for reason, count in sorted(stats.drop_reasons.items(), key=lambda item: -item[1]):
            print(f"  버린 사유 — {reason}: {count}건")
    print("다음 단계: python main.py summarize --unsummarized")
    return 0


def cmd_summarize(args, config: Config, storage: Storage) -> int:
    """AI 로 기사를 요약한다."""
    try:
        client = build_client(config.llm_provider, config.llm_api_key, config.request_timeout_sec)
    except AiKeyMissingError as exc:
        logger.error("%s", exc)
        return 2

    stats = summarize(
        storage,
        client,
        article_id=args.id,
        only_unsummarized=not args.all,
        limit=args.limit,
        max_chars=args.max_chars,
        force=args.force,
    )
    print(f"\n요약 {stats.succeeded}건 성공 · {stats.failed}건 실패 · {stats.skipped}건 스킵")
    print("다음 단계: python main.py analyze")
    return 0 if stats.failed == 0 else 1


def cmd_sentiment(args, config: Config, storage: Storage) -> int:
    """보너스 — AI 로 기사의 감성을 분석한다."""
    try:
        client = build_client(config.llm_provider, config.llm_api_key, config.request_timeout_sec)
    except AiKeyMissingError as exc:
        logger.error("%s", exc)
        return 2

    stats = analyze_sentiment(storage, client, limit=args.limit, force=args.force)
    print(f"\n감성 분석 {stats.succeeded}건 성공 · {stats.failed}건 실패")
    return 0 if stats.failed == 0 else 1


def cmd_analyze(args, config: Config, storage: Storage) -> int:
    """기사 묶음을 AI 로 종합 분석한다."""
    try:
        client = build_client(config.llm_provider, config.llm_api_key, config.request_timeout_sec)
    except AiKeyMissingError as exc:
        logger.error("%s", exc)
        return 2

    try:
        result = analyze(
            storage,
            client,
            date_from=args.date_from,
            date_to=args.date_to,
            category=args.category,
        )
    except AnalysisError as exc:
        logger.error("%s", exc)
        return 1

    print(format_result(result))
    print("다음 단계: python main.py report")
    return 0


def cmd_report(args, config: Config, storage: Storage) -> int:
    """차트를 만들고 리포트를 낸다."""
    if storage.quality_metrics()["clean_total"] == 0:
        logger.error("정제된 기사가 없습니다. fetch·clean 을 먼저 실행하세요.")
        return 1

    chart_paths = [] if args.no_charts else charts.build_all(storage, config.output_dir)
    content = report.build_report(storage, chart_paths=chart_paths)

    if not args.quiet:
        print()
        print(report.to_plain_text(content))

    path = report.save_report(content, config.output_dir, args.format)
    print(f"\n리포트 저장: {path}")
    for chart in chart_paths:
        print(f"차트 저장: {chart}")
    return 0


def cmd_export(args, config: Config, storage: Storage) -> int:
    """기사를 파일로 내보낸다."""
    rows = storage.select_articles(
        category=args.category,
        date_from=args.date_from,
        date_to=args.date_to,
        status=args.status,
    )
    try:
        path = exporter.export(rows, config.output_dir, args.format)
    except ExportError as exc:
        logger.error("%s", exc)
        return 1
    print(f"\n내보내기 완료: {path} ({len(rows)}건)")
    return 0


def cmd_list(args, config: Config, storage: Storage) -> int:
    """보너스 — 기사 목록을 조회한다 (필터 + 페이지네이션)."""
    offset = (args.page - 1) * args.size
    filters = dict(
        category=args.category,
        date_from=args.date_from,
        date_to=args.date_to,
        keyword=args.keyword,
        status=args.status,
    )
    total = storage.count_articles(**filters)
    rows = storage.select_articles(**filters, limit=args.size, offset=offset)

    if not rows:
        print("\n조건에 맞는 기사가 없습니다.")
        return 0

    last_page = max(1, -(-total // args.size))  # 올림 나눗셈
    print(f"\n총 {total}건 · {args.page}/{last_page} 페이지")
    print("-" * 92)
    print(f"{'ID':>4}  {'발행일':<11} {'카테고리':<12} {'요약':<4} 제목")
    print("-" * 92)
    for row in rows:
        mark = "○" if row["summary"] else "-"
        title = str(row["title"])[:44]
        print(f"{row['id']:>4}  {row['published_at'] or '-':<11} {row['category']:<12} {mark:^4} {title}")
    print("-" * 92)
    if args.page < last_page:
        print(f"다음 페이지: python main.py list --page {args.page + 1}")
    return 0


def cmd_show(args, config: Config, storage: Storage) -> int:
    """보너스 — 기사 하나를 상세 조회한다."""
    rows = storage.select_articles(article_id=args.id)
    if not rows:
        logger.error("ID=%s 기사를 찾을 수 없습니다.", args.id)
        return 1

    row = rows[0]
    print()
    print("=" * 78)
    print(row["title"])
    print("=" * 78)
    print(f"ID          : {row['id']}")
    print(f"발행일      : {row['published_at'] or '-'}")
    print(f"카테고리    : {row['category']}")
    print(f"수집원      : {row['source']} ({row['method']})")
    print(f"원문        : {row['article_url']}")
    if row["sentiment"]:
        print(f"감성        : {row['sentiment']} ({row['sentiment_score']:+.2f})")
    print()
    if row["summary"]:
        print("[AI 요약]")
        print(row["summary"])
        print()
    print(f"[본문] ({row['body_chars']}자)")
    body = row["body"]
    print(body if args.full else (body[:600] + ("…" if len(body) > 600 else "")))
    if not args.full and len(body) > 600:
        print(f"\n(전체를 보려면 --full)")
    print()
    return 0


# ---------------------------------------------------------------------------
# CLI 정의
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="뉴스를 수집·정제하고 AI로 요약·분석해 리포트를 만듭니다.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "실행 순서 예시:\n"
            "  python main.py fetch --limit 20\n"
            "  python main.py clean\n"
            "  python main.py summarize --unsummarized\n"
            "  python main.py analyze\n"
            "  python main.py report\n"
            "  python main.py export --format xlsx"
        ),
    )
    parser.add_argument("--config", help="설정 파일 경로 (기본값 config.json)")
    parser.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="화면에 찍을 로그 레벨 (기본값은 config.json 의 값)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="<명령>")

    # fetch
    fetch = subparsers.add_parser("fetch", help="뉴스를 수집해 raw 저장소에 넣는다")
    fetch.add_argument("--limit", type=int, default=20, help="소스당 최대 수집 건수 (기본 20)")
    fetch.add_argument("--source", help="config.json 의 소스 이름 하나만 실행")
    fetch.add_argument("--method", choices=["rss", "crawl"], help="수집 방법으로 거르기")
    fetch.set_defaults(func=cmd_fetch)

    # clean
    clean = subparsers.add_parser("clean", help="raw 를 정제해 clean 저장소로 옮긴다")
    clean.add_argument("--limit", type=int, help="한 번에 정제할 최대 건수")
    clean.add_argument("--dedup", choices=["skip", "upsert"], help="중복 정책 (기본값은 config.json)")
    clean.add_argument(
        "--reprocess",
        action="store_true",
        help="clean 을 비우고 raw 전체를 다시 정제한다 (정제 규칙을 고쳤을 때)",
    )
    clean.set_defaults(func=cmd_clean)

    # summarize
    summarize_parser = subparsers.add_parser("summarize", help="AI 로 기사를 요약한다")
    target = summarize_parser.add_mutually_exclusive_group()
    target.add_argument("--all", action="store_true", help="요약 여부와 상관없이 전체 대상")
    target.add_argument("--id", type=int, help="기사 ID 하나만")
    target.add_argument(
        "--unsummarized", action="store_true", help="아직 요약이 없는 기사만 (기본 동작)"
    )
    summarize_parser.add_argument("--limit", type=int, help="최대 처리 건수")
    summarize_parser.add_argument("--max-chars", type=int, default=200, help="요약문 최대 글자 수")
    summarize_parser.add_argument("--force", action="store_true", help="이미 요약된 것도 다시 요약")
    summarize_parser.set_defaults(func=cmd_summarize)

    # sentiment (보너스)
    sentiment = subparsers.add_parser("sentiment", help="[보너스] AI 로 기사 감성을 분석한다")
    sentiment.add_argument("--limit", type=int, help="최대 처리 건수")
    sentiment.add_argument("--force", action="store_true", help="이미 분석된 것도 다시 분석")
    sentiment.set_defaults(func=cmd_sentiment)

    # analyze
    analyze_parser = subparsers.add_parser("analyze", help="기사 묶음을 AI 로 종합 분석한다")
    analyze_parser.add_argument("--date-from", help="시작일 (YYYY-MM-DD)")
    analyze_parser.add_argument("--date-to", help="종료일 (YYYY-MM-DD)")
    analyze_parser.add_argument("--category", help="카테고리로 거르기")
    analyze_parser.set_defaults(func=cmd_analyze)

    # report
    report_parser = subparsers.add_parser("report", help="차트를 만들고 리포트를 낸다")
    report_parser.add_argument("--format", choices=["md", "txt"], default="md", help="저장 형식")
    report_parser.add_argument("--no-charts", action="store_true", help="차트를 만들지 않는다")
    report_parser.add_argument("--quiet", action="store_true", help="콘솔 출력 없이 파일만 저장")
    report_parser.set_defaults(func=cmd_report)

    # export
    export_parser = subparsers.add_parser("export", help="기사를 파일로 내보낸다")
    export_parser.add_argument(
        "--format", choices=["csv", "jsonl", "xlsx"], default="csv", help="내보낼 형식"
    )
    export_parser.add_argument(
        "--status", choices=["summarized", "unsummarized"], help="요약 여부로 거르기"
    )
    export_parser.add_argument("--category", help="카테고리로 거르기")
    export_parser.add_argument("--date-from", help="시작일 (YYYY-MM-DD)")
    export_parser.add_argument("--date-to", help="종료일 (YYYY-MM-DD)")
    export_parser.set_defaults(func=cmd_export)

    # list (보너스)
    list_parser = subparsers.add_parser("list", help="[보너스] 기사 목록 조회")
    list_parser.add_argument("--page", type=int, default=1, help="페이지 번호 (기본 1)")
    list_parser.add_argument("--size", type=int, default=10, help="페이지당 건수 (기본 10)")
    list_parser.add_argument("--category", help="카테고리로 거르기")
    list_parser.add_argument("--keyword", help="제목·본문에서 검색")
    list_parser.add_argument("--date-from", help="시작일 (YYYY-MM-DD)")
    list_parser.add_argument("--date-to", help="종료일 (YYYY-MM-DD)")
    list_parser.add_argument("--status", choices=["summarized", "unsummarized"])
    list_parser.set_defaults(func=cmd_list)

    # show (보너스)
    show_parser = subparsers.add_parser("show", help="[보너스] 기사 상세 조회")
    show_parser.add_argument("id", type=int, help="기사 ID")
    show_parser.add_argument("--full", action="store_true", help="본문 전체 출력")
    show_parser.set_defaults(func=cmd_show)

    return parser


def main(argv: list[str] | None = None) -> int:
    global logger
    args = build_parser().parse_args(argv)

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"[ERROR] 설정 오류: {exc}")
        return 2

    logger = setup_logging(args.log_level or config.log_level, log_dir=Path(config.output_dir) / "logs")

    try:
        with Storage(config.db_path) as storage:
            return args.func(args, config, storage)
    except KeyboardInterrupt:
        logger.warning("사용자가 중단했습니다.")
        return 130
    except (AiCallError, ExportError) as exc:
        logger.error("%s", exc)
        return 1
    except Exception as exc:  # 예상 못 한 오류도 로그에 남긴다
        logger.exception("예상하지 못한 오류: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
