# -*- coding: utf-8 -*-
"""Autostart service for Media Hub (launches Media Hub automatically when Kodi starts)."""

try:
    import xbmc
    import xbmcaddon
    import xbmcgui
except ImportError:
    xbmc = None
    xbmcaddon = None
    xbmcgui = None

ADDON_ID = "script.media.hub"
RUNNING_PROP = "MediaHub.IsRunning"


def _get_autostart_enabled(addon) -> bool:
    try:
        return addon.getSettingBool("autostart")
    except Exception:
        val = (addon.getSetting("autostart") or "true").strip().lower()
        return val in ("true", "1", "yes", "")


def _get_autostart_delay(addon) -> float:
    try:
        return max(0.5, min(15.0, float(addon.getSettingInt("autostart_delay"))))
    except Exception:
        try:
            return max(0.5, min(15.0, float(addon.getSetting("autostart_delay") or 2)))
        except Exception:
            return 2.0


def run_service() -> None:
    if xbmc is None or xbmcaddon is None or xbmcgui is None:
        return

    addon = xbmcaddon.Addon(ADDON_ID)
    if not _get_autostart_enabled(addon):
        xbmc.log("[Media Hub][Service] Autostart disabled in settings.", xbmc.LOGINFO)
        return

    delay = _get_autostart_delay(addon)
    monitor = xbmc.Monitor()

    # Wait until Kodi's Home Window (10000) is active on Xbox cold boot (max 15s)
    waited = 0.0
    while waited < 15.0 and not monitor.abortRequested():
        try:
            if xbmcgui.getCurrentWindowId() == 10000:
                break
        except Exception:
            break
        if monitor.waitForAbort(0.5):
            return
        waited += 0.5

    # Additional user-configured startup delay
    if monitor.waitForAbort(delay):
        return

    # Avoid double-launching if user already opened Media Hub or playback is active
    home_win = xbmcgui.Window(10000)
    if home_win.getProperty(RUNNING_PROP) == "1":
        return
    if xbmc.Player().isPlaying():
        return

    xbmc.log("[Media Hub][Service] Autostarting Media Hub...", xbmc.LOGINFO)
    xbmc.executebuiltin("RunScript({})".format(ADDON_ID))


if __name__ == "__main__":
    run_service()
