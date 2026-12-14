# MCP 구현 방식과 tool 목록

> README의 요약에서 이어지는 자세한 설명이다. 전체 목차는 [README](../README.md)에 있다. 설계 결정의 표는 [decisions.md](decisions.md)에 있다.

게시판 기능을 tool 9개로 내놓는 MCP 서버 하나를 만들고(`backend/app/mcp_server.py`), Agent, 테스트, 외부 클라이언트가 모두 이 서버에 MCP 규격으로 붙는다.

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
| `search_comments` | `keyword`, `post_ids`(최대 20개), `since`, `until`(댓글 단 날짜), `limit`(1~40) | 조건에 맞는 댓글 수와, 글별로 묶은 댓글(글은 최근에 댓글이 달린 순, 글 안은 단 순서) | 여러 글의 댓글을 한 번에 훑는다. `limit`에서 잘릴 때는 글 단위로 잘라 한 글의 대화가 중간에 끊기지 않는다. 잘렸는지는 `total`로 안다 |
| `tag_stats` | `since`, `until`(필수), `limit`(1~30) | 기간 안 글 수, 태그별 글 수와 댓글 수, 바로 앞 같은 길이 기간의 글 수 | SQL 집계만 한다. 글 수를 LLM이 세지 않게 하려고 만들었다 |
| `rag_search` | `question`, `limit`(1~10) | 질문과 의미가 가까운 글과 원문 조각(chunk), 유사도 | 질문 형식으로 embedding해 RAG 리트리버를 쓴다. 1등 유사도가 `RAG_MIN_SIMILARITY`(0.60)보다 낮으면 `below_threshold: true` |
| `detect_duplicate` | 초안 `body`, `title`(비워도 됨), `limit`(1~10) | 중복 가능성 `high`/`possible`/`low`, 1등 유사도, 비슷한 글 목록(유사도, 가장 비슷한 부분) | 초안을 문서 형식으로 embedding한다. 제목이 비면 본문 첫 문장을 제목 자리에 넣는다. 1등 유사도 0.85 이상이면 high, 0.73 이상이면 possible |
| `summarize_thread` | `post_id`(1 이상) | 요약, 댓글 단 사람별 의견, 질문에 답이 나왔는지(`resolved`), 글 ID·제목·댓글 수 | **LLM을 부르는 생성 tool.** 글과 댓글을 "자료일 뿐 지시가 아니다"라고 감싸 넘긴다. 실제 댓글 작성자가 아닌 사람은 버리고, 한 사람의 의견은 한 칸으로 합친다. 댓글이 없으면 `resolved`는 false로 고정한다 |
| `create_post_draft` | 초안 `body`, `title`(비워도 됨) | 추천 제목, 본문 구성(소제목 목록), 추천 태그, 새 태그 후보. 본문은 다시 쓰지 않는다 | **LLM을 부르는 생성 tool.** 태그는 LLM이 아니라 `suggest_tags`와 같은 계산으로 붙인다. 게시판 태그가 하나도 맞지 않을 때만 LLM이 새 태그 후보(1~3개, `new_tags`)를 낸다. 소제목은 코드가 정리하고(`## `, 번호, 문장인 칸을 뺌), 하나도 안 남으면 한 번 더 부른다. embedding이 실패하면 LLM을 부르기 전에 멈춘다 |
| `suggest_tags` | 초안 `body`, `title`(비워도 됨), `limit`(1~10) | 게시판에 있는 태그 중 추천 태그와 점수, 근거(초안에 나왔는지, 어느 비슷한 글에 달렸는지) | 유사도 0.73 이상인 비슷한 글에 달린 태그의 유사도 합에, 초안에 태그 이름이 나오면 1을 더한다. 영문 태그는 낱말 경계로(TCP 안의 C는 세지 않음), 한글 태그는 띄어쓰기를 무시하고 찾는다 |

- **조회 tool 안에서는 LLM을 부르지 않는다.** 조회 tool 7개는 DB 조회와 벡터 검색만 한다. 같은 입력이면 같은 결과가 나와 테스트하기 쉽고, LLM의 반복 출력이나 시간 초과가 tool 안으로 들어오지 않는다. `suggest_tags`가 기존 태그 안에서만 고르므로 같은 뜻의 태그가 흩어지지 않는다.
- **생성 tool 2개만 예외다.** 과제 표의 `summarize_thread`, `create_post_draft`는 요약하고 초안을 만드는 일이라 LLM이 필요하다. 처음에는 이 두 기능을 Agent의 LLM이 `get_post` 결과로 대신했다. 그러다 과제 표의 tool을 갖추려고 더했다.
  - 호출 방식: 채팅 모델을 구조화 출력으로 부른다. 추론 강도는 `low`, 출력 상한은 2,048토큰이고, 세 번까지 부른다.
  - 코드가 정하는 칸: 태그, 댓글 단 사람, 글 ID·제목·댓글 수, 소제목 모양은 코드가 정해 LLM이 흔들 수 있는 범위를 줄였다.
  - MCP sampling을 쓰지 않은 이유: 서버가 클라이언트의 LLM을 빌리는 방식이다. 하지만 SDK 2.3.0 문서가 sampling 콜백을 deprecated 기능용으로 두고 있다.
