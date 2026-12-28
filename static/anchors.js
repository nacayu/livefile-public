(function (root) {
  'use strict';
  function findAnchor(text, anchor, stale) {
    if (!anchor || !anchor.exact) return {status: 'missing'};
    const candidates = [];
    let pos = text.indexOf(anchor.exact);
    while (pos !== -1) {
      candidates.push(pos);
      if (candidates.length > 10000) return {status: 'ambiguous'};
      pos = text.indexOf(anchor.exact, pos + 1);
    }
    if (!candidates.length) return {status: 'missing'};
    let matching = candidates;
    if (stale && !anchor.prefix && !anchor.suffix) return {status: 'unverified'};
    if (stale || candidates.length > 1) {
      matching = candidates.filter(function (start) {
        const prefix = anchor.prefix || '';
        const suffix = anchor.suffix || '';
        return text.slice(Math.max(0, start - prefix.length), start) === prefix &&
          text.slice(start + anchor.exact.length, start + anchor.exact.length + suffix.length) === suffix;
      });
    }
    if (!matching.length && stale) return {status: 'unverified'};
    if (matching.length !== 1) return {status: 'ambiguous'};
    return {status: 'ok', start: matching[0], end: matching[0] + anchor.exact.length};
  }
  // Mount prefix published by the template; rewritten links already carry it.
  function basePath() {
    if (typeof document === 'undefined' || !document.querySelector) return '';
    const meta = document.querySelector('meta[name="livefile-base"]');
    return (meta && meta.getAttribute('content')) || '';
  }
  function classifyLink(value) {
    if (typeof value !== 'string') return {kind: 'blocked'};
    const href = value.trim();
    if (href.startsWith('#')) return {kind: 'fragment'};
    // Reader-owned pages stay inside the reader shell: navigate the top window
    // so the browser Back button restores the parent document's scroll position.
    const base = basePath();
    const local = base && href.startsWith(base + '/') ? href.slice(base.length) : href;
    if (local.startsWith('/subview/') || local.startsWith('/view/')) return {kind: 'internal', url: href};
    if (!/^[a-z][a-z0-9+.-]*:/i.test(href)) return {kind: 'relative'};
    try {
      const url = new URL(href);
      if ((url.protocol !== 'http:' && url.protocol !== 'https:') || url.username || url.password) return {kind: 'blocked'};
      return {kind: 'external', url: url.href};
    } catch (_) { return {kind: 'blocked'}; }
  }
  const api = {findAnchor: findAnchor, classifyLink: classifyLink};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.DocumentAnchors = api;
}(typeof window !== 'undefined' ? window : globalThis));
