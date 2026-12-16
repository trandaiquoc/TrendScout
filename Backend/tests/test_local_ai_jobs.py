import json
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.ai.local_jobs import (
    WorkspaceClassificationInput,
    WorkspaceClassificationStore,
    create_local_ai_service,
    local_ai_state_directory,
)
from app.ai.provider_contract import VerifiedModel
from app.ai.runtime import PRIMARY_MODEL_ID, AIConfig
from app.local_workspace_main import create_local_workspace_app
from app.settings import Settings
from app.sources.catalog import WIKIMEDIA_SOURCE_ID


class PreviewProvider:
    def verify_model(self, model_id):
        return VerifiedModel(model_id, "test", "Test", "test", 32768, 8192, True)

    def complete(self, verified, *, messages, schema, max_tokens):
        payload = json.loads(messages[1]["content"])
        ids = [item["id"] for item in payload["keywords"]]
        response = {"existing": [{"id": payload["collections"][0]["id"], "keywords": ids}],
                    "new": [], "excluded": [], "unclassified": []}
        return json.dumps(response), {"input_tokens": 4, "output_tokens": 4}, None


class NoCallProvider(PreviewProvider):
    def complete(self, verified, *, messages, schema, max_tokens):
        raise AssertionError("insufficient synthetic evidence must not call the provider")


class RecommendationProvider(PreviewProvider):
    def complete(self, verified, *, messages, schema, max_tokens):
        payload = json.loads(messages[1]["content"])
        keyword = payload["keywords"][0]
        response = {"recommendations": [{
            "product_name": "Handwoven market tote", "product_category": "Textile accessories",
            "product_physicality": "PHYSICAL_PRODUCT",
            "physical_form": "A flexible woven tote sewn from cotton canvas panels with stitched handles.",
            "intended_use": "Carry small purchases and personal belongings.",
            "related_keyword_ids": [keyword["keyword_id"]],
            "supporting_evidence_ids": keyword["evidence_ids"][:1],
            "why_this_product": "A distinct physical carry item linked to the supplied outdoor topic.",
            "consumer_segment": "Unvalidated research hypothesis: Practical shoppers who need a reusable carry option.",
            "consumer_use_case_hypothesis": "Unvalidated research hypothesis: A tote could help carry small purchases.",
            "commercial_opportunity_hypothesis": "Unvalidated research hypothesis: Repairable construction could distinguish this tote.",
            "seasonality": "Potential seasonal variation should be checked during research.",
            "possible_materials": ["Cotton canvas"],
            "manufacturing_considerations": ["Confirm supplier capacity and workmanship."],
            "export_considerations": ["Check current shipping and customs requirements."],
            "competition_risks": ["Review established sellers and product differentiation."],
            "ip_risks": ["Check relevant trademarks and protected designs."],
            "regulatory_risks": ["Confirm current product requirements before export."],
            "uncertainty": "The listed evidence is limited and does not establish a confirmed US market opportunity.",
            "research_steps": ["Which current US listings offer comparable totes and materials?"],
        }]}
        return json.dumps(response), {"input_tokens": 4, "output_tokens": 4}, None


def _classification_config():
    return AIConfig(
        enabled=True, collection_model=PRIMARY_MODEL_ID,
        allowed_sources=frozenset({WIKIMEDIA_SOURCE_ID}),
        transfer_approved_sources=frozenset({WIKIMEDIA_SOURCE_ID}),
        api_key_present=True,
    )


def test_local_ai_state_uses_ignored_project_data_directory():
    state_path = local_ai_state_directory()

    assert state_path.parts[-3:] == ("data", "AIState", "local-v1")


def test_local_ai_job_checkpoint_survives_service_recreation(tmp_path):
    config = AIConfig(enabled=False)
    first = create_local_ai_service(directory=tmp_path / "ai", config=config)
    created = first._new_job(
        task="classification", ids=["k-synthetic"], request_digest="a" * 64,
        idempotency_key="local-classify-key-1", constraints={"preview": True},
    )
    job_id = created["job"]["job_id"]
    first._update_job(job_id, status="DEFERRED", lease_token=None, lease_until=None)

    recovered = create_local_ai_service(directory=tmp_path / "ai", config=config)
    job = recovered.get_job(job_id)
    page = recovered.list_jobs(task="classification")

    assert job["status"] == "DEFERRED"
    assert job["can_resume"] is True
    assert page["total"] == 1
    assert page["items"][0]["job_id"] == job_id


def test_workspace_ai_adapter_is_bounded_to_explicit_request_context():
    value = WorkspaceClassificationInput(
        keyword_ids=["keyword-1"],
        keywords=[{
            "id": "keyword-1", "keyword": "garden tool", "normalized": "garden tool",
            "source": "wikimedia_pageviews_top_per_country", "data_mode": "SYNTHETIC",
            "eligible": True, "evidence_ids": [], "evidence_expiry": {},
            "evidence_context": [], "current_memberships": [
                {"collection_id": "collection-1", "origin": "USER", "pinned": True},
            ], "user_assigned": True, "user_pinned": True,
        }],
        collections=[{"id": "collection-1", "name": "Outdoor", "description": "Tools"}],
    )
    store = WorkspaceClassificationStore(value)
    context = store.ai_classification_context(["keyword-1"], allowed_sources=set())

    assert context["keywords"][0]["id"] == "keyword-1"
    assert context["keywords"][0]["current_memberships"][0]["origin"] == "USER"
    assert context["collections"][0]["id"] == "collection-1"


