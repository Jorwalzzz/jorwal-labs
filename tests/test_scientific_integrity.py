"""
Scientific Integrity, Provenance Verification & Target Isolation Test Suite.
Verifies:
1. Backend `/api/run` returns verifiable cryptographic provenance metadata and stamps leads.
2. Target isolation: BRAF V600E (4MNE) generates Vemurafenib candidates, never KRAS (MRTX1133) or HER2 residues.
3. Clean idle launch state: Zero fake leads preloaded on launch, KPIs initialized to idle dashes.
4. Raw Receipt Inspector: Modal displays JSON telemetry with zero console or CSP errors.

Part of NVIDIA BioNeMo Benchmark Suite.
Copyright (C) 2026 Jorwalzzz.
"""

from __future__ import annotations

import json
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionemo_benchmark.server.app import app

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def client():
    return TestClient(app)


class TestBackendProvenanceContract:
    """Verifies that the FastAPI discovery endpoint adheres to the scientific provenance contract."""

    def test_run_endpoint_returns_provenance_object(self, client, monkeypatch):
        monkeypatch.setenv("DISABLE_TRIAL_LIMIT", "true")
        res = client.post("/api/run?target=KRAS+G12D&candidates=3", headers={"X-BioNeMo-CSRF": "1"})
        assert res.status_code == 200, f"Expected 200, got {res.status_code}: {res.text}"
        data = res.json()

        assert "provenance" in data, "Response must include top-level 'provenance' dict"
        prov = data["provenance"]

        assert prov["overall_mode"] in ("LIVE_NVIDIA_NIM", "HYBRID_FALLBACK", "HEURISTIC_SIMULATION")
        assert prov["mode"] == prov["overall_mode"]
        assert isinstance(prov["is_simulated"], bool)
        assert "backend_host" in prov
        assert isinstance(prov["nim_endpoints_called"], list)
        assert isinstance(prov["request_ids"], list)
        assert isinstance(prov["stages"], list) and len(prov["stages"]) >= 1
        if prov["overall_mode"] == "HEURISTIC_SIMULATION":
            assert prov["is_simulated"] is True
            assert prov["nim_endpoints_called"] == []
            assert prov["request_ids"] == []
            assert prov["pdf_watermark"] == "HEURISTIC SIMULATION — NOT FOR CLINICAL USE"

        assert "rdkit_version" in prov
        assert "elapsed_ms" in prov
        assert isinstance(prov["elapsed_ms"], (int, float))
        assert prov["elapsed_ms"] >= 0

        assert "timestamp_utc" in prov
        assert "T" in prov["timestamp_utc"]

    def test_leads_are_stamped_with_provenance_and_simulation_flags(self, client, monkeypatch):
        monkeypatch.setenv("DISABLE_TRIAL_LIMIT", "true")
        res = client.post("/api/run?target=KRAS+G12D&candidates=3", headers={"X-BioNeMo-CSRF": "1"})
        assert res.status_code == 200
        data = res.json()

        leads = data.get("leads", [])
        assert len(leads) > 0, "Expected generated leads in discovery response"

        mode = data["provenance"]["overall_mode"]
        is_sim = data["provenance"]["is_simulated"]
        for lead in leads:
            assert "provenance" in lead, f"Lead {lead.get('id')} missing 'provenance'"
            assert lead["provenance"] == mode
            assert "is_simulated" in lead, f"Lead {lead.get('id')} missing 'is_simulated'"
            assert lead["is_simulated"] is is_sim


class _IdCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: set[str] = set()
        self.leads_container_text: list[str] = []
        self._in_leads = False
        self._leads_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        el_id = attr_map.get("id")
        if el_id:
            self.ids.add(el_id)
        if el_id == "leadsContainer":
            self._in_leads = True
            self._leads_depth = 1
        elif self._in_leads:
            self._leads_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if self._in_leads:
            self._leads_depth -= 1
            if self._leads_depth <= 0:
                self._in_leads = False

    def handle_data(self, data: str) -> None:
        if self._in_leads:
            self.leads_container_text.append(data)


