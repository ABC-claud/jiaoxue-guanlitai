/* 班课与计费：班级 + 班课课次 + 费率规则。
 * 口径：班课默认都来、只标请假（口径 Y）；到场 = 非请假/取消人数。
 */
'use strict';

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

async function api(url, opts) {
  opts = opts || {};
  const res = await fetch(url, {
    method: opts.method || 'GET',
    headers: opts.body ? { 'Content-Type': 'application/json' } : undefined,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data.error || ('请求失败 ' + res.status));
    err.data = data;
    throw err;
  }
  return data;
}

function showError(msg) {
  const el = $('#app-error');
  el.textContent = msg || '';
  if (msg) window.scrollTo({ top: 0, behavior: 'smooth' });
}

// ==================== 全局状态 ====================
const state = {
  institutions: [],
  students: [],
  groups: [],
  feeRules: [],
  sessions: [],
};

// ==================== 数据加载 ====================
async function loadAll() {
  try {
    const [insts, stus, groups, fees, sess] = await Promise.all([
      api('/api/institutions'),
      api('/api/students'),
      api('/api/class-groups'),
      api('/api/fee-rules?scope=institution'),
      api('/api/class-sessions'),
    ]);
    state.institutions = insts;
    state.students = stus;
    state.groups = groups;
    state.feeRules = fees;
    state.sessions = sess;
    renderAll();
  } catch (e) {
    showError(e.message);
  }
}

function instName(id) {
  const it = state.institutions.find((x) => x.id === id);
  return it ? it.name : ('机构#' + id);
}

function stuName(id) {
  const it = state.students.find((x) => x.id === id);
  return it ? it.name : ('学生#' + id);
}

// ==================== 渲染 ====================
function renderAll() {
  renderFeeRules();
  renderGroups();
  renderSessions();
  fillSelectors();
}

function fillSelectors() {
  const instOpts = state.institutions.map((i) =>
    '<option value="' + i.id + '">' + i.name + '</option>').join('');
  ['#fee-inst', '#group-inst', '#sess-inst'].forEach((sel) => {
    $(sel).innerHTML = instOpts;
  });
  const filter = $('#fee-inst-filter');
  filter.innerHTML = '<option value="">全部机构</option>' + instOpts;
  const stuOpts = state.students
    .filter((s) => s.type === '代课')
    .map((s) => '<option value="' + s.id + '">' + s.name + '</option>').join('');
  $('#fee-student').innerHTML = '<option value="">（不针对学生）</option>' + stuOpts;
}

// ---------- 费率规则 ----------
function feeModeLabel(m) {
  if (m === 'hourly') return '按小时';
  if (m === 'per_class') return '基础+人头';
  if (m === 'per_head') return '纯人头';
  return m;
}

function feeValueText(r) {
  if (r.fee_mode === 'hourly') return (r.hourly_rate != null ? r.hourly_rate : '—') + ' 元/时';
  if (r.fee_mode === 'per_class') return '基础' + (r.base_fee != null ? r.base_fee : '—') +
    ' + 每人' + (r.per_head_fee != null ? r.per_head_fee : '—');
  if (r.fee_mode === 'per_head') return (r.unit_fee != null ? r.unit_fee : '—') + ' 元/人';
  return '—';
}

function renderFeeRules() {
  const filter = $('#fee-inst-filter').value;
  const rows = state.feeRules.filter((r) => !filter || String(r.scope_id) === filter);
  const tbody = $('#fee-list');
  if (!rows.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="empty">暂无费率规则</td></tr>';
    return;
  }
  tbody.innerHTML = rows.map((r) => {
    const stu = r.student_id ? stuName(r.student_id) : '';
    const grade = r.grade || '';
    return '<tr>' +
      '<td>' + instName(r.scope_id) + '</td>' +
      '<td>' + (stu || '<span class="empty">默认</span>') + '</td>' +
      '<td>' + (grade || '<span class="empty">—</span>') + '</td>' +
      '<td>' + feeModeLabel(r.fee_mode) + '</td>' +
      '<td>' + feeValueText(r) + '</td>' +
      '<td><div class="acts">' +
        '<button data-act="fee-edit" data-id="' + r.id + '">改</button>' +
        '<button data-act="fee-del" data-id="' + r.id + '" class="danger">删</button>' +
      '</div></td>' +
    '</tr>';
  }).join('');
}

