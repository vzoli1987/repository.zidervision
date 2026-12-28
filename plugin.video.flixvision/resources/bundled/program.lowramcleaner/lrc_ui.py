# -*- coding: utf-8 -*-
"""Kodi Takarító 2.0 – részletgazdag, távirányítóbarát dashboard.

Elrendezés (1280x720-hoz igazítva, a tényleges ablakméretre skálázva):
  fejléc (színátmenet, állapotjelző)  ->  4 mérőkártya  ->  RAM-grafikon + takarítási célpontok
  ->  információs sáv  ->  2x4 gombrács.
"""

import os
import struct
import time
import zlib

import xbmc
import xbmcgui
import xbmcvfs

import lrc_core as core
from lrc_core import human, log

# --- paletta -----------------------------------------------------------------------------------------------
BG = (8, 13, 22, 252)
PANEL = (16, 26, 40, 255)
PANEL2 = (22, 35, 52, 255)
LINE = (38, 56, 78, 255)
TEAL = (0, 168, 190, 255)
OK = (52, 199, 120, 255)
WARN = (240, 176, 60, 255)
CRIT = (235, 87, 87, 255)
BLUE = (80, 150, 235, 255)
VIOLET = (150, 110, 230, 255)
BTN = (24, 44, 64, 255)
BTN_FOCUS = (0, 140, 172, 255)
BTN_DANGER = (96, 38, 44, 255)
BTN_DANGER_FOCUS = (200, 70, 80, 255)

C_TEXT = "0xFFFFFFFF"
C_MUTED = "0xFF8DA2B8"
C_DIM = "0xFF5E7389"
LEVEL_RGBA = {"ok": OK, "warn": WARN, "crit": CRIT}
LEVEL_HEX = {"ok": "0xFF34C778", "warn": "0xFFF0B03C", "crit": "0xFFEB5757"}
LEVEL_TEXT = {"ok": "RENDBEN", "warn": "FIGYELEM", "crit": "KRITIKUS"}

ALIGN_RIGHT = 1
ALIGN_CENTER = 6          # vízszintesen és függőlegesen középre


def _png(path, rgba):
    def chunk(kind, payload):
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff))
    raw = (b"\x00" + struct.pack("4B", *rgba) * 4) * 4
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    with open(path, "wb") as stream:
        stream.write(data)


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(4))


# --- adatgyűjtés -------------------------------------------------------------------------------------------
def collect():
    """Minden, amit a dashboard megjelenít (olvasás; törlés nincs)."""
    import default as legacy

    home = core.translate("special://home")
    d_total, d_free = core.disk_info(home)
    mem = core.meminfo()
    rss, rss_swap = core.self_memory()
    history = core.read_history()
    sample = core.make_sample()
    if sample and (not history or sample[0] - history[-1][0] >= 5):
        history = history + [sample]
    level = core.memory_level(mem.get("avail", 0), mem.get("total", 0)) if mem else "ok"

    rows = []
    fc = core.flix_cache_stats()
    if fc["exists"]:
        rows.append({"key": "flix", "name": "FLiX gyorsítótár", "bytes": fc["old_bytes"], "count": fc["old_rows"],
                     "detail": "%d sor összesen (%s) – a %d napnál régebbiek törölhetők" % (
                         fc["rows"], human(fc["bytes"]), core.setting_int("flix_cache_days", 7, 1, 30)),
                     "color": TEAL})
    junk = core.junk_files()
    rows.append({"key": "junk", "name": "Régi naplók és temp", "bytes": sum(s for _p, s in junk), "count": len(junk),
                 "detail": "kodi.old.log, crashlogok, archive_cache (a kodi.log marad)", "color": VIOLET})
    cands, cbytes, _cerr = [], 0, 0
    if core.setting_bool("include_packages", True):
        cands, _e = legacy.package_candidates(core.translate("special://home/addons/packages/"),
                                              core.setting_int("keep_latest_packages", 3, 0, 50))
        cbytes = sum(c[1] for c in cands)
        rows.append({"key": "packages", "name": "Telepítő ZIP-ek", "bytes": cbytes, "count": len(cands),
                     "detail": "a legutóbbi %d csomag megmarad" % core.setting_int("keep_latest_packages", 3, 0, 50),
                     "color": BLUE})
    t_total, t_count, _files = core.thumbnails_usage()
    picked, p_bytes, _tt = core.thumbnail_cap_candidates()
    cap = core.setting_int("thumb_cap_mb", 0, 0, 2000)
    rows.append({"key": "thumbs", "name": "Bélyegkép-cache", "bytes": p_bytes, "count": len(picked),
                 "detail": ("%d fájl, %s – korlát: %s" % (t_count, human(t_total), "%d MB" % cap if cap else "nincs"))
                 if t_count else "üres", "color": WARN})
    orphans = None
    if core.setting_bool("clean_orphan_thumbnails", False):
        try:
            oc, ob, _oe = legacy.find_orphan_thumbnails()
            orphans = (oc, ob)
            rows.append({"key": "orphans", "name": "Árva bélyegképek", "bytes": ob, "count": len(oc),
                         "detail": "az adatbázisban nem szereplő fájlok", "color": CRIT})
        except Exception as exc:  # noqa: BLE001
            log("Árva bélyegképek kihagyva: %s" % exc, xbmc.LOGWARNING)

    return {
        "home": home, "disk_total": d_total, "disk_free": d_free, "mem": mem, "rss": rss, "rss_swap": rss_swap,
        "history": history, "level": level, "rows": rows, "flix_low": core.flix_low_end(),
        "warn_mb": core.setting_int("low_ram_mb", 150, 50, 600), "load": core.read_loadavg(),
        "reclaim": sum(r["bytes"] for r in rows), "orphans": orphans,
        "auto_low": xbmc_prop("lrc.auto_low_end") == "1",
        "history_lines": core.read_clean_history(3),
    }


