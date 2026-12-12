# Week16 Jungle AI Board 2~4단계 명세서 (RAG · MCP · Agent)

1단계 게시판과 MongoDB 위에 라온 API(`raon-1-mini`)와 로컬 임베딩(`intfloat/multilingual-e5-small`)을 연결해 RAG, MCP, Agent 기능을 단계별로 붙인다.

## 1. 공통 AI 환경 설정

### 환경 변수 (`.env.example`, `config.py`)

```text
MONGO_URI=mongodb://localhost:27017
MONGO_DB_NAME=jungle_ai_board
FLASK_PORT=5000

RAON_API_KEY=
RAON_BASE_URL=https://raon-api.krafton.ai/v1
RAON_MODEL=raon-1-mini
EMBEDDING_MODEL=intfloat/multilingual-e5-small
RAG_CHUNK_SIZE=500
RAG_CHUNK_OVERLAP=100
RAG_TOP_K=4
RAG_MIN_SCORE=0.85
AGENT_MAX_STEPS=5
```

- `RAON_API_KEY`는 `.env` 파일에서만 읽으며 코드, 로그, 응답 JSON에 노출하지 않는다.
- `services/llm_client.py`: `openai.OpenAI(api_key=RAON_API_KEY, base_url=RAON_BASE_URL)` 클라이언트를 생성해 채팅(`chat.completions.create`)과 도구 호출을 제공한다. `RAON_API_KEY`가 비어 있으면 `MissingApiKeyError`를 발생시킨다.

---

## 2. 2단계: RAG 구현 명세

### MongoDB 벡터 저장소 (`db/mongo.py`, `post_chunks` 컬렉션)

- `get_post_chunks_collection()`: `post_chunks` 컬렉션을 반환하고 `chunk_id` 유니크 인덱스와 `post_id` 일반 인덱스를 만든다.
- 문서 스키마:

```json
{
  "chunk_id": "post_001#0",
  "post_id": "post_001",
  "title": "프로세스와 스레드, 문맥 교환 비용은 왜 다른가요?",
  "tags": ["OS", "프로세스", "스레드", "문맥교환"],
  "chunk_index": 0,
  "text": "[제목] ...",
  "embedding": [0.012, -0.034],
  "updated_at": "2026-12-11T21:40:00"
}
```

### 임베딩 서비스 (`services/embedding_service.py`)

- 라온 API가 `/v1/embeddings`를 제공하지 않으므로 `sentence-transformers`의 `intfloat/multilingual-e5-small` 모델을 지연 로드 싱글턴으로 사용한다.
- `multilingual-e5` 규칙에 맞춰 문서를 임베딩할 때는 `"passage: "` 접두사를, 질문을 임베딩할 때는 `"query: "` 접두사를 붙인다.
- `normalize_embeddings=True`로 정규화된 벡터(`list[float]`)를 반환해 내적만으로 코사인 유사도를 계산할 수 있게 한다.

### RAG 서비스 (`services/rag_service.py`) 및 인덱싱 스크립트 (`db/index_rag.py`)

1. **`build_post_document(post)`**
   - `[제목]`, `[태그]`, `[본문]`, `[댓글]`을 순서대로 합쳐 하나의 문서 문자열로 만든다.
2. **`chunk_text(text, chunk_size=500, overlap=100)`**
   - `chunk_size` 이하의 텍스트는 그대로 1개 조각으로 반환한다.
   - 긴 본문은 `chunk_size` 글자 단위로 자르고 앞뒤 `overlap` 글자를 겹쳐 맥락 단절을 줄인다.
3. **`index_post(post)` / `reindex_all_posts()`**
   - `index_post(post)`는 `post["id"]`에 속한 기존 `post_chunks`를 삭제한 뒤 새 청크와 임베딩을 저장한다.
   - `db/index_rag.py`는 저장소 루트에서 `python db/index_rag.py`로 실행하며 전체 게시글을 일괄 인덱싱해 `인덱싱 완료: 게시글 N건 / 청크 M개`를 출력한다.
4. **자동 동기화 (`services/post_service.py`)**
   - `create_post`와 `add_comment`가 DB 저장을 마친 뒤 `index_post(post)`를 호출해 새 글과 댓글을 바로 검색 대상에 반영한다.
   - 임베딩 모델이 아직 내려받아지지 않았거나 오프라인 테스트 중 예외가 나면 경고 로그만 남기고 게시글·댓글 저장 응답은 정상 반환한다.
