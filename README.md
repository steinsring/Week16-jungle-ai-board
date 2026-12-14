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

게시판 글을 검색해서 LLM 답변의 근거로 씁니다. 색인, 검색, 답변 생성 세 단계로 나눴습니다.

```
[색인]  게시글 ──▶ 문서로 변환 ──▶ 160토큰 chunk ──▶ embedding(문서 형식) ──▶ chunks 테이블 (pgvector)
[검색]  질문 ──▶ embedding(질문 형식) ──▶ cosine 유사도로 chunk 10개 ──▶ 글 단위로 묶어 5개
[생성]  1등 유사도 < 0.60 ? ──예──▶ "근거 부족" (LLM을 부르지 않음)
                          └─아니오─▶ 상위 chunk 5개를 context로 LLM 호출 ──▶ 답변 + 출처
```

여기서 **문서**는 검색 대상으로 저장해 두는 글(게시글을 자른 chunk)이고, **질문**(query)은 사용자가 검색할 때 입력하는 글입니다. 질문은 짧은 의문문이고 문서는 답이 들어 있는 긴 설명이라 생김새가 다릅니다. 이 차이를 embedding에서 어떻게 다루는지가 아래 "작업 지시" 항목입니다.

### 1. 색인 (`backend/app/chunking.py`, `embedding.py`, `index.py`)

**문서로 변환.** 제목, 태그, 본문, 댓글을 한 문서로 합칩니다.

```
제목: 문맥 교환(context switch) 비용에는 정확히 뭐가 드는 건가요?
태그: OS, 문맥교환, 스케줄링

(본문)

댓글:
- 레지스터 저장/복원 자체는 수백 나노초 수준으로 크지 않아요. 진짜 비용은 …
```

- **댓글을 넣는 이유:** 이 게시판은 질문 글의 답이 댓글에 달립니다. chunking 실험 질문 60개 중 10개(17%)는 답이 댓글에만 있었고, 댓글을 빼면 이 질문들은 근거 자체가 사라집니다.
- **댓글을 넣는 비용:** 게시글 83개 기준으로 댓글을 넣으면 토큰은 13,777에서 21,986으로(+60%), chunk는 135개에서 189개로(+40%) 늘어납니다. 무료 등급은 텍스트 하나가 요청 하나로 계산되어 비용은 chunk 수에 비례합니다. 전체 재색인 한 번이 189건으로 하루 한도(1,000건)의 약 19%이고, 글이나 댓글을 저장할 때는 그 글만 다시 만들어 보통 1~3건입니다. 이 정도면 근거를 잃는 것보다 싸다고 판단했습니다.

**chunk로 자르기.** tiktoken(`o200k_base`) 기준 160토큰 창으로 자르고 앞 창과 28토큰씩 겹칩니다. 겹치는 부분이 있어서 문장이 창 경계에서 잘려도 앞뒤 chunk 어딘가에는 온전히 남습니다. 여러 전략을 비교한 chunking 실험(`backend/experiments/chunking/`, 게시글 43개, 질문 60개)에서 이 전략(S6)이 Recall@3 1.000, MRR 0.991, Evidence@3 1.000으로 가장 좋았습니다. 1200~2100자 정리 글은 한 글 안에서 주제가 여러 번 바뀌어서, 통째로 넣으면 질문과 상관없는 부분까지 context에 들어갑니다.

**embedding 모델과 차원.** `gemini-embedding-2`를 768차원으로 씁니다(기본 3072).

