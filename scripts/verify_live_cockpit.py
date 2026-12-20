#!/usr/bin/env python3
"""
Live Playwright Verification against GitHub Pages Deployment.
Default target: https://jorwalzzz.github.io/jorwal-labs/bionemo/cockpit.html
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

DEFAULT_LIVE_URL = "https://jorwalzzz.github.io/jorwal-labs/bionemo/cockpit.html"
LOCAL_COCKPIT = Path(__file__).resolve().parent.parent / "cockpit.html"


def validate_https_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError(f"Only https:// URLs with a valid host are permitted, got: {url!r}")
    return url


def get_expected_cache_buster() -> str:
    """Parse canonical ?v=<token> cache-buster tag from local cockpit.html."""
    if LOCAL_COCKPIT.is_file():
        match = re.search(r"\?v=([A-Za-z0-9._-]+)", LOCAL_COCKPIT.read_text(encoding="utf-8"))
        if match:
            return match.group(1)
    return ""


def verify_live(live_url: str) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        print(
            "Playwright is not installed. Run:\n"
            "  pip install playwright && playwright install chromium",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    results: dict[str, bool] = {}
    expected_v = get_expected_cache_buster()

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page()

                console_errors: list[str] = []
                page_errors: list[str] = []
                page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                print(f"Navigating to {live_url}...")
                resp = page.goto(live_url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(1200)

                # 1. HTTP 200 & Asset Version Tag
                status = resp.status if resp else 0
                html = page.content()
                has_v = (
                    (f"?v={expected_v}" in html)
                    if expected_v
                    else bool(re.search(r"\?v=[A-Za-z0-9._-]+", html))
                )
                results["HTTP_200"] = status == 200
                results["ASSET_VERSION_TAG"] = has_v
                print(f"HTTP Status: {status}, Version Tag (?v={expected_v or 'any'}) present: {has_v}")

                # 2. Initial KPI cards render '—' and empty state visible
                kpi_aff = page.locator("#kpiAffinity").inner_text().strip()
                kpi_qed = page.locator("#kpiQed").inner_text().strip()
                kpi_sc = page.locator("#kpiScreened").inner_text().strip()
                kpi_par = page.locator("#kpiPareto").inner_text().strip()

                kpi_clean = kpi_aff == "—" and kpi_qed == "—" and kpi_sc == "—" and kpi_par == "—"
                results["CLEAN_IDLE_KPIS"] = kpi_clean
                print(f"KPIs idle: aff={kpi_aff}, qed={kpi_qed}, screened={kpi_sc}, pareto={kpi_par} -> {kpi_clean}")

                # 3. Offline demo provenance banner visible
                prov_text = page.locator("#provenanceBadge").inner_text()
                has_prov = "OFFLINE DEMO" in prov_text and "SIMULATION" in prov_text
                results["PROVENANCE_BANNER"] = has_prov
                print(f"Provenance banner: '{prov_text}' -> {has_prov}")

                # 4. Zero console/page errors on load
                results["ZERO_CONSOLE_ERRORS_LOAD"] = len(console_errors) == 0 and len(page_errors) == 0
                print(f"Console errors on load: {console_errors} | Page errors: {page_errors}")

                # 5. Static mode pill visible and Sign In button hidden on remote origin
                static_pill = page.locator("#staticDemoPill")
                auth_hud = page.locator("#authHudContainer")
                is_static_pill_visible = static_pill.is_visible()
                is_auth_hud_hidden = not auth_hud.is_visible()
                results["STATIC_HEADER_UX"] = is_static_pill_visible and is_auth_hud_hidden
                print(f"Static pill visible: {is_static_pill_visible}, Auth HUD hidden: {is_auth_hud_hidden}")

                # 6. Select BRAF V600E (4MNE) and run discovery
                print("Selecting 4MNE...")
                page.select_option("#targetSelect", "4MNE")
                page.wait_for_timeout(300)

                target_res = page.locator("#targetRes").inner_text().strip()
                print(f"4MNE Resolution displayed: {target_res}")
                results["4MNE_RESOLUTION_285"] = "2.85" in target_res

                page.click("#runBtn")
                page.wait_for_selector("#runBtn:not([disabled])", timeout=20000)
                page.wait_for_timeout(500)

                # 7. Verify leads generated for 4MNE (BRAF-specific, zero MRTX1133)
                leads_text = page.locator("#leadsContainer").inner_text()
                log_text = page.locator("#agentLog").inner_text()
                full_text = f"{leads_text}\n{log_text}"

                has_vemurafenib = "VEMURAFENIB-SIM-01" in leads_text
                has_simulated_badge = "SIMULATED" in leads_text or "Illustrative" in leads_text
                has_no_kras_leak = ("MRTX1133" not in full_text) and ("Thr790" not in full_text)

                results["BRAF_LEADS_GENERATED"] = has_vemurafenib and has_simulated_badge
                results["ZERO_KRAS_LEAK"] = has_no_kras_leak
                print(
                    f"Vemurafenib lead generated: {has_vemurafenib}, "
                    f"Simulated badge: {has_simulated_badge}, Zero KRAS leak: {has_no_kras_leak}"
                )

                # Final check on console/page errors after run
                results["ZERO_CONSOLE_ERRORS_FINAL"] = len(console_errors) == 0 and len(page_errors) == 0
                print(f"Total console errors: {console_errors} | Total page errors: {page_errors}")
            finally:
                browser.close()
    except Exception as exc:
        print(f"[ERROR] Live cockpit Playwright verification failed: {exc}", file=sys.stderr)
        return 1

    print("\n--- FINAL TEST RESULTS ---")
    all_passed = True
    for k, v in results.items():
        status_str = "PASS" if v else "FAIL"
        print(f"{k}: {status_str}")
        if not v:
            all_passed = False

    if not all_passed:
        return 1
    print("\nALL LIVE CHECKS PASSED!")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify live GitHub Pages BioNeMo Cockpit via Playwright.")
    ap.add_argument(
        "--url",
        default=DEFAULT_LIVE_URL,
        help=f"Live cockpit HTTPS URL (default: {DEFAULT_LIVE_URL})",
    )
    args = ap.parse_args(argv)
    try:
        live_url = validate_https_url(args.url)
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2
    return verify_live(live_url)


if __name__ == "__main__":
    sys.exit(main())
