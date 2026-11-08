"""Small committed retention batches on the event-loop connection."""
import asyncio
import re


async def delete_batches(db, table, where, args=(), batch_size=250):
    if not re.fullmatch(r'[a-z_]+',table):raise ValueError('Invalid table')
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
