# -*- coding: utf-8 -*-
"""STB.hu adapter: a videóletöltő oldal keresője a beküldött Videa-videók között (/kereses/<szó>).
A találat linkje a Videa azonosítót tartalmazza (/videa/<id>), a lejátszást a ResolveURL végzi; az oldal letöltő
funkcióját nem használjuk. Indavideo-találatok címalapú linket kapnak (nincs bennük azonosító): kimaradnak."""
from __future__ import absolute_import

import re
import unicodedata
from html import unescape
from urllib.parse import urljoin, urlparse

from resources.lib.lazy import BeautifulSoup

from .base import Adapter, memoize_matches

try:
    import xbmc
except ImportError:       # tesztkörnyezet
    xbmc = None
from ..net import SourceUnavailable, get
from .srzt import _player_label

BASE_URL = 'https://www.stb.hu'
SITE_NAME = 'STB.hu'
ADAPTER_ID = 'stb'
VIDEA_PATH = re.compile(r'^/videa/([A-Za-z0-9]{12,24})/?$')
EPISODE_RE = re.compile(r'\bS\d{1,2}\s*E\d{1,3}\b|\b\d+\.\s*(?:évad|évad|rész)\b|\bévad\b', re.I)
MAX_ROWS = 12


def _log(message):
    if xbmc is not None:
        xbmc.log('[plugin.video.flixvision] STB: %s' % message, xbmc.LOGINFO)


def _ascii(value):
    return unicodedata.normalize('NFKD', value or '').encode('ascii', 'ignore').decode('ascii')


def normalize_title(value):
    text = _ascii((value or '').casefold())
    text = re.sub(r'\b(?:19|20)\d{2}\b', ' ', text)
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', text).split())


def slug(value):
    """A kereső címe: ékezet nélküli, kötőjeles („Sikoly 7.” → sikoly-7)."""
    text = re.sub(r'\b(?:19|20)\d{2}\b', ' ', _ascii(value).lower())
    return re.sub(r'[^a-z0-9]+', '-', text).strip('-')


def _year_of(value):
    found = re.search(r'\b((?:19|20)\d{2})\b', value or '')
    return int(found.group(1)) if found else 0


def year_fits(title, want_year, tolerance=1):
    """Szigorú: ha évet kértünk, csak az a feltöltés jó, amelynek a címe a kért évet (±1) tartalmazza.
    Évszám nélküli cím nem fogadható el, mert nem tudható, melyik film (az STB-n nincs leírás/dátum)."""
    if not want_year:
        return True
    have = _year_of(title)
    return bool(have) and abs(have - want_year) <= tolerance


def title_matches(want, have):
    """A kért cím összefüggő szósorként szerepel a találat címében, és utána nem áll szám (Sikoly 7 ≠ Sikoly 7 2.)."""
    want_tokens, have_tokens = want.split(), have.split()
    if not want_tokens:
        return False
    size = len(want_tokens)
    for start in range(0, len(have_tokens) - size + 1):
        if have_tokens[start:start + size] == want_tokens:
            following = have_tokens[start + size] if start + size < len(have_tokens) else ''
            if not following.isdigit():
                return True
    return False


def parse_search(html, final=BASE_URL + '/'):
    """[(cím, videa_azonosító)] a találati listából; a „kapcsolódó” widget linkjei (utm_) kimaradnak."""
    out, seen = [], set()
    soup = BeautifulSoup(html or '', 'html.parser')
    for link in soup.find_all('a', href=True):
        href = unescape(link['href'])
        if 'utm_' in href:
            continue
        parsed = urlparse(urljoin(final, href))
        if (parsed.hostname or '').lower() not in ('stb.hu', 'www.stb.hu'):
            continue
        match = VIDEA_PATH.match(parsed.path)
        title = ' '.join(link.get_text(' ', strip=True).split())
        if match and title and match.group(1) not in seen:
            seen.add(match.group(1))
            out.append((title, match.group(1)))
    return out


