from datetime import timedelta

from django.conf import settings
from django.contrib.sitemaps import Sitemap
from django.db.models import Count, Max, Q
from django.utils import timezone
from urllib.parse import urlencode

from cars.models import Car

# Only lots refreshed within this window are advertised to search engines.
# Older rows are auctions that have long closed: submitting ~1M of them starves
# the crawl budget for live inventory (Search Console showed 1.1M "discovered /
# crawled - currently not indexed" against ~1.4k indexed pages).
SITEMAP_MAX_AGE_DAYS = getattr(settings, 'SEO_SITEMAP_MAX_AGE_DAYS', 60)


def indexable_cars():
    """Cars whose detail page is worth a crawl slot.

    Recently updated lots with photos, sold ones included (the detail view
    renders those as sold and keeps them indexable). Photo-less rows are
    usually incomplete scrapes, and the freshness cutoff keeps the sitemap
    focused on current inventory rather than the whole multi-million-row
    archive.
    """
    cutoff = timezone.now() - timedelta(days=SITEMAP_MAX_AGE_DAYS)
    return (
        Car.objects
        .filter(updated_at__gte=cutoff)
        .exclude(Q(slug__isnull=True) | Q(slug=''))
        .filter(Q(imageH1__isnull=False) & ~Q(imageH1='')
                | Q(imageL1__isnull=False) & ~Q(imageL1=''))
    )


class CarSitemap(Sitemap):
    """
    Sitemap for all public car detail pages.

    Django automatically paginates this sitemap when there are
    more than 50,000 URLs.
    """

    changefreq = "daily"
    priority = 0.5

    # Google allows max 50,000 URLs per sitemap.
    limit = 50000

    protocol = "https"

    def items(self):
        return (
            indexable_cars()
            .only("id", "vin", "slug", "updated_at", "created_at")
            .order_by("-updated_at", "-created_at", "-id")
            .exclude(Q(slug__isnull=True) | Q(slug=''))
            .exclude(Q(vin__isnull=True) | Q(vin=''))
            .filter(Q(imageH1__isnull=False) & ~Q(imageH1='')
            | Q(imageL1__isnull=False) & ~Q(imageL1=''))
            .exclude(vin__regex=r'[[:cntrl:]]')
            .exclude(slug__regex=r'[[:cntrl:]]')
        )

    def lastmod(self, obj):
        return obj.updated_at or obj.created_at

    def get_latest_lastmod(self):
        return indexable_cars().aggregate(
            latest=Max("updated_at")
        )["latest"]

    def location(self, obj):
        return f"/car/{obj.vin}/{obj.slug}/"


class HubSitemap(Sitemap):
    """The /inventory/ browse hubs (see ``cars.hub_views``).

    Only the entry point of each hub is listed - Google reaches the paginated
    ``/page/<n>/`` URLs and the year hubs by following links, which is also how
    it discovers the detail pages the hubs exist to link to.
    """

    changefreq = "daily"
    priority = 0.8
    protocol = "https"
    limit = 50000

    def items(self):
        # Imported lazily: hub_views imports indexable_cars from this module.
        from cars.hub_views import hub_paths

        return hub_paths()

    def location(self, obj):
        return obj



class SearchLandingSitemap(Sitemap):
    """Curated make and make/model landing pages for the public search UI."""

    changefreq = "daily"
    priority = 0.7
    protocol = "https"
    limit = 50000

    def items(self):
        from collections import defaultdict

        minimum_lots = 50
        from cars.serializers import _JUNK_MODELS

        junk_makes = {
            "", "NAN", "NONE", "NULL", "N/A",
            "UNKNOWN", "OTHER", "OTHERS", "UNK", "UNKN", "*",
        }

        make_counts = defaultdict(int)
        model_counts = defaultdict(lambda: defaultdict(int))

        for auction, make_field, model_field in (
            ("Copart", "mkn", "modelGroup"),
            ("Iaai", "Make", "Model"),
        ):
            qs = (
                indexable_cars()
                .filter(auction__iexact=auction)
                .exclude(Q(vin__isnull=True) | Q(vin=""))
            )

            rows = (
                qs.values(make_field, model_field)
                .annotate(n=Count("id"))
                .iterator(chunk_size=2000)
            )

            for row in rows:
                raw_make = row[make_field]
                if raw_make is None:
                    continue

                make = " ".join(str(raw_make).upper().split())

                if (
                    make in junk_makes
                    or make.isdigit()
                    or "," in make
                ):
                    continue

                make_key = make.lower()
                count = int(row["n"] or 0)
                make_counts[make_key] += count

                raw_model = row[model_field]
                if raw_model is None:
                    continue

                model = " ".join(str(raw_model).upper().split())

                if (
                    model in _JUNK_MODELS
                    or model.startswith(("UNKNOWN ", "ALL MODELS", "ALL OTHER", "ALL VEHICL"))
                    or len(model) < 2
                    or "," in model
                ):
                    continue

                # Keep numeric names such as Toyota 86 and Porsche 911.
                model_counts[make_key][model] += count

        urls = set()

        for make, count in make_counts.items():
            if count >= minimum_lots:
                urls.add(
                    "/search?" + urlencode([("mkn", make)])
                )

            names = sorted(model_counts.get(make, {}))
            base_models = []

            # Fold suffix/trim variants into their base model.
            for name in names:
                if any(name.startswith(base + " ") for base in base_models):
                    continue
                base_models.append(name)

            for base in base_models:
                # Count the base and its collapsed variants together.
                base_count = sum(
                    n
                    for raw, n in model_counts[make].items()
                    if raw == base or raw.startswith(base + " ")
                )

                if base_count < minimum_lots:
                    continue

                query = urlencode([
                    ("mkn", make),
                    ("modelGroup", base.lower()),
                ])
                urls.add("/search?" + query)

        return sorted(urls)

    def location(self, item):
        return item
