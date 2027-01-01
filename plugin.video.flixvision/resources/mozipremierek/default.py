# -*- coding: utf-8 -*-
"""Mozipremierek.hu catalog and trailer browser for Kodi 21+."""
from __future__ import absolute_import

import concurrent.futures
import datetime
from difflib import SequenceMatcher
import hashlib
import html
import json
import os
import queue
import re
import sys
import threading
import time
import unicodedata
import uuid
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, quote_plus, urlencode, urljoin, urlparse
from urllib.request import Request, urlopen

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

from resources.lib.adapters import ADAPTERS
from resources.lib.adapters.base import source_details_text
from resources.lib.aggregator import group_movies, normalize_title

from resources.lib.lazy import resolveurl     # lusta: csak lejátszáskor töltődik be

try:
    import zidervisionurlresolver
except ImportError:
    zidervisionurlresolver = None


ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo('id')
BASE = 'https://mozipremierek.hu'
SEARCH_INDEX_URL = 'https://search.mozipremierek.hu/lunr/index-v3.5.js'
SEARCH_INDEX_CACHE_TTL = 12 * 60 * 60
HANDLE = int(sys.argv[1])
PLUGIN_BASE = sys.argv[0]
HOST_CACHE_SCHEMA = 14
BACKGROUND_WORKER_LOCK = threading.Lock()
BACKGROUND_WORKER_COUNT = 0
MAX_BACKGROUND_WORKERS = 2


class BackgroundProgress:
    """Non-modal Kodi progress shown in the skin's background-progress area."""
    def __init__(self, heading, message=''):
        self.heading = heading
        from resources.lib import busy as _busy
        _busy.external_enter()
        self._ext = True
        self.dialog = xbmcgui.DialogProgressBG()
        self.dialog.create(heading, message or ' ')
        try:
            self.monitor = xbmc.Monitor()
        except Exception:
            self.monitor = None

    def update(self, percent, message='', heading=None):
        percent = max(0, min(100, int(percent)))
        message = re.sub(r'\[/?COLOR[^\]]*\]', '', str(message or ''), flags=re.I)
        message = ' · '.join(part.strip() for part in message.splitlines() if part.strip()) or ' '
        self.dialog.update(percent, heading or self.heading, message)

    def iscanceled(self):
        # DialogProgressBG is deliberately non-modal and has no user-cancel button.
        # Still allow Kodi shutdown to stop any further UI/network work.
        try:
            return bool(self.monitor and self.monitor.abortRequested())
        except Exception:
            return False

    def close(self):
        self.dialog.close()
        if getattr(self, '_ext', False):
            self._ext = False
            from resources.lib import busy as _busy
            _busy.external_exit()


class ModalProgress:
    """Centred progress window with a Mégse button (host search and playback), like the FLiX adapters' one.
    It closes itself while a question dialog is shown (see hosts.paused)."""
    def __init__(self, heading, message='', title='', year=''):
        from resources.lib import hosts
        from resources.lib.visual import make_search_progress
        self.heading = heading
        from resources.lib import busy as _busy
        _busy.external_enter()
        self._ext = True
        hosts.wait_progress_window_closed()
        self.dialog = make_search_progress(heading, message or ' ', title=title, year=year,
                                           fallback=hosts.PausableProgress)
        try:
            self.monitor = xbmc.Monitor()
        except Exception:
            self.monitor = None

    def __getattr__(self, name):
        # a látványos ablak strukturált hívásai (a régi ablaknak nincsenek: AttributeError -> getattr default)
        if name in ('set_state', 'set_adapters', 'adapter_mark'):
            return getattr(self.__dict__['dialog'], name)
        raise AttributeError(name)

    def update(self, percent, message='', heading=None):
        percent = max(0, min(100, int(percent)))
        # Kodi 21's Python DialogProgress.update takes the percent and one (multi-line, coloured) message
        self.dialog.update(percent, str(message or ' '))

    def suspend(self):
        self.dialog.suspend()

    def resume(self):
        self.dialog.resume()

    def iscanceled(self):
        try:
            if self.monitor and self.monitor.abortRequested():
                return True
            return bool(self.dialog.iscanceled())
        except Exception:
            return False

    def close(self):
        self.dialog.close()
        if getattr(self, '_ext', False):
            self._ext = False
            from resources.lib import busy as _busy
            _busy.external_exit()


def highest_srcset_url(srcset):
    """Choose the largest candidate from a standard image srcset attribute."""
    candidates = []
    for order, candidate in enumerate((srcset or '').split(',')):
        parts = candidate.strip().split()
        if not parts:
            continue
        descriptor = parts[1].lower() if len(parts) > 1 else ''
        score = 0.0
        try:
            if descriptor.endswith('w'):
                score = float(descriptor[:-1])
            elif descriptor.endswith('x'):
                # Width and density descriptors are not mixed in valid srcsets.
                # A scale factor is ranked above an unqualified URL.
                score = 100000.0 + float(descriptor[:-1])
        except ValueError:
            score = 0.0
        candidates.append((score, order, parts[0]))
    if not candidates:
        return ''
    return max(candidates)[2]


class SiteParser(HTMLParser):
    """Extract catalog cards, genres, synopsis and YouTube trailer references."""
    def __init__(self):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.movies = []
        self.trailers = []
        self.links = []
        self.genres = []
        self.anchor = None
        self.option = None
        self.active_youtube_id = None
        self._anchor_title_depth = 0
        self._anchor_subtitle_depth = 0
        self.page_title = []
        self.in_h1 = False
        self.description = ''
        self.plot_parts = []
        self.in_plot = False
        self.plot_div_depth = 0
        self.in_plot_paragraph = False
        self.fanart = ''
        self.in_movie_meta = False
        self.movie_meta_depth = 0
        self.movie_meta_parts = []
        self.meta_summary = ''
        self.age_limit = ''
        self.runtime_minutes = 0
        self.country = ''
        self.in_movie_cast = False
        self.movie_cast_depth = 0
        self.movie_cast_parts = []
        self.original_title = ''
        self.year = 0
        self.directors = []
        self.cast = []
        self.cast_role = ''
        self.capture_cast_label = False
        self.cast_label_parts = []
        self.capture_cast_person = False
        self.cast_person_parts = []
        self.distributor = ''
        self.release_date = ''
        self.studios = []
        self.in_press_notice = False
        self.press_notice_parts = []
        self.imdb_id = ''
        self._anchor_distributor_depth = 0

    @property
    def plot(self):
        return ' '.join(' '.join(self.plot_parts).split())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get('class', '').split()
        if tag == 'meta' and attrs.get('name', '').lower() == 'description':
            self.description = html.unescape(attrs.get('content', '')).strip()
        if tag == 'li' and attrs.get('data-youtube-id'):
            self.active_youtube_id = attrs.get('data-youtube-id')
        if tag == 'option' and attrs.get('value', '').startswith(('/filmek/', '/streaming/')):
            self.option = {'href': attrs.get('value', ''), 'text': []}
        if tag == 'div':
            if 'movie-plot' in classes:
                self.in_plot = True
                self.plot_div_depth = 0
            elif self.in_plot:
                self.plot_div_depth += 1
            if 'movie-meta' in classes:
                self.in_movie_meta = True
                self.movie_meta_depth = 1
                self.movie_meta_parts = []
            elif self.in_movie_meta:
                self.movie_meta_depth += 1
            if 'movie-v2-cast' in classes:
                self.in_movie_cast = True
                self.movie_cast_depth = 1
                self.movie_cast_parts = []
            elif self.in_movie_cast:
                self.movie_cast_depth += 1
        if tag == 'small' and 'movie-press-notice' in classes:
            self.in_press_notice = True
            self.press_notice_parts = []
        if tag == 'strong' and self.in_movie_cast:
            self.capture_cast_label = True
            self.cast_label_parts = []
        if tag == 'li' and self.in_movie_cast:
            self.capture_cast_person = True
            self.cast_person_parts = []
        if tag == 'p' and self.in_plot:
            self.in_plot_paragraph = True
        if tag == 'h1' and 'movie-title' in classes:
            self.in_h1 = True
        if tag == 'a':
            self.anchor = {
                'href': attrs.get('href', ''),
                'class': classes,
                'text': [],
                'title': [],
                'subtitle': [],
                'image': '',
                'youtube_id': self.active_youtube_id or '',
                'distributor': []
            }
            self._anchor_title_depth = 0
            self._anchor_distributor_depth = 0
        elif self.anchor is not None and tag == 'img':
            src = attrs.get('src', '')
            srcset = attrs.get('srcset', '')
            best_srcset = highest_srcset_url(srcset)
            if best_srcset:
                src = best_srcset
            if src and not self.anchor['image']:
                self.anchor['image'] = src
            if 'Jelenetkép' in attrs.get('alt', '') and not self.fanart:
                self.fanart = self.anchor.get('href') or src
        elif self.anchor is not None and tag == 'span' and 'distributor' in classes:
            self._anchor_distributor_depth = 1
        if self.anchor is not None and tag in ('strong', 'span') and any(c in classes for c in ('item-title', 'movie-title')):
            self._anchor_title_depth += 1
        if self.anchor is not None and tag == 'span' and 'item-subtitle' in classes:
            self._anchor_subtitle_depth = 1

    def handle_endtag(self, tag):
        if tag == 'strong' and self.capture_cast_label:
            label = ' '.join(' '.join(self.cast_label_parts).split()).casefold()
            if 'rendező' in label:
                self.cast_role = 'directors'
            elif 'főszereplők' in label:
                self.cast_role = 'cast'
            self.capture_cast_label = False
        if tag == 'li' and self.capture_cast_person:
            person = ' '.join(' '.join(self.cast_person_parts).split())
            if person and self.cast_role == 'directors' and person not in self.directors:
                self.directors.append(person)
            elif person and self.cast_role == 'cast' and person not in self.cast:
                self.cast.append(person)
            self.capture_cast_person = False
        if tag == 'small' and self.in_press_notice:
            self.in_press_notice = False
            notice = ' '.join(' '.join(self.press_notice_parts).split())
            match = re.search(r'gyártó\(k\):\s*([^;.]*)', notice, re.I)
            if match:
                self.studios = [part.strip() for part in re.split(r',|\s+és\s+', match.group(1)) if part.strip()]
        if tag == 'div' and self.in_movie_meta:
            self.movie_meta_depth -= 1
            if self.movie_meta_depth <= 0:
                self.in_movie_meta = False
                meta = ' '.join(' '.join(self.movie_meta_parts).split())
                age_match = re.search(r'\(([^)]+)\)', meta)
                runtime_match = re.search(r'(\d{1,4})\s*perc', meta, re.I)
                self.age_limit = age_match.group(1).strip() if age_match else ''
                self.runtime_minutes = int(runtime_match.group(1)) if runtime_match else 0
                self.meta_summary = re.sub(r'\([^)]*\)|\d{1,4}\s*perc', ' ', meta, flags=re.I)
                self.meta_summary = ' '.join(self.meta_summary.split()).strip(' -|')
        if tag == 'div' and self.in_movie_cast:
            self.movie_cast_depth -= 1
            if self.movie_cast_depth <= 0:
                self.in_movie_cast = False
                details = ' '.join(' '.join(self.movie_cast_parts).split())
                original = re.search(r'Eredeti cím:\s*(.*?)\s+Gyártás éve:', details, re.I)
                year = re.search(r'Gyártás éve:\s*(\d{4})', details, re.I)
                self.original_title = original.group(1).strip() if original else ''
                self.year = int(year.group(1)) if year else 0
        if tag in ('strong', 'span') and self.anchor is not None and self._anchor_title_depth:
            self._anchor_title_depth -= 1
        if tag == 'span' and self.anchor is not None and self._anchor_subtitle_depth:
            self._anchor_subtitle_depth = 0
        if tag == 'span' and self.anchor is not None and self._anchor_distributor_depth:
            self._anchor_distributor_depth = 0
        if tag == 'p' and self.in_plot_paragraph:
            self.in_plot_paragraph = False
        if tag == 'h1' and self.in_h1:
            self.in_h1 = False
        if tag == 'option' and self.option is not None:
            self.option['text'] = ' '.join(' '.join(self.option['text']).split())
            self.links.append(self.option)
            self.option = None
        if tag == 'div' and self.in_plot:
            if self.plot_div_depth:
                self.plot_div_depth -= 1
            else:
                self.in_plot = False
        if tag == 'a' and self.anchor is not None:
            entry = self.anchor
            entry['text'] = ' '.join(' '.join(entry['text']).split())
            entry['title'] = ' '.join(' '.join(entry['title']).split())
            entry['subtitle'] = ' '.join(' '.join(entry['subtitle']).split())
            entry['distributor'] = ' '.join(' '.join(entry['distributor']).split())
            entry['href'] = html.unescape(entry['href'])
            if 'premier-date' in entry['class']:
                self.distributor = entry['distributor']
                self.release_date = entry['text'].replace(self.distributor, '').strip() if self.distributor else entry['text']
            imdb_match = re.search(r'imdb\.com/title/(tt\d+)', entry['href'], re.I)
            if imdb_match:
                self.imdb_id = imdb_match.group(1)
            if 'movie' in entry['class'] and entry['href'].startswith('/movie/'):
                entry['title'] = entry['title'] or entry['text'] or 'Film'
                self.movies.append(entry)
            if 'movie-category' in entry['class'] and entry['href'].startswith(('/filmek/', '/streaming/')):
                self.genres.append({'label': entry['text'], 'href': entry['href']})
            if '/trailer/' in entry['href'] or entry['youtube_id']:
                if entry['youtube_id']:
                    entry['title'] = entry['title'] or entry['text'] or 'Előzetes'
                    self.trailers.append(entry)
            if entry['href']:
                self.links.append(entry)
            self.anchor = None
            self._anchor_title_depth = 0
            self._anchor_subtitle_depth = 0
        if tag == 'li' and self.active_youtube_id:
            self.active_youtube_id = None

    def handle_data(self, data):
        if self.in_movie_meta:
            self.movie_meta_parts.append(data)
        if self.in_movie_cast:
            self.movie_cast_parts.append(data)
        if self.capture_cast_label:
            self.cast_label_parts.append(data)
        if self.capture_cast_person:
            self.cast_person_parts.append(data)
        if self.in_press_notice:
            self.press_notice_parts.append(data)
        if self.anchor is not None:
            self.anchor['text'].append(data)
            if self._anchor_distributor_depth:
                self.anchor['distributor'].append(data)
            if self._anchor_title_depth:
                self.anchor['title'].append(data)
            if getattr(self, '_anchor_subtitle_depth', 0):
                self.anchor['subtitle'].append(data)
        if self.option is not None:
            self.option['text'].append(data)
        if self.in_h1:
            self.page_title.append(data)
        if self.in_plot_paragraph:
            self.plot_parts.append(data)


