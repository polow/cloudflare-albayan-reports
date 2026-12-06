from django.views.decorators.cache import cache_page
from django.utils.decorators import method_decorator
from django.shortcuts import render, redirect
from .models import BidCalculatorEvent, Car, BuyerInfo, CarView
import json, logging, time
from django.core.cache import cache, caches
from django.core.cache.backends.base import InvalidCacheBackendError
from django.core.exceptions import ImproperlyConfigured
import hashlib
from django.http.response import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.utils import timezone as timeZon
from datetime import datetime, timezone, timedelta
from django.db.models import Q, F
from django.shortcuts import get_object_or_404
from django.views.generic import ListView
from .utils import updateAuctionInfo, getIaaiInfo
from .cache_utils import cached_build
from .price_history import price_history
from django.core.paginator import Paginator
from django_serverside_datatable.views import ServerSideDatatableView
from django.utils.translation import gettext as _
from rest_framework import generics
from .serializers import CarSerializer
from django.utils.timezone import now
from django.views.generic import TemplateView
from django.shortcuts import render
from rest_framework.pagination import PageNumberPagination
from django.db.models import IntegerField
from django.db.models.functions import Cast
from urllib.parse import urlparse
import re

logger = logging.getLogger(__name__)


@csrf_exempt
@require_POST
def record_bid_calculator_event(request):
    """Record a validated, anonymized calculator state for staff insights."""
    try:
        payload = json.loads(request.body or "{}")
        car = Car.objects.get(pk=int(payload.get("car_id")))
        bid_amount = float(payload.get("bid_amount"))
        total_usd = float(payload.get("total_usd"))
    except (Car.DoesNotExist, TypeError, ValueError, json.JSONDecodeError):
        return JsonResponse({"detail": "Invalid calculator event"}, status=400)

    if not (0 <= bid_amount <= 10_000_000 and 0 <= total_usd <= 10_000_000):
        return JsonResponse({"detail": "Invalid calculator amounts"}, status=400)

    session = getattr(request, "session", None)
    if session is not None and not session.session_key:
        session.create()
    ua = (request.META.get("HTTP_USER_AGENT", "") or "")[:512]
    is_bot = bool(_BOT_RE.search(ua)) if ua else False
    session_key = (session.session_key if session is not None else None) or None

    BidCalculatorEvent.objects.create(
        car=car,
        session_key=session_key,
        is_bot=is_bot,
        event_type="state",
        bid_amount=round(bid_amount, 2),
        total_usd=round(total_usd, 2),
        exchange_rate=payload.get("exchange_rate") or None,
        body_style=str(payload.get("body_style") or "")[:64],
        office_fee_included=bool(payload.get("office_fee_included")),
        auction=(car.auction or "")[:16],
    )
    return JsonResponse({"ok": True})


# import os
# from carshisto import settings
# from django.http import HttpResponse
# from django.views.decorators.csrf import csrf_exempt



# ---------------------------------------------------------------------------
# View tracking (Iter2): log a row to CarView every time a detail page is
# rendered. Dedupes per (session/ip, car, hour) via Django cache so a refresher
# doesn't inflate counts. Failures are swallowed — view logging must NEVER
# break the page.
# ---------------------------------------------------------------------------
_CAR_VIEW_DEDUPE_TTL = 60 * 60  # 1 hour
# View-tracking writes one cache entry per (visitor, car, hour). Crawlers alone
# produce thousands per hour, which would cull the shared cache and evict the
# taxonomy entries whose rebuild is a multi-million row scan - so this churn
# lives in its own cache.
try:
    _view_cache = caches['view_tracking']
except (InvalidCacheBackendError, ImproperlyConfigured):
    # Not configured, or its directory can't be created (FileBasedCache raises
    # ImproperlyConfigured then) - dedupe in the shared cache instead.
    _view_cache = cache

# Bot detection: case-insensitive substring/regex match against User-Agent.
_BOT_RE = re.compile(
    r"(?:googlebot|bingbot|slurp|duckduckbot|baiduspider|yandex|sogou|exabot|"
    r"facebookexternalhit|facebot|twitterbot|linkedinbot|whatsapp|slackbot|"
    r"discordbot|telegrambot|ahrefsbot|semrushbot|mj12bot|dotbot|applebot|"
    r"archive\.org|ia_archiver|bytespider|petalbot|gptbot|claudebot|anthropic|"
    r"ccbot|amazonbot|mediapartners-google|pingdom|uptimerobot|gtmetrix|"
    r"lighthouse|pagespeed|censys|shodan|curl/|wget/|python-requests|python/|"
    r"go-http-client|java/|okhttp|libwww|apache-httpclient|crawler|spider|"
    r"bot|bots)",
    re.IGNORECASE,
)


def _client_ip(request):
    """Pick the real client IP, preferring CF-Connecting-IP, then XFF[0], then REMOTE_ADDR."""
    cf = request.META.get("HTTP_CF_CONNECTING_IP", "").strip()
    if cf:
        return cf
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if xff:
        first = xff.split(",")[0].strip()
        if first:
            return first
    return (request.META.get("REMOTE_ADDR", "") or "").strip() or None


# === iter6.2: GeoIP country resolver (DB-IP / MaxMind .mmdb) ===
_GEOIP_DB_PATH = "/var/www/carshisto/geoip/dbip-country-lite.mmdb"
_geoip_reader = None
def _country_for_ip(ip):
    global _geoip_reader
    if not ip:
        return None
    try:
        if _geoip_reader is None:
            import os
            if not os.path.exists(_GEOIP_DB_PATH):
                return None
            import geoip2.database
            _geoip_reader = geoip2.database.Reader(_GEOIP_DB_PATH)
        rec = _geoip_reader.country(ip)
        cc = (rec.country.iso_code or "").upper()[:2]
        return cc or None
    except Exception:
        return None
# === end iter6.2 ===

def _referrer_from(request):
    """Referer header and its hostname, both trimmed to their column widths."""
    raw = (request.META.get("HTTP_REFERER", "") or "").strip()
    if not raw:
        return None, None
    try:
        host = (urlparse(raw).hostname or "").lower()[:255] or None
    except ValueError:
        host = None
    return raw[:512], host


def _log_car_view(request, car):
    if car is None:
        return
    try:
        ua = (request.META.get("HTTP_USER_AGENT", "") or "")[:512]
        is_bot = bool(_BOT_RE.search(ua)) if ua else False

        # Identifier for cache-based dedupe: prefer session key, fall back to IP.
        # Crawlers never reuse a session cookie, so creating one per hit only
        # bloats django_session; they are deduped by IP instead.
        ident = ""
        if not is_bot:
            try:
                sess = getattr(request, "session", None)
                if sess is not None:
                    if not sess.session_key:
                        sess.create()
                    ident = sess.session_key or ""
            except Exception:
                ident = ""
        ip = _client_ip(request)
        if not ident:
            ident = ip or ""

        bucket = hashlib.md5(
            f"{ident}|{car.pk}|{int(time.time() // _CAR_VIEW_DEDUPE_TTL)}".encode("utf-8")
        ).hexdigest()
        key = f"carview:dedupe:{bucket}"

        # Dedupe is best-effort: a broken cache (unwritable directory, evicted
        # entry) must cost us a duplicate row at worst, never the row itself.
        try:
            if _view_cache.get(key):
                return
            _view_cache.set(key, 1, _CAR_VIEW_DEDUPE_TTL)
        except Exception:
            logger.warning("car view dedupe cache unavailable", exc_info=True)

        try:
            ipaddr_field = ip if ip else None
            if ipaddr_field and ":" not in ipaddr_field and "." not in ipaddr_field:
                ipaddr_field = None  # GenericIPAddressField is strict; bail on garbage
        except Exception:
            ipaddr_field = None

        referrer, referrer_host = _referrer_from(request)

        CarView.objects.create(
            car=car,
            session_key=(ident[:64] if ident else None),
            ip_address=ipaddr_field,
            user_agent=ua or None,
            is_bot=is_bot,
            country_code=_country_for_ip(ipaddr_field),
            referrer=referrer,
            referrer_host=referrer_host,
        )
    except Exception:
        # Never let view tracking break the page - but say so, otherwise the
        # insights dashboard just goes quiet with no clue why.
        logger.warning("car view logging failed", exc_info=True)


def extract_lot_digits(value):
    match = re.search(r'\d+', value)
    return match.group(0) if match else value

class FrontendAppView(TemplateView):
    template_name = "index.html"

    def get(self, request, *args, **kwargs):
        print("FrontendAppView triggered on path:", request.path)
        return render(request, self.template_name)

def is_valid_queryparam(param):
    return param != '' and param is not None

def filter(request):
    # Use timezone-aware now and only include auctions that are at least 5 minutes from now
    now = timeZon.localtime()
    threshold = now + timedelta(minutes=5)
    qs = Car.objects.filter(Q(auction='Copart', ad__gte=threshold) | Q(auction='Iaai', AuctionDateTime__gte=threshold))
    title_contains_query = request.GET.get('title_contains')
    id_exact_query = request.GET.get('id_exact')
    vin_exact_query = request.GET.get('vin_exact')
    title_or_author_query = request.GET.get('title_or_author')
    odo_min = request.GET.get('odo_min')
    odo_max = request.GET.get('odo_max')
    bnp_min = request.GET.get('bnp_min')
    bnp_max = request.GET.get('bnp_max')
    year_min = request.GET.get('year_min')
    date_max = request.GET.get('date_max')
    make = request.GET.get('make')
    reviewed = request.GET.get('reviewed')
    not_reviewed = request.GET.get('notReviewed')
    # queryset = Car.objects.filter(Q(lot_number__icontains=q) | Q(mkn__icontains=q) | Q(Make__icontains=q) | Q(ld__icontains=q) | Q(Model__icontains=q) | Q(auction__icontains=q)| Q(yn__icontains[...]
    if is_valid_queryparam(title_contains_query):
        qs = qs.filter(ld__icontains=title_contains_query)

    elif is_valid_queryparam(id_exact_query):
        qs = qs.filter(id=id_exact_query)
    elif is_valid_queryparam(vin_exact_query):
        qs = qs.filter(vin=vin_exact_query)

    # elif is_valid_queryparam(title_or_author_query):
    #     qs = qs.filter(Q(ld__icontains=title_or_author_query)
    #                    | Q(author__name__icontains=title_or_author_query)
    #                    ).distinct()

    if is_valid_queryparam(odo_min):
        qs = qs.filter(orr__gte=odo_min)

    if is_valid_queryparam(odo_max):
        qs = qs.filter(orr__lt=odo_max)

    if is_valid_queryparam(year_min):
        qs = qs.filter(yn__gte=year_min)

    if is_valid_queryparam(date_max):
        qs = qs.filter(publish_date__lt=date_max)

    if is_valid_queryparam(make) and make != 'Choose...':
        qs = qs.filter(mkn=make)

    if reviewed == 'on':
        qs = qs.filter(reviewed=True)

    elif not_reviewed == 'on':
        qs = qs.filter(reviewed=False)

    return qs

