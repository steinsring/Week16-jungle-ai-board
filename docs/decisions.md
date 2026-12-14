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
| embedding 모델과 차원 | `gemini-embedding-2`, `output_dimensionality=768`(`EMBEDDING_DIMENSIONS`), 컬럼 `vector(768)`. 처음엔 001로 정했다가 2로 바꿨다 | MRL로 학습된 모델이라 768로 줄여도 품질 손실이 작다(001 기준 MTEB 67.99 vs 68.16). 저장·계산량이 1/4이고 HNSW 한도(2000차원) 안에 든다. 차원은 바꾸면 전부 재색인해야 하므로 처음에 고정한다. 2는 `task_type` 대신 입력 앞에 작업 지시를 붙인다: 질문은 `task: question answering \| query: …`, 문서는 `title: … \| text: …`. 무료 등급은 모델마다 하루 1000건이 한도다 |
| 거리 | cosine 거리(`<=>`). 작을수록 가깝다 | 길이에 영향받지 않아 768로 자른 벡터를 따로 정규화하지 않아도 된다 |
| 벡터 인덱스 | 만들지 않고 전체 비교(exact scan)로 시작한다 | chunk가 수백 개 이하라 1ms 안에 끝난다. 결과가 정확해서 "근거 부족" 임계값을 정할 거리 분포를 믿을 수 있다. 태그·기간 필터와 함께 써도 결과가 k개보다 적게 나오지 않는다. 인덱스는 재색인 없이 나중에 붙일 수 있다 |
| embedding 갱신 | 글이나 댓글을 저장하면 응답 뒤 `BackgroundTasks`로 그 글의 chunk만 지우고 다시 만든다. 실패하면 로그만 남긴다. 전체 재색인은 `app.index` 스크립트로 한다 | "AI로 점검" 뒤 저장한 글이 바로 다음 검색에 나와야 한다. embedding API가 실패해도 글 저장은 성공해야 한다. 누락과 모델 교체는 전체 재색인으로 복구한다 |
| chunk 설계 방법 | 전략 8개를 실험으로 비교해서 고른다(`backend/experiments/chunking/`): 통째로, 고정 300자, 고정 160토큰, 본문/댓글 분리 + 재귀 500자, 의미 단위(percentile 95), 의미 단위 + 500자 상한, 헤더 없음, 작업 지시 없음 | 감으로 정하지 않고 수치로 고른다. 한 번에 한 가지만 바꾸는 구성이라 차이의 원인을 알 수 있다 |
| 실험 평가 | 질문 60개(다른 말로 바꾼 질문, 댓글에 답, 긴 글의 한 부분, 긴 글의 세부 내용, 중복 검사 초안, 관련 글 없음)에 정답 게시글과 근거 문장을 단다. 게시글 단위 Recall@3·@5, MRR과 chunk 단위 Evidence@3, 문맥 길이@3, 색인 embedding 수를 잰다 | chunk 경계가 전략마다 달라서 게시글 단위로 채점한다. 글만 맞히는 지표는 쉽게 만점이 나와서, LLM에 실제로 들어갈 상위 3개 chunk에 근거가 있는지와 그 길이를 같이 본다 |
| 실험 데이터 | seed에 1200~2100자 정리 글 5개를 추가했다(게시글 43개). 실험은 메모리에서 numpy로 계산하고 embedding은 파일에 캐시한다. 운영 `chunks` 테이블에는 이긴 전략만 넣는다 | 짧은 글만 있으면 어떤 전략이든 글 하나가 chunk 하나가 되어 차이가 안 난다 |
| chunk 전략 | S6: 게시글 전체를 `제목: …\n태그: …\n\n본문\n\n댓글:\n…` 한 문자열로 이어 붙이고, o200k 토큰 기준 160토큰(한국어 약 300자) 창으로 28토큰씩 겹쳐 자른다. 제목은 첫 chunk에만 들어간다. 문서 embedding은 `title: none \| text: …`, 질문은 `task: question answering \| query: …`로 넣는다 | 질문 60개 실험에서 모든 지표가 1등이거나 공동 1등이었다(Recall@3 1.000, MRR 0.991, Evidence@3 1.000, 문맥 길이@3 755자). 통째로(S1)는 문맥이 2.9배이고 세부 질문을 놓쳤다(MRR 0.887). 의미 단위(S4)는 근거를 잘랐고(Evidence@3 0.946) 문장 embedding이 500건 더 들었다. S2, S3과의 차이는 질문 1~2개라 우연일 수 있다. 본문/댓글 분리와 헤더(S3)의 장점은 수치로 나타나지 않았다. 토큰 수는 OpenAI 토크나이저로 세므로 Gemini 기준과 다르지만 크기 단위로만 쓴다. 결과: `backend/experiments/chunking/results.md` |
| 실험에서 뺀 전략 | 의미 단위 + 500자 상한(S4b), 헤더 없음(S5), 작업 지시 없음(S3-np)은 돌리지 않았다 | 앞의 5개 전략이 검색 품질에서 거의 차이가 없어서 결론을 바꿀 가능성이 낮았다. 하루 embedding 한도(1000건) 중 약 300건이 필요했다 |
| 리트리버 | 밀집 리트리버(`app/retriever.py`). 질문 embedding과 cosine 거리가 가까운 chunk 10개를 가져와 글 단위로 묶고, 최고 유사도 순으로 글 5개를 돌려준다. 각 글에는 후보에 든 chunk와 유사도가 붙는다. 임계값으로 거르지 않는다. 필터(태그, 기간)는 Day 4 MCP tool이 필요로 할 때 인자로 더한다. SQL은 pgvector의 `cosine_distance`(`<=>`)로 쓴다 | RAG 답변(chunk 원문), 참고 게시글 목록(서로 다른 글), 중복 검사(비슷한 글 목록)가 같은 함수를 그대로 쓴다. 판정을 빼야 "근거 부족" 기준을 바꿔도 리트리버를 건드리지 않는다. 실험 질문 60개를 운영 코드로 다시 돌려 실험 S6과 같은 수치를 확인했다(Recall@3 1.000, MRR 0.991, Evidence@3 1.000) |
| 리트리버에 넣지 않은 기법 | MMR, 긴 문맥 재정렬, 부모 문서, 다중 쿼리, 다중 벡터, 셀프 쿼리, 시간 가중 | 측정된 약점을 고치는 기법만 넣는다. 실험에서 검색은 Recall@5·Evidence@3이 모두 1.000이었다. MMR이 푸는 중복은 글 단위 묶기로 해결했고, 중복 검사에서는 비슷한 글끼리 밀어내는 MMR이 오히려 해롭다. 긴 문맥 재정렬("Lost in the Middle")은 긴 context용인데 우리 context는 chunk 3~5개다. 부모 문서는 실험의 "통째로"(S1)와 같은 context로 문맥만 2.9배 늘었다. 다중 쿼리는 질문마다 LLM 호출이 늘고, 실제 질문에서 놓치는 사례가 나오면 먼저 시도한다. 다중 벡터는 색인 때 LLM 요약과 embedding이 몇 배로 든다. 셀프 쿼리는 Agent가 tool 인자를 채우는 것으로 대신한다. 시간 가중은 Agent 기억용이고 게시글은 조회 시각보다 내용이 중요하다 |
| "근거 부족" 판정 | 두 단계로 판정한다. ① 1등 유사도가 `RAG_MIN_SIMILARITY`(0.60)보다 낮으면 LLM을 부르지 않고 근거 부족으로 답한다. ② 나머지는 LLM이 context를 보고 판단한다. LLM은 구조화된 출력(`answer`, `insufficient`, `cited_post_ids`)으로 답하고, context에 없는 글 ID는 버린다. 근거 부족이면 참고 게시글은 비우고, 검색된 글과 유사도는 `retrieved`로 따로 돌려준다 | 실험에서 관련 글이 있는 질문 56개의 1등 유사도는 최소 0.626(나머지는 0.675 이상), 관련 없는 질문 4개는 최대 0.602였다. 임계값은 "확실히 무관한 질문만 거르는" 역할이라 관련 있는 질문을 막지 않도록 낮게 잡았다. 주제는 같은데 답이 게시판에 없는 질문은 유사도가 높게 나와 임계값으로 거를 수 없어서 LLM이 판단한다. Raon은 OpenAI `json_schema` 응답 형식을 지원한다(확인함). 임계값은 embedding 모델이나 prefix를 바꾸면 다시 재야 한다. 평가(`backend/experiments/rag_answer/`, 질문 24개 × 3회): 답이 없는 질문은 28/28 근거 부족으로 판정했고, 답이 있는 질문을 근거 부족으로 잘못 판정한 경우는 0회였다 |
| 답변 생성 | 유사도 상위 chunk 5개를 글별로 묶어 `[#글ID] 제목` 아래에 넣는다. 출처는 `cited_post_ids`와 답변 본문의 `[#ID]`를 합치고 context에 없던 ID는 버린다. 출력 토큰 상한 `CHAT_MAX_TOKENS`(2048)와 시간 제한 `CHAT_TIMEOUT_SECONDS`(60)를 두고, 실패하면 한 번 다시 부른다. 그래도 실패하면 API는 502를 돌려준다 | Raon이 같은 말을 반복해 한 응답에 13만 토큰, 9분을 쓴 적이 있다. 상한을 둔 뒤에도 72회 중 3회 상한에 걸렸고, 다시 부르면 대개 정상으로 답했다. 모델이 본문에만 `[#ID]`를 달고 목록을 비우는 경우가 3회 있었다. 고친 뒤 답이 있는 질문의 성공률이 25/30에서 27/30이 됐다 |

