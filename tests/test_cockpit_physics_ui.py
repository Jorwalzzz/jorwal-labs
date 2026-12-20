"""
Behavioral verification tests for Cockpit Interactive 3D Contacts, Multi-Pose Selector,
Plausibility Pills, Retro Tree, & CSP-Safe Action Delegation.
Copyright (C) 2026 Jorwalzzz.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_viewer3d_and_ui_controls_behavioral_rendering_and_xss_escaping() -> None:
    """Execute ui-controls.js and viewer3d.js in Node with a minimal DOM shim."""
    node_script = r"""
import assert from 'node:assert/strict';

const elements = new Map();
const makeEl = (id) => ({
  id,
  value: id === 'targetSelect' ? '7RPZ' : '',
  innerHTML: '',
  textContent: '',
  classList: {
    _set: new Set(),
    toggle(cls, force) {
      if (force === undefined) {
        this._set.has(cls) ? this._set.delete(cls) : this._set.add(cls);
      } else if (force) {
        this._set.add(cls);
      } else {
        this._set.delete(cls);
      }
    },
    add(cls) { this._set.add(cls); },
    remove(cls) { this._set.delete(cls); },
    contains(cls) { return this._set.has(cls); }
  },
  appendChild() {},
  replaceChildren() {},
  append() {}
});

for (const id of ['structureDossierPanel', 'chemLabPanel', 'wetLabPanel', 'chemLabEmptyPrompt', 'chemLabContent', 'targetSelect', 'workbenchSmilesInput', 'wb2dPreviewImg', 'wb2dPreviewMeta', 'toast', 'molViewer3D']) {
  elements.set(id, makeEl(id));
}

globalThis.window = {
  location: { protocol: 'https:', hostname: 'jorwalzzz.github.io', search: '' },
  addEventListener() {},
  dispatchEvent() {}
};
globalThis.CustomEvent = class CustomEvent {
  constructor(type, init = {}) {
    this.type = type;
    this.detail = init.detail;
  }
};
globalThis.document = {
  documentElement: { getAttribute: () => 'dark' },
  getElementById: (id) => elements.get(id) || null,
  querySelectorAll: () => [],
  createElement: (tag) => makeEl(tag),
  addEventListener() {}
};

const { state } = await import('./js/cockpit/state.js');
const { selectLead } = await import('./js/cockpit/ui-controls.js');
const { toThreeLetterAA, computeBindingPocketCentroid } = await import('./js/cockpit/viewer3d.js');

assert.equal(toThreeLetterAA('D'), 'ASP');
assert.equal(toThreeLetterAA('Glu'), 'GLU');

const apoPdb = [
  'ATOM      1  CA  GLY A  10      10.000  20.000  30.000  1.00 50.00           C',
  'ATOM      2  CA  ASP A  20      14.000  24.000  34.000  1.00 50.00           C',
  'ATOM      3  CA  ALA A  99     999.000 999.000 999.000  1.00 50.00           C'
].join('\n');
const centroid = computeBindingPocketCentroid(apoPdb, [10, 20]);
assert.deepEqual(centroid, { x: 12, y: 22, z: 32 });

state.currentLeads = [{
  id: 'LEAD-<img src=x onerror=alert(1)>',
  smiles: 'CC(=O)Nc1ccc(O)cc1',
  affinity: -9.4,
  qed: 0.81,
  sascore: 2.1,
  mw: 151.16,
  verdict: 'PASS',
  pareto: true,
  provenance: 'SIMULATED',
  poses: [
    { rank: 1, predicted_affinity_kcal_mol: -9.4, provenance: 'SIMULATED' },
    { rank: 2, predicted_affinity_kcal_mol: -8.9, provenance: 'SIMULATED' }
  ],
  interaction_contacts: [
    { type: 'H-Bond', residue: 'Asp12<script>', distance_a: 2.15 }
  ],
  pose_validation: {
    passes_all: true,
    bond_geometry_pass: true,
    receptor_clash_pass: true,
    receptor_clash_count: 0,
    planarity_pass: true,
    strain_energy_kcal_mol: 1.3
  }
}];
state.activeRunResult = {
  retrosynthesis: {
    is_convergent: true,
    feasibility: 'Heuristic <b onclick=evil()>BRICS</b>',
    route_tree: {
      node_type: 'reaction',
      label: 'Amide Coupling',
      reaction_type: 'Amide Coupling',
      smiles: 'CC(=O)Nc1ccc(O)cc1',
      children: [
        { node_type: 'building_block', label: 'BB-1', smiles: 'CC(=O)O', children: [] },
        { node_type: 'building_block', label: 'BB-2', smiles: 'Nc1ccc(O)cc1', children: [] }
      ]
    }
  }
};

selectLead(0);
const html = [
  elements.get('structureDossierPanel').innerHTML,
  elements.get('chemLabPanel').innerHTML,
  elements.get('wetLabPanel').innerHTML
].join('\n');
assert.ok(html.includes('posePlausibilityContainer'));
assert.ok(html.includes('contactsContainer'));
assert.ok(html.includes('retro-tree'));
assert.ok(html.includes('data-action="focus-contact"'));
assert.ok(html.includes('data-action="select-docked-pose"'));
assert.ok(!/<[^>]*\sonclick\s*=/i.test(html), 'Must never emit inline onclick attributes');
assert.ok(!html.includes('<img src=x'), 'XSS lead ID was not escaped');
assert.ok(!html.includes('<script>'), 'XSS contact residue was not escaped');
assert.ok(!html.includes('<b onclick='), 'XSS feasibility string was not escaped');
assert.ok(html.includes('&lt;b onclick=evil()&gt;'), 'Escaped feasibility text should be preserved');

console.log(JSON.stringify({ ok: true }));
"""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_script],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"Node UI behavioral check failed:\n{proc.stderr}"
    assert json.loads(proc.stdout.strip())["ok"] is True


def test_main_js_action_delegation_handles_pose_and_contact_actions() -> None:
    """Verify js/cockpit/main.js dispatches select-docked-pose and focus-contact via event delegation."""
    main_js = (REPO_ROOT / "js" / "cockpit" / "main.js").read_text(encoding="utf-8")
    assert "case 'select-docked-pose':" in main_js
    assert "case 'focus-contact':" in main_js
    assert "selectDockedPose" in main_js
    assert "focusContactIn3D" in main_js