def advancedCarFilter(request):
    qs = filter(request)
    paginator = Paginator(qs, 20)
    page = request.GET.get('page')
    page_obj = paginator.get_page(page)
    context = {
        'queryset': qs,
        'categories': Car.objects.all(),
        'page_obj': page_obj
    }
    return render(request, "advance_search.html", context)



class CarListAPIView(generics.ListAPIView):
    serializer_class = CarSerializer

    class StandardResultsSetPagination(PageNumberPagination):
        page_size = 20
        page_size_query_param = 'page_size'
        max_page_size = 100

    pagination_class = StandardResultsSetPagination

    # -------------------------------------------------------------
    # Helper: Build lot_number / VIN filter
    # -------------------------------------------------------------
    def build_lot_filters(self, raw):
        """
        VIN input: exact VIN match only.
        Numeric input: Copart lot_number or IAAI StockNumber.
        """
        raw = (raw or "").strip()

        vin_candidate = raw.upper()
        if len(vin_candidate) == 17 and vin_candidate.isalnum():
            return Q(vin=vin_candidate)

        digits = re.findall(r"\d+", raw)
        if not digits:
            return Q(pk__in=[])

        number = digits[0]

        return (
            Q(auction="Copart", lot_number__contains=number)
            | Q(auction="Iaai", StockNumber=number)
        )

    # -------------------------------------------------------------
    # Main queryset
    # -------------------------------------------------------------
    def get_queryset(self):
        params = self.request.query_params
        # Keep rows that have a make in their own auction's field.
        # Copart stores it in mkn; IAAI stores it in Make.
        has_make = (
            (Q(auction__iexact="Copart") & Q(mkn__isnull=False) & ~Q(mkn=""))
            | (Q(auction__iexact="Iaai") & Q(Make__isnull=False) & ~Q(Make=""))
        )
        queryset = (
            Car.objects.all()
            .exclude(vin__isnull=True).exclude(vin='')
            .filter(has_make)
        )

        # -------------------------------------------------------------
        # 1️⃣ LOT NUMBER SEARCH OVERRIDES EVERYTHING
        # -------------------------------------------------------------
        # Explicit VIN parameter
        vin_param = params.get("vin")
        if vin_param:
            vin_candidate = vin_param.strip().upper()
            if len(vin_candidate) != 17 or not vin_candidate.isalnum():
                return Car.objects.none()

            return Car.objects.filter(vin=vin_candidate).order_by("id")

        # Search input may contain a VIN, Copart lot URL, or IAAI stock number
        lot_number = params.get("lot_number")
        if lot_number:
            return Car.objects.filter(
                self.build_lot_filters(lot_number)
            ).order_by("id")

        # -------------------------------------------------------------
        # 2️⃣ AUCTIONS & OTHER FILTERS
        # -------------------------------------------------------------
        auction_param = params.get("auction")
        raw_auctions = (
            [a.strip() for a in auction_param.split(",") if a.strip()]
            if auction_param else ["Copart", "Iaai"]
        )

        canonical_auctions = {
            "copart": "Copart",
            "iaai": "Iaai",
        }
        auctions = [
            canonical_auctions.get(a.lower(), a)
            for a in raw_auctions
        ]
        auctions_lower = [a.lower() for a in auctions]

        combined_q = Q()

        for auction in auctions:
            auc = auction.lower()
            q = Q(auction=auction)

            # Hide sold
            if params.get("hide_sold", "true").lower() == "true":
                q &= Q(lotSold=False)

            # Make
            mkn = params.get("mkn")
            if mkn:
                q &= Q(Make__iexact=mkn) if auc == "iaai" else Q(mkn__iexact=mkn)

            # Model
            model = params.get("modelGroup")
            if model:
                q &= Q(Model__icontains=model) if auc == "iaai" else Q(ld__icontains=model)

            # Year
            year_min, year_max = params.get("year_min"), params.get("year_max")
            if year_min or year_max:
                if auc == "iaai":
                    if year_min: q &= Q(Year__gte=int(year_min))
                    if year_max: q &= Q(Year__lte=int(year_max))
                else:
                    if year_min: q &= Q(lcy__gte=int(year_min))
                    if year_max: q &= Q(lcy__lte=int(year_max))

            # Location - FIX: Handle IAAI fallback location format
            yn = params.get("yn")
            if yn:
                if auc == "iaai":
                    # IAAI location can be in two formats:
                    # 1. Real branch name (e.g., "Long Island (NY)")
                    # 2. Fallback Name + (State) (e.g., "Chicago-South (IL)")
                    # Try both BranchName and Name (State) format
                    q &= (Q(BranchName__iexact=yn) | 
                          (Q(Name__icontains=yn.split('(')[0].strip()) & 
                           Q(State__icontains=yn.split('(')[1].replace(')', '').strip())))
                else:
                    q &= Q(yn__iexact=yn)

            # Drivetrain
            drive = params.get("drive")
            if drive:
                if auc == "iaai":
                    mapping = {"FWD": "FWD", "RWD": "RWD", "AWD": ["AWD", "4x4", "4x2", "2x4"]}
                    v = mapping.get(drive)
                    q &= Q(DriveLineTypeDesc__in=v) if isinstance(v, list) else Q(DriveLineTypeDesc__iexact=v)
                else:
                    mapping = {
                        "FWD": "Front-wheel Drive",
                        "RWD": "Rear-wheel drive",
                        "AWD": ["All wheel drive", "4x4 w/Front Whl Drv", "4x4 w/Rear Wheel Drv"],
                    }
                    v = mapping.get(drive)
                    q &= Q(drv__in=v) if isinstance(v, list) else Q(drv__iexact=v)

            # Has key
            raw = (
                params.get("has_key_copart") if auc == "copart" else
                params.get("has_key_iaai") if auc == "iaai" else
                params.get("has_key")
            )
            if raw:
                v = raw.lower()
                if auc == "iaai":
                    if v in ("has", "yes", "true", "y", "1"):
                        q &= Q(KeyFOB="TRUE")
                    elif v in ("no", "false", "n", "0"):
                        q &= Q(KeyFOB="FALSE")
                else:
                    if v in ("has", "yes", "true", "y", "1"):
                        q &= Q(hk="YES")
                    elif v in ("no", "false", "n", "0"):
                        q &= Q(hk__in=["NO", "EXM"])
                    elif v == "exm":
                        q &= Q(hk="EXM")

            # Odometer
            od_min, od_max = params.get("odometer_min"), params.get("odometer_max")
            if od_min or od_max:
                if auc == "iaai":
                    if od_min: q &= Q(ODOValue__gte=int(od_min))
                    if od_max: q &= Q(ODOValue__lte=int(od_max))
                else:
                    queryset = queryset.annotate(orr_int=Cast("orr", IntegerField()))
                    if od_min: q &= Q(orr_int__gte=int(od_min))
                    if od_max: q &= Q(orr_int__lte=int(od_max))

            # Buy Now Price
            bnp_min, bnp_max = params.get("bnp_min"), params.get("bnp_max")
            if auc == "iaai":
                if bnp_min: q &= Q(minimumBidAmount__gte=int(bnp_min))
                if bnp_max: q &= Q(minimumBidAmount__lte=int(bnp_max))
            else:
                if bnp_min: q &= Q(bnp__gte=int(bnp_min))
                if bnp_max: q &= Q(bnp__lte=int(bnp_max))

            combined_q |= q

        queryset = queryset.filter(combined_q)

        # -------------------------------------------------------------
        # 4️⃣ Future auction time filter
        # -------------------------------------------------------------
        try:
            threshold = timeZon.localtime() + timedelta(minutes=5)
        except:
            threshold = datetime.now(timezone.utc) + timedelta(minutes=5)

        # Same rows as the per-auction OR it replaces (unified_auction_date is
        # NULL for anything that is neither Copart nor IAAI), but as a single
        # range predicate the ordering index can serve.
        queryset = queryset.filter(unified_auction_date__gte=threshold)

        # -------------------------------------------------------------
        # 5️⃣ Global key filter if both auctions selected
        # -------------------------------------------------------------
        if "copart" in auctions_lower and "iaai" in auctions_lower:
            cop = params.get("has_key_copart") or params.get("has_key")
            iaa = params.get("has_key_iaai") or params.get("has_key")
            key_q = Q()
            applied = False

            if cop:
                v = cop.lower()
                if v in ("has", "yes", "true", "y", "1"):
                    key_q |= Q(hk="YES"); applied = True
                elif v in ("no", "false", "n", "0"):
                    key_q |= Q(hk__in=["NO", "EXM"]); applied = True
                elif v == "exm":
                    key_q |= Q(hk="EXM"); applied = True

            if iaa:
                v = iaa.lower()
                if v in ("has", "yes", "true", "y", "1"):
                    key_q |= Q(KeyFOB="TRUE"); applied = True
                elif v in ("no", "false", "n", "0"):
                    key_q |= Q(KeyFOB="FALSE"); applied = True

            if applied:
                queryset = queryset.filter(key_q)

        # -------------------------------------------------------------
        # 6️⃣ Sort by unified auction date
        # -------------------------------------------------------------
        return queryset.order_by(
            "-unified_auction_date" if params.get("sort") == "auction_date_desc" else "unified_auction_date",
            "pk",
        )


