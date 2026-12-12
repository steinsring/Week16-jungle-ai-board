"""Newline-delimited JSON-RPC 2.0 over stdio; no MCP SDK dependency."""
import json
import logging
import sys
from contextlib import redirect_stdout
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

logger = logging.getLogger(__name__)
PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")


def _error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def handle_request(req):
    """Return a JSON-RPC response, or None for a valid notification."""
    if not isinstance(req, dict):
        return _error(None, -32600, "Invalid Request")
    request_id = req.get("id")
    if (req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str)
            or ("id" in req and (isinstance(request_id, bool) or not isinstance(request_id, (str, int, type(None)))))):
        return _error(None, -32600, "Invalid Request")
    # Notifications, including notifications/initialized, have no response.
    if "id" not in req:
        return None
    params = req.get("params", {})
    if not isinstance(params, dict):
        return _error(request_id, -32602, "Invalid params")
    method = req["method"]
    try:
        if method == "initialize":
            requested = params.get("protocolVersion")
            result = {
                "protocolVersion": requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[-1],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "jungle-ai-board", "version": "0.3.0"},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            from services.tool_service import TOOL_DEFINITIONS

            result = {"tools": [{
                "name": definition["function"]["name"],
                "description": definition["function"]["description"],
                "inputSchema": definition["function"]["parameters"],
            } for definition in TOOL_DEFINITIONS]}
        elif method == "tools/call":
            from services.tool_service import execute_tool

            output = execute_tool(params.get("name"), params.get("arguments", {}))
            result = {"content": [{"type": "text", "text": json.dumps(output, ensure_ascii=False)}],
                      "isError": not output.get("ok", False)}
        else:
            return _error(request_id, -32601, "Method not found")
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
    except Exception as error:
        logger.warning("MCP request failed (%s).", type(error).__name__)
        return _error(request_id, -32603, "Internal error")


def main():
    # UTF-8 streams are required for Korean even on Windows with legacy locales.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, force=True)
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except (ValueError, TypeError):
            response = _error(None, -32700, "Parse error")
        else:
            # Keep accidental prints from tool dependencies off the protocol
            # stream as well as routing Python logging explicitly to stderr.
            with redirect_stdout(sys.stderr):
                response = handle_request(req)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
