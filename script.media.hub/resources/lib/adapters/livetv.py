# -*- coding: utf-8 -*-
"""Dimension 3: Legal German Free-TV & Sport Live-Streaming adapter.

Works immediately without any external IPTV Simple Client configuration:
- Curated official German public-service HLS livestreams (ARD, ZDF, ARTE, 3sat,
  Phoenix, tagesschau24, ONE, ARD-alpha, KiKA, DW, regional 3rd channels,
  Sportschau/Sportstudio specials).
- Optional enrichment from the public legal German Free-TV M3U playlist
  (kodinerds-iptv), parsed directly in Python with 30-minute caching.
"""

import hashlib
import re
from typing import Dict, List, Optional

from resources.lib.adapters.base import BaseAdapter
from resources.lib.models import CAT_LIVE, MediaItem, resolve_fallback_thumb
from resources.lib.storage import StorageManager

# Public legal German Free-TV M3U (Kodinerds IPTV clean free-to-air list)
FREE_TV_M3U_URL = "https://raw.githubusercontent.com/jnk22/kodinerds-iptv/master/iptv/kodi/kodi_tv.m3u"

# Allowed legal German Free-TV & Sport channel prefixes for M3U enrichment
_ALLOWED_M3U_CHANNELS = (
    "das erste",
    "ard",
    "zdf",
    "arte",
    "3sat",
    "phoenix",
    "tagesschau",
    "one",
    "kika",
    "ndr",
    "wdr",
    "br ",
    "swr",
    "mdr",
    "hr",
    "rbb",
    "sr ",
    "dw",
    "sportschau",
    "sportstudio",
    "welt",
    "ntv",
    "euronews",
    "deluxe music",
    "servustv",
    "orf",
    "srf",
)

