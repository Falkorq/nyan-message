"""Small committed retention batches on the event-loop connection."""
import asyncio
import re


def _validate(table, batch_size):
    if not re.fullmatch(r'[a-z_]+', table):
        raise ValueError('Invalid table')
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
        raise ValueError('batch_size must be a positive integer')


async def delete_batches(db, table, where, args=(), batch_size=250):
    _validate(table, batch_size)
    total=0
    while True:
        with db:
            changed=db.execute(f'DELETE FROM {table} WHERE rowid IN ('
                               f'SELECT rowid FROM {table} WHERE {where} LIMIT ?)',
                               (*args,batch_size)).rowcount
        total+=changed
        # The commit finishes before returning control to ingress/erasure.
        if changed:await asyncio.sleep(0)
        if changed<batch_size:return total


def delete_batches_sync(db, table, where, args=(), batch_size=500):
    _validate(table, batch_size)
    total=0
    while True:
        with db:
            changed=db.execute(f'DELETE FROM {table} WHERE rowid IN ('
                               f'SELECT rowid FROM {table} WHERE {where} LIMIT ?)',
                               (*args,batch_size)).rowcount
        total+=changed
        if changed<batch_size:return total
