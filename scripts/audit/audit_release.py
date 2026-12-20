#!/usr/bin/env python3
"""
Release Audit & Scientific Parity Validator for bionemo-nim-benchmark (jorwal).

Validates HTML entrypoints (index.html, cockpit.html), CSS/JS assets, backend headers,
manifests, and docs against:
1. GitHub Pages subpath safety (forbids root-relative `/...` asset paths; checks `./...`
   targets exist on disk with exact case-sensitivity inside repo_root; rejects dead `web/`).
2. WCAG 2.2 AA & HTML5 structural baseline (balanced tag stack, unique IDs, valid
   `<label for>` and `aria-labelledby` targets, `<svg>` accessibility/dimensions,
   token contrast ratio math in light & dark modes).
3. Strict CSP hygiene (validates `default-src`, `script-src`, `style-src`, `object-src`,
   `base-uri`, `form-action`, `frame-ancestors`, forbids `'unsafe-eval'` and script
   `'unsafe-inline'`, inline `<script>` without `src=`, and inline `on*=` attributes,
   while retaining `style-src 'unsafe-inline'` for `3Dmol.js` runtime DOM styling).
4. Mathematical & scientific parity between `results/benchmark_summary.json`, manifests,
   `index.html`, `cockpit.html`, and `README.md`, plus mandatory NVIDIA & AGPLv3 notices.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

SCIENTIFIC_GLYPH_WHITELIST: frozenset[str] = frozenset(
    {"Δ", "Å", "μ", "×", "≤", "≥", "±", "→", "—", "•", "★", "☆", "◬", "✓", "✗"}
)
EMOJI_CODEPOINT_RE = re.compile(
    r"[\U0001F300-\U0001FAFF\u2600-\u26FF\u2700-\u27BF\uFE0F\u200D]"
)
CANONICAL_REPO = "Jorwalzzz/jorwal-labs"
GHPAGES_PREFIX = "https://jorwalzzz.github.io/jorwal-labs/bionemo/"
STALE_REPO_SUBSTRINGS: tuple[str, ...] = (
    "jorwalzzz.github.io/bionemo-nim-benchmark",
    "Jorwalzzz/bionemo-nim-benchmark",
)
STALE_TEST_COUNT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b257\b"), "stale hardcoded test count `257`"),
    (re.compile(r"\b126\b"), "stale hardcoded test count `126`"),
    (re.compile(r"\b246/246\b"), "stale hardcoded test count `246/246`"),
    (re.compile(r"\b246\s+(?:passed|tests)\b", re.I), "stale hardcoded test count `246`"),
    (re.compile(r"(\d+)/\1\s*HERMETIC TESTS", re.I), "brittle hardcoded N/N HERMETIC TESTS count"),
    (re.compile(r"pytest-(\d+)%20hermetic", re.I), "brittle hardcoded pytest count badge"),
    (re.compile(r"\b(\d+)\s+automated\s+pytest\s+tests", re.I), "brittle hardcoded pytest count"),
)


@dataclass
class AuditIssue:
    severity: str  # "ERROR" | "WARN"
    category: str  # "PATH" | "A11Y" | "PARITY" | "CSP" | "HTML"
    file: str
    line: int
    message: str


@dataclass
class HTMLAuditState:
    file_path: Path
    has_html_lang: bool = False
    asset_refs: list[tuple[int, str, str]] = field(default_factory=list)
    stylesheet_refs: list[tuple[int, str]] = field(default_factory=list)
    meta_image_urls: list[tuple[int, str, str]] = field(default_factory=list)
    canonical_urls: list[tuple[int, str, str]] = field(default_factory=list)
    anchor_ids: set[str] = field(default_factory=set)
    id_lines: dict[str, list[int]] = field(default_factory=dict)
    element_texts: dict[str, str] = field(default_factory=dict)
    internal_hashes: list[tuple[int, str]] = field(default_factory=list)
    label_fors: set[str] = field(default_factory=set)
    label_for_refs: list[tuple[int, str]] = field(default_factory=list)
    aria_labelledby_refs: list[tuple[int, str]] = field(default_factory=list)
    form_controls: list[tuple[int, str, str]] = field(default_factory=list)
    external_links: list[str] = field(default_factory=list)
    text_chunks: list[str] = field(default_factory=list)
    issues: list[AuditIssue] = field(default_factory=list)


VOID_HTML_TAGS: frozenset[str] = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)


def _parse_csp_directives(csp_value: str) -> dict[str, list[str]]:
    directives: dict[str, list[str]] = {}
    for raw_part in csp_value.split(";"):
        part = raw_part.strip()
        if not part:
            continue
        tokens = part.split()
        name = tokens[0].lower()
        directives[name] = tokens[1:]
    return directives


def _validate_csp_directives(
    directives: dict[str, list[str]],
    file_label: str,
    line: int,
    *,
    require_frame_ancestors: bool,
) -> list[AuditIssue]:
    issues: list[AuditIssue] = []
    required = ["default-src", "script-src", "style-src", "object-src", "base-uri", "form-action"]
    if require_frame_ancestors:
        required.append("frame-ancestors")

    for req_dir in required:
        if req_dir not in directives:
            issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="CSP",
                    file=file_label,
                    line=line,
                    message=f"CSP missing required `{req_dir}` directive.",
                )
            )

    for dir_name, vals in directives.items():
        lower_vals = [v.lower() for v in vals]
        if "'unsafe-eval'" in lower_vals:
            issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="CSP",
                    file=file_label,
                    line=line,
                    message=f"CSP directive `{dir_name}` must not allow `'unsafe-eval'`.",
                )
            )
        if dir_name in {"script-src", "default-src"} and "'unsafe-inline'" in lower_vals:
            issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="CSP",
                    file=file_label,
                    line=line,
                    message=f"CSP `{dir_name}` must not contain `'unsafe-inline'`.",
                )
            )

    if "object-src" in directives and "'none'" not in [v.lower() for v in directives["object-src"]]:
        issues.append(
            AuditIssue(
                severity="ERROR",
                category="CSP",
                file=file_label,
                line=line,
                message="CSP `object-src` must be `'none'`.",
            )
        )
    if (
        require_frame_ancestors
        and "frame-ancestors" in directives
        and "'none'" not in [v.lower() for v in directives["frame-ancestors"]]
    ):
        issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="CSP",
                    file=file_label,
                    line=line,
                    message="CSP `frame-ancestors` must be `'none'`.",
                )
            )
    return issues


def _has_exact_case_path(repo_root: Path, resolved_target: Path) -> bool:
    """Verify every path segment between repo_root and resolved_target matches exact disk casing."""
    root_resolved = repo_root.resolve()
    target_resolved = resolved_target.resolve()
    if not target_resolved.is_relative_to(root_resolved):
        return False
    rel = target_resolved.relative_to(root_resolved)
    current = root_resolved
    for part in rel.parts:
        try:
            entries = os.listdir(current)
        except OSError:
            return False
        if part not in entries:
            return False
        current = current / part
    return True


class ReleaseHTMLParser(HTMLParser):
    """Single-pass HTML5 parser auditing asset paths, ARIA/label rules, CSP hygiene, and tag structure."""

    PATH_ATTRS: frozenset[str] = frozenset({"src", "href", "poster", "data-src", "data-json", "data-csv"})
    SKIP_SCHEMES: frozenset[str] = frozenset({"http", "https", "mailto", "tel", "data", "blob", "javascript"})

    def __init__(self, state: HTMLAuditState) -> None:
        super().__init__(convert_charrefs=True)
        self.state = state
        self._in_script_or_style = False
        self._button_stack: list[dict[str, Any]] = []
        self._tag_stack: list[tuple[str, int]] = []
        self._aria_hidden_stack: list[bool] = []
        self._aria_hidden_depth = 0
        self._id_stack: list[str | None] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        line, _ = self.getpos()
        attr_map: dict[str, str] = {k.lower(): (v if v is not None else "") for k, v in attrs}
        el_id = attr_map.get("id", "").strip()
        is_aria_hidden = attr_map.get("aria-hidden", "").strip().lower() == "true"

        if tag not in VOID_HTML_TAGS:
            self._tag_stack.append((tag, line))
            self._aria_hidden_stack.append(is_aria_hidden)
            if is_aria_hidden:
                self._aria_hidden_depth += 1
            self._id_stack.append(el_id or None)

        if tag in {"script", "style"}:
            self._in_script_or_style = True

        # Security / CSP checks: forbid inline <script> without src and any inline on*= handlers
        if tag == "script" and "src" not in attr_map:
            self.state.issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="CSP",
                    file=self.state.file_path.name,
                    line=line,
                    message="Inline <script> without external `src` violates strict script-src CSP.",
                )
            )

        for raw_attr, _ in attrs:
            if raw_attr.lower().startswith("on"):
                self.state.issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="CSP",
                        file=self.state.file_path.name,
                        line=line,
                        message=f"Inline event handler `{raw_attr}` violates strict non-'unsafe-inline' CSP.",
                    )
                )

        if tag == "meta" and attr_map.get("http-equiv", "").lower() == "content-security-policy":
            csp_val = attr_map.get("content", "")
            directives = _parse_csp_directives(csp_val)
            self.state.issues.extend(
                _validate_csp_directives(
                    directives,
                    self.state.file_path.name,
                    line,
                    require_frame_ancestors=False,
                )
            )

        if tag == "meta":
            meta_key = (attr_map.get("property") or attr_map.get("name") or "").lower()
            content_val = attr_map.get("content", "").strip()
            if meta_key in {"og:image", "twitter:image"} and content_val:
                self.state.meta_image_urls.append((line, meta_key, content_val))
            elif meta_key == "og:url" and content_val:
                self.state.canonical_urls.append((line, "og:url", content_val))

        if tag == "link":
            rel_val = attr_map.get("rel", "").lower()
            href_val = attr_map.get("href", "").strip()
            if "canonical" in rel_val.split() and href_val:
                self.state.canonical_urls.append((line, "canonical", href_val))
            if "stylesheet" in rel_val and href_val:
                parsed_href = urlparse(href_val)
                if parsed_href.scheme.lower() not in self.SKIP_SCHEMES and not href_val.startswith("//"):
                    self.state.stylesheet_refs.append((line, href_val))

        if tag == "a" and attr_map.get("href", "").strip():
            self.state.external_links.append(attr_map["href"].strip())

        if el_id:
            self.state.anchor_ids.add(el_id)
            self.state.id_lines.setdefault(el_id, []).append(line)
            self.state.element_texts.setdefault(el_id, "")

        if tag == "html" and attr_map.get("lang", "").strip():
            self.state.has_html_lang = True

        if tag == "label" and attr_map.get("for", "").strip():
            for_id = attr_map["for"].strip()
            self.state.label_fors.add(for_id)
            self.state.label_for_refs.append((line, for_id))

        if attr_map.get("aria-labelledby", "").strip():
            for ref_id in attr_map["aria-labelledby"].strip().split():
                self.state.aria_labelledby_refs.append((line, ref_id))

        # 1. Audit local vs root-relative paths
        for attr in self.PATH_ATTRS:
            if attr not in attr_map:
                continue
            raw_url = attr_map[attr].strip()
            if not raw_url:
                continue
            if raw_url.startswith("#"):
                if len(raw_url) > 1:
                    self.state.internal_hashes.append((line, raw_url[1:].split("?")[0]))
                continue
            parsed = urlparse(raw_url)
            if parsed.scheme.lower() in self.SKIP_SCHEMES or raw_url.startswith("//"):
                continue
            self.state.asset_refs.append((line, attr, raw_url))

        # 2. WCAG 2.2 AA structural checks
        if tag == "img" and "alt" not in attr_map:
            self.state.issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="A11Y",
                    file=self.state.file_path.name,
                    line=line,
                    message="<img> element missing required `alt` attribute.",
                )
            )

        if tag in {"input", "select", "textarea"} and attr_map.get("type", "text").lower() != "hidden":
            control_id = attr_map.get("id", "").strip()
            self.state.form_controls.append((line, tag, control_id))
            has_aria = bool(attr_map.get("aria-label", "").strip() or attr_map.get("aria-labelledby", "").strip())
            has_title = bool(attr_map.get("title", "").strip())
            if not (has_aria or has_title or control_id):
                self.state.issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="A11Y",
                        file=self.state.file_path.name,
                        line=line,
                        message=f"<{tag}> lacks `id` (for <label>), `aria-label`, or `aria-labelledby`.",
                    )
                )

        if tag == "svg":
            aria_hidden = is_aria_hidden or self._aria_hidden_depth > 0
            has_label = bool(attr_map.get("aria-label", "").strip() or attr_map.get("aria-labelledby", "").strip())
            role_val = attr_map.get("role", "").lower()
            has_dims = bool(attr_map.get("width", "").strip() and attr_map.get("height", "").strip())
            if not has_dims:
                self.state.issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="A11Y",
                        file=self.state.file_path.name,
                        line=line,
                        message="<svg> missing explicit `width` and `height` attributes.",
                    )
                )
            if role_val == "img" and not has_label and not aria_hidden:
                self.state.issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="A11Y",
                        file=self.state.file_path.name,
                        line=line,
                        message='<svg role="img"> missing `aria-label` or `aria-labelledby`.',
                    )
                )
            elif not aria_hidden and not has_label:
                self.state.issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="A11Y",
                        file=self.state.file_path.name,
                        line=line,
                        message="<svg> must either set `aria-hidden=\"true\"` or provide `aria-label`/`aria-labelledby`.",
                    )
                )

        if tag != "button" and attr_map.get("role", "").strip().lower() == "button":
            self.state.issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="A11Y",
                    file=self.state.file_path.name,
                    line=line,
                    message=f"Non-semantic `<{tag} role=\"button\">` forbidden; use native `<button type=\"button\">`.",
                )
            )

        if tag == "button":
            btn_type = attr_map.get("type", "").strip().lower()
            if btn_type not in {"button", "submit", "reset"}:
                self.state.issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="A11Y",
                        file=self.state.file_path.name,
                        line=line,
                        message="<button> missing explicit `type` attribute (`button`, `submit`, or `reset`).",
                    )
                )
            has_aria = bool(attr_map.get("aria-label", "").strip() or attr_map.get("aria-labelledby", "").strip())
            self._button_stack.append({"line": line, "has_aria": has_aria, "text": ""})

    def handle_endtag(self, tag: str) -> None:
        line, _ = self.getpos()
        if tag not in VOID_HTML_TAGS:
            if self._tag_stack and self._tag_stack[-1][0] == tag:
                self._tag_stack.pop()
                if self._aria_hidden_stack and self._aria_hidden_stack.pop():
                    self._aria_hidden_depth = max(0, self._aria_hidden_depth - 1)
                if self._id_stack:
                    self._id_stack.pop()
            else:
                expected = self._tag_stack[-1][0] if self._tag_stack else "none"
                self.state.issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="HTML",
                        file=self.state.file_path.name,
                        line=line,
                        message=f"Mismatched closing tag `</{tag}>` (expected `</{expected}>`).",
                    )
                )
        if tag in {"script", "style"}:
            self._in_script_or_style = False
        if tag == "button" and self._button_stack:
            btn = self._button_stack.pop()
            if not btn["has_aria"] and not btn["text"].strip():
                self.state.issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="A11Y",
                        file=self.state.file_path.name,
                        line=btn["line"],
                        message="<button> has neither visible text content nor `aria-label`.",
                    )
                )

    def handle_data(self, data: str) -> None:
        if self._button_stack:
            self._button_stack[-1]["text"] += data
        if not self._in_script_or_style:
            self.state.text_chunks.append(data)
            for active_id in self._id_stack:
                if active_id is not None:
                    self.state.element_texts[active_id] = self.state.element_texts.get(active_id, "") + data


def _audit_css_contents(
    css_path: Path,
    css_raw: str,
    file_label: str,
    defined_vars: set[str],
    issues: list[AuditIssue],
) -> None:
    """Validate CSS files for root-relative `url('/...')` and undefined `var(--...)` references."""
    is_minified = css_path.name.endswith(".min.css")
    root_rel_url_re = re.compile(r"""url\(\s*(['"]?)/(?!/)([^'")\s]+)""")
    var_ref_re = re.compile(r"var\(\s*(--[A-Za-z0-9_-]+)\s*(,)?")

    for idx, css_line in enumerate(css_raw.splitlines(), start=1):
        for m in root_rel_url_re.finditer(css_line):
            issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="PATH",
                    file=file_label,
                    line=idx,
                    message=f"Forbidden root-relative CSS `url('/{m.group(2)}')`; use `./...` relative path.",
                )
            )
        for m in var_ref_re.finditer(css_line):
            var_name = m.group(1)
            has_fallback = m.group(2) == ","
            if var_name.startswith("--tw-") or var_name in defined_vars:
                continue
            if is_minified and has_fallback:
                continue
            issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="PARITY",
                    file=file_label,
                    line=idx,
                    message=f"Undefined CSS custom property `{var_name}` not defined in loaded stylesheets.",
                )
            )


