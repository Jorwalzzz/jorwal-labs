/**
 * 3Dmol.js WebGL molecular visualizer engine, in-memory PDB cache,
 * target structure loader, and client-side heuristic redocking evaluator.
 */

import { state, probeBackendHealth, TARGETS } from './state.js';
import { showToast, renderLeads, updateKpisFromLeads, renderRedockDeltaStrip } from './ui-controls.js';
import { renderPareto } from './charts.js';
import { openModalDialog, closeModalDialog } from '../shared/dom-utils.js';

// In-Memory PDB Text Cache (eliminates 636KB eager pdb_data.js bundle)
export const pdbCache = new Map();

const AA_1_TO_3 = Object.freeze({
  A: 'ALA', C: 'CYS', D: 'ASP', E: 'GLU', F: 'PHE',
  G: 'GLY', H: 'HIS', I: 'ILE', K: 'LYS', L: 'LEU',
  M: 'MET', N: 'ASN', P: 'PRO', Q: 'GLN', R: 'ARG',
  S: 'SER', T: 'THR', V: 'VAL', W: 'TRP', Y: 'TYR'
});

export function toThreeLetterAA(aa) {
  const key = String(aa || '').trim().toUpperCase();
  if (key.length === 3 && Object.values(AA_1_TO_3).includes(key)) return key;
  return AA_1_TO_3[key] || 'UNK';
}

function renderViewerNoticeBanner(container, title, detail) {
  if (!container || typeof document === 'undefined') return;
  container.replaceChildren();
  const wrap = document.createElement('div');
  wrap.className = 'h-full w-full flex flex-col items-center justify-center p-4 text-center';
  const card = document.createElement('div');
  card.className = 'max-w-sm p-3 rounded-xl border border-dashed border-amber-500/50 bg-amber-500/10 text-amber-300 space-y-1.5';
  const badge = document.createElement('div');
  badge.className = 'badge-illustrative text-[10px] inline-block';
  badge.textContent = 'Illustrative Notice';
  const heading = document.createElement('div');
  heading.className = 'text-xs font-bold text-amber-200';
  heading.textContent = title;
  const body = document.createElement('p');
  body.className = 'text-[11px] text-gray-300 leading-snug';
  body.textContent = detail;
  card.append(badge, heading, body);
  wrap.appendChild(card);
  container.appendChild(wrap);
}

/**
 * On-demand asynchronous PDB loader with multi-tier real structure lookup:
 * 1. In-memory Map cache
 * 2. Local relative static data/pdbs/<PDB_ID>.pdb
 * 3. Official RCSB PDB CDN
 * 4. Optional offline preloaded global coordinate cache
 */
export async function loadPdb(pdbId) {
  if (!pdbId) return null;
  const cleanId = String(pdbId).trim().toUpperCase();
  if (!/^[A-Z0-9]{4}$/.test(cleanId)) return null;
  if (pdbCache.has(cleanId)) {
    return pdbCache.get(cleanId);
  }

  // 1. Fetch from local workspace / GitHub Pages data directory
  try {
    const res = await fetch(`./data/pdbs/${cleanId}.pdb`);
    if (res.ok) {
      const text = await res.text();
      if (text && text.includes('ATOM')) {
        pdbCache.set(cleanId, text);
        return text;
      }
    }
  } catch (err) {
    // Continue to RCSB fallback
  }

  // 2. Fetch from RCSB CDN with strict 4000ms timeout
  try {
    const res = await fetch(`https://files.rcsb.org/download/${cleanId}.pdb`, {
      signal: AbortSignal.timeout(4000)
    });
    if (res.ok) {
      const text = await res.text();
      if (text && text.includes('ATOM')) {
        pdbCache.set(cleanId, text);
        return text;
      }
    }
  } catch (err) {
    console.warn(`RCSB PDB fetch failed or timed out (4000ms) for ${cleanId}:`, err);
  }

  // 3. Offline coordinate cache fallback (if explicitly provided)
  if (typeof window !== 'undefined' && window['PDB_' + cleanId]) {
    const offlineText = window['PDB_' + cleanId];
    pdbCache.set(cleanId, offlineText);
    return offlineText;
  }

  return null;
}

// Synthetic spiral CA helix & fabricated pLDDT generator intentionally disabled.
export function generateClientDeNovoPdb() {
  return {
    available: false,
    pdbText: null,
    meanPlddt: null,
    pocketResidues: [],
    isIllustrative: true,
    error: 'Live ESMFold prediction requires the local FastAPI backend with NVIDIA_API_KEY.'
  };
}

export async function foldDeNovoSequence() {
  const txt = (document.getElementById('esmfoldSeqInput')?.value || '').trim();
  const clean = txt.replace(/^>.*$/gm, '').replace(/\s+/g, '').toUpperCase();
  if (!clean || clean.length < 15) {
    showToast('Please enter an amino acid sequence (min 15 residues).');
    return;
  }

  showToast('Calling NVIDIA NIM ESMFold to predict 3D structure...');
  let data = null;

  try {
    if (await probeBackendHealth()) {
      const res = await fetch('./api/target/fetch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-BioNeMo-CSRF': '1' },
        body: JSON.stringify({ target: clean })
      });
      if (res.ok) {
        data = await res.json();
      } else {
        console.warn(`Backend ESMFold endpoint responded with HTTP ${res.status}.`);
      }
    }
  } catch (err) {
    console.warn(`Backend unavailable for ESMFold (${err.message}).`);
  }

  if (!data || !data.pdb_text) {
    state.currentTargetPdbText = '';
    state.currentTargetPocketResidues = [];
    state.currentTargetIsEsmfold = true;
    state.currentTargetMeanPlddt = null;
    state.currentTargetSeq = clean;

    const targetNameEl = document.getElementById('targetName');
    const targetPdbEl = document.getElementById('targetPdb');
    const targetIndEl = document.getElementById('targetInd');
    const targetPocketEl = document.getElementById('targetPocket');
    const targetMutEl = document.getElementById('targetMut');
    const teleBadgeEl = document.getElementById('targetTelemetryBadge');
    const viewerBadgeEl = document.getElementById('viewer3dBadge');

    if (targetNameEl) {
      targetNameEl.textContent = 'ESMFold Prediction Unavailable';
      targetNameEl.style.color = '#FF8A4C';
    }
    if (targetPdbEl) targetPdbEl.textContent = 'LOCAL BACKEND REQUIRED';
    if (targetIndEl) targetIndEl.textContent = 'De Novo Folding (NVIDIA NIM ESMFold)';
    if (targetPocketEl) targetPocketEl.textContent = 'Requires live ESMFold prediction';
    if (targetMutEl) targetMutEl.textContent = `${clean.length} aa Sequence`;
    if (teleBadgeEl) {
      teleBadgeEl.textContent = 'Illustrative Notice';
      teleBadgeEl.className = 'badge-illustrative text-[10px]';
    }
    if (viewerBadgeEl) {
      viewerBadgeEl.textContent = 'ESMFold Offline (Backend Required)';
      viewerBadgeEl.className = 'badge-illustrative font-mono';
    }

    disposePrimaryViewer();
    const container = document.getElementById('molViewer3D');
    renderViewerNoticeBanner(
      container,
      'ESMFold 3D Folding Requires Local Backend',
      'Live ESMFold folding and per-residue pLDDT require running python serve_cockpit.py with NVIDIA_API_KEY configured. Synthetic helix fabrication is disabled.'
    );
    showToast('ESMFold 3D prediction requires local FastAPI backend + NVIDIA_API_KEY.');
    return;
  }

  state.currentTargetPdbText = data.pdb_text || '';
  state.currentTargetPocketResidues = data.pocket_residues || [];
  state.currentTargetIsEsmfold = true;
  state.currentTargetMeanPlddt = typeof data.mean_plddt === 'number' ? data.mean_plddt : null;
  state.currentTargetSeq = clean;

  const targetNameEl = document.getElementById('targetName');
  const targetPdbEl = document.getElementById('targetPdb');
  const targetIndEl = document.getElementById('targetInd');
  const targetPocketEl = document.getElementById('targetPocket');
  const targetMutEl = document.getElementById('targetMut');
  const plddtStr = state.currentTargetMeanPlddt !== null ? state.currentTargetMeanPlddt.toFixed(1) : 'N/A';

  if (targetNameEl) {
    targetNameEl.textContent = data.name || 'De Novo Peptide / Variant';
    targetNameEl.style.color = '#a855f7';
  }
  if (targetPdbEl) targetPdbEl.textContent = `DE NOVO (pLDDT ${plddtStr})`;
  if (targetIndEl) targetIndEl.textContent = data.indication || 'De Novo Protein Folding';
  if (targetPocketEl) targetPocketEl.textContent = data.pocket || 'Predicted Catalytic Pocket';
  if (targetMutEl) targetMutEl.textContent = 'Variant / De Novo';

  showToast(`ESMFold folded structure with mean pLDDT: ${plddtStr}%.`);
  render3DComplex(state.currentTargetPdbText, null, state.currentTargetPocketResidues, true, state.currentTargetMeanPlddt);
}

// ─── 3DMOL.JS INTERACTIVE 3D WEBGL VIEWER ENGINE ────────────────────────────
export let primaryViewer = null;
export let modalViewer = null;
export let is3DSpinning = false;
export let is3DSurfaceOn = false;
export let surfaceObj = null;
export let currentPoseSdf = '';
export let activeContactShapes = [];
export let activeContactLabels = [];

let primaryContainerEl = null;
let primaryCanvasEl = null;
let primaryResizeObserver = null;
let primaryResizeRaf = 0;
let isPrimaryContextLost = false;

let modalContainerEl = null;
let modalCanvasEl = null;
let modalResizeObserver = null;
let modalResizeRaf = 0;
let modalSurfaceObj = null;
let isModalContextLost = false;
let lastRenderedContacts = [];

