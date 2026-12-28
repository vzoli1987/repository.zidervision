# -*- coding: utf-8 -*-
"""Adapter for mozipont.com (same routes as the user's plugin.video.mozipont.catalog)."""
from __future__ import absolute_import

import json
import re
from html import unescape
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

from resources.lib.lazy import BeautifulSoup

from .base import Adapter, detect_quality
from ..net import SourceUnavailable, get, get_json

BASE = 'https://mozipont.com'
PLUGIN = 'plugin://plugin.video.mozipont.catalog/'
CARD_PATH = re.compile(r'^/film/(\d+)/?$')          # series are listed by the add-on, not matched by title here
UNAVAILABLE = 'Ez a tartalom egyelőre még nem jött ki, vagy nincs hozzá megbízható forrás.'


class MoziPontAdapter(Adapter):
    adapter_id = 'mozipont'
    name = 'MOZIPONT'

    def search(self, query):
        body, final = get('%s/kereses?%s' % (BASE, urlencode({'q': query[:120]})), headers={'Referer': BASE + '/'})
        soup = BeautifulSoup(body, 'html.parser')
        out, seen = [], set()
        for card in soup.find_all('a', class_='media-card', href=True):
            match = CARD_PATH.match(urlparse(card['href']).path)
            title_el = card.find('strong')
            if not match or title_el is None or match.group(1) in seen:
                continue
            seen.add(match.group(1))
            small = card.find('small')
            found = re.search(r'\b(?:19|20)\d{2}\b', small.get_text()) if small is not None else None
            img = card.find('img')
            src = (img.get('src') or img.get('data-src') or '') if img is not None else ''
            out.append({
                'title': ' '.join(title_el.get_text(' ', strip=True).split()),
                'year': found.group(0) if found else '',
                'url': '%s/nezes/%s' % (BASE, match.group(1)),      # the player page
                'poster': urljoin(BASE + '/', src) if src else '',
                'plot': '', 'adapter_id': self.adapter_id, 'adapter_name': self.name,
                'quality': detect_quality(card),
            })
        return out

    def sources(self, movie):
        url = movie['url']
        if not url.startswith(BASE + '/nezes/'):
            return []
        body, final = get(url, headers={'Referer': BASE + '/'})
        if UNAVAILABLE in body:
            return []
        iframe = re.search(r'<iframe\b([^>]*)>', body, re.I | re.S)
        if not iframe:
            return []
        attrs = iframe.group(1)
        embed = ''
        token = ''
        found = re.search(r'\bdata-t\s*=\s*["\']([\w.-]+)["\']', attrs, re.I)
        if found:
            token = found.group(1)
        else:                                              # the page's own player URL carries the token as ?t=
            found = re.search(r'\bsrc\s*=\s*["\']([^"\']+)["\']', attrs, re.I)
            if found:
                token = (parse_qs(urlparse(unescape(found.group(1))).query).get('t') or [''])[0]
        if token and re.match(r'^[\w.-]+$', token):
            try:                                           # same public endpoint the site's own player calls
                data, _final = get_json('%s/api/src?%s' % (BASE, urlencode({'t': token})), headers={'Referer': url})
                embed = str((data or {}).get('u') or '').strip() if isinstance(data, dict) else ''
            except Exception:  # noqa: BLE001 - fall back to the raw attributes below
                embed = ''
        if not embed.startswith('https://'):
            embed = ''
            for name in ('data-src', 'src'):
                found = re.search(r'\b' + name + r'\s*=\s*["\']([^"\']+)["\']', attrs, re.I)
                if found and unescape(found.group(1)).strip():
                    embed = urljoin(BASE + '/', unescape(found.group(1)).strip())
                    break
        if not embed.startswith(('http://', 'https://')):
            return []
        host = (urlparse(embed).hostname or '').lower()
        host = host[4:] if host.startswith('www.') else host
        content_id = url.rstrip('/').rsplit('/', 1)[-1]
        quality = detect_quality(BeautifulSoup(body, 'html.parser')) or movie.get('quality', '')
        return [{
            'host': host or 'mozipont', 'quality': quality, 'language': 'HU', 'source_url': embed,
            'play_url': PLUGIN + '?' + urlencode({'action': 'play_movie', 'id': content_id, 'title': movie.get('title', '')}),
            'adapter_name': self.name,
        }]


# ---------------------------------------------------------------- series
SITE_ID = 'mp'
SITE_NAME = 'MOZIPONT'
SERIES_ADAPTER_ID = 'mozipont_sorozat'
BASE_URL = BASE + '/'
SERIES_PATH = re.compile(r'^/sorozat/(\d+)/?$')
SEASON_PATH = re.compile(r'^/sorozat/(\d+)/reszek/(\d+)/?$')
EPISODE_PATH = re.compile(r'^/nezes/(\d+)/(\d+)x(\d+)/?$')


def _is_mozipont(url):
    parsed = urlparse(url or '')
    return parsed.scheme == 'https' and (parsed.hostname or '').lower() in ('mozipont.com', 'www.mozipont.com')


