
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import os
import sqlite3
import signal
import time

from datetime import datetime, timezone
from pathlib import Path

from iaai_auth import AuthError, mint_or_env_token, mint_portal_token
from iaai_bidder import BidderError, SignalRAuctionClient


LOG = logging.getLogger("iaai_capture")

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS auctions(
 auction_id TEXT PRIMARY KEY,
 first_seen_utc TEXT NOT NULL,
 last_seen_utc TEXT NOT NULL,
 farm TEXT,
 connection_id TEXT,
 status TEXT NOT NULL,
 error TEXT
);

CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 received_at_utc TEXT NOT NULL,
 received_epoch REAL NOT NULL,
 auction_id TEXT NOT NULL,
 event_name TEXT NOT NULL,
 internal_item_id TEXT,
 event_when TEXT,
 event_order INTEGER,
 sequence_number INTEGER,
 amount NUMERIC,
 status TEXT,
 payload_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_events_auction_time
 ON events(auction_id,id);
CREATE INDEX IF NOT EXISTS ix_events_item_time
 ON events(internal_item_id,id);
CREATE INDEX IF NOT EXISTS ix_events_name_time
 ON events(event_name,id);

CREATE TABLE IF NOT EXISTS bids(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 received_at_utc TEXT NOT NULL,
 auction_id TEXT NOT NULL,
 internal_item_id TEXT NOT NULL,
 amount NUMERIC,
 bidder_id TEXT,
 bidder_type INTEGER,
 bid_type INTEGER,
 bid_created_at TEXT,
 display TEXT,
 payload_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_bids_item_time
 ON bids(internal_item_id,id);

CREATE TABLE IF NOT EXISTS item_state(
 auction_id TEXT NOT NULL,
 internal_item_id TEXT NOT NULL,
 first_seen_utc TEXT NOT NULL,
 last_seen_utc TEXT NOT NULL,
 last_bid NUMERIC,
 final_amount NUMERIC,
 status TEXT,
 last_event TEXT,
 last_event_when TEXT,
 PRIMARY KEY(auction_id,internal_item_id)
);
"""


def now():
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


class CaptureTokenProvider:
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


def item_id(p):
    value = p.get("InternalAuctionItemId")
    return str(value) if value is not None else None


def amount(p):
    for key in (
        "Amount",
        "CurrentHighBidAmount",
        "AskingAmount",
    ):
        if p.get(key) is not None:
            return p[key]
    return None


def when(p):
    for key in ("BidCreatedAt", "When", "CreatedAt"):
        if p.get(key):
            return str(p[key])
    return None


class CaptureStats:
    """Shared in-memory counters; no extra database tables required."""

    def __init__(self, auction_ids):
        self.total = len(auction_ids)
        self.positions = {
            aid: i for i, aid in enumerate(auction_ids, 1)
        }

        self.statuses = {aid: "PENDING" for aid in auction_ids}
        self.joined_once = set()
        self.join_failures = 0
        self.reconnects = 0
        self.events = 0
        self.accepted_bids = 0
        self.sold_events = 0
        self.if_bid_events = 0
        self.sold_items = set()
        self.db_errors = 0

    def add_auction(self, aid):
        """Register an auction discovered after startup; existing positions stay stable."""
        if aid in self.positions:
            return self.positions[aid]
        self.total += 1
        self.positions[aid] = self.total
        self.statuses[aid] = "PENDING"
        return self.positions[aid]

    def counts(self):
        active = sum(
            state == "JOINED"
            for state in self.statuses.values()
        )
        waiting = sum(
            state == "RETRY_WAIT"
            for state in self.statuses.values()
        )
        pending = sum(
            state in ("PENDING", "CONNECTING")
            for state in self.statuses.values()
        )
        completed = sum(
            state == "COMPLETED"
            for state in self.statuses.values()
        )

        return active, waiting, pending, completed

    def set_status(self, aid, status, error=None):
        previous = self.statuses.get(aid)
        self.statuses[aid] = status

        pos = self.positions[aid]
        prefix = f"[{pos:03d}/{self.total:03d}]"
        active, waiting, pending, completed = self.counts()

        if status == "JOINED":
            self.joined_once.add(aid)
            LOG.info(
                "%s JOINED auction=%s | joined-ever=%d/%d "
                "| active=%d | waiting=%d | completed=%d",
                prefix, aid, len(self.joined_once), self.total,
                active, waiting, completed,
            )

        elif status == "RETRY_WAIT":
            detail = f" | error={error}" if error else ""
            LOG.warning(
                "%s RETRYING auction=%s | joined-ever=%d/%d "
                "| active=%d | waiting=%d | pending=%d%s",
                prefix, aid, len(self.joined_once), self.total,
                active, waiting, pending, detail,
            )

        elif status == "COMPLETED":
            LOG.info(
                "%s COMPLETED auction=%s | completed=%d/%d "
                "| active=%d | waiting=%d",
                prefix, aid, completed, self.total, active, waiting,
            )

        elif status == "CONNECTING" and previous in (
            "PENDING", "RETRY_WAIT"
        ):
            LOG.info(
                "%s CONNECTING auction=%s",
                prefix, aid,
            )

    def summary(self):
        active, waiting, pending, completed = self.counts()

        LOG.info(
            "SUMMARY | joined-ever=%d/%d | active=%d | "
            "waiting/retrying=%d | pending=%d | completed=%d "
            "| join-failures=%d | reconnects=%d | "
            "events=%d | accepted-bids=%d | sold-events=%d "
            "| unique-sold-cars=%d | if-bid-events=%d "
            "| db-errors=%d",
            len(self.joined_once), self.total,
            active, waiting, pending, completed,
            self.join_failures, self.reconnects,
            self.events, self.accepted_bids,
            self.sold_events, len(self.sold_items),
            self.if_bid_events, self.db_errors,
        )

    def record_event(self, r):
        self.events += 1
        name = r["event_name"]
        p = r["payload"]
        aid = r["auction_id"]
        iid = item_id(p)

        if name == "BidAcceptedEvent":
            self.accepted_bids += 1

        elif name == "ItemSoldEvent":
            self.sold_events += 1
            if iid:
                self.sold_items.add((aid, iid))

            pos = self.positions.get(aid, 0)
            LOG.info(
                "[%03d/%03d] SOLD | auction=%s | item=%s "
                "| amount=%s",
                pos, self.total, aid, iid or "?",
                amount(p),
            )

        elif name == "ItemIfBidEvent":
            self.if_bid_events += 1
            pos = self.positions.get(aid, 0)
            LOG.info(
                "[%03d/%03d] IF-BID | auction=%s | item=%s "
                "| amount=%s",
                pos, self.total, aid, iid or "?",
                amount(p),
            )


class Writer:
    def __init__(self, path, q, stats):
        self.path = path
        self.q = q
        self.stats = stats
        self.db = None
        self.pending_writes = 0

    def open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        os.chmod(self.path, 0o600)

        self.db = sqlite3.connect(
            self.path,
            timeout=60,
        )
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self):
        if self.db:
            self.db.commit()
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self.db.commit()
            self.db.close()
            self.db = None

    def auction(self, aid, status, ctx=None, error=None):
        n = now()
        farm = getattr(ctx, "farm", None) if ctx else None
        cid = getattr(ctx, "connection_id", None) if ctx else None

        self.db.execute(
            """
            INSERT INTO auctions
            VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(auction_id) DO UPDATE SET
              last_seen_utc=excluded.last_seen_utc,
              farm=COALESCE(excluded.farm,auctions.farm),
              connection_id=COALESCE(
                  excluded.connection_id,auctions.connection_id
              ),
              status=excluded.status,
              error=excluded.error
            """,
            (aid, n, n, farm, cid, status, error),
        )

    def event(self, r):
        aid = r["auction_id"]
        name = r["event_name"]
        p = r["payload"]
        n = r["received_at_utc"]
        iid = item_id(p)
        amt = amount(p)
        ew = when(p)

        status = {
            "ItemSoldEvent": "SOLD",
            "ItemIfBidEvent": "IF_BID",
            "BiddingCompletedEvent": "BIDDING_COMPLETED",
            "BiddingActivatedEvent": "BIDDING_ACTIVE",
        }.get(name)

        self.db.execute(
            """
            INSERT INTO events(
              received_at_utc,received_epoch,auction_id,event_name,
              internal_item_id,event_when,event_order,sequence_number,
              amount,status,payload_json
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                n, r["received_epoch"], aid, name, iid, ew,
                p.get("Order"), p.get("SequenceNumber"), amt,
                status,
                json.dumps(
                    p, ensure_ascii=False, separators=(",", ":")
                ),
            ),
        )

        if iid:
            self.db.execute(
                """
                INSERT OR IGNORE INTO item_state
                VALUES(?,?,?,?,?,?,?,?,?)
                """,
                (
                    aid, iid, n, n, None, None,
                    "UNKNOWN", None, None,
                ),
            )

            last_bid = amt if name == "BidAcceptedEvent" else None
            final = (
                amt
                if name in ("ItemSoldEvent", "ItemIfBidEvent")
                else None
            )

            self.db.execute(
                """
                UPDATE item_state SET
                  last_seen_utc=?,
                  last_bid=COALESCE(?,last_bid),
                  final_amount=COALESCE(?,final_amount),
                  status=COALESCE(?,status),
                  last_event=?,
                  last_event_when=?
                WHERE auction_id=? AND internal_item_id=?
                """,
                (
                    n, last_bid, final, status, name, ew,
                    aid, iid,
                ),
            )

            if name == "BidAcceptedEvent":
                self.db.execute(
                    """
                    INSERT INTO bids(
                      received_at_utc,auction_id,internal_item_id,
                      amount,bidder_id,bidder_type,bid_type,
                      bid_created_at,display,payload_json
                    ) VALUES(?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        n, aid, iid, p.get("Amount"),
                        p.get("BidderId") or p.get("UserId"),
                        p.get("BidderType"), p.get("BidType"),
                        p.get("BidCreatedAt"), p.get("Display"),
                        json.dumps(
                            p, ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                    ),
                )

        self.stats.record_event(r)

    async def run(self):
        self.open()

        try:
            while True:
                r = await self.q.get()

                try:
                    if r is None:
                        break

                    if r["kind"] == "event":
                        self.event(r)
                        self.pending_writes += 1

                    else:
                        self.auction(
                            r["auction_id"],
                            r["status"],
                            r.get("context"),
                            r.get("error"),
                        )
                        self.pending_writes += 1

                    # Batch SQLite commits rather than committing every event.
                    if self.pending_writes >= 100:
                        self.db.commit()
                        self.pending_writes = 0

                except Exception:
                    self.stats.db_errors += 1
                    LOG.exception("SQLite write failed")

                finally:
                    self.q.task_done()

        finally:
            if self.db:
                self.db.commit()
            self.close()
            LOG.info("SQLite writer stopped")


def attach(client, aid, q):
    original = client._handle_event

    async def handler(name, payload):
        await original(name, payload)

        if not isinstance(payload, dict):
            payload = {"value": payload}

        await q.put({
            "kind": "event",
            "received_at_utc": now(),
            "received_epoch": time.time(),
            "auction_id": aid,
            "event_name": name,
            "payload": payload,
        })

    client._handle_event = handler


async def run_one(
    index, aid, token_provider, q, stats, timeout, hours,
    retry_min=15.0, retry_max=60.0,
):
    """
    Retry until a join succeeds, then keep capturing until the
    original deadline. Unexpected disconnects trigger a fresh client
    and a new JoinAuction invocation.
    """
    attempt = 0
    delay = max(1.0, retry_min)
    deadline = None
    ever_joined = False

    while True:
        # A deadline is created at the FIRST successful join.
        # Reconnects do not reset the capture duration.
        if deadline is not None:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                await q.put({
                    "kind": "life",
                    "auction_id": aid,
                    "status": "COMPLETED",
                })
                stats.set_status(aid, "COMPLETED")
                return True

        attempt += 1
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
        attach(c, aid, q)

        joined_this_attempt = False
        phase = "join"
        ctx = None

        stats.set_status(aid, "CONNECTING")
        await q.put({
            "kind": "life",
            "auction_id": aid,
            "status": "CONNECTING",
        })

        try:
            ctx = await c.connect()

            await q.put({
                "kind": "life",
                "auction_id": aid,
                "status": "CONNECTED",
                "context": ctx,
            })

            inv = str(c._invocation_id)
            c._invocation_id += 1

            await c._send_json({
                "arguments": [
                    {
                        "CorrelationId": c._correlation_id(),
                        "AuctionId": aid,
                    },
                    False, False, None,
                ],
                "invocationId": inv,
                "target": "JoinAuction",
                "type": 1,
            })

            ka = asyncio.create_task(c._keepalive())

            try:
                join_end = (
                    asyncio.get_running_loop().time() + timeout
                )

                while (
                    asyncio.get_running_loop().time() < join_end
                ):
                    try:
                        msg = await asyncio.wait_for(
                            c.ws.recv(),
                            max(
                                0.1,
                                join_end
                                - asyncio.get_running_loop().time(),
                            ),
                        )
                    except asyncio.TimeoutError:
                        break

                    if msg is None or msg == "":
                        raise BidderError(
                            "WebSocket closed while joining"
                        )

                    done, result = await c._process_message(msg)

                    if (
                        done
                        and result
                        and result.get("invocationId") == inv
                    ):
                        if result.get("error"):
                            raise BidderError(
                                "JoinAuction failed: "
                                + str(result["error"])
                            )
                        joined_this_attempt = True
                        break

            finally:
                ka.cancel()
                with contextlib.suppress(
                    asyncio.CancelledError, Exception
                ):
                    await ka

            if not joined_this_attempt:
                raise BidderError(
                    "JoinAuction did not complete before timeout"
                )

            # The first successful join starts the capture clock.
            if deadline is None:
                deadline = (
                    asyncio.get_running_loop().time()
                    + hours * 3600
                )

            ever_joined = True
            delay = max(1.0, retry_min)

            await q.put({
                "kind": "life",
                "auction_id": aid,
                "status": "JOINED",
                "context": ctx,
            })
            stats.set_status(aid, "JOINED")

            LOG.info(
                "[%03d/%03d] Listening to auction=%s "
                "| attempt=%d | remaining=%.1f minutes",
                index, stats.total, aid, attempt,
                max(
                    0,
                    deadline - asyncio.get_running_loop().time(),
                ) / 60,
            )

            # Any exception/closed socket here is handled by the
            # outer retry loop. A new client is created next time.
            phase = "capture"
            ka = asyncio.create_task(c._keepalive())

            try:
                while True:
                    remaining = (
                        deadline - asyncio.get_running_loop().time()
                    )
                    if remaining <= 0:
                        break

                    try:
                        msg = await asyncio.wait_for(
                            c.ws.recv(), max(0.1, remaining)
                        )
                    except asyncio.TimeoutError:
                        break

                    if msg is None or msg == "":
                        raise BidderError(
                            "WebSocket closed during capture"
                        )

                    await c._process_message(msg)

            finally:
                ka.cancel()
                with contextlib.suppress(
                    asyncio.CancelledError, Exception
                ):
                    await ka

            if (
                asyncio.get_running_loop().time() >= deadline
            ):
                await q.put({
                    "kind": "life",
                    "auction_id": aid,
                    "status": "COMPLETED",
                    "context": ctx,
                })
                stats.set_status(aid, "COMPLETED")
                return True

            # A capture loop ending before the deadline is unexpected.
            raise BidderError(
                "Capture connection ended before deadline"
            )

        except asyncio.CancelledError:
            raise

        except Exception as exc:
            if phase == "join" and not joined_this_attempt:
                stats.join_failures += 1
                reason = "JOIN FAILED"
            else:
                stats.reconnects += 1
                reason = "DISCONNECTED; RECONNECTING"

            remaining = (
                deadline - asyncio.get_running_loop().time()
                if deadline is not None else None
            )

            # Do not start another connection if capture time expired.
            if remaining is not None and remaining <= 0:
                await q.put({
                    "kind": "life",
                    "auction_id": aid,
                    "status": "COMPLETED",
                    "context": ctx,
                })
                stats.set_status(aid, "COMPLETED")
                return True

            wait = min(delay, max(1.0, retry_max))
            stats.set_status(aid, "RETRY_WAIT", str(exc))

            LOG.warning(
                "[%03d/%03d] %s | auction=%s | attempt=%d "
                "| retry_in=%.0fs | joined_before=%s",
                index, stats.total, reason, aid,
                attempt, wait, ever_joined,
            )

            await q.put({
                "kind": "life",
                "auction_id": aid,
                "status": "RETRY_WAIT",
                "context": ctx,
                "error": str(exc),
            })

            await asyncio.sleep(wait)
            delay = min(
                max(1.0, retry_max),
                max(delay * 1.5, delay + 1.0),
            )

        finally:
            with contextlib.suppress(Exception):
                await c.close()


def ids(path):
    return list(dict.fromkeys(
        line.strip()
        for line in Path(path).read_text().splitlines()
        if line.strip()
        and not line.lstrip().startswith("#")
    ))


async def periodic_summary(stats, interval):
    while True:
        await asyncio.sleep(interval)
        stats.summary()


async def main(a):
    aids = ids(a.auction_file)

    if not aids:
        raise SystemExit("No auction IDs supplied")

    if len(aids) > a.max_auctions:
        raise SystemExit(
            f"{len(aids)} IDs supplied; max is {a.max_auctions}"
        )

    db = Path(
        a.output
        or f"iaai_capture_{datetime.now().strftime('%Y%m%d')}.sqlite3"
    )

    stats = CaptureStats(aids)

    LOG.info(
        "Starting IAAI capture | auctions=%d | output=%s "
        "| listen_hours=%.2f | retry=%.0f-%.0fs | list_reload=%.0fs",
        len(aids), db, a.listen_hours, a.retry_min, a.retry_max,
        a.auction_reload_seconds,
    )
    LOG.info(
        "Production database is NOT used. "
        "Capture deadline begins at each auction's first successful join."
    )

    try:
        token = await asyncio.to_thread(
            mint_or_env_token, timeout=a.timeout
        )
    except AuthError as exc:
        raise SystemExit(f"Authentication failed: {exc}")

    q = asyncio.Queue(maxsize=a.queue_size)
    writer = Writer(db, q, stats)
    writer_task = asyncio.create_task(writer.run())

    token_provider = CaptureTokenProvider(token, a.timeout)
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
        """Reconcile running auction tasks with the latest non-empty list."""
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(
                    stop_event.wait(),
                    timeout=a.auction_reload_seconds,
                )
            except asyncio.TimeoutError:
                pass

            if stop_event.is_set():
                return

            try:
                latest_ids = await asyncio.to_thread(ids, a.auction_file)
            except Exception as exc:
                LOG.warning(
                    "Could not reread auction list %s: %s",
                    a.auction_file, exc,
                )
                continue

            # An empty file may be a temporary write/update.
            # Never stop all captures because of an empty list.
            if not latest_ids:
                LOG.warning(
                    "Auction list %s is empty; keeping current tasks",
                    a.auction_file,
                )
                continue

            latest_set = set(latest_ids)

            # Stop auctions no longer present in the refreshed list.
            removed_ids = known - latest_set
            for aid in sorted(removed_ids):
                task = tasks.pop(aid, None)

                if task is not None and not task.done():
                    LOG.info(
                        "AUCTION LIST RELOAD cancelling removed auction=%s",
                        aid,
                    )
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

                known.discard(aid)

                # Keep historical records but mark the auction as removed.
                stats.set_status(aid, "REMOVED")
                await q.put({
                    "kind": "life",
                    "auction_id": aid,
                    "status": "REMOVED",
                    "error": "Removed from current auction list",
                })

                LOG.info(
                    "AUCTION LIST RELOAD removed=%s | active=%d | known=%d",
                    aid,
                    sum(not t.done() for t in tasks.values()),
                    len(known),
                )

            # Start new IDs and relaunch completed tasks still on the list.
            for aid in latest_ids:
                active_now = sum(
                    not task.done() for task in tasks.values()
                )

                if aid in known:
                    old_task = tasks.get(aid)

                    if old_task is not None and old_task.done():
                        if active_now >= a.max_auctions:
                            LOG.warning(
                                "Auction capacity reached (%d); "
                                "completed ID %s will be retried next poll",
                                a.max_auctions, aid,
                            )
                            break

                        launch_auction(aid, index=stats.positions[aid])
                        LOG.info(
                            "AUCTION LIST RELOAD rejoined-completed=%s "
                            "| active=%d | known=%d",
                            aid, active_now + 1, len(known),
                        )
                    continue

                if active_now >= a.max_auctions:
                    LOG.warning(
                        "Auction capacity reached (%d); new ID %s "
                        "will be retried on the next list poll",
                        a.max_auctions, aid,
                    )
                    break

                known.add(aid)
                index = stats.add_auction(aid)
                launch_auction(aid, index=index)

                LOG.info(
                    "AUCTION LIST RELOAD added=%s | active=%d "
                    "| known=%d | file=%s",
                    aid, active_now + 1, len(known), a.auction_file,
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

def cli():
    parser = argparse.ArgumentParser(
        description="Capture IAAI auction events to SQLite only"
    )

    parser.add_argument(
        "--auction-file",
        default="auctions.txt",
        help="One InternalAuctionId per line",
    )
    parser.add_argument(
        "--output",
        help="SQLite path; default iaai_capture_YYYYMMDD.sqlite3",
    )
    parser.add_argument(
        "--max-auctions",
        type=int,
        default=150,
    )
    parser.add_argument(
        "--listen-hours",
        type=float,
        default=12.0,
        help="Capture duration from each auction's first successful join",
    )
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--queue-size", type=int, default=20000)
    parser.add_argument("--retry-min", type=float, default=15.0)
    parser.add_argument("--retry-max", type=float, default=60.0)
    parser.add_argument(
        "--summary-seconds",
        type=float,
        default=60.0,
        help="Seconds between progress summaries",
    )
    parser.add_argument(
        "--auction-reload-seconds",
        type=float,
        default=60.0,
        help="Seconds between rereads of the auction ID file",
    )

    args = parser.parse_args()

    if args.listen_hours <= 0:
        parser.error("--listen-hours must be greater than zero")
    if args.timeout <= 0:
        parser.error("--timeout must be greater than zero")
    if args.retry_min <= 0 or args.retry_max <= 0:
        parser.error("Retry delays must be greater than zero")
    if args.summary_seconds <= 0:
        parser.error("--summary-seconds must be greater than zero")
    if args.auction_reload_seconds < 5:
        parser.error("--auction-reload-seconds must be at least 5")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    try:
        asyncio.run(main(args))
    except KeyboardInterrupt:
        LOG.info("Stopped by user")


if __name__ == "__main__":
    cli()
