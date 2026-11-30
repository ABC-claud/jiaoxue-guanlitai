/* 课程目录页：专题卡片折叠 + 二级分组 + 条目增删改 */
const JSON_HEADERS = { 'Content-Type': 'application/json' };

const state = {
  catalog: null,
  q: '',
  collapsed: {},                   // {topicId: true}，折叠状态仅存内存
  groups: {},                      // {"tid::grp": true}，折叠状态仅存内存
  editing: null                    // {mode:'create'|'edit', cid, topic_id}
};

function escapeHtml(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

/* 先按原文切段再逐段转义，避免转义改变长度后高亮位置错乱 */
function highlight(raw, q) {
  const text = String(raw == null ? '' : raw);
  if (!q) return escapeHtml(text);
  const lower = text.toLowerCase();
  let out = '', i = 0, idx;
  while ((idx = lower.indexOf(q, i)) !== -1) {
    out += escapeHtml(text.slice(i, idx)) +
      '<mark>' + escapeHtml(text.slice(idx, idx + q.length)) + '</mark>';
    i = idx + q.length;
  }
  return out + escapeHtml(text.slice(i));
}

async function api(url, opts) {
  const res = await fetch(url, opts);
  let data;
  try {
    data = await res.json();
  } catch (e) {
    throw new Error('返回不是合法 JSON（HTTP ' + res.status + '）');
  }
  if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
  return data;
}

function showError(err) {
  document.getElementById('app-error').textContent = err ? ('操作失败：' + (err.message || err)) : '';
}
function showOk(msg) {
  const el = document.getElementById('app-ok');
  el.textContent = msg || '';
  if (msg) setTimeout(function () { el.textContent = ''; }, 2500);
}

/* ---------- 取数 ---------- */
async function loadCatalog() {
  state.catalog = await api('/api/course-catalog');
}

/* ---------- 渲染 ---------- */
function filterTopic(t, q) {
  const hit = function (it) {
    return (it.name + ' ' + (it.content || '')).toLowerCase().indexOf(q) >= 0;
  };
  const groups = t.groups
    .map(function (g) { return { name: g.name, items: g.items.filter(hit) }; })
    .filter(function (g) { return g.items.length; });
  const loose = t.loose.filter(hit);
  let count = loose.length;
  groups.forEach(function (g) { count += g.items.length; });
  return { id: t.id, name: t.name, count: count, groups: groups, loose: loose };
}

function itemHtml(it, q) {
  // 标准内容被学习记录覆盖过：条目下多一行小字 + 撤销入口，其余布局不动。
  const updated = it.content_updated_at ? String(it.content_updated_at) : '';
  return '<div class="item' + (updated ? ' has-update' : '') + '" data-cid="' + it.id + '">' +
    '<span class="nm">' + highlight(it.name, q) + '</span>' +
    (it.content ? '<span class="ct">' + highlight(it.content, q) + '</span>' : '') +
    '<span class="acts">' +
      '<button type="button" data-item-edit="' + it.id + '">改</button>' +
      '<button type="button" class="danger" data-item-del="' + it.id + '">删</button>' +
    '</span>' +
    (updated ? '<div class="adopted-line"><span>标准内容于 ' +
      escapeHtml(updated) + ' 被学习记录更新</span>' +
      '<button type="button" data-item-revert="' + it.id + '">撤销</button></div>' : '') +
    '</div>';
}

function topicHtml(t, q, totalInTopic) {
  const tid = t.id;
  const isOrphan = tid === 0;
  const collapsed = !q && state.collapsed[tid];
  const headCls = collapsed ? 'topic-card collapsed' : 'topic-card';
  let body = '';

  t.groups.forEach(function (g) {
    const key = tid + '::' + g.name;
    const gCollapsed = !q && state.groups[key];
    body += '<div class="grp' + (gCollapsed ? ' collapsed' : '') + '" data-grp="' + g.name + '"' +
      ' data-grp-topic="' + tid + '">' +
      '<div class="grp-head" data-grp-toggle="1">' +
        '<button type="button" class="fold-ic">▾</button>' +
        '<strong>' + highlight(g.name, q) + '</strong>' +
        '<span class="cnt">' + g.items.length + ' 条</span>' +
        '<span class="grp-acts">' +
          '<button type="button" data-grp-rename="1">改名</button>' +
          '<button type="button" class="danger" data-grp-clear="1" title="取消分组，条目保留">拆组</button>' +
        '</span>' +
      '</div>' +
      '<div class="grp-body">' + g.items.map(function (it) { return itemHtml(it, q); }).join('') + '</div>' +
      '</div>';
  });

  if (t.loose.length) {
    body += t.loose.map(function (it) { return itemHtml(it, q); }).join('');
  }

  return '<section class="' + headCls + '" data-tid="' + tid + '">' +
    '<div class="topic-head" data-topic-toggle="1">' +
      '<button type="button" class="fold-ic">▾</button>' +
      '<h2>' + highlight(t.name, q) + '</h2>' +
      '<span class="cnt">' + t.count + ' 条' +
        (q && totalInTopic > t.count ? ' / 共 ' + totalInTopic + ' 条' : '') + '</span>' +
      (isOrphan ? '<span class="cnt">（专题已删或未归属，可「改」到别的专题）</span>' : '') +
      '<span class="topic-acts">' +
        (isOrphan ? '' :
          '<button type="button" data-topic-rename="1">改名</button>' +
          '<button type="button" class="danger" data-topic-del="1">删专题</button>') +
        '<button type="button" data-add-item="1">+ 条目</button>' +
      '</span>' +
    '</div>' +
    '<div class="topic-body">' +
      (body || '<div class="empty">这个专题还没有课程，点右上「+ 条目」加一条。</div>') +
    '</div></section>';
}

function render() {
  const box = document.getElementById('catalog-box');
  const cat = state.catalog;
  if (!cat) return;
  const q = state.q;
  let html = '', shown = 0, topicShown = 0;

  cat.topics.forEach(function (t) {
    if (!q) {
      html += topicHtml(t, '', t.count);
      shown += t.count;
      topicShown += 1;
      return;
    }
    const f = filterTopic(t, q);
    if (!f.count) return;
    html += topicHtml(f, q, t.count);
    shown += f.count;
    topicShown += 1;
  });

  if (!html) {
    html = '<div class="card"><div class="empty">' +
      (q ? '没有匹配「' + escapeHtml(q) + '」的课程。' : '课程目录还是空的，先在上面新增一个专题。') +
      '</div></div>';
  }
  box.innerHTML = html;

  const stat = document.getElementById('stat-line');
  stat.textContent = q
    ? '搜索「' + q + '」：匹配 ' + shown + ' 条，分布在 ' + topicShown + ' 个专题'
    : '共 ' + cat.topics.length + ' 个专题 · ' + cat.total + ' 条课程';
}

/* ---------- 折叠 ---------- */
function toggleTopic(tid) {
  if (state.collapsed[tid]) delete state.collapsed[tid];
  else state.collapsed[tid] = true;
  render();
}

function toggleGroup(tid, grp) {
  const key = tid + '::' + grp;
  if (state.groups[key]) delete state.groups[key];
  else state.groups[key] = true;
  render();
}

function setAllCollapsed(flag) {
  state.collapsed = {};
  state.groups = {};
  if (flag && state.catalog) {
    state.catalog.topics.forEach(function (t) { state.collapsed[t.id] = true; });
  }
  render();
}

/* ---------- 专题改名 / 删除 ---------- */
function startTopicRename(tid) {
  const card = document.querySelector('.topic-card[data-tid="' + tid + '"]');
  if (!card) return;
  const h2 = card.querySelector('.topic-head h2');
  const old = h2.textContent;
  h2.innerHTML = '<input class="rename-input" maxlength="40" style="font:inherit;width:240px">';
  const input = h2.querySelector('input');
  input.value = old;
  input.focus();
  input.select();
  let finished = false;   // Enter 之后 render 会把 input 摘掉并触发 blur，别让改两次
  const done = async function (commit) {
    if (finished) return;
    finished = true;
    if (!commit) { render(); return; }
    const name = input.value.trim();
    if (!name || name === old) { render(); return; }
    try {
      await api('/api/course-topics/' + tid, {
        method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify({ name: name })
      });
      await loadCatalog();
      render();
      showOk('专题已改名：' + name);
    } catch (err) { showError(err); render(); }
  };
  input.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); done(true); }
    if (e.key === 'Escape') done(false);
  });
  input.addEventListener('blur', function () { done(true); });
}

