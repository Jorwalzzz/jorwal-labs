/**
 * Interactive Zero-WebGL Crystallographic Specimen Plate (PDB 2HYY:A)
 * Drives Ribbon Fold <-> Pocket Cutaway circular iris wipe centered on Imatinib (STI),
 * exact camera-projected H-bond callout pins hydrated from ./assets/img/hero_2hyy_meta.json,
 * calibrated 10 A scale bar, and gentle pointer-reactive depth tilt.
 */

const META_URL = './assets/img/hero_2hyy_meta.json';
const SVG_NS = 'http://www.w3.org/2000/svg';

// Margin label slots positioned cleanly inside the empty left/right archival margins
const LABEL_SLOTS = {
  thr315: { side: 'left', x: 2.5, y: 24.5, elbowX: 25.5 },
  met318: { side: 'left', x: 2.5, y: 44.0, elbowX: 25.5 },
  asp381: { side: 'left', x: 2.5, y: 63.5, elbowX: 25.5 },
  glu286: { side: 'right', x: 97.5, y: 28.5, elbowX: 74.5 },
  ile360: { side: 'right', x: 97.5, y: 53.5, elbowX: 74.5 }
};

/**
 * Create an SVG element with attributes.
 * @param {string} tag
 * @param {Record<string, string | number>} attrs
 */
function svgEl(tag, attrs) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    el.setAttribute(k, String(v));
  }
  return el;
}

/**
 * Render exact leader lines and accessible callout buttons from hero_2hyy_meta.json.
 * @param {any} meta
 * @param {SVGSVGElement} svg
 * @param {HTMLElement} pinsLayer
 * @param {HTMLElement | null} readoutEl
 */
function buildCallouts(meta, svg, pinsLayer, readoutEl) {
  svg.replaceChildren();
  pinsLayer.replaceChildren();

  const anchors = Array.isArray(meta?.anchors) ? meta.anchors : [];
  if (anchors.length === 0) return;

  // Set exact calibrated 10 A scale bar width
  const scaleWrap = document.getElementById('heroScaleBar');
  const scalePct = Number(meta?.scale_bar_10a_pct);
  if (scaleWrap && Number.isFinite(scalePct) && scalePct > 0) {
    scaleWrap.style.width = `${scalePct.toFixed(2)}%`;
  }

  // Update iris wipe origin to real projected Imatinib centroid
  const mediaEl = document.getElementById('heroSpecimenMedia');
  const lx = Number(meta?.ligand_center?.x_pct);
  const ly = Number(meta?.ligand_center?.y_pct);
  if (mediaEl && Number.isFinite(lx) && Number.isFinite(ly)) {
    mediaEl.style.setProperty('--iris-x', `${lx.toFixed(2)}%`);
    mediaEl.style.setProperty('--iris-y', `${ly.toFixed(2)}%`);
  }

  const linesById = new Map();
  const btnsById = new Map();

  const setActive = (activeId) => {
    for (const [id, line] of linesById.entries()) {
      line.classList.toggle('is-active', id === activeId);
    }
    for (const [id, btn] of btnsById.entries()) {
      const isAct = id === activeId;
      btn.classList.toggle('is-active', isAct);
      btn.setAttribute('aria-pressed', isAct ? 'true' : 'false');
    }
    if (readoutEl) {
      const hit = anchors.find((a) => a.id === activeId);
      if (hit) {
        readoutEl.textContent = `${hit.label} · ${hit.prot_atom}–${hit.lig_atom} · ${Number(hit.distance_a).toFixed(2)} Å`;
        readoutEl.classList.add('is-visible');
      } else {
        readoutEl.textContent = `${meta.pdb_id}:${meta.chain} · ${meta.ligand_heavy_atoms} heavy atoms`;
        readoutEl.classList.remove('is-visible');
      }
    }
  };

  for (const anc of anchors) {
    const slot = LABEL_SLOTS[anc.id];
    const ax = Number(anc.x_pct);
    const ay = Number(anc.y_pct);
    if (!slot || !Number.isFinite(ax) || !Number.isFinite(ay)) continue;

    // Leader line from exact projected atom (viewBox 0..100 x 0..75 matches 4:3)
    const ayV = ay * 0.75;
    const lyV = slot.y * 0.75;
    const pathD = `M ${ax.toFixed(2)} ${ayV.toFixed(2)} L ${slot.elbowX.toFixed(2)} ${lyV.toFixed(2)} L ${(slot.side === 'left' ? 14.5 : 85.5).toFixed(2)} ${lyV.toFixed(2)}`;

    const group = svgEl('g', { class: 'plate-callout-group', 'data-anchor': anc.id });
    group.appendChild(
      svgEl('path', {
        d: pathD,
        class: 'plate-leader-line',
        fill: 'none'
      })
    );
    group.appendChild(
      svgEl('circle', {
        cx: ax.toFixed(2),
        cy: ayV.toFixed(2),
        r: '0.85',
        class: 'plate-anchor-dot'
      })
    );
    group.appendChild(
      svgEl('circle', {
        cx: ax.toFixed(2),
        cy: ayV.toFixed(2),
        r: '1.95',
        class: 'plate-anchor-ring',
        fill: 'none'
      })
    );
    svg.appendChild(group);
    linesById.set(anc.id, group);

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `plate-pin-label plate-pin-label--${slot.side}`;
    btn.dataset.anchor = anc.id;
    btn.setAttribute('aria-pressed', 'false');
    btn.style.top = `${slot.y.toFixed(2)}%`;
    if (slot.side === 'left') {
      btn.style.left = `${slot.x.toFixed(2)}%`;
    } else {
      btn.style.right = `${(100 - slot.x).toFixed(2)}%`;
    }

    const title = document.createElement('span');
    title.className = 'plate-pin-res';
    title.textContent = anc.label;

    const dist = document.createElement('span');
    dist.className = 'plate-pin-dist tabular-nums';
    dist.textContent = `${Number(anc.distance_a).toFixed(2)} Å`;

    const role = document.createElement('span');
    role.className = 'plate-pin-role';
    role.textContent = anc.role;

    const topRow = document.createElement('span');
    topRow.className = 'plate-pin-top';
    topRow.append(title, dist);
    btn.append(topRow, role);

    btn.addEventListener('pointerenter', () => setActive(anc.id));
    btn.addEventListener('focus', () => setActive(anc.id));
    btn.addEventListener('click', () => {
      const next = btn.classList.contains('is-active') ? null : anc.id;
      setActive(next);
    });
    btn.addEventListener('pointerleave', () => setActive(null));
    btn.addEventListener('blur', () => setActive(null));

    pinsLayer.appendChild(btn);
    btnsById.set(anc.id, btn);
  }
}

