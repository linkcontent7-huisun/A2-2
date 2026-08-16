# 명세 요구사항 점검표

A2-2 [Project B] AI 뉴스 트렌드 및 종합 분석 리포트 명세와 이 저장소의 대조표입니다.

---

## 2. 최종 결과물

| 요구 | 상태 | 어디에 |
| --- | :---: | --- |
| CLI 기반 Python 애플리케이션 1개 | ✅ | [`main.py`](../main.py) |
| 외부 API/RSS + 크롤링으로 수집, raw/clean 분리 저장 | ✅ | [`collectors/`](../news_insight/collectors/), [`storage.py`](../news_insight/storage.py) |
| 중복 뉴스를 skip 또는 upsert 처리 | ✅ | `Storage.upsert_clean` |
| AI 요약 생성·저장, CLI 에서 대상·옵션 지정 | ✅ | [`summarizer.py`](../news_insight/summarizer.py) |
| 기간·카테고리별 종합 분석 (트렌드·키워드·이슈) | ✅ | [`analyzer.py`](../news_insight/analyzer.py) |
| 분석 결과 저장·조회 | ✅ | `analyses` 테이블 |
| 카테고리별 분포, 일자별 추이 차트 | ✅ | [`charts.py`](../news_insight/charts.py) |
| 품질 지표 + TOP N 이 포함된 리포트 | ✅ | [`report.py`](../news_insight/report.py) |
| CSV, 엑셀 내보내기 | ✅ | [`exporter.py`](../news_insight/exporter.py) — JSONL 까지 3종 |

---

## 4. 기능 요구 사항

### CLI 설계

| 요구 | 상태 | 비고 |
| --- | :---: | --- |
| argparse 서브커맨드 기반 | ✅ | |
| 필수: `fetch` `clean` `summarize` `analyze` `report` `export` | ✅ | 6개 모두 |
| 각 서브커맨드가 옵션 지원 | ✅ | `--limit` `--category` `--date-from/to` `--format` `--status` 등 |

보너스인 `list` `show` `sentiment` 를 더해 9개입니다.

### 뉴스 수집

| 요구 | 상태 | 비고 |
| --- | :---: | --- |
| 방법 1 — 공개 뉴스 API 또는 RSS | ✅ | [`collectors/rss.py`](../news_insight/collectors/rss.py) — 구글 뉴스 RSS 4개 소스 |
| 방법 2 — 크롤링 (BeautifulSoup) | ✅ | [`collectors/crawler.py`](../news_insight/collectors/crawler.py) — korea.kr 정책브리핑 |
| HTTP 타임아웃 설정과 오류 처리 | ✅ | [`collectors/http.py`](../news_insight/collectors/http.py) — 타임아웃·재시도·비재시도 구분 |
| raw 에 수집 시각·소스·방법과 함께 저장 | ✅ | `raw_articles` 의 `collected_at` `source` `method` |