async function deleteTopic(tid) {
  const card = document.querySelector('.topic-card[data-tid="' + tid + '"]');
  const name = card ? card.querySelector('h2').textContent : ('#' + tid);
  if (!window.confirm('删除专题「' + name + '」？\n专题下还有课程时会被拒绝，需先清空条目。')) return;
  try {
    await api('/api/course-topics/' + tid, { method: 'DELETE' });
    delete state.collapsed[tid];
    await loadCatalog();
    render();
    showOk('专题「' + name + '」已删除');
  } catch (err) { showError(err); }
}

/* ---------- 分组改名 / 拆组 ---------- */
function startGroupRename(tid, grp) {
  const el = document.querySelector('.grp[data-grp-topic="' + tid + '"][data-grp="' +
    grp.replace(/"/g, '\\"') + '"]');
  if (!el) return;
  const strong = el.querySelector('.grp-head strong');
  const old = strong.textContent;
  strong.innerHTML = '<input class="rename-input" maxlength="40" style="font:inherit;width:180px">';
  const input = strong.querySelector('input');
  input.value = old;
  input.focus();
  input.select();
  let finished = false;
  const done = async function (commit) {
    if (finished) return;
    finished = true;
    if (!commit) { render(); return; }
    const name = input.value.trim();
    if (name === old) { render(); return; }
    try {
      await api('/api/course-groups', {
        method: 'PUT', headers: JSON_HEADERS,
        body: JSON.stringify({ topic_id: tid, from: old, to: name })
      });
      await loadCatalog();
      render();
      showOk(name ? ('分组已改名：' + name) : ('已取消分组「' + old + '」，条目保留在专题里'));
    } catch (err) { showError(err); render(); }
  };
  input.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); done(true); }
    if (e.key === 'Escape') done(false);
  });
  input.addEventListener('blur', function () { done(true); });
}

