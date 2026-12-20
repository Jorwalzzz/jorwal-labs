/**
 * BioNeMo NIM Inference Benchmark - Lead Candidate Evaluator & Pareto Scatter
 * Module: ./js/lead-evaluator.js
 * 
 * Implements:
 * 1. Unclipped lead candidate matrix with non-wrapping monospace IDs.
 * 2. Distinct DiffDock screening score (-4.81 kcal/mol) vs MM-GBSA rescore (-10.82 kcal/mol).
 * 3. Custom Retina SVG Pareto Scatter plot (Affinity vs. QED, radius by SAScore, Pareto curve).
 * 4. Bidirectional hover/click synchronization between table rows and scatter points.
 * 5. In-browser Drag-and-Drop CSV / JSON parser with instant re-rendering.
 */

import { escapeHtml } from './shared/dom-utils.js';

  // Security & Upload DoS Guard limits
  const MAX_FILE_BYTES = 5 * 1024 * 1024; // 5 MB
  const MAX_ROWS = 5000;

  // Ground-truth dataset from results/screened_candidates_summary.csv & DOSSIER
  const DEFAULT_CANDIDATES = [
    {
      id: "NIM-LEAD-01-03",
      smiles: "O=C(N1CCN(C2=NC=C(F)C3=C2C(C4=C(F)C=CC=C4F)=CC=C3)CC1)C5=C(N)N=C6C(F)=CC=CC6=C5",
      affinity: -4.81,
      mmgbsa: -10.82,
      confidence: 0.98,
      qed: 0.309,
      mw: 531.51,
      logp: 5.55,
      sascore: 7.74,
      pains: 0,
      ro5Violations: 2,
      isPareto: true,
      verdict: "PARETO OPTIMAL"
    },
    {
      id: "NIM-LEAD-01-01",
      smiles: "O=C(N1CCN(C2=NC=C(Cl)C3=C2C(C4=C(F)C=CC=C4F)=CC=C3)CC1)C5=C(N)N=C6C(F)=CC=CC6=C5",
      affinity: -4.80,
      mmgbsa: -10.45,
      confidence: 0.98,
      qed: 0.297,
      mw: 547.97,
      logp: 6.07,
      sascore: 7.85,
      pains: 0,
      ro5Violations: 2,
      isPareto: false,
      verdict: "SCREENING HIT"
    },
    {
      id: "NIM-LEAD-01-04",
      smiles: "CC1CN(CCN1)C(=O)C2=C(N)N=C3C(F)=CC=CC3=C2C4=NC=C(Cl)C5=C4C(C6=C(F)C=CC=C6F)=CC=C5",
      affinity: -4.56,
      mmgbsa: -10.12,
      confidence: 0.98,
      qed: 0.274,
      mw: 562.00,
      logp: 6.20,
      sascore: 7.90,
      pains: 0,
      ro5Violations: 2,
      isPareto: false,
      verdict: "SCREENING HIT"
    },
    {
      id: "NIM-LEAD-01-02",
      smiles: "O=C(N1CCN(C2=NC=C(Cl)C3=C2C(C4=C(F)C=CC=C4F)=CC=C3)CC1)C5=C(N)N=C6C(Cl)=CC=CC6=C5",
      affinity: -3.95,
      mmgbsa: -9.65,
      confidence: 0.98,
      qed: 0.268,
      mw: 564.42,
      logp: 6.58,
      sascore: 7.96,
      pains: 0,
      ro5Violations: 2,
      isPareto: false,
      verdict: "BORDERLINE"
    }
  ];

  let currentCandidates = [...DEFAULT_CANDIDATES];
  let hoveredCandidateId = null;

  // DOM elements cache
  let tableBodyEl = null;
  let paretoContainerEl = null;
  let dropzoneEl = null;
  let fileInputEl = null;
  let btnSampleBatch = null;

  /**
   * Calculate Multi-Objective Pareto Frontier (Max Affinity / Min deltaG & Max QED).
   * Secondary descending QED sort breaks affinity ties so dominated points never enter the front.
   */
  export function computeParetoFrontier(candidates) {
    if (!Array.isArray(candidates) || candidates.length === 0) return [];
    const sorted = candidates.toSorted(
      (a, b) => (a.affinity - b.affinity) || (b.qed - a.qed)
    ); // Most negative deltaG first, highest QED first on tie
    const frontier = [];
    let maxQedSoFar = -Infinity;

    sorted.forEach((c) => {
      if (c.qed > maxQedSoFar) {
        c.isPareto = true;
        frontier.push(c);
        maxQedSoFar = c.qed;
      } else {
        c.isPareto = false;
      }
    });

    return frontier;
  }

  /**
   * Compute Lipinski Rule of 5 violations across all 4 canonical criteria:
   * MW <= 500, LogP <= 5, HBD <= 5, HBA <= 10.
   */
  export function computeRo5Violations({ mw, logp, hbd, hba }) {
    let violations = 0;
    if (Number.isFinite(mw) && mw > 500) violations += 1;
    if (Number.isFinite(logp) && logp > 5) violations += 1;
    if (Number.isFinite(hbd) && hbd > 5) violations += 1;
    if (Number.isFinite(hba) && hba > 10) violations += 1;
    return violations;
  }

  /**
   * Generate clean axis ticks dynamically across [min, max].
   */
  export function generateAxisTicks(min, max, targetCount = 5) {
    if (!Number.isFinite(min) || !Number.isFinite(max) || max <= min) return [];
    const rawStep = (max - min) / Math.max(2, targetCount);
    const magnitude = Math.pow(10, Math.floor(Math.log10(rawStep)));
    const residual = rawStep / magnitude;
    let niceMult = 1;
    if (residual > 5) niceMult = 10;
    else if (residual > 2.5) niceMult = 5;
    else if (residual > 1.5) niceMult = 2;
    else if (residual > 1) niceMult = 1.5;
    const step = niceMult * magnitude;
    const firstTick = Math.ceil((min - step * 1e-6) / step) * step;
    const ticks = [];
    for (let t = firstTick; t <= max + step * 1e-6; t += step) {
      const rounded = Number(t.toPrecision(10));
      if (rounded >= min - 1e-9 && rounded <= max + 1e-9) {
        ticks.push(rounded);
      }
    }
    return ticks;
  }

  /**
   * Render Custom Retina SVG Pareto Scatter Plot
   */
  function renderParetoScatter(container, candidates) {
    if (!container) return;
    if (!Array.isArray(candidates) || candidates.length === 0) {
      container.innerHTML = `<div class="text-mono-meta" style="padding:2rem;text-align:center;">No candidates loaded for Pareto analysis.</div>`;
      return;
    }

    const validCandidates = candidates.filter(c => Number.isFinite(c?.affinity) && Number.isFinite(c?.qed));
    if (validCandidates.length === 0) {
      container.innerHTML = `<div class="text-mono-meta" style="padding:2rem;text-align:center;">No finite affinity/QED coordinates available.</div>`;
      return;
    }

    const width = 560;
    const height = 340;
    const padding = { top: 28, right: 32, bottom: 50, left: 60 };
    const plotW = width - padding.left - padding.right;
    const plotH = height - padding.top - padding.bottom;

    // Extents computed iteratively (avoids call-stack overflow on large datasets)
    let rawMinAff = Infinity;
    let rawMaxAff = -Infinity;
    let rawMinQed = Infinity;
    let rawMaxQed = -Infinity;
    for (const c of validCandidates) {
      if (c.affinity < rawMinAff) rawMinAff = c.affinity;
      if (c.affinity > rawMaxAff) rawMaxAff = c.affinity;
      if (c.qed < rawMinQed) rawMinQed = c.qed;
      if (c.qed > rawMaxQed) rawMaxQed = c.qed;
    }

    const minAffinity = Math.min(-5.2, rawMinAff - 0.2);
    const maxAffinity = Math.max(-3.5, rawMaxAff + 0.2);
    const minQed = Math.max(0, Math.min(0.15, rawMinQed - 0.05));
    const maxQed = rawMaxQed <= 1.0
      ? Math.min(1.05, Math.max(0.60, rawMaxQed + 0.05))
      : rawMaxQed + 0.05;
    const affSpan = (maxAffinity - minAffinity) || 1;
    const qedSpan = (maxQed - minQed) || 1;

    function scaleX(aff) {
      // More negative (stronger binding) on left
      return padding.left + ((aff - minAffinity) / affSpan) * plotW;
    }

    function scaleY(q) {
      // Higher QED (better drug-likeness) on top
      return height - padding.bottom - ((q - minQed) / qedSpan) * plotH;
    }

    // Sort Pareto points to form curve
    const paretoPoints = validCandidates.filter(c => c.isPareto).sort((a, b) => a.affinity - b.affinity);

    let curvePath = '';
    if (paretoPoints.length > 1) {
      curvePath = `M ${scaleX(paretoPoints[0].affinity)} ${scaleY(paretoPoints[0].qed)} ` +
        paretoPoints.slice(1).map(p => `L ${scaleX(p.affinity)} ${scaleY(p.qed)}`).join(' ');
    }

    let svgHtml = `
      <svg class="pareto-svg" viewBox="0 0 ${width} ${height}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Pareto Scatter Plot: Binding Affinity vs. QED">
        <!-- Axes Grid Lines -->
        <g class="grid-group">
    `;

    // Horizontal grid ticks (QED) computed dynamically
    const yTicks = generateAxisTicks(minQed, maxQed, 5);
    yTicks.forEach(tick => {
      const y = scaleY(tick);
      svgHtml += `
        <line x1="${padding.left}" y1="${y}" x2="${width - padding.right}" y2="${y}" class="pareto-axis-grid" />
        <text x="${padding.left - 8}" y="${y + 3}" class="pareto-axis-text" text-anchor="end">${tick.toFixed(2)}</text>
      `;
    });

    // Vertical grid ticks (Affinity deltaG) computed dynamically
    const xTicks = generateAxisTicks(minAffinity, maxAffinity, 5);
    const xStep = xTicks.length > 1 ? Math.abs(xTicks[1] - xTicks[0]) : 0.5;
    const xDecimals = xStep < 0.5 ? 2 : 1;
    xTicks.forEach(tick => {
      const x = scaleX(tick);
      svgHtml += `
        <line x1="${x}" y1="${padding.top}" x2="${x}" y2="${height - padding.bottom}" class="pareto-axis-grid" />
        <text x="${x}" y="${height - padding.bottom + 18}" class="pareto-axis-text" text-anchor="middle">${tick.toFixed(xDecimals)}</text>
      `;
    });

    svgHtml += `
        <!-- Axes Lines -->
        <line x1="${padding.left}" y1="${height - padding.bottom}" x2="${width - padding.right}" y2="${height - padding.bottom}" class="pareto-axis-line" stroke-width="1.5" />
        <line x1="${padding.left}" y1="${padding.top}" x2="${padding.left}" y2="${height - padding.bottom}" class="pareto-axis-line" stroke-width="1.5" />

        <!-- Axis Labels -->
        <text x="${padding.left + plotW / 2}" y="${height - 12}" font-family="var(--font-mono)" font-size="11" fill="var(--color-ink-secondary)" text-anchor="middle">
          Binding Affinity &Delta;G (kcal/mol) &larr; Stronger
        </text>
        <text x="18" y="${padding.top + plotH / 2}" font-family="var(--font-mono)" font-size="11" fill="var(--color-ink-secondary)" text-anchor="middle" transform="rotate(-90 18 ${padding.top + plotH / 2})">
          Drug-Likeness (QED) &rarr;
        </text>
      </g>
    `;

    // Pareto Curve
    if (curvePath) {
      svgHtml += `<path d="${curvePath}" class="pareto-curve" />`;
    }

    // Points with collision-free label placement (unified mineral circles: filled forest Pareto vs hollow ink dominated)
    svgHtml += `<g class="points-group">`;
    const placedBoxes = [];
    const candidateOffsets = [
      { dx: 10, dy: -8, anchor: 'start' },
      { dx: 10, dy: 14, anchor: 'start' },
      { dx: -10, dy: -8, anchor: 'end' },
      { dx: -10, dy: 14, anchor: 'end' },
      { dx: 12, dy: -22, anchor: 'start' },
      { dx: 12, dy: 28, anchor: 'start' },
      { dx: -12, dy: -22, anchor: 'end' },
      { dx: -12, dy: 28, anchor: 'end' },
      { dx: 0, dy: -20, anchor: 'middle' },
      { dx: 0, dy: 26, anchor: 'middle' }
    ];

    const maxLabels = 40;
    let labelCount = 0;

    validCandidates.forEach(c => {
      const cx = scaleX(c.affinity);
      const cy = scaleY(c.qed);
      const sa = Number.isFinite(c.sascore) ? c.sascore : 7.5;
      const r = Math.max(5.5, Math.min(8.5, 13.5 - sa));
      const isHovered = hoveredCandidateId === c.id;
      const textColor = c.isPareto ? 'var(--color-signal-green)' : 'var(--color-ink-secondary)';

      const safeId = escapeHtml(c.id);
      const safeLabel = escapeHtml(`${c.id}: ${c.affinity} kcal/mol, QED ${c.qed}`);
      const shortText = String(c.id || '').replace('NIM-LEAD-', '');
      const cleanShortId = escapeHtml(shortText);

      let labelHtml = '';
      if (c.isPareto || isHovered || labelCount < maxLabels) {
        labelCount += 1;
        const estW = Math.max(36, shortText.length * 6.2 + 4);
        const estH = 13;
        let chosen = candidateOffsets[0];
        for (const off of candidateOffsets) {
          const tx = cx + off.dx;
          const ty = cy + off.dy;
          const left = off.anchor === 'end' ? tx - estW : (off.anchor === 'middle' ? tx - estW / 2 : tx);
          const right = left + estW;
          const top = ty - estH + 2;
          const bottom = ty + 2;
          const outOfBounds = left < padding.left + 2 || right > width - padding.right - 2 || top < padding.top + 2 || bottom > height - padding.bottom - 2;
          const collides = placedBoxes.some(b => !(right + 3 < b.left || left - 3 > b.right || bottom + 2 < b.top || top - 2 > b.bottom));
          if (!outOfBounds && !collides) {
            chosen = off;
            break;
          }
        }
        const rawLx = cx + chosen.dx;
        const rawLy = cy + chosen.dy;
        const lx = Math.max(padding.left + 6, Math.min(width - padding.right - 6, rawLx));
        const ly = Math.max(padding.top + 12, Math.min(height - padding.bottom - 6, rawLy));
        const bLeft = chosen.anchor === 'end' ? lx - estW : (chosen.anchor === 'middle' ? lx - estW / 2 : lx);
        placedBoxes.push({ left: bLeft, right: bLeft + estW, top: ly - estH + 2, bottom: ly + 2 });

        const dist = Math.hypot(lx - cx, ly - cy);
        const targetLy = chosen.anchor === 'middle' && ly < cy ? ly + 3 : ly - 4;
        const leaderHtml = dist > 18
          ? `<line x1="${cx.toFixed(1)}" y1="${cy.toFixed(1)}" x2="${lx.toFixed(1)}" y2="${targetLy.toFixed(1)}" stroke="var(--border-hairline-bright)" stroke-width="1" stroke-dasharray="2 2" />`
          : '';

        labelHtml = `${leaderHtml}<text x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" font-family="var(--font-mono)" font-size="9.5" text-anchor="${chosen.anchor}" fill="${textColor}" font-weight="${c.isPareto ? '600' : '400'}">${cleanShortId}</text>`;
      }

      svgHtml += `
        <circle
          cx="${cx.toFixed(1)}"
          cy="${cy.toFixed(1)}"
          r="${isHovered ? 9 : r}"
          class="pareto-point ${c.isPareto ? 'pareto-optimal' : 'pareto-dominated'} ${isHovered ? 'highlighted' : ''}"
          data-id="${safeId}"
          tabindex="0"
          role="button"
          aria-label="${safeLabel}"
        />
        ${labelHtml}
      `;
    });
    svgHtml += `</g></svg>`;

    container.innerHTML = svgHtml;

    // Attach Point Listeners
    const points = container.querySelectorAll('.pareto-point');
    points.forEach(pt => {
      const id = pt.getAttribute('data-id');
      pt.addEventListener('mouseenter', () => setHoveredCandidate(id));
      pt.addEventListener('mouseleave', () => setHoveredCandidate(null));
      pt.addEventListener('focus', () => setHoveredCandidate(id));
      pt.addEventListener('blur', () => setHoveredCandidate(null));
      pt.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          setHoveredCandidate(hoveredCandidateId === id ? null : id);
        }
      });
    });
  }

  /**
   * Render Lead Candidates Table (Zero-Clipping, Strict Monospace IDs)
   */
  function renderLeadTable(tbody, candidates) {
    if (!tbody || !candidates) return;

    let html = '';
    candidates.forEach(c => {
      const isHovered = hoveredCandidateId === c.id;
      const paretoBadge = c.isPareto
        ? `<span class="badge-measured" style="font-weight:600;">Pareto</span>`
        : `<span style="font-family:var(--font-mono);font-size:0.75rem;color:var(--color-ink-muted);">Standard</span>`;

      const ro5Badge = c.ro5Violations === 0
        ? `<span style="color:var(--color-signal-green);font-weight:600;">Pass (0)</span>`
        : `<span style="color:var(--color-amber-warn);font-weight:600;">${c.ro5Violations} Alerts</span>`;

      const safeId = escapeHtml(c.id);
      const safeSmiles = escapeHtml(c.smiles);

      html += `
        <tr class="${isHovered ? 'highlighted' : ''}" data-id="${safeId}">
          <td class="lead-id-cell">
            ${safeId}
          </td>
          <td style="max-width:180px;">
            <div style="font-family:var(--font-mono);font-size:0.72rem;color:var(--color-ink-secondary);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${safeSmiles}">
              ${safeSmiles}
            </div>
          </td>
          <td class="lead-score-cell" style="color:var(--color-signal-green);">
            ${c.affinity.toFixed(2)}
          </td>
          <td class="lead-score-cell" style="color:var(--color-cold-cyan);">
            ${Number.isFinite(c.mmgbsa) ? c.mmgbsa.toFixed(2) : '-'}
          </td>
          <td class="lead-score-cell">
            ${c.qed.toFixed(3)}
          </td>
          <td class="lead-score-cell">
            ${c.sascore.toFixed(2)}
          </td>
          <td style="font-family:var(--font-mono);font-size:0.75rem;white-space:nowrap;">
            ${c.mw.toFixed(1)} / ${c.logp.toFixed(2)}
          </td>
          <td>${ro5Badge}</td>
          <td>${paretoBadge}</td>
        </tr>
      `;
    });

    tbody.innerHTML = html;

    // Attach Row Listeners
    const rows = tbody.querySelectorAll('tr');
    rows.forEach(r => {
      const id = r.getAttribute('data-id');
      r.addEventListener('mouseenter', () => {
        setHoveredCandidate(id);
      });
      r.addEventListener('mouseleave', () => {
        setHoveredCandidate(null);
      });
    });
  }

  function setHoveredCandidate(id) {
    hoveredCandidateId = id;
    if (tableBodyEl) {
      const rows = tableBodyEl.querySelectorAll('tr');
      rows.forEach(r => {
        r.classList.toggle('highlighted', r.getAttribute('data-id') === id);
      });
    }
    if (paretoContainerEl) {
      const points = paretoContainerEl.querySelectorAll('.pareto-point');
      points.forEach(p => {
        p.classList.toggle('highlighted', p.getAttribute('data-id') === id);
      });
    }
  }

  function showUploadNotice(message, level = 'info') {
    const statusEl = document.getElementById('lead-dropzone-status');
    if (!statusEl) return;
    statusEl.classList.remove('hidden');
    statusEl.style.color =
      level === 'error' ? 'var(--color-crimson-fail)' : level === 'warn' ? 'var(--color-amber-warn)' : 'var(--color-signal-green)';
    statusEl.textContent = message;
  }

  /**
   * RFC-4180 CSV parser supporting quoted fields containing commas and escaped quotes.
   */
  export function parseCsvRows(text) {
    const rows = [];
    let row = [];
    let field = '';
    let inQuotes = false;

    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (inQuotes) {
        if (ch === '"' && text[i + 1] === '"') {
          field += '"';
          i += 1;
        } else if (ch === '"') {
          inQuotes = false;
        } else {
          field += ch;
        }
      } else if (ch === '"') {
        inQuotes = true;
      } else if (ch === ',') {
        row.push(field.trim());
        field = '';
      } else if (ch === '\r' || ch === '\n') {
        if (ch === '\r' && text[i + 1] === '\n') i += 1;
        row.push(field.trim());
        if (row.some(cell => cell.length > 0)) rows.push(row);
        row = [];
        field = '';
      } else {
        field += ch;
      }
    }
    row.push(field.trim());
    if (row.some(cell => cell.length > 0)) rows.push(row);
    return rows;
  }

  function toFiniteNumber(val, fallback) {
    if (val === '' || val == null) return fallback;
    const n = Number(val);
    return Number.isFinite(n) ? n : fallback;
  }

  export function mapCsvRowByHeaders(headers, cols, rowIdx) {
    const indexOf = (...patterns) =>
      headers.findIndex(h => patterns.some(p => h.includes(p)));

    const iId = indexOf('candidate', 'id', 'name');
    const iSmiles = indexOf('smiles');
    const iAff = indexOf('binding_affinity', 'affinity', 'deltag');
    const iMm = indexOf('mmgbsa', 'rescore');
    const iQed = indexOf('qed');
    const iMw = indexOf('mw', 'molwt');
    const iLogp = indexOf('logp', 'clogp');
    const iHbd = indexOf('hbd', 'h_donors', 'donors');
    const iHba = indexOf('hba', 'h_acceptors', 'acceptors');
    const iSa = indexOf('sascore', 'sa_score', 'sa');
    const iPains = indexOf('pains');

    const pick = (mappedIdx, fallbackPos) => {
      const idx = mappedIdx >= 0 ? mappedIdx : fallbackPos;
      return idx >= 0 && idx < cols.length ? cols[idx] : '';
    };

    const mw = toFiniteNumber(pick(iMw, 5), 500);
    const logp = toFiniteNumber(pick(iLogp, 6), 5.0);
    const hbd = iHbd >= 0 ? toFiniteNumber(cols[iHbd], null) : null;
    const hba = iHba >= 0 ? toFiniteNumber(cols[iHba], null) : null;
    const computedRo5 = computeRo5Violations({ mw, logp, hbd, hba });

    return {
      id: pick(iId, 0) || `LEAD-${rowIdx}`,
      smiles: pick(iSmiles, 1) || 'C',
      affinity: toFiniteNumber(pick(iAff, 2), -4.5),
      mmgbsa: toFiniteNumber(pick(iMm, 3), -10.0),
      qed: toFiniteNumber(pick(iQed, 4), 0.35),
      mw,
      logp,
      hbd,
      hba,
      sascore: toFiniteNumber(pick(iSa, 7), 6.0),
      pains: iPains >= 0 ? (Number.isFinite(Number(cols[iPains])) ? parseInt(cols[iPains], 10) : 0) : 0,
      ro5Violations: computedRo5,
      verdict: 'CUSTOM UPLOAD'
    };
  }

  /**
   * Parse Client-Side CSV / JSON Upload
   */
  function handleFile(file) {
    if (!file) return;

    const lowerName = String(file.name || '').toLowerCase();
    if (!lowerName.endsWith('.csv') && !lowerName.endsWith('.json')) {
      showUploadNotice('Unsupported file format. Please upload a .csv or .json file.', 'error');
      if (fileInputEl) fileInputEl.value = '';
      return;
    }

    if (file.size > MAX_FILE_BYTES) {
      showUploadNotice(`File size (${(file.size / (1024 * 1024)).toFixed(2)} MB) exceeds the 5 MB limit.`, 'error');
      if (fileInputEl) fileInputEl.value = '';
      return;
    }

    const reader = new FileReader();

    reader.onerror = () => {
      showUploadNotice(
        `Failed to read "${file.name}": ${reader.error?.message || 'File read error'}`,
        'error'
      );
      if (fileInputEl) fileInputEl.value = '';
    };

    reader.onload = (e) => {
      try {
        const text = String(e.target.result || '');
        let parsed = [];
        let truncated = false;

        if (lowerName.endsWith('.json')) {
          const raw = JSON.parse(text);
          let items = Array.isArray(raw) ? raw : (raw.candidates || raw.leads || []);
          if (items.length > MAX_ROWS) {
            truncated = true;
            items = items.slice(0, MAX_ROWS);
          }
          parsed = items.map((c, i) => {
            const mw = toFiniteNumber(c.mw, 500);
            const logp = toFiniteNumber(c.logp, 5.0);
            const hbd = toFiniteNumber(c.hbd ?? c.HBD, null);
            const hba = toFiniteNumber(c.hba ?? c.HBA, null);
            const hasExplicitRo5 =
              c.ro5Violations !== null &&
              c.ro5Violations !== undefined &&
              c.ro5Violations !== '' &&
              Number.isFinite(Number(c.ro5Violations));
            return {
              id: String(c.id || `LEAD-${i + 1}`).trim(),
              smiles: String(c.smiles || 'C').trim(),
              affinity: toFiniteNumber(c.affinity, -4.5),
              mmgbsa: toFiniteNumber(c.mmgbsa, -10.0),
              qed: toFiniteNumber(c.qed, 0.35),
              mw,
              logp,
              hbd,
              hba,
              sascore: toFiniteNumber(c.sascore, 6.0),
              pains: Number.isFinite(Number(c.pains)) ? parseInt(c.pains, 10) : 0,
              ro5Violations: hasExplicitRo5
                ? parseInt(c.ro5Violations, 10)
                : computeRo5Violations({ mw, logp, hbd, hba }),
              verdict: String(c.verdict || 'CUSTOM UPLOAD').trim()
            };
          });
        } else {
          const rows = parseCsvRows(text);
          if (rows.length < 2) throw new Error('CSV must contain a header row and at least one candidate row.');
          const headers = rows[0].map(h => h.toLowerCase().replace(/\s+/g, '_'));
          const dataRows = rows.slice(1);
          const cappedRows = dataRows.length > MAX_ROWS ? (truncated = true, dataRows.slice(0, MAX_ROWS)) : dataRows;

          for (let i = 0; i < cappedRows.length; i++) {
            const cols = cappedRows[i];
            if (cols.length >= 3) {
              parsed.push(mapCsvRowByHeaders(headers, cols, i + 1));
            }
          }
        }

        if (parsed.length > 0) {
          computeParetoFrontier(parsed);
          currentCandidates = parsed;
          renderLeadTable(tableBodyEl, currentCandidates);
          renderParetoScatter(paretoContainerEl, currentCandidates);
          showUploadNotice(
            truncated
              ? `Loaded first ${MAX_ROWS} candidates from ${file.name} (row cap enforced).`
              : `Loaded ${parsed.length} candidates from ${file.name}.`,
            truncated ? 'warn' : 'info'
          );
        } else {
          showUploadNotice('No valid candidate rows detected in uploaded file.', 'error');
        }
      } catch (err) {
        showUploadNotice(`Failed to parse file: ${err.message}`, 'error');
      } finally {
        if (fileInputEl) fileInputEl.value = '';
      }
    };

    reader.readAsText(file);
  }

  function init() {
    tableBodyEl = document.getElementById('lead-matrix-body');
    paretoContainerEl = document.getElementById('pareto-scatter-container');
    dropzoneEl = document.getElementById('lead-dropzone');
    fileInputEl = document.getElementById('lead-file-input');
    btnSampleBatch = document.getElementById('btn-load-sample-batch');

    // Compute initial Pareto Frontier
    computeParetoFrontier(currentCandidates);

    // Initial renders
    if (tableBodyEl) renderLeadTable(tableBodyEl, currentCandidates);
    if (paretoContainerEl) renderParetoScatter(paretoContainerEl, currentCandidates);

    // Dropzone Listeners
    if (dropzoneEl) {
      dropzoneEl.addEventListener('dragover', (e) => {
        e.preventDefault();
        dropzoneEl.classList.add('drag-active');
      });
      dropzoneEl.addEventListener('dragleave', () => {
        dropzoneEl.classList.remove('drag-active');
      });
      dropzoneEl.addEventListener('drop', (e) => {
        e.preventDefault();
        dropzoneEl.classList.remove('drag-active');
        if (e.dataTransfer.files && e.dataTransfer.files[0]) {
          handleFile(e.dataTransfer.files[0]);
        }
      });
    }

    if (fileInputEl) {
      fileInputEl.addEventListener('change', (e) => {
        if (e.target.files && e.target.files[0]) {
          handleFile(e.target.files[0]);
        }
        e.target.value = '';
      });
    }

    if (btnSampleBatch) {
      btnSampleBatch.addEventListener('click', (e) => {
        e.preventDefault();
        currentCandidates = DEFAULT_CANDIDATES.map(c => ({ ...c }));
        computeParetoFrontier(currentCandidates);
        renderLeadTable(tableBodyEl, currentCandidates);
        renderParetoScatter(paretoContainerEl, currentCandidates);
        if (fileInputEl) fileInputEl.value = '';
        showUploadNotice('Restored default 4-lead reference batch.', 'info');
      });
    }
  }

  // Bind to DOM ready
  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', init);
    } else {
      init();
    }
  }

  // Global namespace
  if (typeof window !== 'undefined') {
    window.BioNeMoEvaluator = {
      getCandidates: () => currentCandidates,
      loadCandidates: (list) => {
        currentCandidates = list;
        computeParetoFrontier(currentCandidates);
        renderLeadTable(tableBodyEl, currentCandidates);
        renderParetoScatter(paretoContainerEl, currentCandidates);
      }
    };
  }
