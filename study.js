'use strict';

const HW_STATUSES = ['全部完成', '部分完成', '没有写', '今日布置'];

const state = {
  weekStart: null,
  students: [],
  courses: [],
  institutions: [],
  editingId: null,
  selectedCourse: null,
  suggestTimer: null,
  scheduleId: null,
  scheduleInstitutionName: null,
  formPhotos: [],
  studentCombos: null,
  records: [],
  // 列表视图：date = 按日期（默认，一记录一行）；class = 按班课（一节课一行）；
  // month = 按月（整月课表，1v1 与班课合并，可按机构/学生筛）
  view: 'date',
  classSessions: [],
  monthStart: null,
  overview: null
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
    // 保留状态码与响应体：409（这节课已有记录）要靠 existing_id 跳到那条记录
    err.status = res.status;
    err.data = data;
    throw err;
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
  const pair = await Promise.all([
    api('/api/students'), api('/api/courses'), api('/api/institutions')
  ]);
  state.students = pair[0];
  state.courses = pair[1];
  state.institutions = pair[2];
  renderCourseList();
  syncStudentCombos();
  updateInstitutionPreview();
  renderInstitutionFilter();
}

// 机构筛选下拉：只在「按月」视图可用，自招课用哨兵 id=0 单列一项
function renderInstitutionFilter() {
  const sel = document.getElementById('filter-institution');
  if (!sel) return;
  const cur = sel.value;
  sel.innerHTML = '<option value="">全部机构</option>' +
    (state.institutions || []).map(function (i) {
      return '<option value="' + i.id + '">' + escapeHtml(i.name) + '</option>';
    }).join('') +
    '<option value="0">自招（不挂机构）</option>';
  sel.value = cur;
}

// ---------- 可搜索学生下拉：输入框负责过滤，隐藏 input 存 id ----------
function studentOptions(emptyLabel) {
  return [{ value: '', label: emptyLabel }].concat(state.students.map(function (s) {
    return { value: String(s.id), label: String(s.name || '') };
  }));
}

function makeStudentCombo(hiddenId, searchId, suggestId, emptyLabel) {
  const hidden = document.getElementById(hiddenId);
  const search = document.getElementById(searchId);
  const box = document.getElementById(suggestId);
  let active = -1;
  let picking = false;

  function options() { return studentOptions(emptyLabel); }
  function labelFor(value) {
    const hit = options().filter(function (o) { return o.value === String(value); })[0];
    return hit ? hit.label : '';
  }
  function display() { search.value = labelFor(hidden.value); }
  function hide() {
    box.classList.remove('show');
    box.innerHTML = '';
    active = -1;
  }
  function filtered() {
    const q = search.value.trim().toLowerCase();
    return options().filter(function (o) {
      return !q || o.label.toLowerCase().indexOf(q) >= 0;
    }).slice(0, 50);
  }
  function highlight() {
    Array.prototype.forEach.call(box.querySelectorAll('[data-idx]'), function (b, i) {
      b.classList.toggle('active', i === active);
    });
  }
  function render() {
    active = -1;
    const list = filtered();
    if (!list.length) {
      box.innerHTML = '<button type="button" disabled style="color:#6b7280">没有匹配的学生</button>';
    } else {
      box.innerHTML = list.map(function (o, i) {
        return '<button type="button" data-idx="' + i + '">' + escapeHtml(o.label) + '</button>';
      }).join('');
    }
    box.classList.add('show');
  }
  function pick(o) {
    picking = true;
    hidden.value = o.value;
    search.value = o.label;
    hide();
    hidden.dispatchEvent(new Event('change', { bubbles: true }));
    setTimeout(function () { picking = false; }, 0);
  }

  search.addEventListener('input', render);
  search.addEventListener('focus', render);
  search.addEventListener('keydown', function (e) {
    const list = filtered();
    if (e.key === 'Escape') { hide(); return; }
    if (!box.classList.contains('show')) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      active = Math.min(active + 1, list.length - 1);
      highlight();
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      active = Math.max(active - 1, 0);
      highlight();
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (active >= 0 && list[active]) pick(list[active]);
      else if (list.length === 1) pick(list[0]);
    }
  });
  box.addEventListener('click', function (e) {
    const b = e.target.closest('[data-idx]');
    if (!b) return;
    const o = filtered()[Number(b.getAttribute('data-idx'))];
    if (o) pick(o);
  });
  search.addEventListener('blur', function () {
    setTimeout(function () { if (!picking) display(); }, 150);
  });
  document.addEventListener('click', function (e) {
    if (!e.target.closest('.combo-wrap')) hide();
  });

  return {
    display: display,
    hide: hide,
    sync: function () {
      const v = String(hidden.value || '');
      if (v && !options().some(function (o) { return o.value === v; })) hidden.value = '';
      display();
    }
  };
}

function initStudentCombos() {
  state.studentCombos = {
    form: makeStudentCombo('sr-student', 'sr-student-search', 'sr-student-suggest', '（不指定学生）'),
    filter: makeStudentCombo('filter-student', 'filter-student-search', 'filter-student-suggest', '全部学生')
  };
}

function syncStudentCombos() {
  if (!state.studentCombos) return;
  state.studentCombos.form.sync();
  state.studentCombos.filter.sync();
}

function setFormStudent(id) {
  document.getElementById('sr-student').value = (id == null || id === '') ? '' : String(id);
  if (state.studentCombos) state.studentCombos.form.display();
  updateInstitutionPreview();
}

// ---------- 「将保存的机构」预览：与后端 _resolve_record_institution 同一优先级 ----------
// 带排课时取该节课的机构；否则按所选学生推断（自招=哨兵名，代课=学生当前机构）。
function institutionNameById(id) {
  const hit = state.institutions.filter(function (i) {
    return String(i.id) === String(id);
  })[0];
  return hit ? hit.name : '';
}

