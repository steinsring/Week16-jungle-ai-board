from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import models  # noqa: F401  테이블 정의를 Base.metadata에 등록
from app.db import Base, engine
from app.routers import posts


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    yield


app = FastAPI(title="AI 게시판 도우미", lifespan=lifespan)
app.include_router(posts.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
