"""Server-rendered inventory hub pages (/inventory/...).

Why these exist: car detail pages had no crawlable internal links pointing at
them. ``robots.txt`` disallows ``/search``, ``/search*`` and ``/*?*``, so every
browse/filter path in the React SPA is closed to crawlers and the sitemap was
Google's only route into a detail page. Orphaned URLs at this scale is the
textbook cause of "Discovered - currently not indexed".

The hubs form a crawlable link graph over the same set of lots the sitemap
advertises (``cars.sitemaps.indexable_cars``):

    /inventory/                          -> every make
    /inventory/<make>/                   -> models of that make + newest lots
    /inventory/<make>/<model>/           -> lots, plus year links
    /inventory/<make>/<model>/<year>/    -> lots
    <any of the above>/page/<n>/         -> pagination (path-based on purpose:
                                            "?page=" would be blocked by the
                                            "Disallow: /*?*" robots rule)

Pagination is capped at ``MAX_PAGES``; deeper inventory is reachable through
the narrower model/year hubs instead, which keeps SQL OFFSET shallow.
"""
import json
import re
from urllib.parse import urlencode
from html import escape

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, HttpResponsePermanentRedirect
from django.utils.text import slugify

from cars.cache_utils import cached_build
from cars.sitemaps import indexable_cars

SITE_URL = getattr(settings, 'SITE_URL', 'https://al-bayan.ly')

PER_PAGE = 60
# Depth cap: page 25 is already a 1,440-row OFFSET. Anything deeper is better
# reached through a narrower hub (model, then year).
MAX_PAGES = 25
# Taxonomy queries are DISTINCT scans, so they are cached aggressively. Live
# lots turn over daily, not hourly.
TAXONOMY_TTL = 6 * 60 * 60
COUNT_TTL = 60 * 60
# A hub is only advertised in the sitemap once it holds this many live lots.
# The auction feeds carry ~1,300 "makes", most of them trailer manufacturers,
# abbreviations (ACUR vs ACURA) or junk codes with one lot; those pages are
# thin-content candidates for a soft 404, so they stay crawlable from
# /inventory/ but are kept out of the sitemap.
MIN_HUB_LOTS = 5


def _clean(value):
    if value is None:
        return ''
    s = str(value).strip()
    return '' if s.lower() in ('none', 'nan', 'null') else s


def _title(value):
    """'MERCEDES-BENZ' -> 'Mercedes-Benz', 'camry le' -> 'Camry Le'."""
    return re.sub(r'\w+', lambda m: m.group(0).capitalize(), _clean(value))


# --------------------------------------------------------------- taxonomy

def _distinct(field, extra_filter=None):
    qs = indexable_cars()
    if extra_filter is not None:
        qs = qs.filter(extra_filter)
    values = qs.values_list(field, flat=True).distinct()
    return [v for v in (_clean(v) for v in values) if v]


def makes():
    """``{slug: {'label': str, 'values': [db values]}}`` for every make.

    Copart stores the make in ``mkn``, IAAI in ``Make``; the same brand can
    therefore appear under two spellings, which collapse onto one slug.
    """
    def build():
        index = {}
        for field in ('mkn', 'Make'):
            for value in _distinct(field):
                slug = slugify(value)
                if not slug:
                    continue
                entry = index.setdefault(slug, {'label': _title(value), 'values': []})
                if value not in entry['values']:
                    entry['values'].append(value)
        return index

    return cached_build('seo_hub_makes', TAXONOMY_TTL, build)


def models_of(make_slug):
    """``{slug: {'label', 'values'}}`` for the models within one make."""
    def build():
        make = makes().get(make_slug)
        index = {}
        if make:
            for field, label_field in (('modelGroup', 'mkn'), ('Model', 'Make')):
                for value in _distinct(field, _make_q(make['values'], label_field)):
                    slug = slugify(value)
                    if not slug:
                        continue
                    entry = index.setdefault(slug, {'label': _title(value), 'values': []})
                    if value not in entry['values']:
                        entry['values'].append(value)
        return index

    return cached_build(f'seo_hub_models:{make_slug}', TAXONOMY_TTL, build)


