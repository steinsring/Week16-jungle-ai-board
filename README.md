# WhyBlunder

체스 포지션이나 일반 질문을 올리고, 공개 게시글 검색과 Stockfish로 복기하는 한국어 Q&A 게시판입니다. [제품 요구사항](prd.md)과 [도구별 입출력](docs/mcp-tools.md)을 참고하세요.

## 설치

Python 3.11, SQLite 3.38 이상, Stockfish가 필요합니다. 프로젝트 루트에서 실행합니다.

```sh
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

이미 준비한 가상환경은 그대로 사용합니다. macOS에서 Stockfish가 없다면 `brew install stockfish`로 설치합니다. 실행 파일이 PATH에 없다면 `.env`에 `STOCKFISH_PATH`를 지정합니다.

## 로컬 실행

```sh
.venv/bin/python -m flask --app app seed
.venv/bin/python app.py
```

기본 주소는 [http://127.0.0.1:5050](http://127.0.0.1:5050)입니다. `PORT`로 바꿀 수 있습니다. 서버를 처음 실행하면 SQLite 테이블을 생성합니다. `seed`는 빠진 샘플 질문과 댓글을 추가하고 인덱스를 만듭니다. 일반 질문 15개와 포지션 질문 15개를 포함합니다.

- 질문 작성 화면에서 FEN을 붙이거나 예시를 선택합니다. 실제 수를 추가하려면 기물을 드래그하거나 두 칸을 차례로 선택합니다.
- 등록한 글 하단에서 AI 분석을 열고 추천 수순과 실제 수순을 비교합니다. 새 댓글을 단 뒤 요약을 다시 열면 최신 의견을 반영합니다.
- AI 도우미의 예시 버튼으로 검색, 중복 확인, 글쓰기, 댓글 요약, 포지션 분석을 실행합니다. 예시의 글 번호는 빈 DB에 샘플을 등록한 경우를 기준으로 합니다.

## 모델과 저장소

기존 `.env`를 유지하고, 없으면 `.env.example`을 복사합니다. API 키는 서버에서만 사용합니다.

- `GEMINI_API_KEY`를 설정하면 공개 게시글과 댓글을 Gemini로 임베딩하며 질문, 도구 결과와 관련 글을 답변 생성에 사용합니다. 기본 생성 모델은 `gemini-3.5-flash-lite`이며 `LLM_MODEL`로 변경할 수 있습니다. 검색 모델은 `gemini-embedding-2`입니다.
- 키가 없거나 `WHYBLUNDER_OFFLINE=1`이면 네트워크 요청 없이 FAISS 어휘 검색, 원문 발췌, 규칙 기반 도구 선택과 실제 Stockfish를 사용합니다. 생성형 AI 품질은 온라인에서 확인해야 합니다.
- `STOCKFISH_DEPTH` 기본값은 14, `STOCKFISH_TIMEOUT` 기본값은 수순당 10초입니다.
- `instance/`에 SQLite와 FAISS 인덱스를 보관합니다. 인덱스 갱신은 단일 앱 프로세스를 기준으로 합니다. 실행 모드를 바꾸고 전체 검색 인덱스를 갱신하려면 `.venv/bin/python -m flask --app app reindex`를 실행합니다. 이미 저장한 게시글 분석은 유지합니다.
- 사용자 인증이 없는 로컬 데모입니다. 질문과 댓글은 공개되고 도우미 요청 및 도구 호출 내역은 로컬 DB에 기록됩니다.

## 도구와 테스트

로컬 MCP 클라이언트에서 작업 폴더를 프로젝트 루트로 설정하고 `.venv/bin/python -m src.mcp_stdio`를 실행합니다. 도구 6개는 표준 입출력으로 호출합니다.

```sh
.venv/bin/python -m pytest -q
.venv/bin/python -m compileall -q app.py src
```

테스트는 임시 DB를 사용하고 외부 모델 요청은 모의 응답으로 검증합니다. Stockfish가 없으면 실제 엔진 테스트 일부를 건너뜁니다. HTML과 ES 모듈은 Flask에서 직접 제공하므로 별도 프런트엔드 빌드는 없습니다.

## 커밋 이력

일반 Git 저장소에서는 `git log --oneline`을 사용합니다. 작업 환경에 `.git` 대신 `.local-history`가 있다면 다음 명령으로 확인합니다.

```sh
git --git-dir=.local-history --work-tree=. log --oneline
```

이력 번들이 있는 경우 `git clone whyblunder.bundle ../whyblunder-clone`으로 별도 폴더에 표준 Git 저장소를 복원할 수 있습니다. 가상환경, API 키와 로컬 DB는 번들에 포함되지 않습니다.
