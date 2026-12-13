# -*- coding: utf-8 -*-
"""Dimension 2: Free Private & FAST-Channel adapter.

1. Graceful JSON-RPC bridge (`xbmc.executeJSONRPC` -> `Files.GetDirectory`) for
   optionally installed Kodi add-ons:
   - plugin.video.joyn
   - plugin.video.rtlplus
   - plugin.video.plutotv
   - plugin.video.rakutentv
   - plugin.video.netzkino
   Missing or disabled add-ons NEVER raise exceptions or error logs.

2. Direct legal API fallbacks for immediate zero-config content:
   - Netzkino public API (free legal German movies with thumbnails & MP4/HLS streams)
   - Pluto TV Germany public channel guide API (free legal FAST live streams)
"""

import hashlib
import json
import re
import uuid
from typing import Any, Dict, List, Optional

try:
    import xbmc
except ImportError:
    xbmc = None

from resources.lib.adapters.base import BaseAdapter, log_adapter
from resources.lib.models import (
    CAT_DOKU,
    CAT_HIGHLIGHT,
    CAT_LIVE,
    CAT_MOVIE,
    CAT_SERIES,
    MediaItem,
    resolve_fallback_thumb,
)
from resources.lib.storage import StorageManager

OPTIONAL_PLUGINS: List[Dict[str, str]] = [
    {
        "addon_id": "plugin.video.joyn",
        "name": "Joyn",
        "root_url": "plugin://plugin.video.joyn/",
        "default_cat": CAT_HIGHLIGHT,
    },
    {
        "addon_id": "plugin.video.rtlplus",
        "name": "RTL+",
        "root_url": "plugin://plugin.video.rtlplus/",
        "default_cat": CAT_SERIES,
    },
    {
        "addon_id": "plugin.video.plutotv",
        "name": "Pluto TV",
        "root_url": "plugin://plugin.video.plutotv/",
        "default_cat": CAT_LIVE,
    },
    {
        "addon_id": "plugin.video.rakutentv",
        "name": "Rakuten TV",
        "root_url": "plugin://plugin.video.rakutentv/",
        "default_cat": CAT_MOVIE,
    },
    {
        "addon_id": "plugin.video.netzkino",
        "name": "Netzkino",
        "root_url": "plugin://plugin.video.netzkino/",
        "default_cat": CAT_MOVIE,
    },
]

NETZKINO_HIGHLIGHTS_URL = "https://api.netzkino.de.simplecache.net/capi-2.0a/categories/8.json"
NETZKINO_SEARCH_URL = "https://api.netzkino.de.simplecache.net/capi-2.0a/search"
NETZKINO_PMD_TEMPLATE = "https://pmd.netzkino-and.netzkino.de/{}.mp4"
PLUTO_DE_CHANNELS_URL = "https://api.pluto.tv/v2/channels.json"

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    return _HTML_TAG_RE.sub("", text or "").strip()


