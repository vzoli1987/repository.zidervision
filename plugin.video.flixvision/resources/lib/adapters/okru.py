# -*- coding: utf-8 -*-
"""Adapter that searches ok.ru uploads by film title (like STB.hu does for Videa).

Search : GET https://ok.ru/video/search/<query>  -> <video-search-result data-props="{...videos:{list:[...]}}">
         every entry has name, movie.id, movie.duration (ms), movie.height
Play   : https://ok.ru/video/<id> (ResolveURL's OK.ru resolver)
Only feature-length uploads (>= 60 min) whose title contains every word of the searched title are kept;
a title that names a different year, trailers, reviews and series episodes are dropped.
"""
from __future__ import absolute_import

import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from urllib.parse import quote

from .base import Adapter, memoize_matches, alt_title, with_alt
from .stb import quality_language
from ..net import SourceUnavailable, get

try:
    import xbmc
except ImportError:  # pragma: no cover - unit tests without Kodi
    xbmc = None

BASE = 'https://ok.ru'
ADAPTER_ID = 'okru'
SITE_NAME = 'OK.RU'
MIN_MINUTES = 60
MAX_ROWS = 6
PROPS = re.compile(r'<video-search-result\b[^>]*\bdata-props="([^"]+)"')
YEAR = re.compile(r'(?<!\d)((?:19|20)\d{2})(?!\d)')
EPISODE = re.compile(r's\d{1,2}\s?e\d{1,3}|\d{1,2}\s?evad\s?\d{1,3}\s?resz|\bresz\b|\bepizod|\bepisode', re.I)
JUNK = re.compile(r'trailer|elozetes|fragman|teaser|\bost\b|soundtrack|kritika|review|jatek|gameplay|walkthrough|'
                  r'making of|behind the scenes|jelenet|\bclip\b|reakcio|reaction|\bshorts?\b|'
                  r'\bmusic\b|\bzene|\balbum|\bscore\b|koncert|concert|lyrics|dalszoveg|\bmix\b|theme song|'
                  r'zeneszerzo|composer|morricone|hans zimmer|john williams|vangelis|hanganyag', re.I)


def _ascii(value):
    return unicodedata.normalize('NFKD', value or '').encode('ascii', 'ignore').decode('ascii').lower()


def _words(value):
    return re.findall(r'[a-z0-9]+', _ascii(value))


def _log(message):
    if xbmc is not None:
        xbmc.log('[plugin.video.flixvision] OK.RU: %s' % message, xbmc.LOGINFO)


def _runtime_of(metadata):
    """A film ismert játékideje percben (a metaadat 'duration' másodperc), vagy 0."""
    try:
        value = float((metadata or {}).get('duration') or 0)
    except (TypeError, ValueError):
        return 0
    return int(round(value / 60.0)) if value >= 600 else 0


def _year_of(value):
    match = YEAR.search(str(value or ''))
    return int(match.group(1)) if match else 0


def _fetch_list(query):
    body, _final = get('%s/video/search/%s' % (BASE, quote(query, safe='')), headers={'Referer': BASE + '/video/'})
    match = PROPS.search(body)
    if not match:
        _log('a keresőoldalon nincs találatlista (%s, méret %d)' % (query, len(body or '')))
        return []
    try:
        data = json.loads(unescape(match.group(1)))
        items = data['videos']['list']
    except (ValueError, KeyError, TypeError):
        _log('a találatlista nem olvasható (%s)' % query)
        return []
    out = []
    for item in items:
        movie = item.get('movie') if isinstance(item, dict) else None
        if not isinstance(movie, dict) or movie.get('blocked'):
            continue
        video_id = str(movie.get('id') or '')
        if not video_id.isdigit():
            continue
        out.append({'id': video_id, 'title': unescape(str(movie.get('title') or item.get('name') or '')),
                    'minutes': float(movie.get('duration') or 0) / 60000.0, 'height': int(movie.get('height') or 0)})
    return out


