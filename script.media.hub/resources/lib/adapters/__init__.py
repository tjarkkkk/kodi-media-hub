# -*- coding: utf-8 -*-
"""Adapter registry & concurrent ThreadPoolExecutor aggregator for Media Hub."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List

from resources.lib.adapters.base import BaseAdapter, log_adapter
from resources.lib.adapters.jsonrpc_bridge import JsonRpcFastAdapter
from resources.lib.adapters.livetv import LiveTvAdapter
from resources.lib.adapters.mediathekview import MediathekViewAdapter
from resources.lib.models import MediaItem
from resources.lib.storage import StorageManager


class AdapterManager:
    """Coordinates all content dimensions asynchronously via ThreadPoolExecutor."""

    def __init__(self, storage: StorageManager, max_workers: int = 6) -> None:
        self.storage = storage
        self.max_workers = max_workers
        self.mediathek = MediathekViewAdapter(storage)
        self.fast_bridge = JsonRpcFastAdapter(storage)
        self.livetv = LiveTvAdapter(storage)
        self.adapters: List[BaseAdapter] = [
            self.livetv,
            self.mediathek,
            self.fast_bridge,
        ]
        self._by_id: Dict[str, BaseAdapter] = {a.adapter_id: a for a in self.adapters}

    def fetch_all_sections(self) -> Dict[str, List[MediaItem]]:
        """Fetch all home-screen rows concurrently without blocking the Kodi UI thread."""
        results: Dict[str, List[MediaItem]] = {
            "live": [],
            "highlights": [],
            "series": [],
            "doku": [],
            "movies": [],
        }

        tasks = {
            "live_tv": lambda: self.livetv.get_live_channels(),
            "live_fast": lambda: self.fast_bridge.get_live_channels(),
            "hl_mvw": lambda: self.mediathek.get_highlights(limit=28),
            "hl_fast": lambda: self.fast_bridge.get_highlights(limit=14),
            "series_mvw": lambda: self.mediathek.get_series(limit=28),
            "series_fast": lambda: self.fast_bridge.get_series(limit=10),
            "doku_mvw": lambda: self.mediathek.get_documentaries(limit=28),
            "movies_fast": lambda: self.fast_bridge.get_movies(limit=20),
            "movies_mvw": lambda: self.mediathek.get_movies(limit=18),
        }

        buckets: Dict[str, List[MediaItem]] = {k: [] for k in tasks}
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            future_map = {pool.submit(fn): key for key, fn in tasks.items()}
            for fut in as_completed(future_map):
                key = future_map[fut]
                try:
                    data = fut.result()
                    if isinstance(data, list):
                        buckets[key] = data
                except Exception as exc:
                    log_adapter("AdapterManager", "Task '{}' failed: {}".format(key, exc), "WARNING")

        # Merge Live: Curated German Free-TV & Sport first, followed by Pluto/FAST live streams
        results["live"] = self._dedupe(buckets["live_tv"] + buckets["live_fast"])
        # Interleave Highlights across ÖR and FAST/Private sources for a rich combined feed
        results["highlights"] = self._dedupe(self._interleave(buckets["hl_mvw"], buckets["hl_fast"]))
        results["series"] = self._dedupe(buckets["series_mvw"] + buckets["series_fast"])
        results["doku"] = self._dedupe(buckets["doku_mvw"])
        results["movies"] = self._dedupe(self._interleave(buckets["movies_fast"], buckets["movies_mvw"]))
        return results

    def search_all(self, query: str, limit_per_adapter: int = 25) -> List[MediaItem]:
        """Run global search concurrently across all active adapters."""
        clean = (query or "").strip()
        if not clean:
            return []

        per_adapter: Dict[str, List[MediaItem]] = {}
        with ThreadPoolExecutor(max_workers=len(self.adapters)) as pool:
            future_map = {
                pool.submit(adapter.search, clean, limit_per_adapter): adapter.adapter_id
                for adapter in self.adapters
                if adapter.is_available()
            }
            for fut in as_completed(future_map):
                aid = future_map[fut]
                try:
                    res = fut.result()
                    per_adapter[aid] = res if isinstance(res, list) else []
                except Exception as exc:
                    log_adapter("AdapterManager", "Search failed for '{}': {}".format(aid, exc), "WARNING")
                    per_adapter[aid] = []

        # Order results: live matches first (if any), then ÖR + FAST interleaved
        ordered = (
            per_adapter.get("livetv", [])
            + self._interleave(per_adapter.get("mediathekview", []), per_adapter.get("jsonrpc_fast", []))
        )
        return self._dedupe(ordered)

    def get_episodes(self, series_item: MediaItem) -> List[MediaItem]:
        """Load complete episode list for a series via its owning adapter."""
        if not series_item:
            return []
        adapter = self._by_id.get(series_item.adapter_id)
        if adapter is not None:
            return adapter.get_episodes(series_item)
        return list(series_item.episodes)

    def get_optional_sources_status(self, refresh: bool = False) -> List[Dict[str, Any]]:
        """Expose Dimension-2 optional add-on status for the UI sources info dialog."""
        return self.fast_bridge.get_optional_addon_status(refresh=refresh)

    @staticmethod
    def _interleave(primary: List[MediaItem], secondary: List[MediaItem]) -> List[MediaItem]:
        if not secondary:
            return list(primary)
        if not primary:
            return list(secondary)
        merged: List[MediaItem] = []
        i, j = 0, 0
        while i < len(primary) or j < len(secondary):
            # 2 primary items per 1 secondary item for balanced highlights
            for _ in range(2):
                if i < len(primary):
                    merged.append(primary[i])
                    i += 1
            if j < len(secondary):
                merged.append(secondary[j])
                j += 1
        return merged

    @staticmethod
    def _dedupe(items: List[MediaItem]) -> List[MediaItem]:
        seen = set()
        out: List[MediaItem] = []
        for it in items:
            if it and it.id and it.id not in seen:
                seen.add(it.id)
                out.append(it)
        return out
