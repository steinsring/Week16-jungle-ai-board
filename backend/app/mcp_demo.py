"""MCP 서버를 stdio로 띄워 tool 요청과 응답을 확인하는 스크립트.

실행: cd backend && uv run python -m app.mcp_demo
외부 MCP 클라이언트(Claude Code 등)가 붙는 방식과 같다: 서버를 하위 프로세스로 띄우고 표준 입출력으로 MCP 메시지를 주고받는다.
detect_duplicate와 suggest_tags는 embedding API를 한 번씩 부른다. summarize_thread와 create_post_draft는 채팅 LLM도 부른다.
"""

import asyncio
import json
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

BACKEND = Path(__file__).resolve().parent.parent
DRAFT = {
    "title": "문맥 교환 비용이 헷갈립니다",
    "body": "프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 아직 헷갈립니다. 이 질문을 게시판에 올려도 될까요?",
}
CALLS = [
    ("search_posts", {"keyword": "문맥 교환", "limit": 3}),
    ("get_post", {"post_id": 23}),
    ("detect_duplicate", {**DRAFT, "limit": 3}),
    ("suggest_tags", DRAFT),
    ("tag_stats", {"since": "2026-12-08", "until": "2026-12-14", "limit": 5}),
    ("search_comments", {"post_ids": [62, 75], "limit": 10}),
    ("summarize_thread", {"post_id": 23}),
    ("create_post_draft", DRAFT),
    ("get_post", {"post_id": 9999}),  # 오류 응답 예시
    ("search_posts", {"limit": 100}),  # 입력 검증 예시
]


def show(value, limit: int = 600) -> str:
    text = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    return text if len(text) <= limit else text[:limit] + "\n  …"


async def main() -> None:
    server = StdioServerParameters(command=sys.executable, args=["-m", "app.mcp_server"], cwd=BACKEND)
    async with Client(server) as client:
        tools = (await client.list_tools()).tools
        print(f"tools/list → {[t.name for t in tools]}\n")
        for name, args in CALLS:
            result = await client.call_tool(name, args)
            print(f"tools/call {name} {json.dumps(args, ensure_ascii=False)}")
            if result.is_error:
                print(f"  isError: {result.content[0].text}\n")
            else:
                print(f"{show(result.structured_content)}\n")


if __name__ == "__main__":
    asyncio.run(main())
