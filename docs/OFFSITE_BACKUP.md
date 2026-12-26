# Offsite Backup Configuration (`nyan`)

`deploy/nyan-backup.sh` creates an online consistent SQLite snapshot via
`sqlite3 .backup` (with `PRAGMA busy_timeout=15000;`), verifies it with
`PRAGMA quick_check` plus a non-empty schema check before compressing, compresses
with `zstd -3 -T0`, verifies the archive with `zstd -t`, rotates local
`.sqlite3.zst` archives (default keep 7), and optionally uploads each verified
snapshot to an offsite target configured in `/etc/nyan/offsite-backup.env`.

The script reads the database path from `NYAN_DB`, otherwise from `DB_PATH` in
`/opt/nyan/.env` (or `NYAN_ENV_FILE`), otherwise `/opt/nyan/messages.sqlite3`.
Relative `DB_PATH` values are resolved relative to the `.env` directory. It
refuses a missing, unreadable, or empty database before snapshotting, compressing,
or rotating anything. A `flock` lock prevents overlapping runs. Temporary files
live in a unique `mktemp` work directory and the cleanup trap removes only files
owned by the current run, never a pre-existing archive. Archive names use UTC
`messages-YYYYMMDDTHHMMSSZ.sqlite3.zst`; a same-second collision gets a
`-<pid>-<n>` suffix and never overwrites an existing file. `NYAN_BACKUP_KEEP` must
be an integer `>= 1` (default `7`).

## Security & Permissions

**Encryption: the `.sqlite3.zst` archive is a zstd-compressed SQLite snapshot; it is not a whole-database encryption format.** Message bodies and raw payloads inside
SQLite are encrypted at rest with `MESSAGE_ENCRYPTION_KEY` (AES-256-GCM,
`NYANDB2`), but metadata, chat/account IDs, names, statistics, session token
hashes, and other non-body columns remain plaintext in a decompressed snapshot.
The archive has no separate archive key. Protect offsite copies with an `rclone`
`crypt` remote, provider-side SSE/bucket encryption with operator-managed keys,
or an encrypted volume/object path (see below).

Keep a separate copy of `.env` (including `MESSAGE_ENCRYPTION_KEY`),
`erasure-guard.aes`, and the newest ledger copy in an offline password manager /
secure vault. Backups alone cannot restore message bodies without the key, and
restored snapshots must be reconciled with the latest `erasure-guard.aes` ledger.

Because `nyan-backup.service` runs as `User=nyan`, `/etc/nyan/offsite-backup.env`
must be readable by `nyan` and unreadable by unprivileged users:

```bash
sudo install -d -m 0750 -o root -g nyan /etc/nyan
sudo install -m 0640 -o root -g nyan deploy/offsite-backup.env.example /etc/nyan/offsite-backup.env
sudo install -d -m 0700 -o nyan -g nyan /opt/nyan/backups/auto
```

Local archives are written with `umask 077` and live in
`/opt/nyan/backups/auto`. Keep that directory owned by `nyan:nyan` with `0700`.
Never put `.env` (or `.env.vps`), tokens, `erasure-guard.aes`, or private keys
inside the backup directory or archives. `.env.vps` contains live secrets and
must stay out of archives, git, and hand-offs; rotate its secrets if it was ever
copied elsewhere.

The script loads `/etc/nyan/offsite-backup.env` with `set -a; source ...; set +a`
so `AWS_SHARED_CREDENTIALS_FILE`, `RCLONE_CONFIG`, and `OFFSITE_*` variables reach
`aws`/`rclone`/`rsync`. If the file exists but is unreadable (or not a regular
file), the script logs a loud error and exits non-zero instead of silently skipping
offsite upload. If the file does not exist, offsite upload is skipped (`mode=none`).
An unknown `OFFSITE_MODE` exits non-zero.

### Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `NYAN_DB` | unset (use `.env` `DB_PATH`) | Explicit SQLite database path override |
| `NYAN_ENV_FILE` | `/opt/nyan/.env` | Bot `.env` read for `DB_PATH` when `NYAN_DB` is unset |
| `NYAN_BACKUP_DIR` | `/opt/nyan/backups/auto` | Local archive directory (also holds the lock file) |
| `NYAN_BACKUP_KEEP` | `7` | Number of newest local `.sqlite3.zst` archives to keep; integer `>= 1` |
| `NYAN_OFFSITE_ENV` | `/etc/nyan/offsite-backup.env` | Offsite configuration file (mode `0640 root:nyan`) |
| `NYAN_BACKUP_LOCK` | `$NYAN_BACKUP_DIR/.nyan-backup.lock` | `flock` lock path |
| `OFFSITE_MODE` | `none` | `none`, `rclone`, `rsync`, or `s3` |
| `OFFSITE_RCLONE_REMOTE` | — | rclone remote path for `rclone` mode |
| `RCLONE_CONFIG` | rclone default | rclone config, e.g. `/etc/nyan/rclone.conf` (`0640 root:nyan`) |
| `OFFSITE_RSYNC_TARGET` | — | `user@host:/path` target for `rsync` mode |
| `OFFSITE_RSYNC_SSH_KEY` | — | Private key path (`0600 nyan:nyan`), passed quoted to `ssh -i` |
| `OFFSITE_RSYNC_KNOWN_HOSTS` | `/etc/nyan/ssh_known_hosts` | `UserKnownHostsFile` with `BatchMode=yes` and `StrictHostKeyChecking=yes` |
| `OFFSITE_S3_URI` | — | `s3://bucket/prefix` target for `s3` mode |
| `AWS_SHARED_CREDENTIALS_FILE` | aws default | AWS credentials file for `awscli` (`0640 root:nyan` when in `/etc/nyan`) |

## Supported Offsite Backends

Edit `/etc/nyan/offsite-backup.env` and choose one `OFFSITE_MODE`.

### 1. `rclone` (recommended: Backblaze B2, Cloudflare R2, S3, WebDAV)

```ini
OFFSITE_MODE=rclone
OFFSITE_RCLONE_REMOTE=nyan-offsite:nyan-backups/prod
```

Configure `rclone config` (storing `rclone.conf` readable by `nyan`, e.g.
`RCLONE_CONFIG=/etc/nyan/rclone.conf` with `0640 root:nyan`). Because the SQLite
snapshot contains plaintext metadata and statistics, wrap the remote in an
`rclone` `crypt` remote (or use a bucket/remote with provider-side SSE) so
offsite objects are encrypted as a whole.

### 2. `rsync` over SSH

```ini
OFFSITE_MODE=rsync
OFFSITE_RSYNC_TARGET=backup@offsite.example.net:/srv/backups/nyan
OFFSITE_RSYNC_SSH_KEY=/etc/nyan/backup_ed25519
# Optional override; default is /etc/nyan/ssh_known_hosts:
# OFFSITE_RSYNC_KNOWN_HOSTS=/etc/nyan/ssh_known_hosts
```

The script runs `ssh` with `BatchMode=yes`, `StrictHostKeyChecking=yes`, and
`UserKnownHostsFile` under `/etc/nyan` (default `/etc/nyan/ssh_known_hosts`), and
quotes the key path for `-i`. Pre-populate and verify the host key out of band:

```bash
sudo ssh-keyscan -H offsite.example.net | sudo tee /etc/nyan/ssh_known_hosts >/dev/null
# Verify the fingerprint against the offsite host before trusting it:
ssh-keygen -lf /etc/nyan/ssh_known_hosts
sudo chown root:nyan /etc/nyan/ssh_known_hosts
sudo chmod 0640 /etc/nyan/ssh_known_hosts
```

Restrict the remote SSH key (`command="rrsync /srv/backups/nyan",restrict`) so
compromise of the VPS only grants append/sync access to the backup directory.
Ensure `/etc/nyan/backup_ed25519` has `0600 nyan:nyan` (OpenSSH rejects
group-readable private keys), while keeping `/etc/nyan/offsite-backup.env` itself
at `0640 root:nyan`.

### 3. `s3` (`awscli`)

```ini
OFFSITE_MODE=s3
OFFSITE_S3_URI=s3://my-nyan-backups/prod
AWS_SHARED_CREDENTIALS_FILE=/etc/nyan/aws-credentials
```

Use bucket default encryption (SSE-S3/SSE-KMS) or client-side encryption so the
snapshot is protected at rest offsite; keep the credentials file `0640 root:nyan`.

## Retention

