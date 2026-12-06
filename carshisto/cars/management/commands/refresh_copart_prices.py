
"""
Refresh Copart prices/sold status using the authenticated HTTP session
saved by the main Copart Playwright scraper.

IMPORTANT:
- This command does NOT open a Playwright browser.
- It does NOT acquire copart_job_lock.
- It can therefore run while update_copart is running.
- update_copart remains the only job responsible for Copart browser login.
- The stored Copart session is loaded from cars/copart/session.py.
"""

import os

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from threading import Lock, current_thread, main_thread

import requests

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.db.models import Q
from django.utils import timezone

from cars.copart.prices import apply_lot_prices, dynamic_from_lot
from cars.copart.session import load_session
from cars.copart.lock import (
    PriceRefreshRunning,
    copart_price_refresh_lock,
)
from cars.live_refresh import (
    REFRESH_INTERVAL_MINUTES,
    SOLD_REFRESH_INTERVAL_MINUTES,
)
from cars.models import Car, CarPriceSnapshot, CarView


MAX_WORKERS = 4
BATCH_SIZE = 500
REQUEST_TIMEOUT = 30

LOT_DETAILS_URL = (
    "https://www.copart.com/public/data/lotdetails/solr/{lot}"
)

DYNAMIC_URL = (
    "https://www.copart.com/data/lotdetails/dynamic/{lot}"
)


