# -*- coding: utf-8 -*-
"""+18 oldalak: a felhasználó saját, korábban külön bővítményként futó felnőtt-oldal böngészői (beépítve).

Minden oldal ugyanazt tudja: főmenü, kategóriák, videólista lapozással, keresés és lejátszás.
Csak nyilvános oldalakat olvas, bejelentkezés és személyes adat nélkül.
"""
import re
import time
from urllib.parse import quote, quote_plus, urlencode, urljoin, urlparse

from resources.lib import searchmem
from resources.lib.lazy import requests
import xbmc
import xbmcgui
import xbmcplugin

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0'
_SESSIONS = {}


def _log(message, level=xbmc.LOGINFO):
    xbmc.log('[FLiX ViSiON +18] %s' % message, level)


def _session(site):
    if site.id not in _SESSIONS:
        sess = requests.Session()
        sess.headers.update({'User-Agent': UA, 'Referer': site.base + '/'})
        _SESSIONS[site.id] = sess
    return _SESSIONS[site.id]


def fetch(site, url, referer=None):
    """HTML letöltése; 429 esetén rövid várakozással legfeljebb háromszor újrapróbál."""
    headers = {'Referer': referer} if referer else {}
    for attempt in range(3):
        try:
            resp = _session(site).get(url, headers=headers, timeout=15)
        except requests.RequestException as exc:
            _log('%s: letöltési hiba %s: %s' % (site.name, url, exc), xbmc.LOGWARNING)
            return None
        if resp.status_code == 429:
            time.sleep((attempt + 1) * 2)
            continue
        if resp.status_code != 200:
            _log('%s: HTTP %s: %s' % (site.name, resp.status_code, url), xbmc.LOGWARNING)
            return None
        resp.encoding = 'utf-8'
        return resp.text
    return None


def _abs(site, value):
    value = (value or '').strip().replace('\\/', '/')
    if value.startswith('//'):
        return 'https:' + value
    if value.startswith('/'):
        return site.base + value
    return value


def _clean(text):
    return (text or '').replace('&amp;', '&').replace('&#8211;', '-').replace('&#039;', "'").replace('&quot;', '"').strip()


def _soup(html):
    from resources.lib.lazy import BeautifulSoup
    return BeautifulSoup(html, 'html.parser')


def _embed_mp4(site, page_url):
    """Oldal -> beágyazott lejátszó (/embed/<id>) -> mp4 cím; a lejátszáshoz Referer és süti kell."""
    html = fetch(site, page_url, referer=site.base)
    if not html:
        return None
    match = re.search(r'iframe.*?src=["\']([^"\']+/embed/\d+)', html, re.DOTALL)
    if not match:
        return None
    embed_url = _abs(site, match.group(1))
    embed_html = fetch(site, embed_url, referer=page_url)
    if not embed_html:
        return None
    video_url = None
    found = re.search(r"video_url['\"]?\s*:\s*['\"](?:function/\d+/)?(https?://[^'\"]+\.mp4[^'\"]*)['\"]", embed_html)
    if found:
        video_url = found.group(1)
    if not video_url:
        found = re.search(r"video_url\s*:\s*'([^']+)'", embed_html)
        if found:
            video_url = found.group(1)
    if not video_url:
        found = re.search(r"['\"](https?://[^'\"]+\.mp4[^'\"]*)['\"]", embed_html)
        if found:
            video_url = found.group(1)
    if not video_url:
        return None
    video_url = _abs(site, video_url)
    cookies = _session(site).cookies.get_dict(domain=urlparse(embed_url).netloc)
    headers = {'User-Agent': UA, 'Referer': embed_url, 'Accept': '*/*'}
    if cookies:
        headers['Cookie'] = '; '.join('%s=%s' % kv for kv in cookies.items())
    return video_url + '|' + urlencode(headers)


class Site(object):
    id = ''
    name = ''
    base = ''
    menu = ()           # (felirat, útvonal)
    categories_path = ''

    def search_url(self, query):
        raise NotImplementedError

    def parse_categories(self, html):
        return []

    def parse_videos(self, html, url):
        return [], ''

    def resolve(self, url):
        raise NotImplementedError


