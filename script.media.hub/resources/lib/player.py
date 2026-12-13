# -*- coding: utf-8 -*-
"""Custom Kodi Player subclass with automatic resume and Continue-Watching tracking."""

import threading
import time
from typing import Callable, Optional

try:
    import xbmc
    import xbmcgui
except ImportError:
    xbmc = None
    xbmcgui = None

from resources.lib.models import MediaItem
from resources.lib.storage import MIN_RESUME_SECONDS, StorageManager

_BasePlayer = xbmc.Player if xbmc is not None else object


def _log(msg: str, level_name: str = "INFO") -> None:
    if xbmc is not None:
        level = getattr(xbmc, "LOG" + level_name, xbmc.LOGINFO)
        xbmc.log("[Media Hub][Player] {}".format(msg), level)


class MediaHubPlayer(_BasePlayer):
    """Tracks playback position and persists Continue-Watching state on pause/stop/end."""

    def __init__(self, storage: StorageManager) -> None:
        if xbmc is not None:
            super().__init__()
        self.storage = storage
        self._current_item: Optional[MediaItem] = None
        self._on_finished_cb: Optional[Callable[[], None]] = None
        self._last_position: float = 0.0
        self._total_duration: float = 0.0
        self._pending_resume: float = 0.0
        self._stop_tracking = threading.Event()
        self._tracker_thread: Optional[threading.Thread] = None
        self._state_lock = threading.Lock()

    def play_item(
        self,
        item: MediaItem,
        on_finished: Optional[Callable[[], None]] = None,
        resume: bool = True,
    ) -> bool:
        """Start playback of a MediaItem with optional resume offset and tracking."""
        if not item or not item.stream_url:
            _log("Cannot play item without stream_url", "WARNING")
            return False

        if xbmc is None or xbmcgui is None:
            _log("Kodi runtime unavailable; skipping playback", "WARNING")
            return False

        # Save previous item state if currently tracking
        self._stop_tracker()

        resume_pos = 0.0
        if resume and not item.is_live:
            resume_pos = self.storage.get_resume_position(item.id)
            if resume_pos <= 0.0 and item.resume_position > MIN_RESUME_SECONDS:
                resume_pos = item.resume_position

        with self._state_lock:
            self._current_item = item
            self._on_finished_cb = on_finished
            self._last_position = resume_pos
            self._total_duration = float(item.duration or 0.0)
            self._pending_resume = resume_pos if resume_pos >= MIN_RESUME_SECONDS else 0.0

        list_item = self._build_listitem(item, resume_pos)
        _log("Starting playback: {} ({}) resume={}s".format(item.title, item.source, int(resume_pos)))

        try:
            self.play(item.stream_url, list_item)
        except Exception as exc:
            _log("Playback failed for {}: {}".format(item.stream_url, exc), "WARNING")
            return False

        self._start_tracker()
        return True

    def _build_listitem(self, item: MediaItem, resume_pos: float) -> "xbmcgui.ListItem":
        """Build a Kodi 20/21-compliant ListItem with video metadata, artwork, and stream props."""
        li = xbmcgui.ListItem(label=item.title, path=item.stream_url)
        li.setArt(
            {
                "thumb": item.thumb,
                "icon": item.thumb,
                "poster": item.thumb,
                "landscape": item.thumb,
                "fanart": item.fanart,
            }
        )

        # Kodi 20/21 InfoTagVideo API
        if hasattr(li, "getVideoInfoTag"):
            tag = li.getVideoInfoTag()
            tag.setTitle(item.title)
            if item.plot:
                tag.setPlot(item.plot)
            if item.duration > 0 and not item.is_live:
                tag.setDuration(int(item.duration))
            if item.season > 0:
                tag.setSeason(int(item.season))
            if item.episode > 0:
                tag.setEpisode(int(item.episode))
            if item.subtitle:
                tag.setTagLine(item.subtitle)
            if resume_pos >= MIN_RESUME_SECONDS and not item.is_live:
                total = float(item.duration or 0.0)
                if hasattr(tag, "setResumePoint"):
                    tag.setResumePoint(float(resume_pos), total)
        else:
            info = {"title": item.title, "plot": item.plot}
            if item.duration > 0 and not item.is_live:
                info["duration"] = int(item.duration)
            li.setInfo("video", info)

        # Adaptive streaming configuration for DASH (.mpd) and optionally explicit ISA streams
        lower_url = item.stream_url.lower()
        if ".mpd" in lower_url and not lower_url.startswith("plugin://"):
            li.setProperty("inputstream", "inputstream.adaptive")
            li.setProperty("inputstream.adaptive.manifest_type", "mpd")
            li.setMimeType("application/dash+xml")
        elif ".m3u8" in lower_url and not lower_url.startswith("plugin://"):
            li.setMimeType("application/vnd.apple.mpegurl")
            li.setContentLookup(False)

        li.setProperty("IsPlayable", "true")
        return li

    # ------------------------------------------------------------------
    # Background Position Polling Thread
    # ------------------------------------------------------------------

    def _start_tracker(self) -> None:
        self._stop_tracking.clear()
        self._tracker_thread = threading.Thread(
            target=self._track_loop,
            name="MediaHubPlayerTracker",
            daemon=True,
        )
        self._tracker_thread.start()

    def _stop_tracker(self) -> None:
        self._stop_tracking.set()
        if self._tracker_thread and self._tracker_thread.is_alive():
            if self._tracker_thread is not threading.current_thread():
                self._tracker_thread.join(timeout=1.5)
        self._tracker_thread = None

    def _track_loop(self) -> None:
        if xbmc is None:
            return
        monitor = xbmc.Monitor()
        # Wait briefly for playback to spin up
        started_wait = time.time()
        while not self._stop_tracking.is_set() and not monitor.abortRequested():
            if self.isPlayingVideo():
                break
            if (time.time() - started_wait) > 20.0:
                return
            if monitor.waitForAbort(0.5):
                return

        while not self._stop_tracking.is_set() and not monitor.abortRequested():
            if not self.isPlayingVideo():
                break
            try:
                cur_time = float(self.getTime())
                tot_time = float(self.getTotalTime())
                with self._state_lock:
                    if 0.0 < cur_time < 86400.0:
                        self._last_position = cur_time
                    if 0.0 < tot_time < 86400.0:
                        self._total_duration = tot_time
            except Exception:
                pass
            if monitor.waitForAbort(2.0):
                break

    # ------------------------------------------------------------------
    # Kodi xbmc.Player Event Callbacks
    # ------------------------------------------------------------------

    def onAVStarted(self) -> None:
        """Apply resume seek if Kodi didn't automatically seek to StartOffset."""
        with self._state_lock:
            resume_target = self._pending_resume
            item = self._current_item
            self._pending_resume = 0.0

        if not item or item.is_live or resume_target < MIN_RESUME_SECONDS:
            return

        try:
            current = float(self.getTime())
            total = float(self.getTotalTime())
            if total > 0:
                with self._state_lock:
                    self._total_duration = total
            if current < 5.0 and (total <= 0 or resume_target < total - 15.0):
                _log("Seeking to resume position: {}s".format(int(resume_target)))
                self.seekTime(resume_target)
        except Exception as exc:
            _log("Resume seek skipped: {}".format(exc), "DEBUG")

    def onPlayBackPaused(self) -> None:
        """Persist current position immediately on pause."""
        self._snapshot_and_save(completed=False)

    def onPlayBackStopped(self) -> None:
        """Persist last known position and notify UI to refresh Continue Watching."""
        self._snapshot_and_save(completed=False)
        self._finish_session()

    def onPlayBackEnded(self) -> None:
        """Mark item completed (remove from Continue Watching) and refresh UI."""
        self._snapshot_and_save(completed=True)
        self._finish_session()

    def onPlayBackError(self) -> None:
        """Clean up tracking state on stream error."""
        self._finish_session()

    def _snapshot_and_save(self, completed: bool) -> None:
        with self._state_lock:
            item = self._current_item
            pos = self._last_position
            total = self._total_duration

        if xbmc is not None and not completed:
            try:
                if self.isPlayingVideo():
                    live_pos = float(self.getTime())
                    live_tot = float(self.getTotalTime())
                    if live_pos > 0:
                        pos = live_pos
                    if live_tot > 0:
                        total = live_tot
            except Exception:
                pass

        if item is not None:
            self.storage.save_progress(item, pos, total, completed=completed)

    def _finish_session(self) -> None:
        self._stop_tracking.set()
        with self._state_lock:
            cb = self._on_finished_cb
            self._current_item = None
            self._on_finished_cb = None
            self._pending_resume = 0.0
        if cb is not None:
            try:
                cb()
            except Exception as exc:
                _log("Post-playback callback error: {}".format(exc), "WARNING")
