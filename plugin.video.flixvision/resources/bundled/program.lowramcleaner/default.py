
# -*- coding: utf-8 -*-
"""Kodi Takarító 1.0.0 - safe Kodi cache maintenance."""

import os
import struct
import zlib
import time
import sqlite3
import datetime
from urllib.parse import quote

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

ADDON = xbmcaddon.Addon()
AID = ADDON.getAddonInfo("id")
TAG = "LowRamCleaner: "
VERSION = "2.0.0"

try:
    translate = xbmcvfs.translatePath
except AttributeError:
    translate = xbmc.translatePath


# ---------------------------------------------------------
# ÁLTALÁNOS SEGÉDFÜGGVÉNYEK
# ---------------------------------------------------------

def log(message, level=xbmc.LOGINFO):
    xbmc.log(TAG + str(message), level)


def get_setting(key, default=""):
    try:
        value = ADDON.getSetting(key)
        return value if value != "" else str(default)
    except Exception:
        return str(default)


def setting_bool(key, default=False):
    return (
        get_setting(
            key,
            "true" if default else "false"
        ).lower() == "true"
    )


def setting_int(key, default, minimum=None, maximum=None):
    try:
        value = int(get_setting(key, default))
    except (TypeError, ValueError):
        value = int(default)

    if minimum is not None:
        value = max(minimum, value)

    if maximum is not None:
        value = min(maximum, value)

    return value


def human(size):
    size = float(max(0, size))

    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            if unit == "B":
                return "%d %s" % (size, unit)

            return "%.2f %s" % (size, unit)

        size /= 1024.0


def join(path, name):
    return path.rstrip("/\\") + "/" + name


# ---------------------------------------------------------
# TÁRHELY ÉS RAM
# ---------------------------------------------------------

def disk_info(path):
    try:
        st = os.statvfs(path)

        total = st.f_blocks * st.f_frsize
        free = st.f_bavail * st.f_frsize

        return total, free

    except Exception as exc:
        log(
            "Tárhelyadat nem olvasható (%s): %s"
            % (path, exc),
            xbmc.LOGWARNING
        )

        return 0, 0


def ram_info():
    try:
        values = {}

        with open("/proc/meminfo", "r") as stream:
            for line in stream:
                if ":" in line:
                    key, val = line.split(":", 1)
                    values[key] = (
                        int(val.strip().split()[0]) * 1024
                    )

        total = values.get("MemTotal", 0)

        free = values.get(
            "MemAvailable",
            values.get("MemFree", 0)
        )

        return total, free

    except Exception as exc:
        log(
            "RAM-adatok nem olvashatók: %s" % exc,
            xbmc.LOGWARNING
        )

        return 0, 0


# ---------------------------------------------------------
# ENGEDÉLYEZETT TÖRLÉSI CÉLPONTOK
# ---------------------------------------------------------

def targets():
    """
    Kizárólag a telepítőcsomagok törlési célpontja.
    A teljes bélyegkép-cache törlése szándékosan megszűnt.
    Az árva bélyegképek külön, adatbázis-ellenőrzött eljárással
    és alapértelmezésben kikapcsolt beállítással kezelhetők.
    """
    result = []

    if setting_bool("include_packages", True):
        result.append((
            translate("special://home/addons/packages/"),
            "Telepítő ZIP-ek"
        ))

    return result


