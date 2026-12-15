import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from board import Board
from database import Database
from song_catalog import SongCatalog
from song_embeddings import DIMENSIONS


class SongBoardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(tmp.cleanup)
        self.db = Database(Path(tmp.name) / "test.sqlite3")
        self.catalog = SongCatalog(self.db)
        self.board = Board(self.db)
        self.catalog.embeddings = Mock()

        def encode(texts, query=False):
            result = np.zeros((len(texts), DIMENSIONS), dtype="<f4")
            for i, text in enumerate(texts):
                result[i, int("실험" in text)] = 1
            return result

        self.catalog.embeddings.embed.side_effect = encode
        install = patch("song_catalog.install_model")
        install.start()
        self.addCleanup(install.stop)
        self.song = {"id": "s", "title": "곡", "artist": "나무", "summary": "한줄 소개",
                     "description": "## 첫 장\n\n작곡 배경.\n\n## 드럼\n\n간주 연주.\n\n"
                                    "[영상](https://example.org/watch) · [악보](https://example.org/score)\n"
                                    "## Lyrics\n\n### 한글 발음\n\n제외할 부록",
                     "lyrics": [{"text": "첫 소절\n\n둘째 소절", "language": "ko"}],
                     "modified_at": "2026-12-10T09:30:00Z", "source_path": "/songs/s"}
        self.assertEqual(self.catalog.import_songs([self.song]), (1, 4))
        self.post_id = self.catalog.get_song("s")["post_id"]

    def test_artist_aliases_in_catalog_chat_and_board(self):
        from tools import BoardTools

        self.catalog.import_songs([{**self.song, "id": "day", "artist": "DAY6", "title": "예뻤어"}])
        tools = BoardTools(self.board, Mock(), Mock(), self.db)
        for alias in ("데식", "데이 식스", "ＤＡＹ６"):
            with self.subTest(alias=alias):
                self.assertEqual(self.catalog.mentioned_artists(alias + "의 곡 추천"), ["DAY6"])
                self.assertEqual(self.catalog.list_songs(alias), self.catalog.list_songs("DAY6"))
                self.assertEqual([s["id"] for s in self.catalog.list_songs(alias + " 예뻤어")], ["day"])
                result = self.catalog.run_tool("", Mock(), "resolve_songs", {"name": alias})
                self.assertEqual([s["id"] for s in result["song_scores"]], ["day"])
        self.assertEqual(self.board.list_posts("데식"), self.board.list_posts("DAY6"))
        self.assertEqual(tools.search_posts(keyword="데이식스")["total"], 1)
        self.assertEqual(tools.search_posts(tag="데식")["total"], 1)

    def test_song_alias_with_artist_honorific_does_not_select_every_track(self):
        song = {**self.song, "id": "blue", "title": "Blueming", "artist": "아이유",
                "aliases": ["블루밍", "이지금"]}
        self.catalog.import_songs([song])
        for q in ("이지금씨 블루밍", "이지금 씨의 블루밍", "이지금님 블루밍"):
            self.assertEqual(self.catalog.mentioned_artists(q), ["아이유"])
            self.assertEqual([r["id"] for r in self.catalog.mentioned_songs(q)], ["blue"])
        self.assertFalse(self.catalog.mentioned_songs("이지금 노래 추천"))
        self.assertEqual(self.catalog.scoped_songs("블루밍", "이지금씨"), self.catalog.list_songs("Blueming"))
        self.assertEqual(self.catalog.import_songs([{**song, "aliases": []}]), (0, 0))
        self.assertFalse(self.catalog.mentioned_songs("블루밍"))

    def test_lookup_and_read_use_the_same_alias_resolved_thread(self):
        from agent import Agent
        from chat import chat_turn
        from rag import Rag
        from tools import BoardTools

        self.catalog.import_songs([{**self.song, "id": "blue", "title": "Blueming",
                                    "artist": "아이유", "aliases": ["블루밍"]}])
        post_id = self.catalog.get_song("blue")["post_id"]
        models = Mock(mode="raon")
        music = SimpleNamespace(catalog=self.catalog, models=models)
        rag = Rag(self.board, self.db, models)
        agent = Agent(BoardTools(self.board, rag, models, self.db), self.db)
        models.generate.side_effect = [
            '{"task":"board_qa","operation":"lookup"}',
            '{"task":"board_qa","operation":"read"}',
            "작곡 배경이 있어요. [1]",
            '{"task":"board_qa","operation":"read"}',
            "이 질문에 답할 만큼 관련 게시글의 근거가 충분하지 않아요.",
        ]
        found = chat_turn(agent, music, "이지금님의 블루밍 노래 관련해서 등록된 게시물이 있나?", [], [])
        self.assertEqual(found["used_tools"], ["get_post"])
        self.assertEqual(found["sources"], [{"id": post_id, "title": "Blueming · 아이유"}])
        answer = chat_turn(agent, music, "블루밍 글에선 작곡 배경을 어떻게 설명해?", [], [])
        self.assertEqual(answer["used_tools"], ["rag_ask"])
        self.assertEqual(answer["sources"][0]["id"], post_id)
        self.assertEqual([p["id"] for p in models.generate.call_args.args[1]["posts"]], [post_id])
        missing = chat_turn(agent, music, "블루밍 글에서 공연 일정을 알려줘", [], [])
        self.assertTrue(missing["insufficient"])
        models.embed.assert_not_called()

    def test_music_to_comment_followup_reads_only_selected_thread_replies(self):
        from agent import Agent
        from chat import chat_turn
        from tools import BoardTools

        self.catalog.import_songs([{**self.song, "id": "Drowning", "title": "Drowning", "artist": "WOODZ"}])
        post_id = self.catalog.get_song("Drowning")["post_id"]
        models = Mock(mode="raon")
        music = SimpleNamespace(catalog=self.catalog, models=models)
        rag = Mock()
        agent = Agent(BoardTools(self.board, rag, models, self.db), self.db)
        for ctx in [{"songs": ["Drowning"]},
                    {"songs": ["s", "Drowning"], "listening": {"song": "Drowning"}}]:
            models.generate.side_effect = ['{"task":"summary","operation":"comments"}', "댓글 요약"]
            result = chat_turn(agent, music, "이거 댓글엔 무슨 내용이 있음?",
                               [dict(ctx, question="드라우닝", answer="곡 소개")], [])
            self.assertEqual(result["used_tools"], ["summarize_thread"])
            self.assertEqual(result["sources"][0]["id"], post_id)
            payload = models.generate.call_args.args[1]
            self.assertNotIn("body", payload)
            self.assertTrue(payload["comments"])
            self.assertEqual(payload["count"], len(self.board.get_post(post_id)["comments"]))
        rag.ask.assert_not_called()

    def test_repeated_comment_question_after_empty_reply(self):
        from agent import Agent
        from chat import chat_turn
        from tools import BoardTools

        models = Mock(mode="raon")
        music = SimpleNamespace(catalog=self.catalog, models=models)
        agent = Agent(BoardTools(self.board, Mock(), models, self.db), self.db)
        prompt = "이거 댓글엔 무슨 내용이 있음?"
        track = {"question": "곡 찾아줘", "answer": "곡 소개", "songs": ["s"]}
        miss = {"question": prompt, "answer": "근거가 부족해요.", "songs": []}
        playing = {**miss, "listening": {"song": "s"}}
        for history in ([track, miss], [track, playing], [miss, playing]):
            models.generate.side_effect = ['{"task":"summary","operation":"comments"}', '{}']
            result = chat_turn(agent, music, prompt, history, [])
            self.assertEqual(result["used_tools"], ["summarize_thread"])
            self.assertEqual(result["sources"][0]["id"], self.post_id)
        result = chat_turn(agent, music, prompt, [], [], task="summary")
        self.assertEqual(result["sources"], [])
        self.assertNotIn("search_posts", result["used_tools"])

    def test_followup_after_board_uses_linked_song_instead_of_old_player(self):
        from app import previous_posts
        turn = {"songs": [], "listening": {"song": "unrelated", "bar": 32}}
        posts = previous_posts(self.db, [self.post_id], [turn])
        self.assertEqual(posts[0]["id"], self.post_id)
        self.assertEqual(turn, {"songs": ["s"]})
        other = self.board.create_post("다른 글", "본문", "예시", [])
        turn = {"songs": []}
        previous_posts(self.db, [self.post_id, other["id"]], [turn])
        self.assertEqual(turn["songs"], [])

    def test_short_alias_is_not_a_substring_of_another_artist(self):
        self.catalog.import_songs([{**self.song, "id": "iu", "artist": "아이유"},
                                   {**self.song, "id": "other", "artist": "Premium"}])
        self.assertEqual([s["id"] for s in self.catalog.list_songs("iu")], ["iu"])
        self.assertEqual(self.catalog.mentioned_artists("premium 노래 추천"), ["Premium"])

    def test_known_song_uses_linked_post_without_turning_a_request_into_a_draft(self):
        from agent import Agent
        from chat import chat_turn
        from tools import BoardTools

        self.catalog.import_songs([{**self.song, "id": "second", "title": "항해", "artist": "유다빈밴드"}])
        post_id = self.catalog.get_song("second")["post_id"]
        models = Mock(mode="raon", uses_local_embeddings=True)
        music = SimpleNamespace(catalog=self.catalog, models=models)
        rag = Mock()
        rag.search.return_value = [(0.31, self.board.get_post(self.post_id), "관계없는 검색 결과")]
        agent = Agent(BoardTools(self.board, rag, models, self.db), self.db)
        question = "항해를 새 글로 올려도 될까?"
        for candidate in (question, "항해", ""):
            models.generate.return_value = json.dumps({"task":"duplicate", "body":candidate})
            result = chat_turn(agent, music, question, [], [])
            self.assertEqual(result["used_tools"], ["detect_duplicate", "get_post"])
            self.assertEqual([s["id"] for s in result["sources"]], [post_id])
            self.assertNotIn("draft_body", result)
            self.assertNotIn("recommended_title", result)
            self.assertIn("이미", result["answer"])

        body = "항해 드럼 솔로에서 킥이 밀려요."
        models.generate.side_effect = [json.dumps({"task":"duplicate", "body":body}), None]
        result = chat_turn(agent, music, body + " 새 글로 올려도 될까?", [], [])
        self.assertEqual(result["draft_body"], body)
        self.assertEqual(result["sources"][0]["id"], post_id)
        self.assertEqual(result["recommended_tags"], ["항해", "유다빈밴드", "드럼"])
        self.assertNotIn("새 글", result["recommended_title"])

    def test_materials_are_normal_posts_and_comments_with_stable_ids(self):
        post = self.board.get_post(self.post_id)
        self.assertEqual(post["body"], "한줄 소개\n\n작곡 배경.")
        self.assertEqual([c["body"] for c in post["comments"]], ["간주 연주."])
        self.assertEqual(post["lyrics"], self.song["lyrics"])
        self.assertEqual(self.board.list_posts("둘째 소절")[0]["comment_count"], 1)
        names = [post["author"], *(c["author"] for c in post["comments"])]
        self.assertEqual(len(set(names)), 2)
        self.assertTrue(set(names).isdisjoint({"가사", "곡 해설", "발음 안내"}))
        self.assertEqual(self.catalog.import_songs([self.song]), (0, 0))
        self.assertEqual(self.catalog.sync_posts(), (0, 0))
        self.assertEqual(self.board.get_post(self.post_id), post)
        self.assertEqual(self.board.list_posts("간주")[0]["id"],self.post_id)
        with self.db.connection() as conn:
            self.assertFalse(conn.execute("PRAGMA foreign_key_check").fetchall())
            self.assertEqual(conn.execute("SELECT count(*) FROM song_chunk_refs").fetchone()[0], 4)

    def test_new_comment_is_searchable_but_cannot_impersonate_lyrics_or_change_credits(self):
        self.board.add_comment(self.post_id, "가사", "실험 댓글")
        self.catalog.embeddings.embed.reset_mock()
        self.catalog.refresh_replies()
        self.assertEqual(len(self.catalog.embeddings.embed.call_args.args[0]), 1)
        result = self.catalog.run_tool("실험", SimpleNamespace(mode="test"), "search_song_text",
                                       {"query":"실험", "song":"s", "source":"description"})
        source, = result["sources"]
        self.assertIn("이용자 댓글", source["label"])
        self.assertEqual(source["post_id"], self.post_id)
        self.assertEqual(source["comment_id"], self.board.get_post(self.post_id)["comments"][-1]["id"])
        self.assertNotIn("실험", self.catalog.get_song("s")["description"])
        self.assertEqual(self.catalog.get_song("s")["lyrics"], self.song["lyrics"])
        revised = {**self.song, "description":"새로운 소개.", "lyrics":[]}
        self.catalog.import_songs([revised])
        post = self.board.get_post(self.post_id)
        self.assertEqual(len(post["comments"]),1)
        self.assertEqual(post["comments"][0]["body"],"실험 댓글")
        self.assertEqual(self.catalog.get_song("s")["lyrics"], [])

    def test_thread_is_read_source_and_edits_refresh_vectors(self):
        with self.db.connection() as conn:
            conn.execute("UPDATE songs SET description='오래된 글', lyrics='[]'")
            conn.execute("UPDATE comments SET body='연주 실험' WHERE body='간주 연주.'")
        doc = self.catalog.get_song("s")
        self.assertIn("연주 실험", doc["description"])
        self.assertNotIn("오래된 글", doc["description"])
        self.assertEqual(doc["lyrics"],self.song["lyrics"])
        self.assertEqual(self.catalog.score_songs("실험")["s"]["description"]["text"],"연주 실험")
        with self.db.connection() as conn:
            self.assertFalse(conn.execute("SELECT 1 FROM song_passages WHERE text='간주 연주.'").fetchone())

    def test_import_is_atomic_when_encoder_fails(self):
        self.catalog.embeddings.embed.side_effect = RuntimeError("offline")
        with self.assertRaises(RuntimeError):
            self.catalog.import_songs([{**self.song, "description":"수정된 원문"}])
        self.assertIn("간주 연주.", self.catalog.get_song("s")["description"])
        self.assertEqual(self.catalog.sync_posts(), (0,0))

    def test_lyrics_belong_to_post_in_both_search_paths(self):
        from rag import post_document
        thread, = self.board.all_threads()
        self.assertIn("둘째 소절", post_document(thread)[1])
        with self.db.connection() as conn:
            conn.execute("UPDATE posts SET lyrics=? WHERE id=?",
                         (json.dumps([{"language":"ko", "text":"실험 단어"}]), self.post_id))
        source, = self.catalog.exact_lyrics("실험", self.catalog.list_songs(), ("실험",))["sources"]
        self.assertEqual(source["post_id"], self.post_id)
        self.assertIsNone(source.get("comment_id"))
        scored = self.catalog.score_songs("실험")["s"]["lyrics"]
        self.assertEqual(scored["text"],"실험 단어")
        self.assertEqual(scored["post_id"], self.post_id)
        self.assertIsNone(scored["comment_id"])

    def test_legacy_lyrics_migration_keeps_user_reply_and_its_author(self):
        with self.db.connection() as conn:
            conn.execute("DROP VIEW song_documents")
            conn.execute("DROP TRIGGER thread_lyrics_changed")
            conn.execute("ALTER TABLE posts DROP COLUMN lyrics")
            comment = conn.execute("INSERT INTO comments(post_id,author,body,created_at) VALUES(?,?,?,?)",
                      (self.post_id,"자료","이전 가사","2026-10-01")).lastrowid
            conn.execute("INSERT INTO song_materials VALUES(?,?,?,?)",(comment,"lyrics",0,"ko"))
            conn.execute("UPDATE song_chunk_refs SET comment_id=? WHERE kind='lyrics'", (comment,))
        self.board.add_comment(self.post_id, "자료", "일반 댓글")
        for _ in range(2):
            Database(self.db.path)
            post = self.board.get_post(self.post_id)
            self.assertEqual(post["lyrics"], [{"language":"ko","text":"이전 가사"}])
            self.assertEqual([(c["author"], c["body"]) for c in post["comments"]][-1], ("자료", "일반 댓글"))
            self.assertEqual(len(post["comments"]), 2)
            with self.db.connection() as conn:
                self.assertEqual(conn.execute("SELECT count(*) FROM song_chunk_refs WHERE kind='lyrics' AND comment_id IS NULL").fetchone()[0],2)
