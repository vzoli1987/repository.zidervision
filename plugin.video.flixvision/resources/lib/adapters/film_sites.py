# -*- coding: utf-8 -*-
"""Catalog and playback-link adapters for two public Hungarian film sites.

This module intentionally does not bypass access controls and does not include the
standalone add-on's custom Dailymotion proxy. It exposes public catalog metadata,
provider page URLs, and ordinary embed URLs to FLiX ViSiON's existing resolver.
"""
from __future__ import absolute_import

import re
import time
import unicodedata
from html import unescape
from urllib.parse import urlencode, urljoin, urlparse

from resources.lib.lazy import BeautifulSoup

from .base import Adapter
from ..net import SourceUnavailable, get, text_only

SITES = {
    'fs': {
        'name': 'Filmek-Sorozatok.hu',
        'base': 'https://www.filmek-sorozatok.hu',
        'adapter_id': 'film_sorozatok',
        'catalog_id': 'catalog-film-sorozatok',
    },
    'cn': {
        'name': 'CineNuovo.hu',
        'base': 'https://www.cinenuovo.hu',
        'adapter_id': 'cine_nuovo',
        'catalog_id': 'catalog-cine-nuovo',
    },
}
JS_CANDIDATES = {
    'movies': ('videopass2.js', 'videopass.js', 'videopass3.js'),
    'series': ('passsorozat2.js', 'sorozatpass2.js', 'passsorozat.js', 'sorozatpass.js'),
}
JS_TTL = 6 * 60 * 60
MAX_SEARCH_PAGES = 3
MAX_SEARCH_RESULTS = 30
MAX_EPISODES = 100
_SCRIPT_CACHE = {}


def _normalized(value):
    value = unicodedata.normalize('NFKD', unescape(str(value or '')).casefold())
    value = ''.join(char for char in value if not unicodedata.combining(char))
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', value).split())


def clean_title(value):
    title = ' '.join(text_only(unescape(str(value or ''))).split())
    if '|' in title:
        title = title.split('|', 1)[0].strip()
    title = re.sub(r'\s*x\d+\s*$', '', title, flags=re.I).strip()
    title = re.sub(
        r'(?:[\s\-–—|:,.]*(?:teljes|online|magyarul|film|filmek|sorozat|sorozatok)\b)+$',
        '', title, flags=re.I
    ).strip(' -–—|:,.')
    return title if len(title) >= 2 else ' '.join(text_only(value).split())


def _series_title_key(value):
    """Normalize a series/season label into a stable title-only comparison key."""
    key = _normalized(clean_title(value))
    key = re.sub(r'\b(?:season\s*\d+|s\d{1,2})\b', ' ', key)
    key = re.sub(r'\b\d+\s*(?:evad|season)\b', ' ', key)
    key = re.sub(r'\b(?:evad|season)\s*\d+\b', ' ', key)
    key = re.sub(r'\b(?:teljes|online|sorozat|sorozatok)\b', ' ', key)
    return ' '.join(key.split())


def series_title_keys(title, html=''):
    """Return exact title aliases, including explicit original titles in a page."""
    aliases = [title]
    if html:
        soup = BeautifulSoup(html, 'html.parser')
        heading = soup.select_one('h1.entry-title, h1')
        if heading:
            aliases.append(heading.get_text(' ', strip=True))
        page_title = soup.find('title')
        if page_title:
            aliases.append(page_title.get_text(' ', strip=True))
        for meta in soup.find_all('meta'):
            if (meta.get('property') in ('og:title', 'og:description')
                    or meta.get('name') in ('description', 'twitter:title')):
                value = meta.get('content') or ''
                if value:
                    aliases.append(value)
                    aliases.extend(re.findall(r'\(([^()]{2,80})\)', value))

        page_text = soup.get_text(' ', strip=True)
        original = re.search(
            r'(?:eredeti\s+c[ií]me|original\s+title)\s*:\s*([^<(;]{2,100})',
            page_text, re.I
        )
        if original:
            aliases.append(original.group(1).strip())

    keys = set()
    for alias in aliases:
        key = _series_title_key(alias)
        if len(key) >= 3:
            keys.add(key)
    return keys