// ---------- 班级 ----------
function renderGroups() {
  const el = $('#group-list');
  if (!state.groups.length) {
    el.innerHTML = '<div class="empty">暂无班级，点「新建班级」创建</div>';
    return;
  }
  el.innerHTML = state.groups.map((g) => {
    return '<div class="item-row">' +
      '<span class="nm">' + g.name + '</span>' +
      '<span class="meta">' + instName(g.institution_id) + ' · ' +
        (g.member_count || 0) + ' 人</span>' +
      '<span class="grow"></span>' +
      '<span class="acts">' +
        '<button data-act="group-members" data-id="' + g.id + '">成员</button>' +
        '<button data-act="group-edit" data-id="' + g.id + '">改</button>' +
        '<button data-act="group-del" data-id="' + g.id + '" class="danger">删</button>' +
      '</span>' +
    '</div>';
  }).join('');
}

// ---------- 班课课次 ----------
function renderSessions() {
  const el = $('#session-list');
  if (!state.sessions.length) {
    el.innerHTML = '<div class="empty">暂无班课课次，点「排一节班课」开始</div>';
    return;
  }
  el.innerHTML = state.sessions.map((s) => {
    const stuChips = (s.students || []).map((m) => {
      const left = m.status === '请假' || m.status === '取消';
      return '<span class="member-chip' + (left ? ' left' : '') + '" title="' + m.status + '">' +
        stuName(m.student_id) + (left ? ' ' + m.status : '') + '</span>';
    }).join('');
    const fee = sessionFeeText(s);
    return '<div class="session-row">' +
      '<span class="nm">' + (s.course_name || '（未命名）') + '</span>' +
      '<span class="meta">' + s.date + '</span>' +
      '<span class="meta">' + instName(s.institution_id) + '</span>' +
      '<span class="head-count">' + (s.head_count || 0) + ' 人到场</span>' +
      (fee ? '<span class="meta">' + fee + '</span>' : '') +
      '<span class="grow"></span>' +
      '<span class="acts">' +
        '<button data-act="attend" data-id="' + s.id + '">补录请假</button>' +
        '<button data-act="sess-study" data-id="' + s.id + '">写学习记录</button>' +
        '<button data-act="sess-del" data-id="' + s.id + '" class="danger">删</button>' +
      '</span>' +
      (stuChips ? '<div style="flex-basis:100%">' + stuChips + '</div>' : '') +
    '</div>';
  }).join('');
}

function sessionFeeText(s) {
  const rule = state.feeRules.find((r) => r.id === s.fee_rule_id);
  if (!rule && s.head_count != null) {
    // 无显式费率时提示按机构默认命中（前端不重复算，后端已算）
    return '';
  }
  return '';
}

// ==================== 事件绑定 ====================
document.addEventListener('click', async (e) => {
  const btn = e.target.closest('button[data-act]');
  if (!btn) return;
  const act = btn.dataset.act;
  const id = btn.dataset.id ? Number(btn.dataset.id) : null;
  try {
    if (act === 'fee-add') openFeeModal();
    else if (act === 'fee-edit') openFeeModal(id);
    else if (act === 'fee-del') await delFee(id);
    else if (act === 'group-add') openGroupModal();
    else if (act === 'group-edit') openGroupModal(id);
    else if (act === 'group-del') await delGroup(id);
    else if (act === 'group-members') openMembersModal(id);
    else if (act === 'session-add') openSessionModal();
    else if (act === 'sess-del') await delSession(id);
    else if (act === 'attend') openAttendModal(id);
    else if (act === 'sess-study') openStudyModal(id);
  } catch (err) {
    showError(err.message);
  }
});

$('#fee-inst-filter').addEventListener('change', renderFeeRules);

