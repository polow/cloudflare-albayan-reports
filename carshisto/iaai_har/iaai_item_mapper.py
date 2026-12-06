#!/usr/bin/env python3
"""Map SignalR internal IAAI item IDs to ExternalAuctionItemId (lot_number).

Reads an existing capture DB with an `events` table and creates/updates:
  auction_items(internal_auction_id, internal_item_id, sequence_number,
                lot_number, site_number, lookup metadata, raw_json)

Auth:
  - IAAI_PORTAL_ACCESS_TOKEN, or
  - the existing iaai_auth.py / mint_or_env_token() when available.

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

log = logging.getLogger("iaai-map")
API_URL = "https://apiportal.auctionnow.iaai.com/api/auction/AuctionItem/"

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
CREATE INDEX IF NOT EXISTS ix_auction_items_lot ON auction_items(lot_number);
CREATE INDEX IF NOT EXISTS ix_auction_items_internal ON auction_items(internal_item_id);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def open_db(path: str) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=30)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=30000")
    db.executescript(SCHEMA)
    return db



def get_token() -> str:
    # Prefer iaai_auth so supplied JWTs can be checked and cookies can
    # be used to acquire a token when no JWT was supplied.
    for path in (
        Path(__file__).resolve().parent,
        Path("/var/www/carshisto/iaai_har"),
    ):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))

    try:
        import iaai_auth  # type: ignore
    except Exception as exc:
        # Only fall back to a raw environment token if the helper
        # cannot be imported.
        token = os.environ.get("IAAI_PORTAL_ACCESS_TOKEN", "").strip()
        if token:
            return token
        raise RuntimeError(
            "Could not import iaai_auth and no "
            "IAAI_PORTAL_ACCESS_TOKEN is set: " + str(exc)
        ) from exc

    try:
        result = iaai_auth.mint_or_env_token()
    except Exception as exc:
        raise RuntimeError(
            "iaai_auth could not obtain a usable portal token: " + str(exc)
        ) from exc

    # New iaai_auth returns PortalToken; also tolerate a plain string.
    token = getattr(result, "token", result)

    if not isinstance(token, str) or not token.strip():
        raise RuntimeError(
            "iaai_auth did not return a valid token string"
        )

    return token.strip()



def build_session(token: str) -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "Accept": "application/json, text/plain, */*",
        "Authorization": f"Bearer {token}",
        "Origin": "https://portal.auctionnow.iaai.com",
        "Referer": "https://portal.auctionnow.iaai.com/",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/154.0.0.0 Safari/537.36"
        ),
    })
    return s


def parse_item_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError(f"expected JSON object, got {type(payload).__name__}")

    lot = payload.get("ExternalAuctionItemId")
    seq = payload.get("SequenceNumber")
    site = payload.get("SiteNumber")

    if site is None:
        attrs = payload.get("Attributes")
        if isinstance(attrs, dict):
            site = attrs.get("SiteNumber")
        elif isinstance(attrs, list):
            for row in attrs:
                if isinstance(row, dict) and str(row.get("Key", "")).lower() == "sitenumber":
                    site = row.get("Value")
                    break

    lot = str(lot).strip() if lot is not None else None
    if not lot:
        raise ValueError("ExternalAuctionItemId missing")

    try:
        seq = int(seq) if seq is not None else None
    except (TypeError, ValueError):
        seq = None

    site = str(site).strip() if site is not None else None
    return {
        "lot_number": lot,
        "sequence_number": seq,
        "site_number": site,
        "raw_json": json.dumps(payload, separators=(",", ":"), ensure_ascii=False),
    }


def fetch_one(session: requests.Session, auction_id: str, item_id: str, timeout: int):
    resp = session.get(
        API_URL,
        params={
            "internalAuctionId": auction_id,
            "internalItemId": item_id,
            "language": "",
            "BidAPI": "false",
        },
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}")
    return parse_item_payload(resp.json())


def load_targets(db: sqlite3.Connection, auction_id: str | None, item_id: str | None, limit: int | None):
    sql = """
        SELECT DISTINCT auction_id, internal_item_id
        FROM events
        WHERE internal_item_id IS NOT NULL AND internal_item_id <> ''
    """
    params: list[Any] = []
    if auction_id:
        sql += " AND auction_id = ?"
        params.append(auction_id)
    if item_id:
        sql += " AND internal_item_id = ?"
        params.append(item_id)
    sql += " ORDER BY auction_id, internal_item_id"
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    return [(str(a), str(i)) for a, i in db.execute(sql, params)]


def save_ok(db, auction_id, item_id, result, attempts):
    now = utc_now()
    row = db.execute(
        "SELECT first_seen_utc FROM auction_items WHERE internal_auction_id=? AND internal_item_id=?",
        (auction_id, item_id),
    ).fetchone()
    first = row[0] if row else now
    db.execute(
        """
        INSERT INTO auction_items(
          internal_auction_id, internal_item_id, sequence_number, lot_number,
          site_number, item_api_status, first_seen_utc, last_seen_utc,
          looked_up_utc, lookup_attempts, lookup_error, raw_json
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(internal_auction_id, internal_item_id) DO UPDATE SET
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
            auction_id, item_id, result["sequence_number"], result["lot_number"],
            result["site_number"], 200, first, now, now, attempts, None, result["raw_json"]
        ),
    )


