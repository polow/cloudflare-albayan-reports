"""Discover publicly accessible Copart original-quality image URLs.

Copart normally supplies optimized image URLs ending in _hrs.jpg.
The _O.jpg variant is not guaranteed to exist, so each candidate is
probed with a three-byte HTTP Range request. A candidate is considered
available only when the response is a JPEG (FFD8FF). 404/410 are definitive
missing results; all other failures remain retryable.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from urllib.parse import urlsplit, urlunsplit

import requests
from django.utils import timezone


MAX_IMAGES = 16
MAX_PROBE_WORKERS = 4
PROBE_RETRY_INTERVAL = timedelta(days=7)
PROBE_TIMEOUT = (5, 12)

_REQUEST_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "image/jpeg,image/*,*/*;q=0.8",
    "Accept-Encoding": "identity",
    "Range": "bytes=0-2",
}


def original_candidate_url(high_res_url):
    """Return the exact _O.jpg candidate for a trusted Copart _hrs.jpg URL."""
    if not isinstance(high_res_url, str):
        return None

    value = high_res_url.strip()
    if not value:
        return None

    try:
        parts = urlsplit(value)
    except ValueError:
        return None

    # Do not turn this into an arbitrary-URL fetcher. Image URLs must come
    # directly from Copart metadata and use its known image CDN host.
    if parts.scheme != "https" or (parts.hostname or "").lower() != "cs.copart.com":
        return None

    if not parts.path.endswith("_hrs.jpg"):
        return None

    candidate_path = parts.path[:-len("_hrs.jpg")] + "_O.jpg"
    return urlunsplit((
        parts.scheme,
        parts.netloc,
        candidate_path,
        parts.query,
        parts.fragment,
    ))


def probe_original_image(url):
    """Return 'available', 'missing', or 'unknown' without downloading the image."""
    try:
        with requests.get(
            url,
            headers=_REQUEST_HEADERS,
            stream=True,
            timeout=PROBE_TIMEOUT,
            allow_redirects=True,
        ) as response:
            if response.status_code in (404, 410):
                return "missing"

            if response.status_code not in (200, 206):
                return "unknown"

            content_type = str(
                response.headers.get("Content-Type") or ""
            ).lower()
            first_bytes = next(
                response.iter_content(chunk_size=3),
                b"",
            )

            if (
                content_type.startswith("image/")
                and first_bytes.startswith(b"\\xff\\xd8\\xff")
            ):
                return "available"

            # A 200/206 HTML challenge or non-JPEG response is not proof
            # that the original image is absent.
            return "unknown"

    except requests.RequestException:
        return "unknown"


def discover_original_images(car, images, force=False):
    """Populate imageO1..imageO16 and per-slot probe state on a Car instance.

    A slot is marked checked only after a valid JPEG or definitive 404/410.
    Temporary failures are retried after PROBE_RETRY_INTERVAL. The caller is
    responsible for saving the modified Car fields.
    """
    if not isinstance(images, dict):
        return {
            "available": 0,
            "missing": 0,
            "unknown": 0,
            "checked": 0,
        }

    image_list = (
        (images.get("data") or {})
        .get("imagesList", {})
        .get("IMAGE", [])
    )
    if isinstance(image_list, dict):
        image_list = [image_list]
    if not isinstance(image_list, list) or not image_list:
        return {
            "available": 0,
            "missing": 0,
            "unknown": 0,
            "checked": 0,
        }

    now = timezone.now()
    raw_checked = getattr(car, "imageOriginalsChecked", None) or []
    try:
        checked_slots = {
            int(slot) for slot in raw_checked
            if 1 <= int(slot) <= MAX_IMAGES
        }
    except (TypeError, ValueError):
        checked_slots = set()

    candidates = {}

    for image in image_list:
        if not isinstance(image, dict):
            continue

        try:
            seq = int(image.get("imageSeqNumber") or 0)
        except (TypeError, ValueError):
            continue

        if not 1 <= seq <= MAX_IMAGES:
            continue

        field = f"imageO{seq}"

        if getattr(car, field, None):
            checked_slots.add(seq)
            continue

        if seq in checked_slots:
            continue

        candidate = original_candidate_url(image.get("highResUrl"))
        if candidate:
            candidates[seq] = candidate

    # Do not hammer the CDN if previous candidates were temporarily blocked.
    last_attempt = getattr(car, "imageOriginalsLastAttemptAt", None)
    if (
        not force
        and last_attempt
        and now - last_attempt < PROBE_RETRY_INTERVAL
    ):
        car.imageOriginalsChecked = sorted(checked_slots)
        return {
            "available": 0,
            "missing": 0,
            "unknown": len(candidates),
            "checked": 0,
        }

    if not candidates:
        car.imageOriginalsChecked = sorted(checked_slots)
        return {
            "available": 0,
            "missing": 0,
            "unknown": 0,
            "checked": 0,
        }

    results = {}
    with ThreadPoolExecutor(
        max_workers=min(MAX_PROBE_WORKERS, len(candidates))
    ) as executor:
        futures = {
            executor.submit(probe_original_image, url): (seq, url)
            for seq, url in candidates.items()
        }
        for future in as_completed(futures):
            seq, url = futures[future]
            try:
                results[seq] = future.result()
            except Exception:
                results[seq] = "unknown"

    available = missing = unknown = 0

    for seq, status in results.items():
        if status == "available":
            field = f"imageO{seq}"
            if not getattr(car, field, None):
                setattr(car, field, candidates[seq])
            checked_slots.add(seq)
            available += 1
        elif status == "missing":
            checked_slots.add(seq)
            missing += 1
        else:
            # Leave this slot unchecked; it can retry after the cooldown.
            unknown += 1

    car.imageOriginalsChecked = sorted(checked_slots)
    car.imageOriginalsLastAttemptAt = now

    return {
        "available": available,
        "missing": missing,
        "unknown": unknown,
        "checked": len(results) - unknown,
    }