// ==================== 费率弹层 ====================
let editingFeeId = null;
function openFeeModal(id) {
  editingFeeId = id || null;
  $('#fee-title').textContent = id ? '编辑费率规则' : '新增费率规则';
  $('#fee-err').textContent = '';
  $('#fee-mode').value = 'hourly';
  $('#fee-grade').value = '';
  $('#fee-hourly').value = '';
  $('#fee-base').value = '';
  $('#fee-perhead').value = '';
  $('#fee-unit').value = '';
  $('#fee-student').value = '';
  if (id) {
    const r = state.feeRules.find((x) => x.id === id);
    if (r) {
      $('#fee-inst').value = String(r.scope_id);
      $('#fee-student').value = r.student_id ? String(r.student_id) : '';
      $('#fee-grade').value = r.grade || '';
      $('#fee-mode').value = r.fee_mode;
      $('#fee-hourly').value = r.hourly_rate != null ? r.hourly_rate : '';
      $('#fee-base').value = r.base_fee != null ? r.base_fee : '';
      $('#fee-perhead').value = r.per_head_fee != null ? r.per_head_fee : '';
      $('#fee-unit').value = r.unit_fee != null ? r.unit_fee : '';
    }
  }
  $('#fee-mask').hidden = false;
}

async function delFee(id) {
  if (!confirm('确认删除这条费率规则？删除后该机构/学生/年级会回落到更低的命中档。')) return;
  await api('/api/fee-rules/' + id, { method: 'DELETE' });
  await loadAll();
}

$('#fee-save').addEventListener('click', async () => {
  try {
    const body = {
      scope: 'institution',
      scope_id: Number($('#fee-inst').value),
      student_id: $('#fee-student').value ? Number($('#fee-student').value) : null,
      grade: $('#fee-grade').value.trim() || null,
      fee_mode: $('#fee-mode').value,
      hourly_rate: $('#fee-hourly').value === '' ? null : Number($('#fee-hourly').value),
      base_fee: $('#fee-base').value === '' ? null : Number($('#fee-base').value),
      per_head_fee: $('#fee-perhead').value === '' ? null : Number($('#fee-perhead').value),
      unit_fee: $('#fee-unit').value === '' ? null : Number($('#fee-unit').value),
    };
    if (editingFeeId) {
      await api('/api/fee-rules/' + editingFeeId, { method: 'PUT', body });
    } else {
      await api('/api/fee-rules', { method: 'POST', body });
    }
    $('#fee-mask').hidden = true;
    await loadAll();
  } catch (e) {
    $('#fee-err').textContent = e.message;
  }
});

$('#fee-cancel').addEventListener('click', () => { $('#fee-mask').hidden = true; });

// ==================== 班级弹层 ====================
let editingGroupId = null;
function openGroupModal(id) {
  editingGroupId = id || null;
  $('#group-title').textContent = id ? '编辑班级' : '新建班级';
  $('#group-err').textContent = '';
  $('#group-name').value = '';
  if (id) {
    const g = state.groups.find((x) => x.id === id);
    if (g) {
      $('#group-name').value = g.name;
      $('#group-inst').value = String(g.institution_id);
    }
  }
  $('#group-mask').hidden = false;
}

async function delGroup(id) {
  if (!confirm('确认删除这个班级？有成员时需先移除成员。')) return;
  try {
    await api('/api/class-groups/' + id, { method: 'DELETE' });
    await loadAll();
  } catch (e) {
    showError(e.message);
  }
}

$('#group-save').addEventListener('click', async () => {
  try {
    const body = {
      name: $('#group-name').value.trim(),
      institution_id: Number($('#group-inst').value),
    };
    if (!body.name) throw new Error('班级名称必填');
    if (editingGroupId) {
      await api('/api/class-groups/' + editingGroupId, { method: 'PUT', body });
    } else {
      await api('/api/class-groups', { method: 'POST', body });
    }
    $('#group-mask').hidden = true;
    await loadAll();
  } catch (e) {
    $('#group-err').textContent = e.message;
  }
});

