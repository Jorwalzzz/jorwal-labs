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
    return window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
  }

  function applyTheme(theme) {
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
  }

  function initThemeModule() {
    const current = htmlEl.getAttribute('data-theme') === 'light' ? 'light' : getPreferredTheme();
    applyTheme(current);

    const toggleBtn = document.getElementById('themeToggleBtn');
    if (toggleBtn && !toggleBtn.dataset.themeBound) {
      toggleBtn.dataset.themeBound = 'true';
      toggleBtn.addEventListener('click', () => {
        const now = htmlEl.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
        applyTheme(now === 'dark' ? 'light' : 'dark');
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

    const navLinks = Array.from(document.querySelectorAll('.nav-links .nav-link[href^="#"]'));
    if (navLinks.length > 0 && typeof IntersectionObserver !== 'undefined') {
      const sectionMap = new Map();
      for (const link of navLinks) {
        const id = (link.getAttribute('href') || '').slice(1);
        const sec = id ? document.getElementById(id) : null;
        if (sec) sectionMap.set(sec, link);
      }
      const setActiveNav = (activeLink) => {
        for (const link of navLinks) {
          const isMatch = link === activeLink;
          link.classList.toggle('is-active', isMatch);
          link.classList.toggle('active', isMatch);
          if (isMatch) link.setAttribute('aria-current', 'location');
          else link.removeAttribute('aria-current');
        }
      };
      const spyObserver = new IntersectionObserver((entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            const matched = sectionMap.get(entry.target);
            if (matched) setActiveNav(matched);
            break;
          }
        }
      }, { rootMargin: '-25% 0px -60% 0px', threshold: 0.05 });
      sectionMap.forEach((_link, sec) => spyObserver.observe(sec));
    }

    const syncVisibilityClass = () => {
      document.body.classList.toggle('page-hidden', Boolean(document.hidden));
    };
    document.addEventListener('visibilitychange', syncVisibilityClass);
    syncVisibilityClass();

    // Native OS cursor enforced across all pages; custom dual-cursor RAF loop removed.
    window.copyHeroTerminal = (btn) => {
      const text = 'git clone https://github.com/Jorwalzzz/jorwal-labs.git';
      const onCopied = () => {
        const originalNodes = Array.from(btn.childNodes);
        const feedback = document.createElement('span');
        feedback.className = 'hero-terminal-cmd';
        feedback.style.color = 'var(--color-signal-green)';
        feedback.style.fontWeight = '700';
        feedback.textContent = 'Copied git clone command';
        btn.replaceChildren(feedback);
        setTimeout(() => {
          btn.replaceChildren(...originalNodes);
        }, 2200);
      };
      navigator.clipboard?.writeText?.(text).then(onCopied).catch(() => {});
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
