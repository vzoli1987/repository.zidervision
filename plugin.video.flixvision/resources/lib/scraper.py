# -*- coding: utf-8 -*-
"""Mafab.hu scraper. No Kodi imports here so it can be tested standalone.

The site layout is discovered at runtime (menu links, search form, next-page
link) instead of hard-coding URLs, so small site changes do not break it.
If the site changes a lot, adjust the constants in the CONFIG block.
"""
import datetime
import hashlib
import json
import os
import re
from html import unescape as unescape_html
from html import unescape
import time
from urllib.parse import quote_plus, urljoin, urlparse

from resources.lib.lazy import requests
from resources.lib.lazy import BeautifulSoup

from .cache import get_cache
from .perf import timed

# ----------------------------------------------------------------- CONFIG --
BASE = 'https://www.mafab.hu/'

HEADERS = {
    # Nem adjuk ki magunkat böngészőnek: a Python TLS-ujjlenyomata nem Chrome-é, az eltérést a Cloudflare kihívással jutalmazza
    'User-Agent': 'Mozilla/5.0 (Kodi; plugin.video.flixvision) AppleWebKit/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'hu-HU,hu;q=0.9,en;q=0.5',
}
# Böngészőhöz hasonló teljes fejléc a 403 (WAF) utáni újrapróbához
RETRY_HEADERS = {
    'Referer': 'https://www.mafab.hu/',
}
BLOCK_CODES = (403, 429)
BLOCK_MEMORY = 180      # ennyi másodpercig nem kérjük újra az elutasított oldalt

# Main-menu labels looked up on the home page: (label, kind)
# kind "video"  -> items are played directly
# kind "film"   -> items open a detail folder (info + trailers)
MENU_LABELS = [
    ('Előzetesek', 'video'),
    ('Kulisszák mögött', 'video'),
    ('Filmklip', 'video'),
    ('Interjú', 'video'),
    ('Legjobb Filmek', 'film'),
    ('Új filmadatlapok', 'film'),
    ('Legjobb Sorozatok', 'series'),
    ('Sorozatok', 'series'),
]

# Menu links seen in the site's own navigation (paths are relative to BASE).
STATIC_MENU = [
    ('Jelenleg a mozikban', 'cinema/premier/jelenleg-a-mozikban', 'film'),
    ('Hamarosan a mozikban', 'cinema/premier/hamarosan-a-mozikban', 'film'),
    ('Korábbi premierek', 'cinema/premier/korabbi-premierek', 'film'),
    ('Streaming premierek', 'vod/streaming-premierek', 'film'),
    ('Netflix: megjelenések', 'netflix/megjelenesek/filmek-es-sorozatok/', 'film'),
    ('Netflix: népszerű filmek', 'netflix/nepszeru-filmek', 'film'),
    ('Netflix: népszerű sorozatok', 'netflix/nepszeru-sorozatok', 'series'),
]

PAIR_LABELS = {
    'rendező': 'directors', 'rendezo': 'directors',
    'író': 'writers', 'iro': 'writers', 'forgatókönyv': 'writers', 'forgatókönyvíró': 'writers',
    'szereplők': 'cast', 'szereplo': 'cast', 'színészek': 'cast', 'főszereplők': 'cast',
    'műfaj': 'genres', 'műfajok': 'genres',
    'ország': 'countries', 'országok': 'countries', 'gyártó ország': 'countries',
    'gyártási ország': 'countries', 'származási ország': 'countries',
    'játékidő': 'runtime', 'hossz': 'runtime', 'játékidő (perc)': 'runtime',
    'bemutató': 'premiered', 'magyarországi bemutató': 'premiered', 'bemutató dátuma': 'premiered',
    'premier': 'premiered', 'magyarországi premier': 'premiered', 'premier dátuma': 'premiered',
    'hazai bemutató': 'premiered', 'hazai premier': 'premiered', 'mozis bemutató': 'premiered',
    'gyártási év': 'year', 'megjelenés éve': 'year',
    'korhatár': 'mpaa', 'besorolás': 'mpaa',
    'forgalmazó': 'studios', 'gyártó': 'studios', 'stúdió': 'studios', 'gyártó cég': 'studios',
    'eredeti cím': 'originaltitle', 'angol cím': 'originaltitle',
}
LIST_FIELDS = {'directors', 'writers', 'cast', 'genres', 'countries', 'studios'}

# Streaming providers: (slug in /vod/korabbi-premierek/<slug>, name, colour)
PROVIDERS = [
    ('netflix', 'Netflix', 'FFE50914'),
    ('hbo', 'HBO Max', 'FFB26BFF'),
    ('tvgo', 'Telekom FilmPremier', 'FFE20074'),
    ('appletv', 'Apple TV', 'FFD1D5DB'),
    ('amazon', 'Amazon Prime Video', 'FF00A8E1'),
    ('disney', 'Disney+', 'FF4F7CFF'),
    ('skyshowtime', 'SkyShowtime', 'FFFF8C42'),
]
PROVIDER_BY_SLUG = {slug: (name, color) for slug, name, color in PROVIDERS}
# How a platform badge on a list card is recognised: tooltip text, click-event name, logo file
PROVIDER_PATTERNS = [
    ('netflix', re.compile(r'netflix', re.I)),
    ('hbo', re.compile(r'hbo|\bmax\b', re.I)),
    ('tvgo', re.compile(r'telekom|tv\s?go|tvgo|filmpremier', re.I)),
    ('appletv', re.compile(r'apple', re.I)),
    ('amazon', re.compile(r'amazon|prime', re.I)),
    ('disney', re.compile(r'disney', re.I)),
    ('skyshowtime', re.compile(r'sky\s?showtime', re.I)),
]
PROVIDER_LOGOS = {'24': 'netflix', '25': 'hbo', '31': 'appletv', '32': 'amazon', '45': 'skyshowtime'}
VOD_PAGE = BASE + 'vod/%s'   # % 'streaming-premierek' (upcoming) or 'korabbi-premierek' (earlier)
# page areas that hold site-wide navigation, never a film's own streaming info
NAV_CLASS_RE = re.compile(r'rsubmenu|page-header|main-category|navbar|footer|mfb_nav|submenu', re.I)

TV_PAGE = BASE + 'tv/tv_kinalat'
TV_AJAX = BASE + 'tv/index.php'
TIME_RE = re.compile(r'(?<!\d)([01]?\d|2[0-3])[:.]([0-5]\d)(?!\d)')

# People (celebrities) list: /stars/szemelyisegek/<page>/?yrf=&yrt=&genre=<role>&cat=undefined
PEOPLE_BASE = BASE + 'stars/szemelyisegek/'
PEOPLE_ROLES = [('', 'Legnépszerűbb személyiségek'), ('41', 'Színészek'), ('5', 'Rendezők'),
                ('17', 'Írók'), ('19', 'Zeneszerzők'), ('6', 'Operatőrök')]
BIRTHDAYS_PAGE = BASE + 'stars/szuletesnapok/'
PERSON_RE = re.compile(r'/people/[^/]*-(\d+)\.html?$')
BIRTH_RE = re.compile(r'szül\.\s*((?:1[6-9]|20)\d{2})\.\s*(\d{1,2})\.\s*(\d{1,2})')
SIDEBAR_RE = re.compile(r'rightside|sidebox|most-read|most_visited|submenu|rsubmenu|footer|page-header|navbar', re.I)

# Detail/item pages end with "-<id>.html"
ITEM_RE = re.compile(r'-(\d+)\.html?$')
# First path segments that are never movies/series
SKIP_SEGMENTS = {'user', 'users', 'stars', 'star', 'hirek', 'news', 'magazin',
                 'people', 'celebs', 'kozosseg', 'community', 'profil'}

YT_RE = re.compile(
    r'(?:youtube(?:-nocookie)?\.com/(?:embed/|watch\?v=|v/)|youtu\.be/|'
    r'i\.ytimg\.com/vi/|img\.youtube\.com/vi/)([A-Za-z0-9_-]{11})')
YT_KEY_RE = re.compile(
    r'["\'](?:youtubeId|youtube_id|videoId|ytid|yt_id)["\']\s*[:=]\s*["\']([A-Za-z0-9_-]{11})["\']')
DIRECT_RE = re.compile(r'https?:[^\s"\'<>\\]+?\.(?:m3u8|mp4)(?:\?[^\s"\'<>\\]*)?')
# Trailing year, with or without brackets: "A kaptár (2026)", "A kaptár 2026".
# Only plausible release years, so "Blade Runner 2049" keeps its title.
YEAR_RE = re.compile(r'\s*[\(\[]?\b((?:19\d{2}|20[0-2]\d|2030))\b[\)\]]?\s*$')
NUMBER_ONLY_TITLE_RE = re.compile(r'^\s*(?:#\s*)?\d{1,3}\.?(?:\s+(?:#\s*)?\d{1,3}\.?)?\s*$')
NEXT_TEXTS = {'következő', 'tovább', '›', '»', '>', 'next', 'következő oldal'}


HU_MONTHS = {'január': 1, 'február': 2, 'március': 3, 'április': 4, 'május': 5, 'június': 6,
             'július': 7, 'augusztus': 8, 'szeptember': 9, 'október': 10, 'november': 11,
             'december': 12, 'jan': 1, 'feb': 2, 'márc': 3, 'ápr': 4, 'máj': 5, 'jún': 6,
             'júl': 7, 'aug': 8, 'szept': 9, 'okt': 10, 'nov': 11, 'dec': 12}


