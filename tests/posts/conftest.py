import pytest

from src import create_app


@pytest.fixture
def app(tmp_path):
    return create_app(
        {"DATABASE": tmp_path / "board.db", "TESTING": True, "ENABLE_AI": False}
    )


@pytest.fixture
def client(app):
    return app.test_client()
