# Web workspace rollout — 2026-12-26

Production rollout of the domain split and the React web workspace
(`web.nyaaa.moe`) described in
[`plans/2026-12-26-web-workspace-react.md`](superpowers/plans/2026-12-26-web-workspace-react.md) (Task 15).

## Summary

| Host | Result |
|---|---|
| `https://nyaaa.moe` | Landing and public pages served by the Python app behind nginx; `/app`, `/login`, `/pay` 302 to `web.nyaaa.moe` |
| `https://www.nyaaa.moe` | nginx 301 to `https://nyaaa.moe` (path and query preserved) |
| `https://web.nyaaa.moe` | React SPA from `/var/www/nyan-web` (assets) + app SPA shell; `/login`, `/pay`, `/payments/return`, `/api/*` on the same host |
| `https://stats.nyaaa.moe` | Legacy Mini App and `/admin` unchanged (VPS origin, same nginx `stats` server) |

## Pre-deploy backup (VPS)

- `/root/nyan-backup-20261226/` (`0700`, root): previous `nyan.conf`, `ssl/origin.pem`, `ssl/origin.key`, copy of `/opt/nyan/.env` (contains secrets — never commit or archive off-host unencrypted).
- Fresh consistent SQLite snapshot via `/usr/local/bin/nyan-backup.sh`:
  `/opt/nyan/backups/auto/messages-20261226T133843Z.sqlite3.zst` (263 MB). Earlier nightly snapshot `messages-20261226T060825Z.sqlite3.zst` kept for rotation.

## Application deploy

- Copied Python modules to `/opt/nyan/` (`nyan:nyan 0644`):
  `site_urls.py` (new), `web_auth.py`, `site_pages.py`, `public_pages.py`,
  `billing.py`, `billing_web.py`, `payment_bot.py`, `business_tools/webapp.py`.
- Built React bundle `business_tools/web_next/` (`index.html`,
  `assets/index-P-6B7r-q.js`, `assets/index-DdFawa0w.css`) copied to
  `/opt/nyan/business_tools/web_next/` (`nyan:nyan`) and mirrored to
  `/var/www/nyan-web/` (`root:root`, dirs 0755, files 0644).
- Legacy CSS `polish.css`, `redesign.css` copied to both `/opt/nyan/business_tools/web/`
  and `/var/www/nyan/` (avatar indicator fix for the Mini App).
- `/opt/nyan/.env` (mode 0600, `nyan:nyan`) appended:
  `WEB_URL=https://web.nyaaa.moe`, `PUBLIC_SITE_URL=https://nyaaa.moe`;
  existing `WEBAPP_URL=https://stats.nyaaa.moe`, `WEBAPP_HOST=127.0.0.1`,
  `WEBAPP_PORT=8080` unchanged (Mode A: nginx terminates TLS).
- `py_compile` of all changed modules passed as user `nyan`;
  `systemctl restart nyan` at 16:41 MSK → `active`, listening on `127.0.0.1:8080`.

## TLS and nginx

- New Cloudflare Origin CA certificate (RSA, 15 years, issued 2026-12-26):
  SAN `*.nyaaa.moe`, `nyaaa.moe` — covers apex, `www`, `web`, `stats`.
  Installed as `/etc/nginx/ssl/nyan/origin.pem` and `origin.key`
  (`0600 root:root`); private key checked to match the certificate, and the
  certificate was not exported anywhere except the VPS and the temporary
  local install files (removed after upload).
- `/etc/nginx/sites-available/nyan.conf` replaced with `deploy/nginx-nyan.conf`
  (apex landing, `www` 301, `web` SPA + `/assets/` from `/var/www/nyan-web`,
  `stats` legacy Mini App). `X-Forwarded-For` is overwritten with `$remote_addr`.
- `/etc/nginx/conf.d/00-cloudflare-realip.conf` installed from
  `deploy/nginx-cloudflare-realip.conf` (Cloudflare IP ranges +
  `real_ip_header CF-Connecting-IP`) so `$remote_addr` is the real client.
- `nginx -t` OK, `systemctl reload nginx` OK. Local `curl --resolve` checks with
  Host headers passed before DNS switch (SPA, immutable asset headers,
  landing, `www` 301, `/app` 302, stats app, `/pay` on both hosts).

## Cloudflare zone `nyaaa.moe` (zone id `8534bcf771c69e998f67fc0ea0248aa1`)

