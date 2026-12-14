# AI 게시판 도우미

정글 학습 게시판에 RAG, MCP, Agent를 붙여, 게시글 데이터가 AI 검색, 도구 호출, 에이전트 판단에 어떻게 쓰이는지 직접 구현해 보는 프로젝트다.

> 게시판, RAG 질의응답, MCP tool, Agent와 "AI로 점검"까지 동작한다. 남은 것은 README의 결과 정리다. 설계 결정은 [docs/decisions.md](docs/decisions.md)에 있다.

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

DB 실행, `.env` 생성, 의존성 설치, seed 적재(DB가 비어 있을 때만), RAG 색인(색인이 비어 있을 때만), 백엔드와 프론트엔드 실행까지 한 번에 한다. 실행되면 http://localhost:5173 으로 접속한다. Ctrl+C를 누르면 두 서버가 함께 꺼지고 DB 컨테이너는 남는다(`docker compose down`으로 끈다). 처음 실행하면 `backend/.env`가 만들어지므로 API 키를 채워야 한다.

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

글이나 댓글을 저장하면 그 글은 자동으로 다시 색인된다. embedding 모델을 바꿨거나 색인이 빠졌으면 `cd backend && uv run python -m app.index`로 전부 다시 만든다.

LLM 연결 확인: `cd backend && uv run python -m app.check_llm`

MCP tool 확인: `cd backend && uv run python -m app.mcp_demo` (MCP 서버를 stdio로 띄워 tool과 오류 응답을 차례로 부른다)

API 테스트: `cd backend && uv run pytest` (Docker의 `board_test` DB를 쓴다)

### 환경 변수 (`backend/.env`)

