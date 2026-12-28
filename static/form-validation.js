/* Keep native :user-invalid feedback in sync with assistive-technology state. */
(function () {
  'use strict';

  try {
    if (!window.CSS || typeof window.CSS.supports !== 'function' || !window.CSS.supports('selector(:user-invalid)')) return;
  } catch (_) {
    return;
  }

  const fields = Array.from(document.querySelectorAll('.validation-field[data-error]'));
  if (!fields.length) return;

  const announcer = document.createElement('div');
  announcer.className = 'form-validation-announcer';
  announcer.setAttribute('aria-live', 'polite');
  announcer.setAttribute('aria-atomic', 'true');
  document.body.append(announcer);

  const flagged = new WeakSet();
  const announced = new WeakSet();
  let announceTimer = null;
  let announcedField = null;

  function linkError(field, shown) {
    const errorId = field.dataset.error;
    const ids = (field.getAttribute('aria-describedby') || '')
      .split(/\s+/)
      .filter(function (id) { return id && id !== errorId; });
    if (shown && errorId) ids.push(errorId);
    if (ids.length) field.setAttribute('aria-describedby', ids.join(' '));
    else field.removeAttribute('aria-describedby');
  }

  function labelText(field) {
    const label = field.labels && field.labels[0];
    if (!label) return '';
    const copy = label.cloneNode(true);
    copy.querySelectorAll('.validation-error, .requirement-required, .requirement-optional, [aria-hidden="true"]')
      .forEach(function (node) { node.remove(); });
    return copy.textContent.replace(/\s+/g, ' ').trim();
  }

  function announceError(field) {
    const error = document.getElementById(field.dataset.error);
    if (!error) return;
    const label = labelText(field);
    const message = error.textContent.replace(/\s+/g, ' ').trim();
    clearTimeout(announceTimer);
    announcer.textContent = '';
    announcedField = field;
    announceTimer = setTimeout(function () {
      announcer.textContent = (label ? label + ': ' : '') + message;
    }, 500);
  }

  function syncField(field, shouldAnnounce) {
    if (!field || !field.matches || !field.matches('.validation-field[data-error]')) return;
    const invalid = field.matches(':user-invalid');
    if (invalid) {
      field.setAttribute('aria-invalid', 'true');
      linkError(field, true);
      flagged.add(field);
      if (shouldAnnounce && !announced.has(field)) {
        announceError(field);
        announced.add(field);
      }
    } else if (flagged.has(field) || field.getAttribute('aria-invalid') !== 'true') {
      field.setAttribute('aria-invalid', 'false');
      linkError(field, false);
      flagged.delete(field);
      announced.delete(field);
      if (announcedField === field) {
        clearTimeout(announceTimer);
        announcer.textContent = '';
        announcedField = null;
      }
    }
  }

  fields.forEach(function (field) {
    if (field.getAttribute('aria-invalid') !== 'true') field.setAttribute('aria-invalid', 'false');
    syncField(field, false);
  });

  document.addEventListener('blur', function (event) {
    syncField(event.target, true);
  }, true);
  document.addEventListener('input', function (event) {
    syncField(event.target, false);
  });
  document.addEventListener('change', function (event) {
    syncField(event.target, true);
  }, true);
  document.addEventListener('invalid', function (event) {
    // Native submission focuses the first invalid field, which reads its linked error.
    announced.add(event.target);
    syncField(event.target, false);
  }, true);
  document.addEventListener('reset', function (event) {
    setTimeout(function () {
      Array.from(event.target.elements || []).forEach(function (field) {
        syncField(field, false);
      });
    }, 0);
  }, true);
})();
