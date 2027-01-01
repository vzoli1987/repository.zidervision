# -*- coding: utf-8 -*-
"""FLiX ViSiON: unified Mafab.hu and Mozipremierek.hu Kodi 21 plugin."""
from __future__ import absolute_import

import time as _time
import builtins as _bi
_T0 = _time.time()
_IMPORTS, _DEPTH, _ORIG_IMPORT = [], [0], _bi.__import__


def _timed_import(name, *args, **kwargs):
    depth = _DEPTH[0]
    _DEPTH[0] += 1
    started = _time.time()
    try:
        return _ORIG_IMPORT(name, *args, **kwargs)
    finally:
        _DEPTH[0] -= 1
        took = int((_time.time() - started) * 1000)
        if took >= 120:
            _IMPORTS.append((took, depth, name))


_bi.__import__ = _timed_import
import datetime
import json
import os
import re
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

from resources import mafab_app
from resources.lib.aggregator import group_movies, load_group, load_groups, save_groups
from resources.lib import hosts
from resources.lib import tvkereso
from resources.lib import searchmem
from resources.lib import busy
from resources.lib import mozi_genres
from resources.lib.icons import icon_art, icon_name
from resources.lib.adapters import sorozat_cc
from resources.lib.adapters.dmdamedia import (
    ADAPTER_ID as DMDAMEDIA_ADAPTER_ID, BASE_URL as DMDAMEDIA_BASE_URL,
    SITE_ID as DMDAMEDIA_SITE_ID, SITE_NAME as DMDAMEDIA_SITE_NAME,
    _external_players_enabled as dmdamedia_external_players_enabled,
    adapter as dmdamedia_adapter,
)
from resources.lib.adapters.filmezek import (
    SERIES_ADAPTER_ID as FILMEZEK_ADAPTER_ID, BASE_URL as FILMEZEK_BASE_URL,
    SITE_ID as FILMEZEK_SITE_ID, SITE_NAME as FILMEZEK_SITE_NAME,
    get_episode_sources as filmezek_get_episode_sources, get_episodes as filmezek_get_episodes,
    get_seasons as filmezek_get_seasons, get_series_title_keys as filmezek_get_series_title_keys,
    is_series_url as filmezek_is_series_url, search_series as filmezek_search_series,
)
from resources.lib.adapters.srzt import (
    SERIES_ADAPTER_ID as SRZT_ADAPTER_ID, BASE_URL as SRZT_BASE_URL,
    SITE_ID as SRZT_SITE_ID, SITE_NAME as SRZT_SITE_NAME,
    get_episode_sources as srzt_get_episode_sources, get_episodes as srzt_get_episodes,
    get_seasons as srzt_get_seasons, get_series_title_keys as srzt_get_series_title_keys,
    is_season_url as srzt_is_season_url, search_series as srzt_search_series,
)
from resources.lib.adapters.refilmek import (
    SERIES_ADAPTER_ID as REFILMEK_ADAPTER_ID, BASE_URL as REFILMEK_BASE_URL,
    SITE_ID as REFILMEK_SITE_ID, SITE_NAME as REFILMEK_SITE_NAME,
    get_episode_sources as refilmek_get_episode_sources, get_episodes as refilmek_get_episodes,
    get_seasons as refilmek_get_seasons, get_series_title_keys as refilmek_get_series_title_keys,
    is_season_url as refilmek_is_season_url, search_series as refilmek_search_series,
)
from resources.lib.adapters.hdmozi import (
    SERIES_ADAPTER_ID as HDMOZI_ADAPTER_ID, BASE_URL as HDMOZI_BASE_URL,
    SITE_ID as HDMOZI_SITE_ID, SITE_NAME as HDMOZI_SITE_NAME,
    get_episode_sources as hdmozi_get_episode_sources, get_episodes as hdmozi_get_episodes,
    get_seasons as hdmozi_get_seasons, get_series_title_keys as hdmozi_get_series_title_keys,
    is_season_url as hdmozi_is_season_url, search_series as hdmozi_search_series,
)
from resources.lib.adapters.jobbmintatv import (
    SERIES_ADAPTER_ID as JOBBMINTATV_ADAPTER_ID, BASE_URL as JOBBMINTATV_BASE_URL,
    SITE_ID as JOBBMINTATV_SITE_ID, SITE_NAME as JOBBMINTATV_SITE_NAME,
    get_episode_sources as jobbmintatv_get_episode_sources, get_episodes as jobbmintatv_get_episodes,
    get_seasons as jobbmintatv_get_seasons, get_series_title_keys as jobbmintatv_get_series_title_keys,
    is_season_url as jobbmintatv_is_season_url, search_series as jobbmintatv_search_series,
)
from resources.lib.adapters.sorozat365 import (
    SERIES_ADAPTER_ID as SOROZAT365_ADAPTER_ID, BASE_URL as SOROZAT365_BASE_URL,
    SITE_ID as SOROZAT365_SITE_ID, SITE_NAME as SOROZAT365_SITE_NAME,
    get_episode_sources as sorozat365_get_episode_sources, get_episodes as sorozat365_get_episodes,
    get_seasons as sorozat365_get_seasons, get_series_title_keys as sorozat365_get_series_title_keys,
    is_season_url as sorozat365_is_season_url, search_series as sorozat365_search_series,
)
from resources.lib.adapters.filmi_series import (
    SERIES_ADAPTER_ID as FILMIHU_ADAPTER_ID, BASE_URL as FILMIHU_BASE_URL,
    SITE_ID as FILMIHU_SITE_ID, SITE_NAME as FILMIHU_SITE_NAME,
    get_episode_sources as filmihu_get_episode_sources, get_episodes as filmihu_get_episodes,
    get_seasons as filmihu_get_seasons, get_series_title_keys as filmihu_get_series_title_keys,
    is_season_url as filmihu_is_season_url, search_series as filmihu_search_series,
)
from resources.lib.adapters.mozipont import (
    SERIES_ADAPTER_ID as MOZIPONT_ADAPTER_ID, BASE_URL as MOZIPONT_BASE_URL,
    SITE_ID as MOZIPONT_SITE_ID, SITE_NAME as MOZIPONT_SITE_NAME,
    get_episode_sources as mozipont_get_episode_sources, get_episodes as mozipont_get_episodes,
    get_seasons as mozipont_get_seasons, get_series_title_keys as mozipont_get_series_title_keys,
    is_season_url as mozipont_is_season_url, search_series as mozipont_search_series,
)
from resources.lib.adapters.film_sites import (
    CATALOG_SITE_BY_ID, SITE_ADAPTER_BY_ID, SITE_ID_BY_ADAPTER, SITES, catalog_records,
    get_episodes, get_series_title_keys, search_site, series_title_keys,
)
from resources.mozipremierek import default as mozi_app
from resources.lib.scraper import BASE as MAFAB_BASE, STATIC_MENU, is_placeholder_title

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo('id')

LISTING_TTL = 3 * 3600      # évad-/epizódlista gyorsítótára: visszalépéskor ne töltsön le és elemezzen újra


_VERSION_TAG = []


def _version_tag():
    """A bővítmény verziója: frissítés után a régi gyorsítótár-bejegyzések ne éljenek tovább."""
    if not _VERSION_TAG:
        try:
            _VERSION_TAG.append(xbmcaddon.Addon().getAddonInfo('version'))
        except Exception:  # noqa: BLE001
            _VERSION_TAG.append('0')
    return _VERSION_TAG[0]


def _cached_listing(func, tag, ttl=LISTING_TTL):
    """Az évad- és epizódlisták (elemzett, JSON) eredményét a profil SQLite-gyorsítótárában őrzi; üres találatot nem."""
    import hashlib

    def wrapper(*args, **kwargs):
        plain = [a for a in args if not callable(a)]
        plain_kw = sorted((k, v) for k, v in kwargs.items() if not callable(v))
        key = 'lst:%s:%s' % (tag, hashlib.md5(repr((_version_tag(), plain, plain_kw)).encode('utf-8')).hexdigest())
        db = None
        try:
            db = hosts._db()
            cached = db.get_json(key, ttl) if db is not None else None
            if isinstance(cached, list) and cached:
                return cached
        except Exception:  # noqa: BLE001
            db = None
        value = func(*args, **kwargs)
        try:
            if db is not None and isinstance(value, list) and value:
                db.set_json(key, value)
        except Exception:  # noqa: BLE001
            pass
        return value
    wrapper.__name__ = getattr(func, '__name__', 'listing')
    return wrapper


for _name in ('filmezek', 'srzt', 'refilmek', 'hdmozi', 'jobbmintatv', 'sorozat365', 'filmihu', 'mozipont'):
    for _what in ('seasons', 'episodes'):
        _full = '%s_get_%s' % (_name, _what)
        if _full in globals():
            globals()[_full] = _cached_listing(globals()[_full], _full)
get_episodes = _cached_listing(get_episodes, 'film_sites_get_episodes')
SOURCES_TTL = 30 * 60       # epizód-forráslista (host-oldal URL-ek, nem feloldott stream): lejátszás utáni visszalépéskor ne kérje le újra
for _name in ('filmezek', 'srzt', 'refilmek', 'hdmozi', 'jobbmintatv', 'sorozat365', 'filmihu', 'mozipont'):
    _full = '%s_get_episode_sources' % _name
    if _full in globals():
        globals()[_full] = _cached_listing(globals()[_full], _full, SOURCES_TTL)
sorozat_cc.get_episode_sources = _cached_listing(sorozat_cc.get_episode_sources, 'sorozatcc_sources', SOURCES_TTL)
sorozat_cc.get_seasons = _cached_listing(sorozat_cc.get_seasons, 'sorozatcc_seasons')
sorozat_cc.get_episodes = _cached_listing(sorozat_cc.get_episodes, 'sorozatcc_episodes2')
for _what in ('seasons', 'episodes'):
    try:
        setattr(dmdamedia_adapter, 'get_' + _what, _cached_listing(getattr(dmdamedia_adapter, 'get_' + _what),
                                                                    'dmdamedia_' + _what))
    except Exception:  # noqa: BLE001
        pass
ADDON_NAME = ADDON.getAddonInfo('name') or 'FLiX ViSiON'
HANDLE = int(sys.argv[1])
PLUGIN_BASE = sys.argv[0]
MOZI_BASE = 'https://mozipremierek.hu'
CATALOG_PAGE_SIZE = 50
SERIES_SOURCE_CONFIGS = dict(SITES)
SERIES_SOURCE_CONFIGS[sorozat_cc.SITE_ID] = {
    'name': sorozat_cc.SITE_NAME,
    'base': sorozat_cc.BASE_URL,
    'adapter_id': sorozat_cc.ADAPTER_ID,
    'catalog_id': 'catalog-sorozat-cc',
}
SERIES_SOURCE_CONFIGS[DMDAMEDIA_SITE_ID] = {
    'name': DMDAMEDIA_SITE_NAME,
    'base': DMDAMEDIA_BASE_URL,
    'adapter_id': DMDAMEDIA_ADAPTER_ID,
    'catalog_id': 'catalog-dmdamedia',
}
SERIES_SOURCE_CONFIGS[FILMEZEK_SITE_ID] = {
    'name': FILMEZEK_SITE_NAME,
    'base': FILMEZEK_BASE_URL,
    'adapter_id': FILMEZEK_ADAPTER_ID,
    'catalog_id': 'catalog-filmezek',
}
SERIES_SOURCE_CONFIGS[MOZIPONT_SITE_ID] = {
    'name': MOZIPONT_SITE_NAME,
    'base': MOZIPONT_BASE_URL,
    'adapter_id': MOZIPONT_ADAPTER_ID,
    'catalog_id': 'catalog-mozipont',
}
REFILMEK_CONFIG = {
    'name': REFILMEK_SITE_NAME,
    'base': REFILMEK_BASE_URL,
    'adapter_id': REFILMEK_ADAPTER_ID,
    'catalog_id': 'catalog-refilmek',
}
HDMOZI_CONFIG = {
    'name': HDMOZI_SITE_NAME,
    'base': HDMOZI_BASE_URL,
    'adapter_id': HDMOZI_ADAPTER_ID,
    'catalog_id': 'catalog-hdmozi',
}
JOBBMINTATV_CONFIG = {
    'name': JOBBMINTATV_SITE_NAME,
    'base': JOBBMINTATV_BASE_URL,
    'adapter_id': JOBBMINTATV_ADAPTER_ID,
    'catalog_id': 'catalog-jobbmintatv',
}
SOROZAT365_CONFIG = {
    'name': SOROZAT365_SITE_NAME,
    'base': SOROZAT365_BASE_URL,
    'adapter_id': SOROZAT365_ADAPTER_ID,
    'catalog_id': 'catalog-sorozat365',
}
FILMIHU_CONFIG = {
    'name': FILMIHU_SITE_NAME,
    'base': FILMIHU_BASE_URL,
    'adapter_id': FILMIHU_ADAPTER_ID,
    'catalog_id': 'catalog-filmihu',
}
SERIES_SOURCE_CONFIGS[SRZT_SITE_ID] = {
    'name': SRZT_SITE_NAME,
    'base': SRZT_BASE_URL,
    'adapter_id': SRZT_ADAPTER_ID,
    'catalog_id': 'catalog-srzt',
}
SERIES_SITE_ID_BY_ADAPTER = dict(SITE_ID_BY_ADAPTER)
SERIES_SITE_ID_BY_ADAPTER[sorozat_cc.ADAPTER_ID] = sorozat_cc.SITE_ID
SERIES_SITE_ID_BY_ADAPTER[DMDAMEDIA_ADAPTER_ID] = DMDAMEDIA_SITE_ID
SERIES_SITE_ID_BY_ADAPTER[FILMEZEK_ADAPTER_ID] = FILMEZEK_SITE_ID
SERIES_SITE_ID_BY_ADAPTER[MOZIPONT_ADAPTER_ID] = MOZIPONT_SITE_ID
SERIES_SITE_ID_BY_ADAPTER[SRZT_ADAPTER_ID] = SRZT_SITE_ID
SERIES_SOURCE_CONFIGS[HDMOZI_SITE_ID] = HDMOZI_CONFIG
SERIES_SITE_ID_BY_ADAPTER[HDMOZI_ADAPTER_ID] = HDMOZI_SITE_ID
SERIES_SOURCE_CONFIGS[JOBBMINTATV_SITE_ID] = JOBBMINTATV_CONFIG
SERIES_SITE_ID_BY_ADAPTER[JOBBMINTATV_ADAPTER_ID] = JOBBMINTATV_SITE_ID
SERIES_SOURCE_CONFIGS[SOROZAT365_SITE_ID] = SOROZAT365_CONFIG
SERIES_SITE_ID_BY_ADAPTER[SOROZAT365_ADAPTER_ID] = SOROZAT365_SITE_ID
SERIES_SOURCE_CONFIGS[FILMIHU_SITE_ID] = FILMIHU_CONFIG
SERIES_SITE_ID_BY_ADAPTER[FILMIHU_ADAPTER_ID] = FILMIHU_SITE_ID
# REFILMEK is not enabled (Cloudflare challenge for non-browser clients): to enable, add
# SERIES_SOURCE_CONFIGS[REFILMEK_SITE_ID] = REFILMEK_CONFIG and SERIES_SITE_ID_BY_ADAPTER[REFILMEK_ADAPTER_ID] = REFILMEK_SITE_ID


def plugin_url(action, app='', **params):
    query = {'action': action}
    if app:
        query['app'] = app
    query.update(params)
    return PLUGIN_BASE + '?' + urlencode(query)


def addon_art():
    addon_path = ADDON.getAddonInfo('path')
    icon = os.path.join(addon_path, 'icon.png')
    fanart = os.path.join(addon_path, 'fanart.jpg')
    return {'icon': icon, 'thumb': fanart, 'poster': icon, 'fanart': fanart}


def add_root_folder(label, action, app='', plot='', icon='', **params):
    item = xbmcgui.ListItem(label=label)
    try:
        tag = item.getVideoInfoTag()
        tag.setTitle(label)
        if plot:
            tag.setPlot(plot)
    except (AttributeError, TypeError):
        item.setInfo('video', {'title': label, 'plot': plot})
    art = addon_art()
    art.update(icon_art(icon or icon_name(action, **params), art.get('fanart', '')))
    item.setArt(art)
    item.setProperty('IsPlayable', 'false')
    xbmcplugin.addDirectoryItem(HANDLE, plugin_url(action, app=app, **params), item, True)


_EP_CACHE = {}
_EP_STATE = {'index': 0, 'focus': -1}


def add_episode_item(target, item, is_folder=True):
    """Epizód-sor hozzáadása; ha a sorozatból már nyitottál/néztél részt, jelölőt kap (✔ megnézve, ● megnyitva,
    ▶ itt tartasz). Más típusú sorokat változatlanul ad hozzá."""
    try:
        query = dict(parse_qsl(str(target).split('?', 1)[1])) if '?' in str(target) else {}
        action = query.get('action', '')
        series, title = query.get('series', ''), query.get('title', '')
        if action.endswith('_episode') and series and title:
            from resources.lib import watch
            cache = _EP_CACHE.get(series)
            if cache is None:
                cache = _EP_CACHE[series] = watch.info(series)
            label, played, is_last = watch.decorate(item.getLabel(), series, title, cache)
            if label != item.getLabel():
                item.setLabel(label)
                try:
                    if played:
                        item.getVideoInfoTag().setPlaycount(1)
                except (AttributeError, TypeError):
                    pass
            if is_last:
                _EP_STATE['focus'] = _EP_STATE['index']
            _EP_STATE['index'] += 1
    except Exception as exc:  # noqa: BLE001
        xbmc.log('[%s] epizód-jelölés nem sikerült: %s' % (ADDON_ID, exc), xbmc.LOGDEBUG)
    xbmcplugin.addDirectoryItem(HANDLE, target, item, is_folder)


def _focus_last_episode():
    """A lista megnyitásakor az „itt tartasz” részre ugrik a fókusz (ha van ilyen)."""
    index = _EP_STATE.get('focus', -1)
    if index < 0:
        return
    try:
        monitor = xbmc.Monitor()
        for _ in range(30):
            if monitor.waitForAbort(0.1):
                return
            cid = xbmc.getInfoLabel('System.CurrentControlID')
            if cid and cid.isdigit() and xbmc.getCondVisibility('Container.NumItems') and \
                    xbmc.getCondVisibility('!Window.IsActive(busydialog)'):
                xbmc.executebuiltin('SetFocus(%s,%d,absolute)' % (cid, index + 1))
                return
    except Exception:  # noqa: BLE001
        pass


def finish(content='files', succeeded=True, cache_to_disc=True):
    xbmcplugin.setContent(HANDLE, content)
    xbmcplugin.endOfDirectory(HANDLE, succeeded=succeeded, cacheToDisc=cache_to_disc)
    if content == 'episodes' and succeeded:
        _focus_last_episode()


def show_root():
    add_root_folder(
        '[COLOR FF77D8E8][B]FILMEK[/B][/COLOR]', 'films_menu',
        plot='Mozifilmek, friss megjelenések, műfajok és streamingkatalógusok.'
    )
    add_root_folder(
        '[COLOR FFBF8FFF][B]SOROZATOK[/B][/COLOR]', 'series_menu',
        plot='Sorozatkatalógus, szűrők, keresés és a támogatott sorozatoldalak forrásai.'
    )
    add_root_folder('[COLOR FF66CC88][B]SZŰRŐS KERESÉS[/B][/COLOR]', 'filter', app='mafab',
                    plot='Mafab-szűrő: műfaj, értékelés, korhatár, évek, ország, szolgáltató, kulcsszó; film, sorozat vagy mindkettő.')
    add_root_folder('[COLOR FFE8A0BF][B]SZÍNÉSZEK, RENDEZŐK[/B][/COLOR]', 'people_menu', app='mafab',
                    plot='Keresés színész vagy rendező nevére, népszerű személyek, születésnapok; a személyhez tartozó filmek listája.')
    if ADDON.getSettingBool('adult_enabled'):      # alapból rejtett: Beállítások > Felnőtt (18+)
        add_root_folder('[COLOR FFE76F51][B]+18[/B][/COLOR]', 'adult_menu', icon='adult',
                        plot='Felnőtt tartalom (18 év felett): Mafab 18+ és erotikus listák, valamint a gépre telepített felnőtt bővítményeid. Opcionális PIN a beállításokban.')
    add_root_folder('[COLOR FFD9B15F][B]TV MŰSOR[/B][/COLOR]', 'tv_days', app='mafab',
                    plot='Mai és következő napok tévéműsora: csak filmek és sorozatok, FILM / SOROZAT jelöléssel.')
    finish('files')


