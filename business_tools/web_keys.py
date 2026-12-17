"""Typed aiohttp RequestKey definitions avoiding NotAppKeyWarning."""
from aiohttp import web

ACTOR_KEY = web.RequestKey('actor', int)
OWNER_KEY = web.RequestKey('owner', int)
REQUIRED_PRO_KEY = web.RequestKey('required_pro', bool)
CACHE_VARIANT_KEY = web.RequestKey('cache_variant', object)
AUTH_METHOD_KEY = web.RequestKey('auth_method', str)
