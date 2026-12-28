# -*- coding: utf-8 -*-
"""Series source: sorozat365.hu (catalogue) with the stream tables of its backend srzt.hu.

Search  : /javascript/fastsearch.php?s=<q>          -> table cells with onclick="location.href='/f/<slug>'"
Series  : /f/<slug>                                  -> season links /e/<slug>-<N>-evad/...
Season  : /e/<slug>-<N>-evad/...                     -> episode links /r/<slug>-<N>-evad-<M>-resz/...
Episode : /r/...  -> link to https://srzt.hu/streams.php/<episode-slug> (table: provider | language | /embed.php/<b64>)
The embed.php path is base64("<episode-slug>-" + base64(<host URL>)), so the host URL is decoded locally.
Hosts that rely on browser fingerprinting / ad gates (sbot.cf, streambot) are skipped.
"""
from __future__ import absolute_import

import re
from base64 import b64decode
from html import unescape
from urllib.parse import quote, unquote, urljoin, urlparse

from resources.lib.lazy import BeautifulSoup

from .base import canonical_hostname
from ..net import SourceUnavailable, get

BASE = 'https://sorozat365.hu'
BACKEND = 'srzt.hu'
SITE_ID = 's3'
SITE_NAME = 'SOROZAT365'
SERIES_ADAPTER_ID = 'sorozat365_sorozat'
BASE_URL = BASE + '/'
SERIES_URL = re.compile(r'^https://sorozat365\.hu/f/([a-z0-9-]+)/?$')
SEASON_URL = re.compile(r'^https://sorozat365\.hu/e/([a-z0-9-]+)-(\d{1,3})-evad(?:/[^?#\s]*)?$')
EPISODE_URL = re.compile(r'^https://sorozat365\.hu/r/([a-z0-9-]+)-(\d{1,3})-evad-(\d{1,4})-resz(?:/[^?#\s]*)?$')
BLOCKED_HOSTS = ('sbot.cf', 'streambot.click', 'streamplay.pw')
MAX_ROWS = 24


def _clean(value):
    return ' '.join(unescape(str(value or '')).split())


def _absolute(href):
    return urljoin(BASE + '/', unescape(href or '').strip())


def _fetch(url, referer=BASE + '/'):
    return get(url, headers={'Referer': referer})[0]


def is_series_url(url):
    return bool(SERIES_URL.match(url or ''))


def is_season_url(url):
    return bool(SEASON_URL.match(url or ''))


def is_episode_url(url):
    return bool(EPISODE_URL.match(url or ''))


def search_series(query):
    body = _fetch('%s/javascript/fastsearch.php?s=%s' % (BASE, quote(query.strip()[:100])))
    out, seen = [], set()
    for match in re.finditer(r"location\.href\s*=\s*['\"]([^'\"]+)['\"][^>]*>\s*([^<]{2,160}?)\s*</td>", body, re.S):
        url = _absolute(match.group(1))
        if not SERIES_URL.match(url) or url in seen:
            continue
        seen.add(url)
        out.append({'title': _clean(match.group(2)), 'url': url, 'year': '', 'poster': '', 'plot': '', 'is_series': True})
    return out


def get_series_title_keys(url, title=''):
    from .film_sites import series_title_keys
    keys = set(series_title_keys(_clean(title)))
    match = SERIES_URL.match(url or '')
    if match:
        keys.update(series_title_keys(match.group(1).replace('-', ' ')))
    return keys


def get_seasons(series_url):
    match = SERIES_URL.match(series_url or '')
    if not match:
        raise SourceUnavailable('Érvénytelen SOROZAT365 sorozatlink')
    slug = match.group(1)
    pattern = re.compile(r'^https://sorozat365\.hu/e/%s-(\d{1,3})-evad(?:/[^?#\s]*)?$' % re.escape(slug))
    found = {}
    for link in BeautifulSoup(_fetch(series_url), 'html.parser').find_all('a', href=True):
        url = _absolute(link['href'])
        m = pattern.match(url)
        if m and int(m.group(1)) > 0:
            found.setdefault(int(m.group(1)), url)
    return [{'season': n, 'url': found[n], 'title': '%d. évad' % n} for n in sorted(found)]


def get_episodes(season_url):
    match = SEASON_URL.match(season_url or '')
    if not match:
        raise SourceUnavailable('Érvénytelen SOROZAT365 évadlink')
    slug, season = match.group(1), int(match.group(2))
    pattern = re.compile(r'^https://sorozat365\.hu/r/%s-%d-evad-(\d{1,4})-resz(?:/[^?#\s]*)?$' % (re.escape(slug), season))
    found = {}
    for link in BeautifulSoup(_fetch(season_url), 'html.parser').find_all('a', href=True):
        url = _absolute(link['href'])
        m = pattern.match(url)
        if m:
            found.setdefault(int(m.group(1)), url)
    return [{'season': season, 'episode': n, 'url': found[n], 'title': '%d. évad · %d. rész' % (season, n)}
            for n in sorted(found)]


def _decode_target(embed_url):
    """/embed.php/<b64("<slug>-<b64(url)>")> -> host URL ('' when it does not decode)."""
    try:
        raw = unquote(urlparse(embed_url).path.split('/embed.php/', 1)[1])
        outer = b64decode(raw + '=' * (-len(raw) % 4)).decode('utf-8')
        inner = outer.rsplit('-', 1)[1]
        target = b64decode(inner + '=' * (-len(inner) % 4)).decode('utf-8').strip()
    except (IndexError, ValueError, UnicodeError):
        return ''
    return target if target.startswith('https://') else ''


def get_episode_sources(episode_url):
    if not is_episode_url(episode_url):
        raise SourceUnavailable('Érvénytelen SOROZAT365 epizódlink')
    page = _fetch(episode_url)
    index = re.search(r"https?://(?:www\.)?srzt\.hu/streams\.php/[A-Za-z0-9._/-]+", unescape(page))
    if not index:
        raise SourceUnavailable('SOROZAT365: az epizódoldalon nincs forráslista-link')
    body = _fetch(index.group(0), referer=episode_url)
    out, seen = [], set()
    for row in BeautifulSoup(body, 'html.parser').find_all('tr'):
        link = row.find('a', href=True)
        cells = [_clean(td.get_text()) for td in row.find_all('td')]
        if link is None or len(cells) < 2:
            continue
        embed = urljoin(index.group(0), unescape(link['href']))
        if urlparse(embed).hostname not in (BACKEND, 'www.' + BACKEND) or '/embed.php/' not in embed:
            continue
        target = _decode_target(embed)
        host = (urlparse(target).hostname or '').lower()
        if not target or target in seen or any(host == bad or host.endswith('.' + bad) for bad in BLOCKED_HOSTS):
            continue
        seen.add(target)
        language = cells[1] if cells[1] and cells[1].upper() != 'MEGNÉZ' else 'HU'
        out.append({'host': canonical_hostname(target), 'storage': '', 'quality': '', 'language': language,
                    'source_url': target, 'play_url': '', 'adapter_name': SITE_NAME,
                    'adapter_id': SERIES_ADAPTER_ID})
        if len(out) >= MAX_ROWS:
            break
    return out