def test_workspace_ai_adapter_rebuilds_evidence_lineage_from_saved_observations():
    now = datetime.now(timezone.utc)
    value = WorkspaceClassificationInput(
        keyword_ids=["keyword-one"],
        keywords=[{
            "id": "keyword-one", "keyword": "outdoor activity", "source_id": WIKIMEDIA_SOURCE_ID,
            "data_mode": "SYNTHETIC", "collected_at": now.isoformat(),
            "evidence": {"provider_record": {"views_ceil": 450, "provider_rank": 4}},
            "source_observations": [{
                "id": "observation-one", "source_id": WIKIMEDIA_SOURCE_ID,
                "keyword_id": "keyword-one",
                "provider_id": "wikimedia_aqs", "data_mode": "SYNTHETIC",
                "geography": "US", "geography_scope": "US_TOP_PAGES",
                "observation_date": now.date().isoformat(), "collected_at": now.isoformat(),
                "metric": "views_ceil", "unit": "approx_pageviews_upper_bound", "value": 450,
            }],
        }],
    )

    context = WorkspaceClassificationStore(value).ai_recommendation_context(
        ["keyword-one"], allowed_sources={WIKIMEDIA_SOURCE_ID},
    )

    keyword = context["keywords"][0]
    assert keyword["evidence_ids"] == ["observation-one"]
    assert keyword["evidence_context"][0]["query_scope"]["source_metric_name"] == "views_ceil"
    assert keyword["evidence"]["views_ceil"] == 450


def test_workspace_ai_adapter_rejects_mismatched_or_unbounded_scope():
    try:
        WorkspaceClassificationInput(
            keyword_ids=["keyword-1"], keywords=[{"id": "keyword-2"}],
        )
    except ValueError:
        pass
    else:
        raise AssertionError("mismatched keyword context must be rejected")

    try:
        WorkspaceClassificationInput(
            keyword_ids=["keyword-1"] * 201,
            keywords=[{"id": "keyword-1"}] * 201,
        )
    except ValueError:
        pass
    else:
        raise AssertionError("oversized AI scope must be rejected")

    try:
        WorkspaceClassificationInput(
            keyword_ids=["keyword-1"],
            keywords=[{"id": "keyword-1", "provider": {"api_key": "must-not-transfer"}}],
        )
    except ValueError:
        pass
    else:
        raise AssertionError("credential-like fields must be rejected")


def test_local_classification_preview_reuses_ai_engine_and_file_jobs(tmp_path):
    now = datetime.now(timezone.utc)
    keywords = [{
        "id": f"keyword-{index}", "keyword": f"outdoor activity {index}",
        "normalized": f"outdoor activity {index}", "source_id": WIKIMEDIA_SOURCE_ID,
        "source_snapshot_id": "snapshot-synthetic-1",
        "collected_at": now.isoformat(), "observation_date": now.date().isoformat(),
        "data_mode": "SYNTHETIC", "eligible": True, "decision": "INCLUDED",
        "classification_status": "UNKNOWN", "entity_id": "", "categories": [],
        "user_assigned": False, "user_pinned": False,
        "current_memberships": [], "removed_collection_ids": [],
        "override_updated_at": "",
    } for index in (1, 2)]
    keywords[0]["current_memberships"] = [
        {"collection_id": "collection-outdoor", "origin": "USER", "pinned": True},
    ]
    keywords[0]["user_assigned"] = True
    keywords[0]["user_pinned"] = True
    payload = {
        "keyword_ids": [item["id"] for item in keywords], "keywords": keywords,
        "collections": [{"id": "collection-outdoor", "name": "Outdoor",
                         "description": "Outdoor equipment", "version": 1,
                         "auto_match": True}], "preview": True,
    }
    app = create_local_workspace_app(
        settings=Settings.from_environment({}), ai_state_directory=tmp_path / "ai",
        ai_config=_classification_config(), ai_provider=PreviewProvider(),
    )
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/ai/classifications/reclassify", json=payload,
                               headers={"Idempotency-Key": "local-preview-001"})
        assert response.status_code == 200, response.text
        result = response.json()
        changed_payload = json.loads(json.dumps(payload))
        changed_payload["keywords"][1]["normalized"] = "changed after preview"
        stale_apply = client.post(
            f"/api/v1/ai/jobs/{result['job_id']}/apply-preview", json=changed_payload,
        )
        applied = client.post(f"/api/v1/ai/jobs/{result['job_id']}/apply-preview", json=payload)
        job = client.get(f"/api/v1/ai/jobs/{result['job_id']}")

    assert result["status"] == "COMPLETED"
    assert result["mode"] == "PREVIEW"
    assert len(result["new_assignments"]) == 1
    assert result["classification_outcomes"][0]["outcome"] == "USER_PROTECTED"
    assert stale_apply.status_code == 409
    assert stale_apply.json()["detail"]["code"] == "AI_INPUT_CHANGED"
    assert applied.status_code == 200, applied.text
    assert applied.json()["mode"] == "APPLIED"
    assert len(applied.json()["assigned"]) == 1
    assert job.status_code == 200
    assert job.json()["is_preview"] is True
    assert job.json()["result_available"] is True
    assert job.json()["can_apply"] is False


