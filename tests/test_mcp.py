"""Offline tests: deterministic tools, audit logs, seed refresh and real stdio."""
import copy
import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import config
from db import mongo, seed
from mcp_server import server
from services import llm_client, post_service, tool_service

ROOT = Path(__file__).resolve().parents[1]


def completion(content):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.logs = MagicMock()
        self.log_patch = patch.object(tool_service, "get_tool_logs_collection", return_value=self.logs)
        self.log_patch.start()
        self.addCleanup(self.log_patch.stop)

    def test_search_valid_and_date_bounds(self):
        with patch.object(post_service, "list_posts", return_value={"posts": [{"id": "post_001"}], "total": 4}) as search:
            result = tool_service.execute_tool("search_posts", {
                "query": " 스레드 ", "tag": " OS ", "date_from": "2026-12-01", "date_to": "2026-12-10", "limit": 2,
            })
            self.assertEqual(result, {"ok": True, "posts": [{"id": "post_001"}], "total": 4})
            search.assert_called_once_with(q="스레드", tag="OS", created_from="2026-12-01T00:00:00", created_before="2026-12-11T00:00:00", limit=2)
        log = self.logs.insert_one.call_args.args[0]
        self.assertTrue(log["ok"])
        self.assertIsNone(log["error"])
        self.assertEqual(log["tool_name"], "search_posts")
        self.assertGreaterEqual(log["duration_ms"], 0)
        datetime.fromisoformat(log["called_at"])

    def test_days_and_explicit_dates_intersect(self):
        now = datetime(2026, 12, 12, 12)
        with patch.object(tool_service, "datetime", wraps=datetime) as clock, patch.object(post_service, "list_posts", return_value={"posts": [], "total": 0}) as search:
            clock.now.return_value = now
            self.assertTrue(tool_service.search_posts(days=7, date_from="2026-12-01")["ok"])
            self.assertEqual(search.call_args.kwargs["created_from"], "2026-12-05T12:00:00")
            self.assertTrue(tool_service.search_posts(days=7, date_from="2026-12-10")["ok"])
            self.assertEqual(search.call_args.kwargs["created_from"], "2026-12-10T00:00:00")

    def test_invalid_search_arguments_each_logged(self):
        invalid = [
            {"query": None}, {"tag": 1}, {"days": True}, {"days": 0}, {"days": -1}, {"days": 1.5},
            {"days": 10**50}, {"limit": True}, {"limit": 0}, {"limit": 31}, {"limit": 1.2},
            {"date_from": "2026-2-03"}, {"date_from": "2026-02-30"}, {"date_to": 1},
            {"date_to": ""}, {"date_from": "2026-12-12", "date_to": "2026-12-01"}, {"unexpected": 1},
        ]
        with patch.object(post_service, "list_posts") as search:
            for arguments in invalid:
                with self.subTest(arguments=arguments):
                    result = tool_service.execute_tool("search_posts", arguments)
                    self.assertFalse(result["ok"])
                    self.assertTrue(result["error"])
                    self.assertFalse(self.logs.insert_one.call_args.args[0]["ok"])
                    self.assertEqual(self.logs.insert_one.call_args.args[0]["arguments"], arguments)
            search.assert_not_called()
        self.assertEqual(self.logs.insert_one.call_count, len(invalid))

    def test_get_post_valid_missing_and_invalid(self):
        post = {"id": "post_001", "comments": [{"body": "댓글"}]}
        with patch.object(post_service, "get_post", return_value=post) as get:
            self.assertEqual(tool_service.execute_tool("get_post", {"post_id": " post_001 "}), {"ok": True, "post": post})
            get.assert_called_once_with("post_001")
        with patch.object(post_service, "get_post", side_effect=post_service.PostNotFoundError("게시글을 찾을 수 없습니다.")):
            self.assertEqual(tool_service.execute_tool("get_post", {"post_id": "missing"}), {"ok": False, "error": "게시글을 찾을 수 없습니다."})
        for arguments in [{}, {"post_id": " "}, {"post_id": 1}, {"post_id": "post_001", "extra": 1}]:
            self.assertFalse(tool_service.execute_tool("get_post", arguments)["ok"])

    def test_suggest_tags_uses_existing_tags_and_normalizes_fenced_json(self):
        content = '```json\n{"suggested_tags": [" OS ", "OS", "", "스레드"], "improved_title": " 개선 제목 "}\n```'
        with patch.object(config, "RAON_API_KEY", "test-only"), patch.object(post_service, "get_existing_tags", return_value=["OS", "Pintos"]), patch.object(llm_client, "chat_completion", return_value=completion(content)) as chat:
            result = tool_service.execute_tool("suggest_tags", {"title": "제목", "body": "본문"})
        self.assertEqual(result, {"ok": True, "suggested_tags": ["OS", "스레드"], "improved_title": "개선 제목"})
        self.assertEqual(json.loads(chat.call_args.args[0][1]["content"])["existing_tags"], ["OS", "Pintos"])

    def test_suggest_tags_caps_at_five(self):
        content = json.dumps({"suggested_tags": list("abcdef"), "improved_title": "제목"})
        with patch.object(config, "RAON_API_KEY", "test-only"), patch.object(post_service, "get_existing_tags", return_value=[]), patch.object(llm_client, "chat_completion", return_value=completion(content)):
            self.assertEqual(len(tool_service.suggest_tags("제목", "본문")["suggested_tags"]), 5)

    def test_suggest_tags_invalid_inputs_missing_key_llm_and_parse_failures(self):
        for arguments in [{}, {"title": "", "body": "본문"}, {"title": "제목", "body": " "}, {"title": 1, "body": "본문"}]:
            self.assertFalse(tool_service.execute_tool("suggest_tags", arguments)["ok"])
        with patch.object(config, "RAON_API_KEY", ""):
            result = tool_service.execute_tool("suggest_tags", {"title": "제목", "body": "본문"})
            self.assertEqual(result["error"], "RAON_API_KEY가 설정되지 않았습니다.")
        contents = ["not json", "[]", "{}", '{"suggested_tags": [1,2]}', '{"suggested_tags": ["a", "a"], "improved_title":"제목"}', '{"suggested_tags": ["a", "b"], "improved_title": " "}', None]
        with patch.object(config, "RAON_API_KEY", "test-only"), patch.object(post_service, "get_existing_tags", return_value=[]):
            for content in contents:
                with self.subTest(content=content), patch.object(llm_client, "chat_completion", return_value=completion(content)):
                    self.assertFalse(tool_service.execute_tool("suggest_tags", {"title": "제목", "body": "본문"})["ok"])
            with patch.object(llm_client, "chat_completion", side_effect=RuntimeError("secret-details")):
                result = tool_service.execute_tool("suggest_tags", {"title": "제목", "body": "본문"})
                self.assertFalse(result["ok"])
                self.assertNotIn("secret-details", result["error"])

    def test_unknown_tools_and_non_object_arguments_are_logged(self):
        for name, arguments in [("unknown", {}), (None, {}), ([], {}), ("search_posts", None), ("get_post", [])]:
            result = tool_service.execute_tool(name, arguments)
            self.assertFalse(result["ok"])
        self.assertEqual(self.logs.insert_one.call_count, 5)

    def test_execution_and_logging_failures_are_structured(self):
        with patch.object(post_service, "list_posts", side_effect=RuntimeError("secret-details")):
            result = tool_service.execute_tool("search_posts", {})
            self.assertFalse(result["ok"])
            self.assertFalse(self.logs.insert_one.call_args.args[0]["ok"])
        self.logs.insert_one.side_effect = RuntimeError("log DB offline")
        with patch.object(post_service, "get_post", return_value={"id": "post_001"}), self.assertLogs(tool_service.logger, level="WARNING"):
            self.assertTrue(tool_service.execute_tool("get_post", {"post_id": "post_001"})["ok"])

    def test_log_collection_indexes(self):
        mongo.get_tool_logs_collection.cache_clear()
        try:
            with patch.object(mongo, "_get_client", return_value=MagicMock()):
                collection = mongo.get_tool_logs_collection()
            collection.create_index.assert_any_call("called_at")
            collection.create_index.assert_any_call("tool_name")
        finally:
            mongo.get_tool_logs_collection.cache_clear()


