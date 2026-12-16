"""Product-specific eligibility and evidence-strength assessments.

These assessments are separate from Top Hot ranking and Classification policy.
They are intentionally conservative: topic attention alone never establishes
physical product fit or commercial demand.
"""

from __future__ import annotations

import re

ASSESSMENT_VERSION = "product-opportunity-v7"

_NON_PRODUCT_ROOTS = frozenset({
    "celebrity_public_figures", "entertainment", "news_politics",
})
_REVIEW_REQUIRED_ROOTS = frozenset({"events"})
_NON_PRODUCT_CATEGORIES = frozenset({
    "gaming.video_games", "gaming.esports",
    "sports.athletes", "sports.teams", "sports.competitions",
    "organizations.media", "organizations.sports", "organizations.government",
    "technology.software", "technology.internet_services", "technology.digital_platforms",
    "products_brands.software",
})
_PHYSICAL_PRODUCT_CATEGORIES = frozenset({
    "fashion.clothing", "fashion.footwear", "fashion.accessories", "fashion.jewelry",
    "home_living.appliances", "home_living.kitchen", "home_living.furniture",
    "home_living.decor", "beauty_personal_care.skincare",
    "beauty_personal_care.cosmetics", "beauty_personal_care.haircare",
    "sports.equipment", "gaming.hardware", "food_beverage.food", "food_beverage.drinks",
    "technology.gadgets", "technology.electronics",
    "products_brands.consumer_products", "products_brands.fashion",
    "products_brands.beauty", "products_brands.food",
})
_TANGIBLE_KEYWORD = re.compile(
    r"\b(?:bags?|backpacks?|bottles?|chairs?|cosmetics?|cookware|dishware|"
    r"drinkware|equipment|footwear|furniture|garments?|gear|helmets?|jewel(?:ry|lery)|"
    r"kitchenware|lamps?|luggage|skincare|textiles?|tools?|toys?|wearables?|"
    r"household appliances?|consumer products?|home decor|gaming hardware|"
    r"electronics?|gadgets?|headphones?|earbuds?|speakers?|chargers?|power banks?|"
    r"smartwatches?|phone cases?|storage containers?|"
    r"air purifiers?|air fryers?|vacuum cleaners?|robot vacuums?|water filters?|"
    r"mattresses?|bedding|coffee makers?|espresso machines?|blenders?|toasters?|"
    r"dishwashers?|washing machines?|refrigerators?|ovens?|cameras?|camcorders?|"
    r"laptops?|tablets?|smartphones?|mobile phones?|computers?|game consoles?|"
    r"game controllers?|vr headsets?|virtual reality headsets?|monitors?|keyboards?|"
    r"computer mice|graphics cards?|drones?|projectors?|routers?|televisions?|smart tvs?|"
    r"electric vehicles?|electric cars?|automobiles?|motorcycles?|scooters?|e-bikes?|"
    r"bicycles?|strollers?|baby monitors?|car seats?|diapers?|pet carriers?|"
    r"dog food|cat food|pet food|pet toys?|leashes?|kayaks?|surfboards?|paddleboards?|"
    r"tents?|sleeping bags?|camping stoves?|snowboards?|solar panels?|generators?|"
    r"3d printers?|laser cutters?|cnc machines?|coffee beans?|tea leaves?|chocolates?|"
    r"snacks?|spices?|hot sauce|barbecue sauce|tomato sauce|soy sauce|soya sauce|pasta sauce)\b",
    re.IGNORECASE,
)

# A compact material vocabulary is one signal among taxonomy and use-context
# signals. It intentionally recognizes material families rather than a single
# acceptance keyword; informational-intent phrases still require review.
_MATERIAL_ONLY_KEYWORD = re.compile(
    r"^\s*(?:wood|hardwood|sandalwood|palo santo|bamboo|rattan|cork|linen|"
    r"hemp|cotton|wool|leather|suede|silk|jute|ceramic|pottery|clay|glass|"
    r"stainless steel|cast iron|copper|brass|aluminum|stone|marble|granite|"
    r"coconut oil|coconut|soy wax|beeswax|essential oil|resin|natural rubber)\s*$",
    re.IGNORECASE,
)
_INFORMATIONAL_INTENT = re.compile(
    r"\b(?:meaning|definition|defined|what is|how to|benefits|history|"
    r"wiki(?:pedia)?)\b", re.IGNORECASE,
)
_EXPLICIT_NON_PRODUCT_TITLE = re.compile(
    r"\b(?:film|movie|song|album|music|television series|tv series|episode|"
    r"video game|holiday special)\b|\bvs\.?\b|\((?:19|20)\d{2}\)\s*$",
    re.IGNORECASE,
)

