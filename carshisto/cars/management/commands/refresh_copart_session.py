from django.core.management.base import BaseCommand

from cars.copart.browser import CopartBrowser


class Command(BaseCommand):
    help = (
        "Log into Copart and store the session cookies/user agent so the web "
        "process can refresh lots on demand (see cars/copart/session.py)."
    )

    def handle(self, *args, **options):

        browser = CopartBrowser().login()

        try:
            self.stdout.write(self.style.SUCCESS("Copart session stored"))
        finally:
            browser.close()
