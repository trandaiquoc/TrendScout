"""Wikimedia fixture gateway through local admission and volatile checkpoints."""

import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta

import httpx
from local_security_helpers import private_test_directory
from source_approval_fixtures import Approvals
from test_d5_public_admission import NOW
from test_d5_wikimedia_gateway import USER_AGENT
from test_d5_wikimedia_gateway import response as wikimedia_response

from app.jobs.distributed_worker import DistributedFetchWorker
from app.jobs.public_admission import PublicAdmission
from app.jobs.source_checkpoints import CheckpointGrant
from app.local_smoke_policy import local_smoke_policy
from app.orchestration.distributed_public_fetch import DistributedPublicFetch
from app.sources.catalog import WIKIMEDIA_SOURCE_ID
from app.sources.query_plan import DEFAULT_QUERY_PLAN
from app.sources.wikimedia.live_gateway import WikimediaTopPageGateway
from app.storage.local_smoke_store import LocalSmokeStore
from app.storage.local_sqlite_atomic_state import LocalSQLiteAtomicStateStore
from app.storage.local_volatile_checkpoints import LocalVolatileCheckpoints
from app.workers.d5_source_handlers import D5SourceHandlers
from app.workers.guarded_attempt import GuardedAttemptRunner


class OfflineWorkerCompositionTests(unittest.IsolatedAsyncioTestCase):
    async def test_wikimedia_fixture_uses_bounded_ledger_without_persisting_records(self):
        with tempfile.TemporaryDirectory() as directory:
            path = private_test_directory(directory) / "ledger.sqlite"
            backing = LocalSQLiteAtomicStateStore.for_local_live(path)
            volatile = LocalVolatileCheckpoints(backing, clock=lambda: NOW)
            admission = PublicAdmission(LocalSmokeStore(volatile),
                replace(local_smoke_policy(), enabled=True), state_key="fixture")
            runner = GuardedAttemptRunner(admission, clock=lambda: NOW)
            counts = {WIKIMEDIA_SOURCE_ID: 0}
            gateways = []

            def respond(source):
                def fixture(_request):
                    counts[source] += 1
                    if source == WIKIMEDIA_SOURCE_ID:
                        return httpx.Response(200, json=wikimedia_response(NOW.date()))
                    raise AssertionError("only Wikimedia is an active fixture source")
                return fixture

            wiki = WikimediaTopPageGateway.offline_fixture(Approvals(WIKIMEDIA_SOURCE_ID), runner,
                user_agent=USER_AGENT, transport=httpx.MockTransport(respond(WIKIMEDIA_SOURCE_ID)),
                clock=lambda: NOW)
            gateways.append(wiki)
            try:
                handlers = D5SourceHandlers(wikimedia=wiki,
                    plan=DEFAULT_QUERY_PLAN,
                    observation_date=lambda: NOW.date(), utcnow=lambda: NOW).build()
                handlers = {WIKIMEDIA_SOURCE_ID: handlers[WIKIMEDIA_SOURCE_ID]}
                def grant(source, now):
                    return CheckpointGrant(source, "SYNTHETIC", "fixture-v1",
                        now + timedelta(minutes=5), 120, True)
                worker = DistributedFetchWorker(admission, handlers=handlers,
                    resolve_grant=grant, utcnow=lambda: NOW)
                service = DistributedPublicFetch(admission, worker, resolve_grant=grant, utcnow=lambda: NOW)
                key = "fixture-idempotency-key-001"
                job = service.submit(key)["job_id"]
                self.assertEqual(service.submit(key)["job_id"], job)
                await service.run_once("fixture-worker")
                result = service.status(job)
                self.assertTrue(result["terminal"])
                self.assertEqual(result["data_mode"], "SYNTHETIC")
                self.assertEqual(set(counts.values()), {1})
                self.assertEqual(len(result["sources"]), 1)
                self.assertEqual(result["sources"][0]["source_id"], WIKIMEDIA_SOURCE_ID)
            finally:
                for gateway in gateways:
                    await gateway.aclose()
                volatile.close()


if __name__ == "__main__":
    unittest.main()