ADULT_ADDONS = ()      # a felnőtt-oldalak be vannak építve: resources/lib/adult_sites.py (külső addon nincs)
ADULT_MAFAB = 'https://www.mafab.hu/filmek/filmek/1/?type_series=0&type_movies=1'


def _adult_pin_ok():
    """Ha a beállításokban van 18+ PIN, kérje; üres PIN = nincs kérés. Hibás PIN: üres lista."""
    pin = (ADDON.getSetting('adult_pin') or '').strip()
    if not pin:
        return True
    typed = xbmcgui.Dialog().input('18+ PIN', type=xbmcgui.INPUT_NUMERIC, option=xbmcgui.ALPHANUM_HIDE_INPUT)
    if typed == pin:
        return True
    if typed:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Hibás PIN.', xbmcgui.NOTIFICATION_WARNING, 3000)
    return False


def show_adult_menu():
    """+18: Mafab 18+/erotikus listák és a gépre telepített felnőtt bővítmények (megnyitás, belépési adatokhoz nem nyúlunk)."""
    if not _adult_pin_ok():
        finish('files', succeeded=False)
        return
    add_root_folder('[COLOR FFE76F51][B]Mafab: 18+ korhatárú filmek[/B][/COLOR]', 'list', app='mafab',
                    url=ADULT_MAFAB + '&age=18', kind='film', icon='adult')
    add_root_folder('[COLOR FFE76F51][B]Mafab: erotikus filmek[/B][/COLOR]', 'list', app='mafab',
                    url=ADULT_MAFAB + '&genre=2916', kind='film', icon='adult')
    add_root_folder('[COLOR FFE76F51][B]Mafab: erotikus sorozatok[/B][/COLOR]', 'list', app='mafab',
                    url='https://www.mafab.hu/sorozatok/sorozatok/1/?type_series=1&type_movies=0&genre=2916', kind='series', icon='adult')
    from resources.lib import adult_sites
    for site in adult_sites.SITES:
        add_root_folder('[COLOR FFD9B15F][B]%s[/B][/COLOR]' % site.name, 'adult_site', site=site.id, kind='menu', icon='adult',
                        plot='Beépített felnőtt-oldal: kategóriák, keresés, lejátszás.')
    for addon_id in ADULT_ADDONS:
        if not xbmc.getCondVisibility('System.HasAddon(%s)' % addon_id):
            continue
        try:
            other = xbmcaddon.Addon(addon_id)
            name, icon = other.getAddonInfo('name'), other.getAddonInfo('icon')
        except Exception:  # noqa: BLE001
            name, icon = addon_id, ''
        item = xbmcgui.ListItem(label='[COLOR FFD9B15F][B]%s[/B][/COLOR]' % name)
        if icon:
            item.setArt({'icon': icon, 'thumb': icon})
        item.setProperty('IsPlayable', 'false')
        xbmcplugin.addDirectoryItem(HANDLE, 'plugin://%s/' % addon_id, item, True)
    finish('files')


def show_films_menu():
    add_root_folder('[COLOR FF72D5C9][B]Friss és népszerű filmek[/B][/COLOR]', 'catalog_feed', feed='fresh', part='mozi')
    add_root_folder('[COLOR FFD9B15F][B]Most a mozikban[/B][/COLOR]', 'catalog_feed', feed='cinema')
    add_root_folder('[COLOR FF72D5C9][B]Hamarosan a mozikban[/B][/COLOR]', 'soon', app='mozi',
                    plot='A még nem vetített mozis premierek bemutató szerint (Mozipremierek.hu), a streaming nélkül.')
    add_root_folder('[COLOR FF77D8E8][B]Streaming[/B][/COLOR]', 'streaming_menu')
    add_root_folder('[COLOR FFE8D09A][B]Tévében (ingyen)[/B][/COLOR]', 'tv_films_menu',
                    plot='Ingyenes csatornák filmjei: most megy, visszanézhető, hamarosan (TVkereső).')
    add_root_folder('[COLOR FFE76F51][B]Magyar filmek[/B][/COLOR]', 'hu_menu', app='mafab',
                    plot='Magyar gyártású filmek a Mafab országszűrője alapján: legjobbra értékeltek, korszakok, műfajok. (Koprodukciók is szerepelhetnek.)')
    add_root_folder('Műfajok', 'genres_menu')
    add_root_folder('Megjelenési évek', 'film_years_menu')
    add_root_folder('Keresés', 'catalog_search_prompt', kind='film')
    # A „Teljes forrásmenük” egyelőre nincs a FILMEK menüben (az útvonal megmaradt: action=film_sources_menu).
    finish('files')


FRESH_PARTS = (
    ('mozi', 'Friss és népszerű filmek', ('Mozipremierek.hu', 'TVkereső'), 'A Mozipremierek.hu főoldalán szereplő friss és hamarosan érkező filmek.'),
)


def show_fresh_films_menu():
    for part, label, _sources, plot in FRESH_PARTS:
        add_root_folder(label, 'catalog_feed', plot=plot, feed='fresh', part=part)
    finish('files')


def show_tv_films_menu():
    add_root_folder('[COLOR FFE0605E][B]Most megy a tévében[/B][/COLOR]', 'catalog_feed', feed='tv_now')
    add_root_folder('[COLOR FF72D5C9][B]Tévé premierek[/B][/COLOR]', 'catalog_feed', feed='tv_premier')
    add_root_folder('[COLOR FF66CC88][B]Visszanézhető[/B][/COLOR]', 'catalog_feed', feed='tv_catchup')
    add_root_folder('[COLOR FFD9B15F][B]Hamarosan a tévében[/B][/COLOR]', 'catalog_feed', feed='tv_upcoming')
    finish('files')


def show_cinema_menu():
    add_root_folder('Most a mozikban', 'catalog_feed', feed='cinema')
    add_root_folder('[COLOR FF72D5C9][B]Hamarosan a mozikban[/B][/COLOR]', 'soon', app='mozi',
                    plot='A még nem vetített mozis premierek bemutató szerint (Mozipremierek.hu), a streaming nélkül.')
    finish('files')


def show_streaming_menu():
    add_root_folder('Streaming premierek',
                    'catalog_feed', feed='streaming')
    add_root_folder('Szolgáltató szerint', 'providers', app='mafab', only='film')
    finish('files')


def show_genres_menu():
    """Közös műfajlista: mozis és streaming filmek egyben (Mozipremierek.hu évoldalak)."""
    year = datetime.date.today().year
    try:
        genres = mozi_genres.genre_index(mozi_app.parse_page('/').links, year)
    except Exception as exc:
        xbmc.log('[%s] genre list failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        genres = []
    if not genres:
        xbmcgui.Dialog().notification(ADDON_NAME, 'A mozis műfajlista most nem érhető el.', xbmcgui.NOTIFICATION_WARNING, 4000)
        if not ADDON.getSetting('adult_pin'):
            _add_erotic_genre()
        _add_all_genres()
        finish('files')
        return
    erotic_done = bool(ADDON.getSetting('adult_pin'))      # PIN esetén az erotikus csak a +18 menüben érhető el
    for slug, label in genres:
        if not erotic_done and label.casefold() > 'erotikus':
            _add_erotic_genre()
            erotic_done = True
        add_root_folder(label, 'genre_parts', slug=slug, gname=label)
    if not erotic_done:
        _add_erotic_genre()
    _add_all_genres()
    finish('files')


def _add_all_genres():
    add_root_folder('[COLOR FF66CC88][B]Minden műfaj (Mafab: erotikus, életrajzi, road movie...)[/B][/COLOR]', 'genre_menu', app='mafab',
                    kind='film', plot='A Mafab teljes műfajlistája; a lista a Mafab filmjeit mutatja, nem csak a mozis és streaming premiereket.')


def _add_erotic_genre():
    """Az Erotikus lista csak a +18 menüben van (ott PIN védi); a hétköznapi műfajlistába nem kerül be."""
    return


def show_genre_parts(slug, gname=''):
    add_root_folder('[COLOR FFD9B15F][B]Hamarosan[/B][/COLOR]', 'genre_list', slug=slug, part='soon')
    add_root_folder('[COLOR FF72D5C9][B]Korábbi megjelenések[/B][/COLOR]', 'genre_list', slug=slug, part='past',
                    year=datetime.date.today().year)
    finish('files')


def _genre_year_records(slug, year):
    """Egy műfaj egy évének összevont filmjei (mozis + streaming oldal), egy órára gyorsítótárazva."""
    db = mozi_app._cache_db()
    key = 'mozigenre:%s:%d' % (slug, year)
    cached = db.get_json(key, 3600) if db is not None else None
    if isinstance(cached, list):
        return cached
    parts, errors = [], []
    for path_kind, kind in (('filmek', 'mozi'), ('streaming', 'streaming')):
        try:
            parts.append(mozi_genres.parse_year_page(mozi_app.fetch_page('/%s/%d/%s' % (path_kind, year, slug)), kind))
        except Exception as exc:    # az egyik oldal hiánya (pl. még nincs jövő évi lista) nem hiba
            errors.append(str(exc))
    records = mozi_genres.merge_records(parts)
    if records and db is not None:
        db.set_json(key, records)
    if not records and len(errors) == 2:
        raise RuntimeError(errors[0])
    return records


def _genre_catalog_record(rec):
    return {
        'adapter_id': 'catalog-mozipremierek',
        'adapter_name': 'Mozipremierek.hu',
        'title': rec['title'],
        'year': rec.get('year') or '',
        'url': urljoin(MOZI_BASE + '/', rec['href']),
        'poster': mozi_genres.upgrade_poster(rec.get('poster') or ''),
        'plot': rec.get('plot') or '',
        'badge': mozi_genres.badge(rec),
    }


def genre_list(slug, part, year=None):
    today = datetime.date.today()
    try:
        year = int(year or today.year)
    except (TypeError, ValueError):
        year = today.year
    progress = mozi_app.BackgroundProgress('FLiX ViSiON · MŰFAJ', 'Mozis és streaming premierek letöltése...')
    errors, records = [], []
    try:
        years = [today.year, today.year + 1] if part == 'soon' else [year]
        for index, y in enumerate(years):
            progress.update(10 + 40 * index, '%d. év beolvasása...' % y)
            try:
                records.extend(_genre_year_records(slug, y))
            except Exception as exc:
                errors.append(str(exc))
        progress.update(80, 'Összevonás és rendezés dátum szerint...')
        soon, past = mozi_genres.split_by_date(records, today)
        chosen = soon if part == 'soon' else past
        groups = group_catalog_records([_genre_catalog_record(r) for r in chosen])
    finally:
        progress.close()
    token = save_groups(profile_path(), groups) if groups else ''
    if groups:
        _render_catalog_page(groups, token, 1)
    elif errors and not records:
        xbmcgui.Dialog().notification(ADDON_NAME, 'A lista most nem érhető el.', xbmcgui.NOTIFICATION_WARNING, 4000)
    else:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ebben a műfajban nincs megjeleníthető film.',
                                      xbmcgui.NOTIFICATION_INFO, 4000)
    if part == 'past' and year > today.year - 11:
        add_root_folder('[COLOR FFD9B15F]Korábbi évek → %d[/COLOR]' % (year - 1), 'genre_list',
                        slug=slug, part='past', year=year - 1)
    finish('movies', succeeded=not (errors and not records), cache_to_disc=False)


def show_film_years_menu():
    add_root_folder('Mozis és streamingévek', 'years', app='mozi')
    finish('files')


def show_film_search_menu():
    add_root_folder('Keresés a filmek között', 'catalog_search_prompt', kind='film')
    finish('files')


def show_common_catalog_menu():
    add_root_folder('Friss filmek', 'catalog_feed', feed='fresh')
    add_root_folder('Most a mozikban', 'catalog_feed', feed='cinema')
    add_root_folder('[COLOR FF72D5C9][B]Hamarosan a mozikban[/B][/COLOR]', 'soon', app='mozi',
                    plot='A még nem vetített mozis premierek bemutató szerint (Mozipremierek.hu), a streaming nélkül.')
    add_root_folder('Streaming premierek', 'catalog_feed', feed='streaming')
    add_root_folder('Keresés a filmek között', 'catalog_search_prompt', kind='film')
    finish('files')


def show_film_sources_menu():
    add_root_folder('Mafab.hu · teljes eredeti menü', 'mafab_root', app='mafab')
    add_root_folder('Mozis és streaming premierek · teljes katalógus', 'root', app='mozi')
    add_root_folder('Online filmforrások · Filmek-Sorozatok.hu + CineNuovo.hu',
                    'site_catalog_menu', kind='movies')
    finish('files')


def show_site_catalog_menu(kind='movies'):
    is_series = kind == 'series'
    suffix = 'sorozatok' if is_series else 'filmek'
    for site_id, config in SITES.items():
        add_root_folder('%s · online %s' % (config['name'], suffix),
                        'site_catalog', site_id=site_id,
                        kind='series' if is_series else 'movies')
    finish('files')


def show_series_menu():
    add_root_folder('[COLOR FFBF8FFF][B]Friss és népszerű sorozatok[/B][/COLOR]',
                    'mafab_categories', kind='series')
    add_root_folder('[COLOR FFE76F51][B]Magyar sorozatok[/B][/COLOR]', 'hu_menu', app='mafab', section='series',
                    plot='Magyar gyártású sorozatok a Mafab országszűrője alapján.')
    add_root_folder('[COLOR FFE8D09A][B]Tévében[/B][/COLOR]', 'tv_series_menu',
                    plot='A tévéműsor sorozatai: most megy, visszanézhető, hamarosan (TVkereső); csatorna szerint színezve.')
    add_root_folder('Streaming szolgáltatók', 'providers', app='mafab', only='series')
    add_root_folder('Keresés', 'catalog_search_prompt', kind='series')
    finish('files')


def show_series_filters_menu():
    add_root_folder('Sorozatkategóriák · Mafab.hu', 'mafab_categories', kind='series')
    finish('files')


def show_series_streaming_menu():
    add_root_folder('Szolgáltatói listák · Mafab.hu', 'providers', app='mafab')
    finish('files')


def show_series_search_menu():
    add_root_folder('Keresés a Mafab.hu sorozataiban',
                    'catalog_search_prompt', kind='series')
    add_root_folder('Keresés a Mafab.hu sorozatai között', 'search', app='mafab', n=searchmem.nonce())
    add_root_folder('További keresés és kategóriák', 'mafab_root', app='mafab')
    finish('files')


def show_mozi_films_menu():
    year = datetime.date.today().year
    add_root_folder('[COLOR FF72D5C9][B]Hamarosan a mozikban[/B][/COLOR]', 'soon', app='mozi')
    add_root_folder('Mozis premierek · %d' % year, 'list', app='mozi', path='/filmek/%d/' % year)
    add_root_folder('Mozis műfajok', 'genres', app='mozi', mode='filmek', year=year)
    add_root_folder('Premierévek', 'years', app='mozi')
    finish('files')


def show_mozi_cinema_menu():
    year = datetime.date.today().year
    add_root_folder('[COLOR FF72D5C9][B]Hamarosan a mozikban[/B][/COLOR]', 'soon', app='mozi')
    add_root_folder('Mozis premierfilmek · %d' % year, 'list', app='mozi', path='/filmek/%d/' % year)
    add_root_folder('Mozis műfajok · %d' % year, 'genres', app='mozi', mode='filmek', year=year)
    add_root_folder('További premierévek', 'years', app='mozi')
    finish('files')


def show_mozi_streaming_menu():
    year = datetime.date.today().year
    add_root_folder('Online nézhető filmek · %d' % year, 'list', app='mozi', path='/streaming/%d/' % year)
    add_root_folder('Streaming műfajok · %d' % year, 'genres', app='mozi', mode='streaming', year=year)
    add_root_folder('Streaming szolgáltatók', 'providers', app='mozi', year=year)
    add_root_folder('További streamingévek', 'years', app='mozi')
    finish('files')


def show_mozi_genres_menu(mode):
    year = datetime.date.today().year
    add_root_folder('Műfajok · %d' % year, 'genres', app='mozi', mode=mode, year=year)
    add_root_folder('Másik év vagy kategória', 'years', app='mozi')
    finish('files')