- DNS (all proxied, TTL auto):
  - `A nyaaa.moe` → `79.182.59.130` (was `192.0.2.0`)
  - `A www.nyaaa.moe` → `79.182.59.130` (was `192.0.2.0`)
  - `A web.nyaaa.moe` → `79.182.59.130` (new, id `4a803a805ef69805ad315fb9abc23729`)
  - `A stats.nyaaa.moe` → `79.182.59.130` (unchanged)
  - `A quest.nyaaa.moe` → `79.182.59.130` (unchanged)
  - `CNAME *.nyaaa.moe` → `pixie.porkbun.com` (unchanged wildcard)
  - MX/TXT/DKIM records unchanged.
- Worker routes removed from the zone: `nyaaa.moe/*` and `www.nyaaa.moe/*`
  (both were bound to script `nyaaa-moe`). The `nyaaa-moe` script itself was kept.
- SSL/TLS: mode `strict` (unchanged), min TLS 1.2 (unchanged), Automatic HTTPS
  Rewrites on (unchanged), **Always Use HTTPS switched on**.
- Universal SSL / edge certificate verification active for `*.nyaaa.moe`.

## Post-switch smoke checks (external)

- `http://nyaaa.moe/`, `http://web.nyaaa.moe/chats`, `http://www.nyaaa.moe/` → 301 to HTTPS.
- `https://nyaaa.moe/` → 200 landing (`landing.css`), `https://nyaaa.moe/privacy` → 200, `robots.txt`/`sitemap.xml` → 200 with canonical `nyaaa.moe` URLs.
- `https://www.nyaaa.moe/?x=1` → 301 `https://nyaaa.moe/?x=1`.
- `https://nyaaa.moe/app` → 302 `https://web.nyaaa.moe/chats`; `https://nyaaa.moe/pay?provider=x` → 302 `https://web.nyaaa.moe/pay?provider=x`; `https://nyaaa.moe/login?next=/pay` → 302 `https://web.nyaaa.moe/login?next=/pay`.
- `https://web.nyaaa.moe/chats` and `/login` → 200 SPA (`data-web-next`, `/assets/index-P-6B7r-q.js` + `index-DdFawa0w.css`).
- `https://web.nyaaa.moe/assets/index-P-6B7r-q.js` → 200 `application/javascript`, `cache-control: public, max-age=31536000, immutable`.
- `https://web.nyaaa.moe/pay` → 200 `data-site-page="pay"`; `https://web.nyaaa.moe/payments/return` → 200.
- `https://web.nyaaa.moe/api/auth/me` → 200 JSON (`authenticated:false`, `bot_username: nya_app`, `telegram_login_enabled:true`, `smtp_configured:false`); `/api/overview` and `/api/avatars/status` unauthenticated → 401 JSON.
- `https://stats.nyaaa.moe/`, `/app`, `/pay`, `/payments/return`, `/login` → 200 (legacy Mini App intact; `/app` contains `nyan-build`).
- Real browser opened `https://web.nyaaa.moe/login` and `https://web.nyaaa.moe/pay`: SPA rendered, CSP applied. The only console error is Cloudflare's own injected inline bot-detection script (`/cdn-cgi/challenge-platform/...`) being blocked by `script-src 'self' https://telegram.org` — harmless, no page functionality affected.

## Hotfix 2026-12-26 ~17:15 MSK — login flicker / `/api/auth/me` loop

After rollout, bot login (and email OTP) could enter a redirect loop: `LoginPage`
navigated to `/chats` after the poll returned `authenticated`, but `AuthProvider`
still held the stale anonymous `me`, so `RequireAuth` bounced back to
`/login?next=%2Fchats`. `LoginPage` remounted every ~110 ms and re-fetched
`/api/auth/me` (~500 calls/min per tab); the screen flickered until a full reload.

Fix (`web/src/screens/LoginPage.tsx`): the page now consumes the shared
`AuthProvider` state (`me`, `loading`, `loginMethods`) instead of a private
`/api/auth/me` copy, and calls `await refresh()` before navigating after bot poll
or email verification, so `RequireAuth` sees `authenticated:true` immediately.
Regression tests: `LoginPage.test.tsx` covers the bot flow through `RequireAuth`
(2 `/api/auth/me` calls, no bounce) and email verify refresh. Build:
`index-DIWV01wO.js` + `index-DXP8g-PG.css`, deployed to both `web_next` copies.

## Design pass 2026-12-26 ~17:40 MSK — M3 Expressive language and less copy

Feedback on the first web build: too dull/monochrome, no accent; tab pills looked
alike and the eye did not know where to look; secondary/primary copy was treated
the same, with explanatory paragraphs where the UI should be self-evident; and the
new mobile web layout felt generic compared with the long-built M3 Expressive
Mini App (the Mini App on `stats.nyaaa.moe` itself was **not** rewritten).

