# -*- coding: utf-8 -*-
"""Adapter for moviedrive.hu (movies), through its third-party JSON API.

The API answers the "KODI" user agent that the site's own Kodi integrations announce; it returns the
site's HTML page to other clients.  Embed: /embed/?type=film&id=<id>  ->  <div id="content"><iframe src>.
"""
from __future__ import absolute_import

import json
import re
from html import unescape
from urllib.parse import parse_qs, quote_plus, urlparse

from resources.lib.lazy import BeautifulSoup

from .base import Adapter, canonical_hostname
from ..net import SourceUnavailable, get

BASE = 'https://moviedrive.hu'
HEADERS = {'User-Agent': 'KODI', 'Referer': BASE + '/'}


def _clean(value):
    return ' '.join(unescape(str(value or '')).split())


class MovieDriveAdapter(Adapter):
    adapter_id = 'moviedrive'
    name = 'MOVIEDRIVE'

    def search(self, query):
        body, _final = get('%s/src/api/third.party/?req=search&q=%s&p=1' % (BASE, quote_plus(query[:120])), headers=HEADERS)
        try:
            data = json.loads(body)
        except ValueError:
            try:
                import xbmc
                xbmc.log('plugin.video.flixvision MOVIEDRIVE diag: nem JSON a válasz (%d bájt): %s' % (
                    len(body), ' '.join(body[:400].split())), xbmc.LOGWARNING)
            except Exception:  # noqa: BLE001
                pass
            raise SourceUnavailable('a MOVIEDRIVE nem JSON-t adott (a kliens nincs elfogadva)')
        out = []
        for value in (data.values() if isinstance(data, dict) else []):
            if not isinstance(value, dict) or value.get('type') != 'Film':
                continue
            film_id, title = str(value.get('id') or ''), _clean(value.get('title'))
            if not film_id or not title or not re.match(r'^[\w-]+$', film_id):
                continue
            year = re.search(r'\b(?:19|20)\d{2}\b', str(value.get('release') or ''))
            poster = str(value.get('poster') or value.get('cover') or value.get('img') or '')
            out.append({
                'title': title, 'year': year.group(0) if year else '',
                'url': '%s/embed/?type=film&id=%s' % (BASE, film_id),
                'poster': poster if poster.startswith('https://') else '',
                'plot': '', 'adapter_id': self.adapter_id, 'adapter_name': self.name,
            })
        return out

    def sources(self, movie):
        url = movie.get('url') or ''
        parsed = urlparse(url)
        if parsed.netloc != 'moviedrive.hu' or not parse_qs(parsed.query).get('id'):
            return []
        body, _final = get(url, headers=HEADERS)
        soup = BeautifulSoup(body, 'html.parser')
        holder = soup.find(id='content') or soup
        frame = holder.find('iframe')
        embed = str((frame.get('src') or frame.get('data-src') or '') if frame is not None else '').strip()
        if embed.startswith('://'):
            embed = 'https' + embed
        elif embed.startswith('//'):
            embed = 'https:' + embed
        if not embed.startswith(('http://', 'https://')):
            return []
        return [{'host': canonical_hostname(embed), 'quality': '1080p', 'language': 'HU',
                 'source_url': embed, 'play_url': '', 'adapter_name': self.name}]


adapter = MovieDriveAdapter()
