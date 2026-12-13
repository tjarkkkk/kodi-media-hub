# -*- coding: utf-8 -*-
"""Abstract base adapter and shared HTTP/caching utilities."""

from abc import ABC, abstractmethod
from typing import Any, Callable, List, Optional

import requests

try:
    import xbmc
except ImportError:
    xbmc = None

from resources.lib.models import MediaItem
from resources.lib.storage import DEFAULT_CACHE_TTL, StorageManager

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 MediaHub/1.0"
)


def log_adapter(adapter_name: str, msg: str, level_name: str = "INFO") -> None:
    if xbmc is not None:
        level = getattr(xbmc, "LOG" + level_name, xbmc.LOGINFO)
        xbmc.log("[Media Hub][{}] {}".format(adapter_name, msg), level)


class BaseAdapter(ABC):
    """Base contract for every Media Hub content source adapter."""

    adapter_id: str = "base"
    display_name: str = "Base Adapter"

    def __init__(self, storage: StorageManager) -> None:
        self.storage = storage
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept-Language": "de-DE,de;q=0.9,en;q=0.5",
            }
        )

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if this adapter can currently provide content."""

    def get_live_channels(self) -> List[MediaItem]:
        """Return live TV / FAST streams provided by this adapter."""
        return []

    def get_highlights(self, limit: int = 30) -> List[MediaItem]:
        """Return curated or fresh highlights."""
        return []

    def get_series(self, limit: int = 30) -> List[MediaItem]:
        """Return grouped series / shows."""
        return []

    def get_documentaries(self, limit: int = 30) -> List[MediaItem]:
        """Return documentaries, reportages, and knowledge content."""
        return []

    def get_movies(self, limit: int = 30) -> List[MediaItem]:
        """Return feature films / free cinema movies."""
        return []

    def search(self, query: str, limit: int = 30) -> List[MediaItem]:
        """Search across this adapter's catalog."""
        return []

    def get_episodes(self, series_item: MediaItem) -> List[MediaItem]:
        """Load full episode list for a grouped series item."""
        return list(series_item.episodes) if series_item and series_item.episodes else []

    # ------------------------------------------------------------------
    # Cached MediaItem list helper
    # ------------------------------------------------------------------

    def _cached_items(
        self,
        cache_key: str,
        loader: Callable[[], List[MediaItem]],
        ttl: int = DEFAULT_CACHE_TTL,
    ) -> List[MediaItem]:
        """Load items from 30-minute JSON cache or invoke loader and store result."""
        cached = self.storage.get_cache(cache_key, ttl=ttl)
        if isinstance(cached, list):
            return [MediaItem.from_dict(entry) for entry in cached if isinstance(entry, dict)]

        items = loader()
        if items:
            self.storage.set_cache(cache_key, [it.to_dict(include_episodes=True) for it in items])
        return items

    def _http_get_json(self, url: str, params: Optional[dict] = None, timeout: int = 10) -> Optional[Any]:
        try:
            resp = self.session.get(url, params=params, timeout=(5, timeout))
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            log_adapter(self.display_name, "HTTP GET JSON failed ({}): {}".format(url, exc), "DEBUG")
            return None

    def _http_get_text(self, url: str, timeout: int = 10) -> Optional[str]:
        try:
            resp = self.session.get(url, timeout=(5, timeout))
            resp.raise_for_status()
            return resp.text
        except Exception as exc:
            log_adapter(self.display_name, "HTTP GET text failed ({}): {}".format(url, exc), "DEBUG")
            return None
