/**
 * Cockpit ES Module Entrypoint.
 * Imports modules, synchronizes reactive state with window, attaches all interactive
 * handlers to window for HTML inline attribute compatibility, and initializes lifecycle.
 */

import {
  state,
  isStaticHost,
  isLocalServer,
  ESMFOLD_PRESETS,
  PRESET_INHIBITORS,
  TARGETS,
  EMPIRICAL_TARGET_LEADS
} from './state.js';

import {
  pdbCache,
  loadPdb,
  primaryViewer,
  modalViewer,
  is3DSpinning,
  is3DSurfaceOn,
  surfaceObj,
  currentPoseSdf,
  init3DViewer,
  render3DComplex,
  toggle3DSpin,
  toggle3DSurface,
  reset3DView,
  open3DModal,
  close3DModal,
  close3DModalDirect,
  setViewerStyle,
  saveViewerSnapshotPng,
  updateLead3DView,
  generateClientDeNovoPdb,
  foldDeNovoSequence,
  fetchCustomTarget,
  queryRcsbMetadata,
  onCustomTargetInput,
  evaluateClientRedock,
  triggerRedockFromWorkbench,
  redockModifiedLead,
  selectDockedPose,
  focusContactIn3D
} from './viewer3d.js';

import {
  paretoChart,
  renderPareto,
  runLiveBenchmark
} from './charts.js';

import {
  getClientFingerprint,
  computeISTCycleInfo,
  validateEmailDetailed,
  handleEmailInputValidation,
  fixEmailTypo,
  escapeHtml,
  ClientAuthManager,
  clientAuth,
  resetTrialQuota,
  fetchTrialStatus,
  updateTrialUI,
  runDiscovery
} from './api.js';
import { closeModalDialog } from '../shared/dom-utils.js';

import {
  setRounds,
  switchTargetTab,
  switchStudioTab,
  filterTargetsByCategory,
  toggleHeaderMenu,
  closeHeaderMenu,
  copyWorkbenchSmiles,
  updateSeqCount,
  loadEsmPreset,
  onWorkbenchInput,
  loadWorkbenchPreset,
  tweakSmiles,
  updateTargetInfo,
  setAgent,
  resetAgents,
  logEntry,
  renderLeads,
  selectLead,
  revertSelectedLead,
  restoreRunFromHistory,
  switchTab,
  copyCode,
  showToast,
  sleep,
  updateProvenanceBanner,
  openRawReceiptModal,
  closeRawReceiptModal,
  copyRawReceiptJson,
  exportActiveRunJson
} from './ui-controls.js';

import {
  openAuthModal,
  closeAuthModal,
  switchAuthTab,
  handleAuthLogin,
  handleDemoLogin,
  handleAuthRegister,
  handleLogout,
  openQuotaModal,
  closeQuotaModal,
  openFeedbackModal,
  closeFeedbackModal,
  renderFeedbackHistory,
  handleFeedbackSubmit,
  openInstallModal,
  closeInstallModal,
  closeModalOnBackdrop,
  openBenchmarkModal,
  openRobotModal,
  closeRobotModal,
  openResistanceModal,
  closeResistanceModal,
  openStaticDemoModal,
  closeStaticDemoModal,
  closeAllModals
} from './modals.js';

import {
  initOwnerAccess,
  openOwnerModal,
  closeOwnerModal,
  submitOwnerLogin,
  handleOwnerLogout,
  isOwner
} from './owner-auth.js';

import {
  downloadInstaller,
  downloadDossier,
  exportLeadsCSV,
  downloadSDF,
  downloadSMI,
  generateINDPdf,
  downloadIndPdf,
  generateRobotProtocol,
  generateLabCard,
  downloadCurrentOT2Py,
  copyOT2Code,
  runResistanceStressTest,
  adoptEvolvedScaffold,
  copyEvolvedSmiles
} from './exports.js';

import {
  TOUR_STEPS,
  startInteractiveTour,
  closeInteractiveTour,
  renderTourStep,
  nextTourStep,
  prevTourStep,
  executeTourAction
} from './tour.js';

// Expose explicit Playwright test hooks cleanly without polluting global scope with legacy inline handlers
if (typeof window !== 'undefined') {
  window.state = state;
  window.clientAuth = clientAuth;
}

