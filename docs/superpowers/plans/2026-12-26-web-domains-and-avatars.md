# Web domains, URL config and avatars — Implementation Plan (Part A: backend foundations)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the backend host-aware (`nyaaa.moe` landing, `web.nyaaa.moe` new SPA, `stats.nyaaa.moe` Mini App), route browser-facing URLs through `WEB_URL`/`PUBLIC_SITE_URL`, and add the fast batch-avatar API with a clean legacy loading indicator.

**Architecture:** Additive changes only: a tiny `site_urls.py` module owns host/URL decisions; `business_tools/webapp.py` dispatches by `Host` while keeping the legacy handlers for `stats.nyaaa.moe`; avatars get a status endpoint (`GET /api/avatars/status`) and versioned `<img>` caching on the existing image endpoint; nginx template gets three server blocks. The React app itself is built in Part B (`2026-12-26-web-workspace-react.md`).

**Tech Stack:** Python 3 / aiohttp / sqlite (existing), `unittest` (`aiohttp.test_utils.TestClient`), nginx config text tests.

**Spec:** `docs/superpowers/specs/2026-12-26-web-workspace-redesign-design.md`

## Global Constraints

- Keep all existing JSON API contracts and Mini App behavior on `stats.nyaaa.moe` unchanged.
- Browser session cookie stays host-only (`nyan_session`, HttpOnly, SameSite=Lax); never widen to `.nyaaa.moe`.
- `WEBAPP_URL` stays `https://stats.nyaaa.moe` for Mini App buttons; new env: `WEB_URL` (default `https://web.nyaaa.moe`), `PUBLIC_SITE_URL` (default `https://nyaaa.moe`).
- Test command (repo root, PowerShell): `.\.venv\Scripts\python.exe -B -W error::SyntaxWarning -m unittest discover -s tests`. New test files must follow existing unittest style (`unittest.IsolatedAsyncioTestCase` for aiohttp).
- Hosts: `nyaaa.moe`, `www.nyaaa.moe`, `web.nyaaa.moe`, `stats.nyaaa.moe`. Host comparison is case-insensitive and ignores a `:port`.
- Avatar status batch ≤ 100 chat ids; rate limit group `avatar_status` = 120 requests / 60 s / owner; image responses must never be cached by shared caches.
- Code comments and UI copy: Russian UI text, English code identifiers. Commits per task.

## Review Focus

- Requests with `Host` header carrying port (`web.nyaaa.moe:443`) or uppercase (`WEB.NYAAA.MOE`) — routing must normalize instead of falling back to legacy/Mini App or breaking redirects.
- `www.nyaaa.moe` must 301 to apex before any content/redirect logic; `/api/*` on apex/www must not be handled as page redirects silently (API host remains stats/web; a 301 of `/api/*` on www is acceptable only to apex).
- Open redirects / protocol-relative `next` (`//evil`, `\\evil`, absolute URLs) on apex `/login?next=…` and web login — must never leave `WEB_URL`/`PUBLIC_SITE_URL`.
- Client-supplied `Host`/`X-Forwarded-Host` must not change webhook/return URLs built server-side from env helpers.
- Avatar status endpoint must enforce ownership for every chat id and alternate account (unknown/foreign chats never leak existence or photos) and must return `Cache-Control: no-store` despite living under `/api/avatars/`.

---

### Task 1: URL config helpers (`site_urls.py`)

**Files:**
- Create: `site_urls.py`
- Test: `tests/test_site_urls.py`

**Interfaces:**
- Consumes: env vars `WEBAPP_URL`, `WEB_URL`, `PUBLIC_SITE_URL`.
- Produces:
  - `normalize_host(raw: str) -> str`
  - `mini_app_url() -> str`
  - `web_url() -> str`
  - `public_site_url() -> str`
  - `web_link(path: str = '') -> str`
  - `site_link(path: str = '') -> str`
  - `is_web_host(host: str) -> bool`, `is_landing_host(host: str) -> bool`, `is_stats_host(host: str) -> bool`, `is_www_host(host: str) -> bool`

