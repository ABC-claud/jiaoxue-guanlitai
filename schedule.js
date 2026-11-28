'use strict';

// 机构 → 颜色：按机构 id 循环取一组区分度高的浅色板
const PALETTE = [
  { bg: '#e8f0fe', border: '#4285f4' }, // 蓝
  { bg: '#e6f4ea', border: '#34a853' }, // 绿
  { bg: '#fef7e0', border: '#f9ab00' }, // 黄
  { bg: '#fce8e6', border: '#ea4335' }, // 红
  { bg: '#f3e8fd', border: '#9334e6' }, // 紫
  { bg: '#e0f7fa', border: '#00acc1' }, // 青
  { bg: '#fce4ec', border: '#ec407a' }, // 粉
  { bg: '#f1f8e9', border: '#7cb342' }  // 绿黄
];

function instColor(id) {
  if (Number(id) === 0) return { bg: '#fff7ed', border: '#ea580c' }; // 自招（不挂机构）
  const n = Number(id) || 1;
  const idx = ((n - 1) % PALETTE.length + PALETTE.length) % PALETTE.length;
  return PALETTE[idx];
}

const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
const STATUSES = ['完成', '请假', '取消'];

const state = {
  weekStart: null,
  institutions: [],
  students: [],
  salaryWindow: 'month'
};

function fmtDate(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return y + '-' + m + '-' + day;
}

function parseDate(s) {
  const p = String(s).split('-').map(Number);
  return new Date(p[0], p[1] - 1, p[2]);
}

function mondayOf(d) {
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  x.setDate(x.getDate() - ((x.getDay() + 6) % 7));
  return x;
}

function addDays(d, n) {
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  x.setDate(x.getDate() + n);
  return x;
}

function escapeHtml(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}

const JSON_HEADERS = { 'Content-Type': 'application/json' };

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

function instName(id) {
  if (Number(id) === 0) return '自招（销课）';
  const f = state.institutions.filter(function (x) { return x.id === id; })[0];
  return f ? f.name : ('机构#' + id);
}

function studName(id) {
  if (id == null) return '';
  const f = state.students.filter(function (x) { return x.id === id; })[0];
  return f ? f.name : '';
}

function isSelfRecruit(id) {
  const s = state.students.filter(function (x) { return x.id === Number(id); })[0];
  return !!s && s.type === '自招';
}

// 选中自招学生时机构自动切到哨兵 0；切回代课学生时恢复真实机构
function syncInstForStudent() {
  const sel = document.getElementById('f-student');
  const fInst = document.getElementById('f-inst');
  if (!sel || !fInst) return;
  if (sel.value && isSelfRecruit(sel.value)) {
    fInst.value = '0';
  } else if (fInst.value === '0') {
    fInst.value = state.institutions.length ? String(state.institutions[0].id) : '';
  }
}

async function loadBase() {
  const pair = await Promise.all([api('/api/institutions'), api('/api/students')]);
  state.institutions = pair[0];
  state.students = pair[1];
  renderInstPanel();
  renderStudentList();
  fillSelects();
}

function renderInstPanel() {
  const box = document.getElementById('inst-list');
  if (!state.institutions.length) {
    box.innerHTML = '<span class="hint">暂无机构，请在下方添加。</span>';
    return;
  }
  box.innerHTML = state.institutions.map(function (i) {
    const c = instColor(i.id);
    return '<div class="inst-row">' +
      '<span class="dot" style="background:' + c.border + '"></span>' +
      '<span>' + escapeHtml(i.name) + '</span>' +
      '<label>课时费 <input type="number" min="0" step="1" value="' + escapeHtml(i.hourly_rate) +
      '" data-inst-rate="' + i.id + '"></label> 元/h</div>';
  }).join('');

  Array.prototype.forEach.call(box.querySelectorAll('[data-inst-rate]'), function (inp) {
    inp.addEventListener('change', async function () {
      const id = Number(inp.getAttribute('data-inst-rate'));
      try {
        await api('/api/institutions/' + id, {
          method: 'PUT', headers: JSON_HEADERS,
          body: JSON.stringify({ hourly_rate: Number(inp.value) })
        });
        await refreshAll();
      } catch (err) { showError(err); }
    });
  });
}

