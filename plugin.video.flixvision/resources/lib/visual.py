# -*- coding: utf-8 -*-
"""Látványos, teljes képernyős hostkereső ablak (WindowXML) és a host-ikonok.

A VisualProgress ugyanazt a felületet adja, mint a PausableProgress (create/update/iscanceled/close/
suspend/resume), így a hostkereső kódja nem változik; ezen felül strukturált adatot is kap
(set_state, set_adapters, adapter_mark). Ha az ablak nem nyílik meg (hibás skin, más skin), a
make_search_progress a régi DialogProgress-re esik vissza."""
from __future__ import absolute_import

import os
import re
import time

import xbmc
import xbmcaddon
import xbmcgui

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo('id')
ADDON_PATH = ADDON.getAddonInfo('path')
HOST_ICON_DIR = os.path.join(ADDON_PATH, 'resources', 'media', 'hosts')
ADAPTER_ICON_DIR = os.path.join(ADDON_PATH, 'resources', 'media', 'adapters')
WINDOW_XML = 'flix-hostsearch.xml'

ACTION_PARENT_DIR = 9
ACTION_PREVIOUS_MENU = 10
ACTION_STOP = 13
ACTION_NAV_BACK = 92
CANCEL_ACTIONS = (ACTION_PARENT_DIR, ACTION_PREVIOUS_MENU, ACTION_STOP, ACTION_NAV_BACK)

MAX_LEADS = 4
MAX_OTHERS = 36
ID_PROGRESS = 200
ID_TILES = 100
ID_CANCEL = 300

# --- host-ikonok -------------------------------------------------------------------------------------

_KNOWN = ('voe', 'videa', 'ok', 'dood', 'streamtape', 'mixdrop', 'filemoon', 'vidoza', 'upstream', 'vidmoly',
          'vinovo', 'vidara', 'indavideo', 'fastshare', 'frdl', 'streamwish', 'filelions', 'lulustream',
          'streamruby', 'vtube', 'vkvideo', 'youtube', 'mp4upload', 'uqload', 'supervideo', 'playmogo',
          'videzz', 'morencius', 'bigwarp', 'mozipont')
_ALIASES = {
    'doodstream': 'dood', 'dsvplay': 'dood', 'd000d': 'dood', 'd0000d': 'dood', 'd0o0d': 'dood', 'ds2play': 'dood',
    'vide0': 'dood', 'doods': 'dood', 'dood.wf': 'dood',
    'strtape': 'streamtape', 'tapecontent': 'streamtape', 'streamta': 'streamtape', 'stape': 'streamtape',
    'mxdrop': 'mixdrop', 'mixdrp': 'mixdrop', 'mixdroop': 'mixdrop',
    'moonplayer': 'filemoon', 'kerapoxy': 'filemoon',
    'vk': 'vkvideo', 'youtu': 'youtube',
    'hlswish': 'streamwish', 'wishfast': 'streamwish', 'swish': 'streamwish', 'embedwish': 'streamwish',
    'vidhide': 'filelions', 'vidhidepro': 'filelions', 'filelions': 'filelions',
    'luluvdo': 'lulustream', 'lulu': 'lulustream', 'rubystm': 'streamruby', 'rubyvid': 'streamruby',
    'indavideo': 'indavideo', 'videa': 'videa', 'voe': 'voe', 'ok': 'ok', 'odnoklassniki': 'ok',
    'fastshare': 'fastshare', 'frdl': 'frdl', 'playmogo': 'playmogo',
}


def host_key(host):
    """'voe.sx' / 'www.videa.hu' / 'DOOD.wf' -> az ikonfájl kulcsa ('voe', 'videa', 'dood' ...), különben 'host'."""
    text = re.sub(r'\[/?COLOR[^\]]*\]', '', str(host or ''), flags=re.I).strip().lower()
    text = re.sub(r'^[a-z]+://', '', text).split('/')[0]
    if text.startswith('www.'):
        text = text[4:]
    if not text:
        return 'host'
    if text in _ALIASES:
        return _ALIASES[text]
    labels = [part for part in text.split('.') if part]
    for part in labels:
        if part in _ALIASES:
            return _ALIASES[part]
        if part in _KNOWN:
            return part
    return 'host'


