(function () {
  'use strict';
  const rows = Array.from(document.querySelectorAll('.lost-table tbody tr'));
  const search = document.getElementById('lost-search');
  const count = document.getElementById('lost-count');
  const empty = document.getElementById('lost-empty');

  function applyFilter() {
    const query = (search && search.value || '').trim().toLowerCase();
    let visible = 0;
    rows.forEach(function (row) {
      const match = !query || (row.getAttribute('data-search') || '').includes(query);
      row.hidden = !match;
      if (match) visible += 1;
    });
    if (count) count.textContent = query ? `${visible} / ${rows.length} 条` : `${rows.length} 条`;
    if (empty) empty.hidden = visible !== 0 || rows.length === 0;
  }
  if (search) {
    search.addEventListener('input', applyFilter);
    applyFilter();
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (_) {}
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.append(area);
    area.select();
    try { document.execCommand('copy'); return true; }
    catch (_) { return false; }
    finally { area.remove(); }
  }

  document.querySelectorAll('[data-copy]').forEach(function (button) {
    button.addEventListener('click', async function () {
      const ok = await copyText(button.getAttribute('data-copy') || '');
      const original = button.textContent;
      button.textContent = ok ? '已复制' : '复制失败';
      setTimeout(function () { button.textContent = original; }, 1200);
    });
  });

  const copyAll = document.getElementById('lost-copy-all');
  if (copyAll) {
    copyAll.addEventListener('click', async function () {
      const paths = Array.from(document.querySelectorAll('.lost-path')).map(function (node) {
        return node.getAttribute('data-path') || node.textContent.trim();
      });
      if (!paths.length) return;
      const ok = await copyText(paths.join('\n'));
      copyAll.textContent = ok ? `已复制 ${paths.length} 条` : '复制失败';
      setTimeout(function () { copyAll.textContent = '复制全部原始路径'; }, 1500);
    });
  }
})();
