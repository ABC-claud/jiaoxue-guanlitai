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
// 计划=预排待上（默认，不计工资）→ 完成=已上（计工资）→ 请假/取消=不占用时段
const STATUSES = ['计划', '完成', '请假', '取消'];

const state = {
  weekStart: null,
  institutions: [],
  students: [],
  // 统计窗口默认「本年」（对应飞书需求：本年 + 1-12 月可选）
  salaryWindow: 'year',
  salaryMonth: null,
  homeroomCandidates: [],
  editing: null,
  weekItems: []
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
    const err = new Error(data.error || ('HTTP ' + res.status));
    // 撞课时后端把冲突明细一起返回，挂到 error 上供就地渲染
    err.conflicts = Array.isArray(data.conflicts) ? data.conflicts : null;
    err.status = res.status;
    throw err;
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
    // 没有任何机构时保留「自招（不挂机构）」，不要清成空值，否则下拉看着有选项却提交报「请选择机构」
    fInst.value = state.institutions.length ? String(state.institutions[0].id) : '0';
  }
}

async function loadBase() {
  const pair = await Promise.all([
    api('/api/institutions'), api('/api/students'), api('/api/homeroom-candidates')
  ]);
  state.institutions = pair[0];
  state.students = pair[1];
  state.homeroomCandidates = pair[2].candidates || [];
  renderInstPanel();
  renderStudentList();
  renderHomeroomCandidates();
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
    return '<div class="inst-row" data-inst="' + i.id + '">' +
      '<span class="dot" style="background:' + c.border + '"></span>' +
      '<span class="inst-name">' + escapeHtml(i.name) + '</span>' +
      '<label>课时费 <input type="number" min="0" step="1" value="' + escapeHtml(i.hourly_rate) +
      '" data-inst-rate="' + i.id + '"></label> 元/h' +
      '<span class="inst-actions">' +
      '<button type="button" data-inst-edit="' + i.id + '">改</button>' +
      '<button type="button" class="danger" data-inst-del="' + i.id + '">删</button>' +
      '</span></div>';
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
  Array.prototype.forEach.call(box.querySelectorAll('[data-inst-edit]'), function (btn) {
    btn.addEventListener('click', function () {
      startInstRename(Number(btn.getAttribute('data-inst-edit')));
    });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-inst-del]'), function (btn) {
    btn.addEventListener('click', function () {
      deleteInstitution(Number(btn.getAttribute('data-inst-del')));
    });
  });
}

function startInstRename(id) {
  const inst = state.institutions.filter(function (x) { return x.id === id; })[0];
  const row = document.querySelector('[data-inst="' + id + '"]');
  if (!inst || !row) return;
  row.innerHTML = '<span class="dot" style="background:' + instColor(id).border + '"></span>' +
    '<input class="inst-input" maxlength="40" value="' + escapeHtml(inst.name) + '">' +
    '<span class="inst-grow" style="flex:1 1 auto"></span>' +
    '<span class="inst-actions">' +
    '<button type="button" data-inst-save>保存</button>' +
    '<button type="button" data-inst-cancel>取消</button></span>';
  const input = row.querySelector('.inst-input');
  input.focus();
  input.select();
  const save = row.querySelector('[data-inst-save]');
  save.addEventListener('click', async function () {
    const name = input.value.trim();
    if (!name) { showError(new Error('机构名称不能为空')); return; }
    try {
      await api('/api/institutions/' + id, {
        method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify({ name: name })
      });
      await loadBase();
      await refreshAll();
    } catch (err) { showError(err); }
  });
  row.querySelector('[data-inst-cancel]').addEventListener('click', renderInstPanel);
  input.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); save.click(); }
    if (e.key === 'Escape') renderInstPanel();
  });
}

async function deleteInstitution(id) {
  const inst = state.institutions.filter(function (x) { return x.id === id; })[0];
  if (!inst) return;
  if (!window.confirm('删除机构「' + inst.name + '」？\n（该机构已有排课或学生挂靠时会被拒绝）')) return;
  try {
    await api('/api/institutions/' + id, { method: 'DELETE' });
    await loadBase();
    await refreshAll();
  } catch (err) { showError(err); }
}

