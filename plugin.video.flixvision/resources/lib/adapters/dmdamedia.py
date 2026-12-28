# -*- coding: utf-8 -*-
"""DmdaMedia.hu public catalog and provider adapter.

This adapter deliberately avoids the legacy Kodi framework and login/cookie flow.
Only public pages are read. Outbound player links are opt-in, and provider/iframe
URLs are restricted to the expected site or the selected known player family.
"""
from __future__ import absolute_import

import re
import unicodedata
from html import unescape
from urllib.parse import urljoin, urlparse

from resources.lib.lazy import BeautifulSoup

from .base import Adapter, canonical_hostname
from ..net import SourceUnavailable, get, post_form, text_only

SITE_ID = 'dm'
ADAPTER_ID = 'dmdamedia'
SITE_NAME = 'DmdaMedia.hu'
BASE_URL = 'https://dmdamedia.hu'
SITE_HOSTS = ('dmdamedia.hu', 'www.dmdamedia.hu')
SEARCH_URL = BASE_URL + '/search'
MAX_SEARCH_CARDS = 20
MAX_DETAIL_CHECKS = 8
MAX_EPISODES = 250

# We only expose the provider families used by the legacy adapter and do not
# follow arbitrary links embedded in the page (e.g. ads or the EGYÉB button).
PLAYER_ROOTS = {
    'filemoon': ('filemoon.sx', 'filemoon.to', 'filemoon.in'),
    'streamwish': ('streamwish.to', 'streamwish.com'),
    'embedwish': ('embedwish.com', 'embedwish.net'),
    'voe': ('voe.sx',),
}
# A Filemoon/Voe gyakran cserél domaint (a Filemoon ma már Byse-tükrökön fut), ezért a gomb
# felirata dönt a családról; az iframe-et csak a lejátszóblokkból fogadjuk el (lásd lent).
PLAYER_BLOCK_SELECTORS = ('.video-wrapper iframe[src]', '#lejatszo iframe[src]', '.player-container iframe[src]')


def _site_host(host):
    host = (host or '').lower().rstrip('.')
    return host in SITE_HOSTS


def _internal_url(base_url, href):
    target = urljoin(base_url, unescape(str(href or '')).strip())
    parsed = urlparse(target)
    if parsed.scheme != 'https' or not _site_host(parsed.hostname):
        return ''
    if parsed.username or parsed.password:
        return ''
    return target


def _canonical_url(url):
    """Az oldal saját linkjei /<sorozat>/<N>.evad/<M>.resz alakúak; a „sorozat-<név>” előtagos
    cím nem ad lejátszólistát, ezért az első útvonalszakaszról levesszük az előtagot."""
    parsed = urlparse(str(url or ''))
    parts = parsed.path.split('/')
    if len(parts) > 1 and re.match(r'^(?:sorozat|film)-.+', parts[1], re.I):
        parts[1] = re.sub(r'^(?:sorozat|film)-', '', parts[1], flags=re.I)
        return parsed._replace(path='/'.join(parts)).geturl()
    return str(url or '')


def _url_variants(url):
    canonical = _canonical_url(url)
    return [canonical] if canonical == url else [canonical, url]


def _normalized(value):
    value = unicodedata.normalize('NFKD', unescape(str(value or '')).casefold())
    value = ''.join(char for char in value if not unicodedata.combining(char))
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', value).split())


def _imdb_id(value):
    match = re.search(r'\b(tt\d{7,10})\b', str(value or ''), re.I)
    return match.group(1).lower() if match else ''


def extract_imdb_id(html):
    soup = BeautifulSoup(html or '', 'html.parser')
    for anchor in soup.find_all('a', href=True):
        href = unescape(str(anchor.get('href') or ''))
        if re.search(r'(?:^|\.)imdb\.com(?:/|$)', urlparse(href).netloc, re.I):
            match = re.search(r'/title/(tt\d{7,10})(?:/|\?|$)', urlparse(href).path, re.I)
            if match:
                return match.group(1).lower()
    return ''


