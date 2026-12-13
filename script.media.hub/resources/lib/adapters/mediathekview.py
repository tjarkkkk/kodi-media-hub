# -*- coding: utf-8 -*-
"""Dimension 1: Public-service German/DACH TV adapter via MediathekViewWeb API.

Covers 20+ channels completely standalone without third-party add-ons:
ZDF, ZDFneo, ZDFinfo, Das Erste (ARD), ONE, tagesschau24, ARD-alpha, ARTE,
3sat, Phoenix, funk, KiKA, DW, NDR, WDR, BR, SWR, MDR, HR, RBB, SR, ORF, SRF.
"""

import hashlib
import json
import re
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

from resources.lib.adapters.base import BaseAdapter, log_adapter
from resources.lib.models import (
    CAT_DOKU,
    CAT_HIGHLIGHT,
    CAT_MOVIE,
    CAT_SERIES,
    MediaItem,
    resolve_fallback_thumb,
)
from resources.lib.storage import StorageManager

MVW_API_URL = "https://mediathekviewweb.de/api/query"

# Canonical channel display names for 20+ public broadcasters
SUPPORTED_CHANNELS = {
    "ARD": "ARD",
    "DAS ERSTE": "Das Erste",
    "ONE": "ONE",
    "TAGESSCHAU24": "tagesschau24",
    "ARD-ALPHA": "ARD-alpha",
    "ZDF": "ZDF",
    "ZDFNEO": "ZDFneo",
    "ZDFINFO": "ZDFinfo",
    "ZDF-TIVI": "ZDFtivi",
    "ARTE.DE": "ARTE",
    "ARTE": "ARTE",
    "3SAT": "3sat",
    "PHOENIX": "Phoenix",
    "FUNK.NET": "funk",
    "FUNK": "funk",
    "KIKA": "KiKA",
    "DW": "DW",
    "NDR": "NDR",
    "WDR": "WDR",
    "BR": "BR",
    "SWR": "SWR",
    "MDR": "MDR",
    "HR": "HR",
    "RBB": "RBB",
    "SR": "SR",
    "ORF": "ORF",
    "SRF": "SRF",
}

# Regex patterns to detect season and episode numbers in German Mediathek titles
_RE_SXXEXX = re.compile(r"\bS(?:taffel)?\s*0*(\d{1,2})\s*[/\-:,]?\s*E(?:p(?:isode)?)?\s*0*(\d{1,3})\b", re.IGNORECASE)
_RE_STAFFEL_FOLGE = re.compile(
    r"\bStaffel\s*0*(\d{1,2})[\s,\-:/|]*(?:Folge|Episode|Teil)\s*0*(\d{1,3})\b", re.IGNORECASE
)
_RE_FOLGE = re.compile(r"\b(?:Folge|Episode|Teil|Ep\.)\s*0*(\d{1,3})\b", re.IGNORECASE)
_RE_STAFFEL = re.compile(r"\bStaffel\s*0*(\d{1,2})\b", re.IGNORECASE)
_RE_PAREN_FRAC = re.compile(r"\(\s*0*(\d{1,3})\s*/\s*\d{1,3}\s*\)")
_RE_PAREN_NUM = re.compile(r"\(\s*0*(\d{1,3})\s*\)$")

# Filter out non-playable sign-language/audio-description/OV duplicates if main version exists
_SKIP_TITLE_MARKERS = (
    "gebärdensprache",
    "audiodeskription",
    "hörfassung",
    "klare sprache",
    "(originalversion)",
    "(ov)",
)

_DOKU_KEYWORDS = (
    "doku",
    "dokumentation",
    "reportage",
    "terra x",
    "quarks",
    "nano",
    "scobel",
    "story",
    "wissen",
    "natur",
    "expedition",
    "geschichte",
    "planet",
    "weltspiegel",
    "auslandsjournal",
    "arte re:",
    "37 grad",
    "zdfzeit",
    "die story",
)

