import sys
import time
import requests
import re
import urllib.parse
from datetime import datetime
import xbmc
import xbmcgui
import xbmcplugin
import xbmcaddon

HANDLE = int(sys.argv[1])

def log(msg, level=xbmc.LOGINFO):
    xbmc.log(f"[LIVEONSAT] {msg}", level)

def get_html(url):
    """Visszaad: (html, hibaüzenet). Siker esetén a hibaüzenet üres."""
    cookies = {'ljtz': 'Europe/Budapest', 'ljoffset': '3600'}
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36'}
    error = "Ismeretlen hiba"
    for attempt in range(1, 4):
        # Szerver kímélése: minden próbálkozás előtt egyre hosszabb várakozás
        time.sleep(0.5 if attempt == 1 else attempt * 2)
        try:
            r = requests.get(url, headers=headers, cookies=cookies, timeout=(15, 30))
            r.encoding = 'utf-8'
            log(f"{attempt}. próba: HTTP {r.status_code}, {len(r.text)} karakter")
            if r.status_code == 200:
                if 'data-timestamp' in r.text:
                    return r.text, ""
                return "", "Az oldal betöltött, de nincs benne műsorlista"
            error = f"HTTP {r.status_code}"
            if r.status_code in (401, 403, 429):
                # A szerver elutasított: nem próbálkozunk tovább
                error += " - a szerver elutasította a kérést"
                break
        except requests.exceptions.SSLError as e:
            error = "SSL hiba"
            log(f"{attempt}. próba: {error}: {e}", xbmc.LOGERROR)
            break
        except requests.exceptions.Timeout as e:
            error = "Időtúllépés"
            log(f"{attempt}. próba: {error}: {e}", xbmc.LOGERROR)
        except requests.exceptions.RequestException as e:
            error = f"Kapcsolódási hiba ({type(e).__name__})"
            log(f"{attempt}. próba: {error}: {e}", xbmc.LOGERROR)
    log(f"Sikertelen letöltés: {error}", xbmc.LOGERROR)
    return "", error

def super_clean(text):
    if not text: return ""
    t = text.replace('&ndash;', '-').replace('&nbsp;', ' ').replace('&deg;', '°').replace('&quot;', '"')
    t = re.sub(r'<[^>]*>', ' ', t)
    return " ".join(t.split()).strip()

def list_matches():
    xbmcplugin.setContent(HANDLE, 'files')
    html, error = get_html("https://liveonsat.com/2day.php")
    if error:
        xbmcgui.Dialog().ok("LiveOnSat", f"Nem sikerült betölteni a műsort.\n{error}")
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        return

    current_unix = int(time.time())
    blocks = re.split(r'background-color:#ffd379', html)
    shown = past = 0
    
    for i in range(1, len(blocks)):
        curr_part = blocks[i]
        ts_m = re.search(r'data-timestamp="(\d+)"', curr_part)
        time_text_m = re.findall(r'ST:\s*(\d{2}:\d{2})', curr_part)
        
        if not ts_m or not time_text_m: continue
        
        match_unix = int(ts_m.group(1))
        match_time_str = time_text_m[0]

        if current_unix > (match_unix + 135 * 60):
            past += 1
            continue
        if match_unix > (current_unix + 86400): continue

        team_m = re.search(r'^[^>]*>(.*?)</div>', curr_part, re.DOTALL)
        if not team_m: continue
        teams = super_clean(team_m.group(1))
        if not teams or "LiveOnSat" in teams: continue

        channels_data = []
        chan_matches = re.findall(r'overlib\(\'(.*?)\',CAPTION,\s*\'(.*?)\'', curr_part, re.DOTALL)
        
        for ovl_raw, name_raw in chan_matches:
            c_name = super_clean(name_raw).split(' - ')[0].strip()
            ovl = ovl_raw.replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"')
            rows = re.split(r'<br/?>|</tr>', ovl)
            cleaned_rows = []
            for r in rows:
                cleaned = super_clean(r)
                for word in ['pos', 'satellite', 'freq', 'symbol', 'encryption']:
                    cleaned = re.sub(word, '', cleaned, flags=re.IGNORECASE).strip()
                if cleaned and len(cleaned) > 5 and cleaned not in cleaned_rows:
                    cleaned_rows.append(cleaned)
            
            if c_name and cleaned_rows:
                tech_str = "§§§".join(cleaned_rows)
                channels_data.append(f"{c_name}:::{tech_str}")

        if channels_data:
            live_tag = ""
            if match_unix <= current_unix <= (match_unix + 125 * 60):
                live_tag = "[COLOR red][ LIVE ][/COLOR] "
            
            title = f"{live_tag}[COLOR white]{match_time_str}[/COLOR] - [B]{teams}[/B]"
            encoded_data = urllib.parse.quote("|||".join(channels_data))
            u = f"{sys.argv[0]}?mode=chans&data={encoded_data}"
            xbmcplugin.addDirectoryItem(HANDLE, url=u, listitem=xbmcgui.ListItem(label=title), isFolder=True)
            shown += 1

    clock = datetime.now().strftime('%Y-%m-%d %H:%M')
    log(f"Meccsek: {len(blocks) - 1}, megjelenítve: {shown}, lement: {past}, készülék órája: {clock}")
    if not shown:
        if past:
            msg = f"Mára nincs több meccs (a készülék órája: {clock})"
        else:
            msg = f"Nem található megjeleníthető meccs (a készülék órája: {clock})"
        xbmcplugin.addDirectoryItem(HANDLE, url="", listitem=xbmcgui.ListItem(label=msg), isFolder=False)

    xbmcplugin.endOfDirectory(HANDLE)

