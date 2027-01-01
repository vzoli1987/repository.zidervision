# -*- coding: utf-8 -*-
"""Mafab.hu - Kodi 21 (Omega) video plugin entry point."""
import sys
import traceback
from urllib.parse import parse_qsl, urlencode

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

import datetime
import re
from concurrent.futures import ThreadPoolExecutor

from resources.lib import busy, searchmem
from resources.lib.icons import icon_art
from resources.lib.perf import timed
from resources.lib.scraper import (Scraper, ScrapeError, split_year, PROVIDERS, PROVIDER_BY_SLUG,
                                   VOD_PAGE, guess_series, clean_channel, PEOPLE_ROLES, BIRTHDAYS_PAGE)

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo('id')
ADDON_NAME = ADDON.getAddonInfo('name')
HANDLE = int(sys.argv[1])
BASE_URL = sys.argv[0]


def tr(string_id):
    return ADDON.getLocalizedString(string_id)


def log(msg, level=xbmc.LOGINFO):
    xbmc.log('[%s] %s' % (ADDON_ID, msg), level)


def build_url(**params):
    return '%s?%s' % (BASE_URL, urlencode(params))


def notify(message, icon=xbmcgui.NOTIFICATION_INFO):
    xbmcgui.Dialog().notification(ADDON_NAME, message, icon, 4000)


def make_scraper():
    profile = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
    debug = ADDON.getSettingBool('debug')
    return Scraper(cache_dir=profile + 'cache',
                   ttl_hours=ADDON.getSettingInt('cache_hours'),
                   debug=debug,
                   log=lambda m: log(m, xbmc.LOGINFO if debug else xbmc.LOGDEBUG))


YELLOW = 'FFFFD700'
LABEL = 'FF72D5C9'


SERIES_COLOR = 'FF66CC88'
SERIES_TAG = '[COLOR %s][B]SOROZAT[/B][/COLOR]' % SERIES_COLOR


def with_year(title, year, series=False, tag_kind=False):
    """List/label text: title, the year in yellow and a green SOROZAT tag for series (tag_kind: FILM tag for films too)."""
    text = '%s [COLOR %s](%s)[/COLOR]' % (title, YELLOW, year) if year else title
    if series:
        return '%s  %s' % (text, SERIES_TAG)
    return '%s  %s' % (text, FILM_TAG) if tag_kind else text


def fmt_runtime(seconds):
    minutes = int(seconds) // 60
    return '%d ó %02d p' % (minutes // 60, minutes % 60) if minutes >= 60 else '%d p' % minutes


def rich_plot(meta, plot, year):
    """Info-panel text: highlighted facts line, credits, then the plot."""
    facts = []
    if year:
        facts.append('[B][COLOR %s]%s[/COLOR][/B]' % (YELLOW, year))
    if meta.get('is_series'):
        facts.append(SERIES_TAG)
    if meta.get('duration'):
        facts.append(fmt_runtime(meta['duration']))
    if meta.get('rating') is not None:
        votes = ' (%s)' % meta['votes'] if meta.get('votes') else ''
        facts.append('[COLOR FFFFA500]\u2605 %.1f[/COLOR]%s' % (float(meta['rating']), votes))
    if meta.get('mpaa'):
        facts.append('[COLOR FFFF7777]%s[/COLOR]' % meta['mpaa'])
    if meta.get('countries'):
        facts.append(', '.join(meta['countries']))
    lines = [' | '.join(facts)] if facts else []
    if meta.get('premiered'):
        parts = str(meta['premiered']).split('-')
        shown = '%s. %s. %s.' % (parts[0], parts[1], parts[2]) if len(parts) == 3 else meta['premiered']
        lines.append('[COLOR FF8A93A0][I][UPPERCASE]Premier[/UPPERCASE][/I][/COLOR]\n'
                     '[COLOR FFB7C0CC][LIGHT]%s[/LIGHT][/COLOR]' % shown)

    def credit(label, values):
        if values:
            lines.append('[COLOR %s]%s:[/COLOR] %s' % (LABEL, label, ', '.join(values)))
    tags = ['[B][COLOR %s]%s[/COLOR][/B]' % (PROVIDER_BY_SLUG[p][1], PROVIDER_BY_SLUG[p][0])
            for p in (meta.get('providers') or []) if p in PROVIDER_BY_SLUG]
    if tags:
        lines.append('[COLOR %s]Streaming:[/COLOR] %s' % (LABEL, '  '.join(tags)))
    credit('Rendező', meta.get('directors'))
    credit('Író', meta.get('writers'))
    credit('Szereplők', (meta.get('cast') or [])[:8])
    credit('Stúdió', meta.get('studios'))
    if meta.get('originaltitle'):
        lines.append('[COLOR %s]Eredeti cím:[/COLOR] %s' % (LABEL, meta['originaltitle']))
    text = '\n'.join(lines)
    return '%s\n\n%s' % (text, plot) if text and plot else (text or plot or '')


def decorate(item, title, thumb='', plot='', year=None, meta=None, mediatype=None):
    """Title (year in yellow), rich plot, art and full metadata on a ListItem."""
    meta = meta or {}
    year = year or meta.get('year')
    tag = item.getVideoInfoTag()
    tag.setTitle(with_year(title, year, meta.get('is_series')))
    if mediatype or meta.get('is_series'):
        tag.setMediaType('tvshow' if meta.get('is_series') else mediatype)
    text = rich_plot(meta, meta.get('plot') or plot, year)
    if text:
        tag.setPlot(text)
    if year:
        tag.setYear(int(year))
    if meta.get('originaltitle'):
        tag.setOriginalTitle(meta['originaltitle'])
    if meta.get('genres'):
        tag.setGenres(meta['genres'])
    if meta.get('directors'):
        tag.setDirectors(meta['directors'])
    if meta.get('writers'):
        tag.setWriters(meta['writers'])
    if meta.get('countries'):
        tag.setCountries(meta['countries'])
    if meta.get('studios'):
        tag.setStudios(meta['studios'])
    if meta.get('premiered'):
        tag.setPremiered(meta['premiered'])
    if meta.get('cast'):
        tag.setCast([xbmc.Actor(name, '', idx, '') for idx, name in enumerate(meta['cast'])])
    if meta.get('rating') is not None:
        tag.setRating(float(meta['rating']), int(meta.get('votes') or 0), 'mafab', True)
    if meta.get('duration'):
        tag.setDuration(int(meta['duration']))
    if meta.get('mpaa'):
        tag.setMpaa(meta['mpaa'])
    poster = meta.get('poster') or thumb
    art = {}
    if poster or thumb:
        art.update({'thumb': poster or thumb, 'poster': poster or thumb, 'icon': poster or thumb})
    if meta.get('fanart'):
        art['fanart'] = meta['fanart']
    elif poster or thumb:
        art['fanart'] = poster or thumb
    if art:
        item.setArt(art)


def add_folder(label, url, thumb='', plot='', year=None, meta=None, title=None, icon='', ctx=None):
    item = xbmcgui.ListItem(label=label)
    decorate(item, title or label, thumb, plot, year, meta)
    if ctx:
        item.addContextMenuItems(ctx)
    if icon:     # menu entries (not films): a coloured tile instead of Kodi's plain folder
        art = icon_art(icon)
        if art:
            item.setArt(art)
    xbmcplugin.addDirectoryItem(HANDLE, url, item, True)


def add_playable(label, url, thumb='', plot='', year=None, meta=None, title=None):
    item = xbmcgui.ListItem(label=label)
    decorate(item, title or label, thumb, plot, year, meta, mediatype='video')
    item.setProperty('IsPlayable', 'true')
    xbmcplugin.addDirectoryItem(HANDLE, url, item, False)


def load_metas(urls, everything=False, floor=0):
    """{url: meta} for a page of items, fetched in parallel (cached for a week)."""
    if not urls or not ADDON.getSettingBool('fetch_meta'):
        return {}
    scraper = make_scraper()

    def one(url):
        try:
            return url, scraper.get_meta(url)
        except Exception as exc:  # noqa: BLE001 - one bad page must not break the list
            log('meta error %s: %s' % (url, exc), xbmc.LOGWARNING)
            return url, {}
    try:
        limit = int(ADDON.getSettingInt('meta_limit'))
    except (TypeError, ValueError):
        limit = 10
    if everything:      # film/sorozat szétválasztáshoz minden elem adatlapja kell (egy hétig gyorsítótárban)
        limit = max(limit, 60)
    if floor and limit > 0:
        limit = max(limit, floor)       # pl. a TV műsor egy oldala: mindegyik sor kapjon borítót és leírást
    from resources.lib import lowend
    low = lowend.enabled()
    if low:
        limit = min(limit, 4)
    if limit <= 0:
        return {}
    with timed('load_metas (%d items)' % min(limit, len(urls))):
        with ThreadPoolExecutor(max_workers=3 if low else 8) as pool:   # the rest of the list keeps the card's own data
            return dict(pool.map(one, urls[:limit]))


def end_dir(content='movies', cache=True):
    xbmcplugin.setContent(HANDLE, content)
    xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=cache)