class SeedAndSearchTests(unittest.TestCase):
    def test_dates_split_and_comments_are_in_past(self):
        before = datetime.now()
        posts = seed.build_seed_posts()
        now = datetime.now()
        self.assertEqual(len(posts), 32)
        ages = [(now - datetime.fromisoformat(post["created_at"])).total_seconds() / 86400 for post in posts]
        self.assertEqual(sum(0 <= age <= 7 for age in ages), 16)
        self.assertEqual(sum(8 <= age <= 14 for age in ages), 16)
        for post in posts:
            created = datetime.fromisoformat(post["created_at"])
            self.assertLess(created, before)
            for comment in post["comments"]:
                self.assertLess(created, datetime.fromisoformat(comment["created_at"]))
                self.assertLessEqual(datetime.fromisoformat(comment["created_at"]), now)

    def test_refresh_flag_preserves_user_posts_and_all_comments(self):
        original = seed.build_seed_posts()
        docs = {post["id"]: copy.deepcopy(post) for post in original}
        for post in docs.values():
            post["created_at"] = "2020-01-01T00:00:00"
            post["comments"].append({"author": "user", "body": "보존할 댓글", "created_at": "2020-01-02T00:00:00"})
        docs["post_033"] = {"id": "post_033", "title": "사용자 글", "created_at": "2020-01-01T00:00:00", "comments": [{"body": "댓글"}]}
        before = copy.deepcopy(docs)
        collection = MagicMock()
        def update_one(query, update):
            self.assertEqual(set(update), {"$set"})
            self.assertEqual(set(update["$set"]), {"created_at"})
            doc = docs.get(query["id"])
            if doc:
                doc.update(update["$set"])
            return SimpleNamespace(modified_count=int(doc is not None))
        collection.update_one.side_effect = update_one
        with patch.object(post_service, "get_posts_collection", return_value=collection), patch.object(seed, "seed_posts") as insert, redirect_stdout(io.StringIO()):
            seed.main(["--refresh-dates"])
            insert.assert_not_called()
        self.assertEqual(collection.update_one.call_count, 32)
        self.assertEqual(docs["post_033"], before["post_033"])
        for post_id in list(docs)[:32]:
            self.assertNotEqual(docs[post_id]["created_at"], before[post_id]["created_at"])
            self.assertEqual({k: v for k, v in docs[post_id].items() if k != "created_at"}, {k: v for k, v in before[post_id].items() if k != "created_at"})

    def test_default_seed_cli_is_still_idempotent(self):
        docs = {}
        collection = MagicMock()
        def upsert(query, update, upsert):
            self.assertTrue(upsert)
            new = query["id"] not in docs
            if new:
                docs[query["id"]] = copy.deepcopy(update["$setOnInsert"])
            return SimpleNamespace(upserted_id=query["id"] if new else None)
        collection.update_one.side_effect = upsert
        collection.count_documents.side_effect = lambda query: len(docs)
        with patch.object(post_service, "get_posts_collection", return_value=collection), redirect_stdout(io.StringIO()):
            seed.main([])
            before = copy.deepcopy(docs)
            seed.main([])
        self.assertEqual(len(docs), 32)
        self.assertEqual(docs, before)

    def test_search_service_sorts_limits_and_counts_full_match(self):
        collection = MagicMock()
        collection.find.return_value.sort.return_value.limit.return_value = [{"id": "post_001", "_id": "hidden"}]
        collection.count_documents.return_value = 5
        collection.distinct.return_value = ["OS"]
        with patch.object(post_service, "get_posts_collection", return_value=collection):
            result = post_service.list_posts("[", "OS", created_from="2026-12-01T00:00:00", created_before="2026-12-11T00:00:00", limit=1)
        query = collection.find.call_args.args[0]
        self.assertEqual(query["created_at"], {"$gte": "2026-12-01T00:00:00", "$lt": "2026-12-11T00:00:00"})
        self.assertEqual(query["$or"][0]["title"]["$regex"], r"\[")
        self.assertEqual(query["tags"], "OS")
        self.assertEqual(result["total"], 5)
        self.assertNotIn("_id", result["posts"][0])
        collection.find.return_value.sort.assert_called_once_with([("created_at", -1), ("id", -1)])


