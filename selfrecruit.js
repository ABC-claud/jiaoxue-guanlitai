'use strict';

const JSON_HEADERS = { 'Content-Type': 'application/json' };
const state = { data: null };

async function api(url, opts) {
  const res = await fetch(url, opts);
  let data;
  try {
    data = await res.json();
  } catch (e) {
    throw new Error('返回不是合法 JSON（HTTP ' + res.status + '）');
  }
  if (!res.ok) {
    throw new Error(data.error || ('HTTP ' + res.status));
  }
  return data;
}

function escapeHtml(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}

function showError(err) {
  document.getElementById('app-error').textContent = '操作失败：' + err.message;
}

function warnText(level) {
  if (level === 'danger') return '课时已用尽或透支，请尽快续报';
  if (level === 'warn') return '课时不足（剩余 ≤ ' +
    (state.data ? state.data.warning_threshold : 2) + '），建议续报';
  return '';
}

function renderRate() {
  if (!state.data) return;
  document.getElementById('rate-input').value = state.data.rate;
  document.getElementById('threshold-input').value = state.data.warning_threshold;
}

function renderOverview() {
  const t = state.data.totals;
  document.getElementById('overview').innerHTML =
    '<div><span>自招学生</span><strong>' + t.students + ' 人</strong></div>' +
    '<div><span>累计报课</span><strong>' + t.enrolled + ' 次</strong></div>' +
    '<div><span>已完成销课</span><strong>' + t.completed + ' 次</strong></div>' +
    '<div><span>剩余课时合计</span><strong>' + t.remaining + ' 次</strong></div>' +
    '<div><span>待销课费合计</span><strong>¥' + t.pending_fee + '</strong></div>';
  const warnCount = state.data.items.filter(function (x) { return x.need_renew; }).length;
  document.getElementById('summary-line').textContent =
    '课时费 ¥' + state.data.rate + '/次 · 阈值 ≤ ' + state.data.warning_threshold +
    ' 次预警 · 当前 ' + warnCount + ' 人需续报';
}

function cardHtml(it) {
  const cls = it.warning_level === 'ok' ? '' : (' level-' + it.warning_level);
  const badge = it.need_renew
    ? '<span class="badge badge-' + it.warning_level + '">' + warnText(it.warning_level) + '</span>'
    : '';
  let html = '<div class="stu-card' + cls + '">' +
    '<div class="stu-top">' +
      '<span class="stu-name">' + escapeHtml(it.name) + '</span>' + badge +
      (it.remark ? '<span class="stu-remark">' + escapeHtml(it.remark) + '</span>' : '') +
    '</div>' +
    '<div class="stats-grid">' +
      '<div class="stat"><span>报课次数</span><strong>' + it.total_enrolled + '</strong></div>' +
      '<div class="stat"><span>已完成</span><strong>' + it.completed_count + '</strong></div>' +
      '<div class="stat' + (it.warning_level === 'danger' ? ' out' : it.warning_level === 'warn' ? ' low' : '') +
        '"><span>剩余课时</span><strong>' + it.remaining + '</strong></div>' +
      '<div class="stat"><span>待销课费</span><strong>¥' + it.pending_fee + '</strong></div>' +
    '</div>' +
    '<div class="fee-line">待销课费 = 剩余 ' + it.remaining + ' × ¥' + state.data.rate +
      ' = <strong>¥' + it.pending_fee + '</strong></div>' +
    '<div class="enroll-list"><div style="color:#6b7280;margin-bottom:4px">报课记录</div>';

  if (!it.enrollments.length) {
    html += '<div class="empty">尚未报课</div>';
  } else {
    it.enrollments.forEach(function (e) {
      html += '<div class="enroll-row">' +
        '<span>' + escapeHtml(e.enrolled_at || '—') + ' 报课 ' + e.total_count + ' 次</span>' +
        '<button type="button" data-action="enroll-del" data-id="' + e.id + '">撤销</button>' +
        '</div>';
    });
  }
  html += '</div>' +
    '<div class="stu-actions">' +
      '<button type="button" data-action="enroll" data-id="' + it.id + '">报课</button>' +
      '<button type="button" data-action="edit" data-id="' + it.id + '">改名/备注</button>' +
      '<button type="button" data-action="del" data-id="' + it.id + '">删除</button>' +
      '<a href="/schedule.html" style="font-size:12px;color:#2563eb;align-self:center">去周排课表排课 →</a>' +
    '</div>' +
    '</div>';
  return html;
}

