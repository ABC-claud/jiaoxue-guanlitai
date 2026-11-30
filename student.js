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

// 学员档案是全站唯一的完整编辑面：不论学生从排课页还是自招页建立，都能在这里
// 保存全部适用字段。来源与自招课时费是自招专属，type=代课 时完全不渲染。
const CLASS_TYPES = ['1V1', '1V2', '1V3', '1V多'];
const SELF_RECRUIT_SOURCES = ['转介绍', '小红书', '抖音', '公众号', '广告'];

function canonicalClassType(v) {
  const s = String(v || '').trim();
  if (!s) return '';
  const hit = CLASS_TYPES.filter(function (x) { return x.toLowerCase() === s.toLowerCase(); })[0];
  return hit || s;
}

function selectHtml(id, values, labels, current) {
  return '<select id="' + id + '">' + values.map(function (v, i) {
    return '<option value="' + escapeHtml(v) + '"' +
      (String(current == null ? '' : current) === v ? ' selected' : '') + '>' +
      escapeHtml(labels ? labels[i] : v) + '</option>';
  }).join('') + '</select>';
}

function pfField(label, inner, full) {
  return '<label style="display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--muted)' +
    (full ? ';grid-column:1/-1' : '') + '">' + label + inner + '</label>';
}

const PF_GRID = 'display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px 14px';

function profileForm(s) {
  const isSelf = s.type === '自招';
  const gender = s.gender || '未填写';
  const foldNote = isSelf
    ? '学校/年级/班型/届/班主任/分数/好友状态/来源/课时费/跟进日期'
    : '学校/年级/班型/届/班主任/分数/好友状态';
  let foldFields =
    pfField('学校', '<input id="pf-school" maxlength="30" value="' + escapeHtml(s.school || '') + '">') +
    pfField('年级', '<input id="pf-grade" maxlength="10" value="' + escapeHtml(s.grade || '') + '">') +
    pfField('班型', selectHtml('pf-class-type', ['', '1V1', '1V2', '1V3', '1V多'],
      ['（不填）', '1V1', '1V2', '1V3', '1V多'], canonicalClassType(s.class_type))) +
    pfField('届', '<input id="pf-enroll-year" maxlength="10" value="' + escapeHtml(s.enroll_year || '') + '">') +
    pfField('班主任', '<input id="pf-homeroom" maxlength="30" value="' + escapeHtml(s.homeroom || '') + '">') +
    pfField('分数', '<input id="pf-score" type="number" step="0.5" value="' +
      (s.score == null ? '' : escapeHtml(s.score)) + '">') +
    pfField('好友状态', selectHtml('pf-friend', ['', '是', '否'], ['（不填）', '是', '否'],
      s.friend_status || ''));
  if (isSelf) {
    foldFields +=
      pfField('来源', selectHtml('pf-source', [''].concat(SELF_RECRUIT_SOURCES),
        ['（不填）'].concat(SELF_RECRUIT_SOURCES), s.source || '')) +
      pfField('自招课时费（元/次）', '<input id="pf-rate" type="number" min="0" step="0.01" value="' +
        (s.self_recruit_rate == null ? '' : escapeHtml(s.self_recruit_rate)) + '">') +
      // 续费跟进日期：只对自招学生渲染（代课学生不显示、不提交这两项）
      pfField('上次联系', '<input id="pf-last-contact" type="date" value="' +
        escapeHtml(s.last_contact_at || '') + '">') +
      pfField('下次提醒', '<input id="pf-next-remind" type="date" value="' +
        escapeHtml(s.next_remind_at || '') + '">');
  }
  return '<section class="card"><div class="section-head"><h2>编辑档案</h2>' +
    '<span class="hint">必填仅姓名；保存后立即生效</span></div>' +
    '<form id="pf-form">' +
    '<div style="' + PF_GRID + '">' +
    pfField('姓名 *', '<input id="pf-name" maxlength="30" required value="' +
      escapeHtml(s.name || '') + '">') +
    pfField('性别', selectHtml('pf-gender', ['未填写', '男', '女'], null, gender)) +
    pfField('备注', '<input id="pf-remark" maxlength="100" value="' + escapeHtml(s.remark || '') + '">', true) +
    '<details id="pf-fold" style="grid-column:1/-1">' +
    '<summary style="cursor:pointer;font-size:12px;color:var(--muted)">选填档案（' + foldNote +
    '）<span id="pf-filled" style="color:var(--accent);font-weight:600"></span></summary>' +
    '<div style="' + PF_GRID + ';padding-top:10px">' + foldFields + '</div>' +
    '</details>' +
    '</div>' +
    '<div style="display:flex;align-items:center;gap:10px;margin-top:12px">' +
    '<button type="submit" class="primary">保存档案</button>' +
    '<span id="pf-msg" class="hint" style="margin:0"></span></div>' +
    '</form></section>';
}

