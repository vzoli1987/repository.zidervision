# -*- coding: utf-8 -*-
"""Kodi Takarító 2.0 – rendszeradatok, memóriaelőzmények és a kiegészítő takarítási célpontjai.

Ez a modul nem rajzol: a dashboard (lrc_ui.py) és a háttérszolgáltatás (service.py) is ezt használja.
Minden törlési művelet szándékosan szűk körű: csak a FLiX cache.db sorai, a Kodi naplói és a
bélyegkép-cache legrégebbi fájljai (az adatbázis-sorukkal együtt) kerülhetnek törlésre.
"""

import json
import os
import sqlite3
import time

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

ADDON = xbmcaddon.Addon()
TAG = "LowRamCleaner: "
FLIX_ID = "plugin.video.flixvision"
HISTORY_LEN = 240            # 240 minta x 30 mp = 2 óra
SAMPLE_SECONDS = 30
HOME_PROP = "lrc.mem_history"

try:
    translate = xbmcvfs.translatePath
except AttributeError:  # Kodi 18
    translate = xbmc.translatePath


def log(message, level=xbmc.LOGINFO):
    xbmc.log(TAG + str(message), level)


def human(size):
    size = float(max(0, size or 0))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return ("%d %s" % (size, unit)) if unit == "B" else ("%.1f %s" % (size, unit))
        size /= 1024.0


def get_setting(key, default=""):
    try:
        value = ADDON.getSetting(key)
        return value if value != "" else str(default)
    except Exception:  # noqa: BLE001
        return str(default)


def setting_bool(key, default=False):
    return get_setting(key, "true" if default else "false").lower() == "true"


def setting_int(key, default, minimum=None, maximum=None):
    try:
        value = int(float(get_setting(key, default)))
    except (TypeError, ValueError):
        value = int(default)
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


# ---------------------------------------------------------------- rendszeradatok
def meminfo():
    """A /proc/meminfo főbb értékei bájtban (üres szótár, ha nem olvasható)."""
    values = {}
    try:
        with open("/proc/meminfo", "r") as stream:
            for line in stream:
                if ":" in line:
                    key, val = line.split(":", 1)
                    parts = val.strip().split()
                    if parts:
                        values[key] = int(parts[0]) * 1024
    except Exception as exc:  # noqa: BLE001
        log("A /proc/meminfo nem olvasható: %s" % exc, xbmc.LOGWARNING)
        return {}
    total = values.get("MemTotal", 0)
    avail = values.get("MemAvailable", values.get("MemFree", 0))
    swap_total = values.get("SwapTotal", 0)
    swap_used = max(0, swap_total - values.get("SwapFree", 0))
    return {
        "total": total, "avail": avail, "free": values.get("MemFree", 0),
        "cached": values.get("Cached", 0), "swap_total": swap_total, "swap_used": swap_used,
        "used": max(0, total - avail), "slab": values.get("Slab", 0),
    }


def self_memory():
    """A Kodi saját folyamatának memóriája: (RSS, swapelt rész) bájtban."""
    rss = swap = 0
    try:
        with open("/proc/self/status", "r") as stream:
            for line in stream:
                if line.startswith("VmRSS:"):
                    rss = int(line.split()[1]) * 1024
                elif line.startswith("VmSwap:"):
                    swap = int(line.split()[1]) * 1024
    except Exception:  # noqa: BLE001
        pass
    return rss, swap


def disk_info(path):
    try:
        st = os.statvfs(path)
        return st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
    except Exception as exc:  # noqa: BLE001
        log("Tárhelyadat nem olvasható (%s): %s" % (path, exc), xbmc.LOGWARNING)
        return 0, 0


def read_loadavg():
    try:
        with open("/proc/loadavg", "r") as stream:
            return float(stream.read().split()[0])
    except Exception:  # noqa: BLE001
        return 0.0


def memory_level(avail, total):
    """'ok' | 'warn' | 'crit' a szabadon felhasználható RAM alapján."""
    if total <= 0:
        return "ok"
    warn_mb = setting_int("low_ram_mb", 150, 50, 600)
    crit_mb = max(40, int(warn_mb * 0.6))
    mb = avail / 1048576.0
    if mb < crit_mb:
        return "crit"
    if mb < warn_mb:
        return "warn"
    return "ok"


# ---------------------------------------------------------------- memóriaelőzmények
def make_sample():
    mem = meminfo()
    rss, _swap = self_memory()
    if not mem:
        return None
    return [int(time.time()), int(mem["avail"]), int(mem["swap_used"]), int(rss)]


def _history_path():
    profile = translate(ADDON.getAddonInfo("profile"))
    xbmcvfs.mkdirs(profile)
    return os.path.join(profile, "mem_history.json")