def list_channels(data_str):
    try:
        ADDON = xbmcaddon.Addon()
        hide_streams = ADDON.getSettingBool('hide_streams')
        only_fta = ADDON.getSettingBool('only_fta')
    except:
        hide_streams, only_fta = False, False

    xbmcplugin.setContent(HANDLE, 'videos')
    decoded_data = urllib.parse.unquote(data_str)
    
    processed_list = []
    blacklist = ['0', 'liveonsat.com', 'liveonsat', 'advertisement', 'tablepad', 'none']
    
    # JAVÍTOTT REGEX MINTÁK
    IPTV_PATTERN = r'(?<!\d)0\.0°(?![EWew])'
    FTA_PATTERN = r'(?i)free to air|\bfta\b'
    HD_PATTERN = r'(?i)\bhd\b'
    # Kombinált minta, a (?i) az elején, csoportosítva a Regex101 hibák elkerülésére
    CLEANUP_PATTERN = r'(?i)(?:' + IPTV_PATTERN + r'|0\.000|\b0\b|- \(0/0\)|\d{5}\s*[VHvhLRlr]|liveonsat(?:\.com)?)'

    for item in decoded_data.split('|||'):
        if ':::' in item:
            name, tech_bundle = item.split(':::', 1)
            name = name.strip()
            if name.lower() in blacklist or len(name) < 2: continue
                
            tech_lines = [line.strip() for line in tech_bundle.split('§§§') if line.strip()]
            if not tech_lines or (len(tech_lines) == 1 and tech_lines[0] == '0'): continue
            
            is_fta = any(re.search(FTA_PATTERN, l) for l in tech_lines) or re.search(FTA_PATTERN, name)
            is_online = any(re.search(IPTV_PATTERN, l) for l in tech_lines)

            if (only_fta and not is_fta) or (hide_streams and is_online): continue

            priority = 1 if is_fta else (3 if is_online else 2)
            clean_name = re.sub(FTA_PATTERN, '', name).replace('()', '').strip()

            processed_list.append({
                'priority': priority, 'name': clean_name, 'tech': tech_lines, 
                'is_fta': is_fta, 'is_online': is_online
            })

    processed_list.sort(key=lambda x: x['priority'])

    for ch in processed_list:
        prefix = "[COLOR gold]★[/COLOR]" if ch['is_fta'] else ("[COLOR cyan]★[/COLOR]" if ch['is_online'] else "[COLOR lime]★[/COLOR]")
        name_color = "gray" if ch['is_online'] else "white"
        label = f"{prefix} [COLOR {name_color}][B]{ch['name']}[/B][/COLOR]"

        if ch['is_online']:
            for t in ch['tech']:
                if re.search(IPTV_PATTERN, t):
                    info = re.sub(CLEANUP_PATTERN, '', t).strip()
                    info = re.sub(HD_PATTERN, '[COLOR skyblue]HD[/COLOR]', info)
                    info = info.lstrip('* :').rstrip(' ,-()').strip()
                    label += f" [COLOR cyan][ IPTV: {info} ][/COLOR]" if info else " [COLOR cyan][ STREAM ][/COLOR]"
                    break

        list_item = xbmcgui.ListItem(label=label)
        clean_search = ch['name'].split('(')[0].strip()
        search_url = f"plugin://plugin.video.searcher/?q={urllib.parse.quote(clean_search)}"
        
        list_item.addContextMenuItems([
            ('Csatorna keresése (Mapping)', f'RunPlugin({search_url})'),
            ('Műsorinformáció', 'Action(Info)')
        ])
        list_item.setProperty('IsPlayable', 'false')
        xbmcplugin.addDirectoryItem(HANDLE, url="", listitem=list_item, isFolder=False)
        
        if not ch['is_online']:
            for t_line in ch['tech']:
                l_lab = re.sub(r'(\d+\.\d°[EWew])', r'[COLOR dodgerblue][B]\1[/B][/COLOR]', t_line)
                l_lab = re.sub(r'(\d{2,5}(?:\.\d{3})?)\s*([VHvhLRlr])', r'[COLOR white]\1[/COLOR] [COLOR orange][B]\2[/B][/COLOR]', l_lab)
                l_lab = re.sub(r'(\d{4,5})\s*-\s*(\d/\d)', r'[COLOR springgreen]\1[/COLOR] [COLOR gray](\2)[/COLOR]', l_lab)
                l_lab = re.sub(HD_PATTERN, r'[COLOR skyblue][B]HD[/B][/COLOR]', l_lab)
                l_lab = re.sub(r'(?i)liveonsat(?:\.com)?', '', l_lab)
                
                if re.search(FTA_PATTERN, t_line):
                    l_lab = re.sub(FTA_PATTERN, '', l_lab).strip()
                    l_lab += " [COLOR gold][B][ KÓDOLATLAN ][/B][/COLOR]"
                
                if "geo" in t_line.lower(): l_lab += " [COLOR red]⚠ [B]GEO[/B][/COLOR]"

                l_lab = l_lab.replace('()', '').rstrip(' ,-()').strip()
                if l_lab:
                    sub_item = xbmcgui.ListItem(label=f"    [COLOR gray]►[/COLOR] {l_lab}")
                    sub_item.setProperty('IsPlayable', 'false')
                    xbmcplugin.addDirectoryItem(HANDLE, url="", listitem=sub_item, isFolder=False)
                
    xbmcplugin.endOfDirectory(HANDLE)

if __name__ == '__main__':
    p = dict(urllib.parse.parse_qsl(sys.argv[2][1:]))
    if p.get('mode') == 'chans':
        list_channels(p.get('data', ''))
    else:
        list_matches()