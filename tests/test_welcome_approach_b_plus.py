"""Behavioral Playwright regression suite for Approach B+ Welcome Page & Dual-Theme Parity."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    def _chan(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _chan(r) + 0.7152 * _chan(g) + 0.0722 * _chan(b)


def _parse_rgb(css_color: str) -> tuple[int, int, int]:
    nums = [int(x.strip()) for x in css_color.split("(")[1].split(")")[0].split(",")[:3]]
    return nums[0], nums[1], nums[2]


def _contrast_ratio(fg_css: str, bg_css: str) -> float:
    l1 = _relative_luminance(_parse_rgb(fg_css))
    l2 = _relative_luminance(_parse_rgb(bg_css))
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.browser
def test_welcome_approach_b_plus_parity_contrast_flip_tooltips_and_idle_gpu(
    static_site_url: str, browser: Any
) -> None:
    summary = json.loads(
        (REPO_ROOT / "results" / "benchmark_summary.json").read_text(encoding="utf-8")
    )
    headline = summary["benchmark_metadata"]["headline_metric"]
    geomean_expected = f"{headline['geometric_mean_speedup']:.1f}×"
    hours_expected = f"{headline['time_saved_hours_10k']:.1f}h"
    peak_bench = max(summary["benchmarks"], key=lambda b: b["speedup_multiplier"])
    peak_expected = f"{peak_bench['speedup_multiplier']:.1f}×"

    base_url = static_site_url
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    try:
        page = context.new_page()

        console_errors: list[str] = []
        http_404s: list[str] = []
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("response", lambda r: http_404s.append(r.url) if r.status == 404 else None)

        page.goto(f"{base_url}/index.html", wait_until="domcontentloaded")

        # 1. LCP & Zero-WebGL Hero
        h1_opacity = page.eval_on_selector("#hero h1", "el => getComputedStyle(el).opacity")
        assert h1_opacity == "1", f"Expected #hero h1 opacity 1, got {h1_opacity}"
        assert page.locator("#hero canvas").count() == 0, "Hero must contain zero WebGL canvases"

        # Meta color-scheme (source declares "dark light"; theme.js narrows to active polarity)
        index_src = (REPO_ROOT / "index.html").read_text(encoding="utf-8")
        assert 'name="color-scheme" content="dark light"' in index_src
        meta_cs = page.get_attribute('meta[name="color-scheme"]', "content")
        assert meta_cs in {"dark light", "light", "dark"}

        page.wait_for_load_state("networkidle")

        # 2. JSON Hydration & Hero Switcher Tabs + Keyboard Arrow Navigation + FLIP Transform
        assert page.locator("#heroFocalValue").inner_text().strip() == geomean_expected
        page.locator("#tab-hero-peak").click()
        assert page.locator("#heroFocalValue").inner_text().strip() == peak_expected
        assert peak_bench["nim_service"] in page.locator("#heroFocalLabel").inner_text()

        page.locator("#tab-hero-peak").focus()
        page.keyboard.press("ArrowRight")
        assert page.locator("#tab-hero-savings").get_attribute("aria-selected") == "true"
        assert page.locator("#heroFocalValue").inner_text().strip() == hours_expected

        page.keyboard.press("ArrowLeft")
        assert page.locator("#tab-hero-peak").get_attribute("aria-selected") == "true"
        page.locator("#tab-hero-geomean").click()

        ind_transform = page.eval_on_selector("#heroSwitcherIndicator", "el => el.style.transform")
        assert "translate3d(" in ind_transform and "scaleX(" in ind_transform

        # 3. Zero Idle GPU Drain (2000ms idle)
        time.sleep(2.0)
        running_infinite = page.evaluate(
            """() => document.getAnimations()
                .filter(a => a.playState === 'running' && a.effect && a.effect.getTiming().iterations === Infinity)
                .map(a => a.effect.target ? a.effect.target.className : 'unknown')"""
        )
        assert running_infinite == [], f"Found idle infinite animations: {running_infinite}"

        # 4. Zero Card Backdrop-Filter Outside Navbar & Dual-Theme Contrast >= 4.5:1
        card_blurs = page.evaluate(
            """() => ['.hero-instrument-card', '.dumbbell-card', '.studio-preview-card'].map(sel => {
                const el = document.querySelector(sel);
                return el ? getComputedStyle(el).backdropFilter : 'none';
            })"""
        )
        assert all(
            b in ("none", "") for b in card_blurs
        ), f"Cards must not stack backdrop-filter: {card_blurs}"

        for theme in ("dark", "light"):
            page.evaluate(
                """t => {
                    if (t === 'light') document.documentElement.setAttribute('data-theme', 'light');
                    else document.documentElement.removeAttribute('data-theme');
                }""",
                theme,
            )
            page.wait_for_timeout(100)
            for sel in (".btn-hero-primary", ".btn-nav-cockpit"):
                fg, bg = page.eval_on_selector(
                    sel,
                    "el => [getComputedStyle(el).color, getComputedStyle(el).backgroundColor]",
                )
                ratio = _contrast_ratio(fg, bg)
                assert ratio >= 4.5, f"{theme} {sel} contrast {ratio:.2f} < 4.5 ({fg} on {bg})"

            tab_fg, card_bg = page.evaluate(
                """() => [
                    getComputedStyle(document.querySelector('.hero-switcher-tab[aria-selected="true"]')).color,
                    getComputedStyle(document.querySelector('.hero-instrument-card')).backgroundColor
                ]"""
            )
            tab_ratio = _contrast_ratio(tab_fg, card_bg)
            assert tab_ratio >= 4.5, f"{theme} active tab contrast {tab_ratio:.2f} < 4.5"

        # 5. Accessible Dumbbell Tooltip (Focus + Escape) & CLI Live Diff
        page.locator(".dumbbell-row").first.focus()
        assert page.locator(".dumbbell-tooltip.is-visible").count() == 1
        page.keyboard.press("Escape")
        assert page.locator(".dumbbell-tooltip.is-visible").count() == 0

        page.locator('.cli-preset-btn[data-preset="full"]').click()
        assert "ALL_TARGETS" in page.locator("#cli-terminal-code").inner_text()
        assert "--batch-size 64" in page.locator("#cli-terminal-code").inner_text()

        # 6. Desktop (1440x900) & Mobile (390x844) Zero Overflow
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(150)
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0

        # 7. Cockpit color-scheme meta & zero 404s
        cpage = context.new_page()
        cpage.add_init_script("localStorage.setItem('bionemo_guide_seen', 'true');")
        cpage.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        cpage.on("response", lambda r: http_404s.append(r.url) if r.status == 404 else None)
        cpage.goto(f"{base_url}/cockpit.html", wait_until="networkidle")
        cockpit_src = (REPO_ROOT / "cockpit.html").read_text(encoding="utf-8")
        assert 'name="color-scheme" content="dark light"' in cockpit_src
        assert cpage.get_attribute('meta[name="color-scheme"]', "content") in {
            "dark light",
            "light",
            "dark",
        }

        # 8. Reduced Motion Visibility
        page.emulate_media(reduced_motion="reduce")
        page.goto(f"{base_url}/index.html", wait_until="networkidle")
        assert page.eval_on_selector("#hero h1", "el => getComputedStyle(el).opacity") == "1"

        assert console_errors == [], f"Console errors: {console_errors}"
        assert http_404s == [], f"HTTP 404s: {http_404s}"
    finally:
        context.close()
