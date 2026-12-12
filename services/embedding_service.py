"""Normalized multilingual-e5 embeddings, loaded only on first use."""
from threading import Lock

import config

_model = None
_model_lock = Lock()


def get_model():
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                from sentence_transformers import SentenceTransformer

                _model = SentenceTransformer(config.EMBEDDING_MODEL)
    return _model


def embed_passages(texts):
    """Return one list[float] per document, using the E5 passage prefix."""
    if not texts:
        return []
    vectors = get_model().encode(
        [f"passage: {text}" for text in texts],
        normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False,
    )
    return vectors.tolist()


def embed_query(question):
    """Return a normalized question vector using the E5 query prefix."""
    vectors = get_model().encode(
        [f"query: {question}"],
        normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False,
    )
    return vectors[0].tolist()
