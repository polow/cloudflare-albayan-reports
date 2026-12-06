import logging
import re
from datetime import timedelta
from urllib.parse import urlparse, parse_qs

import requests
from django.db.models import Q
from django.utils import timezone

logger = logging.getLogger(__name__)

VIDEO_RECHECK_INTERVAL = timedelta(hours=24)
REQUEST_TIMEOUT = (5, 12)


def extract_iaai_lot_id(value):
    value = str(value or "").strip().rstrip("/")
    path = urlparse(value).path if "://" in value else value
    tail = path.rstrip("/").split("/")[-1]

    match = re.fullmatch(r"(\d+)(?:~US)?", tail, re.I)
    return match.group(1) if match else None


def extract_copart_lot_id(value):
    match = re.search(r"/lot/(\d+)(?:/|$)", str(value or ""))
    return match.group(1) if match else None


def build_iaai_video_url(lot_number):
    lot_id = extract_iaai_lot_id(lot_number)

    if not lot_id:
        return None

    return (
        "https://mediaretriever.iaai.com/api/EngineVideoRetriever"
        f"?partitionKey={lot_id}&Tenant=iaai"
    )


def extract_copart_video_url(images, expected_lot_number):
    """Extract only approved engine-video MP4 URLs from actual Copart data."""

    if not isinstance(images, dict):
        return None

    image_lists = (
        (images.get("data") or {}).get("imagesList") or {}
    )

    entries = image_lists.get("ENGINE_VIDEO_SOUND") or []

    if isinstance(entries, dict):
        entries = [entries]

    if not isinstance(entries, list):
        return None

    expected = str(expected_lot_number or "").strip()

    if not expected:
        return None

    for entry in entries:
        if not isinstance(entry, dict):
            continue

        if str(entry.get("imageWorkflowStatus", "")).upper() != "APRVD":
            continue

        response_lot = str(
            entry.get("lotNumberStr") or entry.get("ln") or ""
        ).strip()

        if response_lot != expected:
            continue

        url = str(entry.get("highResUrl") or "").strip()
        parsed = urlparse(url)

        if (
            parsed.scheme == "https"
            and parsed.hostname == "cs.copart.com"
            and parsed.path.lower().endswith(".mp4")
        ):
            return url

    return None


def _is_future(value, now=None):
    """Compare auction dates safely, including naive datetimes."""
    if not value:
        return False

    now = now or timezone.now()

    if timezone.is_naive(value):
        value = timezone.make_aware(
            value, timezone.get_current_timezone()
        )

    return value > now


def is_upcoming_unsold_car(car, now=None):
    """Require an explicitly unsold record with a future auction deadline."""
    now = now or timezone.now()

    if car.lotSold is not False:
        return False

    auction = str(car.auction or "").strip().lower()

    if auction == "copart":
        return _is_future(
            car.ad or getattr(car, "unified_auction_date", None),
            now,
        )

    if auction == "iaai":
        return (
            _is_future(car.AuctionDateTime, now)
            or (
                bool(car.timedAuctionInd)
                and _is_future(car.timedAuctionCloseTime, now)
            )
        )

    return False


def _trusted_url(url, auction, lot_number):
    parsed = urlparse(str(url or ""))

    if parsed.scheme != "https":
        return False

    if auction == "copart":
        return (
            parsed.hostname == "cs.copart.com"
            and parsed.path.lower().endswith(".mp4")
            and bool(extract_copart_lot_id(lot_number))
        )

    if auction == "iaai":
        lot_id = extract_iaai_lot_id(lot_number)
        query = parse_qs(parsed.query)

        return (
            parsed.hostname == "mediaretriever.iaai.com"
            and parsed.path == "/api/EngineVideoRetriever"
            and query.get("partitionKey") == [lot_id]
            and query.get("Tenant") == ["iaai"]
            and bool(lot_id)
        )

    return False


def verify_mp4_url(url, auction, lot_number):
    """Check video content using a one-byte Range request."""

    if not _trusted_url(url, auction, lot_number):
        return False

    response = None

    try:
        response = requests.get(
            url,
            headers={
                "Range": "bytes=0-0",
                "User-Agent": "Mozilla/5.0 AlbayanVideoCheck/1.0",
            },
            stream=True,
            allow_redirects=True,
            timeout=REQUEST_TIMEOUT,
        )

        final_host = urlparse(response.url).hostname

        allowed_hosts = {
            "copart": "cs.copart.com",
            "iaai": "mediaretriever.iaai.com",
        }

        if final_host != allowed_hosts[auction]:
            return False

        if response.status_code not in (200, 206):
            return False

        content_type = (
            response.headers.get("Content-Type", "")
            .split(";", 1)[0].strip().lower()
        )

        if auction == "iaai":
            return content_type == "video/mp4"

        return content_type in (
            "video/mp4",
            "application/octet-stream",
        )

    except requests.RequestException as exc:
        logger.warning("Video verification failed: %s", exc)
        return False

    finally:
        if response is not None:
            response.close()


def discover_video_for_car(
    car,
    *,
    copart_candidate=None,
    copart_media_checked=False,
):
    """
    Discover a video for an eligible car.

    Must be called AFTER the normal car.save() has completed.
    Uses QuerySet.update() so auction scraping is never triggered again.
    """

    now = timezone.now()

    if not is_upcoming_unsold_car(car, now):
        return "ineligible"

    if car.video_url:
        return "already_has_video"

    if (
        car.video_checked_at
        and car.video_checked_at >= now - VIDEO_RECHECK_INTERVAL
    ):
        return "retry_not_due"

    auction = str(car.auction or "").strip().lower()

    if auction == "copart":
        if not copart_media_checked:
            return "media_not_checked"

        candidate = copart_candidate

    elif auction == "iaai":
        candidate = build_iaai_video_url(car.lot_number)

        if not candidate:
            return "missing_lot_identifier"

    else:
        return "unsupported_auction"

    verified_url = None

    if candidate and verify_mp4_url(candidate, auction, car.lot_number):
        verified_url = candidate

    from cars.models import Car

    values = {"video_checked_at": now}

    if verified_url:
        values["video_url"] = verified_url

    queryset = (
        Car.objects.filter(
            pk=car.pk,
            auction=car.auction,
            lotSold=False,
        )
        .filter(Q(video_url__isnull=True) | Q(video_url=""))
    )

    # Recheck eligibility in PostgreSQL, not just against the worker's
    # possibly stale in-memory copy.
    if auction == "copart":
        queryset = queryset.filter(unified_auction_date__gt=now)
    elif auction == "iaai":
        queryset = queryset.filter(
            Q(AuctionDateTime__gt=now)
            | Q(
                timedAuctionInd=True,
                timedAuctionCloseTime__gt=now,
            )
        )
    else:
        return "unsupported_auction"

    updated = queryset.update(**values)

    if not updated:
        return "concurrent_update"

    car.video_checked_at = now

    if verified_url:
        car.video_url = verified_url
        return "video_saved"

    return "not_found"