# Built-in curated official German Free-TV HLS streams (instant zero-dependency playback)
CURATED_LIVE_CHANNELS: List[Dict[str, str]] = [
    {
        "id": "live_ard",
        "title": "Das Erste (ARD)",
        "source": "ARD",
        "subtitle": "Öffentlich-Rechtlich  •  HD Livestream",
        "plot": "Das Erste HD im offiziellen ARD-Livestream – Nachrichten, Filme, Serien und Live-Sport.",
        "stream_url": "https://mcdn.daserste.de/daserste/de/master.m3u8",
        "thumb": "ch_ard.png",
    },
    {
        "id": "live_zdf",
        "title": "ZDF",
        "source": "ZDF",
        "subtitle": "Öffentlich-Rechtlich  •  HD Livestream",
        "plot": "ZDF HD Livestream – heute-journal, Sportstudio, Filme, Serien und Dokumentationen.",
        "stream_url": "https://zdf-hls-15.akamaized.net/hls/live/2016498/de/high/master.m3u8",
        "thumb": "ch_zdf.png",
    },
    {
        "id": "live_arte",
        "title": "ARTE Deutsch",
        "source": "ARTE",
        "subtitle": "Kultur & Doku  •  HD Livestream",
        "plot": "ARTE HD im deutschsprachigen Livestream – preisgekrönte Dokumentationen, Arthouse-Kino und Kultur.",
        "stream_url": "https://artesimulcast.akamaized.net/hls/live/2031003/artelive_de/index.m3u8",
        "thumb": "ch_arte.png",
    },
    {
        "id": "live_3sat",
        "title": "3sat",
        "source": "3sat",
        "subtitle": "Wissen & Kultur  •  HD Livestream",
        "plot": "3sat HD – das gemeinsame Kultur- und Wissenschaftsprogramm von ZDF, ARD, ORF und SRF.",
        "stream_url": "https://zdf-hls-18.akamaized.net/hls/live/2016501/dach/high/master.m3u8",
        "thumb": "ch_3sat.png",
    },
    {
        "id": "live_zdfneo",
        "title": "ZDFneo",
        "source": "ZDFneo",
        "subtitle": "Serien & Filme  •  HD Livestream",
        "plot": "ZDFneo HD Livestream – internationale Serien, Krimis, Filme und Late-Night-Shows.",
        "stream_url": "https://zdf-hls-16.akamaized.net/hls/live/2016499/de/high/master.m3u8",
        "thumb": "ch_zdf.png",
    },
    {
        "id": "live_zdfinfo",
        "title": "ZDFinfo",
        "source": "ZDFinfo",
        "subtitle": "Dokus & Geschichte  •  HD Livestream",
        "plot": "ZDFinfo HD Livestream – rund um die Uhr Dokumentationen zu Geschichte, Wissenschaft und Zeitgeschehen.",
        "stream_url": "https://zdf-hls-17.akamaized.net/hls/live/2016500/de/high/master.m3u8",
        "thumb": "ch_doku.png",
    },
    {
        "id": "live_phoenix",
        "title": "Phoenix",
        "source": "Phoenix",
        "subtitle": "Politik & Doku  •  HD Livestream",
        "plot": "Phoenix HD – Live-Übertragungen aus Parlamenten, Pressekonferenzen, Diskussionen und Dokumentationen.",
        "stream_url": "https://zdf-hls-19.akamaized.net/hls/live/2016502/de/high/master.m3u8",
        "thumb": "ch_phoenix.png",
    },
    {
        "id": "live_tagesschau24",
        "title": "tagesschau24",
        "source": "tagesschau24",
        "subtitle": "Nachrichten  •  HD Livestream",
        "plot": "tagesschau24 HD – aktuelle Nachrichten, Eilmeldungen, Hintergründe und Livestreams der ARD.",
        "stream_url": "https://tagesschau.akamaized.net/hls/live/2020115/tagesschau/tagesschau_1/master.m3u8",
        "thumb": "ch_ard.png",
    },
    {
        "id": "live_one",
        "title": "ONE (ARD)",
        "source": "ONE",
        "subtitle": "Serien & Kino  •  HD Livestream",
        "plot": "ONE HD – Spielfilme, internationale Serien, Comedy und Festivals im Livestream.",
        "stream_url": "https://mcdn.one.ard.de/ardone/hls/master.m3u8",
        "thumb": "ch_ard.png",
    },
    {
        "id": "live_ard_alpha",
        "title": "ARD-alpha",
        "source": "ARD-alpha",
        "subtitle": "Bildung & Wissen  •  HD Livestream",
        "plot": "ARD-alpha HD – Wissenschaft, Raumfahrt, Natur, Kultur und Bildung rund um die Uhr.",
        "stream_url": "https://mcdn.br.de/br/fs/ard_alpha/hls/de/master.m3u8",
        "thumb": "ch_doku.png",
    },
    {
        "id": "live_kika",
        "title": "KiKA",
        "source": "KiKA",
        "subtitle": "Kinder & Familie  •  HD Livestream",
        "plot": "Der Kinderkanal von ARD und ZDF im werbefreien HD-Livestream.",
        "stream_url": "https://kikageohls.akamaized.net/hls/live/2022693/livetvkika_de/master.m3u8",
        "thumb": "ch_kika.png",
    },
    {
        "id": "live_dw",
        "title": "DW Deutsch",
        "source": "DW",
        "subtitle": "Internationale News  •  HD Livestream",
        "plot": "Deutsche Welle TV – globale Nachrichten, Analysen, Wirtschaft und Reportagen.",
        "stream_url": "https://dwamdstream102.akamaized.net/hls/live/2015525/dwstream102/index.m3u8",
        "thumb": "ch_ard.png",
    },
    {
        "id": "live_wdr",
        "title": "WDR Fernsehen",
        "source": "WDR",
        "subtitle": "Regional  •  HD Livestream",
        "plot": "WDR Fernsehen HD Livestream – NRW-Nachrichten, Reportagen, Quarks und Krimis.",
        "stream_url": "https://wdrfs247.akamaized.net/hls/live/681509/wdr_msl4_fs247/index.m3u8",
        "thumb": "ch_third.png",
    },
    {
        "id": "live_ndr",
        "title": "NDR Fernsehen",
        "source": "NDR",
        "subtitle": "Regional  •  HD Livestream",
        "plot": "NDR Fernsehen HD Livestream – Norddeutschland, Reportagen, Naturdokus und Talk.",
        "stream_url": "https://mcdn.ndr.de/ndr/hls/ndr_fs/ndr_hh/master.m3u8",
        "thumb": "ch_third.png",
    },
    {
        "id": "live_br",
        "title": "BR Fernsehen",
        "source": "BR",
        "subtitle": "Regional  •  HD Livestream",
        "plot": "BR Fernsehen Süd HD Livestream – Bayern, Alpen-Dokus, Kabarett und Sport.",
        "stream_url": "https://mcdn.br.de/br/fs/bfs_sued/hls/de/master.m3u8",
        "thumb": "ch_third.png",
    },
    {
        "id": "live_swr",
        "title": "SWR Fernsehen",
        "source": "SWR",
        "subtitle": "Regional  •  HD Livestream",
        "plot": "SWR Fernsehen HD Livestream – Baden-Württemberg, Rheinland-Pfalz, Dokus und Kultur.",
        "stream_url": "https://swrbwd-hls.akamaized.net/hls/live/2018672/swrbwd/master.m3u8",
        "thumb": "ch_third.png",
    },
    {
        "id": "live_mdr",
        "title": "MDR Fernsehen",
        "source": "MDR",
        "subtitle": "Regional  •  HD Livestream",
        "plot": "MDR Fernsehen HD Livestream – Mitteldeutschland, Filme, Sport und Reportagen.",
        "stream_url": "https://mdrtv2hls.akamaized.net/hls/live/2016921/mdrtv2/index.m3u8",
        "thumb": "ch_third.png",
    },
    {
        "id": "live_hr",
        "title": "HR Fernsehen",
        "source": "HR",
        "subtitle": "Regional  •  HD Livestream",
        "plot": "hr-fernsehen HD Livestream – Hessen, Reportagen, Reise-Dokus und Sport.",
        "stream_url": "https://hrhls.akamaized.net/hls/live/2024525/hrhls/index.m3u8",
        "thumb": "ch_third.png",
    },
    {
        "id": "live_rbb",
        "title": "rbb Fernsehen",
        "source": "RBB",
        "subtitle": "Regional  •  HD Livestream",
        "plot": "rbb Berlin HD Livestream – Berlin, Brandenburg, Kultur und aktuelle Reportagen.",
        "stream_url": "https://rbb-hls-berlin.akamaized.net/hls/live/2017824/rbb_berlin/index.m3u8",
        "thumb": "ch_third.png",
    },
    {
        "id": "live_sr",
        "title": "SR Fernsehen",
        "source": "SR",
        "subtitle": "Regional  •  HD Livestream",
        "plot": "SR Fernsehen HD Livestream – das öffentlich-rechtliche Landesprogramm für das Saarland.",
        "stream_url": "https://srfs.akamaized.net/hls/live/689649/srfsgeo/index.m3u8",
        "thumb": "ch_third.png",
    },
    {
        "id": "live_sportschau_event1",
        "title": "Sportschau Event-Stream 1",
        "source": "SPORTSCHAU",
        "subtitle": "ARD Live-Sport  •  Event-Kanal",
        "plot": "Offizieller ARD-Sportschau Event-Livestream (aktiv bei Live-Sportübertragungen, Wintersport, DFB-Pokal & Specials).",
        "stream_url": "https://mcdn.daserste.de/daserste/de/master.m3u8",
        "thumb": "ch_sport.png",
    },
    {
        "id": "live_sportstudio",
        "title": "ZDF Sportstudio Live",
        "source": "SPORTSTUDIO",
        "subtitle": "ZDF Live-Sport  •  Event-Kanal",
        "plot": "Offizieller ZDF Sportstudio Livestream für Live-Sportübertragungen und Specials.",
        "stream_url": "https://zdf-hls-15.akamaized.net/hls/live/2016498/de/high/master.m3u8",
        "thumb": "ch_sport.png",
    },
]

