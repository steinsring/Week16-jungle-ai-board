from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

engine = create_engine(settings.database_url)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def create_tables() -> None:
    """vector 확장을 켜고 테이블을 만든다. 모델을 import한 뒤에 불러야 한다.

    pgvector Docker 이미지는 확장을 설치만 해 두고, DB마다 CREATE EXTENSION을 해야 켜진다.
    켜지 않으면 chunks.embedding 컬럼(vector 타입)을 만들 수 없다.
    """
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(engine)


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session
