import unittest

import httpx
from fastapi import FastAPI, Request

from app.local_live_guard import LocalLiveGuard


class LocalLiveGuardTests(unittest.IsolatedAsyncioTestCase):
    async def request(self, *, peer="127.0.0.1", url="http://localhost/", headers=None, method="GET", content=None):
        app = FastAPI()

        @app.get("/api/v1/capabilities")
        async def index():
            return {"ok": True}

        @app.post("/api/v1/fetches/{fetch_id}/collections")
        async def recover_fetch_collections(fetch_id: str):
            return {"fetch_id": fetch_id, "status": "MODEL_UNAVAILABLE"}

        @app.get("/api/v1/collections/{collection_id}/keywords")
        async def collection_keywords(collection_id: str):
            return {"collection_id": collection_id}

        @app.get("/api/v1/collections/{collection_id}/top-hot")
        async def collection_top_hot(collection_id: str):
            return {"collection_id": collection_id}

        @app.post("/api/v1/collections/{collection_id}/top-hot")
        async def generate_collection_top_hot(collection_id: str):
            return {"collection_id": collection_id}

        @app.get("/api/v1/collections/classifications/{keyword_id}")
        async def classification(keyword_id: str):
            return {"keyword_id": keyword_id}

        @app.get("/api/v1/collections/keywords/{keyword_id}")
        async def keyword_detail(keyword_id: str):
            return {"keyword_id": keyword_id}

        @app.get("/api/v1/collections/suggestions/{proposal_id}")
        async def suggestion_detail(proposal_id: str):
            return {"proposal_id": proposal_id}

        @app.post("/api/v1/collections/reconciliation/{run_id}/rollback")
        async def rollback(run_id: str):
            return {"run_id": run_id}

        @app.post("/api/v1/collections/{collection_id}/merge")
        async def merge(collection_id: str):
            return {"collection_id": collection_id}

        @app.post("/api/v1/collections/bulk")
        async def collection_bulk():
            return {"ok": True}

        @app.post("/api/v1/collections/reclassify")
        async def reclassify():
            return {"ok": True}

        @app.post("/api/v1/collections/reclassify-cached")
        async def reclassify_cached():
            return {"ok": True}

        @app.get("/api/v1/ai/capabilities")
        async def ai_capabilities():
            return {"ok": True}

        @app.get("/api/v1/ai/jobs")
        async def ai_jobs():
            return {"items": [], "total": 0}

        @app.get("/api/v1/taxonomy/categories")
        async def taxonomy_categories():
            return {"items": []}

        @app.post("/api/v1/ai/classifications/reclassify")
        async def ai_reclassify(request: Request):
            return {"bytes": len(await request.body())}

        @app.post("/api/v1/ai/recommendations")
        async def ai_recommendations(request: Request):
            return {"bytes": len(await request.body())}

        @app.post("/api/v1/ai/classifications/previews/{preview_job_id}/apply")
        async def apply_classification_preview(preview_job_id: str):
            return {"job_id": preview_job_id}

        @app.post("/api/v1/ai/product-ideas")
        async def create_ai_product_idea():
            return {"ok": True}

        @app.patch("/api/v1/ai/product-ideas/{idea_id}")
        async def patch_ai_product_idea(idea_id: str):
            return {"idea_id": idea_id}

        @app.post("/api/v1/ai/jobs/{job_id}/resume")
        async def resume_ai_job(job_id: str, request: Request):
            return {"job_id": job_id, "bytes": len(await request.body())}

        @app.post("/api/v1/ai/jobs/{job_id}/apply-preview")
        async def apply_ai_preview(job_id: str, request: Request):
            return {"job_id": job_id, "bytes": len(await request.body())}

        @app.patch("/api/v1/ai/proposals/{proposal_id}")
        async def patch_ai_proposal(proposal_id: str):
            return {"proposal_id": proposal_id}

        @app.post("/api/v1/collections/suggestions/{proposal_id}/accept")
        async def accept_ai_suggestion(proposal_id: str):
            return {"proposal_id": proposal_id}

        transport = httpx.ASGITransport(app=LocalLiveGuard(app), client=(peer, 1234))
        async with httpx.AsyncClient(transport=transport, base_url=url) as client:
            return await client.request(method, url, headers=headers, content=content)

    async def test_workspace_ai_context_uses_declared_one_mebibyte_limit(self):
        payload = b'{"context":"' + b'x' * (64 * 1024) + b'"}'
        for path in (
            "/api/v1/ai/classifications/reclassify", "/api/v1/ai/recommendations",
            "/api/v1/ai/jobs/job-123/resume", "/api/v1/ai/jobs/job-123/apply-preview",
        ):
            with self.subTest(path=path):
                response = await self.request(
                    url="http://localhost" + path,
                    headers={"Content-Type": "application/json"}, method="POST", content=payload,
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["bytes"], len(payload))

    async def test_other_ai_and_collection_requests_keep_the_32_kib_limit(self):
        payload = b'{"context":"' + b'x' * (64 * 1024) + b'"}'
        for path in ("/api/v1/ai/product-ideas", "/api/v1/collections/bulk"):
            with self.subTest(path=path):
                response = await self.request(
                    url="http://localhost" + path,
                    headers={"Content-Type": "application/json"}, method="POST", content=payload,
                )
                self.assertEqual(response.status_code, 413)

    async def test_loopback_and_same_origin_allowed(self):
        response = await self.request(
            url="http://localhost/api/v1/capabilities",
            headers={"Origin": "http://localhost"},
        )
        self.assertEqual(response.status_code, 200)

    async def test_live_collection_checkpoint_recovery_is_allowed(self):
        fetch_id = "a" * 32
        response = await self.request(
            url=f"http://localhost/api/v1/fetches/{fetch_id}/collections",
            headers={"Origin": "http://localhost"}, method="POST",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["fetch_id"], fetch_id)

    async def test_hierarchical_topic_collection_reads_are_allowed(self):
        topic_id = "topic-a373d39f518501c4d5ddcc150a1e7d87"
        response = await self.request(url=f"http://localhost/api/v1/collections/{topic_id}/keywords")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["collection_id"], topic_id)

    async def test_collection_top_hot_json_read_and_generation_routes_are_allowed(self):
        collection_id = "12345678-1234-1234-1234-123456789abc"
        for method in ("GET", "POST"):
            with self.subTest(method=method):
                response = await self.request(
                    url=f"http://localhost/api/v1/collections/{collection_id}/top-hot",
                    method=method,
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["collection_id"], collection_id)

    async def test_bulk_collection_actions_are_allowed(self):
        response = await self.request(url="http://localhost/api/v1/collections/bulk", method="POST")
        self.assertEqual(response.status_code, 200)

    async def test_cached_reclassification_route_is_allowed(self):
        response = await self.request(url="http://localhost/api/v1/collections/reclassify", method="POST")
        self.assertEqual(response.status_code, 200)

    async def test_targeted_cached_reclassification_route_is_allowed(self):
        response = await self.request(url="http://localhost/api/v1/collections/reclassify-cached", method="POST")
        self.assertEqual(response.status_code, 200)

    async def test_classification_evidence_read_is_allowed(self):
        keyword_id = "a" * 64
        response = await self.request(url=f"http://localhost/api/v1/collections/classifications/{keyword_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["keyword_id"], keyword_id)

    async def test_persisted_keyword_workbench_detail_read_is_allowed(self):
        keyword_id = "b" * 64
        response = await self.request(url=f"http://localhost/api/v1/collections/keywords/{keyword_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["keyword_id"], keyword_id)

    async def test_local_reconciliation_rollback_is_allowed(self):
        run_id = "reconcile-12345678-1234-1234-1234-123456789abc"
        response = await self.request(url=f"http://localhost/api/v1/collections/reconciliation/{run_id}/rollback", method="POST")
        self.assertEqual(response.status_code, 200)

    async def test_ai_actions_and_proposal_lifecycle_are_allowed(self):
        for method, path in (
            ("GET", "/api/v1/ai/capabilities"),
            ("GET", "/api/v1/ai/jobs"),
            ("GET", "/api/v1/taxonomy/categories"),
            ("POST", "/api/v1/ai/classifications/reclassify"),
            ("POST", "/api/v1/ai/classifications/previews/ai_0123456789/apply"),
            ("POST", "/api/v1/ai/product-ideas"),
            ("PATCH", "/api/v1/ai/product-ideas/0123456789abcdef0123456789abcdef"),
            ("POST", "/api/v1/ai/jobs/ai_0123456789/resume"),
            ("POST", "/api/v1/ai/jobs/ai_0123456789/apply-preview"),
            ("PATCH", "/api/v1/ai/proposals/prop_0123456789abcdef0123456789abcdef"),
            ("GET", "/api/v1/collections/suggestions/prop_0123456789abcdef0123456789abcdef"),
            ("POST", "/api/v1/collections/suggestions/prop_0123456789abcdef0123456789abcdef/accept"),
        ):
            with self.subTest(method=method, path=path):
                response = await self.request(url="http://localhost" + path, method=method)
                self.assertEqual(response.status_code, 200)

    async def test_collection_merge_is_allowed(self):
        collection_id = "12345678-1234-1234-1234-123456789abc"
        response = await self.request(
            url=f"http://localhost/api/v1/collections/{collection_id}/merge", method="POST"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["collection_id"], collection_id)

    async def test_remote_peer_host_proxy_and_cross_origin_rejected(self):
        for changes in ({"peer": "192.0.2.1"}, {"url": "http://evil.example/"},
                        {"headers": {"X-Forwarded-For": "127.0.0.1"}},
                        {"headers": {"Origin": "http://evil.example"}},
                        {"url": "https://localhost/"}):
            with self.subTest(changes=changes):
                response = await self.request(**changes)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json()["detail"]["code"], "LOCAL_ONLY")


if __name__ == "__main__":
    unittest.main()
