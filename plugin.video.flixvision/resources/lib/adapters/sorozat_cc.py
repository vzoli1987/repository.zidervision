# -*- coding: utf-8 -*-
"""Public Sorozat.cc series search and episode-link adapter.

The canonical series catalog remains Mafab. This module only searches Sorozat.cc
for exact supplemental title matches and returns the public episode embeds to the
add-on's existing resolver; it does not automate login or bypass host protections.
"""
from __future__ import absolute_import

import html
import json
import re
from urllib.parse import urljoin, urlparse

from resources.lib.lazy import requests
from resources.lib.lazy import BeautifulSoup

from ..net import CHALLENGE_MARKERS, SourceUnavailable
from .film_sites import series_title_keys

SITE_ID = 'sc'
ADAPTER_ID = 'sorozat_cc'
SITE_NAME = 'Sorozat.cc'
BASE_URL = 'https://sorozat.cc'
TIMEOUT = 16
MAX_SEARCH_RESULTS = 30
MAX_SEASONS = 20
MAX_EPISODES = 400


def _strip_www(host):
    return host[4:] if host.startswith('www.') else host


def _is_site_url(url):
    parsed = urlparse(str(url or ''))
    return parsed.scheme == 'https' and (parsed.hostname or '').lower() in ('sorozat.cc', 'www.sorozat.cc')


def _internal_url(base_url, href):
    target = urljoin(base_url, str(href or '').strip())
    return target if _is_site_url(target) else ''


def _new_session():
    session = requests.Session()
    session.headers.update({
        'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                       '(KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36'),
        'Accept': '*/*',
        'Accept-Language': 'hu',
        'Origin': BASE_URL,
        'Referer': BASE_URL + '/filmek',
        'X-Livewire': '',
    })
    return session


def _checked_body(response, requested_url):
    response.raise_for_status()
    final_url = getattr(response, 'url', '') or requested_url
    if not _is_site_url(final_url):
        raise SourceUnavailable('Sorozat.cc redirected outside its own domain')
    body = response.text or ''
    if any(marker.lower() in body.lower() for marker in CHALLENGE_MARKERS):
        raise SourceUnavailable('Verification page returned; not bypassed')
    return body, final_url


def _get_page(session, url):
    if not _is_site_url(url):
        raise SourceUnavailable('Refusing a non-Sorozat.cc URL')
    try:
        response = session.get(url, timeout=TIMEOUT, allow_redirects=True)
        return _checked_body(response, url)
    except requests.RequestException as exc:
        raise SourceUnavailable(str(exc))


def _csrf_endpoint(soup, page_url):
    node = soup.select_one('script[data-csrf][data-update-uri]')
    meta = soup.select_one('meta[name="csrf-token"][content]')
    csrf = ((node.get('data-csrf') if node else '') or
            (meta.get('content') if meta else '') or '').strip()
    endpoint = _internal_url(page_url, node.get('data-update-uri')) if node else ''
    if not endpoint:
        endpoint = _internal_url(page_url, '/livewire/update')
    if not csrf or not endpoint or urlparse(endpoint).path != '/livewire/update':
        raise SourceUnavailable('Unexpected Sorozat.cc Livewire endpoint')
    return csrf, endpoint


def _livewire_update(session, endpoint, csrf, snapshot, referer, updates=None, calls=None):
    payload = {
        '_token': csrf,
        'components': [{
            'snapshot': snapshot,
            'updates': updates or {},
            'calls': calls or [],
        }],
    }
    headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'X-Livewire': '',
        'Origin': BASE_URL,
        'Referer': referer,
    }
    try:
        response = session.post(endpoint, json=payload, headers=headers, timeout=TIMEOUT)
        body, final_url = _checked_body(response, endpoint)
    except requests.RequestException as exc:
        raise SourceUnavailable(str(exc))
    if urlparse(final_url).path != '/livewire/update':
        raise SourceUnavailable('Unexpected Livewire response URL')
    try:
        data = json.loads(body)
        component = data['components'][0]
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        raise SourceUnavailable('Invalid Sorozat.cc Livewire response: %s' % exc)
    if not isinstance(component, dict):
        raise SourceUnavailable('Invalid Sorozat.cc Livewire component')
    return component


def _search_snapshot(soup):
    for node in soup.select('[wire\\:snapshot]'):
        snapshot = node.get('wire:snapshot') or ''
        try:
            state = json.loads(snapshot)
        except (ValueError, TypeError):
            continue
        if isinstance(state, dict) and 'searchkeyword' in (state.get('data') or {}):
            return snapshot
    return ''


