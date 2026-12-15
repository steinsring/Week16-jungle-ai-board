import json
import sqlite3
from datetime import datetime, timezone
from time import monotonic

from models import ModelError
from drum_passages import FOCUSES as DRUM_FOCUSES
from vocal_passages import FOCUSES as VOCAL_FOCUSES
from song_score_search import PART_WORDS, PASSAGE_TOOLS
from song_score_sections import SECTION_NAMES
from tools import ToolError, validate_arguments


NAME_TEXT = {"type": "string", "minLength": 1, "maxLength": 120}
SCOPE = {"song": {**NAME_TEXT, "description": "곡 제목 원문 또는 조회된 곡 ID"},
         "artist": {**NAME_TEXT, "description": "아티스트 이름 또는 별칭"},
         "scope": {"type": "string", "enum": ["catalog"],
                   "description": "전체 곡에서 추천하거나 다른 곡까지 검색해 달라고 할 때만 사용. 특정 곡 조회에 실패한 경우 사용 금지"}}
PART = {"type": "string", "enum": [*PART_WORDS, "violin", "viola", "cello", "strings", "ensemble",
                                  "chromatic-percussion", "reed", "contrabass", "clarinet", "brass", "other"]}
PART_SCOPE = {"song": SCOPE["song"], "artist": SCOPE["artist"], "part": PART,
              "score_id": {**NAME_TEXT, "description": "지정 판본이 있을 때만 입력"},
              "part_id": {**NAME_TEXT, "description": "개요에서 확인한 특정 파트 ID가 필요할 때만 입력"}}
BARS = {**PART_SCOPE, "start_bar": {"type": "integer", "minimum": 0, "maximum": 10000,
                                  "description": "악보에 쓰인 시작 마디 번호"},
        "length": {"type": "integer", "minimum": 1, "maximum": 8, "description": "연속 마디 수"}}
PASSAGE_SCOPE = {key: PART_SCOPE[key] for key in ("song", "artist", "score_id", "part_id")}
RECOMMENDATIONS = "search_song_recommendations"
LANGUAGE = {"type": "string", "enum": ["ko", "any"],
            "description": "한국곡·국내곡·가요·한국어로 부르는 곡으로 제한하면 ko, 언어 제한이 없으면 any. 제목의 언어와 무관하다."}
SIMILAR_SEARCHES = {"search_similar_rhythms", "search_similar_progressions", "search_similar_drum_patterns", "search_similar_vocal_melodies"}
SCORE_ORDER = {"type": "string", "enum": ["easy", "hard"],
               "description": "easy는 연주하거나 부르기 편한 순, hard는 부담이 큰 순"}