# ------------------------------------------------------------------ routes --
def clear_cache():
    """Empty the SQLite cache (and any leftover cache files of older versions); settings stay."""
    import glob
    import os
    from resources.lib.cache import get_cache, LEGACY_PATTERNS
    profile = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
    removed = 0
    db = get_cache(profile)
    if db is not None:
        removed += db.clear()
    for pattern in LEGACY_PATTERNS:
        for path in glob.glob(os.path.join(profile, pattern)):
            try:
                if os.path.isfile(path):
                    os.remove(path)
                    removed += 1
            except OSError as exc:
                log('cache delete failed %s: %s' % (path, exc), xbmc.LOGWARNING)
    notify(tr(30107) % removed)
    xbmc.executebuiltin('Container.Refresh')


def root():
    scraper = make_scraper()
    add_folder(tr(30000), build_url(action='home'))
    try:
        for label, url, kind in scraper.discover_menu():
            add_folder(label, build_url(action='list', url=url, kind=kind))
    except ScrapeError as exc:
        log('menu discovery failed: %s' % exc, xbmc.LOGWARNING)
        notify(tr(30008), xbmcgui.NOTIFICATION_WARNING)
    add_folder(tr(30012), build_url(action='people_menu'))
    add_folder(tr(30011), build_url(action='providers'))
    add_folder(tr(30010), build_url(action='tv_days'))
    add_folder(tr(30001), build_url(action='search', n=searchmem.nonce()))
    add_folder(tr(30119), build_url(action='filter'))
    add_folder(tr(30106), build_url(action='clear_cache'))
    end_dir('files')


def is_series(url, title, meta, kind='', known=()):
    """Series if a series list / the detail page / an earlier visit says so, else a cautious text guess."""
    if kind == 'series' or url in known or meta.get('is_series') is True:
        return True
    if meta.get('is_series') is False:
        return False
    return guess_series(title, meta.get('plot'))


def merge_meta(it, detail):
    """Detail-page metadata, completed with what the list card itself already told us."""
    meta = dict(detail or {})
    for key in ('plot', 'genres', 'premiered', 'year'):
        if it.get(key) and not meta.get(key):
            meta[key] = it[key]
    if it.get('rating') is not None and not meta.get('rating'):
        meta['rating'] = it['rating']
    return meta


def plugin_alt(url, year, original='', manual=False):
    """A jobb klikkes „keresés eredeti/más címmel” menü célja (a főprogram alt_hostsearch művelete)."""
    params = {'action': 'alt_hostsearch', 'url': url, 'year': year or '', 'title': original or ''}
    if manual:
        params['manual'] = '1'
    return '%s?%s' % (BASE_URL.split('?')[0], urlencode(params))


def show_items(items, kind, prov='', only='', full=False, tag_kind=False):
    metas = load_metas([it['url'] for it in items], everything=bool(only) or full) if kind != 'video' else {}
    scraper = make_scraper()
    index = scraper.provider_index() if kind != 'video' else {}
    series_known = scraper.series_index() if kind != 'video' else set()
    sure = []
    season_bases = set()    # "Cím - 2. évad" sor a listában: az azonos című alapsor is sorozat
    for it in items:
        m = re.match(r'^(.*?)\s*[-–:]\s*\d+\.\s*évad\b', it.get('title') or '', re.I)
        if m and m.group(1).strip():
            season_bases.add(m.group(1).strip().lower())
    for it in items:
        meta = merge_meta(it, metas.get(it['url']))
        if kind != 'video':
            # the card's own platform badge is authoritative; the browsed provider is only a fallback
            card = list(it.get('providers') or [])
            fallback = [] if card else ([prov] if prov else [])
            known = list(dict.fromkeys(card + fallback + list(index.get(it['url'], [])) +
                                       list(meta.get('providers') or [])))
            if known:
                meta['providers'] = known
            series = True if (it.get('is_series') or (it.get('title') or '').strip().lower() in season_bases) else is_series(it['url'], it['title'], meta, kind, series_known)
            meta['is_series'] = series
            if only == 'film' and series or only == 'series' and not series:
                continue        # külön filmes / sorozatos streaming-lista
            if series and (kind == 'series' or it.get('is_series') or (metas.get(it['url']) or {}).get('is_series') is True):
                sure.append(it['url'])      # certain (not just guessed): remember for other lists
        if kind == 'video':
            vid = it.get('video_id') or ''
            if re.match(r'^[A-Za-z0-9_-]{11}$', vid) and not vid.isdigit():     # YouTube id
                target = build_url(action='yt', id=vid)
            elif it.get('trailer_url'):
                target = build_url(action='play', url=it['trailer_url'])
            else:
                target = build_url(action='play', url=it['url'])
            add_playable(with_year(it['title'], it.get('year')), target,
                         it['thumb'], year=it.get('year'), title=it['title'])
        else:
            year = it.get('year') or meta.get('year')
            ctx = None
            if not meta.get('is_series'):
                ctx = [('Keresés eredeti (külföldi) címmel', 'Container.Update(%s)' % plugin_alt(
                           it['url'], year, meta.get('originaltitle') or '')),
                       ('Keresés más címmel…', 'Container.Update(%s)' % plugin_alt(it['url'], year, '', manual=True))]
            add_folder(with_year(it['title'], year, meta.get('is_series'), tag_kind),
                       build_url(action='film', url=it['url'], title=it['title'], year=year or '', prov=prov),
                       it['thumb'], year=year, meta=meta, title=it['title'], ctx=ctx)
    if sure:
        scraper.series_index_add(sure)