- **줄여도 손실이 적은 근거:** 이 모델은 Matryoshka Representation Learning(MRL)으로 학습되었습니다. MRL은 벡터의 앞쪽 차원에 중요한 정보가 먼저 담기도록 학습시키는 방식이라, 뒤를 잘라 내도 앞부분만으로 의미가 대부분 유지됩니다. [Gemini API 문서](https://ai.google.dev/gemini-api/docs/embeddings)는 두 embedding 모델 모두 MRL로 학습되어 "품질 손실 없이" 작은 크기로 줄일 수 있다고 하고, 768, 1536, 3072를 권장합니다. 같은 문서의 차원별 MTEB 점수는 2048차원 68.16, 1536차원 68.17, 768차원 67.99, 512차원 67.55, 256차원 66.19입니다. 다만 이 표에는 어느 모델의 점수인지 적혀 있지 않습니다. 우리 데이터에서는 768차원으로 Recall@5 1.000이 나왔습니다(3072차원과 직접 비교하지는 않았습니다).
- **줄인 이유:** 저장 공간과 비교 계산이 1/4로 줄고, pgvector의 HNSW 인덱스 한도(2000차원) 안에 들어가 나중에 인덱스를 붙일 수 있습니다. gemini-embedding-2는 줄인 벡터를 자동으로 정규화해 줍니다.

**작업 지시(prefix).** 같은 모델에 넣는 글 앞에 역할을 적습니다.

| 역할 | 입력 형식 |
| --- | --- |
| 문서(게시글 chunk) | `title: none \| text: {chunk}` |
| 질문 | `task: question answering \| query: {질문}` |

- **무슨 뜻인가:** 이 모델은 같은 글이라도 "검색할 질문"으로 넣는지, "답이 들어 있는 문서"로 넣는지에 따라 다른 벡터를 만듭니다. 이전 모델(`gemini-embedding-001`)은 `task_type` 인자로 이것을 지정했는데, gemini-embedding-2는 `task_type`을 받지 않고 [입력 글 앞에 작업 지시를 쓰라고](https://ai.google.dev/gemini-api/docs/embeddings) 안내합니다.
- **왜 필요한가:** 질문과 그 답이 들어 있는 문서는 표현이 많이 다릅니다. 지시 없이 넣으면 "글의 생김새가 비슷한 것"끼리 가까워져서, 질문은 답이 들어 있는 문서보다 다른 질문과 더 가까워지기 쉽습니다. 모델은 "질문 형식으로 넣은 글"과 "그 질문에 답하는 문서 형식의 글"이 가까워지도록 학습되어 있어서, 형식을 맞춰 넣어야 이 학습이 쓰입니다(비대칭 검색). 그래서 Google 문서도 문서를 어떤 형식으로 넣었으면 질문도 그 짝 형식으로 넣으라고 합니다. 형식은 `embedding.py` 한 곳에서만 만듭니다.
- **우리 데이터에서 본 차이:** 중복 기준 실험(`backend/experiments/duplicate/`)에서 같은 초안 22개를 형식만 바꿔 넣었더니 유사도 분포가 크게 달라졌습니다. "같은 질문 / 주제만 같음 / 무관" 세 묶음이 겹치지 않고 갈린 것은 문서 형식뿐이었습니다. 새 글 초안을 기존 글과 비교하는 `detect_duplicate`는 문서와 문서를 비교하는 일이라 초안도 문서 형식으로 넣습니다.

**저장과 갱신.** `chunks(post_id, seq, text, embedding vector(768))` 테이블에 저장하고, 글을 지우면 chunk도 함께 지워집니다. 벡터 인덱스 없이 전체를 비교합니다. chunk가 189개라 1ms 안에 끝나고, 결과가 정확해서 유사도 기준을 믿고 정할 수 있습니다.

- 글이나 댓글을 저장하면 응답 뒤 백그라운드 작업(`BackgroundTasks`)이 그 글의 chunk만 다시 만듭니다. 새 embedding을 다 받은 뒤 기존 chunk를 바꾸므로 API가 실패해도 기존 색인과 글 저장은 그대로입니다.
- 전체 재색인은 `python -m app.index`입니다.
- 분당 한도(429)에 걸리면 65초 뒤 다시 보내고, 하루 한도에 걸리면 바로 멈춥니다(API는 503).

### 2. 검색 (`backend/app/retriever.py`)

질문을 질문 형식으로 embedding한 뒤, pgvector의 cosine 거리(`<=>`)로 가장 가까운 chunk 10개를 가져와 글 단위로 묶어 글 5개를 돌려줍니다. 글의 유사도는 그 글에서 가장 가까운 chunk의 유사도(1 − 거리)입니다.

- 여기서는 유사도 기준으로 거르지 않습니다. 같은 함수를 RAG 답변, 참고 게시글 목록, 중복 검사(`detect_duplicate`), Agent의 `rag_search`가 함께 쓰고, 판정은 쓰는 쪽에서 합니다.
- MMR, 다중 쿼리, 부모 문서 같은 기법은 넣지 않았습니다. 실험에서 검색 지표가 이미 1.000이라 고칠 약점이 측정되지 않았습니다. 같은 글의 chunk가 결과를 채우는 문제는 글 단위로 묶어 해결했습니다.

### 3. 답변 생성과 "근거 부족" (`backend/app/rag.py`)

"근거 부족"은 두 단계로 판정합니다.

1. **유사도 기준:** 1등 유사도가 `RAG_MIN_SIMILARITY`(0.60)보다 낮으면 LLM을 부르지 않고 근거 부족으로 답합니다. 실험에서 관련 글이 있는 질문은 최소 0.626, 관련 없는 질문은 최대 0.602였습니다. "확실히 무관한 질문"만 거르도록 낮게 잡았습니다.
2. **LLM 판단:** 주제는 같은데 답이 게시판에 없는 질문(예: "pintos 버퍼 캐시 구현")은 유사도가 높게 나와 기준으로 거를 수 없어서, LLM이 context를 보고 판단합니다.

LLM 호출은 이렇게 합니다.

- **context:** 유사도 상위 chunk 5개를 `[#글ID] 제목` 아래에 글별로 묶고, 한 글 안의 chunk는 원래 순서대로 놓습니다.
- **프롬프트 규칙:** context만 근거로 쓰고, 근거로 쓴 글은 `[#글ID]`로 표시하고, 주제가 비슷해도 답이 없으면 근거 부족으로 판정합니다.
- **구조화 출력:** `answer`, `insufficient`, `cited_post_ids`를 JSON schema로 받습니다. LLM이 근거 부족이라고 하면 쓴 답이 있어도 고정 문구로 바꾸고 출처를 비웁니다.
- **출처:** `cited_post_ids`와 본문의 `[#ID]`를 합치고 context에 없던 글 번호는 버립니다. 그래서 LLM이 지어낸 글 번호는 출처가 될 수 없습니다.
- **Raon 대비:** 같은 말을 반복하다 13만 토큰, 9분을 쓴 적이 있어 출력 상한(`CHAT_MAX_TOKENS`, 4096)과 60초 시간 제한을 두고, 실패하면 한 번 다시 부릅니다. 그래도 실패하면 API가 502를 돌려줍니다.

### 4. 평가 (`backend/experiments/rag_answer/`, 게시글 43개 기준)

Raon은 temperature가 1.0으로 고정이라 질문마다 세 번씩 돌렸습니다.

| 질문 | 결과 |
| --- | --- |
| 답이 없는 질문 28회 (다른 분야, 주제는 같지만 답이 없음) | 28회 모두 근거 부족으로 판정 |
| 답이 있는 질문 30회 | 27회 성공, 근거 부족 오판 0회. 실패 3회는 한 질문(H12)에서 Raon이 반복 출력에 빠진 경우 |

### 5. 지금의 판단과, 조건이 바뀌면 바꿀 것

지금 결정은 "게시글 수십~수백 개, 무료 embedding 한도, 추론형 채팅 모델(Raon)"이라는 조건에 맞춘 것입니다. 조건이 바뀌면 이렇게 바꿉니다.

| 바뀌는 조건 | 지금 | 바꿀 것 |
| --- | --- | --- |
| 글이 수천~수만 개로 늘어남 | 인덱스 없이 전체 비교 | pgvector HNSW 인덱스를 붙입니다(768차원이라 그대로 가능). 근사 검색이 되므로 유사도 기준(0.60, 0.85, 0.73)과 Recall@k를 다시 잽니다 |
| 댓글이 글마다 수십 개씩 달림 | 댓글 전부를 문서에 넣음 | 글 하나가 chunk 수십 개가 되어 비용이 늘고, 한 글의 chunk가 검색 결과를 독차지합니다. 댓글을 글 본문과 따로 색인하거나, 오래된 짧은 댓글은 빼거나, 글당 chunk 수에 상한을 둡니다 |
| embedding이 유료가 됨 | chunk 수만큼 요청 | 비용이 토큰 수에 비례하므로 overlap(28토큰)을 줄이거나 댓글 포함 범위를 다시 정합니다. 변경 감지(내용 해시)로 바뀐 chunk만 다시 embedding합니다 |
| embedding 모델, 차원, prefix를 바꿈 | gemini-embedding-2, 768, 문서/질문 형식 | 저장된 벡터와 섞어 쓸 수 없으므로 전체 재색인합니다. 유사도 분포가 달라지므로 `RAG_MIN_SIMILARITY`(0.60)와 중복 기준(0.85, 0.73)을 실험으로 다시 정합니다 |
| 글 형식이 바뀜 (마크다운 제목이 많은 긴 문서 등) | 160토큰 고정 창 | 제목·문단 경계를 따라 자르는 방식을 chunking 실험에 넣어 다시 비교합니다. 실험 코드는 전략만 추가하면 됩니다 |
| 함수명, 에러 메시지 같은 정확한 단어로 찾는 질문이 많아짐 | 벡터 검색만 | 단어 일치 검색(PostgreSQL 전문 검색이나 BM25)을 함께 쓰는 하이브리드 검색을 넣습니다. 지금은 Agent의 `search_posts`(ILIKE)가 이 역할을 나눠 맡습니다 |
| 놓치는 질문이 실제로 관찰됨 | MMR, 다중 쿼리, 리랭커 없음 | 놓친 사례를 평가 질문에 넣고, 다중 쿼리(질문을 여러 표현으로 바꿔 검색)나 리랭커를 붙여 그 사례가 고쳐지는지 잽니다 |
| 채팅 모델을 바꿈 (Gemini, Claude 등) | Raon: 출력 상한 4096, 재시도 1회 | 추론형이 아니면 출력 상한을 낮출 수 있습니다. 구조화 출력 지원 방식을 확인하고, `experiments/rag_answer`를 다시 돌려 근거 부족 판정이 유지되는지 봅니다 |
| 글 저장이 잦아짐 (동시 저장 많음) | FastAPI `BackgroundTasks`, 실패하면 로그만 | 서버가 재시작되면 작업이 사라지므로 작업 큐(재시도, 실패 기록)로 옮기고, 색인이 빠진 글을 찾아 다시 만드는 점검 작업을 둡니다 |
| 태그, 기간 같은 조건이 붙은 질문이 많아짐 | 리트리버에 필터 없음 | 리트리버에 태그·기간 필터 인자를 더합니다. 지금은 Agent가 `search_posts`로 조건 검색을 따로 합니다 |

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
