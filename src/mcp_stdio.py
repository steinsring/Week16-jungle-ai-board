"""Line-delimited JSON-RPC transport for registered public tools."""

import json
import sys

from dotenv import load_dotenv

from src import create_app
from src.tool_plugins import get_registry
from src.tools import handle_tool_call


def dispatch(request):
    response = {
        "jsonrpc": "2.0",
        "id": request.get("id") if isinstance(request, dict) else None,
    }

    def error(code, message):
        return dict(response, error={"code": code, "message": message})

    if (
        not isinstance(request, dict)
        or request.get("jsonrpc") != "2.0"
        or not isinstance(request.get("method"), str)
    ):
        return error(-32600, "Invalid request")
    if "id" not in request:
        return None
    method = request["method"]
    params = request.get("params", {})
    if not isinstance(params, dict):
        return error(-32602, "Invalid params")
    if method == "initialize":
        result = {
            "protocolVersion": "2025-06-18",
            "serverInfo": {"name": "whyblunder", "version": "0.1.0"},
            "capabilities": {"tools": {}},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": get_registry().public_schemas()}
    elif method == "tools/call":
        name = params.get("name")
        args = params.get("arguments", {})
        if (
            not isinstance(name, str)
            or not get_registry().is_public(name)
            or not isinstance(args, dict)
        ):
            return error(-32602, "Unknown tool or invalid arguments")
        result = handle_tool_call(name, args)
    else:
        return error(-32601, "Method not found")
    return dict(response, result=result)


def main():
    load_dotenv()
    app = create_app()
    for line in sys.stdin:
        try:
            request = json.loads(line)
        except ValueError:
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
        else:
            with app.app_context():
                response = dispatch(request)
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