Changes in `web/`:

- Tokens switched to the lavender Material 3 Expressive palette used by the Mini App
  (`#f6f1fb` surface, `#6549c8` primary, `#b04d78`/pink tertiary, `#141218` dark),
  with larger M3 radii (12/18/24/28) and a soft accent glow behind the workspace.
- Filled accent active states: navigation rail, mobile dock pill, primary tabs
  (`viewTabs`, chat tabs, login tabs, settings/archive/cards segmented controls)
  use primary fill; period control is now secondary (white pill with accent text);
  chat detail `.sideControl` is tonal accent-soft with explicit «Период» / «Автор» labels.
- Typography/hierarchy: large page titles (32px), large accent hero numbers and lead
  KPI cell tinted accent-soft, accent-tinted first info card, larger chart/card titles.
- Copy stripped to official/terse wording: removed explanatory subtitles, eyebrow
  labels, footnotes, callouts, onboarding paragraphs, helper hints (`Наведи на график…`,
  `По числу сообщений`, `Обычно · без пауз…`, `Что означает удаление`, etc.); empty
  states reduced to `Нет данных` / `Нет записей`; error messages shortened.
- Login page: accent gradient aside with only `Nyan message` + `Статистика переписки`,
  no lead paragraph; compact legal links.
- `ActivityChart`: no subtitle; readout only appears on hover; default title
  `Сообщения по дням`; single-day values still render as dots.
- `Paywall`: default title `Доступно в Pro`, secondary action `Тариф`, optional note.

Verification: Vitest 84 tests OK, production build `index-DF4Zf5x_.js` +
`index-DJahW8Oz.css`, Playwright matrix 11 viewport/theme cases × 13 screens OK
(`tests/browser_web_workspace.py`, screenshots in `outputs/web-m3/`).
`.gitattributes` added so `deploy/` and `docs/` stay LF on Windows checkouts.

## Mobile parity pass 2026-12-26 ~18:00 MSK — phone layout is a copy of the M3 Mini App

Feedback: on phones the web workspace must not merely follow Material 3 in spirit —
it must be the same interface as the Mini App on `stats.nyaaa.moe` (which stays
untouched). Added `web/src/styles/m3-mobile.css` (loaded after tokens/base) with the
lavender HCT palette from `business_tools/web/m3-palettes.css`, M3 radii and
component skins for `max-width: 639px`:

- **Chats**: no brand top bar; 32px title + 48px dots menu; 52px outlined search
  pill; full-width tonal «Архив переписки» button; filter chips «Все» /
  «Закреплённые» + «65 чатов»; sort pill «Недавние» and period pill «7 дней»;
  76px rounded chat cards with 48px primary-container avatars, 20px counts.
- **Analytics**: 32px title; period pill + «Карточка» + dots; 3-column filled tab
  pill; primary-container hero «Твоё общение» with 64px number, outlined progress
  track and «Создать карточку ↘»; KPI strip hidden on phones as in the Mini App.
- **Archive**: brand row with refresh; «Архив переписки» + subtitle; back row
  «К чатам / Все твои аккаунты»; outlined search; 3-column pill «Все / Удалённые /
  Изменённые»; rounded chat/entry cards.
- **Settings**: brand row; 32px title; Pro card; 2-row pill nav (default panel is
  now «Уведомления» like the Mini App); rounded cards; M3 switches (52×32).
- **Chat detail**: pill tabs, period pill + author chips, primary-container hero,
  rounded panels.
- **Shell**: floating 64px pill dock (20px side insets, 3 items: Чаты / Аналитика /
  Настройки) with primary-container active pill; brand row only on Archive,
  Settings, Info and Cards (hidden on Chats, Analytics and chat detail, matching
  the Mini App); refresh button in the brand row.
- `tests/browser_web_workspace.py` now asserts the Mini App top-bar rule per screen.

## Motion & icon polish pass 2026-12-26 ~18:30 MSK

Feedback: icons looked wrong, there were no animations, crooked elements and broken
layout in some screens. Fixes:

- **Icons**: replaced hand-drawn stroke icons with Material Symbols Outlined
  (`web/src/components/Icon.tsx`, paths from `business_tools/web/icons.svg` and the
  official Material Symbols release, Apache-2.0) — the same icon set as the Mini App.
