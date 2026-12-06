"""Price snapshots: recording on every write path and rendering the timeline."""

from decimal import Decimal

from django.test import TestCase

from cars.models import Car, CarPriceSnapshot, iaai_buy_now_amount
from cars.price_history import price_history, record_price_snapshot


class SnapshotRecordingTests(TestCase):
    def test_iaai_buy_now_price_is_extracted_from_prebid_payload(self):
        payload = {
            'inventoryView': {'attributes': {'buyNowAmount': 0}},
            'auctionInformation': {
                'prebidInformation': {'buyNowPrice': '$7,400'},
            },
        }
        self.assertEqual(iaai_buy_now_amount(payload), 7400)

    def test_copart_save_records_bid_and_buy_now(self):
        car = Car.objects.create(
            fetch_data=False, auction='Copart', vin='COPART0000000001',
            slug='copart-lot', hb=1200, bnp=4500,
        )
        snapshot = car.price_snapshots.get()
        self.assertEqual(snapshot.current_bid, Decimal('1200.00'))
        self.assertEqual(snapshot.buy_now, Decimal('4500.00'))
        self.assertFalse(snapshot.sold)
        self.assertEqual(snapshot.source, CarPriceSnapshot.SOURCE_SCRAPER)

    def test_iaai_save_reads_the_iaai_columns(self):
        car = Car.objects.create(
            fetch_data=False, auction='Iaai', vin='IAAI000000000001',
            slug='iaai-lot', decimalHighBidAmount=975.5, buyNowAmount=3000,
            hb=0, bnp=0,
        )
        snapshot = car.price_snapshots.get()
        self.assertEqual(snapshot.current_bid, Decimal('975.50'))
        self.assertEqual(snapshot.buy_now, Decimal('3000.00'))

    def test_repeated_save_with_the_same_prices_adds_nothing(self):
        car = Car.objects.create(
            fetch_data=False, auction='Copart', vin='COPART0000000002',
            slug='copart-lot-2', hb=1000, bnp=0,
        )
        car.save(fetch_data=False)
        self.assertEqual(car.price_snapshots.count(), 1)

        car.hb = 1100
        car.save(fetch_data=False)
        self.assertEqual(car.price_snapshots.count(), 2)

    def test_sold_flag_change_is_recorded(self):
        car = Car.objects.create(
            fetch_data=False, auction='Copart', vin='COPART0000000003',
            slug='copart-lot-3', hb=2000,
        )
        car.lotSold = True
        car.save(fetch_data=False)
        self.assertEqual(
            list(car.price_snapshots.values_list('sold', flat=True)), [True, False]
        )

    def test_returned_to_auction_buy_now_is_recorded_after_sold_snapshot(self):
        car = Car.objects.create(
            fetch_data=False, auction='Copart', vin='COPART00000000031',
            slug='copart-lot-31', hb=10400, lotSold=True,
        )
        car.lotSold = False
        car.buyTodayBid = '10400'
        car.save(fetch_data=False)

        latest = car.price_snapshots.order_by('-recorded_at', '-id').first()
        self.assertFalse(latest.sold)
        self.assertEqual(latest.buy_now, Decimal('10400.00'))
        self.assertEqual(car.price_snapshots.count(), 2)

    def test_last_sale_price_is_snapshotted_and_deduplicated(self):
        car = Car.objects.create(
            fetch_data=False,
            auction="Copart",
            vin="COPARTSALE000001",
            slug="copart-sale-history",
        )

        record_price_snapshot(
            car.pk, None, None, False, CarPriceSnapshot.SOURCE_LIVE,
            last_sale_price=3500,
        )
        self.assertEqual(car.price_snapshots.count(), 1)
        self.assertEqual(
            car.price_snapshots.latest("recorded_at").last_sale_price,
            Decimal("3500.00"),
        )

        # Same observation must not create a duplicate.
        record_price_snapshot(
            car.pk, None, None, False, CarPriceSnapshot.SOURCE_LIVE,
            last_sale_price=3500,
        )
        self.assertEqual(car.price_snapshots.count(), 1)

        # A changed completed-sale price is a new observation.
        record_price_snapshot(
            car.pk, None, None, False, CarPriceSnapshot.SOURCE_LIVE,
            last_sale_price=3750,
        )
        self.assertEqual(car.price_snapshots.count(), 2)
        self.assertEqual(
            car.price_snapshots.order_by("-recorded_at", "-id")
            .first().last_sale_price,
            Decimal("3750.00"),
        )

    def test_price_less_lots_are_not_recorded(self):
        car = Car.objects.create(
            fetch_data=False, auction='Copart', vin='COPART0000000004',
            slug='copart-lot-4',
        )
        self.assertEqual(car.price_snapshots.count(), 0)

    def test_table_retains_all_snapshots_per_lot(self):
        car = Car.objects.create(
            fetch_data=False, auction='Copart', vin='COPART0000000005',
            slug='copart-lot-5', hb=100,
        )
        initial_snapshot_count = car.price_snapshots.count()
        snapshot_count = 25
        for bid in range(200, 200 + 100 * snapshot_count, 100):
            record_price_snapshot(
                car.pk, bid, None, False, CarPriceSnapshot.SOURCE_LIVE
            )
        self.assertEqual(
            car.price_snapshots.count(),
            initial_snapshot_count + snapshot_count,
        )
        self.assertEqual(
            car.price_snapshots.first().current_bid,
            Decimal(200 + 100 * (snapshot_count - 1)).quantize(Decimal('0.01')),
        )


