"""Persisting Copart lot prices, whichever transport fetched them.

Two paths read the same two Copart endpoints: the opportunistic refresh in
``cars/live_refresh.py`` (plain requests, replaying the stored session) and
``manage.py refresh_copart_prices`` (the logged-in Playwright session, which
is the only client Copart's bot protection reliably lets through). Both write
through :func:`apply_lot_prices` so a lot looks the same no matter which one
touched it.
"""

import logging

from django.utils import timezone

logger = logging.getLogger(__name__)


def vin_is_masked(lot_data):
    """True when Copart answered with ``...******`` instead of the VIN.

    A masked VIN means the session was not accepted, so none of the
    accompanying figures can be trusted.
    """
    vin = str((lot_data or {}).get("fv") or "").strip()
    return not vin or vin.endswith("******")


def apply_lot_prices(pk, lot_data, dynamic, source):
    """Write the lot's bid/buy-now/sold state and append a price snapshot.

    ``dynamic`` is the payload of the dynamic bid endpoint, which stays
    accurate after the hammer falls: ``currentBid`` is then the sold price and
    ``buyTodayBid`` the higher buy-now the seller wants when the final bid was
    rejected. Returns the stored sold flag.
    """
    from cars.models import Car
    from cars.price_history import copart_prices, record_price_snapshot

    lot_data = lot_data or {}
    dynamic = dynamic or {}
    lot_sold = bool(dynamic.get("lotSold", False))
    fields = {
        "hb": lot_data.get("hb"),
        "bnp": lot_data.get("bnp"),
        "currentBid": dynamic.get("currentBid"),
        "buyTodayBid": dynamic.get("buyTodayBid"),
        "lotSold": lot_sold,
        "saleStatus": dynamic.get("saleStatus"),
        "slfg": bool(lot_data.get("slfg")),
        "detailsRefreshedAt": timezone.now(),
    }
    if "sellerReserveMet" in dynamic:
        fields["sellerReserveMet"] = dynamic.get("sellerReserveMet")
    # Copart "ahb" = last completed sale price. Only write it when it is
    # a valid positive number, so a relisted car keeps its previous price.
    try:
        ahb = float(lot_data.get("ahb"))
    except (TypeError, ValueError):
        ahb = None
    if ahb is not None and ahb > 0:
        fields["last_sale_price"] = ahb
    Car.objects.filter(pk=pk).update(**fields)

    bid, buy_now = copart_prices(
        fields["currentBid"], fields["hb"],
        fields["buyTodayBid"], fields["bnp"],
    )
    # Preserve and snapshot ahb (last completed sale price), not just live bid.
    snapshot_sale_price = ahb if ahb is not None and ahb > 0 else (
        Car.objects.filter(pk=pk)
        .values_list("last_sale_price", flat=True)
        .first()
    )
    record_price_snapshot(
        pk, bid, buy_now, lot_sold, source,
        last_sale_price=snapshot_sale_price,
    )
    logger.info(
        "Copart prices for pk=%s (%s): bid=%s buy_now=%s sold=%s "
        "reserve_met=%s status=%s",
        pk, source, bid, buy_now, lot_sold,
        dynamic.get("sellerReserveMet"), fields["saleStatus"],
    )
    return lot_sold


def dynamic_from_lot(lot_data):
    """The bid block embedded in the solr response, used as a fallback."""
    return (lot_data or {}).get("dynamicLotDetails") or {}
