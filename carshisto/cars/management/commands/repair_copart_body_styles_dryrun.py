import csv
import re
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import requests

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from cars.models import Car
from cars.utils import normalize_body_style


VIN_RE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")
YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")

NHTSA_URL = (
    "https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVINValuesBatch/"
)

HEADERS = {
    "User-Agent": "Mozilla/5.0",
}

CSV_FIELDS = [
    "record_ids",
    "record_count",
    "vin",
    "make",
    "description",
    "model_year",
    "current_bstl",
    "proposed_bstl",
    "status",
    "nhtsa_body_class",
    "nhtsa_vehicle_type",
    "nhtsa_cab_type",
    "nhtsa_bed_type",
    "nhtsa_error_code",
    "note",
]


def extract_year(*values):
    for value in values:
        matches = YEAR_RE.findall(str(value or ""))
        for match in matches:
            year = int(match)
            if 1980 <= year <= 2035:
                return year
    return None


def canonical_make(value):
    value = str(value or "").strip().upper()

    if "MERCEDES" in value:
        return "MERCEDES"

    return value


def target_queryset():
    make_filter = (
        Q(mkn__iexact="TOYOTA")
        | Q(mkn__iexact="KIA")
        | Q(mkn__iexact="HYUNDAI")
        | Q(mkn__iexact="GENESIS")
        | Q(mkn__iexact="BMW")
        | Q(mkn__icontains="MERCEDES")
    )

    return Car.objects.filter(
        auction__iexact="Copart",
        bstl__iexact="PICKUP",
        lotSold=False,
    ).filter(make_filter).order_by("-id")


def classify_nhtsa(result):
    body_class = str(result.get("BodyClass") or "").strip()
    vehicle_type = str(result.get("VehicleType") or "").strip()

    candidate = normalize_body_style(body_class)

    if candidate in ("SEDAN", "SUV", "MOTORCYCLE", "PICKUP"):
        return candidate, "NHTSA_BODY_CLASS"

    # Use vehicle type only when Body Class did not provide a usable result.
    vt = vehicle_type.upper()

    if "PASSENGER CAR" in vt:
        return "SEDAN", "NHTSA_VEHICLE_TYPE"

    if "MOTORCYCLE" in vt:
        return "MOTORCYCLE", "NHTSA_VEHICLE_TYPE"

    return "", "INSUFFICIENT_NHTSA_DATA"


