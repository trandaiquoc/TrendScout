"""Public AI workflow endpoints; requests contain record IDs, never provider text."""

from datetime import date
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ai.runtime import AIExecutionError
from app.api.fetches import validate_public_request_origin

router = APIRouter()


class ClassificationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keyword_ids: list[str] = Field(default_factory=list)
    collection_ids: list[str] = Field(default_factory=list)
    include_unassigned: bool = False
    preview: bool = False

    @field_validator("keyword_ids", "collection_ids")
    @classmethod
    def bounded_ids(cls, values):
        if any(not value.strip() or len(value) > 64 for value in values):
            raise ValueError("selector IDs must be non-empty and at most 64 characters")
        return list(dict.fromkeys(values))

    @model_validator(mode="after")
    def has_scope(self):
        if not (self.keyword_ids or self.collection_ids or self.include_unassigned):
            raise ValueError("at least one reclassification scope selector is required")
        return self


class RecommendationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keyword_ids: list[str] = Field(min_length=1)
    research_constraints: str = Field(default="", max_length=500)
    regenerate: bool = False

    @field_validator("keyword_ids")
    @classmethod
    def bounded_ids(cls, values):
        if any(not value.strip() or len(value) > 64 for value in values):
            raise ValueError("keyword IDs must be non-empty and at most 64 characters")
        return list(dict.fromkeys(values))


class ProductIdeaInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: str = Field(min_length=1, max_length=80)
    recommendation_index: int = Field(ge=0)


class ProductReferenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=2, max_length=120)
    retailer: str = Field(min_length=1, max_length=80)
    price: float | None = Field(default=None, ge=0, le=1_000_000)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    listing_url: str = Field(min_length=12, max_length=1000)
    observed_at: date
    evidence: str = Field(default="", max_length=800)
    competitor_notes: str = Field(default="", max_length=800)

    @field_validator("currency")
    @classmethod
    def valid_currency(cls, value):
        normalized = value.strip().upper()
        if not normalized.isascii() or not normalized.isalpha() or len(normalized) != 3:
            raise ValueError("currency must be a three-letter code")
        return normalized

    @field_validator("listing_url")
    @classmethod
    def secure_listing_url(cls, value):
        url = urlsplit(value.strip())
        if url.scheme.lower() != "https" or not url.hostname or url.username or url.password:
            raise ValueError("listing URL must be an HTTPS URL without credentials")
        return url.geturl()


class ProductReferencePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=2, max_length=120)
    retailer: str | None = Field(default=None, min_length=1, max_length=80)
    price: float | None = Field(default=None, ge=0, le=1_000_000)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    listing_url: str | None = Field(default=None, min_length=12, max_length=1000)
    observed_at: date | None = None
    evidence: str | None = Field(default=None, max_length=800)
    competitor_notes: str | None = Field(default=None, max_length=800)

    @field_validator("currency")
    @classmethod
    def valid_currency(cls, value):
        if value is None:
            return value
        normalized = value.strip().upper()
        if not normalized.isascii() or not normalized.isalpha() or len(normalized) != 3:
            raise ValueError("currency must be a three-letter code")
        return normalized

    @field_validator("listing_url")
    @classmethod
    def secure_listing_url(cls, value):
        if value is None:
            return value
        url = urlsplit(value.strip())
        if url.scheme.lower() != "https" or not url.hostname or url.username or url.password:
            raise ValueError("listing URL must be an HTTPS URL without credentials")
        return url.geturl()

    @model_validator(mode="after")
    def non_empty(self):
        if not self.model_fields_set:
            raise ValueError("at least one product reference field must be changed")
        if any(field != "price" and getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("product reference fields cannot be null")
        return self


class ProductIdeaPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_name: str | None = Field(default=None, min_length=2, max_length=120)
    product_category: str | None = Field(default=None, min_length=2, max_length=120)
    consumer_segment: str | None = Field(default=None, max_length=300)
    why_this_product: str | None = Field(default=None, min_length=1, max_length=700)
    status: Literal["SAVED", "SHORTLIST", "RESEARCHING", "NEEDS_REVIEW", "VALIDATED", "ARCHIVED"] | None = None
    is_favorite: bool | None = None

    @model_validator(mode="after")
    def non_empty(self):
        if not self.model_fields_set:
            raise ValueError("at least one product idea field must be changed")
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("product idea fields cannot be null")
        return self


class ProposalPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=1200)
    keyword_ids: list[str] | None = Field(default=None, min_length=2)

    @field_validator("keyword_ids")
    @classmethod
    def bounded_ids(cls, values):
        if values is not None and (any(not value.strip() or len(value) > 64 for value in values)
                                   or len(values) != len(set(values))):
            raise ValueError("proposal keyword IDs must be unique valid IDs")
        return values

    @model_validator(mode="after")
    def non_empty(self):
        if self.name is None and self.description is None and self.keyword_ids is None:
            raise ValueError("at least one proposal field must be changed")
        return self