class CarSearchTestAPIView(CarListAPIView):
    """
    Enhanced, isolated search endpoint that powers the experimental
    /search-test page. It is a strict superset of CarListAPIView:

      * make / model / location accept multiple comma-separated values
        (e.g. ?mkn=TOYOTA,KIA&yn=Long Island (NY),Dallas (TX))
      * a single unified "has keys" param (has_key) is applied to both
        auctions, mapped to each auction's own field (Copart hk / IAAI
        KeyFOB); legacy per-auction params are still accepted
      * numeric range params are parsed defensively (bad input is ignored
        instead of 500ing)

    The live /search endpoint (CarListAPIView) is deliberately left
    untouched so this can be validated in production without risk.
    """

    @staticmethod
    def _multi(params, key):
        """De-duped list of stripped, non-empty values from a param that may
        be comma-separated and/or repeated (?mkn=A,B or ?mkn=A&mkn=B)."""
        raw_values = params.getlist(key) or []
        out = []
        for chunk in raw_values:
            for piece in str(chunk).split(","):
                piece = piece.strip()
                if piece and piece not in out:
                    out.append(piece)
        return out

    @staticmethod
    def _to_int(value):
        try:
            return int(str(value).strip())
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _iaai_location_q(loc):
        """Match one IAAI location against BranchName OR the Name (State)
        fallback (mirrors carDetails()/unique_locations() placeholder logic)."""
        loc = loc.strip()
        q = Q(BranchName__iexact=loc)
        if "(" in loc and ")" in loc:
            name_part = loc.split("(")[0].strip()
            state_part = loc.split("(")[1].replace(")", "").strip()
            if name_part:
                inner = Q(Name__icontains=name_part)
                if state_part:
                    inner &= Q(State__icontains=state_part)
                q |= inner
        return q

    @staticmethod
    def _key_q(auc, raw):
        """Key-availability Q for a single auction, or None if unrecognized."""
        v = str(raw).lower()
        if auc == "iaai":
            # IAAI KeyFOB is stored as a stringified boolean ("True"/"False",
            # from the JSON attribute) — NOT "TRUE"/"FALSE" — so match
            # case-insensitively (also tolerate Yes/No), otherwise every IAAI
            # key filter returns nothing.
            if v in ("has", "yes", "true", "y", "1"):
                return Q(KeyFOB__iexact="TRUE") | Q(KeyFOB__iexact="YES")
            if v in ("no", "false", "n", "0"):
                return Q(KeyFOB__iexact="FALSE") | Q(KeyFOB__iexact="NO")
        else:
            if v in ("has", "yes", "true", "y", "1"):
                return Q(hk="YES")
            if v in ("no", "false", "n", "0"):
                return Q(hk__in=["NO", "EXM"])
            if v == "exm":
                return Q(hk="EXM")
        return None

    def get_queryset(self):
        params = self.request.query_params
        # Keep rows that have a make in their own auction's field: Copart stores
        # it in `mkn`, IAAI in `Make`. The live endpoint excludes on `mkn` only,
        # which silently drops every IAAI car (IAAI ingest never sets `mkn`), so
        # here we require the auction-appropriate make instead.
        has_make = (
            (Q(auction__iexact="Copart") & Q(mkn__isnull=False) & ~Q(mkn=""))
            | (Q(auction__iexact="Iaai") & Q(Make__isnull=False) & ~Q(Make=""))
        )
        queryset = (
            Car.objects.all()
            .exclude(vin__isnull=True).exclude(vin='')
            .filter(has_make)
        )

        # 1) Lot number / VIN search overrides every other filter. Uses the
        #    shared build_lot_filters() so it matches Copart lot numbers,
        #    IAAI stock numbers AND 17-char VINs (the live endpoint only
        #    matched IAAI StockNumber).
        lot_number = params.get("lot_number")
        if lot_number and lot_number.strip():
            lot_filters = self.build_lot_filters(lot_number)
            if not lot_filters:
                return Car.objects.none()
            return (
                queryset.filter(lot_filters)
                .order_by("unified_auction_date", "pk")
            )

        # 2) Auctions + facets
        auction_param = params.get("auction")
        auctions = (
            [a.strip() for a in auction_param.split(",") if a.strip()]
            if auction_param else ["Copart", "Iaai"]
        )
        auctions_lower = [a.lower() for a in auctions]

        makes = self._multi(params, "mkn")
        models = self._multi(params, "modelGroup")
        locations = self._multi(params, "yn")

        year_min, year_max = self._to_int(params.get("year_min")), self._to_int(params.get("year_max"))
        od_min, od_max = self._to_int(params.get("odometer_min")), self._to_int(params.get("odometer_max"))
        bnp_min, bnp_max = self._to_int(params.get("bnp_min")), self._to_int(params.get("bnp_max"))
        drive = params.get("drive")
        hide_sold = params.get("hide_sold", "true").lower() == "true"

        # Copart odometer lives in the text column `orr`; cast once, only when needed.
        if ("copart" in auctions_lower) and (od_min is not None or od_max is not None):
            queryset = queryset.annotate(orr_int=Cast("orr", IntegerField()))

        combined_q = Q()
        for auction in auctions:
            auc = auction.lower()
            q = Q(auction__iexact=auction)

            if hide_sold:
                q &= Q(lotSold=False)

            if makes:
                field = "Make" if auc == "iaai" else "mkn"
                mq = Q()
                for m in makes:
                    mq |= Q(**{f"{field}__iexact": m})
                q &= mq

            if models:
                field = "Model" if auc == "iaai" else "ld"
                mq = Q()
                for md in models:
                    mq |= Q(**{f"{field}__icontains": md})
                q &= mq

            if year_min is not None or year_max is not None:
                if auc == "iaai":
                    if year_min is not None: q &= Q(Year__gte=year_min)
                    if year_max is not None: q &= Q(Year__lte=year_max)
                else:
                    if year_min is not None: q &= Q(lcy__gte=year_min)
                    if year_max is not None: q &= Q(lcy__lte=year_max)

            if locations:
                lq = Q()
                for loc in locations:
                    lq |= self._iaai_location_q(loc) if auc == "iaai" else Q(yn__iexact=loc.strip())
                q &= lq

            if drive:
                if auc == "iaai":
                    mapping = {"FWD": "FWD", "RWD": "RWD", "AWD": ["AWD", "4x4", "4x2", "2x4"]}
                    v = mapping.get(drive)
                    if v is not None:
                        q &= Q(DriveLineTypeDesc__in=v) if isinstance(v, list) else Q(DriveLineTypeDesc__iexact=v)
                else:
                    mapping = {
                        "FWD": "Front-wheel Drive",
                        "RWD": "Rear-wheel drive",
                        "AWD": ["All wheel drive", "4x4 w/Front Whl Drv", "4x4 w/Rear Wheel Drv"],
                    }
                    v = mapping.get(drive)
                    if v is not None:
                        q &= Q(drv__in=v) if isinstance(v, list) else Q(drv__iexact=v)

            # Single unified "has keys" control applies to both auctions;
            # _key_q normalizes to the right per-auction field (Copart hk /
            # IAAI KeyFOB). Legacy per-auction params are still honored.
            raw_key = params.get("has_key") or (
                params.get("has_key_copart") if auc == "copart" else
                params.get("has_key_iaai") if auc == "iaai" else
                None
            )
            if raw_key:
                kq = self._key_q(auc, raw_key)
                if kq is not None:
                    q &= kq

            if od_min is not None or od_max is not None:
                if auc == "iaai":
                    if od_min is not None: q &= Q(ODOValue__gte=od_min)
                    if od_max is not None: q &= Q(ODOValue__lte=od_max)
                else:
                    if od_min is not None: q &= Q(orr_int__gte=od_min)
                    if od_max is not None: q &= Q(orr_int__lte=od_max)

            if auc == "iaai":
                if bnp_min is not None: q &= Q(minimumBidAmount__gte=bnp_min)
                if bnp_max is not None: q &= Q(minimumBidAmount__lte=bnp_max)
            else:
                if bnp_min is not None: q &= Q(bnp__gte=bnp_min)
                if bnp_max is not None: q &= Q(bnp__lte=bnp_max)

            combined_q |= q

        queryset = queryset.filter(combined_q)

        # 3) Future auctions only
        try:
            threshold = timeZon.localtime() + timedelta(minutes=5)
        except Exception:
            threshold = datetime.now(timezone.utc) + timedelta(minutes=5)
        queryset = queryset.filter(unified_auction_date__gte=threshold)

        # 4) Sort by unified auction date
        return queryset.order_by(
            "-unified_auction_date" if params.get("sort") == "auction_date_desc" else "unified_auction_date",
            "pk",
        )


def unique_locations(request):
    # Copart locations live in `yn`; IAAI locations live in `BranchName`.
    # IAAI BranchName is sometimes a placeholder ('Dream Rides',
    # 'Virtual Lane A/B') in which case the real yard is Name (State) -
    # same fallback used in carDetails()/car_detail_json().
    # This does DISTINCT scans over the whole (multi-million row) Car table, so
    # the computed list is cached - the set of yards changes slowly and the raw
    # query is otherwise slow enough that the browser aborts it.
    # cached_build() keeps a miss from turning into one scan per concurrent
    # request: a rebuild happens once, everyone else is served the previous
    # list. Four workers each running this query is what turned crawler traffic
    # into WORKER TIMEOUTs and 502s on unrelated pages.
    def build():
        _IAAI_PLACEHOLDERS = ('Dream Rides', 'Virtual Lane A', 'Virtual Lane B', 'Electric Vehicle Auctions', 'REC RIDES - Online-Exclusive', 'Specialty Division')
        result = set()

        # Copart yards
        for yn in (Car.objects
                   .filter(auction='Copart')
                   .values_list('yn', flat=True)
                   .distinct()):
            if yn and str(yn).strip():
                result.add(str(yn).strip())

        # IAAI yards: BranchName, with Name (State) fallback for placeholders
        for branch, name, state in (Car.objects
                                    .filter(auction='Iaai')
                                    .values_list('BranchName', 'Name', 'State')
                                    .distinct()):
            loc = ''
            if branch and str(branch) not in _IAAI_PLACEHOLDERS:
                loc = str(branch).strip()
            elif name:
                loc = f"{str(name).strip()} ({str(state or '').replace(' ', '')})"
            if loc:
                result.add(loc)

        return sorted(result, key=lambda x: x.lower())

    locations = cached_build('unique_locations', 60 * 60, build)
    return JsonResponse(locations, safe=False)

def unique_mkn(request):
    locations = Car.objects.values_list('mkn', flat=True).filter(Q(mkn="BENTLEY")|Q(mkn="BMW")|Q(mkn="MAZDA")|Q(mkn="INFINITI")|Q(mkn="CADILLAC")|Q(mkn="CATERPILLAR")|Q(mkn="CHEVROLET")|Q(mkn="CHRYSLER")|Q(mkn="JEEP")|Q(mkn="AUDI")|Q(mkn="DATSUN")|Q(mkn="DODGE")|Q(mkn="FORD")|Q(mkn="GENESIS")|Q(mkn="HYUNDAI")|Q(mkn="KIA")|Q(mkn="TOYOTA")|Q(mkn="YAMAHA")|Q(mkn="MERCEDES-BENZ")|Q(mkn="VOLVO")|Q(mkn="HONDA")|Q(mkn="VOLKSWAGEN")).distinct()
    return JsonResponse(list(locations), safe=False)


class CarsHome(ListView):
    paginate_by = 20
    model = Car
    template_name = 'cars/home.html'

    def get_queryset(self):
        # Only include auctions at least 5 minutes in the future
        now = timeZon.localtime()
        threshold = now + timedelta(minutes=5)
        return Car.objects.filter(Q(auction='Copart', ad__gte=threshold) | Q(auction='Iaai', AuctionDateTime__gte=threshold)).exclude(vin__isnull=True).exclude(vin='').exclude(mkn__isnull=True).exclude(mkn='')
        # return Car.objects.filter(ad__gte=datetime(2024, 11, 17, 0, 0, tzinfo=timezone.utc)).exclude(lotSold=True).order_by('-created_at')
        # return Car.objects.filter(auction="Copart").exclude(bnp=0.0).order_by('ad')
        # return Car.objects.filter().order_by('-ad')

