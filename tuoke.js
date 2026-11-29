'use strict';

const JSON_HEADERS = { 'Content-Type': 'application/json' };
const TUOKE_STATUSES = ['完成', '请假', '取消'];
const STATUS_CLASS = { '完成': 'st-done', '请假': 'st-leave', '取消': 'st-cancel' };
const state = { teachers: [], enrollments: [], schedule: [], summary: null, tab: 'teachers' };
let modalSubmit = null;

const TEACHER_FIELDS = [
  { key: 'subject', label: '学科 *', required: true },
  { key: 'name', label: '名字 *', required: true },
  { key: 'education', label: '学历' },
  { key: 'age', label: '年龄', type: 'number', min: 0, step: 1 },
  { key: 'phone', label: '手机号' },
  { key: 'wechat', label: '微信', type: 'select', options: ['无', '有'] },
  { key: 'intro', label: '个人介绍', type: 'textarea' },
];

const ENROLLMENT_FIELDS = [
  { key: 'student_id', label: '学生 *', type: 'student' },
  { key: 'subject', label: '学科 *', required: true },
  { key: 'teacher_id', label: '代课老师（可空，排课时可补）', type: 'select', optionsFrom: 'teachers' },
  { key: 'student_rate', label: '学生课时费（元/次）', type: 'number', min: 0, step: '0.01' },
  { key: 'teacher_rate', label: '代课时费（元/次）', type: 'number', min: 0, step: '0.01' },
  { key: 'total_count', label: '报课次数 *', type: 'number', min: 1, step: 1, required: true },
];

const SCHEDULE_EDIT_FIELDS = [
  { key: 'teacher_id', label: '代课老师', type: 'select', optionsFrom: 'allTeachers' },
  { key: 'date', label: '日期 *', type: 'date', required: true },
  { key: 'start_time', label: '开始时间', type: 'time' },
  { key: 'end_time', label: '结束时间', type: 'time' },
  { key: 'hours', label: '课时', type: 'number', min: 0, step: '0.25' },
  { key: 'status', label: '状态', type: 'select', options: TUOKE_STATUSES },
  { key: 'note', label: '备注', type: 'textarea' },
];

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

function yuan(v) {
  return '¥' + Number(v || 0).toFixed(2);
}

function showError(err) {
  document.getElementById('app-error').textContent = '操作失败：' + err.message;
}

function clearError() {
  document.getElementById('app-error').textContent = '';
}

async function loadAll() {
  clearError();
  const result = await Promise.all([
    api('/api/tuoke/sub-teachers'),
    api('/api/tuoke/enrollments'),
    api('/api/tuoke/schedule'),
    api('/api/tuoke/summary'),
  ]);
  state.teachers = result[0];
  state.enrollments = result[1];
  state.schedule = result[2];
  state.summary = result[3];
  renderTeacherFilter();
  renderTeachers();
  renderEnrollments();
  renderMetrics();
  renderScheduleForm();
  renderSchedule();
}

async function runAndLoad(fn) {
  try {
    await fn();
    await loadAll();
  } catch (err) {
    showError(err);
  }
}

/* ---------- 代课老师 ---------- */
function renderTeacherFilter() {
  const sel = document.getElementById('teacher-filter');
  const cur = sel.value;
  const subjects = Array.from(new Set(state.teachers.map(function (t) { return t.subject; }))).sort();
  sel.innerHTML = '<option value="">全部学科</option>' + subjects.map(function (s) {
    return '<option value="' + escapeHtml(s) + '">' + escapeHtml(s) + '</option>';
  }).join('');
  sel.value = subjects.indexOf(cur) >= 0 ? cur : '';
}

function renderTeachers() {
  const box = document.getElementById('teacher-list');
  const filter = document.getElementById('teacher-filter').value;
  const list = state.teachers.filter(function (t) { return !filter || t.subject === filter; });
  if (!list.length) {
    box.innerHTML = '<div class="empty">' +
      (state.teachers.length ? '该学科暂无代课老师' : '暂无代课老师，点「新增代课老师」开始') + '</div>';
    return;
  }
  box.innerHTML = list.map(function (t) {
    const meta = [
      '学历：' + (t.education || '未填写'),
      '年龄：' + (t.age == null ? '未填写' : t.age),
      '手机：' + (t.phone || '未填写'),
      '微信：' + (t.wechat || '无'),
    ].join(' · ');
    return '<div class="teacher-card">' +
      '<div class="teacher-top"><span class="teacher-name">' + escapeHtml(t.name) + '</span>' +
      '<span class="badge st-plan">' + escapeHtml(t.subject) + '</span></div>' +
      '<div class="teacher-meta">' + escapeHtml(meta) + '</div>' +
      (t.intro ? '<div class="teacher-intro">' + escapeHtml(t.intro) + '</div>' : '') +
      '<div class="teacher-actions">' +
        '<button type="button" data-action="edit" data-id="' + t.id + '">编辑</button>' +
        '<button type="button" class="danger" data-action="del" data-id="' + t.id + '">删除</button>' +
      '</div></div>';
  }).join('');
}

