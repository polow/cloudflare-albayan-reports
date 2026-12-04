"""A machine-wide lock so only one Copart job drives a session at a time.

Copart challenges the login when several sessions appear at once, so the
scrape and the price refresh must not overlap. `flock` is released by the
kernel when the holder exits, which a lock file with a pid in it would not
survive.
"""

import fcntl
import os
import sys
from contextlib import contextmanager

LOCK_FILE = os.path.join(
    os.path.dirname(__file__), "storage", "copart_jobs.lock"
)


class CopartJobRunning(Exception):
    """Another Copart job holds the lock."""


def _holder(handle):
    """Whatever the current holder wrote about itself, for the messages."""

    try:
        handle.seek(0)
        return handle.read().strip() or "unknown process"
    except OSError:
        return "unknown process"


@contextmanager
def copart_job_lock(wait=False, on_wait=None):
    """Hold the Copart job lock, or raise `CopartJobRunning`.

    With `wait=True` the caller blocks until the current holder finishes,
    which is what the long scrape wants; the cron refresh passes False so a
    run that cannot start simply skips instead of queueing up. `on_wait` is
    called with the holder's description before blocking, so a waiting job
    on a terminal does not look like a hang.
    """

    os.makedirs(os.path.dirname(LOCK_FILE), exist_ok=True)
    handle = open(LOCK_FILE, "r+" if os.path.exists(LOCK_FILE) else "w+")

    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            held_by = _holder(handle)
            if not wait:
                raise CopartJobRunning(
                    f"another Copart job is running ({held_by})"
                )
            if on_wait:
                on_wait(held_by)
            fcntl.flock(handle, fcntl.LOCK_EX)

        handle.seek(0)
        handle.truncate()
        handle.write(f"pid {os.getpid()}: {' '.join(sys.argv[1:])}\n")
        handle.flush()

        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
    finally:
        handle.close()




PRICE_REFRESH_LOCK_FILE = os.path.join(
    os.path.dirname(__file__),
    "storage",
    "copart_price_refresh.lock",
)


class PriceRefreshRunning(Exception):
    """Raised when another scheduled Copart price refresh is running."""


@contextmanager
def copart_price_refresh_lock():
    """
    Non-blocking lock shared only by refresh_copart_prices jobs.

    This is deliberately separate from copart_job_lock(), because the
    price refresher uses HTTP and can safely run while update_copart
    is using its Playwright browser session.
    """
    os.makedirs(os.path.dirname(PRICE_REFRESH_LOCK_FILE), exist_ok=True)

    fd = os.open(
        PRICE_REFRESH_LOCK_FILE,
        os.O_CREAT | os.O_RDWR,
        0o644,
    )

    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise PriceRefreshRunning(
                "another Copart price refresh is already running"
            )

        os.ftruncate(fd, 0)
        os.write(fd, str(os.getpid()).encode())

        yield

    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)