def _kind_matches(badge_text, kind):
    badge = _normalized(badge_text)
    if kind == 'series':
        return 'sorozat' in badge or badge in ('tv', 'series')
    return badge in ('film', 'movie', 'filmek') or ('film' in badge and 'sorozat' not in badge)


def _year_from(text):
    match = re.search(r'(?<!\d)((?:19|20)\d{2})(?!\d)', str(text or ''))
    return match.group(1) if match else ''


def _image_url(img, base_url):
    if img is None:
        return ''
    for attr in ('data-lazy-src', 'data-src', 'data-original', 'src'):
        value = img.get(attr)
        if value and not str(value).startswith('data:'):
            return urljoin(base_url, unescape(str(value).strip()))
    return ''


def parse_search_results(html, base_url=BASE_URL, kind='movies'):
    """Parse public DmdaMedia search cards and keep the requested Film/Sorozat badge."""
    if kind not in ('movies', 'series'):
        raise ValueError('Unknown DmdaMedia catalog kind: %s' % kind)
    soup = BeautifulSoup(html or '', 'html.parser')
    grid = soup.select_one('.center .movie-grid') or soup.select_one('.movie-grid')
    if grid is None:
        return []
    records, seen = [], set()
    for anchor in grid.find_all('a', href=True):
        url = _internal_url(base_url, anchor.get('href'))
        if not url or url in seen:
            continue
        badge = anchor.select_one('.badge-type') or anchor.find(class_=re.compile(r'badge-type', re.I))
        if not _kind_matches(badge.get_text(' ', strip=True) if badge else '', kind):
            continue
        card_info = anchor.select_one('.card-info') or anchor
        title_node = card_info.select_one('h3.card-title, .card-title, h3, h2')
        title = ' '.join(text_only(title_node.get_text(' ', strip=True) if title_node else '').split())
        if len(title) < 2:
            continue
        seen.add(url)
        card_text = anchor.get_text(' ', strip=True)
        records.append({
            'site_id': SITE_ID,
            'adapter_id': ADAPTER_ID,
            'adapter_name': SITE_NAME,
            'title': title,
            'year': _year_from(card_text),
            'url': url,
            'poster': _image_url(anchor.find('img'), base_url),
            'plot': '',
            'is_series': kind == 'series',
        })
        if len(records) >= MAX_SEARCH_CARDS:
            break
    return records


def _get_page(url):
    if not _internal_url(BASE_URL + '/', url):
        raise SourceUnavailable('DmdaMedia URL is outside the configured HTTPS site')
    body, final_url = get(
        url, headers={'Referer': BASE_URL + '/'}, timeout=20,
        allowed_redirect_hosts=SITE_HOSTS
    )
    if not _internal_url(BASE_URL + '/', final_url):
        raise SourceUnavailable('DmdaMedia redirect left the configured site')
    return body, final_url


def _search_cards(query, kind):
    query = ' '.join(str(query or '').split())[:120]
    if not query:
        return []
    body, final_url = post_form(
        SEARCH_URL, {'search': query},
        headers={'Referer': BASE_URL + '/', 'Origin': BASE_URL},
        timeout=20, allowed_redirect_hosts=SITE_HOSTS
    )
    if not _internal_url(BASE_URL + '/', final_url):
        raise SourceUnavailable('DmdaMedia search redirected outside the configured site')
    return parse_search_results(body, final_url, kind)


def _detail_record(card, kind):
    body, final_url = _get_page(card.get('url') or '')
    imdb_id = extract_imdb_id(body)
    if not imdb_id:
        return None
    soup = BeautifulSoup(body, 'html.parser')
    title_node = soup.select_one('.hero-info h1, h1')
    title = ' '.join(text_only(title_node.get_text(' ', strip=True) if title_node else card.get('title', '')).split())
    page_text = soup.get_text(' ', strip=True)
    year = _year_from(page_text) or card.get('year', '')
    plot_node = soup.select_one('.hero-info .description, .hero-info .plot, .description, .plot')
    plot = ' '.join(text_only(plot_node.get_text(' ', strip=True) if plot_node else '').split())
    if len(plot) > 600:
        plot = plot[:597].rstrip() + '...'
    poster = card.get('poster') or ''
    if not poster:
        poster = _image_url(soup.select_one('.hero-info img, .poster img, img'), final_url)
    return dict(card, title=title or card.get('title', ''), year=year,
                url=final_url, poster=poster, plot=plot, imdb_id=imdb_id,
                is_series=kind == 'series')


