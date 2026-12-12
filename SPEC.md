# Week16 Jungle AI Board 1단계 명세서

## 1. 목표 및 범위

1단계는 AI API 연동 전 단계로, 로컬 MongoDB에 연결된 멀티 페이지 게시판 웹 애플리케이션의 뼈대와 시드 데이터를 완성한다. 추후 2~4단계에서 RAG, MCP, Agent를 꽂을 수 있도록 데이터 모델과 서비스 함수를 먼저 분리해 둔다.

- **포함 범위**
  - 게시글 목록 조회, 상세 조회, 새 글 작성, 댓글 작성
  - 제목/본문 키워드 검색(`q`)과 태그 필터(`tag`)
  - 정글 학습 Q&A 시드 데이터 32건 적재(`db/seed.py`)
  - AI 기능 UI 껍데기 3곳 배치(상세 페이지 'AI 요약' 버튼, 작성 페이지 'AI로 점검' 버튼, `/assistant` 페이지)
- **제외 범위**
  - LLM API, 임베딩, 벡터 저장소, MCP 서버, Agent 루프 실제 구현
  - 게시글 수정, 게시글 삭제, 페이지네이션, 회원가입/로그인

## 2. 기술 스택 및 실행 환경

- **Python**: 3.14 (`.venv` 가상환경)
- **패키지 (`requirements.txt`)**: `Flask==3.1.3`, `pymongo==4.17.0`, `python-dotenv==1.2.1`
- **데이터베이스**: 로컬 MongoDB (`MONGO_URI=mongodb://localhost:27017`, `MONGO_DB_NAME=jungle_ai_board`, 컬렉션 `posts`)
- **웹 서버**: Flask 내장 개발 서버 (기본 호스트 `127.0.0.1`, 기본 포트 `5000`)
- **환경 파일**:
  - `.env.example`: `MONGO_URI=mongodb://localhost:27017`, `MONGO_DB_NAME=jungle_ai_board`, `FLASK_PORT=5000`
  - `.gitignore`: `.venv/`, `__pycache__/`, `*.pyc`, `.env`

## 3. 디렉터리 구조

```text
Week16-jungle-ai-board/
├── app.py
├── config.py
├── requirements.txt
├── .env.example
├── .gitignore
├── SPEC.md
├── db/
│   ├── __init__.py
│   ├── mongo.py
│   └── seed.py
├── services/
│   ├── __init__.py
│   └── post_service.py
├── routes/
│   ├── __init__.py
│   ├── pages.py
│   ├── posts.py
│   └── ai.py
├── templates/
│   ├── base.html
│   ├── index.html
│   ├── detail.html
│   ├── write.html
│   └── assistant.html
└── static/
    ├── css/
    │   └── style.css
    └── js/
        ├── main.js
        ├── list.js
        ├── detail.js
        ├── write.js
        └── assistant.js
```

### 계층 분리 규칙

- `db/mongo.py`: `MongoClient` 생성, `posts` 컬렉션 반환, `id` 필드 유니크 인덱스 보장.
- `services/post_service.py`: 모든 MongoDB 조회·삽입·집계 로직을 담당한다. Flask의 `request`나 `jsonify`에 의존하지 않는 순수 파이썬 함수로 작성해 추후 RAG와 MCP 도구가 그대로 호출할 수 있게 만든다.
- `routes/`: HTTP 요청 파싱, 상태 코드 반환, HTML 템플릿 렌더링만 맡는다.

## 4. 데이터 구조 및 시드 데이터

### `posts` 컬렉션 문서 스키마

