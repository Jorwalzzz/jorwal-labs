"""Playwright motion, LCP, and reduced-motion verification for index.html."""

from __future__ import annotations

import time
from typing import Any

import pytest


@pytest.mark.browser
def test_welcome_motion_lcp_idle_and_reduced_motion(
    static_site_url: str, browser: Any
) -> None:
    base_url = f"{static_site_url}/index.html"
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    try:
        page = context.new_page()
        console_errors: list[str] = []
        page.on(
            "console",
            lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
        )

        page.goto(base_url, wait_until="domcontentloaded")
        h1_opacity = page.eval_on_selector("#hero h1", "el => getComputedStyle(el).opacity")
        assert h1_opacity == "1", f"Hero H1 must be immediately visible for LCP, got {h1_opacity}"

        page.wait_for_load_state("networkidle")
        time.sleep(2.0)

        running_infinite = page.evaluate(
            """() => {
                return document.getAnimations()
                    .filter(a => a.playState === 'running' && a.effect && a.effect.getTiming().iterations === Infinity)
                    .map(a => a.effect.target ? a.effect.target.className : 'unknown');
            }"""
        )
        assert (
            running_infinite == []
        ), f"Expected zero idle infinite animations at y=0, found {running_infinite}"

        # Synchronous Quick Start tab switch check
        before_txt = page.locator("#cli-terminal-code").inner_text()
        page.locator('.cli-preset-btn[data-preset="kras"]').click()
        after_txt = page.locator("#cli-terminal-code").inner_text()
        assert (
            after_txt != before_txt and "--poses 10" in after_txt
        ), "Quick Start tab click did not update #cli-terminal-code synchronously"

        # Reduced motion check
        page.emulate_media(reduced_motion="reduce")
        page.goto(base_url, wait_until="networkidle")
        reduced_h1 = page.eval_on_selector("#hero h1", "el => getComputedStyle(el).opacity")
        assert reduced_h1 == "1"
        assert console_errors == [], f"Console errors: {console_errors}"
    finally:
        context.close()
