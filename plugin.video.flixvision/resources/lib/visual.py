# -*- coding: utf-8 -*-
"""Látványos, teljes képernyős hostkereső ablak (WindowXML) és a host-ikonok.

A VisualProgress ugyanazt a felületet adja, mint a PausableProgress (create/update/iscanceled/close/
suspend/resume), így a hostkereső kódja nem változik; ezen felül strukturált adatot is kap
(set_state, set_adapters, adapter_mark). Ha az ablak nem nyílik meg (hibás skin, más skin), a
make_search_progress a régi DialogProgress-re esik vissza."""
from __future__ import absolute_import

import os
import re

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
    def __init__(self, title='', year='', poster='', fanart=''):
        self.win = None
        self.ok = False
        self._props = {
            'title': title or '', 'subtitle': str(year or ''), 'poster': poster or '', 'fanart': fanart or '',
            'phase': 'HOSTKERESÉS', 'current': '', 'percent_text': '0%',
            'q_4k': '0', 'q_1080': '0', 'q_720': '0', 'q_hd': '0', 'q_sd': '0', 'q_dvd': '0', 'q_cam': '0',
            'q_total': '0', 'hint': 'Vissza / Esc: mégse  ·  a találatok a végén listában jelennek meg',
        }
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

    def iscanceled(self):
        xbmc.sleep(10)       # a Python-visszahívások (onAction/onClick) csak itt fussanak le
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

    def _rebuild_tiles(self):
        self._items = {}
        if self.win is None:
            return
        try:
            control = self.win.getControl(ID_TILES)
            control.reset()
            items = []
            for tile in self._tiles:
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
        return ADDON.getSettingBool('visual_search')
    except Exception:  # noqa: BLE001
        return True


def make_search_progress(heading, message, title='', year='', poster='', fanart='', fallback=None):
    """VisualProgress, ha az ablak megnyílik; különben a `fallback()` által adott (régi) ablak."""
    if enabled():
        try:
            poster = poster or xbmc.getInfoLabel('ListItem.Art(poster)') or xbmc.getInfoLabel('ListItem.Art(thumb)')
            fanart = fanart or xbmc.getInfoLabel('ListItem.Art(fanart)') or os.path.join(ADDON_PATH, 'fanart.jpg')
            progress = VisualProgress(title=title, year=year, poster=poster, fanart=fanart)
            progress.create(heading, message)
            return progress
        except Exception as exc:  # noqa: BLE001
            xbmc.log('%s látványos keresőablak nem elérhető, a régi ablak jön: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
    progress = fallback() if fallback else None
    if progress is not None:
        progress.create(heading, message)
    return progress
