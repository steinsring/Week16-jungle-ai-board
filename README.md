# AI 게시판 도우미

정글 학습 게시판에 RAG, MCP, Agent를 붙여, 게시글 데이터가 AI 검색, 도구 호출, 에이전트 판단에 어떻게 쓰이는지 직접 구현해 보는 프로젝트다.

> 게시판, RAG 질의응답, MCP tool 9개, Agent와 작성 화면의 "AI로 점검"까지 동작한다. 이 README는 과제가 요구한 항목의 요약이고, 자세한 설명과 측정 기록은 `docs/`에 있다.
>
> [RAG](docs/rag.md) · [MCP](docs/mcp.md) · [Agent](docs/agent.md) · [실행 결과와 한계점](docs/results.md) · [설계 결정](docs/decisions.md)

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

<details>
<summary>환경 변수 (<code>backend/.env</code>)</summary>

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

</details>

## 웹 화면

| 화면 | 경로 | 상태 |
| --- | --- | --- |
| 게시글 목록 | `/` | 제목, 작성자, 태그, 작성일, 댓글 수 |
| 게시글 상세 | `/posts/:id` | 본문, 댓글, 댓글 작성. "AI 요약"을 누르면 Agent가 글과 댓글을 읽고 흐름을 정리한다 |
| 게시글 작성 | `/new` | 제목, 본문, 태그, 작성자. "AI로 점검"을 누르면 Agent가 중복 가능성, 새 글/댓글 제안, 개선된 제목과 추천 태그([적용]), 관련 게시글을 보여 준다 |
| AI 도우미 | `/assistant` | "RAG 질문" 탭: 질문 입력, 답변(본문의 `[#ID]`는 게시글 링크), 참고 게시글 목록. 근거가 없으면 "근거 부족"을 보여 준다. "검색된 글"을 펼치면 검색된 글과 유사도, 답에 쓰였는지를 볼 수 있다. "Agent 요청" 탭: 자유 요청을 Agent가 분류하고 tool을 골라 처리한다 |

Agent를 부르는 화면은 모두 실행 단계(분류, 라운드별 tool 선택, tool 결과, 차단, 한도)를 도착하는 대로 보여 주고, 끝나면 사용한 tool, 실패한 tool과 이유, 알림, 참고 게시글 링크를 보여 준다.

<table>
  <tr>
    <td width="50%"><img src="docs/images/board-list.png" alt="게시글 목록: 제목, 작성자, 작성일, 댓글 수, 태그"><br><sub>게시글 목록</sub></td>
    <td width="50%"><img src="docs/images/post-ai-summary.png" alt="게시글 상세에서 AI 요약을 누른 결과: 사람별 의견 요약과 사용한 tool summarize_thread"><br><sub>게시글 상세의 "AI 요약" (<code>summarize_thread</code>)</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/assistant-rag.png" alt="RAG 질문: SO_REUSEADDR 질문의 답변, 참고 게시글 #16, 검색된 글 5개와 유사도"><br><sub>RAG 질문: 답변, 참고 게시글, 검색된 글과 유사도("답에 사용" 표시)</sub></td>
    <td><img src="docs/images/assistant-agent.png" alt="Agent 요청: 운영자 보조로 분류되어 다섯 라운드에 걸쳐 search_posts, search_comments, get_post를 부른 실행 단계 로그"><br><sub>Agent 요청: 분류, 라운드별 tool 선택과 결과, 걸린 시간</sub></td>
  </tr>
</table>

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

```mermaid
erDiagram
    posts ||--o{ comments : "댓글"
    posts ||--o{ post_tags : "태그 연결"
    tags ||--o{ post_tags : "태그 연결"
    posts ||--o{ chunks : "RAG 색인"
    agent_runs ||--o{ tool_calls : "run_id로 묶음"
    posts {
        int id PK
        string title
        text body
        string author
        timestamptz created_at
    }
    comments {
        int id PK
        int post_id FK
        string author
        text body
        timestamptz created_at
    }
    tags {
        int id PK
        string name UK
    }
    post_tags {
        int post_id FK
        int tag_id FK
    }
    chunks {
        int id PK
        int post_id FK
        int seq
        text text
        vector embedding "768차원"
    }
    agent_runs {
        int id PK
        text request
        string request_type
        text final_answer
        string status
        jsonb steps
        jsonb result
        timestamptz created_at
        timestamptz finished_at
    }
    tool_calls {
        int id PK
        int run_id FK
        string tool_name
        jsonb input
        jsonb output
        text error
        int duration_ms
        timestamptz created_at
    }
```

