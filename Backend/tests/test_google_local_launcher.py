import os
import unittest
from functools import partial
from types import SimpleNamespace
from unittest.mock import patch

import scripts.run_google_live_local as local_launcher


class LocalWebLauncherTests(unittest.TestCase):
    def setUp(self):
        loader = patch.object(local_launcher, "load_local_environment")
        self.addCleanup(loader.stop)
        self.local_env_loader = loader.start()

    def test_launcher_uses_explicit_repository_root_env_file(self):
        with patch.object(local_launcher, "create_normal_google_live_app", return_value=object()), \
             patch.object(local_launcher, "Settings") as settings, \
             patch.object(local_launcher, "run_normal_google_live"):
            settings.from_environment.return_value = SimpleNamespace(
                wikimedia_user_agent="TrendScout test", postgres_runtime_enabled=False,
            )
            local_launcher.main(["--root-env-file", "C:/private/trendscout.env", "--port", "8125"])

        self.local_env_loader.assert_called_once()
        self.assertEqual(
            str(self.local_env_loader.call_args.args[0]), "C:\\private\\trendscout.env"
        )

    def test_vercel_runtime_does_not_load_local_env_file(self):
        with patch.dict(os.environ, {"VERCEL": "1"}, clear=False), \
             self.assertRaises(SystemExit):
            local_launcher.main(["--port", "8125"])

        self.local_env_loader.assert_not_called()

    def test_local_source_profile_uses_bulk_google_and_wikimedia(self):
        settings = local_launcher.local_live_settings()

        self.assertEqual(settings, local_launcher.GoogleLiveSettings())

    def test_postgres_runtime_builds_the_postgres_composition(self):
        runtime_settings = SimpleNamespace(
            wikimedia_user_agent="TrendScout test", postgres_runtime_enabled=True,
        )
        database_environment = {
            "DATABASE_URL_POOLED": "postgresql://runtime.invalid/db",
            "DATABASE_URL_UNPOOLED": "postgresql://direct.invalid/db",
        }
        with patch.dict(os.environ, {
            "TREND_SCOUT_POSTGRES_RUNTIME_ENABLED": "true", "VERCEL": "",
        }, clear=False), \
             patch("app.storage.postgres_config.postgres_environment",
                   return_value=database_environment), \
             patch.object(local_launcher, "Settings") as settings, \
             patch.object(local_launcher, "create_normal_google_live_app", return_value=object()) as create_app, \
             patch.object(local_launcher, "run_normal_google_live") as run_app:
            settings.from_environment.return_value = runtime_settings
            local_launcher.main(["--port", "8126", "--defer-ai-classification"])

        composition = create_app.call_args.kwargs["composition_factory"]
        self.assertIsInstance(composition, partial)
        self.assertIs(composition.func, local_launcher.postgres_live_composition)
        self.assertEqual(composition.keywords["postgres_environment"], database_environment)
        self.assertTrue(composition.keywords["defer_ai_classification"])
        self.assertNotIn("youtube_manual_live", composition.keywords)
        run_app.assert_called_once_with(create_app.return_value, port=8126)

    def test_help_does_not_expose_retired_youtube_video_workflows(self):
        with self.assertRaises(SystemExit) as error, patch("sys.stdout") as output:
            local_launcher.main(["--help"])

        self.assertEqual(error.exception.code, 0)
        help_text = "".join(str(call.args[0]) for call in output.write.call_args_list)
        self.assertNotIn("youtube", help_text.casefold())
        self.assertIn("--defer-ai-classification", help_text)


if __name__ == "__main__":
    unittest.main()
