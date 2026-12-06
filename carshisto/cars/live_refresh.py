"""On-demand background refresh of Copart price/sold status.

When a visitor opens a Copart car detail page and the car has not been
refreshed in the last REFRESH_INTERVAL_MINUTES (SOLD_REFRESH_INTERVAL_MINUTES
once the lot is sold), a daemon thread refetches the lot from Copart's public
lot-details endpoint plus the dynamic bid endpoint, replaying the session
stored by `manage.py update_copart` (see cars/copart/session.py). The current
request is never blocked; the next visitor sees the updated data.

The refresh only writes to the database when the response contains an
unmasked VIN — a masked VIN (``...******``) means the stored session is
stale, in which case nothing is persisted. No browser re-login is ever
triggered from the web process; failures back off instead, so a stale session
cannot turn every page view into an outbound Copart request.
"""

import logging
import re
import threading
import time
from datetime import timedelta

import requests
from django.db import close_old_connections, connection
from django.db.models import Q
from django.utils import timezone

logger = logging.getLogger(__name__)

REFRESH_INTERVAL_MINUTES = 15
# A sold lot's price is final, but Copart keeps publishing it (and can still
# move the buy-now figure when the seller rejects the final bid), so sold lots
# are re-read far less often than live ones.
SOLD_REFRESH_INTERVAL_MINUTES = 720
REQUEST_TIMEOUT = 20
# Each refresh holds a thread, its own Postgres connection and a socket to
# Copart for up to REQUEST_TIMEOUT seconds. Unbounded, a burst of traffic on
# stale detail pages starts one per view, exhausts the connection pool and takes
# the worker with it (nginx then answers 502). Visitors over the cap simply skip
# the refresh - it is opportunistic, and the next visitor retries.
MAX_CONCURRENT_REFRESHES = 4
_slots = threading.BoundedSemaphore(MAX_CONCURRENT_REFRESHES)
# When the stored session is stale every lot fails the same way, so back off
# process-wide instead of retrying once per page view.
FAILURE_BACKOFF_SECONDS = 600
_backoff_until = 0.0


def _extract_lot_number(lot_url):
    m = re.search(r"/lot/(\d+)", str(lot_url or ""))
    return m.group(1) if m else None


def _refresh_interval(sold):
    return (
        SOLD_REFRESH_INTERVAL_MINUTES if sold else REFRESH_INTERVAL_MINUTES
    )


def _set_backoff(active):
    global _backoff_until
    _backoff_until = (
        time.monotonic() + FAILURE_BACKOFF_SECONDS if active else 0.0
    )


def maybe_refresh_copart(car):
    """Schedule a background price/sold refresh for a Copart car if stale."""
    if str(car.auction or "").lower() != "copart":
        return
    if not _extract_lot_number(car.lot_number):
        return
    cutoff = timezone.now() - timedelta(
        minutes=_refresh_interval(car.lotSold)
    )
    if car.detailsRefreshedAt and car.detailsRefreshedAt > cutoff:
        return
    if time.monotonic() < _backoff_until:
        return
    if not _slots.acquire(blocking=False):
        logger.info(
            "Copart refresh skipped for pk=%s: %d already running",
            car.pk, MAX_CONCURRENT_REFRESHES,
        )
        return
    try:
        threading.Thread(
            target=_refresh_copart,
            args=(car.pk, bool(car.lotSold)),
            daemon=True,
        ).start()
    except Exception:
        _slots.release()
        raise


def _fetch_json(url, cookie, user_agent, lot):
    """GET a Copart JSON endpoint, or None when the answer is not usable."""
    response = requests.get(
        url,
        headers={"Cookie": cookie, "User-Agent": user_agent},
        timeout=REQUEST_TIMEOUT,
    )
    if (
        response.status_code != 200
        or not str(response.headers.get("Content-Type", "")).startswith(
            "application/json"
        )
    ):
        logger.info(
            "Copart refresh for lot %s: non-JSON response from %s "
            "(status=%s content-type=%s bytes=%s challenge=%s)",
            lot,
            url,
            response.status_code,
            response.headers.get("Content-Type"),
            len(response.content),
            "_Incapsula_Resource" in response.text,
        )
        return None
    payload = response.json()
    if payload.get("returnCode") != 1:
        return None
    return (payload.get("data") or {}).get("lotDetails")


def _refresh_copart(pk, sold=False):
    from cars.models import Car, CarPriceSnapshot
    from cars.copart.prices import (
        apply_lot_prices, dynamic_from_lot, vin_is_masked,
    )
    from cars.copart.session import load_session

    claimed_from = None
    claimed_ok = False
    fetch_failed = False
    try:
        close_old_connections()

        cutoff = timezone.now() - timedelta(minutes=_refresh_interval(sold))
        claimed_from = (
            Car.objects.filter(pk=pk)
            .values_list("detailsRefreshedAt", flat=True)
            .first()
        )
        # Atomic claim so concurrent visitors don't trigger duplicate fetches:
        # only one thread can move detailsRefreshedAt past the cutoff.
        claimed = (
            Car.objects.filter(pk=pk, auction__iexact="Copart")
            .filter(
                Q(detailsRefreshedAt__isnull=True)
                | Q(detailsRefreshedAt__lt=cutoff)
            )
            .update(detailsRefreshedAt=timezone.now())
        )
        if not claimed:
            return
        claimed_ok = True

        car = Car.objects.get(pk=pk)
        lot = _extract_lot_number(car.lot_number)
        if not lot:
            return

        session = load_session()
        if not session:
            logger.info(
                "Copart refresh for lot %s: no stored session, run "
                "manage.py update_copart",
                lot,
            )
            fetch_failed = True
            return
        cookie, user_agent = session

        lot_data = _fetch_json(
            f"https://www.copart.com/public/data/lotdetails/solr/{lot}",
            cookie, user_agent, lot,
        )
        if lot_data is None:
            fetch_failed = True
            return

        # A masked VIN means the stored cookies are stale — do not trust or
        # persist any of this data. update_copart will refresh the cookies.
        if vin_is_masked(lot_data):
            logger.info("Copart refresh for lot %s: masked VIN, skipping", lot)
            fetch_failed = True
            return

        # The bid state lives behind its own endpoint, which stays accurate
        # after the hammer falls: currentBid is then the sold price, and
        # buyTodayBid the higher buy-now the seller wants when the final bid
        # was rejected. Fall back to the copy embedded in the solr response.
        dynamic = _fetch_json(
            f"https://www.copart.com/data/lotdetails/dynamic/{lot}",
            cookie, user_agent, lot,
        )
        if dynamic is None:
            dynamic = dynamic_from_lot(lot_data)

        apply_lot_prices(
            pk, lot_data, dynamic, CarPriceSnapshot.SOURCE_LIVE,
        )
    except Exception:
        fetch_failed = True
        logger.warning("Copart live refresh failed for pk=%s", pk, exc_info=True)
    finally:
        if fetch_failed and claimed_ok:
            # The claim bumped detailsRefreshedAt before the fetch; give the
            # old timestamp back so the lot is retried once the backoff
            # expires instead of looking fresh with unrefreshed data.
            try:
                Car.objects.filter(pk=pk).update(
                    detailsRefreshedAt=claimed_from
                )
            except Exception:
                logger.warning(
                    "Could not release Copart refresh claim for pk=%s", pk
                )
        if claimed_ok:
            _set_backoff(fetch_failed)
        # This thread owns its own connection; hand it back before exiting.
        connection.close()
        _slots.release()
