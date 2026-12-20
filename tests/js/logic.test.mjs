import { describe, it, before } from 'node:test';
import assert from 'node:assert/strict';

// Install minimal browser global shims before dynamically importing cockpit ESM modules
// that assign helpers onto window at module evaluation time.
function ensureBrowserShims() {
  if (typeof globalThis.window === 'undefined') {
    globalThis.window = {
      location: { protocol: 'http:', hostname: '127.0.0.1', search: '' },
      addEventListener: () => {},
      dispatchEvent: () => {},
      open: () => null
    };
  }
  if (typeof globalThis.document === 'undefined') {
    globalThis.document = {
      readyState: 'complete',
      documentElement: { getAttribute: () => 'dark' },
      getElementById: () => null,
      querySelectorAll: () => [],
      addEventListener: () => {},
      createElement: () => ({
        style: {},
        classList: { add: () => {}, remove: () => {}, toggle: () => {} },
        setAttribute: () => {},
        getContext: () => null
      })
    };
  }
  if (typeof globalThis.localStorage === 'undefined') {
    const store = new Map();
    globalThis.localStorage = {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
      removeItem: (k) => store.delete(k)
    };
  }
  if (typeof globalThis.screen === 'undefined') {
    globalThis.screen = { width: 1440, height: 900 };
  }
}

let domUtils;
let hydrator;
let leadEvaluator;
let targetPresetsMod;
let stateMod;
let exportsMod;

before(async () => {
  // Verify pure modules import cleanly in headless Node without browser shims
  domUtils = await import('../../js/shared/dom-utils.js');
  const hydratorImport = await import('../../js/data-hydrator.js');
  hydrator = hydratorImport.default || globalThis.BioNeMoHydrator;
  leadEvaluator = await import('../../js/lead-evaluator.js');
  targetPresetsMod = await import('../../js/data/target-presets.js');

  // Cockpit modules bind window/document helpers at evaluation time
  ensureBrowserShims();
  stateMod = await import('../../js/cockpit/state.js');
  exportsMod = await import('../../js/cockpit/exports.js');
});

describe('dom-utils.js', () => {
  it('escapeHtml escapes all five HTML special characters and nullish inputs', () => {
    assert.equal(domUtils.escapeHtml(null), '');
    assert.equal(domUtils.escapeHtml(undefined), '');
    assert.equal(
      domUtils.escapeHtml(`<script attr="x" alt='y'>a & b</script>`),
      '&lt;script attr=&quot;x&quot; alt=&#39;y&#39;&gt;a &amp; b&lt;/script&gt;'
    );
  });

  it('toCsvCell neutralizes spreadsheet formula injection (CWE-1236) while keeping numbers', () => {
    assert.equal(domUtils.toCsvCell(null), '');
    assert.equal(domUtils.toCsvCell(NaN), '');
    assert.equal(domUtils.toCsvCell(-4.81), '-4.81');
    assert.equal(domUtils.toCsvCell('-10.82'), '-10.82');
    assert.equal(domUtils.toCsvCell('=CMD|"/C calc"!A0'), '"\'=CMD|""/C calc""!A0"');
    assert.equal(domUtils.toCsvCell('+SUM(A1:A2)'), '\'+SUM(A1:A2)');
    assert.equal(domUtils.toCsvCell('@IMPORTXML()'), '\'@IMPORTXML()');
    assert.equal(domUtils.toCsvCell('  =1+1'), '\'  =1+1');
    assert.equal(domUtils.toCsvCell('alpha, "beta"'), '"alpha, ""beta"""');
  });

  it('buildExportFilename sanitizes traversal and special characters', () => {
    const name = domUtils.buildExportFilename(
      { pdbId: '../../7RPZ', run_id: 'run/12345678' },
      'dossier',
      'md'
    );
    assert.match(name, /^bionemo_7RPZ_\d{8}_12345678_dossier\.md$/);
  });
});

