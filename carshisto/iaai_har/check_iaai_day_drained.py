#!/usr/bin/env python3
"""Exit 0 only when a day's terminal events are mapped and processed."""
from __future__ import annotations
import argparse
import sqlite3
from pathlib import Path

TERMINAL = ("ItemSoldEvent", "ItemIfBidEvent")
STATE_TABLE = "iaai_live_result_processor"

def uri(path: str) -> str:
    return Path(path).resolve().as_uri() + "?mode=ro"

def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--capture", required=True)
    p.add_argument("--mapping", required=True)
    p.add_argument("--state", required=True)
    args = p.parse_args()
    for path in (args.capture, args.mapping, args.state):
        if not Path(path).is_file():
            print(f"NOT DRAINED: database missing: {path}")
            return 1
    db = sqlite3.connect(uri(args.state), uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA busy_timeout=5000")
        db.execute("ATTACH DATABASE ? AS capture", (uri(args.capture),))
        db.execute("ATTACH DATABASE ? AS mapping", (uri(args.mapping),))
        tables = {r[0] for r in db.execute("SELECT name FROM main.sqlite_master WHERE type='table'")}
        if STATE_TABLE not in tables:
            print(f"NOT DRAINED: state table {STATE_TABLE} not found")
            return 1
        placeholders = ",".join("?" for _ in TERMINAL)
        unmapped = db.execute(f"""
            SELECT COUNT(*)
            FROM capture.events e
            LEFT JOIN mapping.auction_items a
              ON a.internal_auction_id=e.auction_id
             AND a.internal_item_id=e.internal_item_id
            WHERE e.event_name IN ({placeholders})
              AND (a.lot_number IS NULL OR TRIM(a.lot_number)='')
        """, TERMINAL).fetchone()[0]
        pending = db.execute(f"""
            SELECT COUNT(*)
            FROM capture.events e
            LEFT JOIN main.{STATE_TABLE} p ON p.event_id=e.id
            WHERE e.event_name IN ({placeholders})
              AND (p.event_id IS NULL OR p.state NOT IN ('DONE','STALE','REVIEW'))
        """, TERMINAL).fetchone()[0]
        print(
            f"day-drain: unmapped_terminal_events={unmapped} "
            f"pending_processor_events={pending}"
        )
        # Processor backlog is preserved in this day's databases and handled
        # separately. Only missing lot mappings prevent safe daily rotation.
        return 0 if unmapped == 0 and pending == 0 else 1
    finally:
        db.close()

if __name__ == "__main__":
    raise SystemExit(main())
