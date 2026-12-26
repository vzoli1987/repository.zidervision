# -*- coding: utf-8 -*-
"""Adapter for refilmek.hu (movies).

The site is a Next.js app; its own JSON endpoint /api/films/search?q=<title> returns every hit together
with the player URLs of its parts (`film_parts[].iframeSrc`), so one request serves both the search and
the source list.  Series (isMovie == 0) are left to the series adapters.
"""
from __future__ import absolute_import

from html import unescape
from urllib.parse import parse_qs, quote, urlencode, urlparse

from .base import Adapter, canonical_hostname
from ..net import SourceUnavailable, get_json

BASE = 'https://refilmek.hu'
API = BASE + '/api/films/search'
HEADERS = {
    'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/124.0 Safari/537.36'),
    'Accept': 'application/json, text/plain, */*',
    'Accept-Language': 'hu-HU,hu;q=0.9,en;q=0.7',
    'Referer': BASE + '/',
}


def _diagnose(url, exc):
    """Log why the site refused us (status, server/Cloudflare headers, start of the body); nothing is retried."""
    try:
        import xbmc
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen
        try:
            urlopen(Request(url, headers=HEADERS), timeout=10)
        except HTTPError as err:
            keep = ('server', 'cf-mitigated', 'cf-ray', 'content-type', 'www-authenticate')
            head = ', '.join('%s=%s' % (k, v) for k, v in err.headers.items() if k.lower() in keep)
            body = err.read(300).decode('utf-8', 'replace').replace('\n', ' ')
            xbmc.log('plugin.video.flixvision REFILMEK diag: HTTP %s | %s | %s' % (err.code, head, body), xbmc.LOGWARNING)
    except Exception:  # noqa: BLE001 - diagnostics must never break the search
        pass


def _json(url):
    try:
        return get_json(url, headers=HEADERS)
    except Exception as exc:  # noqa: BLE001
        if '403' in str(exc):
            _diagnose(url, exc)
        raise


def _query(text):
    data, _final = _json('%s?%s' % (API, urlencode({'page': 1, 'perPage': 36, 'q': text[:120]})))
    results = data.get('results') if isinstance(data, dict) else None
    return [item for item in (results or []) if isinstance(item, dict)]


def _clean(value):
    return ' '.join(unescape(str(value or '')).split())


class ReFilmekAdapter(Adapter):
    adapter_id = 'refilmek'
    name = 'REFILMEK'

    def search(self, query):
        out = []
        for item in _query(query):
            title = _clean(item.get('title'))
            film_id = str(item.get('_id') or '')
            if not title or not film_id or not item.get('isMovie') or not item.get('film_parts'):
                continue
            poster = str(item.get('coverImage') or item.get('banner') or '')
            out.append({
                'title': title,
                'year': str(item.get('releaseYear') or '')[:4],
                # no per-film page is addressable; the id + title let sources() find the hit again
                'url': '%s/search?%s' % (BASE, urlencode({'search': title, 'id': film_id})),
                'poster': poster if poster.startswith('https://') else '',
                'plot': _clean(item.get('description')),
                'adapter_id': self.adapter_id, 'adapter_name': self.name,
            })
        return out

    def sources(self, movie):
        parsed = urlparse(movie.get('url') or '')
        params = parse_qs(parsed.query)
        film_id = (params.get('id') or [''])[0]
        title = (params.get('search') or [movie.get('title') or ''])[0]
        if parsed.netloc != 'refilmek.hu' or not film_id or not title:
            return []
        hit = next((item for item in _query(title) if str(item.get('_id')) == film_id), None)
        if not hit:
            return []
        out, seen = [], set()
        for part in hit.get('film_parts') or []:
            embed = str((part or {}).get('iframeSrc') or '').strip()
            if not embed.startswith(('http://', 'https://')) or embed in seen:
                continue
            seen.add(embed)
            host = canonical_hostname(embed)
            if host.endswith('youtube.com') or host == 'youtu.be':
                continue
            out.append({
                'host': host, 'quality': '', 'language': 'HU', 'source_url': embed,
                'play_url': '', 'adapter_name': self.name,
            })
        return out


adapter = ReFilmekAdapter()


