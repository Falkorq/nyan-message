# Web workspace (Vite + React + TypeScript) — Implementation Plan (Part B)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the new desktop-first web workspace in `web/` (Vite + React + TS), ship its build to `business_tools/web_next/`, and roll out `nyaaa.moe` (landing) / `web.nyaaa.moe` (app) / `stats.nyaaa.moe` (Mini App).

**Architecture:** React SPA served at `web.nyaaa.moe` by `business_tools/webapp.py` (Part A), talking to existing same-origin `/api/*` endpoints with cookie session + CSRF header. Feature code owns one screen each under `web/src/screens`, shared primitives under `web/src/components`, API client/queries under `web/src/api`. No UI kit, no Tailwind: CSS Modules over `styles/tokens.css`.

**Tech Stack:** Node 26/npm 11, Vite, React 19, TypeScript strict, React Router, TanStack Query v5, CSS Modules, Vitest + Testing Library, Playwright (existing Python/browser smoke setup for visual matrix).

**Spec:** `docs/superpowers/specs/2026-12-26-web-workspace-redesign-design.md` (Part A plan: `docs/superpowers/plans/2026-12-26-web-domains-and-avatars.md`, tasks 1–7 must be done first).

## Global Constraints

- Web app is browser-cookie auth only on `web.nyaaa.moe` (`credentials: 'same-origin'`); non-GET requests send `X-CSRF-Token` from `GET /api/auth/me` (`me.csrf_token`).
- Breakpoints: only `640px`, `1024px`, `1440px` in media queries. Desktop shell ≥1024 (rail 64px, chat list 340px), tablet 640–1023 (top bar + two panes), mobile <640 (single column + bottom dock with safe-area padding). No horizontal scroll at 320px.
- No Material/UI kit/Tailwind; one token layer (`tokens.css` + `base.css`) and per-component `*.module.css`.
- All Russian UI copy keeps legacy terminology; Inter from `/inter-400.woff2`, `/inter-600.woff2`, `/inter-700.woff2`; brand assets `/nyan-icon.webp`, `/nyan-message-logo.svg`, `/icons.svg` (legacy allowlist).
- Free tier: `/api/overview` returns `membership.plan === 'free'` basic payload (see `basic_stats.basic_statistics` + `webapp.py:418-429`); other Pro endpoints answer 403 `{code:'pro_required'}` — every screen must render a paywall state, never a broken page.
- Legacy static app in `business_tools/web/` stays untouched except Task 5 of Part A (avatar CSS).
- Test commands: `cd web; npm run test` (Vitest), `npm run build`; Python suite `.\.venv\Scripts\python.exe -B -W error::SyntaxWarning -m unittest discover -s tests`.
- `business_tools/web_next/` is the committed build output (Vite `emptyOutDir`); do not put source maps or `node_modules` there. Commit per task (build output committed in Task 14).

## Review Focus

- 320px phone width: bottom dock never overlaps content (`padding-bottom` includes dock + `env(safe-area-inset-bottom)`), long chat names/numbers don't overflow, sheets scroll internally.
- Session expiry mid-session: any API 401 redirects to `/login?next=<current path+search>` without an error loop; after login returns to that same relative path.
- Combined chat rows (same chat under several accounts, `account_id === 0`, `account_ids`, `avatar_account_id`): avatar key collisions, wrong `account=all` vs id in detail/archive queries, pins keyed per account.
- Avatar loading: pending status must poll with backoff and stop on unmount/route change; ready image uses `v=<etag>`; no per-row request storms (batch ≤100, status rate limit 120/min).
- CSRF/abort hygiene: every non-GET (preferences PATCH, card preview/send, import start/cancel/upload, logout, avatar refresh, onboarding) sends `X-CSRF-Token`; in-flight requests abort on filter/route change; polling timers cleared on unmount.

---

### Task 1: Scaffold `web/` (Vite + React + TS + Vitest) and format utilities

**Files:**
- Create: `web/package.json`, `web/vite.config.ts`, `web/tsconfig.json`, `web/tsconfig.node.json`, `web/index.html`, `web/src/main.tsx`, `web/src/App.tsx`, `web/src/vite-env.d.ts`, `web/src/tests/setup.ts`, `web/src/lib/format.ts`, `web/src/lib/format.test.ts`
- Modify: `.gitignore` (add `web/node_modules/`, `web/.vite/`, `web/coverage/`)

**Interfaces:**
- Produces (`web/src/lib/format.ts`): `fmt(n: number | null | undefined): string`, `plural(n: number, one: string, few: string, many: string): string`, `messages(n): string`, `pct(n: number, total: number): string`, `date(value: number | string | null | undefined): string`, `duration(seconds: number | null | undefined): string`, `mskDateTime(ts: number): string`, `mskDay(ts: number): string`.

- [ ] **Step 1: Create project files**
  - `package.json`: `"type":"module"`, scripts `dev: vite`, `build: tsc -b && vite build`, `test: vitest run`, `preview: vite preview`; deps `react`, `react-dom`, `react-router-dom`, `@tanstack/react-query`; devDeps `vite`, `@vitejs/plugin-react`, `typescript`, `@types/react`, `@types/react-dom`, `vitest`, `jsdom`, `@testing-library/react`, `@testing-library/jest-dom`, `@testing-library/user-event`. Install with `npm install`.
  - `vite.config.ts`: `plugins:[react()]`, `build:{outDir:'../business_tools/web_next', emptyOutDir:true, assetsDir:'assets', sourcemap:false}`, `server:{proxy:{'/api':'http://127.0.0.1:8080','/pay':'http://127.0.0.1:8080','/payments':'http://127.0.0.1:8080'}}`, `test:{environment:'jsdom', globals:true, setupFiles:'./src/tests/setup.ts', css:true}`.
  - `index.html`: `<html lang="ru">`, viewport `width=device-width,initial-scale=1,viewport-fit=cover,interactive-widget=resizes-content`, `<meta name="theme-color" content="#f6f5f2">`, title `Nyan message`, favicon `/nyan-icon.webp`, `<div id="root"></div>`, `<script type="module" src="/src/main.tsx"></script>`. **No inline scripts** (CSP `script-src 'self' https://telegram.org`).
  - `src/tests/setup.ts`: import `@testing-library/jest-dom/vitest`; afterEach cleanup + `localStorage.clear()`.
  - `src/main.tsx` / `App.tsx`: temporary `<div>Nyan message</div>`.

