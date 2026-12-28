# -*- coding: utf-8 -*-
"""Adapter for the user-provided plugin.video.filminvaziocc addon."""
from __future__ import absolute_import

import json
import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from urllib.parse import urlencode, urljoin, urlparse

from .base import Adapter, canonical_hostname
from ..net import SourceUnavailable, get, get_final_url, get_json, post_json, text_only

BASE = 'https://filminvazio.cc/'
SUBMITTED_BASE = 'https://moziverzum.club/'
PLUGIN = 'plugin://plugin.video.filminvaziocc/'
SEARCH_TIMEOUT = 20
SUBMITTED_HOST_TIMEOUT = 8
_SUBMITTED_DOMAIN = re.compile(r'(?:[a-z0-9-]+\.)+[a-z]{2,}', re.I)
_SUBMITTED_QUALITY = re.compile(
    r'^(?:DVD(?:[ -]?(?:RIP|5|9))?|HD|FHD|FULL\s?HD|SD|UHD|4K|2160P?|'
    r'1080P?|720P?|480P?|360P?|BDRIP|BLURAY|BLU-RAY|WEB[- ]?(?:DL|RIP)|'
    r'HDRIP|CAM|HDCAM|TS|TC)(?:\s*(?:\+.*|\(.*\)))?$', re.I
)
_SUBMITTED_DURATION = re.compile(
    r'^\d+(?:[.,]\d+)?\s*(?:mp|másodperc(?:e)?|perc(?:ek)?|óra|órák|'
    r'h|hr|hrs|min|minute(?:s)?|nap(?:ok)?)$', re.I
)
_SUBMITTED_STATUS = frozenset(('online', 'offline', 'elérhető', 'nem elérhető'))