def home():
    items = make_scraper().home_items()
    if not items:
        notify(tr(30009))
    show_items(items, 'film', tag_kind=True)
    end_dir()


SECTIONS = [('streaming-premierek', 'Hamarosan streamingen'), ('korabbi-premierek', 'Korábbi megjelenések')]


def providers(section='', only=''):
    """Streaming: first pick the list (upcoming / earlier), then the provider (or all)."""
    if section not in dict(SECTIONS):
        for slug, label in SECTIONS:
            add_folder(label, build_url(action='providers', section=slug, only=only), title=label)
        end_dir('files')
        return
    base = VOD_PAGE % section
    add_folder('[B]Összes[/B]', build_url(action='list', url=base, kind='film', only=only), title='Összes')
    for slug, name, color in PROVIDERS:
        add_folder('[B][COLOR %s]%s[/COLOR][/B]' % (color, name),
                   build_url(action='list', url='%s/%s' % (base, slug), kind='film', prov=slug, only=only), title=name)
    end_dir('files')


def kind_from_url(url, kind):
    """A Mafab list URL tells what it holds: /sorozatok/ or type_series=1&type_movies=0 means series."""
    low = (url or '').lower()
    if kind == 'film' and ('/sorozatok/' in low or ('type_series=1' in low and 'type_movies=1' not in low)):
        return 'series'
    return kind


def list_items(url, kind, prov='', only='', scraper=None, referer=None):
    kind = kind_from_url(url, kind)
    scraper = scraper or make_scraper()
    items, next_url = scraper.list_page(url, referer=referer, force=bool(referer))
    if 'genre=2916' in url or 'age=18' in url:
        # a Mafab erotikus/18+ listájának második fele évszám nélküli (0) pornócímekből áll: nem filmek, nem kellenek
        items = [it for it in items if re.fullmatch(r'(?:18|19|20)\d\d', str(it.get('year') or '').strip())]
    if not items:
        notify(tr(30009))
    by_slug = {}
    for it in items:
        for slug in (it.get('providers') or ([prov] if prov else [])):
            by_slug.setdefault(slug, []).append(it['url'])
    for slug, urls in by_slug.items():
        scraper.provider_index_add(slug, urls)
    show_items(items, kind, prov, only)
    if next_url and next_url != url:
        add_folder('[B]%s >>[/B]' % tr(30002),
                   build_url(action='list', url=next_url, kind=kind, prov=prov, only=only))
    end_dir('tvshows' if kind == 'series' else 'movies')


def clean_title(value):
    """Title for source searches: no site suffix, no year ("A kaptár 2026" -> "A kaptár")."""
    value = re.sub(r'\s*[-|\u2013]\s*Mafab(\.hu)?.*$', '', value or '', flags=re.I)
    value = re.sub(r'\s*[\(\[]\s*(?:19|20)\d{2}\s*[\)\]]', ' ', value)
    return split_year(value)[0]


SERIES_OPENER = None      # set by main.py: opens a Mafab series through the series sources


def trailer_kind(name):
    """A videó fajtája a Mafab-névből: ELŐZETES / SPOT / TEASER / EGYÉB (pl. kulisszák, interjú)."""
    low = (name or '').lower()
    if 'spot' in low:
        return 'SPOT'
    if 'teaser' in low:
        return 'TEASER'
    if 'klip' in low or 'clip' in low:
        return 'KLIP'
    if any(w in low for w in ('kulissz', 'interj', 'behind', 'making', 'jelenet', 'részlet', 'rendezői')):
        return 'EGYÉB'
    return 'ELŐZETES'


def film(url, title='', year='', prov='', fallback=None):
    scraper = make_scraper()
    try:
        info = scraper.parse_detail(url)
    except ScrapeError as exc:      # pl. 403: az adatlap nélkül is mehet a forráskeresés
        log('film detail unavailable %s: %s' % (url, exc), xbmc.LOGWARNING)
        fallback = fallback or {}
        info = {'title': title, 'poster': fallback.get('poster', ''), 'plot': fallback.get('plot', ''),
                'youtube': []}
    meta = scraper.get_meta(url) if ADDON.getSettingBool('fetch_meta') else {}
    index = scraper.provider_index()
    meta = dict(meta, providers=list(dict.fromkeys(([prov] if prov else []) + list(index.get(url, [])) +
                                                    list(meta.get('providers') or []))))
    thumb = meta.get('poster') or info['poster']
    plot = meta.get('plot') or info['plot']
    meta['is_series'] = is_series(url, clean_title(title or info['title']), dict(meta, plot=plot),
                                  known=scraper.series_index())
    title = clean_title(title or info['title']) or url
    year = int(year) if str(year).isdigit() else meta.get('year')
    if meta.get('is_series') and SERIES_OPENER is not None:
        # sorozat: évad → epizód → forrás útvonal a sorozatforrásokkal, nem a filmes hostlista
        SERIES_OPENER(url, title, year, plot, thumb)
        return
    shown = with_year(title, year, meta.get('is_series'))
    from resources.lib import hosts      # imported on demand: it pulls in the adapters and resolvers
    hosts.META = dict(meta, plot=plot, poster=thumb, year=year, mafab_url=url)
    if not hosts.META.get('duration') and info.get('duration'):        # a Videók fül oldalán lévő mikroadatos hossz
        hosts.META['duration'] = info['duration']
    mozi_list, mozi_runtime = mozi_trailers(title, year)
    if mozi_runtime >= 10 and not hosts.META.get('duration'):       # a Mafabon nincs hossz: a Mozipremierek-é a tartalék
        hosts.META['duration'] = mozi_runtime * 60
    names = info.get('trailer_names') or {}
    for tnum, tpage in enumerate(info.get('trailers') or [], 1):
        vname = names.get(tpage.rsplit('/', 1)[-1]) or ''
        kind = trailer_kind(vname)
        if mozi_list and kind == 'ELŐZETES':     # ugyanezek a Mozipremierek YouTube-előzetesei (stabilabb lejátszás): nem duplázzuk
            continue
        label = vname if vname else '%s - %s' % (shown, kind.capitalize())
        if vname and list(names.values()).count(vname) > 1:
            label = '%s (%d)' % (label, [k for k, v in names.items() if v == vname].index(tpage.rsplit('/', 1)[-1]) + 1)
        add_playable('[COLOR FF8A8F98][I]%s - %s [Mafab][/I][/COLOR]' % (kind, label),
                     build_url(action='play', url=tpage),
                     thumb, plot, year=year, meta=meta, title=title)
    for vid in info['youtube']:
        add_playable('%s - %s [YouTube %s]' % (tr(30004), shown, vid),
                     build_url(action='yt', id=vid), thumb, plot, year=year, meta=meta, title=title)
    known_ids = set(info['youtube'])
    for vid, vtitle in mozi_list:        # a Mozipremierek.hu további YouTube-előzetesei
        if vid in known_ids:
            continue
        known_ids.add(vid)
        add_playable('%s - %s [Mozipremierek]' % (tr(30004), vtitle or shown),
                     build_url(action='yt', id=vid), thumb, plot, year=year, meta=meta, title=title)
    if not info['youtube'] and not info.get('trailers') and not mozi_list:
        add_playable('%s - %s' % (tr(30004), shown), build_url(action='play', url=url),
                     thumb, plot, year=year, meta=meta, title=title)
    # Same title-based host search as plugin.video.mozipremierek (adapters).
    hosts.add_adapter_hosts(title, url)
    end_dir('videos', cache=False)


