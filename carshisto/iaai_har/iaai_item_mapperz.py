from __future__ import annotations

import argparse
import concurrent.futures
import json
import logging
import os
import sqlite3
import sys
import time
import threading
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests


log = logging.getLogger("iaai-map")


API_URL = (
    "https://apiportal.auctionnow.iaai.com/api/autoBid/"
)


PORTAL_ORIGIN = (
    "https://portal.auctionnow.iaai.com"
)


PORTAL_REFERER = (
    "https://portal.auctionnow.iaai.com/"
)


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/154.0.0.0 Safari/537.36"
)


# User requested this to remain constant for now.
SELECTED_ROLES = [
    "583562_873166",
]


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
    PRIMARY KEY (
        internal_auction_id,
        internal_item_id
    )
);

CREATE INDEX IF NOT EXISTS ix_auction_items_lot
ON auction_items(lot_number);

CREATE INDEX IF NOT EXISTS ix_auction_items_internal
ON auction_items(internal_item_id);
"""


class AutoBidError(RuntimeError):
    """Raised when the autoBid API cannot be queried."""


class UnauthorizedError(AutoBidError):
    """Raised when autoBid returns HTTP 401."""


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def open_db(path: str) -> sqlite3.Connection:

    db = sqlite3.connect(
        path,
        timeout=30,
    )

    db.execute(
        "PRAGMA journal_mode=WAL"
    )

    db.execute(
        "PRAGMA busy_timeout=30000"
    )

    db.executescript(SCHEMA)

    return db


def get_token_object():
    """
    Get PortalToken from iaai_auth.

    We deliberately keep the token object instead of only the
    string because it lets us safely refresh after a 401.
    """

    token = os.environ.get(
        "IAAI_PORTAL_ACCESS_TOKEN",
        "",
    ).strip()

    if token:

        for p in (
            Path(__file__).resolve().parent,
            Path("/var/www/carshisto/iaai_har"),
        ):
            if str(p) not in sys.path:
                sys.path.insert(0, str(p))

        try:
            import iaai_auth
        except Exception as exc:
            raise RuntimeError(
                "Could not import iaai_auth.py: "
                f"{exc}"
            ) from exc

        return iaai_auth.mint_portal_token()

    for p in (
        Path(__file__).resolve().parent,
        Path("/var/www/carshisto/iaai_har"),
    ):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))

    try:
        import iaai_auth
    except Exception as exc:
        raise RuntimeError(
            "No IAAI_PORTAL_ACCESS_TOKEN and "
            "iaai_auth.py could not be imported: "
            f"{exc}"
        ) from exc

    return iaai_auth.mint_portal_token()


def build_session(token: str) -> requests.Session:
    """
    Build an API session matching the successful HAR.

    Important:
    The HAR's successful autoBid request contains NO Cookie header.

    We therefore deliberately do NOT load/send cookie.txt here.
    """

    session = requests.Session()

    session.headers.update(
        {
            "Accept": "*/*",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Origin": PORTAL_ORIGIN,
            "Referer": PORTAL_REFERER,
            "User-Agent": USER_AGENT,
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
        }
    )

    return session


def fetch_auto_bid(
    session: requests.Session,
    auction_id: str,
    timeout: int,
) -> list[dict[str, Any]]:

    params = {
        "internalAuctionId": auction_id,
        "selectedRoles": json.dumps(
            SELECTED_ROLES,
            separators=(",", ":"),
        ),
    }

    response = session.get(
        API_URL,
        params=params,
        timeout=timeout,
        allow_redirects=False,
    )

    if response.status_code == 401:
        raise UnauthorizedError(
            f"HTTP 401 Unauthorized "
            f"(auction={auction_id})"
        )

    if response.status_code != 200:

        body = response.text[:500].replace(
            "\n",
            " ",
        )

        raise AutoBidError(
            f"HTTP {response.status_code} "
            f"(auction={auction_id}): {body}"
        )

    try:
        payload = response.json()

    except ValueError as exc:
        raise AutoBidError(
            f"invalid JSON response "
            f"(auction={auction_id})"
        ) from exc

    if not isinstance(payload, list):
        raise AutoBidError(
            f"expected JSON array, got "
            f"{type(payload).__name__} "
            f"(auction={auction_id})"
        )

    return payload


def parse_auto_bid_record(
    payload: dict[str, Any],
) -> dict[str, Any]:

    internal_auction_id = (
        payload.get("InternalAuctionId")
    )

    internal_item_id = (
        payload.get("InternalAuctionItemId")
    )

    lot_number = (
        payload.get("ExternalAuctionItemId")
    )

    external_auction_id = (
        payload.get("ExternalAuctionId")
    )

    current_high_bid = (
        payload.get("CurrentHighBidAmount")
    )

    amount = payload.get("Amount")

    if not internal_item_id:
        raise ValueError(
            "InternalAuctionItemId missing"
        )

    if not lot_number:
        raise ValueError(
            "ExternalAuctionItemId missing"
        )

    if internal_auction_id:
        internal_auction_id = str(
            internal_auction_id
        ).strip()

    internal_item_id = str(
        internal_item_id
    ).strip()

    lot_number = str(
        lot_number
    ).strip()

    if external_auction_id is not None:
        external_auction_id = str(
            external_auction_id
        ).strip()

    return {
        "internal_auction_id": internal_auction_id,
        "internal_item_id": internal_item_id,
        "lot_number": lot_number,
        "external_auction_id": external_auction_id,
        "current_high_bid_amount": current_high_bid,
        "amount": amount,
        "raw_json": json.dumps(
            payload,
            separators=(",", ":"),
            ensure_ascii=False,
        ),
    }


def load_targets(
    db: sqlite3.Connection,
    auction_id: str | None,
    item_id: str | None,
    limit: int | None,
):
    sql = """
        SELECT DISTINCT
            auction_id,
            internal_item_id
        FROM events
        WHERE
            internal_item_id IS NOT NULL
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


