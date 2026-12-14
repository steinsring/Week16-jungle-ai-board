from src import create_app
from src.mcp_stdio import dispatch


def request(method, **params):
    return dispatch({"jsonrpc": "2.0", "method": method, "params": params, "id": 1})


def test_discovery_and_protocol_errors():
    assert "tools" in request("initialize")["result"]["capabilities"]
    assert dispatch({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert len(request("tools/list")["result"]["tools"]) == 6
    assert request("tools/call", name="rag_search")["error"]["code"] == -32602
    assert (
        request("tools/call", name="get_post", arguments=1)["error"]["code"] == -32602
    )
    assert request("other")["error"]["code"] == -32601


def test_call_success_and_execution_error():
    app = create_app({"DATABASE": ":memory:", "TESTING": True, "OFFLINE": True})
    with app.app_context():
        assert request("tools/call", name="search_posts")["result"][
            "structuredContent"
        ] == {"items": []}
        result = request("tools/call", name="get_post", arguments={"post_id": 1})[
            "result"
        ]
        assert result["isError"] and "POST_NOT_FOUND" in result["content"][0]["text"]