def years_of(make_slug, model_slug):
    def build():
        qs = _lots(make_slug, model_slug)
        found = set()
        for field in ('lcy', 'Year'):
            for value in qs.values_list(field, flat=True).distinct():
                value = _clean(value)
                if re.fullmatch(r'(19|20)\d{2}', value):
                    found.add(int(value))
        return sorted(found, reverse=True)

    return cached_build(
        f'seo_hub_years:{make_slug}:{model_slug}', TAXONOMY_TTL, build
    )


def hub_paths():
    """Every hub path worth submitting to a search engine.

    Two grouped queries (one per auction's column pair), *not* one DISTINCT per
    make: walking ``makes()`` and calling ``models_of()`` for each of them is
    ~2,700 sequential scans in a single request, which is why the first version
    of the hub sitemap 500'd in production.
    """
    def build():
        models_by_make = {}
        for make_field, model_field in (('mkn', 'modelGroup'), ('Make', 'Model')):
            rows = (
                indexable_cars()
                .values(make_field, model_field)
                .annotate(n=Count('id'))
                .filter(n__gte=MIN_HUB_LOTS)
            )
            for row in rows.iterator():
                make_slug = slugify(_clean(row[make_field]))
                if not make_slug:
                    continue
                model_slug = slugify(_clean(row[model_field]))
                entry = models_by_make.setdefault(make_slug, set())
                if model_slug:
                    entry.add(model_slug)

        paths = ['/inventory/']
        for make_slug in sorted(models_by_make):
            paths.append(f'/inventory/{make_slug}/')
            paths.extend(
                f'/inventory/{make_slug}/{model_slug}/'
                for model_slug in sorted(models_by_make[make_slug])
            )
        return paths

    return cached_build('seo_hub_paths', TAXONOMY_TTL, build)


def make_counts():
    """``{make slug: live lot count}`` from one grouped query per auction."""
    def build():
        counts = {}
        for field in ('mkn', 'Make'):
            rows = indexable_cars().values(field).annotate(n=Count('id'))
            for row in rows.iterator():
                slug = slugify(_clean(row[field]))
                if slug:
                    counts[slug] = counts.get(slug, 0) + row['n']
        return counts

    return cached_build('seo_hub_make_counts', TAXONOMY_TTL, build)


def _make_q(values, field):
    q = Q()
    for value in values:
        q |= Q(**{f'{field}__iexact': value})
    return q


def _either_q(values, copart_field, iaai_field):
    q = Q()
    for value in values:
        q |= Q(**{f'{copart_field}__iexact': value})
        q |= Q(**{f'{iaai_field}__iexact': value})
    return q


# ------------------------------------------------------------------- lots

def _lots(make_slug, model_slug=None, year=None):
    make = makes().get(make_slug)
    if not make:
        raise Http404
    qs = indexable_cars().filter(_either_q(make['values'], 'mkn', 'Make'))
    if model_slug:
        model = models_of(make_slug).get(model_slug)
        if not model:
            raise Http404
        qs = qs.filter(_either_q(model['values'], 'modelGroup', 'Model'))
    if year:
        qs = qs.filter(Q(lcy=year) | Q(Year=str(year)))
    return qs


def _count(cache_key, qs):
    cached = cache.get(cache_key)
    if cached is None:
        cached = qs.count()
        cache.set(cache_key, cached, COUNT_TTL)
    return cached


# ----------------------------------------------------------------- render

_CSS = (
    'body{margin:0;background:#f5f7fb;color:#0f172a;line-height:1.5;'
    'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif}'
    '.wrap{max-width:1180px;margin:0 auto;padding:18px}'
    'a{color:#2563eb;text-decoration:none}a:hover{text-decoration:underline}'
    'h1{font-size:22px;letter-spacing:-.02em;margin:0 0 4px}'
    '.sub{color:#64748b;font-size:13px;margin-bottom:18px}'
    'nav.crumbs{font-size:13px;color:#64748b;margin-bottom:12px}'
    '.chips{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 20px;padding:0;list-style:none}'
    '.chips li a{display:inline-block;background:#fff;border:1px solid #e2e8f0;'
    'border-radius:999px;padding:5px 12px;font-size:13px;color:#334155}'
    '.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px;'
    'padding:0;margin:0;list-style:none}'
    '.card{background:#fff;border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;display:block}'
    '.card img{width:100%;aspect-ratio:4/3;object-fit:cover;display:block;background:#f1f5f9}'
    '.card .body{padding:10px 12px}'
    '.card h2{margin:0;font-size:15px;font-weight:600}'
    '.card .meta{color:#64748b;font-size:12px;margin-top:2px}'
    '.pager{display:flex;gap:6px;flex-wrap:wrap;margin:24px 0}'
    '.pager a,.pager span{background:#fff;border:1px solid #e2e8f0;border-radius:6px;'
    'padding:6px 11px;font-size:13px;color:#475569}'
    '.pager .current{background:#dbeafe;color:#1e40af;font-weight:600}'
)


