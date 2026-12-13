# -*- coding: utf-8 -*-
"""Unified data model for Media Hub across all content adapters."""

import datetime
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# Canonical category identifiers
CAT_LIVE = "live"
CAT_SERIES = "series"
CAT_DOKU = "doku"
CAT_MOVIE = "movie"
CAT_HIGHLIGHT = "highlight"

# Map normalized source/channel names to bundled skin fallback textures
_CHANNEL_ART_MAP = {
    "ARD": "ch_ard.png",
    "DAS ERSTE": "ch_ard.png",
    "ONE": "ch_ard.png",
    "TAGESSCHAU24": "ch_ard.png",
    "ARD-ALPHA": "ch_ard.png",
    "DW": "ch_ard.png",
    "ZDF": "ch_zdf.png",
    "ZDFNEO": "ch_zdf.png",
    "ZDFINFO": "ch_zdf.png",
    "ZDF-TIVI": "ch_zdf.png",
    "ARTE": "ch_arte.png",
    "ARTE.DE": "ch_arte.png",
    "3SAT": "ch_3sat.png",
    "PHOENIX": "ch_phoenix.png",
    "KIKA": "ch_kika.png",
    "FUNK": "ch_third.png",
    "FUNK.NET": "ch_third.png",
    "NDR": "ch_third.png",
    "WDR": "ch_third.png",
    "BR": "ch_third.png",
    "SWR": "ch_third.png",
    "MDR": "ch_third.png",
    "HR": "ch_third.png",
    "RBB": "ch_third.png",
    "SR": "ch_third.png",
    "ORF": "ch_third.png",
    "SRF": "ch_third.png",
    "SPORTSCHAU": "ch_sport.png",
    "SPORTSTUDIO": "ch_sport.png",
    "SPORT": "ch_sport.png",
    "JOYN": "ch_fast.png",
    "RTL+": "ch_fast.png",
    "PLUTO TV": "ch_fast.png",
    "RAKUTEN TV": "ch_fast.png",
    "NETZKINO": "ch_fast.png",
}


def resolve_fallback_thumb(source: str, category: str = "", is_live: bool = False) -> str:
    """Return a clean bundled skin texture filename matching the source or category."""
    upper = (source or "").strip().upper()
    if upper in _CHANNEL_ART_MAP:
        return _CHANNEL_ART_MAP[upper]
    for key, art in _CHANNEL_ART_MAP.items():
        if key in upper:
            return art
    if is_live:
        return "ch_live.png"
    cat = (category or "").lower()
    if cat == CAT_DOKU:
        return "ch_doku.png"
    if cat == CAT_SERIES:
        return "ch_series.png"
    if cat == CAT_MOVIE:
        return "ch_fast.png"
    return "fallback_thumb.png"


