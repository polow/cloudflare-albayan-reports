#!/usr/bin/env python3
"""Small, dependency-free event/state layer for IAAI AuctionNow SignalR events."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any


BID_EVENTS = {"BidAcceptedEvent"}
SOLD_EVENTS = {"ItemSoldEvent"}
IF_BID_EVENTS = {"ItemIfBidEvent"}
ITEM_EVENTS = {"NavigatedToEvent", "NavigatedFromEvent"}


def as_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None


def parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


@dataclass(frozen=True)
class LiveEvent:
    auction_id: str
    event_name: str
    item_id: str | None
    amount: Decimal | None
    occurred_at: datetime | None
    sequence: int | None
    order: int | None
    bidder_id: str | None
    bidder_type: int | None
    display: str | None
    payload: dict[str, Any]

    @property
    def dedupe_key(self) -> tuple[Any, ...]:
        # SequenceNumber is preferred when present. Otherwise use the stable
        # combination observed in BidAcceptedEvent payloads.
        if self.sequence is not None:
            return (self.auction_id, self.item_id, self.event_name, self.sequence)
        return (
            self.auction_id,
            self.item_id,
            self.event_name,
            str(self.amount) if self.amount is not None else None,
            self.occurred_at.isoformat() if self.occurred_at else None,
            self.bidder_id,
        )

    @classmethod
    def from_signalr(cls, auction_id: str, event_name: str, payload: Any) -> "LiveEvent":
        data = payload if isinstance(payload, dict) else {"value": payload}
        return cls(
            auction_id=str(data.get("InternalAuctionId") or auction_id),
            event_name=event_name,
            item_id=_text(data.get("InternalAuctionItemId") or data.get("NegotiationId")),
            amount=as_decimal(data.get("Amount")),
            occurred_at=parse_time(data.get("BidCreatedAt") or data.get("When")),
            sequence=_int(data.get("SequenceNumber")),
            order=_int(data.get("Order")),
            bidder_id=_text(data.get("BidderId") or data.get("UserId")),
            bidder_type=_int(data.get("BidderType")),
            display=_text(data.get("Display")),
            payload=data,
        )


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _int(value: Any) -> int | None:
    try:
        return None if value is None else int(value)
    except (TypeError, ValueError):
        return None