// 学生画像的副行文案：只拼有值的项，全空时不占位
function stuSubline(s) {
  const parts = [];
  if (s.enroll_year) parts.push(s.enroll_year);
  if (s.class_type) parts.push(s.class_type);
  if (s.grade) parts.push(s.grade);
  if (s.school) parts.push(s.school);
  if (s.gender && s.gender !== '未填写') parts.push(s.gender);
  if (s.score != null && s.score !== '') parts.push(s.score + ' 分');
  if (s.homeroom) parts.push('班主任 ' + s.homeroom);
  if (s.friend_status) parts.push('好友 ' + s.friend_status);
  return parts.join(' · ');
}

// 班主任候选：录入学生时后端自动积累，这里只负责展示与删除
function renderHomeroomCandidates() {
  const box = document.getElementById('homeroom-chips');
  const dl = document.getElementById('homeroom-options');
  if (!box || !dl) return;
  const names = state.homeroomCandidates;
  dl.innerHTML = names.map(function (n) {
    return '<option value="' + escapeHtml(n) + '"></option>';
  }).join('');
  box.innerHTML = names.length
    ? names.map(function (n) {
        return '<span class="homeroom-chip">' + escapeHtml(n) +
          '<button type="button" data-homeroom-del="' + escapeHtml(n) +
          '" title="删除候选">×</button></span>';
      }).join('')
    : '<span class="hint">暂无候选，录入学生时填入班主任名字即自动积累</span>';
  Array.prototype.forEach.call(box.querySelectorAll('[data-homeroom-del]'), function (btn) {
    btn.addEventListener('click', async function () {
      const name = btn.getAttribute('data-homeroom-del');
      if (!window.confirm('删除班主任候选「' + name + '」？已录入学生身上的名字不受影响。')) return;
      try {
        await api('/api/homeroom-candidates?name=' + encodeURIComponent(name), {
          method: 'DELETE'
        });
        await loadBase();
      } catch (err) { showError(err); }
    });
  });
}

// 课程名联想：直接查课程目录（/api/courses/search），点选即回填课程名
function bindCourseSearch(inputId, suggestId) {
  const input = document.getElementById(inputId);
  const box = document.getElementById(suggestId);
  if (!input || !box) return;
  let timer = null;
  let seq = 0;

  function hide() { box.hidden = true; box.innerHTML = ''; }

  async function search() {
    const q = input.value.trim();
    const my = ++seq;
    try {
      const list = await api('/api/courses/search?q=' + encodeURIComponent(q));
      if (my !== seq) return;   // 输入已经变了，丢弃旧结果
      if (!list.length) {
        box.innerHTML = '<div class="cs-empty">' +
          (q ? '课程目录没有匹配项，可直接输入这个名称' : '课程目录为空，可直接输入课程名') +
          '</div>';
      } else {
        box.innerHTML = list.map(function (c) {
          return '<button type="button" data-course="' + escapeHtml(c.name) + '">' +
            escapeHtml(c.name) + '</button>';
        }).join('');
        Array.prototype.forEach.call(box.querySelectorAll('[data-course]'), function (b) {
          // 先于 blur 回填，避免点选项时输入被判为空
          b.addEventListener('mousedown', function (e) { e.preventDefault(); });
          b.addEventListener('click', function () {
            input.value = b.getAttribute('data-course');
            hide();
            if (inputId === 'f-course') syncHoursFromTime();
          });
        });
      }
      box.hidden = false;
    } catch (err) { hide(); }   // 搜索失败不挡住手工录入
  }

  input.addEventListener('input', function () {
    clearTimeout(timer);
    timer = setTimeout(search, 160);
  });
  input.addEventListener('focus', function () {
    clearTimeout(timer);
    timer = setTimeout(search, 80);
  });
  input.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !box.hidden) { hide(); e.stopPropagation(); }
  });
  document.addEventListener('click', function (e) {
    if (e.target !== input && e.target !== box && !box.contains(e.target)) hide();
  });
}