- **Motion** (`web/src/styles/motion.css` + `SegmentedIndicator.tsx`):
  - M3 ripple on every button/link/summary/tab via a single `pointerdown` handler
    (disabled for `prefers-reduced-motion`), press scale, shorter state transitions.
  - Sliding segment indicators (300ms M3 Expressive easing) in: desktop rail, mobile
    dock, period controls, analytics tabs, chat tabs and author chips, archive modes,
    login tabs, cards template, settings nav.
  - Page enter transition on route change, `<details>` menu animation, chart and
    avatar fade-in (sheet transitions already present).
- **Layout fixes**:
  - Desktop rail widened to 88px so «Карточки» / «О данных» no longer touch the pill
    edges.
  - Cards: mobile form rebuilt (full-width 52px inputs/selects, period pill instead of
    clipped segmented control, 2-column preview actions); desktop period control wraps
    «Прошлый месяц» to a second full-width row instead of clipping it.
  - Chat detail mobile actions are a 2×2 grid (no lone wrapped/cut button); hero action
    uses a Material arrow instead of a text glyph.
  - «О данных» mobile cards/links restyled to M3 containers without borders.
  - Settings default panel is «Уведомления», mobile nav indicator works across two rows.

Verification: Vitest 84 tests OK, Python suite `Ran 853 tests ... OK (skipped=1)`,
Playwright matrix 11 viewport/theme cases × 13 screens OK, motion verified in a
`prefers-reduced-motion: no-preference` browser (ripple spans, indicator transforms,
page-in animation). Final build `index-D-n9RT0S.js` + `index-DntRIqoI.css`
(commit `a7192ed`), deployed to `/var/www/nyan-web/` and
`/opt/nyan/business_tools/web_next/`; `https://web.nyaaa.moe/` verified serving it.

## Custom dropdowns & ripple removal 2026-12-26 ~18:45 MSK

Feedback with screenshots: native open `<select>` lists showed the OS blue highlight
and looked stock (accounts, sort, period, rank, card options); pressing «Закреплённые»
showed an odd ripple particle around the text.

- Added `web/src/components/SelectMenu.tsx` — M3 exposed dropdown: themed trigger with
  rotating chevron + portaled listbox (`surface-container-high`, 16px radius, selected
  row in `primary-container` with check icon, hover/active row, 160ms menu-in,
  keyboard arrows/Home/End/Enter/Escape, outside click, viewport clamping and open-up
  near the bottom edge).
- Replaced **all** native selects in the workspace: accounts (Chats, Analytics, Cards,
  settings import), chat pickers, sort in the chat list, mobile period pills, Analytics
  rank metric, Cards style/palette/metric, Settings import account. No `<select>`
  remains outside the comment in `SelectMenu.tsx`.
- Removed the global ripple handler and all `.m3-ripple*` CSS (it produced the visual
  artefact on chips and near text). Sliding indicators, press scale, page-in, menu
  animation, chart/avatar fade and sheet transitions remain.
- Updated Vitest interactions to open the custom menu and click an option.

Verification: Vitest 84 tests OK, Playwright matrix 11 viewport/theme × 13 screens OK,
custom menus checked visually in light/dark desktop and mobile
(`outputs/menu-*.png`). Final build `index-HKX28JrH.js` + `index-Dfs01Za9.css`.

## Mobile cleanup pass 2026-12-26 ~19:10 MSK

Feedback: ripple on some menus actually looked good, but the phone layout still
felt crooked. Changes:

- Reintroduced a **menu-only ripple** (`.m3-menu-ripple`): dropdown options and the
  «⋯» menu rows get a soft circular ripple on press; chips/buttons/text no longer
  receive ripples.
- **Chats**: sort and period pills now share one row as two equal-width pills
  (previously the period pill was pushed to the right edge with a large gap).
- **Settings**: mobile panel nav is a single 5-column icon+label bar with short
  labels («Уведом.», «Аккаунт», «Подписка», «Импорт», «Оформл.») and a sliding
  indicator — no ragged 2-row grid and no clipped horizontal scroll.
- **Chat detail**: author selector is a full-width 3-segment control; reply cards
  inside «Время ответа» are borderless tonal cards; actions stay a 2×2 grid.
- **Cards**: mobile inputs/selects are filled tonal fields (no harsh outline);
  period pill spans the full field width.
- **Analytics**: at ≤360px the «Карточка» action collapses to an icon button, tab
  labels shrink so «Общая сводка» is not clipped, period pill keeps its label.
- **Archive**: row meta restored to «Последнее · дата».
- Dock clearance increased to 108px; mobile login card shadow softened.

Verification: Vitest 84 tests OK, Playwright matrix 11 viewport/theme × 13 screens OK
(`outputs/web-mobile-final/`), settings mobile check in `outputs/web-mobile-final3/`.

