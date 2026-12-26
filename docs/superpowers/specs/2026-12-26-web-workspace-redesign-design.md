# Web workspace redesign + domain split — design

Date: 2026-12-26 · Status: draft for owner approval · Project: Nyan message (`F:\projects\bots\business-message-watcher`)

## Intent and why

The browser workspace at `stats.nyaaa.moe/app` is a vanilla DOM app (`index.html` 22 KB, `app.js` 113 KB, 9 scripts, five stacked CSS files ~145 KB with conflicting overrides and 10+ breakpoints). On desktop it reads as a Material-3 dashboard ("AI slop"): oversized gradient hero, repeated rounded cards, noisy controls. Between ~760 and 1023 px the mobile column stretches and the floating bottom nav overlaps the chat list. Avatars arrive slowly (server `202` + 3 s polling, 120 req/min rate limit, 2 client slots) and the loading mark is a `::after` pseudo-element overridden in three CSS files, so it looks crooked.

The owner wants:

- a **desktop-first, product-grade web workspace** that also holds up on every phone width (browser, not Telegram);
- domains split: `nyaaa.moe` (+ `www`) → landing, `web.nyaaa.moe` → new web workspace, `stats.nyaaa.moe` → Telegram Mini App (legacy app kept as-is for now);
- modern frontend stack: **Vite + React + TypeScript** for the web workspace (owner explicitly chose this; Mini App will likely be rewritten the same way later, not in this project).

## Goals

1. New web workspace on `web.nyaaa.moe`, built with Vite + React + TypeScript, reaching feature parity with the current browser `/app` for Pro (and correct free-tier state): login, chats overview, chat detail, analytics, archive, settings (notifications, data, account, appearance), cards, import, info, paywall/onboarding, pay link.
2. Clean, maintainable frontend architecture: components + one design-token layer, no DOM-string `innerHTML` soup, typed API client, URL-based routing, explicit loading/error/empty states.
3. Deliberate visual language: calm, dense desktop workspace (not Material-3 slop); consistent at 320, 360, 390, 430, 640, 768, 1024, 1280, 1440, 1920 px, light and dark themes; WCAG 2.2 AA basics (contrast, focus, keyboard, hit targets, reduced motion).
4. Fast avatars with a clean loading state (new batch/status API + native `<img>` delivery; same indicator fix backported to the legacy Mini App).
5. Domain routing and ops changes performed by us: `nyaaa.moe` landing, `web.nyaaa.moe` new app, `stats.nyaaa.moe` Mini App; Cloudflare DNS/Worker/cert + nginx + env + BotFather note.

## Non-goals

- Rewriting the Mini App (`stats.nyaaa.moe`) now; it keeps the legacy SPA. Only shared backend fixes and the avatar indicator CSS patch touch it.
- Admin console (`/admin`) redesign — stays legacy on `stats.nyaaa.moe` (linked from web settings for the owner if convenient).
- Changing analytics/business logic, prices, limits, auth schemes or database schema.
- Native apps, SSR/SEO for the authenticated workspace, i18n framework (Russian UI like today).

## Anti-goals (failure looks like)

- Another layer of CSS on top of the old one, or a new generic dashboard: giant gradient hero, walls of pill buttons, 20 px radius everything, purple-on-purple.
- Bottom nav overlapping content; horizontal scroll at 320 px; broken hybrid layout between 640–1023 px; untested 768/1024 breakpoints.
- Avatar `…`/`!`/`?` badges stuck over photos; multi-second blank initials with no feedback; N+1 avatar request storms hitting 429.
- Two copies of auth/business logic diverging; breaking the Mini App or existing JSON API for current users.

## Constraints

