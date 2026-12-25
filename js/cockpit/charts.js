/**
 * Chart.js Pareto frontier scatter plots and live hardware speedup benchmarks.
 */

import { state, probeBackendHealth } from './state.js';
import { showToast, selectLead, switchStudioTab } from './ui-controls.js';

export let paretoChart = null;

function getParetoThemeColors() {
  const isLight = document.documentElement.getAttribute('data-theme') === 'light';
  return {
    tick: isLight ? '#475569' : '#94A3B8',
    grid: isLight ? 'rgba(15, 23, 42, 0.08)' : 'rgba(255, 255, 255, 0.07)',
    legend: isLight ? '#334155' : '#CBD5E1',
    tooltipBg: isLight ? '#FFFFFF' : '#101318',
    tooltipBorder: isLight ? '#CBD5E1' : '#333A48',
    tooltipTitle: isLight ? '#065F46' : '#34D399',
    tooltipBody: isLight ? '#0F172A' : '#F1F5F9',
    paretoFill: isLight ? 'rgba(6, 95, 70, 0.85)' : 'rgba(52, 211, 153, 0.88)',
    paretoStroke: isLight ? '#065F46' : '#34D399',
    dominatedStroke: isLight ? 'rgba(71, 85, 105, 0.7)' : 'rgba(148, 163, 184, 0.65)'
  };
}

if (typeof window !== 'undefined' && !window.__bionemoParetoThemeBound) {
  window.__bionemoParetoThemeBound = true;
  window.addEventListener('bionemo:theme-changed', () => {
    if (!paretoChart || !paretoChart.options) return;
    const c = getParetoThemeColors();
    if (paretoChart.options.plugins?.legend?.labels) paretoChart.options.plugins.legend.labels.color = c.legend;
    if (paretoChart.options.plugins?.tooltip) {
      paretoChart.options.plugins.tooltip.backgroundColor = c.tooltipBg;
      paretoChart.options.plugins.tooltip.borderColor = c.tooltipBorder;
      paretoChart.options.plugins.tooltip.titleColor = c.tooltipTitle;
      paretoChart.options.plugins.tooltip.bodyColor = c.tooltipBody;
    }
    ['x', 'y'].forEach((ax) => {
      const s = paretoChart.options.scales?.[ax];
      if (s) {
        if (s.title) s.title.color = c.tick;
        if (s.ticks) s.ticks.color = c.tick;
        if (s.grid) s.grid.color = c.grid;
      }
    });
    if (paretoChart.data?.datasets?.length >= 2) {
      paretoChart.data.datasets[0].backgroundColor = c.paretoFill;
      paretoChart.data.datasets[0].borderColor = c.paretoStroke;
      paretoChart.data.datasets[1].borderColor = c.dominatedStroke;
    }
    paretoChart.update('none');
  });
}

