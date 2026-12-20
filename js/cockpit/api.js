/**
 * API communication, SSE streaming client, session authentication,
 * and synchronized IST daily quota enforcement.
 */

import { isStaticHost, probeBackendHealth, state, TARGETS } from './state.js';
import { TARGET_PRESETS } from '../data/target-presets.js';
import { renderLeads, pushRunHistory, renderRunHistoryStrip, setAgent, resetAgents, logEntry, showToast, sleep, updateProvenanceBanner } from './ui-controls.js';
import { renderPareto } from './charts.js';
import { openAuthModal, openQuotaModal } from './modals.js';

let _cachedClientFp = null;

export function getClientFingerprint() {
  if (_cachedClientFp) return _cachedClientFp;
  const screenTag = typeof screen !== 'undefined' ? `${screen.width}x${screen.height}` : '0x0';
  const cores = typeof navigator !== 'undefined' ? (navigator.hardwareConcurrency || 4) : 4;
  if (isStaticHost || typeof document === 'undefined' || typeof window === 'undefined') {
    _cachedClientFp = `static_${screenTag}_${cores}`;
    return _cachedClientFp;
  }
  try {
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    let hash = 0;
    if (ctx) {
      ctx.textBaseline = 'top';
      ctx.font = "14px 'Arial'";
      ctx.textBaseline = 'alphabetic';
      ctx.fillStyle = '#f60';
      ctx.fillRect(125, 1, 62, 20);
      ctx.fillStyle = '#069';
      ctx.fillText('AgenticBioNeMo:Trial:AntiBypass', 2, 15);
      ctx.fillStyle = 'rgba(102, 204, 0, 0.7)';
      ctx.fillText('AgenticBioNeMo:Trial:AntiBypass', 4, 17);
      const b64 = canvas.toDataURL();
      for (let i = 0; i < b64.length; i++) {
        hash = ((hash << 5) - hash) + b64.charCodeAt(i);
        hash |= 0;
      }
    }
    _cachedClientFp = `${Math.abs(hash).toString(16)}_${screenTag}_${cores}`;
    return _cachedClientFp;
  } catch (e) {
    _cachedClientFp = `fp_${screenTag}_${cores}`;
    return _cachedClientFp;
  }
}

let trialState = { allowed: true, runs_used: 0, runs_remaining: 5, max_runs: 5, is_locked: false };

// ═════════════════════════════════════════════════════════════════════════════
// SYNCHRONIZED 3:00 PM IST (09:30 UTC) DAILY QUOTA & AUTHENTICATION ENGINE
// ═════════════════════════════════════════════════════════════════════════════

const IST_RESET_OFFSET_SECONDS = 34200; // 09:30:00 UTC = 15:00:00 IST
const MAX_DAILY_RUNS = 5;

export function computeISTCycleInfo(epochSec) {
  const now = epochSec !== undefined ? epochSec : Math.floor(Date.now() / 1000);
  const cycleIndex = Math.floor((now - IST_RESET_OFFSET_SECONDS) / 86400);
  const nextResetEpoch = (cycleIndex + 1) * 86400 + IST_RESET_OFFSET_SECONDS;
  const secondsRemaining = Math.max(0, nextResetEpoch - now);
  const h = String(Math.floor(secondsRemaining / 3600)).padStart(2, '0');
  const m = String(Math.floor((secondsRemaining % 3600) / 60)).padStart(2, '0');
  const s = String(secondsRemaining % 60).padStart(2, '0');
  return {
    cycleIndex,
    cycleKey: `ist_cycle_${cycleIndex}`,
    nextResetEpoch,
    secondsRemaining,
    countdown: `${h}:${m}:${s}`
  };
}

const DISPOSABLE_EMAIL_DOMAINS = new Set([
  'mailinator.com',
  'tempmail.com',
  '10minutemail.com',
  'guerrillamail.com',
  'yopmail.com',
  'throwawaymail.com',
  'trashmail.com',
  'sharklasers.com',
  'getnada.com',
  'temp-mail.org',
  'dispostable.com',
  'fakeinbox.com',
  'mailnesia.com',
  'maildrop.cc',
  'mohmal.com',
  'generator.email',
  'inboxkitten.com',
  'burnermail.io'
]);

const COMMON_DOMAIN_TYPOS = {
  'gamil.com': 'gmail.com',
  'gmai.com': 'gmail.com',
  'gmial.com': 'gmail.com',
  'gmaill.com': 'gmail.com',
  'yaho.com': 'yahoo.com',
  'yahooo.com': 'yahoo.com',
  'hotmial.com': 'hotmail.com',
  'hotmaill.com': 'hotmail.com',
  'outlok.com': 'outlook.com',
  'outloo.com': 'outlook.com',
  'protonmai.com': 'protonmail.com',
  'protonmial.com': 'protonmail.com'
};

