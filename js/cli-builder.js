/**
 * BioNeMo NIM Inference Benchmark - Quick Start Command Switcher
 * Module: ./js/cli-builder.js
 */

import { escapeHtml, copyToClipboard } from './shared/dom-utils.js';

const PRESETS = {
  mock: {
    endpoint: 'health.api.nvidia.com',
    target: '7RPZ',
    poses: 5,
    batchSize: 16,
    outputFormat: 'json',
    admetFilter: true,
    mock: true
  },
  kras: {
    endpoint: 'health.api.nvidia.com',
    target: '7RPZ',
    poses: 10,
    batchSize: 32,
    outputFormat: 'pdf',
    admetFilter: true,
    mock: false
  },
  full: {
    endpoint: 'localhost:8000',
    target: 'ALL_TARGETS',
    poses: 5,
    batchSize: 64,
    outputFormat: 'csv',
    admetFilter: true,
    mock: true
  }
};

let activeKey = 'mock';

function formatRaw(cfg) {
  const lines = [
    'python run_benchmark.py \\',
    `  --endpoint "${cfg.endpoint}" \\`,
    `  --target ${cfg.target} \\`,
    `  --poses ${cfg.poses} \\`,
    `  --batch-size ${cfg.batchSize} \\`,
    `  --output-format ${cfg.outputFormat}`
  ];
  if (cfg.admetFilter) lines[lines.length - 1] += ' \\', lines.push('  --admet-filter');
  if (cfg.mock) lines[lines.length - 1] += ' \\', lines.push('  --mock');
  return lines.join('\n');
}

function render(terminalEl) {
  if (!terminalEl) return;
  const cfg = PRESETS[activeKey] || PRESETS.mock;
  let html = `<span class="cmd-bin">python run_benchmark.py</span> \\\n`;
  html += `  <span class="cmd-flag">--endpoint</span> <span class="cmd-val">"${escapeHtml(cfg.endpoint)}"</span> \\\n`;
  html += `  <span class="cmd-flag">--target</span> <span class="cmd-val">${escapeHtml(cfg.target)}</span> \\\n`;
  html += `  <span class="cmd-flag">--poses</span> <span class="cmd-val">${escapeHtml(cfg.poses)}</span> \\\n`;
  html += `  <span class="cmd-flag">--batch-size</span> <span class="cmd-val">${escapeHtml(cfg.batchSize)}</span> \\\n`;
  html += `  <span class="cmd-flag">--output-format</span> <span class="cmd-val">${escapeHtml(cfg.outputFormat)}</span>`;
  if (cfg.admetFilter) html += ` \\\n  <span class="cmd-flag">--admet-filter</span>`;
  if (cfg.mock) html += ` \\\n  <span class="cmd-flag">--mock</span>`;
  terminalEl.innerHTML = html;
}

function init() {
  const terminalEl = document.getElementById('cli-terminal-code');
  const btnCopy = document.getElementById('btn-copy-cli-command');
  const presetBtns = Array.from(document.querySelectorAll('.cli-preset-btn'));
  if (!terminalEl) return;

  presetBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      const key = btn.dataset.preset;
      if (!key || !PRESETS[key]) return;
      activeKey = key;
      presetBtns.forEach((b) => {
        const isActive = b === btn;
        b.classList.toggle('active', isActive);
        b.setAttribute('aria-pressed', isActive ? 'true' : 'false');
        if (b.getAttribute('role') === 'tab') {
          b.setAttribute('aria-selected', isActive ? 'true' : 'false');
        }
      });
      render(terminalEl);
    });
  });

  if (btnCopy) {
    btnCopy.addEventListener('click', async () => {
      const ok = await copyToClipboard(formatRaw(PRESETS[activeKey] || PRESETS.mock));
      if (!ok) return;
      const orig = btnCopy.innerHTML;
      btnCopy.textContent = 'Copied!';
      setTimeout(() => { btnCopy.innerHTML = orig; }, 1800);
    });
  }

  render(terminalEl);
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}
