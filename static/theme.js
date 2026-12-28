/* ============================================================================
   Livefile theme controller (classic head script, no inline injection).

   Exposes window.LivefileTheme with:
     getTheme()                 -> current setting:
                                   auto|light|dark|vscode|tokyo|github|green|paper
     setTheme(theme)            -> validate, persist (localStorage + cookie), apply
     applyTheme(theme, persist) -> apply a theme, optionally persist it
     resolvedTheme(theme)       -> auto resolves to light/dark, others pass through

   Resolution priority: valid ?theme= > server meta preference (signed-in only) >
   localStorage 'lan-reader-theme' > cookie 'livefile-theme' > auto. Legacy
   light/dark storage keeps working. A signed-in reader's stored preference is
   written back through POST /api/preferences; anonymous readers keep
   localStorage and the cookie.

   The script runs synchronously in <head>, so it writes the root data-theme (and
   the cookie) before first paint. Each [data-theme-menu] host becomes a button
   plus a themed popup menu; the menu is keyboard accessible (arrow keys,
   Home/End, Escape) and every option previews its own palette through
   data-theme.
   ========================================================================== */
(function () {
  'use strict';

  var THEMES = ['auto', 'light', 'dark', 'vscode', 'tokyo', 'github', 'green', 'paper'];
  var LABELS = {
    auto: '跟随系统',
    light: '浅色',
    dark: '深色',
    vscode: 'VS Code 深色',
    tokyo: 'Tokyo Night',
    github: 'GitHub 深色',
    green: '护眼绿',
    paper: '纸张色'
  };
  var STORAGE_KEY = 'lan-reader-theme';
  var COOKIE_KEY = 'livefile-theme';
  var META_KEY = 'livefile-theme';
  var ACCOUNT_META_KEY = 'livefile-account';
  var LABEL = '主题';

  // Ranking/login pages have no <meta name="livefile-base">. Derive the mount
  // prefix from this script's own URL (/mount/static/theme.js) so the cookie
  // path stays correct behind a reverse proxy. currentScript is only set while
  // the head script runs, so capture it now.
  var SCRIPT_MOUNT = (function () {
    try {
      var script = document.currentScript;
      if (!script || !script.src) return null;
      var path = new URL(script.src, window.location.href).pathname;
      var marker = '/static/theme.js';
      var at = path.indexOf(marker);
      if (at < 0) return null;
      return path.slice(0, at) || '/';
    } catch (_) {
      return null;
    }
  })();

  function normalize(theme) {
    return THEMES.indexOf(theme) >= 0 ? theme : null;
  }

  function normalizeBase(base) {
    base = (base || '').trim();
    if (!base || base === '/') return '/';
    if (base.charAt(0) !== '/') base = '/' + base;
    base = base.replace(/\/+$/, '');
    return base || '/';
  }

  function basePath() {
    var meta = document.querySelector('meta[name="livefile-base"]');
    if (meta) return normalizeBase(meta.getAttribute('content'));
    return normalizeBase(SCRIPT_MOUNT || '');
  }

  function readCookie() {
    try {
      var parts = (document.cookie || '').split(';');
      for (var i = 0; i < parts.length; i++) {
        var pair = parts[i].trim();
        var eq = pair.indexOf('=');
        if (eq === -1) continue;
        if (pair.slice(0, eq) === COOKIE_KEY) {
          return decodeURIComponent(pair.slice(eq + 1));
        }
      }
    } catch (_) {}
    return null;
  }

  function writeCookie(theme) {
    try {
      var cookie = COOKIE_KEY + '=' + encodeURIComponent(theme) +
        '; path=' + basePath() + '; max-age=31536000; SameSite=Lax';
      document.cookie = cookie;
    } catch (_) {}
  }

  function readStorage() {
    try { return window.localStorage.getItem(STORAGE_KEY); } catch (_) { return null; }
  }

  function writeStorage(theme) {
    try { window.localStorage.setItem(STORAGE_KEY, theme); } catch (_) {}
  }

  function readUrl() {
    try {
      return new URLSearchParams(window.location.search).get('theme');
    } catch (_) {
      return null;
    }
  }

  function isSso() {
    var meta = document.querySelector('meta[name="' + ACCOUNT_META_KEY + '"]');
    return Boolean(meta && meta.getAttribute('content') === '1');
  }

  function readMetaPreference() {
    if (!isSso()) return null;
    var meta = document.querySelector('meta[name="' + META_KEY + '"]');
    return meta ? normalize(meta.getAttribute('content')) : null;
  }

  function writeMetaPreference(theme) {
    var meta = document.querySelector('meta[name="' + META_KEY + '"]');
    if (meta) meta.setAttribute('content', theme);
  }

  function preferencesEndpoint() {
    var base = basePath();
    return (base === '/' ? '' : base) + '/api/preferences';
  }

  function announcePreferenceError(field, error) {
    try {
      document.dispatchEvent(new CustomEvent('livefile-preference-error', {
        detail: {field: field, value: getTheme(), error: error}
      }));
    } catch (_) {}
  }

  function postPreference(field, value) {
    var body = {};
    body[field] = value;
    var request;
    try {
      request = window.fetch(preferencesEndpoint(), {
        method: 'POST',
        credentials: 'same-origin',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)
      });
    } catch (error) {
      announcePreferenceError(field, error);
      return;
    }
    if (!request || typeof request.then !== 'function') {
      announcePreferenceError(field, new Error('fetch unavailable'));
      return;
    }
    request.then(function (response) {
      if (!response || !response.ok) {
        throw new Error('HTTP ' + (response ? response.status : '?'));
      }
      try {
        document.dispatchEvent(new CustomEvent('livefile-preference-saved', {
          detail: {field: field, value: value}
        }));
      } catch (_) {}
    }).catch(function (error) {
      announcePreferenceError(field, error);
    });
  }

  function systemPrefersDark() {
    try {
      return Boolean(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
    } catch (_) {
      return false;
    }
  }

  function resolveTheme() {
    return normalize(readUrl()) || readMetaPreference() || normalize(readStorage()) ||
      normalize(readCookie()) || 'auto';
  }

  var currentTheme = null;

  function getTheme() {
    return currentTheme || resolveTheme();
  }

  function resolvedTheme(theme) {
    var setting = normalize(theme) || getTheme();
    if (setting === 'auto') return systemPrefersDark() ? 'dark' : 'light';
    return setting;
  }

  function setRoot(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    document.documentElement.dataset.theme = theme;
    if (document.body) document.body.dataset.theme = theme;
  }

  var menus = [];
  var documentClickBound = false;
  var resizeBound = false;

  function makeDots() {
    var dots = document.createElement('span');
    dots.className = 'lf-theme-dots';
    dots.setAttribute('aria-hidden', 'true');
    var variants = ['lf-theme-dot--canvas', 'lf-theme-dot--surface', 'lf-theme-dot--accent'];
    for (var i = 0; i < variants.length; i++) {
      var dot = document.createElement('span');
      dot.className = 'lf-theme-dot ' + variants[i];
      dots.appendChild(dot);
    }
    return dots;
  }

  function optionTheme(value) {
    // auto has no palette of its own; preview whatever it currently resolves to.
    return value === 'auto' ? resolvedTheme('auto') : value;
  }

  function syncMenus(theme) {
    var setting = normalize(theme) || getTheme();
    for (var i = 0; i < menus.length; i++) {
      var entry = menus[i];
      if (entry.current) entry.current.textContent = LABELS[setting];
      for (var j = 0; j < entry.options.length; j++) {
        var option = entry.options[j];
        var checked = option.value === setting;
        option.el.setAttribute('aria-checked', checked ? 'true' : 'false');
        option.el.setAttribute('data-theme', optionTheme(option.value));
        if (option.check) option.check.textContent = checked ? '\u2713' : '';
      }
    }
  }

  function closeMenu(entry, focusButton) {
    if (entry.open) {
      entry.open = false;
      entry.menu.hidden = true;
      entry.menu.classList.remove('is-open');
      entry.button.setAttribute('aria-expanded', 'false');
    }
    if (focusButton) entry.button.focus();
  }

  function positionMenu(entry) {
    // Keep the popup inside the viewport: anchor its right edge to the button,
    // then clamp to an 8px margin. The menu is absolutely positioned in CSS;
    // only the horizontal offset is set here.
    var picker = entry.button.parentNode;
    var viewport = document.documentElement.clientWidth || window.innerWidth || 0;
    var buttonRect = entry.button.getBoundingClientRect();
    var menuRect = entry.menu.getBoundingClientRect();
    var margin = 8;
    var left = buttonRect.left;
    if (left + menuRect.width > viewport - margin) left = viewport - margin - menuRect.width;
    if (left < margin) left = margin;
    var pickerRect = picker.getBoundingClientRect();
    entry.menu.style.left = (left - pickerRect.left) + 'px';
    entry.menu.style.right = 'auto';
  }

  function openMenu(entry) {
    for (var i = 0; i < menus.length; i++) {
      if (menus[i] !== entry) closeMenu(menus[i], false);
    }
    if (entry.open) return;
    entry.open = true;
    entry.menu.hidden = false;
    entry.menu.classList.add('is-open');
    entry.button.setAttribute('aria-expanded', 'true');
    positionMenu(entry);
    var target = entry.options[0] && entry.options[0].el;
    for (var j = 0; j < entry.options.length; j++) {
      if (entry.options[j].value === getTheme()) {
        target = entry.options[j].el;
        break;
      }
    }
    if (target) target.focus();
  }

  function onMenuKeydown(entry, event) {
    var key = event.key;
    var options = entry.options;
    var index = -1;
    for (var i = 0; i < options.length; i++) {
      if (options[i].el === document.activeElement) index = i;
    }
    var next = null;
    if (key === 'Escape') {
      event.preventDefault();
      closeMenu(entry, true);
      return;
    }
    if (key === 'ArrowDown') next = index < 0 ? 0 : (index + 1) % options.length;
    else if (key === 'ArrowUp') next = index < 0 ? options.length - 1 : (index - 1 + options.length) % options.length;
    else if (key === 'Home') next = 0;
    else if (key === 'End') next = options.length - 1;
    if (next === null || !options[next]) return;
    event.preventDefault();
    options[next].el.focus();
  }

  function onDocumentClick(event) {
    for (var i = 0; i < menus.length; i++) {
      var entry = menus[i];
      if (!entry.open) continue;
      if (entry.menu.contains(event.target) || entry.button.contains(event.target)) continue;
      closeMenu(entry, false);
    }
  }

  function buildMenu(host) {
    if (host.getAttribute('data-theme-menu-built') === '1') {
      syncMenus(getTheme());
      return host;
    }
    var picker = document.createElement('span');
    picker.className = 'lf-theme-picker';

    var button = document.createElement('button');
    button.type = 'button';
    button.id = host.id || 'theme-toggle';
    button.className = 'lf-theme-button';
    button.setAttribute('data-theme-menu', '');
    button.setAttribute('data-theme-menu-built', '1');
    button.setAttribute('aria-label', LABEL);
    button.setAttribute('aria-haspopup', 'menu');
    button.setAttribute('aria-expanded', 'false');
    button.appendChild(makeDots());
    var current = document.createElement('span');
    current.className = 'lf-theme-current';
    button.appendChild(current);
    var caret = document.createElement('span');
    caret.className = 'lf-theme-caret';
    caret.setAttribute('aria-hidden', 'true');
    button.appendChild(caret);

    var menu = document.createElement('div');
    menu.className = 'lf-theme-menu';
    menu.setAttribute('role', 'menu');
    menu.setAttribute('aria-label', LABEL);
    menu.hidden = true;

    var entry = {button: button, menu: menu, current: current, options: [], open: false};

    function addOption(value) {
      var option = document.createElement('button');
      option.type = 'button';
      option.className = 'lf-theme-option';
      option.setAttribute('role', 'menuitemradio');
      option.setAttribute('data-theme', optionTheme(value));
      option.setAttribute('data-theme-choice', value);
      option.setAttribute('aria-checked', 'false');
      option.appendChild(makeDots());
      var name = document.createElement('span');
      name.className = 'lf-theme-name';
      name.textContent = LABELS[value];
      option.appendChild(name);
      var check = document.createElement('span');
      check.className = 'lf-theme-check';
      check.setAttribute('aria-hidden', 'true');
      option.appendChild(check);
      option.addEventListener('click', function () {
        applyTheme(value, true);
        closeMenu(entry, true);
      });
      menu.appendChild(option);
      entry.options.push({value: value, el: option, check: check});
    }

    for (var i = 0; i < THEMES.length; i++) addOption(THEMES[i]);
    menu.addEventListener('keydown', function (event) { onMenuKeydown(entry, event); });
    button.addEventListener('click', function (event) {
      event.preventDefault();
      if (entry.open) closeMenu(entry, false);
      else openMenu(entry);
    });

    picker.appendChild(button);
    picker.appendChild(menu);
    if (!host.parentNode) return null;
    host.parentNode.replaceChild(picker, host);
    menus.push(entry);
    syncMenus(getTheme());
    return button;
  }

  function initMenus() {
    if (document.body) document.body.dataset.theme = getTheme();
    var hosts = document.querySelectorAll('[data-theme-menu]');
    for (var i = 0; i < hosts.length; i++) buildMenu(hosts[i]);
    syncMenus(getTheme());
    if (!documentClickBound) {
      document.addEventListener('click', onDocumentClick);
      documentClickBound = true;
    }
    if (!resizeBound) {
      window.addEventListener('resize', function () {
        for (var j = 0; j < menus.length; j++) {
          if (menus[j].open) positionMenu(menus[j]);
        }
      });
      resizeBound = true;
    }
  }

  function announce(theme) {
    try {
      document.dispatchEvent(new CustomEvent('livefile-theme-change', {
        detail: {theme: theme, resolved: resolvedTheme(theme)}
      }));
    } catch (_) {}
  }

  function applyTheme(theme, persist) {
    var setting = normalize(theme);
    if (!setting) {
      setting = getTheme();
      persist = false;
    }
    currentTheme = setting;
    setRoot(setting);
    if (persist) {
      if (isSso()) {
        // The server row is the source of truth for a signed-in reader. Update
        // the local meta so getTheme() stays stable, then persist only the
        // field that changed; page width and zoom are untouched.
        writeMetaPreference(setting);
        postPreference('theme', setting);
      } else {
        writeStorage(setting);
        writeCookie(setting);
      }
    }
    syncMenus(setting);
    announce(setting);
    return setting;
  }

  function setTheme(theme) {
    var setting = normalize(theme);
    if (!setting) return getTheme();
    applyTheme(setting, true);
    return setting;
  }

  // Early boot: root attribute before first paint. A ?theme= value is a
  // temporary override, so it must not overwrite the stored preference for a
  // year. Only persist the cookie when the setting came from storage/cookie/auto
  // on an anonymous reader; a signed-in reader's row lives on the server.
  var initial = resolveTheme();
  currentTheme = initial;
  setRoot(initial);
  if (!normalize(readUrl()) && !isSso()) writeCookie(initial);

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initMenus);
  } else {
    initMenus();
  }

  // Auto follows the operating system for the whole session.
  try {
    if (window.matchMedia) {
      var query = window.matchMedia('(prefers-color-scheme: dark)');
      var onSystemChange = function () {
        if (getTheme() === 'auto') {
          setRoot('auto');
          syncMenus('auto');
          announce('auto');
        }
      };
      if (query.addEventListener) query.addEventListener('change', onSystemChange);
      else if (query.addListener) query.addListener(onSystemChange);
    }
  } catch (_) {}

  window.LivefileTheme = {
    THEMES: THEMES.slice(),
    getTheme: getTheme,
    setTheme: setTheme,
    applyTheme: applyTheme,
    resolvedTheme: resolvedTheme,
    isSso: isSso
  };
})();
