"""Regression tests for CarSearchTestAPIView (the /search-test endpoint).

Focus: IAAI cars must be listed. IAAI ingest never populates `mkn` (that is a
Copart-only field; IAAI uses `Make`), so a base queryset that excludes rows with
an empty `mkn` silently drops every IAAI car.
"""
from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIRequestFactory
from rest_framework.request import Request

from cars.models import Car
from cars.serializers import collapse_model_groups, model_groups_by_make
from cars.views import CarSearchTestAPIView


class SearchTestQuerysetTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        future = timezone.now() + timedelta(days=3)

        # Copart rows store the make in `mkn`.
        Car.objects.create(fetch_data=False, auction="Copart", vin="COP1AAAAAAAAAAAAA",
                           mkn="TOYOTA", ld="CAMRY", modelGroup="CAMRY", ad=future,
                           lotSold=False, hk="YES", slug="cop1")
        Car.objects.create(fetch_data=False, auction="Copart", vin="COP2BBBBBBBBBBBBB",
                           mkn="KIA", ld="SORENTO", modelGroup="SORENTO", ad=future,
                           lotSold=False, hk="NO", slug="cop2")

        # IAAI rows store the make in `Make`; `mkn` is left NULL (as in
        # production). KeyFOB is a stringified boolean ("True"/"False"/"true"),
        # NOT "TRUE"/"FALSE" — the filter must match case-insensitively.
        Car.objects.create(fetch_data=False, auction="Iaai", vin="IAA1CCCCCCCCCCCCC",
                           Make="TOYOTA", Model="CAMRY", AuctionDateTime=future,
                           lotSold=False, KeyFOB="True", slug="iaa1")
        Car.objects.create(fetch_data=False, auction="Iaai", vin="IAA2DDDDDDDDDDDDD",
                           Make="KIA", Model="RIO", AuctionDateTime=future,
                           lotSold=False, KeyFOB="False", slug="iaa2")
        Car.objects.create(fetch_data=False, auction="Iaai", vin="IAA3EEEEEEEEEEEEE",
                           Make="HONDA", Model="CIVIC", AuctionDateTime=future,
                           lotSold=False, KeyFOB="true", slug="iaa3")

        # Sold records: excluded from ordinary inventory, but searchable
        # explicitly through VIN, Copart lot number and IAAI StockNumber.
        Car.objects.create(
            fetch_data=False,
            auction="Copart",
            vin="1HGCM82633A004352",
            lot_number="https://www.copart.com/lot/98765432",
            mkn="HONDA",
            ld="ACCORD",
            modelGroup="ACCORD",
            ad=future,
            lotSold=True,
            slug="sold-copart",
        )
        Car.objects.create(
            fetch_data=False,
            auction="Iaai",
            vin="2T1BURHE7JC123456",
            StockNumber="87654321",
            Make="MAZDA",
            Model="3",
            AuctionDateTime=future,
            lotSold=True,
            slug="sold-iaai",
        )

    def setUp(self):
        cache.clear()  # model-groups / locations endpoints cache their results

    def _qs(self, query=""):
        view = CarSearchTestAPIView()
        view.request = Request(APIRequestFactory().get("/root/api/cars/search-test/?" + query))
        view.kwargs = {}
        return view.get_queryset()

    def _counts(self, query=""):
        qs = self._qs(query)
        return (qs.count(),
                qs.filter(auction__iexact="Copart").count(),
                qs.filter(auction__iexact="Iaai").count())

    def test_iaai_cars_are_listed(self):
        total, cop, iaa = self._counts()
        self.assertEqual((total, cop, iaa), (5, 2, 3))
        self.assertGreater(iaa, 0, "IAAI cars must appear (regression: NULL mkn dropped them)")

    def test_default_hides_sold_but_false_includes_them(self):
        self.assertEqual(self._counts(), (5, 2, 3))
        self.assertEqual(self._counts("hide_sold=true"), (5, 2, 3))
        self.assertEqual(self._counts("hide_sold=false"), (7, 3, 4))

    def test_sold_records_remain_searchable_by_vin_and_lot_identifiers(self):
        cases = [
            ("lot_number=1HGCM82633A004352", "1HGCM82633A004352"),
            ("lot_number=98765432", "1HGCM82633A004352"),
            ("lot_number=87654321", "2T1BURHE7JC123456"),
        ]

        for query, expected_vin in cases:
            with self.subTest(query=query):
                results = list(
                    self._qs(query).values_list("vin", flat=True)
                )
                self.assertEqual(results, [expected_vin])

    def test_auction_filter(self):
        self.assertEqual(self._counts("auction=Iaai"), (3, 0, 3))
        self.assertEqual(self._counts("auction=Copart"), (2, 2, 0))

    def test_unified_has_key_filter_spans_both_auctions(self):
        # Copart hk=YES (1) + IAAI KeyFOB=TRUE (2)
        self.assertEqual(self._counts("has_key=has"), (3, 1, 2))
        # Copart hk=NO (1) + IAAI KeyFOB=FALSE (1)
        self.assertEqual(self._counts("has_key=no"), (2, 1, 1))

    def test_multiselect_make_across_auctions(self):
        self.assertEqual(self._counts("mkn=TOYOTA"), (2, 1, 1))
        self.assertEqual(self._counts("mkn=TOYOTA,KIA"), (4, 2, 2))

    def test_iaai_keyfob_case_insensitive(self):
        # Regression: KeyFOB stored as "True"/"False"/"true" must still match.
        self.assertEqual(self._counts("auction=Iaai&has_key=has"), (2, 0, 2))
        self.assertEqual(self._counts("auction=Iaai&has_key=no"), (1, 0, 1))
        # The exact scenario the user reported (Iaai + make + no keys).
        self.assertEqual(self._counts("auction=Iaai&mkn=KIA&has_key=no"), (1, 0, 1))

    def test_model_groups_default_is_copart_only(self):
        # Live /search must keep its Copart-only dropdown: no include_iaai =>
        # no IAAI models even though title-case make resolves upper-cased data.
        groups = model_groups_by_make(
            APIRequestFactory().get("/root/api/model-groups/?mkn=Kia")).data
        self.assertIn("SORENTO", groups)     # Copart modelGroup (indexed match)
        self.assertNotIn("RIO", groups)      # IAAI Model excluded by default

    def test_model_groups_include_iaai_opt_in(self):
        # search-test passes include_iaai=1 -> Copart modelGroup + IAAI Model.
        groups = model_groups_by_make(
            APIRequestFactory().get("/root/api/model-groups/?mkn=Kia&include_iaai=1")).data
        self.assertIn("SORENTO", groups)     # Copart
        self.assertIn("RIO", groups)         # IAAI Model
        toyota = model_groups_by_make(
            APIRequestFactory().get("/root/api/model-groups/?mkn=Toyota&include_iaai=1")).data
        self.assertIn("CAMRY", toyota)       # present in both auctions


