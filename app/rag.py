"""Vector store over customer return comments (semantic search).

Uses Chroma with the local MiniLM embedder (no embeddings API key). The embedder
is pinned to the CPU execution provider — Chroma's default auto-selects CoreML
on Apple Silicon, which fails to run the model.
"""
from __future__ import annotations

from dataclasses import dataclass

import chromadb
from chromadb.utils import embedding_functions

from app.config import get_settings
from app.data import Return

settings = get_settings()
_COLLECTION = "return_comments"

_client = chromadb.PersistentClient(path=settings.chroma_dir)
_ef = embedding_functions.ONNXMiniLM_L6_V2(preferred_providers=["CPUExecutionProvider"])


def _collection():
    return _client.get_or_create_collection(_COLLECTION, embedding_function=_ef)


@dataclass
class Match:
    id: int      # the return record's id (to filter the table)
    comment: str
    sku: str
    product_name: str
    score: float  # 0..1, higher = more relevant


def reset() -> None:
    try:
        _client.delete_collection(_COLLECTION)
    except Exception:
        pass


def index(returns: list[Return]) -> int:
    """Embed every return comment so we can search them by meaning."""
    if not returns:
        return 0
    col = _collection()
    col.add(
        ids=[str(r.id) for r in returns],
        documents=[r.comment for r in returns],
        metadatas=[{"sku": r.sku, "product_name": r.product_name} for r in returns],
    )
    return len(returns)


def count() -> int:
    return _collection().count()


def search(query: str, k: int) -> list[Match]:
    col = _collection()
    if col.count() == 0:
        return []
    res = col.query(query_texts=[query], n_results=min(k, col.count()))
    ids = res["ids"][0]
    docs = res["documents"][0]
    metas = res["metadatas"][0]
    dists = res.get("distances", [[0.0] * len(docs)])[0]
    matches = []
    for id_, text, meta, dist in zip(ids, docs, metas, dists):
        matches.append(
            Match(
                id=int(id_),
                comment=text,
                sku=str(meta.get("sku", "?")),
                product_name=str(meta.get("product_name", "?")),
                score=round(max(0.0, 1.0 - dist / 2.0), 3),
            )
        )
    return matches
