from __future__ import annotations

from unittest.mock import patch

import pytest

from app.local_environment import LocalEnvironmentError, load_local_environment


def test_local_env_loads_all_config_keys_and_keeps_process_precedence(tmp_path):
    path = tmp_path / ".env"
    path.write_text(
        "# Dummy-only fixture\n"
        "DATABASE_URL=file-database\n"
        "GROQ_API_KEY=dummy-groq-key\n"
        "CLOUDFLARE_ACCOUNT_ID=dummy-cloudflare-account\n"
        "CLOUDFLARE_API_TOKEN=dummy-cloudflare-token\n"
        "GOOGLE_BIGQUERY_PROJECT_ID='dummy-serpapi-key' # fixture\n"
        "export TREND_SCOUT_DEMO_PORT=8123\n"
        "GOOGLE_CLOUD_PROJECT=demo-project\n",
        encoding="utf-8",
    )
    environment = {
        "DATABASE_URL": "process-database",
        "GROQ_API_KEY": "",
        "CLOUDFLARE_ACCOUNT_ID": "dummy-cloudflare-account",
        "CLOUDFLARE_API_TOKEN": "dummy-cloudflare-token",
    }

    with patch("app.local_environment.verify_private_file"):
        loaded = load_local_environment(path, environment)

    assert environment == {
        "DATABASE_URL": "process-database",
        "GROQ_API_KEY": "",
        "CLOUDFLARE_ACCOUNT_ID": "dummy-cloudflare-account",
        "CLOUDFLARE_API_TOKEN": "dummy-cloudflare-token",
        "GOOGLE_BIGQUERY_PROJECT_ID": "dummy-serpapi-key",
        "TREND_SCOUT_DEMO_PORT": "8123",
        "GOOGLE_CLOUD_PROJECT": "demo-project",
    }
    assert set(loaded) == {
        "GOOGLE_BIGQUERY_PROJECT_ID", "TREND_SCOUT_DEMO_PORT", "GOOGLE_CLOUD_PROJECT",
    }
    assert "dummy" not in repr(loaded)


@pytest.mark.parametrize(
    "contents",
    [
        "GROQ_API_KEY=dummy-one\nGROQ_API_KEY=dummy-two\n",
        "GROQ_API_KEY='unterminated\n",
        "not-an-assignment dummy-value\n",
    ],
)
def test_invalid_dotenv_fails_without_disclosing_values(tmp_path, contents):
    path = tmp_path / ".env"
    path.write_text(contents, encoding="utf-8")
    with patch("app.local_environment.verify_private_file"):
        with pytest.raises(LocalEnvironmentError) as captured:
            load_local_environment(path, {})
    assert "dummy" not in str(captured.value)


def test_missing_local_env_is_optional(tmp_path):
    assert load_local_environment(tmp_path / "missing.env", {}) == ()
