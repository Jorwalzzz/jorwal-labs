#!/usr/bin/env python3
"""
Multi-Viewport, Theme, Contrast & Console Verification Script for bionemo-nim-benchmark.

Stages the allowlisted `_site/` directory via `scripts/stage_public_site.py`,
serves `_site/` over an ephemeral local HTTP server so `/bionemo/index.html` and
`/bionemo/cockpit.html` run under the real GitHub Pages subpath, uses a fresh
`BrowserContext` per `(viewport, page, theme)`, verifies `prefers-color-scheme`
and real `#themeToggleBtn` click toggling, checks HTTP status `< 400`, zero
console/page errors, zero horizontal overflow, visible NVIDIA Trademark & AGPLv3
notices, computed WCAG 2.2 AA contrast ratios, and saves screenshots into
`audit/screenshots/`.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import importlib.util
import socketserver
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlparse

if TYPE_CHECKING:
    from playwright.sync_api import Page

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

ThemeMode = Literal["dark", "light"]


@dataclass
class ViewportSpec:
    name: str
    width: int
    height: int
    is_mobile: bool
    device_scale_factor: int = 2


@dataclass
class PageAuditResult:
    page_name: str
    viewport: str
    theme: ThemeMode
    screenshot_path: Path
    http_status: int = 0
    overflow_px: int = 0
    theme_toggle_ok: bool = False
    notices_visible_ok: bool = False
    contrast_failures: list[str] = field(default_factory=list)
    http_errors: list[str] = field(default_factory=list)
    console_errors: list[str] = field(default_factory=list)
    page_errors: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return (
            0 < self.http_status < 400
            and self.overflow_px <= 0
            and self.theme_toggle_ok
            and self.notices_visible_ok
            and not self.contrast_failures
            and not self.http_errors
            and not self.console_errors
            and not self.page_errors
        )


class QuietHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
    """Serves static files without spamming stdout with every 200 OK asset request."""

    def log_message(self, format: str, *args: object) -> None:
        return


class _ThreadingServer(socketserver.ThreadingTCPServer):
    request_queue_size = 128
    daemon_threads = True
    allow_reuse_address = True


class ThreadedStaticServer:
    """Context-managed ephemeral HTTP server bound to 127.0.0.1 on an OS-assigned port."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir
        handler = functools.partial(QuietHTTPRequestHandler, directory=str(root_dir))
        self._httpd = _ThreadingServer(("127.0.0.1", 0), handler)
        self.port: int = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self) -> ThreadedStaticServer:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=3.0)


def _stage_site(repo_root: Path) -> Path:
    """Build and verify the clean allowlisted `_site/` directory using `scripts/stage_public_site.py`."""
    stage_script = repo_root / "scripts" / "stage_public_site.py"
    spec = importlib.util.spec_from_file_location("stage_public_site", stage_script)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load staging script: {stage_script}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    site_dir = repo_root / "_site"
    mod.stage_public_site(repo_root=repo_root, site_dir=site_dir)
    violations = mod.verify_staged_site(site_dir)
    if violations:
        raise RuntimeError(f"Staged _site/ failed allowlist verification: {violations}")
    return site_dir


def _read_active_theme(page: Page) -> str:
    return str(
        page.evaluate(
            """() => {
                const html = document.documentElement;
                if (html.getAttribute('data-theme') === 'light' || html.classList.contains('light')) {
                    return 'light';
                }
                return 'dark';
            }"""
        )
    )