def search_kind(query, kind='series'):
    """Search and IMDb-verify public DmdaMedia detail pages for one media kind."""
    records = []
    for card in _search_cards(query, kind)[:MAX_DETAIL_CHECKS]:
        try:
            record = _detail_record(card, kind)
        except SourceUnavailable:
            continue
        if record:
            records.append(record)
    return records


def _same_player_family(host, provider_name):
    provider = _normalized(provider_name)
    family = next((key for key in PLAYER_ROOTS if key in provider), '')
    if not family:
        return False
    host = (host or '').lower().rstrip('.')
    return any(host == root or host.endswith('.' + root) for root in PLAYER_ROOTS[family])


def _provider_rows(html, page_url):
    soup = BeautifulSoup(html or '', 'html.parser')
    provider_list = soup.select_one('.provider-list')
    if provider_list is None:
        return []
    rows, seen = [], set()
    for anchor in provider_list.select('a.provider-btn[href], a[class*="provider-btn"][href]'):
        label = ' '.join(text_only(anchor.get_text(' ', strip=True)).split())
        normalized = _normalized(label)
        if not label or any(word in normalized for word in ('egyeb', 'bekuldes')):
            continue
        family = next((key for key in PLAYER_ROOTS if key in normalized), '')
        if not family:
            continue
        source_page_url = _internal_url(page_url, anchor.get('href'))
        if not source_page_url or source_page_url in seen:
            continue
        seen.add(source_page_url)
        rows.append({
            'host': label,
            'quality': 'SD',
            'language': 'HU',
            'source_url': '',
            'source_page_url': source_page_url,
            'parent_resolve_only': True,
            'play_url': '',
            'adapter_name': SITE_NAME,
            'adapter_id': ADAPTER_ID,
            'provider_family': family,
        })
    return rows


def _external_players_enabled():
    """A DmdaMedia külső lejátszói mindig be vannak kapcsolva (nincs hozzá beállítás)."""
    return True


def get_episode_sources(episode_url):
    if not _external_players_enabled():
        return []
    last_error = None
    for variant in _url_variants(episode_url):
        try:
            body, final_url = _get_page(variant)
        except SourceUnavailable as exc:
            last_error = exc
            continue
        rows = _provider_rows(body, final_url)
        if rows:
            return rows
        last_error = SourceUnavailable('az oldalon nincs ismert lejátszó (Filemoon, Voe, Streamwish)')
    if last_error is not None:
        raise last_error
    return []


def _extract_direct_player(body, source):
    soup = BeautifulSoup(body or '', 'html.parser')
    provider_family = source.get('provider_family') or ''
    if provider_family not in PLAYER_ROOTS:
        provider_family = next((key for key in PLAYER_ROOTS if key in _normalized(source.get('host', ''))), '')
    if not provider_family:
        return ''
    seen_frames, frames = set(), []
    for selector in PLAYER_BLOCK_SELECTORS:
        for iframe in soup.select(selector):
            if id(iframe) not in seen_frames:
                seen_frames.add(id(iframe))
                frames.append(iframe)
    for iframe in frames:
        raw = unescape(str(iframe.get('src') or '')).strip()
        target = urljoin(source.get('source_page_url') or BASE_URL + '/', raw)
        parsed = urlparse(target)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
            continue
        # Never chase a DmdaMedia /player redirect: it may be an ad or a cross-host hop.
        if _site_host(parsed.hostname):
            continue
        parent_url = source.get('source_page_url') or ''
        if provider_family in ('streamwish', 'filemoon', 'embedwish') and parent_url:
            return '%s$$%s' % (target, parent_url)
        return target
    return ''


