'use strict';

const JSON_HEADERS = { 'Content-Type': 'application/json' };
const state = { data: null, renewals: null, tab: 'students' };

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

// ---------- 续费跟进：只对自招学生有意义 ----------
function pad2(n) { return n < 10 ? '0' + n : String(n); }

function dayStr(dt) {
  return dt.getFullYear() + '-' + pad2(dt.getMonth() + 1) + '-' + pad2(dt.getDate());
}

function todayStr() {
  const n = new Date();
  return dayStr(new Date(n.getFullYear(), n.getMonth(), n.getDate()));
}

function parseDay(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || ''));
  if (!m) return null;
  const dt = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return isNaN(dt.getTime()) ? null : dt;
}

function dayGap(fromStr, toStr) {
  const a = parseDay(fromStr);
  const b = parseDay(toStr);
  if (!a || !b) return null;
  return Math.round((b - a) / 86400000);
}

function lastContactText(last) {
  if (!last) return '从未联系';
  const gap = dayGap(last, todayStr());
  if (gap === null) return escapeHtml(last);
  if (gap === 0) return '今天';
  if (gap > 0) return gap + ' 天前';
  return escapeHtml(last);
}

function nextRemindText(next) {
  if (!next) return '未设置';
  const gap = dayGap(todayStr(), next);
  if (gap === null) return escapeHtml(next);
  if (gap === 0) return '今天';
  if (gap < 0) return '逾期 ' + Math.abs(gap) + ' 天';
  return escapeHtml(next);
}

function isDue(item) {
  if (!item.next_remind_at) return false;
  const gap = dayGap(todayStr(), item.next_remind_at);
  return gap !== null && gap <= 0;
}

function showError(err) {
  document.getElementById('app-error').textContent = '操作失败：' + err.message;
}

function warnText(level) {
  if (level === 'danger') return '课时已用尽或透支，请尽快续报';
  if (level === 'warn') return '课时不足（剩余 ≤ ' +
    (state.data ? state.data.warning_threshold : 3) + '），建议续报';
  return '';
}

function renderThreshold() {
  if (!state.data) return;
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
    '阈值 ≤ ' + state.data.warning_threshold + ' 次预警 · 当前 ' + warnCount +
    ' 人需续报 · 待销课费按各生课时费计算';
}