def verify_real_theme_toggle_and_settle(page: Page, expected_theme: ThemeMode) -> bool:
    """Verify initial theme (honoring data-default-theme) and real #themeToggleBtn toggling."""
    default_attr = str(
        page.evaluate("() => document.documentElement.getAttribute('data-default-theme') || ''")
    )
    expected_initial = default_attr if default_attr in ("light", "dark") else expected_theme
    initial = _read_active_theme(page)
    if initial != expected_initial:
        return False

    toggle_sel = "#themeToggleBtn" if page.locator("#themeToggleBtn").count() > 0 else "#theme-toggle"
    toggle_loc = page.locator(toggle_sel)
    if toggle_loc.count() == 0:
        return False

    # Click once -> must flip to opposite theme (allow 280ms View Transition cross-fade)
    toggle_loc.first.click()
    page.wait_for_timeout(420)
    flipped = _read_active_theme(page)
    expected_opposite = "light" if expected_initial == "dark" else "dark"
    if flipped != expected_opposite:
        return False

    # Click again -> must return to expected_initial
    toggle_loc.first.click()
    page.wait_for_timeout(420)
    restored = _read_active_theme(page)
    if restored != expected_initial:
        return False

    # Ensure the audited screenshot & WCAG contrast check runs in `expected_theme`
    if _read_active_theme(page) != expected_theme:
        toggle_loc.first.click()
        page.wait_for_timeout(420)
        if _read_active_theme(page) != expected_theme:
            return False

    # Scroll through page to trigger IntersectionObserver reveals and allow CSS transitions to settle
    page.evaluate(
        """async () => {
            const totalHeight = document.documentElement.scrollHeight;
            const step = Math.max(window.innerHeight, 400);
            for (let y = 0; y <= totalHeight; y += step) {
                window.scrollTo(0, y);
                await new Promise((r) => setTimeout(r, 50));
            }
            window.scrollTo(0, 0);
        }"""
    )
    page.wait_for_timeout(450)
    return True


def verify_visible_legal_notices(page: Page) -> bool:
    """Verify NVIDIA Trademark & Non-Affiliation Notice and AGPLv3 license link are visible."""
    return bool(
        page.evaluate(
            """() => {
                const isVisible = (el) => {
                    if (!el) return false;
                    const st = getComputedStyle(el);
                    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                };
                const footer = document.querySelector('footer');
                if (!isVisible(footer)) return false;
                const txt = (footer.innerText || '').replace(/\\s+/g, ' ');
                const hasNvidia = txt.includes('NVIDIA Trademark') &&
                    txt.includes('not sponsored, endorsed, certified, or affiliated with NVIDIA Corporation');
                const agplLink = Array.from(footer.querySelectorAll('a')).find(
                    (a) => /agpl/i.test(a.innerText || '') && /jorwal-labs/i.test(a.getAttribute('href') || '') && isVisible(a)
                );
                return Boolean(hasNvidia && agplLink);
            }"""
        )
    )


