'use strict';

const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];

function escapeHtml(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}

function statusClass(s) {
  if (s === '完成') return 'st-done';
  if (s === '请假') return 'st-leave';
  return 'st-cancel';
}

function scheduleRow(it) {
  const who = it.student_name ? escapeHtml(it.student_name) + ' · ' : '';
  const inst = it.institution_name ? escapeHtml(it.institution_name) : '自招（不挂机构）';
  const note = it.note ? ' · ' + escapeHtml(it.note) : '';
  return '<div class="row">' +
    '<span class="main">' + escapeHtml(it.course_name || '（未命名课程）') + '</span>' +
    '<span class="badge ' + statusClass(it.status) + '">' + escapeHtml(it.status) + '</span>' +
    '<span class="grow"></span>' +
    '<span class="meta">' + who + inst + ' · ' + it.hours + 'h' + note + '</span>' +
    '</div>';
}

function renderToday(d) {
  document.getElementById('today-label').textContent = d.today;
  const box = document.getElementById('today-box');
  box.innerHTML = d.today_schedule.length
    ? d.today_schedule.map(scheduleRow).join('')
    : '<div class="empty">今天暂无排课。</div>';
}

function renderWeek(d) {
  document.getElementById('week-label').textContent = d.week[0] + ' ~ ' + d.week[1];
  const box = document.getElementById('week-box');
  if (!d.week_schedule.length) {
    box.innerHTML = '<div class="empty">本周暂无排课。</div>';
    return;
  }
  let html = '';
  for (let i = 0; i < 7; i++) {
    const day = d.week[0];
    const dt = new Date(day + 'T00:00:00');
    dt.setDate(dt.getDate() + i);
    const ds = dt.getFullYear() + '-' + String(dt.getMonth() + 1).padStart(2, '0') +
      '-' + String(dt.getDate()).padStart(2, '0');
    const items = d.week_schedule.filter(function (x) { return x.date === ds; });
    html += '<div class="day-title">' + WEEKDAYS[i] + ' ' + ds + '</div>';
    html += items.length ? items.map(scheduleRow).join('')
      : '<div class="empty">无</div>';
  }
  box.innerHTML = html;
}

function renderHomework(d) {
  const box = document.getElementById('hw-box');
  if (!d.pending_homework.length) {
    box.innerHTML = '<div class="empty">没有待补作业的学习记录。</div>';
    return;
  }
  box.innerHTML = d.pending_homework.map(function (r) {
    const cls = r.homework_status === '部分完成' ? 'hw-partial' : 'hw-none';
    return '<div class="row">' +
      '<span class="main">' + escapeHtml(r.course_name || '（未命名课程）') + '</span>' +
      '<span class="badge ' + cls + '">' + escapeHtml(r.homework_status) + '</span>' +
      '<span class="grow"></span>' +
      '<span class="meta">' + escapeHtml(r.date) +
      (r.student_name ? ' · ' + escapeHtml(r.student_name) : '') +
      (r.homework ? ' · ' + escapeHtml(r.homework) : '') + '</span>' +
      '</div>';
  }).join('');
}

function renderRenew(d) {
  document.getElementById('renew-label').textContent =
    '剩余 ≤ ' + d.warning_threshold + ' 次触发预警';
  const box = document.getElementById('renew-box');
  if (!d.renewal_warnings.length) {
    box.innerHTML = '<div class="empty">目前没有需要续报的自招学生。</div>';
    return;
  }
  box.innerHTML = d.renewal_warnings.map(function (x) {
    const cls = x.warning_level === 'danger' ? 'lv-danger' : 'lv-warn';
    return '<div class="row">' +
      '<span class="main">' + escapeHtml(x.name) + '</span>' +
      '<span class="badge ' + cls + '">' +
      (x.warning_level === 'danger' ? '已用尽/透支' : '课时不足') + '</span>' +
      '<span class="grow"></span>' +
      '<span class="meta">剩余 ' + x.remaining + ' 次 · 待销课费 ￥' + x.pending_fee + '</span>' +
      '</div>';
  }).join('');
}

function renderSalary(d) {
  const s = d.salary;
  document.getElementById('salary-label').textContent = s.period;
  const box = document.getElementById('salary-box');
  let html = '<div class="totals">' +
    '<div><span>完成课时合计</span><strong>' + s.total_hours + ' h</strong></div>' +
    '<div><span>工资总额</span><strong>￥' + s.total_salary + '</strong></div>' +
    '</div>';
  html += '<table><thead><tr><th>机构</th><th>完成课时</th><th>课时费</th><th>工资</th></tr></thead><tbody>';
  s.by_institution.forEach(function (it) {
    html += '<tr><td>' + escapeHtml(it.name) + '</td>' +
      '<td>' + it.hours + ' h（' + it.completed_count + ' 节完成）</td>' +
      '<td>￥' + it.hourly_rate + '/h</td>' +
      '<td>￥' + it.salary + '</td></tr>';
  });
  html += '</tbody></table>';
  html += '<p class="hint">口径：仅「完成」的课计入课时与工资，请假/取消不计入。</p>';
  box.innerHTML = html;
}

function bindBackup() {
  const btn = document.getElementById('backup-btn');
  if (!btn) return;
  btn.addEventListener('click', async function () {
    const msg = document.getElementById('backup-msg');
    msg.textContent = '正在备份…';
    try {
      const res = await fetch('/api/backup', { method: 'POST' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
      msg.textContent = '备份成功：' + data.backup + '（原数据库未改动）';
    } catch (err) {
      msg.textContent = '备份失败：' + err.message;
    }
  });
}

async function init() {
  bindBackup();
  try {
    const res = await fetch('/api/dashboard');
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
    renderToday(data);
    renderWeek(data);
    renderHomework(data);
    renderRenew(data);
    renderSalary(data);
  } catch (err) {
    document.getElementById('app-error').textContent = '加载首页数据失败：' + err.message;
  }
}

init();
