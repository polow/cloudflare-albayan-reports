#!/usr/bin/env python3
"""
IAAI AuctionNow live recorder (SignalR WebSocket)
=================================================
Listens to the same live feed the auction page uses (Azure SignalR), stores every
event in SQLite, and exports one row per vehicle with its final bid.

Setup (once)
  1. Chrome > DevTools > Network > filter "negotiate" > reload the auction page.
     Two requests show up. Right-click the one on the portal's own host
     (NOT the *.signalr.net one) > Copy > Copy as cURL (bash)
     -> paste into a file named negotiate.curl
     (it contains your login token: keep it private, don't commit it)
  2. pip install requests websocket-client

Run
  python iaai_ws_recorder.py record --seconds 30     # quick check: connect, print events, exit
  python iaai_ws_recorder.py record                  # record until Ctrl+C or --max-hours
  python iaai_ws_recorder.py events                  # which event types have been seen
  python iaai_ws_recorder.py export --out final_bids.csv
  python iaai_ws_recorder.py export --closing-event <EventName>   # once you know the sale-end event

Notes
  * The script does its own negotiate on every (re)connect, so it reconnects by itself.
    On HTTP 401/403 your login token expired: paste a fresh cURL into negotiate.curl
    (re-read automatically, no restart needed).
  * Every frame is kept raw in ws_events. BidAcceptedEvent is also parsed into bids.
  * Anything that happens while disconnected is NOT replayed by this script; see the
    `connections` table for the gaps.
"""
import argparse
import csv
import json
import logging
import shlex
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

import requests

RS = "\x1e"  # SignalR record separator
HANDSHAKE = json.dumps({"protocol": "json", "version": 1}) + RS
PING = json.dumps({"type": 6}) + RS
SKIP_HEADERS = {"host", "content-length", "connection", "accept-encoding", "upgrade",
                "sec-websocket-key", "sec-websocket-version", "sec-websocket-extensions"}

log = logging.getLogger("iaai")

SCHEMA = """
CREATE TABLE IF NOT EXISTS ws_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc       TEXT NOT NULL,      -- when we received it
    auction_id   TEXT,
    item_id      TEXT,
    event        TEXT NOT NULL,
    server_order INTEGER,
    server_when  TEXT,
    raw          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_ws_item ON ws_events (item_id, id);
CREATE INDEX IF NOT EXISTS ix_ws_event ON ws_events (event);
CREATE TABLE IF NOT EXISTS bids (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc       TEXT NOT NULL,
    auction_id   TEXT NOT NULL,
    item_id      TEXT NOT NULL,
    amount       NUMERIC NOT NULL,
    bidder_id    TEXT NOT NULL DEFAULT '',
    display      TEXT,
    bid_type     INTEGER,
    bidder_type  INTEGER,
    created_at   TEXT NOT NULL DEFAULT '',
    UNIQUE (item_id, amount, bidder_id, created_at)
);
CREATE INDEX IF NOT EXISTS ix_bids_item ON bids (item_id, id);
CREATE TABLE IF NOT EXISTS connections (
    ts_utc TEXT NOT NULL,
    note   TEXT NOT NULL
);
"""


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def open_db(path):
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")  # lets you read the DB while recording
    db.executescript(SCHEMA)
    return db


# ------------------------------------------------------------ request parsing

def parse_curl(path):
    """Read (method, url, headers, body) from Chrome's 'Copy as cURL (bash)' text."""
    text = Path(path).read_text(encoding="utf-8")
    try:
        tokens = shlex.split(text.replace("\\\r\n", " ").replace("\\\n", " "))
    except ValueError as exc:
        sys.exit(f"Could not parse {path}: {exc}\nUse Chrome's 'Copy as cURL (bash)' option.")
    method, url, body, headers = None, None, None, {}
    it = iter(tokens)
    for tok in it:
        if tok in ("-H", "--header"):
            name, _, value = next(it, "").partition(":")
            headers[name.strip()] = value.strip()
        elif tok in ("-b", "--cookie"):
            headers["Cookie"] = next(it, "")
        elif tok in ("-X", "--request"):
            method = next(it, "").upper()
        elif tok in ("-d", "--data", "--data-raw", "--data-binary", "--data-ascii"):
            body = next(it, "")
        elif tok == "--url":
            url = next(it, "")
        elif tok.startswith(("http://", "https://")) and url is None:
            url = tok
    if not url:
        sys.exit(f"No URL found in {path}. Copy the negotiate request, not the WebSocket one.")
    if "signalr.net" in urlsplit(url).netloc:
        sys.exit(f"{path} holds the *.signalr.net request. Copy the other negotiate request "
                 "(the one on the portal's own host) - that's the one that uses your login token.")
    method = method or ("POST" if body is not None else "GET")
    headers = {k: v for k, v in headers.items() if k and k.lower() not in SKIP_HEADERS}
    return method, url, headers, body or ""


