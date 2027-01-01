# -*- coding: utf-8 -*-
"""Sweet.tv ingyenes magyar csatornák (vendég-hozzáférés): élő adás és visszanézés (catch-up).

A film megfelelő adásait a TVkereső adja (ingyenes csatorna, élő vagy visszanézhető, az adás azonosítója megegyezik a
sweet.tv EPG-azonosítójával); a lejátszható HLS-címet a sweet.tv nyilvános OpenStream API-ja adja
(ugyanúgy, mint a plugin.video.sweettv.free kiegészítő). Lejátszáskor kérjük le: a link rövid életű."""
from __future__ import absolute_import

import base64
import json
from urllib.request import Request, urlopen

from .base import Adapter, alt_title
from .okru import _year_of, _runtime_of

ADAPTER_ID = 'sweettv'
SITE_NAME = 'SWEET.TV'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:153.0) Gecko/20100101 Firefox/153.0'
OPEN_STREAM = 'https://api.sweet.tv/TvService/OpenStream.json'


class SourceUnavailable(Exception):
    pass


def open_stream(channel_id, epg_id=None):
    """A csatorna (vagy egy konkrét adás) lejátszható URL-je a lejátszónak szánt fejlécekkel."""
    payload = {'channel_id': int(channel_id), 'accept_scheme': ['raw', 'http', 'hls'], 'multistream': True,
               'uuid': 'f18148c5-598d-4ed2-96a6-e7b729fe034f', 'consent': ''}
    if epg_id:
        payload['epg_id'] = int(epg_id)
    request = Request(OPEN_STREAM, data=json.dumps(payload).encode('utf-8'), method='POST', headers={
        'User-Agent': UA, 'Accept-Language': 'hu-HU,hu;q=0.9,en;q=0.8', 'Referer': 'https://sweet.tv/',
        'Origin': 'https://sweet.tv', 'X-Device': '1;22;0;2;7.3.39', 'Content-Type': 'application/json'})
    with urlopen(request, timeout=15) as response:
        data = json.loads(response.read().decode('utf-8', 'replace'))
    if data.get('result') != 'OK':
        raise SourceUnavailable('Sweet.tv: %s' % json.dumps(data)[:120])
    url = data.get('url') or ''
    stream = data.get('http_stream') or {}
    if not url and stream.get('url'):
        host = (stream.get('host') or {}).get('address', '')
        url = ('http://%s%s' % (host, stream['url'])) if host else stream['url']
    if not url:
        raise SourceUnavailable('Sweet.tv: nincs stream URL')
    if 'o=' in url:
        try:
            encoded = url.split('o=')[1].split('&')[0]
            encoded += '=' * (-len(encoded) % 4)
            decoded = base64.b64decode(encoded).decode('utf-8')
            if decoded.startswith('http'):
                url = decoded
        except Exception:  # noqa: BLE001
            pass
    return '%s|User-Agent=%s&Referer=https://sweet.tv/' % (url, UA.replace(' ', '%20'))


class SweetTvAdapter(Adapter):
    adapter_id = ADAPTER_ID
    name = SITE_NAME

    def search(self, query):
        return self.search_with_meta(query, {})

    def search_with_meta(self, query, metadata):
        from .. import tvkereso
        year = _year_of((metadata or {}).get('year'))
        alt = alt_title(query, metadata)
        rows = tvkereso.free_airings(query, alt, year, _runtime_of(metadata))
        if not rows:
            return []
        return [{'title': ' '.join(query.split()), 'year': str(year or ''), 'url': 'https://sweet.tv/hu-hu/free-tv',
                 'poster': '', 'plot': '', 'adapter_id': self.adapter_id, 'adapter_name': self.name,
                 'query': query, 'airings': rows}]

    def sources(self, movie):
        rows = []
        for airing in movie.get('airings') or []:
            label = airing['channel'] + (' · élő' if airing['live'] else ' · visszanézés (%s)' % airing['clock'])
            rows.append({'found_title': label, 'host': 'sweet.tv', 'storage': '', 'quality': 'HD', 'language': 'magyar',
                         'source_url': '', 'play_url': '', 'parent_resolve_only': True, 'direct_stream': True,
                         'channel_id': airing['channel_id'], 'epg_id': '' if airing['live'] else airing['epg_id'],
                         'adapter_name': self.name, 'adapter_id': self.adapter_id})
        return rows

    def resolve_source_url(self, source):
        return open_stream(source.get('channel_id'), source.get('epg_id') or None)


adapter = SweetTvAdapter()