def mozi_trailers(title, year, wait=14.0):
    """A Mozipremierek.hu adatlapja (cím + év alapján keresve): ([(YouTube-azonosító, cím)], játékidő percben).
    Egy napig gyorsítótárban; lassú vagy hibás oldalnál csendben üres."""
    import hashlib
    import threading
    result = {'trailers': [], 'runtime': 0}

    def work():
        try:
            from resources.mozipremierek import default as mozi
            key = 'mozitr:' + hashlib.md5(('%s|%s' % (title, year)).encode('utf-8')).hexdigest()
            db = None
            try:
                db = mozi._cache_db()
                cached = db.get_json(key, 86400) if db is not None else None
            except Exception:  # noqa: BLE001
                cached = None
            if isinstance(cached, dict):
                result['trailers'] = [tuple(x) for x in cached.get('trailers') or []]
                result['runtime'] = int(cached.get('runtime') or 0)
                return
            want = mozi._search_normalize(title)
            try:
                want_year = int(str(year)[:4])
            except (TypeError, ValueError):
                want_year = 0
            href = ''
            for row in mozi.search_catalog(title, 15):
                if mozi._search_normalize(row.get('title')) != want:
                    continue
                try:
                    row_year = int(str(row.get('year') or '')[:4])
                except ValueError:
                    row_year = 0
                if want_year and row_year and abs(row_year - want_year) > 1:
                    continue
                href = row.get('href') or ''
                break
            found = []
            runtime = 0
            if href:
                page = mozi.parse_page(href)
                runtime = int(getattr(page, 'runtime_minutes', 0) or 0)
                for entry in page.trailers:
                    vid = entry.get('youtube_id')
                    if vid and vid not in [f[0] for f in found]:
                        found.append((vid, ' '.join(str(entry.get('title') or 'Előzetes').split())))
            result['trailers'], result['runtime'] = found, runtime
            if db is not None:
                try:
                    db.set_json(key, {'trailers': [list(x) for x in found], 'runtime': runtime})
                except Exception:  # noqa: BLE001
                    pass
        except Exception as exc:  # noqa: BLE001
            xbmc.log('%s mozipremierek trailers: %s' % (ADDON_ID, exc), xbmc.LOGDEBUG)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(wait)
    return list(result['trailers']), int(result['runtime'] or 0)


def tv_days():
    progress = _TvProgress('FLiX ViSiON · TV MŰSOR')
    try:
        days = make_scraper().tv_days()
    finally:
        progress.close()
    for label, value in days:
        add_folder(label, build_url(action='tv_filters', date=value), icon='calendar')
    end_dir('files', cache=False)


TV_RATINGS = (60, 70, 80)

# Sportközvetítések: a Mafab filmként tartja nyilván őket, de nincs hozzájuk film- vagy sorozatforrás.
SPORT_CHANNEL_RE = re.compile(r'sport|eurosport|arena\s*4|sp[ií]ler|match\s*4|extreme|fight|golf|\bf1\b|racing', re.I)
SPORT_TITLE_RE = re.compile(
    r'\b(?:eb|vb|olimpia\w*|bajnoks[aá]g\w*|bajnokok\s+lig\w*|nb\s*[i1]+|liga|kupa|nba|nfl|nhl|mlb|ufc|formula[\s-]?1|f1|'
    r'motogp|tenisz|labdar[uú]g\w*|k[eé]zilabda|kos[aá]rlabda|j[eé]gkorong|mérk[őo]z[eé]s\w*|merk[oő]z[eé]s\w*|'
    r'wimbledon|roland\s+garros|tour\s+de\s+france|premier\s+league|la\s+liga|serie\s+a)\b', re.I)


# Dokumentumcsatornák: a műsoraikhoz nincs film- vagy sorozatforrás.
DOC_CHANNEL_RE = re.compile(
    r'viasat\s*(?:history|explore|nature)|discovery|nat(?:ional)?\.?\s*geo\w*|animal\s*planet|\bhistory\b|spektrum|'
    r'docubox|da\s*vinci|love\s*nature|bbc\s*earth|travel\s*channel|crime\s*\+?\s*investigation', re.I)


def is_skippable_row(row):
    """Sport vagy dokumentum: a TV műsorból kimarad (nincs hozzá film-/sorozatforrás)."""
    if is_sport_row(row):
        return True
    channel = clean_channel(row.get('channel') or '')
    return bool(channel and DOC_CHANNEL_RE.search(channel))


def is_sport_row(row):
    """Sportcsatorna vagy egyértelműen sportcímű sor (pl. „Úszó Eb 2026” az M4 Sporton)."""
    channel = clean_channel(row.get('channel') or '')
    if channel and SPORT_CHANNEL_RE.search(channel):
        return True
    title = row.get('title') or ''
    return bool(SPORT_TITLE_RE.search(title))


def tv_filters(date):
    """Egy nap műsora szűrőkkel: minden / film / sorozat / új (idei) film / értékelés szerint / keresés."""
    def entry(label, **extra):
        add_folder(label, build_url(action='tv', date=date, page=1, **extra), title=label,
                   icon='top' if extra.get('mode', '').startswith(('new', 'rating')) else 'tv')
    entry('Minden műsor')
    entry('Csak filmek', mode='film')
    entry('Csak sorozatok', mode='series')
    entry('Új (idei) filmek', mode='new')
    for rating in TV_RATINGS:
        entry('Filmek, legalább %d%% értékeléssel' % rating, mode='rating%d' % rating)
    add_folder('Keresés a műsorban...', build_url(action='tv_search', date=date, n=searchmem.nonce()), title='Keresés a műsorban',
               icon='search')
    end_dir('files', cache=False)


