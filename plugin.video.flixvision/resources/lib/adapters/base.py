# -*- coding: utf-8 -*-
"""Contract implemented by each independently pluggable source adapter."""


import copy as _copy
import threading as _threading
import time as _time

_MEMO = {}
_MEMO_LOCK = _threading.Lock()


def memoize_matches(ttl=600):
    """A keresés eredményét a folyamaton belül megjegyzi: a search() és a sources() ugyanazt a keresést
    ne futtassa kétszer (a hálózat és az elemzés a gyenge eszközön másodpercekbe kerül)."""
    def decorator(func):
        def wrapper(*args, **kwargs):
            key = (func.__module__, func.__name__, repr(args), repr(sorted(kwargs.items())))
            now = _time.time()
            with _MEMO_LOCK:
                hit = _MEMO.get(key)
            if hit and now - hit[0] < ttl:
                return _copy.deepcopy(hit[1])
            value = func(*args, **kwargs)
            with _MEMO_LOCK:
                _MEMO[key] = (now, _copy.deepcopy(value))
            return value
        wrapper.__name__ = func.__name__
        wrapper.__doc__ = func.__doc__
        return wrapper
    return decorator


def _fold(text):
    import unicodedata
    text = unicodedata.normalize('NFKD', str(text or '').casefold())
    return _re.sub(r'[^a-z0-9]+', '', ''.join(c for c in text if not unicodedata.combining(c)))


def alt_title(query, metadata):
    """A film eredeti (külföldi) címe, ha eltér a keresett címtől; különben ''."""
    meta = metadata if isinstance(metadata, dict) else {}
    alt = str(meta.get('originaltitle') or meta.get('original_title') or '').strip()
    if not alt or _fold(alt) == _fold(query) or len(_fold(alt)) < 3:
        return ''
    return alt


def with_alt(matches_fn, query, alt, *args):
    """A webes videóhostok keresése a magyar címen ÉS (ha van) az eredeti címen is; az eredmények egyesítve."""
    first = list(matches_fn(query, *args))
    if not alt:
        return first
    try:
        extra = list(matches_fn(alt, *args))
    except Exception:  # noqa: BLE001
        extra = []
    seen = set()

    def key(item):
        return str(item.get('id') or item.get('url') or item.get('source_url') or item.get('title'))
    for item in first:
        seen.add(key(item))
    for item in extra:
        if key(item) not in seen:
            seen.add(key(item))
            first.append(item)
    return first


class Adapter(object):
    adapter_id = 'base'
    name = 'Base adapter'

    def search(self, query):
        """Return movie dicts: title, year, url, poster, plot, adapter_id, adapter_name."""
        raise NotImplementedError

    def sources(self, movie):
        """Return dicts: host, language, quality, play_url, adapter_name."""
        return []


def source_details_text(source):
    """Return only the submitted source's language/subtitle note for display."""
    raw = source.get('language') if isinstance(source, dict) else None
    value = ' '.join(str(raw).split()) if raw is not None else ''
    return '' if value.casefold() in ('', 'n/a', 'none', 'null', 'unknown') else value


import re as _re

def canonical_hostname(url):
    """Return a normalized DNS hostname, omitting only the conventional www prefix."""
    from urllib.parse import urlparse
    host = (urlparse(url or '').hostname or '').lower()
    return host[4:] if host.startswith('www.') else host


def is_voe_host(url):
    host = canonical_hostname(url)
    return host == 'voe.sx' or host.endswith('.voe.sx')


_QUALITY_TEXT = _re.compile(r'^(FULL\s?HD|FHD|HD|UHD|4K|2160P?|1080P?|720P?)$', _re.I)
_QUALITY_CLASS = _re.compile(r'hd|qual|res|badge|tag', _re.I)


def detect_quality(node):
    """'HD' / '1080p' ... when a quality badge (e.g. <span class="hd-tag">HD</span>) is inside the BeautifulSoup node."""
    if node is None:
        return ''
    for el in node.find_all(['span', 'div', 'small', 'b', 'i', 'em', 'strong', 'label']):
        text = ' '.join(el.get_text(' ', strip=True).split())
        if not _QUALITY_TEXT.match(text):
            continue
        classes = ' '.join(el.get('class') or [])
        if classes and not _QUALITY_CLASS.search(classes):
            continue
        key = text.upper().replace(' ', '')
        if key in ('FULLHD', 'FHD', '1080', '1080P'):
            return '1080p'
        if key in ('4K', 'UHD', '2160', '2160P'):
            return '4K'
        if key in ('720', '720P'):
            return '720p'
        return 'HD'
    return ''


_VOE_BARE_ID = _re.compile(r'^/([a-z0-9]{12})/?$')
_NOT_VOE = ('streamtape', 'doodstream', 'dood.', 'filemoon', 'mixdrop', 'upstream', 'vidmoly', 'vinovo', 'vidara',
            'indavideo', 'videa.hu', 'ok.ru', 'youtube', 'youtu.be')


def normalize_mirror(url):
    """VOE keeps rotating its domains (susanexpectcare.com, arianathankspecial.com ...) and ResolveURL cannot
    know them all. The same 12-character id always works on voe.sx: return (url, True) after that rewrite."""
    from urllib.parse import urlparse
    parsed = urlparse(url or '')
    host = parsed.netloc.lower()
    match = _VOE_BARE_ID.match(parsed.path or '')
    if not match or not host or host.endswith('voe.sx') or any(token in host for token in _NOT_VOE):
        return url, False
    return 'https://voe.sx/e/%s' % match.group(1), True
