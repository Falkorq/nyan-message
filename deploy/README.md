# Nyan deploy artifacts

Operator files for a systemd-based Linux VPS. Install from a trusted checkout;
do not copy `.env.vps` (live secrets) into images, archives, or git. Paths below
assume the application lives in `/opt/nyan` and runs as user/group `nyan`.

## Artifacts and install paths

| Artifact | Install path | Mode / owner | Notes |
|---|---|---|---|
| `deploy/nyan-backup.sh` | `/usr/local/bin/nyan-backup.sh` | `0755 root:root` | Consistent SQLite snapshot, local rotation, optional offsite upload |
| `deploy/nyan-backup.service` | `/etc/systemd/system/nyan-backup.service` | `0644 root:root` | `Type=oneshot`, `User=nyan`, `Group=nyan`, `ProtectSystem=strict` |
| `deploy/nyan-backup.timer` | `/etc/systemd/system/nyan-backup.timer` | `0644 root:root` | Daily `OnCalendar=*-*-* 03:30:00`, `Persistent=true`, `WantedBy=timers.target` |
| `deploy/nyan-disk-alert.sh` | `/usr/local/bin/nyan-disk-alert.sh` | `0755 root:root` | Checks `/` and optional `NYAN_DISK_EXTRA_MOUNTS`, sends Telegram alert via curl stdin config |
| `deploy/nyan-disk-alert.service` | `/etc/systemd/system/nyan-disk-alert.service` | `0644 root:root` | `User=nyan`, `StateDirectory=nyan-disk-alert`, `ReadWritePaths=/var/lib/nyan-disk-alert` |
| `deploy/nyan-disk-alert.timer` | `/etc/systemd/system/nyan-disk-alert.timer` | `0644 root:root` | Runs every 15 minutes |
| `deploy/nyan-payment.service` | `/etc/systemd/system/nyan-payment.service` | `0644 root:root` | Standalone `payment_bot.py`; guarded against `PAYMENT_BOT_EMBEDDED=1` |
| `deploy/nginx-nyan.conf` | `/etc/nginx/sites-available/nyan.conf` (symlink from `sites-enabled/`) | `0644 root:root` | TLS termination mode A only; `map` + 4 servers (`www` 301, `nyaaa.moe` landing, `web.*` React SPA, `stats.*` Mini App) for `http {}` |
| `deploy/nginx-cloudflare-realip.conf` | `/etc/nginx/conf.d/00-cloudflare-realip.conf` | `0644 root:root` | Trusts Cloudflare IP ranges + `CF-Connecting-IP` so `$remote_addr`/`X-Forwarded-For` carry the real client |
| `deploy/needrestart-nyan.conf` | `/etc/needrestart/conf.d/nyan.conf` | `0644 root:root` | Excludes nyan units from automatic needrestart restarts (Debian/Ubuntu path) |
| `deploy/offsite-backup.env.example` | `/etc/nyan/offsite-backup.env` | `0640 root:nyan` | Copy and edit; dir `/etc/nyan` is `0750 root:nyan` |
| `deploy/yuki-memory.conf` | `/etc/systemd/system/nyan.service.d/memory.conf` (only if main unit is `nyan.service`) | `0644 root:root` | Bare `[Service]` drop-in; **unused/orphan** by default — no `nyan.service` exists in this repo and nothing installs it automatically. Delete or wire into the real `nyan.service` drop-in dir. |
| `deploy/README.md` | — | — | This document |

Common install commands:

```bash
sudo install -d -m 0750 -o root -g nyan /etc/nyan
sudo install -d -m 0700 -o nyan -g nyan /opt/nyan/backups/auto
sudo install -m 0640 -o root -g nyan deploy/offsite-backup.env.example /etc/nyan/offsite-backup.env
sudo install -m 0755 -o root -g root deploy/nyan-backup.sh /usr/local/bin/nyan-backup.sh
sudo install -m 0755 -o root -g root deploy/nyan-disk-alert.sh /usr/local/bin/nyan-disk-alert.sh
sudo install -m 0644 -o root -g root deploy/nyan-backup.service deploy/nyan-backup.timer \
  deploy/nyan-disk-alert.service deploy/nyan-disk-alert.timer \
  deploy/nyan-payment.service /etc/systemd/system/
sudo install -m 0644 -o root -g root deploy/needrestart-nyan.conf /etc/needrestart/conf.d/nyan.conf
sudo systemctl daemon-reload
sudo systemctl enable --now nyan-backup.timer nyan-disk-alert.timer
```