def validate_html_file(html_path: Path, repo_root: Path) -> HTMLAuditState:
    """Parse an HTML file and validate paths, fragments, CSP hygiene, and accessibility attributes."""
    state = HTMLAuditState(file_path=html_path)
    if not html_path.exists():
        state.issues.append(
            AuditIssue("ERROR", "PATH", html_path.name, 0, f"Required HTML file not found: {html_path}")
        )
        return state

    content = html_path.read_text(encoding="utf-8")
    parser = ReleaseHTMLParser(state)
    parser.feed(content)
    parser.close()

    for unclosed_tag, open_line in parser._tag_stack:
        state.issues.append(
            AuditIssue(
                severity="ERROR",
                category="HTML",
                file=html_path.name,
                line=open_line,
                message=f"Unclosed HTML tag `<{unclosed_tag}>` (missing `</{unclosed_tag}>`).",
            )
        )

    for el_id, lines in state.id_lines.items():
        if len(lines) > 1:
            for dup_line in lines[1:]:
                state.issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="HTML",
                        file=html_path.name,
                        line=dup_line,
                        message=f"Duplicate `id=\"{el_id}\"` (first declared at line {lines[0]}).",
                    )
                )

    if not state.has_html_lang:
        state.issues.append(
            AuditIssue("ERROR", "A11Y", html_path.name, 1, "<html> root tag missing `lang` attribute.")
        )

    for line, ref_id in state.aria_labelledby_refs:
        if ref_id not in state.anchor_ids:
            state.issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="A11Y",
                    file=html_path.name,
                    line=line,
                    message=f"`aria-labelledby` references nonexistent id `{ref_id}`.",
                )
            )

    for line, for_id in state.label_for_refs:
        if for_id not in state.anchor_ids:
            state.issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="A11Y",
                    file=html_path.name,
                    line=line,
                    message=f"<label for=\"{for_id}\"> references nonexistent element id.",
                )
            )

    for line, tag, control_id in state.form_controls:
        if not control_id or control_id not in state.label_fors:
            state.issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="A11Y",
                    file=html_path.name,
                    line=line,
                    message=f"Form control `<{tag} id=\"{control_id}\">` lacks matching `<label for=\"{control_id}\">`.",
                )
            )

    repo_root_resolved = repo_root.resolve()
    for line, attr, raw_url in state.asset_refs:
        clean_path = raw_url.split("#")[0].split("?")[0]
        if clean_path.startswith("/"):
            state.issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="PATH",
                    file=html_path.name,
                    line=line,
                    message=f"Forbidden root-relative path in `{attr}=\"{raw_url}\"`. Must use `./...` for GitHub Pages subpath safety.",
                )
            )
            continue

        resolved = (html_path.parent / clean_path).resolve()
        if not resolved.is_relative_to(repo_root_resolved):
            state.issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="PATH",
                    file=html_path.name,
                    line=line,
                    message=f"Path traversal outside repository root in `{attr}=\"{raw_url}\"`: {resolved}",
                )
            )
            continue

        if not resolved.exists():
            state.issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="PATH",
                    file=html_path.name,
                    line=line,
                    message=f"Broken relative reference `{attr}=\"{raw_url}\"` -> target missing on disk ({resolved.relative_to(repo_root_resolved)}).",
                )
            )
            continue

        if not _has_exact_case_path(repo_root_resolved, resolved):
            state.issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="PATH",
                    file=html_path.name,
                    line=line,
                    message=f"Case-sensitive path mismatch for `{attr}=\"{raw_url}\"` (fails on Linux/GitHub Pages).",
                )
            )

    for line, target_id in state.internal_hashes:
        if target_id not in state.anchor_ids:
            state.issues.append(
                AuditIssue(
                    severity="WARN",
                    category="PATH",
                    file=html_path.name,
                    line=line,
                    message=f"Internal anchor `#{target_id}` does not match any `id` in {html_path.name}.",
                )
            )

    # 3. Validate custom CSS variables & url('/...') across ALL page-loaded stylesheets (including app.min.css)
    defined_vars: set[str] = set()
    loaded_css_paths: list[tuple[Path, str]] = []
    for _, href_val in state.stylesheet_refs:
        clean_css = href_val.split("#")[0].split("?")[0]
        if clean_css.startswith("/"):
            continue
        resolved_css = (html_path.parent / clean_css).resolve()
        if resolved_css.exists() and resolved_css.is_relative_to(repo_root_resolved):
            css_raw = resolved_css.read_text(encoding="utf-8")
            defined_vars.update(re.findall(r"(--[A-Za-z0-9_-]+)\s*:", css_raw))
            loaded_css_paths.append((resolved_css, css_raw))

    for css_path, css_raw in loaded_css_paths:
        _audit_css_contents(
            css_path,
            css_raw,
            f"{html_path.name}->{css_path.name}",
            defined_vars,
            state.issues,
        )

    return state


