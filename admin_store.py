"""Durable, additive storage for the owner-only admin console.

The module is intentionally independent from ``app.py`` so the proposal can be
tested with an in-memory database and an AsyncMock Telegram object.
"""
import json
import secrets
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS membership_manual_terms(
  owner_id INTEGER PRIMARY KEY,
  mode TEXT NOT NULL CHECK(mode IN ('floor','exact')),
  pro_until INTEGER NOT NULL,
  updated_by INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS admin_audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  request_id TEXT NOT NULL UNIQUE,
  actor_id INTEGER NOT NULL,
  action TEXT NOT NULL,
  target_owner INTEGER,
  target_actor INTEGER,
  before_json TEXT,
  after_json TEXT,
  result TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS admin_audit_target ON admin_audit(target_owner,id);
CREATE INDEX IF NOT EXISTS admin_audit_created ON admin_audit(created_at,id);
CREATE TABLE IF NOT EXISTS admin_sessions(
  actor_id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  target_owner INTEGER,
  payload TEXT NOT NULL,
  nonce TEXT NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS admin_nonces(
  nonce TEXT PRIMARY KEY,
  actor_id INTEGER NOT NULL,
  action TEXT NOT NULL,
  target_owner INTEGER,
  payload TEXT NOT NULL,
  expires_at INTEGER NOT NULL,
  used_at INTEGER
);
CREATE INDEX IF NOT EXISTS admin_nonces_expiry ON admin_nonces(expires_at,used_at);
CREATE TABLE IF NOT EXISTS broadcast_jobs(
  id TEXT PRIMARY KEY,
  created_by INTEGER NOT NULL,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  text TEXT NOT NULL DEFAULT '',
  audience TEXT NOT NULL DEFAULT 'all',
  status TEXT NOT NULL DEFAULT 'draft',
  total INTEGER NOT NULL DEFAULT 0,
  sent INTEGER NOT NULL DEFAULT 0,
  failed INTEGER NOT NULL DEFAULT 0,
  unknown INTEGER NOT NULL DEFAULT 0,
  started_at INTEGER,
  finished_at INTEGER,
  last_error TEXT
);
CREATE INDEX IF NOT EXISTS broadcast_jobs_owner ON broadcast_jobs(created_by,updated_at);
CREATE TABLE IF NOT EXISTS broadcast_recipients(
  job_id TEXT NOT NULL,
  owner_id INTEGER NOT NULL,
  state TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0,
  retry_at INTEGER NOT NULL DEFAULT 0,
  message_id INTEGER,
  error_code TEXT,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY(job_id,owner_id)
);
CREATE INDEX IF NOT EXISTS broadcast_recipients_ready ON broadcast_recipients(state,retry_at,job_id);
CREATE TABLE IF NOT EXISTS broadcast_optouts(
  owner_id INTEGER PRIMARY KEY,
  reason TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS broadcast_runtime(
  id INTEGER PRIMARY KEY CHECK(id=1),
  retry_after INTEGER NOT NULL DEFAULT 0
);
"""


def _json(value):
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class AdminStore:
    """Transactional state for manual Pro terms, audit and UI sessions."""

    def __init__(self, db):
        self.db = db
        db.executescript(SCHEMA)
        db.commit()

    # -- manual Pro terms -------------------------------------------------
    def manual_term(self, owner):
        row = self.db.execute(
            'SELECT owner_id,mode,pro_until,updated_by,updated_at,reason '
            'FROM membership_manual_terms WHERE owner_id=?', (owner,)
        ).fetchone()
        return dict(row) if row else None

    def set_manual_term(self, owner, mode, until, actor, action, reason='',
                        request_id=None, now=None):
        if mode not in ('floor', 'exact'):
            raise ValueError('Неизвестный режим ручного срока.')
        if type(until) is not int or until < 0:
            raise ValueError('Некорректный срок.')
        now = int(time.time()) if now is None else int(now)
        request_id = request_id or secrets.token_hex(8)
        before = self.manual_term(owner)
        with self.db:
            self.db.execute(
                'INSERT INTO membership_manual_terms(owner_id,mode,pro_until,updated_by,updated_at,reason) '
                'VALUES(?,?,?,?,?,?) ON CONFLICT(owner_id) DO UPDATE SET mode=excluded.mode,'
                'pro_until=excluded.pro_until,updated_by=excluded.updated_by,'
                'updated_at=excluded.updated_at,reason=excluded.reason',
                (owner, mode, until, actor, now, reason),
            )
            after = self.manual_term(owner)
            self.audit(actor, action, target_owner=owner, before=before, after=after,
                       result='ok', request_id=request_id, now=now)
            self.touch_web_cache()
        return before, after

    def clear_manual_term(self, owner, actor, action, reason='',
                          request_id=None, now=None):
        now = int(time.time()) if now is None else int(now)
        request_id = request_id or secrets.token_hex(8)
        before = self.manual_term(owner)
        with self.db:
            self.db.execute('DELETE FROM membership_manual_terms WHERE owner_id=?', (owner,))
            self.audit(actor, action, target_owner=owner, before=before, after=None,
                       result='ok', request_id=request_id, now=now)
            self.touch_web_cache()
        return before

    # -- audit ------------------------------------------------------------
    def audit(self, actor, action, target_owner=None, target_actor=None,
              before=None, after=None, result='ok', request_id=None, now=None):
        now = int(time.time()) if now is None else int(now)
        request_id = request_id or secrets.token_hex(8)
        self.db.execute(
            'INSERT OR IGNORE INTO admin_audit(request_id,actor_id,action,target_owner,'
            'target_actor,before_json,after_json,result,created_at) VALUES(?,?,?,?,?,?,?,?,?)',
            (request_id, actor, action, target_owner, target_actor,
             _json(before), _json(after), result, now),
        )
        return request_id

    def audit_page(self, offset=0, target_owner=None, limit=10):
        offset = max(0, int(offset))
        limit = max(1, min(50, int(limit)))
        if target_owner is None:
            total = self.db.execute('SELECT COUNT(*) FROM admin_audit').fetchone()[0]
            rows = self.db.execute(
                'SELECT * FROM admin_audit ORDER BY id DESC LIMIT ? OFFSET ?',
                (limit, offset),
            ).fetchall()
        else:
            total = self.db.execute(
                'SELECT COUNT(*) FROM admin_audit WHERE target_owner=?', (target_owner,)
            ).fetchone()[0]
            rows = self.db.execute(
                'SELECT * FROM admin_audit WHERE target_owner=? ORDER BY id DESC LIMIT ? OFFSET ?',
                (target_owner, limit, offset),
            ).fetchall()
        return dict(total=total, offset=offset, limit=limit, rows=[dict(row) for row in rows])

    # -- one-shot actions and text sessions ------------------------------
    def issue_nonce(self, actor, action, target_owner=None, payload=None,
                    ttl=300, now=None):
        now = int(time.time()) if now is None else int(now)
        nonce = secrets.token_hex(6)
        self.db.execute(
            'INSERT INTO admin_nonces(nonce,actor_id,action,target_owner,payload,expires_at) '
            'VALUES(?,?,?,?,?,?)',
            (nonce, actor, action, target_owner, _json(payload or {}), now + ttl),
        )
        self.db.commit()
        return nonce

    def peek_nonce(self, nonce, actor, action, now=None):
        now = int(time.time()) if now is None else int(now)
        row = self.db.execute(
            'SELECT * FROM admin_nonces WHERE nonce=? AND actor_id=? AND action=? '
            'AND used_at IS NULL AND expires_at>=?', (nonce, actor, action, now)
        ).fetchone()
        if row is None:
            return None
        result = dict(row)
        try:
            result['payload'] = json.loads(result.get('payload') or '{}')
        except (TypeError, ValueError):
            result['payload'] = {}
        return result

    def consume_nonce(self, nonce, actor, action, now=None):
        """Consume exactly once. Returns the saved payload or None."""
        now = int(time.time()) if now is None else int(now)
        with self.db:
            row = self.db.execute(
                'SELECT * FROM admin_nonces WHERE nonce=? AND actor_id=? AND action=? '
                'AND used_at IS NULL AND expires_at>=?', (nonce, actor, action, now)
            ).fetchone()
            if row is None:
                return None
            changed = self.db.execute(
                'UPDATE admin_nonces SET used_at=? WHERE nonce=? AND used_at IS NULL',
                (now, nonce),
            ).rowcount
            if not changed:
                return None
        result = dict(row)
        try:
            result['payload'] = json.loads(result.get('payload') or '{}')
        except (TypeError, ValueError):
            result['payload'] = {}
        return result

    def set_session(self, actor, kind, target_owner=None, payload=None,
                    ttl=600, now=None):
        now = int(time.time()) if now is None else int(now)
        nonce = secrets.token_hex(6)
        self.db.execute(
            'INSERT INTO admin_sessions(actor_id,kind,target_owner,payload,nonce,expires_at) '
            'VALUES(?,?,?,?,?,?) ON CONFLICT(actor_id) DO UPDATE SET kind=excluded.kind,'
            'target_owner=excluded.target_owner,payload=excluded.payload,'
            'nonce=excluded.nonce,expires_at=excluded.expires_at',
            (actor, kind, target_owner, _json(payload or {}), nonce, now + ttl),
        )
        self.db.commit()
        return nonce

    def clear_session(self, actor):
        changed = self.db.execute('DELETE FROM admin_sessions WHERE actor_id=?', (actor,)).rowcount
        self.db.commit()
        return bool(changed)

    def peek_session(self, actor, now=None):
        now = int(time.time()) if now is None else int(now)
        row = self.db.execute(
            'SELECT * FROM admin_sessions WHERE actor_id=? AND expires_at>=?',
            (actor, now),
        ).fetchone()
        if row is None:
            return None
        result = dict(row)
        try:
            result['payload'] = json.loads(result.get('payload') or '{}')
        except (TypeError, ValueError):
            result['payload'] = {}
        return result

    def pop_session(self, actor, now=None):
        now = int(time.time()) if now is None else int(now)
        with self.db:
            row = self.db.execute(
                'SELECT * FROM admin_sessions WHERE actor_id=? AND expires_at>=?',
                (actor, now),
            ).fetchone()
            self.db.execute('DELETE FROM admin_sessions WHERE actor_id=?', (actor,))
        if row is None:
            return None
        result = dict(row)
        try:
            result['payload'] = json.loads(result.get('payload') or '{}')
        except (TypeError, ValueError):
            result['payload'] = {}
        return result

    # -- web cache --------------------------------------------------------
    def touch_web_cache(self):
        if self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='web_owner_cache_revisions'"
        ).fetchone():
            self.db.execute(
                'INSERT INTO web_owner_cache_revisions(owner_id, revision) VALUES(0, 1) '
                'ON CONFLICT(owner_id) DO UPDATE SET revision=revision+1'
            )
        if self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='web_stats_revision'"
        ).fetchone():
            self.db.execute('UPDATE web_stats_revision SET value=value+1 WHERE id=1')

    # -- retention --------------------------------------------------------
    def cleanup(self, now=None):
        now = int(time.time()) if now is None else int(now)
        with self.db:
            self.db.execute('DELETE FROM admin_sessions WHERE expires_at<?', (now,))
            self.db.execute('DELETE FROM admin_nonces WHERE expires_at<?', (now,))
            self.db.execute('DELETE FROM admin_audit WHERE created_at<?', (now - 365 * 86400,))
            old = self.db.execute(
                "SELECT id FROM broadcast_jobs WHERE status IN ('done','cancelled') "
                'AND COALESCE(finished_at,updated_at)<?', (now - 180 * 86400,)
            ).fetchall()
            for row in old:
                self.db.execute('DELETE FROM broadcast_recipients WHERE job_id=?', (row[0],))
                self.db.execute('DELETE FROM broadcast_jobs WHERE id=?', (row[0],))
