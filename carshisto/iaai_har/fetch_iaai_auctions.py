#!/usr/bin/env python3
"""Fetch authenticated IAAI AuctionNow auction IDs and update auctions.txt.

Supports cookie.txt as a Netscape cookies.txt export or a raw Cookie header
(e.g. `Cookie: name=value; name2=value2`). Never prints cookie values.
"""
from __future__ import annotations
import argparse
import http.cookiejar
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from iaai_auth import mint_or_env_token

API_URL = "https://apiportal.auctionnow.iaai.com/api/auction/Auctions/?searchString=&includeTestAuctions=false"
DEFAULT_COOKIE = "/var/www/carshisto/iaai_har/cookie.txt"
DEFAULT_OUTPUT = "/var/www/carshisto/iaai_har/auctions.txt"

ID_KEYS = {
    "internalauctionid", "internal_auction_id", "auctionid", "auction_id",
    "auctionguid", "auction_guid", "id"
}


def load_cookies(session: requests.Session, cookie_path: Path) -> None:
    if not cookie_path.is_file():
        raise RuntimeError(f"Cookie file not found: {cookie_path}")
    raw = cookie_path.read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        raise RuntimeError("Cookie file is empty; export a fresh authenticated portal cookie first.")

    # Standard Netscape cookies.txt format.
    lines = [line for line in raw.splitlines() if line.strip()]
    netscape_lines = [line for line in lines if not line.lstrip().startswith("#") and len(line.split("\t")) >= 7]
    if netscape_lines:
        jar = http.cookiejar.MozillaCookieJar(str(cookie_path))
        try:
            jar.load(ignore_discard=True, ignore_expires=True)
            session.cookies.update(jar)
            if len(session.cookies):
                return
        except Exception:
            # Fall through to parsing a raw Cookie header.
            pass
        for line in netscape_lines:
            fields = line.split("\t")
            if len(fields) >= 7:
                domain, _, path, secure, expires, name, value = fields[:7]
                session.cookies.set(name, value, domain=domain, path=path or "/", secure=(secure.upper() == "TRUE"))
        if len(session.cookies):
            return

    # Raw browser Cookie header or a single name=value; name2=value2 line.
    raw = re.sub(r"^Cookie:\s*", "", raw, flags=re.I)
    raw = raw.replace("\r", "").replace("\n", ";")
    count = 0
    for part in raw.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, value = part.split("=", 1)
        name, value = name.strip(), value.strip()
        if name and value:
            session.cookies.set(name, value, domain=".auctionnow.iaai.com", path="/")
            count += 1
    if count == 0:
        raise RuntimeError("Unrecognized cookie.txt format. Use Netscape cookies.txt or a raw Cookie header.")


def normalize_key(value: str) -> str:
    return re.sub(r"[^a-z0-9_]", "", value.lower())


def is_id(value: Any) -> bool:
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return False
    s = str(value).strip()
    # Internal auction IDs are commonly UUIDs, but some deployments use numeric IDs.
    return bool(s) and len(s) <= 100 and not any(ch.isspace() for ch in s)


def extract_ids(payload: Any) -> list[str]:
    found: set[str] = set()
    def walk(obj: Any, parent_key: str = "") -> None:
        if isinstance(obj, dict):
            for key, value in obj.items():
                nk = normalize_key(str(key))
                # Prefer explicit auction ID keys. Generic `id` is accepted only
                # when the containing object looks like an auction record.
                if nk in ID_KEYS and is_id(value):
                    if nk != "id" or any("auction" in normalize_key(str(k)) for k in obj.keys()):
                        found.add(str(value).strip())
                walk(value, str(key))
        elif isinstance(obj, list):
            for value in obj:
                walk(value, parent_key)
    walk(payload)
    return sorted(found)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cookie-file", default=DEFAULT_COOKIE)
    parser.add_argument("--output", default=DEFAULT_OUTPUT)
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--append", action="store_true", help="merge fresh IDs with existing auctions.txt; default replaces it")
    args = parser.parse_args()

    session = requests.Session()
    session.headers.update({
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://portal.auctionnow.iaai.com/",
        "Origin": "https://portal.auctionnow.iaai.com",
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36",
    })
    try:
        os.environ["IAAI_COOKIE_FILE"] = str(Path(args.cookie_file).resolve())
        load_cookies(session, Path(args.cookie_file))

        portal_token = mint_or_env_token(timeout=args.timeout)
        session.headers["Authorization"] = f"Bearer {portal_token.token}"

        response = session.get(API_URL, timeout=args.timeout, allow_redirects=True)
        if response.status_code in (401, 403) or "login" in response.url.lower():
            raise RuntimeError(f"Authentication rejected (HTTP {response.status_code}); refresh cookie.txt from the authenticated portal.")
        response.raise_for_status()
        try:
            payload = response.json()
        except ValueError:
            raise RuntimeError(f"API did not return JSON (HTTP {response.status_code}); cookie may be expired or response may be an HTML login page.")
        ids = extract_ids(payload)
        if not ids:
            keys = list(payload.keys())[:20] if isinstance(payload, dict) else [type(payload).__name__]
            raise RuntimeError(f"No auction IDs recognized in API response. Top-level keys/type: {keys}. Inspect response structure before writing output.")

        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        if args.append and output.exists():
            existing = {line.strip() for line in output.read_text(encoding="utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")}
            ids = sorted(existing | set(ids))
        temp = output.with_suffix(output.suffix + ".tmp")
        temp.write_text("\n".join(ids) + "\n", encoding="utf-8")
        os.replace(temp, output)
        print(f"Fetched {len(ids)} unique auction IDs; saved to {output}")
        print(f"HTTP {response.status_code}; response type: {type(payload).__name__}")
        return 0
    except (requests.RequestException, RuntimeError, OSError) as exc:
        # Keep output limited to safe diagnostics; never print headers or cookies.
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        session.close()

if __name__ == "__main__":
    raise SystemExit(main())
