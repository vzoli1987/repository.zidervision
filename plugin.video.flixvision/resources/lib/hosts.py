# -*- coding: utf-8 -*-
"""Host search and playback built on the pluggable source adapters.

The adapter layer (resources/lib/adapters), net.py and aggregator.py come from
plugin.video.mozipremierek; the functions below are lifted from its default.py
so a Mafab.hu movie is looked up by title on the same sources and played the
same way (ZiderVision/ResolveURL resolvers, per-row hand-off to other add-ons).
"""
from __future__ import absolute_import

import importlib
import threading
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
import uuid
from difflib import SequenceMatcher
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

from .adapters import ADAPTERS
from .adapters.base import source_details_text
from .aggregator import _year, group_movies, normalize_title
from .perf import timed

class _LazyModule(object):
    """Importing resolveurl takes seconds on Android: do it only when a resolver is really needed."""

    def __init__(self, name):
        self._name = name
        self._mod = False

    def _load(self):
        if self._mod is False:
            try:
                with timed('import %s' % self._name):
                    self._mod = importlib.import_module(self._name)
            except Exception:  # noqa: BLE001 - not installed / broken: behave as absent
                self._mod = None
        return self._mod

    def __bool__(self):
        return self._load() is not None

    def __getattr__(self, attr):
        module = self._load()
        if module is None:
            raise AttributeError(attr)
        return getattr(module, attr)


resolveurl = _LazyModule('resolveurl')
zidervisionurlresolver = _LazyModule('zidervisionurlresolver')

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo('id')
HANDLE = int(sys.argv[1])
PLUGIN_BASE = sys.argv[0]
HOST_CACHE_SCHEMA = 10
META = {}  # filled by main.film() with the movie's art/plot so host rows look like the movie


def plugin_url(action, **params):
    query = {'action': action}
    query.update(params)
    return PLUGIN_BASE + '?' + urlencode(query)



def set_video_info(item, info):
    """Set Kodi video metadata through InfoTagVideo, with a legacy fallback."""
    try:
        tag = item.getVideoInfoTag()
        if not tag:
            raise AttributeError('Kodi InfoTagVideo unavailable')
        setters = {
            'title': 'setTitle', 'originaltitle': 'setOriginalTitle', 'mediatype': 'setMediaType',
            'plot': 'setPlot', 'year': 'setYear', 'duration': 'setDuration', 'mpaa': 'setMpaa',
            'imdbnumber': 'setIMDBNumber', 'premiered': 'setPremiered'
        }
        for key, setter_name in setters.items():
            if key in info and hasattr(tag, setter_name):
                getattr(tag, setter_name)(info[key])
        list_setters = {
            'genre': 'setGenres', 'director': 'setDirectors', 'cast': 'setCast',
            'country': 'setCountries', 'studio': 'setStudios'
        }
        for key, setter_name in list_setters.items():
            if key in info and hasattr(tag, setter_name):
                value = info[key]
                if not isinstance(value, list):
                    value = [x.strip() for x in str(value).split(',') if x.strip()]
                getattr(tag, setter_name)(value)
    except (AttributeError, TypeError):
        item.setInfo('video', info)




def quality_color(quality):
    """Same palette as the progress dialog: 4K purple, 1080p teal, 720p blue, HD green, SD grey, DVD orange, CAM red."""
    q = str(quality or '').upper()
    if '2160' in q or '4K' in q or 'UHD' in q:
        return 'FFBCA8E8'
    if '1080' in q or '1440' in q or '2K' in q:
        return 'FF72D5C9'
    if '720' in q:
        return 'FF77B5FF'
    if 'DVD' in q or 'BLU' in q or 'WEB' in q:
        return 'FFFFB86C'
    if 'CAM' in q or q.strip() in ('TS', 'TC', 'HDCAM', 'MOZIS'):
        return 'FFFF7777'
    if 'HD' in q:
        return 'FF66CC88'
    if '480' in q or '360' in q or 'SD' in q:
        return 'FFA7B0BA'
    return 'FF65758B'


def quality_counts():
    return {'4K': 0, '1080p': 0, '720p': 0, 'HD': 0, 'SD': 0, 'DVD': 0, 'CAM': 0, 'Egyéb': 0, 'Összesen': 0}


_ORIGINAL_LANG_RE = re.compile(r'(?<![a-z])(en|eng|angol|english|eredeti|original|nemet|german|olasz|spanyol|francia|orosz|torok|'
                               r'kinai|koreai|japan)(?![a-z])')
_HUNGARIAN_LANG_RE = re.compile(r'(?<![a-z])(hu|hun|hungarian|magyar|szinkron|szinkronos|hang|dub|dubbed)(?![a-z])')


def source_language_rank(source):
    """0 magyar szinkron / HU, 1 ismeretlen, 2 magyar felirat, 3 eredeti nyelv felirat nélkül."""
    language = str(source.get('language', '') or '').casefold()
    if not language.strip():
        return 1
    folded = unicodedata.normalize('NFKD', language).encode('ascii', 'ignore').decode('ascii')
    if 'nincs magyar felirat' in language or 'eredeti' in language:
        return 3
    if 'felirat' in language or 'sub' in folded.split():
        return 2
    if _HUNGARIAN_LANG_RE.search(folded):
        return 0
    if _ORIGINAL_LANG_RE.search(folded):
        return 3       # pl. „EN”, „Angol”: nem magyar hang, és felirat sincs jelölve
    return 1           # ismeretlen szöveg: nem állítjuk magyar szinkronnak


def quality_rank(quality):
    """Kisebb = jobb. Felbontás szerint, a rip-típusokat (BluRay, WEB-DL, HDTV, DVDRip...) is besorolja."""
    q = str(quality or '').upper()
    if 'CAM' in q or q.strip() in ('TS', 'TC', 'TELESYNC', 'MOZIS') or 'HDTS' in q:
        return 7       # a HDCAM is CAM, nem HD
    heights = [int(h) for h in re.findall(r'\d{3,4}\s*X\s*(\d{3,4})', q)]          # 1280x720 -> 720
    if not heights:
        heights = [int(h) for h in re.findall(r'(\d{3,4})\s*P?(?![0-9])', q) if 240 <= int(h) <= 4320]
    height = max(heights) if heights else 0
    if '2160' in q or '4K' in q or 'UHD' in q or height >= 2000:
        return 0
    if '1440' in q or '2K' in q:
        return 1
    if height >= 1000 or 'FULLHD' in q.replace(' ', '') or 'FHD' in q or '1080' in q:
        return 2
    if height >= 700:
        return 3
    if re.search(r'BLU[- ]?RAY|BDRIP|BRRIP|WEB[- ]?DL|WEBRIP', q):
        return 3.5     # felbontás nélkül is jó forrás
    if 'HD' in q:
        return 4
    if 'DVD' in q or height >= 540:
        return 5
    if height or 'SD' in q or 'TVRIP' in q or 'VHS' in q:
        return 6
    return 8


_ASTAT_KEY = 'adapterstat1'
_ASTAT_TTL = 30 * 86400
DEMOTE_SECONDS = 2 * 3600       # hibázó adapter ennyi időre kerül a lista végére, utána újra esélyt kap
_PRIO = {}


def _astats_load():
    try:
        db = _db()
        data = db.get_json(_ASTAT_KEY, _ASTAT_TTL) if db is not None else None
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def record_adapter_results(results):
    """Filmkeresés után: {adapter név: (másodperc, volt találat, hiba)} -> futó átlag (idő, találati arány, hibaszámláló)."""
    try:
        db = _db()
        if db is None or not results:
            return
        data = _astats_load()
        now = time.time()
        for name, (seconds, hit, failed) in results.items():
            entry = data.get(name) or {'n': 0, 't': seconds or 8.0, 'hit': 0.5, 'fails': 0, 'fail_ts': 0}
            entry['n'] = int(entry.get('n', 0)) + 1
            if failed:
                entry['fails'] = int(entry.get('fails', 0)) + 1
                entry['fail_ts'] = now
                entry['hit'] = round(0.8 * float(entry.get('hit', 0.5)), 3)
            else:
                entry['fails'] = 0
                entry['t'] = round(0.7 * float(entry.get('t', seconds)) + 0.3 * float(seconds), 2)
                entry['hit'] = round(0.8 * float(entry.get('hit', 0.5)) + 0.2 * (1.0 if hit else 0.0), 3)
            data[name] = entry
        db.set_json(_ASTAT_KEY, data)
    except Exception:  # noqa: BLE001
        pass


