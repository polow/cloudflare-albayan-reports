import asyncio
import json
import sys

import websockets

RS = "\x1e"


async def main():
    if len(sys.argv) != 2:
        print("Usage:")
        print("  python iaai_ws_test.py 'WSS_URL'")
        sys.exit(1)

    url = sys.argv[1]

    print("Connecting...")

    async with websockets.connect(
        url,
        origin="https://portal.auctionnow.iaai.com",
        open_timeout=30,
        ping_interval=20,
        max_size=None,
    ) as ws:

        print("Connected")

        # SignalR handshake
        await ws.send(
            json.dumps({
                "protocol": "json",
                "version": 1,
            }) + RS
        )

        # Join the auction
        await ws.send(
            json.dumps({
                "arguments": [
                    {
                        "CorrelationId": "python-test",
                        "AuctionId": "5549503b-3fd2-481e-bc73-c450c02f567f",
                    },
                    False,
                    False,
                    None,
                ],
                "invocationId": "1",
                "target": "JoinAuction",
                "type": 1,
            }) + RS
        )

        print("JoinAuction sent")

        async for raw in ws:

            for frame in raw.split(RS):
                if not frame:
                    continue

                try:
                    msg = json.loads(frame)
                except json.JSONDecodeError:
                    print("Non-JSON frame:", repr(frame))
                    continue

                msg_type = msg.get("type")

                if msg_type == 6:
                    print("PING")

                elif msg_type == 1:
                    target = msg.get("target")
                    args = msg.get("arguments", [])

                    print("\nTARGET:", target)

                    if target == "HandleEvent" and len(args) >= 2:
                        event_name = args[0]
                        event = args[1] or {}

                        print("EVENT:", event_name)
                        print(
                            "ITEM:",
                            event.get("InternalAuctionItemId")
                        )
                        print("AMOUNT:", event.get("Amount"))
                        print("ORDER:", event.get("Order"))
                        print("WHEN:", event.get("When"))

                    else:
                        print(json.dumps(msg, indent=2))

                else:
                    print(json.dumps(msg, indent=2))


if __name__ == "__main__":
    asyncio.run(main())