'use strict';

function escapeHtml(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}

function statusClass(s) {
  if (s === '计划') return 'st-plan';
  if (s === '完成') return 'st-done';
  if (s === '请假') return 'st-leave';
  return 'st-cancel';
}

function hwClass(s) {
  if (s === '全部完成') return 'hw-done';
  if (s === '部分完成') return 'hw-partial';
  return 'hw-none';
}

function lessonRow(x) {
  const when = escapeHtml(x.date) + (x.start_time && x.end_time
    ? ' ' + escapeHtml(x.start_time) + '-' + escapeHtml(x.end_time) : '');
  return '<div class="row">' +
    '<span class="main">' + escapeHtml(x.course_name || '（未命名课程）') + '</span>' +
    '<span class="badge ' + statusClass(x.status) + '">' + escapeHtml(x.status) + '</span>' +
    '<span class="grow"></span>' +
    '<span class="meta">' + when + ' · ' + x.hours + 'h' +
    (x.institution_name ? ' · ' + escapeHtml(x.institution_name) : '') + '</span>' +
    '</div>';
}

function recordRow(r) {
  return '<div class="row">' +
    '<span class="main">' + escapeHtml(r.course_name || '（未命名课程）') + '</span>' +
    '<span class="badge ' + hwClass(r.homework_status) + '">' + escapeHtml(r.homework_status) + '</span>' +
    '<span class="grow"></span>' +
    '<span class="meta">' + escapeHtml(r.date) +
    (r.linked_via_schedule ? ' · 由排课关联' : '') +
    (r.homework ? ' · ' + escapeHtml(r.homework) : '') + '</span>' +
    '</div>';
}

const PAGE = 20;
const state = { sid: null, lessonOffset: 0, recordOffset: 0 };

function moreBlock(kind, shown, total, hasMore) {
  if (!total) return '';
  return '<div class="list-count" id="' + kind + '-count">共 ' + total +
    ' 条，已显示 ' + shown + ' 条</div>' +
    (hasMore ? '<button class="more-btn" data-more="' + kind + '">加载更多</button>' : '');
}

function renderProfile(d) {
  const s = d.student;
  const st = d.stats;
  const hw = st.homework_counts;
  document.getElementById('student-name-label').textContent =
    s.type + (s.institution_name ? ' · ' + s.institution_name : '') +
    (s.remark ? ' · ' + s.remark : '');
  let html = '';

  // 学员画像：年级/学校/性别/分数，空值显示「—」而不是留白，避免以为没保存
  const hasScore = s.score != null && s.score !== '';
  const profile = [
    ['年级', s.grade || '—'],
    ['学校', s.school || '—'],
    ['性别', (s.gender && s.gender !== '未填写') ? s.gender : '—'],
    ['分数', hasScore ? s.score + ' 分' : '—'],
  ];
  html += '<section class="card"><div class="section-head"><h2>学员信息</h2>' +
    '<span class="hint">' + escapeHtml(s.type) +
    (s.institution_name ? ' · ' + escapeHtml(s.institution_name) : '') +
    (s.remark ? ' · ' + escapeHtml(s.remark) : '') + '</span>' +
    '<a class="btn-link" href="/schedule.html">去排课页改资料</a></div>' +
    '<div class="metrics">' + profile.map(function (p) {
      return '<div class="metric"><span>' + p[0] + '</span><strong>' +
        escapeHtml(p[1]) + '</strong></div>';
    }).join('') + '</div></section>';

  html += '<section class="card"><div class="section-head"><h2>学习概览</h2>' +
    '<a class="btn-link" href="/study.html?student_id=' + s.id +
    '#record-card">补记一笔学习记录</a></div>' +
    '<div class="metrics">' +
    '<div class="metric"><span>排课总数</span><strong>' + st.lessons + '</strong></div>' +
    '<div class="metric"><span>完成课时</span><strong>' + st.completed_hours + ' h</strong></div>' +
    '<div class="metric"><span>作业全部完成</span><strong>' + hw['全部完成'] + '</strong></div>' +
    '<div class="metric"><span>作业未交</span><strong>' + hw['没有写'] + '</strong></div>' +
    '</div></section>';

  if (d.self_recruit) {
    const sr = d.self_recruit;
    const cls = sr.warning_level === 'danger' ? 'lv-danger' : 'lv-warn';
    html += '<section class="card"><div class="section-head"><h2>自招剩余课时</h2>' +
      '<span class="badge ' + cls + '">' +
      (sr.warning_level === 'danger' ? '已用尽/透支' : sr.warning_level === 'warn' ? '课时不足' : '正常') +
      '</span></div><div class="metrics">' +
      '<div class="metric"><span>累计报课</span><strong>' + sr.total_enrolled + ' 次</strong></div>' +
      '<div class="metric"><span>已完成</span><strong>' + sr.completed_count + ' 次</strong></div>' +
      '<div class="metric"><span>剩余课时</span><strong>' + sr.remaining + ' 次</strong></div>' +
      '<div class="metric"><span>待销课费</span><strong>¥' + sr.pending_fee + '</strong></div>' +
      '</div><p class="hint">剩余课时 = 累计报课次数 − 已完成课次数；口径与自招销课页一致。</p></section>';
  }

  html += '<section class="card"><div class="section-head"><h2>排课记录</h2>' +
    '<span class="hint">按日期倒序</span></div>' +
    (d.lessons.length
      ? '<div id="lesson-rows">' + d.lessons.map(lessonRow).join('') + '</div>'
      : '<div class="empty">暂无排课记录。</div>') +
    '<div id="lesson-foot">' + moreBlock('lesson', d.lessons.length,
      d.lesson_total, d.lesson_has_more) + '</div></section>';

  html += '<section class="card"><div class="section-head"><h2>学习记录与作业三态</h2>' +
    '<span class="hint">全部完成 ' + hw['全部完成'] + ' · 部分完成 ' + hw['部分完成'] +
    ' · 没有写 ' + hw['没有写'] + '</span></div>' +
    (d.records.length
      ? '<div id="record-rows">' + d.records.map(recordRow).join('') + '</div>'
      : '<div class="empty">暂无学习记录。</div>') +
    '<div id="record-foot">' + moreBlock('record', d.records.length,
      d.record_total, d.record_has_more) + '</div></section>';

  document.getElementById('profile-box').innerHTML = html;
}

