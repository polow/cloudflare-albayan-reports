#!/usr/bin/env python3
"""Low-frequency IAAI REST reconciliation for auctions/items missed by live sockets.

This is intentionally a fallback, not the primary live source. It uses the
already-observed /api/autoBid endpoint. Because that endpoint is role-scoped,
pass the same selected role(s) visible to the authenticated account.

It never bids and never mutates IAAI.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from iaai_auth import mint_or_env_token

LOG = logging.getLogger("iaai_reconcile")
API_BASE = "https://apiportal.auctionnow.iaai.com"
ORIGIN = "https://portal.auctionnow.iaai.com"
UA = os.getenv(
    "IAAI_USER_AGENT",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "Chrome/154.0.0.0 Safari/537.36",
)


def headers(token: str) -> dict[str, str]:
    return {
        "Accept": "application/json, text/plain, */*",
        "Authorization": f"Bearer {token}",
        "Origin": ORIGIN,
        "Referer": ORIGIN + "/",
        "User-Agent": UA,
        "X-Requested-With": "XMLHttpRequest",
        "Cache-Control": "no-cache",
    }


def fetch_auto_bid(session: requests.Session, token: str, auction_id: str, roles: list[str], timeout: float) -> list[dict[str, Any]]:
    roles_json = json.dumps(roles, separators=(",", ":"))
    url = (
        f"{API_BASE}/api/autoBid/?internalAuctionId={quote(auction_id)}"
        f"&selectedRoles={quote(roles_json, safe='[],') }"
    )
    response = session.get(url, headers=headers(token), timeout=timeout)
    if response.status_code != 200:
        raise RuntimeError(f"autoBid HTTP {response.status_code}")
    data = response.json()
    if not isinstance(data, list):
        raise RuntimeError(f"autoBid returned {type(data).__name__}, expected list")
    return [x for x in data if isinstance(x, dict)]


def main() -> None:
    parser = argparse.ArgumentParser(description="Read-only IAAI autoBid reconciliation")
    parser.add_argument("--auction-file", required=True)
    parser.add_argument("--role", action="append", required=True, help="selectedRoles value; repeat for multiple roles")
    parser.add_argument("--interval", type=float, default=60.0)
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--output", default="/var/log/carshisto/iaai-live/reconcile.jsonl")
    args = parser.parse_args()

    auctions = [
        line.strip() for line in Path(args.auction_file).read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)

    while True:
        portal = mint_or_env_token(timeout=args.timeout)
        session = requests.Session()
        for auction_id in auctions:
            try:
                rows = fetch_auto_bid(session, portal.token, auction_id, args.role, args.timeout)
                for row in rows:
                    out = {"received_at": time.time(), "auction_id": auction_id, **row}
                    with open(args.output, "a", encoding="utf-8") as fh:
                        fh.write(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n")
                LOG.info("auction=%s items=%d", auction_id, len(rows))
            except Exception as exc:
                LOG.warning("auction=%s reconcile failed: %s", auction_id, exc)
        if args.once:
            return
        time.sleep(args.interval)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    main()
