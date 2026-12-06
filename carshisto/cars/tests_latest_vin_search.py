"""Regression tests for latest-per-VIN search results and history."""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIRequestFactory

from cars.models import Car
from cars.views import CarListAPIView


class LatestVinSearchApiTests(TestCase):
    vin = "1HGCM82633A123456"

    def setUp(self):
        self.older = Car.objects.create(
            fetch_data=False,
            auction="Copart",
            vin=self.vin,
            mkn="HONDA",
            ld="ACCORD",
            modelGroup="ACCORD",
            lot_number="https://www.copart.com/lot/12345678",
            slug="older-copart-record",
            lotSold=False,
        )
        self.latest = Car.objects.create(
            fetch_data=False,
            auction="Iaai",
            vin=self.vin,
            Make="Honda",
            Model="Accord",
            StockNumber="98765432",
            slug="newer-iaai-record",
            lotSold=True,
        )

        now = timezone.now()
        Car.objects.filter(pk=self.older.pk).update(
            created_at=now - timedelta(days=2)
        )
        Car.objects.filter(pk=self.latest.pk).update(
            created_at=now - timedelta(days=1)
        )

    def search(self, params):
        request = APIRequestFactory().get("/root/api/cars/", params)
        response = CarListAPIView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        return response.data["results"]

    def assert_latest_and_history(self, results):
        self.assertEqual(len(results), 1)
        latest = results[0]
        self.assertEqual(latest["id"], self.latest.pk)
        self.assertFalse(latest["lotSold"])
        self.assertEqual(
            [item["id"] for item in latest["auctionHistory"]],
            [self.latest.pk, self.older.pk],
        )
        self.assertEqual(
            [item["lotSold"] for item in latest["auctionHistory"]],
            [False, True],
        )

    def test_vin_search_returns_only_latest_record(self):
        self.assert_latest_and_history(self.search({"vin": self.vin}))

    def test_older_lot_search_returns_latest_record_with_history(self):
        self.assert_latest_and_history(
            self.search({"lot_number": "12345678"})
        )
