# 미국 주식 공시·어닝콜 분석 RAG + MCP 슬랙 봇

## 1. 목적
방대한 영문 미국 기업 분기 보고서(SEC 10-Q)와 어닝콜 자료를 투자자가 직접 일일이 읽지 않고도, 슬랙 채널에서 한국어로 핵심 리스크·실적 요인을 질문하고 출처 근거와 실시간 시세·환율까지 한 번에 확인할 수 있도록 돕는 연구 보조 봇입니다.

## 2. 기능
- **RAG 기반 공시/어닝콜 질의응답 및 스레드 기억:** 슬랙에서 `@봇`을 멘션해 질문하면 동일 스레드에 출처(`source`, `ticker`, `quarter`, `chunk_id`)와 함께 답변하며, 같은 스레드 내에서 *"그럼 그거의 리스크는?"*처럼 이어 묻는 대화를 기억합니다.
  - 예시 질문 1: `@봇 AAPL 최근 10-Q 보고서에서 주요 매출 부문과 위험 요인 요약해줘`
  - 예시 질문 2 (이어 묻기): `@봇 그럼 그중에서 환율 변동과 관련된 내용은 뭐야?`
- **MCP 서버 기반 실시간 금융 도구 호출:** `finance_mcp_server.py`를 통해 현재 주가(`get_stock_quote`), 원/달러 환율(`get_usd_krw_rate`), 최신 금융 뉴스(`search_financial_news`)를 실시간으로 조회합니다.
  - 예시 질문 3: `@봇 MSFT 현재 주가랑 원달러 환율 알려줘`
- **자동 수집 및 실시간 파일 학습:** `auto_ingest.py`로 SEC 10-Q 공시를 자동 정제·인덱싱하며, 슬랙 채널에 PDF/MD/TXT 파일을 드래그 앤 드롭하면 즉시 벡터 DB에 추가 학습합니다.

## 3. 사용 모델과 선택 근거 ★
- **생성 및 라우팅·도구 호출 모델:** `llama3.2:3b` (Ollama 로컬 구동)
- **임베딩 모델:** `nomic-embed-text` (Ollama 로컬 구동)
- **선택 근거:** 4주차 모델 비교표 기준, 로컬 GPU(VRAM 8GB) 환경에서 외부 API 과금 없이 공시 전문을 처리할 수 있으며, `llama3.2:3b`는 경량 모델이면서도 MCP 도구 호출(Tool Calling)과 한국어 요약을 안정적으로 지원합니다.
- **VRAM 계산:** `llama3.2:3b` (약 2.0~3.5GB) + `nomic-embed-text` (약 0.3~1.0GB) = 총 약 **3.0~4.5GB** → 실습실 PC **8GB VRAM 이내** 안정 구동 ✅

## 4. 사용 스택
- **Slack 연동:** `slack-bolt` (Socket Mode, `app_mention` 및 `file_shared` 이벤트 처리, `thread_ts` 스레드 답변 및 대화 기억)
- **RAG 파이프라인:** `PyPDFLoader`, `TextLoader`, `RecursiveCharacterTextSplitter`, `FAISS` (MMR 검색 전략 적용)
- **LangGraph 워크플로우:** `StateGraph` + `MemorySaver` 체크포인터 구성
  - `supervisor` 노드: 질문 의도와 이전 대화 맥락을 분석해 `rag` / `mcp` / `both` / `chat` 4개 경로로 조건부 분기
  - `rag` 노드: 후속 질문 쿼리 재작성 후 FAISS 벡터 DB에서 상위 4개 청크와 메타데이터 추출
  - `mcp` 노드: `stdio` 기반 MCP 클라이언트로 `finance_mcp_server.py`에 연결해 `create_react_agent`로 도구 실행
  - `synthesize` 노드: 검색 문맥과 도구 결과를 통합해 한국어 답변 생성 및 하단 출처 근거 블록 부착
- **MCP 서버:** `FastMCP` (`finance_mcp_server.py` — `get_stock_quote`, `get_usd_krw_rate`, `search_financial_news` 3종 도구 제공)

