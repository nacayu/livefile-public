/* Portal interactions: local search + project filter. No network, no dependencies. */
/* Mount prefix published by the template: every request URL is built from it. */
var LIVEFILE_BASE = (function () {
  var meta = document.querySelector('meta[name="livefile-base"]');
  return (meta && meta.getAttribute('content')) || '';
})();

(function () {
  'use strict';

  var search = document.getElementById('search');
  var chips = Array.prototype.slice.call(document.querySelectorAll('.chip'));
  var projects = Array.prototype.slice.call(document.querySelectorAll('main .project'));
  var count = document.getElementById('result-count');
  var empty = document.getElementById('empty');
  var activeProject = '*';

  function normalize(text) {
    return (text || '').toLowerCase().replace(/\s+/g, ' ').trim();
  }

  function cardsOf(section) {
    return Array.prototype.slice.call(section.querySelectorAll('.card'));
  }

  function apply() {
    var query = normalize(search.value);
    var terms = query ? query.split(' ') : [];
    var visibleTotal = 0;

    projects.forEach(function (section) {
      var project = section.getAttribute('data-project');
      var projectVisible = 0;
      var isSites = project === '__sites';

      // Sites are pages of their own, not documents: they only appear in the unfiltered view.
      if (isSites && (terms.length || activeProject !== '*')) {
        section.hidden = true;
        return;
      }

      cardsOf(section).forEach(function (card) {
        var haystack = normalize(card.getAttribute('data-title') + ' ' + card.textContent);
        var matchesText = terms.every(function (term) { return haystack.indexOf(term) !== -1; });
        var matchesProject = activeProject === '*' || isSites || project === activeProject;
        var shown = matchesText && matchesProject;
        card.hidden = !shown;
        if (shown) { projectVisible += 1; }
      });

      section.hidden = projectVisible === 0;
      visibleTotal += projectVisible;

      // A category heading is noise when none of its cards are shown.
      Array.prototype.slice.call(section.querySelectorAll('.cards')).forEach(function (grid) {
        var any = Array.prototype.slice.call(grid.children).some(function (child) { return !child.hidden; });
        var block = grid.closest('.category') || grid;
        block.hidden = !any;
      });
    });

    if (empty) { empty.hidden = visibleTotal !== 0; }
    if (count) {
      count.textContent = terms.length || activeProject !== '*'
        ? '匹配 ' + visibleTotal + ' 篇文档'
        : '';
    }
    // Keep the address shareable, preserve sort, and stay on staging when there.
    var pageBase = document.body.getAttribute('data-page') === 'staging' ? LIVEFILE_BASE + '/staging' : LIVEFILE_BASE + '/';
    var params = new URLSearchParams(location.search);
    if (search.value.trim()) { params.set('q', search.value.trim()); } else { params.delete('q'); }
    if (activeProject !== '*') { params.set('p', activeProject); } else { params.delete('p'); }
    var next = params.toString();
    history.replaceState(null, '', pageBase + (next ? '?' + next : ''));
  }

  chips.forEach(function (chip) {
    chip.addEventListener('click', function () {
      activeProject = chip.getAttribute('data-project');
      chips.forEach(function (other) { other.classList.toggle('is-active', other === chip); });
      apply();
    });
  });

  if (search) {
    var pending = null;
    search.addEventListener('input', function () {
      clearTimeout(pending);
      pending = setTimeout(apply, 90);
    });
    search.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') { search.value = ''; apply(); }
    });
  }

  // Absolute dates in the reader's own timezone: the server only sends UTC ISO strings.
  Array.prototype.slice.call(document.querySelectorAll('[data-date]')).forEach(function (node) {
    var raw = node.getAttribute('data-date');
    if (!raw) { return; }
    var date = new Date(raw);
    if (isNaN(date.getTime())) { return; }
    node.textContent = date.toLocaleDateString(undefined, { year: 'numeric', month: '2-digit', day: '2-digit' });
    node.title = date.toLocaleString();
  });

  // Restore state from the URL so a filtered view can be bookmarked or shared.
  var initial = new URLSearchParams(location.search);
  if (initial.get('q') && search) { search.value = initial.get('q'); }
  var project = initial.get('p');
  if (project) {
    var match = chips.filter(function (chip) { return chip.getAttribute('data-project') === project; })[0];
    if (match) { match.click(); return; }
  }
  apply();
})();