def car_detail_json(request, vin, car_slug):
    matching_cars = Car.objects.filter(vin=vin, slug=car_slug)
    record_id = (request.GET.get('record_id') or '').strip()
    car = None

    if record_id.isdigit():
        car = matching_cars.filter(pk=int(record_id)).first()

    if not car:
        car = matching_cars.order_by('-created_at', '-id').first()
    if not car:
        from django.http import Http404
        raise Http404("Car not found")

    # Copart prices, images, and videos are maintained by update_copart in batches.
    # Avoid per-visitor Copart requests here.

    # Iaai location fallback: BranchName is sometimes a placeholder
    # ('Dream Rides' / 'Virtual Lane A' / 'Virtual Lane B') instead of the
    # real auction yard. Fall back to Name + (State) which matches the keys
    # in static/ship_fees.json (e.g. 'Chicago-South (IL)'). Mirrors the
    # same logic in carDetails().
    try:
        if (str(car.auction).lower() == 'iaai'
                and str(car.BranchName) in ('Dream Rides',
                                            'Virtual Lane A',
                                            'Virtual Lane B','Electric Vehicle Auctions', 'REC RIDES - Online-Exclusive', 'Specialty Division')):
            _branch_name_display = f"{car.Name} ({str(car.State).replace(' ', '')})"
        else:
            _branch_name_display = car.BranchName
    except Exception:
        _branch_name_display = car.BranchName










    _log_car_view(request, car)
    # Build image fields dynamically
    images = {}
    for i in range(1, 17):
        images[f'imageH{i}'] = getattr(car, f'imageH{i}', None)
        images[f'imageL{i}'] = getattr(car, f'imageL{i}', None)

    buyer_offers = BuyerInfo.objects.filter(car=car).values('buyerName', 'buyerAmount')

    # Whether to surface the public "Order Carfax report" banner on the page.
    # Defaults to True when no config row exists; False only if staff disabled it.
    try:
        from services.models import CarfaxConfig
        carfax_enabled = (
            CarfaxConfig.objects.filter(pk=1)
            .values_list("is_enabled", flat=True)
            .first()
        ) is not False
    except Exception:
        carfax_enabled = True

    car_data = {

# COPART

    "id": car.pk,
    "vin": car.vin,
    "lot_number": car.lot_number,
    "video_url": car.video_url,
    "lcy": car.lcy,
    "slug": car.slug,
    "yn": car.yn,
    "ld": car.ld,
    "mkn": car.mkn,
    "bstl": car.bstl,
    "slfg": car.slfg,
    "is_sub_lot": bool(car.is_sub_lot()),
    "model": car.modelGroup,
    "hb": car.hb,
    "last_sale_price": car.last_sale_price,
    "tgc": car.tgc,
    "tgd": car.tgd,
    "lmg": car.lmg,
    "drv": car.drv,
    "egn": car.egn,
    "clr": car.clr,
    "hk": car.hk,
    "orr": car.orr,
    "ord": car.ord,
    "dd": car.dd,
    "sdd": car.sdd,
    "ess": car.ess,
    "EngineStarts1": car.EngineStarts1,
    "EngineStarts2": car.EngineStarts2,
    "EngineRuns1": car.EngineRuns1,
    "EngineRuns2": car.EngineRuns2,
    "bnp": car.bnp,
    "currentBid": car.currentBid,
    "buyTodayBid": car.buyTodayBid,
    "sellerReserveMet": car.sellerReserveMet,
    "saleStatus": car.saleStatus,
    "lotSold": car.lotSold,
    "lcd": car.lcd,
    "auction": car.auction,
    "BranchName": _branch_name_display,
    "Transmission": car.Transmission,
    "EngineInformation": car.EngineInformation,
    "Segment": car.Segment,
    **images,

# IAAI

    "SalvageId": car.SalvageId,
    "StockNumber": car.StockNumber,
    "Year": car.Year,
    "Make": car.Make,
    "Model": car.Model,
    "Series": car.Series,
    "InventoryType": car.InventoryType,
    "InventorySubType": car.InventorySubType,
    "InventoryCategory": car.InventoryCategory,
    "InventoryStatus": car.InventoryStatus,
    "Title": car.Title,
    "TitleBrand": car.TitleBrand,
    "TitleCode": car.TitleCode,
    "WhoCanBuy": car.WhoCanBuy,
    "PrimaryDamageCode": car.PrimaryDamageCode,
    "PrimaryDamageDesc": car.PrimaryDamageDesc,
    "SecondaryDamageCode": car.SecondaryDamageCode,
    "SecondaryDamageDesc": car.SecondaryDamageDesc,
    "LossTypeCode": car.LossTypeCode,
    "LossTypeDesc": car.LossTypeDesc,
    "Keys": car.Keys,
    "KeyFOB": car.KeyFOB,
    "StartsCode": car.StartsCode,
    "StartsDesc": car.StartsDesc,
    "ODOValue": car.ODOValue,
    "ODOBrand": car.ODOBrand,
    "ODOUoM": car.ODOUoM,
    "AirbagState": car.AirbagState,
    "RestraintType": car.RestraintType,
    "VehicleCondition": car.VehicleCondition,
    "RunAndDrive": car.RunAndDrive,
    "Name": car.Name,
    "Address": car.Address,
    "City": car.City,
    "State": car.State,
    "Zip": car.Zip,
    "Link360": car.Link360,
    "ProviderName": car.ProviderName,
    "ProviderGroup": car.ProviderGroup,
    "ProviderType": car.ProviderType,
    "Origin": car.Origin,
    "bodyStyleName": car.bodyStyleName,
    "Cylinders": car.Cylinders, 
    "CylindersDesc": car.CylindersDesc,
    "DriveLineTypeDesc": car.DriveLineTypeDesc,
    "EngineSize": car.EngineSize,
    "Segment": car.Segment,
    "ExteriorColor": car.ExteriorColor,
    "FuelTypeCode": car.FuelTypeCode,
    "FuelTypeDesc": car.FuelTypeDesc,
    "FuelTypeOriginalDesc": car.FuelTypeOriginalDesc,
    "InteriorColor": car.InteriorColor,
    "VehicleClass": car.VehicleClass,
    "Transmission": car.Transmission,
    "CountryOfOrigin": car.CountryOfOrigin,
    "BranchName": _branch_name_display,
    "decimalHighBidAmount": car.decimalHighBidAmount,
    "startBid": car.startBid,
    "timedAuctionInd": car.timedAuctionInd,
    "timedAuctionCloseTime": car.timedAuctionCloseTime,
    "BranchState": car.BranchState,
    "Currency": car.Currency,
    "TitleState": car.TitleState,
    "TitleStateName": car.TitleStateName,
    "EngineInformation": car.EngineInformation,
    "CatalyticConverter": car.CatalyticConverter,
    "minimumBidAmount": car.minimumBidAmount,
    "td": car.td,
    "TitleSaleDoc": car.TitleSaleDoc,
    "startCode": car.startCode,
    "EstRepairCost": car.EstRepairCost,
    "TitleNotes": car.TitleNotes,
    "YearMakeModelSeries": car.YearMakeModelSeries,
    "DisplLiters": car.DisplLiters,
    "auctionStatusDescription": car.auctionStatusDescription,
    "createdDateTime": car.createdDateTime,
    "ModifiedDateTime": car.ModifiedDateTime,
    "auctionDateTimecropped": car.auctionDateTimecropped,
    "AuctionDateTime": car.AuctionDateTime,
    "LastUpdated": car.LastUpdated,
    "ActualCashValue": car.ActualCashValue,
    "buyNowAmount": car.buyNowAmount,
    "carfax_enabled": carfax_enabled,

    }

    # Include the known Copart/IAAI records for this VIN so the detail
    # page can navigate between relisted lots without guessing by slug.
    auction_records = list(
        Car.objects.filter(
            vin=car.vin,
            auction__in=("Copart", "Iaai"),
        )
        .order_by("-created_at", "-id")
        .values(
            "id", "vin", "auction", "lot_number", "StockNumber", "slug",
            "lotSold", "created_at", "lcy", "Year", "mkn", "Make",
            "modelGroup", "Model", "Series", "yn", "BranchName",
            "auctionDateTimecropped", "AuctionDateTime", "ad",
        )
    )

    response = JsonResponse({
        "car": car_data,
        "buyerOffers": list(buyer_offers),
        "priceHistory": price_history(car),
        "auctionRecords": auction_records,
    })
    response["Cache-Control"] = "private, no-store, no-cache, must-revalidate, max-age=0"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    return response

# @csrf_exempt
# def load_translation(request, lang):
#     path = os.path.join(settings.BASE_DIR, 'static', 'locales', lang, 'translation.json')
#     with open(path, 'r', encoding='utf-8') as f:
#         data = json.load(f)
#     return JsonResponse(data)

