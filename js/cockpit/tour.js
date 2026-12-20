/**
 * 5-Step Developer Quickstart Engine for BioNeMo Cockpit (Non-modal <dialog>).
 */

import { state } from './state.js';
import { showToast, updateTargetInfo, selectLead, switchStudioTab } from './ui-controls.js';
import { runDiscovery } from './api.js';
import { openModalDialog, closeModalDialog } from '../shared/dom-utils.js';

export const TOUR_STEPS = [
  {
    step: 1,
    title: '1/4: Discovery — pick a target & screen',
    techBadge: 'Discovery',
    whatIs: 'Filter 17 benchmark complexes by category, fetch a custom RCSB PDB ID, or fold a FASTA sequence, then run screening.',
    whatToDo: 'Click "Run step" to load KRAS G12D (7RPZ) and execute screening on the Discovery tab.',
    action: () => {
      switchStudioTab('discovery');
      const select = document.getElementById('targetSelect');
      if (select) {
        select.value = '7RPZ';
        updateTargetInfo();
      }
      showToast('Loaded KRAS G12D (PDB: 7RPZ).');
      runDiscovery();
    }
  },
  {
    step: 2,
    title: '2/4: Structure & Dossier — inspect 3D poses',
    techBadge: 'Structure & Dossier',
    whatIs: 'Inspect the slate-silver receptor and emerald docked pose with Cartoon, Sticks, or Surface views, PNG export, and smooth-focus binding contacts.',
    whatToDo: 'Click "Run step" to open the top lead in the Structure & Dossier tab.',
    action: () => {
      if (state.currentLeads && state.currentLeads.length > 0) {
        selectLead(0);
      }
      switchStudioTab('structure');
    }
  },
  {
    step: 3,
    title: '3/4: Chem Lab & Synthesis — edit & stress-test',
    techBadge: 'Chem Lab & Synthesis',
    whatIs: 'Edit SMILES scaffolds on a full-width input, re-dock analogs, inspect the flat BRICS synthesis tree, export OT-2 scripts, or run resistance checks.',
    whatToDo: 'Click "Run step" to open Chem Lab & Synthesis and focus the SMILES editor.',
    action: () => {
      switchStudioTab('chemlab');
      const input = document.getElementById('workbenchSmilesInput');
      if (input) input.focus();
      else showToast('Run step 1 first to load a lead into Chem Lab.');
    }
  },
  {
    step: 4,
    title: '4/4: Benchmarks & Exports — compare & download',
    techBadge: 'Benchmarks & Exports',
    whatIs: 'Review H100 vs. Host CPU illustrative reference profiles and export Markdown dossiers, sanitized CSV tables, SDF poses, SMILES, or raw JSON.',
    whatToDo: 'Click "Run step" to open the Benchmarks & Exports tab.',
    action: () => {
      switchStudioTab('benchmarks');
    }
  }
];

let keyHandlerBound = false;

export function startInteractiveTour() {
  state.currentTourStep = 0;
  const modal = document.getElementById('tourCardModal');
  if (modal) {
    openModalDialog(modal, { nonModal: true });
    if (!modal.dataset.cancelBound) {
      modal.dataset.cancelBound = '1';
      modal.addEventListener('cancel', (e) => {
        e.preventDefault();
        closeInteractiveTour();
      });
    }
  }
  if (!keyHandlerBound) {
    keyHandlerBound = true;
    window.addEventListener('keydown', (e) => {
      const m = document.getElementById('tourCardModal');
      if (!m || !m.open) return;
      const activeEl = document.activeElement;
      const inEditable = Boolean(
        e.target?.closest?.('input, textarea, select, [contenteditable]') ||
        (activeEl && (
          activeEl.tagName === 'INPUT' ||
          activeEl.tagName === 'TEXTAREA' ||
          activeEl.tagName === 'SELECT' ||
          activeEl.isContentEditable
        ))
      );
      if (e.key === 'ArrowRight') {
        if (inEditable) return;
        e.preventDefault();
        nextTourStep();
      } else if (e.key === 'ArrowLeft') {
        if (inEditable) return;
        e.preventDefault();
        prevTourStep();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        closeInteractiveTour();
      }
    });
  }
  renderTourStep(0);
}

export function closeInteractiveTour() {
  try { localStorage.setItem('bionemo_guide_seen', 'true'); } catch (_) {}
  closeModalDialog(document.getElementById('tourCardModal'));
}

export function renderTourStep(index) {
  if (index < 0 || index >= TOUR_STEPS.length) return;
  state.currentTourStep = index;
  const step = TOUR_STEPS[index];

  const badge = document.getElementById('tourStepBadge');
  const techBadge = document.getElementById('tourTechBadge');
  const progBar = document.getElementById('tourProgressBar');
  const title = document.getElementById('tourStepTitle');
  const whatIs = document.getElementById('tourWhatIs');
  const whatToDo = document.getElementById('tourWhatToDo');
  const btnPrev = document.getElementById('btnTourPrev');
  const btnNext = document.getElementById('btnTourNext');

  if (badge) badge.textContent = `Step ${step.step} of ${TOUR_STEPS.length}`;
  if (techBadge) techBadge.textContent = step.techBadge;
  if (progBar) progBar.style.width = `${((index + 1) / TOUR_STEPS.length) * 100}%`;
  if (title) title.textContent = step.title;
  if (whatIs) whatIs.textContent = step.whatIs;
  if (whatToDo) whatToDo.textContent = step.whatToDo;

  if (btnPrev) {
    btnPrev.disabled = index === 0;
    btnPrev.style.opacity = index === 0 ? '0.4' : '1.0';
    btnPrev.style.cursor = index === 0 ? 'not-allowed' : 'pointer';
  }

  if (btnNext) {
    btnNext.textContent = index === TOUR_STEPS.length - 1 ? 'Finish' : 'Next Step →';
  }
}

export function nextTourStep() {
  if (state.currentTourStep >= TOUR_STEPS.length - 1) {
    closeInteractiveTour();
    return;
  }
  renderTourStep(state.currentTourStep + 1);
}

export function prevTourStep() {
  if (state.currentTourStep <= 0) return;
  renderTourStep(state.currentTourStep - 1);
}

export function executeTourAction() {
  const step = TOUR_STEPS[state.currentTourStep];
  if (step && typeof step.action === 'function') {
    step.action();
  }
}
