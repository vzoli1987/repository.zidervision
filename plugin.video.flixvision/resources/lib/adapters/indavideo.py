# -*- coding: utf-8 -*-
"""Adapter that searches indavideo.hu uploads by film title (like STB.hu does for Videa).

Search : GET https://indavideo.hu/search?p_uni=<page>&action=search&search=<title>&view=detailed&sort_mode=magic
         -> div.item.TYPE_* cards: <input value="Title_With_Underscores">, <a href="/video/<slug>">, .duration
Play   : https://indavideo.hu/video/<slug>  (ResolveURL's Indavideo resolver reads the embed hash from the page)
The site search ANDs every word, so only the bare title is searched (extra words like "teljes film" find nothing).
Filtering is the same as OK.RU's: feature length (>= 60 min), every title word present, no trailer/episode/sequel.
"""
from __future__ import absolute_import

import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from urllib.parse import urlencode, urlparse

from resources.lib.lazy import BeautifulSoup

from .base import Adapter, memoize_matches, alt_title, with_alt
from .okru import _score, _words, _year_of, accept, _runtime_of
from .stb import quality_language
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from ..net import SourceUnavailable, get, get_json, UA

try:
    import xbmc
except ImportError:  # pragma: no cover - unit tests without Kodi
    xbmc = None

BASE = 'https://indavideo.hu'
ADAPTER_ID = 'indavideo'
SITE_NAME = 'INDAVIDEO'
PAGES = 2
MAX_ROWS = 6
VIDEO_URL = re.compile(r'^https://(?:film\.)?indavideo\.hu/video/[0-9A-Za-z_-]+$')    # film.: az Indafilm hivatalos feltöltései
EMBED_HASH = re.compile(r'embed\.indavideo\.hu/player/video/([0-9A-Za-z]+)')
API = 'https://amfphp.indavideo.hu/SYm0json.php/player.playerHandler.getVideoData/%s/'
EMBED_REFERER = 'https://embed.indavideo.hu/'
DEAD_CODES = (401, 403, 404, 410)
_ALIVE = {}


def _log(message):
    if xbmc is not None:
        xbmc.log('[plugin.video.flixvision] INDAVIDEO: %s' % message, xbmc.LOGINFO)


def _minutes(text):
    parts = [int(p) for p in re.findall(r'\d+', text or '')]
    if len(parts) == 3:
        return parts[0] * 60 + parts[1] + parts[2] / 60.0
    if len(parts) == 2:
        return parts[0] + parts[1] / 60.0
    return 0.0


def _page(query, number):
    body, _final = get('%s/search?%s' % (BASE, urlencode({'p_uni': number, 'action': 'search', 'search': query,
                                                           'view': 'detailed', 'sort_mode': 'magic'})),
                       headers={'Referer': BASE + '/'})
    out = []
    for item in BeautifulSoup(body, 'html.parser').find_all('div', class_=re.compile(r'\bitem\b')):
        if not any(c.startswith('TYPE_') for c in item.get('class', [])):
            continue
        field = item.find('input')
        link = item.find('a', href=True)
        duration = item.find('div', class_='duration')
        title = ' '.join(unescape(str(field.get('value') if field is not None else '')).replace('_', ' ').split())
        url = str(link['href']).strip() if link is not None else ''
        if not title or not VIDEO_URL.match(url):
            continue
        out.append({'id': url, 'title': title, 'minutes': _minutes(duration.get_text() if duration else ''), 'height': 0})
    return out


def _safe_page(args):
    try:
        return _page(*args)
    except SourceUnavailable as exc:
        _log('a keresés nem sikerült (%s): %s' % (args[0], exc))
        return []