- Backend stays aiohttp (`business_tools/webapp.py`) on one VPS (`nyan`, 79.182.59.130), `127.0.0.1:8080`, nginx in front, Cloudflare proxied (SSL mode Full strict; Origin CA cert currently SAN `stats.nyaaa.moe` only).
- Auth: browser session cookie `nyan_session` (host-only, HttpOnly, SameSite=Lax) issued by `/api/auth/*` (Telegram Login Widget, bot one-tap link, email OTP). Mini App uses Telegram `initData` header. CSRF/Origin protections in `webapp.py` protect `/api/*`.
- Pro-gating in middleware: non-basic `/api/*` paths return 403 `pro_required` for free users; `/api/overview` returns basic stats + `membership` + `pricing`.
- Existing JSON API contracts remain stable; additive endpoints/changes only.
- Node 26 / npm 11 available locally; package installs allowed. Python runtime on server has no Node — built static assets ship in the repo/deploy bundle.
- Rate limits per owner per 60 s (stats 40, avatars 120, archive 240, …) still apply.
- Current deploy: `/opt/nyan` (Python, venv), `/var/www/nyan` (legacy static), nginx `/etc/nginx/sites-available/nyan.conf`, systemd `nyan.service` + `nyan-payment.service`. SSH alias `nyan` (key auth) works from this machine.

## Approaches considered (decided in conversation)

| # | Approach | Trade-offs | Verdict |
|---|---|---|---|
| 1 | Rewrite CSS/markup in place, vanilla JS | cheapest, no build; keeps 113 KB `app.js`, one document for Mini App + web, risk of slop returning | rejected |
| 2 | **Separate Vite + React + TS client for `web.nyaaa.moe` on the existing JSON API; Mini App stays legacy on `stats.*`** | new build pipeline, two frontends for a while, browser tests updated; clean architecture and real desktop UX | **chosen** |
| 3 | Hybrid: keep `app.js`, migrate views incrementally with build tooling | half-measures, two paradigms forever | rejected |

Chosen: **2**. Mini App rewrite later is explicitly deferred.

## Design — product & visual

### Visual direction: "quiet desktop workspace"

- Canvas: near-neutral light surface (`#F6F5F2`-like warm paper), white panels only where they group data; hairline borders (`1px`), subtle 1-level shadow, radii 8–12 px (pills only for chips/status). Dark theme: deep neutral charcoal, not purple-tinted.
- Brand accent: Nyan violet (`#6C4CE0`-family) as the single action/accent color + success/warning/danger semantics; no decorative gradients except the brand mark. Optional accent palettes from current settings reduced to 3 (violet default, ocean, graphite) — see "Decisions left open" note; theme light/dark/auto stays.
- Typography: Inter (already bundled woff2) for UI; display sizes tightened (28–34 px page titles, 44–56 px hero KPI max). **Tabular numerals** for every metric; labels 12–13 px, body 14 px, no text below 12 px. Mono/tabular for counts and dates.
- Density: desktop list rows 56–64 px with avatar 40 px, name + secondary line, right-aligned count + compact delta/sub-label; no double “сообщения” captions under every number.
- Icons: existing `/icons.svg` sprite through a tiny `<Icon>` component; add new symbols where missing. No emoji in chrome.
- Motion: 120–180 ms ease for hovers/panels only; respect `prefers-reduced-motion`.
- Content hierarchy: page title + context controls in one toolbar row; KPI strip (4–5 compact stats); chart as the main visual; lists as dense two-line rows or tables. Charts: hand-built SVG area/bar with grid, legend, hover/focus tooltip (keyboard accessible), no chart library unless needed.

### Layout & breakpoints (only these four)

