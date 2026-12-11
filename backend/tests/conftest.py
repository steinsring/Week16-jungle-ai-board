import os

# app을 import하기 전에 테스트 DB로 바꾼다. 환경변수가 .env보다 우선한다.
os.environ["DATABASE_URL"] = "postgresql+psycopg://board:board@localhost:5433/board_test"
os.environ["LANGSMITH_TRACING"] = "false"  # 테스트 실행은 추적하지 않는다

import pytest
from fastapi.testclient import TestClient

from app.db import Base, engine
from app.main import app


@pytest.fixture
def client():
    Base.metadata.drop_all(engine)
    with TestClient(app) as c:  # lifespan이 create_all을 실행한다
        yield c