- [ ] **Step 2: Write failing tests** in `src/lib/format.test.ts`:
  - `fmt(12345)` matches `toLocaleString('ru-RU')` (assert `12 345` with non-breaking space agnostic: `expect(fmt(12345).replace(/\s/g,' ')).toBe('12 345')`).
  - `messages(1) === '1 сообщение'`, `messages(2) === '2 сообщения'`, `messages(5) === '5 сообщений'`, `messages(11) === '11 сообщений'`, `messages(21) === '21 сообщение'`.
  - `pct(1, 4) === '25%'`, `pct(0, 0) === '0%'`.
  - `duration(45) === '45 с'`, `duration(90) === '2 мин'`, `duration(5400)` → `'1,5 ч'` (ru-RU decimal comma), `duration(172800)` → `'2 дн'`, `duration(null) === 'нет данных'`.
  - `date(0) === 'нет данных'`; `date('2026-12-26')` → `'26 дек.'` (Intl ru-RU short month, timezone Europe/Moscow); `mskDay(1766707200)` equals `date(1766707200)`; `mskDateTime(1766707200)` contains `'26 дек.'` and `':00'` or `','` as produced by `toLocaleString('ru-RU',{timeZone:'Europe/Moscow',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})` (assert exact value computed the same way in the test).

- [ ] **Step 3: Run `npm run test` in `web/`, expect failure (module missing). Implement `format.ts`** porting `business_tools/web/app.js:82-87` with `timeZone:'Europe/Moscow'` and null handling. Re-run tests: pass.

- [ ] **Step 4: Run `npm run build` in `web/`**: emits `business_tools/web_next/index.html` + `assets/index-<hash>.js`; verify index has no inline script. (Do not commit `web_next` yet; Task 14.)

- [ ] **Step 5: Commit**

```powershell
git add .gitignore web/package.json web/package-lock.json web/vite.config.ts web/tsconfig*.json web/index.html web/src
git commit -m "feat(web): scaffold Vite + React + TS workspace with format helpers"
```

---

### Task 2: Design tokens, base styles and theme provider

**Files:**
- Create: `web/src/styles/tokens.css`, `web/src/styles/base.css`, `web/src/lib/theme.tsx`, `web/src/lib/theme.test.tsx`

**Interfaces:**
- `ThemePrefs = { theme: 'auto'|'light'|'dark'; accent: 'violet'|'ocean'|'graphite'; density: 'comfortable'|'compact'; avatars: boolean }`
- `ThemeProvider({children})`, `useTheme(): { prefs: ThemePrefs; setPref<K extends keyof ThemePrefs>(key: K, value: ThemePrefs[K]): void; reset(): void }`; storage key `nyan-web-prefs`.

- [ ] **Step 1: Write `tokens.css`** (`:root` + `:root[data-theme=dark]`, accent overrides `[data-accent=violet|ocean|graphite]`):
  - Light: `--bg:#f6f5f2; --surface:#ffffff; --subtle:#efede8; --subtle-2:#e7e4dd; --text:#1b1a18; --muted:#6b6862; --line:#e3e0d9; --line-strong:#cfcbc2; --accent:#6c4ce0; --accent-ink:#ffffff; --accent-soft:#eee9ff; --ok:#1f7a4d; --warn:#9a6700; --danger:#b42318; --shadow:0 1px 2px rgba(20,18,16,.06); --chart-own:#6c4ce0; --chart-peer:#b8aef0;`
  - Dark: `--bg:#141413; --surface:#1c1c1a; --subtle:#242422; --subtle-2:#2c2c29; --text:#f2f1ed; --muted:#a19e96; --line:#2e2e2b; --line-strong:#3f3e3a; --accent:#9a82ff; --accent-ink:#141218; --accent-soft:#2a2540; --ok:#5bc48f; --warn:#e0b341; --danger:#f07167; --chart-own:#9a82ff; --chart-peer:#5a5282;`
  - Accent ocean `#1f6f8b` / dark `#5cc8e8`; graphite `#3c3c3a` / dark `#c7c5bf`.
  - Layout tokens: `--rail-w:64px; --list-w:340px; --list-w-compact:280px; --topbar-h:56px; --dock-h:60px; --radius-sm:8px; --radius-md:12px; --space-1:4px … --space-8:48px; --font-ui:'Inter',system-ui,sans-serif; --text-xs:12px; --text-sm:13px; --text-base:14px; --text-lg:16px; --text-xl:20px; --text-2xl:28px; --text-3xl:40px; --focus:0 0 0 2px var(--bg),0 0 0 4px var(--accent);`
  - Density: `:root[data-density=compact]{--row-h:48px}` default row height 60px.
- [ ] **Step 2: Write `base.css`**: `@font-face` Inter 400/600/700 (`/inter-400.woff2` etc., `font-display:swap`), box-sizing reset, `body{margin:0;font-family:var(--font-ui);font-size:var(--text-base);background:var(--bg);color:var(--text)}`, `:focus-visible{outline:2px solid var(--accent);outline-offset:2px}`, `.sr-only`, `@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation-duration:.01ms!important;transition-duration:.01ms!important}}`, tabular numerals helper `.tnum{font-variant-numeric:tabular-nums}`.
- [ ] **Step 3: Tests** `theme.test.tsx`: default prefs; `setPref('theme','dark')` sets `document.documentElement.dataset.theme === 'dark'` and persists; invalid stored JSON falls back; `setPref('avatars', false)` persists; auto follows `matchMedia('(prefers-color-scheme: dark)')` (mock matchMedia).
- [ ] **Step 4: Run tests, commit** `feat(web): design tokens and theme provider`.

---

### Task 3: API client, core types and auth context

**Files:**
- Create: `web/src/api/client.ts`, `web/src/api/types.ts`, `web/src/api/auth.tsx`, `web/src/api/client.test.ts`, `web/src/api/auth.test.tsx`