def show_mafab_categories(kind, bucket=''):
    kind = kind if kind in ('film', 'series') else 'film'
    try:
        entries = mafab_app.make_scraper().discover_menu()
    except Exception as exc:
        xbmc.log('[%s] Mafab menu discovery failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        entries = []
    if not entries:
        entries = [(label, urljoin(MAFAB_BASE, path), item_kind)
                   for label, path, item_kind in STATIC_MENU]
    added = 0
    for label, url, item_kind in entries:
        if item_kind != kind:
            continue
        path = urlparse(url).path.lower()
        label_lower = label.casefold()
        if bucket == 'popular' and not any(term in label_lower for term in ('legjobb', 'népszerű')):
            continue
        if bucket == 'new' and not any(term in label_lower for term in ('új filmadatlap', 'új film')):
            continue
        if bucket == 'cinema' and '/cinema/premier/' not in path:
            continue
        if bucket == 'streaming' and not any(term in path for term in ('/vod/', '/netflix/')):
            continue
        add_root_folder('[COLOR FFE8D09A]Mafab.hu[/COLOR] · ' + label,
                        'list', app='mafab', url=url, kind=kind)
        added += 1
    if not added:
        add_root_folder('A Mafab-kategóriák most nem érhetők el', 'mafab_root', app='mafab')
    finish('files')


def profile_path():
    path = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
    if path:
        xbmcvfs.mkdirs(path)
    return path


def _year(value):
    match = re.search(r'\b(?:19|20)\d{2}\b', str(value or ''))
    return match.group(0) if match else ''


CATALOG_FEEDS = {
    'fresh': {'label': 'Friss filmek', 'mafab_bucket': 'new', 'mozi_path': '/'},
    'cinema': {'label': 'Most a mozikban', 'mafab_bucket': 'cinema', 'mozi_path': '/filmek/{year}/'},
    'streaming': {'label': 'Streaming premierek', 'mafab_bucket': 'streaming',
                  'mozi_path': '/streaming/{year}/'},
    # TVkereső (sweet.tv ingyenes csatornák): csak a TVkereső-forrás
    'tv_now': {'label': 'Most megy a tévében', 'mafab_bucket': '', 'mozi_path': ''},
    'tv_premier': {'label': 'Tévé premierek', 'mafab_bucket': '', 'mozi_path': ''},
    'tv_catchup': {'label': 'Visszanézhető a tévében', 'mafab_bucket': '', 'mozi_path': ''},
    'tv_upcoming': {'label': 'Hamarosan a tévében', 'mafab_bucket': '', 'mozi_path': ''},
}


def catalog_feed_spec(feed, year=None):
    if feed not in CATALOG_FEEDS:
        raise ValueError('Ismeretlen közös katalóguskategória.')
    year = int(year or datetime.date.today().year)
    spec = dict(CATALOG_FEEDS[feed])
    spec['feed'] = feed
    spec['mozi_path'] = spec['mozi_path'].format(year=year)
    return spec


def select_mafab_feed_urls(entries, bucket):
    selected = []
    seen = set()
    for label, url, item_kind in entries or []:
        if item_kind != 'film':
            continue
        path = urlparse(url).path.casefold()
        label_text = (label or '').casefold()
        if bucket == 'new' and not any(term in label_text for term in ('új filmadatlap', 'új film')):
            continue
        if bucket == 'cinema' and ('/cinema/premier/' not in path or 'korabbi' in path):
            continue
        if bucket == 'streaming' and not any(term in path for term in ('/vod/', '/netflix/megjelenesek/')):
            continue
        if url not in seen:
            selected.append(url)
            seen.add(url)
    return selected


def _mafab_record(entry):
    title = (entry.get('title') or entry.get('name') or '').strip()
    url = entry.get('url') or entry.get('href') or ''
    if not title or not url or is_placeholder_title(title):
        return None
    if url.startswith('/'):
        url = urljoin('https://www.mafab.hu/', url)
    poster = entry.get('poster') or entry.get('thumb') or entry.get('image') or ''
    plot = entry.get('plot') or entry.get('description') or ''
    return {
        'adapter_id': 'catalog-mafab',
        'adapter_name': 'Mafab.hu',
        'title': title,
        'year': str(entry.get('year') or _year(title)),
        'url': url,
        'poster': poster,
        'plot': plot,
        'is_series': bool(entry.get('is_series') or mafab_app.guess_series(title, plot))
    }


def _mozi_record(entry):
    title = (entry.get('title') or entry.get('text') or '').strip()
    path = entry.get('href') or ''
    if not title or not path:
        return None
    subtitle = entry.get('subtitle') or ''
    body_after_title = str(entry.get('text') or '')
    if title and title in body_after_title:
        body_after_title = body_after_title.split(title, 1)[-1]
    year = entry.get('year') or _year(subtitle) or _year(body_after_title) or _year(title)
    url = urljoin(MOZI_BASE + '/', path)
    poster = entry.get('image') or ''
    if poster:
        poster = mozi_genres.upgrade_poster(urljoin(MOZI_BASE + '/', poster))
    return {
        'adapter_id': 'catalog-mozipremierek',
        'adapter_name': 'Mozipremierek.hu',
        'title': title,
        'year': str(year or ''),
        'url': url,
        'poster': poster,
        'plot': entry.get('subtitle') or entry.get('plot') or ''
    }


def _site_record(site_id, entry):
    config = SERIES_SOURCE_CONFIGS.get(site_id)
    if not config or not entry or not entry.get('title') or not entry.get('url'):
        return None
    return {
        'adapter_id': config['adapter_id'],
        'adapter_name': config['name'],
        'site_id': site_id,
        'title': entry.get('title', '').strip(),
        'year': str(entry.get('year') or _year(entry.get('title'))),
        'url': entry.get('url', ''),
        'poster': entry.get('poster') or '',
        'plot': entry.get('plot') or '',
        'imdb_id': entry.get('imdb_id') or '',
        'is_series': bool(entry.get('is_series')),
    }


def catalog_source_names(group):
    found = {movie.get('adapter_name') for movie in group.get('movies') or [] if movie.get('adapter_name')}
    order = ('Mafab.hu', 'Mozipremierek.hu', 'TVkereső', 'Filmek-Sorozatok.hu', 'CineNuovo.hu', 'Sorozat.cc')
    return [name for name in order if name in found] + sorted(found.difference(order), key=str.casefold)


def catalog_source_label(group):
    return ' + '.join(catalog_source_names(group)) or 'Ismeretlen forrás'


HIDDEN_CARD_SOURCES = ('Mafab.hu', 'Mozipremierek.hu', 'TVkereső')      # alapkatalógus: a duplikátumok már összevonva


def catalog_card_label(group):
    title = group.get('title') or 'Film'
    year = group.get('year') or ''
    year_text = ' [COLOR FFD9B15F](%s)[/COLOR]' % year if year else ''
    names = [name for name in catalog_source_names(group) if name not in HIDDEN_CARD_SOURCES]
    prefix = '[COLOR FF72D5C9][%s][/COLOR]  ' % ' + '.join(names) if names else ''
    badges = [m.get('badge') for m in group.get('movies') or [] if m.get('badge')]
    badge = '  ' + badges[0] if badges else ''
    return '%s%s%s%s' % (prefix, title, year_text, badge)


def group_catalog_records(records):
    """Group same-title/year records, collapse repeats within a site, and keep source pages."""
    groups = group_movies(records, sort=False)
    for group in groups:
        per_source = {}
        for record in group.get('movies') or []:
            source_id = record.get('adapter_id') or record.get('adapter_name') or 'unknown'
            current = per_source.get(source_id)
            if current is None:
                per_source[source_id] = record
                continue
            for key in ('poster', 'plot', 'year', 'adapter_name'):
                if not current.get(key) and record.get(key):
                    current[key] = record[key]
        group['movies'] = list(per_source.values())
        best = group.get('poster') or ''
        for record in group['movies']:
            candidate = record.get('poster') or ''
            if mozi_genres.poster_rank(candidate) > mozi_genres.poster_rank(best):
                best = candidate
        if best:
            group['poster'] = best
    return groups


def _add_catalog_card(group, token, kind='film'):
    title = group.get('title') or 'Film'
    year = group.get('year') or ''
    plot = group.get('plot') or ''
    item = xbmcgui.ListItem(label=catalog_card_label(group))
    try:
        tag = item.getVideoInfoTag()
        tag.setTitle(title)
        if year.isdigit():
            tag.setYear(int(year))
        tag.setMediaType('tvshow' if kind == 'series' else 'movie')
        if plot:
            tag.setPlot(plot)
    except (AttributeError, TypeError):
        item.setInfo('video', {'title': title, 'year': int(year) if year.isdigit() else 0,
                               'mediatype': 'tvshow' if kind == 'series' else 'movie', 'plot': plot})
    art = addon_art()
    if group.get('poster'):
        art.update({'thumb': group['poster'], 'poster': group['poster'], 'icon': group['poster']})
    if group.get('fanart'):
        art['fanart'] = group['fanart']
    elif group.get('poster'):
        art['fanart'] = group['poster']
    item.setArt(art)
    item.setProperty('IsPlayable', 'false')
    sweet = next((src['sweet'] for src in (group.get('movies') or []) if src.get('sweet')), None)
    if sweet:
        item.addContextMenuItems([(
            ('Kapcsolás a csatornára (élő): %s' if sweet.get('live') else 'Visszanézés: %s') % sweet.get('channel', ''),
            'RunPlugin(%s)' % plugin_url('sweet_play', channel=sweet['channel_id'], epg=sweet.get('epg_id') or '',
                                         title=title))])
    if kind != 'series':
        mafab_src = next((src for src in (group.get('movies') or []) if src.get('adapter_id') == 'catalog-mafab'), None)
        murl = (mafab_src or {}).get('url', '')
        ctx = []
        if murl:
            ctx.append(('Keresés eredeti (külföldi) címmel', 'Container.Update(%s)' % plugin_url(
                'alt_hostsearch', url=murl, year=year)))
        ctx.append(('Keresés más címmel…', 'Container.Update(%s)' % plugin_url(
            'alt_hostsearch', url=murl, year=year, manual='1', title='' if murl else title,
            path=group.get('id', ''))))
        item.addContextMenuItems(ctx + ([(
            ('Kapcsolás a csatornára (élő): %s' if sweet.get('live') else 'Visszanézés: %s') % sweet.get('channel', ''),
            'RunPlugin(%s)' % plugin_url('sweet_play', channel=sweet['channel_id'], epg=sweet.get('epg_id') or '',
                                         title=title))] if sweet else []))
    xbmc.log('[%s] shared catalog ListItem title=%s plot_set=%s poster_set=%s fanart_set=%s' % (
        ADDON_ID, title, bool(plot), bool(group.get('poster')),
        bool(group.get('fanart') or group.get('poster'))), xbmc.LOGDEBUG)
    xbmcplugin.addDirectoryItem(
        HANDLE,
        plugin_url('catalog_group', token=token, group_id=group.get('id', ''), kind=kind),
        item,
        True
    )


def _fetch_mafab_feed(bucket):
    scraper = mafab_app.make_scraper()
    errors = []
    try:
        entries = scraper.discover_menu()
    except Exception as exc:
        errors.append('Mafab.hu: %s' % exc)
        entries = [(label, urljoin(MAFAB_BASE, path), kind) for label, path, kind in STATIC_MENU]
    urls = select_mafab_feed_urls(entries, bucket)
    records = []
    for url in urls:
        current = url
        visited = set()
        for _ in range(2):
            if not current or current in visited:
                break
            visited.add(current)
            try:
                items, next_url = scraper.list_page(current, exclude_sidebar=True)
            except Exception as exc:
                errors.append('Mafab.hu: %s' % exc)
                break
            for entry in items or []:
                record = _mafab_record(entry)
                if record and not record.get('is_series') and (bucket != 'new' or _fresh_mafab_worthy(record)):
                    records.append(record)
            current = next_url
    return records, errors


def _fresh_mafab_worthy(record):
    """A Mafab „Új filmadatlapok” minden újonnan felvett adatlapot mutat (tévéműsorok, előadások, régi címek, plakát nélkül).
    A friss listába csak az idei, tavalyi vagy jövő évi évszámmal rendelkező film kerül (a plakát a listán még nem ismert)."""
    try:
        year = int(str(record.get('year') or '')[:4])
    except ValueError:
        return False
    this_year = datetime.date.today().year
    return this_year - 1 <= year <= this_year + 1


def _fetch_tvk_feed(feed):
    """TVkereső: a tévéműsor és a Filmtár filmjei (évszám szerint premier / hamarosan); hiba esetén üres lista."""
    try:
        return tvkereso.feed_records(feed), []
    except Exception as exc:  # noqa: BLE001 - nem hivatalos forrás: ne rontsa el a többi listát
        xbmc.log('[%s] TVkereső lista nem érhető el: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        return [], []


def _fetch_mozi_feed(path):
    parser = mozi_app.parse_page(path)
    return [record for record in (_mozi_record(entry) for entry in (parser.movies or [])) if record], []


def _fetch_site_feed(site_id, kind):
    records, _next_url = catalog_records(site_id, kind)
    return [record for record in (_site_record(site_id, item) for item in records) if record], []


def _fetch_mafab_series_feed():
    scraper = mafab_app.make_scraper()
    try:
        entries = scraper.discover_menu()
    except Exception:
        entries = [(label, urljoin(MAFAB_BASE, path), item_kind)
                   for label, path, item_kind in STATIC_MENU]
    urls = list(dict.fromkeys(url for _label, url, item_kind in entries
                              if item_kind == 'series'))[:8]
    records, errors = [], []
    for url in urls:
        current, visited = url, set()
        for _ in range(2):
            if not current or current in visited:
                break
            visited.add(current)
            try:
                items, next_url = scraper.list_page(current, exclude_sidebar=True)
            except Exception as exc:
                errors.append('Mafab.hu: %s' % exc)
                break
            for entry in items or []:
                record = _mafab_record(entry)
                if record:
                    record['is_series'] = True
                    records.append(record)
            current = next_url
    return records, errors


def fetch_series_catalog(on_source_done=None):
    """Fetch the canonical series catalog from Mafab; other sites stay supplemental."""
    jobs = {'Mafab.hu': _fetch_mafab_series_feed}
    results, errors = {}, []
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {pool.submit(fetch): name for name, fetch in jobs.items()}
        for future in as_completed(futures):
            name = futures[future]
            try:
                records, source_errors = future.result()
            except Exception as exc:
                records, source_errors = [], ['%s: %s' % (name, exc)]
            results[name] = records or []
            errors.extend(source_errors or [])
            if on_source_done:
                on_source_done(name, len(results[name]), source_errors or [])
    # a filmes listákba nem kerülhet sorozat: azok a SOROZATOK menüben vannak
    records = [record for name in jobs for record in results.get(name, []) if not record.get('is_series')]
    return group_catalog_records(records), errors


def _interleave_records(first, second):
    mixed = []
    for index in range(max(len(first), len(second))):
        if index < len(first):
            mixed.append(first[index])
        if index < len(second):
            mixed.append(second[index])
    return mixed


def fetch_catalog_feed(feed, year=None, on_source_done=None, only=None):
    spec = catalog_feed_spec(feed, year)
    if feed.startswith('tv_'):
        jobs = {'TVkereső': lambda: _fetch_tvk_feed(feed)}
    else:
        jobs = {
            'Mafab.hu': lambda: _fetch_mafab_feed(spec['mafab_bucket']),
            'Mozipremierek.hu': lambda: _fetch_mozi_feed(spec['mozi_path']),
            'TVkereső': lambda: _fetch_tvk_feed(feed),
        }
    if only:
        jobs = {name: fetch for name, fetch in jobs.items() if name in only}
    results = {}
    errors = []
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {pool.submit(fetch): name for name, fetch in jobs.items()}
        for future in as_completed(futures):
            name = futures[future]
            try:
                records, source_errors = future.result()
            except Exception as exc:
                records, source_errors = [], ['%s: %s' % (name, exc)]
            results[name] = records or []
            errors.extend(source_errors or [])
            if on_source_done:
                on_source_done(name, len(results[name]), source_errors or [])
    records = [record for name in jobs for record in results.get(name, [])]
    return group_catalog_records(records), errors


def _search_mafab(query, kind='film'):
    items, _next_url = mafab_app.make_scraper().search(query)
    records = []
    for entry in items or []:
        record = _mafab_record(entry)
        if not record:
            continue
        if kind == 'series' and not record.get('is_series'):
            continue
        if kind != 'series' and record.get('is_series'):
            continue
        records.append(record)
    return records


def _search_mozi(query):
    entries = mozi_app.search_catalog(query)
    return [record for record in (_mozi_record(entry) for entry in (entries or [])) if record]


def _search_site(site_id, query, kind):
    records = search_site(site_id, query, kind)
    return [record for record in (_site_record(site_id, item) for item in records) if record]


def search_catalog_records(query, kind='film', on_source_done=None):
    jobs = {'Mafab.hu': lambda: _search_mafab(query, kind)}
    if kind != 'series':
        jobs['Mozipremierek.hu'] = lambda: _search_mozi(query)
        # Filmek-Sorozatok.hu és CineNuovo.hu adapterként működik (forráskeresés), a katalógus Mafab-alapú
    results = {}
    errors = []
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {pool.submit(search): name for name, search in jobs.items()}
        for future in as_completed(futures):
            name = futures[future]
            try:
                results[name] = future.result() or []
                source_errors = []
            except Exception as exc:
                results[name] = []
                source_errors = ['%s: %s' % (name, exc)]
                errors.extend(source_errors)
                xbmc.log('[%s] unified catalog search failed: %s' % (ADDON_ID, source_errors[0]), xbmc.LOGWARNING)
            if on_source_done:
                on_source_done(name, len(results[name]), source_errors)
    records = [record for name in jobs for record in results.get(name, [])]
    return group_catalog_records(records), errors


def _show_catalog_results(groups, errors=None, empty_message='Nem található film a közös katalógusban.', kind='film'):
    errors = errors or []
    if not groups:
        message = empty_message
        if errors:
            message = 'A keresés vagy lista most nem érhető el egyik forrásból sem.'
        xbmcgui.Dialog().notification(ADDON_NAME, message, xbmcgui.NOTIFICATION_WARNING if errors else xbmcgui.NOTIFICATION_INFO, 5000)
        finish('tvshows' if kind == 'series' else 'movies', succeeded=not bool(errors), cache_to_disc=False)
        return
    token = save_groups(profile_path(), groups)
    if kind == 'series':
        _render_catalog_page(groups, token, 1, kind)
    else:
        _render_catalog_page(groups, token, 1)
    if errors:
        failed_sources = ', '.join(dict.fromkeys(error.split(':', 1)[0] for error in errors))
        xbmcgui.Dialog().notification(
            ADDON_NAME, 'Részleges eredmény; hibás forrás: %s' % failed_sources,
            xbmcgui.NOTIFICATION_WARNING, 5000
        )
    finish('tvshows' if kind == 'series' else 'movies', cache_to_disc=False)


def _enrich_catalog_groups(groups, detect_series=False):
    """Fill missing visible Mafab card metadata using the legacy list loader/cache."""
    candidates = {}
    for group in groups:
        if (not detect_series and group.get('plot')
                and mozi_genres.poster_rank(group.get('poster')) >= 500):
            continue        # van leírás és elég éles plakát
        for source in group.get('movies') or []:
            if source.get('adapter_id') != 'catalog-mafab':
                continue
            url = source.get('url')
            if url:
                candidates.setdefault(url, (group, source))
                break
    if not candidates:
        return

    # load_metas applies the existing fetch_meta/meta_limit settings, parallel
    # requests and the seven-day Mafab details cache used by the working addon.
    metas = mafab_app.load_metas(list(candidates), everything=detect_series)
    for url, (group, source) in candidates.items():
        meta = metas.get(url) or {}
        parsed_url = urlparse(url)
        safe_url = '%s%s' % (parsed_url.netloc, parsed_url.path)
        xbmc.log('[%s] Mafab shared-card metadata URL=%s plot=%s poster=%s fanart=%s' % (
            ADDON_ID, safe_url, bool(meta.get('plot')), bool(meta.get('poster')),
            bool(meta.get('fanart'))), xbmc.LOGDEBUG)
        if not group.get('plot'):
            group['plot'] = meta.get('plot') or source.get('plot') or ''
        if not group.get('poster'):
            group['poster'] = meta.get('poster') or source.get('poster') or ''
        elif mozi_genres.poster_rank(meta.get('poster')) > mozi_genres.poster_rank(group['poster']):
            group['poster'] = meta['poster']        # az adatlap képe élesebb, mint a kártyáé
        if not group.get('fanart'):
            group['fanart'] = meta.get('fanart') or meta.get('poster') or group.get('poster') or ''
        if not source.get('plot'):
            source['plot'] = meta.get('plot') or ''
        if not source.get('poster'):
            source['poster'] = meta.get('poster') or ''
        if not source.get('fanart'):
            source['fanart'] = meta.get('fanart') or meta.get('poster') or ''
        if meta.get('is_series') is True:
            group['_series'] = True         # az adatlap szerint sorozat (vagy évadlap): a filmes listából kiesik


def _render_catalog_page(groups, token, page, kind='film'):
    try:
        page = int(page or 1)
    except (TypeError, ValueError):
        page = 1
    pages = max(1, (len(groups) + CATALOG_PAGE_SIZE - 1) // CATALOG_PAGE_SIZE)
    page = min(max(1, page), pages)
    start = (page - 1) * CATALOG_PAGE_SIZE
    visible_groups = groups[start:start + CATALOG_PAGE_SIZE]
    _enrich_catalog_groups(visible_groups, detect_series=(kind != 'series'))
    if kind != 'series':
        visible_groups = [group for group in visible_groups if not group.get('_series')]
    for group in visible_groups:
        if kind == 'series':
            _add_catalog_card(group, token, kind)
        else:
            _add_catalog_card(group, token)
    if page < pages:
        if kind == 'series':
            add_root_folder('További találatok → (%d/%d)' % (page + 1, pages),
                            'catalog_page', token=token, page=page + 1, kind=kind)
        else:
            add_root_folder('További találatok → (%d/%d)' % (page + 1, pages),
                            'catalog_page', token=token, page=page + 1)


def catalog_page(token, page, kind='film'):
    groups = load_groups(profile_path(), token)
    if groups is None:
        xbmcgui.Dialog().notification(ADDON_NAME, 'A katalóguslista lejárt. Nyisd meg újra a kategóriát.',
                                      xbmcgui.NOTIFICATION_WARNING, 4000)
        finish('files', succeeded=False)
        return
    if kind == 'series':
        _render_catalog_page(groups, token, page, kind)
    else:
        _render_catalog_page(groups, token, page)
    finish('tvshows' if kind == 'series' else 'movies', cache_to_disc=False)


def catalog_feed(feed, part=''):
    try:
        spec = catalog_feed_spec(feed)
    except ValueError:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ismeretlen közös kategória.', xbmcgui.NOTIFICATION_WARNING, 4000)
        finish('files', succeeded=False)
        return
    only, label = None, spec['label']
    for key, part_label, part_sources, _plot in FRESH_PARTS:
        if feed == 'fresh' and part == key:
            only, label = part_sources, part_label
    # Visszalépéskor Kodi újrafuttatja a listát: tíz percig a legutóbbi eredményt adjuk vissza (nem 14-30 mp)
    db = mozi_app._cache_db()
    cache_key = 'catalogfeed:%s:%s:%s' % (feed, part, datetime.date.today().isoformat())
    cached = db.get_json(cache_key, 600) if db is not None else None
    if isinstance(cached, list) and cached:
        xbmc.log('[%s] catalog feed %s/%s from cache (%d groups)' % (ADDON_ID, feed, part, len(cached)), xbmc.LOGINFO)
        _show_catalog_results(cached, [], 'Ebben a kategóriában most nincs megjeleníthető film.')
        return
    progress = mozi_app.BackgroundProgress('FLiX ViSiON · ' + label, 'A filmforrások előkészítése...')
    completed = [0]
    expected_sources = len(only) if only else (1 if feed.startswith('tv_') else 3)
    groups, errors = [], []
    try:
        def report(name, count, source_errors):
            completed[0] += 1
            status_text = 'hiba' if source_errors else '%d cím' % count
            percent = min(92, 18 + int(74 * completed[0] / expected_sources))
            progress.update(percent, '%s beolvasva: %s' % (name, status_text))
        progress.update(10, 'Friss és kategóriába illő forráslisták keresése...')
        groups, errors = fetch_catalog_feed(feed, on_source_done=report, only=only)
        progress.update(95, 'Duplikátumok összevonása, forráscímkék előkészítése...')
    except Exception as exc:
        errors = ['Közös katalógus: %s' % exc]
        xbmc.log('[%s] catalog feed failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
    finally:
        progress.close()
    if groups and not errors and db is not None:
        try:
            db.set_json(cache_key, groups)
        except (TypeError, ValueError):
            pass
    _show_catalog_results(groups, errors, 'Ebben a kategóriában most nincs megjeleníthető film.')


HISTORY_LIMIT = 15


def _history_file():
    return os.path.join(profile_path(), 'search_history.json')


def load_search_history(kind='film'):
    try:
        with open(_history_file(), 'r', encoding='utf-8') as handle:
            data = json.load(handle)
        items = (data.get(kind) if isinstance(data, dict) else None) or []
        return [q for q in items if isinstance(q, str) and q.strip()]
    except (IOError, OSError, ValueError):
        return []


def _save_search_history(kind, items):
    try:
        try:
            with open(_history_file(), 'r', encoding='utf-8') as handle:
                data = json.load(handle)
            if not isinstance(data, dict):
                data = {}
        except (IOError, OSError, ValueError):
            data = {}
        data[kind] = items
        with open(_history_file(), 'w', encoding='utf-8') as handle:
            json.dump(data, handle, ensure_ascii=False)
    except (IOError, OSError) as exc:
        xbmc.log('[%s] search history save failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)


def remember_search(kind, query):
    query = (query or '').strip()
    if not query:
        return
    items = [q for q in load_search_history(kind) if q.casefold() != query.casefold()]
    _save_search_history(kind, ([query] + items)[:HISTORY_LIMIT])


def forget_search(kind, query):
    _save_search_history(kind, [q for q in load_search_history(kind) if q != query])
    xbmc.executebuiltin('Container.Refresh')


def clear_search_history(kind):
    _save_search_history(kind, [])
    xbmcgui.Dialog().notification(ADDON_NAME, 'A keresési előzmények törölve.', xbmcgui.NOTIFICATION_INFO, 3000)
    xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
    xbmc.executebuiltin('Container.Refresh')


def catalog_search_prompt(kind='film'):
    """Előzményekkel: új keresés + korábbi keresések (törölhetők). Előzmény nélkül azonnal a beviteli ablak."""
    history = load_search_history(kind)
    if not history:
        catalog_search_new(kind)
        return
    add_root_folder('[COLOR FF72D5C9][B]Új keresés…[/B][/COLOR]', 'catalog_search_new', kind=kind, n=searchmem.nonce())
    for query in history:
        item = xbmcgui.ListItem(label=query)
        item.setArt(dict(addon_art(), **icon_art('history')))
        item.addContextMenuItems([('Törlés az előzményből', 'RunPlugin(%s)' % plugin_url(
            'search_history_delete', q=query, kind=kind))])
        xbmcplugin.addDirectoryItem(HANDLE, plugin_url('catalog_search', q=query, kind=kind), item, True)
    add_root_folder('[COLOR FFE0605E]Előzmények törlése[/COLOR]', 'search_history_clear', kind=kind)
    finish('files', cache_to_disc=False)


def catalog_search_new(kind='film', n=None):
    label = 'Keresés a Mafab sorozatkatalógusában' if kind == 'series' else \
        'Közös keresés a filmkatalógusokban'
    query = searchmem.recall('cat' + kind, n)
    if not query:
        query = xbmcgui.Dialog().input(label, type=xbmcgui.INPUT_ALPHANUM)
        query = (query or '').strip()
        if query:
            searchmem.remember('cat' + kind, n, query)
    if query:
        # Közvetlenül jelenítjük meg az eredményt: egy lezáratlan mappából indított
        # Container.Update-et a Kodi 21 hibásnak veszi, és üres listával visszalép.
        catalog_search(query, kind)
    else:
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)


def catalog_search(query, kind='film'):
    query = (query or '').strip()
    if not query:
        catalog_search_new(kind)
        return
    remember_search(kind, query)
    empty = ('Nincs sorozattalálat erre: ' if kind == 'series' else 'Nincs filmtalálat erre: ') + query
    db = mozi_app._cache_db()      # visszalépéskor Kodi újrafuttatja a keresést: tíz percig a korábbi eredmény jön
    cache_key = 'catalogsearch:%s:%s' % (kind, query.casefold())
    cached = db.get_json(cache_key, 600) if db is not None else None
    if isinstance(cached, list) and cached:
        xbmc.log('[%s] catalog search "%s" from cache (%d groups)' % (ADDON_ID, query, len(cached)), xbmc.LOGINFO)
        _show_catalog_results(cached, [], empty, kind=kind)
        return
    heading = 'FLiX ViSiON · KÖZÖS KERESÉS'
    progress = mozi_app.BackgroundProgress(heading, 'Keresés előkészítése...')
    completed = [0]
    groups, errors = [], []
    try:
        def report(name, count, source_errors):
            completed[0] += 1
            message = 'hiba' if source_errors else '%d találat' % count
            progress.update(50 + completed[0] * 20, '%s keresése kész: %s' % (name, message))
        start_message = 'Mafab.hu sorozatkeresése indul...' \
            if kind == 'series' else \
            'Mafab és Mozipremierek keresése indul...'
        progress.update(12, start_message)
        groups, errors = search_catalog_records(query, kind, report)
        progress.update(96, 'Találatok deduplikálása és forráscímkézése...')
    except Exception as exc:
        errors = ['Közös keresés: %s' % exc]
        xbmc.log('[%s] unified catalog search failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
    finally:
        progress.close()
    if groups and not errors and db is not None:
        try:
            db.set_json(cache_key, groups)
        except (TypeError, ValueError):
            pass
    _show_catalog_results(groups, errors, empty, kind=kind)


def combined_catalog():
    """Backward-compatible route for the former catalogue test entry."""
    catalog_feed('fresh')


def _search_series_source(site_id, query):
    if site_id == sorozat_cc.SITE_ID:
        return sorozat_cc.search_series(query)
    if site_id == DMDAMEDIA_SITE_ID:
        return dmdamedia_adapter.search_series(query)
    if site_id == FILMEZEK_SITE_ID:
        return filmezek_search_series(query)
    if site_id == MOZIPONT_SITE_ID:
        return mozipont_search_series(query)
    if site_id == SRZT_SITE_ID:
        return srzt_search_series(query)
    if site_id == REFILMEK_SITE_ID:
        return refilmek_search_series(query)
    if site_id == HDMOZI_SITE_ID:
        return hdmozi_search_series(query)
    if site_id == JOBBMINTATV_SITE_ID:
        return jobbmintatv_search_series(query)
    if site_id == SOROZAT365_SITE_ID:
        return sorozat365_search_series(query)
    if site_id == FILMIHU_SITE_ID:
        return filmihu_search_series(query)
    return search_site(site_id, query, 'series')


def _series_source_title_keys(site_id, entry):
    if site_id == sorozat_cc.SITE_ID:
        return sorozat_cc.get_series_title_keys(entry.get('url', ''), entry.get('title') or '')
    if site_id == DMDAMEDIA_SITE_ID:
        return dmdamedia_adapter.get_series_title_keys(entry.get('url', ''), entry.get('title') or '')
    if site_id == FILMEZEK_SITE_ID:
        return filmezek_get_series_title_keys(entry.get('url', ''), entry.get('title') or '')
    if site_id == MOZIPONT_SITE_ID:
        return mozipont_get_series_title_keys(entry.get('url', ''), entry.get('title') or '')
    if site_id == SRZT_SITE_ID:
        return srzt_get_series_title_keys(entry.get('url', ''), entry.get('title') or '')
    if site_id == REFILMEK_SITE_ID:
        return refilmek_get_series_title_keys(entry.get('url', ''), entry.get('title') or '')
    if site_id == HDMOZI_SITE_ID:
        return hdmozi_get_series_title_keys(entry.get('url', ''), entry.get('title') or '')
    if site_id == JOBBMINTATV_SITE_ID:
        return jobbmintatv_get_series_title_keys(entry.get('url', ''), entry.get('title') or '')
    if site_id == SOROZAT365_SITE_ID:
        return sorozat365_get_series_title_keys(entry.get('url', ''), entry.get('title') or '')
    if site_id == FILMIHU_SITE_ID:
        return filmihu_get_series_title_keys(entry.get('url', ''), entry.get('title') or '')
    return get_series_title_keys(site_id, entry.get('url', ''), entry.get('title') or '')


def _series_bg_fallback():
    """Régi (háttér) folyamatjelző; a make_search_progress create()-et hív rajta, a konstruktor már létrehozta."""
    class _Bg(mozi_app.BackgroundProgress):
        def create(self, *args, **kwargs):
            pass
    return _Bg('FLiX ViSiON · SOROZATFORRÁSOK', 'Mafab címadatok és eredeti cím betöltése...')


def _completed_ticking(futures, tick=None, interval=0.25):
    """as_completed, de várakozás közben is időnként hívja a tick()-et (a vizuális ablak animációjához)."""
    from concurrent.futures import wait, FIRST_COMPLETED
    pending = set(futures)
    while pending:
        done, pending = wait(pending, timeout=interval if tick else None, return_when=FIRST_COMPLETED)
        if tick:
            try:
                tick()
            except Exception:  # noqa: BLE001
                pass
        for future in done:
            yield future


def _find_supplemental_series_sources(group, original_title='', progress_callback=None,
                                      expected_imdb_id='', site_callback=None, tick=None):
    """Find exact title/alias matches on supported sites without adding catalog rows."""
    titles = [group.get('title') or '']
    for source in group.get('movies') or []:
        if source.get('adapter_id') in ('catalog-mafab', tvkereso.ADAPTER_ID):
            titles.extend((source.get('title') or '', source.get('originaltitle') or source.get('original_title') or ''))
    titles.append(original_title or '')
    titles = list(dict.fromkeys(title.strip() for title in titles if title and title.strip()))
    target_keys = set()
    for title in titles:
        target_keys.update(series_title_keys(title))
    if not target_keys:
        return []

    queries, seen_queries = [], set()
    for title in titles:
        key = title.casefold()
        if key not in seen_queries:
            seen_queries.add(key)
            queries.append(title)
    search_jobs = [(site_id, query) for site_id in SERIES_SOURCE_CONFIGS for query in queries]
    candidates, seen_urls = [], set()
    if search_jobs:
        completed = 0
        with ThreadPoolExecutor(max_workers=min(4, len(search_jobs))) as pool:
            futures = {pool.submit(_search_series_source, site_id, query): (site_id, query)
                       for site_id, query in search_jobs}
            site_hits = {}
            for future in _completed_ticking(futures, tick):
                site_id, query = futures[future]
                try:
                    records = future.result() or []
                except Exception as exc:
                    xbmc.log('[%s] supplemental series search failed (%s): %s' %
                             (ADDON_ID, SERIES_SOURCE_CONFIGS[site_id]['name'], exc), xbmc.LOGWARNING)
                    records = []
                completed += 1
                if site_callback:
                    site_hits[site_id] = site_hits.get(site_id, 0) + len(records)
                    try:
                        site_callback(SERIES_SOURCE_CONFIGS[site_id]['name'], site_hits[site_id],
                                      completed, len(search_jobs))
                    except Exception:  # noqa: BLE001
                        pass
                if progress_callback:
                    percent = 25 + int(40 * completed / len(search_jobs))
                    progress_callback(percent, '%s · „%s” keresése: %d oldal' %
                                       (SERIES_SOURCE_CONFIGS[site_id]['name'], query, len(records)))
                for entry in records:
                    url = entry.get('url') or ''
                    if not url or url in seen_urls:
                        continue
                    seen_urls.add(url)
                    candidates.append((site_id, entry))

    matched, unresolved = [], []
    for site_id, entry in candidates:
        candidate_imdb = str(entry.get('imdb_id') or '').strip().lower()
        if (site_id == DMDAMEDIA_SITE_ID and expected_imdb_id and candidate_imdb
                and candidate_imdb != str(expected_imdb_id).strip().lower()):
            continue
        candidate_keys = series_title_keys(entry.get('title') or '')
        if target_keys.intersection(candidate_keys):
            record = _site_record(site_id, entry)
            if record:
                matched.append(record)
        else:
            unresolved.append((site_id, entry))

    # Only inspect candidate detail pages when their visible title is not enough;
    # this is where pages may explicitly state a localized/original-title pair.
    detail_jobs = unresolved[:24]
    if detail_jobs:
        if progress_callback:
            progress_callback(70, '%d adatlap részletes címazonosítóinak ellenőrzése...' % len(detail_jobs))
        completed = 0
        with ThreadPoolExecutor(max_workers=min(6, len(detail_jobs))) as pool:
            futures = {pool.submit(_series_source_title_keys, site_id, entry): (site_id, entry)
                       for site_id, entry in detail_jobs}
            for future in _completed_ticking(futures, tick):
                site_id, entry = futures[future]
                candidate_imdb = str(entry.get('imdb_id') or '').strip().lower()
                if (site_id == DMDAMEDIA_SITE_ID and expected_imdb_id and candidate_imdb
                        and candidate_imdb != str(expected_imdb_id).strip().lower()):
                    continue
                try:
                    candidate_keys = future.result() or set()
                except Exception as exc:
                    xbmc.log('[%s] supplemental series metadata unavailable (%s): %s' %
                             (ADDON_ID, SERIES_SOURCE_CONFIGS[site_id]['name'], exc), xbmc.LOGDEBUG)
                    candidate_keys = set()
                completed += 1
                if progress_callback:
                    percent = 70 + int(22 * completed / len(detail_jobs))
                    progress_callback(percent, '%s · alias- és eredeticím-egyezés ellenőrizve' %
                                       SERIES_SOURCE_CONFIGS[site_id]['name'])
                if target_keys.intersection(candidate_keys):
                    record = _site_record(site_id, entry)
                    if record:
                        matched.append(record)

    unique, seen = [], set()
    for record in matched:
        if record['url'] not in seen:
            seen.add(record['url'])
            unique.append(record)
    return unique


def _open_film_group_directly(group, sources):
    """Film kártya: nincs köztes mappa, rögtön az adapteres forráskeresés (hostlista).
    Az adapterkeresés cím alapján minden forrást (Filmek-Sorozatok, CineNuovo is) végigkeres."""
    title = group.get('title') or 'Film'
    year = str(group.get('year') or '')
    mafab = next((s for s in sources if s.get('adapter_id') == 'catalog-mafab'), None)
    mozi = next((s for s in sources if s.get('adapter_id') == 'catalog-mozipremierek'), None)
    if mafab:
        mafab_app.film(mafab.get('url', ''), mafab.get('title') or title, year, '',
                       fallback={'plot': group.get('plot') or '', 'poster': group.get('poster') or ''})
    elif mozi:
        path = urlparse(mozi.get('url', '')).path
        mozi_app.show_movie(path, year, related=False)
    elif next((x for x in sources if x.get('adapter_id') == tvkereso.ADAPTER_ID), None):
        tvk_film(next(x for x in sources if x.get('adapter_id') == tvkereso.ADAPTER_ID), group)
    elif sources:
        source = sources[0]
        site_movie(SITE_ID_BY_ADAPTER.get(source.get('adapter_id'), ''), source.get('url', ''),
                   source.get('title') or title, year, source.get('plot') or group.get('plot') or '',
                   source.get('poster') or group.get('poster') or '')
    else:
        finish('files', succeeded=False)


def _tvk_series_meta(source):
    """A TVkereső-sorozat adatai a sorozatforrás-kereséshez (eredeti cím, IMDb, kép, szereplők)."""
    meta = {'plot': source.get('plot') or '', 'poster': source.get('poster') or '', 'fanart': source.get('fanart') or '',
            'originaltitle': source.get('original_title') or ''}
    if source.get('tvk_id'):
        data = tvkereso.detail(source['tvk_id'])
        info = data.get('title') or {}
        meta['plot'] = info.get('overview') or meta['plot']
        meta['originaltitle'] = info.get('original_name') or meta['originaltitle']
        meta['imdbnumber'] = info.get('imdb_id') or ''
        meta['fanart'] = info.get('backdrop') or meta['fanart']
        meta['directors'] = [m['name'] for m in data.get('makers') or [] if m.get('role') == 'director'][:2]
        meta['cast'] = [c['name'] for c in data.get('cast') or [] if c.get('name')][:12]
        meta['cast_photos'] = {c['name']: c['picture'] for c in data.get('cast') or []
                               if c.get('name') and c.get('picture')}
        meta['stills'] = list((data.get('images') or {}).get('backdrops') or [])[:12]
    return meta


def series_tv_feed(feed):
    """Sorozatok a tévéműsorból (TVkereső): most megy / visszanézhető / hamarosan; ingyenes és nem ingyenes csatorna."""
    label = CATALOG_FEEDS.get(feed, {}).get('label', 'Sorozatok a tévében')
    progress = mozi_app.BackgroundProgress('FLiX ViSiON · ' + label, 'A tévéműsor sorozatainak lekérése...')
    groups, errors = [], []
    try:
        records, _errs = _fetch_tvk_series(feed)
        groups = group_catalog_records(records)
    except Exception as exc:  # noqa: BLE001
        errors = ['TVkereső: %s' % exc]
    finally:
        progress.close()
    _show_catalog_results(groups, errors, 'Most nincs ilyen sorozat a tévéműsorban.', kind='series')


def _fetch_tvk_series(feed):
    try:
        return tvkereso.series_records(feed), []
    except Exception as exc:  # noqa: BLE001
        xbmc.log('[%s] TVkereső sorozatlista nem érhető el: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        return [], []


def sweet_play(channel, epg, title):
    """Jobb klikkes menü: az ingyenes (sweet.tv) csatorna élő adása vagy az adott adás visszanézése."""
    from resources.lib.adapters import sweettv as _sw
    import sys as _sys
    module = _sys.modules['resources.lib.adapters.sweettv']
    try:
        stream = module.open_stream(channel, epg or None)
    except Exception as exc:  # noqa: BLE001
        xbmcgui.Dialog().notification('Sweet.tv', 'Nem sikerült megnyitni: %s' % exc, xbmcgui.NOTIFICATION_ERROR, 5000)
        return
    stream = hosts.apply_hls_adaptive(stream, 'sweet.tv')
    path = stream.get('path') if isinstance(stream, dict) else stream
    item = xbmcgui.ListItem(label=title, path=path)
    if isinstance(stream, dict):
        for key, value in stream['props'].items():
            item.setProperty(key, value)
    xbmc.Player().play(path, item)


def show_tv_series_menu():
    add_root_folder('[COLOR FFE0605E][B]Most megy a tévében[/B][/COLOR]', 'tv_series_feed', feed='tv_now')
    add_root_folder('[COLOR FF72D5C9][B]Tévé premierek[/B][/COLOR]', 'tv_series_feed', feed='tv_premier')
    add_root_folder('[COLOR FF66CC88][B]Visszanézhető[/B][/COLOR]', 'tv_series_feed', feed='tv_catchup')
    add_root_folder('[COLOR FFD9B15F][B]Hamarosan a tévében[/B][/COLOR]', 'tv_series_feed', feed='tv_upcoming')
    finish('files')


def tvk_film(source, group):
    """TVkereső-találat (nincs Mafab/Mozipremierek-oldala): a TMDb-adatokkal (leírás, szereplők, hossz, előzetes)
    ugyanaz a film-adatlap és hostkeresés, mint a többi film."""
    title = source.get('title') or group.get('title') or 'Film'
    year = str(source.get('year') or group.get('year') or '')
    poster = source.get('poster') or group.get('poster') or ''
    meta = {'title': title, 'year': year, 'plot': source.get('plot') or group.get('plot') or '', 'poster': poster,
            'fanart': source.get('fanart') or group.get('fanart') or poster, 'mediatype': 'movie',
            'original_title': source.get('original_title') or '', 'duration': source.get('duration')}
    trailer_ids = []
    if source.get('tvk_id'):
        data = tvkereso.detail(source['tvk_id'])
        info = data.get('title') or {}
        meta['plot'] = info.get('overview') or meta['plot']
        meta['original_title'] = info.get('original_name') or meta['original_title']
        meta['duration'] = (int(info.get('runtime') or 0) * 60) or meta['duration']
        meta['imdbnumber'] = info.get('imdb_id') or ''
        meta['genres'] = list(info.get('genres') or [])
        meta['fanart'] = info.get('backdrop') or meta['fanart']
        meta['directors'] = [m['name'] for m in data.get('makers') or [] if m.get('role') == 'director'][:2]
        meta['cast'] = [c['name'] for c in data.get('cast') or [] if c.get('name')][:12]
        meta['cast_photos'] = {c['name']: c['picture'] for c in data.get('cast') or [] if c.get('name') and c.get('picture')}
        meta['cast_photos'].update({m['name']: m['picture'] for m in data.get('makers') or []
                                    if m.get('name') and m.get('picture')})
        meta['stills'] = list((data.get('images') or {}).get('backdrops') or [])[:12]
        found = re.search(r'(?:v=|youtu\.be/|embed/)([\w-]{11})', str(data.get('trailer') or ''))
        if found:
            trailer_ids.append(found.group(1))
    hosts.META = dict(meta)
    shown = '%s (%s)' % (title, year) if year else title
    seen = set()
    for vid in trailer_ids:
        if vid not in seen:
            seen.add(vid)
            mafab_app.add_playable('%s - %s [TVkereső]' % ('Előzetes', shown), mafab_app.build_url(action='yt', id=vid),
                                   poster, meta['plot'], year=year or None, meta=meta, title=title)
    extra, runtime = mafab_app.mozi_trailers(title, year)
    if runtime >= 10 and not hosts.META.get('duration'):
        hosts.META['duration'] = runtime * 60
    for vid, vtitle in extra:
        if vid not in seen:
            seen.add(vid)
            mafab_app.add_playable('%s - %s [Mozipremierek]' % ('Előzetes', vtitle or shown),
                                   mafab_app.build_url(action='yt', id=vid), poster, meta['plot'],
                                   year=year or None, meta=meta, title=title)
    hosts.add_adapter_hosts(title, source.get('url') or 'tvkereso/%s' % title)
    finish('videos', cache_to_disc=False)


def catalog_group(token, group_id, kind='film'):
    group = load_group(profile_path(), token, group_id)
    if not group:
        xbmcgui.Dialog().notification(ADDON_NAME, 'A filmcsoport lejárt. Frissítsd a közös listát.',
                                      xbmcgui.NOTIFICATION_WARNING, 4000)
        finish('files', succeeded=False)
        return

    scraper = None
    source_records = list(group.get('movies') or [])
    metadata_by_url = {}
    if kind == 'series':
        mafab_source = next((source for source in source_records
                             if source.get('adapter_id') == 'catalog-mafab'), None)
        if mafab_source is None:        # csak TVkereső-találat: a TMDb-adatok adják a címazonosítást
            mafab_source = next((source for source in source_records
                                 if source.get('adapter_id') == tvkereso.ADAPTER_ID), None)
        if mafab_source:
            murl = mafab_source.get('url', '')
            if mafab_source.get('adapter_id') == tvkereso.ADAPTER_ID:
                murl = ''
                metadata_by_url[murl] = _tvk_series_meta(mafab_source)
            else:
                try:
                    scraper = mafab_app.make_scraper()
                    metadata_by_url[murl] = scraper.get_meta(murl) or {}
                except Exception as exc:
                    metadata_by_url[murl] = {}
                    xbmc.log('[%s] Mafab series metadata unavailable: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
            smeta = metadata_by_url.get(murl) or {}
            original_title = smeta.get('originaltitle', '')
            expected_imdb_id = smeta.get('imdbnumber', '')
            s_title = group.get('title') or mafab_source.get('title') or ''
            s_year = str(group.get('year') or mafab_source.get('year') or '')
            s_poster = str(smeta.get('poster') or mafab_source.get('poster') or group.get('poster') or '')
            # A film-hostkereső vizuális ablaka a sorozatforrás-keresésnél is: szereplők, plakát, háttérképek.
            hosts.META = dict(smeta, title=s_title, year=s_year, poster=s_poster, mafab_url=murl,
                              plot=smeta.get('plot') or group.get('plot') or '')
            from resources.lib import visual
            progress = visual.make_search_progress(
                'SOROZATFORRÁSOK  |  %s' % s_title, 'Mafab- és eredeti cím keresése a sorozatoldalakon...',
                title=s_title, year=s_year, poster=s_poster, fanart=str(smeta.get('fanart') or ''),
                fallback=_series_bg_fallback)
            fancy = isinstance(progress, visual.VisualProgress)
            site_names = [cfg['name'] for cfg in SERIES_SOURCE_CONFIGS.values()]
            if fancy:
                progress.set_adapters(site_names)
                for name in site_names:
                    progress.adapter_mark(name, 'busy')

            def _site_done(name, hits, done_jobs, total_jobs):
                if not fancy:
                    return
                progress.adapter_mark(name, 'done' if hits else 'none', hits or None,
                                      note=('%d találat' % hits) if hits else '')
                progress.set_state(25 + int(40 * done_jobs / max(1, total_jobs)), name, done_jobs, total_jobs,
                                   {}, 'SOROZATFORRÁS-KERESÉS')

            try:
                progress.update(22, 'Mafab- és eredeti cím keresése a támogatott sorozatoldalakon...')
                source_records.extend(_find_supplemental_series_sources(
                    group, original_title, progress_callback=progress.update,
                    expected_imdb_id=expected_imdb_id, site_callback=_site_done,
                    tick=progress.iscanceled if fancy else None))
                progress.update(96, 'Pontos cím- és alias-egyezésű források előkészítése...')
                if fancy:
                    progress.set_state(100, 'kész', len(site_names), len(site_names), {}, 'KÉSZ')
            finally:
                progress.close()

    if kind == 'series':
        # A Mafab csak a katalógus és a címazonosítás; sorozatforrásként nem listázzuk.
        source_records = [source for source in source_records
                          if source.get('adapter_id') not in ('catalog-mafab', tvkereso.ADAPTER_ID)]
        if not source_records:
            xbmcgui.Dialog().notification(ADDON_NAME, 'Ehhez a sorozathoz nem található támogatott forrásoldal.',
                                          xbmcgui.NOTIFICATION_INFO, 5000)

    PLAIN = ('catalog-mafab', 'catalog-mozipremierek')
    if kind != 'series':
        # Filmeknél a Mafab/Mozipremierek ugyanaz a katalóguscím: egy sor elég, forrásjelölés nélkül.
        kept, plain_seen = [], False
        for source in source_records:
            if source.get('adapter_id') in PLAIN:
                if plain_seen:
                    continue
                plain_seen = True
            kept.append(source)
        source_records = kept

    if kind != 'series':
        _open_film_group_directly(group, list(group.get('movies') or []))
        return

    if (kind == 'series' and len(source_records) == 1
            and source_records[0].get('adapter_id') in SERIES_SITE_ID_BY_ADAPTER
            and source_records[0].get('url')):
        only = source_records[0]
        series_site(SERIES_SITE_ID_BY_ADAPTER[only['adapter_id']], only.get('url', ''),
                    only.get('title') or group.get('title') or '',
                    str(only.get('year') or group.get('year') or ''),
                    str(only.get('plot') or group.get('plot') or ''),
                    str(only.get('poster') or group.get('poster') or ''))
        return

    for source in source_records:
        site = source.get('adapter_name') or 'Film adatlap'
        title = source.get('title') or group.get('title') or 'Film'
        year = source.get('year') or group.get('year') or ''
        metadata = metadata_by_url.get(source.get('url', ''), {})
        source_plot = str(source.get('plot') or '').strip()
        source_poster = str(source.get('poster') or '').strip()
        source_fanart = str(source.get('fanart') or '').strip()
        # This route renders only one or two source choices, so enrich missing
        # Mafab details here even when bulk list metadata is disabled.
        if (source.get('adapter_id') == 'catalog-mafab'
                and source.get('url', '') not in metadata_by_url
                and (not source_plot or not source_poster or not source_fanart)):
            try:
                if scraper is None:
                    scraper = mafab_app.make_scraper()
                metadata = scraper.get_meta(source.get('url', '')) or {}
            except Exception as exc:
                xbmc.log('[%s] Mafab detail metadata unavailable for %s: %s' %
                         (ADDON_ID, source.get('url', ''), exc), xbmc.LOGWARNING)
        plot = (source_plot or str(metadata.get('plot') or '').strip()
                or str(group.get('plot') or '').strip())
        poster = (source_poster or str(metadata.get('poster') or '').strip()
                  or str(group.get('poster') or '').strip())
        fanart = (str(metadata.get('fanart') or '').strip() or source_fanart
                  or str(group.get('fanart') or '').strip() or poster)
        if kind != 'series' and source.get('adapter_id') in PLAIN:
            label = title
        else:
            label = '[COLOR FF72D5C9]%s[/COLOR]  ·  %s' % (site, title)
        if year:
            label += ' (%s)' % year
        item = xbmcgui.ListItem(label=label)
        try:
            tag = item.getVideoInfoTag()
            tag.setTitle(title)
            tag.setMediaType('tvshow' if kind == 'series' else 'movie')
            if year.isdigit():
                tag.setYear(int(year))
            if plot:
                tag.setPlot(plot)
        except (AttributeError, TypeError):
            item.setInfo('video', {'title': title, 'year': int(year) if year.isdigit() else 0,
                                   'mediatype': 'tvshow' if kind == 'series' else 'movie', 'plot': plot})
        art = addon_art()
        if poster:
            art.update({'thumb': poster, 'poster': poster, 'icon': poster})
        if fanart:
            art['fanart'] = fanart
        item.setArt(art)
        item.setProperty('IsPlayable', 'false')
        if source.get('adapter_id') == 'catalog-mozipremierek':
            path = urlparse(source.get('url', '')).path
            target = plugin_url('movie', app='mozi', path=path, year=year)
        elif source.get('adapter_id') in SERIES_SITE_ID_BY_ADAPTER:
            site_id = SERIES_SITE_ID_BY_ADAPTER[source['adapter_id']]
            route = 'series_site' if kind == 'series' else 'site_movie'
            target = plugin_url(route, site_id=site_id, url=source.get('url', ''),
                                title=title, year=year, plot=plot, poster=poster)
        else:
            target = plugin_url('film', app='mafab', url=source.get('url', ''),
                                title=title, year=year, kind=kind)
        add_episode_item(target, item, True)
    finish('tvshows' if kind == 'series' else 'movies')



def site_catalog(site_id, kind='movies', url=''):
    if site_id not in SITES or kind not in ('movies', 'series'):
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ismeretlen oldal vagy katalógustípus.',
                                      xbmcgui.NOTIFICATION_WARNING, 4000)
        finish('files', succeeded=False)
        return
    try:
        records, next_url = catalog_records(site_id, kind, url or None)
        groups = group_catalog_records([record for record in
                                        (_site_record(site_id, item) for item in records) if record])
    except Exception as exc:
        xbmc.log('[%s] site catalog failed: %s: %s' % (ADDON_ID, site_id, exc), xbmc.LOGWARNING)
        xbmcgui.Dialog().notification(ADDON_NAME, '%s katalógusa most nem érhető el.' % SITES[site_id]['name'],
                                      xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('files', succeeded=False)
        return
    token = save_groups(profile_path(), groups)
    _render_catalog_page(groups, token, 1, 'series' if kind == 'series' else 'film')
    if next_url:
        add_root_folder('Következő oldal →', 'site_catalog', site_id=site_id,
                        kind=kind, url=next_url)
    finish('tvshows' if kind == 'series' else 'movies', cache_to_disc=False)


def series_catalog_feed():
    progress = mozi_app.BackgroundProgress('FLiX ViSiON · SOROZATKATALÓGUS',
                                            'A Mafab sorozatkatalógusának előkészítése...')
    completed, groups, errors = [0], [], []
    try:
        def report(name, count, source_errors):
            completed[0] += 1
            result = 'hiba' if source_errors else '%d cím' % count
            progress.update(min(92, 20 + completed[0] * 72),
                            '%s beolvasva: %s' % (name, result))
        progress.update(12, 'Mafab sorozatlistáinak lekérése...')
        groups, errors = fetch_series_catalog(report)
        progress.update(96, 'Mafab sorozattalálatok előkészítése...')
    except Exception as exc:
        errors = ['Közös sorozatkatalógus: %s' % exc]
        xbmc.log('[%s] series catalog failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
    finally:
        progress.close()
    _show_catalog_results(groups, errors, 'Most nem található sorozat.', kind='series')


def site_movie(site_id, url, title='', year='', plot='', poster=''):
    if site_id not in SITES:
        finish('files', succeeded=False)
        return
    from resources.lib import hosts
    hosts.META = {'title': title, 'year': year, 'plot': plot, 'poster': poster,
                  'fanart': poster, 'mediatype': 'movie'}
    hosts.add_adapter_hosts(title or SITES[site_id]['name'], url)
    finish('videos', cache_to_disc=False)


def series_site(site_id, url, title='', year='', plot='', poster=''):
    if site_id == sorozat_cc.SITE_ID:
        progress = mozi_app.BackgroundProgress('FLiX ViSiON · SOROZAT.CC',
                                                'Sorozat.cc évadainak előkészítése...')
        try:
            progress.update(8, 'Sorozat.cc adatlap és évadmappák lekérése...')
            seasons = sorozat_cc.get_seasons(url)
            progress.update(96, '%d évadmappa előkészítése...' % len(seasons))
        except Exception as exc:
            xbmc.log('[%s] Sorozat.cc season extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
            seasons = []
        finally:
            progress.close()
        if len(seasons) == 1 and seasons[0].get('url'):
            only = seasons[0]
            sorozatcc_season(only.get('url', ''), only.get('season', ''), title, year, plot, poster)
            return
        for season in seasons:
            season_title = season.get('title') or '%s. évad' % season.get('season', '')
            item = xbmcgui.ListItem(label=season_title)
            try:
                tag = item.getVideoInfoTag()
                tag.setTitle(season_title)
                tag.setMediaType('season')
                if str(season.get('season', '')).isdigit():
                    tag.setSeason(int(season['season']))
                tag.setTVShowTitle(title)
                if plot:
                    tag.setPlot(plot)
            except (AttributeError, TypeError):
                item.setInfo('video', {'title': season_title, 'mediatype': 'season',
                                       'tvshowtitle': title, 'plot': plot})
            art = addon_art()
            if poster:
                art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
            item.setArt(art)
            item.setProperty('IsPlayable', 'false')
            target = plugin_url('sorozatcc_season', season_url=season.get('url', ''),
                                season=season.get('season', ''), title=title, year=year,
                                plot=plot, poster=poster)
            add_episode_item(target, item, True)
        if not seasons:
            xbmcgui.Dialog().notification(ADDON_NAME, 'Nem található évad ezen a Sorozat.cc-adatlapon.',
                                          xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('seasons', cache_to_disc=False)
        return
    elif site_id == DMDAMEDIA_SITE_ID:
        progress = mozi_app.BackgroundProgress('FLiX ViSiON · DMDAMEDIA',
                                                'DmdaMedia évadmappáinak előkészítése...')
        try:
            progress.update(10, 'DmdaMedia sorozat-adatlap és évadlinkek lekérése...')
            seasons = dmdamedia_adapter.get_seasons(url)
            progress.update(94, '%d DmdaMedia évadmappa előkészítése...' % len(seasons))
        except Exception as exc:
            xbmc.log('[%s] DmdaMedia season extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
            seasons = []
        finally:
            progress.close()
        if len(seasons) == 1 and seasons[0].get('url'):
            only = seasons[0]
            dmdamedia_season(only.get('url', ''), only.get('season', ''), title, year, plot, poster)
            return
        for season in seasons:
            season_title = season.get('title') or '%s. évad' % season.get('season', '')
            item = xbmcgui.ListItem(label=season_title)
            try:
                tag = item.getVideoInfoTag()
                tag.setTitle(season_title)
                tag.setMediaType('season')
                if str(season.get('season', '')).isdigit():
                    tag.setSeason(int(season['season']))
                tag.setTVShowTitle(title)
                if plot:
                    tag.setPlot(plot)
            except (AttributeError, TypeError):
                item.setInfo('video', {'title': season_title, 'mediatype': 'season',
                                       'tvshowtitle': title, 'plot': plot})
            art = addon_art()
            if poster:
                art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
            item.setArt(art)
            item.setProperty('IsPlayable', 'false')
            target = plugin_url('dmdamedia_season', season_url=season.get('url', ''),
                                season=season.get('season', ''), title=title, year=year,
                                plot=plot, poster=poster)
            add_episode_item(target, item, True)
        if not seasons:
            xbmcgui.Dialog().notification(ADDON_NAME, 'Nem található évad ezen a DmdaMedia-adatlapon.',
                                          xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('seasons', cache_to_disc=False)
        return
    elif site_id == FILMEZEK_SITE_ID:
        progress = mozi_app.BackgroundProgress('FLiX ViSiON · FILMEZEK',
                                                'FILMEZEK évadmappáinak előkészítése...')
        try:
            progress.update(10, 'FILMEZEK sorozat-adatlap és évadlinkek lekérése...')
            seasons = filmezek_get_seasons(url)
            progress.update(94, '%d FILMEZEK évadmappa előkészítése...' % len(seasons))
        except Exception as exc:
            xbmc.log('[%s] FILMEZEK season extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
            seasons = []
        finally:
            progress.close()
        if len(seasons) == 1 and seasons[0].get('url'):
            only = seasons[0]
            filmezek_season(only.get('url', ''), only.get('season', ''), title, year, plot, poster)
            return
        for season in seasons:
            season_title = season.get('title') or '%s. évad' % season.get('season', '')
            item = xbmcgui.ListItem(label=season_title)
            try:
                tag = item.getVideoInfoTag()
                tag.setTitle(season_title)
                tag.setMediaType('season')
                if str(season.get('season', '')).isdigit():
                    tag.setSeason(int(season['season']))
                tag.setTVShowTitle(title)
                if plot:
                    tag.setPlot(plot)
            except (AttributeError, TypeError):
                item.setInfo('video', {'title': season_title, 'mediatype': 'season',
                                       'tvshowtitle': title, 'plot': plot})
            art = addon_art()
            if poster:
                art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
            item.setArt(art)
            item.setProperty('IsPlayable', 'false')
            target = plugin_url('filmezek_season', season_url=season.get('url', ''),
                                season=season.get('season', ''), title=title, year=year,
                                plot=plot, poster=poster)
            add_episode_item(target, item, True)
        if not seasons:
            xbmcgui.Dialog().notification(ADDON_NAME, 'Nem található évad ezen a FILMEZEK-adatlapon.',
                                          xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('seasons', cache_to_disc=False)
        return
    elif site_id == MOZIPONT_SITE_ID:
        progress = mozi_app.BackgroundProgress('FLiX ViSiON · MOZIPONT',
                                                'MOZIPONT évadmappáinak előkészítése...')
        try:
            progress.update(10, 'MOZIPONT sorozat-adatlap és évadlinkek lekérése...')
            seasons = mozipont_get_seasons(url)
            progress.update(94, '%d MOZIPONT évadmappa előkészítése...' % len(seasons))
        except Exception as exc:
            xbmc.log('[%s] MOZIPONT season extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
            seasons = []
        finally:
            progress.close()
        if len(seasons) == 1 and seasons[0].get('url'):
            only = seasons[0]
            mozipont_season(only.get('url', ''), only.get('season', ''), title, year, plot, poster)
            return
        for season in seasons:
            season_title = season.get('title') or '%s. évad' % season.get('season', '')
            item = xbmcgui.ListItem(label=season_title)
            try:
                tag = item.getVideoInfoTag()
                tag.setTitle(season_title)
                tag.setMediaType('season')
                if str(season.get('season', '')).isdigit():
                    tag.setSeason(int(season['season']))
                tag.setTVShowTitle(title)
                if plot:
                    tag.setPlot(plot)
            except (AttributeError, TypeError):
                item.setInfo('video', {'title': season_title, 'mediatype': 'season',
                                       'tvshowtitle': title, 'plot': plot})
            art = addon_art()
            if poster:
                art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
            item.setArt(art)
            item.setProperty('IsPlayable', 'false')
            target = plugin_url('mozipont_season', season_url=season.get('url', ''),
                                season=season.get('season', ''), title=title, year=year,
                                plot=plot, poster=poster)
            add_episode_item(target, item, True)
        if not seasons:
            xbmcgui.Dialog().notification(ADDON_NAME, 'Nem található évad ezen a MOZIPONT-adatlapon.',
                                          xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('seasons', cache_to_disc=False)
        return
    elif site_id == REFILMEK_SITE_ID:
        progress = mozi_app.BackgroundProgress('FLiX ViSiON · REFILMEK',
                                                'REFILMEK évadmappáinak előkészítése...')
        try:
            progress.update(10, 'REFILMEK sorozat-adatlap és évadlinkek lekérése...')
            seasons = refilmek_get_seasons(url)
            progress.update(94, '%d REFILMEK évadmappa előkészítése...' % len(seasons))
        except Exception as exc:
            xbmc.log('[%s] REFILMEK season extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
            seasons = []
        finally:
            progress.close()
        if len(seasons) == 1 and seasons[0].get('url'):
            only = seasons[0]
            refilmek_season(only.get('url', ''), only.get('season', ''), title, year, plot, poster)
            return
        for season in seasons:
            season_title = season.get('title') or '%s. évad' % season.get('season', '')
            item = xbmcgui.ListItem(label=season_title)
            try:
                tag = item.getVideoInfoTag()
                tag.setTitle(season_title)
                tag.setMediaType('season')
                if str(season.get('season', '')).isdigit():
                    tag.setSeason(int(season['season']))
                tag.setTVShowTitle(title)
                if plot:
                    tag.setPlot(plot)
            except (AttributeError, TypeError):
                item.setInfo('video', {'title': season_title, 'mediatype': 'season',
                                       'tvshowtitle': title, 'plot': plot})
            art = addon_art()
            if poster:
                art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
            item.setArt(art)
            item.setProperty('IsPlayable', 'false')
            target = plugin_url('refilmek_season', season_url=season.get('url', ''),
                                season=season.get('season', ''), title=title, year=year,
                                plot=plot, poster=poster)
            add_episode_item(target, item, True)
        if not seasons:
            xbmcgui.Dialog().notification(ADDON_NAME, 'Nem található évad ezen a REFILMEK-adatlapon.',
                                          xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('seasons', cache_to_disc=False)
        return
    elif site_id == HDMOZI_SITE_ID:
        progress = mozi_app.BackgroundProgress('FLiX ViSiON · HDMOZI',
                                                'HDMOZI évadmappáinak előkészítése...')
        try:
            progress.update(10, 'HDMOZI sorozat-adatlap és évadlinkek lekérése...')
            seasons = hdmozi_get_seasons(url)
            progress.update(94, '%d HDMOZI évadmappa előkészítése...' % len(seasons))
        except Exception as exc:
            xbmc.log('[%s] HDMOZI season extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
            seasons = []
        finally:
            progress.close()
        if len(seasons) == 1 and seasons[0].get('url'):
            only = seasons[0]
            hdmozi_season(only.get('url', ''), only.get('season', ''), title, year, plot, poster)
            return
        for season in seasons:
            season_title = season.get('title') or '%s. évad' % season.get('season', '')
            item = xbmcgui.ListItem(label=season_title)
            try:
                tag = item.getVideoInfoTag()
                tag.setTitle(season_title)
                tag.setMediaType('season')
                if str(season.get('season', '')).isdigit():
                    tag.setSeason(int(season['season']))
                tag.setTVShowTitle(title)
                if plot:
                    tag.setPlot(plot)
            except (AttributeError, TypeError):
                item.setInfo('video', {'title': season_title, 'mediatype': 'season',
                                       'tvshowtitle': title, 'plot': plot})
            art = addon_art()
            if poster:
                art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
            item.setArt(art)
            item.setProperty('IsPlayable', 'false')
            target = plugin_url('hdmozi_season', season_url=season.get('url', ''),
                                season=season.get('season', ''), title=title, year=year,
                                plot=plot, poster=poster)
            add_episode_item(target, item, True)
        if not seasons:
            xbmcgui.Dialog().notification(ADDON_NAME, 'Nem található évad ezen a HDMOZI-adatlapon.',
                                          xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('seasons', cache_to_disc=False)
        return
    elif site_id == JOBBMINTATV_SITE_ID:
        progress = mozi_app.BackgroundProgress('FLiX ViSiON · JOBBMINTATV',
                                                'JOBBMINTATV évadmappáinak előkészítése...')
        try:
            progress.update(10, 'JOBBMINTATV sorozat-adatlap és évadlinkek lekérése...')
            seasons = jobbmintatv_get_seasons(url)
            progress.update(94, '%d JOBBMINTATV évadmappa előkészítése...' % len(seasons))
        except Exception as exc:
            xbmc.log('[%s] JOBBMINTATV season extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
            seasons = []
        finally:
            progress.close()
        if len(seasons) == 1 and seasons[0].get('url'):
            only = seasons[0]
            jobbmintatv_season(only.get('url', ''), only.get('season', ''), title, year, plot, poster)
            return
        for season in seasons:
            season_title = season.get('title') or '%s. évad' % season.get('season', '')
            item = xbmcgui.ListItem(label=season_title)
            try:
                tag = item.getVideoInfoTag()
                tag.setTitle(season_title)
                tag.setMediaType('season')
                if str(season.get('season', '')).isdigit():
                    tag.setSeason(int(season['season']))
                tag.setTVShowTitle(title)
                if plot:
                    tag.setPlot(plot)
            except (AttributeError, TypeError):
                item.setInfo('video', {'title': season_title, 'mediatype': 'season',
                                       'tvshowtitle': title, 'plot': plot})
            art = addon_art()
            if poster:
                art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
            item.setArt(art)
            item.setProperty('IsPlayable', 'false')
            target = plugin_url('jobbmintatv_season', season_url=season.get('url', ''),
                                season=season.get('season', ''), title=title, year=year,
                                plot=plot, poster=poster)
            add_episode_item(target, item, True)
        if not seasons:
            xbmcgui.Dialog().notification(ADDON_NAME, 'Nem található évad ezen a JOBBMINTATV-adatlapon.',
                                          xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('seasons', cache_to_disc=False)
        return
    elif site_id == SOROZAT365_SITE_ID:
        progress = mozi_app.BackgroundProgress('FLiX ViSiON · SOROZAT365',
                                                'SOROZAT365 évadmappáinak előkészítése...')
        try:
            progress.update(10, 'SOROZAT365 sorozat-adatlap és évadlinkek lekérése...')
            seasons = sorozat365_get_seasons(url)
            progress.update(94, '%d SOROZAT365 évadmappa előkészítése...' % len(seasons))
        except Exception as exc:
            xbmc.log('[%s] SOROZAT365 season extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
            seasons = []
        finally:
            progress.close()
        if len(seasons) == 1 and seasons[0].get('url'):
            only = seasons[0]
            sorozat365_season(only.get('url', ''), only.get('season', ''), title, year, plot, poster)
            return
        for season in seasons:
            season_title = season.get('title') or '%s. évad' % season.get('season', '')
            item = xbmcgui.ListItem(label=season_title)
            try:
                tag = item.getVideoInfoTag()
                tag.setTitle(season_title)
                tag.setMediaType('season')
                if str(season.get('season', '')).isdigit():
                    tag.setSeason(int(season['season']))
                tag.setTVShowTitle(title)
                if plot:
                    tag.setPlot(plot)
            except (AttributeError, TypeError):
                item.setInfo('video', {'title': season_title, 'mediatype': 'season',
                                       'tvshowtitle': title, 'plot': plot})
            art = addon_art()
            if poster:
                art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
            item.setArt(art)
            item.setProperty('IsPlayable', 'false')
            target = plugin_url('sorozat365_season', season_url=season.get('url', ''),
                                season=season.get('season', ''), title=title, year=year,
                                plot=plot, poster=poster)
            add_episode_item(target, item, True)
        if not seasons:
            xbmcgui.Dialog().notification(ADDON_NAME, 'Nem található évad ezen a SOROZAT365-adatlapon.',
                                          xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('seasons', cache_to_disc=False)
        return
    elif site_id == FILMIHU_SITE_ID:
        progress = mozi_app.BackgroundProgress('FLiX ViSiON · FILMI.HU',
                                                'FILMI.HU évadmappáinak előkészítése...')
        try:
            progress.update(10, 'FILMI.HU sorozat-adatlap és évadlinkek lekérése...')
            seasons = filmihu_get_seasons(url)
            progress.update(94, '%d FILMI.HU évadmappa előkészítése...' % len(seasons))
        except Exception as exc:
            xbmc.log('[%s] FILMI.HU season extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
            seasons = []
        finally:
            progress.close()
        if len(seasons) == 1 and seasons[0].get('url'):
            only = seasons[0]
            filmihu_season(only.get('url', ''), only.get('season', ''), title, year, plot, poster)
            return
        for season in seasons:
            season_title = season.get('title') or '%s. évad' % season.get('season', '')
            item = xbmcgui.ListItem(label=season_title)
            try:
                tag = item.getVideoInfoTag()
                tag.setTitle(season_title)
                tag.setMediaType('season')
                if str(season.get('season', '')).isdigit():
                    tag.setSeason(int(season['season']))
                tag.setTVShowTitle(title)
                if plot:
                    tag.setPlot(plot)
            except (AttributeError, TypeError):
                item.setInfo('video', {'title': season_title, 'mediatype': 'season',
                                       'tvshowtitle': title, 'plot': plot})
            art = addon_art()
            if poster:
                art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
            item.setArt(art)
            item.setProperty('IsPlayable', 'false')
            target = plugin_url('filmihu_season', season_url=season.get('url', ''),
                                season=season.get('season', ''), title=title, year=year,
                                plot=plot, poster=poster)
            add_episode_item(target, item, True)
        if not seasons:
            xbmcgui.Dialog().notification(ADDON_NAME, 'Nem található évad ezen a FILMI.HU-adatlapon.',
                                          xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('seasons', cache_to_disc=False)
        return
    elif site_id == SRZT_SITE_ID:
        progress = mozi_app.BackgroundProgress('FLiX ViSiON · Sorozat.eu',
                                                'Sorozat.eu évadmappáinak előkészítése...')
        try:
            progress.update(10, 'Sorozat.eu sorozat-adatlap és évadlinkek lekérése...')
            seasons = srzt_get_seasons(url)
            progress.update(94, '%d Sorozat.eu évadmappa előkészítése...' % len(seasons))
        except Exception as exc:
            xbmc.log('[%s] Sorozat.eu season extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
            seasons = []
        finally:
            progress.close()
        if len(seasons) == 1 and seasons[0].get('url'):
            only = seasons[0]
            srzt_season(only.get('url', ''), only.get('season', ''), title, year, plot, poster)
            return
        for season in seasons:
            season_title = season.get('title') or '%s. évad' % season.get('season', '')
            item = xbmcgui.ListItem(label=season_title)
            try:
                tag = item.getVideoInfoTag()
                tag.setTitle(season_title)
                tag.setMediaType('season')
                if str(season.get('season', '')).isdigit():
                    tag.setSeason(int(season['season']))
                tag.setTVShowTitle(title)
                if plot:
                    tag.setPlot(plot)
            except (AttributeError, TypeError):
                item.setInfo('video', {'title': season_title, 'mediatype': 'season',
                                       'tvshowtitle': title, 'plot': plot})
            art = addon_art()
            if poster:
                art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
            item.setArt(art)
            item.setProperty('IsPlayable', 'false')
            target = plugin_url('srzt_season', season_url=season.get('url', ''),
                                season=season.get('season', ''), title=title, year=year,
                                plot=plot, poster=poster)
            add_episode_item(target, item, True)
        if not seasons:
            xbmcgui.Dialog().notification(ADDON_NAME, 'Nem található évad ezen a Sorozat.eu-adatlapon.',
                                          xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('seasons', cache_to_disc=False)
        return
    elif site_id in SITES:
        try:
            episodes = get_episodes(site_id, url)
        except Exception as exc:
            xbmc.log('[%s] episode extraction failed: %s: %s' % (ADDON_ID, site_id, exc), xbmc.LOGWARNING)
            episodes = []
    else:
        finish('files', succeeded=False)
        return
    for episode in episodes:
        episode_title = episode.get('title') or 'Ismeretlen epizód'
        item = xbmcgui.ListItem(label=episode_title)
        try:
            tag = item.getVideoInfoTag()
            tag.setTitle(episode_title)
            tag.setMediaType('episode')
            if plot:
                tag.setPlot(plot)
            if str(year).isdigit():
                tag.setYear(int(year))
        except (AttributeError, TypeError):
            item.setInfo('video', {'title': episode_title, 'mediatype': 'episode',
                                   'plot': plot, 'year': int(year) if str(year).isdigit() else 0})
        art = addon_art()
        if poster:
            art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
        item.setArt(art)
        is_sorozatcc = site_id == sorozat_cc.SITE_ID
        item.setProperty('IsPlayable', 'false' if is_sorozatcc else 'true')
        if site_id == sorozat_cc.SITE_ID:
            target = plugin_url('sorozatcc_episode', season_url=episode.get('season_url', ''),
                                link_params=','.join(episode.get('link_params') or []),
                                title=episode_title, series=title, year=year, plot=plot, poster=poster)
        else:
            target = plugin_url('series_episode', site_id=site_id, episode_url=episode.get('url', ''),
                                title=episode_title, series=title, year=year, plot=plot, poster=poster,
                                mozis='1' if episode.get('mozis') else '0')
        add_episode_item(target, item, is_sorozatcc)
    if not episodes:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Nem sikerült epizódokat kinyerni erről az adatlapról.',
                                      xbmcgui.NOTIFICATION_WARNING, 5000)
    finish('episodes', cache_to_disc=False)


def _minutes(text):
    """„45 perc” / „1:05” / „52” jellegű hossz → egész perc (0, ha nem értelmezhető)."""
    import re as _re
    text = str(text or '').strip()
    m = _re.match(r'^(\d+):(\d{2})(?::\d{2})?$', text)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    m = _re.search(r'(\d+)\s*(?:h|ó)\D*(\d+)?', text)
    if m and ('ó' in text or 'h' in text):
        return int(m.group(1)) * 60 + int(m.group(2) or 0)
    m = _re.search(r'\d+', text)
    return int(m.group(0)) if m else 0


def sorozatcc_season(season_url, season='', title='', year='', plot='', poster=''):
    if not sorozat_cc._is_site_url(season_url) or not sorozat_cc._season_number(season_url):
        xbmcgui.Dialog().notification(ADDON_NAME, 'Érvénytelen Sorozat.cc évadoldal.',
                                      xbmcgui.NOTIFICATION_WARNING, 4000)
        finish('episodes', succeeded=False, cache_to_disc=False)
        return
    progress = mozi_app.BackgroundProgress('FLiX ViSiON · ÉVAD EPIZÓDJAI',
                                            'A kiválasztott Sorozat.cc évad lekérése...')
    try:
        progress.update(10, '%s. évad epizódlistájának lekérése...' % (season or '?'))
        episodes = sorozat_cc.get_episodes(season_url, progress_callback=progress.update)
        progress.update(96, '%d epizódmappa előkészítése...' % len(episodes))
    except Exception as exc:
        xbmc.log('[%s] Sorozat.cc season episode extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        episodes = []
    finally:
        progress.close()
    for episode in episodes:
        episode_title = episode.get('title') or 'Ismeretlen epizód'
        episode_mode = episode.get('mode') or 'getlinks'
        episode_params = (episode.get('link_params') if episode_mode == 'getlinks'
                          else episode.get('iframe_params')) or []
        item = xbmcgui.ListItem(label=episode_title)
        # Az epizód saját leírása (Sorozat.cc „tartalom” oszlop) a bal oldali infópanelre; ha nincs, a sorozaté.
        ep_plot = (episode.get('overview') or '').strip() or plot
        ep_minutes = _minutes(episode.get('duration'))
        try:
            tag = item.getVideoInfoTag()
            tag.setTitle(episode_title)
            tag.setMediaType('episode')
            tag.setTVShowTitle(title)
            tag.setSeason(int(episode.get('season') or season or 0))
            tag.setEpisode(int(episode.get('episode') or 0))
            if ep_plot:
                tag.setPlot(ep_plot)
            if ep_minutes:
                tag.setDuration(ep_minutes * 60)
        except (AttributeError, TypeError, ValueError):
            item.setInfo('video', {'title': episode_title, 'mediatype': 'episode',
                                   'tvshowtitle': title, 'season': int(season or 0), 'plot': ep_plot,
                                   'duration': ep_minutes * 60 if ep_minutes else 0})
        art = addon_art()
        episode_art = episode.get('thumb') or poster
        if episode_art:
            art.update({'thumb': episode_art, 'poster': episode_art,
                        'icon': episode_art, 'fanart': poster or episode_art})
        item.setArt(art)
        item.setProperty('IsPlayable', 'false')
        target = plugin_url('sorozatcc_episode', season_url=episode.get('season_url', season_url),
                            link_params=','.join(episode_params), source_type=episode_mode,
                            title=episode_title, series=title, year=year, plot=ep_plot, poster=poster)
        add_episode_item(target, item, True)
    if not episodes:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ebben az évadban nem található epizód.',
                                      xbmcgui.NOTIFICATION_INFO, 4000)
    finish('episodes', cache_to_disc=False)


def dmdamedia_season(season_url, season='', title='', year='', plot='', poster=''):
    try:
        episodes = dmdamedia_adapter.get_episodes(season_url)
    except Exception as exc:
        xbmc.log('[%s] DmdaMedia episode extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        episodes = []
    for episode in episodes:
        episode_title = episode.get('title') or '%s. évad · %s. rész' % (
            episode.get('season', season), episode.get('episode', ''))
        item = xbmcgui.ListItem(label=episode_title)
        try:
            tag = item.getVideoInfoTag()
            tag.setTitle(episode_title)
            tag.setMediaType('episode')
            tag.setTVShowTitle(title)
            if str(episode.get('season', season)).isdigit():
                tag.setSeason(int(episode.get('season', season)))
            if str(episode.get('episode', '')).isdigit():
                tag.setEpisode(int(episode['episode']))
            if plot:
                tag.setPlot(plot)
        except (AttributeError, TypeError):
            item.setInfo('video', {'title': episode_title, 'mediatype': 'episode',
                                   'tvshowtitle': title, 'plot': plot})
        art = addon_art()
        if poster:
            art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
        item.setArt(art)
        item.setProperty('IsPlayable', 'false')
        target = plugin_url('dmdamedia_episode', episode_url=episode.get('url', ''),
                            title=episode_title, series=title, year=year,
                            plot=plot, poster=poster)
        add_episode_item(target, item, True)
    if not episodes:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ebben a DmdaMedia-évadban nincs listázható epizód.',
                                      xbmcgui.NOTIFICATION_INFO, 4000)
    finish('episodes', cache_to_disc=False)


def dmdamedia_episode(episode_url, title='', series='', year='', plot='', poster=''):
    if not dmdamedia_external_players_enabled():
        xbmcgui.Dialog().notification(
            ADDON_NAME, 'A DmdaMedia külső lejátszói alapból ki vannak kapcsolva; a Beállítások / Források alatt engedélyezhetők.',
            xbmcgui.NOTIFICATION_WARNING, 6000)
        finish('videos', succeeded=False, cache_to_disc=False)
        return
    reason = ''
    try:
        sources = dmdamedia_adapter.get_episode_sources(episode_url)
    except Exception as exc:
        xbmc.log('[%s] DmdaMedia provider lookup failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        sources, reason = [], str(exc)
    if not sources:
        message = 'Ehhez az epizódhoz most nem található provider.'
        if reason:
            message += ' (%s)' % reason[:90]
        xbmcgui.Dialog().notification(ADDON_NAME, message, xbmcgui.NOTIFICATION_WARNING, 6000)
        finish('videos', succeeded=False, cache_to_disc=False)
        return
    display_title = title or series or 'Epizód'
    hosts.META = {'title': display_title, 'year': year, 'plot': plot or series,
                  'poster': poster, 'fanart': poster, 'mediatype': 'episode'}
    hosts.render_host_rows(display_title, sources, respect_only_resolvable=False)
    finish('videos', cache_to_disc=False)


def filmezek_season(season_url, season='', title='', year='', plot='', poster=''):
    try:
        episodes = filmezek_get_episodes(season_url) if filmezek_is_series_url(season_url) else []
    except Exception as exc:
        xbmc.log('[%s] FILMEZEK episode extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        episodes = []
    for episode in episodes:
        episode_title = episode.get('title') or '%s. évad · %s. rész' % (
            episode.get('season', season), episode.get('episode', ''))
        item = xbmcgui.ListItem(label=episode_title)
        try:
            tag = item.getVideoInfoTag()
            tag.setTitle(episode_title)
            tag.setMediaType('episode')
            tag.setTVShowTitle(title)
            if str(episode.get('season', season)).isdigit():
                tag.setSeason(int(episode.get('season', season)))
            if str(episode.get('episode', '')).isdigit():
                tag.setEpisode(int(episode['episode']))
            if plot:
                tag.setPlot(plot)
        except (AttributeError, TypeError):
            item.setInfo('video', {'title': episode_title, 'mediatype': 'episode',
                                   'tvshowtitle': title, 'plot': plot})
        art = addon_art()
        if poster:
            art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
        item.setArt(art)
        item.setProperty('IsPlayable', 'false')
        target = plugin_url('filmezek_episode', episode_url=episode.get('url', ''),
                            title=episode_title, series=title, year=year,
                            plot=plot, poster=poster)
        add_episode_item(target, item, True)
    if not episodes:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ebben a FILMEZEK-évadban nincs listázható epizód.',
                                      xbmcgui.NOTIFICATION_INFO, 4000)
    finish('episodes', cache_to_disc=False)


def filmezek_episode(episode_url, title='', series='', year='', plot='', poster=''):
    try:
        sources = filmezek_get_episode_sources(episode_url)
    except Exception as exc:
        xbmc.log('[%s] FILMEZEK provider lookup failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        sources = []
    if not sources:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ehhez az epizódhoz most nem található forrás.',
                                      xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('videos', succeeded=False, cache_to_disc=False)
        return
    display_title = title or series or 'Epizód'
    hosts.META = {'title': display_title, 'year': year, 'plot': plot or series,
                  'poster': poster, 'fanart': poster, 'mediatype': 'episode'}
    hosts.render_host_rows(display_title, sources)
    finish('videos', cache_to_disc=False)


def mozipont_season(season_url, season='', title='', year='', plot='', poster=''):
    try:
        episodes = mozipont_get_episodes(season_url) if mozipont_is_season_url(season_url) else []
    except Exception as exc:
        xbmc.log('[%s] MOZIPONT episode extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        episodes = []
    for episode in episodes:
        episode_title = episode.get('title') or '%s. évad · %s. rész' % (
            episode.get('season', season), episode.get('episode', ''))
        item = xbmcgui.ListItem(label=episode_title)
        try:
            tag = item.getVideoInfoTag()
            tag.setTitle(episode_title)
            tag.setMediaType('episode')
            tag.setTVShowTitle(title)
            if str(episode.get('season', season)).isdigit():
                tag.setSeason(int(episode.get('season', season)))
            if str(episode.get('episode', '')).isdigit():
                tag.setEpisode(int(episode['episode']))
            if plot:
                tag.setPlot(plot)
        except (AttributeError, TypeError):
            item.setInfo('video', {'title': episode_title, 'mediatype': 'episode',
                                   'tvshowtitle': title, 'plot': plot})
        art = addon_art()
        if poster:
            art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
        item.setArt(art)
        item.setProperty('IsPlayable', 'false')
        target = plugin_url('mozipont_episode', episode_url=episode.get('url', ''),
                            title=episode_title, series=title, year=year,
                            plot=plot, poster=poster)
        add_episode_item(target, item, True)
    if not episodes:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ebben a MOZIPONT-évadban nincs listázható epizód.',
                                      xbmcgui.NOTIFICATION_INFO, 4000)
    finish('episodes', cache_to_disc=False)


def mozipont_episode(episode_url, title='', series='', year='', plot='', poster=''):
    try:
        sources = mozipont_get_episode_sources(episode_url)
    except Exception as exc:
        xbmc.log('[%s] MOZIPONT provider lookup failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        sources = []
    if not sources:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ehhez az epizódhoz most nem található forrás.',
                                      xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('videos', succeeded=False, cache_to_disc=False)
        return
    display_title = title or series or 'Epizód'
    hosts.META = {'title': display_title, 'year': year, 'plot': plot or series,
                  'poster': poster, 'fanart': poster, 'mediatype': 'episode'}
    hosts.render_host_rows(display_title, sources)
    finish('videos', cache_to_disc=False)


def refilmek_season(season_url, season='', title='', year='', plot='', poster=''):
    try:
        episodes = refilmek_get_episodes(season_url) if refilmek_is_season_url(season_url) else []
    except Exception as exc:
        xbmc.log('[%s] REFILMEK episode extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        episodes = []
    for episode in episodes:
        episode_title = episode.get('title') or '%s. évad · %s. rész' % (
            episode.get('season', season), episode.get('episode', ''))
        item = xbmcgui.ListItem(label=episode_title)
        try:
            tag = item.getVideoInfoTag()
            tag.setTitle(episode_title)
            tag.setMediaType('episode')
            tag.setTVShowTitle(title)
            if str(episode.get('season', season)).isdigit():
                tag.setSeason(int(episode.get('season', season)))
            if str(episode.get('episode', '')).isdigit():
                tag.setEpisode(int(episode['episode']))
            if plot:
                tag.setPlot(plot)
        except (AttributeError, TypeError):
            item.setInfo('video', {'title': episode_title, 'mediatype': 'episode',
                                   'tvshowtitle': title, 'plot': plot})
        art = addon_art()
        if poster:
            art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
        item.setArt(art)
        item.setProperty('IsPlayable', 'false')
        target = plugin_url('refilmek_episode', episode_url=episode.get('url', ''),
                            title=episode_title, series=title, year=year,
                            plot=plot, poster=poster)
        add_episode_item(target, item, True)
    if not episodes:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ebben a REFILMEK-évadban nincs listázható epizód.',
                                      xbmcgui.NOTIFICATION_INFO, 4000)
    finish('episodes', cache_to_disc=False)


def refilmek_episode(episode_url, title='', series='', year='', plot='', poster=''):
    try:
        sources = refilmek_get_episode_sources(episode_url)
    except Exception as exc:
        xbmc.log('[%s] REFILMEK provider lookup failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        sources = []
    if not sources:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ehhez az epizódhoz most nem található forrás.',
                                      xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('videos', succeeded=False, cache_to_disc=False)
        return
    display_title = title or series or 'Epizód'
    hosts.META = {'title': display_title, 'year': year, 'plot': plot or series,
                  'poster': poster, 'fanart': poster, 'mediatype': 'episode'}
    hosts.render_host_rows(display_title, sources)
    finish('videos', cache_to_disc=False)

def hdmozi_season(season_url, season='', title='', year='', plot='', poster=''):
    try:
        episodes = hdmozi_get_episodes(season_url) if hdmozi_is_season_url(season_url) else []
    except Exception as exc:
        xbmc.log('[%s] HDMOZI episode extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        episodes = []
    for episode in episodes:
        episode_title = episode.get('title') or '%s. évad · %s. rész' % (
            episode.get('season', season), episode.get('episode', ''))
        item = xbmcgui.ListItem(label=episode_title)
        try:
            tag = item.getVideoInfoTag()
            tag.setTitle(episode_title)
            tag.setMediaType('episode')
            tag.setTVShowTitle(title)
            if str(episode.get('season', season)).isdigit():
                tag.setSeason(int(episode.get('season', season)))
            if str(episode.get('episode', '')).isdigit():
                tag.setEpisode(int(episode['episode']))
            if plot:
                tag.setPlot(plot)
        except (AttributeError, TypeError):
            item.setInfo('video', {'title': episode_title, 'mediatype': 'episode',
                                   'tvshowtitle': title, 'plot': plot})
        art = addon_art()
        if poster:
            art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
        item.setArt(art)
        item.setProperty('IsPlayable', 'false')
        target = plugin_url('hdmozi_episode', episode_url=episode.get('url', ''),
                            title=episode_title, series=title, year=year,
                            plot=plot, poster=poster)
        add_episode_item(target, item, True)
    if not episodes:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ebben a HDMOZI-évadban nincs listázható epizód.',
                                      xbmcgui.NOTIFICATION_INFO, 4000)
    finish('episodes', cache_to_disc=False)


def hdmozi_episode(episode_url, title='', series='', year='', plot='', poster=''):
    try:
        sources = hdmozi_get_episode_sources(episode_url)
    except Exception as exc:
        xbmc.log('[%s] HDMOZI provider lookup failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        sources = []
    if not sources:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ehhez az epizódhoz most nem található forrás.',
                                      xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('videos', succeeded=False, cache_to_disc=False)
        return
    display_title = title or series or 'Epizód'
    hosts.META = {'title': display_title, 'year': year, 'plot': plot or series,
                  'poster': poster, 'fanart': poster, 'mediatype': 'episode'}
    hosts.render_host_rows(display_title, sources)
    finish('videos', cache_to_disc=False)

def jobbmintatv_season(season_url, season='', title='', year='', plot='', poster=''):
    try:
        episodes = jobbmintatv_get_episodes(season_url) if jobbmintatv_is_season_url(season_url) else []
    except Exception as exc:
        xbmc.log('[%s] JOBBMINTATV episode extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        episodes = []
    for episode in episodes:
        episode_title = episode.get('title') or '%s. évad · %s. rész' % (
            episode.get('season', season), episode.get('episode', ''))
        item = xbmcgui.ListItem(label=episode_title)
        try:
            tag = item.getVideoInfoTag()
            tag.setTitle(episode_title)
            tag.setMediaType('episode')
            tag.setTVShowTitle(title)
            if str(episode.get('season', season)).isdigit():
                tag.setSeason(int(episode.get('season', season)))
            if str(episode.get('episode', '')).isdigit():
                tag.setEpisode(int(episode['episode']))
            if plot:
                tag.setPlot(plot)
        except (AttributeError, TypeError):
            item.setInfo('video', {'title': episode_title, 'mediatype': 'episode',
                                   'tvshowtitle': title, 'plot': plot})
        art = addon_art()
        if poster:
            art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
        item.setArt(art)
        item.setProperty('IsPlayable', 'false')
        target = plugin_url('jobbmintatv_episode', episode_url=episode.get('url', ''),
                            title=episode_title, series=title, year=year,
                            plot=plot, poster=poster)
        add_episode_item(target, item, True)
    if not episodes:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ebben a JOBBMINTATV-évadban nincs listázható epizód.',
                                      xbmcgui.NOTIFICATION_INFO, 4000)
    finish('episodes', cache_to_disc=False)


def jobbmintatv_episode(episode_url, title='', series='', year='', plot='', poster=''):
    try:
        sources = jobbmintatv_get_episode_sources(episode_url)
    except Exception as exc:
        xbmc.log('[%s] JOBBMINTATV provider lookup failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        sources = []
    if not sources:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ehhez az epizódhoz most nem található forrás.',
                                      xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('videos', succeeded=False, cache_to_disc=False)
        return
    display_title = title or series or 'Epizód'
    hosts.META = {'title': display_title, 'year': year, 'plot': plot or series,
                  'poster': poster, 'fanart': poster, 'mediatype': 'episode'}
    hosts.render_host_rows(display_title, sources)
    finish('videos', cache_to_disc=False)

def sorozat365_season(season_url, season='', title='', year='', plot='', poster=''):
    try:
        episodes = sorozat365_get_episodes(season_url) if sorozat365_is_season_url(season_url) else []
    except Exception as exc:
        xbmc.log('[%s] SOROZAT365 episode extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        episodes = []
    for episode in episodes:
        episode_title = episode.get('title') or '%s. évad · %s. rész' % (
            episode.get('season', season), episode.get('episode', ''))
        item = xbmcgui.ListItem(label=episode_title)
        try:
            tag = item.getVideoInfoTag()
            tag.setTitle(episode_title)
            tag.setMediaType('episode')
            tag.setTVShowTitle(title)
            if str(episode.get('season', season)).isdigit():
                tag.setSeason(int(episode.get('season', season)))
            if str(episode.get('episode', '')).isdigit():
                tag.setEpisode(int(episode['episode']))
            if plot:
                tag.setPlot(plot)
        except (AttributeError, TypeError):
            item.setInfo('video', {'title': episode_title, 'mediatype': 'episode',
                                   'tvshowtitle': title, 'plot': plot})
        art = addon_art()
        if poster:
            art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
        item.setArt(art)
        item.setProperty('IsPlayable', 'false')
        target = plugin_url('sorozat365_episode', episode_url=episode.get('url', ''),
                            title=episode_title, series=title, year=year,
                            plot=plot, poster=poster)
        add_episode_item(target, item, True)
    if not episodes:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ebben a SOROZAT365-évadban nincs listázható epizód.',
                                      xbmcgui.NOTIFICATION_INFO, 4000)
    finish('episodes', cache_to_disc=False)


def sorozat365_episode(episode_url, title='', series='', year='', plot='', poster=''):
    try:
        sources = sorozat365_get_episode_sources(episode_url)
    except Exception as exc:
        xbmc.log('[%s] SOROZAT365 provider lookup failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        sources = []
    if not sources:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ehhez az epizódhoz most nem található forrás.',
                                      xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('videos', succeeded=False, cache_to_disc=False)
        return
    display_title = title or series or 'Epizód'
    hosts.META = {'title': display_title, 'year': year, 'plot': plot or series,
                  'poster': poster, 'fanart': poster, 'mediatype': 'episode'}
    hosts.render_host_rows(display_title, sources)
    finish('videos', cache_to_disc=False)


def filmihu_season(season_url, season='', title='', year='', plot='', poster=''):
    try:
        episodes = filmihu_get_episodes(season_url) if filmihu_is_season_url(season_url) else []
    except Exception as exc:
        xbmc.log('[%s] FILMI.HU episode extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        episodes = []
    for episode in episodes:
        episode_title = episode.get('title') or '%s. évad · %s. rész' % (
            episode.get('season', season), episode.get('episode', ''))
        item = xbmcgui.ListItem(label=episode_title)
        try:
            tag = item.getVideoInfoTag()
            tag.setTitle(episode_title)
            tag.setMediaType('episode')
            tag.setTVShowTitle(title)
            if str(episode.get('season', season)).isdigit():
                tag.setSeason(int(episode.get('season', season)))
            if str(episode.get('episode', '')).isdigit():
                tag.setEpisode(int(episode['episode']))
            if plot:
                tag.setPlot(plot)
        except (AttributeError, TypeError):
            item.setInfo('video', {'title': episode_title, 'mediatype': 'episode',
                                   'tvshowtitle': title, 'plot': plot})
        art = addon_art()
        if poster:
            art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
        item.setArt(art)
        item.setProperty('IsPlayable', 'false')
        target = plugin_url('filmihu_episode', episode_url=episode.get('url', ''),
                            title=episode_title, series=title, year=year,
                            plot=plot, poster=poster)
        add_episode_item(target, item, True)
    if not episodes:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ebben a FILMI.HU-évadban nincs listázható epizód.',
                                      xbmcgui.NOTIFICATION_INFO, 4000)
    finish('episodes', cache_to_disc=False)


def filmihu_episode(episode_url, title='', series='', year='', plot='', poster=''):
    try:
        sources = filmihu_get_episode_sources(episode_url)
    except Exception as exc:
        xbmc.log('[%s] FILMI.HU provider lookup failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        sources = []
    if not sources:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ehhez az epizódhoz most nem található forrás.',
                                      xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('videos', succeeded=False, cache_to_disc=False)
        return
    display_title = title or series or 'Epizód'
    hosts.META = {'title': display_title, 'year': year, 'plot': plot or series,
                  'poster': poster, 'fanart': poster, 'mediatype': 'episode'}
    hosts.render_host_rows(display_title, sources)
    finish('videos', cache_to_disc=False)


def srzt_season(season_url, season='', title='', year='', plot='', poster=''):
    try:
        episodes = srzt_get_episodes(season_url) if srzt_is_season_url(season_url) else []
    except Exception as exc:
        xbmc.log('[%s] Sorozat.eu episode extraction failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        episodes = []
    for episode in episodes:
        episode_title = episode.get('title') or '%s. évad · %s. rész' % (
            episode.get('season', season), episode.get('episode', ''))
        item = xbmcgui.ListItem(label=episode_title)
        try:
            tag = item.getVideoInfoTag()
            tag.setTitle(episode_title)
            tag.setMediaType('episode')
            tag.setTVShowTitle(title)
            if str(episode.get('season', season)).isdigit():
                tag.setSeason(int(episode.get('season', season)))
            if str(episode.get('episode', '')).isdigit():
                tag.setEpisode(int(episode['episode']))
            if plot:
                tag.setPlot(plot)
        except (AttributeError, TypeError):
            item.setInfo('video', {'title': episode_title, 'mediatype': 'episode',
                                   'tvshowtitle': title, 'plot': plot})
        art = addon_art()
        if poster:
            art.update({'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster})
        item.setArt(art)
        item.setProperty('IsPlayable', 'false')
        target = plugin_url('srzt_episode', episode_url=episode.get('url', ''),
                            title=episode_title, series=title, year=year,
                            plot=plot, poster=poster)
        add_episode_item(target, item, True)
    if not episodes:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ebben a Sorozat.eu-évadban nincs listázható epizód.',
                                      xbmcgui.NOTIFICATION_INFO, 4000)
    finish('episodes', cache_to_disc=False)


def srzt_episode(episode_url, title='', series='', year='', plot='', poster=''):
    try:
        sources = srzt_get_episode_sources(episode_url)
    except Exception as exc:
        xbmc.log('[%s] Sorozat.eu provider lookup failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        sources = []
    if not sources:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Ehhez az epizódhoz most nem található forrás.',
                                      xbmcgui.NOTIFICATION_WARNING, 5000)
        finish('videos', succeeded=False, cache_to_disc=False)
        return
    display_title = title or series or 'Epizód'
    hosts.META = {'title': display_title, 'year': year, 'plot': plot or series,
                  'poster': poster, 'fanart': poster, 'mediatype': 'episode'}
    hosts.render_host_rows(display_title, sources)
    finish('videos', cache_to_disc=False)


def sorozatcc_episode(season_url, link_params, title='', series='', year='', plot='', poster='',
                      source_type='getlinks'):
    xbmc.log('[%s] Sorozat.cc provider route entered (type=%s)' % (ADDON_ID, source_type), xbmc.LOGINFO)
    valid_params = (sorozat_cc._parse_link_params(link_params) if source_type == 'getlinks'
                    else sorozat_cc._parse_iframe_params(link_params) if source_type == 'iframe' else [])
    if not valid_params:
        xbmcgui.Dialog().notification(ADDON_NAME, 'Érvénytelen Sorozat.cc epizódkérés.',
                                      xbmcgui.NOTIFICATION_WARNING, 4000)
        finish('videos', succeeded=False, cache_to_disc=False)
        return
    progress = mozi_app.BackgroundProgress('FLiX ViSiON · EPIZÓDFORRÁSOK',
                                            'Sorozat.cc lejátszási forrásainak lekérése...')
    try:
        progress.update(15, 'A kiválasztott epizód forráslistájának ellenőrzése...')
        sources = sorozat_cc.get_episode_sources(season_url, link_params, source_type)
        xbmc.log('[%s] Sorozat.cc provider route returned %d source rows (type=%s)' %
                 (ADDON_ID, len(sources), source_type), xbmc.LOGINFO)
        progress.update(92, '%d nyilvános host/iframe átadása a meglévő feloldónak...' % len(sources))
    except Exception as exc:
        xbmc.log('[%s] Sorozat.cc source lookup failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        sources = []
        failure = ' '.join(str(exc).split())[:110]
    else:
        failure = ''
    finally:
        progress.close()
    if not sources:
        xbmcgui.Dialog().notification(
            ADDON_NAME,
            ('Sorozat.cc: %s' % failure) if failure else 'Ehhez az epizódhoz most nem található lejátszható forrás.',
            xbmcgui.NOTIFICATION_WARNING, 7000)
        finish('videos', succeeded=False, cache_to_disc=False)
        return
    display_title = title or series or 'Epizód'
    hosts.META = {'title': display_title, 'year': year, 'plot': plot or series,
                  'poster': poster, 'fanart': poster, 'mediatype': 'episode'}
    # Sorozat.cc eredeti addonja az összes getLinks szervert kilistázza. A közös
    # csak-feloldható előszűrő itt korábban minden sort elrejthetett; feloldás
    # továbbra is csak a felhasználó által kiválasztott forrássoron indul.
    hosts.render_host_rows(display_title, sources, respect_only_resolvable=False)
    finish('videos', cache_to_disc=False)


def series_episode(site_id, episode_url, title='', series='', year='', plot='', poster='', mozis='0'):
    if site_id not in SITES or urlparse(episode_url).scheme not in ('http', 'https') \
            or not urlparse(episode_url).netloc:
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    from resources.lib import hosts
    host = (urlparse(episode_url).hostname or '').lower()
    if host.startswith('www.'):
        host = host[4:]
    source = {
        'host': host or 'videóhost',
        'quality': 'MOZIS' if mozis == '1' else '',
        'language': '',
        'source_url': episode_url,
        'play_url': '',
        'adapter_name': SITES[site_id]['name'],
        'adapter_id': SITES[site_id]['adapter_id'],
    }
    hosts.META = {'title': title, 'year': year, 'plot': plot or series,
                  'poster': poster, 'fanart': poster, 'mediatype': 'episode'}
    display_title = title or series or 'Epizód'
    video_info = {'title': display_title, 'mediatype': 'episode', 'plot': plot or series}
    if str(year).isdigit():
        video_info['year'] = int(year)
    art = {'thumb': poster, 'poster': poster, 'icon': poster, 'fanart': poster} if poster else {}
    token = hosts.save_source_queue(display_title, [source], video_info=video_info, art=art)
    hosts.play_sources(token, 0)

def episode_hostsearch(series, season, episode, title=''):
    """Egy részhez keres feltöltést az OK.RU / INDAVIDEO / VK VIDEO hostokon, a feltöltő S01E02-féle jelölése alapján."""
    from resources.lib.adapters import episodes as _episodes
    hosts.EPISODE_SEARCH = None
    try:
        rows = _episodes.search_episode(series, int(season), int(episode))
    except Exception as exc:  # noqa: BLE001
        xbmc.log('[%s] Részkeresés nem sikerült: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
        rows = []
    label = title or '%s - %s. évad %s. rész' % (series, season, episode)
    hosts.META = {'title': label, 'year': '', 'plot': series, 'poster': '', 'fanart': '', 'mediatype': 'episode'}
    hosts.render_host_rows(label, rows)
    finish('videos', cache_to_disc=False)


def alt_hostsearch(title, year='', path='', url='', manual=''):
    """Hostkeresés eredeti (külföldi) vagy tetszőleges címmel (jobb klikk a film soron); ugyanaz a folyamat,
    mint a magyar címes keresés. Az eredeti címet szükség esetén a Mafab adatlapról kérdezi le."""
    meta = {}
    if url:
        try:
            from resources import mafab_app
            meta = mafab_app.make_scraper().get_meta(url) or {}
        except Exception as exc:  # noqa: BLE001
            xbmc.log('[%s] alt_hostsearch meta: %s' % (ADDON_ID, exc), xbmc.LOGDEBUG)
    title = (title or '').strip()
    if not manual and not title:
        title = str(meta.get('originaltitle') or '').strip()       # egyből keres az eredeti címmel
        if not title:
            xbmcgui.Dialog().notification(ADDON_NAME, 'Ehhez a filmhez nincs eredeti cím megadva.',
                                          xbmcgui.NOTIFICATION_INFO, 3500)
    if manual or not title:
        title = title or str(meta.get('originaltitle') or '').strip()
        title = xbmcgui.Dialog().input('Keresés ezzel a címmel', defaultt=title,
                                       type=xbmcgui.INPUT_ALPHANUM).strip()
        if not title:
            xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
            return
    hosts.META = {'title': title, 'year': year or meta.get('year') or '', 'plot': meta.get('plot') or '',
                  'poster': meta.get('poster') or '', 'fanart': meta.get('fanart') or '',
                  'duration': meta.get('duration'), 'mafab_url': url or '',
                  'directors': meta.get('directors') or [], 'cast': meta.get('cast') or []}
    # Külföldi/más címmel csak a videós megosztókon érdemes keresni (a magyar filmoldalak magyar címre épülnek).
    video_ids = ('okru', 'indavideo', 'vkvideo', 'videa', 'websearch')
    only_video = [adapter for adapter in hosts.ADAPTERS if adapter.adapter_id in video_ids]
    if only_video:
        hosts.ADAPTERS = only_video
    hosts.add_adapter_hosts(title, (path or url or '') + '#alt')
    finish('videos', cache_to_disc=False)


def dispatch():
    raw_query = sys.argv[2][1:] if len(sys.argv) > 2 and sys.argv[2] else ''
    params = dict(parse_qsl(raw_query, keep_blank_values=True))
    action = params.get('action', '')
    app = params.get('app', '')

    if action.endswith('_episode') and params.get('series') and params.get('title'):
        try:
            from resources.lib import watch as _watch
            _watch.touch(params['series'], params['title'])
            hosts.EPISODE_CTX = {'series': params['series'], 'title': params['title']}
        except Exception as exc:  # noqa: BLE001
            xbmc.log('[%s] előzmény-rögzítés nem sikerült: %s' % (ADDON_ID, exc), xbmc.LOGDEBUG)

    if action.endswith('_episode') and params.get('series'):
        from resources.lib.adapters import episodes as _episodes
        _season, _episode = _episodes.parse_numbers(params.get('title', ''))
        if _season and _episode:
            hosts.EPISODE_SEARCH = {'series': params['series'], 'season': _season, 'episode': _episode,
                                    'title': params.get('title', '')}

    if action == 'alt_hostsearch':
        alt_hostsearch(params.get('title', ''), params.get('year', ''), params.get('path', ''),
                       params.get('url', ''), params.get('manual', ''))
        return

    if action == 'episode_hostsearch':
        episode_hostsearch(params.get('series', ''), params.get('season', ''), params.get('episode', ''),
                           params.get('title', ''))
    elif action == 'films_menu':
        show_films_menu()
    elif action == 'adult_menu':
        show_adult_menu()
    elif action in ('adult_site', 'adult_play'):
        from resources.lib import adult_sites
        if action == 'adult_play':
            adult_sites.play(HANDLE, params.get('site', ''), params.get('url', ''))
        else:
            kind = params.get('kind', 'menu')
            if kind == 'menu':
                adult_sites.show_menu(HANDLE, plugin_url, params.get('site', ''))
            elif kind == 'cats':
                adult_sites.show_categories(HANDLE, plugin_url, params.get('site', ''))
            elif kind == 'search':
                adult_sites.search(HANDLE, plugin_url, params.get('site', ''), params.get('n'))
            else:
                adult_sites.show_list(HANDLE, plugin_url, params.get('site', ''), params.get('url', ''))
    elif action == 'fresh_films_menu':
        show_fresh_films_menu()
    elif action == 'cinema_menu':
        show_cinema_menu()
    elif action == 'tv_films_menu':
        show_tv_films_menu()
    elif action == 'tv_series_menu':
        show_tv_series_menu()
    elif action == 'sweet_play':
        sweet_play(params.get('channel'), params.get('epg'), params.get('title', ''))
    elif action == 'tv_series_feed':
        series_tv_feed(params.get('feed', ''))
    elif action == 'streaming_menu':
        show_streaming_menu()
    elif action == 'genres_menu':
        show_genres_menu()
    elif action == 'film_years_menu':
        show_film_years_menu()
    elif action == 'film_search_menu':
        show_film_search_menu()
    elif action == 'film_sources_menu':
        show_film_sources_menu()
    elif action == 'site_catalog_menu':
        show_site_catalog_menu(params.get('kind', 'movies'))
    elif action == 'site_catalog':
        site_catalog(params.get('site_id', ''), params.get('kind', 'movies'), params.get('url', ''))
    elif action == 'series_menu':
        show_series_menu()
    elif action == 'series_catalog_feed':
        series_catalog_feed()
    elif action == 'series_site':
        series_site(params.get('site_id', ''), params.get('url', ''), params.get('title', ''),
                    params.get('year', ''), params.get('plot', ''), params.get('poster', ''))
    elif action == 'series_episode':
        series_episode(params.get('site_id', ''), params.get('episode_url', ''),
                       params.get('title', ''), params.get('series', ''), params.get('year', ''),
                       params.get('plot', ''), params.get('poster', ''), params.get('mozis', '0'))
    elif action == 'filmezek_season':
        filmezek_season(params.get('season_url', ''), params.get('season', ''),
                        params.get('title', ''), params.get('year', ''),
                        params.get('plot', ''), params.get('poster', ''))
    elif action == 'filmezek_episode':
        filmezek_episode(params.get('episode_url', ''), params.get('title', ''),
                         params.get('series', ''), params.get('year', ''),
                         params.get('plot', ''), params.get('poster', ''))
    elif action == 'mozipont_season':
        mozipont_season(params.get('season_url', ''), params.get('season', ''),
                        params.get('title', ''), params.get('year', ''),
                        params.get('plot', ''), params.get('poster', ''))
    elif action == 'mozipont_episode':
        mozipont_episode(params.get('episode_url', ''), params.get('title', ''),
                         params.get('series', ''), params.get('year', ''),
                         params.get('plot', ''), params.get('poster', ''))
    elif action == 'refilmek_season':
        refilmek_season(params.get('season_url', ''), params.get('season', ''),
                        params.get('title', ''), params.get('year', ''),
                        params.get('plot', ''), params.get('poster', ''))
    elif action == 'refilmek_episode':
        refilmek_episode(params.get('episode_url', ''), params.get('title', ''),
                         params.get('series', ''), params.get('year', ''),
                         params.get('plot', ''), params.get('poster', ''))
    elif action == 'hdmozi_season':
        hdmozi_season(params.get('season_url', ''), params.get('season', ''),
                        params.get('title', ''), params.get('year', ''),
                        params.get('plot', ''), params.get('poster', ''))
    elif action == 'hdmozi_episode':
        hdmozi_episode(params.get('episode_url', ''), params.get('title', ''),
                         params.get('series', ''), params.get('year', ''),
                         params.get('plot', ''), params.get('poster', ''))
    elif action == 'jobbmintatv_season':
        jobbmintatv_season(params.get('season_url', ''), params.get('season', ''),
                        params.get('title', ''), params.get('year', ''),
                        params.get('plot', ''), params.get('poster', ''))
    elif action == 'jobbmintatv_episode':
        jobbmintatv_episode(params.get('episode_url', ''), params.get('title', ''),
                         params.get('series', ''), params.get('year', ''),
                         params.get('plot', ''), params.get('poster', ''))
    elif action == 'sorozat365_season':
        sorozat365_season(params.get('season_url', ''), params.get('season', ''),
                        params.get('title', ''), params.get('year', ''),
                        params.get('plot', ''), params.get('poster', ''))
    elif action == 'sorozat365_episode':
        sorozat365_episode(params.get('episode_url', ''), params.get('title', ''),
                         params.get('series', ''), params.get('year', ''),
                         params.get('plot', ''), params.get('poster', ''))
    elif action == 'filmihu_season':
        filmihu_season(params.get('season_url', ''), params.get('season', ''),
                        params.get('title', ''), params.get('year', ''),
                        params.get('plot', ''), params.get('poster', ''))
    elif action == 'filmihu_episode':
        filmihu_episode(params.get('episode_url', ''), params.get('title', ''),
                         params.get('series', ''), params.get('year', ''),
                         params.get('plot', ''), params.get('poster', ''))
    elif action == 'srzt_season':
        srzt_season(params.get('season_url', ''), params.get('season', ''),
                        params.get('title', ''), params.get('year', ''),
                        params.get('plot', ''), params.get('poster', ''))
    elif action == 'srzt_episode':
        srzt_episode(params.get('episode_url', ''), params.get('title', ''),
                         params.get('series', ''), params.get('year', ''),
                         params.get('plot', ''), params.get('poster', ''))
    elif action == 'dmdamedia_season':
        dmdamedia_season(params.get('season_url', ''), params.get('season', ''),
                         params.get('title', ''), params.get('year', ''),
                         params.get('plot', ''), params.get('poster', ''))
    elif action == 'dmdamedia_episode':
        dmdamedia_episode(params.get('episode_url', ''), params.get('title', ''),
                          params.get('series', ''), params.get('year', ''),
                          params.get('plot', ''), params.get('poster', ''))
    elif action == 'sorozatcc_season':
        sorozatcc_season(params.get('season_url', ''), params.get('season', ''),
                         params.get('title', ''), params.get('year', ''),
                         params.get('plot', ''), params.get('poster', ''))
    elif action == 'sorozatcc_episode':
        sorozatcc_episode(params.get('season_url', ''), params.get('link_params', ''),
                          params.get('title', ''), params.get('series', ''), params.get('year', ''),
                          params.get('plot', ''), params.get('poster', ''),
                          params.get('source_type', 'getlinks'))
    elif action == 'series_filters_menu':
        show_series_filters_menu()
    elif action == 'series_streaming_menu':
        show_series_streaming_menu()
    elif action == 'series_search_menu':
        show_series_search_menu()
    elif action == 'common_catalog_menu':
        show_common_catalog_menu()
    elif action == 'catalog_feed':
        catalog_feed(params.get('feed', ''), params.get('part', ''))
    elif action == 'genre_parts':
        show_genre_parts(params.get('slug', ''), params.get('gname', ''))
    elif action == 'genre_list':
        genre_list(params.get('slug', ''), params.get('part', 'past'), params.get('year', ''))
    elif action == 'catalog_search_prompt':
        catalog_search_prompt(params.get('kind', 'film'))
    elif action == 'catalog_search_new':
        catalog_search_new(params.get('kind', 'film'), params.get('n'))
    elif action == 'search_history_delete':
        forget_search(params.get('kind', 'film'), params.get('q', ''))
    elif action == 'search_history_clear':
        clear_search_history(params.get('kind', 'film'))
    elif action == 'catalog_search':
        catalog_search(params.get('q', ''), params.get('kind', 'film'))
    elif action == 'catalog_page':
        catalog_page(params.get('token', ''), params.get('page', 1), params.get('kind', 'film'))
    elif action == 'mozi_films_menu':
        show_mozi_films_menu()
    elif action == 'mozi_cinema_menu':
        show_mozi_cinema_menu()
    elif action == 'mozi_streaming_menu':
        show_mozi_streaming_menu()
    elif action == 'mozi_genres_menu':
        show_mozi_genres_menu(params.get('mode', 'filmek'))
    elif action == 'mafab_categories':
        show_mafab_categories(params.get('kind', 'film'), params.get('bucket', ''))
    elif app == 'mozi' or action == 'mozi_root':
        query = raw_query if app == 'mozi' else 'action=root'
        mozi_app.main(query)
    elif action == 'mafab_root':
        mafab_app.router('')
    elif action in ('', 'root') and app != 'mafab':
        show_root()
    elif action == 'combined_catalog':
        combined_catalog()
    elif action == 'catalog_group':
        catalog_group(params.get('token', ''), params.get('group_id', ''), params.get('kind', 'film'))
    elif action == 'site_movie':
        site_movie(params.get('site_id', ''), params.get('url', ''), params.get('title', ''),
                   params.get('year', ''), params.get('plot', ''), params.get('poster', ''))
    else:
        mafab_app.router(raw_query)


def open_mafab_series(url, title, year, plot, poster):
    """A Mafab-listában (szűrő, TV, keresés) kiválasztott sorozat: ugyanaz a sorozatforrás-nézet,
    mint a katalógusból; a Mafab-lap csak a címazonosítást adja."""
    record = _mafab_record({'title': title, 'url': url, 'year': year, 'poster': poster,
                            'plot': plot, 'is_series': True})
    if not record:
        finish('files', succeeded=False)
        return
    groups = group_catalog_records([record])
    token = save_groups(profile_path(), groups)
    catalog_group(token, groups[0]['id'], 'series')


mafab_app.SERIES_OPENER = open_mafab_series


if __name__ == '__main__':
    _T1 = _time.time()
    _bi.__import__ = _ORIG_IMPORT
    xbmc.log('[%s] [perf] IMPORTS %s' % (ADDON_ID, '; '.join('%s%s=%d' % ('  ' * d, n, t) for t, d, n in _IMPORTS[:40])), xbmc.LOGINFO)
    try:
        _query = dict(parse_qsl((sys.argv[2] if len(sys.argv) > 2 else '').lstrip('?')))
        with busy.busy(_query.get('action', '')):
            dispatch()
        xbmc.log('[%s] [perf] START importok %d ms, dispatch %d ms (%s)' % (
            ADDON_ID, int((_T1 - _T0) * 1000), int((_time.time() - _T1) * 1000), (sys.argv[2] if len(sys.argv) > 2 else '')[:90]),
            xbmc.LOGINFO)
    except mafab_app.ScrapeError as exc:
        xbmc.log('[%s] Mafab scrape error: %s' % (ADDON_ID, exc), xbmc.LOGERROR)
        xbmcgui.Dialog().notification(
            ADDON_NAME, 'Mafab-forráshiba: %s' % str(exc)[:110],
            xbmcgui.NOTIFICATION_ERROR, 6000)
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
    except Exception:
        xbmc.log('[%s] %s' % (ADDON_ID, traceback.format_exc()), xbmc.LOGERROR)
        xbmcgui.Dialog().ok(ADDON_NAME, 'Váratlan hiba történt. Részletek a Kodi naplójában.')
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
