/**
 * Jorwal Labs — Signature Header Control Motion
 * - GitHub v2.3.0 button: magnetic pull + inner parallax + cipher scramble (v2.3.0 <-> REPO ↗)
 * - Cockpit launch CTAs: 3-layer organic cubic-Bezier SVG liquid wave cross-page hand-off
 * Zero external dependencies, strict CSP ('self'), zero idle loops, honors reduced motion.
 */
(() => {
  'use strict';

  const PORTAL_FLAG_KEY = 'bionemo_portal_enter';
  const SCRAMBLE_GLYPHS = '0123456789./-+#*';
  const reducedMotionQuery = window.matchMedia?.('(prefers-reduced-motion: reduce)');
  const finePointerQuery = window.matchMedia?.('(hover: hover) and (pointer: fine)');

  function isReducedMotion() {
    return Boolean(reducedMotionQuery && reducedMotionQuery.matches);
  }

  /* ---------------------------------------------------------------------------
     1. GITHUB v2.3.0 — MAGNETIC + PARALLAX + CIPHER SCRAMBLE
     --------------------------------------------------------------------------- */
  function bindGithubControl() {
    const btn = document.querySelector('.btn-nav-github');
    if (!btn || btn.dataset.motionBound) return;
    btn.dataset.motionBound = 'true';

    const inner = btn.querySelector('.gh-parallax');
    const labelEl = btn.querySelector('.gh-scramble-label');
    const defaultText = labelEl ? (labelEl.getAttribute('data-default') || 'v2.3.0') : '';
    const hoverText = labelEl ? (labelEl.getAttribute('data-hover') || 'REPO ↗') : '';

    let scrambleRaf = 0;

    function runScramble(targetText) {
      if (!labelEl) return;
      if (scrambleRaf) {
        cancelAnimationFrame(scrambleRaf);
        scrambleRaf = 0;
      }
      if (isReducedMotion()) {
        labelEl.textContent = targetText;
        return;
      }

      const startText = labelEl.textContent || defaultText;
      const len = Math.max(startText.length, targetText.length);
      const durationMs = 280;
      const startTs = performance.now();

      const step = (now) => {
        const progress = Math.min(1, (now - startTs) / durationMs);
        let out = '';
        for (let i = 0; i < len; i += 1) {
          const charThreshold = (i + 1) / (len + 0.5);
          if (progress >= charThreshold) {
            out += targetText[i] || '';
          } else {
            const seed = Math.floor((now * 0.045 + i * 7.3) % SCRAMBLE_GLYPHS.length);
            out += targetText[i] === ' ' ? ' ' : SCRAMBLE_GLYPHS[seed];
          }
        }
        labelEl.textContent = out;
        if (progress < 1) {
          scrambleRaf = requestAnimationFrame(step);
        } else {
          labelEl.textContent = targetText;
          scrambleRaf = 0;
        }
      };

      scrambleRaf = requestAnimationFrame(step);
    }

    btn.addEventListener('pointerenter', () => {
      runScramble(hoverText);
    });

    btn.addEventListener('pointermove', (e) => {
      if (isReducedMotion() || !finePointerQuery?.matches) return;
      const rect = btn.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      const relX = (e.clientX - (rect.left + rect.width / 2)) / (rect.width / 2);
      const relY = (e.clientY - (rect.top + rect.height / 2)) / (rect.height / 2);
      const clamp = (v) => Math.max(-1, Math.min(1, v));
      const nx = clamp(relX);
      const ny = clamp(relY);

      btn.classList.add('is-magnetic');
      btn.style.transform = `translate3d(${(nx * 4.5).toFixed(2)}px, ${(ny * 3.5).toFixed(2)}px, 0)`;
      if (inner) {
        inner.style.transform = `translate3d(${(nx * 3.2).toFixed(2)}px, ${(ny * 2.2).toFixed(2)}px, 0)`;
      }
    });

    btn.addEventListener('pointerleave', () => {
      btn.classList.remove('is-magnetic');
      btn.style.transform = '';
      if (inner) inner.style.transform = '';
      runScramble(defaultText);
    });

    btn.addEventListener('focus', () => {
      runScramble(hoverText);
    });

    btn.addEventListener('blur', () => {
      btn.classList.remove('is-magnetic');
      btn.style.transform = '';
      if (inner) inner.style.transform = '';
      runScramble(defaultText);
    });
  }

  /* ---------------------------------------------------------------------------
     2. COCKPIT LAUNCH — 3-LAYER ORGANIC CUBIC-BEZIER SVG LIQUID WAVE
     --------------------------------------------------------------------------- */
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const NUM_POINTS = 6;

  function easeInOutCubic(t) {
    return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  }

  function easeInOutQuart(t) {
    return t < 0.5 ? 8 * t * t * t * t : 1 - Math.pow(-2 * t + 2, 4) / 2;
  }

  /**
   * Build organic bottom-up or top-peel cubic-Bezier SVG path across viewBox 0..100 x 0..100.
   */
  function buildWavePath(progress, mode, phaseSeed) {
    const pts = [];
    for (let i = 0; i < NUM_POINTS; i += 1) {
      const waveOffset =
        Math.sin(i * 1.15 + phaseSeed + progress * Math.PI * 1.4) * 0.11 *
        Math.sin(Math.max(0, Math.min(1, progress)) * Math.PI);
      const localT = Math.max(0, Math.min(1, progress + waveOffset));
      const y = mode === 'enter'
        ? (1 - localT) * 108 - 4
        : (1 - localT) * 108 - 4;
      pts.push(y);
    }

    const segW = 100 / (NUM_POINTS - 1);
    let d = mode === 'enter' ? `M 0 102 V ${pts[0].toFixed(2)}` : `M 0 -2 V ${pts[0].toFixed(2)}`;
    for (let i = 0; i < NUM_POINTS - 1; i += 1) {
      const x1 = i * segW;
      const x2 = (i + 1) * segW;
      const cx = (x1 + x2) / 2;
      d += ` C ${cx.toFixed(2)} ${pts[i].toFixed(2)} ${cx.toFixed(2)} ${pts[i + 1].toFixed(2)} ${x2.toFixed(2)} ${pts[i + 1].toFixed(2)}`;
    }
    d += mode === 'enter' ? ' V 102 H 0 Z' : ' V -2 H 0 Z';
    return d;
  }

  function ensurePortalOverlay() {
    let overlay = document.getElementById('portalWaveOverlay');
    if (overlay) return overlay;

    overlay = document.createElement('div');
    overlay.id = 'portalWaveOverlay';
    overlay.className = 'portal-wave-overlay';
    overlay.setAttribute('aria-hidden', 'true');

    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', 'portal-wave-svg');
    svg.setAttribute('viewBox', '0 0 100 100');
    svg.setAttribute('preserveAspectRatio', 'none');

    const layers = [
      { cls: 'portal-wave-path--ochre', seed: 0.2 },
      { cls: 'portal-wave-path--forest', seed: 1.5 },
      { cls: 'portal-wave-path--paper', seed: 2.9 },
    ];
    layers.forEach((l) => {
      const path = document.createElementNS(SVG_NS, 'path');
      path.setAttribute('class', l.cls);
      path.dataset.seed = String(l.seed);
      svg.appendChild(path);
    });

    const stamp = document.createElement('div');
    stamp.className = 'portal-wave-stamp';
    const title = document.createElement('div');
    title.className = 'portal-wave-stamp-title';
    title.innerHTML = 'Jorwal <span>Labs</span> · Cockpit';
    const meta = document.createElement('div');
    meta.className = 'portal-wave-stamp-meta';
    meta.textContent = 'Opening Discovery Studio';
    stamp.appendChild(title);
    stamp.appendChild(meta);

    overlay.appendChild(svg);
    overlay.appendChild(stamp);
    document.body.appendChild(overlay);
    return overlay;
  }

  let portalInFlight = false;

  function playPortalCoverAndNavigate(href) {
    if (portalInFlight) return;
    portalInFlight = true;

    const overlay = ensurePortalOverlay();
    const paths = Array.from(overlay.querySelectorAll('path'));
    const stamp = overlay.querySelector('.portal-wave-stamp');
    overlay.classList.add('is-active');

    const delays = [0, 55, 115];
    const layerDuration = 420;
    const totalCoverMs = Math.max(...delays) + layerDuration;
    const startTs = performance.now();

    const frame = (now) => {
      const elapsed = now - startTs;
      paths.forEach((path, idx) => {
        const localRaw = (elapsed - delays[idx]) / layerDuration;
        const clamped = Math.max(0, Math.min(1, localRaw));
        const eased = idx === 2 ? easeInOutQuart(clamped) : easeInOutCubic(clamped);
        path.setAttribute('d', buildWavePath(eased, 'enter', Number(path.dataset.seed) || 0));
      });

      if (elapsed >= totalCoverMs * 0.62 && stamp) {
        stamp.classList.add('is-visible');
      }

      if (elapsed < totalCoverMs + 160) {
        requestAnimationFrame(frame);
      } else {
        try {
          sessionStorage.setItem(PORTAL_FLAG_KEY, '1');
        } catch (_) {}
        window.location.assign(href);
      }
    };

    requestAnimationFrame(frame);
  }

  function playPortalPeelRevealIfPending() {
    let shouldReveal = false;
    try {
      if (sessionStorage.getItem(PORTAL_FLAG_KEY) === '1') {
        shouldReveal = true;
        sessionStorage.removeItem(PORTAL_FLAG_KEY);
      }
    } catch (_) {}
    if (!shouldReveal || isReducedMotion()) return;

    const overlay = ensurePortalOverlay();
    const paths = Array.from(overlay.querySelectorAll('path'));
    const stamp = overlay.querySelector('.portal-wave-stamp');

    // Start fully covered before first reveal frame
    paths.forEach((path) => {
      path.setAttribute('d', buildWavePath(0, 'peel', Number(path.dataset.seed) || 0));
    });
    overlay.classList.add('is-active');
    if (stamp) stamp.classList.add('is-visible');

    const delays = [110, 55, 0];
    const layerDuration = 460;
    const totalPeelMs = Math.max(...delays) + layerDuration;
    const startTs = performance.now();

    const finish = () => {
      if (stamp) stamp.classList.remove('is-visible');
      overlay.classList.remove('is-active');
    };

    // Safety fail-closed timer so the workspace can never stay veiled
    const safetyTimer = setTimeout(finish, totalPeelMs + 400);

    const frame = (now) => {
      const elapsed = now - startTs;
      if (elapsed >= 50 && stamp) {
        stamp.classList.remove('is-visible');
      }
      paths.forEach((path, idx) => {
        const localRaw = (elapsed - delays[idx]) / layerDuration;
        const clamped = Math.max(0, Math.min(1, localRaw));
        const eased = easeInOutCubic(clamped);
        path.setAttribute('d', buildWavePath(eased, 'peel', Number(path.dataset.seed) || 0));
      });

      if (elapsed < totalPeelMs) {
        requestAnimationFrame(frame);
      } else {
        clearTimeout(safetyTimer);
        finish();
      }
    };

    requestAnimationFrame(frame);
  }

  function bindCockpitPortalLinks() {
    document.addEventListener('click', (e) => {
      if (isReducedMotion()) return;
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) {
        return;
      }
      const target = e.target instanceof Element ? e.target.closest('a[href]') : null;
      if (!(target instanceof HTMLAnchorElement)) return;
      const rawHref = target.getAttribute('href') || '';
      if (target.target && target.target !== '_self') return;
      if (rawHref !== './cockpit.html' && rawHref !== 'cockpit.html') return;

      e.preventDefault();
      playPortalCoverAndNavigate(target.href);
    });
  }

  function init() {
    bindGithubControl();
    bindCockpitPortalLinks();
    playPortalPeelRevealIfPending();
  }

  // Handle back/forward cache restoration cleanly so overlay never lingers
  window.addEventListener('pageshow', (e) => {
    if (e.persisted) {
      portalInFlight = false;
      const overlay = document.getElementById('portalWaveOverlay');
      if (overlay) {
        overlay.classList.remove('is-active');
        overlay.querySelector('.portal-wave-stamp')?.classList.remove('is-visible');
      }
    }
  });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