def adapter_icon(name):
    import unicodedata
    text = unicodedata.normalize('NFKD', str(name or '').casefold())
    text = ''.join(ch for ch in text if not unicodedata.combining(ch))
    key = re.sub(r'[^a-z0-9]+', '', text)
    path = os.path.join(ADAPTER_ICON_DIR, key + '.png')
    return path if os.path.exists(path) else os.path.join(ADAPTER_ICON_DIR, 'adapter.png')


def host_icon(host):
    path = os.path.join(HOST_ICON_DIR, host_key(host) + '.png')
    return path if os.path.exists(path) else os.path.join(HOST_ICON_DIR, 'host.png')


# --- az ablak ----------------------------------------------------------------------------------------------

class _SearchWindow(xbmcgui.WindowXMLDialog):
    cancelled = False

    def onAction(self, action):
        try:
            if action.getId() in CANCEL_ACTIONS:
                self.cancelled = True
                self.close()
        except Exception:  # noqa: BLE001
            pass

    def onClick(self, control_id):
        if control_id == ID_CANCEL:
            self.cancelled = True
            try:
                self.close()
            except Exception:  # noqa: BLE001
                pass


_PHASE_TEXT = {
    'FORRÁSKERESÉS': 'F O R R Á S O K   K E R E S É S E',
    'HOSTOK KIOLVASÁSA': 'H O S T O K   K I O L V A S Á S A',
    'KÉSZ': 'K É S Z',
}
_STATE_LABEL = {'wait': 'vár', 'busy': 'keres...', 'done': 'kész', 'error': 'nem válaszol', 'none': 'nincs találat'}
_STATE_PROP = {'wait': 'empty', 'busy': 'busy', 'done': 'done', 'error': 'error', 'none': 'empty'}


