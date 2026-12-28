# -*- coding: utf-8 -*-
"""Adapter that searches VK Video (vkvideo.ru) uploads by film title.

Search : anonymous app token (login.vk.ru ?act=get_anonym_token, ugyanaz, amit a vkvideo.ru weboldala is használ),
         majd POST https://api.vkvideo.ru/method/catalog.getVideoSearch  -> response.catalog_videos[].video
         (owner_id, id, title, duration [mp], files{mp4_<magasság>...})
Play   : https://vkvideo.ru/video_ext.php?oid=<owner>&id=<id>[&hash=<access_key>]  (ZiderVision / ResolveURL VK feloldó)
Ugyanazt a szűrőt használja, mint az OK.RU adapter: csak játékfilm hosszú, a cím minden szavát tartalmazó feltöltések.
"""
from __future__ import absolute_import

import json
from concurrent.futures import ThreadPoolExecutor
from http.cookiejar import CookieJar
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

from .base import Adapter, memoize_matches, alt_title, with_alt
from .okru import MIN_MINUTES, MAX_ROWS, _ascii, _words, _year_of, _score, accept, _runtime_of
from .stb import quality_language

try:
    import xbmc
except ImportError:  # pragma: no cover - unit tests without Kodi
    xbmc = None

BASE = 'https://vkvideo.ru'
ADAPTER_ID = 'vkvideo'
SITE_NAME = 'VK VIDEO'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:154.0) Gecko/20100101 Firefox/154.0'
TOKEN_URL = 'https://login.vk.ru/?act=get_anonym_token'
SEARCH_URL = 'https://api.vkvideo.ru/method/catalog.getVideoSearch?v=5.285&client_id=52461373'
TOKEN_FORM = {'client_secret': 'o557NLIkAErNhakXrQ7A', 'client_id': '52461373',
              'scopes': 'audio_anonymous,video_anonymous,photos_anonymous,profile_anonymous',
              'isApiOauthAnonymEnabled': 'false', 'version': '1', 'app_id': '6287487'}


def _log(message):
    if xbmc is not None:
        xbmc.log('[plugin.video.flixvision] VK VIDEO: %s' % message, xbmc.LOGINFO)


def _open(opener, url, data=None, extra=None):
    headers = {'User-Agent': UA, 'Accept': '*/*', 'Origin': BASE, 'Referer': BASE + '/'}
    headers.update(extra or {})
    request = Request(url, data=urlencode(data).encode('utf-8') if data is not None else None, headers=headers)
    with opener.open(request, timeout=15) as response:
        return response.read().decode('utf-8', 'replace')


def parse_results(payload):
    """[{owner, id, key, title, minutes, height}] a catalog.getVideoSearch válaszból."""
    out, seen = [], set()
    items = ((payload or {}).get('response') or {}).get('catalog_videos') or []
    for entry in items:
        video = entry.get('video') if isinstance(entry, dict) else None
        if not isinstance(video, dict):
            continue
        owner, vid = video.get('owner_id'), video.get('id')
        if owner is None or vid is None or (owner, vid) in seen:
            continue
        seen.add((owner, vid))
        heights = [int(k[4:]) for k in (video.get('files') or {}) if k.startswith('mp4_') and k[4:].isdigit()]
        out.append({'owner': str(owner), 'id': str(vid), 'key': str(video.get('access_key') or ''),
                    'title': str(video.get('title') or ''), 'minutes': float(video.get('duration') or 0) / 60.0,
                    'height': max(heights) if heights else 0})
    return out


def _fetch_all(queries):
    opener = build_opener(HTTPCookieProcessor(CookieJar()))
    _open(opener, BASE + '/')
    token = json.loads(_open(opener, TOKEN_URL, TOKEN_FORM, {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                                                                'X-Requested-With': 'XMLHttpRequest'}))
    token = ((token or {}).get('data') or {}).get('access_token') or ''
    if not token:
        _log('nincs anonim token')
        return []
    results = []
    for query in queries:
        form = {'q': query, 'count': '30', 'need_blocks': '1', 'extended': '1', 'access_token': token}
        try:
            payload = json.loads(_open(opener, SEARCH_URL, form, {'Content-Type': 'application/x-www-form-urlencoded'}))
        except Exception as exc:  # noqa: BLE001 - egy kérés hibája ne vigye el a többit
            _log('a keresés nem sikerült (%s): %s' % (query, exc))
            continue
        results.append(parse_results(payload))
    return results


@memoize_matches()
def matches(title, year, runtime=0):
    words = _words(title)
    if not words:
        return []
    queries = ['%s teljes film' % title, title]
    try:
        lists = _fetch_all(queries)
    except Exception as exc:  # noqa: BLE001
        _log('a forrás nem érhető el: %s' % exc)
        return []
    seen, kept, total = set(), [], 0
    for items in lists:
        for item in items:
            total += 1
            key = (item['owner'], item['id'])
            if key in seen:
                continue
            seen.add(key)
            if accept(item['title'], item['minutes'], words, year, runtime):
                kept.append(item)
    kept.sort(key=lambda it: (-_score(it['title']), -it['height']))
    _log('keresés „%s”%s: %d találat, %d egyezik' % (title, ' (%s)' % year if year else '', total, len(kept)))
    return kept[:MAX_ROWS]


def _quality(height, title):
    quality, _language = quality_language(title)
    if quality:
        return quality
    for limit, label in ((1080, '1080p'), (720, '720p'), (480, '480p')):
        if height >= limit:
            return label
    return ''


def source_url(item):
    url = '%s/video_ext.php?oid=%s&id=%s' % (BASE, item['owner'], item['id'])
    return url + ('&hash=%s' % item['key'] if item['key'] else '')


class VkVideoAdapter(Adapter):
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
        return [{'title': ' '.join(query.split()), 'year': str(year or ''), 'url': BASE + '/?q=' + query.replace(' ', '+'),
                 'poster': '', 'plot': '', 'adapter_id': self.adapter_id, 'adapter_name': self.name,
                 'query': query, 'want_alt': alt, 'want_year': year, 'want_runtime': runtime}]

    def sources(self, movie):
        query = movie.get('query') or movie.get('title') or ''
        rows = []
        for item in with_alt(matches, query, movie.get('want_alt') or '', int(movie.get('want_year') or 0), int(movie.get('want_runtime') or 0)):
            _quality_label, language = quality_language(item['title'])
            rows.append({'found_title': item['title'],
                         'host': 'vkvideo.ru', 'storage': '', 'quality': _quality(item['height'], item['title']),
                         'language': language, 'source_url': source_url(item),
                         'play_url': '', 'adapter_name': self.name, 'adapter_id': self.adapter_id})
        return rows


adapter = VkVideoAdapter()
