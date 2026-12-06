#!/usr/bin/env python3
"""
IAAI AuctionNow bidder-management SignalR client.

Flow reproduced from the captured browser session:
  portal token
    -> GET /api/auction/AuctionUri/
    -> POST <farm>/BidderManagementHub/negotiate
    -> POST returned Azure SignalR /client/negotiate
    -> WebSocket
    -> SignalR handshake
    -> JoinAuction
    -> HandleEvent / BidAcceptedEvent / replay events

This client is read-only: it never invokes any bidding RPC.
Credentials are kept in memory and are never logged.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests
import websockets

from iaai_auth import AuthError, PortalToken, mint_or_env_token

ORIGIN = "https://portal.auctionnow.iaai.com"
REFERER = ORIGIN + "/"
API_BASE = "https://apiportal.auctionnow.iaai.com"
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/154.0.0.0 Safari/537.36"
)
RS = "\x1e"
LOG = logging.getLogger("iaai_bidder")

EventHandler = Callable[[str, dict[str, Any]], Awaitable[None] | None]


class BidderError(RuntimeError):
    pass


def _http_headers(token: str | None = None) -> dict[str, str]:
    h = {
        "Accept": "application/json, text/plain, */*",
        "Origin": ORIGIN,
        "Referer": REFERER,
        "User-Agent": os.getenv("IAAI_USER_AGENT", DEFAULT_UA),
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "X-Requested-With": "XMLHttpRequest",
        "X-SignalR-User-Agent": "Microsoft SignalR/8.0 (8.0.29; Unknown OS; Browser; Unknown Runtime Version)",
    }
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _replace_path(url: str, path: str) -> str:
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc, path, p.query, p.fragment))


def _append_query(url: str, **extra: str) -> str:
    p = urlsplit(url)
    q = parse_qsl(p.query, keep_blank_values=True)
    q.extend((k, v) for k, v in extra.items())
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(q), p.fragment))


def _redact_url(url: str) -> str:
    """Hide every query value; query parameter names remain visible for diagnostics."""
    p = urlsplit(url)
    if not p.query:
        return url
    names = [(k, "[REDACTED]") for k, _ in parse_qsl(p.query, keep_blank_values=True)]
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(names), p.fragment))


def _response_json(response: requests.Response, stage: str) -> Any:
    try:
        return response.json()
    except ValueError as exc:
        raise BidderError(f"{stage}: expected JSON, got HTTP {response.status_code}") from exc


def get_auction_farm(
    session: requests.Session,
    token: PortalToken,
    auction_id: str,
    *,
    timeout: float = 20.0,
) -> str:
    """Resolve internal auction ID to the AuctionNow farm URL."""
    url = f"{API_BASE}/api/auction/AuctionUri/"
    params = {"internalAuctionId": auction_id, "BidAPI": "false"}
    response = session.get(url, params=params, headers=_http_headers(token.token), timeout=timeout)
    if response.status_code != 200:
        raise BidderError(f"AuctionUri returned HTTP {response.status_code}")

    try:
        value = response.json()
    except ValueError as exc:
        raise BidderError(
            "AuctionUri returned non-JSON: "
            f"content_type={response.headers.get('Content-Type')!r}, "
            f"body={response.text[:300]!r}"
        ) from exc

    if not isinstance(value, str) or not value.startswith("https://"):
        raise BidderError(
            "AuctionUri returned an unexpected value: "
            f"type={type(value).__name__}, value={repr(value)[:300]}"
        )

    return value.rstrip("/")


def negotiate_bidder_hub(
    session: requests.Session,
    token: PortalToken,
    farm: str,
    auction_id: str,
    session_key: str,
    *,
    timeout: float = 20.0,
) -> tuple[str, str]:
    """Call the application-level BidderManagementHub negotiate endpoint."""
    url = f"{farm}/BidderManagementHub/negotiate"
    params = {
        "SessionKey": session_key,
        "AuctionId": auction_id,
        "negotiateVersion": "1",
    }
    response = session.post(
        url,
        params=params,
        headers=_http_headers(token.token),
        data=b"",
        timeout=timeout,
    )
    if response.status_code != 200:
        raise BidderError(f"BidderManagementHub negotiate returned HTTP {response.status_code}")

    payload = _response_json(response, "BidderManagementHub negotiate")
    if not isinstance(payload, dict):
        raise BidderError("BidderManagementHub negotiate returned an unexpected JSON type")

    service_url = payload.get("url")
    access_token = payload.get("accessToken")
    if not isinstance(service_url, str) or not service_url.startswith("https://"):
        raise BidderError("BidderManagementHub negotiate did not return a usable url")
    if not isinstance(access_token, str) or not access_token:
        raise BidderError("BidderManagementHub negotiate did not return an accessToken")

    return service_url, access_token


def negotiate_azure(
    session: requests.Session,
    service_url: str,
    service_access_token: str,
    *,
    timeout: float = 20.0,
) -> tuple[str, str]:
    """Exchange the farm SignalR token for a connectionId/connectionToken."""
    negotiate_url = _replace_path(service_url, "/client/negotiate")
    response = session.post(
        negotiate_url,
        headers=_http_headers(service_access_token),
        data=b"",
        timeout=timeout,
    )
    if response.status_code != 200:
        raise BidderError(f"Azure SignalR negotiate returned HTTP {response.status_code}")

    payload = _response_json(response, "Azure SignalR negotiate")
    if not isinstance(payload, dict):
        raise BidderError("Azure SignalR negotiate returned an unexpected JSON type")

    connection_id = payload.get("connectionId")
    connection_token = payload.get("connectionToken")
    if not isinstance(connection_id, str) or not connection_id:
        raise BidderError("Azure negotiate did not return connectionId")
    if not isinstance(connection_token, str) or not connection_token:
        raise BidderError("Azure negotiate did not return connectionToken")

    transports = payload.get("availableTransports") or []
    LOG.info("Azure SignalR transports: %s", ", ".join(t.get("transport", "?") for t in transports if isinstance(t, dict)))
    return connection_id, connection_token


def build_websocket_url(service_url: str, connection_token: str, service_access_token: str) -> str:
    p = urlsplit(service_url)
    scheme = "wss" if p.scheme == "https" else "ws"
    base = urlunsplit((scheme, p.netloc, p.path, p.query, p.fragment))
    return _append_query(base, id=connection_token, access_token=service_access_token)


@dataclass
class AuctionContext:
    auction_id: str
    session_key: str
    farm: str
    service_url: str
    ws_url: str
    connection_id: str


class SignalRAuctionClient:
    def __init__(
        self,
        auction_id: str,
        portal_token: PortalToken,
        *,
        timeout: float = 20.0,
        raw_events: str | None = None,
        all_events: bool = False,
    ) -> None:
        self.auction_id = auction_id
        self.portal_token = portal_token
        self.timeout = timeout
        self.all_events = all_events
        self.raw_events_path = Path(raw_events) if raw_events else None
        self.ws: Any = None
        self.context: AuctionContext | None = None
        self._invocation_id = 0
        self._raw_lock = asyncio.Lock()

    @staticmethod
    def _correlation_id() -> str:
        return secrets.token_urlsafe(4)[:6]

    async def _write_raw(self, event_name: str, payload: dict[str, Any]) -> None:
        if not self.raw_events_path:
            return
        row = {
            "received_at": time.time(),
            "event": event_name,
            "payload": payload,
        }
        self.raw_events_path.parent.mkdir(parents=True, exist_ok=True)
        async with self._raw_lock:
            # The initial creation is intentionally restrictive.
            fd = os.open(self.raw_events_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                data = (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
                await asyncio.to_thread(os.write, fd, data)
            finally:
                os.close(fd)

    async def _handle_event(self, event_name: str, payload: Any) -> None:
        if not isinstance(payload, dict):
            payload = {"value": payload}

        if self.all_events:
            LOG.info("EVENT %s", event_name)

        await self._write_raw(event_name, payload)

        if event_name == "BidAcceptedEvent":
            LOG.info(
                "BID amount=%s item=%s bidder=%s at=%s",
                payload.get("Amount"),
                payload.get("InternalAuctionItemId"),
                payload.get("Display") or payload.get("BidderId", ""),
                payload.get("BidCreatedAt") or payload.get("When"),
            )
        elif event_name == "ItemSoldEvent":
            LOG.info("ITEM SOLD item=%s", payload.get("InternalAuctionItemId"))

    async def _process_message(self, message: str | bytes) -> tuple[bool, dict[str, Any] | None]:
        if isinstance(message, bytes):
            message = message.decode("utf-8")

        join_result: dict[str, Any] | None = None
        for frame in message.split(RS):
            if not frame:
                continue
            try:
                obj = json.loads(frame)
            except json.JSONDecodeError:
                LOG.warning("received non-JSON SignalR frame; ignored")
                continue

            msg_type = obj.get("type")
            if msg_type == 3:
                join_result = obj
                continue
            if msg_type == 6:
                continue
            if obj.get("target") == "HandleEvent":
                args = obj.get("arguments") or []
                event_name = args[0] if args else "UnknownEvent"
                payload = args[1] if len(args) > 1 else {}
                await self._handle_event(str(event_name), payload)
                continue

        return (join_result is not None), join_result

    async def _recv_until_handshake(self) -> None:
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            message = await asyncio.wait_for(self.ws.recv(), timeout=max(0.1, deadline - time.monotonic()))
            frames = message.decode() if isinstance(message, bytes) else message
            for frame in frames.split(RS):
                if not frame:
                    continue
                obj = json.loads(frame)
                if obj.get("error"):
                    raise BidderError(f"SignalR handshake failed: {obj['error']}")
                if obj == {}:
                    return
                if obj.get("type") == 6:
                    continue
        raise BidderError("timed out waiting for SignalR handshake response")

    async def _send_json(self, obj: dict[str, Any]) -> None:
        await self.ws.send(json.dumps(obj, separators=(",", ":")) + RS)

    async def _keepalive(self) -> None:
        try:
            while True:
                await asyncio.sleep(15)
                await self._send_json({"type": 6})
        except (asyncio.CancelledError, Exception):
            return

    async def connect(self) -> AuctionContext:
        session = requests.Session()
        session_key = str(int(time.time() * 1000))

        LOG.info("resolving auction farm")
        farm = await asyncio.to_thread(
            get_auction_farm,
            session,
            self.portal_token,
            self.auction_id,
            timeout=self.timeout,
        )
        LOG.info("farm: %s", farm)

        LOG.info("performing BidderManagementHub negotiation")
        service_url, service_access_token = await asyncio.to_thread(
            negotiate_bidder_hub,
            session,
            self.portal_token,
            farm,
            self.auction_id,
            session_key,
            timeout=self.timeout,
        )
        LOG.info("service: %s", _redact_url(service_url))

        LOG.info("performing Azure SignalR negotiation")
        connection_id, connection_token = await asyncio.to_thread(
            negotiate_azure,
            session,
            service_url,
            service_access_token,
            timeout=self.timeout,
        )

        ws_url = build_websocket_url(service_url, connection_token, service_access_token)
        self.context = AuctionContext(
            auction_id=self.auction_id,
            session_key=session_key,
            farm=farm,
            service_url=service_url,
            ws_url=ws_url,
            connection_id=connection_id,
        )

        LOG.info("opening bidder WebSocket: %s", _redact_url(ws_url))
        headers = {"User-Agent": os.getenv("IAAI_USER_AGENT", DEFAULT_UA)}
        kwargs = {
            "origin": ORIGIN,
            "ping_interval": None,
            "max_size": 8 * 1024 * 1024,
            "open_timeout": self.timeout,
        }
        try:
            self.ws = await websockets.connect(ws_url, additional_headers=headers, **kwargs)
        except TypeError:
            # websockets < 14 uses extra_headers instead of additional_headers.
            self.ws = await websockets.connect(ws_url, extra_headers=headers, **kwargs)

        await self._send_json({"protocol": "json", "version": 1})
        await self._recv_until_handshake()
        LOG.info("SignalR handshake complete")
        return self.context

    async def join_and_run(self) -> None:
        if self.ws is None or self.context is None:
            raise BidderError("not connected")

        invocation_id = str(self._invocation_id)
        self._invocation_id += 1
        args = [
            {
                "CorrelationId": self._correlation_id(),
                "AuctionId": self.auction_id,
            },
            False,
            False,
            None,
        ]
        await self._send_json(
            {
                "arguments": args,
                "invocationId": invocation_id,
                "target": "JoinAuction",
                "type": 1,
            }
        )
        LOG.info("JoinAuction sent")

        keepalive_task = asyncio.create_task(self._keepalive())
        joined = False
        try:
            while True:
                message = await self.ws.recv()
                completed, result = await self._process_message(message)
                if completed and result and result.get("invocationId") == invocation_id:
                    if result.get("error"):
                        raise BidderError(f"JoinAuction failed: {result['error']}")
                    joined = True
                    LOG.info("JoinAuction completed")
                    break
        finally:
            keepalive_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await keepalive_task

        if not joined:
            raise BidderError("JoinAuction did not complete")

        LOG.info("listening for auction events; Ctrl+C to stop")
        while True:
            message = await self.ws.recv()
            await self._process_message(message)

    async def close(self) -> None:
        if self.ws is not None:
            await self.ws.close()
            self.ws = None


# Contextlib is imported here to keep the main code visually grouped.
import contextlib


async def main_async(args: argparse.Namespace) -> None:
    try:
        portal_token = await asyncio.to_thread(mint_or_env_token, timeout=args.timeout)
        LOG.info("portal token acquired; %s seconds remaining", portal_token.seconds_remaining)
    except AuthError as exc:
        raise BidderError(str(exc)) from exc

    client = SignalRAuctionClient(
        args.auction_id,
        portal_token,
        timeout=args.timeout,
        raw_events=args.raw_events,
        all_events=args.all_events,
    )

    try:
        await client.connect()
        await client.join_and_run()
    finally:
        await client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Read-only IAAI AuctionNow bidder SignalR client")
    parser.add_argument("--auction-id", required=True, help="InternalAuctionId UUID")
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--raw-events", help="Optional JSONL file; created with mode 0600")
    parser.add_argument("--all-events", action="store_true", help="Log every HandleEvent name")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    try:
        asyncio.run(main_async(args))
    except KeyboardInterrupt:
        LOG.info("stopped")
    except (BidderError, OSError) as exc:
        LOG.error("%s", exc)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
