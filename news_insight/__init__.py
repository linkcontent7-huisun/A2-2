"""뉴스 트렌드 분석 파이프라인.

모듈을 나눈 기준은 **파이프라인의 단계**다. 각 단계는 앞 단계의 결과만 보고,
자기 결과를 저장소에 남긴다. 그래서 어느 단계든 따로 다시 돌릴 수 있다.

    fetch      collectors/  →  raw_articles
    clean      cleaner      →  clean_articles
    summarize  summarizer   →  clean_articles.summary
    analyze    analyzer     →  analyses
    report     charts, report
    export     exporter

받쳐 주는 모듈:
    config          config.json + 환경 변수
    logging_setup   INFO/WARNING/ERROR 기록
    storage         SQLite (raw/clean 분리)
    ai              LLM API 클라이언트
"""

__version__ = "1.0.0"
