import os
import time
import subprocess
from datetime import timedelta

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "carshisto.settings")

import django
django.setup()

from django.utils import timezone
from cars.models import Car, CarPriceSnapshot

INTERVAL = 5
WINDOW_MINUTES = 5


def service_status(name):
    try:
        p = subprocess.run(
            ["systemctl", "is-active", name],
            capture_output=True,
            text=True
        )
        return p.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def processes(pattern):
    try:
        p = subprocess.run(
            ["pgrep", "-af", pattern],
            capture_output=True,
            text=True
        )
        return [
            x for x in p.stdout.splitlines()
            if x and "auction_monitor.py" not in x
        ]
    except Exception:
        return []


def find_created_field():
    preferred = [
        "created_at",
        "created",
        "date_created",
        "created_date",
        "creation_date",
    ]

    fields = {
        f.name: f
        for f in Car._meta.get_fields()
        if hasattr(f, "get_internal_type")
    }

    for name in preferred:
        if name in fields:
            field = fields[name]
            if field.get_internal_type() in ("DateTimeField", "DateField"):
                return name

    for field in fields.values():
        if (
            field.get_internal_type() == "DateTimeField"
            and getattr(field, "auto_now_add", False)
        ):
            return field.name

    return None


def show_updated(title, queryset, limit=12):
    print(f"\n{title} — COUNT: {queryset.count()}")

    for car in queryset[:limit]:
        print(
            f"  {car.auction:<6} "
            f"id={car.id:<9} "
            f"lot={str(car.lot_number):<12} "
            f"HB={str(car.hb):<10} "
            f"BNP={str(car.bnp):<10} "
            f"SOLD={str(car.lotSold):<5} "
            f"MOD={car.ModifiedDateTime}"
        )


created_field = find_created_field()

while True:
    now = timezone.now()
    since = now - timedelta(minutes=WINDOW_MINUTES)

    os.system("clear")

    print("=" * 110)
    print("AUCTION DATABASE MONITOR")
    print(
        f"Now: {now.strftime('%Y-%m-%d %H:%M:%S %Z')}   "
        f"Activity window: last {WINDOW_MINUTES} minutes   "
        f"Refresh: {INTERVAL}s"
    )
    print("=" * 110)

    # --------------------------------------------------
    # SERVICES / PROCESSES
    # --------------------------------------------------

    print("\nSERVICES / PROCESSES")

    print(
        f"  IAAI updater : "
        f"{service_status('iaai-updater.service')}"
    )

    print(
        f"  Coscrapper  : "
        f"{service_status('coscrapper.service')}"
    )

    copart = processes("manage.py update_copart")
    iaai = processes("manage.py update_iaai_cars")

    print(f"  Copart updater processes: {len(copart)}")
    for p in copart[:2]:
        print("    ", p)

    print(f"  IAAI updater processes  : {len(iaai)}")
    for p in iaai[:2]:
        print("    ", p)

    # --------------------------------------------------
    # DATABASE ACTIVITY
    # --------------------------------------------------

    print("\nDATABASE ACTIVITY")

    for auction in ["Iaai", "Copart"]:
        qs = (
            Car.objects
            .filter(
                auction=auction,
                ModifiedDateTime__gte=since
            )
            .order_by("-ModifiedDateTime")
        )

        print(
            f"  {auction:<6} "
            f"UPDATED last {WINDOW_MINUTES} min: "
            f"{qs.count()}"
        )

    # --------------------------------------------------
    # NEW CARS
    # --------------------------------------------------

    if created_field:
        print(f"\nCREATION FIELD: {created_field}")

        for auction in ["Iaai", "Copart"]:
            qs = (
                Car.objects
                .filter(
                    auction=auction,
                    **{f"{created_field}__gte": since}
                )
                .order_by(f"-{created_field}")
            )

            print(
                f"  {auction:<6} "
                f"CREATED last {WINDOW_MINUTES} min: "
                f"{qs.count()}"
            )
    else:
        print("\nCREATION FIELD: Not detected")

    # --------------------------------------------------
    # PRICE SNAPSHOTS
    # --------------------------------------------------

    snapshots = (
        CarPriceSnapshot.objects
        .filter(recorded_at__gte=since)
        .select_related("car")
        .order_by("-recorded_at")
    )

    print(
        f"\nPRICE SNAPSHOTS last {WINDOW_MINUTES} min: "
        f"{snapshots.count()}"
    )

    for auction in ["Iaai", "Copart"]:
        print(
            f"  {auction:<6}: "
            f"{snapshots.filter(car__auction=auction).count()}"
        )

    # --------------------------------------------------
    # LATEST UPDATED CARS
    # --------------------------------------------------

    for auction in ["Iaai", "Copart"]:
        qs = (
            Car.objects
            .filter(
                auction=auction,
                ModifiedDateTime__gte=since
            )
            .order_by("-ModifiedDateTime")
        )

        show_updated(
            f"LATEST {auction.upper()} UPDATED CARS",
            qs
        )

    # --------------------------------------------------
    # LATEST SNAPSHOTS
    # --------------------------------------------------

    print("\nLATEST PRICE SNAPSHOTS")

    for s in snapshots[:20]:
        print(
            f"  {s.recorded_at} "
            f"{s.car.auction:<6} "
            f"id={s.car_id:<9} "
            f"lot={str(s.car.lot_number):<12} "
            f"CURRENT={str(s.current_bid):<10} "
            f"BUY_NOW={str(s.buy_now):<10} "
            f"SOURCE={s.source}"
        )

    print("\n" + "=" * 110)
    print(
        f"Next refresh in {INTERVAL} seconds... "
        f"Press Ctrl+C to stop."
    )

    time.sleep(INTERVAL)
