import csv

from django.core.management.base import BaseCommand
from cars.models import Car


class Command(BaseCommand):
    help = "Export masked Copart VINs"

    def handle(self, *args, **options):

        filename = "masked_vins.csv"

        cars = (
            Car.objects
            .filter(
                auction="Copart",
                vin__endswith="******",
            )
            .order_by("id")
        )

        with open(filename, "w", newline="", encoding="utf-8") as f:

            writer = csv.writer(f)

            writer.writerow([
                "id",
                "lot_number",
                "vin",
            ])

            count = 0

            for car in cars:

                writer.writerow([
                    car.id,
                    car.lot_number,
                    car.vin,
                ])

                count += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Exported {count:,} cars to {filename}"
            )
        )