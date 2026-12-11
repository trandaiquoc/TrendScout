"""Versioned query plan identity must be deterministic and explicit."""

import unittest

from app.sources.query_plan import DEFAULT_QUERY_PLAN, get_query_plan


class QueryPlanTests(unittest.TestCase):
    def test_default_plan_contains_all_topic_seeds_and_open_discovery(self):
        plan = DEFAULT_QUERY_PLAN

        self.assertEqual((plan.plan_id, plan.version), ("demo-us-en", 1))
        self.assertEqual((plan.market, plan.language), ("US", "en-US"))
        self.assertEqual(plan.taxonomy_version, "topics-v1.0")
        self.assertEqual(len(plan.seeds), 14)
        self.assertEqual(len({seed.query for seed in plan.seeds}), 14)
        self.assertEqual(plan.seeds[0].scope, "fashion")
        self.assertIn("home_living", {seed.scope for seed in plan.seeds})
        self.assertEqual(plan.seeds[-1].scope, "open_discovery")
        self.assertEqual(plan.max_pages_per_query, 1)

    def test_fingerprint_is_stable_and_plan_lookup_is_versioned(self):
        first = get_query_plan("demo-us-en", 1)
        second = get_query_plan("demo-us-en", 1)

        self.assertEqual(first.fingerprint, second.fingerprint)
        self.assertEqual(len(first.fingerprint), 64)
        # The catalog now includes Microsoft Ads, so its provider ID is part
        # of this plan's existing provider-catalog fingerprint.
        self.assertEqual(
            first.fingerprint, "d1ea7a3d899840480c552414552f541192b0d3691908cb008cb1af5d4c7f4dbe"
        )
        with self.assertRaisesRegex(ValueError, "Unsupported query plan"):
            get_query_plan("demo-us-en", 2)


if __name__ == "__main__":
    unittest.main()
