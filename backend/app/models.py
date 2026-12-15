from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import Column, DateTime, ForeignKey, String, Table, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.config import settings
from app.db import Base

post_tags = Table(
    "post_tags",
    Base.metadata,
    Column("post_id", ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
)


class Post(Base):
    __tablename__ = "posts"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    tags: Mapped[list["Tag"]] = relationship(secondary=post_tags, order_by="Tag.name")
    comments: Mapped[list["Comment"]] = relationship(
        back_populates="post",
        cascade="all, delete-orphan",
        order_by="Comment.created_at",
    )


class Comment(Base):
    __tablename__ = "comments"

    id: Mapped[int] = mapped_column(primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), index=True)
    author: Mapped[str] = mapped_column(String(50))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    post: Mapped[Post] = relationship(back_populates="comments")


class Tag(Base):
    __tablename__ = "tags"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)


class Chunk(Base):
    """RAG 검색 단위. 게시글(제목, 태그, 본문, 댓글)을 160토큰 창으로 자른 조각과 그 embedding.

    글을 고치면 그 글의 chunk를 모두 지우고 다시 만든다. 글이 지워지면 DB가 CASCADE로 지운다.
    Post에 relationship을 두지 않는다. 두면 ORM이 글을 지우기 전에 post_id를 NULL로 바꾸려 한다.
    """

    __tablename__ = "chunks"
    # (post_id, seq) 유니크 인덱스가 "이 글의 chunk 지우기"에도 쓰여서 post_id 인덱스를 따로 두지 않는다.
    __table_args__ = (UniqueConstraint("post_id", "seq"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"))
    seq: Mapped[int]  # 글 안에서 몇 번째 chunk인지 (0부터)
    text: Mapped[str] = mapped_column(Text)  # LLM context에 넣을 원문
    embedding: Mapped[list[float]] = mapped_column(VECTOR(settings.embedding_dimensions))


class AgentRun(Base):
    """Agent 실행 한 번의 기록. 단계별 tool 호출은 ToolCall에 남는다."""

    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    request: Mapped[str] = mapped_column(Text)
    request_type: Mapped[str | None] = mapped_column(String(50))
    final_answer: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="running")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 실행 단계(분류, 라운드별 tool 선택, tool 결과, 차단, 한도, 최종 답변). 스트리밍으로 보낸 이벤트와 같다
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default="[]")
    # 최종 결과(답변, 유형별 구조화 결과, 사용한 tool, 실패, 알림)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    tool_calls: Mapped[list["ToolCall"]] = relationship(
        back_populates="run", order_by="ToolCall.id"
    )


class ToolCall(Base):
    """tool 호출 로그. Agent 밖(MCP 클라이언트, 테스트)에서 부르면 run_id가 비어 있다."""

    __tablename__ = "tool_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True
    )
    tool_name: Mapped[str] = mapped_column(String(50))
    input: Mapped[dict[str, Any]] = mapped_column(JSONB)
    output: Mapped[Any | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    run: Mapped[AgentRun | None] = relationship(back_populates="tool_calls")
