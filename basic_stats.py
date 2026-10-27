"""The Free response contains only three aggregate counters, never chat detail."""
import time
from business_tools.web_metrics import web_chats


def basic_statistics(repository, owner, account=None, now=None):
    now = int(time.time()) if now is None else int(now)
    rows = web_chats(repository, owner, account, '7', now)
    return dict(messages=sum(r['total_messages'] for r in rows),
                edits=sum(r['metrics']['o_edits']+r['metrics']['p_edits'] for r in rows),
                deleted=sum(r['metrics']['o_deleted']+r['metrics']['p_deleted'] for r in rows),
                period='7', generated_at=now)