/**
 * Bind subtle pointer-reactive perspective tilt (hover/fine pointer only, reduced-motion safe).
 * @param {HTMLElement} mediaEl
 */
function bindDepthTilt(mediaEl) {
  const canHover = window.matchMedia?.('(hover: hover) and (pointer: fine)').matches;
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  if (!canHover || reduced) return;

  let rafId = 0;
  let tx = 0;
  let ty = 0;

  const flush = () => {
    rafId = 0;
    mediaEl.style.setProperty('--tilt-x', `${tx.toFixed(2)}deg`);
    mediaEl.style.setProperty('--tilt-y', `${ty.toFixed(2)}deg`);
  };

  mediaEl.addEventListener('pointermove', (ev) => {
    const r = mediaEl.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return;
    const nx = (ev.clientX - r.left) / r.width - 0.5;
    const ny = (ev.clientY - r.top) / r.height - 0.5;
    ty = nx * 4.2;
    tx = -ny * 3.6;
    if (!rafId) rafId = window.requestAnimationFrame(flush);
  });

  mediaEl.addEventListener('pointerleave', () => {
    tx = 0;
    ty = 0;
    if (!rafId) rafId = window.requestAnimationFrame(flush);
  });
}

function initHeroPlate() {
  const figure = document.getElementById('heroSpecimenFigure');
  const mediaEl = document.getElementById('heroSpecimenMedia');
  const svg = document.getElementById('heroPlateSvg');
  const pinsLayer = document.getElementById('heroPlatePins');
  const pinsToggle = document.getElementById('heroPinsToggle');
  const readoutEl = document.getElementById('heroPlateReadout');
  const modeButtons = Array.from(document.querySelectorAll('.plate-mode-btn'));

  if (!figure || !mediaEl) return;

  const setMode = (mode) => {
    const next = mode === 'surface' ? 'surface' : 'ribbon';
    mediaEl.setAttribute('data-plate-mode', next);
    modeButtons.forEach((btn) => {
      const active = btn.getAttribute('data-mode') === next;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
  };

  modeButtons.forEach((btn) => {
    btn.addEventListener('click', () => setMode(btn.getAttribute('data-mode') || 'ribbon'));
  });

  if (pinsToggle) {
    pinsToggle.addEventListener('click', () => {
      const show = mediaEl.getAttribute('data-show-pins') !== 'true';
      mediaEl.setAttribute('data-show-pins', show ? 'true' : 'false');
      pinsToggle.setAttribute('aria-pressed', show ? 'true' : 'false');
      pinsToggle.classList.toggle('is-active', show);
    });
  }

  bindDepthTilt(mediaEl);

  if (svg instanceof SVGSVGElement && pinsLayer) {
    fetch(META_URL)
      .then((res) => (res.ok ? res.json() : null))
      .then((meta) => {
        if (meta) buildCallouts(meta, svg, pinsLayer, readoutEl);
      })
      .catch(() => {
        // Silently degrade to clean unannotated crystallographic plate if metadata fetch fails
      });
  }
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initHeroPlate, { once: true });
} else {
  initHeroPlate();
}
