"""
Playwright browser integration test verifying Step 3/3 features:
1. RCSB PDB 4-character live metadata resolution (mocked offline hermetic route).
2. ESMFold 3 one-click example FASTA chips (Ubiquitin 76aa, KRAS G12D 169aa, Mpro 306aa).
3. Zero console errors and zero uncaught page errors.
"""

from __future__ import annotations

import json
from typing import Any

import pytest


@pytest.mark.browser
def test_step3_interactive_features(static_site_url: str, browser: Any) -> None:
    console_errors: list[str] = []
    page_errors: list[str] = []

    context = browser.new_context()
    try:
        page = context.new_page()
        page.on(
            "console",
            lambda msg: console_errors.append(f"[{msg.type}] {msg.text}") if msg.type == "error" else None,
        )
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        # Mock external data.rcsb.org API for true offline hermeticity
        def _mock_rcsb_route(route: Any) -> None:
            if "/core/entry/6LU7" in route.request.url:
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(
                        {
                            "rcsb_id": "6LU7",
                            "struct": {
                                "title": "The crystal structure of COVID-19 main protease in complex with an inhibitor N3"
                            },
                            "rcsb_entry_info": {"resolution_combined": [2.16]},
                        }
                    ),
                )
            else:
                route.fulfill(status=404, content_type="application/json", body="{}")

        page.route("https://data.rcsb.org/**", _mock_rcsb_route)
        page.goto(f"{static_site_url}/cockpit.html", wait_until="networkidle")
        page.wait_for_timeout(400)

        # 1. ESMFold Tab: Test 3 FASTA chips
        page.click("#tabBtnEsmfold")
        page.wait_for_timeout(150)

        # Chip 1: Ubiquitin 76aa
        page.click("#chipEsmUbiquitin")
        page.wait_for_timeout(150)
        ubi_text = page.locator("#esmfoldSeqInput").input_value().strip()
        ubi_badge = page.locator("#seqLenBadge").inner_text().strip()
        assert len(ubi_text) == 76
        assert ubi_badge == "76 aa"

        # Chip 2: KRAS G12D 169aa
        page.click("#chipEsmKras")
        page.wait_for_timeout(150)
        kras_text = page.locator("#esmfoldSeqInput").input_value().strip()
        kras_badge = page.locator("#seqLenBadge").inner_text().strip()
        assert len(kras_text) == 169
        assert kras_badge == "169 aa"

        # Chip 3: Mpro 306aa
        page.click("#chipEsmMpro")
        page.wait_for_timeout(150)
        mpro_text = page.locator("#esmfoldSeqInput").input_value().strip()
        mpro_badge = page.locator("#seqLenBadge").inner_text().strip()
        assert len(mpro_text) == 306
        assert mpro_badge == "306 aa"

        # 2. RCSB PDB Tab: Test 4-char PDB input & preview card (offline mocked)
        page.click("#tabBtnRcsb")
        page.wait_for_timeout(150)
        page.fill("#customTargetInput", "6LU7")
        page.wait_for_selector("#rcsbMetadataPreview:not(.hidden)", timeout=5000)
        page.wait_for_function(
            "() => (document.getElementById('rcsbPreviewRes')?.textContent || '').includes('2.16')",
            timeout=5000,
        )

        preview_pdb = page.locator("#rcsbPreviewPdb").inner_text()
        assert "6LU7" in preview_pdb
        assert "2.16" in page.locator("#rcsbPreviewRes").inner_text()
    finally:
        context.close()

    assert not console_errors, f"Encountered console errors: {console_errors}"
    assert not page_errors, f"Encountered page errors: {page_errors}"
