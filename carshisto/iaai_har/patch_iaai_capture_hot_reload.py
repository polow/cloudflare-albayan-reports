#!/usr/bin/env python3
"""Safely patch iaai_capture_retry.py for live auction-list reload and token refresh.

The patcher requires exact known source anchors, writes a timestamped backup, and
restores the original file if the resulting Python source does not compile.
"""
from __future__ import annotations

import argparse
import py_compile
import shutil
import sys
from datetime import datetime
from pathlib import Path


def replace_once(source: str, old: str, new: str, label: str) -> str:
    count = source.count(old)
    if count != 1:
        raise RuntimeError(f"Expected exactly one anchor for {label}; found {count}. No changes written.")
    return source.replace(old, new, 1)


def build_patched(source: str) -> str:
    source = replace_once(
        source,
        "import os\nimport sqlite3\nimport time\n",
        "import os\nimport sqlite3\nimport signal\nimport time\n",
        "signal import",
    )
    source = replace_once(
        source,
        "from iaai_auth import AuthError, mint_or_env_token\n",
        "from iaai_auth import AuthError, mint_or_env_token, mint_portal_token\n",
        "refreshable token import",
    )

    provider = '''class CaptureTokenProvider:
    """Share the startup token and refresh it before later reconnects."""

    def __init__(self, token, timeout: float):
        self._token = token
        self._timeout = timeout
        self._lock = asyncio.Lock()
        self._refresh_at = time.monotonic() + self._refresh_delay(token)

    @staticmethod
    def _refresh_delay(token) -> float:
        ttl = getattr(token, "seconds_remaining", None)
        try:
            ttl = float(ttl) if ttl is not None else None
        except (TypeError, ValueError):
            ttl = None
        # Refresh at least five minutes before expiry, and no less often than
        # every eight hours even when the provider doesn't expose an expiry.
        if ttl is None:
            return 8 * 60 * 60
        return max(0.0, min(8 * 60 * 60, ttl - 300.0))

    async def get(self):
        if time.monotonic() < self._refresh_at:
            return self._token
        async with self._lock:
            if time.monotonic() >= self._refresh_at:
                fresh = await asyncio.to_thread(
                    mint_portal_token, timeout=self._timeout
                )
                self._token = fresh
                self._refresh_at = (
                    time.monotonic() + self._refresh_delay(fresh)
                )
                LOG.info("Portal token refreshed for subsequent connections")
            return self._token


'''
    source = replace_once(source, "def item_id(p):\n", provider + "def item_id(p):\n", "token provider insertion")

    add_auction = '''    def add_auction(self, aid):
        """Register an auction discovered after startup; existing positions stay stable."""
        if aid in self.positions:
            return self.positions[aid]
        self.total += 1
        self.positions[aid] = self.total
        self.statuses[aid] = "PENDING"
        return self.positions[aid]

'''
    source = replace_once(source, "    def counts(self):\n", add_auction + "    def counts(self):\n", "dynamic CaptureStats registration")

    source = replace_once(
        source,
        "async def run_one(\n    index, aid, token, q, stats, timeout, hours,\n",
        "async def run_one(\n    index, aid, token_provider, q, stats, timeout, hours,\n",
        "run_one token-provider argument",
    )
    source = replace_once(
        source,
        '''        attempt += 1
        c = SignalRAuctionClient(
            aid, token, timeout=timeout, all_events=True
        )
''',
        '''        attempt += 1
        try:
            connection_token = await token_provider.get()
        except Exception as token_exc:
            wait = min(delay, max(1.0, retry_max))
            message = f"token refresh failed: {token_exc}"
            stats.set_status(aid, "RETRY_WAIT", message)
            await q.put({
                "kind": "life",
                "auction_id": aid,
                "status": "RETRY_WAIT",
                "error": message,
            })
            LOG.warning(
                "[%03d/%03d] TOKEN REFRESH FAILED auction=%s "
                "| retry_in=%.0fs | error=%s",
                index, stats.total, aid, wait, token_exc,
            )
            await asyncio.sleep(wait)
            delay = min(
                max(1.0, retry_max), max(delay * 1.5, delay + 1.0)
            )
            continue

        c = SignalRAuctionClient(
            aid, connection_token, timeout=timeout, all_events=True
        )
''',
        "token refresh on reconnect",
    )

    main_marker = "async def main(a):\n"
    main_start = source.find(main_marker)
    if main_start < 0:
        raise RuntimeError("Could not find async def main(a); no changes written.")
    block_start = source.find("    tasks = [\n", main_start)
    block_end = source.find("\ndef cli():\n", block_start)
    if block_start < 0 or block_end < 0 or block_end <= block_start:
        raise RuntimeError("Could not find main task lifecycle block; no changes written.")

    new_main_block = '''    token_provider = CaptureTokenProvider(token, a.timeout)
    tasks = {}
    known = set(aids)

    def launch_auction(aid, index=None):
        if index is None:
            index = stats.add_auction(aid)
        task = asyncio.create_task(
            run_one(
                index, aid, token_provider, q, stats,
                a.timeout, a.listen_hours,
                a.retry_min, a.retry_max,
            ),
            name=f"iaai-{index}-{aid}",
        )
        tasks[aid] = task
        return task

    for index, aid in enumerate(aids, 1):
        launch_auction(aid, index=index)

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except (NotImplementedError, RuntimeError):
            pass

    async def watch_auction_file():
        """Add newly discovered IDs without interrupting current connections."""
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(
                    stop_event.wait(), timeout=a.auction_reload_seconds
                )
            except asyncio.TimeoutError:
                pass
            if stop_event.is_set():
                return

            try:
                latest_ids = await asyncio.to_thread(ids, a.auction_file)
            except Exception as exc:
                LOG.warning("Could not reread auction list %s: %s", a.auction_file, exc)
                continue

            if not latest_ids:
                LOG.warning(
                    "Auction list %s is empty; keeping current tasks",
                    a.auction_file,
                )
                continue

            for aid in latest_ids:
                active_now = sum(not task.done() for task in tasks.values())
                if aid in known:
                    # A run_one task reaches COMPLETED after its listen deadline.
                    # If Playwright still lists that auction, relaunch it after the
                    # next poll. If it disappeared from the current file, leave it done.
                    old_task = tasks.get(aid)
                    if old_task is not None and old_task.done():
                        if active_now >= a.max_auctions:
                            LOG.warning(
                                "Auction capacity reached (%d); completed ID %s "
                                "will be retried on the next list poll",
                                a.max_auctions, aid,
                            )
                            break
                        launch_auction(aid, index=stats.positions[aid])
                        LOG.info(
                            "AUCTION LIST RELOAD rejoined-completed=%s | active=%d | known=%d",
                            aid, active_now + 1, len(known),
                        )
                    continue

                if active_now >= a.max_auctions:
                    LOG.warning(
                        "Auction capacity reached (%d); new ID %s will be retried "
                        "on the next list poll",
                        a.max_auctions, aid,
                    )
                    break

                known.add(aid)
                index = stats.add_auction(aid)
                launch_auction(aid, index=index)
                LOG.info(
                    "AUCTION LIST RELOAD added=%s | active=%d | known=%d | file=%s",
                    aid, active_now + 1,
                    len(known), a.auction_file,
                )

    watcher_task = asyncio.create_task(watch_auction_file(), name="iaai-auction-list-watcher")
    summary_task = asyncio.create_task(
        periodic_summary(stats, a.summary_seconds)
    )

    try:
        # The service stays alive even when all currently known auction tasks
        # reach their listen deadline; later list entries can start new tasks.
        await stop_event.wait()
    finally:
        watcher_task.cancel()
        summary_task.cancel()
        await asyncio.gather(watcher_task, summary_task, return_exceptions=True)

        for task in tasks.values():
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)

        # Drain queued events before terminating the SQLite writer.
        await q.join()
        await q.put(None)
        await writer_task

        LOG.info(
            "Final totals | completed=%d/%d | joined-ever=%d/%d "
            "| join-failures=%d | reconnects=%d "
            "| unique-sold-cars=%d | db-errors=%d",
            sum(s == "COMPLETED" for s in stats.statuses.values()),
            stats.total,
            len(stats.joined_once), stats.total,
            stats.join_failures, stats.reconnects,
            len(stats.sold_items), stats.db_errors,
        )
'''
    source = source[:block_start] + new_main_block + source[block_end:]

    summary_anchor = '''    parser.add_argument(
        "--summary-seconds",
        type=float,
        default=60.0,
        help="Seconds between progress summaries",
    )
'''
    source = replace_once(
        source,
        summary_anchor,
        summary_anchor + '''    parser.add_argument(
        "--auction-reload-seconds",
        type=float,
        default=60.0,
        help="Seconds between rereads of the auction ID file",
    )
''',
        "auction file reload CLI argument",
    )
    source = replace_once(
        source,
        '''    if args.summary_seconds <= 0:
        parser.error("--summary-seconds must be greater than zero")
''',
        '''    if args.summary_seconds <= 0:
        parser.error("--summary-seconds must be greater than zero")
    if args.auction_reload_seconds < 5:
        parser.error("--auction-reload-seconds must be at least 5")
''',
        "auction file reload validation",
    )
    source = replace_once(
        source,
        '''    LOG.info(
        "Starting IAAI capture | auctions=%d | output=%s "
        "| listen_hours=%.2f | retry=%.0f-%.0fs",
        len(aids), db, a.listen_hours, a.retry_min, a.retry_max,
    )
''',
        '''    LOG.info(
        "Starting IAAI capture | auctions=%d | output=%s "
        "| listen_hours=%.2f | retry=%.0f-%.0fs | list_reload=%.0fs",
        len(aids), db, a.listen_hours, a.retry_min, a.retry_max,
        a.auction_reload_seconds,
    )
''',
        "capture startup reload interval log",
    )
    return source


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--target",
        default="/var/www/carshisto/iaai_har/iaai_capture_retry.py",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    target = Path(args.target).resolve()
    if not target.is_file():
        print(f"ERROR: target file does not exist: {target}", file=sys.stderr)
        return 2

    original = target.read_text(encoding="utf-8")
    try:
        patched = build_patched(original)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.dry_run:
        print(f"DRY RUN OK: {target} matches all patch anchors; no file changed")
        return 0

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = target.with_name(target.name + f".backup-hot-reload-{stamp}")
    shutil.copy2(target, backup)
    target.write_text(patched, encoding="utf-8")
    try:
        py_compile.compile(str(target), doraise=True)
    except Exception as exc:
        shutil.copy2(backup, target)
        print(f"ERROR: patched file did not compile; original restored from {backup}: {exc}", file=sys.stderr)
        return 2

    print(f"PATCHED: {target}")
    print(f"BACKUP:  {backup}")
    print("Verified: python syntax compiles")
    print("New behavior: hourly list reload; new IDs added without disconnecting existing auctions; token refreshed before later reconnects; SIGTERM drains queued SQLite events.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