function renderStudentList() {
  const box = document.getElementById('student-list');
  if (!state.students.length) {
    box.innerHTML = '<span class="hint">暂无学生，请先在下方「添加学生」里建一个，再排课</span>';
    return;
  }
  box.innerHTML = state.students.map(function (s) {
    const sub = stuSubline(s);
    return '<div class="stu-row" data-stu="' + s.id + '">' +
      '<span class="stu-text"><span class="stu-name">' + escapeHtml(s.name) +
      (s.type === '自招' ? ' <span class="badge st-plan">自招</span>' : '') + '</span>' +
      (sub ? '<span class="stu-sub">' + escapeHtml(sub) + '</span>' : '') + '</span>' +
      '<span class="stu-grow"></span>' +
      '<button type="button" data-stu-edit="' + s.id + '">改</button>' +
      '<button type="button" class="danger" data-stu-del="' + s.id + '">删</button>' +
      '</div>';
  }).join('');

  Array.prototype.forEach.call(box.querySelectorAll('[data-stu-edit]'), function (btn) {
    btn.addEventListener('click', function () {
      startStudentEdit(Number(btn.getAttribute('data-stu-edit')));
    });
  });
  Array.prototype.forEach.call(box.querySelectorAll('[data-stu-del]'), function (btn) {
    btn.addEventListener('click', function () {
      deleteStudent(Number(btn.getAttribute('data-stu-del')));
    });
  });
}

function startStudentEdit(id) {
  const stu = state.students.filter(function (x) { return x.id === id; })[0];
  const row = document.querySelector('[data-stu="' + id + '"]');
  if (!stu || !row) return;
  function options(values, labels, current) {
    return values.map(function (v, i) {
      return '<option value="' + escapeHtml(v) + '"' +
        ((current || '') === v ? ' selected' : '') + '>' +
        escapeHtml(labels ? labels[i] : v) + '</option>';
    }).join('');
  }
  const genderOpts = options(['未填写', '男', '女'], null, stu.gender || '未填写');
  const classOpts = options(['', '1V1', '1V2', '1V3', '1V多'],
    ['班型', '1V1', '1V2', '1V3', '1V多'], stu.class_type || '');
  const friendOpts = options(['否', '是'], ['好友：否', '好友：是'],
    stu.friend_status || '否');
  row.classList.add('editing');
  row.innerHTML = '' +
    '<input class="stu-input" data-f="name" maxlength="30" value="' + escapeHtml(stu.name) + '" placeholder="姓名">' +
    '<input class="stu-input sm" data-f="enroll_year" maxlength="10" value="' + escapeHtml(stu.enroll_year || '') + '" placeholder="届">' +
    '<select class="stu-input sm" data-f="class_type" title="班型">' + classOpts + '</select>' +
    '<input class="stu-input sm" data-f="grade" maxlength="10" value="' + escapeHtml(stu.grade || '') +
    '" placeholder="年级" list="grade-options">' +
    '<input class="stu-input sm" data-f="school" maxlength="30" value="' + escapeHtml(stu.school || '') +
    '" placeholder="学校">' +
    '<select class="stu-input sm" data-f="gender" title="性别">' + genderOpts + '</select>' +
    '<input class="stu-input sm" data-f="score" type="number" step="0.5" value="' +
    (stu.score == null ? '' : escapeHtml(stu.score)) + '" placeholder="分数">' +
    '<input class="stu-input sm" data-f="homeroom" maxlength="30" value="' + escapeHtml(stu.homeroom || '') +
    '" placeholder="班主任" list="homeroom-options">' +
    '<select class="stu-input sm" data-f="friend_status" title="好友状态">' + friendOpts + '</select>' +
    '<input class="stu-input" data-f="remark" maxlength="100" value="' + escapeHtml(stu.remark || '') +
    '" placeholder="备注">' +
    '<span class="stu-grow"></span>' +
    '<button type="button" data-stu-save>保存</button>' +
    '<button type="button" data-stu-cancel>取消</button>';
  const inputs = row.querySelectorAll('input, select');
  const nameInput = row.querySelector('[data-f="name"]');
  nameInput.focus();
  nameInput.select();
  function val(f) { return row.querySelector('[data-f="' + f + '"]').value; }
  const save = row.querySelector('[data-stu-save]');
  save.addEventListener('click', async function () {
    const name = val('name').trim();
    if (!name) { showError(new Error('学生姓名不能为空')); return; }
    try {
      await api('/api/students/' + id, {
        method: 'PUT', headers: JSON_HEADERS,
        body: JSON.stringify({
          name: name,
          enroll_year: val('enroll_year').trim(),
          class_type: val('class_type'),
          grade: val('grade').trim(),
          school: val('school').trim(),
          gender: val('gender'),
          score: val('score').trim(),
          homeroom: val('homeroom').trim(),
          friend_status: val('friend_status'),
          remark: val('remark').trim()
        })
      });
      await loadBase();
      await refreshAll();
    } catch (err) { showError(err); }
  });
  row.querySelector('[data-stu-cancel]').addEventListener('click', function () {
    row.classList.remove('editing');
    renderStudentList();
  });
  inputs.forEach(function (el) {
    el.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); save.click(); }
      if (e.key === 'Escape') renderStudentList();
    });
  });
}

