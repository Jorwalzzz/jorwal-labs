/**
 * Core UI Controls: Workbench inputs, preset loaders, agent rings,
 * logs, lead rendering, and tab navigation.
 */

import { state, probeBackendHealth, TARGETS, ESMFOLD_PRESETS, PRESET_INHIBITORS } from './state.js';
import { loadPdb, render3DComplex, updateLead3DView, evaluateClientRedock, primaryViewer, getCurrentViewerStyle } from './viewer3d.js';
import { renderPareto, paretoChart } from './charts.js';
import { escapeHtml } from './api.js';
import {
  copyToClipboard,
  downloadBlob,
  buildExportFilename,
  openModalDialog,
  closeModalDialog,
  showPopoverToast
} from '../shared/dom-utils.js';
import { buildExportContext } from './exports.js';

let wbDebounceTimer = null;
let wbSvgDebounceTimer = null;
let wbSvgAbortController = null;
let targetPdbLoadSeq = 0;
let lead3dTimer = null;
let leadSelectSeq = 0;

export function switchStudioTab(tabKey) {
  const valid = ['discovery', 'structure', 'chemlab', 'benchmarks'];
  const key = valid.includes(tabKey) ? tabKey : 'discovery';
  state.activeStudioTab = key;
  const map = {
    discovery: ['studioTabDiscovery', 'tabPanelDiscovery'],
    structure: ['studioTabStructure', 'tabPanelStructure'],
    chemlab: ['studioTabChemlab', 'tabPanelChemlab'],
    benchmarks: ['studioTabBenchmarks', 'tabPanelBenchmarks']
  };
  for (const k of valid) {
    const [tabId, panelId] = map[k];
    const tabEl = document.getElementById(tabId);
    const panelEl = document.getElementById(panelId);
    const active = k === key;
    if (tabEl) {
      tabEl.setAttribute('aria-selected', active ? 'true' : 'false');
      tabEl.setAttribute('tabindex', active ? '0' : '-1');
    }
    if (panelEl) panelEl.hidden = !active;
  }
  if (typeof window !== 'undefined' && window.history?.replaceState) {
    try { window.history.replaceState(null, '', `#${key}`); } catch (_) {}
  }
  if (key === 'discovery' && paretoChart && typeof paretoChart.resize === 'function') {
    requestAnimationFrame(() => { try { paretoChart.resize(); } catch (_) {} });
  }
  if (key === 'structure') {
    requestAnimationFrame(() => {
      if (state.currentSelectedLead && (!primaryViewer || !document.querySelector('#molViewer3D canvas'))) {
        updateLead3DView(state.currentSelectedLead);
      } else if (primaryViewer && typeof primaryViewer.resize === 'function') {
        try { primaryViewer.resize(); primaryViewer.render(); } catch (_) {}
      }
    });
  }
}

export function filterTargetsByCategory(categoryKey) {
  const key = categoryKey || 'all';
  document.querySelectorAll('[data-action="filter-target-category"]').forEach((btn) => {
    btn.setAttribute('aria-pressed', btn.dataset.arg === key ? 'true' : 'false');
  });
  const select = document.getElementById('targetSelect');
  if (!select) return;
  let firstVisibleVal = null;
  let activeStillVisible = false;
  Array.from(select.querySelectorAll('optgroup')).forEach((grp) => {
    const match = key === 'all' || grp.dataset.category === key;
    grp.hidden = !match;
    grp.disabled = !match;
    Array.from(grp.querySelectorAll('option')).forEach((opt) => {
      opt.hidden = !match;
      opt.disabled = !match;
      if (match) {
        if (!firstVisibleVal) firstVisibleVal = opt.value;
        if (opt.value === select.value) activeStillVisible = true;
      }
    });
  });
  if (!activeStillVisible && firstVisibleVal) {
    select.value = firstVisibleVal;
    updateTargetInfo();
  }
}

export function toggleHeaderMenu() {
  const btn = document.getElementById('headerMenuBtn');
  const panel = document.getElementById('headerMenuPanel');
  if (!btn || !panel) return;
  const open = panel.hidden;
  panel.hidden = !open;
  btn.setAttribute('aria-expanded', open ? 'true' : 'false');
}

export function closeHeaderMenu() {
  const btn = document.getElementById('headerMenuBtn');
  const panel = document.getElementById('headerMenuPanel');
  if (panel) panel.hidden = true;
  if (btn) btn.setAttribute('aria-expanded', 'false');
}

export async function copyWorkbenchSmiles() {
  const input = document.getElementById('workbenchSmilesInput');
  if (!input || !input.value.trim()) {
    showToast('No SMILES to copy.');
    return;
  }
  if (await copyToClipboard(input.value.trim())) {
    showToast('Copied SMILES to clipboard.');
  }
}

export function setRounds(r) {
  state.selectedRounds = r;
  const labels = { 1: "1 Round", 2: "2 Rounds", 3: "3 Rounds" };
  const display = document.getElementById('roundsDisplay');
  if (display) display.textContent = labels[r] || (r + " Rounds");
  [1, 2, 3].forEach(n => {
    const btn = document.getElementById('btn-round-' + n);
    if (!btn) return;
    btn.setAttribute('aria-pressed', n === r ? 'true' : 'false');
  });
}

export function switchTargetTab(tab) {
  state.currentTargetTab = tab;
  ['presets', 'rcsb', 'esmfold'].forEach(t => {
    const el = document.getElementById('targetTab' + t.charAt(0).toUpperCase() + t.slice(1));
    const btn = document.getElementById('tabBtn' + t.charAt(0).toUpperCase() + t.slice(1));
    if (el) el.classList.toggle('hidden', t !== tab);
    if (btn) btn.setAttribute('aria-selected', t === tab ? 'true' : 'false');
  });

  const modeBadge = document.getElementById('targetModeBadge');
  if (modeBadge) {
    modeBadge.textContent = tab === 'esmfold' ? 'ESMFold sequence' : tab === 'rcsb' ? 'RCSB PDB' : 'Preset';
  }
  updateTargetInfo();
}

export function updateSeqCount() {
  const input = document.getElementById('esmfoldSeqInput');
  if (!input) return;
  const clean = input.value.replace(/^>.*$/gm, '').replace(/\s+/g, '');
  const countEl = document.getElementById('seqCharCount');
  if (countEl) countEl.textContent = clean.length;
  const badgeEl = document.getElementById('seqLenBadge');
  if (badgeEl) badgeEl.textContent = `${clean.length} aa`;
}

export function loadEsmPreset(presetKey) {
  const p = ESMFOLD_PRESETS[presetKey];
  if (!p) return;
  const input = document.getElementById('esmfoldSeqInput');
  if (input) {
    input.value = p.sequence || p.seq;
    updateSeqCount();
    showToast(`Loaded ${p.name} sequence (${p.length || (p.sequence || p.seq).length} aa)`);
  }
}

export function onWorkbenchInput(val) {
  clearTimeout(wbDebounceTimer);
  wbDebounceTimer = setTimeout(() => {
    const smiles = (val || '').trim();
    const badge = document.getElementById('workbenchValenceBadge');
    const mwEl = document.getElementById('wbLiveMw');
    const affEl = document.getElementById('wbLiveAffinity');
    const qedEl = document.getElementById('wbLiveQed');
    const sasEl = document.getElementById('wbLiveSas');
    const resetMetrics = () => {
      if (mwEl) mwEl.textContent = '—';
      if (affEl) affEl.textContent = '—';
      if (qedEl) qedEl.textContent = '—';
      if (sasEl) sasEl.textContent = '—';
    };

    if (!smiles) {
      if (badge) badge.innerHTML = '<span class="text-gray-500 text-[11px]">Empty SMILES</span>';
      resetMetrics();
      return;
    }

    const metrics = evaluateClientRedock(smiles);
    if (!metrics || !metrics.valid) {
      if (badge) {
        badge.innerHTML = `<span class="badge-valence-warning">✗ ${escapeHtml(metrics?.error || 'Invalid SMILES syntax')}</span>`;
      }
      resetMetrics();
      return;
    }

    if (badge) {
      badge.innerHTML = '<span class="badge-valence-valid">✓ Valid SMILES Graph (Illustrative)</span>';
    }
    if (mwEl) mwEl.textContent = Number.isFinite(metrics.mw) ? metrics.mw.toFixed(1) : '—';
    if (affEl) affEl.textContent = Number.isFinite(metrics.binding_affinity_kcal_mol) ? `${metrics.binding_affinity_kcal_mol.toFixed(2)} kcal/mol` : '—';
    if (qedEl) qedEl.textContent = Number.isFinite(metrics.qed) ? metrics.qed.toFixed(3) : '—';
    if (sasEl) sasEl.textContent = Number.isFinite(metrics.sascore) ? metrics.sascore.toFixed(2) : '—';
  }, 120);

  clearTimeout(wbSvgDebounceTimer);
  wbSvgDebounceTimer = setTimeout(() => {
    updateWorkbench2dPreview((val || '').trim());
  }, 250);
}

