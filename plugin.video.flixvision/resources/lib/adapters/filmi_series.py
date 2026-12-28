# -*- coding: utf-8 -*-
"""Series source: filmi.hu.

Search  : /?search=<q>  -> div.card.tip kártyák; a „SOROZAT” jelölésűek sorozatok, a link az 1. rész oldalára mutat
Series  : /video/<id>   -> az oldal az ÖSSZES évad összes részét listázza: <a href="/video/<id>" title="<cím> N.évad M.rész ...">
Season  : (nincs külön oldal) a sorozatoldal részlistájából szűrjük: https://filmi.hu/video/<id>?evad=<N>
Episode : /video/<id>   -> <iframe data-src="..."> beágyazások (videa.hu/player?v=..., egyéb ResolveURL-hostok); a hirdetések kimaradnak
"""
from __future__ import absolute_import

import re
from html import unescape
from urllib.parse import quote_plus, urljoin

from resources.lib.lazy import BeautifulSoup

from .filmi_hu import BASE as _BASE, SITE_NAME, parse_cards, parse_embeds
from .okru import _words
from ..net import SourceUnavailable, get

BASE = _BASE
SITE_ID = 'fh'
SERIES_ADAPTER_ID = 'filmi_hu_sorozat'
BASE_URL = BASE + '/'
SERIES_URL = re.compile(r'^https://filmi\.hu/video/(\d+)/?$')
SEASON_URL = re.compile(r'^https://filmi\.hu/video/(\d+)\?evad=(\d{1,3})$')
EPISODE_URL = SERIES_URL
EPISODE_TITLE = re.compile(r'(\d{1,3})\s*\.\s*évad\s*(\d{1,4})\s*\.\s*rész', re.I)
MAX_ROWS = 24


def _fetch(url, referer=BASE + '/'):
    return get(url, headers={'Referer': referer})[0]


def is_series_url(url):
    return bool(SERIES_URL.match(url or ''))


def is_season_url(url):
    return bool(SEASON_URL.match(url or ''))


def is_episode_url(url):
    return bool(EPISODE_URL.match(url or ''))


def search_series(query):
    words = _words(query)
    if not words:
        return []
    body = _fetch('%s/?search=%s' % (BASE, quote_plus(' '.join(query.split())[:100])))
    out, seen = [], set()
    for card in parse_cards(body):
        if not card['series'] or card['url'] in seen or not set(words) <= set(_words(card['title'])):
            continue
        seen.add(card['url'])
        out.append({'title': card['title'], 'url': card['url'], 'year': str(card['year'] or ''),
                    'poster': card['poster'], 'plot': '', 'is_series': True})
    return out


def get_series_title_keys(url, title=''):
    from .film_sites import series_title_keys
    return set(series_title_keys(' '.join(unescape(str(title or '')).split())))


def _episode_links(series_url):
    """{(season, episode): url} a sorozatoldal részlistájából."""
    match = SERIES_URL.match(series_url or '')
    if not match:
        raise SourceUnavailable('Érvénytelen FILMI.HU sorozatlink')
    found = {}
    for link in BeautifulSoup(_fetch(series_url), 'html.parser').find_all('a', href=True):
        m = EPISODE_TITLE.search(unescape(str(link.get('title') or '')))
        url = urljoin(BASE + '/', str(link['href']).strip())
        if m and SERIES_URL.match(url):
            found.setdefault((int(m.group(1)), int(m.group(2))), url)
    return found


def get_seasons(series_url):
    match = SERIES_URL.match(series_url or '')
    if not match:
        raise SourceUnavailable('Érvénytelen FILMI.HU sorozatlink')
    seasons = sorted({s for s, _e in _episode_links(series_url)})
    return [{'season': n, 'url': '%s/video/%s?evad=%d' % (BASE, match.group(1), n), 'title': '%d. évad' % n}
            for n in seasons if n > 0]


def get_episodes(season_url):
    match = SEASON_URL.match(season_url or '')
    if not match:
        raise SourceUnavailable('Érvénytelen FILMI.HU évadlink')
    season = int(match.group(2))
    links = _episode_links('%s/video/%s' % (BASE, match.group(1)))
    return [{'season': season, 'episode': e, 'url': links[(s, e)], 'title': '%d. évad · %d. rész' % (season, e)}
            for (s, e) in sorted(links) if s == season]


def get_episode_sources(episode_url):
    if not is_episode_url(episode_url):
        raise SourceUnavailable('Érvénytelen FILMI.HU epizódlink')
    from .base import canonical_hostname
    out = []
    for embed in parse_embeds(_fetch(episode_url)):
        out.append({'host': canonical_hostname(embed), 'storage': '', 'quality': '', 'language': '',
                    'source_url': embed, 'play_url': '', 'adapter_name': SITE_NAME,
                    'adapter_id': SERIES_ADAPTER_ID})
        if len(out) >= MAX_ROWS:
            break
    return out