class SexTubeHu(Site):
    id = 'sextubehu'
    name = 'Sex-Tube.hu'
    base = 'https://www.sex-tube.hu'
    menu = (('Legújabb videók', '/'),)
    categories_path = '/'

    # a címkefelhőből kihagyott kifejezések (fiatalkorúságra utaló szavak)
    _SKIP_TAGS = ('tini', 'teen', 'fiatal', 'kislány', 'iskol', 'diák', 'hamvas')

    def search_url(self, query):
        return '%s/szexvideok/%s' % (self.base, quote(query.strip().replace(' ', '-')))

    def parse_categories(self, html):
        """Az oldal saját menüje (div.menuitem), utána a címkefelhő (.linkek); ismétlődés nélkül."""
        soup = _soup(html)
        out, seen = [], set()

        def add(link, count=''):
            href = link.get('href', '')
            name = _clean(link.get_text(strip=True))
            if not href.startswith('/szexvideok/') or not name:
                return
            url = _abs(self, href)
            if url in seen:
                return
            if count and any(x in name.lower() for x in self._SKIP_TAGS):
                return
            seen.add(url)
            out.append((name, url, count))

        for link in soup.select('div.menuitem a[href]'):
            add(link)
        for link in soup.select('.linkek a[href]'):
            add(link, 'címke')
        return out

    def parse_videos(self, html, url):
        soup = _soup(html)
        container = soup.find('div', class_='col8')
        items = []
        if not container:
            return items, ''
        for child in container.children:
            if child.name in ('h1', 'h2'):
                text = child.get_text().lower()
                if any(x in text for x in ('több ilyen', 'népszerűbb', 'kapcsolódó')):
                    break
            if child.name == 'div' and 'onerow' in (child.get('class') or []):
                for item in child.find_all('div', class_='col11'):
                    if 'slider_related' in (item.get('class') or []):
                        continue
                    link, img = item.find('a', href=True), item.find('img')
                    if link and img:
                        items.append({'title': _clean(img.get('title') or link.get_text(strip=True)),
                                      'url': _abs(self, link['href']),
                                      'thumb': _abs(self, img.get('data-src') or img.get('src') or ''), 'duration': ''})
        nxt = soup.find('a', string=re.compile(r'›|Következő'))
        return items, (_abs(self, nxt['href']) if nxt and nxt.get('href') else '')

    def resolve(self, url):
        html = fetch(self, url, referer=self.base)
        match = re.search(r"source src=['\"](.*?\.mp4)['\"]", html or '')
        return _abs(self, match.group(1)) if match else None


class SzexTv(Site):
    id = 'szextv'
    name = 'Szex-TV'
    base = 'https://www.szex-tv.com'
    menu = (('Legfrissebb videók', '/porno-videok.html'), ('Szex TV-k (válogatás)', '/index2.html'))
    categories_path = '/porno-videok.html'
    _SKIP_PAGES = ('index2.html', 'porno-videok.html', 'kapcsolat.html', 'nepszeru_keresesek.html', '2257.html',
                   'dmca.html', 'szexchat.html')
    # fiatalkorúságra utaló kategórianevek kimaradnak
    _SKIP_NAMES = ('tini', 'teen', 'diák', 'lánya', 'kislány', 'iskol')

    def parse_categories(self, html):
        """Az oldal menüje: .html kategóriaoldalak és /szexvideo/<címke> hivatkozások (külső oldalak nélkül)."""
        out, seen = [], set()
        for link in _soup(html).find_all('a', href=True):
            href = link['href'].strip()
            if href.startswith('http') or href.startswith('?') or href.startswith('#'):
                continue
            path = '/' + href.lstrip('/')
            is_tag = path.startswith('/szexvideo/')
            is_page = re.match(r'^/[\w-]+\.html$', path) is not None
            if not (is_tag or is_page) or path.lstrip('/') in self._SKIP_PAGES:
                continue
            name = _clean(link.get_text(strip=True))
            if not name or path in seen or any(x in name.lower() for x in self._SKIP_NAMES):
                continue
            seen.add(path)
            out.append((name, self.base + path, ''))
        return out

    def search_url(self, query):
        return '%s/szexvideo/%s' % (self.base, quote(query.strip().replace(' ', '_')))

    def parse_videos(self, html, url):
        items = []
        for item in _soup(html).find_all('div', class_='col11'):
            link = item.find('a', href=True)
            if not link or 'id=' not in link['href']:
                continue
            img = item.find('img')
            title = img['alt'] if img is not None and img.has_attr('alt') else link.get_text(strip=True)
            items.append({'title': _clean(title), 'url': _abs(self, link['href']),
                          'thumb': _abs(self, img['src']) if img is not None and img.has_attr('src') else '', 'duration': ''})
        nxt = ''
        if items:
            for link in _soup(html).find_all('a', href=True):
                if 'Következő' in link.get_text() and link['href'].startswith('?'):
                    nxt = urljoin(url.split('?')[0], link['href'])
                    break
        return items, nxt

    def resolve(self, url):
        html = fetch(self, url, referer=self.base)
        if not html:
            return None
        embed = None
        match = re.search(r'<iframe.*?src=["\'](.*?)["\']', html, re.IGNORECASE | re.DOTALL)
        if match:
            embed = _abs(self, match.group(1))
        if not embed:
            match = re.search(r'embedUrl["\']\s*:\s*["\'](.*?)["\']', html)
            embed = _abs(self, match.group(1)) if match else None
        if not embed:
            match = re.search(r'pornhub\.com/embed/([a-z0-9]+)', html)
            embed = 'https://www.pornhub.com/embed/%s' % match.group(1) if match else None
        resolved = None
        if embed:
            try:
                import resolveurl
                hosted = resolveurl.HostedMediaFile(embed)
                resolved = hosted.resolve() if hosted.valid_url() else None
            except Exception as exc:  # noqa: BLE001 - a feloldó hibája ne állítsa le a listát
                _log('Szex-TV feloldás: %s' % exc, xbmc.LOGWARNING)
        if resolved:
            return resolved
        # tartalék: az oldal saját lejátszójának mp4 forrása
        direct = re.search(r'<source[^>]+src=["\'](https?://[^"\']+\.mp4[^"\']*)["\']', html)
        return direct.group(1) if direct else None