def _score(title):
    text = _ascii(title)
    score = 0
    if 'teljes' in text:
        score += 3
    if re.search(r'\bhun\b|magyar|szinkron', text):
        score += 3
    if 'felirat' in text or 'hunsub' in text:
        score += 1
    return score


def accept(video_title, minutes, words, year, runtime=0):
    """Játékfilm hosszú, a keresett cím minden szavát tartalmazó, nem előzetes/epizód/folytatás feltöltés?"""
    if minutes < MIN_MINUTES:
        return False
    text = _ascii(video_title)
    tokens = set(_words(video_title))
    if not set(words) <= tokens or EPISODE.search(text) or JUNK.search(text):
        return False
    years = {int(y) for y in YEAR.findall(video_title)}
    if year and years and not any(abs(y - year) <= 1 for y in years):
        return False
    # ismert játékidő esetén a feltöltés hossza is egyezzen (évszám nélküli címnél ez különbözteti meg az azonos című filmeket)
    if runtime and minutes and abs(minutes - runtime) > max(15.0, runtime * 0.22):
        return False
    # a címhez nem tartozó kis szám (pl. „... 5”) folytatásra utal; az „1” az első részt jelenti
    extra = [t for t in tokens - set(words) if t.isdigit() and len(t) <= 2 and t != '1']
    return not extra


@memoize_matches()
def matches(title, year, runtime=0):
    """[{id, title, minutes, height}] a címre/évre illeszkedő, játékfilm hosszú feltöltésekből."""
    words = _words(title)
    if not words:
        return []
    queries = ['%s %s teljes film' % (title, year) if year else '%s teljes film' % title, '%s magyarul' % title]
    with ThreadPoolExecutor(max_workers=2) as pool:
        lists = list(pool.map(lambda q: _safe_list(q), queries))
    seen, kept, total = set(), [], 0
    for items in lists:
        for item in items:
            total += 1
            if item['id'] in seen:
                continue
            seen.add(item['id'])
            if accept(item['title'], item['minutes'], words, year, runtime):
                kept.append(item)
    kept.sort(key=lambda it: (-_score(it['title']), -it['height']))
    _log('keresés „%s”%s: %d találat, %d egyezik' % (title, ' (%s)' % year if year else '', total, len(kept)))
    return kept[:MAX_ROWS]


def _safe_list(query):
    try:
        return _fetch_list(query)
    except SourceUnavailable as exc:
        _log('a keresés nem sikerült (%s): %s' % (query, exc))
        return []


def _quality(height, title):
    quality, _language = quality_language(title)
    if quality:
        return quality
    for limit, label in ((1080, '1080p'), (720, '720p'), (480, '480p')):
        if height >= limit:
            return label
    return ''


class OkRuAdapter(Adapter):
    adapter_id = ADAPTER_ID
    name = SITE_NAME

    def search(self, query):
        return self.search_with_meta(query, {})

    def search_with_meta(self, query, metadata):
        year = _year_of((metadata or {}).get('year'))
        alt = alt_title(query, metadata)
        runtime = _runtime_of(metadata)
        found = with_alt(matches, query, alt, year, runtime)
        if not found:
            return []
        return [{'title': ' '.join(query.split()), 'year': str(year or ''), 'url': '%s/video/search/%s' % (BASE, quote(query, safe='')),
                 'poster': '', 'plot': '', 'adapter_id': self.adapter_id, 'adapter_name': self.name,
                 'query': query, 'want_alt': alt, 'want_year': year, 'want_runtime': runtime}]

    def sources(self, movie):
        query = movie.get('query') or movie.get('title') or ''
        rows = []
        for item in with_alt(matches, query, movie.get('want_alt') or '', int(movie.get('want_year') or 0), int(movie.get('want_runtime') or 0)):
            _quality_label, language = quality_language(item['title'])
            rows.append({'found_title': item['title'],
                         'host': 'ok.ru', 'storage': '', 'quality': _quality(item['height'], item['title']),
                         'language': language, 'source_url': '%s/video/%s' % (BASE, item['id']),
                         'play_url': '', 'adapter_name': self.name, 'adapter_id': self.adapter_id})
        return rows


adapter = OkRuAdapter()