_MOVIE_KEYWORDS = (
    "spielfilm",
    "fernsehfilm",
    "kinofilm",
    "komödie",
    "thriller",
    "krimi",
    "tatort",
    "polizeiruf",
    "drama",
    "film im ersten",
    "herzkino",
)


def parse_season_episode(title: str, topic: str = "") -> Tuple[int, int]:
    """Extract (season, episode) numbers from German broadcast titles."""
    combined = "{} {}".format(topic or "", title or "")

    m = _RE_SXXEXX.search(combined)
    if m:
        return int(m.group(1)), int(m.group(2))

    m = _RE_STAFFEL_FOLGE.search(combined)
    if m:
        return int(m.group(1)), int(m.group(2))

    season = 0
    episode = 0
    ms = _RE_STAFFEL.search(combined)
    if ms:
        season = int(ms.group(1))

    me = _RE_FOLGE.search(title or "")
    if me:
        episode = int(me.group(1))
    else:
        mf = _RE_PAREN_FRAC.search(title or "")
        if mf:
            episode = int(mf.group(1))
        else:
            mn = _RE_PAREN_NUM.search((title or "").strip())
            if mn:
                episode = int(mn.group(1))

    return season, episode


def normalize_channel(raw_channel: str) -> str:
    """Normalize MediathekViewWeb channel name for clean UI badges."""
    key = (raw_channel or "").strip().upper()
    if key in SUPPORTED_CHANNELS:
        return SUPPORTED_CHANNELS[key]
    return (raw_channel or "ÖRR").strip()


def _make_series_id(channel: str, topic: str) -> str:
    norm = re.sub(r"[^a-z0-9]+", "_", "{}_{}".format(channel.lower(), topic.lower())).strip("_")
    digest = hashlib.md5(norm.encode("utf-8")).hexdigest()[:12]
    return "mvw_series_{}".format(digest)


def _is_accessible_variant(title: str) -> bool:
    low = (title or "").lower()
    return any(marker in low for marker in _SKIP_TITLE_MARKERS)