/* ---------- 学生拓科 ---------- */
function renderEnrollments() {
  const q = document.getElementById('enr-search').value.trim();
  const list = state.enrollments.filter(function (e) { return !q || e.student_name.indexOf(q) >= 0; });
  const body = document.getElementById('enr-body');
  if (!list.length) {
    body.innerHTML = '<tr><td colspan="13" class="empty">' +
      (state.enrollments.length ? '没有匹配的学生' : '暂无拓科记录，点「新增拓科记录」开始') + '</td></tr>';
  } else {
    body.innerHTML = list.map(function (e) {
      const tip = '学生课时费 ' + yuan(e.student_rate) + ' − 代课时费 ' + yuan(e.teacher_rate) +
        ' = ' + yuan(e.profit_per_lesson) + '/课次；已完成 ' + e.completed_count + ' 课次';
      return '<tr>' +
        '<td>' + escapeHtml(e.student_name) + '</td>' +
        '<td>' + escapeHtml(e.gender) + '</td>' +
        '<td>' + escapeHtml(e.subject) + '</td>' +
        '<td class="num">' + yuan(e.teacher_rate) + '</td>' +
        '<td class="num">' + e.total_count + '</td>' +
        '<td class="num profit" title="' + escapeHtml(tip) + '">' + yuan(e.profit_per_lesson) + '</td>' +
        '<td>' + escapeHtml(e.school) + '</td>' +
        '<td>' + escapeHtml(e.enroll_year) + '</td>' +
        '<td>' + escapeHtml(e.grade) + '</td>' +
        '<td>' + escapeHtml(e.class_type) + '</td>' +
        '<td>' + escapeHtml(e.friend_status) + '</td>' +
        '<td>' + escapeHtml(e.source) + '</td>' +
        '<td><button type="button" data-action="edit" data-id="' + e.id + '">编辑</button> ' +
          '<button type="button" class="danger" data-action="del" data-id="' + e.id + '">删除</button></td>' +
        '</tr>';
    }).join('');
  }
  const t = state.summary ? state.summary.totals : { total_count: 0, profit: 0 };
  document.getElementById('enr-total-count').textContent = t.total_count;
  document.getElementById('enr-total-profit').textContent = yuan(t.profit);
}

function enrollmentFormValues(e) {
  return {
    student_id: { id: e.student_id, name: e.student_name },
    subject: e.subject,
    teacher_id: e.teacher_id == null ? '' : String(e.teacher_id),
    student_rate: e.student_rate,
    teacher_rate: e.teacher_rate,
    total_count: e.total_count,
  };
}

/* ---------- 排课 ---------- */
function renderMetrics() {
  const t = state.summary ? state.summary.totals : {};
  document.getElementById('tuoke-metrics').innerHTML =
    '<div class="metric"><span>拓科报课记录</span><strong>' + (t.enrollments || 0) + '</strong></div>' +
    '<div class="metric"><span>报课总次数</span><strong>' + (t.total_count || 0) + '</strong></div>' +
    '<div class="metric"><span>已完成课次</span><strong>' + (t.completed_count || 0) + '</strong></div>' +
    '<div class="metric"><span>利润合计（仅完成）</span><strong>' + yuan(t.profit) + '</strong></div>';
}

function renderScheduleForm() {
  const enrSel = document.getElementById('sch-enrollment');
  const tSel = document.getElementById('sch-teacher');
  const curEnr = enrSel.value;
  const curT = tSel.value;
  enrSel.innerHTML = '<option value="">请选择拓科记录</option>' + state.enrollments.map(function (e) {
    return '<option value="' + e.id + '">' + escapeHtml(e.student_name + ' · ' + e.subject) + '</option>';
  }).join('');
  tSel.innerHTML = '<option value="">请选择代课老师</option>' + state.teachers.map(function (t) {
    return '<option value="' + t.id + '">' + escapeHtml(t.subject + ' · ' + t.name) + '</option>';
  }).join('');
  if (state.enrollments.some(function (e) { return String(e.id) === curEnr; })) {
    enrSel.value = curEnr;
  }
  const chosen = state.enrollments.find(function (e) { return String(e.id) === enrSel.value; });
  if (chosen && chosen.teacher_id) {
    tSel.value = String(chosen.teacher_id);
  } else if (state.teachers.some(function (t) { return String(t.id) === curT; })) {
    tSel.value = curT;
  }
}