def tv_search(date, n=None, q='', new=False):
    text = q or searchmem.recall('tv', n)
    if not text and not new and search_hub('tv', 'tv_search', {'date': date or ''}):
        return
    if not text:
        text = xbmcgui.Dialog().input('Keresés a napi műsorban', type=xbmcgui.INPUT_ALPHANUM)
        if not text:
            xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
            return
        searchmem.remember('tv', n, text)
    searchmem.add_history('tv', text)
    tv(date, 1, text=text)


def tv_overrides(mode='', text=''):
    """A Mafab TV-űrlap felülírt mezői a kiválasztott szűrőhöz (a többi az oldal alapértéke)."""
    over = {}
    this_year = datetime.date.today().year
    if mode == 'film':
        over.update(type_movies=1, type_series=0, type_other=0)
    elif mode == 'series':
        over.update(type_movies=0, type_series=1, type_other=0)
    elif mode == 'new':
        over.update(type_movies=1, type_series=0, type_other=0, years_range='%d,%d' % (this_year - 1, this_year + 1))
    elif mode.startswith('rating') and mode[6:].isdigit():
        over.update(type_movies=1, type_series=0, type_other=0, rating_range='%d,100' % int(mode[6:]))
    if text:
        over['fulltext'] = text
    return over


FILM_TAG = '[COLOR FF77D8E8][B]FILM[/B][/COLOR]'


class _TvProgress:
    """Nem modális háttér-folyamatjelző (a többi FLiX lista stílusában) a Kodi homokórája helyett."""
    def __init__(self, heading):
        self.heading = heading
        busy.external_enter()
        self._ext = True
        try:
            self.dialog = xbmcgui.DialogProgressBG()
            self.dialog.create(heading, 'A műsor letöltése...')
        except Exception:
            self.dialog = None

    def update(self, percent, message):
        if self.dialog is not None:
            try:
                self.dialog.update(int(percent), self.heading, message)
            except Exception:
                pass

    def close(self):
        if self.dialog is not None:
            try:
                self.dialog.close()
            except Exception:
                pass
        if getattr(self, '_ext', False):
            self._ext = False
            busy.external_exit()


def tv(date, page, mode='', text=''):
    """TV műsor: idő, csatorna, cím (év), FILM / SOROZAT címke; a mode/text a szűrő (lásd tv_filters)."""
    progress = _TvProgress('FLiX ViSiON · TV MŰSOR')
    try:
        _tv_list(date, page, mode, text, progress)
    finally:
        progress.close()


def _tv_list(date, page, mode, text, progress):
    page = int(page or 1)
    scraper = make_scraper()
    overrides = tv_overrides(mode, text)
    progress.update(10, 'A műsor letöltése...')
    rows, pages = scraper.tv_program(date, page, **overrides) if overrides else scraper.tv_program(date, page)
    rows = [r for r in rows if not is_skippable_row(r)]
    if mode == 'new':       # az évszám-szűrő a helyi oldalon is érvényes (ha a szerver figyelmen kívül hagyná)
        this_year = datetime.date.today().year
        rows = [r for r in rows if str(r.get('year') or '')[:4].isdigit()
                and this_year - 1 <= int(str(r['year'])[:4]) <= this_year + 1]
    if not rows:
        notify(tr(30009))
    progress.update(45, 'Borítók és műsorinfók betöltése (%d film)...' % len(rows))
    series_known = scraper.series_index()
    sure = []
    if ADDON.getSettingBool('tv_no_meta'):      # gyors mód: a sorok csak a műsor adataival (cím, év, csatorna, idő)
        metas = {}
    else:
        metas = load_metas([r['url'] for r in rows], floor=25)      # borító + műsorinfó (adatlapról, egy hétig gyorsítótárban)
    progress.update(85, 'A lista összeállítása...')
    for r in rows:
        channel = clean_channel(r['channel'])           # never show the time twice
        if r.get('is_series') is not None:              # the site's own film/series filter decided
            series = bool(r['is_series'])
        else:
            series = is_series(r['url'], r['title'], {}, known=series_known)
        if r.get('is_series') is True:
            sure.append(r['url'])
        year = r.get('year') or ''
        label = ' '.join(x for x in ('[COLOR FFD9B15F]%s[/COLOR]' % r['time'] if r['time'] else '',
                                     '[COLOR FF72D5C9]%s[/COLOR]' % channel if channel else '',
                                     with_year(r['title'], year),
                                     SERIES_TAG if series else FILM_TAG) if x)
        meta = merge_meta(r, metas.get(r['url']))
        meta['is_series'] = series
        add_folder(label, build_url(action='film', url=r['url'], title=r['title'], year=year or meta.get('year') or ''),
                   r['thumb'], year=year or meta.get('year') or None, meta=meta, title=r['title'])
    if sure:
        scraper.series_index_add(sure)
    if page < pages:
        add_folder('[B]%s >>[/B]' % tr(30002), build_url(action='tv', date=date, page=page + 1, mode=mode, text=text),
               icon='next')
    end_dir('movies', cache=False)


HU_FILMS = 'https://www.mafab.hu/filmek/filmek/1/?type_series=0&type_movies=1&country=34'
HU_SERIES = 'https://www.mafab.hu/sorozatok/sorozatok/1/?type_series=1&type_movies=0&country=34'
HU_ERAS = (('2010-es évek', 2010, 2019), ('2000-es évek', 2000, 2009), ('1990-es évek', 1990, 1999),
           ('1980-as évek', 1980, 1989), ('1970-es évek', 1970, 1979), ('1960-as évek', 1960, 1969), ('1959-ig', 0, 1959))


def _hu_add(label, url, kind, section=''):
    add_folder(label, build_url(action='list', url=url, kind=kind), title=label, icon='folder')