class Command(BaseCommand):
    help = (
        "Refresh current bid, buy-now, reserve and sold status for Copart "
        "lots using the stored authenticated HTTP session."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--lot",
            action="append",
            default=[],
            help="Copart lot number (repeatable); bypasses staleness check",
        )

        parser.add_argument(
            "--vin",
            action="append",
            default=[],
            help="VIN (repeatable); bypasses staleness check",
        )

        parser.add_argument(
            "--limit",
            type=int,
            default=300,
            help=(
                "Maximum number of lots to refresh "
                "(0 = unlimited; default 300)"
            ),
        )

        parser.add_argument(
            "--viewed-days",
            type=int,
            default=7,
            help=(
                "Only refresh lots viewed in the last N days "
                "(default 7); 0 considers every Copart lot"
            ),
        )

        parser.add_argument(
            "--auction-within",
            type=int,
            default=0,
            help=(
                "Only refresh lots whose auction is within the next N days "
                "(default 0 = any auction date)"
            ),
        )

        parser.add_argument(
            "--auction-within-hours",
            type=int,
            default=0,
            help=(
                "Only refresh lots whose auction is within the next N hours; "
                "takes precedence over --auction-within"
            ),
        )

        parser.add_argument(
            "--unsold-only",
            action="store_true",
            help="Skip lots already recorded as sold",
        )

        parser.add_argument(
            "--workers",
            type=int,
            default=1,
            help=(
                f"HTTP workers to run in parallel, 1-{MAX_WORKERS} "
                "(default 1)"
            ),
        )

        parser.add_argument(
            "--sleep",
            type=float,
            default=0.5,
            help="Seconds to pause between lots per worker (default 0.5)",
        )

    def handle(self, *args, **options):
        try:
            with copart_price_refresh_lock():
                self._run(options)
        except PriceRefreshRunning as exc:
            self.stdout.write(
                self.style.WARNING(
                    f"Skipping refresh: {exc}"
                )
            )

    # ------------------------------------------------------------------
    # Main runner
    # ------------------------------------------------------------------

    def _run(self, options):
        if options["limit"] < 0:
            raise ValueError("--limit cannot be negative")

        workers = max(1, min(options["workers"], MAX_WORKERS))

        queryset = self._select_queryset(options)

        total_available = queryset.count()

        if options["limit"] > 0:
            total = min(total_available, options["limit"])
        else:
            total = total_available

        if not total:
            self.stdout.write("No Copart lots to refresh")
            return

        self.stdout.write(
            f"Refreshing {total:,} Copart lot(s) "
            f"with {workers} HTTP worker(s)"
        )

        started = time.time()

        self._lock = Lock()
        self._stats = {
            "done": 0,
            "sold": 0,
            "failed": 0,
            "gone": 0,
            "masked": 0,
        }

        # Build batches instead of converting millions of rows into a
        # Python list. This keeps RAM usage predictable.
        cars = queryset.iterator(chunk_size=BATCH_SIZE)

        if options["limit"] > 0:
            cars = self._take(cars, options["limit"])

        if workers == 1:
            self._worker(cars, options)
        else:
            self._run_parallel(cars, workers, options)

        elapsed = time.time() - started

        self.stdout.write(
            self.style.SUCCESS(
                f"Refreshed {self._stats['done']:,}/{total:,} lot(s) "
                f"({self._stats['sold']:,} sold, "
                f"{self._stats['gone']:,} gone from Copart, "
                f"{self._stats['masked']:,} masked VIN, "
                f"{self._stats['failed']:,} failed) "
                f"in {elapsed:.0f}s"
            )
        )

    @staticmethod
    def _take(iterator, limit):
        count = 0

        for item in iterator:
            if count >= limit:
                break

            yield item
            count += 1

    # ------------------------------------------------------------------
    # Parallel execution
    # ------------------------------------------------------------------

    def _run_parallel(self, cars, workers, options):
        """
        Split the queryset iterator into small batches.

        We deliberately do not load the whole queryset into memory.
        """

        futures = []

        with ThreadPoolExecutor(max_workers=workers) as pool:
            batch = []

            for car in cars:
                batch.append(car)

                if len(batch) >= BATCH_SIZE:
                    futures.append(
                        pool.submit(
                            self._worker,
                            batch,
                            options,
                        )
                    )
                    batch = []

            if batch:
                futures.append(
                    pool.submit(
                        self._worker,
                        batch,
                        options,
                    )
                )

            for future in as_completed(futures):
                future.result()

    # ------------------------------------------------------------------
    # Worker
    # ------------------------------------------------------------------

    def _worker(self, cars, options):
        threaded = current_thread() is not main_thread()

        if threaded:
            close_old_connections()

        # Load the current authenticated Copart session.
        cookie, user_agent = load_session()

        if not cookie:
            self.stderr.write(
                "No Copart authenticated session is available. "
                "update_copart must login first."
            )
            self._count("failed")
            if threaded:
                close_old_connections()
            return

        session = requests.Session()

        session.headers.update(
            {
                "Cookie": cookie,
                "User-Agent": user_agent,
                "Accept": "application/json, text/plain, */*",
                "Referer": "https://www.copart.com/",
                "Accept-Language": "en-US,en;q=0.9",
            }
        )

        try:
            for car in cars:
                try:
                    result = self._refresh_car(
                        session=session,
                        car=car,
                    )

                    if result == "sold":
                        self._count("sold", "done")
                    elif result == "masked":
                        self._count("masked", "done")
                    elif result == "gone":
                        self._count("gone")
                    else:
                        self._count("done")

                except Exception as exc:
                    self._count("failed")
                    self.stderr.write(
                        f"Error on {car.lot_number}: {exc}"
                    )

                if options["sleep"]:
                    time.sleep(options["sleep"])

        finally:
            session.close()

            if threaded:
                close_old_connections()

    # ------------------------------------------------------------------
    # Single-car refresh
    # ------------------------------------------------------------------

    def _refresh_car(self, session, car):
        lot = self._extract_lot(car.lot_number)

        if not lot:
            raise ValueError(
                f"Invalid Copart lot_number: {car.lot_number}"
            )

        # --------------------------------------------------------------
        # First request: lot details
        # --------------------------------------------------------------

        url = LOT_DETAILS_URL.format(lot=lot)

        response = session.get(
            url,
            timeout=REQUEST_TIMEOUT,
        )

        if response.status_code in (401, 403):
            raise RuntimeError(
                f"Copart HTTP {response.status_code} for lot {lot}; "
                "stored session may have expired or Copart challenged "
                "the request"
            )

        response.raise_for_status()

        try:
            payload = response.json()
        except ValueError:
            preview = response.text[:200].replace("\n", " ")
            raise RuntimeError(
                f"Copart returned non-JSON for lot {lot}: "
                f"HTTP {response.status_code}, body={preview!r}"
            )

        lot_data = (payload.get("data") or {}).get("lotDetails")

        if not lot_data:
            # Copart can remove old lots from the API.
            self._mark_gone(car)
            return "gone"

        # --------------------------------------------------------------
        # Masked VIN protection
        # --------------------------------------------------------------

        returned_vin = str(
            lot_data.get("vin") or ""
        ).strip()

        if self._vin_is_masked(returned_vin):
            # NEVER overwrite a valid VIN with ******.
            #
            # We still allow the price information to be processed.
            self.stdout.write(
                f"Masked VIN for {car.lot_number}; "
                "preserving existing VIN"
            )

            dynamic = self._fetch_dynamic(
                session=session,
                lot=lot,
                lot_data=lot_data,
            )

            apply_lot_prices(
                car.pk,
                lot_data,
                dynamic,
                CarPriceSnapshot.SOURCE_LIVE,
            )

            return "masked"

        # --------------------------------------------------------------
        # Second request: dynamic data
        # --------------------------------------------------------------

        dynamic = self._fetch_dynamic(
            session=session,
            lot=lot,
            lot_data=lot_data,
        )

        # --------------------------------------------------------------
        # Apply price/sold information
        # --------------------------------------------------------------

        apply_lot_prices(
            car.pk,
            lot_data,
            dynamic,
            CarPriceSnapshot.SOURCE_LIVE,
        )

        car.refresh_from_db(fields=["lotSold"])

        return "sold" if car.lotSold else "done"

    # ------------------------------------------------------------------
    # Dynamic endpoint
    # ------------------------------------------------------------------

    def _fetch_dynamic(self, session, lot, lot_data):
        # Do not repeatedly hit an optional endpoint after an Incapsula block.
        probe = self._begin_dynamic_request()
        if probe is None:
            return dynamic_from_lot(lot_data)

        challenge = False
        try:
            response = session.get(
                DYNAMIC_URL.format(lot=lot),
                timeout=REQUEST_TIMEOUT,
            )
            body = (getattr(response, "text", "") or "")
            lowered = body.lower()

            markers = (
                "_incapsula_resource",
                "incapsula",
                "imperva",
                "noindex,nofollow",
                "captcha",
            )
            challenge = (
                response.status_code in (403, 429)
                or any(marker in lowered for marker in markers)
            )

            if response.status_code != 200:
                raise RuntimeError(
                    f"Dynamic endpoint HTTP {response.status_code}"
                )

            payload = response.json()
            if (
                "returnCode" in payload
                and payload.get("returnCode") != 1
            ):
                raise RuntimeError(
                    payload.get("returnCodeDesc") or "Dynamic endpoint failed"
                )

            dynamic = payload.get("data")
            if not dynamic:
                raise RuntimeError("Dynamic endpoint returned no bid data")

            self._dynamic_probe_succeeded(probe)
            return dynamic

        except Exception as exc:
            cooldown = (
                self.DYNAMIC_CHALLENGE_COOLDOWN_SECONDS
                if challenge else self.DYNAMIC_FAILURE_COOLDOWN_SECONDS
            )
            announce = self._trip_dynamic_circuit(cooldown)
            if announce:
                print(
                    f"WARNING: Copart dynamic endpoint unavailable "
                    f"({type(exc).__name__}); pausing requests for "
                    f"{cooldown // 60 if cooldown >= 60 else cooldown} "
                    f"{'minutes' if cooldown >= 60 else 'seconds'}. "
                    "Using embedded bid data; no login will be triggered."
                )
            return dynamic_from_lot(lot_data)

    DYNAMIC_CHALLENGE_COOLDOWN_SECONDS = 900
    DYNAMIC_FAILURE_COOLDOWN_SECONDS = 60
    _dynamic_circuit_lock = Lock()
    _dynamic_circuit_open_until = 0.0
    _dynamic_probe_in_progress = False

    @classmethod
    def _begin_dynamic_request(cls):
        now = time.monotonic()
        with cls._dynamic_circuit_lock:
            until = cls._dynamic_circuit_open_until
            if until > now:
                return None
            if until > 0:
                if cls._dynamic_probe_in_progress:
                    return None
                cls._dynamic_probe_in_progress = True
                return True
            return False

    @classmethod
    def _trip_dynamic_circuit(cls, cooldown):
        with cls._dynamic_circuit_lock:
            now = time.monotonic()
            announce = cls._dynamic_circuit_open_until <= now
            cls._dynamic_circuit_open_until = now + cooldown
            cls._dynamic_probe_in_progress = False
            return announce

    @classmethod
    def _dynamic_probe_succeeded(cls, probe):
        if not probe:
            return
        with cls._dynamic_circuit_lock:
            cls._dynamic_circuit_open_until = 0.0
            cls._dynamic_probe_in_progress = False

    # ------------------------------------------------------------------
    # Selection
    # ------------------------------------------------------------------

    def _select_queryset(self, options):
        """
        Return a QuerySet, NOT a list.

        This is important for --limit 0 because there may be millions
        of eligible Copart rows.
        """

        base = Car.objects.filter(
            auction__iexact="Copart",
            lot_number__contains="/lot/",
        )

        # Explicit lot/VIN lookup bypasses the normal stale filter.
        if options["lot"] or options["vin"]:
            selector = Q(pk__in=[])

            for lot in options["lot"]:
                selector |= Q(
                    lot_number__endswith=f"/lot/{lot}"
                )

            for vin in options["vin"]:
                selector |= Q(vin__iexact=vin)

            queryset = base.filter(selector)

            return queryset.order_by("detailsRefreshedAt")

        now = timezone.now()

        stale = (
            Q(detailsRefreshedAt__isnull=True)
            | Q(
                lotSold=False,
                detailsRefreshedAt__lt=now - timedelta(
                    minutes=REFRESH_INTERVAL_MINUTES
                ),
            )
            | Q(
                lotSold=True,
                detailsRefreshedAt__lt=now - timedelta(
                    minutes=SOLD_REFRESH_INTERVAL_MINUTES
                ),
            )
        )

        queryset = base.filter(stale)

        if options["unsold_only"]:
            queryset = queryset.exclude(lotSold=True)

        hours = (
            options["auction_within_hours"]
            or options["auction_within"] * 24
        )

        if hours:
            queryset = queryset.filter(
                unified_auction_date__gte=now - timedelta(days=1),
                unified_auction_date__lte=now + timedelta(
                    hours=hours
                ),
            )

        days = options["viewed_days"]

        if days:
            viewed = (
                CarView.objects
                .filter(
                    viewed_at__gte=now - timedelta(days=days)
                )
                .values_list("car_id", flat=True)
                .distinct()
            )

            queryset = queryset.filter(
                pk__in=viewed
            )

        return queryset.order_by("detailsRefreshedAt")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_lot(lot_number):
        if not lot_number:
            return None

        value = str(lot_number).rstrip("/")

        marker = "/lot/"

        if marker not in value:
            return None

        lot = value.rsplit(marker, 1)[-1]

        return lot or None

    @staticmethod
    def _vin_is_masked(vin):
        if not vin:
            return False

        cleaned = vin.strip()

        if not cleaned:
            return False

        return (
            set(cleaned) == {"*"}
            or cleaned.count("*") >= 3
        )

    @staticmethod
    def _is_sold(lot_data, dynamic):
        """
        Determine sold state from the Copart response without assuming
        one exact response shape.
        """

        values = []

        if isinstance(lot_data, dict):
            values.extend(
                [
                    lot_data.get("lotSold"),
                    lot_data.get("sold"),
                    lot_data.get("isSold"),
                    lot_data.get("lotStatus"),
                    lot_data.get("status"),
                ]
            )

        if isinstance(dynamic, dict):
            values.extend(
                [
                    dynamic.get("lotSold"),
                    dynamic.get("sold"),
                    dynamic.get("isSold"),
                    dynamic.get("lotStatus"),
                    dynamic.get("status"),
                ]
            )

        for value in values:
            if isinstance(value, bool):
                if value:
                    return True

            if isinstance(value, str):
                normalized = value.strip().lower()

                if normalized in {
                    "sold",
                    "true",
                    "yes",
                    "closed",
                    "complete",
                    "completed",
                }:
                    return True

        return False

    @staticmethod
    def _mark_gone(car):
        Car.objects.filter(pk=car.pk).update(
            detailsRefreshedAt=timezone.now()
        )

    def _count(self, *keys):
        with self._lock:
            for key in keys:
                if key:
                    self._stats[key] += 1
