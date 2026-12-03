"""Resolve PostgreSQL provider URLs and verify pooled/direct database identity."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Mapping
from urllib.parse import urlsplit

import psycopg

from app.storage.local_file_security import UnsafeLocalFile, verify_private_file
from app.storage.postgres_connection import (
    PostgresConfigurationError,
    PostgresConnectionError,
    postgres_connection,
)

# DATABASE_URL/DATABASE_URL_UNPOOLED were the original TrendScout/Neon contract.
# Prisma Postgres on Vercel now supplies DATABASE_URL_POOLED for runtime traffic
# and three equivalent direct aliases. Resolve every provider name here so the
# rest of the application retains one stable internal contract.
_NAMES = (
    "DATABASE_URL", "DATABASE_URL_UNPOOLED", "DATABASE_URL_POOLED",
    "POSTGRES_URL", "PRISMA_DATABASE_URL",
)
_MAX_ENV_BYTES = 16_384


def _url_host(value: str | None) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = urlsplit(value.strip())
        if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname:
            return None
        return parsed.hostname.lower().rstrip(".")
    except ValueError:
        return None


def _is_pooled_host(host: str | None) -> bool:
    return host == "pooled.db.prisma.io" or bool(
        host and host.split(".", 1)[0].endswith("-pooler")
    )


def _same_host_pair(left: str, right: str) -> str | None:
    """Return a safe endpoint identity only for known pooled/direct pairs."""
    if left == "pooled.db.prisma.io" and right == "db.prisma.io":
        return "prisma-postgres"
    left_label, left_dot, left_rest = left.partition(".")
    right_label, right_dot, right_rest = right.partition(".")
    if left_dot and right_dot and left_rest == right_rest:
        if left_label.endswith("-pooler") and left_label[:-7] == right_label:
            return left_rest
        if right_label.endswith("-pooler") and right_label[:-7] == left_label:
            return right_rest
    if left == right:
        return left
    return None


def postgres_environment(
    environment: Mapping[str, str], env_file: Path | None = None,
) -> dict[str, str]:
    """Resolve environment aliases to pooled ``DATABASE_URL`` and direct URL.

    Process variables override matching dotenv keys. The file is read-only and
    values are never included in errors or diagnostics. Returned names preserve
    the historic internal contract consumed by connection and runtime code.
    """
    values: dict[str, str] = {}
    if env_file is not None and env_file.exists():
        try:
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(env_file, flags)
            try:
                info = os.fstat(descriptor)
                if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_ENV_BYTES:
                    raise PostgresConfigurationError("database environment file is unsafe")
                verify_private_file(env_file)
                with os.fdopen(descriptor, "rb") as stream:
                    descriptor = -1
                    raw = stream.read(_MAX_ENV_BYTES + 1)
                if len(raw) > _MAX_ENV_BYTES:
                    raise PostgresConfigurationError("database environment file is too large")
                for line in raw.decode("utf-8-sig").splitlines():
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    name, separator, value = line.removeprefix("export ").partition("=")
                    name = name.strip()
                    if name not in _NAMES:
                        continue
                    if not separator or name in values:
                        raise PostgresConfigurationError(
                            "duplicate or invalid database configuration"
                        )
                    value = value.strip()
                    if value.startswith(("'", '"')) or value.endswith(("'", '"')):
                        if len(value) < 2 or value[0] not in {"'", '"'} or value[-1] != value[0]:
                            raise PostgresConfigurationError("invalid quoted database configuration")
                        value = value[1:-1]
                    values[name] = value
            finally:
                if descriptor != -1:
                    os.close(descriptor)
        except (OSError, UnicodeError, UnsafeLocalFile):
            raise PostgresConfigurationError(
                "database environment file is unavailable or unsafe"
            ) from None

    # Respect the process override for each integration variable independently.
    for name in _NAMES:
        if name in environment:
            values[name] = environment[name]

    pooled = values.get("DATABASE_URL_POOLED")
    database_url = values.get("DATABASE_URL")
    direct_legacy = values.get("DATABASE_URL_UNPOOLED")
    direct_aliases = [
        values[name] for name in (
            "DATABASE_URL", "POSTGRES_URL", "PRISMA_DATABASE_URL",
            "DATABASE_URL_UNPOOLED",
        )
        if isinstance(values.get(name), str) and values[name].strip()
        and (name != "DATABASE_URL" or not _is_pooled_host(_url_host(values[name])))
    ]

    # With the legacy Neon pair, DATABASE_URL is pooled and *_UNPOOLED is direct.
    # With Prisma, DATABASE_URL and the two provider aliases are direct.
    if not pooled and database_url and _is_pooled_host(_url_host(database_url)):
        pooled = database_url

    if not pooled:
        raise PostgresConfigurationError("pooled PostgreSQL URL is required")
    if not _url_host(pooled) or not _is_pooled_host(_url_host(pooled)):
        raise PostgresConfigurationError("pooled PostgreSQL URL is invalid")

    # The old explicit direct name wins only when it is present. Otherwise use
    # Prisma's direct DATABASE_URL, then its equivalent integration aliases.
    if direct_legacy:
        direct = direct_legacy
    elif database_url and not _is_pooled_host(_url_host(database_url)):
        direct = database_url
    else:
        direct = next((values.get(name) for name in ("POSTGRES_URL", "PRISMA_DATABASE_URL")
                       if values.get(name)), None)

    if not isinstance(direct, str) or not direct.strip():
        raise PostgresConfigurationError("direct PostgreSQL URL is required")
    direct_host = _url_host(direct)
    if not direct_host or _is_pooled_host(direct_host):
        raise PostgresConfigurationError("direct PostgreSQL URL is invalid")
    pooled_host = _url_host(pooled)
    if not _same_host_pair(pooled_host, direct_host):
        raise PostgresConfigurationError("pooled and direct PostgreSQL endpoints are incompatible")

    # Direct aliases managed by Prisma should be identical. This catches stale
    # environment overrides before opening either endpoint.
    direct_values = [value for value in direct_aliases if value != pooled]
    if any(value != direct for value in direct_values):
        raise PostgresConfigurationError("direct PostgreSQL aliases disagree")
    return {"DATABASE_URL": pooled, "DATABASE_URL_UNPOOLED": direct}


def _identity(connection):
    """Read the strongest available PostgreSQL identity under least privilege."""
    try:
        cluster, database = connection.execute(
            "SELECT system_identifier, current_database() FROM pg_control_system()"
        ).fetchone()
        return ("cluster", cluster, database)
    except psycopg.Error as error:
        # Managed providers commonly deny pg_control_system() to application
        # roles. Fall back only for permission/feature absence, never for an
        # unrelated query or connectivity error.
        if getattr(error, "sqlstate", None) not in {"42501", "42883", "0A000"}:
            raise PostgresConnectionError("database identity query failed") from None
    try:
        row = connection.execute("""SELECT current_database(), current_user, oid,
                encoding, datcollate, datctype
            FROM pg_database WHERE datname = current_database()""").fetchone()
    except psycopg.Error:
        raise PostgresConnectionError("database identity fallback query failed") from None
    if not row or row[2] is None:
        raise PostgresConfigurationError("database identity is unavailable")
    return ("database", *row)


def verify_same_database(environment: Mapping[str, str]) -> None:
    """Verify both endpoints resolve to the same provider database identity."""
    identities = []
    hosts = []
    for direct in (False, True):
        with postgres_connection(environment, direct=direct) as connection:
            host = connection.info.host
            if not isinstance(host, str) or not host:
                raise PostgresConfigurationError("database endpoint identity is unavailable")
            hosts.append(host.lower().rstrip("."))
            identities.append(_identity(connection))
    host_identity = _same_host_pair(hosts[0], hosts[1])
    if not host_identity or identities[0] != identities[1]:
        raise PostgresConfigurationError(
            "pooled and direct URLs do not identify the same database"
        )
