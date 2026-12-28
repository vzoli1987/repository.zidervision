# -*- coding: utf-8 -*-
"""Kodi Takarító 2.0 – háttérszolgáltatás.

* 30 másodpercenként memóriamintát vesz (szabad RAM, swap, a Kodi saját memóriája); a dashboard grafikonja ezt rajzolja.
* Kevés RAM esetén automatikusan bekapcsolja a FLiX "Gyenge eszköz mód" beállítását, és ha a helyzet rendeződött,
  visszakapcsolja (csak azt, amit ő maga kapcsolt be).
* Időzítve ellenőrzi a szabad tárhelyet; automatikus törlés csak a külön engedélyezett kapcsolóval történik.
"""

import time

import xbmc
import xbmcgui

import lrc_core as core

TAG = "Kodi Takarító service: "
STARTUP_DELAY_SECONDS = 20
SNOOZE_SECONDS = 6 * 60 * 60
DISK_FLUSH_SECONDS = 300
ALERT_COOLDOWN = 600
VALID_INTERVALS = (1800, 10800, 21600, 32400, 43200, 86400)
AUTO_PROP = "lrc.auto_low_end"


def log(message, level=xbmc.LOGINFO):
    xbmc.log(TAG + str(message), level)


def interval_seconds():
    value = core.setting_int("check_interval", 10800)
    return value if value in VALID_INTERVALS else 10800


def storage_is_critical(data):
    try:
        total, free = int(data.get("disk_total", 0)), int(data.get("disk_free", 0))
    except (TypeError, ValueError):
        return False
    if total <= 0 or free < 0:
        return False
    return (free / float(total)) * 100.0 < max(1, min(50, core.setting_int("min_free_percent", 10)))


def storage_description(data):
    total, free = int(data.get("disk_total", 0)), int(data.get("disk_free", 0))
    if total <= 0:
        return "A szabad tárhely nem állapítható meg."
    return "Szabad tárhely: %s (%.1f%%)\nBeállított alsó határ: %d%%" % (
        core.human(free), free * 100.0 / total, core.setting_int("min_free_percent", 10, 1, 50))


def run_cleanup(source):
    """A régi (csomag/árva bélyegkép) takarítás, majd a 2.0-s célpontok; csak engedélyezett automatikához."""
    try:
        import default
        default.run_cleanup(silent=True, allow_delete=True, source=source)
    except Exception as exc:  # noqa: BLE001
        log("Takarítási hiba: %s" % exc, xbmc.LOGERROR)
    try:
        c1, _b1, _e1 = core.flix_cache_clear(only_old=True)
        c2, _e2, _b2 = core.clean_junk()
        c3, _e3, b3 = core.clean_thumbnail_cap()
        core.append_clean_history("automatikus (%s): FLiX %d sor, napló %d fájl, bélyegkép %d" % (source, c1, c2, c3))
    except Exception as exc:  # noqa: BLE001
        log("Kiegészítő takarítási hiba: %s" % exc, xbmc.LOGERROR)


def check_storage(monitor, source):
    if monitor.abortRequested():
        return False
    try:
        import default
        data = default.collect_report()
    except Exception as exc:  # noqa: BLE001
        log("A tárhelyjelentés nem készíthető el: %s" % exc, xbmc.LOGERROR)
        return False
    if not data or not storage_is_critical(data):
        log("A szabad tárhely megfelelő. " + source)
        return False
    log("Kevés szabad tárhely. " + storage_description(data), xbmc.LOGWARNING)
    if core.setting_bool("auto_delete", False):
        run_cleanup(source + " - automatikus takarítás")
        return False
    if xbmcgui.Dialog().yesno("Kodi Takarító", "Kevés a szabad tárhely a készüléken.\n\n" + storage_description(data)
                              + "\n\nElindítható a biztonságos takarítás?"):
        run_cleanup(source + " - felhasználói jóváhagyás")
        return False
    log("A felhasználó elutasította a takarítást, 6 órás szünet.")
    return True