async function deleteStudent(id) {
  const stu = state.students.filter(function (x) { return x.id === id; })[0];
  if (!stu) return;
  if (!window.confirm('删除学生「' + stu.name + '」？\n（该学生已有排课/记录时会被拒绝，需先处理这些数据）')) return;
  try {
    await api('/api/students/' + id, { method: 'DELETE' });
    await loadBase();
    await refreshAll();
  } catch (err) { showError(err); }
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
  fStu.innerHTML = state.students.length
    ? '<option value="" disabled selected>请选择学生</option>' + stuOpts
    : '<option value="" disabled selected>暂无学生，请先在下方「添加学生」</option>';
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
  state.weekItems = items;   // 冲突明细里的「改这节」要按 id 找到完整排课再开弹层
  const conflicts = conflictIds(items);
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
      dayItems.forEach(function (it) { col.appendChild(makeClassCard(it, conflicts.has(it.id))); });
    }
    grid.appendChild(col);
  }
}

function hasTime(it) { return !!(it.start_time && it.end_time); }

function conflictIds(items) {
  const active = items.filter(function (x) {
    return (x.status === '计划' || x.status === '完成') && hasTime(x);
  });
  const ids = new Set();
  for (let i = 0; i < active.length; i++) {
    for (let j = i + 1; j < active.length; j++) {
      if (active[i].start_time < active[j].end_time &&
          active[j].start_time < active[i].end_time) {
        ids.add(active[i].id);
        ids.add(active[j].id);
      }
    }
  }
  return ids;
}

function statusClass(s) {
  if (s === '计划') return 'st-plan';
  if (s === '完成') return 'st-done';
  if (s === '请假') return 'st-leave';
  return 'st-cancel';
}

