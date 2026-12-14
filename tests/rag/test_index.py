from pathlib import Path

import faiss
import pytest

from src import create_app
from src.db import get_db
from src.errors import AppError
from src.posts import create_post, create_comment
from src.rag.index import index_post, rebuild_index, synchronize
from src.rag import embeddings


@pytest.fixture
def app(tmp_path):
    app = create_app(
        {
            "DATABASE": tmp_path / "rag.db",
            "TESTING": True,
            "ENABLE_AI": False,
            "OFFLINE": True,
            "INDEX_POST": None,
        }
    )
    with app.app_context():
        yield app


def test_persists_vector_ids_reuses_chunks_and_recovers_missing_sidecar(app):
    pid = create_post("시실리안", "가" * 520, "유저")
    assert index_post(pid) == 2
    sidecar = Path(f"{app.config['DATABASE']}.faiss")
    persisted = faiss.read_index(str(sidecar))
    old_ids = faiss.vector_to_array(persisted.id_map)
    assert index_post(pid) == 0
    create_comment(pid, "유저", "나이도프")
    assert index_post(pid) == 1
    index, rows, count = synchronize()
    assert count == 0
    assert set(faiss.vector_to_array(index.id_map)) == set(rows)
    assert old_ids[0] in rows and old_ids[1] not in rows
    assert "나이도프" in rows[max(rows)]["content"]
    sidecar.unlink()
    assert synchronize()[2] == 2
    assert sidecar.exists()


def test_failed_embed_leaves_no_partial_writes_and_later_sync_sees_comment(
    app, monkeypatch
):
    pid = create_post("전술", "핀", "초보")
    assert rebuild_index() == 1
    create_comment(pid, "고수", "꼬챙이", reindex=False)

    def fail(texts):
        assert not get_db().in_transaction
        raise AppError("SEARCH_UNAVAILABLE", "오류")

    with monkeypatch.context() as patch:
        patch.setattr(embeddings, "documents", fail)
        with pytest.raises(AppError):
            index_post(pid)
    assert (
        "꼬챙이" not in get_db().execute("SELECT content FROM rag_chunks").fetchone()[0]
    )
    _, rows, count = synchronize()
    assert count == 1
    assert "꼬챙이" in next(iter(rows.values()))["content"]


def test_model_or_dimension_mismatch_refreshes_every_post(app):
    pid = create_post("비숍", "장점", "초보")
    create_post("나이트", "단점", "초보")
    assert rebuild_index() == 2
    db = get_db()
    with db:
        db.execute("UPDATE rag_chunks SET embedding_model = 'outdated'")
    assert index_post(pid) == 2
    faiss.write_index(
        faiss.IndexIDMap2(faiss.IndexFlatIP(2)), f"{app.config['DATABASE']}.faiss"
    )
    assert synchronize()[2] == 2
