import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from cars.models import Car
# from iaai import getCopartCookies




def getCopartCookies():
    print("Cookie refresh disabled")
    return

# ──────────────────────────────────────────────────────────────────────────────
# Fix: Playwright / Chromium "Missing X server or $DISPLAY" on headless Linux
# Must be set BEFORE any playwright/selenium/chrome import happens
# ──────────────────────────────────────────────────────────────────────────────
os.environ.setdefault("DISPLAY", ":99")                  # fallback virtual display
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "0")   # use installed browsers


# ──────────────────────────────────────────────────────────────────────────────
# Shared state (thread-safe)
# ──────────────────────────────────────────────────────────────────────────────
_lock = Lock()
_stats = {"success": 0, "error": 0}


def worker_update(car_id: int) -> tuple:
    """
    Thread worker:
      - Ensures a clean DB connection per thread
      - Fetches car by PK (only needed fields)
      - Calls car.save() to trigger signals/overrides
      - Returns (car_id, vin, error_or_None)
    """
    close_old_connections()

    try:
        car = Car.objects.only("id", "vin").get(pk=car_id)
        vin = car.vin or "N/A"
        car.save()  # triggers overridden save() / signals

        with _lock:
            _stats["success"] += 1

        return car_id, vin, None

    except Exception as e:
        with _lock:
            _stats["error"] += 1

        return car_id, None, str(e)


def _flush_buffer(executor, buffer: list, stdout, stderr, processed: int, total: int) -> int:
    """Submit a batch buffer to the executor, collect results, return updated processed count."""
    futures = {executor.submit(worker_update, cid): cid for cid in buffer}

    for future in as_completed(futures):
        car_id, vin, error = future.result()
        processed += 1

        if error:
            stderr.write(f"❌  [{processed}/{total}] Car {car_id}: {error}")
        else:
            # Progress every 100 cars to avoid log spam
            if processed % 100 == 0 or processed == total:
                stdout.write(f"  ✅ [{processed}/{total}] Last: {car_id} | VIN: {vin}")

    return processed


class Command(BaseCommand):
    help = "Threaded update of Copart cars — low RAM, fast, with progress & cookie refresh"

    def add_arguments(self, parser):
        parser.add_argument(
            "--auction",
            type=str,
            default="Copart",
            help="Auction name to filter cars (default: Copart)",
        )
        parser.add_argument(
            "--threads",
            type=int,
            default=8,
            help="Worker thread count — safe default 8 for a 2 GB VPS",
        )
        parser.add_argument(
            "--batch",
            type=int,
            default=500,
            help="Cars per batch before flushing futures (default: 500)",
        )
        parser.add_argument(
            "--start-from",
            type=int,
            default=0,
            help="Skip the first N cars — useful for resuming a crashed run",
        )

    def handle(self, *args, **options):
        auction        = options["auction"]
        threads        = options["threads"]
        batch_size     = options["batch"]
        start_from     = options["start_from"]

        # ── Initial cookie fetch ──────────────────────────────────────────────
        self.stdout.write(self.style.WARNING("🔑 Fetching fresh Copart cookies…"))
        getCopartCookies()
        last_cookie_refresh_at = 0

        # ── Build queryset ────────────────────────────────────────────────────
        qs = (
            Car.objects.filter(auction=auction, lotSold=False)
            .order_by("-pk")
            .values_list("id", flat=True)
        )

        total = qs.count()

        if total == 0:
            self.stdout.write(self.style.WARNING("⚠️  No cars found. Exiting."))
            return

        self.stdout.write(self.style.SUCCESS(
            f"📦 Found {total} cars | "
            f"Threads: {threads} | "
            f"Batch: {batch_size} | "
        ))

        if start_from:
            self.stdout.write(self.style.WARNING(f"⏩ Skipping first {start_from} cars (--start-from)"))

        # ── Main loop ─────────────────────────────────────────────────────────
        buffer    = []
        processed = 0
        skipped   = 0
        start_ts  = time.time()

        with ThreadPoolExecutor(max_workers=threads) as executor:
            for car_id in qs.iterator(chunk_size=batch_size):

                # Resume support
                if skipped < start_from:
                    skipped += 1
                    continue

                buffer.append(car_id)

                # ── Periodic cookie refresh ───────────────────────────────────
                # if (processed - last_cookie_refresh_at) >= cookie_refresh:
                #     self.stdout.write(self.style.WARNING(
                #         f"🔄 Refreshing Copart cookies at {processed} cars…"
                #     ))
                #     getCopartCookies()
                #     last_cookie_refresh_at = processed

                # ── Flush full batch ──────────────────────────────────────────
                if len(buffer) >= batch_size:
                    processed = _flush_buffer(
                        executor, buffer,
                        self.stdout, self.stderr,
                        processed, total,
                    )
                    buffer.clear()

            # ── Flush remaining ───────────────────────────────────────────────
            if buffer:
                processed = _flush_buffer(
                    executor, buffer,
                    self.stdout, self.stderr,
                    processed, total,
                )

        # ── Summary ───────────────────────────────────────────────────────────
        elapsed = time.time() - start_ts
        minutes, seconds = divmod(int(elapsed), 60)

        self.stdout.write(self.style.SUCCESS(
            f"\n🎉 Done in {minutes}m {seconds}s\n"
            f"   ✅ Success : {_stats['success']}\n"
            f"   ❌ Errors  : {_stats['error']}\n"
            f"   📊 Total   : {processed}"
        ))