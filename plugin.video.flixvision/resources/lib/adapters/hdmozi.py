# -*- coding: utf-8 -*-
"""Adapter for hdmozi.hu (movies; DooPlay WordPress theme).

Search : /?s=<q>                      -> .result-item cards (only /movies/ links are kept)
Players: li.dooplay_player_option[data-post][data-nume] on the film page (the 'trailer' entry is skipped)
Source : POST /wp-admin/admin-ajax.php action=doo_player_ajax -> {"embed_url": "//host/...", "type": "iframe"}
"""
from __future__ import absolute_import

import json
import re
from html import unescape
from urllib.parse import quote_plus, urljoin

from resources.lib.lazy import BeautifulSoup

from .base import Adapter, canonical_hostname
from ..net import SourceUnavailable, get, post_form

BASE = 'https://hdmozi.hu'
MOVIE_URL = re.compile(r'^https://hdmozi\.hu/movies/[a-z0-9-]+/?$')
MAX_PLAYERS = 8


def _clean(value):
    return ' '.join(unescape(str(value or '')).split())


def _language(label):
    low = (label or '').lower()
    if 'mozis hang' in low or 'szinkron' in low:
        return 'Magyar szinkron'
    if 'felirat' in low:
        return 'Magyar felirat'
    return ''


class HdMoziAdapter(Adapter):
    adapter_id = 'hdmozi'
    name = 'HDMOZI'

    def search(self, query):
        body, _final = get(BASE + '/?s=' + quote_plus(query[:120]), headers={'Referer': BASE + '/'})
        out, seen = [], set()
        for item in BeautifulSoup(body, 'html.parser').select('.result-item'):
            link = item.select_one('.title a') or item.find('a', href=True)
            if link is None:
                continue
            url = urljoin(BASE + '/', link.get('href') or '')
            if not MOVIE_URL.match(url) or url in seen:
                continue
            title = _clean(link.get_text())
            if not title:
                continue
            seen.add(url)
            year = item.select_one('.year')
            img = item.find('img')
            poster = ''
            if img is not None:
                poster = urljoin(BASE + '/', img.get('data-src') or img.get('src') or '')
            plot = item.select_one('.contenido p')
            out.append({
                'title': title, 'year': _clean(year.get_text()) if year else '',
                'url': url, 'poster': poster, 'plot': _clean(plot.get_text()) if plot else '',
                'adapter_id': self.adapter_id, 'adapter_name': self.name,
            })
        return out

    def sources(self, movie):
        url = movie.get('url') or ''
        if not MOVIE_URL.match(url):
            return []
        body, _final = get(url, headers={'Referer': BASE + '/'})
        out, seen = [], set()
        options = BeautifulSoup(body, 'html.parser').select('li.dooplay_player_option')
        for option in options[:MAX_PLAYERS + 1]:
            nume = str(option.get('data-nume') or '')
            post = str(option.get('data-post') or '')
            if not nume.isdigit() or not post.isdigit():       # 'trailer' entry
                continue
            try:
                raw, _f = post_form(BASE + '/wp-admin/admin-ajax.php',
                                    {'action': 'doo_player_ajax', 'post': post, 'nume': nume,
                                     'type': option.get('data-type') or 'movie'},
                                    headers={'Referer': url, 'X-Requested-With': 'XMLHttpRequest'})
                embed = str(json.loads(raw).get('embed_url') or '').replace('\\/', '/').strip()
            except (ValueError, SourceUnavailable):
                continue
            if embed.startswith('//'):
                embed = 'https:' + embed
            if not embed.startswith(('http://', 'https://')) or embed in seen:
                continue
            seen.add(embed)
            out.append({
                'host': canonical_hostname(embed), 'quality': 'HD',
                'language': _language(option.get_text()) or 'Magyar szinkron',
                'source_url': embed, 'play_url': '', 'adapter_name': self.name,
            })
        return out


adapter = HdMoziAdapter()


# ---------------------------------------------------------------- series
# Series  : https://hdmozi.hu/tvshows/<slug>/        (seasons are listed on the series page)
# Season  : <series url>?season=<N>                  (pseudo-URL; the episodes come from the series page)
# Episode : https://hdmozi.hu/episodes/<slug>-<S>x<E>/  (player options with type "tv")
SITE_ID = 'hdm'
SITE_NAME = 'HDMOZI'
SERIES_ADAPTER_ID = 'hdmozi_sorozat'
BASE_URL = BASE + '/'
SERIES_URL = re.compile(r'^https://hdmozi\.hu/tvshows/[a-z0-9-]+/?$')
SEASON_URL = re.compile(r'^(https://hdmozi\.hu/tvshows/[a-z0-9-]+/?)\?season=(\d{1,3})$')
EPISODE_URL = re.compile(r'^https://hdmozi\.hu/episodes/[a-z0-9-]+/?$')