def hu_menu(section=''):
    """Magyar gyártású filmek és sorozatok: a Mafab saját országszűrője (gyártó ország: Magyarország), kategóriákba bontva."""
    from resources.lib import filters
    if section == 'eras':
        this_year = datetime.date.today().year
        top = this_year
        eras = []
        year = top
        while year >= 2020:
            low = max(year - 1, 2020)
            label = '%d' % year if low == year else '%d–%d' % (year, low)
            if not eras:        # az első (legújabb) blokk kiemelve
                label = '[COLOR FF72D5C9][B]%s[/B][/COLOR]' % label
            eras.append((label, low, year if year < top else 0))
            year = low - 1
        for label, year_from, year_to in tuple(eras) + HU_ERAS:
            url = HU_FILMS + ('&yrf=%d' % year_from if year_from else '') + ('&yrt=%d' % year_to if year_to else '')
            _hu_add(label, url, 'film')
    elif section == 'genres':
        for gid, label in filters.GENRES:
            _hu_add(label[:1].upper() + label[1:], '%s&genre=%d' % (HU_FILMS, gid), 'film')
    elif section == 'series':
        _hu_add('Legjobbra értékelt magyar sorozatok (70% felett)', HU_SERIES + '&rating=70', 'series')
        _hu_add('Összes magyar sorozat', HU_SERIES, 'series')
    else:
        _hu_add('Legjobbra értékelt magyar filmek (70% felett)', HU_FILMS + '&rating=70', 'film')
        _hu_add('Összes magyar film', HU_FILMS, 'film')
        for label, key in (('Korszakok szerint', 'eras'), ('Műfajok szerint', 'genres')):
            add_folder('[B]%s[/B]' % label, build_url(action='hu_menu', section=key), title=label, icon='folder')
    end_dir('files')


def genre_menu(kind='film'):
    """A Mafab teljes műfajlistája (erotikus, életrajzi, katasztrófafilm, road movie... is): film vagy sorozat."""
    from resources.lib import filters
    base = HU_SERIES.replace('&country=34', '') if kind == 'series' else HU_FILMS.replace('&country=34', '')
    for gid, label in filters.GENRES:
        label = label[:1].upper() + label[1:]
        add_folder(label, build_url(action='list', url='%s&genre=%d' % (base, gid), kind=kind), title=label, icon='folder')
    end_dir('files')


def search_hub(kind, action, extra=None):
    """Előzményes keresőmenü: Új keresés + korábbi keresések + törlés. Üres előzménynél False (azonnali bevitel)."""
    items = searchmem.history(kind)
    if not items:
        return False
    extra = dict(extra or {})
    add_folder('[COLOR FF72D5C9][B]Új keresés…[/B][/COLOR]',
               build_url(action=action, new=1, n=searchmem.nonce(), **extra), title='Új keresés', icon='search')
    for q in items:
        item = xbmcgui.ListItem(label=q)
        item.setArt(icon_art('history') or {})
        item.addContextMenuItems([('Törlés az előzményből', 'RunPlugin(%s)' % build_url(
            action='shist_del', kind=kind, q=q))])
        xbmcplugin.addDirectoryItem(HANDLE, build_url(action=action, q=q, **extra), item, True)
    add_folder('[COLOR FFE0605E]Előzmények törlése[/COLOR]', build_url(action='shist_clear', kind=kind),
               title='Előzmények törlése')
    end_dir('files', cache=False)
    return True



def people_menu():
    add_folder('[B]Keresés névre (színész, rendező...)[/B]', build_url(action='people_search', n=searchmem.nonce()),
               title='Keresés névre', icon='search')
    for genre, label in PEOPLE_ROLES:
        add_folder(label, build_url(action='people', genre=genre, page=1), title=label, icon='people')
    add_folder('Születésnapok', build_url(action='people', url=BIRTHDAYS_PAGE, page=1), title='Születésnapok',
               icon='calendar')
    end_dir('files')


def people_search(query='', n=None, new=False):
    """Személyek keresése névre: a Mafab keresőoldalának „Hírességek” blokkja, a filmtalálatok nélkül."""
    if not query:
        query = searchmem.recall('people', n)
    if not query and not new and search_hub('people', 'people_search'):
        return
    if not query:
        query = xbmcgui.Dialog().input('Színész vagy rendező neve', type=xbmcgui.INPUT_ALPHANUM)
        if query:
            searchmem.remember('people', n, query)
    if not query:
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        return
    searchmem.add_history('people', query)
    scraper = make_scraper()
    try:
        persons = scraper.search_people(query)
    except Exception as exc:  # noqa: BLE001
        log('people search: %s' % exc, xbmc.LOGWARNING)
        persons = []
    if not persons:
        notify('Nincs találat erre a névre: %s' % query)
    for p in persons:
        item = xbmcgui.ListItem(label=p['name'])
        item.getVideoInfoTag().setTitle(p['name'])
        item.getVideoInfoTag().setPlot(person_plot(p))
        if p['thumb']:
            item.setArt({'thumb': p['thumb'], 'poster': p['thumb'], 'icon': p['thumb'], 'fanart': p['thumb']})
        xbmcplugin.addDirectoryItem(HANDLE, build_url(action='person', url=p['url'], name=p['name']), item, True)
    end_dir('files', cache=False)


def person_plot(p):
    """Info-panel text for a person: birth line, place, known films, bio."""
    lines = []
    if p.get('info'):
        born = p['info'].split('/', 1)[0].strip()
        lines.append('[B][COLOR %s]%s[/COLOR][/B]' % (YELLOW, born))
    if p.get('place'):
        lines.append('[COLOR %s]Hely:[/COLOR] %s' % (LABEL, p['place']))
    if p.get('films'):
        lines.append('[COLOR %s]Ismert filmek:[/COLOR] %s' % (LABEL, ', '.join(f['title'] for f in p['films'])))
    head = '\n'.join(lines)
    return '%s\n\n%s' % (head, p['bio']) if head and p.get('bio') else (head or p.get('bio') or '')


def people(genre='', page=1, url=''):
    page = int(page or 1)
    scraper = make_scraper()
    persons, has_next = scraper.people_page(page, genre, url or None)
    if not persons:
        notify(tr(30009))
    for p in persons:
        item = xbmcgui.ListItem(label=p['name'])
        tag = item.getVideoInfoTag()
        tag.setTitle(p['name'])
        tag.setPlot(person_plot(p))
        if p['thumb']:
            item.setArt({'thumb': p['thumb'], 'poster': p['thumb'], 'icon': p['thumb'], 'fanart': p['thumb']})
        xbmcplugin.addDirectoryItem(HANDLE, build_url(action='person', url=p['url'], name=p['name']), item, True)
    if has_next:
        add_folder('[B]%s >>[/B]' % tr(30002), build_url(action='people', genre=genre, page=page + 1))
    end_dir('files', cache=False)


PERSON_PAGE = 20    # a személy filmjei oldalanként: csak ezekhez töltődik adatlap (borító, leírás)


def person(url, name='', page=1):
    page = max(int(page or 1), 1)
    scraper = make_scraper()
    films, card = scraper.person_films(url)
    if not films:
        notify(tr(30009))
    chunk = films[(page - 1) * PERSON_PAGE:page * PERSON_PAGE]
    show_items([{'url': f['url'], 'title': f['title'], 'thumb': '', 'year': f.get('year')} for f in chunk], 'film', full=True, tag_kind=True)
    if page * PERSON_PAGE < len(films):
        add_folder('[B]%s >> (%d/%d)[/B]' % (tr(30002), page * PERSON_PAGE, len(films)),
                   build_url(action='person', url=url, name=name, page=page + 1))
    end_dir('movies', cache=False)