- [ ] **Step 1: Write failing tests** in `tests/test_site_urls.py`. Use `unittest.TestCase` + `unittest.mock.patch.dict(os.environ, {...}, clear=False)` (delete keys in `addCleanup` or use `clear=True` with minimal env). Assertions:
  - `normalize_host('WEB.NYAAA.MOE:443') == 'web.nyaaa.moe'`; `normalize_host('nyaaa.moe.') == 'nyaaa.moe'`; empty → `''`.
  - With `WEBAPP_URL='https://stats.nyaaa.moe'` and no `WEB_URL`/`PUBLIC_SITE_URL`: `web_url() == 'https://web.nyaaa.moe'`, `public_site_url() == 'https://nyaaa.moe'`, `mini_app_url() == 'https://stats.nyaaa.moe'`.
  - With `WEB_URL='https://web.example.test/'`: `web_url() == 'https://web.example.test'`, `web_link('/chats') == 'https://web.example.test/chats'`, `web_link('') == 'https://web.example.test'`, `web_link('login?next=/pay') == 'https://web.example.test/login?next=/pay'`.
  - `site_link('terms') == 'https://nyaaa.moe/terms'` when `PUBLIC_SITE_URL` unset.
  - Host predicates: `is_web_host('web.nyaaa.moe:443') is True`, `is_landing_host('nyaaa.moe') is True`, `is_landing_host('www.nyaaa.moe') is True`, `is_www_host('www.nyaaa.moe') is True`, `is_stats_host('stats.nyaaa.moe') is True`, unknown host returns False for all four.
  - `web_url()` fallback when `WEBAPP_URL='https://example.org'` and no `WEB_URL` → `'https://example.org/app'`.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m unittest tests.test_site_urls -v`
Expected: `ModuleNotFoundError: No module named 'site_urls'`.

- [ ] **Step 3: Implement `site_urls.py`**

Keep it dependency-free (`os`, `urllib.parse.urlsplit`):
- `normalize_host`: strip, lowercase, strip trailing dot, strip `:port` (use `urlsplit('//' + raw).hostname or ''`).
- `mini_app_url`: `os.getenv('WEBAPP_URL','').strip().rstrip('/')`.
- `web_url`: `WEB_URL` env stripped/rstripped; else if `mini_app_url()` is empty → `''`; else parse it: host starting with `stats.` → replace first label with `web`; otherwise `mini_app_url() + '/app'`; if parsed host `stats.nyaaa.moe` this yields `https://web.nyaaa.moe`.
- `public_site_url`: `PUBLIC_SITE_URL` env stripped/rstripped; else `'https://nyaaa.moe'`.
- `web_link(path)`: join `web_url()` with `'/' + path.lstrip('/')` unless path empty.
- `site_link(path)`: same with `public_site_url()`.
- Predicates use the normalized host compared against `'web.nyaaa.moe'`, `{'nyaaa.moe','www.nyaaa.moe'}`, `'www.nyaaa.moe'`, `'stats.nyaaa.moe'`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m unittest tests.test_site_urls -v`
Expected: all pass.

- [ ] **Step 5: Commit**

```powershell
git add site_urls.py tests/test_site_urls.py
git commit -m "feat: add site_urls helpers for web/landing/Mini App hosts"
```

---

### Task 2: Host-aware routing in `business_tools/webapp.py`

**Files:**
- Create: `business_tools/web_next/index.html` (placeholder; Part B replaces it with the Vite build), `business_tools/web_next/assets/.gitkeep`
- Modify: `business_tools/webapp.py`
- Test: `tests/test_host_routing.py`

**Interfaces:**
- Consumes: `site_urls.normalize_host`, `web_link`, `web_url`, `is_web_host`, `is_landing_host`, `is_www_host`.
- Produces routes (existing + changed):
  - `GET /` → landing HTML on landing hosts, SPA HTML on `web.`, legacy behavior on `stats.` and unknown hosts.
  - `GET /app` → 302 `web_url() + '/chats'` on landing hosts; 302 `/chats` on `web.`; legacy app on `stats.`/unknown.
  - `GET /login` → 302 `web_link('/login' + query)` on landing hosts; SPA HTML on `web.`; server-rendered login page on `stats.`/unknown.
  - `GET /pay` → 302 `web_link('/pay' + query)` on landing hosts; server-rendered pay page on `web.` and `stats.`/unknown.
  - `GET /payments/return` → works on `web.` and `stats.` (handler unchanged; add fallback route/host handling if needed).
  - `GET /assets/{file}` → files from `business_tools/web_next/assets`, `Cache-Control: public, max-age=31536000, immutable`, 404 if missing.
  - Any other GET on `web.` (e.g. `/chats`, `/chats/123`, `/archive/42`, `/analytics`, `/settings`, `/info`, `/cards`) → `web_next/index.html` (SPA fallback); never `/api/*` (API routing unchanged).
  - `www.nyaaa.moe` any path → 301 `https://nyaaa.moe{path_qs}`.
  - CSP for `web_next/index.html` responses: `default-src 'self'; script-src 'self' https://telegram.org; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; frame-src https://oauth.telegram.org https://telegram.org; frame-ancestors 'self'`.

- [ ] **Step 1: Write failing tests** in `tests/test_host_routing.py` using `IsolatedAsyncioTestCase` and the fixture pattern from `tests/test_webapp.py` (`TestClient(TestServer(create_app(TOKEN, repo, service, routes)))`). Use `headers={'Host': 'web.nyaaa.moe'}` etc. Tests:
  - `test_host_normalization_with_port`: GET `/` with `Host: WEB.NYAAA.MOE:443` returns status 200 and body equals placeholder `web_next/index.html` content (marker `data-web-next`), not landing.
  - `test_landing_host_serves_landing_and_redirects_app_paths`: on `nyaaa.moe` `/` contains `landing.css`; `/app` → 302 `Location == 'https://web.nyaaa.moe/chats'`; `/login?next=/pay` → 302 `Location == 'https://web.nyaaa.moe/login?next=/pay'`; `/pay?provider=x` → 302 `Location == 'https://web.nyaaa.moe/pay?provider=x'`.
  - `test_www_redirects_to_apex`: `Host: www.nyaaa.moe` GET `/pay?x=1` → 301 `Location == 'https://nyaaa.moe/pay?x=1'`.
  - `test_web_host_serves_spa_and_pay`: on `web.nyaaa.moe` `/chats/42?period=7` returns `web_next/index.html` marker; `/login` returns SPA; `/pay` returns pay page (`data-site-page="pay"`), `/payments/return` → 200; `Cache-Control` for `/chats/42` is `no-store, max-age=0, must-revalidate`.
  - `test_web_host_csp`: web SPA response CSP has `frame-ancestors 'self'` and does not contain `web.telegram.org`.
  - `test_stats_host_unchanged`: on `stats.nyaaa.moe` `/` and `/app` return legacy `index.html` (contains `nyan-build`), `/login` returns server login (`data-site-page="login"`), `/pay` returns pay page.
  - `test_unknown_host_falls_back_to_legacy`: `Host: old.example` `/` returns legacy index.
  - `test_web_assets_served_with_immutable_cache`: create/use the committed placeholder asset? Instead test 404 for `/assets/missing.js` and that `/assets/.gitkeep` is not served (403/404); the real hashed asset test lands in Part B. For this task assert `/assets/nope.js` → 404 and `/inter-400.woff2` still served (legacy allowlist).
  - `test_web_spa_does_not_shadow_api`: unauthenticated `GET /api/overview` on `web.nyaaa.moe` returns 401 JSON, not HTML.

- [ ] **Step 2: Run tests to verify they fail** (routes missing / wrong bodies).

Run: `.\.venv\Scripts\python.exe -m unittest tests.test_host_routing -v`

- [ ] **Step 3: Implement host dispatch**

In `create_app`:
- `assets_next = Path(__file__).with_name('web_next')`; `web_next_index(request)` reads `(assets_next / 'index.html').read_text(encoding='utf-8')` and returns `web.Response(text=..., content_type='text/html')`.
- Add a shared `def _host(request): return normalize_host(request.host)`.
- In `landing_or_app(request)` (route `/`): `www` → 301; landing host → `render_landing_page(_request_origin(request))` always (do not serve app for `app_version`/tg params on apex); web host → `web_next_index(request)`; else legacy behavior (current code).
- `app_page` (`/app`): landing → 302 `web_link('/chats')`; web → 302 `'/chats'`; else current `html_document(request,'index.html')`.
- `login_page`: landing → 302 `web_link('/login' + ('?' + request.query_string if request.query_string else ''))`; web → `web_next_index(request)`; else current `render_login_page`.
- `pay_page`: landing → 302 `web_link('/pay' + query)`; web/stats/unknown → current `render_pay_page`.
- `asset` (`/{file}`): when web host AND filename not in legacy allowlist AND this is not an existing legacy asset → for `Accept` containing `text/html` (or any GET non-file) return `web_next_index(request)`; otherwise keep 404. Do not serve SPA for paths starting `/payments/`, `/robots.txt`, `/sitemap.xml`, `/admin` (these have their own routes or should 404).
- Add route `GET /assets/{file}` (new `next_asset` handler): restrict filename via `re.fullmatch(r'[A-Za-z0-9_.-]+', filename)` (no slashes; hashed assets), serve `web.FileResponse(assets_next / 'assets' / filename, headers={'Cache-Control': 'public, max-age=31536000, immutable'})`, 404 if missing.
- Placeholder `business_tools/web_next/index.html`: minimal valid HTML `<div id="root" data-web-next></div>` + title, LF endings. `.gitkeep` empty file under `assets/`.
- CSP/headers in `protect`: compute `serving_web_next` when response is HTML from `web_next` (detect via marker attribute `data-web-next` in body? simpler: set a request flag `request['web_next']=True` in `web_next_index`, then branch in middleware). For web-host HTML: CSP as above; cache headers for SPA HTML same as legacy (`no-store, max-age=0, must-revalidate`). For `assets_next` FileResponse: allow immutable (extend existing immutable check to `/assets/` paths or set header in handler and skip override).
- Handle `www` redirect globally: at top of handlers (or a small middleware branch before `protect` for non-API GET/HEAD): if `is_www_host(request.host)` → `web.HTTPMovedPermanently(f'https://nyaaa.moe{request.rel_url.raw_path_qs}')`. Exclude `/api/` from redirect? Spec says all paths; redirecting `/api/*` on www to apex is fine, but tests only cover page path.
- `/payments/return` already registered by `register_billing`; verify it is reachable on web host (it is unchanged; middleware allows HTML). Add test.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.\.venv\Scripts\python.exe -m unittest tests.test_host_routing tests.test_webapp -v`
Expected: all pass (update any legacy test that asserted `/` always returns legacy when Host default is `stats.nyaaa.moe` — default TestServer host is `127.0.0.1`, which follows unknown-host legacy path, so existing tests should stay green).

- [ ] **Step 5: Commit**

```powershell
git add business_tools/webapp.py business_tools/web_next tests/test_host_routing.py
git commit -m "feat: host-aware routing for landing, web app and Mini App hosts"
```

---

### Task 3: Route browser-facing URLs through `site_urls`

**Files:**
- Modify: `site_pages.py`, `public_pages.py`, `billing.py`, `billing_web.py`, `payment_bot.py`, `notification_actions.py`, `subscription_lifecycle.py`, `growth_admin.py`, `web_auth.py`
- Test: `tests/test_site_urls.py` (extend), plus run `tests/test_web_auth.py`, `tests/test_payment_bot_and_web_checkout.py`, `tests/browser_site_and_web_auth.py`

**Interfaces:**
- Consumes: Task 1 helpers.
- Produces: exact behaviors below; Mini App buttons (`WebAppInfo(mini_app_url(...))`) keep `WEBAPP_URL`.

- [ ] **Step 1: Add failing tests** in `tests/test_site_urls.py`:
  - `billing_web` return page link `/app` replaced by `/chats` (HTML string test on handler response if cheap; otherwise assert source-level behavior through `payment_return` test client — reuse pattern from existing checkout tests).
  - `billing.Billing.from_env` with `PLATEGA_PAYMENTS_ENABLED=1` and env `WEBAPP_URL=https://stats.nyaaa.moe`, no `WEB_URL`, no `PLATEGA_RETURN_URL`: provider return URL ends with `https://web.nyaaa.moe/payments/return` (read provider attribute used by `Platega`, e.g. `billing.providers['platega'].return_url`; confirm attribute name in `payment_providers.py` before asserting).
  - `web_auth.safe_next` (lift the nested `_safe_next` helper at `web_auth.py:540` to a module-level function `safe_next(raw: str) -> str` and use it from the nested handlers): `safe_next('//evil.com') == '/chats'`, `safe_next('') == '/chats'`, `safe_next('/pay') == '/pay'`, `safe_next('/pay?x=1') == '/pay?x=1'`, `safe_next('https://evil.com') == '/chats'`, `safe_next('/\\\\evil') == '/chats'`. `site_pages.render_landing_page` canonical/og URL starts with `https://nyaaa.moe` when `PUBLIC_SITE_URL=https://nyaaa.moe`, even if `WEBAPP_URL=https://stats.nyaaa.moe`.
  - `payment_bot` site button URL uses `web_link('/chats')` (check helper by name after reading `payment_bot.py:160-170`).

- [ ] **Step 2: Run tests, expect failures.**

- [ ] **Step 3: Implement changes**
  - `web_auth.py`: lift `_safe_next` to module-level `safe_next(raw)` with default `'/chats'`; use it in widget callback (`data.pop('next','/chats')`) and bot-start flows; `set_session_cookie` secure check: `request.secure or X-Forwarded-Proto == https or web_url().startswith('https://')` (keep `WEBAPP_URL` check too).
  - `site_pages.py`: `_base` uses `public_site_url()` (fall back to `request_origin`); landing/pay/login links that navigate to the app (`/app`) become relative `/app` or `web_link('/chats')` consistently — for landing served at apex use `web_link('/chats')`; pay/login pages are served on web and stats so use relative `/chats` (works on both hosts). Keep `/pay` relative on pay/login/landing? Landing `/pay` redirects via host routing to web; can keep relative.
  - `public_pages.py`: `public_url(page)` uses `public_site_url()`.
  - `billing.py`: `Billing.from_env`: webhook base stays `mini_app_url()`; add `return_base = web_url()`; Platega `return_url` default `return_base + '/payments/return'` (override env unchanged). Ensure `Billing.__init__` signature unchanged besides optional param if needed.
  - `billing_web.py`: `payment_return` actions link `/chats` instead of `/app`.
  - `payment_bot.py`, `notification_actions.py`, `subscription_lifecycle.py`, `growth_admin.py`: browser "открыть статистику/на сайте" links use `web_link('/chats')` (or `web_link('')` for profile links) instead of `WEBAPP_URL + '/app'`; leave Mini App `web_app=` buttons on `mini_app_url(...)`.
  - Do not touch `public_ui.py`/`ui.py` Mini App buttons.

- [ ] **Step 4: Run affected tests**

Run: `.\.venv\Scripts\python.exe -m unittest tests.test_site_urls tests.test_web_auth tests.test_payment_bot_and_web_checkout browser_site_and_web_auth` (note: `browser_site_and_web_auth` lives under `tests/`; adjust module path `tests.browser_site_and_web_auth` or run discover pattern). Fix any assertions that encoded old `stats.nyaaa.moe/app` web links.

- [ ] **Step 5: Commit**

```powershell
git add site_pages.py public_pages.py billing.py billing_web.py payment_bot.py notification_actions.py subscription_lifecycle.py growth_admin.py web_auth.py tests/test_site_urls.py tests/test_web_auth.py tests/test_payment_bot_and_web_checkout.py tests/browser_site_and_web_auth.py
git commit -m "feat: browser-facing links and checkout return URLs use WEB_URL/PUBLIC_SITE_URL"
```

---

### Task 4: Avatar status endpoint and versioned image caching

**Files:**
- Modify: `business_tools/webapp.py`
- Test: `tests/test_avatar_status.py`

**Interfaces:**
- Consumes: existing `avatars.request_any(owner, account, chat, username, alternates) -> (result, image, mime, header_state)`, `avatars.state`, `repository.check_account`, `business_chat_stats.username`.
- Produces:
  - `GET /api/avatars/status?account=<int>&chats=<int,int,…>&accounts=<int,int,…>` → 200 JSON `{"items": {"<chat_id>": {"state": "ready|pending|none|forbidden|retry", "etag": "<quoted sha256>" | null}}}`. Unknown/foreign chats in the list are omitted from `items` (no 404 for the batch; invalid syntax/too many ids → 400). Response always has `Cache-Control: no-store`, `Vary: Authorization, Cookie`.
  - `GET /api/avatars/{chat}?account=…&accounts=…&v=<etag>`: when result `ready` and `v` equals the current quoted etag → `Cache-Control: private, max-age=86400, immutable`; else current `private, no-cache` + `ETag` + 304 handling.
  - Middleware rate-limit group `avatar_status` (cap 120/60 s/owner) checked before generic `avatars` prefix.

- [ ] **Step 1: Write failing tests** in `tests/test_avatar_status.py`:
  - Build `create_app` with a stub avatars object implementing `request_any` (return `('ready', b'\xff\xd8...fakejpeg', 'image/jpeg', 'ready')`, `('pending', None, None, 'pending')`, `('none', None, None, 'none')`, `('busy', None, None, 'busy')`, `('forbidden', None, None, 'forbidden')`) and `state`. Auth with signed `Authorization: tma <initData>` helper from `tests/test_webapp.py` (copy its signing helper) or create a web session via `web_auth` fixture — reuse whichever is simplest from existing tests.
  - `test_status_batch_maps_states`: response `items` maps ready→`ready` with etag `"<sha256>"`, pending→`pending`, none→`none`, forbidden→`forbidden`, busy→`retry`; missing cache row/foreign chat omitted; header `Cache-Control: no-store`.
  - `test_status_rejects_bad_requests`: 101 chat ids → 400; non-int `chats=abc` → 400; foreign account in `accounts=` → 403/400 (whatever `check_account` raises; assert status in (400,403) and no 200).
  - `test_status_rate_limit_group`: 121st request in the same minute returns 429 `code=rate_limit` (call 121 times with distinct or same ids; monkeypatch `time.monotonic` or keep loop small? Rate limit window 60 s real time, loop is in-memory and fast, fine).
  - `test_image_versioned_cache`: ready response with `v=<etag>` has `Cache-Control: private, max-age=86400, immutable` and ETag; without `v` → `private, no-cache`; wrong `v` → `no-cache`; `If-None-Match` match → 304 with immutable if `v` matches.
  - `test_status_route_not_shadowed`: `/api/avatars/status` doesn't hit the int `chat` parser (ready response, not ValueError/400).

- [ ] **Step 2: Run tests to verify they fail.**

- [ ] **Step 3: Implement**
  - In middleware group selection add `'avatar_status' if request.path == '/api/avatars/status' else ...` before `'avatars'`; add `'avatar_status': 120` to cap dict.
  - Register `app.router.add_get('/api/avatars/status', avatar_status)` **before** `/api/avatars/{chat}`.
  - `avatar_status(request)`: owner; parse `account` int (required), `chats` list (1..100, unique ints; raise ValueError on bad input → middleware returns 400), optional `accounts` list of ints validated by `repository.check_account(owner, alt)`; for each chat: fetch username row from `business_chat_stats` for `(owner, account, chat)`, skip if missing; call `avatars.request_any(owner, account, chat, known['username'], alternates)`; map result: `'busy' → 'retry'`, `'ready'` → `{'state':'ready','etag': '"' + sha256(image).hexdigest() + '"'}`; other states → `{'state': result, 'etag': None}` (normalize unknown to `'retry'`). Return `web.json_response({'items': items}, headers={'Cache-Control':'no-store', 'Vary':'Authorization, Cookie'})`.
  - `avatar(request)`: after `result == 'ready'`, compute etag as now; `version = request.query.get('v','')`; if `version == etag`: `cache = 'private, max-age=86400, immutable'` else `'private, no-cache'`. Keep 304 logic. Headers keep `ETag`, `Vary`, `X-Avatar-State`. Middleware's avatar special-case must not overwrite these headers (it currently only skips setting `no-store`; fine).

- [ ] **Step 4: Run tests to verify they pass** (`tests.test_avatar_status` plus relevant existing avatar/webapp tests).

- [ ] **Step 5: Commit**

```powershell
git add business_tools/webapp.py tests/test_avatar_status.py
git commit -m "feat: batch avatar status endpoint and versioned image caching"
```

---

### Task 5: Legacy Mini App avatar indicator cleanup

**Files:**
- Modify: `business_tools/web/redesign.css`, `business_tools/web/polish.css`
- Test: `tests/test_legacy_avatar_indicator.py`

**Interfaces:**
- Consumes: legacy markup `.avatar[data-avatar-state=pending|retry|forbidden|none|ready]` set by `app.js`.
- Produces: pending = one subtle pulsing dot inside avatar (`.avatar[data-avatar-state=pending]::after`), retry/forbidden/none = no badge (plain initials, tooltip/label from JS unchanged). Only one `::after` definition across `redesign.css` + `polish.css`.

- [ ] **Step 1: Write failing test** `tests/test_legacy_avatar_indicator.py` (unittest.TestCase reading files):
  - Strip CSS comments; assert combined text of `redesign.css` + `polish.css` has no `content:'…'`, `content:'!'`, `content:'×'` in avatar rules.
  - Assert the substring `.avatar[data-avatar-state=pending]::after` occurs exactly once across both files, and that the combined CSS contains `@keyframes nyan-avatar-pulse`.
  - Assert no `.avatar[data-avatar-state=retry]::after` or `forbidden]::after` rules remain.

- [ ] **Step 2: Run to verify failure.**

- [ ] **Step 3: Edit CSS**
  - Remove `redesign.css` lines 180-183 and line 322 (the `data-avatar-state::after` base rule plus retry/forbidden content rules).
  - Remove `polish.css` lines 51-52 (overrides).
  - Add once (in `redesign.css` near `.avatar` rules):
    ```css
    .avatar[data-avatar-state=pending]::after{content:'';position:absolute;right:2px;bottom:2px;width:10px;height:10px;border-radius:50%;background:var(--md-sys-color-primary);box-shadow:0 0 0 2px var(--surface);z-index:2;animation:nyan-avatar-pulse 1.2s ease-in-out infinite}
    @keyframes nyan-avatar-pulse{0%,100%{opacity:.35;transform:scale(.85)}50%{opacity:1;transform:scale(1)}}
    @media(prefers-reduced-motion:reduce){.avatar[data-avatar-state=pending]::after{animation:none;opacity:.8}}
    ```
    Ensure `.avatar` keeps `position:relative` (already in `redesign.css:320`).

- [ ] **Step 4: Run test + commit**

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_legacy_avatar_indicator -v
git add business_tools/web/redesign.css business_tools/web/polish.css tests/test_legacy_avatar_indicator.py
git commit -m "fix: clean single pending indicator for Mini App avatars"
```

---

### Task 6: nginx template for three hosts

**Files:**
- Modify: `deploy/nginx-nyan.conf`, `tests/test_deploy_ops.py`

**Interfaces:**
- Consumes: existing tests `test_nginx_xff_and_tls_modes` at `tests/test_deploy_ops.py:112`.
- Produces: nginx config with server blocks for `nyaaa.moe`, `www.nyaaa.moe` (301 → apex), `web.nyaaa.moe`, `stats.nyaaa.moe`; all `X-Forwarded-For $remote_addr`; static `/var/www/nyan` for stats, `/var/www/nyan-web` for web `/assets/`; `/payments/` and `/pay` proxied everywhere.

- [ ] **Step 1: Update tests first** in `tests/test_deploy_ops.py::test_nginx_xff_and_tls_modes` (or a new test in same file):
  - Assert each `server_name` line exists: `server_name nyaaa.moe;`, `server_name www.nyaaa.moe;`, `server_name web.nyaaa.moe;`, `server_name stats.nyaaa.moe;`.
  - Assert `return 301 https://nyaaa.moe$request_uri;` present in www block.
  - Assert `root /var/www/nyan-web;` present and `/var/www/nyan` legacy still present.
  - Assert `X-Forwarded-For $remote_addr;` appears at least once per proxying block (i.e. count == number of `location @backend` blocks) and `$proxy_add_x_forwarded_for` absent.
  - Keep existing assertions on TLS paths `/etc/nginx/ssl/nyan/origin.pem` / `.key`.

- [ ] **Step 2: Run test to see it fail** (`tests.test_deploy_ops`).

- [ ] **Step 3: Rewrite `deploy/nginx-nyan.conf`**
  - Keep header comments updated: cert must cover `nyaaa.moe`, `www.nyaaa.moe`, `web.nyaaa.moe`, `stats.nyaaa.moe`; static dirs `/var/www/nyan` (legacy from `business_tools/web`) and `/var/www/nyan-web` (new build from `business_tools/web_next`, i.e. `/var/www/nyan-web/assets/...` receives `web_next/assets`).
  - `map $arg_v $nyan_static_cache` unchanged.
  - `server` for `www.nyaaa.moe`: listen 443 ssl http2 (v4/v6), same cert; `return 301 https://nyaaa.moe$request_uri;`.
  - `server` for `nyaaa.moe`: TLS + proxy-only (`location / { try_files /__nyan_nonexistent__ @backend; }` + `@backend` with proxy headers).
  - `server` for `web.nyaaa.moe`: TLS; `location /assets/ { root /var/www/nyan-web; try_files $uri @backend; add_header Cache-Control "public, max-age=31536000, immutable" always; add_header X-Content-Type-Options "nosniff" always; add_header Referrer-Policy "no-referrer" always; }`; legacy static regex location with `root /var/www/nyan` (fonts/branding); `location / { try_files /__nyan_nonexistent__ @backend; }`; `@backend`.
  - `server` for `stats.nyaaa.moe`: existing block unchanged.
  - Add `client_max_body_size 96m;` and timeouts to each proxying block.

- [ ] **Step 4: Run `tests.test_deploy_ops`; commit**

```powershell
git add deploy/nginx-nyan.conf tests/test_deploy_ops.py
git commit -m "feat: nginx template for landing, web app and Mini App hosts"
```

---

### Task 7: Full Python suite check

- [ ] **Step 1: Run full suite**

Run: `.\.venv\Scripts\python.exe -B -W error::SyntaxWarning -m unittest discover -s tests`
Expected: `OK` (only environment skip allowed: bash on Windows), new tests included.

- [ ] **Step 2: Commit any fixes** (amend or follow-up commit), then proceed to Part B (`docs/superpowers/plans/2026-12-26-web-workspace-react.md`).
