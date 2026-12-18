"""Fan-out search across every source, with per-source failure isolation."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from .models import MediaType, SearchResult
from .sources import source_map

log = logging.getLogger(__name__)


@dataclass
class SourceOutcome:
    """Result of searching one source."""

    key: str
    name: str
    results: list[SearchResult] = field(default_factory=list)
    error: str | None = None
    elapsed: float = 0.0

    @property
    def ok(self) -> bool:
        return self.error is None


@dataclass
class AggregateResult:
    """Combined outcome of a fan-out search."""

    query: str
    outcomes: list[SourceOutcome] = field(default_factory=list)

    @property
    def sources_with_results(self) -> list[SourceOutcome]:
        return [o for o in self.outcomes if o.results]

    @property
    def total_results(self) -> int:
        return sum(len(o.results) for o in self.outcomes)

    @property
    def failed_sources(self) -> list[SourceOutcome]:
        return [o for o in self.outcomes if o.error]


class SearchService:
    """Runs a query against all sources concurrently."""

    def __init__(self) -> None:
        self._sources = source_map()

    @property
    def sources(self) -> dict:
        return self._sources

    async def close(self) -> None:
        await asyncio.gather(
            *(src.close() for src in self._sources.values()), return_exceptions=True
        )

    async def search(
        self,
        query: str,
        *,
        limit_per_source: int = 8,
        source_keys: list[str] | None = None,
        media_type: MediaType | None = None,
    ) -> AggregateResult:
        """Search every source in parallel and collect the results."""
        keys = source_keys or list(self._sources.keys())
        tasks = []
        for key in keys:
            src = self._sources.get(key)
            if src is None:
                continue
            if media_type is MediaType.MOVIE and not src.supports_movies:
                continue
            if media_type is MediaType.SERIES and not src.supports_series:
                continue
            tasks.append(self._search_one(src.key, src.name, query, limit_per_source))

        outcomes = await asyncio.gather(*tasks, return_exceptions=False)
        result = AggregateResult(query=query)
        for outcome in outcomes:
            if isinstance(outcome, SourceOutcome):
                result.outcomes.append(outcome)
        return result

    async def _search_one(
        self, key: str, name: str, query: str, limit: int
    ) -> SourceOutcome:
        outcome = SourceOutcome(key=key, name=name)
        loop = asyncio.get_running_loop()
        started = loop.time()
        try:
            src = self._sources[key]
            outcome.results = await src.search(query, limit)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - one broken site must not kill the search
            log.warning("source %s failed for %r: %s", key, query, exc)
            outcome.error = f"{type(exc).__name__}: {exc}"[:180]
        outcome.elapsed = loop.time() - started
        return outcome