class NapiSzex(Site):
    id = 'napiszex'
    name = 'Napiszex'
    base = 'https://napiszex.com'
    menu = (('Napiszex válogatás', '/napiszex'), ('Népszerű videók', '/nepszeru'), ('Új szexvideók', '/szexfilmek'))
    categories_path = '/categories'

    def search_url(self, query):
        return '%s/search/videos?search_query=%s' % (self.base, quote_plus(query.strip()))

    def parse_categories(self, html):
        pattern = re.compile(r'href="(/szexfilmek/[^"]+)">.*?title-truncate">\s*(.*?)\s*</div>.*?badge">(\d+)</span>', re.DOTALL)
        return [(_clean(name), _abs(self, path), count) for path, name, count in pattern.findall(html)]

    def parse_videos(self, html, url):
        if 'Nincs találat' in html or 'No results found' in html:
            return [], ''
        pattern = re.compile(r'well-sm npszThumb">.*?<a href="(.*?)".*?<img.*?src="(.*?)".*?title="(.*?)".*?class="duration">\s*(.*?)\s*</div>', re.DOTALL)
        items = [{'title': _clean(title), 'url': _abs(self, v_url), 'thumb': _abs(self, thumb), 'duration': dur.strip()}
                 for v_url, thumb, title, dur in pattern.findall(html)]
        nxt = ''
        if items:
            for link, text in re.findall(r'<li><a\s+href="([^"]+)"[^>]*>(.*?)</a></li>', html, re.DOTALL):
                if any(x in text for x in ('Következő', 'Next', '»')):
                    candidate = _abs(self, link)
                    if candidate.rstrip('/') != url.rstrip('/'):
                        nxt = candidate
                    break
        return items, nxt

    def resolve(self, url):
        html = fetch(self, url, referer=self.base)
        match = re.search(r'<source\s+src=["\'](https?://[^"\']+\.mp4)["\']', html or '')
        if not match:
            return None
        return match.group(1) + '|' + urlencode({'User-Agent': UA, 'Referer': url})


class _KvsSite(Site):
    """ingyenporno.tv és porno.vegas: azonos felépítésű oldalak (lista -> /embed/<id> -> mp4)."""

    def parse_next(self, html):
        match = re.search(r'<li><a\s+href="([^"]+)"\s+class="next">', html) or re.search(r'href="([^"]+)"\s+class="next"', html)
        return _abs(self, match.group(1)) if match else ''

    def resolve(self, url):
        return _embed_mp4(self, url)


