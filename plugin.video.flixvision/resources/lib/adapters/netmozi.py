# -*- coding: utf-8 -*-
"""NetMozi gyorsgomb: a már telepített plugin.video.netmozi bővítményt nyitja meg a film címére keresve.

A NetMozi saját belépést / captchát használ, ezt az addon nem kezeli és nem utánozza: a keresést és a
lejátszást a NetMozi bővítmény végzi a saját beállításaiddal (TV-kód, vendég captcha).
"""
from __future__ import absolute_import

from urllib.parse import urlencode

from .base import Adapter

try:
    import xbmc
except ImportError:  # pragma: no cover - unit tests without Kodi
    xbmc = None

ADDON_ID = 'plugin.video.netmozi'


def installed():
    if xbmc is None:
        return False
    try:
        return bool(xbmc.getCondVisibility('System.HasAddon(%s)' % ADDON_ID))
    except Exception:  # noqa: BLE001
        return False


def open_url(query):
    return 'plugin://%s/?%s' % (ADDON_ID, urlencode({'action': 'movies', 'type': '', 'page': 1, 'order': 1,
                                                       'search': query}))


class NetMoziAdapter(Adapter):
    adapter_id = 'netmozi'
    name = 'NETMOZI'

    def search(self, query):
        query = ' '.join((query or '').split())
        if not query or not installed():
            return []
        return [{'title': query, 'year': '', 'url': open_url(query), 'poster': '', 'plot': '',
                 'adapter_id': self.adapter_id, 'adapter_name': self.name, 'query': query}]

    def sources(self, movie):
        query = movie.get('query') or movie.get('title') or ''
        if not query or not installed():
            return []
        return [{'host': 'NetMozi bővítmény (megnyitás)', 'storage': '', 'quality': '', 'language': '',
                 'source_url': '', 'play_url': '', 'open_url': open_url(query),
                 'adapter_name': self.name, 'adapter_id': self.adapter_id}]


adapter = NetMoziAdapter()