def search_series(query):
    """Search the site's public Livewire series section and return normalized cards."""
    query = ' '.join(str(query or '').split())
    if len(query) < 2:
        return []
    session = _new_session()
    home_url = BASE_URL + '/'
    body, final_url = _get_page(session, home_url)
    soup = BeautifulSoup(body, 'html.parser')
    csrf, endpoint = _csrf_endpoint(soup, final_url)
    snapshot = _search_snapshot(soup)
    if not snapshot:
        raise SourceUnavailable('Sorozat.cc search component snapshot is missing')
    component = _livewire_update(
        session, endpoint, csrf, snapshot, final_url,
        updates={'searchkeyword': query},
    )
    html = (component.get('effects') or {}).get('html') or ''
    results_soup = BeautifulSoup(html, 'html.parser')
    section = results_soup.select_one('section.search-mega-section[aria-label="Sorozatok"]')
    if section is None:
        return []

    output, seen = [], set()
    for anchor in section.select('a[href]'):
        url = _internal_url(final_url, anchor.get('href'))
        title_node = anchor.select_one('h6')
        title = ' '.join((title_node.get_text(' ', strip=True) if title_node else
                          anchor.get_text(' ', strip=True)).split())
        if not url or not title or url in seen:
            continue
        seen.add(url)
        year_text = anchor.select_one('p')
        year_match = re.search(r'\b(?:19|20)\d{2}\b', year_text.get_text(' ', strip=True) if year_text else '')
        image = anchor.select_one('img[src]')
        output.append({
            'title': title,
            'year': year_match.group(0) if year_match else '',
            'url': url,
            'poster': _internal_or_https_image(image.get('src', '') if image else ''),
            'plot': '',
            'is_series': True,
        })
        if len(output) >= MAX_SEARCH_RESULTS:
            break
    return output


def _internal_or_https_image(value):
    value = str(value or '').strip()
    if value.startswith('//'):
        value = 'https:' + value
    parsed = urlparse(value)
    if parsed.scheme != 'https' or not parsed.hostname:
        return ''
    return value


def get_series_title_keys(url, title=''):
    """Return page aliases, including the explicit 'Eredeti cím' metadata."""
    if not _is_site_url(url):
        return set()
    session = _new_session()
    body, _ = _get_page(session, url)
    soup = BeautifulSoup(body, 'html.parser')
    keys = series_title_keys(title, body)
    for row in soup.select('.mv-meta-row, .mv-info-item'):
        label = row.select_one('.mv-meta-label, .mv-info-label')
        value = row.select_one('.mv-meta-val, .mv-info-value')
        if not label or not value:
            continue
        label_text = ' '.join(label.get_text(' ', strip=True).casefold().split())
        if 'eredeti cím' in label_text or 'original title' in label_text:
            keys.update(series_title_keys(value.get_text(' ', strip=True)))
    return keys


def _season_number(url):
    match = re.search(r'/evad/(\d+)/?$', urlparse(url).path, re.I)
    return int(match.group(1)) if match else 0


def _season_urls(soup, page_url):
    current = _season_number(page_url)
    if current:
        return [(current, page_url)]
    seasons = {}
    for anchor in soup.select('a[href*="/evad/"]'):
        url = _internal_url(page_url, anchor.get('href'))
        number = _season_number(url) if url else 0
        if number and number not in seasons:
            seasons[number] = url
        if len(seasons) >= MAX_SEASONS:
            break
    return sorted(seasons.items())


def get_seasons(series_url):
    """Return the public season folders for one Sorozat.cc series page."""
    if not _is_site_url(series_url):
        raise SourceUnavailable('Refusing a non-Sorozat.cc series URL')
    session = _new_session()
    body, final_url = _get_page(session, series_url)
    soup = BeautifulSoup(body, 'html.parser')
    return [{'season': number, 'title': '%d. évad' % number, 'url': url}
            for number, url in _season_urls(soup, final_url)]


def _call_arguments(value, method):
    match = re.fullmatch(r'\s*%s\s*\(([^)]*)\)\s*' % re.escape(method), str(value or ''))
    if not match:
        return []
    args = [item.strip() for item in match.group(1).split(',')]
    if not args or any(not re.fullmatch(r'\d+', item) for item in args):
        return []
    return args


