"""Synthetic approval values shared by active source gateway tests."""

from datetime import timedelta

from test_d5_public_admission import NOW

from app.sources.gateway_contracts import SourceApproval
from app.sources.query_plan import DEFAULT_QUERY_PLAN


class Approvals:
    def __init__(self, source):
        self.value = SourceApproval(
            source,
            DEFAULT_QUERY_PLAN.fingerprint,
            NOW + timedelta(hours=1),
            "policy-v1",
            approval_id="offline-fixture-approval",
            source_enabled=True,
            global_enabled=True,
            usage_approved=True,
            retention_approved=True,
            quota_approved=True,
            cost_approved=True,
            security_approved=True,
            distributed_controls_verified=True,
            egress_controls_verified=True,
            telemetry_controls_verified=True,
        )

    def current(self, source):
        return self.value if self.value.source_id == source else None