class McpTests(unittest.TestCase):
    def request(self, method, params=None, request_id=1):
        return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}

    def test_initialize_ping_list_and_notifications(self):
        result = server.handle_request(self.request("initialize", {"protocolVersion": "2024-11-05"}))
        self.assertEqual(result["result"]["protocolVersion"], "2024-11-05")
        self.assertIn("tools", result["result"]["capabilities"])
        self.assertEqual(server.handle_request(self.request("ping"))["result"], {})
        self.assertIsNone(server.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        tools = server.handle_request(self.request("tools/list"))["result"]["tools"]
        self.assertEqual({tool["name"] for tool in tools}, {"search_posts", "get_post", "suggest_tags"})
        self.assertTrue(all("inputSchema" in tool for tool in tools))

    def test_calls_use_actual_dispatch_and_iserror(self):
        with patch.object(tool_service, "get_tool_logs_collection", return_value=MagicMock()), patch.object(post_service, "get_post", return_value={"id": "post_001", "title": "한글 제목"}):
            result = server.handle_request(self.request("tools/call", {"name": "get_post", "arguments": {"post_id": "post_001"}}))["result"]
            self.assertFalse(result["isError"])
            self.assertIn("한글 제목", result["content"][0]["text"])
            self.assertTrue(json.loads(result["content"][0]["text"])["ok"])
            error = server.handle_request(self.request("tools/call", {"name": "get_post", "arguments": {}}))["result"]
            self.assertTrue(error["isError"])

    def test_protocol_errors(self):
        for request in [None, [], {}, {"jsonrpc": "2.0", "id": True, "method": "ping"}]:
            self.assertEqual(server.handle_request(request)["error"]["code"], -32600)
        self.assertEqual(server.handle_request(self.request("unknown"))["error"]["code"], -32601)
        self.assertEqual(server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "ping", "params": []})["error"]["code"], -32602)

    def run_stdio(self, command, requests):
        environment = os.environ.copy()
        environment["PYTHONIOENCODING"] = "utf-8"
        result = subprocess.run(command, input="\n".join(json.dumps(req, ensure_ascii=False) for req in requests) + "\n", capture_output=True, text=True, encoding="utf-8", cwd=ROOT, env=environment, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return [json.loads(line) for line in result.stdout.splitlines()]

    def test_real_direct_stdio_script(self):
        responses = self.run_stdio([sys.executable, "mcp_server/server.py"], [
            self.request("initialize"), {"jsonrpc": "2.0", "method": "notifications/initialized"},
            self.request("tools/list", request_id=2), self.request("ping", request_id=3),
        ])
        self.assertEqual([response["id"] for response in responses], [1, 2, 3])
        self.assertEqual(len(responses[1]["result"]["tools"]), 3)

    def test_real_stdio_tools_call_with_offline_dependencies(self):
        # Run the actual stdio entry point in a subprocess; replace only DB/LLM
        # dependencies, preserving server parsing, dispatch, validation and logs.
        bootstrap = (
            "import runpy; from unittest.mock import MagicMock; "
            "from services import tool_service, post_service; "
            "tool_service.get_tool_logs_collection = lambda: MagicMock(); "
            "post_service.get_post = lambda post_id: (print('tool diagnostic'), {'id': post_id, 'title': '한글 제목'})[1]; "
            "runpy.run_path('mcp_server/server.py', run_name='__main__')"
        )
        responses = self.run_stdio([sys.executable, "-c", bootstrap], [
            self.request("initialize"), self.request("tools/list", request_id=2),
            self.request("tools/call", {"name": "get_post", "arguments": {"post_id": "post_001"}}, 3),
            self.request("tools/call", {"name": "search_posts", "arguments": {"days": True}}, 4),
        ])
        self.assertFalse(responses[2]["result"]["isError"])
        self.assertTrue(responses[3]["result"]["isError"])
        self.assertEqual(json.loads(responses[2]["result"]["content"][0]["text"])["post"]["title"], "한글 제목")

    def test_stdio_recovers_from_parse_error(self):
        result = subprocess.run(
            [sys.executable, "mcp_server/server.py"],
            input='broken json\n{"jsonrpc":"2.0","id":2,"method":"ping"}\n',
            capture_output=True, text=True, encoding="utf-8", cwd=ROOT, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        responses = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(responses[0]["error"]["code"], -32700)
        self.assertEqual(responses[1]["result"], {})

    def test_agent_api_validates_summary_post_id(self):
        from app import create_app
        from services import agent_service

        with patch.object(agent_service, "get_agent_logs_collection", return_value=MagicMock()):
            response = create_app().test_client().post("/api/agent/run", json={"action": "summarize_thread"})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
