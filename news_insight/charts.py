"""matplotlib 시각화.

명세가 최소 2종을 요구한다 — 카테고리별 뉴스 수, 일자별 수집 추이.
보너스인 감성 분포까지 세 종을 낸다.
"""

from __future__ import annotations

import logging
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # 화면 없는 환경에서 창을 띄우려다 죽는 것을 막는다

import matplotlib.font_manager as fm  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

logger = logging.getLogger(__name__)

# 한글이 깨지면 차트가 증빙 자료로 쓸모없어진다. OS 별 흔한 폰트를 앞에서부터 찾는다.
KOREAN_FONTS = ("Malgun Gothic", "AppleGothic", "NanumGothic", "Noto Sans CJK KR", "Noto Sans KR")

BAR_COLOR = "#1E3A8A"  # VisitHolyKorea 브랜드 메인 컬러 (A2-1 에서 확정)
LINE_COLOR = "#1E3A8A"
SENTIMENT_COLORS = {"positive": "#2E7D32", "neutral": "#8A8A8A", "negative": "#C62828"}


def apply_korean_font() -> str | None:
    """설치된 한글 폰트를 골라 matplotlib 기본값으로 설정한다."""
    installed = {font.name for font in fm.fontManager.ttflist}
    for name in KOREAN_FONTS:
        if name in installed:
            plt.rcParams["font.family"] = name
            plt.rcParams["axes.unicode_minus"] = False  # 마이너스 기호 깨짐 방지
            return name
    logger.warning(
        "한글 폰트를 찾지 못했습니다. 차트의 한글이 네모로 나올 수 있습니다: %s",
        ", ".join(KOREAN_FONTS),
    )
    return None


