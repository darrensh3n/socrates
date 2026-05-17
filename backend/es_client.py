"""Shared AsyncElasticsearch client.

Owned by the FastAPI lifespan (main.py). Other modules — agent nodes,
ad-hoc routes — should read via ``get_es()`` to reuse the same pool
instead of opening their own clients per voice turn.
"""

from __future__ import annotations

from elasticsearch import AsyncElasticsearch

_es: AsyncElasticsearch | None = None


def set_es(client: AsyncElasticsearch | None) -> None:
    global _es
    _es = client


def get_es() -> AsyncElasticsearch:
    if _es is None:
        raise RuntimeError("Elasticsearch client not initialized")
    return _es