5. **`retrieve_chunks(question, top_k=4, min_score=None)`**
   - 질문 임베딩과 `post_chunks` 전체 벡터의 코사인 유사도를 `numpy`로 계산한다.
   - `min_score`(기본값 `RAG_MIN_SCORE`) 이상인 청크만 점수 내림차순으로 최대 `top_k`개 뽑는다.
   - 반환 형식:
     - `chunks`: `[{"chunk_id", "post_id", "title", "score", "text"}]`
     - `sources`: `post_id` 기준으로 중복 제거한 최고 점수 목록 `[{"id", "title", "score"}]`
6. **`ask_rag(question)`**
   - 검색된 청크가 없으면 LLM을 호출하지 않고 아래 응답을 바로 돌려준다.
     ```json
     {
       "answer": "게시판에 관련 근거가 부족합니다. 질문 키워드를 바꾸거나 새 글로 질문해 보세요.",
       "sources": [],
       "sufficient": false
     }
     ```
   - 검색된 청크가 있으면 `[post_id] 제목`과 발췌 본문을 컨텍스트로 묶어 라온 모델(`raon-1-mini`)에 전달한다. 프롬프트에는 제공된 게시글 근거만 사용해 답하고 참고 게시글 ID를 밝히도록 지시한다.

### 2단계 API 및 화면 연결

- `POST /api/rag/ask` (`routes/ai.py`):
  - 입력: `{"question": "..."}`
  - 검증: `question`이 문자열이 아니거나 공백이면 `400` `{"error": "질문을 입력해 주세요."}`
  - 키 누락 시 `503` `{"error": "RAON_API_KEY가 설정되지 않았습니다."}`
  - 성공 시 `200` `{"answer": "...", "sources": [{"id": "post_001", "title": "...", "score": 0.85}], "sufficient": true|false}`
- 2단계에서는 `POST /api/agent/run`을 계속 `501` 상태로 둔다.
- `templates/assistant.html`, `static/js/assistant.js`, `static/css/style.css`:
  - 답변을 `#answer`에 표시한다.
  - `#references`에 참고 게시글 목록을 `/posts/<id>` 링크와 유사도 백분율로 렌더링한다. `sources`가 비어 있으면 `"참고할 만한 관련 게시글을 찾지 못했습니다."`를 표시한다.

---

## 3. 3단계: MCP 구현 명세

### 대상 파일 및 구조

- `db/mongo.py`: `get_tool_logs_collection()` 추가(`called_at`, `tool_name` 인덱스 생성).
- `db/seed.py`: 시드 게시글 32건의 `created_at`을 현재 시각 기준 최근 14일 범위(절반은 최근 7일 이내, 절반은 8~14일 전)로 분포시킨다. 이미 시드된 DB의 `post_001`~`post_032` 작성일만 갱신하고 사용자 글과 댓글은 보존하는 `--refresh-dates` 옵션을 제공한다.
- `services/tool_service.py`: 3개 도구의 입력 검증, 실행 로직, 구조화된 오류 반환, `tool_logs` 저장(`execute_tool`, `TOOL_DEFINITIONS`)을 담당한다.
- `mcp_server/server.py`: 파이썬 표준 라이브러리만 사용하는 표준 MCP stdio JSON-RPC 2.0 서버(`initialize`, `ping`, `tools/list`, `tools/call`). `handle_request(req)` 함수를 외부에 노출해 독립 stdio 실행과 4단계 Agent의 인프로세스 호출을 함께 지원한다.

### 구현할 MCP Tool 3종

| Tool 이름 | 입력 파라미터 | 역할 |
|---|---|---|
| `search_posts` | `query?`, `tag?`, `days?`, `date_from?`, `date_to?`, `limit?` (기본 `10`, 최대 `30`) | 키워드·태그·기간(`days` 또는 `YYYY-MM-DD` 구간)으로 게시글 검색 |
| `get_post` | `post_id` (필수 문자열) | 게시글 ID로 제목, 본문, 태그, 댓글 전체 조회 |
| `suggest_tags` | `title` (필수), `body` (필수) | 기존 게시판 태그 목록을 참고해 추천 태그 2~5개와 개선 제목을 라온 API로 생성 |

### 세부 동작 및 필수 요구사항