def _component_snapshot_for(node):
    parent = node
    while parent is not None:
        snapshot = parent.get('wire:snapshot') if hasattr(parent, 'get') else None
        if snapshot:
            try:
                state = json.loads(html.unescape(snapshot))
            except (ValueError, TypeError):
                return ''
            if isinstance(state, dict) and state.get('memo', {}).get('id'):
                return snapshot
            return ''
        parent = getattr(parent, 'parent', None)
    return ''


def _episode_component_snapshot(soup, fallback_node=None):
    """Prefer the exact Livewire component used by Sorozat.cc's source addon."""
    for node in soup.select('[wire\\:snapshot]'):
        raw = node.get('wire:snapshot') or ''
        try:
            state = json.loads(html.unescape(raw))
        except (ValueError, TypeError):
            continue
        memo = state.get('memo') or {}
        if memo.get('name') == 'series.episode-links':
            return raw
    return _component_snapshot_for(fallback_node) if fallback_node is not None else ''


def _real_overview(text):
    """Az oldal „Nincs leírás.” helykitöltőjét nem tekintjük leírásnak."""
    text = ' '.join(str(text or '').split())
    return '' if re.match(r'^nincs\s+le[ií]r[aá]s\.?$', text, re.I) else text


def _parse_season_episodes(body, season_url, season_number):
    soup = BeautifulSoup(body, 'html.parser')
    output = []
    for row in soup.select('tr[id^="episode-"]'):
        buttons = row.select('button[wire\\:click]')
        link_button = next((item for item in buttons
                            if len(_call_arguments(item.get('wire:click'), 'getLinks')) == 3), None)
        iframe_button = next((item for item in buttons
                              if len(_call_arguments(item.get('wire:click'), 'setIframeUrl')) == 2), None)
        # Match the original addon: use getLinks when available; otherwise use iframe.
        mode, button = ('getlinks', link_button) if link_button else ('iframe', iframe_button)
        if button is None:
            continue
        params = _call_arguments(button.get('wire:click'), 'getLinks' if mode == 'getlinks' else 'setIframeUrl')
        snapshot = _episode_component_snapshot(soup, button)
        if not snapshot:
            continue
        cells = row.find_all('td')
        original_title = cells[2].get_text(' ', strip=True) if len(cells) > 2 else ''
        part = cells[3].get_text(' ', strip=True) if len(cells) > 3 else ''
        display_title = ' - '.join(value for value in (part, original_title) if value)
        episode_number_match = re.search(r'\d+', part)
        episode_number = int(episode_number_match.group(0)) if episode_number_match else int(params[0])
        if not display_title:
            display_title = '%d. évad · %d. rész' % (season_number, episode_number)
        item = {
            'title': display_title,
            'season': season_number,
            'episode': episode_number,
            'season_url': season_url,
            'mode': mode,
            'episode_id': params[1] if mode == 'getlinks' else params[0],
            'episode_title': original_title,
            'part': part,
            'overview': _real_overview(cells[5].get_text(' ', strip=True) if len(cells) > 5 else ''),
            'duration': cells[6].get_text(' ', strip=True) if len(cells) > 6 else '',
            'thumb': (row.select_one('img').get('src', '') if row.select_one('img') else ''),
        }
        if mode == 'getlinks':
            item['link_params'] = params
            item['series_id'] = params[2]
        else:
            item['iframe_params'] = params
            item['embed_id'] = params[1]
        output.append(item)
        if len(output) >= MAX_EPISODES:
            break
    return output


def get_episodes(series_or_season_url, progress_callback=None):
    """Flatten visible public seasons to a single episode list; link extraction is deferred to click."""
    if not _is_site_url(series_or_season_url):
        raise SourceUnavailable('Refusing a non-Sorozat.cc series URL')
    session = _new_session()
    body, final_url = _get_page(session, series_or_season_url)
    soup = BeautifulSoup(body, 'html.parser')
    seasons = _season_urls(soup, final_url)
    if not seasons:
        return []
    output = []
    total = len(seasons)
    for index, (number, season_url) in enumerate(seasons, 1):
        season_body = body if season_url.rstrip('/') == final_url.rstrip('/') else _get_page(session, season_url)[0]
        season_episodes = _parse_season_episodes(season_body, season_url, number)
        output.extend(season_episodes)
        if progress_callback:
            progress_callback(20 + int(70 * index / total),
                              'Sorozat.cc · %d. évad epizódlistája: %d rész' %
                              (number, len(season_episodes)))
        if len(output) >= MAX_EPISODES:
            break
    return output[:MAX_EPISODES]