**Interfaces:**
- `class ApiError extends Error { code: string; status: number; retryAfter: number | null }`
- `setCsrfToken(token: string): void`
- `apiFetch<T>(path: string, opts?: { method?: string; query?: QueryParams; body?: unknown; form?: BodyInit; headers?: Record<string,string>; signal?: AbortSignal }): Promise<T>` where `QueryParams = Record<string, string | number | boolean | null | undefined>` (skips null/undefined/empty? keeps empty skipped). Sends `Accept: application/json`, `credentials:'same-origin'`, `cache:'no-store'`; JSON body sets `Content-Type`; non-GET adds `X-CSRF-Token` when token set; `form` is sent raw (used for import XHR replacement — for upload progress use `XMLHttpRequest` in Task 12 instead). On 401 dispatches `window.dispatchEvent(new CustomEvent('nyan:unauthorized'))`. Error JSON `{error, code}` → `ApiError(message, code, status, retryAfter)`; non-JSON → generic Russian message with status.
- `apiFetchBlob(path, opts): Promise<{blob: Blob; headers: Headers}>` (same auth/error behavior, no JSON parse).
- Types: `Account{id:number;name:string}`, `Membership{plan:'free'|'pro';pro_until:number;complimentary:boolean}`, `Pricing{price_rub:string|number;price_stars:number;trial_available:boolean;payment_bot_username:string;web_checkout_enabled:boolean}`, `AuthMe` (fields from `web_auth.py:491-520`), `Preferences{paused:boolean;edits:boolean;deletions:boolean;peers:boolean;own:boolean}`, `ChatRow` (fields from `business_tools/webapp.py:370-379`: `account_id`, `chat_id`, `display_name`, `username`, `total_messages`, `owner_messages`, `peer_messages`, `last_at`, `account_ids`, `avatar_account_id`, `account_name`, `totals_basis`, `undetailed`, `voice`, `voice_seconds`, `voice_missing`, `deleted`, `own_deleted`).
- `AuthProvider({children})` + `useAuth(): {me: AuthMe | null; loading: boolean; refresh(): Promise<AuthMe>; logout(): Promise<void>; logoutAll(): Promise<void>; setEmail(email: string | null): void}`. On authenticated `me`, calls `setCsrfToken(me.csrf_token)`; listens for `nyan:unauthorized` and sets `me.authenticated=false`/null.

- [ ] **Step 1: Tests (failing)**
  - `client.test.ts`: mock `fetch`: GET passes credentials/cache; POST with body adds JSON content-type + CSRF header after `setCsrfToken('abc')`; error `{error:'Нет доступа',code:'pro_required'}` with 403 → rejects with `ApiError{code:'pro_required',status:403}`; 429 with `Retry-After: 5` → `retryAfter===5`; 401 dispatches `nyan:unauthorized` event; query builder omits undefined and encodes values.
  - `auth.test.tsx`: `useAuth` loads `/api/auth/me`; authenticated sets csrf token (verify via a subsequent POST); unauthenticated exposes `loginMethods` (bot_username, telegram_login_enabled, email_login_enabled); `logout()` calls `POST /api/auth/logout` then clears state.
- [ ] **Step 2: Run `npm run test`, expect failures; implement; run tests pass.**
- [ ] **Step 3: Commit** `feat(web): typed API client and auth context`.

---

### Task 4: Router, protected shell, responsive navigation and legacy hash redirects

**Files:**
- Create: `web/src/router.tsx`, `web/src/components/AppShell.tsx`, `AppShell.module.css`, `web/src/components/NavRail.tsx`, `web/src/components/TopBar.tsx`, `web/src/components/BottomDock.tsx`, `web/src/components/LegacyHashRedirect.tsx`, `web/src/router.test.tsx`
- Modify: `web/src/App.tsx`, `web/src/main.tsx`

**Interfaces:**
- Routes: `/login` (public, no shell), `/` → `<Navigate to="/chats" replace>`, protected layout (`RequireAuth`) with children `/chats`, `/chats/:chatId`, `/archive`, `/archive/:chatId`, `/analytics`, `/cards`, `/settings`, `/settings/:panel`, `/info`; `*` → `/chats` (inside RequireAuth).
- `NAV_ITEMS: {to:string; label:string; icon:string; dock?:boolean}[]` = `/chats` Чаты (dock), `/archive` Архив (dock), `/analytics` Аналитика (dock), `/cards` Карточки, `/settings` Настройки (dock), `/info` О данных.
- `useReturnToLogin()` helper: builds `/login?next=` + `encodeURIComponent(location.pathname + location.search)`.

- [ ] **Step 1: Tests** `router.test.tsx` (render `<App>` with `MemoryRouter`/`initialEntries`, mock `useAuth`):
  - Unauthenticated visiting `/chats?period=7` → redirects to login route (`/login?next=%2Fchats%3Fperiod%3D7`).
  - Authenticated `/chats` renders shell: desktop rail links (all 6) and bottom dock (`nav` aria-label «Основные разделы») with 4 items; `/settings` active state (`aria-current="page"`).
  - `/` redirects to `/chats`; unknown `/nope` → `/chats`.
  - `LegacyHashRedirect`: initial `/#archive` under authenticated state navigates to `/archive` preserving search; `#chats` → `/chats`; `#unknown` ignored.
- [ ] **Step 2: Run tests → fail; implement; pass.**
- [ ] **Step 3: Shell CSS**: rail visible ≥1024 (`width:var(--rail-w)`, fixed/sticky left column), hidden <1024; TopBar visible <1024 (brand, horizontal nav on 640–1023, compact title on <640); BottomDock visible `<640px` only, fixed bottom `padding-bottom:max(8px, env(safe-area-inset-bottom))`, height ≥ `--dock-h`; `main` bottom padding `calc(var(--dock-h) + env(safe-area-inset-bottom) + 16px)` below 640px. No other breakpoints.
- [ ] **Step 4: Commit** `feat(web): router, auth guard and responsive app shell`.

---

### Task 5: Avatar batch hook and Avatar component

**Files:**
- Create: `web/src/api/avatars.ts`, `web/src/components/Avatar.tsx`, `Avatar.module.css`, `web/src/components/Avatar.test.tsx`

