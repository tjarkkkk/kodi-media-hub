# -*- coding: utf-8 -*-
"""Persistent Continue-Watching history & 30-minute JSON API cache."""

import hashlib
import json
import os
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional

try:
    import xbmc
    import xbmcvfs
except ImportError:
    xbmc = None
    xbmcvfs = None

from resources.lib import ADDON_ID
from resources.lib.models import MediaItem

DEFAULT_CACHE_TTL = 1800  # 30 minutes
CACHE_SCHEMA_VERSION = "v12"
MIN_RESUME_SECONDS = 15.0
COMPLETE_THRESHOLD_RATIO = 0.92


def _translate_path(special_path: str) -> str:
    """Resolve Kodi special:// paths, with a safe local fallback outside Kodi."""
    if xbmcvfs is not None and hasattr(xbmcvfs, "translatePath"):
        return xbmcvfs.translatePath(special_path)
    if xbmc is not None and hasattr(xbmc, "translatePath"):
        return xbmc.translatePath(special_path)
    base = os.path.join(tempfile.gettempdir(), "kodi_media_hub_sim")
    cleaned = special_path.replace("special://", "").strip("/")
    return os.path.join(base, cleaned)


def _log(msg: str, level_name: str = "INFO") -> None:
    if xbmc is not None:
        level = getattr(xbmc, "LOG" + level_name, xbmc.LOGINFO)
        xbmc.log("[Media Hub][Storage] {}".format(msg), level)


