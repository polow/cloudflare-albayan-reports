from concurrent.futures import ThreadPoolExecutor, as_completed
from http.cookies import SimpleCookie
import logging
import sqlite3
import os
import time
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.db.models import Case, IntegerField, Q, Value, When
from django.utils import timezone

from cars.models import Car


logger = logging.getLogger(__name__)


# ============================================================
# CONFIGURATION
# ============================================================

IAAI_COOKIE_FILE = "/var/www/carshisto/iaaicookie.txt"

DEFAULT_THREADS = 10
DEFAULT_BATCH_SIZE = 500
DEFAULT_BACKGROUND_RATIO = 10
DEFAULT_SLEEP = 30.0

# Recently-ended IAAI auctions need a short reconciliation pass because
# an unsold lot can later be returned/relisted or marked sold.
# This uses the SAME worker pool as the normal updater.
RECONCILIATION_WINDOW = timedelta(days=7)
RECONCILIATION_MIN_AGE = timedelta(hours=48)
RECONCILIATION_INTERVAL = timedelta(minutes=30)
RECONCILIATION_SLOTS = 100


# ============================================================
# REFRESH INTERVALS
# ============================================================

# Timed auctions always refresh every 30 minutes.
TIMED_INTERVAL = timedelta(minutes=30)

# Normal auctions:
# <= 2 hours       -> 30 minutes
# 2 - 6 hours      -> 2 hours
# 6 - 24 hours     -> 6 hours
# 1 - 3 days       -> 12 hours
# 3 - 7 days       -> 24 hours
# > 7 days         -> 72 hours

HOT_INTERVAL = timedelta(minutes=30)
NEAR_INTERVAL = timedelta(hours=2)
DAY_INTERVAL = timedelta(hours=6)
THREE_DAY_INTERVAL = timedelta(hours=12)
WEEK_INTERVAL = timedelta(hours=24)
FAR_INTERVAL = timedelta(hours=72)


# ============================================================
# AUCTION WINDOWS
# ============================================================

HOT_WINDOW = timedelta(hours=2)
NEAR_WINDOW = timedelta(hours=6)
DAY_WINDOW = timedelta(hours=24)
THREE_DAY_WINDOW = timedelta(days=3)
WEEK_WINDOW = timedelta(days=7)


# ============================================================
# TIMED AUCTION FIELD
# ============================================================

TIMED_FIELD_CANDIDATES = (
    "timedAuctionCloseTime",
    "timedAuctionCloseDateTime",
)


# ============================================================
# COOKIE HELPER
# ============================================================

def getIaaiCookies():
    """
    Load the existing IAAI cookies.

    This intentionally does NOT perform a login or cookie refresh.
    Your existing cookie-refresh mechanism remains responsible for
    updating iaaicookie.txt.
    """

    if not os.path.exists(IAAI_COOKIE_FILE):
        raise RuntimeError(
            f"IAAI cookie file not found: {IAAI_COOKIE_FILE}"
        )

    with open(IAAI_COOKIE_FILE, "r") as f:
        raw = f.read().strip()

    if not raw:
        raise RuntimeError(
            f"IAAI cookie file is empty: {IAAI_COOKIE_FILE}"
        )

    cookie = SimpleCookie()
    cookie.load(raw)

    return {
        key: morsel.value
        for key, morsel in cookie.items()
    }


# ============================================================
# WORKER
# ============================================================

def _recent_iaai_terminal_guard(car_id, window_seconds=7200):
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