def is_series_url(url):
    return bool(SERIES_URL.match(url or ''))


def is_season_url(url):
    return bool(SEASON_URL.match(url or ''))


def is_episode_url(url):
    return bool(EPISODE_URL.match(url or ''))


def search_series(query):
    body, _final = get(BASE + '/?s=' + quote_plus(query[:120]), headers={'Referer': BASE + '/'})
    out, seen = [], set()
    for item in BeautifulSoup(body, 'html.parser').select('.result-item'):
        link = item.select_one('.title a') or item.find('a', href=True)
        if link is None:
            continue
        url = urljoin(BASE + '/', link.get('href') or '')
        if not SERIES_URL.match(url) or url in seen:
            continue
        title = _clean(link.get_text())
        if not title:
            continue
        seen.add(url)
        year = item.select_one('.year')
        img = item.find('img')
        plot = item.select_one('.contenido p')
        out.append({
            'title': title, 'url': url, 'is_series': True,
            'year': _clean(year.get_text())[:4] if year else '',
            'poster': urljoin(BASE + '/', img.get('data-src') or img.get('src') or '') if img is not None else '',
            'plot': _clean(plot.get_text()) if plot else '',
        })
    return out


def get_series_title_keys(url, title=''):
    from .film_sites import series_title_keys
    keys = set(series_title_keys(_clean(title)))
    slug = (url or '').rstrip('/').rsplit('/', 1)[-1].replace('-', ' ')
    keys.update(series_title_keys(slug))
    return keys


def _season_blocks(series_url):
    body, _final = get(series_url, headers={'Referer': BASE + '/'})
    return BeautifulSoup(body, 'html.parser').select('#seasons .se-c')


def get_seasons(series_url):
    if not is_series_url(series_url):
        raise SourceUnavailable('Érvénytelen HDMOZI sorozatlink')
    base = series_url.rstrip('/') + '/'
    seasons = set()
    for block in _season_blocks(base):
        title = block.select_one('.se-q .se-t')
        number = _clean(title.get_text()) if title else ''
        if number.isdigit() and int(number) > 0 and block.select('ul.episodios li'):
            seasons.add(int(number))
    return [{'season': n, 'url': '%s?season=%d' % (base, n), 'title': '%d. évad' % n} for n in sorted(seasons)]


def get_episodes(season_url):
    match = SEASON_URL.match(season_url or '')
    if not match:
        raise SourceUnavailable('Érvénytelen HDMOZI évadlink')
    season = int(match.group(2))
    out = []
    for block in _season_blocks(match.group(1)):
        title = block.select_one('.se-q .se-t')
        if not title or _clean(title.get_text()) != str(season):
            continue
        for li in block.select('ul.episodios li'):
            link = li.select_one('.episodiotitle a')
            num = li.select_one('.numerando')
            if link is None or num is None:
                continue
            url = urljoin(BASE + '/', link.get('href') or '')
            parts = re.findall(r'\d+', num.get_text())
            if not EPISODE_URL.match(url) or len(parts) < 2:
                continue
            name = _clean(link.get_text())
            label = '%d. évad · %d. rész' % (season, int(parts[1]))
            out.append({'season': season, 'episode': int(parts[1]), 'url': url,
                        'title': '%s · %s' % (label, name) if name else label})
    return out


def get_episode_sources(episode_url):
    if not is_episode_url(episode_url):
        raise SourceUnavailable('Érvénytelen HDMOZI epizódlink')
    body, _final = get(episode_url, headers={'Referer': BASE + '/'})
    out, seen = [], set()
    for option in BeautifulSoup(body, 'html.parser').select('li.dooplay_player_option')[:MAX_PLAYERS + 1]:
        nume, post = str(option.get('data-nume') or ''), str(option.get('data-post') or '')
        if not nume.isdigit() or not post.isdigit():
            continue
        try:
            raw, _f = post_form(BASE + '/wp-admin/admin-ajax.php',
                                {'action': 'doo_player_ajax', 'post': post, 'nume': nume,
                                 'type': option.get('data-type') or 'tv'},
                                headers={'Referer': episode_url, 'X-Requested-With': 'XMLHttpRequest'})
            embed = str(json.loads(raw).get('embed_url') or '').replace('\\/', '/').strip()
        except (ValueError, SourceUnavailable):
            continue
        if embed.startswith('//'):
            embed = 'https:' + embed
        if not embed.startswith(('http://', 'https://')) or embed in seen:
            continue
        seen.add(embed)
        out.append({
            'host': canonical_hostname(embed), 'storage': '', 'quality': 'HD',
            'language': _language(option.get_text()) or 'Magyar szinkron',
            'source_url': embed, 'play_url': '', 'adapter_name': SITE_NAME, 'adapter_id': SERIES_ADAPTER_ID,
        })
    return out