class MediathekViewAdapter(BaseAdapter):
    """Standalone adapter talking directly to https://mediathekviewweb.de/api/query."""

    adapter_id = "mediathekview"
    display_name = "Öffentlich-Rechtliche (MediathekViewWeb)"

    def __init__(self, storage: StorageManager) -> None:
        super().__init__(storage)

    def is_available(self) -> bool:
        return True

    # ------------------------------------------------------------------
    # Low-level MediathekViewWeb POST-JSON Query
    # ------------------------------------------------------------------

    def _query_api(
        self,
        queries: Optional[List[Dict[str, Any]]] = None,
        size: int = 80,
        offset: int = 0,
        duration_min: int = 600,
        duration_max: Optional[int] = None,
        sort_by: str = "timestamp",
        sort_order: str = "desc",
    ) -> List[Dict[str, Any]]:
        payload: Dict[str, Any] = {
            "queries": queries or [],
            "sortBy": sort_by,
            "sortOrder": sort_order,
            "future": False,
            "offset": offset,
            "size": size,
            "duration_min": duration_min,
        }
        if duration_max is not None:
            payload["duration_max"] = duration_max

        try:
            # MediathekViewWeb accepts JSON body with text/plain or application/json
            resp = self.session.post(
                MVW_API_URL,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "text/plain;charset=UTF-8"},
                timeout=(5, 14),
            )
            resp.raise_for_status()
            body = resp.json()
            if body.get("err"):
                log_adapter(self.display_name, "API returned error: {}".format(body.get("err")), "WARNING")
                return []
            results = (body.get("result") or {}).get("results") or []
            return results if isinstance(results, list) else []
        except Exception as exc:
            log_adapter(self.display_name, "Query failed: {}".format(exc), "WARNING")
            return []

    def _raw_to_item(self, raw: Dict[str, Any], default_category: str = CAT_HIGHLIGHT) -> Optional[MediaItem]:
        """Convert a raw MediathekViewWeb record into a normalized MediaItem."""
        stream_url = raw.get("url_video_hd") or raw.get("url_video") or raw.get("url_video_low") or ""
        if not stream_url:
            return None

        raw_channel = str(raw.get("channel") or "")
        channel = normalize_channel(raw_channel)
        topic = str(raw.get("topic") or "").strip()
        title = str(raw.get("title") or "").strip()
        description = str(raw.get("description") or "").strip()
        duration = int(raw.get("duration") or 0)
        timestamp = int(raw.get("timestamp") or 0)

        if not title:
            title = topic or "Sendung"
        if _is_accessible_variant(title):
            return None

        season, episode = parse_season_episode(title, topic)
        category = self._infer_category(title, topic, description, duration, season, episode, default_category)
        series_id = _make_series_id(channel, topic) if topic else ""

        item_hash = hashlib.md5("{}|{}|{}".format(raw_channel, title, stream_url).encode("utf-8")).hexdigest()[:16]
        item_id = "mvw_{}".format(item_hash)

        display_title = title
        subtitle = topic if topic and topic.lower() != title.lower() else channel
        thumb = resolve_fallback_thumb(channel, category, is_live=False)

        return MediaItem(
            id=item_id,
            title=display_title,
            subtitle=subtitle,
            plot=description or "{} — {}".format(channel, topic or title),
            thumb=thumb,
            fanart="fallback_fanart.png",
            duration=duration,
            source=channel,
            category=category,
            is_live=False,
            stream_url=stream_url,
            series_id=series_id,
            season=season,
            episode=episode,
            timestamp=timestamp,
            adapter_id=self.adapter_id,
            extra={
                "topic": topic,
                "raw_channel": raw_channel,
                "url_website": raw.get("url_website") or "",
                "url_subtitle": raw.get("url_subtitle") or "",
            },
        )

    @staticmethod
    def _infer_category(
        title: str,
        topic: str,
        description: str,
        duration: int,
        season: int,
        episode: int,
        default_category: str,
    ) -> str:
        blob = "{} {} {}".format(topic, title, description[:160]).lower()
        if any(kw in blob for kw in _DOKU_KEYWORDS):
            return CAT_DOKU
        if season > 0 or episode > 0:
            return CAT_SERIES
        if duration >= 4500 or any(kw in blob for kw in _MOVIE_KEYWORDS):
            return CAT_MOVIE
        return default_category

    # ------------------------------------------------------------------
    # Series & Show Grouping Engine
    # ------------------------------------------------------------------

    def _group_into_series(self, items: List[MediaItem], min_episodes: int = 2) -> List[MediaItem]:
        """Bundle loose episodes sharing (channel, topic) into grouped series containers."""
        buckets: "OrderedDict[str, List[MediaItem]]" = OrderedDict()
        for it in items:
            topic = (it.extra.get("topic") or "").strip()
            if not topic:
                continue
            key = "{}::{}".format(it.source.lower(), topic.lower())
            buckets.setdefault(key, []).append(it)

        grouped: List[MediaItem] = []
        for _key, eps in buckets.items():
            # Deduplicate identical titles within the same topic
            unique_eps: List[MediaItem] = []
            seen_titles = set()
            for ep in eps:
                norm_title = ep.title.lower().strip()
                if norm_title not in seen_titles:
                    seen_titles.add(norm_title)
                    unique_eps.append(ep)

            has_ep_markers = any(ep.season > 0 or ep.episode > 0 for ep in unique_eps)
            if len(unique_eps) < min_episodes and not has_ep_markers:
                continue

            # Sort episodes logically: by season/episode when parsed, otherwise newest first
            if has_ep_markers:
                unique_eps.sort(key=lambda e: (e.season or 99, e.episode or 999, -e.timestamp))
            else:
                unique_eps.sort(key=lambda e: e.timestamp, reverse=True)

            lead = unique_eps[0]
            topic = (lead.extra.get("topic") or lead.title).strip()
            seasons = sorted({ep.season for ep in unique_eps if ep.season > 0})
            if seasons:
                sub = "{}  •  {} {}  •  {} Folgen".format(
                    lead.source,
                    len(seasons),
                    "Staffel" if len(seasons) == 1 else "Staffeln",
                    len(unique_eps),
                )
            else:
                sub = "{}  •  {} Folgen verfügbar".format(lead.source, len(unique_eps))

            series_id = _make_series_id(lead.source, topic)
            container = MediaItem(
                id=series_id,
                title=topic,
                subtitle=sub,
                plot=lead.plot or "Reihe / Serie aus der {} Mediathek mit {} Folgen.".format(lead.source, len(unique_eps)),
                thumb=resolve_fallback_thumb(lead.source, CAT_SERIES, is_live=False),
                fanart=lead.fanart,
                duration=lead.duration,
                source=lead.source,
                category=CAT_SERIES,
                is_live=False,
                stream_url=lead.stream_url,
                series_id=series_id,
                season=seasons[0] if seasons else 0,
                episode=len(unique_eps),
                timestamp=max(ep.timestamp for ep in unique_eps),
                adapter_id=self.adapter_id,
                is_series=True,
                episodes=unique_eps,
                extra={
                    "topic": topic,
                    "raw_channel": lead.extra.get("raw_channel") or lead.source,
                },
            )
            grouped.append(container)

        grouped.sort(key=lambda s: (len(s.episodes), s.timestamp), reverse=True)
        return grouped

    # ------------------------------------------------------------------
    # Public Adapter Endpoints (Cached for 30 Minutes)
    # ------------------------------------------------------------------

    def get_highlights(self, limit: int = 30) -> List[MediaItem]:
        def _load() -> List[MediaItem]:
            raw = self._query_api(queries=[], size=120, duration_min=1200)
            items: List[MediaItem] = []
            seen_topics: Dict[str, int] = {}
            for rec in raw:
                item = self._raw_to_item(rec, default_category=CAT_HIGHLIGHT)
                if not item:
                    continue
                # Avoid flooding highlights with 10 episodes of the same show
                topic_key = "{}::{}".format(item.source, (item.extra.get("topic") or item.title).lower())
                if seen_topics.get(topic_key, 0) >= 1:
                    continue
                seen_topics[topic_key] = seen_topics.get(topic_key, 0) + 1
                items.append(item)
                if len(items) >= limit:
                    break
            return items

        return self._cached_items("mvw_highlights_{}".format(limit), _load)

    def get_series(self, limit: int = 30) -> List[MediaItem]:
        def _load() -> List[MediaItem]:
            raw_main = self._query_api(
                queries=[{"fields": ["title", "topic"], "query": "Folge"}],
                size=160,
                duration_min=900,
                duration_max=5400,
            )
            raw_staffel = self._query_api(
                queries=[{"fields": ["title", "topic"], "query": "Staffel"}],
                size=140,
                duration_min=900,
                duration_max=5400,
            )
            combined_items: List[MediaItem] = []
            seen_ids = set()
            for rec in raw_main + raw_staffel:
                it = self._raw_to_item(rec, default_category=CAT_SERIES)
                if it and it.id not in seen_ids:
                    seen_ids.add(it.id)
                    combined_items.append(it)
            grouped = self._group_into_series(combined_items, min_episodes=2)
            return grouped[:limit]

        return self._cached_items("mvw_series_{}".format(limit), _load)

    def get_documentaries(self, limit: int = 30) -> List[MediaItem]:
        def _load() -> List[MediaItem]:
            raw_doku = self._query_api(
                queries=[{"fields": ["title", "topic", "description"], "query": "Doku"}],
                size=90,
                duration_min=1200,
            )
            raw_rep = self._query_api(
                queries=[{"fields": ["title", "topic", "description"], "query": "Reportage"}],
                size=60,
                duration_min=1200,
            )
            items: List[MediaItem] = []
            seen_ids = set()
            seen_topics = set()
            for rec in raw_doku + raw_rep:
                it = self._raw_to_item(rec, default_category=CAT_DOKU)
                if not it or it.id in seen_ids:
                    continue
                topic_key = "{}::{}".format(it.source, (it.extra.get("topic") or it.title).lower())
                if topic_key in seen_topics:
                    continue
                seen_ids.add(it.id)
                seen_topics.add(topic_key)
                it.category = CAT_DOKU
                items.append(it)
                if len(items) >= limit:
                    break
            return items

        return self._cached_items("mvw_dokus_{}".format(limit), _load)

    def get_movies(self, limit: int = 30) -> List[MediaItem]:
        def _load() -> List[MediaItem]:
            raw_film = self._query_api(
                queries=[{"fields": ["title", "topic", "description"], "query": "Spielfilm"}],
                size=80,
                duration_min=4200,
            )
            raw_krimi = self._query_api(
                queries=[{"fields": ["title", "topic", "description"], "query": "Tatort"}],
                size=50,
                duration_min=4500,
            )
            items: List[MediaItem] = []
            seen_ids = set()
            for rec in raw_film + raw_krimi:
                it = self._raw_to_item(rec, default_category=CAT_MOVIE)
                if not it or it.id in seen_ids:
                    continue
                seen_ids.add(it.id)
                it.category = CAT_MOVIE
                items.append(it)
                if len(items) >= limit:
                    break
            return items

        return self._cached_items("mvw_movies_{}".format(limit), _load)

    def search(self, query: str, limit: int = 40) -> List[MediaItem]:
        clean = (query or "").strip()
        if not clean:
            return []

        def _load() -> List[MediaItem]:
            raw = self._query_api(
                queries=[{"fields": ["title", "topic", "description"], "query": clean}],
                size=min(limit * 2, 100),
                duration_min=300,
            )
            items: List[MediaItem] = []
            seen = set()
            for rec in raw:
                it = self._raw_to_item(rec, default_category=CAT_HIGHLIGHT)
                if it and it.id not in seen:
                    seen.add(it.id)
                    items.append(it)
                    if len(items) >= limit:
                        break
            return items

        return self._cached_items("mvw_search_{}_{}".format(clean.lower(), limit), _load, ttl=900)

    def get_episodes(self, series_item: MediaItem) -> List[MediaItem]:
        """Fetch full episode list for a series from MediathekViewWeb by topic + channel."""
        if not series_item:
            return []

        topic = (series_item.extra.get("topic") or series_item.title or "").strip()
        raw_channel = (series_item.extra.get("raw_channel") or "").strip()
        if not topic:
            return list(series_item.episodes)

        def _load() -> List[MediaItem]:
            queries = [{"fields": ["topic"], "query": topic}]
            if raw_channel:
                queries.append({"fields": ["channel"], "query": raw_channel})
            raw = self._query_api(queries=queries, size=100, duration_min=300)
            eps: List[MediaItem] = []
            seen_titles = set()
            for rec in raw:
                if str(rec.get("topic") or "").strip().lower() != topic.lower():
                    continue
                it = self._raw_to_item(rec, default_category=CAT_SERIES)
                if not it:
                    continue
                t_key = it.title.lower().strip()
                if t_key in seen_titles:
                    continue
                seen_titles.add(t_key)
                it.series_id = series_item.series_id
                eps.append(it)

            if not eps and series_item.episodes:
                return list(series_item.episodes)

            has_ep_markers = any(ep.season > 0 or ep.episode > 0 for ep in eps)
            if has_ep_markers:
                eps.sort(key=lambda e: (e.season or 99, e.episode or 999, -e.timestamp))
            else:
                eps.sort(key=lambda e: e.timestamp, reverse=True)
            return eps

        cache_key = "mvw_episodes_{}".format(series_item.series_id or topic.lower())
        loaded = self._cached_items(cache_key, _load)
        return loaded if loaded else list(series_item.episodes)