Offsite backup permissions, env vars, retention, and restore are documented in
[`docs/OFFSITE_BACKUP.md`](../docs/OFFSITE_BACKUP.md). Never put `.env`/`.env.vps`
in backups or archives.

## TLS termination: choose exactly one mode

Both modes bind public TLS on port `443`; do not deploy both at once.

### Mode A — nginx terminates TLS on `:443`, proxies to the app on `127.0.0.1:8080`

```dotenv
WEBAPP_HOST=127.0.0.1
WEBAPP_PORT=8080
# WEBAPP_SSL_CERT / WEBAPP_SSL_KEY unset
```

Install `deploy/nginx-nyan.conf` as `/etc/nginx/sites-available/nyan.conf`
(symlinked into `sites-enabled/`) and `deploy/nginx-cloudflare-realip.conf` as
`/etc/nginx/conf.d/00-cloudflare-realip.conf`, and provide
`/etc/nginx/ssl/nyan/origin.pem` + `origin.key` (mode 0600 root:root). The `map`
and `server` blocks are included inside nginx's `http {}` context via
`sites-enabled/*`; the real-IP file loads in `http {}` via `conf.d/*.conf`.

Mirror non-HTML static files for the immutable-asset location (`root /var/www/nyan`,
HTML and `/robots.txt` fall through to the app):

```bash
sudo install -d -m 0755 -o root -g root /var/www/nyan
sudo rsync -a --delete \
  --exclude='*.html' --exclude='robots.txt' \
  business_tools/web/ /var/www/nyan/
sudo install -d -m 0755 -o root -g root /var/www/nyan-web
sudo rsync -a --delete business_tools/web_next/ /var/www/nyan-web/
```

`/var/www/nyan` holds legacy `business_tools/web/` static files (fonts, logos,
landing assets) shared by all hosts; `/var/www/nyan-web` holds the React build
(`index.html` + hashed `assets/index-*.js|css`). The nginx `web.nyaaa.moe` block
serves `/assets/` from `/var/www/nyan-web` with `immutable` caching, everything
else (including SPA deep links, `/pay`, `/api/`) falls back to the app on
`127.0.0.1:8080`. In Mode B the Python app serves `business_tools/web_next/`
directly; no nginx or `/var/www` mirror is needed.

### Hosts and origin certificate SANs

| Host | Purpose | Served by |
|---|---|---|
| `nyaaa.moe`, `www.nyaaa.moe` | Landing, SEO pages, docs; `/app`, `/login`, `/pay` redirect to `web.*`; `www` 301 to apex | App (landing/static) through nginx `nyaaa.moe` block |
| `web.nyaaa.moe` | React web workspace (`web_next`), login, `/pay`, `/payments/return`, API | SPA shell + `/assets/` from `/var/www/nyan-web` |
| `stats.nyaaa.moe` | Legacy Telegram Mini App and `/admin` | `business_tools/web/` static + app API |

`/etc/nginx/ssl/nyan/origin.pem` must be a Cloudflare Origin CA certificate that
covers **all four** hosts: `nyaaa.moe`, `www.nyaaa.moe`, `web.nyaaa.moe`,
`stats.nyaaa.moe`. The dashboard default `nyaaa.moe` + `*.nyaaa.moe` SAN set does
this (deployed that way on 2026-12-26); the old cert only covered
`stats.nyaaa.moe`. Reissue it (Cloudflare dashboard → SSL/TLS → Origin Server)
before switching DNS.
Cloudflare DNS needs proxied `A` records for `@`, `www`, `web` pointing at the VPS
and the placeholder Worker routes for `nyaaa.moe/*` and `www.nyaaa.moe/*` removed
(keep the Worker script itself; see the rollout checklist in
`docs/superpowers/plans/2026-12-26-web-workspace-react.md`). App env:
`WEBAPP_URL=https://stats.nyaaa.moe`, `WEB_URL=https://web.nyaaa.moe`,
`PUBLIC_SITE_URL=https://nyaaa.moe`.