1. **`search_posts`**
   - `query`, `tag`는 문자열인지 검사한다. `days`는 `bool`이 아닌 양의 정수만 허용한다. `date_from`, `date_to`는 `YYYY-MM-DD` 형식과 `date_from <= date_to`를 검사한다. `limit`은 `1~30` 범위 정수만 허용한다.
   - `created_at` 내림차순으로 정렬해 `{"ok": true, "posts": [...], "total": N}`을 반환한다.
2. **`get_post`**
   - `post_id`가 공백이 아닌 문자열인지 검사한다.
   - 존재하면 `{"ok": true, "post": {...}}`를, 없으면 `{"ok": false, "error": "게시글을 찾을 수 없습니다."}`를 반환한다.
3. **`suggest_tags`**
   - `title`과 `body`가 모두 공백이 아닌 문자열인지 검사한다.
   - MongoDB `posts`의 기존 태그 목록을 조회해 라온 API(`raon-1-mini`) 프롬프트에 참고로 넘기고, JSON(`{"suggested_tags": [...], "improved_title": "..."}`)을 파싱해 중복과 공백을 제거한 태그 2~5개와 개선 제목을 반환한다.
   - API 키 누락, LLM 호출 실패, JSON 파싱 실패 시 예외를 던지지 않고 `{"ok": false, "error": "..."}`를 반환한다.
4. **입력 검증 · 오류 응답 · 호출 로그 (`tool_logs` 컬렉션)**
   - 잘못된 입력이나 실행 실패는 구조화된 오류 응답(`{"ok": false, "error": "..."}`, MCP `isError: true`)으로 반환한다.
   - `execute_tool(tool_name, arguments)`는 성공·실패를 가리지 않고 매 호출마다 `tool_name`, `arguments`, `ok`, `error`, `duration_ms`, `called_at`을 MongoDB `tool_logs`에 저장한다. (DB 로그 저장이 실패해도 도구 실행 자체는 중단하지 않고 경고 로그만 남긴다.)
   - MCP `tools/call` 결과는 `{"content": [{"type": "text", "text": "<JSON 문자열>"}], "isError": not result["ok"]}` 형식을 따른다.

---

## 4. 4단계: Agent 및 통합 시나리오 명세

### 대상 파일 및 구조

- `db/mongo.py`: `get_agent_logs_collection()` 추가(`created_at`, `request_type` 인덱스 생성).
- `services/agent_service.py`: 요청 분류, 도구 호출 루프, 안전장치, `agent_logs` 저장 담당.
- `routes/ai.py`: `POST /api/agent/run` 엔드포인트 연결.
- `templates/assistant.html`, `static/js/assistant.js`, `static/js/detail.js`, `static/js/write.js`, `static/css/style.css`: RAG/Agent 전환 UI, 상세 요약, 작성 초안 점검 연결.

### 지원할 요청 유형 4종 및 분류 규칙

1. `"게시판 질문 답변"`: 예 `"프로세스와 스레드 차이를 설명한 글을 찾아줘"` → `rag_search` 또는 `search_posts` + `get_post`
2. `"중복 글 확인"`: 예 `"이 질문을 새 글로 올려도 될까?"` 또는 `action == "check_draft"` → `rag_search` + `get_post` + `suggest_tags`
3. `"글쓰기 보조"`: 예 `"제목과 태그를 추천해줘"` → `suggest_tags`
4. `"댓글 요약"`: 예 `"이 게시글 댓글 흐름을 정리해줘"` 또는 `action == "summarize_thread"` → `get_post`

- 명시적 `action`이 들어오면 매핑(`summarize_thread` → `"댓글 요약"`, `check_draft` → `"중복 글 확인"`)을 우선 사용한다.
- 자유 입력 `prompt`는 키워드 규칙으로 먼저 분류하고, 경계가 불분명할 때만 라온 API로 4개 라벨 중 하나를 고른다.

### Agent가 사용하는 도구 및 호출 경로

- **`rag_search(query, top_k=4, min_score=None)`**: `services/rag_service.py`의 `retrieve_chunks()`를 호출한다. `"중복 글 확인"`(`check_draft`)에서는 기본 임계값보다 조금 넓은 `0.80` 기준을 허용해 유사 후보를 빠짐없이 찾는다.
- **`search_posts`, `get_post`, `suggest_tags`**: 반드시 `mcp_server.server.handle_request({"jsonrpc": "2.0", "id": ..., "method": "tools/call", "params": {"name": ..., "arguments": ...}})`로 호출한다. MCP 입력 검증과 `tool_logs` 기록을 그대로 거치기 위함이다.

