# -*- coding: utf-8 -*-
"""Visszajelzés a jobb felső sarokban a Kodi homokórája helyett.

Ha egy művelet 0,7 másodpercnél tovább tart, nem modális háttér-folyamatjelző jelenik meg
("Betöltés… N mp"). Nem jelenik meg, ha már van saját folyamatjelzője a műveletnek (BackgroundProgress,
ModalProgress, _TvProgress), vagy amíg modális ablak (billentyűzet, kérdés) van nyitva.
"""
import math
import threading
import time

import xbmc
import xbmcgui

DELAY = 0.7
_external = 0
_lock = threading.Lock()

HEADINGS = {
    'list': 'LISTA', 'genre_list': 'LISTA', 'genre_parts': 'LISTA', 'genre_menu': 'MŰFAJOK', 'home': 'FŐOLDAL',
    'film': 'FILMADATLAP', 'results': 'KERESÉS', 'search': 'KERESÉS', 'person': 'SZEMÉLY', 'people': 'SZEMÉLYEK',
    'providers': 'PLATFORMOK', 'tv': 'TV MŰSOR', 'tv_days': 'TV MŰSOR', 'adult_site': '18+',
}


def external_enter():
    global _external
    with _lock:
        _external += 1


def external_exit():
    global _external
    with _lock:
        _external = max(0, _external - 1)


def _modal_open():
    try:
        return xbmc.getCondVisibility('System.HasModalDialog')
    except Exception:  # noqa: BLE001
        return False


class busy(object):
    """with busy.busy('film'): ... – a törzs lefutásáig, késleltetve mutat folyamatjelzőt."""

    def __init__(self, action=''):
        self.heading = 'FLiX ViSiON · %s' % HEADINGS.get(action or '', 'BETÖLTÉS')
        self._stop = threading.Event()
        self._thread = None
        self._dialog = None

    def _run(self):
        started = time.time()
        if self._stop.wait(DELAY):
            return
        while not self._stop.is_set():
            elapsed = time.time() - started
            if _external > 0 or _modal_open():
                self._close_dialog()
            else:
                try:
                    if self._dialog is None:
                        self._dialog = xbmcgui.DialogProgressBG()
                        self._dialog.create(self.heading, 'Betöltés...')
                    pct = int(95 * (1 - math.exp(-elapsed / 6.0)))
                    self._dialog.update(pct, self.heading, 'Betöltés... %d mp' % int(elapsed))
                except Exception:  # noqa: BLE001
                    self._dialog = None
            if self._stop.wait(0.5):
                break
        self._close_dialog()

    def _close_dialog(self):
        if self._dialog is not None:
            try:
                self._dialog.close()
            except Exception:  # noqa: BLE001
                pass
            self._dialog = None

    def __enter__(self):
        self._thread = threading.Thread(target=self._run, name='flix-busy')
        self._thread.daemon = True
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2.0)
        self._close_dialog()
        return False