def filter_search(kind=''):
    """Mafab's advanced filters, picked step by step in a menu; "Keresés" opens the result list."""
    from resources.lib import filters
    dialog = xbmcgui.Dialog()
    state = filters.new_state()
    if kind == 'film':
        state['series'] = False
    elif kind == 'series':
        state['movies'] = False

    def names(pairs, chosen):
        return ', '.join(label for key, label in pairs if key in chosen) or tr(30114)

    def label_of(pairs, key):
        return next((label for k, label in pairs if k == key), tr(30114))

    while True:
        kinds = (tr(30120) if state['movies'] and state['series'] else tr(30121) if state['movies'] else tr(30122))
        rows = [
            '%s: %s' % (tr(30108), kinds),
            '%s: %s' % (tr(30109), names(filters.GENRES, state['genres'])),
            '%s: %s' % (tr(30110), label_of(filters.RATINGS, state['rating'])),
            '%s: %s' % (tr(30111), label_of(filters.AGES, state['age'])),
            '%s: %s' % (tr(30112), state['year_from'] or tr(30114)),
            '%s: %s' % (tr(30113), state['year_to'] or tr(30114)),
            '%s: %s' % (tr(30115), state['country'][1] if state['country'] else tr(30114)),
            '%s: %s' % (tr(30116), names(filters.PLATFORMS, state['platforms'])),
            '%s: %s' % (tr(30117), state['keyword'] or tr(30114)),
            '[B]%s[/B]' % tr(30118),
        ]
        pick = dialog.select(tr(30119), rows)
        if pick < 0:
            xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
            return
        if pick == 0:
            choice = dialog.select(tr(30108), [tr(30120), tr(30121), tr(30122)])
            if choice >= 0:
                state['movies'], state['series'] = (choice in (0, 1)), (choice in (0, 2))
        elif pick == 1:
            chosen = dialog.multiselect(tr(30109), [l for _, l in filters.GENRES],
                                        preselect=[i for i, (k, _) in enumerate(filters.GENRES) if k in state['genres']])
            if chosen is not None:
                state['genres'] = [filters.GENRES[i][0] for i in chosen]
        elif pick in (2, 3):
            key, pairs = ('rating', filters.RATINGS) if pick == 2 else ('age', filters.AGES)
            choice = dialog.select(tr(30110 if pick == 2 else 30111), [l for _, l in pairs])
            if choice >= 0:
                state[key] = pairs[choice][0]
        elif pick in (4, 5):
            key = 'year_from' if pick == 4 else 'year_to'
            value = dialog.numeric(0, tr(30112 if pick == 4 else 30113), str(state[key] or ''))
            if value is not None and str(value).strip().isdigit():
                state[key] = int(value) if 1900 <= int(value) <= 2029 else 0
        elif pick == 6:
            labels = [tr(30114)] + [l for _, l in filters.COUNTRIES]
            choice = dialog.select(tr(30115), labels)
            if choice >= 0:
                state['country'] = filters.COUNTRIES[choice - 1] if choice else None
        elif pick == 7:
            chosen = dialog.multiselect(tr(30116), [l for _, l in filters.PLATFORMS],
                                        preselect=[i for i, (k, _) in enumerate(filters.PLATFORMS) if k in state['platforms']])
            if chosen is not None:
                state['platforms'] = [filters.PLATFORMS[i][0] for i in chosen]
        elif pick == 8:
            state['keyword'] = dialog.input(tr(30117), state['keyword'], type=xbmcgui.INPUT_ALPHANUM) or ''
        elif pick == 9:
            try:
                with timed('filter request'):
                    scraper = make_scraper()
                    url, count = filters.results_url(state, session=scraper.session, log=lambda m: log(m, xbmc.LOGINFO))
            except Exception as exc:  # noqa: BLE001
                log('filter search failed: %s' % exc, xbmc.LOGWARNING)
                notify('Mafab-szűrési hiba: %s' % str(exc)[:110], xbmcgui.NOTIFICATION_WARNING)
                continue
            if count == 0:
                notify(tr(30009))
                continue
            # ugyanazzal a munkamenettel (sütik) és a szűrőoldalról érkezve, mint a böngésző; közvetlenül, nem Container.Update-tel
            try:
                list_items(url, filters.result_kind(state), scraper=scraper, referer=filters.ENDPOINT + '/')
            except ScrapeError as exc:
                log('filter result list failed: %s' % exc, xbmc.LOGWARNING)
                notify('A Mafab védelme (Cloudflare ellenőrzés) most nem engedi a szűrt listát. Próbáld a Műfajok vagy a Keresés menüt.',
                       xbmcgui.NOTIFICATION_WARNING)
                continue       # marad a szűrő menüje, nem dob ki a mappából
            return


def search(n=None, q='', new=False):
    query = q or searchmem.recall('mafab', n)
    if not query and not new and search_hub('mafab', 'search'):
        return
    if not query:
        query = xbmcgui.Dialog().input(tr(30003), type=xbmcgui.INPUT_ALPHANUM)
        if not query:
            xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
            return
        searchmem.remember('mafab', n, query)
    searchmem.add_history('mafab', query)
    results(query)


SEARCH_PAGE = 20    # hits per screen: only these get detail fetches, the rest waits for "next"


def results(query, url=None, page=1):
    page = max(int(page or 1), 1)
    scraper = make_scraper()
    if url:
        items, next_url = scraper.list_page(url, exclude_sidebar=True)
    else:
        items, next_url = scraper.search(query)
    persons = [] if (url or page > 1) else list(getattr(scraper, 'last_search_people', []) or [])
    total = len(items)
    if not url:     # the site sends every hit at once: show them in slices
        items = items[(page - 1) * SEARCH_PAGE:page * SEARCH_PAGE]
    if not items and not persons:
        notify(tr(30009))
    for p in persons:       # matching celebrities first
        item = xbmcgui.ListItem(label='[COLOR %s]%s[/COLOR]' % (LABEL, p['name']))
        item.getVideoInfoTag().setTitle(p['name'])
        item.getVideoInfoTag().setPlot(person_plot(p))
        if p['thumb']:
            item.setArt({'thumb': p['thumb'], 'poster': p['thumb'], 'icon': p['thumb']})
        xbmcplugin.addDirectoryItem(HANDLE, build_url(action='person', url=p['url'], name=p['name']), item, True)
    show_items(items, 'film', tag_kind=True)
    if not url and page * SEARCH_PAGE < total:
        add_folder('[B]%s >> (%d/%d)[/B]' % (tr(30002), page * SEARCH_PAGE, total),
                   build_url(action='results', q=query, page=page + 1))
    elif next_url and next_url != url:
        add_folder('[B]%s >>[/B]' % tr(30002), build_url(action='results', q=query, url=next_url))
    end_dir(cache=False)