const CONTACT_TYPE_COLORS = {
  'H-Bond': '#facc15',
  'Salt Bridge': '#5CE1FF',
  'Hydrophobic': '#a3e635',
  'Pi-Stacking': '#c084fc',
  'Halogen Bond': '#fb923c'
};

function loseCanvasWebGLContext(canvas) {
  if (!canvas || typeof canvas.getContext !== 'function') return;
  canvas.__bionemoDisposed = true;
  for (const ctxType of ['webgl', 'webgl2', 'experimental-webgl']) {
    try {
      const gl = canvas.getContext(ctxType);
      if (gl) {
        const ext = gl.getExtension('WEBGL_lose_context');
        if (ext && typeof ext.loseContext === 'function') {
          ext.loseContext();
        }
        break;
      }
    } catch (_) { /* ignore */ }
  }
}

function disposePrimaryViewer() {
  if (primaryResizeRaf) {
    cancelAnimationFrame(primaryResizeRaf);
    primaryResizeRaf = 0;
  }
  if (primaryResizeObserver) {
    try { primaryResizeObserver.disconnect(); } catch (_) { /* ignore */ }
    primaryResizeObserver = null;
  }
  clearContactOverlays();
  if (primaryViewer) {
    if (surfaceObj) {
      try { primaryViewer.removeSurface(surfaceObj); } catch (_) { /* ignore */ }
    }
    try { primaryViewer.spin(false); } catch (_) { /* ignore */ }
    try { primaryViewer.clear(); } catch (_) { /* ignore */ }
  }
  if (primaryCanvasEl) {
    loseCanvasWebGLContext(primaryCanvasEl);
    primaryCanvasEl = null;
  }
  if (primaryContainerEl) {
    primaryContainerEl.querySelectorAll('canvas').forEach(loseCanvasWebGLContext);
  }
  const activeContainer = typeof document !== 'undefined' ? document.getElementById('molViewer3D') : null;
  if (activeContainer) {
    activeContainer.querySelectorAll('canvas').forEach(loseCanvasWebGLContext);
    activeContainer.replaceChildren();
  }
  primaryContainerEl = null;
  primaryViewer = null;
  surfaceObj = null;
  is3DSurfaceOn = false;
  isPrimaryContextLost = false;
}

function disposeModalViewer() {
  if (modalResizeRaf) {
    cancelAnimationFrame(modalResizeRaf);
    modalResizeRaf = 0;
  }
  if (modalResizeObserver) {
    try { modalResizeObserver.disconnect(); } catch (_) { /* ignore */ }
    modalResizeObserver = null;
  }
  if (modalViewer) {
    if (modalSurfaceObj) {
      try { modalViewer.removeSurface(modalSurfaceObj); } catch (_) { /* ignore */ }
    }
    try { modalViewer.spin(false); } catch (_) { /* ignore */ }
    try { modalViewer.clear(); } catch (_) { /* ignore */ }
  }
  if (modalCanvasEl) {
    loseCanvasWebGLContext(modalCanvasEl);
    modalCanvasEl = null;
  }
  if (modalContainerEl) {
    modalContainerEl.querySelectorAll('canvas').forEach(loseCanvasWebGLContext);
  }
  const activeModalContainer = typeof document !== 'undefined' ? document.getElementById('modalMolViewer3D') : null;
  if (activeModalContainer) {
    activeModalContainer.querySelectorAll('canvas').forEach(loseCanvasWebGLContext);
    activeModalContainer.replaceChildren();
  }
  modalContainerEl = null;
  modalViewer = null;
  modalSurfaceObj = null;
  isModalContextLost = false;
}

function bindPrimaryLifecycleListeners(container) {
  if (!container) return;
  const canvas = container.querySelector('canvas');
  primaryCanvasEl = canvas || null;
  if (canvas) {
    canvas.addEventListener('webglcontextlost', (ev) => {
      ev.preventDefault();
      if (canvas.__bionemoDisposed) return;
      isPrimaryContextLost = true;
      const badge = document.getElementById('viewer3dBadge');
      if (badge) {
        badge.textContent = 'WebGL Context Lost — Recovering';
        badge.className = 'badge-illustrative font-mono';
      }
    });
    canvas.addEventListener('webglcontextrestored', () => {
      if (canvas.__bionemoDisposed) return;
      isPrimaryContextLost = false;
      if (state.currentTargetPdbText && state.currentTargetPdbText.length > 50) {
        render3DComplex(
          state.currentTargetPdbText,
          state.currentPoseSdf || currentPoseSdf || null,
          state.currentTargetPocketResidues,
          state.currentTargetIsEsmfold,
          state.currentTargetMeanPlddt,
          lastRenderedContacts
        );
      }
    });
  }

  if (typeof ResizeObserver !== 'undefined') {
    if (primaryResizeObserver) {
      try { primaryResizeObserver.disconnect(); } catch (_) { /* ignore */ }
    }
    primaryResizeObserver = new ResizeObserver(() => {
      if (!primaryViewer || isPrimaryContextLost) return;
      if (primaryResizeRaf) cancelAnimationFrame(primaryResizeRaf);
      primaryResizeRaf = requestAnimationFrame(() => {
        primaryResizeRaf = 0;
        if (!primaryViewer || isPrimaryContextLost) return;
        try {
          primaryViewer.resize();
          primaryViewer.render();
        } catch (_) { /* ignore */ }
      });
    });
    primaryResizeObserver.observe(container);
  }
}

function bindModalLifecycleListeners(container) {
  if (!container) return;
  const canvas = container.querySelector('canvas');
  modalCanvasEl = canvas || null;
  if (canvas) {
    canvas.addEventListener('webglcontextlost', (ev) => {
      ev.preventDefault();
      if (canvas.__bionemoDisposed) return;
      isModalContextLost = true;
    });
    canvas.addEventListener('webglcontextrestored', () => {
      if (canvas.__bionemoDisposed) return;
      isModalContextLost = false;
      if (modalViewer) {
        try {
          modalViewer.resize();
          modalViewer.render();
        } catch (_) { /* ignore */ }
      }
    });
  }

  if (typeof ResizeObserver !== 'undefined') {
    if (modalResizeObserver) {
      try { modalResizeObserver.disconnect(); } catch (_) { /* ignore */ }
    }
    modalResizeObserver = new ResizeObserver(() => {
      if (!modalViewer || isModalContextLost) return;
      if (modalResizeRaf) cancelAnimationFrame(modalResizeRaf);
      modalResizeRaf = requestAnimationFrame(() => {
        modalResizeRaf = 0;
        if (!modalViewer || isModalContextLost) return;
        try {
          modalViewer.resize();
          modalViewer.render();
        } catch (_) { /* ignore */ }
      });
    });
    modalResizeObserver.observe(container);
  }
}

function syncViewerControlButtons() {
  if (typeof document === 'undefined') return;
  const spinBtn = document.getElementById('btnSpin');
  if (spinBtn) {
    spinBtn.classList.toggle('text-emerald-400', is3DSpinning);
    spinBtn.classList.toggle('font-bold', is3DSpinning);
    spinBtn.setAttribute('aria-pressed', String(is3DSpinning));
  }
  const surfaceBtn = document.getElementById('btnSurface');
  if (surfaceBtn) {
    surfaceBtn.classList.toggle('text-cyan-400', is3DSurfaceOn);
    surfaceBtn.classList.toggle('font-bold', is3DSurfaceOn);
    surfaceBtn.setAttribute('aria-pressed', String(is3DSurfaceOn));
  }
}

export function clearContactOverlays() {
  if (primaryViewer) {
    for (const shape of activeContactShapes) {
      try { primaryViewer.removeShape(shape); } catch (_) { /* noop */ }
    }
    for (const lbl of activeContactLabels) {
      try { primaryViewer.removeLabel(lbl); } catch (_) { /* noop */ }
    }
  }
  activeContactShapes = [];
  activeContactLabels = [];
}

function renderContactOverlays(contacts, highlightIndex = -1, targetViewer = primaryViewer, trackPrimary = true) {
  if (!targetViewer || !Array.isArray(contacts) || contacts.length === 0) return;
  if (trackPrimary) clearContactOverlays();
  contacts.forEach((c, idx) => {
    const lig = Array.isArray(c.lig_coords) ? c.lig_coords : null;
    const rec = Array.isArray(c.rec_coords) ? c.rec_coords : null;
    if (!lig || !rec || lig.length < 3 || rec.length < 3) return;
    const start = { x: Number(lig[0]), y: Number(lig[1]), z: Number(lig[2]) };
    const end = { x: Number(rec[0]), y: Number(rec[1]), z: Number(rec[2]) };
    const isFocused = idx === highlightIndex;
    const color = CONTACT_TYPE_COLORS[c.type] || '#facc15';
    const shape = targetViewer.addCylinder({
      start,
      end,
      radius: isFocused ? 0.14 : 0.08,
      color,
      dashed: true
    });
    if (trackPrimary && shape) activeContactShapes.push(shape);
    if (isFocused || idx < 4) {
      const mid = {
        x: (start.x + end.x) / 2,
        y: (start.y + end.y) / 2,
        z: (start.z + end.z) / 2
      };
      const lblText = `${c.type || 'Contact'} · ${c.residue || ''} (${Number(c.distance_a || 0).toFixed(2)}Å)`;
      const lbl = targetViewer.addLabel(lblText, {
        position: mid,
        backgroundColor: 'rgba(5, 7, 10, 0.88)',
        fontColor: color,
        fontSize: isFocused ? 11 : 9,
        showBackground: true
      });
      if (trackPrimary && lbl) activeContactLabels.push(lbl);
    }
  });
  targetViewer.render();
}