function cardHtml(it) {
  const cls = it.warning_level === 'ok' ? '' : (' level-' + it.warning_level);
  const badge = it.need_renew
    ? '<span class="badge badge-' + it.warning_level + '">' + warnText(it.warning_level) + '</span>'
    : '';
  // 下次提醒已到期（含逾期）单独标出来，与「课时不足」是两件事。
  const dueTag = isDue(it)
    ? '<span class="badge badge-warn">今天该催</span>' : '';
  const followLine = '<div class="stu-remark">上次联系：' + lastContactText(it.last_contact_at) +
    ' · 下次提醒：' + nextRemindText(it.next_remind_at) + '</div>';
  const profile = [it.gender, it.school, it.enroll_year, it.grade,
                   it.class_type, it.friend_status, it.source]
    .filter(function (v) { return v !== null && v !== undefined && String(v).trim() !== ''; })
    .map(escapeHtml).join(' · ');
  let html = '<div class="stu-card' + cls + '">' +
    '<div class="stu-top">' +
      '<span class="stu-name">' + escapeHtml(it.name) + '</span>' + badge + dueTag +
      (it.remark ? '<span class="stu-remark">' + escapeHtml(it.remark) + '</span>' : '') +
    '</div>' +
    (profile ? '<div class="stu-remark">' + profile + '</div>' : '') +
    '<div class="stats-grid">' +
      '<div class="stat"><span>报课次数</span><strong>' + it.total_enrolled + '</strong></div>' +
      '<div class="stat"><span>已完成</span><strong>' + it.completed_count + '</strong></div>' +
      '<div class="stat' + (it.warning_level === 'danger' ? ' out' : it.warning_level === 'warn' ? ' low' : '') +
        '"><span>剩余课时</span><strong>' + it.remaining + '</strong></div>' +
      '<div class="stat"><span>待销课费</span><strong>¥' + it.pending_fee + '</strong></div>' +
    '</div>' +
    '<div class="fee-line">待销课费 = 剩余 ' + it.remaining + ' × ¥' + it.self_recruit_rate +
      ' = <strong>¥' + it.pending_fee + '</strong>' +
      (it.rate_from_student ? '' : '（老数据，沿用全局兜底费率）') + '</div>' +
    followLine +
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
      '<button type="button" data-action="contact" data-id="' + it.id + '" title="记录今天已联系，下次提醒顺延 14 天">联系了</button>' +
      '<button type="button" data-action="edit" data-id="' + it.id + '">改名/备注/课时费</button>' +
      '<button type="button" data-action="del" data-id="' + it.id + '">删除</button>' +
      '<a href="/student.html?sid=' + it.id + '" style="font-size:12px;color:#2563eb;align-self:center">完整档案</a>' +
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

function renderRenewals() {
  if (!state.renewals) return;
  const body = document.getElementById('renewal-body');
  if (state.renewals._error) {
    // 续报只是其中一个页签，它拿不到数据不能让整页陪葬
    body.innerHTML = '<tr><td colspan="4" class="empty">续报数据加载失败：' +
      escapeHtml(state.renewals._error) + '；学生与销课数据不受影响</td></tr>';
    document.getElementById('renewal-total-count').textContent = '—';
    document.getElementById('renewal-total-amount').textContent = '—';
    return;
  }
  if (!state.renewals.items.length) {
    body.innerHTML = '<tr><td colspan="4" class="empty">暂无自招学生</td></tr>';
  } else {
    body.innerHTML = state.renewals.items.map(function (it) {
      const detail = it.enrollments.map(function (e) {
        return escapeHtml(e.enrolled_at || '—') + ' ' + e.total_count + ' 次 ¥' + e.amount;
      }).join(' · ');
      return '<tr>' +
        '<td>' + escapeHtml(it.name) +
          (detail ? '<div class="sub-list">' + detail + '</div>' : '') + '</td>' +
        '<td class="num">' + it.total_count + '</td>' +
        '<td class="num">¥' + it.total_amount + '</td>' +
        '<td><button type="button" data-action="renew" data-id="' + it.id + '">追加报课</button></td>' +
        '</tr>';
    }).join('');
  }
  const t = state.renewals.totals;
  document.getElementById('renewal-total-count').textContent = t.total_count;
  document.getElementById('renewal-total-amount').textContent = '¥' + t.total_amount;
}

async function load() {
  document.getElementById('app-error').textContent = '';
  // 两个接口分开结算：续报接口缺失/报错时，学生列表与概览照常渲染。
  // 2026-11-29 那次「操作失败：接口不存在 /api/self-recruit/renewals」，
  // 根因是服务跑旧代码（无该路由），但 Promise.all 把单点失败放大成了整页白屏。
  const settled = await Promise.allSettled([
    api('/api/self-recruit/summary'),
    api('/api/self-recruit/renewals')
  ]);
  if (settled[0].status === 'rejected') throw settled[0].reason;
  state.data = settled[0].value;
  state.renewals = settled[1].status === 'fulfilled'
    ? settled[1].value
    : { items: [], totals: { students: 0, total_count: 0, total_amount: 0 },
        _error: settled[1].reason.message };
  renderThreshold();
  renderOverview();
  renderCards();
  renderRenewals();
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

  document.querySelectorAll('.tab-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      state.tab = btn.getAttribute('data-tab');
      document.querySelectorAll('.tab-btn').forEach(function (b) {
        b.classList.toggle('active', b === btn);
      });
      document.getElementById('panel-students').hidden = state.tab !== 'students';
      document.getElementById('panel-renewals').hidden = state.tab !== 'renewals';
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
    const rate = Number(document.getElementById('stu-rate').value);
    const count = Number(document.getElementById('stu-count').value);
    if (!name) return;
    if (!isFinite(rate) || rate < 0) { showError(new Error('自招课时费无效')); return; }
    if (!Number.isInteger(count) || count <= 0) { showError(new Error('报课次数必须是正整数')); return; }
    const payload = {
      name: name,
      gender: document.getElementById('stu-gender').value,
      self_recruit_rate: rate,
      total_count: count,
      school: document.getElementById('stu-school').value.trim(),
      enroll_year: document.getElementById('stu-enroll-year').value.trim(),
      grade: document.getElementById('stu-grade').value.trim(),
      class_type: document.getElementById('stu-class-type').value,
      homeroom: document.getElementById('stu-homeroom').value.trim(),
      friend_status: document.getElementById('stu-friend').value,
      source: document.getElementById('stu-source').value,
      remark: document.getElementById('stu-remark').value.trim()
    };
    runAndLoad(function () {
      return api('/api/self-recruit/students', {
        method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(payload)
      });
    }).then(function () {
      document.getElementById('student-form').reset();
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
      const rateRaw = window.prompt('自招课时费（元/次，留空沿用原值）', item.self_recruit_rate);
      if (rateRaw === null) return;
      const payload = { name: name.trim(), remark: remark.trim() };
      if (String(rateRaw).trim() !== '') {
        const rate = Number(rateRaw);
        if (!isFinite(rate) || rate < 0) { showError(new Error('自招课时费无效')); return; }
        payload.self_recruit_rate = rate;
      }
      runAndLoad(function () {
        return api('/api/self-recruit/students/' + id, {
          method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify(payload)
        });
      });
    } else if (action === 'contact') {
      if (!item) return;
      runAndLoad(function () {
        return api('/api/self-recruit/students/' + id, {
          method: 'PUT', headers: JSON_HEADERS,
          body: JSON.stringify({ contact_today: true })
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

  document.getElementById('renewal-body').addEventListener('click', function (e) {
    const btn = e.target.closest('button[data-action="renew"]');
    if (!btn) return;
    const id = Number(btn.getAttribute('data-id'));
    const item = state.renewals.items.filter(function (x) { return x.id === id; })[0];
    const n = window.prompt('给「' + (item ? item.name : '') + '」追加报课：课次', '10');
    if (n === null) return;
    const total = Number(n);
    if (!Number.isInteger(total) || total <= 0) { showError(new Error('课次必须是正整数')); return; }
    runAndLoad(function () {
      return api('/api/self-recruit/enrollments', {
        method: 'POST', headers: JSON_HEADERS,
        body: JSON.stringify({ student_id: id, total_count: total })
      });
    });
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
