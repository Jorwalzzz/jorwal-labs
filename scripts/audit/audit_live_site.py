#!/usr/bin/env python3
"""
Live GitHub Pages Deployment Verification for bionemo-nim-benchmark (jorwal).

Validates the deployed HTTPS site (`index.html` and `cockpit.html`) by parsing
all `<script src>`, `<link rel="stylesheet" href>`, `<img src>`, and `<a href>`
references via Python's `html.parser.HTMLParser`, verifying HTTPS-only URLs and
HTTP 2xx/3xx asset availability, and returning a non-zero exit code on failure.
"""

from __future__ import annotations

import argparse
import sys
import urllib.error
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

DEFAULT_BASE_URL = "https://jorwalzzz.github.io/jorwal-labs/bionemo/"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) bionemo-live-audit/2.3.0"}
SKIP_SCHEMES: frozenset[str] = frozenset({"mailto", "tel", "javascript", "data", "blob"})


class LiveAssetParser(HTMLParser):
    """Extract scripts, stylesheets, images, and anchor links in any attribute order."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.scripts: set[str] = set()
        self.stylesheets: set[str] = set()
        self.images: set[str] = set()
        self.anchors: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v.strip() if v is not None else "") for k, v in attrs}
        if tag == "script" and attr_map.get("src"):
            self.scripts.add(attr_map["src"])
        elif tag == "link":
            rel_tokens = set(attr_map.get("rel", "").lower().split())
            if "stylesheet" in rel_tokens and attr_map.get("href"):
                self.stylesheets.add(attr_map["href"])
        elif tag == "img" and attr_map.get("src"):
            self.images.add(attr_map["src"])
        elif tag == "a" and attr_map.get("href"):
            self.anchors.add(attr_map["href"])


def validate_https_url(url: str) -> str:
    """Enforce strictly `https://` scheme with a valid network location."""
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError(f"Only https:// URLs with a valid host are permitted, got: {url!r}")
    return url


def fetch_url(url: str, timeout: int = 12) -> tuple[int, bytes, str]:
    """Fetch an HTTPS URL and return `(status_code, body_bytes, error_message)`."""
    try:
        validated = validate_https_url(url)
    except ValueError as exc:
        return 0, b"", str(exc)

    req = urllib.request.Request(validated, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
            return int(resp.status), resp.read(), ""
    except urllib.error.HTTPError as exc:
        return int(exc.code), b"", f"HTTP {exc.code}: {exc.reason}"
    except Exception as exc:
        return 0, b"", str(exc)


def audit_page(page_url: str, *, same_host_only: bool = True) -> list[str]:
    """Fetch a live HTML entrypoint and verify all referenced scripts, CSS, images, and links."""
    failures: list[str] = []
    status, html_bytes, err = fetch_url(page_url)
    print(f"ENTRY URL: {page_url} -> status={status} size={len(html_bytes)}B")
    if status < 200 or status >= 400 or not html_bytes:
        failures.append(f"Failed to load {page_url}: status={status} err={err}")
        return failures

    html_text = html_bytes.decode("utf-8", errors="replace")
    parser = LiveAssetParser()
    parser.feed(html_text)
    parser.close()

    base_host = urlparse(page_url).netloc.lower()

    def _check_group(label: str, refs: set[str], *, check_external: bool) -> None:
        print(f"\n--- CHECKING {label} ({page_url}) ---")
        for ref in sorted(refs):
            if not ref or ref.startswith("#"):
                continue
            parsed_ref = urlparse(ref)
            if parsed_ref.scheme.lower() in SKIP_SCHEMES:
                continue
            full_url = urljoin(page_url, ref)
            parsed_full = urlparse(full_url)
            if parsed_full.scheme.lower() != "https":
                failures.append(f"[{label}] Non-HTTPS URL on {page_url}: {ref} -> {full_url}")
                print(f"  [FAIL] {ref} -> non-HTTPS scheme ({parsed_full.scheme})")
                continue
            if same_host_only and not check_external and parsed_full.netloc.lower() != base_host:
                print(f"  [SKIP external] {ref}")
                continue
            st, body, req_err = fetch_url(full_url)
            if st < 200 or st >= 400:
                failures.append(f"[{label}] {ref} ({full_url}) -> status={st} err={req_err}")
                print(f"  [FAIL] {ref} -> {st} ({req_err})")
            else:
                print(f"  [PASS] {ref} -> {st} ({len(body)}B)")

    _check_group("SCRIPTS", parser.scripts, check_external=True)
    _check_group("STYLESHEETS", parser.stylesheets, check_external=True)
    _check_group("IMAGES", parser.images, check_external=False)
    _check_group("INTERNAL LINKS", parser.anchors, check_external=False)
    return failures


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify live HTTPS GitHub Pages deployment assets.")
    ap.add_argument(
        "url",
        nargs="?",
        default=DEFAULT_BASE_URL,
        help=f"Target HTTPS deployment URL (default: {DEFAULT_BASE_URL})",
    )
    args = ap.parse_args(argv)

    try:
        base_url = validate_https_url(args.url)
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    pages = [base_url]
    if not base_url.rstrip("/").endswith(".html"):
        normalized = base_url if base_url.endswith("/") else base_url + "/"
        pages.append(urljoin(normalized, "cockpit.html"))

    all_failures: list[str] = []
    for page_url in pages:
        all_failures.extend(audit_page(page_url))

    print("\n" + "=" * 72)
    if all_failures:
        print(f"LIVE SITE AUDIT FAILED ({len(all_failures)} failure(s)):")
        for msg in all_failures:
            print(f"  - {msg}")
        return 1

    print("[PASS] All live HTTPS pages and assets returned HTTP 2xx/3xx.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
