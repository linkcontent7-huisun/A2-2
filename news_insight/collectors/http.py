"""HTTP 요청 공통 처리.

수집기 두 개가 같은 규칙으로 요청하게 한다.

- **타임아웃을 반드시 건다.** 응답 없는 서버에 매달리면 수집 전체가 멈춘다.
- **요청 사이에 쉰다.** 명세의 제약이자 상대 서버에 대한 예의다.
- **일시적 오류만 재시도한다.** 404 는 다시 불러도 404 다.
"""

from __future__ import annotations

import logging
import time

import requests

logger = logging.getLogger(__name__)

# 다시 시도할 만한 상태 코드. 5xx 와 429 는 잠시 뒤면 될 수 있다.
RETRY_STATUSES = {429, 500, 502, 503, 504}
RETRY_ATTEMPTS = 2
RETRY_BACKOFF_SEC = 2.0


class FetchError(Exception):
    """요청이 최종적으로 실패했을 때. 로그에 그대로 남길 문장을 담는다."""


def _ascii_safe(value: str) -> str:
    """HTTP 헤더에 넣을 수 있는 문자만 남긴다.

    HTTP 헤더는 latin-1 로만 보낼 수 있다. config.json 의 user_agent 에
    한글을 적으면 요청을 보내는 순간 UnicodeEncodeError 로 죽는다.
    설정 파일에 한글을 적는 건 자연스러운 실수라, 죽는 대신 걷어 내고 알려 준다.
    """
    try:
        value.encode("latin-1")
        return value
    except UnicodeEncodeError:
        cleaned = " ".join(value.encode("latin-1", "ignore").decode("latin-1").split())
        logger.warning(
            "User-Agent 에 latin-1 로 보낼 수 없는 문자가 있어 걷어 냈습니다: %r → %r",
            value,
            cleaned,
        )
        return cleaned or "NewsInsightBot/1.0"


class HttpClient:
    """수집기가 공유하는 HTTP 클라이언트."""

    def __init__(self, *, user_agent: str, timeout_sec: int = 20, delay_sec: float = 1.0) -> None:
        self.timeout_sec = timeout_sec
        self.delay_sec = delay_sec
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": _ascii_safe(user_agent)})
        self._last_request_at = 0.0

    def _wait_turn(self) -> None:
        """직전 요청으로부터 delay_sec 만큼은 지나게 한다."""
        elapsed = time.monotonic() - self._last_request_at
        if self._last_request_at and elapsed < self.delay_sec:
            time.sleep(self.delay_sec - elapsed)

    def get(self, url: str, *, params: dict | None = None) -> str:
        """본문을 문자열로 돌려준다. 실패하면 FetchError."""
        last_error = ""
        for attempt in range(RETRY_ATTEMPTS + 1):
            self._wait_turn()
            try:
                response = self._session.get(url, params=params, timeout=self.timeout_sec)
            except requests.Timeout:
                last_error = f"응답 시간 초과({self.timeout_sec}초): {url}"
                logger.warning(last_error)
            except requests.RequestException as exc:
                last_error = f"네트워크 오류: {exc}"
                logger.warning("%s (%s)", last_error, url)
            else:
                self._last_request_at = time.monotonic()
                if response.status_code == 200:
                    # 한국 사이트는 헤더에 인코딩을 안 주거나 틀리게 주는 곳이 많다.
                    # 그대로 두면 본문이 통째로 깨진다.
                    if not response.encoding or response.encoding.lower() == "iso-8859-1":
                        response.encoding = response.apparent_encoding or "utf-8"
                    return response.text
                last_error = f"HTTP {response.status_code}: {url}"
                if response.status_code not in RETRY_STATUSES:
                    logger.warning("%s (재시도하지 않음)", last_error)
                    raise FetchError(last_error)
                logger.warning(last_error)

            self._last_request_at = time.monotonic()
            if attempt < RETRY_ATTEMPTS:
                time.sleep(RETRY_BACKOFF_SEC * (attempt + 1))

        raise FetchError(last_error or f"요청 실패: {url}")

    def close(self) -> None:
        self._session.close()
