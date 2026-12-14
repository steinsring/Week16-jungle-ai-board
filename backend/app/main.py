from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import models  # noqa: F401  테이블 정의를 Base.metadata에 등록
from app.db import create_tables
from app.routers import agent, posts, rag


@asynccontextmanager
async def lifespan(_: FastAPI):
    create_tables()
    yield


app = FastAPI(title="AI 게시판 도우미", lifespan=lifespan)
app.include_router(posts.router)
app.include_router(rag.router)
app.include_router(agent.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
