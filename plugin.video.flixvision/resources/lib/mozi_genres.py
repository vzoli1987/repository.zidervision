# -*- coding: utf-8 -*-
"""Közös műfajlista: a Mozipremierek.hu mozis (/filmek/) és streaming (/streaming/) évoldalai
egy listává összevonva, premierdátummal és szolgáltatóval.

Egy évoldal az egész évet tartalmazza hónap-szakaszokra bontva; a kártyán a nap és a
szolgáltató (vagy forgalmazó) áll. Python 3.8-kompatibilis, reguláris kifejezésekkel dolgozik,
hogy gyenge eszközön is gyors legyen.
"""
import datetime
import html as htmlmod
import re
from urllib.parse import unquote

BASE = 'https://mozipremierek.hu'
MONTHS = {'január': 1, 'február': 2, 'március': 3, 'április': 4, 'május': 5, 'június': 6,
          'július': 7, 'augusztus': 8, 'szeptember': 9, 'október': 10, 'november': 11, 'december': 12}

SECTION_RE = re.compile(r'<span id="(\d{4})-(\d{2})" class="item-list-section-anchor"')
LIST_RE = re.compile(r'<ul class="item-list movie-list ([a-z]+)-movies">(.*?)</ul>', re.S)
CARD_RE = re.compile(r'<a href="(/movie/[^"]+)" class="movie"[^>]*>(.*?)</a>', re.S)
TAG_RE = re.compile(r'<[^>]+>')
SCRIPT_RE = re.compile(r'<script>.*?</script>', re.S)
DATE_RE = re.compile(r'([a-zéáíóöőúüű]+)\s+(\d{1,2})\.', re.I)
YEAR_RE = re.compile(r'\b((?:19|20)\d{2})\b')


def _text(fragment):
    return ' '.join(htmlmod.unescape(TAG_RE.sub(' ', fragment or '')).split())


def parse_year_page(page, kind):
    """Egy /filmek/<év>/<műfaj> vagy /streaming/<év>/<műfaj> oldal filmjei.

    kind: 'mozi' vagy 'streaming' (az oldal típusa); a mozis oldalon a „Streaming” blokk
    kártyái streamingnek számítanak. Visszatérés: [{href, title, year, poster, plot,
    provider, date (ISO), kinds}]"""
    sections = [(m.start(), int(m.group(1)), int(m.group(2))) for m in SECTION_RE.finditer(page)]
    sections.append((len(page) + 1, 0, 0))
    records = []
    for index in range(len(sections) - 1):
        start, sec_year, sec_month = sections[index]
        block = page[start:sections[index + 1][0]]
        for list_match in LIST_RE.finditer(block):
            list_kind = list_match.group(1)       # mozi / events / streaming
            card_kind = 'streaming' if list_kind == 'streaming' else 'mozi'
            for card in CARD_RE.finditer(list_match.group(2)):
                record = _parse_card(card.group(1), card.group(2), sec_year, sec_month)
                if record:
                    record['kinds'] = [card_kind]
                    records.append(record)
    return records


def _parse_card(href, body, sec_year, sec_month):
    title_match = re.search(r"<strong class='item-title'>(.*?)</strong>", body, re.S)
    raw_title = title_match.group(1) if title_match else ''
    # a „Cím – Filmklub” jellegű alcímet (<span>– ...</span>) nem vesszük a címbe
    title = _text(re.sub(r'<span>\s*&ndash;.*?</span>', '', raw_title, flags=re.S))
    if not title:
        return None
    date_match = re.search(r'<span class="premier-date[^"]*">(.*?)</span>\s*</span>', body, re.S)
    provider, day_text = '', ''
    if date_match:
        dist = re.search(r'<span class="distributor">(.*?)</span>', date_match.group(1), re.S)
        provider = _text(dist.group(1)) if dist else ''
        day_text = _text(re.sub(r'<span class="distributor">.*?</span>', '', date_match.group(1), flags=re.S))
    date = _date(day_text, sec_year, sec_month)
    sub_match = re.search(r"<span class='item-subtitle'>(.*?)</span>", body, re.S)
    subtitle_raw = sub_match.group(1) if sub_match else ''
    script_sub = re.search(r"item-subtitle'\] = `(.*?)`", body, re.S)
    subtitle = _text(script_sub.group(1)) if script_sub else _text(SCRIPT_RE.sub(' ', subtitle_raw))
    year_match = YEAR_RE.search(subtitle)
    poster = re.search(r'class="poster-view-img"[^>]*?\ssrc="([^"]+)"', body, re.S)
    return {
        'href': href,
        'title': title,
        'year': year_match.group(1) if year_match else '',
        'poster': upgrade_poster(poster.group(1)) if poster else '',
        'plot': subtitle,
        'provider': provider,
        'date': date.isoformat() if date else '',
    }