def _source_records(value):
    """Match the source addon's link+storage records without losing server labels."""
    output = []
    if isinstance(value, dict):
        link = value.get('link')
        if isinstance(link, str) and link.strip() and value.get('storage'):
            output.append({
                'url': link.strip(),
                'storage': str(value.get('storage') or '').strip(),
                'quality': str(value.get('quality') or '').strip(),
                'language': str(value.get('language') or '').strip(),
            })
        else:
            for child in value.values():
                output.extend(_source_records(child))
    elif isinstance(value, (list, tuple)):
        for child in value:
            output.extend(_source_records(child))
    return output


def _parse_link_params(params):
    if isinstance(params, str):
        parts = params.split(',')
    elif isinstance(params, (list, tuple)):
        parts = list(params)
    else:
        return []
    if len(parts) != 3 or any(not re.fullmatch(r'\d+', str(item).strip()) for item in parts):
        return []
    return [str(item).strip() for item in parts]


def _parse_iframe_params(params):
    if isinstance(params, str):
        parts = params.split(',')
    elif isinstance(params, (list, tuple)):
        parts = list(params)
    else:
        return []
    if len(parts) != 2 or any(not re.fullmatch(r'\d+', str(item).strip()) for item in parts):
        return []
    return [str(item).strip() for item in parts]


def get_episode_sources(season_url, link_params, mode='getlinks'):
    """List the original addon's getLinks providers or its iframe-only provider."""
    mode = str(mode or 'getlinks').lower()
    if mode not in ('getlinks', 'iframe'):
        raise SourceUnavailable('Unsupported Sorozat.cc episode provider type')
    method = 'getLinks' if mode == 'getlinks' else 'setIframeUrl'
    params = _parse_link_params(link_params) if mode == 'getlinks' else _parse_iframe_params(link_params)
    if not _is_site_url(season_url) or not params or not _season_number(season_url):
        raise SourceUnavailable('Invalid Sorozat.cc episode reference')
    session = _new_session()
    body, final_url = _get_page(session, season_url)
    soup = BeautifulSoup(body, 'html.parser')
    csrf, endpoint = _csrf_endpoint(soup, final_url)

    selected_row = None
    snapshot = ''
    for row in soup.select('tr[id^="episode-"]'):
        for button in row.select('button[wire\\:click]'):
            if _call_arguments(button.get('wire:click'), method) == params:
                selected_row = row
                snapshot = _episode_component_snapshot(soup, button)
                break
        if selected_row is not None:
            break
    if selected_row is None or not snapshot:
        raise SourceUnavailable('Sorozat.cc episode reference no longer exists on the page')

    component = _livewire_update(
        session, endpoint, csrf, snapshot, final_url,
        calls=[{'path': '', 'method': method, 'params': [int(value) for value in params]}],
    )
    if mode == 'getlinks':
        try:
            state = json.loads(html.unescape(component.get('snapshot') or '{}'))
            raw_links = (state.get('data') or {}).get('links')
        except (ValueError, TypeError):
            raw_links = None
        candidates = _source_records(raw_links)
    else:
        try:
            state = json.loads(html.unescape(component.get('snapshot') or '{}'))
            iframe_url = str((state.get('data') or {}).get('iframeVideo') or '').strip()
        except (ValueError, TypeError):
            iframe_url = ''
        if not iframe_url:
            result_html = (component.get('effects') or {}).get('html') or ''
            iframe = BeautifulSoup(result_html, 'html.parser').select_one('iframe[src]')
            iframe_url = (iframe.get('src') or '').strip() if iframe else ''
        candidates = [{'url': urljoin(final_url, iframe_url), 'storage': '',
                       'quality': '', 'language': ''}] if iframe_url else []

    if not candidates:
        raise SourceUnavailable('a Sorozat.cc válasza nem tartalmazott lejátszót (mód: %s)' % mode)
    output, seen = [], set()
    for candidate in candidates:
        url = candidate.get('url') or ''
        parsed = urlparse(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or url in seen:
            continue
        if (parsed.hostname or '').lower() in ('sorozat.cc', 'www.sorozat.cc'):
            continue
        seen.add(url)
        storage = str(candidate.get('storage') or '').strip()
        output.append({
            'host': storage or _strip_www((parsed.hostname or '').lower()),
            'storage': storage,
            'quality': candidate.get('quality') or '',
            'language': candidate.get('language') or '',
            'source_url': url,
            'play_url': '',
            'adapter_name': SITE_NAME,
            'adapter_id': ADAPTER_ID,
        })
    return output
