/**
 * BioNeMo NIM Inference Benchmark - Log-Scale Dumbbell Chart & Matrix Drawer
 * Module: ./js/charts.js
 * 
 * Implements:
 * 1. Logarithmic Dumbbell Plot (0.05s to 200s) comparing AMD EPYC 7763 vs NVIDIA H100 SXM5.
 * 2. Precision hover tooltips with output parity metrics (RMSD, Cosine Similarity).
 * 3. Collapsible Telemetry Matrix Drawer with real-time text filter and model pills.
 * 4. Sortable table columns and one-click CSV / JSON export engines.
 */

import { escapeHtml, toCsvCell, downloadBlob } from './shared/dom-utils.js';

  let benchmarkData = null;
  let activeFilter = 'all';
  let searchTerm = '';
  let sortColumn = 'speedup_multiplier';
  let sortAscending = false;
  let listenersBound = false;

  // Logarithmic scale parameters (0.05s to 200s)
  const MIN_VAL = 0.05;
  const MAX_VAL = 200.0;
  const LOG_MIN = Math.log10(MIN_VAL);
  const LOG_MAX = Math.log10(MAX_VAL);
  const LOG_RANGE = LOG_MAX - LOG_MIN;

  const AXIS_TICKS = [
    { val: 0.05, label: "0.05s" },
    { val: 0.1, label: "0.1s" },
    { val: 0.5, label: "0.5s" },
    { val: 1.0, label: "1.0s" },
    { val: 5.0, label: "5.0s" },
    { val: 10.0, label: "10s" },
    { val: 50.0, label: "50s" },
    { val: 100.0, label: "100s" },
    { val: 200.0, label: "200s" }
  ];

  function getXPos(val, startX, plotWidth) {
    const num = Number(val);
    const clamped = Math.max(MIN_VAL, Math.min(MAX_VAL, Number.isFinite(num) ? num : MIN_VAL));
    const logVal = Math.log10(clamped);
    const fraction = (logVal - LOG_MIN) / LOG_RANGE;
    return startX + fraction * plotWidth;
  }

  /**
   * Render SVG Log-scale Dumbbell Chart
   */
  function renderDumbbellChart(container, benchmarks) {
    if (!container || !benchmarks || benchmarks.length === 0) return;

    const svgWidth = 780;
    const rowHeight = 54;
    const topMargin = 48;
    const bottomMargin = 36;
    const svgHeight = topMargin + benchmarks.length * rowHeight + bottomMargin;

    const startX = 200; // Room for left labels
    const endX = 680;   // Room for right speedup badges
    const plotWidth = endX - startX;

    let svgHtml = `
      <svg class="dumbbell-svg" viewBox="0 0 ${svgWidth} ${svgHeight}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Log-scale latency dumbbell chart">
        <defs>
          <linearGradient id="tether-grad" gradientUnits="userSpaceOnUse" x1="${startX}" y1="0" x2="${endX}" y2="0">
            <stop offset="0%" stop-color="var(--color-signal-green)" />
            <stop offset="100%" stop-color="var(--color-ember-cpu)" />
          </linearGradient>
        </defs>

        <!-- Background Axis Lines & Ticks -->
        <g class="axis-group">
    `;

    // Draw vertical log tick lines
    AXIS_TICKS.forEach((tick) => {
      const x = getXPos(tick.val, startX, plotWidth);
      svgHtml += `
        <line x1="${x.toFixed(1)}" y1="${topMargin - 15}" x2="${x.toFixed(1)}" y2="${svgHeight - bottomMargin + 10}" class="dumbbell-axis-line" />
        <text x="${x.toFixed(1)}" y="${topMargin - 22}" class="dumbbell-axis-text">${tick.label}</text>
      `;
    });

    svgHtml += `</g><g class="rows-group">`;

    // Draw Rows
    benchmarks.forEach((b, idx) => {
      const y = topMargin + idx * rowHeight + rowHeight / 2;
      const gpuNum = Number(b.gpu_latency_s);
      const cpuNum = Number(b.cpu_latency_s);
      const speedupNum = Number(b.speedup_multiplier);
      const xGpu = getXPos(gpuNum, startX, plotWidth);
      const xCpu = getXPos(cpuNum, startX, plotWidth);

      const safeId = escapeHtml(b.id);
      const safeService = escapeHtml(b.nim_service);
      const safeTarget = escapeHtml(b.target_complex);
      const safeGpuRaw = escapeHtml(b.gpu_latency_s);
      const safeCpuRaw = escapeHtml(b.cpu_latency_s);
      const safeSpeedupRaw = escapeHtml(b.speedup_multiplier);
      const safeGpuFmt = escapeHtml(
        Number.isFinite(gpuNum) ? (gpuNum >= 1 ? gpuNum.toFixed(2) : gpuNum.toFixed(3)) : b.gpu_latency_s
      );
      const safeCpuFmt = escapeHtml(Number.isFinite(cpuNum) ? cpuNum.toFixed(1) : b.cpu_latency_s);
      const safeSpeedupFmt = escapeHtml(Number.isFinite(speedupNum) ? speedupNum.toFixed(1) : b.speedup_multiplier);

      svgHtml += `
        <g class="dumbbell-row" data-id="${safeId}" tabindex="0" role="button" aria-label="${safeService}: GPU ${safeGpuRaw}s, CPU ${safeCpuRaw}s, ${safeSpeedupRaw}x">
          <!-- Row Hover Backdrop -->
          <rect x="10" y="${y - rowHeight / 2 + 4}" width="${svgWidth - 20}" height="${rowHeight - 8}" rx="6" fill="rgba(255,255,255,0.02)" class="row-hover-bg" />

          <!-- Left Labels -->
          <text x="20" y="${y - 4}" class="dumbbell-label">${safeService}</text>
          <text x="20" y="${y + 13}" class="dumbbell-sublabel">${safeTarget}</text>

          <!-- Tether Line -->
          <line x1="${xGpu.toFixed(1)}" y1="${y}" x2="${xCpu.toFixed(1)}" y2="${y}" stroke="url(#tether-grad)" stroke-width="2.5" class="dumbbell-tether" />

          <!-- GPU Node (Green) -->
          <circle cx="${xGpu.toFixed(1)}" cy="${y}" r="6" class="dumbbell-point-gpu" />
          <text x="${xGpu.toFixed(1)}" y="${y + 20}" font-family="var(--font-mono)" font-size="10" fill="var(--color-signal-green)" text-anchor="middle">${safeGpuFmt}s</text>

          <!-- CPU Node (Burnt Sienna Diamond for non-color shape differentiation) -->
          <polygon points="${xCpu.toFixed(1)},${y - 6} ${(xCpu + 6).toFixed(1)},${y} ${xCpu.toFixed(1)},${y + 6} ${(xCpu - 6).toFixed(1)},${y}" class="dumbbell-point-cpu" />
          <text x="${xCpu.toFixed(1)}" y="${y + 20}" font-family="var(--font-mono)" font-size="10" fill="var(--color-ember-cpu)" text-anchor="middle">${safeCpuFmt}s</text>

          <!-- Right Speedup Badge -->
          <text x="${svgWidth - 20}" y="${y + 4}" class="dumbbell-speedup-text">${safeSpeedupFmt}x</text>
        </g>
      `;
    });

    svgHtml += `</g></svg>`;
    container.innerHTML = svgHtml;

    // Attach Row Tooltips / Click detail alerts
    const rows = container.querySelectorAll('.dumbbell-row');
    rows.forEach((row) => {
      const id = row.getAttribute('data-id');
      const item = benchmarks.find(b => b.id === id);
      if (!item) return;

      row.addEventListener('mouseenter', (e) => showChartTooltip(e, item));
      row.addEventListener('mousemove', (e) => positionChartTooltip(e));
      row.addEventListener('mouseleave', hideChartTooltip);
      row.addEventListener('focus', () => {
        const rect = row.getBoundingClientRect();
        showChartTooltip({ clientX: rect.left + rect.width * 0.5, clientY: rect.top + 10 }, item);
      });
      row.addEventListener('blur', hideChartTooltip);
      row.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          const rect = row.getBoundingClientRect();
          showChartTooltip({ clientX: rect.left + rect.width * 0.5, clientY: rect.top + 10 }, item);
        }
      });
    });
  }

  // Floating precision tooltip element
  let tooltipEl = null;

  function ensureTooltip() {
    if (!tooltipEl) {
      tooltipEl = document.createElement('div');
      tooltipEl.className = 'dumbbell-tooltip';
      tooltipEl.setAttribute('role', 'tooltip');
      document.body.appendChild(tooltipEl);
      document.addEventListener('keydown', (ev) => {
        if (ev.key === 'Escape') hideChartTooltip();
      });
    }
  }

  function showChartTooltip(e, item) {
    ensureTooltip();
    tooltipEl.innerHTML = `
      <div style="font-family:var(--font-display);font-weight:700;font-size:0.95rem;color:var(--color-ink-primary);margin-bottom:0.25rem;">
        ${escapeHtml(item.nim_service)} &mdash; ${escapeHtml(item.target_complex)}
      </div>
      <div style="font-family:var(--font-mono);font-size:0.75rem;color:var(--color-ink-muted);margin-bottom:0.5rem;">
        Task: ${escapeHtml(item.task_type)}
      </div>
      <div style="display:flex;justify-content:space-between;gap:1rem;margin-bottom:0.25rem;font-family:var(--font-mono);">
        <span style="color:var(--color-signal-green);">H100 SXM5: <strong>${escapeHtml(item.gpu_latency_s)}s</strong></span>
        <span style="color:var(--color-ember-cpu);">EPYC 7763: <strong>${escapeHtml(item.cpu_latency_s)}s</strong></span>
      </div>
      <div style="font-family:var(--font-mono);font-size:0.75rem;color:var(--color-signal-green);font-weight:700;margin-bottom:0.4rem;">
        Acceleration: ${escapeHtml(item.speedup_multiplier)}x
      </div>
      <div style="font-size:0.75rem;color:var(--color-ink-secondary);border-top:1px solid var(--border-hairline);padding-top:0.35rem;">
        Output Parity: ${escapeHtml(item.output_parity_metric)}
      </div>
    `;
    tooltipEl.classList.add('is-visible');
    positionChartTooltip(e);
  }

  function positionChartTooltip(e) {
    if (!tooltipEl) return;
    const tipWidth = Math.min(320, Math.max(220, window.innerWidth - 24));
    const x = Math.max(12, Math.min(window.innerWidth - tipWidth - 12, e.clientX + 12));
    const y = Math.max(12, Math.min(window.innerHeight - 160, e.clientY + 12));
    tooltipEl.style.left = `${x}px`;
    tooltipEl.style.top = `${y}px`;
  }

  function hideChartTooltip() {
    if (tooltipEl) tooltipEl.classList.remove('is-visible');
  }

  /**
   * Render Telemetry Matrix Table
   */
  function renderMatrixTable(tbody, benchmarks) {
    if (!tbody || !benchmarks) return;

    // Filter
    let filtered = benchmarks.filter((b) => {
      const matchesFilter = (activeFilter === 'all') ||
        b.nim_service.toLowerCase().includes(activeFilter.toLowerCase()) ||
        b.id.toLowerCase().includes(activeFilter.toLowerCase());

      const query = searchTerm.toLowerCase();
      const matchesSearch = !searchTerm ||
        b.target_complex.toLowerCase().includes(query) ||
        b.nim_service.toLowerCase().includes(query) ||
        b.task_type.toLowerCase().includes(query) ||
        b.uniprot_id.toLowerCase().includes(query);

      return matchesFilter && matchesSearch;
    });

    // Sort
    filtered.sort((a, b) => {
      let valA = a[sortColumn];
      let valB = b[sortColumn];
      if (typeof valA === 'string') valA = valA.toLowerCase();
      if (typeof valB === 'string') valB = valB.toLowerCase();

      if (valA < valB) return sortAscending ? -1 : 1;
      if (valA > valB) return sortAscending ? 1 : -1;
      return 0;
    });

    if (filtered.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="7" style="text-align:center;padding:2rem;color:var(--color-ink-muted);font-family:var(--font-mono);">
            No benchmark records match query "${escapeHtml(searchTerm)}".
          </td>
        </tr>
      `;
      return;
    }

    let rowsHtml = '';
    filtered.forEach((b) => {
      const cpuNum = Number(b.cpu_latency_s);
      const gpuNum = Number(b.gpu_latency_s);
      const speedupNum = Number(b.speedup_multiplier);
      const safeCpu = escapeHtml(Number.isFinite(cpuNum) ? cpuNum.toFixed(2) : b.cpu_latency_s);
      const safeGpu = escapeHtml(Number.isFinite(gpuNum) ? gpuNum.toFixed(3) : b.gpu_latency_s);
      const safeSpeedup = escapeHtml(Number.isFinite(speedupNum) ? speedupNum.toFixed(1) : b.speedup_multiplier);

      rowsHtml += `
        <tr>
          <td style="font-weight:600;">
            ${escapeHtml(b.nim_service)}
            <div style="font-size:0.75rem;color:var(--color-ink-muted);font-family:var(--font-mono);">${escapeHtml(b.nim_container)}</div>
          </td>
          <td>
            ${escapeHtml(b.target_complex)}
            <div style="font-size:0.75rem;color:var(--color-ink-muted);font-family:var(--font-mono);">${escapeHtml(b.uniprot_id)} (${escapeHtml(b.input_spec)})</div>
          </td>
          <td style="font-size:0.8rem;color:var(--color-ink-secondary);">${escapeHtml(b.task_type)}</td>
          <td class="matrix-td-mono" style="color:var(--color-ember-cpu);font-weight:600;">${safeCpu}s</td>
          <td class="matrix-td-mono" style="color:var(--color-signal-green);font-weight:600;">${safeGpu}s</td>
          <td class="matrix-td-mono">
            <span class="badge-measured" style="font-weight:700;">${safeSpeedup}x</span>
          </td>
          <td style="font-size:0.75rem;color:var(--color-ink-muted);font-family:var(--font-mono);">${escapeHtml(b.output_parity_metric)}</td>
        </tr>
      `;
    });

    tbody.innerHTML = rowsHtml;
  }

  /**
   * Export Utilities (CSV & JSON)
   */
  function exportCSV(benchmarks) {
    const headers = ["ID", "Target Complex", "UniProt", "NIM Service", "Task Type", "CPU Latency (s)", "H100 GPU Latency (s)", "Speedup Multiplier", "Output Parity"];
    const rows = (benchmarks || []).map(b => [
      toCsvCell(b.id),
      toCsvCell(b.target_complex),
      toCsvCell(b.uniprot_id),
      toCsvCell(b.nim_service),
      toCsvCell(b.task_type),
      toCsvCell(b.cpu_latency_s),
      toCsvCell(b.gpu_latency_s),
      toCsvCell(b.speedup_multiplier),
      toCsvCell(b.output_parity_metric)
    ]);

    const csvContent = [headers.map(toCsvCell).join(','), ...rows.map(r => r.join(','))].join('\n');
    downloadBlob(csvContent, 'bionemo_benchmark_summary.csv', 'text/csv;charset=utf-8;');
  }

  function exportJSON(data) {
    const jsonStr = JSON.stringify(data, null, 2);
    downloadBlob(jsonStr, 'bionemo_benchmark_summary.json', 'application/json;charset=utf-8;');
  }

  function bindEventListeners() {
    if (listenersBound) return;
    listenersBound = true;

    const drawerHeader = document.getElementById('drawer-header');
    const drawerChevron = document.getElementById('drawer-chevron');
    const drawerContent = document.getElementById('drawer-content');

    if (drawerHeader && drawerContent) {
      drawerHeader.addEventListener('click', () => {
        const isOpen = drawerContent.classList.toggle('open');
        drawerHeader.classList.toggle('open', isOpen);
        drawerHeader.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
        if (drawerChevron) drawerChevron.classList.toggle('open', isOpen);
      });
    }

    const searchInput = document.getElementById('table-search-input');
    if (searchInput) {
      searchInput.addEventListener('input', (e) => {
        searchTerm = e.target.value;
        const tbody = document.getElementById('matrix-table-body');
        if (tbody && benchmarkData) renderMatrixTable(tbody, benchmarkData.benchmarks || []);
      });
    }

    const filterPills = document.querySelectorAll('.matrix-filter-pill');
    filterPills.forEach((pill) => {
      pill.addEventListener('click', () => {
        filterPills.forEach(p => p.classList.remove('active'));
        pill.classList.add('active');
        activeFilter = pill.getAttribute('data-filter') || 'all';
        const tbody = document.getElementById('matrix-table-body');
        if (tbody && benchmarkData) renderMatrixTable(tbody, benchmarkData.benchmarks || []);
      });
    });

    function updateSortAria() {
      const sortableThs = document.querySelectorAll('.matrix-table th[data-sort], .matrix-table th.sortable-th, .matrix-table th:has([data-sort])');
      sortableThs.forEach((th) => {
        const trigger = th.matches('[data-sort]') ? th : th.querySelector('[data-sort]');
        const col = trigger ? trigger.getAttribute('data-sort') : null;
        if (!col) return;
        th.setAttribute('aria-sort', col === sortColumn ? (sortAscending ? 'ascending' : 'descending') : 'none');
      });
    }

    const sortTriggers = Array.from(document.querySelectorAll('.matrix-table [data-sort], .sortable-th')).filter((el) => {
      if (el.tagName === 'TH' && el.querySelector('button[data-sort]')) return false;
      return Boolean(el.getAttribute('data-sort'));
    });

    const handleSortActivation = (el) => {
      const col = el.getAttribute('data-sort');
      if (!col) return;
      if (sortColumn === col) {
        sortAscending = !sortAscending;
      } else {
        sortColumn = col;
        sortAscending = false;
      }
      updateSortAria();
      const tbody = document.getElementById('matrix-table-body');
      if (tbody && benchmarkData) renderMatrixTable(tbody, benchmarkData.benchmarks || []);
    };

    sortTriggers.forEach((el) => {
      el.addEventListener('click', () => handleSortActivation(el));
      if (el.tagName !== 'BUTTON') {
        el.setAttribute('tabindex', el.getAttribute('tabindex') || '0');
        el.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            handleSortActivation(el);
          }
        });
      }
    });
    updateSortAria();

    const btnCsv = document.getElementById('btn-export-csv');
    const btnJson = document.getElementById('btn-export-json');

    if (btnCsv) {
      btnCsv.addEventListener('click', () => {
        if (benchmarkData) exportCSV(benchmarkData.benchmarks || []);
      });
    }
    if (btnJson) {
      btnJson.addEventListener('click', () => {
        if (benchmarkData) exportJSON(benchmarkData);
      });
    }
  }

  function setupComponent() {
    const data = window.BioNeMoData || (window.BioNeMoHydrator ? window.BioNeMoHydrator.getFallbackData() : null);
    if (!data) return;

    benchmarkData = data;
    const benchmarks = data.benchmarks || [];

    const chartContainer = document.getElementById('dumbbell-chart-container');
    if (chartContainer) {
      renderDumbbellChart(chartContainer, benchmarks);
    }

    const tbody = document.getElementById('matrix-table-body');
    if (tbody) {
      renderMatrixTable(tbody, benchmarks);
    }

    bindEventListeners();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', setupComponent);
  } else {
    setupComponent();
  }

  window.addEventListener('bionemo:data-ready', (e) => {
    benchmarkData = e.detail;
    setupComponent();
  });