/* Management dropdown: <details> owns the toggle, while this keeps
   aria-expanded in sync and closes the menu on an outside click or Escape. */
(function () {
  'use strict';

  var menu = document.querySelector('[data-manage-menu]');
  if (!menu) { return; }
  var summary = menu.querySelector('summary');

  function sync() {
    if (!summary) { return; }
    summary.setAttribute('aria-expanded', menu.open ? 'true' : 'false');
  }

  menu.addEventListener('toggle', sync);
  sync();

  document.addEventListener('click', function (event) {
    if (!menu.open || menu.contains(event.target)) { return; }
    menu.open = false;
  });
  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape' || !menu.open) { return; }
    menu.open = false;
    if (summary) { summary.focus(); }
  });
})();

/* Right-click actions for document cards: pin within the current tag, stage, days. */
(function () {
  'use strict';
  var menu = null;

  function close() {
    if (menu) { menu.remove(); menu = null; }
  }

  function post(path, body) {
    return fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {})
    }).then(function (response) {
      if (!response.ok) { throw new Error('HTTP ' + response.status); }
      return response.json();
    });
  }

  function fail(error) {
    window.alert('操作失败：' + error.message);
  }

  function item(label, action, danger) {
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'context-item' + (danger ? ' danger' : '');
    button.setAttribute('role', 'menuitem');
    button.textContent = label;
    button.addEventListener('click', function (event) {
      event.stopPropagation();
      action();
    });
    menu.appendChild(button);
  }

  function separator() {
    var line = document.createElement('div');
    line.className = 'context-sep';
    menu.appendChild(line);
  }

  function open(event, card) {
    event.preventDefault();
    close();
    var documentId = card.getAttribute('data-document-id');
    var project = card.getAttribute('data-project') || '';
    var category = card.getAttribute('data-category') || '';
    var pinned = card.getAttribute('data-pinned') === '1';
    var staged = card.getAttribute('data-staged') === '1';

    menu = document.createElement('div');
    menu.className = 'context-menu';
    menu.setAttribute('role', 'menu');

    item('打开文档', function () { window.location.href = card.href; });
    if (!staged) {
      item(pinned ? '取消置顶' : '置顶到「' + category + '」', function () {
        post(LIVEFILE_BASE + '/api/cards/' + encodeURIComponent(documentId) + '/pin', {
          project: project, category: category, pinned: !pinned
        }).then(function () { window.location.reload(); }).catch(fail);
      });
    }
    separator();
    if (staged) {
      item('恢复到文档中心', function () {
        post(LIVEFILE_BASE + '/api/cards/' + encodeURIComponent(documentId) + '/restore', {})
          .then(function () { window.location.reload(); }).catch(fail);
      });
    } else {
      item('移入暂存箱', function () {
        post(LIVEFILE_BASE + '/api/cards/' + encodeURIComponent(documentId) + '/archive', {})
          .then(function () { window.location.reload(); }).catch(fail);
      }, true);
    }
    item('设置倒计时…', function () {
      var value = window.prompt('倒计时天数（1-3650）', '20');
      if (!value) { return; }
      if (!/^[0-9]+$/.test(value)) { window.alert('请输入整数天数'); return; }
      post(LIVEFILE_BASE + '/api/cards/' + encodeURIComponent(documentId) + '/days', { days: Number(value) })
        .then(function () { window.location.reload(); }).catch(fail);
    });
    separator();
    item('复制链接', function () {
      var link = card.href;
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(link).then(close).catch(function () {
          window.prompt('复制链接', link);
        });
      } else {
        window.prompt('复制链接', link);
      }
    });

    document.body.appendChild(menu);
    var rect = menu.getBoundingClientRect();
    menu.style.left = Math.max(8, Math.min(event.clientX, window.innerWidth - rect.width - 8)) + 'px';
    menu.style.top = Math.max(8, Math.min(event.clientY, window.innerHeight - rect.height - 8)) + 'px';
  }

  document.addEventListener('contextmenu', function (event) {
    var card = event.target.closest ? event.target.closest('.card') : null;
    if (!card || !card.getAttribute('data-document-id')) { return; }
    open(event, card);
  });

  document.addEventListener('click', function (event) {
    if (menu && !menu.contains(event.target)) { close(); }
  });
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') { close(); }
  });
})();

