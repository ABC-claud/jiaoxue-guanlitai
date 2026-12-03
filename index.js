'use strict';

const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];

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

function scheduleRow(it) {
  const who = it.student_name ? escapeHtml(it.student_name) + ' · ' : '';
  const inst = it.institution_name ? escapeHtml(it.institution_name) : '自招（不挂机构）';
  const note = it.note ? ' · ' + escapeHtml(it.note) : '';
  const time = it.start_time && it.end_time
    ? escapeHtml(it.start_time) + '-' + escapeHtml(it.end_time) + ' · ' : '';
  return '<div class="row">' +
    '<span class="main">' + escapeHtml(it.course_name || '（未命名课程）') + '</span>' +
    '<span class="badge ' + statusClass(it.status) + '">' + escapeHtml(it.status) + '</span>' +
    '<span class="grow"></span>' +
    '<span class="meta">' + time + who + inst + ' · ' + it.hours + 'h' + note + '</span>' +
    '</div>';
}

function renderToday(d) {
  document.getElementById('today-label').textContent = d.today;
  const box = document.getElementById('today-box');
  if (!d.today_schedule.length) {
    box.innerHTML = '<div class="empty">今天暂无排课。</div>';
    return;
  }
  const items = d.today_schedule.slice().sort(function (a, b) {
    const sa = a.start_time || '99:99';
    const sb = b.start_time || '99:99';
    return sa < sb ? -1 : sa > sb ? 1 : a.id - b.id;
  });
  box.innerHTML = '<div class="timeline">' + items.map(function (it) {
    const when = it.start_time && it.end_time
      ? escapeHtml(it.start_time) + ' - ' + escapeHtml(it.end_time) : '未设时段';
    return '<div class="tl-item ' + statusClass(it.status) + '">' +
      '<div class="tl-time">' + when + '</div>' + scheduleRow(it) + '</div>';
  }).join('') + '</div>';
}

function renderMetrics(d) {
  const m = d.metrics;
  const shortDate = function (s) {
    const p = String(s || '').split('-');
    return p.length >= 3 ? (p[1] + '/' + p[2]) : '';
  };
  const todaySub = m.today_cancelled
    ? ('另有 ' + m.today_cancelled + ' 节请假/取消')
    : (m.today_lessons === 0
      ? '今天没有要上的课'
      : '按开始时间排序，见下方今日课表');
  // 跟进口径：课时不足与回访到期都进同一个列表，指标卡分开说清谁占几件
  const rw = d.renewal_warnings || [];
  const nRenew = rw.filter(function (x) { return x.follow === 'renew' || x.follow === 'both'; }).length;
  const nDue = rw.filter(function (x) { return x.follow === 'due' || x.follow === 'both'; }).length;
  const renewSub = !rw.length ? '课时充足且无到期回访'
    : [nRenew ? ('课时不足 ' + nRenew + ' 人') : '',
       nDue ? ('回访到期 ' + nDue + ' 人') : ''].filter(Boolean).join(' · ');
  const cards = [
    { label: '今日排课', value: m.today_lessons + ' 节', cls: '', sub: todaySub },
    { label: '本周完成课时', value: m.week_hours + ' h', cls: '',
      sub: shortDate(d.week[0]) + ' ~ ' + shortDate(d.week[1]) },
    { label: '待补作业', value: m.pending_homework + ' 条',
      cls: m.pending_homework ? 'warn' : 'ok',
      sub: m.pending_homework ? '点下方「作业未完成」处理' : '全部已完成' },
    { label: '跟进与续费', value: rw.length + ' 人',
      cls: rw.length ? 'warn' : 'ok',
      sub: renewSub },
  ];
  document.getElementById('metrics-box').innerHTML = cards.map(function (c) {
    return '<div class="metric ' + c.cls + '"><span>' + c.label + '</span>' +
      '<strong>' + c.value + '</strong>' +
      (c.sub ? '<em>' + escapeHtml(c.sub) + '</em>' : '') + '</div>';
  }).join('');
}

