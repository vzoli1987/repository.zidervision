# -*- coding: utf-8 -*-
"""Android: a Letöltések mappába tett flix_update.zip magától kicsomagolható (adb push-sal küldött frissítés).

Biztonság: a kicsomagolás csak a felhasználó jóváhagyása után történik (a TV-n megjelenő kérdésre), és csak
akkor, ha a zip a saját bővítmény (azonos azonosító) fájljait tartalmazza; a zipen kívüli útvonalat nem ír.
"""
import json
import os
import shutil
import time
import xml.etree.ElementTree as ET
import zipfile

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo('id')
_HANDLED = set()      # már kezelt (útvonal, módosítási idő): ha a zip nem törölhető, ne kérdezzen újra
CANDIDATES = ('/sdcard/Download/flix_update.zip', '/storage/emulated/0/Download/flix_update.zip')


def log(message, level=xbmc.LOGINFO):
    xbmc.log('[%s updater] %s' % (ADDON_ID, message), level)


def _zip_version(path):
    with zipfile.ZipFile(path) as archive:
        try:
            root = ET.fromstring(archive.read('%s/addon.xml' % ADDON_ID))
        except (KeyError, ET.ParseError):
            return None
    if root.get('id') != ADDON_ID:
        return None
    return root.get('version')


def _extract(path, target):
    count = 0
    prefix = ADDON_ID + '/'
    base = os.path.realpath(target)
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            name = info.filename
            if not name.startswith(prefix) or name.endswith('/') or '..' in name.split('/'):
                continue
            dest = os.path.realpath(os.path.join(base, name[len(prefix):]))
            if not dest.startswith(base + os.sep):
                continue
            folder = os.path.dirname(dest)
            if not os.path.isdir(folder):
                os.makedirs(folder)
            with archive.open(info) as src, open(dest, 'wb') as out:
                out.write(src.read())
            count += 1
    return count


def check():
    path = next((p for p in CANDIDATES if os.path.isfile(p)), None)
    if not path:
        return
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return
    if key in _HANDLED:
        return
    if time.time() - key[1] < 10:
        return  # még íródik (adb push): a következő körben olvassa
    _HANDLED.add(key)
    try:
        new_version = _zip_version(path)
    except (zipfile.BadZipFile, OSError) as exc:
        log('hibás frissítő zip (nem nevezi át, újrapróbálja, ha változik): %s' % exc, xbmc.LOGWARNING)
        return
    current = ADDON.getAddonInfo('version')
    if not new_version or new_version == current:
        # nem a mi csomagunk, vagy ugyanaz a verzió: kérdés nélkül félreteszi, hogy ne ismétlődjön
        try:
            os.replace(path, path + '.skipped')
        except OSError:
            pass
        return
    if not xbmcgui.Dialog().yesno('FLiX ViSiON frissítés',
                                  'A Letöltések mappában frissítés van: %s (most: %s).\nTelepítsem?' % (new_version, current)):
        try:
            os.replace(path, path + '.declined')
        except OSError:
            pass
        return
    try:
        count = _extract(path, xbmcvfs.translatePath(ADDON.getAddonInfo('path')))
    except Exception as exc:  # noqa: BLE001
        log('kicsomagolási hiba: %s' % exc, xbmc.LOGERROR)
        xbmcgui.Dialog().notification('FLiX ViSiON', 'A frissítés nem sikerült: %s' % str(exc)[:80],
                                      xbmcgui.NOTIFICATION_ERROR, 6000)
        return
    try:
        os.remove(path)
    except OSError:
        log('a frissítő zip nem törölhető (a következő indításkor ugyanazt a verziót kihagyja)', xbmc.LOGWARNING)
    xbmc.executebuiltin('UpdateLocalAddons')
    log('frissítve: %s -> %s (%d fájl)' % (current, new_version, count))
    if xbmcgui.Dialog().yesno('FLiX ViSiON', 'Frissítve: %s (%d fájl).\nKilépjek most a Kodiból? (utána indítsd újra)' % (new_version, count)):
        xbmc.executebuiltin('Quit')



BUNDLED_ID = 'program.lowramcleaner'


def _bundled_sync():
    """A FLiX mellé csomagolt Kodi Takarító (program.lowramcleaner) telepítése/frissítése jóváhagyással."""
    src = os.path.join(xbmcvfs.translatePath(ADDON.getAddonInfo('path')), 'resources', 'bundled', BUNDLED_ID)
    if not os.path.isfile(os.path.join(src, 'addon.xml')):
        return
    new = ET.parse(os.path.join(src, 'addon.xml')).getroot().get('version')
    addons_dir = os.path.dirname(os.path.normpath(xbmcvfs.translatePath(ADDON.getAddonInfo('path'))))
    dest = os.path.join(addons_dir, BUNDLED_ID)
    old = None
    if os.path.isfile(os.path.join(dest, 'addon.xml')):
        try:
            old = ET.parse(os.path.join(dest, 'addon.xml')).getroot().get('version')
        except ET.ParseError:
            old = None
    if old == new:
        return
    marker = os.path.join(xbmcvfs.translatePath(ADDON.getAddonInfo('profile')), 'bundled_declined_%s' % new)
    if os.path.exists(marker):
        return
    text = ('A Kodi Takarító %s telepíthető (most: %s).\nÚj: memóriafigyelő, grafikon, FLiX Gyenge eszköz mód automatika.\nTelepítsem?'
            % (new, old or 'nincs telepítve'))
    if not xbmcgui.Dialog().yesno('Kodi Takarító', text):
        try:
            os.makedirs(os.path.dirname(marker), exist_ok=True)
            open(marker, 'w').close()
        except OSError:
            pass
        return
    shutil.copytree(src, dest, dirs_exist_ok=True)
    xbmc.executebuiltin('UpdateLocalAddons')
    xbmc.Monitor().waitForAbort(3)
    xbmc.executeJSONRPC(json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'Addons.SetAddonEnabled',
                                    'params': {'addonid': BUNDLED_ID, 'enabled': True}}))
    log('Kodi Takarító %s telepítve (előző: %s)' % (new, old))
    xbmcgui.Dialog().notification('Kodi Takarító', '%s telepítve' % new, xbmcgui.NOTIFICATION_INFO, 5000)


def run():
    if not xbmc.getCondVisibility('System.Platform.Android'):
        return
    monitor = xbmc.Monitor()
    if not monitor.waitForAbort(25):
        try:
            _bundled_sync()
        except Exception as exc:  # noqa: BLE001
            log('Kodi Takarító telepítési hiba: %s' % exc, xbmc.LOGWARNING)
    while not monitor.abortRequested():
        try:
            check()
        except Exception as exc:  # noqa: BLE001 - a szolgáltatás sose álljon le hibától
            log('ellenőrzési hiba: %s' % exc, xbmc.LOGWARNING)
        if monitor.waitForAbort(15):
            break


if __name__ == '__main__':
    run()