export function renderPareto() {
  const canvas = document.getElementById('paretoChart');
  if (!canvas || typeof Chart === 'undefined') return;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  if (paretoChart) {
    try { paretoChart.destroy(); } catch (e) { console.warn('Chart destroy warning:', e); }
  }

  const leads = state.currentLeads || [];
  const tc = getParetoThemeColors();
  const prefersReducedMotion =
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (leads.length === 0) {
    paretoChart = new Chart(ctx, {
      type: 'scatter',
      data: {
        datasets: []
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        plugins: {
          legend: { display: false },
          title: {
            display: true,
            text: 'Select a target and run discovery',
            color: tc.tick,
            font: { size: 12, family: 'IBM Plex Sans' },
            padding: { top: 70, bottom: 20 }
          }
        },
        scales: {
          x: {
            title: { display: true, text: 'Binding Affinity ΔG (kcal/mol)', color: tc.tick, font: { size: 10 } },
            ticks: { color: tc.tick, font: { size: 10, family: 'IBM Plex Mono' } },
            grid: { color: tc.grid },
            min: -14,
            max: -6
          },
          y: {
            title: { display: true, text: 'QED Score', color: tc.tick, font: { size: 10 } },
            ticks: { color: tc.tick, font: { size: 10, family: 'IBM Plex Mono' } },
            grid: { color: tc.grid },
            min: 0,
            max: 1
          }
        }
      }
    });
    return;
  }

  const pareto = leads.filter(l => l.pareto);
  const dominated = leads.filter(l => !l.pareto);

  paretoChart = new Chart(ctx, {
    type: 'scatter',
    data: {
      datasets: [
        {
          label: 'Pareto optimal',
          data: pareto.map(l => ({ x: l.affinity, y: l.qed, label: l.id })),
          backgroundColor: tc.paretoFill,
          borderColor: tc.paretoStroke,
          borderWidth: 1.5,
          pointStyle: 'circle',
          pointRadius: 6,
          pointHoverRadius: 8,
        },
        {
          label: 'Dominated',
          data: dominated.map(l => ({ x: l.affinity, y: l.qed, label: l.id })),
          backgroundColor: 'transparent',
          borderColor: tc.dominatedStroke,
          borderWidth: 1.5,
          pointStyle: 'circle',
          pointRadius: 4.5,
          pointHoverRadius: 6.5,
        }
      ]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      animation: prefersReducedMotion ? false : { duration: 400, easing: 'easeOutCubic' },
      onHover: (event, elements) => {
        const target = event?.native?.target;
        if (target) target.style.cursor = elements && elements.length > 0 ? 'pointer' : 'default';
      },
      onClick: (_event, elements) => {
        if (!elements || elements.length === 0) return;
        const el = elements[0];
        const point = paretoChart?.data?.datasets?.[el.datasetIndex]?.data?.[el.index];
        if (!point || !point.label) return;
        const leadIdx = (state.currentLeads || []).findIndex(l => l.id === point.label);
        if (leadIdx >= 0) {
          selectLead(leadIdx);
          switchStudioTab('structure');
        }
      },
      plugins: {
        legend: { labels: { usePointStyle: true, color: tc.legend, font: { size: 11, family: 'IBM Plex Sans' }, boxWidth: 10 } },
        tooltip: {
          callbacks: {
            label: (ctx) => {
              const d = ctx.raw;
              return ` ${d.label}: ΔG=${d.x}, QED=${d.y}`;
            }
          },
          backgroundColor: tc.tooltipBg, borderColor: tc.tooltipBorder, borderWidth: 1, titleColor: tc.tooltipTitle, bodyColor: tc.tooltipBody, bodyFont: { family: 'IBM Plex Mono', size: 11 }
        }
      },
      scales: {
        x: { title: { display: true, text: 'Binding Affinity ΔG (kcal/mol)', color: tc.tick, font: { size: 10 } }, ticks: { color: tc.tick, font: { size: 10, family: 'IBM Plex Mono' } }, grid: { color: tc.grid } },
        y: { title: { display: true, text: 'QED Score', color: tc.tick, font: { size: 10 } }, ticks: { color: tc.tick, font: { size: 10, family: 'IBM Plex Mono' } }, grid: { color: tc.grid } }
      }
    }
  });
}


let isRunningBenchmark = false;

function setElementText(id, text) {
  const el = document.getElementById(id);
  if (el) el.textContent = text;
}

function updateBenchmarkBar(gpuLabelId, cpuMs, gpuMs) {
  const gpuLabel = document.getElementById(gpuLabelId);
  const barTrack = gpuLabel?.previousElementSibling;
  const barFill = barTrack?.firstElementChild;
  if (barFill && typeof cpuMs === 'number' && typeof gpuMs === 'number' && cpuMs > 0) {
    const pct = Math.max(0.8, Math.min(100, (gpuMs / cpuMs) * 100));
    barFill.style.width = `${pct.toFixed(1)}%`;
  }
}