def load_already_mapped(
    db: sqlite3.Connection,
):
    return {
        (
            str(auction),
            str(item),
        )
        for auction, item in db.execute(
            """
            SELECT
                internal_auction_id,
                internal_item_id
            FROM auction_items
            WHERE
                lot_number IS NOT NULL
                AND lot_number <> ''
            """
        )
    }


def save_ok(
    db: sqlite3.Connection,
    auction_id: str,
    item_id: str,
    result: dict[str, Any],
    attempts: int,
):

    now = utc_now()

    row = db.execute(
        """
        SELECT first_seen_utc
        FROM auction_items
        WHERE
            internal_auction_id=?
            AND internal_item_id=?
        """,
        (
            auction_id,
            item_id,
        ),
    ).fetchone()

    first_seen = (
        row[0]
        if row
        else now
    )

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
        VALUES(
            ?,?,?,?,?,?,?,?,?,?,?,?
        )

        ON CONFLICT(
            internal_auction_id,
            internal_item_id
        )
        DO UPDATE SET
            lot_number=excluded.lot_number,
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
            None,
            result["lot_number"],
            None,
            200,
            first_seen,
            now,
            now,
            attempts,
            None,
            result["raw_json"],
        ),
    )


def save_error(
    db: sqlite3.Connection,
    auction_id: str,
    item_id: str,
    error: str,
    attempts: int,
):

    now = utc_now()

    row = db.execute(
        """
        SELECT first_seen_utc
        FROM auction_items
        WHERE
            internal_auction_id=?
            AND internal_item_id=?
        """,
        (
            auction_id,
            item_id,
        ),
    ).fetchone()

    first_seen = (
        row[0]
        if row
        else now
    )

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


def group_targets_by_auction(
    targets,
):
    grouped = defaultdict(list)

    for auction_id, item_id in targets:
        grouped[auction_id].append(item_id)

    return dict(grouped)


