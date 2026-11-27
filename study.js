'use strict';

const HW_STATUSES = ['全部完成', '部分完成', '没有写'];

const state = {
  weekStart: null,
  students: [],
  courses: [],
  editingId: null,
  selectedCourse: null,
  suggestTimer: null,
  scheduleId: null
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

function showError(err) {
  document.getElementById('app-ok').textContent = '';
  document.getElementById('app-error').textContent = '操作失败：' + err.message;
}

function showOk(msg) {
  document.getElementById('app-error').textContent = '';
  document.getElementById('app-ok').textContent = msg;
  setTimeout(function () {
    document.getElementById('app-ok').textContent = '';
  }, 3000);
}

function clearMessages() {
  document.getElementById('app-error').textContent = '';
  document.getElementById('app-ok').textContent = '';
}

async function loadBase() {
  const pair = await Promise.all([api('/api/students'), api('/api/courses')]);
  state.students = pair[0];
  state.courses = pair[1];
  renderCourseList();
  fillStudentSelects();
}

function fillStudentSelects() {
  const opts = state.students.map(function (s) {
    return '<option value="' + s.id + '">' + escapeHtml(s.name) + '</option>';
  }).join('');
  document.getElementById('sr-student').innerHTML = '<option value="">（不指定学生）</option>' + opts;
  const prev = document.getElementById('filter-student').value;
  document.getElementById('filter-student').innerHTML = '<option value="">全部学生</option>' + opts;
  if (prev) document.getElementById('filter-student').value = prev;
}

function renderCourseList() {
  const box = document.getElementById('course-list');
  if (!state.courses.length) {
    box.innerHTML = '<span class="hint">课程目录为空，请在下方添加标准课程。</span>';
    return;
  }
  box.innerHTML = state.courses.map(function (c) {
    return '<div class="course-row">' +
      '<strong>' + escapeHtml(c.name) + '</strong>' +
      '<span class="ctext">' + escapeHtml(c.content || '（无标准内容）') + '</span>' +
      '<span class="row-actions">' +
      '<button data-course-edit="' + c.id + '">改</button>' +
      '<button class="danger" data-course-del="' + c.id + '">删</button>' +
      '</span></div>';
  }).join('');

  Array.prototype.forEach.call(box.querySelectorAll('[data-course-edit]'), function (b) {
    b.addEventListener('click', function () {
      const id = Number(b.getAttribute('data-course-edit'));
      const c = state.courses.filter(function (x) { return x.id === id; })[0];
      if (!c) return;
      const name = window.prompt('课程名称', c.name);
      if (name === null) return;
      const content = window.prompt('标准内容', c.content || '');
      if (content === null) return;
      api('/api/courses/' + id, {
        method: 'PUT', headers: JSON_HEADERS,
        body: JSON.stringify({ name: name.trim(), content: content })
      }).then(async function () {
        showOk('课程已更新');
        await loadBase();
      }).catch(showError);
    });
  });

  Array.prototype.forEach.call(box.querySelectorAll('[data-course-del]'), function (b) {
    b.addEventListener('click', async function () {
      const id = Number(b.getAttribute('data-course-del'));
      const c = state.courses.filter(function (x) { return x.id === id; })[0];
      if (!c || !window.confirm('删除课程「' + c.name + '」？')) return;
      try {
        await api('/api/courses/' + id, { method: 'DELETE' });
        showOk('课程已删除');
        await loadBase();
      } catch (err) { showError(err); }
    });
  });
}

function hideSuggest() {
  document.getElementById('course-suggest').classList.remove('show');
  document.getElementById('course-suggest').innerHTML = '';
}

function showSuggest(items) {
  const box = document.getElementById('course-suggest');
  if (!items.length) {
    box.innerHTML = '<button type="button" disabled style="color:#6b7280">没有匹配的课程</button>';
    box.classList.add('show');
    return;
  }
  box.innerHTML = items.map(function (c) {
    return '<button type="button" data-pick="' + c.id + '">' + escapeHtml(c.name) + '</button>';
  }).join('');
  box.classList.add('show');
  Array.prototype.forEach.call(box.querySelectorAll('[data-pick]'), function (b) {
    b.addEventListener('click', function () {
      const id = Number(b.getAttribute('data-pick'));
      const c = state.courses.filter(function (x) { return x.id === id; })[0];
      if (!c) return;
      document.getElementById('sr-course').value = c.name;
      document.getElementById('sr-content').value = c.content || '';
      state.selectedCourse = c;
      hideSuggest();
      showOk('已带出标准内容，可直接修改');
    });
  });
}

function bindCourseSearch() {
  const input = document.getElementById('sr-course');
  input.addEventListener('input', function () {
    state.selectedCourse = null;
    const q = input.value.trim();
    if (state.suggestTimer) clearTimeout(state.suggestTimer);
    if (!q) { hideSuggest(); return; }
    state.suggestTimer = setTimeout(function () {
      api('/api/courses/search?q=' + encodeURIComponent(q))
        .then(showSuggest)
        .catch(showError);
    }, 150);
  });
  input.addEventListener('focus', function () {
    if (input.value.trim()) showSuggest(state.courses.filter(function (c) {
      return c.name.indexOf(input.value.trim()) >= 0;
    }).slice(0, 20));
  });
  document.addEventListener('click', function (e) {
    if (!e.target.closest('.course-wrap')) hideSuggest();
  });
}

function statusClass(s) {
  if (s === '全部完成') return 'hw-done';
  if (s === '部分完成') return 'hw-partial';
  return 'hw-none';
}

function prefillFromSchedule() {
  const q = new URLSearchParams(window.location.search);
  if (q.get('from') !== 'schedule') return;
  state.scheduleId = q.get('schedule_id') || null;
  if (q.get('date')) document.getElementById('sr-date').value = q.get('date');
  if (q.get('student_id')) document.getElementById('sr-student').value = q.get('student_id');
  if (q.get('course_name')) document.getElementById('sr-course').value = q.get('course_name');
  const inst = q.get('institution_name') || '自招（不挂机构）';
  document.getElementById('sr-source').value =
    (state.scheduleId ? '排课 #' + state.scheduleId + ' · ' : '') + inst;
  document.getElementById('sr-source-wrap').style.display = '';
}

function resetRecordForm() {
  state.editingId = null;
  state.selectedCourse = null;
  state.scheduleId = null;
  document.getElementById('sr-source-wrap').style.display = 'none';
  document.getElementById('sr-source').value = '';
  document.getElementById('record-form').reset();
  document.getElementById('sr-date').value = fmtDate(new Date());
  document.getElementById('record-form-title').textContent = '新增学习记录';
  document.getElementById('sr-save').textContent = '保存记录';
  document.getElementById('cancel-edit').style.display = 'none';
  hideSuggest();
}

function weekUrls() {
  const start = fmtDate(state.weekStart);
  const end = fmtDate(addDays(state.weekStart, 6));
  const sid = document.getElementById('filter-student').value;
  const qs = 'start=' + start + '&end=' + end + (sid ? '&student_id=' + sid : '');
  return { qs: qs, start: start, end: end };
}

async function renderRecords() {
  const u = weekUrls();
  document.getElementById('week-label').textContent = u.start + ' ~ ' + u.end;
  document.getElementById('export-link').href = '/api/study-records/export.png?' + u.qs;
  document.getElementById('export-csv').href = '/api/study-records/export.csv?' + u.qs;
  document.getElementById('export-json').href = '/api/study-records/export.json?' + u.qs;
  const records = await api('/api/study-records?' + u.qs);
  const box = document.getElementById('record-list');
  if (!records.length) {
    box.innerHTML = '<div class="hint">本周暂无学习记录。</div>';
    return;
  }
  box.innerHTML = records.map(function (r) {
    return '<div class="record-card">' +
      '<div class="rc-head">' +
      '<strong>' + escapeHtml(r.course_name || '（未命名课程）') + '</strong>' +
      '<span class="rc-meta">' + escapeHtml(r.date) +
      (r.student_name ? ' · ' + escapeHtml(r.student_name) : '') + '</span>' +
      '<span class="badge ' + statusClass(r.homework_status) + '">' +
      escapeHtml(r.homework_status) + '</span>' +
      '</div>' +
      '<div class="rc-body">' +
      '<span class="lbl">课程内容：</span><p>' + escapeHtml(r.content || '（无）') + '</p>' +
      '<span class="lbl">作业内容：</span><p>' + escapeHtml(r.homework || '（无）') + '</p>' +
      '</div>' +
      '<div class="rc-actions">' +
      '<button data-rec-edit="' + r.id + '">改</button>' +
      '<button class="danger" data-rec-del="' + r.id + '">删</button>' +
      '</div></div>';
  }).join('');

  Array.prototype.forEach.call(box.querySelectorAll('[data-rec-edit]'), function (b) {
    b.addEventListener('click', function () {
      const id = Number(b.getAttribute('data-rec-edit'));
      const r = records.filter(function (x) { return x.id === id; })[0];
      if (!r) return;
      state.editingId = id;
      document.getElementById('sr-date').value = r.date;
      document.getElementById('sr-student').value = r.student_id == null ? '' : String(r.student_id);
      document.getElementById('sr-course').value = r.course_name || '';
      document.getElementById('sr-content').value = r.content || '';
      document.getElementById('sr-homework').value = r.homework || '';
      document.getElementById('sr-status').value = HW_STATUSES.indexOf(r.homework_status) >= 0
        ? r.homework_status : HW_STATUSES[0];
      document.getElementById('record-form-title').textContent = '编辑学习记录 #' + id;
      document.getElementById('sr-save').textContent = '保存修改';
      document.getElementById('cancel-edit').style.display = '';
      document.getElementById('sr-course').scrollIntoView({ behavior: 'smooth', block: 'center' });
      clearMessages();
    });
  });

  Array.prototype.forEach.call(box.querySelectorAll('[data-rec-del]'), function (b) {
    b.addEventListener('click', async function () {
      const id = Number(b.getAttribute('data-rec-del'));
      if (!window.confirm('删除这条学习记录？')) return;
      try {
        await api('/api/study-records/' + id, { method: 'DELETE' });
        showOk('记录已删除');
        if (state.editingId === id) resetRecordForm();
        await renderRecords();
      } catch (err) { showError(err); }
    });
  });
}

function bindEvents() {
  document.getElementById('course-form').addEventListener('submit', async function (e) {
    e.preventDefault();
    const name = document.getElementById('course-name').value.trim();
    const content = document.getElementById('course-content').value;
    if (!name) return;
    try {
      await api('/api/courses', {
        method: 'POST', headers: JSON_HEADERS,
        body: JSON.stringify({ name: name, content: content })
      });
      e.target.reset();
      showOk('课程已添加');
      await loadBase();
    } catch (err) { showError(err); }
  });

  document.getElementById('record-form').addEventListener('submit', async function (e) {
    e.preventDefault();
    const payload = {
      date: document.getElementById('sr-date').value,
      student_id: document.getElementById('sr-student').value || null,
      course_name: document.getElementById('sr-course').value.trim(),
      content: document.getElementById('sr-content').value,
      homework: document.getElementById('sr-homework').value,
      homework_status: document.getElementById('sr-status').value,
      schedule_id: state.scheduleId
    };
    if (!payload.date || !payload.course_name) {
      showError(new Error('请填写日期和课程名称'));
      return;
    }
    const url = state.editingId
      ? '/api/study-records/' + state.editingId
      : '/api/study-records';
    try {
      await api(url, {
        method: state.editingId ? 'PUT' : 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify(payload)
      });
      showOk(state.editingId ? '记录已更新' : '记录已保存');
      resetRecordForm();
      await loadBase();
      await renderRecords();
    } catch (err) { showError(err); }
  });

  document.getElementById('cancel-edit').addEventListener('click', function () {
    resetRecordForm();
    clearMessages();
  });

  document.getElementById('prev-week').addEventListener('click', async function () {
    state.weekStart = addDays(state.weekStart, -7);
    try { await renderRecords(); } catch (e) { showError(e); }
  });
  document.getElementById('next-week').addEventListener('click', async function () {
    state.weekStart = addDays(state.weekStart, 7);
    try { await renderRecords(); } catch (e) { showError(e); }
  });
  document.getElementById('this-week').addEventListener('click', async function () {
    state.weekStart = mondayOf(new Date());
    try { await renderRecords(); } catch (e) { showError(e); }
  });
  document.getElementById('filter-student').addEventListener('change', function () {
    renderRecords().catch(showError);
  });

  bindCourseSearch();
}

async function init() {
  state.weekStart = mondayOf(new Date());
  document.getElementById('sr-date').value = fmtDate(new Date());
  bindEvents();
  try {
    await loadBase();
    prefillFromSchedule();
    await renderRecords();
  } catch (err) { showError(err); }
}

init();
