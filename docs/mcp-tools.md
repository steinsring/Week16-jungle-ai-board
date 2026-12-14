# WhyBlunder MCP 도구 입출력

[도구 정의 JSON](mcp-tools.json)은 `tools/list`에서 사용할 도구 6개의 스키마다. 아래 예시는 각각 한 번의 호출에서 주고받는 `arguments`와 `structuredContent`만 발췌했다. 예시 점수와 수순은 형식을 설명하기 위한 값이다.

## 공통 규칙

- [MCP 도구 명세](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)에 따라 `arguments`는 `inputSchema`로, 성공 결과의 `structuredContent`는 `outputSchema`로 검증한다. 호환성을 위해 동일한 결과를 JSON 문자열로 직렬화한 `content` 텍스트 블록도 반환한다.
- 필수 필드 누락, 정의되지 않은 필드, 빈 문자열을 거부한다. ID는 양의 정수다. 날짜는 UTC 기준으로 처리한다. 서버는 이전 요청의 글 ID나 포지션을 재사용하지 않는다.
- [HTTP API](../prd.md#공통-api-응답-형식)의 `success`, `data`, `error`는 Flask가 최종 응답에서 구성한다. 실행 중간에는 클라이언트에 도구 호출을 전송하지 않는다.

## P0

### search_posts

모든 입력은 선택 사항이다. 제목·본문에 대한 키워드 검색과 태그, 작성일 조건을 모두 만족하는 글을 최신순으로 반환한다. 시작일과 종료일을 포함하며 역전된 기간은 거부한다. `limit` 기본값은 5, 허용 범위는 1~20이다. 일치하는 글이 없으면 빈 목록을 반환한다.

```json
{
  "arguments": {"keyword": "퀸", "tag": "opening", "date_from": "2026-12-01", "limit": 5},
  "structuredContent": {
    "items": [{
      "id": 12, "title": "초반에 퀸을 꺼내도 되나요?", "author": "benny",
      "tags": ["opening"], "created_at": "2026-12-14T09:30:00Z",
      "comment_count": 1, "has_position": true
    }]
  }
}
```

### get_post

`post_id`로 글과 댓글을 조회한다. 일반 질문은 `fen`과 `played_move_uci`가 모두 `null`이다. 포지션만 첨부한 글은 실제 수만 `null`이다.

```json
{
  "arguments": {"post_id": 12},
  "structuredContent": {
    "id": 12, "title": "초반에 퀸을 꺼내도 되나요?", "author": "benny",
    "body": "킹을 빨리 공격하려고 퀸을 움직였어요.", "tags": ["opening"],
    "created_at": "2026-12-14T09:30:00Z", "is_sample": false, "has_analysis": false,
    "fen": "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2",
    "played_move_uci": "d1h5",
    "comments": [
      {"id": 31, "author": "chess01", "body": "기물 전개도 고려해 보세요.", "created_at": "2026-12-14T09:35:00Z"}
    ]
  }
}
```

### suggest_tags

제목과 본문을 입력하면 중복을 제거한 태그 후보를 반환한다. 사용자가 글을 등록하기 전까지 저장하지 않는다.

```json
{
  "arguments": {"title": "초반에 퀸을 꺼내도 되나요?", "body": "킹을 빨리 공격하려고 퀸을 움직였어요."},
  "structuredContent": {"suggested_tags": ["opening", "queen", "development"]}
}
```

### analyze_position

Flask가 해당 글에서 읽은 시작 FEN과 실제 수를 전달한다. 서버에서 python-chess로 FEN과 실제 수의 합법성을 확인한다. 깊이는 서버가 정하고 결과에 기록한다.

- 두 수순을 모두 **시작 시점에 둘 차례인 쪽**의 관점으로 평가한다. `cp`는 센티폰, `mate`는 메이트까지의 수다. 양수는 해당 쪽에 유리하고 음수는 상대에게 유리하다.
- `best_line.pv_uci`의 첫 수가 추천 수다. `played_line.pv_uci`는 입력한 실제 수로 시작한다. 실제 수가 생략되거나 `null`이면 `played_line`도 `null`이다.
- 합법 수가 없는 종료 포지션은 `NO_LEGAL_MOVES`로 안내한다. 게시글 검색, 한국어 피드백 작성과 캐시 저장은 이 도구 밖에서 처리한다.

```json
{
  "arguments": {
    "fen": "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2",
    "played_move_uci": "d1h5"
  },
  "structuredContent": {
    "perspective": "white", "depth": 16,
    "best_line": {"score": {"unit": "cp", "value": 25}, "pv_uci": ["g1f3", "b8c6"]},
    "played_line": {"score": {"unit": "cp", "value": -15}, "pv_uci": ["d1h5", "b8c6"]}
  }
}
```

## P1

### summarize_thread

글과 최신 댓글을 요약한다. 댓글이 없으면 본문만 요약하고 `comment_count`를 0으로 반환한다. 새 댓글이 등록되면 이전 요약을 재사용하지 않는다.

```json
{
  "arguments": {"post_id": 12},
  "structuredContent": {
    "post_id": 12, "summary": "초반 공격과 기물 전개 중 무엇을 우선할지 묻는 글입니다.",
    "key_points": ["공격을 서두르기 전에 기물 전개를 고려하자는 의견이 있습니다."],
    "comment_count": 1, "cached": false
  }
}
```

### detect_duplicate

제목과 본문으로 게시글 RAG를 검색한다. 선택 입력인 `exclude_post_id`의 글은 제외한다. 관련성 기준을 통과한 서로 다른 글을 최대 3개까지 반환한다. `score`는 검색 유사도이며 중복 확률로 해석하지 않는다. 후보가 없으면 `matches`는 빈 목록이다.

```json
{
  "arguments": {"title": "퀸을 빨리 전개하면 왜 위험한가요?", "body": "초반 공격이 목표입니다."},
  "structuredContent": {
    "matches": [
      {"post_id": 12, "title": "초반에 퀸을 꺼내도 되나요?", "score": 0.89, "reason": "두 글 모두 초반 퀸 전개의 위험을 묻습니다."}
    ]
  }
}
```

## 오류와 실행 기록

등록되지 않은 도구나 잘못된 요청 구조는 JSON-RPC 오류로 처리한다. 도구 실행 중 발생한 오류는 `isError: true`와 함께 `content`의 텍스트 블록에 아래 객체를 JSON 문자열로 담는다. 성공용 `structuredContent`는 생략한다.

```json
{"code": "ILLEGAL_MOVE", "message": "해당 포지션에서 둘 수 없는 수입니다.", "field": "played_move_uci"}
```

`code`와 한국어 `message`는 필수다. 특정 입력과 관련된 경우에만 `field`를 넣는다. 공통 오류 코드는 `INVALID_ARGUMENT`, `POST_NOT_FOUND`, `INVALID_FEN`, `ILLEGAL_MOVE`, `NO_LEGAL_MOVES`, `ENGINE_UNAVAILABLE`, `LLM_ERROR`, `SEARCH_UNAVAILABLE`, `TOOL_TIMEOUT`을 사용한다.

호출별로 [agent_tool_calls](../schema.sql)에 도구명, 인자, 결과나 오류, 상태, 소요 시간을 기록한다. 실행 ID와 순번은 호출자가 관리하며 모델이 입력하지 않는다. Agent를 거치지 않은 호출은 두 필드를 비워 둔다.