class DmdamediaAdapter(Adapter):
    adapter_id = ADAPTER_ID
    name = SITE_NAME

    def search(self, query):
        # hosts.add_adapter_hosts calls search_with_meta so an IMDb number is
        # required; this public-contract fallback intentionally returns none.
        return self.search_with_meta(query, {})

    def search_with_meta(self, query, metadata):
        if not _external_players_enabled():
            return []
        metadata = metadata if isinstance(metadata, dict) else {}
        expected_imdb = _imdb_id(metadata.get('imdbnumber') or metadata.get('imdb_id'))
        if not expected_imdb:
            return []
        queries = [query]
        original = str(metadata.get('originaltitle') or '').strip()
        if original and _normalized(original) != _normalized(query):
            queries.append(original)
        wanted_title_keys = {_normalized(query)}
        if original:
            wanted_title_keys.add(_normalized(original))
        output, seen = [], set()
        for search_query in queries:
            try:
                candidates = _search_cards(search_query, 'movies')
            except SourceUnavailable:
                continue
            for card in candidates[:MAX_DETAIL_CHECKS]:
                if _normalized(card.get('title')) not in wanted_title_keys:
                    continue
                try:
                    record = _detail_record(card, 'movies')
                except SourceUnavailable:
                    continue
                if not record or record.get('imdb_id') != expected_imdb:
                    continue
                expected_year = _year_from(metadata.get('year'))
                record_year = _year_from(record.get('year'))
                if expected_year and record_year and abs(int(expected_year) - int(record_year)) > 1:
                    continue
                if record['url'] not in seen:
                    record.update(adapter_id=self.adapter_id, adapter_name=self.name)
                    output.append(record)
                    seen.add(record['url'])
            if output:
                break
        return output

    def search_series(self, query):
        return search_kind(query, 'series')

    def get_episode_sources(self, episode_url):
        return get_episode_sources(episode_url)

    def get_series_title_keys(self, page_url, fallback_title=''):
        body, _final_url = _get_page(page_url)
        soup = BeautifulSoup(body or '', 'html.parser')
        aliases = [fallback_title]
        heading = soup.select_one('.hero-info h1, h1')
        if heading:
            aliases.append(heading.get_text(' ', strip=True))
        if soup.title:
            aliases.append(soup.title.get_text(' ', strip=True))
        for meta in soup.find_all('meta'):
            if meta.get('property') in ('og:title', 'og:description') or meta.get('name') in ('description', 'twitter:title'):
                content = str(meta.get('content') or '')
                if content:
                    aliases.append(content)
                    aliases.extend(re.findall(r'\(([^()]{2,100})\)', content))
        text = soup.get_text(' ', strip=True)
        original = re.search(r'(?:eredeti\s+c[ií]me|original\s+title)\s*:?\s*([^<;(]{2,100})', text, re.I)
        if original:
            aliases.append(original.group(1).strip())
        keys = set()
        for alias in aliases:
            key = _normalized(alias)
            if len(key) >= 3:
                keys.add(key)
        return keys

    def get_seasons(self, series_url):
        body, final_url = _get_page(series_url)
        soup = BeautifulSoup(body or '', 'html.parser')
        seasons, seen = [], set()
        for anchor in soup.find_all('a', href=True):
            href = str(anchor.get('href') or '')
            target = _internal_url(final_url, href)
            if not target:
                continue
            target = target.split('#', 1)[0].split('?', 1)[0]
            path = urlparse(target).path
            if re.search(r'\.resz(?:/|$)', path, re.I):
                continue
            match = re.search(r'/(\d+)\.evad(?:/|$)', path, re.I)
            if not match:
                continue
            number = int(match.group(1))
            if number in seen:
                continue
            seen.add(number)
            title = ' '.join(text_only(anchor.get_text(' ', strip=True)).split())
            if not title or 'provider-btn' in (anchor.get('class') or []) or not re.search(r'\d', title):
                title = '%d. évad' % number
            seasons.append({'season': number, 'title': title, 'url': target})
        seasons.sort(key=lambda item: item['season'])
        if seasons:
            return seasons
        # Some DmdaMedia detail pages link directly to episode routes; derive the
        # visible season folders from those safe same-site episode URLs.
        series_path = re.sub(r'/\d+\.evad(?:/\d+\.resz)?/?$', '', urlparse(final_url).path, flags=re.I)
        for anchor in soup.find_all('a', href=True):
            target = _internal_url(final_url, anchor.get('href'))
            if not target:
                continue
            match = re.search(r'/(\d+)\.evad/(\d+)\.resz(?:/|$)', urlparse(target).path, re.I)
            if not match or int(match.group(1)) in seen:
                continue
            number = int(match.group(1))
            seen.add(number)
            season_url = _internal_url(final_url, '%s/%d.evad' % (series_path.rstrip('/'), number))
            if season_url:
                seasons.append({'season': number, 'title': '%d. évad' % number, 'url': season_url})
        seasons.sort(key=lambda item: item['season'])
        return seasons

    def get_episodes(self, season_url):
        body, final_url = _get_page(season_url)
        soup = BeautifulSoup(body or '', 'html.parser')
        season_match = re.search(r'/(\d+)\.evad(?:/|$)', urlparse(final_url).path, re.I)
        wanted_season = int(season_match.group(1)) if season_match else None
        episodes, seen = [], set()
        nav_classes = {'random-btn', 'btn-random', 'nav-btn', 'u-btn', 'hero-actions'}
        anchors = [a for a in soup.find_all('a', href=True)
                   if not nav_classes.intersection(a.get('class') or [])]
        listed = [a for a in anchors if 'episode-btn' in (a.get('class') or [])]
        for anchor in (listed or anchors):
            target = _internal_url(final_url, anchor.get('href'))
            if not target:
                continue
            target = target.split('#', 1)[0].split('?', 1)[0]
            path = urlparse(target).path
            match = re.search(r'/(\d+)\.evad/(\d+)\.resz(?:/|$)', path, re.I)
            if not match:
                continue
            season_number, episode_number = int(match.group(1)), int(match.group(2))
            if wanted_season is not None and season_number != wanted_season:
                continue
            if target in seen:
                continue
            target = _canonical_url(target)
            if target in seen:
                continue
            seen.add(target)
            label = ' '.join(text_only(anchor.get_text(' ', strip=True)).split())
            label = re.sub(r'\s+\.', '.', label)
            if not label or _normalized(label) in ('resz', 'episode', 'random', 'kovetkezo', 'elozo'):
                label = '%d. évad · %d. rész' % (season_number, episode_number)
            episodes.append({'season': season_number, 'episode': episode_number,
                             'title': label, 'url': target})
            if len(episodes) >= MAX_EPISODES:
                break
        episodes.sort(key=lambda item: (item['season'], item['episode']))
        return episodes

    def episode_url(self, series_url, season, episode):
        try:
            season_number = int(season)
            episode_number = int(episode)
        except (TypeError, ValueError):
            return ''
        if season_number < 0 or episode_number < 0:
            return ''
        base = _internal_url(BASE_URL + '/', series_url)
        if not base:
            return ''
        base_path = re.sub(r'/\d+\.evad(?:/\d+\.resz)?/?$', '', urlparse(base).path, flags=re.I).rstrip('/')
        target = urljoin(BASE_URL + '/', '%s/%d.evad/%d.resz' % (base_path.lstrip('/'), season_number, episode_number))
        return _internal_url(BASE_URL + '/', target)

    def sources(self, movie):
        if not _external_players_enabled():
            return []
        page_url = movie.get('url') or ''
        body, final_url = _get_page(page_url)
        return _provider_rows(body, final_url)

    def resolve_source_url(self, source):
        if not _external_players_enabled():
            raise SourceUnavailable('DmdaMedia külső lejátszóforrásai ki vannak kapcsolva a beállításokban')
        page_url = _internal_url(BASE_URL + '/', source.get('source_page_url') or '')
        if not page_url:
            raise SourceUnavailable('Invalid DmdaMedia provider page')
        body, final_url = _get_page(page_url)
        source = dict(source)
        source['source_page_url'] = final_url
        target = _extract_direct_player(body, source)
        if not target:
            raise SourceUnavailable('A kiválasztott DmdaMedia provider nem adott biztonságosan ellenőrizhető lejátszó-iframe-et')
        return target


adapter = DmdamediaAdapter()
