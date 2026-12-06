#!/usr/bin/env python3
"""Add a short-lived terminal-result guard for the legacy IAAI refresher.

This patches the live-result command to publish an indexed guard row after a
successful terminal update, then patches update_iaai_cars.py so its regular
Car.save() refresh doesn't immediately overwrite that result. Exact anchors are
required; both files are backed up and restored if either fails compilation.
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
        raise RuntimeError(f"Expected exactly one anchor for {label}; found {count}.")
    return source.replace(old, new, 1)


def patch_live_command(source: str) -> str:
    schema_anchor = 'ON {STATE_TABLE}(auction_id, internal_item_id, state, event_id);\n"""'
    schema_add = '''ON {STATE_TABLE}(auction_id, internal_item_id, state, event_id);
CREATE TABLE IF NOT EXISTS iaai_live_terminal_guard (
    car_id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL,
    event_name TEXT NOT NULL,
    amount TEXT,
    updated_at_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_iaai_live_terminal_guard_updated
ON iaai_live_terminal_guard(updated_at_utc);
"""'''
    source = replace_once(source, schema_anchor, schema_add, "live terminal guard schema")

    start = source.find("def _mark_done(")
    end = source.find("\ndef _mark_retry(", start)
    if start < 0 or end < 0:
        raise RuntimeError("Could not locate _mark_done function")
    block = source[start:end]
    tail = '''        ),
    )
'''
    if block.count(tail) != 1:
        raise RuntimeError("Unexpected _mark_done function tail")
    guard_write = '''        ),
    )

    # Publish a compact, indexed guard that the legacy Car.save() refresher
    # can consult before it overwrites a freshly processed terminal result.
    if state == "DONE" and car_id is not None and row["event_name"] in TERMINAL_EVENTS:
        value = row["amount"]
        db.execute("""
            INSERT INTO iaai_live_terminal_guard(
                car_id, event_id, event_name, amount, updated_at_utc
            ) VALUES(?,?,?,?,?)
            ON CONFLICT(car_id) DO UPDATE SET
                event_id=excluded.event_id,
                event_name=excluded.event_name,
                amount=excluded.amount,
                updated_at_utc=excluded.updated_at_utc
            WHERE excluded.updated_at_utc >= iaai_live_terminal_guard.updated_at_utc
        """, (
            car_id, row["id"], row["event_name"],
            None if value is None else str(value), utc_now(),
        ))
'''
    block = block.replace(tail, guard_write, 1)
    return source[:start] + block + source[end:]