**Interfaces:**
- `type AvatarState = 'ready'|'pending'|'none'|'forbidden'|'retry'`
- `type AvatarItem = { key: string; account: number; chatId: number; accounts?: number[] }`
- `useAvatarStatuses(items: AvatarItem[]): Record<string, {state:AvatarState; etag:string|null}>` — groups items by `(account, accounts.join(','))`, chunks chats to ≤100 per `/api/avatars/status?account=..&chats=..&accounts=..` request, maps response `items[chatId]`; missing → `{state:'none'}`? No: missing stays `retry`→ better default `{state:'pending'}` while loading; after response missing → `'none'` (unknown chat = no photo). Polls only groups containing `pending` items: delays `[600, 1200, 2000, 3000]` repeating 3000 up to 30 s since first pending; cancels timers/requests on unmount or when items stop being pending.
- `<Avatar chat={{chat_id, account_id? , avatar_account_id?, accounts?}} name={string} size?: 40|48|56 className? />`: `IntersectionObserver` with `rootMargin:'400px'` registers item only when near viewport (fallback: register immediately if observer unavailable); renders `<span class="avatar …" role="img" aria-label={label}>`; when ready: `<img src={`/api/avatars/${chatId}?account=${account}${accounts?'&accounts='+accounts:''}&v=${encodeURIComponent(etag)}`} alt="" width={size} height={size} loading="lazy" decoding="async" />`; otherwise initial letter (first letter of name uppercased). `data-state` attribute for CSS; pending CSS = subtle pulsing dot/ring on avatar (no `…`/`!`/`×` text). Labels: pending «Фото загружается», none «Нет доступной фотографии», forbidden «Фото недоступно по правам Telegram», retry «Фото временно недоступно».

- [ ] **Step 1: Tests** `Avatar.test.tsx`:
  - Mock fetch: first status returns `{items:{'5':{state:'pending',etag:null}}}` then second returns `{items:{'5':{state:'ready',etag:'"abc"'}}}` with fake timers; assert first URL `/api/avatars/status?account=1&chats=5`; after advancing 600ms second poll; then `<img src="/api/avatars/5?account=1&v=%22abc%22">` rendered and no further polls.
  - Batch grouping: 3 items same account → one status call with `chats=1,2,3`; two different accounts → two calls.
  - `none`/`forbidden`/`retry` render initials, `aria-label` matches, container text never contains `…`, `!`, `×` status artifacts.
  - Unmount while pending clears timers (no fetch after unmount).
- [ ] **Step 2: Run tests → fail; implement; pass.**
- [ ] **Step 3: Commit** `feat(web): batched avatar statuses and clean Avatar component`.

---

### Task 6: Login page (`/login`)

**Files:**
- Create: `web/src/screens/LoginPage.tsx`, `LoginPage.module.css`, `web/src/screens/LoginPage.test.tsx`

**Interfaces:**
- Consumes `/api/auth/me` (via `useAuth` / direct fetch with no CSRF), `/api/auth/telegram/start`, `/api/auth/telegram/poll`, `/api/auth/email/login/start`, `/api/auth/email/login/verify`, `/api/auth/telegram/widget/callback`.
- `sanitizeNext(raw: string | null): string` → `/chats` unless starts with single `/` and not `//` and no `\\` (same rule as `web_auth._safe_next`).
- Visual: two-column desktop (≥1024): left brand panel (logo `/nyan-message-logo.svg`, tagline, link to `https://nyaaa.moe`), right auth card max-width 420px; on <640 single column with brand header. Tabs/segments: «Telegram» and «Почта». Telegram panel: widget slot (injected `<script src="https://telegram.org/js/telegram-widget.js?22" data-telegram-login={bot_username} data-size="large" data-radius="12" data-request-access="write" data-auth-url={`${location.origin}/api/auth/telegram/widget/callback?next=${encodeURIComponent(next)}`}>`) when `telegram_login_enabled`; divider «или»; button «Войти через бота» (calls `/api/auth/telegram/start` POST → stores `bot_url` link + `token`, opens new tab, polls `/api/auth/telegram/poll?token=` every 2000ms; statuses `authenticated` → navigate(next, {replace:true}); `denied`/`expired`/`consumed` stop polling and show Russian messages from `site_app.js:86-95`). Email panel: email start/verify forms (same copy/flow as `site_app.js:108-144`), disabled with note if `email_login_enabled` false (smtp not configured). `login_error=1` query shows Telegram error message. On mount if `me.authenticated` → `navigate(next,{replace:true})`.

- [ ] **Step 1: Tests** (mock `fetch`, fake timers): unauthenticated renders widget script with exact `data-auth-url` including encoded next; `next=//evil.com` sanitized to `/chats`; bot flow creates start POST, polls and navigates on `authenticated` and stops on `denied`; email start then verify calls correct JSON bodies and navigates; already authenticated redirects immediately; `login_error=1` shows message; unmount clears poll timer.
- [ ] **Step 2: Run tests → fail; implement; pass.**
- [ ] **Step 3: Commit** `feat(web): React login page with Telegram, bot and email flows`.

---

### Task 7: Chats overview screen and chat list column

**Files:**
- Create: `web/src/screens/ChatsPage.tsx`, `ChatsPage.module.css`, `web/src/features/chats/ChatListColumn.tsx`, `ChatRow.tsx`, `web/src/api/overview.ts`, `web/src/lib/pins.ts`, `web/src/components/PeriodControl.tsx`, `KpiStrip.tsx`, `ActivityChart.tsx`, `web/src/screens/ChatsPage.test.tsx`

