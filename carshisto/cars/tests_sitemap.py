"""The sitemap is pre-rendered to files and served without touching the DB."""
import os
import tempfile
from unittest import mock

from django.test import TestCase

from cars import sitemap_build, sitemap_views
from cars.models import Car
from cars.sitemap_build import build_sitemaps
from cars.sitemaps import CarSitemap


class SmallPageCarSitemap(CarSitemap):
    limit = 2


class SitemapFixture(TestCase):
    @classmethod
    def setUpTestData(cls):
        for i in range(5):
            Car.objects.create(fetch_data=False, auction="Copart", vin=f"VIN{i:014d}",
                               mkn="KIA", modelGroup="SPORTAGE", slug=f"kia-sportage-{i}",
                               imageH1="https://img/1.jpg")
        # No slug / no photo -> not indexable, must not be listed.
        Car.objects.create(fetch_data=False, auction="Copart", vin="NOSLUG0000000000",
                           mkn="KIA", modelGroup="RIO", slug="", imageH1="https://img/2.jpg")
        Car.objects.create(fetch_data=False, auction="Iaai", vin="NOPHOTO000000000",
                           Make="KIA", Model="RIO", slug="kia-rio-nophoto")

    def setUp(self):
        self.out = tempfile.mkdtemp()
        patches = [
            mock.patch.object(sitemap_build, 'SITEMAP_DIR', self.out),
            mock.patch.object(sitemap_views, 'SITEMAP_DIR', self.out),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.sitemaps = {'cars': SmallPageCarSitemap}

    def _read(self, name):
        with open(os.path.join(self.out, name), encoding='utf-8') as fh:
            return fh.read()


class SitemapBuildTests(SitemapFixture):
    def test_build_paginates_and_lists_every_page_in_the_index(self):
        pages = build_sitemaps(self.sitemaps, out_dir=self.out, site_url='https://al-bayan.ly')
        self.assertEqual(pages, {'cars': 3})

        index = self._read('sitemap.xml')
        self.assertIn('<loc>https://al-bayan.ly/sitemap-cars.xml</loc>', index)
        self.assertIn('<loc>https://al-bayan.ly/sitemap-cars.xml?p=2</loc>', index)
        self.assertIn('<loc>https://al-bayan.ly/sitemap-cars.xml?p=3</loc>', index)
        self.assertNotIn('?p=4', index)
        self.assertIn('<lastmod>', index)

        page1, page2, page3 = (self._read(n) for n in
                               ('sitemap-cars.xml', 'sitemap-cars-2.xml', 'sitemap-cars-3.xml'))
        self.assertEqual(page1.count('<url>'), 2)
        self.assertEqual(page2.count('<url>'), 2)
        self.assertEqual(page3.count('<url>'), 1)
        all_pages = page1 + page2 + page3
        self.assertIn('<loc>https://al-bayan.ly/car/VIN00000000000000/kia-sportage-0/</loc>', all_pages)
        self.assertIn('<changefreq>daily</changefreq>', page1)
        self.assertIn('<priority>0.5</priority>', page1)
        self.assertNotIn('NOSLUG', all_pages)
        self.assertNotIn('NOPHOTO', all_pages)

    def test_rebuild_removes_pages_that_no_longer_exist(self):
        build_sitemaps(self.sitemaps, out_dir=self.out)
        self.assertTrue(os.path.exists(os.path.join(self.out, 'sitemap-cars-3.xml')))
        Car.objects.filter(vin__in=['VIN00000000000003', 'VIN00000000000004']).delete()
        self.assertEqual(build_sitemaps(self.sitemaps, out_dir=self.out), {'cars': 2})
        self.assertFalse(os.path.exists(os.path.join(self.out, 'sitemap-cars-3.xml')))
        self.assertNotIn('?p=3', self._read('sitemap.xml'))

    def test_empty_section_still_gets_a_valid_page(self):
        Car.objects.all().delete()
        self.assertEqual(build_sitemaps(self.sitemaps, out_dir=self.out), {'cars': 1})
        self.assertIn('<urlset', self._read('sitemap-cars.xml'))


class SitemapViewTests(SitemapFixture):
    def test_views_serve_the_built_files_without_queries(self):
        build_sitemaps(self.sitemaps, out_dir=self.out)
        with self.assertNumQueries(0):
            index = self.client.get('/sitemap.xml')
            page2 = self.client.get('/sitemap-cars.xml?p=2')
        self.assertEqual(index.status_code, 200)
        self.assertEqual(index['Content-Type'], 'application/xml')
        self.assertEqual(index['X-Robots-Tag'], 'noindex, noodp, noarchive')
        self.assertIn(b'sitemap-cars.xml?p=3', b''.join(index.streaming_content))
        self.assertEqual(page2.status_code, 200)
        self.assertEqual(b''.join(page2.streaming_content).count(b'<url>'), 2)

    def test_head_requests_are_allowed(self):
        build_sitemaps(self.sitemaps, out_dir=self.out)
        self.assertEqual(self.client.head('/sitemap.xml').status_code, 200)
        self.assertEqual(self.client.head('/sitemap-cars.xml?p=2').status_code, 200)
        self.assertEqual(self.client.post('/sitemap.xml').status_code, 405)

    def test_unknown_section_or_page_is_404(self):
        build_sitemaps(self.sitemaps, out_dir=self.out)
        self.assertEqual(self.client.get('/sitemap-nope.xml').status_code, 404)
        self.assertEqual(self.client.get('/sitemap-cars.xml?p=9').status_code, 404)
        self.assertEqual(self.client.get('/sitemap-cars.xml?p=abc').status_code, 404)

    def test_not_built_yet_is_a_retryable_503(self):
        index = self.client.get('/sitemap.xml')
        self.assertEqual(index.status_code, 503)
        self.assertEqual(index['Retry-After'], '3600')
        self.assertEqual(self.client.get('/sitemap-cars.xml').status_code, 503)
