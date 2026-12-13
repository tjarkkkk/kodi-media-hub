# -*- coding: utf-8 -*-
"""WindowXML controllers for Media Hub main interface and series/episode overlay."""

import threading
from typing import Dict, List, Optional

try:
    import xbmc
    import xbmcaddon
    import xbmcgui
except ImportError:
    xbmc = None
    xbmcaddon = None
    xbmcgui = None

from resources.lib import ADDON_ID
from resources.lib.adapters import AdapterManager
from resources.lib.models import CAT_DOKU, CAT_LIVE, CAT_MOVIE, CAT_SERIES, MediaItem
from resources.lib.player import MediaHubPlayer
from resources.lib.storage import StorageManager

RUNNING_PROP = "MediaHub.IsRunning"

_BaseWindowXML = xbmcgui.WindowXML if xbmcgui is not None else object
_BaseWindowXMLDialog = xbmcgui.WindowXMLDialog if xbmcgui is not None else object

# Kodi Action IDs (Xbox Controller B / Keyboard Backspace & Esc / Directional Nav)
ACTION_PREVIOUS_MENU = 10
ACTION_NAV_BACK = 92
ACTION_STOP = 13
ACTION_MOVE_LEFT = 1
ACTION_MOVE_RIGHT = 2
ACTION_MOVE_UP = 3
ACTION_MOVE_DOWN = 4
ACTION_PAGE_UP = 5
ACTION_PAGE_DOWN = 6
ACTION_ANALOG_MOVE = 49
ACTION_MOUSE_WHEEL_UP = 104
ACTION_MOUSE_WHEEL_DOWN = 105
ACTION_MOUSE_MOVE = 107

NAV_ACTIONS = {
    ACTION_MOVE_LEFT,
    ACTION_MOVE_RIGHT,
    ACTION_MOVE_UP,
    ACTION_MOVE_DOWN,
    ACTION_PAGE_UP,
    ACTION_PAGE_DOWN,
    ACTION_ANALOG_MOVE,
    ACTION_MOUSE_WHEEL_UP,
    ACTION_MOUSE_WHEEL_DOWN,
    ACTION_MOUSE_MOVE,
}
BACK_ACTIONS = {ACTION_PREVIOUS_MENU, ACTION_NAV_BACK}

# Control IDs in main.xml
CTRL_BTN_SEARCH = 201
CTRL_BTN_FILTER_ALL = 202
CTRL_BTN_FILTER_LIVE = 203
CTRL_BTN_FILTER_SERIES = 204
CTRL_BTN_FILTER_DOKU = 205
CTRL_BTN_FILTER_MOVIES = 206
CTRL_BTN_SOURCES = 207

CTRL_ROW_CONTINUE = 311
CTRL_ROW_LIVE = 321
CTRL_ROW_HIGHLIGHTS = 331
CTRL_ROW_SERIES = 341
CTRL_ROW_DOKU = 351
CTRL_ROW_MOVIES = 361

ROW_CONTROLS = {
    "continue": CTRL_ROW_CONTINUE,
    "live": CTRL_ROW_LIVE,
    "highlights": CTRL_ROW_HIGHLIGHTS,
    "series": CTRL_ROW_SERIES,
    "doku": CTRL_ROW_DOKU,
    "movies": CTRL_ROW_MOVIES,
}

ROW_VIS_PROPS = {
    "continue": "Row.Continue.Visible",
    "live": "Row.Live.Visible",
    "highlights": "Row.Highlights.Visible",
    "series": "Row.Series.Visible",
    "doku": "Row.Doku.Visible",
    "movies": "Row.Movies.Visible",
}

CTRL_SEARCH_CLOSE = 501
CTRL_SEARCH_PANEL = 502
CTRL_SEARCH_NEW = 503

# Control IDs in detail.xml
CTRL_DETAIL_SEASONS = 401
CTRL_DETAIL_EPISODES = 402
CTRL_DETAIL_CLOSE = 403

FILTER_LABELS = {
    "all": "Alle",
    "live": "Live-TV & Sport",
    "series": "Serien",
    "doku": "Dokus & Wissen",
    "movie": "Filme",
}


def _log(msg: str, level_name: str = "INFO") -> None:
    if xbmc is not None:
        level = getattr(xbmc, "LOG" + level_name, xbmc.LOGINFO)
        xbmc.log("[Media Hub][UI] {}".format(msg), level)


