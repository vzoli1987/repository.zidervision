# -*- coding: utf-8 -*-
"""TVkereső (tmdb.tvkereso.com): a sweet.tv ingyenes magyar csatornáinak műsora és a Filmtár (VOD), TMDb-adatokkal.

Gyűjtő/katalógus: borító, leírás, hossz, szereplők, YouTube-előzetes. Lejátszható linket nem ad, ezért a találatok
a szokásos film-adatlapra (hostkeresés cím + év alapján) nyílnak. Nem hivatalos API: hiba esetén üres lista."""
import datetime
import json
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = 'https://tmdb.tvkereso.com'
ADAPTER_ID = 'catalog-tvkereso'
ADAPTER_NAME = 'TVkereső'
TTL = 3600                      # a listák egy órán át gyorsítótárban
PAGE = 36
_MONTHS = ('jan.', 'febr.', 'márc.', 'ápr.', 'máj.', 'jún.', 'júl.', 'aug.', 'szept.', 'okt.', 'nov.', 'dec.')


def _db():
    try:
        import xbmcaddon
        import xbmcvfs
        from .cache import get_cache
        return get_cache(xbmcvfs.translatePath(xbmcaddon.Addon().getAddonInfo('profile')))
    except Exception:  # noqa: BLE001
        return None


def _get(path, params=None, ttl=TTL):
    """JSON a TVkeresőtől (gyorsítótárral); hiba esetén None."""
    query = urlencode([(k, v) for k, v in (params or {}).items() if v not in (None, '')])
    url = '%s%s%s' % (BASE, path, ('?' + query) if query else '')
    db = _db()
    key = 'tvk:' + url
    if db is not None and ttl:
        try:
            cached = db.get_json(key, ttl)
            if cached is not None:
                return cached
        except Exception:  # noqa: BLE001
            pass
    try:
        request = Request(url, headers={'User-Agent': 'Mozilla/5.0 (Kodi; plugin.video.flixvision)',
                                        'Accept': 'application/json'})
        with urlopen(request, timeout=12) as response:
            data = json.loads(response.read().decode('utf-8', 'replace'))
    except Exception:  # noqa: BLE001 - nem hivatalos API: hiba esetén csendben üres
        return None
    if db is not None and ttl:
        try:
            db.set_json(key, data)
        except Exception:  # noqa: BLE001
            pass
    return data


def titles(kind='movie', when='', offset=0, limit=PAGE, free=''):
    """A tévéműsor címei: when = '' | live | catchup | upcoming; kind = movie | tv; free=1: csak az ingyenes csatornák."""
    data = _get('/api/titles', {'limit': limit, 'offset': offset, 'free': free, 'kind': kind, 'when': when})
    return list((data or {}).get('results') or [])


def all_titles(kind, when, pages=14):
    """Az összes cím lapozva (a premierekhez: az idei művek a lista bárhol lehetnek); egy órán át gyorsítótárban."""
    out = []
    for page in range(pages):
        chunk = titles(kind, when, offset=page * 48, limit=48)
        out += chunk
        if len(chunk) < 48:
            break
    return out


def vod(sort='new', kind='movie', access='', offset=0, limit=PAGE):
    """A Sweet.tv Filmtár: sort = '' | new | year | name; access = '' | free | paid."""
    data = _get('/api/vod', {'limit': limit, 'offset': offset, 'sort': sort, 'kind': kind, 'access': access})
    return list((data or {}).get('results') or [])


def detail(title_id):
    data = _get('/api/titles/%s' % title_id, ttl=6 * 3600)
    return data if isinstance(data, dict) else {}


FREE_COLOR = 'FF5E9C74'         # ingyenes csatorna: halvány zöld
PAID_COLOR = 'FFB5875F'         # nem ingyenes csatorna: halvány narancs


def channel_tag(channel):
    """A csatorna neve színezve: ingyenes zöld, nem ingyenes narancs; nincs adat: üres."""
    if not channel or not channel.get('name'):
        return ''
    color = FREE_COLOR if channel.get('free') else PAID_COLOR
    return ' [COLOR %s]%s[/COLOR]' % (color, channel['name'])