## Mobile parity with the Mini App via scoped legacy CSS 2026-12-26 ~19:40 MSK

Feedback: the phone layout was still «криво до безумия»; the Mini App must be
transferred properly, not approximated. Root cause: mobile screens were React
re-implementations with their own CSS, not the Mini App's markup/styles.

- Generated `web/src/styles/legacy-mobile.css` from the Mini App stylesheets
  (`m3-palettes.css`, `style.css`, `redesign.css`, `polish.css`, `archive.css`) with
  every selector prefixed by `.m-legacy` (PostCSS script), so the legacy M3
  Expressive styles apply only inside a dedicated wrapper and never leak to desktop.
- Added `LegacyMobile` wrapper + `useIsMobile()` (≤639px). Desktop tests (jsdom)
  stay on the React workspace; phones render legacy-faithful React components:
  - **Chat detail** (`MobileChatDetail.tsx`): legacy contact header, period pill,
    detail tabs, conversation hero, coverage hint, chart with range/table, last
    message, records, author selector, media, voice, word chips; activity tab with
    reply panel, weekday/hour bars, comparison, events and info note; action/table/
    replies/words sheets.
  - **Analytics** (`MobileAnalytics.tsx`): legacy header row (period + Карточка +
    ⋯), hub segments, hero with insight, chart, KPI grid, coverage, hours/weekday
    bars, «Твои цифры» and «Рейтинги» with rank badges and «Ещё собеседники».
  - **Settings** (`MobileSettings.tsx`): legacy Pro card, 3 tabs (Уведомления /
    Данные / Оформление), notification switches backed by `/api/preferences`,
    data links, 6-palette appearance grid, theme/density selectors, avatars toggle,
    reset. Route `/settings/:panel` maps to the matching legacy tab.
  - **О данных** (`MobileInfo.tsx`): legacy heading, wordmark, «Правила расчёта»
    info grid and coverage hint.
- Extended `ThemeProvider` accents with `mint`, `rose`, `amber` (tokens added) so the
  legacy 6-palette picker works; `LegacyMobile` maps `violet → lavender` and passes
  `data-theme`/`data-palette` to the wrapper.
- Playwright browser script waits updated for the legacy mobile labels.

Verification: Vitest 84 tests OK, Python suite `Ran 853 tests ... OK (skipped=1)`,
Playwright matrix 11 viewport/theme × 13 screens OK (`outputs/web-legacy-final/`);
mobile chat/analytics/settings/info compared side-by-side with Mini App screenshots
(`outputs/legacy-*.png` vs `outputs/web-legacy-*/`). Final build
`index-CxbdRBZB.js` + `index-6yAYPOke.css`.

## Owner follow-up / notes

- **Telegram Login Widget**: add `web.nyaaa.moe` in BotFather (`/setdomain`) for `@nya_app` (and keep `stats.nyaaa.moe` if the widget was configured there). Until then the widget on `web.nyaaa.moe` may refuse the domain; bot one-tap login and Telegram link still work.
- Email OTP login is disabled in production because SMTP is not configured (`smtp_configured:false`); pre-existing, unchanged by this rollout.
- Cloudflare Bot Fight Mode / JavaScript Detections injects an inline script that the strict CSP blocks; it only produces a console message. If noisy, disable JS Detections/Bot Fight Mode for the zone rather than weakening CSP.
- `.env.vps` in the repo is a secret-bearing, git-ignored operator copy; live `/opt/nyan/.env` has `PAYMENT_BOT_EMBEDDED=0` (repo `.env.vps` says `1`). No payment-bot unit was started or changed during this rollout.

## Rollback

1. On VPS restore `/root/nyan-backup-20261226/nyan.conf` → `/etc/nginx/sites-available/nyan.conf`, `ssl/origin.pem` + `ssl/origin.key` → `/etc/nginx/ssl/nyan/`, `env` → `/opt/nyan/.env`; remove `/etc/nginx/conf.d/00-cloudflare-realip.conf` if desired; restore previous `business_tools/web_next` / `/var/www/nyan` and Python modules from commit `be8eaf0` if code rollback is needed; `nginx -t && systemctl reload nginx`; `systemctl restart nyan`.
2. Cloudflare: set `A nyaaa.moe` and `A www.nyaaa.moe` back to `192.0.2.0` (proxied), delete `A web.nyaaa.moe` (falls back to wildcard `*.nyaaa.moe` → `pixie.porkbun.com`), re-add Worker routes `nyaaa.moe/*` and `www.nyaaa.moe/*` → script `nyaaa-moe`; optionally turn Always Use HTTPS off.