def _media_to_listitem(item: MediaItem, storage: Optional[StorageManager] = None) -> "xbmcgui.ListItem":
    """Convert a MediaItem into a populated Kodi ListItem with artwork & properties."""
    label2 = item.format_duration() if not item.is_live else item.source
    if item.is_series_container and item.episodes:
        label2 = "{} Folgen".format(len(item.episodes))
    elif item.episode_code:
        label2 = "{}  •  {}".format(item.episode_code, item.format_duration()).strip(" •")

    li = xbmcgui.ListItem(label=item.title, label2=label2)
    li.setArt(
        {
            "thumb": item.thumb,
            "icon": item.thumb,
            "poster": item.thumb,
            "landscape": item.thumb,
            "fanart": item.fanart,
        }
    )

    li.setProperty("ItemId", item.id)
    li.setProperty("Source", item.source.upper())
    li.setProperty("IsLive", "1" if item.is_live else "")
    li.setProperty("Category", item.category)
    if item.is_series_container and item.episodes:
        li.setProperty("BadgeText", "{} Folgen".format(len(item.episodes)))
    elif item.episode_code:
        li.setProperty("BadgeText", item.episode_code)
    else:
        li.setProperty("BadgeText", item.format_duration())

    # Progress & resume point for Continue Watching and Episode rows
    resume_pos = item.resume_position
    resume_pct = item.resume_percent
    if storage is not None and not item.is_live and resume_pos <= 0:
        resume_pos = storage.get_resume_position(item.id)
        if resume_pos > 0 and item.duration > 0:
            resume_pct = max(1, min(99, int(round((resume_pos / float(item.duration)) * 100.0))))

    if resume_pos > 0 and not item.is_live:
        li.setProperty("HasResume", "1")
        if item.duration > 0:
            rem_min = max(1, int((item.duration - resume_pos) // 60))
            li.setProperty("ProgressText", "Noch {} Min.  ({}%)".format(rem_min, resume_pct))
        else:
            li.setProperty("ProgressText", "Fortsetzen ab {} Min.".format(max(1, int(resume_pos // 60))))
    else:
        li.setProperty("HasResume", "")
        li.setProperty("ProgressText", item.subtitle or item.source)

    if hasattr(li, "getVideoInfoTag"):
        tag = li.getVideoInfoTag()
        tag.setTitle(item.title)
        if item.plot:
            tag.setPlot(item.plot)
        if item.duration > 0 and not item.is_live:
            tag.setDuration(int(item.duration))
        if resume_pos > 0 and not item.is_live and hasattr(tag, "setResumePoint"):
            total = float(item.duration or max(resume_pos * 2.0, 1.0))
            tag.setResumePoint(float(resume_pos), total)
    else:
        li.setInfo("video", {"title": item.title, "plot": item.plot})

    return li


class MediaHubDetailDialog(_BaseWindowXMLDialog):
    """Series & Episodes overlay modal (detail.xml) with season selector."""

    def __init__(self, *args, **kwargs) -> None:
        self.series_item: MediaItem = kwargs.pop("series_item")
        self.adapters: AdapterManager = kwargs.pop("adapters")
        self.storage: StorageManager = kwargs.pop("storage")
        self.player: MediaHubPlayer = kwargs.pop("player")
        self.on_playback_finished = kwargs.pop("on_playback_finished", None)
        if xbmcgui is not None:
            super().__init__(*args, **kwargs)
        self._all_episodes: List[MediaItem] = list(self.series_item.episodes or [])
        self._visible_episodes: List[MediaItem] = []
        self._season_choices: List[int] = []  # 0 = all seasons
        self._selected_season: int = 0
        self._closed = False

    def onInit(self) -> None:
        self.setProperty("Detail.Title", self.series_item.title)
        self.setProperty("Detail.Subtitle", self.series_item.subtitle or self.series_item.source)
        self.setProperty("Detail.Plot", self.series_item.plot)
        self.setProperty("Detail.Source", self.series_item.source.upper())
        self.setProperty("Detail.Fanart", self.series_item.fanart or "fallback_fanart.png")

        if self._all_episodes:
            self._populate_seasons_and_episodes(force_focus=True)
            self.setProperty("Detail.EpisodeStatus", "Lade weitere Episoden...")
        else:
            self.setProperty("Detail.EpisodeStatus", "Lade Episoden...")

        # Fetch full episode list asynchronously without blocking UI
        threading.Thread(
            target=self._load_full_episodes_async,
            name="MediaHubLoadEpisodes",
            daemon=True,
        ).start()

    def _load_full_episodes_async(self) -> None:
        try:
            fetched = self.adapters.get_episodes(self.series_item)
            if self._closed:
                return
            if fetched:
                self._all_episodes = fetched
                self.series_item.episodes = fetched
            self._populate_seasons_and_episodes(force_focus=False)
        except Exception as exc:
            _log("Failed loading episodes: {}".format(exc), "WARNING")
            if not self._closed:
                self.setProperty("Detail.EpisodeStatus", "Episoden konnten nicht vollständig geladen werden.")

    def _populate_seasons_and_episodes(self, force_focus: bool = False) -> None:
        seasons = sorted({ep.season for ep in self._all_episodes if ep.season > 0})
        self._season_choices = [0] + seasons if seasons else [0]
        if self._selected_season not in self._season_choices:
            self._selected_season = 0

        try:
            season_ctrl = self.getControl(CTRL_DETAIL_SEASONS)
            prev_season_pos = season_ctrl.getSelectedPosition()
            season_ctrl.reset()
            for s_num in self._season_choices:
                label = "Alle Staffeln" if s_num == 0 else "Staffel {}".format(s_num)
                if s_num == self._selected_season:
                    label = "• {}".format(label)
                li = xbmcgui.ListItem(label=label)
                li.setProperty("SeasonNum", str(s_num))
                season_ctrl.addItem(li)
            if 0 <= prev_season_pos < len(self._season_choices):
                season_ctrl.selectItem(prev_season_pos)
        except Exception as exc:
            _log("Season list update error: {}".format(exc), "DEBUG")

        self._apply_season_filter(self._selected_season, force_focus=force_focus)

    def _apply_season_filter(self, season_num: int, force_focus: bool = True) -> None:
        self._selected_season = season_num
        if season_num == 0:
            filtered = list(self._all_episodes)
        else:
            filtered = [ep for ep in self._all_episodes if ep.season == season_num]

        self._visible_episodes = filtered
        try:
            ep_ctrl = self.getControl(CTRL_DETAIL_EPISODES)
            prev_ep_pos = ep_ctrl.getSelectedPosition()
            ep_ctrl.reset()
            for idx, ep in enumerate(filtered, start=1):
                code = ep.episode_code
                title = "{}  —  {}".format(code, ep.title) if code and code not in ep.title else ep.title
                meta_parts = []
                dur = ep.format_duration()
                if dur:
                    meta_parts.append(dur)
                air = ep.format_airdate()
                if air:
                    meta_parts.append(air)
                li = _media_to_listitem(ep, storage=self.storage)
                li.setLabel(title)
                li.setLabel2("  •  ".join(meta_parts) or "#{}".format(idx))
                ep_ctrl.addItem(li)

            status = "{} {} verfügbar".format(
                len(filtered),
                "Folge" if len(filtered) == 1 else "Folgen",
            )
            if season_num > 0:
                status = "Staffel {}  •  {}".format(season_num, status)
            self.setProperty("Detail.EpisodeStatus", status)

            if filtered:
                if not force_focus and 0 <= prev_ep_pos < len(filtered):
                    ep_ctrl.selectItem(prev_ep_pos)
                if force_focus:
                    self.setFocusId(CTRL_DETAIL_EPISODES)
            else:
                self.setFocusId(CTRL_DETAIL_CLOSE)
        except Exception as exc:
            _log("Episode list render error: {}".format(exc), "DEBUG")

    def onClick(self, controlId: int) -> None:
        if controlId == CTRL_DETAIL_CLOSE:
            self._close_modal()
            return

        if controlId == CTRL_DETAIL_SEASONS:
            try:
                pos = self.getControl(CTRL_DETAIL_SEASONS).getSelectedPosition()
                if 0 <= pos < len(self._season_choices):
                    chosen = self._season_choices[pos]
                    self._selected_season = chosen
                    self._populate_seasons_and_episodes(force_focus=True)
            except Exception:
                pass
            return

        if controlId == CTRL_DETAIL_EPISODES:
            try:
                pos = self.getControl(CTRL_DETAIL_EPISODES).getSelectedPosition()
                if 0 <= pos < len(self._visible_episodes):
                    episode = self._visible_episodes[pos]
                    self._close_modal()
                    self.player.play_item(episode, on_finished=self.on_playback_finished)
            except Exception as exc:
                _log("Episode click failed: {}".format(exc), "WARNING")

    def onAction(self, action) -> None:
        try:
            action_id = action.getId()
        except Exception:
            return
        if action_id in BACK_ACTIONS:
            self._close_modal()

    def _close_modal(self) -> None:
        self._closed = True
        self.close()


class MediaHubWindow(_BaseWindowXML):
    """Main 1080i Streaming-Hub controller with async loading & Xbox controller UX."""

    def __init__(self, *args, **kwargs) -> None:
        self.addon_path: str = kwargs.pop("addon_path", "")
        self.storage: StorageManager = kwargs.pop("storage")
        self.adapters: AdapterManager = kwargs.pop("adapters")
        self.player: MediaHubPlayer = kwargs.pop("player")
        if xbmcgui is not None:
            super().__init__(*args, **kwargs)

        self._rows_data: Dict[str, List[MediaItem]] = {
            "continue": [],
            "live": [],
            "highlights": [],
            "series": [],
            "doku": [],
            "movies": [],
        }
        self._search_results: List[MediaItem] = []
        self._active_filter: str = "all"
        self._search_overlay_open: bool = False
        self._last_hero_id: str = ""
        self._initialized: bool = False
        self._closed: bool = False
        self._data_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def onInit(self) -> None:
        if self._initialized:
            self._refresh_continue_watching()
            return
        self._initialized = True

        self._update_filter_labels()
        self.setProperty("Overlay.Search.Visible", "")
        self.setProperty("Header.Status", "Öffentlich-Rechtliche · Free-TV · FAST")
        self.setProperty("Status.Loading", "Lade Inhalte...")
        self._set_hero_placeholder()

        # Immediately load local Continue Watching & instant curated Live-TV before network threads return
        self._refresh_continue_watching()
        self._start_initial_load()

    def _set_hero_placeholder(self) -> None:
        self.setProperty("Hero.Title", "Media Hub")
        self.setProperty("Hero.Subtitle", "Dein Streaming-Hub für Live-TV, Mediatheken & Free-Cinema")
        self.setProperty(
            "Hero.Plot",
            "Über 20 öffentlich-rechtliche Mediatheken, kostenlose FAST-Sender und direkt abspielbares "
            "deutsches Free-TV – optimiert für Controller-Navigation.",
        )
        self.setProperty("Hero.Source", "MEDIA HUB")
        self.setProperty("Hero.Meta", "Lade aktuelle Feeds...")
        self.setProperty("Hero.IsLive", "")
        self.setProperty("Hero.Fanart", "fallback_fanart.png")

    def _start_initial_load(self) -> None:
        threading.Thread(
            target=self._load_all_feeds_worker,
            name="MediaHubInitialLoader",
            daemon=True,
        ).start()

    def _load_all_feeds_worker(self) -> None:
        try:
            # Render instant curated German Free-TV channels immediately (<100ms perceived startup)
            instant_live = self.adapters.livetv._build_curated_items()
            if instant_live and not self._closed:
                with self._data_lock:
                    self._rows_data["live"] = instant_live
                self._render_row("live")
                self._apply_row_visibility()
                self._focus_first_populated_row()

            sections = self.adapters.fetch_all_sections()
            if self._closed:
                return
            with self._data_lock:
                self._rows_data["live"] = sections.get("live", []) or instant_live
                self._rows_data["highlights"] = sections.get("highlights", [])
                self._rows_data["series"] = sections.get("series", [])
                self._rows_data["doku"] = sections.get("doku", [])
                self._rows_data["movies"] = sections.get("movies", [])

            self._render_all_rows()
            # Keep user focus if they already started navigating; otherwise focus first row
            try:
                focused = self.getFocusId()
            except Exception:
                focused = 0
            if focused not in ROW_CONTROLS.values() and not self._search_overlay_open:
                self._focus_first_populated_row()
            else:
                self._sync_hero_from_control(focused)

            total = sum(len(v) for k, v in self._rows_data.items() if k != "continue")
            self.setProperty("Status.Loading", "{} Titel bereit".format(total))
        except Exception as exc:
            _log("Initial feed loading failed: {}".format(exc), "WARNING")
            if not self._closed:
                self.setProperty("Status.Loading", "Offline / Teilweise geladen")

    # ------------------------------------------------------------------
    # Row Rendering & Filtering
    # ------------------------------------------------------------------

    def _refresh_continue_watching(self) -> None:
        if self._closed:
            return
        history = self.storage.get_history(limit=20)
        with self._data_lock:
            self._rows_data["continue"] = history
        self._render_row("continue")
        self._apply_row_visibility()

    def _render_all_rows(self) -> None:
        for row_key in ("continue", "live", "highlights", "series", "doku", "movies"):
            self._render_row(row_key)
        self._apply_row_visibility()

    def _render_row(self, row_key: str) -> None:
        ctrl_id = ROW_CONTROLS.get(row_key)
        if not ctrl_id or self._closed:
            return
        with self._data_lock:
            items = list(self._rows_data.get(row_key, []))

        try:
            ctrl = self.getControl(ctrl_id)
            prev_pos = ctrl.getSelectedPosition()
            ctrl.reset()
            for it in items:
                ctrl.addItem(_media_to_listitem(it, storage=self.storage))
            if items and 0 <= prev_pos < len(items):
                ctrl.selectItem(prev_pos)
        except Exception as exc:
            _log("Render error for row {}: {}".format(row_key, exc), "DEBUG")

    def _apply_row_visibility(self) -> None:
        """Toggle row visibility and compute exact mutually-exclusive Nav.<id>.Up/Down links."""
        allowed_by_filter = {
            "all": {"continue", "live", "highlights", "series", "doku", "movies"},
            "live": {"live"},
            "series": {"series", "continue"},
            "doku": {"doku"},
            "movie": {"movies"},
        }
        allowed = allowed_by_filter.get(self._active_filter, allowed_by_filter["all"])
        row_order = ("continue", "live", "highlights", "series", "doku", "movies")
        visible_ids: List[int] = []

        with self._data_lock:
            for row_key in row_order:
                prop_name = ROW_VIS_PROPS[row_key]
                has_items = len(self._rows_data.get(row_key, [])) > 0
                is_visible = has_items and (row_key in allowed)
                self.setProperty(prop_name, "1" if is_visible else "")
                if is_visible:
                    visible_ids.append(ROW_CONTROLS[row_key])

        # Compute exact mutually-exclusive navigation properties for Kodi XML <onup>/<ondown>
        self.setProperty("Nav.Top.Down", str(visible_ids[0]) if visible_ids else "")
        for cid in ROW_CONTROLS.values():
            self.setProperty("Nav.{}.Up".format(cid), "200")
            self.setProperty("Nav.{}.Down".format(cid), "")

        for idx, cid in enumerate(visible_ids):
            up_target = "200" if idx == 0 else str(visible_ids[idx - 1])
            down_target = str(visible_ids[idx + 1]) if (idx + 1) < len(visible_ids) else ""
            self.setProperty("Nav.{}.Up".format(cid), up_target)
            self.setProperty("Nav.{}.Down".format(cid), down_target)

    def _update_filter_labels(self) -> None:
        for key, text in FILTER_LABELS.items():
            prefix = "● " if key == self._active_filter else ""
            self.setProperty("Filter.Label.{}".format(key), "{}{}".format(prefix, text))

    def _set_filter(self, filter_key: str) -> None:
        self._active_filter = filter_key
        self._update_filter_labels()
        self._apply_row_visibility()
        self._focus_first_populated_row()

    def _focus_first_populated_row(self) -> None:
        order = ("continue", "live", "highlights", "series", "doku", "movies")
        for row_key in order:
            if self.getProperty(ROW_VIS_PROPS[row_key]):
                ctrl_id = ROW_CONTROLS[row_key]
                try:
                    self.setFocusId(ctrl_id)
                    self._sync_hero_from_control(ctrl_id)
                    return
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Dynamic Hero Banner Synchronization
    # ------------------------------------------------------------------

    def _sync_hero_from_control(self, control_id: int) -> None:
        item = self._get_selected_item_for_control(control_id)
        if item is None:
            return
        if control_id == CTRL_SEARCH_PANEL and self._search_overlay_open:
            meta = item.format_meta_line()
            preview = "{}  •  {}{}".format(
                item.source.upper(),
                meta + "  •  " if meta else "",
                (item.plot or item.subtitle)[:120],
            )
            self.setProperty("Search.Subheader", preview)
            return
        self._update_hero(item)

    def _get_selected_item_for_control(self, control_id: int) -> Optional[MediaItem]:
        if control_id == CTRL_SEARCH_PANEL:
            try:
                pos = self.getControl(CTRL_SEARCH_PANEL).getSelectedPosition()
                if 0 <= pos < len(self._search_results):
                    return self._search_results[pos]
            except Exception:
                return None
            return None

        row_key = None
        for k, cid in ROW_CONTROLS.items():
            if cid == control_id:
                row_key = k
                break
        if row_key is None:
            return None

        try:
            pos = self.getControl(control_id).getSelectedPosition()
        except Exception:
            return None

        with self._data_lock:
            items = self._rows_data.get(row_key, [])
            if 0 <= pos < len(items):
                return items[pos]
        return None

    def _update_hero(self, item: MediaItem) -> None:
        if item.id == self._last_hero_id:
            return
        self._last_hero_id = item.id

        self.setProperty("Hero.Title", item.title)
        self.setProperty("Hero.Subtitle", item.subtitle or item.source)
        self.setProperty("Hero.Plot", item.plot or "Keine Inhaltsangabe verfügbar.")
        self.setProperty("Hero.Source", item.source.upper())
        self.setProperty("Hero.Meta", item.format_meta_line())
        self.setProperty("Hero.IsLive", "1" if item.is_live else "")
        hero_art = item.fanart if item.fanart and item.fanart != "fallback_fanart.png" else item.thumb
        self.setProperty("Hero.Fanart", hero_art or "fallback_fanart.png")

    # ------------------------------------------------------------------
    # Global Search Overlay
    # ------------------------------------------------------------------

    def _trigger_global_search(self) -> None:
        if xbmcgui is None:
            return
        query = xbmcgui.Dialog().input("Media Hub Suche (alle Quellen)", type=xbmcgui.INPUT_ALPHANUM)
        if not query or not query.strip():
            return

        clean = query.strip()
        self._search_overlay_open = True
        self.setProperty("Overlay.Search.Visible", "1")
        self.setProperty("Search.Header", 'Suche: "{}"'.format(clean))
        self.setProperty("Search.Subheader", "Durchsuche alle aktiven Quellen gleichzeitig...")
        try:
            self.getControl(CTRL_SEARCH_PANEL).reset()
            self.setFocusId(CTRL_SEARCH_CLOSE)
        except Exception:
            pass

        threading.Thread(
            target=self._search_worker,
            args=(clean,),
            name="MediaHubGlobalSearch",
            daemon=True,
        ).start()

    def _search_worker(self, query: str) -> None:
        try:
            results = self.adapters.search_all(query, limit_per_adapter=25)
            if self._closed or not self._search_overlay_open:
                return
            self._search_results = results
            panel = self.getControl(CTRL_SEARCH_PANEL)
            panel.reset()
            for it in results:
                panel.addItem(_media_to_listitem(it, storage=self.storage))

            if results:
                self.setProperty(
                    "Search.Subheader",
                    "{} Treffer über alle Quellen  •  A = Abspielen  •  B = Schließen".format(len(results)),
                )
                self.setFocusId(CTRL_SEARCH_PANEL)
            else:
                self.setProperty(
                    "Search.Subheader",
                    'Keine Treffer für "{}" gefunden. Probiere einen anderen Suchbegriff.'.format(query),
                )
                self.setFocusId(CTRL_SEARCH_NEW)
        except Exception as exc:
            _log("Global search error: {}".format(exc), "WARNING")
            if not self._closed:
                self.setProperty("Search.Subheader", "Suche fehlgeschlagen. Bitte erneut versuchen.")

    def _close_search_overlay(self) -> None:
        self._search_overlay_open = False
        self.setProperty("Overlay.Search.Visible", "")
        try:
            self.setFocusId(CTRL_BTN_SEARCH)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Sources Status & Cache Management Dialog
    # ------------------------------------------------------------------

    def _open_sources_dialog(self) -> None:
        if xbmcgui is None:
            return
        statuses = self.adapters.get_optional_sources_status(refresh=True)
        lines = [
            "Autostart & Add-on-Einstellungen öffnen...",
            "Cache leeren & alle Feeds neu laden",
            "----------------------------------------------",
            "Aktiv: Öffentlich-Rechtliche (20+ Sender via MediathekViewWeb)",
            "Aktiv: Live-TV & Sport (Free-TV HLS + M3U)",
            "Aktiv: Netzkino & Pluto TV Direkt-Fallback",
        ]
        for st in statuses:
            state = "Installiert (JSON-RPC aktiv)" if st["installed"] else (
                "Direkt-Fallback aktiv" if st["has_direct_fallback"] else "Optional (nicht installiert)"
            )
            lines.append("{}: {}  [{}]".format(st["name"], state, st["addon_id"]))

        idx = xbmcgui.Dialog().select("Media Hub — Optionen & Quellen", lines)
        if idx == 0 and xbmcaddon is not None:
            xbmcaddon.Addon(ADDON_ID).openSettings()
        elif idx == 1:
            removed = self.storage.clear_cache()
            self.setProperty("Status.Loading", "Cache geleert ({})...".format(removed))
            self._start_initial_load()

    # ------------------------------------------------------------------
    # Playback & Series Detail Activation
    # ------------------------------------------------------------------

    def _activate_item(self, item: MediaItem) -> None:
        if not item:
            return

        if item.is_series_container:
            dialog = MediaHubDetailDialog(
                "detail.xml",
                self.addon_path,
                "Default",
                "1080i",
                series_item=item,
                adapters=self.adapters,
                storage=self.storage,
                player=self.player,
                on_playback_finished=self._refresh_continue_watching,
            )
            dialog.doModal()
            del dialog
            return

        if not item.stream_url:
            if xbmcgui is not None:
                xbmcgui.Dialog().notification("Media Hub", "Kein abspielbarer Stream gefunden.", xbmcgui.NOTIFICATION_INFO, 3000)
            return

        self.player.play_item(item, on_finished=self._refresh_continue_watching)

    # ------------------------------------------------------------------
    # Kodi WindowXML Event Handlers
    # ------------------------------------------------------------------

    def onFocus(self, controlId: int) -> None:
        self._sync_hero_from_control(controlId)

    def onClick(self, controlId: int) -> None:
        if controlId == CTRL_BTN_SEARCH:
            self._trigger_global_search()
            return
        if controlId == CTRL_BTN_FILTER_ALL:
            self._set_filter("all")
            return
        if controlId == CTRL_BTN_FILTER_LIVE:
            self._set_filter("live")
            return
        if controlId == CTRL_BTN_FILTER_SERIES:
            self._set_filter("series")
            return
        if controlId == CTRL_BTN_FILTER_DOKU:
            self._set_filter("doku")
            return
        if controlId == CTRL_BTN_FILTER_MOVIES:
            self._set_filter("movie")
            return
        if controlId == CTRL_BTN_SOURCES:
            self._open_sources_dialog()
            return

        if controlId == CTRL_SEARCH_CLOSE:
            self._close_search_overlay()
            return
        if controlId == CTRL_SEARCH_NEW:
            self._trigger_global_search()
            return

        item = self._get_selected_item_for_control(controlId)
        if item is not None:
            self._activate_item(item)

    def onAction(self, action) -> None:
        try:
            action_id = action.getId()
        except Exception:
            return

        if action_id in BACK_ACTIONS:
            # Close overlays first before exiting the add-on
            if self._search_overlay_open:
                self._close_search_overlay()
                return
            self._closed = True
            self.close()
            return

        if action_id in NAV_ACTIONS:
            try:
                focused_id = self.getFocusId()
                self._sync_hero_from_control(focused_id)
            except Exception:
                pass


def launch() -> None:
    """Instantiate dependencies and open the Media Hub WindowXML interface."""
    if xbmcaddon is None or xbmcgui is None:
        raise RuntimeError("Media Hub must be launched inside Kodi.")

    home_win = xbmcgui.Window(10000)
    if home_win.getProperty(RUNNING_PROP) == "1":
        _log("Media Hub is already open; ignoring duplicate launch.", "INFO")
        return

    home_win.setProperty(RUNNING_PROP, "1")
    try:
        addon = xbmcaddon.Addon(ADDON_ID)
        addon_path = addon.getAddonInfo("path")
        storage = StorageManager()
        adapters = AdapterManager(storage)
        player = MediaHubPlayer(storage)

        window = MediaHubWindow(
            "main.xml",
            addon_path,
            "Default",
            "1080i",
            addon_path=addon_path,
            storage=storage,
            adapters=adapters,
            player=player,
        )
        window.doModal()
        del window
    finally:
        home_win.clearProperty(RUNNING_PROP)