async function loadProfile(sid) {
  const box = document.getElementById('profile-box');
  if (!sid) { box.innerHTML = ''; return; }
  state.sid = Number(sid);
  try {
    const res = await fetch('/api/students/' + state.sid + '/profile' +
      '?lesson_limit=' + PAGE + '&record_limit=' + PAGE);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
    state.lessonOffset = data.lessons.length;
    state.recordOffset = data.records.length;
    renderProfile(data);
  } catch (err) {
    document.getElementById('app-error').textContent = '加载学员档案失败：' + err.message;
  }
}

async function loadMore(kind) {
  const sid = state.sid;
  if (!sid) return;
  const isLesson = kind === 'lesson';
  const offset = isLesson ? state.lessonOffset : state.recordOffset;
  const qs = new URLSearchParams();
  qs.set(isLesson ? 'lesson_limit' : 'record_limit', String(PAGE));
  qs.set(isLesson ? 'lesson_offset' : 'record_offset', String(offset));
  try {
    const res = await fetch('/api/students/' + sid + '/profile?' + qs.toString());
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || ('HTTP ' + res.status));
    const rows = isLesson ? d.lessons : d.records;
    const box = document.getElementById(isLesson ? 'lesson-rows' : 'record-rows');
    if (box && rows.length) {
      box.insertAdjacentHTML('beforeend', rows.map(isLesson ? lessonRow : recordRow).join(''));
    }
    const shown = offset + rows.length;
    if (isLesson) state.lessonOffset = shown; else state.recordOffset = shown;
    const foot = document.getElementById(isLesson ? 'lesson-foot' : 'record-foot');
    if (foot) {
      foot.innerHTML = moreBlock(kind, shown,
        isLesson ? d.lesson_total : d.record_total,
        isLesson ? d.lesson_has_more : d.record_has_more);
    }
  } catch (err) {
    document.getElementById('app-error').textContent = '加载更多失败：' + err.message;
  }
}

async function init() {
  const sel = document.getElementById('student-select');
  // 明细「加载更多」用事件委托，避免每次重建按钮都要重新绑
  document.getElementById('profile-box').addEventListener('click', function (e) {
    const btn = e.target && e.target.closest ? e.target.closest('[data-more]') : null;
    if (btn) loadMore(btn.getAttribute('data-more'));
  });
  try {
    const res = await fetch('/api/students');
    const students = await res.json();
    if (!res.ok) throw new Error('HTTP ' + res.status);
    sel.innerHTML = students.length
      ? students.map(function (s) {
          return '<option value="' + s.id + '">' + escapeHtml(s.name) +
            '（' + escapeHtml(s.type) + '）</option>';
        }).join('')
      : '<option value="">（暂无学生）</option>';
    const wanted = new URLSearchParams(location.search).get('sid');
    if (wanted && students.some(function (s) { return String(s.id) === wanted; })) {
      sel.value = wanted;
    }
    sel.addEventListener('change', function () {
      document.getElementById('app-error').textContent = '';
      loadProfile(sel.value);
    });
    if (sel.value) await loadProfile(sel.value);
  } catch (err) {
    document.getElementById('app-error').textContent = '加载学生列表失败：' + err.message;
  }
}

init();