def measure_computed_wcag_contrast(page: Page) -> list[str]:
    """Compute real rendered WCAG 2.2 AA contrast ratios across key visible text elements."""
    failures = page.evaluate(
        """() => {
            const parseRgba = (str) => {
                const m = String(str || '').match(/rgba?\\(([^)]+)\\)/i);
                if (!m) return null;
                const parts = m[1].split(',').map((s) => parseFloat(s.trim()));
                if (parts.length < 3 || parts.some(Number.isNaN)) return null;
                return [parts[0], parts[1], parts[2], parts.length > 3 && !Number.isNaN(parts[3]) ? parts[3] : 1];
            };
            const blend = (fg, bg) => {
                const a = fg[3];
                return [
                    fg[0] * a + bg[0] * (1 - a),
                    fg[1] * a + bg[1] * (1 - a),
                    fg[2] * a + bg[2] * (1 - a),
                    1,
                ];
            };
            const lum = (rgb) => {
                const ch = (v) => {
                    const s = v / 255;
                    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
                };
                return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2]);
            };
            const contrast = (c1, c2) => {
                const l1 = lum(c1), l2 = lum(c2);
                return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
            };
            const isLightTheme = document.documentElement.getAttribute('data-theme') === 'light' ||
                document.documentElement.classList.contains('light');
            const rootFallback = isLightTheme ? [248, 250, 252, 1] : [9, 11, 14, 1];
            const effectiveBg = (el) => {
                const layers = [];
                let cur = el;
                while (cur && cur.nodeType === 1) {
                    const bg = parseRgba(getComputedStyle(cur).backgroundColor);
                    if (bg && bg[3] > 0) layers.push(bg);
                    cur = cur.parentElement;
                }
                let out = rootFallback;
                for (let i = layers.length - 1; i >= 0; i--) {
                    out = blend(layers[i], out);
                }
                return out;
            };

            const selectors = [
                'h1', 'h2', 'footer', 'footer a', '.nav-link',
                '.badge-measured', '.badge-illustrative', '.btn-ghost',
            ];
            const issues = [];
            for (const sel of selectors) {
                const els = Array.from(document.querySelectorAll(sel)).slice(0, 5);
                for (const el of els) {
                    const st = getComputedStyle(el);
                    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) continue;
                    const rect = el.getBoundingClientRect();
                    if (rect.width === 0 || rect.height === 0) continue;
                    if (!(el.innerText || '').trim()) continue;
                    const fgRaw = parseRgba(st.color);
                    if (!fgRaw) continue;
                    const bg = effectiveBg(el);
                    const fg = fgRaw[3] < 1 ? blend(fgRaw, bg) : fgRaw;
                    const ratio = contrast(fg, bg);
                    const fontSize = parseFloat(st.fontSize) || 16;
                    const fontWeight = parseInt(st.fontWeight, 10) || 400;
                    const isLarge = fontSize >= 24 || (fontSize >= 18.66 && fontWeight >= 700);
                    const minReq = isLarge ? 3.0 : 4.5;
                    if (ratio < minReq) {
                        issues.push(`${sel} ("${(el.innerText || '').trim().slice(0, 28)}"): ${ratio.toFixed(2)}:1 < ${minReq}:1`);
                    }
                }
            }
            return issues;
        }"""
    )
    return list(failures)


def measure_horizontal_overflow(page: Page) -> int:
    """Return max horizontal overflow in pixels (0 means zero horizontal clipping/scroll)."""
    return int(
        page.evaluate(
            """() => {
                const docWidth = document.documentElement.scrollWidth;
                const bodyWidth = document.body ? document.body.scrollWidth : 0;
                const viewportWidth = window.innerWidth;
                return Math.max(0, docWidth - viewportWidth, bodyWidth - viewportWidth);
            }"""
        )
    )


