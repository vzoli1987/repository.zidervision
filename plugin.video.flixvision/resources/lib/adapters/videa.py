# -*- coding: utf-8 -*-
"""Adapter that searches videa.hu uploads by film title (like INDAVIDEO / OK.RU / VK VIDEO).

Search : GET https://videa.hu/kereses/<cím>  -> div.videa-search-list-item cards:
         h2.title > a[href][title], div.length (ÓÓ:PP:MM)
Play   : the video page URL (ResolveURL / ZiderVision Videa resolver reads the stream from it)
Filtering is the same as the other upload sites: feature length, every title word present, no trailer/episode/sequel.
"""
from __future__ import absolute_import

import re
from html import unescape
from urllib.parse import quote

from resources.lib.lazy import BeautifulSoup

from .base import Adapter, memoize_matches, alt_title, with_alt
from .indavideo import _minutes
from .okru import _score, _words, _year_of, accept, _runtime_of
from .stb import quality_language
from ..net import SourceUnavailable, get

try:
    import xbmc
except ImportError:  # pragma: no cover - unit tests without Kodi
    xbmc = None

BASE = 'https://videa.hu'
ADAPTER_ID = 'videa'
SITE_NAME = 'VIDEA'
MAX_ROWS = 6
VIDEO_URL = re.compile(r'^https://videa\.hu/videok/[^\s?#]+$')


def _log(message):
    if xbmc is not None:
        xbmc.log('[plugin.video.flixvision] VIDEA: %s' % message, xbmc.LOGINFO)


_AGE_UNITS = (('perce', 1 / 525600.0), ('órája', 1 / 8760.0), ('napja', 1 / 365.0), ('hete', 7 / 365.0),
              ('hónapja', 1 / 12.0), ('éve', 1.0))


def _age_years(text):
    """A „4 éve / 10 hónapja / 2 hete” feltöltési kor években; None, ha nem olvasható."""
    text = ' '.join(str(text or '').split()).lower()
    match = re.match(r'^(\d+)\s+(\S+)', text)
    if not match:
        return None
    for unit, factor in _AGE_UNITS:
        if match.group(2).startswith(unit):
            return int(match.group(1)) * factor
    return None


def uploaded_before_film(item, year, now=None):
    """Egy videó nem készülhetett a film bemutatója előtt: a becsült feltöltési év korábbi, mint (filmév - 1) -> True."""
    import datetime
    age = item.get('age_years')
    if not year or age is None:
        return False
    today = now or datetime.date.today()
    estimate = today.year + today.timetuple().tm_yday / 366.0 - age
    return estimate < year - 1


def parse_page(body):
    """[{id (video page url), title, minutes, height}] a keresőoldalból."""
    out, seen = [], set()
    for card in BeautifulSoup(body or '', 'html.parser').find_all('div', class_='videa-search-list-item'):
        link = card.select_one('h2.title a[href]') or card.find('a', href=True)
        length = card.find('div', class_='length')
        if link is None:
            continue
        url = str(link.get('href') or '').split('?')[0].strip()
        title = ' '.join(unescape(str(link.get('title') or link.get_text() or '')).split())
        if not title or not VIDEO_URL.match(url) or url in seen:
            continue
        seen.add(url)
        age = card.select_one('.uploaded-at')
        out.append({'id': url, 'title': title, 'minutes': _minutes(length.get_text() if length else ''), 'height': 0,
                    'age_years': _age_years(age.get_text() if age else '')})
    return out


def _page(query):
    body, _final = get('%s/kereses/%s' % (BASE, quote(' '.join(query.split()))), headers={'Referer': BASE + '/'})
    return parse_page(body)


@memoize_matches()
def matches(title, year, runtime=0):
    words = _words(title)
    if not words:
        return []
    try:
        items = _page(title)
    except SourceUnavailable as exc:
        _log('a keresés nem sikerült (%s): %s' % (title, exc))
        return []
    kept = [item for item in items if accept(item['title'], item['minutes'], words, year, runtime)
            and not uploaded_before_film(item, year)]
    kept.sort(key=lambda it: -_score(it['title']))
    _log('keresés „%s”%s: %d találat, %d egyezik' % (title, ' (%s)' % year if year else '', len(items), len(kept)))
    return kept[:MAX_ROWS]


class VideaAdapter(Adapter):
    adapter_id = ADAPTER_ID
    name = SITE_NAME

    def search(self, query):
        return self.search_with_meta(query, {})

    def search_with_meta(self, query, metadata):
        year = _year_of((metadata or {}).get('year'))
        alt = alt_title(query, metadata)
        runtime = _runtime_of(metadata)
        if not with_alt(matches, query, alt, year, runtime):
            return []
        return [{'title': ' '.join(query.split()), 'year': str(year or ''), 'url': BASE + '/kereses/' + quote(query),
                 'poster': '', 'plot': '', 'adapter_id': self.adapter_id, 'adapter_name': self.name,
                 'query': query, 'want_alt': alt, 'want_year': year, 'want_runtime': runtime}]

    def sources(self, movie):
        query = movie.get('query') or movie.get('title') or ''
        rows = []
        for item in with_alt(matches, query, movie.get('want_alt') or '', int(movie.get('want_year') or 0), int(movie.get('want_runtime') or 0)):
            quality, language = quality_language(item['title'])
            rows.append({'found_title': item['title'],
                         'host': 'videa.hu', 'storage': '', 'quality': quality, 'language': language,
                         'source_url': item['id'], 'play_url': '', 'adapter_name': self.name,
                         'adapter_id': self.adapter_id})
        return rows


adapter = VideaAdapter()