function bindProfileForm(s) {
  const form = document.getElementById('pf-form');
  if (!form) return;
  const fold = document.getElementById('pf-fold');
  const note = document.getElementById('pf-filled');
  const foldInputs = fold
    ? Array.prototype.slice.call(fold.querySelectorAll('input, select')) : [];
  function updateNote() {
    const n = foldInputs.filter(function (f) { return String(f.value).trim() !== ''; }).length;
    if (note) note.textContent = n > 0 ? ' · 已填 ' + n + ' 项' : '';
  }
  foldInputs.forEach(function (f) {
    f.addEventListener('input', updateNote);
    f.addEventListener('change', updateNote);
  });
  updateNote();

  form.addEventListener('submit', async function (e) {
    e.preventDefault();
    const msg = document.getElementById('pf-msg');
    function show(t, ok) { if (msg) { msg.textContent = t; msg.style.color = ok ? '#15803d' : '#dc2626'; } }
    const payload = {
      name: document.getElementById('pf-name').value.trim(),
      gender: document.getElementById('pf-gender').value,
      remark: document.getElementById('pf-remark').value.trim(),
      school: document.getElementById('pf-school').value.trim(),
      grade: document.getElementById('pf-grade').value.trim(),
      class_type: document.getElementById('pf-class-type').value,
      enroll_year: document.getElementById('pf-enroll-year').value.trim(),
      homeroom: document.getElementById('pf-homeroom').value.trim(),
      score: document.getElementById('pf-score').value.trim(),
      friend_status: document.getElementById('pf-friend').value
    };
    if (!payload.name) { show('姓名不能为空', false); return; }
    if (s.type === '自招') {
      payload.source = document.getElementById('pf-source').value;
      const raw = document.getElementById('pf-rate').value.trim();
      payload.self_recruit_rate = raw === '' ? null : Number(raw);
      if (raw !== '' && (!isFinite(payload.self_recruit_rate) || payload.self_recruit_rate < 0)) {
        show('自招课时费必须是非负数字', false);
        return;
      }
      // 空字符串 = 清空该日期；后端按 YYYY-MM-DD 或空处理，非法格式会 400。
      payload.last_contact_at = document.getElementById('pf-last-contact').value;
      payload.next_remind_at = document.getElementById('pf-next-remind').value;
    }
    const btn = form.querySelector('button[type="submit"]');
    if (btn) btn.disabled = true;
    try {
      const res = await fetch('/api/students/' + s.id, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data = await res.json().catch(function () { return {}; });
      if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
      await loadProfile(s.id);
      const fresh = document.getElementById('pf-msg');
      if (fresh) { fresh.textContent = '已保存'; fresh.style.color = '#15803d'; }
      const sel = document.getElementById('student-select');
      const opt = sel && sel.options[sel.selectedIndex];
      if (opt) opt.textContent = payload.name + '（' + s.type + '）';
    } catch (err) {
      show('保存失败：' + err.message, false);
      if (btn) btn.disabled = false;
    }
  });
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
  if (s.type === '自招') {
    profile.push(['来源', s.source || '—']);
    profile.push(['自招课时费', (s.self_recruit_rate == null || s.self_recruit_rate === '')
      ? '—' : '¥' + s.self_recruit_rate + '/次']);
    profile.push(['上次联系', s.last_contact_at || '从未联系']);
    profile.push(['下次提醒', s.next_remind_at || '—']);
  }
  html += '<section class="card"><div class="section-head"><h2>学员信息</h2>' +
    '<span class="hint">' + escapeHtml(s.type) +
    (s.institution_name ? ' · ' + escapeHtml(s.institution_name) : '') +
    (s.remark ? ' · ' + escapeHtml(s.remark) : '') + '</span></div>' +
    '<div class="metrics">' + profile.map(function (p) {
      return '<div class="metric"><span>' + p[0] + '</span><strong>' +
        escapeHtml(p[1]) + '</strong></div>';
    }).join('') + '</div></section>';

  html += profileForm(s);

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
  bindProfileForm(s);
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