class MemoryWatcher(object):
    """Mintavétel és a FLiX Gyenge eszköz mód automatikája."""

    def __init__(self):
        self.samples = core.read_history()
        self.last_flush = 0
        self.below = 0
        self.above = 0
        self.last_alert = 0
        core.write_history(self.samples)

    def tick(self):
        sample = core.make_sample()
        if not sample:
            return
        self.samples.append(sample)
        self.samples = self.samples[-core.HISTORY_LEN:]
        now = time.time()
        flush = now - self.last_flush > DISK_FLUSH_SECONDS
        core.write_history(self.samples, to_disk=flush)
        if flush:
            self.last_flush = now
        mem = core.meminfo()
        if mem:
            self._react(mem)

    def _react(self, mem):
        warn_mb = core.setting_int("low_ram_mb", 150, 50, 600)
        avail_mb = mem["avail"] / 1048576.0
        level = core.memory_level(mem["avail"], mem["total"])
        self.below = self.below + 1 if avail_mb < warn_mb else 0
        self.above = self.above + 1 if avail_mb > warn_mb + 80 else 0
        win = xbmcgui.Window(10000)
        if core.setting_bool("auto_low_end", True):
            current = core.flix_low_end()
            if current is False and self.below >= 2 and core.set_flix_low_end(True):
                win.setProperty(AUTO_PROP, "1")
                log("Kevés RAM (%.0f MB): a FLiX Gyenge eszköz mód bekapcsolva." % avail_mb)
                self._notify("Kevés a RAM (%d MB): Gyenge eszköz mód BE" % avail_mb)
            elif current is True and win.getProperty(AUTO_PROP) == "1" and self.above >= 6 and core.set_flix_low_end(False):
                win.setProperty(AUTO_PROP, "0")
                log("A RAM rendben (%.0f MB): a FLiX Gyenge eszköz mód visszakapcsolva." % avail_mb)
                self._notify("A RAM rendben (%d MB): Gyenge eszköz mód KI" % avail_mb)
        if level == "crit" and core.setting_bool("ram_alerts", True) and time.time() - self.last_alert > ALERT_COOLDOWN:
            self.last_alert = time.time()
            log("Kritikusan kevés RAM: %.0f MB" % avail_mb, xbmc.LOGWARNING)
            self._notify("Kritikusan kevés a RAM: %d MB" % avail_mb, 5000)

    @staticmethod
    def _notify(text, ms=4000):
        try:
            xbmcgui.Dialog().notification("Kodi Takarító", text, xbmcgui.NOTIFICATION_WARNING, ms)
        except Exception:  # noqa: BLE001
            pass


def main():
    monitor = xbmc.Monitor()
    log("A háttérszolgáltatás elindult (2.0).")
    watcher = MemoryWatcher()
    for _ in range(STARTUP_DELAY_SECONDS):
        if monitor.waitForAbort(1):
            return
    snooze_until = 0
    last_check = time.monotonic()
    if core.setting_bool("startup_enabled", True):
        if check_storage(monitor, "Kodi induláskori ellenőrzés"):
            snooze_until = time.monotonic() + SNOOZE_SECONDS
        last_check = time.monotonic()
    while not monitor.abortRequested():
        if monitor.waitForAbort(core.SAMPLE_SECONDS):
            break
        try:
            if core.setting_bool("mem_monitor", True):
                watcher.tick()
        except Exception as exc:  # noqa: BLE001
            log("Memóriamérés hiba: %s" % exc, xbmc.LOGWARNING)
        if not core.setting_bool("monitor_enabled", True):
            continue
        now = time.monotonic()
        if now < snooze_until or now - last_check < interval_seconds():
            continue
        last_check = now
        if check_storage(monitor, "Időzített tárhelyellenőrzés"):
            snooze_until = time.monotonic() + SNOOZE_SECONDS
    try:
        core.write_history(watcher.samples, to_disk=True)
    except Exception:  # noqa: BLE001
        pass
    log("A háttérszolgáltatás leállt.")


if __name__ == "__main__":
    main()