def is_series_url(url):
    return _is_mozipont(url) and bool(SERIES_PATH.match(urlparse(url).path))


def is_season_url(url):
    return _is_mozipont(url) and bool(SEASON_PATH.match(urlparse(url).path))


def _headers(referer=None):
    return {'Referer': referer or BASE_URL, 'Accept-Language': 'hu-HU,hu;q=0.9,en;q=0.7'}


def search_series(query):
    """Series hits of the site's own JSON suggest endpoint."""
    data, _final = get_json('%s/api/suggest?%s' % (BASE, urlencode({'q': query[:120]})), headers=_headers())
    out, seen = [], set()
    for item in (data.get('items') if isinstance(data, dict) else None) or []:
        if not isinstance(item, dict) or item.get('type') != 'series':
            continue
        path = str(item.get('url') or '')
        if not SERIES_PATH.match(path) or path in seen:
            continue
        seen.add(path)
        poster = str(item.get('poster') or '')
        out.append({
            'title': ' '.join(unescape(str(item.get('title') or '')).split()),
            'url': BASE + path.rstrip('/'),
            'year': str(item.get('year') or ''),
            'poster': poster if poster.startswith('https://') else '',
            'plot': '', 'is_series': True,
        })
    return [entry for entry in out if entry['title']]


def get_series_title_keys(url, title=''):
    from .film_sites import series_title_keys
    aliases = [title]
    if is_series_url(url):
        body, _final = get(url, headers=_headers())
        soup = BeautifulSoup(body, 'html.parser')
        og = soup.find('meta', attrs={'property': 'og:title'})
        if og is not None and og.get('content'):
            aliases.append(re.sub(r'\s*\|\s*MoziPont\s*$', '', og['content']))
    keys = set()
    for alias in aliases:
        alias = re.sub(r'\s*\(\s*(?:19|20)\d{2}\s*\)\s*$', '', ' '.join(unescape(alias or '').split()))
        keys.update(series_title_keys(alias))
    return keys


def get_seasons(series_url):
    if not is_series_url(series_url):
        raise SourceUnavailable('Érvénytelen MOZIPONT sorozatlap')
    body, final = get(series_url, headers=_headers())
    soup = BeautifulSoup(body, 'html.parser')
    seasons = {}
    for anchor in soup.find_all('a', href=True):
        url = urljoin(final, unescape(anchor['href']))
        match = SEASON_PATH.match(urlparse(url).path) if _is_mozipont(url) else None
        if match:
            seasons.setdefault(int(match.group(2)), url.split('#')[0].split('?')[0])
    return [{'season': number, 'url': url, 'title': '%d. évad' % number} for number, url in sorted(seasons.items())]


def get_episodes(season_url):
    match = SEASON_PATH.match(urlparse(season_url or '').path) if is_season_url(season_url) else None
    if not match:
        raise SourceUnavailable('Érvénytelen MOZIPONT évadoldal')
    body, final = get(season_url, headers=_headers())
    soup = BeautifulSoup(body, 'html.parser')
    episodes = {}
    for anchor in soup.find_all('a', href=True):
        url = urljoin(final, unescape(anchor['href']))
        found = EPISODE_PATH.match(urlparse(url).path) if _is_mozipont(url) else None
        if found and found.group(1) == match.group(1):
            episodes.setdefault((int(found.group(2)), int(found.group(3))), url.split('?')[0])
    return [{'season': s, 'episode': e, 'url': url, 'title': '%d. évad · %d. rész' % (s, e)}
            for (s, e), url in sorted(episodes.items())]


def get_episode_sources(episode_url):
    if not _is_mozipont(episode_url) or not EPISODE_PATH.match(urlparse(episode_url).path):
        raise SourceUnavailable('Érvénytelen MOZIPONT epizódlink')
    body, final = get(episode_url, headers=_headers())
    iframe = BeautifulSoup(body, 'html.parser').find('iframe', attrs={'data-t': True})
    if iframe is None:
        raise SourceUnavailable('a MOZIPONT epizódoldala nem tartalmazott lejátszót')
    token = str(iframe.get('data-t') or '').strip()
    if not re.match(r'^[\w.-]+$', token):
        raise SourceUnavailable('a MOZIPONT lejátszótoken formátuma ismeretlen')
    data, _final = get_json('%s/api/src?%s' % (BASE, urlencode({'t': token})), headers=_headers(final))
    embed = str((data or {}).get('u') or '').strip() if isinstance(data, dict) else ''
    if not embed.startswith('https://'):
        raise SourceUnavailable('a MOZIPONT nem adott vissza lejátszó-URL-t')
    host = (urlparse(embed).hostname or '').lower()
    host = host[4:] if host.startswith('www.') else host
    return [{
        'host': host or 'mozipont', 'storage': '', 'quality': '', 'language': 'HU',
        'source_url': embed, 'play_url': '', 'adapter_name': SITE_NAME, 'adapter_id': SERIES_ADAPTER_ID,
    }]


adapter = MoziPontAdapter()
