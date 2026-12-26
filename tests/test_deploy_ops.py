"""Static/deploy ops invariants and bash syntax checks (no network)."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read_text(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


class DeployArtifactInvariantTests(unittest.TestCase):
    def test_required_files_exist_with_lf(self):
        expected = [
            'deploy/README.md',
            'deploy/nginx-nyan.conf',
            'deploy/nyan-payment.service',
            'deploy/nyan-backup.sh',
            'deploy/nyan-backup.service',
            'deploy/nyan-backup.timer',
            'deploy/nyan-disk-alert.sh',
            'deploy/nyan-disk-alert.service',
            'deploy/nyan-disk-alert.timer',
            'deploy/needrestart-nyan.conf',
            'deploy/offsite-backup.env.example',
            'deploy/yuki-memory.conf',
            'docs/OFFSITE_BACKUP.md',
        ]
        for rel in expected:
            path = ROOT / rel
            self.assertTrue(path.is_file(), f'Missing {rel}')
            raw = path.read_bytes()
            self.assertNotIn(b'\r\n', raw, f'CRLF found in {rel}')

    def test_backup_script_hardening(self):
        text = read_text('deploy/nyan-backup.sh')
        for snippet in (
            'NYAN_DB',
            'DB_PATH',
            '/opt/nyan/messages.sqlite3',
            'PRAGMA busy_timeout=15000;',
            '.backup',
            'PRAGMA quick_check',
            '"$quick_check" != "ok"',
            '[[ ! -s "$DB" ]]',
            '[[ ! -s "$TMP" ]]',
            'zstd -3 -T0',
            'zstd -t -q',
            'flock -n 9',
            'mktemp -d',
            'NYAN_BACKUP_KEEP',
            '^[0-9]+$',
            '10#$KEEP',
            'set -a',
            'source "$OFFSITE_ENV"',
            'set +a',
            'trap cleanup EXIT',
            'rm -rf -- "$WORK_DIR"',
            'not a readable file',
            'Unknown OFFSITE_MODE',
            'BatchMode=yes',
            'StrictHostKeyChecking=yes',
            'UserKnownHostsFile=',
            '/etc/nyan/ssh_known_hosts',
            'OFFSITE_RSYNC_SSH_KEY',
        ):
            self.assertIn(snippet, text, f'Missing backup hardening: {snippet}')

        # Validate the live DB before snapshotting and verify the archive before legacy cleanup.
        self.assertLess(text.index('[[ ! -s "$DB" ]]'), text.index('.backup'))
        self.assertLess(text.index('PRAGMA quick_check'), text.index('zstd -3'))
        self.assertLess(text.index('zstd -t -q'), text.index('.sqlite3.gz'))
        self.assertLess(text.index('set -a'), text.index('source "$OFFSITE_ENV"'))
        self.assertLess(text.index('source "$OFFSITE_ENV"'), text.index('set +a'))
        # Cleanup must only remove the run-owned temp dir, not a possibly pre-existing archive.
        self.assertNotIn('rm -f "$OUT"', text)
        # The SSH key path must not be interpolated unquoted into the rsync -e string.
        self.assertNotIn('ssh -i ${OFFSITE_RSYNC_SSH_KEY}', text)
        self.assertIn('known_hosts_q=', text)
        self.assertIn('key_q=', text)
        # Collision-safe archive naming uses pid/suffix instead of overwriting.
        self.assertIn('messages-$STAMP-$$-$suffix.sqlite3.zst', text)
        self.assertIn('mv -n --', text)

    def test_backup_service_and_timer(self):
        service = read_text('deploy/nyan-backup.service')
        for snippet in (
            'Type=oneshot',
            'User=nyan',
            'Group=nyan',
            'WorkingDirectory=/opt/nyan',
            'ExecStart=/usr/local/bin/nyan-backup.sh',
            'ProtectSystem=strict',
            'ProtectHome=yes',
            'PrivateTmp=yes',
            'NoNewPrivileges=yes',
            'ReadWritePaths=/opt/nyan',
        ):
            self.assertIn(snippet, service)
        timer = read_text('deploy/nyan-backup.timer')
        for snippet in (
            'OnCalendar=',
            'Persistent=true',
            'Unit=nyan-backup.service',
            'WantedBy=timers.target',
        ):
            self.assertIn(snippet, timer)

    def test_nginx_xff_and_tls_modes(self):
        nginx = read_text('deploy/nginx-nyan.conf')
        self.assertIn('proxy_set_header X-Forwarded-For $remote_addr;', nginx)
        self.assertNotIn('$proxy_add_x_forwarded_for', nginx)
        for snippet in (
            'listen 443 ssl http2;',
            'server_name nyaaa.moe;',
            'server_name www.nyaaa.moe;',
            'server_name web.nyaaa.moe;',
            'server_name stats.nyaaa.moe;',
            'return 301 https://nyaaa.moe$request_uri;',
            '/etc/nginx/ssl/nyan/origin.pem',
            '/etc/nginx/ssl/nyan/origin.key',
            'client_max_body_size 96m;',
            'proxy_request_buffering on;',
            'proxy_read_timeout 120s;',
            'root /var/www/nyan;',
            'root /var/www/nyan-web;',
            'try_files $uri @backend;',
            'proxy_pass http://127.0.0.1:8080;',
            'real_ip_header CF-Connecting-IP;',
            '127.0.0.1:8080',
            'WEBAPP_SSL_CERT',
            '443',
        ):
            self.assertIn(snippet, nginx)
        self.assertEqual(nginx.count('proxy_set_header X-Forwarded-For $remote_addr;'), 3)

    def test_disk_alert_service_and_script(self):
        service = read_text('deploy/nyan-disk-alert.service')
        for snippet in (
            'User=nyan',
            'Group=nyan',
            'StateDirectory=nyan-disk-alert',
            'ReadWritePaths=/var/lib/nyan-disk-alert',
            'ExecStart=/usr/local/bin/nyan-disk-alert.sh',
        ):
            self.assertIn(snippet, service)
        self.assertNotIn('User=root', service)

        text = read_text('deploy/nyan-disk-alert.sh')
        self.assertNotIn(r'\x27', text)
        self.assertIn('-v sq="\'"', text)
        self.assertIn('10#$THRESHOLD', text)
        self.assertIn('NYAN_DISK_EXTRA_MOUNTS', text)
        self.assertIn('mounts=("/")', text)
        for snippet in (
            '--threshold',
            '--test',
            'logger ',
            'api.telegram.org/bot',
            '--config -',
            'cfg_escape',
            'env file missing or unreadable',
            'BOT_TOKEN or MY_CHAT_ID',
        ):
            self.assertIn(snippet, text, f'Missing disk-alert snippet: {snippet}')
        # Token must not be placed directly in the curl URL/argv.
        self.assertNotIn('api.telegram.org/bot${BOT_TOKEN}', text)
        self.assertNotIn('api.telegram.org/bot$BOT_TOKEN', text)
        # Cooldown is written only after env validation and Telegram delivery succeed.
        self.assertLess(text.index('curl -fsS'), text.index('COOLDOWN_TMP="$(mktemp'))
        self.assertIn("mv -f -- \"$COOLDOWN_TMP\" \"$COOLDOWN_FILE\"", text)

    def test_payment_unit_embeds_conflict_guard(self):
        unit = read_text('deploy/nyan-payment.service')
        for snippet in (
            'User=nyan',
            'Group=nyan',
            'WorkingDirectory=/opt/nyan',
            'ExecStart=/opt/nyan/.venv/bin/python payment_bot.py',
            'After=network-online.target nyan.service',
            'ProtectSystem=strict',
            'ReadWritePaths=/opt/nyan',
            'PAYMENT_BOT_EMBEDDED',
            'EnvironmentFile=-/opt/nyan/.env',
            'ExecCondition=',
        ):
            self.assertIn(snippet, unit)
        self.assertLess(unit.index('ExecCondition='), unit.index('ExecStart='))

    def test_offsite_docs_truthful_and_installable(self):
        doc = read_text('docs/OFFSITE_BACKUP.md')
        self.assertNotIn('new2.key', doc)
        for snippet in (
            'not a whole-database encryption format',
            'metadata',
            'plaintext',
            'crypt',
            'SSE',
            'storage_admin.py restore --source <NYANDB1.aes> --target <new.sqlite3> --ledger <erasure-guard.aes>',
            'Do not run the bot on a raw zstd snapshot',
            'nyan-backup.service',
            'nyan-backup.timer',
            'Persistent=true',
            'NYAN_BACKUP_KEEP',
            '/etc/nyan/offsite-backup.env',
            '0640 root:nyan',
            'min-age',
            'lifecycle',
            'quick_check',
            'zstd -t',
        ):
            self.assertIn(snippet, doc, f'Missing OFFSITE_BACKUP doc item: {snippet}')

    def test_deploy_readme_covers_all_artifacts_and_checks(self):
        doc = read_text('deploy/README.md')
        for artifact in (
            'nyan-backup.sh',
            'nyan-backup.service',
            'nyan-backup.timer',
            'nyan-disk-alert.sh',
            'nyan-disk-alert.service',
            'nyan-disk-alert.timer',
            'nyan-payment.service',
            'nginx-nyan.conf',
            'needrestart-nyan.conf',
            'offsite-backup.env.example',
            'yuki-memory.conf',
        ):
            self.assertIn(artifact, doc)
        for snippet in (
            'nginx -t',
            'systemd-analyze verify',
            'bash -n',
            '/etc/needrestart/conf.d/nyan.conf',
            '/etc/systemd/system/nyan.service.d/memory.conf',
            'PAYMENT_BOT_EMBEDDED',
            'X-Forwarded-For',
            'WEBAPP_SSL_CERT',
            '443',
        ):
            self.assertIn(snippet, doc, f'Missing deploy README item: {snippet}')
        self.assertIn('unused', doc.lower())

    def test_documentation_matches_code(self):
        for rel in ('README.md', 'README.ru.md'):
            text = read_text(rel)
            self.assertNotIn('752', text)
            self.assertIn('853', text)
            self.assertIn('95 MB' if rel == 'README.md' else '95 МБ', text)
            self.assertNotIn('128 MB', text)
            self.assertNotIn('128 МБ', text)
        guide = read_text('USER_GUIDE.md')
        self.assertIn('95 МБ', guide)
        self.assertNotIn('128 МБ', guide)

        retention = read_text('docs/STORAGE_RETENTION.md')
        self.assertIn('subscription_notices', retention)
        self.assertIn('365', retention)
        self.assertIn('attempted_at', retention)
        self.assertIn('ERASE_BATCH_SIZE = 500', retention)
        self.assertNotIn('Ключи однократной доставки: чеки, D5, отмена, срок. Не удалять по возрасту', retention)
        release = read_text('docs/RELEASE_OPERATIONS.md')
        self.assertIn('250', release)
        self.assertIn('500', release)
        self.assertIn('ERASE_BATCH_SIZE', release)

        # The documented restore command matches the actual storage_admin CLI surface.
        admin = read_text('storage_admin.py')
        for option in ('--source', '--target', '--ledger'):
            self.assertIn(option, admin)
        # Maintenance and code values referenced in the docs.
        app = read_text('app.py')
        self.assertIn("kind IN ('d1','quiet7','soon3','expired')", app)
        self.assertIn('365*86400', app)
        self.assertIn('ERASE_BATCH_SIZE = 500', read_text('product_state.py'))

    def test_bash_syntax_when_bash_available(self):
        bash = shutil.which('bash')
        if not bash:
            self.skipTest('bash not available on this host')
        scripts = sorted((ROOT / 'deploy').glob('*.sh'))
        self.assertTrue(scripts)
        for script in scripts:
            result = subprocess.run(
                [bash, '-n', str(script)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, f'{script.name}: {result.stderr}')


if __name__ == '__main__':
    unittest.main()
