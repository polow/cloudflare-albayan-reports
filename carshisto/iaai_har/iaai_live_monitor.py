#!/usr/bin/env python3
"""
Read-only IAAI live auction monitor.

Architecture:
  N SignalR workers -> bounded asyncio queue -> one persistence writer.

Each worker mints a fresh portal token only when it needs a new connection.
A broken socket is reconnected with exponential backoff. The current socket
is never replaced merely because the portal JWT reaches its normal lifetime;
the observed service allows an established socket to outlive that token.

No bidding RPCs are invoked.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import time
from collections import OrderedDict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from iaai_auth import AuthError, mint_or_env_token
from iaai_bidder import BidderError, SignalRAuctionClient
from iaai_live_events import BID_EVENTS, IF_BID_EVENTS, SOLD_EVENTS, LiveEvent

LOG = logging.getLogger("iaai_live_monitor")


@dataclass
class MonitorConfig:
    auction_ids: list[str]
    timeout: float = 20.0
    reconnect_min: float = 3.0
    reconnect_max: float = 60.0
    queue_size: int = 10000
    raw_dir: str = "/var/log/carshisto/iaai-live"
    django: bool = False


class SeenEvents:
    """Bounded in-memory dedupe cache; prevents replayed SignalR events duplicating writes."""

    def __init__(self, max_items: int = 200000) -> None:
        self.max_items = max_items
        self._items: OrderedDict[tuple[Any, ...], None] = OrderedDict()

    def add_if_new(self, key: tuple[Any, ...]) -> bool:
        if key in self._items:
            return False
        self._items[key] = None
        if len(self._items) > self.max_items:
            self._items.popitem(last=False)
        return True


class DjangoLiveStore:
    """Optional DB writer using the existing CarPriceSnapshot model.

    The existing model already has SOURCE_LIVE, so no migration is required.
    Every accepted bid is persisted as a live snapshot; sold/IF-bid states are
    also represented. Raw event JSONL remains the detailed audit trail.
    """

    def __init__(self, project_root: str) -> None:
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "carshisto.settings")
        import django
        django.setup()
        import importlib

        models = importlib.import_module("cars.models")
        self.Car = models.Car
        self.CarPriceSnapshot = models.CarPriceSnapshot
        self.project_root = project_root
        self._item_cache: dict[str, int | None] = {}

    def _resolve_car(self, event: LiveEvent):
        """Resolve by auction + IAAI lot/stock fields where possible.

        AuctionItem REST enrichment is intentionally not done on every bid.
        Add an item->Car mapping cache populated by your inventory importer if
        InternalAuctionItemId is stored there. The fallback below tries the
        fields already present in the Car model without touching wide rows.
        """
        if not event.item_id:
            return None
        if event.item_id in self._item_cache:
            cid = self._item_cache[event.item_id]
            return self.Car.objects.filter(pk=cid).first() if cid else None

        # Some IAAI datasets store the internal auction item UUID in one of the
        # raw attribute columns. Only query fields that exist on this project.
        candidates = [
            f.name for f in self.Car._meta.fields
            if f.name.lower() in {
                "internalauctionitemid", "internalauctionitem_id", "auctionitemid",
                "externalauctionitemid", "stocknumber", "stock_number",
            }
        ]
        car = None
        if candidates:
            from django.db.models import Q
            q = Q()
            for field in candidates:
                q |= Q(**{field: event.item_id})
            car = self.Car.objects.filter(auction="Iaai").filter(q).only("id").first()

        if car is None:
            self._item_cache[event.item_id] = None
            return None
        self._item_cache[event.item_id] = car.pk
        return car

    def persist(self, event: LiveEvent) -> bool:
        if event.event_name not in BID_EVENTS | SOLD_EVENTS | IF_BID_EVENTS:
            return False
        car = self._resolve_car(event)
        if car is None or event.amount is None:
            return False

        sold = event.event_name in SOLD_EVENTS
        snapshot = self.CarPriceSnapshot.objects.create(
            car=car,
            current_bid=event.amount,
            buy_now=None,
            sold=sold,
            source=self.CarPriceSnapshot.SOURCE_LIVE,
        )

        # Keep the narrow Car row's live state current without calling save(),
        # which could trigger the normal scraper/history path.
        self.Car.objects.filter(pk=car.pk).update(
            currentBid=str(event.amount),
            lotSold=True if sold else False,
            updated_at=event.occurred_at or snapshot.recorded_at,
        )
        return True


class RawEventStore:
    def __init__(self, directory: str) -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self._locks: dict[str, asyncio.Lock] = {}

    async def write(self, event: LiveEvent) -> None:
        path = self.directory / f"{event.auction_id}.jsonl"
        lock = self._locks.setdefault(event.auction_id, asyncio.Lock())
        row = {
            "received_at": time.time(),
            "auction_id": event.auction_id,
            "event": event.event_name,
            "item_id": event.item_id,
            "amount": str(event.amount) if event.amount is not None else None,
            "occurred_at": event.occurred_at.isoformat() if event.occurred_at else None,
            "sequence": event.sequence,
            "order": event.order,
            "bidder_id": event.bidder_id,
            "bidder_type": event.bidder_type,
            "display": event.display,
            "payload": event.payload,
        }
        data = (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        async with lock:
            await asyncio.to_thread(self._append, path, data)

    @staticmethod
    def _append(path: Path, data: bytes) -> None:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)


class Monitor:
    def __init__(self, config: MonitorConfig) -> None:
        self.config = config
        self.queue: asyncio.Queue[LiveEvent] = asyncio.Queue(maxsize=config.queue_size)
        self.stop_event = asyncio.Event()
        self.seen = SeenEvents()
        self.raw = RawEventStore(config.raw_dir)
        self.db_store: DjangoLiveStore | None = None
        self.stats = {"events": 0, "bids": 0, "sold": 0, "if_bid": 0, "db_writes": 0, "reconnects": 0}

    async def on_event(self, auction_id: str, event_name: str, payload: dict[str, Any]) -> None:
        event = LiveEvent.from_signalr(auction_id, event_name, payload)
        if not self.seen.add_if_new(event.dedupe_key):
            return
        await self.queue.put(event)

    async def writer(self) -> None:
        while not self.stop_event.is_set() or not self.queue.empty():
            try:
                event = await asyncio.wait_for(self.queue.get(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            try:
                await self.raw.write(event)
                self.stats["events"] += 1
                if event.event_name in BID_EVENTS:
                    self.stats["bids"] += 1
                    LOG.info("BID auction=%s item=%s amount=%s", event.auction_id, event.item_id, event.amount)
                elif event.event_name in SOLD_EVENTS:
                    self.stats["sold"] += 1
                    LOG.info("SOLD auction=%s item=%s amount=%s", event.auction_id, event.item_id, event.amount)
                elif event.event_name in IF_BID_EVENTS:
                    self.stats["if_bid"] += 1
                    LOG.info("IF_BID auction=%s item=%s amount=%s", event.auction_id, event.item_id, event.amount)

                if self.db_store is not None:
                    wrote = await asyncio.to_thread(self.db_store.persist, event)
                    self.stats["db_writes"] += int(wrote)
            except Exception:
                LOG.exception("event persistence failed auction=%s item=%s", event.auction_id, event.item_id)
            finally:
                self.queue.task_done()

    async def worker(self, auction_id: str, index: int) -> None:
        delay = self.config.reconnect_min
        while not self.stop_event.is_set():
            client = None
            try:
                token = await asyncio.to_thread(mint_or_env_token, timeout=self.config.timeout)
                LOG.info("[%02d] connecting auction=%s", index, auction_id)

                # Subclass only the event hook; all negotiation/SignalR logic
                # stays in the already-tested iaai_bidder.py implementation.
                monitor = self

                class HookedClient(SignalRAuctionClient):
                    async def _handle_event(self, event_name: str, payload: Any) -> None:
                        await super()._handle_event(event_name, payload)
                        if isinstance(payload, dict):
                            await monitor.on_event(auction_id, event_name, payload)

                client = HookedClient(auction_id, token, timeout=self.config.timeout)
                await client.connect()
                delay = self.config.reconnect_min
                LOG.info("[%02d] connected auction=%s", index, auction_id)
                await client.join_and_run()
            except (AuthError, BidderError, OSError, asyncio.TimeoutError, Exception) as exc:
                if self.stop_event.is_set():
                    break
                self.stats["reconnects"] += 1
                LOG.warning("[%02d] auction=%s disconnected: %s; retrying in %.1fs", index, auction_id, exc, delay)
                await asyncio.sleep(delay)
                delay = min(self.config.reconnect_max, delay * 2)
            finally:
                if client is not None:
                    try:
                        await client.close()
                    except Exception:
                        pass

    async def run(self) -> None:
        if self.config.django:
            self.db_store = DjangoLiveStore(os.getcwd())

        writer = asyncio.create_task(self.writer())
        workers = [
            asyncio.create_task(self.worker(auction_id, i))
            for i, auction_id in enumerate(self.config.auction_ids, 1)
        ]
        try:
            await self.stop_event.wait()
        finally:
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            await self.queue.join()
            self.stop_event.set()
            await writer
            LOG.info("stopped stats=%s", self.stats)


def load_auction_ids(args: argparse.Namespace) -> list[str]:
    values: list[str] = []
    for item in args.auction_ids or []:
        values.extend(x.strip() for x in item.split(",") if x.strip())
    if args.auction_file:
        for line in Path(args.auction_file).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                values.append(line)
    # Stable unique order.
    return list(dict.fromkeys(values))


def main() -> None:
    parser = argparse.ArgumentParser(description="IAAI read-only live auction monitor")
    parser.add_argument("--auction-ids", nargs="+")
    parser.add_argument("--auction-file")
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--raw-dir", default="/var/log/carshisto/iaai-live")
    parser.add_argument("--django", action="store_true", help="Persist live prices into CarPriceSnapshot")
    args = parser.parse_args()

    auction_ids = load_auction_ids(args)
    if not auction_ids:
        parser.error("provide --auction-ids or --auction-file")

    if len(auction_ids) > 12:
        parser.error("refusing more than 12 concurrent auctions until the account limit test is confirmed")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    monitor = Monitor(MonitorConfig(
        auction_ids=auction_ids,
        timeout=args.timeout,
        raw_dir=args.raw_dir,
        django=args.django,
    ))

    async def runner() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, monitor.stop_event.set)
            except NotImplementedError:
                pass
        await monitor.run()

    try:
        asyncio.run(runner())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
