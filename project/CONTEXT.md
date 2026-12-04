# CONTEXT.md — 프로젝트 데이터 및 설계 명세

## 대상 문서 / 데이터
- **무엇을:** 미국 빅테크 기업(Apple, Microsoft 등)의 분기 보고서(SEC 10-Q) 및 어닝콜 트랜스크립트
- **몇 건:** 초기 구축 2건(AAPL, MSFT 최신 10-Q 각 1건, 총 320개 청크) + 슬랙 실시간 업로드를 통한 확장 가능
- **형식:** TXT / PDF / MD (SEC EDGAR API 자동 수집 및 기업 IR/금융 포털 자료)
- **수집 출처 (GitHub 미포함):**
  - SEC EDGAR 공시 시스템 (`https://www.sec.gov/edgar`) — `sec-edgar-downloader`를 통한 자동 수집 및 HTML 태그 정제
  - 실시간 주가·환율·뉴스 데이터 — `finance_mcp_server.py` 내 `yfinance` 및 `duckduckgo-search` MCP 도구 연동

## 분할·메타데이터 설계 ★
- **분할 방식:** 재귀 기반 (`RecursiveCharacterTextSplitter`, 구분자: `["\n\n", "\n", ". ", " ", ""]`)
  - **이유:** 재무 지표와 사업 부문 설명 문맥이 문장/문단 중간에 끊기지 않고 의미 단위를 보존해야 검색 정확도가 높아지기 때문
- **chunk_size / overlap:** `1000` / `200` (청크 간 문맥 연결성 확보)
- **심을 메타데이터:** `source` (파일명) / `ticker` (종목코드) / `quarter` (연도_분기) / `page` (페이지) / `chunk_id` (청크 순번)

## 처리 흐름
- **인덱싱 흐름:** `data/` 문서 로드 → 파일명 기반 메타데이터 파싱 → 재귀 분할 → `nomic-embed-text` 배치 임베딩 → 로컬 `vectorstore/`(FAISS) 저장
- **질의응답 흐름:** 슬랙 `@봇` 멘션(스레드 `thread_ts` 기억 유지) → `LangGraph Supervisor` 경로 분류 (`rag` / `mcp` / `both` / `chat`) → `RAG 노드`(MMR 검색) 및/또는 `MCP 노드`(`finance_mcp_server.py` 도구 호출) → `Synthesize 노드`(한국어 요약 + 근거 출처 강제 부착) → 슬랙 동일 스레드 답변

## 범위 밖 (안 하는 것) ★
- 실시간 증권사 계좌 연동 및 자동 매수/매도 주문 실행
- 개인 맞춤형 투자 종목 추천 및 수익률 보장 리딩
- 원본 공시 문서(`data/`) 및 벡터 인덱스(`vectorstore/`)의 GitHub 저장소 업로드
