# -*- coding: utf-8 -*-
"""Sorozat-előzmények: melyik részt nyitottad meg, melyiket indítottad el, és hol tartottál.

A Kodi saját „megnézve” pipája csak a lejátszott elemen (a hostlistában) jelenik meg; az epizódlistán nem.
Itt a profilmappában egy kis JSON őrzi: sorozatonként a megnyitott/lejátszott részek és az utolsó rész.
A listákon a megnézett részek ✔ jelet kapnak, az utolsó pedig „▶ itt tartasz” feliratot."""
import json
import os
import re
import time
import unicodedata

import xbmcaddon
import xbmcvfs

LIMIT_SERIES = 80


def _path():
    base = xbmcvfs.translatePath(xbmcaddon.Addon().getAddonInfo('profile'))
    xbmcvfs.mkdirs(base)
    return os.path.join(base, 'watch_history.json')


def _norm(text):
    text = unicodedata.normalize('NFKD', str(text or '').casefold())
    return re.sub(r'[^a-z0-9]+', '', ''.join(c for c in text if not unicodedata.combining(c)))


def _load():
    try:
        with open(_path(), 'r', encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (IOError, OSError, ValueError):
        return {}


def _save(data):
    try:
        if len(data) > LIMIT_SERIES:       # a legrégebben használt sorozatokat eldobja
            keep = sorted(data.items(), key=lambda kv: kv[1].get('ts', 0), reverse=True)[:LIMIT_SERIES]
            data = dict(keep)
        with open(_path(), 'w', encoding='utf-8') as fh:
            json.dump(data, fh, ensure_ascii=False)
    except (IOError, OSError):
        pass


def episode_key(title):
    """Évad/rész szám (S01E02, 1. évad 2. rész, 1x02), különben a részcím normalizált alakja."""
    try:
        from .adapters import episodes
        season, episode = episodes.parse_numbers(title)
    except Exception:  # noqa: BLE001
        season = episode = 0
    if season and episode:
        return 's%02de%03d' % (season, episode)
    return 't:' + _norm(title)[:60]


def touch(series, title, played=False):
    """A rész megnyitása (played=False) vagy elindítása (played=True)."""
    sid = _norm(series)
    if not sid or not title:
        return
    data = _load()
    rec = data.setdefault(sid, {'name': str(series), 'eps': {}, 'last': '', 'ts': 0})
    key = episode_key(title)
    ep = rec['eps'].get(key) or {}
    ep['ts'] = int(time.time())
    ep['played'] = bool(ep.get('played')) or bool(played)
    ep['title'] = str(title)
    rec['eps'][key] = ep
    rec['last'] = key
    rec['ts'] = int(time.time())
    _save(data)


def info(series):
    """({kulcs: {played, ts}}, utolsó kulcs) – a listarajzoláshoz egyszer kell betölteni."""
    rec = _load().get(_norm(series)) or {}
    return rec.get('eps') or {}, rec.get('last') or ''


def decorate(label, series, title, cache=None):
    """(új felirat, played, last). cache: az info() eredménye (egy listához egyszer töltődik)."""
    eps, last = cache if cache is not None else info(series)
    key = episode_key(title)
    ep = eps.get(key)
    if not ep:
        return label, False, False
    played = bool(ep.get('played'))
    is_last = key == last
    mark = '[COLOR FF66CC88]\u25cf[/COLOR] ' if played else '[COLOR FFE0A33A]\u25cf[/COLOR] '
    out = mark + label
    if is_last:
        out += '   [COLOR FFE0A33A][I]\u00bb itt tartasz[/I][/COLOR]'
    return out, played, is_last
