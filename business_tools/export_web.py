"""Authenticated upload, async preview and cooperative statistics import jobs."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
import secrets
import time

from aiohttp import web
from . import cache_revision
from .chat_export import ExportError, inspect_export, records, MAX_BYTES
from .export_import import EncryptedUpload, IMPORT_BATCH_SIZE, ImportWorker, import_batch
from .web_keys import ACTOR_KEY, OWNER_KEY

SWEEPER_KEY = web.AppKey('import_sweeper', asyncio.Task)
MAX_READING_JOBS = 4  # hard cap including cancelled parsers that are still draining
INSPECT_WORKERS = 2


def register_import(app, repository, routes, product, invalidate, schedule_seed=None):
    jobs = {}
    tasks = set()
    import_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='import-db')
    inspect_pool = ThreadPoolExecutor(max_workers=INSPECT_WORKERS, thread_name_prefix='import-inspect')
    database = next((r[2] for r in repository.db.execute('PRAGMA database_list') if r[1] == 'main'), '')

    def state(account):
        row = repository.db.execute('SELECT collecting,erased_through FROM account_state WHERE account_id=?',
                                    (account,)).fetchone()
        if not row or not row['collecting']:
            raise ExportError('Сохранение остановлено. Возобновите его в «Мои данные» перед импортом.')
        return row['erased_through']

    def available():
        if product is None:
            raise web.HTTPServiceUnavailable(text='Импорт пока недоступен.')

    def allowed(job):
        memberships = getattr(product, 'memberships', None)
        return ((memberships is None or memberships.pro(job['owner']))
                and routes.get(job['actor'])==job['owner'] and job['account'] in repository.check_account(job['owner'])
                and state(job['account'])==job['barrier'])

    def close_upload(job):
        upload = job.pop('upload', None)
        if upload:
            upload.close()

    def clean():
        now = time.monotonic()
        for key, job in list(jobs.items()):
            try:
                valid = allowed(job)
            except ExportError:
                valid = False
            if (now>job['expires'] and job['state']!='importing') or not valid:
                job['cancel'] = True
                if job['state'] not in ('reading','importing'):
                    close_upload(job)
                    jobs.pop(key,None)
        finished = sorted((j for j in jobs.values() if j['state'] in ('done','stopped','error')),
                          key=lambda j:j['created'])
        for job in finished[:max(0,len(jobs)-64)]:
            jobs.pop(job['id'],None)

    def public(job):
        return {key:job[key] for key in ('id','state','account','preview','processed','added','skipped','error') if key in job}

    def find(request):
        available()
        clean()
        job = jobs.get(request.match_info['job'])
        if not job or job['owner'] != request[OWNER_KEY] or (
            job['cancel'] and job['state'] in ('reading', 'preview', 'importing')
        ):
            raise web.HTTPNotFound(text='Импорт не найден или истёк. Выберите файл заново.')
        return job

    async def inspect_job(job):
        try:
            reader = job['upload'].reader(cancel_check=lambda: job['cancel'])
            loop = asyncio.get_running_loop()
            worker = asyncio.ensure_future(loop.run_in_executor(inspect_pool, inspect_export, reader, job['account']))
            try:
                result = await asyncio.shield(worker)
            except asyncio.CancelledError:
                job['cancel'] = True
                # Do not close a file that a parser thread is still reading.
                await asyncio.gather(worker, return_exceptions=True)
                raise
            if job['cancel'] or not allowed(job):
                raise ExportError('Доступ или состояние аккаунта изменились. Выберите файл заново.')
            job.update(state='preview', preview=result, expires=time.monotonic() + 600)
        except asyncio.CancelledError:
            close_upload(job)
            jobs.pop(job['id'], None)
            raise
        except ExportError as exc:
            close_upload(job)
            if job['cancel']:
                jobs.pop(job['id'], None)
            else:
                job.update(state='error', error=str(exc), expires=time.monotonic() + 600)
        except LookupError:
            close_upload(job)
            if job['cancel']:
                jobs.pop(job['id'], None)
            else:
                job.update(state='error', error='Доступ к аккаунту изменился. Выберите файл заново.',
                           expires=time.monotonic() + 600)
        except Exception:
            close_upload(job)
            if job['cancel']:
                jobs.pop(job['id'], None)
            else:
                job.update(state='error', error='Не удалось проверить экспорт.', expires=time.monotonic() + 600)

    async def preview(request):
        available()
        clean()
        try:
            account = int(request.query.get('account','0'))
            repository.check_account(request[OWNER_KEY],account)
            barrier = state(account)
            if any(j['owner']==request[OWNER_KEY]
                   and not (j['cancel'] and j['state']=='reading')
                   and j['state'] in ('reading','preview','importing') for j in jobs.values()):
                raise ExportError('Предыдущий импорт ещё открыт. Завершите его или отмените.')
            if sum('upload' in j and not (j['cancel'] and j['state']=='reading') for j in jobs.values()) >= 2:
                raise web.HTTPTooManyRequests(text='Импорт занят. Попробуйте через несколько минут.')
            if sum(j['state']=='reading' for j in jobs.values()) >= MAX_READING_JOBS:
                raise web.HTTPTooManyRequests(text='Импорт занят. Попробуйте через несколько минут.')
            if request.content_length and request.content_length > MAX_BYTES:
                raise ExportError('Максимальный размер экспорта — 95 МБ.')
            key = secrets.token_urlsafe(24)
            job = dict(id=key,state='reading',actor=request[ACTOR_KEY],owner=request[OWNER_KEY],account=account,
                       barrier=barrier,created=time.monotonic(),expires=time.monotonic()+600,upload=EncryptedUpload(),cancel=False,
                       processed=0,added=0,skipped=0)
            jobs[key] = job
            try:
                try:
                    async with asyncio.timeout(180):
                        async for chunk in request.content.iter_chunked(262144):
                            if job['cancel']:
                                raise ExportError('Время загрузки истекло. Выберите файл заново.')
                            job['upload'].write(chunk)
                except TimeoutError:
                    raise ExportError('Загрузка заняла слишком долго. Выберите файл заново.') from None
                if job['cancel'] or not allowed(job):
                    raise ExportError('Доступ или состояние аккаунта изменились. Выберите файл заново.')
                job['expires'] = time.monotonic() + 600
                task = asyncio.create_task(inspect_job(job))
                job['inspect_task'] = task
                tasks.add(task)
                task.add_done_callback(tasks.discard)
                return web.json_response(public(job), status=202)
            except BaseException:
                close_upload(job)
                jobs.pop(key,None)
                raise
        except ExportError as exc:
            raise web.HTTPBadRequest(text=str(exc)) from None

    async def run(job):
        worker = None
        loop = asyncio.get_running_loop()
        try:
            # Setup errors must close the upload and leave the job in a terminal state,
            # never stuck in 'importing' (which blocks every other import).
            iterator = records(job['upload'].reader(cancel_check=lambda: job['cancel']), job['preview'])
            worker = ImportWorker(database, routes, getattr(repository, 'message_cipher', None)) if database else None
            while True:
                slice_task = asyncio.create_task(asyncio.to_thread(lambda: list(islice(iterator, IMPORT_BATCH_SIZE))))
                try:
                    batch = await asyncio.shield(slice_task)
                except asyncio.CancelledError:
                    await asyncio.gather(slice_task, return_exceptions=True)
                    raise
                if not allowed(job) or job['cancel']:
                    raise ExportError('Импорт остановлен. Уже добавленные сообщения повторно не посчитаются при новой загрузке.')
                if not batch:
                    break
                if worker is not None:
                    batch_fut = loop.run_in_executor(
                        import_pool, worker.run_batch, job['owner'], job['account'], batch,
                        import_batch, job['barrier'], dict(routes),
                    )
                    try:
                        added, skipped = await asyncio.shield(batch_fut)
                    except asyncio.CancelledError:
                        await asyncio.gather(batch_fut, return_exceptions=True)
                        raise
                else:
                    # In-memory test databases cannot share a connection across threads.
                    added, skipped = import_batch(repository, job['owner'], job['account'], batch)
                job['added'] += added
                job['skipped'] += skipped
                job['processed'] += len(batch)
                await asyncio.sleep(0.01)
            if not allowed(job) or job['cancel']:
                raise ExportError('Импорт остановлен. Уже добавленные сообщения повторно не посчитаются при новой загрузке.')
            job['state'] = 'done'
            # Remember that this chat was imported even when every message was
            # already counted live.  Then seed the other participant if they
            # are registered; otherwise the lazy view path seeds them.
            try:
                from .seed_history import prepare_peer_seeds
                repository.db.execute('INSERT OR REPLACE INTO business_import_sources VALUES(?,?,?)',
                                      (job['account'], job['preview']['chat_id'], int(time.time())))
                bump = getattr(cache_revision, 'bump', None)
                if bump is not None:
                    bump(repository.db, job['owner'])
                repository.db.commit()
                peer_owner=repository.routes.get(job['preview']['chat_id'])
                if peer_owner is not None and (peer_owner == job['owner'] or repository.db.execute(
                        'SELECT 1 FROM peer_seed_consents WHERE owner_id=?', (peer_owner,)).fetchone()):
                    if schedule_seed is None:
                        await prepare_peer_seeds(repository,peer_owner)
                    else:
                        schedule_seed(peer_owner)
            except Exception:
                pass
        except asyncio.CancelledError:
            job.update(state='stopped',error='Импорт прерван перезапуском. Повторная загрузка пропустит уже учтённые сообщения.')
            raise
        except (ExportError,LookupError) as exc:
            job.update(state='stopped',error=str(exc) if isinstance(exc,ExportError) else 'Доступ к аккаунту изменился. Импорт остановлен.')
        except Exception:
            job.update(state='error',error='Не удалось завершить импорт. Повторная загрузка пропустит уже учтённые сообщения.')
        finally:
            if worker is not None:
                try:
                    await loop.run_in_executor(import_pool, worker.close)
                except Exception:
                    pass
            if job.get('added') and job['state'] != 'done':
                try:
                    bump = getattr(cache_revision, 'bump', None)
                    if bump is not None:
                        bump(repository.db, job['owner'])
                except Exception:
                    pass
            close_upload(job)
            job['expires'] = time.monotonic()+600
            invalidate()

    async def start(request):
        job = find(request)
        if job['state'] == 'preview':
            try:
                if not allowed(job) or job['cancel']:
                    raise ExportError('Состояние аккаунта изменилось. Выберите файл заново.')
                if any(j['state']=='importing' for j in jobs.values()):
                    raise web.HTTPTooManyRequests(text='Другой импорт ещё обрабатывается. Повторите позже.')
            except ExportError as exc:
                raise web.HTTPBadRequest(text=str(exc)) from None
            job['state'] = 'importing'
            task = asyncio.create_task(run(job))
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        return web.json_response(public(job))

    async def current(request):
        available()
        clean()
        found = [j for j in jobs.values() if j['owner']==request[OWNER_KEY] and not (j['cancel'] and j['state']=='reading')]
        return web.json_response(public(max(found,key=lambda j:j['created'])) if found else {})

    async def cancel(request):
        job = find(request)
        job['cancel'] = True
        if job['state'] == 'reading':
            inspect_task = job.get('inspect_task')
            if inspect_task is not None and not inspect_task.done():
                await asyncio.wait({inspect_task}, timeout=0.5)
        if job['state'] not in ('reading','importing'):
            close_upload(job)
            jobs.pop(job['id'],None)
        return web.json_response({'cancelled':True})

    async def sweep():
        while True:
            await asyncio.sleep(10)
            clean()

    async def startup(app):
        app[SWEEPER_KEY] = asyncio.create_task(sweep())

    async def cleanup(app):
        app[SWEEPER_KEY].cancel()
        for job in jobs.values():
            job['cancel'] = True
        # Let an in-flight parser thread finish before closing its source.
        await asyncio.gather(*tasks,return_exceptions=True)
        await asyncio.gather(app[SWEEPER_KEY],return_exceptions=True)
        for job in jobs.values():
            close_upload(job)
        jobs.clear()
        await asyncio.to_thread(import_pool.shutdown, wait=True, cancel_futures=True)
        await asyncio.to_thread(inspect_pool.shutdown, wait=True, cancel_futures=True)

    app.on_startup.append(startup)
    app.on_cleanup.append(cleanup)
    app.router.add_post('/api/import/preview',preview)
    app.router.add_get('/api/import',current)
    app.router.add_post('/api/import/{job}/start',start)
    app.router.add_delete('/api/import/{job}',cancel)
