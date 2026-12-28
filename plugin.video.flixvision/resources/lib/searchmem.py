# -*- coding: utf-8 -*-
"""Keresőablak-emlékezet: visszalépéskor a Kodi újrafuttatja a keresés URL-jét, és a billentyűzet újra felugrana.

A menüsor egyszeri azonosítót (n) kap; ha a keresés ugyanazzal az azonosítóval indul újra, az már visszalépés,
és az előző keresés eredménye jelenik meg beviteli ablak nélkül. Új kereséshez a menüből újra kell indítani
(az új menüsor új azonosítót kap).
"""
import json
import time

import xbmcgui

PREFIX = 'flix.sq.'


def nonce():
    return str(int(time.time() * 1000) % 1000000007)


def recall(kind, n):
    if not n:
        return ''
    try:
        data = json.loads(xbmcgui.Window(10000).getProperty(PREFIX + kind) or '{}')
    except (ValueError, TypeError):
        return ''
    return str(data.get('q') or '') if data.get('n') == str(n) else ''


def remember(kind, n, query):
    if not n or not query:
        return
    try:
        xbmcgui.Window(10000).setProperty(PREFIX + kind, json.dumps({'n': str(n), 'q': query}))
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- előzmények --
HISTORY_LIMIT = 15


def _hist_file():
    import os
    import xbmcaddon
    import xbmcvfs
    path = xbmcvfs.translatePath(xbmcaddon.Addon().getAddonInfo('profile'))
    xbmcvfs.mkdirs(path)
    return os.path.join(path, 'search_history2.json')


def history(kind):
    try:
        with open(_hist_file(), 'r', encoding='utf-8') as fh:
            data = json.load(fh)
        return [q for q in (data.get(kind) or []) if isinstance(q, str) and q.strip()]
    except (IOError, OSError, ValueError, AttributeError):
        return []


def _save(kind, items):
    try:
        try:
            with open(_hist_file(), 'r', encoding='utf-8') as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                data = {}
        except (IOError, OSError, ValueError):
            data = {}
        data[kind] = items
        with open(_hist_file(), 'w', encoding='utf-8') as fh:
            json.dump(data, fh, ensure_ascii=False)
    except (IOError, OSError):
        pass


def add_history(kind, query):
    query = (query or '').strip()
    if not query:
        return
    items = [q for q in history(kind) if q.casefold() != query.casefold()]
    _save(kind, ([query] + items)[:HISTORY_LIMIT])


def forget(kind, query):
    _save(kind, [q for q in history(kind) if q != query])


def clear(kind):
    _save(kind, [])