function renderSchedule() {
  const body = document.getElementById('sch-body');
  if (!state.schedule.length) {
    body.innerHTML = '<tr><td colspan="9" class="empty">暂无拓科排课，请在上方保存一条</td></tr>';
    return;
  }
  body.innerHTML = state.schedule.map(function (s) {
    const range = (s.start_time || s.end_time)
      ? ((s.start_time || '—') + ' ~ ' + (s.end_time || '—')) : '—';
    const statusBtns = TUOKE_STATUSES.map(function (st) {
      return '<button type="button" data-action="status" data-id="' + s.id +
        '" data-status="' + st + '"' + (s.status === st ? ' class="active"' : '') + '>' + st + '</button>';
    }).join(' ');
    const profit = s.status === '完成' ? yuan(s.profit_per_lesson) : '—';
    const tip = s.status === '完成'
      ? '已完成，计入利润：' + yuan(s.profit_per_lesson) + '/课次'
      : '请假/取消不计利润';
    return '<tr>' +
      '<td>' + escapeHtml(s.student_name) + '</td>' +
      '<td>' + escapeHtml(s.subject) + '</td>' +
      '<td>' + escapeHtml(s.teacher_name || '未指定') + '</td>' +
      '<td>' + escapeHtml(s.date) + '</td>' +
      '<td>' + escapeHtml(range) + '</td>' +
      '<td class="num">' + s.hours + '</td>' +
      '<td><span class="badge ' + STATUS_CLASS[s.status] + '">' + escapeHtml(s.status) + '</span></td>' +
      '<td class="num profit" title="' + tip + '">' + profit + '</td>' +
      '<td>' + statusBtns +
        ' <button type="button" data-action="edit" data-id="' + s.id + '">编辑</button>' +
        ' <button type="button" class="danger" data-action="del" data-id="' + s.id + '">删除</button></td>' +
      '</tr>';
  }).join('');
}

/* ---------- 弹层表单 ---------- */
function optionsHtml(f, value) {
  const opts = [];
  if (f.optionsFrom === 'teachers') {
    opts.push({ value: '', label: '（暂不指定）' });
    state.teachers.forEach(function (t) {
      opts.push({ value: String(t.id), label: t.subject + ' · ' + t.name });
    });
  } else if (f.optionsFrom === 'allTeachers') {
    state.teachers.forEach(function (t) {
      opts.push({ value: String(t.id), label: t.subject + ' · ' + t.name });
    });
  } else {
    (f.options || []).forEach(function (o) { opts.push({ value: o, label: o }); });
  }
  return opts.map(function (o) {
    return '<option value="' + escapeHtml(o.value) + '"' +
      (String(value || '') === o.value ? ' selected' : '') + '>' + escapeHtml(o.label) + '</option>';
  }).join('');
}

function fieldHtml(f, value) {
  const v = value == null ? '' : value;
  const req = f.required ? ' required' : '';
  if (f.type === 'student') {
    const chosen = value || {};
    return '<div class="picker" data-key="' + f.key + '" data-student-id="' + (chosen.id || '') + '">' +
      '<label>学生 *<input class="picker-search" type="search" placeholder="输入姓名搜索整库学生" autocomplete="off"></label>' +
      '<div class="picker-chosen">' + (chosen.name ? '已选：' + escapeHtml(chosen.name) : '尚未选择学生') + '</div>' +
      '<div class="picker-list"></div></div>';
  }
  if (f.type === 'select') {
    return '<label>' + escapeHtml(f.label) + '<select name="' + f.key + '"' + req + '>' +
      optionsHtml(f, v) + '</select></label>';
  }
  if (f.type === 'textarea') {
    return '<label>' + escapeHtml(f.label) + '<textarea name="' + f.key + '"' + req + '>' +
      escapeHtml(v) + '</textarea></label>';
  }
  const htmlType = ['number', 'date', 'time'].indexOf(f.type) >= 0 ? f.type : 'text';
  const step = f.step != null ? ' step="' + f.step + '"' : '';
  const min = f.min != null ? ' min="' + f.min + '"' : '';
  return '<label>' + escapeHtml(f.label) + '<input type="' + htmlType + '" name="' + f.key + '"' +
    req + step + min + ' value="' + escapeHtml(v) + '"></label>';
}