def _canonical_host(url):
    host = (urlparse(url or '').hostname or '').lower()
    return host[4:] if host.startswith('www.') else host


def _site_url(site_id, path=''):
    cfg = SITES[site_id]
    return urljoin(cfg['base'] + '/', path.lstrip('/'))


def _is_site_url(site_id, url):
    return _canonical_host(url) == _canonical_host(SITES[site_id]['base'])


def _internal_url(site_id, base_url, href):
    target = urljoin(base_url, unescape(str(href or '')).strip())
    parsed = urlparse(target)
    if parsed.scheme not in ('http', 'https') or not _is_site_url(site_id, target):
        return ''
    return target


def _media_url(value):
    value = unescape(str(value or '')).strip()
    if value.startswith('//'):
        value = 'https:' + value
    parsed = urlparse(value)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        return ''
    return value


def _image_url(img, base_url):
    if img is None:
        return ''
    for attr in ('data-lazy-src', 'data-src', 'data-original', 'src'):
        value = img.get(attr)
        if value and not str(value).startswith('data:'):
            return urljoin(base_url, unescape(str(value).strip()))
    srcset = img.get('srcset') or img.get('data-srcset') or ''
    if srcset:
        value = str(srcset).split(',', 1)[0].strip().split(' ', 1)[0]
        return urljoin(base_url, unescape(value))
    return ''


def _article_is_series(article, url, title, default_kind=None):
    if default_kind in ('movies', 'series'):
        return default_kind == 'series'
    classes = ' '.join(article.get('class') or []).casefold()
    category_text = ' '.join(
        tag.get_text(' ', strip=True) for tag in article.select('[rel~=category], .cat-links, .post-categories')
    ).casefold()
    if 'sorozat' in classes or 'sorozat' in category_text:
        return True
    path_and_title = '%s %s' % (urlparse(url).path, title)
    return bool(re.search(r'(?:sorozat|sorozatok|\d+\s*(?:\.|-)??\s*evad|season\s*\d+)', path_and_title, re.I))


def parse_listing(html, site_id, base_url, default_kind=None):
    """Parse WordPress article cards; return (records, next_page_url)."""
    if site_id not in SITES:
        raise ValueError('Unknown film site: %s' % site_id)
    soup = BeautifulSoup(html or '', 'html.parser')
    records, seen = [], set()
    for article in soup.find_all('article'):
        anchor = (article.select_one('.entry-title a[href]') or
                  article.select_one('a[rel~=bookmark][href]') or
                  article.select_one('h1 a[href], h2 a[href], h3 a[href]'))
        if anchor is None:
            continue
        url = _internal_url(site_id, base_url, anchor.get('href'))
        if not url or url in seen:
            continue
        raw_title = anchor.get_text(' ', strip=True)
        title = clean_title(raw_title)
        if len(title) < 2:
            continue
        seen.add(url)

        summary = article.select_one('.entry-summary, .entry-content, .post-excerpt, .excerpt')
        raw_plot = summary.get_text(' ', strip=True) if summary else ''
        plot = re.sub(r'\s+', ' ', unescape(raw_plot)).strip()
        parts = re.split(r'teljes tartalom', plot, maxsplit=1, flags=re.I)
        if len(parts) > 1:
            plot = parts[1].strip()
        plot = re.split(r'stáblista', plot, maxsplit=1, flags=re.I)[0].strip()
        if len(plot) > 400:
            plot = plot[:397].rstrip() + '...'

        img = article.select_one('img.wp-post-image') or article.find('img')
        poster = _image_url(img, base_url)
        body_text = article.get_text(' ', strip=True)
        year_match = re.search(r'\b((?:19|20)\d{2})\b', '%s %s %s' % (raw_title, body_text, plot))
        is_series = _article_is_series(article, url, raw_title, default_kind)
        record = {
            'site_id': site_id,
            'title': title,
            'year': year_match.group(1) if year_match else '',
            'url': url,
            'poster': poster,
            'plot': plot,
            'is_series': is_series,
        }
        records.append(record)

    next_url = ''
    next_link = (soup.select_one('a.next.page-numbers[href]') or
                 soup.select_one('a.next[href]') or
                 soup.select_one('a[rel~=next][href]'))
    if next_link is None:
        for anchor in soup.find_all('a', href=True):
            if re.search(r'\bnext\b|következő|tovább', ' '.join(anchor.get('class') or []), re.I):
                next_link = anchor
                break
    if next_link is not None:
        next_url = _internal_url(site_id, base_url, next_link.get('href'))
    return records, next_url