class StorageManager:
    """Thread-safe cache (special://temp) and Continue-Watching store (special://profile)."""

    def __init__(self, cache_ttl: int = DEFAULT_CACHE_TTL) -> None:
        self.cache_ttl = cache_ttl
        self.cache_dir = _translate_path("special://temp/{}/".format(ADDON_ID))
        self.profile_dir = _translate_path("special://profile/addon_data/{}/".format(ADDON_ID))
        self.history_path = os.path.join(self.profile_dir, "history.json")
        self._cache_lock = threading.Lock()
        self._history_lock = threading.Lock()
        self._ensure_dirs()

    def _ensure_dirs(self) -> None:
        for directory in (self.cache_dir, self.profile_dir):
            try:
                os.makedirs(directory, exist_ok=True)
            except OSError as exc:
                _log("Could not create directory {}: {}".format(directory, exc), "WARNING")

    @staticmethod
    def _atomic_write_json(path: str, payload: Any) -> bool:
        directory = os.path.dirname(path)
        os.makedirs(directory, exist_ok=True)
        tmp_path = "{}.{}.tmp".format(path, threading.get_ident())
        try:
            with open(tmp_path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
            os.replace(tmp_path, path)
            return True
        except Exception as exc:
            _log("Failed writing {}: {}".format(path, exc), "WARNING")
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError:
                pass
            return False

    # ------------------------------------------------------------------
    # JSON API Cache (30-minute TTL in special://temp/script.media.hub/)
    # ------------------------------------------------------------------

    def _cache_file_for_key(self, key: str) -> str:
        versioned = "{}:{}".format(CACHE_SCHEMA_VERSION, key)
        digest = hashlib.sha256(versioned.encode("utf-8")).hexdigest()[:32]
        safe_prefix = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in key[:24])
        return os.path.join(self.cache_dir, "{}_{}_{}.json".format(CACHE_SCHEMA_VERSION, safe_prefix, digest))

    def get_cache(self, key: str, ttl: Optional[int] = None) -> Optional[Any]:
        """Retrieve cached data if present and within TTL."""
        effective_ttl = self.cache_ttl if ttl is None else ttl
        path = self._cache_file_for_key(key)
        with self._cache_lock:
            if not os.path.exists(path):
                return None
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    wrapper = json.load(fh)
                saved_at = float(wrapper.get("saved_at", 0.0))
                if (time.time() - saved_at) > effective_ttl:
                    return None
                return wrapper.get("data")
            except Exception:
                return None

    def set_cache(self, key: str, data: Any) -> None:
        """Persist JSON-serializable data into the cache."""
        path = self._cache_file_for_key(key)
        payload = {
            "key": key,
            "saved_at": time.time(),
            "data": data,
        }
        with self._cache_lock:
            self._atomic_write_json(path, payload)

    def clear_cache(self) -> int:
        """Remove all cached JSON files and return count removed."""
        removed = 0
        with self._cache_lock:
            if not os.path.isdir(self.cache_dir):
                return 0
            for entry in os.listdir(self.cache_dir):
                if entry.endswith(".json") or entry.endswith(".tmp"):
                    full = os.path.join(self.cache_dir, entry)
                    try:
                        os.remove(full)
                        removed += 1
                    except OSError:
                        pass
        return removed

    # ------------------------------------------------------------------
    # Continue Watching History (special://profile/.../history.json)
    # ------------------------------------------------------------------

    def _load_history_raw(self) -> Dict[str, Dict[str, Any]]:
        if not os.path.exists(self.history_path):
            return {}
        try:
            with open(self.history_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                return data
        except Exception as exc:
            _log("Failed reading history.json: {}".format(exc), "WARNING")
        return {}

    def _save_history_raw(self, entries: Dict[str, Dict[str, Any]]) -> None:
        self._atomic_write_json(self.history_path, entries)

    def save_progress(
        self,
        item: MediaItem,
        position: float,
        total_duration: float,
        completed: bool = False,
    ) -> None:
        """Record playback progress or clear item if completed."""
        if not item or not item.id or item.is_live:
            return

        effective_total = float(total_duration or item.duration or 0.0)
        pos = max(0.0, float(position or 0.0))

        with self._history_lock:
            entries = self._load_history_raw()

            if completed or (effective_total > 60 and (pos / effective_total) >= COMPLETE_THRESHOLD_RATIO):
                if item.id in entries:
                    del entries[item.id]
                    self._save_history_raw(entries)
                return

            if pos < MIN_RESUME_SECONDS:
                return

            percent = 0
            if effective_total > 0:
                percent = max(1, min(99, int(round((pos / effective_total) * 100.0))))

            item_dict = item.to_dict(include_episodes=False)
            item_dict["resume_position"] = pos
            item_dict["resume_percent"] = percent
            if effective_total > 0:
                item_dict["duration"] = int(effective_total)

            entries[item.id] = {
                "last_watched": time.time(),
                "position": pos,
                "duration": effective_total,
                "percent": percent,
                "item": item_dict,
            }

            # Keep history bounded to latest 50 items
            if len(entries) > 50:
                sorted_keys = sorted(
                    entries.keys(),
                    key=lambda k: float(entries[k].get("last_watched", 0.0)),
                    reverse=True,
                )
                entries = {k: entries[k] for k in sorted_keys[:50]}

            self._save_history_raw(entries)

    def get_resume_position(self, item_id: str) -> float:
        """Return stored resume offset in seconds for an item, or 0.0."""
        if not item_id:
            return 0.0
        with self._history_lock:
            entries = self._load_history_raw()
            entry = entries.get(item_id)
            if not entry:
                return 0.0
            return float(entry.get("position", 0.0))

    def remove_from_history(self, item_id: str) -> None:
        """Remove a specific item from Continue Watching."""
        if not item_id:
            return
        with self._history_lock:
            entries = self._load_history_raw()
            if item_id in entries:
                del entries[item_id]
                self._save_history_raw(entries)

    def get_history(self, limit: int = 25) -> List[MediaItem]:
        """Return Continue Watching items ordered by most recently watched."""
        with self._history_lock:
            entries = self._load_history_raw()

        ordered = sorted(
            entries.values(),
            key=lambda e: float(e.get("last_watched", 0.0)),
            reverse=True,
        )
        results: List[MediaItem] = []
        for entry in ordered[:limit]:
            raw_item = entry.get("item")
            if not isinstance(raw_item, dict):
                continue
            media = MediaItem.from_dict(raw_item)
            media.resume_position = float(entry.get("position", 0.0))
            media.resume_percent = int(entry.get("percent", 0))
            if entry.get("duration"):
                media.duration = int(entry["duration"])
            results.append(media)
        return results
