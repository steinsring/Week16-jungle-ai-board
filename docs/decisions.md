# 설계 결정 기록

2026-12-10 킥오프에서 정한 내용이다. 보류한 항목은 해당 개념을 공부한 뒤 다시 정한다.

## 확정

| 영역 | 결정 | 이유 |
| --- | --- | --- |
| 역할 분담 | 게시판 뼈대(CRUD, seed, UI, Docker)는 AI 도구로 만든다. RAG, MCP, Agent 핵심은 직접 구현하고 AI는 리뷰와 힌트만 준다 | 과제의 학습 대상은 AI 부분이고, 게시판은 "복잡하지 않아도 된다"고 명시되어 있다 |
| 백엔드 | FastAPI, Python 3.14, `uv` | Pydantic 하나로 요청 검증, OpenAPI 문서, tool의 JSON schema를 모두 얻는다. Python AI 생태계(LangChain, MCP SDK)의 자료가 가장 많다. 3.15는 출시 직후라 간접 의존성의 wheel이 빠질 위험이 있다 |
| DB | PostgreSQL 18 + pgvector, Docker Compose로 DB만 실행 | 게시글과 벡터를 한 DB에서 SQL로 다룬다. MySQL 커뮤니티판은 벡터 검색 함수가 없다. Docker로 띄우면 README 실행 방법이 한 줄로 끝난다 |
| DB 접근 | SQLAlchemy 2.0 ORM(동기) + psycopg 3, 시작 시 `create_all` | 마이그레이션 도구와 async 세션은 이번 주 학습 범위가 아니다 |
| 테이블 | `posts`, `comments`, `tags`, `post_tags`, `agent_runs`, `tool_calls` | 과제가 제안한 관계형 구조에 Agent/tool 로그 테이블을 더했다 |
| 프론트 | React + Vite + TS, React Router, Tailwind + shadcn/ui, `fetch`를 감싼 `api.ts` | 이미 익숙한 도구다. 서버 상태 라이브러리(TanStack Query)는 화면 4개에 과하다 |
| LLM 제공자 | 채팅은 Raon(`raon-1-mini`, OpenAI 호환), embedding은 Gemini | 둘 다 무료로 쓸 수 있다. Raon은 tool calling을 지원하지만 embedding이 없다. Raon은 temperature가 서버에서 1.0으로 고정이라, 출력이 흔들리면 분류 같은 단계는 Gemini로 돌릴 수 있다 |
| 제공자 설정 | `.env`에 `CHAT_PROVIDER`/`CHAT_MODEL`, `EMBEDDING_PROVIDER`/`EMBEDDING_MODEL`을 따로 둔다. PROVIDER는 LangChain 통합 이름(통신 방식)이다. 모델 생성은 `backend/app/llm.py` 한 곳에서만 한다 | 키와 제공자를 바꿔 끼울 수 있다. 채팅과 embedding을 나눈 이유는 embedding을 제공하지 않는 곳(Anthropic 등)이 있어서다 |
| LLM 프레임워크 | LangChain은 부품(모델 연결, tool calling 형식, text splitter)으로만 쓴다. Agent 루프는 LangGraph `StateGraph`를 직접 설계한다 | 완성형 Agent(`create_react_agent`)를 쓰면 과제 필수 항목(최대 반복, 반복 방지, 실패 반영, 로그)이 라이브러리 안에 숨는다 |
| Agent 요청 유형 | 필수: 게시판 질문 답변, 중복 글 확인, 글쓰기 보조, 댓글 요약. 목표: 운영자 보조, 주간 리포트 | 통합 시나리오("AI로 점검")와 상세 화면의 "AI 요약"을 덮는 최소 조합이다 |
| "AI로 점검" UI | 작성 폼 옆 결과 패널에 중복 가능성, 관련 글, 새 글/댓글 제안, 추천 제목·태그([적용] 버튼), 사용한 tool과 단계 로그를 보여 준다. 저장은 사용자가 직접 한다 | 과제 시나리오 6단계와 같다 |
| 로그 | `agent_runs`, `tool_calls` 테이블 + 콘솔 | README의 테스트 결과를 쿼리로 뽑고, UI의 단계 로그도 같은 데이터를 쓴다 |
| 소스 관리 | 팀 리포 `steinsring/Week16-jungle-ai-board`의 개인 브랜치 `minho` | 과제 규칙: 팀 리포에서 팀원마다 브랜치를 따서 개인별로 진행한다 |

## RAG (2026-12-12)

| 영역 | 결정 | 이유 |
| --- | --- | --- |
| 벡터 저장 | 직접 만든 `chunks` 테이블(`post_id` → `posts` ON DELETE CASCADE). 검색은 `ORDER BY embedding <=> :q LIMIT k`를 SQL로 직접 쓴다. LangChain `PGVector`/`PGVectorStore`는 쓰지 않는다 | 과제 필수 항목인 "질문 embedding과 chunk embedding 비교 후 top-k"가 코드에 그대로 드러난다. `posts`와 JOIN해서 제목, 태그, 기간을 가져오고 거를 수 있다. 게시글과 같은 세션·트랜잭션을 쓴다. `PGVectorStore`는 자기 테이블만 조회해서 이 값들을 chunk 행에 복사해야 한다 |
| embedding 모델과 차원 | `gemini-embedding-001`, `output_dimensionality=768`, 컬럼 `vector(768)` | MRL로 학습된 모델이라 768에서도 MTEB 67.99점(3072와 0.2점 차이)이다. 저장·계산량이 1/4이고 HNSW 한도(2000차원) 안에 든다. 차원은 바꾸면 전부 재색인해야 하므로 처음에 고정한다 |
| 거리 | cosine 거리(`<=>`). 작을수록 가깝다 | 길이에 영향받지 않아 768로 자른 벡터를 따로 정규화하지 않아도 된다 |
| 벡터 인덱스 | 만들지 않고 전체 비교(exact scan)로 시작한다 | chunk가 수백 개 이하라 1ms 안에 끝난다. 결과가 정확해서 "근거 부족" 임계값을 정할 거리 분포를 믿을 수 있다. 태그·기간 필터와 함께 써도 결과가 k개보다 적게 나오지 않는다. 인덱스는 재색인 없이 나중에 붙일 수 있다 |

## 보류 (공부 후 결정)

- **chunk 설계**: chunk 크기와 overlap, 댓글을 chunk로 나누는 방법, 제목·태그 헤더, 게시글 단위로 묶는 방법
- **embedding 갱신 시점**: 글/댓글 작성 시 즉시 다시 만들지, 배치로 만들지. embedding 모델을 바꿀 때 재색인하는 방법
- **"근거 부족" 판정 기준**: 유사도 임계값 (실제 점수 분포를 보고 정한다)
- **MCP 구현 수준**: 공식 MCP SDK로 실제 서버를 만들지, Agent가 MCP 프로토콜을 거쳐 tool을 부를지 같은 함수를 직접 부를지

## 진행 순서

1. Day 1 뼈대: 게시판 CRUD, 화면, seed, LLM 연결 확인 ← 완료
2. embedding과 벡터 검색을 공부한 뒤 RAG 결정
3. RAG 구현
4. MCP 결정과 구현
5. Agent와 통합 시나리오
