"""Strict JSON schemas and validators for provider outputs."""

from __future__ import annotations

import json
import math
import re
from copy import deepcopy

MAX_RECOMMENDATION_LIST_ITEMS = 24

CLASSIFICATION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["classifications", "proposals"],
    "properties": {
        "classifications": {
            "type": "array",
            "minItems": 0,
            "maxItems": 40,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["keyword_id", "collection_id", "score", "reason"],
                "properties": {
                    "keyword_id": {"type": "string"},
                    "collection_id": {"type": ["string", "null"]},
                    "score": {"type": "number", "minimum": 0, "maximum": 1},
                    "reason": {"type": "string", "maxLength": 400},
                },
            },
        },
        "proposals": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "description", "keyword_ids", "reason", "score",
                             "uncertainty"],
                "properties": {
                    "name": {"type": "string", "minLength": 3, "maxLength": 80},
                    "description": {"type": "string", "maxLength": 1200},
                    "keyword_ids": {"type": "array", "minItems": 2, "uniqueItems": True,
                                     "items": {"type": "string"}},
                    "reason": {"type": "string", "minLength": 1, "maxLength": 500},
                    "score": {"type": "number", "minimum": 0, "maximum": 1},
                    "uncertainty": {"type": "string", "minLength": 1, "maxLength": 500},
                },
            },
        },
    },
}

COMPACT_CLASSIFICATION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["existing", "new", "excluded", "unclassified"],
    "properties": {
        "existing": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["id", "keywords"],
            "properties": {
                "id": {"type": "integer"},
                "keywords": {"type": "array", "items": {"type": "integer"}},
            },
        }},
        "new": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["name", "keywords"],
            "properties": {
                "name": {"type": "string", "minLength": 3, "maxLength": 80},
                "keywords": {"type": "array", "items": {"type": "integer"}},
            },
        }},
        "excluded": {"type": "array", "items": {"type": "integer"}},
        "unclassified": {"type": "array", "items": {"type": "integer"}},
    },
}

RECOMMENDATION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["recommendations"],
    "properties": {
        "recommendations": {
            "type": "array",
            "minItems": 0,
            "maxItems": 1_000_000,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["product_name", "product_category", "product_physicality",
                             "material_state", "physical_form_type", "physical_form",
                             "intended_use", "assumptions", "unknowns", "research_requirements",
                             "related_keyword_ids",
                             "supporting_evidence_ids", "why_this_product", "consumer_segment",
                             "consumer_use_case_hypothesis", "commercial_opportunity_hypothesis",
                             "seasonality", "possible_materials", "manufacturing_considerations",
                             "export_considerations", "competition_risks", "ip_risks",
                             "regulatory_risks", "uncertainty", "research_steps"],
                "properties": {
                    "product_name": {"type": "string", "minLength": 2, "maxLength": 120},
                    "product_category": {"type": "string", "minLength": 2, "maxLength": 120},
                    "product_physicality": {"type": "string", "enum": [
                        "PHYSICAL_PRODUCT", "NONPHYSICAL_PRODUCT", "UNKNOWN",
                    ]},
                    "material_state": {"type": "string", "enum": [
                        "SOLID", "LIQUID", "POWDER", "GRANULAR", "GEL", "MIXED", "UNKNOWN",
                    ]},
                    "physical_form_type": {"type": "string", "enum": [
                        "FINISHED_GOOD", "COMPONENT", "MATERIAL", "CONSUMABLE",
                        "PACKAGING", "ASSEMBLY", "UNKNOWN",
                    ]},
                    "physical_form": {"type": "string", "minLength": 3, "maxLength": 300},
                    "intended_use": {"type": "string", "minLength": 3, "maxLength": 300},
                    "assumptions": {"type": "array", "maxItems": MAX_RECOMMENDATION_LIST_ITEMS,
                                    "items": {"type": "string", "maxLength": 300}},
                    "unknowns": {"type": "array", "maxItems": MAX_RECOMMENDATION_LIST_ITEMS,
                                 "items": {"type": "string", "maxLength": 300}},
                    "research_requirements": {"type": "array", "minItems": 1,
                                               "maxItems": MAX_RECOMMENDATION_LIST_ITEMS,
                                               "items": {"type": "string", "maxLength": 300}},
                    "related_keyword_ids": {"type": "array", "minItems": 1,
                                             "uniqueItems": True,
                                             "items": {"type": "string"}},
                    "supporting_evidence_ids": {"type": "array",
                                                "minItems": 1, "uniqueItems": True,
                                                "items": {"type": "string"}},
                    "why_this_product": {"type": "string", "minLength": 1, "maxLength": 700},
                    "consumer_segment": {"type": "string", "minLength": 1, "maxLength": 300},
                    "consumer_use_case_hypothesis": {"type": "string", "minLength": 1, "maxLength": 300},
                    "commercial_opportunity_hypothesis": {"type": "string", "minLength": 1, "maxLength": 300},
                    "seasonality": {"type": "string", "maxLength": 300},
                    "possible_materials": {"type": "array", "minItems": 1,
                                            "maxItems": MAX_RECOMMENDATION_LIST_ITEMS,
                                            "items": {"type": "string", "maxLength": 120}},
                    "manufacturing_considerations": {"type": "array", "minItems": 1,
                                                      "maxItems": MAX_RECOMMENDATION_LIST_ITEMS,
                                                      "items": {"type": "string", "maxLength": 300}},
                    "export_considerations": {"type": "array", "minItems": 1,
                                              "maxItems": MAX_RECOMMENDATION_LIST_ITEMS,
                                              "items": {"type": "string", "maxLength": 300}},
                    "competition_risks": {"type": "array",
                                          "maxItems": MAX_RECOMMENDATION_LIST_ITEMS,
                                          "items": {"type": "string", "maxLength": 300}},
                    "ip_risks": {"type": "array", "minItems": 1,
                                 "maxItems": MAX_RECOMMENDATION_LIST_ITEMS,
                                 "items": {"type": "string", "maxLength": 300}},
                    "regulatory_risks": {"type": "array",
                                          "maxItems": MAX_RECOMMENDATION_LIST_ITEMS,
                                          "items": {"type": "string", "maxLength": 300}},
                    "uncertainty": {"type": "string", "minLength": 1, "maxLength": 500},
                    "research_steps": {"type": "array", "minItems": 1,
                                       "maxItems": MAX_RECOMMENDATION_LIST_ITEMS,
                                       "items": {"type": "string", "maxLength": 300,
                                                  "pattern": r"^.+\?\s*$"}},
                },
            },
        },
    },
}