function bindPicker(root) {
  const input = root.querySelector('.picker-search');
  const list = root.querySelector('.picker-list');
  const chosen = root.querySelector('.picker-chosen');
  let timer = null;

  function renderList(items) {
    if (!items.length) {
      list.innerHTML = '<span class="hint">没有匹配的学生</span>';
      return;
    }
    list.innerHTML = items.map(function (s) {
      return '<button type="button" data-id="' + s.id + '">' + escapeHtml(s.name) + '</button>';
    }).join('');
  }

  async function search(q) {
    try {
      renderList(await api('/api/tuoke/students/search?q=' + encodeURIComponent(q)));
    } catch (err) {
      list.innerHTML = '';
      showError(err);
    }
  }

  input.addEventListener('input', function () {
    clearTimeout(timer);
    const q = input.value.trim();
    timer = setTimeout(function () { search(q); }, 200);
  });
  input.addEventListener('focus', function () { search(input.value.trim()); });
  list.addEventListener('click', function (e) {
    const b = e.target.closest('button[data-id]');
    if (!b) return;
    root.dataset.studentId = b.dataset.id;
    chosen.textContent = '已选：' + b.textContent;
    list.innerHTML = '';
    input.value = '';
  });
}

function openForm(title, fields, values, onSubmit) {
  document.getElementById('modal-title').textContent = title;
  const form = document.getElementById('modal-form');
  form.innerHTML = fields.map(function (f) { return fieldHtml(f, values[f.key]); }).join('') +
    '<div class="form-actions"><button type="submit" class="primary">保存</button>' +
    '<button type="button" data-action="modal-cancel">取消</button></div>';
  modalSubmit = onSubmit;
  document.getElementById('modal').hidden = false;
  form.querySelectorAll('.picker').forEach(bindPicker);
  const first = form.querySelector('input, select, textarea');
  if (first) first.focus();
}

function closeForm() {
  document.getElementById('modal').hidden = true;
  modalSubmit = null;
}

function collectForm(form) {
  const out = {};
  form.querySelectorAll('[name]').forEach(function (el) { out[el.name] = el.value.trim(); });
  let ok = true;
  form.querySelectorAll('.picker[data-key]').forEach(function (p) {
    if (!p.dataset.studentId) { ok = false; return; }
    out[p.dataset.key] = Number(p.dataset.studentId);
  });
  if (!ok) {
    showError(new Error('请先搜索并选择学生'));
    return null;
  }
  return out;
}