def _origin(request):
    validate_public_request_origin(request, request.app.state.settings.environment_profile)


def _service(request, *, write=False):
    _origin(request)
    if write and bool(getattr(request.app.state, "read_only", False)):
        raise HTTPException(405, {"code": "AI_STORAGE_UNAVAILABLE"})
    service = (getattr(request.state, "ai_service", None)
               or getattr(request.app.state, "ai_service", None))
    if service is None and write:
        raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"})
    return service


def _collection_service(request):
    ai_service = (getattr(request.state, "ai_service", None)
                  or getattr(request.app.state, "ai_service", None))
    if getattr(getattr(ai_service, "config", None), "data_profile", None) == "PUBLIC_DEMO":
        return (getattr(request.state, "ai_collection_service", None)
                or getattr(request.app.state, "ai_collection_service", None))
    return (getattr(request.state, "collection_service", None)
            or getattr(request.app.state, "collection_service", None))


def _error(exc):
    code = (exc.code if isinstance(exc, AIExecutionError) else
            "AI_STORAGE_UNAVAILABLE" if getattr(exc, "storage_failure", False) else
            "AI_INTERNAL_ERROR")
    status = {
        "AI_KEYWORD_NOT_FOUND": 404,
        "AI_COLLECTION_NOT_FOUND": 404,
        "AI_JOB_NOT_RESUMABLE": 409,
        "AI_PRODUCT_RESULT_EXPIRED": 409,
        "AI_PRODUCT_LIBRARY_FULL": 409,
        "AI_PRODUCT_REFERENCE_LIMIT": 409,
        "AI_INPUT_CHANGED": 409,
        "AI_PREVIEW_NOT_APPLICABLE": 409,
        "AI_PREVIEW_EXPIRED": 409,
        "AI_PREVIEW_INVALID": 409,
        "AI_PROPOSAL_EXPIRED": 409,
        "COLLECTION_NAME_CONFLICT": 409,
        "COLLECTION_CONTENT_CONFLICT": 409,
        "AI_STORAGE_UNAVAILABLE": 503,
        "AI_DISABLED": 503,
        "AI_POLICY_DENIED": 403,
        "AI_INTERNAL_ERROR": 500,
    }.get(code, 422)
    return HTTPException(status, {"code": code})


@router.get("/ai/capabilities")
def ai_capabilities(request: Request):
    service = _service(request)
    if service is None:
        return {"enabled": False, "storage": "UNAVAILABLE", "models": {
            "classification": None, "recommendation": None}, "metadata_verification": {
                "classification": {"status": "NOT_CHECKED", "verified_at": None},
                "recommendation": {"status": "NOT_CHECKED", "verified_at": None}},
            "quota": {"daily_used": None, "daily_limit": None, "minute_used": None,
                      "minute_limit": None}, "provider_retry_at": None,
            "source_policy": None, "provider_quota": None,
            "error_code": "AI_STORAGE_UNAVAILABLE"}
    try:
        return service.capabilities()
    except Exception as exc:
        error_code = ("AI_STORAGE_UNAVAILABLE" if getattr(exc, "storage_failure", False)
                      else "AI_INTERNAL_ERROR")
        return {"enabled": False, "storage": "UNAVAILABLE", "models": {
            "classification": None, "recommendation": None}, "metadata_verification": {
                "classification": {"status": "NOT_CHECKED", "verified_at": None},
                "recommendation": {"status": "NOT_CHECKED", "verified_at": None}},
            "quota": {"daily_used": None, "daily_limit": None, "minute_used": None,
                      "minute_limit": None}, "provider_retry_at": None,
            "source_policy": None, "provider_quota": None,
            "error_code": error_code}


