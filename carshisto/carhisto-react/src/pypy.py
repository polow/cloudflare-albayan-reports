#!/usr/bin/env python3
"""
Fetch sitemap XML and extract all <loc> values into a text file (one URL per line).
This script uses a realistic User-Agent and headers and includes retry/backoff,
gzip handling, and fallbacks if XML parsing fails.

Requirements:
    pip install requests lxml beautifulsoup4
"""

import requests
import time
import gzip
import io
import re
import sys
from requests.adapters import HTTPAdapter, Retry

try:
    # Prefer lxml for robust XML parsing
    from lxml import etree as ET
    LXML = True
except Exception:
    import xml.etree.ElementTree as ET
    LXML = False

from bs4 import BeautifulSoup

SITEMAP_URL = "https://www.iaai.com/Xj9rDOVMEi0hc38S/sitemap2.xml"
OUTPUT_FILE = "iaai_urls2.txt"

HEADERS = {
    # Common modern browser UA
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/120.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.google.com/",
    "Connection": "keep-alive",
}

TIMEOUT = 20  # seconds
MAX_RETRIES = 3
BACKOFF_FACTOR = 1.0

def fetch_content(url):
    session = requests.Session()
    retries = Retry(total=MAX_RETRIES, backoff_factor=BACKOFF_FACTOR,
                    status_forcelist=(429, 500, 502, 503, 504),
                    allowed_methods=frozenset(["GET", "POST"]))
    session.mount("https://", HTTPAdapter(max_retries=retries))
    session.mount("http://", HTTPAdapter(max_retries=retries))

    resp = session.get(url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
    resp.raise_for_status()
    return resp

def decompress_if_needed(content_bytes):
    # Detect gzip by magic bytes
    if content_bytes[:2] == b'\x1f\x8b':
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(content_bytes)) as f:
                return f.read()
        except Exception:
            # fallback to original bytes if decompression fails
            return content_bytes
    return content_bytes

def remove_bom_and_invalid_xml_chars(b):
    # Remove UTF-8 BOM if present
    if b.startswith(b'\xef\xbb\xbf'):
        b = b[3:]
    # Remove control characters not allowed in XML (except \t, \n, \r)
    b = re.sub(rb'[\x00-\x08\x0B\x0C\x0E-\x1F]', b'', b)
    return b

def parse_xml_for_locs(xml_bytes):
    # Try parsing as XML and extract <loc> values
    try:
        if LXML:
            root = ET.fromstring(xml_bytes)
            locs = root.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}loc')
            return [el.text.strip() for el in locs if el is not None and el.text]
        else:
            # xml.etree fallback (namespace-aware)
            root = ET.fromstring(xml_bytes)
            ns = {'ns': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
            return [el.text.strip() for el in root.findall('.//ns:loc', ns) if el is not None and el.text]
    except Exception as e:
        # Parsing failed
        return None

def extract_locs_from_html(text):
    # Best-effort fallback: parse HTML and grab <loc> tags or text that looks like URLs
    soup = BeautifulSoup(text, "html.parser")
    loc_tags = soup.find_all('loc')
    urls = [t.get_text().strip() for t in loc_tags if t.get_text().strip()]
    # Also fallback: extract anything that looks like an https? URL
    if not urls:
        urls = re.findall(r'https?://[^\s"<>\']+', text)
    # Deduplicate while preserving order
    seen = set()
    unique = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            unique.append(u)
    return unique

def main():
    print("Fetching:", SITEMAP_URL)
    try:
        resp = fetch_content(SITEMAP_URL)
    except Exception as e:
        print("Failed to fetch sitemap:", e, file=sys.stderr)
        sys.exit(1)

    content_bytes = resp.content
    content_bytes = decompress_if_needed(content_bytes)
    content_bytes = remove_bom_and_invalid_xml_chars(content_bytes)

    # Try strict XML parsing
    urls = parse_xml_for_locs(content_bytes)
    if urls is None:
        print("XML parsing failed — trying fallback extraction from response body.")
        # Try fallback: parse as text (HTML) with BeautifulSoup
        try:
            text = content_bytes.decode(resp.encoding or 'utf-8', errors='replace')
        except Exception:
            text = content_bytes.decode('utf-8', errors='replace')
        urls = extract_locs_from_html(text)

        if not urls:
            # Save sample to debug file and exit
            with open("sitemap_sample.html", "w", encoding="utf-8") as f:
                f.write(text[:20000])
            print("No URLs found in fallback. Saved a sample to sitemap_sample.html for inspection.", file=sys.stderr)
            sys.exit(1)

    # Optional: filter to only vehicle detail pages (uncomment if desired)
    # urls = [u for u in urls if '/vehicledetail/' in u]

    # Deduplicate while preserving order
    seen = set()
    unique_urls = []
    for u in urls:
        if u and u not in seen:
            seen.add(u)
            unique_urls.append(u)

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        for u in unique_urls:
            f.write(u + "\n")

    print(f"✅ Extracted {len(unique_urls)} URLs and saved to {OUTPUT_FILE}")

if __name__ == "__main__":
    main()