class HistoryRenderingTests(TestCase):
    def _car(self, **kwargs):
        defaults = dict(
            fetch_data=False, auction='Copart', vin='COPART0000000010',
            slug='copart-lot-10', Make='KIA', Model='SPORTAGE',
            imageH1='https://example.invalid/1.jpg',
        )
        defaults.update(kwargs)
        return Car.objects.create(**defaults)

    def test_live_lot_labels_the_newest_row_current(self):
        car = self._car(hb=1000, bnp=5000)
        record_price_snapshot(car.pk, 1500, 5000, False, CarPriceSnapshot.SOURCE_LIVE)
        history = price_history(car)
        self.assertEqual([r['label'] for r in history],
                         ['Current price', 'Previous price'])
        self.assertEqual(history[0]['current_bid'], 1500.0)
        self.assertEqual(history[0]['buy_now'], 5000.0)
        self.assertRegex(history[0]['recorded_at_text'], r'\d{2}:\d{2}$')

    def test_sold_lot_labels_the_newest_row_last_known(self):
        car = self._car(hb=1000, lotSold=True)
        self.assertEqual(price_history(car)[0]['label'], 'Last known price')

    def test_history_is_capped_at_five_rows(self):
        car = self._car(hb=100)
        for bid in (200, 300, 400, 500, 600, 700):
            record_price_snapshot(car.pk, bid, None, False,
                                  CarPriceSnapshot.SOURCE_LIVE)
        self.assertEqual(len(price_history(car)), 5)

    def test_server_rendered_page_shows_the_timeline(self):
        car = self._car(hb=1000, bnp=5000, lotSold=True)
        html = self.client.get(f'/car/{car.vin}/{car.slug}/').content.decode()
        self.assertIn('Price history', html)
        self.assertIn('$1,000', html)
        self.assertIn('$5,000', html)
        self.assertIn('Last known price', html)

    def test_detail_api_returns_the_timeline(self):
        car = self._car(hb=1000, bnp=5000)
        response = self.client.get(
            f'/root/api/{car.vin}/{car.slug}/',
            HTTP_REFERER='https://al-bayan.ly/',
        )
        data = response.json()
        self.assertEqual(len(data['priceHistory']), 1)
        self.assertEqual(data['priceHistory'][0]['current_bid'], 1000.0)
        self.assertEqual(data['priceHistory'][0]['buy_now'], 5000.0)
        self.assertEqual(data['priceHistory'][0]['label'], 'Current price')