class IngyenPornoTv(_KvsSite):
    id = 'ingyenpornotv'
    name = 'IngyenPorno.tv'
    base = 'https://ingyenporno.tv'
    menu = (('Népszerű (ma)', '/viewed/today/'), ('Legújabb videók', '/recent/'))
    categories_path = '/categories/'

    def search_url(self, query):
        return '%s/kereses/?s=%s' % (self.base, quote_plus(query.strip()))

    def parse_categories(self, html):
        pattern = re.compile(r'href="(/[^"]+/)".*?class="dv1">([^<]+)<span class="dv2">\((\d+)\)</span>', re.DOTALL)
        return [(_clean(name), _abs(self, path), count) for path, name, count in pattern.findall(html)
                if not any(x in path for x in ('recent', 'viewed', 'kereses', 'categories'))]

    def parse_videos(self, html, url):
        pattern = re.compile(r'id="video-(\d+)".*?href="([^"]+)".*?title="([^"]+)".*?src="([^"]+)".*?<span>(\d+:\d+)</span>', re.DOTALL)
        items = [{'title': _clean(title), 'url': _abs(self, v_url), 'thumb': _abs(self, thumb), 'duration': dur}
                 for _vid, v_url, title, thumb, dur in pattern.findall(html)]
        return items, self.parse_next(html)


class PornoVegas(_KvsSite):
    id = 'pornovegas'
    name = 'Porno.Vegas'
    base = 'https://porno.vegas'
    menu = (('Legújabb videók', '/recent/'), ('Népszerű (ma)', '/viewed/today/'))
    categories_path = '/categories/'

    def search_url(self, query):
        return '%s/kereses/?s=%s' % (self.base, quote_plus(query.strip()))

    def parse_categories(self, html):
        pattern = re.compile(r'class="categLink"\s+href="([^"]+)"\s+title="([^"]+)".*?class="categMenu">([^<]+)<span>\((\d+)\)</span>', re.DOTALL)
        return [(_clean(text), _abs(self, path), count) for path, _title, text, count in pattern.findall(html)]

    def parse_videos(self, html, url):
        pattern = re.compile(r'<li id="video-(\d+)".*?href="([^"]+)".*?title="([^"]+)".*?src="([^"]+)"', re.DOTALL)
        items = [{'title': _clean(title), 'url': _abs(self, v_url), 'thumb': _abs(self, thumb), 'duration': ''}
                 for _vid, v_url, title, thumb in pattern.findall(html)]
        return items, self.parse_next(html)


class Porno1(Site):
    id = 'porno1'
    name = 'Porno1.hu'
    base = 'https://porno1.hu'
    menu = (('Legújabb videók', '/friss-porno/'), ('Legjobb szexvideók', '/legjobb-szexvideok/'))
    categories_path = '/kategoriak/'

    def search_url(self, query):
        return '%s/kereses/?q=%s' % (self.base, quote_plus(query.strip()))

    def parse_categories(self, html):
        out = []
        for item in _soup(html).find_all('a', class_='item'):
            href = item.get('href', '')
            if '/kategoriak/' not in href:
                continue
            title = item.find('strong', class_='title')
            count = item.find('div', class_='videos')
            out.append((title.text.strip() if title else 'Kategória', _abs(self, href), count.text.strip() if count else ''))
        return out

    def parse_videos(self, html, url):
        soup = _soup(html)
        items = []
        for item in soup.find_all('div', class_='item'):
            link = item.find('a')
            if not link or not link.get('href') or '/szexkepek/' in link['href']:
                continue
            dur = item.find('div', class_='duration')
            strong = item.find('strong')
            img = item.find('img')
            items.append({'title': _clean(link.get('title') or (strong.text if strong else 'Videó')),
                          'url': _abs(self, link['href']),
                          'thumb': _abs(self, (img.get('data-original') or img.get('src')) if img else ''),
                          'duration': dur.text.strip() if dur else ''})
        nxt = ''
        if items:
            li = soup.find('li', class_='next')
            if li and li.find('a'):
                candidate = _abs(self, li.find('a').get('href'))
                if candidate.rstrip('/') != url.rstrip('/'):
                    nxt = candidate
        return items, nxt

    def resolve(self, url):
        html = fetch(self, url, referer=self.base)
        if not html:
            return None
        soup = _soup(html)
        src = None
        video = soup.find('video')
        if video and video.find('source'):
            src = video.find('source').get('src')
        if not src:
            meta = soup.find('meta', itemprop='contentUrl')
            src = meta.get('content') if meta else None
        return _abs(self, src) if src else None


