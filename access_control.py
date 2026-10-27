"""Persistent allowlist for additional Business accounts."""

import time


class AccessManager:
    def __init__(self, db, routes, account_labels, protected_ids):
        self.db = db
        self.routes = routes
        self.account_labels = account_labels
        self.protected_ids = set(protected_ids)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS invited_accounts ("
            "user_id INTEGER PRIMARY KEY, label TEXT NOT NULL, granted_at INTEGER NOT NULL)"
        )
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS public_accounts(user_id INTEGER PRIMARY KEY,joined_at INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS blocked_accounts(user_id INTEGER PRIMARY KEY,blocked_at INTEGER NOT NULL);
        ''')
        self.db.commit()
        for row in self.list():
            if row["user_id"] not in self.protected_ids:
                self.routes[row["user_id"]] = row["user_id"]
                self.account_labels[row["user_id"]] = row["label"]
        for row in self.db.execute('SELECT user_id FROM public_accounts WHERE user_id NOT IN (SELECT user_id FROM blocked_accounts)'):
            if row[0] not in self.routes:
                self.routes[row[0]] = row[0]
                self.account_labels[row[0]] = str(row[0])

    def join(self, user_id):
        """Only called for the authenticated sender of a private /start command."""
        if type(user_id) is not int or not 0 < user_id < 2**63:
            raise ValueError('Некорректный Telegram ID')
        if self.db.execute('SELECT 1 FROM blocked_accounts WHERE user_id=?', (user_id,)).fetchone():
            return False
        if user_id in self.routes:
            return True
        self.db.execute('INSERT OR IGNORE INTO public_accounts VALUES(?,?)', (user_id, int(time.time())))
        self.db.commit()
        self.routes[user_id] = user_id
        self.account_labels[user_id] = str(user_id)
        return True

    def list(self):
        return self.db.execute(
            "SELECT user_id,label,granted_at FROM invited_accounts ORDER BY granted_at,user_id"
        ).fetchall()

    def grant(self, user_id, label=None):
        if user_id <= 0:
            raise ValueError("Нужен положительный числовой Telegram ID")
        if user_id in self.protected_ids:
            raise ValueError("Этот аккаунт уже настроен в .env")
        label = (label or str(user_id)).strip()
        if not label or len(label) > 50:
            raise ValueError("Имя должно содержать от 1 до 50 символов")
        self.db.execute(
            "INSERT INTO invited_accounts(user_id,label,granted_at) VALUES(?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET label=excluded.label",
            (user_id, label, int(time.time())),
        )
        self.db.execute('DELETE FROM blocked_accounts WHERE user_id=?', (user_id,))
        self.db.commit()
        self.routes[user_id] = user_id
        self.account_labels[user_id] = label

    def revoke(self, user_id):
        if user_id in self.protected_ids:
            raise ValueError("Аккаунт из .env нельзя отключить этой командой")
        existed = user_id in self.routes
        self.db.execute("DELETE FROM invited_accounts WHERE user_id=?", (user_id,))
        self.db.execute('DELETE FROM public_accounts WHERE user_id=?', (user_id,))
        if existed:
            self.db.execute('INSERT OR REPLACE INTO blocked_accounts VALUES(?,?)', (user_id, int(time.time())))
        self.db.commit()
        if existed:
            self.routes.pop(user_id, None)
            self.account_labels.pop(user_id, None)
        return existed