def worker_update(car_id, audit=False):
    """
    Update one Car using the existing Car.save() mechanism.

    Capture the original price-history fields before save() so
    Car.save() can detect real changes and create a snapshot.
    """

    close_old_connections()

    try:
        car = Car.objects.get(pk=car_id)

        # ----------------------------------------------------
        # IMPORTANT:
        # Capture ORIGINAL values BEFORE car.save().
        #
        # Car.save() uses these attributes to determine whether
        # price history should be recorded.
        # ----------------------------------------------------

        car._original_decimalHighBidAmount = (
            car.decimalHighBidAmount
        )

        car._original_buyNowAmount = (
            car.buyNowAmount
        )

        car._original_lotSold = (
            car.lotSold
        )

        if audit:
            before = {
                "lot_number": car.lot_number,
                "AuctionId": car.AuctionId,
                "lotSold": car.lotSold,
                "AuctionDateTime": car.AuctionDateTime,
                "timedAuctionCloseTime": car.timedAuctionCloseTime,
                "auctionStatusDescription": car.auctionStatusDescription,
                "saleStatus": car.saleStatus,
                "currentBid": car.currentBid,
                "decimalHighBidAmount": car.decimalHighBidAmount,
                "minimumBidAmount": car.minimumBidAmount,
                "buyNowAmount": car.buyNowAmount,
                "ModifiedDateTime": car.ModifiedDateTime,
            }

        started = time.time()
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

            # Only discover a video after a successful normal update and
            # when no live terminal event superseded that update.
            if not guard_after:
                try:
                    from cars.video_utils import discover_video_for_car

                    video_result = discover_video_for_car(car)

                    if video_result == "video_saved":
                        logger.info(
                            "VIDEO SAVED | IAAI car=%s lot=%s",
                            car_id, car.lot_number,
                        )

                except Exception:
                    logger.exception(
                        "IAAI video discovery failed for car=%s",
                        car_id,
                    )

        elapsed = time.time() - started

        audit_report = None

        if audit:
            after = {
                "lot_number": car.lot_number,
                "AuctionId": car.AuctionId,
                "lotSold": car.lotSold,
                "AuctionDateTime": car.AuctionDateTime,
                "timedAuctionCloseTime": car.timedAuctionCloseTime,
                "auctionStatusDescription": car.auctionStatusDescription,
                "saleStatus": car.saleStatus,
                "currentBid": car.currentBid,
                "decimalHighBidAmount": car.decimalHighBidAmount,
                "minimumBidAmount": car.minimumBidAmount,
                "buyNowAmount": car.buyNowAmount,
                "ModifiedDateTime": car.ModifiedDateTime,
            }

            changed_fields = [
                field
                for field in before
                if before[field] != after[field]
            ]

            auction_id_changed = (
                before["AuctionId"] is not None
                and after["AuctionId"] is not None
                and str(before["AuctionId"]) != str(after["AuctionId"])
            )

            lot_sold_reverted = (
                before["lotSold"] is True
                and after["lotSold"] is False
            )

            relisted = (
                auction_id_changed
                or lot_sold_reverted
            )

            audit_report = {
                "before": before,
                "after": after,
                "changed_fields": changed_fields,
                "relisted": relisted,
                "elapsed": elapsed,
            }

        return car_id, None, audit_report

    except Exception as exc:
        logger.exception(
            "IAAI update failed for Car ID %s",
            car_id,
        )

        return car_id, str(exc), None

    finally:
        close_old_connections()

# def worker_update(car_id, audit=False):
#     """
#     Update one Car using the existing Car.save() mechanism.

#     Each worker gets a clean Django DB connection.

#     When audit=True, capture important IAAI fields before and
#     after the existing save() call.
#     """

#     close_old_connections()

#     try:
#         car = Car.objects.get(pk=car_id)

#         before = None

#         if audit:
#             before = {
#                 "lot_number": car.lot_number,
#                 "AuctionId": car.AuctionId,
#                 "lotSold": car.lotSold,
#                 "AuctionDateTime": car.AuctionDateTime,
#                 "timedAuctionCloseTime": car.timedAuctionCloseTime,
#                 "auctionStatusDescription": car.auctionStatusDescription,
#                 "saleStatus": car.saleStatus,
#                 "currentBid": car.currentBid,
#                 "minimumBidAmount": car.minimumBidAmount,
#                 "buyNowAmount": car.buyNowAmount,
#                 "ModifiedDateTime": car.ModifiedDateTime,
#             }

#         started = time.time()

#         # IMPORTANT:
#         # Keep using the existing save() implementation.
#         car.save()

#         elapsed = time.time() - started

#         audit_report = None

#         if audit:
#             after = {
#                 "lot_number": car.lot_number,
#                 "AuctionId": car.AuctionId,
#                 "lotSold": car.lotSold,
#                 "AuctionDateTime": car.AuctionDateTime,
#                 "timedAuctionCloseTime": car.timedAuctionCloseTime,
#                 "auctionStatusDescription": car.auctionStatusDescription,
#                 "saleStatus": car.saleStatus,
#                 "currentBid": car.currentBid,
#                 "minimumBidAmount": car.minimumBidAmount,
#                 "buyNowAmount": car.buyNowAmount,
#                 "ModifiedDateTime": car.ModifiedDateTime,
#             }

#             changed_fields = [
#                 field
#                 for field in before
#                 if before[field] != after[field]
#             ]

#             auction_id_changed = (
#                 before["AuctionId"] is not None
#                 and after["AuctionId"] is not None
#                 and str(before["AuctionId"]) != str(after["AuctionId"])
#             )

#             lot_sold_reverted = (
#                 before["lotSold"] is True
#                 and after["lotSold"] is False
#             )

#             relisted = auction_id_changed or lot_sold_reverted

#             audit_report = {
#                 "before": before,
#                 "after": after,
#                 "changed_fields": changed_fields,
#                 "relisted": relisted,
#                 "elapsed": elapsed,
#             }

#         return car_id, None, audit_report

#     except Exception as exc:
#         logger.exception(
#             "IAAI update failed for Car ID %s",
#             car_id,
#         )

#         return car_id, str(exc), None

#     finally:
#         close_old_connections()


# ============================================================
# MANAGEMENT COMMAND
# ============================================================