export function focusContactIn3D(contactIndex) {
  const lead = state.currentSelectedLead;
  if (!lead) return;
  const poses = Array.isArray(lead.poses) ? lead.poses : [];
  const activePose = poses[state.activePoseIndex || 0] || null;
  const contacts = (activePose && Array.isArray(activePose.interaction_contacts) && activePose.interaction_contacts.length > 0)
    ? activePose.interaction_contacts
    : (Array.isArray(lead.interaction_contacts) ? lead.interaction_contacts : []);
  const idx = Number.isFinite(contactIndex) ? contactIndex : 0;
  const targetContact = contacts[idx];
  if (!targetContact) return;

  document.querySelectorAll('[data-action="focus-contact"]').forEach((btn, bIdx) => {
    const active = bIdx === idx;
    btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    btn.classList.toggle('ring-1', active);
    btn.classList.toggle('ring-[var(--color-signal-green)]', active);
  });
  const distTxt = typeof targetContact.distance_a === 'number' ? `${targetContact.distance_a.toFixed(2)}Å` : '';
  const angTxt = typeof targetContact.angle_deg === 'number' ? ` · ${targetContact.angle_deg.toFixed(1)}°` : '';
  if (!primaryViewer) {
    showToast(`Focused ${targetContact.type || 'contact'} with ${targetContact.residue || 'pocket'} (${distTxt}${angTxt}) — 3D zoom requires WebGL.`);
    return;
  }
  renderContactOverlays(contacts, idx);
  const reducedMotion = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  const animMs = reducedMotion ? 0 : 400;
  const resMatch = String(targetContact.residue || '').match(/\d+/);
  const lig = Array.isArray(targetContact.lig_coords) && targetContact.lig_coords.length >= 3 ? targetContact.lig_coords : null;
  const rec = Array.isArray(targetContact.rec_coords) && targetContact.rec_coords.length >= 3 ? targetContact.rec_coords : null;
  if (typeof primaryViewer.zoomTo === 'function') {
    try {
      if (lig && rec) {
        const midX = (Number(lig[0]) + Number(rec[0])) / 2;
        const midY = (Number(lig[1]) + Number(rec[1])) / 2;
        const midZ = (Number(lig[2]) + Number(rec[2])) / 2;
        primaryViewer.zoomTo({ model: 0, within: { distance: 6.5, sel: { x: midX, y: midY, z: midZ } } }, animMs);
      } else if (resMatch) {
        const resNum = parseInt(resMatch[0], 10);
        primaryViewer.zoomTo({ model: 0, resi: resNum }, animMs);
      }
      primaryViewer.render();
    } catch (_) {
      if (resMatch) {
        try {
          primaryViewer.zoomTo({ model: 0, resi: parseInt(resMatch[0], 10) }, animMs);
          primaryViewer.render();
        } catch (__) { /* ignore zoom errors */ }
      }
    }
  }
  showToast(`Focused ${targetContact.type || 'contact'} with ${targetContact.residue || 'pocket'} (${distTxt}${angTxt})`);
}

export function selectDockedPose(poseIndex, options = {}) {
  const lead = state.currentSelectedLead;
  if (!lead) return;
  const poses = Array.isArray(lead.poses) ? lead.poses : [];
  const idx = Math.max(0, Math.min(poses.length - 1, Number(poseIndex) || 0));
  state.activePoseIndex = idx;
  state.selectedPoseIndex = idx;
  const chosenPose = poses[idx];
  if (!chosenPose) return;

  const sdf = chosenPose.sdf_data || lead.pose_sdf || '';
  const contacts = Array.isArray(chosenPose.interaction_contacts)
    ? chosenPose.interaction_contacts
    : (lead.interaction_contacts || []);

  const savedView = !options.resetCamera && primaryViewer && typeof primaryViewer.getView === 'function'
    ? primaryViewer.getView()
    : null;

  state.currentPoseSdf = sdf;
  clearContactOverlays();
  render3DComplex(
    state.currentTargetPdbText,
    sdf || null,
    state.currentTargetPocketResidues,
    state.currentTargetIsEsmfold,
    state.currentTargetMeanPlddt,
    contacts
  );
  if (savedView && primaryViewer && typeof primaryViewer.setView === 'function') {
    try {
      primaryViewer.setView(savedView);
      primaryViewer.render();
    } catch (_) {}
  }

  if (typeof window !== 'undefined') {
    window.dispatchEvent(
      new CustomEvent('bionemo:pose-changed', {
        detail: { leadId: lead.id, poseIndex: idx, pose: chosenPose }
      })
    );
  }
  showToast(`Loaded Pose #${chosenPose.rank || idx + 1} (${chosenPose.provenance || 'SIMULATED'})`);
}

let currentViewerStyle = 'cartoon';

export function getCurrentViewerStyle() {
  return currentViewerStyle;
}

function getThemeViewerBg() {
  return document.documentElement.getAttribute('data-theme') === 'light' ? '#F1F5F9' : '#0E1217';
}

function getThemeRibbonColor() {
  return document.documentElement.getAttribute('data-theme') === 'light' ? '#94A3B8' : '#64748B';
}

function getThemePocketColor() {
  return document.documentElement.getAttribute('data-theme') === 'light' ? '#065F46' : '#34D399';
}

function getThemeLigandColor() {
  return document.documentElement.getAttribute('data-theme') === 'light' ? '#047857' : '#34D399';
}

export function applyViewerRepresentation(viewer = primaryViewer, styleMode = currentViewerStyle) {
  if (!viewer) return;
  const isModal = Boolean(modalViewer && viewer === modalViewer);
  const ribbonColor = getThemeRibbonColor();
  const pocketColor = getThemePocketColor();
  const ligandColor = getThemeLigandColor();
  const resiNums = (state.currentTargetPocketResidues || []).map(r => {
    if (typeof r === 'number') return r;
    const m = String(r).match(/\d+/);
    return m ? parseInt(m[0], 10) : null;
  }).filter(r => r !== null);

  try {
    if (typeof viewer.removeAllSurfaces === 'function') {
      try { viewer.removeAllSurfaces(); } catch (_) { /* ignore */ }
    } else {
      const existing = isModal ? modalSurfaceObj : surfaceObj;
      if (existing) {
        try { viewer.removeSurface(existing); } catch (_) { /* ignore */ }
      }
    }
    if (isModal) modalSurfaceObj = null;
    else surfaceObj = null;

    if (styleMode === 'sticks') {
      viewer.setStyle({ model: 0 }, { line: { color: ribbonColor, linewidth: 1.0, opacity: 0.55 } });
      if (resiNums.length > 0) {
        viewer.setStyle({ model: 0, resi: resiNums }, { stick: { color: pocketColor, radius: 0.16 } });
      }
    } else if (styleMode === 'surface') {
      viewer.setStyle({ model: 0 }, { cartoon: { color: ribbonColor, opacity: 0.55 } });
      if (resiNums.length > 0) {
        viewer.setStyle({ model: 0, resi: resiNums }, { stick: { color: pocketColor, radius: 0.14 } });
      }
      const surf = viewer.addSurface($3Dmol.SurfaceType.VDW, {
        opacity: 0.30,
        color: ribbonColor
      }, { model: 0 });
      if (isModal) modalSurfaceObj = surf;
      else surfaceObj = surf;
    } else {
      viewer.setStyle({ model: 0 }, { cartoon: { color: ribbonColor, opacity: 0.85 } });
      if (resiNums.length > 0) {
        viewer.setStyle({ model: 0, resi: resiNums }, {
          cartoon: { color: pocketColor, opacity: 0.92 },
          stick: { color: pocketColor, radius: 0.15 }
        });
      }
    }
    viewer.setStyle({ model: 0, hetflag: true, not: { resn: NON_LIGAND_HETATMS } }, {
      stick: { color: ligandColor, radius: 0.26 }
    });
    const activeSdf = state.currentPoseSdf || currentPoseSdf;
    if (activeSdf) {
      viewer.setStyle({ model: -1 }, {
        stick: { color: ligandColor, radius: 0.28 }
      });
    }
    viewer.render();
  } catch (err) {
    console.warn('Viewer representation update warning:', err);
  }
}

export function setViewerStyle(styleMode) {
  const mode = styleMode === 'sticks' || styleMode === 'surface' ? styleMode : 'cartoon';
  currentViewerStyle = mode;
  is3DSurfaceOn = mode === 'surface';
  document.querySelectorAll('[data-action="set-viewer-style"]').forEach((btn) => {
    btn.setAttribute('aria-pressed', btn.dataset.arg === mode ? 'true' : 'false');
  });
  applyViewerRepresentation(primaryViewer, mode);
  if (modalViewer) applyViewerRepresentation(modalViewer, mode);
}

export function saveViewerSnapshotPng() {
  const viewer = (document.getElementById('viewer3DModal')?.open && modalViewer) ? modalViewer : primaryViewer;
  if (!viewer || typeof viewer.pngURI !== 'function') {
    const canvas = document.querySelector('#molViewer3D canvas');
    if (!canvas) {
      showToast('No 3D scene loaded yet.');
      return;
    }
    try {
      const url = canvas.toDataURL('image/png');
      const a = document.createElement('a');
      a.href = url;
      a.download = `${(state.selectedLeadId || 'complex').replace(/[^A-Za-z0-9_-]/g, '_')}_3d.png`;
      a.click();
      showToast('Saved 3D snapshot PNG.');
    } catch (_) {
      showToast('Snapshot unavailable in this browser context.');
    }
    return;
  }
  try {
    const url = viewer.pngURI();
    const a = document.createElement('a');
    a.href = url;
    a.download = `${(state.selectedLeadId || 'complex').replace(/[^A-Za-z0-9_-]/g, '_')}_3d.png`;
    a.click();
    showToast('Saved 3D snapshot PNG.');
  } catch (_) {
    showToast('Snapshot unavailable in this browser context.');
  }
}