class JsonRpcFastAdapter(BaseAdapter):
    """Bridges optional third-party Kodi plugins and provides direct free FAST/Movie APIs."""

    adapter_id = "jsonrpc_fast"
    display_name = "Private & FAST-Channels"

    def __init__(self, storage: StorageManager) -> None:
        super().__init__(storage)
        self._installed_cache: Optional[Dict[str, bool]] = None

    def is_available(self) -> bool:
        return True

    # ------------------------------------------------------------------
    # Safe JSON-RPC Helpers (never crash, never emit ERROR logs)
    # ------------------------------------------------------------------

    @staticmethod
    def _rpc(method: str, params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if xbmc is None:
            return None
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            "params": params,
        }
        try:
            raw = xbmc.executeJSONRPC(json.dumps(payload))
            if not raw:
                return None
            parsed = json.loads(raw)
            if "error" in parsed:
                # Expected when optional add-ons are not installed; log only at DEBUG level
                return None
            return parsed.get("result")
        except Exception:
            return None

    def _check_addon_installed(self, addon_id: str) -> bool:
        """Silently check whether an optional add-on is installed and enabled."""
        if xbmc is None:
            return False
        if not xbmc.getCondVisibility("System.HasAddon({})".format(addon_id)):
            return False
        res = self._rpc(
            "Addons.GetAddonDetails",
            {"addonid": addon_id, "properties": ["enabled"]},
        )
        if not isinstance(res, dict):
            return False
        details = res.get("addon") or {}
        return bool(details.get("enabled", False))

    def get_optional_addon_status(self, refresh: bool = False) -> List[Dict[str, Any]]:
        """Return installation status for all optional Dimension-2 add-ons."""
        if self._installed_cache is None or refresh:
            self._installed_cache = {
                spec["addon_id"]: self._check_addon_installed(spec["addon_id"])
                for spec in OPTIONAL_PLUGINS
            }
        statuses: List[Dict[str, Any]] = []
        for spec in OPTIONAL_PLUGINS:
            aid = spec["addon_id"]
            statuses.append(
                {
                    "addon_id": aid,
                    "name": spec["name"],
                    "installed": bool(self._installed_cache.get(aid, False)),
                    "has_direct_fallback": aid in ("plugin.video.netzkino", "plugin.video.plutotv"),
                }
            )
        return statuses

    def _get_directory(self, directory_url: str) -> List[Dict[str, Any]]:
        """Call Files.GetDirectory on an installed plugin path safely."""
        res = self._rpc(
            "Files.GetDirectory",
            {
                "directory": directory_url,
                "media": "video",
                "properties": [
                    "title",
                    "plot",
                    "thumbnail",
                    "fanart",
                    "duration",
                    "season",
                    "episode",
                    "showtitle",
                ],
            },
        )
        if not isinstance(res, dict):
            return []
        files = res.get("files") or []
        return files if isinstance(files, list) else []

    def _browse_plugin_items(
        self,
        plugin_spec: Dict[str, str],
        max_items: int = 12,
        max_depth: int = 2,
    ) -> List[MediaItem]:
        """Collect playable video items from an installed optional plugin without hanging."""
        addon_id = plugin_spec["addon_id"]
        if not self._check_addon_installed(addon_id):
            return []

        source_name = plugin_spec["name"]
        default_cat = plugin_spec["default_cat"]
        collected: List[MediaItem] = []
        visited = set()

        def _walk(url: str, depth: int) -> None:
            if depth > max_depth or len(collected) >= max_items or url in visited:
                return
            visited.add(url)
            entries = self._get_directory(url)
            sub_dirs: List[str] = []

            for entry in entries:
                if len(collected) >= max_items:
                    break
                file_path = str(entry.get("file") or "")
                filetype = str(entry.get("filetype") or "file")
                title = str(entry.get("title") or entry.get("label") or "").strip()
                if not file_path or not title:
                    continue

                if filetype == "directory":
                    if depth < max_depth and len(sub_dirs) < 3:
                        sub_dirs.append(file_path)
                    continue

                item_hash = hashlib.md5("{}|{}".format(addon_id, file_path).encode("utf-8")).hexdigest()[:16]
                thumb = str(entry.get("thumbnail") or "")
                fanart = str(entry.get("fanart") or "")
                duration = int(entry.get("duration") or 0)
                season = max(0, int(entry.get("season") or 0))
                episode = max(0, int(entry.get("episode") or 0))
                is_live = default_cat == CAT_LIVE and duration == 0

                collected.append(
                    MediaItem(
                        id="rpc_{}_{}".format(addon_id.split(".")[-1], item_hash),
                        title=title,
                        subtitle=str(entry.get("showtitle") or source_name),
                        plot=str(entry.get("plot") or "{} via Kodi Add-on".format(source_name)),
                        thumb=thumb or resolve_fallback_thumb(source_name, default_cat, is_live),
                        fanart=fanart or (thumb if thumb.startswith("http") else "fallback_fanart.png"),
                        duration=duration,
                        source=source_name,
                        category=default_cat,
                        is_live=is_live,
                        stream_url=file_path,
                        season=season,
                        episode=episode,
                        adapter_id=self.adapter_id,
                    )
                )

            for sub_url in sub_dirs:
                if len(collected) >= max_items:
                    break
                _walk(sub_url, depth + 1)

        _walk(plugin_spec["root_url"], 0)
        return collected

    # ------------------------------------------------------------------
    # Direct API Fallback 1: Netzkino Free Legal Movies
    # ------------------------------------------------------------------

    def _fetch_netzkino_movies(self, limit: int = 20) -> List[MediaItem]:
        data = self._http_get_json(
            NETZKINO_HIGHLIGHTS_URL,
            params={"d": "www", "l": "de-DE"},
            timeout=10,
        )
        if not isinstance(data, dict):
            return []
        return self._parse_netzkino_posts(data.get("posts") or [], limit=limit)

    def _search_netzkino(self, query: str, limit: int = 15) -> List[MediaItem]:
        data = self._http_get_json(
            NETZKINO_SEARCH_URL,
            params={"q": query, "d": "www", "l": "de-DE"},
            timeout=10,
        )
        if not isinstance(data, dict):
            return []
        return self._parse_netzkino_posts(data.get("posts") or [], limit=limit)

    def _parse_netzkino_posts(self, posts: List[Any], limit: int = 20) -> List[MediaItem]:
        items: List[MediaItem] = []
        for post in posts:
            if not isinstance(post, dict):
                continue
            custom = post.get("custom_fields") or {}
            streaming_list = custom.get("Streaming") or []
            if not streaming_list:
                continue
            stream_slug = str(streaming_list[0]).strip()
            if not stream_slug:
                continue

            stream_url = stream_slug if stream_slug.startswith("http") else NETZKINO_PMD_TEMPLATE.format(stream_slug)
            title = _strip_html(str(post.get("title") or post.get("title_plain") or ""))
            if not title:
                continue

            plot = _strip_html(str(post.get("content") or post.get("excerpt") or ""))
            thumb = ""
            fanart = ""
            # Prefer landscape artwork for 16:9 UI cards
            for key in ("featured_img_seven", "featured_img_all", "featured_img_slider", "thumbnail"):
                val = custom.get(key)
                if isinstance(val, list) and val and str(val[0]).startswith("http"):
                    thumb = str(val[0])
                    break
            if not thumb and isinstance(post.get("thumbnail"), str) and post["thumbnail"].startswith("http"):
                thumb = post["thumbnail"]
            fanart = thumb or "fallback_fanart.png"

            duration = 0
            dur_raw = custom.get("Duration") or []
            if isinstance(dur_raw, list) and dur_raw:
                try:
                    duration = int(dur_raw[0]) * 60
                except (ValueError, TypeError):
                    duration = 0

            year = ""
            year_raw = custom.get("Jahr") or []
            if isinstance(year_raw, list) and year_raw:
                year = str(year_raw[0])

            items.append(
                MediaItem(
                    id="netzkino_{}".format(post.get("id") or hashlib.md5(title.encode("utf-8")).hexdigest()[:12]),
                    title=title,
                    subtitle="Netzkino Free-Cinema{}".format("  •  {}".format(year) if year else ""),
                    plot=plot or "Kostenloser Spielfilm auf Netzkino.",
                    thumb=thumb or resolve_fallback_thumb("Netzkino", CAT_MOVIE),
                    fanart=fanart,
                    duration=duration,
                    source="NETZKINO",
                    category=CAT_MOVIE,
                    is_live=False,
                    stream_url=stream_url,
                    adapter_id=self.adapter_id,
                )
            )
            if len(items) >= limit:
                break
        return items

    # ------------------------------------------------------------------
    # Direct API Fallback 2: Pluto TV Free Legal FAST Live Channels
    # ------------------------------------------------------------------

    def _fetch_pluto_fast_channels(self, limit: int = 16) -> List[MediaItem]:
        data = self._http_get_json(PLUTO_DE_CHANNELS_URL, timeout=10)
        if not isinstance(data, list):
            return []

        items: List[MediaItem] = []
        for ch in data:
            if not isinstance(ch, dict):
                continue
            if not ch.get("isStitched"):
                continue
            channel_id = str(ch.get("_id") or "").strip()
            name = str(ch.get("name") or "").strip()
            if not channel_id or not name:
                continue

            # Build valid Pluto TV HLS stitcher URL with required deviceId UUID (HTTP 200 verified)
            hls_url = (
                "https://service-stitcher.clusters.pluto.tv/v1/stitch/embed/hls/channel/"
                "{cid}/master.m3u8?advertisingId=channel&appName=rokuchannel&appVersion=1.0"
                "&bmodel=bm1&channel_id={cid}&content=channel&content_rating=ROKU_ADS_CONTENT_RATING"
                "&content_type=livefeed&coppa=false&deviceDNT=1&deviceId={dev_id}&deviceMake=roku"
                "&deviceModel=web&deviceType=roku-web&deviceVersion=1.0&embedPartner=roku-channel"
                "&genre=ROKU_ADS_CONTENT_GENRE&is_lat=1&platform=web&rdid=channel"
                "&serverSideAds=false&studio_id=viacom&tags=ROKU_CONTENT_TAGS"
            ).format(cid=channel_id, dev_id=uuid.uuid4())

            # Use only 16:9 widescreen featuredImage; avoid narrow logos that crop poorly in cards
            thumb = ""
            feat = ch.get("featuredImage")
            if isinstance(feat, dict) and feat.get("path"):
                thumb = str(feat["path"])

            category_label = str(ch.get("category") or "FAST-TV")
            summary = str(ch.get("summary") or "Kostenloser FAST-Livestream über Pluto TV.")

            items.append(
                MediaItem(
                    id="pluto_{}".format(channel_id),
                    title=name,
                    subtitle="Pluto TV  •  {}".format(category_label),
                    plot=summary,
                    thumb=thumb or resolve_fallback_thumb("Pluto TV", CAT_LIVE, is_live=True),
                    fanart=thumb or "fallback_fanart.png",
                    duration=0,
                    source="PLUTO TV",
                    category=CAT_LIVE,
                    is_live=True,
                    stream_url=hls_url,
                    adapter_id=self.adapter_id,
                )
            )
            if len(items) >= limit:
                break

        return items

    # ------------------------------------------------------------------
    # Public Adapter Endpoints (Cached for 30 Minutes)
    # ------------------------------------------------------------------

    def get_live_channels(self) -> List[MediaItem]:
        def _load() -> List[MediaItem]:
            items: List[MediaItem] = []
            # If plugin.video.plutotv is installed, query it via JSON-RPC; else use direct API
            pluto_spec = next(s for s in OPTIONAL_PLUGINS if s["addon_id"] == "plugin.video.plutotv")
            if self._check_addon_installed("plugin.video.plutotv"):
                rpc_items = self._browse_plugin_items(pluto_spec, max_items=12)
                if rpc_items:
                    items.extend(rpc_items)
                else:
                    items.extend(self._fetch_pluto_fast_channels(limit=12))
            else:
                items.extend(self._fetch_pluto_fast_channels(limit=12))
            return items

        return self._cached_items("fast_live_channels", _load)

    def get_movies(self, limit: int = 25) -> List[MediaItem]:
        def _load() -> List[MediaItem]:
            items: List[MediaItem] = []
            # Direct Netzkino free movies API fallback
            items.extend(self._fetch_netzkino_movies(limit=min(20, limit)))
            # Optional Rakuten TV / Netzkino Kodi plugin items via JSON-RPC
            for spec in OPTIONAL_PLUGINS:
                if spec["addon_id"] in ("plugin.video.rakutentv", "plugin.video.netzkino"):
                    items.extend(self._browse_plugin_items(spec, max_items=10))
            return items[:limit]

        return self._cached_items("fast_movies_{}".format(limit), _load)

    def get_highlights(self, limit: int = 20) -> List[MediaItem]:
        def _load() -> List[MediaItem]:
            items: List[MediaItem] = []
            for spec in OPTIONAL_PLUGINS:
                if spec["addon_id"] in ("plugin.video.joyn", "plugin.video.rtlplus", "plugin.video.rakutentv"):
                    items.extend(self._browse_plugin_items(spec, max_items=8))
            # Add top free Netzkino highlights so Dimension 2 contributes even without 3rd-party plugins
            if len(items) < limit:
                items.extend(self._fetch_netzkino_movies(limit=max(6, limit - len(items))))
            return items[:limit]

        return self._cached_items("fast_highlights_{}".format(limit), _load)

    def get_series(self, limit: int = 15) -> List[MediaItem]:
        def _load() -> List[MediaItem]:
            items: List[MediaItem] = []
            for spec in OPTIONAL_PLUGINS:
                if spec["addon_id"] in ("plugin.video.joyn", "plugin.video.rtlplus"):
                    items.extend(self._browse_plugin_items(spec, max_items=8))
            return items[:limit]

        return self._cached_items("fast_series_{}".format(limit), _load)

    def get_documentaries(self, limit: int = 10) -> List[MediaItem]:
        return []

    def search(self, query: str, limit: int = 20) -> List[MediaItem]:
        clean = (query or "").strip()
        if not clean:
            return []

        def _load() -> List[MediaItem]:
            results: List[MediaItem] = []
            # Direct Netzkino search
            results.extend(self._search_netzkino(clean, limit=min(12, limit)))
            # Filter Pluto FAST channels by title/summary
            low = clean.lower()
            for ch in self.get_live_channels():
                if low in ch.title.lower() or low in ch.plot.lower():
                    results.append(ch)
            # Filter already-discovered optional plugin highlights by title/plot
            for hl in self.get_highlights(limit=20):
                if hl.adapter_id == self.adapter_id and hl.source != "NETZKINO":
                    if low in hl.title.lower() or low in hl.plot.lower():
                        results.append(hl)
            return results[:limit]

        return self._cached_items("fast_search_{}_{}".format(clean.lower(), limit), _load, ttl=900)
