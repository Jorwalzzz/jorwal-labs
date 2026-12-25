/**
 * NVIDIA BioNeMo & NIM Inference Benchmark — Theme Toggle, Progress Hairline & Lab Cursor
 * Pre-paint theme class/attribute initialization lives synchronously in ./js/theme-init.js.
 */

(() => {
  'use strict';

  const STORAGE_KEY = 'bionemo_theme';
  const htmlEl = document.documentElement;

  function getPreferredTheme() {
    let saved = null;
    try {
      saved =
        localStorage.getItem(STORAGE_KEY) ||
        localStorage.getItem('bionemo-theme') ||
        localStorage.getItem('theme');
    } catch (_) {}
    if (saved === 'dark' || saved === 'light') return saved;
    const defaultTheme = htmlEl.getAttribute('data-default-theme');
    if (defaultTheme === 'light' || defaultTheme === 'dark') return defaultTheme;
    return window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
  }

  let themeTransitionSeq = 0;
  let activeViewTransition = null;

  function applyThemeAnimated(nextTheme) {
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (activeViewTransition) {
      try { activeViewTransition.skipTransition?.(); } catch (_) {}
      activeViewTransition = null;
      htmlEl.classList.remove('theme-transitioning');
      applyTheme(nextTheme);
      return;
    }
    if (!reduced && typeof document.startViewTransition === 'function') {
      const seq = ++themeTransitionSeq;
      htmlEl.classList.add('theme-transitioning');
      try {
        // Apply immediately inside the callback; keep synchronous state consistent for rapid clicks
        const vt = document.startViewTransition(() => applyTheme(nextTheme));
        activeViewTransition = vt;
        if (vt && vt.finished && typeof vt.finished.finally === 'function') {
          vt.finished
            .catch(() => {})
            .finally(() => {
              if (seq === themeTransitionSeq) {
                activeViewTransition = null;
                htmlEl.classList.remove('theme-transitioning');
              }
            });
        } else {
          setTimeout(() => {
            if (seq === themeTransitionSeq) {
              activeViewTransition = null;
              htmlEl.classList.remove('theme-transitioning');
            }
          }, 960);
        }
        return;
      } catch (_) {
        if (seq === themeTransitionSeq) {
          activeViewTransition = null;
          htmlEl.classList.remove('theme-transitioning');
        }
      }
    }
    applyTheme(nextTheme);
  }

  let pendingTheme = null;

  function applyTheme(theme) {
    pendingTheme = null;
    const isLight = theme === 'light';
    if (isLight) {
      htmlEl.setAttribute('data-theme', 'light');
    } else {
      htmlEl.removeAttribute('data-theme');
    }
    htmlEl.classList.toggle('light', isLight);
    htmlEl.classList.toggle('dark', !isLight);

    const metaColorScheme = document.querySelector('meta[name="color-scheme"]');
    if (metaColorScheme) {
      metaColorScheme.setAttribute('content', theme);
    }

    if (document.body) {
      if (isLight) {
        document.body.setAttribute('data-theme', 'light');
      } else {
        document.body.removeAttribute('data-theme');
      }
      document.body.classList.toggle('light', isLight);
      document.body.classList.toggle('dark', !isLight);
    }

    try {
      localStorage.setItem(STORAGE_KEY, theme);
    } catch (_) {}
    updateThemeIcon(theme);
    try {
      window.dispatchEvent(new CustomEvent('bionemo:theme-changed', { detail: { theme } }));
    } catch (_) {}
  }

  function updateThemeIcon(theme) {
    const iconContainer = document.getElementById('themeToggleIcon');
    if (!iconContainer) return;
    iconContainer.innerHTML = theme === 'light'
      ? '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z"/></svg>'
      : '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707M16 12a4 4 0 11-8 0 4 4 0 018 0z"/></svg>';
    if (iconContainer.dataset.iconInit === 'true' && !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      iconContainer.classList.remove('is-spinning');
      void iconContainer.offsetWidth;
      iconContainer.classList.add('is-spinning');
    } else {
      iconContainer.dataset.iconInit = 'true';
    }
  }

  function initThemeModule() {
    const current = htmlEl.getAttribute('data-theme') === 'light' ? 'light' : getPreferredTheme();
    applyTheme(current);

    const toggleBtn = document.getElementById('themeToggleBtn');
    if (toggleBtn && !toggleBtn.dataset.themeBound) {
      toggleBtn.dataset.themeBound = 'true';
      toggleBtn.addEventListener('click', () => {
        const now = pendingTheme || (htmlEl.getAttribute('data-theme') === 'light' ? 'light' : 'dark');
        const next = now === 'dark' ? 'light' : 'dark';
        pendingTheme = next;
        applyThemeAnimated(next);
      });
    }

    if (window.matchMedia) {
      const mq = window.matchMedia('(prefers-color-scheme: light)');
      mq.addEventListener?.('change', (e) => {
        try {
          if (!localStorage.getItem(STORAGE_KEY)) {
            applyTheme(e.matches ? 'light' : 'dark');
          }
        } catch (_) {}
      });
    }

    window.addEventListener('storage', (e) => {
      if (e.key === STORAGE_KEY && (e.newValue === 'light' || e.newValue === 'dark')) {
        applyTheme(e.newValue);
      }
    });

    const navLinks = Array.from(
      document.querySelectorAll('.nav-links .nav-link[href^="#"], .mobile-section-strip .nav-link[href^="#"]')
    );
    if (navLinks.length > 0 && typeof IntersectionObserver !== 'undefined') {
      const sectionLinks = new Map();
      const orderedSections = [];
      for (const link of navLinks) {
        const id = (link.getAttribute('href') || '').slice(1);
        const sec = id ? document.getElementById(id) : null;
        if (!sec) continue;
        if (!sectionLinks.has(sec)) {
          sectionLinks.set(sec, []);
          orderedSections.push(sec);
        }
        sectionLinks.get(sec).push(link);
      }
      orderedSections.sort((a, b) => {
        if (a === b) return 0;
        const pos = a.compareDocumentPosition(b);
        return pos & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1;
      });
      const intersectingSections = new Set();
      const setActiveHref = (activeHref) => {
        for (const link of navLinks) {
          const isMatch = Boolean(activeHref) && link.getAttribute('href') === activeHref;
          link.classList.toggle('is-active', isMatch);
          link.classList.toggle('active', isMatch);
          if (isMatch) link.setAttribute('aria-current', 'location');
          else link.removeAttribute('aria-current');
        }
      };
      const spyObserver = new IntersectionObserver((entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            intersectingSections.add(entry.target);
          } else {
            intersectingSections.delete(entry.target);
          }
        }
        if (window.scrollY < 160) {
          setActiveHref('');
          return;
        }
        if (intersectingSections.size === 0) return;
        let activeSec = null;
        for (const sec of orderedSections) {
          if (intersectingSections.has(sec)) {
            activeSec = sec;
          }
        }
        if (activeSec && activeSec.id) {
          setActiveHref(`#${activeSec.id}`);
        }
      }, { rootMargin: '-25% 0px -60% 0px', threshold: 0.05 });
      orderedSections.forEach((sec) => spyObserver.observe(sec));
      window.addEventListener('scroll', () => {
        if (window.scrollY < 160) {
          setActiveHref('');
        }
      }, { passive: true });
    }

    const syncVisibilityClass = () => {
      document.body.classList.toggle('page-hidden', Boolean(document.hidden));
    };
    document.addEventListener('visibilitychange', syncVisibilityClass);
    syncVisibilityClass();

    const copyOriginalNodesMap = new WeakMap();
    const copyTimerMap = new WeakMap();

    function copyTextWithFallback(text) {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        return navigator.clipboard.writeText(text).catch(() => execCommandCopy(text));
      }
      return execCommandCopy(text);
    }

    function execCommandCopy(text) {
      return new Promise((resolve, reject) => {
        try {
          const ta = document.createElement('textarea');
          ta.value = text;
          ta.setAttribute('readonly', '');
          ta.style.position = 'fixed';
          ta.style.left = '-9999px';
          document.body.appendChild(ta);
          ta.select();
          const ok = document.execCommand('copy');
          document.body.removeChild(ta);
          if (ok) resolve();
          else reject(new Error('Clipboard copy unavailable'));
        } catch (err) {
          reject(err);
        }
      });
    }

    // Native OS cursor enforced across all pages; custom dual-cursor RAF loop removed.
    window.copyHeroTerminal = (btn) => {
      if (!btn) return;
      const text = 'git clone https://github.com/Jorwalzzz/jorwal-labs.git';
      const onCopied = () => {
        if (!copyOriginalNodesMap.has(btn)) {
          copyOriginalNodesMap.set(btn, Array.from(btn.childNodes));
        }
        const prevTimer = copyTimerMap.get(btn);
        if (prevTimer) {
          clearTimeout(prevTimer);
        }
        const feedback = document.createElement('span');
        feedback.className = 'hero-terminal-cmd';
        feedback.style.color = 'var(--color-signal-green)';
        feedback.style.fontWeight = '700';
        feedback.textContent = 'Copied git clone command';
        btn.replaceChildren(feedback);
        const timerId = setTimeout(() => {
          const originalNodes = copyOriginalNodesMap.get(btn);
          if (originalNodes) {
            btn.replaceChildren(...originalNodes);
            copyOriginalNodesMap.delete(btn);
          }
          copyTimerMap.delete(btn);
        }, 2200);
        copyTimerMap.set(btn, timerId);
      };
      copyTextWithFallback(text).then(onCopied).catch(() => {});
    };

    document.querySelectorAll('[data-action="copy-hero-terminal"]').forEach((el) => {
      if (el.dataset.copyBound) return;
      el.dataset.copyBound = '1';
      el.addEventListener('click', () => window.copyHeroTerminal(el));
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initThemeModule);
  } else {
    initThemeModule();
  }
})();