class Command(BaseCommand):

    help = (
        "Continuous priority-based IAAI car updater. "
        "Uses a single priority query plus a small background query."
    )

    # ========================================================
    # ARGUMENTS
    # ========================================================

    def add_arguments(self, parser):

        parser.add_argument(
            "--auction",
            type=str,
            default="Iaai",
        )

        parser.add_argument(
            "--threads",
            type=int,
            default=DEFAULT_THREADS,
        )

        parser.add_argument(
            "--batch",
            type=int,
            default=DEFAULT_BATCH_SIZE,
            help="Maximum cars processed per cycle. Default: 500.",
        )

        parser.add_argument(
            "--refresh-cookies",
            action="store_true",
            help="Verify the existing IAAI cookie file before starting.",
        )

        parser.add_argument(
            "--lotSold",
            type=str,
            choices=["True", "False", "Any"],
            default="False",
            help="Filter by lotSold status. Default: False.",
        )

        parser.add_argument(
            "--background-ratio",
            type=int,
            default=DEFAULT_BACKGROUND_RATIO,
            help=(
                "Percentage of each batch reserved for background cars. "
                "Default: 10."
            ),
        )

        parser.add_argument(
            "--sleep",
            type=float,
            default=DEFAULT_SLEEP,
            help=(
                "Seconds to sleep when no cars are due. "
                "Default: 30."
            ),
        )

        parser.add_argument(
            "--once",
            action="store_true",
            help="Run one batch and exit.",
        )

        parser.add_argument(
            "--stats",
            action="store_true",
            help=(
                "Print approximate due-category counts at startup. "
                "Not performed every cycle."
            ),
        )

    # ========================================================
    # VALIDATION
    # ========================================================

    def _validate_options(
        self,
        threads,
        batch_size,
        background_ratio,
    ):

        if threads < 1:
            raise ValueError(
                "--threads must be >= 1"
            )

        if batch_size < 1:
            raise ValueError(
                "--batch must be >= 1"
            )

        if not 0 <= background_ratio <= 50:
            raise ValueError(
                "--background-ratio must be between 0 and 50"
            )

    # ========================================================
    # FIND TIMED FIELD
    # ========================================================

    def _get_timed_field(self):

        field_names = {
            field.name
            for field in Car._meta.get_fields()
            if hasattr(field, "name")
        }

        for field_name in TIMED_FIELD_CANDIDATES:

            if field_name in field_names:
                return field_name

        return None

    # ========================================================
    # BASE QUERY
    # ========================================================

    def _base_queryset(
        self,
        auction,
        lot_sold,
    ):
        """
        Common inventory filter.

        IMPORTANT:
        Do not evaluate this queryset here.
        It remains lazy and is used to build the actual
        PostgreSQL query later.
        """

        qs = Car.objects.filter(
            auction=auction
        )

        if lot_sold != "Any":

            qs = qs.filter(
                lotSold=(lot_sold == "True")
            )

        return qs

    # ========================================================
    # LAST UPDATE CONDITION
    # ========================================================

    @staticmethod
    def _due_condition(
        now,
        interval,
    ):
        """
        Car is due if its database last-update timestamp is missing
        or is at least the configured interval old.
        """

        cutoff = now - interval

        return (
            Q(updated_at__isnull=True)
            |
            Q(updated_at__lte=cutoff)
        )

    # ========================================================
    # BUILD PRIORITY CONDITION
    # ========================================================

    def _build_due_condition(
        self,
        now,
        timed_field,
    ):
        """
        Build ONE combined database condition covering all
        refresh schedules.

        This is the key optimization.

        Instead of:

            count timed
            count hot
            count near
            count day
            count 3day
            count week
            count background

        we ask PostgreSQL for the cars that are actually due.
        """

        hot_end = now + HOT_WINDOW
        near_end = now + NEAR_WINDOW
        day_end = now + DAY_WINDOW
        three_day_end = now + THREE_DAY_WINDOW
        week_end = now + WEEK_WINDOW

        timed_condition = (
            Q(
                **{
                    f"{timed_field}__isnull": False
                }
            )
            &
            self._due_condition(
                now,
                TIMED_INTERVAL,
            )
        )

        hot_condition = (
            Q(
                **{
                    f"{timed_field}__isnull": True
                }
            )
            &
            Q(
                AuctionDateTime__isnull=False
            )
            &
            Q(
                AuctionDateTime__gte=now
            )
            &
            Q(
                AuctionDateTime__lte=hot_end
            )
            &
            self._due_condition(
                now,
                HOT_INTERVAL,
            )
        )

        near_condition = (
            Q(
                **{
                    f"{timed_field}__isnull": True
                }
            )
            &
            Q(
                AuctionDateTime__gt=hot_end
            )
            &
            Q(
                AuctionDateTime__lte=near_end
            )
            &
            self._due_condition(
                now,
                NEAR_INTERVAL,
            )
        )

        day_condition = (
            Q(
                **{
                    f"{timed_field}__isnull": True
                }
            )
            &
            Q(
                AuctionDateTime__gt=near_end
            )
            &
            Q(
                AuctionDateTime__lte=day_end
            )
            &
            self._due_condition(
                now,
                DAY_INTERVAL,
            )
        )

        three_day_condition = (
            Q(
                **{
                    f"{timed_field}__isnull": True
                }
            )
            &
            Q(
                AuctionDateTime__gt=day_end
            )
            &
            Q(
                AuctionDateTime__lte=three_day_end
            )
            &
            self._due_condition(
                now,
                THREE_DAY_INTERVAL,
            )
        )

        week_condition = (
            Q(
                **{
                    f"{timed_field}__isnull": True
                }
            )
            &
            Q(
                AuctionDateTime__gt=three_day_end
            )
            &
            Q(
                AuctionDateTime__lte=week_end
            )
            &
            self._due_condition(
                now,
                WEEK_INTERVAL,
            )
        )

        background_condition = (
            Q(
                **{
                    f"{timed_field}__isnull": True
                }
            )
            &
            (
                Q(
                    AuctionDateTime__gt=week_end
                )
                |
                Q(
                    AuctionDateTime__isnull=True
                )
            )
            &
            self._due_condition(
                now,
                FAR_INTERVAL,
            )
        )

        return (
            timed_condition
            |
            hot_condition
            |
            near_condition
            |
            day_condition
            |
            three_day_condition
            |
            week_condition
            |
            background_condition
        )

    # ========================================================
    # PRIORITY ANNOTATION
    # ========================================================

    def _priority_expression(
        self,
        now,
        timed_field,
    ):
        """
        PostgreSQL calculates the priority.

        0 = timed
        1 = <=2h
        2 = 2-6h
        3 = 6-24h
        4 = 1-3d
        5 = 3-7d
        6 = background
        """

        hot_end = now + HOT_WINDOW
        near_end = now + NEAR_WINDOW
        day_end = now + DAY_WINDOW
        three_day_end = now + THREE_DAY_WINDOW
        week_end = now + WEEK_WINDOW

        timed_condition = Q(
            **{
                f"{timed_field}__isnull": False
            }
        )

        hot_condition = (
            Q(
                **{
                    f"{timed_field}__isnull": True
                }
            )
            &
            Q(
                AuctionDateTime__isnull=False
            )
            &
            Q(
                AuctionDateTime__gte=now
            )
            &
            Q(
                AuctionDateTime__lte=hot_end
            )
        )

        near_condition = (
            Q(
                **{
                    f"{timed_field}__isnull": True
                }
            )
            &
            Q(
                AuctionDateTime__gt=hot_end
            )
            &
            Q(
                AuctionDateTime__lte=near_end
            )
        )

        day_condition = (
            Q(
                **{
                    f"{timed_field}__isnull": True
                }
            )
            &
            Q(
                AuctionDateTime__gt=near_end
            )
            &
            Q(
                AuctionDateTime__lte=day_end
            )
        )

        three_day_condition = (
            Q(
                **{
                    f"{timed_field}__isnull": True
                }
            )
            &
            Q(
                AuctionDateTime__gt=day_end
            )
            &
            Q(
                AuctionDateTime__lte=three_day_end
            )
        )

        week_condition = (
            Q(
                **{
                    f"{timed_field}__isnull": True
                }
            )
            &
            Q(
                AuctionDateTime__gt=three_day_end
            )
            &
            Q(
                AuctionDateTime__lte=week_end
            )
        )

        return Case(
            When(
                timed_condition,
                then=Value(0),
            ),
            When(
                hot_condition,
                then=Value(1),
            ),
            When(
                near_condition,
                then=Value(2),
            ),
            When(
                day_condition,
                then=Value(3),
            ),
            When(
                three_day_condition,
                then=Value(4),
            ),
            When(
                week_condition,
                then=Value(5),
            ),
            default=Value(6),
            output_field=IntegerField(),
        )

    # ========================================================
    # SELECT PRIORITY IDS
    # ========================================================

    def _select_priority_ids(
        self,
        base_qs,
        now,
        timed_field,
        limit,
        exclude_ids=None,
    ):
        """
        ONE database query.

        PostgreSQL determines:
          - which cars are due
          - their priority
          - their ordering
          - the LIMIT

        We only bring the required IDs back to Python.
        """

        if limit <= 0:
            return []

        # Refill must skip cars already selected for this batch.
        if exclude_ids:
            base_qs = base_qs.exclude(pk__in=exclude_ids)

        due_condition = (
            self._build_due_condition(
                now,
                timed_field,
            )
        )

        priority = (
            self._priority_expression(
                now,
                timed_field,
            )
        )

        qs = (
            base_qs
            .filter(due_condition)
            .annotate(
                scheduler_priority=priority
            )
            .order_by(
                "scheduler_priority",
                "updated_at",
                "AuctionDateTime",
                "pk",
            )
            .values_list(
                "id",
                flat=True,
            )[:limit]
        )

        # IMPORTANT:
        # Only this small LIMIT queryset is evaluated.
        return list(qs)

    # ========================================================
    # SELECT BACKGROUND IDS
    # ========================================================

    def _select_background_ids(
        self,
        base_qs,
        now,
        timed_field,
        limit,
    ):
        """
        Separate tiny query for the reserved background slots.

        Background means:
          - no timed auction
          - auction > 7 days away
          OR
          - no AuctionDateTime

        Refresh interval is 72 hours.
        """

        if limit <= 0:
            return []

        week_end = now + WEEK_WINDOW

        background_condition = (
            Q(
                **{
                    f"{timed_field}__isnull": True
                }
            )
            &
            (
                Q(
                    AuctionDateTime__gt=week_end
                )
                |
                Q(
                    AuctionDateTime__isnull=True
                )
            )
            &
            self._due_condition(
                now,
                FAR_INTERVAL,
            )
        )

        qs = (
            base_qs
            .filter(background_condition)
            .order_by(
                "updated_at",
                "pk",
            )
            .values_list(
                "id",
                flat=True,
            )[:limit]
        )

        # This is intentionally tiny.
        return list(qs)

    # ========================================================
    # RECENTLY-ENDED / UNSOLD RECONCILIATION
    # ========================================================

    def _select_reconciliation_ids(
        self,
        base_qs,
        now,
        limit,
    ):
        """
        Select a small number of recently-ended, currently-unsold IAAI
        cars for reconciliation.

        Purpose:
          - An auction can end while lotSold is still False.
          - IAAI may later mark it Sold.
          - IAAI may instead return/relist the same lot with a new
            AuctionDateTime.
          - The normal priority scheduler intentionally focuses on
            upcoming auctions, so past AuctionDateTime values need this
            separate reconciliation path.

        Safety:
          - Only the last RECONCILIATION_WINDOW is considered.
          - ModifiedDateTime provides a 30-minute cooldown so an
            unchanged unsold lot is not hammered every cycle.
          - Only IDs are fetched here.
          - The caller submits these IDs to the SAME existing executor.
        """

        if limit <= 0:
            return []

        ended_cutoff = now - RECONCILIATION_WINDOW
        recent_cutoff = now - RECONCILIATION_MIN_AGE
        refresh_cutoff = now - RECONCILIATION_INTERVAL

        qs = (
            Car.objects
            .filter(
                auction="Iaai",
                lotSold=False,
                AuctionDateTime__isnull=False,
                AuctionDateTime__gte=ended_cutoff,
                AuctionDateTime__lt=recent_cutoff,
                updated_at__lte=refresh_cutoff,
            )
            .order_by(
                "AuctionDateTime",
                "pk",
            )
            .values_list(
                "id",
                flat=True,
            )[:limit]
        )

        return list(qs)

    # ========================================================
    # SELECT COMPLETE BATCH
    # ========================================================

    def _select_batch(
        self,
        base_qs,
        now,
        timed_field,
        batch_size,
        background_ratio,
    ):
        """
        Select:

            90% priority
            10% background

        by default.

        If there aren't enough background cars, priority cars
        fill the remaining slots.
        """

        if batch_size <= 0:
            return [], 0, 0

        # Reserve a very small slice for recently-ended
        # reconciliation. This is NOT a second worker pool.
        reconciliation_slots = min(
            RECONCILIATION_SLOTS,
            batch_size,
        )

        # Calculate reserved background slots.
        if background_ratio > 0:

            background_slots = int(
                batch_size
                * background_ratio
                / 100
            )

            if background_slots < 1:
                background_slots = 1

        else:
            background_slots = 0

        background_slots = min(
            background_slots,
            max(0, batch_size - reconciliation_slots),
        )

        priority_slots = (
            batch_size
            - background_slots
            - reconciliation_slots
        )

        # ----------------------------------------------------
        # Query 1:
        # Priority / urgent cars.
        # ----------------------------------------------------

        priority_ids = (
            self._select_priority_ids(
                base_qs=base_qs,
                now=now,
                timed_field=timed_field,
                limit=priority_slots,
            )
        )

        # ----------------------------------------------------
        # Query 2:
        # Background cars.
        # ----------------------------------------------------

        background_ids = (
            self._select_background_ids(
                base_qs=base_qs,
                now=now,
                timed_field=timed_field,
                limit=background_slots,
            )
        )

        # ----------------------------------------------------
        # Query 3:
        # Recently-ended / unsold reconciliation.
        # ----------------------------------------------------

        reconciliation_ids = (
            self._select_reconciliation_ids(
                base_qs=base_qs,
                now=now,
                limit=reconciliation_slots,
            )
        )

        logger.info(
            "Reconciliation IDs: %s",
            ",".join(str(car_id) for car_id in reconciliation_ids)
            if reconciliation_ids
            else "none",
        )

        selected = []

        seen = set()

        # Priority first.
        for car_id in priority_ids:

            if car_id in seen:
                continue

            seen.add(car_id)
            selected.append(car_id)

        # Then reconciliation.
        for car_id in reconciliation_ids:

            if car_id in seen:
                continue

            seen.add(car_id)
            selected.append(car_id)

        # Then background.
        for car_id in background_ids:

            if car_id in seen:
                continue

            seen.add(car_id)
            selected.append(car_id)

        # ----------------------------------------------------
        # If any reserved category was short, fill the unused
        # slots with additional priority cars.
        # ----------------------------------------------------

        remaining = (
            batch_size
            - len(selected)
        )

        extra_priority_count = 0

        if remaining > 0:

            extra_priority_ids = (
                self._select_priority_ids(
                    base_qs=base_qs,
                    now=now,
                    timed_field=timed_field,
                    limit=remaining,
                    exclude_ids=seen,
                )
            )

            for car_id in extra_priority_ids:

                if car_id in seen:
                    continue

                seen.add(car_id)
                selected.append(car_id)
                extra_priority_count += 1

                if len(selected) >= batch_size:
                    break

        return (
            selected,
            len(priority_ids) + extra_priority_count,
            len(background_ids),
            len(reconciliation_ids),
            reconciliation_ids,
        )

    # ========================================================
    # OPTIONAL STARTUP STATS
    # ========================================================

    def _print_startup_stats(
        self,
        base_qs,
        now,
        timed_field,
    ):
        """
        Optional diagnostics.

        This is deliberately NOT called every cycle.
        """

        hot_end = now + HOT_WINDOW
        near_end = now + NEAR_WINDOW
        day_end = now + DAY_WINDOW
        three_day_end = now + THREE_DAY_WINDOW
        week_end = now + WEEK_WINDOW

        not_timed = {
            f"{timed_field}__isnull": True
        }

        timed = (
            base_qs
            .filter(
                **{
                    f"{timed_field}__isnull": False
                }
            )
            .filter(
                self._due_condition(
                    now,
                    TIMED_INTERVAL,
                )
            )
            .count()
        )

        hot = (
            base_qs
            .filter(**not_timed)
            .filter(
                AuctionDateTime__gte=now,
                AuctionDateTime__lte=hot_end,
            )
            .filter(
                self._due_condition(
                    now,
                    HOT_INTERVAL,
                )
            )
            .count()
        )

        near = (
            base_qs
            .filter(**not_timed)
            .filter(
                AuctionDateTime__gt=hot_end,
                AuctionDateTime__lte=near_end,
            )
            .filter(
                self._due_condition(
                    now,
                    NEAR_INTERVAL,
                )
            )
            .count()
        )

        day = (
            base_qs
            .filter(**not_timed)
            .filter(
                AuctionDateTime__gt=near_end,
                AuctionDateTime__lte=day_end,
            )
            .filter(
                self._due_condition(
                    now,
                    DAY_INTERVAL,
                )
            )
            .count()
        )

        three_day = (
            base_qs
            .filter(**not_timed)
            .filter(
                AuctionDateTime__gt=day_end,
                AuctionDateTime__lte=three_day_end,
            )
            .filter(
                self._due_condition(
                    now,
                    THREE_DAY_INTERVAL,
                )
            )
            .count()
        )

        week = (
            base_qs
            .filter(**not_timed)
            .filter(
                AuctionDateTime__gt=three_day_end,
                AuctionDateTime__lte=week_end,
            )
            .filter(
                self._due_condition(
                    now,
                    WEEK_INTERVAL,
                )
            )
            .count()
        )

        background = (
            base_qs
            .filter(**not_timed)
            .filter(
                Q(
                    AuctionDateTime__gt=week_end
                )
                |
                Q(
                    AuctionDateTime__isnull=True
                )
            )
            .filter(
                self._due_condition(
                    now,
                    FAR_INTERVAL,
                )
            )
            .count()
        )

        message = (
            f"TIMED={timed} | "
            f"<=2H={hot} | "
            f"2-6H={near} | "
            f"6-24H={day} | "
            f"1-3D={three_day} | "
            f"3-7D={week} | "
            f">7D/BACKGROUND={background}"
        )

        self.stdout.write(
            f"📊 Startup due counts: {message}"
        )

        logger.info(
            "Startup due counts: %s",
            message,
        )

    # ========================================================
    # RUN WORKERS
    # ========================================================

    def _run_batch(
        self,
        executor,
        car_ids,
        reconciliation_ids=None,
    ):
        """
        Submit selected IDs to the existing worker pool.

        Only reconciliation cars receive detailed before/after auditing.
        """

        if not car_ids:
            return 0, 0, []

        success = 0
        failed = 0

        reconciliation_set = set(
            reconciliation_ids or []
        )

        audit_reports = []

        futures = {
            executor.submit(
                worker_update,
                car_id,
                car_id in reconciliation_set,
            ): car_id
            for car_id in car_ids
        }

        for future in as_completed(futures):

            car_id = futures[future]

            try:
                result_id, error, audit_report = future.result()

            except Exception as exc:

                failed += 1

                logger.exception(
                    "Worker crashed for Car ID %s",
                    car_id,
                )

                self.stderr.write(
                    self.style.ERROR(
                        f"❌ Worker error for {car_id}: {exc}"
                    )
                )

                continue

            if error:

                failed += 1

                self.stderr.write(
                    self.style.ERROR(
                        f"❌ Car {result_id}: {error}"
                    )
                )

            else:

                success += 1

                if audit_report is not None:

                    audit_reports.append(
                        audit_report
                    )

                    before = audit_report["before"]
                    after = audit_report["after"]
                    changed = audit_report["changed_fields"]

                    if audit_report["relisted"]:
                        result_label = "RELISTED"
                    elif changed:
                        result_label = "CHANGED"
                    else:
                        result_label = "UNCHANGED"

                    logger.info(
                        "Reconciliation audit | "
                        "id=%s | lot=%s | result=%s | "
                        "sold=%s->%s | "
                        "auctionDate=%s->%s | "
                        "timedClose=%s->%s | "
                        "auctionStatus=%s->%s | "
                        "saleStatus=%s->%s | "
                        "currentBid=%s->%s | "
                        "minimumBid=%s->%s | "
                        "buyNow=%s->%s | "
                        "modified=%s->%s | "
                        "changed=%s | elapsed=%.2fs",
                        result_id,
                        before["lot_number"],
                        result_label,
                        before["lotSold"],
                        after["lotSold"],
                        before["AuctionDateTime"],
                        after["AuctionDateTime"],
                        before["timedAuctionCloseTime"],
                        after["timedAuctionCloseTime"],
                        before["auctionStatusDescription"],
                        after["auctionStatusDescription"],
                        before["saleStatus"],
                        after["saleStatus"],
                        before["currentBid"],
                        after["currentBid"],
                        before["minimumBidAmount"],
                        after["minimumBidAmount"],
                        before["buyNowAmount"],
                        after["buyNowAmount"],
                        before["ModifiedDateTime"],
                        after["ModifiedDateTime"],
                        ",".join(changed) if changed else "none",
                        audit_report["elapsed"],
                    )

        return success, failed, audit_reports


    # ========================================================
    # HANDLE
    # ========================================================

    def handle(
        self,
        *args,
        **options,
    ):

        auction = options["auction"]
        threads = options["threads"]
        batch_size = options["batch"]
        refresh_cookies = options["refresh_cookies"]
        lot_sold = options["lotSold"]
        background_ratio = options["background_ratio"]
        sleep_seconds = options["sleep"]
        once = options["once"]
        show_stats = options["stats"]

        # ----------------------------------------------------
        # Validate
        # ----------------------------------------------------

        try:

            self._validate_options(
                threads=threads,
                batch_size=batch_size,
                background_ratio=background_ratio,
            )

        except ValueError as exc:

            self.stderr.write(
                self.style.ERROR(
                    str(exc)
                )
            )

            return

        # ----------------------------------------------------
        # Find timed auction field
        # ----------------------------------------------------

        timed_field = (
            self._get_timed_field()
        )

        if not timed_field:

            self.stderr.write(
                self.style.ERROR(
                    "Could not find timed auction field. "
                    f"Expected one of: "
                    f"{', '.join(TIMED_FIELD_CANDIDATES)}"
                )
            )

            return

        self.stdout.write(
            self.style.SUCCESS(
                f"Using timed auction field: "
                f"{timed_field}"
            )
        )

        # ----------------------------------------------------
        # Cookie handling
        # ----------------------------------------------------

        if refresh_cookies:

            self.stdout.write(
                self.style.WARNING(
                    "🔑 Checking existing IAAI cookies..."
                )
            )

            try:

                getIaaiCookies()

                self.stdout.write(
                    self.style.SUCCESS(
                        "✅ IAAI cookies loaded"
                    )
                )

            except Exception as exc:

                logger.exception(
                    "Unable to load IAAI cookies"
                )

                self.stderr.write(
                    self.style.ERROR(
                        f"❌ Cookie error: {exc}"
                    )
                )

                return

        else:

            self.stdout.write(
                self.style.WARNING(
                    "⚠️ Using existing IAAI cookies "
                    "(no refresh)"
                )
            )

        # ----------------------------------------------------
        # Startup
        # ----------------------------------------------------

        self.stdout.write(
            self.style.SUCCESS(
                "🚀 IAAI priority scheduler started"
            )
        )

        self.stdout.write(
            f"Threads: {threads}"
        )

        self.stdout.write(
            f"Batch: {batch_size}"
        )

        self.stdout.write(
            f"Background: {background_ratio}%"
        )

        self.stdout.write(
            "Schedule:"
        )

        self.stdout.write(
            "  TIMED       = every 30 minutes"
        )

        self.stdout.write(
            "  <= 2 HOURS  = every 30 minutes"
        )

        self.stdout.write(
            "  2-6 HOURS   = every 2 hours"
        )

        self.stdout.write(
            "  6-24 HOURS  = every 6 hours"
        )

        self.stdout.write(
            "  1-3 DAYS    = every 12 hours"
        )

        self.stdout.write(
            "  3-7 DAYS    = every 24 hours"
        )

        self.stdout.write(
            "  >7 DAYS     = every 72 hours"
        )

        logger.info(
            "Starting optimized IAAI scheduler | "
            "auction=%s | lotSold=%s | threads=%d | "
            "batch=%d | background=%d%%",
            auction,
            lot_sold,
            threads,
            batch_size,
            background_ratio,
        )

        # ----------------------------------------------------
        # Base queryset
        # ----------------------------------------------------

        base_qs = self._base_queryset(
            auction=auction,
            lot_sold=lot_sold,
        )

        # ----------------------------------------------------
        # Optional diagnostics.
        #
        # This is only once at startup, NOT every cycle.
        # ----------------------------------------------------

        if show_stats:

            stats_now = timezone.now()

            self.stdout.write(
                "\n📊 Calculating startup statistics..."
            )

            self._print_startup_stats(
                base_qs=base_qs,
                now=stats_now,
                timed_field=timed_field,
            )

        # ----------------------------------------------------
        # Counters
        # ----------------------------------------------------

        total_success = 0
        total_failed = 0
        cycle = 0

        # ----------------------------------------------------
        # Thread pool
        # ----------------------------------------------------

        with ThreadPoolExecutor(
            max_workers=threads
        ) as executor:

            while True:

                cycle += 1

                cycle_start = time.time()

                now = timezone.now()

                # ------------------------------------------------
                # SELECT NEXT BATCH
                #
                # This performs the normal priority/background
                # selection plus one small reconciliation query.
                #
                # All resulting IDs still use the SAME worker pool.
                # ------------------------------------------------

                (
                    car_ids,
                    priority_count,
                    background_count,
                    reconciliation_count,
                    reconciliation_ids,
                ) = self._select_batch(
                    base_qs=base_qs,
                    now=now,
                    timed_field=timed_field,
                    batch_size=batch_size,
                    background_ratio=background_ratio,
                )

                # ------------------------------------------------
                # Nothing due
                # ------------------------------------------------

                if not car_ids:

                    self.stdout.write(
                        f"\n⏸ Cycle {cycle}: "
                        "nothing due."
                    )

                    if once:

                        self.stdout.write(
                            self.style.SUCCESS(
                                "One-shot mode complete."
                            )
                        )

                        break

                    self.stdout.write(
                        f"Sleeping {sleep_seconds:g}s..."
                    )

                    time.sleep(
                        sleep_seconds
                    )

                    continue

                # ------------------------------------------------
                # Batch information
                # ------------------------------------------------

                self.stdout.write(
                    f"\n🔄 Cycle {cycle} | "
                    f"{now.isoformat()}"
                )

                self.stdout.write(
                    f"Selected {len(car_ids)} cars | "
                    f"priority={priority_count} | "
                    f"reconciliation={reconciliation_count} | "
                    f"background={background_count}"
                )

                logger.info(
                    "Cycle %d selected %d cars | "
                    "priority=%d | reconciliation=%d | background=%d",
                    cycle,
                    len(car_ids),
                    priority_count,
                    reconciliation_count,
                    background_count,
                )

                # ------------------------------------------------
                # Run workers
                # ------------------------------------------------

                self.stdout.write(
                    f"🚗 Updating {len(car_ids)} cars "
                    f"with {threads} threads..."
                )

                success, failed, reconciliation_reports = (
                    self._run_batch(
                        executor=executor,
                        car_ids=car_ids,
                        reconciliation_ids=reconciliation_ids,
                    )
                )
                total_success += success
                total_failed += failed

                if reconciliation_reports:

                    reconciliation_changed = sum(
                        bool(report["changed_fields"])
                        for report in reconciliation_reports
                    )

                    reconciliation_relisted = sum(
                        bool(report["relisted"])
                        for report in reconciliation_reports
                    )

                    reconciliation_unchanged = (
                        len(reconciliation_reports)
                        - reconciliation_changed
                    )

                    logger.info(
                        "Reconciliation summary | "
                        "cycle=%d | checked=%d | "
                        "changed=%d | relisted=%d | "
                        "unchanged=%d",
                        cycle,
                        len(reconciliation_reports),
                        reconciliation_changed,
                        reconciliation_relisted,
                        reconciliation_unchanged,
                    )

                    self.stdout.write(
                        "🔎 Reconciliation: "
                        f"checked={len(reconciliation_reports)} | "
                        f"changed={reconciliation_changed} | "
                        f"relisted={reconciliation_relisted} | "
                        f"unchanged={reconciliation_unchanged}"
                    )

                elapsed = (
                    time.time()
                    - cycle_start
                )

                self.stdout.write(
                    self.style.SUCCESS(
                        f"✅ Cycle {cycle} complete | "
                        f"time={elapsed:.1f}s | "
                        f"success={success} | "
                        f"failed={failed} | "
                        f"total_success={total_success} | "
                        f"total_failed={total_failed}"
                    )
                )

                logger.info(
                    "Cycle %d complete | "
                    "elapsed=%.1fs | "
                    "success=%d | "
                    "failed=%d | "
                    "total_success=%d | "
                    "total_failed=%d",
                    cycle,
                    elapsed,
                    success,
                    failed,
                    total_success,
                    total_failed,
                )

                # ------------------------------------------------
                # One-shot mode
                # ------------------------------------------------

                if once:

                    self.stdout.write(
                        self.style.SUCCESS(
                            "🎯 One-shot mode complete."
                        )
                    )

                    break

                # ------------------------------------------------
                # IMPORTANT:
                #
                # DO NOT reuse the selected IDs.
                #
                # Car.save() may have changed:
                #
                #   AuctionDateTime
                #   ModifiedDateTime
                #   timedAuctionCloseTime
                #
                # Therefore the next loop queries PostgreSQL
                # again using the current database state.
                # ------------------------------------------------

                close_old_connections()

        # ----------------------------------------------------
        # STOP
        # ----------------------------------------------------

        self.stdout.write(
            self.style.SUCCESS(
                "🎉 IAAI scheduler stopped | "
                f"Successful={total_success} | "
                f"Failed={total_failed}"
            )
        )