export async function updateWorkbench2dPreview(smiles) {
  const imgEl = document.getElementById('wb2dPreviewImg');
  const metaEl = document.getElementById('wb2dPreviewMeta');
  if (!imgEl || !metaEl) return;

  const clean = (smiles || '').trim();
  if (!clean) {
    imgEl.classList.add('hidden');
    metaEl.textContent = 'Enter a SMILES string for 2D preview.';
    return;
  }

  const heteroCount = (clean.match(/[NOSPFClBrI]/gi) || []).length;
  const ringMarkers = Math.floor((clean.match(/\d/g) || []).length / 2);
  const staticSummary = `${clean.length} chars · ~${ringMarkers} ring(s) · ${heteroCount} heteroatom token(s) · 2D SVG requires local backend`;

  if (wbSvgAbortController) {
    wbSvgAbortController.abort();
    wbSvgAbortController = null;
  }

  const backendUp = await probeBackendHealth();
  if (!backendUp) {
    if (state.wb2dPreviewUrl) {
      URL.revokeObjectURL(state.wb2dPreviewUrl);
      state.wb2dPreviewUrl = null;
    }
    imgEl.classList.add('hidden');
    metaEl.textContent = staticSummary;
    metaEl.classList.remove('hidden');
    return;
  }

  const controller = new AbortController();
  wbSvgAbortController = controller;
  const theme = document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
  try {
    const res = await fetch('./api/molecule/svg', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-BioNeMo-CSRF': '1' },
      body: JSON.stringify({ smiles: clean.slice(0, 512), theme }),
      signal: controller.signal
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const svgText = await res.text();
    const nextUrl = URL.createObjectURL(new Blob([svgText], { type: 'image/svg+xml' }));
    if (state.wb2dPreviewUrl) {
      URL.revokeObjectURL(state.wb2dPreviewUrl);
    }
    state.wb2dPreviewUrl = nextUrl;
    imgEl.src = nextUrl;
    imgEl.classList.remove('hidden');
    metaEl.classList.add('hidden');
  } catch (err) {
    if (err && err.name === 'AbortError') return;
    imgEl.classList.add('hidden');
    metaEl.textContent = staticSummary;
    metaEl.classList.remove('hidden');
  } finally {
    if (wbSvgAbortController === controller) {
      wbSvgAbortController = null;
    }
  }
}

export function loadWorkbenchPreset(key) {
  const preset = PRESET_INHIBITORS[key];
  const smiles = typeof preset === 'string' ? preset : preset?.smiles;
  if (!smiles) return;
  const input = document.getElementById('workbenchSmilesInput');
  if (input) {
    input.value = smiles;
    onWorkbenchInput(smiles);
    showToast(`Loaded reference inhibitor for ${key.toUpperCase()}`);
  }
}

export async function tweakSmiles(type) {
  const input = document.getElementById('workbenchSmilesInput');
  if (!input) return;
  const raw = (input.value || '').trim();
  if (!raw) {
    showToast('Enter a SMILES string before applying a structural edit.');
    return;
  }

  let next = raw;
  let editLabel = '';
  if (type === 'fluorine') {
    if (/c(\d)ccccc\1/.test(raw)) {
      next = raw.replace(/c(\d)ccccc\1/, 'c$1ccc(F)cc$1');
    } else if (/C(\d)=CC=CC=C\1/i.test(raw)) {
      next = raw.replace(/C(\d)=CC=CC=C\1/i, 'C$1=CC(F)=CC=C$1');
    } else {
      showToast('No unsubstituted phenyl ring matched for fluorination; edit SMILES directly.');
      return;
    }
    editLabel = 'Added aryl fluorine (-F)';
  } else if (type === 'methyl') {
    if (/c(\d)ccccc\1/.test(raw)) {
      next = raw.replace(/c(\d)ccccc\1/, 'c$1ccc(C)cc$1');
    } else if (/N(\d)CCNCC\1/.test(raw)) {
      next = raw.replace(/N(\d)CCNCC\1/, 'N$1CCN(C)CC$1');
    } else if (/C\(=O\)O$/.test(raw)) {
      next = raw.replace(/C\(=O\)O$/, 'C(=O)OC');
    } else if (/[A-Za-z]$/.test(raw)) {
      next = `${raw}C`;
    } else {
      showToast('No safe automatic methylation site matched; edit SMILES directly.');
      return;
    }
    editLabel = 'Added methyl substituent (-CH3)';
  } else if (type === 'pyridine') {
    if (/c(\d)ccccc\1/.test(raw)) {
      next = raw.replace(/c(\d)ccccc\1/, 'c$1ccccn$1');
    } else if (/C(\d)=CC=CC=C\1/i.test(raw)) {
      next = raw.replace(/C(\d)=CC=CC=C\1/i, 'C$1=CC=CC=N$1');
    } else {
      showToast('No unsubstituted phenyl ring matched for pyridine swap; edit SMILES directly.');
      return;
    }
    editLabel = 'Swapped phenyl ring to pyridine';
  } else {
    return;
  }

  if (next === raw) {
    showToast('No structural change applied.');
    return;
  }

  const clientCheck = evaluateClientRedock(next);
  if (!clientCheck || !clientCheck.valid) {
    showToast(`Proposed edit failed SMILES validation (${clientCheck?.error || 'invalid graph'}); SMILES unchanged.`);
    return;
  }

  let validationMode = 'Illustrative heuristic';
  const backendUp = await probeBackendHealth();
  if (backendUp) {
    try {
      const res = await fetch('./api/molecule/svg', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-BioNeMo-CSRF': '1' },
        body: JSON.stringify({ smiles: next.slice(0, 512) })
      });
      if (!res.ok) {
        showToast('Proposed edit rejected by RDKit parser; SMILES unchanged.');
        return;
      }
      validationMode = 'RDKit verified';
    } catch (_) {
      validationMode = 'Illustrative heuristic';
    }
  }

  if ((input.value || '').trim() !== raw) {
    return;
  }
  input.value = next;
  onWorkbenchInput(next);
  showToast(`${editLabel} (${validationMode})`);
}

