"""Version the Mini App document URL, without changing the configured origin."""
from pathlib import Path
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

INDEX=Path(__file__).resolve().parent/'business_tools/web/index.html'


def app_version():
    try:html=INDEX.read_text(encoding='utf-8')
    except OSError:return 'current'
    match=re.search(r'name="nyan-build" content="([A-Za-z0-9_.-]+)"',html)
    if not match:match=re.search(r'/app\.js\?v=([A-Za-z0-9_.-]+)',html)
    return match[1] if match else 'current'


def mini_app_url(base, fragment=None, revision=None):
    if not base:return ''
    parsed=urlsplit(base.strip())
    query=[(k,v) for k,v in parse_qsl(parsed.query,keep_blank_values=True) if k!='app_version']
    query.append(('app_version',app_version() if revision is None else revision))
    return urlunsplit((parsed.scheme,parsed.netloc,parsed.path or '/',urlencode(query),
                      parsed.fragment if fragment is None else fragment.lstrip('#')))