def extract_benchmark_records(payload: Any) -> list[dict[str, Any]]:
    """Normalize common benchmark_summary.json schemas into a flat list of model records."""
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        for key in ("benchmarks", "results", "models", "runs", "data"):
            if isinstance(payload.get(key), list):
                return [r for r in payload[key] if isinstance(r, dict)]
    return []


def _parse_first_float(text: str) -> float | None:
    m = re.search(r"([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)", text)
    if not m:
        return None
    return float(m.group(1).replace(",", ""))


def _assert_parsed_element_float(
    state: HTMLAuditState,
    element_id: str,
    expected: float,
    tol: float,
    label: str,
    issues: list[AuditIssue],
) -> None:
    if not state.file_path.exists():
        return
    raw_txt = state.element_texts.get(element_id, "").strip()
    if not raw_txt:
        issues.append(
            AuditIssue(
                severity="ERROR",
                category="PARITY",
                file=state.file_path.name,
                line=0,
                message=f"Missing `{label}` element `#{element_id}` in {state.file_path.name}.",
            )
        )
        return
    parsed = _parse_first_float(raw_txt)
    if parsed is None or abs(parsed - expected) > tol:
        issues.append(
            AuditIssue(
                severity="ERROR",
                category="PARITY",
                file=state.file_path.name,
                line=0,
                message=f"{label} parity mismatch in #{element_id}: HTML has `{raw_txt}` (parsed={parsed}), expected {expected:.2f}.",
            )
        )