def _get_site_page(site_id, url):
    if site_id not in SITES or not _is_site_url(site_id, url):
        raise SourceUnavailable('Page URL is outside the configured public site')
    body, final_url = get(url, headers={'Referer': SITES[site_id]['base'] + '/'}, timeout=20)
    if not _is_site_url(site_id, final_url):
        raise SourceUnavailable('Redirect left the configured public site')
    return body, final_url


def get_series_title_keys(site_id, page_url, fallback_title=''):
    """Fetch a public series page and return its exact title/alternate-title keys."""
    body, _final_url = _get_site_page(site_id, page_url)
    return series_title_keys(fallback_title, body)


def list_category(site_id, kind, url=None):
    if kind not in ('movies', 'series'):
        raise ValueError('Unknown catalog kind: %s' % kind)
    path = '/online-filmek/' if kind == 'movies' else '/online-sorozatok/'
    page_url = url or _site_url(site_id, path)
    body, final_url = _get_site_page(site_id, page_url)
    records, next_url = parse_listing(body, site_id, final_url, default_kind=kind)
    return records, next_url


def search_site(site_id, query, kind='movies', max_pages=MAX_SEARCH_PAGES):
    """Search the site's public WordPress search pages, keeping only the requested kind."""
    if kind not in ('movies', 'series'):
        raise ValueError('Unknown catalog kind: %s' % kind)
    query = ' '.join(str(query or '').split())[:120]
    if not query:
        return []
    page_url = _site_url(site_id, '/?%s' % urlencode({'s': query}))
    results, seen = [], set()
    try:
        page_limit = max(1, min(int(max_pages), 5))
    except (TypeError, ValueError):
        page_limit = MAX_SEARCH_PAGES
    for _ in range(page_limit):
        try:
            body, final_url = _get_site_page(site_id, page_url)
        except SourceUnavailable:
            if results:
                break
            raise
        page_records, next_url = parse_listing(body, site_id, final_url)
        for record in page_records:
            if record['is_series'] != (kind == 'series') or record['url'] in seen:
                continue
            results.append(record)
            seen.add(record['url'])
            if len(results) >= MAX_SEARCH_RESULTS:
                return results
        if len(results) >= 5 or not next_url:
            break
        page_url = next_url
    return results


def _player_candidates(html):
    soup = BeautifulSoup(html or '', 'html.parser')
    candidates, seen = [], {}
    for element in soup.find_all(attrs={'onclick': True}):
        call = str(element.get('onclick') or '')
        key_match = re.search(r'askPassword\w*\s*\(\s*[^,]+,\s*["\']([^"\']+)', call, re.I)
        url_match = None if key_match else re.search(
            r'(?:loadVideo|showVideo|playVideo)\w*\s*\(\s*[^,]+,\s*["\']([^"\']+)', call, re.I
        )
        if key_match:
            identity = ('key', key_match.group(1))
            item = {'key': key_match.group(1), 'url': '', 'label': element.get_text(' ', strip=True)}
        elif url_match:
            url = _media_url(url_match.group(1).replace('\\/', '/'))
            if not url:
                continue
            identity = ('url', url)
            item = {'key': '', 'url': url, 'label': element.get_text(' ', strip=True)}
        else:
            continue
        if identity not in seen:
            seen[identity] = len(candidates)
            candidates.append(item)
        elif item.get('label') and not candidates[seen[identity]].get('label'):
            candidates[seen[identity]]['label'] = item['label']
    return candidates, soup