def texture_cache_references():
    """
    A Textures13.db cachedurl értékeinek beolvasása kizárólag
    olvasási módban. Hiba vagy ismeretlen séma esetén nincs törlés.
    """
    db_path = translate("special://database/Textures13.db")

    if not os.path.isfile(db_path):
        raise RuntimeError("A Textures13.db nem található.")

    uri = "file:%s?mode=ro" % quote(db_path.replace("\\\\", "/"), safe="/:")
    connection = None

    try:
        connection = sqlite3.connect(uri, uri=True)
        columns = [
            row[1] for row in connection.execute(
                "PRAGMA table_info(texture)"
            ).fetchall()
        ]

        if "cachedurl" not in columns:
            raise RuntimeError("A texture tábla cachedurl mezője hiányzik.")

        rows = connection.execute(
            "SELECT cachedurl FROM texture "
            "WHERE cachedurl IS NOT NULL AND cachedurl != ''"
        ).fetchall()

    finally:
        if connection is not None:
            connection.close()

    references = set()
    signatures = set()

    for row in rows:
        value = str(row[0]).replace("\\\\", "/").strip()
        low = value.lower()

        marker = "thumbnails/"
        if marker in low:
            value = value[low.index(marker) + len(marker):]

        while value.startswith("./"):
            value = value[2:]

        if not value or value.startswith("/") or ".." in value.split("/"):
            continue

        parts = [part for part in value.split("/") if part]
        if len(parts) < 2:
            continue

        ext = os.path.splitext(parts[-1])[1].lower()
        if ext not in (".jpg", ".jpeg", ".png", ".tbn", ".webp"):
            continue

        normalized = "/".join(parts).lower()
        references.add(normalized)
        signatures.add((len(parts), ext))

    if not references:
        raise RuntimeError("A Textures13.db nem tartalmaz felismerhető cache-hivatkozásokat.")

    return references, signatures


def find_orphan_thumbnails():
    """
    Csak olyan bélyegképeket jelöl meg, amelyekhez nincs cachedurl
    hivatkozás a Textures13.db-ben. A DB csak olvasható.
    Ha az útvonalformátum nem igazolható, a művelet leáll.
    """
    root = translate("special://thumbnails/")
    references, signatures = texture_cache_references()

    found_reference = False
    candidates = []
    errors = 0

    def walk(path, relative=""):
        nonlocal found_reference, errors

        try:
            dirs, files = xbmcvfs.listdir(path)
        except Exception as exc:
            errors += 1
            log("Bélyegkép-mappa nem olvasható: %s (%s)" % (path, exc),
                xbmc.LOGWARNING)
            return

        for name in files:
            full = join(path, name)
            rel = (relative + "/" + name).strip("/").replace("\\\\", "/")
            normalized = rel.lower()
            ext = os.path.splitext(name)[1].lower()
            depth = len([part for part in rel.split("/") if part])

            try:
                size = xbmcvfs.Stat(full).st_size()
            except Exception:
                errors += 1
                continue

            if normalized in references:
                found_reference = True
                continue

            if (depth, ext) in signatures:
                candidates.append((full, size, normalized))

        for name in dirs:
            walk(join(path, name) + "/", (relative + "/" + name).strip("/"))

    walk(root)

    # Legalább egy DB-hivatkozásnak egyeznie kell a tényleges fájlrendszerrel.
    # Enélkül a cachedurl formátuma nem tekinthető bizonyítottnak.
    if not found_reference:
        raise RuntimeError(
            "A Kodi adatbázis-hivatkozásai nem egyeztethetők a bélyegképfájlokkal; "
            "a bélyegképek védelmében a törlés letiltva."
        )

    total = sum(item[1] for item in candidates)
    return candidates, total, errors


def package_candidates(path, keep_latest=3):
    """
    Csak a packages mappa közvetlen .zip fájljai közül jelöli ki
    törlésre a legrégebbieket. Az utolsó N ZIP érintetlen marad.
    """
    try:
        dirs, files = xbmcvfs.listdir(path)
    except Exception as exc:
        log("Telepítőcsomag-mappa nem olvasható: %s" % exc, xbmc.LOGWARNING)
        return [], 1

    items = []
    errors = 0

    for name in files:
        if not name.lower().endswith(".zip"):
            continue

        full = join(path, name)
        try:
            stat = xbmcvfs.Stat(full)
            size = stat.st_size()
            mtime_attr = getattr(stat, "st_mtime", None)
            if mtime_attr is None:
                raise RuntimeError("A fájl módosítási ideje nem olvasható.")
            mtime = mtime_attr() if callable(mtime_attr) else mtime_attr
            items.append((full, size, float(mtime)))
        except Exception as exc:
            errors += 1
            log("ZIP-adat nem olvasható, kihagyva: %s (%s)" % (full, exc),
                xbmc.LOGWARNING)

    items.sort(key=lambda item: item[2], reverse=True)
    keep_latest = max(0, min(50, int(keep_latest)))

    if errors:
        # Nem kockáztatunk részleges listából történő törlést.
        return [], errors

    return items[keep_latest:], 0