def quality_language(title):
    """(minőség, nyelv/megjegyzés) a feltöltő által adott címből."""
    text = _ascii(title).lower()
    quality = ''
    for pattern, label in ((r'2160p|\b4k\b', '4K'), (r'1080p|full\s?hd|fhd', '1080p'), (r'720p', '720p'),
                           (r'\bhd\b', 'HD'), (r'webrip|web-dl|webdl', 'WEBRip'), (r'dvd', 'DVD'),
                           (r'hdcam|\bcam\b|mozis|mozi\s', 'HDCAM'), (r'tvrip', 'TVRip')):
        if re.search(pattern, text):
            quality = label
            break
    if re.search(r'felirat|hunsub|\bsub\b|angol', text):
        language = 'Felirat'
    elif re.search(r'magyar|\bhun\b|szinkron|hang', text):
        language = 'HU'
    else:
        language = ''
    return quality, language


def _log_search(query, found, kept):
    _log('keresés „%s”: %d találat, %d címre egyezik: %s' % (query, found, len(kept), ', '.join(t for t, _ in kept[:6])))


class StbAdapter(Adapter):
    adapter_id = ADAPTER_ID
    name = SITE_NAME

    @memoize_matches()
    def _matches_cached(self, query, year=0):
        return self._matches_uncached(query, year)

    def _matches_uncached(self, query, year=0):
        words = slug(query)
        if not words:
            return []
        want = normalize_title(query)
        found = []
        seen_ids = set()
        pages = [words] + (['%s-%d' % (words, year)] if year else [])      # the site's search weighs the year token too
        error = None
        for page in pages:
            try:
                body, final = get('%s/kereses/%s' % (BASE_URL, page), headers={'Referer': BASE_URL + '/'})
            except SourceUnavailable as exc:
                error = exc
                continue
            for title, vid in parse_search(body, final):
                if vid not in seen_ids:
                    seen_ids.add(vid)
                    found.append((title, vid))
        if not found and error is not None:
            raise error
        keep = [(title, vid) for title, vid in found
                if title_matches(want, normalize_title(title)) and not EPISODE_RE.search(title)]
        dropped = [t for t, _ in keep if not year_fits(t, year)]
        keep = [(t, v) for t, v in keep if year_fits(t, year)]
        if year:       # uploads that name the wanted year first
            keep.sort(key=lambda item: 0 if _year_of(item[0]) and abs(_year_of(item[0]) - year) <= 1 else 1)
        _log_search(query, len(found), keep)
        if dropped:
            _log('feltöltés kihagyva, a címe nem a kért évet (%s) tartalmazza: %s' % (year, ', '.join(dropped[:6])))
        return keep[:MAX_ROWS]

    def search(self, query):
        return self.search_with_meta(query, {})

    def search_with_meta(self, query, metadata):
        """Egyetlen „film” a kért címmel, ha van egyező feltöltés; a lejátszási sorok a sources()-ban jönnek."""
        year = _year_of(str((metadata or {}).get('year') or ''))
        try:
            keep = self._matches_cached(query, year)
        except SourceUnavailable:
            return []
        if not keep:
            return []
        return [{'title': ' '.join(query.split()), 'year': '', 'url': '%s/kereses/%s' % (BASE_URL, slug(query)),
                 'poster': '', 'plot': '', 'adapter_id': self.adapter_id, 'adapter_name': self.name,
                 'query': query, 'want_year': year}]

    def sources(self, movie):
        query = movie.get('query') or movie.get('title') or ''
        rows = []
        for title, video_id in self._matches_cached(query, int(movie.get('want_year') or 0)):
            quality, language = quality_language(title)
            rows.append({'found_title': title, 'host': _player_label('https://videa.hu/player?v=%s' % video_id), 'storage': '', 'quality': quality,
                         'language': language,
                         'source_url': 'https://videa.hu/player?v=%s' % video_id, 'play_url': '',
                         'adapter_name': self.name, 'adapter_id': self.adapter_id})
        return rows


adapter = StbAdapter()