class TokenProvider:
    """Thread-safe shared portal token with refresh-on-401."""

    def __init__(self, token: str):
        self._token = token
        self._lock = threading.Lock()

    def get(self) -> str:
        with self._lock:
            return self._token

    def refresh_if_current(self, rejected_token: str) -> str:
        # Only one worker refreshes a given rejected token.
        # Other workers reuse its replacement.
        with self._lock:
            if self._token != rejected_token:
                return self._token

            import iaai_auth

            fresh = iaai_auth.mint_portal_token(timeout=20.0)
            self._token = fresh.token
            return self._token


def process_auction(
    auction_id: str,
    requested_items: list[str],
    token_provider: TokenProvider,
    timeout: int,
    retries: int,
):
    """
    One autoBid request for one auction.

    Returns:

        auction_id,
        requested_items,
        mapped_records,
        attempts,
        error
    """

    last_error = None

    for attempt in range(
        1,
        retries + 2,
    ):

        token_used = token_provider.get()
        session = build_session(token_used)

        try:

            payload = fetch_auto_bid(
                session,
                auction_id,
                timeout,
            )

            mapped = {}

            for raw in payload:

                if not isinstance(raw, dict):
                    continue

                try:
                    record = parse_auto_bid_record(
                        raw
                    )
                except ValueError:
                    continue

                item_id = (
                    record["internal_item_id"]
                )

                # Make sure the response belongs
                # to this auction.
                response_auction = (
                    record["internal_auction_id"]
                )

                if response_auction:
                    if response_auction != auction_id:
                        continue

                if item_id in requested_items:
                    mapped[item_id] = record

            return (
                auction_id,
                requested_items,
                mapped,
                attempt,
                None,
            )

        except UnauthorizedError as exc:

            last_error = str(exc)

            if attempt <= retries:
                try:
                    token_provider.refresh_if_current(token_used)
                except Exception as refresh_exc:
                    return (
                        auction_id,
                        requested_items,
                        {},
                        attempt,
                        (
                            f"{last_error}; token refresh failed: "
                            f"{refresh_exc}"
                        ),
                    )

                time.sleep(min(2 * attempt, 5))
                continue

            return (
                auction_id,
                requested_items,
                {},
                attempt,
                last_error,
            )

        except Exception as exc:

            last_error = str(exc)

            if attempt <= retries:
                time.sleep(
                    min(2 * attempt, 5)
                )
                continue

            return (
                auction_id,
                requested_items,
                {},
                attempt,
                last_error,
            )

        finally:
            session.close()

    return (
        auction_id,
        requested_items,
        {},
        retries + 1,
        last_error or "unknown error",
    )


