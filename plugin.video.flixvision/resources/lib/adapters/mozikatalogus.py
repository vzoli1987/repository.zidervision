# -*- coding: utf-8 -*-
"""Adapter for mozikatalogus.hu (movies).

Search : /filmkereso?film_title2=<q>&film_type=1&...   -> <film-card-component :film='{json}'> cards
Source : the film page carries <iframe-component :url='"https:\\/\\/host\\/..."'>; a greyscale poster
         (style "grayscale(1)") marks a subtitled (not dubbed) film.
"""
from __future__ import absolute_import

import json
import re
from html import unescape
from urllib.parse import quote, urljoin

from resources.lib.lazy import BeautifulSoup

from .base import Adapter, canonical_hostname
from ..net import get

BASE = 'https://mozikatalogus.hu'
SEARCH = ('/filmkereso?film_title2=%s&film_type=1&language=all&imdb_min=&imdb_max='
          '&release_date_min=1900&release_date_max=2100&category_in=[]&category_not_in=[]')
SLUG = re.compile(r'^[a-z0-9][a-z0-9-]*$')


def _clean(value):
    return ' '.join(unescape(str(value or '')).split())


class MoziKatalogusAdapter(Adapter):
    adapter_id = 'mozikatalogus'
    name = 'MOZIKATALOGUS'

    def search(self, query):
        body, _final = get(BASE + SEARCH % quote(query[:120]), headers={'Referer': BASE + '/'})
        out, seen = [], set()
        for card in BeautifulSoup(body, 'html.parser').find_all('film-card-component'):
            try:
                film = json.loads(card.get(':film') or '')
            except ValueError:
                continue
            slug = str(film.get('slug') or '')
            title = _clean(film.get('hungarian_title') or film.get('original_title'))
            if not title or not SLUG.match(slug) or slug in seen:
                continue
            seen.add(slug)
            img = str(film.get('img') or '')
            out.append({
                'title': title, 'year': str(film.get('release_date') or '')[:4],
                'url': '%s/film/%s' % (BASE, slug),
                'poster': urljoin(BASE + '/', img) if img else '',
                'plot': _clean(film.get('description')),
                'adapter_id': self.adapter_id, 'adapter_name': self.name,
            })
        return out

    def sources(self, movie):
        url = movie.get('url') or ''
        if not url.startswith(BASE + '/film/'):
            return []
        body, _final = get(url, headers={'Referer': BASE + '/'})
        tag = BeautifulSoup(body, 'html.parser').find('iframe-component')
        raw = (tag.get(':url') or '') if tag is not None else ''
        try:
            embed = json.loads(raw)
        except ValueError:
            embed = raw.strip('"').replace('\\/', '/')
        embed = str(embed or '').strip()
        if embed.startswith('//'):
            embed = 'https:' + embed
        if not embed.startswith(('http://', 'https://')):
            return []
        subtitled = 'grayscale(1)' in body          # the site greys the poster of subtitled-only films
        return [{
            'host': canonical_hostname(embed), 'quality': '', 'language': 'Magyar felirat' if subtitled else 'Magyar szinkron',
            'source_url': embed, 'play_url': '', 'adapter_name': self.name,
        }]


adapter = MoziKatalogusAdapter()
