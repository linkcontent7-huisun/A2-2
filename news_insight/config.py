"""설정 로딩.

명세가 `config.json` 하나로 API 키·뉴스 소스·중복 정책을 관리하라고 요구한다.
다만 **API 키만은 config.json 에 적지 않는다.** config.json 은 저장소에 올라가는
파일이라, 여기에 키를 적는 순간 A2-1 에서 지킨 규칙이 무너진다.
키는 환경 변수나 `.env` 에서만 읽고, config.json 에는 "어느 환경 변수를 볼지"만 적는다.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = ROOT / "config.json"

# .env.example 을 복사만 하고 채우지 않은 자리를 "키 없음"으로 취급한다.
PLACEHOLDERS = {"", "your-api-key", "changeme", "xxx", "todo"}

DEDUP_POLICIES = {"skip", "upsert"}


class ConfigError(Exception):
    """설정 파일이 없거나 값이 어긋날 때. 사용자에게 그대로 보여줄 문장을 담는다."""


def load_dotenv(path: Path | None = None) -> None:
    """`.env` 를 읽어 환경 변수에 넣는다. 이미 있는 값은 덮어쓰지 않는다."""
    path = path or (ROOT / ".env")
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


@dataclass(frozen=True)
class Source:
    """뉴스 소스 하나. 수집 방법에 따라 쓰는 필드가 다르다."""

    name: str
    method: str  # "rss" | "crawl"
    category: str
    url: str
    enabled: bool = True

    def __post_init__(self) -> None:
        if self.method not in {"rss", "crawl"}:
            raise ConfigError(f"소스 '{self.name}' 의 method 는 rss 또는 crawl 이어야 합니다.")


@dataclass(frozen=True)
class Config:
    """실행 한 번 동안 바뀌지 않는 설정."""

    sources: list[Source]
    dedup_policy: str
    request_timeout_sec: int
    request_delay_sec: float
    user_agent: str
    llm_provider: str
    llm_api_key_env: str
    db_path: Path
    output_dir: Path
    min_body_chars: int
    log_level: str
    _raw: dict = field(default_factory=dict, repr=False)

    @property
    def llm_api_key(self) -> str | None:
        """설정이 가리키는 환경 변수에서 키를 읽는다."""
        value = (os.environ.get(self.llm_api_key_env) or "").strip()
        return None if value.lower() in PLACEHOLDERS else value

    def sources_for(self, method: str | None = None, name: str | None = None) -> list[Source]:
        """수집에 쓸 소스를 고른다. 꺼 둔(enabled=false) 소스는 항상 뺀다."""
        picked = [source for source in self.sources if source.enabled]
        if method:
            picked = [source for source in picked if source.method == method]
        if name:
            picked = [source for source in picked if source.name == name]
        return picked


def _require(data: dict, key: str, path: Path):
    if key not in data:
        raise ConfigError(f"{path.name} 에 '{key}' 항목이 없습니다.")
    return data[key]


def load_config(path: str | Path | None = None) -> Config:
    """config.json 을 읽어 검증한다."""
    load_dotenv()
    path = Path(path) if path else DEFAULT_CONFIG_PATH

    if not path.exists():
        raise ConfigError(
            f"설정 파일이 없습니다: {path}\n"
            "     config.example.json 을 config.json 으로 복사한 뒤 값을 채우세요."
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path.name} 의 JSON 형식이 잘못되었습니다 ({exc.lineno}행): {exc.msg}") from None

    raw_sources = _require(data, "sources", path)
    if not isinstance(raw_sources, list) or not raw_sources:
        raise ConfigError(f"{path.name} 의 'sources' 는 비어 있지 않은 배열이어야 합니다.")

    sources = []
    seen_names = set()
    for index, item in enumerate(raw_sources):
        if not isinstance(item, dict):
            raise ConfigError(f"sources[{index}] 는 객체여야 합니다.")
        missing = [key for key in ("name", "method", "category", "url") if not item.get(key)]
        if missing:
            raise ConfigError(f"sources[{index}] 에 {', '.join(missing)} 항목이 필요합니다.")
        if item["name"] in seen_names:
            # 이름이 겹치면 --source 로 하나만 고를 수 없다.
            raise ConfigError(f"소스 이름이 중복됩니다: {item['name']}")
        seen_names.add(item["name"])
        sources.append(
            Source(
                name=str(item["name"]),
                method=str(item["method"]).lower(),
                category=str(item["category"]),
                url=str(item["url"]),
                enabled=bool(item.get("enabled", True)),
            )
        )

    collection = data.get("collection", {})
    dedup_policy = str(collection.get("dedup_policy", "skip")).lower()
    if dedup_policy not in DEDUP_POLICIES:
        raise ConfigError(
            f"dedup_policy 는 {' 또는 '.join(sorted(DEDUP_POLICIES))} 여야 합니다: {dedup_policy!r}"
        )

    delay = float(collection.get("request_delay_sec", 1.0))
    if delay < 0.5:
        # 크롤링 대상 서버에 부담을 주지 않기 위한 최소선. 명세의 제약 사항이기도 하다.
        raise ConfigError("request_delay_sec 는 0.5초 이상이어야 합니다 (과도한 요청 금지).")

    ai = data.get("ai", {})
    llm_provider = str(ai.get("provider", "gemini")).lower()
    if llm_provider not in {"gemini", "openai"}:
        raise ConfigError(f"ai.provider 는 gemini 또는 openai 여야 합니다: {llm_provider!r}")

    storage = data.get("storage", {})
    return Config(
        sources=sources,
        dedup_policy=dedup_policy,
        request_timeout_sec=int(collection.get("request_timeout_sec", 20)),
        request_delay_sec=delay,
        user_agent=str(
            collection.get(
                "user_agent",
                "Mozilla/5.0 (compatible; NewsInsightBot/1.0; 코디세이 A2-2 학습용)",
            )
        ),
        llm_provider=llm_provider,
        llm_api_key_env=str(ai.get("api_key_env", "GEMINI_API_KEY")),
        db_path=(ROOT / str(storage.get("db_path", "data/news.db"))).resolve(),
        output_dir=(ROOT / str(storage.get("output_dir", "output"))).resolve(),
        min_body_chars=int(data.get("cleaning", {}).get("min_body_chars", 50)),
        log_level=str(data.get("logging", {}).get("level", "INFO")).upper(),
        _raw=data,
    )
