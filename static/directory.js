(function () {
  'use strict';

  // Mount prefix published by the template; every request URL is built from it.
  var LIVEFILE_BASE = (function () {
    var meta = document.querySelector('meta[name="livefile-base"]');
    return (meta && meta.getAttribute('content')) || '';
  })();

  var documentId = document.body.getAttribute('data-document-id');
  if (!documentId) { return; }

  var input = document.getElementById('upload-files');
  var subdir = document.getElementById('upload-subdir');
  var button = document.getElementById('upload-go');
  var drop = document.getElementById('upload-drop');
  var status = document.getElementById('upload-status');

  var pending = [];

  function say(text, kind) {
    status.textContent = text || '';
    status.className = 'upload-status' + (kind ? ' is-' + kind : '');
  }

  function mergeFiles(list) {
    pending = pending.concat(Array.prototype.slice.call(list || []));
    if (pending.length) {
      say('待上传 ' + pending.length + ' 个文件');
    }
  }

  input.addEventListener('change', function () {
    pending = [];
    mergeFiles(input.files);
  });

  ['dragenter', 'dragover'].forEach(function (name) {
    drop.addEventListener(name, function (event) {
      event.preventDefault();
      drop.classList.add('is-over');
    });
  });

  ['dragleave', 'drop'].forEach(function (name) {
    drop.addEventListener(name, function (event) {
      event.preventDefault();
      drop.classList.remove('is-over');
    });
  });

  drop.addEventListener('drop', function (event) {
    var files = event.dataTransfer && event.dataTransfer.files;
    if (files && files.length) {
      pending = [];
      mergeFiles(files);
    }
  });

  function summarize(result) {
    var saved = result.saved || [];
    var errors = result.errors || [];
    var parts = [];
    if (saved.length) {
      parts.push('已上传 ' + saved.length + ' 个文件');
    }
    if (errors.length) {
      parts.push(errors.length + ' 个失败：' + errors.map(function (item) {
        return item.name + '（' + item.error + '）';
      }).join('；'));
    }
    return parts.join('，');
  }

  button.addEventListener('click', function () {
    if (!pending.length) {
      say('先选择文件，或把文件拖进来', 'warn');
      return;
    }
    var form = new FormData();
    pending.forEach(function (file) { form.append('files', file, file.name); });
    if (subdir.value.trim()) { form.append('subdir', subdir.value.trim()); }

    button.disabled = true;
    say('正在上传 ' + pending.length + ' 个文件…');

    fetch(LIVEFILE_BASE + '/directory-upload/' + encodeURIComponent(documentId), {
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
    }).then(function (result) {
      var text = summarize(result);
      say(text, (result.errors || []).length ? 'warn' : 'ok');
      pending = [];
      input.value = '';
      if ((result.saved || []).length) {
        setTimeout(function () { window.location.reload(); }, 600);
      }
    }).catch(function (error) {
      say('上传失败：' + error.message, 'error');
    }).then(function () {
      button.disabled = false;
    });
  });
})();