DEFINITIONS = {
    "resolve_songs": ("곡 제목과 아티스트를 찾아 정식 이름과 ID를 확인한다.",
                      {"name": {**NAME_TEXT, "description": "제목이나 아티스트의 이름"},
                       "artist": SCOPE["artist"]}, []),
    RECOMMENDATIONS: ("분위기·장르·주제 조건이 있는 연주곡이나 가창곡 추천. 곡 설명과 악보 난이도를 대조해 순위를 낸다. "
                      "가수 지정 시 해당 가수 안에서만 추천한다. 음악적 특징 없이 난이도만 묻는 경우는 search_score_difficulty를 사용한다.",
                      {"part": {"type": "string", "enum": list(PART_WORDS)},
                       "order": SCORE_ORDER, "artist": SCOPE["artist"], "language": LANGUAGE,
                       "query": {**NAME_TEXT, "maxLength": 2500,
                                 "description": "분위기나 장르를 표현한 짧은 구절만 발췌. 예시는 '경쾌한 록', '몽환적인'. 연주 파트, 쉬움·어려움, 가수명과 언어 조건 제외."}},
                      ["part", "order", "query"]),
    "inspect_score_part": ("한 곡의 악기 파트 개요. 진입, 박자, 템포, 악보 구간, 마디별 타수 분포와 판본·파트 ID를 조회한다. 연습할 구간을 골라야 할 때는 search_score_difficulty를 먼저 사용한다.",
                           PART_SCOPE, ["song", "part"]),
    "search_similar_rhythms": ("기타 리듬·스트로크, 베이스 리듬, 건반 리듬이 비슷한 다른 곡을 찾는다. 같은 악기의 음이 시작되는 박을 비교한다. 기본 4마디.",
                               {**{key: BARS[key] for key in ("song", "artist", "start_bar", "length")},
                                "part": {"type": "string", "enum": ["guitar", "bass", "piano"]}}, ["song", "part"]),
    "search_similar_drum_patterns": ("한 곡과 드럼 라인·리듬이 비슷한 다른 곡들을 전체 악보에서 검색해 비교할 두 구간과 순위를 반환한다. 비교곡을 지정하지 않았을 때 사용.",
                                      {key: BARS[key] for key in ("song", "artist", "start_bar", "length")}, ["song"]),
    "search_similar_vocal_melodies": ("보컬 멜로디·가창 선율·노래 라인이 비슷한 다른 곡을 찾는다. 기준곡을 제외한 악보에서 이조와 템포 차이를 허용해 음높이 흐름과 리듬을 비교한다. 시작 마디 생략 시 전곡 탐색, 기본 4마디.",
                                      {key: BARS[key] for key in ("song", "artist", "start_bar", "length")}, ["song"]),
    "search_score_patterns": ("한 곡 안에서 반복 구간을 찾거나, 사용자가 직접 지정한 두 곡의 패턴을 비교한다. target_song을 생략하면 반드시 같은 곡 안의 반복만 찾는다. 유사한 다른 곡을 추천할 수 없다.",
                              {**BARS, "target_song": {**NAME_TEXT, "description": "비교할 다른 곡 ID 또는 제목"},
                               "target_bar": {**BARS["start_bar"], "description": "비교 대상의 마디 번호를 지정했을 때만 입력"}},
                              ["song", "part"]),
    "get_score_bars": ("악보 마디별 원본 노트 조회. 악기별 또는 기보 음높이별 시작 박, 드럼 동시타 조합과 횟수, 리듬을 확인한다. 기본 1마디.",
                       BARS, ["song", "part", "start_bar"]),
    "compare_vocal_difficulty": ("기준곡보다 보컬이 더 어렵거나 쉬운 다른 노래를 찾는다. 기준곡과 다른 모든 곡의 보컬 음역 폭, 고음역 연속 시간을 함께 비교한다. artist는 기준곡 가수.",
                                 {"song": SCOPE["song"], "artist": SCOPE["artist"], "order": SCORE_ORDER}, ["song", "order"]),
    "search_score_difficulty": ("분위기나 장르 조건이 있는 곡 추천은 search_song_recommendations를 쓴다. 곡에서 부르거나 연주하기 어려운 부분, 연습 구간, 파트 난이도, 최고음 등을 찾는다. "
                                "한 곡의 보컬이나 드럼은 구간별 후보를 비교한 뒤 후속 도구로 확인한다. "
                                "song, artist 또는 전체 추천의 scope=catalog 중 검색 범위를 명시한다.",
                                {**SCOPE, "part": {"type": "string", "enum": [*PART_WORDS, "unspecified"]},
                                 "order": SCORE_ORDER, "language": LANGUAGE}, ["part"]),
    "search_score_solo": ("명시적으로 요청한 독주 구간 전용. 다른 파트의 반주와 솔로 표기를 대조한다. "
                          "파트 전체에서 어려운 대목을 찾을 때는 search_score_difficulty를 사용한다.",
                          {**PART_SCOPE, "focus": {"type": "string", "enum": ["location", "difficulty"],
                             "description": "location은 독주 위치, difficulty는 그 독주만 분석"}},
                          ["song", "part"]),
    "get_drum_passage": ("후보를 비교해 질문에 맞는 연주 구간 한 곳을 확인한다. 일반적인 난이도는 연타가 지속되거나 동작이 바뀌는 곳을 우선 검토한다. "
                         "별도 표기가 없으면 필인은 연습 후보로 제안한다. 최종 답변에는 마디와 연습할 동작을 두 문장으로 요약한다. 상세 수치는 차트에서 볼 수 있다.",
                         {**PASSAGE_SCOPE,
                          "focus": {"type": "string", "enum": list(DRUM_FOCUSES),
                                    "description": "difficulty=전반적인 드럼 난이도와 어려운 구간, roll=같은 악기의 등간격 연타와 간격, sustain=빠른 연타를 계속 유지하는 4초, speed=짧은 1초의 연타, hits=동시타 포함 1초 타수, "
                                                   "variety=여러 악기나 탐을 오가는 필인 연습, change=바로 앞 마디와 대비, rarity=곡 전체에서 드문 패턴"}},
                         ["song", "score_id", "part_id", "focus"]),
    "get_vocal_passage": ("선택한 보컬 구간의 원음표, 직전과 직후의 악보상 쉼, 음정 도약을 읽는다. 일반 난이도 질문에는 음역 끝값보다 높은 소리를 반복하거나 길게 내야 하는 부분에 주목한다. "
                          "어느 대목에서 어떤 동작이 부담인지 먼저 답하고 마디와 수치로 설명한다.",
                          {**PASSAGE_SCOPE, "focus": {"type": "string",
                              "enum": list(VOCAL_FOCUSES),
                              "description": "tessitura=높은 음역에 머무르거나 반복하는 구간, sustain=고음 유지, phrase=악보상 쉼이 적은 구간, leap=음정 도약, peak=최고음 위치, low=최저음 위치"}},
                          ["song", "score_id", "part_id", "focus"]),
    "search_score_section": ("곡의 인트로·전주·도입부(intro), 후렴(chorus), 하이라이트(highlight)의 재생 시작 위치를 찾는다. "
                             "인트로 표기가 없으면 악보의 시작점을 제공한다.",
                             {**SCOPE, "section": {"type": "string", "enum": list(SECTION_NAMES)}},
                             ["song", "section"]),
    "search_similar_progressions": ("기준곡과 코드 진행이 비슷한 다른 노래를 전체 악보에서 찾아 순위를 매긴다. "
                                    "조가 달라도 근음 간격·화음 유형과 변화 시점을 비교하고 두 곡의 실제 코드와 재생 구간을 제공한다. "
                                    "파트나 음도 입력은 필요 없다. 기준곡은 직전 대화에서도 가져올 수 있다.",
                                    {"song": SCOPE["song"], "artist": SCOPE["artist"],
                                     "section": {"type": "string", "enum": ["whole", *SECTION_NAMES, "bars"],
                                                 "description": "어느 구간과 비슷한가? 후렴·코러스면 chorus, 마디 지정은 bars, 별도 구간 지정이 없으면 whole. 선택한 구간 위치는 도구가 직접 확인한다."},
                                     "start_bar": {**BARS["start_bar"], "description": "특정 구간을 요청했을 때만 기준곡의 시작 마디. 생략 시 곡 전체"},
                                     "length": {"type": "integer", "minimum": 1, "maximum": 64,
                                                "description": "start_bar가 있는 경우에만 지정할 마디 수. 기본 8마디"}}, ["song"]),
    "search_score_progression": ("숫자로 지정한 음도 배열 전용. 숫자는 코드 근음의 음계 도수다. 기준곡을 이용한 유사곡 추천에는 search_similar_progressions를 쓴다.",
                                 {**SCOPE, "degrees": {"type": "array", "minItems": 2, "maxItems": 32,
                                                        "items": {"type": "integer", "minimum": 1, "maximum": 7}}},
                                 ["degrees"]),
    "search_song_lyrics": ("가사에 표현이 그대로 들어 있는지 원문과 악보에 기록된 음절에서 찾는다.",
                           {**SCOPE, "phrase": NAME_TEXT}, ["phrase"]),
    "search_song_text": ("주제나 분위기로 곡을 찾고 곡 내용을 확인한다. 가수만 지정한 추천은 artist만 입력한다. 주제나 분위기가 있으면 해당 조건을 query에 풀어 쓴다. 주제는 keyword에 핵심 명사를 넣고 흥행 이력은 source=description, keyword=차트로 검색한다. source 생략 시 가사와 설명을 함께 찾는다.",
                         {**SCOPE, "language": LANGUAGE, "query": {**NAME_TEXT, "maxLength": 2500},
                          "keyword": {**NAME_TEXT, "description": "주제의 핵심 명사 한 단어가 실제로 있는 문단에서 검색한다. 예를 들어 이별 발라드라면 이별. 분위기만 묻거나 특정 곡의 내용 질문이면 생략한다."},
                          "source": {"type": "string", "enum": ["lyrics", "description"]}}, []),
}


