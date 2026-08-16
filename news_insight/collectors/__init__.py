"""뉴스 수집기.

명세가 두 가지 방법을 모두 구현하라고 요구한다.

| | `rss` | `crawl` |
| --- | --- | --- |
| 무엇을 주나 | 제목·링크·짧은 요약 | **본문 전체** |
| 요청 수 | 피드 1회 | 목록 1회 + 기사 N회 |
| 잘 깨지나 | 형식이 표준이라 잘 안 깨진다 | 사이트 개편에 바로 깨진다 |
| 서버 부담 | 작다 | 크다 — 요청 사이에 반드시 쉰다 |

두 수집기는 같은 모양의 dict 를 돌려준다. 그래야 `fetch` 명령이
어느 쪽으로 모았는지 신경 쓰지 않고 raw 저장소에 그대로 넣을 수 있다.
"""

from . import crawler, rss
from .http import FetchError, HttpClient

__all__ = ["crawler", "rss", "HttpClient", "FetchError"]