class FilminvazioCcAdapter(Adapter):
    adapter_id = 'filminvazio_cc'
    name = 'FILMINVÁZIÓ.CC'

    @staticmethod
    def _page_props(body):
        """The site (rebuilt in Dec 2026 on Inertia) embeds the page data as <script data-page="app" type="application/json">."""
        match = re.search(r'<script[^>]*data-page=["\']app["\'][^>]*>\s*(\{.*?\})\s*</script>', body or '', re.S)
        if not match:
            raise SourceUnavailable('FILMINVÁZIÓ.CC: az oldal szerkezete megváltozott (nincs oldaladat)')
        try:
            return (json.loads(match.group(1)).get('props') or {})
        except ValueError:
            raise SourceUnavailable('FILMINVÁZIÓ.CC: az oldaladat nem olvasható')

    def search(self, query):
        body, _ = get(BASE + 'kereses?' + urlencode({'q': query}), headers={'Referer': BASE}, timeout=SEARCH_TIMEOUT)
        props = self._page_props(body)
        entries = props.get('movies')
        if not isinstance(entries, list):
            return []
        results = []
        for entry in entries:
            if not isinstance(entry, dict) or not entry.get('title') or not entry.get('slug'):
                continue
            slug = str(entry['slug'])
            if not re.match(r'^[a-z0-9][a-z0-9-]*$', slug):
                continue
            poster = str(entry.get('poster_url') or '')
            if poster.startswith('/'):
                poster = 'https://image.tmdb.org/t/p/w342' + poster
            results.append({
                'title': text_only(str(entry['title'])), 'year': str(entry.get('release_year') or ''),
                'url': urljoin(BASE, 'film/%s' % slug), 'poster': poster, 'plot': '',
                'adapter_id': self.adapter_id, 'adapter_name': self.name
            })
        return results

    @staticmethod
    def _is_submitted_redirect(url):
        parsed = urlparse(url or '')
        return (parsed.scheme == 'https'
                and (parsed.hostname or '').lower() in ('moziverzum.club', 'www.moziverzum.club')
                and parsed.path.startswith('/links/'))

    def _submitted_redirect_from_row(self, row):
        candidates = re.findall(r'\bhref=["\']([^"\']+)', row, re.I)
        candidates.extend(re.findall(r'''window\.open\s*\(\s*["']([^"']+)''', row, re.I))
        candidates.extend(re.findall(
            r'''(?:window\.)?location(?:\.href)?\s*=\s*["']([^"']+)''', row, re.I
        ))
        for candidate in candidates:
            redirect = urljoin(SUBMITTED_BASE, unescape(candidate.strip()))
            if self._is_submitted_redirect(redirect):
                return redirect
        return ''

    def _submitted_redirect_host(self, redirect):
        if not self._is_submitted_redirect(redirect):
            return ''
        try:
            final_url = get_final_url(
                redirect, headers={'Referer': SUBMITTED_BASE}, timeout=SUBMITTED_HOST_TIMEOUT
            )
        except SourceUnavailable:
            return ''
        host = canonical_hostname(final_url)
        if (not host or host == 'moziverzum.club' or host.endswith('.moziverzum.club')
                or host == 'cloudflare.com' or host.endswith('.cloudflare.com')):
            return ''
        return host

    @staticmethod
    def _submitted_cell_fields(cells):
        """Identify visible values by meaning, not table position; pages may repeat the host cell."""
        texts = [text_only(cell).strip() for cell in cells]
        domain_indexes = [i for i, text in enumerate(texts) if _SUBMITTED_DOMAIN.search(text)]
        quality_index = next((i for i, text in enumerate(texts)
                              if _SUBMITTED_QUALITY.fullmatch(text)), None)
        count_index = next((i for i, text in enumerate(texts)
                            if re.fullmatch(r'\d+', text)), None)
        duration_index = next((i for i, text in enumerate(texts)
                               if _SUBMITTED_DURATION.fullmatch(text)), None)
        status_index = next((i for i, text in enumerate(texts)
                             if text.casefold() in _SUBMITTED_STATUS), None)

        reserved = set(domain_indexes)
        reserved.update(i for i in (quality_index, count_index, duration_index, status_index)
                        if i is not None)
        language = next((text for i, text in enumerate(texts)
                         if text and i not in reserved), '')
        host = texts[domain_indexes[0]] if domain_indexes else next(
            (text for text in texts if text), ''
        )
        return {
            'host': host,
            'quality': texts[quality_index] if quality_index is not None else '',
            'language': language,
        }

    def _submitted(self, slug, title):
        url = urljoin(SUBMITTED_BASE, 'film/%s/' % slug)
        try:
            body, _ = get(url, headers={'Referer': BASE}, timeout=SEARCH_TIMEOUT)
        except SourceUnavailable:
            return []
        rows = []
        seen = set()
        for row in re.findall(r'<tr\b[^>]*>.*?</tr>', body, re.I | re.S):
            row = unescape(row)
            redirect = self._submitted_redirect_from_row(row)
            cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.I | re.S)
            if not redirect:
                continue
            fields = self._submitted_cell_fields(cells)
            if redirect in seen:
                continue
            seen.add(redirect)
            rows.append({
                'host': fields['host'] or 'beküldött forrás',
                'quality': fields['quality'], 'language': fields['language'],
                'play_url': PLUGIN + '?' + urlencode({'action': 'submitted', 'redirect': redirect, 'title': title}),
                'adapter_name': self.name, 'adapter_id': self.adapter_id,
                'submitted_redirect': redirect, 'parent_resolve_only': True
            })
        # Ahol a tábla már domain-nevet ad (pl. "dood.to"), a végső hostot nem kérdezzük le soronként
        # (akár 40 HTTP-kérés, ~10 s a gyenge eszközön): lejátszáskor úgyis a resolve_source_url old fel.
        unknown = [row for row in rows if not _SUBMITTED_DOMAIN.fullmatch(str(row['host']).strip())]
        if unknown:
            with ThreadPoolExecutor(max_workers=min(4, len(unknown))) as pool:
                final_hosts = list(pool.map(
                    self._submitted_redirect_host,
                    [row['submitted_redirect'] for row in unknown]
                ))
            for row, final_host in zip(unknown, final_hosts):
                if final_host:
                    row['host'] = final_host
        return rows

    def resolve_source_url(self, source):
        """Only the moziverzum.club submitted-link rows need a late lookup (the player rows carry their embed URL)."""
        redirect = str(source.get('submitted_redirect') or '').strip()
        if not redirect:
            return str(source.get('source_url') or '')
        if not self._is_submitted_redirect(redirect):
            raise SourceUnavailable('Submitted link is outside the configured public redirect path')
        _, final_url = get(redirect, headers={'Referer': SUBMITTED_BASE}, timeout=10)
        parsed_final = urlparse(final_url)
        if parsed_final.scheme not in ('http', 'https') or not parsed_final.netloc:
            return ''
        return final_url

    @staticmethod
    def _language(code):
        return {'hu': 'Magyar', 'en': 'Eredeti nyelv', 'hu-sub': 'Felirat'}.get(str(code or '').lower(), '')

    def sources(self, movie):
        slug = urlparse(movie['url']).path.rstrip('/').split('/')[-1]
        # a moziverzum.club beküldött-linkes oldal csak a slugtól függ: a film oldalával egyszerre kérjük le
        sub_pool = ThreadPoolExecutor(max_workers=1)
        sub_future = sub_pool.submit(self._submitted, slug, text_only(str(movie.get('title', ''))))
        try:
            body, _ = get(movie['url'], timeout=SEARCH_TIMEOUT)
        except Exception:
            sub_pool.shutdown(wait=False)
            raise
        props = self._page_props(body)
        title = text_only(str((props.get('movie') or {}).get('title') or movie.get('title', '')))
        rows, seen = [], set()
        for item in props.get('sources') or []:
            if not isinstance(item, dict) or item.get('is_active') is False:
                continue
            if item.get('moderation_status') not in (None, 'approved'):
                continue
            url = str(item.get('url') or '').strip()
            if url.startswith('//'):
                url = 'https:' + url
            parsed = urlparse(url)
            if parsed.scheme not in ('http', 'https') or not parsed.netloc or url in seen:
                continue
            host = canonical_hostname(url)
            if host in ('youtube.com', 'youtu.be', 'm.youtube.com'):
                continue                      # trailers, not the film
            seen.add(url)
            rows.append({
                'host': host, 'quality': str(item.get('quality') or ''),
                'language': self._language(item.get('language')),
                'source_url': url, 'play_url': PLUGIN + '?' + urlencode({'action': 'play', 'url': url, 'title': title}),
                'adapter_name': self.name, 'adapter_id': self.adapter_id
            })
        try:
            rows.extend(sub_future.result())
        except Exception:
            pass
        finally:
            sub_pool.shutdown(wait=False)
        return rows


adapter = FilminvazioCcAdapter()