def _clock(airing):
    match = re.match(r'(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2})', str((airing or {}).get('start_local') or ''))
    if not match:
        return ''
    return '%s %d. %s' % (_MONTHS[int(match.group(2)) - 1], int(match.group(3)), match.group(4))


def _airing_badge(item, channel=None, airing=None):
    """Színes jelzés az adásról (most megy / következő adás ideje / visszanézhető) és a csatornáról."""
    tag = channel_tag(channel)
    if airing:
        state = airing.get('state')
        if state == 'live':
            return '[COLOR FFE0605E]\u25cf[/COLOR]' + tag          # piros pont + csatorna: a cím látszik
        if state == 'upcoming' and _clock(airing):
            return '[COLOR FFD9B15F]TV: %s[/COLOR]%s' % (_clock(airing), tag)
        if airing.get('watchable') or state == 'aired':
            return '[COLOR FF8A8F98]TV: visszanézhető[/COLOR]' + tag
    air = item.get('airings') or {}
    if air.get('live'):
        return '[COLOR FFE0605E]\u25cf[/COLOR]' + tag
    if air.get('upcoming') and re.match(r'\d{4}-', str(air.get('next_start_local') or '')):
        return '[COLOR FFD9B15F]TV: %s[/COLOR]%s' % (_clock({'start_local': air['next_start_local']}), tag)
    if air.get('catchup'):
        return '[COLOR FF8A8F98]TV: visszanézhető[/COLOR]' + tag
    return ''