def parse_date(value):
    """'2026. 10. 29.', '2026-10-29' or '2026. október 29.' -> '2026-10-29' ('' if no full date)."""
    text = (value or '').lower()
    num = re.search(r'((?:19|20)\d{2})\D{1,3}(\d{1,2})\D{1,3}(\d{1,2})(?!\d)', text)
    if num and 1 <= int(num.group(2)) <= 12 and 1 <= int(num.group(3)) <= 31:
        return '%s-%02d-%02d' % (num.group(1), int(num.group(2)), int(num.group(3)))
    named = re.search(r'((?:19|20)\d{2})\.?\s*([a-záéíóöőúüű]+)\.?\s*(\d{1,2})', text)
    if named and named.group(2) in HU_MONTHS and 1 <= int(named.group(3)) <= 31:
        return '%s-%02d-%02d' % (named.group(1), HU_MONTHS[named.group(2)], int(named.group(3)))
    return ''


# Series cues. "sorozatgyilkos" or "események sorozata" must NOT count, so only precise phrases do.
_L = r'a-záéíóöőúüű'
SERIES_TITLE_RE = re.compile(r'(?<![%s])(?:\d+\.\s*évad|évad|season\s*\d+|sorozat|series)(?![%s])' % (_L, _L), re.I)
SERIES_PLOT_RE = re.compile(
    r'(?<![%s])(?:'
    r'\d+\.\s*évad\w*|évad(?:ban|ában|ot|jában|zár\w*|nyit\w*)?|epizód\w*|season\s*\d+'
    r'|miniszéria|minisorozat\w*|(?:tv|tévé|web|anime|streaming|televíziós)-?sorozat\w*'
    r'|(?:dráma|krimi|vígjáték|komédia|thriller|horror|sci-?fi|animációs|rajzfilm|valóság|dokumentum|romantikus'
    r'|akció|kaland|fantasy|szatíra|antológia|szkeccskomédia|szappan|családi|háborús|történelmi)sorozat\w*'
    r'|(?:a|az|ez|az új|a nagy sikerű|a népszerű)\s+sorozat(?:ban|ot|ból|nak|hoz)?'
    r')(?![%s])' % (_L, _L), re.I)


def clean_channel(value):
    """'21:00 STORY4' / 'STORY4 - 21:00-22:30' -> 'STORY4'."""
    value = re.sub(r'(?<!\d)(?:[01]?\d|2[0-3])[:.][0-5]\d(?!\d)', ' ', value or '')
    value = re.sub(r'\s+', ' ', value).strip(' \t-\u2013\u2014|\u2022:,')
    return value


def guess_series(title, plot=''):
    """True when the title or plot clearly refers to a TV series. A hint, not a certainty."""
    return bool(SERIES_TITLE_RE.search(title or '') or SERIES_PLOT_RE.search(plot or ''))


class ScrapeError(Exception):
    pass


def split_year(value):
    """'A kaptár 2026' -> ('A kaptár', 2026). Leaves titles that are only a year alone."""
    value = ' '.join((value or '').split())
    match = YEAR_RE.search(value)
    if match and value[:match.start()].strip():
        return value[:match.start()].strip(), int(match.group(1))
    return value, None


def is_placeholder_title(value):
    """True for list counters misread as titles, while keeping genuine numeric titles like 1917."""
    return bool(NUMBER_ONLY_TITLE_RE.fullmatch(' '.join((value or '').split())))


def decode_body(resp):
    """Decode a response: UTF-8 first (never trust charset guessing), then the
    declared charset, then Latin-2 which is the usual Hungarian legacy encoding."""
    raw = resp.content
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        pass
    # A UTF-8 page with a few stray bad bytes must not be read as Latin-2/cp1250
    # (that turns every accent into mojibake such as "TÃ¡gra"): keep UTF-8 when valid
    # multi-byte characters clearly outnumber the bad bytes.
    lenient = raw.decode('utf-8', 'replace')
    bad = lenient.count('\ufffd')
    good = sum(1 for ch in lenient if ord(ch) > 127 and ch != '\ufffd')
    if good >= 20 and good > 5 * bad:
        return lenient
    declared = re.search(br'charset=["\']?([A-Za-z0-9_-]+)', raw[:4096])
    for enc in (declared.group(1).decode('ascii') if declared else None,
                'iso-8859-2', 'cp1250'):
        if enc:
            try:
                return raw.decode(enc)
            except (UnicodeDecodeError, LookupError):
                continue
    return raw.decode('utf-8', 'replace')


_STRIP_RE = re.compile(
    r'<script\b(?![^>]*ld\+json)[^>]*>.*?</script\s*>|<style\b[^>]*>.*?</style\s*>|<noscript\b[^>]*>.*?</noscript\s*>|'
    r'<svg\b[^>]*>.*?</svg\s*>|<!--.*?-->|<iframe\b[^>]*>.*?</iframe\s*>', re.I | re.S)


def repair_mojibake(text):
    """Undo UTF-8 text that was decoded as Latin-2/cp1250 ("TÃ¡gra" -> "Tágra"); only when it round-trips cleanly."""
    if not text or not re.search('[\u0102\u00c3\u0139\u0143]', text):
        return text
    for enc in ('iso-8859-2', 'cp1250'):
        try:
            return text.encode(enc).decode('utf-8')
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    return text


_DIV_TAG_RE = re.compile(r'<div\b|</div\s*>', re.I)
# a filmoldalak terjedelmes, a filmről semmit nem mondó blokkjai: rejtett képgaléria, ajánló-karusszelek
_FAT_BLOCKS = (re.compile(r'class="pswp_gallery"'), re.compile(r'id="slick-topstreaming-container"'),
               re.compile(r'class="[^"]*\btv-carousel-container\b'))


def cut_fat_blocks(html):
    """A filmoldal felesleges, nagy <div> blokkjainak kivágása a (lassú) elemzés előtt."""
    for marker in _FAT_BLOCKS:
        for _ in range(4):
            found = marker.search(html)
            if not found:
                break
            start = html.rfind('<div', 0, found.start())
            if start < 0:
                break
            depth, end = 0, -1
            for tag in _DIV_TAG_RE.finditer(html, start):
                depth += 1 if tag.group(0)[1] != '/' else -1
                if depth == 0:
                    end = tag.end()
                    break
            if end < 0:
                break
            html = html[:start] + html[end:]
    return html


