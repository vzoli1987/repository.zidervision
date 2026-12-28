# -*- coding: utf-8 -*-
"""FILM.SRZT.EU filmadapter: Joomla-keresés, filmoldal (/<betű>/<slug>), egyetlen redcat.hu → Videa lejátszólink."""
from __future__ import absolute_import

import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from urllib.parse import urlencode, urljoin, urlparse

from resources.lib.lazy import BeautifulSoup

from .base import Adapter

try:
    import xbmc
except ImportError:       # tesztkörnyezet
    xbmc = None
from .srzt import _clean, _normalized, _original_titles, rows_from_page
from ..net import SourceUnavailable, get

BASE_URL = 'https://film.srzt.eu'
SITE_NAME = 'Film.Sorozat.eu'
ADAPTER_ID = 'srzt_film'
FILM_PATH = re.compile(r'^/[a-z0-9]/[a-z0-9][a-z0-9-]*/?$', re.I)
MAX_DETAIL = 5


def _log(message):
    if xbmc is not None:
        xbmc.log('[plugin.video.flixvision] SRZT FILMEK: %s' % message, xbmc.LOGINFO)


def normalize_title(value):
    """Ugyanaz a szabály, mint az aggregátoré (ékezet, évszám és írásjel nélkül); az import körkörös lenne."""
    text = _normalized(value)
    return ' '.join(re.sub(r'\b(?:19|20)\d{2}\b', ' ', text).split())


def _is_film_site(url):
    parsed = urlparse(url or '')
    return (parsed.scheme == 'https' and (parsed.hostname or '').lower() in ('film.srzt.eu',)
            and not parsed.username and not parsed.password)


def is_film_url(url):
    return _is_film_site(url) and bool(FILM_PATH.match(urlparse(url).path))


def _headers(referer=None):
    return {'Referer': referer or BASE_URL + '/', 'Accept-Language': 'hu-HU,hu;q=0.9,en;q=0.7'}


def parse_search(html, final=BASE_URL + '/'):
    out, seen = [], set()
    soup = BeautifulSoup(html or '', 'html.parser')
    for link in soup.select('dl.search-results dt.result-title a[href]'):
        url = urljoin(final, unescape(link['href'])).split('#')[0].split('?')[0]
        title = _clean(link.get_text(' ', strip=True))
        if title and is_film_url(url) and url not in seen:
            seen.add(url)
            out.append((title, url))
    return out


def parse_detail(html, url):
    soup = BeautifulSoup(html or '', 'html.parser')
    heading = soup.select_one('.entry-header h2') or soup.find('h2')
    title = _clean(heading.get_text(' ', strip=True)) if heading is not None else ''
    year_node = soup.select_one('dd.megjelenes .field-value')
    year = re.search(r'(?:19|20)\d{2}', year_node.get_text() if year_node is not None else '')
    plot_node = soup.select_one('.description article') or soup.select_one('.description')
    poster = ''
    for img in soup.find_all('img', style=True):
        found = re.search(r"url\(\s*['\"]?([^'\")]+)", img.get('style') or '')
        if found and '/images/' in found.group(1) and 'play' not in found.group(1):
            poster = urljoin(url, found.group(1))
            break
    return {'title': title, 'year': year.group(0) if year else '', 'originaltitle': (_original_titles(soup) or [''])[0],
            'plot': _clean(plot_node.get_text(' ', strip=True)) if plot_node is not None else '', 'poster': poster}


class SrztFilmAdapter(Adapter):
    adapter_id = ADAPTER_ID
    name = SITE_NAME

    def _candidates(self, query):
        # A Joomla-kereső a 3 karakternél rövidebb szavakat eldobja (a „Sikoly 7.” így találat nélkül marad):
        # csak a hosszú szavakat küldjük, a pontos címet a címszűrés választja ki.
        words = [w for w in re.findall(r'[^\W_]+', _clean(query)) if len(w) >= 3]
        searchword = ' '.join(words) or _clean(query)
        params = {'searchword': searchword[:120], 'ordering': 'newest', 'searchphrase': 'all', 'limit': '50'}
        body, final = get('%s/component/search/?%s' % (BASE_URL, urlencode(params)), headers=_headers())
        want = normalize_title(query)
        keep = []
        for title, url in parse_search(body, final):
            have = normalize_title(title)
            if want and (have == want or (len(want) >= 4 and len(have) >= 4 and (want in have or have in want))):   # a szövegkeresés a leírásban is talál: címszűrés
                keep.append((title, url))
        _log('keresés „%s” → szó „%s”, %d találat, %d cím egyezik: %s' % (
            query, searchword, len(parse_search(body, final)), len(keep), ', '.join(t for t, _ in keep[:MAX_DETAIL])))
        return keep[:MAX_DETAIL]

    def search(self, query):
        candidates = self._candidates(query)
        if not candidates:
            return []

        def one(item):
            title, url = item
            try:
                body, final = get(url, headers=_headers())
                info = parse_detail(body, final)
            except SourceUnavailable:
                info = {'year': '', 'plot': '', 'poster': ''}
            return {'title': title, 'year': info.get('year', ''), 'url': url, 'poster': info.get('poster', ''),
                    'plot': info.get('plot', ''), 'adapter_id': self.adapter_id, 'adapter_name': self.name}

        with ThreadPoolExecutor(max_workers=len(candidates)) as pool:
            return list(pool.map(one, candidates))

    def sources(self, movie):
        url = movie.get('url', '')
        if not is_film_url(url):
            return []
        body, final = get(url, headers=_headers())
        return rows_from_page(body, final, self.adapter_id, self.name)


adapter = SrztFilmAdapter()
