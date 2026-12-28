/* ============================================================================
   Livefile reading settings.

   Two independent choices plus a text zoom, applied immediately to the shell
   body and the document iframe:

     page_width   standard | wide | full
     text_width   narrow | standard | wide
     content_zoom 80..160 in steps of 10

   A signed-in reader persists through POST /api/preferences with a partial
   body (one field per request), so a page-width change never overwrites the
   theme, text width or zoom. Anonymous readers fall back to localStorage.

   Only the iframe document is visually scaled. The shell body records the same
   data attributes for consistency, but no shell rule consumes them, so the
   outline, comments panel and topbar never zoom.
   ========================================================================== */
(function () {
  'use strict';

  var PAGE_WIDTHS = ['standard', 'wide', 'full'];
  var TEXT_WIDTHS = ['narrow', 'standard', 'wide', 'full'];
  var ZOOMS = [80, 90, 100, 110, 120, 130, 140, 150, 160];
  var DEFAULTS = {page_width: 'standard', text_width: 'full', content_zoom: 100};
  var STORAGE_KEYS = {
    page_width: 'lan-reader-page-width',
    text_width: 'lan-reader-text-width',
    content_zoom: 'lan-reader-content-zoom'
  };

  function normalize(value, choices) {
    return choices.indexOf(value) >= 0 ? value : null;
  }

  function normalizeZoom(value) {
    var zoom = Number(value);
    return ZOOMS.indexOf(zoom) >= 0 ? zoom : null;
  }

  function isSso() {
    var meta = document.querySelector('meta[name="livefile-account"]');
    return Boolean(meta && meta.getAttribute('content') === '1');
  }

  function readStorage(key) {
    try {
      return window.localStorage.getItem(key);
    } catch (_) {
      return null;
    }
  }

  function writeStorage(key, value) {
    try {
      window.localStorage.setItem(key, String(value));
    } catch (_) {}
  }

  function basePath() {
    var meta = document.querySelector('meta[name="livefile-base"]');
    var base = meta ? (meta.getAttribute('content') || '') : '';
    if (!base || base === '/') return '';
    if (base.charAt(0) !== '/') base = '/' + base;
    return base.replace(/\/+$/, '');
  }

  function announce(name, detail) {
    try {
      document.dispatchEvent(new CustomEvent(name, {detail: detail}));
    } catch (_) {}
  }

  function postPreference(field, value) {
    var body = {};
    body[field] = value;
    var request;
    try {
      request = window.fetch(basePath() + '/api/preferences', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)
      });
    } catch (error) {
      announce('livefile-preference-error', {field: field, value: value, error: error});
      return;
    }
    if (!request || typeof request.then !== 'function') {
      announce('livefile-preference-error', {field: field, value: value, error: new Error('fetch unavailable')});
      return;
    }
    request.then(function (response) {
      if (!response || !response.ok) {
        throw new Error('HTTP ' + (response ? response.status : '?'));
      }
      announce('livefile-preference-saved', {field: field, value: value});
    }).catch(function (error) {
      announce('livefile-preference-error', {field: field, value: value, error: error});
    });
  }

  function initialPreferences() {
    var prefs = {
      page_width: normalize(document.body.getAttribute('data-page-width'), PAGE_WIDTHS) || DEFAULTS.page_width,
      text_width: normalize(document.body.getAttribute('data-text-width'), TEXT_WIDTHS) || DEFAULTS.text_width,
      content_zoom: normalizeZoom(document.body.getAttribute('data-content-zoom')) || DEFAULTS.content_zoom
    };
    if (!isSso()) {
      prefs.page_width = normalize(readStorage(STORAGE_KEYS.page_width), PAGE_WIDTHS) || prefs.page_width;
      prefs.text_width = normalize(readStorage(STORAGE_KEYS.text_width), TEXT_WIDTHS) || prefs.text_width;
      prefs.content_zoom = normalizeZoom(readStorage(STORAGE_KEYS.content_zoom)) || prefs.content_zoom;
    }
    return prefs;
  }

  var prefs = null;
  var pageSelect = null;
  var textSelect = null;
  var zoomLevel = null;
  var zoomOut = null;
  var zoomIn = null;
  var frame = null;

  function setAttributes(target, values) {
    if (!target) return;
    target.setAttribute('data-page-width', values.page_width);
    target.setAttribute('data-text-width', values.text_width);
    target.setAttribute('data-content-zoom', String(values.content_zoom));
  }

  function frameDocument() {
    if (!frame) return null;
    try {
      return frame.contentDocument || null;
    } catch (_) {
      return null;
    }
  }

  function syncFrame() {
    var doc = frameDocument();
    if (!doc) return;
    setAttributes(doc.documentElement, prefs);
    if (doc.body) setAttributes(doc.body, prefs);
  }

  function updateControls() {
    if (pageSelect) pageSelect.value = prefs.page_width;
    if (textSelect) textSelect.value = prefs.text_width;
    if (zoomLevel) zoomLevel.textContent = prefs.content_zoom + '%';
    if (zoomOut) zoomOut.disabled = prefs.content_zoom <= ZOOMS[0];
    if (zoomIn) zoomIn.disabled = prefs.content_zoom >= ZOOMS[ZOOMS.length - 1];
  }

  function persist(fields) {
    if (isSso()) {
      fields.forEach(function (field) {
        postPreference(field, prefs[field]);
      });
      return;
    }
    fields.forEach(function (field) {
      writeStorage(STORAGE_KEYS[field], prefs[field]);
    });
  }

  function apply(changes, fields) {
    Object.keys(changes || {}).forEach(function (key) {
      if (key === 'content_zoom') prefs.content_zoom = changes[key];
      else prefs[key] = changes[key];
    });
    setAttributes(document.body, prefs);
    if (frame) setAttributes(frame, prefs);
    syncFrame();
    updateControls();
    if (fields && fields.length) persist(fields);
    return copy();
  }

  function copy() {
    return {
      page_width: prefs.page_width,
      text_width: prefs.text_width,
      content_zoom: prefs.content_zoom
    };
  }

  function stepZoom(delta) {
    var next = prefs.content_zoom + delta;
    if (next < ZOOMS[0]) next = ZOOMS[0];
    if (next > ZOOMS[ZOOMS.length - 1]) next = ZOOMS[ZOOMS.length - 1];
    if (next === prefs.content_zoom) return copy();
    return apply({content_zoom: next}, ['content_zoom']);
  }

  function resetZoom() {
    if (prefs.content_zoom === DEFAULTS.content_zoom) return copy();
    return apply({content_zoom: DEFAULTS.content_zoom}, ['content_zoom']);
  }

  function init() {
    prefs = initialPreferences();
    pageSelect = document.getElementById('reading-page-width');
    textSelect = document.getElementById('reading-text-width');
    zoomLevel = document.getElementById('reading-zoom-level');
    zoomOut = document.getElementById('reading-zoom-out');
    zoomIn = document.getElementById('reading-zoom-in');
    frame = document.getElementById('document-frame');

    if (pageSelect) {
      pageSelect.value = prefs.page_width;
      pageSelect.addEventListener('change', function () {
        var value = normalize(pageSelect.value, PAGE_WIDTHS);
        if (value) apply({page_width: value}, ['page_width']);
        else pageSelect.value = prefs.page_width;
      });
    }
    if (textSelect) {
      textSelect.value = prefs.text_width;
      textSelect.addEventListener('change', function () {
        var value = normalize(textSelect.value, TEXT_WIDTHS);
        if (value) apply({text_width: value}, ['text_width']);
        else textSelect.value = prefs.text_width;
      });
    }
    if (zoomOut) zoomOut.addEventListener('click', function () { stepZoom(-10); });
    if (zoomIn) zoomIn.addEventListener('click', function () { stepZoom(10); });
    if (zoomLevel) zoomLevel.addEventListener('click', resetZoom);
    if (frame) frame.addEventListener('load', syncFrame);

    apply({}, null);
  }

  window.LivefileReadingSettings = {
    PAGE_WIDTHS: PAGE_WIDTHS.slice(),
    TEXT_WIDTHS: TEXT_WIDTHS.slice(),
    ZOOMS: ZOOMS.slice(),
    getPreferences: function () { return prefs ? copy() : initialPreferences(); },
    apply: apply,
    stepZoom: stepZoom,
    resetZoom: resetZoom,
    syncFrame: syncFrame
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
