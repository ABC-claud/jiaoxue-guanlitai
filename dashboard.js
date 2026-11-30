'use strict';

// 数据看板：只读渲染 /api/analytics 的返回。不写 localStorage、不写库。
const state = {
  window: 'month',
  year: new Date().getFullYear(),
  month: new Date().getMonth() + 1
};

function escapeHtml(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}

function fmtNum(v) {
  const n = Number(v);
  if (!isFinite(n)) return '0';
  return n.toFixed(2).replace(/\.00$/, '').replace(/(\.\d)0$/, '$1');
}

// 金额专用：整数部分加千分位，最多 2 位小数并去掉末尾 0；非数字返回 '0'。
function fmtMoney(v) {
  const n = Number(v);
  if (!isFinite(n)) return '0';
  const s = n.toFixed(2).replace(/\.00$/, '').replace(/(\.\d)0$/, '$1');
  const parts = s.split('.');
  return parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ',') +
    (parts.length > 1 ? '.' + parts[1] : '');
}

// 变化率：正 ↑、负 ↓、持平 →；比较值为 0 时不做除法，显示中性文案。
function deltaHtml(label, metric, compareLabel) {
  if (!metric) {
    return '<span class="delta flat">' + escapeHtml(label) + ' —</span>';
  }
  const rate = metric.change_rate;
  let cls = 'flat';
  let arrow = '→';
  let text = '0.00%';
  if (rate === null || rate === undefined) {
    // 比较期为 0 时涨跌无意义：中性色说人话，不给方向箭头。
    cls = 'flat';
    arrow = '';
    text = Number(metric.current) > 0 ? '新增' : '—';
  } else if (rate > 0) {
    cls = 'up';
    arrow = '↑';
    text = '+' + Number(rate).toFixed(2) + '%';
  } else if (rate < 0) {
    cls = 'down';
    arrow = '↓';
    text = Number(rate).toFixed(2) + '%';
  }
  const tip = label + '：本期 ' + fmtNum(metric.current) + '，' +
    (compareLabel || '对比期') + ' ' + fmtNum(metric.compare);
  const body = arrow
    ? escapeHtml(label) + ' ' + arrow + ' ' + text
    : escapeHtml(label) + ' ' + text;
  return '<span class="delta ' + cls + '" title="' + escapeHtml(tip) + '">' +
    body + '</span>';
}

function renderBig(id, metric, data, opts) {
  const box = document.getElementById(id);
  const yLabel = (data.window === 'month' ? '去年同月 ' : '去年 ') +
    data.compare_periods.yoy;
  const mLabel = data.compare_periods.mom
    ? ('上月 ' + data.compare_periods.mom) : null;
  const fmt = opts.money ? fmtMoney : fmtNum;
  let html = '<div class="big-num">' + (opts.prefix || '') +
    fmt(metric.current) + (opts.unit || '') + '</div>';
  html += '<div class="delta-row">' +
    deltaHtml('同比', metric.yoy, yLabel) +
    deltaHtml('环比', metric.mom, mLabel) + '</div>';
  if (opts.extra) html += opts.extra;
  box.innerHTML = html;
}

function splitItem(label, value, sub) {
  return '<div class="split-item"><span>' + escapeHtml(label) + '</span>' +
    '<strong>' + value + '</strong>' +
    (sub ? '<em>' + escapeHtml(sub) + '</em>' : '') + '</div>';
}

function renderIncome(data) {
  const b = data.breakdown;
  document.getElementById('income-note').textContent = data.rules.income;
  renderBig('income-box', data.metrics.income, data, {
    prefix: '¥', money: true,
    extra: '<div class="split">' +
      splitItem('机构代课工资', '¥' + fmtMoney(b.institution_salary),
        b.institution_hours + ' h · ' + b.institution_count + ' 节完成') +
      splitItem('自招课费', '¥' + fmtMoney(b.self_recruit_fee),
        b.self_recruit_hours + ' h · ' + b.self_recruit_count + ' 节完成') +
      '</div>'
  });
}

function renderHours(data) {
  const b = data.breakdown;
  renderBig('hours-box', data.metrics.hours, data, {
    unit: ' h',
    extra: '<div class="split">' +
      splitItem('机构完成课时', fmtNum(b.institution_hours) + ' h',
        b.institution_count + ' 节完成') +
      splitItem('自招完成课时', fmtNum(b.self_recruit_hours) + ' h',
        b.self_recruit_count + ' 节完成') +
      '</div>'
  });
}