```json
{
  "id": "post_001",
  "title": "RAG에서 chunk size는 어떻게 정하나요?",
  "body": "문서를 나눌 때 chunk size와 overlap 기준이 궁금합니다.",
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

- `id`: `post_001`, `post_002` 형식의 문자열이며 유니크 인덱스를 건다. 응답 JSON에서는 MongoDB 내부 `_id`를 제외한다.
- `author`: 입력 문자열의 앞뒤 공백을 제거하고, 비어 있으면 `"익명"`으로 저장한다.
- `tags`: 문자열 리스트. 공백을 제거하고 빈 항목과 중복을 없앤다.
- `created_at`: 초 단위 ISO-8601 문자열(`YYYY-MM-DDTHH:MM:SS`).
- 새 글 저장 시 기존 `post_NNN` 중 가장 큰 번호에 1을 더해 다음 `id`를 만든다(동시 충돌이나 중복 키 발생 시 다음 번호로 재시도).

### 시드 데이터 (`db/seed.py`)

- 정글 학습 Q&A 주제의 한국어 게시글 **32건**을 삽입한다.
- 주제 분포: 운영체제(OS), 네트워크, 알고리즘 스터디, Flask/MongoDB 백엔드, RAG/MCP/Agent 개념, 프로젝트 회고.
- 추후 4단계 통합 시나리오 시연을 위해 **프로세스·스레드 및 문맥 교환 비용**을 다루는 게시글을 2건 이상 포함한다.
- 각 게시글에는 태그 2~4개와 댓글 1~3개를 함께 넣는다.
- 이미 존재하는 `id`는 건너뛰는 멱등 방식으로 작성해 `python db/seed.py`를 여러 번 실행해도 32건이 중복되지 않게 유지한다.

## 5. 라우트 및 API 명세

### 페이지 라우트 (`routes/pages.py`)

| Method | Path | 템플릿 | 설명 |
|---|---|---|---|
| `GET` | `/` | `index.html` | 게시글 목록, 키워드 검색, 태그 필터 |
| `GET` | `/posts/<post_id>` | `detail.html` | 게시글 상세, 댓글 목록/작성, AI 요약 버튼 |
| `GET` | `/write` | `write.html` | 새 글 작성, AI로 점검 버튼 |
| `GET` | `/assistant` | `assistant.html` | AI 도우미 질문/답변 화면 |

### JSON API (`routes/posts.py`, `routes/ai.py`)

| Method | Path | 요청 형식 | 응답 및 상태 코드 |
|---|---|---|---|
| `GET` | `/api/posts?q=&tag=` | 쿼리 파라미터 `q`, `tag` (선택) | `200` `{"posts": [...], "tags": [...], "total": N}` |
| `GET` | `/api/posts/<post_id>` | 경로 파라미터 `post_id` | `200` `{"post": {...}}` / 미존재 시 `404` `{"error": "게시글을 찾을 수 없습니다."}` |
| `POST` | `/api/posts` | `{"title", "body", "author"?, "tags"?}` | `201` `{"post": {...}}` / 필수값 공백 시 `400` `{"error": "..."}` |
| `POST` | `/api/posts/<post_id>/comments` | `{"author"?, "body"}` | `201` `{"comment": {...}, "post": {...}}` / 공백 `400`, 글 없음 `404` |
| `POST` | `/api/rag/ask` | `{"question"}` | `501` `{"status": "not_implemented", "message": "AI API 연결 예정입니다."}` |
| `POST` | `/api/agent/run` | `{"action", ...}` | `501` `{"status": "not_implemented", "message": "AI API 연결 예정입니다."}` |

#### 세부 동작 규칙

- `GET /api/posts`: `created_at` 내림차순(최신순)으로 정렬한다. `q`가 있으면 제목(`title`) 또는 본문(`body`)에 대소문자 구분 없이 부분 일치하는 글만 반환한다. `tag`가 있으면 `tags` 배열에 정확히 일치하는 태그를 가진 글만 반환한다. `tags` 필드는 필터 전 전체 게시글에 등장한 태그의 중복 없는 목록을 반환한다.
- `POST /api/posts`: `title`과 `body`는 공백 제거 후 비어 있지 않아야 한다. `tags`는 문자열 리스트 또는 쉼표(`,`)로 구분된 문자열을 모두 받는다.
- `POST /api/posts/<post_id>/comments`: `body`는 공백 제거 후 비어 있지 않아야 한다.

## 6. 화면 구성 및 디자인 기준

`Krafton-Wiki`의 라이트 에디토리얼 스타일을 기준으로 한다. 다크 모드는 넣지 않는다.

### 공통 스타일 토큰

- 폰트: `Pretendard, "Noto Sans KR", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif` (CDN으로 Pretendard 웹폰트 로드)
- 색상:
  - 페이지/카드 배경: `#ffffff`
  - 보조 푸터/입력창 배경: `#fcfcfd`, `#fafbfc`
  - 요약 콜아웃 배경: `#f7f8fa` (좌측 테두리 `3px solid #17191d`)
  - 기본 글자/강조 버튼: `#17191d` (버튼 호버 `#34383e`)
  - 보조 글자: `#69717c`
  - 테두리: `#e4e8ee` (호버 `#cbd1d9`)
  - 태그 칩: `#f2f4f7` 배경, `#626a75` 글자, `border-radius: 4px`
