"""Совместимость с прежней командой python bot.py."""

from runtime_version import require_python
require_python()

import asyncio
from app import db_path, main
from shutdown_signals import run_with_signals
from startup_config import InstanceLock

if __name__ == "__main__":
    instance_lock = InstanceLock(db_path.with_name(db_path.name + ".lock")).acquire()
    try:
        asyncio.run(run_with_signals(main))
    finally:
        instance_lock.release()
