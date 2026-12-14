"""Embedding abstraction for semantic search.

Supports two backends:

  - **local**: ``sentence-transformers`` with ``all-MiniLM-L6-v2`` (80 MB, no API key)
  - **openai**: OpenAI-compatible embeddings API (requires API key)

The module is lazy — models are loaded only when first used.
"""

import logging
import os
from typing import List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

# ── backend detection ─────────────────────────────────────────────────────

_LOCAL_AVAILABLE = None  # tri-state: None=unchecked, True/False
_OPENAI_CLIENT = None


def _check_local() -> bool:
    global _LOCAL_AVAILABLE
    if os.getenv("REPOLENS_SKIP_LOCAL_EMBEDDINGS", "").strip().lower() in ("1", "true", "yes"):
        return False
    if _LOCAL_AVAILABLE is None:
        try:
            import sentence_transformers  # noqa: F401
            _LOCAL_AVAILABLE = True
        except Exception:
            _LOCAL_AVAILABLE = False
    return _LOCAL_AVAILABLE


def _get_openai_client():
    global _OPENAI_CLIENT
    if os.getenv("REPOLENS_REMOTE_EMBEDDINGS", "").strip().lower() not in ("1", "true", "yes"):
        return None
    if _OPENAI_CLIENT is None:
        try:
            from openai import OpenAI
            api_key = os.getenv("OPENAI_API_KEY", "")
            if api_key:
                base_url = os.getenv("LLM_BASE_URL", "")
                kwargs = {"api_key": api_key}
                if base_url:
                    kwargs["base_url"] = base_url
                _OPENAI_CLIENT = OpenAI(**kwargs)
        except Exception:
            pass
    return _OPENAI_CLIENT


def embeddings_available() -> bool:
    """Check if any embedding backend is available."""
    return _check_local() or _get_openai_client() is not None


# ── model cache ───────────────────────────────────────────────────────────

_MODEL = None
_MODEL_FAILED = False  # sentinel to avoid retrying failed model loads
_MODEL_NAME = "all-MiniLM-L6-v2"


def _get_local_model():
    global _MODEL, _MODEL_FAILED
    if _MODEL_FAILED:
        return None
    if _MODEL is None and _check_local():
        try:
            import sentence_transformers
            logger.info("Loading embedding model: %s ...", _MODEL_NAME)
            _MODEL = sentence_transformers.SentenceTransformer(_MODEL_NAME)
            dim = _MODEL.get_embedding_dimension() if hasattr(_MODEL, "get_embedding_dimension") else _MODEL.get_sentence_embedding_dimension()
            logger.info("Embedding model loaded (dim=%d)", dim)
        except Exception:
            logger.warning(
                "Failed to load embedding model '%s'. "
                "Semantic search will be disabled; keyword fallback will be used instead.",
                _MODEL_NAME,
                exc_info=True,
            )
            _MODEL_FAILED = True
    return _MODEL


# ── public API ────────────────────────────────────────────────────────────


def embed(texts: List[str], backend: str = "auto") -> Optional[np.ndarray]:
    """Encode *texts* into a (N, D) numpy array.

    Args:
        texts: Strings to embed.
        backend: ``"auto"`` (try local first, then openai),
                 ``"local"`` (sentence-transformers only),
                 ``"openai"`` (API only).

    Returns:
        Float32 array of shape (len(texts), embedding_dim), or None if no backend.
    """
    if not texts:
        return None

    if backend in ("auto", "local") and _check_local():
        model = _get_local_model()
        if model:
            return model.encode(texts, convert_to_numpy=True, show_progress_bar=False)

    if backend in ("auto", "openai"):
        client = _get_openai_client()
        if client:
            model = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
            try:
                resp = client.embeddings.create(model=model, input=texts)
                arr = np.array([d.embedding for d in resp.data], dtype=np.float32)
                return arr
            except Exception:
                logger.warning("OpenAI embedding failed", exc_info=True)

    return None


def cosine_similarity(query_vec: np.ndarray, index_vecs: np.ndarray) -> np.ndarray:
    """Cosine similarity between a query vector and an index matrix.

    Args:
        query_vec: (D,) float32 array.
        index_vecs: (N, D) float32 array.

    Returns:
        (N,) float64 array of similarity scores in [0, 1].
    """
    query_norm = query_vec / (np.linalg.norm(query_vec) + 1e-10)
    index_norm = index_vecs / (np.linalg.norm(index_vecs, axis=1, keepdims=True) + 1e-10)
    return np.dot(index_norm, query_norm)


def encode_index(texts: List[str]) -> Optional[np.ndarray]:
    """Pre-compute embedding vectors for an index of *texts*.

    Use in combination with :func:`search_with_index` to avoid re-encoding
    the same candidate list on every query.
    """
    return embed(texts)


def search_with_index(
    query: str,
    index_vecs: np.ndarray,
    top_k: int = 10,
    min_score: float = 0.0,
) -> List[Tuple[int, float]]:
    """Semantic search using pre-computed *index_vecs*.

    Args:
        query: Search query string.
        index_vecs: Pre-computed (N, D) embedding matrix.
        top_k: Max results to return.
        min_score: Minimum similarity threshold (0–1).

    Returns:
        List of (index, score) tuples sorted by score descending.
    """
    query_vec = embed([query])
    if query_vec is None:
        return []

    scores = cosine_similarity(query_vec[0], index_vecs)

    ranked = sorted(
        ((i, float(s)) for i, s in enumerate(scores) if s >= min_score),
        key=lambda x: x[1],
        reverse=True,
    )
    return ranked[:top_k]


def search(
    query: str,
    candidates: List[str],
    top_k: int = 10,
    min_score: float = 0.0,
) -> List[Tuple[int, float]]:
    """Semantic search over *candidates*.

    Prefer :func:`encode_index` + :func:`search_with_index` when the
    same candidates are queried repeatedly.

    Args:
        query: Search query string.
        candidates: Strings to search over.
        top_k: Max results to return.
        min_score: Minimum similarity threshold (0–1).

    Returns:
        List of (index, score) tuples sorted by score descending.
    """
    if not candidates:
        return []

    index_vecs = encode_index(candidates)
    if index_vecs is None:
        return []

    return search_with_index(query, index_vecs, top_k=top_k, min_score=min_score)