class Command(BaseCommand):
    help = (
        "Report-only Copart body-style audit. "
        "Never modifies vehicle records."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit-vins",
            type=int,
            default=0,
            help="Limit this run to N unique VINs; 0 means all.",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=50,
        )
        parser.add_argument(
            "--pause",
            type=float,
            default=1.5,
            help="Seconds between successful NHTSA batches.",
        )
        parser.add_argument(
            "--timeout",
            type=int,
            default=60,
        )
        parser.add_argument(
            "--output",
            type=str,
            default="",
        )

    def handle(self, *args, **options):
        limit = options["limit_vins"]
        batch_size = options["batch_size"]
        pause = options["pause"]
        timeout = options["timeout"]

        if limit < 0:
            raise CommandError("--limit-vins cannot be negative.")

        if not 1 <= batch_size <= 50:
            raise CommandError("--batch-size must be between 1 and 50.")

        if pause < 1:
            raise CommandError("--pause must be at least 1 second.")

        if timeout < 10:
            raise CommandError("--timeout must be at least 10 seconds.")

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

        output = Path(
            options["output"]
            or f"/var/tmp/copart_body_style_dryrun_{stamp}.csv"
        )

        output.parent.mkdir(parents=True, exist_ok=True)

        # Only the six requested makes, unsold Copart records marked PICKUP.
        qs = target_queryset()

        groups = {}
        skipped = []

        total_records = qs.count()

        self.stdout.write(
            f"Eligible records: {total_records:,}"
        )

        rows = qs.values(
            "id",
            "vin",
            "mkn",
            "ld",
            "Year",
            "YearMakeModelSeries",
            "bstl",
        ).iterator(chunk_size=1000)

        for row in rows:
            vin = str(row["vin"] or "").strip().upper()

            record = {
                "id": row["id"],
                "vin": vin,
                "make": row["mkn"] or "",
                "description": row["ld"] or "",
                "year": extract_year(
                    row["Year"],
                    row["YearMakeModelSeries"],
                    row["ld"],
                ),
                "current": row["bstl"] or "",
            }

            if not VIN_RE.fullmatch(vin):
                skipped.append({
                    **record,
                    "status": "INVALID_VIN",
                    "note": "VIN must be 17 valid characters.",
                })
                continue

            group = groups.setdefault(vin, {
                "vin": vin,
                "records": [],
            })

            group["records"].append(record)

        decodable = []
        for vin, group in groups.items():
            records = group["records"]

            years = {r["year"] for r in records if r["year"]}
            makes = {canonical_make(r["make"]) for r in records}

            if len(years) != 1:
                group["skip"] = (
                    "MISSING_YEAR" if not years else "CONFLICTING_YEAR"
                )
                continue

            if len(makes) != 1:
                group["skip"] = "CONFLICTING_MAKE"
                continue

            group["year"] = years.pop()
            group["make"] = makes.pop()
            group["ids"] = [r["id"] for r in records]
            group["descriptions"] = sorted({
                r["description"] for r in records if r["description"]
            })
            group["current"] = sorted({
                r["current"] for r in records
            })

            decodable.append(group)

        # Preserve deterministic order (newest eligible records first).
        decodable.sort(
            key=lambda g: max(g["ids"]),
            reverse=True,
        )

        if limit:
            selected = decodable[:limit]
        else:
            selected = decodable

        self.stdout.write(
            f"Unique valid VINs: {len(groups):,}"
        )
        self.stdout.write(
            f"VINs ready for NHTSA: {len(decodable):,}"
        )
        self.stdout.write(
            f"VINs selected for this run: {len(selected):,}"
        )

        report = list(skipped)

        for group in decodable:
            if group not in selected:
                continue

        # Report groups with unusable year/make without making API calls.
        for vin, group in groups.items():
            if group.get("skip"):
                records = group["records"]
                skipped.append({
                    "id": ",".join(str(r["id"]) for r in records),
                    "vin": vin,
                    "make": records[0]["make"],
                    "description": " | ".join(sorted({
                        r["description"] for r in records
                    })),
                    "current": "PICKUP",
                    "status": group["skip"],
                    "note": "Not sent to NHTSA.",
                })

        report = list(skipped)

        session = requests.Session()
        session.headers.update(HEADERS)

        batches = [
            selected[i:i + batch_size]
            for i in range(0, len(selected), batch_size)
        ]

        for batch_number, batch in enumerate(batches, start=1):
            data = ";".join(
                f"{g['vin']},{g['year']}" for g in batch
            ) + ";"

            response_payload = None
            last_error = ""

            for attempt in range(1, 4):
                response = None
                try:
                    response = session.post(
                        NHTSA_URL,
                        data={
                            "format": "json",
                            "data": data,
                        },
                        timeout=timeout,
                    )
                    response.raise_for_status()
                    response_payload = response.json()
                    break

                except (requests.RequestException, ValueError) as exc:
                    last_error = str(exc)

                    if attempt < 3:
                        self.stderr.write(
                            f"Batch {batch_number}: retry {attempt}/3: "
                            f"{last_error}"
                        )
                        time.sleep(5 * attempt)

                finally:
                    if response is not None:
                        response.close()

            results = (
                response_payload.get("Results", [])
                if isinstance(response_payload, dict)
                else []
            )

            result_map = {
                str(r.get("VIN") or "").strip().upper(): r
                for r in results
                if isinstance(r, dict)
            }

            for group in batch:
                vin = group["vin"]
                result = result_map.get(vin)

                row = {
                    "record_ids": ",".join(map(str, group["ids"])),
                    "record_count": len(group["ids"]),
                    "vin": vin,
                    "make": group["make"],
                    "description": " | ".join(group["descriptions"]),
                    "model_year": group["year"],
                    "current_bstl": "PICKUP",
                    "proposed_bstl": "",
                    "status": "",
                    "nhtsa_body_class": "",
                    "nhtsa_vehicle_type": "",
                    "nhtsa_cab_type": "",
                    "nhtsa_bed_type": "",
                    "nhtsa_error_code": "",
                    "note": "",
                }

                if not response_payload:
                    row["status"] = "REQUEST_FAILED"
                    row["note"] = last_error or "No NHTSA response."

                elif not result:
                    row["status"] = "VIN_NOT_RETURNED"
                    row["note"] = "VIN missing from NHTSA batch response."

                else:
                    error_code = str(result.get("ErrorCode") or "").strip()

                    row["nhtsa_body_class"] = result.get("BodyClass") or ""
                    row["nhtsa_vehicle_type"] = result.get("VehicleType") or ""
                    row["nhtsa_cab_type"] = result.get("CabType") or ""
                    row["nhtsa_bed_type"] = result.get("BedType") or ""
                    row["nhtsa_error_code"] = error_code

                    if error_code and error_code != "0":
                        row["status"] = "NHTSA_DECODE_ERROR"
                        row["note"] = result.get("ErrorText") or error_code
                    else:
                        candidate, reason = classify_nhtsa(result)

                        if candidate == "PICKUP":
                            row["status"] = "KEEP_PICKUP"
                            row["note"] = reason

                        elif candidate in ("SEDAN", "SUV", "MOTORCYCLE"):
                            row["proposed_bstl"] = candidate
                            row["status"] = "PROPOSE_CHANGE"
                            row["note"] = reason

                        else:
                            row["status"] = "UNCLASSIFIED"
                            row["note"] = reason

                report.append(row)

            self.stdout.write(
                f"Batch {batch_number}/{len(batches)} completed "
                f"({min(batch_number * batch_size, len(selected)):,}/"
                f"{len(selected):,} VINs)"
            )

            if batch_number < len(batches):
                time.sleep(pause)

        session.close()

        # Report only. There is deliberately no database update operation.
        with output.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=CSV_FIELDS,
                extrasaction="ignore",
            )
            writer.writeheader()
            writer.writerows(report)

        counts = Counter(row.get("status", "") for row in report)

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS("DRY RUN COMPLETE"))
        self.stdout.write(f"CSV report: {output}")
        self.stdout.write(f"VINs sent to NHTSA: {len(selected):,}")
        self.stdout.write(
            f"Proposed changes: {counts['PROPOSE_CHANGE']:,}"
        )
        self.stdout.write(
            f"Remain pickup: {counts['KEEP_PICKUP']:,}"
        )
        self.stdout.write(
            f"Unclassified: {counts['UNCLASSIFIED']:,}"
        )
        self.stdout.write(
            f"Decode/request errors: "
            f"{counts['NHTSA_DECODE_ERROR'] + counts['REQUEST_FAILED'] + counts['VIN_NOT_RETURNED']:,}"
        )
        self.stdout.write(
            f"Invalid VINs: {counts['INVALID_VIN']:,}"
        )
        self.stdout.write(
            "Database changes: NONE"
        )