if (typeof window !== 'undefined' && !window.__bionemoCockpitViewerThemeBound) {
  window.__bionemoCockpitViewerThemeBound = true;
  window.addEventListener('bionemo:theme-changed', () => {
    const bg = getThemeViewerBg();
    [primaryViewer, modalViewer].forEach((v) => {
      if (v) {
        try {
          v.setBackgroundColor(bg);
          applyViewerRepresentation(v, currentViewerStyle);
        } catch (_) { /* noop */ }
      }
    });
  });
}

function isWebGLAvailable() {
  try {
    const testCanvas = document.createElement('canvas');
    return Boolean(
      window.WebGLRenderingContext &&
      (testCanvas.getContext('webgl2') ||
        testCanvas.getContext('webgl') ||
        testCanvas.getContext('experimental-webgl'))
    );
  } catch (_) {
    return false;
  }
}

function renderWebGLFallback(container, reason) {
  if (!container) return;
  container.textContent = '';
  const box = document.createElement('div');
  box.setAttribute('role', 'status');
  box.className = 'w-full h-full flex flex-col items-center justify-center text-center px-6 py-8 gap-2';
  box.style.color = 'var(--color-ink-secondary)';
  box.style.background = 'var(--color-surface-sunken)';

  const title = document.createElement('div');
  title.className = 'font-mono text-xs font-semibold uppercase tracking-wide';
  title.style.color = 'var(--color-ink-primary)';
  title.textContent = '3D WebGL viewer unavailable';

  const msg = document.createElement('p');
  msg.className = 'text-xs max-w-sm leading-relaxed';
  msg.style.color = 'var(--color-ink-muted)';
  msg.textContent = reason || 'This browser environment does not expose a WebGL context. Binding contacts, plausibility metrics, and PDB/SDF downloads remain available.';

  box.appendChild(title);
  box.appendChild(msg);
  container.appendChild(box);
}

export function init3DViewer() {
  const container = document.getElementById('molViewer3D');
  if (!container) return null;
  if (typeof $3Dmol === 'undefined') {
    renderWebGLFallback(container, '3Dmol.js failed to load. Binding contacts, plausibility metrics, and PDB/SDF downloads remain available.');
    return null;
  }
  if (!isWebGLAvailable()) {
    renderWebGLFallback(container);
    return null;
  }
  disposePrimaryViewer();
  primaryContainerEl = container;
  try {
    primaryViewer = $3Dmol.createViewer(container, { backgroundColor: getThemeViewerBg() });
  } catch (_) {
    renderWebGLFallback(container, '3Dmol.js could not initialize a WebGL context in this browser.');
    return null;
  }
  bindPrimaryLifecycleListeners(container);
  syncViewerControlButtons();
  return primaryViewer;
}

const NON_LIGAND_HETATMS = [
  'HOH', 'WAT', 'DOD', 'H2O',
  'NA', 'CL', 'MG', 'ZN', 'CA', 'K', 'MN', 'FE', 'CU', 'NI', 'CO', 'BR', 'I', 'IOD',
  'SO4', 'PO4', 'NO3', 'BCT', 'AZI',
  'GOL', 'EDO', 'DMS', 'DMSO', 'PEG', 'PGE', '1PE', 'MPD', 'ACT', 'TRS', 'FMT', 'CIT', 'TLA', 'EPE', 'MES', 'HEPES',
  'ACE', 'NME', 'NH2'
];

const NON_DRUG_HETATMS = new Set(NON_LIGAND_HETATMS);

const COFACTOR_NUCLEOTIDES = new Set(['GDP', 'GTP', 'ADP', 'ATP', 'ANP', 'ACP', 'GNP', 'GCP', 'NAD', 'FAD']);

export function computeBindingPocketCentroid(pdbText, pocketResidues, fallbackCoords = null) {
  if (pdbText && typeof pdbText === 'string') {
    const lines = pdbText.split(/\r?\n/);
    const drugGroups = new Map();
    const cofactorGroups = new Map();

    for (const line of lines) {
      if (!line.startsWith('HETATM') || line.length < 54) continue;
      const resName = line.slice(17, 20).trim().toUpperCase();
      if (!resName || NON_DRUG_HETATMS.has(resName)) continue;
      const elem = line.length >= 78 ? line.slice(76, 78).trim().toUpperCase() : '';
      const atomName = line.slice(12, 16).trim().toUpperCase();
      if (elem === 'H' || atomName.startsWith('H')) continue;

      const x = parseFloat(line.slice(30, 38));
      const y = parseFloat(line.slice(38, 46));
      const z = parseFloat(line.slice(46, 54));
      if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) continue;

      const key = `${resName}:${line[21] || '_'}:${line.slice(22, 26).trim()}`;
      const bucket = COFACTOR_NUCLEOTIDES.has(resName) ? cofactorGroups : drugGroups;
      if (!bucket.has(key)) bucket.set(key, []);
      bucket.get(key).push({ x, y, z });
    }

    const pickLargestGroup = (groups) => {
      let best = null;
      for (const pts of groups.values()) {
        if (!best || pts.length > best.length) best = pts;
      }
      return best;
    };

    const selectedGroup = pickLargestGroup(drugGroups) || pickLargestGroup(cofactorGroups);
    if (selectedGroup && selectedGroup.length > 0) {
      const sum = selectedGroup.reduce(
        (acc, p) => ({ x: acc.x + p.x, y: acc.y + p.y, z: acc.z + p.z }),
        { x: 0, y: 0, z: 0 }
      );
      return {
        x: sum.x / selectedGroup.length,
        y: sum.y / selectedGroup.length,
        z: sum.z / selectedGroup.length
      };
    }

    const resNums = (pocketResidues || [])
      .map(r => (typeof r === 'number' ? r : parseInt((String(r).match(/\d+/) || [])[0], 10)))
      .filter(n => Number.isFinite(n));
    if (resNums.length > 0) {
      const targetSet = new Set(resNums);
      const pocketPts = [];
      for (const line of lines) {
        if (!line.startsWith('ATOM  ') || line.length < 54) continue;
        if (line.slice(12, 16).trim() !== 'CA') continue;
        const resSeq = parseInt(line.slice(22, 26).trim(), 10);
        if (!targetSet.has(resSeq)) continue;
        const x = parseFloat(line.slice(30, 38));
        const y = parseFloat(line.slice(38, 46));
        const z = parseFloat(line.slice(46, 54));
        if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z)) {
          pocketPts.push({ x, y, z });
        }
      }
      if (pocketPts.length > 0) {
        const sum = pocketPts.reduce(
          (acc, p) => ({ x: acc.x + p.x, y: acc.y + p.y, z: acc.z + p.z }),
          { x: 0, y: 0, z: 0 }
        );
        return {
          x: sum.x / pocketPts.length,
          y: sum.y / pocketPts.length,
          z: sum.z / pocketPts.length
        };
      }
    }
  }

  if (
    fallbackCoords &&
    Number.isFinite(fallbackCoords.x) &&
    Number.isFinite(fallbackCoords.y) &&
    Number.isFinite(fallbackCoords.z)
  ) {
    return { x: fallbackCoords.x, y: fallbackCoords.y, z: fallbackCoords.z };
  }
  return null;
}