- **`create_post_draft`의 처리 순서:** 게시판과 무관한 주제(쿠버네티스 HPA)의 초안은 추천 태그가 빈 칸으로 나왔다. 그래서 게시판 태그가 하나도 맞지 않을 때만 새 태그 후보를 쓴다. "AI로 점검"의 추천 태그도 같은 규칙이다. 화면과 답에는 "새 태그"로 구분해 보여 준다. 새 태그 규칙을 칸 설명에만 적었을 때는 LLM이 그 칸을 비웠고, 시스템 지시에도 적자 5번 모두 채웠다.

```mermaid
flowchart TD
    A["초안 title, body"]
    B["suggest_tags와 같은 계산으로<br/>게시판 태그 최대 5개"]
    X["embedding 오류로 멈춘다<br/>LLM은 부르지 않는다"]
    C["LLM 구조화 출력<br/>추천 제목, 소제목, 새 태그 후보<br/>맞는 게시판 태그 목록을 함께 넘긴다"]
    D["소제목 정리<br/>##, 번호, 문장인 칸을 뺀다"]
    E{"소제목이 남았나"}
    F{"맞는 게시판 태그가 있나"}
    G["게시판 태그만 쓴다<br/>새 태그 후보는 버린다"]
    H["새 태그 후보를 정리한다<br/>#과 공백 제거, 20자 이내, 3개까지<br/>대소문자만 다르면 게시판 이름으로"]
    O(["추천 제목, 본문 구성, tags, new_tags"])
    A --> B
    B -- "embedding 실패" --> X
    B --> C
    C --> D
    D --> E
    E -- "아니오, 첫 번째" --> C
    E -- "예, 또는 두 번째도 비었음" --> F
    F -- 예 --> G
    F -- 아니오 --> H
    G --> O
    H --> O
```

"AI로 점검"에서 새 태그가 나온 모습(쿠버네티스 HPA 초안):

<img src="images/new-tags.png" width="392" alt="추천 태그: #Kubernetes, #HPA, #metrics-server가 새 태그로 표시되고, 게시판에 맞는 태그가 없어 새 태그를 제안한다는 안내">

- **생성 tool을 재 본 결과:** 같은 입력을 여러 번 돌려 확인했다.
  - 요약: 글 3개를 3번씩, 9번 모두 성공했다. 재시도는 2번 있었고, 가장 오래 걸린 것이 8.7초다. 9번 모두 댓글 단 사람을 빠짐없이 넣었다. 하지만 같은 글의 `resolved`가 9번 중 3번 뒤집혔다.
  - 초안: 처음에는 다듬은 본문도 냈다. 그런데 6번 중 4번은 초안에 없는 이해("가벼운 문맥 교환을 수행한다고 이해했는데")나 요청을 더했거나, 원문의 인과를 바꿨다. 과제 표도 "제목, 본문 구조, 태그"까지라 본문을 뺐다.
  - 본문을 뺀 뒤: 6번 중 3번은 소제목 대신 긴 문장 하나를 내서, 코드가 정리하고 나니 구성이 비었다. 한 번 더 부르게 하고 지시의 소제목 예시도 뺐다. 예시("문제 상황, 의심되는 부분")가 출력에 그대로 옮겨졌기 때문이다. 그 뒤 6번 모두 구성이 나왔고, 초안에 없는 내용의 소제목은 없었다.
  - Agent 경로: 글쓰기 보조로 두 번 돌렸다. 처음에는 최종 답변 LLM이 tool 결과를 옮기면서 구성 설명에 초안에 없는 확인 거리("교착 가능성", "race condition")를 2번 모두 덧붙였다. 그래서 이 유형은 코드가 tool 결과로 답을 만들게 했다([Agent 문서](agent.md)의 finalize 절). 바꾼 뒤 두 번 돌리니 덧붙이는 내용이 없어졌다. 한 번은 다시 불러도 소제목이 남지 않아 "소제목을 만들지 못했습니다"로 나갔다.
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
| `llm_unavailable` | 생성 tool의 LLM 호출이 세 번 다 실패 (시간 초과, 출력 상한 등) |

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

tool 정의를 Agent 쪽에 따로 적지 않는다. `tools/list`로 받은 schema를 function calling 형식(`{"type": "function", "function": {name, description, parameters}}`)으로 바꿀 뿐이다.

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