# Narrow approved topic families with a plausible consumer-goods bridge.
# Eligibility permits hypothesis generation; it does not imply demand.
_INDIRECT_OPPORTUNITY_RULES = (
    ("SEASONAL_NEED", re.compile(
        r"\b(?:christmas|halloween|thanksgiving|easter|hanukkah|diwali|lunar new year)\b",
        re.IGNORECASE,
    )),
    ("OUTDOOR_ACTIVITY", re.compile(
        r"\b(?:camping|backpacking|hiking|home gardening|vegetable gardening|"
        r"pickleball|kayaking|fishing)\b", re.IGNORECASE,
    )),
    ("WEATHER_PREPAREDNESS", re.compile(
        r"\b(?:winter storm|blizzard|ice storm|extreme cold|heat wave|heatwave)\b",
        re.IGNORECASE,
    )),
    ("PRACTICAL_NEED", re.compile(
        r"\b(?:organization|organizing|storage|comfort|sleep|hydration|"
        r"meal prep|food storage|travel|commuting|mobility|accessibility|"
        r"home improvement|home repair|cleaning|safety|preparedness|"
        r"restaurant|cafe|coffee shop|bakery|food truck|hospitality)\b",
        re.IGNORECASE,
    )),
)
_NON_PRODUCT_KEYWORD_HINT = re.compile(
    r"\b(?:film|movie|song|album|music|television series|tv series|episode|"
    r"video game|esports|election|politician|actor|actress|celebrity|"
    r"nfl|nba|nhl|mlb|ncaa|game ratings?|match ratings?|tv ratings?|"
    r"television ratings?|broadcast ratings?|holiday special|christmas special|"
    r"thanksgiving special|halloween special|easter special|nxt|wwe)\b",
    re.IGNORECASE,
)


def assess_product_eligibility(categories, *, keyword="") -> dict:
    """Assess whether a classified topic is suitable for product inference.

    "POTENTIAL" means the taxonomy describes a tangible-product category. It
    is not a demand or profitability claim. Unknown or mixed topics require
    review; strongly non-physical topics are withheld from recommendation AI.
    """
    if not isinstance(categories, (list, tuple, set, frozenset)):
        categories = ()
    normalized = sorted({item.strip().casefold() for item in categories
                         if isinstance(item, str) and item.strip()})
    non_product = [item for item in normalized
                   if item in _NON_PRODUCT_CATEGORIES or item.split(".", 1)[0] in _NON_PRODUCT_ROOTS]
    physical = [item for item in normalized if item in _PHYSICAL_PRODUCT_CATEGORIES]
    event_topics = [item for item in normalized if item.split(".", 1)[0] in _REVIEW_REQUIRED_ROOTS]
    safe_keyword = keyword if isinstance(keyword, str) else ""
    explicit_non_product_title = bool(_EXPLICIT_NON_PRODUCT_TITLE.search(safe_keyword))
    tangible_keyword = bool(_TANGIBLE_KEYWORD.search(safe_keyword) and not explicit_non_product_title)
    tangible_material = bool(_MATERIAL_ONLY_KEYWORD.fullmatch(safe_keyword)
                             and not _INFORMATIONAL_INTENT.search(safe_keyword))
    keyword_names_non_product = bool(_NON_PRODUCT_KEYWORD_HINT.search(safe_keyword))
    indirect_kind = None
    if not keyword_names_non_product and not explicit_non_product_title:
        for kind, pattern in _INDIRECT_OPPORTUNITY_RULES:
            match = pattern.search(safe_keyword)
            if not match:
                continue
            if kind == "SEASONAL_NEED" and safe_keyword.strip().casefold() != match.group(0).casefold():
                continue
            indirect_kind = kind
            break
    if non_product and physical:
        status = "REVIEW_REQUIRED"
        reason = "MIXED_PHYSICAL_AND_NONPHYSICAL_CLASSIFICATION"
    elif non_product:
        status = "NOT_PRODUCT_CANDIDATE"
        reason = "TOPIC_IS_NONPHYSICAL_OR_IP_DEPENDENT"
    elif physical or tangible_keyword or tangible_material:
        status = "POTENTIAL_PRODUCT_CATEGORY"
        reason = ("CLASSIFIED_TANGIBLE_PRODUCT_CATEGORY" if physical
                  else "KEYWORD_NAMES_A_TANGIBLE_PRODUCT_TYPE" if tangible_keyword
                  else "KEYWORD_NAMES_A_PRODUCT_MATERIAL")
    elif indirect_kind:
        status = "POTENTIAL_PRODUCT_CATEGORY"
        reason = ("APPROVED_SEASONAL_OR_EVENT_PRODUCT_LINK" if event_topics
                  else "APPROVED_INDIRECT_CONSUMER_PRODUCT_LINK")
    elif event_topics:
        status = "REVIEW_REQUIRED"
        reason = "EVENT_TOPIC_REQUIRES_DIRECT_PRODUCT_LINK"
    else:
        status = "REVIEW_REQUIRED"
        reason = "NO_DIRECT_TANGIBLE_PRODUCT_CLASSIFICATION"
    if tangible_material and not (physical or tangible_keyword):
        opportunity_type = "MATERIAL_APPLICATION_HYPOTHESIS"
    elif physical or tangible_keyword or tangible_material:
        opportunity_type = "DIRECT_PRODUCT_OPPORTUNITY"
    elif indirect_kind:
        opportunity_type = "INDIRECT_PRODUCT_OPPORTUNITY"
    else:
        opportunity_type = None
    return {
        "version": ASSESSMENT_VERSION,
        "status": status,
        "reason_code": reason,
        "supporting_categories": normalized,
        "physical_product_categories": physical,
        "opportunity_type": opportunity_type,
        "indirect_opportunity_type": indirect_kind,
        "non_product_categories": non_product,
        "ip_trademark_risks": [
            "Check trademark, copyright, publicity, and licensing rights before product use.",
        ],
        "recommendation_eligible": status == "POTENTIAL_PRODUCT_CATEGORY",
    }