**Interfaces:**
- `PERIODS: {value:'today'|'7'|'30'|'all'|'month'; label:string}[]` = legacy labels (Сегодня, 7 дней, 30 дней, Всё время, Прошлый месяц).
- `PINS` helpers: `readPins(): string[]` (localStorage `nyan-pins`), `pinKey(chat): string` = `${chat.avatar_account_id ?? chat.account_id}:${chat.chat_id}`, `contactPinKeys(chat)`, `togglePin(chat)`.
- `buildOverviewQuery(state): URLSearchParams` with keys `ranking` (`'1'` on analytics else `'0'`), `period`, `account` (selected account id or `'all'`/empty), `q`, `sort` (`recent|messages|peer_messages|voice|...`), `pins` (comma list joined), `favorites`, `offset`. Matches `business_tools/web/app.js:231` and `webapp.py:431-438`.
- `useOverviewQuery(params)` — TanStack Query key `['overview', params]`, `staleTime: 20_000`, `placeholderData: keepPreviousData`.
- Overview screen `/chats`: reads/writes URL search params (`period` default `'30'`, `account`, `q`, `sort`, `favorites`, `offset`); initial period suggestion: if `overview.recommended_period` in `['7','all','30']` and user hasn't touched period → switch once (legacy `app.js:427-431`). Layout: toolbar row (page title «Чаты», account selector if >1, period control, refresh button); KPI strip (messages, own, peer, active chats, plus voice/deleted if present in `overview` payload; read exact keys from `enrich_overview` in `business_tools/web_metrics.py`); `ActivityChart` (SVG area/lines for own vs peer with legend, accessible summary text, hover/keyboard tooltip optional); «Топ чатов» (compact table of `top_chats` top 5 linking to chats); main chat list column: search input (placeholder «Найти собеседника», `/` shortcut focuses), filter chips «Все» / «Закреплённые», sort select (По дате / По сообщениям), chat rows (avatar via Task 5, name, `@username` if present, «Общались {date(last_at)}», count `messages(total_messages)` right aligned, pin marker), «Показать ещё» when `pagination.has_more` (loads next offset and appends via `useInfiniteQuery` or offset state; query keys include offset). Free plan (`overview.membership?.plan === 'free'`): render compact basic stats from `overview` (three summary numbers) + paywall card; do not call chat list/avatars (no Pro endpoints).
- Selected chat route `/chats/:chatId` stays in same shell (detail screen Task 8).

- [ ] **Step 1: Tests** `ChatsPage.test.tsx` with `QueryClientProvider` + `MemoryRouter` + mocked fetch:
  - Initial request `/api/overview?…period=30…`; changing period via button «7 дней» updates URL and triggers new query with `period=7`.
  - Typing search debounced 250ms updates `q` query; sort/favorites update query params.
  - Free payload renders paywall + upgrade link (`/pay` if `pricing.web_checkout_enabled` else `https://t.me/<payment_bot_username>?start=pay`), no avatar status requests.
  - Pro payload renders chat rows, pinned first (localStorage pins), «Показать ещё» fetches `offset=50`; search with no matches shows empty state «Ничего не найдено».
  - `buildOverviewQuery` unit cases incl. pins joined and `favorites=1`.
- [ ] **Step 2: Run tests → fail; implement; pass.**
- [ ] **Step 3: CSS**: desktop two-column (list `--list-w` sticky full height under top area, content scrolls), tablet 640–1023 list 280px + content, <640: `/chats` shows list page only (no chart/KPI? Decision: on mobile the list is primary; overview summary is accessible via `/analytics` or a compact collapsible header above list; keep mobile list full-screen with toolbar, chart hidden below 640 to avoid scroll trap). Implement with media queries and verify no horizontal overflow in Task 14.
- [ ] **Step 4: Commit** `feat(web): chats overview with KPI strip, chart and chat list`.

---

### Task 8: Chat detail screen (`/chats/:chatId`)

**Files:**
- Create: `web/src/screens/ChatDetailPage.tsx`, `ChatDetailPage.module.css`, `web/src/api/detail.ts`, `web/src/lib/csv.ts`, `web/src/screens/ChatDetailPage.test.tsx`, `web/src/lib/csv.test.ts`

**Interfaces:**
- `useChatDetailQuery({chatId, account, period, side, section, page})`: GET `/api/chats/{chatId}` with `account` (`all` for combined / numeric id), `period`, `side` (`both|o|p`), `section` (`'words'` when tab is `overview`, `'activity'` when tab is `activity` — mirrors `app.js:437`), `page`.
- Detail tabs exactly two: `{overview:'Обзор и медиа', activity:'Ритм и события'}` (matches `app.js:81`); URL query `section=overview|activity` (default overview), `period`, `account`, `side`.
- `buildChatCsv(detail): string` port of `app.js:948` `exportChat` with CSV formula injection guard (`= + - @ \t \r` prefixed `'`), BOM not required; `downloadCsv(filename, text)` creates Blob + anchor click.
- Screen sections:
  - Header card: back button (mobile/tablet; goes to `/chats` keeping list query or `-1`), Avatar, `h1` name, @username if present, account chip, actions menu: «Карточка» (navigate `/cards?chat=<chatId>&account=<account>`), «Скачать CSV», «Архив переписки» (`/archive/:chatId?account=…`), pin toggle.
  - Tab «Обзор и медиа»: hero totals (messages, days, own vs peer split track with `role="img"` aria-label), `ActivityChart` by days, last message row, records/lengths panel, media panel (`media` counts from payload; consult legacy `detailOverview`/`detailMedia`), collapsible daily table (details/summary «Таблица по дням»), side selector (`both|o|p`: «Оба автора / Ты / Собеседник»).
  - Tab «Ритм и события»: replies panel (median/mean/count per side, «Все показатели ответов» opens data sheet), weekday bars + hours panel, period comparison panel, deletions/edits per side with imported-history note when `imported_messages > 0`, coverage notes. Use exact Russian copy from `app.js:753-773`.
  - Loading: skeleton layout (not full-screen spinner); 404 → empty state «Чат не найден» + back; 403 `pro_required` → paywall; 409 → refetch.

- [ ] **Step 1: Tests** `csv.test.ts` (quotes, commas, newlines, formula guard `'=1+1'` → `"'=1+1"` wrapped in quotes, header rows include name/period) and `ChatDetailPage.test.tsx`: fetch URL includes `section=words&side=both&account=all` for combined; switching tab to activity requests `section=activity`; side selector updates `side=o`; back link; action menu links to cards/archive; CSV download invoked with data; free 403 shows paywall; not found shows empty state.
- [ ] **Step 2: Implement; tests pass; commit** `feat(web): chat detail screen with analytics panels and CSV export`.