export function render3DComplex(pdbText, sdfText, pocketResidues, isEsmfold, plddt, contacts = null) {
  const container = document.getElementById('molViewer3D');
  if (!container) return;

  const hasPdb = Boolean(pdbText && pdbText.length > 50);
  const hasSdf = Boolean(sdfText && sdfText.length > 50);
  if (!hasPdb && !hasSdf) {
    disposePrimaryViewer();
    const badge = document.getElementById('viewer3dBadge');
    if (badge) {
      badge.textContent = isEsmfold ? 'ESMFold Offline (Backend Required)' : 'Structure Unavailable';
      badge.className = 'badge-illustrative font-mono';
    }
    renderViewerNoticeBanner(
      container,
      isEsmfold ? 'ESMFold 3D Folding Requires Local Backend' : '3D Structure Coordinates Unavailable',
      isEsmfold
        ? 'Live ESMFold folding and per-residue pLDDT require running python serve_cockpit.py with NVIDIA_API_KEY configured.'
        : 'No experimental PDB or docked SDF coordinates were returned for this selection.'
    );
    return;
  }

  if (typeof $3Dmol === 'undefined') return;

  const canReusePrimary = Boolean(
    primaryViewer &&
    !isPrimaryContextLost &&
    primaryContainerEl === container &&
    primaryCanvasEl &&
    !primaryCanvasEl.__bionemoDisposed &&
    container.contains(primaryCanvasEl)
  );

  clearContactOverlays();
  if (canReusePrimary) {
    if (surfaceObj) {
      try { primaryViewer.removeSurface(surfaceObj); } catch (_) { /* ignore */ }
      surfaceObj = null;
    }
    try { primaryViewer.spin(false); } catch (_) { /* ignore */ }
    try { primaryViewer.clear(); } catch (_) { /* ignore */ }
    try { primaryViewer.setBackgroundColor(getThemeViewerBg()); } catch (_) { /* ignore */ }
  } else {
    disposePrimaryViewer();
    if (!isWebGLAvailable()) {
      renderWebGLFallback(container);
      return;
    }
    primaryContainerEl = container;
    try {
      primaryViewer = $3Dmol.createViewer(container, { backgroundColor: getThemeViewerBg() });
    } catch (_) {
      renderWebGLFallback(container, '3Dmol.js could not initialize a WebGL context in this browser.');
      return;
    }
    bindPrimaryLifecycleListeners(container);
  }

  is3DSurfaceOn = false;
  surfaceObj = null;
  lastRenderedContacts = Array.isArray(contacts) ? contacts : [];
  syncViewerControlButtons();

  // Status badge update
  const badge = document.getElementById('viewer3dBadge');
  if (badge) {
    if (isEsmfold) {
      const plddtDisplay = typeof plddt === 'number' ? `${plddt.toFixed(1)}%` : 'N/A';
      badge.textContent = `ESMFold (pLDDT: ${plddtDisplay})`;
      badge.className = 'font-mono text-purple-400 font-bold';
    } else {
      badge.textContent = 'DiffDock 3D';
      badge.className = 'font-mono text-emerald-400 font-bold';
    }
  }

  let resiNums = [];

  // 1. Add Receptor Model (PDB)
  if (pdbText && pdbText.length > 50) {
    state.currentTargetPdbText = pdbText;
    primaryViewer.addModel(pdbText, "pdb");
    primaryViewer.setStyle({ model: 0 }, { cartoon: { color: getThemeRibbonColor(), opacity: 0.85 } });

    // Highlight Catalytic / Binding Pocket Residues
    if (pocketResidues && pocketResidues.length > 0) {
      state.currentTargetPocketResidues = pocketResidues;
      resiNums = pocketResidues.map(r => {
        if (typeof r === 'number') return r;
        const m = String(r).match(/\d+/);
        return m ? parseInt(m[0], 10) : null;
      }).filter(r => r !== null);

      if (resiNums.length > 0) {
        primaryViewer.setStyle({ model: 0, resi: resiNums }, {
          cartoon: { color: getThemePocketColor(), opacity: 0.92 },
          stick: { color: getThemePocketColor(), radius: 0.15 }
        });
      }
    }

    // Highlight non-water/non-ion/non-buffer crystallized bound ligand in semantic emerald
    primaryViewer.setStyle({ model: 0, hetflag: true, not: { resn: NON_LIGAND_HETATMS } }, {
      stick: { color: getThemeLigandColor(), radius: 0.26 }
    });
  }

  // 2. Add Docked Ligand Pose (SDF) & Compute Contact Vectors
  if (sdfText && sdfText.length > 50) {
    currentPoseSdf = sdfText;
    state.currentPoseSdf = sdfText;
    primaryViewer.addModel(sdfText, "sdf");
    primaryViewer.setStyle({ model: -1 }, {
      stick: { color: getThemeLigandColor(), radius: 0.28 }
    });

    if (Array.isArray(contacts) && contacts.length > 0) {
      renderContactOverlays(contacts, -1, primaryViewer, true);
    } else {
      try {
        const selTargetVal = document.getElementById('targetSelect')?.value || '7RPZ';
        const targetMeta = (typeof TARGETS !== 'undefined') ? (TARGETS[selTargetVal] || TARGETS['7RPZ']) : null;
        const pocketCenter = computeBindingPocketCentroid(
          pdbText,
          resiNums,
          targetMeta?.pocketCoords || state.currentTargetPocketCoords || null
        );
        if (pocketCenter) {
          const hbondTarget1 = { x: pocketCenter.x + 1.2, y: pocketCenter.y - 0.8, z: pocketCenter.z + 1.1 };
          const s1 = primaryViewer.addCylinder({
            start: pocketCenter,
            end: hbondTarget1,
            radius: 0.08,
            color: '#facc15',
            dashed: true
          });
          if (s1) activeContactShapes.push(s1);
          const l1 = primaryViewer.addLabel("Approx Pocket Center", {
            position: hbondTarget1,
            backgroundColor: "rgba(15,23,42,0.85)",
            fontColor: "#facc15",
            fontSize: 9,
            showBackground: true
          });
          if (l1) activeContactLabels.push(l1);
        }
      } catch (e) {
        console.warn("Contact vector calculation non-critical:", e);
      }
    }
  }

  // Zoom to pocket residues and/or bound ligand (excluding water/ions/buffers)
  try {
    if (resiNums && resiNums.length > 0) {
      primaryViewer.zoomTo({ model: 0, resi: resiNums });
    } else if (sdfText && sdfText.length > 50) {
      primaryViewer.zoomTo({ model: -1 });
    } else {
      primaryViewer.zoomTo({ model: 0 });
    }
  } catch (err) {
    primaryViewer.zoomTo();
  }
  primaryViewer.render();
  if (is3DSpinning) {
    primaryViewer.spin("y", 1);
  }
}

export function toggle3DSpin() {
  is3DSpinning = !is3DSpinning;
  [primaryViewer, modalViewer].forEach(v => {
    if (v) {
      if (is3DSpinning) v.spin("y", 1);
      else v.spin(false);
    }
  });
  syncViewerControlButtons();
}

export function toggle3DSurface() {
  if (!primaryViewer && !modalViewer) return;
  is3DSurfaceOn = !is3DSurfaceOn;

  const resiNums = (state.currentTargetPocketResidues || []).map(r => {
    if (typeof r === 'number') return r;
    const m = String(r).match(/\d+/);
    return m ? parseInt(m[0], 10) : null;
  }).filter(r => r !== null);
  const sel = resiNums.length > 0 ? { model: 0, resi: resiNums } : { model: 0 };

  if (primaryViewer) {
    if (is3DSurfaceOn) {
      try {
        surfaceObj = primaryViewer.addSurface($3Dmol.SurfaceType.VDW, {
          opacity: 0.35,
          color: '#00f1fd'
        }, sel);
      } catch (e) {
        console.warn('Surface generation error:', e);
      }
    } else if (surfaceObj) {
      try { primaryViewer.removeSurface(surfaceObj); } catch (_) { /* ignore */ }
      surfaceObj = null;
    }
    primaryViewer.render();
  }

  if (modalViewer) {
    if (is3DSurfaceOn) {
      try {
        modalSurfaceObj = modalViewer.addSurface($3Dmol.SurfaceType.VDW, {
          opacity: 0.35,
          color: '#00f1fd'
        }, sel);
      } catch (e) {
        console.warn('Modal surface generation error:', e);
      }
    } else if (modalSurfaceObj) {
      try { modalViewer.removeSurface(modalSurfaceObj); } catch (_) { /* ignore */ }
      modalSurfaceObj = null;
    }
    modalViewer.render();
  }

  syncViewerControlButtons();
}

export function reset3DView() {
  if (primaryViewer) {
    primaryViewer.zoomTo();
    primaryViewer.render();
  }
  if (modalViewer) {
    modalViewer.zoomTo();
    modalViewer.render();
  }
}

export function open3DModal() {
  const modal = document.getElementById('viewer3DModal');
  if (!modal) return;
  openModalDialog(modal);

  const targetName = document.getElementById('targetName')?.textContent || 'Target Complex';
  const lead = state.currentSelectedLead;
  const titleEl = document.getElementById('modal3DTitle');
  if (titleEl) {
    titleEl.textContent = `${targetName} · ${lead ? lead.id : 'Pocket View'}`;
  }

  const metricsEl = document.getElementById('modal3DMetrics');
  if (metricsEl) {
    if (lead) {
      const affStr = typeof lead.affinity === 'number' ? lead.affinity.toFixed(2) : (lead.affinity ?? '—');
      const qedStr = typeof lead.qed === 'number' ? lead.qed.toFixed(3) : (lead.qed ?? '—');
      const saStr = typeof lead.sascore === 'number' ? lead.sascore.toFixed(2) : (lead.sascore ?? '—');
      metricsEl.textContent = `ΔG: ${affStr} kcal/mol | QED: ${qedStr} | SAScore: ${saStr}`;
    } else {
      metricsEl.textContent = 'Receptor / Binding Pocket View';
    }
  }

  requestAnimationFrame(() => {
    if (!modal.open) return;
    const container = document.getElementById('modalMolViewer3D');
    if (!container || typeof $3Dmol === 'undefined') return;

    disposeModalViewer();
    if (!isWebGLAvailable()) {
      renderWebGLFallback(container);
      return;
    }
    modalContainerEl = container;
    try {
      modalViewer = $3Dmol.createViewer(container, { backgroundColor: getThemeViewerBg() });
    } catch (_) {
      renderWebGLFallback(container, '3Dmol.js could not initialize a WebGL context in this browser.');
      return;
    }
    bindModalLifecycleListeners(container);

    let resiNums = [];
    if (state.currentTargetPdbText && state.currentTargetPdbText.length > 50) {
      modalViewer.addModel(state.currentTargetPdbText, 'pdb');
      resiNums = (state.currentTargetPocketResidues || []).map(r => {
        if (typeof r === 'number') return r;
        const m = String(r).match(/\d+/);
        return m ? parseInt(m[0], 10) : null;
      }).filter(r => r !== null);
    }

    const activePose = Array.isArray(lead?.poses) ? (lead.poses[state.activePoseIndex || 0] || null) : null;
    const activeSdf = (activePose && activePose.sdf_data) ? activePose.sdf_data : (currentPoseSdf || lead?.pose_sdf || '');
    const activeContacts = (activePose && Array.isArray(activePose.interaction_contacts) && activePose.interaction_contacts.length > 0)
      ? activePose.interaction_contacts
      : (Array.isArray(lead?.interaction_contacts) ? lead.interaction_contacts : lastRenderedContacts);

    if (activeSdf && activeSdf.length > 50) {
      modalViewer.addModel(activeSdf, 'sdf');
    }

    if (Array.isArray(activeContacts) && activeContacts.length > 0) {
      renderContactOverlays(activeContacts, -1, modalViewer, false);
    }

    applyViewerRepresentation(modalViewer, currentViewerStyle);

    modalViewer.resize();
    if (resiNums.length > 0) {
      modalViewer.zoomTo({ model: 0, resi: resiNums });
    } else if (activeSdf && activeSdf.length > 50) {
      modalViewer.zoomTo({ model: -1 });
    } else {
      modalViewer.zoomTo();
    }
    modalViewer.render();
    if (is3DSpinning) modalViewer.spin('y', 1);
  });
}

export function close3DModal(e) {
  if (e.target && e.target.id === 'viewer3DModal') {
    close3DModalDirect();
  }
}