def fetch_page(path):
    """Oldal letöltése; visszalépéskor a gyorsítótárból jön (film-adatlap: a beállított órák, listák: 15 perc)."""
    try:
        hours = int(ADDON.getSettingInt('cache_hours'))
    except Exception:  # noqa: BLE001
        hours = 6
    ttl = (hours * 3600 if path.startswith('/movie/') else min(hours * 3600, 900)) if hours > 0 else 0
    db = None
    key = 'mozi_page:' + path
    if ttl:
        try:
            db = _cache_db()
            cached = db.get_text(key, ttl=ttl) if db is not None else None
            if cached:
                return cached
        except Exception:  # noqa: BLE001 - a gyorsítótár hibája ne akadályozza a letöltést
            db = None
    text = _fetch_page_net(path)
    if ttl and db is not None:
        try:
            db.set_text(key, text)
        except Exception:  # noqa: BLE001
            pass
    return text


def _fetch_page_net(path):
    url = urljoin(BASE + '/', path.lstrip('/'))
    # Kodi's Python HTTP client needs percent-encoded non-ASCII genre slugs.
    url = quote(url, safe=":/?&=%#[]@!$'()*+,;")
    request = Request(url, headers={
        'User-Agent': 'Mozilla/5.0 (Kodi; plugin.video.mozipremierek/1.8.4) AppleWebKit/537.36',
        'Accept': 'text/html,application/xhtml+xml'
    })
    try:
        with urlopen(request, timeout=12) as response:
            status = response.getcode()
            body = response.read()
        text = body.decode('utf-8', 'replace')
        if status in (403, 429, 503) or 'cf-chl-' in text or 'Just a moment...' in text:
            raise RuntimeError('A weboldal Cloudflare-ellenőrzést vagy forgalomkorlátozást adott vissza.')
        return text
    except HTTPError as exc:
        if exc.code in (403, 429, 503):
            raise RuntimeError('A weboldal jelenleg blokkolja a kiegészítő kérését (HTTP %s / Cloudflare).' % exc.code)
        raise RuntimeError('A weboldal hibát adott vissza (HTTP %s).' % exc.code)
    except URLError as exc:
        raise RuntimeError('Nem sikerült csatlakozni a Mozipremierek.hu oldalhoz: %s' % exc.reason)
    except TimeoutError:
        raise RuntimeError('Időtúllépés a Mozipremierek.hu elérésekor.')


def parse_page(path):
    parser = SiteParser()
    parser.feed(fetch_page(path))
    parser.page_title = ' '.join(' '.join(parser.page_title).split())
    return parser


def parse_search_index_script(script):
    """Extract the public Lunr index's document list from __loadLunrIndex(index, docs)."""
    marker = '__loadLunrIndex('
    start = (script or '').find(marker)
    if start < 0:
        raise RuntimeError('A Mozipremierek keresőindexének formátuma megváltozott.')
    payload = script[start + len(marker):]
    decoder = json.JSONDecoder()
    _index, offset = decoder.raw_decode(payload)
    remaining = payload[offset:].lstrip()
    if not remaining.startswith(','):
        raise RuntimeError('A Mozipremierek keresőindexéből hiányzik a filmkatalógus.')
    documents, _docs_offset = decoder.raw_decode(remaining[1:].lstrip())
    if not isinstance(documents, list):
        raise RuntimeError('A Mozipremierek keresőindexének filmadatai hibásak.')
    return documents


def search_index_url():
    """Read the current versioned index URL from the site's search page, with a safe fallback."""
    try:
        page = fetch_page('/kereso/')
        match = re.search(
            r'<link\b[^>]*href=["\'](https://search\.mozipremierek\.hu/lunr/index[^"\']+\.js)["\']',
            page, re.I
        )
        if match:
            return match.group(1)
    except Exception as exc:
        xbmc.log('%s search index URL discovery failed: %s' % (ADDON_ID, exc), xbmc.LOGDEBUG)
    return SEARCH_INDEX_URL


def load_search_documents():
    """Load the public movie search index, caching only its compact document records on disk."""
    db = _cache_db()
    if db is not None:
        documents = db.get_json('mozi_search_documents', SEARCH_INDEX_CACHE_TTL)
        if isinstance(documents, list):
            return documents

    request = Request(search_index_url(), headers={
        'User-Agent': 'Mozilla/5.0 (Kodi; plugin.video.flixvision) AppleWebKit/537.36',
        'Accept': 'application/javascript,text/javascript,*/*;q=0.8',
    })
    try:
        with urlopen(request, timeout=30) as response:
            script = response.read().decode('utf-8', 'replace')
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError('Nem sikerült letölteni a Mozipremierek keresőindexét: %s' % exc)
    documents = parse_search_index_script(script)
    if db is not None:
        db.set_json('mozi_search_documents', documents)
    return documents


def _search_normalize(value):
    value = unicodedata.normalize('NFKD', str(value or '').casefold())
    value = ''.join(ch for ch in value if not unicodedata.combining(ch))
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', value).split())


def search_documents(query, documents, limit=100):
    """Rank local index documents using accent-insensitive title/prefix/term matching."""
    sanitized = re.sub(r'[^ 0-9A-Za-z\u00C0-\u017F]', '', str(query or ''))
    normalized_query = _search_normalize(sanitized)
    if len(normalized_query) < 2:
        return []
    terms = normalized_query.split()
    ranked = []
    today = datetime.date.today()
    for order, document in enumerate(documents or []):
        title_hu = _search_normalize(document.get('hu_title') or '')
        title_original = _search_normalize(document.get('title') or '')
        searchable = ' '.join(_search_normalize(document.get(field) or '') for field in
                              ('hu_title', 'title', 'slug', 'genres', 'lists'))
        tokens = set(searchable.split())
        score = 0.0
        if normalized_query in (title_hu, title_original):
            score = 10000.0
        elif title_hu.startswith(normalized_query) or title_original.startswith(normalized_query):
            score = 5000.0 + min(len(normalized_query), 100)
        else:
            matched = 0
            for term in terms:
                if term in tokens:
                    score += 100.0
                    matched += 1
                elif any(token.startswith(term) for token in tokens):
                    score += 60.0
                    matched += 1
            if not matched:
                continue
            if matched == len(terms):
                score += 250.0
            if normalized_query in searchable:
                score += 150.0
        release_date = document.get('hu_release_date') or ''
        try:
            days = (datetime.date.fromisoformat(release_date) - today).days
            distance = abs(days)
            if distance <= 730:
                score += 100.0 * (1.0 - distance / 730.0)
                if 0 <= days <= 90:
                    score += 50.0
                elif -30 <= days < 0:
                    score += 30.0
            elif days < -365 * 3:
                score *= 0.85
        except (TypeError, ValueError):
            pass
        ranked.append((score, -order, document))
    ranked.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [row[2] for row in ranked[:max(0, int(limit))]]


def search_catalog(query, limit=100):
    """Return Mozipremierek catalog records for the shared search route."""
    documents = load_search_documents()
    results = []
    for document in search_documents(query, documents, limit):
        movie_id = str(document.get('id') or '').strip()
        slug = str(document.get('slug') or '').strip()
        title = str(document.get('hu_title') or document.get('title') or '').strip()
        if not movie_id or not slug or not title:
            continue
        href = '/movie/%s-%s' % (movie_id, slug)
        subtitle = document.get('subtitle') or ''
        if not subtitle:
            subtitle = str(document.get('year') or '')
            genres = document.get('genres') or ''
            if genres:
                subtitle += ' · ' + genres.replace(';', ', ')
        results.append({
            'href': href,
            'title': title,
            'year': document.get('year') or '',
            'subtitle': subtitle,
            'text': '%s %s %s' % (title, document.get('year') or '', subtitle),
            'image': document.get('generated_poster_thumb') or '',
            'plot': '',
        })
    return results


def plugin_url(action, **params):
    query = {'app': 'mozi', 'action': action}
    query.update(params)
    return PLUGIN_BASE + '?' + urlencode(query)


def read_metadata_cache():
    db = _cache_db()
    data = db.get_json('mozi_movie_metadata', 14 * 86400) if db is not None else None
    return data if isinstance(data, dict) else {}


def write_metadata_cache(cache):
    db = _cache_db()
    if db is None:
        return
    if len(cache) > 2000:                      # bounded for small devices
        cache = dict(list(cache.items())[-1500:])
    db.set_json('mozi_movie_metadata', cache)


