"""Public host names and URL helpers for landing, web app and Mini App."""
import os
from urllib.parse import urlsplit

WEB_HOST = 'web.nyaaa.moe'
LANDING_HOSTS = frozenset({'nyaaa.moe', 'www.nyaaa.moe'})
WWW_HOST = 'www.nyaaa.moe'
STATS_HOST = 'stats.nyaaa.moe'


def normalize_host(raw):
    value = str(raw or '').strip().lower().rstrip('.')
    if not value:
        return ''
    try:
        return (urlsplit('//' + value).hostname or '').lower().rstrip('.')
    except ValueError:
        return ''


def mini_app_url():
    return os.getenv('WEBAPP_URL', '').strip().rstrip('/')


def _split(url):
    return urlsplit(url or '')


def web_url():
    explicit = os.getenv('WEB_URL', '').strip().rstrip('/')
    if explicit:
        return explicit
    base = mini_app_url()
    if not base:
        return 'https://web.nyaaa.moe'
    parsed = _split(base)
    host = (parsed.hostname or '').lower()
    if host.startswith('stats.'):
        replacement = 'web.' + host[len('stats.'):]
        return parsed._replace(netloc=replacement + (f':{parsed.port}' if parsed.port else '')).geturl().rstrip('/')
    return base + '/app'


def public_site_url():
    explicit = os.getenv('PUBLIC_SITE_URL', '').strip().rstrip('/')
    return explicit or 'https://nyaaa.moe'


def _link(base, path):
    path = str(path or '').lstrip('/')
    if not base:
        return '/' + path if path else ''
    if not path:
        return base
    return base + '/' + path


def web_link(path=''):
    return _link(web_url(), path)


def site_link(path=''):
    return _link(public_site_url(), path)


def is_web_host(host):
    return normalize_host(host) == WEB_HOST


def is_landing_host(host):
    return normalize_host(host) in LANDING_HOSTS


def is_www_host(host):
    return normalize_host(host) == WWW_HOST


def is_stats_host(host):
    return normalize_host(host) == STATS_HOST