def _pick_airing(item):
    """A kártyán mutatott adás: élő, különben a következő, különben a legutóbbi visszanézhető. Csak valódi filmhosszú
    adás számít (legalább 20 perc és a film hosszának fele): a gyerekblokkok 2-3 perces meséit a TVkereső tévesen
    egy-egy filmhez köti (pl. „Játékidő” a Duck TV-n). None = nincs adat; {} = csak rövid adás, nem film."""
    data = detail(item.get('id'))
    airings = data.get('airings') or []
    if not airings:
        return None
    runtime = int(item.get('runtime') or 0) * 60
    # film: legalább 20 perc és a hossz fele; sorozatepizód: legalább 5 perc (a 2-3 perces blokkmesék kiesnek)
    minimum = 300 if item.get('kind') == 'tv' else max(1200, runtime // 2)
    valid = [a for a in airings if (a.get('stop') or 0) - (a.get('start') or 0) >= minimum]
    if not valid:
        return {}
    chosen = next((a for a in valid if a.get('state') == 'live'), None)
    if chosen is None:
        upcoming = [a for a in valid if a.get('state') == 'upcoming']
        chosen = min(upcoming, key=lambda a: a.get('start') or 0) if upcoming else None
    if chosen is None:
        aired = [a for a in valid if a.get('watchable')] or [a for a in valid if a.get('state') == 'aired']
        chosen = max(aired, key=lambda a: a.get('start') or 0) if aired else valid[0]
    return chosen


def with_channels(pairs, workers=8):
    """[(tvk-elem, rekord)]: a rekordok jelzésébe a csatorna neve kerül (párhuzamos, gyorsítótáras lekérés).
    A csak rövid adású címek (mese-blokkok) kiesnek: record['_drop']."""
    from concurrent.futures import ThreadPoolExecutor

    def one(pair):
        try:
            return _pick_airing(pair[0])
        except Exception:  # noqa: BLE001
            return None

    if not pairs:
        return
    with ThreadPoolExecutor(max_workers=workers) as pool:
        picked = list(pool.map(one, pairs))
    for (item, record), airing in zip(pairs, picked):
        if not record or airing is None:
            continue
        if not airing:
            record['_drop'] = True
            continue
        channel = airing.get('channel') or {}
        record['badge'] = _airing_badge(item, channel, airing)
        if is_premier(item):
            record['badge'] = PREMIER_TAG + record['badge']
            record['premier'] = True
        record['channel'] = channel.get('name') or ''
        record['channel_free'] = bool(channel.get('free'))
        if channel.get('free') and channel.get('id') and (
                airing.get('state') == 'live' or (airing.get('state') == 'aired' and airing.get('watchable'))):
            record['sweet'] = {'channel_id': channel['id'], 'channel': channel.get('name') or '',
                               'live': airing.get('state') == 'live',
                               'epg_id': airing.get('id') if airing.get('state') != 'live' else ''}


PREMIER_TAG = '[COLOR FF72D5C9][B]PREMIER[/B][/COLOR] '


def is_premier(item):
    """Tévés premier: friss mű (film: idei vagy tavalyi, sorozat: idei) a tévéműsorban. A musor.tv „PREMIER” jelzése
    csak egy-egy szponzorált ajánló-kártya, ezért az évszám dönt (a TMDb évszáma)."""
    try:
        year = int(item.get('year') or 0)
    except (TypeError, ValueError):
        return False
    this_year = datetime.date.today().year
    return year >= (this_year if item.get('kind') == 'tv' else this_year - 1)


def title_record(item):
    """Közös katalógus-rekord egy tévéműsor-címből (a TMDb-adatokkal)."""
    name = str(item.get('name') or '').strip()
    if not name:
        return None
    return {
        'adapter_id': ADAPTER_ID, 'adapter_name': ADAPTER_NAME, 'title': name,
        'year': str(item.get('year') or ''), 'url': '%s/#t%s' % (BASE, item.get('id')),
        'poster': item.get('poster') or '', 'fanart': item.get('backdrop') or '',
        'plot': item.get('overview') or '', 'imdb_id': item.get('imdb_id') or '',
        'tvk_id': item.get('id'), 'original_title': item.get('original_name') or '',
        'duration': int(item.get('runtime') or 0) * 60 or None, 'badge': _airing_badge(item),
        'is_series': item.get('kind') == 'tv',
    }


def vod_record(item):
    name = str(item.get('title') or '').strip()
    if not name:
        return None
    paid = item.get('access') == 'paid' or item.get('free') is False
    return {
        'adapter_id': ADAPTER_ID, 'adapter_name': ADAPTER_NAME, 'title': name,
        'year': str(item.get('year') or ''), 'url': item.get('url') or '%s/?view=vod' % BASE,
        'poster': item.get('poster') or '', 'fanart': item.get('banner') or '', 'plot': '',
        'duration': int(item.get('duration_min') or 0) * 60 or None,
        'badge': '[COLOR FF8A8F98]Filmtár: %s[/COLOR]' % ('fizetős' if paid else 'ingyenes fiókkal'),
        'is_series': item.get('kind') in ('tv', 'series'),
    }


def _year_ok(item, minimum):
    try:
        return int(item.get('year') or 0) >= minimum
    except (TypeError, ValueError):
        return False


def _tv_records(items, minimum_year=0, series=False):
    pairs = [(item, title_record(item)) for item in items if not minimum_year or _year_ok(item, minimum_year)]
    pairs = [pair for pair in pairs if pair[1] and bool(pair[1].get('is_series')) == series]
    with_channels(pairs)
    return [record for _item, record in pairs if not record.get('_drop')]


def feed_records(feed):
    """Filmrekordok egy közös katalógus-kategóriához. Az évszám dönti el, hogy friss-e (idei, tavalyi):
    az „új” és „streaming” listákba ezek kerülnek; a tévé „hamarosan” a műsorból jön. A tévés listák az
    ingyenes és a nem ingyenes csatornákat is mutatják (a csatorna neve zöld, illetve narancs)."""
    this_year = datetime.date.today().year
    records = []
    if feed == 'fresh':
        for item in vod('new', 'movie'):
            if _year_ok(item, this_year - 1):
                records.append(vod_record(item))
        records += _tv_records(titles('movie', 'live'), this_year - 1)
        records += _tv_records(titles('movie', 'upcoming', limit=48), this_year - 1)
    elif feed == 'streaming':
        for item in vod('year', 'movie') + vod('year', 'movie', offset=PAGE):
            if _year_ok(item, this_year):
                records.append(vod_record(item))
    elif feed == 'tv_now':
        records = _tv_records(titles('movie', 'live', limit=48))
    elif feed == 'tv_catchup':
        records = _tv_records(titles('movie', 'catchup', limit=48))
    elif feed == 'tv_upcoming':
        records = _tv_records(titles('movie', 'upcoming', limit=48))
    elif feed == 'tv_premier':
        records = _tv_records(all_titles('movie', 'live') + all_titles('movie', 'upcoming'), this_year - 1)
        records = [r for r in records if r.get('premier')]
    return [r for r in records if r and not r.get('is_series')]


def series_records(feed):
    """Sorozatrekordok a tévéműsorból: feed = tv_now | tv_catchup | tv_upcoming (ingyenes és nem ingyenes csatorna is)."""
    if feed == 'tv_premier':
        items = all_titles('tv', 'live') + all_titles('tv', 'upcoming')
        seen, unique = set(), []
        for item in items:
            if item.get('id') not in seen and is_premier(item):
                seen.add(item.get('id'))
                unique.append(item)
        return [r for r in _tv_records(unique, series=True) if r.get('premier')]
    when = {'tv_now': 'live', 'tv_catchup': 'catchup', 'tv_upcoming': 'upcoming'}.get(feed)
    if not when:
        return []
    return _tv_records(titles('tv', when, limit=48), series=True)


def search(query, limit=8):
    """Szabad szöveges keresés (magyar és eredeti cím is megy)."""
    data = _get('/api/search', {'limit': limit, 'offset': 0, 'q': query}, ttl=6 * 3600)
    return list((data or {}).get('results') or [])


def _fold_title(text):
    import unicodedata
    text = unicodedata.normalize('NFKD', str(text or '')).encode('ascii', 'ignore').decode('ascii').lower()
    return re.sub(r'[^a-z0-9]+', ' ', text).strip()


def _seconds(airing):
    try:
        return int(float(airing.get('stop') or 0) - float(airing.get('start') or 0))   # epoch másodperc
    except (TypeError, ValueError):
        return 0


def free_airings(title, original='', year=0, runtime_minutes=0, series=False):
    """A filmhez tartozó, ingyenes (sweet.tv) csatornán most élőben vagy visszanézhetően elérhető adások.
    Visszaad: [{channel_id, channel, epg_id, live, start_local, text}]; a kétes ('name') illesztést és a rövid
    (reklám/részlet) adásokat kihagyja."""
    wanted = {_fold_title(title), _fold_title(original)} - {''}
    chosen = None
    for query in [q for q in (title, original) if q]:
        for item in search(query):
            if bool(item.get('kind') == 'tv') != bool(series):
                continue
            names = {_fold_title(item.get('name')), _fold_title(item.get('original_name'))}
            try:
                item_year = int(item.get('year') or 0)
            except (TypeError, ValueError):
                item_year = 0
            if wanted & names and (not year or not item_year or abs(item_year - int(year)) <= 1):
                chosen = item
                break
        if chosen:
            break
    if not chosen or not chosen.get('id'):
        return []
    minimum = 300 if series else max(1200, int(runtime_minutes or 0) * 30)
    rows = []
    for airing in (detail(chosen['id']).get('airings') or []):
        channel = airing.get('channel') or {}
        state = airing.get('state')
        if not channel.get('free') or airing.get('match') == 'name' or not channel.get('id'):
            continue
        if state != 'live' and not (state == 'aired' and airing.get('watchable')):
            continue
        if _seconds(airing) < minimum:
            continue
        rows.append({'channel_id': channel['id'], 'channel': channel.get('name') or '', 'epg_id': airing.get('id'),
                     'live': state == 'live', 'start_local': airing.get('start_local') or '',
                     'clock': _clock(airing), 'text': airing.get('text') or ''})
    rows.sort(key=lambda r: (not r['live'], r['start_local']), reverse=False)
    live = [r for r in rows if r['live']]
    aired = sorted([r for r in rows if not r['live']], key=lambda r: r['start_local'], reverse=True)
    return (live + aired)[:4]