def _date(day_text, sec_year, sec_month):
    match = DATE_RE.search(day_text or '')
    try:
        if match and match.group(1).lower() in MONTHS:
            return datetime.date(sec_year, MONTHS[match.group(1).lower()], int(match.group(2)))
        if sec_year and sec_month:
            return datetime.date(sec_year, sec_month, 1)
    except ValueError:
        pass
    return None


def upgrade_poster(url):
    """A Mozipremierek-plakát tiny/small változatából a legnagyobb (thumb) változatot kéri."""
    return re.sub(r'\.(?:tiny|small)\.webp(?=$|\?)', '.thumb.webp', url or '')


def poster_rank(url):
    """Durva felbontási sorrend: nagyobb szám = élesebb kép (a legjobbat választjuk a csoportból)."""
    low = (url or '').lower()
    if not low:
        return -1
    width = re.search(r'/thumb/w(\d+)/', low)
    if width:
        return int(width.group(1))
    for name, rank in (('.thumb.webp', 500), ('.small.webp', 300), ('.tiny.webp', 100)):
        if name in low:
            return rank
    return 400


def merge_records(parts):
    """Több oldal (mozis + streaming) rekordjai href szerint összevonva.

    Egy filmnek több dátuma lehet (mozis és streaming premier): mindet megtartja."""
    merged = {}
    order = []
    for records in parts:
        for rec in records:
            cur = merged.get(rec['href'])
            if cur is None:
                cur = dict(rec)
                cur['dates'] = []
                cur['providers'] = []
                cur['kinds'] = []
                merged[rec['href']] = cur
                order.append(rec['href'])
            for key in ('poster', 'plot', 'year'):
                if not cur.get(key) and rec.get(key):
                    cur[key] = rec[key]
            if rec.get('date') and rec['date'] not in cur['dates']:
                cur['dates'].append(rec['date'])
            for kind in rec.get('kinds') or []:
                if kind not in cur['kinds']:
                    cur['kinds'].append(kind)
            if 'streaming' in (rec.get('kinds') or []) and rec.get('provider') and rec['provider'] not in cur['providers']:
                cur['providers'].append(rec['provider'])
    return [merged[href] for href in order]


def split_by_date(records, today):
    """(hamarosan, korábbi): hamarosan = van a mai napnál későbbi premier (legkorábbi elöl),
    korábbi = minden dátum a mai napig megtörtént (legfrissebb elöl)."""
    iso = today.isoformat()
    soon, past = [], []
    for rec in records:
        dates = sorted(d for d in rec.get('dates') or [] if d)
        future = [d for d in dates if d > iso]
        if future:
            rec['key_date'] = future[0]
            soon.append(rec)
        else:
            rec['key_date'] = dates[-1] if dates else ''
            past.append(rec)
    soon.sort(key=lambda r: (r['key_date'], r['title'].casefold()))
    past.sort(key=lambda r: (r['key_date'], r['title'].casefold()), reverse=True)
    return soon, past


def badge(rec):
    """Címke a listasor végére: szolgáltató(k) / MOZI és a kulcsdátum."""
    parts = []
    if 'mozi' in rec.get('kinds', []):
        parts.append('MOZI')
    parts.extend(rec.get('providers') or [])
    text = ' + '.join(parts)
    date = (rec.get('key_date') or '').replace('-', '.')
    out = ''
    if text:
        out += '[COLOR FF77D8E8]%s[/COLOR]' % text
    if date:
        out += ('  ' if out else '') + '[COLOR FFB0B0B0]%s.[/COLOR]' % date
    return out


def genre_index(links, year):
    """[(slug, címke)] a főoldal menülinkjeiből: /filmek/<év>/<műfaj> és /streaming/<év>/<műfaj>."""
    found = {}
    pattern = re.compile(r'^/(?:filmek|streaming)/%d/([^/?#]+)/?$' % year)
    for entry in links:
        if 'mega-menu-promo-card' in (entry.get('class') or []):
            continue
        match = pattern.match(unquote(entry.get('href', '')))
        if not match:
            continue
        slug = match.group(1)
        label = re.sub(r'\s*\(%d\)\s*$' % year, '', entry.get('text', '') or '').strip() or slug.replace('-', ' ').title()
        found.setdefault(slug, label)
    return sorted(found.items(), key=lambda pair: pair[1].casefold())