def _layout(*, title, description, canonical, body, jsonld, prev_url='', next_url=''):
    rels = ''
    if prev_url:
        rels += f'<link rel="prev" href="{escape(prev_url)}">'
    if next_url:
        rels += f'<link rel="next" href="{escape(next_url)}">'
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>{escape(title)}</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="{escape(description)}">
<link rel="canonical" href="{escape(canonical)}">
<meta property="og:title" content="{escape(title)}">
<meta property="og:description" content="{escape(description)}">
<meta property="og:url" content="{escape(canonical)}">
<meta property="og:type" content="website">
{rels}
<script type="application/ld+json">{jsonld}</script>
<style>{_CSS}</style>
</head><body><div class="wrap">{body}</div></body></html>"""


def _crumbs(trail):
    """``trail`` is ``[(label, url_or_'')]``; the last entry is the current page."""
    bits = []
    for label, url in trail:
        bits.append(f'<a href="{escape(url)}">{escape(label)}</a>' if url else escape(label))
    return '<nav class="crumbs">' + ' › '.join(bits) + '</nav>'


def _breadcrumb_jsonld(trail):
    items = []
    for position, (label, url) in enumerate(trail, start=1):
        item = {'@type': 'ListItem', 'position': position, 'name': label}
        if url:
            item['item'] = SITE_URL + url
        items.append(item)
    return {'@context': 'https://schema.org', '@type': 'BreadcrumbList',
            'itemListElement': items}


def _chips(links):
    if not links:
        return ''
    return '<ul class="chips">' + ''.join(
        f'<li><a href="{escape(url)}">{escape(label)}</a></li>' for label, url in links
    ) + '</ul>'


def _card(car):
    year = _clean(car.lcy) or _clean(car.Year)
    name = ' '.join(p for p in (
        year,
        _title(_clean(car.mkn) or _clean(car.Make)),
        _title(_clean(car.modelGroup) or _clean(car.Model)),
    ) if p)
    meta = [p for p in ('SOLD' if car.lotSold else '',
                        _clean(car.yn) or _clean(car.BranchName),
                        _clean(car.dd) or _clean(car.PrimaryDamageDesc)) if p]
    image = _clean(car.imageL1) or _clean(car.imageH1)
    url = f'/car/{car.vin}/{car.slug}/'
    img_html = (f'<img src="{escape(image)}" alt="{escape(name)}" loading="lazy">'
                if image else '')
    return (
        f'<li><a class="card" href="{escape(url)}">{img_html}'
        f'<div class="body"><h2>{escape(name or car.vin)}</h2>'
        f'<div class="meta">{escape(" · ".join(meta))}</div></div></a></li>'
    ), name, url


def _pager(base_path, page, pages):
    if pages < 2:
        return ''
    bits = []
    if page > 1:
        bits.append(f'<a href="{escape(_page_url(base_path, page - 1))}" rel="prev">‹</a>')
    for n in range(1, pages + 1):
        if abs(n - page) <= 2 or n in (1, pages):
            if n == page:
                bits.append(f'<span class="current">{n}</span>')
            else:
                bits.append(f'<a href="{escape(_page_url(base_path, n))}">{n}</a>')
    if page < pages:
        bits.append(f'<a href="{escape(_page_url(base_path, page + 1))}" rel="next">›</a>')
    return '<div class="pager">' + ''.join(bits) + '</div>'


def _page_url(base_path, page):
    return base_path if page <= 1 else f'{base_path}page/{page}/'


def _listing_page(request, *, base_path, page, qs, count_key, heading, description,
                  trail, extra_links=()):
    total = _count(count_key, qs)
    pages = max(1, min(MAX_PAGES, (total + PER_PAGE - 1) // PER_PAGE))
    if page > pages:
        raise Http404
    start = (page - 1) * PER_PAGE
    cars = list(
        qs.only('vin', 'slug', 'lcy', 'Year', 'mkn', 'Make', 'modelGroup', 'Model',
                'yn', 'BranchName', 'dd', 'PrimaryDamageDesc', 'imageL1', 'imageH1',
                'lotSold')
        .order_by('-id')[start:start + PER_PAGE]
    )

    cards, list_items = [], []
    for position, car in enumerate(cars, start=start + 1):
        card_html, name, url = _card(car)
        cards.append(card_html)
        list_items.append({'@type': 'ListItem', 'position': position,
                           'name': name, 'url': SITE_URL + url})

    if page > 1:
        heading = f'{heading} - page {page}'
    canonical = SITE_URL + _page_url(base_path, page)
    jsonld = [
        _breadcrumb_jsonld(trail),
        {'@context': 'https://schema.org', '@type': 'ItemList',
         'name': heading, 'numberOfItems': total, 'itemListElement': list_items},
    ]
    body = (
        _crumbs(trail)
        + f'<h1>{escape(heading)}</h1>'
        + f'<div class="sub">{escape(description)}</div>'
        + _chips(extra_links)
        + (f'<ul class="grid">{"".join(cards)}</ul>' if cards
           else '<p>No current lots here. Browse <a href="/inventory/">all makes</a>.</p>')
        + _pager(base_path, page, pages)
    )
    html = _layout(
        title=f'{heading} | Albayan Auction',
        description=description,
        canonical=canonical,
        body=body,
        jsonld=json.dumps(jsonld, ensure_ascii=False),
        prev_url=SITE_URL + _page_url(base_path, page - 1) if page > 1 else '',
        next_url=SITE_URL + _page_url(base_path, page + 1) if page < pages else '',
    )
    response = HttpResponse(html, content_type='text/html; charset=utf-8')
    response['Cache-Control'] = 'public, max-age=1800, stale-while-revalidate=3600'
    response['X-Robots-Tag'] = 'index, follow' if cars else 'noindex, follow'
    return response




# ---------------------------------------------------------------
# Legacy inventory URLs now redirect to the equivalent React search.
# Values are normalized to match the exact lowercase sitemap URLs.
# ---------------------------------------------------------------
def _hub_search_redirect(make, model=None, year=None):
    def normalized(entry):
        values = entry.get('values') or []
        value = values[0] if values else entry.get('label', '')
        return ' '.join(str(value).upper().split()).lower()

    make_value = normalized(make)
    if not make_value:
        raise Http404

    params = [('mkn', make_value)]

    if model is not None:
        model_value = normalized(model)
        if not model_value:
            raise Http404
        params.append(('modelGroup', model_value))

    if year is not None:
        year_value = str(int(year))
        params.extend([
            ('year_min', year_value),
            ('year_max', year_value),
        ])

    return HttpResponsePermanentRedirect('/search?' + urlencode(params))


# ------------------------------------------------------------------ views

def hub_index(request):
    return HttpResponsePermanentRedirect('/search')



def hub_make(request, make_slug, page=1):
    make_slug = slugify(make_slug)
    make = makes().get(make_slug)
    if not make:
        raise Http404
    return _hub_search_redirect(make)



def hub_model(request, make_slug, model_slug, page=1):
    make_slug = slugify(make_slug)
    model_slug = slugify(model_slug)

    make = makes().get(make_slug)
    model = models_of(make_slug).get(model_slug) if make else None

    if not (make and model):
        raise Http404

    return _hub_search_redirect(make, model)



def hub_model_year(request, make_slug, model_slug, year, page=1):
    make_slug = slugify(make_slug)
    model_slug = slugify(model_slug)
    year = int(year)

    make = makes().get(make_slug)
    model = models_of(make_slug).get(model_slug) if make else None

    if not (make and model):
        raise Http404

    if year not in years_of(make_slug, model_slug):
        raise Http404

    return _hub_search_redirect(make, model, year)

