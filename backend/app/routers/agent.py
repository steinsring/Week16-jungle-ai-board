import json
from contextlib import aclosing
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.agent import run_agent
from app.db import get_db
from app.models import AgentRun
from app.schemas import AgentRunOut, AgentRunRequest

router = APIRouter(prefix="/api/agent", tags=["agent"])

DB = Annotated[Session, Depends(get_db)]


@router.post("/run", response_class=StreamingResponse)
async def run(req: AgentRunRequest) -> StreamingResponse:
    """Agent를 실행하며 단계 이벤트를 SSE(text/event-stream)로 보낸다. 이벤트 하나가 `data: {JSON}` 한 줄이다.

    이벤트 type: started(run_id) → classified → decided / tool_started / tool_finished / blocked / limit … → final(result).
    실행 중 오류가 나면 마지막 이벤트가 error다. 같은 이벤트가 agent_runs.steps에 저장된다.
    """

    async def events() -> AsyncIterator[str]:
        # 연결이 끊겨 이 응답 작업이 취소되면 aclosing이 run_agent를 바로 닫는다. 닫힌 run_agent는 실행을 멈추고 cancelled로 기록한다
        async with aclosing(run_agent(req.request, request_type=req.request_type, draft=req.draft.model_dump() if req.draft else None)) as agent_events:
            async for event in agent_events:
                yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: DB) -> AgentRunOut:
    """저장된 실행 기록: 요청, 유형, 단계, 최종 결과, MCP tool 호출 로그."""
    agent_run = db.scalar(select(AgentRun).where(AgentRun.id == run_id).options(selectinload(AgentRun.tool_calls)))
    if agent_run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "실행 기록을 찾을 수 없습니다.")
    return AgentRunOut.model_validate(agent_run)
