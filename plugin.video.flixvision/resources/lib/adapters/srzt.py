# -*- coding: utf-8 -*-
"""SRZT.eu (Sorozat.Eu) series adapter.

Felépítés: évad = külön Joomla-oldal (/<sorozat>-<N>-evad), az epizódok ennek az oldalnak a listájában
vannak (/<sorozat>-<N>-evad/<sorozat>-<N>-evad-<NN>-resz). Az epizódoldalon egyetlen külső link van
(redcat.hu/video.php?v=<id>), ez egy sima oldal, amely a tényleges lejátszót (pl. videa.hu) iframe-ben
tölti be. A lejátszó feloldását a ResolveURL végzi; az adapter semmilyen védelmet nem kerül meg.
"""
from __future__ import absolute_import

import re
import unicodedata
from html import unescape
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

from resources.lib.lazy import BeautifulSoup

from .base import canonical_hostname

try:
    import xbmc
except ImportError:       # tesztkörnyezet
    xbmc = None
from ..net import SourceUnavailable, get, get_json

SITE_ID = 'sz'
SITE_NAME = 'Sorozat.eu'
SERIES_ADAPTER_ID = 'srzt_sorozat'
BASE_URL = 'https://srzt.eu'
SITE_HOSTS = ('srzt.eu', 'www.srzt.eu')
SEARCH_PATH = '/component/ajax/'
SEARCH_PARAMS = {'module': 'category_autocomplete', 'method': 'search', 'format': 'json',
                 'parent_id': '19', 'depth': '4'}
MAX_PAGES = 8
MAX_EPISODES = 400
SEASON_PATH = re.compile(r'-(\d+)-evad/?$', re.I)
EPISODE_PATH = re.compile(r'-(\d+)-evad-(\d+)-resz/?$', re.I)
TITLE_SEASON = re.compile(r'\s+(\d+)\.\s*évad\s*$', re.I)
PLAYER_HOSTS = {'videa.hu': 'Videa', 'indavideo.hu': 'Indavideo'}
SKIP_FRAME_HOSTS = ('googletagmanager.com', 'doubleclick.net', 'acscdn.com', 'facebook.com')


def _is_srzt(url):
    parsed = urlparse(url or '')
    return (parsed.scheme == 'https' and (parsed.hostname or '').lower() in SITE_HOSTS
            and not parsed.username and not parsed.password)


def is_season_url(url):
    return _is_srzt(url) and bool(SEASON_PATH.search(urlparse(url).path))


def is_episode_url(url):
    return _is_srzt(url) and bool(EPISODE_PATH.search(urlparse(url).path))


def _headers(referer=None, ajax=False):
    headers = {'Referer': referer or BASE_URL + '/', 'Accept-Language': 'hu-HU,hu;q=0.9,en;q=0.7'}
    if ajax:
        headers['X-Requested-With'] = 'XMLHttpRequest'
        headers['Accept'] = 'application/json, text/plain, */*'
    return headers


def _clean(text):
    return ' '.join(unescape(str(text or '')).split())


def _normalized(value):
    value = unicodedata.normalize('NFKD', _clean(value).casefold())
    value = ''.join(char for char in value if not unicodedata.combining(char))
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', value).split())


def split_title(title):
    """'Minden történetnek két oldala van 1. évad' -> ('Minden történetnek két oldala van', 1)."""
    title = _clean(title)
    match = TITLE_SEASON.search(title)
    if not match:
        return title, 1
    return title[:match.start()].strip(), int(match.group(1))


def _search_raw(query):
    params = dict(SEARCH_PARAMS)
    params['q'] = _clean(query)[:120]
    data, _final = get_json('%s%s?%s' % (BASE_URL, SEARCH_PATH, urlencode(params)),
                            headers=_headers(ajax=True))
    items = data.get('data') if isinstance(data, dict) else None
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        url = urljoin(BASE_URL + '/', str(item.get('url') or ''))
        title = _clean(item.get('title'))
        if title and _is_srzt(url):
            out.append((title, url.split('#')[0].split('?')[0]))
    return out


def search_series(query):
    """A kereső évadokat ad vissza; sorozatonként összevonjuk (az első évad oldala az azonosító)."""
    series = {}
    for title, url in _search_raw(query):
        base, season = split_title(title)
        key = _normalized(base)
        if not key:
            continue
        entry = series.get(key)
        if entry is None or season < entry['_season']:
            series[key] = {'title': base, 'url': url, 'year': '', 'poster': '', 'plot': '',
                           'is_series': True, '_season': season}
    out = []
    for entry in series.values():
        entry.pop('_season', None)
        out.append(entry)
    return out


