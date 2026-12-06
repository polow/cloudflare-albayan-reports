#!/usr/bin/env python3
"""
IAAI AuctionNow multi-auction SignalR join-limit test.

Purpose:
  Test how many simultaneous BidderManagementHub JoinAuction connections
  one authenticated account can maintain.

This intentionally does NOT place bids or call any bidding RPC.

It reuses the existing read-only SignalR client from iaai_bidder.py and
creates one independent WebSocket connection per auction.

Credentials are never printed. Auction URLs are redacted by iaai_bidder.py.

Examples:
  python3 iaai_multi_bidder.py \
      --auction-ids aaaa...,bbbb...,cccc...

  python3 iaai_multi_bidder.py --auction-file auctions.txt --all-events

The auction file contains one InternalAuctionId UUID per line. Blank lines
and lines beginning with # are ignored.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from iaai_auth import AuthError, mint_or_env_token
from iaai_bidder import BidderError, SignalRAuctionClient

LOG = logging.getLogger("iaai_multi_bidder")


@dataclass
class Result:
    auction_id: str
    status: str
    error: str | None = None


async def run_one(
    auction_id: str,
    portal_token: Any,
    *,
    timeout: float,
    all_events: bool,
    listen_seconds: float,
    index: int,
) -> Result:
    client = SignalRAuctionClient(
        auction_id,
        portal_token,
        timeout=timeout,
        all_events=all_events,
    )

    try:
        LOG.info("[%02d] connecting auction=%s", index, auction_id)
        await client.connect()
        LOG.info("[%02d] WebSocket connected auction=%s", index, auction_id)

        # join_and_run() normally blocks forever. For this test we reproduce
        # the same join phase and then keep the socket alive for a fixed time.
        if client.ws is None or client.context is None:
            raise BidderError("not connected after connect()")

        invocation_id = str(client._invocation_id)
        client._invocation_id += 1
        args = [
            {
                "CorrelationId": client._correlation_id(),
                "AuctionId": auction_id,
            },
            False,
            False,
            None,
        ]

        await client._send_json(
            {
                "arguments": args,
                "invocationId": invocation_id,
                "target": "JoinAuction",
                "type": 1,
            }
        )
        LOG.info("[%02d] JoinAuction sent auction=%s", index, auction_id)

        keepalive_task = asyncio.create_task(client._keepalive())
        joined = False
        try:
            deadline = asyncio.get_running_loop().time() + timeout
            while asyncio.get_running_loop().time() < deadline:
                remaining = max(0.1, deadline - asyncio.get_running_loop().time())
                message = await asyncio.wait_for(client.ws.recv(), timeout=remaining)
                completed, result = await client._process_message(message)
                if completed and result and result.get("invocationId") == invocation_id:
                    if result.get("error"):
                        raise BidderError(f"JoinAuction failed: {result['error']}")
                    joined = True
                    break
        finally:
            keepalive_task.cancel()
            try:
                await keepalive_task
            except asyncio.CancelledError:
                pass

        if not joined:
            raise BidderError("JoinAuction did not complete before timeout")

        LOG.info("[%02d] JOINED successfully auction=%s", index, auction_id)

        # Keep the socket alive and consume events so we can detect whether
        # IAAI immediately disconnects or rejects an earlier join when later
        # auctions are added.
        end = asyncio.get_running_loop().time() + listen_seconds
        keepalive_task = asyncio.create_task(client._keepalive())
        try:
            while asyncio.get_running_loop().time() < end:
                remaining = max(0.1, end - asyncio.get_running_loop().time())
                try:
                    message = await asyncio.wait_for(client.ws.recv(), timeout=remaining)
                except asyncio.TimeoutError:
                    break
                await client._process_message(message)
        finally:
            keepalive_task.cancel()
            try:
                await keepalive_task
            except asyncio.CancelledError:
                pass

        LOG.info("[%02d] test window completed auction=%s", index, auction_id)
        return Result(auction_id, "JOINED")

    except asyncio.CancelledError:
        raise
    except Exception as exc:
        # Never print URLs, headers, tokens, cookies, or response bodies.
        LOG.error("[%02d] FAILED auction=%s: %s", index, auction_id, exc)
        return Result(auction_id, "FAILED", str(exc))
    finally:
        await client.close()


def load_ids(args: argparse.Namespace) -> list[str]:
    values: list[str] = []

    if args.auction_ids:
        for value in args.auction_ids:
            values.extend(part.strip() for part in value.split(",") if part.strip())

    if args.auction_file:
        with open(args.auction_file, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#"):
                    values.append(line)

    # Preserve order while removing accidental duplicates.
    unique: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value not in seen:
            seen.add(value)
            unique.append(value)

    if not unique:
        raise SystemExit("No auction IDs supplied")

    if len(unique) > 15:
        raise SystemExit("Safety limit: this test accepts at most 15 auction IDs")

    return unique


async def main_async(args: argparse.Namespace) -> int:
    auction_ids = load_ids(args)

    LOG.info("testing %d simultaneous auction joins", len(auction_ids))
    LOG.info("listen window: %.1f seconds", args.listen_seconds)
    LOG.info("one portal token will be shared by the test connections")

    try:
        portal_token = await asyncio.to_thread(
            mint_or_env_token,
            timeout=args.timeout,
        )
    except AuthError as exc:
        LOG.error("portal authentication failed: %s", exc)
        return 1

    LOG.info(
        "portal token acquired; %s seconds remaining",
        portal_token.seconds_remaining,
    )

    tasks = [
        asyncio.create_task(
            run_one(
                auction_id,
                portal_token,
                timeout=args.timeout,
                all_events=args.all_events,
                listen_seconds=args.listen_seconds,
                index=index,
            )
        )
        for index, auction_id in enumerate(auction_ids, 1)
    ]

    results = await asyncio.gather(*tasks)

    print()
    print("=" * 72)
    print("IAAI MULTI-AUCTION JOIN TEST")
    print("=" * 72)

    joined = 0
    failed = 0
    for result in results:
        if result.status == "JOINED":
            joined += 1
            print(f"JOINED  {result.auction_id}")
        else:
            failed += 1
            print(f"FAILED  {result.auction_id}  {result.error}")

    print("-" * 72)
    print(f"RESULT: {joined}/{len(results)} joined successfully; {failed} failed")
    print("=" * 72)

    return 0 if joined == len(results) else 2


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Read-only IAAI multi-auction SignalR join-limit test"
    )
    parser.add_argument(
        "--auction-ids",
        nargs="+",
        help="One or more InternalAuctionId UUIDs; comma-separated values also accepted",
    )
    parser.add_argument(
        "--auction-file",
        help="File containing one InternalAuctionId UUID per line",
    )
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument(
        "--listen-seconds",
        type=float,
        default=120.0,
        help="How long each successfully joined socket remains open",
    )
    parser.add_argument(
        "--all-events",
        action="store_true",
        help="Log every HandleEvent name from every auction",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    try:
        raise SystemExit(asyncio.run(main_async(args)))
    except KeyboardInterrupt:
        LOG.info("stopped")


if __name__ == "__main__":
    main()