def assess_evidence_strength(context: dict) -> str:
    """Return a categorical evidence label, never a probability or demand score."""
    corroboration = context.get("multi_source_corroboration")
    status = corroboration.get("status") if isinstance(corroboration, dict) else None
    if status == "MULTIPLE_INDEPENDENT_TREND_SIGNALS":
        return "MULTIPLE_INDEPENDENT_TREND_SIGNALS"
    if status == "SINGLE_INDEPENDENT_TREND_SIGNAL":
        return "SINGLE_TREND_SIGNAL"
    sources = context.get("source_evidence_profile")
    if isinstance(sources, list) and sources:
        roles = {item.get("evidence_role") for item in sources if isinstance(item, dict)}
        if roles and roles <= {"VERIFICATION"}:
            return "VERIFICATION_EVIDENCE_ONLY"
        return "SOURCE_EVIDENCE_WITHOUT_TREND_ASSESSMENT"
    return "INSUFFICIENT_EVIDENCE"


def build_opportunity_assessment(recommendation: dict, contexts: list[dict]) -> dict:
    """Separate measured trend attention from qualitative opportunity hypotheses."""
    trends = []
    sources = set()
    evidence_roles = set()
    strength = "INSUFFICIENT_EVIDENCE"
    for context in contexts:
        sources.update(item for item in context.get("source_ids", []) if isinstance(item, str))
        for source in context.get("source_evidence_profile", []):
            if isinstance(source, dict) and isinstance(source.get("evidence_role"), str):
                evidence_roles.add(source["evidence_role"])
        strength = max(strength, assess_evidence_strength(context), key=lambda value: {
            "INSUFFICIENT_EVIDENCE": 0,
            "VERIFICATION_EVIDENCE_ONLY": 1,
            "SOURCE_EVIDENCE_WITHOUT_TREND_ASSESSMENT": 1,
            "SINGLE_TREND_SIGNAL": 2,
            "MULTIPLE_INDEPENDENT_TREND_SIGNALS": 3,
        }.get(value, 0))
        for signal in context.get("measured_trend_signals", []):
            if not isinstance(signal, dict):
                continue
            trends.append({key: signal.get(key) for key in (
                "source_id", "algorithm_id", "version", "status", "metric", "unit", "value",
                "observation_date", "reason_code", "direction", "comparison_contract",
            ) if signal.get(key) is not None})
    trend_status = ("MEASURED_TREND_SIGNAL" if trends else
                    "SOURCE_ATTENTION_ONLY" if evidence_roles & {
                        "OBSERVED_ACTIVITY", "TREND_SIGNAL",
                    } else
                    "VERIFICATION_ONLY" if evidence_roles == {"VERIFICATION"} else
                    "SOURCE_EVIDENCE_ONLY" if sources else "NO_CURRENT_TREND_EVIDENCE")
    return {
        "version": ASSESSMENT_VERSION,
        "trend_attention": {
            "status": trend_status,
            "evidence": trends,
            "source_ids": sorted(sources),
            "evidence_roles": sorted(evidence_roles),
            "interpretation": "Observed attention is not purchase demand.",
        },
        "physical_product_relevance": {
            "status": "RESEARCH_HYPOTHESIS",
            "hypothesis": recommendation.get("why_this_product", ""),
        },
        "consumer_use_case_hypothesis": recommendation.get("consumer_use_case_hypothesis", ""),
        "commercial_opportunity_hypothesis": recommendation.get(
            "commercial_opportunity_hypothesis", ""),
        "manufacturing_feasibility_hypothesis": list(
            recommendation.get("manufacturing_considerations", [])),
        "export_potential_hypothesis": list(recommendation.get("export_considerations", [])),
        "evidence_strength": {
            "label": strength,
            "calibrated_probability": None,
        },
        "ip_trademark_risks": list(recommendation.get("ip_risks", [])),
    }
