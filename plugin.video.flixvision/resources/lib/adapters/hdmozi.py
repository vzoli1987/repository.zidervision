# -*- coding: utf-8 -*-
"""Adapter for hdmozi.hu (movies; DooPlay WordPress theme).

Search : /?s=<q>                      -> .result-item cards (only /movies/ links are kept)
Players: li.dooplay_player_option[data-post][data-nume] on the film page (the 'trailer' entry is skipped)
Source : POST /wp-admin/admin-ajax.php action=doo_player_ajax -> {"embed_url": "//host/...", "type": "iframe"}
"""
from __future__ import absolute_import

import json
import re
from html import unescape
from urllib.parse import quote_plus, urljoin

from bs4 import BeautifulSoup

from .base import Adapter, canonical_hostname
from ..net import SourceUnavailable, get, post_form

BASE = 'https://hdmozi.hu'
MOVIE_URL = re.compile(r'^https://hdmozi\.hu/movies/[a-z0-9-]+/?$')
MAX_PLAYERS = 8


def _clean(value):
    return ' '.join(unescape(str(value or '')).split())


def _language(label):
    low = (label or '').lower()
    if 'mozis hang' in low or 'szinkron' in low:
        return 'Magyar szinkron'
    if 'felirat' in low:
        return 'Magyar felirat'
    return ''


class HdMoziAdapter(Adapter):
    adapter_id = 'hdmozi'
    name = 'HDMOZI'

    def search(self, query):
        body, _final = get(BASE + '/?s=' + quote_plus(query[:120]), headers={'Referer': BASE + '/'})
        out, seen = [], set()
        for item in BeautifulSoup(body, 'html.parser').select('.result-item'):
            link = item.select_one('.title a') or item.find('a', href=True)
            if link is None:
                continue
            url = urljoin(BASE + '/', link.get('href') or '')
            if not MOVIE_URL.match(url) or url in seen:
                continue
            title = _clean(link.get_text())
            if not title:
                continue
            seen.add(url)
            year = item.select_one('.year')
            img = item.find('img')
            poster = ''
            if img is not None:
                poster = urljoin(BASE + '/', img.get('data-src') or img.get('src') or '')
            plot = item.select_one('.contenido p')
            out.append({
                'title': title, 'year': _clean(year.get_text()) if year else '',
                'url': url, 'poster': poster, 'plot': _clean(plot.get_text()) if plot else '',
                'adapter_id': self.adapter_id, 'adapter_name': self.name,
            })
        return out

    def sources(self, movie):
        url = movie.get('url') or ''
        if not MOVIE_URL.match(url):
            return []
        body, _final = get(url, headers={'Referer': BASE + '/'})
        out, seen = [], set()
        options = BeautifulSoup(body, 'html.parser').select('li.dooplay_player_option')
        for option in options[:MAX_PLAYERS + 1]:
            nume = str(option.get('data-nume') or '')
            post = str(option.get('data-post') or '')
            if not nume.isdigit() or not post.isdigit():       # 'trailer' entry
                continue
            try:
                raw, _f = post_form(BASE + '/wp-admin/admin-ajax.php',
                                    {'action': 'doo_player_ajax', 'post': post, 'nume': nume,
                                     'type': option.get('data-type') or 'movie'},
                                    headers={'Referer': url, 'X-Requested-With': 'XMLHttpRequest'})
                embed = str(json.loads(raw).get('embed_url') or '').replace('\\/', '/').strip()
            except (ValueError, SourceUnavailable):
                continue
            if embed.startswith('//'):
                embed = 'https:' + embed
            if not embed.startswith(('http://', 'https://')) or embed in seen:
                continue
            seen.add(embed)
            out.append({
                'host': canonical_hostname(embed), 'quality': 'HD',
                'language': _language(option.get_text()) or 'Magyar szinkron',
                'source_url': embed, 'play_url': '', 'adapter_name': self.name,
            })
        return out


adapter = HdMoziAdapter()