def patch_legacy_refresher(source: str) -> str:
    # Add only missing imports without duplicating existing ones.
    import_insertion = "import logging\n"
    if import_insertion not in source:
        raise RuntimeError("Could not find import logging anchor in update_iaai_cars.py")
    additions = []
    if "import os\n" not in source:
        additions.append("import os\n")
    if "import sqlite3\n" not in source:
        additions.append("import sqlite3\n")
    if additions:
        source = replace_once(source, import_insertion, import_insertion + "".join(additions), "legacy updater imports")

    helper = '''def _recent_iaai_terminal_guard(car_id, window_seconds=7200):
    """Return a recent processed live Sold/If-Bid result for this Car, if any.

    The live updater owns the guard table in its day-specific SQLite state DB.
    Check today, yesterday, and the configured active day so UTC rollover does
    not create a gap in protection. Missing/older guard DBs are harmless.
    """
    state_dir = "/var/www/carshisto/iaai_har"
    cutoff = time.strftime(
        "%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - window_seconds)
    ) + "Z"
    now = time.time()
    days = [
        time.strftime("%Y%m%d", time.gmtime(now)),
        time.strftime("%Y%m%d", time.gmtime(now - 86400)),
    ]
    marker = "/var/lib/iaai-live/active_day"
    try:
        with open(marker, "r", encoding="ascii") as handle:
            active_day = handle.read().strip()
        if len(active_day) == 8 and active_day.isdigit():
            days.append(active_day)
    except OSError:
        pass

    for day in dict.fromkeys(days):
        path = os.path.join(state_dir, f"iaai_live_results_state_{day}.sqlite3")
        if not os.path.isfile(path):
            continue
        conn = None
        try:
            conn = sqlite3.connect(
                "file:" + path + "?mode=ro", uri=True, timeout=0.25
            )
            row = conn.execute("""
                SELECT event_id, event_name, amount, updated_at_utc
                FROM iaai_live_terminal_guard
                WHERE car_id=? AND updated_at_utc >= ?
                ORDER BY updated_at_utc DESC
                LIMIT 1
            """, (car_id, cutoff)).fetchone()
            if row:
                return {
                    "event_id": row[0], "event_name": row[1],
                    "amount": row[2], "updated_at_utc": row[3],
                }
        except sqlite3.Error:
            # The current state DB may predate the guard table; don't disrupt
            # the legacy updater while the new live updater is being deployed.
            continue
        finally:
            if conn is not None:
                conn.close()
    return None


'''
    source = replace_once(source, "\ndef worker_update(car_id, audit=False):\n", "\n" + helper + "def worker_update(car_id, audit=False):\n", "legacy worker guard helper")

    save_anchor = '''        started = time.time()

        # Existing IAAI API/update mechanism.
        car.save()

        elapsed = time.time() - started
'''
    save_replacement = '''        started = time.time()
        is_iaai = (car.auction or "").lower() == "iaai"
        guard_before = _recent_iaai_terminal_guard(car_id) if is_iaai else None

        if guard_before:
            # A live terminal event was processed recently. Skip this entire
            # legacy save cycle so stale portal data cannot undo its status or bid.
            logger.info(
                "Skipping legacy Car.save for car=%s due to recent live %s event_id=%s",
                car_id, guard_before["event_name"], guard_before["event_id"],
            )
            # Advance the scheduler cooldown without changing scrape fields.
            Car.objects.filter(pk=car_id).update(updated_at=timezone.now())
        else:
            # Existing IAAI API/update mechanism.
            car.save()

            # Close the small race where a terminal event is processed while
            # this slower API-backed Car.save() is in flight. If a new guard
            # appears, restore the terminal fields via QuerySet.update.
            guard_after = _recent_iaai_terminal_guard(car_id) if is_iaai else None
            if guard_after:
                terminal_fields = {
                    "lotSold": guard_after["event_name"] == "ItemSoldEvent"
                }
                amount_value = guard_after.get("amount")
                if amount_value not in (None, ""):
                    try:
                        from decimal import Decimal, InvalidOperation
                        parsed_amount = Decimal(str(amount_value)).quantize(Decimal("0.01"))
                        if parsed_amount > 0:
                            terminal_fields["decimalHighBidAmount"] = format(parsed_amount, "f")
                    except (InvalidOperation, ValueError, TypeError):
                        pass
                Car.objects.filter(pk=car_id).update(**terminal_fields)
                car.lotSold = terminal_fields["lotSold"]
                if "decimalHighBidAmount" in terminal_fields:
                    car.decimalHighBidAmount = terminal_fields["decimalHighBidAmount"]
                try:
                    from cars.price_history import record_from_car
                    record_from_car(car, source="scraper")
                except Exception:
                    logger.exception("Could not record restored live-result snapshot for car=%s", car_id)
                logger.warning(
                    "Restored live terminal result after legacy save | car=%s event_id=%s event=%s",
                    car_id, guard_after["event_id"], guard_after["event_name"],
                )

        elapsed = time.time() - started
'''
    source = replace_once(source, save_anchor, save_replacement, "legacy Car.save protection")
    return source


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--live-command", default="/var/www/carshisto/cars/management/commands/update_iaai_live_results.py")
    p.add_argument("--legacy-command", default="/var/www/carshisto/cars/management/commands/update_iaai_cars.py")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    paths = [Path(args.live_command).resolve(), Path(args.legacy_command).resolve()]
    if any(not x.is_file() for x in paths):
        print("ERROR: one or more target files do not exist", file=sys.stderr)
        return 2
    originals = [x.read_text(encoding="utf-8") for x in paths]
    try:
        patched = [patch_live_command(originals[0]), patch_legacy_refresher(originals[1])]
    except Exception as exc:
        print(f"ERROR: {exc}. No changes written.", file=sys.stderr)
        return 2
    if args.dry_run:
        print("DRY RUN OK: both files match all expected anchors; no files changed")
        return 0

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backups = [path.with_name(path.name + f".backup-live-guard-{stamp}") for path in paths]
    for path, backup in zip(paths, backups):
        shutil.copy2(path, backup)
    try:
        for path, text in zip(paths, patched):
            path.write_text(text, encoding="utf-8")
        for path in paths:
            py_compile.compile(str(path), doraise=True)
    except Exception as exc:
        for path, backup in zip(paths, backups):
            shutil.copy2(backup, path)
        print(f"ERROR: patch/compile failed; original files restored: {exc}", file=sys.stderr)
        return 2
    print("PATCHED:")
    for path, backup in zip(paths, backups):
        print(f"  {path}\n  backup: {backup}")
    print("Verified: both patched files compile")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
