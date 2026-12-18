"""Data models shared by every source adapter."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class MediaType(str, Enum):
    MOVIE = "movie"
    SERIES = "series"


@dataclass
class SearchResult:
    """A single hit returned by a source's search endpoint."""

    source: str
    media_type: MediaType
    title: str
    url: str
    year: Optional[str] = None
    poster: Optional[str] = None
    imdb_id: Optional[str] = None
    extra: dict = field(default_factory=dict)


@dataclass
class Season:
    """A season of a series."""

    number: int
    title: str = ""
    episodes: list["Episode"] = field(default_factory=list)


@dataclass
class Episode:
    """A single episode of a series."""

    number: int
    title: str = ""
    url: str = ""
    links: list["MediaLink"] = field(default_factory=list)


@dataclass
class MediaLink:
    """A downloadable / playable link for a movie or episode."""

    url: str
    label: str = ""
    quality: Optional[str] = None
    size: Optional[str] = None
    subtitle: Optional[str] = None
    dub: bool = False
    kind: str = "download"  # download | stream
    referer: Optional[str] = None
    note: Optional[str] = None


@dataclass
class MediaDetail:
    """Full detail for a movie or a series (with seasons/episodes)."""

    source: str
    media_type: MediaType
    title: str
    url: str
    year: Optional[str] = None
    poster: Optional[str] = None
    imdb_id: Optional[str] = None
    links: list[MediaLink] = field(default_factory=list)
    seasons: list[Season] = field(default_factory=list)
    note: Optional[str] = None


class SourceError(Exception):
    """Raised when a source fails to answer a request."""


class SourceUnavailable(SourceError):
    """The source is temporarily unreachable (network, geo-block, bot check...)."""