/* Upload files into directory bundles from the catalog page. */
(function () {
  'use strict';

  function say(node, text, kind) {
    if (!node) { return; }
    node.textContent = text || '';
    node.className = 'catalog-upload-status' + (kind ? ' is-' + kind : '');
  }

  function upload(endpoint, files, statusNode, done) {
    if (!files || !files.length) {
      say(statusNode, '先选择文件', 'warn');
      return;
    }
    var form = new FormData();
    Array.prototype.forEach.call(files, function (file) {
      form.append('files', file, file.name);
    });
    say(statusNode, '正在上传 ' + files.length + ' 个文件…');
    fetch(endpoint, {
      method: 'POST',
      body: form,
      credentials: 'same-origin'
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (body) {
        if (!response.ok && !(body.saved || []).length) {
          throw new Error((body.errors || []).map(function (item) { return item.error; }).join('；') || ('HTTP ' + response.status));
        }
        return body;
      });
    }).then(function (body) {
      var saved = (body.saved || []).length;
      var errors = body.errors || [];
      var text = '已上传 ' + saved + ' 个文件';
      if (errors.length) {
        text += '，' + errors.length + ' 个失败：' + errors.map(function (item) {
          return item.name + '（' + item.error + '）';
        }).join('；');
      }
      say(statusNode, text, errors.length ? 'warn' : 'ok');
      if (saved) {
        var only = (body.saved || []).length === 1 ? body.saved[0] : null;
        if (only && only.url && only.type && only.type !== 'file') {
          setTimeout(function () { window.location.href = only.url; }, 600);
        } else {
          setTimeout(function () { window.location.reload(); }, 600);
        }
      }
      if (done) { done(); }
    }).catch(function (error) {
      say(statusNode, '上传失败：' + error.message, 'error');
    });
  }

  var panel = document.getElementById('catalog-upload');
  if (panel) {
    var input = document.getElementById('catalog-files');
    var select = document.getElementById('catalog-target');
    var button = document.getElementById('catalog-upload-go');
    var status = document.getElementById('catalog-upload-status');
    var picked = [];

    input.addEventListener('change', function () {
      picked = Array.prototype.slice.call(input.files || []);
      say(status, picked.length ? '待上传 ' + picked.length + ' 个文件' : '');
    });

    button.addEventListener('click', function () {
      var target = select.value;
      button.disabled = true;
      upload(
        target ? LIVEFILE_BASE + '/directory-upload/' + encodeURIComponent(target) : LIVEFILE_BASE + '/catalog-upload',
        picked, status, function () { button.disabled = false; }
      );
    });
  }

  document.addEventListener('click', function (event) {
    var chip = event.target.closest ? event.target.closest('.card-upload') : null;
    if (!chip) { return; }
    event.preventDefault();
    event.stopPropagation();
    var documentId = chip.getAttribute('data-upload-doc');
    if (!documentId) { return; }
    var picker = document.createElement('input');
    picker.type = 'file';
    picker.multiple = true;
    picker.className = 'card-upload-input';
    picker.style.display = 'none';
    picker.addEventListener('change', function () {
      upload(LIVEFILE_BASE + '/directory-upload/' + encodeURIComponent(documentId), picker.files, null, null);
      picker.remove();
    });
    document.body.appendChild(picker);
    picker.click();
  });

  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Enter' && event.key !== ' ') { return; }
    var chip = event.target.closest ? event.target.closest('.card-upload') : null;
    if (!chip) { return; }
    event.preventDefault();
    chip.click();
  });

  // Per-topic cap: the portal shows the best documents first and keeps the rest
  // one click away.
  document.querySelectorAll('.cap-toggle').forEach(function (button) {
    button.addEventListener('click', function () {
      var category = button.closest('.category');
      if (!category) return;
      var open = category.classList.toggle('show-all');
      button.setAttribute('aria-expanded', String(open));
      button.textContent = open
        ? '收起，只显示前 ' + button.dataset.cap + ' 篇'
        : button.dataset.label;
    });
  });
})();
