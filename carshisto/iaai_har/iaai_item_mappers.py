
"""
Map IAAI AuctionNow internal item IDs to ExternalAuctionItemId (lot_number).

This version uses the AuctionNow autoBid endpoint.

Instead of making one request per internal item:

    /api/auction/AuctionItem/
        ?internalAuctionId=...
        &internalItemId=...

we make ONE request per auction:

    /api/autoBid/
        ?internalAuctionId=...
        &selectedRoles=["583562_873166"]

The autoBid response contains many items:

    {
        "InternalAuctionId": "...",
        "InternalAuctionItemId": "...",
        "ExternalAuctionItemId": "46108771",
        ...
    }

Therefore:

    internalAuctionId
    + internalItemId
            |
            v
       ExternalAuctionItemId
            |
            v
        lot_number

Tokens are never printed or stored.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import logging
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests


# ============================================================================
# CONFIG
# ============================================================================

log = logging.getLogger("iaai-map")

AUTO_BID_URL = (
    "https://apiportal.auctionnow.iaai.com/api/autoBid/"
)

PORTAL_ORIGIN = "https://portal.auctionnow.iaai.com"

# Keep this constant for now, as requested.
SELECTED_ROLES = ["583562_873166"]

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/154.0.0.0 Safari/537.36"
)


# ============================================================================
# DATABASE
# ============================================================================

SCHEMA = """
CREATE TABLE IF NOT EXISTS auction_items (
    internal_auction_id TEXT NOT NULL,
    internal_item_id TEXT NOT NULL,
    sequence_number INTEGER,
    lot_number TEXT,
    site_number TEXT,
    item_api_status INTEGER,
    first_seen_utc TEXT NOT NULL,
    last_seen_utc TEXT NOT NULL,
    looked_up_utc TEXT,
    lookup_attempts INTEGER NOT NULL DEFAULT 0,
    lookup_error TEXT,
    raw_json TEXT,
    PRIMARY KEY (internal_auction_id, internal_item_id)
);

CREATE INDEX IF NOT EXISTS ix_auction_items_lot
ON auction_items(lot_number);