def play_yt(video_id):
    if not xbmc.getCondVisibility('System.AddonIsEnabled(plugin.video.youtube)'):
        notify(tr(30007), xbmcgui.NOTIFICATION_ERROR)
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    path = 'plugin://plugin.video.youtube/play/?video_id=%s' % video_id
    xbmcplugin.setResolvedUrl(HANDLE, True, xbmcgui.ListItem(path=path))


def _best_option(options):
    """Több fájl/változat egyazon videóhoz: a legjobb minőségű közvetlen fájl (hd/1080/720), különben az első."""
    def rank(item):
        label, path = item
        low = ('%s %s' % (label, path)).lower()
        if path.startswith('plugin://'):
            return 0
        for score, marker in ((5, '1080'), (4, '_hd'), (4, 'hd.'), (3, '720'), (2, '_md'), (1, '_sd')):
            if marker in low:
                return score
        return 1
    return max(range(len(options)), key=lambda i: (rank(options[i]), -i))


def play(url):
    options = make_scraper().resolve(url)
    if not options:
        notify(tr(30006), xbmcgui.NOTIFICATION_WARNING)
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    index = 0
    if len(options) > 1 and '/trailer/' in url:
        index = _best_option(options)           # a videó saját sora már külön van: ne kérdezzen rá
    elif len(options) > 1:
        index = xbmcgui.Dialog().select(tr(30005), [label for label, _ in options])
        if index < 0:
            xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
            return
    path = options[index][1]
    if path.startswith('plugin://plugin.video.youtube') and not xbmc.getCondVisibility(
            'System.AddonIsEnabled(plugin.video.youtube)'):
        notify(tr(30007), xbmcgui.NOTIFICATION_ERROR)
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    path = local_trailer(path)
    item = xbmcgui.ListItem(path=path)
    if path.endswith('.mp4') and not path.startswith('http'):
        item.setMimeType('video/mp4')
        item.setContentLookup(False)        # helyi fájl: ne próbálkozzon hálózati típuslekéréssel
    xbmcplugin.setResolvedUrl(HANDLE, True, item)


def local_trailer(path, limit=80 * 1024 * 1024):
    """Mafab trailers are small MP4 files whose HTTP range seeks stall in Kodi; fetch them once
    (same URL the site's own player uses) and play the local copy. Falls back to the stream URL."""
    base = path.split('|', 1)[0]
    if not re.match(r'^https://svid\.mafab\.hu/[\w./-]+\.mp4$', base):
        return path
    try:
        import requests
        import glob
        import hashlib
        import os
        folder = xbmcvfs.translatePath('special://temp/')
        # minden előzetes saját fájlnevet kap: a korábbi, még olvasott példány nem íródik felül (beragadó hang), a régiek törlődnek
        target = os.path.join(folder, 'flixvision_trailer_%s.mp4' % hashlib.md5(base.encode('utf-8')).hexdigest()[:12])
        for old_file in glob.glob(os.path.join(folder, 'flixvision_trailer*.mp4')):
            if old_file != target:
                try:
                    os.remove(old_file)
                except OSError:
                    pass
        if os.path.isfile(target) and os.path.getsize(target) > 1024:
            return target
        with requests.get(base, headers={'Referer': 'https://www.mafab.hu/',
                                         'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0'},
                          stream=True, timeout=20) as resp:
            resp.raise_for_status()
            size = 0
            with open(target, 'wb') as fh:
                for chunk in resp.iter_content(262144):
                    size += len(chunk)
                    if size > limit:
                        raise ValueError('trailer too large')
                    fh.write(chunk)
        if size < 1024:
            raise ValueError('empty trailer file')
        return target
    except Exception as exc:  # noqa: BLE001 - keep the original streaming path as fallback
        log('local trailer copy failed, streaming instead: %s' % exc, xbmc.LOGWARNING)
        return path


def router(paramstring):
    params = dict(parse_qsl(paramstring))
    action = params.get('action')
    with timed('SCREEN %s' % (action or 'root')):
        _route(params, action)


def _route(params, action):
    if action is None:
        root()
    elif action == 'home':
        home()
    elif action == 'list':
        list_items(params['url'], params.get('kind', 'film'), params.get('prov', ''), params.get('only', ''))
    elif action == 'film':
        film(params['url'], params.get('title', ''), params.get('year', ''), params.get('prov', ''))
    elif action == 'play_sources':
        from resources.lib import hosts
        hosts.play_sources(params.get('token', ''), params.get('index', '0'))
    elif action == 'filter':
        filter_search(params.get('kind', ''))
    elif action == 'clear_cache':
        clear_cache()
    elif action == 'noop':
        pass
    elif action == 'people_menu':
        people_menu()
    elif action == 'genre_menu':
        genre_menu(params.get('kind', 'film'))
    elif action == 'hu_menu':
        hu_menu(params.get('section', ''))
    elif action == 'people_search':
        people_search(params.get('q', ''), params.get('n'), bool(params.get('new')))
    elif action == 'people':
        people(params.get('genre', ''), params.get('page'), params.get('url', ''))
    elif action == 'person':
        person(params['url'], params.get('name', ''), params.get('page', 1))
    elif action == 'providers':
        providers(params.get('section', ''), params.get('only', ''))
    elif action == 'tv_days':
        tv_days()
    elif action == 'tv':
        tv(params.get('date'), params.get('page'), params.get('mode', ''), params.get('text', ''))
    elif action == 'tv_filters':
        tv_filters(params.get('date'))
    elif action == 'tv_search':
        tv_search(params.get('date') or None, params.get('n'), params.get('q', ''), bool(params.get('new')))
    elif action == 'search':
        search(params.get('n'), params.get('q', ''), bool(params.get('new')))
    elif action == 'shist_del':
        searchmem.forget(params.get('kind', ''), params.get('q', ''))
        xbmc.executebuiltin('Container.Refresh')
    elif action == 'shist_clear':
        searchmem.clear(params.get('kind', ''))
        notify('A keresési előzmények törölve.')
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        xbmc.executebuiltin('Container.Refresh')
    elif action == 'results':
        results(params.get('q', ''), params.get('url'), params.get('page', 1))
    elif action == 'yt':
        play_yt(params['id'])
    elif action == 'play':
        play(params['url'])


if __name__ == '__main__':
    try:
        router(sys.argv[2][1:])
    except ScrapeError as exc:
        log('scrape error: %s' % exc, xbmc.LOGERROR)
        notify(tr(30008), xbmcgui.NOTIFICATION_ERROR)
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
    except Exception:  # noqa: BLE001 - show anything unexpected in the log
        log(traceback.format_exc(), xbmc.LOGERROR)
        notify('Error - see kodi.log', xbmcgui.NOTIFICATION_ERROR)
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
