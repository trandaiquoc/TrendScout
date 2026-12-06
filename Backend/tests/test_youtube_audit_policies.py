"""Policy pages describe the published version and current runtime guards."""

import unittest

import httpx

from app.main import create_app


class PolicyPageTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_policy_pages_are_complete_relative_and_published(self):
        app = create_app(read_only=True)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://127.0.0.1") as client:
            homepage = await client.get("/")
            privacy = await client.get("/privacy")
            terms = await client.get("/terms")
            css = await client.get("/policy.css")
        self.assertEqual([homepage.status_code, privacy.status_code, terms.status_code,
                          css.status_code], [200, 200, 200, 200])
        self.assertIn('href="/privacy.html"', homepage.text)
        self.assertIn('href="/terms.html"', homepage.text)
        self.assertIn('data-theme', homepage.text)
        self.assertIn('href="policy.css"', privacy.text)
        self.assertIn('href="https://trend-scout-mu.vercel.app/dashboard/terms.html"',
                      privacy.text)
        self.assertIn('href="https://trend-scout-mu.vercel.app/dashboard/privacy.html"',
                      terms.text)
        self.assertIn('trendscout-bulk-data-v1', privacy.text)
        self.assertNotIn('d6-youtube-v2', privacy.text + terms.text)

        self.assertIn('https://support.google.com/trends/answer/4365533',
                      privacy.text + terms.text)
        self.assertIn('No provider key or database credential is sent to the browser',
                      privacy.text)
        self.assertIn('no more than seven days after collection', privacy.text)
        self.assertIn('Google Trends scores are relative interest indexes', terms.text)
        self.assertIn('does not establish US authorship, readership, viewership, purchase intent or demand',
                      terms.text)
        self.assertIn('Do not bypass source approvals', terms.text)
        self.assertIn('do not designate a governing-law jurisdiction', terms.text)
        self.assertIn('They do not add an uptime, warranty, indemnity or service-level commitment',
                      terms.text)
        self.assertIn('@media (max-width: 560px)', css.text)
        self.assertIn(':focus-visible', css.text)

    async def test_read_only_dashboard_serves_published_policy_without_enabling_fetch(self):
        app = create_app(read_only=True)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://127.0.0.1") as client:
            policy = await client.get("/privacy")
            capabilities = await client.get("/api/v1/capabilities")
            blocked = await client.post("/api/v1/fetches", json={})
        self.assertEqual(policy.status_code, 200)
        self.assertIn('trendscout-bulk-data-v1', policy.text)
        self.assertIn('PostgreSQL operational state as available', policy.text)
        self.assertFalse(capabilities.json()["fetch_enabled"])
        self.assertEqual(blocked.status_code, 405)


if __name__ == "__main__":
    unittest.main()
