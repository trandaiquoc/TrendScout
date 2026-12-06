"""RSS transport diagnostics use synthetic responses and never call Google."""

import tempfile
import unittest
from pathlib import Path

import httpx
from source_approval_fixtures import Approvals
from test_d5_public_admission import NOW, SqliteTestStore

from app.jobs.public_admission import PublicAdmission
from app.normal_wikimedia_live_policy import normal_google_live_policy
from app.sources.catalog import GOOGLE_SOURCE_ID
from app.sources.gateway_contracts import GatewayError
from app.sources.google_trends.rss_gateway import GoogleTrendsRSSGateway
from app.sources.query_plan import DEFAULT_QUERY_PLAN
from app.workers.guarded_attempt import GuardedAttemptRunner


class GoogleRSSGatewayDiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        admission = PublicAdmission(
            SqliteTestStore(Path(self.directory.name) / "admission.sqlite"),
            normal_google_live_policy(), state_key="google-rss-test",
        )
        accepted = admission.admit("google-rss-diagnostic-0001", now=NOW)
        self.job_id = accepted["job_id"]
        lease = admission.claim(self.job_id, "worker", now=NOW)
        self.fence = lease["fence"] if isinstance(lease, dict) else lease.fence
        self.runner = GuardedAttemptRunner(admission, clock=lambda: NOW)
        self.approvals = Approvals(GOOGLE_SOURCE_ID)
        self.gateways = []
        self.assertEqual(DEFAULT_QUERY_PLAN.fingerprint,
                         admission.policy.plan_fingerprint)

    async def asyncTearDown(self):
        for gateway in self.gateways:
            await gateway.aclose()
        self.directory.cleanup()

    def gateway(self, handler):
        gateway = GoogleTrendsRSSGateway.offline_fixture(
            self.approvals,
            self.runner,
            transport=httpx.MockTransport(handler),
            clock=lambda: NOW,
        )
        self.gateways.append(gateway)
        return gateway

    def args(self, attempt_id):
        return {
            "job_id": self.job_id,
            "owner": "worker",
            "fence": self.fence,
            "attempt_id": attempt_id,
            "timeout_seconds": 1,
        }

    async def test_network_exception_keeps_sanitized_transport_phase(self):
        def disconnect(request):
            raise httpx.ConnectError("transport detail is not surfaced", request=request)

        with self.assertRaises(GatewayError) as caught:
            await self.gateway(disconnect).fetch_page(**self.args("rss-connect-error"))

        self.assertEqual(caught.exception.code, "UPSTREAM_ERROR")
        self.assertEqual(caught.exception.diagnostic["phase"], "REQUEST_DISPATCH")
        self.assertEqual(caught.exception.diagnostic["exception_class"], "ConnectError")
        self.assertEqual(caught.exception.diagnostic["bytes_received"], 0)

    async def test_wrong_content_type_is_classified_as_response_validation(self):
        gateway = self.gateway(lambda _request: httpx.Response(
            200, headers={"Content-Type": "text/html"}, content=b"<html>blocked</html>"
        ))
        with self.assertRaises(GatewayError) as caught:
            await gateway.fetch_page(**self.args("rss-content-type-error"))

        self.assertEqual(caught.exception.code, "MALFORMED_RESPONSE")
        self.assertEqual(caught.exception.diagnostic["phase"], "RESPONSE_VALIDATION")
        self.assertEqual(caught.exception.diagnostic["http_status"], 200)
        self.assertEqual(caught.exception.diagnostic["bytes_received"], 20)

    async def test_rss_request_disables_compression_to_avoid_decode_failures(self):
        seen = []
        xml = b"<rss><channel><title>Trending</title></channel></rss>"
        gateway = self.gateway(lambda request: (
            seen.append(request) or httpx.Response(
                200, headers={"Content-Type": "application/rss+xml"}, content=xml
            )
        ))

        page = await gateway.fetch_page(**self.args("rss-identity-encoding"))

        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].headers["accept-encoding"], "identity")
        self.assertEqual(page.page.provider_record_count, 0)


if __name__ == "__main__":
    unittest.main()