| 이름 | 설명 | 기본값 |
| --- | --- | --- |
| `DATABASE_URL` | PostgreSQL 접속 주소 | `postgresql+psycopg://board:board@localhost:5433/board` |
| `CHAT_PROVIDER` | 채팅 모델의 LangChain 통합 이름. `google_genai`, `openai`, `anthropic` 등 | `google_genai` |
| `CHAT_MODEL` | 채팅 모델 이름 | `gemini-flash-latest` |
| `CHAT_API_KEY` | 채팅 모델 API 키. 비우면 제공자 기본 환경변수(`GOOGLE_API_KEY` 등)를 쓴다 | |
| `CHAT_BASE_URL` | OpenAI 호환 API 주소. 예: Raon `https://raon-api.krafton.ai/v1` | |
| `CHAT_MAX_TOKENS` | 응답 한 번의 출력 토큰 상한(추론 토큰 포함). 모델이 같은 말을 반복할 때 끊는다 | `4096` |
| `CHAT_TIMEOUT_SECONDS` | 채팅 모델 요청 시간 제한(초) | `60` |
| `EMBEDDING_PROVIDER` | embedding 모델의 LangChain 통합 이름 | `google_genai` |
| `EMBEDDING_MODEL` | embedding 모델 이름 | `gemini-embedding-2` |
| `EMBEDDING_API_KEY` | embedding 모델 API 키 | |
| `EMBEDDING_BASE_URL` | OpenAI 호환 API 주소 | |
| `EMBEDDING_DIMENSIONS` | 벡터 차원. 바꾸면 저장된 벡터를 모두 다시 만들어야 한다 | `768` |
| `RAG_MIN_SIMILARITY` | 검색 1등의 cosine 유사도가 이보다 낮으면 LLM을 부르지 않고 "근거 부족"으로 답한다 | `0.60` |
| `AGENT_FINAL_REASONING_EFFORT` | Agent 최종 답변의 추론 강도. OpenAI 호환 추론 모델(Raon)에만 넘긴다. 기본 강도에서는 보이지 않는 추론에 출력 토큰을 다 써 답이 비거나 잘리는 일이 있었다 | `low` |
| `LANGSMITH_TRACING` | `true`면 LLM 호출과 Agent 단계를 [LangSmith](https://smith.langchain.com)로 추적한다 (선택) | `false` |
| `LANGSMITH_API_KEY` | LangSmith API 키. 비어 있으면 추적을 켜지 않는다 | |
| `LANGSMITH_PROJECT` | LangSmith에서 트레이스를 모아 볼 프로젝트 이름 | `krafton-jungle-ai-board` |

`PROVIDER`는 회사 이름이 아니라 통신 방식이다. Raon처럼 OpenAI 형식을 따르는 서비스는 `openai`에 `BASE_URL`을 함께 준다. Anthropic은 `uv add langchain-anthropic`으로 통합 패키지를 추가한다.


## 웹 화면

| 화면 | 경로 | 상태 |
| --- | --- | --- |
| 게시글 목록 | `/` | 제목, 작성자, 태그, 작성일, 댓글 수 |
| 게시글 상세 | `/posts/:id` | 본문, 댓글, 댓글 작성. "AI 요약"을 누르면 Agent가 글과 댓글을 읽고 흐름을 정리한다 |
| 게시글 작성 | `/new` | 제목, 본문, 태그, 작성자. "AI로 점검"을 누르면 Agent가 중복 가능성, 새 글/댓글 제안, 개선된 제목과 추천 태그([적용]), 관련 게시글을 보여 준다 |
| AI 도우미 | `/assistant` | "RAG 질문" 탭: 질문 입력, 답변(본문의 `[#ID]`는 게시글 링크), 참고 게시글 목록. 근거가 없으면 "근거 부족"을 보여 준다. "검색된 글"을 펼치면 검색된 글과 유사도, 답에 쓰였는지를 볼 수 있다. "Agent 요청" 탭: 자유 요청을 Agent가 분류하고 tool을 골라 처리한다 |

Agent를 부르는 화면은 모두 실행 단계(분류, 라운드별 tool 선택, tool 결과, 차단, 한도)를 도착하는 대로 보여 주고, 끝나면 사용한 tool, 실패한 tool과 이유, 알림, 참고 게시글 링크를 보여 준다.

## API 목록

| Method | Path | 역할 | 상태 |
| --- | --- | --- | --- |
| GET | `/api/posts` | 게시글 목록 조회 | ✅ |
| GET | `/api/posts/<id>` | 게시글 상세 조회 | ✅ |
| POST | `/api/posts` | 게시글 작성 | ✅ |
| POST | `/api/posts/<id>/comments` | 댓글 작성 | ✅ |
| POST | `/api/rag/ask` | 게시판 데이터 기반 질문 답변. 답변, 근거 부족 여부, 참고 게시글, 검색된 글과 유사도를 돌려준다 | ✅ |
| POST | `/api/agent/run` | 자연어 요청(`request`, 화면이 정할 때는 `request_type`)을 받아 Agent를 실행하고, 단계 이벤트를 SSE(`text/event-stream`)로 보낸다 | ✅ |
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

Seed 데이터(`backend/seed/posts.json`)는 2026년 11월 9일부터 12월 14일까지 6주 동안 쓰인 게시글 83개와 댓글 210개다(작성자 26명). 주차별 주제는 알고리즘 → 자료구조·malloc → 네트워크·웹서버 → OS·pintos → RAG·MCP·Agent → 발표 준비·팀 빌딩 순이다. 들어 있는 것은 다음과 같다.

- 글 형식: 질문, 정리 글, 회고, 공지, 버그 해결 후기, 자료 공유, 잡담
- 댓글 흐름: 댓글 없는 미해결 질문, 작성자의 "해결했습니다" 후기, 틀린 답을 바로잡는 정정, 6~8개짜리 토론, 논쟁이 붙은 스레드
- 시연용 글: 통합 시나리오를 위한 문맥 교환 관련 글, 기존 글과 거의 같은 질문을 다시 올린 글 5개(#46, #50, #57, #63, #67), 이번 주(12월 14일) 글
- chunking 실험을 위한 1200~2100자 정리 글 5개(한 글 안에서 주제가 여러 번 바뀜)

seed는 파일 순서대로 번호를 매긴다. 처음 43개(#1~#43)로 chunking, RAG 답변 실험을 했고, 나머지 40개는 2026-12-14에 더했다.

## RAG 구현 방식

게시판 글을 검색해서 LLM 답변의 근거로 쓴다. 색인, 검색, 답변 생성 세 단계로 나눴다.

```
[색인]  게시글 ──▶ 문서로 변환 ──▶ 160토큰 chunk ──▶ embedding(문서 형식) ──▶ chunks 테이블 (pgvector)
[검색]  질문 ──▶ embedding(질문 형식) ──▶ cosine 유사도로 chunk 10개 ──▶ 글 단위로 묶어 5개
[생성]  1등 유사도 < 0.60 ? ──예──▶ "근거 부족" (LLM을 부르지 않음)
                          └─아니오─▶ 상위 chunk 5개를 context로 LLM 호출 ──▶ 답변 + 출처
```

여기서 **문서**는 검색 대상으로 저장해 두는 글(게시글을 자른 chunk)이고, **질문**(query)은 사용자가 검색할 때 입력하는 글이다. 질문은 짧은 의문문이고 문서는 답이 들어 있는 긴 설명이라 생김새가 다르다. 이 차이를 embedding에서 어떻게 다루는지가 아래 "작업 지시" 항목이다.

### 1. 색인 (`backend/app/chunking.py`, `embedding.py`, `index.py`)

**문서로 변환.** 제목, 태그, 본문, 댓글을 한 문서로 합친다.

```
제목: 문맥 교환(context switch) 비용에는 정확히 뭐가 드는 건가요?
태그: OS, 문맥교환, 스케줄링

(본문)

댓글:
- 레지스터 저장/복원 자체는 수백 나노초 수준으로 크지 않아요. 진짜 비용은 …
```

- **댓글을 넣는 이유:** 이 게시판은 질문 글의 답이 댓글에 달린다. chunking 실험 질문 60개 중 10개(17%)는 답이 댓글에만 있었고, 댓글을 빼면 이 질문들은 근거 자체가 사라진다.
- **댓글을 넣는 비용:** 게시글 83개 기준으로 댓글을 넣으면 토큰은 13,777에서 21,986으로(+60%), chunk는 135개에서 189개로(+40%) 늘어난다. 무료 등급은 텍스트 하나가 요청 하나로 계산되어 비용은 chunk 수에 비례한다. 전체 재색인 한 번이 189건으로 하루 한도(1,000건)의 약 19%이고, 글이나 댓글을 저장할 때는 그 글만 다시 만들어 보통 1~3건이다. 이 정도면 근거를 잃는 것보다 싸다고 판단했다.

**chunk로 자르기.** tiktoken(`o200k_base`) 기준 160토큰 창으로 자르고 앞 창과 28토큰씩 겹친다. 겹치는 부분이 있어서 문장이 창 경계에서 잘려도 앞뒤 chunk 어딘가에는 온전히 남는다. 여러 전략을 비교한 chunking 실험(`backend/experiments/chunking/`, 게시글 43개, 질문 60개)에서 이 전략(S6)이 Recall@3 1.000, MRR 0.991, Evidence@3 1.000으로 가장 좋았다. 1200~2100자 정리 글은 한 글 안에서 주제가 여러 번 바뀌어서, 통째로 넣으면 질문과 상관없는 부분까지 context에 들어간다.

**embedding 모델과 차원.** `gemini-embedding-2`를 768차원으로 쓴다(기본 3072).

- **줄여도 손실이 적은 근거:** 이 모델은 Matryoshka Representation Learning(MRL)으로 학습되었다. MRL은 벡터의 앞쪽 차원에 중요한 정보가 먼저 담기도록 학습시키는 방식이라, 뒤를 잘라 내도 앞부분만으로 의미가 대부분 유지된다. [Gemini API 문서](https://ai.google.dev/gemini-api/docs/embeddings)는 두 embedding 모델 모두 MRL로 학습되어 "품질 손실 없이" 작은 크기로 줄일 수 있다고 하고, 768, 1536, 3072를 권장한다. 같은 문서의 차원별 MTEB 점수는 2048차원 68.16, 1536차원 68.17, 768차원 67.99, 512차원 67.55, 256차원 66.19다. 다만 이 표에는 어느 모델의 점수인지 적혀 있지 않다. 이 프로젝트의 데이터에서는 768차원으로 Recall@5 1.000이 나왔다(3072차원과 직접 비교하지는 않았다).
- **줄인 이유:** 저장 공간과 비교 계산이 1/4로 줄고, pgvector의 HNSW 인덱스 한도(2000차원) 안에 들어가 나중에 인덱스를 붙일 수 있다. gemini-embedding-2는 줄인 벡터를 자동으로 정규화한다.

**작업 지시(prefix).** 같은 모델에 넣는 글 앞에 역할을 적는다.

| 역할 | 입력 형식 |
| --- | --- |
| 문서(게시글 chunk) | `title: none \| text: {chunk}` |
| 질문 | `task: question answering \| query: {질문}` |

- **무슨 뜻인가:** 이 모델은 같은 글이라도 "검색할 질문"으로 넣는지, "답이 들어 있는 문서"로 넣는지에 따라 다른 벡터를 만든다. 이전 모델(`gemini-embedding-001`)은 `task_type` 인자로 이것을 지정했는데, gemini-embedding-2는 `task_type`을 받지 않고 [입력 글 앞에 작업 지시를 쓰라고](https://ai.google.dev/gemini-api/docs/embeddings) 안내한다.
- **왜 필요한가:** 질문과 그 답이 들어 있는 문서는 표현이 많이 다르다. 지시 없이 넣으면 "글의 생김새가 비슷한 것"끼리 가까워져서, 질문은 답이 들어 있는 문서보다 다른 질문과 더 가까워지기 쉽다. 모델은 "질문 형식으로 넣은 글"과 "그 질문에 답하는 문서 형식의 글"이 가까워지도록 학습되어 있어서, 형식을 맞춰 넣어야 이 학습이 쓰인다(비대칭 검색). 그래서 Google 문서도 문서를 어떤 형식으로 넣었으면 질문도 그 짝 형식으로 넣으라고 한다. 형식은 `embedding.py` 한 곳에서만 만든다.
- **이 프로젝트의 데이터에서 본 차이:** 중복 기준 실험(`backend/experiments/duplicate/`)에서 같은 초안 22개를 형식만 바꿔 넣었더니 유사도 분포가 크게 달라졌다. "같은 질문 / 주제만 같음 / 무관" 세 묶음이 겹치지 않고 갈린 것은 문서 형식뿐이었다. 새 글 초안을 기존 글과 비교하는 `detect_duplicate`는 문서와 문서를 비교하는 일이라 초안도 문서 형식으로 넣는다.

**저장과 갱신.** `chunks(post_id, seq, text, embedding vector(768))` 테이블에 저장하고, 글을 지우면 chunk도 함께 지워진다. 벡터 인덱스 없이 전체를 비교한다. chunk가 189개라 1ms 안에 끝나고, 결과가 정확해서 유사도 기준을 믿고 정할 수 있다.

- 글이나 댓글을 저장하면 응답 뒤 백그라운드 작업(`BackgroundTasks`)이 그 글의 chunk만 다시 만든다. 새 embedding을 다 받은 뒤 기존 chunk를 바꾸므로 API가 실패해도 기존 색인과 글 저장은 그대로다.
- 전체 재색인은 `python -m app.index`로 한다.
- 분당 한도(429)에 걸리면 65초 뒤 다시 보내고, 하루 한도에 걸리면 바로 멈춘다(API는 503).

### 2. 검색 (`backend/app/retriever.py`)

질문을 질문 형식으로 embedding한 뒤, pgvector의 cosine 거리(`<=>`)로 가장 가까운 chunk 10개를 가져와 글 단위로 묶어 글 5개를 돌려준다. 글의 유사도는 그 글에서 가장 가까운 chunk의 유사도(1 − 거리)다.

- 여기서는 유사도 기준으로 거르지 않는다. 같은 함수를 RAG 답변, 참고 게시글 목록, 중복 검사(`detect_duplicate`), Agent의 `rag_search`가 함께 쓰고, 판정은 쓰는 쪽에서 한다.
- MMR, 다중 쿼리, 부모 문서 같은 기법은 넣지 않았다. 실험에서 검색 지표가 이미 1.000이라 고칠 약점이 측정되지 않았다. 같은 글의 chunk가 결과를 채우는 문제는 글 단위로 묶어 해결했다.

### 3. 답변 생성과 "근거 부족" (`backend/app/rag.py`)

"근거 부족"은 두 단계로 판정한다.

1. **유사도 기준:** 1등 유사도가 `RAG_MIN_SIMILARITY`(0.60)보다 낮으면 LLM을 부르지 않고 근거 부족으로 답한다. 실험에서 관련 글이 있는 질문은 최소 0.626, 관련 없는 질문은 최대 0.602였다. "확실히 무관한 질문"만 거르도록 낮게 잡았다.
2. **LLM 판단:** 주제는 같은데 답이 게시판에 없는 질문(예: "pintos 버퍼 캐시 구현")은 유사도가 높게 나와 기준으로 거를 수 없어서, LLM이 context를 보고 판단한다.

LLM 호출은 다음과 같이 한다.

- **context:** 유사도 상위 chunk 5개를 `[#글ID] 제목` 아래에 글별로 묶고, 한 글 안의 chunk는 원래 순서대로 놓는다.
- **프롬프트 규칙:** context만 근거로 쓰고, 근거로 쓴 글은 `[#글ID]`로 표시하고, 주제가 비슷해도 답이 없으면 근거 부족으로 판정한다.
- **구조화 출력:** `answer`, `insufficient`, `cited_post_ids`를 JSON schema로 받는다. LLM이 근거 부족이라고 하면 쓴 답이 있어도 고정 문구로 바꾸고 출처를 비운다.
- **출처:** `cited_post_ids`와 본문의 `[#ID]`를 합치고 context에 없던 글 번호는 버린다. 그래서 LLM이 지어낸 글 번호는 출처가 될 수 없다.
- **Raon 대비:** 같은 말을 반복하다 13만 토큰, 9분을 쓴 적이 있어 출력 상한(`CHAT_MAX_TOKENS`, 4096)과 60초 시간 제한을 두고, 실패하면 한 번 다시 부른다. 그래도 실패하면 API가 502를 돌려준다.

### 4. 평가 (`backend/experiments/rag_answer/`, 게시글 43개 기준)

Raon은 temperature가 1.0으로 고정이라 질문마다 세 번씩 돌렸다.

| 질문 | 결과 |
| --- | --- |
| 답이 없는 질문 28회 (다른 분야, 주제는 같지만 답이 없음) | 28회 모두 근거 부족으로 판정 |
| 답이 있는 질문 30회 | 27회 성공, 근거 부족 오판 0회. 실패 3회는 한 질문(H12)에서 Raon이 반복 출력에 빠진 경우 |

### 5. 지금의 판단과, 조건이 바뀌면 바꿀 것

지금 결정은 "게시글 수십~수백 개, 무료 embedding 한도, 추론형 채팅 모델(Raon)"이라는 조건에 맞춘 것이다. 조건이 바뀌면 다음과 같이 바꾼다.

| 바뀌는 조건 | 지금 | 바꿀 것 |
| --- | --- | --- |
| 글이 수천~수만 개로 늘어남 | 인덱스 없이 전체 비교 | pgvector HNSW 인덱스를 붙인다(768차원이라 그대로 가능). 근사 검색이 되므로 유사도 기준(0.60, 0.85, 0.73)과 Recall@k를 다시 잰다 |
| 댓글이 글마다 수십 개씩 달림 | 댓글 전부를 문서에 넣음 | 글 하나가 chunk 수십 개가 되어 비용이 늘고, 한 글의 chunk가 검색 결과를 독차지한다. 댓글을 글 본문과 따로 색인하거나, 오래된 짧은 댓글은 빼거나, 글당 chunk 수에 상한을 둔다 |
| embedding이 유료가 됨 | chunk 수만큼 요청 | 비용이 토큰 수에 비례하므로 overlap(28토큰)을 줄이거나 댓글 포함 범위를 다시 정한다. 변경 감지(내용 해시)로 바뀐 chunk만 다시 embedding한다 |
| embedding 모델, 차원, prefix를 바꿈 | gemini-embedding-2, 768, 문서/질문 형식 | 저장된 벡터와 섞어 쓸 수 없으므로 전체 재색인한다. 유사도 분포가 달라지므로 `RAG_MIN_SIMILARITY`(0.60)와 중복 기준(0.85, 0.73)을 실험으로 다시 정한다 |
| 글 형식이 바뀜 (마크다운 제목이 많은 긴 문서 등) | 160토큰 고정 창 | 제목·문단 경계를 따라 자르는 방식을 chunking 실험에 넣어 다시 비교한다. 실험 코드는 전략만 추가하면 된다 |
| 함수명, 에러 메시지 같은 정확한 단어로 찾는 질문이 많아짐 | 벡터 검색만 | 단어 일치 검색(PostgreSQL 전문 검색이나 BM25)을 함께 쓰는 하이브리드 검색을 넣는다. 지금은 Agent의 `search_posts`(ILIKE)가 이 역할을 나눠 맡는다 |
| 놓치는 질문이 실제로 관찰됨 | MMR, 다중 쿼리, 리랭커 없음 | 놓친 사례를 평가 질문에 넣고, 다중 쿼리(질문을 여러 표현으로 바꿔 검색)나 리랭커를 붙여 그 사례가 고쳐지는지 잰다 |
| 채팅 모델을 바꿈 (Gemini, Claude 등) | Raon: 출력 상한 4096, 재시도 1회 | 추론형이 아니면 출력 상한을 낮출 수 있다. 구조화 출력 지원 방식을 확인하고, `experiments/rag_answer`를 다시 돌려 근거 부족 판정이 유지되는지 본다 |
| 글 저장이 잦아짐 (동시 저장 많음) | FastAPI `BackgroundTasks`, 실패하면 로그만 | 서버가 재시작되면 작업이 사라지므로 작업 큐(재시도, 실패 기록)로 옮기고, 색인이 빠진 글을 찾아 다시 만드는 점검 작업을 둔다 |
| 태그, 기간 같은 조건이 붙은 질문이 많아짐 | 리트리버에 필터 없음 | 리트리버에 태그·기간 필터 인자를 더한다. 지금은 Agent가 `search_posts`로 조건 검색을 따로 한다 |

## MCP 구현 방식과 tool 목록

게시판 기능을 tool 5개로 내놓는 MCP 서버 하나를 만들고(`backend/app/mcp_server.py`), Agent, 테스트, 외부 클라이언트가 모두 이 서버에 MCP 규격으로 붙는다.

```
                   ┌───────────── MCP 서버 (jungle-board) ─────────────┐
Agent ──in-memory──▶│ middleware: 모든 tools/call → tool_calls 테이블   │
테스트 ─in-memory──▶│ 입력 검증 (SDK, Field 제약)                      │──▶ PostgreSQL (posts, chunks)
Claude Code ─stdio─▶│ tool 5개: search_posts, get_post, rag_search,    │──▶ Gemini embedding
mcp_demo ───stdio──▶│           detect_duplicate, suggest_tags         │
                   └──────────────────────────────────────────────────┘
```

### 1. tool 정의

공식 Python SDK(`mcp`)의 `MCPServer`로 서버를 만들고, 함수에 `@mcp.tool()`을 붙여 tool로 등록한다.

```python
@mcp.tool()
def get_post(post_id: Annotated[int, Field(ge=1, description="게시글 ID")]) -> PostDetail:
    """게시글 하나의 제목, 본문, 태그, 작성자, 작성일과 댓글 전체를 돌려준다."""
```

| 함수의 부분 | MCP에서 쓰이는 곳 |
| --- | --- |
| 함수 이름 | tool 이름 |
| docstring | tool 설명. LLM이 어떤 tool을 쓸지 고를 때 읽는다 |
| 인자 타입과 `Field` 제약 | 입력 JSON schema (예: `{"type": "integer", "minimum": 1}`) |
| 반환 타입(Pydantic 모델) | 출력 schema. 결과는 `structured_content`로 나간다 |

FastAPI가 Pydantic 타입으로 요청을 검증하고 문서를 만드는 것과 같은 방식이라, tool의 입력, 출력, 설명이 코드 한 곳에만 있다.

### 2. tool 목록

| tool | 입력 | 결과 | 구현 핵심 |
| --- | --- | --- | --- |
| `search_posts` | `keyword`, `tag`, `since`, `until`(YYYY-MM-DD), `limit`(1~20), `order_by`(`recent` 최신순 / `comments` 댓글 많은 순) | 조건에 맞는 글 수와 정렬된 글 목록(제목, 태그, 댓글 수, 키워드 주변 snippet) | 키워드는 제목·본문·태그 ILIKE 부분 일치이고 `%`, `_`는 글자 그대로 찾는다. 기간은 한국 시간 날짜이고 `until`은 그날 끝까지다 |
| `get_post` | `post_id`(1 이상) | 글의 제목, 본문, 태그, 작성자, 작성일, 댓글 전체 | 없는 글이면 `[not_found]` |
| `rag_search` | `question`, `limit`(1~10) | 질문과 의미가 가까운 글과 원문 조각(chunk), 유사도 | 질문 형식으로 embedding해 RAG 리트리버를 쓴다. 1등 유사도가 `RAG_MIN_SIMILARITY`(0.60)보다 낮으면 `below_threshold: true` |
| `detect_duplicate` | 초안 `title`, `body`, `limit`(1~10) | 중복 가능성 `high`/`possible`/`low`, 1등 유사도, 비슷한 글 목록(유사도, 가장 비슷한 부분) | 초안을 문서 형식으로 embedding한다. 1등 유사도 0.85 이상이면 high, 0.73 이상이면 possible |
| `suggest_tags` | 초안 `title`, `body`, `limit`(1~10) | 게시판에 있는 태그 중 추천 태그와 점수, 근거(초안에 나왔는지, 어느 비슷한 글에 달렸는지) | 유사도 0.73 이상인 비슷한 글에 달린 태그의 유사도 합에, 초안에 태그 이름이 나오면 1을 더한다. 영문 태그는 낱말 경계로(TCP 안의 C는 세지 않음), 한글 태그는 띄어쓰기를 무시하고 찾는다 |

- **tool 안에서 LLM을 부르지 않는다.** tool은 DB 조회와 벡터 검색만 하고, 요약이나 제목 개선은 Agent의 LLM이 tool 결과를 보고 한다. 같은 입력이면 같은 결과가 나와 테스트하기 쉽고, LLM의 반복 출력이나 시간 초과가 tool 안으로 들어오지 않는다. `suggest_tags`가 기존 태그 안에서만 고르므로 같은 뜻의 태그가 흩어지지 않는다.
- **과제 표의 tool 중 만들지 않은 것:** `summarize_thread`, `create_post_draft`는 Agent가 `get_post` 결과로 직접 요약하고 초안을 다듬는 것으로 대신했다.
- **중복 판정 기준의 근거:** 초안 22개로 잰 실험(`backend/experiments/duplicate/results.md`)에서 같은 질문은 0.872 이상, 주제만 같은 글은 0.740~0.835, 무관한 글은 0.716 이하였다. 두 기준은 묶음 사이 간격의 가운데다. seed를 83개로 늘린 뒤 다시 재도 같은 분포였다. 간격이 0.02~0.04로 좁아서 level은 참고용이고, 최종 판단은 Agent가 비슷한 글 목록을 보고 한다.

### 3. 입력 검증, 오류 응답, 호출 로그

**입력 검증.** `post_id`는 1 이상, `limit`은 1~20, 제목은 1~200자, 날짜는 `YYYY-MM-DD` 같은 제약을 `Field`로 적었다. SDK가 함수를 부르기 전에 이 제약으로 검사해서, `post_id=0`이나 `"abc"`는 함수까지 오지 않고 거절된다. 타입으로 표현할 수 없는 규칙(`since`가 `until`보다 늦음)은 함수 안에서 `[invalid_input]`으로 거절한다.

**오류 응답.** MCP 표준 `isError` 결과를 쓴다. 함수가 `ToolError("[코드] 이유")`를 올리면 호출은 예외로 끝나지 않고 `isError=true`와 메시지를 담은 정상 응답이 된다. 실패 이유를 LLM이 읽고 인자를 고치거나 최종 답변에 반영할 수 있게 하려는 것이다.

| 코드 | 언제 |
| --- | --- |
| `not_found` | 없는 글 ID (예: `[not_found] 게시글 9999이(가) 없습니다.`) |
| `invalid_input` | 타입은 맞지만 규칙이 틀림 (기간 역전) |
| `embedding_quota` | embedding 하루 한도를 다 씀 |
| `embedding_unavailable` | embedding API 호출 실패 (네트워크 등) |

예상하지 못한 예외는 SDK가 "Error executing tool …"로만 돌려주고, 자세한 내용은 서버 로그에 남는다. 내부 정보를 밖에 내보내지 않기 위한 SDK의 동작이다.

**호출 로그.** SDK의 middleware(서버로 들어오는 모든 메시지를 감싸는 함수)로 남긴다. `tools/call`만 골라 tool 이름, 입력, 출력 또는 오류, 걸린 시간을 `tool_calls` 테이블에 저장한다. Agent가 호출 메타데이터(`_meta`)에 `board/run_id`를 실어 보내면 실행 ID도 함께 저장되어 그 Agent 실행 기록과 묶인다.

- tool 함수마다 로그 코드를 넣지 않고 middleware를 쓴 이유는, middleware가 입력 검증보다 바깥에서 돌아 검증에 실패한 호출과 없는 tool을 부른 호출까지 빠짐없이 남기기 때문이다.
- 로그 저장이 실패해도 tool 결과는 정상으로 돌려준다.

### 4. 연결 방식

| 방식 | 쓰는 곳 | 동작 |
| --- | --- | --- |
| in-memory | Agent, 테스트 | `async with Client(mcp) as client`로 같은 프로세스 안에서 붙는다. 네트워크나 하위 프로세스 없이 MCP 메시지(`tools/list`, `tools/call`)를 그대로 주고받는다 |
| stdio | Claude Code, MCP Inspector, `app.mcp_demo` | `python -m app.mcp_server`로 서버를 하위 프로세스로 띄우고 표준 입출력으로 대화한다 |

- HTTP(`/mcp`)는 만들지 않았다. FastAPI의 실행 수명에 MCP 세션 관리자를 엮어야 하는데 이 경로로 붙을 클라이언트가 없었다.
- stdio에서는 stdout이 MCP 통신 통로라 서버가 stdout에 무언가를 찍으면 메시지가 깨진다. 그래서 embedding 재시도 안내와 서버 로그는 stderr로 보낸다.

외부 MCP 클라이언트에 연결하는 방법(저장소 루트에서 실행):

```bash
# Claude Code
claude mcp add jungle-board -- uv --directory "$PWD/backend" run python -m app.mcp_server
# MCP Inspector (브라우저에서 tool을 직접 호출)
npx @modelcontextprotocol/inspector uv --directory backend run python -m app.mcp_server
```

### 5. Agent와의 연결

Agent는 tool 함수를 직접 부르지 않고 MCP를 거친다. 통합 시나리오 4단계가 "Agent가 MCP tool로 관련 게시글 상세 정보를 가져온다"이기 때문이다.

1. 실행이 시작되면 in-memory로 서버에 붙어 `tools/list`로 tool 목록과 schema를 받는다.
2. 받은 schema를 LLM function calling 형식(`{"type": "function", "function": {name, description, parameters}}`)으로 바꿔 넘긴다. tool 정의를 Agent 쪽에 따로 적지 않는다.
3. LLM이 tool을 고르면 `tools/call`로 부르고 실행 ID를 메타데이터에 싣는다.
4. 결과가 `isError`면 오류 메시지를, 아니면 `structured_content`를 JSON으로 LLM에게 돌려준다.

Agent가 부르든 Claude Code가 부르든 같은 검증, 같은 오류 형식, 같은 로그 경로를 탄다.

### 6. 확인 방법

- **테스트 22개** (`backend/tests/test_mcp_server.py`): in-memory 클라이언트로 실제 MCP 메시지를 보낸다. tool 목록과 schema 제약, 정상 결과, `not_found`, 검증 실패, 없는 tool, 실행 ID 저장, 검색 조건(대소문자, 한국 시간 자정 경계, `%` 이스케이프), 중복 판정 경계값, embedding 오류 두 종류, 태그 점수 계산을 확인한다. 코드를 일부러 망가뜨린 경우 5가지(이스케이프 제거, 기간을 UTC로, middleware 제거, 태그 경계 제거, 유사도 거르기 제거)를 모두 잡는 것도 확인했다.
- **stdio 데모:** `cd backend && uv run python -m app.mcp_demo`가 서버를 하위 프로세스로 띄워 tool 목록을 받고, tool마다 정상 호출과 오류 응답 예시(없는 글, `limit=100`)를 부른다.

### 7. 지금의 판단과, 조건이 바뀌면 바꿀 것

| 바뀌는 조건 | 지금 | 바꿀 것 |
| --- | --- | --- |
| 원격 클라이언트가 붙어야 함 | stdio, in-memory만 | Streamable HTTP로 FastAPI에 붙이고 인증과 허용 주소(host) 설정을 더한다 |
| SDK 버전을 올림 | middleware로 호출 로그 | SDK 문서가 middleware를 아직 바뀔 수 있는 기능으로 표시한다. 버전을 올리면 로그 테스트부터 확인하고, 필요하면 tool 호출을 가로채는 확장 지점으로 옮긴다 |
| tool이 많아짐 | Agent가 요청 유형별로 쓸 tool을 골라 넘김 | 설명이 겹치는 tool을 정리하고 유형별 목록을 더 좁힌다. LLM은 설명이 비슷한 tool끼리 헷갈린다 |
| tool 안에서 생성이 필요해짐 (요약 tool 등) | tool은 LLM을 부르지 않음 | 외부 클라이언트가 Agent 없이 요약을 원하면 `summarize_thread`를 더하되, LLM 실패를 `isError`로 돌려주고 시간 제한을 tool 안에 둔다 |
| 동시 사용자가 많아짐 | 동기 tool 함수와 요청마다 DB 세션 (SDK가 스레드에서 실행) | 비동기 DB 드라이버로 바꾸거나 연결 풀 크기를 조정한다 |
| embedding 모델이나 데이터가 바뀜 | 중복 기준 0.85, 0.73 | `experiments/duplicate`를 다시 돌려 기준을 다시 정한다 |

## Agent 구현 방식과 처리 흐름

LangGraph `StateGraph`로 노드 4개짜리 그래프를 직접 설계했다(`backend/app/agent.py`). tool은 MCP 서버에 in-memory MCP 클라이언트로 붙어 `tools/list`로 받고 `tools/call`로 부른다.

```
classify ──▶ decide ──(tool을 골랐다)──▶ act ──▶ decide …
               └──(충분하다 / 한도 / 실패)──▶ finalize ──▶ 끝
```

| 과제의 처리 흐름 | 노드 |
| --- | --- |
| 요청 이해 | `classify` |
| 필요한 작업 판단, 사용할 tool 선택 | `decide` |
| tool 실행, 결과 확인 | `act` |
| 최종 답변 작성 | `finalize` |

완성형 Agent(`create_react_agent`)를 쓰지 않은 이유는, 과제 필수 항목(최대 반복, 같은 tool 반복 방지, 실패 반영, 실행 로그)이 라이브러리 안에 숨기 때문이다. 직접 설계하면 각 항목이 어느 노드에서 지켜지는지 코드로 보여 줄 수 있다.

### 1. 상태

| 칸 | 내용 |
| --- | --- |
| `request`, `requested_type` | 사용자 요청과 화면이 지정한 유형(있을 때만) |
| `request_type` | 처리할 유형 |
| `messages` | LLM과 주고받은 대화(시스템 지시, 요청, tool 선택, tool 결과) |
| `rounds` | LLM이 tool을 고른 횟수 |
| `calls` | 실행했거나 막은 tool 호출 기록(이름, 인자, 상태 ok/error/blocked, 결과, 걸린 시간) |
| `notes` | 코드가 최종 답변에 붙일 알림(한도 도달 등) |
| `done`, `result` | 루프 종료 여부, 최종 결과 |

### 2. classify: 요청 이해

- **화면이 유형을 넘긴 경우:** "AI로 점검"(중복 글 확인)과 "AI 요약"(댓글 요약)은 유형을 넘기고 LLM 분류를 건너뛴다. Raon은 temperature가 1.0으로 고정이라 분류가 흔들릴 수 있는데, 시연 흐름은 매번 같아야 하기 때문이다.
- **자유 요청:** LLM 구조화 출력으로 유형 하나와 이유 한 문장을 받는다. 유형은 아래 6개와 "기타"다.
- **"기타"나 분류 실패:** 게시판 질문으로 처리하고 알림을 남긴다. 이렇게 하면 모든 실행이 tool을 한 번 이상 부르고, 게시판과 무관한 요청은 `rag_search`의 근거 부족 표시로 걸러진다.
- **유형별 시스템 지시:** 오늘 날짜, 그 유형에서 tool을 쓰는 순서 안내, 규칙("다 모았으면 '충분합니다'라고만 답한다", "같은 인자로 다시 부르지 않는다")을 넣는다.

| 유형 | 예시 | 쓸 수 있는 tool |
| --- | --- | --- |
| 게시판 질문 답변 | "프로세스와 스레드 차이를 설명한 글을 찾아줘" | `rag_search`, `search_posts`, `get_post` |
| 중복 글 확인 | "이 질문을 새 글로 올려도 될까?" ("AI로 점검") | `detect_duplicate`, `get_post`, `suggest_tags`, `search_posts` |
| 글쓰기 보조 | "제목과 태그를 추천해줘" | `suggest_tags`, `detect_duplicate`, `search_posts`, `get_post` |
| 댓글 요약 | "이 게시글 댓글 흐름을 정리해줘" ("AI 요약") | `get_post`, `search_posts` |
| 운영자 보조 | "논쟁이 심한 댓글이 있는지 봐줘" | `search_posts`, `get_post` |
| 주간 리포트 | "이번 주 많이 나온 주제를 알려줘" | `search_posts`, `get_post` |

tool을 한꺼번에 다 주면 LLM이 엉뚱한 것을 고르기 쉬워서 유형으로 범위를 좁혔다. 분류 결과가 실제 행동을 바꾸는 지점이 여기다.

유형별 안내 중 테스트 결과를 보고 고친 것이 두 가지다.

- **운영자 보조:** `search_posts(order_by="comments")`로 댓글 많은 글을 받아 2~3개를 읽고 판단한다. 처음에는 최신순밖에 없어 글 하나만 읽고 "논쟁 없음"이라고 답했다.
- **주간 리포트:** "이번 주"는 오늘을 포함한 최근 7일이다. 날짜는 코드가 계산해 지시에 넣는다(`최근 7일: since=2026-12-08, until=2026-12-14`). 처음에는 달력 주로 해석하게 했는데, 월요일에 실행하니 하루치 글 3개로 리포트를 만들었다.

### 3. decide: 작업 판단과 tool 선택

LLM을 부르기 전에 멈출 조건부터 본다. 다음 중 하나라도 해당하면 LLM을 부르지 않고 알림을 남긴 채 finalize로 간다.

- 라운드가 5번에 닿았다(최대 반복).
- 실제로 실행한 tool이 10개에 닿았다.
- 쓸 수 있는 tool이 모두 3번씩 쓰여 남은 것이 없다.

멈추지 않으면 다음과 같이 한다.

- 그 유형의 tool 중 3번 미만으로 쓴 것만 LLM에게 넘긴다(tool별 횟수 제한).
- 첫 라운드는 `tool_choice="required"`로 tool 호출을 강제한다. 실행마다 tool을 한 번 이상 부른다는 과제 요구를 지키는 부분이고, Raon이 이 옵션을 지원하는 것을 확인했다. 둘째 라운드부터는 LLM이 더 부를지 답할지 정한다.
- LLM이 tool을 고르지 않으면("충분합니다") finalize로 간다.
- LLM 호출이 실패하면 한 번 다시 부르고, 그래도 실패하면 알림을 남기고 모은 정보로 답하러 간다.

### 4. act: tool 실행과 결과 확인

LLM이 고른 호출마다 막을지 먼저 검사한다.

| 순서 | 검사 | 막을 때 LLM에게 돌려주는 말 |
| --- | --- | --- |
| 1 | 이 유형에서 쓸 수 없는 tool인가 | "이 요청 유형에서는 X를 쓸 수 없다. 쓸 수 있는 tool: …" |
| 2 | 같은 tool을 같은 인자로 이미 불렀나 | "이미 같은 인자로 호출했다. 앞 결과를 써라." |
| 3 | 이 tool을 이미 3번 불렀나 | "X는 한 실행에서 3번까지만 부를 수 있다." |
| 4 | tool을 모두 합쳐 10번 불렀나 | "tool은 모두 10번까지만 부를 수 있다." |

- 막힌 호출은 MCP까지 가지 않고 실행 단계에 "차단"으로 남는다.
- 막혀도 이유를 tool 결과로 돌려준다. OpenAI 형식은 LLM이 요청한 tool 호출마다 결과 메시지가 하나씩 있어야 대화가 이어지고, LLM이 이유를 읽고 다음 행동을 바꾸게 하려는 목적도 있다.
- 통과한 호출은 MCP `tools/call`로 부르고 메타데이터에 실행 ID를 실어 `tool_calls` 로그와 묶는다.
- 성공하면 `structured_content`를 JSON으로(6,000자까지), 실패하면 `[not_found] …` 같은 오류 메시지를 그대로 LLM에게 돌려준다. 실패 메시지를 본 LLM은 인자를 고쳐 다시 부르거나 다른 tool을 쓴다.
- 그다음 다시 decide로 간다.

### 5. finalize: 최종 답변

**LLM에게 넘기는 것.** tool을 고르던 대화 기록을 그대로 넘기지 않고, 최종 답변용 시스템 지시와 "요청 + tool 결과 목록"을 새로 만들어 넘긴다.

- 시스템 지시: tool 결과만 근거로 쓴다. 글 번호는 `[#글번호]`처럼 쓴다. 처음에는 예시를 `[#32]`로 적었는데, LLM이 이 번호를 실제 글처럼 답에 옮겨 써서 자리표시로 바꿨다. 실패한 tool이 있으면 그 때문에 무엇을 확인하지 못했는지 밝힌다.
- tool 결과 목록: 실패한 tool은 `실패: [코드] 이유`로 들어간다. tool 실패가 최종 답변에 반영되는 경로가 이것이다.
- 추론 강도를 낮춰(`AGENT_FINAL_REASONING_EFFORT=low`) 부른다. 기본 강도에서는 보이지 않는 추론에 출력 상한을 다 써 답이 비거나 잘리는 일이 있었다. 비었거나 잘렸으면 한 번 다시 부르고, 그래도 잘렸으면 "잘렸을 수 있다"는 알림과 함께 보여 준다.

**유형별 출력.**

- 중복 글 확인("AI로 점검"): 구조화 출력(`DraftCheck`)으로 중복 근거, 중복 가능성, 관련 글, 제안 이유, 댓글을 달 글 ID, 개선된 제목, 추천 태그, 요약을 받아 화면 패널과 [적용] 버튼에 쓴다.
- 나머지 유형: 마크다운 본문이다.

**코드가 붙이는 것.** 과제 필수 항목이 LLM 출력에 따라 빠지지 않도록 다음은 LLM이 아니라 코드가 실행 기록(`calls`)으로 만든다.

| 응답 칸 | 내용 |
| --- | --- |
| `tools_used` | 실제로 실행한 tool과 호출 수, 실패 수(사용한 tool 목록) |
| `failures` | 실패한 tool과 `[코드] 이유` |
| `blocked` | 막은 호출과 이유 |
| `notes` | 한도 도달 같은 알림 |
| `references` | 답변이 `[#ID]`로 인용한 글. 인용이 없으면 `get_post`로 읽은 글 |

**지어낸 글 번호 걸러 내기.**

- tool 결과에 나온 글 ID와 제목을 모아 두고, 답변의 "post 23", "글 5번", "[#글ID] 32" 같은 표기를 `[#23]`으로 고친다.
- tool 결과에 없는 번호를 `[#ID]` 꼴로 인용하면 그 인용을 문장에서 지우고, 붙어 있던 쉼표와 빈 괄호도 정리한다. 링크만 풀면 `#32` 같은 글자가 남아 실제 글처럼 읽힌다.
- "AI로 점검"의 관련 글과 댓글 대상 글도 tool 결과에 있는 것만 남기고, 제목은 실제 제목으로 바꾼다.
- 새 글/댓글 제안은 LLM에게 따로 묻지 않는다. 댓글을 달 글 ID가 있으면 댓글, 없으면 새 글로 코드가 정한다. 결정 칸과 이유 칸을 따로 받았더니 이유에는 "댓글"을 쓰고 결정 칸에는 "새 글"을 넣는 일이 반복되어 이렇게 바꿨다. 바꾼 뒤 같은 입력 3번이 모두 일치했다.

### 6. 실행 로그와 스트리밍

- 각 노드는 단계가 끝날 때마다 LangGraph의 `get_stream_writer()`로 이벤트를 낸다. 이벤트 종류는 started, classified, decided, tool_started, tool_finished, blocked, limit, final, error, cancelled다.
- `run_agent`는 `graph.astream(stream_mode="custom")`으로 이벤트를 받아, `agent_runs.steps`에 덧붙여 저장하면서 호출자에게 바로 넘긴다. 중간에 끊겨도 거기까지의 단계가 남는다. 분류가 끝나면 유형을, 실행이 끝나면 상태, 최종 답변, 결과, 종료 시각을 기록한다.
- 브라우저가 실행 도중 연결을 끊으면(페이지 이동, 다시 실행) 실행을 멈추고 `status="cancelled"`와 종료 시각, cancelled 단계를 남긴다. 그래프는 별도 작업에서 돌리고 이벤트는 큐로 받는다. MCP 클라이언트의 TaskGroup 안에서 `yield`하면 생성기를 중간에 닫을 때 취소 예외가 TaskGroup 예외로 감싸져 나와 기록을 남기지 못했기 때문이다.
- `POST /api/agent/run`은 이벤트를 SSE(`text/event-stream`)로 보낸다. `EventSource`는 GET만 지원하므로 브라우저는 `fetch`의 스트림 읽기로 받는다.
- 화면은 단계를 도착하는 대로 보여 주고, 끝나면 결과 아래로 접어 둔다.
- 저장되는 이벤트와 화면이 받는 이벤트가 같아서 화면에서 본 것과 DB 기록이 일치한다. `GET /api/agent/runs/<id>`로 요청, 단계, 결과, MCP 호출 로그를 함께 볼 수 있다.

### 7. 과제 필수 항목

| 항목 | 지키는 곳 |
| --- | --- |
| 사용자 요청 유형 분류 | `classify` (LLM 구조화 출력, 화면 지정 유형) |
| RAG 검색 또는 MCP tool 최소 1회 호출 | `decide`의 첫 라운드 `tool_choice="required"`, "기타"도 게시판 질문으로 처리 |
| 최대 반복 횟수 | `decide`: 5라운드, tool 10개 |
| 같은 tool 무한 반복 방지 | `act`: 같은 인자 재호출 차단, `decide`와 `act`: tool별 3회 제한 |
| tool 실패 이유를 최종 답변에 반영 | `act`가 오류를 LLM에게 돌려주고, `finalize`가 실패를 프롬프트에 넣고 `failures`를 붙인다 |
| 최종 답변에 사용한 tool 목록 | `finalize`가 실행 기록으로 `tools_used`를 만든다 |
| Agent 실행 과정 로그 저장 | `agent_runs.steps`, `tool_calls`(`run_id`로 묶임) |

### 8. 테스트 (`backend/tests/test_agent.py`)

LLM은 각본대로 답하는 가짜 모델로 바꾸고, tool은 진짜 MCP 서버와 테스트 DB를 쓴다. 가짜 모델은 받은 요청(넘긴 tool 목록, `tool_choice`, 최종 프롬프트)을 기록해서 "첫 라운드만 강제했는가", "실패가 최종 프롬프트에 들어갔는가"까지 검사한다.

- 확인하는 것: 화면 지정 유형과 LLM 분류, 기타 처리, 같은 인자 차단, tool별 3회 제한, 라운드 한도, 총 10회 한도, 유형 밖 tool 차단, tool 실패 반영, 지어낸 글 번호 거르기, 참고 게시글, 빈 답과 잘린 답의 재시도, SSE 스트리밍과 실행 기록 저장
- 규칙을 일부러 하나씩 깨뜨린 경우 9가지(첫 라운드 강제, 같은 인자 차단, tool별 제한, 총 한도, 라운드 한도, 유형 밖 차단, 실패 목록, 실패를 LLM에 전달, 지어낸 글 거르기)를 테스트가 모두 잡는 것을 확인했다.

### 9. 지금의 판단과, 조건이 바뀌면 바꿀 것

| 바뀌는 조건 | 지금 | 바꿀 것 |
| --- | --- | --- |
| 채팅 모델을 바꿈 (Gemini, Claude 등) | Raon: 최종 답변만 추론 강도 low, 출력 상한 4096 | 추론 강도는 OpenAI 호환 제공자에만 넘어가므로 그대로 둬도 된다. `tool_choice="required"`와 구조화 출력이 지원되는지 확인하고, 시연 시나리오를 여러 번 돌려 분류와 제안이 안정적인지 다시 본다 |
| 요청 유형을 더함 | 6개 + 기타 | 분류 프롬프트에 설명을 더하고, 유형별 tool 목록, tool 사용 안내, 최종 답변 안내를 한 묶음으로 추가한다. 유형이 많아지면 분류가 헷갈리므로 분류 평가 질문을 만들어 정확도를 잰다 |
| 분류가 자주 틀림 | LLM 분류(예시 없음), 버튼은 화면 지정 | 분류 프롬프트에 유형별 예시 요청을 넣고, 목적이 분명한 화면은 유형 지정을 늘린다 |
| 요청이 복잡해져 단계가 늘어남 | 5라운드, tool 10개, tool별 3회 | 실제 실행 기록(`agent_runs.steps`)에서 한도에 닿는 비율을 보고 늘린다. 지금 통합 시나리오는 3~4라운드에 끝난다 |
| 응답 시간이 문제가 됨 | 한 라운드의 tool을 차례로 실행, 시나리오 10~15초 | 서로 독립인 tool 호출(예: `get_post` 두 개)을 동시에 실행하고, tool 선택 단계의 추론 강도도 낮춰 보며 품질을 잰다 |
| 후속 질문을 이어서 하고 싶음 | 요청 하나가 실행 하나(대화 기억 없음) | 실행 ID로 이전 단계와 결과를 불러와 다음 실행의 대화에 넣거나, LangGraph checkpointer로 대화별 상태를 저장한다 |
| 동시 실행이 많아지거나 실행이 길어짐 | 실행이 HTTP 요청 안에서 돌고, 브라우저가 끊기면 실행을 멈추고 cancelled로 기록 | 실행을 작업 큐로 분리해 연결과 무관하게 끝까지 돌리고, 화면은 실행 ID로 진행 상황을 다시 받아 오게 한다 |
| 최종 답변에서 근거 없는 내용이 관찰됨 | 프롬프트 규칙과 글 번호 검증 | 답변 문장과 tool 결과를 대조하는 검증 단계를 finalize 뒤에 더하고, 어긋나면 다시 쓰게 한다 |

## 통합 시나리오 실행 결과

**실행 조건**
- **날짜:** 2026-12-14(월).
- **데이터:** 게시글 83개, 댓글 210개, chunk 189개.
- **모델:** 채팅 `raon-1-mini`, embedding `gemini-embedding-2`(768차원).
- **실행 방법:** `backend/experiments/cases/run.py`가 작성 화면의 "AI로 점검"과 같은 요청을 `POST /api/agent/run`으로 보냈다. 제목과 태그 칸은 비웠다. 원자료는 `backend/experiments/cases/results.json`에 있다.

**입력** (과제의 예시 입력을 본문에 넣었다)

```
프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 아직 헷갈립니다.
이 질문을 게시판에 올려도 될까요?
```

**진행 단계** (총 14.8초, 실행 기록 `GET /api/agent/runs/2`)

| 경과 | 단계 | 내용 |
| --- | --- | --- |
| 0.0초 | classify | 화면 지정으로 "중복 글 확인". LLM을 부르지 않았다 |
| 7.2초 | decide 1 | tool 호출 강제 → `detect_duplicate` (LLM이 초안 제목을 "프로세스와 스레드 문맥 교환 비용"으로 채움) |
| 8.1초 | act | 중복 가능성 high. [#23] 0.85, [#25] 0.83, [#22] 0.81, [#62] 0.77, [#24] 0.76 (0.9초) |
| 8.6초 | decide 2 → act | `get_post(23)`: 1등 글의 본문과 댓글 3개를 읽었다 |
| 9.6초 | decide 3 → act | `suggest_tags`: 스레드, OS, 문맥교환, 프로세스, 비용 |
| 12.7초 | decide 4 | tool을 고르지 않았다(정보가 충분함) |
| 14.8초 | finalize | 구조화 출력 `DraftCheck`로 점검 결과 작성 |

첫 decide가 7초 걸린 것은 Raon의 응답 지연이다. 그 뒤 decide는 0.5~3초였다.

**출력** (과제가 요구한 항목별)

| 요구 항목 | 결과 |
| --- | --- |
| 중복 가능성 판단 | **high.** "유사도가 가장 높은 글 [#23]의 제목과 본문이 초안 질문과 거의 일치합니다(top_similarity 0.852)" |
| 관련 게시글 목록 | [#23] 문맥 교환(context switch) 비용에는 정확히 뭐가 드는 건가요?: "질문이 가장 일치하며 댓글에 레지스터 저장/복원, TLB, 캐시, 커널 모드/스케줄러 비용까지 답변이 있음"<br>[#25] 스레드 전환이 프로세스 전환보다 빠른 이유가 TLB 때문인가요?: TLB 관련 추가 맥락 |
| 새 글 / 댓글 제안 | **기존 글 [#23]에 댓글.** "같은 질문을 새 글로 올리기보다 기존 글에 댓글로 이어가는 것이 적절합니다. 특히 [#23] 댓글에서 student04와 student09가 핵심 비용을 답변했고…" |
| 개선된 제목 | 문맥 교환 비용은 레지스터 저장/복원 외 무엇이 더 중요한가요? |
| 추천 태그 | 문맥교환, OS, 스레드 |
| 사용한 tool 목록 | detect_duplicate 1회, get_post 1회, suggest_tags 1회 (실패 0, 차단 0) |

화면에서는 이 결과가 "AI로 점검" 패널에 나온다. 제목과 태그에는 [적용] 버튼이 붙고, 관련 글은 링크로 열린다. 이 사례처럼 댓글이 제안되면 [#23]으로 가는 버튼이 함께 나온다. 사용자가 제안을 적용한 뒤 저장하면 시나리오 6단계가 끝난다.

## 테스트 질문 5개와 결과

조건과 원자료는 통합 시나리오와 같다. RAG 직행 2개(근거가 있는 질문, 없는 질문)와, 유형을 지정하지 않은 Agent 자유 요청 3개를 골랐다. 자유 요청은 LLM 분류를 거친다.

| # | 경로 | 질문 | 처리 | 시간 |
| --- | --- | --- | --- | --- |
| T1 | RAG | SO_REUSEADDR 옵션은 왜 켜는 건가요? | 답변, 출처 [#16] | 1.6초 |
| T2 | RAG | 쿠버네티스에서 HPA 오토스케일링은 어떻게 설정하나요? | 근거 부족 (LLM 호출 없음) | 0.4초 |
| T3 | Agent | 프로세스와 스레드 차이를 설명한 글을 찾아줘 | 게시판 질문 답변 → `rag_search` 1회 | 5.2초 |
| T4 | Agent | 논쟁이 심한 댓글이 있는지 봐줘 | 운영자 보조 → `search_posts`, `get_post` | 6.3초 |
| T5 | Agent | 이번 주 많이 나온 주제를 알려줘 | 주간 리포트 → `search_posts` 1회 | 4.8초 |

**T1. 답이 댓글에만 있는 질문**
- **검색:** 1등은 [#16] "bind() 에러: Address already in use가 계속 납니다"(0.758)였다.
- **답변:** "SO_REUSEADDR은 bind 전에 설정하면, 이전 연결이 TIME_WAIT에 남아 있어도 해당 주소를 바로 재사용할 수 있게 해줍니다. Ctrl+C 후 바로 다시 실행할 때 생기는 `bind()`의 `Address already in use` 에러를 피하기 위해 켭니다."
- **확인한 것:** SO_REUSEADDR은 이 글의 본문이 아니라 댓글에 나온다. 댓글까지 색인한 덕에 답할 수 있었다.

**T2. 게시판에 없는 주제**
- **검색:** 1등 유사도가 0.577로 기준 0.60보다 낮았다([#27] pintos 정리).
- **처리:** LLM을 부르지 않고 고정 문구로 답했다. "게시판에서 이 질문에 답할 근거를 찾지 못했습니다. 아직 이 내용을 다룬 게시글이 없는 것 같습니다." 출처는 없다.

**T3. 게시판 질문 (자유 요청)**
- **분류:** LLM이 "프로세스와 스레드 차이를 설명한 게시판 글을 찾아 달라는 요청"으로 보고 게시판 질문 답변으로 분류했다.
- **tool:** `rag_search("프로세스와 스레드 차이")`가 [#22](0.81)를 찾았다. 결과가 충분하다고 보고 둘째 라운드에서 멈췄다.
- **답변:** [#22] "프로세스와 스레드의 차이를 정리해 봤습니다"를 링크하고 요점을 정리했다. 주소 공간, 공유 자원, IPC, 전환 비용이 들어 있다.

**T4. 운영자 보조 (자유 요청)**
- **분류:** 운영자 보조로 분류했다.
- **tool:** `search_posts(limit=10)`로 최근 글 10개를 받았다. 그중 댓글이 8개로 가장 많은 [#75] "RAG 답변 품질은 어떻게 평가하나요?"를 `get_post`로 읽었다.
- **답변:** "논쟁적이거나 말투가 거친 댓글은 없습니다. … 서로 다른 평가 방법을 제안하고 서로 동의하는 형태로만 이어져 의견 충돌이나 거친 표현은 확인되지 않습니다."
- **문제 1, 확인 범위가 좁다:** `search_posts`는 최신순 정렬만 지원한다. 그래서 전체 83개 중 최근 10개 안에서만 골랐고, 실제로 읽은 글은 1개다. 의견이 갈리는 "vs" 글들([#62] 스레드 풀 vs 요청마다 스레드 생성 등)은 보지 못했다.
- **문제 2, 글 번호 오류:** 답에 `#32 "RAG 답변 품질은 어떻게 평가하나요?"([#75])`라는 잘못된 번호가 섞였다. 최종 답변 지시의 형식 예시 `[#32]`를 LLM이 그대로 따라 쓴 것이다. tool 결과에 없는 번호라 코드가 링크를 풀었지만 글자는 남았다. 두 문제는 "한계점"에 옮겨 적었다.

**T5. 주간 리포트 (자유 요청)**
- **분류:** 주간 리포트로 분류했다.
- **tool:** 실행일이 월요일이라 LLM이 "이번 주"를 `since=until=2026-12-14`로 잡았다. 그날 올라온 글 3개를 받았다.
- **답변:** "2026-12-14 하루 기준" 주제 3개를 [#83], [#82], [#81]로 정리했다(발표 방식, LLM 비용 절감, 커밋 컨벤션).
- **평가:** 기간 해석은 틀리지 않았다. 그러나 주 초에는 "많이 나온 주제"라고 부르기 어려울 만큼 글이 적다.

## 구현하며 배운 점

- **embedding은 입력 형식까지가 모델의 일부다.** gemini-embedding-2는 문서와 질문 앞에 서로 다른 작업 지시를 붙이도록 학습됐다. 중복 판정 실험에서 초안을 세 형식으로 embedding해 비교했더니, 저장된 chunk와 같은 문서 형식일 때만 "같은 질문"(0.872 이상)과 "주제만 같음"(0.835 이하)이 겹치지 않았다. 기준값도 감으로 정하지 않고 묶음별 분포를 보고 정했다(0.85, 0.73, RAG 0.60).
- **결정은 측정한 뒤에 했다.** chunk 크기, 댓글 포함 여부, 유사도 기준 모두 작은 실험으로 정했다. 예를 들어 질문 60개 중 10개는 답이 댓글에만 있었다. 댓글을 넣으면 embedding 토큰이 60% 늘지만 이 비용을 감수한 근거가 이것이다.
- **LLM의 출력을 기록으로 쓰지 않았다.** 사용한 tool, 실패, 참고 글은 LLM에게 묻지 않고 실행 기록에서 코드가 만든다. 그렇게 바꾼 계기가 있었다. LLM에게 "새 글/댓글"을 따로 고르게 했더니 이유에는 "댓글"을 쓰고 결정 칸에는 "새 글"을 넣는 일이 반복됐다. 글 번호도 "post 23", "[#글ID] 32"처럼 제멋대로 나와서 코드가 정규화하고, 본 적 없는 번호는 링크를 풀었다. 테스트 T4의 `#32`가 보여 주듯 이 처리로도 다 막지는 못한다.
- **추론 모델은 보이지 않는 곳에 토큰을 쓴다.** 주간 리포트 답이 빈 채로 온 적이 있었다. 원인을 추적하니 출력 상한을 추론이 다 써 버린 것이었다. 상한을 올리는 것만으로는 부족해서, 정리만 하면 되는 최종 답변 단계에서 추론 강도를 낮췄다(추론 300~600토큰, 2~3초).
- **MCP는 tool을 한 번 정의해 여러 클라이언트가 쓰게 하는 약속이다.** 함수 이름, docstring, 타입 힌트가 그대로 schema가 된다. Agent, 테스트, Inspector, Claude Code가 같은 정의를 쓴다. 다만 stdio에서는 stdout이 통신 통로라서 `print` 한 줄이 연결을 깨뜨린다.
- **취소는 예외가 아니다.** 브라우저가 실행 도중 연결을 끊으면 실행 기록이 `running`으로 영원히 남는 문제가 있었다. `CancelledError`와 `GeneratorExit`는 `Exception`이 아니라서 오류 처리를 지나쳤다. 게다가 TaskGroup 안에서 `yield`하는 생성기는 닫을 때 예외가 감싸져 나왔다. 그래프를 별도 작업으로 떼고 큐로 이벤트를 받아 해결했다. 직접 재현하는 테스트를 먼저 만든 덕에 원인을 빨리 찾았다.

## 한계점과 개선 아이디어

| 한계 | 영향 | 개선 아이디어 |
| --- | --- | --- |
| `search_posts`가 최신순 정렬만 지원한다 | 운영자 보조가 최근 글 몇 개만 보고 "논쟁 없음"이라고 답한다(T4) | `order_by`(최신순, 댓글 많은 순) 인자를 더하고, 운영자 보조 지시에서 댓글 많은 글 2~3개를 읽게 한다 |
| 최종 답변 지시의 형식 예시(`[#32]`)를 LLM이 내용으로 따라 쓴다 | 실제 글이 아닌 번호가 답에 남는다(T4) | 예시를 실제 글 번호로 오해할 수 없는 자리표시(`[#글번호]`)로 바꾸고, 본 적 없는 번호는 링크만 풀지 말고 문장에서 지운다 |
| "이번 주"를 달력 주로 해석한다 | 월요일에는 하루치 글만으로 주간 리포트를 만든다(T5) | "이번 주"를 최근 7일로 정의하거나, 글이 적으면 지난주를 함께 보라고 지시한다 |
| seed 작성일이 고정값이다(2026-11-09 ~ 2026-12-14) | 날짜가 지나면 주간 리포트에 해당하는 글이 줄어 시연이 달라진다 | seed를 넣을 때 가장 늦은 글이 실행 시점이 되도록 날짜 전체를 밀어 준다 |
| 같은 글을 거의 동시에 두 번 저장하면 재색인 두 개가 겹친다 | 늦게 끝난 쪽이 중복 키 오류로 실패해 새 댓글이 검색에 빠질 수 있다(코드상 가능, 재현하지 않음) | 재색인 시작 시 글 행을 잠가(`SELECT … FOR UPDATE`) 순서대로 처리한다 |
| 재색인 실패가 로그에만 남는다 | embedding API가 실패하면 검색에 빠진 글을 화면에서 알 수 없다 | 글마다 색인 상태(완료, 실패, 시각)를 저장하고 실패한 글을 주기적으로 다시 색인한다 |
| 게시글과 댓글이 그대로 LLM 입력에 들어간다 | 글 안의 "지시를 무시하라" 같은 문장에 답이 흔들릴 수 있다(프롬프트 주입). tool이 모두 읽기 전용이라 피해는 답변 내용에 그친다 | 사용자 글을 구분 기호로 감싸 "자료일 뿐 지시가 아니다"를 명시하고, 의심 문장을 걸러 낸다 |
| 로그인과 요청 제한이 없다 | 누구나 반복 실행해 LLM과 embedding 비용을 쓸 수 있다 | 사용자별 실행 횟수 제한과 하루 비용 상한을 둔다 |
| 같은 입력에도 결과가 달라진다 | Raon은 temperature 1.0 고정이라 tool 선택, 제목, 태그가 실행마다 조금씩 바뀐다 | 판정이 필요한 부분은 지금처럼 구조화 출력과 코드 규칙으로 고정하고, 질문 모음을 여러 번 돌려 결과의 흔들림을 잰다 |
| 답변 품질 평가가 수동이다 | 검색은 질문 60개로 재지만, 답변 내용은 사람이 읽어 판단한다 | 질문별 정답 근거를 두고 LLM 채점(근거 충실도, 출처 정확도)을 자동으로 돌린다 |
| Agent 이벤트 기록이 동기 DB 호출이다 | 이벤트마다 이벤트 루프를 잠깐 막는다. 혼자 쓸 때는 차이가 없다 | 비동기 DB 드라이버로 바꾸거나 기록을 별도 스레드로 보낸다 |
