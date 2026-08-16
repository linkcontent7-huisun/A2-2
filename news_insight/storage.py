"""SQLite 영구 저장소.

명세가 두 가지를 못박는다.

1. **영구 저장소를 쓴다.** 메모리(List/Dict)만으로 관리하면 안 된다.
   → 프로세스가 끝나도 남아야 `fetch` 다음에 `summarize` 를 따로 돌릴 수 있다.
2. **raw 와 clean 을 분리 저장한다.**
   → raw 는 받아 온 그대로 손대지 않고 둔다. 정제 규칙이 틀렸다는 걸 나중에 알았을 때,
     다시 수집하지 않고 raw 에서 다시 정제할 수 있어야 한다. 원본은 한 번 버리면 못 되찾는다.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

SCHEMA = """
-- 받아 온 그대로. 절대 고치지 않는다.
CREATE TABLE IF NOT EXISTS raw_articles (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    source       TEXT    NOT NULL,
    method       TEXT    NOT NULL,          -- rss | crawl
    category     TEXT    NOT NULL,
    source_url   TEXT    NOT NULL,          -- 어느 목록/피드에서 왔는지
    article_url  TEXT    NOT NULL,
    url_hash     TEXT    NOT NULL,
    collected_at TEXT    NOT NULL,
    payload      TEXT    NOT NULL,          -- 원본 필드를 JSON 그대로
    processed_at TEXT                       -- 정제 단계가 훑고 지나갔는지 (payload 는 손대지 않는다)
);
CREATE INDEX IF NOT EXISTS idx_raw_url_hash ON raw_articles(url_hash);
CREATE INDEX IF NOT EXISTS idx_raw_collected ON raw_articles(collected_at);

-- 정제를 마친 것. 분석과 리포트는 여기만 본다.
CREATE TABLE IF NOT EXISTS clean_articles (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_id        INTEGER NOT NULL,
    url_hash      TEXT    NOT NULL UNIQUE,  -- 중복 판정 기준
    title         TEXT    NOT NULL,
    article_url   TEXT    NOT NULL,
    source        TEXT    NOT NULL,
    method        TEXT    NOT NULL,
    category      TEXT    NOT NULL,
    published_at  TEXT,                     -- YYYY-MM-DD (통일된 형식)
    body          TEXT    NOT NULL,
    body_chars    INTEGER NOT NULL,
    summary       TEXT,
    summary_chars INTEGER,
    summarized_at TEXT,
    sentiment     TEXT,                     -- 보너스: positive | negative | neutral
    sentiment_score REAL,
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL,
    FOREIGN KEY (raw_id) REFERENCES raw_articles(id)
);
CREATE INDEX IF NOT EXISTS idx_clean_category ON clean_articles(category);
CREATE INDEX IF NOT EXISTS idx_clean_published ON clean_articles(published_at);
CREATE INDEX IF NOT EXISTS idx_clean_summary ON clean_articles(summary);

