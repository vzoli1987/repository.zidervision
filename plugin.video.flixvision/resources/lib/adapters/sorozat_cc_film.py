# -*- coding: utf-8 -*-
"""SOROZAT.CC filmadapter: a főoldali Livewire-keresés „Filmek” szekciója, a filmoldal szerverei (selectEmbed)
és a beküldött linkek táblázata (getLinks). A Sorozat.cc sorozatos kódjának munkamenet- és Livewire-segédeit használja."""
from __future__ import absolute_import

import json
import html as _html
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from resources.lib.lazy import BeautifulSoup

from .base import Adapter, alt_title, _fold
from ..net import SourceUnavailable
from . import sorozat_cc as sc

try:
    import xbmc
except ImportError:       # tesztkörnyezet
    xbmc = None

SITE_NAME = 'Sorozat.cc'
ADAPTER_ID = 'sorozat_cc_film'
FILM_PATH = re.compile(r'^/film/\d+/[a-z0-9-]+/?$', re.I)
MAX_CANDIDATES = 4
MAX_LINKS = 40
BAD_FRAME_HOSTS = ('undefined', 'a-ads.com', 'acceptable.a-ads.com', 'facebook.com', 'www.facebook.com')


def _log(message):
    if xbmc is not None:
        xbmc.log('[plugin.video.flixvision] SOROZAT.CC FILMEK: %s' % message, xbmc.LOGINFO)


def is_film_url(url):
    parsed = urlparse(url or '')
    return sc._is_site_url(url) and bool(FILM_PATH.match(parsed.path))


def _title_key(value):
    text = _html.unescape(str(value or ''))
    text = re.sub(r'\b(?:19|20)\d{2}\b', ' ', text)
    return _fold(text)


def parse_film_search(html_text, final_url):
    """A kereső „Filmek” szekciójának kártyái → [{'title','year','url','poster'}]."""
    soup = BeautifulSoup(html_text or '', 'html.parser')
    section = soup.select_one('section.search-mega-section[aria-label="Filmek"]')
    out, seen = [], set()
    if section is None:
        return out
    for anchor in section.select('a[href]'):
        url = sc._internal_url(final_url, anchor.get('href'))
        if not is_film_url(url) or url in seen:
            continue
        node = anchor.select_one('h6')
        title = ' '.join((node.get_text(' ', strip=True) if node else anchor.get_text(' ', strip=True)).split())
        if not title:
            continue
        seen.add(url)
        year = re.search(r'\b(?:19|20)\d{2}\b', anchor.get_text(' ', strip=True))
        image = anchor.select_one('img[src]')
        out.append({'title': title, 'year': year.group(0) if year else '', 'url': url,
                    'poster': sc._internal_or_https_image(image.get('src', '') if image else '')})
    return out


def _snapshot(soup, name):
    for node in soup.select('[wire\\:snapshot]'):
        raw = node.get('wire:snapshot') or ''
        try:
            state = json.loads(_html.unescape(raw))
        except (ValueError, TypeError):
            continue
        if (state.get('memo') or {}).get('name') == name:
            return raw
    return ''


def parse_embed_buttons(soup):
    """[(embed_id, host, quality)] a „Szerver N (host)” gombokból."""
    out, seen = [], set()
    for button in soup.select('button[wire\\:click]'):
        found = re.match(r'^selectEmbed\((\d+)\)$', (button.get('wire:click') or '').strip())
        if not found or found.group(1) in seen:
            continue
        seen.add(found.group(1))
        text = ' '.join(button.get_text(' ', strip=True).split())
        host = re.search(r'\(([^)]+)\)', text)
        rest = re.sub(r'^.*?\)\s*', '', text)
        out.append((int(found.group(1)), (host.group(1) if host else '').strip(), rest.strip()))
    return out


def _frame_url(component_html):
    soup = BeautifulSoup(component_html or '', 'html.parser')
    for frame in soup.select('iframe[src]'):
        src = _html.unescape((frame.get('src') or '').strip())
        parsed = urlparse(src)
        if parsed.scheme == 'https' and parsed.hostname and parsed.hostname.lower() not in BAD_FRAME_HOSTS:
            return src
    return ''


