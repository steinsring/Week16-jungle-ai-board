# AI 게시판 도우미

정글 학습 게시판에 RAG, MCP, Agent를 붙여, 게시글 데이터가 AI 검색, 도구 호출, 에이전트 판단에 어떻게 쓰이는지 직접 구현해 보는 프로젝트입니다.

> 진행 중입니다. 게시판, RAG 질의응답, MCP tool까지 동작합니다. Agent와 "AI로 점검"은 구현 중입니다. 설계 결정은 [docs/decisions.md](docs/decisions.md)에 있습니다.

## 사용 기술

| 영역 | 기술 |
| --- | --- |
| 프론트엔드 | React, Vite, TypeScript, React Router, Tailwind CSS, shadcn/ui |
| 백엔드 | FastAPI, SQLAlchemy 2.0, Python 3.14 (`uv`) |
| 데이터베이스 | PostgreSQL 18 + pgvector (Docker) |
| AI | LangChain, LangGraph. 채팅은 Raon 또는 Gemini, embedding은 Gemini (설정으로 교체 가능) |

## 실행 방법

필요한 것: Docker, [uv](https://docs.astral.sh/uv/), Node.js

```bash
./dev.sh
```

DB 실행, `.env` 생성, 의존성 설치, seed 적재(DB가 비어 있을 때만), RAG 색인(색인이 비어 있을 때만), 백엔드와 프론트엔드 실행까지 한 번에 합니다. 실행되면 http://localhost:5173 으로 접속합니다. Ctrl+C를 누르면 두 서버가 함께 꺼지고, DB 컨테이너는 남습니다(`docker compose down`으로 끕니다). 처음 실행하면 `backend/.env`가 만들어지니 API 키를 채워 주세요.

<details>
<summary>하나씩 따로 실행하기</summary>

```bash
# 1. DB 실행 (localhost:5433)
docker compose up -d

# 2. 백엔드 (localhost:8000)
cd backend
cp .env.example .env          # API 키 입력
uv sync
uv run python -m app.seed     # 게시글 43개 적재 (--reset: 전부 지우고 다시)
uv run python -m app.index    # 게시글을 chunk로 잘라 embedding해 저장 (embedding API 키 필요)
uv run uvicorn app.main:app --reload

# 3. 프론트엔드 (localhost:5173, /api는 백엔드로 프록시)
cd frontend
npm install
npm run dev
```

</details>

글이나 댓글을 저장하면 그 글은 자동으로 다시 색인됩니다. embedding 모델을 바꿨거나 색인이 빠졌으면 `cd backend && uv run python -m app.index`로 전부 다시 만듭니다.

LLM 연결 확인: `cd backend && uv run python -m app.check_llm`

MCP tool 확인: `cd backend && uv run python -m app.mcp_demo` (MCP 서버를 stdio로 띄워 tool 4개와 오류 응답을 차례로 부릅니다)

API 테스트: `cd backend && uv run pytest` (Docker의 `board_test` DB를 씁니다)

### 환경 변수 (`backend/.env`)

| 이름 | 설명 | 기본값 |
| --- | --- | --- |
| `DATABASE_URL` | PostgreSQL 접속 주소 | `postgresql+psycopg://board:board@localhost:5433/board` |
| `CHAT_PROVIDER` | 채팅 모델의 LangChain 통합 이름. `google_genai`, `openai`, `anthropic` 등 | `google_genai` |
| `CHAT_MODEL` | 채팅 모델 이름 | `gemini-flash-latest` |
| `CHAT_API_KEY` | 채팅 모델 API 키. 비우면 제공자 기본 환경변수(`GOOGLE_API_KEY` 등)를 씁니다 | |
| `CHAT_BASE_URL` | OpenAI 호환 API 주소. 예: Raon `https://raon-api.krafton.ai/v1` | |
| `CHAT_MAX_TOKENS` | 응답 한 번의 출력 토큰 상한(추론 토큰 포함). 모델이 같은 말을 반복할 때 끊습니다 | `2048` |
| `CHAT_TIMEOUT_SECONDS` | 채팅 모델 요청 시간 제한(초) | `60` |
| `EMBEDDING_PROVIDER` | embedding 모델의 LangChain 통합 이름 | `google_genai` |
| `EMBEDDING_MODEL` | embedding 모델 이름 | `gemini-embedding-2` |
| `EMBEDDING_API_KEY` | embedding 모델 API 키 | |
| `EMBEDDING_BASE_URL` | OpenAI 호환 API 주소 | |
| `EMBEDDING_DIMENSIONS` | 벡터 차원. 바꾸면 저장된 벡터를 모두 다시 만들어야 합니다 | `768` |
| `RAG_MIN_SIMILARITY` | 검색 1등의 cosine 유사도가 이보다 낮으면 LLM을 부르지 않고 "근거 부족"으로 답합니다 | `0.60` |
| `LANGSMITH_TRACING` | `true`면 LLM 호출과 Agent 단계를 [LangSmith](https://smith.langchain.com)로 추적합니다 (선택) | `false` |
| `LANGSMITH_API_KEY` | LangSmith API 키. 비어 있으면 추적을 켜지 않습니다 | |
| `LANGSMITH_PROJECT` | LangSmith에서 트레이스를 모아 볼 프로젝트 이름 | `krafton-jungle-ai-board` |

`PROVIDER`는 회사 이름이 아니라 통신 방식입니다. Raon처럼 OpenAI 형식을 따르는 서비스는 `openai`에 `BASE_URL`을 함께 줍니다. Anthropic은 `uv add langchain-anthropic`으로 통합 패키지를 추가합니다.


## 웹 화면

| 화면 | 경로 | 상태 |
| --- | --- | --- |
| 게시글 목록 | `/` | 제목, 작성자, 태그, 작성일, 댓글 수 |
| 게시글 상세 | `/posts/:id` | 본문, 댓글, 댓글 작성. AI 요약 버튼은 Agent 구현 후 연결 |
| 게시글 작성 | `/new` | 제목, 본문, 태그, 작성자. "AI로 점검"은 Agent 구현 후 연결 |
| AI 도우미 | `/assistant` | 질문 입력, 답변(본문의 `[#ID]`는 게시글 링크), 참고 게시글 목록. 근거가 없으면 "근거 부족"을 보여 줍니다. "검색된 글"을 펼치면 검색된 글과 유사도, 답에 쓰였는지를 볼 수 있습니다 |

## API 목록

| Method | Path | 역할 | 상태 |
| --- | --- | --- | --- |
| GET | `/api/posts` | 게시글 목록 조회 | ✅ |
| GET | `/api/posts/<id>` | 게시글 상세 조회 | ✅ |
| POST | `/api/posts` | 게시글 작성 | ✅ |
| POST | `/api/posts/<id>/comments` | 댓글 작성 | ✅ |
| POST | `/api/rag/ask` | 게시판 데이터 기반 질문 답변. 답변, 근거 부족 여부, 참고 게시글, 검색된 글과 유사도를 돌려줍니다 | ✅ |
| POST | `/api/agent/run` | 자연어 요청을 받아 Agent 실행 | 예정 |

FastAPI 자동 문서: http://localhost:8000/docs

## 데이터 구조

```
posts (id, title, body, author, created_at)
comments (id, post_id → posts, author, body, created_at)
tags (id, name UNIQUE)
post_tags (post_id → posts, tag_id → tags)
agent_runs (id, request, request_type, final_answer, status, created_at, finished_at)
tool_calls (id, run_id → agent_runs, tool_name, input JSONB, output JSONB, error, duration_ms, created_at)
```

Seed 데이터(`backend/seed/posts.json`)는 2026년 11월 9일부터 12월 10일까지 5주 동안 쓰인 게시글 43개와 댓글 85개입니다. 주차별 주제는 알고리즘 → 자료구조·malloc → 네트워크·웹서버 → OS·pintos → RAG·MCP·Agent 순이고, 통합 시나리오를 위한 문맥 교환 관련 글과 논쟁이 붙은 댓글 스레드, chunking 실험을 위한 1200~2100자 정리 글 5개(한 글 안에서 주제가 여러 번 바뀜)도 들어 있습니다.

## RAG 구현 방식

작성 예정

## MCP tool 목록

공식 Python SDK(`mcp`)로 만든 MCP 서버입니다(`backend/app/mcp_server.py`). tool은 DB 조회와 벡터 검색만 하고 LLM은 부르지 않습니다. 요약이나 제목 개선은 Agent가 tool 결과를 보고 합니다.

| tool | 입력 | 결과 |
| --- | --- | --- |
| `search_posts` | `keyword`, `tag`, `since`, `until`(YYYY-MM-DD, 한국 시간), `limit`(1~20) | 조건에 맞는 글 수와 최신순 글 목록(제목, 태그, 댓글 수, 키워드 주변 snippet). 키워드는 제목·본문·태그 부분 일치 |
| `get_post` | `post_id`(1 이상) | 글의 제목, 본문, 태그, 작성자, 작성일, 댓글 전체 |
| `detect_duplicate` | 초안 `title`, `body`, `limit`(1~10) | 중복 가능성 `high`/`possible`/`low`, 1등 유사도, 비슷한 글 목록(유사도, 가장 비슷한 부분) |
| `suggest_tags` | 초안 `title`, `body`, `limit`(1~10) | 게시판에 있는 태그 중 추천 태그와 점수, 근거(초안에 나왔는지, 어느 비슷한 글에 달렸는지) |

- **입력 검증:** 인자의 타입과 범위가 tool의 JSON schema가 되고, SDK가 함수를 부르기 전에 검사합니다.
- **오류 응답:** MCP 표준 `isError` 결과로 `[코드] 이유`를 돌려줍니다. 코드는 `not_found`, `invalid_input`, `embedding_quota`, `embedding_unavailable`입니다. 예: `[not_found] 게시글 9999이(가) 없습니다.`
- **호출 로그:** 모든 호출(검증 실패 포함)을 `tool_calls` 테이블에 입력, 출력, 오류, 걸린 시간과 함께 남깁니다. Agent가 부르면 `run_id`로 실행 기록과 묶입니다.
- **중복 판정 기준:** 1등 유사도 0.85 이상이면 high, 0.73 이상이면 possible입니다. 초안 22개로 잰 실험(`backend/experiments/duplicate/results.md`)에서 같은 질문은 0.872 이상, 주제만 같은 글은 0.740~0.835, 무관한 글은 0.716 이하였습니다.

외부 MCP 클라이언트에 연결하기 (저장소 루트에서):

```bash
# Claude Code
claude mcp add jungle-board -- uv --directory "$PWD/backend" run python -m app.mcp_server
# MCP Inspector (브라우저에서 tool을 직접 호출)
npx @modelcontextprotocol/inspector uv --directory backend run python -m app.mcp_server
```

## Agent 처리 흐름

작성 예정

## 통합 시나리오 실행 결과

작성 예정

## 테스트 질문 5개와 결과

작성 예정

## 구현하며 배운 점

작성 예정

## 한계점과 개선 아이디어

작성 예정
