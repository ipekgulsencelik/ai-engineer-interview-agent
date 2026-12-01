from __future__ import annotations

import threading
from dataclasses import replace
from datetime import UTC, datetime

from src.application.ports.question_repository import QuestionRepository
from src.domain.entities.question import Question
from src.domain.market.market_snapshot import MarketSnapshot
from src.infrastructure.market.market_data_store import MarketDataError, MarketDataStore
from src.shared.logging.logger import logger

STALE_AFTER_DAYS = 7  # PROJECT_CONTEXT 13: warn when weights are older than a week


class MarketWeightsProvider:
    """
    Latest JobIntel snapshot, reloaded when question_weights.json changes.

    A missing or unreadable file means "no market data": callers fall back to
    the question bank's prior weights instead of failing.
    """

    def __init__(self, store: MarketDataStore) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._version: tuple[int, int, int] | None = None
        self._snapshot: MarketSnapshot | None = None

    def snapshot(self) -> MarketSnapshot | None:
        path = self._store.weights_path
        try:
            stat = path.stat()
        except FileNotFoundError:
            return None
        # JobIntel replaces the file atomically, so inode, size or mtime change.
        version = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        with self._lock:
            if version != self._version:
                try:
                    self._snapshot = self._store.load_snapshot()
                except MarketDataError as exc:
                    logger.warning("Ignoring invalid market weights.", error=str(exc))
                    self._snapshot = None
                self._version = version
            return self._snapshot

    def is_stale(self, now: datetime | None = None) -> bool:
        snapshot = self.snapshot()
        if snapshot is None:
            return True
        return snapshot.age_days(now or datetime.now(UTC)) > STALE_AFTER_DAYS

    def ranked_categories(self) -> tuple[str, ...] | None:
        snapshot = self.snapshot()
        return snapshot.ranked_categories() if snapshot else None


class MarketWeightedQuestionRepository(QuestionRepository):
    """
    Question bank whose market_weight comes from JobIntel when available.

    Every question of a category gets that category's demand (share of recent
    postings). Without a snapshot, the bank's own priors are used unchanged.
    """

    def __init__(self, *, base: QuestionRepository, weights: MarketWeightsProvider) -> None:
        self._base = base
        self._weights = weights

    def list_all(self) -> list[Question]:
        questions = self._base.list_all()
        snapshot = self._weights.snapshot()
        if snapshot is None:
            return questions
        rates = snapshot.weights()
        return [
            replace(q, market_weight=rates[str(q.category)]) if str(q.category) in rates else q
            for q in questions
        ]

    def get_by_id(self, question_id: str) -> Question | None:
        return next((q for q in self.list_all() if q.id == question_id), None)

    def exists(self) -> bool:
        return self._base.exists()
