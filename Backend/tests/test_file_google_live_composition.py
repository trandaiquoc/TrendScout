"""File-state composition must build without database-backed runtime stores."""

import asyncio

from app.google_live_settings import GoogleLiveSettings
from app.orchestration.normal_google_live_composition import normal_google_live_composition
from app.storage.file_atomic_state import FileAtomicStateStore


def test_google_fetch_composition_can_use_only_private_file_state(tmp_path):
    class EmptyCredentials:
        def resolve(self, _reference):
            return ""

    async def compose():
        async with normal_google_live_composition(
            user_agent="TrendScoutOfflineTest/1.0 (https://example.invalid)",
            file_state_directory=tmp_path / "provider-state",
            google_settings=GoogleLiveSettings(),
            credential_provider=EmptyCredentials(),
            preserve_expired_data=True,
        ) as facade:
            assert facade.normal_google_live is True
            assert facade.data_mode == "LIVE"
            assert type(facade.admission.store) is FileAtomicStateStore
            assert facade.admission.store.data_mode == "LIVE"
            assert facade.collection_store is None
            assert set(facade.worker.handlers) == {
                "google_trends_bulk", "wikimedia_pageviews_top_per_country",
            }

    asyncio.run(compose())
    assert not list(tmp_path.rglob("*.sqlite"))
    assert not list(tmp_path.rglob("*.db"))
