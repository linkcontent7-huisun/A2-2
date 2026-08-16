"""로깅 설정.

명세가 INFO / WARNING / ERROR 를 `logging` 모듈로 기록하라고 요구한다.
화면에는 사람이 읽기 좋은 짧은 형태로, 파일에는 시각과 모듈까지 남긴다.
나중에 "어제 수집이 왜 실패했지"를 되짚을 수 있어야 하기 때문이다.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

LOG_FILE_FORMAT = "%(asctime)s [%(levelname)-7s] %(name)s: %(message)s"
LOG_CONSOLE_FORMAT = "[%(levelname)s] %(message)s"


def setup_logging(level: str = "INFO", log_dir: Path | None = None) -> logging.Logger:
    """루트 로거를 설정하고 이 프로그램의 로거를 돌려준다."""
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)

    # 같은 프로세스에서 두 번 부르면 핸들러가 겹쳐 로그가 두 줄씩 찍힌다.
    for handler in list(root.handlers):
        root.removeHandler(handler)

    console = logging.StreamHandler(stream=sys.stdout)
    console.setLevel(getattr(logging, level, logging.INFO))
    console.setFormatter(logging.Formatter(LOG_CONSOLE_FORMAT))
    root.addHandler(console)

    if log_dir:
        log_dir.mkdir(parents=True, exist_ok=True)
        # 파일에는 항상 DEBUG 까지 남긴다. 화면 레벨을 올려도 기록은 잃지 않는다.
        file_handler = logging.FileHandler(log_dir / "news_insight.log", encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(logging.Formatter(LOG_FILE_FORMAT))
        root.addHandler(file_handler)

    # 외부 라이브러리가 남기는 연결 로그까지 섞이면 우리 로그가 묻힌다.
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("matplotlib").setLevel(logging.WARNING)

    return logging.getLogger("news_insight")