- **Local:** the script rotates `messages-*.sqlite3.zst` in `NYAN_BACKUP_DIR`,
  keeping the newest `NYAN_BACKUP_KEEP` archives (default 7, including the just
  created archive) and only after the new archive passed `quick_check` and
  `zstd -t`. Legacy `messages-*.sqlite3.gz` files are removed only after the new
  zstd archive is verified.
- **Remote:** the script uploads every verified archive and does **not** delete
  old remote objects automatically. Configure remote retention separately so
  offsite storage does not grow forever, for example:
  - **rclone:** schedule a wrapper after uploads, e.g.
    `rclone delete "$OFFSITE_RCLONE_REMOTE" --min-age 30d` (or use a provider
    lifecycle rule), and keep `rclone check`/`lsf` verification; never delete the
    newest archive.
  - **Backblaze B2 / Cloudflare R2 / S3:** configure a bucket lifecycle rule
    (e.g. expire objects older than 30 days or keep only the latest N versions).
    For AWS-compatible S3 use `aws s3api put-bucket-lifecycle-configuration
    --bucket <bucket> --lifecycle-configuration file://lifecycle.json`; apply the
    equivalent lifecycle setting in the B2/R2 dashboard for those providers.
  - **rsync:** add a remote cleanup job/timer restricted to the backup directory,
    e.g. `find /srv/backups/nyan -maxdepth 1 -name 'messages-*.sqlite3.zst'
    -mtime +30 -delete`, and verify the newest archive is present before pruning.
  - Keep at least one verified offsite copy and periodically test a restore.

## Service & Timer Installation

```bash
sudo install -m 0755 -o root -g root deploy/nyan-backup.sh /usr/local/bin/nyan-backup.sh
sudo install -m 0644 -o root -g root deploy/nyan-backup.service /etc/systemd/system/nyan-backup.service
sudo install -m 0644 -o root -g root deploy/nyan-backup.timer /etc/systemd/system/nyan-backup.timer
sudo systemctl daemon-reload
sudo systemctl enable --now nyan-backup.timer
```

`nyan-backup.service` is a oneshot unit running as `User=nyan`/`Group=nyan` with
`ProtectSystem=strict`, `ReadWritePaths=/opt/nyan`, and no `BOT_TOKEN` in its
command line. `nyan-backup.timer` runs daily at 03:30 with `Persistent=true` and
`RandomizedDelaySec=15min`. Verify:

```bash
systemctl list-timers nyan-backup.timer
sudo systemctl start nyan-backup.service
journalctl -u nyan-backup.service -n 50 --no-pager
sudo -u nyan /usr/local/bin/nyan-backup.sh
```

## Verification & Restore

### Supported restore path (quarantine + ledger)

The supported restore command accepts an encrypted `NYANDB1` backup
(`*.sqlite3.aes`, produced by `python storage_admin.py backup` or from the
encrypted Telegram offsite bundle) plus the newest `erasure-guard.aes`:

```bash
python storage_admin.py restore --source <NYANDB1.aes> --target <new.sqlite3> --ledger <erasure-guard.aes>
```

`--target` must be a new, nonexistent path. The command authenticates the ledger,
decrypts and verifies the database, and applies restore quarantine (clears old
access/invites/sessions/outbox/pending updates as implemented by
`storage_admin.py`) before the restored DB is usable. Then update `.env`'s
`DB_PATH` to the new file and restart the bot.

### Raw zstd snapshots from `nyan-backup.sh`

```bash
zstd -t messages-YYYYMMDDTHHMMSSZ.sqlite3.zst
zstd -d messages-YYYYMMDDTHHMMSSZ.sqlite3.zst -o /tmp/inspect.sqlite3
sqlite3 /tmp/inspect.sqlite3 "PRAGMA quick_check;"
```

This only checks/inspects the archive. `storage_admin.py restore` does **not**
accept a raw `.sqlite3.zst` or decompressed SQLite file (`--source` must be a
`NYANDB1` `.aes` backup), and a raw snapshot has not gone through restore
quarantine: old invitations, sessions, outbox, pending updates, or pre-erasure
state could come back. **Do not run the bot on a raw zstd snapshot.** Use it for
offline inspection or a controlled manual recovery, and prefer the supported
restore path above. Keep the newest erasure ledger separately from snapshots so
its monotonic `seq` barrier survives any restore.
