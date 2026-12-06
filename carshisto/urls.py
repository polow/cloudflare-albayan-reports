"""
URL configuration for carshisto project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include, re_path
from cars.staging_views import staging_landing_view, home_landing_view
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
)
from django.conf.urls.static import static
from django.conf import settings
from django.conf.urls.i18n import i18n_patterns
from django.views.generic import TemplateView
# from cars.seo_views import car_seo_view, home_seo_view
from cars.seo_views import car_seo_view, spa_fallback_view
from cars.sitemaps import CarSitemap, SearchLandingSitemap
from cars.sitemap_views import sitemap_index as sitemap_index_view, sitemap_section as sitemap_view
from cars.hub_views import hub_index, hub_make, hub_model, hub_model_year
from marketplace.sitemaps import MarketplaceListingSitemap
from marketplace.public_views import (
    marketplace_grid as marketplace_grid_view,
    listing_detail as marketplace_listing_detail_view,
)
from marketplace.admin_views import (
    marketplace_queue,
    marketplace_detail as staff_marketplace_detail,
    listing_approve,
    listing_reject,
    listing_mark_sold,
    listing_force_withdraw,
)
from marketplace.api import (
    listings_api as mp_listings_api,
    listing_detail_api as mp_listing_detail_api,
    makes_api as mp_makes_api,
    inquiry_create_api as mp_inquiry_create_api,
)
from cars.selected_views import (
    selected_grid as selected_grid_view,
    selected_login as selected_login_view,
    selected_logout as selected_logout_view,
)
from services.public_views import (
    carfax_order_new,
    carfax_order_status,
    carfax_order_pay,
    carfax_order_download,
)
from services.staff_views import (
    reports_queue as carfax_queue,
    report_detail as carfax_staff_detail,
    confirm_payment as carfax_confirm_payment,
    deliver as carfax_deliver,
    cancel as carfax_cancel,
    refund as carfax_refund,
    proof_download as carfax_proof_download,
    pdf_download as carfax_pdf_download,
)

# Rendered to static files by `manage.py build_sitemaps` (cars.sitemap_build);
# the views below only serve those files.
SITEMAPS = {
    'cars': CarSitemap,
    'marketplace': MarketplaceListingSitemap,
    'search': SearchLandingSitemap,
}
# from cars.views import carDetails
from django.conf import settings
from django.conf.urls.static import static
import os
# from cars.views import FrontendAppView, debug_static_file

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# urlpatterns = [
#     # Endpoint to switch languages (important!)
#     path('i18n/', include('django.conf.urls.i18n')),
# ]

urlpatterns = [

    path('testing/', staging_landing_view, name='staging_landing'),
    path('', home_landing_view, name='home_landing'),
    path('root/api/token/', TokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('root/api/token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),


    path('admin/', admin.site.urls),

    # Marketplace JSON API (consumed by React) — MUST be declared BEFORE
    # cars.urls include because cars.urls has a greedy
    # `api/<slug:vin>/<slug:car_slug>/` pattern that would otherwise match.
    path('root/api/marketplace/listings/', mp_listings_api, name='mp_api_listings'),
    path('root/api/marketplace/listings/<int:listing_id>/', mp_listing_detail_api, name='mp_api_listing'),
    path('root/api/marketplace/listings/<int:listing_id>/inquiries/', mp_inquiry_create_api, name='mp_api_inquiry'),
    path('root/api/marketplace/makes/', mp_makes_api, name='mp_api_makes'),

    # Staff-only marketplace queue — also before cars.urls for clarity
    path('root/marketplace/', marketplace_queue, name='mp_queue'),
    path('root/marketplace/<int:listing_id>/', staff_marketplace_detail, name='mp_staff_detail'),
    path('root/marketplace/<int:listing_id>/approve/', listing_approve, name='mp_approve'),
    path('root/marketplace/<int:listing_id>/reject/', listing_reject, name='mp_reject'),
    path('root/marketplace/<int:listing_id>/mark_sold/', listing_mark_sold, name='mp_mark_sold'),
    path('root/marketplace/<int:listing_id>/withdraw/', listing_force_withdraw, name='mp_force_withdraw'),

    # Staff-only Carfax report queue — before cars.urls include for clarity.
    path('root/reports/', carfax_queue, name='carfax_queue'),
    path('root/reports/<int:order_id>/', carfax_staff_detail, name='carfax_staff_detail'),
    path('root/reports/<int:order_id>/confirm-payment/', carfax_confirm_payment, name='carfax_confirm_payment'),
    path('root/reports/<int:order_id>/deliver/', carfax_deliver, name='carfax_deliver'),
    path('root/reports/<int:order_id>/cancel/', carfax_cancel, name='carfax_cancel'),
    path('root/reports/<int:order_id>/refund/', carfax_refund, name='carfax_refund'),
    path('root/reports/<int:order_id>/proof/', carfax_proof_download, name='carfax_proof'),
    path('root/reports/<int:order_id>/pdf/', carfax_pdf_download, name='carfax_pdf'),

    path('root/', include('cars.urls')),

    # path('', home_seo_view, name='home_seo'),
    path('sitemap.xml', sitemap_index_view, {'sitemaps': SITEMAPS}, name='sitemap_index'),
    path('sitemap-<section>.xml', sitemap_view, {'sitemaps': SITEMAPS}, name='django.contrib.sitemaps.views.sitemap'),
    # The slug is decoration: car_seo_view looks the lot up by VIN alone and
    # 301s anything that is not the stored slug to the canonical URL. Stored
    # IAAI slugs come straight from the feed's YearMakeModelSeries, so they
    # contain characters like '&'; matching anything but a '/' keeps those URLs
    # (and the slug-less form) resolvable instead of falling through to the SPA
    # fallback's 404.
    re_path(r'^car/(?P<vin>[A-Za-z0-9]+)(?:/(?P<slug>[^/]*))?/?$', car_seo_view, name='car_seo'),

    # Crawlable browse hubs: they are the only internal links pointing at the
    # car detail pages (robots.txt blocks /search and every query string), so
    # without them the detail URLs are orphans that Google discovers but does
    # not index. NOTE: 'inventory' MUST stay in the SPA fallback exclusion
    # below AND get an nginx location block, like /selected/ and /carfax/.
    path('inventory/', hub_index, name='hub_index'),
    path('inventory/<slug:make_slug>/', hub_make, name='hub_make'),
    path('inventory/<slug:make_slug>/page/<int:page>/', hub_make, name='hub_make_page'),
    path('inventory/<slug:make_slug>/<slug:model_slug>/', hub_model, name='hub_model'),
    path('inventory/<slug:make_slug>/<slug:model_slug>/page/<int:page>/',
         hub_model, name='hub_model_page'),
    path('inventory/<slug:make_slug>/<slug:model_slug>/<int:year>/',
         hub_model_year, name='hub_model_year'),
    path('inventory/<slug:make_slug>/<slug:model_slug>/<int:year>/page/<int:page>/',
         hub_model_year, name='hub_model_year_page'),

    # Public marketplace (server-rendered, indexable).
    # The detail view accepts a clean slug and handles backward-compat
    # for the legacy /marketplace/<slug>-<id>/ pattern (301 redirect).
    path('marketplace/', marketplace_grid_view, name='mp_grid'),
    re_path(r'^marketplace/(?P<slug>[A-Za-z0-9_\-]+)/?$',
            marketplace_listing_detail_view, name='mp_listing_detail'),

    # OTP-gated curated showcase (public). Staff control panel sits at
    # /root/selected/ (registered via cars.urls).
    path('selected/', selected_grid_view, name='selected_grid'),
    path('selected/login/', selected_login_view, name='selected_login'),
    path('selected/logout/', selected_logout_view, name='selected_logout'),

    # Public, no-login Carfax report ordering (server-rendered).
    # NOTE: 'carfax' MUST be in the React SPA fallback exclusion below AND
    # have an nginx location block on the server, otherwise nginx serves
    # index.html and these routes 404 (same gotcha as /selected/).
    path('carfax/', carfax_order_new, name='carfax_new'),
    path('carfax/order/<str:token>/', carfax_order_status, name='carfax_status'),
    path('carfax/order/<str:token>/pay/', carfax_order_pay, name='carfax_pay'),
    path('carfax/order/<str:token>/download/', carfax_order_download, name='carfax_download'),
    # path('debug-js/', debug_static_file),
    # path('', TemplateView.as_view(template_name='index.html')),

]


urlpatterns += [
    path('account/', include('accounts.urls')),
    re_path(r'^(?!root|admin|static|account|media|marketplace|selected|carfax|inventory|sitemap).*$', spa_fallback_view),
]

# Staff-only, record-specific shipping calculator preview.
from django.urls import path as _shipping_preview_path
from cars.shipping_preview_views import (
    shipping_ui_preview_permission as _shipping_ui_preview_permission,
)
urlpatterns.insert(
    0,
    _shipping_preview_path(
        "root/api/shipping-ui-preview/<int:record_id>/",
        _shipping_ui_preview_permission,
        name="shipping_ui_preview_permission",
    )
)