-- AI 인사이트 분석 결과. 리포트가 이걸 가져다 쓴다.
CREATE TABLE IF NOT EXISTS analyses (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    TEXT    NOT NULL,
    date_from     TEXT,
    date_to       TEXT,
    category      TEXT,
    article_count INTEGER NOT NULL,
    trends        TEXT    NOT NULL,         -- JSON 배열
    keywords      TEXT    NOT NULL,         -- JSON 배열
    commonalities TEXT,
    implications  TEXT,
    model         TEXT
);
"""


def now_iso() -> str:
    """저장에 쓰는 시각 문자열. 초 단위까지만 남긴다."""
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def url_hash(url: str) -> str:
    """중복 판정 키.

    URL 을 그대로 비교하면 같은 기사가 쿼리스트링 하나 차이로 다른 기사가 된다.
    추적용 파라미터(utm_*)를 떼고 정규화한 뒤 해시한다.
    """
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    parts = urlsplit(url.strip())
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=False)
        if not key.lower().startswith(("utm_", "fbclid", "gclid"))
    ]
    normalized = urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            parts.path.rstrip("/"),
            urlencode(sorted(query)),
            "",
        )
    )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]


class Storage:
    """SQLite 파일 하나를 다루는 저장소."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)
        self._migrate()
        self._conn.commit()

    def _migrate(self) -> None:
        """이전 버전으로 만든 DB 파일도 그대로 열리게 한다.

        `CREATE TABLE IF NOT EXISTS` 는 이미 있는 테이블에 새 열을 붙여 주지 않는다.
        수집해 둔 데이터를 버리지 않으려면 여기서 채워야 한다.
        """
        columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(raw_articles)")}
        if "processed_at" not in columns:
            self._conn.execute("ALTER TABLE raw_articles ADD COLUMN processed_at TEXT")
            # 이미 clean 으로 옮겨진 raw 는 처리 완료로 본다.
            self._conn.execute(
                """UPDATE raw_articles SET processed_at = collected_at
                   WHERE id IN (SELECT raw_id FROM clean_articles)
                      OR url_hash IN (SELECT url_hash FROM clean_articles)"""
            )

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Storage":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """여러 건을 넣다 중간에 실패하면 통째로 되돌린다."""
        try:
            yield self._conn
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    # -- raw -----------------------------------------------------------------

    def insert_raw(self, record: dict) -> int:
        """받아 온 기사 하나를 raw 에 넣는다. raw 는 중복도 그대로 쌓는다.

        같은 기사를 두 번 수집한 것도 사실이므로 raw 에서는 지우지 않는다.
        중복 제거는 clean 단계의 일이다.
        """
        cursor = self._conn.execute(
            """INSERT INTO raw_articles
               (source, method, category, source_url, article_url, url_hash, collected_at, payload)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                record["source"],
                record["method"],
                record["category"],
                record["source_url"],
                record["article_url"],
                url_hash(record["article_url"]),
                record.get("collected_at") or now_iso(),
                json.dumps(record.get("payload", {}), ensure_ascii=False),
            ),
        )
        self._conn.commit()
        return int(cursor.lastrowid)

    def raw_count(self) -> int:
        return int(self._conn.execute("SELECT COUNT(*) FROM raw_articles").fetchone()[0])

    def fetch_raw(self, *, only_uncleaned: bool = True, limit: int | None = None) -> list[sqlite3.Row]:
        """정제할 raw 를 가져온다.

        "아직 정제 단계를 거치지 않은 것"의 기준은 `processed_at` 이다.
        처음에는 "clean 에 같은 url_hash 가 없는 것"으로 판정했는데, 그러면
        이미 수집한 기사를 다시 받아 왔을 때 정제 단계에 아예 도달하지 못해
        **upsert 정책이 영영 동작하지 않았다.** 중복을 어떻게 할지는
        `upsert_clean` 이 정할 일이지, 여기서 미리 잘라 낼 일이 아니다.
        """
        query = "SELECT * FROM raw_articles"
        if only_uncleaned:
            query += " WHERE processed_at IS NULL"
        query += " ORDER BY id"
        if limit:
            query += f" LIMIT {int(limit)}"
        return list(self._conn.execute(query))

    def mark_raw_processed(self, raw_id: int) -> None:
        """정제 단계가 이 raw 를 훑고 지나갔다고 표시한다.

        버렸든, 넣었든, 중복이라 건너뛰었든 표시한다. 그래야 `clean` 을
        다시 돌릴 때 같은 행을 되풀이해 보지 않는다.
        """
        self._conn.execute(
            "UPDATE raw_articles SET processed_at = ? WHERE id = ?", (now_iso(), raw_id)
        )
        self._conn.commit()

    def reset_clean(self) -> int:
        """clean 을 비우고 raw 를 다시 정제할 수 있게 되돌린다.

        정제 규칙이 틀렸다는 걸 나중에 알았을 때 쓴다. raw 는 그대로 있으므로
        다시 수집할 필요가 없다 — raw/clean 을 나눠 둔 이유가 이것이다.
        """
        removed = int(self._conn.execute("SELECT COUNT(*) FROM clean_articles").fetchone()[0])
        with self.transaction() as conn:
            conn.execute("DELETE FROM clean_articles")
            conn.execute("UPDATE raw_articles SET processed_at = NULL")
        return removed

    # -- clean ---------------------------------------------------------------

    def upsert_clean(self, record: dict, policy: str) -> str:
        """정제된 기사를 clean 에 넣는다.

        같은 기사가 이미 있으면 정책에 따라 갈린다.
          - skip   : 그대로 둔다. 이미 붙여 둔 요약을 잃지 않는다.
          - upsert : 본문·제목을 새로 받은 값으로 덮는다. 기사가 수정된 경우를 반영한다.
        돌려주는 값은 "inserted" | "updated" | "skipped".
        """
        key = record["url_hash"]
        existing = self._conn.execute(
            "SELECT id FROM clean_articles WHERE url_hash = ?", (key,)
        ).fetchone()

        if existing and policy == "skip":
            return "skipped"

        stamp = now_iso()
        if existing:
            self._conn.execute(
                """UPDATE clean_articles
                   SET title = ?, body = ?, body_chars = ?, published_at = ?,
                       category = ?, source = ?, method = ?, article_url = ?, updated_at = ?
                   WHERE url_hash = ?""",
                (
                    record["title"],
                    record["body"],
                    len(record["body"]),
                    record.get("published_at"),
                    record["category"],
                    record["source"],
                    record["method"],
                    record["article_url"],
                    stamp,
                    key,
                ),
            )
            self._conn.commit()
            return "updated"

        self._conn.execute(
            """INSERT INTO clean_articles
               (raw_id, url_hash, title, article_url, source, method, category,
                published_at, body, body_chars, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                record["raw_id"],
                key,
                record["title"],
                record["article_url"],
                record["source"],
                record["method"],
                record["category"],
                record.get("published_at"),
                record["body"],
                len(record["body"]),
                stamp,
                stamp,
            ),
        )
        self._conn.commit()
        return "inserted"

    def select_articles(
        self,
        *,
        article_id: int | None = None,
        article_url: str | None = None,
        category: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        keyword: str | None = None,
        status: str | None = None,  # summarized | unsummarized
        limit: int | None = None,
        offset: int = 0,
    ) -> list[sqlite3.Row]:
        """조건에 맞는 clean 기사를 가져온다. 조회·요약·분석·내보내기가 모두 이걸 쓴다."""
        clauses, params = [], []
        if article_id is not None:
            clauses.append("id = ?")
            params.append(article_id)
        if article_url:
            clauses.append("url_hash = ?")
            params.append(url_hash(article_url))
        if category:
            clauses.append("category = ?")
            params.append(category)
        if date_from:
            clauses.append("published_at >= ?")
            params.append(date_from)
        if date_to:
            clauses.append("published_at <= ?")
            params.append(date_to)
        if keyword:
            clauses.append("(title LIKE ? OR body LIKE ?)")
            params += [f"%{keyword}%", f"%{keyword}%"]
        if status == "summarized":
            clauses.append("summary IS NOT NULL AND summary != ''")
        elif status == "unsummarized":
            clauses.append("(summary IS NULL OR summary = '')")

        query = "SELECT * FROM clean_articles"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY COALESCE(published_at, '') DESC, id DESC"
        if limit is not None:
            query += " LIMIT ? OFFSET ?"
            params += [limit, offset]
        return list(self._conn.execute(query, params))

    def count_articles(self, **filters) -> int:
        """select_articles 와 같은 조건으로 개수만 센다 (페이지네이션용)."""
        filters.pop("limit", None)
        filters.pop("offset", None)
        return len(self.select_articles(**filters))

    def save_summary(self, article_id: int, summary: str) -> None:
        self._conn.execute(
            """UPDATE clean_articles
               SET summary = ?, summary_chars = ?, summarized_at = ?, updated_at = ?
               WHERE id = ?""",
            (summary, len(summary), now_iso(), now_iso(), article_id),
        )
        self._conn.commit()

    def save_sentiment(self, article_id: int, sentiment: str, score: float) -> None:
        self._conn.execute(
            "UPDATE clean_articles SET sentiment = ?, sentiment_score = ?, updated_at = ? WHERE id = ?",
            (sentiment, score, now_iso(), article_id),
        )
        self._conn.commit()

    # -- 집계 ----------------------------------------------------------------

    def count_by_category(self) -> dict[str, int]:
        rows = self._conn.execute(
            "SELECT category, COUNT(*) AS n FROM clean_articles GROUP BY category ORDER BY n DESC"
        )
        return {row["category"]: row["n"] for row in rows}

    def count_by_date(self) -> dict[str, int]:
        rows = self._conn.execute(
            """SELECT published_at AS d, COUNT(*) AS n FROM clean_articles
               WHERE published_at IS NOT NULL GROUP BY d ORDER BY d"""
        )
        return {row["d"]: row["n"] for row in rows}

    def count_by_sentiment(self) -> dict[str, int]:
        rows = self._conn.execute(
            """SELECT sentiment AS s, COUNT(*) AS n FROM clean_articles
               WHERE sentiment IS NOT NULL GROUP BY s ORDER BY n DESC"""
        )
        return {row["s"]: row["n"] for row in rows}

    def quality_metrics(self) -> dict:
        """리포트에 싣는 품질 지표.

        "몇 건 모았다"만으로는 파이프라인이 건강한지 알 수 없다.
        정제에서 얼마나 걸러졌는지, 요약이 어디까지 붙었는지를 함께 본다.
        """
        row = self._conn.execute(
            """SELECT COUNT(*) AS total,
                      SUM(CASE WHEN summary IS NOT NULL AND summary != '' THEN 1 ELSE 0 END) AS summarized,
                      SUM(CASE WHEN published_at IS NULL THEN 1 ELSE 0 END) AS no_date,
                      AVG(body_chars) AS avg_body,
                      AVG(summary_chars) AS avg_summary
               FROM clean_articles"""
        ).fetchone()
        raw_total = self.raw_count()
        clean_total = int(row["total"] or 0)
        summarized = int(row["summarized"] or 0)
        return {
            "raw_total": raw_total,
            "clean_total": clean_total,
            "dropped": max(raw_total - clean_total, 0),
            "clean_rate": (clean_total / raw_total * 100) if raw_total else 0.0,
            "summarized": summarized,
            "summary_rate": (summarized / clean_total * 100) if clean_total else 0.0,
            "missing_date": int(row["no_date"] or 0),
            "avg_body_chars": float(row["avg_body"] or 0),
            "avg_summary_chars": float(row["avg_summary"] or 0),
        }

    def top_sources(self, limit: int = 5) -> list[tuple[str, int]]:
        rows = self._conn.execute(
            "SELECT source, COUNT(*) AS n FROM clean_articles GROUP BY source ORDER BY n DESC LIMIT ?",
            (limit,),
        )
        return [(row["source"], row["n"]) for row in rows]

    # -- 분석 ----------------------------------------------------------------

    def save_analysis(self, record: dict) -> int:
        cursor = self._conn.execute(
            """INSERT INTO analyses
               (created_at, date_from, date_to, category, article_count,
                trends, keywords, commonalities, implications, model)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                now_iso(),
                record.get("date_from"),
                record.get("date_to"),
                record.get("category"),
                record["article_count"],
                json.dumps(record["trends"], ensure_ascii=False),
                json.dumps(record["keywords"], ensure_ascii=False),
                record.get("commonalities"),
                record.get("implications"),
                record.get("model"),
            ),
        )
        self._conn.commit()
        return int(cursor.lastrowid)

    def latest_analysis(self) -> dict | None:
        row = self._conn.execute("SELECT * FROM analyses ORDER BY id DESC LIMIT 1").fetchone()
        if not row:
            return None
        data = dict(row)
        data["trends"] = json.loads(data["trends"])
        data["keywords"] = json.loads(data["keywords"])
        return data

    def list_analyses(self) -> list[sqlite3.Row]:
        return list(self._conn.execute("SELECT * FROM analyses ORDER BY id DESC"))