class VisualProgress(object):
    def __init__(self, title='', year='', poster='', fanart='', people=None, lite=False, mafab_url='', directors=None):
        self.win = None
        self.lite = bool(lite)
        self._mafab_url = mafab_url or ''
        self._directors = [str(n) for n in (directors or [])]
        self._people = [{'role': 'R' if r == 'RENDEZŐ' else 'S', 'name': n, 'photo': ''} for r, n in (people or [])]
        self._photo_thread = None
        self._stills = []
        self._bi = 0
        self._btime = 0.0
        self._bphase = 0
        self._bslot = 'B'
        self.ok = False
        self._props = {
            'title': title or '', 'subtitle': str(year or ''), 'poster': poster or '', 'fanart': fanart or '',
            'bgA': fanart or '', 'bgB': '', 'bgshow': 'A',
            'lite': '1' if lite else '', 'adapters_line': '',
            'phase': 'HOSTKERESÉS', 'current': '', 'percent_text': '0%',
            'q_4k': '0', 'q_1080': '0', 'q_720': '0', 'q_hd': '0', 'q_sd': '0', 'q_dvd': '0', 'q_cam': '0',
            'q_total': '0', 'hint': 'Vissza / Esc: mégse  ·  a találatok a végén listában jelennek meg',
        }
        self._props.update(self._people_props(self._people))
        self._percent = 0
        self._tiles = []        # [{'name', 'state', 'label2', 'count'}]
        self._items = {}
        self._cancelled = False

    # --- megnyitás / bezárás
    def create(self, heading='', message=' '):
        self._open()

    def _open(self):
        win = _SearchWindow(WINDOW_XML, ADDON_PATH, 'Default', '1080i')
        win.show()
        try:
            win.getControl(ID_PROGRESS)      # csak betöltött XML mellett él
        except Exception:
            try:
                win.close()
            except Exception:  # noqa: BLE001
                pass
            raise RuntimeError('a keresőablak XML-je nem töltődött be')
        self.win = win
        self.ok = True
        self._apply()
        if (self._people or self._mafab_url) and self._photo_thread is None:
            import threading
            self._photo_thread = threading.Thread(target=self._load_photos)
            self._photo_thread.daemon = True
            self._photo_thread.start()

    def close(self):
        win, self.win = self.win, None
        if win is not None:
            try:
                win.close()
            except Exception:  # noqa: BLE001
                pass

    def suspend(self):
        self._cancelled = self._cancelled or bool(self.win is not None and self.win.cancelled)
        self.close()

    def resume(self):
        if self.win is None and not self._cancelled:
            try:
                self._open()
            except Exception as exc:  # noqa: BLE001
                xbmc.log('%s keresőablak újranyitása nem sikerült: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)

    def _show_person(self, person):
        self._prop('cast_role', person['role'])
        self._prop('cast_name', person['name'])
        self._prop('cast_photo', person['photo'])
        self._prop('cast_show', '1')

    @staticmethod
    def _people_props(rows):
        """Főszereplők (az első 4 színész, nagy arcképpel) és a többiek (rendezők + további színészek, csak név)."""
        leads = [r for r in rows if r['role'] != 'R'][:MAX_LEADS]
        rest = [r for r in rows if r['role'] == 'R'] + [r for r in rows if r['role'] != 'R'][MAX_LEADS:]
        props = {}
        for i in range(MAX_LEADS):
            props['l%d_name' % i] = leads[i]['name'] if i < len(leads) else ''
            props['l%d_photo' % i] = leads[i].get('photo', '') if i < len(leads) else ''
        for i in range(MAX_OTHERS):
            props['o%d_name' % i] = rest[i]['name'] if i < len(rest) else ''
            props['o%d_role' % i] = rest[i]['role'] if i < len(rest) else ''
        return props

    def _apply_people(self, rows):
        for key, value in self._people_props(rows).items():
            self._prop(key, value)

    def _load_photos(self):
        """Háttérszál: a Mafab „Szereplők” füléről a teljes szereplőgárda (arcképek a főszereplőkhöz), a „Képek” fülről
        a filmkockák a háttérnek; ha nincs Mafab-oldal, a főszereplők arcképét névkeresés adja. Gyorsítótárazva."""
        try:
            import xbmcvfs
            from .scraper import Scraper
            scraper = Scraper(cache_dir=xbmcvfs.translatePath(ADDON.getAddonInfo('profile')) + 'cache',
                              ttl_hours=ADDON.getSettingInt('cache_hours'), debug=False, log=lambda m: None)
            if self._mafab_url:
                page = scraper.cast_page(self._mafab_url)
                cast = page.get('cast', [])
                known = {c['name']: c['photo'] for c in cast}
                known.update({c['name']: c['photo'] for c in page.get('crew', []) if c['name'] not in known})
                rows = []
                for name in self._directors[:2]:
                    rows.append({'role': 'R', 'name': name, 'photo': known.get(name, '')})
                dnames = set(self._directors[:2])
                for c in cast:
                    if c['name'] not in dnames:
                        rows.append({'role': 'S', 'name': c['name'], 'photo': c['photo']})
                if rows and not self._cancelled:
                    self._apply_people(rows)
                if not self._cancelled:
                    self._stills = list(scraper.stills_page(self._mafab_url))
                    if self.lite:
                        self._stills = self._stills[:5]     # gyenge módban kevesebb kép, áttűnés/nagyítás nélkül
                if rows:
                    return
            try:        # TVkereső-találat: a TMDb szereplőképei és háttérképei készen jönnek a metaadatokkal
                from . import hosts as _hosts
                known_photos = (_hosts.META.get('cast_photos') or {}) if isinstance(_hosts.META, dict) else {}
                extra_stills = (_hosts.META.get('stills') or []) if isinstance(_hosts.META, dict) else []
            except Exception:  # noqa: BLE001
                known_photos, extra_stills = {}, []
            if extra_stills and not self._stills and not self._cancelled:
                self._stills = list(extra_stills[:5] if self.lite else extra_stills)
            leads = [p for p in self._people if p['role'] != 'R'][:MAX_LEADS]
            for person in leads:
                if self._cancelled:
                    return
                person['photo'] = known_photos.get(person['name']) or scraper.person_photo(person['name'])
            self._apply_people(self._people)
        except Exception as exc:  # noqa: BLE001
            xbmc.log('%s szereplők/képek betöltése nem sikerült: %s' % (ADDON_ID, exc), xbmc.LOGDEBUG)

    def _tick_people(self):
        """Háttér-képváltás: a filmkockák lassan, áttűnéssel követik egymást (gyenge módban nincs)."""
        if not self._stills or self.win is None:
            return
        now = time.time()
        if self.lite:           # gyenge mód: 10 mp-enként egyszerű képcsere, animáció nélkül
            if not self._btime:
                self._btime = now
            elif now - self._btime >= 10.0:
                self._bi = (self._bi + 1) % len(self._stills)
                self._prop('fanart', self._stills[self._bi])
                self._btime = now
            return
        if not self._btime:
            self._btime = now
        if self._bphase == 0 and now - self._btime >= 7.0:
            self._bi = (self._bi + 1) % len(self._stills)
            self._bslot = 'B' if self._props.get('bgshow', 'A') == 'A' else 'A'
            self._prop('bg' + self._bslot, self._stills[self._bi])       # előbb betölt a rejtett helyen
            self._bphase = 1
            self._btime = now
        elif self._bphase == 1 and now - self._btime >= 1.6:
            self._prop('bgshow', self._bslot)
            self._bphase = 0
            self._btime = now

    def iscanceled(self):
        xbmc.sleep(10)       # a Python-visszahívások (onAction/onClick) csak itt fussanak le
        try:
            self._tick_people()
        except Exception:  # noqa: BLE001
            pass
        if self._cancelled:
            return True
        try:
            if xbmc.Monitor().abortRequested():
                return True
        except Exception:  # noqa: BLE001
            pass
        return bool(self.win is not None and self.win.cancelled)

    # --- tartalom
    def _apply(self):
        if self.win is None:
            return
        for key, value in self._props.items():
            self.win.setProperty(key, str(value))
        self._set_percent(self._percent)
        self._rebuild_tiles()

    def _set_percent(self, percent):
        self._percent = max(0, min(100, int(percent)))
        try:
            self.win.getControl(ID_PROGRESS).setPercent(float(self._percent))
        except Exception:  # noqa: BLE001
            pass

    def _prop(self, key, value):
        self._props[key] = str(value)
        if self.win is not None:
            try:
                self.win.setProperty(key, str(value))
            except Exception:  # noqa: BLE001
                pass

    def update(self, percent, message=' '):
        """Régi, szöveges hívás: csak a százalék számít, a szöveg helyett a strukturált állapot jelenik meg."""
        if self.win is not None:
            self._set_percent(percent)
            self._prop('percent_text', '%d%%' % self._percent)

    def set_state(self, percent, current, completed, total, counts, phase):
        self._prop('phase', _PHASE_TEXT.get(phase, phase))
        self._prop('current', current if phase == 'KÉSZ' else
                   ('Legutóbb: %s   (%d/%d)' % (current, completed, max(1, total)) if current else ''))
        self._prop('percent_text', '%d%%' % max(0, min(100, int(percent))))
        self._prop('adapters_line', '%d / %d forrás kész  ·  %d találatos' % (min(completed, total), max(1, total), len(self._items)))
        self._prop('q_4k', counts.get('4K', 0))
        self._prop('q_1080', counts.get('1080p', 0))
        self._prop('q_720', counts.get('720p', 0))
        self._prop('q_hd', counts.get('HD', 0))
        self._prop('q_sd', counts.get('SD', 0))
        self._prop('q_dvd', counts.get('DVD', 0))
        self._prop('q_cam', counts.get('CAM', 0))
        self._prop('q_total', counts.get('Összesen', 0))
        if self.win is not None:
            self._set_percent(percent)

    # --- adaptercsempék
    def _make_item(self, tile):
        item = xbmcgui.ListItem(label=tile['name'], label2=tile['label2'])
        icon = adapter_icon(tile['name'])
        item.setArt({'icon': icon, 'thumb': icon})
        item.setProperty('state', _STATE_PROP.get(tile['state'], 'empty'))
        item.setProperty('count', str(tile['count']) if tile['count'] not in (None, '') else '')
        return item

    @staticmethod
    def _qualifies(tile):
        """Csak a találatos adapter jelenik meg: kész, vagy van találata / hostjait olvassuk."""
        note = str(tile.get('label2') or '')
        state = tile.get('state')
        return state == 'done' or (state in ('wait', 'busy') and bool(note) and note != _STATE_LABEL.get(state))

    def _rebuild_tiles(self):
        self._items = {}
        if self.win is None:
            return
        try:
            control = self.win.getControl(ID_TILES)
            control.reset()
            items = []
            for tile in self._tiles:
                if not self._qualifies(tile):
                    continue
                item = self._make_item(tile)
                self._items[tile['name']] = item
                items.append(item)
            if items:
                control.addItems(items)
        except Exception as exc:  # noqa: BLE001
            xbmc.log('%s csempék építése nem sikerült: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)

    def set_adapters(self, names):
        self._tiles = [{'name': name, 'state': 'wait', 'label2': _STATE_LABEL['wait'], 'count': ''} for name in names]
        self._rebuild_tiles()

    def adapter_mark(self, name, state, count=None, note=''):
        for tile in self._tiles:
            if tile['name'] == name:
                tile['state'] = state
                tile['label2'] = note or _STATE_LABEL.get(state, '')
                tile['count'] = '' if count is None else count
                visible = self._qualifies(tile)
                if visible and name not in self._items and self.win is not None:
                    try:        # új csempe: hozzáfűzés, nem az egész lista újrarajzolása (nincs villanás/fókuszugrás)
                        item = self._make_item(tile)
                        self.win.getControl(ID_TILES).addItem(item)
                        self._items[name] = item
                    except Exception:  # noqa: BLE001
                        self._rebuild_tiles()
                elif visible != (name in self._items):
                    self._rebuild_tiles()
                else:
                    item = self._items.get(name)
                    if item is not None:
                        try:
                            item.setLabel2(tile['label2'])
                            item.setProperty('state', _STATE_PROP.get(state, 'empty'))
                            item.setProperty('count', str(tile['count']) if tile['count'] != '' else '')
                        except Exception:  # noqa: BLE001
                            pass
                return


# --- gyár ---------------------------------------------------------------------------------------------------

def enabled():
    try:
        return ADDON.getSettingBool('visual_search')      # gyenge módban is él, csak animáció nélkül
    except Exception:  # noqa: BLE001
        return True


def _people_from_meta():
    """[(szerep, név)] a keresett film metaadataiból (rendezők, majd szereplők)."""
    try:
        from . import hosts
        meta = hosts.META if isinstance(hosts.META, dict) else {}
    except Exception:  # noqa: BLE001
        return [], {}
    out = []
    for name in (meta.get('directors') or [])[:2]:
        out.append(('RENDEZŐ', str(name)))
    for name in (meta.get('cast') or [])[:MAX_LEADS + MAX_OTHERS]:
        out.append(('SZEREPLŐ', str(name)))
    return out, meta


def make_search_progress(heading, message, title='', year='', poster='', fanart='', fallback=None):
    """VisualProgress, ha az ablak megnyílik; különben a `fallback()` által adott (régi) ablak."""
    if enabled():
        try:
            poster = poster or xbmc.getInfoLabel('ListItem.Art(poster)') or xbmc.getInfoLabel('ListItem.Art(thumb)')
            fanart = fanart or xbmc.getInfoLabel('ListItem.Art(fanart)') or os.path.join(ADDON_PATH, 'fanart.jpg')
            people, meta = _people_from_meta()
            try:
                from . import lowend
                lite = bool(lowend.enabled())
            except Exception:  # noqa: BLE001
                lite = False
            poster = poster or meta.get('poster') or ''
            fanart = fanart if fanart and not fanart.endswith('fanart.jpg') else (meta.get('fanart') or fanart)
            progress = VisualProgress(title=title, year=year, poster=poster, fanart=fanart, people=people, lite=lite,
                                      mafab_url=meta.get('mafab_url') or '', directors=meta.get('directors') or [])
            progress.create(heading, message)
            return progress
        except Exception as exc:  # noqa: BLE001
            xbmc.log('%s látványos keresőablak nem elérhető, a régi ablak jön: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
    progress = fallback() if fallback else None
    if progress is not None:
        progress.create(heading, message)
    return progress
