"""Совместимость с прежней командой python bot.py."""

from runtime_version import require_python
require_python()

import asyncio
from app import main

if __name__ == "__main__":
    asyncio.run(main())
