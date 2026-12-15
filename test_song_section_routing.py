import json
import unittest
from unittest.mock import Mock, patch

from song_agent import SongAgent
from song_catalog import SongCatalog
from song_evidence import EvidenceBook


def tool_call(identifier, tool_name, **arguments):
    return {"tool_calls": [{"id": identifier, "function": {"name": tool_name, "arguments": json.dumps(arguments)}}]}


class SongSectionRoutingTests(unittest.TestCase):
    def setUp(self):
        self.database = Mock()
        self.catalog = SongCatalog(self.database)
        self.hero = {"id": "hero", "title": "히어로", "artist": "LUCY"}
        self.catalog.list_songs = Mock(return_value=[
            self.hero,
            {"id": "other", "title": "항해", "artist": "유다빈밴드"},
        ])
        self.local = Mock(mode="local")
        self.raon = Mock(mode="raon")
        self.raon.generate.return_value = "PART"

    @patch("song_catalog.find_score_section")
    def test_structural_terms_scope_by_the_whole_title(self, resolve):
        resolve.return_value = {"mode": "score_section", "answer": "구간", "sources": [], "insufficient": False}
        for question, section in (
            ("히어로 전주", "intro"),
            ("히어로 인트로", "intro"),
            ("히어로 코러스", "chorus"),
            ("히어로 하이라이트", "highlight"),
            ("루시의 〈히어로〉 후렴구", "chorus"),
        ):
            with self.subTest(question=question):
                result = SongAgent(self.catalog, self.local).run(question)
                resolve.assert_called_once_with(self.database, question, [self.hero], section)
                self.assertEqual(result["mode"], "score_section")
                resolve.reset_mock()
        for question in ("코러스", "없는히어로 코러스", "유다빈밴드 하이라이트"):
            with self.subTest(question=question):
                self.catalog.ask(question, self.local)
                resolve.assert_called_once_with(self.database, question, [], "chorus" if "코러스" in question else "highlight")
                resolve.reset_mock()

    @patch("song_catalog.find_score_section")
    def test_raon_repairs_resolution_and_chooses_section_using_the_returned_id(self, resolve):
        source = {"id": "hero", "title": "히어로", "label": "[1] 악보 구간"}
        resolve.return_value = {"mode": "score_section", "answer": "후렴은 26마디예요. [1]",
                                "sources": [source], "song_scores": [self.hero], "insufficient": False}

        def select(messages, offered, *, required):
            tools = [json.loads(message["content"]) for message in messages if message["role"] == "tool"]
            if not tools:
                self.assertTrue(required)
                self.assertGreater(len(offered), 1)
                return tool_call("first", "resolve_songs", name="없는 히어로")
            if len(tools) == 1:
                self.assertEqual(tools[-1]["id"], "R1")
                self.assertTrue(tools[-1]["insufficient"])
                return tool_call("second", "resolve_songs", name="히어로", artist="루시")
            if len(tools) == 2:
                self.assertEqual(tools[-1]["id"], "R2")
                self.assertEqual(tools[-1]["songs"], [self.hero])
                return tool_call("third", "search_score_section", song=tools[-1]["songs"][0]["id"], section="chorus")
            self.assertEqual(tools[-1]["id"], "R3")
            self.assertEqual(tools[-1]["sources"][0]["song_id"], "hero")
            return {"content": json.dumps({"use": [tools[-1]["id"]]})}

        self.raon.select_song_tools.side_effect = select
        question = "히어로 코러스"
        result = SongAgent(self.catalog, self.raon).run(question)
        resolve.assert_called_once_with(self.database, question, [self.hero], "chorus")
        self.assertEqual(result["sources"], [source])
        self.assertEqual(result["used_tools"], ["resolve_songs", "search_score_section"])
        logged = [call.args[0] for call in self.database.record_tool_call.call_args_list]
        self.assertEqual([(step["tool"], step["ok"]) for step in logged],
                         [("resolve_songs", True), ("resolve_songs", True), ("search_score_section", True)])

    @patch("song_catalog.find_score_section")
    @patch("song_catalog.find_difficulty")
    def test_combines_section_and_drums_with_validated_global_citations(self, difficulty, resolve):
        body = {"mode": "score_section", "song_scores": [self.hero], "insufficient": False}
        resolve.return_value = {**body, "answer": "후렴은 26마디예요. [1]",
                                "sources": [{"id": "hero", "title": "히어로", "label": "[1] 후렴 악보"}]}
        difficulty.return_value = {**body, "answer": "드럼 타격은 33마디에 몰려요. [1]",
                                   "sources": [{"id": "hero", "title": "히어로", "label": "[1] 드럼 악보"}]}
        self.raon.select_song_tools.side_effect = [
            tool_call("chorus", "search_score_section", song="hero", section="chorus"),
            tool_call("drums", "search_score_difficulty", part="drums", order="hard"),
            {"content": json.dumps({"use": ["R1", "R2"], "answer": "생성한 잘못된 인용 [99]"})},
        ]
        result = SongAgent(self.catalog, self.raon).run("히어로 후렴과 드럼이 가장 어려운 부분")
        self.assertEqual(difficulty.call_args.args[2], [self.hero])
        self.assertEqual(result["used_tools"], ["search_score_section", "search_score_difficulty"])
        self.assertEqual([source["label"] for source in result["sources"]], ["[1] 후렴 악보", "[2] 드럼 악보"])
        self.assertIn("후렴은 26마디예요. [1]", result["answer"])
        self.assertIn("드럼 타격은 33마디에 몰려요. [2]", result["answer"])
        self.assertNotIn("[99]", result["answer"])

    @patch("song_catalog.find_score_section")
    @patch("song_catalog.find_difficulty")
    def test_literal_lyrics_and_explicit_difficulty_keep_their_routes(self, difficulty, resolve):
        self.catalog.exact_lyrics = Mock()
        for question, expected in (
            ('가사에 "인트로"가 나오는 곡 찾아줘', "인트로"),
            ('가사에 "코러스"가 나오는 곡 찾아줘', "코러스"),
            ('노랫말에 "하이라이트"가 나온 곡', "하이라이트"),
            ("가사에 코러스가 나오는 곡 찾아줘", "코러스"),
        ):
            self.catalog.ask(question, self.local)
            self.assertEqual(self.catalog.exact_lyrics.call_args.args[2], (expected,))
        self.catalog.ask("히어로 코러스 드럼 어려운 부분", self.local)
        self.assertEqual(difficulty.call_args.args[2:4], ([self.hero], ["drums"]))
        resolve.assert_not_called()

    @patch("song_catalog.find_difficulty")
    @patch("score_solos.find_score_solo")
    def test_parallel_whole_part_peak_cannot_replace_solo_difficulty(self, solo, whole_part):
        self.raon.generate.return_value = "SOLO_DIFFICULTY"
        song = self.catalog.list_songs()[1]
        clip = {"score_id": "edition", "spans": [{"start": {"bar": 124, "q": 0, "part_id": "D"}}]}
        source = {"id": song["id"], "title": song["title"], "label": "[1] 드럼 솔로 후보 · 125마디", "clip": clip}
        difficulty = {"assessment": "같은 곡에서 드럼을 연주하는 다른 마디의 중앙값보다 1.5배 촘촘해요."}
        solo.return_value = {"mode": "score_section", "insufficient": False, "song_scores": [song],
                             "sources": [source], "answer": "솔로 후보는 125마디예요. [1]",
                             "evidence": [{"citation": "[1]", "data": {"basis": "accompanied_candidate",
                                                                        "difficulty": difficulty}}]}

        def select(messages, offered, *, required):
            if messages[-1]["role"] != "tool":
                tools = {t["function"]["name"]: t["function"]["parameters"] for t in offered}
                self.assertIn("focus", tools["search_score_solo"]["required"])
                peak = tool_call("peak", "search_score_difficulty", part="drums", order="hard")
                scoped = tool_call("solo", "search_score_solo", part="drums", focus="difficulty",
                                   plan=["search_score_solo", "search_score_difficulty"])
                return {"tool_calls": peak["tool_calls"] + scoped["tool_calls"]}
            self.assertFalse(offered)
            result = json.loads(messages[-1]["content"])
            self.assertFalse(result.get("pending"))
            self.assertEqual(result["sources"][0]["facts"]["difficulty"], difficulty)
            return {"content": "125마디 솔로 후보는 타격 시점이 1.5배 촘촘해 연타를 유지하기 까다로워요. [1]"}

        self.raon.select_song_tools.side_effect = select
        result = SongAgent(self.catalog, self.raon).run("항해 드럼 솔로 난이도")
        whole_part.assert_not_called()
        self.assertEqual(solo.call_args.kwargs["focus"], "difficulty")
        self.assertEqual(result["answer_origin"], "generated")
        self.assertEqual(result["sources"], [source])
        self.assertEqual(result["used_tools"], ["search_score_solo"])
        self.assertEqual(result["steps"][0]["query"]["focus"], "difficulty")

    @patch("score_solos.find_score_solo")
    def test_solo_mcp_focus_validation_and_location_default(self, solo):
        solo.return_value = {"mode": "score_section", "insufficient": True, "sources": [],
                             "answer": "솔로 위치를 확인할 수 없어요.", "song_scores": []}
        tools = SongAgent(self.catalog, self.raon).tools
        args = {"song": "hero", "part": "guitar"}
        invalid = tools.call("search_score_solo", {**args, "focus": "speed"}, origin="mcp")
        self.assertEqual(invalid["error"]["code"], "invalid_input")
        solo.assert_not_called()
        self.assertTrue(tools.call("search_score_solo", args, origin="mcp")["ok"])
        self.assertEqual(solo.call_args.kwargs["focus"], "location")
        self.assertTrue(tools.call("search_score_solo", {**args, "focus": "difficulty"}, origin="mcp")["ok"])
        self.assertEqual(solo.call_args.kwargs["focus"], "difficulty")

    @patch("score_solos.find_score_solo")
    def test_solo_examples_keep_their_original_measure_and_timing(self, solo):
        self.raon.generate.return_value = "SOLO_DIFFICULTY"
        examples = ["**25마디** 108ms 간격", "**29마디** 81ms 간격으로 탐 이동"]
        facts = {"basis": "accompanied_candidate", "assessment": "솔로 후보가 다른 마디보다 1.5배 촘촘해요."}
        solo.return_value = {
            "mode": "score_section", "insufficient": False, "song_scores": [self.hero],
            "sources": [{"id": "hero", "title": "히어로", "label": "[1] 솔로 후보 · 25·29마디"}],
            "answer": facts["assessment"] + "\n" + "\n".join(examples) + " [1]",
            "evidence": [{"citation": "[1]", "agent_facts": facts, "examples": examples}],
        }

        self.raon.select_song_tools.return_value = tool_call(
            "solo", "search_score_solo", song="hero", part="drums", focus="difficulty")
        result = SongAgent(self.catalog, self.raon).run("히어로 드럼 솔로 얼마나 어려워?")
        self.raon.select_song_tools.assert_called_once()
        self.assertEqual(result["answer_origin"], "evidence")
        self.assertEqual(result["answer"], solo.return_value["answer"])
        # If another task requires synthesis, examples stay bound to their citation.
        book = EvidenceBook()
        context = json.dumps(book.add("R1", "search_score_solo", solo.return_value), ensure_ascii=False)
        self.assertIn("1.5배", context)
        self.assertNotIn("81ms", context)
        result = book.finish({"answer": facts["assessment"] + "\n\n[1]"})
        self.assertEqual(result["answer"], facts["assessment"] + " [1]\n\n- " + "\n- ".join(examples))

    @patch("score_solos.find_score_solo")
    def test_solo_follow_up_keeps_clip_and_uncertainty_when_model_claims_certainty(self, solo):
        self.raon.generate.return_value = "SOLO_DIFFICULTY"
        clip = {"score_id": "edition", "spans": [{"start": {"bar": 24, "q": 0, "part_id": "dr"}}]}
        source = {"id": "hero", "title": "히어로", "label": "[1] 솔로 후보 · 25마디", "clip": clip}
        assessment = "25마디 솔로 후보는 다른 연주 마디보다 타점이 촘촘해요."
        solo.return_value = {"mode": "score_section", "insufficient": False, "song_scores": [self.hero],
                             "sources": [source], "answer": assessment + " [1]",
                             "evidence": [{"citation": "[1]", "data": {"basis": "isolated_candidate",
                                                                        "difficulty": {"assessment": assessment}}}]}
        self.raon.select_song_tools.side_effect = [
            tool_call("broad", "search_score_difficulty", song="hero", part="drums", order="hard"),
            {"content": "25마디가 솔로 시작점이 확실해요. [1]"}]
        self.raon.revise_song_answer.return_value = None
        history = [{"question": "히어로 드럼 솔로", "answer": "999마디 [1]", "songs": ["hero"]}]
        result = SongAgent(self.catalog, self.raon).run("그럼 난이도는 어때?", history=history)
        self.assertEqual(result["used_tools"], ["search_score_solo"])
        self.assertEqual(solo.call_args.kwargs["focus"], "difficulty")
        self.assertEqual(result["answer_origin"], "evidence")
        self.assertIn("솔로 후보", result["steps"][0]["revision"])
        self.assertEqual(result["answer"], assessment + " [1]")
        self.assertEqual(result["sources"][0]["clip"], clip)
        self.assertEqual(solo.call_args.args[1]["id"], "hero")


if __name__ == "__main__":
    unittest.main()
