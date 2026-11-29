'use strict';

function escapeHtml(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}

// 行内标记：先转义再加 **粗体** / `代码`，顺序不能反（否则会把转义出来的尖括号当标记）
function inline(text) {
  return escapeHtml(text)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
}

// CHANGELOG.md 只用到 #/##/###、- 列表、空行分段，够用就行，不引入 markdown 依赖
function mdToHtml(md) {
  const lines = String(md).split(/\r?\n/);
  let html = '';
  let inList = false;
  function closeList() {
    if (inList) {
      html += '</ul>';
      inList = false;
    }
  }
  lines.forEach(function (raw) {
    const line = raw.replace(/\s+$/, '');
    if (!line.trim()) {
      closeList();
      return;
    }
    let m;
    if ((m = line.match(/^#\s+(.*)$/))) {
      closeList();
      html += '<h1>' + inline(m[1]) + '</h1>';
      return;
    }
    if ((m = line.match(/^##\s+(.*)$/))) {
      closeList();
      html += '<h2>' + inline(m[1]) + '</h2>';
      return;
    }
    if ((m = line.match(/^###\s+(.*)$/))) {
      closeList();
      html += '<h3>' + inline(m[1]) + '</h3>';
      return;
    }
    if ((m = line.match(/^\s*[-*]\s+(.*)$/))) {
      if (!inList) {
        html += '<ul>';
        inList = true;
      }
      html += '<li>' + inline(m[1]) + '</li>';
      return;
    }
    // 缩进续行并到上一段，避免把长条目切碎
    closeList();
    html += '<p>' + inline(line) + '</p>';
  });
  closeList();
  return html;
}

async function init() {
  const body = document.getElementById('log-body');
  try {
    const res = await fetch('/api/changelog');
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
    const html = mdToHtml(data.text);
    body.innerHTML = html;
    document.getElementById('log-updated').textContent = data.updated_at || '—';
    document.getElementById('log-size').textContent =
      (data.size / 1024).toFixed(1) + ' KB';
    document.getElementById('log-count').textContent =
      (data.text.match(/^## /gm) || []).length + ' 个';
  } catch (err) {
    body.innerHTML = '<span class="hint">加载失败：' + escapeHtml(err.message) + '</span>';
    document.getElementById('app-error').textContent = '加载更新日志失败：' + err.message;
  }
}

init();
