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

## Owner follow-up / notes

- **Telegram Login Widget**: add `web.nyaaa.moe` in BotFather (`/setdomain`) for `@nya_app` (and keep `stats.nyaaa.moe` if the widget was configured there). Until then the widget on `web.nyaaa.moe` may refuse the domain; bot one-tap login and Telegram link still work.
- Email OTP login is disabled in production because SMTP is not configured (`smtp_configured:false`); pre-existing, unchanged by this rollout.
- Cloudflare Bot Fight Mode / JavaScript Detections injects an inline script that the strict CSP blocks; it only produces a console message. If noisy, disable JS Detections/Bot Fight Mode for the zone rather than weakening CSP.
- `.env.vps` in the repo is a secret-bearing, git-ignored operator copy; live `/opt/nyan/.env` has `PAYMENT_BOT_EMBEDDED=0` (repo `.env.vps` says `1`). No payment-bot unit was started or changed during this rollout.

## Rollback

1. On VPS restore `/root/nyan-backup-20261226/nyan.conf` → `/etc/nginx/sites-available/nyan.conf`, `ssl/origin.pem` + `ssl/origin.key` → `/etc/nginx/ssl/nyan/`, `env` → `/opt/nyan/.env`; remove `/etc/nginx/conf.d/00-cloudflare-realip.conf` if desired; restore previous `business_tools/web_next` / `/var/www/nyan` and Python modules from commit `be8eaf0` if code rollback is needed; `nginx -t && systemctl reload nginx`; `systemctl restart nyan`.
2. Cloudflare: set `A nyaaa.moe` and `A www.nyaaa.moe` back to `192.0.2.0` (proxied), delete `A web.nyaaa.moe` (falls back to wildcard `*.nyaaa.moe` → `pixie.porkbun.com`), re-add Worker routes `nyaaa.moe/*` and `www.nyaaa.moe/*` → script `nyaaa-moe`; optionally turn Always Use HTTPS off.