---

### Task 9: Analytics hub (`/analytics`)

**Files:**
- Create: `web/src/screens/AnalyticsPage.tsx`, `AnalyticsPage.module.css`, `web/src/screens/AnalyticsPage.test.tsx`

**Interfaces:**
- Views (query `view=summary|mine|rankings`, default `summary`): «Обзор», «Твои цифры», «Рейтинги» — same data source `GET /api/overview?ranking=1&period=…&account=…&sort=…` (existing endpoint; read legacy `renderAnalytics`/ranking helpers in `app.js` for exact fields: `rank_comparison`, `ranking`, `summary`, chart data). Controls: period, account, side (for rankings), metric select (`total_messages|peer_messages|voice|voice_seconds|deleted|own_deleted`), «Показать ещё» for ranking rows (`rankVisible` batch 50). Chat picker input (reuses overview chat search or local filter over loaded chats) navigates to `/chats/:chatId?account=…`.
- Free plan → paywall view; 403 `pro_required` → same.

- [ ] **Step 1: Tests**: switching view updates URL and reuses cached overview query (one fetch per params); ranking metric select sends `sort=messages|peer_messages|voice|voice_seconds|deleted|own_deleted`; «Открыть чат» navigates to detail route; free payload shows paywall.
- [ ] **Step 2: Implement; tests pass; commit** `feat(web): all-chats analytics hub with rankings`.

---

### Task 10: Archive (`/archive`, `/archive/:chatId`)

**Files:**
- Create: `web/src/screens/ArchivePage.tsx`, `ArchivePage.module.css`, `web/src/api/archive.ts`, `web/src/screens/ArchivePage.test.tsx`

**Interfaces:**
- Endpoints (see `business_tools/web_archive.py`): list chats `GET /api/archive?feed=logical&account=<id|all>&mode=all|edits|deletions&chat_q=<str>&cursor=<c>` (for combined account, check `web_archive.py:70-98` for exact `account`/`feed` rules); per-chat entries `GET /api/archive?feed=logical&account=…&chat=<chat_id>&q=<str>&mode=…&cursor=…` (logical search requires chat); events journal `GET /api/archive?account=…&chat=…&events=1&q=…&mode=…&cursor=…`; history `GET /api/archive/{history_entry}/history?account=…`; emoji `GET /api/archive/emoji/{emoji}?poster=1` (cookie auth, used as `<img src>`).
- `/archive`: chat list with search (`chat_q`), mode segmented (Все / Правки / Удаления), rows (Avatar?— use `<Avatar>` with chat fields from row); click → `/archive/:chatId?account=…&mode=…`. Desktop keeps left chat column and entries pane right (or route-based two-pane); <640 route-based full-screen list then entries.
- `/archive/:chatId`: back to archive list, chat header, search input, mode filter, entry list (record text via `archiveEntityText` equivalents—body_state `ready|not_saved|unavailable`, entities/links rendered safely as text, media attachment label, edit/delete labels, history expandable lazily fetching versions with «Показать ещё версии»). No raw `innerHTML` for user content.

- [ ] **Step 1: Tests**: `/archive` requests `feed=logical` list, `chat_q` input changes query, clicking chat navigates to `/archive/5?account=1&mode=all`; `/archive/5` requests entries with `q`/`mode`; history button fetches `/api/archive/9/history` and renders versions; `not_saved` body renders «Текст не сохранён» (copy from `archive.js`); empty state.
- [ ] **Step 2: Implement; tests pass; commit** `feat(web): archive browse and entry history`.

---

### Task 11: Cards builder (`/cards`)

**Files:**
- Create: `web/src/screens/CardsPage.tsx`, `CardsPage.module.css`, `web/src/screens/CardsPage.test.tsx`

**Interfaces:**
- Endpoint semantics from `business_tools/web/cards.js`:
  - Preview: `POST /api/cards/preview?period=&account=&metric=&chat=` JSON `{template:'summary'|'top', title, style:'dark'|'light', palette, hide_names, hide_avatars}` → 200 `image/png` + header `X-Card-Token`, `X-Card-Missing-Avatars`, `X-Card-Failed-Avatars`; 202 JSON `{state:'loading_avatars', loaded, total}` → retry after 2s showing progress; 429 → retry after `Retry-After`; 403 `pro_required` → paywall.
  - Send: `POST /api/cards/send` JSON `{token}` → success shows «Карточка в твоём чате с ботом.» + link to bot (`https://t.me/{bot_username}` from overview `bot_username`).
  - Download PNG / Web Share (if `navigator.canShare({files})`).
- Route `/cards` (query prefill from chat detail: `chat`, `account`); form fields: template, period, metric (only top), title, hide names/photos toggles, style, palette, account (hidden when prefilled chat); preview area (img blob URL revoked on replace/unmount) with placeholder card; auto-preview debounce 400ms after first render; status note (aria-live).

- [ ] **Step 1: Tests**: initial preview POST with expected query/body + CSRF; 202 flow retries and eventually renders blob image (mock URL.createObjectURL); hide_names sets body; send uses token; download creates anchor (`URL.createObjectURL` mock); error message shown; 403 shows paywall.
- [ ] **Step 2: Implement; tests pass; commit** `feat(web): card builder with preview, download and send`.

---

### Task 12: Settings (notifications, data/import, account, appearance, Pro) and Info

**Files:**
- Create: `web/src/screens/SettingsPage.tsx`, `SettingsPage.module.css`, `web/src/features/settings/NotificationsPanel.tsx`, `AccountPanel.tsx`, `AppearancePanel.tsx`, `ImportPanel.tsx`, `web/src/screens/InfoPage.tsx`, `web/src/screens/SettingsPage.test.tsx`