const EMAIL_STRICT_REGEX = /^[a-zA-Z0-9.!#$%&*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+$/;

export function validateEmailDetailed(email) {
  if (!email || typeof email !== 'string') {
    return { valid: false, message: 'Email address cannot be empty.', type: 'invalid' };
  }
  const clean = email.trim();
  if (clean.length > 254) {
    return { valid: false, message: 'Email address exceeds maximum length of 254 characters.', type: 'invalid' };
  }
  if (!clean.includes('@')) {
    return { valid: false, message: "Missing '@' symbol in email address.", type: 'invalid' };
  }
  const parts = clean.split('@');
  if (parts.length !== 2) {
    return { valid: false, message: "Email contains multiple '@' symbols.", type: 'invalid' };
  }
  const [localPart, domainPart] = parts;
  if (!localPart) {
    return { valid: false, message: "Missing recipient username before '@'.", type: 'invalid' };
  }
  if (!domainPart) {
    return { valid: false, message: "Missing domain host after '@'.", type: 'invalid' };
  }
  if (!domainPart.includes('.')) {
    return { valid: false, message: `Domain '@${domainPart}' missing extension (e.g. .edu, .com).`, type: 'invalid' };
  }
  const tld = domainPart.split('.').pop().toLowerCase();
  if (tld.length < 2 || !/^[a-z]+$/i.test(tld)) {
    return { valid: false, message: `Invalid domain extension '.${tld}'. Must be at least 2 letters.`, type: 'invalid' };
  }
  if (!EMAIL_STRICT_REGEX.test(clean)) {
    return { valid: false, message: 'Invalid email address format.', type: 'invalid' };
  }
  const domainLower = domainPart.toLowerCase();
  if (DISPOSABLE_EMAIL_DOMAINS.has(domainLower)) {
    return {
      valid: false,
      message: `Disposable temporary domain '@${domainLower}' is not permitted. Please use an institutional or primary email.`,
      type: 'disposable'
    };
  }
  if (COMMON_DOMAIN_TYPOS[domainLower]) {
    const suggested = COMMON_DOMAIN_TYPOS[domainLower];
    return {
      valid: false,
      message: `Possible typo in '@${domainLower}'. Did you mean '@${suggested}'?`,
      suggestion: `${localPart}@${suggested}`,
      type: 'typo'
    };
  }

  const ACADEMIC_SUFFIXES = ['.edu', '.ac.uk', '.edu.cn', '.ac.in', '.res.in'];
  const isAcademic = ACADEMIC_SUFFIXES.some(suf => domainLower.endsWith(suf));
  const isOrg = !isAcademic && domainLower.endsWith('.org');
  return {
    valid: true,
    message: isAcademic
      ? '✓ Academic/institutional email format'
      : (isOrg ? '✓ Valid organization (.org) email format' : '✓ Valid email address format'),
    type: isAcademic ? 'academic' : 'standard'
  };
}

export function handleEmailInputValidation(inputEl, feedbackId) {
  const feedbackEl = document.getElementById(feedbackId);
  if (!feedbackEl || !inputEl) return;

  const value = inputEl.value.trim();
  if (!value) {
    feedbackEl.replaceChildren();
    feedbackEl.classList.add('hidden');
    inputEl.style.borderColor = '';
    return;
  }

  const result = validateEmailDetailed(value);
  feedbackEl.classList.remove('hidden');

  if (result.type === 'typo' && result.suggestion) {
    inputEl.style.borderColor = 'var(--color-amber-warn)';
    const wrap = document.createElement('div');
    wrap.className = 'p-2 rounded border flex items-center justify-between';
    wrap.style.background = 'var(--color-amber-warn-tint)';
    wrap.style.borderColor = 'var(--color-amber-warn-border)';
    wrap.style.color = 'var(--color-amber-warn)';

    const msgSpan = document.createElement('span');
    msgSpan.textContent = `Notice: ${result.message}`;
    wrap.appendChild(msgSpan);

    const fixBtn = document.createElement('button');
    fixBtn.type = 'button';
    fixBtn.className = 'ml-2 px-2 py-0.5 rounded font-bold border text-[11px]';
    fixBtn.style.background = 'var(--color-surface)';
    fixBtn.style.borderColor = 'var(--color-amber-warn-border)';
    fixBtn.style.color = 'var(--color-ink-primary)';
    fixBtn.textContent = 'Click to Fix';
    fixBtn.addEventListener('click', () => fixEmailTypo(inputEl.id, result.suggestion, feedbackId));
    wrap.appendChild(fixBtn);

    feedbackEl.replaceChildren(wrap);
  } else if (!result.valid) {
    inputEl.style.borderColor = 'var(--color-crimson-fail)';
    const wrap = document.createElement('div');
    wrap.className = 'p-1.5 rounded border flex items-center gap-1.5';
    wrap.style.background = 'var(--color-crimson-fail-tint)';
    wrap.style.borderColor = 'rgba(220, 38, 38, 0.4)';
    wrap.style.color = 'var(--color-crimson-fail)';

    const iconSpan = document.createElement('span');
    iconSpan.textContent = '×';
    wrap.appendChild(iconSpan);

    const msgSpan = document.createElement('span');
    msgSpan.textContent = result.message;
    wrap.appendChild(msgSpan);

    feedbackEl.replaceChildren(wrap);
  } else {
    inputEl.style.borderColor = 'var(--color-signal-green)';
    const wrap = document.createElement('div');
    wrap.className = 'p-1.5 rounded border flex items-center gap-1.5';
    if (result.type === 'academic') {
      wrap.style.background = 'var(--color-cold-cyan-tint)';
      wrap.style.borderColor = 'var(--color-cold-cyan-border)';
      wrap.style.color = 'var(--color-cold-cyan)';
    } else {
      wrap.style.background = 'var(--color-signal-green-tint)';
      wrap.style.borderColor = 'var(--color-signal-green-border)';
      wrap.style.color = 'var(--color-signal-green)';
    }

    const msgSpan = document.createElement('span');
    msgSpan.textContent = result.message;
    wrap.appendChild(msgSpan);

    feedbackEl.replaceChildren(wrap);
  }
}

export function fixEmailTypo(inputId, correctedEmail, feedbackId) {
  const inputEl = document.getElementById(inputId);
  if (inputEl) {
    inputEl.value = correctedEmail;
    handleEmailInputValidation(inputEl, feedbackId);
  }
}

import { escapeHtml } from '../shared/dom-utils.js';
export { escapeHtml };

function bytesToHex(bytes) {
  return Array.from(bytes).map(b => b.toString(16).padStart(2, '0')).join('');
}

function hexToBytes(hex) {
  const clean = String(hex || '');
  const out = new Uint8Array(clean.length / 2);
  for (let i = 0; i < out.length; i++) {
    out[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

function constantTimeEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

async function deriveStaticPasswordHash(password, saltHex) {
  if (typeof window === 'undefined' || !window.crypto?.subtle || !window.crypto?.getRandomValues) {
    throw new Error('WebCrypto is required for local account credentials.');
  }
  const saltBytes = saltHex ? hexToBytes(saltHex) : window.crypto.getRandomValues(new Uint8Array(16));
  const keyMaterial = await window.crypto.subtle.importKey(
    'raw',
    new TextEncoder().encode(String(password ?? '')),
    { name: 'PBKDF2' },
    false,
    ['deriveBits']
  );
  const bits = await window.crypto.subtle.deriveBits(
    { name: 'PBKDF2', salt: saltBytes, iterations: 100000, hash: 'SHA-256' },
    keyMaterial,
    256
  );
  return {
    saltHex: bytesToHex(saltBytes),
    hashHex: bytesToHex(new Uint8Array(bits))
  };
}

export class ClientAuthManager {
  constructor() {
    this.user = null;
    this.pendingAction = null;
    this.isStaticHost = isStaticHost;
  }

  async init() {
    const backendUp = await probeBackendHealth();
    this.isStaticHost = !backendUp;

    if (backendUp) {
      try {
        const res = await fetch('./api/auth/me', { credentials: 'same-origin' });
        if (res.ok) {
          const data = await res.json();
          if (data && data.authenticated && data.user) {
            this.user = data.user;
            try {
              localStorage.setItem('bionemo_auth_session', JSON.stringify({ user: this.user }));
            } catch (_) {}
          } else {
            this.user = null;
            try { localStorage.removeItem('bionemo_auth_session'); } catch (_) {}
          }
        } else {
          this.user = null;
          try { localStorage.removeItem('bionemo_auth_session'); } catch (_) {}
        }
      } catch (err) {
        console.warn('Backend auth session check failed; failing closed:', err);
        this.user = null;
        try { localStorage.removeItem('bionemo_auth_session'); } catch (_) {}
      }
    } else {
      try {
        const stored = localStorage.getItem('bionemo_auth_session');
        if (stored) {
          const parsed = JSON.parse(stored);
          if (parsed && parsed.user && parsed.user.email) {
            this.user = parsed.user;
          }
        }
      } catch (e) {
        console.warn('Failed to parse cached static session:', e);
      }
    }

    this.renderHUD();
    if (this.tickIntervalId) {
      clearInterval(this.tickIntervalId);
    }
    this.tickIntervalId = setInterval(() => this.tick(), 1000);
  }

  isLoggedIn() {
    return !!this.user;
  }

  getCurrentUser() {
    return this.user;
  }

  getQuota() {
    const cycle = computeISTCycleInfo();
    if (!this.user) {
      return {
        allowed: false,
        runs_used: 0,
        runs_remaining: MAX_DAILY_RUNS,
        max_runs: MAX_DAILY_RUNS,
        is_locked: false,
        requires_login: true,
        ...cycle
      };
    }

    const quotaKey = `bionemo_quota_${this.user.id || this.user.user_id || 'demo'}_${cycle.cycleKey}`;
    let runsUsed = 0;
    try {
      runsUsed = parseInt(localStorage.getItem(quotaKey) || '0', 10);
      if (isNaN(runsUsed) || runsUsed < 0) runsUsed = 0;
    } catch (e) {
      runsUsed = 0;
    }

    const runsRemaining = Math.max(0, MAX_DAILY_RUNS - runsUsed);
    return {
      allowed: runsRemaining > 0,
      runs_used: runsUsed,
      runs_remaining: runsRemaining,
      max_runs: MAX_DAILY_RUNS,
      is_locked: runsRemaining <= 0,
      requires_login: false,
      ...cycle
    };
  }

  consumeRun() {
    if (!this.user) return false;
    const cycle = computeISTCycleInfo();
    const quotaKey = `bionemo_quota_${this.user.id || this.user.user_id || 'demo'}_${cycle.cycleKey}`;
    let runsUsed = 0;
    try {
      runsUsed = parseInt(localStorage.getItem(quotaKey) || '0', 10);
      if (isNaN(runsUsed) || runsUsed < 0) runsUsed = 0;
    } catch (e) {
      runsUsed = 0;
    }

    if (runsUsed >= MAX_DAILY_RUNS) {
      return false;
    }

    runsUsed += 1;
    try {
      localStorage.setItem(quotaKey, String(runsUsed));
    } catch (e) {
      console.warn('Storage quota update warning:', e);
    }
    this.renderHUD();
    return true;
  }

  async login(email, password) {
    email = (email || '').trim().toLowerCase();
    password = String(password ?? '');

    const backendUp = await probeBackendHealth();
    this.isStaticHost = !backendUp;
    if (backendUp) {
      try {
        const hpVal = document.getElementById('authLoginHp')?.value || '';
        const res = await fetch('./api/auth/login', {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json', 'X-BioNeMo-CSRF': '1' },
          body: JSON.stringify({
            email,
            password,
            website: hpVal,
            _form_rendered_at: window._bionemoModalRenderedAt || undefined
          })
        });
        if (res.ok) {
          const data = await res.json().catch(() => null);
          if (!data || !data.user) {
            return { success: false, message: 'Invalid response from authentication server.' };
          }
          this.user = data.user;
          try {
            localStorage.setItem('bionemo_auth_session', JSON.stringify({ user: this.user }));
          } catch (_) {}
          this.renderHUD();
          return { success: true, user: this.user };
        }
        const errData = await res.json().catch(() => ({}));
        return { success: false, message: errData.message || 'Invalid email or password.' };
      } catch (err) {
        console.warn('Backend login error (failing closed):', err);
        return { success: false, message: 'Authentication server error. Please try again.' };
      }
    }

    try {
      const usersRaw = localStorage.getItem('bionemo_registered_users');
      const users = usersRaw ? JSON.parse(usersRaw) : {};
      const u = users[email];
      if (u && u.password_salt && u.password_pbkdf2) {
        const { hashHex } = await deriveStaticPasswordHash(password, u.password_salt);
        if (constantTimeEqual(u.password_pbkdf2, hashHex)) {
          this.user = { id: u.id, email: u.email, full_name: u.full_name, organization: u.organization };
          localStorage.setItem('bionemo_auth_session', JSON.stringify({ user: this.user }));
          this.renderHUD();
          return { success: true, user: this.user };
        }
      }
    } catch (e) {
      console.warn('Local account verification error:', e);
    }

    return { success: false, message: 'Invalid credentials. For instant demo access, use the 1-Click Evaluator Sign In.' };
  }

  async demoLogin() {
    const backendUp = await probeBackendHealth();
    this.isStaticHost = !backendUp;
    if (backendUp) {
      try {
        const res = await fetch('./api/auth/demo-login', {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'X-BioNeMo-CSRF': '1' }
        });
        if (res.ok) {
          const data = await res.json().catch(() => null);
          if (!data || !data.user) {
            return { success: false, message: 'Invalid response from demo authentication server.' };
          }
          this.user = data.user;
          try {
            localStorage.setItem('bionemo_auth_session', JSON.stringify({ user: this.user }));
          } catch (_) {}
          this.renderHUD();
          return { success: true, user: this.user };
        }
        const errData = await res.json().catch(() => ({}));
        return { success: false, message: errData.message || 'Demo authentication rejected by server.' };
      } catch (e) {
        console.warn('Backend demo-login error (failing closed):', e);
        return { success: false, message: 'Backend demo sign-in unavailable.' };
      }
    }

    this.user = {
      id: 'usr_evaluator_2026',
      email: 'evaluator@bionemo.org',
      full_name: 'BioNeMo Peer Evaluator',
      organization: 'Global Bio-Computational Initiative'
    };
    try {
      localStorage.setItem('bionemo_auth_session', JSON.stringify({ user: this.user }));
    } catch (_) {}
    this.renderHUD();
    return { success: true, user: this.user };
  }

  async register(fullName, organization, email, password) {
    fullName = (fullName || 'Researcher').trim();
    organization = (organization || 'Independent').trim();
    email = (email || '').trim().toLowerCase();
    password = String(password ?? '');

    if (!email || !email.includes('@')) {
      return { success: false, message: 'Valid email address required.' };
    }
    if (password.length < 8 || !/[a-zA-Z]/.test(password) || !/\d/.test(password)) {
      return { success: false, message: 'Password must be at least 8 characters with letters and numbers.' };
    }

    const backendUp = await probeBackendHealth();
    this.isStaticHost = !backendUp;
    if (backendUp) {
      try {
        const hpVal = document.getElementById('authRegHp')?.value || '';
        const res = await fetch('./api/auth/register', {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json', 'X-BioNeMo-CSRF': '1' },
          body: JSON.stringify({
            full_name: fullName,
            organization,
            email,
            password,
            website: hpVal,
            _form_rendered_at: window._bionemoModalRenderedAt || undefined
          })
        });
        if (res.ok) {
          const data = await res.json().catch(() => null);
          if (!data || !data.user) {
            return { success: false, message: 'Invalid response from registration server.' };
          }
          this.user = data.user;
          try {
            localStorage.setItem('bionemo_auth_session', JSON.stringify({ user: this.user }));
          } catch (_) {}
          this.renderHUD();
          return { success: true, user: this.user };
        }
        const errData = await res.json().catch(() => ({}));
        return { success: false, message: errData.message || 'Registration failed.' };
      } catch (err) {
        console.warn('Backend register error (failing closed):', err);
        return { success: false, message: 'Registration server error. Please try again.' };
      }
    }

    try {
      const usersRaw = localStorage.getItem('bionemo_registered_users');
      const users = usersRaw ? JSON.parse(usersRaw) : {};
      if (users[email]) {
        return { success: false, message: 'An account with this email already exists. Please sign in.' };
      }
      const newId = `usr_${Math.random().toString(36).substring(2, 10)}`;
      const { saltHex, hashHex } = await deriveStaticPasswordHash(password);
      users[email] = {
        id: newId,
        email,
        full_name: fullName,
        organization,
        password_salt: saltHex,
        password_pbkdf2: hashHex,
        created_at: Math.floor(Date.now() / 1000)
      };
      localStorage.setItem('bionemo_registered_users', JSON.stringify(users));

      this.user = { id: newId, email, full_name: fullName, organization };
      localStorage.setItem('bionemo_auth_session', JSON.stringify({ user: this.user }));
      this.renderHUD();
      return { success: true, user: this.user };
    } catch (e) {
      return { success: false, message: 'Failed to save account locally (WebCrypto/storage required). Use 1-Click Evaluator Demo Sign In.' };
    }
  }

  logout() {
    if (state.isBackendAvailable) {
      fetch('./api/auth/logout', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'X-BioNeMo-CSRF': '1'
        }
      }).catch(() => {});
    }
    this.user = null;
    try {
      localStorage.removeItem('bionemo_auth_session');
    } catch (e) {}
    const fbId = document.getElementById('feedbackUserIdentity');
    if (fbId) fbId.textContent = 'Not signed in';
    this.renderHUD();
    showToast('Signed out of researcher session.');
  }

  async submitFeedback(payload) {
    const backendUp = await probeBackendHealth();
    this.isStaticHost = !backendUp;
    if (backendUp) {
      if (!this.user) {
        return { success: false, message: 'Authentication required to submit feedback.' };
      }
      try {
        const headers = { 'Content-Type': 'application/json', 'X-BioNeMo-CSRF': '1' };
        const hpVal = document.getElementById('feedbackHp')?.value || '';
        const res = await fetch('./api/feedback', {
          method: 'POST',
          credentials: 'same-origin',
          headers,
          body: JSON.stringify({
            ...payload,
            website: hpVal,
            _form_rendered_at: window._bionemoModalRenderedAt || undefined
          })
        });
        const data = await res.json().catch(() => ({}));
        if (res.ok) {
          this.recordLocalFeedback(payload);
          return {
            success: true,
            webhook_dispatched: Boolean(data.webhook_dispatched),
            message: data.message || 'Feedback submitted.'
          };
        }
        return {
          success: false,
          message: data.message || data.detail || `Feedback rejected (HTTP ${res.status}).`
        };
      } catch (e) {
        console.warn('Backend feedback error:', e);
        return { success: false, message: 'Failed to submit feedback to server.' };
      }
    }

    this.recordLocalFeedback(payload);
    const issueTitle = `[Feedback] ${payload.category || 'General'} (${payload.rating || 5}/5) - ${payload.target_name || 'KRAS G12D'}`;
    const issueBody = [
      `**Target Complex:** ${payload.target_name || 'KRAS G12D'}`,
      `**Category:** ${payload.category || 'General'}`,
      `**Rating:** ${payload.rating || 5}/5`,
      `**Researcher:** ${this.user ? `${this.user.full_name} (${this.user.organization || 'Independent'})` : 'Static Web Visitor'}`,
      '',
      '**Observations:**',
      payload.comments || ''
    ].join('\n');
    const githubIssueUrl = `https://github.com/Jorwalzzz/jorwal-labs/issues/new?title=${encodeURIComponent(issueTitle)}&body=${encodeURIComponent(issueBody)}`;
    return {
      success: true,
      is_static: true,
      github_issue_url: githubIssueUrl,
      message: 'Saved locally. Opening pre-filled GitHub Issue to deliver your feedback.'
    };
  }

  recordLocalFeedback(payload) {
    try {
      const existingRaw = localStorage.getItem('bionemo_feedback_store');
      const list = existingRaw ? JSON.parse(existingRaw) : [];
      const entry = {
        id: `fb-${Math.random().toString(36).substring(2, 8)}`,
        timestamp: Math.floor(Date.now() / 1000),
        user_email: this.user ? this.user.email : 'visitor@static-preview',
        full_name: this.user ? this.user.full_name : 'Static Visitor',
        organization: this.user ? this.user.organization : 'Public Web',
        category: payload.category || 'General',
        rating: payload.rating || 5,
        comments: payload.comments || '',
        target_name: payload.target_name || 'KRAS G12D'
      };
      list.unshift(entry);
      localStorage.setItem('bionemo_feedback_store', JSON.stringify(list.slice(0, 50)));
    } catch (e) {
      console.warn('Feedback local storage write error:', e);
    }
  }

  getLocalFeedback() {
    try {
      const existingRaw = localStorage.getItem('bionemo_feedback_store');
      if (!existingRaw) return [];
      const list = JSON.parse(existingRaw);
      if (!this.user) return [];
      return list.filter(item => item.user_email === this.user.email);
    } catch (e) {
      return [];
    }
  }

  tick() {
    const quota = this.getQuota();
    const modalEl = document.getElementById('quotaModalCountdown');
    if (modalEl) {
      modalEl.textContent = quota.countdown;
    }

    const hudCountdown = document.getElementById('hudCountdownText');
    if (hudCountdown) {
      hudCountdown.textContent = `${quota.countdown} (3:00 PM IST)`;
    }

    if (quota.secondsRemaining === 86399) {
      this.renderHUD();
      showToast('Synchronized 3:00 PM IST cycle refreshed. 5 new discovery runs granted.');
    }
  }

  renderHUD() {
    const container = document.getElementById('authHudContainer');
    if (!container) return;

    const quota = this.getQuota();

    if (!this.user) {
      container.innerHTML = `
        <button type="button" id="authBtn" data-action="open-auth-modal" class="btn-secondary px-2.5 py-1 text-xs whitespace-nowrap" title="Sign in for 5 free local runs/day">Sign in</button>
      `;
    } else {
      const shortEmail = this.user.email.length > 20 ? this.user.email.substring(0, 18) + '...' : this.user.email;
      const pillClass = quota.runs_remaining > 0 ? 'badge-measured' : 'badge-red';

      container.innerHTML = `
        <div class="flex items-center gap-2">
          <div class="hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded-lg cockpit-subcard text-xs font-mono">
            <span title="${escapeHtml(this.user.email)}">${escapeHtml(shortEmail)}</span>
          </div>

          <div class="flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-mono font-bold ${pillClass}" title="Synchronized refresh at 3:00 PM IST">
            <span>Runs ${quota.runs_remaining}/${quota.max_runs}</span>
          </div>

          <div id="hudCountdownText" class="hidden md:inline-flex text-[11px] font-mono px-2 py-1 rounded border" style="background: var(--color-amber-warn-tint); border-color: var(--color-amber-warn-border); color: var(--color-amber-warn);" title="Universal synchronized reset at 3:00 PM IST (09:30 UTC)">
            ${quota.countdown} (3:00 PM IST)
          </div>

          <button type="button" data-action="logout" aria-label="Sign Out" title="Sign Out" class="px-2 py-1 rounded-lg text-xs font-semibold btn-ghost transition-colors">
            &times;
          </button>
        </div>
      `;
    }

    // Update Run Controls based on Sign-In state and backend availability
    const banner = document.getElementById('authRequiredBanner');
    const backendUp = Boolean(state.isBackendAvailable);
    if (banner) {
      if (backendUp && !this.user && window.isOwner !== true) {
        banner.style.display = 'block';
        banner.classList.remove('hidden');
      } else {
        banner.style.display = 'none';
        banner.classList.add('hidden');
      }
    }

    const runBtn = document.getElementById('runBtn');
    const runLabel = document.getElementById('runLabel');
    if (runBtn && !state.isRunning) {
      if (window.isOwner === true) {
        runBtn.className = 'btn-cta w-full py-2.5 px-4 text-[13px] flex items-center justify-center gap-2';
        runBtn.dataset.action = 'run-discovery';
        if (runLabel) runLabel.textContent = 'Run Autonomous Discovery (Owner)';
      } else if (!backendUp) {
        runBtn.className = 'btn-cta w-full py-2.5 px-4 text-[13px] flex items-center justify-center gap-2';
        runBtn.dataset.action = 'run-discovery';
        if (runLabel) runLabel.textContent = 'Run Autonomous Discovery';
      } else if (!this.user) {
        runBtn.dataset.action = 'open-auth-modal';
        runBtn.dataset.arg = 'Sign-In Required: Please sign in or register to launch autonomous discovery (5 free runs/day).';
        runBtn.className = 'btn-secondary w-full py-2.5 px-4 text-[13px] flex items-center justify-center gap-2';
        runBtn.style.removeProperty('background');
        runBtn.style.removeProperty('border-color');
        runBtn.style.removeProperty('color');
        if (runLabel) runLabel.textContent = 'Sign in to run discovery (5 free/day)';
      } else {
        runBtn.style.removeProperty('background');
        runBtn.style.removeProperty('border-color');
        runBtn.style.removeProperty('color');
        runBtn.className = 'btn-cta w-full py-2.5 px-4 text-[13px] flex items-center justify-center gap-2';
        if (quota.runs_remaining <= 0) {
          runBtn.dataset.action = 'open-quota-modal';
          if (runLabel) runLabel.textContent = `Daily quota exhausted (${quota.countdown})`;
        } else {
          runBtn.dataset.action = 'run-discovery';
          if (runLabel) runLabel.textContent = 'Run Autonomous Discovery';
        }
      }
    }

    const trialText = document.getElementById('trialText');
    if (trialText) {
      if (!this.user) {
        trialText.innerHTML = `<span class="text-emerald-400 font-bold tracking-wide">Discovery Studio</span> <span class="text-amber-300 text-[11px] font-mono">· Sign in for 5 free runs/day</span>`;
      } else {
        trialText.innerHTML = `<span class="text-emerald-400 font-bold tracking-wide">${escapeHtml(this.user.organization || 'Research Lab')}</span> <span class="text-cyan-300 text-[11px] font-mono">· ${quota.runs_remaining} runs left (resets 3:00 PM IST)</span>`;
      }
    }
  }
}

export const clientAuth = new ClientAuthManager();


export async function resetTrialQuota() {
  try {
    if (!(await probeBackendHealth())) return;
    const res = await fetch('./api/reset-trial', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'X-Client-Fingerprint': getClientFingerprint(), 'X-BioNeMo-CSRF': '1' }
    });
    if (res.ok) {
      showToast('Demo quota reset. Ready to run discovery.');
      fetchTrialStatus();
    }
  } catch (e) {
    console.error('Reset error:', e);
  }
}

