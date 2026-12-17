"""Owner-scoped logical archive feed over current messages and archived revisions.

The existing ``MessageArchive.query`` is an event journal: it returns one row for
every stored edit/delete version.  This module builds a conversation view where
one Telegram message appears once, while its current body and its stored history
stay distinguishable.

Nothing here writes to the database.  It only reads the owner's accounts, the
current ``messages`` rows and the encrypted ``archive_*`` rows that already
exist.  Both sources are merged by one ordered SQL statement with one LIMIT, so
a page cursor never moves past rows that another source has not yielded yet.
Decryption is bounded by one fixed per-request scan budget; SQL only orders
metadata.  When the budget ends inside a message history, the cursor records the
entry and the version position so the next request continues there.
"""
from __future__ import annotations

import base64
import json
import unicodedata

from message_crypto import EncryptionError, is_record_blob

FEED_SOURCE = "logical"
MAX_QUERY = 200
MAX_LIMIT = 100
MAX_BATCH = 300
MAX_SCAN = 300
_CURSOR_FEED = 5
_CURSOR_SEARCH = 7
_MAX_SQL = 9223372036854775807


def _accounts(routes, owner, account=None):
    values = sorted(a for a, destination in routes.items()
                    if destination == owner and (account is None or a == account))
    if not values:
        raise LookupError("Unknown account")
    return values


def _placeholders(values):
    return ",".join("?" for _ in values)


def _encode_cursor(values):
    raw = json.dumps(values, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(cursor, size):
    if not cursor:
        return None
    allowed = size if isinstance(size, tuple) else (size,)
    try:
        padded = cursor + "=" * ((4 - len(cursor) % 4) % 4)
        values = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("ascii"))
        if not isinstance(values, list) or len(values) not in allowed:
            raise ValueError
        return values
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
        raise ValueError("Invalid archive cursor") from None


def _normalized(value):
    return unicodedata.normalize("NFC", value or "").casefold()


def _record_text(record):
    if not isinstance(record, dict):
        return ""
    value = record.get("text") or record.get("caption") or ""
    return value if isinstance(value, str) else ""


