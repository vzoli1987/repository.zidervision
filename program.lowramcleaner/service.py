
# -*- coding: utf-8 -*-
"""
Kodi Takarító 2.2.0
Háttérben futó tárhelyfigyelő szolgáltatás.

Automatikus törlés kizárólag akkor történhet,
ha a felhasználó az addon beállításaiban engedélyezte.
"""

import time

import xbmc
import xbmcaddon
import xbmcgui


ADDON = xbmcaddon.Addon()
TAG = "Kodi Takarító service: "

STARTUP_DELAY_SECONDS = 20
POLL_SECONDS = 30
SNOOZE_SECONDS = 6 * 60 * 60

VALID_INTERVALS = (
    1800,
    10800,
    21600,
    32400,
    43200,
    86400,
)


def log(message, level=xbmc.LOGINFO):
    """Naplózás."""
    xbmc.log(TAG + str(message), level)


def get_setting(key, default=""):
    """Beállítás biztonságos beolvasása."""
    try:
        value = ADDON.getSetting(key)
        if value == "":
            return default
        return value
    except Exception as exc:
        log("Beállítás olvasási hiba (%s): %s" % (key, exc),
            xbmc.LOGERROR)
        return default


def setting_bool(key, default=False):
    """Boolean beállítás."""
    value = get_setting(key, "true" if default else "false")
    return str(value).lower() == "true"


def setting_int(key, default):
    """Egész szám beállítás."""
    try:
        return int(get_setting(key, str(default)))
    except (TypeError, ValueError):
        return default


def interval_seconds():
    """Ellenőrzési időköz."""
    value = setting_int("check_interval", 10800)

    if value not in VALID_INTERVALS:
        return 10800

    return value


def storage_thresholds():
    """Tárhelyfigyelési küszöbök beolvasása."""
    min_free_mb = setting_int("min_free_mb", 1536)
    min_free_percent = setting_int("min_free_percent", 10)

    min_free_mb = max(512, min(4096, min_free_mb))
    min_free_percent = max(1, min(50, min_free_percent))

    min_free_bytes = min_free_mb * 1024 * 1024

    return min_free_bytes, min_free_percent