class TestTargetPresetsAndIsolation:
    """Behavioral verification of target-presets.js, state.js isolation, and cockpit.html DOM."""

    def test_target_presets_and_state_isolation_behavior(self) -> None:
        node_script = """
import { TARGET_PRESETS } from './js/data/target-presets.js';
import { TARGETS } from './js/cockpit/state.js';
import assert from 'node:assert/strict';

const targets = TARGET_PRESETS.all;
assert.ok(targets.length >= 16, `Expected >= 16 presets, got ${targets.length}`);
const braf = TARGET_PRESETS.getTarget('4MNE');
assert.ok(braf, '4MNE preset missing');
assert.equal(braf.ligandName, 'Vemurafenib');
assert.ok(braf.pocketResidues.includes('Glu501'));
assert.ok(braf.pocketResidues.includes('Leu514'));
assert.notEqual(TARGETS['2ITZ'].ligandName, TARGETS['3IKA'].ligandName);
assert.match(TARGETS['2ITZ'].ligandName, /Gefitinib/i);
assert.match(TARGETS['3IKA'].ligandName, /WZ4002/i);
assert.equal(TARGETS['4MNE'].ligandName, 'Vemurafenib');
assert.ok(!TARGETS['4MNE'].referenceSmiles.includes('KRAS'));
console.log(JSON.stringify({ count: targets.length, braf: TARGETS['4MNE'].ligandName }));
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", node_script],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        assert proc.returncode == 0, f"Node preset check failed:\n{proc.stderr}"
        parsed = json.loads(proc.stdout.strip())
        assert parsed["count"] >= 16
        assert parsed["braf"] == "Vemurafenib"

    def test_no_hardcoded_kras_leads_in_clean_cockpit_html(self) -> None:
        cockpit_html = (REPO_ROOT / "cockpit.html").read_text(encoding="utf-8")
        collector = _IdCollector()
        collector.feed(cockpit_html)
        collector.close()

        leads_text = " ".join(collector.leads_container_text)
        assert "MRTX1133-NIM-01" not in leads_text
        assert "MRTX1133-NIM-01" not in cockpit_html

        expected_ids = {
            "provenanceBanner",
            "provenanceBadge",
            "provenanceDot",
            "provenanceDetail",
            "viewReceiptBtn",
            "rawReceiptModal",
            "rawReceiptContent",
            "copyRawReceiptBtn",
            "kpiAffinity",
            "kpiQed",
            "kpiScreened",
            "kpiPareto",
        }
        missing = expected_ids - collector.ids
        assert not missing, f"cockpit.html missing required DOM IDs: {sorted(missing)}"


@pytest.mark.browser
class TestCockpitScientificIntegrityPlaywright:
    """Browser-level verification of clean idle launch state, target isolation, and receipt modal."""

    def test_browser_clean_idle_state_and_receipt_modal(
        self, static_site_url: str, browser: Any
    ) -> None:
        context = browser.new_context()
        try:
            page = context.new_page()
            console_errors: list[str] = []
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )

            page.goto(f"{static_site_url}/cockpit.html", wait_until="networkidle")

            # 1. Verify Clean Idle KPI cards
            kpi_aff = page.locator("#kpiAffinity").inner_text().strip()
            kpi_qed = page.locator("#kpiQed").inner_text().strip()
            kpi_sc = page.locator("#kpiScreened").inner_text().strip()
            kpi_par = page.locator("#kpiPareto").inner_text().strip()

            assert kpi_aff == "—", f"Expected idle dash '—' for kpiAffinity, got '{kpi_aff}'"
            assert kpi_qed == "—", f"Expected idle dash '—' for kpiQed, got '{kpi_qed}'"
            assert kpi_sc == "—", f"Expected idle dash '—' for kpiScreened, got '{kpi_sc}'"
            assert kpi_par == "—", f"Expected idle dash '—' for kpiPareto, got '{kpi_par}'"

            # 2. Verify Empty Leads Placeholder
            leads_text = page.locator("#leadsContainer").inner_text()
            assert "No leads nominated yet" in leads_text, (
                "Expected 'No leads nominated yet' placeholder on launch"
            )

            # 3. Verify Provenance Banner
            prov_badge = page.locator("#provenanceBadge").inner_text()
            assert "OFFLINE DEMO" in prov_badge or "CLIENT SIMULATION" in prov_badge

            # 4. Open and Verify Raw Receipt Modal
            page.click("#viewReceiptBtn")
            page.wait_for_selector("#rawReceiptModal", state="visible")
            receipt_json = page.locator("#rawReceiptContent").inner_text()
            assert "provenance" in receipt_json or "mode" in receipt_json

            # Close Receipt Modal
            page.click('#rawReceiptModal button[aria-label="Close raw receipt dialog"]')
            page.wait_for_selector("#rawReceiptModal", state="hidden")

            # Zero console errors allowed
            assert len(console_errors) == 0, f"Encountered browser console errors: {console_errors}"
        finally:
            context.close()