- **≥ 1440 wide desktop**: icon rail 64 px (logo, Чаты, Архив, Аналитика, Карточки, then Настройки/О данных/профиль-план at bottom) · chat list column 340–360 px (only on chats/archive contexts) · main workspace flexible (max content 1200 px). Overview shows KPI strip, activity chart, compact "Топ чатов" table/list; right summary column allowed at ≥1440.
- **1024–1439 desktop**: same 3-zone shell, chat list 300–320 px, rail stays 56–64 px. No overlay drawers required.
- **640–1023 tablet**: slim top bar (brand, section tabs as icons+labels, profile) + two panes where useful (chat list 280–300 px + main); archive/analytics/settings use full width. No bottom nav. Selecting a chat replaces main pane; back button returns to list at <768.
- **< 640 mobile browser**: single column, top app bar (title, back on detail, actions), fixed bottom dock with 4 tabs (Чаты, Архив, Аналитика, Настройки), safe-area padding; main content has `padding-bottom: calc(dock + env(safe-area-inset-bottom) + 12px)`; sheets become full-height/bottom sheets; hit targets ≥44 px; test at 320/360/390/430.
- Breakpoints: `640`, `1024`, `1440` only (CSS custom media or tokens). Anything else is a bug.
- Chat list: search, filter chips (Все / Закреплённые), sort control (по сообщениям / по дате), account selector (when >1 account), period selector lives in toolbar of main pane/overview. Pagination: 50 rows per API page; "Показать ещё" (or infinite scroll via IntersectionObserver) — keep simple explicit button + auto-load on scroll optional.
- Navigation state in URL paths: `/chats`, `/chats/:chatId` (query: `period`, `account`, `q`, `sort`, `favorites`, `offset`), `/archive`, `/analytics`, `/settings`, `/settings/:panel`, `/cards`. Legacy hash links `#chats` redirect to `/chats`. Unknown path → `/chats` (or login).

### Screens (parity checklist)

1. **Login** (`/login`): light standalone page using backdrop brand mark + three methods already supported by `/api/auth/*`: Telegram Login Widget (needs BotFather domain = `web.nyaaa.moe`), one-tap bot link flow (challenge poll), email OTP. After login return to `next` path. Also `/logout` handled in settings.
2. **Chats overview** (`/chats`): KPI strip (сообщения за период, от тебя, от собеседников, активные чаты, голосовые, правки/удаления — compact, 4–6 cells); activity chart by day (ты/собеседник toggle); top chats (5) compact table; chat list with rows showing avatar, name, @username if any, last activity (“Общались 26 дек.”), message count for period, pin marker; search input with `/` shortcut; filter/sort; account chips; period segmented control (Сегодня/7 дней/30 дней/Всё время/Прошлый месяц). Free users: basic stats + upgrade card linking to `/pay` (on `nyaaa.moe`); no dead Pro UI.
3. **Chat detail** (`/chats/:chatId`): header (avatar, name, username, account chip, pin toggle, actions: Карточка, CSV, Архив переписки, «Ещё»); the same two tabs as the legacy app (`sections` map in `app.js:81`): «Обзор и медиа» and «Ритм и события», stored in URL (`?section=overview|activity`; requests use `section=words` for overview and `section=activity` for the second tab as today); KPI strip; activity chart; two-sided balance (ты/собеседник) as split bar + counts; replies/response time, media/voice, edits/deletions, top words, weekday/hour bars, comparison; collapsible daily table; link to archive for this chat; partial/undetailed notices from API (`undetailed`, seed states) as subtle info rows. Actions reuse existing endpoints (CSV download, card preset for chat, archive sheet, pin, actions sheet).
4. **Analytics** (`/analytics`): all-chats hub — the legacy browser views «Обзор» (общая сводка), «Твои цифры» и «Рейтинги», fed by `GET /api/overview?ranking=1` (no new aggregation endpoint). Views as secondary tabs; period/account controls; rankings table with metric/side/visibility controls as today; a compact «Открыть чат» picker/search jumps to per-chat analytics (`/chats/:chatId`), where the `SECTIONS` tabs live. Free tier paywall state.
5. **Archive** (`/archive`, `/archive/:chatId`): chat-list-first like today. `/archive` lists chats that have archive entries (search by chat `chat_q`, mode all/edits/deletions; logical feed `feed=logical`), reusing the left chat column on desktop; `/archive/:chatId` shows entries for that chat with text search, mode filter, pagination/cursor, entry detail sheet with version history (`/api/archive/{entry}/history`) and emoji image endpoint (`/api/archive/emoji/{emoji}`); legacy event journal (`events=1`) toggle only where it adds value. On mobile this is a two-step list → entries. No new archive API.
6. **Cards** (`/cards`): builder form (template «Мои итоги»/«Топ собеседников», period, metric, title, hide names, hide photos, background light/dark, palette 6, account), live PNG preview (`POST /api/cards/preview`), actions: download, share (if supported), send to bot (`POST /api/cards/send`); disabled states handled; entry from chat detail pre-selects chat template.
7. **Import** (`/settings/data/import` or modal): file picker (≤95 MB), upload progress, preview summary (сообщений, чатов, период), confirm/start, live progress polling (`GET /api/import`), cancel (`DELETE /api/import/{id}`), error messages; reuses existing endpoints.
8. **Settings** (`/settings` with panels): Уведомления (5 switches via `/api/preferences`), Данные и подключение (connection states, pause/resume/erase — existing bot deep-link/actions where available), Аккаунт и вход (email bind/unbind via API, logout, logout all; Telegram/email status), Оформление (theme, accent, density, photos on/off, refresh avatars, reset), Pro (status, manage/pay link), О приложении (version, reload data).
9. **Info/Data** (`/info`): what is stored, retention summary, links to публичные страницы (privacy/terms на `nyaaa.moe`), support contact.
10. **Onboarding/Pro**: membership badge + upgrade CTA; `/api/pro-onboarding` seen call; paywall screen when 403 `pro_required`.
11. **Errors/states**: 401 → redirect `/login?next=…`; 403 `invitation_required` → explanatory screen with bot link; 429 → inline retry notice with countdown; network error → retry banner; empty states for no chats/no archive.