def xbmc_prop(name):
    try:
        return xbmcgui.Window(10000).getProperty(name)
    except Exception:  # noqa: BLE001
        return ""


def make_report(data):
    mem = data["mem"]
    lines = ["KODI TAKARÍTÓ – JELENTÉS", "=" * 40, ""]
    if mem:
        lines += ["RAM összesen: %s" % human(mem["total"]), "Szabadon felhasználható: %s (%s)" % (
            human(mem["avail"]), LEVEL_TEXT[data["level"]]), "Swap használat: %s / %s" % (
            human(mem["swap_used"]), human(mem["swap_total"])), "Kodi folyamat: %s (ebből swapelt: %s)" % (
            human(data["rss"]), human(data["rss_swap"])), ""]
    lines += ["Tárhely: %s szabad / %s" % (human(data["disk_free"]), human(data["disk_total"])), ""]
    lines.append("Takarítási célpontok:")
    for row in data["rows"]:
        lines.append("  • %s: %d elem, %s – %s" % (row["name"], row["count"], human(row["bytes"]), row["detail"]))
    lines += ["", "Összesen felszabadítható: %s" % human(data["reclaim"]), "",
              "Előzmények:"] + (["  " + x for x in core.read_clean_history(10)] or ["  (még nem volt takarítás)"])
    return "\n".join(lines)


# --- a takarítás végrehajtása ----------------------------------------------------------------------------------
def do_clean(keys, data):
    """Végrehajtja a kért célpontok takarítását; (törölt elemek, felszabadított bájt, hibák, részletsorok)."""
    import default as legacy
    deleted = errors = freed = 0
    notes = []
    for key in keys:
        if key == "flix":
            c, b, e = core.flix_cache_clear(only_old=True)
        elif key == "junk":
            c, e, b = core.clean_junk()
        elif key == "packages":
            c, _d, e, b = legacy.remove_old_packages(core.translate("special://home/addons/packages/"))
        elif key == "thumbs":
            c, e, b = core.clean_thumbnail_cap()
        elif key == "orphans":
            c, _d, e, b, = legacy.remove_orphan_thumbnails()
        else:
            continue
        deleted += c
        errors += e
        freed += b
        notes.append("%s: %d elem, %s%s" % (key, c, human(b), (", %d hiba" % e) if e else ""))
    core.append_clean_history("%d elem, %s felszabadítva%s" % (deleted, human(freed), (", %d hiba" % errors) if errors else ""))
    return deleted, freed, errors, notes