두 방법의 장단점 비교는 README 의 [표](../README.md#rss-와-크롤링--실제로-비교해-보니)에
실제 수치(RSS 평균 44자 / 크롤링 평균 1,596자)로 기록했습니다.

### 데이터 정제

| 요구 | 상태 | 비고 |
| --- | :---: | --- |
| 필수 필드 검증 | ✅ | 제목·링크 없으면 버리고 사유를 집계 |
| 텍스트 정규화 | ✅ | NFKC · 제로폭 문자 제거 · 공백 정리 · 저작권 문구 제거 |
| 날짜 형식 통일 | ✅ | 5가지 입력 형식 → `YYYY-MM-DD` |
| 결측값 처리 | ✅ | 날짜를 못 읽으면 `NULL` + 경고, 리포트에 결측 건수 표시 |
| 중복 처리 정책 적용 | ✅ | `skip` / `upsert` |
| clean 저장소에 별도 저장 | ✅ | `clean_articles` 테이블 |

### AI 요약

| 요구 | 상태 | 비고 |
| --- | :---: | --- |
| AI API 로 본문 요약 | ✅ | |
| 대상 선택 `--all` `--id` `--unsummarized` | ✅ | 셋은 배타 그룹 |
| API 실패 시 로깅 후 스킵 | ✅ | 한 건이 실패해도 나머지는 계속 |
| 이미 요약된 뉴스는 기본 스킵 | ✅ | `--force` 로만 다시 요약 |

### AI 인사이트 분석

| 요구 | 상태 | 비고 |
| --- | :---: | --- |
| 조건별(기간·카테고리) 종합 분석 | ✅ | `--date-from` `--date-to` `--category` |
| 분석 항목 2개 이상 | ✅ | **4개** — 트렌드 / 핵심 키워드 / 공통점·차이점 / 시사점 |
| 결과를 별도 저장해 리포트에 활용 | ✅ | `analyses` 테이블 → 리포트 3절 |

### 시각화

| 요구 | 상태 | 비고 |
| --- | :---: | --- |
| matplotlib 차트 2종 이상 | ✅ | **3종** — 카테고리별 / 일자별 / 감성(보너스) |
| 한글 폰트 적용 | ✅ | OS 별 폰트를 찾아 적용, 없으면 경고 |
| PNG 저장 | ✅ | |

### 리포트 생성

| 요구 | 상태 | 비고 |
| --- | :---: | --- |
| 품질 지표 2개 이상 | ✅ | **8개** — 정제 통과율, 요약 완료율, 결측 건수, 평균 길이 등 |
| TOP N 집계 1개 이상 | ✅ | **3개** — 카테고리별 / 수집원별 / 제목 빈출 낱말 TOP 10 |
| AI 인사이트 결과 포함 | ✅ | |
| 콘솔 출력 + 파일(TXT/MD) 저장 | ✅ | `--format md\|txt`, `--quiet` 로 파일만 |

### 데이터 내보내기

| 요구 | 상태 | 비고 |
| --- | :---: | --- |
| CSV / JSONL / Excel 중 2개 이상 | ✅ | **3개 모두** |
| 필터링 옵션 `--status summarized` | ✅ | `--category` `--date-from/to` 도 |

### 설정 및 로깅

| 요구 | 상태 | 비고 |
| --- | :---: | --- |
| `config.json` 으로 소스·중복 정책 관리 | ✅ | [`config.example.json`](../config.example.json) |
| 설정으로 API 키 관리 | ✅ | **키가 아니라 환경 변수 이름**을 적습니다 (아래 참고) |
| logging 모듈로 INFO/WARNING/ERROR | ✅ | 화면 + `output/logs/news_insight.log` |

> 명세는 "설정 파일로 API 키를 관리"하라고 하지만, `config.json` 은 저장소에 올라가는 파일입니다.
> 여기에 키를 적으면 A2-1 부터 지킨 규칙이 무너지므로, `config.json` 에는
> `"api_key_env": "GEMINI_API_KEY"` 처럼 **어느 환경 변수를 볼지**만 적고 값은 `.env` 에 둡니다.
> `.env` 는 `.gitignore` 에 있습니다.

### 데이터 저장

| 요구 | 상태 | 비고 |
| --- | :---: | --- |
| 영구 저장소(SQLite 또는 JSONL) 사용 | ✅ | SQLite — `data/news.db` |
| 메모리만으로 관리하지 않는다 | ✅ | 모든 단계가 저장소를 거친다 |

### 코드 구조

| 요구 | 상태 | 비고 |
| --- | :---: | --- |
| 단일 파일 금지 | ✅ | |
| 최소 4개 모듈 | ✅ | **13개** |

---

## 5. 보너스 과제

| 요구 | 상태 | 어디에 |
| --- | :---: | --- |
| `list` `show` 로 조회, 필터링 + 페이지네이션 | ✅ | `cmd_list` / `cmd_show` |
| 감성 분석 + 시각화 | ✅ | `analyze_sentiment` + `sentiment_pie_chart` |
| cron / 작업 스케줄러 문서화 | ✅ | [README 의 정기 실행](../README.md#정기-실행-보너스) |

---

## 6·7. 개발 환경 · 제약

| 요구 | 상태 | 비고 |
| --- | :---: | --- |
| Python 3.10 이상 | ✅ | 3.14.2 로 검증 |
| requests 직접 호출 | ✅ | |
| 웹 UI 없이 CLI 만으로 동작 | ✅ | |
| API 키를 코드에 쓰지 않는다 | ✅ | 저장소 전체에 키 문자열이 없습니다 |
| 크롤링 대상 사이트 정책 준수 | ✅ | `robots.txt` 를 직접 확인하고 대상을 골랐습니다 (README) |
| 요청 간 지연, 과도한 요청 금지 | ✅ | 기본 1초. **0.5초 미만이면 실행을 거부**합니다 |

---

## 과정 공통 규칙

| 규칙 | 상태 | 비고 |
| --- | :---: | --- |
| 결과물을 코드 또는 `.md` 로 커밋 | ✅ | 터미널 출력을 [`execution-log.md`](execution-log.md) 에 텍스트로 |
| 기능 단위 커밋 | ✅ | `git log` 참고 |
| `feature/` 브랜치 1회 이상 후 병합 | ✅ | `feature/insight-and-report` |
| 커밋 메시지 한글 + 접두어 | ✅ | `feat:` `fix:` `test:` `docs:` `chore:` |