def header_get(headers, name):
    return next((v for k, v in headers.items() if k.lower() == name), None)


# ------------------------------------------------------------------ negotiate

class AuthError(Exception):
    pass


def service_negotiate_url(redirect_url):
    """Same URL the SignalR JS client builds: <redirect>/negotiate?<same query>&negotiateVersion=1"""
    s = urlsplit(redirect_url)
    path = s.path if s.path.endswith("/") else s.path + "/"
    query = s.query
    if "negotiateVersion" not in query:
        query += ("&" if query else "") + "negotiateVersion=1"
    return urlunsplit((s.scheme, s.netloc, path + "negotiate", query, ""))


def service_ws_url(redirect_url, connection_id, access_token):
    s = urlsplit(redirect_url)
    parts = [s.query] if s.query else []
    parts += [f"id={quote(connection_id, safe='')}", f"access_token={quote(access_token, safe='')}"]
    scheme = "wss" if s.scheme in ("https", "wss") else "ws"
    return urlunsplit((scheme, s.netloc, s.path, "&".join(parts), ""))


def lower_keys(obj):
    return {k.lower(): v for k, v in obj.items()} if isinstance(obj, dict) else {}


def negotiate(cfg):
    """Two HTTP calls -> (ws_url, ws_header_list, origin) for a brand-new connection."""
    method, url, headers, body = cfg
    # 1) the portal's negotiate: uses YOUR login token, returns the SignalR service url + short-lived token
    r = requests.request(method, url, headers=headers, data=body, timeout=20)
    if r.status_code in (401, 403):
        raise AuthError(f"portal negotiate returned HTTP {r.status_code}")
    r.raise_for_status()
    info = lower_keys(r.json())
    if not (info.get("url") and info.get("accesstoken")):
        raise RuntimeError(f"unexpected negotiate response, keys: {sorted(info)}")
    redirect, token = info["url"], info["accesstoken"]

    # 2) the service's negotiate: gets a fresh connection id. Only the short-lived service token goes
    #    to *.signalr.net - your portal login token is never sent there.
    h2 = {k: v for k, v in headers.items() if k.lower() in ("user-agent", "origin", "accept-language")}
    h2.update({"Authorization": f"Bearer {token}", "X-Requested-With": "XMLHttpRequest"})
    r2 = requests.post(service_negotiate_url(redirect), headers=h2, timeout=20)
    if r2.status_code in (401, 403):
        raise AuthError(f"service negotiate returned HTTP {r2.status_code}")
    r2.raise_for_status()
    conn = lower_keys(r2.json())
    conn_id = conn.get("connectiontoken") or conn.get("connectionid")
    if not conn_id:
        raise RuntimeError(f"no connection id in service negotiate response, keys: {sorted(conn)}")

    ws_headers = [f"{k}: {v}" for k, v in headers.items() if k.lower() in ("user-agent", "accept-language")]
    log.info("negotiated with %s", urlsplit(redirect).netloc)
    return service_ws_url(redirect, conn_id, token), ws_headers, header_get(headers, "origin")


# ------------------------------------------------------------- frame handling