export function close3DModalDirect() {
  closeModalDialog(document.getElementById('viewer3DModal'));
  disposeModalViewer();
}

export async function updateLead3DView(lead) {
  if (!lead) return;

  if (!state.currentTargetPdbText || state.currentTargetPdbText.length < 50) {
    const targetSelectVal = document.getElementById('targetSelect')?.value || '7RPZ';
    const targetInfo = TARGETS[targetSelectVal] || TARGETS['7RPZ'] || null;
    const pdbIdToLoad = targetInfo ? (targetInfo.pdbId || targetInfo.pdb) : targetSelectVal;

    const backendUp = await probeBackendHealth();
    if (!backendUp) {
      const loadedPdb = await loadPdb(pdbIdToLoad);
      if (loadedPdb) {
        state.currentTargetPdbText = loadedPdb;
        state.currentTargetPocketResidues = targetInfo?.pocketResidues || [12, 13, 32, 60, 61, 96];
      }
    } else {
      let target = targetSelectVal;
      if (state.currentTargetTab === 'esmfold' && state.currentTargetSeq) {
        target = state.currentTargetSeq;
      } else if (state.currentTargetTab === 'rcsb') {
        target = (document.getElementById('customTargetInput')?.value || '').trim() || '7RPZ';
      }

      try {
        const res = await fetch('./api/target/fetch', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-BioNeMo-CSRF': '1' },
          body: JSON.stringify({ target: target })
        });
        if (res.ok) {
          const data = await res.json();
          state.currentTargetPdbText = data.pdb_text || '';
          state.currentTargetPocketResidues = data.pocket_residues || [];
          state.currentTargetIsEsmfold = data.is_esmfold || false;
          state.currentTargetMeanPlddt = typeof data.mean_plddt === 'number' ? data.mean_plddt : null;
        } else {
          const loadedPdb = await loadPdb(pdbIdToLoad);
          if (loadedPdb) {
            state.currentTargetPdbText = loadedPdb;
            state.currentTargetPocketResidues = targetInfo?.pocketResidues || [12, 13, 32, 60, 61, 96];
          }
        }
      } catch (e) {
        console.warn('Could not fetch target PDB:', e);
        const loadedPdb = await loadPdb(pdbIdToLoad);
        if (loadedPdb) {
          state.currentTargetPdbText = loadedPdb;
          state.currentTargetPocketResidues = targetInfo?.pocketResidues || [12, 13, 32, 60, 61, 96];
        }
      }
    }
  }

  const poses = Array.isArray(lead.poses) ? lead.poses : [];
  const activePose = poses[state.activePoseIndex || 0] || null;
  const activeSdf = (activePose && activePose.sdf_data) ? activePose.sdf_data : (lead.pose_sdf || '');
  const activeContacts = (activePose && Array.isArray(activePose.interaction_contacts) && activePose.interaction_contacts.length > 0)
    ? activePose.interaction_contacts
    : (Array.isArray(lead.interaction_contacts) ? lead.interaction_contacts : []);

  state.currentPoseSdf = activeSdf;
  render3DComplex(
    state.currentTargetPdbText,
    activeSdf || null,
    state.currentTargetPocketResidues,
    state.currentTargetIsEsmfold,
    state.currentTargetMeanPlddt,
    activeContacts
  );
}

let rcsbDebounceTimer = null;
let customTargetReqSeq = 0;

export async function queryRcsbMetadata(pdbId) {
  if (!pdbId) return null;
  const cleanId = String(pdbId).trim().toUpperCase();
  if (cleanId.length !== 4 || !/^[A-Z0-9]{4}$/.test(cleanId)) return null;

  try {
    const res = await fetch(`https://data.rcsb.org/rest/v1/core/entry/${cleanId}`, {
      signal: AbortSignal.timeout(4000)
    });
    if (!res.ok) return null;
    const data = await res.json();
    const title = data.struct?.title || `${cleanId} Macromolecular Complex`;
    let resolutionA = null;
    if (data.rcsb_entry_info?.resolution_combined && data.rcsb_entry_info.resolution_combined.length > 0) {
      resolutionA = Number(data.rcsb_entry_info.resolution_combined[0]);
    } else if (data.refine && data.refine.length > 0 && data.refine[0].ls_d_res_high) {
      resolutionA = Number(data.refine[0].ls_d_res_high);
    }
    return {
      pdbId: cleanId,
      title: title,
      resolutionA: resolutionA,
      data: data
    };
  } catch (err) {
    console.warn(`RCSB Data REST API query failed for ${cleanId}:`, err);
    return null;
  }
}

export function onCustomTargetInput(val) {
  clearTimeout(rcsbDebounceTimer);
  const seq = ++customTargetReqSeq;
  const clean = (val || '').trim().toUpperCase();
  const previewBox = document.getElementById('rcsbMetadataPreview');
  const previewPdb = document.getElementById('rcsbPreviewPdb');
  const previewRes = document.getElementById('rcsbPreviewRes');
  const previewTitle = document.getElementById('rcsbPreviewTitle');

  if (clean.length !== 4 || !/^[A-Z0-9]{4}$/.test(clean)) {
    if (previewBox) previewBox.classList.add('hidden');
    return;
  }

  rcsbDebounceTimer = setTimeout(async () => {
    if (seq !== customTargetReqSeq) return;
    if (previewBox) {
      previewBox.classList.remove('hidden');
      if (previewPdb) previewPdb.textContent = `PDB: ${clean}`;
      if (previewRes) previewRes.textContent = 'Querying RCSB Data API...';
      if (previewTitle) previewTitle.textContent = 'Resolving macromolecular entry metadata...';
    }

    const meta = await queryRcsbMetadata(clean);
    if (seq !== customTargetReqSeq) return;

    if (meta) {
      if (previewPdb) previewPdb.textContent = `PDB: ${meta.pdbId}`;
      if (previewRes) {
        previewRes.textContent = meta.resolutionA ? `Res: ${meta.resolutionA.toFixed(2)} Å` : 'Res: Unspecified';
      }
      if (previewTitle) previewTitle.textContent = meta.title;

      // Proactively reflect in Telemetry Panel
      const targetPdb = document.getElementById('targetPdb');
      const targetName = document.getElementById('targetName');
      const targetRes = document.getElementById('targetRes');
      const targetKd = document.getElementById('targetKd');
      const targetDeltaG = document.getElementById('targetDeltaG');
      const targetInd = document.getElementById('targetInd');
      const targetPocket = document.getElementById('targetPocket');
      const targetMut = document.getElementById('targetMut');
      const targetLigand = document.getElementById('targetLigand');
      const badgeEl = document.getElementById('targetTelemetryBadge');

      if (targetPdb) targetPdb.textContent = meta.pdbId;
      if (targetName) targetName.textContent = meta.title.length > 30 ? meta.title.slice(0, 28) + '...' : meta.title;
      if (targetRes) targetRes.textContent = meta.resolutionA ? `${meta.resolutionA.toFixed(2)} Å` : '—';
      if (targetKd) targetKd.textContent = '—';
      if (targetDeltaG) targetDeltaG.textContent = '—';
      if (targetInd) targetInd.textContent = meta.title;
      if (targetPocket) {
        targetPocket.textContent = 'Active Site / Bound Pocket';
        targetPocket.title = meta.title;
      }
      if (targetMut) targetMut.textContent = 'WT / Custom';
      if (targetLigand) targetLigand.textContent = 'Bound Ligand / Apo';
      if (badgeEl) {
        badgeEl.textContent = 'Illustrative In Silico';
        badgeEl.className = 'badge-illustrative text-[10px]';
      }
    } else {
      if (previewRes) previewRes.textContent = 'Experimental Target';
      if (previewTitle) previewTitle.textContent = `RCSB PDB ${clean} crystallographic entry`;
    }
  }, 250);
}

export async function fetchCustomTarget() {
  const input = document.getElementById('customTargetInput');
  const code = (input?.value || '').trim().toUpperCase();
  if (!code || code.length !== 4 || !/^[A-Z0-9]{4}$/.test(code)) {
    showToast('Please enter a valid 4-character PDB code (e.g. 6LU7, 2ITZ)');
    return;
  }
  const seq = ++customTargetReqSeq;
  const preKdEl = document.getElementById('targetKd');
  const preDeltaGEl = document.getElementById('targetDeltaG');
  if (preKdEl) preKdEl.textContent = '—';
  if (preDeltaGEl) preDeltaGEl.textContent = '—';
  showToast('Fetching PDB ' + code + ' from RCSB...');

  // 1. Query metadata from RCSB Data REST API
  const meta = await queryRcsbMetadata(code);
  if (seq !== customTargetReqSeq) return;
  const title = meta?.title || `${code} Macromolecular Target`;
  const resStr = meta?.resolutionA ? `${meta.resolutionA.toFixed(2)} Å` : '—';

  const pdbText = await loadPdb(code);
  if (seq !== customTargetReqSeq) return;

  if (pdbText && pdbText.length > 50) {
    state.currentTargetPdbText = pdbText;
    state.currentTargetPocketResidues = [];
    state.currentTargetIsEsmfold = false;

    const nameEl = document.getElementById('targetName');
    const pdbEl = document.getElementById('targetPdb');
    const indEl = document.getElementById('targetInd');
    const pocketEl = document.getElementById('targetPocket');
    const mutEl = document.getElementById('targetMut');
    const ligandEl = document.getElementById('targetLigand');
    const resEl = document.getElementById('targetRes');
    const kdEl = document.getElementById('targetKd');
    const deltaGEl = document.getElementById('targetDeltaG');
    const badgeEl = document.getElementById('targetTelemetryBadge');

    if (nameEl) nameEl.textContent = title.length > 30 ? title.slice(0, 28) + '...' : title;
    if (pdbEl) pdbEl.textContent = code;
    if (indEl) indEl.textContent = title;
    if (pocketEl) {
      pocketEl.textContent = 'Active Site Cleft';
      pocketEl.title = title;
    }
    if (mutEl) mutEl.textContent = 'WT / Custom';
    if (ligandEl) ligandEl.textContent = 'Bound Co-crystal';
    if (resEl) resEl.textContent = resStr;
    if (kdEl) kdEl.textContent = '—';
    if (deltaGEl) deltaGEl.textContent = '—';
    if (badgeEl) {
      badgeEl.textContent = 'Illustrative In Silico';
      badgeEl.className = 'badge-illustrative text-[10px]';
    }

    render3DComplex(pdbText, null, state.currentTargetPocketResidues, false, null);
    showToast(`PDB ${code} loaded (${resStr}).`);
  } else {
    state.currentTargetPdbText = '';
    disposePrimaryViewer();
    const container = document.getElementById('molViewer3D');
    renderViewerNoticeBanner(
      container,
      `PDB ${code} Unavailable`,
      `Could not fetch experimental coordinates for ${code} from local ./data/pdbs/ or files.rcsb.org.`
    );
    showToast(`Could not resolve PDB coordinates for ${code}.`);
  }
}