def remove_orphan_thumbnails():
    """Árva bélyegképek törlése újraellenőrzött, adatbázis-alapú listából."""
    try:
        candidates, total, scan_errors = find_orphan_thumbnails()
    except Exception as exc:
        log("Árva bélyegképek törlése biztonsági okból kihagyva: %s" % exc,
            xbmc.LOGWARNING)
        return 0, 0, 1, 0

    deleted = 0
    errors = scan_errors
    freed = 0

    for path, size, relative in candidates:
        try:
            if xbmcvfs.delete(path):
                deleted += 1
                freed += size
            else:
                errors += 1
        except Exception as exc:
            errors += 1
            log("Árva bélyegkép nem törölhető: %s (%s)" % (path, exc),
                xbmc.LOGWARNING)

    return deleted, 0, errors, freed


def remove_old_packages(path):
    """Telepítő ZIP-ek törlése a legutóbbi N csomag megtartásával."""
    keep = setting_int("keep_latest_packages", 3, 0, 50)
    candidates, errors = package_candidates(path, keep)

    if errors:
        return 0, 0, errors, 0

    deleted = 0
    freed = 0

    for full, size, mtime in candidates:
        try:
            if xbmcvfs.delete(full):
                deleted += 1
                freed += size
            else:
                errors += 1
        except Exception as exc:
            errors += 1
            log("Telepítő ZIP nem törölhető: %s (%s)" % (full, exc),
                xbmc.LOGWARNING)

    return deleted, 0, errors, freed


# ---------------------------------------------------------
# JELENTÉS
# ---------------------------------------------------------

def collect_report():
    home = translate("special://home")

    total_disk, free_disk = disk_info(home)
    total_ram, free_ram = ram_info()

    rows = []
    thumbnail_candidates = []

    total_bytes = 0
    total_files = 0
    total_dirs = 0
    total_errors = 0

    for path, label in targets():

        if label == "Telepítő ZIP-ek":
            candidates, errors = package_candidates(
                path,
                setting_int("keep_latest_packages", 3, 0, 50)
            )
            size = sum(item[1] for item in candidates)
            files = len(candidates)
            dirs = 0
        else:
            size, files, dirs, errors = scan_tree(path)

        rows.append((
            path,
            label,
            size,
            files,
            dirs,
            errors
        ))

        total_bytes += size
        total_files += files
        total_dirs += dirs
        total_errors += errors

    if setting_bool("clean_orphan_thumbnails", False):
        thumb_root = translate("special://thumbnails/")
        try:
            thumbnail_candidates, thumb_bytes, thumb_errors = find_orphan_thumbnails()
            rows.append((
                thumb_root,
                "Árva bélyegképek (adatbázis alapján)",
                thumb_bytes,
                len(thumbnail_candidates),
                0,
                thumb_errors
            ))
            total_bytes += thumb_bytes
            total_files += len(thumbnail_candidates)
            total_errors += thumb_errors
        except Exception as exc:
            log("Árva bélyegképek vizsgálata kihagyva: %s" % exc,
                xbmc.LOGWARNING)
            rows.append((
                thumb_root,
                "Árva bélyegképek – biztonsági okból kihagyva",
                0, 0, 0, 1
            ))
            total_errors += 1

    free_percent = (
        free_disk * 100.0 / total_disk
        if total_disk > 0 else 0
    )

    return {
        "home": home,
        "disk_total": total_disk,
        "disk_free": free_disk,
        "disk_free_percent": free_percent,
        "ram_total": total_ram,
        "ram_free": free_ram,
        "rows": rows,
        "thumbnail_candidates": thumbnail_candidates,
        "bytes": total_bytes,
        "files": total_files,
        "dirs": total_dirs,
        "errors": total_errors,
    }


# ---------------------------------------------------------
# TÁRHELYFIGYELÉSI BEÁLLÍTÁSOK
# ---------------------------------------------------------