### Avatars: fast and clean

Root causes today: every avatar needs 1–2 Telegram Bot API calls server-side; client polls `/api/avatars/{chat}` (202 + `Retry-After: 3`) with at most 2 parallel jobs, flat 3 s delay, only when visible; per-owner avatar rate limit is 120 req/60 s, so a 200+ chat list hits 429; pending mark is a corrupted-looking pill via `::after` overridden three times.

New pipeline (additive API, works for web; legacy keeps working via old endpoint):

- **Batch status endpoint** `GET /api/avatars/status?account=…&chats=1,2,3,…` (≤100 ids, validates ownership, returns `{chat: {"state": "ready|pending|none|forbidden|retry", "etag": "…"}}` and queues missing ones server-side). Rate-limit group separate from the per-image endpoint; one request covers a whole screen/list slice.
- **Image endpoint** `GET /api/avatars/{chat}?account=…&v=<etag>` stays but is used as plain `<img src>` (cookie-authenticated same-origin; already works — fetch uses same-origin credentials). `Cache-Control: private, max-age=86400, immutable` when `v` matches current etag; `ETag`/304 otherwise. No JS blob pipeline, browser HTTP cache does the work. For Telegram Mini App keep TMA-header fetch path unchanged.
- Client: request statuses for rows intersecting viewport + 400 px ahead (IntersectionObserver `rootMargin`), concurrency 6 for status calls, merge into React Query cache; render `<img>` when `ready`; poll pending every 600 ms → 1.2 s → 2 s → 3 s max (cap 30 s) instead of flat 3 s; stop when rows unmount. Remove the old `avatarJobs` global machinery from the new app.
- Server `AvatarCache`: `warm(owner, account, chat_ids)` path used by status endpoint; keep 4 bot workers, `job_interval` 0.05 s; ensure duplicate queueing impossible (`pending` set). No new Telegram API calls.
- Loading/empty/retry visuals: avatar is a rounded container with initials; while `pending` or fetching, show a **thin ring/shimmer** on the avatar itself (or subtle opacity pulse) and `aria-label="Фото загружается"`; no corner badges for pending. `none`/`forbidden` = plain initials (tooltip explains); `retry` = initials + small unobtrusive retry dot only on settings refresh screen, not over every avatar. Backport the CSS cleanup to legacy `redesign.css`/`polish.css` (remove duplicate `::after` overrides; single subtle indicator).
- Overview response may include nothing new about avatars (status endpoint is the source); keeps payload small.

### Frontend architecture

