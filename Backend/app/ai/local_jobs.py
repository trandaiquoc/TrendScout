"""Owner-private, file-backed AI runtime for the local workspace app.

AI job metadata, reservations, leases and retry checkpoints are operational
state. Workspace keywords and classification results remain browser-owned.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.ai.runtime import AIConfig, AIService
from app.storage.file_atomic_state import FileAtomicStateStore


class WorkspaceClassificationInput(BaseModel):
    """Bounded selected-workspace context for one explicit AI preview job."""

    model_config = ConfigDict(extra="forbid")
    keyword_ids: list[str] = Field(min_length=1, max_length=200)
    keywords: list[dict] = Field(min_length=1, max_length=200)
    collections: list[dict] = Field(default_factory=list, max_length=200)
    workspace_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    preview: bool = True

    @model_validator(mode="after")
    def validate_scope(self):
        ids = list(dict.fromkeys(self.keyword_ids))
        context_ids = [item.get("id") for item in self.keywords if isinstance(item, dict)]
        if (len(ids) != len(self.keyword_ids) or any(not isinstance(value, str) or not value or len(value) > 64 for value in ids)
                or len(context_ids) != len(self.keywords) or set(context_ids) != set(ids)
                or self.preview is not True):
            raise ValueError("classification preview requires matching explicit workspace IDs")
        encoded = json.dumps(self.model_dump(mode="json"), ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(encoded) > 1_048_576:
            raise ValueError("classification context exceeds the 1 MiB request budget")
        forbidden = re.compile(r"(?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|client[_-]?secret|authorization|private[_-]?key)", re.I)

        def inspect(item, depth=0):
            if depth > 24:
                raise ValueError("classification context nesting exceeds limit")
            if isinstance(item, dict):
                for key, child in item.items():
                    if forbidden.search(str(key)):
                        raise ValueError("credentials are not accepted in workspace AI context")
                    inspect(child, depth + 1)
            elif isinstance(item, list):
                for child in item:
                    inspect(child, depth + 1)

        inspect(self.model_dump(mode="json"))
        return self


class WorkspaceRecommendationInput(WorkspaceClassificationInput):
    research_constraints: str = Field(default="", max_length=500)
    regenerate: bool = False


class WorkspaceClassificationStore:
    """Ephemeral adapter over one request; only AI operational state is durable."""

    def __init__(self, value: WorkspaceClassificationInput):
        self._keywords = deepcopy(value.keywords)
        self._collections = deepcopy(value.collections)

    def ai_classification_context(self, identifiers, *, allowed_sources, public_collection_ids=()):
        keywords = [item for item in self._keywords if item["id"] in identifiers]
        if len(keywords) != len(identifiers):
            raise ValueError("AI_KEYWORD_NOT_FOUND")
        from app.retention.source_policy import effective_source_retention_deadline

        for item in keywords:
            item.setdefault("source", item.get("source_id"))
            item.setdefault("normalized", item.get("keyword"))
            item.setdefault("decision", "INCLUDED")
            item.setdefault("classification_status", "UNKNOWN")
            item.setdefault("entity_id", "")
            item.setdefault("categories", [])
            item.setdefault("eligible", True)
            item.setdefault("user_assigned", False)
            item.setdefault("user_pinned", False)
            item.setdefault("current_memberships", [])
            item.setdefault("removed_collection_ids", [])
            item.setdefault("override_updated_at", "")
            item.setdefault("evidence_ids", [])
            item.setdefault("evidence_expiry", {})
            item.setdefault("evidence_context", [])
            source_observations = item.get("source_observations")
            if isinstance(source_observations, list):
                observation_context = []
                observation_expiry = {}
                for observation in source_observations[:200]:
                    if not isinstance(observation, dict):
                        continue
                    evidence_source = observation.get("source_id")
                    evidence_id = observation.get("id")
                    observed_at = observation.get("observation_date")
                    raw_collected = observation.get("collected_at")
                    if (not isinstance(evidence_source, str) or evidence_source not in allowed_sources
                            or not isinstance(evidence_id, str) or not evidence_id
                            or observation.get("keyword_id") != item["id"]
                            or observation.get("data_mode") not in {None, item.get("data_mode")}):
                        continue
                    try:
                        collected = datetime.fromisoformat(str(raw_collected).replace("Z", "+00:00"))
                        if collected.tzinfo is None or collected.utcoffset() is None:
                            continue
                        expiry = effective_source_retention_deadline(evidence_source, collected)
                    except (TypeError, ValueError):
                        continue
                    geography_value = observation.get("geography")
                    geography = ({"country_code": geography_value}
                                 if geography_value == "US" else {"region": geography_value}
                                 if isinstance(geography_value, str) else {})
                    scope = {"data_mode": item.get("data_mode"),
                             "provider_id": observation.get("provider_id"),
                             "source_metric_name": observation.get("metric"),
                             "source_metric_unit": observation.get("unit"),
                             "observation_date": observed_at}
                    if geography_value == "US":
                        scope["country_scope"] = "US"
                    if observation.get("provider_metric_source"):
                        scope["provider_metric_source"] = observation["provider_metric_source"]
                    if evidence_source == "google_trends_bulk" and observation.get("provider_metric_source") != "google_trends_rss":
                        scope["data_source"] = "GOOGLE_TRENDS"
                        provider_record = item.get("evidence", {}).get("provider_record", {})
                        if isinstance(provider_record, dict) and provider_record.get("provider_data_at"):
                            scope["provider_data_at"] = provider_record["provider_data_at"]
                    observation_expiry[evidence_id] = expiry.astimezone(timezone.utc).isoformat()
                    observation_context.append({
                        "evidence_id": evidence_id, "source_id": evidence_source,
                        "display_name": evidence_source,
                        "content_digest": hashlib.sha256(json.dumps(
                            observation, sort_keys=True, separators=(",", ":"), default=str,
                        ).encode("utf-8")).hexdigest(),
                        "query_scope": scope, "geography": geography,
                        "observed_at": observed_at, "collected_at": collected.isoformat(),
                        "expires_at": expiry.isoformat(),
                    })
                if observation_context:
                    item["evidence_context"] = observation_context
                    item["evidence_ids"] = [row["evidence_id"] for row in observation_context]
                    item["evidence_expiry"] = observation_expiry
                    provider_record = item.get("evidence", {}).get("provider_record", {})
                    if isinstance(provider_record, dict):
                        item["evidence"] = {**provider_record,
                            "fetched_at": provider_record.get("fetched_at") or item.get("collected_at"),
                            "observation_date": provider_record.get("observation_date")
                                or item.get("observation_date"),
                        }
                    continue
            source_id = item.get("source")
            collected_at = item.get("collected_at")
            try:
                collected = datetime.fromisoformat(str(collected_at).replace("Z", "+00:00"))
                if collected.tzinfo is None or collected.utcoffset() is None:
                    continue
                expiry = effective_source_retention_deadline(source_id, collected)
            except (TypeError, ValueError):
                continue
            evidence_id = "workspace-" + hashlib.sha256(
                f"{item.get('source_snapshot_id') or item['id']}\n{source_id}".encode("utf-8"),
            ).hexdigest()[:32]
            geography = item.get("geography")
            geography = geography if isinstance(geography, dict) else {"country_code": geography}
            item["evidence_ids"] = [evidence_id]
            item["evidence_expiry"] = {evidence_id: expiry.astimezone(timezone.utc).isoformat()}
            item["evidence_context"] = [{
                "evidence_id": evidence_id, "source_id": source_id,
                "display_name": source_id, "content_digest": hashlib.sha256(
                    json.dumps({key: item.get(key) for key in (
                        "id", "keyword", "source", "data_mode", "geography", "observation_date",
                    )}, sort_keys=True, separators=(",", ":")).encode("utf-8"),
                ).hexdigest(),
                "query_scope": {"data_mode": item.get("data_mode")},
                "geography": geography,
                "observed_at": item.get("observation_date"),
                "collected_at": collected.isoformat(), "expires_at": expiry.isoformat(),
            }]
        collections = [item for item in self._collections
                       if item.get("id") in public_collection_ids or not public_collection_ids]
        return {"keywords": keywords, "collections": collections}

    def collection_name_candidates(self, _name_fingerprint):
        return {"active_collection_labels": [item["name"] for item in self._collections
                                               if isinstance(item.get("name"), str)],
                "pending_labels": [], "suppression_labels": [], "suppressed": False}

    def ai_recommendation_context(self, identifiers, *, allowed_sources):
        context = self.ai_classification_context(identifiers, allowed_sources=allowed_sources)
        collection_by_id = {item.get("id"): item for item in context["collections"]}
        for keyword in context["keywords"]:
            keyword.setdefault("project", "")
            keyword.setdefault("observed_at", keyword.get("observation_date"))
            keyword.setdefault("evidence", {})
            keyword.setdefault("algorithm_results", [])
            keyword["collections"] = [collection_by_id[item.get("collection_id")]
                                      for item in keyword.get("current_memberships", [])
                                      if item.get("collection_id") in collection_by_id]
        return {"keywords": context["keywords"], "collections": []}

    def membership_reconciliation_status(self, _run_id):
        return None

    def persist_ai_classification(self, run_id, keyword_ids, assignments, proposals, *, job_id,
                                  expected_collection_versions=None, expected_keyword_texts=None,
                                  expected_collection_ids=None, expected_collection_auto_match=None,
                                  expected_keyword_states=None, expected_input_states=None,
                                  expected_scope=None, allowed_sources=None):
        """Validate the ephemeral owner snapshot and return a browser-write plan."""
        del expected_keyword_states, expected_input_states, expected_scope, allowed_sources
        keywords = {item["id"]: item for item in self._keywords}
        collections = {item["id"]: item for item in self._collections}
        identifiers = list(dict.fromkeys(keyword_ids))
        if (not identifiers or any(identifier not in keywords for identifier in identifiers)
                or not isinstance(run_id, str) or not run_id
                or not isinstance(job_id, str) or not job_id):
            raise ValueError("AI_INPUT_CHANGED")
        if expected_collection_ids is not None and set(expected_collection_ids) != set(collections):
            raise ValueError("AI_INPUT_CHANGED")
        for identifier, expected in (expected_keyword_texts or {}).items():
            keyword = keywords.get(identifier)
            if keyword is None or keyword.get("normalized", keyword.get("keyword")) != expected:
                raise ValueError("AI_INPUT_CHANGED")
        for identifier, expected in (expected_collection_versions or {}).items():
            collection = collections.get(identifier)
            if collection is None or collection.get("version", 1) != expected:
                raise ValueError("AI_INPUT_CHANGED")
        for identifier, expected in (expected_collection_auto_match or {}).items():
            collection = collections.get(identifier)
            if collection is None or collection.get("auto_match", False) != expected:
                raise ValueError("AI_INPUT_CHANGED")
        if (not isinstance(assignments, list) or not isinstance(proposals, list)
                or any(not isinstance(row, (list, tuple)) or len(row) != 4
                       or row[1] not in identifiers or row[0] not in collections
                       for row in assignments)
                or any(not isinstance(item, dict) or not isinstance(item.get("id"), str)
                       for item in proposals)):
            raise ValueError("AI_PREVIEW_INVALID")
        return {
            "assignments": [{"keyword_id": keyword_id, "collection_id": collection_id,
                             "score": score, "reason": reason}
                            for collection_id, keyword_id, score, reason in assignments],
            "proposal_ids": [item["id"] for item in proposals],
            "membership_reconciliation_id": run_id,
        }


def local_ai_state_directory() -> Path:
    # Keep operational AI job files in the explicit project data directory so
    # this local demo has one discoverable, ignored runtime-data location.
    repository_root = Path(__file__).resolve().parents[3]
    return repository_root / "data" / "AIState" / "local-v1"


def create_local_ai_service(*, directory: str | os.PathLike[str] | None = None,
                            config: AIConfig | None = None,
                            provider=None) -> AIService:
    """Reuse the production AI engine with owner-private file checkpoints."""
    if os.environ.get("VERCEL"):
        raise RuntimeError("file-backed local AI state is unavailable on Vercel")
    state = FileAtomicStateStore(
        directory or local_ai_state_directory(),
        environment_profile="local", data_mode="SYNTHETIC",
    )
    return AIService(state, config=config or AIConfig.from_environment(), provider=provider)