def _save(figure, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(figure)
    logger.info("차트 저장: %s", path)
    return path


def category_bar_chart(counts: dict[str, int], output_path: Path) -> Path | None:
    """카테고리별 뉴스 수 (가로 막대)."""
    if not counts:
        logger.warning("카테고리 데이터가 없어 차트를 만들지 않습니다.")
        return None
    apply_korean_font()

    labels = list(counts.keys())
    values = list(counts.values())

    figure, axes = plt.subplots(figsize=(9, max(3.0, 0.6 * len(labels) + 1.5)))
    bars = axes.barh(labels, values, color=BAR_COLOR)
    axes.invert_yaxis()  # 많은 것이 위로 오게
    axes.set_xlabel("기사 수 (건)")
    axes.set_title("카테고리별 뉴스 수", fontsize=15, fontweight="bold", pad=14)
    axes.spines[["top", "right"]].set_visible(False)

    # 막대 끝에 숫자를 적는다. 축 눈금만 보고 값을 읽게 하면 불친절하다.
    for bar, value in zip(bars, values):
        axes.text(
            bar.get_width() + max(values) * 0.01,
            bar.get_y() + bar.get_height() / 2,
            str(value),
            va="center",
            fontsize=10,
        )
    axes.set_xlim(0, max(values) * 1.12)
    return _save(figure, output_path)


def daily_trend_chart(counts: dict[str, int], output_path: Path, last_days: int = 30) -> Path | None:
    """일자별 수집 추이 (꺾은선).

    최근 `last_days` 일만 그린다. 뉴스 검색 결과에는 몇 년 전 기사가 섞여 들어오는데,
    그대로 그리면 가로축이 2016년부터 늘어져 정작 보고 싶은 최근 흐름이 한쪽에 뭉친다.
    잘라 낸 사실은 로그와 차트 제목에 남긴다 — 조용히 자르면 전체를 본 것으로 오해한다.
    """
    if not counts:
        logger.warning("일자 데이터가 없어 차트를 만들지 않습니다.")
        return None
    apply_korean_font()

    from datetime import date, timedelta

    all_dates = sorted(counts)
    try:
        latest = date.fromisoformat(all_dates[-1])
        cutoff = (latest - timedelta(days=last_days - 1)).isoformat()
    except ValueError:
        cutoff = all_dates[0]

    kept = {day: counts[day] for day in all_dates if day >= cutoff}
    dropped = len(all_dates) - len(kept)
    if dropped:
        logger.info(
            "일자별 차트: 최근 %d일(%s~) 밖의 %d개 날짜를 제외했습니다.",
            last_days,
            cutoff,
            dropped,
        )
    if not kept:  # 모든 날짜가 잘려 나가는 일은 없어야 하지만, 빈 차트를 그리지는 않는다
        kept = counts

    dates = list(kept.keys())
    values = list(kept.values())

    figure, axes = plt.subplots(figsize=(10, 4.5))
    axes.plot(dates, values, marker="o", color=LINE_COLOR, linewidth=2, markersize=5)
    axes.fill_between(dates, values, color=LINE_COLOR, alpha=0.12)
    axes.set_ylabel("기사 수 (건)")
    title = "일자별 뉴스 수집 추이"
    if dropped:
        title += f" (최근 {last_days}일 · 이전 {dropped}개 날짜 제외)"
    axes.set_title(title, fontsize=15, fontweight="bold", pad=14)
    axes.grid(axis="y", alpha=0.3)
    axes.spines[["top", "right"]].set_visible(False)

    # 날짜가 많으면 눈금이 겹쳐 읽을 수 없다. 최대 12개만 남긴다.
    step = max(1, len(dates) // 12)
    axes.set_xticks(range(0, len(dates), step))
    axes.set_xticklabels(dates[::step], rotation=45, ha="right", fontsize=9)
    axes.set_ylim(0, max(values) * 1.2)
    return _save(figure, output_path)


def sentiment_pie_chart(counts: dict[str, int], output_path: Path) -> Path | None:
    """보너스 — 감성 분포 (원 그래프)."""
    if not counts:
        logger.info("감성 데이터가 없어 차트를 건너뜁니다 (sentiment 명령을 먼저 실행하세요).")
        return None
    apply_korean_font()

    labels_ko = {"positive": "긍정", "neutral": "중립", "negative": "부정"}
    labels = [labels_ko.get(key, key) for key in counts]
    values = list(counts.values())
    colors = [SENTIMENT_COLORS.get(key, "#999999") for key in counts]

    figure, axes = plt.subplots(figsize=(7, 5.5))
    wedges, _texts = axes.pie(
        values,
        colors=colors,
        startangle=90,
        wedgeprops={"edgecolor": "white", "linewidth": 2},
    )
    # 조각 이름은 범례로 뺀다. 조각 바깥에 직접 쓰면 글자가 그림 밖으로 밀려 잘린다.
    total = sum(values)
    for wedge, label, value in zip(wedges, labels, values):
        angle = (wedge.theta2 + wedge.theta1) / 2
        from math import cos, radians, sin

        axes.text(
            0.6 * cos(radians(angle)),
            0.6 * sin(radians(angle)),
            f"{value / total * 100:.1f}%\n({value}건)",
            ha="center",
            va="center",
            color="white",
            fontsize=11,
            fontweight="bold",
        )
    axes.legend(
        wedges,
        [f"{label} {value}건" for label, value in zip(labels, values)],
        loc="center left",
        bbox_to_anchor=(1.0, 0.5),
        frameon=False,
        fontsize=11,
    )
    axes.set_title("뉴스 감성 분포", fontsize=15, fontweight="bold", pad=14)
    return _save(figure, output_path)


def build_all(storage, output_dir: Path) -> list[Path]:
    """리포트에 쓸 차트를 모두 만든다. 데이터가 없는 차트는 건너뛴다."""
    made = []
    for path in (
        category_bar_chart(storage.count_by_category(), output_dir / "chart_category.png"),
        daily_trend_chart(storage.count_by_date(), output_dir / "chart_daily.png"),
        sentiment_pie_chart(storage.count_by_sentiment(), output_dir / "chart_sentiment.png"),
    ):
        if path:
            made.append(path)
    return made