- Source: new top-level `web/` (not served): `web/src/{app,router,api,components,features,screens,styles,lib}`. Build output: `business_tools/web_next/` (committed; Vite `base: '/'`, hashed assets, `index.html`), so the Python bundle stays Node-free.
- Stack: Vite + React 19 + TypeScript (strict), React Router (data mode or plain `BrowserRouter` — builder chooses simplest), TanStack Query v5 for API cache, CSS Modules + `src/styles/tokens.css` + `base.css` (one token set, light/dark via `data-theme` on `<html>`, accent via `data-accent`). No Tailwind/UI kit/Material; no runtime CSS-in-JS. A handful of well-named CSS files, each component owns its `.module.css`.
- Dev: Vite dev server proxies `/api` to `http://127.0.0.1:8080` (local dev with synthetic fixture or real local server).
- API client: typed `fetchJson<T>()` wrapper using credentials `same-origin`, JSON error envelope `{error, code}` mapped to typed `ApiError`; 401 handling → login redirect; query keys and stale times per resource; AbortSignal cancellation; `keepPreviousData` for period/account switches.
- Auth bootstrap: `GET /api/auth/me` decides login state; for Telegram Mini App never served here (web host only).
- State: server state in TanStack Query; UI state in URL search params + tiny local stores/context (theme, account, period, chat filters). No Redux.
- Common components: `AppShell`, `Rail`, `ChatList`/`ChatRow`, `Avatar`, `PeriodControl`, `Segmented`, `KpiStrip`, `StatCard`, `ActivityChart`, `Toolbar`, `Sheet`/`Dialog` (focus trap, Escape, `aria-modal`), `Toast`, `Skeleton`, `EmptyState`, `Paywall`, `Switch`, `Select`, `Icon`.
- Accessibility: semantic landmarks (`nav/main/aside`), real `<button>`/`<a>`, visible `:focus-visible` ring, chart keyboard/tooltip, dialog focus trap + return focus, contrast ≥ 4.5:1 for text, `aria-live` for async statuses, reduced-motion.
- Assets/fonts: reuse `/inter-*.woff2`, `/nyan-icon.webp`, `/icons.svg`, card/brand images from legacy asset set; new assets under `business_tools/web_next/assets/`.

### Backend changes (additive, minimal)

1. **Host-aware serving** in `business_tools/webapp.py`:
   - `Host` = `web.nyaaa.moe` (or configurable `WEB_HOSTS`): `/` and any non-API GET path outside static files → new `web_next/index.html` (SPA fallback); `/api/*` unchanged; `/login` may also serve SPA; `/admin` stays legacy asset route or redirects to stats.
   - `Host` = `nyaaa.moe` / `www.nyaaa.moe`: `/` landing (render always, ignore Mini App query hack), public pages (`/privacy`, `/terms`, `/help`, robots, sitemap); `/app`, `/login`, `/pay` → 302 to the same path on `WEB_URL` (preserving query, e.g. `?next=/pay`, so the browser stays on one session host); `www` → 301 to apex first.
   - `Host` = `stats.nyaaa.moe` (and unmatched hosts for backwards compatibility): current behavior (Mini App at `/` with `app_version`/tg params, `/app` legacy, `/admin`, landing still reachable at `/` without app params). Server-rendered `/pay` and `/payments/return` must also work here (Mini App users pay from here).
   - `Host` = `web.nyaaa.moe`: also serves the existing server-rendered `/pay` (with `site_app.js`) and `/payments/return` so checkout shares the host-only `nyan_session` cookie with the app; web app links to same-origin `/pay`. No cross-subdomain cookie widening, no SSO handoff.
   - Config: keep `WEBAPP_URL=https://stats.nyaaa.moe` (Mini App + Telegram WebApp buttons). Add `WEB_URL` (default `https://web.nyaaa.moe` when WEBAPP_URL is stats.nyaaa.moe, explicit env on server) and `PUBLIC_SITE_URL` (default `https://nyaaa.moe`). Add helper module/functions used by notifications, payment return URLs, referral/public links, login page links: mini-app buttons keep WEBAPP_URL; "open statistics on the site" links, browser login `next`, apex redirects and Platega `return_url` default point to `WEB_URL`; landing/public pages use `PUBLIC_SITE_URL`. Login `next` is validated to a relative same-origin path. On `/pay`, the "Открыть статистику на сайте" link and return page links stay relative to the current host. `site_pages.py` canonical/origin uses `PUBLIC_SITE_URL`. Review every `os.getenv('WEBAPP_URL')` reader (ui.py, public_ui.py, notification_actions.py, billing_ui.py, billing.py, growth_admin.py, subscription_lifecycle.py, payment_bot.py, public_pages.py, site_pages.py, web_auth.py) and route intentionally.
   - CSP for `web_next/index.html`: `'self'` scripts (no inline except tiny theme bootstrap hash if used), `style-src 'self' 'unsafe-inline'` (needed for React inline styles/chart), `img-src 'self' data: blob:`, `frame-ancestors 'self'` (no Telegram embedding needed on web host).
