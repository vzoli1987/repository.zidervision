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

    def _search_config(self):
        body, _ = get(BASE, timeout=SEARCH_TIMEOUT)
        config = re.search(r'\bvar\s+dtGonza\s*=\s*\{(.*?)\};', body, re.I | re.S)
        if not config:
            raise SourceUnavailable('DooPlay search configuration missing')
        text = config.group(1)
        api = re.search(r'["\']api["\']\s*:\s*["\']([^"\']+)', text)
        nonce = re.search(r'["\']nonce["\']\s*:\s*["\']([^"\']+)', text)
        if not api or not nonce:
            raise SourceUnavailable('DooPlay API or nonce missing')
        api_url = urljoin(BASE, api.group(1))
        if urlparse(api_url).netloc.lower() != urlparse(BASE).netloc.lower():
            raise SourceUnavailable('Search API points outside the configured source domain')
        return api_url, nonce.group(1)

    def search(self, query):
        api, nonce = self._search_config()
        data, _ = get_json(
            api + '?' + urlencode({'keyword': query, 'nonce': nonce}),
            headers={'Referer': BASE}, timeout=SEARCH_TIMEOUT
        )
        if isinstance(data, dict) and data.get('error'):
            return []
        entries = list(data.values()) if isinstance(data, dict) else data
        if not isinstance(entries, list):
            return []
        results = []
        for entry in entries:
            if not isinstance(entry, dict) or not entry.get('title') or not entry.get('url'):
                continue
            url = urljoin(BASE, str(entry['url']))
            if urlparse(url).netloc.lower() != urlparse(BASE).netloc.lower():
                continue
            extra = entry.get('extra') if isinstance(entry.get('extra'), dict) else {}
            poster = urljoin(BASE, str(entry.get('img') or '')) if entry.get('img') else ''
            results.append({
                'title': text_only(str(entry['title'])), 'year': str(extra.get('date') or ''),
                'url': url, 'poster': poster, 'plot': '', 'adapter_id': self.adapter_id,
                'adapter_name': self.name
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
        if rows:
            with ThreadPoolExecutor(max_workers=min(4, len(rows))) as pool:
                final_hosts = list(pool.map(
                    self._submitted_redirect_host,
                    [row['submitted_redirect'] for row in rows]
                ))
            for row, final_host in zip(rows, final_hosts):
                if final_host:
                    row['host'] = final_host
        return rows

    def resolve_source_url(self, source):
        """Fetch the selected public DooPlay embed URL for parent-side resolution."""
        redirect = str(source.get('submitted_redirect') or '').strip()
        if redirect:
            if not self._is_submitted_redirect(redirect):
                raise SourceUnavailable('Submitted link is outside the configured public redirect path')
            _, final_url = get(redirect, headers={'Referer': SUBMITTED_BASE}, timeout=10)
            parsed_final = urlparse(final_url)
            if parsed_final.scheme not in ('http', 'https') or not parsed_final.netloc:
                return ''
            return final_url

        post = str(source.get('player_post') or '')
        nume = str(source.get('player_nume') or '')
        page = str(source.get('player_page') or '')
        if not post.isdigit() or not nume.isdigit() or not page:
            return ''
        api_url = urljoin(BASE, 'wp-admin/admin-ajax.php')
        if urlparse(api_url).netloc.lower() != urlparse(BASE).netloc.lower():
            raise SourceUnavailable('Player API points outside the configured source domain')
        data, _ = post_json(
            api_url,
            {'action': 'doo_player_ajax', 'post': post, 'nume': nume, 'type': 'movie'},
            headers={'Referer': page, 'Origin': BASE.rstrip('/')},
            timeout=10
        )
        embed = data.get('embed_url', '') if isinstance(data, dict) else ''
        if not isinstance(embed, str) or not embed.strip():
            return ''
        embed_url = urljoin(page, embed.strip())
        parsed = urlparse(embed_url)
        if parsed.scheme not in ('http', 'https') or not parsed.netloc:
            return ''
        return embed_url

    def sources(self, movie):
        body, _ = get(movie['url'], timeout=SEARCH_TIMEOUT)
        post = re.search(r'\bdata-post=["\'](\d+)', body, re.I)
        slug = urlparse(movie['url']).path.rstrip('/').split('/')[-1]
        title_match = re.search(r'<h1[^>]*>(.*?)</h1>', body, re.I | re.S)
        title = text_only(title_match.group(1)) if title_match else movie.get('title', '')
        rows = []
        seen = set()
        for match in re.finditer(r'<li\b[^>]*data-nume=["\'](\d+)[^>]*>(.*?)</li>', body, re.I | re.S):
            nume, block = match.group(1), match.group(2)
            host_match = re.search(r'class=["\'][^"\']*server[^"\']*["\'][^>]*>(.*?)</span>', block, re.I | re.S)
            host = text_only(host_match.group(1)) if host_match else 'ismeretlen host'
            quality_match = re.search(r'class=["\'][^"\']*quality[^"\']*["\'][^>]*>(.*?)</', block, re.I | re.S)
            quality = text_only(quality_match.group(1)) if quality_match else ''
            if (not post or nume in seen):
                continue
            seen.add(nume)
            play = PLUGIN + '?' + urlencode({
                'action': 'play', 'post': post.group(1), 'nume': nume,
                'page': movie['url'], 'title': title
            })
            rows.append({
                'host': host, 'quality': quality, 'language': '', 'play_url': play,
                'adapter_name': self.name, 'adapter_id': self.adapter_id,
                'player_post': post.group(1), 'player_nume': nume,
                'player_page': movie['url'], 'parent_resolve_only': True
            })
        rows.extend(self._submitted(slug, title))
        return rows


adapter = FilminvazioCcAdapter()