function renderCharts(d) {
  const c = d.charts;
  const weeks = c.weekly_hours;
  const maxHours = Math.max.apply(null, weeks.map(function (x) { return x.hours; }));
  const hoursBox = document.getElementById('hours-chart');
  if (maxHours <= 0) {
    hoursBox.innerHTML = '<div class="empty">近 4 周还没有「完成」的课，完结一节课后这里会出现趋势。</div>';
  } else {
    hoursBox.innerHTML = weeks.map(function (x) {
      const pct = Math.round(x.hours * 100 / maxHours);
      const label = x.label || x.week;
      const from = (x.range && x.range[0]) || x.week;
      return '<div class="bar-row"><span class="bar-label">' + escapeHtml(label) +
        '<small>' + escapeHtml(String(from).slice(5)) + ' 起</small></span>' +
        '<span class="bar-track"><span class="bar-fill" style="width:' + pct + '%"></span></span>' +
        '<span class="bar-value">' + x.hours + ' h</span></div>';
    }).join('');
  }

  const counts = c.homework_counts;
  const total = counts['全部完成'] + counts['部分完成'] + counts['没有写'];
  const segments = [
    { key: '全部完成', cls: 'done' },
    { key: '部分完成', cls: 'partial' },
    { key: '没有写', cls: 'none' },
  ];
  const hwBox = document.getElementById('hw-chart');
  if (total <= 0) {
    hwBox.innerHTML = '<div class="empty">还没有可统计的作业记录（今日布置不计入三态），记完第一条后这里会显示作业三态分布。</div>';
  } else {
    hwBox.innerHTML = segments.map(function (s) {
      const n = counts[s.key];
      const pct = Math.round(n * 100 / total);
      return '<div class="bar-row"><span class="bar-label">' + s.key + '</span>' +
        '<span class="bar-track"><span class="bar-fill ' + s.cls + '" style="width:' + pct + '%"></span></span>' +
        '<span class="bar-value">' + n + ' 条</span></div>';
    }).join('');
  }
  document.getElementById('hw-rate').textContent = total > 0
    ? '作业全部完成率 ' + c.homework_completion_rate + '%（口径：全部完成/部分完成/没有写三态，今日布置不计入）'
    : '作业全部完成率 —（暂无记录）';
}

function renderWeek(d) {
  document.getElementById('week-label').textContent = d.week[0] + ' ~ ' + d.week[1];
  const box = document.getElementById('week-box');
  if (!d.week_schedule.length) {
    box.innerHTML = '<div class="empty">本周暂无排课。</div>';
    return;
  }
  let html = '';
  let emptyStart = -1;
  let emptyEnd = -1;
  function flushEmpty() {
    if (emptyStart < 0) return;
    const label = emptyStart === emptyEnd
      ? WEEKDAYS[emptyStart]
      : WEEKDAYS[emptyStart] + ' ~ ' + WEEKDAYS[emptyEnd];
    html += '<div class="empty">' + label + ' 无课</div>';
    emptyStart = -1;
    emptyEnd = -1;
  }
  for (let i = 0; i < 7; i++) {
    const day = d.week[0];
    const dt = new Date(day + 'T00:00:00');
    dt.setDate(dt.getDate() + i);
    const ds = dt.getFullYear() + '-' + String(dt.getMonth() + 1).padStart(2, '0') +
      '-' + String(dt.getDate()).padStart(2, '0');
    const items = d.week_schedule.filter(function (x) { return x.date === ds; });
    if (!items.length) {
      if (emptyStart < 0) emptyStart = i;
      emptyEnd = i;
      continue;
    }
    flushEmpty();
    html += '<div class="day-title">' + WEEKDAYS[i] + ' ' + ds + '</div>';
    html += items.map(scheduleRow).join('');
  }
  flushEmpty();
  box.innerHTML = html;
}

function mondayKey(dateStr) {
  const p = String(dateStr || '').split('-').map(Number);
  if (p.length !== 3 || p.some(function (n) { return !isFinite(n); })) return '';
  const dt = new Date(p[0], p[1] - 1, p[2]);
  if (isNaN(dt.getTime())) return '';
  dt.setDate(dt.getDate() - ((dt.getDay() + 6) % 7));
  return dt.getFullYear() + '-' + String(dt.getMonth() + 1).padStart(2, '0') +
    '-' + String(dt.getDate()).padStart(2, '0');
}