def _open_record(cipher, data):
    """Return ``(record, state)`` without inventing a body for missing data."""
    if data is None:
        return None, "not_saved"
    try:
        if is_record_blob(data):
            record = cipher.open_record_blob(data)
        else:
            raw = json.loads(data) if isinstance(data, (str, bytes, bytearray)) else data
            if isinstance(raw, dict) and set(raw) == {"old"}:
                raw = raw["old"]
            if not isinstance(raw, dict):
                raise ValueError("record")
            record = cipher.open_payload({"old": raw})["old"] if cipher else raw
        if not isinstance(record, dict):
            raise ValueError("record")
        from notification_content import open_metadata
        return open_metadata(record, cipher), "ready"
    except (EncryptionError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        # The caller only receives a state flag.  Never log or return ciphertext.
        return None, "unreadable"


def _matches(record, query):
    if not query:
        return True
    return _normalized(query) in _normalized(_record_text(record))


def _feed_key(row):
    return (int(row["sort_at"]), int(row["account_id"]), int(row["chat_id"]),
            int(row["message_id"]), str(row["source"]))


def _current_sql(owner, accounts, chat, after, limit, keys=None):
    where = ["c.account_id IN (" + _placeholders(accounts) + ")"]
    args = [owner, *accounts]
    if chat is not None:
        where.append("m.chat_id=?")
        args.append(int(chat))
    if keys:
        clauses = []
        for account, chat_id, message_id in keys:
            clauses.append("(c.account_id=? AND m.chat_id=? AND m.message_id=?)")
            args.extend((int(account), int(chat_id), int(message_id)))
        where.append("(" + " OR ".join(clauses) + ")")
    # One logical message can exist under an old and a new business connection.
    # Keep the newest stored row without decrypting or grouping the whole table.
    where.append(
        "NOT EXISTS (SELECT 1 FROM messages m2 "
        "JOIN connections c2 ON c2.connection_id=m2.connection_id "
        "WHERE c2.account_id=c.account_id AND m2.chat_id=m.chat_id "
        "AND m2.message_id=m.message_id "
        "AND (m2.created_at,m2.rowid)>(m.created_at,m.rowid))")
    if after:
        where.append(
            "(CASE WHEN a.deleted_at IS NOT NULL THEN a.deleted_at ELSE m.created_at END,"
            "c.account_id,m.chat_id,m.message_id,'m')<(?,?,?,?,?)")
        args.extend(after)
    sql = f"""
        SELECT 'm' AS source,c.account_id,m.chat_id,m.message_id,m.connection_id,
               CASE WHEN a.deleted_at IS NOT NULL THEN a.deleted_at ELSE m.created_at END AS sort_at,
               m.created_at AS saved_at,m.data,a.id AS entry_id,a.deleted_at,
               COALESCE((SELECT COUNT(*) FROM archive_versions v WHERE v.entry_id=a.id),0) AS versions,
               COALESCE((SELECT COUNT(*) FROM archive_versions v WHERE v.entry_id=a.id AND v.kind='edit'),0) AS edits,
               (SELECT v.kind FROM archive_versions v WHERE v.entry_id=a.id ORDER BY v.id DESC LIMIT 1) AS last_kind,
               (SELECT v.observed_at FROM archive_versions v WHERE v.entry_id=a.id ORDER BY v.id DESC LIMIT 1) AS last_observed_at,
               (SELECT v.id FROM archive_versions v WHERE v.entry_id=a.id ORDER BY v.id DESC LIMIT 1) AS latest_version_id,
               (SELECT v.data FROM archive_versions v WHERE v.entry_id=a.id ORDER BY v.id DESC LIMIT 1) AS latest_data
        FROM messages m
        JOIN connections c ON c.connection_id=m.connection_id
        LEFT JOIN archive_messages a ON a.owner_id=? AND a.account_id=c.account_id
             AND a.chat_id=m.chat_id AND a.message_id=m.message_id
        WHERE {" AND ".join(where)}
        ORDER BY sort_at DESC,c.account_id DESC,m.chat_id DESC,m.message_id DESC
        LIMIT ?
    """
    args.append(int(limit))
    return sql, args


def _archive_sql(owner, accounts, chat, after, limit, keys=None):
    where = ["a.owner_id=?", "a.account_id IN (" + _placeholders(accounts) + ")"]
    args = [owner, *accounts]
    if chat is not None:
        where.append("a.chat_id=?")
        args.append(int(chat))
    if keys:
        clauses = []
        for account, chat_id, message_id in keys:
            clauses.append("(a.account_id=? AND a.chat_id=? AND a.message_id=?)")
            args.extend((int(account), int(chat_id), int(message_id)))
        where.append("(" + " OR ".join(clauses) + ")")
    where.append(
        "EXISTS (SELECT 1 FROM archive_versions v WHERE v.entry_id=a.id)")
    where.append(
        "NOT EXISTS (SELECT 1 FROM messages m "
        "JOIN connections c ON c.connection_id=m.connection_id "
        "WHERE c.account_id=a.account_id AND m.chat_id=a.chat_id "
        "AND m.message_id=a.message_id)")
    if after:
        where.append(
            "(COALESCE(a.deleted_at,"
            "(SELECT MAX(v.observed_at) FROM archive_versions v WHERE v.entry_id=a.id),"
            "a.created_at),a.account_id,a.chat_id,a.message_id,'a')<(?,?,?,?,?)")
        args.extend(after)
    inner = f"""
        SELECT 'a' AS source,a.account_id,a.chat_id,a.message_id,
               NULL AS connection_id,
               COALESCE(a.deleted_at,
                        (SELECT MAX(v.observed_at) FROM archive_versions v WHERE v.entry_id=a.id),
                        a.created_at) AS sort_at,
               a.created_at AS saved_at,
               (SELECT v.data FROM archive_versions v WHERE v.entry_id=a.id ORDER BY v.id DESC LIMIT 1) AS data,
               a.id AS entry_id,a.deleted_at,
               COALESCE((SELECT COUNT(*) FROM archive_versions v WHERE v.entry_id=a.id),0) AS versions,
               COALESCE((SELECT COUNT(*) FROM archive_versions v WHERE v.entry_id=a.id AND v.kind='edit'),0) AS edits,
               (SELECT v.kind FROM archive_versions v WHERE v.entry_id=a.id ORDER BY v.id DESC LIMIT 1) AS last_kind,
               (SELECT v.observed_at FROM archive_versions v WHERE v.entry_id=a.id ORDER BY v.id DESC LIMIT 1) AS last_observed_at,
               (SELECT v.id FROM archive_versions v WHERE v.entry_id=a.id ORDER BY v.id DESC LIMIT 1) AS latest_version_id,
               (SELECT v.data FROM archive_versions v WHERE v.entry_id=a.id ORDER BY v.id DESC LIMIT 1) AS latest_data
        FROM archive_messages a
        WHERE {" AND ".join(where)}
        ORDER BY sort_at DESC,account_id DESC,chat_id DESC,message_id DESC
        LIMIT ?
    """
    args.append(int(limit))
    return inner, args


def _current_rows(db, owner, accounts, chat, after, limit, keys=None):
    sql, args = _current_sql(owner, accounts, chat, after, limit, keys)
    return db.execute(sql, args).fetchall()


def _archive_rows(db, owner, accounts, chat, after, limit, keys=None):
    sql, args = _archive_sql(owner, accounts, chat, after, limit, keys)
    return db.execute(sql, args).fetchall()


def _feed_rows(db, owner, accounts, chat, after, limit):
    """Return the next global rows from both sources with one ordered LIMIT."""
    current, current_args = _current_sql(
        owner, accounts, chat, after, limit)
    archived, archive_args = _archive_sql(
        owner, accounts, chat, after, limit)
    sql = ("SELECT * FROM (" + current + ") UNION ALL "
           "SELECT * FROM (" + archived + ") "
           "ORDER BY sort_at DESC,account_id DESC,chat_id DESC,message_id DESC,"
           "source DESC LIMIT ?")
    args = [*current_args, *archive_args, int(limit)]
    return db.execute(sql, args).fetchall()


def _row_by_key(db, owner, accounts, chat, key):
    account, chat_id, message_id, source = (int(key[1]), int(key[2]),
                                            int(key[3]), str(key[4]))
    reader = _current_rows if source == "m" else _archive_rows
    rows = reader(db, owner, accounts, chat, None, 1,
                  keys=[(account, chat_id, message_id)])
    return rows[0] if rows else None


def _row_to_item(row, cipher):
    source = str(row["source"])
    deleted = row["deleted_at"] is not None
    data = row["data"]
    body_source = "archive_version"
    if source == "m":
        body_source = "messages"
        if deleted and row["latest_data"] is not None:
            data = row["latest_data"]
            body_source = "archive_delete"
    elif deleted:
        body_source = "archive_delete"
    record, body_state = _open_record(cipher, data)
    versions = int(row["versions"] or 0)
    edits = int(row["edits"] or 0)
    state = ("deleted" if deleted else "edited" if edits else
             "archived" if source == "a" else "message")
    kind = "delete" if deleted else "edit" if edits else "message"
    sent_at = record.get("sent_at") if isinstance(record, dict) else None
    if not isinstance(sent_at, (int, float)):
        sent_at = None
    observed_at = int(row["sort_at"])
    last_event_at = row["last_observed_at"] or row["deleted_at"] or observed_at
    return {
        "id": row["entry_id"],
        "account_id": int(row["account_id"]),
        "chat_id": int(row["chat_id"]),
        "message_id": int(row["message_id"]),
        "state": state,
        "kind": kind,
        "record": record,
        "body_is_current": source == "m" and not deleted,
        "body_source": body_source if record is not None else None,
        "body_state": body_state,
        "versions": versions,
        "revisions": versions,
        "edits": edits,
        "deleted_at": row["deleted_at"],
        "sent_at": int(sent_at) if sent_at is not None else None,
        "observed_at": observed_at,
        "saved_at": row["saved_at"],
        "last_event_at": last_event_at,
        "last_event_kind": row["last_kind"] or kind,
        "history_available": bool(row["entry_id"] and versions),
        "history_entry": row["entry_id"] if versions else None,
        "body_version_id": row["latest_version_id"],
        "match": None,
        "_key": _feed_key(row),
    }


def _mode_ok(item, mode):
    if mode == "deleted":
        return item["deleted_at"] is not None
    if mode == "edited":
        return item["edits"] > 0
    return True


def _row_mode_ok(row, mode):
    """Cheap pre-decryption filter; ``_row_to_item`` keeps the same rules."""
    if mode == "deleted":
        return row["deleted_at"] is not None
    if mode == "edited":
        return int(row["edits"] or 0) > 0
    return True


def _body_match(item):
    return {
        "version_id": item["body_version_id"] or 0,
        "source": "body",
        "kind": item["kind"],
        "observed_at": item["observed_at"],
        "in_history": False,
        "text": _record_text(item["record"]),
    }


def _has_any_after(db, owner, accounts, chat, after):
    return bool(_feed_rows(db, owner, accounts, chat, after, 1))


def _feed_after(decoded):
    if decoded is None:
        return (_MAX_SQL, _MAX_SQL, _MAX_SQL, _MAX_SQL, "z")
    return (int(decoded[0]), int(decoded[1]), int(decoded[2]),
            int(decoded[3]), str(decoded[4]))


def _logical_page(db, cipher, owner, accounts, chat, cursor, mode, limit):
    decoded = _decode_cursor(cursor, _CURSOR_FEED)
    after = _feed_after(decoded)
    batch = min(MAX_BATCH, max(40, limit * 3))
    items = []
    budget = MAX_SCAN
    budget_hit = False
    while len(items) < limit:
        if budget <= 0:
            budget_hit = True
            break
        fetch = min(batch, budget)
        rows = _feed_rows(db, owner, accounts, chat, after, fetch)
        if not rows:
            break
        stopped = False
        for row in rows:
            if budget <= 0:
                budget_hit = True
                stopped = True
                break
            budget -= 1
            after = _feed_key(row)
            if not _row_mode_ok(row, mode):
                continue
            items.append(_row_to_item(row, cipher))
            if len(items) >= limit:
                stopped = True
                break
        if stopped:
            break
        if len(rows) < fetch:
            break
    if budget_hit or len(items) >= limit:
        has_more = _has_any_after(db, owner, accounts, chat, after)
        cursor_out = _encode_cursor(list(after)) if has_more else None
    else:
        has_more = False
        cursor_out = None
    items = items[:limit]
    for item in items:
        item.pop("_key", None)
    return {"items": items, "cursor": cursor_out, "has_more": has_more,
            "searches_revisions": False}


MAX_HISTORY_SCAN = 100


def _scan_history(db, cipher, entry_id, before, query, budget):
    """Read one bounded chunk of one message's history, newest first.

    Returns ``(match, next_before, complete, spent, more)``.  ``next_before``
    is exclusive, so a continuation can resume inside this message instead of
    dropping the unscanned versions.
    """
    take = min(MAX_HISTORY_SCAN, max(0, int(budget)))
    if take <= 0:
        return None, before, False, 0, True
    versions = db.execute(
        "SELECT id,kind,observed_at,data FROM archive_versions "
        "WHERE entry_id=? AND id<? ORDER BY id DESC LIMIT ?",
        (entry_id, before, take + 1)).fetchall()
    visible = versions[:take]
    more = len(versions) > take
    spent = 0
    for version in visible:
        spent += 1
        record, _ = _open_record(cipher, version["data"])
        if _matches(record, query):
            return ({
                "version_id": int(version["id"]),
                "source": "history",
                "kind": version["kind"],
                "observed_at": int(version["observed_at"]),
                "in_history": True,
                "text": _record_text(record),
            }, int(version["id"]), True, spent, more)
    next_before = int(visible[-1]["id"]) if visible else int(before)
    return None, next_before, not more, spent, more


def _search_page(db, cipher, owner, accounts, chat, cursor, query, mode, limit):
    """Search logical messages, then their stored history, with a fixed budget."""
    decoded = _decode_cursor(cursor, (_CURSOR_FEED, _CURSOR_SEARCH))
    after = _feed_after(decoded)
    pending = None
    if decoded is not None and len(decoded) == _CURSOR_SEARCH:
        entry_id, before = int(decoded[5]), int(decoded[6])
        if entry_id > 0:
            pending = (entry_id, before)
    batch = min(MAX_BATCH, max(40, limit * 3))
    items = []
    budget = MAX_SCAN
    budget_hit = False

    if pending is not None:
        entry_id, before = pending
        row = _row_by_key(db, owner, accounts, chat, after)
        if (row is None or int(row["entry_id"] or 0) != entry_id
                or not _row_mode_ok(row, mode)):
            pending = None
        else:
            # The body was already checked before the pending position was
            # written.  Scan only history, keeping one unit for the body of a
            # matching item.
            match, next_before, complete, spent, more = _scan_history(
                db, cipher, entry_id, before, query, max(0, budget - 1))
            budget -= spent
            if match is not None:
                budget -= 1
                item = _row_to_item(row, cipher)
                item["match"] = match
                items.append(item)
                pending = None
            elif complete:
                pending = None
            else:
                pending = (entry_id, next_before)

    while pending is None and len(items) < limit:
        if budget <= 0:
            budget_hit = True
            break
        fetch = min(batch, budget)
        rows = _feed_rows(db, owner, accounts, chat, after, fetch)
        if not rows:
            break
        stopped = False
        for row in rows:
            if budget <= 0:
                budget_hit = True
                stopped = True
                break
            budget -= 1
            after = _feed_key(row)
            if not _row_mode_ok(row, mode):
                continue
            item = _row_to_item(row, cipher)
            if _matches(item["record"], query):
                item["match"] = _body_match(item)
                items.append(item)
                if len(items) >= limit:
                    stopped = True
                    break
                continue
            if item["history_entry"]:
                entry_id = int(item["history_entry"])
                match, next_before, complete, spent, more = _scan_history(
                    db, cipher, entry_id, _MAX_SQL, query, budget)
                budget -= spent
                if match is not None:
                    item["match"] = match
                    items.append(item)
                    if len(items) >= limit:
                        stopped = True
                        break
                    continue
                if not complete:
                    pending = (entry_id, next_before)
                    stopped = True
                    break
        if stopped:
            break
        if len(rows) < fetch:
            break

    truncated = pending is not None or budget_hit
    if pending is not None:
        has_more = True
        cursor_out = _encode_cursor(
            [*after, pending[0], pending[1]])
    elif budget_hit or len(items) >= limit:
        has_more = _has_any_after(db, owner, accounts, chat, after)
        cursor_out = _encode_cursor(list(after)) if has_more else None
    else:
        has_more = False
        cursor_out = None
    items = items[:limit]
    for item in items:
        item.pop("_key", None)
    return {"items": items, "cursor": cursor_out, "has_more": has_more,
            "searches_revisions": True, "search_truncated": truncated}


def feed_page(db, routes, cipher, owner, account=None, chat=None, cursor=None,
              query="", mode="all", limit=40):
    """Return one logical item per saved message, newest observation first.

    ``state`` is one of ``message``, ``edited``, ``deleted`` or ``archived``.
    ``record`` is the current body when one exists, otherwise the latest real
    archived body.  ``body_is_current`` and ``body_source`` make that explicit.
    Search walks current bodies and archived versions with a bounded batch and
    returns the matching version in ``match``.
    """
    if cipher is None:
        raise LookupError("Archive encryption unavailable")
    accounts = _accounts(routes, owner, account)
    if mode not in ("all", "deleted", "edited"):
        raise ValueError("Invalid archive filter")
    if not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        raise ValueError("Invalid archive limit")
    query = (query or "").strip()
    if len(query) > MAX_QUERY:
        raise ValueError("Invalid archive query")
    if chat is not None:
        chat = int(chat)
    if query:
        return _search_page(db, cipher, owner, accounts, chat, cursor, query, mode, limit)
    return _logical_page(db, cipher, owner, accounts, chat, cursor, mode, limit)


def feed_chats(db, routes, owner, account=None, cursor=None, limit=200, query="", mode="all"):
    """List chats that contain current messages and/or archived revisions, newest first."""
    accounts = _accounts(routes, owner, account)
    if not isinstance(limit, int) or not 1 <= limit <= MAX_BATCH:
        raise ValueError("Invalid archive limit")
    if mode not in ("all", "deleted", "edited"):
        raise ValueError("Invalid archive filter")
    query = (query or "").strip()
    if len(query) > MAX_QUERY:
        raise ValueError("Invalid archive query")
    before = (_MAX_SQL, _MAX_SQL, _MAX_SQL)
    if cursor:
        decoded = _decode_cursor(cursor, 3)
        if decoded is None:
            raise ValueError("Invalid archive cursor")
        before = (int(decoded[0]), int(decoded[1]), int(decoded[2]))
    current = f"""
        SELECT c.account_id AS account_id,m.chat_id AS chat_id,m.message_id AS message_id,
               CASE WHEN a.deleted_at IS NOT NULL THEN a.deleted_at ELSE m.created_at END AS last_at,
               CASE WHEN a.deleted_at IS NOT NULL THEN 1 ELSE 0 END AS deleted,
               CASE WHEN EXISTS (SELECT 1 FROM archive_versions v
                                 WHERE v.entry_id=a.id AND v.kind='edit') THEN 1 ELSE 0 END AS edited,
               COALESCE((SELECT COUNT(*) FROM archive_versions v
                         WHERE v.entry_id=a.id),0) AS revisions
        FROM messages m
        JOIN connections c ON c.connection_id=m.connection_id
        LEFT JOIN archive_messages a ON a.owner_id=? AND a.account_id=c.account_id
             AND a.chat_id=m.chat_id AND a.message_id=m.message_id
        WHERE c.account_id IN ({_placeholders(accounts)})
          AND NOT EXISTS (SELECT 1 FROM messages m2
              JOIN connections c2 ON c2.connection_id=m2.connection_id
              WHERE c2.account_id=c.account_id AND m2.chat_id=m.chat_id
                AND m2.message_id=m.message_id
                AND (m2.created_at,m2.rowid)>(m.created_at,m.rowid))
    """
    archived = f"""
        SELECT a.account_id AS account_id,a.chat_id AS chat_id,a.message_id AS message_id,
               COALESCE(a.deleted_at,
                        (SELECT MAX(v.observed_at) FROM archive_versions v WHERE v.entry_id=a.id),
                        a.created_at) AS last_at,
               CASE WHEN a.deleted_at IS NOT NULL THEN 1 ELSE 0 END AS deleted,
               CASE WHEN EXISTS (SELECT 1 FROM archive_versions v
                                 WHERE v.entry_id=a.id AND v.kind='edit') THEN 1 ELSE 0 END AS edited,
               (SELECT COUNT(*) FROM archive_versions v WHERE v.entry_id=a.id) AS revisions
        FROM archive_messages a
        WHERE a.owner_id=? AND a.account_id IN ({_placeholders(accounts)})
          AND EXISTS (SELECT 1 FROM archive_versions v WHERE v.entry_id=a.id)
          AND NOT EXISTS (SELECT 1 FROM messages m
              JOIN connections c ON c.connection_id=m.connection_id
              WHERE c.account_id=a.account_id AND m.chat_id=a.chat_id
                AND m.message_id=a.message_id)
    """
    mode_clause = ""
    if mode == "deleted":
        mode_clause = " AND deleted>0"
    elif mode == "edited":
        mode_clause = " AND edited>0"
    sql = f"""
        SELECT * FROM (
          SELECT account_id,chat_id,COUNT(*) AS messages,
                 SUM(deleted) AS deleted,SUM(edited) AS edited,
                 SUM(revisions) AS revisions,COALESCE(MAX(last_at),0) AS last_at
          FROM ({current} UNION ALL {archived})
          GROUP BY account_id,chat_id
        ) WHERE (last_at,account_id,chat_id)<(?,?,?){mode_clause}
        ORDER BY last_at DESC,account_id DESC,chat_id DESC
    """
    if not query:
        sql += " LIMIT ?"
        args = [owner, *accounts, owner, *accounts, *before, limit + 1]
    else:
        args = [owner, *accounts, owner, *accounts, *before]
    rows = db.execute(sql, args).fetchall()
    needle = query.casefold()
    result = []
    more = False
    for row in rows:
        name = db.execute(
            "SELECT display_name,username FROM business_chat_stats "
            "WHERE owner_id=? AND account_id=? AND chat_id=?",
            (owner, row["account_id"], row["chat_id"])).fetchone()
        display = (name["display_name"] if name else None) or str(row["chat_id"])
        username = name["username"] if name else None
        if needle:
            haystack = f"{display} {username or ''} {row['chat_id']}".casefold()
            if needle not in haystack:
                continue
        if len(result) >= limit:
            more = True
            break
        result.append(dict(
            account_id=row["account_id"], chat_id=row["chat_id"],
            name=display, username=username,
            messages=row["messages"], revisions=row["revisions"],
            deleted=row["deleted"], edited=row["edited"], last_at=row["last_at"],
        ))
    last = result[-1] if result else None
    return dict(chats=result, has_more=more,
                cursor=_encode_cursor([last["last_at"], last["account_id"], last["chat_id"]])
                if more and last else None)