# --- az ablak ----------------------------------------------------------------------------------------------------
class Dashboard(xbmcgui.WindowDialog):

    def __init__(self, data):
        super(Dashboard, self).__init__()
        self.data = data
        self._controls = []
        self._tex = {}
        self.buttons = {}
        self._last = (None, 0)
        self.W = self.getWidth() or 1280
        self.H = self.getHeight() or 720
        self.sx = self.W / 1280.0
        self.sy = self.H / 720.0
        profile = core.translate(core.ADDON.getAddonInfo("profile"))
        self.tex_dir = os.path.join(profile, "tex2")
        xbmcvfs.mkdirs(self.tex_dir)
        self._draw()

    # ---- alap építőelemek (1280x720 koordinátákban)
    def _t(self, rgba):
        if rgba not in self._tex:
            path = os.path.join(self.tex_dir, "c%02x%02x%02x%02x.png" % rgba)
            if not os.path.isfile(path):
                _png(path, rgba)
            self._tex[rgba] = path
        return self._tex[rgba]

    def _add(self, control):
        self.addControl(control)
        self._controls.append(control)
        return control

    def _rect(self, x, y, w, h, rgba):
        if w <= 0 or h <= 0:
            return None
        return self._add(xbmcgui.ControlImage(int(x * self.sx), int(y * self.sy), max(1, int(w * self.sx)),
                                              max(1, int(h * self.sy)), self._t(rgba)))

    def _text(self, x, y, w, h, text, font="font13", color=C_TEXT, align=0):
        return self._add(xbmcgui.ControlLabel(int(x * self.sx), int(y * self.sy), int(w * self.sx), int(h * self.sy),
                                              text, font=font, textColor=color, alignment=align))

    def _bar(self, x, y, w, h, fraction, rgba):
        self._rect(x, y, w, h, LINE)
        fraction = max(0.0, min(1.0, fraction))
        self._rect(x, y, max(3, w * fraction) if fraction > 0 else 0, h, rgba)

    def _button(self, key, x, y, w, h, label, danger=False):
        control = xbmcgui.ControlButton(
            int(x * self.sx), int(y * self.sy), int(w * self.sx), int(h * self.sy), label,
            focusTexture=self._t(BTN_DANGER_FOCUS if danger else BTN_FOCUS),
            noFocusTexture=self._t(BTN_DANGER if danger else BTN),
            textColor=C_TEXT, focusedColor=C_TEXT, disabledColor=C_DIM, font="font13", alignment=ALIGN_CENTER)
        self._add(control)
        self.buttons[key] = control
        return control

    def _redraw(self):
        for control in reversed(self._controls):
            try:
                self.removeControl(control)
            except Exception as exc:  # noqa: BLE001
                log("Vezérlő eltávolítási hiba: %s" % exc, xbmc.LOGWARNING)
        self._controls = []
        self.buttons = {}
        self._draw()

    # ---- fő rajz
    def _draw(self):
        d = self.data
        mem = d["mem"] or {}
        level = d["level"]
        lcolor = LEVEL_RGBA[level]
        M = 28                                            # külső margó
        W = 1280

        self._rect(0, 0, 1280, 720, BG)
        # fejléc: függőleges színátmenet + alsó vonal
        for i in range(10):
            self._rect(0, i * 7, 1280, 7, _mix((0, 96, 120, 255), (10, 22, 36, 255), i / 9.0))
        self._rect(0, 70, 1280, 2, lcolor)
        self._rect(M, 16, 6, 40, TEAL)
        self._text(M + 18, 10, 560, 34, "[B]KODI TAKARÍTÓ[/B]  [COLOR %s]2.0[/COLOR]" % C_MUTED, "font30")
        build = xbmc.getInfoLabel("System.BuildVersion").split(" ")[0] or "Kodi"
        self._text(M + 18, 44, 760, 22, "Kodi %s  ·  %s  ·  terhelés: %.1f  ·  %s" % (
            build, time.strftime("%Y-%m-%d %H:%M"), d["load"], "FLiX telepítve" if d["flix_low"] is not None else "FLiX nincs"),
            "font12", C_MUTED)
        # állapotjelző pill
        self._rect(W - M - 250, 16, 250, 40, _mix(lcolor, BG, 0.7))
        self._rect(W - M - 250, 16, 6, 40, lcolor)
        self._text(W - M - 240, 16, 232, 40, "[B]RAM: %s[/B]" % LEVEL_TEXT[level], "font14", LEVEL_HEX[level], ALIGN_CENTER)

        # mérőkártyák
        cw, gap, cy, ch = (W - 2 * M - 3 * 14) / 4.0, 14, 86, 142
        total = mem.get("total", 0)
        avail = mem.get("avail", 0)
        used_frac = (total - avail) / float(total) if total else 0
        swap_total = mem.get("swap_total", 0)
        swap_used = mem.get("swap_used", 0)
        swap_frac = swap_used / float(swap_total) if swap_total else 0
        rss_frac = d["rss"] / float(total) if total else 0
        disk_used = 1 - (d["disk_free"] / float(d["disk_total"])) if d["disk_total"] else 0
        cards = [
            ("SZABAD RAM", "%d MB" % (avail // 1048576), "összesen %d MB · használt %d%%" % (total // 1048576, used_frac * 100),
             used_frac, lcolor, "figyelmeztetés %d MB alatt" % d["warn_mb"]),
            ("SWAP", "%d MB" % (swap_used // 1048576), "%d%% használt · összesen %d MB" % (swap_frac * 100, swap_total // 1048576),
             swap_frac, WARN if swap_frac > 0.4 else OK, "sok swap = a Kodi lassabb"),
            ("KODI FOLYAMAT", "%d MB" % (d["rss"] // 1048576), "a RAM %d%%-a · swapelt: %d MB" % (rss_frac * 100, d["rss_swap"] // 1048576),
             rss_frac, BLUE, "saját memóriahasználat"),
            ("TÁRHELY", "%.1f GB" % (d["disk_free"] / 1073741824.0), "szabad %.0f%% · összesen %.1f GB" % (
                100 - disk_used * 100, d["disk_total"] / 1073741824.0), disk_used,
             CRIT if disk_used > 0.9 else (WARN if disk_used > 0.75 else OK), "a Kodi adatmappa kötete"),
        ]
        for i, (title, big, sub, frac, rgba, note) in enumerate(cards):
            x = M + i * (cw + gap)
            self._rect(x, cy, cw, ch, PANEL)
            self._rect(x, cy, cw, 3, rgba)
            self._text(x + 14, cy + 10, cw - 28, 20, "[B]%s[/B]" % title, "font12", C_MUTED)
            self._text(x + 14, cy + 30, cw - 28, 44, "[B]%s[/B]" % big, "font30", C_TEXT)
            self._text(x + 14, cy + 76, cw - 28, 20, sub, "font12", C_MUTED)
            self._bar(x + 14, cy + 104, cw - 28, 9, frac, rgba)
            self._text(x + 14, cy + 117, cw - 28, 20, note, "font10", C_DIM)

        # RAM-grafikon (bal)
        gx, gy, gw, gh = M, 240, 700, 218
        self._rect(gx, gy, gw, gh, PANEL)
        self._rect(gx, gy, 3, gh, TEAL)
        self._text(gx + 16, gy + 8, 420, 22, "[B]SZABAD RAM[/B] – utolsó %s" % self._span_text(), "font13", C_TEXT)
        lo, avg, hi = core.history_stats(d["history"])
        self._text(gx + 16, gy + 8, gw - 32, 22, "min %d · átl. %d · max %d MB" % (lo // 1048576, avg // 1048576, hi // 1048576),
                   "font12", C_MUTED, ALIGN_RIGHT)
        px, py, pw, ph = gx + 56, gy + 40, gw - 76, gh - 78
        self._rect(px, py, pw, ph, PANEL2)
        samples = d["history"]
        vmax = max([hi, total * 0.35 if total else hi, 1]) if samples else (total or 1)
        vmax = max(vmax, d["warn_mb"] * 1048576 * 2)
        for g in range(5):                                   # vízszintes rácsvonalak és tengelyfeliratok
            yy = py + ph * g / 4.0
            self._rect(px, yy, pw, 1, LINE)
            self._text(gx + 6, yy - 9, 46, 18, "%d" % (vmax * (4 - g) / 4.0 / 1048576), "font10", C_DIM, ALIGN_RIGHT)
        cols = 100
        if samples:
            step = max(1, len(samples) / float(cols))
            bw = pw / float(cols)
            for c in range(cols):
                idx = int(c * step)
                if idx >= len(samples):
                    break
                chunk = samples[idx: int((c + 1) * step) or idx + 1] or [samples[idx]]
                val = min(s[1] for s in chunk)
                lv = core.memory_level(val, total)
                hgt = ph * min(1.0, val / float(vmax))
                self._rect(px + c * bw, py + ph - hgt, bw - 1, hgt, _mix(LEVEL_RGBA[lv], PANEL2, 0.15))
            sw = [s[2] for s in samples]
            if swap_total and sw:                            # swap-vonal pontokkal
                for c in range(0, cols, 2):
                    idx = min(len(samples) - 1, int(c * step))
                    frac = min(1.0, samples[idx][2] / float(max(swap_total, 1)))
                    self._rect(px + c * bw, py + ph * (1 - frac) - 1, max(2, bw * 1.6), 3, VIOLET)
        else:
            self._text(px, py + ph / 2 - 12, pw, 24, "Még nincs adat – a háttérszolgáltatás 30 mp-enként mér.", "font12", C_MUTED, ALIGN_CENTER)
        warn_y = py + ph * (1 - min(1.0, d["warn_mb"] * 1048576 / float(vmax)))
        self._rect(px, warn_y, pw, 2, WARN)
        self._text(px + pw - 220, warn_y - 20, 218, 18, "figyelmeztetési küszöb %d MB" % d["warn_mb"], "font10", "0xFFF0B03C", ALIGN_RIGHT)
        self._rect(gx + 16, gy + gh - 28, 12, 12, OK)
        self._text(gx + 34, gy + gh - 31, 90, 18, "rendben", "font10", C_MUTED)
        self._rect(gx + 110, gy + gh - 28, 12, 12, WARN)
        self._text(gx + 128, gy + gh - 31, 90, 18, "figyelem", "font10", C_MUTED)
        self._rect(gx + 204, gy + gh - 28, 12, 12, CRIT)
        self._text(gx + 222, gy + gh - 31, 90, 18, "kritikus", "font10", C_MUTED)
        self._rect(gx + 298, gy + gh - 24, 18, 4, VIOLET)
        self._text(gx + 322, gy + gh - 31, 160, 18, "swap használat", "font10", C_MUTED)

        # takarítási célpontok (jobb)
        tx, ty, tw, th = gx + gw + 14, gy, W - M - (gx + gw + 14), gh
        self._rect(tx, ty, tw, th, PANEL)
        self._rect(tx, ty, 3, th, WARN)
        self._text(tx + 16, ty + 8, tw - 32, 22, "[B]TAKARÍTÁSI CÉLPONTOK[/B]", "font13", C_TEXT)
        self._text(tx + 16, ty + 8, tw - 32, 22, "összesen %s" % human(d["reclaim"]), "font12", C_MUTED, ALIGN_RIGHT)
        rows = d["rows"]
        rh = min(38.0, (th - 44) / max(1, len(rows)))
        for i, row in enumerate(rows):
            yy = ty + 38 + i * rh
            self._rect(tx + 14, yy, tw - 28, rh - 4, PANEL2)
            self._rect(tx + 14, yy, 4, rh - 4, row["color"])
            self._text(tx + 26, yy + 1, tw - 140, 18, "[B]%s[/B]" % row["name"], "font12", C_TEXT)
            self._text(tx + 26, yy + 18, tw - 130, 16, row["detail"][:62], "font10", C_DIM)
            self._text(tx + 14, yy + 1, tw - 36, 18, "[B]%s[/B]" % human(row["bytes"]), "font12",
                       LEVEL_HEX["ok"] if row["bytes"] else C_DIM, ALIGN_RIGHT)
            self._text(tx + 14, yy + 18, tw - 36, 16, "%d elem" % row["count"], "font10", C_MUTED, ALIGN_RIGHT)

        # információs sáv
        iy, ih = 470, 70
        self._rect(M, iy, W - 2 * M, ih, PANEL)
        self._rect(M, iy, 3, ih, BLUE)
        low = d["flix_low"]
        if low is None:
            low_txt, low_col = "FLiX nincs telepítve", C_DIM
        else:
            low_txt = "BE%s" % (" (automatikusan)" if d["auto_low"] else "") if low else "KI"
            low_col = LEVEL_HEX["warn"] if low else LEVEL_HEX["ok"]
        self._text(M + 16, iy + 6, 560, 20, "[B]FLiX Gyenge eszköz mód:[/B]  [COLOR %s]%s[/COLOR]" % (low_col, low_txt), "font12", C_TEXT)
        auto = "automatikus váltás BE" if core.setting_bool("auto_low_end", True) else "automatikus váltás KI"
        self._text(M + 16, iy + 28, 560, 20, "%s  ·  bekapcsol %d MB alatt, kikapcsol %d MB felett" % (
            auto, d["warn_mb"], d["warn_mb"] + 80), "font10", C_MUTED)
        hist = d["history_lines"]
        self._text(M + 16, iy + 46, 560, 20, "Utolsó takarítás: " + (hist[-1][:80] if hist else "még nem volt"), "font10", C_DIM)
        self._text(M + 620, iy + 6, W - 2 * M - 640, 20, self._tip(), "font12", C_TEXT, ALIGN_RIGHT)
        self._text(M + 620, iy + 28, W - 2 * M - 640, 36, "Iránygombok: mozgás · OK: választás · Vissza: kilépés", "font10", C_DIM, ALIGN_RIGHT)

        # gombrács 2 x 4
        by, bh, bg = 556, 54, 12
        bw = (W - 2 * M - 3 * bg) / 4.0
        spec = [
            [("refresh", "Újraellenőrzés", False), ("clean_all", "Takarítás – minden cél", False),
             ("flix_all", "FLiX cache teljes törlése", True), ("junk", "Naplók és temp törlése", False)],
            [("thumbs", "Bélyegkép-korlát alkalmazása", False), ("lowend", "Gyenge eszköz mód váltása", False),
             ("report", "Részletes jelentés", False), ("close", "Bezárás", False)],
        ]
        grid = []
        for r, line in enumerate(spec):
            row_buttons = []
            for c, (key, label, danger) in enumerate(line):
                row_buttons.append(self._button(key, M + c * (bw + bg), by + r * (bh + bg), bw, bh, label, danger))
            grid.append(row_buttons)
        for r in range(2):
            for c in range(4):
                btn = grid[r][c]
                btn.controlLeft(grid[r][(c - 1) % 4])
                btn.controlRight(grid[r][(c + 1) % 4])
                btn.controlUp(grid[(r - 1) % 2][c])
                btn.controlDown(grid[(r + 1) % 2][c])
        self.setFocus(grid[0][1])

    def _span_text(self):
        hist = self.data["history"]
        if len(hist) < 2:
            return "idő"
        minutes = max(1, int((hist[-1][0] - hist[0][0]) / 60))
        return "%d perc" % minutes if minutes < 120 else "%d óra %d perc" % (minutes // 60, minutes % 60)

    def _tip(self):
        d = self.data
        mem = d["mem"] or {}
        if d["level"] == "crit":
            return "Kevés a RAM: zárj be más alkalmazásokat"
        if d["level"] == "warn":
            return "Figyelem: a RAM a küszöb közelében van"
        if mem and mem["swap_used"] > mem["total"] * 0.4:
            return "Sok a swap: indítsd újra a Kodit"
        return "A memória rendben van"

    # ---- események
    def _reload(self):
        self.data = collect()
        self._redraw()

    def _confirm_and_clean(self, keys, title):
        rows = [r for r in self.data["rows"] if r["key"] in keys]
        total = sum(r["bytes"] for r in rows)
        count = sum(r["count"] for r in rows)
        if not count:
            xbmcgui.Dialog().ok("Kodi Takarító", "Nincs törölhető elem ebben a körben.")
            return
        names = "\n".join("• %s: %d elem, %s" % (r["name"], r["count"], human(r["bytes"])) for r in rows)
        if xbmcgui.Dialog().yesno("Kodi Takarító – %s" % title, "%s\n\nÖsszesen kb. %s szabadul fel. Folytatod?" % (names, human(total)),
                                  nolabel="Mégse", yeslabel="Takarítás"):
            deleted, freed, errors, notes = do_clean(keys, self.data)
            xbmcgui.Dialog().ok("Kodi Takarító – kész", "Törölt elem: %d\nFelszabadított: %s\nHibák: %d" % (deleted, human(freed), errors))
            self._reload()

    def _dispatch(self, control_id):
        now = time.time()
        if self._last[0] == control_id and now - self._last[1] < 0.6:
            return
        self._last = (control_id, now)
        key = next((k for k, b in self.buttons.items() if b.getId() == control_id), None)
        try:
            if key == "refresh":
                self._reload()
            elif key == "clean_all":
                self._confirm_and_clean([r["key"] for r in self.data["rows"]], "teljes takarítás")
            elif key == "flix_all":
                st = core.flix_cache_stats()
                if not st["exists"]:
                    xbmcgui.Dialog().ok("Kodi Takarító", "A FLiX gyorsítótár nem található.")
                elif xbmcgui.Dialog().yesno("Kodi Takarító – FLiX cache", "Törlöd a FLiX teljes gyorsítótárát?\n%d sor, %s.\nA következő keresések lassabbak lesznek, amíg újra fel nem épül." % (
                        st["rows"], human(st["bytes"])), nolabel="Mégse", yeslabel="Törlés"):
                    count, freed, err = core.flix_cache_clear(only_old=False)
                    core.append_clean_history("FLiX cache törölve: %d sor, %s" % (count, human(freed)))
                    xbmcgui.Dialog().ok("Kodi Takarító", "Törölt sor: %d\nFelszabadított: %s%s" % (count, human(freed), "\nHiba: %d" % err if err else ""))
                    self._reload()
            elif key == "junk":
                self._confirm_and_clean(["junk"], "naplók és temp")
            elif key == "thumbs":
                if core.setting_int("thumb_cap_mb", 0, 0, 2000) <= 0:
                    xbmcgui.Dialog().ok("Kodi Takarító", "A bélyegkép-korlát ki van kapcsolva.\nÁllítsd be a kiegészítő beállításaiban (pl. 100 MB).")
                else:
                    self._confirm_and_clean(["thumbs"], "bélyegkép-korlát")
            elif key == "lowend":
                cur = core.flix_low_end()
                if cur is None:
                    xbmcgui.Dialog().ok("Kodi Takarító", "A FLiX kiegészítő nincs telepítve.")
                else:
                    core.set_flix_low_end(not cur)
                    xbmcgui.Window(10000).setProperty("lrc.auto_low_end", "0")
                    self._reload()
            elif key == "report":
                xbmcgui.Dialog().textviewer("Kodi Takarító – jelentés", make_report(self.data))
            elif key == "close":
                self.close()
        except Exception as exc:  # noqa: BLE001
            log("Gombművelet hiba (%s): %s" % (key, exc), xbmc.LOGERROR)
            xbmcgui.Dialog().ok("Kodi Takarító – hiba", str(exc))

    def onClick(self, control_id):
        try:
            self._dispatch(int(control_id))
        except (TypeError, ValueError):
            pass

    def onAction(self, action):
        try:
            action_id = action.getId()
        except Exception:  # noqa: BLE001
            return
        if action_id == 7:
            try:
                self._dispatch(self.getFocusId())
            except Exception as exc:  # noqa: BLE001
                log("OK feldolgozási hiba: %s" % exc, xbmc.LOGWARNING)
        elif action_id in (9, 10, 92, 110):
            self.close()


def run():
    data = collect()
    log("Dashboard megnyitása: szabad RAM %s, célpontok %d, felszabadítható %s" % (
        human(data["mem"].get("avail", 0) if data["mem"] else 0), len(data["rows"]), human(data["reclaim"])))
    window = Dashboard(data)
    window.doModal()
    del window