CREATE INDEX IF NOT EXISTS ix_auction_items_internal
ON auction_items(internal_item_id);
"""


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def open_db(path: str) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=30)

    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=30000")

    db.executescript(SCHEMA)

    return db


# ============================================================================
# AUTH
# ============================================================================

def get_token() -> str:
    """
    Get an existing token from the environment.

    Otherwise use iaai_auth.py to mint a fresh portal token.
    """

    token = os.environ.get(
        "IAAI_PORTAL_ACCESS_TOKEN",
        "",
    ).strip()

    if token:
        return token

    # Look next to this script first.
    for p in (
        Path(__file__).resolve().parent,
        Path("/var/www/carshisto/iaai_har"),
    ):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))

    try:
        import iaai_auth  # type: ignore
    except Exception as exc:
        raise RuntimeError(
            "No IAAI_PORTAL_ACCESS_TOKEN and iaai_auth.py "
            f"could not be imported: {exc}"
        ) from exc

    token = iaai_auth.mint_or_env_token()

    if not token:
        raise RuntimeError(
            "iaai_auth.mint_or_env_token() returned no token"
        )

    return token


def build_session(token: str) -> requests.Session:
    """
    Build the HTTP session used against apiportal.auctionnow.iaai.com.
    """

    session = requests.Session()

    session.headers.update(
        {
            "Accept": "application/json, text/plain, */*",
            "Authorization": f"Bearer {token}",
            "Origin": PORTAL_ORIGIN,
            "Referer": PORTAL_ORIGIN + "/",
            "User-Agent": os.environ.get(
                "IAAI_USER_AGENT",
                DEFAULT_USER_AGENT,
            ),
        }
    )

    return session


# ============================================================================
# AUTO BID
# ============================================================================

def fetch_auction(
    session: requests.Session,
    auction_id: str,
    timeout: int,
) -> list[dict[str, Any]]:
    """
    Fetch the complete autoBid list for one auction.

    Example:

        GET /api/autoBid/
            ?internalAuctionId=...
            &selectedRoles=["583562_873166"]

    Returns a list of dictionaries.
    """

    params = {
        "internalAuctionId": auction_id,

        # requests will URL-encode this correctly.
        #
        # Result is equivalent to:
        #
        # selectedRoles=["583562_873166"]
        #
        "selectedRoles": json.dumps(
            SELECTED_ROLES,
            separators=(",", ":"),
        ),
    }

    response = session.get(
        AUTO_BID_URL,
        params=params,
        timeout=timeout,
    )

    if response.status_code == 401:
        raise RuntimeError(
            "HTTP 401 Unauthorized "
            f"(auction={auction_id})"
        )

    if response.status_code != 200:
        body = response.text[:300].replace("\n", " ")

        raise RuntimeError(
            f"HTTP {response.status_code} "
            f"(auction={auction_id}) "
            f"body={body!r}"
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError(
            f"autoBid returned non-JSON "
            f"(auction={auction_id})"
        ) from exc

    if not isinstance(payload, list):
        raise RuntimeError(
            f"autoBid returned {type(payload).__name__}, "
            f"expected list "
            f"(auction={auction_id})"
        )

    return [
        row
        for row in payload
        if isinstance(row, dict)
    ]


# ============================================================================
# PARSING
# ============================================================================

def parse_auto_bid_row(
    row: dict[str, Any],
) -> dict[str, Any] | None:
    """
    Extract the useful mapping from one autoBid row.
    """

    internal_auction_id = row.get(
        "InternalAuctionId"
    )

    internal_item_id = row.get(
        "InternalAuctionItemId"
    )

    external_item_id = row.get(
        "ExternalAuctionItemId"
    )

    if internal_auction_id is None:
        return None

    if internal_item_id is None:
        return None

    if external_item_id is None:
        return None

    internal_auction_id = str(
        internal_auction_id
    ).strip()

    internal_item_id = str(
        internal_item_id
    ).strip()

    external_item_id = str(
        external_item_id
    ).strip()

    if not internal_auction_id:
        return None

    if not internal_item_id:
        return None

    if not external_item_id:
        return None

    return {
        "internal_auction_id": internal_auction_id,
        "internal_item_id": internal_item_id,
        "lot_number": external_item_id,
        "sequence_number": None,
        "site_number": None,
        "raw_json": json.dumps(
            row,
            separators=(",", ":"),
            ensure_ascii=False,
        ),
    }


# ============================================================================
# DATABASE SAVE
# ============================================================================

def save_mapping(
    db: sqlite3.Connection,
    mapping: dict[str, Any],
    attempts: int,
) -> None:
    """
    Save one internal item -> lot mapping.
    """

    auction_id = mapping["internal_auction_id"]
    item_id = mapping["internal_item_id"]

    now = utc_now()

    existing = db.execute(
        """
        SELECT first_seen_utc
        FROM auction_items
        WHERE internal_auction_id=?
          AND internal_item_id=?
        """,
        (
            auction_id,
            item_id,
        ),
    ).fetchone()

    first_seen = existing[0] if existing else now

    db.execute(
        """
        INSERT INTO auction_items(
            internal_auction_id,
            internal_item_id,
            sequence_number,
            lot_number,
            site_number,
            item_api_status,
            first_seen_utc,
            last_seen_utc,
            looked_up_utc,
            lookup_attempts,
            lookup_error,
            raw_json
        )
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?)

        ON CONFLICT(
            internal_auction_id,
            internal_item_id
        )
        DO UPDATE SET
            sequence_number=excluded.sequence_number,
            lot_number=excluded.lot_number,
            site_number=excluded.site_number,
            item_api_status=excluded.item_api_status,
            last_seen_utc=excluded.last_seen_utc,
            looked_up_utc=excluded.looked_up_utc,
            lookup_attempts=excluded.lookup_attempts,
            lookup_error=excluded.lookup_error,
            raw_json=excluded.raw_json
        """,
        (
            auction_id,
            item_id,
            mapping["sequence_number"],
            mapping["lot_number"],
            mapping["site_number"],
            200,
            first_seen,
            now,
            now,
            attempts,
            None,
            mapping["raw_json"],
        ),
    )


def save_error(
    db: sqlite3.Connection,
    auction_id: str,
    item_id: str,
    error: str,
    attempts: int,
) -> None:
    """
    Save an error for a specific item.
    """

    now = utc_now()

    existing = db.execute(
        """
        SELECT first_seen_utc
        FROM auction_items
        WHERE internal_auction_id=?
          AND internal_item_id=?
        """,
        (
            auction_id,
            item_id,
        ),
    ).fetchone()

    first_seen = existing[0] if existing else now

    db.execute(
        """
        INSERT INTO auction_items(
            internal_auction_id,
            internal_item_id,
            first_seen_utc,
            last_seen_utc,
            lookup_attempts,
            lookup_error
        )
        VALUES(?,?,?,?,?,?)

        ON CONFLICT(
            internal_auction_id,
            internal_item_id
        )
        DO UPDATE SET
            last_seen_utc=excluded.last_seen_utc,
            lookup_attempts=excluded.lookup_attempts,
            lookup_error=excluded.lookup_error
        """,
        (
            auction_id,
            item_id,
            first_seen,
            now,
            attempts,
            error[:500],
        ),
    )


# ============================================================================
# LOAD TARGETS
# ============================================================================

def load_targets(
    db: sqlite3.Connection,
    auction_id: str | None,
    item_id: str | None,
    limit: int | None,
) -> list[tuple[str, str]]:
    """
    Load distinct internal auction/item pairs from events.
    """

    sql = """
        SELECT DISTINCT
            auction_id,
            internal_item_id
        FROM events
        WHERE internal_item_id IS NOT NULL
          AND internal_item_id <> ''
    """

    params: list[Any] = []

    if auction_id:
        sql += " AND auction_id = ?"
        params.append(auction_id)

    if item_id:
        sql += " AND internal_item_id = ?"
        params.append(item_id)

    sql += """
        ORDER BY
            auction_id,
            internal_item_id
    """

    if limit:
        sql += " LIMIT ?"
        params.append(limit)

    return [
        (str(a), str(i))
        for a, i in db.execute(sql, params)
    ]


# ============================================================================
# AUCTION GROUPING
# ============================================================================

def group_by_auction(
    targets: list[tuple[str, str]],
) -> dict[str, set[str]]:
    """
    Convert:

        [
            (auctionA, item1),
            (auctionA, item2),
            (auctionB, item3),
        ]

    into:

        {
            auctionA: {item1, item2},
            auctionB: {item3},
        }
    """

    grouped: dict[str, set[str]] = {}

    for auction_id, item_id in targets:
        grouped.setdefault(
            auction_id,
            set(),
        ).add(item_id)

    return grouped


# ============================================================================
# PROCESS ONE AUCTION
# ============================================================================

def process_auction(
    session: requests.Session,
    auction_id: str,
    wanted_items: set[str],
    timeout: int,
    retries: int,
) -> dict[str, Any]:
    """
    Fetch one auction and return mappings for the requested items.
    """

    last_error = ""

    for attempt in range(1, retries + 2):
        try:
            rows = fetch_auction(
                session,
                auction_id,
                timeout,
            )

            mappings: list[dict[str, Any]] = []

            for row in rows:
                mapping = parse_auto_bid_row(row)

                if not mapping:
                    continue

                # Make sure the response belongs to this auction.
                if (
                    mapping["internal_auction_id"]
                    != auction_id
                ):
                    continue

                # Only keep items that exist in our capture.
                if (
                    mapping["internal_item_id"]
                    not in wanted_items
                ):
                    continue

                mappings.append(mapping)

            return {
                "auction_id": auction_id,
                "attempts": attempt,
                "rows": len(rows),
                "mappings": mappings,
                "error": None,
            }

        except Exception as exc:
            last_error = str(exc)

            if attempt <= retries:
                sleep_seconds = min(
                    2 * attempt,
                    5,
                )

                log.warning(
                    "auction=%s failed attempt %d/%d: %s; "
                    "retrying in %ss",
                    auction_id[:8],
                    attempt,
                    retries + 1,
                    last_error,
                    sleep_seconds,
                )

                time.sleep(sleep_seconds)

    return {
        "auction_id": auction_id,
        "attempts": retries + 1,
        "rows": 0,
        "mappings": [],
        "error": last_error,
    }


# ============================================================================
# MAIN MAPPING
# ============================================================================

def map_targets(
    db: sqlite3.Connection,
    session: requests.Session,
    targets: list[tuple[str, str]],
    workers: int,
    timeout: int,
    retries: int,
) -> None:

    # Already mapped items.
    mapped = {
        (str(a), str(i))
        for a, i in db.execute(
            """
            SELECT
                internal_auction_id,
                internal_item_id
            FROM auction_items
            WHERE lot_number IS NOT NULL
              AND lot_number <> ''
            """
        )
    }

    todo = [
        pair
        for pair in targets
        if pair not in mapped
    ]

    log.info(
        "targets=%d already_mapped=%d to_lookup=%d",
        len(targets),
        len(targets) - len(todo),
        len(todo),
    )

    if not todo:
        return

    grouped = group_by_auction(todo)

    log.info(
        "unique auctions to lookup=%d",
        len(grouped),
    )

    # ------------------------------------------------------------
    # Show a useful estimate.
    # ------------------------------------------------------------

    log.info(
        "autoBid strategy: 1 request per auction"
    )

    log.info(
        "selectedRoles=%s",
        json.dumps(SELECTED_ROLES),
    )

    ok = 0
    fail = 0
    missing = 0

    # ------------------------------------------------------------
    # Each worker uses its own Session.
    #
    # requests.Session is not something I want to share between
    # multiple worker threads.
    # ------------------------------------------------------------

    def worker(
        auction_id: str,
        wanted_items: set[str],
    ):
        # Reuse the token from the supplied session.
        #
        # Copy headers into a worker-local session.
        worker_session = requests.Session()
        worker_session.headers.update(
            session.headers
        )

        try:
            return process_auction(
                worker_session,
                auction_id,
                wanted_items,
                timeout,
                retries,
            )
        finally:
            worker_session.close()

    auctions = list(grouped.items())

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=workers
    ) as pool:

        futures = {
            pool.submit(
                worker,
                auction_id,
                wanted_items,
            ): (
                auction_id,
                wanted_items,
            )
            for auction_id, wanted_items in auctions
        }

        completed = 0

        for future in concurrent.futures.as_completed(
            futures
        ):
            auction_id, wanted_items = futures[future]

            completed += 1

            try:
                result = future.result()
            except Exception as exc:
                result = {
                    "auction_id": auction_id,
                    "attempts": retries + 1,
                    "rows": 0,
                    "mappings": [],
                    "error": str(exc),
                }

            error = result["error"]
            rows = result["rows"]
            mappings = result["mappings"]
            attempts = result["attempts"]

            if error:
                fail += len(wanted_items)

                log.warning(
                    "[%d/%d] FAIL auction=%s "
                    "items=%d: %s",
                    completed,
                    len(auctions),
                    auction_id[:8],
                    len(wanted_items),
                    error,
                )

                # Record an error for each requested item.
                for item_id in wanted_items:
                    save_error(
                        db,
                        auction_id,
                        item_id,
                        error,
                        attempts,
                    )

                db.commit()
                continue

            # ----------------------------------------------------
            # Save successful mappings.
            # ----------------------------------------------------

            found_items: set[str] = set()

            for mapping in mappings:
                item_id = mapping[
                    "internal_item_id"
                ]

                found_items.add(item_id)

                save_mapping(
                    db,
                    mapping,
                    attempts,
                )

                ok += 1

                log.info(
                    "[%d/%d] OK auction=%s "
                    "item=%s lot=%s",
                    completed,
                    len(auctions),
                    auction_id[:8],
                    item_id[:8],
                    mapping["lot_number"],
                )

            # ----------------------------------------------------
            # Items that were requested but weren't in autoBid.
            # ----------------------------------------------------

            not_found = (
                wanted_items - found_items
            )

            for item_id in not_found:
                missing += 1

                save_error(
                    db,
                    auction_id,
                    item_id,
                    (
                        "internal item not returned "
                        f"by autoBid; auction returned {rows} rows"
                    ),
                    attempts,
                )

            if not_found:
                log.warning(
                    "[%d/%d] auction=%s "
                    "autoBid_rows=%d mapped=%d missing=%d",
                    completed,
                    len(auctions),
                    auction_id[:8],
                    rows,
                    len(found_items),
                    len(not_found),
                )
            else:
                log.info(
                    "[%d/%d] auction=%s "
                    "autoBid_rows=%d mapped=%d",
                    completed,
                    len(auctions),
                    auction_id[:8],
                    rows,
                    len(found_items),
                )

            db.commit()

    log.info(
        "DONE mapped=%d failed_auctions=%d "
        "missing_items=%d",
        ok,
        fail,
        missing,
    )


# ============================================================================
# REPORT
# ============================================================================

def report(
    db: sqlite3.Connection,
) -> None:

    total = db.execute(
        """
        SELECT COUNT(*)
        FROM (
            SELECT DISTINCT
                auction_id,
                internal_item_id
            FROM events
            WHERE internal_item_id IS NOT NULL
              AND internal_item_id <> ''
        )
        """
    ).fetchone()[0]

    mapped = db.execute(
        """
        SELECT COUNT(*)
        FROM auction_items
        WHERE lot_number IS NOT NULL
          AND lot_number <> ''
        """
    ).fetchone()[0]

    failed = db.execute(
        """
        SELECT COUNT(*)
        FROM auction_items
        WHERE (
            lot_number IS NULL
            OR lot_number = ''
        )
        AND lookup_error IS NOT NULL
        """
    ).fetchone()[0]

    print()
    print(f"unique event items : {total}")
    print(f"mapped to lot      : {mapped}")
    print(f"failed lookups     : {failed}")
    print("-- sample --")

    for row in db.execute(
        """
        SELECT
            internal_auction_id,
            internal_item_id,
            sequence_number,
            lot_number,
            site_number
        FROM auction_items
        WHERE lot_number IS NOT NULL
        ORDER BY looked_up_utc
        LIMIT 10
        """
    ):
        print(
            "|".join(
                "" if x is None else str(x)
                for x in row
            )
        )


# ============================================================================
# CLI
# ============================================================================

def main() -> None:

    parser = argparse.ArgumentParser(
        description=(
            "Map IAAI AuctionNow internal items "
            "to lot numbers using autoBid."
        )
    )

    parser.add_argument(
        "--db",
        default="iaai_capture_20261009.sqlite3",
    )

    parser.add_argument(
        "--auction",
        help="Only process one internal auction ID.",
    )

    parser.add_argument(
        "--item",
        help="Only process one internal item ID.",
    )

    parser.add_argument(
        "--limit",
        type=int,
        help="Limit number of event items loaded.",
    )

    parser.add_argument(
        "--workers",
        type=int,
        default=4,
    )

    parser.add_argument(
        "--timeout",
        type=int,
        default=20,
    )

    parser.add_argument(
        "--retries",
        type=int,
        default=2,
    )

    parser.add_argument(
        "--report-only",
        action="store_true",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    if args.workers < 1:
        parser.error(
            "--workers must be >= 1"
        )

    db = open_db(args.db)

    try:

        if args.report_only:
            report(db)
            return

        # ------------------------------------------------------------
        # Authentication
        # ------------------------------------------------------------

        token = get_token()

        log.info(
            "portal token acquired"
        )

        # ------------------------------------------------------------
        # Load captured event items.
        # ------------------------------------------------------------

        targets = load_targets(
            db,
            args.auction,
            args.item,
            args.limit,
        )

        # ------------------------------------------------------------
        # Build HTTP session.
        # ------------------------------------------------------------

        session = build_session(token)

        try:
            map_targets(
                db,
                session,
                targets,
                args.workers,
                args.timeout,
                args.retries,
            )
        finally:
            session.close()

        report(db)

    finally:
        db.close()


if __name__ == "__main__":
    main()
