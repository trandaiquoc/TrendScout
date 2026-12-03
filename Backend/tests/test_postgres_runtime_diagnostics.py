import logging
import re
from contextlib import contextmanager
from unittest.mock import patch

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.observability.postgres_diagnostics import (
    RequestCorrelationMiddleware,
    log_postgres_failure,
    postgres_internal_error_response,
    postgres_runtime_unavailable_response,
)
from app.ports.atomic_state import CommitOutcomeUnknown
from app.storage.postgres_atomic_state import PostgresAtomicStateStore, PostgresCoordinationError
from app.storage.postgres_connection import PostgresConnectionError, _connection_error


def _request(request_id="a" * 32):
    return Request({
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/v1/fetches",
        "raw_path": b"/api/v1/fetches",
        "query_string": b"token=must-not-log",
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
        "state": {"request_id": request_id},
    })


def test_coordination_error_logs_valid_metadata_without_exception_text(caplog):
    error = PostgresCoordinationError(
        "DATABASE_URL=postgresql://user:secret@db.invalid/name",
        failure_phase="STATE_LOAD",
        exception_type="OperationalError",
        sqlstate="08006",
        latency_ms=23,
    )
    request_id = "b" * 32
    request = _request(request_id)
    caplog.set_level(logging.ERROR, logger="test.postgres")

    from app.observability.postgres_diagnostics import postgres_failure_fields

    fields = postgres_failure_fields(
        request, error, error_code="POSTGRES_RUNTIME_UNAVAILABLE",
    )
    log_postgres_failure(
        logging.getLogger("test.postgres"), request, error,
        error_code="POSTGRES_RUNTIME_UNAVAILABLE",
    )

    record = caplog.records[-1]
    assert fields["exception_class"] == "PostgresCoordinationError"
    assert fields["cause_class"] == "OperationalError"
    assert fields["sqlstate"] == "08006"
    assert fields["failure_phase"] == "STATE_LOAD"
    assert record.postgres_failure["request_id"] == request_id
    assert "secret" not in caplog.text
    assert "postgresql://" not in caplog.text
    assert "must-not-log" not in caplog.text


def test_invalid_sqlstate_is_not_logged():
    error = PostgresCoordinationError(
        "private driver detail", failure_phase="CONNECT",
        exception_type="OperationalError", sqlstate="0800;secret", latency_ms=1,
    )
    fields = log_postgres_failure(
        logging.getLogger("test.postgres"), _request(), error,
    )
    assert fields["sqlstate"] == "UNKNOWN"


def test_connection_error_is_distinguished_and_pool_timeout_has_safe_code(caplog):
    from psycopg_pool import PoolTimeout

    error = _connection_error("DATABASE_URL", PoolTimeout("private pool message"), latency_ms=8)
    fields = log_postgres_failure(
        logging.getLogger("test.postgres"), _request(), error,
    )
    assert fields["exception_class"] == "PostgresConnectionError"
    assert fields["cause_class"] == "PoolTimeout"
    assert fields["error_code"] == "POSTGRES_POOL_TIMEOUT"
    assert fields["failure_phase"] == "CONNECT"
    assert fields["latency_ms"] == 8
    assert "private pool message" not in caplog.text


def test_runtime_unavailable_response_contract_and_request_log_correlation(caplog):
    app = FastAPI()
    app.add_middleware(RequestCorrelationMiddleware)

    @app.exception_handler(PostgresCoordinationError)
    async def handle_coordination_error(request: Request, error: Exception):
        return postgres_runtime_unavailable_response(request, error)

    @app.post("/api/v1/fetches")
    async def fetch():
        raise PostgresCoordinationError(
            "do not expose this", failure_phase="STATE_LOAD",
            exception_type="OperationalError", sqlstate="08006", latency_ms=4,
        )

    caplog.set_level(logging.ERROR, logger="app.main")
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/fetches?secret=private",
            headers={"X-Request-ID": "untrusted-client-id"},
        )

    request_id = response.headers["X-Request-ID"]
    assert re.fullmatch(r"[0-9a-f]{32}", request_id)
    assert request_id != "untrusted-client-id"
    assert response.status_code == 503
    assert response.json() == {"detail": {"code": "POSTGRES_RUNTIME_UNAVAILABLE"}}
    assert response.headers["Cache-Control"] == "no-store"
    records = [record for record in caplog.records if hasattr(record, "postgres_failure")]
    assert records[-1].postgres_failure["request_id"] == request_id
    assert records[-1].postgres_failure["method"] == "POST"
    assert records[-1].postgres_failure["route"] == "/api/v1/fetches"
    assert "private" not in caplog.text


def test_commit_outcome_unknown_keeps_generic_failure_response_and_is_logged(caplog):
    error = CommitOutcomeUnknown("coordination commit outcome unknown")
    caplog.set_level(logging.ERROR, logger="app.main")
    response = postgres_internal_error_response(_request(), error,
                                               error_code="COMMIT_OUTCOME_UNKNOWN")
    assert response.status_code == 500
    assert response.body == b"Internal Server Error"
    assert response.headers["x-request-id"] == "a" * 32
    record = next(item for item in caplog.records if hasattr(item, "postgres_failure"))
    assert record.postgres_failure["exception_class"] == "CommitOutcomeUnknown"
    assert record.postgres_failure["error_code"] == "COMMIT_OUTCOME_UNKNOWN"


def test_connection_error_has_validated_sqlstate_metadata():
    class DriverError(Exception):
        sqlstate = "08006"

    error = _connection_error("DATABASE_URL", DriverError("sensitive"), latency_ms=10)
    assert error.exception_type == "DriverError"
    assert error.sqlstate == "08006"
    assert error.failure_phase == "CONNECT"
    assert error.latency_ms == 10


def test_connection_error_discards_invalid_sqlstate():
    class DriverError(Exception):
        sqlstate = "bad sqlstate"

    error = _connection_error("DATABASE_URL", DriverError("sensitive"))
    assert error.sqlstate is None


def test_coordination_wrapper_preserves_connection_cause_metadata():
    connection_error = PostgresConnectionError(
        "safe connection diagnostic", code="POSTGRES_POOL_TIMEOUT",
        exception_type="PoolTimeout", latency_ms=10,
    )

    @contextmanager
    def failed_connection(_environment):
        raise connection_error
        yield None

    store = PostgresAtomicStateStore({})
    with patch("app.storage.postgres_atomic_state.postgres_connection", failed_connection):
        try:
            store.transact("scope", lambda state: (state, None))
        except PostgresConnectionError as captured:
            assert captured.exception_type == "PoolTimeout"
            assert captured.code == "POSTGRES_POOL_TIMEOUT"
        else:
            raise AssertionError("PostgreSQL connection failure was not propagated")
