"""Positions across equal calendar periods, before filtering and pagination."""
from .analytics import period_bounds, observation_windows, day_is_known, day_of
from .combined_chats import combine_chat_rows
from .web_metrics import web_chats

METRICS = ('total_messages', 'peer_messages', 'voice', 'voice_seconds', 'deleted', 'own_deleted')


def positions(rows, metric):
    ordered = sorted((row for row in rows if row.get(metric, 0) > 0),
                     key=lambda row: row[metric], reverse=True)
    result, previous, rank = {}, None, 0
    for index, row in enumerate(ordered, 1):
        if row[metric] != previous:
            rank = index
        previous = row[metric]
        result[row['chat_id']] = rank
    return result


def enrich_rankings(repository, owner, account, period, now, chats, base_rows=None):
    start, end = period_bounds(period, now)
    available = False
    previous_rows = []
    reason = 'all_time' if start is None else 'no_previous_data'
    complete = False
    if start is not None:
        progress = dict(repository.db.execute('SELECT name,value FROM business_stats_progress'))
        windows = observation_windows(repository.db, repository.check_account(owner, account), progress, now)
        complete = bool(progress.get('backfill_complete')) and all(
            day_is_known(windows, stamp, now) for stamp in range(start-(end-start), end, 86400))
        # Receiver uptime is coverage metadata, not a prerequisite for using
        # dated counters already saved before a restart or imported from history.
        previous_rows = web_chats(repository, owner, account, period, start if period=='month' else start-1, base_rows=base_rows)
        if account is None:
            previous_rows = combine_chat_rows(previous_rows)
        for row in previous_rows:
            m = row['metrics']
            row.update(voice=m['p_media_voice'], voice_seconds=m['p_voice_seconds'],
                       voice_missing=m['p_voice_missing'], deleted=m['p_deleted'], own_deleted=m['o_deleted'])
        available = complete or bool(positions(previous_rows, 'total_messages'))
    incomplete_voice = any(row.get('voice_missing') for row in chats + previous_rows)
    comparable_metrics = []
    for metric in METRICS:
        current = positions(chats, metric)
        previous = positions(previous_rows, metric)
        comparable = available and (complete or bool(previous)) and not (metric == 'voice_seconds' and incomplete_voice)
        if comparable:
            comparable_metrics.append(metric)
        for chat in chats:
            rank, old = current.get(chat['chat_id']), previous.get(chat['chat_id'])
            chat.setdefault('rankings', {})[metric] = {
                'position': rank, 'previous': old if comparable else None,
                'change': old-rank if comparable and old and rank else None,
                'state': ('unranked' if rank is None else 'unavailable' if not comparable else
                          'new' if old is None else 'up' if old > rank else 'down' if old < rank else 'same')}
    return {'available': available, 'reason': None if available else reason,
            'basis': 'saved_history', 'partial': available and not complete,
            'comparable_metrics': comparable_metrics,
            'current_start': day_of(start) if start is not None else None,
            'previous_start': day_of(start-(end-start)) if start is not None else None,
            'previous_end': day_of(start-1) if start is not None else None,
            'incomplete_voice': incomplete_voice}