$('#group-cancel').addEventListener('click', () => { $('#group-mask').hidden = true; });

// ==================== 成员弹层 ====================
async function openMembersModal(id) {
  const g = state.groups.find((x) => x.id === id);
  if (!g) return;
  const members = await api('/api/class-groups/' + id + '/students');
  const list = $('#attend-list');
  const active = members.filter((m) => m.left_at == null);
  const left = members.filter((m) => m.left_at != null);
  const addOpts = state.students
    .filter((s) => s.type === '代课' && !active.some((m) => m.student_id === s.id))
    .map((s) => '<option value="' + s.id + '">' + s.name + '</option>').join('');

  let html = '<div style="margin-bottom:12px">';
  html += '<div class="field" style="margin-bottom:10px"><label>加入学生</label>' +
    '<select id="member-add-select"><option value="">（选择学生）</option>' + addOpts + '</select></div>';
  html += '<div style="margin-bottom:6px;font-size:12px;color:var(--muted)">在班成员（点 × 退出）</div>';
  html += active.length ? active.map((m) =>
    '<span class="member-chip">' + m.name +
    '<button data-act="member-leave" data-gid="' + id + '" data-sid="' + m.student_id + '">×</button></span>'
  ).join(' ') : '<span class="empty">暂无成员</span>';
  html += '</div>';
  if (left.length) {
    html += '<div style="font-size:12px;color:var(--muted);margin-top:8px">已退出</div><div>';
    html += left.map((m) => '<span class="member-chip left">' + m.name + '</span>').join(' ');
    html += '</div>';
  }
  html += '<div style="margin-top:12px"><button id="member-add-btn" class="primary">加入</button></div>';

  list.innerHTML = html;
  $('#attend-mask').hidden = false;

  // 加入学生
  $('#member-add-btn').addEventListener('click', async () => {
    const sid = $('#member-add-select').value;
    if (!sid) return;
    try {
      await api('/api/class-groups/' + id + '/students', { method: 'POST', body: { student_id: Number(sid) } });
      await loadAll();
      openMembersModal(id);
    } catch (e) {
      $('#attend-err').textContent = e.message;
    }
  });

  // 退出（写 left_at）
  $$('#attend-list [data-act="member-leave"]').forEach((b) => {
    b.addEventListener('click', async () => {
      if (!confirm('确认该学生退出班级？历史课次工资不受影响。')) return;
      try {
        await api('/api/class-groups/' + id + '/students/' + b.dataset.sid, { method: 'DELETE' });
        await loadAll();
        openMembersModal(id);
      } catch (e) {
        $('#attend-err').textContent = e.message;
      }
    });
  });
}

// ==================== 班课课次弹层 ====================
function openSessionModal() {
  $('#sess-err').textContent = '';
  $('#sess-date').value = new Date().toISOString().slice(0, 10);
  $('#sess-start').value = '';
  $('#sess-end').value = '';
  $('#sess-hours').value = '2';
  $('#sess-course').value = '';
  // 班级下拉（仅代课机构班级）
  const groupOpts = state.groups.map((g) =>
    '<option value="' + g.id + '">' + g.name + '（' + instName(g.institution_id) + '）</option>').join('');
  $('#sess-class').innerHTML = '<option value="">（不选班级，现场勾学生）</option>' + groupOpts;
  $('#sess-mask').hidden = false;
}

async function delSession(id) {
  if (!confirm('确认删除这节班课？')) return;
  await api('/api/class-sessions/' + id, { method: 'DELETE' });
  await loadAll();
}

$('#sess-save').addEventListener('click', async () => {
  try {
    const classId = $('#sess-class').value || null;
    const body = {
      date: $('#sess-date').value,
      institution_id: Number($('#sess-inst').value),
      class_id: classId ? Number(classId) : null,
      course_name: $('#sess-course').value.trim(),
      start_time: $('#sess-start').value.trim(),
      end_time: $('#sess-end').value.trim(),
      hours: Number($('#sess-hours').value),
      status: '完成',
    };
    if (!body.date) throw new Error('日期必填');
    if (!classId) throw new Error('请选择班级（班课必须挂班级以带出名单）');
    await api('/api/class-sessions', { method: 'POST', body });
    $('#sess-mask').hidden = true;
    await loadAll();
  } catch (e) {
    $('#sess-err').textContent = e.message;
  }
});