function renderStudentList() {
  const box = document.getElementById('student-list');
  box.textContent = state.students.length
    ? ('已有学生：' + state.students.map(function (s) {
        return s.name + (s.type === '自招' ? '（自招）' : '');
      }).join('、'))
    : '暂无学生（可不填学生直接排课）';
}

function fillSelects() {
  const fInst = document.getElementById('f-inst');
  const selInst = document.getElementById('student-inst');
  const fStu = document.getElementById('f-student');
  const instOpts = state.institutions.map(function (i) {
    return '<option value="' + i.id + '">' + escapeHtml(i.name) + '</option>';
  }).join('');
  fInst.innerHTML = '<option value="0">自招（不挂机构）</option>' +
    (instOpts || '<option value="">（暂无机构）</option>');
  selInst.innerHTML = instOpts;
  const stuOpts = state.students.map(function (s) {
    return '<option value="' + s.id + '">' + escapeHtml(s.name) +
      (s.type === '自招' ? '（自招）' : '') + '</option>';
  }).join('');
  fStu.innerHTML = '<option value="">（不指定学生）</option>' + stuOpts;
  if (!document.getElementById('f-date').value) {
    document.getElementById('f-date').value = fmtDate(new Date());
  }
  syncInstForStudent();
}

async function renderWeek() {
  const start = state.weekStart;
  const end = addDays(start, 6);
  const startS = fmtDate(start);
  const endS = fmtDate(end);
  document.getElementById('week-label').textContent = startS + ' ~ ' + endS;

  const items = await api('/api/schedule?start=' + startS + '&end=' + endS);
  const grid = document.getElementById('week-grid');
  grid.innerHTML = '';
  for (let i = 0; i < 7; i++) {
    const d = addDays(start, i);
    const ds = fmtDate(d);
    const col = document.createElement('div');
    col.className = 'day-col';
    const head = document.createElement('div');
    head.className = 'day-head';
    head.innerHTML = '<span>' + WEEKDAYS[i] + '</span><small>' + ds + '</small>';
    col.appendChild(head);
    const dayItems = items.filter(function (x) { return x.date === ds; });
    if (!dayItems.length) {
      const e = document.createElement('div');
      e.className = 'empty';
      e.textContent = '暂无排课';
      col.appendChild(e);
    } else {
      dayItems.forEach(function (it) { col.appendChild(makeClassCard(it)); });
    }
    grid.appendChild(col);
  }
}

function statusClass(s) {
  if (s === '完成') return 'st-done';
  if (s === '请假') return 'st-leave';
  return 'st-cancel';
}

