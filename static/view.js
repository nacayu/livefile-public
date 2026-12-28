(function () {
  'use strict';
  // Mount prefix published by the template; every request URL is built from it.
  const LIVEFILE_BASE = (function () {
    const meta = document.querySelector('meta[name="livefile-base"]');
    return (meta && meta.getAttribute('content')) || '';
  })();
  const SVG_NS = 'http://www.w3.org/2000/svg';
  function scrollIntoViewRespectingMotion(target, options) {
    if (!target || typeof target.scrollIntoView !== 'function') return;
    const settings = Object.assign({}, options || {});
    if (settings.behavior === 'smooth') {
      try {
        if (typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
          settings.behavior = 'auto';
        }
      } catch (_) {}
    }
    target.scrollIntoView(settings);
  }
  function ensureDrawerBackdrop(main) {
    if (document.getElementById('reader-drawer-backdrop')) return;
    const backdrop = document.createElement('div');
    backdrop.id = 'reader-drawer-backdrop'; backdrop.className = 'reader-drawer-backdrop';
    backdrop.hidden = true; backdrop.setAttribute('aria-hidden', 'true');
    if (main && main.parentNode) main.after(backdrop);
    else document.body.append(backdrop);
  }
  function ensureSelectionActions() {
    if (document.getElementById('selection-actions')) return;
    const wrap = document.createElement('div');
    wrap.id = 'selection-actions'; wrap.className = 'selection-actions'; wrap.hidden = true;
    // A cached template may still carry the original single comment button.
    // Reuse it so the id stays unique and any host wiring still sees one node.
    let comment = document.getElementById('selection-popover');
    if (!comment) {
      comment = document.createElement('button');
      comment.id = 'selection-popover'; comment.className = 'selection-popover';
      comment.type = 'button'; comment.setAttribute('aria-label', '为所选文字添加评论'); comment.textContent = '＋ 评论';
    }
    comment.hidden = true;
    const mark = document.createElement('button');
    mark.id = 'selection-mark'; mark.className = 'selection-mark';
    mark.type = 'button'; mark.hidden = true; mark.setAttribute('aria-label', '标记所选文字重点'); mark.textContent = '＋ 标记';
    wrap.append(comment, mark);
    document.body.append(wrap);
  }
  function ensureOutlineResizer(nav) {
    if (!nav || document.getElementById('outline-resizer')) return;
    const handle = document.createElement('div');
    handle.id = 'outline-resizer'; handle.className = 'outline-resizer';
    handle.setAttribute('role', 'separator'); handle.setAttribute('aria-orientation', 'vertical'); handle.setAttribute('tabindex', '0');
    handle.setAttribute('aria-label', '调整文档目录宽度');
    handle.title = '拖动调整目录宽度；双击恢复默认';
    const host = nav.parentNode || nav;
    if (host && nav.nextSibling) host.insertBefore(handle, nav.nextSibling);
    else if (host) host.append(handle);
  }
  function ensureOutlineControls(main, actions) {
    if (!main) return;
    let nav = document.getElementById('outline');
    if (!nav) {
      nav = document.createElement('nav');
      nav.id = 'outline'; nav.className = 'outline'; nav.hidden = true;
      nav.setAttribute('aria-label', '文档目录');
      main.prepend(nav);
    }
    let head = nav.querySelector('.outline-head');
    if (!head) {
      head = document.createElement('div'); head.className = 'outline-head';
      nav.prepend(head);
    }
    if (!head.querySelector('span')) {
      const label = document.createElement('span'); label.textContent = '文档大纲'; head.prepend(label);
    }
    if (!document.getElementById('outline-hide')) {
      const close = document.createElement('button');
      close.id = 'outline-hide'; close.type = 'button'; close.className = 'icon-button';
      close.setAttribute('aria-label', '关闭目录'); close.title = '关闭目录'; close.textContent = '×';
      head.append(close);
    }
    let list = document.getElementById('outline-list');
    if (!list) {
      list = document.createElement('ol'); list.id = 'outline-list'; list.className = 'outline-list';
      list.setAttribute('aria-label', '章节标题'); nav.append(list);
    }
    if (!list.hasAttribute('aria-label')) list.setAttribute('aria-label', '章节标题');
    ensureOutlineResizer(nav);
    if (!document.getElementById('outline-show') && actions) {
      const button = document.createElement('button');
      button.id = 'outline-show'; button.className = 'download'; button.type = 'button';
      button.hidden = true; button.setAttribute('aria-controls', 'outline');
      button.setAttribute('aria-expanded', 'false'); button.setAttribute('aria-label', '打开文档目录');
      button.textContent = '目录'; actions.prepend(button);
    }
  }
  // A running server may still hold the previous template in its cache.
  function upgradeLegacyTemplate() {
    const existingPanel = document.getElementById('comments-panel');
    if (existingPanel) {
      const main = document.getElementById('reader-layout') || existingPanel.closest('main');
      ensureOutlineControls(main, document.querySelector('.top-actions'));
      ensureDrawerBackdrop(main);
      if (document.body.dataset.previewKind === 'text' || document.body.dataset.previewKind === 'issue') {
        ensureSelectionActions();
      }
      return;
    }
    const header = document.querySelector('body > header');
    const main = document.querySelector('body > main');
    const aside = main && main.querySelector('aside');
    if (!header || !main || !aside) return;
    const brand = header.querySelector('div');
    const download = header.querySelector('a');
    header.classList.add('topbar');
    if (brand) brand.classList.add('brand');
    const actions = document.createElement('div');
    actions.className = 'top-actions';
    if (download) { download.classList.add('download'); actions.append(download); }
    const button = document.createElement('button');
    button.id = 'comments-toggle'; button.type = 'button';
    button.setAttribute('aria-controls', 'comments-panel');
    button.setAttribute('aria-expanded', 'false');
    button.append(document.createTextNode('评论 '));
    const badge = document.createElement('span');
    badge.id = 'comment-count'; badge.className = 'count'; badge.hidden = true;
    button.append(badge); actions.append(button); header.append(actions);
    main.id = 'reader-layout';
    // A cached legacy template has no outline; add the same structure the current
    // template ships so an already-running server still gets the left-hand目录.
    if (!document.getElementById('outline')) {
      const nav = document.createElement('nav');
      nav.id = 'outline'; nav.className = 'outline'; nav.hidden = true;
      nav.setAttribute('aria-label', '文档目录');
      const outlineHead = document.createElement('div'); outlineHead.className = 'outline-head';
      const headLabel = document.createElement('span'); headLabel.textContent = '文档大纲';
      const hideButton = document.createElement('button');
      hideButton.id = 'outline-hide'; hideButton.type = 'button'; hideButton.className = 'icon-button';
      hideButton.setAttribute('aria-label', '关闭目录'); hideButton.title = '关闭目录'; hideButton.textContent = '×';
      outlineHead.append(headLabel, hideButton);
      const list = document.createElement('ol'); list.id = 'outline-list'; list.className = 'outline-list';
      list.setAttribute('aria-label', '章节标题');
      nav.append(outlineHead, list);
      main.prepend(nav);
      ensureOutlineResizer(nav);
      const showButton = document.createElement('button');
      showButton.id = 'outline-show'; showButton.className = 'download'; showButton.type = 'button';
      showButton.hidden = true; showButton.setAttribute('aria-controls', 'outline');
      showButton.setAttribute('aria-expanded', 'false'); showButton.setAttribute('aria-label', '打开文档目录'); showButton.textContent = '目录';
      actions.prepend(showButton);
    }
    aside.id = 'comments-panel'; aside.hidden = true;
    aside.setAttribute('aria-label', '评论');
    const heading = aside.querySelector('.aside-head');
    const close = document.createElement('button');
    close.id = 'comments-close'; close.type = 'button'; close.className = 'icon-button';
    close.setAttribute('aria-label', '关闭评论'); close.textContent = '×';
    if (heading) {
      const buttons = heading.querySelector('.buttons');
      heading.append(close);
      if (buttons) heading.after(buttons);
    } else aside.prepend(close);
    const cancel = document.createElement('button');
    cancel.id = 'cancel-comment'; cancel.type = 'button'; cancel.className = 'secondary'; cancel.textContent = '取消';
    const form = document.getElementById('comment-form');
    if (form) {
      const submit = form.querySelector('button[type=submit]');
      const actions = document.createElement('div'); actions.className = 'form-actions';
      actions.append(cancel);
      if (submit) actions.append(submit);
      form.append(actions);
    }
    if (document.body.dataset.previewKind === 'text' || document.body.dataset.previewKind === 'issue') {
      ensureSelectionActions();
    }
    ensureDrawerBackdrop(main);
    ensureOutlineResizer(document.getElementById('outline'));
  }
  upgradeLegacyTemplate();
  const originalLink = document.querySelector('.top-actions a[href^="' + LIVEFILE_BASE + '/sites/"]');
  if (originalLink && originalLink.getAttribute('href').endsWith('/index.html')) originalLink.title = '打开保留站点导航和交互的原版';
  const root = document.body;
  const id = root.dataset.documentId;
  const kind = root.dataset.previewKind;
  // Nested sub-documents share the reader shell but are not catalogued
  // documents: comments, moves and the comment API belong to the parent only.
  const isSubdoc = root.dataset.subdoc === '1';
  const api = LIVEFILE_BASE + '/api/comments/' + encodeURIComponent(id);
  const frame = document.getElementById('document-frame');
  const notice = document.getElementById('notice');
  const preferenceNotice = document.getElementById('preference-notice');
  const form = document.getElementById('comment-form');
  const modeLabel = document.getElementById('comment-mode');
  const author = document.getElementById('author');
  // A signed-in account replaces the author input with a read-only chip.
  // The flag only controls the UI; the server decides the stored author.
  const commentIdentity = root.dataset.commentIdentity === '1';
  const content = document.getElementById('content');
  const attachmentInput = document.getElementById('comment-attachments');
  const attachmentPreview = document.getElementById('attachment-preview');
  let pendingAttachments = [];
  const threads = document.getElementById('threads');
  const panel = document.getElementById('comments-panel');
  const layout = document.getElementById('reader-layout');
  const toggle = document.getElementById('comments-toggle');
  const drawerBackdrop = document.getElementById('reader-drawer-backdrop');
  const count = document.getElementById('comment-count');
  const popover = document.getElementById('selection-popover');
  const selectionActions = document.getElementById('selection-actions');
  const markButton = document.getElementById('selection-mark');
  let mode = {anchor: null, parent_id: null, source_hash: null};
  let lastHash = null;
  let latestComments = [];
  const MARKS_STORAGE_KEY = 'lan-reader-marks:' + id;
  const MAX_MARKS = 200;
  let savedMarks = [];
  function loadSavedMarks() {
    try {
      const parsed = JSON.parse(window.localStorage.getItem(MARKS_STORAGE_KEY) || '[]');
      savedMarks = Array.isArray(parsed) ? parsed.filter(function (mark) {
        return mark && typeof mark.id === 'string' && mark.anchor
          && typeof mark.anchor.exact === 'string' && mark.anchor.exact
          && typeof mark.source_hash === 'string';
      }).slice(-MAX_MARKS) : [];
    } catch (_) { savedMarks = []; }
  }
  function persistMarks() {
    try { window.localStorage.setItem(MARKS_STORAGE_KEY, JSON.stringify(savedMarks.slice(-MAX_MARKS))); } catch (_) {}
  }
  loadSavedMarks();
  let pendingSelection = null;
  let selectionTimer = null;
  if (author && !commentIdentity) {
    try { author.value = localStorage.getItem('lan-reader-author') || ''; } catch (_) {}
  }

  // Theme selection and persistence live in window.LivefileTheme (theme.js):
  // auto/light/dark/green/paper, with auto following the OS. The shell and the
  // document iframe share the same data-theme value so a token change applies
  // to both surfaces.
  function currentTheme() {
    return (window.LivefileTheme && window.LivefileTheme.getTheme) ? window.LivefileTheme.getTheme() : 'auto';
  }
  function syncFrameTheme(theme) {
    const doc = frameDocument();
    if (!doc) return;
    const value = theme || currentTheme();
    doc.documentElement.dataset.theme = value;
    if (doc.body) doc.body.dataset.theme = value;
  }
  document.addEventListener('livefile-theme-change', function (event) {
    syncFrameTheme(event && event.detail ? event.detail.theme : null);
  });
  // Preference persistence failures must be visible: a silently lost one looks
  // like the control did nothing. Success hides the same notice.
  document.addEventListener('livefile-preference-error', function () {
    if (!preferenceNotice) return;
    preferenceNotice.textContent = '偏好保存失败，请稍后重试';
    preferenceNotice.hidden = false;
  });
  document.addEventListener('livefile-preference-saved', function () {
    if (preferenceNotice) preferenceNotice.hidden = true;
  });
  if (frame) frame.addEventListener('load', function () { syncFrameTheme(); });
  syncFrameTheme();

  // The phone bar wraps, so publish its real height: the reading surface and the
  // drawers follow --topbar-h instead of a hard-coded 56px.
  const topbar = document.querySelector('.topbar');
  function syncTopbarHeight() {
    if (!topbar) return;
    const height = Math.round(topbar.getBoundingClientRect().height);
    if (height > 0) document.documentElement.style.setProperty('--topbar-h', height + 'px');
  }
  syncTopbarHeight();
  window.addEventListener('resize', syncTopbarHeight);
  if (window.ResizeObserver && topbar) new ResizeObserver(syncTopbarHeight).observe(topbar);

  function message(text) { notice.textContent = text || ''; }
  function isNarrowLayout() {
    try {
      if (typeof window.matchMedia === 'function') return window.matchMedia('(max-width: 1100px)').matches;
    } catch (_) {}
    return window.innerWidth <= 1100;
  }
  function updateDrawerBackdrop() {
    if (!drawerBackdrop) return;
    const outlineNode = document.getElementById('outline');
    const drawerOpen = (outlineNode && !outlineNode.hidden) || !panel.hidden;
    const visible = isNarrowLayout() && Boolean(drawerOpen);
    drawerBackdrop.hidden = !visible;
    drawerBackdrop.setAttribute('aria-hidden', String(!visible));
  }
  function setPanel(open, manageFocus) {
    if (manageFocus === undefined) manageFocus = true;
    if (open && isNarrowLayout()) {
      const outlineNode = document.getElementById('outline');
      if (outlineNode && !outlineNode.hidden) setOutline(false, false);
    }
    const wasOpen = !panel.hidden;
    panel.hidden = !open;
    layout.classList.toggle('comments-open', open);
    toggle.setAttribute('aria-expanded', String(open));
    updateDrawerBackdrop();
    if (manageFocus && open && !wasOpen) document.getElementById('comments-close').focus({preventScroll: true});
    if (manageFocus && !open && wasOpen) toggle.focus({preventScroll: true});
  }
  toggle.addEventListener('click', function () { setPanel(panel.hidden); });
  document.getElementById('comments-close').addEventListener('click', function () { setPanel(false); });

  function frameDocument() {
    try { return frame && frame.contentDocument && frame.contentDocument.body ? frame.contentDocument : null; }
    catch (_) { return null; }
  }
  function frameHash() {
    const doc = frameDocument();
    const meta = doc && doc.querySelector('meta[name="document-source-sha256"]');
    return meta ? meta.getAttribute('content') : null;
  }
  const issueRefresh = document.getElementById('issue-refresh');
  const issueBanner = document.getElementById('issue-update-banner');
  const issueReload = document.getElementById('issue-update-reload');
  const requirementDialog = document.getElementById('requirement-dialog');
  const requirementOpen = document.getElementById('requirement-open');
  const requirementForm = document.getElementById('new-requirement-form');
  const requirementError = document.getElementById('requirement-error');
  const requirementSubmit = document.getElementById('requirement-submit');
  let pendingScrollId = null;
  function openRequirementDialog() {
    if (!requirementDialog || requirementDialog.open) return;
    requirementError.hidden = true;
    requirementForm.reset();
    requirementDialog.showModal();
    const title = requirementForm.querySelector('input[name="title"]');
    if (title) title.focus();
  }
  function closeRequirementDialog() {
    if (!requirementDialog) return;
    requirementDialog.close();
    if (requirementOpen) requirementOpen.focus();
  }
  if (requirementOpen) requirementOpen.addEventListener('click', openRequirementDialog);
  const requirementCancel = document.getElementById('requirement-cancel');
  if (requirementCancel) requirementCancel.addEventListener('click', closeRequirementDialog);
  if (requirementForm) requirementForm.addEventListener('submit', async function (event) {
    event.preventDefault();
    requirementError.hidden = true;
    const data = new FormData(requirementForm);
    const title = String(data.get('title') || '').trim();
    const goal = String(data.get('goal') || '').trim();
    const requirements = String(data.get('requirements') || '').trim();
    const scopeText = String(data.get('scopes_text') || '').trim();
    const scopes = Array.from(requirementForm.querySelectorAll('input[name="scopes"]:checked')).map(function (el) { return el.value; });
    if (!title) {
      requirementError.textContent = '标题必填。';
      requirementError.hidden = false;
      return;
    }
    if (!goal && !requirements) {
      requirementError.textContent = '目标和需求至少填一个。';
      requirementError.hidden = false;
      return;
    }
    if (!scopes.length && !scopeText) {
      requirementError.textContent = '至少选一个修改范围。';
      requirementError.hidden = false;
      return;
    }
    requirementSubmit.disabled = true;
    requirementSubmit.textContent = '提交中…';
    try {
      const response = await fetch(LIVEFILE_BASE + '/api/requirements/' + encodeURIComponent(id) + '/items', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          title: title,
          goal: goal,
          requirements: requirements,
          acceptance: String(data.get('acceptance') || '').trim(),
          caveats: String(data.get('caveats') || '').trim(),
          context: String(data.get('context') || '').trim(),
          kind: String(data.get('kind') || 'fix'),
          scopes: scopes.length ? scopes : scopeText.split(/[\/、,，]/).map(function (s) { return s.trim(); }).filter(Boolean),
          priority: String(data.get('priority') || 'P2')
        })
      });
      if (!response.ok) {
        const detail = await response.text();
        throw new Error(detail || ('HTTP ' + response.status));
      }
      const created = await response.json();
      pendingScrollId = created.item && created.item.id;
      closeRequirementDialog();
      refreshIssueFrame();
    } catch (error) {
      requirementError.textContent = '提交失败：' + (error.message || '请稍后重试');
      requirementError.hidden = false;
    } finally {
      requirementSubmit.disabled = false;
      requirementSubmit.textContent = '提交';
    }
  });
  const moveDialog = document.getElementById('move-dialog');
  const moveOpen = document.getElementById('move-open');
  const moveForm = document.getElementById('move-form');
  const moveError = document.getElementById('move-error');
  const moveSubmit = document.getElementById('move-submit');
  if (isSubdoc) {
    if (moveOpen) moveOpen.hidden = true;
    if (toggle) toggle.hidden = true;
    if (panel) panel.hidden = true;
  }
  function openMoveDialog() {
    if (!moveDialog || moveDialog.open) return;
    moveError.hidden = true;
    moveDialog.showModal();
  }
  function closeMoveDialog() {
    if (!moveDialog) return;
    moveDialog.close();
    if (moveOpen) moveOpen.focus();
  }
  if (moveOpen) moveOpen.addEventListener('click', openMoveDialog);
  const moveCancel = document.getElementById('move-cancel');
  if (moveCancel) moveCancel.addEventListener('click', closeMoveDialog);
  if (moveForm) moveForm.addEventListener('submit', async function (event) {
    event.preventDefault();
    moveError.hidden = true;
    const data = new FormData(moveForm);
    const type = String(data.get('type') || 'document');
    const tagsText = String(data.get('tags') || '').trim();
    const payload = {type: type, actor: 'livefile'};
    if (tagsText) {
      payload.tags = tagsText.split(/[,，、\n]/).map(function (s) { return s.trim(); }).filter(Boolean);
    }
    moveSubmit.disabled = true;
    moveSubmit.textContent = '移动中…';
    try {
      const response = await fetch(LIVEFILE_BASE + '/api/documents/' + encodeURIComponent(id) + '/move', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(payload)
      });
      if (!response.ok) {
        const detail = await response.text();
        throw new Error(detail || ('HTTP ' + response.status));
      }
      location.reload();
    } catch (error) {
      moveError.textContent = '移动失败：' + (error.message || '请稍后重试');
      moveError.hidden = false;
      moveSubmit.disabled = false;
      moveSubmit.textContent = '移动';
    }
  });
  let currentIssueHash = kind === 'issue' ? frameHash() : null;
  function refreshIssueFrame() {
    if (!frame) return;
    let scrollY = 0;
    try { scrollY = frame.contentWindow.scrollY || 0; } catch (_) {}
    const scrollTarget = pendingScrollId;
    const restore = function () {
      frame.removeEventListener('load', restore);
      if (scrollTarget) return;
      try { frame.contentWindow.scrollTo(0, scrollY); } catch (_) {}
    };
    frame.addEventListener('load', restore);
    try { frame.contentWindow.location.reload(); } catch (_) { frame.src = frame.src; }
  }
  async function pollIssue() {
    if (kind !== 'issue' || document.visibilityState !== 'visible') return;
    try {
      const response = await fetch(LIVEFILE_BASE + '/api/issues/' + encodeURIComponent(id) + '/version', {cache: 'no-store'});
      if (!response.ok) return;
      const data = await response.json();
      if (currentIssueHash === null) { currentIssueHash = data.source_hash; return; }
      if (data.source_hash !== currentIssueHash && issueBanner) issueBanner.hidden = false;
    } catch (_) {}
  }
  if (kind === 'issue') {
    if (issueRefresh) issueRefresh.addEventListener('click', function () {
      if (issueBanner) issueBanner.hidden = true;
      refreshIssueFrame();
    });
    if (issueReload) issueReload.addEventListener('click', function () {
      if (issueBanner) issueBanner.hidden = true;
      refreshIssueFrame();
    });
    if (frame) frame.addEventListener('load', function () {
      currentIssueHash = frameHash();
      if (pendingScrollId) {
        try {
          const target = frame.contentDocument.getElementById(pendingScrollId);
          if (target) scrollIntoViewRespectingMotion(target, {block: 'start', behavior: 'smooth'});
        } catch (_) {}
        pendingScrollId = null;
      }
    });
    setInterval(pollIssue, 15000);
    document.addEventListener('visibilitychange', pollIssue);
  }
  function setWhole() {
    mode = {anchor: null, parent_id: null, source_hash: null};
    modeLabel.textContent = '评论全文';
    message('');
  }
  document.getElementById('whole').addEventListener('click', function () { setWhole(); content.focus(); });
  document.getElementById('cancel-comment').addEventListener('click', setWhole);

  function captureSelection() {
    const doc = frameDocument();
    if (!doc) return null;
    const selection = frame.contentWindow.getSelection();
    if (!selection || selection.rangeCount === 0 || selection.isCollapsed) return null;
    const range = selection.getRangeAt(0);
    if (!doc.body.contains(range.startContainer) || !doc.body.contains(range.endContainer)) return null;
    const exact = range.toString();
    if (!exact.trim() || exact.length > 2048) return null;
    const prefixRange = doc.createRange();
    prefixRange.selectNodeContents(doc.body);
    prefixRange.setEnd(range.startContainer, range.startOffset);
    const start = prefixRange.toString().length;
    const text = doc.body.textContent;
    if (text.slice(start, start + exact.length) !== exact) return null;
    return {
      anchor: {version: 2, exact: exact, prefix: text.slice(Math.max(0, start - 64), start), suffix: text.slice(start + exact.length, start + exact.length + 64)},
      source_hash: frameHash(),
      range: range.cloneRange()
    };
  }
  function hideSelectionAction() {
    if (selectionActions) selectionActions.hidden = true;
    if (popover) popover.hidden = true;
    if (markButton) markButton.hidden = true;
  }
  function showSelectionAction() {
    if (isSubdoc) return;
    if (!selectionActions || !popover) return;
    const selection = captureSelection();
    if (!selection) { hideSelectionAction(); pendingSelection = null; return; }
    pendingSelection = selection;
    const frameRect = frame.getBoundingClientRect();
    const rect = typeof selection.range.getBoundingClientRect === 'function' ? selection.range.getBoundingClientRect() : null;
    const x = frameRect.left + (rect ? rect.left + rect.width / 2 : frameRect.width / 2);
    const y = frameRect.top + (rect ? rect.top : frameRect.height / 2);
    const menuWidth = Math.max(140, selectionActions.offsetWidth || 170);
    selectionActions.style.left = Math.max(8, Math.min(window.innerWidth - menuWidth - 8, x - menuWidth / 2)) + 'px';
    selectionActions.style.top = Math.max(8, Math.min(window.innerHeight - 44, y - 42)) + 'px';
    selectionActions.hidden = false;
    popover.hidden = false;
    if (markButton) markButton.hidden = false;
  }
  function startSelectionComment(selection) {
    if (!selection) { setPanel(true); message('请先在文档中选中 1 到 2048 个字符。'); return; }
    mode = {anchor: selection.anchor, parent_id: null, source_hash: selection.source_hash};
    modeLabel.textContent = '评论选区：' + selection.anchor.exact.slice(0, 100);
    hideSelectionAction();
    pendingSelection = null;
    clearTimeout(selectionTimer);
    setPanel(true);
    message('');
    content.focus();
  }
  function startSelectionMark(selection) {
    if (!selection) { message('请先在文档中选中 1 到 2048 个字符。'); return; }
    savedMarks.push({
      id: 'mark-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8),
      anchor: selection.anchor,
      source_hash: selection.source_hash,
      created_at: new Date().toISOString()
    });
    persistMarks();
    try {
      const current = frame.contentWindow.getSelection();
      if (current) current.removeAllRanges();
    } catch (_) {}
    hideSelectionAction();
    pendingSelection = null;
    clearTimeout(selectionTimer);
    renderHighlights();
    message('已标记重点，点击高亮可移除。');
  }
  if (popover) {
    popover.addEventListener('mousedown', function (event) { event.preventDefault(); });
    popover.addEventListener('click', function () { startSelectionComment(pendingSelection); });
  }
  if (markButton) {
    markButton.addEventListener('mousedown', function (event) { event.preventDefault(); });
    markButton.addEventListener('click', function () { startSelectionMark(pendingSelection); });
  }
  const selectionButton = document.getElementById('selection');
  if (selectionButton) selectionButton.addEventListener('click', function () { startSelectionComment(captureSelection() || pendingSelection); });

  const imageViewer = document.createElement('div');
  imageViewer.id = 'image-viewer'; imageViewer.className = 'image-viewer'; imageViewer.hidden = true;
  imageViewer.setAttribute('role', 'dialog'); imageViewer.setAttribute('aria-modal', 'true');
  imageViewer.setAttribute('aria-label', '查看图片');
  const imageToolbar = document.createElement('div'); imageToolbar.className = 'image-toolbar';
  const imageCaption = document.createElement('span'); imageCaption.className = 'image-caption';
  const imageControls = document.createElement('div'); imageControls.className = 'image-controls';
  function imageButton(id, label, text) {
    const button = document.createElement('button');
    button.id = id; button.type = 'button'; button.setAttribute('aria-label', label); button.textContent = text;
    imageControls.append(button);
    return button;
  }
  const zoomOut = imageButton('image-zoom-out', '缩小图片', '−');
  const zoomLabel = document.createElement('span'); zoomLabel.id = 'image-zoom-level'; imageControls.append(zoomLabel);
  const zoomIn = imageButton('image-zoom-in', '放大图片', '＋');
  const zoomFit = imageButton('image-zoom-fit', '适应窗口', '适应');
  const imageClose = imageButton('image-close', '关闭图片', '×');
  imageToolbar.append(imageCaption, imageControls);
  const imageCanvas = document.createElement('div'); imageCanvas.className = 'image-canvas';
  const largeImage = document.createElement('img'); largeImage.draggable = false; largeImage.style.height = 'auto';
  imageCanvas.append(largeImage); imageViewer.append(imageToolbar, imageCanvas); document.body.append(imageViewer);
  let imageZoom = 1;
  let fitWidth = 0;
  function updateImageZoom() {
    const natural = largeImage.naturalWidth || fitWidth || 800;
    const width = Math.min(natural * 4, Math.max(80, fitWidth * imageZoom));
    largeImage.style.width = Math.round(width) + 'px';
    zoomLabel.textContent = Math.round(100 * width / natural) + '%';
  }
  function fitImage() {
    const naturalWidth = largeImage.naturalWidth || 800;
    const naturalHeight = largeImage.naturalHeight || 600;
    const availableWidth = Math.max(80, (imageCanvas.clientWidth || window.innerWidth) - 48);
    const availableHeight = Math.max(80, (imageCanvas.clientHeight || window.innerHeight - 64) - 48);
    fitWidth = Math.max(80, Math.min(naturalWidth, availableWidth, availableHeight * naturalWidth / naturalHeight));
    imageZoom = 1; updateImageZoom();
  }
  largeImage.addEventListener('load', fitImage);
  zoomIn.addEventListener('click', function () { imageZoom = Math.min(4, imageZoom * 1.25); updateImageZoom(); });
  zoomOut.addEventListener('click', function () { imageZoom = Math.max(0.25, imageZoom / 1.25); updateImageZoom(); });
  zoomFit.addEventListener('click', fitImage);
  imageCanvas.addEventListener('wheel', function (event) {
    if (imageViewer.hidden) return;
    event.preventDefault();
    imageZoom = Math.min(4, Math.max(0.25, imageZoom * Math.exp(-event.deltaY * 0.0015)));
    updateImageZoom();
  }, {passive: false});
  // Two-finger pinch is the phone equivalent of the wheel.
  let pinch = null;
  function touchDistance(touches) {
    return Math.hypot(touches[0].clientX - touches[1].clientX, touches[0].clientY - touches[1].clientY);
  }
  imageCanvas.addEventListener('touchstart', function (event) {
    if (imageViewer.hidden || event.touches.length !== 2) return;
    pinch = {distance: touchDistance(event.touches) || 1, zoom: imageZoom};
  }, {passive: true});
  imageCanvas.addEventListener('touchmove', function (event) {
    if (!pinch || event.touches.length !== 2) return;
    event.preventDefault();
    imageZoom = Math.min(4, Math.max(0.25, pinch.zoom * touchDistance(event.touches) / pinch.distance));
    updateImageZoom();
  }, {passive: false});
  imageCanvas.addEventListener('touchend', function () { pinch = null; });
  imageCanvas.addEventListener('touchcancel', function () { pinch = null; });
  function closeImage() { imageViewer.hidden = true; }
  imageClose.addEventListener('click', closeImage);
  imageCanvas.addEventListener('click', function (event) { if (event.target === imageCanvas) closeImage(); });
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && ((requirementDialog && requirementDialog.open) || (moveDialog && moveDialog.open))) return;
    if (event.key === 'Escape' && !imageViewer.hidden) closeImage();
    else if (event.key === 'Escape') closeActiveDrawer();
  });
  window.addEventListener('resize', function () { if (!imageViewer.hidden) fitImage(); });
  function openImage(image) {
    if (!image.currentSrc && !image.src) return;
    hideSelectionAction();
    largeImage.alt = image.alt || '文档图片';
    imageCaption.textContent = image.alt || '文档图片';
    imageViewer.hidden = false;
    largeImage.src = image.currentSrc || image.src;
    fitImage(); imageClose.focus();
  }

  function activateThreads(ids) {
    setPanel(true);
    let first = null;
    threads.querySelectorAll('.thread').forEach(function (node) {
      const active = ids.includes(node.dataset.commentId);
      node.classList.toggle('active', active);
      if (active) node.open = true;
      if (active && !first) first = node;
    });
    if (first) scrollIntoViewRespectingMotion(first, {block: 'nearest', behavior: 'smooth'});
  }
  // ---- Left-hand outline -------------------------------------------------------
  // Build navigation from the rendered document's headings instead of copying its
  // own TOC. Existing heading IDs stay intact; missing ones are added without
  // changing textContent, so comment offsets and in-document links remain stable.
  const outline = document.getElementById('outline');
  const outlineList = document.getElementById('outline-list');
  const outlineShow = document.getElementById('outline-show');
  const outlineHide = document.getElementById('outline-hide');
  let outlineTargets = [];
  let outlineCurrent = -1;
  const outlineResizer = document.getElementById('outline-resizer');
  const OUTLINE_WIDTH_KEY = 'lan-reader-outline-width';
  const OUTLINE_DEFAULT_WIDTH = 240;
  const OUTLINE_MIN_WIDTH = 200;
  const OUTLINE_MAX_WIDTH = 640;
  let outlineResizeActive = false;

  function currentOutlineWidth() {
    let raw = '';
    if (layout) {
      raw = layout.style.getPropertyValue('--outline-width')
        || window.getComputedStyle(layout).getPropertyValue('--outline-width')
        || '';
    }
    const value = parseFloat(raw);
    return Number.isFinite(value) && value > 0 ? value : OUTLINE_DEFAULT_WIDTH;
  }
  function clampOutlineWidth(width) {
    const viewportMax = Math.max(OUTLINE_MIN_WIDTH, Number(window.innerWidth || 0) - 480);
    const max = Math.min(OUTLINE_MAX_WIDTH, viewportMax);
    return Math.min(max, Math.max(OUTLINE_MIN_WIDTH, Math.round(width)));
  }
  function applyOutlineWidth(width, persist) {
    if (!layout) return;
    const value = clampOutlineWidth(width);
    layout.style.setProperty('--outline-width', value + 'px');
    if (outlineResizer) {
      outlineResizer.setAttribute('aria-valuenow', String(value));
      outlineResizer.setAttribute('aria-valuemin', String(OUTLINE_MIN_WIDTH));
      outlineResizer.setAttribute('aria-valuemax', String(clampOutlineWidth(OUTLINE_MAX_WIDTH)));
    }
    if (persist) {
      try { window.localStorage.setItem(OUTLINE_WIDTH_KEY, String(value)); } catch (_) {}
    }
  }
  function startOutlineResize(event) {
    if (!outlineResizer || outlineResizeActive) return;
    const point = event.touches ? event.touches[0] : event;
    if (!point || (point.button !== undefined && point.button !== 0)) return;
    if (event.cancelable) event.preventDefault();
    outlineResizeActive = true;
    if (typeof outlineResizer.focus === 'function') {
      try { outlineResizer.focus({preventScroll: true}); } catch (_) {}
    }
    const startX = point.clientX;
    const startWidth = currentOutlineWidth();
    const moveName = event.type.indexOf('touch') === 0 ? 'touchmove'
      : (event.type.indexOf('pointer') === 0 ? 'pointermove' : 'mousemove');
    const endName = event.type.indexOf('touch') === 0 ? 'touchend'
      : (event.type.indexOf('pointer') === 0 ? 'pointerup' : 'mouseup');
    function move(moveEvent) {
      if (!outlineResizeActive) return;
      const next = moveEvent.touches ? moveEvent.touches[0] : moveEvent;
      if (!next) return;
      applyOutlineWidth(startWidth + next.clientX - startX, false);
      if (moveEvent.cancelable) moveEvent.preventDefault();
    }
    function end() {
      if (!outlineResizeActive) return;
      outlineResizeActive = false;
      window.removeEventListener(moveName, move);
      window.removeEventListener(endName, end);
      window.removeEventListener('blur', end);
      document.body.classList.remove('outline-resizing');
      outlineResizer.classList.remove('is-dragging');
      applyOutlineWidth(currentOutlineWidth(), true);
    }
    window.addEventListener(moveName, move, {passive: false});
    window.addEventListener(endName, end);
    window.addEventListener('blur', end);
    document.body.classList.add('outline-resizing');
    outlineResizer.classList.add('is-dragging');
    if (event.type.indexOf('pointer') === 0 && outlineResizer.setPointerCapture && event.pointerId !== undefined) {
      try { outlineResizer.setPointerCapture(event.pointerId); } catch (_) {}
    }
  }
  (function initOutlineWidth() {
    let stored = NaN;
    try { stored = Number(window.localStorage.getItem(OUTLINE_WIDTH_KEY)); } catch (_) {}
    applyOutlineWidth(Number.isFinite(stored) && stored > 0 ? stored : OUTLINE_DEFAULT_WIDTH, false);
  })();

  function headingLabel(node) {
    const text = (node.textContent || '').replace(/\s+/g, ' ').trim()
      || String(node.getAttribute('aria-label') || node.title || '').replace(/\s+/g, ' ').trim();
    return text.length > 90 ? text.slice(0, 90) + '…' : text;
  }
  function headingEntries(doc) {
    const found = [];
    doc.body.querySelectorAll('h1, h2, h3, h4, h5, h6').forEach(function (node) {
      // A document may already include its own navigation or table of contents;
      // only actual section headings belong in the reader's outline.
      if (node.closest('nav')) return;
      const label = headingLabel(node);
      if (!label) return;
      found.push({node: node, label: label, level: Number(node.tagName.slice(1))});
    });
    // A lone page title is not a useful sidebar. Don't mutate it just to create
    // an anchor the reader will never use.
    if (found.length < 2) return [];

    const usedIds = new Set();
    doc.querySelectorAll('[id]').forEach(function (node) {
      if (node.id) usedIds.add(node.id);
    });
    let nextGeneratedId = 1;
    found.forEach(function (entry) {
      // Keep authored IDs intact so existing document links continue to work.
      if (!entry.node.id) {
        let generatedId;
        do {
          generatedId = 'reader-outline-' + nextGeneratedId++;
        } while (usedIds.has(generatedId));
        entry.node.id = generatedId;
        usedIds.add(generatedId);
      }
      entry.id = entry.node.id;
    });
    return found;
  }
  function buildOutline() {
    const doc = frameDocument();
    if (!outline || !outlineList) return;
    outlineList.replaceChildren();
    outlineCurrent = -1;
    if (!doc || (kind !== 'text' && kind !== 'issue')) {
      outlineTargets = [];
      setOutline(false, false);
      return;
    }
    const entries = headingEntries(doc);
    outlineTargets = entries.map(function (entry) { return entry.node; });
    if (entries.length < 2) {
      setOutline(false, false);
      return;
    }
    entries.forEach(function (entry, index) {
      const item = document.createElement('li');
      item.className = 'lvl-' + entry.level;
      const link = document.createElement('a');
      link.href = '#' + encodeURIComponent(entry.id);
      link.textContent = entry.label;
      link.title = entry.label;
      link.dataset.index = String(index);
      link.addEventListener('click', function (event) {
        event.preventDefault();
        scrollToOutline(index);
      });
      item.append(link);
      outlineList.append(item);
    });
    // The outline is a permanent reading aid on desktop. At the existing narrow
    // breakpoint it starts closed so it never covers the document; the same
    // toolbar control opens it as a drawer when the reader asks for it.
    setOutline(!isNarrowLayout(), false);
    updateOutlineCurrent();
  }
  function setOutline(open, manageFocus) {
    if (manageFocus === undefined) manageFocus = true;
    if (!outline) return;
    const visible = Boolean(open) && outlineTargets.length >= 2;
    if (visible && isNarrowLayout() && !panel.hidden) setPanel(false, false);
    const wasOpen = !outline.hidden;
    layout.classList.toggle('outline-open', visible);
    outline.hidden = !visible;
    if (outlineShow) {
      outlineShow.hidden = outlineTargets.length < 2 || visible;
      outlineShow.setAttribute('aria-expanded', String(visible));
      outlineShow.setAttribute('aria-label', visible ? '文档目录已打开' : '打开文档目录');
      outlineShow.textContent = '目录';
    }
    updateDrawerBackdrop();
    if (manageFocus && visible && !wasOpen && outlineHide) outlineHide.focus({preventScroll: true});
    if (manageFocus && !visible && wasOpen && outlineShow) outlineShow.focus({preventScroll: true});
  }
  function closeActiveDrawer() {
    if (isNarrowLayout() && outline && !outline.hidden) {
      setOutline(false);
      return true;
    }
    if (!panel.hidden) {
      setPanel(false);
      return true;
    }
    return false;
  }
  function scrollToOutline(index) {
    const target = outlineTargets[index];
    if (!target) return;
    revealFoldAncestors(target, true);
    scrollIntoViewRespectingMotion(target, {block: 'start', behavior: 'smooth'});
    markOutline(index);
  }
  function markOutline(index) {
    if (index === outlineCurrent) return;
    outlineCurrent = index;
    outlineList.querySelectorAll('a').forEach(function (link) {
      const active = Number(link.dataset.index) === index;
      link.classList.toggle('is-active', active);
      if (active) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    });
    const active = outlineList.querySelector('a.is-active');
    if (active && typeof active.scrollIntoView === 'function') {
      active.scrollIntoView({block: 'nearest'});
    }
  }
  function updateOutlineCurrent() {
    const offset = 120;
    let current = -1;
    let lastVisible = -1;
    outlineTargets.forEach(function (node, index) {
      if (node.closest('.reader-fold-body[hidden]') || node.closest('[hidden]')) return;
      lastVisible = index;
      if (node.getBoundingClientRect().top <= offset) current = index;
    });
    const win = frame && frame.contentWindow;
    const doc = frameDocument();
    if (win && doc && lastVisible >= 0) {
      const scrollTop = win.scrollY || doc.documentElement.scrollTop || doc.body.scrollTop || 0;
      const viewport = win.innerHeight || doc.documentElement.clientHeight || 0;
      const height = Math.max(doc.documentElement.scrollHeight || 0, doc.body.scrollHeight || 0);
      if (scrollTop > 0 && viewport > 0 && scrollTop + viewport >= height - 2) current = lastVisible;
    }
    markOutline(current);
  }
  const outlineScrollDocuments = new WeakSet();
  function trackOutline() {
    // The scroll that matters is the document's own, inside the iframe.
    const doc = frameDocument();
    const win = frame && frame.contentWindow;
    if (!doc || !win || outlineScrollDocuments.has(doc)) return;
    outlineScrollDocuments.add(doc);
    let queued = false;
    win.addEventListener('scroll', function () {
      if (queued) return;
      queued = true;
      requestAnimationFrame(function () {
        queued = false;
        updateOutlineCurrent();
      });
    }, {passive: true});
  }
  if (outlineShow) outlineShow.addEventListener('click', function () { setOutline(outline.hidden); });
  if (outlineHide) outlineHide.addEventListener('click', function () { setOutline(false); });
  if (outlineResizer) {
    outlineResizer.addEventListener('pointerdown', startOutlineResize);
    outlineResizer.addEventListener('mousedown', startOutlineResize);
    outlineResizer.addEventListener('touchstart', startOutlineResize, {passive: false});
    outlineResizer.addEventListener('dblclick', function () { applyOutlineWidth(OUTLINE_DEFAULT_WIDTH, true); });
    outlineResizer.addEventListener('keydown', function (event) {
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        event.preventDefault();
        const step = event.key === 'ArrowLeft' ? -16 : 16;
        applyOutlineWidth(currentOutlineWidth() + step, true);
      } else if (event.key === 'Home') {
        event.preventDefault();
        applyOutlineWidth(OUTLINE_DEFAULT_WIDTH, true);
      }
    });
  }
  window.addEventListener('resize', function () { applyOutlineWidth(currentOutlineWidth(), false); });
  if (drawerBackdrop) drawerBackdrop.addEventListener('click', function () {
    if (outline && !outline.hidden) setOutline(false);
    else if (!panel.hidden) setPanel(false);
  });
  function adaptDrawersToViewport() {
    if (isNarrowLayout() && outline && !outline.hidden && !panel.hidden) {
      const focusWasInOutline = outline.contains(document.activeElement);
      setOutline(false, false);
      if (focusWasInOutline) document.getElementById('comments-close').focus({preventScroll: true});
    }
    updateDrawerBackdrop();
  }
  window.addEventListener('resize', adaptDrawersToViewport);
  try {
    const narrowQuery = window.matchMedia('(max-width: 1100px)');
    if (narrowQuery.addEventListener) narrowQuery.addEventListener('change', adaptDrawersToViewport);
    else if (narrowQuery.addListener) narrowQuery.addListener(adaptDrawersToViewport);
  } catch (_) {}

  // ---- Markdown heading folding ------------------------------------------------
  // Ordinary .md documents get collapsible sections. Issue cards, HTML, code and
  // every other preview stay untouched. Controls carry no text of their own, so
  // doc.body.textContent (and therefore every comment anchor offset) is unchanged.
  const foldSections = [];
  let foldSectionByBody = new WeakMap();
  let outlineFoldAll = null;
  let outlineExpandAll = null;
  let foldEligibleDocument = null;

  function foldHeadingLevel(node) {
    return /^H[1-4]$/.test(node.tagName) ? Number(node.tagName.slice(1)) : 0;
  }

  function isFoldableMarkdown(doc) {
    if (kind !== 'text' || !frame) return false;
    let pathname = '';
    try {
      pathname = new URL(frame.getAttribute('src') || '', window.location.href).pathname;
    } catch (_) { return false; }
    if (!/\.md$/i.test(pathname)) return false;
    return !doc.querySelector('[data-file-preview-style], [data-issue-style]');
  }

  function clearSelectionInside(node) {
    const win = frame && frame.contentWindow;
    if (!win) return;
    const selection = win.getSelection();
    if (!selection || selection.rangeCount === 0 || selection.isCollapsed) return;
    const range = selection.getRangeAt(0);
    let touches = false;
    try { touches = range.intersectsNode(node); } catch (_) { touches = node.contains(range.commonAncestorContainer); }
    if (!touches) return;
    selection.removeAllRanges();
    hideSelectionAction();
    pendingSelection = null;
    // Keep a started draft anchored: clearing the DOM selection must not turn it
    // into a silent whole-document comment.
  }

  function setFoldSection(section, expanded, persist) {
    section.expanded = Boolean(expanded);
    section.button.setAttribute('aria-expanded', String(section.expanded));
    section.button.setAttribute('aria-label', (section.expanded ? '折叠章节：' : '展开章节：') + section.label);
    if (section.expanded) {
      section.body.removeAttribute('hidden');
    } else {
      clearSelectionInside(section.body);
      section.body.setAttribute('hidden', 'until-found');
    }
    if (persist !== false) persistFoldState();
    if (outlineTargets.length) requestAnimationFrame(updateOutlineCurrent);
  }

  const FOLD_STATE_PREFIX = 'lan-reader-heading-folds:';
  const foldStateStorageKey = id ? FOLD_STATE_PREFIX + encodeURIComponent(id) : null;
  function readFoldState() {
    if (!foldStateStorageKey) return Object.create(null);
    try {
      const stored = JSON.parse(window.localStorage.getItem(foldStateStorageKey) || '{}');
      return stored && typeof stored === 'object' && !Array.isArray(stored) ? stored : Object.create(null);
    } catch (_) { return Object.create(null); }
  }
  function persistFoldState() {
    if (!foldStateStorageKey) return;
    const collapsed = Object.create(null);
    foldSections.forEach(function (section) {
      if (!section.expanded) collapsed[section.identity] = true;
    });
    try { window.localStorage.setItem(foldStateStorageKey, JSON.stringify(collapsed)); } catch (_) {}
  }
  function normalizedFoldHeading(node) {
    let text = String(node.textContent || '');
    try { text = text.normalize('NFKC'); } catch (_) {}
    return text.replace(/[\u200B-\u200D\uFEFF]/g, '').replace(/\s+/g, ' ').trim().toLowerCase();
  }

  function installFoldControls() {
    if (!outline || !outlineList) return;
    const previous = outline.querySelector('.fold-controls');
    if (previous) previous.remove();
    const controls = document.createElement('div');
    controls.className = 'buttons fold-controls';
    const collapse = document.createElement('button');
    collapse.id = 'outline-fold-all';
    collapse.type = 'button';
    collapse.textContent = '全部折叠';
    collapse.addEventListener('click', function () {
      foldSections.forEach(function (section) { setFoldSection(section, section.level === 1, false); });
      persistFoldState();
    });
    const expand = document.createElement('button');
    expand.id = 'outline-expand-all';
    expand.type = 'button';
    expand.textContent = '全部展开';
    expand.addEventListener('click', function () {
      foldSections.forEach(function (section) { setFoldSection(section, true, false); });
      persistFoldState();
    });
    controls.append(collapse, expand);
    outline.insertBefore(controls, outlineList);
    outlineFoldAll = collapse;
    outlineExpandAll = expand;
  }

  function setupHeadingFolding(doc) {
    const headings = Array.from(doc.body.children).filter(function (node) { return foldHeadingLevel(node) > 0; });
    if (!headings.length) return false;
    const occurrences = new Map();
    const identities = new WeakMap();
    headings.forEach(function (heading) {
      const level = foldHeadingLevel(heading);
      const text = normalizedFoldHeading(heading);
      const base = JSON.stringify([level, text]);
      const occurrence = occurrences.get(base) || 0;
      occurrences.set(base, occurrence + 1);
      identities.set(heading, JSON.stringify([level, text, occurrence]));
    });
    for (let index = headings.length - 1; index >= 0; index--) {
      const heading = headings[index];
      const level = foldHeadingLevel(heading);
      // Move every sibling node, including the whitespace text nodes the Markdown
      // renderer emits between blocks. Moving only elements would reorder text and
      // shift every comment anchor offset.
      let boundary = heading.nextElementSibling;
      while (boundary && !(foldHeadingLevel(boundary) > 0 && foldHeadingLevel(boundary) <= level)) {
        boundary = boundary.nextElementSibling;
      }
      const nodes = [];
      let node = heading.nextSibling;
      while (node && node !== boundary) {
        nodes.push(node);
        node = node.nextSibling;
      }
      const hasContent = nodes.some(function (child) {
        if (child.nodeType === 1) return !/^(SCRIPT|STYLE|LINK|META)$/.test(child.tagName);
        return child.nodeType === 3 && child.nodeValue.trim() !== '';
      });
      if (!hasContent) continue;
      const body = doc.createElement('div');
      body.className = 'reader-fold-body';
      body.id = 'reader-fold-body-' + (foldSections.length + 1);
      nodes.forEach(function (child) { body.append(child); });
      heading.after(body);
      const label = headingLabel(heading);
      const button = doc.createElement('button');
      button.type = 'button';
      button.className = 'reader-fold-toggle';
      button.setAttribute('aria-controls', body.id);
      button.setAttribute('aria-expanded', 'true');
      button.setAttribute('aria-label', '折叠章节：' + label);
      button.title = '折叠/展开章节';
      button.addEventListener('click', function (event) {
        event.preventDefault();
        event.stopPropagation();
        const section = foldSectionByBody.get(body);
        if (section) setFoldSection(section, !section.expanded);
      });
      heading.insertBefore(button, heading.firstChild);
      const section = {
        heading: heading, level: level, body: body, button: button, label: label,
        identity: identities.get(heading), expanded: true
      };
      foldSections.push(section);
      foldSectionByBody.set(body, section);
    }
    if (!foldSections.length) return false;
    installFoldControls();
    const savedFoldState = readFoldState();
    foldSections.forEach(function (section) {
      if (savedFoldState[section.identity] === true) setFoldSection(section, false, false);
    });
    // Prune identities for headings that were removed or renamed, while keeping
    // the remembered state entirely in this browser profile.
    persistFoldState();
    return true;
  }

  function revealFoldAncestors(node, includeOwnSection) {
    if (!node) return;
    if (includeOwnSection && /^H[1-4]$/.test(node.tagName)) {
      const own = foldSections.find(function (section) { return section.heading === node; });
      if (own && !own.expanded) setFoldSection(own, true);
    }
    let body = node.closest ? node.closest('.reader-fold-body') : null;
    while (body) {
      const section = foldSectionByBody.get(body);
      if (section && !section.expanded) setFoldSection(section, true);
      body = body.parentElement && body.parentElement.closest('.reader-fold-body');
    }
  }

  function resetHeadingFolding() {
    foldSections.length = 0;
    foldSectionByBody = new WeakMap();
    outlineFoldAll = null;
    outlineExpandAll = null;
    foldEligibleDocument = null;
    if (outline) {
      const stale = outline.querySelector('.fold-controls');
      if (stale) stale.remove();
    }
  }

  function revealFoldByHash(hash, scroll) {
    const doc = frameDocument();
    if (!doc || !hash || doc !== foldEligibleDocument) return null;
    let id = String(hash).replace(/^#/, '');
    try { id = decodeURIComponent(id); } catch (_) {}
    if (!id) return null;
    const target = doc.getElementById(id);
    if (!target) return null;
    revealFoldAncestors(target, true);
    if (scroll && typeof target.scrollIntoView === 'function') {
      scrollIntoViewRespectingMotion(target, {block: 'start', behavior: 'smooth'});
    }
    return target;
  }

  const linkedDocuments = new WeakSet();
  function wireDocument() {
    const doc = frameDocument();
    if (!doc || doc.readyState === 'loading' || linkedDocuments.has(doc)) return;
    linkedDocuments.add(doc);
    resetHeadingFolding();
    if (doc.head && !doc.querySelector('link[data-reader-style]')) {
      const style = doc.createElement('link');
      style.rel = 'stylesheet'; style.href = LIVEFILE_BASE + '/static/reader.css'; style.dataset.readerStyle = 'true';
      doc.head.append(style);
    }
    doc.addEventListener('mouseup', showSelectionAction);
    doc.addEventListener('touchend', showSelectionAction);
    doc.addEventListener('keyup', function (event) { if (event.shiftKey || event.key === 'Shift') showSelectionAction(); });
    doc.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') closeActiveDrawer();
    });
    doc.addEventListener('selectionchange', function () {
      clearTimeout(selectionTimer);
      selectionTimer = setTimeout(showSelectionAction, 100);
    });
    doc.addEventListener('scroll', function () { hideSelectionAction(); }, true);
    doc.addEventListener('beforematch', function (event) {
      revealFoldAncestors(event.target, true);
    }, true);
    doc.defaultView.addEventListener('hashchange', function () {
      revealFoldByHash(doc.defaultView.location.hash, true);
    });
    doc.addEventListener('click', function (event) {
      const target = event.target && event.target.closest ? event.target : event.target && event.target.parentElement;
      // [data-reader-comment] matches both <mark> (HTML) and <tspan> (inside <svg>).
      const mark = target && target.closest('[data-reader-comment]');
      if (mark && (!frame.contentWindow.getSelection() || frame.contentWindow.getSelection().isCollapsed)) {
        event.preventDefault();
        activateThreads((mark.getAttribute('data-comment-ids') || '').split(','));
        return;
      }
      const markOnly = target && target.closest('[data-reader-mark]');
      if (markOnly && (!frame.contentWindow.getSelection() || frame.contentWindow.getSelection().isCollapsed)) {
        event.preventDefault();
        const ids = (markOnly.getAttribute('data-reader-mark') || '').split(',').filter(Boolean);
        savedMarks = savedMarks.filter(function (item) { return !ids.includes(item.id); });
        persistMarks();
        renderHighlights();
        message('已移除标记。');
        return;
      }
      // A rendered Mermaid diagram is one inline SVG. Clicking it with no text
      // selection opens the cached original through the same image viewer as a
      // normal <img>. Dragging across diagram text leaves a range selected, so
      // the click must not zoom in that case.
      const diagram = target && target.closest && target.closest('svg.mermaid-diagram');
      if (diagram) {
        const selection = frame.contentWindow.getSelection();
        if (!selection || selection.isCollapsed) {
          const sha = diagram.getAttribute('data-mermaid-sha') || '';
          if (/^[0-9a-f]{64}$/.test(sha)) {
            event.preventDefault();
            openImage({
              currentSrc: LIVEFILE_BASE + '/diagram/' + sha + '.svg',
              alt: diagram.getAttribute('aria-label') || 'Mermaid 图表'
            });
            return;
          }
        }
      }
      const image = target && target.closest('img');
      if (image) {
        event.preventDefault();
        openImage(image);
        return;
      }
      const link = target && target.closest('a[href]');
      if (!link) return;
      const href = link.getAttribute('href');
      const result = DocumentAnchors.classifyLink(href);
      if (result.kind === 'fragment') {
        revealFoldByHash(href, false);
        return;
      }
      // A published document may link to an unlisted nested sub-document. Use a
      // normal top-window navigation so Back returns to the exact parent scroll
      // position, and keep Ctrl/Cmd/middle-click as a new tab.
      const internalUrl = result.kind === 'internal' ? result.url
        : (link.hasAttribute('data-nested-doc') ? href : null);
      if (internalUrl) {
        event.preventDefault();
        if (event.metaKey || event.ctrlKey || event.button === 1) {
          window.open(internalUrl, '_blank', 'noopener');
        } else {
          window.location.href = internalUrl;
        }
        return;
      }
      // A link to this same rendered document with a fragment (for example
      // guide.md#detail) must reveal folded ancestors instead of being blocked
      // as a relative link or opening a second tab.
      let sameDocument = false, sameHash = '';
      try {
        const base = new URL(doc.baseURI || doc.URL);
        const resolved = new URL(href, base);
        sameDocument = resolved.origin === base.origin && resolved.pathname === base.pathname
          && resolved.search === base.search && Boolean(resolved.hash);
        sameHash = resolved.hash;
      } catch (_) { sameDocument = false; }
      if (sameDocument) {
        event.preventDefault();
        revealFoldByHash(sameHash, true);
        return;
      }
      event.preventDefault();
      if (result.kind !== 'external' && isSubdoc) return;
      setPanel(true);
      if (result.kind === 'external') {
        // One click opens the link directly in a new tab; no second confirmation.
        window.open(result.url, '_blank', 'noopener,noreferrer');
        return;
      } else if (result.kind === 'relative') {
        message('相对文档未自动发布，当前链接不可用。');
      } else {
        message('只支持打开 HTTP 或 HTTPS 外部链接。');
      }
    }, true);
    if (isFoldableMarkdown(doc)) {
      foldEligibleDocument = doc;
      setupHeadingFolding(doc);
    } else {
      resetHeadingFolding();
    }
    renderHighlights();
    buildOutline();
    trackOutline();
    revealFoldByHash(window.location.hash, true);
  }
  if (frame && kind === 'text') {
    frame.addEventListener('load', wireDocument);
    wireDocument();
  }
  if (frame && kind === 'issue') {
    function wireIssueOutline() {
      const doc = frameDocument();
      if (!doc || doc.readyState === 'loading') return;
      buildOutline();
      trackOutline();
    }
    frame.addEventListener('load', wireIssueOutline);
    wireIssueOutline();
  }
  window.addEventListener('hashchange', function () {
    if (!foldEligibleDocument) return;
    revealFoldByHash(window.location.hash, true);
  });

  function textNodeRange(doc, start, end) {
    const walker = doc.createTreeWalker(doc.body, doc.defaultView.NodeFilter.SHOW_TEXT);
    let node, offset = 0, beginNode = null, beginOffset = 0, endNode = null, endOffset = 0;
    while ((node = walker.nextNode())) {
      const next = offset + node.nodeValue.length;
      if (!beginNode && start >= offset && start < next) { beginNode = node; beginOffset = start - offset; }
      if (end >= offset && end <= next) { endNode = node; endOffset = end - offset; break; }
      offset = next;
    }
    if (!beginNode || !endNode) return null;
    const range = doc.createRange();
    range.setStart(beginNode, beginOffset);
    range.setEnd(endNode, endOffset);
    return range;
  }
  // Where a highlight can be painted: an HTML text node, or an SVG text run. Returns
  // 'html', 'svg' (inside <text>/<tspan>) or null when the text is in neither place.
  function highlightKind(node) {
    for (let parent = node && node.parentNode; parent; parent = parent.parentNode) {
      if (parent.namespaceURI !== SVG_NS) continue;
      if (parent.localName === 'text' || parent.localName === 'tspan') return 'svg';
      // The children of <foreignObject> are XHTML integration points: an HTML
      // <mark> is painted there normally, unlike inside an SVG text run.
      // SVG local names keep camelCase (foreignObject), so compare lowercased.
      if (String(parent.localName).toLowerCase() === 'foreignobject') return 'html';
      return null;
    }
    return 'html';
  }
  function insideMermaidDiagram(node) {
    for (let parent = node && node.parentNode; parent; parent = parent.parentNode) {
      if (parent.nodeType === 1 && parent.namespaceURI === SVG_NS &&
          parent.localName === 'svg' && parent.classList &&
          parent.classList.contains('mermaid-diagram')) return true;
    }
    return false;
  }
  // Version 1 anchors were captured when a diagram was an <img> with no text in
  // body.textContent. To find them again, read the document as if the inline SVG
  // text were absent. Version 2 anchors were captured against the full text.
  //
  // starts[p] is the full-text offset of projected character p; ends[p] is the
  // full-text offset just after projected character p-1. Keeping two maps (not
  // one) means a match ending before a removed diagram maps to the offset before
  // it, while a match starting after the diagram maps past it.
  function buildTextProjection(doc, includeSvg) {
    const walker = doc.createTreeWalker(doc.body, doc.defaultView.NodeFilter.SHOW_TEXT);
    const starts = [];
    const ends = [0];
    let text = '';
    let full = 0;
    let node;
    while ((node = walker.nextNode())) {
      const value = node.nodeValue || '';
      if (!includeSvg && insideMermaidDiagram(node)) {
        full += value.length;
        continue;
      }
      const base = text.length;
      for (let i = 0; i < value.length; i++) {
        starts[base + i] = full + i;
        ends[base + i + 1] = full + i + 1;
      }
      text += value;
      full += value.length;
    }
    return {text: text, starts: starts, ends: ends};
  }
  function anchorVersion(anchor) {
    return anchor && anchor.version === 2 ? 2 : 1;
  }
  // Find an anchor in the projection its version expects, then translate the
  // match back to full-document offsets so the existing TreeWalker/Range code
  // and highlight rendering keep working unchanged.
  function resolveAnchor(doc, anchor, stale, cache) {
    const version = anchorVersion(anchor);
    let projection = cache && cache.get(version);
    if (!projection) {
      projection = buildTextProjection(doc, version === 2);
      if (cache) cache.set(version, projection);
    }
    const found = DocumentAnchors.findAnchor(projection.text, anchor, stale);
    if (found.status !== 'ok') return found;
    return {status: 'ok', start: projection.starts[found.start], end: projection.ends[found.end]};
  }
  function renderHighlights() {
    const doc = frameDocument();
    if (!doc || kind !== 'text') return;
    doc.querySelectorAll('[data-reader-comment], [data-reader-mark]').forEach(function (mark) {
      const parent = mark.parentNode;
      while (mark.firstChild) parent.insertBefore(mark.firstChild, mark);
      parent.removeChild(mark);
      parent.normalize();
    });
    const visibleHash = frameHash();
    const ranges = [];
    const projections = new Map();
    latestComments.forEach(function (comment) {
      if (comment.parent_id !== null || !comment.anchor) return;
      const found = resolveAnchor(doc, comment.anchor, comment.stale || !visibleHash || visibleHash !== comment.source_hash, projections);
      if (found.status === 'ok') ranges.push({start: found.start, end: found.end, commentId: String(comment.id), markId: null});
    });
    savedMarks.forEach(function (mark) {
      const found = resolveAnchor(doc, mark.anchor, !visibleHash || visibleHash !== mark.source_hash, projections);
      if (found.status === 'ok') ranges.push({start: found.start, end: found.end, commentId: null, markId: mark.id});
    });
    if (!ranges.length) return;
    const walker = doc.createTreeWalker(doc.body, doc.defaultView.NodeFilter.SHOW_TEXT);
    const nodes = [];
    let node, offset = 0;
    while ((node = walker.nextNode())) {
      nodes.push({node: node, start: offset, end: offset + node.nodeValue.length});
      offset += node.nodeValue.length;
    }
    nodes.forEach(function (item) {
      const overlapping = ranges.filter(function (r) { return r.start < item.end && r.end > item.start; });
      if (!overlapping.length) return;
      const boundaries = [item.start, item.end];
      overlapping.forEach(function (r) { boundaries.push(Math.max(item.start, r.start), Math.min(item.end, r.end)); });
      const cuts = Array.from(new Set(boundaries)).sort(function (a, b) { return a - b; });
      const fragment = doc.createDocumentFragment();
      for (let i = 0; i < cuts.length - 1; i++) {
        const start = cuts[i], end = cuts[i + 1];
        const piece = doc.createTextNode(item.node.nodeValue.slice(start - item.start, end - item.start));
        const commentIds = overlapping.filter(function (r) { return r.commentId && r.start < end && r.end > start; }).map(function (r) { return r.commentId; });
        const markIds = overlapping.filter(function (r) { return r.markId && r.start < end && r.end > start; }).map(function (r) { return r.markId; });
        const where = highlightKind(item.node);
        // Whitespace-only text cannot be painted (in <svg> the newline between two
        // children never renders at all), and text outside both HTML and SVG text runs
        // has no wrapper to use. Leave it plain rather than create a dead element.
        if ((commentIds.length || markIds.length) && where && piece.nodeValue.trim()) {
          // Text inside an inline <svg> must be wrapped in an SVG element: a <mark> is
          // an HTML element and the SVG renderer does not paint it, so the annotated
          // words vanished from charts. <tspan> is the SVG equivalent; see reader.css.
          const mark = where === 'svg' ? doc.createElementNS(SVG_NS, 'tspan') : doc.createElement('mark');
          const classes = [];
          if (commentIds.length) classes.push('reader-comment');
          if (markIds.length) classes.push('reader-mark');
          mark.setAttribute('class', classes.join(' '));
          if (commentIds.length) {
            mark.setAttribute('data-reader-comment', 'true');
            mark.setAttribute('data-comment-ids', commentIds.join(','));
          }
          if (markIds.length) mark.setAttribute('data-reader-mark', markIds.join(','));
          // No <title> child for SVG: it would become part of textContent and shift
          // every anchor offset. The pointer cursor and the click handler are the hint.
          mark.setAttribute('title', commentIds.length ? '查看 ' + commentIds.length + ' 条评论' : '点击移除标记');
          mark.append(piece);
          fragment.append(mark);
        } else fragment.append(piece);
      }
      item.node.replaceWith(fragment);
    });
  }
  function locate(anchor, stale) {
    const doc = frameDocument();
    if (!doc) return message('文档内容不可读取，请重新加载页面。');
    const found = resolveAnchor(doc, anchor, stale);
    if (found.status === 'missing') return message('原文已变化，找不到这段选中文字。');
    if (found.status === 'unverified') return message('原文已变化，上下文不足或不匹配，无法安全定位。');
    if (found.status !== 'ok') return message('这段文字有多个可能位置，无法唯一定位。');
    const range = textNodeRange(doc, found.start, found.end);
    if (!range) return message('无法定位这段文字。');
    // A comment can span several sections. Expand every collapsed wrapper the
    // resolved range touches, not only the one containing its first character.
    foldSections.forEach(function (section) {
      if (section.expanded) return;
      let intersects = false;
      try { intersects = range.intersectsNode(section.body); } catch (_) { intersects = false; }
      if (intersects) setFoldSection(section, true);
    });
    const selection = frame.contentWindow.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    const target = range.startContainer.parentElement;
    if (target) scrollIntoViewRespectingMotion(target, {block: 'center', behavior: 'smooth'});
    frame.contentWindow.focus();
    message('');
  }
  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function summaryText(text) {
    const characters = Array.from((text || '').replace(/\s+/g, ' ').trim());
    return characters.length > 80 ? characters.slice(0, 79).join('') + '…' : characters.join('');
  }
  function resetAttachments() {
    pendingAttachments = [];
    if (attachmentInput) attachmentInput.value = '';
    if (attachmentPreview) attachmentPreview.replaceChildren();
  }
  function renderAttachmentPreview() {
    if (!attachmentPreview) return;
    attachmentPreview.replaceChildren();
    pendingAttachments.forEach(function (item) {
      const box = element('div', 'attachment-thumb');
      const image = element('img'); image.src = item.url; image.alt = item.filename || '评论图片';
      const remove = element('button', '', '×'); remove.type = 'button'; remove.title = '移除图片';
      remove.addEventListener('click', function () {
        pendingAttachments = pendingAttachments.filter(function (entry) { return entry.id !== item.id; });
        renderAttachmentPreview();
      });
      box.append(image, remove); attachmentPreview.append(box);
    });
  }
  async function uploadAttachment(file) {
    if (!file) return;
    if (pendingAttachments.length >= 5) { message('每条评论最多 5 张图片。'); return; }
    const data = new FormData(); data.append('file', file);
    try {
      const response = await fetch(api + '/attachments', {method: 'POST', body: data});
      if (!response.ok) throw new Error('HTTP ' + response.status);
      const item = await response.json();
      pendingAttachments.push(item);
      renderAttachmentPreview();
    } catch (error) {
      message('图片上传失败：' + error.message);
    }
  }
  if (attachmentInput) attachmentInput.addEventListener('change', function () {
    Array.from(attachmentInput.files || []).forEach(uploadAttachment);
    attachmentInput.value = '';
  });
  function authorTone(name) {
    let hash = 0;
    const text = String(name || '');
    for (let index = 0; index < text.length; index += 1) {
      hash = (hash * 31 + text.charCodeAt(index)) % 8;
    }
    return hash;
  }
  function applyAuthorTone(node, name) {
    node.classList.add('thread-tone-' + authorTone(name));
  }
  function displayComment(comment, parent, replyCount) {
    const node = element(parent ? 'div' : 'details', parent ? 'reply' : 'thread');
    const authorName = String(comment.author || '');
    const initials = Array.from(authorName.trim())[0] || '?';
    applyAuthorTone(node, authorName);
    let body = node;
    if (!parent) {
      node.dataset.commentId = String(comment.id);
      const summary = element('summary', 'thread-summary');
      const summaryMain = element('span', 'thread-summary-main');
      const summaryAuthor = element('span', 'thread-summary-author');
      summaryAuthor.append(
        element('span', 'thread-avatar thread-avatar-summary', initials.toUpperCase()),
        element('strong', 'thread-summary-author-name', authorName)
      );
      const preview = element('span', 'thread-preview');
      if (!comment.anchor) preview.append(element('span', 'thread-whole', '全文评论'));
      preview.append(element('span', 'thread-preview-text', summaryText(comment.anchor ? comment.anchor.exact : comment.text)));
      summaryMain.append(summaryAuthor, preview);
      const meta = element('span', 'thread-summary-meta');
      meta.append(element('span', 'thread-reply-count', (replyCount || 0) + ' 条回复'));
      const chevron = element('span', 'thread-chevron', '⌄');
      chevron.setAttribute('aria-hidden', 'true');
      meta.append(chevron);
      summary.append(summaryMain, meta);
      node.append(summary);
      body = element('div', 'thread-body');
      node.append(body);
    }
    const header = element('div', 'thread-head');
    const who = element('span', 'thread-author');
    who.append(element('span', 'thread-avatar', initials.toUpperCase()));
    who.append(element('strong', 'thread-author-name', authorName));
    header.append(who);
    const date = new Date(comment.created_at);
    header.append(element('time', 'thread-time', Number.isNaN(date.getTime()) ? comment.created_at : date.toLocaleString()));
    body.append(header);
    if (comment.anchor) {
      body.append(element('div', 'quote', comment.anchor.exact));
      const locateButton = element('button', '', '定位原文');
      locateButton.type = 'button';
      locateButton.addEventListener('click', function () {
        const visibleHash = frameHash();
        locate(comment.anchor, comment.stale || !visibleHash || visibleHash !== comment.source_hash);
      });
      body.append(locateButton);
    }
    if (comment.stale) body.append(element('div', 'stale', '原文件已更改，请核对评论位置。'));
    if (comment.text) body.append(element('p', '', comment.text));
    if (Array.isArray(comment.attachments) && comment.attachments.length) {
      const gallery = element('div', 'thread-attachments');
      comment.attachments.forEach(function (item) {
        const image = element('img'); image.src = item.url; image.alt = item.filename || '评论图片';
        image.addEventListener('click', function () { openImage(image); });
        gallery.append(image);
      });
      body.append(gallery);
    }
    if (!parent) {
      const replyButton = element('button', '', '回复');
      replyButton.type = 'button';
      replyButton.addEventListener('click', function () {
        mode = {anchor: null, parent_id: comment.id, source_hash: null};
        modeLabel.textContent = '回复 ' + comment.author;
        scrollIntoViewRespectingMotion(form, {behavior: 'smooth', block: 'center'});
        content.focus();
      });
      body.append(replyButton);
    }
    // A reader may comment but not delete. The server still
    // rejects DELETE; hiding the button only avoids a guaranteed 403. Templates
    // rendered before the flag existed have no attribute and keep the old button.
    if (root.dataset.canDelete !== '0') {
      const deleteButton = element('button', 'comment-delete', '删除');
      deleteButton.type = 'button';
      deleteButton.addEventListener('click', async function () {
        if (!window.confirm('删除这条评论？回复也会一起隐藏（可由管理员恢复）。')) return;
        try {
          const response = await fetch(api + '/' + comment.id, {method: 'DELETE'});
          if (!response.ok) throw new Error('HTTP ' + response.status);
          await refresh();
        } catch (error) {
          window.alert('删除失败：' + error.message);
        }
      });
      body.append(deleteButton);
    }
    return node;
  }
  function orderedRootComments(comments) {
    const doc = kind === 'text' ? frameDocument() : null;
    const visibleHash = frameHash();
    const projections = new Map();
    const roots = comments.filter(function (comment) { return comment.parent_id === null; });
    return roots.map(function (comment) {
      let group = 1;
      let position = 0;
      if (doc && comment.anchor) {
        const found = resolveAnchor(doc, comment.anchor, comment.stale || visibleHash !== comment.source_hash, projections);
        group = found.status === 'ok' ? 0 : 2;
        // Positions are full-text offsets, so version 1 and version 2 comments
        // sort against each other, not against two different projections.
        if (found.status === 'ok') position = found.start;
      }
      return {comment: comment, group: group, position: position};
    }).sort(function (a, b) {
      const order = a.group - b.group || a.position - b.position;
      if (order) return order;
      const aId = Number(a.comment.id), bId = Number(b.comment.id);
      if (Number.isFinite(aId) && Number.isFinite(bId) && aId !== bId) return aId - bId;
      const idOrder = String(a.comment.id).localeCompare(String(b.comment.id));
      return idOrder || String(a.comment.created_at || '').localeCompare(String(b.comment.created_at || ''));
    }).map(function (entry) { return entry.comment; });
  }
  function reorderThreads() {
    const nodes = new Map(Array.from(threads.querySelectorAll(':scope > .thread')).map(function (node) {
      return [node.dataset.commentId, node];
    }));
    orderedRootComments(latestComments).forEach(function (comment) {
      const node = nodes.get(String(comment.id));
      if (node) threads.append(node);
    });
  }
  async function refresh() {
    try {
      const response = await fetch(api, {cache: 'no-store'});
      if (!response.ok) throw new Error('无法读取评论');
      const data = await response.json();
      lastHash = data.source_hash;
      latestComments = data.comments;
      threads.replaceChildren();
      const roots = new Map();
      const replyCounts = new Map();
      for (const comment of data.comments) {
        if (comment.parent_id !== null) replyCounts.set(comment.parent_id, (replyCounts.get(comment.parent_id) || 0) + 1);
      }
      for (const comment of orderedRootComments(data.comments)) {
        const node = displayComment(comment, false, replyCounts.get(comment.id));
        roots.set(comment.id, node);
        threads.append(node);
      }
      for (const comment of data.comments) {
        if (comment.parent_id !== null && roots.has(comment.parent_id)) {
          roots.get(comment.parent_id).querySelector('.thread-body').append(displayComment(comment, true));
        }
      }
      count.textContent = String(roots.size);
      count.hidden = roots.size === 0;
      if (!data.comments.length) threads.append(element('p', 'threads-empty', '还没有评论，选中正文文字或点“评论全文”开始讨论。'));
      renderHighlights();
    } catch (_) { message('无法读取评论，请检查服务是否运行。'); }
  }
  form.addEventListener('submit', async function (event) {
    event.preventDefault();
    if (!commentIdentity && (!author || !author.value.trim())) return message('请填写姓名和评论，或添加图片。');
    if (!content.value.trim() && !pendingAttachments.length) return message('请填写评论，或添加图片。');
    if (!commentIdentity) { try { localStorage.setItem('lan-reader-author', author.value.trim()); } catch (_) {} }
    const payload = {text: content.value, parent_id: mode.parent_id, anchor: mode.anchor,
      attachment_ids: pendingAttachments.map(function (item) { return item.id; })};
    // Signed in, the server ignores any client author; never send one.
    if (!commentIdentity) payload.author = author.value;
    const hash = mode.anchor ? mode.source_hash : (kind === 'text' ? frameHash() : lastHash);
    if (hash) payload.source_hash = hash;
    try {
      const response = await fetch(api, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
      if (response.status === 409) return message('原文件已经更改，请刷新后重新选择并评论。');
      if (!response.ok) throw new Error('提交失败');
      content.value = '';
      resetAttachments();
      setWhole();
      await refresh();
    } catch (_) { message('提交失败，请检查服务后重试。'); }
  });
  if (frame && kind === 'text') frame.addEventListener('load', reorderThreads);
  // Image attachments are administrator-only, so a
  // reader never sees a control that would always answer 403.
  if (root.dataset.canUpload === '0') {
    const picker = document.querySelector('.attachment-picker');
    if (picker) picker.hidden = true;
    if (attachmentInput) attachmentInput.disabled = true;
  }
  // Renewal keeps the document, its comments and its grants; it only moves the
  // expiry forward. Administrators only, enforced again by the server.
  const renewButton = document.getElementById('renew-open');
  if (renewButton) {
    renewButton.addEventListener('click', async function () {
      renewButton.disabled = true;
      try {
        const response = await fetch(LIVEFILE_BASE + '/api/documents/' + encodeURIComponent(id) + '/renew', {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}',
        });
        if (!response.ok) throw new Error('HTTP ' + response.status);
        const data = await response.json();
        setPanel(true);
        message(data.renewed
          ? '已续期，剩余 ' + (data.remaining_days === null ? '不限' : data.remaining_days + ' 天') + '。'
          : '这份文档已暂存，不能续期。');
      } catch (_) {
        setPanel(true);
        message('续期失败，请检查权限后重试。');
      } finally {
        renewButton.disabled = false;
      }
    });
  }
  if (!isSubdoc) refresh();
  else if (count) count.hidden = true;
}());