def read_history():
    """[[ts, avail, swap_used, kodi_rss], ...] – elsődlegesen a Kodi ablaktulajdonságából, tartalékként fájlból."""
    try:
        raw = xbmcgui.Window(10000).getProperty(HOME_PROP)
        if raw:
            data = json.loads(raw)
            if isinstance(data, list):
                return data
    except Exception:  # noqa: BLE001
        pass
    try:
        with open(_history_path(), "r") as stream:
            data = json.load(stream)
        return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


def write_history(samples, to_disk=False):
    samples = samples[-HISTORY_LEN:]
    try:
        xbmcgui.Window(10000).setProperty(HOME_PROP, json.dumps(samples))
    except Exception:  # noqa: BLE001
        pass
    if to_disk:
        try:
            with open(_history_path(), "w") as stream:
                json.dump(samples, stream)
        except Exception as exc:  # noqa: BLE001
            log("Az előzmények nem menthetők: %s" % exc, xbmc.LOGWARNING)


def history_stats(samples):
    """(min, átlag, max szabad RAM bájtban) vagy (0, 0, 0)."""
    values = [s[1] for s in samples if len(s) > 1 and s[1] > 0]
    if not values:
        return 0, 0, 0
    return min(values), sum(values) // len(values), max(values)


# ---------------------------------------------------------------- FLiX cache
def flix_db_path():
    return translate("special://profile/addon_data/%s/cache.db" % FLIX_ID)


def flix_cache_stats():
    """{'exists', 'file', 'rows', 'bytes', 'old_rows', 'old_bytes'} – olvasás, a DB-hez nem nyúl."""
    path = flix_db_path()
    out = {"exists": False, "file": 0, "rows": 0, "bytes": 0, "old_rows": 0, "old_bytes": 0, "max_mb": 0}
    if not os.path.isfile(path):
        return out
    out["exists"] = True
    try:
        out["file"] = os.path.getsize(path)
    except OSError:
        pass
    try:
        out["max_mb"] = int(xbmcaddon.Addon(FLIX_ID).getSetting("cache_max_mb") or 0)
    except Exception:  # noqa: BLE001
        pass
    db = None
    try:
        db = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=5)
        out["rows"], out["bytes"] = db.execute("SELECT COUNT(*), COALESCE(SUM(size),0) FROM kv").fetchone()
        limit = int(time.time()) - setting_int("flix_cache_days", 7, 1, 30) * 86400
        out["old_rows"], out["old_bytes"] = db.execute(
            "SELECT COUNT(*), COALESCE(SUM(size),0) FROM kv WHERE created < ?", (limit,)).fetchone()
    except Exception as exc:  # noqa: BLE001
        log("A FLiX cache nem vizsgálható: %s" % exc, xbmc.LOGWARNING)
    finally:
        if db is not None:
            db.close()
    return out


def flix_cache_clear(only_old=True):
    """(törölt sorok, felszabadított bájt, hiba). A FLiX saját táblájából töröl, a fájlt nem."""
    path = flix_db_path()
    if not os.path.isfile(path):
        return 0, 0, 0
    before = os.path.getsize(path)
    db = None
    try:
        db = sqlite3.connect(path, timeout=10)
        if only_old:
            limit = int(time.time()) - setting_int("flix_cache_days", 7, 1, 30) * 86400
            count = db.execute("DELETE FROM kv WHERE created < ?", (limit,)).rowcount
        else:
            count = db.execute("DELETE FROM kv").rowcount
        db.commit()
        if count > 50:
            db.execute("VACUUM")
        db.close()
        db = None
        return count, max(0, before - os.path.getsize(path)), 0
    except Exception as exc:  # noqa: BLE001
        log("A FLiX cache törlése nem sikerült: %s" % exc, xbmc.LOGWARNING)
        return 0, 0, 1
    finally:
        if db is not None:
            db.close()


# ---------------------------------------------------------------- naplók és ideiglenes fájlok
_LOG_PATTERNS = ("kodi.old.log", "kodi_crashlog", ".dmp", ".stacktrace", "kodi.old.log.")


def junk_files():
    """[(út, méret)] – régi naplók/crashlogok a log mappában és az archive_cache a temp-ben. A kodi.log marad."""
    items = []
    roots, seen_roots = [], set()
    for root in (translate("special://logpath/"), translate("special://temp/")):
        real = os.path.realpath(root)
        if os.path.isdir(root) and real not in seen_roots:
            seen_roots.add(real)
            roots.append(root)
    for root in roots:
        for name in os.listdir(root):
            full = os.path.join(root, name)
            if not os.path.isfile(full):
                continue
            low = name.lower()
            if low == "kodi.log":
                continue
            if any(p in low for p in _LOG_PATTERNS) or (low.startswith("kodi") and low.endswith(".log")):
                try:
                    items.append((full, os.path.getsize(full)))
                except OSError:
                    pass
    arch = os.path.join(translate("special://temp/"), "archive_cache")
    if os.path.isdir(arch):
        for base, _dirs, files in os.walk(arch):
            for name in files:
                full = os.path.join(base, name)
                try:
                    items.append((full, os.path.getsize(full)))
                except OSError:
                    pass
    return items