@dataclass
class MediaItem:
    """Normalized media item shared by all adapters, UI views, cache, and player."""

    id: str
    title: str
    subtitle: str = ""
    plot: str = ""
    thumb: str = ""
    fanart: str = ""
    duration: int = 0
    source: str = ""
    category: str = CAT_HIGHLIGHT
    is_live: bool = False
    stream_url: str = ""
    series_id: str = ""
    season: int = 0
    episode: int = 0
    # Additional metadata for UI richness & playback tracking
    timestamp: int = 0
    resume_position: float = 0.0
    resume_percent: int = 0
    adapter_id: str = ""
    is_series: bool = False
    episodes: List["MediaItem"] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.title = (self.title or "").strip()
        self.subtitle = (self.subtitle or "").strip()
        self.plot = (self.plot or "").strip()
        self.source = (self.source or "MEDIA HUB").strip()
        self.category = (self.category or CAT_HIGHLIGHT).strip().lower()
        if not self.thumb:
            self.thumb = resolve_fallback_thumb(self.source, self.category, self.is_live)
        if not self.fanart:
            self.fanart = self.thumb if self.thumb.startswith("http") else "fallback_fanart.png"

    @property
    def is_series_container(self) -> bool:
        """True when this item represents a grouped series/show with selectable episodes."""
        return bool(self.is_series) or (
            bool(self.series_id) and (len(self.episodes) > 1 or (not self.stream_url and self.category == CAT_SERIES))
        )

    @property
    def episode_code(self) -> str:
        """Format compact S01E02 or Folge N tag."""
        if self.season > 0 and self.episode > 0:
            return "S{:02d}E{:02d}".format(self.season, self.episode)
        if self.episode > 0:
            return "Folge {}".format(self.episode)
        if self.season > 0:
            return "Staffel {}".format(self.season)
        return ""

    def format_duration(self) -> str:
        """Format duration in seconds into readable German label."""
        if self.is_live:
            return "LIVE"
        total = int(self.duration or 0)
        if total <= 0:
            return ""
        minutes = total // 60
        if minutes < 60:
            return "{} Min.".format(max(1, minutes))
        hours = minutes // 60
        rem = minutes % 60
        if rem == 0:
            return "{} Std.".format(hours)
        return "{} Std. {} Min.".format(hours, rem)

    def format_airdate(self) -> str:
        """Format broadcast unix timestamp into DD.MM.YYYY."""
        if not self.timestamp or self.timestamp <= 0:
            return ""
        try:
            dt = datetime.datetime.fromtimestamp(int(self.timestamp))
            return dt.strftime("%d.%m.%Y")
        except (ValueError, OSError, OverflowError):
            return ""

    def format_meta_line(self) -> str:
        """Build a concise metadata strip for the Hero banner."""
        parts = []
        if self.is_live:
            parts.append("LIVE-STREAM")
        else:
            dur = self.format_duration()
            if dur:
                parts.append(dur)
            air = self.format_airdate()
            if air:
                parts.append(air)
        if self.is_series_container and self.episodes:
            parts.append("{} Folgen".format(len(self.episodes)))
        elif self.episode_code:
            parts.append(self.episode_code)
        elif self.resume_percent > 0 and not self.is_live:
            parts.append("{}% gesehen".format(self.resume_percent))
        return "  •  ".join(parts)

    def to_dict(self, include_episodes: bool = True) -> Dict[str, Any]:
        """Serialize MediaItem to JSON-safe dict."""
        data = {
            "id": self.id,
            "title": self.title,
            "subtitle": self.subtitle,
            "plot": self.plot,
            "thumb": self.thumb,
            "fanart": self.fanart,
            "duration": int(self.duration or 0),
            "source": self.source,
            "category": self.category,
            "is_live": bool(self.is_live),
            "stream_url": self.stream_url,
            "series_id": self.series_id,
            "season": int(self.season or 0),
            "episode": int(self.episode or 0),
            "timestamp": int(self.timestamp or 0),
            "resume_position": float(self.resume_position or 0.0),
            "resume_percent": int(self.resume_percent or 0),
            "adapter_id": self.adapter_id,
            "is_series": bool(self.is_series),
            "extra": self.extra if isinstance(self.extra, dict) else {},
        }
        if include_episodes and self.episodes:
            data["episodes"] = [ep.to_dict(include_episodes=False) for ep in self.episodes]
        else:
            data["episodes"] = []
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MediaItem":
        """Reconstruct MediaItem from serialized dict."""
        if not isinstance(data, dict):
            return cls(id="", title="Unbekannt")
        raw_eps = data.get("episodes") or []
        episodes = [cls.from_dict(ep) for ep in raw_eps if isinstance(ep, dict)]
        return cls(
            id=str(data.get("id", "")),
            title=str(data.get("title", "")),
            subtitle=str(data.get("subtitle", "")),
            plot=str(data.get("plot", "")),
            thumb=str(data.get("thumb", "")),
            fanart=str(data.get("fanart", "")),
            duration=int(data.get("duration") or 0),
            source=str(data.get("source", "")),
            category=str(data.get("category", CAT_HIGHLIGHT)),
            is_live=bool(data.get("is_live", False)),
            stream_url=str(data.get("stream_url", "")),
            series_id=str(data.get("series_id", "")),
            season=int(data.get("season") or 0),
            episode=int(data.get("episode") or 0),
            timestamp=int(data.get("timestamp") or 0),
            resume_position=float(data.get("resume_position") or 0.0),
            resume_percent=int(data.get("resume_percent") or 0),
            adapter_id=str(data.get("adapter_id", "")),
            is_series=bool(data.get("is_series", False)),
            episodes=episodes,
            extra=dict(data.get("extra") or {}),
        )
