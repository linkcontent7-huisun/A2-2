"""데이터 내보내기.

명세는 CSV / JSONL / Excel 중 최소 2개를 요구한다. 세 가지를 모두 지원한다.

pandas 를 쓰지 않는다. 표준 라이브러리의 `csv`·`json` 과 `openpyxl` 만으로 충분하고,
의존성이 줄면 설치 실패로 막히는 일도 줄어든다.
(실제로 이 프로젝트를 만든 환경에서는 Python 3.14 의 `ctypes` 가 깨져 pandas 를 아예 못 불렀다.)
"""

from __future__ import annotations

import csv
import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# 내보낼 열과 순서. 세 형식이 같은 열을 갖게 한 곳에서 정한다.
COLUMNS = (
    "id",
    "published_at",
    "category",
    "source",
    "method",
    "title",
    "summary",
    "sentiment",
    "sentiment_score",
    "body_chars",
    "summary_chars",
    "article_url",
)

SUPPORTED_FORMATS = ("csv", "jsonl", "xlsx")


class ExportError(Exception):
    """내보내기가 불가능할 때."""


def _to_dict(row) -> dict:
    return {column: row[column] for column in COLUMNS}


def export(rows, output_dir: Path, fmt: str, *, filename: str = "articles") -> Path:
    """행 목록을 지정한 형식으로 저장한다."""
    fmt = fmt.lower()
    if fmt not in SUPPORTED_FORMATS:
        raise ExportError(f"지원하지 않는 형식입니다: {fmt} ({', '.join(SUPPORTED_FORMATS)})")
    if not rows:
        raise ExportError("내보낼 기사가 없습니다. 조건을 확인하세요.")

    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{filename}.{fmt}"
    records = [_to_dict(row) for row in rows]

    if fmt == "csv":
        # utf-8-sig 로 쓰는 이유: 엑셀이 BOM 없는 UTF-8 CSV 를 열면 한글이 깨진다.
        with path.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(COLUMNS))
            writer.writeheader()
            writer.writerows(records)

    elif fmt == "jsonl":
        with path.open("w", encoding="utf-8") as file:
            for record in records:
                file.write(json.dumps(record, ensure_ascii=False) + "\n")

    else:  # xlsx
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Font, PatternFill
            from openpyxl.utils import get_column_letter
        except ImportError:
            raise ExportError(
                "엑셀 내보내기에는 openpyxl 이 필요합니다. pip install openpyxl 후 다시 시도하세요."
            ) from None

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "articles"
        sheet.append(list(COLUMNS))

        header_fill = PatternFill("solid", fgColor="1E3A8A")
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center")

        for record in records:
            sheet.append([record[column] for column in COLUMNS])

        # 열 너비를 내용에 맞춘다. 기본값이면 제목이 전부 잘려 보인다.
        widths = {"title": 60, "summary": 70, "article_url": 50}
        for index, column in enumerate(COLUMNS, start=1):
            sheet.column_dimensions[get_column_letter(index)].width = widths.get(column, 14)
        sheet.freeze_panes = "A2"  # 스크롤해도 머리글이 보이게

        workbook.save(path)

    logger.info("내보내기 완료: %s (%d건)", path, len(records))
    return path