// ─── Header Auth / Static Mode UI ─────────────────────────────────────────
export function updateHeaderAuthUI(forceStatic = false) {
  const isLoopback = !forceStatic && typeof window !== 'undefined' &&
    (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1');

  const authHud = document.getElementById('authHudContainer');
  const staticDemo = document.getElementById('staticDemoContainer');
  const ownerAccess = document.getElementById('ownerAccessContainer');

  if (!isLoopback) {
    if (authHud) {
      authHud.style.display = 'none';
      authHud.classList.add('hidden');
    }
    if (staticDemo) {
      staticDemo.style.display = 'flex';
      staticDemo.classList.remove('hidden');
    }
    if (ownerAccess) {
      ownerAccess.style.display = 'none';
      ownerAccess.classList.add('hidden');
    }
  } else {
    if (authHud) {
      authHud.style.display = 'flex';
      authHud.classList.remove('hidden');
    }
    if (staticDemo) {
      staticDemo.style.display = 'none';
      staticDemo.classList.add('hidden');
    }
  }
}
if (typeof window !== 'undefined') {
  window.updateHeaderAuthUI = updateHeaderAuthUI;
}

// ─── Cockpit Lifecycle Initialization ────────────────────────────────────────
window.addEventListener('DOMContentLoaded', async () => {
  updateHeaderAuthUI();
  initOwnerAccess();
  fetchTrialStatus();

  // Instant 3D Structure Render for Default Target via telemetry sync & PDB loader
  updateTargetInfo();

  // Clean Idle Launch State (zero fake preloaded leads, KPI metrics idle, empty Pareto)
  state.currentLeads = [];
  state.currentSelectedLead = null;
  renderLeads();
  renderPareto();
  const kpiAff = document.getElementById('kpiAffinity');
  if (kpiAff) kpiAff.textContent = '—';
  const kpiQed = document.getElementById('kpiQed');
  if (kpiQed) kpiQed.textContent = '—';
  const kpiSc = document.getElementById('kpiScreened');
  if (kpiSc) kpiSc.textContent = '—';
  const kpiPar = document.getElementById('kpiPareto');
  if (kpiPar) kpiPar.textContent = '—';

  updateProvenanceBanner({
    mode: 'OFFLINE_DEMO',
    provenance: 'SIMULATED',
    backend_host: window.location.hostname || 'localhost',
    timestamp_utc: new Date().toISOString(),
    notice: 'Idle standby mode. Select a target and run autonomous discovery to begin.'
  });

  const initialHash = (window.location.hash || '').replace(/^#/, '');
  if (['discovery', 'structure', 'chemlab', 'benchmarks'].includes(initialHash)) {
    switchStudioTab(initialHash);
  }

  // Quickstart tour is launched explicitly via the header Quickstart button (non-blocking initial workspace)
});

if (typeof window !== 'undefined' && typeof window.isOwner !== 'boolean') {
  window.isOwner = false;
}

// ─── CSP-Compliant Delegated UI Event Dispatcher ─────────────────────────────
function dispatchAction(action, el, event) {
  switch (action) {
    case 'switch-studio-tab': return switchStudioTab(el.dataset.arg);
    case 'filter-target-category': return filterTargetsByCategory(el.dataset.arg);
    case 'toggle-header-menu': return toggleHeaderMenu();
    case 'go-to-discovery': return switchStudioTab('discovery');
    case 'inspect-lead-tab': {
      const idx = parseInt(el.dataset.leadIndex || '0', 10);
      selectLead(idx);
      switchStudioTab('structure');
      return;
    }
    case 'set-viewer-style': return setViewerStyle(el.dataset.arg);
    case 'save-viewer-png': return saveViewerSnapshotPng();
    case 'copy-workbench-smiles': return copyWorkbenchSmiles();
    case 'start-tour': closeHeaderMenu(); return startInteractiveTour();
    case 'close-tour': return closeInteractiveTour();
    case 'tour-prev': return prevTourStep();
    case 'tour-action': return executeTourAction();
    case 'tour-next': return nextTourStep();
    case 'open-benchmark-modal': return openBenchmarkModal();
    case 'run-live-benchmark': return runLiveBenchmark();
    case 'open-feedback-modal': return openFeedbackModal();
    case 'close-feedback-modal': return closeFeedbackModal();
    case 'open-static-demo-modal': return openStaticDemoModal();
    case 'close-static-demo-modal': return closeStaticDemoModal();
    case 'open-auth-modal': return openAuthModal(el.dataset.arg || undefined);
    case 'close-auth-modal': return closeAuthModal();
    case 'switch-auth-tab': return switchAuthTab(el.dataset.arg);
    case 'demo-login': return handleDemoLogin();
    case 'logout': return handleLogout();
    case 'open-install-modal': return openInstallModal();
    case 'close-install-modal': return closeInstallModal();
    case 'download-installer': return downloadInstaller(el.dataset.arg);
    case 'open-quota-and-install':
      closeQuotaModal();
      return openInstallModal();
    case 'close-quota-modal': return closeQuotaModal();
    case 'open-owner-modal': return openOwnerModal();
    case 'close-owner-modal': return closeOwnerModal();
    case 'submit-owner-login': return submitOwnerLogin();
    case 'switch-target-tab': return switchTargetTab(el.dataset.arg);
    case 'fetch-custom-target': return fetchCustomTarget();
    case 'load-esm-preset': return loadEsmPreset(el.dataset.arg);
    case 'fold-denovo': return foldDeNovoSequence();
    case 'set-rounds': return setRounds(parseInt(el.dataset.arg || '2', 10));
    case 'run-discovery': return runDiscovery();
    case 'open-raw-receipt': return openRawReceiptModal();
    case 'close-raw-receipt': return closeRawReceiptModal();
    case 'copy-raw-receipt': return copyRawReceiptJson();
    case 'export-run-json': return exportActiveRunJson();
    case 'open-3d-modal': return open3DModal();
    case 'close-3d-modal': return close3DModalDirect();
    case 'toggle-3d-spin': return toggle3DSpin();
    case 'toggle-3d-surface': return toggle3DSurface();
    case 'reset-3d-view': return reset3DView();
    case 'close-resistance-modal': return closeResistanceModal();
    case 'copy-evolved-smiles': return copyEvolvedSmiles();
    case 'adopt-evolved-scaffold': return adoptEvolvedScaffold();
    case 'close-robot-modal': return closeRobotModal();
    case 'copy-ot2-code': return copyOT2Code();
    case 'download-ot2-py': return downloadCurrentOT2Py();
    case 'lab-card': return generateLabCard();
    case 'robot-protocol': return generateRobotProtocol();
    case 'resistance-test': return runResistanceStressTest();
    case 'generate-ind-pdf': return generateINDPdf();
    case 'download-dossier': return downloadDossier();
    case 'export-leads-csv': return exportLeadsCSV();
    case 'download-sdf': return downloadSDF();
    case 'export-smiles': return downloadSMI();
    case 'select-lead': return selectLead(parseInt(el.dataset.leadIndex || '0', 10));
    case 'select-docked-pose': return selectDockedPose(parseInt(el.dataset.arg || '0', 10));
    case 'focus-contact': return focusContactIn3D(parseInt(el.dataset.arg || '0', 10));
    case 'load-wb-preset': return loadWorkbenchPreset(el.dataset.arg);
    case 'tweak-smiles': return tweakSmiles(el.dataset.arg);
    case 'trigger-redock': return triggerRedockFromWorkbench();
    case 'revert-lead': return revertSelectedLead();
    case 'restore-run-history': return restoreRunFromHistory(el.dataset.arg);
    default: return undefined;
  }
}

document.addEventListener('click', (e) => {
  const menuWrap = e.target?.closest ? e.target.closest('.studio-menu-wrap') : null;
  if (!menuWrap) closeHeaderMenu();
  if (e.target && e.target.hasAttribute && e.target.hasAttribute('data-backdrop-close')) {
    dispatchAction(e.target.getAttribute('data-backdrop-close'), e.target, e);
    return;
  }
  const trigger = e.target?.closest ? e.target.closest('[data-action]') : null;
  if (trigger) {
    dispatchAction(trigger.getAttribute('data-action'), trigger, e);
  }
});

document.addEventListener('change', (e) => {
  const trigger = e.target?.closest ? e.target.closest('[data-change-action]') : null;
  if (!trigger) return;
  if (trigger.getAttribute('data-change-action') === 'update-target-info') {
    updateTargetInfo();
  }
});

document.addEventListener('input', (e) => {
  const el = e.target?.closest ? e.target.closest('[data-input-action]') : null;
  if (!el) return;
  const act = el.getAttribute('data-input-action');
  if (act === 'custom-target-input') {
    onCustomTargetInput(el.value);
  } else if (act === 'update-seq-count') {
    updateSeqCount();
  } else if (act === 'candidate-slider') {
    const numEl = document.getElementById('candidateNum');
    if (numEl) numEl.textContent = el.value;
  } else if (act === 'email-validation') {
    handleEmailInputValidation(el, el.getAttribute('data-feedback-id') || '');
  } else if (act === 'workbench-input') {
    onWorkbenchInput(el.value);
  }
});

document.addEventListener('submit', (e) => {
  const form = e.target;
  if (!form || !form.getAttribute) return;
  const act = form.getAttribute('data-submit-action');
  if (act === 'auth-login') handleAuthLogin(e);
  else if (act === 'auth-register') handleAuthRegister(e);
  else if (act === 'feedback-submit') handleFeedbackSubmit(e);
});

// ─── Universal Keyboard Listeners (Escape & Non-Native Card Triggers) ────────
window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' || e.key === 'Esc') {
    closeHeaderMenu();
    const openDialogs = Array.from(document.querySelectorAll('dialog[open]'));
    if (openDialogs.length > 0) {
      e.preventDefault();
      const modalDialogs = openDialogs.filter((d) => {
        try {
          return d.matches(':modal');
        } catch (_) {
          return d.id !== 'tourCardModal';
        }
      });
      const topmost = modalDialogs.length > 0
        ? modalDialogs[modalDialogs.length - 1]
        : openDialogs[openDialogs.length - 1];
      if (topmost.id === 'tourCardModal') {
        closeInteractiveTour();
      } else if (topmost.id === 'threeDModal') {
        close3DModalDirect();
      } else {
        closeModalDialog(topmost);
      }
    }
    return;
  }
  if (e.key === 'Enter' && e.target?.getAttribute?.('data-enter-action') === 'submit-owner-login') {
    submitOwnerLogin();
    return;
  }
  if ((e.key === 'Enter' || e.key === ' ') && e.target?.getAttribute?.('data-action') === 'select-lead') {
    e.preventDefault();
    selectLead(parseInt(e.target.getAttribute('data-lead-index') || '0', 10));
    return;
  }

  const openDialog = document.querySelector('dialog[open]');
  if (openDialog) return;

  if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight' || e.key === 'Home' || e.key === 'End') && e.target?.closest?.('.studio-tabs')) {
    const tabs = Array.from(document.querySelectorAll('.studio-tabs [role="tab"]'));
    const cur = tabs.indexOf(e.target.closest('[role="tab"]'));
    if (cur >= 0) {
      e.preventDefault();
      let next = cur;
      if (e.key === 'ArrowRight') next = (cur + 1) % tabs.length;
      else if (e.key === 'ArrowLeft') next = (cur - 1 + tabs.length) % tabs.length;
      else if (e.key === 'Home') next = 0;
      else if (e.key === 'End') next = tabs.length - 1;
      const key = tabs[next].dataset.arg;
      switchStudioTab(key);
      tabs[next].focus();
      return;
    }
  }

  if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && e.target?.closest?.('#leadsContainer')) {
    const cards = Array.from(document.querySelectorAll('#leadsContainer .lead-card'));
    if (cards.length === 0) return;
    const currentCard = e.target.closest('.lead-card');
    const curIdx = currentCard ? cards.indexOf(currentCard) : 0;
    const delta = e.key === 'ArrowDown' ? 1 : -1;
    const nextIdx = Math.max(0, Math.min(cards.length - 1, curIdx + delta));
    if (nextIdx !== curIdx) {
      e.preventDefault();
      selectLead(nextIdx);
      const updatedCards = document.querySelectorAll('#leadsContainer .lead-card');
      const targetCard = updatedCards[nextIdx];
      if (targetCard) {
        targetCard.focus();
        targetCard.scrollIntoView({ block: 'nearest' });
      }
    }
    return;
  }

  if (
    /^[1-5]$/.test(e.key) &&
    !e.ctrlKey &&
    !e.metaKey &&
    !e.altKey &&
    !e.target?.closest?.('input, textarea, select, [contenteditable]')
  ) {
    const poseIdx = parseInt(e.key, 10) - 1;
    const poses = state.currentSelectedLead?.poses || [];
    if (poseIdx >= 0 && poseIdx < poses.length) {
      e.preventDefault();
      selectDockedPose(poseIdx);
    }
  }
});
