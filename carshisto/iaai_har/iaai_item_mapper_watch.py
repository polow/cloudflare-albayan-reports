#!/usr/bin/env python3
"""Continuously map unmapped IAAI terminal-event items to lot numbers.

This companion worker reuses iaai_item_mapperz.py's authenticated autoBid
helpers, but saves EVERY valid mapping returned for an auction, not just item
IDs present when the target list was first loaded. It throttles repeated
lookups per auction and refreshes again when a newer unmapped Sold/If-Bid event
appears or the retry interval expires.

Run from /var/www/carshisto/iaai_har inside the project's djangoenv.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import logging
import sqlite3
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import iaai_item_mapperz as mapper  # noqa: E402

LOG = logging.getLogger("iaai-map-watch")
TERMINAL_EVENTS = ("ItemSoldEvent", "ItemIfBidEvent")
DEFAULT_DB = "/var/www/carshisto/iaai_har/iaai_capture_20261013.sqlite3"
DEFAULT_MAPPING_DB = "/var/www/carshisto/iaai_har/iaai_item_mapping_20261013.sqlite3"
WATCH_SCHEMA = """
CREATE TABLE IF NOT EXISTS iaai_item_mapper_watch_state (
    auction_id TEXT PRIMARY KEY,
    last_attempt_epoch REAL NOT NULL DEFAULT 0,
    last_checked_event_id INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    updated_at_utc TEXT NOT NULL
);
"""


def readonly_uri(path: str) -> str:
    """Return a SQLite URI which opens an existing DB read-only."""
    return Path(path).expanduser().resolve().as_uri() + "?mode=ro"


def open_capture_readonly(path: str) -> sqlite3.Connection:
    # Crucially, never set journal_mode or create tables on the capture DB.
    db = sqlite3.connect(readonly_uri(path), uri=True, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=30000")
    db.execute("PRAGMA query_only=ON")
    return db


def open_watch_db(path: str) -> sqlite3.Connection:
    """Open the dedicated mapping DB, never the live capture DB."""
    Path(path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    db = mapper.open_db(path)
    db.row_factory = sqlite3.Row
    db.executescript(WATCH_SCHEMA)
    db.commit()
    return db


def table_exists(db: sqlite3.Connection, table_name: str) -> bool:
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone() is not None


def seed_existing_data(capture_db: sqlite3.Connection, mapping_db: sqlite3.Connection) -> None:
    """Copy earlier mapping/watch-state rows out of the capture DB once.

    Previous versions wrote these tables into the busy capture database.
    This one-time copy preserves those results and stops future writes there.
    """
    if table_exists(capture_db, "auction_items"):
        columns = (
            "internal_auction_id, internal_item_id, sequence_number, lot_number, "
            "site_number, item_api_status, first_seen_utc, last_seen_utc, "
            "looked_up_utc, lookup_attempts, lookup_error, raw_json"
        )
        rows = capture_db.execute(
            f"SELECT {columns} FROM auction_items"
        ).fetchall()
        if rows:
            mapping_db.executemany(
                f"INSERT OR IGNORE INTO auction_items({columns}) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                [tuple(row) for row in rows],
            )
            mapping_db.commit()
            LOG.info("migrated existing mappings=%d from capture DB", len(rows))

    if table_exists(capture_db, "iaai_item_mapper_watch_state"):
        rows = capture_db.execute(
            """SELECT auction_id, last_attempt_epoch, last_checked_event_id,
                      last_error, updated_at_utc
               FROM iaai_item_mapper_watch_state"""
        ).fetchall()
        if rows:
            mapping_db.executemany(
                """INSERT OR IGNORE INTO iaai_item_mapper_watch_state(
                       auction_id, last_attempt_epoch, last_checked_event_id,
                       last_error, updated_at_utc
                   ) VALUES(?,?,?,?,?)""",
                [tuple(row) for row in rows],
            )
            mapping_db.commit()
            LOG.info("migrated existing mapper watch-state rows=%d", len(rows))


def load_pending_by_auction(
    capture_db: sqlite3.Connection,
    mapping_db: sqlite3.Connection,
) -> dict[str, dict[str, int]]:
    """Read events from capture DB; check mapping keys in the separate map DB."""
    mapped = {
        (str(row[0]), str(row[1]))
        for row in mapping_db.execute(
            """SELECT internal_auction_id, internal_item_id
               FROM auction_items
               WHERE lot_number IS NOT NULL AND TRIM(lot_number) <> ''"""
        )
    }
    rows = capture_db.execute(
        """
        SELECT auction_id, internal_item_id, MAX(id) AS latest_event_id
        FROM events
        WHERE event_name IN (?, ?)
          AND internal_item_id IS NOT NULL
          AND internal_item_id <> ''
        GROUP BY auction_id, internal_item_id
        ORDER BY MAX(id)
        """,
        TERMINAL_EVENTS,
    ).fetchall()

    result: dict[str, dict[str, int]] = defaultdict(dict)
    for row in rows:
        auction_id = str(row["auction_id"])
        item_id = str(row["internal_item_id"])
        if (auction_id, item_id) not in mapped:
            result[auction_id][item_id] = int(row["latest_event_id"])
    return dict(result)

def load_watch_state(db: sqlite3.Connection, auction_id: str) -> tuple[float, int]:
    row = db.execute(
        """SELECT last_attempt_epoch, last_checked_event_id
           FROM iaai_item_mapper_watch_state WHERE auction_id=?""",
        (auction_id,),
    ).fetchone()
    if not row:
        return 0.0, 0
    return float(row[0] or 0), int(row[1] or 0)


def save_watch_state(
    db: sqlite3.Connection,
    auction_id: str,
    attempted_at: float,
    checked_event_id: int,
    error: str | None,
) -> None:
    db.execute(
        """
        INSERT INTO iaai_item_mapper_watch_state(
            auction_id, last_attempt_epoch, last_checked_event_id,
            last_error, updated_at_utc
        ) VALUES(?,?,?,?,?)
        ON CONFLICT(auction_id) DO UPDATE SET
            last_attempt_epoch=excluded.last_attempt_epoch,
            last_checked_event_id=excluded.last_checked_event_id,
            last_error=excluded.last_error,
            updated_at_utc=excluded.updated_at_utc
        """,
        (
            auction_id,
            attempted_at,
            checked_event_id,
            error[:1000] if error else None,
            mapper.utc_now(),
        ),
    )


AUCTION_ITEM_URL = "https://apiportal.auctionnow.iaai.com/api/auction/AuctionItem/"


def _normal_key_dict(value: dict[str, Any]) -> dict[str, Any]:
    return {str(k).lower(): v for k, v in value.items()}


def _extract_external_item_id(
    payload: Any, expected_auction_id: str, expected_item_id: str
) -> str | None:
    """Extract ExternalAuctionItemId, validating returned UUIDs if present."""
    def walk(node: Any, inherited_auction: str | None = None, inherited_item: str | None = None):
        if isinstance(node, dict):
            low = _normal_key_dict(node)
            auction = low.get("internalauctionid", inherited_auction)
            item = low.get("internalauctionitemid", inherited_item)

            external = low.get("externalauctionitemid")
            if external is not None:
                auction_ok = not auction or str(auction).strip().lower() == expected_auction_id.lower()
                item_ok = not item or str(item).strip().lower() == expected_item_id.lower()
                lot = str(external).strip()
                if auction_ok and item_ok and lot.isdigit():
                    return lot

            for child in node.values():
                found = walk(child, str(auction) if auction else None, str(item) if item else None)
                if found:
                    return found
        elif isinstance(node, list):
            for child in node:
                found = walk(child, inherited_auction, inherited_item)
                if found:
                    return found
        return None

    return walk(payload)


def fetch_one_via_auction_item(
    auction_id: str,
    item_id: str,
    token_provider: Any,
    timeout: int,
    retries: int,
) -> tuple[dict[str, Any] | None, str | None]:
    """Direct UUID -> lot lookup through /api/auction/AuctionItem/."""
    last_error: str | None = None
    for attempt in range(1, retries + 2):
        token_used = token_provider.get()
        session = mapper.build_session(token_used)
        try:
            response = session.get(
                AUCTION_ITEM_URL,
                params={
                    "internalAuctionId": auction_id,
                    "internalItemId": item_id,
                    "language": "",
                    "BidAPI": "false",
                },
                timeout=timeout,
                allow_redirects=False,
            )
            if response.status_code == 401:
                raise mapper.UnauthorizedError(
                    f"AuctionItem returned HTTP 401 (auction={auction_id}, item={item_id})"
                )
            if response.status_code != 200:
                raise mapper.AutoBidError(
                    f"AuctionItem returned HTTP {response.status_code} "
                    f"(auction={auction_id}, item={item_id})"
                )
            try:
                payload = response.json()
            except ValueError as exc:
                raise mapper.AutoBidError(
                    f"AuctionItem returned non-JSON (auction={auction_id}, item={item_id})"
                ) from exc

            lot_number = _extract_external_item_id(payload, auction_id, item_id)
            if not lot_number:
                # HTTP 200 with no ExternalAuctionItemId is a genuine unresolved item.
                return None, "AuctionItem response had no valid ExternalAuctionItemId"

            return {
                "internal_auction_id": auction_id,
                "internal_item_id": item_id,
                "lot_number": lot_number,
                "raw_json": json.dumps(
                    {"lookup_source": "AuctionItem", "response": payload},
                    separators=(",", ":"), ensure_ascii=False,
                ),
                "_lookup_source": "AuctionItem",
            }, None

        except mapper.UnauthorizedError as exc:
            last_error = str(exc)
            if attempt <= retries:
                try:
                    token_provider.refresh_if_current(token_used)
                except Exception as refresh_exc:
                    return None, f"{last_error}; token refresh failed: {refresh_exc}"
                time.sleep(min(2 * attempt, 5))
                continue
            return None, last_error
        except Exception as exc:
            last_error = str(exc)
            if attempt <= retries:
                time.sleep(min(2 * attempt, 5))
                continue
            return None, last_error
        finally:
            session.close()

    return None, last_error or "unknown AuctionItem lookup error"


def fetch_all_for_auction(
    auction_id: str,
    requested_items: list[str],
    token_provider: Any,
    timeout: int,
    retries: int,
) -> tuple[dict[str, dict[str, Any]], int, str | None]:
    """Use autoBid for bulk mappings, then AuctionItem for missing UUIDs."""
    records: dict[str, dict[str, Any]] = {}
    last_error: str | None = None
    auto_bid_attempts = 0

    for attempt in range(1, retries + 2):
        auto_bid_attempts = attempt
        token_used = token_provider.get()
        session = mapper.build_session(token_used)
        try:
            payload = mapper.fetch_auto_bid(session, auction_id, timeout)
            for raw in payload:
                if not isinstance(raw, dict):
                    continue
                try:
                    record = mapper.parse_auto_bid_record(raw)
                except ValueError:
                    continue

                response_auction = record.get("internal_auction_id")
                if response_auction and response_auction != auction_id:
                    continue
                record["_lookup_source"] = "autoBid"
                records[record["internal_item_id"]] = record
            last_error = None
            break

        except mapper.UnauthorizedError as exc:
            last_error = str(exc)
            if attempt <= retries:
                try:
                    token_provider.refresh_if_current(token_used)
                except Exception as refresh_exc:
                    last_error = f"{last_error}; token refresh failed: {refresh_exc}"
                    break
                time.sleep(min(2 * attempt, 5))
                continue
            break
        except Exception as exc:
            last_error = str(exc)
            if attempt <= retries:
                time.sleep(min(2 * attempt, 5))
                continue
            break
        finally:
            session.close()

    # The direct endpoint takes BOTH UUIDs and returns ExternalAuctionItemId,
    # so use it for any requested terminal-event item omitted from autoBid.
    missing_items = [item for item in requested_items if item not in records]
    direct_mapped = 0
    direct_errors: list[str] = []
    for item_id in missing_items:
        record, item_error = fetch_one_via_auction_item(
            auction_id, item_id, token_provider, timeout, retries
        )
        if record:
            records[item_id] = record
            direct_mapped += 1
        elif item_error:
            direct_errors.append(f"{item_id[:8]}: {item_error}")

    LOG.info(
        "auction=%s autoBid_records=%d direct_attempted=%d direct_mapped=%d direct_missing=%d",
        auction_id[:8], len(records) - direct_mapped, len(missing_items),
        direct_mapped, len(missing_items) - direct_mapped,
    )

    # If autoBid failed but direct calls still recovered any items, return the
    # recovered data for persistence; per-item misses will be retried later.
    if last_error and not records:
        if direct_errors:
            last_error = f"{last_error}; direct AuctionItem lookup failed for all requested items; {direct_errors[0]}"
        return records, max(auto_bid_attempts, retries + 1), last_error

    return records, max(auto_bid_attempts, 1), None


def process_auction(
    auction_id: str,
    item_event_ids: dict[str, int],
    token_provider: Any,
    timeout: int,
    retries: int,
) -> tuple[dict[str, dict[str, Any]], int, str | None]:
    """Network-only worker; SQLite writes are left to the main thread."""
    return fetch_all_for_auction(
        auction_id, list(item_event_ids), token_provider, timeout, retries
    )


def persist_auction_result(
    db: sqlite3.Connection,
    auction_id: str,
    item_event_ids: dict[str, int],
    records: dict[str, dict[str, Any]],
    attempts: int,
    error: str | None,
) -> tuple[int, int, int]:
    """Persist a completed auction lookup using the single SQLite writer."""
    requested_items = list(item_event_ids)
    checked_event_id = max(item_event_ids.values(), default=0)
    attempted_at = time.time()

    if error:
        for item_id in requested_items:
            mapper.save_error(db, auction_id, item_id, error, attempts)
        save_watch_state(db, auction_id, attempted_at, checked_event_id, error)
        db.commit()
        LOG.warning(
            "auction=%s lookup failed requested=%d attempts=%d error=%s",
            auction_id[:8], len(requested_items), attempts, error,
        )
        return 0, 0, len(requested_items)

    mapped_requested = 0
    extra_records_cached = 0
    direct_requested = 0
    for item_id, record in records.items():
        # Cache every valid response record, not only target IDs from the
        # initial query snapshot. This includes autoBid bulk and direct AuctionItem mappings.
        mapper.save_ok(db, auction_id, item_id, record, attempts)
        if item_id in item_event_ids:
            mapped_requested += 1
            if record.get("_lookup_source") == "AuctionItem":
                direct_requested += 1
        else:
            extra_records_cached += 1

    missing = 0
    for item_id in requested_items:
        if item_id in records:
            continue
        mapper.save_error(
            db,
            auction_id,
            item_id,
            "item absent from autoBid and AuctionItem returned no valid ExternalAuctionItemId",
            attempts,
        )
        missing += 1

    save_watch_state(db, auction_id, attempted_at, checked_event_id, None)
    db.commit()
    LOG.info(
        "auction=%s requested=%d mapped_requested=%d direct_AuctionItem=%d extra_records_cached=%d missing=%d attempts=%d",
        auction_id[:8], len(requested_items), mapped_requested, direct_requested,
        extra_records_cached, missing, attempts,
    )
    return mapped_requested, extra_records_cached, missing


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Continuously map IAAI terminal-event item IDs to lot numbers "
            "using autoBid bulk results and direct AuctionItem fallback."
        )
    )
    parser.add_argument("--db", default=DEFAULT_DB, help="Live capture SQLite DB (read-only)")
    parser.add_argument("--mapping-db", default=DEFAULT_MAPPING_DB, help="Separate writable mapping/state SQLite DB")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--retries", type=int, default=1)
    parser.add_argument("--poll-seconds", type=float, default=5.0)
    parser.add_argument(
        "--min-auction-interval", type=float, default=60.0,
        help="Minimum seconds between requests for one auction when new events arrive",
    )
    parser.add_argument(
        "--retry-after-seconds", type=float, default=900.0,
        help="Revisit still-unmapped items even if no newer terminal event arrives",
    )
    parser.add_argument("--once", action="store_true", help="Perform one eligible scan and exit")
    parser.add_argument(
        "--force-rescan", action="store_true",
        help="On startup, immediately scan every auction that currently has unmapped terminal-event items, ignoring previous scan intervals once.",
    )
    args = parser.parse_args()

    if args.workers < 1:
        parser.error("--workers must be >= 1")
    if args.poll_seconds < 1:
        parser.error("--poll-seconds must be >= 1")
    if args.min_auction_interval < 1:
        parser.error("--min-auction-interval must be >= 1")
    if args.retry_after_seconds < args.min_auction_interval:
        parser.error("--retry-after-seconds must be >= --min-auction-interval")

    db_path = str(Path(args.db).expanduser())
    if not Path(db_path).is_file():
        parser.error(f"Capture database does not exist: {db_path}")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    mapping_path = str(Path(args.mapping_db).expanduser())
    capture_db = open_capture_readonly(db_path)
    mapping_db = open_watch_db(mapping_path)
    try:
        seed_existing_data(capture_db, mapping_db)
        token_obj = mapper.get_token_object()
        token_provider = mapper.TokenProvider(token_obj.token)
        LOG.info(
            "IAAI live item mapper started | capture_db=%s (read-only) | mapping_db=%s | workers=%d | poll=%.1fs | min-auction-interval=%.1fs | retry-after=%.1fs",
            db_path, mapping_path, args.workers, args.poll_seconds,
            args.min_auction_interval, args.retry_after_seconds,
        )
        force_rescan_pending = bool(args.force_rescan)
        if force_rescan_pending:
            LOG.info("force-rescan enabled: one immediate backfill pass for all currently unmapped terminal-event items")

        while True:
            pending = load_pending_by_auction(capture_db, mapping_db)
            now = time.time()
            jobs = []
            for auction_id, items in pending.items():
                max_event_id = max(items.values(), default=0)
                last_attempt, last_checked = load_watch_state(mapping_db, auction_id)
                min_gap_ok = (now - last_attempt) >= args.min_auction_interval
                has_new_unmapped_event = max_event_id > last_checked
                retry_due = (now - last_attempt) >= args.retry_after_seconds
                if force_rescan_pending or (min_gap_ok and (has_new_unmapped_event or retry_due)):
                    jobs.append((auction_id, items))

            # Consume force-rescan after exactly one scheduling pass.
            force_rescan_pending = False

            if not jobs:
                if args.once:
                    LOG.info("No eligible unmapped auction items to scan.")
                    return 0
                time.sleep(args.poll_seconds)
                continue

            LOG.info(
                "scan pending_auctions=%d pending_items=%d",
                len(jobs), sum(len(items) for _, items in jobs),
            )
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
                future_jobs = {
                    pool.submit(
                        process_auction, auction_id, items,
                        token_provider, args.timeout, args.retries,
                    ): (auction_id, items)
                    for auction_id, items in jobs
                }
                for future in concurrent.futures.as_completed(future_jobs):
                    auction_id, items = future_jobs[future]
                    try:
                        records, attempts, error = future.result()
                    except Exception as exc:
                        # Keep the daemon alive and persist the failure for retry.
                        LOG.exception("unexpected worker error auction=%s: %s", auction_id[:8], exc)
                        records, attempts, error = {}, 1, str(exc)
                    persist_auction_result(
                        mapping_db, auction_id, items, records, attempts, error
                    )

            if args.once:
                return 0
            time.sleep(args.poll_seconds)
    finally:
        mapping_db.close()
        capture_db.close()


if __name__ == "__main__":
    raise SystemExit(main())
