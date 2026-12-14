&lt; tech stack &gt;

* Frontend: HTML + CSS + JavaScript 또는 TypeScript 
* Backend: Flask 
* API 호출: fetch 또는 AJAX 
* Database: MongoDB, PostgreSQL, MySQL, MariaDB, SQLite 중 선택 
* AI API: OpenAI API 또는 다른 LLM API 
* Vector Store: Chroma, FAISS, MongoDB Atlas Vector Search, pgvector, 또는 단순 벡터 검색

### Requirements

**— View**  
게시글 목록 : 제목, 작성자, 태그, 작성일 <br>
상세 게시글 : 본문, 댓글, AI 요약 버튼 <br>
게시글 작성 : 제목, 본문, 태그 입력 후 저장 <br>
AI 도우미 : 질문 입력, 답변 출력, 참고 게시글 표시 <br>

**— Api**  
GET : /api/post <br>
GET : /api/post`<id>` <br>
POST : /api/posts <br>
POST : /api/posts/`<id>`/comments <br>
POST : /api/rag/ask <br>
POST : /api/agent/run <br>

**— 게시판 데이터** 

게시글에는 다음 정보가 포함되어야 합니다.


```json
{
  "id": "...",
  "title": "오늘 소불고기 어땟나요?",
  "body": "고기가 질겻던거 같은데, 그래도 당면은 괜찮았습니다.",
  "author": "student01",
  "tags": ["RAG", "embedding", "chunking"],
  "comments": [
    {
      "author": "student02",
      "body": "문서 종류에 따라 다르지만 overlap을 조금 두면 맥락 보존에 도움이 됩니다.",
      "created_at": "2026-08-05T10:00:00"
    }
  ],
  "created_at": "2026-08-05T09:30:00"
}
```

관계형 데이터베이스를 사용하는 경우 `posts`, `comments`, `tags`, `post_tags`처럼 테이블을 나누어도 됩니다.


Schedule   
D1 : 게시판 UI 및 기능 구현 -> 글 목록, 상세 페이지, 작성, 댓글 api 및 화면 동작 <br>
D2 : LLM API 연결 및 RAG 준비 -> 단순 LLM 호출 O, 게시글 RAG 문서 변환 <br>
D3 : RAG 질의 응답 구현 -> 질문에 대한 관련 게시글 및 출처 반환 <br>
D4 : MCP tool 구현 -> 게시글 검색, 상세 조회, 태그 추천 tool 3개 동작 <br>
D5 : Agent 와 통합 시나리오 구현 -> agent가 tool 잘 쓰는가? <br>



### Main Feature 

**— RAG** 

`RAG`는 게시판 데이터를 검색해서 LLM 답변의 근거로 사용하는 방식입니다.

Plain text

```plaintext
사용자 질문
-> 관련 게시글 검색
-> 검색된 게시글을 context로 구성
-> LLM에게 질문 + context 전달
-> 출처가 포함된 답변 생성
```

필수 구현 항목은 다음과 같습니다.
- 게시글의 제목, 본문, 태그, 댓글을 RAG 문서로 변환
- 긴 본문은 `chunk`로 분할
- 각 `chunk`의 `embedding` 생성
- 질문 `embedding`과 `chunk embedding`을 비교해 top-k 검색
- 검색된 게시글을 `context`로 넣어 LLM 답변 생성
- 답변에 참고한 게시글 `ID`와 제목 표시
- 관련 게시글이 부족하면 근거가 부족하다고 답하기

브라우저의 AI 도우미 화면에는 질문 입력창, 답변 영역, 참고 게시글 목록이 보여야 합니다.

**— MCP** 

`MCP`는 게시판 기능을 AI가 호출할 수 있는 tool로 정리하는 방법입니다. 이번 과정에서는 게시판 기능 일부를 `MCP` tool로 노출합니다.

아래 중 최소 3개를 구현하세요.

|   |   |
|---|---|
|Tool 이름|역할|
|`search_posts`|키워드, 태그, 기간으로 게시글 검색|
|`get_post`|게시글 ID로 본문과 댓글 조회|
|`summarize_thread`|게시글과 댓글 요약|
|`suggest_tags`|제목과 본문을 보고 태그 추천|
|`detect_duplicate`|새 글과 유사한 기존 게시글 탐지|
|`create_post_draft`|제목, 본문 구조, 태그 초안 생성|

`MCP` 서버를 실제 클라이언트에 연결하지 못해도 괜찮습니다. 대신 테스트 코드, 로컬 script, 또는 Agent 호출을 통해 tool 요청과 응답을 확인할 수 있어야 합니다.

tool 입력값 검증, 오류 응답, 호출 로그는 반드시 구현하세요.

**— Agent** 

`Agent`는 사용자의 요청을 보고 어떤 tool을 사용할지 결정하고, 여러 단계를 거쳐 결과를 만듭니다.

Plain text

```plaintext
요청 이해
-> 필요한 작업 판단
-> 사용할 tool 선택
-> tool 실행
-> 결과 확인
-> 최종 답변 작성
```

필수 구현 항목은 다음과 같습니다.
- 사용자 요청 유형 분류
- `RAG` 검색 또는 `MCP` tool을 최소 1회 이상 호출
- 최대 반복 횟수 설정
- 같은 tool 무한 반복 방지
- tool 실패 시 실패 이유를 최종 답변에 반영
- 최종 답변에 사용한 tool 목록 표시
- `Agent` 실행 과정 로그 저장

`Agent`는 최소 4가지 요청 유형을 처리해야 합니다.

|           |                            |
| --------- | -------------------------- |
| 요청 유형     | 예시                         |
| 게시판 질문 답변 | "프로세스와 스레드 차이를 설명한 글을 찾아줘" |
| 중복 글 확인   | "이 질문을 새 글로 올려도 될까?"       |
| 글쓰기 보조    | "제목과 태그를 추천해줘"             |
| 댓글 요약     | "이 게시글 댓글 흐름을 정리해줘"        |
| 운영자 보조    | "논쟁이 심한 댓글이 있는지 봐줘"        |
| 주간 리포트    | "이번 주 많이 나온 주제를 알려줘"       |