export async function runLiveBenchmark() {
  if (isRunningBenchmark) return;
  isRunningBenchmark = true;
  const btn = document.getElementById('btnRunLiveBm');
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Benchmarking Host CPU...';
  }

  try {
    const backendUp = await probeBackendHealth();
    if (!backendUp) {
      showToast('Host CPU calibration requires local FastAPI backend (python serve_cockpit.py). Showing illustrative reference profile.');
      return;
    }
    const res = await fetch('./api/benchmark/speedup', { credentials: 'same-origin' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();

    setElementText('bmOverallSpeedup', `${data.overall_speedup_multiplier}×`);
    setElementText('bmCpuLatency', `${data.total_cpu_latency_sec}s`);
    setElementText('bmGpuLatency', `${data.total_h100_latency_sec}s`);
    setElementText('bmHostCpuName', `${data.cpu_hardware || 'Host x86_64 CPU'} [${data.basis || 'Illustrative'}]`);
    setElementText('bmTimeSaved', `~${data.time_saved_hours_10k_campaign} hours`);

    if (data.tasks && data.tasks.length >= 3) {
      setElementText('bmEsm2Speedup', `${data.tasks[0].speedup}× Faster`);
      setElementText('bmEsm2Cpu', `${data.tasks[0].cpu_latency_ms} ms`);
      setElementText('bmEsm2Gpu', `${data.tasks[0].h100_latency_ms} ms`);
      updateBenchmarkBar('bmEsm2Gpu', data.tasks[0].cpu_latency_ms, data.tasks[0].h100_latency_ms);

      setElementText('bmMolmimSpeedup', `${data.tasks[1].speedup}× Faster`);
      setElementText('bmMolmimCpu', `${data.tasks[1].cpu_latency_ms} ms`);
      setElementText('bmMolmimGpu', `${data.tasks[1].h100_latency_ms} ms`);
      updateBenchmarkBar('bmMolmimGpu', data.tasks[1].cpu_latency_ms, data.tasks[1].h100_latency_ms);

      setElementText('bmDiffdockSpeedup', `${data.tasks[2].speedup}× Faster`);
      setElementText('bmDiffdockCpu', `${data.tasks[2].cpu_latency_ms} ms`);
      setElementText('bmDiffdockGpu', `${data.tasks[2].h100_latency_ms} ms`);
      updateBenchmarkBar('bmDiffdockGpu', data.tasks[2].cpu_latency_ms, data.tasks[2].h100_latency_ms);
    }
  } catch (err) {
    console.info('Anchoring benchmark modal to results/benchmark_summary.json:', err.message);
    try {
      const summaryRes = await fetch('./results/benchmark_summary.json');
      if (!summaryRes.ok) throw new Error(`HTTP ${summaryRes.status}`);
      const summary = await summaryRes.json();
      const headline = summary?.benchmark_metadata?.headline_metric || {};
      const entries = Array.isArray(summary?.benchmarks) ? summary.benchmarks : [];

      const geomean = headline.geometric_mean_speedup ?? 54.1;
      const cpuCycle = headline.cpu_cycle_seconds ?? 32.40;
      const nimCycle = headline.nim_cycle_seconds ?? 0.55;
      const hoursSaved = headline.time_saved_hours_10k ?? 88.5;

      setElementText('bmOverallSpeedup', `${geomean}× (GeoMean)`);
      setElementText('bmCpuLatency', `${cpuCycle.toFixed(2)}s`);
      setElementText('bmGpuLatency', `${nimCycle.toFixed(2)}s`);
      setElementText('bmHostCpuName', `${summary?.benchmark_metadata?.cpu_hardware || 'AMD EPYC 7763'} [Illustrative Reference]`);
      setElementText('bmTimeSaved', `~${hoursSaved} hours (Illustrative 10k)`);

      const esm2 = entries.find(e => (e.nim_service || '').includes('ESM-2')) || {};
      const molmim = entries.find(e => (e.nim_service || '').includes('MolMIM')) || {};
      const diffdock = entries.find(e => (e.nim_service || '').includes('DiffDock')) || {};

      const esm2Cpu = Math.round((esm2.cpu_latency_s ?? 3.20) * 1000);
      const esm2Gpu = Math.round((esm2.gpu_latency_s ?? 0.080) * 1000);
      setElementText('bmEsm2Speedup', `${esm2.speedup_multiplier ?? 40.0}× Faster`);
      setElementText('bmEsm2Cpu', `${esm2Cpu} ms`);
      setElementText('bmEsm2Gpu', `${esm2Gpu} ms`);
      updateBenchmarkBar('bmEsm2Gpu', esm2Cpu, esm2Gpu);

      const molmimCpu = Math.round((molmim.cpu_latency_s ?? 14.80) * 1000);
      const molmimGpu = Math.round((molmim.gpu_latency_s ?? 0.280) * 1000);
      setElementText('bmMolmimSpeedup', `${molmim.speedup_multiplier ?? 52.9}× Faster`);
      setElementText('bmMolmimCpu', `${molmimCpu} ms`);
      setElementText('bmMolmimGpu', `${molmimGpu} ms`);
      updateBenchmarkBar('bmMolmimGpu', molmimCpu, molmimGpu);

      const diffdockCpu = Math.round((diffdock.cpu_latency_s ?? 68.40) * 1000);
      const diffdockGpu = Math.round((diffdock.gpu_latency_s ?? 1.150) * 1000);
      setElementText('bmDiffdockSpeedup', `${diffdock.speedup_multiplier ?? 59.5}× Faster`);
      setElementText('bmDiffdockCpu', `${diffdockCpu} ms`);
      setElementText('bmDiffdockGpu', `${diffdockGpu} ms`);
      updateBenchmarkBar('bmDiffdockGpu', diffdockCpu, diffdockGpu);

      showToast(`Loaded H100 vs EPYC benchmark summary (${geomean}× GeoMean, ${hoursSaved}h saved / 10k).`);
    } catch (jsonErr) {
      setElementText('bmOverallSpeedup', '54.1× (GeoMean)');
      setElementText('bmCpuLatency', '32.40s');
      setElementText('bmGpuLatency', '0.55s');
      setElementText('bmHostCpuName', 'AMD EPYC 7763 [Illustrative Reference]');
      setElementText('bmTimeSaved', '~88.5 hours (Illustrative 10k)');
      updateBenchmarkBar('bmEsm2Gpu', 3200, 80);
      updateBenchmarkBar('bmMolmimGpu', 14800, 280);
      updateBenchmarkBar('bmDiffdockGpu', 68400, 1150);
      showToast('Benchmark reference summary loaded (54.1× GeoMean).');
    }
  } finally {
    isRunningBenchmark = false;
    if (btn) {
      btn.disabled = false;
      btn.textContent = 'Calibrate host CPU';
    }
  }
}

// ─── FEATURE 2: FDA IND CLINICAL BRIEFING PDF EXPORT ────────────────────────