def test_local_product_recommendation_uses_file_jobs_and_preserves_insufficient_evidence(tmp_path):
    now = datetime.now(timezone.utc)
    keyword = {
        "id": "keyword-research", "keyword": "outdoor activity", "normalized": "outdoor activity",
        "source_id": WIKIMEDIA_SOURCE_ID, "source_snapshot_id": "snapshot-synthetic-research",
        "collected_at": now.isoformat(), "observation_date": now.date().isoformat(),
        "data_mode": "SYNTHETIC", "eligible": True, "decision": "INCLUDED",
        "classification_status": "UNKNOWN", "entity_id": "", "categories": [],
        "current_memberships": [], "evidence_ids": [], "evidence_expiry": {}, "evidence_context": [],
    }
    app = create_local_workspace_app(
        settings=Settings.from_environment({}), ai_state_directory=tmp_path / "ai",
        ai_config=_classification_config(), ai_provider=NoCallProvider(),
    )
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/ai/recommendations", json={
            "workspace_id": "a" * 32, "keyword_ids": [keyword["id"]], "keywords": [keyword],
            "collections": [], "research_constraints": "physical goods only", "preview": True,
        }, headers={"Idempotency-Key": "workspace-product-research-001"})
        jobs = client.get("/api/v1/ai/jobs", params={"task": "recommendations"})

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "COMPLETED"
    assert result["recommendations"] == []
    assert result["candidate_assessments"][0]["product_analysis_eligible"] is False
    assert jobs.status_code == 200
    assert jobs.json()["items"][0]["job_id"] == result["job_id"]


def test_local_product_recommendation_reuses_provider_contract_and_returns_saveable_hypothesis(tmp_path):
    now = datetime.now(timezone.utc)
    evidence_id = "observation-recommendation-one"
    keyword = {
        "id": "keyword-recommendation", "keyword": "camping", "normalized": "camping",
        "source_id": WIKIMEDIA_SOURCE_ID, "source_snapshot_id": "snapshot-synthetic-recommendation",
        "collected_at": now.isoformat(), "observation_date": now.date().isoformat(),
        "data_mode": "SYNTHETIC", "eligible": True, "decision": "INCLUDED",
        "classification_status": "UNKNOWN", "entity_id": "", "categories": [],
        "current_memberships": [], "evidence_ids": [], "evidence_expiry": {}, "evidence_context": [],
        "evidence": {"provider_record": {"observation_date": now.date().isoformat(),
                     "fetched_at": now.isoformat(), "views_ceil": 450, "provider_rank": 4}},
        "source_observations": [{
            "id": evidence_id, "keyword_id": "keyword-recommendation",
            "source_id": WIKIMEDIA_SOURCE_ID, "provider_id": "wikimedia_aqs",
            "data_mode": "SYNTHETIC", "geography": "US", "geography_scope": "US_TOP_PAGES",
            "observation_date": now.date().isoformat(), "collected_at": now.isoformat(),
            "metric": "views_ceil", "unit": "approx_pageviews_upper_bound", "value": 450,
        }],
        "algorithm_results": [{
            "algorithm_id": "wikimedia-trend", "algorithm_version": "v1",
            "status": "COMPLETED", "reason_code": "OBSERVED", "metric": "pageviews", "unit": "views",
            "input_sha256": "a" * 64, "completed_at": now.isoformat(),
            "result": {"source_id": WIKIMEDIA_SOURCE_ID, "legacy_status": "EMERGING",
                       "window_days": 7, "evidence_references": [{"evidence_id": evidence_id,
                           "source_id": WIKIMEDIA_SOURCE_ID, "metric": "views_ceil",
                           "unit": "approx_pageviews_upper_bound", "input_digest": "a" * 64}]},
        }],
    }
    provider = RecommendationProvider()
    app = create_local_workspace_app(
        settings=Settings.from_environment({}), ai_state_directory=tmp_path / "ai",
        ai_config=_classification_config(), ai_provider=provider,
    )
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/ai/recommendations", json={
            "workspace_id": "b" * 32, "keyword_ids": [keyword["id"]], "keywords": [keyword],
            "collections": [], "research_constraints": "tangible goods only", "preview": True,
        }, headers={"Idempotency-Key": "workspace-product-hypothesis-001"})

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "COMPLETED"
    assert result["recommendations"], result["candidate_assessments"]
    assert result["recommendations"][0]["label"] == "AI hypothesis"
    assert result["recommendations"][0]["supporting_evidence_ids"] == [evidence_id]