Seed 데이터(`backend/seed/posts.json`)는 2026년 11월 9일부터 12월 14일까지 6주 동안 쓰인 게시글 83개와 댓글 210개다(작성자 26명). 질문, 정리 글, 회고, 공지, 토론과 논쟁 스레드, 시연용으로 기존 글과 거의 같은 질문 5개(#46, #50, #57, #63, #67)를 넣었다. 처음 43개(#1~#43)로 chunking과 RAG 답변 실험을 했다.

## RAG 구현 방식

게시판 글을 검색해서 LLM 답변의 근거로 쓴다. 색인, 검색, 답변 생성 세 단계다.

```mermaid
flowchart TD
    subgraph IDX["1. 색인 · 저장한 글만 다시"]
        P["게시글<br/>제목 · 태그 · 본문 · 댓글"] --> D["한 문서로 합치기"]
        D --> C["160토큰 chunk<br/>앞 chunk와 28토큰 겹침"]
        C --> E1["embedding<br/>문서 형식 prefix"]
        E1 --> T[("chunks 테이블<br/>pgvector 768차원")]
    end
    subgraph SRCH["2. 검색 · retriever.py"]
        Q["사용자 질문"] --> E2["embedding<br/>질문 형식 prefix"]
        E2 --> K["cosine 유사도로<br/>가까운 chunk 10개"]
        K --> G["글 단위로 묶어 글 5개<br/>글 유사도 = 가장 가까운 chunk"]
    end
    subgraph GEN["3. 답변 생성 · rag.py"]
        J{"1등 유사도<br/>0.60 이상?"}
        L["상위 chunk 5개를 context로<br/>LLM 구조화 출력"]
        J2{"LLM이 근거 부족으로<br/>판단했나?"}
        N1["근거 부족 고정 문구<br/>LLM을 부르지 않음"]
        N2["근거 부족 고정 문구<br/>출처 비움"]
        A["답변 + 출처<br/>context에 있던 글만"]
    end
    T -. 비교 대상 .-> K
    G --> J
    J -- 아니오 --> N1
    J -- 예 --> L
    L --> J2
    J2 -- 예 --> N2
    J2 -- 아니오 --> A
```

| 단계 | 정한 것 | 근거 |
| --- | --- | --- |
| 문서 | 제목, 태그, 본문, 댓글을 한 문서로 합친다 | 실험 질문 60개 중 10개는 답이 댓글에만 있었다 |
| chunk | 160토큰 창, 28토큰 겹침 | chunking 실험에서 Recall@3 1.000, MRR 0.991로 가장 좋았다 |
| embedding | `gemini-embedding-2` 768차원. 문서와 질문 앞에 서로 다른 작업 지시(prefix)를 붙인다 | 형식을 맞춰 넣어야 "같은 질문 / 주제만 같음 / 무관"이 겹치지 않고 갈렸다 |
| 검색 | cosine 유사도 상위 chunk 10개를 글 단위로 묶어 글 5개. 인덱스 없이 전체 비교 | chunk 189개라 1ms 안에 끝나고 결과가 정확하다 |
| 근거 부족 | 1등 유사도가 0.60보다 낮으면 LLM을 부르지 않는다. 그 위는 LLM이 context를 보고 판단한다 | 관련 글이 있는 질문은 최소 0.626, 없는 질문은 최대 0.602였다 |
| 출처 | LLM이 낸 글 번호와 본문의 `[#ID]` 중 context에 있던 글만 | 지어낸 글 번호는 출처가 될 수 없다 |

평가: 답이 없는 질문 28회는 모두 근거 부족으로 판정했고, 답이 있는 질문 30회는 27회 성공했다(근거 부족 오판 0회). 자세히: [docs/rag.md](docs/rag.md)

## MCP 구현 방식과 tool 목록

게시판 기능을 tool 9개로 내놓는 MCP 서버(`backend/app/mcp_server.py`)를 공식 Python SDK로 만들었다. Agent, 테스트, 외부 클라이언트가 모두 같은 서버에 MCP 규격으로 붙는다.

```mermaid
flowchart LR
    subgraph CL["클라이언트"]
        A["Agent"]
        T["테스트"]
        CC["Claude Code<br/>MCP Inspector"]
        DM["mcp_demo"]
    end
    subgraph SV["MCP 서버 jungle-board"]
        M["middleware<br/>모든 tools/call을 tool_calls에 기록"]
        V["입력 검증<br/>Field 제약, SDK가 검사"]
        R["조회 tool 7개<br/>search_posts, get_post, search_comments,<br/>tag_stats, rag_search,<br/>detect_duplicate, suggest_tags"]
        G["생성 tool 2개<br/>summarize_thread, create_post_draft"]
        M --> V
        V --> R
        V --> G
    end
    A -- in-memory --> M
    T -- in-memory --> M
    CC -- stdio --> M
    DM -- stdio --> M
    R --> DB[("PostgreSQL<br/>posts, comments, chunks")]
    R --> EM["Gemini embedding"]
    G --> DB
    G --> LM["Raon 채팅 모델"]
```

| tool | 구분 | 하는 일 |
| --- | --- | --- |
| `search_posts` | 조회 | 키워드, 태그, 기간으로 글 검색. 최신순 또는 댓글 많은 순 |
| `get_post` | 조회 | 글 ID로 본문과 댓글 전체 |
| `search_comments` | 조회 | 여러 글의 댓글을 한 번에 글별로 묶어서 |
| `tag_stats` | 조회 | 기간 안 태그별 글 수와 댓글 수, 앞 기간과 비교 |
| `rag_search` | 조회 | 질문과 의미가 가까운 글과 원문 조각(RAG 리트리버) |
| `detect_duplicate` | 조회 | 새 글 초안과 비슷한 글, 중복 가능성 high / possible / low (기준 0.85, 0.73) |
| `suggest_tags` | 조회 | 비슷한 글들의 기존 태그로 추천 태그 계산 |
| `summarize_thread` | 생성 | 글과 댓글 요약, 사람별 의견, 답이 나왔는지 |
| `create_post_draft` | 생성 | 추천 제목, 본문 구성(소제목), 태그. 맞는 게시판 태그가 없으면 새 태그 후보 |

- **조회 tool은 LLM을 부르지 않는다.** 같은 입력이면 같은 결과가 나와 테스트하기 쉽다. 생성 tool 2개만 LLM을 부르고, 태그, 사람 이름, 글 ID처럼 코드로 정할 수 있는 칸은 코드가 정한다.
- **입력 검증, 오류, 로그:** 인자의 타입과 `Field` 제약이 schema가 되고 SDK가 먼저 검사한다. 실패는 MCP 표준 `isError`와 `[코드] 이유`(`not_found`, `invalid_input`, `embedding_quota`, `embedding_unavailable`, `llm_unavailable`)로 돌려준다. middleware가 모든 `tools/call`을 `tool_calls` 테이블에 남긴다.
- **연결:** Agent와 테스트는 in-memory로, Claude Code, MCP Inspector, `app.mcp_demo`는 stdio(`python -m app.mcp_server`)로 붙는다.

**tool 정의.** 함수에 `@mcp.tool()`을 붙이면 tool이 된다. 함수 이름, docstring, 인자 타입이 그대로 MCP의 tool 이름, 설명, 입력 schema가 된다. 그래서 tool 정의가 코드 한 곳에만 있다.

```python
@mcp.tool()
def get_post(post_id: Annotated[int, Field(ge=1, description="게시글 ID")]) -> PostDetail:
    """게시글 하나의 제목, 본문, 태그, 작성자, 작성일과 댓글 전체를 돌려준다."""
```

| 함수의 부분 | MCP에서 쓰이는 곳 |
| --- | --- |
| 함수 이름 | tool 이름 |
| docstring | tool 설명. LLM이 어떤 tool을 쓸지 고를 때 읽는다 |
| 인자 타입과 `Field` 제약 | 입력 JSON schema (예: `{"type": "integer", "minimum": 1}`). SDK가 함수를 부르기 전에 검사한다 |
| 반환 타입(Pydantic 모델) | 출력 schema. 결과는 `structured_content`로 나간다 |

**Agent와의 연결.** Agent는 tool 함수를 직접 부르지 않고 MCP 클라이언트로 서버에 붙는다. `tools/list`로 받은 schema를 LLM의 function calling 형식으로 바꿔 넘기고, LLM이 고른 tool을 `tools/call`로 부른다. Agent가 부르든 Claude Code가 부르든 같은 검증, 같은 오류 형식, 같은 로그 경로를 탄다.

```mermaid
sequenceDiagram
    participant G as Agent 그래프
    participant S as MCP 서버
    participant L as LLM
    G->>S: tools/list (in-memory MCP Client)
    S-->>G: tool 이름, 설명, 입력 schema
    Note over G: schema를 function calling 형식으로 바꾼다<br/>초안 tool은 title, body를 뺀다
    loop decide와 act
        G->>L: 유형별 tool 목록과 대화
        L-->>G: 고른 tool과 인자
        G->>S: tools/call, _meta에 board/run_id
        Note over S: middleware가 입력, 출력, 오류, 걸린 시간을 기록
        S-->>G: structured_content 또는 isError(오류 코드와 이유)
    end
```

자세히(생성 tool 측정, 태그 처리 흐름, 연결 명령, 테스트): [docs/mcp.md](docs/mcp.md)

## Agent 처리 흐름

LangGraph `StateGraph`로 노드 4개짜리 그래프를 직접 설계했다(`backend/app/agent.py`). tool은 MCP 서버에 붙어 `tools/list`로 받고 `tools/call`로 부른다.

```mermaid
flowchart TD
    IN(["요청"]) --> CLS["classify<br/>요청한 유형, 없으면 LLM 분류"]
    CLS --> DEC{"decide"}
    DEC -- "LLM이 tool을 고름<br/>첫 라운드는 반드시 고름" --> ACT["act<br/>호출마다 검사한 뒤 MCP tools/call"]
    ACT --> DEC
    DEC -- "LLM이 고르지 않음<br/>충분합니다" --> FIN["finalize<br/>최종 답변"]
    DEC -- "5라운드, tool 10개, 남은 tool 없음,<br/>LLM 실패: LLM을 부르지 않고 알림" --> FIN
    FIN --> OUT(["결과와 실행 기록"])
```

| 요청 유형 | 예시 | 쓸 수 있는 tool |
| --- | --- | --- |
| 게시판 질문 답변 | "프로세스와 스레드 차이를 설명한 글을 찾아줘" | `rag_search`, `search_posts`, `get_post` |
| 중복 글 확인 | "이 질문을 새 글로 올려도 될까?" ("AI로 점검") | `detect_duplicate`, `get_post`, `suggest_tags`, `search_posts` |
| 글쓰기 보조 | "제목과 태그를 추천해줘" | `create_post_draft`, `detect_duplicate`, `search_posts`, `get_post` |
| 댓글 요약 | "이 게시글 댓글 흐름을 정리해줘" ("AI 요약") | `summarize_thread`, `get_post`, `search_posts` |
| 운영자 보조 | "논쟁이 심한 댓글이 있는지 봐줘" | `search_posts`, `search_comments`, `get_post` |
| 주간 리포트 | "이번 주 많이 나온 주제를 알려줘" | `tag_stats`, `search_posts`, `get_post` |

| 과제 필수 항목 | 지키는 곳 |
| --- | --- |
| 사용자 요청 유형 분류 | `classify` (LLM 구조화 출력, 또는 요청한 유형: "AI로 점검", "AI 요약" 버튼이 요청에 담아 보낸 유형) |
| RAG 검색 또는 MCP tool 최소 1회 호출 | `decide`의 첫 라운드 `tool_choice="required"`, "기타"도 게시판 질문으로 처리 |
| 최대 반복 횟수 | `decide`: 5라운드, tool 10개 |
| 같은 tool 무한 반복 방지 | `act`: 같은 인자 재호출 차단, tool별 3회 제한 |
| tool 실패 이유를 최종 답변에 반영 | `act`가 오류를 LLM에게 돌려주고, `finalize`가 실패를 프롬프트에 넣고 `failures`를 붙인다 |
| 최종 답변에 사용한 tool 목록 | `finalize`가 실행 기록으로 `tools_used`를 만든다 |
| Agent 실행 과정 로그 저장 | `agent_runs.steps`, `tool_calls`(`run_id`로 묶임). 화면에는 SSE로 단계마다 보낸다 |

- **기록은 코드가 만든다.** 사용한 tool, 실패, 참고 글, 새 글/댓글 제안, 글 번호와 사람 이름 표기는 LLM에게 맡기지 않고 실행 기록과 tool 결과로 코드가 정한다.
- **초안은 코드가 넣는다.** 초안 tool의 `title`, `body`는 LLM에게 보이지 않고 코드가 사용자 원문을 넣는다. LLM이 옮겨 적으면 판정이 흔들렸고(0.82~0.85), 긴 초안을 옮기는 데 12초가 걸렸다. 바꾼 뒤 첫 tool 선택은 0.5~1.5초다.

자세히: [docs/agent.md](docs/agent.md)

## 통합 시나리오 실행 결과

작성 화면에서 제목과 태그를 비우고 과제의 예시 입력을 본문에 넣은 뒤 "AI로 점검"을 눌렀다(2026-12-14, 게시글 83개, `raon-1-mini`, `gemini-embedding-2`).

```
프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 아직 헷갈립니다.
이 질문을 게시판에 올려도 될까요?
```

<img src="docs/images/new-post-ai-check.png" width="100%" alt="작성 화면의 AI로 점검 결과: 겹치는 글 있음, 기존 글 #23에 댓글 달기 제안, 중복 판단 유사도 0.833, 추천 제목과 태그의 적용 버튼, 관련 게시글 #23, 사용한 tool">

아래 표는 실행 기록 `GET /api/agent/runs/23`의 결과다. 위 캡처는 같은 입력을 화면에서 다시 실행한 것이라 문장이 조금 다르다.

| 요구 항목 | 결과 |
| --- | --- |
| 중복 가능성 판단 | **possible.** "가장 유사한 글([#23])의 유사도가 0.833으로 'possible' 수준입니다. 초안도 같은 주제라 새 글보다 기존 글에 댓글로 이어가는 것이 적절합니다." |
| 관련 게시글 목록 | [#23] 문맥 교환(context switch) 비용에는 정확히 뭐가 드는 건가요?: "제목과 본문이 모두 문맥 교환 비용을 묻고 있으며, 댓글에 레지스터/TLB/캐시 간접 비용과 커널 모드·스케줄러 비용에 대한 답변이 이미 달려 있음."<br>[#25] 스레드 전환이 프로세스 전환보다 빠른 이유가 TLB 때문인가요?: "유사하지만 주로 TLB/주소 공간 차이에 초점." |
| 새 글 / 댓글 제안 | **기존 글 [#23]에 댓글.** "기존 글 [#23] 댓글에 질문 내용을 이어가고, 추가 궁금한 점을 달면 됩니다." |
| 개선된 제목 | 문맥 교환 비용의 간접 비용 부분이 헷갈려요 (캐시와 TLB) |
| 추천 태그 | 문맥교환, OS, 스레드 |
| 사용한 tool 목록 | detect_duplicate 1회, get_post 2회, suggest_tags 1회 (실패 0, 차단 0) |

같은 입력을 5번 돌려 5번 모두 [#23] 유사도 0.833(possible)과 [#23]에 댓글 달기 제안이 나왔다. 유사도는 high 기준(0.85)에 조금 못 미치지만, Agent가 [#23]의 댓글을 읽고 답이 이미 있다고 보아 댓글을 권했다. 단계별 시각과 고치기 전후 비교: [docs/results.md](docs/results.md)

## 테스트 질문 5개와 결과

| # | 경로 | 질문 | 결과 | 시간 |
| --- | --- | --- | --- | --- |
| T1 | RAG | SO_REUSEADDR 옵션은 왜 켜는 건가요? | 출처 [#16]으로 답했다. 답은 본문이 아니라 댓글에 있었다 | 1.6초 |
| T2 | RAG | 쿠버네티스에서 HPA 오토스케일링은 어떻게 설정하나요? | 1등 유사도 0.577이라 LLM을 부르지 않고 근거 부족 | 0.5초 |
| T3 | Agent | 프로세스와 스레드 차이를 설명한 글을 찾아줘 | 게시판 질문으로 분류 → `rag_search` 1회로 [#22]를 찾았다 | 19.4초 |
| T4 | Agent | 논쟁이 심한 댓글이 있는지 봐줘 | 운영자 보조 → `search_posts` 1회, `search_comments` 3회. 잘린 글을 다시 불러 [#32]의 거친 논쟁을 찾았다 | 15.7초 |
| T5 | Agent | 이번 주 많이 나온 주제를 알려줘 | 주간 리포트 → `tag_stats` 1회, `search_posts` 2회. 최근 7일 글 19개를 주제 4개로 묶었다 | 4.9초 |

T3의 19.4초 중 15.5초는 분류 호출 한 번이었다(다른 실행은 0.5~0.9초). 질문마다의 답변, 고치기 전후 비교: [docs/results.md](docs/results.md)

## 구현하며 배운 점

- **embedding은 입력 형식까지가 모델의 일부다.** 같은 초안을 세 형식으로 넣어 보니, 저장된 chunk와 같은 문서 형식일 때만 "같은 질문"과 "주제만 같음"이 겹치지 않았다.
- **결정은 측정한 뒤에 했다.** chunk 크기, 댓글 포함, 유사도 기준을 모두 작은 실험으로 정했다. 댓글을 넣으면 embedding 토큰이 60% 늘지만, 질문 6개 중 1개는 답이 댓글에만 있었다.
- **LLM의 출력을 기록으로 쓰지 않았다.** "새 글/댓글"을 따로 고르게 하자 이유와 결정이 엇갈렸고, 글 번호와 사람 이름도 제멋대로 바꿔 썼다. 확인할 수 있는 값은 코드가 정한다.
- **LLM은 빈 칸을 채운다.** "상황, 해 본 것, 궁금한 점"이라는 틀을 주자 초안에 없는 "해 본 것"을 3번 모두 지어냈고, 지시 속 예시 번호 `[#32]`도 실제 글처럼 옮겨 썼다. 지시로 막기보다 출력 칸을 줄이는 쪽이 확실했다.
- **느린 곳은 재 봐야 안다.** 글쓰기 보조가 느린 이유를 최종 답변으로 짐작했지만, 실제로는 LLM이 긴 초안을 tool 인자로 옮겨 적는 데 12초를 썼다.
- **tool을 더하면 Agent가 고를 거리가 생긴다.** `search_comments`를 더하자, 결과의 전체 개수(`total`)를 본 Agent가 안내문에 없던 행동으로 잘린 글을 다시 불렀다.
- **취소는 예외가 아니다.** 브라우저가 연결을 끊을 때의 `CancelledError`, `GeneratorExit`는 `Exception`이 아니라 기록이 `running`으로 남았다. 재현 테스트를 먼저 만들어 원인을 찾았다.

## 한계점과 개선 아이디어

| 한계 | 개선 아이디어 |
| --- | --- |
| LLM 출력이 실행마다 흔들린다. 점검 설명 칸이 가끔 한 마디로 나오고, 요약의 "답이 나왔는지"가 9번 중 3번 뒤집혔고, RAG 출처가 5번 중 1번 비었다 | 설명이 tool 결과와 맞는지 LLM 채점으로 확인하고, 판단 칸은 여러 번 물어 다수결로 정한다 |
| 게시글과 댓글이 그대로 LLM 입력에 들어간다(프롬프트 주입). tool이 읽기 전용이라 피해는 답변 내용에 그친다 | 사용자 글을 구분 기호로 감싸 "자료일 뿐 지시가 아니다"를 모든 단계에 명시하고, 의심 문장을 걸러 낸다 |
| 로그인과 요청 제한이 없어 누구나 LLM과 embedding 비용을 쓸 수 있다 | 사용자별 실행 횟수 제한과 하루 비용 상한을 둔다 |
| 재색인 실패가 로그에만 남고, 같은 글을 동시에 두 번 저장하면 재색인이 겹칠 수 있다 | 글마다 색인 상태를 저장해 다시 색인하고, 재색인 시작 때 글 행을 잠근다 |
| seed 작성일이 고정값이라 날짜가 지나면 주간 리포트 시연이 달라진다 | seed를 넣을 때 가장 늦은 글이 실행 시점이 되도록 날짜를 밀어 준다 |
| 답변 품질 평가가 수동이다 | 질문별 정답 근거를 두고 LLM 채점(근거 충실도, 출처 정확도)을 자동으로 돌린다 |

전체 목록(15개)과 각각의 영향: [docs/results.md](docs/results.md)
