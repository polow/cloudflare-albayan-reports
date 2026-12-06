"""Routing for /car/<vin>/<slug>/ URLs whose stored slug is not slug-safe."""

from django.test import TestCase

from cars.models import Car

VIN = '2C4RC1BG4ER211486'
SLUG = '2014-CHRYSLER-TOWN-&-COUNTRY-TOURING'


class CarDetailRouteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Car.objects.create(
            fetch_data=False,
            auction='Iaai',
            vin=VIN,
            slug=SLUG,
            Make='CHRYSLER',
            Model='TOWN & COUNTRY',
            lotSold=True,
            imageH1='https://example.invalid/1.jpg',
        )

    def test_stored_slug_with_ampersand_serves_the_page(self):
        for path in (f'/car/{VIN}/{SLUG}/',
                     f'/car/{VIN}/2014-CHRYSLER-TOWN-%26-COUNTRY-TOURING/'):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(
                    f'href="https://al-bayan.ly/car/{VIN}/'
                    '2014-CHRYSLER-TOWN-&amp;-COUNTRY-TOURING/"',
                    response.content.decode(),
                )

    def test_non_canonical_slugs_redirect_to_the_stored_slug(self):
        canonical = f'/car/{VIN}/{SLUG}/'
        for path in (f'/car/{VIN}/2014-CHRYSLER-TOWN-AND-COUNTRY-TOURING/',
                     f'/car/{VIN}/{SLUG}',
                     f'/car/{VIN}/',
                     f'/car/{VIN}'):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 301)
                self.assertEqual(response['Location'], canonical)

    def test_unknown_vin_still_404s(self):
        response = self.client.get(f'/car/1FAKEVIN000000000/{SLUG}/')
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response['X-Robots-Tag'], 'noindex, follow')

    def test_route_does_not_swallow_deeper_paths(self):
        response = self.client.get(f'/car/{VIN}/{SLUG}/extra/')
        self.assertEqual(response.status_code, 404)
