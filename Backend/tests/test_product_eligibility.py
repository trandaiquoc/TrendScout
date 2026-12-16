import unittest

from app.ai.product_eligibility import (
    assess_product_eligibility,
    build_opportunity_assessment,
)


class ProductEligibilityTests(unittest.TestCase):
    def test_physical_product_topics_are_candidates_without_claiming_demand(self):
        result = assess_product_eligibility(["home_living.kitchen"])
        self.assertEqual(result["status"], "POTENTIAL_PRODUCT_CATEGORY")
        self.assertTrue(result["recommendation_eligible"])
        self.assertNotIn("demand", str(result).casefold())
        gaming_hardware = assess_product_eligibility(["gaming.hardware"])
        self.assertEqual(gaming_hardware["status"], "POTENTIAL_PRODUCT_CATEGORY")
        self.assertTrue(gaming_hardware["recommendation_eligible"])
        self.assertTrue(assess_product_eligibility([], keyword="wireless headphones")[
            "recommendation_eligible"])

    def test_direct_consumer_goods_are_recognized_without_changing_trend_ranking(self):
        for keyword in (
            "air purifier", "robot vacuum", "coffee maker", "digital camera",
            "smartphone", "game controller", "electric bicycle", "baby stroller",
            "pet carrier", "sleeping bag", "solar panel", "3D printer",
            "coffee beans", "dark chocolate",
        ):
            with self.subTest(keyword=keyword):
                result = assess_product_eligibility([], keyword=keyword)
                self.assertEqual(result["status"], "POTENTIAL_PRODUCT_CATEGORY")
                self.assertEqual(result["reason_code"], "KEYWORD_NAMES_A_TANGIBLE_PRODUCT_TYPE")
                self.assertTrue(result["recommendation_eligible"])

    def test_ambiguous_person_name_is_not_admitted_by_a_product_word_fragment(self):
        result = assess_product_eligibility([], keyword="sauce walka")
        self.assertEqual(result["status"], "REVIEW_REQUIRED")
        self.assertFalse(result["recommendation_eligible"])

    def test_approved_indirect_topics_are_candidates_but_unrelated_topics_are_not(self):
        examples = {
            "Christmas": "SEASONAL_NEED",
            "camping": "OUTDOOR_ACTIVITY",
            "home gardening": "OUTDOOR_ACTIVITY",
            "pickleball": "OUTDOOR_ACTIVITY",
            "winter storm": "WEATHER_PREPAREDNESS",
        }
        for keyword, opportunity_type in examples.items():
            with self.subTest(keyword=keyword):
                result = assess_product_eligibility([], keyword=keyword)
                self.assertEqual(result["status"], "POTENTIAL_PRODUCT_CATEGORY")
                self.assertEqual(result["opportunity_type"], "INDIRECT_PRODUCT_OPPORTUNITY")
                self.assertEqual(result["indirect_opportunity_type"], opportunity_type)
                self.assertTrue(result["recommendation_eligible"])
        for keyword in ("a celebrity", "generic festival", "election", "weather"):
            with self.subTest(keyword=keyword):
                self.assertFalse(assess_product_eligibility([], keyword=keyword)[
                    "recommendation_eligible"])
        for keyword in ("Christmas Vacation (film)", "Christmas music", "A Christmas Carol",
                        "The Muppet Christmas Carol"):
            with self.subTest(keyword=keyword):
                self.assertFalse(assess_product_eligibility([], keyword=keyword)[
                    "recommendation_eligible"])
        for keyword in (
            "nfl thanksgiving eve game ratings",
            "snoop dogg christmas special",
        ):
            with self.subTest(keyword=keyword):
                result = assess_product_eligibility([], keyword=keyword)
                self.assertEqual(result["status"], "REVIEW_REQUIRED")
                self.assertFalse(result["recommendation_eligible"])

        # A concrete item can still pass the direct-product path when the
        # query also names a sports league or seasonal event.
        direct = assess_product_eligibility([], keyword="nfl football helmet")
        self.assertEqual(direct["opportunity_type"], "DIRECT_PRODUCT_OPPORTUNITY")
        self.assertTrue(direct["recommendation_eligible"])

    def test_product_word_fragments_do_not_admit_named_entities_or_matchups(self):
        for keyword in (
            "The Man with the Bag (film)", "Natalie Wood", "The Family Stone",
            "Marble racing", "chargers vs raiders", "NXT TLC: Tables, Ladders & Chairs (2026)",
        ):
            with self.subTest(keyword=keyword):
                self.assertFalse(assess_product_eligibility([], keyword=keyword)[
                    "recommendation_eligible"])

    def test_direct_opportunity_is_identified_separately(self):
        result = assess_product_eligibility([], keyword="portable lamp")
        self.assertEqual(result["opportunity_type"], "DIRECT_PRODUCT_OPPORTUNITY")
        self.assertIsNone(result["indirect_opportunity_type"])

    def test_material_families_support_hypotheses_without_keyword_specific_exceptions(self):
        for keyword in ("palo santo", "bamboo", "rattan", "linen", "ceramic", "coconut oil"):
            with self.subTest(keyword=keyword):
                result = assess_product_eligibility([], keyword=keyword)
                self.assertEqual(result["status"], "POTENTIAL_PRODUCT_CATEGORY")
                self.assertEqual(result["reason_code"], "KEYWORD_NAMES_A_PRODUCT_MATERIAL")
                self.assertEqual(result["opportunity_type"], "MATERIAL_APPLICATION_HYPOTHESIS")
                self.assertTrue(result["recommendation_eligible"])
        for keyword in ("palo santo meaning", "bamboo definition"):
            with self.subTest(keyword=keyword):
                self.assertFalse(assess_product_eligibility([], keyword=keyword)[
                    "recommendation_eligible"])

    def test_practical_needs_and_activities_are_indirect_hypotheses(self):
        for keyword in ("travel", "food storage", "home repair", "sleep", "accessibility",
                        "restaurant"):
            with self.subTest(keyword=keyword):
                result = assess_product_eligibility([], keyword=keyword)
                self.assertEqual(result["status"], "POTENTIAL_PRODUCT_CATEGORY")
                self.assertEqual(result["opportunity_type"], "INDIRECT_PRODUCT_OPPORTUNITY")
                self.assertEqual(result["indirect_opportunity_type"], "PRACTICAL_NEED")

    def test_people_media_events_and_digital_topics_are_not_product_candidates(self):
        for category in (
            "celebrity_public_figures.performers", "entertainment.film",
            "sports.competitions", "gaming.video_games", "technology.software",
        ):
            with self.subTest(category=category):
                result = assess_product_eligibility([category], keyword="portable lamp")
                self.assertEqual(result["status"], "NOT_PRODUCT_CANDIDATE")
                self.assertFalse(result["recommendation_eligible"])

    def test_event_topics_require_a_direct_product_link_before_recommendation(self):
        result = assess_product_eligibility(["events.festivals"], keyword="2026 festival")
        self.assertEqual(result["status"], "REVIEW_REQUIRED")
        self.assertEqual(result["reason_code"], "EVENT_TOPIC_REQUIRES_DIRECT_PRODUCT_LINK")
        self.assertFalse(result["recommendation_eligible"])
        linked = assess_product_eligibility(["events.festivals"], keyword="portable lamp expo")
        self.assertEqual(linked["status"], "POTENTIAL_PRODUCT_CATEGORY")
        self.assertTrue(linked["recommendation_eligible"])
        seasonal = assess_product_eligibility(["events.holidays"], keyword="Christmas")
        self.assertEqual(seasonal["opportunity_type"], "INDIRECT_PRODUCT_OPPORTUNITY")
        self.assertTrue(seasonal["recommendation_eligible"])

    def test_unknown_and_mixed_topics_require_review(self):
        self.assertEqual(assess_product_eligibility([])["status"], "REVIEW_REQUIRED")
        mixed = assess_product_eligibility([
            "home_living.kitchen", "entertainment.film",
        ])
        self.assertEqual(mixed["status"], "REVIEW_REQUIRED")
        self.assertFalse(mixed["recommendation_eligible"])
        for ambiguous_category in ("products_brands.technology", "food_beverage.cooking"):
            with self.subTest(category=ambiguous_category):
                assessment = assess_product_eligibility([ambiguous_category])
                self.assertEqual(assessment["status"], "REVIEW_REQUIRED")
                self.assertFalse(assessment["recommendation_eligible"])

    def test_trend_attention_and_hypotheses_are_separate(self):
        context = {
            "source_ids": ["wikimedia_pageviews_top_per_country"],
            "measured_trend_signals": [],
            "source_evidence_profile": [{"source_id": "wikimedia_pageviews_top_per_country",
                                          "evidence_role": "OBSERVED_ACTIVITY"}],
            "multi_source_corroboration": {"status": "NO_TREND_SIGNAL_EVIDENCE"},
        }
        recommendation = {
            "why_this_product": "A testable product hypothesis.",
            "consumer_segment": "Potential users; validate through research.",
            "consumer_use_case_hypothesis": "Unvalidated research hypothesis: The item may help with a daily carrying task.",
            "commercial_opportunity_hypothesis": "Unvalidated research hypothesis: A repairable version may be worth testing.",
            "manufacturing_considerations": ["Check supplier capabilities."],
            "export_considerations": ["Verify export requirements."],
            "ip_risks": ["Check trademarks."],
        }
        result = build_opportunity_assessment(recommendation, [context])
        self.assertEqual(result["trend_attention"]["status"], "SOURCE_ATTENTION_ONLY")
        self.assertEqual(result["evidence_strength"]["label"], "SOURCE_EVIDENCE_WITHOUT_TREND_ASSESSMENT")
        self.assertIsNone(result["evidence_strength"]["calibrated_probability"])
        self.assertEqual(result["consumer_use_case_hypothesis"],
                         recommendation["consumer_use_case_hypothesis"])
        self.assertEqual(result["commercial_opportunity_hypothesis"],
                         recommendation["commercial_opportunity_hypothesis"])
        self.assertNotEqual(result["commercial_opportunity_hypothesis"],
                            result["physical_product_relevance"]["hypothesis"])
        self.assertEqual(result["ip_trademark_risks"], recommendation["ip_risks"])

    def test_verification_evidence_is_not_labeled_as_trend_attention(self):
        context = {
            "source_ids": ["google_search"],
            "measured_trend_signals": [],
            "source_evidence_profile": [{"source_id": "google_search",
                                          "evidence_role": "VERIFICATION"}],
            "multi_source_corroboration": {"status": "NO_TREND_SIGNAL_EVIDENCE"},
        }
        result = build_opportunity_assessment({}, [context])
        self.assertEqual(result["trend_attention"]["status"], "VERIFICATION_ONLY")
        self.assertEqual(result["trend_attention"]["evidence_roles"], ["VERIFICATION"])
        self.assertEqual(result["evidence_strength"]["label"], "VERIFICATION_EVIDENCE_ONLY")

    def test_measured_trend_assessment_retains_direction_and_comparison_contract(self):
        signal = {
            "source_id": "wikimedia_pageviews_top_per_country",
            "algorithm_id": "observed-volume-rank",
            "status": "COMPLETED",
            "direction": "INCREASING",
            "comparison_contract": ["views", "pageviews", "7d"],
        }
        result = build_opportunity_assessment({}, [{
            "source_ids": [signal["source_id"]],
            "measured_trend_signals": [signal],
            "source_evidence_profile": [{"source_id": signal["source_id"],
                                          "evidence_role": "TREND_SIGNAL"}],
            "multi_source_corroboration": {"status": "SINGLE_INDEPENDENT_TREND_SIGNAL"},
        }])
        self.assertEqual(result["trend_attention"]["status"], "MEASURED_TREND_SIGNAL")
        self.assertEqual(result["trend_attention"]["evidence"][0]["direction"], "INCREASING")
        self.assertEqual(result["trend_attention"]["evidence"][0]["comparison_contract"],
                         ["views", "pageviews", "7d"])


if __name__ == "__main__":
    unittest.main()