def fetch_movie_metadata(path):
    parser = parse_page(path)
    parts = parser.description.split(' - ', 4)
    summary = parts[4].strip() if len(parts) > 4 else parser.description
    genres = list(dict.fromkeys(g['label'].strip() for g in parser.genres if g.get('label')))
    country = parser.meta_summary
    for genre in sorted(genres, key=len, reverse=True):
        country = re.sub(r'(?i)(?<!\w)' + re.escape(genre) + r'(?!\w)', ' ', country)
    country = ' '.join(country.split()).strip(' ,-|')
    premiered = ''
    date_match = re.search(r'(\d{4})\.\s*([\wáéíóöőúüű]+)\s+(\d{1,2})\.', parser.release_date, re.I)
    months = {
        'január': 1, 'február': 2, 'március': 3, 'április': 4, 'május': 5, 'június': 6,
        'július': 7, 'augusztus': 8, 'szeptember': 9, 'október': 10, 'november': 11, 'december': 12
    }
    if date_match and date_match.group(2).casefold() in months:
        try:
            premiered = '%04d-%02d-%02d' % (
                int(date_match.group(1)), months[date_match.group(2).casefold()], int(date_match.group(3))
            )
        except ValueError:
            pass
    return {
        'schema': 2,
        'plot': parser.plot or summary,
        'summary': summary,
        'genres': genres,
        'original_title': parser.original_title,
        'year': parser.year,
        'directors': parser.directors,
        'cast': parser.cast,
        'country': country,
        'age_limit': parser.age_limit,
        'runtime_minutes': parser.runtime_minutes,
        'distributor': parser.distributor,
        'studios': parser.studios,
        'imdb_id': parser.imdb_id,
        'premiered': premiered,
        'fanart': parser.fanart,
        'fetched_at': int(time.time())
    }


def enrich_movies(entries, progress=None):
    cache = read_metadata_cache()
    now = int(time.time())
    missing = []
    labels = {entry.get('href', ''): entry.get('title') or entry.get('text') or 'Film' for entry in entries}
    for entry in entries:
        path = entry.get('href', '')
        info = cache.get(path, {})
        if not info or info.get('schema') != 2 or now - int(info.get('fetched_at', 0)) > 30 * 24 * 60 * 60:
            if path and path not in missing:
                missing.append(path)
    if missing:
        owns_progress = progress is None
        if owns_progress:
            progress = BackgroundProgress('Mozipremierek.hu · FILMADATOK')
        try:
            progress.update(0, 'Részletes filmadatok betöltése · 0/%d' % len(missing))
            # A small worker pool keeps the first Fanart view useful without flooding the site.
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
                futures = {}
                for path in missing:
                    futures[executor.submit(fetch_movie_metadata, path)] = (path, time.monotonic())
                remaining = set(futures)
                completed = 0
                while remaining:
                    if progress.iscanceled():
                        for pending in remaining:
                            pending.cancel()
                        break
                    done, remaining = concurrent.futures.wait(
                        remaining, timeout=0.35, return_when=concurrent.futures.FIRST_COMPLETED
                    )
                    if not done:
                        active = ', '.join(labels.get(futures[future][0], 'Film') for future in remaining)
                        progress.update(
                            int(100 * completed / max(1, len(missing))),
                            'Filmadatlapok letöltése · %s' % active
                        )
                        continue
                    for future in done:
                        path, started_at = futures[future]
                        try:
                            cache[path] = future.result()
                            xbmc.log(
                                '%s PERF metadata_page elapsed=%.2fs' %
                                (ADDON_ID, time.monotonic() - started_at), xbmc.LOGINFO
                            )
                        except Exception as exc:
                            xbmc.log('%s metadata unavailable for %s: %s' % (ADDON_ID, path, exc), xbmc.LOGWARNING)
                        completed += 1
                        active = ', '.join(labels.get(futures[item][0], 'Film') for item in remaining)
                        status = 'Filmadatlap: %s · %d/%d' % (
                            labels.get(path, 'Film'), completed, len(missing)
                        )
                        if active:
                            status += ' · folyamatban: ' + active
                        progress.update(int(100 * completed / max(1, len(missing))), status)
            write_metadata_cache(cache)
        finally:
            if owns_progress:
                progress.close()
    return {entry.get('href', ''): cache.get(entry.get('href', ''), {}) for entry in entries}


def add_folder(label, action, **params):
    item = xbmcgui.ListItem(label=label)
    item.setProperty('IsPlayable', 'false')
    xbmcplugin.addDirectoryItem(HANDLE, plugin_url(action, **params), item, True)


def set_video_info(item, info):
    """Set Kodi video metadata through InfoTagVideo, with a legacy fallback."""
    try:
        tag = item.getVideoInfoTag()
        if not tag:
            raise AttributeError('Kodi InfoTagVideo unavailable')
        setters = {
            'title': 'setTitle', 'originaltitle': 'setOriginalTitle', 'mediatype': 'setMediaType',
            'plot': 'setPlot', 'year': 'setYear', 'duration': 'setDuration', 'mpaa': 'setMpaa',
            'imdbnumber': 'setIMDBNumber', 'premiered': 'setPremiered'
        }
        for key, setter_name in setters.items():
            if key in info and hasattr(tag, setter_name):
                getattr(tag, setter_name)(info[key])
        list_setters = {
            'genre': 'setGenres', 'director': 'setDirectors', 'cast': 'setCast',
            'country': 'setCountries', 'studio': 'setStudios'
        }
        for key, setter_name in list_setters.items():
            if key in info and hasattr(tag, setter_name):
                value = info[key]
                if not isinstance(value, list):
                    value = [x.strip() for x in str(value).split(',') if x.strip()]
                getattr(tag, setter_name)(value)
    except (AttributeError, TypeError):
        item.setInfo('video', info)


def add_movie(entry, metadata=None):
    metadata = metadata or {}
    title = entry.get('title') or entry.get('text') or 'Film'
    path = entry.get('href', '')
    subtitle = entry.get('subtitle', '')
    genres = metadata.get('genres', [])
    plot = metadata.get('plot') or subtitle or entry.get('text', '')
    info = {'title': title, 'mediatype': 'movie', 'plot': plot}
    if genres:
        info['genre'] = genres
    if metadata.get('original_title'):
        info['originaltitle'] = metadata['original_title']
    if metadata.get('directors'):
        info['director'] = metadata['directors']
    if metadata.get('cast'):
        info['cast'] = metadata['cast']
    if metadata.get('country'):
        info['country'] = [metadata['country']]
    if metadata.get('studios'):
        info['studio'] = metadata['studios']
    if metadata.get('imdb_id'):
        info['imdbnumber'] = metadata['imdb_id']
    if metadata.get('premiered'):
        info['premiered'] = metadata['premiered']
    if metadata.get('age_limit'):
        info['mpaa'] = metadata['age_limit']
    if metadata.get('runtime_minutes'):
        info['duration'] = int(metadata['runtime_minutes']) * 60
    year_match = re.search(r'\b(?:19|20)\d{2}\b', metadata.get('summary', '') or subtitle)
    year_value = metadata.get('year') or (int(year_match.group(0)) if year_match else 0)
    if year_value:
        info['year'] = int(year_value)

    # Put the most useful site-only facts into the plot as well, so skins that
    # do not show every InfoTagVideo field still expose them in the Fanart view.
    def fact(label, value, color='FFE6ECF2'):
        return '[COLOR FF8FA1B5]%s:[/COLOR] [COLOR %s][B]%s[/B][/COLOR]' % (label, color, value)

    facts = []
    if metadata.get('original_title') and metadata['original_title'].casefold() != title.casefold():
        facts.append(fact('Eredeti cím', metadata['original_title'], 'FF7DC8D2'))
    if year_value:
        facts.append(fact('Gyártás éve', year_value, 'FFD9B15F'))
    if metadata.get('age_limit'):
        facts.append(fact('Korhatár', metadata['age_limit'], 'FFFF9E64'))
    if metadata.get('runtime_minutes'):
        facts.append(fact('Játékidő', '%s perc' % metadata['runtime_minutes'], 'FF66CC88'))
    if metadata.get('directors'):
        facts.append(fact('Rendező', ', '.join(metadata['directors']), 'FF77B5FF'))
    if metadata.get('cast'):
        facts.append(fact('Főszereplők', ', '.join(metadata['cast'][:8]), 'FFE0A6FF'))
    if metadata.get('distributor'):
        facts.append(fact('Forgalmazó', metadata['distributor'], 'FF9AA6B2'))
    if metadata.get('premiered'):
        facts.append(fact('Premier', metadata['premiered'], 'FFD9B15F'))
    if facts:
        info['plot'] = ('[COLOR FFE6ECF2]%s[/COLOR]\n\n' % plot if plot else '') + '\n'.join(facts)
    item = xbmcgui.ListItem(
        label='[COLOR FFD9B15F]%s[/COLOR]' % title,
        label2='[COLOR FF7DC8D2]%s[/COLOR]' % subtitle if subtitle else ''
    )
    set_video_info(item, info)
    poster = entry.get('image')
    art = {}
    if poster:
        poster = urljoin(BASE, poster)
        art.update({'thumb': poster, 'poster': poster, 'icon': poster})
    fanart = metadata.get('fanart')
    if fanart:
        fanart = urljoin(BASE, fanart)
        art['fanart'] = fanart
        item.setProperty('Fanart_Image', fanart)
    if art:
        item.setArt(art)
    item.setProperty('IsPlayable', 'false')
    context = [
        ('Keresés az stb.hu-n', 'RunPlugin(%s)' % plugin_url('search_stb', title=title))
    ]
    item.addContextMenuItems(context)
    xbmcplugin.addDirectoryItem(HANDLE, plugin_url('movie', path=path, year=year_value or ''), item, True)


def add_trailer(entry):
    title = entry.get('title') or entry.get('text') or 'Előzetes'
    video_id = entry.get('youtube_id')
    if not video_id:
        return
    label = '[COLOR FFB17CFF]>> ELŐZETES[/COLOR]  [COLOR FFE9D5FF]%s[/COLOR]' % title
    item = xbmcgui.ListItem(label=label)
    set_video_info(item, {'title': title, 'mediatype': 'video'})
    thumb = 'https://i.ytimg.com/vi/%s/hqdefault.jpg' % video_id
    item.setArt({'thumb': thumb, 'icon': thumb})
    item.setProperty('IsPlayable', 'true')
    xbmcplugin.addDirectoryItem(HANDLE, plugin_url('play', video_id=video_id), item, False)


def finish(content='videos'):
    xbmcplugin.setContent(HANDLE, content)
    xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=True)


def show_root():
    year = datetime.date.today().year
    add_folder('[COLOR FF72D5C9][B]Hamarosan a mozikban[/B][/COLOR]', 'soon')
    add_folder('Mozis premierfilmek (%d)' % year, 'list', path='/filmek/%d/' % year)
    add_folder('Mozis műfajok (%d)' % year, 'genres', mode='filmek', year=year)
    add_folder('Online nézhető filmek (%d)' % year, 'list', path='/streaming/%d/' % year)
    add_folder('Streaming műfajok (%d)' % year, 'genres', mode='streaming', year=year)
    add_folder('Streaming szolgáltatók', 'providers', year=year)
    add_folder('Friss előzetesek', 'latest')
    add_folder('Premier- és streamingévek', 'years')
    finish('files')


def show_years():
    year = datetime.date.today().year
    for y in range(year, year - 12, -1):
        add_folder('Mozis premierek - %d' % y, 'list', path='/filmek/%d/' % y)
        add_folder('Mozis műfajok - %d' % y, 'genres', mode='filmek', year=y)
        add_folder('Online nézhető - %d' % y, 'list', path='/streaming/%d/' % y)
        add_folder('Streaming műfajok - %d' % y, 'genres', mode='streaming', year=y)
    finish('files')


def show_genres(mode, year):
    if mode not in ('filmek', 'streaming') or not re.match(r'^20\d{2}$', year):
        raise RuntimeError('Érvénytelen műfajszűrő.')
    parser = parse_page('/')
    prefix = '/%s/%s/' % (mode, year)
    found = {}
    for entry in parser.links:
        if 'mega-menu-promo-card' in entry.get('class', []):
            continue
        href = entry.get('href', '')
        match = re.match(r'^' + re.escape(prefix) + r'([^/?#]+)/?$', href)
        if not match:
            continue
        slug = match.group(1)
        label = re.sub(r'\s*\(%s\)\s*$' % re.escape(year), '', entry.get('text', '')).strip()
        if not label:
            label = slug.replace('-', ' ').title()
        found[slug] = label
    if not found:
        raise RuntimeError('Nem sikerült műfajokat találni a weboldal menüjében.')
    for slug, label in sorted(found.items(), key=lambda pair: pair[1].casefold()):
        add_folder(label, 'list', path=prefix + slug)
    finish('files')