function makeClassCard(it) {
  const c = instColor(it.institution_id);
  const card = document.createElement('div');
  card.className = 'class-card';
  card.style.background = c.bg;
  card.style.borderColor = c.border;

  const top = document.createElement('div');
  top.className = 'cc-top';
  const course = document.createElement('span');
  course.className = 'cc-course';
  course.textContent = it.course_name || '（未命名课程）';
  const badge = document.createElement('span');
  badge.className = 'badge ' + statusClass(it.status);
  badge.textContent = it.status;
  top.appendChild(course);
  top.appendChild(badge);

  const inst = document.createElement('div');
  inst.className = 'cc-inst';
  inst.textContent = instName(it.institution_id);

  const meta = document.createElement('div');
  meta.className = 'cc-meta';
  const who = studName(it.student_id);
  meta.textContent = (who ? who + ' · ' : '') + it.hours + 'h' + (it.note ? ' · ' + it.note : '');

  const actions = document.createElement('div');
  actions.className = 'cc-actions';
  const bStatus = document.createElement('button');
  bStatus.textContent = '切换状态';
  bStatus.addEventListener('click', function () { cycleStatus(it); });
  const bRecord = document.createElement('button');
  bRecord.textContent = '生成学习记录';
  bRecord.addEventListener('click', function () { gotoRecord(it); });
  const bEdit = document.createElement('button');
  bEdit.textContent = '改';
  bEdit.addEventListener('click', function () { editItem(it); });
  const bDel = document.createElement('button');
  bDel.className = 'danger';
  bDel.textContent = '删';
  bDel.addEventListener('click', function () { deleteItem(it); });
  actions.appendChild(bStatus);
  actions.appendChild(bRecord);
  actions.appendChild(bEdit);
  actions.appendChild(bDel);

  card.appendChild(top);
  card.appendChild(inst);
  card.appendChild(meta);
  card.appendChild(actions);
  return card;
}

function gotoRecord(it) {
  const q = new URLSearchParams({
    from: 'schedule',
    date: it.date || '',
    course_name: it.course_name || '',
    schedule_id: String(it.id)
  });
  if (it.student_id != null) q.set('student_id', String(it.student_id));
  if (it.institution_name) q.set('institution_name', it.institution_name);
  window.location.href = '/study.html?' + q.toString();
}

async function cycleStatus(it) {
  const next = STATUSES[(STATUSES.indexOf(it.status) + 1) % STATUSES.length];
  try {
    await api('/api/schedule/' + it.id + '/status', {
      method: 'PATCH', headers: JSON_HEADERS, body: JSON.stringify({ status: next })
    });
    await refreshAll();
  } catch (err) { showError(err); }
}

async function editItem(it) {
  const h = window.prompt('课时（小时）', it.hours);
  if (h === null) return;
  const note = window.prompt('备注', it.note || '');
  if (note === null) return;
  try {
    await api('/api/schedule/' + it.id, {
      method: 'PUT', headers: JSON_HEADERS,
      body: JSON.stringify({ hours: Number(h), note: note })
    });
    await refreshAll();
  } catch (err) { showError(err); }
}

async function deleteItem(it) {
  if (!window.confirm('删除 ' + (it.course_name || '这节课') + '（' + it.date + '）？')) return;
  try {
    await api('/api/schedule/' + it.id, { method: 'DELETE' });
    await refreshAll();
  } catch (err) { showError(err); }
}

async function renderSalary() {
  const now = new Date();
  const url = '/api/salary/summary?window=' + state.salaryWindow +
    '&year=' + now.getFullYear() + '&month=' + (now.getMonth() + 1);
  const d = await api(url);
  const box = document.getElementById('salary-body');
  let html = '<div class="salary-total">' +
    '<div><span>窗口 / 区间</span><strong style="font-size:15px">' +
    (d.window === 'month' ? '本月' : '本年') + ' ' + d.period + '</strong></div>' +
    '<div><span>完成课时合计</span><strong>' + d.total_hours + ' h</strong></div>' +
    '<div><span>工资总额</span><strong>¥' + d.total_salary + '</strong></div>' +
    '</div>';
  html += '<table class="salary-table"><thead><tr>' +
    '<th>机构</th><th>完成课时</th><th>课时费</th><th>工资</th>' +
    '</tr></thead><tbody>';
  d.by_institution.forEach(function (it) {
    const c = instColor(it.institution_id);
    html += '<tr>' +
      '<td><span class="dot" style="background:' + c.border + ';margin-right:6px"></span>' +
      escapeHtml(it.name) + '</td>' +
      '<td>' + it.hours + ' h（' + it.completed_count + ' 节完成）</td>' +
      '<td>¥' + it.hourly_rate + '/h</td>' +
      '<td>¥' + it.salary + '</td>' +
      '</tr>';
  });
  html += '</tbody></table>';
  html += '<p class="hint">口径：仅 status=完成的课时计入；请假/取消不计入。工资 = 完成课时(h) × 该机构课时费(元/h)。统计区间 ' +
    d.range[0] + ' ~ ' + d.range[1] + '。</p>';
  box.innerHTML = html;
}

