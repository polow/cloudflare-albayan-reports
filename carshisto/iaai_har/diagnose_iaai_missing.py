#!/usr/bin/env python3

import json
import sys
import sqlite3
from pathlib import Path
from collections import Counter

BASE = Path(__file__).resolve().parent
DB_PATH = BASE / "iaai_capture_20261009.sqlite3"

if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import iaai_item_mapperz as mapper


def main():
    auction_id = (
        "0df0f31a-b92d-43d7-ae04-db30290d9348"
    )

    db = sqlite3.connect(DB_PATH)

    rows = db.execute(
        """
        SELECT internal_item_id, lot_number, lookup_error
        FROM auction_items
        WHERE internal_auction_id = ?
        """,
        (auction_id,),
    ).fetchall()

    missing = {
        item_id
        for item_id, lot, error in rows
        if not lot
    }

    print("Auction:", auction_id)
    print("Items in database:", len(rows))
    print("Missing IDs:", len(missing))

    for item_id in sorted(missing):
        print("  ", item_id)

    token_obj = mapper.get_token_object()
    token = token_obj.token

    print(
        "Token seconds remaining:",
        token_obj.seconds_remaining,
    )
    session = mapper.build_session(token)

    try:
        payload = mapper.fetch_auto_bid(
            session,
            auction_id,
            30,
        )
    finally:
        session.close()

    print("\nAutoBid response records:", len(payload))

    raw_ids = set()
    parse_errors = Counter()
    auction_ids = Counter()
    matching_raw = []

    for record in payload:
        if not isinstance(record, dict):
            parse_errors["not a JSON object"] += 1
            continue

        raw_id = record.get("InternalAuctionItemId")
        if raw_id is not None:
            raw_ids.add(str(raw_id).strip())

        response_auction = record.get("InternalAuctionId")
        if response_auction is not None:
            auction_ids[str(response_auction).strip()] += 1

        try:
            parsed = mapper.parse_auto_bid_record(record)
        except ValueError as exc:
            parse_errors[str(exc)] += 1
            continue

        if parsed["internal_item_id"] in missing:
            matching_raw.append(record)

    print("Unique raw internal item IDs:", len(raw_ids))
    print("Records skipped during parsing:")
    for reason, count in parse_errors.items():
        print(f"  {count}: {reason}")

    print("\nMissing IDs found in raw response:")
    for item_id in sorted(missing):
        print(f"  {item_id}: {'YES' if item_id in raw_ids else 'NO'}")

    print("\nMissing IDs that parse successfully:")
    print(json.dumps(matching_raw, indent=2))

    print("\nResponse auction IDs:")
    for aid, count in auction_ids.most_common(10):
        print(f"  {aid}: {count}")

    db.close()


if __name__ == "__main__":
    main()
