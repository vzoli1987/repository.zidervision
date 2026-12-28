# -*- coding: utf-8 -*-
"""Adapter for jobbmintatv.pro (movies and series; the site is ISO-8859-2 encoded).

Search : /ajax.php?keres2=<q in ISO-8859-2>   -> <a href="//jobbmintatv.pro/online/<slug>/"> cards (movies + series)
Movie  : /online/<slug>/                       -> <iframe src=host player>
Series : /online/<slug>/  -> seasons  /online/<slug>/<N>_evad/  -> episodes  /online/<slug>/<N>_evad/<M>_resz/ (iframe)
"""
from __future__ import absolute_import

import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from urllib.parse import quote, urljoin, urlparse

from resources.lib.lazy import BeautifulSoup

from .base import Adapter, canonical_hostname
from ..net import SourceUnavailable, get

BASE = 'https://jobbmintatv.pro'
ENC = 'iso-8859-2'
MAX_RESULTS = 8
PAGE_URL = re.compile(r'^https://jobbmintatv\.pro/online/[^/?#\s]+/$')
SEASON_URL = re.compile(r'^https://jobbmintatv\.pro/online/[^/?#\s]+/\d{1,3}_evad/$')
EPISODE_URL = re.compile(r'^https://jobbmintatv\.pro/online/[^/?#\s]+/\d{1,3}_evad/\d{1,4}_resz/$')
SAFE = ":,/_-.()'!~"

SITE_ID = 'jm'
SITE_NAME = 'JOBBMINTATV'
SERIES_ADAPTER_ID = 'jobbmintatv_sorozat'
BASE_URL = BASE + '/'


def _clean(value):
    return ' '.join(unescape(str(value or '')).split())


def _fetch(url, referer=BASE + '/'):
    return get(url, headers={'Referer': referer}, encoding=ENC)[0]


def _absolute(href):
    href = unescape(href or '').strip()
    if href.startswith('//'):
        href = 'https:' + href
    elif href.startswith('/'):
        href = BASE + href
    return quote(href, safe=SAFE + ':').replace('%25', '%') if href.startswith('https://') else ''


def _cards(query):
    body = _fetch('%s/ajax.php?keres2=%s' % (BASE, quote(query[:100], encoding=ENC, errors='replace')))
    out, seen = [], set()
    for link in BeautifulSoup(body, 'html.parser').find_all('a', href=True):
        url = _absolute(link['href'])
        if not PAGE_URL.match(url) or '/online/' not in url or url in seen:
            continue
        img = link.find('img')
        bold = link.find('b')
        title = _clean(img.get('alt') if img is not None and img.get('alt') else (bold.get_text() if bold else ''))
        if not title:
            continue
        span = link.find('span')
        year = re.search(r'\]\s*((?:19|20)\d{2})', span.get_text()) if span else None
        poster = _absolute(img.get('src')) if img is not None and img.get('src') else ''
        seen.add(url)
        out.append({'title': title, 'year': year.group(1) if year else '', 'url': url,
                    'poster': poster, 'plot': ''})
        if len(out) >= MAX_RESULTS:
            break
    return out


def _is_series(url):
    try:
        return 'evads' in _fetch(url)
    except SourceUnavailable:
        return False


def _split(query, want_series):
    cards = _cards(query)
    if not cards:
        return []
    with ThreadPoolExecutor(max_workers=4) as pool:
        flags = list(pool.map(lambda card: _is_series(card['url']), cards))
    return [card for card, flag in zip(cards, flags) if flag == want_series]


def _iframes(body, page_url):
    out, seen = [], set()
    for frame in BeautifulSoup(body, 'html.parser').find_all('iframe'):
        src = unescape(frame.get('src') or frame.get('data-src') or '').strip()
        if src.startswith('//'):
            src = 'https:' + src
        host = (urlparse(src).hostname or '').lower()
        if not src.startswith('https://') or not host or host.endswith('jobbmintatv.pro') or src in seen:
            continue
        seen.add(src)
        out.append(src)
    return out


def _rows(embeds, adapter_id=None):
    rows = []
    for embed in embeds:
        row = {'host': canonical_hostname(embed), 'quality': '', 'language': 'HU', 'source_url': embed,
               'play_url': '', 'adapter_name': SITE_NAME}
        if adapter_id:
            row.update({'storage': '', 'adapter_id': adapter_id})
        rows.append(row)
    return rows


class JobbMintATvAdapter(Adapter):
    adapter_id = 'jobbmintatv'
    name = SITE_NAME

    def search(self, query):
        out = _split(query, False)
        for card in out:
            card.update({'adapter_id': self.adapter_id, 'adapter_name': self.name})
        return out

    def sources(self, movie):
        url = movie.get('url') or ''
        if not PAGE_URL.match(url):
            return []
        return _rows(_iframes(_fetch(url), url))


adapter = JobbMintATvAdapter()


# ---------------------------------------------------------------- series
def is_series_url(url):
    return bool(PAGE_URL.match(url or ''))


def is_season_url(url):
    return bool(SEASON_URL.match(url or ''))


def is_episode_url(url):
    return bool(EPISODE_URL.match(url or ''))


def search_series(query):
    out = _split(query, True)
    for card in out:
        card['is_series'] = True
    return out


def get_series_title_keys(url, title=''):
    from .film_sites import series_title_keys
    keys = set(series_title_keys(_clean(title)))
    slug = (url or '').rstrip('/').rsplit('/', 1)[-1].replace('_', ' ')
    keys.update(series_title_keys(slug))
    return keys


def get_seasons(series_url):
    if not is_series_url(series_url):
        raise SourceUnavailable('Érvénytelen JOBBMINTATV sorozatlink')
    pattern = re.compile(r'^' + re.escape(series_url) + r'(\d{1,3})_evad/$')
    numbers = set()
    for link in BeautifulSoup(_fetch(series_url), 'html.parser').find_all('a', href=True):
        match = pattern.match(_absolute(link['href']))
        if match and int(match.group(1)) > 0:
            numbers.add(int(match.group(1)))
    return [{'season': n, 'url': '%s%d_evad/' % (series_url, n), 'title': '%d. évad' % n} for n in sorted(numbers)]


def get_episodes(season_url):
    if not is_season_url(season_url):
        raise SourceUnavailable('Érvénytelen JOBBMINTATV évadlink')
    season = int(re.search(r'/(\d+)_evad/$', season_url).group(1))
    pattern = re.compile(r'^' + re.escape(season_url) + r'(\d{1,4})_resz/$')
    numbers = set()
    for link in BeautifulSoup(_fetch(season_url), 'html.parser').find_all('a', href=True):
        match = pattern.match(_absolute(link['href']))
        if match:
            numbers.add(int(match.group(1)))
    return [{'season': season, 'episode': n, 'url': '%s%d_resz/' % (season_url, n),
             'title': '%d. évad · %d. rész' % (season, n)} for n in sorted(numbers)]


def get_episode_sources(episode_url):
    if not is_episode_url(episode_url):
        raise SourceUnavailable('Érvénytelen JOBBMINTATV epizódlink')
    return _rows(_iframes(_fetch(episode_url), episode_url), SERIES_ADAPTER_ID)