def format_bytes(value):
    """Bájt érték olvasható formázása."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "ismeretlen"

    if value >= 1024 ** 3:
        return "%.2f GB" % (value / (1024 ** 3))

    if value >= 1024 ** 2:
        return "%.0f MB" % (value / (1024 ** 2))

    return "%.0f KB" % (value / 1024)


def storage_is_critical(data):
    """
    Kevés szabad tárhely ellenőrzése.

    Figyelmeztetés, ha:
    - a szabad hely a beállított MB érték alatt van, VAGY
    - a szabad hely aránya a beállított százalék alatt van.

    Hibás vagy hiányzó lemezadat esetén nem indít takarítást.
    """
    try:
        disk_total = int(data.get("disk_total", 0))
        disk_free = int(data.get("disk_free", 0))
    except (TypeError, ValueError):
        return False

    if disk_total <= 0 or disk_free < 0:
        log("A tárhelyadat nem használható, ellenőrzés kihagyva.",
            xbmc.LOGWARNING)
        return False

    free_percent = (disk_free / float(disk_total)) * 100.0

    min_free_bytes, min_free_percent = storage_thresholds()

    return (
        disk_free < min_free_bytes
        or free_percent < min_free_percent
    )


def storage_description(data):
    """Tárhelyadatok szöveges megjelenítése."""
    disk_free = data.get("disk_free", 0)
    disk_total = data.get("disk_total", 0)

    try:
        disk_free = int(disk_free)
        disk_total = int(disk_total)
    except (TypeError, ValueError):
        return "A szabad tárhely nem állapítható meg."

    if disk_total <= 0:
        return "A szabad tárhely nem állapítható meg."

    free_percent = (disk_free / float(disk_total)) * 100.0
    min_free_bytes, min_free_percent = storage_thresholds()

    return (
        "Szabad tárhely: %s (%.1f%%)\n"
        "Beállított alsó határ: %s vagy %d%%"
        % (
            format_bytes(disk_free),
            free_percent,
            format_bytes(min_free_bytes),
            min_free_percent
        )
    )


def ask_user(data):
    """Felhasználói jóváhagyás kérése."""
    try:
        dialog = xbmcgui.Dialog()

        return dialog.yesno(
            "Kodi Takarító",
            "Kevés a szabad tárhely a készüléken.\n\n"
            + storage_description(data)
            + "\n\nElindítható a biztonságos takarítás?"
        )

    except Exception as exc:
        log("A jóváhagyási ablak nem nyitható meg: %s" % exc,
            xbmc.LOGERROR)
        return False


def run_cleanup(source):
    """
    A takarítás indítása.

    A service csak a saját előzetes ellenőrzése és
    szükség esetén a felhasználó jóváhagyása után hívja meg.
    """
    try:
        import default

        result = default.run_cleanup(
            silent=True,
            allow_delete=True,
            source=source
        )

        log("A takarítási művelet befejeződött: %s" % source)

        return result

    except Exception as exc:
        log("Takarítási hiba: %s" % exc, xbmc.LOGERROR)
        return None


def check_storage(monitor, source):
    """
    Tárhely ellenőrzése és szükség esetén takarítás.

    auto_delete = true:
        Takarítás felhasználói kérdés nélkül.

    auto_delete = false:
        Takarítás csak jóváhagyás után.
    """
    if monitor.abortRequested():
        return False

    try:
        import default

        data = default.collect_report()

    except Exception as exc:
        log("A tárhelyjelentés nem készíthető el: %s" % exc,
            xbmc.LOGERROR)
        return False

    if not data:
        log("Üres tárhelyjelentés, ellenőrzés kihagyva.",
            xbmc.LOGWARNING)
        return False

    if not storage_is_critical(data):
        log("A szabad tárhely megfelelő. " + source)
        return False

    log(
        "Kevés szabad tárhely észlelve. " +
        storage_description(data)
    , xbmc.LOGWARNING)

    auto_delete = setting_bool("auto_delete", False)

    if auto_delete:
        log("Az automatikus törlés engedélyezett.")
        run_cleanup(source + " - automatikus takarítás")
        return False

    log("Automatikus törlés kikapcsolva, jóváhagyás szükséges.")

    if monitor.abortRequested():
        return False

    if ask_user(data):
        log("A felhasználó engedélyezte a takarítást.")
        run_cleanup(source + " - felhasználói jóváhagyás")
        return False

    log("A felhasználó elutasította a takarítást. "
        "6 órás szüneteltetés indul.")

    return True


def main():
    """A háttérszolgáltatás fő ciklusa."""
    monitor = xbmc.Monitor()

    log("A háttérszolgáltatás elindult.")

    # Várakozás, hogy Kodi felülete és párbeszédablakai
    # biztosan használhatók legyenek.
    for _ in range(STARTUP_DELAY_SECONDS):
        if monitor.waitForAbort(1):
            log("Leállítás indítás közben.")
            return

    snooze_until = 0
    last_check = time.monotonic()

    # Kodi indulásakor egyszeri ellenőrzés.
    if setting_bool("startup_enabled", True):
        declined = check_storage(
            monitor,
            "Kodi induláskori ellenőrzés"
        )

        if declined:
            snooze_until = time.monotonic() + SNOOZE_SECONDS

        last_check = time.monotonic()

    # Időzített háttérellenőrzés.
    while not monitor.abortRequested():

        if monitor.waitForAbort(POLL_SECONDS):
            break

        if not setting_bool("monitor_enabled", True):
            continue

        now = time.monotonic()

        if now < snooze_until:
            continue

        interval = interval_seconds()

        if now - last_check < interval:
            continue

        last_check = now

        declined = check_storage(
            monitor,
            "Időzített tárhelyellenőrzés"
        )

        if declined:
            snooze_until = time.monotonic() + SNOOZE_SECONDS

    log("A háttérszolgáltatás leállt.")


if __name__ == "__main__":
    main()
