"""Synthetic file SQLite measurements. Never opens runtime config or storage."""
import sys
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
import argparse
import asyncio
import json
import os
import platform
import sqlite3
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from release_support import Harness
from business_tools.export_import import import_batch
from business_tools.repository import BusinessToolsRepository
from business_tools.seed_history import seed_for_import


async def measure(operation):
    gaps = []
    running = True
    async def tick():
        last = time.perf_counter()
        while running:
            await asyncio.sleep(.002)
            now = time.perf_counter()
            gaps.append(max(0, now-last-.002))
            last = now
    task = asyncio.create_task(tick())
    await asyncio.sleep(.01)
    start = time.perf_counter()
    error = None
    try:
        value = operation()
        if hasattr(value, '__await__'):
            await value
    except sqlite3.OperationalError as exc:
        error = str(exc)
    elapsed = time.perf_counter()-start
    await asyncio.sleep(.01)
    running = False
    await task
    return {'seconds': round(elapsed, 4), 'max_loop_lag_ms': round(max(gaps)*1000, 2), 'error': error}


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--label', required=True)
    args = parser.parse_args()
    result = {'python': sys.version, 'sqlite': sqlite3.sqlite_version,
              'platform': platform.platform(), 'cpu': platform.processor(), 'cpus': os.cpu_count(),
              'rows_per_retention_table': 30000, 'backfill_rows': 2000, 'seed_rows': 2000}
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder)/'bench.sqlite3')
        h = Harness(path)
        h.db.execute('PRAGMA journal_mode=WAL')
        h.db.execute('PRAGMA secure_delete=ON')
        h.db.execute('PRAGMA synchronous=FULL')
        result['pragmas'] = {k: h.db.execute('PRAGMA '+k).fetchone()[0]
                             for k in ('journal_mode','secure_delete','synchronous')}
        for table, values in [
            ('business_stats_seen', "(connection_id,chat_id,message_id,observed_at) VALUES('old',1,?,1)"),
            ('archive_versions', "(entry_id,event_key,kind,observed_at) VALUES(1,?,'edit',1)"),
            ('business_self_deletions', "(connection_id,chat_id,message_id,created_at) VALUES('old',1,?,1)")]:
            h.db.executemany('INSERT INTO '+table+values, ((i,) for i in range(30000)))
        h.db.commit()
        result['plans'] = {table: [r[3] for r in h.db.execute(
            f'EXPLAIN QUERY PLAN SELECT rowid FROM {table} WHERE {column}<? LIMIT 250', (2,))]
            for table,column in [('business_stats_seen','observed_at'),('archive_versions','observed_at'),
                                 ('business_self_deletions','created_at')]}
        async def cleanup():
            try:
                from storage_maintenance import delete_batches
            except ImportError:
                with h.db:
                    h.db.execute('DELETE FROM business_stats_seen WHERE observed_at<2')
                    h.db.execute('DELETE FROM archive_versions WHERE observed_at<2')
                    h.db.execute('DELETE FROM business_self_deletions WHERE created_at<2')
            else:
                for table,column in [('business_stats_seen','observed_at'),('archive_versions','observed_at'),
                                     ('business_self_deletions','created_at')]:
                    await delete_batches(h.db,table,column+'<?',(2,))
        result['retention'] = await measure(cleanup)
        now = int(time.time())
        record = dict(chat_id=200, sender_id=200, sent_at=now, text='synthetic benchmark',type='text')
        blob = h.cipher.seal_record_blob(record)
        h.db.executemany('INSERT INTO messages(connection_id,chat_id,message_id,data,created_at) VALUES(?,?,?,?,?)',
                         (('c',200,i,blob,now) for i in range(2000)))
        h.db.commit()
        # Measure the actual recovery coroutine, including its pacing.
        from business_tools.module import BusinessToolsModule
        module = object.__new__(BusinessToolsModule); module.repo = h.repo
        result['backfill'] = await measure(module.recover_history)
        import_batch(h.repo,1,100,[(i, dict(record,chat_id=300,sender_id=100,sent_at=now-86400+i)) for i in range(2000)])
        h.db.commit()
        try:
            from business_tools.seed_history import prepare_peer_seeds
        except ImportError:
            prepare_peer_seeds=None
        if prepare_peer_seeds is not None:
            import business_tools.seed_history as seed_module
            original_seed=seed_module.seed_chat
            batches=[]
            def timed_seed(*values,**options):
                start=time.perf_counter()
                try:return original_seed(*values,**options)
                finally:batches.append(time.perf_counter()-start)
            seed_module.seed_chat=timed_seed
            writer=[]
            async def ingress():
                await asyncio.sleep(.01)
                writer.append(await measure(lambda:h.repo.record_message('c',100,1,99999,dict(record,sent_at=now+99999))))
            reader=[]
            async def read_during():
                await asyncio.sleep(.005)
                reader.append(await measure(lambda:h.db.execute('SELECT COUNT(*) FROM messages').fetchone()))
            async def concurrent_seed():
                await asyncio.gather(prepare_peer_seeds(h.repo,3),ingress(),read_during())
            result['seed'] = await measure(concurrent_seed)
            seed_module.seed_chat=original_seed
            result['seed_batches']={'count':len(batches),'max_ms':round(max(batches)*1000,2)}
            result['writer_during_seed']=writer[0];result['reader_during_seed']=reader[0]
            result['seed_added']=h.db.execute('SELECT messages FROM business_history_seeds').fetchone()[0]
            h.close()
            output=Path('outputs/fix-goal-20261108')/('benchmark-'+args.label+'.json')
            output.write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result));return
        ready = __import__('threading').Event()
        def seed():
            db = sqlite3.connect(path,timeout=5); db.row_factory=sqlite3.Row
            db.execute('PRAGMA secure_delete=ON'); db.execute('PRAGMA synchronous=FULL')
            def trace(sql):
                if sql.startswith('BEGIN IMMEDIATE'): ready.set()
            db.set_trace_callback(trace)
            try: return seed_for_import(BusinessToolsRepository(db,h.routes,h.cipher),100,300)
            finally: db.close();ready.set()
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(seed)
            await asyncio.to_thread(ready.wait, 10)
            result['reader_during_seed'] = await measure(lambda:h.db.execute('SELECT COUNT(*) FROM messages').fetchone())
            def write():
                h.repo.record_message('c',100,1,99999,dict(record,sent_at=now+99999))
            result['writer_during_seed'] = await measure(write)
            h.db.rollback()
            result['seed_added'] = future.result()
        h.close()
    output = Path('outputs/fix-goal-20261108')/('benchmark-'+args.label+'.json')
    output.parent.mkdir(exist_ok=True,parents=True)
    output.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))


if __name__ == '__main__': asyncio.run(main())