def show_providers(year):
    providers = [
        ('Netflix', 'netflix'), ('HBO Max', 'max'), ('Disney+', 'disneyplus'),
        ('SkyShowtime', 'skyshowtime'), ('Apple TV', 'apple-all'), ('Prime Video', 'amazon-all')
    ]
    for label, code in providers:
        add_folder(label, 'list', path='/streaming/%s/' % year, provider=code)
    finish('files')


def show_list(path, provider='', page=1):
    progress = BackgroundProgress('Mozipremierek.hu · KATALÓGUS', 'Katalóguslista letöltése...')
    try:
        _show_list(path, provider, page, progress)
    finally:
        progress.close()


def _show_list(path, provider='', page=1, progress=None):
    if not path.startswith(('/filmek/', '/streaming/')):
        raise RuntimeError('Érvénytelen katalógusútvonal.')
    if provider:
        path += ('&' if '?' in path else '?') + 'provider=' + provider
    started_at = time.monotonic()
    progress.update(0, 'Katalógusoldal letöltése...')
    parser = parse_page(path)
    xbmc.log('%s PERF catalog_page elapsed=%.2fs' % (ADDON_ID, time.monotonic() - started_at), xbmc.LOGINFO)
    seen = set()
    entries = []
    for entry in parser.movies:
        if entry['href'] in seen:
            continue
        seen.add(entry['href'])
        entries.append(entry)
    if not seen:
        add_folder('A katalógus most üres vagy megváltozott.', 'latest')
        progress.update(100, 'A katalógusoldal betöltődött.')
        finish('movies')
        return
    try:
        page = max(1, int(page))
    except (TypeError, ValueError):
        page = 1
    # Detailed Fanart metadata requires one extra movie-page request per item.
    # Keep Android directory openings lighter; desktop keeps the larger page.
    try:
        page_size = 4 if xbmc.getCondVisibility('System.Platform.Android') else 8
    except Exception:
        page_size = 8
    pages = (len(entries) + page_size - 1) // page_size
    start = (page - 1) * page_size
    page_entries = entries[start:start + page_size]
    metadata = enrich_movies(page_entries, progress)
    for entry in page_entries:
        add_movie(entry, metadata.get(entry.get('href', ''), {}))
    if page < pages:
        add_folder('További filmek -> (%d/%d)' % (page + 1, pages), 'list', path=path.split('?')[0], provider=provider, page=page + 1)
    progress.update(100, 'A lista készen áll.')
    finish('movies')


def upcoming_entries():
    """A még nem vetített (a mai héttől induló) filmek az idei és a jövő évi premieroldalról, bemutató szerinti sorrendben.
    A Mozipremierek heti szakaszokba rendezi a listát; a már lezárt heteket 'past-week' osztállyal jelöli."""
    today = datetime.date.today()
    entries, seen = [], set()
    for year in (today.year, today.year + 1):
        try:
            page_html = fetch_page('/filmek/%d/' % year)
        except RuntimeError:
            continue
        for block in re.split(r'(?=<section class="item-list-section)', page_html)[1:]:
            head = block[:block.find('>') + 1]
            if 'past-week' in head:
                continue
            cinema = re.search(r'<ul class="[^"]*\bmozi-movies\b[^"]*">(.*?)</ul>', block.split('</section>')[0], re.S)
            if not cinema:          # csak a mozis lista: a streaming és a különleges vetítések nem tartoznak ide
                continue
            parser = SiteParser()
            parser.feed(cinema.group(1))
            for entry in parser.movies:
                if entry['href'] not in seen:
                    seen.add(entry['href'])
                    entries.append(entry)
    return entries


_MONTHS_SHORT = ('jan.', 'febr.', 'márc.', 'ápr.', 'máj.', 'jún.', 'júl.', 'aug.', 'szept.', 'okt.', 'nov.', 'dec.')


def show_soon(page=1):
    """Hamarosan a mozikban: a még nem vetített premierfilmek, külön mappában."""
    progress = BackgroundProgress('Mozipremierek.hu · HAMAROSAN', 'A közelgő premierek letöltése...')
    try:
        entries = upcoming_entries()
        try:
            page = max(1, int(page))
        except (TypeError, ValueError):
            page = 1
        try:
            page_size = 4 if xbmc.getCondVisibility('System.Platform.Android') else 8
        except Exception:  # noqa: BLE001
            page_size = 8
        pages = (len(entries) + page_size - 1) // page_size
        page_entries = entries[(page - 1) * page_size:page * page_size]
        metadata = enrich_movies(page_entries, progress)
        today = datetime.date.today().isoformat()
        shown = 0
        for entry in page_entries:
            meta = metadata.get(entry.get('href', ''), {})
            premiered = meta.get('premiered') or ''
            if premiered and premiered < today:         # a héten már vetített film
                continue
            if premiered:
                month, day = int(premiered[5:7]), int(premiered[8:10])
                entry = dict(entry, title='%s [COLOR FF8A8F98][I](%s %s %d.)[/I][/COLOR]' % (
                    entry.get('title') or entry.get('text') or 'Film', premiered[:4], _MONTHS_SHORT[month - 1], day))
            add_movie(entry, meta)
            shown += 1
        if not entries:
            add_folder('Most nincs közelgő premier a listán.', 'root')
        if page < pages:
            add_folder('További filmek -> (%d/%d)' % (page + 1, pages), 'soon', page=page + 1)
        progress.update(100, 'A lista készen áll.')
    finally:
        progress.close()
    finish('movies')


def show_latest():
    parser = parse_page('/')
    seen = set()
    for entry in parser.trailers:
        vid = entry.get('youtube_id')
        if vid and vid not in seen:
            seen.add(vid)
            add_trailer(entry)
    if not seen:
        add_folder('Nem találhatók előzetesek ezen az oldalon.', 'root')
    finish('videos')


def show_movie(path, requested_year='', related=True):
    if not path.startswith('/movie/'):
        raise RuntimeError('Érvénytelen film-adatlap.')
    started_at = time.monotonic()
    progress = BackgroundProgress('Mozipremierek.hu · FILMADATLAP', 'A film adatlapjának letöltése...')
    try:
        parser = parse_page(path)
        progress.update(100, 'Az adatlap betöltődött; forráskeresés következik.')
    finally:
        progress.close()
    xbmc.log('%s PERF movie_detail elapsed=%.2fs' % (ADDON_ID, time.monotonic() - started_at), xbmc.LOGINFO)
    title = parser.page_title or path.rstrip('/').split('/')[-1].replace('-', ' ').title()
    xbmcplugin.setPluginCategory(HANDLE, title)
    seen = set()
    for entry in parser.trailers:
        vid = entry.get('youtube_id')
        if vid and vid not in seen:
            seen.add(vid)
            add_trailer(entry)
    global ORIGINAL_TITLE
    ORIGINAL_TITLE = getattr(parser, 'original_title', '') or ''
    # A Mozipremierek itt csak adatlap (cím, év, eredeti cím, előzetes): a forráskeresés az egyetlen közös csővezetéken
    # fut (resources.lib.hosts: vizuális ablak, gyorsítótár, adapter-statisztika), nem külön, másolt kereséssel.
    from resources.lib import hosts as _hosts
    _year = requested_year or parser.year or ''
    _hosts.META = {'title': title, 'year': _year, 'original_title': ORIGINAL_TITLE, 'plot': parser.description or '',
                   'directors': list(getattr(parser, 'directors', []) or []),
                   'duration': int(getattr(parser, 'runtime_minutes', 0) or 0) * 60 or None}
    _hosts.add_adapter_hosts(title, path)
    for entry in (parser.movies if related else []):
        if entry.get('href') != path:
            add_movie(entry)
    finish('videos')


def quality_counts():
    return {'4K': 0, '1080p': 0, '720p': 0, 'HD': 0, 'SD': 0, 'DVD': 0, 'CAM': 0, 'Egyéb': 0, 'Összesen': 0}


def source_language_rank(source):
    """0 magyar szinkron / HU, 1 ismeretlen, 2 magyar felirat, 3 eredeti nyelv felirat nélkül."""
    language = str(source.get('language', '') or '').casefold()
    if not language.strip():
        return 1
    if 'nincs magyar felirat' in language or 'eredeti' in language:
        return 3
    if 'felirat' in language:
        return 2
    return 0


def source_quality_sort_key(source):
    quality = str(source.get('quality', '') or '').upper()
    cam = 'CAM' in quality or quality.strip() in ('TS', 'TC')      # a HDCAM is CAM, nem HD
    if cam:
        rank = 7
    elif '2160' in quality or '4K' in quality or 'UHD' in quality:
        rank = 0
    elif '1440' in quality or '2K' in quality:
        rank = 1
    elif '1080' in quality:
        rank = 2
    elif '720' in quality:
        rank = 3
    elif 'HD' in quality:
        rank = 4
    elif 'DVD' in quality:
        rank = 5
    elif '480' in quality or '360' in quality or 'SD' in quality:
        rank = 6
    else:
        rank = 8
    # CAM-felvételek leghátul; előttük a feliratos / eredeti nyelvű sorok; elöl a szinkronosak
    return (
        1 if cam else 0,
        source_language_rank(source),
        rank,
        str(source.get('adapter_name', '')).casefold(),
        str(source.get('host', '')).casefold(),
        str(source.get('language', '')).casefold()
    )


def add_quality_counts(counts, sources):
    for source in sources:
        quality = str(source.get('quality', '')).upper()
        if '2160' in quality or '4K' in quality:
            category = '4K'
        elif '1080' in quality:
            category = '1080p'
        elif '720' in quality:
            category = '720p'
        elif 'DVD' in quality:
            category = 'DVD'
        elif 'CAM' in quality or 'TS' == quality.strip():
            category = 'CAM'
        elif '480' in quality or '360' in quality or 'SD' in quality:
            category = 'SD'
        elif 'HD' in quality:
            category = 'HD'
        else:
            category = 'Egyéb'
        counts[category] += 1
        counts['Összesen'] += 1


def is_resolveurl_supported(url):
    """Return whether the installed ResolveURL has an enabled matching resolver."""
    if not resolveurl or not url:
        return False
    try:
        media = resolveurl.HostedMediaFile(url)
        return bool(media and media.valid_url())
    except Exception as exc:
        xbmc.log('%s ResolveURL host check failed for %s: %s' % (ADDON_ID, urlparse(url).netloc, exc), xbmc.LOGDEBUG)
        return False


def blocked_host_domains():
    """Read comma/space-separated host domains from Kodi addon settings."""
    raw = ADDON.getSetting('blocked_hosts') or ''
    domains = set()
    for entry in re.split(r'[,;\s]+', raw):
        entry = entry.strip().lower()
        if not entry:
            continue
        if '://' in entry:
            entry = urlparse(entry).hostname or ''
        entry = entry.strip().strip('.')
        if entry.startswith('*.'):
            entry = entry[2:]
        if entry.startswith('www.'):
            entry = entry[4:]
        if entry:
            domains.add(entry)
    return domains


def _matches_blocked_host(candidate, blocked):
    candidate = str(candidate or '').strip()
    if not candidate:
        return False
    if candidate.startswith(('http://', 'https://')):
        host = urlparse(candidate).hostname or ''
    else:
        candidate = re.sub(r'\[/?COLOR[^\]]*\]', '', candidate, flags=re.I)
        host = candidate.split('/', 1)[0].split('|', 1)[0].split(':', 1)[0]
    host = host.lower().strip('.')
    if host.startswith('www.'):
        host = host[4:]
    return any(host == domain or host.endswith('.' + domain) for domain in blocked)


def source_is_blocked(source, blocked=None):
    blocked = blocked if blocked is not None else blocked_host_domains()
    if not blocked:
        return False
    return any(_matches_blocked_host(source.get(key, ''), blocked)
               for key in ('host', 'source_url', 'source_page_url', 'play_url'))


