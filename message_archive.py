"""Encrypted, owner-scoped archive of received messages and accepted revisions."""
import json
import time
import unicodedata
from business_tools import cache_revision


class MessageArchive:
    def __init__(self, db, routes, cipher):
        self.db, self.routes, self.cipher = db, routes, cipher

    def migrate(self):
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS archive_messages(
            id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, account_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, created_at INTEGER NOT NULL,
            deleted_at INTEGER, UNIQUE(account_id,chat_id,message_id));
          CREATE INDEX IF NOT EXISTS archive_owner ON archive_messages(owner_id,account_id,chat_id,id);
          CREATE TABLE IF NOT EXISTS archive_versions(
            id INTEGER PRIMARY KEY, entry_id INTEGER NOT NULL, event_key TEXT NOT NULL UNIQUE,
            kind TEXT NOT NULL, observed_at INTEGER NOT NULL, data TEXT);
          CREATE INDEX IF NOT EXISTS archive_history ON archive_versions(entry_id,id);
          CREATE INDEX IF NOT EXISTS archive_observed_at ON archive_versions(observed_at);
          CREATE INDEX IF NOT EXISTS archive_created_at ON archive_messages(created_at);
        ''')
        self.db.commit()

    def record(self, owner, account, key, event_key, kind, record=None, now=None):
        # Current bodies live in messages. The archive only needs old bodies
        # for edits and the final body for deletions.
        if kind == 'message' or self.cipher is None or self.routes.get(account) != owner:
            return
        now = int(time.time()) if now is None else now
        self.db.execute('INSERT OR IGNORE INTO archive_messages(owner_id,account_id,chat_id,message_id,created_at) VALUES(?,?,?,?,?)',
                        (owner,account,key[1],key[2],now))
        entry=self.db.execute('SELECT id,owner_id FROM archive_messages WHERE account_id=? AND chat_id=? AND message_id=?',
                              (account,key[1],key[2])).fetchone()
        if entry['owner_id'] != owner:
            raise ValueError('Archive ownership mismatch')
        data=self.cipher.seal_record_blob(record) if record is not None else None
        changed=self.db.execute('INSERT OR IGNORE INTO archive_versions(entry_id,event_key,kind,observed_at,data) VALUES(?,?,?,?,?)',
                               (entry['id'],str(event_key)+':'+str(key[2]),kind,now,data)).rowcount
        if changed and kind=='delete':
            self.db.execute('UPDATE archive_messages SET deleted_at=? WHERE id=?',(now,entry['id']))
        if changed:
            cache_revision.bump(self.db, owner, commit=False)

    def seed_existing(self):
        """Legacy migration is handled by scripts/migrate_storage_v2.py."""
        return

    def _open(self, data):
        if data is None:
            return None
        from message_crypto import is_record_blob
        if is_record_blob(data):
            record = self.cipher.open_record_blob(data)
        else:
            record = self.cipher.open_payload({'old': json.loads(data)})['old']
        from notification_content import open_metadata
        return open_metadata(record, self.cipher)

    def prune(self, cutoff):
        # Versions age independently: an old entry can receive a recent edit
        # or deletion and must not lose that body just because it was created
        # earlier.
        self.db.execute('DELETE FROM archive_versions WHERE observed_at<?',(cutoff,))
        self.db.execute('DELETE FROM archive_messages WHERE created_at<? AND NOT EXISTS('
                        'SELECT 1 FROM archive_versions v WHERE v.entry_id=archive_messages.id)',(cutoff,))

    @staticmethod
    def normalized(text):
        return unicodedata.normalize('NFC',text).casefold()

    def chats(self, owner, account=None, limit=200, cursor=None):
        accounts = tuple(a for a, o in self.routes.items() if o == owner and (account is None or a == account))
        if not accounts:
            raise LookupError('Unknown account')
        after = (0, -9223372036854775808)
        if cursor:
            try:
                after = tuple(map(int, cursor.split(':')))
                if len(after) != 2: raise ValueError()
            except (ValueError, AttributeError):
                raise ValueError('Invalid archive cursor') from None
        rows = self.db.execute(
            'SELECT a.account_id,a.chat_id,COUNT(v.id) AS revisions,'
            "SUM(CASE WHEN v.kind='delete' THEN 1 ELSE 0 END) AS deleted,"
            "SUM(CASE WHEN v.kind='edit' THEN 1 ELSE 0 END) AS edited,"
            'MAX(v.observed_at) AS last_at '
            'FROM archive_messages a JOIN archive_versions v ON v.entry_id=a.id '
            'WHERE a.owner_id=? AND a.account_id IN (' + ','.join('?' for _ in accounts) + ') '
            'AND (a.account_id,a.chat_id)>(?,?) '
            'GROUP BY a.account_id,a.chat_id ORDER BY a.account_id,a.chat_id LIMIT ?',
            (owner, *accounts, *after, limit)).fetchall()
        result = []
        for row in rows:
            name = self.db.execute(
                'SELECT display_name,username FROM business_chat_stats WHERE account_id=? AND chat_id=?',
                (row['account_id'], row['chat_id'])).fetchone()
            result.append(dict(account_id=row['account_id'], chat_id=row['chat_id'],
                               name=(name['display_name'] if name else None) or str(row['chat_id']),
                               username=name['username'] if name else None,
                               revisions=row['revisions'], deleted=row['deleted'],
                               edited=row['edited'], last_at=row['last_at']))
        return result

    def chat_page(self, owner, account=None, cursor=None, limit=200):
        rows = self.chats(owner, account, limit+1, cursor)
        more = len(rows)>limit
        rows = rows[:limit]
        return dict(chats=rows, has_more=more,
                    cursor=f"{rows[-1]['account_id']}:{rows[-1]['chat_id']}" if more else None)

    def query(self, owner, account=None, chat=None, cursor=0, query='', mode='all', events=False, limit=40):
        accounts=tuple(a for a,o in self.routes.items() if o==owner and (account is None or a==account))
        if not accounts:
            raise LookupError('Unknown account')
        if mode not in ('all','deleted','edited') or cursor<0 or len(query)>200:
            raise ValueError('Invalid archive filter')
        if self.cipher is None:
            raise LookupError('Archive encryption unavailable')
        # Search revisions as well as current messages. Work is bounded per page;
        # an empty matching page can still carry a continuation cursor.
        events=bool(events or query)
        where=['a.owner_id=?','a.account_id IN ('+','.join('?' for _ in accounts)+')']
        args=[owner,*accounts]
        if chat is not None:
            where.append('a.chat_id=?');args.append(chat)
        if mode=='deleted':where.append('a.deleted_at IS NOT NULL')
        if mode=='edited':where.append("EXISTS(SELECT 1 FROM archive_versions e WHERE e.entry_id=a.id AND e.kind='edit')")
        if not events:
            where.append('v.id=(SELECT MAX(t.id) FROM archive_versions t WHERE t.entry_id=a.id)')
        if cursor:
            where.append('v.id<?');args.append(cursor)
        rows=self.db.execute('SELECT a.*,v.id AS version_id,v.kind,v.observed_at,v.data '
            'FROM archive_versions v JOIN archive_messages a ON a.id=v.entry_id WHERE '+' AND '.join(where)+
            ' ORDER BY v.id DESC LIMIT 301',args).fetchall()
        items=[];last=0;scanned=0
        for row in rows[:300]:
            scanned+=1;last=row['version_id']
            record=self._open(row['data'])
            text=(record or {}).get('text') or (record or {}).get('caption') or ''
            if query and self.normalized(query) not in self.normalized(text):
                continue
            items.append(dict(id=row['id'],version_id=row['version_id'],account_id=row['account_id'],
                chat_id=row['chat_id'],message_id=row['message_id'],kind=row['kind'],
                observed_at=row['observed_at'],deleted_at=row['deleted_at'],record=record,
                revisions=self.db.execute('SELECT COUNT(*) FROM archive_versions WHERE entry_id=?',(row['id'],)).fetchone()[0]))
            if len(items)>=limit:break
        more=bool(last and (scanned<len(rows)))
        return dict(items=items,cursor=last if more else None,has_more=more,searches_revisions=bool(query))

    def history(self, owner, entry, cursor=0):
        row=self.db.execute('SELECT * FROM archive_messages WHERE id=? AND owner_id=?',(entry,owner)).fetchone()
        if not row or self.routes.get(row['account_id'])!=owner:
            raise LookupError('Unknown archived message')
        rows=self.db.execute('SELECT * FROM archive_versions WHERE entry_id=? AND (?=0 OR id<?) ORDER BY id DESC LIMIT 51',
                             (entry,cursor,cursor)).fetchall()
        return dict(items=[dict(id=r['id'],kind=r['kind'],observed_at=r['observed_at'],record=self._open(r['data'])) for r in rows[:50]],
            cursor=rows[49]['id'] if len(rows)>50 else None,has_more=len(rows)>50)