function homeworkRow(r) {
  const cls = r.homework_status === '部分完成' ? 'hw-partial' : 'hw-none';
  let overdue = '';
  if (r.overdue_days !== null && r.overdue_days !== undefined) {
    overdue = r.overdue_days > 0
      ? ' · <span class="overdue">逾期 ' + r.overdue_days + ' 天</span>'
      : ' · 今天';
  }
  return '<div class="row">' +
    '<span class="main">' + escapeHtml(r.course_name || '（未命名课程）') + '</span>' +
    '<span class="badge ' + cls + '">' + escapeHtml(r.homework_status) + '</span>' +
    '<span class="grow"></span>' +
    '<span class="meta">' + escapeHtml(r.date) +
    ' · ' + escapeHtml(r.student_name || '未指定学生') +
    (r.homework ? ' · ' + escapeHtml(r.homework) : '') + overdue + '</span>' +
    '</div>';
}

function renderHomework(d) {
  const box = document.getElementById('hw-box');
  if (!d.pending_homework.length) {
    box.innerHTML = '<div class="empty">没有待补作业的学习记录。</div>';
    return;
  }
  // 后端已按逾期天数降序，这里按周一分组即可让最久的周排最前
  const groups = [];
  const index = {};
  d.pending_homework.forEach(function (r) {
    const key = mondayKey(r.date) || 'unknown';
    if (!index[key]) {
      index[key] = [];
      groups.push({ key: key, items: index[key] });
    }
    index[key].push(r);
  });
  box.innerHTML = groups.map(function (g) {
    const title = g.key === 'unknown' ? '日期缺失' : (g.key + ' 当周');
    return '<div class="day-title">' + escapeHtml(title) + ' · ' + g.items.length + ' 条</div>' +
      g.items.map(homeworkRow).join('');
  }).join('');
}

// 续费跟进日期只在自招学生上有意义；这里只做展示与「今天/逾期 N 天」换算。
function parseDay(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || ''));
  if (!m) return null;
  const dt = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  if (isNaN(dt.getTime())) return null;
  dt.setHours(0, 0, 0, 0);
  return dt;
}

function dayGap(fromStr, toStr) {
  const a = parseDay(fromStr);
  const b = parseDay(toStr);
  if (!a || !b) return null;
  return Math.round((b - a) / 86400000);
}

function mmdd(s) {
  const p = String(s || '').split('-');
  return p.length >= 3 ? (p[1] + '-' + p[2]) : String(s || '');
}

// 上次联系：「今天」/「N 天前」/「从未联系」
function lastContactText(last, today) {
  if (!last) return '从未联系';
  const gap = dayGap(last, today);
  if (gap === null) return escapeHtml(last);
  if (gap <= 0) return gap === 0 ? '今天' : escapeHtml(last);
  return gap + ' 天前';
}

// 下次提醒：「今天」/「逾期 N 天」/「MM-DD」/「未设置」
function nextRemindText(next, today) {
  if (!next) return '未设置';
  const gap = dayGap(today, next);
  if (gap === null) return escapeHtml(next);
  if (gap === 0) return '今天';
  if (gap < 0) return '逾期 ' + Math.abs(gap) + ' 天';
  return mmdd(next);
}

// 今天该催：下次提醒日期已到或已过；没设提醒日期的不算（不硬塞进今天）
function isDue(item, today) {
  if (!item.next_remind_at) return false;
  const gap = dayGap(today, item.next_remind_at);
  return gap !== null && gap <= 0;
}

