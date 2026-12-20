/**
 * CSP-compliant top-frame navigation guard shared by index.html and cockpit.html.
 */
(function () {
  'use strict';

  if (window.top !== window.self) {
    try {
      window.top.location = window.self.location;
    } catch (_) {
      document.documentElement.textContent = '';
    }
  }
})();