def storage_settings():
    """A százalékos tárhelyfigyelési küszöb beolvasása."""

    min_percent = setting_int(
        "min_free_percent",
        10,
        1,
        50
    )

    return {
        "min_free_percent": min_percent,
    }


def storage_is_critical(data):
    """
    Kevés szabad tárhely ellenőrzése kizárólag százalék alapján.

    Hibás vagy hiányzó tárhelyadat esetén nem indít takarítást.
    """

    try:
        disk_total = int(data.get("disk_total", 0))
        free_bytes = int(data.get("disk_free", 0))

    except (TypeError, ValueError):
        return False

    if disk_total <= 0 or free_bytes < 0:
        log(
            "Érvénytelen tárhelyadat, ellenőrzés kihagyva.",
            xbmc.LOGWARNING
        )
        return False

    free_percent = free_bytes * 100.0 / disk_total
    min_percent = storage_settings()["min_free_percent"]

    return free_percent < min_percent


def storage_status(data):
    settings = storage_settings()

    free_bytes = data.get("disk_free", 0)
    free_percent = data.get("disk_free_percent", 0)

    return (
        "Szabad tárhely: %s (%.1f%%)\n"
        "Beállított minimum: %d%%"
        % (
            human(free_bytes),
            free_percent,
            settings["min_free_percent"]
        )
    )


# ---------------------------------------------------------
# ---------------------------------------------------------
# JELENTÉS FORMÁZÁSA
# ---------------------------------------------------------

def make_report(data, mode="SZIMULÁCIÓ"):

    lines = [
        "KODI TAKARÍTÓ " + VERSION + "  |  " + mode,
        "=" * 54,

        "TÁRHELY összesen : "
        + human(data["disk_total"]),

        "TÁRHELY szabad   : "
        + human(data["disk_free"]),

        "SZABAD TÁRHELY   : %.1f%%"
        % data["disk_free_percent"],

        "RAM összesen     : "
        + human(data["ram_total"]),

        "RAM elérhető     : "
        + human(data["ram_free"]),

        "-" * 54,
        "TÁRHELYFIGYELÉSI BEÁLLÍTÁSOK:",
        storage_status(data),

        "-" * 54,
        "VIZSGÁLT / TAKARÍTHATÓ TERÜLETEK:",
        "A telepítő ZIP-ek közül a legutóbbi %d darab megmarad."
        % setting_int("keep_latest_packages", 3, 0, 50),
    ]

    for path, label, size, files, dirs, errors in data["rows"]:

        lines.extend([
            label + ": " + human(size),

            "  Fájl: %d | Mappa: %d | Vizsgálati hiba: %d"
            % (files, dirs, errors),

            "  " + path,
        ])

    lines.extend([
        "-" * 54,

        "ÖSSZESEN: " + human(data["bytes"]),

        "Fájlok: %d | Mappák: %d | Hibák: %d"
        % (
            data["files"],
            data["dirs"],
            data["errors"]
        ),

        "",
        "BIZTONSÁGI KORLÁTOK:",

        "- A Kodi temp mappáját nem töröljük.",
        "- A commoncache.db adatbázishoz nem nyúlunk.",
        "- A Textures13.db adatbázist kizárólag olvassuk, soha nem módosítjuk.",
        "- A teljes bélyegkép-cache törlése le van tiltva.",
        "- Árva bélyegképek csak külön engedéllyel és DB-ellenőrzéssel törölhetők.",
        "- Ha a DB-hivatkozások nem egyeztethetők, a bélyegképtörlés elmarad.",
        "- A legutóbbi beállított számú telepítő ZIP megmarad.",
        "- Az addon_data mappát nem töröljük.",
        "- Beállítások, addonok és engedélyek érintetlenek.",
        "- Ez a jelentés önmagában nem törölt semmit.",
    ])

    return "\n".join(lines)


def history_path():
    profile = translate(ADDON.getAddonInfo("profile"))
    xbmcvfs.mkdirs(profile)
    return join(profile, "cleanup_history.log")


def append_history(message):
    try:
        with open(history_path(), "a", encoding="utf-8") as stream:
            stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            stream.write("[%s] %s\n" % (stamp, message.replace("\n", " | ")))
    except Exception as exc:
        log("Előzmény naplózása nem sikerült: %s" % exc, xbmc.LOGWARNING)


