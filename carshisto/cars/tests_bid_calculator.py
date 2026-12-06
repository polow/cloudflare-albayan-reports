import json
from decimal import Decimal

from django.test import TestCase

from cars.models import BidCalculatorEvent, Car


class BidCalculatorEventTests(TestCase):
    def setUp(self):
        self.car = Car(
            vin="1TESTBIDCALCULATORVIN",
            lot_number="https://www.copart.com/lot/12345678",
            auction="Copart",
            mkn="Honda",
            modelGroup="Civic",
            slug="honda-civic",
        )
        Car.objects.bulk_create([self.car])

    def test_records_validated_event_without_raw_request_details(self):
        response = self.client.post(
            "/root/api/bid-calculator-events/",
            data=json.dumps(
                {
                    "car_id": self.car.pk,
                    "bid_amount": 1250.5,
                    "total_usd": 1688.25,
                    "exchange_rate": 8,
                    "body_style": "Sedan",
                    "office_fee_included": True,
                    "raw_input": "1250.50",
                }
            ),
            content_type="application/json",
            HTTP_ORIGIN="https://al-bayan.ly",
        )

        self.assertEqual(response.status_code, 200)
        event = BidCalculatorEvent.objects.get()
        self.assertEqual(event.bid_amount, Decimal("1250.50"))
        self.assertEqual(event.total_usd, Decimal("1688.25"))
        self.assertEqual(event.auction, "Copart")
        self.assertFalse(hasattr(event, "raw_input"))

    def test_rejects_out_of_range_amounts(self):
        response = self.client.post(
            "/root/api/bid-calculator-events/",
            data=json.dumps(
                {
                    "car_id": self.car.pk,
                    "bid_amount": -1,
                    "total_usd": 100,
                }
            ),
            content_type="application/json",
            HTTP_ORIGIN="https://al-bayan.ly",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(BidCalculatorEvent.objects.exists())
