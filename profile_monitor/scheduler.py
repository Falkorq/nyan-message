import asyncio
import logging
import random
import time

from telethon.errors import FloodWaitError


log = logging.getLogger(__name__)


class ProfileScheduler:
    def __init__(self, repository, service, owner_routes=None, access_check=None, max_per_cycle=25):
        self.repo = repository
        self.service = service
        self.owner_routes = owner_routes
        self.access_check = access_check
        self.max_per_cycle = max(1, int(max_per_cycle))
        self._stopping = False

    def _cooldown_remaining(self):
        telegram = getattr(self.service, "telegram", None)
        until = getattr(telegram, "cooldown_until", 0) or 0
        return max(0.0, float(until) - time.time())

    async def run(self):
        # Existing snapshots are baselines. A restart never creates synthetic changes.
        while not self._stopping:
            wait = self._cooldown_remaining()
            if wait > 0:
                await asyncio.sleep(min(wait, 60.0))
                continue
            try:
                await self.run_cycle()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.error("Цикл мониторинга приостановлен (%s). Повтор через 30 секунд",
                          getattr(exc, 'sqlite_errorname', type(exc).__name__))
            await asyncio.sleep(30)

    async def run_cycle(self, pause_between=True):
        if self._cooldown_remaining() > 0:
            return
        rows = self.repo.due(int(time.time()))
        # Round-robin across owners so one owner with many watchers does not starve others.
        by_owner = {}
        for row in rows:
            by_owner.setdefault(row["owner_id"], []).append(row)
        ordered = []
        while by_owner and len(ordered) < self.max_per_cycle:
            for owner_id in list(by_owner):
                bucket = by_owner[owner_id]
                if bucket:
                    ordered.append(bucket.pop(0))
                if not bucket:
                    by_owner.pop(owner_id, None)
                if len(ordered) >= self.max_per_cycle:
                    break
        for row in ordered:
            if self._stopping or self._cooldown_remaining() > 0:
                break
            if self.owner_routes is not None and row["owner_id"] not in self.owner_routes.values():
                continue
            if self.access_check is not None and not self.access_check(row["owner_id"]):
                continue
            try:
                await self.service.check_row(row)
            except FloodWaitError as exc:
                self.repo.set_error(row["owner_id"], row["user_id"], exc)
                if pause_between:
                    # Один FloodWait — сигнал о лимите на весь аккаунт: прерываем цикл целиком.
                    await asyncio.sleep(0)
                return
            except asyncio.CancelledError:
                raise
            except ValueError as exc:
                log.warning("Проверка профиля недоступна (%s)",type(exc).__name__)
                self.repo.set_error(row["owner_id"], row["user_id"], exc)
            except Exception as exc:
                log.error("Проверка профиля отложена (%s)",
                          getattr(exc, 'sqlite_errorname', type(exc).__name__))
                self.repo.set_error(row["owner_id"], row["user_id"], exc)
            if pause_between:
                await asyncio.sleep(random.uniform(0.4, 1.2))

    def stop(self):
        self._stopping = True