def make_soup(html, cut=False):
    """BeautifulSoup over the markup that matters: scripts, styles, svg and comments (ads, trackers,
    icons) are cut out first - they are most of a page and html.parser is slow on a phone."""
    with timed('parse %d KB' % (len(html or '') // 1024), 80):
        text = _STRIP_RE.sub('', repair_mojibake(html) or '')
        if cut:
            text = cut_fat_blocks(text)
        return BeautifulSoup(text, 'html.parser')


class Scraper(object):
    def __init__(self, cache_dir=None, ttl_hours=6, debug=False, log=None):
        self.cache_dir = cache_dir
        self.last_search_people = []
        self._soups = {}
        self.ttl = int(ttl_hours) * 3600
        self.debug = debug
        self.log = log or (lambda msg: None)
        self._session = None
        # one SQLite file in the profile folder (cache_dir is only used for debug dumps)
        self.db = get_cache(os.path.dirname(os.path.normpath(cache_dir))) if cache_dir else None
        if debug and cache_dir and not os.path.isdir(cache_dir):
            os.makedirs(cache_dir, exist_ok=True)

    @property
    def session(self):
        """A requests-munkamenet csak az első letöltéskor jön létre (a modul betöltése másodpercekig tart)."""
        if self._session is None:
            self._session = requests.Session()
            self._session.headers.update(HEADERS)
        return self._session

    # ------------------------------------------------------------- fetch --
    def _html_key(self, url):
        return 'html:' + hashlib.md5(url.encode('utf-8')).hexdigest()

    def get_html(self, url, referer=None, force=False):
        """referer: a lekérést a böngészőhöz hasonlóan az adott oldalról „kattintottuk”; force: a felhasználó
        által indított újrapróbálkozás, a korábbi elutasítás emlékét nem vesszük figyelembe."""
        key = self._html_key(url)
        if self.db is not None and self.ttl > 0:
            cached = self.db.get_text(key, self.ttl)
            if cached is not None:
                return cached
        blocked_key = 'blocked:' + key
        if not force and self.db is not None and self.db.get_json(blocked_key, BLOCK_MEMORY) is not None:
            raise ScrapeError('403 Client Error: Forbidden for url: %s (korábban elutasítva)' % url)
        self.log('GET %s' % url)
        try:
            with timed('mafab GET %s' % url[:80]):
                if referer:
                    resp = self.session.get(url, timeout=20, headers=dict(
                        RETRY_HEADERS, Referer=referer))
                else:
                    resp = self.session.get(url, timeout=20)
            if resp.status_code in BLOCK_CODES:
                resp = self._retry_blocked(url, resp)
            resp.raise_for_status()
        except requests.RequestException as exc:
            if self.db is not None and '403' in str(exc):
                self.db.set_json(blocked_key, 1)
            raise ScrapeError(str(exc))
        html = decode_body(resp)
        if self.db is not None and self.ttl > 0:
            self.db.set_text(key, html)
        if self.debug and self.cache_dir:
            try:
                os.makedirs(self.cache_dir, exist_ok=True)
                with open(os.path.join(self.cache_dir, 'last.html'), 'w', encoding='utf-8') as fh:
                    fh.write('<!-- %s -->\n%s' % (url, html))
            except OSError:
                pass
        return html

    def _retry_blocked(self, url, first):
        """403/429 után: diagnosztika a naplóba, majd egyszer újra böngészőszerű fejléccel
        (és a főoldal előzetes meglátogatásával a sütikért). Nem kerüli meg a védelmet:
        ha az oldal ezután is elutasít, a hibát jelezzük."""
        try:
            head = (first.text or '')[:100].replace('\n', ' ')
        except Exception:   # noqa: BLE001
            head = ''
        self.log('HTTP %s %s server=%s cf-ray=%s cf-mitigated=%s body=%r' % (
            first.status_code, url, first.headers.get('server'), first.headers.get('cf-ray'),
            first.headers.get('cf-mitigated'), head))
        try:
            if not getattr(self, '_warmed', False):
                self._warmed = True
                self.session.get(BASE, timeout=15, headers=RETRY_HEADERS)
            second = self.session.get(url, timeout=20, headers=RETRY_HEADERS)
        except requests.RequestException:
            return first
        self.log('retry HTTP %s %s' % (second.status_code, url))
        return second

    def get_soup(self, url, referer=None, force=False):
        soup = self._soups.get(url)
        if soup is None:
            soup = self._soups[url] = make_soup(self.get_html(url, referer=referer, force=force))
        return soup

    # -------------------------------------------------------------- menu --
    def discover_menu(self):
        """Return [(label, url, kind)] for known menu labels found on the home page."""
        cached = self._menu_cached()
        if cached is not None:
            return cached
        menu = self._discover_menu()
        self._menu_store(menu)
        return menu

    def _menu_cached(self):
        data = self.db.get_json('menu', 24 * 3600) if self.db is not None else None
        return [tuple(row) for row in data] if isinstance(data, list) and data else None

    def _menu_store(self, menu):
        if self.db is not None and menu:
            self.db.set_json('menu', menu)

    def _discover_menu(self):
        soup = self.get_soup(BASE)
        wanted = {label.lower(): kind for label, kind in MENU_LABELS}
        found = {}
        for a in soup.find_all('a', href=True):
            text = a.get_text(' ', strip=True).lower()
            if text in wanted and text not in found:
                href = urljoin(BASE, a['href'])
                if href.rstrip('/') != BASE.rstrip('/') and not href.endswith('#'):
                    found[text] = (a.get_text(' ', strip=True), href, wanted[text])
        # keep the order defined in MENU_LABELS, then the fixed links
        menu = [found[label.lower()] for label, _ in MENU_LABELS
                if label.lower() in found]
        known = set(url.rstrip('/') for _, url, _ in menu)
        for label, path, kind in STATIC_MENU:
            url = urljoin(BASE, path)
            if url.rstrip('/') not in known:
                menu.append((label, url, kind))
        return menu

    # ------------------------------------------------------------- lists --
    @staticmethod
    def _img_url(img, base_url):
        if img is None:
            return ''
        for attr in ('data-src', 'data-original', 'data-lazy-src', 'src'):
            val = img.get(attr)
            if val and not val.startswith('data:'):
                return urljoin(base_url, val)
        return ''

    @staticmethod
    def provider_from_badge(a):
        """Provider slug for a '.premiere-data--platform a' badge, or ''."""
        img = a.find('img')
        clicked = re.search(r"'([^']+?)\s+click'", a.get('onclick') or '')
        hay = ' '.join([a.get('title') or '', clicked.group(1) if clicked else '',
                        (img.get('alt') or '') if img else ''])
        for slug, pattern in PROVIDER_PATTERNS:
            if pattern.search(hay):
                return slug
        logo = re.search(r'/logo/(\d+)\.', (img.get('src') or '') if img else '')
        return PROVIDER_LOGOS.get(logo.group(1), '') if logo else ''

    def parse_cards(self, cards, base_url):
        """mafab's movie listing cards: title, year, art, plot, genres, premiere, platform."""
        out, seen = [], set()
        for card in cards:
            link = None
            for a in card.find_all('a', href=True):
                if ITEM_RE.search(urlparse(a['href'].split('#')[0]).path):
                    link = a
                    break
            if link is None:
                continue
            href = urljoin(base_url, link['href'].split('#')[0])
            if href in seen:
                continue
            seen.add(href)
            title_el = card.select_one('.movie-title')
            title = ' '.join((title_el.get_text(' ', strip=True) if title_el else
                              (link.get('title') or '')).split())
            if not title or is_placeholder_title(title):
                continue
            clean, year_in_title = split_year(title)
            year_el = card.select_one('.movie-year')
            year = None
            if year_el is not None:
                found = re.search(r'(?:19|20)\d{2}', year_el.get_text())
                year = int(found.group(0)) if found else None
            thumb = ''
            holder = card.select_one('.image--grid[data-src]') or card.select_one('[data-src]')
            if holder is not None:
                thumb = urljoin(base_url, holder['data-src'])
            elif card.find('img'):
                thumb = self._img_url(card.find('img'), base_url)
            rating = None
            badge = card.select_one('.movie-rating')
            if badge is not None:
                found = re.search(r'\bcp(\d{1,3})\b', ' '.join(badge.get('class') or []))
                if found and int(found.group(1)) > 0:
                    rating = round(int(found.group(1)) / 10.0, 1)
            desc = card.select_one('.movie-desc')
            date_el = card.select_one('.premiere-data--date')
            providers = []
            for a in card.select('.premiere-data--platform a'):
                slug = self.provider_from_badge(a)
                if slug and slug not in providers:
                    providers.append(slug)
            out.append({
                'url': href, 'title': title if not year_in_title and year else clean,
                'thumb': thumb, 'year': year or year_in_title, 'rating': rating,
                'plot': ' '.join(desc.get_text(' ', strip=True).split()) if desc else '',
                'genres': [g.get_text(strip=True) for g in card.select('.genres-list a')],
                'premiered': parse_date(date_el.get_text(' ', strip=True)) if date_el else '',
                'providers': providers,
            })
        return out

    def parse_search_items(self, rows, base_url):
        """Search result rows (.search-item-movie): title, year, rating, thumb, genres, credits, series flag."""
        out, seen = [], set()
        for row in rows:
            link = row.select_one('h4 a[href]') or row.find('a', href=ITEM_RE)
            if link is None:
                continue
            href = urljoin(base_url, link['href'].split('#')[0])
            if href in seen:
                continue
            seen.add(href)
            t = row.select_one('.movie_title')
            title = ' '.join((t.get_text(' ', strip=True) if t else (link.get('title') or '')).split())
            if not title or is_placeholder_title(title):
                continue
            clean, year = split_year(link.get('title') or '')
            if not year:
                small = row.select_one('small.pull-left')
                found = re.search(r'(?:19|20)\d{2}', small.get_text()) if small else None
                year = int(found.group(0)) if found else None
            rating = None
            rate = row.select_one('.movie_rate')
            if rate is not None:
                found = re.search(r'\bcp(\d{1,3})\b', ' '.join(rate.get('class') or []))
                if found and int(found.group(1)) > 0:
                    rating = round(int(found.group(1)) / 10.0, 1)
            img = row.find('img')
            kind_link = row.select_one('small a[href*="/sorozatok/"]')
            original = ''
            for sm in row.find_all('small'):
                if sm.find('a', href=re.compile('/(sorozatok|filmek)/[a-z-]+/$')) and '(' in sm.get_text():
                    original = sm.get_text(' ', strip=True).split('(', 1)[1].rstrip(') ')
                    break
            credits = []
            for cls, label in (('staff', 'Rendező'), ('actors', 'Szereplők')):
                p = row.select_one('p.' + cls)
                if p is not None:
                    names = [a.get_text(strip=True) for a in p.find_all('a')]
                    if names:
                        credits.append((label, names))
            item = {
                'url': href, 'title': title, 'thumb': self._img_url(img, base_url) if img else '',
                'year': year, 'rating': rating, 'plot': '',
                'genres': [g.get_text(strip=True) for g in row.select('small a[href*="genre="]')],
                'premiered': '', 'providers': [],
                'directors': next((n for l, n in credits if l == 'Rendező'), []),
                'cast': next((n for l, n in credits if l == 'Szereplők'), []),
                'original_title': original,
            }
            if kind_link is not None:
                item['is_series'] = True
            out.append(item)
        return out

    def parse_search_people(self, soup, base_url):
        """The 'Hírességek' block of a search page (empty when it only says 'Nincs találat')."""
        head = next((h for h in soup.find_all('h3') if 'hírességek' in h.get_text().lower()), None)
        if head is None:
            return []
        parts = []
        for sib in head.next_siblings:
            if getattr(sib, 'name', None) in ('h2', 'h3'):
                break
            parts.append(str(sib))
        mini = make_soup(''.join(parts))
        return self.parse_people(mini, base_url)

    def parse_items(self, soup, base_url, exclude_sidebar=False):
        """Collect movie/series/video links with title and thumbnail."""
        rows = soup.select('.search-item-movie')
        if rows:    # search page
            return self.parse_search_items(rows, base_url)
        cards = soup.select('.mfb-movie-listing-item')
        if cards:   # a real listing: ignore sidebar/trending films around it
            return self.parse_cards(cards, base_url)
        videos = soup.select('.item-video')
        if videos:  # trailer / video listing: one card per video
            return self.parse_video_cards(videos, base_url)
        items = {}
        for a in soup.find_all('a', href=True):
            href = urljoin(base_url, a['href'].split('#')[0])
            parsed = urlparse(href)
            if 'mafab.hu' not in parsed.netloc or not ITEM_RE.search(parsed.path):
                continue
            if exclude_sidebar and any(
                    SIDEBAR_RE.search(' '.join(p.get('class') or []) + ' ' + (p.get('id') or ''))
                    or p.name in ('nav', 'header', 'footer')
                    for p in a.parents if getattr(p, 'name', None)):
                continue
            segs = [s for s in parsed.path.split('/') if s]
            if segs and segs[0].lower() in SKIP_SEGMENTS:
                continue
            img = a.find('img')
            title = (a.get('title') or (img.get('alt') if img else '') or
                     a.get_text(' ', strip=True) or '').strip()
            if is_placeholder_title(title):
                title = ''
            entry = items.setdefault(href, {'url': href, 'title': '', 'thumb': '', 'year_hint': None, 'rating': None})
            if not entry['year_hint']:
                holder = a.find_next_sibling('span', class_='year') or (
                    a.parent.find('span', class_='year') if a.parent is not None else None)
                if holder is not None:
                    found = re.search(r'(?:19|20)\d{2}', holder.get_text())
                    entry['year_hint'] = int(found.group(0)) if found else None
            if title and (not entry['title'] or len(title) < len(entry['title'])
                          and len(title) > 2):
                entry['title'] = title
            if not entry['thumb']:
                entry['thumb'] = self._img_url(img, base_url) or self._bg_thumb(a, base_url)
            if entry.get('rating') is None:
                badge = a.find('span', class_=re.compile(r'movie_rate'))
                if badge is not None:
                    found = re.search(r'\bcp(\d{1,3})\b', ' '.join(badge.get('class') or []))
                    if found and int(found.group(1)) > 0:
                        entry['rating'] = round(int(found.group(1)) / 10.0, 1)
        result = []
        for entry in items.values():
            if not entry['title']:
                continue
            entry['title'], entry['year'] = split_year(entry['title'])
            entry['year'] = entry['year'] or entry.pop('year_hint', None)
            entry.pop('year_hint', None)
            result.append(entry)
        return result

    def parse_video_cards(self, cards, base_url):
        """Mafab's video lists (.item-video): the real thumbnail sits in data-src (the CSS background
        is only a placeholder); rel= is the YouTube id (or Mafab's numeric video id)."""
        result, seen = [], set()
        for card in cards:
            link = None
            for a in card.find_all('a', href=True):
                if ITEM_RE.search(urlparse(a['href'].split('#')[0]).path):
                    link = a
                    break
            if link is None:
                continue
            href = urljoin(base_url, link['href'].split('#')[0])
            player = card.find(attrs={'onclick': re.compile('PlayTrailer')}) or card.find(attrs={'rel': True})
            video_id = (player.get('rel') if player is not None else '') or ''
            video_id = video_id[0] if isinstance(video_id, list) else video_id
            thumb = ''
            for el in ([player] if player is not None else []) + card.find_all(True):
                value = el.get('data-src') or ''
                if value and 'noimg' not in value:
                    thumb = urljoin(base_url, value)
                    break
            if not thumb:
                thumb = self._bg_thumb(player if player is not None else link, base_url)
            if 'noimg' in thumb:
                thumb = ''
            trailer = card.find('meta', attrs={'itemprop': 'url'})
            title, year = split_year(link.get_text(' ', strip=True) or link.get('title') or '')
            holder = card.find('span', class_='year')
            if holder is not None and not year:
                found = re.search(r'(?:19|20)\d{2}', holder.get_text())
                year = int(found.group(0)) if found else None
            key = (href, video_id)
            if not title or key in seen:
                continue
            seen.add(key)
            result.append({'url': href, 'title': title, 'thumb': thumb, 'year': year, 'rating': None,
                           'video_id': video_id,
                           'trailer_url': trailer.get('content') if trailer is not None else ''})
        return result

    _BG_RE = re.compile(r'url\(\s*[\'"]?([^\'")\s]+)', re.I)

    @classmethod
    def _bg_thumb(cls, anchor, base_url):
        """Thumbnail given as a CSS background-image / data-src on the card around a link (video lists)."""
        node = anchor
        for _ in range(4):
            if node is None or getattr(node, 'name', None) in (None, 'body', '[document]'):
                break
            for el in [node] + node.find_all(True, limit=40):
                style = el.get('style') or ''
                found = cls._BG_RE.search(style) if 'url(' in style else None
                if found and not found.group(1).startswith('data:') and 'noimg' not in found.group(1):
                    return urljoin(base_url, found.group(1))
                for attr in ('data-src', 'data-image', 'data-miniplayer-image', 'data-thumb'):
                    value = el.get(attr)
                    if value and re.search(r'\.(?:jpe?g|png|webp)', value, re.I):
                        return urljoin(base_url, value)
            node = node.parent
        return ''

    @staticmethod
    def find_next(soup, base_url):
        """URL of the next page: rel=next, the '.pagination' active item's neighbour, or a 'Tovább »' link.
        Script links (javascript:void(0), #) are not pages; for those the numbered-path pager is tried."""
        def usable(anchor):
            href = (anchor.get('href') or '').strip().lower() if anchor is not None else ''
            return bool(href) and not href.startswith(('javascript:', '#', 'mailto:', 'tel:'))

        link = soup.find('a', rel=lambda v: v and 'next' in v, href=usable)
        if link is None:
            pager = soup.select_one('ul.pagination')
            if pager is not None:
                active = pager.select_one('li.active')
                sibling = active.find_next_sibling('li') if active is not None else None
                anchor = sibling.find('a', href=True) if sibling is not None else None
                if usable(anchor):
                    link = anchor
        script_next = False
        if link is None:
            for a in soup.find_all('a', href=True):
                if any({'infos', 'movie-overview', 'dropdown-player'} & set(p.get('class') or [])
                       for p in a.parents if getattr(p, 'name', None)):
                    continue            # "több »" teasers inside hidden info panels are not a pager
                text = a.get_text(' ', strip=True).lower().strip()
                if text in NEXT_TEXTS or text.startswith(('tovább', 'következő', 'next')) or text.endswith(('»', '›')):
                    if usable(a):
                        link = a
                        break
                    script_next = True
        if link is None:
            candidate = soup.select_one('li.next a[href]')
            if usable(candidate):
                link = candidate
            elif candidate is not None:
                script_next = True
        if link is not None:
            return urljoin(base_url, link['href'])
        if script_next:     # JS pager: Mafab's list URLs carry the page number as a path segment
            match = re.match(r'^(https?://[^?#]+/(?:filmek|sorozatok)/[^/?#]+/)(\d+)(/?)(\?[^#]*)?', base_url or '')
            if match:
                return '%s%d%s%s' % (match.group(1), int(match.group(2)) + 1, match.group(3), match.group(4) or '')
        return None

    def _parsed_key(self, kind, url):
        return '%s:%s' % (kind, hashlib.md5(url.encode('utf-8')).hexdigest())

    def _parsed_get(self, key):
        """A már feldolgozott (JSON) eredmény: a lassú HTML-elemzés visszalépéskor kimarad."""
        if self.db is None or self.ttl <= 0:
            return None
        try:
            return self.db.get_json(key, self.ttl)
        except Exception:  # noqa: BLE001
            return None

    def _parsed_set(self, key, value):
        if self.db is None or self.ttl <= 0:
            return
        try:
            self.db.set_json(key, value)
        except Exception:  # noqa: BLE001
            pass

    def list_page(self, url, exclude_sidebar=False, referer=None, force=False):
        key = self._parsed_key('list2' + ('s' if exclude_sidebar else ''), url)
        if not force:
            cached = self._parsed_get(key)
            if isinstance(cached, dict) and isinstance(cached.get('items'), list):
                self._last_soup = None
                return cached['items'], cached.get('next')
        soup = self._last_soup = self.get_soup(url, referer=referer, force=force)
        items, nxt = self.parse_items(soup, url, exclude_sidebar), self.find_next(soup, url)
        if items:
            self._parsed_set(key, {'items': items, 'next': nxt})
        return items, nxt

    def home_items(self):
        return self.list_page(BASE)[0]

    # ------------------------------------------------------------ search --
    def search_url(self, query):
        soup = self.get_soup(BASE)
        for form in soup.find_all('form'):
            field = form.find('input', attrs={'type': lambda v: v in (None, 'text', 'search')})
            if field is None or not field.get('name'):
                continue
            action = urljoin(BASE, form.get('action') or BASE)
            if (form.get('method') or 'get').lower() != 'get':
                continue
            params = {field['name']: query}
            for hidden in form.find_all('input', attrs={'type': 'hidden'}):
                if hidden.get('name'):
                    params.setdefault(hidden['name'], hidden.get('value', ''))
            req = requests.Request('GET', action, params=params).prepare()
            return req.url
        raise ScrapeError('search form not found on the home page')

    def search_urls(self, query):
        """Candidate result URLs, lazily: the site's own /search/ pattern first, the home-page form last."""
        seen = set()
        for url in (BASE + 'search/&search=' + quote_plus(query), BASE + 'search/?search=' + quote_plus(query)):
            seen.add(url)
            yield url
        try:
            url = self.search_url(query)
        except ScrapeError:
            return
        if url not in seen:
            yield url

    def search_people(self, query):
        """Csak a keresőoldal „Hírességek” blokkja (akkor is, ha a névre nincs filmtalálat)."""
        url = BASE + 'search/&search=' + quote_plus(query)
        people = self.parse_search_people(self.get_soup(url), url)
        self.person_cache_add(people)
        return people

    def stills_page(self, url):
        """A film „Képek” füléről (&tab=3) a filmkockák/jelenetképek (w1000) URL-jei, gyorsítótárazva; max. 8."""
        base = str(url or '').split('&tab=')[0]
        film_id = re.search(r'-(\d+)\.html', base)
        if not base or not film_id:
            return []
        key = self._parsed_key('stills1', base)
        cached = self._parsed_get(key)
        if isinstance(cached, list):
            return cached
        try:
            html = self.get_html(base + '&tab=3')
        except ScrapeError:
            return []
        html = html.replace('\\/', '/')
        out = []
        for u in re.findall(r'(?:https?:)?//[^"\'\s)]*/static/thumb/w1000/[^"\'\s)]*\.(?:jpg|jpeg|png|webp)', html):
            if '/%s_' % film_id.group(1) not in u:
                continue
            if u.startswith('//'):
                u = 'https:' + u
            u = re.sub(r'^https?://(?:www\.)?mafab\.hu', 'https://www.mafab.hu', u)
            if u not in out:
                out.append(u)
        out = out[:8]
        if out:
            self._parsed_set(key, out)
        return out

    def cast_page(self, url):
        """A film „Szereplők” füle (&tab=10): {'cast': [{name, photo}], 'crew': [...]}, névre egyedi, oldalsorrendben.
        Az arcképek a lapon vannak (data-src); gyorsítótárazva."""
        base = str(url or '').split('&tab=')[0]
        if not base:
            return {'cast': [], 'crew': []}
        key = self._parsed_key('cast1', base)
        cached = self._parsed_get(key)
        if isinstance(cached, dict) and 'cast' in cached:
            return cached
        try:
            html = self.get_html(base + '&tab=10')
        except ScrapeError:
            return {'cast': [], 'crew': []}
        html = html.replace('\\/', '/')
        crew_at = None
        match = re.search(r'<h\d[^>]*>\s*St[aá]b\b', html)
        if match:
            crew_at = match.start()
        cast, crew, seen = [], [], set()
        rx = re.compile(r'<a[^>]+title="([^"]+)"[^>]*href="/people/[^"]+"[^>]*>((?:(?!</a>).)*)</a>', re.S)
        for m in rx.finditer(html):
            name = unescape(m.group(1)).strip()
            ph = re.search(r'data-src="([^"]*)"', m.group(2))
            photo = ph.group(1).strip() if ph else ''
            if not name or name in seen:
                continue
            seen.add(name)
            if photo and ('icon_actors' in photo or not photo.startswith('http')):
                photo = ''
            (crew if crew_at is not None and m.start() > crew_at else cast).append({'name': name, 'photo': photo})
        result = {'cast': cast, 'crew': crew}
        if cast or crew:
            self._parsed_set(key, result)
        return result

    def person_photo(self, name):
        """A névhez tartozó Mafab-arckép URL-je (a keresőoldal „Hírességek” blokkjából), vagy ''. Gyorsítótárazva."""
        import unicodedata

        def norm(text):
            text = unicodedata.normalize('NFKD', str(text or '').casefold())
            return re.sub(r'[^a-z0-9]+', '', ''.join(c for c in text if not unicodedata.combining(c)))
        key = self._parsed_key('pphoto', norm(name))
        cached = self._parsed_get(key)
        if isinstance(cached, dict) and 'u' in cached:
            return cached['u']
        photo = ''
        try:
            for person in self.search_people(name):
                if norm(person.get('name')) == norm(name):
                    thumb = person.get('thumb') or ''
                    if thumb and 'icon_actors' not in thumb:
                        photo = thumb
                    break
        except Exception:  # noqa: BLE001
            return ''
        self._parsed_set(key, {'u': photo})
        return photo

    def search(self, query):
        """First candidate URL that really yields films (sidebar films do not count)."""
        last = None
        for url in self.search_urls(query):
            try:
                items, nxt = self.list_page(url, exclude_sidebar=True)
            except ScrapeError as exc:
                last = exc
                continue
            if items:
                pkey = self._parsed_key('people2', url)
                people = self._parsed_get(pkey)
                if not isinstance(people, list):
                    people = self.parse_search_people(self._last_soup or self.get_soup(url), url)
                    self._parsed_set(pkey, people)
                self.last_search_people = people
                return items, nxt
        if last is not None:
            raise last
        return [], None

    # ------------------------------------------------------------ detail --
    @staticmethod
    def _meta(soup, *names):
        for name in names:
            tag = (soup.find('meta', attrs={'property': name}) or
                   soup.find('meta', attrs={'name': name}))
            if tag and tag.get('content'):
                return tag['content'].strip()
        return ''

    @staticmethod
    def youtube_ids(html):
        ids = []
        for rx in (YT_RE, YT_KEY_RE):
            for vid in rx.findall(html):
                if vid not in ids:
                    ids.append(vid)
        return ids

    def parse_detail(self, url):
        key = self._parsed_key('detail6', url)
        cached = self._parsed_get(key)
        if isinstance(cached, dict) and 'title' in cached:
            return cached
        html = self.get_html(url)
        end_head = html.find('</head>')
        soup = make_soup(html[:end_head + 7] if end_head > 0 else html)      # csak a fej kell: cím, leírás, plakát
        title = self._meta(soup, 'og:title') or (soup.title.get_text(strip=True) if soup.title else '')
        result = {
            'title': title,
            'plot': self._meta(soup, 'og:description', 'description'),
            'poster': self._meta(soup, 'og:image'),
            'youtube': self.youtube_ids(html),
            # a Mafab saját (nem YouTube) előzetes-oldalai: /trailer/<id>, a "Videók" fül tartalma
        }
        # A „Videók” fül külön oldal (…html&tab=4): régebbi filmeknél csak ott szerepelnek a videók (előzetes, klip, spot).
        tab_html = ''
        if '.html' in url and 'tab=' not in url:
            try:
                tab_html = self.get_html(url + '&tab=4')
            except Exception:  # noqa: BLE001 - a főoldal videói így is megvannak
                tab_html = ''
        tab_names = self.trailer_names(tab_html)
        # a „Videók” fül a film saját videóit sorolja; ha nincs ott lista, a főoldal videói maradnak
        ids = (list(tab_names) or list(dict.fromkeys(re.findall(r'/trailer/(\d+)', html))))[:8]
        names = self.trailer_names(html)
        names.update(tab_names)
        dur = re.search(r'itemprop="duration"\s+content="(PT[^"]+)"', tab_html or html)       # a hossz a Videók fül oldalán is szerepel
        result['duration'] = self._iso_duration(dur.group(1)) if dur else None
        result['trailers'] = ['%s/trailer/%s' % (BASE.rstrip('/'), t) for t in ids]
        result['trailer_names'] = names    # videónként a Mafab saját neve (pl. "… Előzetes", "… Filmklip")
        self._parsed_set(key, result)
        return result

    @staticmethod
    def trailer_names(html):
        """{trailer-azonosító: videónév} a film adatlapjának VideoObject-jeiből."""
        names = {}
        for found in re.finditer(r'<a\s+href="/trailer/(\d+)"[^>]*class="video_title"[^>]*>\s*(.*?)\s*</a>', html or '', re.S):
            text = re.sub(r'<[^>]+>|\s+', ' ', unescape_html(found.group(2))).strip()
            if text:
                names.setdefault(found.group(1), text)
        for found in re.finditer(r'itemid="https?://[^"/]*mafab\.hu/trailer/(\d+)"(.{0,400}?)itemprop="name"\s+content="([^"]+)"',
                                 html or '', re.S):
            names.setdefault(found.group(1), re.sub(r'\s+', ' ', unescape_html(found.group(3))).strip())
        return names

    def resolve(self, url):
        """Return [(label, playable_url)] for a page. YouTube ids use the YouTube add-on."""
        html = self.get_html(url)
        soup = make_soup(html)
        base = self._meta(soup, 'og:title') or 'Video'
        out = []
        for vid in self.youtube_ids(html):
            out.append(('%s [YouTube %s]' % (base, vid),
                        'plugin://plugin.video.youtube/play/?video_id=%s' % vid))
        direct = []
        og_video = self._meta(soup, 'og:video', 'og:video:url', 'og:video:secure_url')
        if og_video:
            direct.append(og_video)
        for src in soup.select('video source[src], video[src]'):
            direct.append(src.get('src'))
        direct.extend(DIRECT_RE.findall(html.replace('\\/', '/')))
        seen = set()
        for link in direct:
            link = urljoin(url, link)
            if link in seen or '.m3u8' not in link and '.mp4' not in link:
                continue
            if 'zone-video' in link or '/ads/' in link:      # reklámfilm a lejátszóoldalon, nem az előzetes
                continue
            seen.add(link)
            out.append((os.path.basename(urlparse(link).path) or link,
                        '%s|Referer=%s&User-Agent=%s' % (link, BASE, HEADERS['User-Agent'])))
        return out


    # ---------------------------------------------------------------- TV --
    @staticmethod
    def _field(soup, field_id, default=''):
        el = soup.find(id=field_id)
        if el is None:
            return default
        if el.name == 'select':
            opt = el.find('option', selected=True) or el.find('option')
            return opt.get('value', default) if opt else default
        if (el.get('type') or '').lower() == 'checkbox':
            return 1 if el.has_attr('checked') else 0
        return el.get('value', default)

    def tv_form(self):
        """Read the TV filter form defaults from the page, as the site's tv.js does."""
        today = datetime.date.today().strftime('%Y-%m-%d')
        cache_key = self._parsed_key('tvform2', today)      # naponta új (a mai nap az alapértelmezés)
        cached = self._parsed_get(cache_key)
        if isinstance(cached, dict) and isinstance(cached.get('form'), dict):
            return cached['form'], [tuple(day) for day in cached.get('days') or []]
        soup = self.get_soup(TV_PAGE)
        form = {
            'date': self._field(soup, 'tv_date', today) or today,
            'type_movies': self._field(soup, 'type_movies', 1),
            'type_series': self._field(soup, 'type_series', 1),
            'type_other': self._field(soup, 'type_other', 0),
            'rating_range': self._field(soup, 'rating_range', '0,100') or '0,100',
            'years_range': self._field(soup, 'years_range', '') or '',
            'fulltext': '',
            'order': self._field(soup, 'tv_order', '') or '',
            'set_favorites': self._field(soup, 'set_favorites', ''),
            'page_type': self._field(soup, 'tv_page_type', ''),
            'page_subtype': self._field(soup, 'tv_page_type', ''),
        }
        days = []
        select = soup.find('select', id='tv_date')
        if select is not None:
            for opt in select.find_all('option'):
                if opt.get('value'):
                    days.append((opt.get_text(' ', strip=True) or opt['value'], opt['value']))
        if days:
            self._parsed_set(cache_key, {'form': form, 'days': days})
        return form, days

    def tv_days(self):
        form, days = self.tv_form()
        return days or [(form['date'], form['date'])]

    @staticmethod
    def parse_tv_html(html, base_url=BASE):
        """Extract (date, time, channel, title, year, url, thumb) rows from the AJAX fragment."""
        soup = make_soup(html or '')
        rows, seen, current_date = [], set(), ''

        def is_movie(tag):
            return (tag.name == 'a' and tag.get('href') and
                    ITEM_RE.search(urlparse(tag['href'].split('#')[0]).path) is not None)

        for el in soup.find_all(True):
            classes = el.get('class') or []
            if 'tv-listing-title' in classes:
                current_date = (el.get('data-title') or el.get_text(' ', strip=True)).strip()
                continue
            if not is_movie(el):
                continue
            href = urljoin(base_url, el['href'].split('#')[0])
            node = el
            for _ in range(6):
                parent = node.parent
                if parent is None or parent.name in ('body', '[document]'):
                    break
                if any(is_movie(x) and urljoin(base_url, x['href'].split('#')[0]) != href
                       for x in parent.find_all('a', href=True)):
                    break
                node = parent
            text = node.get_text(' ', strip=True)
            match = TIME_RE.search(text)
            when = '%s:%s' % (match.group(1).zfill(2), match.group(2)) if match else ''
            channel = ''
            # the channel element often repeats the start time ("21:00 STORY4"): keep the name only
            for chan_el in node.find_all(attrs={'class': re.compile('channel|csatorna', re.I)}):
                img = chan_el if chan_el.name == 'img' else chan_el.find('img')
                raw = ((img.get('alt') or img.get('title') or '') if img is not None else '') \
                    or chan_el.get_text(' ', strip=True)
                channel = clean_channel(raw)
                if channel:
                    break
            if not channel:
                for img in node.find_all('img'):
                    if re.search(r'channel|csatorn|logo', ' '.join([img.get('src') or '', img.get('class') and ' '.join(img['class']) or '']), re.I):
                        channel = clean_channel(img.get('alt') or img.get('title') or '')
                        if channel:
                            break
            img = el.find('img')
            title = (el.get('title') or (img.get('alt') if img else '') or
                     el.get_text(' ', strip=True) or '').strip()
            if not title:
                continue
            key = (href, when, current_date)
            if key in seen:
                continue
            seen.add(key)
            clean, year = split_year(title)
            rows.append({'date': current_date, 'time': when, 'channel': channel.strip(),
                         'title': clean, 'year': year, 'url': href,
                         'thumb': Scraper._img_url(img, base_url) if img else ''})
        return rows

    def _tv_post(self, date=None, page=1, urls_only=False, **overrides):
        """POST the same request tv.js sends. Returns (rows, total_pages)."""
        form, _ = self.tv_form()
        data = dict(form)
        if date:
            data['date'] = date
        data['page'] = int(page)
        data.update(overrides)
        headers = {'X-Requested-With': 'XMLHttpRequest', 'Referer': TV_PAGE,
                   'Origin': BASE.rstrip('/'), 'Accept': 'application/json, text/javascript, */*; q=0.01'}
        self.log('POST %s %s' % (TV_AJAX, data))
        try:
            resp = self.session.post(TV_AJAX, data=data, headers=headers, timeout=20)
            resp.raise_for_status()
        except requests.RequestException as exc:
            raise ScrapeError(str(exc))
        body = decode_body(resp)
        if self.debug and self.cache_dir and not overrides:
            try:
                with open(os.path.join(self.cache_dir, 'last_tv.json'), 'w', encoding='utf-8') as fh:
                    fh.write(body)
            except OSError:
                pass
        try:
            payload = json.loads(body)
        except ValueError:
            raise ScrapeError('TV response is not JSON')
        try:
            pages = int(payload.get('pages') or 1)
        except (TypeError, ValueError):
            pages = 1
        if urls_only:       # a sorozatszűrőhöz csak a filmoldal-címek kellenek: nem kell teljes HTML-elemzés
            found = set()
            for href in re.findall(r'href=["\']([^"\'#]+)', payload.get('html', '') or ''):
                if ITEM_RE.search(urlparse(href).path):
                    found.add(urljoin(TV_PAGE, href))
            return found, pages
        rows = self.parse_tv_html(payload.get('html', ''), TV_PAGE)
        return rows, pages

    def tv_series_urls(self, date=None, max_pages=10):
        """URLs of everything the site itself files under 'sorozatok' that day (filter: series only).
        Cached for an hour per day. Raises ScrapeError if the site cannot be asked."""
        key = 'tvseries:' + re.sub(r'\W', '', str(date or 'today'))
        if self.db is not None:
            cached = self.db.get_json(key, 3600)
            if isinstance(cached, list):
                return set(cached)
        urls, pages = self._tv_post(date, 1, urls_only=True, type_movies=0, type_series=1, type_other=0)
        rest = list(range(2, min(pages, max_pages) + 1))
        if rest:        # a többi oldal hálózatra várakozás: egyszerre kérjük, nem sorban
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=4) as pool:
                for part, _total in pool.map(
                        lambda number: self._tv_post(date, number, urls_only=True, type_movies=0, type_series=1,
                                                     type_other=0), rest):
                    urls.update(part)
        if self.db is not None:
            self.db.set_json(key, sorted(urls))
        return urls

    def tv_program(self, date=None, page=1, **overrides):
        """One page of the schedule. Each row gets 'is_series' True/False when the site's own
        series filter could be asked, else None. Returns (rows, total_pages).
        overrides: a Mafab TV-űrlap mezői (type_movies/type_series/type_other, rating_range, years_range, fulltext)."""
        ckey = self._parsed_key('tvprog2', repr((date, int(page), sorted(overrides.items()))))
        if self.db is not None and self.ttl > 0:
            try:
                cached = self.db.get_json(ckey, min(self.ttl, 900))
            except Exception:  # noqa: BLE001
                cached = None
            if isinstance(cached, dict) and isinstance(cached.get('rows'), list):
                return cached['rows'], cached.get('pages', 1)
        rows, pages = self._tv_post(date, page, **overrides)
        result = self._tv_program_flags(rows, pages, date, overrides)
        if self.db is not None and self.ttl > 0 and result[0]:
            try:
                self.db.set_json(ckey, {'rows': result[0], 'pages': result[1]})
            except Exception:  # noqa: BLE001
                pass
        return result

    def _tv_program_flags(self, rows, pages, date, overrides):
        movies_only = str(overrides.get('type_series', '1')) == '0' and str(overrides.get('type_movies', '1')) != '0'
        series_only = str(overrides.get('type_movies', '1')) == '0' and str(overrides.get('type_series', '1')) != '0'
        if movies_only or series_only:
            for row in rows:
                row['is_series'] = series_only
            return rows, pages
        try:
            series = self.tv_series_urls(date)
        except ScrapeError as exc:
            self.log('series filter unavailable: %s' % exc)
            series = None
        for row in rows:
            row['is_series'] = None if series is None else row['url'] in series
        return rows, pages

    # ---------------------------------------------------------- metadata --
    @staticmethod
    def _ld_nodes(data):
        if isinstance(data, list):
            for entry in data:
                for node in Scraper._ld_nodes(entry):
                    yield node
        elif isinstance(data, dict):
            yield data
            for node in Scraper._ld_nodes(data.get('@graph')):
                yield node

    @staticmethod
    def _names(value):
        if value is None:
            return []
        if isinstance(value, (str, int, float)):
            return [str(value).strip()] if str(value).strip() else []
        if isinstance(value, dict):
            return Scraper._names(value.get('name'))
        out = []
        for entry in value:
            out.extend(Scraper._names(entry))
        return out

    @staticmethod
    def _image_urls(value, base_url):
        if not value:
            return []
        if isinstance(value, str):
            return [urljoin(base_url, value)]
        if isinstance(value, dict):
            return Scraper._image_urls(value.get('url') or value.get('contentUrl'), base_url)
        out = []
        for entry in value:
            out.extend(Scraper._image_urls(entry, base_url))
        return out

    @staticmethod
    def _iso_duration(value):
        match = re.match(r'^P(?:T)?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$', str(value or '').replace('PT', 'P'))
        if not match or not any(match.groups()):
            return None
        h, m, sec = (int(x or 0) for x in match.groups())
        return h * 3600 + m * 60 + sec

    def parse_meta(self, html, url=BASE):
        """Collect plot, art, genres, people, rating... from a movie/series detail page."""
        soup = make_soup(html, cut=True)
        meta = {'plot': '', 'poster': '', 'fanart': '', 'genres': [], 'directors': [],
                'cast': [], 'rating': None, 'votes': None, 'duration': None,
                'year': None, 'originaltitle': '', 'imdbnumber': '', 'mpaa': '',
                'writers': [], 'countries': [], 'studios': [], 'premiered': ''}
        images = []
        try:        # a Mafab a hosszt mikroadatban adja: <meta itemprop="duration" content="PT96M">
            dur_tag = soup.find(attrs={'itemprop': 'duration'})
            if dur_tag is not None:
                meta['duration'] = self._iso_duration(dur_tag.get('content') or dur_tag.get_text(strip=True))
        except Exception:  # noqa: BLE001
            pass
        for tag in soup.find_all('script', type='application/ld+json'):
            try:
                data = json.loads(tag.string or tag.get_text() or '')
            except ValueError:
                continue
            for node in self._ld_nodes(data):
                kinds = node.get('@type')
                kinds = [kinds] if isinstance(kinds, str) else (kinds or [])
                if not any(k in ('Movie', 'TVSeries', 'TVSeason', 'TVEpisode') for k in kinds):
                    continue
                meta['plot'] = meta['plot'] or str(node.get('description') or '').strip()
                meta['originaltitle'] = meta['originaltitle'] or (self._names(node.get('alternateName')) or [''])[0]
                meta['genres'] = meta['genres'] or self._names(node.get('genre'))
                meta['directors'] = meta['directors'] or self._names(node.get('director'))
                meta['cast'] = meta['cast'] or self._names(node.get('actor'))
                meta['mpaa'] = meta['mpaa'] or (self._names(node.get('contentRating')) or [''])[0]
                images.extend(self._image_urls(node.get('image'), url))
                if meta['duration'] is None:
                    meta['duration'] = self._iso_duration(node.get('duration'))
                meta['premiered'] = meta['premiered'] or parse_date(str(node.get('datePublished') or ''))
                year = re.search(r'(19|20)\d{2}', str(node.get('datePublished') or node.get('dateCreated') or ''))
                if year and not meta['year']:
                    meta['year'] = int(year.group(0))
                rating = node.get('aggregateRating')
                if isinstance(rating, dict) and meta['rating'] is None:
                    try:
                        best = float(rating.get('bestRating') or 10)
                        meta['rating'] = round(float(rating.get('ratingValue')) / best * 10, 1)
                        meta['votes'] = int(rating.get('ratingCount') or rating.get('reviewCount') or 0) or None
                    except (TypeError, ValueError):
                        pass
        og_image = self._meta(soup, 'og:image')
        own = self._own_poster(soup, url)
        if own:
            images.insert(0, own)       # a film saját plakátja előbb, mint az általános og:image
        if og_image and '/img/images/' not in og_image:     # néhány filmnél az og:image csak a Mafab általános képe
            images.append(urljoin(url, og_image))
        for cand in images:
            if cand not in (meta['poster'], meta['fanart']):
                if not meta['poster']:
                    meta['poster'] = cand
                elif not meta['fanart']:
                    meta['fanart'] = cand
        meta['fanart'] = meta['fanart'] or meta['poster']
        if not meta['plot']:
            el = soup.find(attrs={'itemprop': 'description'})
            meta['plot'] = (el.get('content') or el.get_text(' ', strip=True)) if el else ''
        meta['plot'] = ' '.join((meta['plot'] or self._meta(soup, 'og:description', 'description')).split())
        for anchor in soup.find_all('a', href=True):
            href = str(anchor.get('href') or '')
            parsed = urlparse(href)
            host = (parsed.hostname or '').lower()
            if host == 'imdb.com' or host.endswith('.imdb.com'):
                imdb = re.search(r'/title/(tt\d{7,10})(?:/|\?|$)', parsed.path, re.I)
                if imdb:
                    meta['imdbnumber'] = imdb.group(1).lower()
                    break
        if not meta['genres']:
            meta['genres'] = [g.get_text(strip=True) for g in soup.find_all(attrs={'itemprop': 'genre'})]
        if not meta['year']:
            meta['year'] = self._year_from(soup)
        self._apply_pairs(meta, self._pairs(soup))
        if not meta['originaltitle']:       # Mafab: <h2 class="mp-original-title"> / itemprop=alternateName
            el = soup.find(class_='mp-original-title')
            found = el.get_text(' ', strip=True) if el else ''
            if not found:
                for tag in soup.find_all(attrs={'itemprop': 'alternateName'}):
                    value = (tag.get('content') or tag.get_text(' ', strip=True) or '').strip()
                    if value:
                        found = value
                        break
            meta['originaltitle'] = found
        meta['providers'] = self._providers_from(soup)
        meta['is_series'] = self._series_signal(soup)
        return meta

    @staticmethod
    def _series_signal(soup):
        """True/False when the detail page states the type itself, None when it does not."""
        og_type = (Scraper._meta(soup, 'og:type') or '').lower()
        if 'tv_show' in og_type or 'tv_episode' in og_type:
            return True
        if og_type == 'video.movie':
            return False
        for tag in soup.find_all('script', type='application/ld+json'):
            try:
                data = json.loads(tag.string or tag.get_text() or '')
            except ValueError:
                continue
            for node in Scraper._ld_nodes(data):
                kinds = node.get('@type')
                kinds = [kinds] if isinstance(kinds, str) else (kinds or [])
                if any(k in ('TVSeries', 'TVSeason', 'TVEpisode') for k in kinds):
                    return True
        # a Mafab-adatlapon gyakran nincs og:type / ld+json: az oldalcím és a tartalom árulkodik
        title = soup.title.get_text(' ', strip=True).lower() if soup.title else ''
        if re.search(r'\(sorozat\b', title):
            return True
        if re.search(r'\((film|animációs film|rövidfilm)\b', title):
            return False
        for h in soup.find_all(['h2', 'h3']):
            if h.get_text(' ', strip=True).lower().startswith('sorozat áttekintés'):
                return True
        # egy sorozat évadlapja („A mi kis falunk - 10. évad (2026)”) is sorozat, akkor is, ha a kártya címe nem mondja
        headings = [soup.title.get_text(' ', strip=True)] if soup.title else []
        headings += [h.get_text(' ', strip=True) for h in soup.find_all('h1')]
        if any(re.search(r'[-–]\s*\d+\.\s*évad\b|\b\d+\.\s*évad\s*\(', text, re.I) for text in headings):
            return True
        if soup.find(string=re.compile(r'Legjobbra értékelt epizódok|Az évad a MAFAB\.hu közösségétől', re.I)):
            return True
        return None

    @staticmethod
    def _providers_from(soup):
        """Providers a film page links to itself, ignoring site navigation.
        If nearly every provider shows up it is the site menu, not this film."""
        found = []
        for a in soup.find_all('a', href=True):
            path = urlparse(a['href']).path.rstrip('/')
            slug = path.rsplit('/', 1)[-1].lower()
            if slug not in PROVIDER_BY_SLUG or '/vod/' not in path + '/':
                continue
            if any(NAV_CLASS_RE.search(' '.join(p.get('class') or []) + ' ' + (p.get('id') or ''))
                   or p.name in ('nav', 'header', 'footer') or p.has_attr('data-submenu')
                   for p in a.parents if getattr(p, 'name', None)):
                continue
            if slug not in found:
                found.append(slug)
        return found if len(found) < 5 else []

    # ----------------------------------------------------- series index --
    def series_index(self):
        data = self.db.get_json('series_index') if self.db is not None else None
        return set(data) if isinstance(data, list) else set()

    def series_index_add(self, urls):
        if self.db is None:
            return
        known = self.series_index()
        if set(urls) <= known:
            return
        merged = sorted(known | set(urls))
        self.db.set_json('series_index', merged[-6000:])        # bounded: small devices

    # --------------------------------------------------- provider index --
    def provider_index(self):
        data = self.db.get_json('provider_index') if self.db is not None else None
        return data if isinstance(data, dict) else {}

    def provider_index_add(self, slug, urls):
        """Remember which film pages were listed under a provider (grows as you browse)."""
        if self.db is None or slug not in PROVIDER_BY_SLUG:
            return
        data = self.provider_index()
        for url in urls:
            slugs = data.setdefault(url, [])
            if slug not in slugs:
                slugs.append(slug)
        if len(data) > 5000:
            data = dict(list(data.items())[-4000:])
        self.db.set_json('provider_index', data)

    @staticmethod
    def _pairs(soup):
        """Label/value facts from definition lists, tables and 'Label: value' lines."""
        found = []
        for dt in soup.find_all('dt'):
            dd = dt.find_next_sibling('dd')
            if dd is not None:
                found.append((dt.get_text(' ', strip=True), dd.get_text(', ', strip=True)))
        for row in soup.find_all('tr'):
            cells = row.find_all(['th', 'td'])
            if len(cells) == 2:
                found.append((cells[0].get_text(' ', strip=True), cells[1].get_text(', ', strip=True)))
        for el in soup.find_all(['strong', 'b', 'span', 'label']):
            label = el.get_text(' ', strip=True)
            if not label.endswith(':') or len(label) > 40:
                continue
            tail = []
            for sib in el.next_siblings:
                if getattr(sib, 'name', None) in ('br', 'strong', 'b', 'label'):
                    break
                tail.append(sib.get_text(', ', strip=True) if hasattr(sib, 'get_text') else str(sib).strip())
            value = ', '.join(x for x in tail if x)
            if value:
                found.append((label, value))
        return found

    @staticmethod
    def _apply_pairs(meta, pairs):
        for label, value in pairs:
            key = PAIR_LABELS.get(label.strip().rstrip(':').strip().lower())
            value = ' '.join((value or '').split())
            if not key or not value or len(value) > 400:
                continue
            if key in LIST_FIELDS:
                values = [v.strip() for v in re.split(r'\s*[,;|]\s*', value) if v.strip()]
                meta.setdefault(key, [])
                if not meta[key]:
                    meta[key] = values
            elif key == 'runtime':
                num = re.search(r'\d+', value)
                if num and meta.get('duration') is None and 10 <= int(num.group(0)) <= 600:
                    meta['duration'] = int(num.group(0)) * 60
            elif key == 'premiered':
                full = parse_date(value)
                if full and not meta.get('premiered'):
                    meta['premiered'] = full
                year = re.search(r'(?:19|20)\d{2}', value)
                if year and not meta.get('year'):
                    meta['year'] = int(year.group(0))
            elif key == 'year':
                year = re.search(r'(?:19|20)\d{2}', value)
                if year and not meta.get('year'):
                    meta['year'] = int(year.group(0))
            elif not meta.get(key):
                meta[key] = value

    @staticmethod
    def _year_from(soup):
        year_rx = re.compile(r'(?<!\d)((?:19\d{2}|20[0-2]\d|2030))(?!\d)')
        for name in ('datePublished', 'dateCreated', 'releaseDate', 'copyrightYear'):
            el = soup.find(attrs={'itemprop': name})
            if el is not None:
                found = year_rx.search(el.get('content') or el.get_text(' ', strip=True))
                if found:
                    return int(found.group(1))
        tag = soup.find('meta', attrs={'property': 'video:release_date'})
        if tag and year_rx.search(tag.get('content', '')):
            return int(year_rx.search(tag['content']).group(1))
        for el in soup.find_all(class_=re.compile(r'(^|\s)year(\s|$)')):
            found = year_rx.search(el.get_text(' ', strip=True))
            if found:
                return int(found.group(1))
        titles = [Scraper._meta(soup, 'og:title'), soup.title.get_text(' ', strip=True) if soup.title else '']
        titles += [h.get_text(' ', strip=True) for h in soup.find_all('h1')]
        for text in titles:
            found = re.search(r'\(((?:19\d{2}|20[0-2]\d|2030))\)', text or '')
            if found:
                return int(found.group(1))
        return None

    @staticmethod
    def _own_poster(soup, url):
        """A film saját plakátja az adatlapról: /static/(thumb/wNNN/)profiles/.../<filmazonosító>_NN.jpg, eredeti méretben."""
        found = ITEM_RE.search(urlparse(url).path)
        if not found:
            return ''
        pattern = re.compile(r'/profiles/[^"\s]*/%s_\d+\.(?:jpe?g|png|webp)$' % re.escape(found.group(1)), re.I)
        for img in soup.find_all('img'):
            for attr in ('src', 'data-src'):
                src = str(img.get(attr) or '')
                if src and pattern.search(urlparse(src).path):
                    return urljoin(url, re.sub(r'/static/thumb/w\d+/', '/static/', src))
        return ''

    @staticmethod
    def _meta_has_useful_data(meta):
        if not isinstance(meta, dict):
            return False
        placeholder_names = {'icon_kino_default_big.jpg', 'icon_kino_default.jpg'}
        specific_art = any(
            image and os.path.basename(urlparse(str(image)).path).lower() not in placeholder_names
            for image in (meta.get('poster'), meta.get('fanart')))
        useful_fields = ('plot', 'genres', 'directors', 'writers', 'cast', 'countries',
                         'studios', 'year', 'originaltitle', 'duration', 'premiered',
                         'rating', 'providers', 'imdbnumber')
        return any(meta.get(key) for key in useful_fields) or bool(specific_art)

    def get_meta(self, url):
        """Parsed metadata with a long-lived JSON cache; {} on failure."""
        key = 'meta12:' + hashlib.md5(url.encode('utf-8')).hexdigest()
        if self.db is not None:
            cached = self.db.get_json(key, 7 * 86400)
            if isinstance(cached, dict):
                if 'imdbnumber' in cached and self._meta_has_useful_data(cached):
                    return cached
                self.log('discarding empty/placeholder metadata cache for %s' %
                         (urlparse(url).netloc + urlparse(url).path))
                self.db.delete(key)
        try:
            meta = self.parse_meta(self.get_html(url), url)
        except ScrapeError as exc:
            self.log('meta failed for %s: %s' % (url, exc))
            return {}
        if self.db is not None and self._meta_has_useful_data(meta):
            self.db.set_json(key, meta)
        elif self.db is not None:
            self.log('empty/placeholder metadata not cached for %s' %
                     (urlparse(url).netloc + urlparse(url).path))
        return meta


    # ------------------------------------------------------------ people --
    def people_url(self, page=1, genre=''):
        return '%s%d/?yrf=&yrt=&genre=%s&cat=undefined' % (PEOPLE_BASE, max(1, int(page)), genre or '')

    def parse_people(self, soup, base_url):
        """Person cards: name, photo, birth info, bio snippet and the films listed on the card."""
        cards = soup.select('#listoftiles .item[itemprop=itemListElement]')
        if not cards:
            cards = [c for c in soup.select('.item') if c.find('a', href=PERSON_RE)]
        out, seen = [], set()
        for card in cards:
            link = card.find('a', href=PERSON_RE)
            if link is None:
                continue
            href = urljoin(base_url, link['href'].split('#')[0])
            if href in seen:
                continue
            seen.add(href)
            heading = card.find('h4') or card.find('h2')     # a keresőoldal „Hírességek” blokkja h2-t használ
            img = card.find('img')
            name = ' '.join(((heading.get_text(' ', strip=True) if heading else '') or link.get('title')
                             or (img.get('alt') if img is not None else '') or '').split())
            if not name:
                continue
            thumb = ''
            if img is not None:
                src = img.get('data-src') or img.get('data-original') or img.get('src') or ''
                thumb = urljoin(base_url, src) if src else ''
            year_el = card.select_one('p .year') or card.select_one('.year')
            smalls = [' '.join(sm.get_text(' ', strip=True).split()) for sm in card.find_all('small')]
            info = ' '.join(year_el.get_text(' ', strip=True).split()) if year_el else ' '.join(x for x in smalls if x)
            birth = BIRTH_RE.search(info)
            place = info.split('/', 1)[1].strip() if '/' in info else (smalls[1] if len(smalls) > 1 else '')
            desc = card.select_one('p.desc')
            bio = ''
            if desc is not None:
                for more in desc.find_all('a'):
                    more.decompose()
                bio = ' '.join(desc.get_text(' ', strip=True).split())
            films, fseen = [], set()
            for a in card.select('p.actors a[href]'):
                furl = urljoin(base_url, a['href'].split('#')[0])
                if ITEM_RE.search(urlparse(furl).path) and furl not in fseen:
                    fseen.add(furl)
                    films.append({'url': furl, 'title': ' '.join(a.get_text(' ', strip=True).split())})
            out.append({
                'url': href, 'name': name, 'thumb': thumb, 'info': info, 'place': place, 'bio': bio,
                'birth': '%s-%02d-%02d' % (birth.group(1), int(birth.group(2)), int(birth.group(3))) if birth else '',
                'films': films,
            })
        return out

    def people_page(self, page=1, genre='', url=None):
        """One page of the people list. Returns (people, has_next)."""
        url = url or self.people_url(page, genre)
        pkey = self._parsed_key('people3', url)
        people = self._parsed_get(pkey)
        if not isinstance(people, list) or not people:
            people = self.parse_people(self.get_soup(url), url)
            if people:
                self._parsed_set(pkey, people)
        self.person_cache_add(people)
        return people, bool(people) and not url.startswith(BIRTHDAYS_PAGE)

    def person_cache(self):
        data = self.db.get_json('persons') if self.db is not None else None
        return data if isinstance(data, dict) else {}

    def person_cache_add(self, people):
        if self.db is None or not people:
            return
        data = self.person_cache()
        for p in people:
            data[p['url']] = p
        if len(data) > 1500:                      # keep the store small
            data = dict(list(data.items())[-1000:])
        self.db.set_json('persons', data)

    def parse_person_page(self, html, url):
        """Best effort on a person's own page: bio, photo and the films linked in its main column."""
        soup = make_soup(html)
        films, seen = [], set()
        for a in soup.find_all('a', href=True):
            href = urljoin(url, a['href'].split('#')[0])
            path = urlparse(href).path
            if not path.startswith('/movies/') or not ITEM_RE.search(path) or href in seen:
                continue
            if any(SIDEBAR_RE.search(' '.join(p.get('class') or []) + ' ' + (p.get('id') or ''))
                   or p.name in ('nav', 'header', 'footer') for p in a.parents if getattr(p, 'name', None)):
                continue
            title = (a.get('title') or a.get_text(' ', strip=True) or '').strip()
            if not title:
                continue
            seen.add(href)
            clean, year = split_year(' '.join(title.split()))
            films.append({'url': href, 'title': clean, 'year': year})
        return {'name': self._meta(soup, 'og:title') or '', 'photo': self._meta(soup, 'og:image'),
                'bio': self._meta(soup, 'og:description', 'description'), 'films': films}

    def person_films(self, url):
        """Films for a person: the ones on the list card first, then whatever the person page adds."""
        cached = self.person_cache().get(url) or {}
        films = [dict(f) for f in cached.get('films') or []]
        seen = {f['url'] for f in films}
        try:
            pkey = self._parsed_key('person3', url)
            page = self._parsed_get(pkey)
            if not isinstance(page, dict) or 'films' not in page:
                page = self.parse_person_page(self.get_html(url), url)
                self._parsed_set(pkey, page)
        except ScrapeError:
            page = {'films': []}
        for f in page['films']:
            if f['url'] not in seen:
                seen.add(f['url'])
                films.append(f)
        return films, cached
