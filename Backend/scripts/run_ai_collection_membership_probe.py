"""Run one real classification against synthetic data in disposable PostgreSQL.

The probe sends at most one inference request, previews the model's assignment,
applies that exact preview, and verifies the membership through a fresh store.
It refuses non-loopback PostgreSQL DSNs and always drops its random test schema.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

MODEL_ID = "openai/gpt-oss-20b"
SOURCE_ID = "wikimedia_pageviews_top_per_country"
COLLECTION_NAME = "Reusable water bottles"


def _emit(result):
    print(json.dumps(result, sort_keys=True))


def _safe_dsn(dsn):
    from psycopg.conninfo import conninfo_to_dict

    parts = conninfo_to_dict(dsn)
    host = parts.get("host", "localhost")
    hosts = host.split(",")
    if not hosts or any(item.strip().casefold() not in {"localhost", "127.0.0.1", "::1"}
                        for item in hosts):
        raise ValueError("TRENDSCOUT_TEST_POSTGRES_URL must point only to loopback")
    return {"DATABASE_URL": dsn, "DATABASE_URL_UNPOOLED": dsn}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorize-live-inference", action="store_true", required=True,
                        help="authorize the single bounded free-model classification request")
    args = parser.parse_args(argv)
    del args

    dsn = os.environ.get("TRENDSCOUT_TEST_POSTGRES_URL", "").strip()
    if not dsn:
        _emit({"status": "BLOCKED", "error_code": "TEST_POSTGRES_URL_MISSING"})
        return 2
    ca_path = Path(os.environ.get("TRENDSCOUT_TEST_POSTGRES_CA", "")).resolve()
    if not ca_path.is_file():
        _emit({"status": "BLOCKED", "error_code": "TEST_POSTGRES_CA_MISSING"})
        return 2

    try:
        import certifi
        from psycopg import sql

        from app.ai.provider import AIProviderRouter
        from app.ai.runtime import (
            PUBLIC_DEMO,
            SYNTHETIC_AI_PROVENANCE_KEY,
            SYNTHETIC_AI_PROVENANCE_VALUE,
            AIConfig,
            AIExecutionError,
            AIService,
        )
        from app.collections.postgres_store import PostgresCollectionStore
        from app.collections.source_lineage import build_source_evidence
        from app.collections.store import keyword_record
        from app.local_environment import load_local_environment
        from app.storage.postgres_atomic_state import PostgresAtomicStateStore
        from app.storage.postgres_connection import postgres_connection
        from app.storage.postgres_migrations import apply_migrations

        environment = _safe_dsn(dsn)
        # Keep the normal verified-TLS connection path, trusting the explicit
        # local test CA for this loopback-only disposable PostgreSQL cluster.
        certifi.where = lambda: str(ca_path)
        schema = "ts_test_ai_demo_" + uuid.uuid4().hex[:24]
        load_local_environment(BACKEND.parent / ".env")
        groq_key = os.environ.get("GROQ_API_KEY")
        cloudflare_ready = all(isinstance(os.environ.get(name), str)
                               and os.environ[name].strip()
                               for name in ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"))
        if not (isinstance(groq_key, str) and groq_key.strip()) and not cloudflare_ready:
            _emit({"status": "BLOCKED", "error_code": "AI_KEY_MISSING"})
            return 2

        provider = AIProviderRouter(
            groq_api_key=groq_key,
            cloudflare_account_id=os.environ.get("CLOUDFLARE_ACCOUNT_ID"),
            cloudflare_api_token=os.environ.get("CLOUDFLARE_API_TOKEN"),
            fallback_model_id="@cf/openai/gpt-oss-20b",
            data_profile=PUBLIC_DEMO,
        )
        try:
            with postgres_connection(environment, direct=True) as connection:
                connection.autocommit = True
                connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
                try:
                    apply_migrations(connection, schema=schema)
                    store = PostgresCollectionStore(
                        environment, schema=schema, data_mode_scope="SYNTHETIC",
                    )
                    state_store = PostgresAtomicStateStore(environment, schema=schema)
                    store.set_setting(
                        SYNTHETIC_AI_PROVENANCE_KEY, SYNTHETIC_AI_PROVENANCE_VALUE,
                    )
                    collection_id = store.create({
                        "name": COLLECTION_NAME,
                        "description": "Reusable drink bottles for everyday hydration.",
                        "examples": ["reusable water bottle", "insulated stainless steel bottle"],
                        "auto_match": True,
                    }, created_by="USER")

                    stamp = datetime.now(timezone.utc)
                    source_record = {
                        "article_display": "Insulated stainless steel water bottle",
                        "article_original": "Insulated_stainless_steel_water_bottle",
                        "project": "en.wikipedia",
                        "observation_date": stamp.date().isoformat(),
                        "fetched_at": stamp.isoformat(),
                        "provider_rank": 1,
                        "views_ceil": 1234,
                        "country_scope": "US",
                        "access": "all-access",
                        "source_url": "https://en.wikipedia.org/wiki/Reusable_water_bottle",
                    }
                    source = {
                        "source_id": SOURCE_ID, "status": "SUCCESS",
                        "data_mode": "SYNTHETIC", "delivery_state": "FIXTURE",
                        "records": [source_record],
                    }
                    keyword = keyword_record(source_record, SOURCE_ID, "SYNTHETIC")
                    if not isinstance(keyword, dict):
                        raise ValueError("SYNTHETIC_KEYWORD_INVALID")
                    evidence = build_source_evidence([source])
                    saved = store.persist_cleaned_keywords(
                        [keyword], source_evidence_rows=evidence["rows"],
                    )
                    keyword_id = saved["records"][0]["id"]

                    config = AIConfig(
                        enabled=True,
                        collection_model=MODEL_ID,
                        recommendation_model=MODEL_ID,
                        api_key_present=True,
                        data_profile=PUBLIC_DEMO,
                        synthetic_schema=schema,
                    )
                    service = AIService(state_store, config=config, provider=provider)
                    verified = provider.verify_model(MODEL_ID)
                    if (not verified.supports_json_schema or verified.context_tokens < 1
                            or verified.max_output_tokens < 1):
                        raise AIExecutionError("AI_MODEL_UNAVAILABLE", status="POLICY_DENIED")

                    preview = service.classify_keyword_ids(
                        store, [keyword_id],
                        idempotency_key="collection-probe-" + uuid.uuid4().hex,
                        preview=True,
                        scope={"keyword_ids": [keyword_id],
                               "collection_ids": [collection_id],
                               "include_unassigned": False},
                    )
                    state = service._read_state()
                    attempts = state.get("attempts", [])
                    if len(attempts) != 1:
                        _emit({"status": "BLOCKED", "error_code": "UNEXPECTED_REQUEST_COUNT",
                               "reserved_requests": len(attempts),
                               "classification_status": preview.get("status")})
                        return 2
                    if preview.get("status") != "COMPLETED" or preview.get("processed") != 1:
                        _emit({
                            "status": preview.get("status", "FAILED"),
                            "processed": preview.get("processed", 0),
                            "error_code": preview.get("error_code"),
                            "retry_at": preview.get("retry_at"),
                            "provider_diagnostics": preview.get("provider_diagnostics"),
                            "validation_diagnostics": preview.get("validation_diagnostics"),
                            "reserved_requests": len(attempts),
                        })
                        return 2

                    assignments = preview.get("new_assignments", [])
                    target_assignment = any(
                        isinstance(item, dict)
                        and item.get("keyword_id") == keyword_id
                        and item.get("collection_id") == collection_id
                        for item in assignments
                    ) if isinstance(assignments, list) else False
                    job = service.get_job(preview["job_id"])
                    lineage = (job.get("lineage", {}).get("model_provider")
                               if isinstance(job, dict) else None)
                    if not target_assignment:
                        _emit({
                            "status": "NO_AI_MEMBERSHIP_SUGGESTED",
                            "processed": preview["processed"],
                            "reserved_requests": len(attempts),
                            "proposal_count": len(preview.get("proposals", [])),
                            "generation_id": (lineage or {}).get("generation_id"),
                            "resolved_model": (lineage or {}).get("resolved_model"),
                        })
                        return 1

                    applied = service.apply_classification_preview(store, preview["job_id"])
                    reopened_store = PostgresCollectionStore(
                        environment, schema=schema, data_mode_scope="SYNTHETIC",
                    )
                    reopened_rows = reopened_store.keywords_for(collection_id)
                    persisted_ids = {item.get("id") for item in reopened_rows}
                    membership_persisted = keyword_id in persisted_ids
                    generation_id = (lineage or {}).get("generation_id")
                    attempt = next((item for item in attempts
                                    if isinstance(item, dict)
                                    and item.get("job_id") == preview.get("job_id")), {})
                    _emit({
                        "status": "PASS" if membership_persisted else "MEMBERSHIP_NOT_REOPENED",
                        "processed": preview["processed"],
                        "assigned": applied.get("new_assignment_count"),
                        "membership_persisted_after_reopen": membership_persisted,
                        "reserved_requests": len(attempts),
                        "generation_id": generation_id,
                        "resolved_model": (lineage or {}).get("resolved_model"),
                        "provider": (lineage or {}).get("provider_name"),
                        "input_tokens": attempt.get("input_tokens"),
                        "output_tokens": attempt.get("output_tokens"),
                    })
                    return 0 if membership_persisted else 1
                finally:
                    connection.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE")
                                       .format(sql.Identifier(schema)))
        finally:
            provider.close()
    except AIExecutionError as exc:
        _emit({"status": exc.status, "error_code": exc.code,
               "retry_at": exc.retry_at, "diagnostics": exc.diagnostics})
        return 2
    except Exception as exc:
        _emit({"status": "BLOCKED", "error_code": type(exc).__name__})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