async function clearGroup(tid, grp) {
  if (!window.confirm('把「' + grp + '」这个分组拆掉？\n组内课程不会被删，会回到专题的平铺层。')) return;
  try {
    await api('/api/course-groups', {
      method: 'PUT', headers: JSON_HEADERS,
      body: JSON.stringify({ topic_id: tid, from: grp, to: '' })
    });
    await loadCatalog();
    render();
    showOk('已拆分组「' + grp + '」');
  } catch (err) { showError(err); }
}

/* ---------- 条目弹层 ---------- */
function openItemModal(mode, cid, topicId) {
  state.editing = { mode: mode, cid: cid || null };
  document.getElementById('item-modal-title').textContent =
    mode === 'create' ? '新增课程条目' : '修改课程条目';
  document.getElementById('item-error').textContent = '';

  const sel = document.getElementById('it-topic');
  const cat = state.catalog;
  sel.innerHTML = '<option value="">未分类</option>' + cat.topics
    .filter(function (t) { return t.id !== 0; })
    .map(function (t) {
      return '<option value="' + t.id + '">' + escapeHtml(t.name) + '</option>';
    }).join('');

  const nameEl = document.getElementById('it-name');
  const grpEl = document.getElementById('it-grp');
  const contentEl = document.getElementById('it-content');

  if (mode === 'create') {
    nameEl.value = '';
    contentEl.value = '';
    sel.value = topicId ? String(topicId) : '';
    grpEl.value = '';
  } else {
    const it = findItem(cid);
    if (!it) return;
    nameEl.value = it.name;
    contentEl.value = it.content || '';
    sel.value = it.topic_id ? String(it.topic_id) : '';
    grpEl.value = it.grp || '';
  }
  refreshGroupOptions(sel.value ? Number(sel.value) : null);

  document.getElementById('item-mask').hidden = false;
  nameEl.focus();
  nameEl.select();
}

function findItem(cid) {
  const cat = state.catalog;
  const all = [];
  cat.topics.forEach(function (t) {
    t.loose.forEach(function (it) { all.push(it); });
    t.groups.forEach(function (g) { g.items.forEach(function (it) { all.push(it); }); });
  });
  return all.filter(function (it) { return it.id === Number(cid); })[0];
}

/* 分组输入框的候选来自当前选中专题，避免把 A 专题的分组名写到 B 专题 */
function refreshGroupOptions(topicId) {
  const dl = document.getElementById('grp-options');
  const cat = state.catalog;
  const t = cat.topics.filter(function (x) { return x.id === topicId; })[0];
  const names = t ? t.groups.map(function (g) { return g.name; }) : [];
  dl.innerHTML = names.map(function (n) {
    return '<option value="' + escapeHtml(n) + '"></option>';
  }).join('');
}

function closeItemModal() {
  document.getElementById('item-mask').hidden = true;
  state.editing = null;
}

async function saveItem() {
  if (!state.editing) return;
  const errEl = document.getElementById('item-error');
  const name = document.getElementById('it-name').value.trim();
  if (!name) { errEl.textContent = '条目名称不能为空'; return; }
  const topicVal = document.getElementById('it-topic').value;
  const body = {
    name: name,
    content: document.getElementById('it-content').value,
    topic_id: topicVal === '' ? null : Number(topicVal),
    grp: document.getElementById('it-grp').value.trim()
  };
  try {
    if (state.editing.mode === 'create') {
      await api('/api/courses', { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(body) });
      showOk('已新增：' + name);
    } else {
      await api('/api/courses/' + state.editing.cid, {
        method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify(body)
      });
      showOk('已保存：' + name);
    }
    closeItemModal();
    await loadCatalog();
    if (body.topic_id) delete state.collapsed[body.topic_id];
    render();
  } catch (err) {
    errEl.textContent = err.message;
  }
}