function renderCards() {
  const box = document.getElementById('stu-list');
  if (!state.data.items.length) {
    box.innerHTML = '<div class="empty">暂无自招学生，请在上方添加</div>';
    return;
  }
  box.innerHTML = state.data.items.map(cardHtml).join('');
}

async function load() {
  document.getElementById('app-error').textContent = '';
  state.data = await api('/api/self-recruit/summary');
  renderRate();
  renderOverview();
  renderCards();
}

async function runAndLoad(fn) {
  try {
    await fn();
    await load();
  } catch (err) {
    showError(err);
  }
}

function bindEvents() {
  document.getElementById('refresh-btn').addEventListener('click', function () {
    runAndLoad(async function () {});
  });

  document.getElementById('rate-form').addEventListener('submit', function (e) {
    e.preventDefault();
    const rate = Number(document.getElementById('rate-input').value);
    if (!isFinite(rate) || rate < 0) { showError(new Error('课时费无效')); return; }
    runAndLoad(function () {
      return api('/api/self-recruit/rate', {
        method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify({ rate: rate })
      });
    });
  });

  document.getElementById('threshold-form').addEventListener('submit', function (e) {
    e.preventDefault();
    const threshold = Number(document.getElementById('threshold-input').value);
    if (!Number.isInteger(threshold) || threshold < 0) {
      showError(new Error('阈值必须是非负整数'));
      return;
    }
    runAndLoad(function () {
      return api('/api/self-recruit/warning-threshold', {
        method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify({ threshold: threshold })
      });
    });
  });

  document.getElementById('student-form').addEventListener('submit', function (e) {
    e.preventDefault();
    const name = document.getElementById('stu-name').value.trim();
    if (!name) return;
    const remark = document.getElementById('stu-remark').value.trim();
    runAndLoad(function () {
      return api('/api/self-recruit/students', {
        method: 'POST', headers: JSON_HEADERS,
        body: JSON.stringify({ name: name, remark: remark })
      });
    }).then(function () {
      document.getElementById('stu-name').value = '';
      document.getElementById('stu-remark').value = '';
    });
  });

  document.getElementById('stu-list').addEventListener('click', function (e) {
    const btn = e.target.closest('button[data-action]');
    if (!btn) return;
    const id = Number(btn.getAttribute('data-id'));
    const action = btn.getAttribute('data-action');
    const item = state.data.items.filter(function (x) { return x.id === id; })[0];

    if (action === 'enroll') {
      const n = window.prompt('给「' + (item ? item.name : '') + '」报课：总次数', '10');
      if (n === null) return;
      const total = Number(n);
      if (!Number.isInteger(total) || total <= 0) { showError(new Error('次数必须是正整数')); return; }
      runAndLoad(function () {
        return api('/api/self-recruit/enrollments', {
          method: 'POST', headers: JSON_HEADERS,
          body: JSON.stringify({ student_id: id, total_count: total })
        });
      });
    } else if (action === 'edit') {
      if (!item) return;
      const name = window.prompt('学生姓名', item.name);
      if (name === null) return;
      const remark = window.prompt('备注', item.remark);
      if (remark === null) return;
      runAndLoad(function () {
        return api('/api/self-recruit/students/' + id, {
          method: 'PUT', headers: JSON_HEADERS,
          body: JSON.stringify({ name: name.trim(), remark: remark.trim() })
        });
      });
    } else if (action === 'del') {
      if (!item) return;
      if (!window.confirm('删除自招学生「' + item.name + '」？其报课记录和排课将一并删除。')) return;
      runAndLoad(function () {
        return api('/api/self-recruit/students/' + id, { method: 'DELETE' });
      });
    } else if (action === 'enroll-del') {
      if (!window.confirm('撤销这条报课记录？')) return;
      runAndLoad(function () {
        return api('/api/self-recruit/enrollments/' + id, { method: 'DELETE' });
      });
    }
  });
}

async function init() {
  bindEvents();
  try {
    await load();
  } catch (err) {
    showError(err);
  }
}

init();