### 필수 안전장치 및 로그

- **최소 1회 도구 호출 보장**: 첫 번째 턴에서는 `tool_choice="required"`로 도구 호출을 유도한다. 모델이 도구를 부르지 않고 끝내려 하면 요청 유형에 맞는 기본 도구를 1회 실행한 뒤 결과를 합쳐 최종 답변을 만든다.
- **최대 반복 제한 (`AGENT_MAX_STEPS=5`)**: 도구 호출 라운드는 최대 5회까지만 허용한다. 5회를 다 쓰고도 최종 문장이 나오지 않으면 도구 없이 마무리 호출을 1회 실행해 지금까지 모은 결과로 답변을 정리한다.
- **무한 반복 방지**: `(tool_name, json.dumps(arguments, sort_keys=True, ensure_ascii=False))` 키를 `seen_calls` 집합에 기록한다. 이미 실행한 같은 도구·같은 인자를 다시 부르면 실제 실행을 막고 중복 호출 차단 메시지를 모델에 돌려주며, `steps`에 `blocked_duplicate: true`를 남긴다.
- **실패 반영**: 도구 실행 결과가 `ok: false`이면 오류 내용을 그대로 `tool` 역할 메시지로 넘겨 최종 답변에 실패 원인이 드러나게 한다.
- **실행 로그 (`agent_logs` 컬렉션)**: 매 실행마다 `request_type`, `action`, `input`, `used_tools`, `steps`, `final_answer`, `status`, `created_at`을 저장한다. (로그 저장이 실패해도 응답은 유지하고 경고 로그만 남긴다.)

### `POST /api/agent/run` 입출력 명세

- **입력 형식**
  - 자유 요청: `{"prompt": "..."}` (`question`, `message` 키도 허용)
  - 상세 댓글 요약: `{"action": "summarize_thread", "post_id": "post_001"}`
  - 글쓰기 초안 점검: `{"action": "check_draft", "title": "...", "body": "...", "tags": "..."}` (`title`이나 `body` 중 최소 하나는 비어 있지 않아야 함)
- **상태 코드**: 입력 오류 `400`, `RAON_API_KEY` 누락 `503`, LLM 오류 `502`, 정상 `200`.
- **성공 응답 (`200`)**:
  ```json
  {
    "request_type": "중복 글 확인",
    "answer": "...",
    "used_tools": ["rag_search", "get_post", "suggest_tags"],
    "related_posts": [{"id": "post_001", "title": "..."}],
    "draft_review": {
      "duplicate_level": "높음|보통|낮음",
      "duplicate_reason": "...",
      "recommendation": "기존 글 댓글 작성 권장|새 글 작성 권장",
      "improved_title": "...",
      "suggested_tags": ["OS", "스레드", "문맥교환"]
    },
    "steps": [...],
    "status": "completed"
  }
  ```
  (`draft_review`는 `check_draft` 요청일 때 포함하며, 일반 요청에서는 `null`을 반환한다.)

### 통합 UI 연결

- **AI 도우미 (`/assistant`)**: 상단에 **RAG 질문**(`/api/rag/ask`)과 **Agent 실행**(`/api/agent/run`) 전환 탭을 둔다. Agent 모드에서는 분류된 `request_type` 배지, 답변, 관련 게시글 링크, 사용한 도구 목록(`used_tools`)을 함께 보여준다.
- **게시글 상세 (`/posts/<id>`)**: `AI 요약` 버튼 클릭 시 `{"action": "summarize_thread", "post_id": ...}`로 `/api/agent/run`을 호출해 `#summary-result`에 요약 내용과 사용한 도구 목록을 렌더링한다.
- **글쓰기 (`/write`)**: `AI로 점검` 버튼 클릭 시 `{"action": "check_draft", "title": ..., "body": ..., "tags": ...}`로 `/api/agent/run`을 호출한다. `#draft-result`에 중복 가능성·판단 근거, 새 글/댓글 제안, 관련 게시글 링크, 개선 제목(원문을 자동 덮어쓰지 않고 `제목 적용` 버튼 제공), 추천 태그(`태그 적용` 버튼 제공), 사용한 도구 목록을 표시한다.