def _script_url_from_page(site_id, html, final_url, kind):
    soup = BeautifulSoup(html or '', 'html.parser')
    for script in soup.find_all('script', src=True):
        src = unescape(str(script.get('src') or ''))
        if re.search(r'(?:videopass|sorozatpass|passsorozat)[^/]*\.js(?:\?|$)', src, re.I):
            return urljoin(final_url, src)

    theme_match = re.search(r'wp-content/themes/([A-Za-z0-9_-]+)/', html or '', re.I)
    if not theme_match:
        try:
            home, _ = _get_site_page(site_id, _site_url(site_id, '/'))
            theme_match = re.search(r'wp-content/themes/([A-Za-z0-9_-]+)/', home, re.I)
        except SourceUnavailable:
            theme_match = None
    if not theme_match:
        return ''
    theme = theme_match.group(1)
    for filename in JS_CANDIDATES['series' if kind == 'series' else 'movies']:
        candidate = _site_url(site_id, '/wp-content/themes/%s/assets/js/%s' % (theme, filename))
        cached = _SCRIPT_CACHE.get(candidate)
        if cached and time.time() - cached[0] < JS_TTL:
            if re.search(r'["\'][^"\']+["\']\s*:\s*["\'](?:https?:)?//', cached[1]):
                return candidate
        try:
            script_body, _ = _get_site_page(site_id, candidate)
        except SourceUnavailable:
            continue
        if re.search(r'["\'][^"\']+["\']\s*:\s*["\'](?:https?:)?//', script_body):
            _SCRIPT_CACHE[candidate] = (time.time(), script_body)
            return candidate
    return ''


def _load_script(site_id, html, final_url, kind):
    script_url = _script_url_from_page(site_id, html, final_url, kind)
    if not script_url:
        return ''
    cached = _SCRIPT_CACHE.get(script_url)
    if cached and time.time() - cached[0] < JS_TTL:
        return cached[1]
    try:
        body, _ = _get_site_page(site_id, script_url)
    except SourceUnavailable:
        return ''
    _SCRIPT_CACHE[script_url] = (time.time(), body)
    return body


def _parse_js_library(script):
    entries = []
    pattern = r"['\"]([^'\"]+)['\"]\s*:\s*['\"]([^'\"]+)['\"](?:\s*,)?\s*(?://\s*([^\r\n]*))?"
    for key, raw_url, comment in re.findall(pattern, script or ''):
        url = _media_url(raw_url.replace('\\/', '/'))
        if not url:
            continue
        is_mozis = bool(re.search(r'\bmozis\b', raw_url + ' ' + comment, re.I))
        comment = re.sub(r'\bmozis\b', '', comment.strip(), flags=re.I).strip(' -:|')
        entries.append({
            'key': key,
            'url': url,
            'title': clean_title(comment) if comment else key,
            'mozis': is_mozis,
        })
    return entries