2. **Avatar status endpoint + image caching** as described above; middleware group/limit entry (`avatar_status`), ownership checks, tests.
3. **Static serving**: `web_next/` files served with long cache for `/assets/*` (hashed names). Legacy asset allowlist stays for old files.
4. **Tests**: host-routing unit tests (aiohttp TestClient with `Host` header), URL helpers, avatar status/image caching + rate limit, existing 824 unittest suite stays green.

### Domain, Cloudflare, nginx, TLS (already mapped)

Current state found via dashboard/SSH:

- Cloudflare zone `nyaaa.moe` (`8534bcf771c69e998f67fc0ea0248aa1`, Free, SSL Full strict): `@` + `www` A → `192.0.2.0` proxied, Workers routes `nyaaa.moe/*` and `www.nyaaa.moe/*` → script `nyaaa-moe` (the placeholder site); `stats` A → `79.182.59.130` proxied; `*.nyaaa.moe` CNAME → `pixie.porkbun.com` proxied (wildcard, so `web` currently hits parking with 525); `quest` → `.130`; MX/TXT untouched; Always Use HTTPS off.
- VPS (`ssh nyan`): nginx single `server` block for `stats.nyaaa.moe` on 443 → `127.0.0.1:8080`; static fallback `/var/www/nyan`; Origin CA cert `/etc/nginx/ssl/nyan/origin.pem` SAN only `stats.nyaaa.moe`; app env `WEBAPP_URL=https://stats.nyaaa.moe`, `WEBAPP_HOST=127.0.0.1`, `WEBAPP_PORT=8080`, `PAYMENT_BOT_EMBEDDED=0`; systemd `nyan.service` (app.py), `nyan-payment.service`.

Planned changes (at deploy time, not before the app is ready):

1. Cloudflare: `web` A → `79.182.59.130` proxied; change `@` and `www` A → `79.182.59.130` proxied; delete the two Worker routes (keep script); enable Always Use HTTPS; keep wildcard CNAME and MX/TXT. (Zone changes done by us through the logged-in dashboard session.)
2. Origin cert: issue Cloudflare Origin CA certificate (or wildcard `*.nyaaa.moe` + `nyaaa.moe`) covering `nyaaa.moe`, `www.nyaaa.moe`, `web.nyaaa.moe`, `stats.nyaaa.moe`; install `/etc/nginx/ssl/nyan/origin.pem` + `.key` (backup old files).
3. nginx: one shared TLS/static config with `server_name` blocks (landing hosts, web host, stats host) proxying to `127.0.0.1:8080`; `X-Forwarded-For $remote_addr` (+ `X-Real-IP`); `www` → 301 to apex; static caching for `/var/www/nyan` legacy and `web_next` hashed assets; `client_max_body_size 96m`. Deploy repo `deploy/nginx-nyan.conf` updated accordingly.
4. `.env` on server: add `WEB_URL=https://web.nyaaa.moe`, `PUBLIC_SITE_URL=https://nyaaa.moe`; keep `WEBAPP_URL=https://stats.nyaaa.moe`. Restart `nyan.service`; deploy code + built `web_next/` (rsync/scp or existing hosting package; backup `/opt/nyan` and DB snapshot before cutover; rollback = restore old nginx conf/cert/files).
5. Telegram: BotFather `/setdomain` for the bot → `web.nyaaa.moe` so the Login Widget renders there (manual owner step if the session cannot do it; email OTP + bot-link work meanwhile). Mini App button URL stays `https://stats.nyaaa.moe`.