def save_error(db, auction_id, item_id, error, attempts):
    now = utc_now()
    row = db.execute(
        "SELECT first_seen_utc FROM auction_items WHERE internal_auction_id=? AND internal_item_id=?",
        (auction_id, item_id),
    ).fetchone()
    first = row[0] if row else now
    db.execute(
        """
        INSERT INTO auction_items(
          internal_auction_id, internal_item_id, first_seen_utc, last_seen_utc,
          lookup_attempts, lookup_error
        ) VALUES(?,?,?,?,?,?)
        ON CONFLICT(internal_auction_id, internal_item_id) DO UPDATE SET
          last_seen_utc=excluded.last_seen_utc,
          lookup_attempts=excluded.lookup_attempts,
          lookup_error=excluded.lookup_error
        """,
        (auction_id, item_id, first, now, attempts, error[:500]),
    )


def map_targets(db, session, targets, workers, timeout, retries):
    mapped = {
        (a, i) for a, i in db.execute(
            "SELECT internal_auction_id, internal_item_id FROM auction_items WHERE lot_number IS NOT NULL AND lot_number<>''"
        )
    }
    todo = [x for x in targets if x not in mapped]
    log.info("targets=%d already_mapped=%d to_lookup=%d", len(targets), len(targets)-len(todo), len(todo))
    if not todo:
        return

    def work(pair):
        a, i = pair
        last = ""
        for attempt in range(1, retries + 2):
            try:
                return a, i, attempt, fetch_one(session, a, i, timeout), None
            except Exception as exc:
                last = str(exc)
                if attempt <= retries:
                    time.sleep(min(2 * attempt, 5))
        return a, i, retries + 1, None, last

    ok = fail = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for n, (a, i, attempts, result, err) in enumerate(pool.map(work, todo), 1):
            if result:
                save_ok(db, a, i, result, attempts)
                ok += 1
                log.info("[%d/%d] OK auction=%s item=%s lot=%s seq=%s", n, len(todo), a[:8], i[:8], result["lot_number"], result["sequence_number"])
            else:
                save_error(db, a, i, err or "unknown error", attempts)
                fail += 1
                log.warning("[%d/%d] FAIL auction=%s item=%s: %s", n, len(todo), a[:8], i[:8], err)
            db.commit()
    log.info("DONE mapped=%d failed=%d", ok, fail)


def report(db):
    total = db.execute(
        "SELECT COUNT(*) FROM (SELECT DISTINCT auction_id, internal_item_id FROM events WHERE internal_item_id IS NOT NULL AND internal_item_id<>'')"
    ).fetchone()[0]
    mapped = db.execute("SELECT COUNT(*) FROM auction_items WHERE lot_number IS NOT NULL AND lot_number<>''").fetchone()[0]
    failed = db.execute("SELECT COUNT(*) FROM auction_items WHERE (lot_number IS NULL OR lot_number='') AND lookup_error IS NOT NULL").fetchone()[0]
    print(f"unique event items : {total}")
    print(f"mapped to lot      : {mapped}")
    print(f"failed lookups     : {failed}")
    print("-- sample --")
    for row in db.execute(
        "SELECT internal_auction_id, internal_item_id, sequence_number, lot_number, site_number FROM auction_items WHERE lot_number IS NOT NULL ORDER BY looked_up_utc LIMIT 10"
    ):
        print("|".join("" if x is None else str(x) for x in row))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db", default="iaai_capture_20261009.sqlite3")
    p.add_argument("--auction")
    p.add_argument("--item")
    p.add_argument("--limit", type=int)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--timeout", type=int, default=20)
    p.add_argument("--retries", type=int, default=2)
    p.add_argument("--report-only", action="store_true")
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    if args.workers < 1:
        p.error("--workers must be >= 1")

    db = open_db(args.db)
    if args.report_only:
        report(db)
        return

    token = get_token()
    session = build_session(token)
    targets = load_targets(db, args.auction, args.item, args.limit)
    try:
        map_targets(db, session, targets, args.workers, args.timeout, args.retries)
    finally:
        session.close()
    report(db)


if __name__ == "__main__":
    main()