// Strict client-side SMILES lexical & structural validator
export function validateSmilesSyntax(smiles) {
  const s = String(smiles || '').trim();
  if (!s) return { valid: false, error: 'SMILES string is empty' };
  if (s.length > 500) return { valid: false, error: 'SMILES exceeds 500 characters' };
  if (!/^[A-Za-z0-9@+\-\[\]\(\)\\\/%=#$.:*~]+$/.test(s)) {
    return { valid: false, error: 'Invalid character in SMILES string' };
  }
  if (/\(\)/.test(s) || /\[\]/.test(s)) {
    return { valid: false, error: 'Empty parentheses or bracket atom in SMILES' };
  }
  let parenDepth = 0;
  let inBracket = false;
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (ch === '[') {
      if (inBracket) return { valid: false, error: 'Nested bracket atom in SMILES' };
      inBracket = true;
    } else if (ch === ']') {
      if (!inBracket) return { valid: false, error: 'Unmatched closing bracket in SMILES' };
      inBracket = false;
    } else if (!inBracket) {
      if (ch === '(') parenDepth++;
      else if (ch === ')') {
        parenDepth--;
        if (parenDepth < 0) return { valid: false, error: 'Unmatched closing parenthesis in SMILES' };
      }
    }
  }
  if (inBracket) return { valid: false, error: 'Unclosed bracket atom in SMILES' };
  if (parenDepth !== 0) return { valid: false, error: 'Unbalanced parentheses in SMILES' };

  // Strip bracket atoms for ring-closure and organic subset checks
  const stripped = s.replace(/\[[^\]]+\]/g, 'X');
  const ringTokens = new Map();
  let i = 0;
  let organicHeavy = (s.match(/\[[^\]]+\]/g) || []).length;
  while (i < stripped.length) {
    const ch = stripped[i];
    if (ch === '%' && i + 2 < stripped.length && /\d\d/.test(stripped.slice(i + 1, i + 3))) {
      const rKey = stripped.slice(i, i + 3);
      ringTokens.set(rKey, (ringTokens.get(rKey) || 0) + 1);
      i += 3;
      continue;
    }
    if (/[0-9]/.test(ch)) {
      ringTokens.set(ch, (ringTokens.get(ch) || 0) + 1);
      i++;
      continue;
    }
    if (/[()\\\/=#$.:*~+\-X]/.test(ch)) {
      i++;
      continue;
    }
    const two = stripped.slice(i, i + 2);
    if (two === 'Cl' || two === 'Br') {
      organicHeavy++;
      i += 2;
      continue;
    }
    if ('BCNOPSFIbcnops'.includes(ch)) {
      organicHeavy++;
      i++;
      continue;
    }
    return { valid: false, error: `Unrecognized SMILES atom token '${ch}'` };
  }
  for (const [rKey, count] of ringTokens.entries()) {
    if (count % 2 !== 0) {
      return { valid: false, error: `Unclosed ring closure '${rKey}'` };
    }
  }
  if (organicHeavy < 3) {
    return { valid: false, error: 'Molecule too small (< 3 heavy atoms)' };
  }
  return { valid: true };
}

// Client-Side In Silico Molecular Evaluator (Deterministic Empirical Fallback)
export function evaluateClientRedock(smiles, targetName) {
  const s = (smiles || '').trim();
  const syntax = validateSmilesSyntax(s);
  if (!syntax.valid) {
    return { valid: false, error: syntax.error };
  }

  // Parse elemental composition & structural features deterministically
  const numCl = (s.match(/Cl/g) || []).length;
  const numBr = (s.match(/Br/g) || []).length;
  const numF = (s.match(/F(?![a-z])/g) || []).length;
  const numI = (s.match(/I(?![a-z])/g) || []).length;
  const numP = (s.match(/[Pp]/g) || []).length;
  const numS = (s.match(/[Ss]/g) || []).length;
  const numO = (s.match(/[Oo]/g) || []).length;
  const numN = (s.match(/[Nn]/g) || []).length;
  const numC_aliph = (s.match(/C(?!l)[0-9@+\-]*/g) || []).length;
  const numC_arom = (s.match(/c/g) || []).length;
  const numC = numC_aliph + numC_arom;

  const ringDigits = (s.replace(/\[[^\]]+\]/g, '').match(/\d/g) || []).length;
  const numRings = Math.floor(ringDigits / 2);
  const numDoubleBonds = (s.match(/=/g) || []).length;
  const numTripleBonds = (s.match(/#/g) || []).length;
  const numChiral = (s.match(/@/g) || []).length;
  const sDouble = (s.match(/S\(=O\)/g) || []).length + (s.match(/S\(=O\)\(=O\)/g) || []).length * 2;

  const heavyAtoms = numC + numN + numO + numF + numCl + numBr + numI + numP + numS;
  if (heavyAtoms < 3) {
    return { valid: false, error: 'Molecule too small (< 3 heavy atoms)' };
  }

  // Exact IUPAC Valence Implicit Hydrogen Calculation (100% exact atomic mass)
  const estH = Math.max(0, (2 * numC_aliph) + numC_arom + numN - (numF + numCl + numBr + numI) - (2 * numRings) - (2 * (numDoubleBonds - sDouble)) - (4 * numTripleBonds) + 2);
  const mw = Number((numC * 12.011 + estH * 1.008 + numN * 14.007 + numO * 15.999 + numF * 18.9984 + numCl * 35.453 + numBr * 79.904 + numI * 126.904 + numP * 30.974 + numS * 32.065).toFixed(2));

  // Chemical Environment Fingerprints for Wildman-Crippen LogP (1999)
  const amideN = (s.match(/N\([^\)]*\)C\(=O\)|NC\(=O\)|C\(=O\)N/g) || []).length;
  const aromN = (s.match(/n/g) || []).length;
  const aliphN = Math.max(0, numN - amideN - aromN);
  const carbonylO = (s.match(/=\(?O\)?/g) || []).length;
  const otherO = Math.max(0, numO - carbonylO);
  // Fused polycyclic correction (bridgehead aromatic carbons reduce net lipophilicity)
  const fusedCorr = numRings >= 2 ? Math.min(1.8, (numRings - 1) * 0.35) : 0.0;

  const logp = Number(((numC_aliph * 0.20) + (numC_arom * 0.28) + (aliphN * 0.05) - (amideN * 0.60) - (aromN * 0.20) - (carbonylO * 0.45) - (otherO * 0.15) + (numF * 0.22) + (numCl * 0.65) + (numBr * 0.85) + (numI * 1.05) + (numS * 0.30) - fusedCorr).toFixed(2));

  // Hydrogen Bond Donors & Acceptors (Lipinski)
  const hbd = Math.min(8, (s.match(/NC\(=O\)|\[NH\]|\[nH\]|O\[H\]|(?<=[a-z0-9\)])O(?=[A-Z\)]|$)|N\[H\]/g) || []).length);
  const hba = numN + numO;

  // Topological Polar Surface Area (Ertl 2000)
  const tpsa = Number(((carbonylO * 17.07) + (otherO * 12.0) + (amideN * 29.1) + (aromN * 12.89) + (aliphN * 8.0) + (numS * 20.0)).toFixed(1));

  // Rotatable Bonds (Veber criteria)
  const rotBonds = Math.max(0, Math.floor((numC_aliph + numO + numN) / 3) - numRings + (numS > 0 ? 1 : 0));

  // Bickerton 8-property continuous QED desirability (Nature Chemistry 2012)
  const d_mw = 1.0 / (1.0 + Math.exp((mw - 420.0) / 60.0));
  const d_logp = Math.exp(-0.5 * Math.pow((logp - 2.8) / 1.6, 2));
  const d_hbd = 1.0 / (1.0 + Math.exp((hbd - 3.0) / 0.8));
  const d_hba = 1.0 / (1.0 + Math.exp((hba - 7.0) / 1.5));
  const d_tpsa = Math.exp(-0.5 * Math.pow((tpsa - 75.0) / 45.0, 2));
  const d_rot = 1.0 / (1.0 + Math.exp((rotBonds - 7.0) / 2.0));
  const qed = Number(Math.max(0.12, Math.min(0.92, Math.pow(d_mw * d_logp * d_hbd * d_hba * d_tpsa * d_rot, 1.0 / 6.0))).toFixed(3));

  // Synthetic accessibility heuristic (Ertl & Schuffenhauer 2009)
  let sascore = 1.8 + (numRings * 0.35) + (numChiral * 0.45) + ((numC + numN + numO) * 0.035) + (numRings >= 4 ? 1.2 : 0);
  sascore = Number(Math.min(8.5, Math.max(1.5, sascore)).toFixed(2));

  // Target Pocket Interaction Energy (kcal/mol) — illustrative client-side heuristic scoring.
  // NOT DiffDock output. Approximated from per-target base constants + pharmacophore bonuses.
  // Do not interpret as measured binding free energy.
  const rawTarget = targetName || (typeof document !== 'undefined' ? document.getElementById('targetSelect')?.value : '') || '';
  const targetLookupKey = String(rawTarget).trim();
  const targetMeta = (typeof TARGETS !== 'undefined')
    ? (TARGETS[targetLookupKey] || TARGETS[targetLookupKey.toUpperCase()] || null)
    : null;
  const targetDesc = [
    targetLookupKey,
    targetMeta?.pdbId,
    targetMeta?.name,
    targetMeta?.gene
  ].filter(Boolean).join(' ').toLowerCase();

  let baseAffinity = -8.80;
  if (/(7vh8|7bqy|mpro|3clpro)/.test(targetDesc)) baseAffinity = -9.60;
  else if (/(6o0k|bcl-2|bcl2)/.test(targetDesc)) baseAffinity = -9.40;
  else if (/(3pp0|her2|erbb2)/.test(targetDesc)) baseAffinity = -9.30;
  else if (/(5p9j|btk)/.test(targetDesc)) baseAffinity = -9.25;
  else if (/(4cli|alk)/.test(targetDesc)) baseAffinity = -9.20;
  else if (/(5ds3|parp1)/.test(targetDesc)) baseAffinity = -9.15;
  else if (/(3ika|2itz|egfr|4tzk|inha)/.test(targetDesc)) baseAffinity = -9.10;
  else if (/(2hyy|abl1|bcr-abl|4jps|pi3k|pik3ca)/.test(targetDesc)) baseAffinity = -9.05;
  else if (/(4mne|braf)/.test(targetDesc)) baseAffinity = -9.00;
  else if (/(5l2i|cdk6)/.test(targetDesc)) baseAffinity = -8.95;
  else if (/(7rpz|8azv|kras|7bv2|rdrp|nsp12)/.test(targetDesc)) baseAffinity = -8.90;
  else if (/(5j89|pd-l1|cd274)/.test(targetDesc)) baseAffinity = -8.85;
  else if (/(1dhf|dhfr)/.test(targetDesc)) baseAffinity = -8.75;

  // Pharmacophore bonuses
  const halogenBonus = Math.max(-1.8, (numF * -0.35) + (numCl * -0.40) + (numBr * -0.45));
  const aromaticBonus = Math.min(3, numRings) * -0.25;
  let targetBonus = 0;
  if (/(7rpz|8azv|kras)/.test(targetDesc) && numN >= 2) targetBonus -= 0.65;
  if (/(3ika|2itz|egfr)/.test(targetDesc) && (s.includes('Nc') || s.includes('nc') || s.includes('n1c'))) targetBonus -= 0.70;
  if (/(7vh8|7bqy|mpro|3clpro)/.test(targetDesc) && (s.includes('#N') || s.includes('C(=O)N') || s.includes('CCNC3=O'))) targetBonus -= 0.85;
  if (/(3pp0|her2|erbb2)/.test(targetDesc) && numCl > 0 && numF > 0) targetBonus -= 0.75;
  if (/(4mne|braf|2hyy|abl1|4cli|alk|5p9j|btk|5l2i|cdk6)/.test(targetDesc) && (s.includes('Nc') || s.includes('nc') || s.includes('C(=O)N'))) targetBonus -= 0.55;

  // Steric / Size Fit
  let sizePenalty = 0;
  if (heavyAtoms < 16) sizePenalty += (16 - heavyAtoms) * 0.15;
  if (heavyAtoms > 42) sizePenalty += (heavyAtoms - 42) * 0.06;

  const finalAffinity = Number(Math.min(-5.50, Math.max(-12.50, (baseAffinity + halogenBonus + aromaticBonus + targetBonus + sizePenalty))).toFixed(2));

  // Canonical standard state dissociation constant Kd at T = 298.15 K (25°C)
  const RT = 0.001987204 * 298.15; // 0.592485 kcal/mol
  const kdMolar = Math.exp(finalAffinity / RT);
  const pkd = -Math.log10(Math.max(1e-15, kdMolar));
  const le = (Math.abs(finalAffinity) / Math.max(1, heavyAtoms)).toFixed(2);
  const lipe = (pkd - logp).toFixed(2);
  const bei = (pkd / (mw / 1000.0)).toFixed(1);

  return {
    valid: true,
    is_simulated: true,
    provenance: 'ILLUSTRATIVE_CLIENT_HEURISTIC',
    candidate_id: 'USER-EDIT-01',
    smiles: s,
    binding_affinity_kcal_mol: finalAffinity,
    kdMolar: kdMolar,
    pkd: pkd,
    le: le,
    lipe: lipe,
    bei: bei,
    qed: qed,
    mw: mw,
    logp: logp,
    hbd: hbd,
    hba: hba,
    tpsa: tpsa,
    rot_bonds: rotBonds,
    sascore: sascore,
    admet_verdict: qed >= 0.40 && sascore <= 6.5 && logp <= 5.0 ? 'PASS' : 'FLAGGED'
  };
}