function renderHourly(data) {
  renderBig('hourly-box', data.metrics.hourly, data, {
    prefix: '¥', unit: '/h', money: true,
    extra: '<div class="formula">' + escapeHtml(data.rules.hourly) + '</div>'
  });
}

function renderTuoke(data) {
  const t = data.tuoke;
  document.getElementById('tuoke-box').innerHTML =
    '<div class="big-num">¥' + fmtMoney(t.profit) + '</div>' +
    '<p class="hint">已完成拓科课次 ' + t.completed_count + ' 次；' +
    escapeHtml(data.rules.tuoke) + '。该利润不计入上方收入与课时。</p>';
}

function renderDist(boxId, noteId, dist, fieldName, kind) {
  // 来源是自招学生专属字段：代课学生本就没有来源，不能算进分母。
  const isSource = kind === 'source';
  document.getElementById(noteId).textContent = isSource
    ? '自招学生 ' + dist.total + ' 人 · 代课学生不计入'
    : '学生总数 ' + dist.total + ' 人';
  const box = document.getElementById(boxId);
  if (!dist.items.length) {
    box.innerHTML = isSource
      ? '<div class="empty dist-empty">还没有自招学生，来源只在自招学生里统计。' +
        '<a href="/selfrecruit.html">前往自招销课</a></div>'
      : '<div class="empty">暂无学生数据。</div>';
    return;
  }
  // 后端把空值（含纯空格）归为「未填写」；只有这一项时说明没人填过，画空条会误导。
  const only = dist.items.length === 1 ? dist.items[0] : null;
  if (only && (only.name === '未填写' || only.name === '未知')) {
    box.innerHTML = isSource
      ? '<div class="empty dist-empty">自招学生都还没填来源，新建自招学生时补上后这里会自动生成分布。' +
        '<a href="/selfrecruit.html">前往自招销课</a></div>'
      : '<div class="empty dist-empty">还没有学生填过' + escapeHtml(fieldName) +
        '，去「学员档案」补填后这里会自动生成分布。' +
        '<a href="/student.html">前往学员档案</a></div>';
    return;
  }
  let html = '';
  dist.items.forEach(function (it) {
    const w = Math.max(0, Math.min(100, Number(it.percent) || 0));
    html += '<div class="bar-row">' +
      '<span class="bar-label">' + escapeHtml(it.name) + '</span>' +
      '<span class="bar-track"><span class="bar-fill" style="width:' + w + '%"></span></span>' +
      '<span class="bar-value">' + it.count + ' 人 · ' + it.percent + '%</span>' +
      '</div>';
  });
  box.innerHTML = html;
}

function renderInstitutions(data) {
  const inst = data.institutions;
  document.getElementById('inst-note').textContent =
    '机构工资合计 ¥' + fmtMoney(inst.total_salary);
  let html = '<table><thead><tr><th>机构</th><th class="num">完成课时</th>' +
    '<th class="num">工资</th><th class="num">占机构工资比例</th></tr></thead><tbody>';
  inst.items.forEach(function (it) {
    html += '<tr>' +
      '<td>' + escapeHtml(it.name) + '</td>' +
      '<td class="num">' + fmtNum(it.hours) + ' h（' + it.completed_count + ' 节完成）</td>' +
      '<td class="num">¥' + fmtMoney(it.salary) + '</td>' +
      '<td class="num">' + it.share + '%</td>' +
      '</tr>';
  });
  if (!inst.items.length) {
    html += '<tr><td colspan="4" class="empty">暂无机构数据。</td></tr>';
  }
  html += '<tr class="total-row">' +
    '<td>合计</td>' +
    '<td class="num">' + fmtNum(inst.total_hours) + ' h（' + inst.total_completed_count + ' 节完成）</td>' +
    '<td class="num">¥' + fmtMoney(inst.total_salary) + '</td>' +
    '<td class="num">' + (inst.total_salary > 0 ? '100%' : '0%') + '</td>' +
    '</tr></tbody></table>' +
    '<p class="hint">占比以机构工资合计为分母，不含自招课费；无完成课时的机构列示为 0。</p>';
  document.getElementById('institution-box').innerHTML = html;
}

