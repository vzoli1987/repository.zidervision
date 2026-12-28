# -*- coding: utf-8 -*-
"""Lusta importok: a nagy modulok (requests, bs4, resolveurl) csak az első használatkor töltődnek be.

A gyenge eszközökön ezek betöltése több másodperc, és a Kodi a bővítményt minden híváskor újraindítja,
ezért a menük így már nem fizetik meg az árát."""
from __future__ import absolute_import

import importlib
import importlib.util


class _LazyModule(object):
    def __init__(self, name):
        self.__dict__['_name'] = name
        self.__dict__['_module'] = None

    def _load(self):
        if self.__dict__['_module'] is None:
            try:
                self.__dict__['_module'] = importlib.import_module(self._name)
            except ImportError:
                self.__dict__['_module'] = False
        return self.__dict__['_module']

    def __getattr__(self, attr):
        module = self._load()
        if not module:
            raise AttributeError('%s nincs telepítve' % self._name)
        return getattr(module, attr)

    def __bool__(self):
        module = self.__dict__['_module']
        if module is not None:
            return bool(module)
        try:
            return importlib.util.find_spec(self._name) is not None
        except (ImportError, ValueError):
            return False

    __nonzero__ = __bool__


requests = _LazyModule('requests')
resolveurl = _LazyModule('resolveurl')


def BeautifulSoup(*args, **kwargs):
    from bs4 import BeautifulSoup as _BeautifulSoup
    return _BeautifulSoup(*args, **kwargs)