def _season_page(url):
    if not is_season_url(url):
        raise SourceUnavailable('Érvénytelen SRZT évadoldal')
    return get(url, headers=_headers())


def _page_title(soup):
    heading = soup.find('h1')
    if heading is not None and _clean(heading.get_text(' ', strip=True)):
        return _clean(heading.get_text(' ', strip=True))
    title = soup.find('title')
    return re.sub(r'\s*-\s*Srzt\.?Eu\s*$', '', _clean(title.get_text() if title else ''), flags=re.I)


def _original_titles(soup):
    values = []
    for node in soup.select('dd.eredeti-cim .field-value'):
        text = _clean(node.get_text(' ', strip=True))
        if text and text not in values:
            values.append(text)
    return values


def get_series_title_keys(url, title=''):
    from .film_sites import series_title_keys
    aliases = [title]
    if is_season_url(url):
        body, _final = _season_page(url)
        soup = BeautifulSoup(body, 'html.parser')
        aliases.append(split_title(_page_title(soup))[0])
        aliases.extend(_original_titles(soup))
    keys = set()
    for alias in aliases:
        alias = re.sub(r'\s*\(\s*(?:19|20)\d{2}\s*\)\s*$', '', _clean(alias))
        if alias:
            keys.update(series_title_keys(alias))
    return keys


def get_seasons(series_url):
    body, final = _season_page(series_url)
    soup = BeautifulSoup(body, 'html.parser')
    base, own_season = split_title(_page_title(soup))
    seasons = {own_season: final.split('#')[0].split('?')[0]}
    key = _normalized(base)
    try:
        for title, url in _search_raw(base):
            other_base, number = split_title(title)
            if _normalized(other_base) == key and is_season_url(url):
                seasons.setdefault(number, url)
    except SourceUnavailable:
        pass  # a saját évad így is megjelenik
    return [{'season': number, 'url': url, 'title': '%d. évad' % number}
            for number, url in sorted(seasons.items())]


def _episode_links(soup, final, season_path):
    found = {}
    for anchor in soup.find_all('a', href=True):
        url = urljoin(final, unescape(anchor['href'])).split('#')[0].split('?')[0]
        if not _is_srzt(url):
            continue
        match = EPISODE_PATH.search(urlparse(url).path)
        if match and urlparse(url).path.startswith(season_path.rstrip('/') + '/'):
            found.setdefault((int(match.group(1)), int(match.group(2))), url)
    return found


def get_episodes(season_url):
    body, final = _season_page(season_url)
    season_path = urlparse(final).path
    episodes, visited, queue = {}, set(), [final]
    while queue and len(visited) < MAX_PAGES:
        page_url = queue.pop(0)
        if page_url in visited:
            continue
        visited.add(page_url)
        if page_url != final:
            body, page_final = get(page_url, headers=_headers(final))
        else:
            page_final = final
        soup = BeautifulSoup(body, 'html.parser')
        episodes.update(_episode_links(soup, page_final, season_path))
        for anchor in soup.select('.pagination a[href], ul.pager a[href]'):
            target = urljoin(page_final, unescape(anchor['href'])).split('#')[0]
            if _is_srzt(target) and urlparse(target).path == season_path and target not in visited:
                queue.append(target)
        if len(episodes) >= MAX_EPISODES:
            break
    return [{'season': s, 'episode': e, 'url': url, 'title': '%d. rész' % e}
            for (s, e), url in sorted(episodes.items())][:MAX_EPISODES]


def _language(soup):
    node = soup.select_one('dd.nyelv .field-value')
    text = _clean(node.get_text(' ', strip=True)) if node is not None else ''
    low = _normalized(text)
    if 'szinkron' in low:
        return 'Magyar szinkron'
    if 'felirat' in low:
        return 'Magyar felirat'
    return text or 'HU'


def _player_label(url):
    host = canonical_hostname(url)
    for root, label in PLAYER_HOSTS.items():
        if host == root or host.endswith('.' + root):
            return label
    return host or 'srzt'


def _redcat_id(url):
    """redcat.hu/video.php?v=<videa-azonosító> vagy video2.php?v=<más alakú azonosító, pontokkal>."""
    parsed = urlparse(url or '')
    if (parsed.hostname or '').lower().rstrip('.') not in ('redcat.hu', 'www.redcat.hu'):
        return ''
    if not re.match(r'^/video2?\.php$', parsed.path or ''):
        return ''
    value = (parse_qs(parsed.query).get('v') or [''])[0]
    return value if re.match(r'^[A-Za-z0-9_.-]{6,60}$', value) else ''