class SongTools:
    def __init__(self, catalog, models):
        self.catalog = catalog
        self.models = models
        self.specs = {
            name: {"name": name, "description": description, "inputSchema": {
                "type": "object", "properties": properties, "required": required, "additionalProperties": False,
            }}
            for name, (description, properties, required) in DEFINITIONS.items()
        }

    def call(self, name, arguments, *, origin, run_id=None, question="", seen=None, catalog_locked=False,
             similarity_only=False):
        started_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        start = monotonic()
        try:
            if not isinstance(name, str) or name not in self.specs:
                raise ToolError("unknown_tool", "등록된 곡 검색 도구를 선택해 주세요.")
            values = validate_arguments(self.specs[name]["inputSchema"], arguments)
            if seen is not None:
                key = name, json.dumps(values, sort_keys=True, ensure_ascii=False)
                if key in seen:
                    raise ToolError("repeated_tool", "같은 곡 검색 도구와 입력을 이미 사용했어요.")
                seen.add(key)
            if similarity_only and name not in SIMILAR_SEARCHES:
                raise ToolError("comparison_scope", "기준곡을 제외한 다른 곡을 검색하는 비교 도구를 선택하세요.")
            if catalog_locked and (name == RECOMMENDATIONS or values.get("scope") == "catalog"):
                raise ToolError("missing_scope", "지정한 곡이나 아티스트를 먼저 확인해야 해요.")
            if origin == "song_agent" and name == "search_score_difficulty" and not SCOPE.keys() & values.keys():
                raise ToolError("missing_scope", "특정 곡을 분석할지 여러 곡을 추천할지 확인하지 못했어요.")
            reply = {"ok": True, "data": self.catalog.run_tool(question, self.models, name, values)}
        except ToolError as error:
            reply = {"ok": False, "error": {"code": error.code, "message": str(error)}}
        except ModelError as error:
            reply = {"ok": False, "error": {"code": "model_error", "message": str(error)}}
        except sqlite3.Error:
            reply = {"ok": False, "error": {"code": "database_error", "message": "곡 데이터 조회가 실패했어요."}}
        except (ValueError, RuntimeError) as error:
            reply = {"ok": False, "error": {"code": "song_tool_failed", "message": str(error)}}
        self.catalog.database.record_tool_call({
            "tool": name if isinstance(name, str) else None, "origin": origin,
            "argument_names": sorted(arguments) if isinstance(arguments, dict) else [], "run_id": run_id,
            "started_at": started_at, "duration_ms": round((monotonic() - start) * 1000),
            "ok": reply["ok"], "error": reply.get("error"),
        })
        return reply

    def passage_choice(self, name, focuses):
        spec = self.specs[name]
        schema = spec["inputSchema"]
        focus = {**schema["properties"]["focus"], "enum": focuses}
        return {"type": "function", "function": {"name": name, "description": spec["description"],
                "parameters": {**schema, "properties": {"focus": focus}, "required": ["focus"]}}}

    def rephrase_recommendation(self):
        schema = self.specs[RECOMMENDATIONS]["inputSchema"]
        return {"type": "function", "function": {
            "name": RECOMMENDATIONS,
            "description": "동의어나 다른 어미로 한 번만 재검색한다. 사용자가 원한 음악적 특징을 모두 유지하며 장르나 조건을 추가하지 않는다. 가수·파트·난이도는 서버가 유지한다.",
            "parameters": {**schema, "properties": {"query": schema["properties"]["query"]}, "required": ["query"]}}}

    def model_tools(self, *, planning=False, passages=(), single_song=False, catalog_locked=False, retry_scope=False,
                    similarity_only=False):
        catalog_locked = catalog_locked or single_song
        offered = []
        available = [name for name in self.specs if name not in PASSAGE_TOOLS or PASSAGE_TOOLS[name] in passages]
        if similarity_only:
            available = [name for name in available if name in SIMILAR_SEARCHES]
        elif catalog_locked and not planning:
            available.remove(RECOMMENDATIONS)
        if retry_scope:
            available = [name for name in available if name in {RECOMMENDATIONS, "resolve_songs", "search_score_difficulty"}]
        for name in available:
            spec = self.specs[name]
            schema = spec["inputSchema"]
            properties = dict(schema["properties"])
            if catalog_locked and not planning:
                properties.pop("scope", None)
            if name == "search_score_patterns":
                properties["target_song"] = {**NAME_TEXT, "description": "두 곡이면 두 번째 곡의 원제, 한 곡 내부 반복이면 song과 동일한 값"}
                schema = {**schema, "required": [*schema["required"], "target_song"]}
            elif single_song and (planning or not catalog_locked):
                properties["catalog_request"] = {
                    "type": "string", "description": "지정곡 외의 다른 곡 검색이 필요할 때만 질문에서 그 요청 부분을 그대로 인용한다. 한 곡 분석이면 생략한다."}
            if name == "search_score_difficulty" and not catalog_locked:
                # The model explicitly selects the scope. MCP accepts a title,
                # an artist or scope=catalog without redundant selector fields.
                properties["song"] = {**SCOPE["song"], "minLength": 0,
                                      "description": "질문에 등장하는 곡명이나 알 수 없는 고유명사를 그대로 적는다. 곡명 없이 추천할 때만 빈 문자열을 넣는다."}
                properties["scope"] = {"type": "string", "enum": ["song", "artist", "catalog"],
                                       "description": "지정곡 분석이면 song과 곡명, 가수 한정이면 artist와 가수명, 전체 추천이면 catalog"}
                schema = {**schema, "required": ["song", "scope", *schema["required"]]}
            elif retry_scope and name == "search_score_difficulty":
                schema = {**schema, "required": ["song", *schema["required"]]}
            if name == "search_score_solo":
                properties.pop("score_id")
                properties.pop("part_id")
                schema = {**schema, "required": [*schema["required"], "focus"]}
            if name == RECOMMENDATIONS:
                schema = {**schema, "required": [*schema["required"], "language"]}
            if name == "search_similar_progressions":
                schema = {**schema, "required": [*schema["required"], "section"]}
            if similarity_only:
                # The conversational reference is already resolved. Expose
                # only the musical criterion and optional range to the model.
                properties.pop("song")
                properties.pop("artist")
                schema = {**schema, "required": [k for k in schema["required"] if k != "song"]}
            if planning:
                plan = {"type": "array", "items": {"type": "string", "enum": available},
                        "maxItems": 3, "description": "질문 하나면 첫 도구 하나만 적는다. 독립된 질문이 여러 개일 때만 추가한다. 후속 도구는 결과를 읽고 고른다."}
                properties = {"plan": plan, **properties}
                schema = {**schema, "required": ["plan", *schema["required"]]}
            offered.append({"type": "function", "function": {
                "name": name, "description": spec["description"], "parameters": {**schema, "properties": properties}}})
        return offered
