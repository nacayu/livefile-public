'use strict';
const assert = require('assert');
const fs = require('fs');
const path = require('path');
function resolveJsdom() {
  const candidates = [];
  if (process.env.JSDOM_MODULE) candidates.push(process.env.JSDOM_MODULE);
  candidates.push('jsdom');
  for (const dir of (process.env.NODE_PATH || '').split(path.delimiter)) {
    if (dir) candidates.push(path.join(dir, 'jsdom'));
  }
  let lastError;
  for (const candidate of candidates) {
    try {
      return require.resolve(candidate);
    } catch (err) {
      lastError = err;
    }
  }
  throw new Error('无法解析 jsdom；请安装 jsdom，或通过 NODE_PATH / JSDOM_MODULE 指向包含 jsdom 的 node_modules 目录。原因: ' + lastError.message);
}
const {JSDOM} = require(resolveJsdom());
const root = path.resolve(__dirname, '..');
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
const readerWindows = new Set();
const FOLD_FIXTURE_BODY = '\n<h1 id="intro">文档标题</h1>\n<p id="intro-body">介绍正文</p>\n' +
  '<h2 id="chapter">第一章</h2>\n<p id="chapter-body">章节正文</p>\n' +
  '<h3 id="subchapter">第一节</h3>\n<p id="subchapter-body">小节正文</p>\n' +
  '<h4 id="细节">细节</h4>\n<p id="detail-body">细节正文</p>\n' +
  '<h2 id="second-chapter">第二章</h2>\n<p id="second-body">第二章正文</p>\n';
const MULTI_HEADING_BODY = '<h1>标题</h1><h2>第一章</h2><p>这里有<strong>选中文字</strong>，可写批注。</p>' +
  '<p>第二段。</p><img src="/asset/test-doc/image.png" alt="架构图">';