def audit_json_parity(
    json_path: Path,
    index_state: HTMLAuditState,
    cockpit_state: HTMLAuditState | None = None,
) -> list[AuditIssue]:
    """Verify mathematical consistency of benchmark_summary.json and parsed parity across HTML pages."""
    issues: list[AuditIssue] = []
    if not json_path.exists():
        issues.append(
            AuditIssue("ERROR", "PARITY", json_path.name, 0, f"Missing benchmark JSON source: {json_path}")
        )
        return issues

    try:
        raw_data = json.loads(json_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        issues.append(AuditIssue("ERROR", "PARITY", json_path.name, exc.lineno, f"Malformed JSON: {exc.msg}"))
        return issues

    records = extract_benchmark_records(raw_data)
    if not records:
        issues.append(
            AuditIssue("WARN", "PARITY", json_path.name, 1, "No benchmark record array found in JSON payload.")
        )
        return issues

    speedups: list[float] = []
    cpu_sum = 0.0
    gpu_sum = 0.0
    by_service: dict[str, tuple[float, float, float]] = {}

    for idx, rec in enumerate(records, start=1):
        cpu_s = rec.get("cpu_time_s") or rec.get("cpu_s") or rec.get("cpu_latency_s")
        gpu_s = rec.get("gpu_time_s") or rec.get("h100_s") or rec.get("gpu_latency_s")
        recorded_speedup = rec.get("speedup") or rec.get("speedup_x") or rec.get("speedup_multiplier")
        name = str(rec.get("model") or rec.get("nim_service") or rec.get("nim") or rec.get("target_complex") or f"row_{idx}")

        if isinstance(cpu_s, (int, float)) and isinstance(gpu_s, (int, float)) and gpu_s > 0:
            cpu_sum += float(cpu_s)
            gpu_sum += float(gpu_s)
            computed = float(cpu_s) / float(gpu_s)
            speedups.append(computed)
            by_service[name] = (float(cpu_s), float(gpu_s), computed)
            if isinstance(recorded_speedup, (int, float)) and abs(computed - float(recorded_speedup)) > 0.15:
                issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="PARITY",
                        file=json_path.name,
                        line=idx,
                        message=f"[{name}] Speedup mismatch: JSON stores {recorded_speedup:.2f}x, but cpu/gpu = {computed:.2f}x.",
                    )
                )

    arith_mean = sum(speedups) / len(speedups) if speedups else 0.0
    geom_mean = math.exp(sum(math.log(s) for s in speedups) / len(speedups)) if speedups else 0.0
    total_speedup = (cpu_sum / gpu_sum) if gpu_sum > 0 else 0.0

    # Verify totals.*
    totals = raw_data.get("totals") if isinstance(raw_data, dict) else None
    if isinstance(totals, dict) and speedups:
        checks = [
            ("total_cpu_seconds", cpu_sum, 0.05),
            ("total_gpu_seconds", gpu_sum, 0.01),
            ("total_compute_speedup", total_speedup, 0.15),
            ("arithmetic_mean_speedup", arith_mean, 0.15),
            ("geometric_mean_speedup", geom_mean, 0.15),
        ]
        for key, expected, tol in checks:
            val = totals.get(key)
            if not isinstance(val, (int, float)) or abs(float(val) - expected) > tol:
                issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="PARITY",
                        file=json_path.name,
                        line=0,
                        message=f"`totals.{key}` mismatch: stored={val}, computed={expected:.3f}.",
                    )
                )

    # Verify benchmark_metadata & headline_metric.*
    meta = raw_data.get("benchmark_metadata", {}) if isinstance(raw_data, dict) else {}
    if meta.get("is_reference_projection") is not True:
        issues.append(
            AuditIssue(
                severity="ERROR",
                category="PARITY",
                file=json_path.name,
                line=0,
                message="`benchmark_metadata.is_reference_projection` must be `true` for H100/EPYC reference data.",
            )
        )

    headline = meta.get("headline_metric", {}) if isinstance(meta, dict) else {}
    if isinstance(headline, dict) and speedups:
        cpu_cyc = headline.get("cpu_cycle_seconds")
        nim_cyc = headline.get("nim_cycle_seconds")
        if isinstance(cpu_cyc, (int, float)) and isinstance(nim_cyc, (int, float)) and nim_cyc > 0:
            cyc_speedup = float(cpu_cyc) / float(nim_cyc)
            hours_saved_10k = (float(cpu_cyc) - float(nim_cyc)) * 10000.0 / 3600.0
            hm_checks = [
                ("mean_model_speedup", arith_mean, 0.15),
                ("geometric_mean_speedup", geom_mean, 0.15),
                ("total_compute_reduction_ratio", total_speedup, 0.15),
                ("end_to_end_cycle_speedup", cyc_speedup, 0.15),
                ("time_saved_hours_10k", hours_saved_10k, 0.1),
            ]
            for key, expected, tol in hm_checks:
                val = headline.get(key)
                if not isinstance(val, (int, float)) or abs(float(val) - expected) > tol:
                    issues.append(
                        AuditIssue(
                            severity="ERROR",
                            category="PARITY",
                            file=json_path.name,
                            line=0,
                            message=f"`headline_metric.{key}` mismatch: stored={val}, computed={expected:.2f}.",
                        )
                    )

            # Parsed-value parity on index.html (compare displayed 1-decimal / 2-decimal values to JSON canonical values)
            if index_state.file_path.exists():
                disp_geom = float(headline.get("geometric_mean_speedup", geom_mean))
                disp_arith = float(headline.get("mean_model_speedup", arith_mean))
                disp_cyc_sp = float(headline.get("end_to_end_cycle_speedup", cyc_speedup))
                disp_saved = float(headline.get("time_saved_hours_10k", hours_saved_10k))
                _assert_parsed_element_float(index_state, "heroFocalValue", disp_geom, 0.05, "GeoMean Speedup", issues)
                _assert_parsed_element_float(index_state, "heroFocalDetail", disp_arith, 0.05, "Arithmetic Mean", issues)
                _assert_parsed_element_float(index_state, "heroMiniNimText", float(nim_cyc), 0.01, "NIM Cycle Seconds", issues)
                _assert_parsed_element_float(index_state, "heroMiniCpuText", float(cpu_cyc), 0.02, "CPU Cycle Seconds", issues)
                _assert_parsed_element_float(index_state, "calc-hours-saved", disp_saved, 0.05, "10k Hours Saved", issues)
                _assert_parsed_element_float(index_state, "calc-speedup", disp_cyc_sp, 0.05, "Cycle Speedup", issues)

                idx_raw = index_state.file_path.read_text(encoding="utf-8")
                m_all = re.search(
                    r'<option\s+value="all"[^>]*>.*?\(([0-9.]+)s\s+vs\s+([0-9.]+)s,\s*([0-9.]+)x\)',
                    idx_raw,
                    re.I | re.S,
                )
                if not m_all:
                    issues.append(
                        AuditIssue("ERROR", "PARITY", index_state.file_path.name, 0, "Missing `value=\"all\"` 5-workload totals option.")
                    )
                else:
                    if (
                        abs(float(m_all.group(1)) - cpu_sum) > 0.1
                        or abs(float(m_all.group(2)) - gpu_sum) > 0.05
                        or abs(float(m_all.group(3)) - total_speedup) > 0.15
                    ):
                        issues.append(
                            AuditIssue(
                                "ERROR",
                                "PARITY",
                                index_state.file_path.name,
                                0,
                                f"5-workload totals option mismatch: {m_all.groups()} vs ({cpu_sum:.2f}s, {gpu_sum:.2f}s, {total_speedup:.1f}x).",
                            )
                        )

            # Parsed-value parity on cockpit.html
            if cockpit_state is not None and cockpit_state.file_path.exists():
                _assert_parsed_element_float(cockpit_state, "bmOverallSpeedup", disp_geom, 0.05, "Cockpit GeoMean", issues)
                _assert_parsed_element_float(cockpit_state, "bmCpuLatency", float(cpu_cyc), 0.02, "Cockpit CPU Cycle", issues)
                _assert_parsed_element_float(cockpit_state, "bmGpuLatency", float(nim_cyc), 0.01, "Cockpit NIM Cycle", issues)
                _assert_parsed_element_float(cockpit_state, "bmTimeSaved", disp_saved, 0.05, "Cockpit 10k Saved", issues)

                for svc_substr, (elem_cpu, elem_gpu, elem_sp) in (
                    ("ESM-2", ("bmEsm2Cpu", "bmEsm2Gpu", "bmEsm2Speedup")),
                    ("MolMIM", ("bmMolmimCpu", "bmMolmimGpu", "bmMolmimSpeedup")),
                    ("DiffDock", ("bmDiffdockCpu", "bmDiffdockGpu", "bmDiffdockSpeedup")),
                ):
                    match_svc = next((vals for k, vals in by_service.items() if svc_substr in k), None)
                    if match_svc:
                        c_s, g_s, sp = match_svc
                        _assert_parsed_element_float(cockpit_state, elem_cpu, c_s * 1000.0, 5.0, f"{svc_substr} CPU ms", issues)
                        _assert_parsed_element_float(cockpit_state, elem_gpu, g_s * 1000.0, 1.0, f"{svc_substr} GPU ms", issues)
                        _assert_parsed_element_float(cockpit_state, elem_sp, sp, 0.15, f"{svc_substr} Speedup", issues)

    visible_text = " ".join(index_state.text_chunks)
    # Check for unguarded MRTX1133 MW discrepancy if both 378.5 and 601.7 appear without scaffold context
    if "378.5" in visible_text and "601.7" in visible_text and not re.search(r"scaffold|core", visible_text, re.I):
        issues.append(
            AuditIssue(
                severity="WARN",
                category="PARITY",
                file=index_state.file_path.name,
                line=0,
                message="Both 378.5 and 601.7 MW values appear in HTML without explicit 'core/scaffold' vs 'full ligand' labels.",
            )
        )

    return issues


