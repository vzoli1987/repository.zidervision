# -*- coding: utf-8 -*-
"""Adapter for filmi.hu (movies; plain HTML site).

Search : GET https://filmi.hu/?search=<cím>  -> div.card.tip cards (a „SOROZAT” jelölésű kártyák sorozatok);
         a találatok elől vannak, utánuk ajánlók jönnek, ezért csak a címre egyező kártyákat tartjuk meg
Source : GET /video/<id> -> <iframe data-src="..."> beágyazások (ResolveURL által ismert hostok, pl. videa.hu/player?v=...);
         a hirdetési keretek (a-ads) kimaradnak.
Belépés / captcha nincs; csak a nyilvános oldalt olvassa.
"""
from __future__ import absolute_import

import re
from html import unescape
from urllib.parse import quote_plus, urljoin, urlparse

from resources.lib.lazy import BeautifulSoup

from .base import Adapter, canonical_hostname
from .okru import _words, _year_of
from ..net import SourceUnavailable, get

try:
    import xbmc
except ImportError:  # pragma: no cover - unit tests without Kodi
    xbmc = None

BASE = 'https://filmi.hu'
ADAPTER_ID = 'filmi_hu'
SITE_NAME = 'FILMI.HU'
AD_HOSTS = ('a-ads.com', 'ad.', 'ads.', 'doubleclick', 'googlesyndication', 'adsterra')
MAX_RESULTS = 4


def _log(message):
    if xbmc is not None:
        xbmc.log('[plugin.video.flixvision] FILMI.HU: %s' % message, xbmc.LOGINFO)


def parse_cards(body):
    out = []
    for card in BeautifulSoup(body or '', 'html.parser').select('div.card.tip'):
        link = card.select_one('.card-title a[href]')
        if link is None:
            continue
        title = ' '.join(unescape(link.get_text() or '').split())
        href = str(link.get('href') or '').strip()
        year_tag = card.find('small', attrs={'title': re.compile('évjárat')})
        image = card.find('img')
        out.append({'title': title, 'url': urljoin(BASE + '/', href), 'year': _year_of(year_tag.get_text() if year_tag else ''),
                    'series': 'SOROZAT' in card.get_text(), 'poster': urljoin(BASE + '/', str(image.get('src') or image.get('data-src') or '')) if image else ''})
    return [item for item in out if item['title'] and re.search(r'/video/\d+', item['url'])]


def _is_ad(url):
    host = urlparse(url).netloc.lower()
    return any(marker in host for marker in AD_HOSTS)


def parse_embeds(body):
    out = []
    for frame in BeautifulSoup(body or '', 'html.parser').find_all('iframe'):
        src = str(frame.get('data-src') or frame.get('src') or '').strip()
        if not src:
            continue
        if src.startswith('//'):
            src = 'https:' + src
        if src.lower().startswith('http') and not _is_ad(src) and src not in out:
            out.append(src)
    return out


def matches(title, year):
    words = _words(title)
    if not words:
        return []
    try:
        body, _final = get('%s/?search=%s' % (BASE, quote_plus(' '.join(title.split()))), headers={'Referer': BASE + '/'})
    except SourceUnavailable as exc:
        _log('a keresés nem sikerült (%s): %s' % (title, exc))
        return []
    kept = []
    for card in parse_cards(body):
        if card['series'] or _words(card['title']) != words:
            continue
        if year and card['year'] and abs(card['year'] - year) > 1:
            continue
        kept.append(card)
    _log('keresés „%s”%s: %d egyezik' % (title, ' (%s)' % year if year else '', len(kept)))
    return kept[:MAX_RESULTS]


class FilmiHuAdapter(Adapter):
    adapter_id = ADAPTER_ID
    name = SITE_NAME

    def search(self, query):
        return self.search_with_meta(query, {})

    def search_with_meta(self, query, metadata):
        year = _year_of((metadata or {}).get('year'))
        return [{'title': card['title'], 'year': str(card['year'] or ''), 'url': card['url'], 'poster': card['poster'],
                 'plot': '', 'adapter_id': self.adapter_id, 'adapter_name': self.name}
                for card in matches(query, year)]

    def sources(self, movie):
        try:
            body, _final = get(movie['url'], headers={'Referer': BASE + '/'})
        except SourceUnavailable as exc:
            _log('az adatlap nem érhető el (%s): %s' % (movie.get('url'), exc))
            return []
        rows = []
        for embed in parse_embeds(body):
            rows.append({'host': canonical_hostname(embed) if canonical_hostname else urlparse(embed).netloc,
                         'storage': '', 'quality': '', 'language': '', 'source_url': embed, 'play_url': '',
                         'adapter_name': self.name, 'adapter_id': self.adapter_id})
        return rows


adapter = FilmiHuAdapter()