export function updateTargetInfo() {
  const currentTargetTab = state.currentTargetTab || 'presets';
  let target = document.getElementById('targetSelect')?.value || '7RPZ';
  let info = TARGETS[target];

  if (currentTargetTab === 'esmfold') {
    const rawSeq = (document.getElementById('esmfoldSeqInput')?.value || '').trim().replace(/^>.*$/gm, '').replace(/\s+/g, '');
    target = rawSeq || 'De Novo Variant';
    info = {
      pdb: `DE NOVO (pLDDT ${(state.currentTargetMeanPlddt || 89.5).toFixed(1)})`,
      pdbId: 'DE_NOVO',
      name: 'De Novo Variant (ESMFold)',
      indication: 'De Novo Engineered Scaffold',
      pocket: 'Predicted Catalytic Core',
      pocketName: 'Predicted Catalytic Core',
      mutant: 'Variant / De Novo',
      mutation: 'Variant / De Novo',
      ligandName: 'De Novo Scaffold',
      ligandCcd: 'APO',
      epistemicTag: 'Illustrative',
      resolutionA: null,
      affinity: { kd_nm: '—', delta_g_kcal_mol: '—' },
      color: '#a855f7'
    };
  } else if (currentTargetTab === 'rcsb') {
    const customCode = (document.getElementById('customTargetInput')?.value || '').trim().toUpperCase();
    target = customCode || '7RPZ';
    info = TARGETS[target] || {
      pdb: target,
      pdbId: target,
      name: `${target} (RCSB PDB)`,
      indication: 'Crystallographic Target',
      pocket: 'Active Site Cleft',
      pocketName: 'Active Site Cleft',
      mutant: 'WT / Custom',
      mutation: 'WT / Custom',
      ligandName: 'Bound Co-crystal',
      ligandCcd: 'LIG',
      epistemicTag: 'Illustrative',
      resolutionA: null,
      affinity: { kd_nm: '—', delta_g_kcal_mol: '—' },
      color: '#00f1fd'
    };
  } else if (!info) {
    info = TARGETS['7RPZ'] || TARGETS['KRAS G12D'] || {
      pdb: '7RPZ',
      pdbId: '7RPZ',
      name: 'KRAS G12D (Switch-II Pocket)',
      indication: 'Repo Benchmark Core',
      pocket: 'Switch-II Pocket',
      pocketName: 'Switch-II Pocket',
      pocketResidues: ['Asp12', 'Gly13', 'Val14', 'Glu62', 'His95', 'Tyr96', 'Gln99'],
      mutant: 'G12D',
      mutation: 'G12D',
      ligandName: 'MRTX1133',
      ligandCcd: '7RP',
      epistemicTag: 'Illustrative',
      resolutionA: 1.30,
      affinity: { kd_nm: 0.2, delta_g_kcal_mol: -12.4 },
      color: '#76b900'
    };
  }

  const nameEl = document.getElementById('targetName');
  const pdbEl = document.getElementById('targetPdb');
  const indEl = document.getElementById('targetInd');
  const pocketEl = document.getElementById('targetPocket');
  const mutEl = document.getElementById('targetMut');
  const ligandEl = document.getElementById('targetLigand');
  const kdEl = document.getElementById('targetKd');
  const deltaGEl = document.getElementById('targetDeltaG');
  const resEl = document.getElementById('targetRes');
  const badgeEl = document.getElementById('targetTelemetryBadge');

  if (nameEl) {
    nameEl.textContent = currentTargetTab === 'esmfold' 
      ? (target.length > 25 ? target.slice(0, 22) + '...' : target) 
      : (info.name || target);
    nameEl.style.color = info.color || 'var(--nvidia-green)';
  }
  if (pdbEl) pdbEl.textContent = info.pdb || info.pdbId || target;
  if (indEl) indEl.textContent = info.indication || info.category || 'Therapeutic Target';
  if (pocketEl) {
    const pocketDisplay = info.pocketName || info.pocket || 'Binding Pocket';
    pocketEl.textContent = pocketDisplay;
    if (info.pocketResidues && Array.isArray(info.pocketResidues)) {
      pocketEl.title = `${pocketDisplay} [${info.pocketResidues.join(', ')}]`;
    } else {
      pocketEl.title = pocketDisplay;
    }
  }
  if (mutEl) mutEl.textContent = info.mutation || info.mutant || 'Wild-Type';
  if (ligandEl) {
    if (info.ligandName) {
      ligandEl.textContent = `${info.ligandName} (${info.ligandCcd || 'LIG'})`;
    } else {
      ligandEl.textContent = 'Apo / Custom';
    }
  }
  if (kdEl) {
    kdEl.textContent = (info.affinity && info.affinity.kd_nm !== undefined && info.affinity.kd_nm !== '—')
      ? `${info.affinity.kd_nm} nM`
      : '—';
  }
  if (deltaGEl) {
    deltaGEl.textContent = (info.affinity && info.affinity.delta_g_kcal_mol !== undefined && info.affinity.delta_g_kcal_mol !== '—')
      ? `${info.affinity.delta_g_kcal_mol} kcal`
      : '—';
  }
  if (resEl) {
    resEl.textContent = (info.resolutionA !== undefined && info.resolutionA !== null)
      ? `${Number(info.resolutionA).toFixed(2)} Å`
      : '—';
  }
  if (badgeEl) {
    const tag = info.epistemicTag || 'Illustrative';
    if (tag === 'Measured') {
      badgeEl.textContent = 'Measured Telemetry';
      badgeEl.className = 'badge-measured text-[11px]';
    } else {
      badgeEl.textContent = 'Illustrative In Silico';
      badgeEl.className = 'badge-illustrative text-[11px]';
    }
  }

  state.currentOt2Code = '';
  state.currentOt2Key = '';
  state.latestResistanceData = null;

  const pdbSeq = ++targetPdbLoadSeq;
  if (currentTargetTab === 'presets' && info && (info.pdb || info.pdbId)) {
    const targetPdbId = info.pdbId || info.pdb;
    (async () => {
      const pdbText = (typeof loadPdb === 'function') ? await loadPdb(targetPdbId) : null;
      if (pdbSeq !== targetPdbLoadSeq || state.currentTargetTab !== 'presets') return;
      if (pdbText && typeof render3DComplex === 'function') {
        state.currentTargetPdbText = pdbText;
        state.currentTargetPocketResidues = info.pocketResidues || [12, 13, 32, 60, 61, 96];
        render3DComplex(state.currentTargetPdbText, null, state.currentTargetPocketResidues, false, 95.0);
      }
    })();
  }
}

export function setAgent(id, agentState, msg) {
  const ring = document.getElementById('ring-' + id);
  const item = document.getElementById('stage-item-' + id);
  const status = document.getElementById('status-' + id);
  if (ring) ring.className = 'stage-indicator ' + agentState;
  if (item) {
    item.classList.remove('is-idle', 'is-running', 'is-done', 'is-waiting');
    item.classList.add('is-' + agentState);
  }
  if (status) status.textContent = msg;
}

export function resetAgents() {
  ['scout', 'chemist', 'admet', 'docking', 'pi'].forEach(a => setAgent(a, 'idle', 'Standby'));
}

function decodeBasicHtmlEntities(text) {
  return String(text ?? '')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#0*39;|&#x0*27;/gi, "'")
    .replace(/&amp;/g, '&');
}