def store_frame(db, seen, frame, closing_events=()):
    """Handle one SignalR frame. Returns 'event', 'handshake', 'close' or None (ignored)."""
    try:
        msg = json.loads(frame)
    except ValueError:
        log.warning("non-JSON frame: %s", frame[:80])
        return None
    kind = msg.get("type")
    if kind is None:  # the handshake reply is '{}' (or {"error": ...})
        if msg.get("error"):
            log.warning("handshake error: %s", msg["error"])
            return "close"
        log.info("handshake ok")
        return "handshake"
    if kind == 7:
        log.warning("server closed the connection: %s", msg.get("error", ""))
        return "close"
    if kind == 3 and msg.get("error"):
        log.warning("server rejected a message: %s", msg["error"])
    if kind != 1:  # 6 = ping, 3 = completion, ...
        return None

    target = msg.get("target", "")
    args = msg.get("arguments") or []
    if target == "HandleEvent" and args and isinstance(args[0], str):
        name = args[0]
        payload = args[1] if len(args) > 1 and isinstance(args[1], dict) else {}
    else:
        name = target
        payload = args[0] if args and isinstance(args[0], dict) else {}

    item, auction = payload.get("InternalAuctionItemId"), payload.get("InternalAuctionId")
    ts = utc_now()
    db.execute(
        "INSERT INTO ws_events (ts_utc, auction_id, item_id, event, server_order, server_when, raw) VALUES (?,?,?,?,?,?,?)",
        (ts, auction, item, name, payload.get("Order"), payload.get("When"), frame),
    )
    tag = (item or "")[:8]
    if name not in seen:
        seen.add(name)
        log.info("new event type: %s   %s", name, frame[:160])
    if name == "BidAcceptedEvent" and item and payload.get("Amount") is not None:
        cur = db.execute(
            """INSERT OR IGNORE INTO bids (ts_utc, auction_id, item_id, amount, bidder_id, display,
                                           bid_type, bidder_type, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
            (ts, auction or "", item, payload["Amount"], str(payload.get("BidderId") or ""),
             payload.get("Display"), payload.get("BidType"), payload.get("BidderType"),
             payload.get("BidCreatedAt") or ""),
        )
        if cur.rowcount:
            log.info("bid   item %s  %s  by %s (%s)", tag, payload["Amount"], payload.get("BidderId"), payload.get("Display"))
    elif name in closing_events:
        log.info("CLOSE item %s  (%s)", tag, name)
    elif "Message" in payload and name.startswith("AuctionLevelMessage"):
        log.info("msg   item %s  %s", tag, payload.get("Message"))
    return "event"


# -------------------------------------------------------------------- session

def note(db, text):
    db.execute("INSERT INTO connections VALUES (?,?)", (utc_now(), text))
    db.commit()


def run_session(db, cfg, args, seen, end):
    """One connection. Returns (outcome, was_connected); outcome: deadline | dropped | auth | error."""
    import websocket  # pip install websocket-client

    try:
        ws_url, ws_headers, origin = negotiate(cfg)
    except AuthError as exc:
        log.warning("%s - login token expired? Paste a fresh 'Copy as cURL' into %s", exc, args.request_file)
        return "auth", False
    except (requests.RequestException, ValueError, RuntimeError) as exc:
        log.warning("negotiate failed: %s", exc)
        return "error", False

    try:
        ws = websocket.create_connection(ws_url, header=ws_headers, origin=origin, timeout=15)
    except websocket.WebSocketBadStatusException as exc:
        log.warning("WebSocket refused: HTTP %s", exc.status_code)
        return ("auth" if exc.status_code in (401, 403) else "error"), False
    except (websocket.WebSocketException, OSError) as exc:
        log.warning("WebSocket connect failed: %s", exc)
        return "error", False

    note(db, "connected")
    log.info("connected - listening (Ctrl+C to stop)")
    outcome, buf, n_events = "dropped", "", 0
    last_send = last_report = time.time()
    closing = set(args.closing_event or [])
    try:
        ws.send(HANDSHAKE)
        ws.settimeout(5)
        while True:
            now = time.time()
            if now >= end:
                outcome = "deadline"
                break
            try:
                data = ws.recv()
            except websocket.WebSocketTimeoutException:
                data = None
            if data == "":  # close frame
                break
            closed = False
            if data:
                if isinstance(data, bytes):
                    data = data.decode("utf-8", "replace")
                *frames, buf = (buf + data).split(RS)
                for frame in filter(None, frames):
                    status = store_frame(db, seen, frame, closing)
                    if status == "event":
                        n_events += 1
                    elif status == "close":
                        closed = True
                    elif status == "handshake":
                        for extra in args.send:  # optional frames the page sends after connecting
                            ws.send(extra + RS)
                db.commit()
            if closed:
                break
            now = time.time()
            if now - last_send >= 15:
                ws.send(PING)
                last_send = now
            if now - last_report >= 60:
                log.info("still connected, %d events on this connection", n_events)
                last_report = now
    except (websocket.WebSocketException, OSError) as exc:
        log.warning("connection lost: %s", exc)
    finally:
        try:
            ws.close()
        except Exception:
            pass
        db.commit()
        note(db, f"disconnected ({outcome}), {n_events} events")
    return outcome, True


def cmd_record(args):
    req = Path(args.request_file)
    if not req.exists():
        sys.exit(
            f"{req} not found.\nChrome > Network tab > filter 'negotiate' > reload the page > right-click the "
            f"negotiate request on the portal's host > Copy > Copy as cURL (bash), then paste it into {req}."
        )
    try:
        import websocket  # noqa: F401
    except ImportError:
        sys.exit("Missing dependency: pip install websocket-client")

    db = open_db(args.db)
    seen = {r[0] for r in db.execute("SELECT DISTINCT event FROM ws_events")}
    end = time.time() + (args.seconds if args.seconds else args.max_hours * 3600)
    cfg, loaded_mtime, fails = None, None, 0

    try:
        while time.time() < end:
            mtime = req.stat().st_mtime
            if mtime != loaded_mtime:  # pick up a freshly pasted token without restarting
                cfg, loaded_mtime = parse_curl(req), mtime
                log.info("loaded request from %s", req)

            outcome, connected = run_session(db, cfg, args, seen, end)
            if outcome == "deadline":
                break
            if outcome == "auth":  # retrying with the same token is pointless: wait for a new paste
                while time.time() < end and req.stat().st_mtime == loaded_mtime:
                    time.sleep(2)
                continue
            fails = 0 if connected else fails + 1
            delay = min(2 ** fails, 60)
            log.info("reconnecting in %ss", delay)
            time.sleep(delay)
    except KeyboardInterrupt:
        print()
        log.info("stopped by user")

    n_ev = db.execute("SELECT COUNT(*) FROM ws_events").fetchone()[0]
    n_bids, n_items = db.execute("SELECT COUNT(*), COUNT(DISTINCT item_id) FROM bids").fetchone()
    log.info("%d events, %d bids on %d items in %s", n_ev, n_bids, n_items, args.db)
    log.info("next: python %s events   |   python %s export --out final_bids.csv", Path(sys.argv[0]).name, Path(sys.argv[0]).name)


# -------------------------------------------------------------------- reports

def cmd_events(args):
    db = sqlite3.connect(args.db)
    rows = db.execute("SELECT event, COUNT(*), MIN(id) FROM ws_events GROUP BY event ORDER BY MIN(id)").fetchall()
    if not rows:
        sys.exit("Nothing recorded yet.")
    for name, n, first_id in rows:
        raw = db.execute("SELECT raw FROM ws_events WHERE id=?", (first_id,)).fetchone()[0]
        print(f"{n:8d}  {name}\n          e.g. {raw[:220]}")


def cmd_export(args):
    db = sqlite3.connect(args.db)
    flt, params = "", []
    if args.auction:
        flt = " AND auction_id IN (%s)" % ",".join("?" * len(args.auction))
        params = list(args.auction)

    # Every item that produced events, in the order we first heard about it.
    order = db.execute(
        f"SELECT item_id, auction_id, MIN(ts_utc) FROM ws_events WHERE item_id IS NOT NULL{flt} "
        "GROUP BY item_id ORDER BY MIN(id)", params).fetchall()
    items = {}
    for item_id, auction_id, first_ts in order:
        items[item_id] = {
            "internal_auction_id": auction_id, "internal_item_id": item_id, "status": "open",
            "final_bid": "", "final_bidder_id": "", "final_bidder_display": "", "opening_bid": "",
            "bid_count": 0, "distinct_bidders": 0, "first_event_utc": first_ts, "first_bid_utc": "",
            "last_bid_utc": "", "closed_utc": "", "next_item_started_utc": "", "_bidders": set(),
        }
    for i in range(len(order) - 1):
        items[order[i][0]]["next_item_started_utc"] = order[i + 1][2]

    for item_id, auction_id, ts, amount, bidder, display, created in db.execute(
            f"SELECT item_id, auction_id, ts_utc, amount, bidder_id, display, created_at FROM bids WHERE 1=1{flt} ORDER BY id",
            params):
        row = items.get(item_id)
        if row is None:  # bid for an item we have no other events for
            row = items[item_id] = {
                "internal_auction_id": auction_id, "internal_item_id": item_id, "status": "open",
                "final_bid": "", "final_bidder_id": "", "final_bidder_display": "", "opening_bid": "",
                "bid_count": 0, "distinct_bidders": 0, "first_event_utc": ts, "first_bid_utc": "",
                "last_bid_utc": "", "closed_utc": "", "next_item_started_utc": "", "_bidders": set(),
            }
        when = created or ts
        if row["bid_count"] == 0:
            row["opening_bid"], row["first_bid_utc"] = amount, when
        row["bid_count"] += 1
        row["_bidders"].add(bidder)
        row["last_bid_utc"] = when
        if row["final_bid"] == "" or amount >= row["final_bid"]:  # highest accepted bid wins
            row["final_bid"], row["final_bidder_id"], row["final_bidder_display"] = amount, bidder, display

    if args.closing_event:
        marks = ",".join("?" * len(args.closing_event))
        for item_id, ts in db.execute(
                f"SELECT item_id, MIN(ts_utc) FROM ws_events WHERE event IN ({marks}) AND item_id IS NOT NULL "
                "GROUP BY item_id", list(args.closing_event)):
            if item_id in items:
                items[item_id]["closed_utc"] = ts

    for row in items.values():
        row["distinct_bidders"] = len(row.pop("_bidders"))
        if row["closed_utc"]:
            row["status"] = "closed"
        elif row["next_item_started_utc"]:
            row["status"] = "next_item_started"  # inferred: a later item began, so this one is over

    rows = list(items.values())
    if not rows:
        sys.exit("Nothing recorded yet.")
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    with_bids = sum(1 for r in rows if r["bid_count"])
    print(f"wrote {len(rows)} items to {args.out} ({with_bids} with bids, {len(rows) - with_bids} without)")


# ------------------------------------------------------------------------ main

def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    rec = sub.add_parser("record", help="connect to the live feed and log every event")
    rec.add_argument("--request-file", default="negotiate.curl", help="Chrome 'Copy as cURL (bash)' of the portal's negotiate request")
    rec.add_argument("--db", default="iaai_ws.db")
    rec.add_argument("--max-hours", type=float, default=10, help="stop after this long (default 10)")
    rec.add_argument("--seconds", type=float, help="stop after N seconds (quick connection check)")
    rec.add_argument("--send", action="append", default=[], metavar="JSON",
                     help="raw SignalR frame to send right after the handshake (repeatable); only if the page does this")
    rec.add_argument("--closing-event", nargs="+", metavar="EVENT", help="event name(s) that mark a sale closing (log only)")
    rec.set_defaults(func=cmd_record)

    ev = sub.add_parser("events", help="list the event types seen so far, with an example of each")
    ev.add_argument("--db", default="iaai_ws.db")
    ev.set_defaults(func=cmd_events)

    exp = sub.add_parser("export", help="write one row per item with its final bid")
    exp.add_argument("--db", default="iaai_ws.db")
    exp.add_argument("--out", default="final_bids.csv")
    exp.add_argument("--auction", nargs="+", metavar="INTERNAL_AUCTION_ID", help="limit to these auctions")
    exp.add_argument("--closing-event", nargs="+", metavar="EVENT", help="event name(s) that mark a sale closing")
    exp.set_defaults(func=cmd_export)

    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
    args.func(args)


if __name__ == "__main__":
    main()
