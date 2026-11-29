'use strict';

/* 更新日志页：把 CHANGELOG.md 解析成「日期 → 条目」，渲染成左日期索引 + 右卡片流。
 *
 * CHANGELOG.md 的实际结构只有三层，不做通用 markdown：
 *   # 更新日志            ← 页面已有大标题，忽略
 *   ## 2026-11-29         ← 一天
 *   ### 新增xxx            ← 一条，标题前缀决定卡片类型
 *   正文（段落 / - 列表 / **粗体** / `代码`）
 */

function escapeHtml(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}

// 行内标记：先转义再加 **粗体** / `代码`，顺序不能反（否则会把转义出来的尖括号当标记）
function inline(text) {
  return escapeHtml(text)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
}

// 条目正文：只处理段落与 - 列表，缩进续行并到上一段，避免把长条目切碎
function renderBlocks(lines) {
  var html = '';
  var inList = false;
  function closeList() {
    if (inList) {
      html += '</ul>';
      inList = false;
    }
  }
  lines.forEach(function (raw) {
    var line = raw.replace(/\s+$/, '');
    if (!line.trim()) {
      closeList();
      return;
    }
    var m;
    if ((m = line.match(/^\s*[-*]\s+(.*)$/))) {
      if (!inList) {
        html += '<ul>';
        inList = true;
      }
      html += '<li>' + inline(m[1]) + '</li>';
      return;
    }
    closeList();
    html += '<p>' + inline(line) + '</p>';
  });
  closeList();
  return html;
}

// 标题前缀 → 卡片类型。只认字面前缀，不按语义猜，规则写在 CHANGELOG 的标题里。
function entryKind(title) {
  if (/^新增/.test(title)) return 'add';
  if (/^(修复|修掉|修「|修 )/.test(title)) return 'fix';
  return 'adjust';
}

var KIND_LABEL = { add: '新增', fix: '修复', adjust: '调整' };

function parseChangelog(text) {
  var days = [];
  var day = null;
  var entry = null;
  String(text).split(/\r?\n/).forEach(function (raw) {
    var line = raw.trim();
    var m;
    if ((m = line.match(/^##\s+(\d{4}-\d{2}-\d{2})\s*$/))) {
      day = { date: m[1], entries: [] };
      days.push(day);
      entry = null;
      return;
    }
    if (/^#{1,2}\s/.test(line)) {   // 其它一级/二级标题（总标题、非日期小节）跳过
      entry = null;
      return;
    }
    if ((m = line.match(/^###\s+(.*)$/))) {
      if (!day) return;
      entry = { title: m[1].trim(), lines: [] };
      day.entries.push(entry);
      return;
    }
    if (entry) entry.lines.push(raw);
  });
  // 没条目的日期不显示（有人只写了日期占位）
  return days.filter(function (d) { return d.entries.length; });
}

var WEEK = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

function cnDate(iso) {
  var p = iso.split('-');
  return Number(p[0]) + ' 年 ' + Number(p[1]) + ' 月 ' + Number(p[2]) + ' 日';
}

function shortDate(iso) {
  var p = iso.split('-');
  return Number(p[1]) + ' 月 ' + Number(p[2]) + ' 日';
}

function weekday(iso) {
  var p = iso.split('-');
  // 用本地 Date 构造，避免 new Date('2026-11-29') 按 UTC 解析后跨日
  return WEEK[new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2])).getDay()];
}

function render(days) {
  var nav = document.getElementById('date-nav');
  var body = document.getElementById('log-body');

  nav.innerHTML = days.map(function (d) {
    return '<li><a href="#day-' + d.date + '" data-date="' + d.date + '">' +
      '<span>' + shortDate(d.date) + '</span>' +
      '<span class="nav-count">' + d.entries.length + '</span></a></li>';
  }).join('');

  body.innerHTML = days.map(function (d) {
    var cards = d.entries.map(function (e) {
      var kind = entryKind(e.title);
      return '<article class="entry ' + kind + '">' +
        '<span class="tag">' + KIND_LABEL[kind] + '</span>' +
        '<h4>' + inline(e.title) + '</h4>' +
        '<div class="md">' + renderBlocks(e.lines) + '</div>' +
        '</article>';
    }).join('');
    return '<section class="day" id="day-' + d.date + '">' +
      '<h2 class="day-head">' + cnDate(d.date) +
      '<span class="wd">' + weekday(d.date) + '</span></h2>' +
      cards + '</section>';
  }).join('');

  var total = days.reduce(function (s, d) { return s + d.entries.length; }, 0);
  document.getElementById('log-latest').textContent = '最新 ' + shortDate(days[0].date);
  document.getElementById('log-count').textContent = '共 ' + days.length + ' 天 ' + total + ' 条';

  bindScrollSpy(days);
}

// 滚动时高亮当前日期；点日期平滑跳转
function bindScrollSpy(days) {
  var links = {};
  Array.prototype.forEach.call(document.querySelectorAll('#date-nav a'), function (a) {
    links[a.getAttribute('data-date')] = a;
  });
  var current = null;
  function highlight(id) {
    if (id === current) return;
    current = id;
    Object.keys(links).forEach(function (k) { links[k].classList.toggle('on', k === id); });
  }
  // 用「最后一个已经滚到标题线以上的日期」判定，比 IntersectionObserver 的固定观察带稳：
  // 观察带设窄会漏掉首屏第一个日期，设宽又会同时命中多天。
  function sync() {
    var line = 140;
    var hit = days[0].date;
    for (var i = 0; i < days.length; i++) {
      var el = document.getElementById('day-' + days[i].date);
      if (el && el.getBoundingClientRect().top <= line) hit = days[i].date;
    }
    highlight(hit);
  }
  window.addEventListener('scroll', sync, { passive: true });
  window.addEventListener('resize', sync);
  sync();
  // 内容由 JS 渲染，浏览器加载时页内锚点还不存在，带 #day-xxx 直接打开不会跳转。
  // 用 scrollTo 自己算偏移（-18 给出日期标题的呼吸位），并夹在文档可滚范围内，
  // scrollIntoView 在长列表末尾会算过界，滚出内容区变白屏。
  if (location.hash) {
    var target = document.getElementById(location.hash.slice(1));
    if (target) {
      var y = target.getBoundingClientRect().top + window.pageYOffset - 18;
      var maxY = document.documentElement.scrollHeight - window.innerHeight;
      window.scrollTo(0, Math.max(0, Math.min(y, maxY)));
      sync();
    }
  }
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') location.href = '/';
  });
}

async function init() {
  var body = document.getElementById('log-body');
  try {
    var res = await fetch('/api/changelog');
    var data = await res.json();
    if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
    var days = parseChangelog(data.text);
    if (!days.length) {
      body.innerHTML = '<span class="hint">CHANGELOG.md 里还没有 ## 日期 / ### 条目</span>';
      return;
    }
    render(days);
    document.getElementById('log-foot').textContent =
      '文件更新于 ' + (data.updated_at || '—') + ' · ' + (data.size / 1024).toFixed(1) + ' KB';
  } catch (err) {
    body.innerHTML = '<span class="hint">加载失败：' + escapeHtml(err.message) + '</span>';
    document.getElementById('app-error').textContent = '加载更新日志失败：' + err.message;
  }

  // 版本号只有 app.py 一个来源；health 挂了不影响日志正文
  try {
    var h = await fetch('/api/health');
    var hd = await h.json();
    if (h.ok && hd.version) {
      document.getElementById('log-ver').textContent = 'v' + hd.version;
    }
  } catch (e) { /* 静默：版本只是装饰 */ }
}

init();