function appendSafeLogMarkup(container, rawHtmlOrText) {
  const src = String(rawHtmlOrText ?? '');
  const tagRegex = /<(strong|code)(?:\s+[^>]*)?>([\s\S]*?)<\/\1>/gi;
  let lastIdx = 0;
  let match;
  while ((match = tagRegex.exec(src)) !== null) {
    if (match.index > lastIdx) {
      container.appendChild(document.createTextNode(decodeBasicHtmlEntities(src.slice(lastIdx, match.index))));
    }
    const tagName = match[1].toLowerCase();
    const openTag = match[0].slice(0, match[0].indexOf('>') + 1);
    const el = document.createElement(tagName);
    if (tagName === 'strong') {
      const styleMatch = openTag.match(/style="([^"]*)"/i);
      const colorMatch = styleMatch ? styleMatch[1].match(/color:\s*(#[0-9a-fA-F]{3,8}|var\(--[a-zA-Z0-9-]+\))/) : null;
      if (colorMatch) {
        el.style.color = colorMatch[1];
      }
    } else if (tagName === 'code') {
      el.className = 'font-mono';
    }
    el.textContent = decodeBasicHtmlEntities(match[2]);
    container.appendChild(el);
    lastIdx = tagRegex.lastIndex;
  }
  if (lastIdx < src.length) {
    container.appendChild(document.createTextNode(decodeBasicHtmlEntities(src.slice(lastIdx))));
  }
}

export function logEntry(labelTag, agent, role, text, color) {
  const log = document.getElementById('agentLog');
  if (!log) return;
  const ts = new Date().toLocaleTimeString('en-GB', { hour12: false });
  const tsEl = document.getElementById('streamTimestamp');
  if (tsEl) tsEl.textContent = ts;

  const safeColor = /^#[a-fA-F0-9]{3,8}$|^var\(--[a-zA-Z0-9-]+\)$/.test(color || '') ? color : 'var(--color-ink-primary)';

  const row = document.createElement('div');
  row.className = 'timeline-row';

  const metaRow = document.createElement('div');
  metaRow.className = 'flex items-baseline justify-between gap-2 mb-0.5';

  const leftMeta = document.createElement('div');
  leftMeta.className = 'flex items-baseline gap-2 min-w-0 flex-wrap';

  const agentSpan = document.createElement('span');
  agentSpan.className = 'font-medium text-xs';
  agentSpan.style.color = safeColor;
  agentSpan.textContent = String(agent || 'Stage');

  const roleSpan = document.createElement('span');
  roleSpan.className = 'text-[11px] text-ink-muted font-mono';
  roleSpan.textContent = String(role || '');

  leftMeta.append(agentSpan, roleSpan);

  const timeSpan = document.createElement('span');
  timeSpan.className = 'text-[11px] text-ink-muted font-mono shrink-0';
  timeSpan.textContent = ts;

  metaRow.append(leftMeta, timeSpan);

  const bodyDiv = document.createElement('div');
  bodyDiv.className = 'leading-relaxed text-xs text-ink-secondary break-words';
  appendSafeLogMarkup(bodyDiv, text);

  row.append(metaRow, bodyDiv);
  log.appendChild(row);
  while (log.children.length > 25) {
    log.removeChild(log.firstChild);
  }
}

export function updateKpisFromLeads(leads) {
  const list = Array.isArray(leads) ? leads : [];
  if (list.length === 0) return;

  let bestAff = Infinity;
  let bestQed = -Infinity;
  let paretoCount = 0;
  for (const item of list) {
    if (typeof item.affinity === 'number' && item.affinity < bestAff) bestAff = item.affinity;
    if (typeof item.qed === 'number' && item.qed > bestQed) bestQed = item.qed;
    if (item.pareto) paretoCount += 1;
  }

  const kpiAff = document.getElementById('kpiAffinity');
  if (kpiAff && Number.isFinite(bestAff)) kpiAff.textContent = bestAff.toFixed(2);
  const kpiQed = document.getElementById('kpiQed');
  if (kpiQed && Number.isFinite(bestQed)) kpiQed.textContent = bestQed.toFixed(3);
  const kpiSc = document.getElementById('kpiScreened');
  if (kpiSc) kpiSc.textContent = String(state.activeRunResult?.screenedCount || list.length);
  const kpiPar = document.getElementById('kpiPareto');
  if (kpiPar) kpiPar.textContent = String(paretoCount);
}

export function renderRedockDeltaStrip(lead) {
  const affBox = document.getElementById('redockAffinityDisplay');
  if (!affBox || !lead) return;
  const base = state.leadBaselines instanceof Map ? state.leadBaselines.get(lead.id) : null;
  if (!base) {
    affBox.textContent = '';
    return;
  }

  affBox.textContent = '';
  const row = document.createElement('div');
  row.className = 'flex flex-wrap items-center justify-center gap-1.5 text-[10px] font-mono tabular-nums';

  const makeDeltaPill = (label, delta, lowerIsBetter, decimals, unit) => {
    const improved = lowerIsBetter ? delta < -1e-6 : delta > 1e-6;
    const worsened = lowerIsBetter ? delta > 1e-6 : delta < -1e-6;
    const sign = delta > 0 ? '+' : '';
    const pill = document.createElement('span');
    pill.className = 'px-1.5 py-0.5 rounded border';
    if (improved) {
      pill.style.background = 'var(--color-signal-green-tint)';
      pill.style.borderColor = 'var(--color-signal-green-border)';
      pill.style.color = 'var(--color-signal-green)';
    } else if (worsened) {
      pill.style.background = 'var(--color-crimson-fail-tint)';
      pill.style.borderColor = 'rgba(220, 38, 38, 0.4)';
      pill.style.color = 'var(--color-crimson-fail)';
    } else {
      pill.className += ' cockpit-subcard';
    }
    pill.textContent = `${label} ${sign}${delta.toFixed(decimals)}${unit ? ' ' + unit : ''}`;
    return pill;
  };

  if (typeof lead.affinity === 'number' && typeof base.affinity === 'number') {
    row.appendChild(makeDeltaPill('ΔΔG', lead.affinity - base.affinity, true, 2, 'kcal/mol'));
  }
  if (typeof lead.qed === 'number' && typeof base.qed === 'number') {
    row.appendChild(makeDeltaPill('ΔQED', lead.qed - base.qed, false, 3, ''));
  }
  if (typeof lead.sascore === 'number' && typeof base.sascore === 'number') {
    row.appendChild(makeDeltaPill('ΔSA', lead.sascore - base.sascore, true, 2, ''));
  }

  const revertBtn = document.createElement('button');
  revertBtn.type = 'button';
  revertBtn.setAttribute('data-action', 'revert-lead');
  revertBtn.className = 'btn-link ml-2';
  revertBtn.textContent = 'Revert to original';
  row.appendChild(revertBtn);

  affBox.appendChild(row);
}

export function revertSelectedLead() {
  const lead = state.currentSelectedLead;
  if (!lead || !(state.leadBaselines instanceof Map) || !state.leadBaselines.has(lead.id)) return;
  const base = state.leadBaselines.get(lead.id);
  Object.assign(lead, structuredClone(base));
  state.leadBaselines.delete(lead.id);
  state.selectedPoseIndex = 0;
  state.activePoseIndex = 0;
  state.leadRevision = (state.leadRevision || 0) + 1;

  updateKpisFromLeads(state.currentLeads);
  renderLeads();
  try {
    renderPareto();
  } catch (_) {}
  showToast(`Reverted ${lead.id} to original baseline.`);
}

export function selectLeadById(leadId) {
  const leads = state.currentLeads || [];
  const idx = leads.findIndex(l => l.id === leadId);
  if (idx >= 0) selectLead(idx);
}

export function renderLeads() {
  const container = document.getElementById('leadsContainer');
  if (!container) return;
  const leads = state.currentLeads || [];
  const countEl = document.getElementById('leadCount');
  if (countEl) countEl.textContent = `${leads.length} candidates`;

  const structPanel = document.getElementById('structureDossierPanel');
  const chemEmpty = document.getElementById('chemLabEmptyPrompt');
  const chemContent = document.getElementById('chemLabContent');

  if (leads.length === 0) {
    clearTimeout(lead3dTimer);
    leadSelectSeq += 1;
    state.selectedLeadId = null;
    container.innerHTML = `
      <div id="emptyLeadsState" class="py-8 text-center text-ink-muted text-[13px]">
        No leads nominated yet — choose a target above and click <span class="text-ink-primary font-medium">Run Autonomous Discovery</span> to begin.
      </div>
    `;
    if (structPanel) {
      structPanel.innerHTML = `
        <div class="py-16 text-center space-y-3">
          <h2 class="studio-section-title">No lead selected yet</h2>
          <p class="text-[13px] text-ink-muted">Run a screening campaign on the Discovery tab and select a candidate to inspect its 3D binding pose and molecular profile.</p>
          <button type="button" data-action="go-to-discovery" class="btn-secondary px-4 py-2 text-xs">Go to Discovery</button>
        </div>
      `;
    }
    if (chemEmpty) chemEmpty.classList.remove('hidden');
    if (chemContent) chemContent.classList.add('hidden');
    return;
  }

  let selectedIdx = state.selectedLeadId ? leads.findIndex(l => l.id === state.selectedLeadId) : -1;
  if (selectedIdx < 0) {
    selectedIdx = 0;
    state.selectedLeadId = leads[0].id;
  }

  const rowsHtml = leads.map((lead, i) => {
    const isSimulated = Boolean(lead.is_simulated || lead.provenance === 'SIMULATED' || !lead.provenance);
    const aff = typeof lead.affinity === 'number' ? lead.affinity.toFixed(2) : escapeHtml(lead.affinity ?? '—');
    const qed = typeof lead.qed === 'number' ? lead.qed.toFixed(3) : escapeHtml(lead.qed ?? '—');
    const sa = typeof lead.sascore === 'number' ? lead.sascore.toFixed(2) : escapeHtml(lead.sascore ?? '—');
    const mw = typeof lead.mw === 'number' ? lead.mw.toFixed(1) : escapeHtml(lead.mw ?? '—');
    const verdictCls = lead.verdict === 'PASS' ? 'text-[var(--color-signal-green)]' : 'text-[var(--color-amber-warn)]';
    return `
      <tr class="lead-card ${i === selectedIdx ? 'selected' : ''}" data-action="select-lead" data-lead-id="${escapeHtml(lead.id)}" data-lead-index="${i}" tabindex="0">
        <td><span class="lead-cell-label">Candidate</span><span class="font-mono font-medium text-ink-primary whitespace-nowrap">${escapeHtml(lead.id)}</span></td>
        <td><span class="lead-cell-label">Status</span><span class="text-xs font-mono ${verdictCls}">${escapeHtml(lead.verdict || '—')}</span></td>
        <td><span class="lead-cell-label">Provenance</span><span class="text-[11px] font-mono text-ink-muted">${isSimulated ? 'SIMULATED' : 'LIVE'}</span></td>
        <td class="num"><span class="lead-cell-label">ΔG (kcal/mol)</span><span class="text-ink-primary">${aff}</span></td>
        <td class="num"><span class="lead-cell-label">QED</span><span>${qed}</span></td>
        <td class="num"><span class="lead-cell-label">SAScore</span><span>${sa}</span></td>
        <td class="num"><span class="lead-cell-label">MW (Da)</span><span>${mw}</span></td>
        <td><span class="lead-cell-label">Pareto</span><span class="text-xs ${lead.pareto ? 'text-[var(--color-signal-green)] font-medium' : 'text-ink-muted'}">${lead.pareto ? 'Optimal' : '—'}</span></td>
        <td class="text-right whitespace-nowrap"><span class="lead-cell-label">Action</span><button type="button" data-action="inspect-lead-tab" data-lead-index="${i}" class="btn-link whitespace-nowrap">Inspect in 3D →</button></td>
      </tr>
    `;
  }).join('');

  container.innerHTML = `
    <table class="lead-table">
      <thead>
        <tr>
          <th>Candidate</th>
          <th>Status</th>
          <th>Provenance</th>
          <th class="num">ΔG (kcal/mol)</th>
          <th class="num">QED</th>
          <th class="num">SAScore</th>
          <th class="num">MW (Da)</th>
          <th>Pareto</th>
          <th class="text-right">View</th>
        </tr>
      </thead>
      <tbody>${rowsHtml}</tbody>
    </table>
  `;
  selectLead(selectedIdx);
}

export function selectLead(i) {
  document.querySelectorAll('.lead-card').forEach((c, idx) => c.classList.toggle('selected', idx === i));
  const leads = state.currentLeads || [];
  const lead = leads[i];
  if (!lead) return;
  state.currentSelectedLead = lead;
  state.selectedLeadId = lead.id;
  state.activePoseIndex = 0;
  state.selectedPoseIndex = 0;
  state.currentOt2Code = '';
  state.currentOt2Key = '';
  state.latestResistanceData = null;

  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const safeLeadId = esc(lead.id);
  const safeVerdict = esc(lead.verdict || '—');
  const safeSmiles = esc(lead.smiles || 'CC(=O)Nc1ccc(O)cc1');
  const isSimulated = Boolean(lead.is_simulated || lead.provenance === 'SIMULATED' || !lead.provenance);
  const fmtAff = typeof lead.affinity === 'number' && Number.isFinite(lead.affinity) ? lead.affinity.toFixed(2) : '—';
  const fmtQed = typeof lead.qed === 'number' && Number.isFinite(lead.qed) ? lead.qed.toFixed(3) : '—';
  const fmtSas = typeof lead.sascore === 'number' && Number.isFinite(lead.sascore) ? lead.sascore.toFixed(2) : '—';
  const fmtMw = typeof lead.mw === 'number' && Number.isFinite(lead.mw) ? lead.mw.toFixed(1) : '—';

  const structPanel = document.getElementById('structureDossierPanel');
  if (structPanel) {
    structPanel.innerHTML = `
      <div class="flex flex-wrap items-center justify-between gap-3 pb-4 mb-5 border-b border-surface-border">
        <div class="space-y-1">
          <div class="flex flex-wrap items-center gap-2.5">
            <h2 class="font-mono text-base font-semibold text-ink-primary">${safeLeadId}</h2>
            ${isSimulated ? '<span class="badge-illustrative">Simulated</span>' : '<span class="badge-measured">Live NIM</span>'}
            <span class="${lead.verdict === 'PASS' ? 'badge-green' : 'badge-yellow'}">${safeVerdict}</span>
            ${lead.pareto ? '<span class="badge-green">Pareto optimal</span>' : ''}
            <span class="text-xs font-mono text-ink-muted">Round ${Number(lead.round || 1)}</span>
          </div>
          <div class="text-xs font-mono text-ink-secondary">ΔG ${fmtAff} kcal/mol · QED ${fmtQed} · SAScore ${fmtSas} · MW ${fmtMw} Da</div>
        </div>
        <div class="flex items-center gap-2">
          <button type="button" data-action="go-to-discovery" class="btn-secondary px-3 py-1.5 text-xs">← Back to leads</button>
          <button type="button" data-action="switch-studio-tab" data-arg="chemlab" class="btn-secondary px-3 py-1.5 text-xs">Edit in Chem Lab →</button>
        </div>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        <!-- Wide 3Dmol Viewport -->
        <div class="lg:col-span-8 space-y-2.5">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="inline-flex items-center gap-1" role="group" aria-label="3D representation style">
              <button type="button" data-action="set-viewer-style" data-arg="cartoon" aria-pressed="${(typeof getCurrentViewerStyle === 'function' ? getCurrentViewerStyle() : 'cartoon') === 'cartoon' ? 'true' : 'false'}" class="viewer-style-btn">Cartoon</button>
              <button type="button" data-action="set-viewer-style" data-arg="sticks" aria-pressed="${(typeof getCurrentViewerStyle === 'function' ? getCurrentViewerStyle() : 'cartoon') === 'sticks' ? 'true' : 'false'}" class="viewer-style-btn">Sticks</button>
              <button type="button" data-action="set-viewer-style" data-arg="surface" aria-pressed="${(typeof getCurrentViewerStyle === 'function' ? getCurrentViewerStyle() : 'cartoon') === 'surface' ? 'true' : 'false'}" class="viewer-style-btn">Surface</button>
            </div>
            <div class="flex items-center gap-1.5">
              <button type="button" data-action="toggle-3d-spin" id="btnSpin" class="btn-secondary px-2.5 py-1 text-xs">Spin</button>
              <button type="button" data-action="reset-3d-view" aria-label="Recenter 3D view" class="btn-secondary px-2.5 py-1 text-xs">Reset</button>
              <button type="button" data-action="save-viewer-png" class="btn-secondary px-2.5 py-1 text-xs">Save PNG</button>
              <button type="button" data-action="open-3d-modal" aria-label="Expand 3D viewer" class="btn-secondary px-2.5 py-1 text-xs">Expand</button>
            </div>
          </div>
          <div id="molViewer3D"></div>
          <div class="flex flex-wrap items-center justify-between gap-2 text-[11.5px] text-ink-muted">
            <div class="flex items-center gap-4">
              <span>Slate-silver ribbon: receptor backbone</span>
              <span>Emerald sticks: pocket &amp; docked pose</span>
            </div>
            <span id="viewer3dBadge" class="font-mono text-ink-secondary">${state.currentTargetTab === 'esmfold' ? 'ESMFold predicted' : state.currentTargetTab === 'rcsb' ? 'RCSB experimental' : 'DiffDock 3D'}</span>
          </div>
        </div>

        <!-- Hairline-Separated Dossier Column -->
        <div class="lg:col-span-4 space-y-5 lg:pl-6 lg:border-l lg:border-surface-border text-xs">
          ${Array.isArray(lead.poses) && lead.poses.length > 0 ? `
          <div class="pb-4 border-b border-surface-border space-y-2">
            <div class="flex items-baseline justify-between">
              <span class="studio-label">Docked poses (${lead.poses.length})</span>
              <span class="font-mono text-[11px] text-ink-muted">${esc(lead.poses[0]?.provenance || 'SIMULATED')}</span>
            </div>
            <div class="flex flex-wrap gap-1.5">
              ${lead.poses.map((p, pIdx) => `
                <button type="button" data-action="select-docked-pose" data-arg="${pIdx}" aria-pressed="${pIdx === 0 ? 'true' : 'false'}" class="px-2.5 py-1 text-[11.5px] font-mono rounded-md border transition-colors ${pIdx === 0 ? 'border-[var(--color-signal-green-border)] bg-[var(--color-signal-green-tint)] text-[var(--color-signal-green)]' : 'border-surface-border text-ink-secondary hover:bg-[var(--color-surface-elevated)]'}">
                  Pose #${Number(p.rank || pIdx + 1)} (${typeof p.predicted_affinity_kcal_mol === 'number' ? p.predicted_affinity_kcal_mol.toFixed(1) : '—'})
                </button>
              `).join('')}
            </div>
          </div>` : ''}

          <div class="pb-4 border-b border-surface-border space-y-2">
            <div class="flex items-baseline justify-between">
              <span class="studio-label">MedChem profile</span>
              ${lead.is_salt_desalted ? '<span class="font-mono text-[11px] text-ink-muted">Salt desalted</span>' : ''}
            </div>
            <div class="grid grid-cols-2 gap-y-1.5 gap-x-4 font-mono">
              <div class="flex justify-between"><span class="text-ink-muted">GI</span><span class="text-ink-primary">${lead.gi_absorption_high ? 'High' : 'Low'}</span></div>
              <div class="flex justify-between"><span class="text-ink-muted">BBB</span><span class="text-ink-primary">${lead.bbb_permeable ? 'Permeant' : 'Peripheral'}</span></div>
              <div class="flex justify-between"><span class="text-ink-muted">BRENK</span><span class="text-ink-primary">${(lead.brenk_alerts || []).length}</span></div>
              <div class="flex justify-between"><span class="text-ink-muted">PAINS</span><span class="text-ink-primary">${(lead.pains_alerts || []).length}</span></div>
            </div>
          </div>

          ${lead.pose_validation && typeof lead.pose_validation === 'object' ? `
          <div id="posePlausibilityContainer" class="pb-5 mb-1 border-b border-surface-border space-y-2">
            <div class="flex items-baseline justify-between">
              <span class="studio-label">Pose plausibility</span>
              <span class="font-mono text-[11px] ${lead.pose_validation.passes_all ? 'text-[var(--color-signal-green)]' : 'text-[var(--color-amber-warn)]'}">${lead.pose_validation.passes_all ? 'PLAUSIBLE' : 'REVIEW'}</span>
            </div>
            <div class="flex flex-wrap gap-x-4 gap-y-1.5 font-mono text-ink-secondary">
              <span>${lead.pose_validation.bond_geometry_pass ? '✓' : '✗'} Bonds</span>
              <span>${lead.pose_validation.receptor_clash_pass ? '✓' : '✗'} Clashes (${Number(lead.pose_validation.receptor_clash_count || 0)})</span>
              <span>${lead.pose_validation.planarity_pass ? '✓' : '✗'} Planarity</span>
              <span>ΔE ${lead.pose_validation.strain_energy_kcal_mol !== null && lead.pose_validation.strain_energy_kcal_mol !== undefined ? Number(lead.pose_validation.strain_energy_kcal_mol).toFixed(1) + ' kcal/mol' : 'N/A'}</span>
            </div>
          </div>` : ''}

          ${Array.isArray(lead.interaction_contacts) && lead.interaction_contacts.length > 0 ? `
          <div id="contactsContainer" class="pt-3 pb-4 border-b border-surface-border space-y-2.5">
            <div class="studio-label">Binding contacts (click to focus)</div>
            <div class="flex flex-wrap gap-1.5">
              ${lead.interaction_contacts.slice(0, 8).map((c, cIdx) => `
                <button type="button" data-action="focus-contact" data-arg="${cIdx}" data-contact-index="${cIdx}" class="px-2 py-1 text-[11px] font-mono rounded-md border border-surface-border bg-[var(--color-surface)] hover:bg-[var(--color-surface-elevated)] text-ink-secondary transition-colors">
                  ${esc(c.type || 'Contact')}: ${esc(c.residue || '')} (${Number(c.distance_a || 0).toFixed(2)}Å)
                </button>
              `).join('')}
            </div>
          </div>` : ''}

          <div class="space-y-1.5">
            <div class="studio-label mb-1">Key properties</div>
            <div class="flex justify-between py-1 border-b border-surface-border"><span class="text-ink-muted">Binding affinity (ΔG)</span><span class="font-mono text-ink-primary">${fmtAff === '—' ? '—' : fmtAff + ' kcal/mol'}</span></div>
            <div class="flex justify-between py-1 border-b border-surface-border"><span class="text-ink-muted">Drug-likeness (QED)</span><span class="font-mono text-ink-primary">${fmtQed}</span></div>
            <div class="flex justify-between py-1 border-b border-surface-border"><span class="text-ink-muted">Synthetic difficulty (SAScore)</span><span class="font-mono text-ink-primary">${fmtSas === '—' ? '—' : fmtSas + ' / 10'}</span></div>
            <div class="flex justify-between py-1"><span class="text-ink-muted">Molecular weight</span><span class="font-mono text-ink-primary">${fmtMw === '—' ? '—' : fmtMw + ' Da'}</span></div>
          </div>
        </div>
      </div>
    `;
  }

  const chemEmpty = document.getElementById('chemLabEmptyPrompt');
  const chemContent = document.getElementById('chemLabContent');
  if (chemEmpty) chemEmpty.classList.add('hidden');
  if (chemContent) chemContent.classList.remove('hidden');

  const chemPanel = document.getElementById('chemLabPanel');
  if (chemPanel) {
    chemPanel.innerHTML = `
      <div id="workbenchCard" class="space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 class="studio-section-title">Chemical workbench</h2>
            <p class="text-xs text-ink-muted mt-0.5">Active lead: <span class="font-mono text-ink-primary">${safeLeadId}</span></p>
          </div>
          <div id="workbenchValenceBadge">
            <span class="badge-valence-valid">Valid chemical graph</span>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-1.5">
          <span class="studio-label mr-1">Reference scaffolds:</span>
          <button type="button" data-action="load-wb-preset" data-arg="kras" class="wb-preset-pill">MRTX1133 (KRAS)</button>
          <button type="button" data-action="load-wb-preset" data-arg="egfr" class="wb-preset-pill">Osimertinib (EGFR)</button>
          <button type="button" data-action="load-wb-preset" data-arg="mpro" class="wb-preset-pill">Nirmatrelvir (Mpro)</button>
          <button type="button" data-action="load-wb-preset" data-arg="her2" class="wb-preset-pill">Tucatinib (HER2)</button>
        </div>

        <div class="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
          <div class="lg:col-span-8 space-y-3">
            <div>
              <div class="flex items-center justify-between mb-1">
                <label for="workbenchSmilesInput" class="studio-label">SMILES string</label>
                <div class="flex items-center gap-3">
                  <button type="button" data-action="copy-workbench-smiles" class="btn-link">Copy SMILES</button>
                </div>
              </div>
              <input type="text" id="workbenchSmilesInput" data-input-action="workbench-input" aria-label="Ligand SMILES Structure" value="${safeSmiles}" class="w-full text-xs font-mono px-3 py-2.5 cockpit-input" />
            </div>

            <div class="flex flex-wrap items-center gap-2">
              <button type="button" data-action="tweak-smiles" data-arg="fluorine" class="btn-secondary px-3 py-1.5 text-xs font-mono">+F Fluorine</button>
              <button type="button" data-action="tweak-smiles" data-arg="methyl" class="btn-secondary px-3 py-1.5 text-xs font-mono">+Me Methyl</button>
              <button type="button" data-action="tweak-smiles" data-arg="pyridine" class="btn-secondary px-3 py-1.5 text-xs font-mono">Swap pyridine</button>
              <button type="button" data-action="trigger-redock" class="btn-cta px-4 py-1.5 text-xs ml-auto">Re-dock modified lead</button>
            </div>

            <div id="redockAffinityDisplay" class="text-xs"></div>

            <div id="workbenchLiveMetrics" class="kpi-strip mt-2">
              <div class="kpi-cell"><div class="studio-label">ΔG (kcal)</div><div id="wbLiveAffinity" class="tele-num text-base">${fmtAff}</div></div>
              <div class="kpi-cell"><div class="studio-label">QED score</div><div id="wbLiveQed" class="tele-num text-base">${fmtQed}</div></div>
              <div class="kpi-cell"><div class="studio-label">SAScore</div><div id="wbLiveSas" class="tele-num text-base">${fmtSas}</div></div>
              <div class="kpi-cell"><div class="studio-label">MW (Da)</div><div id="wbLiveMw" class="tele-num text-base">${fmtMw}</div></div>
            </div>
          </div>

          <div class="lg:col-span-4">
            <div id="wb2dPreviewBox" class="rounded-lg border border-surface-border surface-elevated p-4 flex flex-col items-center justify-center min-h-[150px]">
              <img id="wb2dPreviewImg" alt="2D chemical structure preview" class="hidden max-h-[140px] w-auto object-contain"/>
              <span id="wb2dPreviewMeta" class="text-xs font-mono text-ink-muted text-center"></span>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  const wetPanel = document.getElementById('wetLabPanel');
  if (wetPanel) {
    wetPanel.innerHTML = `
      <div class="space-y-3">
        <div class="flex flex-wrap items-start justify-between gap-4">
          <div class="space-y-1">
            <div class="flex items-center gap-2.5">
              <h2 class="studio-section-title">Proposed synthesis &amp; OT-2</h2>
              <span class="badge-cyan">${state.activeRunResult?.retrosynthesis?.is_convergent ? 'Convergent BRICS' : 'Linear / heuristic'}</span>
            </div>
            <p class="text-xs text-ink-secondary">Feasibility: ${esc(state.activeRunResult?.retrosynthesis?.feasibility || 'Suzuki Coupling + Amide Condensation (Heuristic)')}</p>
          </div>
          <div class="flex items-center gap-2 shrink-0">
            <button type="button" data-action="robot-protocol" class="btn-secondary px-3 py-1.5 text-xs">Opentrons OT-2 code</button>
            <button type="button" data-action="lab-card" class="btn-secondary px-3 py-1.5 text-xs">Wet-lab SOP (.md)</button>
          </div>
        </div>
        ${state.activeRunResult?.retrosynthesis?.route_tree ? renderRetroTreeMarkup(state.activeRunResult.retrosynthesis.route_tree, esc) : '<p class="text-xs text-ink-muted">No retrosynthesis tree attached to this run.</p>'}
      </div>
    `;
  }

  if (state.leadBaselines instanceof Map && state.leadBaselines.has(lead.id)) {
    renderRedockDeltaStrip(lead);
  }
  updateWorkbench2dPreview(lead.smiles || '');
  clearTimeout(lead3dTimer);
  const seq = ++leadSelectSeq;
  lead3dTimer = setTimeout(() => {
    if (seq !== leadSelectSeq || state.selectedLeadId !== lead.id) return;
    if (state.activeStudioTab === 'structure' && document.getElementById('molViewer3D')) {
      updateLead3DView(lead);
    }
  }, 40);
}

export function pushRunHistory(runResult) {
  if (!runResult || !runResult.runId) return;
  const topAff = typeof runResult.topLead?.affinity === 'number'
    ? runResult.topLead.affinity.toFixed(1)
    : '—';
  const snapshot = {
    runId: runResult.runId,
    label: runResult.pdbId || runResult.target || 'RUN',
    pdbId: runResult.pdbId || '',
    topAffinity: topAff,
    runResult: structuredClone(runResult),
    targetPdbText: state.currentTargetPdbText || null,
    provenance: runResult.provenance || 'SIMULATED',
    timestamp: runResult.timestamp || new Date().toISOString()
  };

  state.runHistory = [snapshot, ...(state.runHistory || []).filter(r => r.runId !== snapshot.runId)].slice(0, 3);

  try {
    const lite = state.runHistory.map(r => ({
      runId: r.runId,
      label: r.label,
      pdbId: r.pdbId,
      topAffinity: r.topAffinity,
      provenance: r.provenance,
      timestamp: r.timestamp
    }));
    sessionStorage.setItem('bionemo_run_history_lite', JSON.stringify(lite));
  } catch (_) {}
}

export function renderRunHistoryStrip() {
  const details = document.getElementById('runHistoryDetails');
  const summary = document.getElementById('runHistorySummary');
  const strip = document.getElementById('runHistoryStrip');
  if (!strip) return;
  const list = state.runHistory || [];
  if (list.length === 0) {
    strip.classList.add('hidden');
    strip.textContent = '';
    if (details) {
      details.classList.add('hidden');
      details.open = false;
    }
    return;
  }
  if (details) {
    details.classList.remove('hidden');
    details.open = list.length >= 2;
  }
  if (summary) summary.textContent = `Recent runs (${list.length})`;
  strip.classList.remove('hidden');
  strip.textContent = '';
  for (const item of list) {
    const isActive = item.runId === state.runId;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.setAttribute('data-action', 'restore-run-history');
    btn.setAttribute('data-arg', item.runId);
    btn.setAttribute('aria-pressed', isActive ? 'true' : 'false');
    btn.className = `px-2.5 py-1 rounded-md text-xs font-mono tabular-nums border transition-colors ${
      isActive
        ? 'border-[var(--color-signal-green-border)] bg-[var(--color-signal-green-tint)] text-[var(--color-signal-green)] font-medium'
        : 'border-surface-border text-ink-secondary hover:bg-[var(--color-surface-elevated)]'
    }`;
    btn.textContent = `${item.label} · ${item.topAffinity}`;
    strip.appendChild(btn);
  }
}

export function restoreRunFromHistory(runId) {
  const entry = (state.runHistory || []).find(r => r.runId === runId);
  if (!entry || !entry.runResult) return;

  state.runId = entry.runId;
  state.activeRunResult = structuredClone(entry.runResult);
  if (typeof window !== 'undefined') window.activeRunResult = state.activeRunResult;
  state.currentLeads = state.activeRunResult.leads || [];
  state.currentTargetPdbText = entry.targetPdbText || state.currentTargetPdbText;
  state.leadBaselines.clear();
  state.selectedLeadId = state.currentLeads[0]?.id || null;
  state.selectedPoseIndex = 0;
  state.leadRevision = 0;

  updateKpisFromLeads(state.currentLeads);
  renderLeads();
  try {
    renderPareto();
  } catch (_) {}
  renderRunHistoryStrip();
  showToast(`Restored run ${entry.label} (${entry.topAffinity} kcal/mol).`);
}

if (typeof window !== 'undefined') {
  window.addEventListener('bionemo:pose-changed', (ev) => {
    const detail = ev?.detail || {};
    const idx = Number(detail.poseIndex || 0);
    const pose = detail.pose || null;
    const lead = state.currentSelectedLead;
    if (!lead || detail.leadId !== lead.id) return;

    document.querySelectorAll('[data-action="select-docked-pose"]').forEach((btn, bIdx) => {
      const active = bIdx === idx;
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
      btn.classList.toggle('border-[var(--color-signal-green-border)]', active);
      btn.classList.toggle('bg-[var(--color-signal-green-tint)]', active);
      btn.classList.toggle('text-[var(--color-signal-green)]', active);
    });

    const contactsEl = document.getElementById('contactsContainer');
    const poseContacts = Array.isArray(pose?.interaction_contacts)
      ? pose.interaction_contacts
      : (lead.interaction_contacts || []);
    if (contactsEl && Array.isArray(poseContacts)) {
      const chipWrap = contactsEl.querySelector('.flex.flex-wrap');
      if (chipWrap) {
        chipWrap.textContent = '';
        poseContacts.slice(0, 8).forEach((c, cIdx) => {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.setAttribute('data-action', 'focus-contact');
          btn.setAttribute('data-arg', String(cIdx));
          btn.setAttribute('data-contact-index', String(cIdx));
          btn.className = 'px-2 py-1 text-[11px] font-mono rounded-md border border-surface-border bg-[var(--color-surface)] hover:bg-[var(--color-surface-elevated)] text-ink-secondary transition-colors';
          btn.textContent = `${c.type || 'Contact'}: ${c.residue || ''} (${Number(c.distance_a || 0).toFixed(2)}Å)`;
          chipWrap.appendChild(btn);
        });
      }
    }

    const plausEl = document.getElementById('posePlausibilityContainer');
    const pv = pose?.pose_validation && typeof pose.pose_validation === 'object' ? pose.pose_validation : lead.pose_validation;
    if (plausEl && pv && typeof pv === 'object') {
      const statusSpan = plausEl.querySelector('span.font-mono');
      if (statusSpan) {
        statusSpan.className = `font-mono text-[11px] ${pv.passes_all ? 'text-[var(--color-signal-green)]' : 'text-[var(--color-amber-warn)]'}`;
        statusSpan.textContent = pv.passes_all ? 'PLAUSIBLE' : 'REVIEW';
      }
      const pillsWrap = plausEl.querySelector('.flex.flex-wrap');
      if (pillsWrap) {
        pillsWrap.textContent = '';
        const makeItem = (text, colorVar) => {
          const s = document.createElement('span');
          if (colorVar) s.style.color = colorVar;
          s.textContent = text;
          return s;
        };
        pillsWrap.appendChild(makeItem(`${pv.bond_geometry_pass ? '✓' : '✗'} Bonds`, pv.bond_geometry_pass ? 'var(--color-signal-green)' : 'var(--color-crimson-fail)'));
        pillsWrap.appendChild(makeItem(`${pv.receptor_clash_pass ? '✓' : '✗'} Clashes (${Number(pv.receptor_clash_count || 0)})`, pv.receptor_clash_pass ? 'var(--color-signal-green)' : 'var(--color-crimson-fail)'));
        pillsWrap.appendChild(makeItem(`${pv.planarity_pass ? '✓' : '✗'} Planarity`, pv.planarity_pass ? 'var(--color-signal-green)' : 'var(--color-crimson-fail)'));
        const strainTxt = pv.strain_energy_kcal_mol !== null && pv.strain_energy_kcal_mol !== undefined
          ? `${Number(pv.strain_energy_kcal_mol).toFixed(1)} kcal/mol`
          : 'N/A';
        pillsWrap.appendChild(makeItem(`ΔE ${strainTxt}`, 'var(--color-ink-secondary)'));
        if (pv.covalent_proximity) {
          pillsWrap.appendChild(makeItem('Covalent prox.', 'var(--color-amber-warn)'));
        }
      }
    }
  });
}

function renderRetroNodeList(node, esc) {
  if (!node || typeof node !== 'object') return '';
  const smi = esc(String(node.smiles || '').slice(0, 36));
  const rxn = esc(node.reaction_type || 'Step');
  const status = esc(node.status || 'Disconnection Step');
  const isTerminal = !Array.isArray(node.children) || node.children.length === 0;
  const childrenHtml = isTerminal
    ? ''
    : `<ul>${node.children.map(c => renderRetroNodeList(c, esc)).join('')}</ul>`;
  return `
    <li>
      <div class="retro-node ${isTerminal ? 'retro-terminal' : ''}">
        <div class="font-mono text-[11.5px] text-ink-primary break-all">${smi || 'Fragment'}</div>
        <div class="text-[11.5px] font-medium ${isTerminal ? 'text-[var(--color-amber-warn)]' : 'text-[var(--color-signal-green)]'}">${rxn}</div>
        <div class="text-[11px] text-ink-muted">${status}</div>
      </div>
      ${childrenHtml}
    </li>`;
}

function renderRetroTreeMarkup(tree, esc) {
  if (!tree || typeof tree !== 'object' || !tree.smiles) return '';
  return `<div class="retro-tree-wrap overflow-x-auto pb-2 mb-2"><ul class="retro-tree">${renderRetroNodeList(tree, esc)}</ul></div>`;
}

export function switchTab(tab) {
  ['windows', 'unix', 'docker', 'compare'].forEach(t => {
    const pane = document.getElementById('pane-' + t);
    const tabEl = document.getElementById('tab-' + t);
    if (pane) pane.classList.toggle('hidden', t !== tab);
    if (tabEl) tabEl.classList.toggle('active', t === tab);
  });
}

export async function copyCode(elId, btn) {
  const el = document.getElementById(elId);
  if (!el) return;
  if (await copyToClipboard(el.textContent || '')) {
    if (btn) {
      btn.textContent = 'Copied!';
      setTimeout(() => { btn.textContent = 'Copy'; }, 2000);
    }
    showToast('Copied to clipboard.');
  }
}

export function showToast(msg) {
  showPopoverToast(document.getElementById('toast'), msg || 'Copied to clipboard.', 2800);
}

export function sleep(ms) {
  return new Promise(r => setTimeout(r, ms));
}

let lastProvenanceReceipt = null;

export function updateProvenanceBanner(provenance) {
  lastProvenanceReceipt = provenance;
  const banner = document.getElementById('provenanceBanner');
  if (!banner) return;
  const dot = document.getElementById('provenanceDot');
  const badge = document.getElementById('provenanceBadge');
  const detail = document.getElementById('provenanceDetail');

  const isLive = provenance && provenance.mode === 'LIVE_NVIDIA_NIM';
  if (isLive) {
    banner.className = 'flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 py-2 mb-2 border-y border-surface-border text-xs';
    if (dot) dot.className = 'hidden';
    if (badge) {
      badge.className = 'font-medium text-[var(--color-signal-green)]';
      badge.textContent = 'LIVE · NVIDIA NIM BACKEND';
    }
    if (detail) {
      const host = provenance.backend_host || '127.0.0.1';
      const ms = provenance.elapsed_ms || 0;
      const ts = provenance.timestamp_utc ? new Date(provenance.timestamp_utc).toLocaleTimeString() : '';
      detail.textContent = `${host} · ${ms}ms · ${ts}`;
    }
  } else {
    banner.className = 'flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 py-2 mb-2 border-y border-surface-border text-xs';
    if (dot) dot.className = 'hidden';
    if (badge) {
      badge.className = 'font-medium text-[var(--color-amber-warn)]';
      badge.textContent = 'OFFLINE DEMO · CLIENT SIMULATION (NOT LIVE NIM)';
    }
    if (detail) {
      detail.textContent = 'Local simulation; metrics illustrative.';
    }
  }
}

export function openRawReceiptModal() {
  const modal = document.getElementById('rawReceiptModal');
  const content = document.getElementById('rawReceiptContent');
  if (!modal || !content) return;
  const receipt = {
    ...(lastProvenanceReceipt || {
      mode: 'OFFLINE_DEMO',
      provenance: 'SIMULATED',
      backend_host: window.location.hostname || 'localhost',
      client_env: navigator.userAgent,
      timestamp_utc: new Date().toISOString(),
      notice: 'No live NIM backend response received yet. Running in offline client demo mode.'
    }),
    council_provenance: state.activeRunResult?.council_provenance || null,
    resistance_telemetry: state.latestResistanceData
      ? {
          scoring_method: state.latestResistanceData.scoring_method || null,
          embedding_delta_metric: state.latestResistanceData.embedding_delta_metric ?? null,
          nim_request_id: state.latestResistanceData.nim_request_id || null
        }
      : null
  };
  content.textContent = JSON.stringify(receipt, null, 2);
  openModalDialog(modal);
}

export function closeRawReceiptModal() {
  closeModalDialog(document.getElementById('rawReceiptModal'));
}

export async function copyRawReceiptJson() {
  const content = document.getElementById('rawReceiptContent');
  const btnText = document.getElementById('copyReceiptBtnText');
  if (!content) return;
  if (await copyToClipboard(content.textContent || '')) {
    if (btnText) {
      btnText.textContent = 'Copied!';
      setTimeout(() => { btnText.textContent = 'Copy JSON'; }, 2000);
    }
  }
}

export function exportActiveRunJson() {
  const ctx = buildExportContext();
  const payload = {
    schema_version: ctx.schema_version,
    software_version: ctx.software_version,
    exported_at: ctx.exported_at,
    run_id: ctx.run_id,
    target_metadata: ctx.target_metadata,
    provenance: ctx.provenance,
    council_provenance: state.activeRunResult?.council_provenance || null,
    resistance_telemetry: state.latestResistanceData
      ? {
          scoring_method: state.latestResistanceData.scoring_method || null,
          embedding_delta_metric: state.latestResistanceData.embedding_delta_metric ?? null,
          nim_request_id: state.latestResistanceData.nim_request_id || null
        }
      : null,
    is_static_demo: ctx.is_static_demo,
    kpis: ctx.kpis,
    selected_lead_id: ctx.selectedLeadId,
    lead_revision: ctx.leadRevision,
    leads: ctx.leads,
    retrosynthesis: ctx.retrosynthesis,
    baseline_diffs: ctx.baseline_diffs,
    legal_notice: ctx.legal_notice
  };

  const jsonStr = JSON.stringify(
    payload,
    (_k, v) => (typeof v === 'number' && !Number.isFinite(v) ? null : v),
    2
  );
  const filename = buildExportFilename(ctx, 'run', 'json');
  downloadBlob(jsonStr, filename, 'application/json');
  showToast('Exported v2.3.0 discovery run JSON.');
}
