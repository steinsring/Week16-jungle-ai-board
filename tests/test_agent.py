"""Offline Agent contracts: real loop and HTTP routes, mocked model/DB I/O."""
import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import config
from app import create_app
from db import mongo
from mcp_server import server
from services import agent_service, llm_client, post_service, rag_service, tool_service


def completion(content=None, calls=()):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
        content=content, tool_calls=[SimpleNamespace(
            id=f"call_{index}", function=SimpleNamespace(
                name=name, arguments=json.dumps(arguments, ensure_ascii=False) if not isinstance(arguments, str) else arguments,
            ),
        ) for index, (name, arguments) in enumerate(calls)],
    ))])


def mcp_result(result):
    return {"jsonrpc": "2.0", "id": 1, "result": {
        "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}], "isError": not result["ok"],
    }}


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.logs = MagicMock()
        self.patches = [
            patch.object(config, "RAON_API_KEY", "test-only"),
            patch.object(agent_service, "get_agent_logs_collection", return_value=self.logs),
            patch.object(rag_service, "retrieve_chunks", return_value={"chunks": [], "sources": []}),
            patch.object(server, "handle_request", side_effect=self.dispatch),
        ]
        _, _, self.retrieve, self.mcp = [item.start() for item in self.patches]
        for item in self.patches:
            self.addCleanup(item.stop)
        self.client = create_app().test_client()

    def dispatch(self, request):
        name, arguments = request["params"]["name"], request["params"]["arguments"]
        if name == "get_post":
            result = {"ok": True, "post": {"id": arguments["post_id"], "title": "문맥 교환 질문", "body": "본문", "tags": ["OS"], "comments": [{"author": "학생", "body": "댓글 내용"}]}}
        elif name == "suggest_tags":
            result = {"ok": True, "improved_title": "개선 제목", "suggested_tags": ["OS", "스레드"]}
        else:
            result = {"ok": True, "posts": [], "total": 0}
        return mcp_result(result)

    def test_all_four_request_types_and_fallback_tool(self):
        cases = [
            ("스레드 차이를 설명해줘", "게시판 질문 답변", "rag_search"),
            ("이 질문을 새 글로 올려도 될까?", "중복 글 확인", "rag_search"),
            ("제목과 태그를 추천해줘", "글쓰기 보조", "suggest_tags"),
            ("post_001 댓글 흐름을 요약해줘", "댓글 요약", "get_post"),
        ]
        for prompt, label, tool in cases:
            with self.subTest(label=label), patch.object(llm_client, "chat_completion", side_effect=[completion("성급한 답변"), completion("검증 후 답변")]) as chat:
                result = agent_service.run_agent(prompt=prompt)
                self.assertEqual(result["request_type"], label)
                self.assertIn(tool, result["used_tools"])
                self.assertIsNone(result["draft_review"])
                self.assertEqual(result["answer"], "검증 후 답변")
                self.assertEqual(chat.call_args_list[0].kwargs["tool_choice"], "required")
                self.assertNotIn("tools", chat.call_args_list[-1].kwargs)
                self.assertEqual(chat.call_args_list[-1].kwargs["tool_choice"], "none")

    def test_explicit_actions_override_heuristics(self):
        self.assertEqual(agent_service.classify_request("제목과 태그 추천", "summarize_thread"), "댓글 요약")
        self.assertEqual(agent_service.classify_request("댓글 요약", "check_draft"), "중복 글 확인")

    def test_ambiguous_classification_uses_raon(self):
        with patch.object(llm_client, "chat_completion", return_value=completion("게시판 질문 답변")) as chat:
            self.assertEqual(agent_service.classify_request("도와주세요"), "게시판 질문 답변")
            self.assertNotIn("tools", chat.call_args.kwargs)
        with patch.object(llm_client, "chat_completion", return_value=completion("다섯 번째 유형")):
            with self.assertRaises(llm_client.LLMServiceError):
                agent_service.classify_request("도와주세요")

    def test_tool_loop_dispatches_through_mcp_and_logs_run(self):
        with patch.object(llm_client, "chat_completion", side_effect=[
            completion(calls=[("get_post", {"post_id": "post_001"})]), completion("댓글 요약 [post_001]"),
        ]) as chat:
            result = agent_service.run_agent(action="summarize_thread", post_id="post_001")
        self.assertEqual(result["used_tools"], ["get_post"])
        self.assertEqual(result["request_type"], "댓글 요약")
        request = self.mcp.call_args.args[0]
        self.assertEqual(request["jsonrpc"], "2.0")
        self.assertEqual(request["method"], "tools/call")
        self.assertEqual(request["params"], {"name": "get_post", "arguments": {"post_id": "post_001"}})
        self.assertEqual(chat.call_count, 2)
        log = self.logs.insert_one.call_args.args[0]
        self.assertEqual(log["action"], "summarize_thread")
        self.assertEqual(log["input"]["post_id"], "post_001")
        self.assertEqual(log["steps"], result["steps"])
        self.assertEqual(log["final_answer"], result["answer"])
        self.assertEqual(log["status"], "completed")

    def test_round_cap_then_exactly_one_tool_free_synthesis(self):
        with patch.object(config, "AGENT_MAX_STEPS", 2), patch.object(llm_client, "chat_completion", side_effect=[
            completion(calls=[("rag_search", {"query": "질문1"})]),
            completion(calls=[("rag_search", {"query": "질문2"})]), completion("최종 정리"),
        ]) as chat:
            result = agent_service.run_agent(prompt="차이를 설명해줘")
        self.assertEqual(chat.call_count, 3)
        self.assertEqual([step["round"] for step in result["steps"]], [1, 2])
        self.assertNotIn("tools", chat.call_args_list[-1].kwargs)
        self.assertEqual(chat.call_args_list[-1].kwargs["tool_choice"], "none")

    def test_duplicate_canonical_arguments_block_execution(self):
        with patch.object(llm_client, "chat_completion", side_effect=[
            completion(calls=[("rag_search", {"query": "스레드", "top_k": 4})]),
            completion(calls=[("rag_search", {"top_k": 4, "query": "스레드"})]), completion("답변"),
        ]):
            result = agent_service.run_agent(prompt="스레드 차이 설명")
        self.retrieve.assert_called_once()
        self.assertTrue(result["steps"][1]["blocked_duplicate"])
        self.assertFalse(result["steps"][1]["result"]["ok"])
        self.assertIn("반복 호출을 차단", result["answer"])

    def test_tool_failure_is_sent_to_model_and_reflected_in_answer(self):
        self.mcp.side_effect = lambda request: mcp_result({"ok": False, "error": "게시글을 찾을 수 없습니다."})
        snapshots = []
        responses = iter([completion(calls=[("get_post", {"post_id": "missing"})]), completion("일반 답변")])
        def model(messages, **kwargs):
            snapshots.append(copy.deepcopy(messages))
            return next(responses)
        with patch.object(llm_client, "chat_completion", side_effect=model):
            result = agent_service.run_agent(action="summarize_thread", post_id="missing")
        tool_messages = [message for message in snapshots[1] if message["role"] == "tool"]
        self.assertFalse(json.loads(tool_messages[0]["content"])["ok"])
        self.assertIn("게시글을 찾을 수 없습니다.", result["answer"])
        self.assertEqual(result["status"], "completed")

    def test_check_draft_forces_rag_originals_and_tag_suggestions(self):
        self.retrieve.return_value = {"chunks": [], "sources": [{"id": "post_001", "title": "문맥 교환 질문", "score": .91}]}
        with patch.object(llm_client, "chat_completion", side_effect=[completion("도구 없는 답"), completion("점검 결과")]):
            result = agent_service.run_agent(action="check_draft", title="제목", body="본문", tags="OS, OS")
        self.assertEqual(result["used_tools"], ["rag_search", "get_post", "suggest_tags"])
        self.retrieve.assert_called_once_with("제목\n본문", top_k=4, min_score=.80)
        review = result["draft_review"]
        self.assertEqual(review["duplicate_level"], "높음")
        self.assertEqual(review["recommendation"], "기존 글 댓글 작성 권장")
        self.assertEqual(review["improved_title"], "개선 제목")
        self.assertEqual(review["suggested_tags"], ["OS", "스레드"])
        self.assertEqual(result["related_posts"][0]["score"], .91)
        self.assertTrue(all(step["forced"] for step in result["steps"]))

    def test_check_draft_single_field_and_no_candidates(self):
        for fields in [{"title": "제목만"}, {"body": "본문만"}]:
            with self.subTest(fields=fields), patch.object(llm_client, "chat_completion", side_effect=[completion("먼저 답"), completion("최종 답")]):
                result = agent_service.run_agent(action="check_draft", **fields)
                self.assertEqual(result["used_tools"], ["rag_search", "suggest_tags"])
                self.assertEqual(result["draft_review"]["duplicate_level"], "낮음")
                self.assertEqual(result["related_posts"], [])
                self.assertTrue(self.mcp.call_args.args[0]["params"]["arguments"]["title"])
                self.assertTrue(self.mcp.call_args.args[0]["params"]["arguments"]["body"])

    def test_draft_existing_required_calls_are_not_reexecuted(self):
        self.retrieve.return_value = {"chunks": [], "sources": [{"id": "post_001", "title": "질문", "score": .89}]}
        with patch.object(llm_client, "chat_completion", side_effect=[
            completion(calls=[("rag_search", {"query": "제목\n본문"})]),
            completion(calls=[("get_post", {"post_id": "post_001"})]),
            completion(calls=[("suggest_tags", {"title": "제목", "body": "본문"})]), completion("점검 완료"),
        ]) as chat:
            result = agent_service.run_agent(action="check_draft", title="제목", body="본문")
        self.assertEqual(len(result["steps"]), 3)
        self.assertEqual(chat.call_count, 4)
        self.retrieve.assert_called_once()
        self.assertEqual(result["draft_review"]["duplicate_level"], "보통")

    def test_malformed_and_unknown_model_tools_trigger_fallback(self):
        with patch.object(llm_client, "chat_completion", side_effect=[
            completion(calls=[("get_post", "{broken"), ("unknown", {})]), completion("도구 없이 끝"), completion("최종"),
        ]):
            result = agent_service.run_agent(prompt="스레드 차이 설명")
        self.assertIn("rag_search", result["used_tools"])
        self.assertTrue(result["steps"][-1]["forced"])
        self.assertIn("JSON 객체", result["answer"])

    def test_rag_validation_and_failures_are_structured(self):
        for args in [{"query": " "}, {"query": "질문", "top_k": True}, {"query": "질문", "min_score": True}, {"query": "질문", "min_score": float("nan")}, {"query": "질문", "min_score": 2}]:
            self.assertFalse(agent_service.rag_search(**args)["ok"])
        self.retrieve.side_effect = RuntimeError("secret-details")
        result = agent_service.rag_search("질문")
        self.assertFalse(result["ok"])
        self.assertNotIn("secret-details", result["error"])

    def test_agent_log_failure_preserves_output(self):
        self.logs.insert_one.side_effect = RuntimeError("offline")
        with patch.object(llm_client, "chat_completion", side_effect=[completion("먼저 답"), completion("최종 답")]), self.assertLogs(agent_service.logger, level="WARNING"):
            result = agent_service.run_agent(prompt="스레드 차이 설명")
        self.assertEqual(result["status"], "completed")

    def test_route_invalid_missing_key_and_llm_error_contracts(self):
        invalid = [{}, [], {"action": []}, {"action": "unknown"}, {"prompt": " "}, {"prompt": 1}, {"action": "summarize_thread"}, {"action": "check_draft", "title": " ", "body": " "}, {"action": "check_draft", "title": "제목", "tags": [1]}]
        for payload in invalid:
            with self.subTest(payload=payload):
                response = self.client.post("/api/agent/run", json=payload)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(self.logs.insert_one.call_args.args[0]["status"], "invalid_input")
        response = self.client.post("/api/agent/run", data="broken", content_type="application/json")
        self.assertEqual(response.status_code, 400)
        with patch.object(config, "RAON_API_KEY", ""):
            response = self.client.post("/api/agent/run", json={"prompt": "질문 설명"})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json["error"], "RAON_API_KEY가 설정되지 않았습니다.")
            self.assertEqual(self.logs.insert_one.call_args.args[0]["status"], "missing_api_key")
        with patch.object(llm_client, "chat_completion", side_effect=llm_client.LLMServiceError("AI 응답 실패")):
            response = self.client.post("/api/agent/run", json={"prompt": "질문 설명"})
            self.assertEqual(response.status_code, 502)
            self.assertEqual(self.logs.insert_one.call_args.args[0]["status"], "failed")

    def test_route_success_aliases_and_structured_draft_payload(self):
        for key in ("prompt", "question", "message"):
            with patch.object(llm_client, "chat_completion", side_effect=[completion("먼저 답"), completion("최종 답")]):
                response = self.client.post("/api/agent/run", json={key: "스레드 차이 설명"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json["request_type"], "게시판 질문 답변")
                self.assertIsNone(response.json["draft_review"])
        with patch.object(llm_client, "chat_completion", side_effect=[completion("먼저 답"), completion("최종 답")]):
            response = self.client.post("/api/agent/run", json={"action": "check_draft", "body": "본문만"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json["draft_review"]), {"duplicate_level", "duplicate_reason", "recommendation", "improved_title", "suggested_tags"})
        self.assertTrue(response.json["used_tools"])

    def test_real_mcp_dispatch_runs_validation_and_tool_logs(self):
        # Remove only the transport mock; keep actual JSON-RPC, dispatch and logs.
        self.patches[-1].stop()
        tool_logs = MagicMock()
        with patch.object(tool_service, "get_tool_logs_collection", return_value=tool_logs), patch.object(post_service, "get_post", return_value={"id": "post_001", "title": "본문", "comments": []}), patch.object(llm_client, "chat_completion", side_effect=[
            completion(calls=[("get_post", {"post_id": "post_001"})]), completion("요약"),
        ]), patch.object(server, "handle_request", wraps=server.handle_request) as real_mcp:
            result = agent_service.run_agent(action="summarize_thread", post_id="post_001")
        self.assertTrue(result["steps"][0]["result"]["ok"])
        real_mcp.assert_called_once()
        tool_logs.insert_one.assert_called_once()
        self.assertTrue(tool_logs.insert_one.call_args.args[0]["ok"])

    def test_agent_log_collection_indexes(self):
        mongo.get_agent_logs_collection.cache_clear()
        try:
            with patch.object(mongo, "_get_client", return_value=MagicMock()):
                collection = mongo.get_agent_logs_collection()
            collection.create_index.assert_any_call("created_at")
            collection.create_index.assert_any_call("request_type")
        finally:
            mongo.get_agent_logs_collection.cache_clear()


if __name__ == "__main__":
    unittest.main()
