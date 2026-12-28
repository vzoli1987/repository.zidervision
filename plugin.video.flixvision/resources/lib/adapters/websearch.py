# -*- coding: utf-8 -*-
"""Web search adapter (DuckDuckGo HTML, API-kulcs nélkül) azokra a hostokra, amelyeknek nincs saját kereső-adapterünk.

Search : GET https://html.duckduckgo.com/html/?q="<cím>" teljes film magyarul (site:dailymotion.com OR site:rumble.com OR site:youtube.com)
         -> .result a.result__a (href: //duckduckgo.com/l/?uddg=<kódolt cél-URL>), .result__snippet
Play   : a találat közvetlen videó-URL-je (ResolveURL / ZiderVision feloldó); csak ismert hostok és videóoldal-minták.
Ha a keresőszolgáltatás ellenőrző oldalt ad vissza (anomaly/captcha), az adapter csendben üres listát ad: nem kerüljük meg.
A találatot a cím minden szava, „teljes film / magyarul / szinkron” jelzés és a trailer/részlet-szűrő is minősíti.
"""
from __future__ import absolute_import

import re
from html import unescape
from urllib.parse import parse_qs, quote_plus, urlparse

from resources.lib.lazy import BeautifulSoup

from .base import Adapter, memoize_matches, alt_title, with_alt
from .okru import EPISODE, JUNK, YEAR, _ascii, _score, _words, _year_of
from .stb import quality_language
from ..net import SourceUnavailable, get

try:
    import xbmc
except ImportError:  # pragma: no cover - unit tests without Kodi
    xbmc = None

ADAPTER_ID = 'websearch'
SITE_NAME = 'WEB'
ENDPOINT = 'https://html.duckduckgo.com/html/'
MAX_ROWS = 5
# host -> (megjelenített host, érvényes videóoldal-minta)
HOSTS = (
    ('dailymotion.com', 'dailymotion.com', re.compile(r'^https://(?:www\.)?dailymotion\.com/video/[A-Za-z0-9]+')),
    ('rumble.com', 'rumble.com', re.compile(r'^https://rumble\.com/v[A-Za-z0-9]+[^/?#]*\.html')),
    ('youtube.com', 'youtube.com', re.compile(r'^https://(?:www\.)?youtube\.com/watch\?v=[A-Za-z0-9_-]{11}')),
)
MARKER = re.compile(r'teljes\s+film|teljes\s+mese|magyarul|magyar\s+szinkron|szinkronos|\bhun\b|\bfull\s+movie\b', re.I)


def _log(message):
    if xbmc is not None:
        xbmc.log('[plugin.video.flixvision] WEB: %s' % message, xbmc.LOGINFO)


def _query(title, year):
    sites = ' OR '.join('site:%s' % h[0] for h in HOSTS)
    return '"%s"%s teljes film magyarul (%s)' % (' '.join(title.split()), (' %s' % year) if year else '', sites)


def _target(href):
    href = unescape(str(href or ''))
    if href.startswith('//'):
        href = 'https:' + href
    parsed = urlparse(href)
    if parsed.netloc.endswith('duckduckgo.com') and parsed.path.startswith('/l/'):
        href = (parse_qs(parsed.query).get('uddg') or [''])[0]
    return href


def parse_results(body):
    out, seen = [], set()
    for node in BeautifulSoup(body or '', 'html.parser').select('.result'):
        link = node.select_one('a.result__a')
        if link is None:
            continue
        url = _target(link.get('href'))
        snippet = node.select_one('.result__snippet')
        title = ' '.join(unescape(link.get_text() or '').split())
        for _domain, host, pattern in HOSTS:
            if pattern.match(url) and url not in seen:
                seen.add(url)
                out.append({'url': url, 'host': host, 'title': title,
                            'snippet': ' '.join((snippet.get_text() if snippet else '').split())})
    return out


def accept(item, words, year):
    text = _ascii(item['title'])
    if not set(words) <= set(_words(item['title'])) or EPISODE.search(text) or JUNK.search(text):
        return False
    if not MARKER.search(item['title'] + ' ' + item['snippet']):
        return False
    years = {int(y) for y in YEAR.findall(item['title'])}
    if year and years and not any(abs(y - year) <= 1 for y in years):
        return False
    if year and not years:      # a címben nincs évszám: a leírásban kell lennie, különben nem tudható, melyik film
        snippet_years = {int(y) for y in YEAR.findall(item['snippet'])}
        if not any(abs(y - year) <= 1 for y in snippet_years):
            return False
    extra = [t for t in set(_words(item['title'])) - set(words) if t.isdigit() and len(t) <= 2 and t != '1']
    return not extra


@memoize_matches()
def matches(title, year):
    words = _words(title)
    if not words:
        return []
    try:
        body, _final = get('%s?q=%s' % (ENDPOINT, quote_plus(_query(title, year))), headers={'Referer': 'https://duckduckgo.com/'})
    except SourceUnavailable as exc:
        _log('a keresés nem sikerült (%s): %s' % (title, exc))
        return []
    items = parse_results(body)
    if not items and re.search(r'anomaly|captcha|robot', body or '', re.I):
        _log('a keresőszolgáltatás ellenőrző oldalt adott; nem kerüljük meg')
        return []
    kept = [item for item in items if accept(item, words, year)]
    kept.sort(key=lambda it: -_score(it['title']))
    _log('keresés „%s”%s: %d találat, %d egyezik' % (title, ' (%s)' % year if year else '', len(items), len(kept)))
    return kept[:MAX_ROWS]


class WebSearchAdapter(Adapter):
    adapter_id = ADAPTER_ID
    name = SITE_NAME

    def search(self, query):
        return self.search_with_meta(query, {})

    def search_with_meta(self, query, metadata):
        year = _year_of((metadata or {}).get('year'))
        alt = alt_title(query, metadata)
        if not with_alt(matches, query, alt, year):
            return []
        return [{'title': ' '.join(query.split()), 'year': str(year or ''), 'url': 'https://duckduckgo.com/?q=' + quote_plus(query),
                 'poster': '', 'plot': '', 'adapter_id': self.adapter_id, 'adapter_name': self.name,
                 'query': query, 'want_alt': alt, 'want_year': year}]

    def sources(self, movie):
        query = movie.get('query') or movie.get('title') or ''
        rows = []
        for item in with_alt(matches, query, movie.get('want_alt') or '', int(movie.get('want_year') or 0)):
            quality, language = quality_language(item['title'])
            rows.append({'found_title': item['title'],
                         'host': item['host'], 'storage': '', 'quality': quality, 'language': language or 'HU',
                         'source_url': item['url'], 'play_url': '', 'adapter_name': self.name, 'adapter_id': self.adapter_id})
        return rows


adapter = WebSearchAdapter()