def carDetails(request, slug, vin, auction):
    output = _("Welcome to my site.")
    car = Car.objects.filter(slug=slug, vin=vin, auction=auction).order_by('-created_at').first()
    _log_car_view(request, car)
    buyerOffer = BuyerInfo.objects.filter(car=car)
    # if request.method == "POST":
    #     print("-------------------------------------")
    #     print("request ",request)
    #     print("request.method ",request.method)
    #     print(request.POST)
  
    #     try:
    #         car.save()
    #     except:
    #         print("ERROR --------------------------------------------------- 29")
    #     return redirect('home')
    # elif request.method == "GET":
    #     if car.auction == "Copart":
    #         pass
            # print("Copart 32 views")
            # try:
        #     updateCarInfo = updateAuctionInfo(car.lot_number, car.auction)
        #     copartLotSoldStatus = updateCarInfo["data"]["lotDetails"]["lotSold"]
        #     try:
        #         buyNowCopart = updateCarInfo["data"]["lotDetails"]["bnp"]
        #     except:
        #         buyNowCopart = 0.0
        #     copartCurrentBid = updateCarInfo["data"]["lotDetails"]["hb"]
        #     copartEpochTime = updateCarInfo["data"]["lotDetails"]["ad"]
        #     print(f"Views 34 {copartLotSoldStatus}")
        #     print(f"Views 35 {car.lotSold}")
        #     print(f"Views 44 {buyNowCopart}")
        #     car.lotSold = copartLotSoldStatus
        #     car.bnp = buyNowCopart
        #     car.hb = copartCurrentBid
        #     car.copartEpoch = copartEpochTime
        #     car.ad = copartEpochTime
        #     print(f"Views 37 {car.lotSold}")
            
        #     copartLotSoldStatus = updateCarInfo["data"]["lotDetails"]["lotSold"]
        #     print(f"copartLotSoldStatus {copartLotSoldStatus}")
        #     if car.lotSold and buyNowCopart != 0.0:
        #         print("Copart Lot is sold no need for updating")
        #         print(f"views 22 {car.lotSold}")
        #         if buyNowCopart != 0.0:
        #             print("ALERT ====================================")
        #             print("ALERT ====================================")
        #             print("ALERT ====================================")
        #             print("ALERT ====================================")
        #             print("ALERT ====================================")
        #         else:
        #             pass
        #     # elif not copartLotSoldStatus:
        #     print("Copart Lot not sold will update content now")
            
        #     try:
        #         copartLotSoldStatus = updateCarInfo["data"]["lotDetails"]["lotSold"]
        #     except:
        #         copartLotSoldStatus = False
        #     try:
        #         buyNowCopart = updateCarInfo["data"]["lotDetails"]["bnp"]
        #         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(bnp=buyNowCopart)
        #     except:
        #         pass
        #     try:
        #         copartEpochTime = updateCarInfo["data"]["lotDetails"]["ad"]
        #         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(ad=copartEpochTime)
        #     except:
        #         pass

        #     try:
        #         copartCurrentBid = updateCarInfo["data"]["lotDetails"]["hb"]
        #         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(hb=copartCurrentBid)
        #     except:
        #         pass



        #     if copartLotSoldStatus:
        #         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(lotSold=True)
        #     else:
        #         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(lotSold=False)
        #         # else:
        #         #     print("Error views 71")
        #     # except:
        #     #     print("Error views 73")
        #         pass
        # elif car.auction == "Iaai":
        #     print("If Iaai auction True")
        #     if car.vin.count(vin) != 1:
        #         # print(getIaaiInfo(car.lot_number))
        #         try:
        #             updateIaaiInfo = getIaaiInfo(car.lot_number)
        #             print("If Iaai auction True 88")
        #             if not updateIaaiInfo == "Sold":
        #                 print("Iaai not sold")
        #                 try:
        #                     iaaiInProgress = updateIaaiInfo['auctionInformation']['prebidInformation']['auctionStatusDescription']
        #                     print("views 61 " + str(iaaiInProgress))
        #                     if not iaaiInProgress is None or not iaaiInProgress == "null":
        #                         print("not iaaiInProgress is None or not iaaiInProgress == 'null'")
        #                         # Car.objects.filter(slug=slug, vin=vin, auction=auction).update()
        #                         iaaiHighBidAmount = updateIaaiInfo['auctionInformation']['prebidInformation']['decimalHighBidAmount']
        #                         iaaiMinimumBidAmount = updateIaaiInfo['inventoryView']['attributes']['MinimumBidAmount']
        #                         iaaiStatusDescription = updateIaaiInfo['auctionInformation']['prebidInformation']['auctionStatusDescription']
        #                         iaaiVin = updateIaaiInfo['inventoryView']['attributes']['VIN']                
        #                         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(lotSold=False, decimalHighBidAmount= iaaiHighBidAmount, minimumBidAmount = iaaiMinimumBidAmount, auctionStatusDescription = iaaiStatusDescription, iaaiVin=vin)
        #                         print(iaaiHighBidAmount)
        #                         print(iaaiMinimumBidAmount)
        #                         print(iaaiStatusDescription)
        #                         print(iaaiVin)
        #                     elif iaaiInProgress == "Auction Completed":
        #                         print(f"Views 74 {iaaiInProgress}")
        #                         iaaiHighBidAmount = updateIaaiInfo['auctionInformation']['prebidInformation']['decimalHighBidAmount']
        #                         iaaiMinimumBidAmount = updateIaaiInfo['inventoryView']['attributes']['MinimumBidAmount']
        #                         iaaiStatusDescription = updateIaaiInfo['auctionInformation']['prebidInformation']['auctionStatusDescription']                
        #                         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(lotSold=True, decimalHighBidAmount= iaaiHighBidAmount, minimumBidAmount = iaaiMinimumBidAmount, auctionStatusDescription = iaaiStatusDescription)
        #                         print(iaaiHighBidAmount)
        #                         print(iaaiMinimumBidAmount)
        #                         print(iaaiStatusDescription)
        #                     else:
        #                         print("81 views " + str(iaaiInProgress))
        #                         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(lotSold=True)
        #                 except:
        #                     pass
        #             else:
        #                 print("Iaai lot sold views 87")
        #                 Car.objects.filter(slug=slug, vin=vin, auction=auction).update(lotSold=True)
        #         except:
        #             print("Erro views 124")
        #             pass
        #     else:
        #         print("Lot already exists ...")
        #         pass
    try:
        carCurrentBidCopart = car.hb
    except:
        carCurrentBidCopart = 0
    try:
        lotLocationCopart =  car.yn
    except:
        lotLocationCopart = ''
    try:
        carZipCode = car.Zip[:5]
    except:
        carZipCode = 0

    try: 
        carBodyStyleCopart = car.bstl
    except:
        carBodyStyleCopart = ""
    try:
        try: 
            carTitleStateCopart = car.ts.upper()
        except:
            carTitleStateCopart = car.ts
    except:
        carTitleStateCopart = ''

    try:
        carBodyStyleIaai = car.Segment
    except:
        carBodyStyleIaai = ''

    try:
        carcurrentBidIaai = car.decimalHighBidAmount
    except:
        carcurrentBidIaai = 0

    try:
        try: 
            carTitleStateIaai = car.BranchState.upper()
        except:
            carTitleStateIaai = car.BranchState
    except:
        carTitleStateIaai = ''

    # Iaai location: prefer BranchName (it's often a real yard like 'Long Island (NY)')
    # but fall back to Name + (State) when BranchName is one of the placeholder
    # values ('Dream Rides', 'Virtual Lane A', 'Virtual Lane B') that don't map to
    # real auction yards. Matches ship_fees.json key format e.g. 'Chicago-South (IL)'.
    try:
        if str(car.BranchName) not in ('Dream Rides', 'Virtual Lane A', 'Virtual Lane B', 'Electric Vehicle Auctions', 'REC RIDES - Online-Exclusive', 'Specialty Division'):
            lotLocationIaai = car.BranchName
        else:
            lotLocationIaai = f"{car.Name} ({car.State.replace(' ','')})"
    except:
        lotLocationIaai = ''

    try:
        copartEpoch1 = car.copartEpoch
    except:
        copartEpoch1 = ''

    try:
        auctionDateTimeIaai = car.AuctionDateTime.timestamp()
    except:
        auctionDateTimeIaai = 0
    # shippingDestination = "Savannah"


    data = open('static/ship_fees.json').read()
    jsonData = json.loads(data)
    # time.sleep(30)
    # print(car.auction)
    # print('HERE I AM')
    # time.sleep(30)

    seaSVSEDAN = jsonData["port"]["Savannah"]["seaShipping"]["SEDAN"]
    seaSVSUV = jsonData["port"]["Savannah"]["seaShipping"]["SUV"]
    seaSVPICKUP = jsonData["port"]["Savannah"]["seaShipping"]["PICKUP"]



    seaTXSEDAN = jsonData["port"]["Texas"]["seaShipping"]["SEDAN"]
    seaTXSUV = jsonData["port"]["Texas"]["seaShipping"]["SUV"]
    seaTXPICKUP = jsonData["port"]["Texas"]["seaShipping"]["PICKUP"]



    seaCFSEDAN = jsonData["port"]["California"]["seaShipping"]["SEDAN"]
    seaCFSUV = jsonData["port"]["California"]["seaShipping"]["SUV"]
    seaCFPICKUP = jsonData["port"]["California"]["seaShipping"]["PICKUP"]



    seaSTSEDAN = jsonData["port"]["Seattle"]["seaShipping"]["SEDAN"]
    seaSTSUV = jsonData["port"]["Seattle"]["seaShipping"]["SUV"]
    seaSTPICKUP = jsonData["port"]["Seattle"]["seaShipping"]["PICKUP"]


    seaBMSEDAN = jsonData["port"]["Baltimore"]["seaShipping"]["SEDAN"]
    seaBMSUV = jsonData["port"]["Baltimore"]["seaShipping"]["SUV"]
    seaBMPICKUP = jsonData["port"]["Baltimore"]["seaShipping"]["PICKUP"]
    


    seaNYSEDAN = jsonData["port"]["New York"]["seaShipping"]["SEDAN"]
    seaNYSUV = jsonData["port"]["New York"]["seaShipping"]["SUV"]
    seaNYPICKUP = jsonData["port"]["New York"]["seaShipping"]["PICKUP"]

    if car.auction == "Copart":
        # print("Copart car 165 views")
        inlandShippingGA = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["GA"]
        inlandShippingCA = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["CA"]
        inlandShippingTX = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["TX"]
        inlandShippingNY = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["NY"]
        inlandShippingWA = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["WA"]
        inlandShippingMD = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["MD"]

        # totalCarwithShippingCopartGA = 0
        # totalCarwithShippingCopartCA = 0
        # totalCarwithShippingCopartTX = 0
        # totalCarwithShippingCopartNY = 0
        # totalCarwithShippingCopartWA = 0
        # totalCarwithShippingCopartMD = 0


        # # totalCarwithShippingIaai = 0
        # if carBodyStyleCopart == "SEDAN":
        seaShipping4GA = jsonData["port"]["Savannah"]["seaShipping"][carBodyStyleCopart]
        seaShipping4CA = jsonData["port"]["California"]["seaShipping"][carBodyStyleCopart]
        seaShipping4TX = jsonData["port"]["Texas"]["seaShipping"][carBodyStyleCopart]
        seaShipping4NY = jsonData["port"]["New York"]["seaShipping"][carBodyStyleCopart]
        seaShipping4WA = jsonData["port"]["Seattle"]["seaShipping"][carBodyStyleCopart]
        seaShipping4MD = jsonData["port"]["Baltimore"]["seaShipping"][carBodyStyleCopart]

        totalCarwithShippingCopartGA = float(carCurrentBidCopart) + float(inlandShippingGA) + float(seaShipping4GA)

        totalCarwithShippingCopartCA = float(carCurrentBidCopart) + float(inlandShippingCA) + float(seaShipping4CA)
        totalCarwithShippingCopartTX = float(carCurrentBidCopart) + float(inlandShippingTX) + float(seaShipping4TX)
        totalCarwithShippingCopartNY = float(carCurrentBidCopart) + float(inlandShippingNY) + float(seaShipping4NY)
        totalCarwithShippingCopartWA = float(carCurrentBidCopart) + float(inlandShippingWA) + float(seaShipping4WA)
        totalCarwithShippingCopartMD = float(carCurrentBidCopart) + float(inlandShippingMD) + float(seaShipping4MD)
        # else:
        # seaShipping4GA = 0
        # seaShipping4CA = 0
        # seaShipping4TX = 0
        # seaShipping4NY = 0
        # seaShipping4WA = 0
        # seaShipping4MD = 0
        seaShipping3GA = jsonData["port"]["Savannah"]["seaShipping"][carBodyStyleCopart]
        seaShipping3CA = jsonData["port"]["California"]["seaShipping"][carBodyStyleCopart]
        seaShipping3TX = jsonData["port"]["Texas"]["seaShipping"][carBodyStyleCopart]
        seaShipping3NY = jsonData["port"]["New York"]["seaShipping"][carBodyStyleCopart]
        seaShipping3WA = jsonData["port"]["Seattle"]["seaShipping"][carBodyStyleCopart]
        seaShipping3MD = jsonData["port"]["Baltimore"]["seaShipping"][carBodyStyleCopart]
        totalCarwithShippingCopartGA = float(carCurrentBidCopart) + float(inlandShippingGA) + float(seaShipping3GA)
        totalCarwithShippingIaaiGA = 0
        totalCarwithShippingIaaiCA = 0
        totalCarwithShippingIaaiTX = 0
        totalCarwithShippingIaaiNY = 0
        totalCarwithShippingIaaiWA = 0
        totalCarwithShippingIaaiMD = 0
        totalCarwithShippingCopartCA = float(carCurrentBidCopart) + float(inlandShippingCA) + float(seaShipping3CA)
        totalCarwithShippingCopartTX = float(carCurrentBidCopart) + float(inlandShippingTX) + float(seaShipping3TX)
        totalCarwithShippingCopartNY = float(carCurrentBidCopart) + float(inlandShippingNY) + float(seaShipping3NY)
        totalCarwithShippingCopartWA = float(carCurrentBidCopart) + float(inlandShippingWA) + float(seaShipping3WA)
        totalCarwithShippingCopartMD = float(carCurrentBidCopart) + float(inlandShippingMD) + float(seaShipping3MD)
        #     seaShipping4 = ""
        #     seaShipping3 = jsonData["port"][shippingDestination]["seaShipping"][carBodyStyleCopart]
        
        #     totalCarwithShippingCopartGA = float(carCurrentBidCopart) + float(inlandShippingGA) + float(seaShipping3)
        #     totalCarwithShippingCopartCA = float(carCurrentBidCopart) + float(inlandShippingCA) + float(seaShipping3)
        #     totalCarwithShippingCopartTX = float(carCurrentBidCopart) + float(inlandShippingTX) + float(seaShipping3)
        #     totalCarwithShippingCopartNY = float(carCurrentBidCopart) + float(inlandShippingNY) + float(seaShipping3)
        
    
    elif car.auction == "Iaai":

        # print("iaai car 219 views")
        inlandShippingGA = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["GA"]
        inlandShippingCA = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["CA"]
        inlandShippingTX = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["TX"]
        inlandShippingNY = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["NY"]
        inlandShippingWA = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["WA"]
        inlandShippingMD = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["MD"]

        # seaSVSEDAN = jsonData["port"]["Savannah"]["seaShipping"]["SEDAN"]
        # seaSVSUV = jsonData["port"]["Savannah"]["seaShipping"]["SUV"]
        # seaSVPICKUP = jsonData["port"]["Savannah"]["seaShipping"]["PICKUP"]



        # seaTXSEDAN = jsonData["port"]["Texas"]["seaShipping"]["SEDAN"]
        # seaTXSUV = jsonData["port"]["Texas"]["seaShipping"]["SUV"]
        # seaTXPICKUP = jsonData["port"]["Texas"]["seaShipping"]["PICKUP"]



        # seaCFSEDAN = jsonData["port"]["California"]["seaShipping"]["SEDAN"]
        # seaCFSUV = jsonData["port"]["California"]["seaShipping"]["SUV"]
        # seaCFPICKUP = jsonData["port"]["California"]["seaShipping"]["PICKUP"]



        # seaSTSEDAN = jsonData["port"]["Seattle"]["seaShipping"]["SEDAN"]
        # seaSTSUV = jsonData["port"]["Seattle"]["seaShipping"]["SUV"]
        # seaSTPICKUP = jsonData["port"]["Seattle"]["seaShipping"]["PICKUP"]


        # seaBMSEDAN = jsonData["port"]["Baltimore"]["seaShipping"]["SEDAN"]
        # seaBMSUV = jsonData["port"]["Baltimore"]["seaShipping"]["SUV"]
        # seaBMPICKUP = jsonData["port"]["Baltimore"]["seaShipping"]["PICKUP"]
        


        # seaNYSEDAN = jsonData["port"]["New York"]["seaShipping"]["SEDAN"]
        # seaNYSUV = jsonData["port"]["New York"]["seaShipping"]["SUV"]
        # seaNYPICKUP = jsonData["port"]["New York"]["seaShipping"]["PICKUP"]


        

        totalCarwithShippingCopartGA = 0
        totalCarwithShippingCopartCA = 0
        totalCarwithShippingCopartTX = 0
        totalCarwithShippingCopartNY = 0
        totalCarwithShippingCopartWA = 0
        totalCarwithShippingCopartMD = 0
        
        # totalCarwithShippingIaai = 0
        # if carBodyStyleIaai == "SEDAN":
        #     seaShipping4GA = jsonData["port"]["Savannah"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping4CA = jsonData["port"]["California"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping4TX = jsonData["port"]["Texas"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping4NY = jsonData["port"]["New York"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping4WA = jsonData["port"]["Seattle"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping4MD = jsonData["port"]["Baltimore"]["seaShipping"][carBodyStyleIaai]

        #     seaShipping3GA = 0
        #     seaShipping3CA = 0
        #     seaShipping3TX = 0
        #     seaShipping3NY = 0
        #     seaShipping3WA = 0
        #     seaShipping3MD = 0
        #     totalCarwithShippingIaaiGA = float(carcurrentBidIaai) + float(inlandShippingGA) + float(seaShipping4GA)
        #     totalCarwithShippingIaaiCA = float(carcurrentBidIaai) + float(inlandShippingCA) + float(seaShipping4CA)
        #     totalCarwithShippingIaaiTX = float(carcurrentBidIaai) + float(inlandShippingTX) + float(seaShipping4TX)
        #     totalCarwithShippingIaaiNY = float(carcurrentBidIaai) + float(inlandShippingNY) + float(seaShipping4NY)
        #     totalCarwithShippingIaaiWA = float(carcurrentBidIaai) + float(inlandShippingWA) + float(seaShipping4WA)
        #     totalCarwithShippingIaaiMD = float(carcurrentBidIaai) + float(inlandShippingMD) + float(seaShipping4MD)

        # else:
        #     seaShipping4GA = 0
        #     seaShipping4CA = 0
        #     seaShipping4TX = 0
        #     seaShipping4NY = 0
        #     seaShipping4WA = 0
        #     seaShipping4MD = 0
        #     seaShipping3GA = jsonData["port"]["Savannah"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping3CA = jsonData["port"]["California"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping3TX = jsonData["port"]["Texas"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping3NY = jsonData["port"]["New York"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping3WA = jsonData["port"]["Seattle"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping3MD = jsonData["port"]["Baltimore"]["seaShipping"][carBodyStyleIaai]
        #     totalCarwithShippingIaaiGA = float(carcurrentBidIaai) + float(inlandShippingGA) + float(seaShipping3GA)
        #     totalCarwithShippingIaaiCA = float(carcurrentBidIaai) + float(inlandShippingCA) + float(seaShipping3CA)
        #     totalCarwithShippingIaaiTX = float(carcurrentBidIaai) + float(inlandShippingTX) + float(seaShipping3TX)
        #     totalCarwithShippingIaaiNY = float(carcurrentBidIaai) + float(inlandShippingNY) + float(seaShipping3NY)
        #     totalCarwithShippingIaaiWA = float(carcurrentBidIaai) + float(inlandShippingWA) + float(seaShipping3WA)
        #     totalCarwithShippingIaaiMD = float(carcurrentBidIaai) + float(inlandShippingMD) + float(seaShipping3MD)


    # inlandShippingGA = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["GA"]
    # inlandShippingCA = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["CA"]
    # inlandShippingTX = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["TX"]
    # inlandShippingNY = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["NY"]

    # totalCarwithShippingCopartGA = 0
    # totalCarwithShippingCopartCA = 0
    # totalCarwithShippingCopartTX = 0
    # totalCarwithShippingCopartNY = 0

    # if carBodyStyleIaai == "SEDAN":
    #     seaShipping4 = jsonData["port"][shippingDestination]["seaShipping"][carBodyStyleIaai]
    #     seaShipping3 = ""

    #     totalCarwithShippingIaai = float(carcurrentBidIaai) + float(inlandShippingGA) + float(seaShipping4)
    # else:
    #     seaShipping4 = ""
    #     seaShipping3 = jsonData["port"][shippingDestination]["seaShipping"][carBodyStyleIaai]
    #     totalCarwithShippingIaai = float(carcurrentBidIaai) + float(inlandShippingGA) + float(seaShipping3)
        
    context = {
        'car': car,
        'carZipCode': carZipCode,
        'carTitleStateIaai': carTitleStateIaai,
        'carTitleStateCopart': carTitleStateCopart,
        'carBodyStyleIaai': carBodyStyleIaai,
        'inlandShippingGA': inlandShippingGA,
        'inlandShippingCA': inlandShippingCA,
        'inlandShippingTX': inlandShippingTX,
        'inlandShippingNY': inlandShippingNY,
        'inlandShippingWA': inlandShippingWA,
        'inlandShippingMD': inlandShippingMD,
        "seaSVSEDAN": seaSVSEDAN,
        "seaSVSUV": seaSVSUV,
        "seaSVPICKUP": seaSVPICKUP,
        "seaTXSEDAN": seaTXSEDAN,
        "seaTXSUV": seaTXSUV,
        "seaTXPICKUP": seaTXPICKUP,
        "seaCFSEDAN": seaCFSEDAN,
        "seaCFSUV": seaCFSUV,
        "seaCFPICKUP": seaCFPICKUP,
        "seaSTSEDAN": seaSTSEDAN,
        "seaSTSUV": seaSTSUV,
        "seaSTPICKUP": seaSTPICKUP,
        "seaBMSEDAN": seaBMSEDAN,
        "seaBMSUV": seaBMSUV,
        "seaBMPICKUP": seaBMPICKUP,
        "seaNYSEDAN": seaNYSEDAN,
        "seaNYSUV": seaNYSUV,
        "seaNYPICKUP": seaNYPICKUP,
        # 'seaShipping4GA': seaShipping4GA,
        # 'seaShipping3GA': seaShipping3GA,
        # 'seaShipping4CA': seaShipping4CA,
        # 'seaShipping3CA': seaShipping3CA,
        # 'seaShipping4TX': seaShipping4TX,
        # 'seaShipping3TX': seaShipping3TX,
        # 'seaShipping4NY': seaShipping4NY,
        # 'seaShipping3NY': seaShipping3NY,
        # 'seaShipping4WA': seaShipping4WA,
        # 'seaShipping4MD': seaShipping4MD,
        # 'seaShipping3WA': seaShipping3WA,
        # 'seaShipping3MD': seaShipping3MD,
        # "seaShipping4": seaShipping4,
        # "shippingDestination": shippingDestination,
        "totalCarwithShippingCopartGA": totalCarwithShippingCopartGA,
        "totalCarwithShippingCopartCA": totalCarwithShippingCopartCA,
        "totalCarwithShippingCopartTX": totalCarwithShippingCopartTX,
        "totalCarwithShippingCopartNY": totalCarwithShippingCopartNY,
        "totalCarwithShippingCopartWA": totalCarwithShippingCopartWA,
        "totalCarwithShippingCopartMD": totalCarwithShippingCopartMD,
        # 'totalCarwithShippingIaaiGA': totalCarwithShippingIaaiGA,
        # 'totalCarwithShippingIaaiCA': totalCarwithShippingIaaiCA,
        # 'totalCarwithShippingIaaiTX': totalCarwithShippingIaaiTX,
        # 'totalCarwithShippingIaaiNY': totalCarwithShippingIaaiNY,
        # 'totalCarwithShippingIaaiWA': totalCarwithShippingIaaiWA,
        # 'totalCarwithShippingIaaiMD': totalCarwithShippingIaaiMD,
        # "totalCarwithShippingIaai": totalCarwithShippingIaai,
        'copartEpoch1': copartEpoch1,
        'auctionDateTimeIaai': auctionDateTimeIaai,
        'buyerOffer': buyerOffer,
    }

    return render(request, 'cars/car.html', context)