def map_targets(
    db: sqlite3.Connection,
    targets,
    workers: int,
    timeout: int,
    retries: int,
    token_provider: TokenProvider,
):

    already_mapped = load_already_mapped(
        db
    )

    todo = [
        pair
        for pair in targets
        if pair not in already_mapped
    ]

    log.info(
        "targets=%d already_mapped=%d to_lookup=%d",
        len(targets),
        len(targets) - len(todo),
        len(todo),
    )

    if not todo:
        return

    grouped = group_targets_by_auction(
        todo
    )

    log.info(
        "unique auctions to lookup=%d",
        len(grouped),
    )

    log.info(
        "autoBid strategy: "
        "1 request per auction"
    )

    log.info(
        "selectedRoles=%s",
        json.dumps(
            SELECTED_ROLES,
            separators=(",", ":"),
        ),
    )

    mapped_count = 0
    failed_items = 0
    missing_items = 0

    jobs = [
        (
            auction_id,
            item_ids,
        )
        for auction_id, item_ids
        in grouped.items()
    ]

    def worker(job):
        auction_id, item_ids = job

        return process_auction(
            auction_id,
            item_ids,
            token_provider,
            timeout,
            retries,
        )

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=workers
    ) as pool:

        futures = [
            pool.submit(
                worker,
                job,
            )
            for job in jobs
        ]

        for n, future in enumerate(
            concurrent.futures.as_completed(
                futures
            ),
            1,
        ):

            (
                auction_id,
                requested_items,
                records,
                attempts,
                error,
            ) = future.result()

            if error:

                log.warning(
                    "[%d/%d] FAIL auction=%s "
                    "items=%d: %s",
                    n,
                    len(jobs),
                    auction_id[:8],
                    len(requested_items),
                    error,
                )

                for item_id in requested_items:
                    save_error(
                        db,
                        auction_id,
                        item_id,
                        error,
                        attempts,
                    )

                    failed_items += 1

                db.commit()
                continue

            auction_mapped = 0

            for item_id in requested_items:

                result = records.get(item_id)

                if result:

                    save_ok(
                        db,
                        auction_id,
                        item_id,
                        result,
                        attempts,
                    )

                    mapped_count += 1
                    auction_mapped += 1

                    log.info(
                        "[%d/%d] OK auction=%s "
                        "item=%s lot=%s",
                        n,
                        len(jobs),
                        auction_id[:8],
                        item_id[:8],
                        result["lot_number"],
                    )

                else:

                    error_text = (
                        "autoBid returned auction "
                        "successfully but item was "
                        "not present in response"
                    )

                    save_error(
                        db,
                        auction_id,
                        item_id,
                        error_text,
                        attempts,
                    )

                    missing_items += 1

                    log.warning(
                        "[%d/%d] MISSING "
                        "auction=%s item=%s",
                        n,
                        len(jobs),
                        auction_id[:8],
                        item_id[:8],
                    )

            db.commit()

            log.info(
                "auction=%s response mapped=%d/%d",
                auction_id[:8],
                auction_mapped,
                len(requested_items),
            )

    log.info(
        "DONE mapped=%d failed_items=%d "
        "missing_items=%d",
        mapped_count,
        failed_items,
        missing_items,
    )



def report(db: sqlite3.Connection):
    """Report mapping totals and show actual failed items."""

    total = db.execute("""
        SELECT COUNT(*)
        FROM (
            SELECT DISTINCT auction_id, internal_item_id
            FROM events
            WHERE internal_item_id IS NOT NULL
              AND internal_item_id <> ''
        )
    """).fetchone()[0]

    mapped = db.execute("""
        SELECT COUNT(*)
        FROM auction_items
        WHERE lot_number IS NOT NULL
          AND lot_number <> ''
    """).fetchone()[0]

    failed = db.execute("""
        SELECT COUNT(*)
        FROM auction_items
        WHERE (lot_number IS NULL OR lot_number = '')
          AND lookup_error IS NOT NULL
    """).fetchone()[0]

    unmapped = db.execute("""
        SELECT COUNT(*)
        FROM (
            SELECT DISTINCT e.auction_id, e.internal_item_id
            FROM events e
            LEFT JOIN auction_items a
              ON a.internal_auction_id = e.auction_id
             AND a.internal_item_id = e.internal_item_id
            WHERE e.internal_item_id IS NOT NULL
              AND e.internal_item_id <> ''
              AND (a.lot_number IS NULL OR a.lot_number = '')
        )
    """).fetchone()[0]

    print()
    print(f"unique event items : {total}")
    print(f"mapped DB records  : {mapped}")
    print(f"failed lookups     : {failed}")
    print(f"unmapped events    : {unmapped}")

    print("\n-- failures grouped by error --")

    for error, count in db.execute("""
        SELECT lookup_error, COUNT(*)
        FROM auction_items
        WHERE (lot_number IS NULL OR lot_number = '')
          AND lookup_error IS NOT NULL
        GROUP BY lookup_error
        ORDER BY COUNT(*) DESC
    """):
        print(f"{count:5} | {error}")

    print("\n-- sample unmapped items --")

    rows = db.execute("""
        SELECT
            e.auction_id,
            e.internal_item_id,
            a.lookup_attempts,
            a.lookup_error,
            a.last_seen_utc
        FROM (
            SELECT DISTINCT auction_id, internal_item_id
            FROM events
            WHERE internal_item_id IS NOT NULL
              AND internal_item_id <> ''
        ) e
        LEFT JOIN auction_items a
          ON a.internal_auction_id = e.auction_id
         AND a.internal_item_id = e.internal_item_id
        WHERE a.lot_number IS NULL OR a.lot_number = ''
        ORDER BY e.auction_id, e.internal_item_id
        LIMIT 25
    """).fetchall()

    for auction, item, attempts, error, last_seen in rows:
        print(
            f"auction={auction}"
            f" | item={item}"
            f" | attempts={attempts or 0}"
            f" | error={error or 'NOT ATTEMPTED'}"
            f" | last_seen={last_seen or '-'}"
        )



