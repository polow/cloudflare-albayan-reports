from pathlib import Path
import requests


COOKIE_FILE = (
    Path(__file__).resolve().parent
    / "storage"
    / "copart_cookie.txt"
)


class ImpervaChallenge(Exception):
    """Raised when Copart returns an Imperva HTML page instead of JSON."""
    pass


class CopartAPI:

    BASE_URL = "https://www.copart.com"

    def __init__(self):
        self.session = requests.Session()

        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/149.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json",
            "Accept-Language": "en-US,en;q=0.9",
            "X-Requested-With": "XMLHttpRequest",
        })

        self._load_cookies()

    def _load_cookies(self):
        """
        Load cookies from copart_cookie.txt into the session.
        File format:

        name=value; name2=value2; ...
        """
        if not COOKIE_FILE.exists():
            raise FileNotFoundError(
                f"Cookie file not found: {COOKIE_FILE}"
            )

        cookie_string = COOKIE_FILE.read_text().strip()

        if not cookie_string:
            raise ValueError("Cookie file is empty.")

        for item in cookie_string.split(";"):
            item = item.strip()

            if "=" not in item:
                continue

            name, value = item.split("=", 1)

            self.session.cookies.set(
                name.strip(),
                value.strip(),
                domain=".copart.com",
                path="/",
            )

    def get_lot_details(self, lot_number):

        url = (
            f"{self.BASE_URL}/public/data/lotdetails/solr/{lot_number}"
        )

        headers = {
            "Referer": f"https://www.copart.com/lot/{lot_number}",
        }

        response = self.session.get(
            url,
            headers=headers,
            timeout=30,
        )

        content_type = response.headers.get(
            "Content-Type",
            "",
        )

        print("=" * 80)
        print(response.status_code)
        print(content_type)
        print(response.url)
        print("=" * 80)

        if "application/json" in content_type:

            data = response.json()

            if data.get("returnCode") != 1:
                raise Exception(
                    data.get(
                        "returnCodeDesc",
                        "Unknown Copart API error",
                    )
                )

            return data

        with open(
            "/tmp/copart_block.html",
            "w",
            encoding="utf-8",
        ) as f:
            f.write(response.text)

        raise ImpervaChallenge(
            "Copart returned HTML instead of JSON."
        )