def run_audit(repo_root: Path, *, stage: bool = True) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        print(
            "Playwright is not installed. Run:\n"
            "  pip install playwright && playwright install chromium",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    site_dir = _stage_site(repo_root) if stage else (repo_root / "_site")
    bionemo_dir = site_dir / "bionemo"
    pages_to_test = [p for p in ("index.html", "cockpit.html") if (bionemo_dir / p).exists()]
    if not pages_to_test:
        print(f"[ERROR] Neither index.html nor cockpit.html found in {bionemo_dir}")
        return 1

    viewports = [
        ViewportSpec(name="desktop_1440x900", width=1440, height=900, is_mobile=False),
        ViewportSpec(name="mobile_390x844", width=390, height=844, is_mobile=True),
    ]
    themes: tuple[ThemeMode, ...] = ("dark", "light")

    screenshot_dir = repo_root / "audit" / "screenshots"
    screenshot_dir.mkdir(parents=True, exist_ok=True)

    results: list[PageAuditResult] = []
    start_ts = time.perf_counter()

    with ThreadedStaticServer(site_dir) as server, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            server_host = urlparse(server.base_url).netloc
            for vp in viewports:
                for page_file in pages_to_test:
                    for theme in themes:
                        context = browser.new_context(
                            viewport={"width": vp.width, "height": vp.height},
                            is_mobile=vp.is_mobile,
                            has_touch=vp.is_mobile,
                            device_scale_factor=vp.device_scale_factor,
                            color_scheme=theme,
                        )
                        try:
                            page = context.new_page()
                            console_errors: list[str] = []
                            page_errors: list[str] = []
                            http_errors: list[str] = []

                            page.on(
                                "console",
                                lambda msg, errs=console_errors: (
                                    errs.append(msg.text) if msg.type == "error" else None
                                ),
                            )
                            page.on(
                                "pageerror",
                                lambda err, errs=page_errors: errs.append(str(err)),
                            )
                            page.on(
                                "response",
                                lambda resp, errs=http_errors, host=server_host: (
                                    errs.append(f"{resp.status} {resp.url}")
                                    if urlparse(resp.url).netloc == host and resp.status >= 400
                                    else None
                                ),
                            )

                            url = f"{server.base_url}/bionemo/{page_file}"
                            response = page.goto(url, wait_until="domcontentloaded", timeout=20000)
                            http_status = response.status if response is not None else 0
                            page.wait_for_timeout(600)

                            toggle_ok = verify_real_theme_toggle_and_settle(page, theme)
                            notices_ok = verify_visible_legal_notices(page)
                            contrast_failures = measure_computed_wcag_contrast(page)
                            overflow_px = measure_horizontal_overflow(page)

                            stem = Path(page_file).stem
                            shot_path = screenshot_dir / f"{stem}__{vp.name}__{theme}.png"
                            page.screenshot(path=str(shot_path), full_page=True)

                            results.append(
                                PageAuditResult(
                                    page_name=page_file,
                                    viewport=vp.name,
                                    theme=theme,
                                    screenshot_path=shot_path,
                                    http_status=http_status,
                                    overflow_px=overflow_px,
                                    theme_toggle_ok=toggle_ok,
                                    notices_visible_ok=notices_ok,
                                    contrast_failures=contrast_failures,
                                    http_errors=http_errors,
                                    console_errors=console_errors,
                                    page_errors=page_errors,
                                )
                            )
                            page.close()
                        finally:
                            context.close()
        finally:
            browser.close()

    elapsed = time.perf_counter() - start_ts
    failures = [r for r in results if not r.passed]

    print("=" * 96)
    print(f"PLAYWRIGHT VIEWPORT, SUBPATH & THEME AUDIT ({elapsed:.2f}s) | Screenshots -> {screenshot_dir}")
    print("=" * 96)
    for res in results:
        status = "PASS" if res.passed else "FAIL"
        rel_shot = res.screenshot_path.relative_to(repo_root)
        print(
            f"[{status}] /bionemo/{res.page_name:<12} | {res.viewport:<16} | {res.theme:<5} | "
            f"HTTP:{res.http_status} | Overflow:{res.overflow_px}px | Toggle:{res.theme_toggle_ok} | "
            f"Legal:{res.notices_visible_ok} | ContrastErr:{len(res.contrast_failures)} | "
            f"ConsoleErr:{len(res.console_errors)} | PageErr:{len(res.page_errors)} | {rel_shot}"
        )
        for err in res.http_errors:
            print(f"       -> [http_error]    {err}")
        for err in res.contrast_failures:
            print(f"       -> [contrast]      {err}")
        for err in res.console_errors:
            print(f"       -> [console.error] {err}")
        for err in res.page_errors:
            print(f"       -> [pageerror]     {err}")

    print("-" * 96)
    print(f"Total Checks: {len(results)} | Passed: {len(results) - len(failures)} | Failed: {len(failures)}")
    return 1 if failures else 0


def find_repo_root() -> Path:
    """Resolve repository root directory reliably from current script location."""
    for p in Path(__file__).resolve().parents:
        if (p / "index.html").exists() and (p / "results").exists():
            return p
    return Path(__file__).resolve().parent.parent.parent


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Verify staged _site/bionemo/ viewports, themes, contrast, and notices via Playwright."
    )
    ap.add_argument(
        "--no-stage",
        action="store_true",
        help="Skip re-running scripts/stage_public_site.py and serve existing _site/.",
    )
    args = ap.parse_args(argv)
    return run_audit(find_repo_root(), stage=not args.no_stage)


if __name__ == "__main__":
    sys.exit(main())
