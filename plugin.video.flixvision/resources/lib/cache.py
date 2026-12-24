# -*- coding: utf-8 -*-
"""One small SQLite file instead of thousands of cache files.

* a single ``cache.db`` in the add-on profile (key -> zlib-compressed value, time stamps),
* a hard size budget (setting ``cache_max_mb``): expired rows go first, then the least recently used,
* pruning runs at most once an hour and VACUUM only after a bigger clean-up, so a weak device
  (Android box, Raspberry Pi) is not kept busy,
* legacy per-file caches from older versions are removed once.
"""
from __future__ import absolute_import

import glob
import json
import os
import sqlite3
import threading
import time
import zlib

DB_NAME = 'cache.db'
DEFAULT_MAX_MB = 16
MAX_AGE = 30 * 86400            # nothing lives longer than a month, whatever its caller's TTL
PRUNE_EVERY = 3600
LEGACY_PATTERNS = ('cache/*', 'host_cache_*.json', 'mozi_host_cache_*.json', 'source_queue_*.json',
                   'search_*.json', 'host_support.json', 'mozi_search_documents.json', 'movie_metadata.json')

_instances = {}
_instances_lock = threading.Lock()


def _now():
    return int(time.time())


class Cache(object):
    def __init__(self, directory, max_mb=DEFAULT_MAX_MB):
        self.directory = directory
        self.path = os.path.join(directory, DB_NAME)
        self.max_bytes = max(1, int(max_mb)) * 1024 * 1024
        self._lock = threading.RLock()
        self._db = None
        self._open()
        self._migrate_legacy()
        self.prune()

    # ---------------------------------------------------------------- setup
    def _open(self):
        try:
            os.makedirs(self.directory, exist_ok=True)
        except OSError:
            pass
        try:
            self._db = self._connect()
        except sqlite3.DatabaseError:       # corrupt file: the cache is disposable, start over
            try:
                os.remove(self.path)
            except OSError:
                pass
            self._db = self._connect()

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
        db.execute('PRAGMA journal_mode=MEMORY')
        db.execute('PRAGMA synchronous=OFF')
        db.execute('CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v BLOB NOT NULL, '
                   'created INTEGER NOT NULL, used INTEGER NOT NULL, size INTEGER NOT NULL)')
        db.execute('CREATE INDEX IF NOT EXISTS kv_used ON kv(used)')
        db.execute('CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)')
        db.commit()
        return db

    def _meta(self, key, default=None):
        row = self._db.execute('SELECT v FROM meta WHERE k=?', (key,)).fetchone()
        return row[0] if row else default

    def _set_meta(self, key, value):
        self._db.execute('INSERT OR REPLACE INTO meta(k, v) VALUES (?, ?)', (key, str(value)))
        self._db.commit()

    def _migrate_legacy(self):
        with self._lock:
            try:
                if self._meta('legacy_cleaned') == '1':
                    return
                for pattern in LEGACY_PATTERNS:
                    for path in glob.glob(os.path.join(self.directory, pattern)):
                        try:
                            if os.path.isfile(path):
                                os.remove(path)
                        except OSError:
                            pass
                self._set_meta('legacy_cleaned', '1')
            except sqlite3.Error:
                pass

    # ------------------------------------------------------------------ api
    def get_bytes(self, key, ttl=None):
        """Raw value, or None when missing / older than ttl seconds."""
        with self._lock:
            try:
                row = self._db.execute('SELECT v, created FROM kv WHERE k=?', (key,)).fetchone()
                if row is None:
                    return None
                age = _now() - row[1]
                if age > MAX_AGE or (ttl is not None and age >= ttl):
                    self._db.execute('DELETE FROM kv WHERE k=?', (key,))
                    self._db.commit()
                    return None
                self._db.execute('UPDATE kv SET used=? WHERE k=?', (_now(), key))
                self._db.commit()
                return zlib.decompress(row[0])
            except (sqlite3.Error, zlib.error):
                return None

    def set_bytes(self, key, data):
        packed = zlib.compress(data, 6)
        with self._lock:
            try:
                now = _now()
                self._db.execute('INSERT OR REPLACE INTO kv(k, v, created, used, size) VALUES (?,?,?,?,?)',
                                 (key, packed, now, now, len(packed)))
                self._db.commit()
            except sqlite3.Error:
                pass

    def get_text(self, key, ttl=None):
        data = self.get_bytes(key, ttl)
        return data.decode('utf-8') if data is not None else None

    def set_text(self, key, text):
        self.set_bytes(key, text.encode('utf-8'))

    def get_json(self, key, ttl=None, default=None):
        text = self.get_text(key, ttl)
        if text is None:
            return default
        try:
            return json.loads(text)
        except ValueError:
            return default

    def set_json(self, key, value):
        self.set_text(key, json.dumps(value, ensure_ascii=False))

    def delete(self, key):
        with self._lock:
            try:
                self._db.execute('DELETE FROM kv WHERE k=?', (key,))
                self._db.commit()
            except sqlite3.Error:
                pass

    def clear(self):
        """Remove every cached row; returns how many there were."""
        with self._lock:
            try:
                count = self._db.execute('SELECT COUNT(*) FROM kv').fetchone()[0]
                self._db.execute('DELETE FROM kv')
                self._db.commit()
                self._db.execute('VACUUM')
                return count
            except sqlite3.Error:
                return 0

    def stats(self):
        with self._lock:
            try:
                count, size = self._db.execute('SELECT COUNT(*), COALESCE(SUM(size), 0) FROM kv').fetchone()
                return count, size
            except sqlite3.Error:
                return 0, 0

    def prune(self, force=False):
        """Drop expired rows, then least-recently-used rows until the budget is met."""
        with self._lock:
            try:
                last = float(self._meta('last_prune', '0') or 0)
                if not force and _now() - last < PRUNE_EVERY:
                    return
                removed = self._db.execute('DELETE FROM kv WHERE created < ?', (_now() - MAX_AGE,)).rowcount
                size = self._db.execute('SELECT COALESCE(SUM(size), 0) FROM kv').fetchone()[0]
                if size > self.max_bytes:
                    target = int(self.max_bytes * 0.8)          # leave head-room, avoid pruning every call
                    for key, row_size in self._db.execute('SELECT k, size FROM kv ORDER BY used ASC').fetchall():
                        if size <= target:
                            break
                        self._db.execute('DELETE FROM kv WHERE k=?', (key,))
                        size -= row_size
                        removed += 1
                self._db.commit()
                self._set_meta('last_prune', _now())
                if removed > 50 or (os.path.exists(self.path) and os.path.getsize(self.path) > 2 * self.max_bytes):
                    self._db.execute('VACUUM')
            except (sqlite3.Error, OSError):
                pass


def get_cache(directory, max_mb=None):
    """Process-wide Cache for a profile directory (None when it cannot be opened)."""
    directory = os.path.abspath(directory)
    with _instances_lock:
        cache = _instances.get(directory)
        if cache is None:
            if max_mb is None:
                max_mb = _configured_max_mb()
            try:
                cache = Cache(directory, max_mb)
            except (sqlite3.Error, OSError):
                return None
            _instances[directory] = cache
        return cache


def _configured_max_mb():
    try:
        import xbmcaddon
        return max(1, int(xbmcaddon.Addon().getSettingInt('cache_max_mb') or DEFAULT_MAX_MB))
    except Exception:  # noqa: BLE001 - outside Kodi or setting missing
        return DEFAULT_MAX_MB