_EXTINF_ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)="([^"]*)"')


def parse_m3u_playlist(m3u_text: str) -> List[Dict[str, str]]:
    """Parse an #EXTM3U playlist into a list of {name, url, logo, group} dicts."""
    entries: List[Dict[str, str]] = []
    if not m3u_text:
        return entries

    current_meta: Optional[Dict[str, str]] = None
    for raw_line in m3u_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            attrs = dict(_EXTINF_ATTR_RE.findall(line))
            comma_idx = line.rfind(",")
            title = line[comma_idx + 1 :].strip() if comma_idx != -1 else attrs.get("tvg-name", "")
            current_meta = {
                "name": title or attrs.get("tvg-name", ""),
                "logo": attrs.get("tvg-logo", ""),
                "group": attrs.get("group-title", ""),
            }
        elif not line.startswith("#") and current_meta is not None:
            if line.startswith("http://") or line.startswith("https://"):
                current_meta["url"] = line
                entries.append(current_meta)
            current_meta = None
    return entries


class LiveTvAdapter(BaseAdapter):
    """Curated legal German Free-TV & Sport live stream adapter with M3U enrichment."""

    adapter_id = "livetv"
    display_name = "Live-TV & Sport (Free-TV)"

    def __init__(self, storage: StorageManager) -> None:
        super().__init__(storage)

    def is_available(self) -> bool:
        return True

    def _build_curated_items(self) -> List[MediaItem]:
        items: List[MediaItem] = []
        for ch in CURATED_LIVE_CHANNELS:
            items.append(
                MediaItem(
                    id=ch["id"],
                    title=ch["title"],
                    subtitle=ch["subtitle"],
                    plot=ch["plot"],
                    thumb=ch["thumb"],
                    fanart="fallback_fanart.png",
                    duration=0,
                    source=ch["source"],
                    category=CAT_LIVE,
                    is_live=True,
                    stream_url=ch["stream_url"],
                    adapter_id=self.adapter_id,
                )
            )
        return items

    def _enrich_from_m3u(self, base_items: List[MediaItem]) -> List[MediaItem]:
        """Optionally enrich logos and extra legal Free-TV channels from the Kodinerds M3U."""
        m3u_text = self._http_get_text(FREE_TV_M3U_URL, timeout=8)
        if not m3u_text:
            return base_items

        parsed = parse_m3u_playlist(m3u_text)
        if not parsed:
            return base_items

        by_name = {it.title.lower(): it for it in base_items}
        by_source = {it.source.lower(): it for it in base_items}
        extras: List[MediaItem] = []
        seen_names = set(by_name.keys())

        for entry in parsed:
            name = entry.get("name", "").strip()
            url = entry.get("url", "").strip()
            logo = entry.get("logo", "").strip()
            group = entry.get("group", "").strip()
            low_name = name.lower()

            if not name or not url:
                continue

            # Update matching curated channels with fresh verified logo if available
            matched = by_name.get(low_name) or by_source.get(low_name)
            if matched:
                if logo and logo.startswith("http") and not matched.thumb.startswith("http"):
                    matched.thumb = logo
                continue

            # Append additional legal German Free-TV / News / Sport channels (capped for clean UX)
            if len(extras) >= 12:
                continue
            if low_name in seen_names:
                continue
            if not any(low_name.startswith(prefix) for prefix in _ALLOWED_M3U_CHANNELS):
                continue

            seen_names.add(low_name)
            digest = hashlib.md5(url.encode("utf-8")).hexdigest()[:12]
            is_sport = "sport" in low_name or "sport" in group.lower()
            source_badge = "SPORT" if is_sport else "LIVE"

            extras.append(
                MediaItem(
                    id="m3u_{}".format(digest),
                    title=name,
                    subtitle="{}  •  Free-TV Livestream".format(group or "Free-TV"),
                    plot="{} im kostenlosen Free-TV Livestream.".format(name),
                    thumb=logo if logo.startswith("http") else resolve_fallback_thumb(source_badge, CAT_LIVE, True),
                    fanart="fallback_fanart.png",
                    duration=0,
                    source=source_badge,
                    category=CAT_LIVE,
                    is_live=True,
                    stream_url=url,
                    adapter_id=self.adapter_id,
                )
            )

        return base_items + extras

    def get_live_channels(self) -> List[MediaItem]:
        def _load() -> List[MediaItem]:
            base = self._build_curated_items()
            return self._enrich_from_m3u(base)

        return self._cached_items("livetv_channels", _load)

    def search(self, query: str, limit: int = 15) -> List[MediaItem]:
        clean = (query or "").strip().lower()
        if not clean:
            return []
        matches = [
            ch
            for ch in self.get_live_channels()
            if clean in ch.title.lower() or clean in ch.source.lower() or clean in ch.plot.lower()
        ]
        return matches[:limit]