describe('data-hydrator.js provenance & 16-core energy math', () => {
  it('preserves is_reference_projection: true as Illustrative and computes exact benchmark stats', () => {
    const fallback = hydrator.getFallbackData();
    assert.equal(fallback.benchmark_metadata.is_reference_projection, true);

    const enriched = hydrator.enrichBenchmarkData(fallback);
    assert.equal(enriched.is_reference_projection, true);
    assert.equal(enriched.benchmark_metadata.is_reference_projection, true);
    assert.equal(enriched.provenance_label, 'Illustrative');
    assert.equal(enriched.computed.arithmetic_mean_speedup, 54.8);
    assert.equal(enriched.computed.geometric_mean_speedup, 54.1);
    assert.equal(enriched.computed.total_compute_speedup, 60.6);
    assert.equal(enriched.computed.total_cpu_seconds, 313.5);
    assert.equal(enriched.computed.total_gpu_seconds, 5.17);
    assert.equal(enriched.computed.cycle_speedup, 58.9);
  });

  it('marks provenance_label as Measured only when is_reference_projection is explicitly false', () => {
    const custom = hydrator.getFallbackData();
    custom.benchmark_metadata.is_reference_projection = false;
    const enriched = hydrator.enrichBenchmarkData(custom);
    assert.equal(enriched.is_reference_projection, false);
    assert.equal(enriched.provenance_label, 'Measured');
  });

  it('computes 16-core 70W CPU share vs 700W H100 energy correctly for 10,000 complexes', () => {
    const metrics = hydrator.calculateCampaign(10000, 'cycle');
    assert.equal(metrics.cpuHours, 90);
    assert.equal(metrics.nimHours, 1.53);
    assert.equal(metrics.hoursSaved, 88.5);
    assert.equal(metrics.speedupRatio, 58.9);
    // 90.0h * 70W / 1000 = 6.3 kWh (16/64 cores of 280W EPYC 7763)
    assert.equal(metrics.cpuKwh, 6.3);
    // (10000 * 0.55 / 3600) * 700 / 1000 = 1.07 kWh
    assert.equal(metrics.nimKwh, 1.07);
    assert.equal(metrics.kwhSaved, 5.2);
    assert.equal(metrics.energyReductionPct, 83);
    assert.equal(metrics.isReferenceProjection, true);
    assert.equal(metrics.provenanceLabel, 'Illustrative');
  });
});

describe('lead-evaluator.js Pareto frontier, ticks, and 4-rule Ro5 math', () => {
  it('breaks equal-affinity ties by highest descending QED so dominated points are excluded', () => {
    const candidates = [
      { id: 'TIE-LOW-QED', affinity: -5.0, qed: 0.30 },
      { id: 'TIE-HIGH-QED', affinity: -5.0, qed: 0.55 },
      { id: 'WEAKER-HIGHER-QED', affinity: -4.2, qed: 0.72 },
      { id: 'DOMINATED', affinity: -4.5, qed: 0.40 }
    ];
    const frontier = leadEvaluator.computeParetoFrontier(candidates);
    const ids = frontier.map((c) => c.id);
    assert.deepEqual(ids, ['TIE-HIGH-QED', 'WEAKER-HIGHER-QED']);
    assert.equal(candidates.find((c) => c.id === 'TIE-LOW-QED').isPareto, false);
    assert.equal(candidates.find((c) => c.id === 'TIE-HIGH-QED').isPareto, true);
    assert.equal(candidates.find((c) => c.id === 'DOMINATED').isPareto, false);
  });

  it('evaluates all 4 Lipinski Ro5 criteria (MW<=500, LogP<=5, HBD<=5, HBA<=10)', () => {
    assert.equal(leadEvaluator.computeRo5Violations({ mw: 450, logp: 4.2, hbd: 2, hba: 7 }), 0);
    assert.equal(leadEvaluator.computeRo5Violations({ mw: 500, logp: 5.0, hbd: 5, hba: 10 }), 0);
    assert.equal(leadEvaluator.computeRo5Violations({ mw: 501, logp: 3.0, hbd: 1, hba: 4 }), 1);
    assert.equal(leadEvaluator.computeRo5Violations({ mw: 400, logp: 3.0, hbd: 6, hba: 4 }), 1);
    assert.equal(leadEvaluator.computeRo5Violations({ mw: 400, logp: 3.0, hbd: 2, hba: 11 }), 1);
    assert.equal(leadEvaluator.computeRo5Violations({ mw: 600, logp: 5.5, hbd: 6, hba: 12 }), 4);
    assert.equal(leadEvaluator.computeRo5Violations({ mw: 400, logp: 3.0, hbd: null, hba: undefined }), 0);
  });

  it('parses quoted CSV rows and maps HBD/HBA columns into 4-rule Ro5 violations', () => {
    const csv = [
      'Candidate_ID,SMILES,Binding_Affinity_kcal_mol,MMGBSA,QED,MW,LogP,HBD,HBA,SAScore',
      '"LEAD-01","CC(=O)Nc1ccc(O)cc1",-6.5,-11.2,0.82,420.5,3.2,6,11,3.1'
    ].join('\n');
    const rows = leadEvaluator.parseCsvRows(csv);
    assert.equal(rows.length, 2);
    const headers = rows[0].map((h) => h.toLowerCase().replace(/\s+/g, '_'));
    const mapped = leadEvaluator.mapCsvRowByHeaders(headers, rows[1], 1);
    assert.equal(mapped.id, 'LEAD-01');
    assert.equal(mapped.hbd, 6);
    assert.equal(mapped.hba, 11);
    assert.equal(mapped.ro5Violations, 2);
  });

  it('generates dynamic axis ticks above 0.60 QED without clamping', () => {
    const qedTicks = leadEvaluator.generateAxisTicks(0.1, 0.95, 5);
    assert.ok(qedTicks.length >= 3);
    assert.ok(qedTicks.some((t) => t > 0.60));
  });
});