class ModelGroupsFacetTests(TestCase):
    """The make -> model facet lists base models, not every trim variant."""

    @classmethod
    def setUpTestData(cls):
        rows = [
            ("Copart", "SPORTAGE"), ("Copart", "SPORTAGE LX"), ("Copart", "SPORTAGE H"),
            ("Copart", "SORENTO"), ("Copart", "FORTE"), ("Copart", "FORTE5"),
            ("Copart", "nan"), ("Copart", "ALL OTHER"),
            ("Iaai", "SPORTAGE HYBRID"), ("Iaai", "Sportage"), ("Iaai", "CARNIVAL MPV"),
            ("Iaai", "TELLURIDE HYBRID"), ("Iaai", "TELLURIDE"),
        ]
        for i, (auction, model) in enumerate(rows):
            kwargs = {"mkn": "KIA", "modelGroup": model} if auction == "Copart" else {"Make": "Kia", "Model": model}
            Car.objects.create(fetch_data=False, auction=auction, vin=f"MG{i:015d}", slug=f"mg{i}", **kwargs)

    def setUp(self):
        cache.clear()

    def test_collapse_folds_variants_into_base_model(self):
        self.assertEqual(
            collapse_model_groups([
                "SPORTAGE", "SPORTAGE LX", "SPORTAGE HYBRID", "SPORTAGE H", "sportage",
                "GRAND HIGHLANDER", "GRAND HIGHLANDER HYBRID", "FORTE", "FORTE5",
                "K5", "K5 GT-LINE", "OPTIMA", "OPTIMA  X", "nan", "All Models", "0125", "", None,
            ]),
            ["FORTE", "FORTE5", "GRAND HIGHLANDER", "K5", "OPTIMA", "SPORTAGE"],
        )

    def test_endpoint_lists_base_models_across_auctions(self):
        groups = model_groups_by_make(
            APIRequestFactory().get("/root/api/model-groups/?mkn=Kia&include_iaai=1")).data
        self.assertEqual(groups, ["CARNIVAL MPV", "FORTE", "FORTE5", "SORENTO", "SPORTAGE", "TELLURIDE"])

    def test_endpoint_copart_only_still_excludes_iaai(self):
        groups = model_groups_by_make(
            APIRequestFactory().get("/root/api/model-groups/?mkn=Kia")).data
        self.assertEqual(groups, ["FORTE", "FORTE5", "SORENTO", "SPORTAGE"])

    def test_result_is_cached_and_versioned(self):
        model_groups_by_make(APIRequestFactory().get("/root/api/model-groups/?mkn=Kia&include_iaai=1"))
        self.assertIsNotNone(cache.get("model_groups:v2:iaai:kia"))