def parse_links_table(component_html):
    """A „Beküldött linkek” táblázata → [{'url','storage','quality','language'}]."""
    soup = BeautifulSoup(component_html or '', 'html.parser')
    out, seen = [], set()
    for row in soup.select('table tbody tr'):
        link = row.select_one('a[href]')
        cells = row.find_all('td')
        url = (link.get('href') or '').strip() if link else ''
        parsed = urlparse(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or url in seen:
            continue
        seen.add(url)
        text = [c.get_text(' ', strip=True) for c in cells]
        out.append({'url': url, 'storage': text[2] if len(text) > 2 else '',
                    'quality': text[3] if len(text) > 3 else '', 'language': text[4] if len(text) > 4 else ''})
        if len(out) >= MAX_LINKS:
            break
    return out


class SorozatCcFilmAdapter(Adapter):
    adapter_id = ADAPTER_ID
    name = SITE_NAME

    def _cards(self, query):
        query = ' '.join(str(query or '').split())
        if len(query) < 2:
            return []
        session = sc._new_session()
        body, final = sc._get_page(session, sc.BASE_URL + '/')
        soup = BeautifulSoup(body, 'html.parser')
        csrf, endpoint = sc._csrf_endpoint(soup, final)
        snapshot = sc._search_snapshot(soup)
        if not snapshot:
            raise SourceUnavailable('Sorozat.cc search component snapshot is missing')
        component = sc._livewire_update(session, endpoint, csrf, snapshot, final, updates={'searchkeyword': query})
        return parse_film_search((component.get('effects') or {}).get('html') or '', final)

    def _pick(self, cards, wanted):
        keys = [k for k in (_title_key(w) for w in wanted) if len(k) >= 2]
        exact = [c for c in cards if _title_key(c['title']) in keys]
        if exact:
            return exact[:MAX_CANDIDATES]
        near = [c for c in cards if any(len(k) >= 4 and (k in _title_key(c['title']) or _title_key(c['title']) in k)
                                        for k in keys)]
        return near[:MAX_CANDIDATES]

    def search(self, query):
        return self.search_with_meta(query, {})

    def search_with_meta(self, query, metadata):
        wanted = [query]
        alt = alt_title(query, metadata)
        if alt:
            wanted.append(alt)
        cards, seen = [], set()
        for term in wanted:
            try:
                for card in self._cards(term):
                    if card['url'] not in seen:
                        seen.add(card['url'])
                        cards.append(card)
            except SourceUnavailable as exc:
                _log('keresés „%s” nem sikerült: %s' % (term, exc))
        picked = self._pick(cards, wanted)
        _log('keresés „%s”%s → %d kártya, %d egyezik' % (query, (' / „%s”' % alt) if alt else '', len(cards), len(picked)))
        return [{'title': c['title'], 'year': c['year'], 'url': c['url'], 'poster': c['poster'], 'plot': '',
                 'adapter_id': self.adapter_id, 'adapter_name': self.name} for c in picked]

    def sources(self, movie):
        url = movie.get('url', '')
        if not is_film_url(url):
            return []
        session = sc._new_session()
        body, final = sc._get_page(session, url)
        soup = BeautifulSoup(body, 'html.parser')
        csrf, endpoint = sc._csrf_endpoint(soup, final)
        embed_snapshot = _snapshot(soup, 'movies.movie-embed')
        links_snapshot = _snapshot(soup, 'movies.movie-links')
        rows, seen = [], set()

        def add(host, storage, quality, language, src):
            if not src or src in seen:
                return
            seen.add(src)
            rows.append({'host': host, 'storage': storage, 'quality': quality, 'language': language,
                         'source_url': src, 'play_url': '', 'adapter_name': self.name, 'adapter_id': self.adapter_id})

        buttons = parse_embed_buttons(soup) if embed_snapshot else []

        def one(item):
            embed_id, host, quality = item
            try:
                comp = sc._livewire_update(session, endpoint, csrf, embed_snapshot, final,
                                           calls=[{'path': '', 'method': 'selectEmbed', 'params': [embed_id]}])
                return item, _frame_url((comp.get('effects') or {}).get('html') or '')
            except SourceUnavailable as exc:
                _log('szerver %s nem sikerült: %s' % (embed_id, exc))
                return item, ''

        if buttons:
            with ThreadPoolExecutor(max_workers=min(4, len(buttons))) as pool:
                for (embed_id, host, quality), src in pool.map(one, buttons):
                    parsed = urlparse(src)
                    add(sc._strip_www((parsed.hostname or host or '').lower()), '', quality, '', src)
        if links_snapshot:
            try:
                comp = sc._livewire_update(session, endpoint, csrf, links_snapshot, final,
                                           calls=[{'path': '', 'method': 'getLinks', 'params': []}])
                for rec in parse_links_table((comp.get('effects') or {}).get('html') or ''):
                    parsed = urlparse(rec['url'])
                    add(rec['storage'] or sc._strip_www((parsed.hostname or '').lower()), rec['storage'],
                        rec['quality'], rec['language'], rec['url'])
            except SourceUnavailable as exc:
                _log('beküldött linkek nem sikerültek: %s' % exc)
        _log('%s → %d forrás (%d szerver)' % (url, len(rows), len(buttons)))
        return rows


adapter = SorozatCcFilmAdapter()
