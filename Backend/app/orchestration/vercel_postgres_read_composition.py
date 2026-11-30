"""Provider-free PostgreSQL composition for persisted read endpoints."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from types import SimpleNamespace


@asynccontextmanager
async def vercel_postgres_read_composition(
    *,
    postgres_environment: dict[str, str],
    postgres_schema: str = "trendscout",
    ai_product_library: bool = False,
    ai_service_required: bool = False,
    **_ignored,
):
    """Build only the stores required by a GET; never initialize source workers."""
    if os.environ.get("VERCEL") != "1":
        raise ValueError("Vercel PostgreSQL reads require the configured deployment runtime")
    from app.collections.postgres_store import PostgresCollectionStore
    from app.collections.service import CollectionService
    from app.sources.catalog import (
        BING_SOURCE_ID,
        GOOGLE_SOURCE_ID,
        WIKIMEDIA_SOURCE_ID,
        YOUTUBE_SOURCE_ID,
    )

    collection_store = PostgresCollectionStore(
        postgres_environment, schema=postgres_schema, data_mode_scope="LIVE",
    )
    ai_service = None
    if ai_product_library or ai_service_required:
        from app.ai.runtime import AIConfig, AIService
        from app.storage.postgres_atomic_state import PostgresAtomicStateStore

        ai_service = AIService(
            PostgresAtomicStateStore(postgres_environment, schema=postgres_schema),
            config=AIConfig.from_environment(),
        )

    yield SimpleNamespace(
        collection_service=CollectionService(
            collection_store, fetch_model_inference_enabled=False,
        ),
        ai_service=ai_service,
        ai_collection_service=None,
        analysis_storage=None,
        scheduler_store=None,
        available_sources=frozenset({
            BING_SOURCE_ID, GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID, YOUTUBE_SOURCE_ID,
        }),
        data_mode="LIVE",
        vercel_postgres_live=True,
    )