def _parse_css_color(token_val: str) -> tuple[float, float, float, float] | None:
    c = token_val.strip()
    if c.startswith("#"):
        h = c[1:]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        if len(h) != 6:
            return None
        return (float(int(h[0:2], 16)), float(int(h[2:4], 16)), float(int(h[4:6], 16)), 1.0)
    m = re.match(r"rgba?\(([^)]+)\)", c, re.I)
    if m:
        parts = [p.strip() for p in m.group(1).split(",")]
        if len(parts) < 3:
            return None
        r, g, b = (float(parts[i]) for i in range(3))
        a = float(parts[3]) if len(parts) > 3 else 1.0
        return (r, g, b, a)
    return None


def _alpha_composite(
    fg: tuple[float, float, float, float],
    bg: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    a = fg[3]
    return (
        fg[0] * a + bg[0] * (1.0 - a),
        fg[1] * a + bg[1] * (1.0 - a),
        fg[2] * a + bg[2] * (1.0 - a),
        1.0,
    )


def _relative_luminance(rgb: tuple[float, float, float, float]) -> float:
    def _lin(channel: float) -> float:
        c = channel / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def _contrast_ratio(
    c1: tuple[float, float, float, float],
    c2: tuple[float, float, float, float],
) -> float:
    l1 = _relative_luminance(c1)
    l2 = _relative_luminance(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def audit_wcag_token_contrast(tokens_path: Path) -> list[AuditIssue]:
    """Verify WCAG 2.2 AA contrast ratios (>=4.5:1 normal text) on CSS light-dark() design tokens."""
    issues: list[AuditIssue] = []
    if not tokens_path.exists():
        return [AuditIssue("ERROR", "A11Y", tokens_path.name, 0, f"Missing design tokens file: {tokens_path}")]

    txt = tokens_path.read_text(encoding="utf-8")
    tokens: dict[str, tuple[tuple[float, float, float, float], tuple[float, float, float, float]]] = {}
    pattern = re.compile(
        r"(--[A-Za-z0-9_-]+)\s*:\s*light-dark\(\s*([^,]+|rgba?\([^)]+\))\s*,\s*([^;)]+|rgba?\([^)]+\))\s*\)\s*;",
        re.I,
    )
    for m in pattern.finditer(txt):
        light_c = _parse_css_color(m.group(2))
        dark_c = _parse_css_color(m.group(3))
        if light_c and dark_c:
            tokens[m.group(1)] = (light_c, dark_c)

    primary_bgs = ("--color-canvas", "--color-surface", "--color-surface-elevated")
    ink_fgs = (
        "--color-ink-primary",
        "--color-ink-secondary",
        "--color-ink-muted",
        "--color-ink-dim",
    )
    semantic_fgs = (
        "--color-signal-green",
        "--color-cold-cyan",
        "--color-ember-cpu",
        "--color-amber-warn",
        "--color-crimson-fail",
        "--color-violet-accent",
        "--color-valence-valid",
    )

    for mode_idx, mode_name in ((0, "light"), (1, "dark")):
        for bg_name in (*primary_bgs, "--color-surface-sunken"):
            if bg_name not in tokens:
                continue
            bg_c = tokens[bg_name][mode_idx]
            check_fgs = ink_fgs + semantic_fgs if bg_name in primary_bgs else ink_fgs
            for fg_name in check_fgs:
                if fg_name not in tokens:
                    continue
                ratio = _contrast_ratio(tokens[fg_name][mode_idx], bg_c)
                if ratio < 4.5:
                    issues.append(
                        AuditIssue(
                            severity="ERROR",
                            category="A11Y",
                            file=tokens_path.name,
                            line=0,
                            message=f"WCAG AA failure ({mode_name}): `{fg_name}` on `{bg_name}` contrast={ratio:.2f}:1 < 4.5:1.",
                        )
                    )

        if "--color-surface" in tokens:
            surf = tokens["--color-surface"][mode_idx]
            for fg_name, tint_name in (
                ("--color-signal-green", "--color-signal-green-tint"),
                ("--color-amber-warn", "--color-amber-warn-tint"),
                ("--color-valence-valid", "--color-valence-valid-tint"),
            ):
                if fg_name in tokens and tint_name in tokens:
                    blended_bg = _alpha_composite(tokens[tint_name][mode_idx], surf)
                    ratio = _contrast_ratio(tokens[fg_name][mode_idx], blended_bg)
                    if ratio < 4.5:
                        issues.append(
                            AuditIssue(
                                severity="ERROR",
                                category="A11Y",
                                file=tokens_path.name,
                                line=0,
                                message=f"WCAG AA badge failure ({mode_name}): `{fg_name}` on `{tint_name}` contrast={ratio:.2f}:1 < 4.5:1.",
                            )
                        )
    return issues


def audit_repo_parity(
    repo_root: Path,
    json_path: Path,
    index_state: HTMLAuditState,
    cockpit_state: HTMLAuditState,
) -> list[AuditIssue]:
    """Verify cross-document parity (versions, canonical URLs, CSP, CSS/JS paths, notices, and test badges)."""
    issues: list[AuditIssue] = []

    # 1. Manifest version parity across all project manifests
    ver_sources: dict[str, str] = {}
    pyproj_path = repo_root / "pyproject.toml"
    pkg_version = ""
    if pyproj_path.exists():
        pkg_data = tomllib.loads(pyproj_path.read_text(encoding="utf-8"))
        pkg_version = str(pkg_data.get("project", {}).get("version", ""))
        if pkg_version:
            ver_sources["pyproject.toml"] = pkg_version

    init_path = repo_root / "src" / "bionemo_benchmark" / "__init__.py"
    if init_path.exists():
        m = re.search(r'(?m)^__version__\s*=\s*"([^"]+)"', init_path.read_text(encoding="utf-8"))
        if m:
            ver_sources["src/bionemo_benchmark/__init__.py"] = m.group(1)

    pkg_json_path = repo_root / "package.json"
    if pkg_json_path.exists():
        pkg_json = json.loads(pkg_json_path.read_text(encoding="utf-8"))
        if pkg_json.get("version"):
            ver_sources["package.json"] = str(pkg_json["version"])

    zenodo_path = repo_root / ".zenodo.json"
    if zenodo_path.exists():
        zenodo_data = json.loads(zenodo_path.read_text(encoding="utf-8"))
        if zenodo_data.get("version"):
            ver_sources[".zenodo.json"] = str(zenodo_data["version"])

    bp_path = repo_root / "blueprint.yaml"
    if bp_path.exists():
        m = re.search(r'(?m)^version:\s*"?([^"\s]+)"?', bp_path.read_text(encoding="utf-8"))
        if m:
            ver_sources["blueprint.yaml"] = m.group(1)

    cit_path = repo_root / "CITATION.cff"
    if cit_path.exists():
        m = re.search(r'(?m)^version:\s*"([^"]+)"', cit_path.read_text(encoding="utf-8"))
        if m:
            ver_sources["CITATION.cff"] = m.group(1)

    if json_path.exists():
        raw_json = json.loads(json_path.read_text(encoding="utf-8"))
        json_version = str(raw_json.get("benchmark_metadata", {}).get("version", ""))
        if json_version:
            ver_sources[json_path.name] = json_version

    if index_state.file_path.exists():
        idx_raw = index_state.file_path.read_text(encoding="utf-8")
        m_rel = re.search(r"RELEASE\s+v([0-9]+\.[0-9]+\.[0-9]+)", idx_raw)
        if m_rel:
            ver_sources["index.html"] = m_rel.group(1)

    if len(set(ver_sources.values())) > 1:
        issues.append(
            AuditIssue(
                severity="ERROR",
                category="PARITY",
                file="pyproject.toml",
                line=1,
                message=f"Version mismatch across release manifests: {ver_sources}",
            )
        )

    sec_path = repo_root / "SECURITY.md"
    if sec_path.exists() and pkg_version:
        sec_text = sec_path.read_text(encoding="utf-8")
        expected_minor = ".".join(pkg_version.split(".")[:2])
        if f"`{expected_minor}.x`" not in sec_text:
            issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="PARITY",
                    file="SECURITY.md",
                    line=0,
                    message=f"SECURITY.md active version table must reference `{expected_minor}.x`.",
                )
            )

    # Reject stale v2.5 labels in HTML chrome when package version is canonical
    if pkg_version:
        for html_state in (index_state, cockpit_state):
            if html_state.file_path.exists():
                html_raw = html_state.file_path.read_text(encoding="utf-8")
                if re.search(r"\bv2\.5\b", html_raw) and pkg_version != "2.5":
                    issues.append(
                        AuditIssue(
                            severity="ERROR",
                            category="PARITY",
                            file=html_state.file_path.name,
                            line=0,
                            message=f"Conflicting `v2.5` version reference found; canonical version is `v{pkg_version}`.",
                        )
                    )

    # 2. Verify backend CSP directives in server/app.py
    app_py = repo_root / "src" / "bionemo_benchmark" / "server" / "app.py"
    if app_py.exists():
        app_text = app_py.read_text(encoding="utf-8")
        m_csp = re.search(
            r'\(\s*"Content-Security-Policy"\s*,\s*((?:"[^"]*"\s*)+),?\s*\)',
            app_text,
            re.S,
        )
        if not m_csp:
            issues.append(
                AuditIssue("ERROR", "CSP", "app.py", 0, "Could not locate `Content-Security-Policy` header tuple in app.py.")
            )
        else:
            csp_joined = "".join(re.findall(r'"([^"]*)"', m_csp.group(1)))
            issues.extend(
                _validate_csp_directives(
                    _parse_csp_directives(csp_joined),
                    "app.py",
                    0,
                    require_frame_ancestors=True,
                )
            )

    # 3. Forbid dead `web/` path references and stale repository URLs
    readme_path = repo_root / "README.md"
    for doc_path in (readme_path, index_state.file_path, cockpit_state.file_path):
        if not doc_path.exists():
            continue
        doc_lines = doc_path.read_text(encoding="utf-8").splitlines()
        for idx, line_text in enumerate(doc_lines, start=1):
            if re.search(r"(?:^|[\s`(/\'\"|])web/", line_text):
                issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="PATH",
                        file=doc_path.name,
                        line=idx,
                        message="Dead `web/` path reference detected (web assets live at repository root).",
                    )
                )
            for stale_ref in STALE_REPO_SUBSTRINGS:
                if stale_ref in line_text:
                    issues.append(
                        AuditIssue(
                            severity="ERROR",
                            category="PATH",
                            file=doc_path.name,
                            line=idx,
                            message=f"Stale repository/Pages URL `{stale_ref}` detected; use `{CANONICAL_REPO}` / `{GHPAGES_PREFIX}`.",
                        )
                    )

    # 4. Canonical Pages URLs, NVIDIA Trademark & Non-Affiliation Notice, AGPLv3 link on both HTML entrypoints
    for html_state in (index_state, cockpit_state):
        if not html_state.file_path.exists():
            continue
        for line, meta_key, url_val in html_state.canonical_urls:
            if not url_val.startswith(GHPAGES_PREFIX):
                issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="PATH",
                        file=html_state.file_path.name,
                        line=line,
                        message=f"`{meta_key}` URL `{url_val}` must start with `{GHPAGES_PREFIX}`.",
                    )
                )
        raw_html = html_state.file_path.read_text(encoding="utf-8")
        norm_text = re.sub(r"\s+", " ", " ".join(html_state.text_chunks))
        if (
            "NVIDIA Trademark" not in norm_text
            or "not sponsored, endorsed, certified, or affiliated with NVIDIA Corporation" not in norm_text
        ):
            issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="PARITY",
                    file=html_state.file_path.name,
                    line=0,
                    message=f"{html_state.file_path.name} missing mandatory NVIDIA Trademark & Non-Affiliation Notice.",
                )
            )
        has_agpl = "AGPL" in norm_text.upper()
        has_license_link = any(
            CANONICAL_REPO in href and ("LICENSE" in href or href.rstrip("/").endswith("jorwal-labs"))
            for href in html_state.external_links
        )
        if not has_agpl or not has_license_link:
            issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="PARITY",
                    file=html_state.file_path.name,
                    line=0,
                    message=f"{html_state.file_path.name} missing AGPLv3 attribution or `{CANONICAL_REPO}` license link.",
                )
            )
        if "illustrative" not in norm_text.lower() or "reference" not in norm_text.lower():
            issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="PARITY",
                    file=html_state.file_path.name,
                    line=0,
                    message=f"{html_state.file_path.name} must explicitly label benchmark profiles as `Illustrative` reference projections.",
                )
            )
        if re.search(r"\bEmpirical\b", raw_html):
            issues.append(
                AuditIssue(
                    severity="ERROR",
                    category="PARITY",
                    file=html_state.file_path.name,
                    line=0,
                    message=f"Misleading `Empirical` claim detected in {html_state.file_path.name}; H100/EPYC profiles must be `Illustrative`.",
                )
            )

    # 5. Enforce "100% HERMETIC TESTS" parity & reject brittle hardcoded test counts
    for target_file in (readme_path, index_state.file_path, cockpit_state.file_path):
        if not target_file.exists():
            continue
        text = target_file.read_text(encoding="utf-8")
        for pat, desc in STALE_TEST_COUNT_PATTERNS:
            for m in pat.finditer(text):
                line_no = text.count("\n", 0, m.start()) + 1
                issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="PARITY",
                        file=target_file.name,
                        line=line_no,
                        message=f"Disallowed {desc}: `{m.group(0)}`; use `100% HERMETIC TESTS`.",
                    )
                )
    if index_state.file_path.exists() and "100% HERMETIC TESTS" not in index_state.file_path.read_text(encoding="utf-8"):
        issues.append(
            AuditIssue("ERROR", "PARITY", index_state.file_path.name, 0, "Missing `100% HERMETIC TESTS` badge in index.html.")
        )
    if readme_path.exists() and not re.search(r"100%\s*(?:%20)?hermetic", readme_path.read_text(encoding="utf-8"), re.I):
        issues.append(
            AuditIssue("ERROR", "PARITY", "README.md", 0, "Missing `100% hermetic` pytest badge/statement in README.md.")
        )

    # 6. Verify referenced `./...` assets and `og:image`/`twitter:image` targets are tracked in Git
    tracked_files: set[str] | None = None
    git_exe = shutil.which("git")
    if git_exe and (repo_root / ".git").exists():
        ls_proc = subprocess.run(
            [git_exe, "ls-files"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if ls_proc.returncode == 0:
            tracked_files = {line.strip().replace("\\", "/") for line in ls_proc.stdout.splitlines() if line.strip()}

    repo_root_resolved = repo_root.resolve()
    for html_state in (index_state, cockpit_state):
        if tracked_files is not None:
            for line, attr, raw_url in html_state.asset_refs:
                clean_path = raw_url.split("#")[0].split("?")[0]
                if clean_path.startswith("/"):
                    continue
                resolved = (html_state.file_path.parent / clean_path).resolve()
                if resolved.exists() and resolved.is_relative_to(repo_root_resolved):
                    rel_posix = resolved.relative_to(repo_root_resolved).as_posix()
                    if rel_posix not in tracked_files:
                        issues.append(
                            AuditIssue(
                                severity="ERROR",
                                category="PATH",
                                file=html_state.file_path.name,
                                line=line,
                                message=f"Asset `{attr}=\"{raw_url}\"` exists on disk (`{rel_posix}`) but is NOT tracked in `git ls-files`.",
                            )
                        )

        for line, meta_key, img_url in html_state.meta_image_urls:
            if img_url.startswith(GHPAGES_PREFIX):
                rel_img = img_url[len(GHPAGES_PREFIX) :].split("#")[0].split("?")[0]
                img_path = (repo_root / rel_img).resolve()
                if not img_path.is_relative_to(repo_root_resolved) or not img_path.exists():
                    issues.append(
                        AuditIssue(
                            severity="ERROR",
                            category="PATH",
                            file=html_state.file_path.name,
                            line=line,
                            message=f"`{meta_key}` target `{img_url}` missing from repo at `{rel_img}`.",
                        )
                    )
                elif tracked_files is not None and rel_img not in tracked_files:
                    issues.append(
                        AuditIssue(
                            severity="ERROR",
                            category="PATH",
                            file=html_state.file_path.name,
                            line=line,
                            message=f"`{meta_key}` target `{rel_img}` is untracked in `git ls-files`.",
                        )
                    )

    # 7. Audit CSS files on disk for root-relative url('/...') & WCAG 2.2 AA contrast tokens
    for css_file in [*(sorted((repo_root / "css").glob("*.css")) if (repo_root / "css").exists() else []), repo_root / "cockpit.css"]:
        if css_file.exists():
            rel_css = css_file.relative_to(repo_root).as_posix()
            for idx, line_text in enumerate(css_file.read_text(encoding="utf-8").splitlines(), start=1):
                m_url = re.search(r"""url\(\s*(['"]?)/(?!/)([^'")\s]+)""", line_text)
                if m_url:
                    issues.append(
                        AuditIssue(
                            severity="ERROR",
                            category="PATH",
                            file=rel_css,
                            line=idx,
                            message=f"Forbidden root-relative CSS `url('/{m_url.group(2)}')`; use `./...`.",
                        )
                    )

    issues.extend(audit_wcag_token_contrast(repo_root / "css" / "tokens.css"))

    # 8. JS checks: broadened root-relative path detection, fetch('./...') target verification, and zero-emoji scan
    js_root = repo_root / "js"
    if js_root.exists():
        root_rel_re = re.compile(
            r"""(['"`])/(api|results|assets|css|js|data|vendor|cockpit\.html|index\.html)(?:[/?#]|['"`])"""
        )
        fetch_rel_re = re.compile(r"""fetch\(\s*(['"`])(\./[^'"`]+)\1""")
        for js_file in sorted(js_root.rglob("*.js")):
            rel_js = js_file.relative_to(repo_root).as_posix()
            js_lines = js_file.read_text(encoding="utf-8").splitlines()
            for idx, line_text in enumerate(js_lines, start=1):
                if root_rel_re.search(line_text):
                    issues.append(
                        AuditIssue(
                            severity="ERROR",
                            category="PATH",
                            file=rel_js,
                            line=idx,
                            message="Forbidden root-relative path string in JS module; use `./...` relative path.",
                        )
                    )
                for stale_ref in STALE_REPO_SUBSTRINGS:
                    if stale_ref in line_text:
                        issues.append(
                            AuditIssue(
                                severity="ERROR",
                                category="PATH",
                                file=rel_js,
                                line=idx,
                                message=f"Stale repo/Pages URL `{stale_ref}` in JS module; use `{CANONICAL_REPO}`.",
                            )
                        )
                for m_fetch in fetch_rel_re.finditer(line_text):
                    raw_target = m_fetch.group(2).split("#")[0].split("?")[0]
                    if raw_target.startswith("./api/"):
                        continue
                    rel_part = raw_target[2:]
                    if "${" in rel_part:
                        static_prefix = rel_part.split("${", 1)[0].rstrip("/")
                        if static_prefix:
                            prefix_path = (repo_root / static_prefix).resolve()
                            if not prefix_path.is_relative_to(repo_root_resolved) or not prefix_path.exists():
                                issues.append(
                                    AuditIssue(
                                        severity="ERROR",
                                        category="PATH",
                                        file=rel_js,
                                        line=idx,
                                        message=f"JS `fetch('{raw_target}')` static directory `{static_prefix}` does not exist.",
                                    )
                                )
                        continue
                    target_path = (repo_root / rel_part).resolve()
                    if not target_path.is_relative_to(repo_root_resolved) or not target_path.exists():
                        issues.append(
                            AuditIssue(
                                severity="ERROR",
                                category="PATH",
                                file=rel_js,
                                line=idx,
                                message=f"JS `fetch('{raw_target}')` target missing on disk.",
                            )
                        )
                    elif not _has_exact_case_path(repo_root_resolved, target_path):
                        issues.append(
                            AuditIssue(
                                severity="ERROR",
                                category="PATH",
                                file=rel_js,
                                line=idx,
                                message=f"Case-sensitive mismatch for JS `fetch('{raw_target}')`.",
                            )
                        )

                bad_chars = [
                    ch for ch in EMOJI_CODEPOINT_RE.findall(line_text) if ch not in SCIENTIFIC_GLYPH_WHITELIST
                ]
                if bad_chars:
                    issues.append(
                        AuditIssue(
                            severity="ERROR",
                            category="PARITY",
                            file=rel_js,
                            line=idx,
                            message=f"Disallowed UI emoji character(s) {bad_chars} detected; use monochrome SVG iconography.",
                        )
                    )

    # Zero-emoji enforcement across HTML entrypoints as well
    for target_path in (index_state.file_path, cockpit_state.file_path):
        if not target_path.exists():
            continue
        rel_name = target_path.name
        for idx, line_text in enumerate(target_path.read_text(encoding="utf-8").splitlines(), start=1):
            bad_chars = [
                ch for ch in EMOJI_CODEPOINT_RE.findall(line_text) if ch not in SCIENTIFIC_GLYPH_WHITELIST
            ]
            if bad_chars:
                issues.append(
                    AuditIssue(
                        severity="ERROR",
                        category="PARITY",
                        file=rel_name,
                        line=idx,
                        message=f"Disallowed UI emoji character(s) {bad_chars} detected; use monochrome SVG iconography.",
                    )
                )

    return issues


def find_repo_root() -> Path:
    """Resolve repository root directory reliably from current script location."""
    for p in Path(__file__).resolve().parents:
        if (p / "index.html").exists() and (p / "results").exists():
            return p
    return Path(__file__).resolve().parent.parent.parent


def main() -> int:
    repo_root = find_repo_root()
    index_path = repo_root / "index.html"
    cockpit_path = repo_root / "cockpit.html"
    json_path = repo_root / "results" / "benchmark_summary.json"

    index_state = validate_html_file(index_path, repo_root)
    cockpit_state = validate_html_file(cockpit_path, repo_root)
    parity_issues = audit_json_parity(json_path, index_state, cockpit_state)
    repo_issues = audit_repo_parity(repo_root, json_path, index_state, cockpit_state)

    all_issues = index_state.issues + cockpit_state.issues + parity_issues + repo_issues
    errors = [i for i in all_issues if i.severity == "ERROR"]
    warnings = [i for i in all_issues if i.severity == "WARN"]

    print("=" * 76)
    print(f"RELEASE AUDIT REPORT | Root: {repo_root}")
    print(f"Summary: {len(errors)} ERROR(S), {len(warnings)} WARNING(S)")
    print("=" * 76)

    if not all_issues:
        print("[PASS] Zero broken paths, zero CSP/HTML/WCAG errors, and full parity verified.")
        return 0

    for issue in all_issues:
        loc = f"{issue.file}:{issue.line}" if issue.line else issue.file
        print(f"[{issue.severity:<5}] [{issue.category:<6}] {loc:<22} -> {issue.message}")

    print("-" * 76)
    return 1 if errors or warnings else 0


if __name__ == "__main__":
    sys.exit(main())