$('#sess-cancel').addEventListener('click', () => { $('#sess-mask').hidden = true; });

// ==================== 补录请假弹层 ====================
async function openAttendModal(id) {
  const s = state.sessions.find((x) => x.id === id);
  if (!s) return;
  $('#attend-err').textContent = '';
  const students = s.students || [];
  const html = students.map((m) => {
    const absent = m.status === '请假' || m.status === '取消';
    return '<label style="display:flex;align-items:center;gap:8px;padding:6px 8px;border-radius:8px;' +
      (absent ? 'background:#fef2f2' : '') + '">' +
      '<input type="checkbox" data-sid="' + m.student_id + '"' + (absent ? ' checked' : '') + '>' +
      '<span>' + stuName(m.student_id) + '</span>' +
      (absent ? '<span class="badge st-leave">' + m.status + '</span>' : '<span class="badge st-done">到场</span>') +
    '</label>';
  }).join('');
  $('#attend-list').innerHTML = html;
  $('#attend-mask').hidden = false;

  // 复用保存按钮：临时绑定
  $('#attend-save').onclick = async () => {
    try {
      const boxes = $$('#attend-list input[type=checkbox]');
      for (const box of boxes) {
        const sid = Number(box.dataset.sid);
        const status = box.checked ? '请假' : '完成';
        await api('/api/class-sessions/' + id + '/students/' + sid, {
          method: 'PATCH', body: { status },
        });
      }
      $('#attend-mask').hidden = true;
      await loadAll();
    } catch (e) {
      $('#attend-err').textContent = e.message;
    }
  };
}

$('#attend-cancel').addEventListener('click', () => { $('#attend-mask').hidden = true; });

// ==================== 写学习记录弹层（内容写一次，作业各填各的） ====================
let studySessionId = null;
function openStudyModal(id) {
  const s = state.sessions.find((x) => x.id === id);
  if (!s) return;
  studySessionId = id;
  $('#study-err').textContent = '';
  $('#study-content').value = '';
  $('#study-homework').value = '';
  const stuChips = (s.students || []).map((m) => {
    const absent = m.status === '请假' || m.status === '取消';
    return '<span class="member-chip' + (absent ? ' left' : '') + '">' +
      stuName(m.student_id) + (absent ? '（' + m.status + '，不写）' : '') + '</span>';
  }).join('');
  $('#study-students').innerHTML = stuChips ||
    '<span class="empty">该课次无到场学生</span>';
  $('#study-title').textContent = '写学习记录 · ' + (s.course_name || '（未命名）') +
    ' · ' + s.date;
  $('#study-mask').hidden = false;
}

$('#study-save').addEventListener('click', async () => {
  try {
    const content = $('#study-content').value.trim();
    if (!content) throw new Error('课程内容必填（内容对全班一致，写一次）');
    const body = { content, homework: $('#study-homework').value };
    const res = await api('/api/class-sessions/' + studySessionId + '/study-records', {
      method: 'POST', body,
    });
    $('#study-mask').hidden = true;
    let msg = '已为 ' + res.created_count + ' 名学生写入学习记录';
    if (res.skipped && res.skipped.length) {
      msg += '，跳过 ' + res.skipped.length + ' 名已写过的学生';
    }
    msg += '（作业状态默认「今日布置」，可在学习记录页逐人改作业）';
    $('#study-success').textContent = msg;
    $('#study-success').hidden = false;
    setTimeout(() => { $('#study-success').hidden = true; }, 5000);
    await loadAll();
  } catch (e) {
    $('#study-err').textContent = e.message;
  }
});

$('#study-cancel').addEventListener('click', () => { $('#study-mask').hidden = true; });

// ==================== 启动 ====================
loadAll();