**Interfaces:**
- Settings route `/settings/:panel?` (`notifications` default on desktop; mobile `/settings` menu list → panel). Panels:
  - **Уведомления**: GET `/api/preferences` (public/basic path, allowed for free: returns `{paused,edits,deletions,peers,own}` — see `business_tools/web_preferences.py`); switches PATCH `{key:boolean}` with CSRF; disabled state when product unavailable (503); optimistic update with rollback + error note; «Повторить загрузку» on error.
  - **Данные и импорт**: connection states (`overview.connection_states`: account name + status; inspect legacy `renderConnectionSettings`/`connection_states` in `app.js` for fields), buttons/links: open bot management (`https://t.me/{bot_username}?start=manage` — check legacy `botAction('manage')` mapping around `app.js:134-150`), refresh avatars (`POST /api/avatars/refresh?account=…`, 429 → «Фото уже обновляются. Повтори через минуту.»), and `<ImportPanel/>`: GET `/api/import` current job; upload via `XMLHttpRequest` POST `/api/import/preview?account=<id>` with raw JSON file (accept only `.json`, ≤ 95 MB), header `X-CSRF-Token`, upload progress; states `reading|preview|importing|done|stopped|error`; confirm start `POST /api/import/{id}/start`; cancel/stop `DELETE /api/import/{id}`; poll GET `/api/import` every 1000 ms reading, 3500 ms importing; preview summary + «Открыть чат» (navigate `/chats/{chat_id}?account=…&period=all`). Copy from `import.js:37-48`.
  - **Аккаунт и вход**: show email binding status from `auth.me` (`email`, `email_verified_at`); bind form: `POST /api/auth/email/bind/start {email}` → `POST /api/auth/email/bind/verify {email, code}`; unbind `DELETE /api/auth/email`; «Выйти из браузера» (`logout`) → `/login`; «Выйти на всех устройствах» (`logoutAll`); links «Оплатить Pro на сайте» (`/pay` when `pricing.web_checkout_enabled`), «Главная страница» (`https://nyaaa.moe`).
  - **Оформление**: `useTheme` controls (theme auto/light/dark, accent 3, density comfortable/compact, photos on/off), «Обновить аватарки» (calls POST refresh; disabled when photos off), reset (`reset()`), version line from `import.meta.env`/package build time, «Перезагрузить приложение» (reload with cache-busting query `?v=Date.now()` via `location.replace`).
  - **Pro**: membership status (plan, pro_until formatted MSK date, complimentary), pricing from overview, action: if `pricing.web_checkout_enabled` → `/pay`; else if `payment_bot_username` → `https://t.me/{payment_bot_username}?start=pay`; else show bot manage hint. In admin/owner? no.
  - **Info** `/info`: what data is stored, retention summary text (reuse copy from legacy info screen / `USER_GUIDE.md`), links to `https://nyaaa.moe/privacy`, `/terms`, `/help`; support/bot links.
- CSRF note: all PATCH/POST/DELETE via `apiFetch` (auto header), XHR import sets `X-CSRF-Token` explicitly.

- [ ] **Step 1: Tests** `SettingsPage.test.tsx`: notification toggle PATCH body `{paused:true}` + rollback on 500; import upload validates extension/size and posts XHR with CSRF header (mock XHR), preview → start → poll done; email bind/unbind calls endpoints; logout redirects `/login`; appearance theme changes html dataset; free user sees Pro panel pricing/CTA; avatar refresh 429 shows cooldown message.
- [ ] **Step 2: Implement; tests pass; commit** `feat(web): settings panels, import flow and info page`.

---

### Task 13: Error states, paywall, onboarding, accessibility pass

**Files:**
- Create: `web/src/components/States.tsx`, `States.module.css`, `web/src/components/Paywall.tsx`, `web/src/components/Sheet.tsx`, `web/src/screens/States.test.tsx`
- Modify: screens as needed to use shared `Skeleton`, `EmptyState`, `ErrorState`, `Paywall`; `App.tsx` (onboarding trigger).

**Interfaces:**
- `Sheet({open, onClose, title, children})`: `<dialog>`-like focus trap (open focuses first focusable/close button; Escape closes; restores focus; `aria-modal="true"`, `role="dialog"`, labelled by title id); lock body scroll while open.
- `Paywall({title?, note?})`: card with copy «Эта функция доступна в Pro», plan price from pricing (RUB/Stars) if passed, actions: «Оформить Pro» (link `/pay` or payment bot URL), «Мой тариф» (`/settings/pro`).
- `ErrorState({title, message, onRetry})`; `EmptyState({title, note, action?})`; `Skeleton` blocks.
- Pro onboarding: when `overview.pro_onboarding_needed && overview.membership.plan==='pro'` and `localStorage['nyan-pro-guide:'+actor]` not seen and `/api/pro-onboarding` not marked — show a dismissible dialog summarizing Pro features; «Понятно» POSTs `/api/pro-onboarding` (CSRF) and sets localStorage; copy from legacy `showProOnboarding` in `app.js` (search `pro_onboarding_needed`/`showProOnboarding`).

- [ ] **Step 1: Tests** `States.test.tsx`: Sheet Escape closes and focus returns; Paywall links based on pricing (web checkout → `/pay`, else bot URL); onboarding dialog appears only when needed and marks seen after POST; ErrorState retry callback; 401 event from apiFetch triggers redirect in RequireAuth integration test.
- [ ] **Step 2: Implement; tests pass; commit** `feat(web): shared states, paywall, sheet and pro onboarding`.

---

### Task 14: Production build, Python serving integration, Playwright matrix and docs

**Files:**
- Modify: `business_tools/web_next/` (built output from `npm run build`), `tests/test_host_routing.py` (real asset checks), `business_tools/webapp.py` (only if build layout differs from Part A assumptions), `deploy/README.md`, `docs/*`/READMEs (domain table, dev/build instructions), Playwright/browser smoke script (existing browser smoke tests under `tests/`).
- Create: `web/README.md` (dev: `npm install`, `npm run dev`, proxy to local app; build committed to `business_tools/web_next`).

