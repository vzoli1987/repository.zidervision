# -*- coding: utf-8 -*-
"""Epizód-keresés a cím szerint kereshető hostokon (OK.RU, INDAVIDEO, VK VIDEO, VIDEA).

A sorozatoldalak nem mindig adnak forrást egy részhez, ezért ez a „Keresés a hostokon” sor a részhez tartozó
feltöltéseket keresi, ha a feltöltő jelölte a részt (S01E02, „1. évad 2. rész”, 1x02). Csak az egyező szám fogadható el.
"""
from __future__ import absolute_import

import importlib
import re
from concurrent.futures import ThreadPoolExecutor

from .okru import _ascii, _words, JUNK
from .stb import quality_language

try:
    import xbmc
except ImportError:  # pragma: no cover
    xbmc = None

MIN_MINUTES = 8
MAX_MINUTES = 200
MAX_ROWS = 8
SE_RE = re.compile(r'\bs\s?0*(\d{1,2})\s?[ex]\s?0*(\d{1,3})\b')
X_RE = re.compile(r'\b0*(\d{1,2})x0*(\d{1,3})\b')
HU_RE = re.compile(r'\b0*(\d{1,2})\s*\.?\s*evad\W{0,6}0*(\d{1,3})\s*\.?\s*resz\b')
RESZ_RE = re.compile(r'\b0*(\d{1,3})\s*\.?\s*(?:resz|epizod|rész)\b')


def _module(name):
    # a csomag __init__-je az adapter-példányt is „okru” néven exportálja, ezért a modult importlib hozza
    return importlib.import_module('.' + name, __package__)


def _log(message):
    if xbmc is not None:
        xbmc.log('[plugin.video.flixvision] RÉSZKERESÉS: %s' % message, xbmc.LOGINFO)


def parse_numbers(text):
    """(évad, rész) egy részcímből („1. évad · 2. rész”, S01E02, 1x02); (0, 0), ha nem ismerhető fel."""
    low = _ascii(text)
    for regex in (SE_RE, HU_RE, X_RE):
        match = regex.search(low)
        if match:
            return int(match.group(1)), int(match.group(2))
    return 0, 0


def episode_matches(video_title, series_words, season, episode):
    """A feltöltés címe tartalmazza a sorozat szavait és pontosan a keresett évad/rész jelölést?"""
    if not set(series_words) <= set(_words(video_title)):
        return False
    low = _ascii(video_title)
    if JUNK.search(low):
        return False
    found = parse_numbers(video_title)
    if found != (0, 0):
        return found == (season, episode)
    return False


def _queries(series, season, episode):
    return ['%s S%02dE%02d' % (series, season, episode),
            '%s %d. évad %d. rész' % (series, season, episode)]


def _okru(series, season, episode):
    okru = _module('okru')
    out = []
    for query in _queries(series, season, episode):
        try:
            for item in okru._fetch_list(query):
                out.append(('ok.ru', item['title'], item['minutes'], item['height'], 'https://ok.ru/video/%s' % item['id']))
        except Exception as exc:  # noqa: BLE001
            _log('OK.RU: %s' % exc)
    return out


def _indavideo(series, season, episode):
    indavideo = _module('indavideo')
    out = []
    for query in _queries(series, season, episode):
        try:
            for item in indavideo._page(query, 1):
                out.append(('indavideo.hu', item['title'], item['minutes'], 0, item['id']))
        except Exception as exc:  # noqa: BLE001
            _log('INDAVIDEO: %s' % exc)
    return out


def _vkvideo(series, season, episode):
    vkvideo = _module('vkvideo')
    out = []
    try:
        for items in vkvideo._fetch_all(_queries(series, season, episode)):
            for item in items:
                out.append(('vkvideo.ru', item['title'], item['minutes'], item['height'], vkvideo.source_url(item)))
    except Exception as exc:  # noqa: BLE001
        _log('VK VIDEO: %s' % exc)
    return out


def _videa(series, season, episode):
    videa = _module('videa')
    out = []
    for query in _queries(series, season, episode):
        try:
            for item in videa._page(query):
                out.append(('videa.hu', item['title'], item['minutes'], 0, item['id']))
        except Exception as exc:  # noqa: BLE001
            _log('VIDEA: %s' % exc)
    return out


FETCHERS = (('OK.RU', _okru), ('INDAVIDEO', _indavideo), ('VK VIDEO', _vkvideo), ('VIDEA', _videa))


def search_episode(series, season, episode):
    """Forrássorok (host, quality, language, source_url, adapter_name, adapter_id) az adott részhez."""
    words = _words(series)
    if not words or season < 1 or episode < 1:
        return []
    with ThreadPoolExecutor(max_workers=len(FETCHERS)) as pool:
        futures = [(name, pool.submit(fetch, series, season, episode)) for name, fetch in FETCHERS]
        results = []
        for name, future in futures:
            try:
                results.append((name, future.result(timeout=40)))
            except Exception as exc:  # noqa: BLE001
                _log('%s: %s' % (name, exc))
    rows, seen = [], set()
    for name, items in results:
        for host, title, minutes, height, url in items:
            if url in seen or not (MIN_MINUTES <= minutes <= MAX_MINUTES):
                continue
            seen.add(url)
            if not episode_matches(title, words, season, episode):
                continue
            quality, language = quality_language(title)
            if not quality and height:
                quality = '1080p' if height >= 1080 else '720p' if height >= 720 else '480p' if height >= 480 else ''
            rows.append({'host': host, 'storage': '', 'quality': quality, 'language': language,
                         'source_url': url, 'play_url': '', 'adapter_name': name, 'adapter_id': name.lower().replace('.', '')})
        _log('%s „%s” S%02dE%02d: %d találat' % (name, series, season, episode, len(items)))
    return rows[:MAX_ROWS * len(FETCHERS)]
