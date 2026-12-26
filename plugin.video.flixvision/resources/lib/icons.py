# -*- coding: utf-8 -*-
"""Menu icons: one coloured tile per kind of menu entry (resources/media/*.png)."""
from __future__ import absolute_import

import os

import xbmcaddon

_MEDIA = os.path.join(xbmcaddon.Addon().getAddonInfo('path'), 'resources', 'media')

# action -> icon file name
_BY_ACTION = {
    'films_menu': 'films', 'series_menu': 'series', 'filter': 'filter', 'tv_days': 'tv', 'tv_filters': 'tv',
    'tv': 'tv', 'streaming_menu': 'streaming', 'providers': 'streaming',
    'genres_menu': 'genres', 'genres': 'genres', 'genre_list': 'genres', 'mafab_categories': 'genres',
    'film_years_menu': 'calendar', 'years': 'calendar',
    'search': 'search', 'catalog_search_prompt': 'search', 'catalog_search': 'history', 'tv_search': 'search',
    'catalog_search_new': 'newsearch', 'search_history_clear': 'trash', 'clear_cache': 'trash',
    'site_catalog': 'sites', 'mafab_root': 'sites', 'root': 'folder', 'home': 'folder', 'list': 'folder',
    'people_menu': 'people', 'people': 'people', 'catalog_page': 'next', 'page': 'next',
}
_BY_FEED = {'fresh': 'fresh', 'cinema': 'cinema'}


def icon_name(action, **params):
    if action == 'catalog_feed':
        return _BY_FEED.get(params.get('feed', ''), 'folder')
    return _BY_ACTION.get(action, 'folder')


def icon_art(name, fanart=''):
    """setArt() dict for an icon file name ('' when the file is missing: Kodi's own folder icon stays)."""
    path = os.path.join(_MEDIA, '%s.png' % name)
    if not os.path.isfile(path):
        return {}
    art = {'icon': path, 'thumb': path, 'poster': path}
    if fanart:
        art['fanart'] = fanart
    return art