export async function fetchTrialStatus() {
  if (window.clientAuth) {
    await window.clientAuth.init();
  }
}

export function updateTrialUI(status) {
  if (window.clientAuth) {
    window.clientAuth.renderHUD();
  }
}


let activeDiscoveryController = null;

export async function runDiscovery() {
  if (state.isRunning) return;
  const backendUp = await probeBackendHealth();
  if (state.isRunning) return;

  const isOwnerSession = window.isOwner === true;

  if (backendUp && !clientAuth.isLoggedIn() && !isOwnerSession) {
    clientAuth.pendingAction = 'discovery';
    openAuthModal('Please sign in or register to access the free trial discovery pipeline (5 runs/day).');
    return;
  }

  if (backendUp && clientAuth.isLoggedIn() && !isOwnerSession) {
    const quota = clientAuth.getQuota();
    if (quota.runs_remaining <= 0) {
      openQuotaModal();
      return;
    }
  }

  const targetSelect = document.getElementById('targetSelect');
  let target = targetSelect ? targetSelect.value : '7RPZ';
  const targetTab = state.currentTargetTab || 'presets';
  if (targetTab === 'esmfold') {
    const rawSeq = document.getElementById('esmfoldSeqInput')?.value || state.currentTargetSeq || '';
    const cleanSeq = rawSeq.replace(/^>.*$/gm, '').replace(/\s+/g, '').toUpperCase();
    if (!cleanSeq || cleanSeq.length < 10) {
      showToast('Please enter or load an amino acid sequence (at least 10 residues) for ESMFold.');
      return;
    }
    state.currentTargetSeq = cleanSeq;
    target = cleanSeq;
  } else if (targetTab === 'rcsb') {
    target = (document.getElementById('customTargetInput')?.value || '').trim() || '7RPZ';
  }

  state.isRunning = true;
  state.currentLeads = [];
  state.currentSelectedLead = null;
  let authBlocked = false;

  const candidateSlider = document.getElementById('candidateSlider');
  const candidates = candidateSlider ? parseInt(candidateSlider.value, 10) : 12;
  const info = TARGETS[target] || (targetTab === 'esmfold'
    ? {
        name: `ESMFold Target (${target.length} aa)`,
        pdb: 'DE NOVO',
        pocket: 'Predicted Binding Pocket',
        mutant: 'De Novo',
        color: '#10B981',
        ligandName: 'DE-NOVO',
        pocketResidues: state.currentTargetPocketResidues || [],
        isCustomUnseen: true
      }
    : (targetTab === 'rcsb'
      ? {
          name: `RCSB Target (${target})`,
          pdb: target,
          indication: 'Custom RCSB Complex',
          pocket: 'User-Specified Binding Pocket',
          mutant: '—',
          color: '#06B6D4',
          pocketResidues: state.currentTargetPocketResidues || [],
          isCustomUnseen: true
        }
      : (TARGETS['7RPZ'] || {
          name: target,
          pdb: target,
          indication: 'Target Screening',
          pocket: 'Active Binding Pocket',
          mutant: '—',
          color: '#10B981',
          pocketResidues: []
        })));
  const safeTargetDisplay = escapeHtml(info.name || target);
  const safePdbDisplay = escapeHtml(info.pdb || target);
  const safePocketDisplay = escapeHtml(info.pocket || 'Binding Pocket');

  ['kpiAffinity', 'kpiQed', 'kpiScreened', 'kpiPareto'].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.textContent = '…';
  });
  document.getElementById('agentLog').replaceChildren();
  document.getElementById('leadsContainer').innerHTML = '<div class="text-center text-gray-600 text-xs py-4">Preparing autonomous discovery pipeline...</div>';
  resetAgents();
  document.getElementById('progressBar').style.width = '5%';
  const streamDotStart = document.getElementById('streamDot');
  if (streamDotStart) streamDotStart.style.background = '#10B981';
  document.getElementById('runBtn').disabled = true;
  document.getElementById('runLabel').textContent = 'Running Pipeline...';

  if (activeDiscoveryController) {
    activeDiscoveryController.abort();
  }
  const abortController = new AbortController();
  activeDiscoveryController = abortController;
  let streamedDialogues = [];

  try {
    let backendData = null;
    let hasBackendResponse = false;
    if (backendUp) {
      const headers = {
        'Content-Type': 'application/json',
        'X-Client-Fingerprint': getClientFingerprint(),
        'X-BioNeMo-CSRF': '1'
      };

      const res = await fetch('./api/stream', {
        method: 'POST',
        credentials: 'same-origin',
        headers,
        body: JSON.stringify({ target, candidates }),
        signal: abortController.signal
      });

      if (res.status === 401) {
        authBlocked = true;
        const streamDot401 = document.getElementById('streamDot');
        if (streamDot401) streamDot401.style.background = '#ef4444';
        openAuthModal('Session authentication required before launching a discovery run.');
        return;
      }

      if (res.status === 403 || res.status === 429) {
        authBlocked = true;
        const errData = await res.json().catch(() => ({}));
        const streamDot429 = document.getElementById('streamDot');
        if (streamDot429) streamDot429.style.background = '#ef4444';
        updateTrialUI({ runs_used: errData.runs_used || 5, runs_remaining: 0, is_locked: true, max_runs: 5 });
        showToast(errData.message || 'Daily quota limit exceeded.');
        return;
      }

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.message || `Backend error (HTTP ${res.status})`);
      }

      const contentType = res.headers.get('content-type') || '';
      if (contentType.includes('text/event-stream') && res.body) {
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let stepCount = 0;

        const processSseFrame = (frame) => {
          const dataLines = frame
            .split(/\r?\n/)
            .filter(l => l.startsWith('data:'))
            .map(l => l.slice(5).trim());
          if (dataLines.length === 0) return;

          const payloadStr = dataLines.join('\n');
          if (!payloadStr || payloadStr === '[DONE]') return;

          let evt;
          try {
            evt = JSON.parse(payloadStr);
          } catch (parseErr) {
            console.warn('Skipping malformed SSE JSON frame:', parseErr);
            return;
          }
          if (!evt || typeof evt !== 'object') return;

          if (evt.event === 'stream_ready') {
            document.getElementById('progressBar').style.width = '12%';
          } else if (evt.event === 'council_message') {
            stepCount += 1;
            streamedDialogues.push(evt);
            document.getElementById('progressBar').style.width = `${Math.min(88, 15 + stepCount * 10)}%`;
            logEntry('', evt.persona_name || 'Council Agent', evt.intent || 'UPDATE', escapeHtml(evt.content || ''), info.color || '#76b900');
          } else if (evt.event === 'campaign_error') {
            throw new Error(evt.message || 'Campaign execution failed');
          } else if (evt.event === 'campaign_complete') {
            backendData = evt;
          }
        };

        while (true) {
          const { value, done } = await reader.read();
          if (done) {
            buffer += decoder.decode();
            break;
          }
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split(/\r?\n\r?\n/);
          buffer = frames.pop() || '';
          for (const frame of frames) {
            processSseFrame(frame);
          }
        }
        if (buffer.trim()) {
          for (const frame of buffer.split(/\r?\n\r?\n/)) {
            if (frame.trim()) processSseFrame(frame);
          }
        }
      } else {
        backendData = await res.json();
      }

      if (backendData) {
        hasBackendResponse = true;
        if (clientAuth.isLoggedIn() && !isOwnerSession) {
          clientAuth.consumeRun();
        }
        if (backendData.trial_status) {
          updateTrialUI(backendData.trial_status);
        }
        if (Array.isArray(backendData.leads)) {
          state.currentLeads = backendData.leads.map(l => ({
            ...l,
            affinity: l.binding_affinity !== undefined ? l.binding_affinity : (l.affinity ?? null),
            verdict: l.admet_verdict || l.verdict || 'PASS',
            pareto: l.is_pareto !== undefined ? l.is_pareto : (l.pareto || false)
          }));
          state.currentTargetPdbText = backendData.target_pdb || state.currentTargetPdbText;
          state.currentTargetPocketResidues = backendData.pocket_residues || state.currentTargetPocketResidues;
          state.currentTargetIsEsmfold = backendData.is_esmfold || false;
          state.currentTargetMeanPlddt = backendData.mean_plddt || 0.0;
        }
      }
    }

  // 1. Resolve active leads from backend, or curated static preset (ZERO fabricated metrics for unseen targets)
  let activeProvenance = null;
  let customStaticBlocked = false;
  if (!hasBackendResponse) {
    const matchedPreset = TARGET_PRESETS && (
      TARGET_PRESETS.getTarget(info.pdb) ||
      TARGET_PRESETS.all.find(t => t.pdbId === info.pdb || t.name === info.name)
    );

    if (info.isCustomUnseen || !matchedPreset) {
      customStaticBlocked = true;
      state.currentLeads = [];
      activeProvenance = {
        mode: 'STATIC_REQUIRES_LOCAL_BACKEND',
        provenance: 'SIMULATED',
        backend_host: window.location.hostname || 'localhost',
        target_pdb: info.pdb,
        target_name: info.name,
        contact_residues: [],
        timestamp_utc: new Date().toISOString(),
        notice: 'Static GitHub Pages demo — start local FastAPI backend (python serve_cockpit.py) to dock arbitrary RCSB/ESMFold targets.'
      };
    } else {
      const targetPreset = matchedPreset;
      const ligandClean = (targetPreset.ligandName || info.ligandName || 'LEAD').toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 11) || 'CANDIDATE';
      const baseAffinity = targetPreset.affinity?.delta_g_kcal_mol ?? info.affinity?.delta_g_kcal_mol ?? -9.5;
      const baseResidues = (targetPreset.pocketResidues && targetPreset.pocketResidues.length > 0)
        ? targetPreset.pocketResidues
        : ['Lys100', 'Asp105', 'Glu110'];
      const refSmiles = targetPreset.referenceSmiles || info.referenceSmiles || 'CC(=O)Nc1ccc(O)cc1';
      const baseMw = targetPreset.admet?.mw_da ?? info.admet?.mw_da ?? 420.0;
      const baseLogp = targetPreset.admet?.logp ?? info.admet?.logp ?? 2.8;

    const sarAffOffsets = [0, 0.34, 0.72, -0.18, 1.05, 0.56, 1.48, 0.89, 1.92, 1.35];
    const sarQedOffsets = [0.02, 0.058, 0.085, -0.042, 0.031, -0.075, -0.125, -0.018, -0.195, -0.092];
    const simLeads = [];
    const requestedCandidates = Number.isFinite(candidates) ? candidates : 10;
    const count = Math.min(Math.max(requestedCandidates, 1), 10);
    if (requestedCandidates > 10) {
      showToast('Offline static demo caps simulation at 10 candidates (start local backend for up to 20).');
    }
    for (let idx = 0; idx < count; idx++) {
      const numStr = String(idx + 1).padStart(2, '0');
      const leadId = `${ligandClean}-SIM-${numStr}`;
      const affOffset = sarAffOffsets[idx] ?? Math.round((idx * 0.25) * 100) / 100;
      const affinity = Math.round((baseAffinity + affOffset) * 100) / 100;
      const qed = Math.round(Math.max(0.32, Math.min(0.91, 0.72 + (sarQedOffsets[idx] ?? -idx * 0.02))) * 1000) / 1000;
      const mw = Math.round((baseMw + (idx % 2 === 0 ? idx * 6.4 : -idx * 4.1)) * 10) / 10;
      const logp = Math.round((baseLogp + ((idx % 3) - 1) * 0.34) * 100) / 100;
      const sascore = Math.round((2.2 + ((idx * 37) % 19) * 0.08) * 100) / 100;
      const isPareto = false;
      const verdict = idx === count - 1 && count > 5 ? 'FLAGGED' : 'PASS';

      const mockValidation = {
        passes_all: true,
        bond_geometry_pass: true,
        intra_clash_pass: true,
        receptor_clash_pass: true,
        planarity_pass: true,
        strain_pass: true,
        receptor_clash_count: 0,
        intra_clash_count: 0,
        max_planarity_dev_a: 0.012,
        strain_energy_kcal_mol: 1.4,
        covalent_proximity: false
      };
      const mockContacts = [
        {
          type: 'H-Bond',
          residue: baseResidues[0] || 'Asp12',
          chain: 'A',
          atom_label: 'OD1',
          lig_atom_label: 'N1',
          distance_a: 2.84,
          angle_deg: 164.0,
          lig_coords: [0.0, 0.0, 0.0],
          rec_coords: [1.6, 1.4, 1.8]
        }
      ];

      simLeads.push({
        id: leadId,
        smiles: refSmiles,
        affinity: affinity,
        binding_affinity: affinity,
        qed: qed,
        mw: mw,
        logp: logp,
        sascore: sascore,
        verdict: verdict,
        admet_verdict: verdict,
        pains_alerts: [],
        brenk_alerts: verdict === 'FLAGGED' ? ['brenk_alert_simulated'] : [],
        gi_absorption_high: true,
        bbb_permeable: idx % 2 === 0,
        is_salt_desalted: false,
        pareto: isPareto,
        is_pareto: isPareto,
        round: idx < 3 ? 1 : 2,
        provenance: 'SIMULATED',
        is_simulated: true,
        pose_validation: mockValidation,
        interaction_contacts: mockContacts,
        poses: [
          {
            rank: 1,
            confidence_score: -0.35,
            predicted_affinity_kcal_mol: affinity,
            rmsd: 0.0,
            sdf_data: '',
            provenance: 'UNBOUND_MOCK',
            interaction_contacts: mockContacts
          }
        ],
        contact_residues: baseResidues.slice(0, 3).join(', ')
      });
    }
    simLeads.sort((a, b) => a.affinity - b.affinity);
    let maxQed = -Infinity;
    for (const lead of simLeads) {
      if (lead.qed > maxQed) {
        lead.pareto = true;
        lead.is_pareto = true;
        maxQed = lead.qed;
      }
    }
    state.currentLeads = simLeads;

    const capSuffix = requestedCandidates > 10
      ? ` Static demo capped at 10 simulated candidates (requested ${requestedCandidates}; run local backend for up to 20).`
      : '';
    activeProvenance = {
      mode: 'OFFLINE_DEMO',
      provenance: 'SIMULATED',
      backend_host: window.location.hostname || 'localhost',
      target_pdb: info.pdb,
      target_name: info.name,
      contact_residues: baseResidues.slice(0, 3),
      timestamp_utc: new Date().toISOString(),
      notice: `Executed in offline client simulation mode (Illustrative).${capSuffix}`
    };
    }
  } else {
    activeProvenance = backendData?.provenance || {
      mode: 'HEURISTIC_SIMULATION',
      provenance: 'SIMULATED',
      backend_host: window.location.hostname || '127.0.0.1',
      timestamp_utc: new Date().toISOString()
    };
  }

  // Update Provenance Banner
  updateProvenanceBanner(activeProvenance);

  if (customStaticBlocked) {
    const blockedRun = {
      target: info.name || target,
      pdbId: info.pdb,
      screenedCount: 0,
      passedCount: 0,
      flaggedCount: 0,
      dockedCount: 0,
      paretoCount: 0,
      leads: [],
      topLead: null,
      provenance: activeProvenance,
      timestamp: new Date().toISOString()
    };
    state.activeRunResult = blockedRun;
    if (typeof window !== 'undefined') {
      window.activeRunResult = blockedRun;
    }
    updateProvenanceBanner(activeProvenance);
    ['kpiAffinity', 'kpiQed', 'kpiScreened', 'kpiPareto'].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.textContent = '—';
    });
    logEntry('', 'Target Router', 'LIVE_BACKEND_REQUIRED', `Static GitHub Pages demo — start local FastAPI backend (<code class="font-mono">python serve_cockpit.py</code>) to dock arbitrary RCSB/ESMFold target <strong style="color:${info.color}">${safeTargetDisplay}</strong>.`, '#f59e0b');
    showToast('Live local backend required for custom target docking.');
    renderLeads();
    renderPareto();
    return;
  }

  // 2. Establish Unified Run Result (Single Source of Truth)
  const leads = state.currentLeads || [];
  const screenedCount = leads.length;
  const passedCount = leads.filter(l => l.verdict === 'PASS' || l.admet_verdict === 'PASS').length;
  const flaggedCount = leads.length - passedCount;
  const paretoCount = leads.filter(l => l.pareto || l.is_pareto).length;
  const topLead = leads[0] || { id: 'NONE', affinity: null, qed: null, mw: null, sascore: null };

  const simRetroPlan = {
    num_steps: 2,
    feasibility: 'BRICS Retrosynthetic Disconnections (2 steps — Heuristic Demo)',
    is_convergent: true,
    starting_materials: ['Heuristic Terminal Fragment A', 'Heuristic Terminal Fragment B'],
    route_tree: {
      smiles: topLead.smiles || info.referenceSmiles || 'CC(=O)Nc1ccc(O)cc1',
      depth: 0,
      reaction_type: 'Amide / Cross-Coupling',
      reagents: ['HATU', 'DIPEA'],
      status: 'Disconnection Step',
      children: [
        {
          smiles: 'c1ccc(N)cc1',
          depth: 1,
          reaction_type: 'Terminal Building Block',
          reagents: [],
          status: 'Heuristic Terminal Fragment',
          children: []
        },
        {
          smiles: 'CC(=O)O',
          depth: 1,
          reaction_type: 'Terminal Building Block',
          reagents: [],
          status: 'Heuristic Terminal Fragment',
          children: []
        }
      ]
    }
  };

  const runId = backendData?.run_id || `run-${Date.now()}`;
  state.runId = runId;
  state.leadBaselines.clear();
  state.selectedLeadId = leads[0]?.id || null;
  state.selectedPoseIndex = 0;
  state.leadRevision = 0;

  const runResult = {
    runId: runId,
    target: info.name || target,
    pdbId: info.pdb,
    screenedCount: screenedCount,
    passedCount: passedCount,
    flaggedCount: flaggedCount,
    dockedCount: screenedCount,
    paretoCount: paretoCount,
    leads: leads,
    topLead: topLead,
    retrosynthesis: backendData?.retrosynthesis || simRetroPlan,
    provenance: activeProvenance,
    council_provenance: backendData?.council_provenance || null,
    timestamp: new Date().toISOString()
  };
  state.activeRunResult = runResult;
  if (typeof window !== 'undefined') {
    window.activeRunResult = runResult;
  }

  const setProgress = (p) => {
    document.getElementById('progressBar').style.width = p + '%';
  };

  // ─ Stage 1: Target Scout ─
  
  if (backendData && backendData.council_dialogues && backendData.council_dialogues.length > 0 && streamedDialogues.length === 0) {
    document.getElementById('agentLog').replaceChildren();
    for (const d of backendData.council_dialogues) {
      const isVeto = d.intent === 'VETO';
      const isClear = d.intent === 'CLEARANCE';
      const isConsensus = d.intent === 'CONSENSUS';
      const badgeColor = isVeto ? 'var(--color-crimson-fail)' : isClear ? 'var(--color-signal-green)' : isConsensus ? 'var(--color-amber-warn)' : 'var(--color-ink-muted)';
      const entry = document.createElement('div');
      entry.className = 'timeline-row text-xs';
      entry.innerHTML = `
        <div class="flex items-baseline justify-between gap-2 mb-0.5">
          <div class="flex items-baseline gap-2 min-w-0">
            <span class="font-medium text-ink-primary">${escapeHtml(d.persona || 'Agent')}</span>
            <span class="font-mono text-[11px]" style="color:${badgeColor};">${escapeHtml(d.intent)}</span>
          </div>
          <span class="text-[11px] text-ink-muted font-mono shrink-0">${escapeHtml(d.time || '')}</span>
        </div>
        <div class="leading-relaxed text-ink-secondary">${escapeHtml(d.content)}</div>
      `;
      document.getElementById('agentLog').appendChild(entry);
    }
  }

  const telemetryDetails = document.getElementById('councilTelemetryDetails');
  const telemetryBody = document.getElementById('councilTelemetryBody');
  if (telemetryDetails && telemetryBody) {
    const cp = backendData?.council_provenance || null;
    if (cp && typeof cp === 'object') {
      telemetryDetails.classList.remove('hidden');
      const rows = [
        `Mode: ${cp.mode || 'UNKNOWN'}`,
        `Live turns: ${cp.live_turns ?? 0}`,
        `Unverified turns: ${cp.unverified_turns ?? 0}`,
        `Fallback turns: ${cp.fallback_turns ?? 0}`
      ];
      if (cp.model) rows.push(`Model: ${cp.model}`);
      const turnSources = Array.isArray(backendData?.council_dialogues)
        ? Array.from(new Set(backendData.council_dialogues.map(d => d.reasoning_source).filter(Boolean)))
        : [];
      if (turnSources.length > 0) rows.push(`Reasoning sources: ${turnSources.join(', ')}`);
      telemetryBody.textContent = '';
      rows.forEach((line) => {
        const div = document.createElement('div');
        div.textContent = line;
        telemetryBody.appendChild(div);
      });
    } else {
      telemetryDetails.classList.add('hidden');
      telemetryDetails.open = false;
      telemetryBody.textContent = '';
    }
  }

  if (streamedDialogues.length > 0) {
    setAgent('scout', 'done', `Resolved → ${info.pdb}`);
    setAgent('chemist', 'done', `${runResult.screenedCount} molecules generated`);
    setAgent('admet', 'done', `${runResult.passedCount} PASS, ${runResult.flaggedCount} FLAGGED`);
    setAgent('docking', 'done', typeof runResult.topLead?.affinity === 'number' ? `Top: ${runResult.topLead.affinity} kcal/mol` : 'Complete');
    setAgent('pi', 'done', `${runResult.paretoCount} Pareto leads`);
    setProgress(100);
  } else if (hasBackendResponse && leads.length === 0) {
    setAgent('scout', 'done', `Resolved → ${info.pdb}`);
    setAgent('chemist', 'done', '0 candidates retained');
    setAgent('admet', 'done', '0 PASS, 0 FLAGGED');
    setAgent('docking', 'done', 'No poses ranked');
    setAgent('pi', 'done', '0 Pareto leads');
    logEntry('', 'Discovery Router', 'EMPTY_RESULT', 'Backend returned 0 candidates for this query/filter.', '#f59e0b');
    setProgress(100);
  } else {
    setAgent('scout', 'running', 'Resolving target...');
    await sleep(220);
    logEntry('', 'Target profiler', 'Target lookup', `Resolved <strong>${safeTargetDisplay}</strong> → PDB:${safePdbDisplay}. Pocket: ${safePocketDisplay}. Variant: ${info.mutant !== '—' ? escapeHtml(info.mutant) : 'none annotated'}.`, 'var(--color-ink-primary)');
    setAgent('scout', 'done', `Resolved → ${info.pdb}`);
    setProgress(20);

    setAgent('chemist', 'running', 'Generating analogs...');
    await sleep(240);
    logEntry('', 'Analog generator', 'Simulated analogs', `Illustrative client analog series seeded from reference ligand. Generated ${runResult.screenedCount} simulated derivatives.`, 'var(--color-ink-primary)');
    setAgent('chemist', 'done', `${runResult.screenedCount} simulated leads`);
    setProgress(40);

    setAgent('admet', 'running', 'Screening ADMET...');
    await sleep(220);
    logEntry('', 'ADMET screen', 'MedChem checks', `Illustrative ADMET summary: ${runResult.passedCount} PASS + ${runResult.flaggedCount} FLAGGED across Lipinski Ro5, Veber criteria, and alert checks.`, 'var(--color-amber-warn)');
    setAgent('admet', 'done', `${runResult.passedCount} PASS, ${runResult.flaggedCount} FLAGGED`);
    setProgress(60);

    setAgent('docking', 'running', 'Simulating poses...');
    await sleep(240);
    const contacts = (info.pocketResidues && info.pocketResidues.length > 0)
      ? escapeHtml(info.pocketResidues.slice(0, 3).join(', '))
      : 'Active site interaction residues';
    logEntry('', 'Pose docking', 'Illustrative docking', `Simulated conformer preview for ${runResult.dockedCount} leads into <strong>${safeTargetDisplay}</strong> (${safePdbDisplay}). Top lead: <strong>${escapeHtml(runResult.topLead.id)}</strong> ΔG = <strong>${runResult.topLead.affinity ?? '—'} kcal/mol</strong>. Contacts: ${contacts}.`, 'var(--color-amber-warn)');
    setAgent('docking', 'done', `Top: ${runResult.topLead.affinity ?? '—'} kcal/mol`);
    setProgress(80);

    setAgent('pi', 'running', 'Ranking Pareto...');
    await sleep(220);
    logEntry('', 'Pareto ranker', 'Pareto ranking', `Multi-objective frontier computed across ${runResult.dockedCount} simulated leads. Identified <strong>${runResult.paretoCount} non-dominated</strong> candidates. Top nomination: <strong>${escapeHtml(runResult.topLead.id)}</strong> (ΔG=${runResult.topLead.affinity ?? '—'}, QED=${runResult.topLead.qed ?? '—'}).`, 'var(--color-signal-green)');
    setAgent('pi', 'done', `${runResult.paretoCount} Pareto leads`);
    setProgress(100);
  }

  const kpiAff = document.getElementById('kpiAffinity');
  if (kpiAff) kpiAff.textContent = typeof runResult.topLead?.affinity === 'number' ? runResult.topLead.affinity.toFixed(2) : '—';
  const kpiQed = document.getElementById('kpiQed');
  if (kpiQed) kpiQed.textContent = typeof runResult.topLead?.qed === 'number' ? runResult.topLead.qed.toFixed(3) : '—';
  const kpiSc = document.getElementById('kpiScreened');
  if (kpiSc) kpiSc.textContent = runResult.screenedCount;
  const kpiPar = document.getElementById('kpiPareto');
  if (kpiPar) kpiPar.textContent = runResult.paretoCount;

  renderLeads();
  pushRunHistory(runResult);
  renderRunHistoryStrip();
  try {
    renderPareto();
  } catch (chartErr) {
    console.warn('Pareto chart render warning:', chartErr);
  }
  } catch (err) {
    if (err && err.name === 'AbortError') return;
    console.error('Autonomous Discovery Execution Error:', err);
    const streamDotErr = document.getElementById('streamDot');
    if (streamDotErr) streamDotErr.style.background = '#ef4444';
    const leadsContainerEl = document.getElementById('leadsContainer');
    if (leadsContainerEl) {
      leadsContainerEl.innerHTML = `<div class="p-4 rounded-xl border text-xs text-center" style="background: var(--color-crimson-fail-tint); border-color: rgba(220, 38, 38, 0.4); color: var(--color-crimson-fail);">Discovery execution failed: ${escapeHtml(err.message || 'Server error')}. Click Retry to run again.</div>`;
    }
    showToast(`Discovery error: ${err.message || 'Execution failed'}`);
  } finally {
    state.isRunning = false;
    activeDiscoveryController = null;

    const btn = document.getElementById('runBtn');
    if (btn) {
      btn.disabled = false;
    }
    if (!authBlocked) {
      const dot = document.getElementById('streamDot');
      if (dot && dot.style.background !== 'rgb(239, 68, 68)') {
        dot.style.background = '#76b900';
      }
      clientAuth.renderHUD();
    }
  }
}
window.runDiscovery = runDiscovery;
window.runCampaign = runDiscovery;