def filter_source_records(sources):
    """Apply user host blacklist and runtime ResolveURL support checks."""
    visible = []
    for source in sources or []:
        if source_is_blocked(source):
            xbmc.log('%s skipped blacklisted source host=%s' % (ADDON_ID, source.get('host', 'unknown')), xbmc.LOGINFO)
            continue
        if source.get('resolveurl_required'):
            source_url = source.get('source_url', '')
            if not is_resolveurl_supported(source_url):
                xbmc.log(
                    '%s source hidden: no enabled ResolveURL resolver for %s' %
                    (ADDON_ID, urlparse(source_url).netloc), xbmc.LOGINFO
                )
                continue
        visible.append(source)
    return visible


def update_source_progress(progress, percent, page_name, completed, total, counts, phase):
    """Three short lines (phase / current / counters) so nothing is pushed out of the centred window."""
    percent = max(0, min(100, int(percent)))
    structured = getattr(progress, 'set_state', None)
    if callable(structured):
        try:
            structured(percent, re.sub(r'\s+', ' ', str(page_name or '')).strip()[:96], completed, total, counts, phase)
            return
        except Exception:  # noqa: BLE001
            pass
    frames = ('[>   ]', '[=>  ]', '[==> ]', '[===>]')
    frame = frames[(int(completed) + percent) % len(frames)]
    current = re.sub(r'\s+', ' ', str(page_name or '')).strip()
    if len(current) > 78:
        current = current[:75].rstrip(' ,·') + '...'
    line1 = '[COLOR FFBCA8E8]%s[/COLOR]  [COLOR FF72D5C9]%s[/COLOR]  [COLOR FFFF9E64]%d%%[/COLOR]  [COLOR FF72D5C9]%d/%d[/COLOR]' % (
        phase, frame, percent, max(0, int(completed)), max(1, int(total))
    )
    line2 = '[COLOR FFD9B15F]%s[/COLOR]' % current
    line3 = (
        '[COLOR FFBCA8E8]4K %d[/COLOR] | [COLOR FF72D5C9]1080p %d[/COLOR] | [COLOR FF77B5FF]720p %d[/COLOR] | '
        '[COLOR FF66CC88]HD %d[/COLOR] | [COLOR FFA7B0BA]SD %d[/COLOR] | [COLOR FFFFB86C]DVD %d[/COLOR] | '
        '[COLOR FFFF7777]CAM %d[/COLOR]  [COLOR FFE6ECF2]Össz: [COLOR FFFF9E64]%d[/COLOR][/COLOR]'
    ) % (
        counts['4K'], counts['1080p'], counts['720p'], counts['HD'],
        counts['SD'], counts['DVD'], counts['CAM'], counts['Összesen']
    )
    progress.update(percent, '\n'.join((line1, line2, line3)))


def _screened_sources(adapter, movie):
    from resources.lib.hosts import screened_sources
    return screened_sources(adapter, movie)



def _stop_pool(pool):
    """Nem vár a beragadt szálakra; a Kodi régebbi Pythonjában (<3.9) nincs cancel_futures."""
    try:
        pool.shutdown(wait=False, cancel_futures=True)
    except TypeError:
        pool.shutdown(wait=False)


class _NoWaitExecutor(concurrent.futures.ThreadPoolExecutor):
    """A kilépéskor nem várja meg a lassú szálakat (az időkorlát miatt hátramaradtakat)."""
    def __exit__(self, *exc_info):
        _stop_pool(self)
        return False


def pending_activity(futures, remaining, adapter_index):
    running = [futures[future][adapter_index].name for future in remaining if future.running()]
    queued = [futures[future][adapter_index].name for future in remaining if not future.running()]
    parts = []
    if running:
        parts.append('Fut: ' + ', '.join(running))
    if queued:
        parts.append('Sorban: ' + ', '.join(queued))
    return ' · '.join(parts) or 'A következő feladat indul...'


def _cache_db():
    from resources.lib.cache import get_cache
    return get_cache(xbmcvfs.translatePath(ADDON.getAddonInfo('profile')))


def save_source_queue(title, sources):
    token = uuid.uuid4().hex
    db = _cache_db()
    if db is not None:
        db.set_json('queue:' + token, {'title': title, 'sources': sources})
    return token


def load_source_queue(token):
    if not re.match(r'^[a-f0-9]{32}$', token or ''):
        return None
    db = _cache_db()
    data = db.get_json('queue:' + token, 2 * 86400) if db is not None else None
    return data if isinstance(data, dict) and isinstance(data.get('sources'), list) else None


def source_cache_key(title, movie_path, requested_year=''):
    year_match = re.search(r'\b(?:19|20)\d{2}\b', str(requested_year or ''))
    year_key = year_match.group(0) if year_match else ''
    return 'mozihost:' + hashlib.sha256(
        (movie_path + '|' + normalize_title(title) + '|' + year_key).encode('utf-8')).hexdigest()


def load_host_cache(title, movie_path, requested_year=''):
    db = _cache_db()
    cached = db.get_json(source_cache_key(title, movie_path, requested_year), 3600) if db is not None else None
    if not isinstance(cached, dict) or cached.get('schema') != HOST_CACHE_SCHEMA:
        return None
    sources = cached.get('sources')
    if not isinstance(sources, list):
        return None
    age = time.time() - float(cached.get('fetched_at', 0))
    ttl = 3600 if sources else 120
    return sources if 0 <= age < ttl else None


def save_host_cache(title, movie_path, sources, requested_year=''):
    db = _cache_db()
    if db is not None:
        db.set_json(source_cache_key(title, movie_path, requested_year),
                    {'schema': HOST_CACHE_SCHEMA, 'fetched_at': time.time(), 'sources': sources})


def filter_groups_by_year(groups, requested_year, tolerance=1):
    """Drop known same-title candidates from a different release year."""
    match = re.search(r'\b(?:19|20)\d{2}\b', str(requested_year or ''))
    if not match:
        return groups
    year = int(match.group(0))
    filtered = []
    for group in groups or []:
        candidate = re.search(r'\b(?:19|20)\d{2}\b', str(group.get('year') or ''))
        if not candidate or abs(int(candidate.group(0)) - year) <= tolerance:
            filtered.append(group)
    return filtered


ORIGINAL_TITLE = ''     # a megnyitott film eredeti címe (show_movie állítja)