function showError(err) {
  document.getElementById('app-error').textContent = '操作失败：' + err.message;
}

async function refreshAll() {
  document.getElementById('app-error').textContent = '';
  await Promise.all([renderWeek(), renderSalary()]);
}

function bindEvents() {
  document.getElementById('f-student').addEventListener('change', syncInstForStudent);
  document.getElementById('prev-week').addEventListener('click', async function () {
    state.weekStart = addDays(state.weekStart, -7);
    try { await renderWeek(); } catch (e) { showError(e); }
  });
  document.getElementById('next-week').addEventListener('click', async function () {
    state.weekStart = addDays(state.weekStart, 7);
    try { await renderWeek(); } catch (e) { showError(e); }
  });
  document.getElementById('this-week').addEventListener('click', async function () {
    state.weekStart = mondayOf(new Date());
    try { await renderWeek(); } catch (e) { showError(e); }
  });

  document.getElementById('inst-form').addEventListener('submit', async function (e) {
    e.preventDefault();
    const name = document.getElementById('inst-name').value.trim();
    const rate = Number(document.getElementById('inst-rate').value) || 200;
    if (!name) return;
    try {
      await api('/api/institutions', {
        method: 'POST', headers: JSON_HEADERS,
        body: JSON.stringify({ name: name, hourly_rate: rate })
      });
      e.target.reset();
      document.getElementById('inst-rate').value = '200';
      await loadBase();
      await refreshAll();
    } catch (err) { showError(err); }
  });

  document.getElementById('student-form').addEventListener('submit', async function (e) {
    e.preventDefault();
    const name = document.getElementById('student-name').value.trim();
    const instVal = document.getElementById('student-inst').value;
    if (!name) return;
    try {
      await api('/api/students', {
        method: 'POST', headers: JSON_HEADERS,
        body: JSON.stringify({ name: name, institution_id: instVal ? Number(instVal) : null })
      });
      e.target.reset();
      await loadBase();
      await refreshAll();
    } catch (err) { showError(err); }
  });

  document.getElementById('add-form').addEventListener('submit', async function (e) {
    e.preventDefault();
    const date = document.getElementById('f-date').value;
    const inst = document.getElementById('f-inst').value;
    if (!date || !inst) { showError(new Error('请填写日期并选择机构')); return; }
    const stuVal = document.getElementById('f-student').value;
    if (!stuVal) { showError(new Error('请选择学生')); return; }
    const payload = {
      date: date,
      institution_id: Number(inst),
      student_id: Number(stuVal),
      course_name: document.getElementById('f-course').value.trim(),
      hours: Number(document.getElementById('f-hours').value) || 2,
      note: document.getElementById('f-note').value.trim(),
      status: '完成'
    };
    try {
      await api('/api/schedule', {
        method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(payload)
      });
      document.getElementById('f-course').value = '';
      document.getElementById('f-note').value = '';
      await refreshAll();
    } catch (err) { showError(err); }
  });

  Array.prototype.forEach.call(document.querySelectorAll('[data-window]'), function (b) {
    b.addEventListener('click', function () {
      state.salaryWindow = b.getAttribute('data-window');
      Array.prototype.forEach.call(document.querySelectorAll('[data-window]'), function (x) {
        if (x === b) x.classList.add('active');
        else x.classList.remove('active');
      });
      renderSalary().catch(showError);
    });
  });
}

async function init() {
  state.weekStart = mondayOf(new Date());
  bindEvents();
  try {
    await loadBase();
    await refreshAll();
  } catch (err) { showError(err); }
}

init();