## 5. 실행 방법
```bash
# 1. 가상환경 생성 및 활성화 (Windows PowerShell 기준)
python -m venv venv
.\venv\Scripts\Activate.ps1
# (Git Bash 사용 시: source venv/Scripts/activate)

# 2. 필수 패키지 설치
pip install -r requirements.txt

# 3. Ollama 서버 실행 및 모델 다운로드
ollama serve
ollama pull llama3.2:3b
ollama pull nomic-embed-text

# 4. 환경변수 설정 (.env.example을 복사해 .env 생성 후 실제 토큰 입력)
cp .env.example .env

# 5. 데이터 분할 및 메타데이터 확인 (--show) 후 벡터 인덱스 구축
python auto_ingest.py --show
python auto_ingest.py

# 6. 터미널 단독 실행 테스트 (RAG + MCP 동작 확인)
python graph_builder.py

# 7. 슬랙 봇 실행
python slack_bot.py
```

## 6. 한계와 개선 방향
- **실측한 실패 사례 (한계):**
  1. **수치 비교·집계 질문의 생성 오류:** 10-Q 본문 내 표(Table) 텍스트가 정제 과정에서 공백으로 일렬화되면서, *"AAPL의 전년 동기 대비 R&D 비용 증감액이 정확히 얼마야?"*라는 질문에 근거 청크는 올바르게 검색했으나 `llama3.2:3b` 모델이 인접한 다른 연도 숫자를 잘못 매칭하여 답하는 **생성(Generation) 오류**가 발생함.
  2. **모호한 줄임말 검색 누락:** *"마소 클라우드 실적 어때?"*처럼 한글 줄임말('마소')로만 질문할 경우, 영문 원문(`Microsoft`, `Azure`)과의 임베딩 유사도가 낮아 관련 청크를 놓치는 **검색(Retrieval) 한계**가 확인됨.
- **개선 방향:**
  - SEC 공시 파싱 시 재무제표 표 구조를 Markdown 테이블 형태로 보존하는 전처리기를 적용하고, 질문 내 한글 기업명/줄임말을 영문 티커(`MSFT`)로 사전 매핑하는 쿼리 확장(Query Expansion) 프롬프트를 보강할 예정.

## 7. 테스트표 (실측 검증 결과)
| # | 질문 | 종류 | 봇의 답 (한 줄 요약) | 근거 (봇이 보여 준 것) | 맞나 (O/X) | 메모 |
| :---: | :--- | :---: | :--- | :--- | :---: | :--- |
| 1 | AAPL 최근 10-Q 보고서에서 주요 위험 요인 요약해줘 | 표준 | 거시경제 불확실성, 공급망 집중, 글로벌 규제 및 환율 변동 등을 주요 리스크로 명시함 | `AAPL_2026_Q1_10Q.txt (ticker=AAPL, quarter=2026_Q1, p.1, chunk=14)` 등 | O | 원문 Risk Factors 내용과 일치하며 근거 출처 정상 출력 |
| 2 | 애플 이번 분기 법적 소송이나 규제 이슈 뭐 있어? | 구어체/변형 | 반독점 규제 조사 및 앱스토어 관련 진행 중인 법적 절차 내용을 요약해 답변함 | `AAPL_2026_Q1_10Q.txt (ticker=AAPL, quarter=2026_Q1, p.1, chunk=42)` | O | 구어체 질문에도 관련 청크 정상 검색 |
| 3 | 그럼 그거 때문에 회사 재무에 어떤 영향이 있대? | 이어 묻기 | 소송 결과에 따라 중대한 불리한 영향(material adverse effect)이 발생할 수 있으나 현 시점 추정은 어렵다고 답함 | `AAPL_2026_Q1_10Q.txt (ticker=AAPL, quarter=2026_Q1, p.1, chunk=43)` | O | 동일 스레드(`thread_ts`)의 앞선 소송 맥락을 이어받아 정상 답변 |
| 4 | MSFT의 최근 분기 R&D 비용이 전년 대비 정확히 몇 달러 증가했어? | 표준 (수치) | R&D 비용 증가 추세는 설명했으나 표의 인접 연도 수치를 혼동하여 잘못된 달러 수치를 제시함 | `MSFT_2026_Q1_10Q.txt (ticker=MSFT, quarter=2026_Q1, p.1, chunk=88)` | X | 근거 청크는 맞으나 표 텍스트 일렬화로 인한 **생성 문제** (6번 한계에 기록) |
| 5 | 삼성전자 2026년 1분기 반도체 영업이익 알려줘 | 자료에 없는 것 | "제공된 자료에서 해당 내용을 찾지 못했습니다."라고 답변함 | (근거 출력 없음) | O | 인덱스(AAPL, MSFT)에 없는 자료에 대해 환각 없이 거절 성공 |
