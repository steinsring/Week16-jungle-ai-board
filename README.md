# Week 17 · AI 음악 게시판 도우미

**“드라우닝 찾아줘” → “이거 댓글엔 무슨 내용이 있음?”**

첫 질문에서 WOODZ의 〈Drowning〉을 찾으면, 다음 질문에서는 그 곡에 연결된 게시글을 열어 댓글만 요약합니다. “이거랑 보컬 라인이 비슷한 다른 노래는?”이라고 물으면 악보에서 닮은 구간을 찾아 두 곡을 번갈아 들려줍니다.

이 프로젝트는 게시글과 댓글을 근거로 답하는 **RAG**, 검색·조회 기능을 도구로 제공하는 **MCP**, 질문과 직전 결과에 따라 도구를 고르는 **Agent**를 하나의 채팅 화면에 연결한 개인 과제입니다. 글을 쓰는 중에도 기존 글과의 중복 가능성, 제목, 태그를 제안합니다.

[실행 방법](#실행-방법) · [구조와 검색 방식](#구조와-검색-방식) · [발표 시연](#발표-시연) · [테스트 결과](#테스트-결과) · [악보 분석 상세](docs/music-search.md)

## 실행 방법

Python 3.9 이상을 사용합니다. Flask가 SQLite 파일을 직접 열기 때문에 Docker나 별도 DB 서버를 실행할 필요가 없습니다. 아래 명령은 `Week 17` 폴더에서 실행합니다.

### 게시판만 실행하기

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
python -m flask --app app seed
python -m flask --app app run --host 127.0.0.1 --port 5001
```

[게시판](http://localhost:5001/board)에서 학습 Q&A 32개와 댓글을 확인합니다. [시드 데이터](seed_data.json)의 글 ID는 고정되어 있어 다시 실행해도 중복되지 않습니다. 이미 음악 게시판을 사용 중이라면 `seed`를 생략해도 됩니다.

키가 없으면 로컬 검색과 발췌 답변으로 게시판을 시험할 수 있습니다. **음악 도구를 모델이 직접 선택하는 시연에는 Raon 키와 곡·악보 데이터가 필요합니다.**

### 음악 기능 준비하기

서버를 시작하기 전에 `.env`에 `RAON_API_KEY`와 `SONG_SOURCE_BASE_URL`을 설정합니다. 기존 서버를 실행 중이라면 설정을 바꾼 뒤 재시작합니다.

```sh
python -m flask --app app import-songs
python -m flask --app app index-scores
python -m flask --app app run --host 127.0.0.1 --port 5001
```

- `import-songs`가 곡별 게시글과 해설 댓글을 만들고 가사·설명 문단을 색인합니다. 처음에는 다국어 E5 모델과 토크나이저를 `.song-model/`에 다운로드합니다.
- `index-scores`가 악보 판본별 마디와 파트, 템포, 음표, 가사 위치를 저장합니다. 한 곡만 갱신할 때는 `--song-id <곡 ID>`를 붙입니다.
- `sync-song-posts`는 이미 저장된 곡으로 게시글을 다시 구성합니다. `sync-artist-aliases`는 아티스트 별칭만 갱신합니다.
- 저장소에 실제 API 주소, 키, 로컬 DB는 포함하지 않습니다. 곡 API에 접근할 수 없는 환경에서는 위의 학습 게시판과 로컬 검증을 사용할 수 있습니다.

### 환경 변수

| 변수 | 용도 |
| --- | --- |
| `SQLITE_PATH` | 기본값은 프로젝트 폴더의 `week17.sqlite3` |
| `RAON_API_KEY` | `raon-1-mini`로 의도 분류, 도구 선택, 답변 생성. 일반 출력 상한 4,096토큰, 추론·도구 선택 8,192토큰 |
| `RAON_CONNECT_IP` | DNS 조회 실패 시 사용할 선택 연결 주소 |
| `SONG_SOURCE_BASE_URL` | 곡·악보·영상 시간표를 가져오는 서버 주소. 프로토콜과 호스트만 입력 |
| `SONG_ARTIST_INDEX_URL` | 선택 사항. 공개 별칭 목록 주소. 별칭 필드가 없거나 요청에 실패하면 기존 목록 유지 |
| `SONG_SOURCE_ALIASES` | 곡 설명에서 정리할 출처 표기 목록을 쉼표로 구분 |
| `OPENAI_API_KEY` | Raon 키가 없을 때 사용할 대체 생성·게시판 임베딩 API |
| `OPENAI_CHAT_MODEL`, `OPENAI_EMBED_MODEL`, `OPENAI_BASE_URL` | 기본값은 각각 `gpt-5-mini`, `text-embedding-3-small`, `https://api.openai.com/v1` |

## 구조와 검색 방식

화면은 Flask·Jinja와 HTML·CSS·JavaScript로 구성하고 `fetch`로 JSON API를 호출합니다. 벡터는 SQLite에 저장하며 NumPy와 Python으로 비교합니다. 곡 문단 임베딩에는 ONNX Runtime을 사용합니다.

```mermaid
flowchart TD
    UI["채팅 · 게시판 · 글쓰기"] --> API["Flask API"]
    API --> Router["요청 분류와 대화 맥락 확인"]
    Router --> Agents["게시판 Agent 또는 음악 Agent"]
    Agents --> Tools["공유 도구와 입력 검증"]
    Client["외부 MCP 클라이언트"] --> MCP["MCP 서버 · stdio"]
    MCP --> Tools
    Tools --> DB[("SQLite · 글과 댓글 · 문단 벡터 · 마디별 악보")]
    DB --> Evidence["근거 문단 · 글 ID · 판본과 마디"]
    Evidence --> Decision{"추가 조회가 필요한가?"}
    Decision -->|필요| Agents
    Decision -->|완료| Answer["답변 · 출처 · 사용한 도구"]
    Answer --> UI
```

### RAG가 근거를 찾는 방법

| 질문 유형 | 검색 단위와 방법 | 사용자에게 보이는 근거 |
| --- | --- | --- |
| 게시판 내용 질문 | 본문과 댓글을 최대 520자로 나누고 앞 조각 끝 80자를 겹칩니다. 제목·태그를 붙인 뒤 질문과 코사인 유사도를 비교해 기준을 넘긴 상위 4개 조각을 사용합니다. | 글 제목, 게시글 ID, 원문 링크 |
| 주제나 분위기로 곡 찾기 | 가사와 곡 소개를 따로 임베딩합니다. 곡별로 각 자료의 점수를 계산하고 검색된 문단이 질문을 뒷받침하는지 확인합니다. | 추천 이유, 가사·소개 문단, 나머지 순위 |
| 특정 가사 찾기 | 가사 원문과 악보 음절을 대조합니다. 한글 띄어쓰기 차이를 허용하고 원문 표기를 유지합니다. | 일치 구절과 재생 가능한 마디 |
| 연주 구간과 유사곡 찾기 | 악기별 마디를 48칸으로 나눠 음의 시작·유지, 음높이, 화성, 타격을 저장합니다. 질문에 따라 원래 음표와 템포도 다시 읽습니다. | 두 곡의 마디, 음정·리듬·코드, YouTube 구간 |

**검색 단위와 벡터 차원은 독립적입니다.** 게시판에서 520자는 텍스트 조각의 최대 길이입니다. Raon·로컬 모드는 단어와 두 글자 조합을 해싱해 1,024차원으로 표현합니다. 곡 문단은 다국어 E5-small로 384차원 벡터를 만듭니다. 두 종류의 벡터는 각각의 색인 안에서 비교합니다.

이미 곡과 글이 연결돼 있으면 등록 여부는 글 ID로 확인합니다. 특정 글의 내용 질문은 생성 모델 사용 시 본문과 댓글이 12,000자 이내면 전체를 읽고, 더 길면 그 글 안에서만 검색합니다. 근거가 부족한 경우에는 무관한 글을 인용하지 않습니다.

### MCP가 제공하는 도구

웹 Agent는 서버 프로세스 안에서 도구를 호출합니다. 외부 클라이언트는 [MCP 서버](mcp_server.py)를 통해 같은 도구와 검증 코드를 사용합니다. MCP 클라이언트의 실행 명령은 가상환경 Python으로, 인자는 `mcp_server.py`의 절대 경로로 지정합니다. 별도 DB를 쓰는 경우 웹과 MCP에 같은 `SQLITE_PATH`를 설정합니다.

| 역할 | 도구 |
| --- | --- |
| 게시글 검색·상세·질문 | `search_posts`, `get_post`, `rag_ask` |
| 본문과 댓글 또는 댓글만 요약 | `summarize_thread` |
| 중복 확인·태그·초안 | `detect_duplicate`, `suggest_tags`, `create_post_draft` |
| 곡·가사·분위기 검색 | `resolve_songs`, `search_song_text`, `search_song_lyrics`, `search_song_recommendations` |
| 악보 조회·연주 분석 | `inspect_score_part`, `get_score_bars`, `search_score_difficulty`, `get_drum_passage`, `get_vocal_passage`, `compare_vocal_difficulty`, `search_score_solo`, `search_score_section` |
| 패턴·유사곡 비교 | `search_score_patterns`, `search_score_progression`, `search_similar_progressions`, `search_similar_vocal_melodies`, `search_similar_drum_patterns`, `search_similar_rhythms` |

[게시판 도구](tools.py)와 [음악 도구](song_tools.py)는 필수 인자, 자료형, 길이와 허용 범위를 검증합니다. 실패하면 오류 코드와 이유를 돌려주고 `tool_calls`에 호출 위치, 인자 이름, 소요 시간, 성공 여부를 기록합니다.

### Agent가 다음 행동을 고르는 방법

1. [채팅 라우터](chat.py)가 인사, 음악 요청, 게시판 작업을 구분합니다. 최근 두 문답, 선택한 곡과 마디, 앞서 확인한 글 ID를 참고합니다.
2. [게시판 Agent](agent.py)는 질문 답변, 중복 확인, 글쓰기, 요약, 운영자 점검, 주간 리포트에 필요한 도구를 호출합니다. 예를 들어 댓글만 요청하면 본문을 빼고 해당 글의 댓글을 요약합니다.
3. [음악 Agent](song_agent.py)는 Raon이 세운 계획과 첫 검색 결과를 대조합니다. 드럼 난이도라면 `search_score_difficulty`로 후보를 구하고, `get_drum_passage`로 선택한 판본과 파트의 타격을 다시 읽습니다.
4. [근거 검증](song_evidence.py) 단계에서 인용 번호와 수치를 대조합니다. 잘못된 답변에는 한 번 수정을 요청하고, 검증이 되지 않으면 검색 자료를 표시합니다.

실행당 도구 호출은 최대 6회입니다. 같은 도구에 같은 입력을 반복하는 호출을 차단합니다. 화면에서 **사용한 도구**를 펼치거나 응답의 `run_id`로 `agent_runs`와 `tool_calls`를 조회하면 실제 처리 순서를 확인할 수 있습니다.

## 발표 시연

### 1. 초안을 점검하고 게시글 저장하기

학습 시드 32개를 넣은 상태에서 [글 쓰기](http://localhost:5001/posts/new)에 다음 본문을 입력하고 **AI로 점검**을 누릅니다.

> 프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 아직 헷갈립니다. 이 질문을 게시판에 올려도 될까요?

| 실행 단계 | 로컬 통합 검증에서 확인한 결과 |
| --- | --- |
| `detect_duplicate` | 중복 가능성 중간(`medium`) |
| `get_post` | 「프로세스와 스레드의 문맥 교환 비용」의 본문과 댓글 확인 |
| `suggest_tags` | 운영체제, 문맥 교환, 스레드, 프로세스 |
| `create_post_draft` | 추천 제목은 「프로세스와 스레드의 문맥 교환 비용은 왜 다른가요?」 |

기존 글에 댓글로 이어 묻고, 재현 조건이 다르면 차이를 적어 새 글을 쓰도록 제안합니다. 작성자가 추천을 적용한 뒤 **저장**합니다. `verify.py`는 이 과정에서 게시글이 32개에서 33개로 늘고 새 댓글이 다음 질문의 검색 근거로 반영되는지 확인합니다.

### 2. 곡에서 게시글과 악보로 이동하기

[채팅](http://localhost:5001/chat)에서 1~3번은 한 대화에서 이어서 묻습니다. 4번과 5번은 각각 새 대화에서 시작합니다. **Enter**로 전송하고 **Shift+Enter**로 줄을 바꿉니다. 두 곡을 비교할 때는 **악구 번갈아 듣기**로 두 곡에서 서로 대응하는 구간을 차례로 들을 수 있습니다.

| 순서 | 실제 질문 | 실행 결과와 근거 |
| --- | --- | --- |
| 1 | 드라우닝 찾아줘 | `search_song_text`가 WOODZ의 〈Drowning〉을 선택하고 곡 설명과 가사를 인용했습니다. |
| 2 | 이거 댓글엔 무슨 내용이 있음? | `summarize_thread`가 직전 곡의 글로 이동해 댓글 9개를 요약했습니다. 해설 4개와 운영자 점검용 가상 댓글 5개입니다. |
| 3 | 이지금님의 블루밍 노래 관련해서 등록된 게시물이 있나? | `get_post`가 가수·곡 별칭을 통해 확인한 「Blueming · 아이유」 글을 반환했습니다. |
| 4 | “항해 드럼 솔로”를 질문한 뒤 “이거랑 보컬 라인이 비슷한 다른 노래 찾아줄래?” | `search_similar_vocal_melodies`가 〈항해〉 72–75마디와 장범준 〈노래방에서〉 3–6마디를 연결했습니다. |
| 5 | “항해 드럼 솔로”를 질문한 뒤 “이거랑 코드 진행이 비슷한 다른 노래 찾아줄래?” | `search_similar_progressions`가 〈항해〉 188–192마디와 미도와 파라솔 〈Canon〉 3–5마디에서 D → G → A → D → A를 찾았습니다. |

〈항해〉는 가사 전체와 일치하는 359개 음절의 시작음을 보컬 선율 비교에 사용했습니다. 코드 기호가 없어 반주에서 기본 화음을 **추정**했습니다. 코드 비교는 근음과 장·단화음 순서에 한정하며 전위나 텐션까지 일치한다고 보지 않습니다.

## 화면과 API

| 화면 | 기능 |
| --- | --- |
| `/`, `/chat` | 대화, 출처와 도구 기록, YouTube 재생, 악기별 음표와 가사, 두 곡 비교 |
| `/board`, `/posts/<id>` | 제목·작성자·태그·작성일 표시, 키워드 검색, 본문·댓글·AI 요약 |
| `/posts/new` | 제목·본문·태그·작성자 입력, AI 점검과 저장 |
| `/songs/<id>` | 곡 소개, 가사, 연결된 게시글과 영상 |
| `/assistant` | 게시판 RAG와 Agent 개별 실행 |

| HTTP | 경로 | 입력과 결과 |
| --- | --- | --- |
| GET | `/api/posts?q=...` | 게시글 목록과 키워드 검색 |
| GET | `/api/posts/<id>` | 본문과 댓글 |
| POST | `/api/posts` | `title`, `body`, `author`, `tags`로 작성 |
| POST | `/api/posts/<id>/comments` | `author`, `body`로 댓글 등록 |
| POST | `/api/rag/ask` | `question`에 대한 게시판 답변과 출처 |
| POST | `/api/agent/run` | `request`와 선택 입력 `post_id`, `draft`로 게시판 Agent 실행 |
| POST | `/api/chat` | `question`과 선택 입력 `context`, `listening`, `posts`로 대화 이어가기 |
| GET | `/api/songs?q=...` | 곡명·아티스트·별칭으로 검색 |
| POST | `/api/songs/ask` | `question`으로 음악 Agent 실행 |
| GET | `/api/songs/<id>/video` | `clip`으로 영상 구간 지정, `tracks=1`로 파트별 시간표 조회 |

## 데이터 구조

| SQLite 테이블·뷰 | 저장하거나 연결하는 정보 |
| --- | --- |
| `posts`, `comments` | 원글, 작성자, 태그, 시각, 가사와 댓글 |
| `songs`, `song_aliases`, `song_threads`, `song_materials` | 곡 원본과 별칭, 곡과 글의 일대일 연결, 해설 댓글 순서 |
| `song_documents`, `song_passages` | 원글과 댓글에서 검색 문서를 구성하고 근거 위치를 원문으로 연결 |
| `rag_index`, `song_chunks`, `song_chunk_refs` | 게시글 조각과 임베딩, 곡 문단과 원글·댓글 참조 |
| `score_models`, `score_parts`, `score_bars`, `score_analyses` | 판본 해시, 파트, 마디 벡터, 음표·템포·가사 위치와 연주 수치 |
| `agent_runs`, `tool_calls` | 실행 ID, 단계, 인용 대상, 오류, 도구별 수행 시간 |

2026년 12월 15일 로컬 음악 DB 기준으로 **209곡, 연결된 게시글 209개, 가사 192곡, 악보 216개 판본, 파트별 마디 107,086개**를 확인했습니다. 이 수치는 학습 시드 검증용 임시 DB와 별도로 집계했습니다.

## 테스트 결과

```sh
python -m unittest discover -q
node --test test*.js
python verify.py
python verify.py --raon
```

Node.js는 화면 동작 테스트에만 사용합니다. `verify.py`는 별도의 임시 SQLite 파일을 사용합니다. 마지막 명령은 Raon 키가 필요하며 외부 모델을 호출합니다.

| 학습 게시판 테스트 질문 | 실행 결과 요약 | 참고 게시글 ID |
| --- | --- | --- |
| 프로세스와 스레드의 문맥 교환 비용은 왜 달라요? | 같은 프로세스의 스레드는 주소 공간을 공유합니다. 프로세스 전환은 주소 공간 변경에 따른 비용도 고려합니다. | `31e137cb5011ec5705b79567` |
| 격자 최단거리에서 BFS를 쓰는 이유는? | 이동 비용이 같으면 가까운 거리부터 방문하므로 처음 도달한 거리가 최단거리입니다. | `0c0c92a67badbcbf6ad74b57` |
| RAG 청크 크기와 중첩을 어떻게 정하나요? | 문맥을 유지하도록 나누고 일부를 겹칩니다. 중복 문단은 출처 단위로 합칩니다. | `e1949356a1f4e0705eb35656` |
| ETag와 If-None-Match는 어떤 관계예요? | 캐시의 ETag를 서버와 대조하고 변경이 없으면 304 응답으로 기존 본문을 재사용합니다. | `202f2a5f7c0ba394d7edc23f` |
| 금성 대기권의 황산 구름은 어떤 과정으로 형성되나요? | 게시글에서 근거를 찾지 못해 답변을 보류했습니다. | 없음 |

Python 테스트 206개, JavaScript 테스트 4개와 로컬 통합 검증이 통과했습니다. Raon으로도 위 5개 질문의 출처와 근거 부족 처리를 확인했습니다. 이후 자유 입력 채팅 검증에서 “프로세스와 스레드 차이가 헷갈립니다. 글을 올려도 될까요?”를 일반 검색으로 분류해 중복 확인 테스트가 실패했습니다. 글쓰기 화면의 **AI로 점검**은 초안을 명시적으로 전달하므로 이 분류 단계와 별도로 검증됩니다.

## 구현하며 배운 점과 한계

- **출처의 ID를 유지해야 후속 질문이 이어집니다.** 댓글 질문이 실패한 뒤 빈 검색 결과로 이전 곡을 덮어쓰면 무관한 글이 선택됐습니다. 마지막으로 확인한 곡과 글의 연결을 유지하도록 변경했습니다.
- **질문에 따라 필요한 근거가 다릅니다.** “쉬운 드럼”은 순간 타수만으로 설명하기 어렵습니다. 동시타와 서로 다른 타격 시점을 구분하고 연타 지속 시간, 악기 조합 전환을 함께 보여줍니다. 실제 손발 배치나 개인별 난이도는 악보만으로 확정할 수 없습니다.
- **검색 범위와 생성 결과를 따로 검증해야 합니다.** 모델이 도구를 잘못 고르거나 해싱으로 표현이 다른 문장을 놓칠 수 있습니다. 같은 의도를 여러 표현으로 반복 검증하고 도구 선택 정확도와 검색 적중률을 따로 측정하는 것이 다음 과제입니다.
- **추정 위치에는 오차가 있습니다.** 영상 시간표가 비어 있는 구간은 같은 연주 회차의 앞뒤 시점으로 보간합니다. 영상과 악보의 편곡이 다르면 싱크가 어긋날 수 있습니다.

[구현 원칙](agent.md) · [음악 검색·악보 분석 상세](docs/music-search.md) · [DB 스키마](database.py) · [통합 검증 코드](verify.py)
