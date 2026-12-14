# AI 게시판 도우미

정글 학습 게시판에 RAG, MCP, Agent를 붙여, 게시글 데이터가 AI 검색, 도구 호출, 에이전트 판단에 어떻게 쓰이는지 직접 구현해 보는 프로젝트입니다.

> 게시판, RAG 질의응답, MCP tool, Agent와 "AI로 점검"까지 동작합니다. 남은 것은 README의 결과 정리입니다. 설계 결정은 [docs/decisions.md](docs/decisions.md)에 있습니다.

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
uv run python -m app.seed     # 게시글 83개 적재 (--reset: 전부 지우고 다시)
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

MCP tool 확인: `cd backend && uv run python -m app.mcp_demo` (MCP 서버를 stdio로 띄워 tool과 오류 응답을 차례로 부릅니다)

API 테스트: `cd backend && uv run pytest` (Docker의 `board_test` DB를 씁니다)

### 환경 변수 (`backend/.env`)

| 이름 | 설명 | 기본값 |
| --- | --- | --- |
| `DATABASE_URL` | PostgreSQL 접속 주소 | `postgresql+psycopg://board:board@localhost:5433/board` |
| `CHAT_PROVIDER` | 채팅 모델의 LangChain 통합 이름. `google_genai`, `openai`, `anthropic` 등 | `google_genai` |
| `CHAT_MODEL` | 채팅 모델 이름 | `gemini-flash-latest` |
| `CHAT_API_KEY` | 채팅 모델 API 키. 비우면 제공자 기본 환경변수(`GOOGLE_API_KEY` 등)를 씁니다 | |
| `CHAT_BASE_URL` | OpenAI 호환 API 주소. 예: Raon `https://raon-api.krafton.ai/v1` | |
| `CHAT_MAX_TOKENS` | 응답 한 번의 출력 토큰 상한(추론 토큰 포함). 모델이 같은 말을 반복할 때 끊습니다 | `4096` |
| `CHAT_TIMEOUT_SECONDS` | 채팅 모델 요청 시간 제한(초) | `60` |
| `EMBEDDING_PROVIDER` | embedding 모델의 LangChain 통합 이름 | `google_genai` |
| `EMBEDDING_MODEL` | embedding 모델 이름 | `gemini-embedding-2` |
| `EMBEDDING_API_KEY` | embedding 모델 API 키 | |
| `EMBEDDING_BASE_URL` | OpenAI 호환 API 주소 | |
| `EMBEDDING_DIMENSIONS` | 벡터 차원. 바꾸면 저장된 벡터를 모두 다시 만들어야 합니다 | `768` |
| `RAG_MIN_SIMILARITY` | 검색 1등의 cosine 유사도가 이보다 낮으면 LLM을 부르지 않고 "근거 부족"으로 답합니다 | `0.60` |
| `AGENT_FINAL_REASONING_EFFORT` | Agent 최종 답변의 추론 강도. OpenAI 호환 추론 모델(Raon)에만 넘깁니다. 기본 강도에서는 보이지 않는 추론에 출력 토큰을 다 써 답이 비거나 잘리는 일이 있었습니다 | `low` |
| `LANGSMITH_TRACING` | `true`면 LLM 호출과 Agent 단계를 [LangSmith](https://smith.langchain.com)로 추적합니다 (선택) | `false` |
| `LANGSMITH_API_KEY` | LangSmith API 키. 비어 있으면 추적을 켜지 않습니다 | |
| `LANGSMITH_PROJECT` | LangSmith에서 트레이스를 모아 볼 프로젝트 이름 | `krafton-jungle-ai-board` |

`PROVIDER`는 회사 이름이 아니라 통신 방식입니다. Raon처럼 OpenAI 형식을 따르는 서비스는 `openai`에 `BASE_URL`을 함께 줍니다. Anthropic은 `uv add langchain-anthropic`으로 통합 패키지를 추가합니다.


## 웹 화면

| 화면 | 경로 | 상태 |
| --- | --- | --- |
| 게시글 목록 | `/` | 제목, 작성자, 태그, 작성일, 댓글 수 |
| 게시글 상세 | `/posts/:id` | 본문, 댓글, 댓글 작성. "AI 요약"을 누르면 Agent가 글과 댓글을 읽고 흐름을 정리합니다 |
| 게시글 작성 | `/new` | 제목, 본문, 태그, 작성자. "AI로 점검"을 누르면 Agent가 중복 가능성, 새 글/댓글 제안, 개선된 제목과 추천 태그([적용]), 관련 게시글을 보여 줍니다 |
| AI 도우미 | `/assistant` | "RAG 질문" 탭: 질문 입력, 답변(본문의 `[#ID]`는 게시글 링크), 참고 게시글 목록. 근거가 없으면 "근거 부족"을 보여 줍니다. "검색된 글"을 펼치면 검색된 글과 유사도, 답에 쓰였는지를 볼 수 있습니다. "Agent 요청" 탭: 자유 요청을 Agent가 분류하고 tool을 골라 처리합니다 |

Agent를 부르는 화면은 모두 실행 단계(분류, 라운드별 tool 선택, tool 결과, 차단, 한도)를 도착하는 대로 보여 주고, 끝나면 사용한 tool, 실패한 tool과 이유, 알림을 보여 줍니다.

## API 목록

| Method | Path | 역할 | 상태 |
| --- | --- | --- | --- |
| GET | `/api/posts` | 게시글 목록 조회 | ✅ |
| GET | `/api/posts/<id>` | 게시글 상세 조회 | ✅ |
| POST | `/api/posts` | 게시글 작성 | ✅ |
| POST | `/api/posts/<id>/comments` | 댓글 작성 | ✅ |
| POST | `/api/rag/ask` | 게시판 데이터 기반 질문 답변. 답변, 근거 부족 여부, 참고 게시글, 검색된 글과 유사도를 돌려줍니다 | ✅ |
| POST | `/api/agent/run` | 자연어 요청(`request`, 화면이 정할 때는 `request_type`)을 받아 Agent를 실행하고, 단계 이벤트를 SSE(`text/event-stream`)로 보냅니다 | ✅ |
| GET | `/api/agent/runs/<id>` | 저장된 Agent 실행 기록(요청, 유형, 단계, 최종 결과, MCP tool 호출 로그) | ✅ |

FastAPI 자동 문서: http://localhost:8000/docs

## 데이터 구조

```
posts (id, title, body, author, created_at)
comments (id, post_id → posts, author, body, created_at)
tags (id, name UNIQUE)
post_tags (post_id → posts, tag_id → tags)
chunks (id, post_id → posts, seq, text, embedding vector(768))
agent_runs (id, request, request_type, final_answer, status, steps JSONB, result JSONB, created_at, finished_at)
tool_calls (id, run_id → agent_runs, tool_name, input JSONB, output JSONB, error, duration_ms, created_at)
```

Seed 데이터(`backend/seed/posts.json`)는 2026년 11월 9일부터 12월 14일까지 6주 동안 쓰인 게시글 83개와 댓글 210개입니다(작성자 26명). 주차별 주제는 알고리즘 → 자료구조·malloc → 네트워크·웹서버 → OS·pintos → RAG·MCP·Agent → 발표 준비·팀 빌딩 순입니다. 들어 있는 것:

- 글 형식: 질문, 정리 글, 회고, 공지, 버그 해결 후기, 자료 공유, 잡담
- 댓글 흐름: 댓글 없는 미해결 질문, 작성자의 "해결했습니다" 후기, 틀린 답을 바로잡는 정정, 6~8개짜리 토론, 논쟁이 붙은 스레드
- 시연용 글: 통합 시나리오를 위한 문맥 교환 관련 글, 기존 글과 거의 같은 질문을 다시 올린 글 5개(#46, #50, #57, #63, #67), 이번 주(12월 14일) 글
- chunking 실험을 위한 1200~2100자 정리 글 5개(한 글 안에서 주제가 여러 번 바뀜)

seed는 파일 순서대로 번호를 매깁니다. 처음 43개(#1~#43)로 chunking, RAG 답변 실험을 했고, 나머지 40개는 2026-12-14에 더했습니다.

## RAG 구현 방식

작성 예정

## MCP tool 목록

공식 Python SDK(`mcp`)로 만든 MCP 서버입니다(`backend/app/mcp_server.py`). tool은 DB 조회와 벡터 검색만 하고 LLM은 부르지 않습니다. 요약이나 제목 개선은 Agent가 tool 결과를 보고 합니다.

| tool | 입력 | 결과 |
| --- | --- | --- |
| `search_posts` | `keyword`, `tag`, `since`, `until`(YYYY-MM-DD, 한국 시간), `limit`(1~20) | 조건에 맞는 글 수와 최신순 글 목록(제목, 태그, 댓글 수, 키워드 주변 snippet). 키워드는 제목·본문·태그 부분 일치 |
| `get_post` | `post_id`(1 이상) | 글의 제목, 본문, 태그, 작성자, 작성일, 댓글 전체 |
| `rag_search` | `question`, `limit`(1~10) | 질문과 의미가 가까운 글과 원문 조각(chunk), 유사도. 1등 유사도가 `RAG_MIN_SIMILARITY`보다 낮으면 `below_threshold: true` |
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

LangGraph `StateGraph`로 직접 설계했습니다(`backend/app/agent.py`). tool은 MCP 서버에 in-memory MCP 클라이언트로 붙어 `tools/list`로 받고 `tools/call`로 부릅니다.

```
classify ──▶ decide ──(tool을 골랐다)──▶ act ──▶ decide …
               └──(충분하다 / 한도)──▶ finalize ──▶ 끝
```

| 단계 | 하는 일 |
| --- | --- |
| 요청 이해 (`classify`) | 요청을 6개 유형 중 하나로 분류합니다(LLM 구조화 출력). "AI로 점검", "AI 요약"처럼 화면이 목적을 아는 버튼은 유형을 넘기고 분류를 건너뜁니다. 어느 유형에도 맞지 않으면 게시판 질문으로 처리합니다 |
| 작업 판단과 tool 선택 (`decide`) | LLM이 그 유형에 허락된 tool 중에서 부를 것을 고릅니다. 첫 라운드는 tool 호출을 강제합니다(`tool_choice="required"`). tool을 더 부르지 않기로 하면 최종 답변으로 갑니다 |
| tool 실행과 결과 확인 (`act`) | 고른 tool을 MCP로 부르고 결과를 LLM에게 돌려줍니다. 실패하면 `[코드] 이유`를 그대로 돌려줘 LLM이 인자를 고치거나 다른 tool을 쓰게 합니다 |
| 최종 답변 (`finalize`) | 모은 tool 결과만 근거로 답합니다. "중복 글 확인"은 구조화 출력(중복 가능성, 관련 글, 댓글 대상 글, 개선된 제목, 추천 태그)입니다 |

| 유형 | 예시 | 쓸 수 있는 tool |
| --- | --- | --- |
| 게시판 질문 답변 | "프로세스와 스레드 차이를 설명한 글을 찾아줘" | `rag_search`, `search_posts`, `get_post` |
| 중복 글 확인 | "이 질문을 새 글로 올려도 될까?" ("AI로 점검") | `detect_duplicate`, `get_post`, `suggest_tags`, `search_posts` |
| 글쓰기 보조 | "제목과 태그를 추천해줘" | `suggest_tags`, `detect_duplicate`, `search_posts`, `get_post` |
| 댓글 요약 | "이 게시글 댓글 흐름을 정리해줘" ("AI 요약") | `get_post`, `search_posts` |
| 운영자 보조 | "논쟁이 심한 댓글이 있는지 봐줘" | `search_posts`, `get_post` |
| 주간 리포트 | "이번 주 많이 나온 주제를 알려줘" | `search_posts`, `get_post` |

과제의 필수 항목은 이렇게 지킵니다.

- **최대 반복:** LLM이 tool을 고르는 라운드는 5번, 실제 tool 호출은 모두 합쳐 10개까지입니다. 닿으면 모은 정보로 답하고 "반복 한도에 닿았다"는 알림을 붙입니다.
- **같은 tool 무한 반복 방지:** 같은 tool을 같은 인자로 다시 부르면 실행하지 않고 "앞 결과를 써라"를 돌려줍니다. 같은 tool은 한 실행에서 3번까지만 부를 수 있고, 넘으면 tool 목록에서 뺍니다.
- **tool 실패 반영:** 실패한 tool과 이유는 최종 답변 LLM에게 전달되고, 응답의 `failures`에도 코드가 붙입니다.
- **사용한 tool 목록:** 응답의 `tools_used`(tool별 호출 수와 실패 수)를 실행 기록에서 코드가 만듭니다. LLM 출력에 맡기지 않습니다.
- **실행 과정 로그:** 단계 이벤트를 `agent_runs.steps`에 저장하고, MCP까지 간 호출은 `tool_calls`에 `run_id`로 묶여 남습니다. `GET /api/agent/runs/<id>`로 볼 수 있습니다.
- **LLM이 지어낸 글 번호:** tool 결과에 나온 글만 `[#ID]` 링크가 됩니다. "AI로 점검"의 관련 글과 댓글 대상 글도 tool 결과에 있는 글만 남깁니다.

## 통합 시나리오 실행 결과

작성 예정

## 테스트 질문 5개와 결과

작성 예정

## 구현하며 배운 점

작성 예정

## 한계점과 개선 아이디어

작성 예정