function previewInstitution() {
  if (state.scheduleId) {
    return '排课 #' + state.scheduleId + ' · ' + (state.scheduleInstitutionName || '—');
  }
  const sid = document.getElementById('sr-student').value;
  if (!sid) return '—';
  const s = state.students.filter(function (x) { return String(x.id) === String(sid); })[0];
  if (!s) return '—';
  if (s.type === '自招') return '自招（不挂机构）';
  if (s.institution_id == null || s.institution_id === '') return '—';
  return institutionNameById(s.institution_id) || '—';
}

function updateInstitutionPreview() {
  const input = document.getElementById('sr-source');
  if (input) input.value = previewInstitution();
}

function renderCourseList() {
  // 课程目录的增删改已迁到独立页面（/catalog.html），这里只回一个总数，
  // 本页仍需要 state.courses 做课程名联想
  const box = document.getElementById('course-summary');
  if (!box) return;
  const topics = {};
  state.courses.forEach(function (c) {
    const k = c.topic_name || '未分类';
    topics[k] = (topics[k] || 0) + 1;
  });
  const names = Object.keys(topics);
  box.textContent = state.courses.length
    ? ('目录里共 ' + state.courses.length + ' 条课程，分布在 ' + names.length + ' 个专题：' +
       names.map(function (n) { return n + ' ' + topics[n] + ' 条'; }).join(' · '))
    : '课程目录还是空的，先去「课程目录」页建专题和条目，这里就能联想课程名了。';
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
      refreshPhrases();
      showOk('已带出标准内容，可直接修改');
    });
  });
}