def _add_adapter_hosts(title, path, requested_year=''):
    """Automatically search providers on movie open, showing live progress and host rows."""
    cached_sources = load_host_cache(title, path, requested_year)
    if cached_sources is not None:
        started_at = time.monotonic()
        visible_sources = filter_source_records(cached_sources)
        xbmc.log(
            '%s PERF host_cache hit elapsed=%.3fs rows=%d visible=%d' %
            (ADDON_ID, time.monotonic() - started_at, len(cached_sources), len(visible_sources)),
            xbmc.LOGINFO
        )
        return render_host_rows(title, visible_sources)

    records = []
    errors = []
    counts = quality_counts()
    progress = ModalProgress('HOSTKERESÉS  |  %s' % title, 'Forrásoldalak előkészítése...',
                             title=title, year=requested_year)
    cancelled = False
    total_adapters = len(ADAPTERS)
    from resources.lib.hosts import adapters_init, adapter_mark
    adapters_init(progress, [adapter.name for adapter in ADAPTERS])
    for adapter in ADAPTERS:
        adapter_mark(progress, adapter.name, 'busy')
    found_counts = {}
    # Futó csővezeték: a pontos címegyezésű találat hostjait azonnal olvassuk, nem a teljes keresés vége után.
    early, early_pool = {}, _NoWaitExecutor(max_workers=4)
    early_title = normalize_title(title)
    early_match = re.search(r'\b(?:19|20)\d{2}\b', str(requested_year or ''))
    early_year = int(early_match.group(0)) if early_match else 0

    def early_start(adapter, found):
        for movie in found:
            try:
                if normalize_title(movie.get('title', '')) != early_title:
                    continue
                year_match = re.search(r'\b(?:19|20)\d{2}\b', str(movie.get('year') or ''))
                if early_year and year_match and abs(int(year_match.group(0)) - early_year) > 1:
                    continue
                key = (movie.get('adapter_id'), movie.get('url'))
                if key not in early:
                    early[key] = (early_pool.submit(_screened_sources, adapter, movie), time.monotonic())
            except Exception:  # noqa: BLE001
                pass

    try:
        # Adapter searches are network-I/O bound. Run a small bounded pool and
        # consume completions on this Kodi/plugin thread so progress UI stays safe.
        from resources.lib.hosts import search_time_limit
        limit, loop_started = search_time_limit(), time.monotonic()
        last_progress = loop_started      # a korlát az elakadt, nem a lassú adaptert zárja le
        with _NoWaitExecutor(max_workers=max(1, min(4, total_adapters))) as executor:
            futures = {}
            for adapter in ADAPTERS:
                started_at = time.monotonic()
                contextual = getattr(adapter, 'search_with_meta', None)
                if callable(contextual):
                    futures[executor.submit(contextual, title, {'year': requested_year, 'original_title': ORIGINAL_TITLE})] = (adapter, started_at)
                else:
                    futures[executor.submit(adapter.search, title)] = (adapter, started_at)
            completed = 0
            remaining = set(futures)
            while remaining:
                if progress.iscanceled():
                    cancelled = True
                    for pending in remaining:
                        pending.cancel()
                    break
                now_t = time.monotonic()
                if limit and any(found_counts.values()) and (now_t - last_progress > limit
                                                             or now_t - loop_started > limit * 2.5):
                    for future in remaining:
                        adapter_mark(progress, futures[future][0].name, 'none', None, 'időkorlát')
                        future.cancel()
                    xbmc.log('%s search time limit (%ds): %d adapters left unfinished' % (
                        ADDON_ID, limit, len(remaining)), xbmc.LOGINFO)
                    break
                done, remaining = concurrent.futures.wait(
                    remaining, timeout=0.4, return_when=concurrent.futures.FIRST_COMPLETED
                )
                if done:
                    last_progress = time.monotonic()
                if not done:
                    update_source_progress(
                        progress, int(25 * completed / max(1, total_adapters)),
                        pending_activity(futures, remaining, 0),
                        completed, total_adapters, counts, 'FORRÁSKERESÉS'
                    )
                    continue
                for future in done:
                    adapter, started_at = futures[future]
                    adapter_error = ''
                    try:
                        found = future.result() or []
                        records.extend(found)
                        early_start(adapter, found)
                        xbmc.log(
                            '%s PERF adapter_search adapter=%s elapsed=%.2fs results=%d' %
                            (ADDON_ID, adapter.adapter_id, time.monotonic() - started_at, len(found)),
                            xbmc.LOGINFO
                        )
                    except Exception as exc:
                        adapter_error = str(exc)
                        errors.append('%s: %s' % (adapter.name, exc))
                        xbmc.log('%s adapter search failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
                    if adapter_error:
                        adapter_mark(progress, adapter.name, 'error')
                    else:
                        found_counts[adapter.name] = len(found)
                        if found:
                            adapter_mark(progress, adapter.name, 'wait', None, 'találat: %d film' % len(found))
                        else:
                            adapter_mark(progress, adapter.name, 'none')
                    completed += 1
                    status = ('Hiba: %s — %s' % (adapter.name, adapter_error[:100])) if adapter_error else \
                        ('Kész: %s · %d találat' % (adapter.name, len(found)))
                    if remaining:
                        status += ' · ' + pending_activity(futures, remaining, 0)
                    update_source_progress(
                        progress, int(25 * completed / max(1, total_adapters)),
                        status, completed, total_adapters, counts, 'FORRÁSKERESÉS'
                    )
    except Exception as exc:
        errors.append('Adapter keresés: %s' % exc)
        xbmc.log('%s progress/search error: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)

    wanted = normalize_title(title)
    groups = filter_groups_by_year(group_movies(records), requested_year)
    matches = [group for group in groups if normalize_title(group.get('title', '')) == wanted]
    if not matches and not cancelled and wanted:
        stopwords = {'a', 'az', 'the', 'and', 'of', 'at', 'to', 'in', 'on', 'for'}
        wanted_tokens = set(wanted.split()) - stopwords
        ranked = []
        for group in groups:
            candidate = normalize_title(group.get('title', ''))
            candidate_tokens = set(candidate.split()) - stopwords
            shared = wanted_tokens & candidate_tokens
            overlap = len(shared) / float(max(1, len(wanted_tokens)))
            similarity = SequenceMatcher(None, wanted, candidate).ratio()
            if similarity >= 0.72 or (shared and similarity >= 0.40 and overlap >= 0.30):
                ranked.append((max(similarity, overlap), group))
        ranked.sort(key=lambda entry: entry[0], reverse=True)
        candidates = [group for _, group in ranked[:6]]
        if len(candidates) == 1:
            candidate_title = candidates[0].get('title', 'Ismeretlen cím')
            from resources.lib.hosts import paused
            with paused(progress):
                same = xbmcgui.Dialog().yesno(
                    'Nem pontos címegyezés', 'A forrás ezt találta: %s' % candidate_title,
                    'Ez a keresett film: %s?' % title
                )
            if same:
                matches = candidates
        elif candidates:
            from resources.lib.hosts import paused
            with paused(progress):
                choice = xbmcgui.Dialog().select('Lehetséges címek', [g.get('title', 'Film') for g in candidates])
            if choice >= 0:
                matches = [candidates[choice]]

    from resources.lib.hosts import confirm_extra_groups
    matches = confirm_extra_groups(wanted, groups, matches, cancelled, progress)
    try:
        for _g in matches:
            for _m in _g.get('movies', []):
                xbmc.log('%s match for "%s": group=%r adapter=%s title=%r year=%s url=%s' % (
                    ADDON_ID, title, _g.get('title'), _m.get('adapter_id'), _m.get('title'), _m.get('year'), _m.get('url')), xbmc.LOGINFO)
    except Exception:  # noqa: BLE001
        pass
    sources = []
    if matches and not cancelled:
        group = dict(matches[0])
        if len(matches) > 1:
            # ugyanaz a cím, de a források eltérő évszámot adnak (±1, pl. 2026 / 2025): nem külön film, egy csoport
            merged, seen_keys = [], set()
            for other in matches:
                for movie in other.get('movies', []):
                    key = (movie.get('adapter_id'), movie.get('url'))
                    if key not in seen_keys:
                        seen_keys.add(key)
                        merged.append(movie)
            group['movies'] = merged
        by_id = {adapter.adapter_id: adapter for adapter in ADAPTERS}
        tasks = [(movie, by_id.get(movie.get('adapter_id'))) for movie in group.get('movies', [])]
        tasks = [(movie, adapter) for movie, adapter in tasks if adapter]
        seen = set()
        task_names = {adapter.name for _, adapter in tasks}
        for adapter in ADAPTERS:
            if adapter.name in task_names:
                adapter_mark(progress, adapter.name, 'busy', None, 'hostok olvasása...')
            elif found_counts.get(adapter.name):
                adapter_mark(progress, adapter.name, 'none', None, 'más című találat')
        row_counts = {}
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(3, len(tasks)))) as executor:
                futures = {}
                for movie, adapter in tasks:
                    pre = early.get((movie.get('adapter_id'), movie.get('url')))
                    if pre:
                        futures[pre[0]] = (movie, adapter, pre[1])
                    else:
                        futures[executor.submit(_screened_sources, adapter, movie)] = (movie, adapter, time.monotonic())
                completed = 0
                remaining = set(futures)
                while remaining:
                    if progress.iscanceled():
                        cancelled = True
                        for pending in remaining:
                            pending.cancel()
                        break
                    done, remaining = concurrent.futures.wait(
                        remaining, timeout=0.4, return_when=concurrent.futures.FIRST_COMPLETED
                    )
                    if not done:
                        update_source_progress(
                            progress, 25 + int(75 * completed / max(1, len(tasks))),
                            pending_activity(futures, remaining, 1),
                            completed, len(tasks), counts, 'HOSTOK KIOLVASÁSA'
                        )
                        continue
                    for future in done:
                        movie, adapter, started_at = futures[future]
                        adapter_error = ''
                        try:
                            found = future.result() or []
                            found = filter_source_records(found)
                            xbmc.log(
                                '%s PERF source_list adapter=%s elapsed=%.2fs rows=%d' %
                                (ADDON_ID, adapter.adapter_id, time.monotonic() - started_at, len(found)),
                                xbmc.LOGINFO
                            )
                            accepted = []
                            for source in found:
                                source['adapter_name'] = source.get('adapter_name') or adapter.name
                                key = (
                                    source['adapter_name'], str(source.get('host', '')).casefold(),
                                    str(source.get('quality', '')).casefold(), str(source.get('language', '')).casefold(),
                                    str(source.get('source_url') or source.get('source_page_url') or source.get('play_url', '')).casefold()
                                )
                                if key not in seen:
                                    seen.add(key)
                                    sources.append(source)
                                    accepted.append(source)
                            add_quality_counts(counts, accepted)
                            row_counts[adapter.name] = row_counts.get(adapter.name, 0) + len(accepted)
                            adapter_mark(progress, adapter.name, 'done' if row_counts[adapter.name] else 'none',
                                         row_counts[adapter.name] or None,
                                         'host' if row_counts[adapter.name] else 'nincs host')
                        except Exception as exc:
                            adapter_error = str(exc)
                            errors.append('%s: %s' % (adapter.name, exc))
                            xbmc.log('%s source listing failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
                            adapter_mark(progress, adapter.name, 'error')
                        completed += 1
                        status = ('Hiba: %s — %s' % (adapter.name, adapter_error[:100])) if adapter_error else \
                            ('Kész: %s · %d host' % (adapter.name, len(found)))
                        if remaining:
                            status += ' · ' + pending_activity(futures, remaining, 1)
                        update_source_progress(
                            progress, 25 + int(75 * completed / max(1, len(tasks))), status,
                            completed, len(tasks), counts, 'HOSTOK KIOLVASÁSA'
                        )
        except Exception as exc:
            errors.append('Forráslista: %s' % exc)
            xbmc.log('%s progress/source error: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
    _stop_pool(early_pool)
    if sources and not cancelled:
        try:
            update_source_progress(progress, 100, 'kész: %d találat' % len(sources), 1, 1, counts, 'KÉSZ')
            time.sleep(0.8)      # a pillanat, amíg a végső darabszám látszik
        except Exception:  # noqa: BLE001
            pass
    progress.close()

    if not cancelled:
        try:
            save_host_cache(title, path, sources, requested_year)
        except (OSError, TypeError, ValueError) as exc:
            xbmc.log('%s host cache save failed: %s' % (ADDON_ID, exc), xbmc.LOGWARNING)
    return render_host_rows(title, sources, cancelled, errors)


def add_adapter_hosts(title, path, requested_year=''):
    return _add_adapter_hosts(title, path, requested_year)


def render_host_rows(title, sources, cancelled=False, errors=None):
    errors = errors or []
    sources = sorted(sources, key=source_quality_sort_key)
    header = xbmcgui.ListItem(label='[COLOR FF65758B]--- %s | FILMHOSTOK ---[/COLOR]' % title)
    header.setProperty('IsPlayable', 'false')
    xbmcplugin.addDirectoryItem(HANDLE, plugin_url('noop'), header, False)
    if not sources:
        message = 'Nem találtam elérhető hostot ehhez a filmhez.'
        if cancelled:
            message = 'A hostkeresést megszakítottad.'
        elif errors:
            message += ' Egyes adapterek nem válaszoltak.'
        item = xbmcgui.ListItem(label='[COLOR FF9AA6B2]%s[/COLOR]' % message)
        item.setProperty('IsPlayable', 'false')
        xbmcplugin.addDirectoryItem(HANDLE, plugin_url('noop'), item, False)
        return

    token = save_source_queue(title, sources)
    if len(sources) == 1:
        from resources.lib.hosts import autoplay_single
        autoplay_single(plugin_url('play_sources', token=token, index=0))
        return
    from resources.lib.hosts import build_host_item, _stats_load
    stats = _stats_load()
    for index, source in enumerate(sources):
        item = build_host_item(source, title, {}, stats)
        xbmcplugin.addDirectoryItem(HANDLE, plugin_url('play_sources', token=token, index=index), item, False)
    if errors:
        error_text = '; '.join(
            re.sub(r'\[/?COLOR[^\]]*\]', '', str(error)).replace('\n', ' ')[:100]
            for error in errors[:4]
        )
        item = xbmcgui.ListItem(
            label='[COLOR FFFF7777]Nem válaszoló forrásadapter(ek): %s[/COLOR]' % error_text
        )
        item.setProperty('IsPlayable', 'false')
        xbmcplugin.addDirectoryItem(HANDLE, plugin_url('noop'), item, False)


def resolved_stream_url(result):
    if isinstance(result, dict):
        result = result.get('url') or result.get('stream_url') or ''
    elif isinstance(result, (tuple, list)):
        result = result[0] if result else ''
    if isinstance(result, str) and result.startswith(('http://', 'https://')):
        return result
    return ''


DEAD_VIDEO_MARKERS = (
    'video not found', 'file not found', 'video has been removed',
    'file has been removed', 'video has been deleted', 'file has been deleted',
    'this video is unavailable', 'this file is no longer available',
    'requested video is unavailable', 'no such video'
)
# Only genuine challenge-page markers: a bare 'captcha' appears in the scripts of normal player pages (e.g. Videa)
CLOUDFLARE_MARKERS = ('cf-chl-', 'just a moment...', 'checking your browser', 'attention required! | cloudflare')


def probe_source_page(url, timeout=4):
    """Quickly reject unreachable, deleted, or challenge pages without bypassing them."""
    if not url or not url.startswith(('http://', 'https://')):
        return False, 'érvénytelen embed URL'
    request = Request(url, headers={
        'User-Agent': 'Mozilla/5.0 (Kodi; plugin.video.mozipremierek/1.8.4)',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'
    })
    try:
        with urlopen(request, timeout=timeout) as response:
            status = response.getcode()
            body = response.read(8192).decode('utf-8', 'ignore').lower()
            if status >= 400:
                return False, 'HTTP %d' % status
    except HTTPError as exc:
        return False, 'HTTP %d' % exc.code
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        return False, 'kapcsolati hiba/időtúllépés: %s' % exc
    if any(marker in body for marker in CLOUDFLARE_MARKERS):
        return False, 'ellenőrző oldal; megkerülést nem végzünk'
    if any(marker in body for marker in DEAD_VIDEO_MARKERS):
        return False, 'a videóoldal törölt vagy nem elérhető videót jelez'
    if not body.strip():
        return False, 'üres válasz'
    return True, 'OK'


def _probe_source_page_in_worker(source_url, result_queue):
    global BACKGROUND_WORKER_COUNT
    try:
        result = probe_source_page(source_url)
    except Exception as exc:
        result = (False, 'ellenőrzési hiba: %s' % exc)
    finally:
        with BACKGROUND_WORKER_LOCK:
            BACKGROUND_WORKER_COUNT = max(0, BACKGROUND_WORKER_COUNT - 1)
    result_queue.put(result)


def probe_source_page_with_timeout(source_url, progress, percent, attempt, total, adapter_name, host, timeout=4):
    """Probe an embed in the background so a slow host cannot block Kodi's UI thread."""
    global BACKGROUND_WORKER_COUNT
    with BACKGROUND_WORKER_LOCK:
        if BACKGROUND_WORKER_COUNT >= MAX_BACKGROUND_WORKERS:
            return False, 'korábbi háttérkérés még fut; host átugorva', False
        BACKGROUND_WORKER_COUNT += 1
    result_queue = queue.Queue(maxsize=1)
    worker = threading.Thread(
        target=_probe_source_page_in_worker, args=(source_url, result_queue),
        name='MozipremierekEmbedProbe', daemon=True
    )
    try:
        worker.start()
    except Exception as exc:
        with BACKGROUND_WORKER_LOCK:
            BACKGROUND_WORKER_COUNT = max(0, BACKGROUND_WORKER_COUNT - 1)
        return False, 'az embed ellenőrző szál nem indítható: %s' % exc, False
    started = time.monotonic()
    last_second = -1
    while True:
        if progress.iscanceled():
            return False, 'ellenőrzés megszakítva', True
        elapsed = time.monotonic() - started
        try:
            available, reason = result_queue.get(timeout=min(0.25, max(0.01, timeout - elapsed)))
            return available, reason, False
        except queue.Empty:
            elapsed = time.monotonic() - started
            if elapsed >= timeout:
                try:
                    available, reason = result_queue.get_nowait()
                    return available, reason, False
                except queue.Empty:
                    return False, 'embed-ellenőrzés időtúllépés (%d mp)' % timeout, False
            second = int(elapsed)
            if second != last_second:
                last_second = second
                progress.update(
                    percent,
                    '[COLOR FFE6ECF2]Host-próba:[/COLOR] [COLOR FFFF9E64]%d/%d[/COLOR]\n'
                    '[COLOR FF72D5C9]%s[/COLOR]  |  [COLOR FFD9B15F]%s[/COLOR]\n'
                    '[COLOR FFE6ECF2]Embed elérhetőség ellenőrzése: %d/%d mp[/COLOR]' % (
                        attempt, total, adapter_name, host, second, timeout
                    )
                )


def is_unavailable_or_stalled_error(errors):
    """Do not re-delegate a URL after a definitive missing-link or timeout result."""
    text = ' '.join(str(error or '') for error in (errors or [])).lower()
    markers = (
        'video link not found', 'video not found', 'file not found', 'link not found',
        'removed', 'deleted', 'unavailable', 'no longer available', '404', '410',
        'timeout', 'timed out', 'időtúllépés', 'cloudflare', 'captcha', 'verification'
    )
    return any(marker in text for marker in markers)


STREAM_SUBTITLES = {}     # resolved stream url -> subtitle urls the host published (Voe, Videa ...)


def _resolve_source_in_worker(source_url, result_queue):
    global BACKGROUND_WORKER_COUNT
    errors = []
    stream = ''
    try:
        if resolveurl:
            try:
                from resources.lib.hosts import resolve_with_subtitles
                stream, tracks = resolve_with_subtitles(source_url)
                if stream and tracks:
                    STREAM_SUBTITLES[stream] = tracks
            except Exception as exc:
                stream = ''
                errors.append('ResolveURL (felirat): %s' % exc)
        if not stream and zidervisionurlresolver:
            try:
                stream = resolved_stream_url(zidervisionurlresolver.resolve(source_url))
            except Exception as exc:
                errors.append('ZiDERViSiON: %s' % exc)
        if not stream and resolveurl:
            try:
                media = resolveurl.HostedMediaFile(source_url)
                if media and media.valid_url():
                    stream = resolved_stream_url(media.resolve())
            except Exception as exc:
                errors.append('ResolveURL: %s' % exc)
        result = (stream, errors)
    except Exception as exc:
        result = ('', errors + ['feloldó hiba: %s' % exc])
    finally:
        with BACKGROUND_WORKER_LOCK:
            BACKGROUND_WORKER_COUNT = max(0, BACKGROUND_WORKER_COUNT - 1)
    result_queue.put(result)


def resolve_source_with_timeout(source_url, progress, percent, attempt, total, adapter_name, host, timeout=15):
    """Run resolver network work off the UI path, updating/canceling progress while waiting."""
    global BACKGROUND_WORKER_COUNT
    with BACKGROUND_WORKER_LOCK:
        if BACKGROUND_WORKER_COUNT >= MAX_BACKGROUND_WORKERS:
            return '', False, ['Korábbi feloldás még fut; ezt a hostot átugrom']
        BACKGROUND_WORKER_COUNT += 1
    result_queue = queue.Queue(maxsize=1)
    worker = threading.Thread(
        target=_resolve_source_in_worker, args=(source_url, result_queue),
        name='MozipremierekResolver', daemon=True
    )
    try:
        worker.start()
    except Exception as exc:
        with BACKGROUND_WORKER_LOCK:
            BACKGROUND_WORKER_COUNT = max(0, BACKGROUND_WORKER_COUNT - 1)
        return '', False, ['A resolver szál nem indítható: %s' % exc]
    started = time.monotonic()
    last_second = -1
    while True:
        if progress.iscanceled():
            return '', True, []
        elapsed = time.monotonic() - started
        try:
            stream, errors = result_queue.get(timeout=min(0.25, max(0.01, timeout - elapsed)))
            return stream, False, errors
        except queue.Empty:
            elapsed = time.monotonic() - started
            if elapsed >= timeout:
                try:
                    stream, errors = result_queue.get_nowait()
                    return stream, False, errors
                except queue.Empty:
                    return '', False, ['ResolveURL időtúllépés (%d mp)' % timeout]
            second = int(elapsed)
            if second != last_second:
                last_second = second
                progress.update(
                    percent,
                    '[COLOR FFE6ECF2]Host-próba:[/COLOR] [COLOR FFFF9E64]%d/%d[/COLOR]\n'
                    '[COLOR FF72D5C9]%s[/COLOR]  |  [COLOR FFD9B15F]%s[/COLOR]\n'
                    '[COLOR FFE6ECF2]Resolver folyamatban: %d/%d mp[/COLOR]' % (
                        attempt, total, adapter_name, host, second, timeout
                    )
                )


def play_sources(token, start_index):
    """Start with the clicked row, then move to later rows only on a resolve failure."""
    queue = load_source_queue(token)
    if not queue:
        xbmcgui.Dialog().notification('Mozipremierek.hu', 'A forráslista lejárt; nyisd meg újra a filmet.', xbmcgui.NOTIFICATION_WARNING)
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    title = queue.get('title', 'Film')
    sources = queue['sources']
    try:
        start_index = max(0, int(start_index))
    except (TypeError, ValueError):
        start_index = 0
    if start_index >= len(sources):
        xbmcgui.Dialog().notification('Mozipremierek.hu', 'A kiválasztott forrássor már nem érhető el.', xbmcgui.NOTIFICATION_WARNING)
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return

    if sources[start_index].get('open_url'):
        # másik bővítmény saját nézete (pl. NetMozi): megnyitás, nem lejátszás; folyamatjelző nélkül
        xbmc.log('%s opening %s for row %d' % (ADDON_ID, sources[start_index].get('adapter_name', ''), start_index + 1), xbmc.LOGINFO)
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        time.sleep(0.4)
        deadline = time.time() + 4
        while time.time() < deadline and xbmc.getCondVisibility(
                'System.HasModalDialog | Window.IsActive(busydialog) | Window.IsActive(busydialognocancel)'):
            time.sleep(0.15)
        xbmc.executebuiltin('ActivateWindow(Videos,"%s",return)' % sources[start_index]['open_url'])
        return

    progress = BackgroundProgress('Forrás ellenőrzése - %s' % title, 'Lejátszható host keresése indul...')
    remaining = len(sources) - start_index
    cancelled = False
    try:
        for offset, index in enumerate(range(start_index, len(sources))):
            if progress.iscanceled():
                cancelled = True
                break
            source = sources[index]
            host = str(source.get('host', 'ismeretlen host'))
            if source_is_blocked(source):
                xbmc.log('%s skipped blacklisted playback host=%s' % (ADDON_ID, host), xbmc.LOGINFO)
                continue
            adapter_name = str(source.get('adapter_name', 'forrás'))
            source_url = source.get('source_url', '')
            percent = int(offset * 100 / max(1, remaining))
            progress.update(
                percent,
                '[COLOR FFE6ECF2]Host-próba:[/COLOR] [COLOR FFFF9E64]%d/%d[/COLOR]\n'
                '[COLOR FF72D5C9]%s[/COLOR]  |  [COLOR FFD9B15F]%s[/COLOR]\n'
                '[COLOR FFE6ECF2]Embed betöltése, feloldás és elérhetőség ellenőrzése...[/COLOR]' % (
                    offset + 1, remaining, adapter_name, host
                )
            )
            xbmc.log('%s trying row %d/%d (%s / %s)' % (ADDON_ID, index + 1, len(sources), adapter_name, host), xbmc.LOGINFO)
            if not source_url:
                adapter_id = source.get('adapter_id', '')
                adapter = next((item for item in ADAPTERS if item.adapter_id == adapter_id), None)
                source_resolver = getattr(adapter, 'resolve_source_url', None) if adapter else None
                if source_resolver:
                    try:
                        source_url = source_resolver(source) or ''
                    except Exception as exc:
                        error_text = str(exc)
                        xbmc.log('%s embed extraction failed at row %d (%s / %s): %s' % (ADDON_ID, index + 1, adapter_name, host, exc), xbmc.LOGWARNING)
                        lowered_error = error_text.lower()
                        if any(marker in lowered_error for marker in ('cloudflare', 'verification', 'captcha')):
                            status = 'Cloudflare/ellenőrző oldal - nem kerüljük meg; következő forrás...'
                        elif '404' in lowered_error:
                            status = 'A beküldött link 404-es; következő host...'
                        else:
                            status = 'A link lekérése nem sikerült; következő host...'
                        progress.update(
                            percent,
                            '[COLOR FFE6ECF2]Host-próba:[/COLOR] [COLOR FFFF9E64]%d/%d[/COLOR]\n'
                            '[COLOR FF72D5C9]%s[/COLOR]  |  [COLOR FFD9B15F]%s[/COLOR]\n'
                            '[COLOR FFFF7777]%s[/COLOR]' % (offset + 1, remaining, adapter_name, host, status)
                        )
                        if is_unavailable_or_stalled_error([error_text]):
                            continue
                        if source.get('parent_resolve_only'):
                            continue
                    if source_url:
                        embed_host = urlparse(source_url).netloc
                        progress.update(
                            percent,
                            '[COLOR FFE6ECF2]Host-próba:[/COLOR] [COLOR FFFF9E64]%d/%d[/COLOR]\n'
                            '[COLOR FF72D5C9]%s[/COLOR]  |  [COLOR FFD9B15F]%s => %s[/COLOR]\n'
                            '[COLOR FFE6ECF2]Feloldás és elérhetőség ellenőrzése...[/COLOR]' % (
                                offset + 1, remaining, adapter_name, host, embed_host
                            )
                        )
                        xbmc.log('%s extracted embed at row %d: %s' % (ADDON_ID, index + 1, embed_host), xbmc.LOGINFO)
                    elif source.get('parent_resolve_only'):
                        progress.update(
                            percent,
                            '[COLOR FFE6ECF2]Host-próba:[/COLOR] [COLOR FFFF9E64]%d/%d[/COLOR]\n'
                            '[COLOR FF72D5C9]%s[/COLOR]  |  [COLOR FFD9B15F]%s[/COLOR]\n'
                            '[COLOR FFFF7777]Nem érkezett használható embed URL; következő host...[/COLOR]' % (
                                offset + 1, remaining, adapter_name, host
                            )
                        )
                        continue
            if source_url and not source.get('direct_stream'):
                progress.update(
                    percent,
                    '[COLOR FFE6ECF2]Host-próba:[/COLOR] [COLOR FFFF9E64]%d/%d[/COLOR]\n'
                    '[COLOR FF72D5C9]%s[/COLOR]  |  [COLOR FFD9B15F]%s[/COLOR]\n'
                    '[COLOR FFE6ECF2]Embed gyors elérhetőség-ellenőrzése...[/COLOR]' % (
                        offset + 1, remaining, adapter_name, host
                    )
                )
                page_available, page_reason, probe_cancelled = probe_source_page_with_timeout(
                    source_url, progress, percent, offset + 1, remaining,
                    adapter_name, host, timeout=4
                )
                if probe_cancelled:
                    cancelled = True
                    break
                if not page_available:
                    xbmc.log(
                        '%s skipped unavailable embed at row %d (%s / %s): %s' %
                        (ADDON_ID, index + 1, adapter_name, host, page_reason), xbmc.LOGINFO
                    )
                    progress.update(
                        percent,
                        '[COLOR FFE6ECF2]Host-próba:[/COLOR] [COLOR FFFF9E64]%d/%d[/COLOR]\n'
                        '[COLOR FF72D5C9]%s[/COLOR]  |  [COLOR FFD9B15F]%s[/COLOR]\n'
                        '[COLOR FFFF7777]%s; következő host...[/COLOR]' % (
                            offset + 1, remaining, adapter_name, host, page_reason
                        )
                    )
                    continue
            stream = ''
            if source_url and source.get('direct_stream') and source_url.startswith(('http://', 'https://')):
                stream = source_url
            elif source_url and (zidervisionurlresolver or resolveurl):
                stream, resolver_cancelled, resolver_errors = resolve_source_with_timeout(
                    source_url, progress, percent, offset + 1, remaining,
                    adapter_name, host, timeout=15
                )
                if resolver_cancelled:
                    cancelled = True
                    break
                for error in resolver_errors:
                    xbmc.log(
                        '%s resolver failed at row %d (%s / %s): %s' %
                        (ADDON_ID, index + 1, adapter_name, host, error), xbmc.LOGWARNING
                    )
                if not stream and resolver_errors:
                    progress.update(
                        percent,
                        '[COLOR FFE6ECF2]Host-próba:[/COLOR] [COLOR FFFF9E64]%d/%d[/COLOR]\n'
                        '[COLOR FF72D5C9]%s[/COLOR]  |  [COLOR FFD9B15F]%s[/COLOR]\n'
                        '[COLOR FFFF7777]%s; következő host...[/COLOR]' % (
                            offset + 1, remaining, adapter_name, host, resolver_errors[-1]
                        )
                    )
                    if is_unavailable_or_stalled_error(resolver_errors):
                        xbmc.log(
                            '%s will not delegate failed direct URL at row %d to source addon: definitive missing/stalled link' %
                            (ADDON_ID, index + 1), xbmc.LOGINFO
                        )
                        continue
            elif source_url and source.get('allow_raw_source') and source_url.startswith(('http://', 'https://')):
                # FilmDepo's supplied addon also passes the player URL through unchanged
                # when ResolveURL is not installed; availability checking still guards it.
                stream = source_url
            if stream:
                if stream_is_available(stream):
                    xbmc.log('%s resolved row %d (%s / %s)' % (ADDON_ID, index + 1, adapter_name, host), xbmc.LOGINFO)
                    progress.update(100, '[COLOR FF55C7C2]Forrás használható - lejátszás indítása:[/COLOR] [COLOR FFD9B15F]%s[/COLOR]' % host)
                    item = xbmcgui.ListItem(label=title, path=stream)
                    item.setProperty('IsPlayable', 'true')
                    set_video_info(item, {'title': title, 'mediatype': 'movie'})
                    tracks = STREAM_SUBTITLES.get(stream)
                    if tracks:
                        item.setSubtitles(tracks)
                        xbmc.log('%s %d subtitle track(s) passed to the player' % (ADDON_ID, len(tracks)), xbmc.LOGINFO)
                    xbmcplugin.setResolvedUrl(HANDLE, True, item)
                    try:
                        from resources.lib.hosts import playing_notice
                        playing_notice(host, adapter_name, source, tracks)
                    except Exception:  # noqa: BLE001
                        pass
                    return
                xbmc.log('%s resolved stream unavailable at row %d (%s / %s); continuing' % (ADDON_ID, index + 1, adapter_name, host), xbmc.LOGINFO)
                try:
                    from resources.lib.hosts import record_host_result
                    record_host_result(host, False)
                except Exception:  # noqa: BLE001
                    pass
                progress.update(
                    percent,
                    '[COLOR FFE6ECF2]Host-próba:[/COLOR] [COLOR FFFF9E64]%d/%d[/COLOR]\n'
                    '[COLOR FF72D5C9]%s[/COLOR]  |  [COLOR FFD9B15F]%s[/COLOR]\n'
                    '[COLOR FFFF7777]A feloldott stream nem elérhető; következő host...[/COLOR]' % (
                        offset + 1, remaining, adapter_name, host
                    )
                )
                continue
            if source_url:
                xbmc.log('%s direct source unavailable at row %d (%s / %s); continuing' % (ADDON_ID, index + 1, adapter_name, host), xbmc.LOGINFO)
                if source.get('parent_resolve_only') and (source.get('direct_stream') or source.get('allow_raw_source') or zidervisionurlresolver or resolveurl):
                    continue

            # Preserve row identity: delegate only to this row's own player route.
            fallback = source.get('play_url', '')
            if not fallback.startswith('plugin://'):
                continue
            addon_id = fallback[len('plugin://'):].split('/', 1)[0]
            if addon_id and not xbmc.getCondVisibility('System.HasAddon(%s)' % addon_id):
                xbmc.log('%s skipped row %d (%s / %s): required addon %s is not installed' % (ADDON_ID, index + 1, adapter_name, host, addon_id), xbmc.LOGWARNING)
                continue
            xbmc.log('%s handing off clicked/fallback row %d (%s / %s) to %s' % (ADDON_ID, index + 1, adapter_name, host, addon_id), xbmc.LOGINFO)
            progress.update(100, '[COLOR FF55C7C2]Host átadása a lejátszónak:[/COLOR] [COLOR FFD9B15F]%s[/COLOR]' % host)
            xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
            xbmc.executebuiltin('PlayMedia(%s)' % fallback)
            return
        if cancelled:
            xbmcgui.Dialog().notification('Mozipremierek.hu', 'A hostpróba megszakadt a Kodi leállításakor.', xbmcgui.NOTIFICATION_INFO)
            xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        else:
            xbmcgui.Dialog().notification('Mozipremierek.hu', 'Egyik hostot sem sikerült feloldani.', xbmcgui.NOTIFICATION_ERROR, 4500)
            xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
    finally:
        progress.close()
        try:
            from resources.lib.hosts import run_pending_report
            run_pending_report()
        except Exception:  # noqa: BLE001
            pass


_IMAGE_EXT = ('.svg', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico', '.bmp')


def stream_is_available(url):
    """Validate status, payload markers and HLS header before handing a stream to Kodi."""
    target = url
    headers = {'User-Agent': 'Mozilla/5.0 (Kodi; plugin.video.mozipremierek/1.8.4)', 'Range': 'bytes=0-8191'}
    if '|' in url:
        target, raw_headers = url.split('|', 1)
        for key, values in parse_qs(raw_headers, keep_blank_values=True).items():
            if values:
                headers[key] = values[-1]
        headers['Range'] = 'bytes=0-8191'
    if target.split('?', 1)[0].lower().endswith(_IMAGE_EXT):
        return False        # a logo/poster is not a video (e.g. a resolver that picked the wrong file)
    request = Request(target, headers=headers)
    try:
        with urlopen(request, timeout=5) as response:
            content_type = response.headers.get('Content-Type', '').lower()
            if content_type.startswith('image/'):
                return False
            if response.getcode() >= 400:
                return False
            sample = response.read(8192)
            if not sample:
                return False
            text = sample.decode('utf-8', 'ignore').lower().lstrip('\ufeff \r\n\t')
            if any(marker in text for marker in DEAD_VIDEO_MARKERS):
                return False
            is_hls = 'mpegurl' in content_type or target.split('?', 1)[0].lower().endswith('.m3u8')
            if is_hls:
                return '#extm3u' in text
            if any(marker in content_type for marker in ('text/html', 'application/json', 'text/plain')):
                return False
            if text.startswith(('<!doctype html', '<html', '{')):
                return False
            return True
    except HTTPError as exc:
        return False
    except (URLError, TimeoutError, OSError, ValueError):
        return False


def show_info(path):
    if not path.startswith('/movie/'):
        raise RuntimeError('Érvénytelen film-adatlap.')
    parser = parse_page(path)
    title = parser.page_title or 'Film adatlap'
    description = parser.description
    # The site's meta description begins with year/rating/genre/runtime metadata.
    parts = description.split(' - ', 4)
    short_description = parts[4].strip() if len(parts) > 4 else description
    plot = parser.plot or short_description
    genres = ', '.join(dict.fromkeys(g['label'] for g in parser.genres if g.get('label')))
    content = []
    if short_description:
        content.append('Rövid leírás\n' + short_description)
    if plot:
        content.append('Részletes leírás\n' + plot)
    if genres:
        content.append('Műfajok\n' + genres)
    if not content:
        content.append('Ehhez a filmhez nem található leírás a weboldalon.')
    xbmcgui.Dialog().textviewer(title, '\n\n'.join(content))
    xbmcplugin.endOfDirectory(HANDLE, succeeded=True)


def show_webpage(path):
    url = urljoin(BASE, path or '/')
    xbmcgui.Dialog().textviewer('Mozipremierek.hu adatlap', url)
    xbmcplugin.endOfDirectory(HANDLE, succeeded=True)


def search_stb(title):
    query = (title or '').strip()
    if not query:
        keyboard = xbmc.Keyboard('', 'Keresési kifejezés:')
        keyboard.doModal()
        if keyboard.isConfirmed():
            query = keyboard.getText().strip()
        else:
            return
    if not query:
        xbmcgui.Dialog().notification(
            'Mozipremierek.hu', 'Nincs megadva keresési kifejezés', xbmcgui.NOTIFICATION_WARNING
        )
        return
    if not xbmc.getCondVisibility('System.HasAddon(plugin.video.stb_hu)'):
        xbmcgui.Dialog().notification(
            'Mozipremierek.hu', 'A kereséshez telepítsd a plugin.video.stb_hu kiegészítőt.',
            xbmcgui.NOTIFICATION_WARNING
        )
        return
    stb_path = 'plugin://plugin.video.stb_hu/?action=get_search_items&search_text=%s' % quote_plus(query)
    xbmc.executebuiltin('Container.Update(%s)' % stb_path)


def play_trailer(video_id):
    if not re.match(r'^[A-Za-z0-9_-]{6,20}$', video_id or ''):
        raise RuntimeError('Érvénytelen YouTube-azonosító.')
    if not xbmc.getCondVisibility('System.HasAddon(plugin.video.youtube)'):
        xbmcgui.Dialog().ok('Hiányzó kiegészítő', 'Az előzetes lejátszásához telepítsd a Kodi YouTube kiegészítőjét (plugin.video.youtube).')
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    item = xbmcgui.ListItem(path='plugin://plugin.video.youtube/play/?video_id=' + video_id)
    item.setProperty('IsPlayable', 'true')
    xbmcplugin.setResolvedUrl(HANDLE, True, item)


def main(paramstring=None):
    if paramstring is None:
        paramstring = sys.argv[2][1:] if len(sys.argv) > 2 and sys.argv[2] else ''
    params = parse_qs(paramstring)
    action = params.get('action', ['root'])[0]
    path = params.get('path', [''])[0]
    provider = params.get('provider', [''])[0]
    year = params.get('year', [str(datetime.date.today().year)])[0]
    mode = params.get('mode', [''])[0]
    page = params.get('page', ['1'])[0]
    title = params.get('title', [''])[0]
    try:
        if action == 'root':
            show_root()
        elif action == 'years':
            show_years()
        elif action == 'genres':
            show_genres(mode, year)
        elif action == 'providers':
            show_providers(year)
        elif action == 'list':
            show_list(path, provider, page)
        elif action == 'latest':
            show_latest()
        elif action == 'soon':
            show_soon(page)
        elif action == 'movie':
            show_movie(path, params.get('year', [''])[0])
        elif action == 'info':
            show_info(path)
        elif action == 'webpage':
            show_webpage(path)
        elif action == 'search_stb':
            search_stb(title)
        elif action == 'play_sources':
            play_sources(params.get('token', [''])[0], params.get('index', ['0'])[0])
        elif action == 'noop':
            xbmcplugin.endOfDirectory(HANDLE, succeeded=True)
        elif action == 'play':
            play_trailer(params.get('video_id', [''])[0])
        else:
            show_root()
    except Exception as exc:
        xbmc.log('%s error: %s' % (ADDON_ID, exc), xbmc.LOGERROR)
        xbmcgui.Dialog().ok('Mozipremierek.hu', str(exc))
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)


if __name__ == '__main__':
    main()