def read_history():
    try:
        with open(history_path(), "r", encoding="utf-8") as stream:
            lines = stream.readlines()
        return "".join(lines[-30:]).strip() or "Még nincs takarítási előzmény."
    except Exception:
        return "Még nincs takarítási előzmény."


# ---------------------------------------------------------
# KARBANTARTÁS
# ---------------------------------------------------------

def run_cleanup(
    silent=False,
    allow_delete=False,
    source="kézi indítás"
):

    started = time.time()

    log(
        "Karbantartás indul; forrás=%s" % source
    )

    data = collect_report()

    report = make_report(data)

    log(
        "Vizsgált terület: %s, %d fájl, %d mappa, %d hiba"
        % (
            human(data["bytes"]),
            data["files"],
            data["dirs"],
            data["errors"]
        )
    )

    # Szimulációs mód.
    if not allow_delete:

        log(
            "Biztonsági mód: csak szimuláció, törlés nem történt."
        )

        if not silent:
            xbmcgui.Dialog().textviewer(
                "Kodi Takarító – Szimuláció",
                report
            )

        return data

    # Közvetlen kézi indítás esetén jóváhagyás szükséges.
    if not silent:

        approved = xbmcgui.Dialog().yesno(
            "Kodi Takarító – Jóváhagyás",

            "A kiválasztott cache-területeken kb. %s adat található.\n\n"
            "A Kodi temp és az adatbázisok érintetlenek maradnak.\n\n"
            "Elindítod a takarítást?"
            % human(data["bytes"]),

            nolabel="Mégse",
            yeslabel="Takarítás"
        )

        if not approved:

            log(
                "A felhasználó megszakította a takarítást."
            )

            return data

    deleted_files = 0
    deleted_dirs = 0
    errors = 0
    freed = 0

    # Csak az engedélyezett, külön ellenőrzött takarítási eljárások futnak.
    for path, label, size, files, dirs, scan_errors in data["rows"]:

        if not files:
            continue

        log("Törlés indul: %s" % label)

        if label == "Telepítő ZIP-ek":
            f, d, e, b = remove_old_packages(path)
        elif label == "Árva bélyegképek (adatbázis alapján)":
            f, d, e, b = remove_orphan_thumbnails()
        else:
            # Ismeretlen célpont esetén biztonságosan kihagyjuk.
            log("Ismeretlen takarítási célpont kihagyva: %s" % label,
                xbmc.LOGWARNING)
            continue

        deleted_files += f
        deleted_dirs += d
        errors += e
        freed += b

    after_total, after_free = disk_info(data["home"])

    elapsed = time.time() - started

    final = (
        "Takarítás kész.\n"
        "Törölt fájlok: %d\n"
        "Törölt mappák: %d\n"
        "Hibák: %d\n"
        "Becsült felszabadítás: %s\n"
        "Tényleges szabad tárhelynövekedés: %s\n"
        "Idő: %.1f mp"
        % (
            deleted_files,
            deleted_dirs,
            errors,
            human(freed),
            human(max(0, after_free - data["disk_free"])),
            elapsed
        )
    )

    log(final.replace("\n", " | "))
    append_history("Forrás: %s; %s" % (source, final))

    if not silent:

        xbmcgui.Dialog().textviewer(
            "Kodi Takarító – Eredmény",
            final
        )

    # Törlés után friss tárhelyjelentés.
    return collect_report()


# ---------------------------------------------------------
# DASHBOARD
# ---------------------------------------------------------