@memoize_matches()
def matches(title, year, runtime=0):
    words = _words(title)
    if not words:
        return []
    with ThreadPoolExecutor(max_workers=PAGES) as pool:
        lists = list(pool.map(_safe_page, [(title, n) for n in range(1, PAGES + 1)]))
    seen, kept, total = set(), [], 0
    for items in lists:
        for item in items:
            total += 1
            if item['id'] in seen:
                continue
            seen.add(item['id'])
            if accept(item['title'], item['minutes'], words, year, runtime):
                kept.append(item)
    kept.sort(key=lambda it: -_score(it['title']))
    _log('keresés „%s”%s: %d találat, %d egyezik' % (title, ' (%s)' % year if year else '', total, len(kept)))
    return kept[:MAX_ROWS]


def _probe(url):
    """A fájl első bájtja ugyanazokkal a fejlécekkel, mint a lejátszó: HTTP-kód (0 = nincs válasz)."""
    request = Request(url, headers={'User-Agent': UA, 'Range': 'bytes=0-0', 'Referer': EMBED_REFERER})
    try:
        with urlopen(request, timeout=6) as response:
            return response.getcode()
    except HTTPError as exc:
        return exc.code
    except Exception:  # noqa: BLE001 - nincs válasz: nem bizonyíték
        return 0


def _alive(page_url):
    """False, ha az adott feltöltés összes videófájlja 401/403/404/410-et ad (halott/tiltott fájl); különben True."""
    cached = _ALIVE.get(page_url)
    if cached is not None:
        return cached
    verdict = True
    try:
        body, _final = get(page_url, headers={'Referer': BASE + '/'})
        found = EMBED_HASH.search(body)
        if found:
            data, _f = get_json(API % found.group(1), headers={'Referer': EMBED_REFERER})
            info = (data or {}).get('data') or {}
            tokens = info.get('filesh') or {}
            codes = []
            for file_url in info.get('video_files') or []:
                height = re.search(r'\.(\d+)\.mp4', file_url)
                token = tokens.get(height.group(1)) if height else ''
                codes.append(_probe(file_url + ('&token=' + token if token else '')))
            if codes and all(code in DEAD_CODES for code in codes):
                verdict = False
            _log('ellenőrzés %s → %s (%s)' % (page_url, 'halott' if not verdict else 'rendben',
                                               ','.join(str(c) for c in codes) or 'nincs fájl'))
    except Exception as exc:  # noqa: BLE001 - ellenőrzés nélkül is marad a sor
        _log('ellenőrzés nem sikerült (%s): %s' % (page_url, exc))
    _ALIVE[page_url] = verdict
    return verdict


class IndavideoAdapter(Adapter):
    adapter_id = ADAPTER_ID
    name = SITE_NAME

    def search(self, query):
        return self.search_with_meta(query, {})

    def search_with_meta(self, query, metadata):
        year = _year_of((metadata or {}).get('year'))
        alt = alt_title(query, metadata)
        runtime = _runtime_of(metadata)
        if not with_alt(matches, query, alt, year, runtime):
            return []
        return [{'title': ' '.join(query.split()), 'year': str(year or ''), 'url': BASE + '/search',
                 'poster': '', 'plot': '', 'adapter_id': self.adapter_id, 'adapter_name': self.name,
                 'query': query, 'want_alt': alt, 'want_year': year, 'want_runtime': runtime}]

    def sources(self, movie):
        query = movie.get('query') or movie.get('title') or ''
        rows = []
        items = with_alt(matches, query, movie.get('want_alt') or '', int(movie.get('want_year') or 0), int(movie.get('want_runtime') or 0))
        if items:       # a halott (403) fájlú feltöltések kiszűrése lejátszás előtt
            with ThreadPoolExecutor(max_workers=min(6, len(items))) as pool:
                alive = list(pool.map(lambda it: _alive(it['id']), items))
            items = [it for it, ok in zip(items, alive) if ok]
        for item in items:
            quality, language = quality_language(item['title'])
            rows.append({'found_title': item['title'],
                         'host': 'indavideo.hu', 'storage': '', 'quality': quality, 'language': language,
                         'source_url': item['id'], 'play_url': '', 'adapter_name': self.name,
                         'adapter_id': self.adapter_id})
        return rows


adapter = IndavideoAdapter()