def carApi(request, auction, vin, slug):
    try:
        car = Car.objects.get(auction=auction, vin=vin, slug=slug)
        data = {
            "vin": car.vin,
            "auction": car.auction,
            "slug": car.slug,
            "mkn": car.mkn,
            "modelGroup": car.modelGroup,
            "ld": car.ld,
            "bnp": car.bnp,
            "seller": car.seller,
            "imageL1": car.imageL1
        }
        return JsonResponse(data)
    except Car.DoesNotExist:
        return JsonResponse({"error": "Vehicle not found"}, status=404)

class CarsListView(ListView):
    model = Car
    paginate_by = 12
    template_name = 'search_results.html'
    
    def get_queryset(self):
        if 'q' in self.request.GET:
            # print("Views 507")
            now = datetime.today()
            q = self.request.GET['q'].replace(" ","")
            queryset = Car.objects.filter(Q(lot_number__icontains=q) | Q(mkn__icontains=q) | Q(Make__icontains=q) | Q(ld__icontains=q) | Q(Model__icontains=q) | Q(auction__icontains=q) | Q(yn__icontains=q) | Q(StockNumber__icontains=q)).order_by('created_at')
        else:
            # print("Views 507")
            if self.queryset is not None:
                queryset = self.queryset
                if hasattr(queryset, '_clone'):
                    queryset = queryset._clone()
            elif self.model is not None:
                queryset = self.model._default_manager.all()
            else:
                print("Error")
        return queryset
        
        
        # query = self.request.GET.get("q")
        # if query:
        #     q = (
        #         (Q(lot_number__icontains=query) | Q(mkn__icontains=query) | Q(Make__icontains=query) | Q(ld__icontains=query) | Q(Model__icontains=query) | Q(auction__icontains=query))
        #     )
        #     object_list = Car.objects.filter(q)
        #     return object_list


