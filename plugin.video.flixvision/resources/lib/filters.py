# -*- coding: utf-8 -*-
"""Mafab's own "Minden szűrő" search: the options of its filter form and the request it sends."""
from __future__ import absolute_import

from urllib.parse import urlencode, urljoin

from resources.lib.lazy import requests

from .net import CHALLENGE_MARKERS, SourceUnavailable, post_json

BASE = 'https://www.mafab.hu/'
ENDPOINT = BASE + 'filmek/filmek/1'

GENRES = [(28, 'akció'), (16, 'animáció'), (10751, 'családi'), (99, 'dokumentum'), (18, 'dráma'),
          (10787, 'életrajzi'), (2916, 'erotikus'), (14, 'fantasy'), (10851, 'fekete komédia'),
          (10752, 'háborús'), (27, 'horror'), (10771, 'játékfilm'), (12, 'kaland'), (105, 'katasztrófafilm'),
          (10784, 'kísérleti film'), (80, 'krimi'), (9648, 'misztikus'), (22, 'musical'), (10835, 'politikai'),
          (1115, 'road movie'), (10749, 'romantikus'), (10755, 'rövidfilm'), (878, 'sci-fi'), (9805, 'sportfilm'),
          (10789, 'szatíra'), (53, 'thriller'), (36, 'történelmi'), (10764, 'valóságshow'), (35, 'vígjáték'),
          (37, 'western'), (10402, 'zenés')]
PLATFORMS = [(32, 'Amazon Prime Video'), (31, 'Apple TV'), (27, 'Cinego'), (41, 'Disney+'), (29, 'Filmio'),
             (25, 'HBO Max'), (24, 'Netflix'), (45, 'SkyShowtime'), (26, 'Telekom FilmPremier')]
RATINGS = [('all', 'Mindegy'), ('95', '95% felett'), ('90', '90% felett'), ('80', '80% felett'),
           ('70', '70% felett'), ('50', '50% felett'), ('none', 'Még nincs értékelés')]
AGES = [('all', 'Mindegy'), ('x', 'Korhatár nélkül'), ('18', '18+'), ('16', '16+'), ('12', '12+'), ('6', '6+'),
        ('1', '0+')]
COUNTRIES = [(3, 'Amerikai Egyesült Államok'), (8, 'Egyesült Királyság'), (34, 'Magyarország'), (9, 'Franciaország'),
             (6, 'Németország'), (29, 'Olaszország'), (11, 'Spanyolország'), (4, 'Japán'), (22, 'Koreai Köztársaság'),
             (18, 'Kína'), (39, 'India'), (10, 'Kanada'), (31, 'Ausztrália'), (40, 'Oroszország'), (21, 'Lengyelország'),
             (7, 'Svédország'), (26, 'Norvégia'), (20, 'Dánia'), (2, 'Finnország'), (14, 'Hollandia'), (28, 'Belgium'),
             (5, 'Ausztria'), (16, 'Svájc'), (19, 'Írország'), (36, 'Törökország'), (13, 'Mexikó'), (42, 'Brazília'),
             (56, 'Argentína'), (49, 'Thaiföld'), (33, 'Csehország'), (45, 'Görögország'), (37, 'Portugália'),
             (12, 'Izrael'), (17, 'Hongkong'), (27, 'Tajvan'), (24, 'Új-Zéland'), (30, 'Dél-afrikai Köztársaság'),
             (1, 'Szovjetunió'), (75, 'Horvátország'), (68, 'Szerbia'), (50, 'Románia'), (71, 'Szlovákia')]


def new_state():
    return {'movies': True, 'series': True, 'genres': [], 'platforms': [], 'rating': 'all', 'age': 'all',
            'year_from': 0, 'year_to': 0, 'country': None, 'keyword': ''}


def result_kind(state):
    """Kodi list classification matching the selected Mafab content type."""
    return 'series' if state.get('series') and not state.get('movies') else 'film'


def form_data(state):
    """The fields the site's form would serialize (name -> value)."""
    data = {'ajax_filter': ''}
    if state.get('movies'):
        data['type_movies'] = '1'
    if state.get('series'):
        data['type_series'] = '1'
    for gid in state.get('genres', []):
        data['genre[%s]' % gid] = 'on'
    for pid in state.get('platforms', []):
        data['platform[%s]' % pid] = 'on'
    if state.get('rating') not in (None, 'all'):
        data['rating'] = state['rating']
    if state.get('age') not in (None, 'all'):
        data['selected_age'] = state['age']
    if state.get('year_from'):
        data['yrf'] = str(state['year_from'])
    if state.get('year_to'):
        data['yrt'] = str(state['year_to'])
    if state.get('country'):
        cid, name = state['country']
        data['country[%s]' % cid] = name
    if state.get('keyword'):
        data['kword[]'] = state['keyword']
    return data