function renewRow(x, today) {
  // follow: renew=只课时不足，due=只到回访日，both=两者都占
  const follow = x.follow || (x.need_renew ? 'renew' : 'due');
  const badges = [];
  if (follow === 'renew' || follow === 'both') {
    const cls = x.warning_level === 'danger' ? 'lv-danger' : 'lv-warn';
    badges.push('<span class="badge ' + cls + '">' +
      (x.warning_level === 'danger' ? '已用尽/透支' : '课时不足') + '</span>');
  }
  if (follow === 'due' || follow === 'both') {
    const days = x.remind_overdue_days;
    const text = (days !== null && days !== undefined && days > 0)
      ? ('逾期 ' + days + ' 天') : '到回访日';
    badges.push('<span class="badge" style="background:#e0e7ff;color:#3730a3">' +
      text + '</span>');
  }
  const dueTag = isDue(x, today)
    ? '<span class="badge lv-warn">今天该催</span>' : '';
  return '<div class="row">' +
    '<span class="main">' + escapeHtml(x.name) + '</span>' +
    badges.join('') +
    dueTag +
    '<span class="grow"></span>' +
    '<span class="meta">剩余 ' + x.remaining + ' 次 · 待销课费 ￥' + x.pending_fee +
    ' · 上次联系：' + lastContactText(x.last_contact_at, today) +
    ' · 下次提醒：' + nextRemindText(x.next_remind_at, today) + '</span>' +
    '<button type="button" data-contact="' + x.id + '" title="记录今天已联系，下次提醒顺延 14 天">今天联系</button>' +
    '</div>';
}

function renderRenew(d) {
  document.getElementById('renew-label').textContent =
    '剩余 ≤ ' + d.warning_threshold + ' 次或到了回访日都会列在这里，到期的排在前面';
  const box = document.getElementById('renew-box');
  const list = d.renewal_warnings.slice().sort(function (a, b) {
    // 到位（含逾期）的排最前；其余按下次提醒日期升序（未设置排最后），再按剩余课时
    const ra = isDue(a, d.today) ? 0 : (a.next_remind_at ? 1 : 2);
    const rb = isDue(b, d.today) ? 0 : (b.next_remind_at ? 1 : 2);
    if (ra !== rb) return ra - rb;
    const na = a.next_remind_at || '9999-99-99';
    const nb = b.next_remind_at || '9999-99-99';
    if (na !== nb) return na < nb ? -1 : 1;
    return a.remaining - b.remaining;
  });
  if (!list.length) {
    const total = d.self_recruit_total || 0;
    box.innerHTML = total
      ? '<div class="empty">当前 ' + total + ' 名自招学生课时都充足，今天也没有到期的回访。</div>'
      : '<div class="empty">还没有自招学生，跟进与续费只针对自招学生。</div>';
    return;
  }
  // 口径说明：续费看剩余课时，回访看日期，两件事都进这个列表才不漏催。
  box.innerHTML = '<p class="hint" style="margin:0 0 10px">口径：剩余课时 ≤ ' +
    d.warning_threshold + ' 次会预警；下次提醒日期到了（含逾期）也会列进来。' +
    '课时不足与回访到期是两件事，徽章分开标。</p>' +
    list.map(function (x) { return renewRow(x, d.today); }).join('');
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
  html += '<p class="hint">口径：仅「完成」的课计入课时与工资，计划/请假/取消不计入；自招课已按自招费率并入。</p>';
  box.innerHTML = html;
}

function fmtSize(n) {
  if (n === null || n === undefined) return '';
  if (n < 1024) return n + ' B';
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
  return (n / 1024 / 1024).toFixed(2) + ' MB';
}

function renderBackupList(items) {
  const box = document.getElementById('backup-list');
  if (!items.length) {
    box.innerHTML = '<div class="empty">还没有任何备份，点「立即备份」生成第一份。</div>';
    return;
  }
  box.innerHTML = '<table class="bak-table"><thead><tr>' +
    '<th>时间</th><th>文件</th><th>类型</th><th>核心数据</th><th>大小</th><th></th>' +
    '</tr></thead><tbody>' + items.map(function (b) {
      const rowsText = b.ok ? (b.rows + ' 行') : '无法读取';
      const disabled = b.ok ? '' : ' disabled title="备份已损坏，不能恢复"';
      return '<tr><td>' + escapeHtml(b.mtime) + '</td>' +
        '<td class="bak-name">' + escapeHtml(b.name) + '</td>' +
        '<td>' + escapeHtml(b.kind) + '</td>' +
        '<td>' + rowsText + '</td>' +
        '<td>' + fmtSize(b.size) + '</td>' +
        '<td><button class="danger" data-restore="' + escapeHtml(b.name) + '"' +
        disabled + '>恢复</button></td></tr>';
    }).join('') + '</tbody></table>';

  Array.prototype.forEach.call(box.querySelectorAll('[data-restore]'), function (btn) {
    btn.addEventListener('click', function () {
      restoreBackup(btn.getAttribute('data-restore'));
    });
  });
}

