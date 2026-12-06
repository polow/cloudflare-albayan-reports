
"""Recording and reading the per-lot price timeline.

Copart and IAAI report the same two numbers under different columns, so every
write path funnels through :func:`record_price_snapshot`, which appends a row
only when an observed value actually moved.

Price snapshots are retained permanently. No automatic pruning or deletion
is performed, preserving the complete historical auction price timeline.

The detail page and API show the newest five snapshots by default, but older
observations remain available in the database.
"""

import logging
from decimal import Decimal, InvalidOperation

from django.utils import timezone

logger = logging.getLogger(__name__)

# Number of snapshots displayed by default.
# This does NOT limit database retention.
HISTORY_LIMIT = 5


def _money(value):
    """Auction feeds send floats, blank strings, 'None' and Decimals alike."""
    if value is None:
        return None

    s = str(value).strip()

    if not s or s.lower() in ('none', 'nan', 'null'):
        return None

    try:
        amount = Decimal(s).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        return None

    return amount if amount > 0 else None


def _bool(value):
    if isinstance(value, str):
        return value.strip().lower() in ('true', '1', 'yes', 't')

    return bool(value)


def copart_prices(current_bid, hb, buy_today_bid, bnp):
    """(bid, buy_now) for Copart, preferring the dynamic bid endpoint.

    ``currentBid`` is the live bid and, once the lot is sold, the sold price;
    ``buyTodayBid`` carries the buy-now the seller wants when the final bid was
    rejected. Both fall back to the static ``hb`` / ``bnp`` figures.
    """
    return (
        _money(current_bid) or _money(hb),
        _money(buy_today_bid) or _money(bnp),
    )


def prices_from_car(car):
    """(current_bid, buy_now, sold) for a Car row, whichever auction it is."""
    if (car.auction or '').lower() == 'iaai':
        bid = _money(car.decimalHighBidAmount)
        buy_now = _money(car.buyNowAmount)
    else:
        bid, buy_now = copart_prices(
            car.currentBid,
            car.hb,
            car.buyTodayBid,
            car.bnp,
        )

    return bid, buy_now, _bool(car.lotSold)


def record_price_snapshot(
    car_id,
    current_bid,
    buy_now,
    sold,
    source,
    last_sale_price=None,
):
    """Append a changed price observation, including a known sale price.

    ``last_sale_price`` is Copart's last completed sale price (ahb), not a
    live bid. Missing/invalid values never erase a sale price already in the
    snapshot timeline.

    All snapshots are retained permanently. Duplicate observations are
    suppressed by comparing against the latest snapshot.

    Never raises: snapshot failure must not fail a scrape.
    """
    from cars.models import CarPriceSnapshot

    current_bid = _money(current_bid)
    buy_now = _money(buy_now)
    sold = _bool(sold)
    supplied_sale_price = _money(last_sale_price)

    try:
        latest = (
            CarPriceSnapshot.objects
            .filter(car_id=car_id)
            .order_by("-recorded_at", "-id")
            .first()
        )

        sale_price = supplied_sale_price

        if sale_price is None and latest:
            sale_price = _money(latest.last_sale_price)

        # Avoid creating an empty observation.
        if (
            current_bid is None
            and buy_now is None
            and not sold
            and sale_price is None
        ):
            return None

        # Avoid duplicate observations when nothing has changed.
        if (
            latest
            and latest.current_bid == current_bid
            and latest.buy_now == buy_now
            and latest.sold == sold
            and latest.last_sale_price == sale_price
        ):
            return None

        snapshot = CarPriceSnapshot.objects.create(
            car_id=car_id,
            current_bid=current_bid,
            buy_now=buy_now,
            last_sale_price=sale_price,
            sold=sold,
            source=source,
        )

        # IMPORTANT:
        # No pruning. Every historical snapshot is preserved.

        return snapshot

    except Exception:
        logger.warning(
            "Price snapshot failed for car %s",
            car_id,
            exc_info=True,
        )
        return None


def record_from_car(car, source=None):
    """Snapshot the current Car fields after they're written."""
    from cars.models import CarPriceSnapshot

    if not car.pk:
        return None

    bid, buy_now, sold = prices_from_car(car)

    kwargs = {}

    if (car.auction or "").lower() == "copart":
        kwargs["last_sale_price"] = car.last_sale_price

    return record_price_snapshot(
        car.pk,
        bid,
        buy_now,
        sold,
        source or CarPriceSnapshot.SOURCE_SCRAPER,
        **kwargs,
    )


def price_history(car, limit=HISTORY_LIMIT):
    """Newest-first price timeline for the detail page and the API.

    The first row of a sold lot is the last price we ever saw, not a live one,
    so it is labelled accordingly.

    The limit affects display only. It never deletes database history.
    """
    from cars.models import CarPriceSnapshot

    rows = list(
        CarPriceSnapshot.objects
        .filter(car_id=car.pk)
        .order_by('-recorded_at', '-id')[:limit]
    )

    sold = _bool(car.lotSold)
    history = []

    for i, snap in enumerate(rows):
        local = timezone.localtime(snap.recorded_at)

        if i == 0:
            label = (
                'Last known price'
                if sold or snap.sold
                else 'Current price'
            )
        else:
            label = 'Previous price'

        history.append({
            'recorded_at': snap.recorded_at.isoformat(),
            'recorded_at_text': local.strftime('%b %d, %Y %H:%M'),
            'current_bid': (
                float(snap.current_bid)
                if snap.current_bid is not None
                else None
            ),
            'buy_now': (
                float(snap.buy_now)
                if snap.buy_now is not None
                else None
            ),
            'last_sale_price': (
                float(snap.last_sale_price)
                if snap.last_sale_price is not None
                else None
            ),
            'sold': snap.sold,
            'source': snap.source,
            'label': label,
            'is_latest': i == 0,
        })

    return history
