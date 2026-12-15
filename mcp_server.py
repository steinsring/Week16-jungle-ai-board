import json
import sys

from database import connect_database
from services import create_services
from song_catalog import SongCatalog
from song_tools import SongTools


VERSIONS = ("2025-06-18", "2025-11-25")


def respond(message, tools, *other_tools):
    def error(code, text, identifier=None):
        return {"jsonrpc": "2.0", "id": identifier, "error": {"code": code, "message": text}}

    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return error(-32600, "Invalid JSON-RPC request")
    method = message.get("method")
    if not isinstance(method, str):
        return error(-32600, "Invalid JSON-RPC method")
    if "id" not in message:
        return None
    identifier = message["id"]
    if type(identifier) not in (str, int):
        return error(-32600, "Invalid JSON-RPC request ID")
    params = message.get("params", {})
    if not isinstance(params, dict):
        return error(-32602, "Invalid params", identifier)

    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in VERSIONS else VERSIONS[-1]
        result = {
            "protocolVersion": version, "capabilities": {"tools": {}},
            "serverInfo": {"name": "jungle-board", "version": "1.0.0"},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [spec for registry in (tools, *other_tools) for spec in registry.specs.values()]}
    elif method == "tools/call":
        name = params.get("name")
        registry = tools
        if isinstance(name, str):
            registry = next((item for item in (tools, *other_tools) if name in item.specs), tools)
        reply = registry.call(name, params.get("arguments", {}), origin="mcp")
        result = {
            "isError": not reply["ok"],
            "content": [{"type": "text", "text": json.dumps(reply, ensure_ascii=False)}],
        }
        if reply["ok"]:
            result["structuredContent"] = reply["data"]
    else:
        return error(-32601, "Method not found", identifier)
    return {"jsonrpc": "2.0", "id": identifier, "result": result}


def main():
    database = connect_database()
    _, rag, tools, _ = create_services(database)
    song_tools = SongTools(SongCatalog(database), rag.models)
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            response = {
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
        else:
            try:
                response = respond(message, tools, song_tools)
            except Exception as error:
                print(f"MCP request failed ({type(error).__name__})", file=sys.stderr)
                response = {
                    "jsonrpc": "2.0", "id": message.get("id") if isinstance(message, dict) else None,
                    "error": {"code": -32603, "message": "Tool execution failed"},
                }
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
