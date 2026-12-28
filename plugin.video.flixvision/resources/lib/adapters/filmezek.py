# -*- coding: utf-8 -*-
"""Adapter for filmezek.com (movies).

Flow (ported from the supplied scraper module):
  search : /search_cat.php?film=<query>&type=1  -> `moviebox` cards (title in .caption-text-title h5)
  detail : the panel containing "Linkek a(z)" links to the page that lists the hosts
  links  : <tr> rows with <i data-video_id data-mediatype>; cells = host / dub / quality
  embed  : POST /ajax/load.php (datatype, videodataid) returns the embed URL, unless the
           video id is already an http(s) URL. This is done lazily in resolve_source_url(),
           so listing sources costs no extra request per row.
"""
from __future__ import absolute_import

import json
import re
from html import unescape
from urllib.parse import quote_plus, urljoin, urlparse

from resources.lib.lazy import BeautifulSoup

from .base import Adapter, canonical_hostname
from ..net import SourceUnavailable, get, post_form, text_only

BASE = 'https://filmezek.com/'
SEARCH_PATH = 'search_cat.php?film=%s&type=1'
SUGGEST_PATH = 'searchinput.php?searchType=1&term=%s'     # the site's own JSON autocomplete
LOAD_PATH = 'ajax/load.php'
MAX_RESULTS = 30
SLUG_RE = re.compile(r'^[a-z0-9][a-z0-9-]*$')
YEAR_RE = re.compile(r'\b(?:19|20)\d{2}\b')
# The site answers the add-on's own Kodi User-Agent with 403; the original scraper used a browser one.
BROWSER_HEADERS = {
    'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/124.0 Safari/537.36'),
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'hu-HU,hu;q=0.9,en;q=0.7',
}


def _headers(referer=BASE, **extra):
    headers = dict(BROWSER_HEADERS)
    headers['Referer'] = referer
    headers.update(extra)
    return headers


LINK_HOSTS = ('filmezek.com', 'online-filmek.app')      # the link list moved to online-filmek.app


def _suggest_json(term):
    """The site's own JSON autocomplete (films and series, accent-insensitive)."""
    if len(term) < 2:
        return []
    body, final = get(urljoin(BASE, SUGGEST_PATH % quote_plus(term)),
                      headers=_headers(Accept='application/json, text/javascript, */*; q=0.01',
                                       **{'X-Requested-With': 'XMLHttpRequest'}))
    try:
        data = json.loads(body)
    except ValueError:
        raise SourceUnavailable('A FILMEZEK keresője nem JSON-t adott')
    return data if isinstance(data, list) else []


def _is_filmezek(url, hosts=('filmezek.com',)):
    parsed = urlparse(url or '')
    host = (parsed.hostname or '').lower()
    return parsed.scheme in ('http', 'https') and any(host == h or host.endswith('.' + h) for h in hosts)


def _classes(tag):
    return ' '.join(tag.get('class') or [])


def _language(cell):
    text = cell.casefold()
    if 'nem tartalmaz' in text:                        # "Külföldi, magyar feliratot NEM tartalmaz!"
        return 'Eredeti nyelv, nincs magyar felirat'
    if 'magyar szinkron' in text:
        return 'Magyar szinkron'
    if 'felirat' in text:
        return 'Felirat'
    if 'eredeti nyelv' in text:
        return 'Eredeti nyelv'
    return ''


def _quality(cell):
    text = cell.casefold()
    if '1080' in text:
        return '1080p'
    if '720' in text:
        return '720p'
    if 'mozis' in text or re.search(r'\bts\b', text) or 'hchdrip' in text or 'cam' in text:
        return 'CAM'
    if 'dvd' in text:
        return 'DVD'
    return 'SD'


