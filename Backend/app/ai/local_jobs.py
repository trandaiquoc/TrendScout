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
