import numpy as np
from prometheus_client import Counter
from sentence_transformers import SentenceTransformer

_embed_cache: dict[str, np.ndarray] = {}  # type: ignore[type-arg]
_EMBED_CACHE_MAX = 512
_embedding_cache_hits = Counter("aria_embedding_cache_hits_total", "Embedding cache hits")
_embedding_cache_misses = Counter("aria_embedding_cache_misses_total", "Embedding cache misses")


# spaCy's general labels, plus policy numbers. They say who and when, not what the risk is.
_NOT_ABOUT_THE_RISK = {
    "CARDINAL",
    "DATE",
    "EVENT",
    "FAC",
    "GPE",
    "LANGUAGE",
    "LAW",
    "LOC",
    "NORP",
    "ORDINAL",
    "ORG",
    "PERCENT",
    "PERSON",
    "POLICY_NUMBER",
    "PRODUCT",
    "QUANTITY",
    "TIME",
    "WORK_OF_ART",
}


def load_embedding_model(model_name: str) -> SentenceTransformer:
    """Load a sentence-transformers model.

    Downloads on first run (~80MB for MiniLM), cached after that.
    Runs entirely on CPU — no GPU needed.
    """
    return SentenceTransformer(model_name)


def entities_to_text(entity_summary: dict[str, list[str]]) -> str:
    """Flatten an entity summary dict into a single searchable string.

    The embedding model needs raw text, not structured data. We concatenate
    all entity labels and values so semantically similar cases produce
    similar vectors. The label prefixes (e.g. "peril:") help the model
    distinguish between a peril named "fire" and a coverage named "fire".
    """
    parts: list[str] = []
    for label, values in sorted(entity_summary.items()):
        for val in values:
            parts.append(f"{label.lower()}: {val}")
    return "; ".join(parts) if parts else "empty submission"


def query_text(entity_summary: dict[str, list[str]]) -> str:
    """Text to search with: the insurance details of a submission.

    A real document is full of names and dates. Left in, they match the names
    and dates in 10-K filings and push similar policies out of the results.
    """
    about_risk = {k: v for k, v in entity_summary.items() if k not in _NOT_ABOUT_THE_RISK and v}
    return entities_to_text(about_risk or entity_summary)


def embed_text(model: SentenceTransformer, text: str) -> np.ndarray:  # type: ignore[type-arg]
    """Encode a single text string into a dense vector, caching the result."""
    if text in _embed_cache:
        _embedding_cache_hits.inc()
        return _embed_cache[text]

    embedding = model.encode(text, normalize_embeddings=True)
    result = np.array(embedding, dtype=np.float32).reshape(1, -1)

    if len(_embed_cache) >= _EMBED_CACHE_MAX:
        _embed_cache.pop(next(iter(_embed_cache)))
    _embed_cache[text] = result
    _embedding_cache_misses.inc()
    return result


def embed_batch(model: SentenceTransformer, texts: list[str]) -> np.ndarray:  # type: ignore[type-arg]
    """Encode multiple texts at once. More efficient than one-by-one."""
    embeddings = model.encode(texts, normalize_embeddings=True, batch_size=64)
    return np.array(embeddings, dtype=np.float32)