def _column_map(scope):
    """Column indexes by header name: the movie and the episode pages order the columns differently."""
    names = {'host': ('tárhely', 'tarhely'), 'language': ('nyelv',), 'quality': ('minőség', 'minoseg')}
    mapping = {}
    head = scope.find('thead') if scope is not None else None
    cells = head.find_all('th') if head is not None else []
    for index, th in enumerate(cells):
        label = th.get_text(' ', strip=True).casefold()
        for key, options in names.items():
            if label in options:
                mapping[key] = index
    return mapping if len(mapping) == 3 else {'host': 1, 'language': 2, 'quality': 3}


def parse_link_rows(soup, final, adapter_id, adapter_name, media_default='mv'):
    """Host rows of an online-filmek.app link page (movie or episode)."""
    rows, seen = [], set()
    columns = _column_map(soup)      # the page's stray </div> tags close <table> early: scan all rows, not one table
    for tr in soup.find_all('tr'):
        cells = [' '.join(td.get_text(' ', strip=True).split()) for td in tr.find_all('td')]
        if len(cells) <= max(columns.values()):
            continue
        play = tr.find('a', class_='playicon', href=True)
        row = None
        if play is not None:                                   # current layout: the embed URL is in the row
            embed = urljoin(final, unescape(play['href']).strip())
            if embed.startswith(('http://', 'https://')):
                row = {'video_id': embed, 'media_type': media_default, 'source_url': embed,
                       'host': cells[columns['host']] or canonical_hostname(embed)}
        else:                                                  # legacy layout: id resolved through ajax/load.php
            marker = next((i for i in tr.find_all('i', attrs={'data-video_id': True})
                           if 'report' not in _classes(i)), None)
            if marker is not None:
                row = {'video_id': (marker.get('data-video_id') or '').strip(),
                       'media_type': (marker.get('data-mediatype') or '').strip(),
                       'host': re.sub(r'\btipp\b', '', cells[columns['host']], flags=re.I).strip()}
                if row['video_id'].startswith(('http://', 'https://')):
                    row['source_url'] = row['video_id']
        if row is None or not row['video_id'] or (row['media_type'], row['video_id']) in seen:
            continue
        seen.add((row['media_type'], row['video_id']))
        language_cell = cells[columns['language']]
        row.update({
            'host': row.get('host') or 'ismeretlen host', 'quality': _quality(cells[columns['quality']]),
            'language': _language(language_cell) or language_cell,
            'adapter_id': adapter_id, 'adapter_name': adapter_name,
            'source_page_url': final, 'play_url': final, 'parent_resolve_only': True,
        })
        rows.append(row)
    return rows


