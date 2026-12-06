"""Process live IAAI Sold / If-Bid events into Django Car records.

Install as:
    cars/management/commands/update_iaai_live_results.py

The command reads the live capture SQLite database and its auction_items mapping
written by iaai_item_mapperz.py. Sold events set lotSold=True. If-Bid events
set lotSold=False. Each successful update records a price snapshot.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from datetime import datetime, timezone as dt_timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils import timezone
from django.utils import timezone
from django.db.models import Q

from cars.models import Car, CarPriceSnapshot
from cars.price_history import record_from_car


LOG = logging.getLogger("iaai_live_results")
TERMINAL_EVENTS = ("ItemSoldEvent", "ItemIfBidEvent")
DEFAULT_DB = "/var/www/carshisto/iaai_har/iaai_capture_20261013.sqlite3"
DEFAULT_MAPPING_DB = "/var/www/carshisto/iaai_har/iaai_item_mapping_20261013.sqlite3"
DEFAULT_STATE_DB = "/var/www/carshisto/iaai_har/iaai_live_results_state_20261013.sqlite3"
STATE_TABLE = "iaai_live_result_processor"

STATE_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {STATE_TABLE} (
    event_id INTEGER PRIMARY KEY,
    event_name TEXT NOT NULL,
    auction_id TEXT NOT NULL,
    internal_item_id TEXT NOT NULL,
    state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_retry_epoch REAL NOT NULL DEFAULT 0,
    last_error TEXT,
    car_id INTEGER,
    updated_at_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_iaai_live_result_retry
ON {STATE_TABLE}(state, next_retry_epoch, event_id);
CREATE INDEX IF NOT EXISTS ix_iaai_live_result_item
ON {STATE_TABLE}(auction_id, internal_item_id, state, event_id);
CREATE TABLE IF NOT EXISTS iaai_live_terminal_guard (
    car_id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL,
    event_name TEXT NOT NULL,
    amount TEXT,
    updated_at_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_iaai_live_terminal_guard_updated
ON iaai_live_terminal_guard(updated_at_utc);
"""


