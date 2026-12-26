# Nyan web workspace

React + TypeScript client for `https://web.nyaaa.moe` (the desktop-first web
workspace). The Telegram Mini App on `https://stats.nyaaa.moe` stays on the
legacy vanilla client in `business_tools/web/`; both talk to the same JSON API.

## Stack

- Vite + React 19 + TypeScript
- TanStack Query (server state, cached overview reuse) and React Router
- CSS Modules over a single token layer (`src/styles/tokens.css`, `base.css`)
- Vitest + Testing Library for component tests
- No UI kit, no Tailwind, no inline scripts in the built output

## Commands

Run from `web/`:

```bash
npm install
npm run dev      # Vite dev server, proxies /api, /pay and /payments to 127.0.0.1:8080
npm test         # Vitest (jsdom), 83 tests
npm run build    # tsc --noEmit && vite build -> ../business_tools/web_next/
```

The build output in `business_tools/web_next/` (`index.html` + `assets/index-<hash>.js|css`)
is committed: it is the static bundle served on the `web.nyaaa.moe` host by the
Python app (`business_tools/webapp.py`) or, in nginx mode, by nginx from
`/var/www/nyan-web`. Rebuild and commit it whenever `web/` changes.

To exercise the built bundle against synthetic data locally:

```bash
# from the repository root (bash or Git Bash/PowerShell with PYTHONPATH)
PYTHONPATH=. python tests/browser_fixture.py --port 8765 --archive --cards --deep-data --rankings --combined
# in another terminal (Chrome is mapped for web.nyaaa.moe via --host-resolver-rules)
PYTHONPATH=. python tests/browser_web_workspace.py --screenshots outputs/web-workspace
```

`tests/browser_web_workspace.py` checks every screen at 320–1920 px widths
(layout overflow, bottom dock clearance, top bar/nav visibility) and captures
screenshots for light and dark themes. Pass `--quick` for 390×844 and 1440×900 only.

## Routes

| Path | Screen |
|---|---|
| `/login` | Telegram Login Widget, bot one-tap link, email OTP |
| `/chats`, `/chats/:chatId` | Chat list with summary/KPI/chart; chat detail with «Обзор и медиа» (`section=words`) and «Ритм и события» (`section=activity`) tabs |
| `/analytics` | All-chats hub: «Общая сводка», «Твои цифры», «Рейтинги» (`/api/overview?ranking=1`) |
| `/archive`, `/archive/:chatId` | Saved archive chats and logical feed with version history on demand |
| `/cards` | PNG card builder (summary/top templates, `/api/cards/preview` polling, send to bot) |
| `/settings/:panel` | `appearance`, `notifications`, `account`, `subscription`, `import` |
| `/info` | «О данных»: encryption, retention, export/erasure, links to privacy/terms |

Legacy hashes (`#chats`, `#archive`, …) redirect to clean paths. `/pay` and
`/payments/return` are server-rendered pages served on both `web.*` and `stats.*`.

## Notes

- Session cookie stays host-only (`web.nyaaa.moe`); `/login?next=…` only accepts
  same-origin relative paths (the legacy `_safe_next` → `safe_next` contract lives
  in `web_auth.py`, default `/chats`).
- Avatar photos use the batch endpoint `/api/avatars/status` (≤100 chats per
  request, 120 requests/min per owner) and `<img src="/api/avatars/{chat}?…&v=etag">`
  with a private/year-long cache for the exact current ETag. Pending avatars poll
  with backoff (0.6 s → 3 s, 30 s cap); there is no corner badge glyph — just a
  small pulsing dot inside the avatar box.
- `ProOnboarding` reuses overview data already cached by the chats/analytics
  screens instead of calling `/api/overview` on every route; cards and import
  reuse the cached overview via `useSharedOverview` for the same reason.
- `Paywall` is shared by chat detail, analytics, archive and cards: it links to
  `/pay` when web checkout is enabled, otherwise to the payment bot; the second
  action is `/settings/subscription`.
- Domain split: `nyaaa.moe` (landing, SEO, docs), `web.nyaaa.moe` (this app),
  `stats.nyaaa.moe` (Mini App + `/admin`). See `deploy/README.md` for nginx and
  the rollout checklist in `docs/superpowers/plans/2026-12-26-web-workspace-react.md`.