class FilmezekAdapter(Adapter):
    adapter_id = 'filmezek'
    name = 'FILMEZEK'

    @staticmethod
    def _queries(query):
        """The site's search is literal: "Dune: Harmadik rész" can miss "Dune Harmadik rész".
        Try the punctuation-free text first, then shorter prefixes (at least two words)."""
        clean = ' '.join(re.sub(r'[^\w\s]', ' ', query or '', flags=re.U).split())[:120]
        words = clean.split()
        candidates = [clean] + [' '.join(words[:n]) for n in range(len(words) - 1, 0, -1)
                                if n > 1 or len(words[0]) >= 3]
        if (query or '').strip() and (query or '').strip() not in candidates:
            candidates.append((query or '').strip()[:120])
        seen, out = set(), []
        for item in candidates:
            if item and item.casefold() not in seen:
                seen.add(item.casefold())
                out.append(item)
        return out[:4]

    def search(self, query):
        queries = self._queries(query)
        error = None
        for text in queries:                       # 1) JSON autocomplete: small, accent-insensitive
            try:
                found = self._suggest(text)
            except SourceUnavailable as exc:
                error = exc
                break
            if found:
                return found
        for text in queries:                       # 2) HTML result page as a fallback
            try:
                found = self._search_once(text)
            except SourceUnavailable as exc:
                error = error or exc
                break
            if found:
                return found
        if error is not None:
            raise error
        return []

    def _suggest(self, term):
        data = _suggest_json(term)
        out, seen = [], set()
        for item in data if isinstance(data, list) else []:
            if not isinstance(item, dict) or item.get('MovieTipus') != 'film' or item.get('type') != 'online-filmek':
                continue                           # series are not handled by this adapter
            slug = str(item.get('MovieSlug') or '')
            title = ' '.join(unescape(str(item.get('MovieTitle') or '')).split())
            if not title or not SLUG_RE.match(slug) or slug in seen:
                continue
            seen.add(slug)
            cover = str(item.get('MovieCover') or '')
            year = re.search(r'-((?:19|20)\d{2})$', slug)          # e.g. dune-2021
            out.append({
                'title': title, 'year': year.group(1) if year else '',
                'url': '%sonline-filmek/%s/' % (BASE, slug),
                'poster': urljoin(BASE, 'images/' + cover) if re.match(r'^[\w.-]+$', cover) else '',
                'plot': '', 'adapter_id': self.adapter_id, 'adapter_name': self.name,
            })
            if len(out) >= MAX_RESULTS:
                break
        return out

    def _search_once(self, query):
        body, final = get(urljoin(BASE, SEARCH_PATH % quote_plus(query)), headers=_headers())
        soup = BeautifulSoup(body, 'html.parser')
        out, seen = [], set()
        for box in soup.find_all('div', class_=re.compile(r'moviebox')):
            link = box.find('a', href=True)
            title_el = box.select_one('.caption-text-title h5') or box.select_one('.caption-text-title')
            if link is None or title_el is None:
                continue
            url = urljoin(final, unescape(link['href']))
            title = ' '.join(title_el.get_text(' ', strip=True).split())
            if not title or url in seen or not _is_filmezek(url):
                continue
            seen.add(url)
            year = YEAR_RE.search(box.get_text(' ', strip=True))
            img = box.find('img')
            src = (img.get('data-src') or img.get('src') or '') if img is not None else ''
            out.append({
                'title': re.sub(r'\s*\(\s*(?:19|20)\d{2}\s*\)\s*', ' ', title).strip() or title,
                'year': year.group(0) if year else '',
                'url': url,
                'poster': urljoin(final, src) if src else '',
                'plot': '', 'adapter_id': self.adapter_id, 'adapter_name': self.name,
            })
            if len(out) >= MAX_RESULTS:
                break
        return out

    def _links_page(self, detail_url):
        """The detail page has a panel ("Linkek a(z) ...") whose first anchor opens the host list."""
        body, final = get(detail_url, headers=_headers())
        # gyors út: a "Linkek a(z)" fejléc utáni első link (a teljes oldal elemzése a TV-n másodpercekig tart)
        pos = body.find('Linkek a(z)')
        if pos >= 0:
            found = re.search(r'<a\b[^>]*?href=["\']([^"\']+)', body[pos:pos + 3000], re.I)
            if found:
                url = urljoin(final, unescape(found.group(1)))
                if _is_filmezek(url, LINK_HOSTS):
                    return url
        soup = BeautifulSoup(body, 'html.parser')
        for panel in soup.find_all('div', class_='panel'):
            if 'panel-default' not in (panel.get('class') or []):
                continue
            if 'Linkek a(z)' not in panel.get_text(' ', strip=True):
                continue
            anchor = panel.find('a', href=True)
            if anchor is not None:
                url = urljoin(final, unescape(anchor['href']))
                if _is_filmezek(url, LINK_HOSTS):
                    return url
        return ''

    def sources(self, movie):
        detail = movie.get('url', '')
        if not _is_filmezek(detail):
            return []
        links_url = self._links_page(detail)
        if not links_url:
            return []
        body, final = get(links_url, headers=_headers(detail))
        soup = BeautifulSoup(body, 'html.parser')
        return parse_link_rows(soup, final, self.adapter_id, self.name)

    def resolve_source_url(self, source):
        video_id = str(source.get('video_id') or '').strip()
        if video_id.startswith(('http://', 'https://')):
            return video_id
        page = source.get('source_page_url', '')
        media_type = str(source.get('media_type') or '')
        if not video_id or not _is_filmezek(page, LINK_HOSTS):
            raise SourceUnavailable('Érvénytelen FILMEZEK forrás')
        api = urljoin(page, LOAD_PATH)
        if not _is_filmezek(api, LINK_HOSTS):
            raise SourceUnavailable('A FILMEZEK lejátszó-API más domainre mutat')
        body, _ = post_form(api, {'datatype': media_type, 'videodataid': video_id},
                            headers=_headers(page, Origin=BASE.rstrip('/'), **{'X-Requested-With': 'XMLHttpRequest'}))
        url = unescape(body or '').replace('\\/', '/').replace('\\', '').strip().strip('"').strip()
        if url.startswith('//'):
            url = 'https:' + url
        if not url.startswith(('http://', 'https://')):
            # the endpoint may answer with an <iframe> snippet
            found = re.search(r'src\s*=\s*["\']([^"\']+)["\']', url, re.I)
            url = urljoin(page, found.group(1)) if found else ''
        if not url.startswith(('http://', 'https://')):
            raise SourceUnavailable('A FILMEZEK nem adott használható embed URL-t')
        return url