def adapter_priority(name, stats=None, now=None):
    """Rendezési kulcs egy adapterhez: (lefokozott, -találati arány, lassúság). Kisebb = előrébb. Ismeretlen: semleges."""
    entry = (stats if stats is not None else _PRIO).get(str(name or '').split(' + ')[0])
    if not entry:
        return (0, -5, 4)
    now = now or time.time()
    demoted = 1 if int(entry.get('fails', 0)) >= 2 and now - float(entry.get('fail_ts', 0)) < DEMOTE_SECONDS else 0
    return (demoted, -int(round(float(entry.get('hit', 0.5)) * 10)), int(float(entry.get('t', 8.0)) // 3))


def source_quality_sort_key(source):
    quality = str(source.get('quality', '') or '').upper()
    rank = quality_rank(quality)
    cam = rank == 7
    # CAM-felvételek leghátul; előttük a feliratos / eredeti nyelvű sorok; elöl a szinkronosak
    language_rank = source_language_rank(source)
    return (
        1 if cam else 0,
        0 if language_rank <= 1 else language_rank,   # az ismeretlen nyelvű sor is a magyar csoportba tartozik: a minőség dönt
        rank,
        language_rank,                                # azonos minőségnél az egyértelműen magyar elöl
        adapter_priority(source.get('adapter_name', '')),     # megbízhatóbb / gyorsabb adapter elöl (csak filmeknél tanul)
        str(source.get('adapter_name', '')).casefold(),
        str(source.get('host', '')).casefold(),
        str(source.get('language', '')).casefold()
    )


def add_quality_counts(counts, sources):
    for source in sources:
        quality = str(source.get('quality', '')).upper()
        if '2160' in quality or '4K' in quality:
            category = '4K'
        elif '1080' in quality:
            category = '1080p'
        elif '720' in quality:
            category = '720p'
        elif 'DVD' in quality:
            category = 'DVD'
        elif 'CAM' in quality or 'TS' == quality.strip():
            category = 'CAM'
        elif '480' in quality or '360' in quality or 'SD' in quality:
            category = 'SD'
        elif 'HD' in quality:
            category = 'HD'
        else:
            category = 'Egyéb'
        counts[category] += 1
        counts['Összesen'] += 1


def adapters_init(progress, names):
    """A látványos keresőablak csempéi (a régi ablaknak nincs ilyen: nem csinál semmit)."""
    fn = getattr(progress, 'set_adapters', None)
    if callable(fn):
        try:
            fn(list(names))
        except Exception:  # noqa: BLE001
            pass


def adapter_mark(progress, name, state, count=None, note=''):
    fn = getattr(progress, 'adapter_mark', None)
    if callable(fn):
        try:
            fn(name, state, count, note)
        except Exception:  # noqa: BLE001
            pass


def update_source_progress(progress, percent, page_name, completed, total, counts, phase):
    percent = max(0, min(100, int(percent)))
    structured = getattr(progress, 'set_state', None)
    if callable(structured):
        try:
            structured(percent, page_name, completed, total, counts, phase)
            return
        except Exception:  # noqa: BLE001
            pass
    frames = ('[>   ]', '[=>  ]', '[==> ]', '[===>]')
    frame = frames[(int(completed) + percent) % len(frames)]
    line1 = '[COLOR FFBCA8E8]%s[/COLOR]  [COLOR FF72D5C9]%s[/COLOR]  [COLOR FFFF9E64]%d%%[/COLOR]' % (
        phase, frame, percent
    )
    line2 = '[COLOR FFE6ECF2]Aktuális:[/COLOR] [COLOR FFD9B15F]%s[/COLOR]  [COLOR FF72D5C9]%d/%d[/COLOR]' % (
        page_name, max(0, int(completed)), max(1, int(total))
    )
    line3 = (
        '[COLOR FFBCA8E8]4K %d[/COLOR] | '
        '[COLOR FF72D5C9]1080p %d[/COLOR] | '
        '[COLOR FF77B5FF]720p %d[/COLOR] | '
        '[COLOR FF66CC88]HD %d[/COLOR] | '
        '[COLOR FFA7B0BA]SD %d[/COLOR] | '
        '[COLOR FFFFB86C]DVD %d[/COLOR] | '
        '[COLOR FFFF7777]CAM %d[/COLOR]  '
        '[COLOR FFE6ECF2]Össz: [COLOR FFFF9E64]%d[/COLOR][/COLOR]'
    ) % (
        counts['4K'], counts['1080p'], counts['720p'], counts['HD'],
        counts['SD'], counts['DVD'], counts['CAM'], counts['Összesen']
    )
    # Kodi 21's Python DialogProgress.update accepts percent plus one message.
    progress.update(percent, '\n'.join((line1, line2, line3)))


def save_source_queue(title, sources, video_info=None, art=None):
    token = uuid.uuid4().hex
    queue = {'title': title, 'sources': sources}
    if EPISODE_CTX:
        queue['watch'] = dict(EPISODE_CTX)
    if isinstance(video_info, dict):
        queue['video_info'] = video_info
    if isinstance(art, dict):
        queue['art'] = art
    db = _db()
    if db is not None:
        db.set_json('queue:' + token, queue)
    return token


def load_source_queue(token):
    if not re.match(r'^[a-f0-9]{32}$', token or ''):
        return None
    db = _db()
    data = db.get_json('queue:' + token, 2 * 86400) if db is not None else None
    return data if isinstance(data, dict) and isinstance(data.get('sources'), list) else None


def _db():
    from .cache import get_cache
    profile = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
    return get_cache(profile)


def _addon_version():
    try:
        return xbmcaddon.Addon().getAddonInfo('version')
    except Exception:  # noqa: BLE001
        return '0'


def source_cache_key(title, movie_path):
    # a verzió a kulcsban van: bővítmény-frissítés után a régi találati lista nem él tovább
    return 'host:' + hashlib.sha256((_addon_version() + '|' + movie_path + '|' + normalize_title(title)).encode('utf-8')).hexdigest()


def load_host_cache(title, movie_path):
    db = _db()
    cached = db.get_json(source_cache_key(title, movie_path), 3600) if db is not None else None
    if not isinstance(cached, dict) or cached.get('schema') != HOST_CACHE_SCHEMA:
        return None
    sources = cached.get('sources')
    if not isinstance(sources, list):
        return None
    age = time.time() - float(cached.get('fetched_at', 0))
    ttl = 3600 if sources else 120
    return sources if 0 <= age < ttl else None


def save_host_cache(title, movie_path, sources):
    db = _db()
    if db is not None:
        db.set_json(source_cache_key(title, movie_path),
                    {'schema': HOST_CACHE_SCHEMA, 'fetched_at': time.time(), 'sources': sources})


def wait_progress_window_closed(timeout=4.0):
    """A progress window that was just closed is still on screen for a moment; opening the next one
    on top of it froze Kodi (autoplay of a single source starts the player script at once)."""
    deadline = time.time() + timeout
    try:
        while time.time() < deadline:
            if not xbmc.getCondVisibility('Window.IsActive(progressdialog) | Window.IsActive(extendedprogressdialog)'):
                break
            xbmc.sleep(100)
        xbmc.sleep(150)         # and a short breath after it has gone
    except Exception:  # noqa: BLE001
        pass


class PausableProgress(object):
    """xbmcgui.DialogProgress that can be closed while a question dialog is on screen and reopened after it.

    Two modal windows stacked on each other are fragile in Kodi: the progress window gives way to the
    question and comes back with the last state."""
    def __init__(self):
        self._dialog = None
        self._heading = ''
        self._last = (0, ' ')

    def create(self, heading, message=' '):
        self._heading = heading
        self._last = (0, message or ' ')
        wait_progress_window_closed()
        self._dialog = xbmcgui.DialogProgress()
        self._dialog.create(heading, message or ' ')

    def update(self, percent, message=' '):
        self._last = (percent, message)
        if self._dialog is not None:
            self._dialog.update(percent, message)

    def iscanceled(self):
        return bool(self._dialog is not None and self._dialog.iscanceled())

    def close(self):
        if self._dialog is not None:
            try:
                self._dialog.close()
            except Exception:  # noqa: BLE001
                pass
            self._dialog = None

    def suspend(self):
        self.close()

    def resume(self):
        if self._dialog is None:
            wait_progress_window_closed()
            self._dialog = xbmcgui.DialogProgress()
            self._dialog.create(self._heading, self._last[1] or ' ')
            try:
                self._dialog.update(*self._last)
            except Exception:  # noqa: BLE001
                pass


class paused(object):
    """with paused(progress): ... a question dialog ... (any progress object without suspend() is left alone)"""
    def __init__(self, progress):
        self.progress = progress if hasattr(progress, 'suspend') else None

    def __enter__(self):
        if self.progress is not None:
            self.progress.suspend()
        return self

    def __exit__(self, *exc):
        if self.progress is not None:
            self.progress.resume()
        return False


def search_time_limit():
    """Beállítás: hány másodperc után zárja le a hostkeresést (0 = nincs); csak akkor él, ha már van találat."""
    try:
        return max(0, int(ADDON.getSettingInt('search_timeout')))
    except Exception:  # noqa: BLE001
        return 0


_YEAR_RX = re.compile(r'(?<!\d)((?:19|20)\d{2})(?!\d)')
_YEAR_LABEL_RX = re.compile(r'(?:publik[aá]lva|megjelen[ée]s(?:i)?(?:\s+d[aá]tum|\s+[ée]v)?|gy[aá]rt[aá]si\s+[ée]v|[ée]vj[aá]rat|[ée]v|'
                            r'bemutat[oó]|pr[ée]mier|release|year)\s*[:\-]?\s*(?:\d{1,2}[./\s-]+)*((?:19|20)\d{2})', re.I)


def page_years(url, timeout=6):
    """A filmoldal saját évszáma: előbb a cím (<title>, og:title, h1), különben címkézett mező (Publikálva/Megjelenés/Év...).
    A „hasonló filmek” listáinak éveit nem veszi figyelembe. Üres lista = nem derült ki."""
    from .net import get
    body, _final = get(url, headers={'Referer': url})
    body = str(body or '')[:400000]
    heads = re.findall(r'<title[^>]*>(.*?)</title>', body, re.I | re.S)
    heads += re.findall(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', body, re.I)
    heads += re.findall(r'<h1[^>]*>(.*?)</h1>', body, re.I | re.S)
    years = []
    for head in heads[:4]:
        years += [int(y) for y in _YEAR_RX.findall(re.sub(r'<[^>]+>', ' ', head))]
    if years:
        return years[:3]
    text = re.sub(r'<(script|style)[^>]*>.*?</\1>', ' ', body, flags=re.I | re.S)
    text = re.sub(r'<[^>]+>', ' ', text)
    found = _YEAR_LABEL_RX.findall(text[:60000])
    return [int(y) for y in found[:2]]


def filter_by_year(tasks, want_year, log=None):
    """Ismert keresett évnél: a más évszámú találat kiesik; az évszám nélküli találat kiesik, ha ugyanannak az adapternek van
    egyező évű találata; a maradékot az oldal saját évszáma alapján ellenőrizzük (nincs adat = marad)."""
    try:
        want = int(want_year or 0)
    except (TypeError, ValueError):
        want = 0
    if not want:
        return tasks
    dated = set()
    for movie, adapter in tasks:
        y = _year(movie.get('year'))
        if y and abs(int(y) - want) <= 1:
            dated.add(adapter.adapter_id)
    keep, unknown = [], []
    for movie, adapter in tasks:
        y = _year(movie.get('year'))
        if y:
            if abs(int(y) - want) <= 1:
                keep.append((movie, adapter))
            elif log:
                log('%s: %s (%s) más évszám, kihagyva' % (adapter.name, movie.get('url'), y))
        elif adapter.adapter_id in dated:
            if log:
                log('%s: %s évszám nélküli, van egyező évű találat, kihagyva' % (adapter.name, movie.get('url')))
        else:
            unknown.append((movie, adapter))
    if unknown:
        def probe(pair):
            try:
                return page_years(pair[0].get('url') or '')
            except Exception:  # noqa: BLE001
                return []
        with ThreadPoolExecutor(max_workers=min(6, len(unknown))) as pool:
            results = list(pool.map(probe, unknown))
        for pair, years in zip(unknown, results):
            if years and not any(abs(y - want) <= 1 for y in years):
                if log:
                    log('%s: %s oldal-évszám %s ≠ %d, kihagyva' % (pair[1].name, pair[0].get('url'), years, want))
                continue
            keep.append(pair)
    keep_ids = {id(pair[0]) for pair in keep}
    return [pair for pair in tasks if id(pair[0]) in keep_ids]


def _add_adapter_hosts(title, path):
    """Automatically search providers on movie open, showing live progress and host rows."""
    cached_sources = load_host_cache(title, path)
    if cached_sources is not None:
        return render_host_rows(title, cached_sources)

    records = []
    errors = []
    counts = quality_counts()
    from . import visual
    wait_progress_window_closed()
    progress = visual.make_search_progress(
        'HOSTKERESÉS  |  %s' % title, 'Forrásoldalak előkészítése...', title=title,
        year=META.get('year', '') if isinstance(META, dict) else '',
        poster=META.get('poster', '') if isinstance(META, dict) else '',
        fanart=META.get('fanart', '') if isinstance(META, dict) else '',
        fallback=PausableProgress)
    cancelled = False
    total_adapters = len(ADAPTERS)
    adapters_init(progress, [adapter.name for adapter in ADAPTERS])
    for adapter in ADAPTERS:
        adapter_mark(progress, adapter.name, 'busy')
    found_counts = {}
    perf = {}       # adapter név -> (másodperc, volt találat, hiba): a prioritási lista tanulásához
    search_context = dict(META) if isinstance(META, dict) else {}
    # Futó csővezeték: a pontos címegyezésű találat hostjait azonnal olvassuk, nem a teljes keresés vége után.
    early, early_pool = {}, ThreadPoolExecutor(max_workers=4)
    early_title, early_year = normalize_title(title), _year(META.get('year') if isinstance(META, dict) else '')

    def early_sources(movie, adapter):
        with timed('adapter sources %s' % adapter.name):
            try:
                found = screened_sources(adapter, movie)
                for source in found:
                    source['adapter_name'] = source.get('adapter_name') or adapter.name
                return adapter, found, None
            except Exception as exc:  # noqa: BLE001
                return adapter, [], exc

    def early_start(adapter, found):
        for movie in found:
            try:
                if normalize_title(movie.get('title', '')) != early_title:
                    continue
                movie_year = _year(movie.get('year'))
                if early_year and movie_year and abs(int(movie_year) - int(early_year)) > 1:
                    continue
                key = (movie.get('adapter_id'), movie.get('url'))
                if key not in early:
                    early[key] = early_pool.submit(early_sources, movie, adapter)
            except Exception:  # noqa: BLE001 - a csővezeték hibája ne akadályozza a keresést
                pass

    def search_one(adapter):
        with timed('adapter search %s' % adapter.name):
            try:
                contextual_search = getattr(adapter, 'search_with_meta', None)
                found = (contextual_search(title, search_context) if callable(contextual_search)
                         else adapter.search(title))
                return adapter, found or [], None
            except Exception as exc:  # noqa: BLE001
                return adapter, [], exc
    try:
        update_source_progress(progress, 5, 'minden forrás', 0, total_adapters, counts, 'FORRÁSKERESÉS')
        done = 0
        limit, started_loop = search_time_limit(), time.time()
        last_progress = started_loop      # utolsó adapter-befejezés: a korlát az elakadt, nem a lassú adaptert zárja le
        pool = ThreadPoolExecutor(max_workers=max(1, total_adapters))
        try:
            futures = [pool.submit(search_one, adapter) for adapter in ADAPTERS]
            pending = set(futures)
            while pending and not cancelled:
                now_t = time.time()
                if limit and any(found_counts.values()) and (now_t - last_progress > limit
                                                             or now_t - started_loop > limit * 2.5):
                    for adapter in ADAPTERS:
                        if adapter.name not in found_counts and not any(
                                f.done() and f.result()[0] is adapter for f in futures):
                            adapter_mark(progress, adapter.name, 'none', None, 'időkorlát')
                            perf[adapter.name] = (limit, False, True)
                    xbmc.log('%s search time limit (%ds): %d adapters left unfinished' % (
                        ADDON_ID, limit, len([f for f in pending if not f.done()])), xbmc.LOGINFO)
                    break
                finished = {f for f in pending if f.done()}
                pending -= finished
                if finished:
                    last_progress = time.time()
                for fut in finished:
                    adapter, found, exc = fut.result()
                    done += 1
                    if exc is not None:
                        errors.append('%s: %s' % (adapter.name, exc))
                        xbmc.log('%s adapter search failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
                        adapter_mark(progress, adapter.name, 'error')
                        perf[adapter.name] = (time.time() - started_loop, False, True)
                    else:
                        found_counts[adapter.name] = len(found)
                        perf[adapter.name] = (time.time() - started_loop, bool(found), False)
                        early_start(adapter, found)
                        if found:
                            adapter_mark(progress, adapter.name, 'wait', None, 'találat: %d film' % len(found))
                        else:
                            adapter_mark(progress, adapter.name, 'none')
                    update_source_progress(
                        progress, int(25 * done / max(1, total_adapters)),
                        adapter.name, done, total_adapters, counts, 'FORRÁSKERESÉS'
                    )
                if progress.iscanceled():
                    cancelled = True
                elif pending:
                    time.sleep(0.1)
            for fut in futures:     # keep adapter order stable
                if fut.done():
                    records.extend(fut.result()[1])
        finally:
            _stop_pool(pool)
    except Exception as exc:
        errors.append('Adapter keresés: %s' % exc)
        xbmc.log('%s progress/search error: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)

    wanted = normalize_title(title)
    groups = group_movies(records)
    want_year = _year(META.get('year'))
    if want_year:    # same title, other year = another film (e.g. an older "A fenevad"): drop it
        groups = [g for g in groups if not g.get('year') or abs(int(g['year']) - int(want_year)) <= 1]
    matches = [group for group in groups if normalize_title(group.get('title', '')) == wanted]
    if not matches and not cancelled and wanted:
        stopwords = {'a', 'az', 'the', 'and', 'of', 'at', 'to', 'in', 'on', 'for'}
        wanted_tokens = set(wanted.split()) - stopwords
        ranked = []
        for group in groups:
            candidate = normalize_title(group.get('title', ''))
            candidate_tokens = set(candidate.split()) - stopwords
            shared = wanted_tokens & candidate_tokens
            overlap = len(shared) / float(max(1, len(wanted_tokens)))
            similarity = SequenceMatcher(None, wanted, candidate).ratio()
            if similarity >= 0.72 or (shared and similarity >= 0.40 and overlap >= 0.30):
                ranked.append((max(similarity, overlap), group))
        ranked.sort(key=lambda entry: entry[0], reverse=True)
        candidates = [group for _, group in ranked[:6]]
        if len(candidates) == 1:
            candidate_title = candidates[0].get('title', 'Ismeretlen cím')
            with paused(progress):
                same = xbmcgui.Dialog().yesno(
                    'Nem pontos címegyezés', 'A forrás ezt találta: %s' % candidate_title,
                    'Ez a keresett film: %s?' % title
                )
            if same:
                matches = candidates
        elif candidates:
            with paused(progress):
                choice = xbmcgui.Dialog().select('Lehetséges címek', [g.get('title', 'Film') for g in candidates])
            if choice >= 0:
                matches = [candidates[choice]]

    matches = confirm_extra_groups(wanted, groups, matches, cancelled, progress)
    try:
        for _g in matches:
            for _m in _g.get('movies', []):
                xbmc.log('%s match for "%s": group=%r adapter=%s title=%r year=%s url=%s' % (
                    ADDON_ID, title, _g.get('title'), _m.get('adapter_id'), _m.get('title'), _m.get('year'), _m.get('url')), xbmc.LOGINFO)
    except Exception:  # noqa: BLE001
        pass
    sources = []
    if matches and not cancelled:
        group = dict(matches[0])
        if len(matches) > 1:
            # ugyanaz a cím, de a források eltérő évszámot adnak (±1, pl. 2026 / 2025): nem külön film, egy csoport
            merged, seen_keys = [], set()
            for other in matches:
                for movie in other.get('movies', []):
                    key = (movie.get('adapter_id'), movie.get('url'))
                    if key not in seen_keys:
                        seen_keys.add(key)
                        merged.append(movie)
            group['movies'] = merged
        by_id = {adapter.adapter_id: adapter for adapter in ADAPTERS}
        tasks = [(movie, by_id.get(movie.get('adapter_id'))) for movie in group.get('movies', [])]
        tasks = [(movie, adapter) for movie, adapter in tasks if adapter]
        tasks = filter_by_year(tasks, want_year, lambda m: xbmc.log('%s ÉVSZŰRÉS %s' % (ADDON_ID, m), xbmc.LOGINFO))
        seen = {}
        task_names = {adapter.name for _, adapter in tasks}
        for adapter in ADAPTERS:
            if adapter.name in task_names:
                adapter_mark(progress, adapter.name, 'busy', None, 'hostok olvasása...')
            elif found_counts.get(adapter.name):
                adapter_mark(progress, adapter.name, 'none', None, 'más című találat')
        row_counts = {}

        def sources_one(movie, adapter):
            with timed('adapter sources %s' % adapter.name):
                try:
                    found = screened_sources(adapter, movie)
                    for source in found:
                        source['adapter_name'] = source.get('adapter_name') or adapter.name
                    return adapter, found, None
                except Exception as exc:  # noqa: BLE001
                    return adapter, [], exc
        def ingest(adapter, found, exc):
            """One finished adapter: its rows go into the list and into the live counters."""
            if exc is not None:
                errors.append('%s: %s' % (adapter.name, exc))
                xbmc.log('%s source listing failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
                adapter_mark(progress, adapter.name, 'error')
                return
            accepted = []
            for source in found:
                if source.get('source_url') and not source.get('parent_resolve_only'):
                    key = ('embed', str(source['source_url']).casefold())   # same embed from two adapters: one row
                else:
                    key = (
                        source['adapter_name'], str(source.get('host', '')).casefold(),
                        str(source.get('quality', '')).casefold(), str(source.get('language', '')).casefold(),
                        str(source.get('source_url') or source.get('source_page_url') or source.get('play_url', '')).casefold()
                    )
                if key not in seen:
                    seen[key] = source
                    sources.append(source)
                    accepted.append(source)
                elif key[0] == 'embed' and source['adapter_name'] not in seen[key]['adapter_name'].split(' + '):
                    seen[key]['adapter_name'] += ' + ' + source['adapter_name']   # same row from a mirror site: show both names
            add_quality_counts(counts, accepted)
            row_counts[adapter.name] = row_counts.get(adapter.name, 0) + len(accepted)
            adapter_mark(progress, adapter.name, 'done' if row_counts[adapter.name] else 'none',
                         row_counts[adapter.name] or None, 'host' if row_counts[adapter.name] else 'nincs host')

        try:
            pool = ThreadPoolExecutor(max_workers=max(1, len(tasks)))
            try:
                futures = [early.get((movie.get('adapter_id'), movie.get('url'))) or pool.submit(sources_one, movie, adapter)
                           for movie, adapter in tasks]
                pending, done, ingested = set(futures), 0, set()
                while pending and not cancelled:
                    finished = {f for f in pending if f.done()}
                    pending -= finished
                    for fut in finished:
                        done += 1
                        ingested.add(fut)
                        ingest(*fut.result())       # the counters move while the window is still open
                        update_source_progress(
                            progress, 25 + int(75 * done / max(1, len(tasks))), fut.result()[0].name,
                            done, len(tasks), counts, 'HOSTOK KIOLVASÁSA'
                        )
                    if progress.iscanceled():
                        cancelled = True
                    elif pending:
                        time.sleep(0.1)
                for fut in futures:     # an adapter that finished while the user cancelled still counts
                    if fut.done() and fut not in ingested:
                        ingest(*fut.result())
            finally:
                _stop_pool(pool)
        except Exception as exc:
            errors.append('Forráslista: %s' % exc)
            xbmc.log('%s progress/source error: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
    _stop_pool(early_pool)
    if sources and not cancelled:
        try:
            update_source_progress(progress, 100, 'kész: %d találat' % len(sources), 1, 1, counts, 'KÉSZ')
            time.sleep(0.8)      # a pillanat, amíg a végső darabszám látszik
        except Exception:  # noqa: BLE001
            pass
    progress.close()

    if not cancelled:
        record_adapter_results(perf)
        try:
            save_host_cache(title, path, sources)
        except (OSError, TypeError, ValueError) as exc:
            xbmc.log('%s host cache save failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
    return render_host_rows(title, sources, cancelled, errors)


_SUPPORT = None
SUPPORT_TTL = 7 * 24 * 3600


def _support_path():
    profile = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
    xbmcvfs.mkdirs(profile)
    return os.path.join(profile, 'host_support.json')


def _support_cache():
    """{domain: bool} remembered for a week, so the resolver module need not be imported to list hosts."""
    global _SUPPORT
    if _SUPPORT is None:
        _SUPPORT = {}
        try:
            path = _support_path()
            if os.path.exists(path) and time.time() - os.path.getmtime(path) < SUPPORT_TTL:
                with open(path, 'r', encoding='utf-8') as fh:
                    _SUPPORT = dict(json.load(fh))
        except Exception:  # noqa: BLE001
            _SUPPORT = {}
    return _SUPPORT


def _support_cache_save():
    try:
        with open(_support_path(), 'w', encoding='utf-8') as fh:
            json.dump(_SUPPORT, fh)
    except Exception:  # noqa: BLE001
        pass


def resolver_supports(source):
    """False only for a row whose embed link is known and resolveurl has no resolver for it.
    Rows that still need an embed lookup (parent_resolve_only), direct streams and raw players are kept."""
    url = source.get('source_url') or ''
    if (not url or source.get('parent_resolve_only') or source.get('direct_stream')
            or source.get('allow_raw_source') or not url.startswith(('http://', 'https://'))):
        return True
    domain = urlparse(url).netloc.lower()
    known = _support_cache()
    if domain in known:
        return known[domain]
    if not resolveurl:
        return True
    try:
        ok = bool(resolveurl.HostedMediaFile(url).valid_url())
    except Exception:  # noqa: BLE001 - a resolver bug must not hide the row
        return True
    known[domain] = ok
    _support_cache_save()
    return ok


_QUALIFIER_RE = re.compile(r'\s*[\(\[][^)\]]*(?:felirat|szinkron|magyar|hdcam|\bcam\b|mozis|hd|dvd|bluray|webrip)[^)\]]*[\)\]]', re.I)


def _strip_qualifiers(title):
    """„Tágra zárt szemek (feliratos)” -> „Tágra zárt szemek”."""
    return _QUALIFIER_RE.sub('', title or '').strip()


def confirm_extra_groups(wanted, groups, matches, cancelled=False, progress=None):
    """Van pontos címegyezés, de egy másik forrás hasonló című csoportot is adott (pl. „Sikoly 7 – Hetedik”):
    rákérdezünk, hogy ugyanaz a film-e, és igen esetén a forrásai is bekerülnek. Eltérő szám (Sikoly 5 / 7) soha."""
    if not matches or cancelled or not wanted:
        return matches
    stopwords = {'a', 'az', 'the', 'and', 'of', 'at', 'to', 'in', 'on', 'for'}
    wanted_tokens = set(wanted.split()) - stopwords
    wanted_numbers = {t for t in wanted_tokens if t.isdigit()}
    taken = {id(group) for group in matches}
    accepted_auto = []
    ranked = []
    for group in groups:
        if id(group) in taken:
            continue
        candidate = normalize_title(group.get('title', ''))
        if normalize_title(_strip_qualifiers(group.get('title', ''))) == wanted:
            accepted_auto.append(group)      # ugyanaz a cím, csak „(feliratos)” stb. toldalékkal: nem kérdezünk
            continue
        tokens = set(candidate.split()) - stopwords
        if {t for t in tokens if t.isdigit()} != wanted_numbers:
            continue
        shared = wanted_tokens & tokens
        overlap = len(shared) / float(max(1, len(wanted_tokens)))
        similarity = SequenceMatcher(None, wanted, candidate).ratio()
        if similarity >= 0.80 or (shared and similarity >= 0.40 and overlap >= 0.60):
            ranked.append((max(similarity, overlap), group))
    ranked.sort(key=lambda entry: entry[0], reverse=True)
    accepted = list(matches) + accepted_auto
    for _, group in ranked[:2]:
        with paused(progress):
            same = xbmcgui.Dialog().yesno('Hasonló című találat',
                                          'Egy másik forrás ezt találta: %s\nUgyanaz a film? (a forrásai is bekerülnek a listába)'
                                          % group.get('title', 'Ismeretlen cím'),
                                          nolabel='Nem', yeslabel='Igen')
        if same:
            accepted.append(group)
    return accepted


def _wait_busy_gone(timeout=6.0):
    """Waits until Kodi's busy dialog (shown while the plugin folder loads) is gone."""
    waited = 0.0
    while waited < timeout:
        try:
            if not xbmc.getCondVisibility('Window.IsActive(busydialog) | Window.IsActive(busydialognocancel)'):
                return True
        except Exception:  # noqa: BLE001
            return True
        xbmc.sleep(100)
        waited += 0.1
    return False


def autoplay_single(url):
    """Egyetlen forrás esetén nincs mit választani: a lejátszás magától indul.
    A mappa előbb rendesen lezárul (egy „Lejátszás” sorral, így a Vissza nem hibás mappára visz), és a
    PlayMedia csak azután megy ki, hogy a Kodi elfoglaltság-ablaka bezárult. (Korábban a PlayMedia a mappa
    betöltése közben ment ki, a mappát pedig érvénytelenül zártuk: a két párhuzamos szkript versenye időnként
    lefagyasztotta a Kodit.)"""
    item = xbmcgui.ListItem(label='[COLOR FF72D5C9]» Lejátszás[/COLOR]')
    item.setProperty('IsPlayable', 'true')
    xbmcplugin.addDirectoryItem(HANDLE, url, item, False)
    xbmcplugin.endOfDirectory(HANDLE, succeeded=True)
    xbmcplugin.endOfDirectory = lambda *args, **kwargs: None   # a hívó utólagos finish()-e már ne zárja újra
    _wait_busy_gone()
    xbmc.sleep(350)
    try:
        if xbmc.Monitor().abortRequested():
            return True
    except Exception:  # noqa: BLE001
        pass
    xbmc.executebuiltin('PlayMedia("%s")' % url)
    return True


EPISODE_CTX = None          # {'series','title'}: a megnyitott epizód (előzményhez), a dispatch állítja
EPISODE_SEARCH = None       # {'series','season','episode'}: egy részhez a „Keresés a hostokon” sor


def _episode_search_row():
    info = EPISODE_SEARCH
    if not info:
        return
    item = xbmcgui.ListItem(label='[COLOR FF55C7C2]Keresés a hostokon (OK.RU, INDAVIDEO, VK VIDEO, VIDEA): %s. évad %s. rész[/COLOR]'
                            % (info['season'], info['episode']))
    item.setProperty('IsPlayable', 'false')
    xbmcplugin.addDirectoryItem(HANDLE, plugin_url('episode_hostsearch', series=info['series'], season=info['season'],
                                                   episode=info['episode'], title=info.get('title', '')), item, True)


def _fold_title(text):
    import unicodedata
    text = unicodedata.normalize('NFKD', str(text or '').casefold())
    return re.sub(r'[^a-z0-9]+', '', ''.join(c for c in text if not unicodedata.combining(c)))


def alt_title_row(current_title, original, year='', path=''):
    """Lista alján: „Keresés eredeti címmel” sor (külföldi címen futtatja újra az adapterkeresést)."""
    original = (original or '').strip()
    if not original or _fold_title(original) == _fold_title(current_title) or EPISODE_SEARCH:
        return
    item = xbmcgui.ListItem(label='[COLOR FF55C7C2]Keresés eredeti címmel: [B]%s[/B][/COLOR]' % original)
    item.setProperty('IsPlayable', 'false')
    try:
        from .icons import icon_art
        item.setArt(icon_art('search') or {})
    except Exception:  # noqa: BLE001
        pass
    xbmcplugin.addDirectoryItem(HANDLE, plugin_url('alt_hostsearch', title=original, year=year or '', path=path or ''),
                                item, True)


def add_adapter_hosts(title, path):
    # A külön „Keresés eredeti címmel” sor (alt_title_row) kikapcsolva: a webes videóhostok adapterei
    # maguk is keresnek az eredeti címen (adapters.base.with_alt). Visszakapcsolás: alt_title_row hívása.
    return _add_adapter_hosts(title, path)


def render_host_rows(title, sources, cancelled=False, errors=None, respect_only_resolvable=True):
    errors = errors or []
    hidden = 0
    try:
        only = ADDON.getSettingBool('only_resolvable')
    except Exception:  # noqa: BLE001
        only = False
    if only and respect_only_resolvable:
        kept = [src for src in sources if resolver_supports(src)]
        hidden, sources = len(sources) - len(kept), kept
    _PRIO.clear()
    _PRIO.update(_astats_load())
    sources = sorted(sources, key=source_quality_sort_key)
    shown = '%s [COLOR FFFFD700](%s)[/COLOR]' % (title, META['year']) if META.get('year') else title
    header = xbmcgui.ListItem(label='[COLOR FF65758B]--- %s | FILMHOSTOK ---[/COLOR]' % shown)
    header.setProperty('IsPlayable', 'false')
    xbmcplugin.addDirectoryItem(HANDLE, plugin_url('noop'), header, False)
    if not sources:
        message = 'Nem találtam elérhető hostot ehhez a filmhez.'
        if cancelled:
            message = 'A hostkeresést megszakítottad.'
        elif errors:
            message += ' Egyes adapterek nem válaszoltak.'
        elif hidden:
            message += ' (%d host kiszűrve: a ResolveURL nem támogatja)' % hidden
        item = xbmcgui.ListItem(label='[COLOR FF9AA6B2]%s[/COLOR]' % message)
        item.setProperty('IsPlayable', 'false')
        xbmcplugin.addDirectoryItem(HANDLE, plugin_url('noop'), item, False)
        _episode_search_row()
        return

    token = save_source_queue(title, sources)
    if len(sources) == 1 and not EPISODE_SEARCH:
        autoplay_single(plugin_url('play_sources', token=token, index=0))
        return
    stats = _stats_load()
    for index, source in enumerate(sources):
        item = build_host_item(source, title, META, stats)
        xbmcplugin.addDirectoryItem(HANDLE, plugin_url('play_sources', token=token, index=index), item, False)
    _episode_search_row()


def hls_adaptive_mode():
    """0 = ki, 1 = csak a Vidara-féle HLS, 2 = minden HLS forrás az inputstream.adaptive-on át."""
    try:
        return int(ADDON.getSettingInt('hls_adaptive'))
    except (TypeError, ValueError):
        return 1


def apply_hls_adaptive(stream, host):
    """A HLS (.m3u8) adást az inputstream.adaptive játssza (háttérben tölt előre, újrapróbál), nem az ffmpeg
    soros HLS-olvasója; ez utóbbi minden lassú szeletnél megakad. Visszaad: az eredeti stream-et, vagy
    {'path': url, 'props': {...}} szótárt. Ha az inputstream.adaptive nincs meg, minden marad a régi."""
    mode = hls_adaptive_mode()
    if not mode or not isinstance(stream, str):
        return stream
    url, _sep, headers = stream.partition('|')
    if '.m3u8' not in urlparse(url).path.lower():
        return stream
    if mode == 1 and 'vidara' not in ('%s %s' % (host, headers)).lower():
        return stream
    try:
        if not xbmc.getCondVisibility('System.HasAddon(inputstream.adaptive)'):
            return stream
    except Exception:  # noqa: BLE001
        return stream
    props = {'inputstream': 'inputstream.adaptive', 'inputstream.adaptive.manifest_type': 'hls'}
    if headers:
        props['inputstream.adaptive.manifest_headers'] = headers
        props['inputstream.adaptive.stream_headers'] = headers
    xbmc.log('%s HLS lejátszás az inputstream.adaptive-on át (%s)' % (ADDON_ID, host), xbmc.LOGINFO)
    return {'path': url, 'props': props}


def resolved_stream_url(result):
    if isinstance(result, dict):
        result = result.get('url') or result.get('stream_url') or ''
    elif isinstance(result, (tuple, list)):
        result = result[0] if result else ''
    if isinstance(result, str) and result.startswith(('http://', 'https://')):
        return result
    return ''


_HU_SUB_RE = re.compile(r'(?:^|[^a-z0-9])(hu|hun|hungarian|magyar)(?:[^a-z0-9]|$)')


def order_subtitles(subtitles):
    """Subtitle urls from a resolver: Hungarian first (Kodi picks the first external track)."""
    if isinstance(subtitles, dict):
        pairs = [(str(key).casefold(), str(value)) for key, value in subtitles.items()]
    elif isinstance(subtitles, (list, tuple)):
        pairs = [('', str(value)) for value in subtitles]
    else:
        return []
    pairs = [(key, value) for key, value in pairs if value.startswith(('http://', 'https://'))]

    def is_hungarian(pair):
        key, value = pair
        path = urlparse(value).path.casefold()
        return bool(_HU_SUB_RE.search(key) or _HU_SUB_RE.search(path))

    pairs.sort(key=lambda pair: 0 if is_hungarian(pair) else 1)     # stable: the rest keeps its order
    return [value for _key, value in pairs]


def resolve_with_subtitles(source_url):
    """ResolveURL's resolve() drops the subtitle tracks a host publishes (Voe has about 30).

    The resolver itself can return them: get_media_url(host, media_id, subs=True) gives
    (stream, {label: url}). Only resolvers that accept `subs` are asked; anything else, or any
    failure, gives ('', []) and the ordinary resolve() runs as before.
    """
    if not resolveurl:
        return '', []
    try:
        media = resolveurl.HostedMediaFile(source_url)
        if not media or not media.valid_url():
            return '', []
        resolvers = media.get_resolvers()
        if not resolvers:
            return '', []
        resolver = resolvers[0]
        try:
            import inspect
            if 'subs' not in inspect.signature(resolver.get_media_url).parameters:
                return '', []
        except (TypeError, ValueError):
            return '', []
        host, media_id = resolver.get_host_and_id(source_url)
        result = resolver.get_media_url(host, media_id, subs=True)
        if isinstance(result, (tuple, list)) and len(result) >= 2:
            stream, tracks = result[0], order_subtitles(result[1])
        else:
            stream, tracks = result, []
        if isinstance(stream, str) and stream.startswith('//'):      # what HostedMediaFile does as well
            stream = 'http:' + stream
        return resolved_stream_url(stream), tracks
    except Exception as exc:  # noqa: BLE001 - never block playback for a subtitle feature
        xbmc.log('%s subtitle-aware resolve failed: %s' % (ADDON_ID, exc), xbmc.LOGINFO)
        return '', []


# --- host-megbízhatóság (a lejátszási próbák eredményéből) -------------------------------------------------

_STAT_KEY = 'hoststat'
_STAT_TTL = 30 * 86400


def _plain(value):
    return re.sub(r'\[/?COLOR[^\]]*\]|\[/?B\]', '', str(value or ''), flags=re.I).strip()


def _stat_key(host):
    from . import visual
    key = visual.host_key(host)
    return key if key != 'host' else _plain(host).lower()[:60]


def _stats_load():
    try:
        db = _db()
        data = db.get_json(_STAT_KEY, _STAT_TTL) if db is not None else None
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def record_host_result(host, ok):
    """Egy lejátszási próba eredménye: [sikeres, sikertelen] darabszám hostonként (30 napig él)."""
    try:
        key = _stat_key(host)
        db = _db()
        if not key or db is None:
            return
        data = _stats_load()
        entry = list(data.get(key) or [0, 0])
        entry[0 if ok else 1] += 1
        data[key] = entry
        db.set_json(_STAT_KEY, data)
    except Exception:  # noqa: BLE001
        pass


def host_trust(host, stats=None):
    """'good' (már lejátszott nálad), 'bad' (többször sem sikerült), különben ''."""
    entry = (stats if stats is not None else _stats_load()).get(_stat_key(host))
    if not entry or len(entry) != 2:
        return ''
    ok, bad = entry
    if ok >= 1 and ok >= bad:
        return 'good'
    if bad >= 2 and ok == 0:
        return 'bad'
    return ''


def language_badge(source):
    """Színes nyelvjelvény; a címke a forrásoldal adata (a hangsávot nem ellenőrizzük)."""
    raw = _plain(source_details_text(source))
    rank = source_language_rank(source)
    if rank == 0:
        label = 'Magyar' if raw.lower() in ('', 'hu', 'hun') else raw
        color = 'FF66CC88'
    elif rank == 2:
        label, color = raw or 'Felirat', 'FF77B5FF'
    elif rank == 3:
        label, color = raw or 'Eredeti nyelv', 'FFFFB86C'
    else:
        return '[COLOR FF9AA6B2]nyelv ismeretlen[/COLOR]'
    return '[COLOR %s][B]%s[/B][/COLOR] [COLOR FF6B7787]· oldal szerint[/COLOR]' % (color, label)


_TRUST_TEXT = {
    'good': ('[COLOR FF66CC88]bevált[/COLOR]', 'bevált: már lejátszott nálad'),
    'bad': ('[COLOR FFFF7777]gyanús[/COLOR]', 'gyanús: többször sem sikerült nálad'),
    '': ('', 'még nincs adat'),
}


def _tokens(text):
    text = unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode('ascii').lower()
    return set(t for t in re.findall(r'[a-z0-9]+', text) if len(t) >= 3 and not (len(t) == 4 and t.isdigit()))


# --- YouTube-sorok ellenőrzése ----------------------------------------------------------------------------------
# Egyes adapterek YouTube-hostot is adnak: ez lehet előzetes, jelenet, kritika vagy teljes feltöltés. A valódi cím
# az oEmbed-ből kérhető (gyors, kulcs nélküli); előzetes/jelenet/stb. címet kidobunk, a többit megjelöljük.

_YT_BAD = re.compile(r'(?i)\b(el[őo]zetes|trailer|teaser|jelenet|scene|clip|r[ée]szlet|fragment|featurette|making\s?of|'
                     r'kulissza|interj[úu]|interview|reaction|review|kritika|bemutat[óo]|tv\s?spot|promo|soundtrack|'
                     r'filmzene|magyarázat|elemz[ée]s|top\s?\d+|bakik|outtakes?)\b')
_YT_FULL = re.compile(r'(?i)(teljes\s+film|full\s+movie|teljes\s+mozifilm|magyarul|magyar\s+szinkron|hungarian|online\s+film)')
_YT_ID = re.compile(r'(?:v=|youtu\.be/|/embed/|/shorts/)([A-Za-z0-9_-]{11})')
_YT_TITLES = {}


def _is_youtube_host(host):
    host = str(host or '').lower()
    return 'youtube' in host or host == 'youtu.be' or host.endswith('.youtu.be')


def _youtube_title(source):
    """A YouTube-videó tényleges címe (oEmbed); '' ha nem sikerült lekérni."""
    url = ' '.join(str(source.get(k) or '') for k in ('source_url', 'play_url', 'source_page_url'))
    found = _YT_ID.search(url)
    if not found:
        return ''
    video_id = found.group(1)
    if video_id in _YT_TITLES:
        return _YT_TITLES[video_id]
    title = ''
    try:
        from .net import get_json
        data, _final = get_json('https://www.youtube.com/oembed?format=json&url=' +
                                'https%3A%2F%2Fwww.youtube.com%2Fwatch%3Fv%3D' + video_id, timeout=6)
        title = ' '.join(str((data or {}).get('title') or '').split())
    except Exception:  # noqa: BLE001 - ellenőrzés nélkül is megmarad a sor
        title = ''
    _YT_TITLES[video_id] = title
    return title


def screen_youtube(found, movie_title):
    """A YouTube-sorokat kiveszi a listából: a lejátszó nem tudja feloldani őket (előzetes/jelenet/más videó)."""
    kept = [s for s in found if not _is_youtube_host(s.get('host'))]
    if len(kept) != len(found):
        xbmc.log('%s YouTube-sor kiszűrve: %d' % (ADDON_ID, len(found) - len(kept)), xbmc.LOGINFO)
    return kept


def screened_sources(adapter, movie):
    found = adapter.sources(movie) or []
    try:
        return screen_youtube(found, movie.get('query') or movie.get('title') or '')
    except Exception:  # noqa: BLE001
        return found


def title_mismatch(found, title):
    """Igaz, ha a talált cím szavai közül a keresett cím szavainak kevesebb mint fele szerepel benne."""
    want, have = _tokens(title), _tokens(found)
    if not want or not have:
        return False
    return len(want & have) / float(len(want)) < 0.5


_AUDIO_PATTERNS = ((r'atmos', 'ATMOS'), (r'truehd', 'TRUEHD'), (r'dts[\s-]?(?:hd|ma|x)', 'DTS-HD'), (r'\bdts\b', 'DTS'),
                   (r'e[\s-]?ac[\s-]?3|dd\+|ddp', 'E-AC3'), (r'\bac[\s-]?3\b|\bdd\s?5\.?1|dolby', 'AC3'),
                   (r'7\.1', '7.1'), (r'5\.1', '5.1'))


def audio_tag(source):
    """Térhatású hang jelzése a feltöltő által adott szövegből (cím, megjegyzés): pl. 'AC3 5.1'. Üres, ha nincs jel."""
    text = ' '.join(str(source.get(k) or '') for k in ('found_title', 'language', 'storage', 'quality')).lower()
    found = []
    for pattern, label in _AUDIO_PATTERNS:
        if re.search(pattern, text) and label not in found:
            found.append(label)
    if not found:
        return ''
    if re.search(r'5\.1', text) and '5.1' not in found:
        found.append('5.1')
    return ' '.join(found[:2])


def build_host_item(source, title, meta=None, stats=None):
    """Egy host-sor: host-ikon, színes minőség- és nyelvjelvény, adapter, megbízhatósági jel."""
    from . import visual
    meta = meta if isinstance(meta, dict) else {}
    host = _plain(source.get('host') or 'ismeretlen host')
    provider = _plain(source.get('adapter_name') or 'FORRÁS')
    quality = _plain(source.get('quality') or '') or 'N/A'
    trust = host_trust(host, stats)
    label = '[COLOR %s][B]%s[/B][/COLOR]   [COLOR FFFFFFFF][B]%s[/B][/COLOR]   [COLOR FF6B7787]·[/COLOR]   [COLOR FFD9B15F]%s[/COLOR]' % (
        quality_color(quality), quality, host, provider)
    if _TRUST_TEXT[trust][0]:
        label += '   ' + _TRUST_TEXT[trust][0]
    off = known_length_mismatch(source)
    if off:
        label += '   [COLOR FFE0A458][B](MÁS HOSSZ: %d p)[/B][/COLOR]' % off
    audio = audio_tag(source)
    if audio:
        label += '   [COLOR FF77B5FF][B][%s][/B][/COLOR]' % audio.replace('[', '(')
    found = _plain(source.get('found_title') or '').replace('[', '(').replace(']', ')')
    note = source.get('yt_note')
    if note:
        tag = {'full': ('FF66CC88', 'TELJES FILM?'), 'unsure': ('FFE0A458', 'NEM BIZTOS, FILM-E'),
               'unknown': ('FFE0A458', 'NEM ELLENŐRIZHETŐ')}.get(note, ('FFE0A458', '?'))
        label += '   [COLOR %s][B](%s)[/B][/COLOR]' % (tag[0], tag[1])
    if found:
        # külső hostoknál: a ténylegesen talált videó eredeti címe (halvány szürke, dőlt) – látszik, miért azonosította
        suspicious = title_mismatch(found, title)
        label += '   [COLOR %s][I]%s%s[/I][/COLOR]' % ('FFE0A458' if suspicious else 'FF7C8794', '? ' if suspicious else '',
                                                     found if len(found) <= 70 else found[:67] + '...')
    item = xbmcgui.ListItem(label=label, label2=language_badge(source))
    lang_rank = source_language_rank(source)
    lang_color = {0: 'FF66CC88', 1: 'FF9AA6B2', 2: 'FF77B5FF', 3: 'FFFFB86C'}.get(lang_rank, 'FF9AA6B2')
    trust_color = {'good': 'FF66CC88', 'bad': 'FFFF7777'}.get(trust, 'FF9AA6B2')
    muted = 'FF8FA1B5'
    plot = ['[COLOR FFFFFFFF][B]%s[/B][/COLOR]' % host,
            '[COLOR %s]Forrás:[/COLOR] [COLOR FFD9B15F][B]%s[/B][/COLOR]' % (muted, provider),
            '[COLOR %s]Minőség:[/COLOR] [COLOR %s][B]%s[/B][/COLOR] [COLOR FF6B7787](a forrásoldal szerint)[/COLOR]' % (
                muted, quality_color(quality), quality),
            '[COLOR %s]Nyelv:[/COLOR] [COLOR %s][B]%s[/B][/COLOR] [COLOR FF6B7787](a forrásoldal szerint)[/COLOR]' % (
                muted, lang_color, _plain(source_details_text(source)) or 'nincs megadva'),
            '[COLOR %s]Megbízhatóság:[/COLOR] [COLOR %s]%s[/COLOR]' % (muted, trust_color, _TRUST_TEXT[trust][1])]
    if found:
        plot.insert(1, '[COLOR %s]Talált cím:[/COLOR] [COLOR FFB8C2CC][I]%s[/I][/COLOR]' % (muted, found))
        if title_mismatch(found, title):
            plot.insert(2, '[COLOR FFE0A458]A talált cím eltér a keresettől: lehet, hogy nem ez a film.[/COLOR]')
    if meta.get('plot'):
        plot.append('')
        plot.append('[COLOR FFE6ECF2]%s[/COLOR]' % meta['plot'])
    info = {'title': title, 'mediatype': 'movie', 'plot': '\n'.join(plot)}
    if meta.get('year'):
        info['year'] = meta['year']
    set_video_info(item, info)
    icon = visual.host_icon(host)
    art = {'thumb': icon, 'icon': icon}
    if meta.get('poster'):
        art['poster'] = meta['poster']
    if meta.get('fanart'):
        art['fanart'] = meta['fanart']
    item.setArt(art)
    item.setProperty('IsPlayable', 'true')
    return item


# --- lejátszás utáni jelentés ----------------------------------------------------------------------------------

_AUDIO_NAMES = {'hun': 'magyar', 'hu': 'magyar', 'eng': 'angol', 'en': 'angol', 'ger': 'német', 'deu': 'német',
                'de': 'német', 'fre': 'francia', 'fra': 'francia', 'fr': 'francia', 'spa': 'spanyol', 'es': 'spanyol',
                'rus': 'orosz', 'ru': 'orosz', 'ita': 'olasz', 'it': 'olasz', 'und': 'ismeretlen', '': 'ismeretlen'}


def classify_width(width):
    if width >= 3000:
        return '4K'
    if width >= 1800:
        return '1080p'
    if width >= 1200:
        return '720p'
    if width >= 640:
        return 'SD'
    return 'kis felbontás'


def _label_min_width(quality):
    q = str(quality or '').upper()
    if '2160' in q or '4K' in q:
        return 3000
    if '1080' in q:
        return 1800
    if '720' in q:
        return 1200
    return 0


_PENDING_REPORT = None


_MISMATCH_TTL = 30 * 86400


_FILE_ID_RX = re.compile(r'/([a-z0-9]{10,16})(?:_[a-z0-9]{1,3})?(?:\.(?:mp4|m3u8|html))?/?(?:[?#]|$)', re.I)


def file_id(url):
    """A videófájl azonosítója az URL-ből (pl. voe: .../e/yxg8ufsqqgvb vagy .../yxg8ufsqqgvb_n.mp4); ugyanaz a fájl más tükörről is."""
    path = urlparse(str(url or '').split('|')[0]).path
    found = _FILE_ID_RX.search(path + '?')
    return found.group(1).lower() if found else ''


def _source_fingerprints(source):
    keys = []
    raw = str(source.get('source_url') or source.get('play_url') or source.get('source_page_url') or source.get('video_id') or '')
    if raw:
        keys.append('sm:' + hashlib.sha1(raw.encode('utf-8')).hexdigest())
    for candidate in (source.get('source_url'), source.get('play_url'), source.get('resolved_url')):
        fid = file_id(candidate)
        if fid:
            keys.append('smid:' + fid)
    return list(dict.fromkeys(keys))


def length_mismatch(actual_seconds, expected_seconds):
    """True, ha a lejátszott hossz érdemben eltér a film ismert hosszától (> max(6 perc, 5,5%)). Ismeretlen adat: False."""
    try:
        actual, expected = float(actual_seconds or 0), float(expected_seconds or 0)
    except (TypeError, ValueError):
        return False
    if actual < 300 or expected < 600:         # még nem ismert hossz / élő adás / túl rövid adat
        return False
    return abs(actual - expected) > max(360.0, expected * 0.055)


def remember_length_mismatch(source, actual_minutes):
    try:
        db = _db()
        if db is not None:
            for key in _source_fingerprints(source):
                db.set_json(key, {'minutes': int(actual_minutes)})
    except Exception:  # noqa: BLE001
        pass


def known_length_mismatch(source):
    """Percben a korábban mért, eltérő hossz, vagy 0."""
    try:
        db = _db()
        if db is None:
            return 0
        for key in _source_fingerprints(source):
            data = db.get_json(key, _MISMATCH_TTL)
            if isinstance(data, dict) and data.get('minutes'):
                return int(data['minutes'])
    except Exception:  # noqa: BLE001
        pass
    return 0


def stream_report(source, wait=25.0):
    """A lejátszó valós adatai (felbontás, hangsávok) a forrásoldal címkéje mellé.
    A felbontás pixelből ered; a hangsáv nyelve csak akkor, ha a host megadja."""
    try:
        player = xbmc.Player()
        monitor = xbmc.Monitor()
        deadline = time.time() + wait
        width = height = 0
        while time.time() < deadline and not monitor.abortRequested():
            if player.isPlayingVideo():
                try:
                    width = int(xbmc.getInfoLabel('Player.Process(videowidth)') or 0)
                    height = int(xbmc.getInfoLabel('Player.Process(videoheight)') or 0)
                except ValueError:
                    width = height = 0
                if width and height:
                    break
            xbmc.sleep(500)
        if not (width and height):
            return
        xbmc.sleep(1500)                      # a hangsávok betöltődésére
        audio = []
        try:
            audio = [_AUDIO_NAMES.get(str(code).lower(), str(code)) for code in player.getAvailableAudioStreams()]
        except Exception:  # noqa: BLE001
            pass
        subs = 0
        try:
            subs = len(player.getAvailableSubtitleStreams())
        except Exception:  # noqa: BLE001
            pass
        actual = classify_width(width)
        parts = ['valós kép: %dx%d (%s)' % (width, height, actual)]
        label = _plain(source.get('quality'))
        if label and label.upper() != 'N/A':
            note = 'oldal szerint: %s' % label
            if 0 < _label_min_width(label) > width:
                note += ', de kisebb'
            parts.append(note)
        if audio:
            parts.append('hang: %s' % ', '.join(dict.fromkeys(audio)))
        if subs:
            parts.append('%d felirat' % subs)
        total = 0.0         # hosszellenőrzés: a lejátszott videó hossza a film ismert hosszához képest
        try:
            for _ in range(8):
                total = float(player.getTotalTime() or 0)
                if total >= 300:
                    break
                xbmc.sleep(500)
        except Exception:  # noqa: BLE001
            total = 0.0
        try:
            expected = float((META.get('duration') if isinstance(META, dict) else 0) or 0)
        except (TypeError, ValueError):
            expected = 0.0
        mismatch = length_mismatch(total, expected)
        if total >= 300:
            if expected >= 600:
                parts.append('hossz: %d p (film: %d p, %s)' % (round(total / 60.0), round(expected / 60.0),
                                                              'ELTÉR' if mismatch else 'egyezik'))
            else:
                parts.append('hossz: %d p (a film hossza ismeretlen)' % round(total / 60.0))
        xbmc.log('%s HOSSZ: lejátszott %.0f p, várt %.0f p -> %s' % (
            ADDON_ID, total / 60.0, expected / 60.0,
            'ELTÉRÉS' if mismatch else ('egyezik' if expected >= 600 else 'nincs adat')), xbmc.LOGINFO)
        xbmcgui.Dialog().notification('A lejátszott stream', '  ·  '.join(parts), xbmcgui.NOTIFICATION_INFO, 7000, False)
        if mismatch:
            remember_length_mismatch(source, round(total / 60.0))
            xbmc.sleep(7200)
            xbmcgui.Dialog().notification(
                'Lehet, hogy másik film', 'A lejátszott videó %d perces, a film %d perces. Próbálj másik sort.' % (
                    round(total / 60.0), round(expected / 60.0)),
                xbmcgui.NOTIFICATION_WARNING, 9000, False)
    except Exception as exc:  # noqa: BLE001
        xbmc.log('%s stream report failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)


def playing_notice(host, adapter_name, source, subtitles=None):
    """A short toast naming the host that really plays (the progress window closes at once),
    then the real picture/audio data of the stream."""
    parts = [_plain(host) or 'ismeretlen host']
    provider = _plain(adapter_name)
    if provider:
        parts.append(provider)
    quality = _plain(source.get('quality'))
    if quality and quality.upper() != 'N/A':
        parts.append(quality)
    if subtitles:
        parts.append('%d felirat' % len(subtitles))
    try:
        xbmcgui.Dialog().notification('Lejátszás indul', '  ·  '.join(parts), xbmcgui.NOTIFICATION_INFO, 5000, False)
    except Exception:  # noqa: BLE001
        pass
    record_host_result(host, True)
    global _PENDING_REPORT
    _PENDING_REPORT = source


def run_pending_report():
    """A folyamatablak bezárása után fut: a lejátszott stream valós adatainak jelentése."""
    global _PENDING_REPORT
    source, _PENDING_REPORT = _PENDING_REPORT, None
    if source is not None:
        stream_report(source)


def play_sources(token, start_index):
    """Start with the clicked row, then move to later rows only on a resolve failure."""
    queue = load_source_queue(token)
    if not queue:
        xbmcgui.Dialog().notification('Mafab.hu', 'A forráslista lejárt; nyisd meg újra a filmet.', xbmcgui.NOTIFICATION_WARNING)
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    title = queue.get('title', 'Film')
    sources = queue['sources']
    try:
        start_index = max(0, int(start_index))
    except (TypeError, ValueError):
        start_index = 0
    if start_index >= len(sources):
        xbmcgui.Dialog().notification('Mafab.hu', 'A kiválasztott forrássor már nem érhető el.', xbmcgui.NOTIFICATION_WARNING)
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return

    if sources[start_index].get('open_url'):
        # másik bővítmény saját lista-/kereső nézete (pl. NetMozi): nem lejátszás, hanem megnyitás;
        # folyamatjelző nélkül, mert nyitott modális ablak mellett a Kodi elutasítja az ablakváltást
        open_url = sources[start_index]['open_url']
        xbmc.log('%s opening %s for row %d' % (ADDON_ID, sources[start_index].get('adapter_name', ''), start_index + 1), xbmc.LOGINFO)
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        time.sleep(0.4)
        deadline = time.time() + 4
        while time.time() < deadline and xbmc.getCondVisibility(
                'System.HasModalDialog | Window.IsActive(busydialog) | Window.IsActive(busydialognocancel)'):
            time.sleep(0.15)
        xbmc.executebuiltin('ActivateWindow(Videos,"%s",return)' % open_url)
        return

    progress = PausableProgress()
    progress.create('Forrás ellenőrzése - %s' % title, 'Lejátszható host keresése indul...')
    remaining = len(sources) - start_index
    cancelled = False
    dead_hosts = set()      # domains that already timed out in this attempt: no point retrying each row
    try:
        for offset, index in enumerate(range(start_index, len(sources))):
            if progress.iscanceled():
                cancelled = True
                break
            source = sources[index]
            host = str(source.get('host', 'ismeretlen host'))
            adapter_name = str(source.get('adapter_name', 'forrás'))
            source_url = source.get('source_url', '')
            row_domain = urlparse(source_url).netloc.lower() if source_url else ''
            if row_domain and row_domain in dead_hosts:
                xbmc.log('%s skipping row %d (%s / %s): %s did not answer earlier' % (ADDON_ID, index + 1, adapter_name, host, row_domain), xbmc.LOGINFO)
                continue
            percent = int(offset * 100 / max(1, remaining))
            progress.update(
                percent,
                '[COLOR FFE6ECF2]Host-próba:[/COLOR] [COLOR FFFF9E64]%d/%d[/COLOR]\n'
                '[COLOR FF72D5C9]%s[/COLOR]  |  [COLOR FFD9B15F]%s[/COLOR]\n'
                '[COLOR FFE6ECF2]Embed betöltése, feloldás és elérhetőség ellenőrzése...[/COLOR]' % (
                    offset + 1, remaining, adapter_name, host
                )
            )
            xbmc.log('%s trying row %d/%d (%s / %s)' % (ADDON_ID, index + 1, len(sources), adapter_name, host), xbmc.LOGINFO)
            if not source_url:
                adapter_id = source.get('adapter_id', '')
                adapter = next((item for item in ADAPTERS if item.adapter_id == adapter_id), None)
                source_resolver = getattr(adapter, 'resolve_source_url', None) if adapter else None
                if source_resolver:
                    try:
                        source_url = run_limited(lambda: source_resolver(source), progress) or ''
                    except Exception as exc:
                        error_text = str(exc)
                        xbmc.log('%s embed extraction failed at row %d (%s / %s): %s' % (ADDON_ID, index + 1, adapter_name, host, exc), xbmc.LOGWARNING)
                        lowered_error = error_text.lower()
                        if any(marker in lowered_error for marker in ('cloudflare', 'verification', 'captcha')):
                            status = 'Cloudflare/ellenőrző oldal - nem kerüljük meg; következő forrás...'
                        elif '404' in lowered_error:
                            status = 'A beküldött link 404-es; következő host...'
                        else:
                            status = 'A link lekérése nem sikerült; következő host...'
                        progress.update(
                            percent,
                            '[COLOR FFE6ECF2]Host-próba:[/COLOR] [COLOR FFFF9E64]%d/%d[/COLOR]\n'
                            '[COLOR FF72D5C9]%s[/COLOR]  |  [COLOR FFD9B15F]%s[/COLOR]\n'
                            '[COLOR FFFF7777]%s[/COLOR]' % (offset + 1, remaining, adapter_name, host, status)
                        )
                        if source.get('parent_resolve_only'):
                            continue
                    if source_url:
                        embed_host = urlparse(source_url).netloc
                        progress.update(
                            percent,
                            '[COLOR FFE6ECF2]Host-próba:[/COLOR] [COLOR FFFF9E64]%d/%d[/COLOR]\n'
                            '[COLOR FF72D5C9]%s[/COLOR]  |  [COLOR FFD9B15F]%s => %s[/COLOR]\n'
                            '[COLOR FFE6ECF2]Feloldás és elérhetőség ellenőrzése...[/COLOR]' % (
                                offset + 1, remaining, adapter_name, host, embed_host
                            )
                        )
                        xbmc.log('%s extracted embed at row %d: %s' % (ADDON_ID, index + 1, embed_host), xbmc.LOGINFO)
                    elif source.get('parent_resolve_only'):
                        progress.update(
                            percent,
                            '[COLOR FFE6ECF2]Host-próba:[/COLOR] [COLOR FFFF9E64]%d/%d[/COLOR]\n'
                            '[COLOR FF72D5C9]%s[/COLOR]  |  [COLOR FFD9B15F]%s[/COLOR]\n'
                            '[COLOR FFFF7777]Nem érkezett használható embed URL; következő host...[/COLOR]' % (
                                offset + 1, remaining, adapter_name, host
                            )
                        )
                        continue
            source_url, source_referer = _split_source_referer(
                source_url, source.get('adapter_id', '')
            )
            stream = ''
            subtitles = []
            if source_url and source.get('direct_stream') and source_url.startswith(('http://', 'https://')):
                stream = source_url
            elif source_url and (zidervisionurlresolver or resolveurl):
                # every resolver gets its chance: a stream one of them returns may still be refused (403)
                soft_stream = ''
                soft_subtitles = []
                for resolver_name in ('subtitles', 'zidervision', 'resolveurl'):
                    candidate = ''
                    candidate_subtitles = []
                    try:
                        if resolver_name == 'zidervision' and zidervisionurlresolver:
                            candidate = resolved_stream_url(run_limited(lambda: zidervisionurlresolver.resolve(source_url), progress))
                        elif resolver_name == 'subtitles' and resolveurl:
                            # a host that publishes subtitle tracks (Voe): the plain resolve() would drop them;
                            # (the same stream the plain resolve gives, plus the tracks when the host has any)
                            sub_stream, sub_tracks = run_limited(lambda: resolve_with_subtitles(source_url), progress)
                            if sub_stream:
                                candidate = sub_stream
                                candidate_subtitles = sub_tracks
                        elif resolver_name == 'resolveurl' and resolveurl:
                            media = resolveurl.HostedMediaFile(source_url)
                            try:    # ResolveURL's own link test dies on slow CDNs (17 s timeout) although the stream plays
                                # newer ResolveURL: returns (status, mimetype); older: a bool
                                media._HostedMediaFile__test_stream = lambda stream_url: (True, 'video/mp4')
                            except Exception:  # noqa: BLE001
                                pass
                            if media and media.valid_url():
                                try:
                                    candidate = resolved_stream_url(run_limited(media.resolve, progress))
                                except (TypeError, ValueError):     # the skipped link test had another shape: stock one
                                    media = resolveurl.HostedMediaFile(source_url)
                                    candidate = resolved_stream_url(run_limited(media.resolve, progress))
                    except Exception as exc:  # noqa: BLE001
                        xbmc.log('%s %s failed at row %d (%s / %s): %s' % (ADDON_ID, resolver_name, index + 1, adapter_name, host, exc), xbmc.LOGWARNING)
                        if is_network_failure(exc):
                            dead_hosts.add(row_domain)
                        candidate = ''
                    if not candidate:
                        continue
                    candidate_with_headers = candidate
                    if source_referer:
                        candidate_with_headers += '|Referer=' + source_referer
                    try:
                        usable = run_limited(lambda: stream_is_available(candidate_with_headers), progress, 12)
                    except Exception:  # noqa: BLE001 - timeout / cancel
                        usable = False
                    if usable is True:
                        stream = candidate_with_headers
                        subtitles = candidate_subtitles
                        break
                    if usable == 'refused' and not soft_stream:
                        soft_stream = candidate_with_headers  # a 403 to our probe is not proof
                        soft_subtitles = candidate_subtitles
                    xbmc.log('%s %s stream not usable at row %d (%s / %s); trying next resolver' % (ADDON_ID, resolver_name, index + 1, adapter_name, host), xbmc.LOGINFO)
                if not stream and soft_stream:
                    stream = soft_stream
                    subtitles = soft_subtitles
                    xbmc.log('%s row %d (%s / %s): every probe was refused, handing the stream to the player anyway' % (ADDON_ID, index + 1, adapter_name, host), xbmc.LOGINFO)
            elif source_url and source.get('allow_raw_source') and source_url.startswith(('http://', 'https://')):
                # FilmDepo's supplied addon also passes the player URL through unchanged
                # when ResolveURL is not installed; availability checking still guards it.
                stream = source_url
            if stream:
                if source_url and not source.get('direct_stream') and (zidervisionurlresolver or resolveurl) and not (
                        source.get('allow_raw_source') and stream == source_url):
                    available = True        # a resolver's stream was verified above
                else:
                    try:
                        available = run_limited(lambda: stream_is_available(stream), progress, 12) is True
                    except Exception:  # noqa: BLE001 - timeout / cancel: treat as unavailable
                        available = False
                if available:
                    xbmc.log('%s resolved row %d (%s / %s)' % (ADDON_ID, index + 1, adapter_name, host), xbmc.LOGINFO)
                    progress.update(100, '[COLOR FF55C7C2]Forrás használható - lejátszás indítása:[/COLOR] [COLOR FFD9B15F]%s[/COLOR]' % host)
                    stream = apply_hls_adaptive(stream, host)
                    item = xbmcgui.ListItem(label=title, path=stream.get('path') if isinstance(stream, dict) else stream)
                    source['resolved_url'] = (stream.get('path') if isinstance(stream, dict) else stream) or ''
                    if isinstance(stream, dict):
                        for key, value in stream['props'].items():
                            item.setProperty(key, value)
                        item.setMimeType('application/vnd.apple.mpegurl')
                        item.setContentLookup(False)
                    item.setProperty('IsPlayable', 'true')
                    art = queue.get('art')
                    if isinstance(art, dict) and art:
                        item.setArt(art)
                    video_info = queue.get('video_info')
                    if not isinstance(video_info, dict):
                        video_info = {'title': title, 'mediatype': 'movie'}
                    else:
                        video_info = dict(video_info)
                        video_info.setdefault('title', title)
                        video_info.setdefault('mediatype', 'movie')
                    set_video_info(item, video_info)
                    if subtitles:
                        item.setSubtitles(subtitles)
                        xbmc.log('%s %d subtitle track(s) passed to the player' % (ADDON_ID, len(subtitles)), xbmc.LOGINFO)
                    xbmcplugin.setResolvedUrl(HANDLE, True, item)
                    try:
                        ctx = queue.get('watch') or {}
                        if ctx.get('series') and ctx.get('title'):
                            from . import watch
                            watch.touch(ctx['series'], ctx['title'], played=True)
                    except Exception:  # noqa: BLE001
                        pass
                    playing_notice(host, adapter_name, source, subtitles)
                    return
                xbmc.log('%s resolved stream unavailable at row %d (%s / %s); continuing' % (ADDON_ID, index + 1, adapter_name, host), xbmc.LOGINFO)
                record_host_result(host, False)
            if source_url:
                xbmc.log('%s direct source unavailable at row %d (%s / %s); continuing' % (ADDON_ID, index + 1, adapter_name, host), xbmc.LOGINFO)
                record_host_result(host, False)
                if source.get('parent_resolve_only') and (source.get('direct_stream') or source.get('allow_raw_source') or zidervisionurlresolver or resolveurl):
                    continue
                if zidervisionurlresolver or resolveurl:
                    # the other add-on would run the very same resolver on the very same link
                    # (and wait for the same timeout again): move on instead
                    continue

            # Preserve row identity: delegate only to this row's own player route.
            fallback = source.get('play_url', '')
            if not fallback.startswith('plugin://'):
                continue
            addon_id = fallback[len('plugin://'):].split('/', 1)[0]
            if addon_id and not xbmc.getCondVisibility('System.HasAddon(%s)' % addon_id):
                xbmc.log('%s skipped row %d (%s / %s): required addon %s is not installed' % (ADDON_ID, index + 1, adapter_name, host, addon_id), xbmc.LOGWARNING)
                continue
            xbmc.log('%s handing off clicked/fallback row %d (%s / %s) to %s' % (ADDON_ID, index + 1, adapter_name, host, addon_id), xbmc.LOGINFO)
            progress.update(100, '[COLOR FF55C7C2]Host átadása a lejátszónak:[/COLOR] [COLOR FFD9B15F]%s[/COLOR]' % host)
            xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
            xbmc.executebuiltin('PlayMedia(%s)' % fallback)
            return
        if cancelled:
            xbmcgui.Dialog().notification('Mafab.hu', 'A hostpróbát megszakítottad.', xbmcgui.NOTIFICATION_INFO)
            xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        else:
            xbmcgui.Dialog().notification('Mafab.hu', 'Egyik hostot sem sikerült feloldani.', xbmcgui.NOTIFICATION_ERROR, 4500)
            xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
    finally:
        progress.close()
        run_pending_report()


RESOLVE_TIMEOUT = 25   # seconds a single host may block (embed fetch / resolver) before the next row is tried


def _stop_pool(pool):
    """Do not wait for stuck workers (Kodi's Python may be older than 3.9: no cancel_futures)."""
    try:
        pool.shutdown(wait=False, cancel_futures=True)
    except TypeError:
        pool.shutdown(wait=False)


class RowCancelled(Exception):
    pass


def run_limited(func, progress=None, timeout=RESOLVE_TIMEOUT):
    """Run a blocking call in a worker thread so Kodi's UI stays alive: the dialog's Cancel works
    and a host that hangs is dropped after `timeout` seconds instead of freezing Kodi."""
    box = {}

    def target():
        try:
            box['value'] = func()
        except BaseException as exc:  # noqa: BLE001 - re-raised in the caller
            box['error'] = exc
    worker = threading.Thread(target=target, daemon=True)
    worker.start()
    deadline = time.time() + timeout
    while worker.is_alive():
        if progress is not None and progress.iscanceled():
            raise RowCancelled()
        if time.time() > deadline:
            raise TimeoutError('no answer in %d s' % timeout)
        worker.join(0.2)
    if 'error' in box:
        raise box['error']
    return box.get('value')



def is_network_failure(exc):
    text = ('%s %s' % (type(exc).__name__, exc)).lower()
    return isinstance(exc, (TimeoutError, URLError, OSError)) or any(
        marker in text for marker in ('timed out', 'timeout', 'urlerror', 'connection', 'unreachable'))


def _split_source_referer(source_url, adapter_id):
    """Keep legacy DmdaMedia parent-page hints out of resolver URL matching."""
    if adapter_id != 'dmdamedia' or '$$' not in (source_url or ''):
        return source_url or '', ''
    target, referer = source_url.split('$$', 1)
    parsed = urlparse(referer)
    if parsed.scheme != 'https' or not parsed.hostname:
        return target, ''
    return target, referer


_IMAGE_EXT = ('.svg', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico', '.bmp')


def stream_is_available(url):
    """Lightweight availability check so a dead resolved link is skipped before playback."""
    target = url
    headers = {'User-Agent': 'Mozilla/5.0 (Kodi; plugin.video.mafab/0.2.0)', 'Range': 'bytes=0-0'}
    if '|' in url:
        target, raw_headers = url.split('|', 1)
        for key, values in parse_qs(raw_headers, keep_blank_values=True).items():
            if values:
                headers[key] = values[-1]
        headers['Range'] = 'bytes=0-0'
    if target.split('?', 1)[0].lower().endswith(_IMAGE_EXT):
        return False        # a logo/poster is not a video (e.g. a resolver that picked the wrong file)
    request = Request(target, headers=headers)
    try:
        with urlopen(request, timeout=5) as response:
            content_type = response.headers.get('Content-Type', '').lower()
            if content_type.startswith('image/'):
                return False
            if response.getcode() >= 400 or 'text/html' in content_type:
                return False
            response.read(1)
            return True
    except HTTPError as exc:
        # a refusal (401/403/404/410) is final; a slow CDN or a 5xx may still play in Kodi
        if exc.code in (401, 403):
            return 'refused'     # the probe was refused; Kodi's own request (other headers) may still work
        return exc.code not in (404, 410)
    except (URLError, TimeoutError, OSError, ValueError):
        return True     # no answer in time is not proof of a dead stream: let the player try