def get_fallback_url(state):
    """GET-szűrők, amelyeket a Mafab nyilvános listalinkjei is használnak (yrf, yrt, genre, type_movies,
    type_series, kword). Ami ebből nem fejezhető ki (több műfaj, platform, értékelés, korhatár, ország),
    azt nem hagyjuk el csendben: ilyenkor None."""
    genres = list(state.get('genres') or [])
    has_other_filter = bool(state.get('platforms')) or state.get('rating') not in (None, 'all') \
        or state.get('age') not in (None, 'all') or state.get('country')
    if has_other_filter or len(genres) > 1:
        return None
    movies, series = bool(state.get('movies')), bool(state.get('series'))
    if movies == series and not state.get('keyword'):
        return None
    year_from, year_to = state.get('year_from'), state.get('year_to')
    keyword = (state.get('keyword') or '').strip()
    if not (year_from or year_to or genres or keyword):
        return None
    section = 'sorozatok/sorozatok/1/' if (series and not movies) else 'filmek/filmek/1/'
    params = [('yrf', str(year_from or '')), ('yrt', str(year_to or ''))]
    if genres:
        params.append(('genre', str(genres[0])))
    if keyword:
        params.append(('type_movies', '1' if movies else '0'))
        params.append(('type_series', '1' if series else '0'))
        params.append(('kword', keyword))
    return BASE + section + '?' + urlencode(params)


def _post_with_session(session, data, log=None):
    """Ugyanazzal a munkamenettel (sütik, böngészőazonosító), mint a többi lekérés; előtte egyszer
    megnyitjuk magát a szűrőoldalt, ahogy a böngésző is tenné. A védelmet nem kerüli meg."""
    log = log or (lambda message: None)
    if not getattr(session, '_flix_filter_warmed', False):
        session._flix_filter_warmed = True
        try:
            session.get(ENDPOINT + '/', timeout=15, headers={
                'Referer': BASE})
        except requests.RequestException as exc:
            log('filter warm-up failed: %s' % exc)
    headers = {
        'Accept': 'application/json, text/javascript, */*; q=0.01',
        'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
        'X-Requested-With': 'XMLHttpRequest',
        'Origin': BASE.rstrip('/'),
        'Referer': ENDPOINT + '/',
    }
    try:
        resp = session.post(ENDPOINT, data=data, headers=headers, timeout=15)
    except requests.RequestException as exc:
        raise SourceUnavailable(str(exc))
    if resp.status_code != 200:
        head = (resp.text or '')[:100].replace('\n', ' ')
        log('filter POST HTTP %s server=%s cf-ray=%s cf-mitigated=%s body=%r' % (
            resp.status_code, resp.headers.get('server'), resp.headers.get('cf-ray'),
            resp.headers.get('cf-mitigated'), head))
        raise SourceUnavailable('HTTP %s' % resp.status_code)
    body = resp.text or ''
    if any(marker.lower() in body.lower() for marker in CHALLENGE_MARKERS):
        raise SourceUnavailable('Verification returned; not bypassed')
    try:
        return resp.json()
    except ValueError as exc:
        raise SourceUnavailable('Invalid JSON response: %s' % exc)


def results_url(state, session=None, log=None):
    """A szűrőűrlap POST-ja; hiba esetén csak a nyilvánosan ellenőrzött GET-szűrők."""
    try:
        if session is not None:
            answer = _post_with_session(session, form_data(state), log)
        else:
            answer, _ = post_json(
                ENDPOINT,
                form_data(state),
                headers={
                    'User-Agent': 'Mozilla/5.0 (Kodi; plugin.video.flixvision) AppleWebKit/537.36',
                    'Referer': ENDPOINT + '/',
                    'Origin': BASE.rstrip('/'),
                },
            )
    except SourceUnavailable:
        fallback = get_fallback_url(state)
        if fallback:
            return fallback, None
        raise
    if not isinstance(answer, dict) or 'URL' not in answer:
        fallback = get_fallback_url(state)
        if fallback:
            return fallback, None
        raise SourceUnavailable('Unexpected filter answer: %r' % (answer,))
    path = str(answer['URL'])
    try:
        count = int(answer.get('num_result'))
    except (TypeError, ValueError):
        count = None
    return urljoin(ENDPOINT + '/', path), count
