import csv
import json
from pathlib import Path

SOURCE = Path("iaai_item_mapping20261012.json")
OUTPUT = Path("iaai_item_mapping20261012NEW.csv")

with SOURCE.open(encoding="utf-8") as f:
    data = json.load(f)

rows = []

def walk(obj, path=()):
    """Walk nested mapping dictionaries and collect lot records."""
    if isinstance(obj, dict):
        # A mapping record may contain its own item and lot fields.
        lot_keys = ("lot_number", "lotNumber", "ExternalAuctionItemId",
                    "externalAuctionItemId", "lot")
        item_keys = ("internal_item_id", "internalItemId",
                     "InternalAuctionItemId", "item_id")

        lot = next((obj[k] for k in lot_keys
                    if k in obj and obj[k] not in (None, "")), None)

        if lot is not None:
            auction = next(
                (v for v in path if isinstance(v, str) and len(v) == 36),
                ""
            )
            item = next(
                (obj[k] for k in item_keys if k in obj),
                path[-1] if path else ""
            )
            rows.append({
                "auction_id": auction,
                "internal_item_id": item,
                "lot_number": lot,
                "details_json": json.dumps(obj, ensure_ascii=False),
            })
            return

        for key, value in obj.items():
            walk(value, path + (str(key),))

    elif isinstance(obj, list):
        for value in obj:
            walk(value, path)

walk(data)

# Fallback for dictionaries shaped as auction_id -> item_id -> lot_number.
if not rows and isinstance(data, dict):
    for auction_id, items in data.items():
        if not isinstance(items, dict):
            continue
        for item_id, info in items.items():
            lot = None
            if isinstance(info, (str, int)):
                lot = info
            elif isinstance(info, dict):
                for key in ("lot_number", "lotNumber",
                            "ExternalAuctionItemId", "externalAuctionItemId",
                            "lot"):
                    if info.get(key) not in (None, ""):
                        lot = info[key]
                        break
            if lot is not None:
                rows.append({
                    "auction_id": auction_id,
                    "internal_item_id": item_id,
                    "lot_number": lot,
                    "details_json": json.dumps(info, ensure_ascii=False),
                })

# Keep only records with a lot number and remove duplicate mappings.
unique = {}
for row in rows:
    lot = str(row["lot_number"]).strip()
    if lot:
        row["lot_number"] = lot
        key = (row["auction_id"], str(row["internal_item_id"]), lot)
        unique[key] = row

rows = list(unique.values())

with OUTPUT.open("w", newline="", encoding="utf-8-sig") as f:
    writer = csv.DictWriter(
        f,
        fieldnames=[
            "auction_id", "internal_item_id", "lot_number", "details_json"
        ]
    )
    writer.writeheader()
    writer.writerows(rows)

print(f"Auctions at top level: {len(data) if isinstance(data, dict) else 'N/A'}")
print(f"Mapped lot rows exported: {len(rows)}")
print(f"Unique public lot numbers: {len({r['lot_number'] for r in rows})}")
print(f"CSV: {OUTPUT.resolve()}")

if not rows:
    print("WARNING: No lot records detected. Inspect the JSON structure before proceeding.")