def index(request):
    return render(request, 'index.html')

def list_cars(request):
    # cars = list(Car.objects.filter(auction="Copart",lotSold=False,ad__gte=datetime(2024, 11, 18, 0, 0, tzinfo=timezone.utc),ad__lte=datetime(2024, 11, 18, 23, 0, tzinfo=timezone.utc)).values_list("vin", "lot_number").values())
    # cars = Car.objects.values_list('imageH1', 'vin', 'lot_number', 'mkn', 'slug', 'auction').filter(auction="Copart",lotSold=False)[50000:50010]
    cars = Car.objects.values_list('imageH1', 'vin', 'lot_number', 'mkn', 'slug', 'auction')
    
    # total = cars.count()
    # draw = request.GET.get('draw')
    # recordsTotal = request.GET.get('recordsTotal')
    # recordsFiltered = request.GET.get('recordsFiltered')
    # request_data = json.loads(request.body)

    # dt_draw = request.GET.get('draw')
    # dt_start = request.GET.get('start')
    # dt_length = request.GET.get('length')
    # orders = request.GET.get('order')
    draw = int(request.GET.get("draw", 0))
    start = int(request.GET.get("start", 0))
    length = int(request.GET.get("length", 0))
    data={"draw": draw,"start": start,"length": length,"cars":list(cars)}
    return JsonResponse(data, safe=False)

class ItemListView(ServerSideDatatableView):
    queryset = Car.objects.all()
    # columns = ['imageH1', 'vin', 'lot_number', 'mkn', 'slug', 'auction', 'created_at', 'egn', 'ad', 'hb']


class ItemListView(ListView):
    model = Car
    template_name = "item_datatable.html"
    # fields = ['imageH1', 'vin', 'lot_number', 'mkn', 'slug', 'auction', 'created_at', 'egn', 'ad', 'hb']
    def get_queryset(self):
        # queryset = Car.objects.filter(auction="Copart",lotSold=False,ad__gte=timeZon.localtime())      
        # queryset = Car.objects.filter(lotSold=False)      
        # Advanced search HERE #
        # <><> #
        
        # queryset = Car.objects.filter(Q(auction="Copart",lotSold=False,ad__gte=timeZon.localtime())|Q(auction="Iaai",lotSold=False,AuctionDateTime__gte=timeZon.localtime()))
        queryset = Car.objects.filter(auction__isnull=False).exclude(Q(mkn='INTE')|Q(mkn='INTERNATIONAL')|Q(mkn='COTTRELL')|Q(mkn='EAGLE')|Q(mkn='CARGO') | Q(mkn='INVADER')|Q(mkn='OTHER')|Q(mkn='HYSTER')|Q(mkn='CROWN')|
                                                                                                                    Q(mkn='WACKEEUSON')|Q(mkn='RAYMOND')|Q(ad__lte=timeZon.localtime())|Q(AuctionDateTime__lte=timeZon.localtime())).filter(Q(mkn="TOYOTA")|Q(mkn="KIA"))
        return queryset
    

    def render_to_response(self, context, **response_kwargs):
        draw = int(self.request.GET.get("draw", "1"))
        length = int(self.request.GET.get("length", "10"))
        start = int(self.request.GET.get("start", "0"))
        order_name = self.request.GET.get("order[0][name]", None)

        # Validate ordering
        allowed_fields = [f.name for f in Car._meta.fields]  # Replace with actual model
        if order_name in allowed_fields:
            qs = self.get_queryset().order_by(order_name)
        else:
            qs = self.get_queryset()

        # Apply filtering
        search_value = self.request.GET.get("search[value]", None)
        if search_value:
            filters = (
                Q(seller__icontains=search_value) |
                Q(lot_number__icontains=search_value) |
                Q(mkn__icontains=search_value) |
                Q(Make__icontains=search_value) |
                Q(ld__icontains=search_value) |
                Q(Model__icontains=search_value) |
                Q(auction__icontains=search_value) |
                Q(yn__icontains=search_value) |
                Q(StockNumber__icontains=search_value) |
                Q(vin__startswith=search_value)
            )
            qs = qs.filter(filters).order_by('-created_at')  # Apply default order when searching

        # Total after filtering
        filtered_count = qs.count()

        # Paginate
        qs = qs[start:start + length]
        # Return response
        return JsonResponse({
            "draw": draw,
            "recordsTotal": self.get_queryset().count(),
            "recordsFiltered": filtered_count,
            "data": list(qs.values()),  # Or use serializers if needed
        }, safe=False)

# def states(request):
#     return render(request, 'cars/states.html')

# def location(request, slug):
#     car = Car.objects.get(slug=slug)
#     buyerOffer = BuyerInfo.objects.filter(car=car)

#     try:
#         carCurrentBidCopart = car.hb
#     except:
#         carCurrentBidCopart = 0
#     try:
#         lotLocationCopart =  car.yn
#     except:
#         lotLocationCopart = ''
#     try:
#         carZipCode = car.Zip[:5]
#     except:
#         carZipCode = 0

#     try: 
#         carBodyStyleCopart = car.bstl
#     except:
#         carBodyStyleCopart = ""
#     try:
#         try: 
#             carTitleStateCopart = car.ts.upper()
#         except:
#             carTitleStateCopart = car.ts
#     except:
#         carTitleStateCopart = ''

#     try:
#         carBodyStyleIaai = car.Segment
#     except:
#         carBodyStyleIaai = ''

#     try:
#         carcurrentBidIaai = car.decimalHighBidAmount
#     except:
#         carcurrentBidIaai = 0

#     try:
#         try: 
#             carTitleStateIaai = car.BranchState.upper()
#         except:
#             carTitleStateIaai = car.BranchState
#     except:
#         carTitleStateIaai = ''

#     try:
#         if not str(car.BranchName) == 'Dream Rides' and not str(car.BranchName) == 'Virtual Lane A' and not str(car.BranchName) == 'Virtual Lane B':
#             lotLocationIaai = car.BranchName
#         else:
#             lotLocationIaai = f"{car.City} ({car.State.replace(' ','')})"
#     except:
#         lotLocationIaai = ''

#     try:
#         copartEpoch1 = car.copartEpoch
#     except:
#         copartEpoch1 = ''

#     try:
#         auctionDateTimeIaai = car.AuctionDateTime.timestamp()
#     except:
#         auctionDateTimeIaai = 0
#     # shippingDestination = "Savannah"

#     data = open('static/ship_fees.json').read()
#     jsonData = json.loads(data)
#     # time.sleep(30)
#     # print(car.auction)
#     # print('HERE I AM')
#     # time.sleep(30)

#     seaSVSEDAN = jsonData["port"]["Savannah"]["seaShipping"]["SEDAN"]
#     seaSVSUV = jsonData["port"]["Savannah"]["seaShipping"]["SUV"]
#     seaSVPICKUP = jsonData["port"]["Savannah"]["seaShipping"]["PICKUP"]



#     seaTXSEDAN = jsonData["port"]["Texas"]["seaShipping"]["SEDAN"]
#     seaTXSUV = jsonData["port"]["Texas"]["seaShipping"]["SUV"]
#     seaTXPICKUP = jsonData["port"]["Texas"]["seaShipping"]["PICKUP"]



