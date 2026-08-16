# 뉴스 트렌드 분석 파이프라인

뉴스를 **수집 → 정제 → AI 요약 → AI 인사이트 분석 → 시각화·리포트 → 내보내기** 까지
한 줄로 잇는 CLI 프로그램입니다.

> 코디세이 대전 캠퍼스 AI 네이티브 과정 · **A2-2 [Project B] AI 뉴스 트렌드 및 종합 분석 리포트**

명세를 그대로 구현하되, 수집 주제를 실제로 만들고 있는 웹 서비스
[**VisitHolyKorea**](https://github.com/linkcontent7-huisun/visitholykorea)(한국 가톨릭 성지 208곳 순례 안내)에 맞췄습니다.
성지순례·순례길·종교관광 뉴스를 모아 분석하므로, 결과가 그 서비스의 콘텐츠 기획에 바로 쓰입니다.

---

## 빠른 시작

```bash
pip install -r requirements.txt
cp config.example.json config.json
cp .env.example .env      # .env 를 열어 GEMINI_API_KEY 를 채웁니다
```

```bash
python main.py fetch --limit 25
python main.py clean
python main.py summarize --unsummarized --limit 30
python main.py analyze
python main.py report
python main.py export --format xlsx --status summarized
```

키 발급은 [Google AI Studio](https://aistudio.google.com/apikey)에서 무료로 됩니다.

---

## 서브커맨드

| 명령 | 하는 일 | 자주 쓰는 옵션 |
| --- | --- | --- |
| `fetch` | 뉴스를 수집해 **raw** 저장소에 넣는다 | `--limit` `--source` `--method rss\|crawl` |
| `clean` | raw 를 정제해 **clean** 저장소로 옮긴다 | `--dedup skip\|upsert` `--reprocess` |
| `summarize` | AI 로 기사를 요약한다 | `--all` `--id` `--unsummarized` `--limit` `--force` |
| `analyze` | 기사 묶음을 AI 로 종합 분석한다 | `--date-from` `--date-to` `--category` |
| `report` | 차트를 만들고 리포트를 낸다 | `--format md\|txt` `--no-charts` `--quiet` |
| `export` | 파일로 내보낸다 | `--format csv\|jsonl\|xlsx` `--status` `--category` |
| `sentiment` | **[보너스]** 기사 감성을 분석한다 | `--limit` `--force` |
| `list` | **[보너스]** 목록 조회 (필터 + 페이지네이션) | `--page` `--size` `--category` `--keyword` |
| `show` | **[보너스]** 기사 상세 조회 | `--full` |

각 명령은 앞 단계의 결과를 **저장소에서 읽습니다.** 그래서 따로따로, 원하는 순서로,
여러 번 돌려도 됩니다. 요약만 다시 하거나, 분석 조건만 바꿔 다시 돌릴 수 있습니다.

---

## 파이프라인

```
  ┌─ 방법 1: RSS ────┐
  │  구글 뉴스 피드   │
  │  성지순례/천주교/ │
  │  종교관광/순례길  │        ┌──────────────┐
  └──────────────────┤  fetch │ raw_articles │  받아 온 그대로. 절대 고치지 않는다
  ┌─ 방법 2: 크롤링 ─┤ ─────▶ └──────┬───────┘
  │  korea.kr        │               │ clean   필수 필드 검증 · 텍스트 정규화
  │  정책브리핑       │               │         날짜 통일 · 중복 정책(skip/upsert)
  │  (BeautifulSoup) │               ▼
  └──────────────────┘        ┌────────────────┐
                              │ clean_articles │  분석과 리포트는 여기만 본다
                              └───┬────────┬───┘
                     summarize    │        │    sentiment (보너스)
                     AI 요약      │        │    AI 감성
                                  ▼        ▼
                              ┌──────────────┐
                     analyze  │   analyses   │  트렌드·키워드·공통점·시사점
                              └──────┬───────┘
                                     ▼
                       report ─▶ report.md + 차트 3종
                       export ─▶ CSV / JSONL / XLSX
```

### raw 와 clean 을 왜 나누나

**정제 규칙은 반드시 틀린다.** 본문 최소 길이를 50자로 잡았다가 RSS 기사가 거의 다 버려지는 걸
보고 30자로 내렸습니다 (아래 참고). 이때 raw 를 남겨 두지 않았다면 **뉴스를 다시 수집해야** 했습니다.
원본은 한 번 버리면 못 되찾습니다.

```bash
python main.py clean --reprocess   # clean 을 비우고 raw 전체를 다시 정제
```

---

## RSS 와 크롤링 — 실제로 비교해 보니

명세의 과제 목표 중 하나가 *"API/RSS 방식과 크롤링 방식의 장단점을 비교하여 설명할 수 있다"* 입니다.
두 방법을 다 구현해 같은 파이프라인에 태우자 차이가 숫자로 드러났습니다.

| | RSS (구글 뉴스) | 크롤링 (korea.kr) |
| --- | --- | --- |
| 수집(raw) → 정제(clean) | 100건 → 82건 | 7건 → 7건 |
| **평균 본문 길이** | **44자** (최대 131자) | **1,596자** (최대 2,806자) |
| 요청 수 | 피드 4회 | 목록 4회 + 기사 60회 |
| 잘 깨지나 | 형식이 표준이라 잘 안 깨진다 | 사이트 개편에 바로 깨진다 |
| 서버 부담 | 작다 | 크다 — 요청 사이에 1초 쉰다 |
| 날짜 정확도 | `pubDate` 로 정확 | 페이지마다 위치가 달라 놓치기도 |

**RSS 는 본문을 주지 않습니다.** `description` 은 대개 제목을 되풀이한 40자 안팎입니다.
그래서 처음 `min_body_chars: 50` 으로 돌렸을 때 53건 중 40건이 버려졌습니다.

```
[WARNING] 본문이 42자뿐이라 버립니다: 폴란드 성지순례 끝나고 헝가리 귀국길...버스 전복
[INFO] 정제 완료: 신규 11건, 갱신 0건, 중복 스킵 2건, 버림 40건
```

반대로 크롤링은 본문 2,800자를 통째로 가져와 요약이 제대로 나옵니다.

> **결론: 넓게 훑는 데는 RSS, 깊게 읽는 데는 크롤링.**
> 이 프로젝트는 RSS 로 주제 분포와 트렌드를 보고, 크롤링으로 본문 요약의 재료를 얻습니다.

### 크롤링 대상을 korea.kr 로 고른 이유

명세가 *"크롤링 대상 사이트의 정책을 준수한다"* 를 제약으로 둡니다. `robots.txt` 를 직접 확인했습니다.

| 사이트 | `robots.txt` | 판단 |
| --- | --- | --- |
| **korea.kr** (정책브리핑) | `User-Agent: *` → `Allow: /` | ✅ 대상으로 선택. 공공누리 자료라 저작권도 자유 |
| catholictimes.org | `GPTBot`, `ClaudeBot`, `Bytespider` → `Disallow: /` | ❌ AI 봇을 명시적으로 막았다. 제외 |
| yna.co.kr | 일부 경로만 허용 | ❌ 상업 언론사 본문이라 제외 |

요청 사이에 최소 0.5초를 두도록 설정에서 강제합니다. 더 짧게 적으면 실행을 거부합니다.

```python
if delay < 0.5:
    raise ConfigError("request_delay_sec 는 0.5초 이상이어야 합니다 (과도한 요청 금지).")
```

---

## 결과물

실제로 돌린 결과는 [`samples/`](samples/) 에 그대로 넣어 두었습니다.
→ **[생성된 리포트 보기](samples/report.md)**

<table>
<tr><td width="50%">

![카테고리별](samples/chart_category.png)

</td><td width="50%">

![감성 분포](samples/chart_sentiment.png)

</td></tr>
<tr><td colspan="2">

![일자별 추이](samples/chart_daily.png)

</td></tr>
</table>

### AI 인사이트 (89건 분석 결과에서 발췌)

> **주요 트렌드**
> - 유인촌 전 장관의 자전거 순례 등 종교적·추모적 성지순례 활동이 언론의 큰 주목을 받았다.
> - 예능 프로그램을 통해 특정 인물이 머문 장소가 대중문화적 의미의 성지순례 장소로 회자되는 현상이 나타났다.
> - 지자체와 종교 단체를 중심으로 걷기 관광 코스 개발 및 명상·순례 프로그램 활성화가 추진되고 있다.
>
> **시사점**
> 성지순례라는 개념이 종교적 영역에 국한되지 않고 대중문화적 명소 방문이나 걷기 중심의
> 지역 관광 트렌드와 결합하여 다방면으로 확장되는 모습을 보인다.

이 결론은 A2-1에서 정한 VisitHolyKorea 브랜드 방향
("신앙보다 쉼과 걷기를 앞에 둔다")과 정확히 맞물립니다.
자세한 활용 방법은 [`docs/visitholykorea-활용.md`](docs/visitholykorea-활용.md) 를 보세요.

---

## 설정

`config.json` 하나로 뉴스 소스·중복 정책·요청 간격을 관리합니다.
**API 키만은 여기에 적지 않습니다.** `config.json` 은 저장소에 올라가는 파일이기 때문입니다.
키는 `.env`(또는 환경 변수)에만 두고, 설정에는 *어느 환경 변수를 볼지*만 적습니다.

```jsonc
{
  "sources": [
    { "name": "google-news-성지순례", "method": "rss",   "category": "성지순례", "url": "https://news.google.com/rss/search?q=..." },
    { "name": "korea.kr-정책브리핑",   "method": "crawl", "category": "정책·관광", "url": "https://www.korea.kr/news/policyNewsList.do" }
  ],
  "collection": {
    "dedup_policy": "skip",        // skip | upsert
    "request_delay_sec": 1.0,      // 0.5 미만이면 실행을 거부한다
    "crawl_keywords": ["관광", "순례", "성지", "걷기", ...]
  },
  "cleaning": { "min_body_chars": 30 },
  "ai": { "provider": "gemini", "api_key_env": "GEMINI_API_KEY" }  // ← 키가 아니라 '변수 이름'
}
```

### 중복 정책

| 정책 | 같은 기사를 다시 만났을 때 |
| --- | --- |
| `skip` (기본) | 그대로 둔다. **이미 붙여 둔 AI 요약을 잃지 않는다** |
| `upsert` | 제목·본문을 새 값으로 덮는다. 기사가 수정된 경우를 반영한다 |

중복 판정은 URL 을 정규화해 해시한 값으로 합니다.
`utm_source` 같은 추적 파라미터를 떼고, 끝의 슬래시와 대소문자를 맞춘 뒤 비교합니다.
그렇게 하지 않으면 같은 기사가 파라미터 하나 차이로 다른 기사가 됩니다.

---

## 정기 실행 (보너스)

**Windows 작업 스케줄러**

```powershell
schtasks /create /tn "뉴스수집" /tr "cmd /c cd /d C:\path\to\A2-2 && python main.py fetch --limit 25 && python main.py clean" /sc daily /st 07:00
```

**Linux / macOS cron** (`crontab -e`)

```cron
# 매일 07:00 수집·정제, 07:30 요약, 08:00 분석과 리포트
0 7 * * *  cd /path/to/A2-2 && python main.py fetch --limit 25 && python main.py clean
30 7 * * * cd /path/to/A2-2 && python main.py summarize --unsummarized --limit 30
0 8 * * *  cd /path/to/A2-2 && python main.py analyze && python main.py report --quiet
```

단계를 나눠 거는 이유가 있습니다. AI 무료 티어는 분당·일당 호출 한도가 있어,
수집과 요약을 한 번에 몰면 요약이 중간에 429 로 끊깁니다.
`--unsummarized` 가 기본이라, 끊겨도 다음 실행이 남은 것부터 이어서 합니다.

로그는 `output/logs/news_insight.log` 에 쌓입니다 (화면 레벨과 무관하게 DEBUG 까지).

---

## 개발

```bash
python -m pytest        # 94개
```

테스트는 **네트워크도 AI API 도 부르지 않습니다.** 가짜 HTTP·가짜 AI 를 끼워 넣고,
저장소 정책과 실패 경로를 중심으로 봅니다.

```
main.py                     CLI 엔트리 (argparse 서브커맨드 9개)
news_insight/
  config.py                 config.json + 환경 변수
  logging_setup.py          INFO/WARNING/ERROR 기록
  storage.py                SQLite — raw/clean 분리, 중복 정책, 집계
  collectors/
    http.py                 타임아웃·재시도·요청 간격 공통 처리
    rss.py                  방법 1 — RSS
    crawler.py              방법 2 — BeautifulSoup 크롤링
  cleaner.py                정규화 · 검증 · 중복 처리
  ai.py                     Gemini / OpenAI 클라이언트
  summarizer.py             AI 요약 + 감성 분석(보너스)
  analyzer.py               AI 인사이트 분석
  charts.py                 matplotlib 차트 3종
  report.py                 리포트 (MD/TXT)
  exporter.py               CSV / JSONL / XLSX
tests/                      테스트 94개
docs/                       실행 기록 · 요구사항 점검표 · 활용 가이드
```

명세가 *"최소 4개 이상의 모듈로 분리한다"* 를 요구합니다. 13개로 나눴습니다.
나눈 기준은 **파이프라인의 단계**입니다. 각 단계는 앞 단계의 결과만 보고,
자기 결과를 저장소에 남깁니다.

### 개발 환경

Python 3.10 이상. 실제 검증은 **Python 3.14.2 / Windows 11** 에서 했습니다.
자세한 실행 기록은 [`docs/execution-log.md`](docs/execution-log.md) 에 텍스트로 남겨 두었습니다.

> pandas 를 쓰지 않습니다. 표준 `csv`·`json` 과 `openpyxl` 만으로 세 형식을 모두 낼 수 있고,
> 실제로 이 환경에서는 Python 3.14 의 `ctypes` 가 깨져 pandas 를 아예 불러올 수 없었습니다.

---

## 문서

| 문서 | 내용 |
| --- | --- |
| [`docs/execution-log.md`](docs/execution-log.md) | 실행 기록 — 환경, 테스트, 6단계 전체 출력, 실패 경로 |
| [`docs/requirements-checklist.md`](docs/requirements-checklist.md) | 명세 요구사항 ↔ 구현 위치 대조표 |
| [`docs/visitholykorea-활용.md`](docs/visitholykorea-활용.md) | 분석 결과를 웹 서비스에 쓰는 방법 |
| [`samples/report.md`](samples/report.md) | 생성된 리포트 |
