import re

from .api import CopartAPI
from .mapper import CopartMapper


class CopartService:

    def __init__(self):
        self.api = CopartAPI()

    @staticmethod
    def extract_lot_number(lot_url):

        match = re.search(r"/lot/(\d+)", lot_url)

        if not match:
            raise ValueError(f"Invalid Copart lot URL: {lot_url}")

        return match.group(1)

    def update_car(self, car):

        lot_number = self.extract_lot_number(car.lot_number)

        data = self.api.get_lot_details(lot_number)

        CopartMapper.update_car(car, data)

        return car