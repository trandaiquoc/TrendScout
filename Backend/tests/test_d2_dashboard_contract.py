"""D2 dashboard contracts; no live provider or credential access."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "Frontend" / "public"


class D2DashboardContractTests(unittest.TestCase):
    @staticmethod
    def _theme_tokens(theme):
        css = (PUBLIC / "styles.css").read_text(encoding="utf-8")
        selector = (
            r":root,\s*:root\[data-theme=\"light\"\]"
            if theme == "light"
            else r":root\[data-theme=\"dark\"\]"
        )
        match = re.search(selector + r"\s*\{([^}]+)\}", css)
        if not match:
            raise AssertionError(f"Missing {theme} theme token block")
        return dict(re.findall(r"(--[\w-]+):\s*(#[\da-fA-F]{6})", match.group(1)))

    @staticmethod
    def _contrast_ratio(foreground, background):
        def luminance(color):
            channels = [int(color[index : index + 2], 16) / 255 for index in (1, 3, 5)]
            linear = [
                channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
                for channel in channels
            ]
            return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

        high, low = sorted((luminance(foreground), luminance(background)), reverse=True)
        return (high + 0.05) / (low + 0.05)

    def test_workspace_has_persistent_theme_locale_and_advanced_navigation(self):
        html = (PUBLIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('<html lang="vi"', html)
        self.assertIn('data-theme="light"', html)
        self.assertIn("data-theme-toggle", html)
        self.assertIn("data-locale-toggle", html)
        self.assertEqual(html.count("data-nav="), 9)
        self.assertIn('<nav id="workspace-nav"', html)
        self.assertEqual(len(re.findall(r'<a class="nav-link[^>]*data-nav=', html.split('<details class="nav-advanced">')[0])), 6)
        self.assertEqual(
            re.findall(r'data-nav="([^"]+)"', html),
            ["overview", "keywords", "collections", "products", "sources", "settings", "runs", "reports", "algorithms"],
        )
        self.assertIn('<details class="nav-advanced">', html)
        self.assertIn('data-view="overview"', html)
        self.assertIn('role="tablist"', html)
        self.assertIn('data-dashboard-tab="analysis"', html)
        self.assertIn('id="rows"', html[: html.index('data-view="sources"')])
        for view in ("overview", "collections", "products", "sources", "runs", "algorithms", "settings"):
            with self.subTest(view=view):
                self.assertIn(f'data-view="{view}"', html)
        self.assertIn('data-route="keywords" data-nav="keywords"', html)
        for removed_view in ("industries", "niches", "social", "calendar", "watchlist", "quality", "research"):
            with self.subTest(removed_view=removed_view):
                self.assertNotIn(f'data-view="{removed_view}"', html)

    def test_locale_catalogs_are_separate_and_all_primary_copy_is_keyed(self):
        html = (PUBLIC / "index.html").read_text(encoding="utf-8")
        app = (PUBLIC / "app.js").read_text(encoding="utf-8")
        template_keys = set(re.findall(r'data-i18n(?:-placeholder|-aria)?="([^"]+)"', html))
        dynamic_keys = {
            key
            for key in re.findall(
                r"['\"]((?:a11y|ai|algorithms|calendar|common|connection|detail|error|fetch|filter|keywords|"
                r"locale|nav|overview|product-library|quality|run|runs|settings|source|sources|status|table|"
                r"theme|time|sort|refresh|research|usage|watchlist|dashboard|analysis|dataset|metric)\.[^'\"]+)['\"]",
                app,
            )
            if not key.endswith(".")
        }
        catalog_keysets = []
        required_keys = template_keys | dynamic_keys
        self.assertTrue(required_keys)
        for locale in ("vi", "en"):
            catalog_path = PUBLIC / "modules" / "i18n" / (locale + ".js")
            self.assertTrue(catalog_path.is_file())
            catalog = catalog_path.read_text(encoding="utf-8")
            catalog_keys = set(re.findall(r"^\s*(['\"])([^'\"]+)\1\s*:", catalog, re.MULTILINE))
            catalog_keys = {key for _, key in catalog_keys}
            catalog_keysets.append(catalog_keys)
            self.assertEqual(required_keys - catalog_keys, set(), locale)
        self.assertEqual(catalog_keysets[0], catalog_keysets[1])

    def test_public_fetch_has_no_account_or_credential_flow_and_starts_disabled(self):
        html = (PUBLIC / "index.html").read_text(encoding="utf-8")
        source = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (PUBLIC / "app.js", *sorted((PUBLIC / "modules").rglob("*.js")))
        )
        self.assertNotRegex(html.lower(), r"\b(login|logout|register)\b")
        self.assertIn('id="settings-schedule-form"', html)
        self.assertIn('type="password"', html.lower())
        self.assertIn("Authorization", source)
        self.assertIn('id="open-fetch"', html)
        self.assertIn(
            "disabled", html[html.index('id="open-fetch"') : html.index('id="open-fetch"') + 300]
        )
        self.assertIn("/api/v1/fetches", source)
        self.assertIn("Idempotency-Key", source)
        self.assertNotIn("operator-token", html + source)
        self.assertNotIn("localStorage.setItem('scheduler", source)
        self.assertNotIn("sessionStorage.setItem('scheduler", source)

    def test_discover_summary_keeps_provider_and_analysis_counts_distinct(self):
        app = (PUBLIC / "app.js").read_text(encoding="utf-8")
        persisted = app[app.index("function renderPersistedDataset") : app.index("function renderAnalysisSourceVolume")]
        self.assertIn("provider_record_count", persisted)
        self.assertIn("retained_keyword_count", persisted)
        self.assertIn("assigned_keyword_count", persisted)
        self.assertIn("renderAnalysisSourceVolume(item)", persisted)
        source_volume = app[app.index("function renderAnalysisSourceVolume") : app.index("function showEmpty")]
        self.assertIn("dataset.sources", source_volume)
        self.assertIn("snapshot_retained_keyword_count", source_volume)
        self.assertIn("function renderDashboardSourceCoverage(rows)", app)
        self.assertIn("function renderDashboardIndustryDistribution(rows)", app)
        self.assertIn("data.industry_distribution", app)
        self.assertIn("/keywords?source=", app)
        self.assertNotIn("function updatePublicDiscoverySummary", app)
        self.assertNotIn("function renderDiscoveryBundle", app)
        self.assertNotIn("function renderPublicFetchDiscovery", app)
        self.assertNotIn("publicFetchDiscovery", app)
        terminal = app[app.index("function handleFetchTerminal(runId, fetchStatus)") : app.index("const fetchController =")]
        self.assertIn("acceptsDiscovery(state.capabilities, fetchStatus?.discovery)", terminal)
        self.assertIn("void loadDashboardBootstrap()", terminal)
        legacy_run = app[app.index("function updateRun(run)") : app.index("async function loadRun(id,")]
        self.assertIn("$('#metric-records-returned').textContent = '—'", legacy_run)
        self.assertIn("$('#metric-topics-found').textContent = number(run.keyword_count)", legacy_run)
        self.assertNotIn("$('#metric-topics-found').textContent", persisted)

    def test_source_volume_note_describes_saved_ledger_without_unfilled_source(self):
        for locale, expected in (("vi", "Số từ khóa hiện đang lưu"), ("en", "Saved keywords grouped by source")):
            catalog = (PUBLIC / "modules" / "i18n" / (locale + ".js")).read_text(encoding="utf-8")
            match = re.search(r"'analysis\.source-volume-note':\s*'([^']*)'", catalog)
            self.assertIsNotNone(match, locale)
            note = match.group(1)
            self.assertIn(expected, note)
            self.assertNotIn("{source}", note)
            self.assertNotIn("latest", note.lower())

    def test_source_cards_are_truthful_for_all_four_requested_sources(self):
        html = (PUBLIC / "index.html").read_text(encoding="utf-8")
        registry = (PUBLIC / "modules" / "capabilities.js").read_text(encoding="utf-8")
        catalog_path = ROOT / "Backend" / "app" / "sources" / "research_catalog.json"
        import json
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        self.assertIn('id="source-registry-list"', html)
        self.assertIn("descriptors.values()", registry)
        self.assertNotIn("const SOURCE_CARDS", registry)
        self.assertEqual(len(catalog["items"]), 79)
        self.assertTrue(all(item["runtime_adapter"] is False for item in catalog["items"]))
        self.assertIn("sources/library", (ROOT / "Backend" / "app" / "api" / "capabilities.py").read_text(encoding="utf-8"))

    def test_dashboard_does_not_show_an_unbound_source_checking_badge(self):
        html = (PUBLIC / "index.html").read_text(encoding="utf-8")
        app = (PUBLIC / "app.js").read_text(encoding="utf-8")
        self.assertNotIn('id="main-source-status"', html)
        self.assertNotIn("main-source-status", app)

    def test_theme_status_and_secondary_text_tokens_meet_aa_contrast(self):
        for theme in ("light", "dark"):
            tokens = self._theme_tokens(theme)
            text_pairs = (
                ("--ink", "--surface"),
                ("--muted", "--surface"),
                ("--muted-soft", "--surface-soft"),
                ("--accent", "--surface"),
                ("--accent-strong", "--accent-soft"),
                ("--teal", "--teal-soft"),
                ("--amber", "--amber-soft"),
                ("--red", "--red-soft"),
                ("--green", "--green-soft"),
            )
            for foreground, background in text_pairs:
                with self.subTest(theme=theme, foreground=foreground):
                    self.assertGreaterEqual(
                        self._contrast_ratio(tokens[foreground], tokens[background]),
                        4.5,
                    )

    def test_missing_observation_counts_remain_distinct_from_zero(self):
        app = (PUBLIC / "app.js").read_text(encoding="utf-8")
        self.assertIn("observed: Number.isFinite(item.observed) && item.observed >= 0 ? item.observed : null", app)
        self.assertIn("counts.observed === null || counts.unavailable === null", app)
        self.assertIn("analysis.coverage-cell-incomplete", app)
        for locale in ("vi", "en"):
            catalog = (PUBLIC / "modules" / "i18n" / f"{locale}.js").read_text(encoding="utf-8")
            self.assertIn("'analysis.coverage-cell-incomplete':", catalog)
        browser_fixture = (ROOT / "Backend" / "tests" / "browser_d2_visual_offline.py").read_text(encoding="utf-8")
        self.assertIn("observed:0,unavailable:null", browser_fixture)
        self.assertIn("dashboard converted missing coverage count to zero", browser_fixture)


if __name__ == "__main__":
    unittest.main()