async function loadBackups() {
  const box = document.getElementById('backup-list');
  box.innerHTML = '<div class="empty">正在读取备份列表…</div>';
  try {
    const res = await fetch('/api/backups');
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
    renderBackupList(data.backups || []);
  } catch (err) {
    box.innerHTML = '<div class="empty">读取备份列表失败：' + escapeHtml(err.message) + '</div>';
  }
}

async function restoreBackup(name) {
  const msg = document.getElementById('backup-msg');
  if (!window.confirm('用「' + name + '」覆盖当前数据库？\n恢复前会自动把当前库另存为 pre-restore 快照。')) {
    return;
  }
  msg.textContent = '正在恢复 ' + name + ' …';
  try {
    const res = await fetch('/api/backups/' + encodeURIComponent(name) + '/restore',
      { method: 'POST' });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
    msg.textContent = '已恢复 ' + data.restored + '（核心数据 ' + data.rows + ' 行）；' +
      '当前库已另存为 ' + (data.safety_copy || '（未生成）');
    await loadDashboard();
    await loadBackups();
  } catch (err) {
    msg.textContent = '恢复失败：' + err.message;
  }
}

function bindBackup() {
  const btn = document.getElementById('backup-btn');
  const refresh = document.getElementById('backup-refresh');
  if (btn) {
    btn.addEventListener('click', async function () {
      const msg = document.getElementById('backup-msg');
      msg.textContent = '正在备份…';
      try {
        const res = await fetch('/api/backup', { method: 'POST' });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
        msg.textContent = '备份成功：' + data.backup + '（原数据库未改动）';
        await loadBackups();
      } catch (err) {
        msg.textContent = '备份失败：' + err.message;
      }
    });
  }
  if (refresh) refresh.addEventListener('click', loadBackups);
}

async function loadDashboard() {
  const res = await fetch('/api/dashboard');
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
  renderMetrics(data);
  renderToday(data);
  renderWeek(data);
  renderHomework(data);
  renderRenew(data);
  renderSalary(data);
  renderCharts(data);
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

bindBlockToggle('salary-toggle', 'salary-box');

// 续费预警行内「今天联系」：只记录联系日期，不改课时/报课；成功后重载首页，
// 该生的下次提醒被顺延 14 天，于是从「今天该催」里消失。
function bindRenew() {
  const box = document.getElementById('renew-box');
  if (!box) return;
  box.addEventListener('click', async function (e) {
    const btn = e.target && e.target.closest ? e.target.closest('button[data-contact]') : null;
    if (!btn) return;
    const id = btn.getAttribute('data-contact');
    btn.disabled = true;
    btn.textContent = '记录中…';
    try {
      const res = await fetch('/api/students/' + id, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ contact_today: true })
      });
      const data = await res.json().catch(function () { return {}; });
      if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
      await loadDashboard();
    } catch (err) {
      document.getElementById('app-error').textContent = '记录联系失败：' + err.message;
      btn.disabled = false;
      btn.textContent = '今天联系';
    }
  });
}

// 进程比代码旧时显示横幅：改 .py 后没重启，页面会是旧行为。探 /api/health 的 stale 标志，
// 只在本页提示一次，不打断其它逻辑；探测失败（服务没起）也提示，因为那同样是「打不开」。
async function checkStale() {
  const banner = document.getElementById('stale-banner');
  if (!banner) return;
  try {
    const res = await fetch('/api/health', { cache: 'no-store' });
    const data = await res.json();
    if (data.stale) banner.classList.add('show');
  } catch (err) {
    banner.classList.add('show');
  }
}

async function init() {
  bindBackup();
  bindRenew();
  checkStale();
  try {
    await loadDashboard();
  } catch (err) {
    document.getElementById('app-error').textContent = '加载首页数据失败：' + err.message;
  }
  loadBackups();
}

init();