function createReader(templateFile, viewportWidth = 1024, options = {}) {
  const docName = options.docName || 'guide.md';
  const documentId = options.documentId || 'test-doc';
  const previewKind = options.previewKind || 'text';
  const previewUrl = options.previewUrl || '/render/test-doc/guide.md';
  const readerStyle = templateFile === 'templates/view.html'
    ? '<link rel="stylesheet" href="/static/reader.css" data-reader-style="true">' : '';
  const previewStyles = (options.filePreviewStyle
    ? '<link rel="stylesheet" href="' + (options.filePreviewHref || '/static/file-preview.css') + '" data-file-preview-style="true">' : '') +
    (options.issueStyle
      ? '<link rel="stylesheet" href="' + (options.issueStyleHref || '/static/reader-preview.css') + '" data-issue-style="true">' : '') +
    (options.unmarkedIssueStyle ? '<link rel="stylesheet" href="/static/reader-preview.css">' : '') +
    (options.unmarkedFilePreviewStyle
      ? '<link rel="stylesheet" href="' + (options.unmarkedFilePreviewHref || '/static/file-preview.css') + '">' : '');
  const bodyContent = options.body || MULTI_HEADING_BODY;
  const identity = options.commentIdentity || '';
  const template = fs.readFileSync(path.join(root, templateFile), 'utf8')
    .replace(/\{% if comment_identity %\} data-comment-identity="1"\{% endif %\}/g,
      identity ? ' data-comment-identity="1"' : '')
    .replace(/\{% if comment_identity %\}([\s\S]*?)\{% else %\}([\s\S]*?)\{% endif %\}/,
      identity ? '$1' : '$2')
    .replace(/\{\{ comment_identity\[:1\]\|upper \}\}/g, identity ? identity.slice(0, 1).toUpperCase() : '')
    .replace(/\{\{ comment_identity \}\}/g, identity)
    .replace(/\{% if preview_url %\}([\s\S]*?)\{% else %\}[\s\S]*?\{% endif %\}/, '$1')
    .replace(/\{% if preview_kind == 'text' %\}([\s\S]*?)\{% endif %\}/g, previewKind === 'text' ? '$1' : '')
    .replace(/\{% if preview_kind == 'issue' %\}([\s\S]*?)\{% endif %\}/g, previewKind === 'issue' ? '$1' : '')
    .replace(/\{% if preview_kind == 'pdf' %\}([\s\S]*?)\{% endif %\}/g, previewKind === 'pdf' ? '$1' : '')
    .replace(/\{% if preview_kind in \('text', 'issue'\) %\}([\s\S]*?)\{% endif %\}/g,
      previewKind === 'text' || previewKind === 'issue' ? '$1' : '')
    .replace(/\{\{ doc.name \}\}/g, docName)
    .replace(/\{\{ doc.id \}\}/g, documentId)
    .replace(/\{\{ preview_kind \}\}/g, previewKind)
    .replace(/\{\{ preview_url \}\}/g, previewUrl)
    .replace(/\{\{ raw_url \}\}/g, '/test-doc/guide.md')
    .replace(/\{\{ base_path \}\}/g, '')
    .replace(/\{\{ initial_theme \}\}/g, options.initialTheme || 'auto')
    .replace(/\{\{ preference_theme \}\}/g, options.preferenceTheme || options.initialTheme || 'auto')
    .replace(/\{\{ preference_page_width \}\}/g, options.pageWidth || 'standard')
    .replace(/\{\{ preference_text_width \}\}/g, options.textWidth || 'full')
    .replace(/\{\{ preference_content_zoom \}\}/g, String(options.contentZoom || 100))
    .replace(/\{\{ '1' if preference_sso else '0' \}\}/g, options.sso ? '1' : '0')
    .replace(/\{\{ '1' if can_delete else '0' \}\}/g, options.canDelete === false ? '0' : '1')
    .replace(/\{\{ url_for\([^}]+\) \}\}/g, '/unused');
  const dom = new JSDOM(template, {url: options.viewUrl || 'http://localhost/view/test-doc/' + docName, runScripts: 'outside-only', pretendToBeVisual: true});
  const w = dom.window;
  if (options.storage) Object.defineProperty(w, 'localStorage', {value: options.storage, configurable: true});
  readerWindows.add(w);
  const doc = w.document, frame = doc.getElementById('document-frame'), fdoc = frame.contentDocument;
  Object.defineProperty(w, 'innerWidth', {value: viewportWidth, configurable: true});
  // jsdom 31 evaluates media queries against its own default width and does
  // not track a redefined innerWidth. Read the live width so layout and resize
  // tests behave like a real browser. windowSetup runs after this and may
  // still override the OS colour scheme.
  w.matchMedia = function (query) {
    const media = String(query);
    const width = Number(w.innerWidth) || viewportWidth;
    const result = {
      matches: false, media,
      onchange: null,
      addListener() {}, removeListener() {},
      addEventListener() {}, removeEventListener() {},
      dispatchEvent() { return false; },
    };
    const max = /\(max-width:\s*(\d+)px\)/.exec(media);
    const min = /\(min-width:\s*(\d+)px\)/.exec(media);
    if (max) result.matches = width <= Number(max[1]);
    if (min) result.matches = width >= Number(min[1]);
    return result;
  };
  if (options.cookie) doc.cookie = options.cookie;
  if (options.windowSetup) options.windowSetup(w, doc);
  fdoc.open();fdoc.write('<!doctype html><html><head><meta name="document-source-sha256" content="abc">' + readerStyle + previewStyles + '</head><body>' + bodyContent + '</body></html>');fdoc.close();
  if (fdoc.readyState === 'loading') Object.defineProperty(fdoc, 'readyState', {value: 'complete', configurable: true});
  const saved = (options.seedComments || []).map(function (comment, index) {
    return Object.assign({
      id: index + 1, parent_id: null, author: '旧读者', text: '',
      source_hash: 'abc', stale: false, created_at: '2026-11-04T00:00:00Z'
    }, comment);
  });
  let nextId = saved.length + 1, serverHash = 'abc';
  w.fetch = async (_url, opts) => {
    if (opts && opts.method === 'POST') {
      const p = JSON.parse(opts.body);
      if (p.source_hash && p.source_hash !== serverHash) return {ok: false, status: 409};
      saved.push({id: nextId++, ...p, source_hash: serverHash, stale: false, created_at: '2026-11-04T00:00:00Z'});
      return {ok: true, status: 201, json: async () => ({id: nextId - 1})};
    }
    return {ok: true, json: async () => ({source_hash: serverHash, comments: saved.map(c => ({...c, stale: c.source_hash !== serverHash}))})};
  };
  const scrollCalls = [];
  w.HTMLElement.prototype.scrollIntoView = function () { scrollCalls.push(this); };
  fdoc.defaultView.HTMLElement.prototype.scrollIntoView = function () { scrollCalls.push(this); };
  const bodyTextBeforeReader = fdoc.body.textContent;
  // The reader shell owns theme.js in <head>. runScripts is 'outside-only', so
  // load it explicitly before view.js instead of weakening the theme contract.
  w.eval(fs.readFileSync(path.join(root, 'static/theme.js'), 'utf8'));
  w.eval(fs.readFileSync(path.join(root, 'static/anchors.js'), 'utf8'));
  w.eval(fs.readFileSync(path.join(root, 'static/view.js'), 'utf8'));
  w.eval(fs.readFileSync(path.join(root, 'static/reading-settings.js'), 'utf8'));
  return {w, doc, frame, fdoc, saved, scrollCalls, bodyTextBeforeReader, settings: w.LivefileReadingSettings, setServerHash: x => { serverHash = x; }};
}
function select(r, first, start, last, end) {
  const range = r.fdoc.createRange();
  range.setStart(first, start); range.setEnd(last, end);
  const selection = r.frame.contentWindow.getSelection();
  selection.removeAllRanges(); selection.addRange(range);
  r.fdoc.dispatchEvent(new r.w.MouseEvent('mouseup', {bubbles: true}));
}
function startComment(r) {
  const pop = r.doc.getElementById('selection-popover');
  assert.strictEqual(pop.hidden, false, 'selection shows inline comment action');
  pop.dispatchEvent(new r.w.MouseEvent('mousedown', {bubbles: true, cancelable: true}));
  pop.click();
  assert.strictEqual(r.doc.getElementById('comments-panel').hidden, false, 'selection opens panel');
}
function createMemoryStorage() {
  const values = new Map();
  return {
    getItem(key) { key = String(key); return values.has(key) ? values.get(key) : null; },
    setItem(key, value) { values.set(String(key), String(value)); },
    removeItem(key) { values.delete(String(key)); },
    clear() { values.clear(); }
  };
}
async function submit(r, text) {
  r.doc.getElementById('author').value = '测试';
  r.doc.getElementById('content').value = text;
  r.doc.getElementById('comment-form').dispatchEvent(new r.w.Event('submit', {bubbles: true, cancelable: true}));
  await tick(); await tick();
}
async function submitCurrentAuthor(r, text) {
  r.doc.getElementById('content').value = text;
  r.doc.getElementById('comment-form').dispatchEvent(new r.w.Event('submit', {bubbles: true, cancelable: true}));
  await tick(); await tick();
}
async function exerciseSsoCommentIdentity() {
  const storage = createMemoryStorage();
  const reads = [];
  const baseGet = storage.getItem.bind(storage);
  storage.getItem = function (key) { reads.push(String(key)); return baseGet(key); };
  const r = createReader('templates/view.html', 1280, {storage, commentIdentity: 'alice'});
  await tick();
  const {doc, saved} = r;
  assert.strictEqual(doc.getElementById('author'), null, 'an SSO identity replaces the author input');
  const chip = doc.querySelector('[data-comment-identity-block]');
  assert.ok(chip, 'SSO renders a read-only identity block');
  assert.ok(chip.textContent.includes('alice'), 'the identity block shows the local part');
  assert.strictEqual(chip.querySelector('.comment-avatar').textContent, 'A', 'the identity block has an initial avatar');
  assert.strictEqual(doc.body.dataset.commentIdentity, '1', 'the body marks the SSO comment identity');

  await submitCurrentAuthor(r, '身份评论');
  assert.strictEqual(saved.length, 1);
  assert.ok(!Object.prototype.hasOwnProperty.call(saved[0], 'author'), 'the client never sends an author');
  assert.ok(!reads.includes('lan-reader-author'), 'the identity UI never reads the author localStorage');
  assert.strictEqual(storage.getItem('lan-reader-author'), null, 'the identity UI never writes the author localStorage');
}
async function exerciseLocalAuthorAndThreadChrome() {
  const storage = createMemoryStorage();
  storage.setItem('lan-reader-author', '保存的名字');
  const r = createReader('templates/view.html', 1280, {storage});
  await tick(); await tick();
  const {doc, saved} = r;
  const author = doc.getElementById('author');
  assert.ok(author, 'without SSO the author input stays');
  assert.strictEqual(author.value, '保存的名字', 'the stored author is restored');
  assert.ok(!doc.querySelector('[data-comment-identity-block]'), 'no identity chip without SSO');
  assert.strictEqual(doc.body.dataset.commentIdentity, undefined, 'no identity flag without SSO');
  const threads = doc.getElementById('threads');
  assert.ok(threads.querySelector('.threads-empty'), 'an empty comment list shows an empty state');
  assert.ok(threads.textContent.includes('还没有评论'));

  await submitCurrentAuthor(r, '本地作者');
  assert.strictEqual(saved[0].author, '保存的名字', 'non-SSO still submits the typed author');
  assert.strictEqual(storage.getItem('lan-reader-author'), '保存的名字', 'non-SSO keeps the author localStorage');
  const head = doc.querySelector('.thread .thread-head');
  assert.ok(head, 'a thread renders a header');
  assert.strictEqual(head.querySelector('.thread-author-name').textContent, '保存的名字');
  assert.strictEqual(head.querySelector('.thread-avatar').textContent, '保', 'the thread header has an initial avatar');
  assert.ok(head.querySelector('time.thread-time'), 'the header pairs the author and the time');
}
async function exercise(template) {
  const r = createReader(template), {w, doc, frame, fdoc, saved} = r;
  await tick();
  assert.strictEqual(doc.getElementById('comments-panel').hidden, true, 'panel starts closed');
  assert.ok(fdoc.querySelector('link[data-reader-style]'), 'responsive styles also load for cached legacy template');
  // Every document gets a left-hand outline built from its own headings.
  assert.ok(doc.getElementById('outline'), 'current and legacy templates both grow an outline');
  const outlineLinks = [...doc.querySelectorAll('#outline-list a')];
  assert.deepStrictEqual(outlineLinks.map(a => a.textContent), ['标题', '第一章'],
    'the outline lists the document headings, not a top-of-page TOC');
  assert.strictEqual(outlineLinks[0].getAttribute('href'), '#reader-outline-1',
    'a heading without an id gets one from the reader');
  assert.strictEqual(doc.getElementById('document-frame').contentDocument.querySelector('h1').id, 'reader-outline-1',
    'the generated id lands on the heading itself so the anchor works');
  assert.strictEqual(doc.getElementById('document-frame').contentDocument.querySelector('h2').id, 'reader-outline-2',
    'each heading gets its own target');
  const image = fdoc.querySelector('img');
  Object.defineProperties(image, {naturalWidth: {value: 1983}, naturalHeight: {value: 1000}});
  image.click();
  const viewer = doc.getElementById('image-viewer');
  assert.ok(viewer && !viewer.hidden, 'clicking a diagram opens a larger view');
  const enlarged = viewer.querySelector('img');
  Object.defineProperties(enlarged, {naturalWidth: {value: 1983}, naturalHeight: {value: 1000}});
  enlarged.dispatchEvent(new w.Event('load'));
  assert.strictEqual(enlarged.style.height, 'auto', 'zoom preserves the image aspect ratio');
  const initialWidth = parseFloat(enlarged.style.width);
  doc.getElementById('image-zoom-in').click();
  assert.ok(parseFloat(enlarged.style.width) > initialWidth, 'diagram can be magnified');
  doc.getElementById('image-zoom-out').click();
  assert.ok(Math.abs(parseFloat(enlarged.style.width) - initialWidth) < 1, 'diagram can be reduced');
  const canvas = viewer.querySelector('.image-canvas');
  canvas.dispatchEvent(new w.WheelEvent('wheel', {deltaY: -120, bubbles: true, cancelable: true}));
  assert.ok(parseFloat(enlarged.style.width) > initialWidth, 'mouse wheel zooms the preview in');
  canvas.dispatchEvent(new w.WheelEvent('wheel', {deltaY: 120, bubbles: true, cancelable: true}));
  assert.ok(Math.abs(parseFloat(enlarged.style.width) - initialWidth) < 1, 'reverse wheel zooms the preview out');
  doc.dispatchEvent(new w.KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
  assert.strictEqual(viewer.hidden, true, 'Escape closes the preview');
  const original = fdoc.body.textContent;
  let node = fdoc.querySelector('strong').firstChild;
  select(r, node, 0, node, node.length);
  startComment(r);
  assert.ok(doc.getElementById('comment-mode').textContent.includes('选中文字'));
  await submit(r, '建议');
  assert.strictEqual(saved.length, 1); assert.strictEqual(saved[0].anchor.exact, '选中文字');
  assert.strictEqual(saved[0].source_hash, 'abc');
  assert.ok(fdoc.querySelector('mark.reader-comment'), 'saved selection is marked in document');
  assert.strictEqual(fdoc.body.textContent, original, 'rendering highlights must not alter document text');
  doc.getElementById('comments-close').click();
  assert.strictEqual(doc.getElementById('comments-panel').hidden, true, 'panel closes');
  fdoc.querySelector('mark.reader-comment').click();
  assert.strictEqual(doc.getElementById('comments-panel').hidden, false, 'click highlight opens thread');
  assert.ok(doc.querySelector('.thread.active'), 'clicked comment thread is active');
  // Pick the reply button by its label, not by position: a delete button now follows it.
  [...doc.querySelectorAll('.thread button')].find(b => b.textContent === '回复').click();
  await submit(r, '回复内容');
  assert.strictEqual(saved[1].parent_id, saved[0].id, 'reply attaches to the original thread');
  assert.ok(doc.querySelector('.reply').textContent.includes('回复内容'));
  doc.getElementById('comments-close').click(); doc.getElementById('comments-toggle').click();
  assert.strictEqual(doc.getElementById('comments-panel').hidden, false, 'header opens comments');
  assert.strictEqual(doc.getElementById('comments-toggle').getAttribute('aria-expanded'), 'true');
  // A second, overlapping selection must keep both comment threads reachable.
  node = fdoc.querySelector('strong mark').firstChild;
  select(r, node, 1, node, node.length);
  startComment(r); await submit(r, '第二条');
  assert.strictEqual(saved[2].anchor.exact, '中文字');
  const overlap = Array.from(fdoc.querySelectorAll('mark.reader-comment')).find(m => m.dataset.commentIds.split(',').length === 2);
  assert.ok(overlap, 'overlapping selections preserve both comment ids');
  frame.contentWindow.getSelection().removeAllRanges(); overlap.click();
  assert.strictEqual(doc.querySelectorAll('.thread.active').length, 2, 'overlapping comment threads open together');
  assert.strictEqual(fdoc.body.textContent, original);
  // A source change while the editor is open cannot silently relocate the comment.
  node = fdoc.querySelector('strong mark').firstChild;
  select(r, node, 0, node, 1); startComment(r);
  r.setServerHash('new-hash');
  fdoc.querySelector('meta[name="document-source-sha256"]').content = 'new-hash';
  await submit(r, '旧选区不能发送');
  assert.strictEqual(saved.length, 3, 'comment keeps the selection source hash');
  assert.ok(doc.getElementById('notice').textContent.includes('原文件已经更改'));
  // Text inside an inline <svg> must be marked with an SVG element. Wrapping it in an
  // HTML <mark> made the annotated words vanish from charts: the SVG renderer does not
  // paint HTML children of <text>. Which element is used is a namespace decision, so it
  // is testable without pixel rendering.
  const svg = fdoc.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const svgText = fdoc.createElementNS('http://www.w3.org/2000/svg', 'text');
  svgText.textContent = '图表里的标注文字';
  svg.append(svgText);
  fdoc.body.append(svg);
  node = svgText.firstChild;
  select(r, node, 0, node, node.length);
  startComment(r);
  await submit(r, '图上的评论');
  const chartMark = fdoc.querySelector('svg [data-reader-comment]');
  assert.ok(chartMark, 'text selected inside a chart is highlighted too');
  assert.strictEqual(chartMark.namespaceURI, 'http://www.w3.org/2000/svg',
    'a highlight inside <svg> must be an SVG element; an HTML <mark> is never painted there');
  assert.strictEqual(chartMark.localName, 'tspan', 'tspan is the SVG text-run element');
  assert.strictEqual(chartMark.textContent, '图表里的标注文字', 'chart text stays visible after highlighting');
  chartMark.dispatchEvent(new w.MouseEvent('click', {bubbles: true}));
  assert.ok(Array.from(doc.querySelectorAll('.thread.active')).some(t => t.textContent.includes('图上的评论')),
    'clicking a highlight inside a chart opens its thread');
  assert.strictEqual(fdoc.querySelectorAll('svg [data-reader-comment]').length, 1,
    're-rendering replaces the chart highlight instead of stacking a second one');
}

async function exerciseIndependentPanelButtons() {
  const {w, doc, fdoc} = createReader('templates/view.html', 1280);
  await tick();
  const outline = doc.getElementById('outline');
  const outlineToggle = doc.getElementById('outline-show');
  const comments = doc.getElementById('comments-panel');
  const commentsToggle = doc.getElementById('comments-toggle');
  assert.strictEqual(outline.hidden, false, 'desktop opens the outline by default');
  assert.strictEqual(outlineToggle.hidden, true, 'the toolbar button is unnecessary while the outline is visible');
  assert.strictEqual(comments.hidden, true, 'comments start closed independently');

  doc.getElementById('outline-hide').click();
  assert.strictEqual(outline.hidden, true, 'the sidebar close affordance can hide the outline');
  assert.strictEqual(outlineToggle.hidden, false, 'a toolbar shortcut appears only after the outline is closed');
  outlineToggle.click();
  assert.strictEqual(outline.hidden, false, 'toolbar shortcut reopens the outline');
  assert.strictEqual(comments.hidden, true, 'opening outline leaves comments closed');
  commentsToggle.click();
  assert.strictEqual(comments.hidden, false, 'comments toggle opens comments');
  assert.ok(doc.getElementById('reader-layout').classList.contains('comments-open'),
    'opening comments marks the layout so the comments column receives space');
  assert.strictEqual(outline.hidden, false, 'opening comments leaves outline open');
  fdoc.querySelector('p').click();
  assert.strictEqual(comments.hidden, false, 'clicking document text does not dismiss comments');
  assert.ok(doc.getElementById('reader-layout').classList.contains('comments-open'),
    'clicking document text keeps the comments layout column open');
  doc.getElementById('outline-hide').click();
  assert.strictEqual(outline.hidden, true, 'outline close button closes directory');
  assert.strictEqual(comments.hidden, false, 'closing outline leaves comments open');
  outlineToggle.click();
  assert.strictEqual(outline.hidden, false, 'outline toggle reopens directory');
  assert.strictEqual(comments.hidden, false, 'reopening outline leaves comments open');
  doc.getElementById('comments-close').click();
  assert.ok(!doc.getElementById('reader-layout').classList.contains('comments-open'),
    'closing comments releases its layout column');
  assert.strictEqual(outline.hidden, false, 'closing comments leaves outline open');
  doc.getElementById('outline-hide').click();
  assert.strictEqual(outline.hidden, true, 'outline close button closes directory');
  assert.strictEqual(comments.hidden, true, 'both panels can be closed independently');
}

async function exerciseNarrowPanelControls() {
  const {w, doc} = createReader('templates/view.html', 390);
  await tick();
  const outline = doc.getElementById('outline');
  const outlineToggle = doc.getElementById('outline-show');
  const comments = doc.getElementById('comments-panel');
  const commentsToggle = doc.getElementById('comments-toggle');
  const backdrop = doc.getElementById('reader-drawer-backdrop');
  assert.ok(backdrop, 'narrow drawers have a backdrop');
  assert.strictEqual(outline.hidden, true, 'narrow outline starts closed');
  assert.strictEqual(outlineToggle.hidden, false, 'narrow outline can be reopened from the toolbar');
  assert.strictEqual(backdrop.hidden, true, 'backdrop starts hidden');
  outlineToggle.click();
  assert.strictEqual(outline.hidden, false, 'narrow outline button opens directory');
  assert.strictEqual(comments.hidden, true, 'opening the outline leaves comments closed');
  assert.strictEqual(backdrop.hidden, false, 'opening a narrow drawer reveals its backdrop');
  backdrop.click();
  assert.strictEqual(outline.hidden, true, 'backdrop click closes the outline');
  assert.strictEqual(backdrop.hidden, true, 'backdrop hides after closing the outline');

  commentsToggle.click();
  assert.strictEqual(comments.hidden, false, 'comments button opens the narrow comments drawer');
  assert.strictEqual(outline.hidden, true, 'comments drawer keeps the outline closed');
  assert.strictEqual(backdrop.hidden, false, 'comments drawer uses the same backdrop');
  doc.dispatchEvent(new w.KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
  assert.strictEqual(comments.hidden, true, 'Escape closes the comments drawer');
  assert.strictEqual(backdrop.hidden, true, 'Escape also dismisses the backdrop');

  outlineToggle.click();
  commentsToggle.click();
  assert.strictEqual(outline.hidden, true, 'opening comments closes an already-open outline');
  assert.strictEqual(comments.hidden, false, 'comments is the only open narrow drawer');
  doc.getElementById('comments-close').click();
  assert.strictEqual(comments.hidden, true, 'the drawer close affordance closes comments');
  commentsToggle.click();
  assert.strictEqual(comments.hidden, false, 'comments can be reopened after closing');
  assert.strictEqual(outlineToggle.hidden, false, 'outline remains available from the toolbar');
  w.close();
}

async function exerciseDrawerResizeExclusivity() {
  const {w, doc} = createReader('templates/view.html', 1280);
  await tick();
  const outline = doc.getElementById('outline');
  const comments = doc.getElementById('comments-panel');
  doc.getElementById('comments-toggle').click();
  assert.strictEqual(outline.hidden, false, 'desktop keeps the outline open independently');
  assert.strictEqual(comments.hidden, false, 'desktop keeps comments open independently');
  Object.defineProperty(w, 'innerWidth', {value: 390, configurable: true});
  w.dispatchEvent(new w.Event('resize'));
  assert.strictEqual(outline.hidden, true, 'resizing to narrow layout closes one of two open drawers');
  assert.strictEqual(comments.hidden, false, 'resizing preserves the comments drawer');
  assert.strictEqual(doc.getElementById('reader-drawer-backdrop').hidden, false,
    'resizing with a drawer open activates the narrow backdrop');
  w.close();
}

async function exerciseSelectionMark() {
  const storage = createMemoryStorage();
  const first = createReader('templates/view.html', 1280, {storage});
  await tick();
  const {w, doc, fdoc} = first;
  const target = fdoc.querySelector('p strong').firstChild;
  select(first, target, 0, target, target.length);
  assert.strictEqual(doc.getElementById('selection-actions').hidden, false,
    'selecting text opens the action menu');
  assert.strictEqual(doc.getElementById('selection-mark').hidden, false,
    'the action menu offers a mark action next to the comment action');
  doc.getElementById('selection-mark').click();
  assert.strictEqual(doc.getElementById('selection-actions').hidden, true,
    'marking closes the action menu');
  const highlight = fdoc.querySelector('[data-reader-mark]');
  assert.ok(highlight, 'the selected text is highlighted');
  assert.strictEqual(highlight.textContent, target.textContent, 'the highlight covers the selection');
  const stored = JSON.parse(storage.getItem('lan-reader-marks:test-doc') || '[]');
  assert.strictEqual(stored.length, 1, 'the personal mark is persisted');
  assert.strictEqual(stored[0].anchor.exact, target.textContent, 'the persisted anchor keeps the selected text');

  const second = createReader('templates/view.html', 1280, {storage});
  await tick();
  const restored = second.fdoc.querySelector('[data-reader-mark]');
  assert.ok(restored, 'a new reader restores the personal mark');
  assert.strictEqual(restored.textContent, target.textContent, 'the restored mark covers the same text');
  restored.dispatchEvent(new w.MouseEvent('click', {bubbles: true}));
  assert.strictEqual(second.fdoc.querySelector('[data-reader-mark]'), null,
    'clicking a mark-only highlight removes it');
  assert.strictEqual(JSON.parse(storage.getItem('lan-reader-marks:test-doc') || '[]').length, 0,
    'removing a mark updates the stored list');
  second.w.close();
  w.close();
}

async function exerciseOutlineResize() {
  const storage = createMemoryStorage();
  const first = createReader('templates/view.html', 1280, {storage});
  await tick();
  const {w, doc} = first;
  const layout = doc.getElementById('reader-layout');
  const handle = doc.getElementById('outline-resizer');
  assert.ok(handle, 'the outline exposes a resize handle');
  assert.strictEqual(layout.style.getPropertyValue('--outline-width'), '240px',
    'the outline starts at the default width');
  assert.strictEqual(handle.getAttribute('aria-valuenow'), '240',
    'the resize handle publishes its current width');

  handle.dispatchEvent(new w.MouseEvent('mousedown', {bubbles: true, cancelable: true, button: 0, clientX: 240}));
  w.dispatchEvent(new w.MouseEvent('mousemove', {bubbles: true, clientX: 360}));
  w.dispatchEvent(new w.MouseEvent('mouseup', {bubbles: true}));
  assert.strictEqual(layout.style.getPropertyValue('--outline-width'), '360px',
    'dragging right widens the outline');
  assert.strictEqual(storage.getItem('lan-reader-outline-width'), '360',
    'the chosen width is persisted');

  const second = createReader('templates/view.html', 1280, {storage});
  await tick();
  assert.strictEqual(second.doc.getElementById('reader-layout').style.getPropertyValue('--outline-width'), '360px',
    'a new reader restores the persisted width');
  second.w.close();

  handle.dispatchEvent(new w.MouseEvent('mousedown', {bubbles: true, cancelable: true, button: 0, clientX: 360}));
  w.dispatchEvent(new w.MouseEvent('mousemove', {bubbles: true, clientX: 5000}));
  w.dispatchEvent(new w.MouseEvent('mouseup', {bubbles: true}));
  assert.strictEqual(layout.style.getPropertyValue('--outline-width'), '640px',
    'dragging past the viewport clamps to the maximum width');
  handle.dispatchEvent(new w.KeyboardEvent('keydown', {key: 'ArrowLeft', bubbles: true}));
  assert.strictEqual(layout.style.getPropertyValue('--outline-width'), '624px',
    'keyboard resizing works from the separator');
  handle.dispatchEvent(new w.MouseEvent('dblclick', {bubbles: true}));
  assert.strictEqual(layout.style.getPropertyValue('--outline-width'), '240px',
    'double click restores the default width');

  const cached = createReader('templates/view.html', 1280, {
    storage: createMemoryStorage(),
    windowSetup(w, doc) {
      const wrap = doc.getElementById('selection-actions');
      const old = doc.getElementById('selection-popover');
      wrap.remove();
      old.hidden = true;
      doc.body.append(old);
    }
  });
  await tick();
  const cachedTarget = cached.fdoc.querySelector('p strong').firstChild;
  select(cached, cachedTarget, 0, cachedTarget, cachedTarget.length);
  assert.strictEqual(cached.doc.getElementById('selection-actions').hidden, false,
    'a cached template with the old single button still gets the two-action menu');
  assert.strictEqual(cached.doc.querySelectorAll('#selection-popover').length, 1,
    'migrating the old button does not duplicate its id');
  assert.ok(cached.doc.getElementById('selection-mark'), 'the cached template gains the mark action');
  cached.w.close();

  const legacy = createReader('tests/fixtures/legacy_view.html', 1280, {storage: createMemoryStorage()});
  await tick();
  assert.ok(legacy.doc.getElementById('outline-resizer'),
    'cached legacy templates also receive the resize handle');
  legacy.w.close();
  w.close();
}

async function exerciseOutlineDefaultAndHeadingLevels() {
  const r = createReader('templates/view.html', 1280, {
    body: '<div id="reader-outline-1"></div><h1>总览</h1><h2 id="authored-section">架构</h2>' +
      '<h3>模块</h3><h4>细节</h4><h5>补充</h5><h6>备注</h6>'
  });
  await tick();
  const {doc, fdoc} = r;
  const links = [...doc.querySelectorAll('#outline-list a')];
  assert.strictEqual(doc.getElementById('outline').hidden, false,
    'a multi-heading document shows its outline immediately on desktop');
  assert.ok(doc.getElementById('reader-layout').classList.contains('outline-open'),
    'the open sidebar receives its own desktop layout column');
  assert.strictEqual(doc.getElementById('outline-show').hidden, true,
    'desktop does not hide the default sidebar behind a toolbar button');
  assert.deepStrictEqual(links.map(link => link.textContent), ['总览', '架构', '模块', '细节', '补充', '备注'],
    'all h1–h6 headings appear in document order');
  assert.deepStrictEqual([...doc.querySelectorAll('#outline-list li')].map(item => item.className),
    ['lvl-1', 'lvl-2', 'lvl-3', 'lvl-4', 'lvl-5', 'lvl-6'],
    'each heading level maps to a matching indentation tier');
  assert.strictEqual(links[0].getAttribute('href'), '#reader-outline-2',
    'generated IDs avoid collisions with existing document IDs');
  assert.strictEqual(fdoc.querySelector('h1').id, 'reader-outline-2');
  assert.strictEqual(fdoc.getElementById('authored-section').id, 'authored-section',
    'existing heading IDs are reused, not replaced');
  assert.strictEqual(fdoc.body.textContent, r.bodyTextBeforeReader,
    'building the outline and assigning IDs does not change comment anchor text offsets');

  links[1].click();
  assert.ok(r.scrollCalls.includes(fdoc.getElementById('authored-section')),
    'clicking an outline item scrolls to its heading');
  assert.strictEqual(links[1].getAttribute('aria-current'), 'location',
    'the active section is exposed accessibly as well as visually');
  r.w.close();

  const issue = createReader('templates/view.html', 1280, {
    previewKind: 'issue', body: '<h1>需求</h1><h2>验收</h2>'
  });
  await tick();
  assert.strictEqual(issue.doc.getElementById('outline').hidden, false,
    'issue previews also get an outline when they have multiple headings');
  issue.w.close();

  const single = createReader('templates/view.html', 1280, {body: '<h1>只有一个标题</h1><p>正文</p>'});
  await tick();
  assert.strictEqual(single.doc.getElementById('outline').hidden, true,
    'a document with fewer than two headings does not show an empty sidebar');
  assert.ok(!single.doc.getElementById('reader-layout').classList.contains('outline-open'),
    'the reading column returns to full width when there is no useful outline');
  assert.strictEqual(single.doc.getElementById('outline-show').hidden, true,
    'a one-heading document has no directory toggle');
  assert.strictEqual(single.fdoc.querySelector('h1').id, '',
    'a lone heading is not mutated with an unused generated anchor');
  single.w.close();

  const plain = createReader('templates/view.html', 1280, {
    docName: 'notes.txt', previewUrl: '/render/test-doc/notes.txt', body: '<pre>plain text, no heading elements</pre>'
  });
  await tick();
  assert.strictEqual(plain.doc.getElementById('outline').hidden, true,
    'plain text previews do not leave an empty outline column');
  plain.w.close();

  const directory = createReader('templates/view.html', 1280, {
    previewKind: 'directory', body: '<h1>Bundle</h1><h2>Files</h2>'
  });
  await tick();
  assert.strictEqual(directory.doc.getElementById('outline').hidden, true,
    'directory bundle pages never grow a document outline');
  directory.w.close();
}

async function exerciseMarkdownFoldTypeGates() {
  const cases = [
    {label: '.md document activates folding', options: {docName: 'guide.md', previewUrl: '/render/test-doc/guide.md'}, foldable: true},
    {label: 'uppercase .MD document activates folding', options: {docName: 'guide.MD', previewUrl: '/render/test-doc/guide.MD'}, foldable: true},
    {label: '.md review query does not change the iframe pathname', options: {docName: 'guide.md', previewUrl: '/render/test-doc/guide.md?mode=review'}, foldable: true},
    {label: 'outer filename .md.html is not an iframe .md pathname', options: {docName: 'guide.md.html', previewUrl: '/render/test-doc/guide.md.html'}, foldable: false},
    {label: '.md appearing only in the iframe query is excluded', options: {docName: 'guide.txt', previewUrl: '/render/test-doc/guide.txt?source=guide.md'}, foldable: false},
    {label: 'iframe pathname, not outer filename, controls activation', options: {docName: 'guide.md', previewUrl: '/render/test-doc/sample.py'}, foldable: false},
    {label: 'Markdown iframe pathname activates despite an unrelated outer filename', options: {docName: 'sample.py', previewUrl: '/render/test-doc/guide.md'}, foldable: true},
    {label: '.markdown is excluded', options: {docName: 'guide.markdown', previewUrl: '/render/test-doc/guide.markdown'}, foldable: false},
    {label: 'issue preview kind is excluded even for .md', options: {docName: 'guide.md', previewKind: 'issue', previewUrl: '/render/test-doc/guide.md'}, foldable: false},
    {label: 'issue stylesheet marker is an independent exclusion gate', options: {docName: 'guide.md', previewUrl: '/render/test-doc/guide.md', issueStyle: true, issueStyleHref: '/static/reader-preview.css'}, foldable: false},
    {label: 'unmarked issue stylesheet name does not exclude .md', options: {docName: 'guide.md', previewUrl: '/render/test-doc/guide.md', unmarkedIssueStyle: true}, foldable: true},
    {label: 'file preview stylesheet marker is an independent exclusion gate', options: {docName: 'guide.md', previewUrl: '/render/test-doc/guide.md', filePreviewStyle: true, filePreviewHref: '/static/reader-preview.css'}, foldable: false},
    {label: 'unmarked preview stylesheet with the same href does not exclude .md', options: {docName: 'guide.md', previewUrl: '/render/test-doc/guide.md', unmarkedFilePreviewStyle: true, unmarkedFilePreviewHref: '/static/reader-preview.css'}, foldable: true},
    {label: 'HTML pathname is excluded', options: {docName: 'guide.html', previewUrl: '/render/test-doc/guide.html'}, foldable: false},
    {label: 'code pathname and file-preview marker are excluded', options: {docName: 'sample.py', previewUrl: '/render/test-doc/sample.py', filePreviewStyle: true}, foldable: false},
    {label: 'cached legacy non-Markdown preview is excluded', template: 'tests/fixtures/legacy_view.html', options: {docName: 'sample.py', previewUrl: '/render/test-doc/sample.py', filePreviewStyle: true}, foldable: false}
  ];
  for (const item of cases) {
    const r = createReader(item.template || 'templates/view.html', 1024, item.options);
    await tick();
    const hasFoldControls = r.fdoc.querySelectorAll('.reader-fold-toggle').length > 0;
    assert.strictEqual(hasFoldControls, item.foldable, item.label);
    if (item.foldable) {
      assert.ok(r.doc.getElementById('outline-fold-all'), item.label + ': global collapse is available');
      assert.ok(r.doc.getElementById('outline-expand-all'), item.label + ': global expand is available');
    } else {
      assert.strictEqual(r.doc.getElementById('outline-fold-all'), null, item.label + ': global collapse is absent');
      assert.strictEqual(r.doc.getElementById('outline-expand-all'), null, item.label + ': global expand is absent');
    }
  }
}

async function exerciseMarkdownHeadingFolding() {
  const r = createReader('templates/view.html', 1024, {body: FOLD_FIXTURE_BODY});
  const {w, doc, fdoc} = r;
  await tick();
  const originalText = r.bodyTextBeforeReader;
  const byHeading = id => fdoc.getElementById(id).querySelector('.reader-fold-toggle');
  const controlledBody = id => fdoc.getElementById(byHeading(id).getAttribute('aria-controls'));
  const toggles = Array.from(fdoc.querySelectorAll('.reader-fold-toggle'));
  assert.strictEqual(toggles.length, 5, 'every h1–h4 heading with following section content gets one fold button');
  assert.ok(fdoc.querySelectorAll('.reader-fold-body').length === toggles.length, 'every toggle controls one section body');
  const sectionParagraphs = {
    intro: 'intro-body',
    chapter: 'chapter-body',
    subchapter: 'subchapter-body',
    细节: 'detail-body',
    'second-chapter': 'second-body'
  };
  const sectionBodies = new Set();
  for (const heading of ['intro', 'chapter', 'subchapter', '细节', 'second-chapter']) {
    const button = byHeading(heading);
    assert.strictEqual(button.textContent, '', 'fold buttons add no text nodes');
    assert.strictEqual(button.getAttribute('aria-expanded'), 'true', 'sections start expanded');
    const body = fdoc.getElementById(button.getAttribute('aria-controls'));
    assert.ok(body, 'aria-controls points at a section body');
    assert.strictEqual(sectionBodies.has(body), false, 'each heading controls a distinct wrapper');
    sectionBodies.add(body);
    assert.strictEqual(body.hasAttribute('hidden'), false, 'sections are expanded on initial load');
    assert.ok(body.contains(fdoc.getElementById(sectionParagraphs[heading])), heading + ' wrapper contains its section paragraph');
  }
  assert.strictEqual(sectionBodies.size, 5, 'all five headings control distinct wrappers');
  assert.strictEqual(fdoc.body.textContent, originalText, 'fold setup does not change document text');

  const subsectionToggle = byHeading('subchapter');
  subsectionToggle.click();
  assert.strictEqual(subsectionToggle.getAttribute('aria-expanded'), 'false', 'individual button collapses its section');
  assert.strictEqual(controlledBody('subchapter').getAttribute('hidden'), 'until-found', 'collapse uses hidden=until-found');
  assert.strictEqual(fdoc.body.textContent, originalText, 'collapsing an individual section does not change anchor text');
  subsectionToggle.click();
  assert.strictEqual(subsectionToggle.getAttribute('aria-expanded'), 'true', 'individual button expands its section');
  assert.strictEqual(controlledBody('subchapter').hasAttribute('hidden'), false);
  assert.strictEqual(fdoc.body.textContent, originalText, 'expanding an individual section does not change anchor text');

  subsectionToggle.click();
  assert.strictEqual(fdoc.body.textContent, originalText, 'collapsing the child before its parent does not change anchor text');
  byHeading('chapter').click();
  assert.strictEqual(controlledBody('chapter').getAttribute('hidden'), 'until-found', 'collapsing a parent hides its entire section body');
  assert.strictEqual(byHeading('chapter').getAttribute('aria-expanded'), 'false', 'collapsed parent button reports its state');
  assert.strictEqual(fdoc.body.textContent, originalText, 'collapsing the parent does not change anchor text');
  byHeading('chapter').click();
  assert.strictEqual(byHeading('chapter').getAttribute('aria-expanded'), 'true', 'parent section reopens');
  assert.strictEqual(controlledBody('chapter').hasAttribute('hidden'), false, 'reopening a parent reveals its body');
  assert.ok(controlledBody('chapter').contains(controlledBody('subchapter')), 'nested section body is inside its parent wrapper');
  assert.strictEqual(subsectionToggle.getAttribute('aria-expanded'), 'false', 'child section preserves its collapsed state');
  assert.strictEqual(controlledBody('subchapter').getAttribute('hidden'), 'until-found');
  assert.strictEqual(byHeading('细节').getAttribute('aria-expanded'), 'true', 'expanded descendant remains expanded when parent reopens');
  assert.strictEqual(controlledBody('细节').hasAttribute('hidden'), false, 'expanded descendant body remains visible when parent reopens');
  assert.strictEqual(fdoc.body.textContent, originalText, 'reopening the parent does not change anchor text');

  const h1Body = controlledBody('intro');
  const assertH1SectionVisible = () => {
    const heading = fdoc.getElementById('intro');
    const introBody = fdoc.getElementById('intro-body');
    assert.ok(heading.isConnected && !heading.hidden && !heading.closest('[hidden]'), 'h1 heading remains visible');
    assert.ok(h1Body.contains(introBody), 'h1 section retains its introduction paragraph');
    assert.ok(introBody.isConnected && !introBody.hidden && !introBody.closest('[hidden]'), 'h1 introduction paragraph has no hidden ancestor');
    assert.ok(!h1Body.hasAttribute('hidden') && !h1Body.closest('[hidden]'), 'h1 section body has no hidden ancestor');
  };
  doc.getElementById('outline-fold-all').click();
  const foldStateKey = 'lan-reader-heading-folds:test-doc';
  const foldedState = JSON.parse(w.localStorage.getItem(foldStateKey));
  assert.strictEqual(Object.keys(foldedState).length, 4, 'Collapse All stores each collapsed non-h1 section');
  assert.ok(!Object.keys(foldedState).includes('[1,"文档标题",0]'), 'the expanded h1 is absent from collapsed storage');
  assertH1SectionVisible();
  assert.strictEqual(byHeading('intro').getAttribute('aria-expanded'), 'true', 'Collapse All leaves the h1 section expanded');
  for (const id of ['chapter', 'subchapter', '细节', 'second-chapter']) {
    assert.strictEqual(controlledBody(id).getAttribute('hidden'), 'until-found', 'Collapse All hides the h2–h4 body for ' + id);
    assert.strictEqual(byHeading(id).getAttribute('aria-expanded'), 'false', 'Collapse All synchronizes aria-expanded for ' + id);
  }
  assert.strictEqual(fdoc.body.textContent, originalText, 'collapsed sections leave anchor text unchanged');
  doc.getElementById('outline-expand-all').click();
  assert.deepStrictEqual(JSON.parse(w.localStorage.getItem(foldStateKey)), {}, 'Expand All clears the stored collapsed-section map');
  for (const button of toggles) {
    assert.strictEqual(button.getAttribute('aria-expanded'), 'true', 'Expand All opens every section');
    assert.strictEqual(fdoc.getElementById(button.getAttribute('aria-controls')).hasAttribute('hidden'), false,
      'Expand All removes hidden state from each section body');
  }
  assertH1SectionVisible();
  assert.strictEqual(fdoc.body.textContent, originalText, 'fold actions do not alter comment anchor text');
}

async function exerciseFoldPersistence() {
  const storage = createMemoryStorage();
  const first = createReader('templates/view.html', 1024, {body: FOLD_FIXTURE_BODY, storage});
  await tick();
  const byHeading = (reader, id) => reader.fdoc.getElementById(id).querySelector('.reader-fold-toggle');
  const foldBody = (reader, id) => reader.fdoc.getElementById(byHeading(reader, id).getAttribute('aria-controls'));
  const key = 'lan-reader-heading-folds:test-doc';
  const originalText = first.bodyTextBeforeReader;

  byHeading(first, 'chapter').click();
  assert.strictEqual(byHeading(first, 'chapter').getAttribute('aria-expanded'), 'false', 'user can collapse a heading');
  assert.strictEqual(foldBody(first, 'chapter').getAttribute('hidden'), 'until-found');
  assert.strictEqual(first.fdoc.body.textContent, originalText, 'folding leaves byte-for-byte document text unchanged');
  const stored = JSON.parse(storage.getItem(key));
  assert.strictEqual(stored['[2,"第一章",0]'], true, 'collapsed state is stored under level, normalized heading, and occurrence');
  assert.deepStrictEqual(first.saved, [], 'fold state never enters the comments API payloads');

  const changedBody = FOLD_FIXTURE_BODY.replace(
    '<h2 id="chapter">第一章</h2>',
    '<h2 id="inserted">新增章节</h2><p>新增内容</p>\n<h2 id="chapter">第一章</h2>'
  );
  const reloaded = createReader('templates/view.html', 1024, {body: changedBody, storage});
  await tick();
  assert.strictEqual(byHeading(reloaded, 'chapter').getAttribute('aria-expanded'), 'false',
    'reload restores the same heading after another heading is inserted');
  assert.strictEqual(foldBody(reloaded, 'chapter').getAttribute('hidden'), 'until-found',
    'reload restores the collapsed body as hidden');
  assert.strictEqual(byHeading(reloaded, 'inserted').getAttribute('aria-expanded'), 'true',
    'a newly added heading defaults to expanded');
  assert.strictEqual(reloaded.fdoc.body.textContent, reloaded.bodyTextBeforeReader,
    'restoring folds leaves document text unchanged');

  const otherDocument = createReader('templates/view.html', 1024, {
    body: FOLD_FIXTURE_BODY, storage, documentId: 'another-doc'
  });
  await tick();
  assert.strictEqual(byHeading(otherDocument, 'chapter').getAttribute('aria-expanded'), 'true',
    'fold memory is isolated by body data-document-id');

  const freshProfile = createReader('templates/view.html', 1024, {
    body: FOLD_FIXTURE_BODY, storage: createMemoryStorage()
  });
  await tick();
  assert.strictEqual(byHeading(freshProfile, 'chapter').getAttribute('aria-expanded'), 'true',
    'a fresh browser profile starts fully expanded');

  const blockedStorage = {
    getItem() { throw new Error('storage denied'); },
    setItem() { throw new Error('storage denied'); }
  };
  const storageUnavailable = createReader('templates/view.html', 1024, {
    body: FOLD_FIXTURE_BODY, storage: blockedStorage
  });
  await tick();
  byHeading(storageUnavailable, 'chapter').click();
  assert.strictEqual(byHeading(storageUnavailable, 'chapter').getAttribute('aria-expanded'), 'false',
    'folding still works when localStorage is unavailable');
  for (const reader of [first, reloaded, otherDocument, freshProfile, storageUnavailable]) reader.w.close();
}

async function exerciseFoldNavigationAndLocate() {
  const r = createReader('templates/view.html', 1024, {body: FOLD_FIXTURE_BODY});
  const {w, doc, fdoc} = r;
  await tick();
  const byHeading = id => fdoc.getElementById(id).querySelector('.reader-fold-toggle');
  const body = id => fdoc.getElementById(byHeading(id).getAttribute('aria-controls'));
  const expanded = id => byHeading(id).getAttribute('aria-expanded') === 'true';

  // Outline jump to a collapsed child must reveal the target and its ancestors.
  byHeading('chapter').click();
  byHeading('subchapter').click();
  let scrolled = null;
  fdoc.defaultView.HTMLElement.prototype.scrollIntoView = function () { scrolled = this; };
  doc.getElementById('outline-show').click();
  doc.querySelector('#outline-list a[href="#subchapter"]').click();
  assert.strictEqual(expanded('chapter'), true, 'outline jump reveals the collapsed parent section');
  assert.strictEqual(expanded('subchapter'), true, 'outline jump reveals the target heading section');
  assert.strictEqual(scrolled, fdoc.getElementById('subchapter'), 'outline jump scrolls to the heading');

  // A same-document anchor inside the iframe reveals folded ancestors.
  const jump = fdoc.createElement('a');
  jump.href = '#%E7%BB%86%E8%8A%82';  // URL-encoded Chinese id for 细节
  jump.textContent = '跳转细节';
  fdoc.getElementById('second-body').after(jump);
  byHeading('chapter').click();
  byHeading('subchapter').click();
  byHeading('细节').click();
  jump.click();
  assert.ok(expanded('chapter') && expanded('subchapter') && expanded('细节'),
    'iframe fragment click reveals every folded ancestor and the target section');

  // Programmatic iframe hash changes are handled too.
  byHeading('chapter').click();
  byHeading('subchapter').click();
  byHeading('细节').click();
  fdoc.defaultView.location.hash = '#%E7%BB%86%E8%8A%82';
  fdoc.defaultView.dispatchEvent(new fdoc.defaultView.Event('hashchange'));
  assert.ok(expanded('chapter') && expanded('subchapter') && expanded('细节'),
    'iframe hashchange reveals folded ancestors');

  // Outer /view/...#id deep link on first load.
  const deep = createReader('templates/view.html', 1024, {
    body: FOLD_FIXTURE_BODY,
    viewUrl: 'http://localhost/view/test-doc/guide.md#%E7%BB%86%E8%8A%82'
  });
  await tick();
  const deepButton = id => deep.fdoc.getElementById(id).querySelector('.reader-fold-toggle');
  assert.strictEqual(deepButton('细节').getAttribute('aria-expanded'), 'true',
    'initial outer hash reveals the target section on load');
  assert.strictEqual(deepButton('chapter').getAttribute('aria-expanded'), 'true',
    'initial outer hash reveals the target ancestors on load');
  assert.ok(deep.scrollCalls.includes(deep.fdoc.getElementById('细节')),
    'initial outer hash scrolls to the target heading');

  // A later outer hashchange and a missing target.
  byHeading('chapter').click();
  byHeading('subchapter').click();
  byHeading('细节').click();
  w.location.hash = '#%E7%BB%86%E8%8A%82';
  w.dispatchEvent(new w.Event('hashchange'));
  assert.ok(expanded('chapter') && expanded('subchapter') && expanded('细节'),
    'later outer hashchange reveals folded ancestors');
  byHeading('chapter').click();
  w.location.hash = '#missing-target';
  w.dispatchEvent(new w.Event('hashchange'));
  assert.strictEqual(expanded('chapter'), false, 'outer hash with no iframe target leaves fold state unchanged');

  // beforematch reveals the matched section and its ancestors.
  body('subchapter').dispatchEvent(new fdoc.defaultView.Event('beforematch', {bubbles: true}));
  assert.ok(expanded('chapter') && expanded('subchapter'), 'beforematch reveals the matched section and ancestors');

  // Without beforematch, folded text stays closed until the reader opens it.
  byHeading('细节').click();
  assert.strictEqual(expanded('细节'), false, 'folded section stays closed without a reveal event');
  byHeading('细节').click();
  assert.strictEqual(expanded('细节'), true, 'reader can still expand the section manually');

  // Collapsing a section clears a selection inside it and dismisses the popover.
  let node = fdoc.getElementById('chapter-body').firstChild;
  select(r, node, 0, node, node.length);
  assert.strictEqual(doc.getElementById('selection-popover').hidden, false, 'selection shows the comment action');
  byHeading('chapter').click();
  assert.strictEqual(doc.getElementById('selection-popover').hidden, true, 'collapsing clears the floating comment action');
  assert.strictEqual(r.frame.contentWindow.getSelection().isCollapsed, true, 'collapsing clears the iframe selection');
  byHeading('chapter').click();
  node = fdoc.getElementById('intro-body').firstChild;
  const spanningEnd = fdoc.getElementById('detail-body').firstChild;
  select(r, node, 0, spanningEnd, spanningEnd.length);
  byHeading('chapter').click();
  assert.strictEqual(doc.getElementById('selection-popover').hidden, true,
    'collapsing clears a selection that spans into the collapsed section');
  assert.strictEqual(r.frame.contentWindow.getSelection().isCollapsed, true,
    'spanning selection is cleared when part of it becomes hidden');
  byHeading('chapter').click();

  // locate() must open every collapsed wrapper intersecting the full range.
  const startNode = fdoc.getElementById('chapter-body').firstChild;
  const endNode = fdoc.getElementById('detail-body').firstChild;
  select(r, startNode, 0, endNode, endNode.length);
  startComment(r);
  await submit(r, '跨章节定位');
  byHeading('chapter').click();
  byHeading('subchapter').click();
  byHeading('细节').click();
  const locateButton = [...doc.querySelectorAll('.thread button')].find(button => button.textContent === '定位原文');
  assert.ok(locateButton, 'comment exposes a locate action');
  locateButton.click();
  assert.ok(expanded('chapter') && expanded('subchapter') && expanded('细节'),
    'locate reveals every collapsed wrapper intersecting the selected range');
  assert.strictEqual(r.frame.contentWindow.getSelection().isCollapsed, false, 'locate restores the text selection');

  // A range that starts outside a collapsed section and ends past a different one
  // must open both siblings, not only the endpoint's section.
  const siblingStart = fdoc.getElementById('intro-body').firstChild;
  const siblingEnd = fdoc.getElementById('second-body').firstChild;
  select(r, siblingStart, 0, siblingEnd, siblingEnd.length);
  startComment(r);
  await submit(r, '跨兄弟定位');
  byHeading('chapter').click();
  byHeading('second-chapter').click();
  const siblingThread = [...doc.querySelectorAll('.thread')].find(thread => thread.textContent.includes('跨兄弟定位'));
  assert.ok(siblingThread, 'sibling-spanning comment thread is visible');
  [...siblingThread.querySelectorAll('button')].find(button => button.textContent === '定位原文').click();
  assert.strictEqual(expanded('chapter'), true, 'locate opens a collapsed sibling section crossed by the range');
  assert.strictEqual(expanded('second-chapter'), true, 'locate opens the collapsed endpoint section');

  // Outline tracking ignores headings inside collapsed wrappers.
  doc.getElementById('outline-show').click();
  assert.strictEqual(doc.getElementById('outline').hidden, false,
    'the drawer can be reopened after opening the comments panel');
  const outlineTops = {intro: 200, chapter: 0, subchapter: 0, '细节': 0, 'second-chapter': 200};
  for (const id of Object.keys(outlineTops)) {
    fdoc.getElementById(id).getBoundingClientRect = function () {
      return {top: outlineTops[id], bottom: 0, left: 0, right: 0, width: 0, height: 0};
    };
  }
  byHeading('chapter').click();
  fdoc.defaultView.dispatchEvent(new fdoc.defaultView.Event('scroll'));
  await new Promise(resolve => setTimeout(resolve, 30));
  const active = doc.querySelector('#outline-list a.is-active');
  assert.ok(active, 'outline marks a visible heading after scrolling');
  assert.strictEqual(active.textContent, '第一章', 'outline tracking skips headings inside collapsed wrappers');
}

async function exerciseThemeMenuAndKeyboard() {
  const storage = createMemoryStorage();
  const r = createReader('templates/view.html', 1280, {storage});
  const {w, doc, frame, fdoc} = r;
  // theme.js binds on DOMContentLoaded; jsdom fires it later, so trigger the
  // same handler now. The built marker keeps a second fire idempotent.
  doc.dispatchEvent(new w.Event('DOMContentLoaded'));

  const button = doc.querySelector('[data-theme-menu]');
  assert.ok(button, 'the header exposes a [data-theme-menu] control');
  assert.strictEqual(button.tagName, 'BUTTON', 'the menu host becomes a button');
  assert.strictEqual(button.id, 'theme-toggle', 'the button keeps the legacy id');
  assert.strictEqual(button.getAttribute('aria-label'), '主题');
  assert.strictEqual(button.getAttribute('aria-haspopup'), 'menu');
  assert.strictEqual(button.getAttribute('aria-expanded'), 'false');
  assert.strictEqual(button.querySelectorAll('.lf-theme-dot').length, 3,
    'the button shows three palette dots');
  assert.ok(button.querySelector('.lf-theme-caret'), 'the button shows a caret');
  assert.strictEqual(button.querySelector('.lf-theme-current').textContent, '跟随系统');

  const menu = doc.querySelector('.lf-theme-menu');
  assert.ok(menu, 'a popup menu exists');
  assert.strictEqual(menu.getAttribute('role'), 'menu');
  assert.strictEqual(menu.hidden, true, 'the menu starts closed');
  const options = [...menu.querySelectorAll('[role="menuitemradio"]')];
  assert.deepStrictEqual(options.map(option => option.getAttribute('data-theme-choice')),
    ['auto', 'light', 'dark', 'vscode', 'tokyo', 'github', 'green', 'paper']);
  assert.deepStrictEqual(options.map(option => option.querySelector('.lf-theme-name').textContent),
    ['跟随系统', '浅色', '深色', 'VS Code 深色', 'Tokyo Night', 'GitHub 深色', '护眼绿', '纸张色']);
  assert.ok(options.every(option => option.querySelectorAll('.lf-theme-dot').length === 3),
    'every option previews its palette with three dots');
  assert.strictEqual(options[0].getAttribute('aria-checked'), 'true', 'auto is the current option');
  assert.ok(options[0].querySelector('.lf-theme-check').textContent,
    'the current option shows a check');
  assert.strictEqual(doc.documentElement.dataset.theme, 'auto', 'default setting is auto');
  assert.strictEqual(fdoc.documentElement.dataset.theme, 'auto', 'the iframe starts in sync');

  // Open: the current option receives focus.
  button.click();
  assert.strictEqual(menu.hidden, false, 'clicking the button opens the menu');
  assert.strictEqual(button.getAttribute('aria-expanded'), 'true');
  assert.strictEqual(doc.activeElement, options[0], 'the current option receives focus');

  // ArrowUp/ArrowDown move focus, Home/End jump to the ends.
  options[0].dispatchEvent(new w.KeyboardEvent('keydown', {key: 'ArrowDown', bubbles: true, cancelable: true}));
  assert.strictEqual(doc.activeElement, options[1], 'ArrowDown moves to the next option');
  options[1].dispatchEvent(new w.KeyboardEvent('keydown', {key: 'ArrowUp', bubbles: true, cancelable: true}));
  assert.strictEqual(doc.activeElement, options[0], 'ArrowUp moves to the previous option');
  options[0].dispatchEvent(new w.KeyboardEvent('keydown', {key: 'End', bubbles: true, cancelable: true}));
  assert.strictEqual(doc.activeElement, options[7], 'End moves to the last option');
  options[7].dispatchEvent(new w.KeyboardEvent('keydown', {key: 'Home', bubbles: true, cancelable: true}));
  assert.strictEqual(doc.activeElement, options[0], 'Home moves to the first option');

  // Choosing an option applies, persists, syncs the iframe and closes.
  const dark = options[2];
  dark.click();
  assert.strictEqual(doc.documentElement.dataset.theme, 'dark');
  assert.strictEqual(doc.body.dataset.theme, 'dark');
  assert.strictEqual(fdoc.documentElement.dataset.theme, 'dark', 'a change syncs the iframe root');
  assert.strictEqual(fdoc.body.dataset.theme, 'dark', 'a change syncs the iframe body');
  assert.strictEqual(storage.getItem('lan-reader-theme'), 'dark', 'the choice is persisted');
  assert.ok(doc.cookie.includes('livefile-theme=dark'), 'the choice is written to the cookie');
  assert.strictEqual(menu.hidden, true, 'choosing an option closes the menu');
  assert.strictEqual(button.getAttribute('aria-expanded'), 'false');
  assert.strictEqual(doc.activeElement, button, 'focus returns to the button');
  assert.strictEqual(dark.getAttribute('aria-checked'), 'true', 'the chosen option is checked');
  assert.strictEqual(options[0].getAttribute('aria-checked'), 'false');
  assert.strictEqual(button.querySelector('.lf-theme-current').textContent, '深色');

  // Escape closes and returns focus to the button.
  button.click();
  assert.strictEqual(menu.hidden, false);
  options[2].dispatchEvent(new w.KeyboardEvent('keydown', {key: 'Escape', bubbles: true, cancelable: true}));
  assert.strictEqual(menu.hidden, true, 'Escape closes the menu');
  assert.strictEqual(button.getAttribute('aria-expanded'), 'false');
  assert.strictEqual(doc.activeElement, button, 'Escape returns focus to the button');

  // A click outside closes the menu.
  button.click();
  assert.strictEqual(menu.hidden, false);
  doc.body.dispatchEvent(new w.MouseEvent('click', {bubbles: true}));
  assert.strictEqual(menu.hidden, true, 'clicking outside closes the menu');

  // setTheme keeps the button label and option state in step.
  w.LivefileTheme.setTheme('paper');
  assert.strictEqual(doc.documentElement.dataset.theme, 'paper');
  assert.strictEqual(button.querySelector('.lf-theme-current').textContent, '纸张色');
  assert.strictEqual(options[7].getAttribute('aria-checked'), 'true');
  assert.strictEqual(options[2].getAttribute('aria-checked'), 'false');
  assert.strictEqual(fdoc.documentElement.dataset.theme, 'paper', 'setTheme syncs the iframe');
  frame.dispatchEvent(new w.Event('load'));
  assert.strictEqual(fdoc.documentElement.dataset.theme, 'paper');
  assert.strictEqual(fdoc.body.dataset.theme, 'paper');
}

async function exerciseThemeResolutionPriority() {
  const stored = createMemoryStorage();
  stored.setItem('lan-reader-theme', 'dark');
  const fromUrl = createReader('templates/view.html', 1024, {
    storage: stored,
    viewUrl: 'http://localhost/view/test-doc/guide.md?theme=green'
  });
  assert.strictEqual(fromUrl.doc.documentElement.dataset.theme, 'green', 'a valid URL theme wins');
  assert.strictEqual(fromUrl.w.LivefileTheme.getTheme(), 'green');

  const stored2 = createMemoryStorage();
  stored2.setItem('lan-reader-theme', 'paper');
  const invalidUrl = createReader('templates/view.html', 1024, {
    storage: stored2,
    viewUrl: 'http://localhost/view/test-doc/guide.md?theme=sepia'
  });
  assert.strictEqual(invalidUrl.doc.documentElement.dataset.theme, 'paper',
    'an invalid URL value falls through to storage');

  const fromCookie = createReader('templates/view.html', 1024, {
    cookie: 'livefile-theme=light',
    viewUrl: 'http://localhost/view/test-doc/guide.md'
  });
  assert.strictEqual(fromCookie.doc.documentElement.dataset.theme, 'light',
    'the cookie supplies the initial server render theme');

  const invalidStorage = createMemoryStorage();
  invalidStorage.setItem('lan-reader-theme', 'sepia');
  const cookieFallback = createReader('templates/view.html', 1024, {
    storage: invalidStorage,
    cookie: 'livefile-theme=green',
    viewUrl: 'http://localhost/view/test-doc/guide.md'
  });
  assert.strictEqual(cookieFallback.doc.documentElement.dataset.theme, 'green',
    'an invalid storage value falls through to the cookie');
}

async function exerciseAutoSystemDark() {
  const r = createReader('templates/view.html', 1024, {
    windowSetup(w) {
      w.matchMedia = function (query) {
        const dark = /prefers-color-scheme:\s*dark/.test(query);
        return {
          matches: dark,
          media: query,
          addEventListener() {}, removeEventListener() {},
          addListener() {}, removeListener() {}
        };
      };
    }
  });
  assert.strictEqual(r.w.LivefileTheme.getTheme(), 'auto');
  assert.strictEqual(r.w.LivefileTheme.resolvedTheme('auto'), 'dark',
    'auto resolves to dark when the OS asks for it');
  assert.strictEqual(r.doc.documentElement.dataset.theme, 'auto',
    'auto keeps the auto attribute so the CSS media query can follow the OS');
  assert.strictEqual(r.w.LivefileTheme.resolvedTheme('green'), 'green');
}

async function exerciseUrlThemeIsTemporary() {
  const storage = createMemoryStorage();
  storage.setItem('lan-reader-theme', 'dark');
  const r = createReader('templates/view.html', 1024, {
    storage,
    cookie: 'livefile-theme=dark',
    viewUrl: 'http://localhost/view/test-doc/guide.md?theme=green'
  });
  assert.strictEqual(r.doc.documentElement.dataset.theme, 'green', 'the URL theme applies');
  assert.strictEqual(storage.getItem('lan-reader-theme'), 'dark',
    'a URL theme must not overwrite the stored preference');
  assert.ok(r.doc.cookie.includes('livefile-theme=dark'), 'the stored cookie is left intact');
  assert.ok(!r.doc.cookie.includes('livefile-theme=green'),
    'a URL theme must not become a long-lived cookie');

  // Leaving the URL restores the original preference.
  const after = createReader('templates/view.html', 1024, {
    storage,
    viewUrl: 'http://localhost/view/test-doc/guide.md'
  });
  assert.strictEqual(after.doc.documentElement.dataset.theme, 'dark',
    'without ?theme= the previous preference returns');

  // An explicit menu choice still persists.
  const menuStorage = createMemoryStorage();
  const explicit = createReader('templates/view.html', 1024, {
    storage: menuStorage,
    viewUrl: 'http://localhost/view/test-doc/guide.md'
  });
  explicit.doc.dispatchEvent(new explicit.w.Event('DOMContentLoaded'));
  const button = explicit.doc.querySelector('[data-theme-menu]');
  button.click();
  const option = [...explicit.doc.querySelectorAll('.lf-theme-option')]
    .find(el => el.getAttribute('data-theme-choice') === 'paper');
  option.click();
  assert.strictEqual(menuStorage.getItem('lan-reader-theme'), 'paper');
  assert.ok(explicit.doc.cookie.includes('livefile-theme=paper'));
}

async function exerciseCookiePathFromScriptSrc() {
  // The legacy template has no <meta name="livefile-base">. Behind a mount the
  // cookie path must come from /mount/static/theme.js instead of defaulting "/".
  const r = createReader('tests/fixtures/legacy_view.html', 1024, {
    viewUrl: 'http://localhost/lf/view/test-doc/guide.md',
    windowSetup(w) {
      Object.defineProperty(w.document, 'currentScript', {
        configurable: true,
        get() { return {src: 'http://localhost/lf/static/theme.js'}; }
      });
    }
  });
  assert.ok(r.doc.cookie.includes('livefile-theme=auto'),
    'the boot cookie uses the mount prefix derived from the script URL');
}

const MERMAID_SHA = 'd'.repeat(64);
const MERMAID_ANCHOR_BODY =
  '<p id="before">前文 共用文字 后文</p>' +
  '<div class="mermaid-block" tabindex="0" role="region" aria-label="流程图">' +
  '<svg class="mermaid-diagram" data-mermaid-sha="' + MERMAID_SHA + '" viewBox="0 0 100 40" role="img" aria-label="流程图">' +
  '<text id="chart-text"><tspan id="chart-label">共用文字 图内目标</tspan></text>' +
  '<foreignObject x="0" y="30" width="80" height="20"><div xmlns="http://www.w3.org/1999/xhtml"><span id="foreign-label">外部文字</span></div></foreignObject></svg></div>' +
  '<p id="after">后文段落 末尾目标</p>';

async function exerciseMermaidAnchorVersionsAndLocate() {
  const r = createReader('templates/view.html', 1280, {
    body: MERMAID_ANCHOR_BODY,
    seedComments: [
      {id: 1, text: '旧锚点', anchor: {exact: '共用文字', prefix: '', suffix: ''}},
      {id: 2, text: '旧尾部', anchor: {exact: '末尾目标', prefix: '', suffix: ''}}
    ]
  });
  await tick(); await tick();
  const {doc, fdoc} = r;

  // Version 1 reads the document as if the diagram had no text. The exact text
  // occurs twice in full body text (prose + SVG); only prose must be found.
  const proseMark = fdoc.querySelector('p#before [data-reader-comment]');
  assert.ok(proseMark, 'a legacy anchor still locates prose after the diagram is inlined');
  assert.strictEqual(proseMark.textContent, '共用文字');
  assert.strictEqual(fdoc.querySelector('svg [data-reader-comment]'), null,
    'a version 1 anchor never highlights text inside the inline SVG');
  assert.strictEqual(fdoc.querySelectorAll('mark.reader-comment').length, 2,
    'both legacy anchors highlight their prose occurrences only');

  const oldBefore = [...doc.querySelectorAll('#threads > .thread')].find(t => t.textContent.includes('旧锚点'));
  const oldAfter = [...doc.querySelectorAll('#threads > .thread')].find(t => t.textContent.includes('旧尾部'));
  assert.ok(oldBefore && oldAfter, 'legacy threads render');
  [...oldBefore.querySelectorAll('button')].find(b => b.textContent === '定位原文').click();
  assert.strictEqual(r.frame.contentWindow.getSelection().toString(), '共用文字');
  assert.strictEqual(doc.getElementById('notice').textContent, '', 'a legacy anchor locates uniquely');
  [...oldAfter.querySelectorAll('button')].find(b => b.textContent === '定位原文').click();
  assert.strictEqual(r.frame.contentWindow.getSelection().toString(), '末尾目标');
  assert.strictEqual(doc.getElementById('notice').textContent, '');
  r.frame.contentWindow.getSelection().removeAllRanges();

  // Selecting diagram text captures version 2 and highlights the tspan.
  const label = fdoc.querySelector('#chart-label').firstChild;
  const start = label.nodeValue.indexOf('图内目标');
  select(r, label, start, label, start + '图内目标'.length);
  startComment(r);
  await submit(r, '图内评论');
  const lastAnchor = r.saved[r.saved.length - 1].anchor;
  assert.strictEqual(lastAnchor.version, 2, 'a new selection carries version 2');
  assert.strictEqual(lastAnchor.exact, '图内目标');
  const chartMark = fdoc.querySelector('svg [data-reader-comment]');
  assert.ok(chartMark, 'a version 2 anchor highlights diagram text');
  assert.strictEqual(chartMark.namespaceURI, 'http://www.w3.org/2000/svg');
  assert.strictEqual(chartMark.textContent, '图内目标');
  assert.strictEqual(fdoc.querySelectorAll('svg [data-reader-comment]').length, 1,
    'only the version 2 comment paints inside the SVG');

  // Sorting uses full-text offsets, so old and new anchors interleave in
  // document order: before < SVG < after.
  const order = [...doc.querySelectorAll('#threads > .thread')].map(thread => thread.textContent);
  const position = text => order.findIndex(item => item.includes(text));
  assert.ok(position('旧锚点') >= 0 && position('图内评论') >= 0 && position('旧尾部') >= 0);
  assert.ok(position('旧锚点') < position('图内评论'), 'a legacy anchor before the diagram sorts first');
  assert.ok(position('图内评论') < position('旧尾部'),
    'an SVG anchor sorts before a legacy anchor after the diagram');

  // XHTML text inside <foreignObject> is selectable too and highlights with a
  // normal HTML mark, because it is an integration point rather than an SVG run.
  const foreign = fdoc.querySelector('#foreign-label').firstChild;
  select(r, foreign, 0, foreign, foreign.nodeValue.length);
  startComment(r);
  await submit(r, '外框评论');
  const foreignAnchor = r.saved[r.saved.length - 1].anchor;
  assert.strictEqual(foreignAnchor.version, 2);
  assert.strictEqual(foreignAnchor.exact, '外部文字');
  const foreignMark = [...fdoc.querySelectorAll('svg [data-reader-comment]')]
    .find(node => node.textContent === '外部文字');
  assert.ok(foreignMark, 'foreignObject text is highlighted');
  assert.strictEqual(foreignMark.namespaceURI, 'http://www.w3.org/1999/xhtml');
  assert.strictEqual(foreignMark.localName, 'mark');

  const newThread = [...doc.querySelectorAll('#threads > .thread')].find(t => t.textContent.includes('图内评论'));
  [...newThread.querySelectorAll('button')].find(b => b.textContent === '定位原文').click();
  assert.strictEqual(r.frame.contentWindow.getSelection().toString(), '图内目标');
  assert.strictEqual(doc.getElementById('notice').textContent, '');
  r.w.close();
}

async function exerciseMermaidDiagramZoom() {
  const r = createReader('templates/view.html', 1280, {body: MERMAID_ANCHOR_BODY});
  await tick(); await tick();
  const {w, doc, fdoc} = r;
  const diagram = fdoc.querySelector('svg.mermaid-diagram');
  const viewer = doc.getElementById('image-viewer');
  r.frame.contentWindow.getSelection().removeAllRanges();

  diagram.dispatchEvent(new w.MouseEvent('click', {bubbles: true, cancelable: true}));
  assert.strictEqual(viewer.hidden, false, 'clicking a mermaid diagram opens the image viewer');
  const enlarged = viewer.querySelector('img');
  assert.ok((enlarged.getAttribute('src') || '').endsWith('/diagram/' + MERMAID_SHA + '.svg'),
    'the viewer loads the cached SVG URL through the existing zoom dialog');
  assert.strictEqual(enlarged.alt, '流程图', 'the viewer reuses the diagram aria-label');
  doc.getElementById('image-close').click();
  assert.strictEqual(viewer.hidden, true, 'Escape-close keeps the shared viewer behaviour');

  // Dragging across diagram text leaves a live selection; that click must not zoom.
  const label = fdoc.querySelector('#chart-label').firstChild;
  select(r, label, 0, label, label.nodeValue.length);
  diagram.dispatchEvent(new w.MouseEvent('click', {bubbles: true, cancelable: true}));
  assert.strictEqual(viewer.hidden, true, 'a click after selecting diagram text does not zoom');
  r.w.close();
}

async function exerciseDeleteButtonPermission() {
  const reader = createReader('templates/view.html', 1280, {commentIdentity: 'alice', canDelete: false});
  await tick();
  await submitCurrentAuthor(reader, '读者评论');
  assert.ok(reader.doc.querySelector('.thread'), 'an SSO reader can still create a comment');
  assert.strictEqual(reader.doc.querySelector('.comment-delete'), null,
    'an ordinary SSO reader sees no delete button');
  reader.w.close();

  const admin = createReader('templates/view.html', 1280, {commentIdentity: 'admin', canDelete: true});
  await tick();
  await submitCurrentAuthor(admin, '管理员评论');
  assert.ok(admin.doc.querySelector('.comment-delete'), 'an admin keeps the delete button');
  admin.w.close();

  const legacy = createReader('tests/fixtures/legacy_view.html', 1280);
  await tick();
  await submit(legacy, '历史评论');
  assert.ok(legacy.doc.querySelector('.comment-delete'),
    'a template without data-can-delete keeps the historical delete button');
  legacy.w.close();
}

async function exerciseSsoThemeMetaPriority() {
  // A signed-in reader's server meta preference outranks stale localStorage.
  const storage = createMemoryStorage();
  storage.setItem('lan-reader-theme', 'dark');
  const fromMeta = createReader('templates/view.html', 1024, {
    storage, sso: true, initialTheme: 'paper', preferenceTheme: 'paper'
  });
  assert.strictEqual(fromMeta.w.LivefileTheme.isSso(), true, 'the meta marks an SSO reader');
  assert.strictEqual(fromMeta.doc.documentElement.dataset.theme, 'paper',
    'the server preference outranks localStorage');
  assert.strictEqual(fromMeta.fdoc.documentElement.dataset.theme, 'paper');
  fromMeta.w.close();

  const fromUrl = createReader('templates/view.html', 1024, {
    storage, sso: true, initialTheme: 'paper', preferenceTheme: 'paper',
    viewUrl: 'http://localhost/view/test-doc/guide.md?theme=green'
  });
  assert.strictEqual(fromUrl.doc.documentElement.dataset.theme, 'green',
    'a temporary URL theme still outranks the server preference');
  fromUrl.w.close();

  // Without SSO the same meta must never shadow browser-local storage.
  const anonymous = createReader('templates/view.html', 1024, {
    storage, sso: false, initialTheme: 'paper', preferenceTheme: 'paper'
  });
  assert.strictEqual(anonymous.doc.documentElement.dataset.theme, 'dark',
    'an anonymous reader keeps localStorage even when a meta exists');
  anonymous.w.close();
}

async function exerciseSsoThemePersistenceAndFailure() {
  const posts = [];
  const storage = createMemoryStorage();
  const r = createReader('templates/view.html', 1024, {storage, sso: true});
  r.w.fetch = async (url, opts) => {
    posts.push({url, body: JSON.parse(opts.body)});
    return {ok: true, status: 200, json: async () => ({ok: true})};
  };
  r.w.LivefileTheme.setTheme('green');
  await tick(); await tick();
  assert.strictEqual(r.doc.documentElement.dataset.theme, 'green', 'SSO applies the theme immediately');
  assert.strictEqual(r.fdoc.documentElement.dataset.theme, 'green', 'the iframe follows immediately');
  assert.strictEqual(posts.length, 1, 'one partial POST for one theme change');
  assert.strictEqual(posts[0].url, '/api/preferences');
  assert.deepStrictEqual(posts[0].body, {theme: 'green'},
    'the theme POST must not include page width, text width or zoom');
  assert.strictEqual(storage.getItem('lan-reader-theme'), null,
    'SSO persists on the server, not in localStorage');
  assert.ok(!r.doc.cookie.includes('livefile-theme=green'),
    'SSO does not leave a long-lived theme cookie');

  // A failed save is visible, not silent.
  r.w.fetch = async () => ({ok: false, status: 500});
  r.w.LivefileTheme.setTheme('dark');
  await tick(); await tick();
  const notice = r.doc.getElementById('preference-notice');
  assert.strictEqual(notice.hidden, false, 'a failed preference save shows a notice');
  assert.strictEqual(notice.textContent, '偏好保存失败，请稍后重试');
  assert.strictEqual(r.doc.documentElement.dataset.theme, 'dark',
    'the local application still stands after a failed save');

  // A later success clears the notice.
  r.w.fetch = async () => ({ok: true, status: 200});
  r.w.LivefileTheme.setTheme('paper');
  await tick(); await tick();
  assert.strictEqual(notice.hidden, true, 'a successful save hides the notice');
  r.w.close();
}

async function exerciseReadingSettingsWidthsAndZoom() {
  const storage = createMemoryStorage();
  const r = createReader('templates/view.html', 1280, {storage});
  r.doc.dispatchEvent(new r.w.Event('DOMContentLoaded'));
  const {doc, fdoc, settings} = r;
  assert.ok(settings, 'reading-settings.js exposes its controller');
  const page = doc.getElementById('reading-page-width');
  const text = doc.getElementById('reading-text-width');
  const zoomLevel = doc.getElementById('reading-zoom-level');
  const zoomIn = doc.getElementById('reading-zoom-in');
  const zoomOut = doc.getElementById('reading-zoom-out');
  assert.ok(page && text && zoomLevel && zoomIn && zoomOut, 'the reading settings controls exist');
  assert.deepStrictEqual([...page.options].map(option => option.value), ['standard', 'wide', 'full']);
  assert.deepStrictEqual([...text.options].map(option => option.value),
    ['narrow', 'standard', 'wide', 'full']);
  assert.strictEqual(page.value, 'standard');
  assert.strictEqual(text.value, 'full', 'full text width is the default');
  assert.strictEqual(zoomLevel.textContent, '100%');

  function attrs(target) {
    return [target.getAttribute('data-page-width'), target.getAttribute('data-text-width'),
      target.getAttribute('data-content-zoom')];
  }
  assert.deepStrictEqual(attrs(doc.body), ['standard', 'full', '100']);
  assert.deepStrictEqual(attrs(fdoc.documentElement), ['standard', 'full', '100'],
    'the iframe root starts in sync');
  assert.deepStrictEqual(attrs(fdoc.body), ['standard', 'full', '100'],
    'the iframe body starts in sync');

  page.value = 'wide';
  page.dispatchEvent(new r.w.Event('change', {bubbles: true}));
  assert.deepStrictEqual(attrs(doc.body), ['wide', 'full', '100']);
  assert.deepStrictEqual(attrs(fdoc.documentElement), ['wide', 'full', '100']);
  assert.deepStrictEqual(attrs(fdoc.body), ['wide', 'full', '100']);
  assert.strictEqual(storage.getItem('lan-reader-page-width'), 'wide',
    'an anonymous reader persists the page width locally');

  text.value = 'narrow';
  text.dispatchEvent(new r.w.Event('change', {bubbles: true}));
  assert.deepStrictEqual(attrs(fdoc.documentElement), ['wide', 'narrow', '100']);
  assert.strictEqual(storage.getItem('lan-reader-text-width'), 'narrow');

  zoomIn.click();
  assert.strictEqual(zoomLevel.textContent, '110%');
  assert.deepStrictEqual(attrs(fdoc.body), ['wide', 'narrow', '110']);
  assert.strictEqual(storage.getItem('lan-reader-content-zoom'), '110');

  zoomLevel.click();
  assert.strictEqual(zoomLevel.textContent, '100%', 'the percentage resets to 100');
  zoomOut.click();
  assert.strictEqual(zoomLevel.textContent, '90%');

  settings.apply({content_zoom: 80}, null);
  assert.strictEqual(zoomOut.disabled, true, 'the lower bound disables zoom out');
  assert.strictEqual(settings.stepZoom(-10).content_zoom, 80, 'zoom never goes below 80');
  settings.apply({content_zoom: 160}, null);
  assert.strictEqual(zoomIn.disabled, true, 'the upper bound disables zoom in');
  assert.strictEqual(settings.stepZoom(10).content_zoom, 160, 'zoom never goes above 160');

  // Settings must never inject text: comment anchors read body.textContent.
  assert.strictEqual(fdoc.body.textContent, r.bodyTextBeforeReader,
    'reading settings leave the document text untouched');

  // A frame reload reapplies the same values.
  r.frame.dispatchEvent(new r.w.Event('load'));
  assert.deepStrictEqual(attrs(fdoc.documentElement), ['wide', 'narrow', '160']);
  r.w.close();
}

async function exerciseSsoReadingSettingsPartialPosts() {
  const r = createReader('templates/view.html', 1280, {
    sso: true, pageWidth: 'standard', textWidth: 'full', contentZoom: 100
  });
  r.doc.dispatchEvent(new r.w.Event('DOMContentLoaded'));
  const posts = [];
  r.w.fetch = async (url, opts) => {
    posts.push({url, body: JSON.parse(opts.body)});
    return {ok: true, status: 200};
  };
  const {doc, fdoc} = r;
  const page = doc.getElementById('reading-page-width');
  const text = doc.getElementById('reading-text-width');
  page.value = 'full';
  page.dispatchEvent(new r.w.Event('change', {bubbles: true}));
  text.value = 'wide';
  text.dispatchEvent(new r.w.Event('change', {bubbles: true}));
  doc.getElementById('reading-zoom-in').click();
  await tick(); await tick();
  assert.deepStrictEqual(posts.map(post => post.body), [
    {page_width: 'full'}, {text_width: 'wide'}, {content_zoom: 110}
  ], 'each control sends only its own partial field');
  assert.ok(posts.every(post => post.url === '/api/preferences'));
  assert.deepStrictEqual([fdoc.documentElement.getAttribute('data-page-width'),
    fdoc.documentElement.getAttribute('data-text-width'),
    fdoc.documentElement.getAttribute('data-content-zoom')], ['full', 'wide', '110']);

  r.w.fetch = async () => ({ok: false, status: 503});
  text.value = 'narrow';
  text.dispatchEvent(new r.w.Event('change', {bubbles: true}));
  await tick(); await tick();
  const notice = doc.getElementById('preference-notice');
  assert.strictEqual(notice.hidden, false, 'a failed width save shows the same notice');
  assert.strictEqual(notice.textContent, '偏好保存失败，请稍后重试');
  assert.strictEqual(fdoc.documentElement.getAttribute('data-text-width'), 'narrow',
    'the failed change still applies locally');
  r.w.close();
}

(async () => {
  await exercise('templates/view.html');
  await exercise('tests/fixtures/legacy_view.html');
  await exerciseOutlineDefaultAndHeadingLevels();
  await exerciseIndependentPanelButtons();
  await exerciseNarrowPanelControls();
  await exerciseDrawerResizeExclusivity();
  await exerciseOutlineResize();
  await exerciseSelectionMark();
  await exerciseMarkdownFoldTypeGates();
  await exerciseMarkdownHeadingFolding();
  await exerciseFoldPersistence();
  await exerciseFoldNavigationAndLocate();
  await exerciseThemeMenuAndKeyboard();
  await exerciseThemeResolutionPriority();
  await exerciseSsoThemeMetaPriority();
  await exerciseSsoThemePersistenceAndFailure();
  await exerciseReadingSettingsWidthsAndZoom();
  await exerciseSsoReadingSettingsPartialPosts();
  await exerciseAutoSystemDark();
  await exerciseUrlThemeIsTemporary();
  await exerciseCookiePathFromScriptSrc();
  await exerciseSsoCommentIdentity();
  await exerciseLocalAuthorAndThreadChrome();
  await exerciseMermaidAnchorVersionsAndLocate();
  await exerciseMermaidDiagramZoom();
  await exerciseDeleteButtonPermission();
  console.log('reader interaction tests passed (current and cached legacy templates)');
})().catch(e => { console.error(e); process.exitCode = 1; }).finally(() => {
  readerWindows.forEach(window => window.close());
});