function makeClassCard(it, isConflict) {
  const c = instColor(it.institution_id);
  const card = document.createElement('div');
  card.className = 'class-card' + (isConflict ? ' conflict' : '');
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

  const time = document.createElement('div');
  time.className = 'cc-time';
  time.textContent = hasTime(it)
    ? it.start_time + ' - ' + it.end_time + (isConflict ? ' · 撞课' : '')
    : (isConflict ? ' · 撞课' : '');

  const meta = document.createElement('div');
  meta.className = 'cc-meta';
  const who = studName(it.student_id);
  meta.textContent = (who ? who + ' · ' : '') + it.hours + 'h' + (it.note ? ' · ' + it.note : '');

  const actions = document.createElement('div');
  actions.className = 'cc-actions';
  // 两组：状态/记录（长标签）一组，改/删一组。组间可换行，组内不许拆散，
  // 否则窄列里会出现「记这节课 改 / 删」这种断法
  const groupMain = document.createElement('div');
  groupMain.className = 'cc-group';
  const groupEdit = document.createElement('div');
  groupEdit.className = 'cc-group';
  const bStatus = document.createElement('button');
  bStatus.textContent = '切换状态';
  bStatus.addEventListener('click', function () { cycleStatus(it); });
  const bRecord = document.createElement('button');
  // 这节课已经记过：不再走预填表单，直接打开那条记录；否则进入「记这节课」预填
  const recorded = it.record_id != null && it.record_id !== '';
  bRecord.textContent = recorded ? '已记过 · 查看' : '记这节课';
  bRecord.addEventListener('click', function () {
    if (recorded) {
      window.location.href = '/study.html?record_id=' + encodeURIComponent(it.record_id);
    } else {
      gotoRecord(it);
    }
  });
  const bEdit = document.createElement('button');
  bEdit.textContent = '改';
  bEdit.addEventListener('click', function () { editItem(it); });
  const bDel = document.createElement('button');
  bDel.className = 'danger';
  bDel.textContent = '删';
  bDel.addEventListener('click', function () { deleteItem(it); });
  groupMain.appendChild(bStatus);
  groupMain.appendChild(bRecord);
  groupEdit.appendChild(bEdit);
  groupEdit.appendChild(bDel);
  actions.appendChild(groupMain);
  actions.appendChild(groupEdit);

  card.appendChild(top);
  card.appendChild(inst);
  if (hasTime(it) || isConflict) card.appendChild(time);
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

function instOptions(selected) {
  const opts = state.institutions.map(function (i) {
    return '<option value="' + i.id + '">' + escapeHtml(i.name) + '</option>';
  }).join('');
  return '<option value="0"' + (Number(selected) === 0 ? ' selected' : '') +
    '>自招（不挂机构）</option>' + opts;
}

function studentOptions(selected) {
  return state.students.map(function (s) {
    return '<option value="' + s.id + '"' +
      (Number(selected) === Number(s.id) ? ' selected' : '') + '>' +
      escapeHtml(s.name) + (s.type === '自招' ? '（自招）' : '') + '</option>';
  }).join('');
}

function editItem(it) {
  state.editing = it.id;
  document.getElementById('edit-title').textContent = '#' + it.id;
  document.getElementById('e-date').value = it.date || '';
  document.getElementById('e-start').value = it.start_time || '';
  document.getElementById('e-end').value = it.end_time || '';
  document.getElementById('e-course').value = it.course_name || '';
  document.getElementById('e-hours').value = it.hours;
  document.getElementById('e-note').value = it.note || '';
  document.getElementById('e-status').value =
    STATUSES.indexOf(it.status) >= 0 ? it.status : '计划';
  document.getElementById('e-inst').innerHTML = instOptions(it.institution_id);
  document.getElementById('e-student').innerHTML = studentOptions(it.student_id);
  document.getElementById('edit-error').textContent = '';
  document.getElementById('edit-mask').hidden = false;
}

function closeEdit() {
  state.editing = null;
  document.getElementById('edit-mask').hidden = true;
  document.getElementById('edit-error').textContent = '';
}

function renderEditError(err) {
  const box = document.getElementById('edit-error');
  if (err.conflicts && err.conflicts.length) {
    box.innerHTML = escapeHtml(err.message) + err.conflicts.map(function (c) {
      return '<br>· #' + c.id + ' ' + escapeHtml(c.student_name || '未指定学生') +
        ' ' + escapeHtml(c.start_time) + '-' + escapeHtml(c.end_time) +
        ' ' + escapeHtml(c.course_name || '未命名课程');
    }).join('');
  } else {
    box.textContent = err.message;
  }
}

async function saveEdit() {
  const id = state.editing;
  if (!id) return;
  const date = document.getElementById('e-date').value;
  const stuVal = document.getElementById('e-student').value;
  if (!date) { document.getElementById('edit-error').textContent = '日期必填'; return; }
  if (!stuVal) {
    document.getElementById('edit-error').textContent = state.students.length
      ? '请选择学生' : '还没有学生：请先在下方「添加学生」建一个';
    return;
  }
  const startT = normalizeTimeInput(document.getElementById('e-start'));
  const endT = normalizeTimeInput(document.getElementById('e-end'));
  if (startT === null || endT === null) {
    document.getElementById('edit-error').textContent = '起止时间格式认不出，可写 09:30 或 0930';
    return;
  }
  if ((startT && !endT) || (!startT && endT)) {
    document.getElementById('edit-error').textContent = '起止时间要么都填，要么都留空';
    return;
  }
  const payload = {
    date: date,
    start_time: startT,
    end_time: endT,
    institution_id: Number(document.getElementById('e-inst').value),
    student_id: Number(stuVal),
    course_name: document.getElementById('e-course').value.trim(),
    hours: Number(document.getElementById('e-hours').value) || 0,
    status: document.getElementById('e-status').value,
    note: document.getElementById('e-note').value.trim()
  };
  try {
    await api('/api/schedule/' + id, {
      method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify(payload)
    });
    closeEdit();
    await refreshAll();
  } catch (err) {
    renderEditError(err);
  }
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
  let url = '/api/salary/summary?window=' + state.salaryWindow +
    '&year=' + now.getFullYear();
  if (state.salaryWindow === 'month' && state.salaryMonth) {
    url += '&month=' + state.salaryMonth;
  }
  const d = await api(url);
  const box = document.getElementById('salary-body');
  let html = '<div class="salary-total">' +
    '<div><span>窗口 / 区间</span><strong style="font-size:15px">' +
    (d.window === 'month' ? d.period : '本年 ' + d.period) + '</strong></div>' +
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
  html += '<p class="hint">口径：仅「完成」的课计入；计划/请假/取消不计入。机构课按该机构课时费、自招课按自招统一费率计价。统计区间 ' +
    d.range[0] + ' ~ ' + d.range[1] + '。</p>';
  box.innerHTML = html;
}

function renderConflicts(list) {
  const box = document.getElementById('conflict-box');
  if (!box) return;
  if (!list || !list.length) {
    box.innerHTML = '';
    box.hidden = true;
    return;
  }
  box.hidden = false;
  box.innerHTML = '<div class="conflict-title">同日时段重叠 ' + list.length +
    ' 节，先改其中一节再保存：</div>' +
    list.map(function (c) {
      return '<div class="conflict-item">' +
        '<span class="conflict-id">#' + c.id + '</span>' +
        '<span>' + escapeHtml(c.student_name || '未指定学生') + '</span>' +
        '<span class="conflict-time">' + escapeHtml(c.start_time) + '-' +
        escapeHtml(c.end_time) + '</span>' +
        '<span>' + escapeHtml(c.course_name || '未命名课程') + '</span>' +
        '<span class="stu-grow"></span>' +
        '<button type="button" data-conflict-edit="' + c.id + '">改这节</button>' +
        '</div>';
    }).join('');

  Array.prototype.forEach.call(box.querySelectorAll('[data-conflict-edit]'), function (btn) {
    btn.addEventListener('click', function () {
      const id = Number(btn.getAttribute('data-conflict-edit'));
      const it = state.weekItems.filter(function (x) { return x.id === id; })[0];
      if (!it) {
        showError(new Error('这节课不在当前周，请切到该周后再改'));
        return;
      }
      editItem(it);
    });
  });
}

function showError(err) {
  const msg = '操作失败：' + err.message;
  document.getElementById('app-error').textContent = msg;
  const near = document.getElementById('form-error');
  if (near) near.textContent = msg;
  renderConflicts(err.conflicts || []);
  // 报错原先只写在页顶，表单在页底，撞课提示经常滚出视口，看起来像「点了没反应」
  const anchor = near || document.getElementById('app-error');
  if (anchor && anchor.scrollIntoView) {
    anchor.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
}

function clearError() {
  document.getElementById('app-error').textContent = '';
  const near = document.getElementById('form-error');
  if (near) near.textContent = '';
  renderConflicts([]);
}

async function refreshAll() {
  clearError();
  await Promise.all([renderWeek(), renderSalary()]);
}

// 时间输入归一化：接受 0930 / 9:30 / 9点30 / 9 / 9：30（全角冒号），统一成 HH:MM。
// 返回 '' 表示留空、null 表示认不出（交给调用方报错，不静默吞掉）。
function normTime(raw) {
  let s = String(raw == null ? '' : raw).trim()
    .replace(/：/g, ':').replace(/点/g, ':').replace(/分/g, '')
    .replace(/\s+/g, '').replace(/:+$/, '');
  if (!s) return '';
  let h;
  let mi;
  let m = s.match(/^(\d{1,2}):(\d{1,2})$/);
  if (m) {
    h = Number(m[1]);
    mi = Number(m[2]);
  } else if ((m = s.match(/^(\d{3,4})$/))) {
    const p = m[1].padStart(4, '0');
    h = Number(p.slice(0, 2));
    mi = Number(p.slice(2));
  } else if ((m = s.match(/^(\d{1,2})$/))) {
    h = Number(m[1]);
    mi = 0;
  } else {
    return null;
  }
  if (h > 23 || mi > 59) return null;
  return String(h).padStart(2, '0') + ':' + String(mi).padStart(2, '0');
}

// 把输入框里的原文归一化写回；认不出就标红返回 null，不清空用户已输的内容
function normalizeTimeInput(el) {
  const v = normTime(el.value);
  if (v === null) {
    el.classList.add('bad');
    if (el.setCustomValidity) el.setCustomValidity('时间格式认不出');
    return null;
  }
  el.classList.remove('bad');
  if (el.setCustomValidity) el.setCustomValidity('');
  el.value = v;
  return v;
}

function bindTimeInputs() {
  ['f-start', 'f-end', 'e-start', 'e-end'].forEach(function (id) {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener('blur', function () { normalizeTimeInput(el); });
    el.addEventListener('input', function () {
      el.classList.remove('bad');
      if (el.setCustomValidity) el.setCustomValidity('');
    });
  });
}

function rangeHours(start, end) {
  if (!start || !end) return null;
  const a = start.split(':').map(Number);
  const b = end.split(':').map(Number);
  const mins = (b[0] * 60 + b[1]) - (a[0] * 60 + a[1]);
  return mins > 0 ? Math.round(mins / 60 * 100) / 100 : null;
}

function syncHoursFromTime() {
  const h = rangeHours(normTime(document.getElementById('f-start').value) || '',
    normTime(document.getElementById('f-end').value) || '');
  const box = document.getElementById('f-hours');
  if (h === null) {
    box.readOnly = false;
    box.title = '课时（小时）';
    return;
  }
  box.value = h;
  box.readOnly = true;
  box.title = '课时由起止时段自动计算，清空时段后可手填';
}

// 统计窗口：本年 + 1-12 月，默认本年；点按钮展开，选中后收起
function bindSalaryWindow() {
  const btn = document.getElementById('salary-window-btn');
  const menu = document.getElementById('salary-window-menu');
  if (!btn || !menu) return;
  const values = [['year', 0, '本年']];
  for (let m = 1; m <= 12; m++) values.push(['month', m, m + '月']);
  menu.innerHTML = values.map(function (v) {
    return '<button type="button" data-window="' + v[0] + '" data-month="' + v[1] +
      '" data-key="' + v[0] + '-' + v[1] + '">' + v[2] + '</button>';
  }).join('');
  function currentKey() {
    return state.salaryWindow + '-' +
      (state.salaryWindow === 'month' ? state.salaryMonth : 0);
  }
  function apply() {
    const v = values.filter(function (x) {
      return x[0] === state.salaryWindow &&
        (x[0] === 'year' || x[1] === state.salaryMonth);
    })[0];
    btn.textContent = '统计窗口：' + (v ? v[2] : '本年') + ' ▾';
    Array.prototype.forEach.call(menu.querySelectorAll('[data-key]'), function (b) {
      if (b.getAttribute('data-key') === currentKey()) b.classList.add('active');
      else b.classList.remove('active');
    });
  }
  btn.addEventListener('click', function () {
    menu.hidden = !menu.hidden;
    btn.setAttribute('aria-expanded', menu.hidden ? 'false' : 'true');
  });
  Array.prototype.forEach.call(menu.querySelectorAll('button'), function (b) {
    b.addEventListener('click', function () {
      state.salaryWindow = b.getAttribute('data-window');
      state.salaryMonth = state.salaryWindow === 'month'
        ? Number(b.getAttribute('data-month')) : null;
      menu.hidden = true;
      btn.setAttribute('aria-expanded', 'false');
      apply();
      renderSalary().catch(showError);
    });
  });
  document.addEventListener('click', function (e) {
    if (e.target !== btn && e.target !== menu && !menu.contains(e.target)) {
      menu.hidden = true;
      btn.setAttribute('aria-expanded', 'false');
    }
  });
  apply();
}

function bindEvents() {
  bindTimeInputs();
  bindCourseSearch('f-course', 'f-course-suggest');
  bindCourseSearch('e-course', 'e-course-suggest');
  bindSalaryWindow();
  document.getElementById('f-student').addEventListener('change', syncInstForStudent);
  document.getElementById('f-start').addEventListener('input', syncHoursFromTime);
  document.getElementById('f-end').addEventListener('input', syncHoursFromTime);

  document.getElementById('edit-save').addEventListener('click', saveEdit);
  document.getElementById('edit-cancel').addEventListener('click', closeEdit);
  document.getElementById('edit-mask').addEventListener('click', function (e) {
    if (e.target === e.currentTarget) closeEdit();
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !document.getElementById('edit-mask').hidden) closeEdit();
  });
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
  document.getElementById('copy-last-week').addEventListener('click', async function () {
    if (!window.confirm('把上一周的课复制到当前显示周？\n复制出的课状态为「计划」，上完课改「完成」后才计入工资；撞课的课会跳过。')) return;
    try {
      const r = await api('/api/schedule/copy-week', {
        method: 'POST', headers: JSON_HEADERS,
        body: JSON.stringify({ target_start: fmtDate(state.weekStart) })
      });
      clearError();
      await renderWeek();
      window.alert('已复制 ' + r.copied + ' 节课' + (r.skipped ? '，跳过撞课 ' + r.skipped + ' 节' : ''));
    } catch (e) { showError(e); }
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
        body: JSON.stringify({
          name: name,
          institution_id: instVal ? Number(instVal) : null,
          grade: document.getElementById('student-grade').value.trim(),
          school: document.getElementById('student-school').value.trim(),
          gender: document.getElementById('student-gender').value,
          score: document.getElementById('student-score').value.trim(),
          enroll_year: document.getElementById('student-enroll-year').value.trim(),
          class_type: document.getElementById('student-class-type').value,
          homeroom: document.getElementById('student-homeroom').value.trim(),
          friend_status: document.getElementById('student-friend-status').value,
          remark: document.getElementById('student-remark').value.trim()
        })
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
    if (!stuVal) {
      showError(new Error(state.students.length
        ? '请选择学生'
        : '还没有学生：请先在下方「添加学生」建一个，再到自招页添加自招学生'));
      return;
    }
    const startT = normalizeTimeInput(document.getElementById('f-start'));
    const endT = normalizeTimeInput(document.getElementById('f-end'));
    if (startT === null || endT === null) {
      showError(new Error('起止时间格式认不出，可写 09:30 或 0930'));
      return;
    }
    if ((startT && !endT) || (!startT && endT)) {
      showError(new Error('起止时间要么都填，要么都留空'));
      return;
    }
    const payload = {
      date: date,
      start_time: startT,
      end_time: endT,
      institution_id: Number(inst),
      student_id: Number(stuVal),
      course_name: document.getElementById('f-course').value.trim(),
      hours: Number(document.getElementById('f-hours').value) || 2,
      note: document.getElementById('f-note').value.trim(),
      status: document.getElementById('f-status').value || '计划'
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

}

// 区块显隐切换：默认收起，按钮文字随状态在「显示/隐藏」之间切换。
// 状态只放在 DOM 的 hidden 属性上（刷新后回到默认隐藏），不写 localStorage。
function bindBlockToggle(btnId, boxId) {
  const btn = document.getElementById(btnId);
  const box = document.getElementById(boxId);
  if (!btn || !box) return;
  function apply(hidden) {
    box.hidden = hidden;
    btn.textContent = hidden ? '显示' : '隐藏';
    btn.setAttribute('aria-expanded', hidden ? 'false' : 'true');
  }
  apply(true);
  btn.addEventListener('click', function () { apply(!box.hidden); });
}

bindBlockToggle('salary-block-toggle', 'salary-block');

async function init() {
  state.weekStart = mondayOf(new Date());
  bindEvents();
  try {
    await loadBase();
    await refreshAll();
    focusAddFormIfAsked();
  } catch (err) { showError(err); }
}

// 首页「去排课页录一节课」带 #add-lesson 跳过来：滚到新增表单并聚焦第一格
function focusAddFormIfAsked() {
  if (window.location.hash !== '#add-lesson') return;
  const box = document.getElementById('add-lesson');
  if (!box) return;
  box.scrollIntoView({ behavior: 'smooth', block: 'center' });
  const first = box.querySelector('input, select');
  if (first) first.focus({ preventScroll: true });
}

init();