function bindCourseSearch() {
  const input = document.getElementById('sr-course');
  input.addEventListener('input', function () {
    state.selectedCourse = null;
    refreshPhrases();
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
  if (s === '今日布置') return 'hw-today';
  return 'hw-none';
}

// ---------- 讲义照片：新图先暂存，记录保存后上传；已存图可直接删 ----------
function renderFormPhotos() {
  const box = document.getElementById('sr-photo-preview');
  box.innerHTML = state.formPhotos.map(function (p, i) {
    return '<div class="photo-item"><img src="' + escapeHtml(p.url) + '" alt="讲义照片">' +
      '<button type="button" class="danger" data-photo-remove="' + i + '">删除</button></div>';
  }).join('');
}

function clearFormPhotos() {
  state.formPhotos.forEach(function (p) {
    if (p.url && p.url.indexOf('blob:') === 0) URL.revokeObjectURL(p.url);
  });
  state.formPhotos = [];
  renderFormPhotos();
}

async function uploadFormPhotos(rid) {
  for (let i = 0; i < state.formPhotos.length; i++) {
    const p = state.formPhotos[i];
    if (p.id) continue;
    const fd = new FormData();
    fd.append('photo', p.file);
    const saved = await api('/api/study-records/' + rid + '/photos',
      { method: 'POST', body: fd });
    p.id = saved.id;
    p.url = saved.url;
  }
}

// ---------- 常用语：候选按当前课程名 + 类型即时刷新 ----------
function phraseText(kind) {
  return document.getElementById(kind === 'content' ? 'sr-content' : 'sr-homework').value;
}

function renderPhrases(kind, items) {
  const box = document.getElementById('phrase-' + kind);
  if (!items.length) { box.innerHTML = ''; return; }
  box.innerHTML = '<span class="phrase-label">常用语 · 点选填入：</span>' + items.map(function (p) {
    const short = p.text.length > 32 ? p.text.slice(0, 32) + '…' : p.text;
    return '<span class="phrase-item">' +
      '<button type="button" data-phrase-pick="' + p.id +
      '" title="' + escapeHtml(p.text) + '">' + escapeHtml(short) + '</button>' +
      '<button type="button" class="phrase-del" data-phrase-del="' + p.id +
      '" title="删除常用语">×</button></span>';
  }).join('');
}

function refreshPhrases() {
  const course = document.getElementById('sr-course').value.trim();
  ['content', 'homework'].forEach(function (kind) {
    const box = document.getElementById('phrase-' + kind);
    if (!course) { box.innerHTML = ''; return; }
    api('/api/course-phrases?course_name=' + encodeURIComponent(course) + '&kind=' + kind)
      .then(function (items) { renderPhrases(kind, items); })
      .catch(function () { box.innerHTML = ''; });
  });
}

// ---------- 保存成功后浮出「存为常用语」：不自动写库，只在用户点击时保存 ----------
// 本次会话里被「不用」过（课程名 + 文本）的，不再重复打扰；刷新页面即重置。
const declinedPhraseKeys = {};
let phraseHintTimer = null;
let phrasePromptSeq = 0;

function normPhrase(s) {
  return String(s == null ? '' : s).trim().toLowerCase();
}

// 该课程名的标准内容：优先用刚选中的目录条目，其次按名称回目录里找；
// 目录里没有这门课（自由输入）返回 null，视为「不是抄标准内容」。
function standardContentFor(courseName) {
  if (state.selectedCourse && state.selectedCourse.name === courseName) {
    return state.selectedCourse.content || '';
  }
  const hit = state.courses.filter(function (c) { return c.name === courseName; })[0];
  return hit ? (hit.content || '') : null;
}

function hidePhraseHint() {
  const el = document.getElementById('phrase-hint');
  if (phraseHintTimer) { clearTimeout(phraseHintTimer); phraseHintTimer = null; }
  if (!el) return;
  el.hidden = true;
  el.className = 'phrase-hint';
  el.innerHTML = '';
}

// 课程名为空时不给存，只提示补课程名
function renderPhraseNoCourseHint() {
  const el = document.getElementById('phrase-hint');
  if (!el) return;
  el.className = 'phrase-hint';
  el.innerHTML = '<span class="ph-text">还没填课程名称，先补上课程名，才能把这段内容存为该课程的常用语。</span>' +
    '<span class="ph-actions"><button type="button" data-phrase-skip>知道了</button></span>';
  el.querySelector('[data-phrase-skip]').addEventListener('click', hidePhraseHint);
  el.hidden = false;
}

function renderPhrasePrompt(snap, errMsg) {
  const el = document.getElementById('phrase-hint');
  if (!el) return;
  const course = escapeHtml(snap.course);
  const lead = snap.standard != null
    ? '本次内容和「' + course + '」的标准内容不同，要存为该课程的常用语吗？'
    : '要存为常用语吗？（课程：' + course + '）';
  const err = errMsg
    ? '<span class="ph-error">存常用语失败：' + escapeHtml(errMsg) + '，可重试。</span>'
    : '';
  el.className = 'phrase-hint';
  el.innerHTML = err +
    '<span class="ph-text">' + lead + '</span>' +
    '<span class="ph-actions">' +
    '<button type="button" class="primary" data-phrase-save>存为常用语</button>' +
    '<button type="button" data-phrase-skip>不用</button>' +
    '</span>';
  el.querySelector('[data-phrase-save]').addEventListener('click', function () {
    savePromptPhrase(snap, el);
  });
  el.querySelector('[data-phrase-skip]').addEventListener('click', function () {
    declinedPhraseKeys[phraseKey(snap)] = true;
    hidePhraseHint();
  });
  el.hidden = false;
}

function phraseKey(snap) {
  return String(snap.course) + '\u0000' + normPhrase(snap.text);
}

async function savePromptPhrase(snap, el) {
  const btns = el.querySelectorAll('button');
  Array.prototype.forEach.call(btns, function (b) { b.disabled = true; });
  const saveBtn = el.querySelector('[data-phrase-save]');
  if (saveBtn) saveBtn.textContent = '保存中…';
  try {
    await api('/api/course-phrases', {
      method: 'POST', headers: JSON_HEADERS,
      body: JSON.stringify({ course_name: snap.course, kind: 'content', text: snap.text.trim() })
    });
    if (el !== document.getElementById('phrase-hint')) return;
    el.className = 'phrase-hint ok';
    el.innerHTML = '<span class="ph-text">已存为常用语 · 「' + escapeHtml(snap.course) + '」</span>';
    phraseHintTimer = setTimeout(hidePhraseHint, 2000);
  } catch (err) {
    if (el !== document.getElementById('phrase-hint')) return;
    renderPhrasePrompt(snap, err.message); // 提示条内展示原因，页面其它部分不受影响
  }
}

// 三个条件全满足才提示：内容非空、与标准内容不同（自由输入视为不同）、没见过这条常用语
async function maybePromptPhrase(snap) {
  const seq = ++phrasePromptSeq; // 连续保存时只让最后一次的提示落地
  const text = String(snap.text == null ? '' : snap.text).trim();
  if (!text) return;
  const course = String(snap.course == null ? '' : snap.course).trim();
  if (!course) { renderPhraseNoCourseHint(); return; }
  if (snap.standard != null && normPhrase(snap.standard) === normPhrase(text)) return;
  if (declinedPhraseKeys[phraseKey(snap)]) return;
  let items;
  try {
    items = await api('/api/course-phrases?course_name=' + encodeURIComponent(course) +
      '&kind=content');
  } catch (e) {
    return; // 读不到已有常用语就不打扰
  }
  if (seq !== phrasePromptSeq) return;
  const exists = (items || []).some(function (p) { return normPhrase(p.text) === normPhrase(text); });
  if (exists) return;
  renderPhrasePrompt(snap);
}

function prefillFromSchedule() {
  const q = new URLSearchParams(window.location.search);
  if (q.get('from') !== 'schedule') return;
  state.scheduleId = q.get('schedule_id') || null;
  state.scheduleInstitutionName = q.get('institution_name') || null;
  if (q.get('date')) document.getElementById('sr-date').value = q.get('date');
  if (q.get('student_id')) setFormStudent(q.get('student_id'));
  if (q.get('course_name')) document.getElementById('sr-course').value = q.get('course_name');
  updateInstitutionPreview();
  refreshPhrases();
}

function resetRecordForm() {
  hidePhraseHint();
  state.editingId = null;
  state.selectedCourse = null;
  state.scheduleId = null;
  state.scheduleInstitutionName = null;
  document.getElementById('record-form').reset();
  document.getElementById('sr-date').value = fmtDate(new Date());
  document.getElementById('record-form-title').textContent = '新增学习记录';
  document.getElementById('sr-save').textContent = '保存记录';
  document.getElementById('cancel-edit').style.display = 'none';
  hideSuggest();
  clearFormPhotos();
  document.getElementById('phrase-content').innerHTML = '';
  document.getElementById('phrase-homework').innerHTML = '';
  updateInstitutionPreview();
  if (state.studentCombos) {
    state.studentCombos.form.hide();
    state.studentCombos.filter.hide();
  }
}

function weekUrls() {
  const start = fmtDate(state.weekStart);
  const end = fmtDate(addDays(state.weekStart, 6));
  const sid = document.getElementById('filter-student').value;
  const qs = 'start=' + start + '&end=' + end + (sid ? '&student_id=' + sid : '');
  return { qs: qs, start: start, end: end };
}

// 月区间：整月 1 号 ~ 月末（月视图不复用 weekStart，避免翻周把月区间打乱）
function monthRange() {
  const d = state.monthStart || new Date();
  const start = fmtDate(new Date(d.getFullYear(), d.getMonth(), 1));
  const end = fmtDate(new Date(d.getFullYear(), d.getMonth() + 1, 0));
  return { start: start, end: end };
}

function addMonths(d, n) {
  return new Date(d.getFullYear(), d.getMonth() + n, 1);
}

function weekdayCn(s) {
  const d = parseDate(s);
  return '周' + ['日', '一', '二', '三', '四', '五', '六'][d.getDay()];
}

// 内容归一化：trim + 连续空白压成一个空格，用来判断「记录内容是否与课程标准不同」。
// 不忽略大小写与标点——那属于内容本身的差异，用户可能真的改了。
function normContent(s) {
  return String(s == null ? '' : s).replace(/\s+/g, ' ').trim();
}

function courseByName(name) {
  return (state.courses || []).filter(function (c) { return c.name === name; })[0] || null;
}

// 采纳/撤销后同步内存里的课程，避免重新拉全量列表；列表里其它引用（标准内容提示）也跟着新。
function applyCourseContent(res) {
  const hit = (state.courses || []).filter(function (c) { return c.id === res.id; })[0];
  if (!hit) return;
  hit.content = res.content;
  hit.content_prev = res.content_prev;
  hit.content_updated_at = res.content_updated_at;
}

// 记录卡上的沉淀按钮：内容与课程标准不同 → 「设为课程标准」；
// 内容就是当前标准且留有一版可撤销 → 「已设为标准 · 可撤销」；其余不渲染。
function adoptButtonHtml(r) {
  if (!r.content || !r.content.trim()) return '';
  const course = courseByName(r.course_name);
  if (!course) return '';
  if (normContent(r.content) !== normContent(course.content)) {
    return '<button data-rec-adopt="' + r.id + '">设为课程标准</button>';
  }
  if (course.content_prev !== null && course.content_prev !== undefined) {
    return '<button data-rec-revert="' + r.id + '">已设为标准 · 可撤销</button>';
  }
  return '';
}

async function renderRecords() {
  const monthMode = state.view === 'month';
  const u = monthMode ? monthRange() : weekUrls();
  document.getElementById('week-label').textContent = u.start + ' ~ ' + u.end;

  // 导航按钮在月视图下改语义（上一月/本月/下一月），否则同两个按钮两种含义会误导
  document.getElementById('prev-week').textContent = monthMode ? '上一月' : '上一周';
  document.getElementById('this-week').textContent = monthMode ? '本月' : '本周';
  document.getElementById('next-week').textContent = monthMode ? '下一月' : '下一周';

  const sid = document.getElementById('filter-student').value;
  const rangeQs = 'start=' + u.start + '&end=' + u.end + (sid ? '&student_id=' + sid : '');
  document.getElementById('export-csv').href = '/api/study-records/export.csv?' + rangeQs;

  // 机构筛选只有「按月」认：按日期/按班课的接口没有机构维度，灰掉而不是假装能筛
  const instSel = document.getElementById('filter-institution');
  if (instSel) {
    instSel.disabled = !monthMode;
    instSel.title = monthMode ? '' : '机构筛选只在「按月」视图生效';
  }

  const png = document.getElementById('export-link');
  const htmlBtn = document.getElementById('export-html');
  if (monthMode) {
    // 长图与链接 HTML 是「周版式」渲染，整月导会撑爆版面，这里明确禁用而不是导出半成品
    png.setAttribute('href', '#');
    png.classList.add('disabled');
    png.title = '月视图暂不支持长图，请切回按周';
    htmlBtn.disabled = true;
    htmlBtn.title = '月视图暂不支持导出链接 HTML，请切回按周';
  } else {
    png.classList.remove('disabled');
    png.title = '';
    png.href = '/api/study-records/export.png?' + u.qs;
    htmlBtn.disabled = false;
    htmlBtn.title = '';
  }

  if (monthMode) return renderMonthView(u);
  if (state.view === 'class') return renderClassView(u);
  const records = await api('/api/study-records?' + u.qs);
  state.records = records;
  const box = document.getElementById('record-list');
  if (!records.length) {
    box.innerHTML = '<div class="hint">本周暂无学习记录。</div>';
    return;
  }
  box.innerHTML = records.map(function (r) {
    return '<div class="record-card" data-rec-id="' + r.id + '">' +
      '<div class="rc-head">' +
      '<strong>' + escapeHtml(r.course_name || '（未命名课程）') + '</strong>' +
      '<span class="rc-meta">' + escapeHtml(r.date) +
      (r.student_name ? ' · ' + escapeHtml(r.student_name) : '') +
      ' · 机构：' + escapeHtml(r.institution_name || '—') + '</span>' +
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
      adoptButtonHtml(r) +
      '</div></div>';
  }).join('');

  Array.prototype.forEach.call(box.querySelectorAll('[data-rec-edit]'), function (b) {
    b.addEventListener('click', function () {
      beginEdit(Number(b.getAttribute('data-rec-edit')));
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

  // 记录内容 → 课程标准：覆盖前弹确认，绝不自动覆盖
  Array.prototype.forEach.call(box.querySelectorAll('[data-rec-adopt]'), function (b) {
    b.addEventListener('click', async function () {
      const id = Number(b.getAttribute('data-rec-adopt'));
      const r = (state.records || []).filter(function (x) { return x.id === id; })[0];
      if (!r) return;
      const course = courseByName(r.course_name);
      if (!course) return;
      if (!window.confirm('将用这段内容覆盖《' + course.name +
        '》的标准内容，覆盖后可在课程目录撤销一次。')) return;
      try {
        const res = await api('/api/courses/' + course.id + '/adopt', {
          method: 'POST', headers: JSON_HEADERS,
          body: JSON.stringify({ content: r.content })
        });
        applyCourseContent(res);
        showOk('已用这条记录覆盖《' + res.name + '》的标准内容');
        await renderRecords();
      } catch (err) { showError(err); }
    });
  });

  // 撤销这次覆盖：回到上一版标准内容（只留一版，撤销后 content_prev 清空）
  Array.prototype.forEach.call(box.querySelectorAll('[data-rec-revert]'), function (b) {
    b.addEventListener('click', async function () {
      const id = Number(b.getAttribute('data-rec-revert'));
      const r = (state.records || []).filter(function (x) { return x.id === id; })[0];
      if (!r) return;
      const course = courseByName(r.course_name);
      if (!course) return;
      try {
        const res = await api('/api/courses/' + course.id + '/revert', { method: 'POST' });
        applyCourseContent(res);
        showOk('已撤销，《' + res.name + '》的标准内容回到上一版');
        await renderRecords();
      } catch (err) { showError(err); }
    });
  });
}

// ---------- 按班课视图：一节课一行，展开看每个人作业状态 ----------
// 数据来自 /api/class-sessions（成员已带出 record_id/homework_status）。这是「按课次聚合」
// 视角，与按日期视图互斥——同一批记录，两种切法，不额外落库。
async function renderClassView(u) {
  const box = document.getElementById('record-list');
  // 只按日期区间取课次；学生筛选在前端做（接口按课次返回，不认 student_id）
  const sessionsAll = await api('/api/class-sessions?start=' + u.start + '&end=' + u.end);
  const sid = document.getElementById('filter-student').value;
  const sessions = sid
    ? sessionsAll.filter(function (s) {
        return (s.students || []).some(function (m) { return String(m.student_id) === sid; });
      })
    : sessionsAll;
  state.classSessions = sessions;
  if (!sessions.length) {
    box.innerHTML = '<div class="hint">本周暂无班课（班课在「班课与计费」页排）。</div>';
    return;
  }
  box.innerHTML = sessions.map(function (s) {
    const members = (s.students || []).map(function (m) {
      const name = escapeHtml(m.student_name || '（未知学生）');
      if (m.status === '请假' || m.status === '取消') {
        return '<div class="sc-member absent"><span class="nm">' + name + '</span>' +
          '<span class="badge hw-none">' + escapeHtml(m.status) + '</span>' +
          '<span class="no-rec">未到场，不计人头</span></div>';
      }
      if (m.record_id) {
        return '<div class="sc-member"><span class="nm">' + name + '</span>' +
          '<select data-rec-status="' + m.record_id + '">' +
          HW_STATUSES.map(function (st) {
            return '<option value="' + st + '"' +
              (st === m.homework_status ? ' selected' : '') + '>' + st + '</option>';
          }).join('') + '</select>' +
          '<span class="badge ' + statusClass(m.homework_status) + '">' +
          escapeHtml(m.homework_status || '') + '</span></div>';
      }
      return '<div class="sc-member"><span class="nm">' + name + '</span>' +
        '<span class="no-rec">尚未写学习记录</span></div>';
    }).join('') || '<div class="hint">该课次无学生</div>';

    return '<div class="session-card" data-session-id="' + s.id + '">' +
      '<div class="sc-head">' +
      '<strong>' + escapeHtml(s.course_name || '（未命名课程）') + '</strong>' +
      '<span class="rc-meta">' + escapeHtml(s.date) +
      ' · 机构：' + escapeHtml(s.institution_name || '—') +
      ' · ' + (s.head_count || 0) + ' 人到场</span>' +
      '<span class="grow"></span>' +
      '<button data-sess-write="' + s.id + '">写学习记录</button>' +
      '</div>' +
      '<div class="sc-members">' + members + '</div>' +
      '<div class="sc-write" data-write-for="' + s.id + '" hidden>' +
      '<textarea data-write-content placeholder="课程内容（全班一致，写一次）"></textarea>' +
      '<textarea data-write-homework placeholder="统一作业（可留空，写完后逐人改）"></textarea>' +
      '<div class="row"><button class="primary" data-sess-save="' + s.id + '">写入到场学生</button></div>' +
      '</div>' +
      '</div>';
  }).join('');

  // 展开/收起写记录区
  Array.prototype.forEach.call(box.querySelectorAll('[data-sess-write]'), function (b) {
    b.addEventListener('click', function () {
      const sid = b.getAttribute('data-sess-write');
      const panel = box.querySelector('[data-write-for="' + sid + '"]');
      if (panel) panel.hidden = !panel.hidden;
    });
  });

  // 提交：内容写一次，后端按到场学生拆条
  Array.prototype.forEach.call(box.querySelectorAll('[data-sess-save]'), function (b) {
    b.addEventListener('click', async function () {
      const sid = b.getAttribute('data-sess-save');
      const panel = box.querySelector('[data-write-for="' + sid + '"]');
      const content = panel.querySelector('[data-write-content]').value.trim();
      const homework = panel.querySelector('[data-write-homework]').value;
      if (!content) { showError(new Error('课程内容必填（全班一致，写一次）')); return; }
      try {
        const res = await api('/api/class-sessions/' + sid + '/study-records', {
          method: 'POST', headers: JSON_HEADERS,
          body: JSON.stringify({ content: content, homework: homework })
        });
        let msg = '已为 ' + res.created_count + ' 名学生写入学习记录';
        if (res.skipped && res.skipped.length) {
          msg += '，跳过 ' + res.skipped.length + ' 名已写过的学生';
        }
        showOk(msg);
        await renderRecords();
      } catch (err) { showError(err); }
    });
  });

  // 就地改某人作业状态（有记录才可改）
  Array.prototype.forEach.call(box.querySelectorAll('select[data-rec-status]'), function (sel) {
    sel.addEventListener('change', async function () {
      const rid = sel.getAttribute('data-rec-status');
      try {
        await api('/api/study-records/' + rid, {
          method: 'PUT', headers: JSON_HEADERS,
          body: JSON.stringify({ homework_status: sel.value })
        });
        showOk('作业状态已更新');
        await renderRecords();
      } catch (err) { showError(err); }
    });
  });
}

// ---------- 按月视图：整月课表，1v1 与班课合并成一份账 ----------
// 数据来自 /api/month-overview：两张表取并集，逐课次给出课时/到场/记录覆盖/
// 作业分布/按当前费率回算的工资。这里只负责渲染与筛选，不再二次统计。
async function renderMonthView(u) {
  const box = document.getElementById('record-list');
  const inst = document.getElementById('filter-institution').value;
  const stu = document.getElementById('filter-student').value;
  let qs = 'start=' + u.start + '&end=' + u.end;
  if (inst) qs += '&institution_id=' + inst;
  if (stu) qs += '&student_id=' + stu;
  const data = await api('/api/month-overview?' + qs);
  state.overview = data;
  const s = data.summary;

  if (!s.sessions) {
    box.innerHTML = '<div class="hint">这个月还没有课次（1v1 在排课页排，班课在「班课与计费」页排）。</div>';
    return;
  }

  const pct = s.record_expected
    ? Math.round(s.record_written / s.record_expected * 100) + '%'
    : '无已完成课次';
  const hw = s.hw || {};
  const kpis = [
    ['课次', s.sessions, '班课 ' + s.class_count + ' · 1v1 ' + s.one_count],
    ['完成课时', s.hours_done, '含计划共 ' + s.hours_all],
    ['到场人次', s.attended_person_times, '请假/取消 ' + s.absent_person_times],
    ['记录覆盖', s.record_written + '/' + s.record_expected, pct],
    ['课次工资', '¥' + s.salary_done, '按当前费率回算'],
    ['待跟进作业', (hw['今日布置'] || 0) + (hw['没有写'] || 0) + (hw['未写'] || 0),
      '今日布置 ' + (hw['今日布置'] || 0) + ' · 没写 ' + (hw['没有写'] || 0) + ' · 无记录 ' + (hw['未写'] || 0)]
  ];
  let html = '<div class="mo-summary">' + kpis.map(function (k) {
    return '<div class="mo-kpi"><div class="k">' + k[0] + '</div>' +
      '<div class="v">' + escapeHtml(String(k[1])) + '</div>' +
      '<div class="s">' + escapeHtml(k[2]) + '</div></div>';
  }).join('') + '</div>';

  const warns = [];
  if (s.missing_records.length) {
    warns.push(s.missing_records.length + ' 节课已上完但没写学习记录：' +
      s.missing_records.slice(0, 3).map(function (x) {
        return x.date + ' ' + (x.course_name || '未命名');
      }).join('、') + (s.missing_records.length > 3 ? ' 等' : ''));
  }
  if (s.pending_past.length) {
    warns.push(s.pending_past.length + ' 节课仍是「计划」但日期已过：' +
      s.pending_past.slice(0, 3).map(function (x) {
        return x.date + ' ' + (x.course_name || '未命名');
      }).join('、') + (s.pending_past.length > 3 ? ' 等' : ''));
  }
  if (s.fee_missing) {
    warns.push(s.fee_missing + ' 节课没配费率，工资按 0 计——去「班课与计费」补规则');
  }
  if (s.fee_mode_warning) {
    warns.push(s.fee_mode_warning + ' 节班课命中了「按小时」费率，人头没进计算，工资会偏低');
  }
  if (warns.length) {
    html += '<div class="mo-warn"><strong>需要你看一眼</strong><ul>' +
      warns.map(function (w) { return '<li>' + escapeHtml(w) + '</li>'; }).join('') +
      '</ul></div>';
  }

  // 按天分组
  const byDate = {};
  data.items.forEach(function (i) {
    (byDate[i.date] = byDate[i.date] || []).push(i);
  });
  Object.keys(byDate).sort().forEach(function (d) {
    html += '<div class="mo-day"><div class="mo-day-head">' + escapeHtml(d) +
      ' ' + weekdayCn(d) + '<span class="bar"></span></div>' +
      byDate[d].map(monthCardHtml).join('') + '</div>';
  });

  box.innerHTML = html;

  // 就地改某人作业状态（与按班课视图同一接口）
  Array.prototype.forEach.call(box.querySelectorAll('select[data-rec-status]'), function (sel) {
    sel.addEventListener('change', async function () {
      try {
        await api('/api/study-records/' + sel.getAttribute('data-rec-status'), {
          method: 'PUT', headers: JSON_HEADERS,
          body: JSON.stringify({ homework_status: sel.value })
        });
        showOk('作业状态已更新');
        await renderRecords();
      } catch (err) { showError(err); }
    });
  });
}

function monthCardHtml(i) {
  const isClass = i.kind === 'class';
  const cardCls = i.status === '计划' ? ' is-plan' : (i.status === '取消' ? ' is-cancel' : '');
  const members = (i.members || []).map(function (m) {
    const name = escapeHtml(m.student_name || '（未知学生）');
    if (m.status === '请假' || m.status === '取消') {
      return '<span class="mo-m absent">' + name + ' · ' + escapeHtml(m.status) + '</span>';
    }
    if (m.record_id) {
      return '<span class="mo-m">' + name + ' · ' +
        '<select data-rec-status="' + m.record_id + '">' +
        HW_STATUSES.map(function (st) {
          return '<option value="' + st + '"' +
            (st === m.homework_status ? ' selected' : '') + '>' + st + '</option>';
        }).join('') + '</select></span>';
    }
    return '<span class="mo-m">' + name + ' · 未写记录</span>';
  }).join('') || '<span class="mo-m">无学生</span>';

  const meta = [
    escapeHtml(i.institution_name || '—'),
    isClass && i.class_name ? escapeHtml(i.class_name) : '',
    i.hours ? i.hours + ' 课时' : '',
    i.start_time ? escapeHtml(i.start_time) + (i.end_time ? '~' + escapeHtml(i.end_time) : '') : '',
    i.status === '完成' ? (i.head_count || 0) + ' 人到场' : i.status
  ].filter(Boolean).join(' · ');

  const fee = i.fee || {};
  const isDone = i.status === '完成';
  let foot;
  if (isDone) {
    let feeTxt;
    if (!fee.configured) {
      feeTxt = '<span class="bad">未配费率</span>';
    } else {
      feeTxt = '<span class="money">¥' + fee.amount + '</span> ' +
        '<span>' + escapeHtml(fee.formula || '') + '</span>';
    }
    const warn = fee.warning ? '<span class="miss">⚠ ' + escapeHtml(fee.warning) + '</span>' : '';
    const miss = i.record_written === 0 ? '<span class="miss">没写学习记录</span>' : '';
    foot = '<span>记录 ' + (i.record_written || 0) + '/' + (i.record_total || 0) + '</span>' +
      feeTxt + warn + miss;
  } else {
    // 计划/请假/取消 的课没上，不显示金额——否则「还没上的课已经挣了 600」会误导
    foot = '<span class="miss">' + escapeHtml(i.status) + ' · 不计工资与记录覆盖</span>';
  }

  return '<div class="mo-card' + cardCls + '">' +
    '<div class="mo-head">' +
    '<span class="mo-kind' + (isClass ? ' cls' : '') + '">' + (isClass ? '班课' : '1v1') + '</span>' +
    '<strong>' + escapeHtml(i.course_name || '（未命名课程）') + '</strong>' +
    '<span class="mo-meta">' + meta + '</span>' +
    '</div>' +
    '<div class="mo-members">' + members + '</div>' +
    '<div class="mo-foot">' + foot + '</div></div>';
}


// 把当前周列表里的某条记录回填到表单（编辑态）。找不到返回 false，不抛错。
function beginEdit(id) {
  const r = (state.records || []).filter(function (x) { return x.id === id; })[0];
  if (!r) return false;
  state.editingId = id;
  // 编辑沿用这条记录自己的排课关联；不沿用页面上残留的其它排课 id
  state.scheduleId = r.schedule_id == null ? null : r.schedule_id;
  state.scheduleInstitutionName = r.institution_name || null;
  document.getElementById('sr-date').value = r.date;
  setFormStudent(r.student_id);
  document.getElementById('sr-course').value = r.course_name || '';
  document.getElementById('sr-content').value = r.content || '';
  document.getElementById('sr-homework').value = r.homework || '';
  document.getElementById('sr-status').value = HW_STATUSES.indexOf(r.homework_status) >= 0
    ? r.homework_status : HW_STATUSES[0];
  clearFormPhotos();
  state.formPhotos = (r.photos || []).map(function (p) {
    return { id: p.id, url: p.url };
  });
  renderFormPhotos();
  refreshPhrases();
  document.getElementById('record-form-title').textContent = '编辑学习记录 #' + id;
  document.getElementById('sr-save').textContent = '保存修改';
  document.getElementById('cancel-edit').style.display = '';
  document.getElementById('sr-course').scrollIntoView({ behavior: 'smooth', block: 'center' });
  clearMessages();
  return true;
}

// 排课卡「已记过 · 查看」带 record_id 过来：定位到那条记录并高亮。
// 不在当前周就先翻到它所在的那一周；找不到（或请求失败）静默结束，不报错。
async function focusRequestedRecord() {
  const id = new URLSearchParams(window.location.search).get('record_id');
  if (!id || !/^\d+$/.test(id)) return;
  let card = document.querySelector('.record-card[data-rec-id="' + id + '"]');
  if (!card) {
    try {
      const all = await api('/api/study-records');
      const hit = all.filter(function (r) { return String(r.id) === String(id); })[0];
      if (!hit) return;
      state.weekStart = mondayOf(parseDate(hit.date));
      await renderRecords();
      card = document.querySelector('.record-card[data-rec-id="' + id + '"]');
    } catch (e) {
      return;
    }
  }
  if (!card) return;
  card.classList.add('rc-flash');
  card.style.boxShadow = '0 0 0 3px #f59e0b';
  card.scrollIntoView({ behavior: 'smooth', block: 'center' });
  setTimeout(function () { card.style.boxShadow = ''; }, 4000);
}

// 打开某条记录的编辑态：当前周没有就翻到它所在周。返回是否成功。
async function openRecordEditor(id) {
  if (beginEdit(Number(id))) return true;
  try {
    const all = await api('/api/study-records');
    const hit = all.filter(function (r) { return String(r.id) === String(id); })[0];
    if (!hit) return false;
    state.weekStart = mondayOf(parseDate(hit.date));
    await renderRecords();
    return beginEdit(Number(id));
  } catch (e) {
    return false;
  }
}

function bindEvents() {
  initStudentCombos();

  // 换学生后「将保存的机构」跟着变（组合框选定时会向隐藏域派发 change）
  document.getElementById('sr-student').addEventListener('change', updateInstitutionPreview);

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
      const saved = await api(url, {
        method: state.editingId ? 'PUT' : 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify(payload)
      });
      let photoMsg = '';
      try {
        if (saved && saved.id) await uploadFormPhotos(saved.id);
      } catch (pe) {
        photoMsg = '，但照片上传失败：' + pe.message;
      }
      if (saved && saved.linked_lesson_completed) {
        showOk('记录已保存，排课 #' + saved.linked_lesson_completed + ' 已标记完成' + photoMsg);
      } else {
        showOk((state.editingId ? '记录已更新' : '记录已保存') + photoMsg);
      }
      // 下面的 resetRecordForm 会清空表单，提示要用的值先抓快照
      const phraseSnap = {
        course: payload.course_name,
        text: payload.content,
        standard: standardContentFor(payload.course_name)
      };
      resetRecordForm();
      await loadBase();
      await renderRecords();
      maybePromptPhrase(phraseSnap).catch(function () {});
    } catch (err) {
      // 这节课已被记过（例如另一个标签页抢先保存）：切到那条记录的编辑态，
      // 而不是只弹一行错误让用户自己找。
      if (err && err.status === 409 && err.data && err.data.existing_id != null) {
        const existing = err.data.existing_id;
        const opened = await openRecordEditor(existing);
        showError(new Error('这节课已有学习记录（#' + existing + '）' +
          (opened ? '，已切到那条记录的编辑态' : '，请到列表里查看')));
        return;
      }
      showError(err);
    }
  });

  document.getElementById('cancel-edit').addEventListener('click', function () {
    resetRecordForm();
    clearMessages();
  });

  document.getElementById('prev-week').addEventListener('click', async function () {
    if (state.view === 'month') state.monthStart = addMonths(state.monthStart || new Date(), -1);
    else state.weekStart = addDays(state.weekStart, -7);
    try { await renderRecords(); } catch (e) { showError(e); }
  });
  document.getElementById('next-week').addEventListener('click', async function () {
    if (state.view === 'month') state.monthStart = addMonths(state.monthStart || new Date(), 1);
    else state.weekStart = addDays(state.weekStart, 7);
    try { await renderRecords(); } catch (e) { showError(e); }
  });
  document.getElementById('this-week').addEventListener('click', async function () {
    if (state.view === 'month') {
      const now = new Date();
      state.monthStart = new Date(now.getFullYear(), now.getMonth(), 1);
    } else {
      state.weekStart = mondayOf(new Date());
    }
    try { await renderRecords(); } catch (e) { showError(e); }
  });
  document.getElementById('filter-student').addEventListener('change', function () {
    renderRecords().catch(showError);
  });
  const instFilter = document.getElementById('filter-institution');
  if (instFilter) {
    instFilter.addEventListener('change', function () {
      renderRecords().catch(showError);
    });
  }

  // 视图切换：按日期（一记录一行）/ 按班课（一节课一行，展开看每人作业）
  const viewTabs = document.getElementById('view-tabs');
  if (viewTabs) {
    viewTabs.addEventListener('click', function (e) {
      const btn = e.target.closest('.view-tab');
      if (!btn) return;
      const v = btn.getAttribute('data-view');
      if (v === state.view) return;
      state.view = v;
      Array.prototype.forEach.call(viewTabs.querySelectorAll('.view-tab'), function (b) {
        b.classList.toggle('active', b === btn);
      });
      const hint = document.getElementById('view-hint');
      if (hint) {
        if (v === 'class') hint.textContent = '按班课：一节课一行，展开看每个人作业状态';
        else if (v === 'month') hint.textContent = '按月：整月课表（1v1 + 班课），到场/记录覆盖/工资，可按机构/学生筛';
        else hint.textContent = '';
      }
      clearMessages();
      renderRecords().catch(showError);
    });
  }

  // 讲义照片：先暂存本地预览，保存记录拿到 id 后再逐张上传
  document.getElementById('sr-photo-file').addEventListener('change', function (e) {
    Array.prototype.forEach.call(e.target.files, function (f) {
      if (!f.type || f.type.indexOf('image/') !== 0) return;
      state.formPhotos.push({ url: URL.createObjectURL(f), file: f });
    });
    e.target.value = '';
    renderFormPhotos();
  });
  document.getElementById('sr-photo-preview').addEventListener('click', async function (e) {
    const b = e.target.closest('[data-photo-remove]');
    if (!b) return;
    const i = Number(b.getAttribute('data-photo-remove'));
    const p = state.formPhotos[i];
    if (!p) return;
    try {
      if (p.id) await api('/api/study-photos/' + p.id, { method: 'DELETE' });
      if (p.url && p.url.indexOf('blob:') === 0) URL.revokeObjectURL(p.url);
      state.formPhotos.splice(i, 1);
      renderFormPhotos();
    } catch (err) { showError(err); }
  });

  // 常用语：添加 / 点选填入 / 删除
  Array.prototype.forEach.call(document.querySelectorAll('[data-phrase-kind]'), function (btn) {
    btn.addEventListener('click', async function () {
      const kind = btn.getAttribute('data-phrase-kind');
      const course = document.getElementById('sr-course').value.trim();
      const text = phraseText(kind).trim();
      if (!course || !text) {
        showError(new Error('请先选好课程并填写' +
          (kind === 'content' ? '课程内容' : '作业内容')));
        return;
      }
      try {
        await api('/api/course-phrases', {
          method: 'POST', headers: JSON_HEADERS,
          body: JSON.stringify({ course_name: course, kind: kind, text: text })
        });
        showOk('已添加为常用语');
        refreshPhrases();
      } catch (err) { showError(err); }
    });
  });
  ['content', 'homework'].forEach(function (kind) {
    const box = document.getElementById('phrase-' + kind);
    box.addEventListener('click', async function (e) {
      const pickBtn = e.target.closest('[data-phrase-pick]');
      const delBtn = e.target.closest('[data-phrase-del]');
      if (!pickBtn && !delBtn) return;
      const pid = pickBtn ? pickBtn.getAttribute('data-phrase-pick')
                          : delBtn.getAttribute('data-phrase-del');
      try {
        if (pickBtn) {
          const items = await api('/api/course-phrases?course_name=' +
            encodeURIComponent(document.getElementById('sr-course').value.trim()) +
            '&kind=' + encodeURIComponent(kind));
          const hit = items.filter(function (x) { return String(x.id) === String(pid); })[0];
          if (!hit) return;
          document.getElementById(kind === 'content' ? 'sr-content' : 'sr-homework').value = hit.text;
          await api('/api/course-phrases/' + pid + '/use', { method: 'POST' });
        } else {
          if (!window.confirm('删除这条常用语？')) return;
          await api('/api/course-phrases/' + pid, { method: 'DELETE' });
        }
        refreshPhrases();
      } catch (err) { showError(err); }
    });
  });

  document.getElementById('export-html').addEventListener('click', async function () {
    const u = weekUrls();
    try {
      const info = await api('/api/study-records/export.html?' + u.qs);
      const a = document.getElementById('export-html-link');
      a.href = info.url;
      a.download = info.filename;
      a.textContent = '打开本周 HTML（' + info.filename + '）';
      a.style.display = '';
      showOk('已生成本周 HTML 链接，可打开或下载');
    } catch (err) { showError(err); }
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
    await focusRequestedRecord();
    focusRecordFormIfAsked();
  } catch (err) { showError(err); }
}

// 首页「去记一条学习记录」带 #record-card 跳过来：滚到表单并聚焦，别只落到页面顶部
function focusRecordFormIfAsked() {
  if (window.location.hash !== '#record-card') return;
  const card = document.getElementById('record-card');
  if (!card) return;
  card.scrollIntoView({ behavior: 'smooth', block: 'start' });
  const target = document.getElementById('sr-course') || document.getElementById('sr-date');
  if (target) target.focus({ preventScroll: true });
}

init();