SITES = [SexTubeHu(), SzexTv(), NapiSzex(), IngyenPornoTv(), PornoVegas(), Porno1()]
BY_ID = {site.id: site for site in SITES}


# ----------------------------------------------------------------------------- Kodi-oldal

def _folder(handle, label, url, color=''):
    item = xbmcgui.ListItem(label='[COLOR %s]%s[/COLOR]' % (color, label) if color else label)
    item.setProperty('IsPlayable', 'false')
    xbmcplugin.addDirectoryItem(handle, url, item, True)


def show_menu(handle, url_fn, site_id):
    site = BY_ID[site_id]
    _folder(handle, '[B]KERESÉS[/B]', url_fn('adult_site', site=site.id, kind='search', n=searchmem.nonce()), 'FF66CC88')
    for label, path in site.menu:
        _folder(handle, label, url_fn('adult_site', site=site.id, kind='list', url=_abs(site, path)))
    if site.categories_path:
        _folder(handle, 'Kategóriák', url_fn('adult_site', site=site.id, kind='cats'), 'FFD9B15F')
    xbmcplugin.setContent(handle, 'files')
    xbmcplugin.endOfDirectory(handle)


def show_categories(handle, url_fn, site_id):
    site = BY_ID[site_id]
    html = fetch(site, site.base + site.categories_path, referer=site.base)
    for name, url, count in site.parse_categories(html or ''):
        label = '%s [COLOR FF8FA1B5](%s)[/COLOR]' % (name, count) if count else name
        _folder(handle, label, url_fn('adult_site', site=site.id, kind='list', url=url))
    xbmcplugin.setContent(handle, 'files')
    xbmcplugin.endOfDirectory(handle)


def show_list(handle, url_fn, site_id, url):
    site = BY_ID[site_id]
    html = fetch(site, url, referer=site.base)
    if html is None:
        xbmcgui.Dialog().notification(site.name, 'Az oldal nem érhető el.', xbmcgui.NOTIFICATION_WARNING, 3500)
        xbmcplugin.endOfDirectory(handle, succeeded=False)
        return
    items, next_url = site.parse_videos(html, url)
    for video in items:
        label = video['title']
        if video.get('duration'):
            label = '[COLOR FFD9B15F][%s][/COLOR] %s' % (video['duration'], label)
        item = xbmcgui.ListItem(label=label)
        art = {'thumb': video['thumb'], 'icon': video['thumb'], 'poster': video['thumb']} if video.get('thumb') else {}
        if art:
            item.setArt(art)
        try:
            item.getVideoInfoTag().setTitle(video['title'])
        except (AttributeError, TypeError):
            item.setInfo('video', {'title': video['title']})
        item.setProperty('IsPlayable', 'true')
        xbmcplugin.addDirectoryItem(handle, url_fn('adult_play', site=site.id, url=video['url']), item, False)
    if not items:
        xbmcgui.Dialog().notification(site.name, 'Nincs találat.', xbmcgui.NOTIFICATION_INFO, 3000)
    if next_url:
        _folder(handle, '[B]Következő oldal >>[/B]', url_fn('adult_site', site=site.id, kind='list', url=next_url), 'FF72D5C9')
    xbmcplugin.setContent(handle, 'videos')
    xbmcplugin.endOfDirectory(handle)


def search(handle, url_fn, site_id, n=None):
    site = BY_ID[site_id]
    query = searchmem.recall('adult_' + site_id, n)
    if not query:
        query = xbmcgui.Dialog().input('Keresés: %s' % site.name, type=xbmcgui.INPUT_ALPHANUM)
        if not query:
            xbmcplugin.endOfDirectory(handle, succeeded=False)
            return
        searchmem.remember('adult_' + site_id, n, query)
    show_list(handle, url_fn, site_id, site.search_url(query))


def play(handle, site_id, url):
    site = BY_ID[site_id]
    path = site.resolve(url)
    if not path:
        xbmcgui.Dialog().notification(site.name, 'A videó forrása nem található.', xbmcgui.NOTIFICATION_ERROR, 4000)
        xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem())
        return
    xbmcplugin.setResolvedUrl(handle, True, xbmcgui.ListItem(path=path))