## MCP (2026-12-14)

| 영역 | 결정 | 이유 |
| --- | --- | --- |
| 구현 수준 | 공식 Python SDK(`mcp`)로 실제 MCP 서버를 만든다. Agent도 MCP 클라이언트로 붙어 `tools/list`로 tool 목록을 받고 `tools/call`로 부른다. 같은 프로세스 안의 in-memory 연결을 쓴다 | 통합 시나리오 4단계가 "Agent가 MCP tool로 상세 정보를 가져온다"이다. Agent 호출과 외부 클라이언트 호출이 같은 경로를 타서 입력 검증과 호출 로그를 서버 한 곳에서 처리한다. in-memory 연결은 네트워크나 하위 프로세스 없이 MCP 메시지를 그대로 주고받는다 |
| tool 목록 | `detect_duplicate`, `get_post`, `search_posts`, `suggest_tags` 4개 | 통합 시나리오의 단계마다 tool이 하나씩 대응한다: 유사 글 검색(3단계) → 상세 가져오기(4단계) → 추천 태그(5단계). `search_posts`는 "게시판 질문 답변" 유형의 조건 검색(키워드, 태그, 기간)을 맡는다. `summarize_thread`와 `create_post_draft`는 Agent의 LLM이 `get_post` 결과로 대신한다 |
| tool 안의 LLM | 부르지 않는다. tool은 DB 조회와 벡터 검색만 한다. `suggest_tags`는 비슷한 글들의 기존 태그를 유사도로 가중해 고른다. 요약, 제목 개선 같은 생성은 Agent의 LLM이 한다 | tool 결과가 결정적이라 테스트하기 쉽고, LLM 실패(반복 출력, 시간 초과)가 tool 안으로 들어오지 않는다. 추천 태그가 게시판에 이미 있는 태그에서 나와 태그가 흩어지지 않는다. LLM 호출은 Agent 한 곳에 모인다 |
| 외부 연결 | stdio 실행(`python -m app.mcp_server`)만 둔다. Agent와 테스트는 in-memory로 붙는다 | Claude Code나 MCP Inspector에 명령 한 줄로 등록해 시연할 수 있고, FastAPI 서버와 따로 돈다. HTTP(`/mcp`)는 FastAPI lifespan에 세션 매니저를 엮어야 하는데 쓸 클라이언트가 없다 |
| 오류 응답 | MCP 표준 `isError`. 메시지는 `[코드] 이유` 형식이고 코드는 `not_found`, `invalid_input`, `embedding_quota`, `embedding_unavailable`이다. 입력 타입과 범위는 tool 인자의 `Field` 제약으로 schema에 싣고, SDK가 함수를 부르기 전에 검사한다(검증 실패도 `isError`) | 어떤 MCP 클라이언트든 실패로 알아보고, Agent의 LLM은 메시지를 읽고 인자를 고치거나 실패 이유를 최종 답변에 쓸 수 있다. 코드는 사람이 로그를 거를 때 쓴다 |
| 호출 로그 | SDK middleware가 모든 `tools/call`을 `tool_calls`에 남긴다(입력, 출력, 오류, 걸린 시간). Agent는 `_meta`의 `board/run_id`로 실행 ID를 실어 보낸다 | middleware는 입력 검증보다 바깥에서 돌아 검증 실패와 없는 tool 호출까지 남는다. tool 함수마다 로그 코드를 넣지 않아도 된다. 로그 저장이 실패해도 tool 결과는 돌려준다 |
| `search_posts` | 키워드는 제목, 본문, 태그에 ILIKE 부분 일치(`%`, `_`는 글자 그대로). 태그는 대소문자를 무시한 정확한 일치. 기간은 한국 시간 날짜(`until`은 그날 끝까지). 최신순, 전체 개수와 키워드 주변 snippet을 함께 준다 | 한국어는 조사가 붙어도 부분 일치로 걸린다. PostgreSQL 전문 검색은 기본 설정에 한국어 형태소 분석기가 없다. 의미 검색은 `detect_duplicate`가 맡는다 |
| `detect_duplicate` 판정 | 초안을 `제목: …\n\n본문` 모양의 문서 형식으로 embedding해 리트리버로 비슷한 글을 찾는다. 1등 유사도 0.85 이상이면 high, 0.73 이상이면 possible, 그 아래는 low | 실험(`backend/experiments/duplicate/`, 초안 22개): 같은 질문 0.872~0.937(8개 모두 원래 글이 1등), 주제만 같음 0.740~0.835, 무관 0.632~0.716. 기준은 묶음 사이 간격의 가운데다. 질문 형식 두 가지는 "주제만 같음"과 "무관"이 겹쳤다. 간격이 0.02~0.04로 좁아 level은 참고용이고, Agent는 비슷한 글 목록을 보고 판단한다. 과제 예시 입력(문맥 교환 비용)은 0.843으로 possible이고 같은 질문 글(#23)이 1등이다 |
| `suggest_tags` | 게시판에 있는 태그만 추천한다. 점수는 유사도 0.73 이상인 비슷한 글에 달린 태그의 유사도 합에, 초안에 태그 이름이 나오면 1을 더한 값이다. 영문 태그는 낱말 경계로(TCP 안의 C는 세지 않음), 한글 태그는 띄어쓰기를 무시하고 찾는다 | 태그 이름이 흩어지지 않는다. 0.73은 "주제가 같다"의 하한이라 무관한 글의 태그가 끼지 않는다 |

## 보류 (공부 후 결정)

없음

## 진행 순서

1. Day 1 뼈대: 게시판 CRUD, 화면, seed, LLM 연결 확인 ← 완료
2. embedding과 벡터 검색을 공부한 뒤 RAG 결정 ← 완료
3. RAG 구현 ← 완료
4. MCP 결정과 구현 ← 완료
5. Agent와 통합 시나리오