@router.post("/ai/classifications/reclassify")
def reclassify(value: ClassificationInput, request: Request,
               idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    service = _service(request, write=True)
    if idempotency_key is None:
        raise HTTPException(422, {"code": "AI_IDEMPOTENCY_REQUIRED"})
    collection_service = _collection_service(request)
    if collection_service is None:
        raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"})
    scope = {"keyword_ids": value.keyword_ids, "collection_ids": value.collection_ids,
             "include_unassigned": value.include_unassigned}
    try:
        if value.collection_ids or value.include_unassigned:
            resolver = getattr(collection_service.store, "resolve_ai_reclassification_scope", None)
            if resolver is None:
                raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"})
            selected_ids = resolver(**scope)
        else:
            selected_ids = value.keyword_ids
        return service.classify_keyword_ids(
            collection_service.store, selected_ids,
            idempotency_key=idempotency_key, preview=value.preview, scope=scope,
        )
    except HTTPException:
        raise
    except ValueError as exc:
        code = str(exc) if str(exc).startswith("AI_") else "AI_STORAGE_UNAVAILABLE"
        raise HTTPException(422 if code.startswith("AI_RECLASSIFICATION_SCOPE_") else 404,
                            {"code": code}) from None
    except AIExecutionError as exc:
        raise _error(exc) from None
    except Exception as exc:
        raise _error(exc) from None


@router.post("/ai/classifications/previews/{preview_job_id}/apply")
def apply_classification_preview(preview_job_id: str, request: Request):
    service = _service(request, write=True)
    collection_service = _collection_service(request)
    if collection_service is None:
        raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"})
    try:
        return service.apply_classification_preview(collection_service.store, preview_job_id)
    except AIExecutionError as exc:
        raise _error(exc) from None
    except Exception as exc:
        raise _error(exc) from None


@router.post("/ai/recommendations")
def recommendations(value: RecommendationInput, request: Request,
                    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    service = _service(request, write=True)
    if idempotency_key is None:
        raise HTTPException(422, {"code": "AI_IDEMPOTENCY_REQUIRED"})
    collection_service = _collection_service(request)
    if collection_service is None:
        raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"})
    try:
        return service.recommend(
            collection_service.store, value.keyword_ids,
            research_constraints=value.research_constraints,
            idempotency_key=idempotency_key, regenerate=value.regenerate,
        )
    except AIExecutionError as exc:
        raise _error(exc) from None
    except Exception as exc:
        raise _error(exc) from None


@router.get("/ai/product-ideas")
def list_product_ideas(
    request: Request,
    idea_id: str | None = Query(default=None, min_length=32, max_length=32, pattern=r"^[a-f0-9]{32}$"),
    q: str = Query(default="", max_length=100),
    category: str = Query(default="", max_length=120),
    industry: str = Query(default="", max_length=120),
    collection: str = Query(default="", max_length=120),
    created_from: date | None = None,
    created_to: date | None = None,
    updated_from: date | None = None,
    updated_to: date | None = None,
    status: Literal["SAVED", "SHORTLIST", "RESEARCHING", "NEEDS_REVIEW", "VALIDATED", "ARCHIVED"] | None = None,
    favorite: bool | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
):
    service = _service(request)
    if service is None:
        raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"})
    if created_from and created_to and created_from > created_to:
        raise HTTPException(422, {"code": "INVALID_PRODUCT_IDEA_DATE_RANGE"})
    if updated_from and updated_to and updated_from > updated_to:
        raise HTTPException(422, {"code": "INVALID_PRODUCT_IDEA_DATE_RANGE"})
    try:
        return service.list_product_ideas(
            idea_id=idea_id if isinstance(idea_id, str) else "",
            query=q, category=category, industry=industry.casefold().strip(),
            collection=collection.casefold().strip(),
            created_from=created_from.isoformat() if created_from else "",
            created_to=created_to.isoformat() if created_to else "",
            updated_from=updated_from.isoformat() if updated_from else "",
            updated_to=updated_to.isoformat() if updated_to else "",
            status=status or "", favorite=favorite,
            limit=limit, offset=offset,
        )
    except AIExecutionError as exc:
        raise _error(exc) from None
    except Exception as exc:
        raise _error(exc) from None


@router.post("/ai/product-ideas", status_code=201)
def save_product_idea(value: ProductIdeaInput, request: Request):
    service = _service(request, write=True)
    try:
        return service.save_product_idea(value.job_id, value.recommendation_index)
    except AIExecutionError as exc:
        raise _error(exc) from None
    except Exception as exc:
        raise _error(exc) from None


@router.patch("/ai/product-ideas/{idea_id}")
def update_product_idea(idea_id: str, value: ProductIdeaPatch, request: Request):
    service = _service(request, write=True)
    try:
        result = service.update_product_idea(idea_id, value.model_dump(exclude_unset=True))
        if result is None:
            raise HTTPException(404, {"code": "AI_PRODUCT_IDEA_NOT_FOUND"})
        return result
    except HTTPException:
        raise
    except AIExecutionError as exc:
        raise _error(exc) from None
    except Exception as exc:
        raise _error(exc) from None


@router.post("/ai/product-ideas/{idea_id}/references", status_code=201)
def add_product_reference(idea_id: str, value: ProductReferenceInput, request: Request):
    service = _service(request, write=True)
    try:
        result = service.add_product_reference(idea_id, value.model_dump(mode="json"))
        if result is None:
            raise HTTPException(404, {"code": "AI_PRODUCT_IDEA_NOT_FOUND"})
        return result
    except HTTPException:
        raise
    except AIExecutionError as exc:
        raise _error(exc) from None
    except Exception as exc:
        raise _error(exc) from None


@router.patch("/ai/product-ideas/{idea_id}/references/{reference_id}")
def update_product_reference(idea_id: str, reference_id: str,
                             value: ProductReferencePatch, request: Request):
    service = _service(request, write=True)
    try:
        result = service.update_product_reference(
            idea_id, reference_id, value.model_dump(mode="json", exclude_unset=True),
        )
        if result is None:
            raise HTTPException(404, {"code": "AI_PRODUCT_REFERENCE_NOT_FOUND"})
        return result
    except HTTPException:
        raise
    except AIExecutionError as exc:
        raise _error(exc) from None
    except Exception as exc:
        raise _error(exc) from None


@router.delete("/ai/product-ideas/{idea_id}/references/{reference_id}", status_code=204)
def delete_product_reference(idea_id: str, reference_id: str, request: Request):
    service = _service(request, write=True)
    try:
        if not service.delete_product_reference(idea_id, reference_id):
            raise HTTPException(404, {"code": "AI_PRODUCT_REFERENCE_NOT_FOUND"})
    except HTTPException:
        raise
    except AIExecutionError as exc:
        raise _error(exc) from None
    except Exception as exc:
        raise _error(exc) from None


@router.delete("/ai/product-ideas/{idea_id}", status_code=204)
def delete_product_idea(idea_id: str, request: Request):
    service = _service(request, write=True)
    try:
        if not service.delete_product_idea(idea_id):
            raise HTTPException(404, {"code": "AI_PRODUCT_IDEA_NOT_FOUND"})
    except HTTPException:
        raise
    except AIExecutionError as exc:
        raise _error(exc) from None
    except Exception as exc:
        raise _error(exc) from None


@router.get("/ai/jobs/{job_id}")
def get_ai_job(job_id: str, request: Request):
    service = _service(request)
    if service is None:
        raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"})
    try:
        result = service.get_job(job_id)
    except AIExecutionError as exc:
        raise _error(exc) from None
    if result is None:
        raise HTTPException(404, {"code": "AI_JOB_NOT_RESUMABLE"})
    return result


@router.get("/ai/jobs")
def list_ai_jobs(request: Request,
                 task: Literal["classification", "recommendations"] | None = Query(default=None),
                 limit: int = Query(default=20, ge=1, le=100),
                 offset: int = Query(default=0, ge=0, le=1_000_000)):
    service = _service(request)
    if service is None:
        raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"})
    try:
        return service.list_jobs(task=task, limit=limit, offset=offset)
    except ValueError:
        raise HTTPException(422, {"code": "AI_JOB_LIST_INVALID"}) from None
    except AIExecutionError as exc:
        raise _error(exc) from None


@router.post("/ai/jobs/{job_id}/resume")
def resume_ai_job(job_id: str, request: Request):
    service = _service(request, write=True)
    collection_service = _collection_service(request)
    if collection_service is None:
        raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"})
    try:
        return service.resume_job(collection_service.store, job_id)
    except AIExecutionError as exc:
        raise _error(exc) from None
    except Exception as exc:
        raise _error(exc) from None


@router.patch("/ai/proposals/{proposal_id}")
def patch_ai_proposal(proposal_id: str, value: ProposalPatch, request: Request):
    ai_service = _service(request, write=True)
    collection_service = _collection_service(request)
    if collection_service is None:
        raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"})
    try:
        changed = collection_service.store.patch_proposal(
            proposal_id, name=value.name, description=value.description,
            support_ids=value.keyword_ids,
            allowed_sources=getattr(ai_service, "_allowed_sources", None),
        )
    except ValueError as exc:
        code = str(exc)
        if (not code.startswith(("AI_", "INVALID_"))
                and code not in {"COLLECTION_NAME_CONFLICT", "COLLECTION_CONTENT_CONFLICT"}):
            code = "AI_KEYWORD_NOT_FOUND"
        status = (404 if code == "AI_KEYWORD_NOT_FOUND" else
                  403 if code == "AI_POLICY_DENIED" else
                  409 if code in {"AI_PROPOSAL_EXPIRED", "AI_INPUT_CHANGED",
                                  "COLLECTION_NAME_CONFLICT", "COLLECTION_CONTENT_CONFLICT"} else 422)
        raise HTTPException(status, {"code": code}) from None
    except Exception as exc:
        raise _error(exc) from None
    if not changed:
        raise HTTPException(404, {"code": "AI_JOB_NOT_RESUMABLE"})
    return {"proposal_id": proposal_id, "updated": True}