def _resolve_page_players(site_id, html, final_url, kind):
    players, soup = _player_candidates(html)
    library = _parse_js_library(_load_script(site_id, html, final_url, kind))
    by_key = {entry['key']: entry for entry in library}
    output = []
    for index, player in enumerate(players, 1):
        entry = by_key.get(player['key']) if player.get('key') else None
        url = player.get('url') or (entry.get('url') if entry else '')
        url = _media_url(url)
        if not url:
            continue
        title = player.get('label') or (entry.get('title') if entry else '') or '%d. rész' % index
        title = ' '.join(text_only(title).split())
        if re.fullmatch(r'\d+', title):
            title = '%s. rész' % title
        output.append({
            'title': title,
            'url': url,
            'mozis': bool(entry and entry.get('mozis')),
        })

    # Some season pages keep episode records in a theme JS library without inline buttons.
    if not output and kind == 'series' and library:
        heading = soup.select_one('h1.entry-title, h1')
        heading_text = clean_title(heading.get_text(' ', strip=True)) if heading else ''
        normalized = _normalized(heading_text)
        season_match = re.search(r'\b(\d+)\s*(?:evad|season)\b', normalized)
        base_title = re.sub(r'\b\d+\s*(?:evad|season)\b.*$', '', normalized).strip()
        matches = []
        for entry in library:
            candidate = _normalized(entry['title'] + ' ' + entry['key'])
            if not base_title or base_title not in candidate:
                continue
            if season_match and not re.search(
                    r'\b%s\s*(?:x|evad|season)\s*\d*|\bs%s\b' % (season_match.group(1), season_match.group(1)),
                    candidate):
                continue
            matches.append(entry)
            if len(matches) >= MAX_EPISODES:
                break
        output = [{'title': e['title'] or '%d. rész' % i, 'url': e['url'], 'mozis': e['mozis']}
                  for i, e in enumerate(matches, 1)]

    unique, seen = [], set()
    for entry in output:
        key = (_normalized(entry['title']), entry['url'])
        if key in seen:
            continue
        seen.add(key)
        unique.append(entry)
    return unique


def get_episodes(site_id, page_url):
    body, final_url = _get_site_page(site_id, page_url)
    return _resolve_page_players(site_id, body, final_url, 'series')


def _extract_movie_players(site_id, page_url):
    body, final_url = _get_site_page(site_id, page_url)
    players = _resolve_page_players(site_id, body, final_url, 'movies')
    if not players:
        soup = BeautifulSoup(body, 'html.parser')
        iframe = soup.find('iframe', src=True)
        if iframe:
            url = _media_url(urljoin(final_url, unescape(iframe.get('src', ''))))
            if url:
                players = [{'title': '', 'url': url, 'mozis': False}]
    return players


def catalog_records(site_id, kind, url=None):
    records, next_url = list_category(site_id, kind, url)
    expected_series = kind == 'series'
    return [item for item in records if item.get('is_series') == expected_series], next_url


class FilmSiteAdapter(Adapter):
    """A search/source adapter for one of the two sites."""

    def __init__(self, site_id):
        self.site_id = site_id
        cfg = SITES[site_id]
        self.adapter_id = cfg['adapter_id']
        self.name = cfg['name']

    def search(self, query):
        records = search_site(self.site_id, query, 'movies')
        for record in records:
            record['adapter_id'] = self.adapter_id
            record['adapter_name'] = self.name
        return records

    def search_kind(self, query, kind='series'):
        records = search_site(self.site_id, query, kind)
        catalog_id = SITES[self.site_id]['catalog_id']
        for record in records:
            record['adapter_id'] = catalog_id
            record['adapter_name'] = self.name
        return records

    def sources(self, movie):
        page_url = movie.get('url') or ''
        if not _is_site_url(self.site_id, page_url):
            return []
        players = _extract_movie_players(self.site_id, page_url)
        output, seen = [], set()
        for player in players:
            url = player.get('url') or ''
            host = _canonical_host(url)
            if not host or url in seen:
                continue
            seen.add(url)
            output.append({
                'host': host,
                'quality': 'MOZIS' if player.get('mozis') else '',
                'language': '',
                'source_url': url,
                'play_url': '',
                'adapter_name': self.name,
                'adapter_id': self.adapter_id,
            })
        return output


film_sorozatok = FilmSiteAdapter('fs')
cine_nuovo = FilmSiteAdapter('cn')
ADAPTERS = (film_sorozatok, cine_nuovo)
SITE_ADAPTER_BY_ID = {adapter.adapter_id: adapter for adapter in ADAPTERS}
CATALOG_SITE_BY_ID = {cfg['catalog_id']: site_id for site_id, cfg in SITES.items()}
SITE_ID_BY_ADAPTER = {cfg['adapter_id']: site_id for site_id, cfg in SITES.items()}