- [ ] **Step 1: Build**: `cd web; npm run test; npm run build`; verify `business_tools/web_next/index.html` references `/assets/index-<hash>.js` and `/assets/index-<hash>.css`, no inline scripts, no source maps.
- [ ] **Step 2: Python test additions** in `tests/test_host_routing.py`: on `web.nyaaa.moe`, `GET /` contains `id="root"` and `/assets/index-`; fetch the discovered `/assets/index-<hash>.js` → 200 `javascript` + `Cache-Control: public, max-age=31536000, immutable`; `/chats/42/deep` → index HTML; legacy `/inter-400.woff2` still served on web host; `GET /assets/../webapp.py` → 404. Run `tests.test_host_routing` and full suite OK.
- [ ] **Step 3: Playwright visual matrix** (reuse browser automation; add script under `tests/` or `scripts/` per existing browser test conventions — check `tests/browser_*` for how they launch). Capture and inspect screenshots for: viewports `320x568`, `360x740`, `390x844`, `430x932`, `768x1024`, `1024x768`, `1280x800`, `1440x900`, `1920x1080`; screens: `/login`, `/chats`, `/chats/:id` (both tabs), `/analytics`, `/archive`, `/archive/:id`, `/cards`, `/settings` (each panel), `/info`; themes light + dark on 390/1440. Assert no horizontal overflow (`document.documentElement.scrollWidth <= innerWidth`), bottom dock bounding box doesn't intersect last content/scroll end has ≥16px gap, header not overlapping; verify via screenshot inspection. Fix visual issues found (all CSS in `web/src`, rebuild). Document commands/results.
- [ ] **Step 4: Update docs**: root `README.md`/`README.ru.md` (project layout `web/`, domains, new test counts), `deploy/README.md` (build `web_next`, `/var/www/nyan-web`, hosts), design doc status note if needed.
- [ ] **Step 5: Commit** `feat(web): production build, host serving tests, visual matrix and docs`. Push to origin.

---

### Task 15: Rollout to production (manual ops, executed by lead)

**Files (server-side, not in git except docs/REPORT):** `/etc/nginx/`, `/etc/nginx/ssl/nyan/`, `/opt/nyan/.env`, `/var/www/nyan*`, Cloudflare zone `nyaaa.moe`.

- [x] **Step 1: Backup**: on VPS `ssh nyan`: copy `/etc/nginx/sites-available/nyan.conf`, `/etc/nginx/ssl/nyan/*`, `/opt/nyan/.env` to `/root/nyan-backup-20261226/`; take sqlite backup snapshot to `/opt/nyan/backups/auto/` (existing `nyan-backup.sh` or `.backup`) before deploy. *(done: snapshot `messages-20261226T133843Z.sqlite3.zst`, 263 MB)*
- [x] **Step 2: Origin certificate**: issue Cloudflare Origin CA cert (Cloudflare dashboard → SSL/TLS → Origin Server) with SAN `nyaaa.moe`, `www.nyaaa.moe`, `web.nyaaa.moe`, `stats.nyaaa.moe`; install `origin.pem`/`origin.key` into `/etc/nginx/ssl/nyan/`; `openssl x509 -noout -ext subjectAltName` verify all four. *(done: SAN `*.nyaaa.moe`, `nyaaa.moe` covers all four; RSA 15 years; key pair verified)*
- [x] **Step 3: Deploy code + static**: sync changed Python modules, `business_tools/web_next/` → `/var/www/nyan-web/` (contents: `index.html`, `assets/`), legacy `business_tools/web/` updates → `/var/www/nyan/` (as current deploy does), ensure ownership; update `/opt/nyan/.env` add `WEB_URL=https://web.nyaaa.moe`, `PUBLIC_SITE_URL=https://nyaaa.moe` (keep `WEBAPP_URL=https://stats.nyaaa.moe`); `sudo -u nyan /opt/nyan/.venv/bin/python -m py_compile ...` sanity; restart `nyan.service`; check `journalctl -u nyan -n 50` and local health/auth check — app ready only when health check expected. *(done: `/api/health` and `/api/avatars/status` require auth → 401; app active and listening)*
- [x] **Step 4: nginx**: install `deploy/nginx-nyan.conf` as `/etc/nginx/sites-available/nyan.conf` (+ `deploy/nginx-cloudflare-realip.conf` as `/etc/nginx/conf.d/00-cloudflare-realip.conf`), `nginx -t`, `systemctl reload nginx`; test locally `curl -sk --resolve ...` with Host headers for `web.nyaaa.moe` SPA, `nyaaa.moe` landing, `www` 301, `stats.nyaaa.moe` legacy.
- [x] **Step 5: Cloudflare (via logged-in dashboard session)**: created `A web → 79.182.59.130` proxied; updated `A @` and `A www` → `79.182.59.130` proxied; deleted Worker routes `nyaaa.moe/*` and `www.nyaaa.moe/*` (kept script `nyaaa-moe`); enabled Always Use HTTPS; MX/TXT/wildcard/quest untouched — verified via zone API afterwards.
- [x] **Step 6: Smoke**: external checks all passed (apex landing 200, `www` 301 → apex, `/app`/`/login`/`/pay` 302 → `web.*`, `web.nyaaa.moe/chats` 200 SPA, immutable assets, `web.nyaaa.moe/pay` 200, `stats.nyaaa.moe` Mini App + `/pay` 200, HTTP→HTTPS 301). Real-browser open of `/login` and `/pay` rendered; the only console entry is Cloudflare's injected inline bot-detection script blocked by CSP (harmless). End-to-end login with a live Telegram account/email OTP was not performed here: **BotFather `/setdomain` → `web.nyaaa.moe` remains an owner action**, and SMTP is not configured in production (`smtp_configured:false`), so email OTP stays disabled.
- [x] **Step 7: Docs/Report**: rollout log, smoke evidence, remaining manual steps and rollback are in [`docs/WEB_WORKSPACE_ROLLOUT.md`](../../WEB_WORKSPACE_ROLLOUT.md).

---

## Notes for implementers

- Legacy behavior source of truth while porting: `business_tools/web/app.js` (overview/detail/analytics/shell), `archive.js`, `cards.js`, `import.js`, `pages.js`, `site_app.js` (login/pay), `business_tools/webapp.py`, `web_metrics.py`, `web_archive.py`, `web_preferences.py`, `export_web.py`, `web_cards.py`, `site_pages.py`.
- Do not import legacy CSS/JS into `web/`; only tokens/base and assets. Legacy files remain only for `stats.nyaaa.moe`.
- When a dashboard/screen copy is not specified in the task, reuse the exact Russian copy from legacy JS rather than inventing new wording.
