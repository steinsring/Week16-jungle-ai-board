"""Offline Stage 2 contract tests; no model downloads, DB writes, or API calls."""
import io
import runpy
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

import config
from app import create_app
from db import mongo
from services import embedding_service, llm_client, post_service, rag_service


POST = {
    "id": "post_001", "title": "프로세스와 스레드", "body": "문맥 교환 비용을 비교합니다.",
    "tags": ["OS", "스레드"], "author": "student01", "created_at": "2026-12-11T10:00:00",
    "comments": [{"author": "student02", "body": "주소 공간을 확인하세요.", "created_at": "2026-12-11T10:01:00"}],
}


class RagTests(unittest.TestCase):
    def test_document_sections_and_comments(self):
        document = rag_service.build_post_document(POST)
        self.assertLess(document.index("[제목]"), document.index("[태그]"))
        self.assertLess(document.index("[태그]"), document.index("[본문]"))
        self.assertLess(document.index("[본문]"), document.index("[댓글]"))
        self.assertIn("student02: 주소 공간을 확인하세요.", document)

    def test_chunk_boundaries(self):
        for length in [0, 1, 499, 500, 501, 800, 900, 901, 2000]:
            with self.subTest(length=length):
                text = "".join(chr(0xAC00 + i) for i in range(length))
                chunks = rag_service.chunk_text(text)
                self.assertTrue(all(len(chunk) <= 500 for chunk in chunks))
                self.assertEqual(chunks[0] + "".join(c[100:] for c in chunks[1:]), text)
                for a, b in zip(chunks, chunks[1:]):
                    self.assertEqual(a[-100:], b[:100])
        self.assertEqual(rag_service.chunk_text("abcdef", 3, 0), ["abc", "def"])
        for size, overlap in [(0, 0), (5, 5), (5, -1), (5, 6)]:
            with self.assertRaises(ValueError):
                rag_service.chunk_text("abc", size, overlap)

    def test_e5_prefixes_and_normalization(self):
        model = MagicMock()
        model.encode.side_effect = [np.array([[1., 0.], [0., 1.]]), np.array([[1., 0.]])]
        with patch.object(embedding_service, "get_model", return_value=model):
            self.assertEqual(embedding_service.embed_passages(["문서1", "문서2"]), [[1., 0.], [0., 1.]])
            self.assertEqual(embedding_service.embed_query("질문"), [1., 0.])
        self.assertEqual(model.encode.call_args_list[0].args[0], ["passage: 문서1", "passage: 문서2"])
        self.assertEqual(model.encode.call_args_list[1].args[0], ["query: 질문"])
        for call in model.encode.call_args_list:
            self.assertTrue(call.kwargs["normalize_embeddings"])

    def test_index_replaces_only_target_post(self):
        collection = MagicMock()
        with patch.object(rag_service, "get_post_chunks_collection", return_value=collection), patch.object(
            embedding_service, "embed_passages", return_value=[[1., 0.]]
        ):
            self.assertEqual(rag_service.index_post(POST), 1)
        collection.delete_many.assert_called_once_with({"post_id": "post_001"})
        doc = collection.insert_many.call_args.args[0][0]
        self.assertEqual(doc["chunk_id"], "post_001#0")
        self.assertEqual(doc["embedding"], [1., 0.])
        self.assertEqual(doc["tags"], POST["tags"])
        self.assertEqual(len(doc["updated_at"]), 19)

    def test_failed_embedding_preserves_existing_index(self):
        collection = MagicMock()
        with patch.object(rag_service, "get_post_chunks_collection", return_value=collection), patch.object(
            embedding_service, "embed_passages", side_effect=RuntimeError("offline")
        ):
            with self.assertRaises(RuntimeError):
                rag_service.index_post(POST)
        collection.delete_many.assert_not_called()

    def test_retrieval_ranking_threshold_and_source_deduplication(self):
        docs = [{"chunk_id": f"{pid}#{i}", "post_id": pid, "title": pid, "text": "내용", "embedding": vector}
                for i, (pid, vector) in enumerate([
                    ("post_002", [.8, .6]), ("post_001", [.9, np.sqrt(.19)]),
                    ("post_001", [1., 0.]), ("post_003", [0., 1.]),
                ])]
        collection = MagicMock()
        collection.find.return_value = docs
        with patch.object(rag_service, "get_post_chunks_collection", return_value=collection), patch.object(
            embedding_service, "embed_query", return_value=[1., 0.]
        ):
            result = rag_service.retrieve_chunks("질문", top_k=3, min_score=.8)
            self.assertEqual([c["score"] for c in result["chunks"]], [1., .9, .8])
            self.assertEqual(result["sources"], [{"id": "post_001", "title": "post_001", "score": 1.}, {"id": "post_002", "title": "post_002", "score": .8}])
            self.assertEqual(rag_service.retrieve_chunks("질문", top_k=1)["sources"][0]["id"], "post_001")

    def test_empty_index_avoids_embedding_load(self):
        collection = MagicMock()
        collection.find.return_value = []
        with patch.object(rag_service, "get_post_chunks_collection", return_value=collection), patch.object(embedding_service, "embed_query") as embed:
            self.assertEqual(rag_service.retrieve_chunks("질문"), {"chunks": [], "sources": []})
            embed.assert_not_called()

    def test_insufficient_evidence_never_calls_llm(self):
        with patch.object(config, "RAON_API_KEY", "test-only"), patch.object(rag_service, "retrieve_chunks", return_value={"chunks": [], "sources": []}), patch.object(llm_client, "chat_completion") as chat:
            self.assertEqual(rag_service.ask_rag("질문"), {"answer": rag_service.INSUFFICIENT_ANSWER, "sources": [], "sufficient": False})
            chat.assert_not_called()

    def test_answer_contains_grounded_context(self):
        result = {"chunks": [{"post_id": "post_001", "title": "제목", "text": "근거 본문"}], "sources": [{"id": "post_001", "title": "제목", "score": .9}]}
        completion = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="답변 [post_001]"))])
        with patch.object(config, "RAON_API_KEY", "test-only"), patch.object(rag_service, "retrieve_chunks", return_value=result), patch.object(llm_client, "chat_completion", return_value=completion) as chat:
            answer = rag_service.ask_rag("질문")
            self.assertTrue(answer["sufficient"])
            self.assertEqual(answer["sources"], result["sources"])
            messages = chat.call_args.args[0]
            self.assertIn("제공된 게시글 근거만", messages[0]["content"])
            self.assertIn("[post_001] 제목\n근거 본문", messages[1]["content"])

    def test_llm_tools_pass_through_and_errors_are_sanitized(self):
        client = MagicMock()
        tools = [{"type": "function", "function": {"name": "test"}}]
        with patch.object(config, "RAON_API_KEY", "test-only"), patch.object(llm_client, "get_client", return_value=client):
            llm_client.chat_completion([], tools=tools, tool_choice="auto")
            self.assertEqual(client.chat.completions.create.call_args.kwargs["tools"], tools)
            client.chat.completions.create.side_effect = RuntimeError("secret-upstream-details")
            with self.assertRaises(llm_client.LLMServiceError) as caught:
                llm_client.chat_completion([])
            self.assertNotIn("secret-upstream-details", str(caught.exception))

    def test_missing_key_and_api_contract(self):
        client = create_app().test_client()
        for payload in [{}, {"question": " "}, {"question": None}, {"question": 1}, []]:
            response = client.post("/api/rag/ask", json=payload)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json, {"error": "질문을 입력해 주세요."})
        with patch.object(config, "RAON_API_KEY", ""):
            with self.assertRaises(llm_client.MissingApiKeyError):
                llm_client.get_client.__wrapped__()
            response = client.post("/api/rag/ask", json={"question": "질문"})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json, {"error": "RAON_API_KEY가 설정되지 않았습니다."})
        expected = {"answer": "답변", "sources": [], "sufficient": False}
        with patch.object(rag_service, "ask_rag", return_value=expected) as ask:
            response = client.post("/api/rag/ask", json={"question": " 질문 "})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json, expected)
            ask.assert_called_once_with("질문")
        from services import agent_service
        with patch.object(agent_service, "get_agent_logs_collection", return_value=MagicMock()):
            response = client.post("/api/agent/run", json={"action": "summarize_thread"})
        self.assertEqual(response.status_code, 400)

    def test_autosync_failures_do_not_fail_post_or_comment_writes(self):
        collection = MagicMock()
        collection.find.return_value = []
        collection.find_one_and_update.return_value = POST
        with patch.object(post_service, "get_posts_collection", return_value=collection), patch.object(
            rag_service, "index_post", side_effect=RuntimeError("sensitive-details")
        ) as index, self.assertLogs(post_service.logger, level="WARNING") as logs:
            post = post_service.create_post("제목", "본문")
            comment = post_service.add_comment("post_001", "댓글")
        self.assertEqual(post["id"], "post_001")
        self.assertEqual(comment["post"], POST)
        self.assertEqual(index.call_count, 2)
        self.assertNotIn("sensitive-details", "\n".join(logs.output))

    def test_chunk_indexes(self):
        client = MagicMock()
        mongo.get_post_chunks_collection.cache_clear()
        try:
            with patch.object(mongo, "_get_client", return_value=client):
                collection = mongo.get_post_chunks_collection()
            collection.create_index.assert_any_call("chunk_id", unique=True)
            collection.create_index.assert_any_call("post_id")
        finally:
            mongo.get_post_chunks_collection.cache_clear()

    def test_root_index_script_output(self):
        output = io.StringIO()
        with patch.object(rag_service, "reindex_all_posts", return_value={"posts": 32, "chunks": 64}), redirect_stdout(output):
            runpy.run_path(str(Path(__file__).resolve().parents[1] / "db/index_rag.py"), run_name="__main__")
        self.assertIn("인덱싱 완료: 게시글 32건 / 청크 64개", output.getvalue())


if __name__ == "__main__":
    unittest.main()