def clean_junk():
    deleted = errors = freed = 0
    for path, size in junk_files():
        try:
            os.remove(path)
            deleted += 1
            freed += size
        except OSError as exc:
            errors += 1
            log("Fájl nem törölhető: %s (%s)" % (path, exc), xbmc.LOGWARNING)
    return deleted, errors, freed


# ---------------------------------------------------------------- bélyegkép-cache méretkorlát
def thumbnails_usage():
    """(összméret, fájlok száma, [(út, méret, mtime)])"""
    root = translate("special://thumbnails/")
    files = []
    total = 0
    if os.path.isdir(root):
        for base, _dirs, names in os.walk(root):
            for name in names:
                full = os.path.join(base, name)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                files.append((full, st.st_size, st.st_mtime))
                total += st.st_size
    return total, len(files), files


def thumbnail_cap_candidates():
    """A legrégebbi fájlok, amelyek törlésével a mappa a korlát 80%-a alá kerül (üres, ha nincs túllépés)."""
    cap_mb = setting_int("thumb_cap_mb", 0, 0, 2000)
    if cap_mb <= 0:
        return [], 0, 0
    total, _count, files = thumbnails_usage()
    cap = cap_mb * 1048576
    if total <= cap:
        return [], 0, total
    target = int(cap * 0.8)
    files.sort(key=lambda item: item[2])
    picked, removed = [], 0
    for item in files:
        if total - removed <= target:
            break
        picked.append(item)
        removed += item[1]
    return picked, removed, total


def clean_thumbnail_cap():
    """Törli a kijelölt régi bélyegképeket a Textures13.db soraikkal együtt; DB-hiba esetén nem töröl fájlt."""
    picked, _removed, _total = thumbnail_cap_candidates()
    if not picked:
        return 0, 0, 0
    root = translate("special://thumbnails/").replace("\\", "/").rstrip("/") + "/"
    rels = []
    for path, _size, _mt in picked:
        norm = path.replace("\\", "/")
        rels.append(norm[len(root):] if norm.startswith(root) else norm)
    db_path = translate("special://database/Textures13.db")
    db = None
    try:
        db = sqlite3.connect(db_path, timeout=6)
        cols = [r[1] for r in db.execute("PRAGMA table_info(texture)").fetchall()]
        if "cachedurl" not in cols:
            raise RuntimeError("ismeretlen Textures13.db séma")
        for i in range(0, len(rels), 400):
            chunk = rels[i:i + 400]
            db.execute("DELETE FROM texture WHERE cachedurl IN (%s)" % ",".join("?" * len(chunk)), chunk)
        db.commit()
    except Exception as exc:  # noqa: BLE001
        log("A bélyegkép-adatbázis nem módosítható, a fájlok megmaradnak: %s" % exc, xbmc.LOGWARNING)
        return 0, 1, 0
    finally:
        if db is not None:
            db.close()
    deleted = errors = freed = 0
    for path, size, _mt in picked:
        try:
            os.remove(path)
            deleted += 1
            freed += size
        except OSError:
            errors += 1
    return deleted, errors, freed


# ---------------------------------------------------------------- FLiX gyenge eszköz mód
def flix_low_end():
    try:
        return xbmcaddon.Addon(FLIX_ID).getSetting("low_end").lower() == "true"
    except Exception:  # noqa: BLE001
        return None            # a FLiX nincs telepítve


def set_flix_low_end(value):
    try:
        xbmcaddon.Addon(FLIX_ID).setSetting("low_end", "true" if value else "false")
        return True
    except Exception as exc:  # noqa: BLE001
        log("A FLiX Gyenge eszköz mód nem állítható: %s" % exc, xbmc.LOGWARNING)
        return False


# ---------------------------------------------------------------- előzmények a takarításról
def _clean_history_path():
    profile = translate(ADDON.getAddonInfo("profile"))
    xbmcvfs.mkdirs(profile)
    return os.path.join(profile, "clean_history.txt")


def append_clean_history(text):
    try:
        with open(_clean_history_path(), "a", encoding="utf-8") as stream:
            stream.write("%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M"), text))
    except Exception:  # noqa: BLE001
        pass


def read_clean_history(lines=8):
    try:
        with open(_clean_history_path(), "r", encoding="utf-8") as stream:
            return [line.rstrip("\n") for line in stream.readlines()[-lines:]]
    except Exception:  # noqa: BLE001
        return []