# ---------------------------------------------------------------- series
SITE_ID = 'fz'
SERIES_ADAPTER_ID = 'filmezek_sorozat'      # distinct from the movie adapter's id
SITE_NAME = 'FILMEZEK'
BASE_URL = BASE.rstrip('/')
SERIES_PATH = re.compile(r'^/online-sorozatok/[a-z0-9][a-z0-9-]*/?$')
EPISODE_PATH = re.compile(r'^/sorozat/\d+/resz/(\d+)/?$')
SEASON_TAIL = re.compile(r'\s*[-\u2013\u2014:,]?\s*\d+\.?\s*\u00e9vad\s*$', re.I)
SLUG_SEASON = re.compile(r'-(\d+)-evad/?$')


def _base_title(title):
    value = ' '.join(unescape(str(title or '')).split())
    value = re.sub(r'\s*\(\s*(?:19|20)\d{2}\s*\)\s*$', '', value)
    return SEASON_TAIL.sub('', value).strip() or value


def _season_of(url_or_text):
    found = SLUG_SEASON.search(urlparse(url_or_text or '').path) or re.search(r'(\d+)\.?\s*\u00e9vad', url_or_text or '', re.I)
    return int(found.group(1)) if found else 0


def is_series_url(url):
    parsed = urlparse(url or '')
    return _is_filmezek(url) and bool(SERIES_PATH.match(parsed.path))


def search_series(query):
    """One entry per series (its lowest listed season); get_seasons() lists the rest."""
    best = {}
    for text in FilmezekAdapter._queries(query):
        for item in _suggest_json(text):
            if not isinstance(item, dict) or item.get('MovieTipus') != 'sorozat' or item.get('type') != 'online-sorozatok':
                continue
            slug = str(item.get('MovieSlug') or '')
            title = _base_title(item.get('MovieTitle'))
            if not title or not SLUG_RE.match(slug):
                continue
            season = _season_of('/' + slug + '/') or 1
            key = title.casefold()
            if key not in best or season < best[key][0]:
                cover = str(item.get('MovieCover') or '')
                best[key] = (season, {
                    'title': title, 'url': '%sonline-sorozatok/%s/' % (BASE, slug),
                    'year': _year_from_cover(cover),
                    'poster': urljoin(BASE, 'images/' + cover) if re.match(r'^[\w.-]+$', cover) else '',
                    'plot': '', 'is_series': True,
                })
        if best:
            break
    entries = [entry for _season, entry in sorted(best.values(), key=lambda pair: pair[1]['title'].casefold())][:MAX_RESULTS]
    missing = [entry for entry in entries if not entry['year']][:6]
    if missing:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=len(missing)) as pool:
            for entry, year in zip(missing, pool.map(lambda e: _year_from_page(e['url']), missing)):
                entry['year'] = year
    return entries