#     seaCFSEDAN = jsonData["port"]["California"]["seaShipping"]["SEDAN"]
#     seaCFSUV = jsonData["port"]["California"]["seaShipping"]["SUV"]
#     seaCFPICKUP = jsonData["port"]["California"]["seaShipping"]["PICKUP"]



#     seaSTSEDAN = jsonData["port"]["Seattle"]["seaShipping"]["SEDAN"]
#     seaSTSUV = jsonData["port"]["Seattle"]["seaShipping"]["SUV"]
#     seaSTPICKUP = jsonData["port"]["Seattle"]["seaShipping"]["PICKUP"]


#     seaBMSEDAN = jsonData["port"]["Baltimore"]["seaShipping"]["SEDAN"]
#     seaBMSUV = jsonData["port"]["Baltimore"]["seaShipping"]["SUV"]
#     seaBMPICKUP = jsonData["port"]["Baltimore"]["seaShipping"]["PICKUP"]
    


#     seaNYSEDAN = jsonData["port"]["New York"]["seaShipping"]["SEDAN"]
#     seaNYSUV = jsonData["port"]["New York"]["seaShipping"]["SUV"]
#     seaNYPICKUP = jsonData["port"]["New York"]["seaShipping"]["PICKUP"]


#     # print("Copart car 165 views")
#     inlandShippingGA = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["GA"]
#     inlandShippingCA = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["CA"]
#     inlandShippingTX = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["TX"]
#     inlandShippingNY = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["NY"]
#     inlandShippingWA = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["WA"]
#     inlandShippingMD = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["MD"]

#     # totalCarwithShippingCopartGA = 0
#     # totalCarwithShippingCopartCA = 0
#     # totalCarwithShippingCopartTX = 0
#     # totalCarwithShippingCopartNY = 0
#     # totalCarwithShippingCopartWA = 0
#     # totalCarwithShippingCopartMD = 0


#     # # totalCarwithShippingIaai = 0
#     # if carBodyStyleCopart == "SEDAN":
#     seaShipping4GA = jsonData["port"]["Savannah"]["seaShipping"][carBodyStyleCopart]
#     seaShipping4CA = jsonData["port"]["California"]["seaShipping"][carBodyStyleCopart]
#     seaShipping4TX = jsonData["port"]["Texas"]["seaShipping"][carBodyStyleCopart]
#     seaShipping4NY = jsonData["port"]["New York"]["seaShipping"][carBodyStyleCopart]
#     seaShipping4WA = jsonData["port"]["Seattle"]["seaShipping"][carBodyStyleCopart]
#     seaShipping4MD = jsonData["port"]["Baltimore"]["seaShipping"][carBodyStyleCopart]

#     totalCarwithShippingCopartGA = float(carCurrentBidCopart) + float(inlandShippingGA) + float(seaShipping4GA)

#     totalCarwithShippingCopartCA = float(carCurrentBidCopart) + float(inlandShippingCA) + float(seaShipping4CA)
#     totalCarwithShippingCopartTX = float(carCurrentBidCopart) + float(inlandShippingTX) + float(seaShipping4TX)
#     totalCarwithShippingCopartNY = float(carCurrentBidCopart) + float(inlandShippingNY) + float(seaShipping4NY)
#     totalCarwithShippingCopartWA = float(carCurrentBidCopart) + float(inlandShippingWA) + float(seaShipping4WA)
#     totalCarwithShippingCopartMD = float(carCurrentBidCopart) + float(inlandShippingMD) + float(seaShipping4MD)
#     # else:
#     # seaShipping4GA = 0
#     # seaShipping4CA = 0
#     # seaShipping4TX = 0
#     # seaShipping4NY = 0
#     # seaShipping4WA = 0
#     # seaShipping4MD = 0
#     seaShipping3GA = jsonData["port"]["Savannah"]["seaShipping"][carBodyStyleCopart]
#     seaShipping3CA = jsonData["port"]["California"]["seaShipping"][carBodyStyleCopart]
#     seaShipping3TX = jsonData["port"]["Texas"]["seaShipping"][carBodyStyleCopart]
#     seaShipping3NY = jsonData["port"]["New York"]["seaShipping"][carBodyStyleCopart]
#     seaShipping3WA = jsonData["port"]["Seattle"]["seaShipping"][carBodyStyleCopart]
#     seaShipping3MD = jsonData["port"]["Baltimore"]["seaShipping"][carBodyStyleCopart]
#     totalCarwithShippingCopartGA = float(carCurrentBidCopart) + float(inlandShippingGA) + float(seaShipping3GA)
#     totalCarwithShippingIaaiGA = 0
#     totalCarwithShippingIaaiCA = 0
#     totalCarwithShippingIaaiTX = 0
#     totalCarwithShippingIaaiNY = 0
#     totalCarwithShippingIaaiWA = 0
#     totalCarwithShippingIaaiMD = 0
#     totalCarwithShippingCopartCA = float(carCurrentBidCopart) + float(inlandShippingCA) + float(seaShipping3CA)
#     totalCarwithShippingCopartTX = float(carCurrentBidCopart) + float(inlandShippingTX) + float(seaShipping3TX)
#     totalCarwithShippingCopartNY = float(carCurrentBidCopart) + float(inlandShippingNY) + float(seaShipping3NY)
#     totalCarwithShippingCopartWA = float(carCurrentBidCopart) + float(inlandShippingWA) + float(seaShipping3WA)
#     totalCarwithShippingCopartMD = float(carCurrentBidCopart) + float(inlandShippingMD) + float(seaShipping3MD)
#     #     seaShipping4 = ""
#     #     seaShipping3 = jsonData["port"][shippingDestination]["seaShipping"][carBodyStyleCopart]
    
#     #     totalCarwithShippingCopartGA = float(carCurrentBidCopart) + float(inlandShippingGA) + float(seaShipping3)
#     #     totalCarwithShippingCopartCA = float(carCurrentBidCopart) + float(inlandShippingCA) + float(seaShipping3)
#     #     totalCarwithShippingCopartTX = float(carCurrentBidCopart) + float(inlandShippingTX) + float(seaShipping3)
#     #     totalCarwithShippingCopartNY = float(carCurrentBidCopart) + float(inlandShippingNY) + float(seaShipping3)
    
    
#     context = {
#         'car': car,
#         'carZipCode': carZipCode,
#         'carTitleStateIaai': carTitleStateIaai,
#         'carTitleStateCopart': carTitleStateCopart,
#         'carBodyStyleIaai': carBodyStyleIaai,
#         'inlandShippingGA': inlandShippingGA,
#         'inlandShippingCA': inlandShippingCA,
#         'inlandShippingTX': inlandShippingTX,
#         'inlandShippingNY': inlandShippingNY,
#         'inlandShippingWA': inlandShippingWA,
#         'inlandShippingMD': inlandShippingMD,
#         "seaSVSEDAN": seaSVSEDAN,
#         "seaSVSUV": seaSVSUV,
#         "seaSVPICKUP": seaSVPICKUP,
#         "seaTXSEDAN": seaTXSEDAN,
#         "seaTXSUV": seaTXSUV,
#         "seaTXPICKUP": seaTXPICKUP,
#         "seaCFSEDAN": seaCFSEDAN,
#         "seaCFSUV": seaCFSUV,
#         "seaCFPICKUP": seaCFPICKUP,
#         "seaSTSEDAN": seaSTSEDAN,
#         "seaSTSUV": seaSTSUV,
#         "seaSTPICKUP": seaSTPICKUP,
#         "seaBMSEDAN": seaBMSEDAN,
#         "seaBMSUV": seaBMSUV,
#         "seaBMPICKUP": seaBMPICKUP,
#         "seaNYSEDAN": seaNYSEDAN,
#         "seaNYSUV": seaNYSUV,
#         "seaNYPICKUP": seaNYPICKUP,
#         # 'seaShipping4GA': seaShipping4GA,
#         # 'seaShipping3GA': seaShipping3GA,
#         # 'seaShipping4CA': seaShipping4CA,
#         # 'seaShipping3CA': seaShipping3CA,
#         # 'seaShipping4TX': seaShipping4TX,
#         # 'seaShipping3TX': seaShipping3TX,
#         # 'seaShipping4NY': seaShipping4NY,
#         # 'seaShipping3NY': seaShipping3NY,
#         # 'seaShipping4WA': seaShipping4WA,
#         # 'seaShipping4MD': seaShipping4MD,
#         # 'seaShipping3WA': seaShipping3WA,
#         # 'seaShipping3MD': seaShipping3MD,
#         # "seaShipping4": seaShipping4,
#         # "shippingDestination": shippingDestination,
#         "totalCarwithShippingCopartGA": totalCarwithShippingCopartGA,
#         "totalCarwithShippingCopartCA": totalCarwithShippingCopartCA,
#         "totalCarwithShippingCopartTX": totalCarwithShippingCopartTX,
#         "totalCarwithShippingCopartNY": totalCarwithShippingCopartNY,
#         "totalCarwithShippingCopartWA": totalCarwithShippingCopartWA,
#         "totalCarwithShippingCopartMD": totalCarwithShippingCopartMD,
#         # 'totalCarwithShippingIaaiGA': totalCarwithShippingIaaiGA,
#         # 'totalCarwithShippingIaaiCA': totalCarwithShippingIaaiCA,
#         # 'totalCarwithShippingIaaiTX': totalCarwithShippingIaaiTX,
#         # 'totalCarwithShippingIaaiNY': totalCarwithShippingIaaiNY,
#         # 'totalCarwithShippingIaaiWA': totalCarwithShippingIaaiWA,
#         # 'totalCarwithShippingIaaiMD': totalCarwithShippingIaaiMD,
#         # "totalCarwithShippingIaai": totalCarwithShippingIaai,
#         'copartEpoch1': copartEpoch1,
#         'auctionDateTimeIaai': auctionDateTimeIaai,
#         'buyerOffer': buyerOffer,
#     }

#     return render(request, 'cars/location.html', context)


# ---------------------------------------------------------------
# Phase 9A3+A4: fast landing endpoint
# - simple queryset: Car.objects.order_by('-created_at')[:N]
#   (uses cars_car_created_at_desc_idx -> <1ms)
# - slim serializer: CarCardSerializer (~3x smaller JSON)
# - 5-min Django cache: first user pays ~50ms, rest get ~2ms
# ---------------------------------------------------------------
from cars.serializers import CarCardSerializer as _CarCardSerializer

@method_decorator(cache_page(300), name='dispatch')
class LatestCarsAPIView(generics.ListAPIView):
    serializer_class = _CarCardSerializer
    pagination_class = None  # flat array, no pagination metadata

    def get_queryset(self):
        try:
            n = int(self.request.query_params.get('limit', 12))
        except (TypeError, ValueError):
            n = 12
        n = max(1, min(n, 24))
        return (
            Car.objects
            .filter(auction__isnull=False)
            .order_by('-created_at')[:n]
        )