The config overwrites `X-Forwarded-For` with `$remote_addr` (it never appends
client-supplied values), so the app's leftmost-XFF rate limiting cannot be
spoofed. If nginx is behind Cloudflare, configure trusted `set_real_ip_from` ranges
and `real_ip_header CF-Connecting-IP;` in nginx `http {}` so `$remote_addr` is the
real client.

### Mode B — direct app TLS on `:443` (Pterodactyl/container mode, current `.env.vps`)

```dotenv
WEBAPP_HOST=0.0.0.0
WEBAPP_PORT=443
WEBAPP_SSL_CERT=ssl/origin.pem
WEBAPP_SSL_KEY=ssl/origin.key
```

In this mode the Python app binds `:443` itself (see `docs/MINI_APP.md`). Do **not**
install/enable `deploy/nginx-nyan.conf` on the same host/container: nginx would also
listen on `443` and conflict with the app (`address already in use`). `.env.example`
defaults to Mode A (`127.0.0.1:8080`); `.env.vps` is an operator-managed secret
file with Mode B values and is intentionally not tracked.

## Payment bot: embedded vs standalone

`PAYMENT_BOT_EMBEDDED=1` runs the payment bot inside `app.py` under the main
`messages.sqlite3.lock`. Running `nyan-payment.service` at the same time starts a
second payment poller for the same `PAYMENT_BOT_TOKEN` (Telegram `409 Conflict`).

- `deploy/nyan-payment.service` loads `/opt/nyan/.env` via
  `EnvironmentFile=-/opt/nyan/.env` and uses
  `ExecCondition=/bin/sh -c 'test "${PAYMENT_BOT_EMBEDDED:-0}" != "1"'`, so it is
  skipped when embedded mode is enabled.
- `payment_bot.py` also refuses standalone startup when `PAYMENT_BOT_EMBEDDED=1`.
- Current `.env.vps` has `PAYMENT_BOT_EMBEDDED=1`: leave `nyan-payment.service`
  disabled/stopped. To use standalone mode, set `PAYMENT_BOT_EMBEDDED=0`, then
  `sudo systemctl enable --now nyan-payment.service`.

## Disk alert configuration

`nyan-disk-alert.sh` defaults: threshold `80%`, cooldown `21600s` (6h), cooldown
file `/var/lib/nyan-disk-alert/last_alert`, env `/opt/nyan/.env`. Optional:
`NYAN_DISK_EXTRA_MOUNTS` (comma/space-separated paths, e.g. `/opt/nyan /mnt/backup`)
to also check the database/backup mounts. `BOT_TOKEN` is passed to curl via a config
on stdin, not argv; missing/unreadable env or token/chat id fails loudly and does not
write the cooldown. `--threshold N` and `--test` are supported:

```bash
sudo -u nyan /usr/local/bin/nyan-disk-alert.sh --threshold 80
sudo -u nyan /usr/local/bin/nyan-disk-alert.sh --test --threshold 80
```

## Verification commands

```bash
bash -n deploy/nyan-backup.sh deploy/nyan-disk-alert.sh
sudo nginx -t
sudo systemd-analyze verify \
  /etc/systemd/system/nyan-backup.service /etc/systemd/system/nyan-backup.timer \
  /etc/systemd/system/nyan-disk-alert.service /etc/systemd/system/nyan-disk-alert.timer \
  /etc/systemd/system/nyan-payment.service
sudo systemctl list-timers nyan-backup.timer nyan-disk-alert.timer
sudo -u nyan /usr/local/bin/nyan-backup.sh
```

If systemd-analyze is run against source files before installation, pass the unit
paths from `deploy/`; `ExecStart` binaries/venv paths are checked at runtime and must
exist on the target host. Repository-side checks:

```bash
python -B -W error::SyntaxWarning -m unittest discover -s tests -p "test_deploy_ops.py"
```