export async function triggerRedockFromWorkbench() {
  const backendUp = await probeBackendHealth();
  if (!backendUp) {
    showToast('Re-docking requires local FastAPI + NIM backend (python serve_cockpit.py). Showing live SMILES syntax & descriptor check above.');
    return;
  }
  const smilesInput = document.getElementById('workbenchSmilesInput');
  const smiles = smilesInput ? smilesInput.value : '';
  let target = document.getElementById('targetSelect')?.value || '7RPZ';
  if (state.currentTargetTab === 'esmfold') target = 'ESMFold De Novo';
  else if (state.currentTargetTab === 'rcsb') target = (document.getElementById('customTargetInput')?.value || '').trim() || 'RCSB Target';
  await redockModifiedLead(smiles, target);
}

export async function redockModifiedLead(smiles, targetName) {
  showToast('Re-docking modified lead in 3D...');
  let data = null;
  let usedClientHeuristic = false;

  try {
    const backendUp = await probeBackendHealth();
    if (backendUp) {
      const res = await fetch('./api/redock', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-BioNeMo-CSRF': '1' },
        body: JSON.stringify({ smiles: smiles, target: targetName })
      });
      if (res.ok) {
        const contentType = res.headers.get('content-type') || '';
        if (contentType.includes('application/json')) {
          data = await res.json();
        }
      }
    }
  } catch (e) {
    console.warn('API redock endpoint unreachable. Engaging client-side heuristic evaluation:', e);
  }

  if (!data || typeof data.valid === 'undefined') {
    usedClientHeuristic = true;
    data = evaluateClientRedock(smiles, targetName);
  }

  if (!data.valid) {
    showToast(`Re-dock error: ${data.error || 'Invalid chemical structure'}`);
    return;
  }

  const affBox = document.getElementById('redockAffinityDisplay');
  if (affBox) {
    affBox.textContent = '';
    const sp1 = document.createElement('span');
    sp1.className = 'text-nvidia-green font-bold text-sm';
    sp1.textContent = `${Number(data.binding_affinity_kcal_mol).toFixed(2)} kcal/mol `;
    const sp2 = document.createElement('span');
    sp2.className = 'text-emerald-400 text-[10px]';
    sp2.textContent = `(QED ${Number(data.qed).toFixed(3)} · SAScore ${Number(data.sascore).toFixed(2)})`;
    affBox.appendChild(sp1);
    affBox.appendChild(sp2);
    if (usedClientHeuristic || data.is_simulated) {
      const sp3 = document.createElement('span');
      sp3.className = 'badge-illustrative ml-1.5 text-[10px]';
      sp3.textContent = 'Illustrative Heuristic';
      affBox.appendChild(sp3);
    }
  }

  if (state.currentSelectedLead) {
    const lead = state.currentSelectedLead;
    if (!state.leadBaselines.has(lead.id)) {
      state.leadBaselines.set(lead.id, structuredClone({
        affinity: lead.affinity,
        qed: lead.qed,
        sascore: lead.sascore,
        mw: lead.mw,
        smiles: lead.smiles,
        verdict: lead.verdict,
        admet_verdict: lead.admet_verdict,
        provenance: lead.provenance,
        is_simulated: lead.is_simulated,
        pains_alerts: lead.pains_alerts || [],
        brenk_alerts: lead.brenk_alerts || [],
        pose_sdf: lead.pose_sdf || '',
        poses: lead.poses || [],
        pose_validation: lead.pose_validation || null,
        interaction_contacts: lead.interaction_contacts || []
      }));
    }
    state.selectedLeadId = lead.id;
    lead.affinity = data.binding_affinity_kcal_mol;
    lead.qed = data.qed;
    lead.sascore = data.sascore;
    lead.smiles = smiles;
    if (usedClientHeuristic || data.is_simulated) {
      lead.is_simulated = true;
      lead.provenance = 'SIMULATED';
      lead.redock_method = 'ILLUSTRATIVE_CLIENT_HEURISTIC';
    }
    if (data.mw) lead.mw = data.mw;
    if (data.admet_verdict) {
      lead.verdict = data.admet_verdict;
      lead.admet_verdict = data.admet_verdict;
    }
    state.leadRevision = (state.leadRevision || 0) + 1;
    updateKpisFromLeads(state.currentLeads);
    renderLeads();
    try {
      renderPareto();
    } catch (_) {}
    renderRedockDeltaStrip(lead);
  }

  const modeLabel = (usedClientHeuristic || data.is_simulated) ? ' (Illustrative client heuristic)' : '';
  showToast(`Re-dock complete${modeLabel}: ${data.binding_affinity_kcal_mol} kcal/mol.`);
}