- 상단 고정 헤더(`min-height: 72px`, `position: sticky; top: 0`): 좌측 브랜드 `Jungle AI Board`(`/`), 우측 `게시판`(`/`), `AI 도우미`(`/assistant`), `새 글 쓰기`(`/write`, `#17191d` 필 버튼).

### 페이지별 구성

1. **목록 (`/`, `index.html`, `list.js`)**
   - 컨테이너 최대 폭 `1400px`.
   - 상단 인트로 제목과 짧은 설명 아래에 검색 입력창(`q`), 검색 버튼, 태그 필터 칩 목록을 배치한다.
   - 카드 그리드는 데스크톱 4열(`repeat(4, minmax(0, 1fr))`), `1100px` 이하 3열, `900px` 이하 2열, `620px` 이하 1열로 줄어든다.
   - 각 카드는 `border: 1px solid #e4e8ee`, `border-radius: 5px`이며 호버 시 `translateY(-3px)`와 `box-shadow: 0 14px 36px rgba(29, 42, 62, 0.1)`를 적용한다. 카드 안에는 제목, 본문 3~4줄 미리보기, 태그, `#fcfcfd` 푸터(작성자, 작성일, 댓글 수)를 표시한다.
2. **상세 (`/posts/<post_id>`, `detail.html`, `detail.js`)**
   - 컨테이너 최대 폭 `860px`.
   - 상단에 `← 목록으로` 링크, 제목, 작성자/작성일 메타, 태그 칩, **'AI 요약' 버튼**을 둔다.
   - 'AI 요약' 버튼을 누르면 `POST /api/agent/run` (`{"action": "summarize_thread", "post_id": ...}`)을 호출하고, `#f7f8fa` 배경에 `border-left: 3px solid #17191d`를 둔 요약 결과 박스에 `"AI API 연결 예정입니다."` 안내 문구를 표시한다.
   - 본문은 줄바꿈을 유지(`white-space: pre-wrap`)해 보여준다.
   - 하단 댓글 영역에는 댓글 수, 댓글 작성 폼(작성자 선택 입력, 댓글 내용 필수 입력), 댓글 목록을 렌더링한다. 등록 성공 시 새로고침 없이 댓글 목록을 갱신한다.
3. **글쓰기 (`/write`, `write.html`, `write.js`)**
   - 컨테이너 최대 폭 `800px`, 카드 테두리 `1px solid #dce1e7`, `border-radius: 12px`, `padding: 40px`.
   - 입력 항목: 제목(필수), 작성자(선택, 비우면 익명), 태그(쉼표 구분 문자열), 본문(필수).
   - 하단에 **'AI로 점검' 버튼**, 취소 버튼(`/` 이동), 등록 버튼을 둔다.
   - 'AI로 점검' 버튼을 누르면 `POST /api/agent/run` (`{"action": "check_draft", "title": ..., "body": ..., "tags": ...}`)을 호출하고 폼 아래 점검 결과 박스에 안내 문구를 표시한다.
   - 등록 버튼을 누르면 `POST /api/posts` 호출 후 생성된 `/posts/<id>` 상세 페이지로 이동한다.
4. **AI 도우미 (`/assistant`, `assistant.html`, `assistant.js`)**
   - 컨테이너 최대 폭 `860px`.
   - 질문 입력창과 '질문하기' 버튼, 답변 영역, 참고 게시글 목록 영역을 배치한다.
   - 질문을 제출하면 `POST /api/rag/ask` (`{"question": ...}`)를 호출하고, 답변 영역에 반환된 안내 문구를 표시한다.

## 7. 완료 검증 기준

1. `db/seed.py`를 2번 연속 실행했을 때 `posts` 컬렉션 문서 수가 정확히 32건으로 유지된다.
2. `GET /`, `GET /posts/post_001`, `GET /write`, `GET /assistant` 모두 HTTP 200으로 HTML을 반환한다.
3. `GET /api/posts`, `GET /api/posts?q=스레드`, `GET /api/posts?tag=OS`가 기대한 필터 결과를 반환한다.
4. `GET /api/posts/post_001`은 `200`, 없는 ID는 `404`를 반환한다.
5. `POST /api/posts`는 빈 작성자를 `"익명"`으로 저장하고(`201`), 제목/본문 공백 요청은 `400`을 반환한다.
6. `POST /api/posts/<id>/comments`는 댓글을 추가하고(`201`), 빈 본문은 `400`, 없는 게시글은 `404`를 반환한다.
7. `POST /api/rag/ask`와 `POST /api/agent/run`은 `501`과 `not_implemented` 상태를 반환한다.