### Phases (implementation order)

1. **Foundations**: scaffold `web/` (Vite+React+TS+tokens+router+query+API client), host-aware backend routing + URL config helpers, nginx/deploy config drafts, dev proxy; avatar status API + legacy indicator CSS fix.
2. **Core workspace**: AppShell + breakpoints, login page, chats overview (KPI, chart, list, search/filter/sort/period), chat detail, analytics sections, paywall/free states, error/loading/empty states.
3. **Rest**: archive, cards, import, settings panels, info, onboarding; CSV/actions; full keyboard/focus/a11y pass.
4. **Verification & rollout**: Vitest unit tests, Python tests, Playwright screenshot matrix (320/390/768/1024/1440/1920 × light/dark × chats/chat/analytics/archive/settings), build, deploy, cert/nginx/DNS switch, prod smoke, Cloudflare cleanup, docs update.

## Decisions made in this design (builder may adjust without asking if a constraint forces it)

- React 19 + TypeScript strict + Vite + TanStack Query + React Router + CSS Modules/tokens; no UI kit, no Tailwind.
- Source in `web/`, built output committed to `business_tools/web_next/`.
- Paths (not hash) routing for the web app; legacy hash URLs redirect.
- Four breakpoints only: 640, 1024, 1440.
- Accent palettes reduced to 3 (violet default, ocean, graphite); theme light/dark/auto, density, avatars on/off kept. (Old localStorage preferences are not migrated; new defaults apply.)
- Avatar delivery via batch status + plain `<img>` with ETag caching; server keeps Bot API fetcher.
- Landing stays server-rendered as today, moved to apex domain. `/login` becomes a React page on `web.`; `/pay` and `/payments/return` stay server-rendered and are served on both `web.nyaaa.moe` and `stats.nyaaa.moe` (apex redirects to `web.`). Session cookies stay host-only — the Mini App (`stats.*`) and web app (`web.*`) have separate sessions, which is fine because Mini App auth is `initData` and web auth is the `nyan_session` cookie. No `.nyaaa.moe` cookie widening.
- `/analytics` is the all-chats hub (legacy views «Обзор» / «Твои цифры» / «Рейтинги» via `/api/overview?ranking=1`); per-chat analytics lives in chat detail (`/chats/:chatId?section=overview|activity`) with the legacy two-tab split («Обзор и медиа» / «Ритм и события»).
- `/archive` is chat-list-first (`/archive` → `/archive/:chatId`), using existing logical feed / events / history endpoints; no new archive or analytics endpoints.
- Admin console not part of new app; available at `stats.nyaaa.moe/admin`.

## What is left to the builder

- Exact component tree and file breakdown; choice of router mode (declarative vs data) and chart micro-interactions; loading-skeleton shapes.
- Field-by-field mapping of existing API responses (`/api/overview`, `/api/chats/{chat}`, `/api/archive*`, `/api/preferences`, `/api/cards/*`, `/api/import*`, `/api/auth/*`) into typed models, including free-tier response shape and `basic_statistics`.
- Choosing exact card/setting copy in Russian (keep existing terminology: «Чаты», «Архив», «Аналитика», «Настройки», «О данных», «Период», «Показать ещё»).
- Test file layout, npm scripts, Vite config details, CI additions.
- Exact Origin CA issuance mechanics via dashboard/API and rsync/deploy commands; verify BotFather domain when login widget is tested.

## Verification

- `npm run build`, `npm run test` (Vitest) in `web/`; `npm run lint` if configured.
- Python: `.venv\Scripts\python.exe -B -W error::SyntaxWarning -m unittest discover -s tests` green (plus new host-routing/avatar tests).
- Playwright/browser checks at the width matrix, no horizontal overflow, no overlapping fixed nav, screenshots reviewed by owner.
- Production smoke: `https://nyaaa.moe` landing 200, `https://web.nyaaa.moe` app loads + login works, `https://stats.nyaaa.moe` Mini App unchanged; `/api/health` ready; rollback path tested.
