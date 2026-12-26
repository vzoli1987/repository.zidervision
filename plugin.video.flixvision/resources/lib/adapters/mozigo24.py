# -*- coding: utf-8 -*-
"""Adapter for mozigo24.hu (movies; Laravel site with a small JSON API).

Search : GET /api/v3/get-search-data?search=<q>&is_ajax=1  -> {"html": "... data-movie-data='{json}' ..."}
Source : GET /watch/<slug>.html -> data-video-url="<token>", then GET /video/stream/<token> -> {"url": "<embed>"}
The site needs its normal session cookies and the XSRF header (read from the cookie it just set); the same
cookie jar is used for the whole lookup. No Cloudflare/bot protection is bypassed.
"""
from __future__ import absolute_import

import json
import re
from html import unescape
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

from .base import Adapter, canonical_hostname
from ..net import CHALLENGE_MARKERS, UA, SourceUnavailable

BASE = 'https://mozigo24.hu'
SLUG = re.compile(r'^[a-z0-9][a-z0-9-]*$')
MOVIE_DATA = re.compile(r'data-movie-data="({.*?})"', re.S)


def _clean(value):
    return ' '.join(unescape(re.sub(r'<[^>]+>', ' ', unescape(str(value or '')))).split())


class _Session(object):
    def __init__(self):
        self.jar = CookieJar()
        self.opener = build_opener(HTTPCookieProcessor(self.jar))
        self.started = False

    def _xsrf(self):
        for cookie in self.jar:
            if cookie.name == 'XSRF-TOKEN':
                return unquote(cookie.value)
        return ''

    def request(self, url, api=False, timeout=15):
        headers = {'User-Agent': UA, 'Accept-Language': 'hu-HU,hu;q=0.9,en;q=0.7', 'Referer': BASE + '/'}
        if api:
            headers.update({'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json, text/javascript, */*; q=0.01'})
            if self._xsrf():
                headers['X-XSRF-TOKEN'] = self._xsrf()
        try:
            with self.opener.open(Request(url, headers=headers), timeout=timeout) as response:
                body = response.read().decode('utf-8', 'replace')
        except HTTPError as exc:
            if str(getattr(exc, 'headers', {}).get('cf-mitigated', '')).lower() == 'challenge':
                raise SourceUnavailable('Cloudflare verification returned (HTTP %s); not bypassed' % exc.code)
            raise SourceUnavailable('HTTP %s' % exc.code)
        except (URLError, TimeoutError, OSError) as exc:
            raise SourceUnavailable(str(exc))
        if any(marker.lower() in body.lower() for marker in CHALLENGE_MARKERS):
            raise SourceUnavailable('Cloudflare verification returned; not bypassed')
        return body

    def start(self):
        if not self.started:
            self.request(BASE + '/')
            self.started = True


class MoziGo24Adapter(Adapter):
    adapter_id = 'mozigo24'
    name = 'MOZIGO24'

    def search(self, query):
        session = _Session()
        session.start()
        body = session.request('%s/api/v3/get-search-data?%s' % (BASE, urlencode(
            {'page': '1', 'is_ajax': '1', 'per_page': '24', 'search': query[:120]})), api=True)
        try:
            html = json.loads(body).get('html') or ''
        except ValueError:
            raise SourceUnavailable('MOZIGO24: a keresés nem JSON választ adott')
        out, seen = [], set()
        for raw in MOVIE_DATA.findall(unescape(html)):
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            slug = str(data.get('slug') or '')
            title = _clean(data.get('name'))
            if str(data.get('type') or 'movie') != 'movie' or not SLUG.match(slug) or not title or slug in seen:
                continue
            seen.add(slug)
            poster = str(data.get('poster_image') or '')
            out.append({
                'title': title, 'year': str(data.get('release_date') or '')[:4],
                'url': '%s/watch/%s.html' % (BASE, slug), 'poster': poster if poster.startswith('https://') else '',
                'plot': _clean(data.get('description')), 'language': str(data.get('language') or ''),
                'adapter_id': self.adapter_id, 'adapter_name': self.name,
            })
        return out

    def sources(self, movie):
        url = movie.get('url') or ''
        if not re.match(r'^https://mozigo24\.hu/watch/[a-z0-9-]+\.html$', url):
            return []
        session = _Session()
        session.start()
        page = session.request(url)
        token = re.search(r'data-video-url="([^"]+)"', page)
        if not token:
            return []
        try:
            embed = str(json.loads(session.request('%s/video/stream/%s' % (BASE, token.group(1)), api=True)).get('url') or '')
        except ValueError:
            return []
        embed = embed.strip().replace('\\/', '/')
        if embed.startswith('//'):
            embed = 'https:' + embed
        if not embed.startswith('https://'):
            return []
        language = 'Magyar szinkron' if str(movie.get('language') or '').lower() in ('', 'hungarian') else 'Eredeti nyelv'
        return [{'host': canonical_hostname(embed), 'quality': '', 'language': language, 'source_url': embed,
                 'play_url': '', 'adapter_name': self.name}]


adapter = MoziGo24Adapter()