/* ---------- 事件绑定 ---------- */
function bindEvents() {
  document.querySelectorAll('.tab-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      state.tab = btn.getAttribute('data-tab');
      document.querySelectorAll('.tab-btn').forEach(function (b) {
        b.classList.toggle('active', b === btn);
      });
      ['teachers', 'enrollments', 'schedule'].forEach(function (name) {
        document.getElementById('panel-' + name).hidden = state.tab !== name;
      });
    });
  });

  document.getElementById('teacher-add').addEventListener('click', function () {
    openForm('新增代课老师', TEACHER_FIELDS, {}, function (p) {
      return api('/api/tuoke/sub-teachers', {
        method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(p),
      });
    });
  });
  document.getElementById('teacher-filter').addEventListener('change', renderTeachers);
  document.getElementById('teacher-refresh').addEventListener('click', function () {
    runAndLoad(async function () {});
  });
  document.getElementById('teacher-list').addEventListener('click', function (e) {
    const b = e.target.closest('button[data-action]');
    if (!b) return;
    const id = Number(b.dataset.id);
    const t = state.teachers.find(function (x) { return x.id === id; });
    if (b.dataset.action === 'edit') {
      openForm('编辑代课老师', TEACHER_FIELDS, t, function (p) {
        return api('/api/tuoke/sub-teachers/' + id, {
          method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify(p),
        });
      });
    } else if (b.dataset.action === 'del') {
      if (!window.confirm('删除代课老师「' + (t ? t.name : '') + '」？')) return;
      runAndLoad(function () {
        return api('/api/tuoke/sub-teachers/' + id, { method: 'DELETE' });
      });
    }
  });

  document.getElementById('enr-search').addEventListener('input', renderEnrollments);
  document.getElementById('enr-refresh').addEventListener('click', function () {
    runAndLoad(async function () {});
  });
  document.getElementById('enr-add').addEventListener('click', function () {
    openForm('新增拓科报课', ENROLLMENT_FIELDS, {}, function (p) {
      return api('/api/tuoke/enrollments', {
        method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(p),
      });
    });
  });
  document.getElementById('enr-body').addEventListener('click', function (e) {
    const b = e.target.closest('button[data-action]');
    if (!b) return;
    const id = Number(b.dataset.id);
    const item = state.enrollments.find(function (x) { return x.id === id; });
    if (b.dataset.action === 'edit') {
      if (!item) return;
      openForm('编辑拓科报课', ENROLLMENT_FIELDS, enrollmentFormValues(item), function (p) {
        return api('/api/tuoke/enrollments/' + id, {
          method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify(p),
        });
      });
    } else if (b.dataset.action === 'del') {
      if (!item) return;
      if (!window.confirm('删除「' + item.student_name + ' · ' + item.subject +
          '」这条拓科记录？该记录下的拓科排课会一并删除。')) return;
      runAndLoad(function () {
        return api('/api/tuoke/enrollments/' + id, { method: 'DELETE' });
      });
    }
  });

  document.getElementById('sch-enrollment').addEventListener('change', function () {
    const e = state.enrollments.find(function (x) { return String(x.id) === this.value; }, this);
    document.getElementById('sch-teacher').value = (e && e.teacher_id) ? String(e.teacher_id) : '';
  });
  document.getElementById('sch-refresh').addEventListener('click', function () {
    runAndLoad(async function () {});
  });
  document.getElementById('schedule-form').addEventListener('submit', function (e) {
    e.preventDefault();
    const payload = {
      enrollment_id: Number(document.getElementById('sch-enrollment').value),
      teacher_id: Number(document.getElementById('sch-teacher').value),
      date: document.getElementById('sch-date').value,
      start_time: document.getElementById('sch-start').value,
      end_time: document.getElementById('sch-end').value,
      hours: document.getElementById('sch-hours').value,
      status: document.getElementById('sch-status').value,
      note: document.getElementById('sch-note').value,
    };
    if (!payload.enrollment_id || !payload.teacher_id) {
      showError(new Error('请选择拓科记录与代课老师'));
      return;
    }
    runAndLoad(function () {
      return api('/api/tuoke/schedule', {
        method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(payload),
      });
    }).then(function () {
      document.getElementById('sch-note').value = '';
    });
  });
  document.getElementById('sch-body').addEventListener('click', function (e) {
    const b = e.target.closest('button[data-action]');
    if (!b) return;
    const id = Number(b.dataset.id);
    if (b.dataset.action === 'status') {
      runAndLoad(function () {
        return api('/api/tuoke/schedule/' + id + '/status', {
          method: 'PATCH', headers: JSON_HEADERS,
          body: JSON.stringify({ status: b.dataset.status }),
        });
      });
    } else if (b.dataset.action === 'del') {
      if (!window.confirm('删除这条拓科排课？')) return;
      runAndLoad(function () {
        return api('/api/tuoke/schedule/' + id, { method: 'DELETE' });
      });
    } else if (b.dataset.action === 'edit') {
      const s = state.schedule.find(function (x) { return x.id === id; });
      if (!s) return;
      const values = {
        teacher_id: s.teacher_id == null ? '' : String(s.teacher_id),
        date: s.date,
        start_time: s.start_time || '',
        end_time: s.end_time || '',
        hours: s.hours,
        status: s.status,
        note: s.note || '',
      };
      openForm('编辑拓科排课', SCHEDULE_EDIT_FIELDS, values, function (p) {
        return api('/api/tuoke/schedule/' + id, {
          method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify(p),
        });
      });
    }
  });

  document.getElementById('modal-close').addEventListener('click', closeForm);
  document.getElementById('modal-form').addEventListener('click', function (e) {
    if (e.target.closest('[data-action="modal-cancel"]')) closeForm();
  });
  document.getElementById('modal-form').addEventListener('submit', async function (e) {
    e.preventDefault();
    if (!modalSubmit) return;
    const payload = collectForm(this);
    if (payload === null) return;
    const fn = modalSubmit;
    try {
      await fn(payload);
      closeForm();
      await loadAll();
    } catch (err) {
      showError(err);
    }
  });
}

async function init() {
  const d = new Date();
  document.getElementById('sch-date').value = [
    d.getFullYear(),
    String(d.getMonth() + 1).padStart(2, '0'),
    String(d.getDate()).padStart(2, '0'),
  ].join('-');
  bindEvents();
  try {
    await loadAll();
  } catch (err) {
    showError(err);
  }
}

init();