_UNSUPPORTED_NUMERIC_METRIC = re.compile(
    r"(?:\$\s*\d|\bUSD\s*\d|\b\d+(?:[.,]\d+)?\s*dollars?\b|"
    r"\b\d+(?:[.,]\d+)?\s*(?:%|percent|million|billion|thousand)\b)",
    re.IGNORECASE,
)
_NUMERIC_LITERAL = re.compile(r"\b\d{2,}\b")
_NONPHYSICAL_PRODUCT_CONCEPT = re.compile(
    r"\b(?:software|mobile application|web application|apps?|online services?|"
    r"consulting|consultancy|services?|courses?|training programs?|e-books?|ebooks?|"
    r"digital downloads?|digital products?|webinars?|subscriptions?|SaaS|"
    r"streaming content| downloadable templates?)\b",
    re.IGNORECASE,
)
_UNSUPPORTED_COMMERCIAL_ASSERTION = re.compile(
    r"\bguarantee(?:d)?(?:\s+\w+){0,3}\s+(?:sales?|revenue|buyers?|profits?|margins?)\b|"
    r"\b(?:estimated|projected|forecast|predicted)\s+(?:\w+\s+){0,3}"
    r"(?:sales?|revenue|market size|demand|buyers?|profit|margin)\b|"
    r"\b(?:demand|sales?|revenue|profit(?:ability)?|margins?|buyers?|conversion|"
    r"market size|price|pricing)\b(?:\s+\w+){0,2}\s+"
    r"(?:is|are|was|were|will be|has been|have been)\s+"
    r"(?:high|low|strong|growing|increasing|increased|rising|guaranteed|profitable|"
    r"competitive|popular|surging|booming|proven|certain)\b|"
    r"\b(?:buyers?|customers?|shoppers?|consumers?)\s+(?:prefer|want|choose|purchase|buy|seek)\b|"
    r"\b(?:peak|high|strong|rising|growing|increased|surging|booming)\s+"
    r"(?:demand|sales?|revenue|buyer interest|purchase intent)\b|"
    r"\btrending\b|"
    r"\b(?:consumers?|buyers?|customers?|shoppers?)\s+(?:show|express|demonstrate)\s+"
    r"(?:interest|demand|preference|intent)\b|"
    r"\b(?:Vietnam|Vietnamese|United States|U\.?S\.?|US)\b"
    r"(?:\s+\w+){0,5}\s+\b(?:abundant|skilled|strong|established|robust|growing)\s+"
    r"(?:\w+\s+){0,4}(?:resources?|workers?|industry|manufacturing|supply chain)\b|"
    r"\b(?:Vietnam|Vietnamese|United States|U\.?S\.?|US)\s+(?:excels?|speciali[sz]es|"
    r"is\s+(?:known|renowned|famous)\s+for|has\s+(?:a\s+)?(?:strong|established|large|growing|robust)\s+"
    r"(?:industry|supply chain|manufacturing base))\b|"
    r"\b(?:is|are|was|were|has been|have been)\s+(?:not\s+)?certified\b|"
    r"\bcertified\s+(?:product|goods?|item)\b",
    re.IGNORECASE,
)


class InvalidAIOutput(ValueError):
    """Output contract failure carrying bounded, content-free diagnostics."""

    def __init__(self, reason_code, *, field_path="$", expected_constraint="valid_output",
                 validation_stage="APPLICATION", reference_category=None,
                 reference_status=None):
        super().__init__(reason_code)
        self.diagnostics = {
            "validation_stage": validation_stage,
            "reason_code": reason_code,
            "field_path": field_path,
            "expected_constraint": expected_constraint,
        }
        if reference_category is not None:
            self.diagnostics["reference_category"] = reference_category
        if reference_status is not None:
            self.diagnostics["reference_status"] = reference_status


