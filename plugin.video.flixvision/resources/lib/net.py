# -*- coding: utf-8 -*-
"""Small, dependency-free public HTTP helpers for source adapters."""
from __future__ import absolute_import

import json
import re
from html import unescape
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from .perf import timed

UA = 'Mozilla/5.0 (Kodi; plugin.video.mafab/0.2.0) AppleWebKit/537.36'
CHALLENGE_MARKERS = (
    'cf-chl-captcha-container', 'cf-chl-widget', 'Just a moment...',
    'Attention Required! | Cloudflare', 'Enable JavaScript and cookies to continue'
)


class SourceUnavailable(Exception):
    """Raised when an adapter source is offline, blocked, or changed."""


class _AllowedRedirectHandler(HTTPRedirectHandler):
    """Follow redirects only when the destination host is explicitly allowed."""

    def __init__(self, allowed_hosts):
        super(_AllowedRedirectHandler, self).__init__()
        self.allowed_hosts = {str(host).lower().rstrip('.') for host in allowed_hosts or ()}

    def redirect_request(self, request, fp, code, message, headers, newurl):
        parsed = urlparse(newurl)
        host = (parsed.hostname or '').lower().rstrip('.')
        if parsed.scheme != 'https' or host not in self.allowed_hosts:
            raise SourceUnavailable('Cross-host or non-HTTP redirect blocked')
        return super(_AllowedRedirectHandler, self).redirect_request(
            request, fp, code, message, headers, newurl
        )


def _open(request, timeout, allowed_redirect_hosts=None):
    if allowed_redirect_hosts is None:
        return urlopen(request, timeout=timeout)
    opener = build_opener(_AllowedRedirectHandler(allowed_redirect_hosts))
    return opener.open(request, timeout=timeout)


def get(url, headers=None, timeout=15, allowed_redirect_hosts=None, encoding='utf-8'):
    request_headers = {'User-Agent': UA, 'Accept': 'text/html,application/json;q=0.9,*/*;q=0.8', 'Accept-Language': 'hu-HU,hu;q=0.9,en;q=0.7'}
    if headers:
        request_headers.update(headers)
    request = Request(url, headers=request_headers)
    try:
        with timed('GET %s' % url[:90]):
            with _open(request, timeout, allowed_redirect_hosts) as response:
                body = response.read().decode(encoding, 'replace')
                final_url = response.geturl()
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        headers = getattr(exc, 'headers', None)
        if headers is not None and str(headers.get('cf-mitigated', '')).lower() == 'challenge':
            raise SourceUnavailable('Cloudflare verification returned (HTTP %s); not bypassed' % getattr(exc, 'code', ''))
        raise SourceUnavailable(str(exc))
    if any(marker.lower() in body.lower() for marker in CHALLENGE_MARKERS):
        raise SourceUnavailable('Cloudflare verification returned; not bypassed')
    return body, final_url


def post_form(url, data, headers=None, timeout=15, allowed_redirect_hosts=None):
    """POST URL-encoded form data, optionally refusing redirects off an allowlist."""
    request_headers = {
        'User-Agent': UA,
        'Accept': 'text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8',
        'Accept-Language': 'hu-HU,hu;q=0.9,en;q=0.7',
        'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
    }
    if headers:
        request_headers.update(headers)
    request = Request(url, data=urlencode(data).encode('utf-8'), headers=request_headers)
    try:
        with timed('POST form %s' % url[:90]):
            with _open(request, timeout, allowed_redirect_hosts) as response:
                body = response.read().decode('utf-8', 'replace')
                final_url = response.geturl()
    except (HTTPError, URLError, TimeoutError, OSError, SourceUnavailable) as exc:
        raise SourceUnavailable(str(exc))
    if any(marker.lower() in body.lower() for marker in CHALLENGE_MARKERS):
        raise SourceUnavailable('Verification returned; not bypassed')
    return body, final_url


def get_final_url(url, headers=None, timeout=8):
    """Follow ordinary HTTP redirects and return the final response URL without reading its body."""
    request_headers = {
        'User-Agent': UA,
        'Accept': 'text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8',
        'Accept-Language': 'hu-HU,hu;q=0.9,en;q=0.7',
    }
    if headers:
        request_headers.update(headers)
    request = Request(url, headers=request_headers)
    try:
        with timed('GET redirect %s' % url[:90]):
            with urlopen(request, timeout=timeout) as response:
                final_url = response.geturl()
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        raise SourceUnavailable(str(exc))
    if not final_url:
        raise SourceUnavailable('Redirect target was not returned')
    return final_url


def get_json(url, headers=None, timeout=15):
    body, final_url = get(url, headers=headers, timeout=timeout)
    try:
        return json.loads(body), final_url
    except (ValueError, TypeError) as exc:
        raise SourceUnavailable('Invalid JSON response: %s' % exc)


def post_json(url, data, headers=None, timeout=10):
    request_headers = {
        'User-Agent': UA,
        'Accept': 'application/json, text/javascript, */*; q=0.01',
        'Accept-Language': 'hu-HU,hu;q=0.9,en;q=0.7',
        'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
        'X-Requested-With': 'XMLHttpRequest'
    }
    if headers:
        request_headers.update(headers)
    request = Request(url, data=urlencode(data).encode('utf-8'), headers=request_headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read().decode('utf-8', 'replace')
            final_url = response.geturl()
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        raise SourceUnavailable(str(exc))
    if any(marker.lower() in body.lower() for marker in CHALLENGE_MARKERS):
        raise SourceUnavailable('Verification returned; not bypassed')
    try:
        return json.loads(body), final_url
    except (ValueError, TypeError) as exc:
        raise SourceUnavailable('Invalid JSON response: %s' % exc)


def text_only(value):
    value = re.sub(r'<script\b.*?</script\s*>|<style\b.*?</style\s*>', ' ', value or '', flags=re.I | re.S)
    value = re.sub(r'<[^>]+>', ' ', value)
    return re.sub(r'\s+', ' ', unescape(value)).strip()


def query_url(base, **params):
    return base + ('&' if '?' in base else '?') + urlencode(params)