def _year_from_cover(cover):
    match = re.search(r'-((?:19|20)\d{2})\.\w+$', str(cover or ''))
    return match.group(1) if match else ''


def _year_from_page(url):
    try:
        body, _final = get(url, headers=_headers())
        soup = BeautifulSoup(body, 'html.parser')
        og = soup.find('meta', attrs={'property': 'og:title'})
        texts = [og.get('content', '') if og is not None else '']
        texts += [node.get_text(' ', strip=True) for node in soup.select('h3#title, h3, h4.media-heading')]
        if soup.title is not None:
            texts.append(soup.title.get_text(' ', strip=True))
        for text in texts:
            match = re.search(r'\(((?:19|20)\d{2})\)', text)
            if match:
                return match.group(1)
    except Exception:
        pass
    return ''


def get_series_title_keys(url, title=''):
    """Exact title aliases of a series page: its Hungarian title and the original one (<h6>)."""
    from .film_sites import series_title_keys
    aliases = [title]
    if is_series_url(url):
        body, _final = get(url, headers=_headers())
        soup = BeautifulSoup(body, 'html.parser')
        for node in (soup.select_one('h4.media-heading'), soup.find('h6')):
            if node is not None:
                aliases.append(node.get_text(' ', strip=True))
        og = soup.find('meta', attrs={'property': 'og:title'})
        if og is not None and og.get('content'):
            aliases.append(og['content'])
    keys = set()
    for alias in aliases:
        keys.update(series_title_keys(_base_title(alias)))
    return keys


def get_seasons(series_url):
    if not is_series_url(series_url):
        raise SourceUnavailable('Érvénytelen FILMEZEK sorozat-adatlap')
    body, final = get(series_url, headers=_headers())
    soup = BeautifulSoup(body, 'html.parser')
    seasons = {}
    heading = next((h for h in soup.find_all('h4') if h.get_text(strip=True).casefold().startswith('évad')), None)
    scope = heading.find_parent('div', class_='container') if heading is not None else None
    for anchor in (scope or soup).find_all('a', href=True):
        url = urljoin(final, unescape(anchor['href']))
        if not is_series_url(url):
            continue
        number = _season_of(anchor.get_text(' ', strip=True)) or _season_of(url)
        if number:
            seasons[number] = url
    if not seasons:                                   # single-season page without the switcher
        number = _season_of(series_url) or 1
        seasons[number] = series_url
    return [{'season': number, 'title': '%d. évad' % number, 'url': url} for number, url in sorted(seasons.items())]


def get_episodes(season_url):
    if not is_series_url(season_url):
        raise SourceUnavailable('Érvénytelen FILMEZEK évadoldal')
    body, final = get(season_url, headers=_headers())
    soup = BeautifulSoup(body, 'html.parser')
    season = _season_of(season_url) or 1
    episodes = {}
    for anchor in soup.find_all('a', href=True):
        url = urljoin(final, unescape(anchor['href']))
        match = EPISODE_PATH.match(urlparse(url).path)
        if not match or not _is_filmezek(url, LINK_HOSTS):
            continue
        episodes.setdefault(int(match.group(1)), url)
    return [{'season': season, 'episode': number, 'url': url,
             'title': '%d. évad · %d. rész' % (season, number)} for number, url in sorted(episodes.items())]


def get_episode_sources(episode_url):
    parsed = urlparse(episode_url or '')
    if not _is_filmezek(episode_url, ('online-filmek.app',)) or not EPISODE_PATH.match(parsed.path):
        raise SourceUnavailable('Érvénytelen FILMEZEK epizódlink')
    body, final = get(episode_url, headers=_headers(BASE))
    return parse_link_rows(BeautifulSoup(body, 'html.parser'), final, SERIES_ADAPTER_ID, SITE_NAME, 'se')


adapter = FilmezekAdapter()