def export_json(db: sqlite3.Connection, path: str) -> int:
    """Export safe item-to-lot mappings without raw API payloads."""
    rows = db.execute("""
        SELECT internal_auction_id, internal_item_id, sequence_number,
               lot_number, site_number, item_api_status, first_seen_utc,
               last_seen_utc, looked_up_utc
        FROM auction_items
        WHERE lot_number IS NOT NULL AND lot_number <> ''
        ORDER BY internal_auction_id, sequence_number, internal_item_id
    """).fetchall()

    auctions = defaultdict(list)
    for row in rows:
        (auction_id, item_id, sequence_number, lot_number, site_number,
         api_status, first_seen, last_seen, looked_up) = row
        auctions[str(auction_id)].append({
            "internal_item_id": str(item_id),
            "sequence_number": sequence_number,
            "lot_number": str(lot_number),
            "site_number": None if site_number is None else str(site_number),
            "item_api_status": api_status,
            "first_seen_utc": first_seen,
            "last_seen_utc": last_seen,
            "looked_up_utc": looked_up,
        })

    document = {
        "generated_utc": utc_now(),
        "total_mappings": len(rows),
        "total_auctions": len(auctions),
        "auctions": auctions,
    }
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    log.info("JSON exported: %s (%d mappings, %d auctions)", output, len(rows), len(auctions))
    return len(rows)


def main():

    parser = argparse.ArgumentParser(
        description=(
            "Map IAAI SignalR item IDs "
            "to lot numbers using autoBid."
        )
    )

    parser.add_argument(
        "--db",
        default="iaai_capture_20261012.sqlite3",
    )

    parser.add_argument(
        "--auction",
        help="Only process this internal auction ID.",
    )

    parser.add_argument(
        "--item",
        help="Only process this internal item ID.",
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
        default=30,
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

    parser.add_argument(
        "--json",
        default="iaai_item_mapping.json",
        help="Write mapping results to this JSON file.",
    )

    args = parser.parse_args()

    if args.workers < 1:
        parser.error(
            "--workers must be >= 1"
        )

    if args.limit is not None and args.limit < 1:
        parser.error(
            "--limit must be >= 1"
        )

    logging.basicConfig(
        level=logging.INFO,
        format=(
            "%(asctime)s "
            "%(levelname)s "
            "%(message)s"
        ),
        datefmt="%H:%M:%S",
    )

    db = open_db(args.db)

    try:

        if args.report_only:
            report(db)
            export_json(db, args.json)
            return

        # -------------------------------------------------
        # Token
        # -------------------------------------------------

        token_obj = get_token_object()

        log.info(
            "portal token acquired"
        )

        if token_obj.seconds_remaining is not None:
            log.info(
                "token seconds remaining=%s",
                token_obj.seconds_remaining,
            )

        if token_obj.claim_names:
            log.info(
                "token claim names=%s",
                ",".join(
                    token_obj.claim_names
                ),
            )

        # -------------------------------------------------
        # Targets
        # -------------------------------------------------

        targets = load_targets(
            db,
            args.auction,
            args.item,
            args.limit,
        )

        # -------------------------------------------------
        # Mapping
        # -------------------------------------------------

        token_provider = TokenProvider(token_obj.token)

        map_targets(
            db=db,
            targets=targets,
            workers=args.workers,
            timeout=args.timeout,
            retries=args.retries,
            token_provider=token_provider,
        )

        # -------------------------------------------------
        # Report + JSON export
        # -------------------------------------------------

        report(db)
        export_json(db, args.json)

    finally:
        db.close()


if __name__ == "__main__":
    main()