def classification_schema_for(*, keyword_ids, collection_ids, evidence_ids):
    schema = deepcopy(CLASSIFICATION_SCHEMA)
    keyword_ids = sorted(set(keyword_ids))
    collection_ids = sorted(set(collection_ids))
    rows = schema["properties"]["classifications"]
    rows.update(minItems=len(keyword_ids), maxItems=len(keyword_ids))
    row_properties = rows["items"]["properties"]
    row_properties["keyword_id"]["enum"] = keyword_ids
    row_properties["collection_id"]["enum"] = [None, *collection_ids]
    proposal_array = schema["properties"]["proposals"]
    proposal_array.update(minItems=0, maxItems=len(keyword_ids) // 2)
    if len(keyword_ids) >= 2:
        proposal = proposal_array["items"]["properties"]
        proposal["keyword_ids"].update(maxItems=len(keyword_ids), uniqueItems=True)
        proposal["keyword_ids"]["items"]["enum"] = keyword_ids
    return schema


def compact_classification_schema_for(*, keyword_ids, collection_ids):
    """Build the compact Collection-bucket response schema using short integer IDs."""
    keyword_ids = sorted(set(keyword_ids))
    collection_ids = sorted(set(collection_ids))
    schema = deepcopy(COMPACT_CLASSIFICATION_SCHEMA)
    keyword_enum = {"type": "integer", "enum": keyword_ids}
    existing = schema["properties"]["existing"]
    existing.update(maxItems=len(collection_ids))
    existing_item = existing["items"]["properties"]
    existing_item["id"].update(enum=collection_ids or [0])
    existing_item["keywords"].update(minItems=1, maxItems=len(keyword_ids), uniqueItems=True)
    existing_item["keywords"]["items"] = deepcopy(keyword_enum)
    new = schema["properties"]["new"]
    new.update(maxItems=len(keyword_ids) // 2)
    new_item = new["items"]["properties"]["keywords"]
    new_item.update(minItems=2, maxItems=len(keyword_ids), uniqueItems=True)
    new_item["items"] = deepcopy(keyword_enum)
    for field in ("excluded", "unclassified"):
        schema["properties"][field].update(maxItems=len(keyword_ids), uniqueItems=True)
        schema["properties"][field]["items"] = deepcopy(keyword_enum)
    return schema


def provider_json_schema(value):
    """Project the schema to provider-supported JSON Schema keywords.

    Recommendation cardinality is part of the provider output contract and is
    retained. `uniqueItems` remains application-enforced for every task.
    """
    preserve_array_bounds = (
        isinstance(value, dict)
        and value.get("required") == ["recommendations"]
        and isinstance(value.get("properties"), dict)
        and set(value["properties"]) == {"recommendations"}
    )

    def project(item):
        if isinstance(item, dict):
            return {key: project(child) for key, child in item.items()
                    if key != "uniqueItems"
                    and (preserve_array_bounds or key not in {"minItems", "maxItems"})}
        if isinstance(item, list):
            return [project(child) for child in item]
        return item

    return project(value)


def recommendation_schema_for(*, keyword_ids, evidence_ids):
    schema = deepcopy(RECOMMENDATION_SCHEMA)
    keyword_ids = sorted(set(keyword_ids))
    evidence_ids = sorted(set(evidence_ids))
    schema["properties"]["recommendations"].update(
        minItems=0, maxItems=max(1, len(keyword_ids)),
    )
    row = schema["properties"]["recommendations"]["items"]["properties"]
    row["related_keyword_ids"].update(maxItems=len(keyword_ids), uniqueItems=True)
    row["related_keyword_ids"]["items"]["enum"] = keyword_ids
    row["supporting_evidence_ids"].update(
        minItems=1, maxItems=len(evidence_ids), uniqueItems=True,
    )
    row["supporting_evidence_ids"]["items"]["enum"] = evidence_ids
    return schema


def _reject_constant(_value):
    raise InvalidAIOutput("INVALID_JSON_NUMBER", validation_stage="JSON_PARSE",
                          expected_constraint="finite_json_number")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidAIOutput("DUPLICATE_JSON_KEY", validation_stage="JSON_PARSE",
                                  expected_constraint="unique_object_keys")
        result[key] = value
    return result


def parse_json(text: str):
    if not isinstance(text, str):
        raise InvalidAIOutput("INVALID_JSON_TYPE", validation_stage="JSON_PARSE",
                              expected_constraint="utf8_json_string")
    try:
        encoded_length = len(text.encode("utf-8", "strict"))
    except UnicodeError as exc:
        raise InvalidAIOutput("INVALID_JSON_ENCODING", validation_stage="JSON_PARSE",
                              expected_constraint="valid_utf8") from exc
    if encoded_length > 1_000_000:
        raise InvalidAIOutput("OUTPUT_TOO_LARGE", validation_stage="JSON_PARSE",
                              expected_constraint="utf8_bytes_at_most_1000000")
    try:
        return json.loads(text, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
        raise InvalidAIOutput("INVALID_JSON", validation_stage="JSON_PARSE",
                              expected_constraint="valid_utf8_json") from exc


def _bounded_text(value, maximum, *, minimum=0):
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum:
        return False
    try:
        value.encode("utf-8", "strict")
    except UnicodeError:
        return False
    return not any(ord(character) < 32 and character not in "\n\t" for character in value)


def _score(value):
    return (type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1)


def validate_classification(value, *, keyword_ids, collection_ids, evidence_ids,
                             evidence_by_keyword=None, keyword_text_by_id=None):
    if not isinstance(value, dict) or set(value) != {"classifications", "proposals"}:
        raise InvalidAIOutput("UNEXPECTED_OBJECT_FIELDS", field_path="$",
                              expected_constraint="classifications_and_proposals_only")
    rows, proposals = value["classifications"], value["proposals"]
    expected = set(keyword_ids)
    if not isinstance(rows, list):
        raise InvalidAIOutput("INVALID_LIST", field_path="classifications",
                              expected_constraint="array_of_classification_rows")
    if not isinstance(proposals, list) or len(proposals) > len(expected) // 2:
        raise InvalidAIOutput("LIST_LENGTH_OUT_OF_RANGE", field_path="proposals",
                              expected_constraint="zero_to_half_keyword_count")
    actual_ids = {row.get("keyword_id") for row in rows
                  if isinstance(row, dict) and isinstance(row.get("keyword_id"), str)}
    missing_ids, unknown_ids = expected - actual_ids, actual_ids - expected
    if len(rows) != len(expected) or missing_ids or unknown_ids:
        raise InvalidAIOutput(
            "CLASSIFICATION_SET_MISMATCH", field_path="classifications",
            expected_constraint="exactly_one_row_per_requested_keyword_id",
            reference_category="KEYWORD_ID",
            reference_status="MISSING" if missing_ids else "UNKNOWN",
        )

    normalized = {}
    row_fields = {"keyword_id", "collection_id", "score", "reason"}
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or set(row) != row_fields:
            raise InvalidAIOutput("INVALID_OBJECT_FIELDS", field_path=f"classifications[{index}]",
                                  expected_constraint="classification_row_contract")
        keyword_id, collection_id = row["keyword_id"], row["collection_id"]
        if keyword_id in normalized:
            raise InvalidAIOutput("DUPLICATE_REFERENCE", field_path=f"classifications[{index}].keyword_id",
                                  expected_constraint="unique_requested_keyword_id",
                                  reference_category="KEYWORD_ID", reference_status="DUPLICATE")
        if collection_id is not None and (not isinstance(collection_id, str)
                                          or collection_id not in collection_ids):
            raise InvalidAIOutput("UNKNOWN_REFERENCE",
                                  field_path=f"classifications[{index}].collection_id",
                                  expected_constraint="null_or_known_collection_id",
                                  reference_category="COLLECTION_ID", reference_status="UNKNOWN")
        if row["score"] is not None and not _score(row["score"]):
            raise InvalidAIOutput("INVALID_SCORE", field_path=f"classifications[{index}].score",
                                  expected_constraint="finite_number_between_0_and_1")
        if not _bounded_text(row["reason"], 400):
            raise InvalidAIOutput("INVALID_TEXT_LENGTH_OR_ENCODING",
                                  field_path=f"classifications[{index}].reason",
                                  expected_constraint="utf8_string_at_most_400")
        allowed_numeric_literals = ()
        if isinstance(keyword_text_by_id, dict):
            allowed_numeric_literals = _NUMERIC_LITERAL.findall(
                keyword_text_by_id.get(keyword_id, "")
            )
        claim_reason = _unsupported_claim_reason(
            row["reason"], allowed_numeric_literals=allowed_numeric_literals,
        )
        if claim_reason:
            raise InvalidAIOutput(claim_reason, field_path=f"classifications[{index}].reason",
                                  expected_constraint="no_unverified_numeric_or_commercial_claim")
        normalized[keyword_id] = {
            "keyword_id": keyword_id, "collection_id": collection_id,
            "score": float(row["score"]) if row["score"] is not None else None,
            "reason": row["reason"].strip(),
        }

    checked_proposals, proposed_ids = [], set()
    proposal_fields = {"name", "description", "keyword_ids", "reason", "score", "uncertainty"}
    for index, proposal in enumerate(proposals):
        base_path = f"proposals[{index}]"
        if not isinstance(proposal, dict) or set(proposal) != proposal_fields:
            raise InvalidAIOutput("INVALID_OBJECT_FIELDS", field_path=base_path,
                                  expected_constraint="proposal_contract")
        members = proposal["keyword_ids"]
        if not isinstance(members, list) or len(members) < 2 or len(members) > len(expected):
            raise InvalidAIOutput("LIST_LENGTH_OUT_OF_RANGE", field_path=f"{base_path}.keyword_ids",
                                  expected_constraint="two_to_keyword_count_items")
        if any(not isinstance(item, str) for item in members):
            raise InvalidAIOutput("INVALID_REFERENCE_TYPE", field_path=f"{base_path}.keyword_ids",
                                  expected_constraint="string_keyword_ids",
                                  reference_category="KEYWORD_ID", reference_status="UNKNOWN")
        if len(members) != len(set(members)):
            raise InvalidAIOutput("DUPLICATE_REFERENCE", field_path=f"{base_path}.keyword_ids",
                                  expected_constraint="unique_keyword_ids",
                                  reference_category="KEYWORD_ID", reference_status="DUPLICATE")
        if any(item not in expected for item in members):
            raise InvalidAIOutput("UNKNOWN_REFERENCE", field_path=f"{base_path}.keyword_ids",
                                  expected_constraint="requested_keyword_ids_only",
                                  reference_category="KEYWORD_ID", reference_status="UNKNOWN")
        if any(normalized[item]["collection_id"] is not None or item in proposed_ids for item in members):
            raise InvalidAIOutput("UNSUPPORTED_REFERENCE", field_path=f"{base_path}.keyword_ids",
                                  expected_constraint="unassigned_nonoverlapping_keyword_ids",
                                  reference_category="KEYWORD_ID", reference_status="UNSUPPORTED")
        text_constraints = {
            "name": (80, 3), "description": (1200, 0),
            "reason": (500, 1), "uncertainty": (500, 1),
        }
        for field, (maximum, minimum) in text_constraints.items():
            if not _bounded_text(proposal[field], maximum, minimum=minimum):
                raise InvalidAIOutput("INVALID_TEXT_LENGTH_OR_ENCODING",
                                      field_path=f"{base_path}.{field}",
                                      expected_constraint=f"utf8_string_{minimum}_to_{maximum}")
        if proposal["score"] is not None and not _score(proposal["score"]):
            raise InvalidAIOutput("INVALID_SCORE", field_path=f"{base_path}.score",
                                  expected_constraint="finite_number_between_0_and_1")
        for field in ("name", "description", "reason", "uncertainty"):
            allowed_numeric_literals = ()
            if isinstance(keyword_text_by_id, dict):
                support_text = " ".join(keyword_text_by_id.get(item, "") for item in members)
                allowed_numeric_literals = _NUMERIC_LITERAL.findall(support_text)
            claim_reason = _unsupported_claim_reason(
                proposal[field], allowed_numeric_literals=allowed_numeric_literals,
            )
            if claim_reason:
                raise InvalidAIOutput(claim_reason, field_path=f"{base_path}.{field}",
                                      expected_constraint="no_unverified_numeric_or_commercial_claim")
        proposed_ids.update(members)
        checked_proposals.append({
            "name": proposal["name"].strip(), "description": proposal["description"].strip(),
            "keyword_ids": list(members), "reason": proposal["reason"].strip(),
            "score": float(proposal["score"]) if proposal["score"] is not None else None,
            "uncertainty": proposal["uncertainty"].strip(),
        })
    return {"classifications": list(normalized.values()), "proposals": checked_proposals}


def validate_compact_classification(value, *, keyword_ids_by_short_id,
                                    collection_ids_by_short_id,
                                    keyword_text_by_id=None):
    """Validate compact Collection buckets and expand IDs for existing backend contracts."""
    if not isinstance(value, dict) or set(value) != {"existing", "new", "excluded", "unclassified"}:
        raise InvalidAIOutput("UNEXPECTED_OBJECT_FIELDS", field_path="$",
                              expected_constraint="compact_classification_contract")
    expected = set(keyword_ids_by_short_id)
    seen = {}

    def record(short_id, destination, path):
        if type(short_id) is not int or short_id not in keyword_ids_by_short_id:
            raise InvalidAIOutput("UNKNOWN_REFERENCE", field_path=path,
                                  expected_constraint="known_short_keyword_id",
                                  reference_category="KEYWORD_ID", reference_status="UNKNOWN")
        if short_id in seen:
            raise InvalidAIOutput("DUPLICATE_REFERENCE", field_path=path,
                                  expected_constraint="exactly_one_keyword_bucket",
                                  reference_category="KEYWORD_ID", reference_status="DUPLICATE")
        seen[short_id] = destination

    rows, proposals = [], []
    existing = value["existing"]
    new = value["new"]
    excluded = value["excluded"]
    unclassified = value["unclassified"]
    if not all(isinstance(items, list) for items in (existing, new, excluded, unclassified)):
        raise InvalidAIOutput("INVALID_LIST", field_path="$",
                              expected_constraint="compact_classification_arrays")
    if len(new) > len(expected) // 2:
        raise InvalidAIOutput("LIST_LENGTH_OUT_OF_RANGE", field_path="new",
                              expected_constraint="zero_to_half_keyword_count")

    for index, bucket in enumerate(existing):
        path = f"existing[{index}]"
        if not isinstance(bucket, dict) or set(bucket) != {"id", "keywords"}:
            raise InvalidAIOutput("INVALID_OBJECT_FIELDS", field_path=path,
                                  expected_constraint="existing_collection_bucket")
        collection_short_id = bucket["id"]
        if (type(collection_short_id) is not int
                or collection_short_id not in collection_ids_by_short_id):
            raise InvalidAIOutput("UNKNOWN_REFERENCE", field_path=f"{path}.id",
                                  expected_constraint="known_short_collection_id",
                                  reference_category="COLLECTION_ID", reference_status="UNKNOWN")
        if not isinstance(bucket["keywords"], list) or not bucket["keywords"]:
            raise InvalidAIOutput("INVALID_LIST", field_path=f"{path}.keywords",
                                  expected_constraint="nonempty_keyword_id_array")
        for offset, short_id in enumerate(bucket["keywords"]):
            record(short_id, collection_ids_by_short_id[collection_short_id],
                   f"{path}.keywords[{offset}]")

    for index, bucket in enumerate(new):
        path = f"new[{index}]"
        if not isinstance(bucket, dict) or set(bucket) != {"name", "keywords"}:
            raise InvalidAIOutput("INVALID_OBJECT_FIELDS", field_path=path,
                                  expected_constraint="new_collection_bucket")
        name = bucket["name"]
        members = bucket["keywords"]
        if not _bounded_text(name, 80, minimum=3):
            raise InvalidAIOutput("INVALID_TEXT_LENGTH_OR_ENCODING", field_path=f"{path}.name",
                                  expected_constraint="utf8_string_3_to_80")
        if not isinstance(members, list) or len(members) < 2:
            raise InvalidAIOutput("LIST_LENGTH_OUT_OF_RANGE", field_path=f"{path}.keywords",
                                  expected_constraint="at_least_two_keyword_ids")
        proposal_ids = []
        for offset, short_id in enumerate(members):
            record(short_id, None, f"{path}.keywords[{offset}]")
            proposal_ids.append(keyword_ids_by_short_id[short_id])
        support_text = " ".join((keyword_text_by_id or {}).get(item, "") for item in proposal_ids)
        allowed_digits = _NUMERIC_LITERAL.findall(support_text)
        reason = _unsupported_claim_reason(name, allowed_numeric_literals=allowed_digits)
        if reason:
            raise InvalidAIOutput(reason, field_path=f"{path}.name",
                                  expected_constraint="no_unverified_numeric_or_commercial_claim")
        proposals.append({
            "name": name.strip(), "description": "",
            "keyword_ids": proposal_ids,
            "reason": "Grouped by compact AI classification.",
            "score": None,
            "uncertainty": "Semantic grouping only; supporting evidence still requires review.",
        })

    for field, collection_id in (("excluded", None), ("unclassified", None)):
        for index, short_id in enumerate(value[field]):
            record(short_id, collection_id, f"{field}[{index}]")

    if set(seen) != expected:
        raise InvalidAIOutput("CLASSIFICATION_SET_MISMATCH", field_path="$",
                              expected_constraint="exactly_one_bucket_per_keyword_id",
                              reference_category="KEYWORD_ID",
                              reference_status="MISSING" if expected - set(seen) else "UNKNOWN")
    for short_id, collection_id in seen.items():
        keyword_id = keyword_ids_by_short_id[short_id]
        rows.append({
            "keyword_id": keyword_id,
            "collection_id": collection_id,
            "score": None,
            "reason": "Assigned by compact AI classification." if collection_id else "No Collection assigned.",
        })
    return {"classifications": rows, "proposals": proposals,
            "excluded_keyword_ids": [keyword_ids_by_short_id[item] for item in value["excluded"]],
            "unclassified_keyword_ids": [keyword_ids_by_short_id[item] for item in value["unclassified"]]}


def validate_recommendations(value, *, keyword_ids, evidence_ids, evidence_by_keyword=None,
                             keyword_text_by_id=None):
    if not isinstance(value, dict) or set(value) != {"recommendations"}:
        raise InvalidAIOutput("UNEXPECTED_OBJECT_FIELDS", field_path="$",
                              expected_constraint="recommendations_only")
    rows = value["recommendations"]
    if not isinstance(rows, list) or not 0 <= len(rows) <= max(1, len(set(keyword_ids))):
        raise InvalidAIOutput("LIST_LENGTH_OUT_OF_RANGE", field_path="recommendations",
                              expected_constraint="between_0_and_keyword_count")
    result = []
    required = {
        "product_name", "product_category", "product_physicality", "material_state",
        "physical_form_type", "physical_form", "intended_use", "assumptions", "unknowns",
        "research_requirements", "related_keyword_ids", "supporting_evidence_ids",
        "why_this_product", "consumer_segment", "consumer_use_case_hypothesis",
        "commercial_opportunity_hypothesis", "seasonality", "possible_materials",
        "manufacturing_considerations", "export_considerations", "competition_risks", "ip_risks",
        "regulatory_risks", "uncertainty", "research_steps",
    }
    text_fields = ("product_name", "product_category", "physical_form", "intended_use",
                   "why_this_product", "consumer_segment",
                   "consumer_use_case_hypothesis", "commercial_opportunity_hypothesis",
                   "seasonality", "uncertainty")
    list_fields = ("assumptions", "unknowns", "research_requirements", "possible_materials",
                   "manufacturing_considerations", "export_considerations",
                   "competition_risks", "ip_risks", "regulatory_risks", "research_steps")
    text_limits = {
        "product_name": (120, 2), "product_category": (120, 2),
        "physical_form": (300, 3), "intended_use": (300, 3),
        "why_this_product": (700, 1), "consumer_segment": (300, 1),
        "consumer_use_case_hypothesis": (300, 1),
        "commercial_opportunity_hypothesis": (300, 1),
        "seasonality": (300, 0), "uncertainty": (500, 1),
    }
    item_limits = {"possible_materials": 120, "manufacturing_considerations": 300,
                   "export_considerations": 300, "competition_risks": 300,
                   "ip_risks": 300, "regulatory_risks": 300, "research_steps": 300,
                   "assumptions": 300, "unknowns": 300, "research_requirements": 300}
    for index, row in enumerate(rows):
        base_path = f"recommendations[{index}]"
        if not isinstance(row, dict) or set(row) != required:
            raise InvalidAIOutput("INVALID_OBJECT_FIELDS", field_path=base_path,
                                  expected_constraint="recommendation_contract")
        for field, (maximum, minimum) in text_limits.items():
            if not _bounded_text(row[field], maximum, minimum=minimum):
                raise InvalidAIOutput("INVALID_TEXT_LENGTH_OR_ENCODING",
                                      field_path=f"{base_path}.{field}",
                                      expected_constraint=f"utf8_string_{minimum}_to_{maximum}")
        for field, maximum_item_length in item_limits.items():
            values = row[field]
            if not isinstance(values, list):
                raise InvalidAIOutput("INVALID_LIST_TYPE", field_path=f"{base_path}.{field}",
                                      expected_constraint="array_of_strings")
            if len(values) > MAX_RECOMMENDATION_LIST_ITEMS:
                raise InvalidAIOutput(
                    "OUTPUT_RESOURCE_LIMIT_EXCEEDED", field_path=f"{base_path}.{field}",
                    expected_constraint=(
                        f"at_most_{MAX_RECOMMENDATION_LIST_ITEMS}_items_per_list"
                    ),
                )
            if field in {"possible_materials", "manufacturing_considerations",
                         "export_considerations", "ip_risks", "research_steps",
                         "research_requirements"} and not values:
                raise InvalidAIOutput(
                    "MISSING_REQUIRED_CONTENT", field_path=f"{base_path}.{field}",
                    expected_constraint="one_or_more_researchable_items",
                )
            for item_index, item in enumerate(values):
                item_path = f"{base_path}.{field}[{item_index}]"
                if not isinstance(item, str):
                    raise InvalidAIOutput(
                        "INVALID_LIST_ITEM_TYPE", field_path=item_path,
                        expected_constraint="utf8_string_item",
                    )
                if not _bounded_text(item, maximum_item_length, minimum=1):
                    raise InvalidAIOutput(
                        "INVALID_LIST_ITEM_LENGTH_OR_ENCODING", field_path=item_path,
                        expected_constraint=f"utf8_string_1_to_{maximum_item_length}",
                    )
        related, refs = row["related_keyword_ids"], row["supporting_evidence_ids"]
        if not isinstance(related, list) or not related:
            raise InvalidAIOutput("MISSING_REFERENCE", field_path=f"{base_path}.related_keyword_ids",
                                  expected_constraint="one_or_more_known_keyword_ids",
                                  reference_category="KEYWORD_ID", reference_status="MISSING")
        if any(not isinstance(item, str) for item in related):
            raise InvalidAIOutput("INVALID_REFERENCE_TYPE",
                                  field_path=f"{base_path}.related_keyword_ids",
                                  expected_constraint="string_keyword_ids",
                                  reference_category="KEYWORD_ID", reference_status="UNKNOWN")
        if len(related) != len(set(related)):
            raise InvalidAIOutput("DUPLICATE_REFERENCE",
                                  field_path=f"{base_path}.related_keyword_ids",
                                  expected_constraint="unique_keyword_ids",
                                  reference_category="KEYWORD_ID", reference_status="DUPLICATE")
        if any(item not in keyword_ids for item in related):
            raise InvalidAIOutput("UNKNOWN_REFERENCE",
                                  field_path=f"{base_path}.related_keyword_ids",
                                  expected_constraint="known_keyword_ids_only",
                                  reference_category="KEYWORD_ID", reference_status="UNKNOWN")
        if isinstance(keyword_text_by_id, dict):
            product_key = re.sub(r"[^\w]+", " ", row["product_name"].casefold()).strip()
            related_keyword_keys = {
                re.sub(r"[^\w]+", " ", keyword_text_by_id.get(keyword_id, "").casefold()).strip()
                for keyword_id in related
                if isinstance(keyword_text_by_id.get(keyword_id), str)
            }
            if product_key and product_key in related_keyword_keys:
                raise InvalidAIOutput(
                    "PRODUCT_ECHOES_KEYWORD", field_path=f"{base_path}.product_name",
                    expected_constraint="concrete_physical_product_distinct_from_keyword",
                )
        if (not isinstance(row["product_physicality"], str)
                or row["product_physicality"] not in {
                "PHYSICAL_PRODUCT", "NONPHYSICAL_PRODUCT", "UNKNOWN"}):
            raise InvalidAIOutput(
                "INVALID_PRODUCT_PHYSICALITY_CLASSIFICATION",
                field_path=f"{base_path}.product_physicality",
                expected_constraint="physical_nonphysical_or_unknown_enum",
            )
        material_states = {"SOLID", "LIQUID", "POWDER", "GRANULAR", "GEL", "MIXED", "UNKNOWN"}
        form_types = {"FINISHED_GOOD", "COMPONENT", "MATERIAL", "CONSUMABLE",
                      "PACKAGING", "ASSEMBLY", "UNKNOWN"}
        if not isinstance(row["material_state"], str) or row["material_state"] not in material_states:
            raise InvalidAIOutput("INVALID_MATERIAL_STATE", field_path=f"{base_path}.material_state",
                                  expected_constraint="material_state_enum")
        if not isinstance(row["physical_form_type"], str) or row["physical_form_type"] not in form_types:
            raise InvalidAIOutput("INVALID_PHYSICAL_FORM_TYPE",
                                  field_path=f"{base_path}.physical_form_type",
                                  expected_constraint="physical_form_type_enum")
        nonphysical_field = next((field for field in (
            "product_name", "product_category", "physical_form", "intended_use",
        ) if _NONPHYSICAL_PRODUCT_CONCEPT.search(row[field])), None)
        if row["product_physicality"] == "NONPHYSICAL_PRODUCT" or nonphysical_field:
            raise InvalidAIOutput(
                "NONPHYSICAL_PRODUCT_CONCEPT",
                field_path=f"{base_path}.{nonphysical_field or 'product_physicality'}",
                expected_constraint="physical_good_not_service_software_course_or_digital_product",
            )
        if not isinstance(refs, list) or not refs:
            raise InvalidAIOutput("MISSING_REFERENCE",
                                  field_path=f"{base_path}.supporting_evidence_ids",
                                  expected_constraint="one_or_more_known_evidence_ids",
                                  reference_category="EVIDENCE_ID", reference_status="MISSING")
        if any(not isinstance(item, str) for item in refs):
            raise InvalidAIOutput("INVALID_REFERENCE_TYPE",
                                  field_path=f"{base_path}.supporting_evidence_ids",
                                  expected_constraint="string_evidence_ids",
                                  reference_category="EVIDENCE_ID", reference_status="UNKNOWN")
        if len(refs) != len(set(refs)):
            raise InvalidAIOutput("DUPLICATE_REFERENCE",
                                  field_path=f"{base_path}.supporting_evidence_ids",
                                  expected_constraint="unique_evidence_ids",
                                  reference_category="EVIDENCE_ID", reference_status="DUPLICATE")
        if any(item not in evidence_ids for item in refs):
            raise InvalidAIOutput("UNKNOWN_REFERENCE",
                                  field_path=f"{base_path}.supporting_evidence_ids",
                                  expected_constraint="known_evidence_ids_only",
                                  reference_category="EVIDENCE_ID", reference_status="UNKNOWN")
        if evidence_by_keyword is not None:
            related_evidence = {reference for keyword_id in related
                                for reference in evidence_by_keyword.get(keyword_id, ())}
            if any(reference not in related_evidence for reference in refs):
                raise InvalidAIOutput("UNSUPPORTED_REFERENCE",
                                      field_path=f"{base_path}.supporting_evidence_ids",
                                      expected_constraint="evidence_belongs_to_related_keywords",
                                      reference_category="EVIDENCE_ID", reference_status="UNSUPPORTED")
        for field in text_fields:
            claim_reason = _unsupported_claim_reason(row[field])
            if claim_reason:
                raise InvalidAIOutput(claim_reason, field_path=f"{base_path}.{field}",
                                      expected_constraint="no_unverified_numeric_or_commercial_claim")
        distinct_fields = ("consumer_segment", "why_this_product",
                           "consumer_use_case_hypothesis", "commercial_opportunity_hypothesis")
        normalized_hypotheses = [row[field].casefold().strip() for field in distinct_fields]
        hypotheses_distinct = len(set(normalized_hypotheses)) == len(normalized_hypotheses)
        for field in list_fields:
            for item_index, item in enumerate(row[field]):
                claim_reason = _unsupported_claim_reason(item)
                if claim_reason:
                    raise InvalidAIOutput(
                        claim_reason, field_path=f"{base_path}.{field}[{item_index}]",
                        expected_constraint="no_unverified_numeric_or_commercial_claim",
                    )
                if field == "research_steps" and not item.rstrip().endswith("?"):
                    raise InvalidAIOutput(
                        "INVALID_MARKET_VALIDATION_QUESTION",
                        field_path=f"{base_path}.{field}[{item_index}]",
                        expected_constraint="market_validation_question_ends_with_question_mark",
                    )
        normalized = {key: (list(value) if isinstance(value, list) else value.strip()
                            if isinstance(value, str) else value)
                      for key, value in row.items()}
        # Keep an AI-authored rationale from turning unsupported market, demand,
        # sourcing, or export assertions into persisted business facts. The
        # linked keyword/evidence IDs carry the actual support; the rationale is
        # an application-owned hypothesis label rather than provider prose.
        normalized["why_this_product"] = (
            "Research hypothesis linked to supplied keyword evidence; source attention alone "
            "does not verify product fit or commercial opportunity."
        )
        identity_resolved = (
            row["product_physicality"] == "PHYSICAL_PRODUCT"
            and row["material_state"] != "UNKNOWN"
            and row["physical_form_type"] != "UNKNOWN"
            and not re.search(
                r"\b(?:no|unknown|unspecified|not\s+(?:yet\s+)?(?:known|specified))\s+"
                r"(?:(?:described|specified|known)\s+)?(?:physical|material)"
                r"(?:\s+material)?\s+form\b",
                row["physical_form"], re.IGNORECASE)
        )
        review_reasons = []
        if not identity_resolved:
            review_reasons.append("PHYSICAL_PRODUCT_IDENTITY_UNRESOLVED")
        if not hypotheses_distinct:
            review_reasons.append("RESEARCH_HYPOTHESIS_FIELDS_OVERLAP")
        normalized["business_contract"] = {
            "idea_type": "PRODUCT_HYPOTHESIS",
            "physical_product_identity": "ESTABLISHED" if identity_resolved else "REVIEW_REQUIRED",
            "research_candidate": ("READY_FOR_RESEARCH"
                                   if identity_resolved and hypotheses_distinct
                                   else "REVIEW_REQUIRED"),
            "commercial_opportunity": "NOT_VALIDATED",
            "rationale_status": "KEYWORD_LINKED_HYPOTHESIS",
            "review_reasons": review_reasons,
        }
        result.append(normalized)
    return {"recommendations": result}


def _unsupported_claim_reason(text, *, allowed_numeric_literals=()):
    if _UNSUPPORTED_NUMERIC_METRIC.search(text):
        return "UNSUPPORTED_NUMERIC_CLAIM"
    allowed = set(allowed_numeric_literals)
    if any(value not in allowed for value in _NUMERIC_LITERAL.findall(text)):
        return "UNSUPPORTED_NUMERIC_CLAIM"
    if _UNSUPPORTED_COMMERCIAL_ASSERTION.search(text):
        return "UNSUPPORTED_COMMERCIAL_CLAIM"
    return None


def sanitize_validation_diagnostics(value):
    """Allow only validator-generated enums and paths; never include output text."""
    if not isinstance(value, dict):
        return None
    allowed_stages = {"APPLICATION", "JSON_PARSE"}
    allowed_categories = {
        "KEYWORD_ID", "COLLECTION_ID", "EVIDENCE_ID", "KEYWORD_OR_EVIDENCE_ID",
    }
    stage, reason = value.get("validation_stage"), value.get("reason_code")
    path, expected = value.get("field_path"), value.get("expected_constraint")
    if (stage not in allowed_stages or not isinstance(reason, str)
            or not re.fullmatch(r"[A-Z][A-Z0-9_]{1,63}", reason)
            or not isinstance(path, str)
            or not re.fullmatch(r"[A-Za-z0-9_.$\[\]-]{1,180}", path)
            or not isinstance(expected, str)
            or not re.fullmatch(r"[a-z0-9_]{1,100}", expected)):
        return None
    result = {"validation_stage": stage, "reason_code": reason,
              "field_path": path, "expected_constraint": expected}
    category, status = value.get("reference_category"), value.get("reference_status")
    if category in allowed_categories:
        result["reference_category"] = category
    if status in {"MISSING", "UNKNOWN", "DUPLICATE", "UNSUPPORTED", "UNKNOWN_OR_INVALID"}:
        result["reference_status"] = status
    return result