def _frame_from_redcat(link, referer):
    """A redcat.hu oldal csak egy iframe-et tartalmaz a tényleges lejátszóval."""
    body, final = get(link, headers=_headers(referer))
    soup = BeautifulSoup(body, 'html.parser')
    for frame in soup.find_all('iframe', src=True):
        target = urljoin(final, unescape(str(frame['src']).strip()))
        parsed = urlparse(target)
        host = (parsed.hostname or '').lower()
        if (parsed.scheme != 'https' or not host or parsed.username or parsed.password
                or host.endswith('redcat.hu') or any(host.endswith(bad) for bad in SKIP_FRAME_HOSTS)):
            continue
        return target
    hosts = sorted({(urlparse(urljoin(final, unescape(str(t.get(a) or '')))).hostname or '')
                    for t, a in [(n, 'src') for n in soup.find_all(['iframe', 'script', 'source', 'video'])]
                    if t.get(a)})
    _log('a redcat-oldalon nincs használható iframe: %s (külső hostok: %s; méret %d)' % (
        link, ', '.join(h for h in hosts if h)[:200] or 'nincs', len(body or '')))
    return ''


def _log(message):
    if xbmc is not None:
        xbmc.log('[plugin.video.flixvision] SRZT: %s' % message, xbmc.LOGINFO)


def _candidate_links(soup, body, final):
    """Minden szóba jöhető lejátszólink: <a href>, <iframe src>, és a nyers HTML-ben (script, data-attribútum) szereplő redcat/videa URL."""
    links = []
    for tag, attr in (('a', 'href'), ('iframe', 'src'), ('iframe', 'data-src'), ('source', 'src')):
        for node in soup.find_all(tag):
            value = str(node.get(attr) or '').strip()
            if value:
                links.append(urljoin(final, unescape(value)))
    raw = unescape(str(body or '')).replace('\\/', '/')
    for found in re.findall(r'(?:https?:)?//(?:www\.)?redcat\.hu/video\.php\?v=[A-Za-z0-9_-]{6,40}', raw):
        links.append(urljoin('https:', found) if found.startswith('//') else found)
    for found in re.findall(r'(?:https?:)?//(?:www\.)?(?:videa|indavideo)\.hu/[^\s"\'<>\\]+', raw):
        links.append(urljoin('https:', found) if found.startswith('//') else found)
    return links


def rows_from_page(body, final, adapter_id, adapter_name):
    """Az epizód-/filmoldal külső lejátszólinkjéből hostsor (redcat.hu → Videa stb.)."""
    soup = BeautifulSoup(body, 'html.parser')
    language = _language(soup)
    rows, seen = [], set()
    candidates = _candidate_links(soup, body, final)
    for link in candidates:
        link = link.strip()
        video_id = _redcat_id(link)
        parsed = urlparse(link)
        host = (parsed.hostname or '').lower()
        embed = ''
        if video_id:
            try:
                embed = _frame_from_redcat(link, final)
            except SourceUnavailable:
                embed = ''
            if not embed and parsed.path.endswith('/video.php'):
                # megfigyelt működés: a video.php azonosítója a videa.hu lejátszóé is (a video2.php-é nem)
                embed = 'https://videa.hu/player?v=%s' % video_id
        elif parsed.scheme == 'https' and any(host == root or host.endswith('.' + root) for root in PLAYER_HOSTS):
            embed = link
        if not embed or embed in seen:
            continue
        seen.add(embed)
        rows.append({'host': _player_label(embed), 'storage': '', 'quality': '', 'language': language,
                     'source_url': embed, 'play_url': '', 'adapter_name': adapter_name,
                     'adapter_id': adapter_id})
    if not rows:
        outside = sorted({(urlparse(l).hostname or '') for l in candidates
                          if urlparse(l).scheme in ('http', 'https') and (urlparse(l).hostname or '') not in SITE_HOSTS + ('film.srzt.eu',)})
        text = _clean(soup.get_text(' ', strip=True))
        _log('nincs lejátszólink: %s (külső hostok: %s; oldalméret %d; szöveg: „%s”)' % (
            final, ', '.join(outside[:8]) or 'nincs', len(body or ''), text[:120]))
    return rows


def get_episode_sources(episode_url):
    if not is_episode_url(episode_url):
        raise SourceUnavailable('Érvénytelen SRZT epizódlink')
    body, final = get(episode_url, headers=_headers())
    rows = rows_from_page(body, final, SERIES_ADAPTER_ID, SITE_NAME)
    if not rows:
        raise SourceUnavailable('az SRZT epizódoldalon nincs ismert lejátszólink')
    return rows
