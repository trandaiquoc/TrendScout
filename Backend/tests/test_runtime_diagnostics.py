from app.jobs.public_admission import AdmissionDenied
from app.main import _safe_exception_code


def test_safe_exception_code_keeps_internal_codes_only():
    assert _safe_exception_code(AdmissionDenied("POLICY_MISMATCH")) == "POLICY_MISMATCH"


def test_safe_exception_code_does_not_log_arbitrary_messages():
    error = RuntimeError("database-url=postgresql://user:secret@example.invalid/db")
    error.code = "bad code with credentials"
    assert _safe_exception_code(error) == "NONE"