describe('target-presets.js & cockpit/state.js reconciliation', () => {
  const CANONICAL_MRTX1133 =
    'C#CC1=C(C=CC2=CC(=CC(=C21)C3=NC=C4C(=C3F)N=C(N=C4N5CC6CCC(C5)N6)OCC78CCCN7CC(C8)F)O)F';
  const GEFITINIB_SMILES = 'COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCCCN1CCOCC1';

  it('separates 2ITZ (EGFR L858R + Gefitinib) from 3IKA (EGFR T790M + WZ4002)', () => {
    const p2itz = targetPresetsMod.TARGET_PRESETS.getTarget('2ITZ');
    const p3ika = targetPresetsMod.TARGET_PRESETS.getTarget('3IKA');
    assert.ok(p2itz);
    assert.ok(p3ika);
    assert.equal(p2itz.ligandName, 'Gefitinib');
    assert.equal(p2itz.referenceSmiles, GEFITINIB_SMILES);
    assert.equal(p2itz.admet.mw_da, 446.91);
    assert.equal(p3ika.ligandName, 'WZ4002');
    assert.notEqual(stateMod.TARGETS['2ITZ'], stateMod.TARGETS['3IKA']);
    assert.equal(stateMod.TARGETS['EGFR L858R'].pdbId, '2ITZ');
    assert.equal(stateMod.TARGETS['EGFR T790M'].pdbId, '3IKA');
  });

  it('standardizes canonical MRTX1133 SMILES and MW 600.65 across presets and state', () => {
    const krasPreset = targetPresetsMod.TARGET_PRESETS.getTarget('7RPZ');
    assert.equal(krasPreset.referenceSmiles, CANONICAL_MRTX1133);
    assert.equal(krasPreset.admet.mw_da, 600.65);
    assert.equal(stateMod.PRESET_INHIBITORS.kras.smiles, CANONICAL_MRTX1133);
    const mrtxLead = stateMod.EMPIRICAL_TARGET_LEADS['KRAS G12D'][0];
    assert.equal(mrtxLead.smiles, CANONICAL_MRTX1133);
    assert.equal(mrtxLead.mw, 600.65);
  });
});

describe('cockpit/exports.js Python literal serialization & OT-2 parity', () => {
  it('toPythonLiteral emits valid Python booleans, None, lists, and dicts', () => {
    assert.equal(exportsMod.toPythonLiteral(null), 'None');
    assert.equal(exportsMod.toPythonLiteral(undefined), 'None');
    assert.equal(exportsMod.toPythonLiteral(Number.NaN), 'None');
    assert.equal(exportsMod.toPythonLiteral(true), 'True');
    assert.equal(exportsMod.toPythonLiteral(false), 'False');
    assert.equal(
      exportsMod.toPythonLiteral({ ok: true, missing: null, items: [1, false, 'a\u2028b'] }),
      '{"ok": True, "missing": None, "items": [1, False, "a\\u2028b"]}'
    );
  });

  it('buildStaticOt2Script enforces Slot 5 tips_1000, A1..D6 reaction wells, 200 uL cap, and valid Python literals', () => {
    const steps = Array.from({ length: 24 }, (_, idx) => ({
      step: idx + 1,
      reaction_type: idx === 0 ? 'Suzuki Coupling' : `Step ${idx + 1}`,
      reactants: ['R1', 'R2'],
      reagents: idx === 0 ? ['Pd-cat', 'DMSO'] : ['Base']
    }));
    const script = exportsMod.buildStaticOt2Script({
      run_id: 'test-run',
      target: 'KRAS G12D',
      pdbId: '7RPZ',
      leadRevision: 1,
      provenance: 'Illustrative / Static Demo',
      selectedLead: { id: 'NIM-LEAD-01-03', smiles: 'CCO' },
      retrosynthesis: { feasibility: 'Heuristic BRICS', steps }
    });

    assert.match(script, /load_labware\("opentrons_96_tiprack_1000ul", 5\)/);
    assert.match(script, /"throttle_flow": True/);
    assert.match(script, /"throttle_flow": False/);
    assert.doesNotMatch(script, /:\s*(true|false|null)\b/);

    // Verify all 24 reaction block wells A1..D6 are generated in order
    const destMatches = [...script.matchAll(/"dest_well": "([ABCD][1-6])"/g)].map((m) => m[1]);
    assert.equal(destMatches.length, 24);
    assert.equal(destMatches[0], 'A1');
    assert.equal(destMatches[5], 'A6');
    assert.equal(destMatches[6], 'B1');
    assert.equal(destMatches[23], 'D6');

    // Verify reactant wells (A1..A6) and reagent wells (A7..A12) never overlap
    const reactantWells = [...script.matchAll(/"reactant_wells": \[([^\]]+)\]/g)].flatMap((m) =>
      [...m[1].matchAll(/"(A\d+)"/g)].map((x) => x[1])
    );
    const reagentWells = [...script.matchAll(/"reagent_wells": \[([^\]]+)\]/g)].flatMap((m) =>
      [...m[1].matchAll(/"(A\d+)"/g)].map((x) => x[1])
    );
    assert.ok(reactantWells.every((w) => /^A[1-6]$/.test(w)));
    assert.ok(reagentWells.every((w) => /^A(7|8|9|10|11|12)$/.test(w)));
  });
});
