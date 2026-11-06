"""Route process termination through asyncio cancellation and application cleanup."""
import asyncio
import signal


def install_shutdown_handlers(loop, task):
    previous = {}

    def stop(signum, frame):
        def cancel_once():
            if not task.cancelling():
                task.cancel()
        loop.call_soon_threadsafe(cancel_once)

    for signum in (signal.SIGTERM, signal.SIGINT):
        previous[signum] = signal.signal(signum, stop)

    def restore():
        for signum, handler in previous.items():
            signal.signal(signum, handler)

    return restore


async def run_with_signals(main):
    task = asyncio.create_task(main(), name='application')
    restore = install_shutdown_handlers(asyncio.get_running_loop(), task)
    try:
        await task
    except asyncio.CancelledError:
        if not task.cancelled():
            raise
    finally:
        restore()
