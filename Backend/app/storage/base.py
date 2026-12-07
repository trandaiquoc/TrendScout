"""Backward-compatible storage contracts; application ports live in app.ports."""

from typing import Protocol

from app.models.observations import DatasetSnapshot, PageObservation
from app.ports.storage import (
    AnalysisStorage as AnalysisStorage,
)
from app.ports.storage import (
    Record as Record,
)
from app.ports.storage import (
    RecordAlreadyExists as RecordAlreadyExists,
)
from app.ports.storage import (
    RecordKind as RecordKind,
)
from app.ports.storage import (
    RecordNotFound as RecordNotFound,
)
from app.ports.storage import (
    StorageError as StorageError,
)


class ObservationStorage(Protocol):
    async def save_snapshot(
        self, snapshot: DatasetSnapshot, observations: list[PageObservation]
    ) -> None:
        """Legacy prospective interface retained for import compatibility."""
        ...