async function deleteItem(cid) {
  const it = findItem(cid);
  const label = it ? it.name : ('#' + cid);
  if (!window.confirm('删除课程条目「' + label + '」？\n只从目录里删掉，已录的学习记录不受影响。')) return;
  try {
    await api('/api/courses/' + cid, { method: 'DELETE' });
    await loadCatalog();
    render();
    showOk('已删除：' + label);
  } catch (err) { showError(err); }
}

/* 撤销学习记录对标准内容的那次覆盖：回到上一版（只有一版，撤销后不能再撤） */
async function revertItem(cid) {
  const it = findItem(cid);
  const label = it ? it.name : ('#' + cid);
  try {
    await api('/api/courses/' + cid + '/revert', { method: 'POST' });
    await loadCatalog();
    render();
    showOk('已撤销：《' + label + '》的标准内容回到上一版');
  } catch (err) { showError(err); }
}

/* ---------- 事件 ---------- */
function bindEvents() {
  const box = document.getElementById('catalog-box');

  box.addEventListener('click', function (e) {
    const card = e.target.closest('.topic-card');
    const grpEl = e.target.closest('.grp');
    const tid = card ? Number(card.getAttribute('data-tid')) : null;
    const gtopic = grpEl ? Number(grpEl.getAttribute('data-grp-topic')) : null;
    const gname = grpEl ? grpEl.getAttribute('data-grp') : null;

    if (e.target.closest('[data-topic-rename]')) { startTopicRename(tid); return; }
    if (e.target.closest('[data-topic-del]')) { deleteTopic(tid); return; }
    if (e.target.closest('[data-add-item]')) { openItemModal('create', null, tid); return; }
    if (e.target.closest('[data-grp-rename]')) { startGroupRename(gtopic, gname); return; }
    if (e.target.closest('[data-grp-clear]')) { clearGroup(gtopic, gname); return; }
    if (e.target.closest('[data-grp-toggle]')) { toggleGroup(gtopic, gname); return; }
    const editBtn = e.target.closest('[data-item-edit]');
    if (editBtn) { openItemModal('edit', Number(editBtn.getAttribute('data-item-edit')), null); return; }
    const delBtn = e.target.closest('[data-item-del]');
    if (delBtn) { deleteItem(Number(delBtn.getAttribute('data-item-del'))); return; }
    const revBtn = e.target.closest('[data-item-revert]');
    if (revBtn) { revertItem(Number(revBtn.getAttribute('data-item-revert'))); return; }
    // 点到标题栏空白处才折叠，点按钮不折叠
    if (e.target.closest('.topic-head') && !e.target.closest('.topic-acts')) {
      toggleTopic(tid);
    }
  });

  document.getElementById('catalog-search').addEventListener('input', function (e) {
    state.q = e.target.value.trim().toLowerCase();
    render();
  });
  document.getElementById('expand-all').addEventListener('click', function () { setAllCollapsed(false); });
  document.getElementById('collapse-all').addEventListener('click', function () { setAllCollapsed(true); });

  document.getElementById('topic-form').addEventListener('submit', async function (e) {
    e.preventDefault();
    const input = document.getElementById('topic-name');
    const name = input.value.trim();
    if (!name) return;
    try {
      const created = await api('/api/course-topics', {
        method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ name: name })
      });
      input.value = '';
      await loadCatalog();
      delete state.collapsed[created.id];
      render();
      showOk('已新增专题：' + name);
    } catch (err) { showError(err); }
  });

  document.getElementById('it-topic').addEventListener('change', function (e) {
    refreshGroupOptions(e.target.value === '' ? null : Number(e.target.value));
  });
  document.getElementById('item-save').addEventListener('click', saveItem);
  document.getElementById('item-cancel').addEventListener('click', closeItemModal);
  document.getElementById('item-mask').addEventListener('click', function (e) {
    if (e.target.id === 'item-mask') closeItemModal();
  });
  document.querySelector('#item-mask .modal').addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && e.target.tagName === 'INPUT') { e.preventDefault(); saveItem(); }
    if (e.key === 'Escape') closeItemModal();
  });
}

async function init() {
  bindEvents();
  try {
    await loadCatalog();
    render();
  } catch (err) { showError(err); }
}

init();