# ---------------------------------------------------------------- series
# The site has no addressable series / season / episode pages, so these "URLs" only carry the lookup
# (title + id [+ season [+ episode]]) that is replayed against the JSON search.
SITE_ID = 'rf'
SITE_NAME = 'REFILMEK'
SERIES_ADAPTER_ID = 'refilmek_sorozat'
BASE_URL = BASE + '/'


def _link(title, film_id, season=None, episode=None):
    params = [('search', title), ('type', 'series'), ('id', film_id)]
    if season is not None:
        params.append(('season', season))
    if episode is not None:
        params.append(('episode', episode))
    return '%s/search?%s' % (BASE, urlencode(params))


def _parse(url):
    parsed = urlparse(url or '')
    if parsed.scheme != 'https' or parsed.netloc != 'refilmek.hu' or parsed.path != '/search':
        return None
    params = {key: values[0] for key, values in parse_qs(parsed.query).items() if values}
    return params if params.get('id') and params.get('search') and params.get('type') == 'series' else None


def is_series_url(url):
    params = _parse(url)
    return bool(params) and 'season' not in params


def is_season_url(url):
    params = _parse(url)
    return bool(params) and 'season' in params and 'episode' not in params


def _series_hit(params):
    for item in _query_series(params['search']):
        if str(item.get('_id')) == params['id']:
            return item
    raise SourceUnavailable('a REFILMEK sorozat már nem található')


def _query_series(text):
    data, _final = _json('%s?%s' % (API, urlencode({'page': 1, 'perPage': 36, 'q': text[:120], 'type': 'series'})))
    results = data.get('results') if isinstance(data, dict) else None
    return [item for item in (results or []) if isinstance(item, dict)]


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def search_series(query):
    out = []
    for item in _query_series(query):
        title = _clean(item.get('title'))
        film_id = str(item.get('_id') or '')
        if not title or not film_id or item.get('isMovie') or not item.get('film_parts'):
            continue
        poster = str(item.get('coverImage') or item.get('banner') or '')
        out.append({
            'title': title, 'url': _link(title, film_id), 'year': str(item.get('releaseYear') or '')[:4],
            'poster': poster if poster.startswith('https://') else '',
            'plot': _clean(item.get('description')), 'is_series': True,
        })
    return out


def get_series_title_keys(url, title=''):
    from .film_sites import series_title_keys
    params = _parse(url) or {}
    keys = set()
    for alias in (title, params.get('search', '')):
        keys.update(series_title_keys(_clean(alias)))
    return keys


def get_seasons(series_url):
    params = _parse(series_url)
    if not params or 'season' in params:
        raise SourceUnavailable('Érvénytelen REFILMEK sorozatlink')
    hit = _series_hit(params)
    seasons = sorted({_int(part.get('season')) for part in hit.get('film_parts') or [] if _int(part.get('season')) > 0})
    return [{'season': number, 'url': _link(params['search'], params['id'], number), 'title': '%d. évad' % number}
            for number in seasons]


def get_episodes(season_url):
    params = _parse(season_url)
    if not params or 'season' not in params:
        raise SourceUnavailable('Érvénytelen REFILMEK évadlink')
    season = _int(params['season'])
    hit = _series_hit(params)
    episodes = {}
    for part in hit.get('film_parts') or []:
        if _int(part.get('season')) == season and _int(part.get('episode')) > 0:
            episodes.setdefault(_int(part.get('episode')), True)
    return [{'season': season, 'episode': number, 'url': _link(params['search'], params['id'], season, number),
             'title': '%d. évad · %d. rész' % (season, number)} for number in sorted(episodes)]


def get_episode_sources(episode_url):
    params = _parse(episode_url)
    if not params or 'season' not in params or 'episode' not in params:
        raise SourceUnavailable('Érvénytelen REFILMEK epizódlink')
    season, episode = _int(params['season']), _int(params['episode'])
    hit = _series_hit(params)
    out, seen = [], set()
    for part in hit.get('film_parts') or []:
        embed = str((part or {}).get('iframeSrc') or '').strip()
        if _int(part.get('season')) != season or _int(part.get('episode')) != episode:
            continue
        if not embed.startswith(('http://', 'https://')) or embed in seen:
            continue
        seen.add(embed)
        host = canonical_hostname(embed)
        out.append({
            'host': host, 'storage': '', 'quality': '', 'language': 'HU', 'source_url': embed,
            'play_url': '', 'adapter_name': SITE_NAME, 'adapter_id': SERIES_ADAPTER_ID,
        })
    return out
