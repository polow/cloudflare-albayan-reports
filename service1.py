import re

from .api import CopartAPI
from .exceptions import ImageEndpointUnavailableError
from .mapper import CopartMapper


class SessionExpiredError(Exception):
    """Raised when the Copart session is no longer valid."""
    pass


class CopartService:

    def __init__(self, browser):
        self.api = CopartAPI(browser)

    @staticmethod
    def extract_lot_number(url):
        m = re.search(r"/lot/(\d+)", url)

        if not m:
            raise ValueError(url)

        return m.group(1)

    def update_car(self, car):
        lot = self.extract_lot_number(car.lot_number)

        details = self.api.get_lot_details(lot)

        lot_data = details.get("data", {}).get("lotDetails", {})

        if not lot_data:
            raise SessionExpiredError(
                f"Lot {lot}: no lot details returned"
            )

        vin = (lot_data.get("fv") or "").strip()
        lot_sold = lot_data.get("lotSold", False)

        # Update everything we can
        try:
            images = self.api.get_lot_images(lot)
        except ImageEndpointUnavailableError:
            # Image metadata is optional; preserve the vehicle-detail update.
            images = None

        CopartMapper.update_car(
            car,
            details,
            images,
        )

        # Masked VIN does NOT necessarily mean the session expired.
        if vin.endswith("******") and not lot_sold:
            print(
                f"WARNING: Lot {lot} returned a masked VIN ({vin}). "
                "Continuing without re-login."
            )

        return car
