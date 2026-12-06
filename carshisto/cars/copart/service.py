import re

from .api import CopartAPI
from .mapper import CopartMapper
from .exceptions import (
    SessionExpiredError,
    BrowserDisconnectedError,
    LotNotAvailableError,
    BotDetectedError,
    DynamicEndpointUnavailableError,
    ImageEndpointUnavailableError,
)

# class SessionExpiredError(Exception):
#     """Raised when the Copart session is no longer valid."""
#     pass


# class LotNotAvailableError(Exception):
#     """Raised when Copart returns a valid response but no lot details exist."""
#     pass


# class BotDetectedError(Exception):
#     """Raised when Copart returns an Incapsula bot challenge."""
#     pass


class CopartService:

    def __init__(self, browser):
        self.api = CopartAPI(browser)

    @staticmethod
    def extract_lot_number(url):
        m = re.search(r"/lot/(\d+)", url)

        if not m:
            raise ValueError(url)

        return m.group(1)

    def get_dynamic(self, lot):
        """The lot's live bid block, or {} when the endpoint is unavailable.

        A missing bid block must not cost us the rest of the lot data, so the
        caller falls back to the (staler) copy embedded in the solr response.
        """
        try:
            return self.api.get_lot_dynamic(lot)
        except DynamicEndpointUnavailableError:
            # The dynamic endpoint is optional; callers retain embedded bid data.
            return {}
        except (BotDetectedError, SessionExpiredError, BrowserDisconnectedError):
            raise
        except Exception as exc:
            print(f"WARNING: Lot {lot} dynamic bid fetch failed: {exc}")
            return {}

    def refresh_prices(self, car):
        """Update only the lot's bid, buy-now, reserve and sold state.

        Used by `manage.py refresh_copart_prices` to keep prices moving
        between full scrape cycles: no image fetch and no field mapping, just
        the two bid-bearing endpoints.
        """
        from cars.copart.prices import apply_lot_prices, dynamic_from_lot
        from cars.models import CarPriceSnapshot

        lot = self.extract_lot_number(car.lot_number)
        details = self.api.get_lot_details(lot)

        if details.get("returnCode") != 1:
            self.api.check_session()
            raise RuntimeError(
                f"Lot {lot}: unexpected API response while contactinfo still "
                f"contains buyerNumber (returnCode={details.get('returnCode')})"
            )

        lot_data = (details.get("data") or {}).get("lotDetails")

        if lot_data is None:
            self.api.check_session()
            raise LotNotAvailableError(f"Lot {lot}: no lot details available.")

        dynamic = {
            **dynamic_from_lot(lot_data),
            **self.get_dynamic(lot),
        }

        return apply_lot_prices(
            car.pk, lot_data, dynamic, CarPriceSnapshot.SOURCE_LIVE,
        )

    def update_car(self, car):
        lot = self.extract_lot_number(car.lot_number)

        details = self.api.get_lot_details(lot)

        # A lot response alone cannot prove the login expired. Confirm using
        # Copart's authenticated contact endpoint (buyerNumber).
        if details.get("returnCode") != 1:
            self.api.check_session()
            raise RuntimeError(
                f"Lot {lot}: unexpected API response while contactinfo still "
                f"contains buyerNumber (returnCode={details.get('returnCode')})"
            )

        data = details.get("data") or {}
        lot_data = data.get("lotDetails")

        # Valid response, but this lot has no details.
        # This is NOT a session expiration.
        if lot_data is None:
            self.api.check_session()
            raise LotNotAvailableError(
                f"Lot {lot}: no lot details available."
            )

        # The bid block embedded in the solr response lags behind the auction
        # (it can still report the opening bid while the lot is on approval),
        # so overlay the dedicated bid endpoint, which is authoritative for
        # currentBid, buyTodayBid and sellerReserveMet.
        lot_data["dynamicLotDetails"] = {
            **(lot_data.get("dynamicLotDetails") or {}),
            **self.get_dynamic(lot),
        }

        vin = (lot_data.get("fv") or "").strip()
        lot_sold = lot_data.get("lotSold", False)

        for field in car.TRACKED_HISTORY_FIELDS:
            setattr(car, f"_original_{field}", getattr(car, field))

        # Image/video metadata is optional for a successful vehicle update.
        # A challenged or unavailable media endpoint must not block saving
        # VIN, sold status, prices, title, damage, yard, or other lot details.
        try:
            images = self.api.get_lot_images(lot)
            media_checked = True
        except ImageEndpointUnavailableError:
            images = None
            media_checked = False

        CopartMapper.update_car(
            car,
            details,
            images,
        )

        if media_checked:
            from cars.video_utils import extract_copart_video_url
            car._copart_video_candidate = extract_copart_video_url(images, lot)
        else:
            car._copart_video_candidate = None
        car._copart_video_media_checked = media_checked

        # Masked VIN is common for active lots.
        if vin.endswith("******") and not lot_sold:
            print(
                f"WARNING: Lot {lot} returned a masked VIN ({vin}). "
                "Continuing without re-login."
            )

        return car