def utc_now() -> str:
    return datetime.now(dt_timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def normalise_lot_number(value: Any) -> str | None:
    """Accept a bare ExternalAuctionItemId or a standard IAAI detail URL."""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None

    match = re.search(r"/VehicleDetail/(\d+)(?:~US)?(?:[/?#].*)?$", raw, re.IGNORECASE)
    if match:
        return match.group(1)
    if raw.isdigit():
        return raw
    match = re.fullmatch(r"(\d+)~US", raw, re.IGNORECASE)
    return match.group(1) if match else None


def parse_positive_amount(value: Any) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        amount = Decimal(str(value).strip()).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return amount if amount > 0 else None


def readonly_uri(path: str) -> str:
    """URI for an existing SQLite database opened strictly read-only."""
    return Path(path).expanduser().resolve().as_uri() + "?mode=ro"


def open_processor_db(
    state_path: str,
    capture_path: str,
    mapping_path: str,
    *,
    create_state: bool,
) -> sqlite3.Connection:
    """Open processor state separately and attach capture/mapping read-only.

    The live SignalR capture DB is never modified by this command. This avoids
    competing SQLite writes with the bid-capture process.
    """
    if create_state:
        Path(state_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(state_path, timeout=30, uri=True)
    else:
        # Dry run has no persistent SQLite writes at all.
        db = sqlite3.connect(":memory:", timeout=30, uri=True)

    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=30000")
    if create_state:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(STATE_SCHEMA)
        db.commit()

    for alias, path in (("capture", capture_path), ("mapping", mapping_path)):
        if not Path(path).expanduser().is_file():
            db.close()
            raise CommandError(f"{alias.title()} SQLite DB does not exist: {path}")
        # Bind the URI as a value; the target is opened read-only.
        db.execute(f"ATTACH DATABASE ? AS {alias}", (readonly_uri(path),))
    return db


def validate_capture_db(db: sqlite3.Connection) -> None:
    capture_tables = {
        row[0]
        for row in db.execute(
            "SELECT name FROM capture.sqlite_master WHERE type='table'"
        )
    }
    mapping_tables = {
        row[0]
        for row in db.execute(
            "SELECT name FROM mapping.sqlite_master WHERE type='table'"
        )
    }
    missing_capture = {"events"} - capture_tables
    missing_mapping = {"auction_items"} - mapping_tables
    details = []
    if missing_capture:
        details.append("capture DB missing: " + ", ".join(sorted(missing_capture)))
    if missing_mapping:
        details.append("mapping DB missing: " + ", ".join(sorted(missing_mapping)))
    if details:
        raise CommandError("; ".join(details))

def find_matching_car(lot_number: str) -> tuple[Car | None, str | None]:
    """Return one matching IAAI Car, or a clear not-found/ambiguous error."""
    urls = [
        f"https://www.iaai.com/VehicleDetail/{lot_number}~US",
        f"https://www.iaai.com/VehicleDetail/{lot_number}",
        f"https://iaai.com/VehicleDetail/{lot_number}~US",
        f"https://iaai.com/VehicleDetail/{lot_number}",
    ]
    matches = list(
        Car.objects.filter(auction__iexact="iaai", lot_number__in=urls)
        .order_by("id")[:2]
    )

    if not matches:
        # Conservative fallback for URL variants; still restricts to IAAI and
        # requires the vehicle-detail path to end with the exact lot identifier.
        qs = Car.objects.filter(auction__iexact="iaai").filter(
            Q(lot_number__endswith=f"/VehicleDetail/{lot_number}~US")
            | Q(lot_number__endswith=f"/VehicleDetail/{lot_number}")
        ).order_by("id")
        matches = list(qs[:2])

    if not matches:
        return None, f"no IAAI Car matched lot_number={lot_number}"
    if len(matches) > 1:
        return None, f"ambiguous IAAI Car mapping for lot_number={lot_number} (2+ matches)"
    return matches[0], None


def _amount_from_event(row: sqlite3.Row) -> Decimal | None:
    amount = parse_positive_amount(row["amount"])
    if amount is not None:
        return amount
    try:
        payload = json.loads(row["payload_json"] or "{}")
    except (ValueError, TypeError):
        payload = {}
    if isinstance(payload, dict):
        return parse_positive_amount(payload.get("Amount"))
    return None


def _event_rows_new(db: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return db.execute(
        f"""
        SELECT e.id, e.received_at_utc, e.event_name, e.auction_id,
               e.internal_item_id, e.amount, e.status, e.payload_json,
               a.lot_number
        FROM capture.events e
        LEFT JOIN mapping.auction_items a
          ON a.internal_auction_id = e.auction_id
         AND a.internal_item_id = e.internal_item_id
        WHERE e.event_name IN (?, ?)
          AND e.internal_item_id IS NOT NULL
          AND e.internal_item_id <> ''
          AND NOT EXISTS (
              SELECT 1 FROM main.{STATE_TABLE} p WHERE p.event_id=e.id
          )
        ORDER BY e.id ASC
        LIMIT ?
        """,
        (*TERMINAL_EVENTS, limit),
    ).fetchall()


def _event_rows_retry(db: sqlite3.Connection, limit: int, now_epoch: float) -> list[sqlite3.Row]:
    return db.execute(
        f"""
        SELECT e.id, e.received_at_utc, e.event_name, e.auction_id,
               e.internal_item_id, e.amount, e.status, e.payload_json,
               a.lot_number, p.attempts AS previous_attempts
        FROM main.{STATE_TABLE} p
        JOIN capture.events e ON e.id=p.event_id
        LEFT JOIN mapping.auction_items a
          ON a.internal_auction_id = e.auction_id
         AND a.internal_item_id = e.internal_item_id
        WHERE p.state='RETRY'
          AND p.next_retry_epoch <= ?
        ORDER BY p.next_retry_epoch ASC, e.id ASC
        LIMIT ?
        """,
        (now_epoch, limit),
    ).fetchall()


def _max_done_event_id(
    db: sqlite3.Connection, auction_id: str, item_id: str
) -> int | None:
    row = db.execute(
        f"""SELECT MAX(event_id) FROM main.{STATE_TABLE}
            WHERE auction_id=? AND internal_item_id=? AND state='DONE'""",
        (auction_id, item_id),
    ).fetchone()
    return row[0] if row and row[0] is not None else None


def _mark_done(
    db: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    state: str = "DONE",
    car_id: int | None = None,
    note: str | None = None,
) -> None:
    old = db.execute(
        f"SELECT attempts FROM {STATE_TABLE} WHERE event_id=?", (row["id"],)
    ).fetchone()
    attempts = int(old[0]) if old else 0
    db.execute(
        f"""
        INSERT INTO {STATE_TABLE}(
            event_id, event_name, auction_id, internal_item_id, state,
            attempts, next_retry_epoch, last_error, car_id, updated_at_utc
        ) VALUES(?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(event_id) DO UPDATE SET
            state=excluded.state,
            next_retry_epoch=0,
            last_error=excluded.last_error,
            car_id=excluded.car_id,
            updated_at_utc=excluded.updated_at_utc
        """,
        (
            row["id"], row["event_name"], row["auction_id"],
            row["internal_item_id"], state, attempts, 0,
            note, car_id, utc_now(),
        ),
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


def _mark_retry(db: sqlite3.Connection, row: sqlite3.Row, error: str) -> tuple[int, int]:
    old = db.execute(
        f"SELECT attempts FROM {STATE_TABLE} WHERE event_id=?", (row["id"],)
    ).fetchone()
    attempts = (int(old[0]) if old else 0) + 1
    delay = min(30 * (2 ** min(attempts - 1, 5)), 900)
    db.execute(
        f"""
        INSERT INTO {STATE_TABLE}(
            event_id, event_name, auction_id, internal_item_id, state,
            attempts, next_retry_epoch, last_error, car_id, updated_at_utc
        ) VALUES(?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(event_id) DO UPDATE SET
            state='RETRY', attempts=excluded.attempts,
            next_retry_epoch=excluded.next_retry_epoch,
            last_error=excluded.last_error,
            updated_at_utc=excluded.updated_at_utc
        """,
        (
            row["id"], row["event_name"], row["auction_id"],
            row["internal_item_id"], "RETRY", attempts,
            time.time() + delay, error[:1000], None, utc_now(),
        ),
    )
    return attempts, delay



def import_missing_iaai_car(lot_number: str) -> Car:
    """
    Import a missing IAAI car through the existing Car.save() field mapper.
    Validate the response first so failed scrapes cannot create bad records.
    """
    from iaai_utils import getIaaiInfo, IaaiSessionExpiredError

    canonical_url = f"https://www.iaai.com/VehicleDetail/{lot_number}~US"

    # Another worker may have imported this lot since our initial lookup.
    car, error = find_matching_car(lot_number)
    if car is not None:
        return car

    # Fetch and validate before calling Car.save(), because the model's
    # existing error branch can still persist a record.
    try:
        data = getIaaiInfo(canonical_url)

    except IaaiSessionExpiredError:
        LOG.error(
            "IAAI import deferred for lot %s: masked VIN; "
            "waiting for the desktop-managed cookie update",
            lot_number,
        )
        raise

    if not isinstance(data, dict):
        raise LookupError(
            f"IAAI import rejected for lot {lot_number}: {data!r}"
        )

    inventory = data.get("inventoryView")
    attributes = inventory.get("attributes") if isinstance(inventory, dict) else None

    if not isinstance(attributes, dict):
        raise LookupError(
            f"IAAI response missing inventory attributes for lot {lot_number}"
        )

    vin = str(attributes.get("VIN") or "").strip()
    stock_number = str(attributes.get("StockNumber") or "").strip()

    if not vin or "*" in vin:
        raise LookupError(
            f"IAAI response has missing or masked VIN for lot {lot_number}"
        )

    if not stock_number:
        raise LookupError(
            f"IAAI response has no StockNumber for lot {lot_number}"
        )

    # The regular model save path performs the project's complete IAAI
    # field mapping, image mapping, and slug generation.
    # Recheck for a concurrent insert before invoking it.
    car, error = find_matching_car(lot_number)
    if car is not None:
        return car

    new_car = Car(
        lot_number=canonical_url,
        auction="Iaai",
        lotSold=False,
    )

    # Pass the already-fetched and validated response into the model's
    # existing IAAI field mapper to avoid a duplicate request.
    new_car.save(fetch_data=True, iaai_data=data)

    car, error = find_matching_car(lot_number)
    if car is None:
        raise LookupError(
            f"IAAI import did not create a matching Car for lot {lot_number}: "
            f"{error or 'unknown error'}"
        )

    if not car.vin or "*" in str(car.vin):
        # Do not delete automatically; this may be an existing concurrent
        # insert. Leave it for inspection and retry the live event.
        raise LookupError(
            f"Imported Car {car.pk} for lot {lot_number} has invalid VIN"
        )

    LOG.info(
        "IMPORTED missing IAAI car lot=%s car_id=%s vin=%s",
        lot_number,
        car.pk,
        car.vin,
    )
    return car


def apply_result(row: sqlite3.Row, lot_number: str, amount: Decimal | None) -> tuple[int, bool]:
    """Atomically update the Car and add a snapshot. Returns (car_id, sold)."""
    sold = row["event_name"] == "ItemSoldEvent"
    car, match_error = find_matching_car(lot_number)

    if car is None:
        car = import_missing_iaai_car(lot_number)

    fields: dict[str, Any] = {"lotSold": sold, "updated_at": timezone.now()}
    if amount is not None:
        # decimalHighBidAmount is a CharField in this project.
        fields["decimalHighBidAmount"] = format(amount, "f")

    with transaction.atomic():
        # QuerySet.update avoids Car.save() scraper logic and its network calls.
        Car.objects.filter(pk=car.pk).update(**fields)
        refreshed = Car.objects.get(pk=car.pk)
        record_from_car(refreshed, source=CarPriceSnapshot.SOURCE_SCRAPER)

    return car.pk, sold


def dry_run_preview(db: sqlite3.Connection, limit: int) -> None:
    rows = db.execute(
        """
        SELECT e.id, e.received_at_utc, e.event_name, e.auction_id,
               e.internal_item_id, e.amount, e.status, e.payload_json,
               a.lot_number
        FROM capture.events e
        LEFT JOIN mapping.auction_items a
          ON a.internal_auction_id=e.auction_id
         AND a.internal_item_id=e.internal_item_id
        WHERE e.event_name IN (?, ?)
        ORDER BY e.id DESC
        LIMIT ?
        """,
        (*TERMINAL_EVENTS, limit),
    ).fetchall()
    if not rows:
        print("No ItemSoldEvent / ItemIfBidEvent rows found.")
        return

    for row in rows:
        lot = normalise_lot_number(row["lot_number"])
        amount = _amount_from_event(row)
        sold = row["event_name"] == "ItemSoldEvent"
        if not lot:
            print(
                f"DRY-RUN event={row['id']} type={row['event_name']} "
                f"item={row['internal_item_id']} action={'SOLD' if sold else 'NOT SOLD'} "
                f"amount={amount} mapping=MISSING"
            )
            continue
        car, error = find_matching_car(lot)
        if error or car is None:
            target = f"NO MATCH: {error}"
        else:
            target = (
                f"car_id={car.pk} auction={car.auction!r} "
                f"lot={car.lot_number!r} previous_sold={car.lotSold!r} "
                f"previous_bid={car.decimalHighBidAmount!r}"
            )
        print(
            f"DRY-RUN event={row['id']} time={row['received_at_utc']} "
            f"type={row['event_name']} lot={lot} amount={amount} "
            f"would_set_lotSold={sold} {target}"
        )


class Command(BaseCommand):
    help = "Update IAAI Car sold status and price snapshots from live capture events."

    def add_arguments(self, parser):
        parser.add_argument("--db", default=DEFAULT_DB, help="Capture SQLite DB path (read-only)")
        parser.add_argument("--mapping-db", default=DEFAULT_MAPPING_DB, help="Separate read-only item mapping DB")
        parser.add_argument("--state-db", default=DEFAULT_STATE_DB, help="Separate writable processor checkpoint DB")
        parser.add_argument("--poll-seconds", type=float, default=2.0)
        parser.add_argument("--batch-size", type=int, default=200)
        parser.add_argument("--once", action="store_true", help="Run one batch and exit")
        parser.add_argument("--dry-run", action="store_true", help="Inspect recent events without changing either database")
        parser.add_argument("--preview-count", type=int, default=25, help="Recent rows shown by --dry-run")

    def handle(self, *args, **options):
        db_path = str(Path(options["db"]).expanduser())
        mapping_path = str(Path(options["mapping_db"]).expanduser())
        state_path = str(Path(options["state_db"]).expanduser())
        poll_seconds = options["poll_seconds"]
        batch_size = options["batch_size"]
        dry_run = options["dry_run"]

        if not Path(db_path).is_file():
            raise CommandError(f"Capture database does not exist: {db_path}")
        if poll_seconds < 0.2:
            raise CommandError("--poll-seconds must be at least 0.2")
        if batch_size < 1:
            raise CommandError("--batch-size must be >= 1")

        db = open_processor_db(
            state_path, db_path, mapping_path, create_state=not dry_run
        )
        try:
            validate_capture_db(db)
            if dry_run:
                dry_run_preview(db, max(1, options["preview_count"]))
                return

            self.stdout.write(
                self.style.SUCCESS(
                    f"IAAI live result updater started | capture_db={db_path} (read-only) "
                    f"| mapping_db={mapping_path} (read-only) | state_db={state_path} "
                    f"| poll={poll_seconds}s | batch={batch_size}"
                )
            )

            while True:
                now = time.time()
                new_rows = _event_rows_new(db, batch_size)
                retry_limit = max(1, batch_size // 5) if new_rows else batch_size
                retry_rows = _event_rows_retry(db, retry_limit, now)
                # An event is either new or in the retry queue, never both.
                rows = list(new_rows) + list(retry_rows)

                if not rows:
                    if options["once"]:
                        self.stdout.write("No new or due IAAI result events.")
                        return
                    time.sleep(poll_seconds)
                    continue

                processed = updated = sold_count = ifbid_count = retries = stale = review = 0
                for row in rows:
                    processed += 1
                    try:
                        # If a newer terminal event for this exact auction/item
                        # has already succeeded, never let an older delayed retry
                        # overwrite that newer result.
                        latest_done = _max_done_event_id(
                            db, row["auction_id"], row["internal_item_id"]
                        )
                        if latest_done is not None and int(row["id"]) < latest_done:
                            _mark_done(
                                db, row, state="STALE",
                                note=f"superseded by completed event {latest_done}",
                            )
                            stale += 1
                            continue

                        lot_number = normalise_lot_number(row["lot_number"])
                        if not lot_number:
                            raise LookupError(
                                "item mapping missing or invalid; lot_number="
                                + repr(row["lot_number"])
                            )

                        amount = _amount_from_event(row)
                        car_id, sold = apply_result(row, lot_number, amount)
                        _mark_done(db, row, car_id=car_id)
                        updated += 1
                        if sold:
                            sold_count += 1
                        else:
                            ifbid_count += 1
                        LOG.info(
                            "UPDATED event=%s type=%s lot=%s car_id=%s sold=%s amount=%s",
                            row["id"], row["event_name"], lot_number,
                            car_id, sold, amount if amount is not None else "(unchanged)",
                        )
                    except Exception as exc:
                        error_message = str(exc)
                        sold_page_rejection = (
                            isinstance(exc, LookupError)
                            and error_message.startswith("IAAI import rejected for lot ")
                            and error_message.endswith("'Sold'")
                        )
                        if sold_page_rejection:
                            _mark_done(
                                db, row, state="REVIEW",
                                note=("IAAI detail page returned Sold; manual reconciliation required: " + error_message),
                            )
                            review += 1
                            LOG.error("REVIEW event=%s error=%s", row["id"], error_message)
                        else:
                            attempts, delay = _mark_retry(db, row, error_message)
                            if attempts >= 12:
                                _mark_done(
                                    db, row, state="REVIEW",
                                    note=f"Retry limit reached ({attempts}); manual reconciliation required: {error_message}",
                                )
                                review += 1
                                LOG.error("REVIEW event=%s attempts=%d error=%s", row["id"], attempts, error_message)
                            else:
                                retries += 1
                                LOG.warning(
                                    "RETRY event=%s type=%s item=%s attempt=%d retry_in=%ds error=%s",
                                    row["id"], row["event_name"], row["internal_item_id"],
                                    attempts, delay, exc,
                                )

                # Commit processor state after each batch. If the process crashes
                # before commit, any repeated Car writes are idempotent and the
                # price-history helper suppresses unchanged consecutive snapshots.
                db.commit()
                self.stdout.write(
                    f"Batch | seen={processed} updated={updated} sold={sold_count} "
                    f"if_bid_not_sold={ifbid_count} retry={retries} review={review} stale_skipped={stale}"
                )

                if options["once"]:
                    return
        finally:
            db.close()