function renderTrend(trend) {
  const box = document.getElementById('trend-box');
  if (!trend || !trend.length) {
    box.innerHTML = '<div class="empty">暂无趋势数据。</div>';
    return;
  }
  const W = 920, H = 250, L = 64, R = 14, T = 16, B = 36;
  const iw = W - L - R, ih = H - T - B;
  const incomes = trend.map(function (d) { return Number(d.income) || 0; });
  const hours = trend.map(function (d) { return Number(d.hours) || 0; });
  const maxIncome = Math.max.apply(null, incomes.concat([1]));
  const maxHours = Math.max.apply(null, hours.concat([1]));
  function px(i) { return L + (trend.length === 1 ? iw / 2 : i * iw / (trend.length - 1)); }
  function py(v, max) { return T + ih - (Number(v) || 0) * ih / max; }
  let svg = '<svg class="trend-svg" viewBox="0 0 ' + W + ' ' + H +
    '" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="近12个月收入与课时趋势">';
  for (let g = 0; g <= 4; g++) {
    const gy = T + ih * g / 4;
    svg += '<line x1="' + L + '" y1="' + gy.toFixed(1) + '" x2="' + (W - R) +
      '" y2="' + gy.toFixed(1) + '" stroke="#e5e7eb" stroke-width="1"/>';
    svg += '<text x="' + (L - 8) + '" y="' + (gy + 4).toFixed(1) +
      '" text-anchor="end" font-size="10" fill="#6b7280">' +
      fmtMoney(maxIncome * (4 - g) / 4) + '</text>';
  }
  svg += '<polyline fill="none" stroke="#2563eb" stroke-width="2.5" points="' +
    trend.map(function (d, i) {
      return px(i).toFixed(1) + ',' + py(d.income, maxIncome).toFixed(1);
    }).join(' ') + '"/>';
  svg += '<polyline fill="none" stroke="#0f766e" stroke-width="2" stroke-dasharray="4 3" points="' +
    trend.map(function (d, i) {
      return px(i).toFixed(1) + ',' + py(d.hours, maxHours).toFixed(1);
    }).join(' ') + '"/>';
  trend.forEach(function (d, i) {
    if (trend.length > 6 && i % 2 !== 0 && i !== trend.length - 1) return;
    svg += '<text x="' + px(i).toFixed(1) + '" y="' + (H - 12) +
      '" text-anchor="middle" font-size="10" fill="#6b7280">' +
      escapeHtml(d.period) + '</text>';
  });
  svg += '</svg>';
  box.innerHTML = svg;
}

function renderAll(data) {
  document.getElementById('window-range').textContent =
    data.range[0] + ' ~ ' + data.range[1] +
    '（左闭右开）· 对比：同比 ' + data.compare_periods.yoy +
    ' / 环比 ' + (data.compare_periods.mom || '—');
  renderIncome(data);
  renderHours(data);
  renderHourly(data);
  renderTuoke(data);
  renderDist('source-box', 'source-note', data.sources, '来源', 'source');
  renderDist('grade-box', 'grade-note', data.grades, '年级');
  renderInstitutions(data);
  renderTrend(data.trend);
}

async function load() {
  let url = '/api/analytics?window=' + state.window + '&year=' + state.year;
  if (state.window === 'month') url += '&month=' + state.month;
  const res = await fetch(url);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
  renderAll(data);
}

function applyWindow() {
  document.getElementById('btn-month').classList.toggle('active', state.window === 'month');
  document.getElementById('btn-year').classList.toggle('active', state.window === 'year');
  const monthPicker = document.getElementById('sel-month');
  monthPicker.hidden = state.window !== 'month';
  document.querySelector('label[for="sel-month"]').hidden = state.window !== 'month';
  load().catch(function (err) {
    document.getElementById('app-error').textContent = '加载看板数据失败：' + err.message;
  });
}

function initControls() {
  const selYear = document.getElementById('sel-year');
  for (let y = state.year + 2; y >= state.year - 6; y--) {
    const op = document.createElement('option');
    op.value = String(y);
    op.textContent = String(y) + ' 年';
    selYear.appendChild(op);
  }
  selYear.value = String(state.year);
  const selMonth = document.getElementById('sel-month');
  for (let m = 1; m <= 12; m++) {
    const op = document.createElement('option');
    op.value = String(m);
    op.textContent = m + ' 月';
    selMonth.appendChild(op);
  }
  selMonth.value = String(state.month);
  selYear.addEventListener('change', function () {
    state.year = Number(selYear.value);
    applyWindow();
  });
  selMonth.addEventListener('change', function () {
    state.month = Number(selMonth.value);
    applyWindow();
  });
  document.getElementById('btn-month').addEventListener('click', function () {
    if (state.window === 'month') return;
    state.window = 'month';
    applyWindow();
  });
  document.getElementById('btn-year').addEventListener('click', function () {
    if (state.window === 'year') return;
    state.window = 'year';
    applyWindow();
  });
}

initControls();
applyWindow();
