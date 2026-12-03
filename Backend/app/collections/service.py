"""Collection persistence, deterministic taxonomy, and AI workflow delegation."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import uuid
from collections import defaultdict
from dataclasses import asdict
from datetime import date, datetime, timezone

from app.collections.processing_lease import (
    COLLECTION_ANALYSIS_BATCH_CONTINUATION_STAGE,
    COLLECTION_ANALYSIS_BATCH_STAGE,
    COLLECTION_ANALYSIS_CONTINUATION_STAGE,
    COLLECTION_ANALYSIS_STAGE,
    fetch_job_recovery_available,
)
from app.collections.source_digest import (
    COLLECTION_INPUT_DIGEST_VERSION,
    source_input_digest,
)
from app.collections.source_lineage import (
    build_source_evidence,
    remap_source_evidence_keyword_ids,
)
from app.collections.store import (
    CollectionStore,
    bing_verification_update,
    keyword_identity,
    keyword_record,
    now,
)
from app.retention.source_policy import (
    effective_source_retention_deadline,
    retained_live_wikimedia_evidence_status,
    source_evidence_timestamp_status,
)
from app.sources.catalog import (
    BING_SOURCE_ID,
    GOOGLE_SOURCE_ID,
    WIKIMEDIA_SOURCE_ID,
    YOUTUBE_SOURCE_ID,
)
from app.taxonomy.registry import resolve as resolve_category

INITIAL_TOPIC_ROOTS = ("fashion", "home_living", "technology", "entertainment", "sports", "gaming")
_logger = logging.getLogger(__name__)
_ALGORITHM_ANALYSIS_CACHE_KEY = "algorithm_analysis_state_cache_v1"
MAX_INVALID_OUTPUT_ATTEMPTS = 4
# Benchmarked locally at 500 keywords per request; Fetch continues until the cursor reaches all candidates.
COLLECTION_ANALYSIS_BATCH_SIZE = 500


def _invalid_output_retry_exhausted(state):
    return (isinstance(state, dict) and state.get("status") == "INVALID_OUTPUT"
            and state.get("error_code") == "AI_INVALID_OUTPUT"
            and type(state.get("invalid_output_attempt_count")) is int
            and state["invalid_output_attempt_count"] >= MAX_INVALID_OUTPUT_ATTEMPTS)


def _created_collection_ids(result):
    if not isinstance(result, dict):
        return []
    identifiers = result.get("created_collection_ids")
    if not isinstance(identifiers, list):
        apply_result = result.get("apply_result")
        identifiers = apply_result.get("created_collection_ids") if isinstance(apply_result, dict) else []
    return sorted({value for value in identifiers if isinstance(value, str) and value})

_COHORT_MARKER = {"__trendscout_cohort_payload__": True}
_COHORT_MARKER_JSON = b'{"__trendscout_cohort_payload__":true}'


def _serialized_cohort(cohort):
    """Pre-sort the exact JSON rows used by existing algorithm input digests."""
    rows = [(keyword_id, (point.scope.project, point.scope.article, point.value, point.rank))
            for keyword_id, point in cohort]
    rows.sort(key=lambda row: row[1])
    return [(keyword_id, json.dumps(values, separators=(",", ":")).encode())
            for keyword_id, values in rows]


def _cohort_json_index(rows):
    """Index the already sorted JSON so single-row exclusions need no Python scan."""
    positions = {}
    offset = 0
    for identity, value in rows:
        if identity in positions:
            # An identity appearing more than once requires removing every row.
            return None
        positions[identity] = (offset, offset + len(value))
        offset += len(value) + 1
    return b",".join(value for _, value in rows), positions


def _cohort_json_without(rows, keyword_id, index=None):
    if index is None:
        return b"[" + b",".join(value for identity, value in rows if identity != keyword_id) + b"]"
    joined, positions = index
    position = positions.get(keyword_id)
    if position is None:
        return b"[" + joined + b"]"
    start, end = position
    if end < len(joined):
        end += 1
    elif start:
        start -= 1
    return b"[" + joined[:start] + joined[end:] + b"]"


def _algorithm_digest_prefix(metadata):
    return (b'{"algorithm":' + json.dumps(metadata, sort_keys=True,
            separators=(",", ":")).encode() + b',"input":')


def _algorithm_digest_input(input_data, *, popularity, cohort_bytes):
    value = dict(input_data)
    if not popularity:
        value.pop("cohort")
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    if popularity and cohort_bytes is not None:
        encoded = encoded.replace(b'"cohort":' + _COHORT_MARKER_JSON,
                                  b'"cohort":' + cohort_bytes, 1)
    return encoded


class CollectionService:
    def __init__(self, store: CollectionStore, entity_context_resolver=None, *,
                 fetch_model_inference_enabled=False, ai_engine=None):
        if type(fetch_model_inference_enabled) is not bool:
            raise TypeError("fetch model inference setting must be boolean")
        self.store = store
        self.entity_context_resolver = entity_context_resolver
        self.fetch_model_inference_enabled = fetch_model_inference_enabled
        self.ai_engine = ai_engine

    @staticmethod
    def _ai_candidate_scope(records, ai_engine):
        candidates = [record for record in records
                     if record.get("classification_result", {}).get(
                         "classification_status") != "INELIGIBLE"]
        can_classify_item = getattr(ai_engine, "can_classify_item", None)
        if not callable(can_classify_item):
            return candidates, 0
        allowed = [record for record in candidates if can_classify_item(record)]
        return allowed, len(candidates) - len(allowed)

    def _model_unavailable_result(self, fetch_id, *, available, skipped,
                                  policy_excluded, eligible, unassigned,
                                  error_code, algorithms=None):
        self.store.mark_fetch_model_unavailable(
            fetch_id, available=available, skipped=skipped + policy_excluded,
            eligible=eligible, error_code=error_code,
            cached_embeddings=0,
            inferred_embeddings=0,
            algorithm_processing_status=(
                algorithms.get("analysis_status", "UNKNOWN")
                if isinstance(algorithms, dict) else "UNKNOWN"
            ),
        )
        return {"fetch_id": fetch_id, "status": "MODEL_UNAVAILABLE", "available": available,
                "processed": 0, "assigned": 0, "unassigned": unassigned,
                "eligible": eligible, "created_collections": 0, "suggestions": 0,
                "skipped": skipped + policy_excluded, "error_code": error_code,
                "algorithms": algorithms}

    async def process_fetch(self, fetch_id: str, sources: list[dict], *,
                            cached_context_only: bool = False,
                            resume_model_unavailable: bool = False,
                            resume_processing: bool = False,
                            processing_grants=(), cache_only_fetch: bool = False):
        try:
            return await asyncio.to_thread(
                self._process_fetch, fetch_id, sources, cached_context_only,
                resume_model_unavailable, resume_processing, processing_grants, cache_only_fetch,
            )
        except Exception as error:
            _logger.warning("collection_processing failed error_type=%s", type(error).__name__)
            try:
                self.store.mark_fetch_failed(fetch_id, "COLLECTION_PROCESSING_FAILED")
            except Exception:
                pass
            return {"fetch_id": fetch_id, "status": "FAILED", "error_code": "COLLECTION_PROCESSING_FAILED"}

    async def resume_collection_job(self, fetch_id):
        """Resume persisted analysis or AI work without repeating provider Fetch."""
        row, _created = await asyncio.to_thread(self.store.collection_job, fetch_id)
        if row is None:
            return {"fetch_id": fetch_id, "status": "FAILED",
                    "error_code": "FETCH_COLLECTION_JOB_NOT_FOUND"}
        analysis_lease_expired = (
            row.get("stage") in {COLLECTION_ANALYSIS_STAGE, COLLECTION_ANALYSIS_BATCH_STAGE}
            and fetch_job_recovery_available(row)
        )
        if (row.get("stage") in {
                COLLECTION_ANALYSIS_CONTINUATION_STAGE,
                COLLECTION_ANALYSIS_BATCH_CONTINUATION_STAGE,
            }
                or analysis_lease_expired):
            return await self.process_fetch(fetch_id, [], resume_processing=True)
        return await asyncio.to_thread(self.resume_fetch_ai_batch, fetch_id)

    def _process_fetch(self, fetch_id, sources, cached_context_only=False,
                       resume_model_unavailable=False, resume_processing=False, processing_grants=(),
                       cache_only_fetch=False):
        phase_started = time.monotonic()

        def begin_phase(phase):
            _logger.info(
                "collection_processing phase=%s state=START cache_only=%s cache_context=%s",
                phase, cache_only_fetch, cached_context_only,
            )

        def mark_phase(phase):
            nonlocal phase_started
            elapsed_ms = round((time.monotonic() - phase_started) * 1000)
            _logger.info(
                "collection_processing phase=%s state=COMPLETE cache_only=%s "
                "cache_context=%s elapsed_ms=%d",
                phase, cache_only_fetch, cached_context_only, elapsed_ms,
            )
            phase_started = time.monotonic()

        begin_phase("ingestion")
        if self.store.data_mode_scope:
            sources = [source for source in sources
                       if source.get("data_mode") == self.store.data_mode_scope]
        google_only_live_fetch = (
            self.store.data_mode_scope == "LIVE"
            and bool(sources)
            and all(source.get("source_id") == GOOGLE_SOURCE_ID for source in sources)
        )
        begin_options = {"cached_context_only": cached_context_only}
        if resume_model_unavailable:
            begin_options["resume_model_unavailable"] = True
        if resume_processing:
            begin_options["resume_processing"] = True
        begin = self.store.begin_fetch_processing(fetch_id, sources, **begin_options)
        if begin["action"] == "RETURN":
            return begin["result"]
        analysis_cursor = begin.get("analysis_cursor", 0)
        retry_existing_snapshot = begin["retry_existing_snapshot"]
        replay_available = begin["replay_available"]
        replay_skipped = begin["replay_skipped"]
        recovery_from_snapshot = bool(resume_processing and retry_existing_snapshot and not sources)
        if recovery_from_snapshot:
            snapshot_reader = getattr(self.store, "fetch_processing_snapshot", None)
            snapshot = snapshot_reader(fetch_id) if callable(snapshot_reader) else None
            manifest = snapshot.get("source_manifest") if isinstance(snapshot, dict) else None
            # A retained manifest provides source scope and cache provenance; records
            # are loaded separately from the durable keyword ledger below.
            sources = manifest if isinstance(manifest, list) else []
        records, rejected, bing_updates = [], [], []
        source_batches, bing_sources = [], []
        incremental_persistence = bool(getattr(
            self.store, "supports_incremental_fetch_persistence", False,
        ))
        entity_context_rows = []
        policy_excluded = 0
        skipped = replay_skipped if retry_existing_snapshot and recovery_from_snapshot else 0
        available = (replay_available if recovery_from_snapshot else
                     sum(len(source.get("records", [])) for source in sources
                         if isinstance(source.get("records"), list))
                     if sources else replay_available if retry_existing_snapshot else 0)
        self._update_job(fetch_id, stage="EXTRACTING_KEYWORDS", available=available, skipped=skipped)
        for source in sources:
            source_id, mode = source.get("source_id", ""), source.get("data_mode", "")
            if source_id == YOUTUBE_SOURCE_ID:
                raw_records = source.get("records", [])
                policy_excluded += len(raw_records) if isinstance(raw_records, list) else 0
                continue
            snapshot_status = source.get("status", "SUCCESS")
            if snapshot_status not in {"SUCCESS", "PARTIAL"}:
                continue
            source_records = []
            for raw in source.get("records", []):
                if source_id == BING_SOURCE_ID:
                    update = bing_verification_update(raw, mode)
                    if update is None:
                        skipped += 1
                    else:
                        bing_updates.append(update)
                    continue
                record = keyword_record(raw, source_id, mode, snapshot_status=snapshot_status)
                if record is None:
                    skipped += 1
                    identifier = keyword_identity(raw, source_id)
                    if identifier:
                        if source_id == "google_web_serp":
                            reason = "INVALID_GOOGLE_TRENDS_RECORD"
                        else:
                            from app.sources.wikimedia.cleaning_rules import (
                                collection_technical_reason,
                            )
                            title = raw.get("article_display") or raw.get("canonical_keyword") or raw.get("article_original")
                            reason = collection_technical_reason(raw.get("project", ""), title) or "INVALID_WIKIMEDIA_RECORD"
                        rejected.append((identifier, reason))
                else:
                    source_records.append(record)
            if source_id == BING_SOURCE_ID:
                bing_sources.append(source)
                continue
            records.extend(source_records)
            if incremental_persistence:
                source_batches.append((source, source_records))

        keyword_id_map = {}
        persisted_source_evidence_ids = set()
        if incremental_persistence:
            # Preserve the legacy precedence: rejection updates happen before any
            # valid keyword upsert, while each source's records and lineage commit
            # together in a bounded, idempotent transaction.
            if rejected:
                rejection_result = self.store.persist_cleaned_keywords([], rejected=rejected)
                keyword_id_map.update(rejection_result.get("id_remap", {}))
                skipped += rejection_result["skipped_bing_updates"]
            persisted_records = []
            supports_lineage = getattr(self.store, "supports_source_evidence_lineage", False)
            for source, source_records in source_batches:
                evidence_rows = []
                if supports_lineage:
                    evidence_rows = build_source_evidence([source])["rows"]
                persisted = self.store.persist_cleaned_keywords(
                    source_records, source_evidence_rows=evidence_rows,
                )
                persisted_source_evidence_ids.update(
                    persisted.get("source_evidence_ids", ())
                )
                persisted_records.extend(persisted["records"])
                keyword_id_map.update(persisted.get("id_remap", {}))
                skipped += persisted["skipped_bing_updates"]
            records = persisted_records

            bing_evidence_rows = []
            if supports_lineage and bing_sources:
                bing_evidence_rows = build_source_evidence(
                    bing_sources, bing_updates=bing_updates,
                )["rows"]
            if bing_updates or bing_evidence_rows:
                bing_result = self.store.persist_cleaned_keywords(
                    [], bing_updates=bing_updates,
                    source_evidence_rows=bing_evidence_rows,
                )
                persisted_source_evidence_ids.update(
                    bing_result.get("source_evidence_ids", ())
                )
                keyword_id_map.update(bing_result.get("id_remap", {}))
                skipped += bing_result["skipped_bing_updates"]
        else:
            # The legacy SQLite path keeps its existing single-write behavior until
            # the reconciled migration enables PostgreSQL as the default runtime.
            persisted = self.store.persist_cleaned_keywords(
                records, rejected=rejected, bing_updates=bing_updates,
            )
            records = persisted["records"]
            keyword_id_map.update(persisted.get("id_remap", {}))
            skipped += persisted["skipped_bing_updates"]
        if recovery_from_snapshot:
            persisted_keywords = self.store.load_keywords_for_fetch()
            records = persisted_keywords.get("records", [])
        source_keyword_ids = tuple(record["id"] for record in records)
        if recovery_from_snapshot:
            # Recover records through the snapshot's durable evidence links. The
            # manifest intentionally stores metadata only, never provider payloads.
            analysis_records = []
            manifest_sources = [source for source in sources
                                if source.get("source_id") == WIKIMEDIA_SOURCE_ID
                                and source.get("status") in {"SUCCESS", "PARTIAL"}]
            snapshot_reader = getattr(self.store, "fetch_snapshot_keyword_records", None)
            if callable(snapshot_reader):
                analysis_records = snapshot_reader(fetch_id, source_id=WIKIMEDIA_SOURCE_ID)
            else:
                # SQLite has no source-evidence lineage tables. Its normalized
                # evidence carries the provider collection instant, allowing an
                # exact snapshot scoped recovery without reusing older rows.
                fetched_instants = set()
                status_by_instant = {}
                for source in manifest_sources:
                    coverage = source.get("coverage")
                    coverage = coverage if isinstance(coverage, dict) else {}
                    instant = coverage.get("fetched_at") or coverage.get("cache_fetched_at")
                    if isinstance(instant, str):
                        fetched_instants.add(instant)
                        status_by_instant[instant] = source.get("status", "SUCCESS")
                snapshot_instant = snapshot.get("fetched_at") if isinstance(snapshot, dict) else None
                if isinstance(snapshot_instant, str):
                    fetched_instants.add(snapshot_instant)
                    for source in manifest_sources:
                        status_by_instant.setdefault(snapshot_instant, source.get("status", "SUCCESS"))
                for row in records:
                    if row.get("source") != WIKIMEDIA_SOURCE_ID:
                        continue
                    try:
                        evidence = json.loads(row.get("evidence") or "{}")
                    except (TypeError, ValueError):
                        continue
                    instant = evidence.get("fetched_at") if isinstance(evidence, dict) else None
                    if instant not in fetched_instants:
                        continue
                    analysis_records.append({**row, "evidence": json.dumps({
                        **evidence, "snapshot_status": status_by_instant[instant],
                    }, ensure_ascii=False, sort_keys=True)})
        else:
            analysis_records = (
                [record for _, batch in source_batches for record in batch]
                if incremental_persistence else records
            )
        # Entity context is enriched only on a successful provider update. Organize/replay
        # operations consume persisted context and never trigger a new provider request.
        if (sources and not recovery_from_snapshot
                and self.entity_context_resolver is not None and not cached_context_only
                and not fetch_id.startswith(("organize-", "organize-cache-"))):
            try:
                contexts = self.entity_context_resolver.enrich(records)
                if isinstance(contexts, dict):
                    entity_context_rows = [context.as_row() for context in contexts.values()
                                           if callable(getattr(context, "as_row", None))]
            except Exception:
                # Context enrichment is optional evidence; provider Fetch and analysis continue.
                pass
        self._update_job(fetch_id, stage="ANALYZING_SEMANTIC_MEANING",
                         skipped=skipped + policy_excluded)
        mark_phase("ingestion")
        begin_phase("snapshot")
        if sources and not recovery_from_snapshot and not fetch_id.startswith("organize-"):
            self._persist_dataset_snapshot(
                fetch_id, sources, records, available, skipped, policy_excluded,
                bing_updates=bing_updates, entity_context_rows=entity_context_rows,
                keyword_id_map=keyword_id_map,
                persisted_source_evidence_ids=persisted_source_evidence_ids,
            )
        mark_phase("snapshot")
        if sources and not records and not fetch_id.startswith("organize-"):
            # A failed or empty source response is still an auditable snapshot,
            # but it must not replay analysis and rewrite timestamps or results
            # for the existing keyword ledger.
            self.store.complete_empty_fetch(fetch_id, {
                "stage": "COMPLETED", "status": "COMPLETED", "available": available,
                "processed": 0, "assigned": 0, "unassigned": 0, "created_collections": 0,
                "suggestions": 0, "skipped": skipped + policy_excluded,
                "cached_embeddings": 0, "inferred_embeddings": 0,
            })
            return {
                "fetch_id": fetch_id, "status": "COMPLETED", "available": available,
                "processed": 0, "assigned": 0, "unassigned": 0,
                "created_collections": 0, "suggestions": 0,
                "skipped": skipped + policy_excluded,
            }
        begin_phase("algorithm_analysis")
        if type(analysis_cursor) is not int or analysis_cursor < 0:
            analysis_cursor = 0
        self._update_job(
            fetch_id, stage=COLLECTION_ANALYSIS_BATCH_STAGE,
            processed=analysis_cursor,
        )
        analysis = self._analyze_persisted_keywords(
            analysis_records, sources=sources, cache_only=cached_context_only,
            max_new_keywords=COLLECTION_ANALYSIS_BATCH_SIZE,
            analysis_cursor=analysis_cursor,
            analysis_batch_size=COLLECTION_ANALYSIS_BATCH_SIZE,
        )
        mark_phase("algorithm_analysis")
        processed = analysis.get("analysis_cursor", analysis_cursor)
        eligible_analysis = analysis.get("analysis_candidate_count", processed)
        more_analysis = processed < eligible_analysis
        if more_analysis:
            self._update_job(
                fetch_id, stage=COLLECTION_ANALYSIS_BATCH_CONTINUATION_STAGE,
                eligible=eligible_analysis, processed=processed,
            )
            return {
                "fetch_id": fetch_id, "status": "PROCESSING",
                "stage": COLLECTION_ANALYSIS_BATCH_CONTINUATION_STAGE,
                "eligible": eligible_analysis,
                "processed": processed,
                "continuation_required": True,
                "algorithms": analysis,
            }
        if analysis.get("analysis_status") == "IN_PROGRESS":
            analysis["analysis_status"] = "COMPLETED"
        self.store.update_fetch_algorithm_status(
            fetch_id, analysis.get("analysis_status", "UNKNOWN"),
        )
        begin_phase("google_trends_analysis")
        trends_analysis = self._analyze_google_trends_keywords(
            records, sources=sources, cache_only=cached_context_only,
            processing_grants=processing_grants,
            keyword_id_map=keyword_id_map,
            persisted_source_evidence_ids=persisted_source_evidence_ids,
        )
        if trends_analysis.get("analysis_status") not in {
                "NO_COMPATIBLE_SOURCE_INPUT", "CACHE_ONLY"}:
            analysis.setdefault("source_profiles", {})["google_trends_us_en_24h"] = trends_analysis
        mark_phase("google_trends_analysis")
        # The source response can be capped or paginated. Classification operates on every
        # eligible persisted keyword still awaiting a decision, not only this response or UI page.
        begin_phase("load_classification_inputs")
        loaded_keywords = self.store.load_keywords_for_fetch(
            source_keyword_ids if (google_only_live_fetch or resume_model_unavailable
                                   or fetch_id.startswith("organize-")) else None,
        )
        records = loaded_keywords["records"]
        eligible = loaded_keywords["eligible"]
        if self.entity_context_resolver is not None:
            contexts = self.entity_context_resolver.cached(record["id"] for record in records)
            for record in records:
                context = contexts.get(record["id"])
                if context is not None:
                    record["entity_type"] = context.entity_type
                    record["entity_description"] = context.description
                    record["entity_id"] = context.entity_id
                    record["entity_category_ids"] = context.category_ids
                    record["entity_occupations"] = context.occupations
                    record["entity_instance_types"] = context.instance_types
                    record["entity_source_url"] = context.source_url
                    record["entity_context_method"] = context.method
                    record["entity_context_status"] = context.status
                    record["entity_context_captured_at"] = context.captured_at
                    record["page_namespace"] = context.page_namespace
                    record["page_is_disambiguation"] = context.is_disambiguation
                    record["page_is_main_page"] = context.is_main_page
                    record["page_is_main_page_known"] = context.is_main_page_known
                    record["redirected_from"] = context.redirected_from
                    record["page_language"] = context.page_language
        excluded_records = loaded_keywords["excluded_records"]
        classification_records = [*records, *excluded_records]
        if self.entity_context_resolver is not None and excluded_records:
            excluded_contexts = self.entity_context_resolver.cached(row["id"] for row in excluded_records)
            for record in excluded_records:
                context = excluded_contexts.get(record["id"])
                if context is not None:
                    record.update(entity_type=context.entity_type, entity_description=context.description,
                        entity_id=context.entity_id, entity_category_ids=context.category_ids,
                        entity_occupations=context.occupations, entity_instance_types=context.instance_types,
                        entity_source_url=context.source_url, entity_context_method=context.method,
                        entity_context_status=context.status, page_namespace=context.page_namespace,
                        page_is_disambiguation=context.is_disambiguation,
                        page_is_main_page=context.is_main_page,
                        page_is_main_page_known=context.is_main_page_known,
                        redirected_from=context.redirected_from, page_language=context.page_language)
        from app.taxonomy.classifier import classification_input_digest, classify_contextual
        classified_at = now()
        classification_reader = getattr(self.store, "load_classification_results", None)
        stored_classifications = (
            classification_reader([record["id"] for record in classification_records])
            if callable(classification_reader) else {}
        )
        mark_phase("load_classification_inputs")
        begin_phase("classify_and_persist")
        classifications_to_persist = []
        for record in classification_records:
            context = {
                "entity_type": record.get("entity_type", "unknown"),
                "entity_id": record.get("entity_id"),
                "description": record.get("entity_description", ""),
                "occupations": record.get("entity_occupations", ()),
                "instance_types": record.get("entity_instance_types", ()),
                "category_ids": record.get("entity_category_ids", ()),
                "source_url": record.get("entity_source_url", ""),
                "method": record.get("entity_context_method", ""),
                "status": record.get("entity_context_status", ""),
                "page_namespace": record.get("page_namespace"),
                "is_disambiguation": record.get("page_is_disambiguation", False),
                "is_main_page": record.get("page_is_main_page"),
                "is_main_page_known": record.get("page_is_main_page_known", False),
                "redirected_from": record.get("redirected_from", ""),
                "page_language": record.get("page_language", ""),
            }
            input_digest = classification_input_digest(record, context)
            previous = stored_classifications.get(record["id"])
            if (input_digest is not None and isinstance(previous, dict)
                    and previous.get("input_digest") == input_digest
                    and isinstance(previous.get("result"), dict)
                    and isinstance(previous["result"].get("topic_category_ids"), list)):
                result = previous["result"]
            else:
                result = classify_contextual(record, context)
                result["classified_at"] = classified_at
                result["classification_input_digest"] = input_digest
                classifications_to_persist.append(record)
            record["classification_result"] = result
            if record.get("eligible", 1):
                record["entity_category_ids"] = tuple(result["topic_category_ids"])
        eligible = (
            self.store.persist_classifications(classifications_to_persist)
            if classifications_to_persist else loaded_keywords["eligible"]
        )
        mark_phase("classify_and_persist")
        begin_phase("taxonomy")
        initial_roots = [resolve_category(category_id) for category_id in INITIAL_TOPIC_ROOTS]
        ensure_roots = getattr(self.store, "ensure_category_collections", None)
        if callable(ensure_roots):
            roots = ensure_roots(initial_roots)
            if isinstance(roots, dict):
                category_collection_ids = {category.id: roots.get(category.id) for category in initial_roots}
            else:
                category_collection_ids = {
                    category.id: self.store.ensure_category_collection(category)
                    for category in initial_roots
                }
        else:
            category_collection_ids = {
                category.id: self.store.ensure_category_collection(category)
                for category in initial_roots
            }

        def ensure_taxonomy_path(item):
            if item.id in category_collection_ids:
                return category_collection_ids[item.id]
            if item.parent_id:
                parent = resolve_category(item.parent_id)
                parent_collection_id = ensure_taxonomy_path(parent)
                if parent_collection_id is None:
                    category_collection_ids[item.id] = None
                    return None
                result = self.store.ensure_category_collection(item, parent_id=parent_collection_id)
            else:
                result = self.store.ensure_category_collection(item)
            category_collection_ids[item.id] = result
            return result

        for category_id in sorted({category for record in records
                                   for category in record.get("entity_category_ids", ())}):
            ensure_taxonomy_path(resolve_category(category_id))
        for record in records:
            record["category_collection_ids"] = tuple(
                category_collection_ids[category_id]
                for category_id in record.get("entity_category_ids", ())
                if category_collection_ids.get(category_id)
            )
        taxonomy_assignments = []
        for record in records:
            if record.get("classification_result", {}).get("classification_status") == "INELIGIBLE":
                continue
            for category_collection_id in record.get("category_collection_ids", ()):
                taxonomy_assignments.append((
                    category_collection_id, record["id"],
                    f"Verified entity context: {record.get('entity_type', 'unknown')}; "
                    f"taxonomy category {record.get('entity_category_ids', ())}",
                ))
        if taxonomy_assignments:
            self.store.add_taxonomy_memberships_if_allowed(taxonomy_assignments)

        mark_phase("taxonomy")
        classifiable_records, policy_restricted_keyword_count = self._ai_candidate_scope(
            records, self.ai_engine,
        )
        candidate_ids = [record["id"] for record in classifiable_records]
        try:
            persisted_policy_count = self.store.set_fetch_ai_policy_restricted_count(
                fetch_id, policy_restricted_keyword_count,
            )
            if not persisted_policy_count:
                raise RuntimeError("policy restriction count was not persisted")
        except Exception:
            return self._model_unavailable_result(
                fetch_id, available=available, skipped=skipped,
                policy_excluded=policy_excluded, eligible=eligible,
                unassigned=len(records), error_code="AI_STORAGE_UNAVAILABLE", algorithms=analysis,
            )
        if self.ai_engine is None:
            return self._model_unavailable_result(
                fetch_id, available=available, skipped=skipped,
                policy_excluded=policy_excluded, eligible=eligible,
                unassigned=len(records), error_code="AI_DISABLED", algorithms=analysis,
            )
        if (candidate_ids and (cache_only_fetch or (
                not self.fetch_model_inference_enabled
                and getattr(self.store, "supports_incremental_fetch_persistence", False)))):
            return self._model_unavailable_result(
                fetch_id, available=available, skipped=skipped,
                policy_excluded=policy_excluded, eligible=eligible,
                unassigned=len(records), error_code="MODEL_INFERENCE_DEFERRED", algorithms=analysis,
            )
        self._update_job(fetch_id, stage="MATCHING_EXISTING_COLLECTIONS", eligible=eligible,
                         processed=len(records))
        begin_phase("ai_classification")
        candidate_ids = list(dict.fromkeys(candidate_ids))
        stable_job_id = "ai_" + uuid.uuid5(
            uuid.NAMESPACE_URL, f"trendscout-fetch:{fetch_id}:adaptive-v1",
        ).hex
        ai_work = [(stable_job_id, candidate_ids)] if candidate_ids else []
        if ai_work:
            try:
                persisted = self.store.persist_fetch_ai_jobs(fetch_id, [
                    {"job_id": job_id, "keyword_ids": batch_ids}
                    for job_id, batch_ids in ai_work
                ])
                if not persisted:
                    raise RuntimeError("Fetch AI work could not be persisted")
            except Exception:
                unavailable = self._model_unavailable_result(
                    fetch_id, available=available, skipped=skipped,
                    policy_excluded=policy_excluded, eligible=eligible,
                    unassigned=len(records), error_code="AI_STORAGE_UNAVAILABLE",
                    algorithms=analysis,
                )
                unavailable["ai_job_ids"] = [job_id for job_id, _ in ai_work]
                return unavailable
        mark_phase("ai_classification")
        return self.resume_fetch_ai_batch(fetch_id)

    def resume_fetch_ai_batch(self, fetch_id):
        """Run one persisted AI batch, then expose an explicit continuation checkpoint."""
        if self.ai_engine is None:
            return {"fetch_id": fetch_id, "status": "MODEL_UNAVAILABLE",
                    "error_code": "AI_DISABLED"}
        row, _created = self.store.collection_job(fetch_id)
        if row is None:
            return {"fetch_id": fetch_id, "status": "FAILED",
                    "error_code": "FETCH_COLLECTION_JOB_NOT_FOUND"}
        job = dict(row)
        entries = job.get("ai_jobs", [])
        if isinstance(entries, str):
            try:
                entries = json.loads(entries)
            except (TypeError, ValueError):
                entries = []
        if not isinstance(entries, list):
            entries = []
        if len(entries) > 1:
            active = next((item for item in entries if isinstance(item, dict)
                           and isinstance(item.get("job_id"), str)
                           and item.get("status") not in {"COMPLETED", "INVALID_OUTPUT"}), None)
            if active is not None:
                try:
                    active_state = self.ai_engine.get_job(active["job_id"])
                except Exception:
                    return {"fetch_id": fetch_id, "status": "MODEL_UNAVAILABLE",
                            "error_code": "AI_STORAGE_UNAVAILABLE"}
                if (isinstance(active_state, dict) and active_state.get("status") == "RUNNING"
                        and active_state.get("can_resume") is not True):
                    active["status"] = "RUNNING"
                    active["processed"] = max(0, active_state.get("processed", 0))
                    self.store.update_fetch_job(fetch_id, {"ai_jobs": entries})
                    self._update_job(fetch_id, status="PROCESSING", stage="CLASSIFYING_AI_WAITING",
                                     processed=active["processed"])
                    return {"fetch_id": fetch_id, "status": "PROCESSING",
                            "stage": "CLASSIFYING_AI_WAITING", "continuation_required": False,
                            "processed": active["processed"], "ai_job_ids": [active["job_id"]]}
            keyword_ids = list(dict.fromkeys(
                identifier for item in entries if isinstance(item, dict)
                and isinstance(item.get("keyword_ids"), list)
                for identifier in item["keyword_ids"] if isinstance(identifier, str)
            ))
            if keyword_ids:
                superseded_ids = {
                    item["job_id"] for item in entries if isinstance(item, dict)
                    and isinstance(item.get("job_id"), str)
                }
                for item in entries:
                    if isinstance(item, dict) and isinstance(item.get("superseded_job_ids"), list):
                        superseded_ids.update(identifier for identifier in item["superseded_job_ids"]
                                              if isinstance(identifier, str))
                consolidated_id = "ai_" + uuid.uuid5(
                    uuid.NAMESPACE_URL, f"trendscout-fetch:{fetch_id}:adaptive-v1",
                ).hex
                superseded_ids.discard(consolidated_id)
                entries = [{"job_id": consolidated_id, "keyword_ids": keyword_ids,
                            "superseded_job_ids": sorted(superseded_ids)}]
                try:
                    self.store.update_fetch_job(fetch_id, {"ai_jobs": entries})
                except Exception:
                    return {"fetch_id": fetch_id, "status": "MODEL_UNAVAILABLE",
                            "error_code": "AI_STORAGE_UNAVAILABLE"}
        # AI classification persistence reconciles at most 200 keywords in one
        # transaction. Older recovery manifests can contain one adaptive job
        # spanning the entire dataset, so split that job into durable children
        # before handing it to the engine. Classification cache keys are
        # independent of job IDs, allowing completed model outputs to be reused.
        if len(entries) == 1:
            oversized = entries[0]
            oversized_ids = oversized.get("keyword_ids") if isinstance(oversized, dict) else None
            if isinstance(oversized_ids, list) and len(oversized_ids) > 200:
                prior_ids = {oversized["job_id"]}
                prior_ids.update(value for value in oversized.get("superseded_job_ids", [])
                                 if isinstance(value, str))
                split_entries = []
                for offset in range(0, len(oversized_ids), 200):
                    chunk = oversized_ids[offset:offset + 200]
                    child_id = "ai_" + uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"trendscout-fetch:{fetch_id}:adaptive-v2:{offset}:"
                        + hashlib.sha256("\n".join(chunk).encode("utf-8")).hexdigest(),
                    ).hex
                    child = {"job_id": child_id, "keyword_ids": chunk}
                    if offset == 0:
                        child["superseded_job_ids"] = sorted(prior_ids - {child_id})
                    split_entries.append(child)
                entries = split_entries
                try:
                    self.store.update_fetch_job(fetch_id, {"ai_jobs": entries})
                except Exception:
                    return {"fetch_id": fetch_id, "status": "MODEL_UNAVAILABLE",
                            "error_code": "AI_STORAGE_UNAVAILABLE"}
        transfer_check = getattr(self.ai_engine, "can_classify_item", None)
        restricted_count = job.get("policy_restricted_keyword_count", 0)
        if callable(transfer_check) and restricted_count == 0 and entries:
            try:
                stored = self.store.load_keywords_for_fetch()
                source_status = {item["id"]: bool(transfer_check(item))
                                 for item in stored.get("records", [])
                                 if isinstance(item, dict) and isinstance(item.get("id"), str)}
                planned_ids = {identifier for entry in entries if isinstance(entry, dict)
                               and isinstance(entry.get("keyword_ids"), list)
                               for identifier in entry["keyword_ids"] if isinstance(identifier, str)}
                restricted_ids = {identifier for identifier in planned_ids
                                  if identifier in source_status and not source_status[identifier]}
                if restricted_ids:
                    entries = [entry for entry in entries if isinstance(entry, dict)
                               and any(identifier not in source_status or source_status[identifier]
                                       for identifier in entry.get("keyword_ids", []))]
                    self.store.update_fetch_job(fetch_id, {"ai_jobs": entries})
                    if not self.store.set_fetch_ai_policy_restricted_count(
                            fetch_id, len(restricted_ids)):
                        raise RuntimeError("policy restriction count was not persisted")
                    job["policy_restricted_keyword_count"] = len(restricted_ids)
            except Exception:
                return {"fetch_id": fetch_id, "status": "MODEL_UNAVAILABLE",
                        "error_code": "AI_STORAGE_UNAVAILABLE"}
        ids = [item["job_id"] for item in entries
               if isinstance(item, dict) and isinstance(item.get("job_id"), str)]

        def has_pending_sibling(job_id):
            return any(isinstance(candidate, dict)
                       and isinstance(candidate.get("job_id"), str)
                       and candidate.get("job_id") != job_id
                       and candidate.get("status") not in {"COMPLETED", "INVALID_OUTPUT"}
                       for candidate in entries)

        engine = self.ai_engine
        processed = 0
        for item in entries:
            if (not isinstance(item, dict) or not isinstance(item.get("job_id"), str)
                    or not isinstance(item.get("keyword_ids"), list)):
                continue
            if item.get("status") == "COMPLETED":
                count = item.get("processed", 0)
                processed += count if type(count) is int and count >= 0 else 0
                continue
            job_id = item["job_id"]
            try:
                state = engine.get_job(job_id)
                if _invalid_output_retry_exhausted(state):
                    item["status"] = "INVALID_OUTPUT"
                    item["processed"] = max(0, state.get("processed", 0))
                    item["error_code"] = "AI_INVALID_OUTPUT"
                    self.store.update_fetch_job(fetch_id, {"ai_jobs": entries})
                    if has_pending_sibling(job_id):
                        processed += item["processed"]
                        continue
                    result = {"job_id": job_id, "status": "INVALID_OUTPUT",
                              "error_code": "AI_INVALID_OUTPUT",
                              "processed": max(0, state.get("processed", 0))}
                elif isinstance(state, dict) and state.get("status") == "COMPLETED":
                    item["status"] = "COMPLETED"
                    item["processed"] = max(0, state.get("processed", 0))
                    item.pop("error_code", None)
                    item["created_collection_ids"] = _created_collection_ids(state)
                    self.store.update_fetch_job(fetch_id, {"ai_jobs": entries})
                    processed += item["processed"]
                    continue
                elif (isinstance(state, dict) and state.get("status") == "RUNNING"
                        and state.get("can_resume") is not True):
                    item["status"] = "RUNNING"
                    item["processed"] = max(0, state.get("processed", 0))
                    self.store.update_fetch_job(fetch_id, {"ai_jobs": entries})
                    processed += item["processed"]
                    self._update_job(fetch_id, status="PROCESSING", stage="CLASSIFYING_AI_WAITING",
                                     processed=processed)
                    return {"fetch_id": fetch_id, "status": "PROCESSING",
                            "stage": "CLASSIFYING_AI_WAITING", "continuation_required": False,
                            "processed": processed, "ai_job_ids": ids}
                elif (isinstance(state, dict) and state.get("status") == "INVALID_OUTPUT"
                      and has_pending_sibling(job_id)):
                    item["status"] = "INVALID_OUTPUT"
                    item["processed"] = max(0, state.get("processed", 0))
                    item["error_code"] = "AI_INVALID_OUTPUT"
                    self.store.update_fetch_job(fetch_id, {"ai_jobs": entries})
                    processed += item["processed"]
                    continue
                elif not _invalid_output_retry_exhausted(state):
                    result = (engine.resume_job(self.store, job_id) if isinstance(state, dict)
                              else engine.classify_keyword_ids(
                                  self.store, item["keyword_ids"], job_id=job_id, automatic=True,
                              ))
            except Exception:
                result = {"job_id": job_id, "status": "DEFERRED",
                          "error_code": "AI_STORAGE_UNAVAILABLE"}
            if result.get("status") == "COMPLETED":
                # Keep the cursor in PostgreSQL so later requests never need to
                # re-read every completed provider job to find the next batch.
                item["status"] = "COMPLETED"
                item["processed"] = max(0, result.get("processed", 0))
                item.pop("error_code", None)
                item["created_collection_ids"] = _created_collection_ids(result)
                self.store.update_fetch_job(fetch_id, {"ai_jobs": entries})
                processed += item["processed"]
                remaining = any(
                    isinstance(candidate, dict)
                    and isinstance(candidate.get("job_id"), str)
                    and candidate.get("status") not in {"COMPLETED", "INVALID_OUTPUT"}
                    for candidate in entries
                )
                if remaining:
                    self._update_job(fetch_id, status="PROCESSING", stage="CLASSIFYING_AI_CONTINUATION",
                                     processed=processed, error_code=None)
                    return {"fetch_id": fetch_id, "status": "PROCESSING",
                            "stage": "CLASSIFYING_AI_CONTINUATION", "continuation_required": True,
                            "processed": processed, "ai_job_ids": ids}
                continue
            error_code = result.get("error_code") or "AI_MODEL_UNAVAILABLE"
            if result.get("status") == "RUNNING" or result.get("retry_at"):
                item["status"] = "RUNNING"
                item["processed"] = max(0, result.get("processed", 0))
                self.store.update_fetch_job(fetch_id, {"ai_jobs": entries})
                processed += item["processed"]
                self._update_job(fetch_id, status="PROCESSING", stage="CLASSIFYING_AI_WAITING",
                                 processed=processed, error_code=error_code)
                return {"fetch_id": fetch_id, "status": "PROCESSING",
                        "stage": "CLASSIFYING_AI_WAITING", "continuation_required": False,
                        "processed": processed, "ai_job_ids": ids, "error_code": error_code,
                        "retry_at": result.get("retry_at")}
            # Keep the parent Fetch cursor aligned with durable partial progress
            # even when a later AI batch fails validation or becomes unavailable.
            item["status"] = result.get("status") or "INVALID_OUTPUT"
            item["processed"] = max(0, result.get("processed", 0))
            item["error_code"] = error_code
            self.store.update_fetch_job(fetch_id, {"ai_jobs": entries})
            processed += item["processed"]
            if error_code == "AI_INVALID_OUTPUT" and has_pending_sibling(job_id):
                self._update_job(fetch_id, status="PROCESSING",
                                 stage="CLASSIFYING_AI_CONTINUATION", processed=processed,
                                 error_code=error_code)
                return {"fetch_id": fetch_id, "status": "PROCESSING",
                        "stage": "CLASSIFYING_AI_CONTINUATION", "continuation_required": True,
                        "processed": processed, "error_code": error_code,
                        "ai_job_ids": ids}
            self._model_unavailable_result(
                fetch_id, available=job.get("available", 0),
                skipped=job.get("skipped", 0), policy_excluded=0,
                eligible=job.get("eligible", 0), unassigned=self._unassigned_count(),
                error_code=error_code,
                algorithms={"analysis_status": job.get("algorithm_processing_status", "UNKNOWN")},
            )
            self._update_job(fetch_id, status="MODEL_UNAVAILABLE", stage="MODEL_UNAVAILABLE",
                             processed=processed, error_code=error_code)
            return {"fetch_id": fetch_id, "status": "MODEL_UNAVAILABLE",
                    "stage": "MODEL_UNAVAILABLE", "error_code": error_code,
                    "processed": processed,
                    "ai_job_ids": ids}

        if any(isinstance(item, dict) and isinstance(item.get("job_id"), str)
               and item.get("status") not in {"COMPLETED", "INVALID_OUTPUT"}
               for item in entries):
            self._update_job(fetch_id, status="PROCESSING", stage="CLASSIFYING_AI_CONTINUATION",
                             processed=processed, error_code=None)
            return {"fetch_id": fetch_id, "status": "PROCESSING",
                    "stage": "CLASSIFYING_AI_CONTINUATION", "continuation_required": True,
                    "processed": processed, "ai_job_ids": ids}

        invalid_items = [item for item in entries if isinstance(item, dict)
                         and item.get("status") == "INVALID_OUTPUT"]
        if invalid_items:
            error_code = "AI_INVALID_OUTPUT"
            self._model_unavailable_result(
                fetch_id, available=job.get("available", 0),
                skipped=job.get("skipped", 0), policy_excluded=0,
                eligible=job.get("eligible", 0), unassigned=self._unassigned_count(),
                error_code=error_code,
                algorithms={"analysis_status": job.get("algorithm_processing_status", "UNKNOWN")},
            )
            self._update_job(fetch_id, status="MODEL_UNAVAILABLE", stage="MODEL_UNAVAILABLE",
                             processed=processed, error_code=error_code)
            return {"fetch_id": fetch_id, "status": "MODEL_UNAVAILABLE",
                    "stage": "MODEL_UNAVAILABLE", "error_code": error_code,
                    "processed": processed, "ai_job_ids": ids}

        assigned = self.store.count_ai_assigned_keywords()
        unassigned = self._unassigned_count()
        restricted = job.get("policy_restricted_keyword_count", 0)
        restricted = restricted if type(restricted) is int and restricted >= 0 else 0
        ai_status = "PARTIAL_POLICY_RESTRICTED" if restricted else "COMPLETED"
        self.store.complete_fetch_dataset_snapshot(
            fetch_id, algorithm_processing_status=job.get("algorithm_processing_status") or "UNKNOWN",
            ai_classification_status=ai_status,
            policy_restricted_keyword_count=restricted,
        )
        created_collection_ids = {
            collection_id for item in entries if isinstance(item, dict)
            for collection_id in _created_collection_ids(item)
        }
        self._update_job(fetch_id, status="COMPLETED", stage="COMPLETED",
                         processed=processed, assigned=assigned, unassigned=unassigned,
                         created_collections=len(created_collection_ids), error_code=None)
        return {"fetch_id": fetch_id, "status": "COMPLETED", "processed": processed,
                "assigned": assigned, "unassigned": unassigned,
                "policy_restricted_keyword_count": restricted, "ai_job_ids": ids}

    def _update_job(self, fetch_id, **values):
        allowed = {"status", "stage", "available", "eligible", "processed", "assigned", "unassigned",
                   "created_collections", "suggestions", "skipped", "cached_embeddings", "inferred_embeddings",
                   "membership_reconciliation_id", "error_code"}
        changes = {key: value for key, value in values.items() if key in allowed}
        self.store.update_fetch_job(fetch_id, changes)

    def _persist_dataset_snapshot(self, fetch_id, sources, records, available, skipped,
                                  policy_excluded=0, *, bing_updates=(), entity_context_rows=(),
                                  keyword_id_map=None, persisted_source_evidence_ids=()):
        manifests, flags, modes = [], [], set()
        provider_count = 0
        for source_index, source in enumerate(sources):
            raw_records = source.get("records", []) if isinstance(source.get("records"), list) else []
            status = source.get("status", "SUCCESS")
            declared = source.get("record_count")
            if type(declared) is not int or declared < len(raw_records):
                declared = len(raw_records)
            provider_count += declared
            if source.get("data_mode"):
                modes.add(source["data_mode"])
            if status != "SUCCESS":
                flags.append(f"{source.get('source_id', 'UNKNOWN')}_{status}")
            if declared > len(raw_records):
                flags.append(f"{source.get('source_id', 'UNKNOWN')}_RECORDS_OMITTED")
            source_flags = source.get("quality_flags")
            if isinstance(source_flags, list):
                flags.extend(str(value) for value in source_flags)
            elif source_flags:
                flags.append(str(source_flags))
            manifest = {key: source.get(key) for key in (
                "source_id", "status", "data_mode", "delivery_state", "coverage",
                "quality_flags", "error_code", "retry_after_seconds",
            ) if source.get(key) is not None}
            manifest["source_input_digest"] = source_input_digest(
                manifest.get("source_id") if isinstance(manifest.get("source_id"), str)
                else f"UNKNOWN_{source_index}", source
            )
            manifest["source_input_digest_version"] = COLLECTION_INPUT_DIGEST_VERSION
            # Keep source-level counts so a later targeted deletion can redact one
            # provider from mixed Fetch history without guessing aggregate totals.
            manifest["record_count"] = declared
            manifest["received_record_count"] = len(raw_records)
            manifests.append(manifest)
        if skipped:
            flags.append("CLEANING_REJECTIONS")
        if policy_excluded:
            flags.append("YOUTUBE_KEYWORD_EXTRACTION_DISABLED")
        source_evidence_rows = None
        if getattr(self.store, "supports_source_evidence_lineage", False):
            lineage = build_source_evidence(
                sources, bing_updates=bing_updates, entity_context_rows=entity_context_rows,
            )
            source_evidence_rows = remap_source_evidence_keyword_ids(
                lineage["rows"], keyword_id_map,
            )
            if lineage["untracked_record_count"]:
                flags.append("SOURCE_EVIDENCE_LINEAGE_INCOMPLETE")
        dates, fetched = [], []
        for record in records:
            try:
                evidence = json.loads(record["evidence"])
                if evidence.get("observation_date"):
                    dates.append(evidence["observation_date"][:10])
                if evidence.get("fetched_at"):
                    fetched.append(evidence["fetched_at"])
            except (TypeError, ValueError):
                continue
        for source in sources:
            if not isinstance(source, dict) or source.get("status") not in {"SUCCESS", "PARTIAL"}:
                continue
            coverage = source.get("coverage")
            if not isinstance(coverage, dict):
                continue
            source_fetched_at = coverage.get("fetched_at")
            if not isinstance(source_fetched_at, str):
                source_fetched_at = coverage.get("cache_fetched_at")
            if not isinstance(source_fetched_at, str) or len(source_fetched_at) > 64:
                continue
            try:
                timestamp = datetime.fromisoformat(source_fetched_at.replace("Z", "+00:00"))
            except ValueError:
                continue
            if timestamp.tzinfo is not None and timestamp.utcoffset() is not None:
                fetched.append(timestamp.astimezone(timezone.utc).isoformat())
        snapshot = {
            "status": ("FAILED" if sources and all(
                source.get("status") not in {"SUCCESS", "PARTIAL"} for source in sources
            ) else "PARTIAL" if flags else "COMPLETED"),
            "data_mode": next(iter(modes)) if len(modes) == 1 else "MIXED" if modes else "UNKNOWN",
            "source_manifest": manifests,
            "provider_record_count": provider_count,
            "received_record_count": available,
            "retained_keyword_count": len(records),
            "rejected_record_count": skipped,
            "observation_start": min(dates) if dates else None,
            "observation_end": max(dates) if dates else None,
            "fetched_at": max(fetched) if fetched else None,
            "quality_flags": sorted(set(flags)),
            "processing_status": "PROCESSING",
            "source_ingestion_status": (
                "COMPLETED" if sources and all(
                    source.get("status") == "SUCCESS" for source in sources
                ) else "PARTIAL" if any(
                    source.get("status") in {"SUCCESS", "PARTIAL"} for source in sources
                ) else "FAILED"
            ),
            "materialization_status": "COMPLETED",
            "algorithm_processing_status": "PENDING",
            "ai_classification_status": "PENDING",
            "created_at": now(),
        }
        if source_evidence_rows is not None:
            snapshot["source_evidence_rows"] = source_evidence_rows
            if persisted_source_evidence_ids and not entity_context_rows:
                snapshot["source_evidence_ids_already_persisted"] = frozenset(
                    row["id"] for row in source_evidence_rows
                    if isinstance(row, dict)
                    and row.get("id") in persisted_source_evidence_ids
                )
        self.store.persist_dataset_snapshot(fetch_id, **snapshot)

    def analyze_retained_live_keywords(self, fetch_id, sources):
        """Reanalyze retained PostgreSQL keyword evidence without source payloads."""
        from app.retention.source_policy import retained_live_wikimedia_evidence_status
        from app.sources.catalog import WIKIMEDIA_SOURCE_ID

        dataset = self.store.latest_dataset()
        if (not isinstance(dataset, dict) or dataset.get("dataset_id") != fetch_id
                or dataset.get("data_mode") != "LIVE"):
            return {"analysis_status": "DATASET_SCOPE_MISMATCH", "eligible_keywords": 0,
                    "executed_keywords": 0, "persisted_algorithms": 0}

        source = next((item for item in sources if isinstance(item, dict)
                       and item.get("source_id") == WIKIMEDIA_SOURCE_ID), None)
        if source is None:
            manifest = dataset.get("source_manifest")
            source = next((item for item in manifest if isinstance(item, dict)
                           and item.get("source_id") == WIKIMEDIA_SOURCE_ID), None) \
                if isinstance(manifest, list) else None
        evidence_status = retained_live_wikimedia_evidence_status(source)
        if evidence_status not in {"CURRENT", "REQUIRES_RECORD_VALIDATION"}:
            return {"analysis_status": ("NO_VALID_OBSERVATIONS"
                                        if evidence_status in {"EXPIRED", "INVALID"}
                                        else "CACHE_ONLY"),
                    "evidence_state": evidence_status, "eligible_keywords": 0,
                    "executed_keywords": 0, "persisted_algorithms": 0}

        loaded = self.store.load_keywords_for_fetch()
        records = [record for record in loaded.get("records", [])
                   if isinstance(record, dict) and record.get("source") == WIKIMEDIA_SOURCE_ID]
        if not records:
            return {"analysis_status": "NO_COMPATIBLE_SOURCE_INPUT", "eligible_keywords": 0,
                    "executed_keywords": 0, "persisted_algorithms": 0}

        analysis = self._analyze_persisted_keywords(
            records, sources=[source], cache_only=True,
        )
        status = analysis.get("analysis_status", "UNKNOWN")
        available = dataset.get("provider_record_count")
        skipped = dataset.get("rejected_record_count")
        eligible = dataset.get("eligible_keyword_count")
        self.store.mark_fetch_model_unavailable(
            fetch_id,
            available=available if type(available) is int and available >= 0 else len(records),
            skipped=skipped if type(skipped) is int and skipped >= 0 else 0,
            eligible=eligible if type(eligible) is int and eligible >= 0 else len(records),
            cached_embeddings=0,
            inferred_embeddings=0,
            error_code="AI_DISABLED",
            algorithm_processing_status=status,
        )
        return analysis

    def _analyze_persisted_keywords(self, changed_records, *, sources=(), cache_only=False,
                                    max_new_keywords=None, analysis_cursor=0,
                                    analysis_batch_size=None):
        """Persist bounded Wikimedia observations and analyze only compatible inputs."""
        from datetime import timedelta

        from app.algorithms.catalog import persisted_keys_for_source
        from app.algorithms.contracts import (
            RESULT_CONTRACT_VERSION,
            AlgorithmInput,
            Observation,
            Scope,
        )
        from app.composition import algorithm_engine
        from app.sources.catalog import WIKIMEDIA_SOURCE_ID

        def collected_instant(value):
            if not isinstance(value, str) or len(value) > 64:
                return None
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                return None
            return parsed.astimezone(timezone.utc).isoformat()

        engine = algorithm_engine()
        if (max_new_keywords is not None
                and (type(max_new_keywords) is not int or not 1 <= max_new_keywords <= 500)):
            raise ValueError("algorithm batch size is outside the supported bound")
        if (type(analysis_cursor) is not int or analysis_cursor < 0
                or analysis_batch_size is not None
                and (type(analysis_batch_size) is not int
                     or not 1 <= analysis_batch_size <= 500)):
            raise ValueError("algorithm analysis cursor is outside the supported bound")
        registered_count = len(engine.registry.keys())
        if cache_only:
            evidence_states = [retained_live_wikimedia_evidence_status(source)
                               for source in sources]
            if not any(state in {"CURRENT", "REQUIRES_RECORD_VALIDATION"}
                       for state in evidence_states):
                invalid_state = next((state for state in ("EXPIRED", "INVALID")
                                      if state in evidence_states), None)
                return {"eligible_keywords": 0, "executed_keywords": 0, "unchanged_keywords": 0,
                        "recomputed_algorithms": 0, "registered_algorithms": registered_count,
                        "persisted_algorithms": 0,
                        "analysis_status": ("NO_VALID_OBSERVATIONS" if invalid_state
                                             else "CACHE_ONLY"),
                        "evidence_state": invalid_state or "CACHE_ONLY"}
        for source in sources:
            if source.get("source_id") != WIKIMEDIA_SOURCE_ID:
                continue
            coverage = source.get("coverage")
            coverage = coverage if isinstance(coverage, dict) else {}
            request_count = source.get("provider_request_count")
            if type(request_count) is not int or request_count < 0:
                request_count = coverage.get("provider_request_count")
            cached_request_count = coverage.get("cached_provider_request_count")
            cache_fetched_at = coverage.get("cache_fetched_at")
            retained_cached_live = (
                source.get("delivery_state") == "CACHED"
                and request_count == 0
                and type(cached_request_count) is int and cached_request_count > 0
                and isinstance(cache_fetched_at, str)
            )
            if (coverage.get("cache_only") is True
                    or source.get("delivery_state") in {"CACHE_REPLAY", "CACHE_ONLY"}
                    or (source.get("delivery_state") == "CACHED"
                        and (type(request_count) is not int or request_count <= 0)
                        and not retained_cached_live)
                    or (coverage.get("cache_fetched_at")
                        and request_count == 0 and not retained_cached_live)):
                return {"eligible_keywords": 0, "executed_keywords": 0, "unchanged_keywords": 0,
                        "recomputed_algorithms": 0, "registered_algorithms": registered_count,
                        "persisted_algorithms": 0, "analysis_status": "CACHE_ONLY"}
        source_records = [record for record in changed_records
                          if record.get("source") == WIKIMEDIA_SOURCE_ID]
        if not source_records:
            return {"eligible_keywords": 0, "executed_keywords": 0, "unchanged_keywords": 0,
                    "recomputed_algorithms": 0, "registered_algorithms": registered_count,
                    "persisted_algorithms": 0, "analysis_status": "NO_COMPATIBLE_SOURCE_INPUT"}

        metric, unit = "views_ceil", "approx_pageviews_upper_bound"
        source_collection_time = None
        for source in sources:
            if source.get("source_id") != WIKIMEDIA_SOURCE_ID:
                continue
            coverage = source.get("coverage")
            coverage = coverage if isinstance(coverage, dict) else {}
            source_collection_time = collected_instant(
                coverage.get("fetched_at") or source.get("fetched_at")
            )
            if source_collection_time:
                break
        prepared_by_id = {}
        prepared_history_by_key = {}
        for record in source_records:
            try:
                evidence = json.loads(record.get("evidence") or "{}")
                if not isinstance(evidence, dict):
                    continue
                date_value = evidence.get("observation_date") or record.get("observed_at", "")[:10]
                analysis_date = date.fromisoformat(date_value[:10])
                value, rank = evidence.get("views_ceil"), evidence.get("provider_rank")
                snapshot_status = evidence.get("snapshot_status", "SUCCESS")
                if (type(value) is not int or value < 0 or type(rank) is not int or rank < 1
                        or snapshot_status not in {"SUCCESS", "PARTIAL"}):
                    continue
                record_fetched_at = evidence.get("fetched_at")
                collected_at = collected_instant(record_fetched_at)
                if cache_only and record_fetched_at is not None and collected_at is None:
                    continue
                collected_at = collected_at or source_collection_time
                if (cache_only and source_evidence_timestamp_status(
                        WIKIMEDIA_SOURCE_ID, collected_at) != "CURRENT"):
                    continue
                value = {
                    "id": record["id"], "date": analysis_date,
                    "country": evidence.get("country_scope") or "US",
                    "access": evidence.get("access") or "all-access",
                    "project": record.get("project") or "",
                    "article": evidence.get("article_original") or record.get("keyword") or "",
                    "value": value, "rank": rank, "snapshot_status": snapshot_status,
                    "evidence_url": evidence.get("source_url"),
                    "collected_at": collected_at,
                }
                prepared_history_by_key[(record["id"], analysis_date)] = value
                previous = prepared_by_id.get(record["id"])
                if previous is None or analysis_date >= previous["date"]:
                    prepared_by_id[record["id"]] = value
            except (TypeError, ValueError, KeyError, IndexError):
                continue
        if not prepared_by_id:
            return {"eligible_keywords": 0, "executed_keywords": 0, "unchanged_keywords": 0,
                    "recomputed_algorithms": 0, "registered_algorithms": registered_count,
                    "persisted_algorithms": 0, "analysis_status": "NO_VALID_OBSERVATIONS"}
        prepared_history = list(prepared_history_by_key.values())

        keys = persisted_keys_for_source(engine.registry, WIKIMEDIA_SOURCE_ID)
        metadata_by_key = {key: engine.registry.get(key).metadata for key in keys}
        metadata_prefix_by_key = {
            key: _algorithm_digest_prefix({
                "metadata": asdict(value),
                "result_contract_version": RESULT_CONTRACT_VERSION,
            })
            for key, value in metadata_by_key.items()
        }

        def analyze(session):
            eligible_current = {}
            identifiers = list(prepared_by_id)
            for offset in range(0, len(identifiers), 500):
                rows = session.eligible_keywords(
                    source=WIKIMEDIA_SOURCE_ID, ids=identifiers[offset:offset + 500],
                )
                eligible_current.update({row["id"]: row for row in rows})
            prepared = {key: value for key, value in prepared_by_id.items()
                        if key in eligible_current}
            if not prepared:
                return {"eligible_keywords": 0, "executed_keywords": 0, "unchanged_keywords": 0,
                        "recomputed_algorithms": 0, "registered_algorithms": registered_count,
                        "persisted_algorithms": len(keys), "analysis_status": "NO_ELIGIBLE_OBSERVATIONS"}

            snapshot_groups = defaultdict(list)
            for value in prepared.values():
                group = (value["date"], value["country"], value["access"], value["project"])
                snapshot_groups[group].append(value)

            observations = []
            for value in prepared_history:
                digest = hashlib.sha256(json.dumps([
                    value["id"], value["date"].isoformat(), value["value"], value["rank"],
                    value["snapshot_status"], WIKIMEDIA_SOURCE_ID, value["project"],
                    value["collected_at"],
                ], separators=(",", ":")).encode()).hexdigest()
                value["observation_digest"] = digest
                observations.append((
                    value["id"], WIKIMEDIA_SOURCE_ID, value["date"].isoformat(),
                    value["country"], value["access"], value["project"], metric, unit,
                    "OBSERVED", value["value"], value["rank"], value["snapshot_status"], digest,
                ))

            # A confirmed complete top-list snapshot records absence as censored
            # NOT_IN_TOP. A partial snapshot records uncertainty, never a zero.
            missing_current = {}
            for group, current_values in snapshot_groups.items():
                analysis_date, country, access, project = group
                status = "SUCCESS" if all(
                    item["snapshot_status"] == "SUCCESS" for item in current_values
                ) else "PARTIAL"
                current_ids = {item["id"] for item in current_values}
                prior_rows = session.eligible_keywords(
                    source=WIKIMEDIA_SOURCE_ID,
                    observed_from=(analysis_date - timedelta(days=6)).isoformat(),
                    observed_to=(analysis_date - timedelta(days=1)).isoformat(),
                )
                for prior in prior_rows:
                    if prior["id"] in current_ids:
                        continue
                    try:
                        prior_evidence = json.loads(prior.get("evidence") or "{}")
                    except (TypeError, ValueError):
                        continue
                    if not isinstance(prior_evidence, dict):
                        continue
                    if ((prior.get("project") or "") != project
                            or (prior_evidence.get("country_scope") or "US") != country
                            or (prior_evidence.get("access") or "all-access") != access):
                        continue
                    missing_status = "NOT_IN_TOP" if status == "SUCCESS" else "PARTIAL_SNAPSHOT"
                    digest = hashlib.sha256(json.dumps([
                        prior["id"], analysis_date.isoformat(), missing_status, status,
                        WIKIMEDIA_SOURCE_ID, project, country, access, source_collection_time,
                    ], separators=(",", ":")).encode()).hexdigest()
                    observations.append((
                        prior["id"], WIKIMEDIA_SOURCE_ID, analysis_date.isoformat(),
                        country, access, project, metric, unit, missing_status, None, None,
                        status, digest,
                    ))
                    missing_current[prior["id"]] = {
                        "date": analysis_date, "country": country, "access": access,
                        "project": project,
                        "article": prior_evidence.get("article_original") or prior.get("keyword") or "",
                        "value": None, "rank": None, "snapshot_status": status,
                        "collected_at": source_collection_time,
                        "observation_digest": digest,
                        "evidence_url": prior_evidence.get("source_url"),
                        "observation_status": missing_status,
                    }

            analysis_rows = dict(eligible_current)
            missing_ids = list(missing_current)
            for offset in range(0, len(missing_ids), 500):
                rows = session.eligible_keywords(
                    source=WIKIMEDIA_SOURCE_ID, ids=missing_ids[offset:offset + 500],
                )
                analysis_rows.update({row["id"]: row for row in rows})

            ordered_analysis_ids = sorted(analysis_rows)
            if analysis_batch_size is None:
                selected_keyword_ids = None
                next_analysis_cursor = len(ordered_analysis_ids)
            else:
                selected_keyword_ids = set(ordered_analysis_ids[
                    analysis_cursor:analysis_cursor + analysis_batch_size
                ])
                next_analysis_cursor = min(
                    analysis_cursor + analysis_batch_size, len(ordered_analysis_ids),
                )

            state_records = [analysis_rows[key] for key in sorted(analysis_rows)]
            algorithm_input_manifest = {
                "observations": observations,
                "prepared_metadata": [{
                    "keyword_id": value["id"],
                    "article": value["article"],
                    "collected_at": value["collected_at"],
                    "evidence_url": value["evidence_url"],
                } for value in sorted(prepared_history,
                                      key=lambda item: (item["id"], item["date"]))],
                "missing_current": [{
                    "keyword_id": keyword_id,
                    "date": value["date"].isoformat(),
                    "country": value["country"],
                    "access": value["access"],
                    "project": value["project"],
                    "article": value["article"],
                    "snapshot_status": value["snapshot_status"],
                    "collected_at": value["collected_at"],
                    "evidence_url": value["evidence_url"],
                    "observation_status": value["observation_status"],
                } for keyword_id, value in sorted(missing_current.items())],
            }
            cache_state_records = [*state_records, {
                "algorithm_input_manifest": algorithm_input_manifest,
            }]
            cache_scope = hashlib.sha256(json.dumps({
                "keyword_ids": sorted(analysis_rows),
                "algorithm_keys": keys,
                "result_contract_version": RESULT_CONTRACT_VERSION,
            }, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            persisted_state_digest = session.state_digest(
                cache_state_records, metadata_by_key,
            )
            if persisted_state_digest is not None:
                cached_raw = session.setting(_ALGORITHM_ANALYSIS_CACHE_KEY)
                try:
                    cached_state = json.loads(cached_raw) if isinstance(cached_raw, str) else None
                except (TypeError, ValueError):
                    cached_state = None
                cached_summary = (cached_state.get("summary")
                                  if isinstance(cached_state, dict) else None)
                if (isinstance(cached_state, dict)
                        and cached_state.get("scope") == cache_scope
                        and cached_state.get("state_digest") == persisted_state_digest
                        and isinstance(cached_summary, dict)
                        and cached_summary.get("analysis_status") == "COMPLETED"
                        and cached_summary.get("eligible_keywords") == len(analysis_rows)):
                    return {
                        "eligible_keywords": len(analysis_rows), "executed_keywords": 0,
                        "unchanged_keywords": len(analysis_rows), "recomputed_algorithms": 0,
                        "registered_algorithms": registered_count,
                        "persisted_algorithms": len(keys), "analysis_status": "COMPLETED",
                        "source_id": WIKIMEDIA_SOURCE_ID, "window_days": 6,
                        "retention_calendar_days": 7,
                    }

            observation_digest_by_id_date = {
                (value["id"], value["date"].isoformat()): value["observation_digest"]
                for value in prepared_history
            }
            observation_digest_by_id_date.update({
                (keyword_id, value["date"].isoformat()): value["observation_digest"]
                for keyword_id, value in missing_current.items()
            })
            session.upsert_observations(observations)

            snapshot_cohorts = defaultdict(list)
            for keyword_id, value in prepared.items():
                scope = Scope(WIKIMEDIA_SOURCE_ID, value["country"], value["access"],
                              value["project"], value["article"], metric, unit)
                point = Observation(value["date"], scope, "OBSERVED", value["value"],
                                    value["snapshot_status"], value["rank"])
                group = (value["date"], value["country"], value["access"],
                         value["project"], metric, unit)
                snapshot_cohorts[group].append((keyword_id, point))
            serialized_cohorts = {}
            cohort_indexes = {}
            for group, cohort in snapshot_cohorts.items():
                serialized = _serialized_cohort(cohort)
                serialized_cohorts[group] = serialized
                cohort_indexes[group] = _cohort_json_index(serialized)

            history_rows_by_keyword = defaultdict(list)
            history_groups = defaultdict(list)
            for keyword_id, value in missing_current.items():
                history_groups[(value["date"], value["country"], value["access"],
                                value["project"])].append(keyword_id)
            for keyword_id, value in prepared.items():
                history_groups[(value["date"], value["country"], value["access"],
                                value["project"])].append(keyword_id)
            for (history_date, country, access, project), keyword_ids in history_groups.items():
                for offset in range(0, len(keyword_ids), 500):
                    rows = session.histories(
                        keyword_ids[offset:offset + 500], WIKIMEDIA_SOURCE_ID,
                        history_date.isoformat(), metric, unit,
                        after_date=(history_date - timedelta(days=6)).isoformat(),
                        country=country, access=access, project=project,
                    )
                    for point in rows:
                        history_rows_by_keyword[point["keyword_id"]].append(point)

            existing_results_by_keyword = {}
            analysis_ids = list(analysis_rows)
            for offset in range(0, len(analysis_ids), 500):
                existing_results_by_keyword.update(
                    session.result_digests_for(analysis_ids[offset:offset + 500])
                )

            executed = unchanged = recomputed_algorithms = 0
            pending_results = []
            cacheable = True
            continuation_required = False
            for record in analysis_rows.values():
                keyword_id = record["id"]
                if selected_keyword_ids is not None and keyword_id not in selected_keyword_ids:
                    continue
                value = prepared.get(keyword_id) or missing_current.get(keyword_id)
                if value is None:
                    continue
                analysis_date = value["date"]
                scope = Scope(WIKIMEDIA_SOURCE_ID, value["country"], value["access"],
                              value["project"], value["article"], metric, unit)
                history_rows = history_rows_by_keyword.get(keyword_id, [])
                history = tuple(Observation(
                    date.fromisoformat(str(point["observation_date"])[:10]), scope,
                    point["status"], point["value"], point["snapshot_status"],
                ) for point in history_rows)
                current = value["value"]
                cohort_key = (analysis_date, scope.country, scope.access, scope.project, metric, unit)
                peers = snapshot_cohorts.get(cohort_key, ())
                cohort_index = cohort_indexes.get(cohort_key)
                if cohort_key in serialized_cohorts:
                    cohort = None
                    cohort_input = _COHORT_MARKER
                    cohort_bytes = _cohort_json_without(
                        serialized_cohorts[cohort_key], keyword_id, cohort_index
                    )
                else:
                    cohort = ()
                    cohort_input = []
                    cohort_bytes = None
                input_data = {
                    "scope": asdict(scope), "date": analysis_date.isoformat(), "current": current,
                    "collected_at": value.get("collected_at"),
                    "current_snapshot_status": value["snapshot_status"],
                    "current_observation_status": value.get("observation_status", "OBSERVED"),
                    "history": [(str(point.date), point.status, point.value, point.snapshot_status)
                                for point in history],
                    "cohort": cohort_input,
                }
                existing = existing_results_by_keyword.get(keyword_id, {})
                digest_by_key, missing_keys, encoded_inputs = {}, [], {}
                for key in keys:
                    metadata = metadata_by_key[key]
                    popularity = metadata.family == "popularity"
                    if popularity not in encoded_inputs:
                        encoded_inputs[popularity] = _algorithm_digest_input(
                            input_data, popularity=popularity, cohort_bytes=cohort_bytes,
                        )
                    encoded = metadata_prefix_by_key[key] + encoded_inputs[popularity] + b"}"
                    digest = hashlib.sha256(encoded).hexdigest()
                    digest_by_key[key] = digest
                    if existing.get(metadata.algorithm_id) != digest:
                        missing_keys.append(key)
                if not missing_keys:
                    unchanged += 1
                    continue
                if cohort is None:
                    cohort = tuple(point for peer_id, point in peers if peer_id != keyword_id)
                item = AlgorithmInput(
                    keyword_id, scope, analysis_date, current, history,
                    window_days=6, minimum_samples=3, evidence_url=value["evidence_url"],
                    current_snapshot_status=value["snapshot_status"], cohort=cohort,
                )
                produced_keys, persisted_results = [], []
                for result in engine.run(item, missing_keys):
                    result_key = f"{result.algorithm_id}@{result.algorithm_version}"
                    result_digest = digest_by_key[result_key]
                    evidence_references = [{
                        "source_id": WIKIMEDIA_SOURCE_ID,
                        "keyword_id": keyword_id,
                        "observation_date": point["observation_date"],
                        "status": point.get("status"),
                        "metric": metric,
                        "unit": unit,
                        "input_digest": point.get("input_digest"),
                    } for point in history_rows]
                    current_observation_digest = observation_digest_by_id_date.get(
                        (keyword_id, analysis_date.isoformat())
                    )
                    evidence_references.append({
                        "source_id": WIKIMEDIA_SOURCE_ID,
                        "keyword_id": keyword_id,
                        "observation_date": analysis_date.isoformat(),
                        "status": value.get("observation_status", "OBSERVED"),
                        "metric": metric,
                        "unit": unit,
                        "input_digest": current_observation_digest,
                    })
                    result_payload = asdict(result)
                    observed_days = set()
                    for point in history_rows:
                        if point.get("status") == "OBSERVED":
                            try:
                                observed_days.add(date.fromisoformat(
                                    point["observation_date"][:10]
                                ))
                            except (KeyError, TypeError, ValueError):
                                continue
                    if (current is not None
                            and value.get("snapshot_status") in {"SUCCESS", "PARTIAL"}):
                        observed_days.add(analysis_date)
                    snapshot_algorithm = metadata.family == "popularity"
                    complete_daily_window = (
                        "daily_numeric_series" in metadata.supported_capabilities
                        or "legacy_result" in metadata.runtime_requirements
                    )
                    required_observation_days = (
                        1 if snapshot_algorithm else result.window_days + 1
                        if complete_daily_window else result.minimum_samples + 1
                    )
                    history_window_days = 0 if snapshot_algorithm else result.window_days
                    collection_timestamp = value.get("collected_at")
                    collection_expiry = None
                    if isinstance(collection_timestamp, str):
                        try:
                            collected_at = datetime.fromisoformat(
                                collection_timestamp.replace("Z", "+00:00")
                            )
                            collection_expiry = effective_source_retention_deadline(
                                WIKIMEDIA_SOURCE_ID, collected_at,
                            ).isoformat()
                        except (TypeError, ValueError):
                            collection_expiry = None
                    result_payload.update({
                        "source_id": WIKIMEDIA_SOURCE_ID,
                        "observation_date": analysis_date.isoformat(),
                        "collected_at": value.get("collected_at"),
                        "expires_at": collection_expiry,
                        "available_observation_days": len(observed_days),
                        "required_observation_days": required_observation_days,
                        "actual_observation_window": {
                            "start_date": (analysis_date - timedelta(
                                days=history_window_days
                            )).isoformat(),
                            "end_date": analysis_date.isoformat(),
                            "as_of_date": analysis_date.isoformat(),
                            "observation_dates": sorted(
                                day.isoformat() for day in observed_days
                            ),
                        },
                        "retention_limitation": (
                            "Seven-day rolling retention limits persisted observations; "
                            "missing and censored days remain explicit."
                        ),
                        "input_scope": asdict(scope),
                        "input_metric": metric,
                        "input_unit": unit,
                        "result_contract_version": RESULT_CONTRACT_VERSION,
                        "input_digest": result_digest,
                        "evidence_references": evidence_references,
                        "cohort_input_digest": (
                            hashlib.sha256(cohort_bytes).hexdigest()
                            if result.algorithm_id in {"observed-volume-rank", "observed-percentile-rank"}
                            and cohort_bytes is not None else None
                        ),
                    })
                    payload = json.dumps(result_payload, ensure_ascii=False, sort_keys=True,
                                         allow_nan=False)
                    produced_keys.append(result_key)
                    persisted_results.append((
                        keyword_id, result.algorithm_id, result.algorithm_version, result.status,
                        result.reason_code, result.value, result.metric_name, result.metric_unit,
                        payload, result_digest, now(),
                    ))
                pending_results.extend(persisted_results)
                executed += 1
                recomputed_algorithms += len(missing_keys)
                if len(produced_keys) != len(missing_keys) or set(produced_keys) != set(missing_keys):
                    cacheable = False
                if max_new_keywords is not None and executed >= max_new_keywords:
                    continuation_required = True
                    break
            session.upsert_results(pending_results)
            summary = {
                "eligible_keywords": len(analysis_rows), "executed_keywords": executed,
                "analysis_candidate_count": len(ordered_analysis_ids),
                "analysis_cursor": next_analysis_cursor,
                "unchanged_keywords": unchanged, "recomputed_algorithms": recomputed_algorithms,
                "registered_algorithms": registered_count, "persisted_algorithms": len(keys),
                "analysis_status": ("IN_PROGRESS" if continuation_required else
                                     "COMPLETED" if cacheable else "PARTIAL"),
                "source_id": WIKIMEDIA_SOURCE_ID, "window_days": 6,
                "retention_calendar_days": 7,
            }
            if cacheable and not continuation_required and summary["analysis_status"] == "COMPLETED":
                final_state_digest = session.state_digest(
                    cache_state_records, metadata_by_key,
                )
                if final_state_digest is not None:
                    session.set_setting(_ALGORITHM_ANALYSIS_CACHE_KEY, json.dumps({
                        "scope": cache_scope,
                        "state_digest": final_state_digest,
                        "summary": {
                            "eligible_keywords": summary["eligible_keywords"],
                            "analysis_status": summary["analysis_status"],
                        },
                    }, sort_keys=True, separators=(",", ":")))
            return summary

        return self.store.run_algorithm_analysis(analyze)

    def _analyze_google_trends_keywords(
            self, changed_records, *, sources=(), cache_only=False,
            processing_grants=(), keyword_id_map=None,
            persisted_source_evidence_ids=()):
        """Persist provider-increase ranks only for a permitted, traceable cohort."""
        if cache_only:
            return {"analysis_status": "CACHE_ONLY", "executed_keywords": 0,
                    "unchanged_keywords": 0, "insufficient_keywords": 0,
                    "skipped_keywords": 0}
        if not getattr(self.store, "supports_source_evidence_lineage", False):
            return {"analysis_status": "SKIPPED_LINEAGE_UNAVAILABLE",
                    "executed_keywords": 0, "unchanged_keywords": 0,
                    "insufficient_keywords": 0, "skipped_keywords": 0}

        from app.algorithms.catalog import registry
        from app.algorithms.contracts import (
            RESULT_CONTRACT_VERSION,
            AlgorithmInput,
            AlgorithmResult,
            Observation,
            Scope,
        )
        from app.algorithms.google_trends import INCREASE_METRIC, INCREASE_UNIT
        from app.collections.source_lineage import (
            build_source_evidence,
            remap_source_evidence_keyword_ids,
        )
        from app.composition import algorithm_engine
        from app.discovery.contracts import ProcessingGrant
        from app.sources.catalog import GOOGLE_SOURCE_ID

        def parsed_object(value):
            if isinstance(value, dict):
                return value
            if isinstance(value, str):
                try:
                    decoded = json.loads(value)
                except (TypeError, ValueError):
                    return None
                return decoded if isinstance(decoded, dict) else None
            return None

        def aware_instant(value):
            if not isinstance(value, str) or len(value) > 64:
                return None
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                return None
            return parsed.astimezone(timezone.utc)

        def valid_percentage(value):
            if type(value) not in {int, float} or value < 0 or value > 1_000_000_000:
                return False
            if type(value) is float:
                import math
                return math.isfinite(value)
            return True

        keywords = {}
        for record in changed_records:
            if not isinstance(record, dict) or record.get("source") != GOOGLE_SOURCE_ID:
                continue
            evidence = parsed_object(record.get("evidence"))
            if (not isinstance(record.get("id"), str)
                    or not isinstance(evidence, dict)
                    or evidence.get("data_source") != "GOOGLE_TRENDS"):
                continue
            keywords[record["id"]] = {"record": record, "evidence": evidence}
        if not keywords:
            return {"analysis_status": "NO_COMPATIBLE_SOURCE_INPUT", "executed_keywords": 0,
                    "unchanged_keywords": 0, "insufficient_keywords": 0,
                    "skipped_keywords": 0}

        evidence_ids = set(persisted_source_evidence_ids or ())
        evidence_by_keyword = defaultdict(list)
        for source in sources:
            if not isinstance(source, dict) or source.get("source_id") != GOOGLE_SOURCE_ID:
                continue
            rows = build_source_evidence([source])["rows"]
            rows = remap_source_evidence_keyword_ids(rows, keyword_id_map or {})
            for row in rows:
                if not isinstance(row, dict) or row.get("source_id") != GOOGLE_SOURCE_ID:
                    continue
                evidence_id = row.get("id")
                if not isinstance(evidence_id, str) or evidence_id not in evidence_ids:
                    continue
                for keyword_id in row.get("keyword_ids", ()):
                    evidence_by_keyword[keyword_id].append({
                        "source_evidence_id": evidence_id,
                        "source_id": GOOGLE_SOURCE_ID,
                        "observed_at": (row.get("observed_at").isoformat()
                                        if row.get("observed_at") else None),
                        "collected_at": (row.get("collected_at").isoformat()
                                         if row.get("collected_at") else None),
                        "expires_at": (row.get("expires_at").isoformat()
                                       if row.get("expires_at") else None),
                        "content_digest": row.get("content_digest"),
                    })

        grants = {
            grant.source_id: grant for grant in processing_grants
            if isinstance(grant, ProcessingGrant)
        }
        now_utc = datetime.now(timezone.utc)
        google_grant = grants.get(GOOGLE_SOURCE_ID)
        live_grant_allowed = bool(
            isinstance(google_grant, ProcessingGrant)
            and google_grant.extraction_allowed is True
            and google_grant.derived_metrics_allowed is True
            and isinstance(google_grant.policy_version, str)
            and google_grant.policy_version.strip()
            and isinstance(google_grant.expires_at, datetime)
            and google_grant.expires_at.tzinfo is not None
            and google_grant.expires_at.utcoffset() is not None
            and google_grant.expires_at.astimezone(timezone.utc) > now_utc
        )

        cohorts = defaultdict(list)
        for keyword_id, item in sorted(keywords.items()):
            evidence = item["evidence"]
            fetched_at = aware_instant(evidence.get("fetched_at"))
            provider_data_at = aware_instant(
                evidence.get("provider_data_at") or evidence.get("provider_created_at")
            )
            data_mode = item["record"].get("data_mode")
            snapshot_status = evidence.get("snapshot_status")
            profile_key = (
                evidence.get("provider_id"), evidence.get("discovery_mode"),
                evidence.get("region"), evidence.get("language"),
                evidence.get("time_window_hours"),
                provider_data_at.isoformat() if provider_data_at else None,
                data_mode,
            )
            clusters = evidence.get("trend_clusters")
            cluster = clusters[0] if isinstance(clusters, list) and len(clusters) == 1 \
                and isinstance(clusters[0], dict) else None
            percentage = cluster.get("increase_percentage") if cluster else None
            cluster_id = cluster.get("trend_cluster_id") if cluster else None
            if not isinstance(cluster_id, str) or not cluster_id:
                cluster_id = None
            if not isinstance(clusters, list) or not clusters:
                input_reason = "CURRENT_OBSERVATION_MISSING"
            elif len(clusters) != 1 or cluster is None or cluster_id is None:
                input_reason = "AMBIGUOUS_CLUSTER_METRICS"
            elif not valid_percentage(percentage):
                input_reason = "CURRENT_OBSERVATION_MISSING"
            else:
                input_reason = None
            profile_compatible = (
                evidence.get("data_source") == "GOOGLE_TRENDS"
                and evidence.get("provider_id") == "serpapi_google_trends_trending_now"
                and evidence.get("discovery_mode") == "SERPAPI_TRENDING_NOW"
                and evidence.get("region") == "US"
                and evidence.get("language") == "en"
                and evidence.get("time_window_hours") == 24
            )
            lineage = sorted(
                evidence_by_keyword.get(keyword_id, ()),
                key=lambda ref: ref["source_evidence_id"],
            )
            cohorts[profile_key].append({
                "keyword_id": keyword_id,
                "keyword": item["record"].get("keyword"),
                "evidence": evidence,
                "data_mode": data_mode,
                "snapshot_status": snapshot_status,
                "provider_data_at": provider_data_at,
                "fetched_at": fetched_at,
                "percentage": percentage if valid_percentage(percentage) else None,
                "cluster_id": cluster_id,
                "profile_compatible": profile_compatible,
                "input_reason": input_reason,
                "lineage": lineage,
            })

        registered = registry()
        engine = algorithm_engine()
        method_key = "google-trends-increase-rank@v1"
        method = registered.get(method_key)
        metadata = method.metadata
        prepared_results = []
        now_text = now()
        rankable_cohort_count = 0

        for profile_key, cohort_items in sorted(cohorts.items(), key=lambda item: str(item[0])):
            cohort_items.sort(key=lambda item: item["keyword_id"])
            cohort_manifest = [{
                "keyword_id": item["keyword_id"],
                "provider_reported_increase_percentage": item["percentage"],
                "input_reason": item["input_reason"],
                "snapshot_status": item["snapshot_status"],
            } for item in cohort_items]
            cohort_digest = hashlib.sha256(json.dumps({
                "algorithm": metadata.key,
                "profile": profile_key,
                "inputs": cohort_manifest,
                "result_contract_version": RESULT_CONTRACT_VERSION,
            }, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                allow_nan=False).encode("utf-8")).hexdigest()
            rankable = [item for item in cohort_items if (
                item["percentage"] is not None
                and item["profile_compatible"]
                and item["data_mode"] in {"SYNTHETIC", "LIVE"}
                and item["snapshot_status"] == "SUCCESS"
                and item["provider_data_at"] is not None
                and item["lineage"]
                and (item["data_mode"] == "SYNTHETIC" or live_grant_allowed)
            )]
            rankable_cohort_count += int(len(rankable) >= 2)
            for current in cohort_items:
                evidence = current["evidence"]
                source_profile = "google_trends_us_en_24h"
                mode = current["data_mode"]
                if mode == "LIVE" and not live_grant_allowed:
                    reason_code, status = "POLICY_RESTRICTED", "SKIPPED"
                elif not current["profile_compatible"]:
                    reason_code, status = "INCOMPATIBLE_SOURCE_PROFILE", "SKIPPED"
                elif current["snapshot_status"] != "SUCCESS":
                    reason_code, status = "CURRENT_COVERAGE_UNCONFIRMED", "INSUFFICIENT_DATA"
                elif current["provider_data_at"] is None:
                    reason_code, status = "FRESHNESS_UNAVAILABLE", "INSUFFICIENT_DATA"
                elif current["input_reason"] is not None:
                    reason_code, status = current["input_reason"], "INSUFFICIENT_DATA"
                elif not current["lineage"]:
                    reason_code, status = "EVIDENCE_LINEAGE_UNAVAILABLE", "SKIPPED"
                elif mode not in {"SYNTHETIC", "LIVE"}:
                    reason_code, status = "INVALID_DATA_MODE", "SKIPPED"
                elif len(rankable) < 2:
                    reason_code, status = "INSUFFICIENT_COHORT", "INSUFFICIENT_DATA"
                else:
                    reason_code, status = None, None

                observation_date = (current["provider_data_at"].date()
                                    if current["provider_data_at"] else None)
                input_item = None
                if reason_code is None:
                    scope = Scope(
                        GOOGLE_SOURCE_ID, "US_FILTER_ONLY", "en", source_profile,
                        current["keyword_id"], INCREASE_METRIC, INCREASE_UNIT,
                    )
                    peer_points = tuple(Observation(
                        observation_date,
                        Scope(GOOGLE_SOURCE_ID, "US_FILTER_ONLY", "en", source_profile,
                              peer["keyword_id"], INCREASE_METRIC, INCREASE_UNIT),
                        "OBSERVED", peer["percentage"], "SUCCESS",
                    ) for peer in rankable if peer["keyword_id"] != current["keyword_id"])
                    input_item = AlgorithmInput(
                        current["keyword_id"], scope, observation_date,
                        current["percentage"], (), window_days=1, minimum_samples=2,
                        evidence_url=evidence.get("source_url"),
                        current_snapshot_status=current["snapshot_status"] or "UNKNOWN",
                        cohort=peer_points,
                    )

                expected_status = status or "COMPLETED"
                expected_reason = reason_code

                input_digest = hashlib.sha256(json.dumps({
                    "algorithm": metadata.key,
                    "cohort_digest": cohort_digest,
                    "keyword_id": current["keyword_id"],
                    "reason_code": expected_reason,
                    "provider_reported_increase_percentage": current["percentage"],
                    "result_status": expected_status,
                    "result_contract_version": RESULT_CONTRACT_VERSION,
                }, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                    allow_nan=False).encode("utf-8")).hexdigest()
                cluster = evidence.get("trend_clusters", [{}])
                cluster = cluster[0] if isinstance(cluster, list) and len(cluster) == 1 \
                    and isinstance(cluster[0], dict) else {}
                prepared_results.append({
                    "current": current, "evidence": evidence, "mode": mode,
                    "source_profile": source_profile, "input_item": input_item,
                    "observation_date": observation_date, "expected_status": expected_status,
                    "reason_code": expected_reason, "input_digest": input_digest,
                    "cohort_digest": cohort_digest, "cohort_size": len(rankable),
                    "cluster": cluster,
                })

        def result_metadata(item):
            current = item["current"]
            evidence = item["evidence"]
            return {
                "source_id": GOOGLE_SOURCE_ID,
                "source_profile_id": item["source_profile"],
                "data_mode": item["mode"],
                "input_metric": INCREASE_METRIC,
                "input_unit": INCREASE_UNIT,
                "provider_reported_increase_percentage": current["percentage"],
                "approximate_search_volume_bucket": {
                    "value": item["cluster"].get("search_volume"),
                    "display": item["cluster"].get("search_volume_display"),
                    "semantics": item["cluster"].get("search_volume_semantics"),
                },
                "geography": {
                    "provider_region_filter": evidence.get("region"),
                    "language_filter": evidence.get("language"),
                    "market_evidence": "US_FILTER_ONLY",
                    "audience_residence_claimed": False,
                },
                "observation_window": {
                    "time_window_hours": evidence.get("time_window_hours"),
                    "provider_data_at": (current["provider_data_at"].isoformat()
                                         if current["provider_data_at"] else None),
                    "provider_created_at": evidence.get("provider_created_at"),
                },
                "available_observation_days": int(item["observation_date"] is not None),
                "required_observation_days": 1,
                "actual_observation_window": {
                    "start_date": (item["observation_date"].isoformat()
                                   if item["observation_date"] else None),
                    "end_date": (item["observation_date"].isoformat()
                                 if item["observation_date"] else None),
                    "as_of_date": (item["observation_date"].isoformat()
                                   if item["observation_date"] else None),
                    "time_window_hours": evidence.get("time_window_hours"),
                },
                "retention_limitation": (
                    "Snapshot cohort uses one provider observation day and is subject to "
                    "seven-day rolling retention."
                ),
                "freshness": {
                    "provider_data_at": (current["provider_data_at"].isoformat()
                                         if current["provider_data_at"] else None),
                    "fetched_at": (current["fetched_at"].isoformat()
                                   if current["fetched_at"] else None),
                },
                "trend_cluster_ids": ([current["cluster_id"]]
                                       if current["cluster_id"] else []),
                "result_contract_version": RESULT_CONTRACT_VERSION,
                "input_digest": item["input_digest"],
                "cohort_input_digest": item["cohort_digest"],
                "evidence_references": current["lineage"],
                "limitations": list(metadata.limitations),
            }

        def canonical_json(value):
            return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)

        def persist(session):
            existing = {}
            identifiers = [item["current"]["keyword_id"] for item in prepared_results]
            for offset in range(0, len(identifiers), 500):
                existing.update(session.result_digests_for(identifiers[offset:offset + 500]))
            existing_payloads = {}
            for offset in range(0, len(identifiers), 500):
                existing_payloads.update(session.result_payloads_for(
                    identifiers[offset:offset + 500], metadata.algorithm_id,
                ))
            changed = []
            unchanged = 0
            metadata_updated = 0
            recomputed = 0
            result_statuses = []
            for item in prepared_results:
                current = item["current"]
                keyword_id = current["keyword_id"]
                if existing.get(keyword_id, {}).get(metadata.algorithm_id) == item["input_digest"]:
                    stored_payload = existing_payloads.get(keyword_id)
                    try:
                        prior_payload = (json.loads(stored_payload)
                                         if isinstance(stored_payload, str) else stored_payload)
                    except (TypeError, ValueError):
                        prior_payload = None
                    if isinstance(prior_payload, dict):
                        refreshed_payload = {**prior_payload, **result_metadata(item)}
                        serialized = canonical_json(refreshed_payload)
                        if serialized != canonical_json(prior_payload):
                            changed.append((
                                keyword_id, metadata.algorithm_id, metadata.version,
                                refreshed_payload.get("status", item["expected_status"]),
                                refreshed_payload.get("reason_code"),
                                refreshed_payload.get("value"),
                                refreshed_payload.get("metric_name", metadata.metric),
                                refreshed_payload.get("metric_unit", metadata.unit),
                                serialized, item["input_digest"], now_text,
                            ))
                            metadata_updated += 1
                        unchanged += 1
                        result_statuses.append(
                            refreshed_payload.get("status", item["expected_status"])
                        )
                        continue

                evidence = item["evidence"]
                if item["reason_code"] is None:
                    result = engine.run(item["input_item"], (method_key,))[0]
                else:
                    result = AlgorithmResult(
                        keyword_id, metadata.algorithm_id, metadata.version,
                        item["expected_status"], None, metadata.metric, metadata.unit,
                        current["percentage"], None, 1, item["cohort_size"],
                        (("source_profile", item["source_profile"]),
                         ("observation_date", item["observation_date"].isoformat()
                          if item["observation_date"] else None),
                         ("evidence_url", evidence.get("source_url"))),
                        ("PROVIDER_REPORTED_INCREASE", "SINGLE_SNAPSHOT_COHORT"),
                        item["reason_code"], item["reason_code"].replace("_", " ").lower(),
                        minimum_samples=metadata.minimum_samples,
                        config_version="google-trends-increase-rank-v1",
                    )
                result_payload = asdict(result)
                result_payload.update(result_metadata(item))
                payload = canonical_json(result_payload)
                changed.append((
                    keyword_id, metadata.algorithm_id, metadata.version,
                    result.status, result.reason_code, result.value, result.metric_name,
                    result.metric_unit, payload, item["input_digest"], now_text,
                ))
                result_statuses.append(result.status)
                recomputed += 1
            session.upsert_results(changed)
            return {
                "analysis_status": "COMPLETED",
                "executed_keywords": sum(status == "COMPLETED" for status in result_statuses),
                "unchanged_keywords": unchanged,
                "insufficient_keywords": sum(status == "INSUFFICIENT_DATA" for status in result_statuses),
                "skipped_keywords": sum(status == "SKIPPED" for status in result_statuses),
                "recomputed_algorithms": recomputed,
                "metadata_updated_results": metadata_updated,
                "registered_algorithms": len(registered.keys()),
                "persisted_algorithms": 1,
                "source_id": GOOGLE_SOURCE_ID,
                "source_profile_id": "google_trends_us_en_24h",
                "rankable_cohort_count": rankable_cohort_count,
            }

        return self.store.run_algorithm_analysis(persist)

    def _unassigned_count(self):
        return self.store.unassigned_keyword_count()

    def _refresh_latest_topic_counts(self):
        """Refresh the latest saved run's topic-only counts after cached reclassification."""
        return self.store.refresh_latest_topic_counts()

    async def reclassify_unassigned(self, fetch_id: str | None = None):
        """Run cached local matching after Collection creation/edits without a provider fetch."""
        identifier = fetch_id or f"reclassify-{uuid.uuid4()}"
        return await asyncio.to_thread(self._process_fetch, identifier, [])

    def reclassify_cached_keywords(self, keyword_ids):
        """Reclassify cached records and add missing taxonomy links without replacing user state."""
        identifiers = tuple(dict.fromkeys(keyword_ids))
        if not identifiers:
            return {"reclassified": 0, "items": []}
        rows = self.store.load_cached_keywords_for_reclassification(identifiers)
        source_records = {row["id"]: dict(row) for row in rows}
        updated = []
        from app.taxonomy.classifier import classify_contextual
        for raw in rows:
            record = dict(raw)
            try:
                evidence = json.loads(record.get("evidence") or "{}")
            except (TypeError, ValueError):
                evidence = {}
            record.update(evidence)
            def json_values(name):
                try:
                    return json.loads(record.get(name) or "[]")
                except (TypeError, ValueError):
                    return []
            context = {
                "entity_id": record.get("entity_id"), "entity_type": record.get("entity_type") or "unknown",
                "description": record.get("entity_description") or "",
                "occupations": json_values("entity_occupations"),
                "category_ids": json_values("entity_category_ids"),
                "instance_types": json_values("entity_instance_types"),
                "source_url": record.get("entity_source_url") or "",
                "method": record.get("entity_context_method") or "",
                "status": record.get("entity_context_status") or "",
                "page_namespace": record.get("page_namespace"),
                "is_disambiguation": bool(record.get("is_disambiguation")),
                "is_main_page": bool(record.get("is_main_page")) if record.get("is_main_page_known") else None,
                "is_main_page_known": bool(record.get("is_main_page_known")),
                "redirected_from": record.get("redirected_from") or "",
                "page_language": record.get("page_language") or "",
            }
            result = classify_contextual(record, context)
            result["classified_at"] = now()
            updated.append((record["id"], result))
            source_records[record["id"]]["classification_result"] = result
        self.store.persist_classifications(
            [source_records[identifier] for identifier, _ in updated],
            delete_unpinned_ai_for_ineligible=True,
        )
        taxonomy_assignments = []
        for keyword_id, result in updated:
            source_record = source_records[keyword_id]
            if not source_record["eligible"] or result["classification_status"] != "CLASSIFIED":
                continue
            for category_id in result["topic_category_ids"]:
                def ensure_taxonomy_path(item):
                    if item.parent_id:
                        parent = resolve_category(item.parent_id)
                        parent_id = ensure_taxonomy_path(parent)
                        if parent_id is None:
                            return None
                        return self.store.ensure_category_collection(item, parent_id=parent_id)
                    return self.store.ensure_category_collection(item)
                collection_id = ensure_taxonomy_path(resolve_category(category_id))
                if collection_id is None:
                    continue
                taxonomy_assignments.append((
                    collection_id, keyword_id,
                    f"Verified cached entity classification: {category_id}",
                ))
        self.store.add_taxonomy_memberships_if_allowed(taxonomy_assignments)
        self._refresh_latest_topic_counts()
        return {"reclassified": len(updated), "items": [
            {"keyword_id": identifier, "classification_status": result["classification_status"],
             "classification_reason": result["classification_reason"],
             "topic_category_ids": result["topic_category_ids"],
             "eligible": bool(source_records[identifier]["eligible"])}
            for identifier, result in updated
        ]}
