# -*- coding: utf-8 -*-
"""Gyenge eszköz mód (beállítás: low_end): kevesebb párhuzamos kérés, kevesebb részletes adatlap."""
from __future__ import absolute_import

try:
    import xbmcaddon
except ImportError:  # tesztek Kodi nélkül
    xbmcaddon = None


def enabled():
    try:
        return bool(xbmcaddon.Addon().getSettingBool('low_end'))
    except Exception:  # noqa: BLE001
        return False