class Dashboard(xbmcgui.WindowDialog):

    def __init__(self, data):

        super(Dashboard, self).__init__()

        self.data = data
        self.ids = {}
        self._controls = []

        self.W = self.getWidth() or 1280
        self.H = self.getHeight() or 720

        self.pw = min(1080, self.W - 48)
        self.ph = min(640, self.H - 36)

        self.px = int((self.W - self.pw) / 2)
        self.py = int((self.H - self.ph) / 2)

        self._make_textures()
        self._draw()

    def _png(self, path, rgba):

        def chunk(kind, payload):
            return (
                struct.pack(">I", len(payload))
                + kind
                + payload
                + struct.pack(
                    ">I",
                    zlib.crc32(kind + payload) & 0xffffffff
                )
            )

        row = b"\x00" + struct.pack("4B", *rgba) * 8
        raw = row * 8

        png = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(
                b"IHDR",
                struct.pack(
                    ">IIBBBBB",
                    8, 8, 8, 6, 0, 0, 0
                )
            )
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b"")
        )

        with open(path, "wb") as stream:
            stream.write(png)

    def _make_textures(self):

        profile = translate(
            ADDON.getAddonInfo("profile")
        )

        xbmcvfs.mkdirs(profile)

        self.bg_path = join(
            profile,
            "dashboard_bg.png"
        )

        self.card_path = join(
            profile,
            "dashboard_card.png"
        )

        self.header_path = join(
            profile,
            "dashboard_header.png"
        )

        self.button_path = join(
            profile,
            "dashboard_button.png"
        )

        self.focus_button_path = join(
            profile,
            "dashboard_button_focus.png"
        )

        self._png(
            self.bg_path,
            (8, 15, 25, 248)
        )

        self._png(
            self.card_path,
            (17, 31, 44, 255)
        )

        self._png(
            self.header_path,
            (0, 115, 145, 255)
        )

        self._png(
            self.button_path,
            (22, 48, 65, 255)
        )

        self._png(
            self.focus_button_path,
            (0, 125, 160, 255)
        )

    def _add_control(self, control):

        self.addControl(control)
        self._controls.append(control)

        return control

    def _image(self, x, y, w, h, path):

        return self._add_control(
            xbmcgui.ControlImage(
                x, y, w, h, path
            )
        )

    def _label(
        self,
        x,
        y,
        w,
        h,
        value,
        size="font13",
        color="0xFFFFFFFF"
    ):

        return self._add_control(
            xbmcgui.ControlLabel(
                x,
                y,
                w,
                h,
                value,
                font=size,
                textColor=color
            )
        )

    def _button(
        self,
        x,
        y,
        w,
        h,
        label,
        control_id
    ):

        control = xbmcgui.ControlButton(
            x,
            y,
            w,
            h,
            label,

            focusTexture=self.focus_button_path,
            noFocusTexture=self.button_path,

            textColor="0xFFFFFFFF",
            focusedColor="0xFFFFFFFF",
            disabledColor="0xFF778899",

            font="font14"
        )

        self._add_control(control)

        self.ids[control_id] = control.getId()

        return control

    def _redraw(self):

        old_controls = list(
            reversed(self._controls)
        )

        self._controls = []
        self.ids = {}

        for control in old_controls:

            try:
                self.removeControl(control)

            except Exception as exc:
                log(
                    "Vezérlő eltávolítási hiba: %s" % exc,
                    xbmc.LOGWARNING
                )

        self._draw()

    def _draw(self):

        x = self.px
        y = self.py
        w = self.pw

        self._image(
            x, y, w, self.ph, self.bg_path
        )

        self._image(
            x, y, w, 62, self.header_path
        )

        self._label(
            x + 28,
            y + 10,
            w - 56,
            42,
            "KODI TAKARÍTÓ  /  RENDSZERFELÜGYELET",
            "font20"
        )

        self._label(
            x + 28,
            y + 72,
            w - 56,
            28,
            "BIZTONSÁGOS SZIMULÁCIÓ  •  TÖRLÉS CSAK JÓVÁHAGYÁSSAL",
            "font13",
            "0xFF75DDF4"
        )

        gap = 16
        card_y = y + 112
        card_h = 112

        card_w = int(
            (w - 56 - gap) / 2
        )

        self._image(
            x + 28,
            card_y,
            card_w,
            card_h,
            self.card_path
        )

        self._image(
            x + 28 + card_w + gap,
            card_y,
            card_w,
            card_h,
            self.card_path
        )

        self._label(
            x + 48,
            card_y + 12,
            card_w - 40,
            24,
            "TÁRHELY",
            "font13",
            "0xFF8FAFC2"
        )

        self._label(
            x + 48,
            card_y + 38,
            card_w - 40,
            40,
            human(self.data["disk_free"]),
            "font24",
            "0xFF58D68D"
        )

        self._label(
            x + 48,
            card_y + 78,
            card_w - 40,
            22,
            "%.1f%% szabad / %s összesen"
            % (
                self.data["disk_free_percent"],
                human(self.data["disk_total"])
            ),
            "font12"
        )

        rx = x + 28 + card_w + gap

        self._label(
            rx + 20,
            card_y + 12,
            card_w - 40,
            24,
            "RENDSZERMEMÓRIA",
            "font13",
            "0xFF8FAFC2"
        )

        self._label(
            rx + 20,
            card_y + 38,
            card_w - 40,
            40,
            human(self.data["ram_free"]),
            "font24",
            "0xFF55C9F3"
        )

        self._label(
            rx + 20,
            card_y + 78,
            card_w - 40,
            22,
            "elérhető / %s összesen"
            % human(self.data["ram_total"]),
            "font12"
        )

        section_y = card_y + card_h + 18

        self._label(
            x + 28,
            section_y,
            w - 56,
            28,
            "VIZSGÁLT TERÜLETEK",
            "font16",
            "0xFF75DDF4"
        )

        row_y = section_y + 36

        for index, row in enumerate(self.data["rows"]):

            path, label, size, files, dirs, errors = row

            col = index % 2
            line = index // 2

            cx = x + 28 + col * (card_w + gap)
            cy = row_y + line * 76

            self._image(
                cx,
                cy,
                card_w,
                66,
                self.card_path
            )

            self._label(
                cx + 16,
                cy + 6,
                card_w - 32,
                24,
                label,
                "font14"
            )

            detail = (
                "%s | %d fájl | %d mappa | %d hiba"
                % (
                    human(size),
                    files,
                    dirs,
                    errors
                )
            )

            self._label(
                cx + 16,
                cy + 32,
                card_w - 32,
                24,
                detail,
                "font12",
                "0xFFB7C8D4"
            )

        total_y = (
            row_y
            + ((len(self.data["rows"]) + 1) // 2) * 76
            + 4
        )

        self._label(
            x + 28,
            total_y,
            w - 56,
            28,
            "ÖSSZESEN: %s | %d fájl | %d mappa | %d hiba"
            % (
                human(self.data["bytes"]),
                self.data["files"],
                self.data["dirs"],
                self.data["errors"]
            ),
            "font14"
        )

        note_y = min(
            y + self.ph - 102,
            total_y + 34
        )

        settings = storage_settings()

        self._label(
            x + 28,
            note_y,
            w - 56,
            22,
            "Szabad tárhely figyelési küszöb: %d%%"
            % settings["min_free_percent"],
            "font12",
            "0xFFFFD27A"
        )

        bw = int(
            (w - 84) / 2
        )

        bh = 44
        gap_x = 16
        gap_y = 8

        by = (
            y + self.ph
            - (2 * bh + gap_y + 24)
        )

        positions = {
            1101: (x + 28, by),
            1102: (x + 28 + bw + gap_x, by),
            1103: (x + 28, by + bh + gap_y),
            1104: (
                x + 28 + bw + gap_x,
                by + bh + gap_y
            ),
        }

        labels = {
            1101: "ÚJRAELLENŐRZÉS",
            1102: "RÉSZLETES NAPLÓ",
            1103: "TAKARÍTÁS INDÍTÁSA",
            1104: "BEZÁRÁS",
        }

        for cid in (1101, 1102, 1103, 1104):

            bx, button_y = positions[cid]

            self._button(
                bx,
                button_y,
                bw,
                bh,
                labels[cid],
                cid
            )

        c1, c2, c3, c4 = [
            self.getControl(self.ids[i])
            for i in (1101, 1102, 1103, 1104)
        ]

        c1.setNavigation(c1, c3, c1, c2)
        c2.setNavigation(c2, c4, c1, c2)
        c3.setNavigation(c1, c3, c3, c4)
        c4.setNavigation(c2, c4, c3, c4)

        self.setFocus(c1)

    # -----------------------------------------------------
    # DASHBOARD ESEMÉNYEK
    # -----------------------------------------------------

    def _dispatch_click(self, control_id):

        now = time.time()

        if (
            getattr(self, "_last_dispatch_id", None)
            == control_id
            and now - getattr(
                self,
                "_last_dispatch_time",
                0
            ) < 0.6
        ):
            return

        self._last_dispatch_id = control_id
        self._last_dispatch_time = now

        if control_id == self.ids.get(1101):

            try:
                self.data = collect_report()
                self._redraw()

            except Exception as exc:

                log(
                    "Újraellenőrzés sikertelen: %s" % exc,
                    xbmc.LOGERROR
                )

                xbmcgui.Dialog().ok(
                    "Kodi Takarító – Hiba",
                    str(exc)
                )

        elif control_id == self.ids.get(1102):

            xbmcgui.Dialog().textviewer(
                "Kodi Takarító – Részletes napló",
                make_report(self.data)
                + "\n\n--- UTOLSÓ TAKARÍTÁSI ELŐZMÉNYEK ---\n"
                + read_history()
            )

        elif control_id == self.ids.get(1103):

            try:

                xbmcgui.Dialog().textviewer(
                    "Kodi Takarító – Takarítás előnézete",
                    make_report(self.data, "ELŐNÉZET")
                )

                approved = xbmcgui.Dialog().yesno(
                    "Kodi Takarító – Takarítás",

                    "A kijelölt cache-területeken kb. %s adat található.\n\n"
                    "A Kodi temp és adatbázisok érintetlenek maradnak.\n\n"
                    "Biztosan folytatod?"
                    % human(self.data["bytes"]),

                    nolabel="Mégse",
                    yeslabel="Takarítás"
                )

                if approved:

                    self.data = run_cleanup(
                        silent=True,
                        allow_delete=True,
                        source="dashboard"
                    )

                    self._redraw()

            except Exception as exc:

                log(
                    "Dashboard takarítási hiba: %s" % exc,
                    xbmc.LOGERROR
                )

                xbmcgui.Dialog().ok(
                    "Kodi Takarító – Takarítási hiba",
                    str(exc)
                )

        elif control_id == self.ids.get(1104):

            self.close()

    def onClick(self, control_id):

        try:
            cid = int(control_id)

        except (TypeError, ValueError):
            return

        self._dispatch_click(cid)

    def onControl(self, control):

        try:
            log(
                "onControl esemény: %s" % control.getId()
            )

        except Exception:
            pass

    def onFocus(self, control_id):

        log(
            "Fókusz: control_id=%s" % control_id
        )

    def onAction(self, action):

        try:
            action_id = action.getId()

        except Exception:
            return

        if action_id == 7:

            try:
                focused_id = self.getFocusId()

                if focused_id in self.ids.values():
                    self._dispatch_click(focused_id)

            except Exception as exc:

                log(
                    "OK/Select feldolgozási hiba: %s" % exc,
                    xbmc.LOGWARNING
                )

        elif action_id in (9, 10, 92, 110):

            self.close()


# ---------------------------------------------------------
# INDÍTÁS
# ---------------------------------------------------------

def main():

    # 2.0: új dashboard; hiba esetén a régi felület marad tartaléknak
    try:
        import lrc_ui
        lrc_ui.run()
        return
    except Exception as exc:
        log("Az új dashboard nem indult el, régi felület: %s" % exc, xbmc.LOGERROR)

    data = collect_report()

    log(
        "Dashboard megnyitása: %s, %d fájl, %d mappa, %d hiba"
        % (
            human(data["bytes"]),
            data["files"],
            data["dirs"],
            data["errors"]
        )
    )

    window = Dashboard(data)

    window.doModal()

    del window


if __name__ == "__main__":

    try:
        main()

    except Exception as exc:

        log(
            "VÉGZETES HIBA: %s" % exc,
            xbmc.LOGERROR
        )

        try:
            xbmcgui.Dialog().ok(
                "Kodi Takarító – Hiba",
                str(exc)
            )

        except Exception:
            pass
