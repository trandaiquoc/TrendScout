"""Configuration handling never prints credentials and checks endpoint identity."""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import psycopg
import pytest

from app.storage.postgres_config import postgres_environment, verify_same_database
from app.storage.postgres_connection import PostgresConfigurationError


def test_env_file_reads_only_database_urls_and_environment_takes_precedence(tmp_path):
    path = tmp_path / ".env"
    path.write_text("GOOGLE_BIGQUERY_PROJECT_ID=provider-secret\n"
                    "DATABASE_URL_POOLED='postgres://u:p@pooled.db.prisma.io/postgres'\n"
                    "PRISMA_DATABASE_URL=postgres://u:p@db.prisma.io/postgres\n", encoding="utf-8")
    with patch("app.storage.postgres_config.verify_private_file"):
        values = postgres_environment({"POSTGRES_URL": "postgres://u:p@db.prisma.io/postgres"}, path)
    assert values == {
        "DATABASE_URL": "postgres://u:p@pooled.db.prisma.io/postgres",
        "DATABASE_URL_UNPOOLED": "postgres://u:p@db.prisma.io/postgres",
    }
    assert "provider-secret" not in repr(values)


def test_duplicate_environment_values_fail_without_disclosing_them(tmp_path):
    path = tmp_path / ".env"
    path.write_text("DATABASE_URL=secret\nDATABASE_URL=secret\n", encoding="utf-8")
    with patch("app.storage.postgres_config.verify_private_file"):
        with pytest.raises(PostgresConfigurationError) as captured:
            postgres_environment({}, path)
    assert "secret" not in str(captured.value)


def test_identity_compares_normalized_endpoint_cluster_and_database():
    identities = [
        ("sample-pooler.region.example", 123, "business"),
        ("sample.region.example", 123, "business"),
    ]

    @contextmanager
    def connect(_environment, *, direct):
        host, cluster, database = identities[int(direct)]
        yield SimpleNamespace(info=SimpleNamespace(host=host), execute=lambda _query:
                              SimpleNamespace(fetchone=lambda: (cluster, database)))

    with patch("app.storage.postgres_config.postgres_connection", connect):
        verify_same_database({})
        identities[1] = ("other.region.example", 123, "business")
        with pytest.raises(PostgresConfigurationError):
            verify_same_database({})


def test_prisma_integration_aliases_resolve_to_pooled_and_direct():
    direct = "postgresql://u:p@db.prisma.io/postgres"
    pooled = "postgresql://u:p@pooled.db.prisma.io/postgres"
    values = postgres_environment({
        "DATABASE_URL": direct,
        "DATABASE_URL_POOLED": pooled,
        "POSTGRES_URL": direct,
        "PRISMA_DATABASE_URL": direct,
    })
    assert values == {"DATABASE_URL": pooled, "DATABASE_URL_UNPOOLED": direct}


def test_legacy_neon_aliases_keep_pooled_and_direct_roles():
    pooled = "postgresql://u:p@ep-example-pooler.us-east-1.aws.neon.tech/db"
    direct = "postgresql://u:p@ep-example.us-east-1.aws.neon.tech/db"
    values = postgres_environment({"DATABASE_URL": pooled, "DATABASE_URL_UNPOOLED": direct})
    assert values == {"DATABASE_URL": pooled, "DATABASE_URL_UNPOOLED": direct}


def test_process_direct_override_does_not_turn_into_pooled_runtime_url():
    pooled = "postgresql://u:p@pooled.db.prisma.io/postgres"
    direct = "postgresql://u:p@db.prisma.io/postgres"
    with pytest.raises(PostgresConfigurationError, match="aliases disagree"):
        postgres_environment({"DATABASE_URL": direct, "DATABASE_URL_POOLED": pooled,
                              "PRISMA_DATABASE_URL": "postgresql://u:p@other.db.prisma.io/postgres"})


def test_identity_falls_back_when_provider_denies_pg_control_system():
    class PermissionDenied(psycopg.errors.InsufficientPrivilege):
        pass

    class Connection:
        def __init__(self, host):
            self.info = SimpleNamespace(host=host)

        def execute(self, query):
            if "pg_control_system" in query:
                error = PermissionDenied("permission denied")
                error.sqlstate = "42501"
                raise error
            return SimpleNamespace(fetchone=lambda: ("postgres", "owner", 42, 6,
                                                       "en_US.UTF-8", "en_US.UTF-8"))

    @contextmanager
    def connect(_environment, *, direct):
        yield Connection("db.prisma.io" if direct else "pooled.db.prisma.io")

    with patch("app.storage.postgres_config.postgres_connection", connect):
        verify_same_database({})
