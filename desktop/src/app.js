const { invoke } = window.__TAURI__.core;
const { getCurrentWebview } = window.__TAURI__.webview;
const { WebviewWindow } = window.__TAURI__.webviewWindow;
const $ = id => document.getElementById(id);

// The window has one state object, and every change runs through render(). Nothing
// is toggled from the event handler directly, so a slow reply cannot leave a button
// in the state the old one asked for.
const state = {
  root: null,        // project root, canonicalised by the backend
  name: '',
  tree: [],          // [{item, open, kids, loading, error}]
  selected: null,    // path highlighted in the tree
  view: 'empty',     // 'empty' | 'review' | 'text' | 'image'
  review: null,      // last generated review page, kept so you can come back to it
  wide: false,       // review page fills the window
  scanning: false,
  asking: false,
  hint: '',
  hintBad: false,
  agents: { list: [], selected: '', session: false },
  versions: null,    // workbench payload pulled from the last review page
  notes: { pending: 0, total: 0 }, // annotation counts reported by the review page
  restore: null,     // {label, command} shown in the versions pane; never executed here
  opSeq: 0,          // bumps on cancel/reset so a late reply is ignored
};

const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
};

const DOC_SUFFIXES = ['doc', 'docx', 'docm', 'pdf', 'xls', 'xlsx', 'ppt', 'pptx'];
const IMAGE_SUFFIXES = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp'];
const isDoc = item => !item.dir && DOC_SUFFIXES.includes(item.suffix.slice(1));
const isImage = item => !item.dir && IMAGE_SUFFIXES.includes(item.suffix.slice(1));

// A file in the app's temp folder is served through the asset protocol; a project
// path is not, so staged copies are the only files the preview loads by URL.
const assetUrl = path => 'http://asset.localhost/' + encodeURIComponent(path);

// A PDF is drawn by the WebView's own reader, which a page may not embed. One
// separate window holds it, replaced on every open so the file is never stale.
window.__pdf_open = async (name, staged) => {
  const label = 'pdf';
  try {
    const existing = await WebviewWindow.getByLabel(label);
    if (existing) await existing.destroy();
    const win = new WebviewWindow(label, {
      url: assetUrl(staged), title: name, width: 1100, height: 900,
    });
    return await new Promise(resolve => {
      win.once('tauri://created', () => resolve(true));
      win.once('tauri://error', e => {
        setHint('无法打开 ' + name + '：' + (e.payload ?? e), true);
        resolve(false);
      });
      setTimeout(() => resolve(true), 4000);
    });
  } catch (e) {
    setHint('无法打开 ' + name + '：' + e, true);
    return false;
  }
};

const IMAGE_DOC = '<!DOCTYPE html><style>html,body{height:100%;margin:0}body{display:grid;place-items:center;background:#F5F7FA}img{max-width:100%;max-height:100%;object-fit:contain}</style><body></body>';

// Text preview lives in the injected document, styled there: one message for the
// whole file, no inline style on this page for CSP to refuse.
const RAW_DOC = '<!DOCTYPE html><style>body{font:13px/1.65 "Consolas",monospace;white-space:pre-wrap;padding:18px 22px;margin:0;color:#1B2430;line-height:1.65}</style><body></body>';

const CHAT_INTRO = '把审阅意见写在这里交给本地 agent。它只看到你写的字，不会自己读历史版本。';

const fmt = size => {
  if (size == null) return '';
  if (size < 1024) return size + ' B';
  if (size < 1024 * 1024) return Math.round(size / 1024) + ' KB';
  return (size / 1024 / 1024).toFixed(1) + ' MB';
};

const errText = e => typeof e === 'string' ? e : JSON.stringify(e);

const TEXT_SUFFIXES = ['md', 'txt', 'tex', 'json', 'yaml', 'yml', 'csv', 'py'];
const isTextRel = rel => TEXT_SUFFIXES.includes((String(rel).split('.').pop() || '').toLowerCase());

// The review page embeds its own payload; the shell reads it back for the
// versions pane instead of scanning the project a second time.
function parsePayload(html) {
  const open = '<script id="workbench-data" type="application/json">';
  const start = html.indexOf(open);
  if (start < 0) return null;
  const from = start + open.length;
  const end = html.indexOf('</script>', from);
  if (end < 0) return null;
  try { return JSON.parse(html.slice(from, end)); } catch { return null; }
}

// A project-relative path from the payload joined onto the chosen root. Only
// used for reading and for printing a command the reader runs themselves.
function joinRoot(rel) {
  const sep = state.root.includes('\\') ? '\\' : '/';
  return state.root.replace(/[\\/]+$/, '') + sep + String(rel).replace(/[\\/]/g, sep);
}

// ---------------------------------------------------------------- render

function setHint(text, bad = false) {
  state.hint = text;
  state.hintBad = bad;
  render();
}

function render() {
  const opened = !!state.root;
  const hasReview = !!state.review;
  const showingReview = state.view === 'review';
  const busy = state.scanning || state.asking;

  $('projName').textContent = opened ? state.name : '打开论文项目';
  $('pathCrumbs').textContent = opened ? state.root : '未打开项目';
  $('pathCrumbs').title = opened ? state.root : '';
  $('treeMeta').textContent = opened ? `${state.tree.length} 项` : '';

  // The three steps read as a path, not as decoration: the current one is lit, and
  // finished ones keep a green number so you can see how far you are.
  const step = !opened ? 1 : !hasReview ? 2 : 3;
  for (const [id, n] of [['stepOpen', 1], ['stepScan', 2], ['stepAsk', 3]]) {
    const node = $(id);
    node.classList.toggle('on', n === step);
    node.classList.toggle('done', n < step);
    if (n === step) node.setAttribute('aria-current', 'step');
    else node.removeAttribute('aria-current');
  }

  $('scan').disabled = !opened || busy;
  $('scan').textContent = state.scanning ? '扫描中…'
    : !hasReview ? '生成审阅'
    : showingReview ? '重新生成' : '回到审阅';
  $('scan').title = hasReview ? '重新扫描 (Ctrl+R)' : '生成审阅页面';

  $('stop').hidden = !busy;
  $('expand').hidden = !showingReview || busy;
  $('expand').textContent = state.wide ? '还原' : '放大';
  $('handoff').hidden = !showingReview || busy;
  $('handoff').disabled = !showingReview || busy;
  $('handoff').textContent = state.notes.pending
    ? `批注交给 Agent (${state.notes.pending})`
    : '批注交给 Agent';
  $('tabVersions').disabled = !state.versions;
  $('ask').classList.toggle('tall', $('ask').value.length > 180);
  document.body.classList.toggle('wide', state.wide && showingReview);
  $('spinner').hidden = !busy;
  $('statusText').textContent = state.scanning ? '正在扫描项目' : state.asking ? 'agent 工作中' : '';
  $('progress').hidden = !busy;

  $('hint').textContent = state.hint;
  $('stageBar').classList.toggle('bad', state.hintBad);
  $('hint').title = state.hint;

  $('refreshTree').disabled = !opened || busy;
  $('placeholderPick').hidden = opened;

  // The agent list arrives after the first paint, so an empty list means "not
  // known yet" rather than "missing"; only a known-missing agent blocks sending.
  const chosen = state.agents.list.find(a => a.name === state.agents.selected);
  const agentKnown = state.agents.list.length > 0;
  const agentMissing = agentKnown && !(chosen && chosen.available);
  const sendable = opened && !state.asking && !agentMissing && $('ask').value.trim().length > 0;
  $('send').disabled = !sendable;
  $('cancelAsk').hidden = !state.asking;
  $('clearChat').disabled = state.asking;
  $('note').textContent = state.asking
    ? 'agent 工作中，点“停止”可中止'
    : !opened ? '先打开项目文件夹'
    : agentMissing ? '选中的 agent 没装好，换一个或点“检查”'
    : !hasReview ? '还没生成审阅页面，agent 也能直接用'
    : '';
  $('note').classList.toggle('warn', agentMissing);
  for (const chip of document.querySelectorAll('.chip')) chip.disabled = !opened || state.asking || agentMissing;
  $('chipNotes').disabled = !opened || state.asking || agentMissing || !hasReview;
}

// ---------------------------------------------------------------- tree

function flatten(nodes, depth = 0, out = []) {
  for (const node of nodes) {
    out.push({ node, depth });
    if (node.open && node.kids) flatten(node.kids, depth + 1, out);
  }
  return out;
}

function renderTree() {
  const box = $('list');
  box.textContent = '';
  if (!state.tree.length) {
    box.append(el('div', 'empty-tree', state.root
      ? '这个文件夹里没有可显示的子项。'
      : '还没有打开项目。'));
    return;
  }
  for (const { node, depth } of flatten(state.tree)) {
    const item = node.item;
    const row = el('div', 'row' + (item.dir ? ' dir' : '') + (node.error ? ' err' : '') + (node.loading ? ' loading' : ''));
    row.classList.add('d' + Math.min(depth, 12));
    row.title = item.path;
    if (state.selected === item.path) row.classList.add('sel');
    row.append(el('span', 'caret', item.dir ? (node.loading ? '·' : node.open ? '▾' : '▸') : ''));
    row.append(el('span', 'name', item.name));
    if (isDoc(item)) row.append(el('span', 'open-in', '↪'));
    else if (!item.dir) row.append(el('span', 'size', fmt(item.size)));
    row.onclick = () => item.dir ? toggle(node) : openEntry(item);
    box.append(row);
  }
}

async function toggle(node) {
  if (node.loading) return;
  if (node.open) {
    node.open = false;
    renderTree();
    return;
  }
  node.loading = true;
  node.error = false;
  renderTree();
  try {
    node.kids = (await invoke('list_dir', { path: node.item.path })).map(item => ({ item }));
    node.open = true;
  } catch (e) {
    node.error = true;
    setHint(errText(e), true);
  }
  node.loading = false;
  renderTree();
}

function resetChat() {
  const box = $('messages');
  box.textContent = '';
  box.append(el('div', 'msg sys', CHAT_INTRO));
}

function resetProject(loaded) {
  // Opening another project drops the old page and the old conversation: a review
  // or a reply under a new folder name would read as if it belonged to that folder.
  // Any scan or agent turn still running belongs to the old project and is cancelled.
  state.opSeq++;
  invoke('cancel_op').catch(() => {});
  Object.assign(state, {
    root: loaded.root, name: loaded.name, tree: loaded.children.map(item => ({ item })),
    selected: null, view: 'empty', review: null, wide: false, scanning: false, asking: false,
    versions: null, notes: { pending: 0, total: 0 }, restore: null,
  });
  if (!$('paneVersions').hidden) selectPane('files');
  resetChat();
  showPlaceholder('已打开 ' + loaded.name, '点“生成审阅”看版本脉络与对比，或点左侧文件查看内容。');
  renderTree();
  setHint('已打开项目 · 点“生成审阅”或 Ctrl+R');
}

// ---------------------------------------------------------------- middle pane

// The outline belongs to the review page; when another kind of file fills the
// middle pane the old headings would scroll a document that is no longer shown.
function clearOutline() {
  $('outline').textContent = '';
  $('outlineCount').textContent = '';
  $('tabOutline').disabled = true;
  if (!$('paneOutline').hidden) selectPane('files');
}

function selectPane(name) {
  for (const t of document.querySelectorAll('.tab')) {
    const on = t.dataset.pane === name;
    t.classList.toggle('on', on);
    t.setAttribute('aria-selected', on ? 'true' : 'false');
  }
  $('paneFiles').hidden = name !== 'files';
  $('paneOutline').hidden = name !== 'outline';
  $('paneVersions').hidden = name !== 'versions';
  if (name === 'outline' && !$('outline').childElementCount) indexOutline();
  if (name === 'versions') renderVersions();
}

function showPlaceholder(title, body) {
  clearOutline();
  $('placeholderTitle').textContent = title;
  $('placeholderBody').textContent = body;
  $('placeholderPick').hidden = !!state.root;
  $('placeholder').hidden = false;
  const p = $('preview');
  p.hidden = true;
  p.onload = null;
  p.removeAttribute('srcdoc');
}

async function openEntry(item) {
  if (isDoc(item)) return openDocument(item);
  if (isImage(item)) return openImage(item);
  return openFile(item);
}

async function openFile(item) {
  try {
    const text = await invoke('read_text', { path: item.path });
    state.selected = item.path;
    state.view = 'text';
    state.wide = false;
    clearOutline();
    const p = $('preview');
    $('placeholder').hidden = true;
    p.hidden = false;
    p.onload = () => { p.contentDocument.body.textContent = text.content; };
    p.srcdoc = RAW_DOC;
    renderTree();
    setHint(text.truncated
      ? `${text.name} · 只显示前 200 KB（原文件 ${fmt(text.size)}）`
      : `${text.name} · ${fmt(text.size)}`);
  } catch (e) {
    setHint(errText(e), true);
  }
}

async function openImage(item) {
  // Images are not text; stage a copy and load it through the asset protocol, so
  // the preview stays inside the app instead of starting a photo program.
  try {
    const staged = await invoke('staged_copy', { path: item.path });
    state.selected = item.path;
    state.view = 'image';
    state.wide = false;
    clearOutline();
    const p = $('preview');
    $('placeholder').hidden = true;
    p.hidden = false;
    p.onload = () => {
      const doc = p.contentDocument;
      if (!doc) return;
      doc.body.textContent = '';
      const img = doc.createElement('img');
      img.src = assetUrl(staged);
      img.alt = item.name;
      doc.body.append(img);
    };
    p.srcdoc = IMAGE_DOC;
    renderTree();
    setHint(item.name + ' · 图片预览');
  } catch (e) {
    setHint(errText(e), true);
  }
}

async function openDocument(item) {
  // Word, sheets, slides and PDFs open beside this window; whatever the middle pane
  // shows (the review page, a text file) stays where it is.
  try {
    const opened = await invoke('open_document', { path: item.path });
    state.selected = item.path;
    if (opened.view) {
      const ok = await window.__pdf_open(opened.name, opened.view);
      if (ok) setHint(opened.name + ' · 已在独立窗口打开');
    } else {
      setHint(opened.name + ' · 已交给系统程序打开');
    }
    renderTree();
  } catch (e) {
    setHint(errText(e), true);
  }
}

// The review page is kept in memory after a scan, so switching to a text file and
// back does not pay for another scan.
function showReview(hint = '审阅页面 · Ctrl+R 可以重扫', bad = false, view = null) {
  if (!state.review) return;
  state.view = 'review';
  state.selected = null;
  state.wide = false;
  const p = $('preview');
  $('placeholder').hidden = true;
  p.hidden = false;
  p.onload = () => {
    indexOutline();
    if (view) switchReviewView(view);
  };
  p.srcdoc = state.review;
  renderTree();
  if (state.versions && !$('paneVersions').hidden) renderVersions();
  setHint(hint, bad);
}

const REVIEW_VIEW_LABEL = { review: '文稿审阅', figures: '图件演进', timeline: '历代脉络', files: '文件与归档' };

function switchReviewView(view) {
  const spv = $('preview').contentWindow && $('preview').contentWindow.__spv;
  if (spv && spv.showView) spv.showView(view);
}

// The versions pane reads the payload embedded in the review page; its shortcuts
// jump straight to that page's own figures/timeline views instead of a second copy.
function openReviewView(view) {
  if (!state.review) return;
  const label = REVIEW_VIEW_LABEL[view] || view;
  if (state.view === 'review' && $('preview').contentWindow && $('preview').contentWindow.__spv) {
    switchReviewView(view);
    setHint('已切到审阅页 · ' + label);
    return;
  }
  showReview('已切到审阅页 · ' + label, false, view);
}

async function buildReview() {
  if (!state.root || state.scanning) return;
  const seq = ++state.opSeq;
  state.scanning = true;
  state.selected = null;
  state.wide = false;
  setHint('正在扫描…');
  try {
    const r = await invoke('build_review', { preempt: true });
    if (seq !== state.opSeq) return;
    state.scanning = false;
    state.review = r.html;
    state.versions = parsePayload(r.html);
    state.restore = null;
    showReview('审阅页面已生成 · Ctrl+R 可以重扫');
  } catch (e) {
    if (seq !== state.opSeq) return;
    state.scanning = false;
    if (state.review) {
      showReview('重新扫描失败，仍在显示上一次的审阅页：' + errText(e), true);
    } else {
      state.view = 'empty';
      setHint('扫描失败：' + errText(e), true);
    }
  }
}

function outlineOf(doc) {
  const nodes = [...doc.querySelectorAll('h1, h2, h3, .chapter, .sec')];
  const out = [];
  for (const n of nodes.slice(0, 200)) {
    const label = (n.textContent || '').trim().replace(/\s+/g, ' ');
    if (label) out.push({ label, level: Number(n.tagName.slice(1)) || 3, node: n });
  }
  return out;
}

// The review page already has its own chapter rail; the outline tab mirrors the
// document's headings so a reader can jump without hunting in the page.
function indexOutline() {
  const doc = $('preview').contentDocument;
  const box = $('outline');
  box.textContent = '';
  const heads = outlineOf(doc ?? document);
  $('tabOutline').disabled = heads.length === 0;
  $('outlineCount').textContent = heads.length ? heads.length + ' 节' : '';
  if (!heads.length) {
    box.append(el('div', 'empty-tree', '这份页面里没有识别到章节标题。'));
    return;
  }
  for (const h of heads) {
    const row = el('div', 'row d' + Math.min(Math.max(h.level - 1, 0), 2));
    row.append(el('span', 'name', h.label));
    row.onclick = () => h.node.scrollIntoView({ block: 'start', behavior: 'smooth' });
    box.append(row);
  }
}

// ---------------------------------------------------------------- versions

function previewRel(rel) {
  if (!isTextRel(rel)) {
    setHint(rel + ' · 这类文件不能按文本预览', true);
    return;
  }
  openFile({ path: joinRoot(rel), name: String(rel).split(/[\\/]/).pop() });
}

function restoreCommand(ms, v) {
  const q = s => "'" + String(s).replace(/'/g, "''") + "'";
  const curr = joinRoot(ms.curr_rel);
  const old = joinRoot(v.rel_path);
  return `Copy-Item -LiteralPath ${q(curr)} -Destination ${q(curr + '.before-restore.bak')}; Copy-Item -LiteralPath ${q(old)} -Destination ${q(curr)} -Force`;
}

function renderVersions() {
  const box = $('versions');
  box.textContent = '';
  const data = state.versions;
  if (!data) {
    $('versionsCount').textContent = '';
    box.append(el('div', 'empty-tree', '生成审阅后，这里会列出各版稿件和历代脉络。'));
    return;
  }
  const manuscripts = data.manuscripts || [];
  const timeline = data.timeline || [];
  const archives = data.archives || [];
  $('versionsCount').textContent = manuscripts.reduce((n, ms) => n + (ms.all_versions || []).length, 0) + ' 版';

  const quick = el('div', 'ver-shortcuts');
  quick.append(el('span', 'muted', '在审阅页打开'));
  for (const view of ['figures', 'timeline', 'files']) {
    const b = el('button', 'ghost ver-shortcut', REVIEW_VIEW_LABEL[view]);
    b.title = '切到审阅页的“' + REVIEW_VIEW_LABEL[view] + '”';
    b.onclick = () => openReviewView(view);
    quick.append(b);
  }
  box.append(quick);

  if (state.restore) {
    const card = el('div', 'restore-card');
    card.append(el('div', 'restore-title', '恢复：' + state.restore.label));
    card.append(el('p', '', '应用不会改项目文件。复制命令后自己在终端执行：先把当前稿备份成 .bak，再用所选版本覆盖当前稿。'));
    card.append(el('pre', 'restore-cmd', state.restore.command));
    const bar = el('div', 'restore-bar');
    const copy = el('button', 'primary', '复制命令');
    copy.onclick = async () => {
      try {
        await navigator.clipboard.writeText(state.restore.command);
        copy.textContent = '已复制';
      } catch {
        copy.textContent = '复制失败';
      }
    };
    const close = el('button', 'ghost', '关闭');
    close.onclick = () => { state.restore = null; renderVersions(); };
    bar.append(copy, close);
    card.append(bar);
    box.append(card);
  }

  for (const ms of manuscripts) {
    const group = el('div', 'ver-group');
    group.append(el('div', 'ver-head', (ms.label || ms.lang || '稿件') + ' · 当前 ' + (ms.curr_name || ms.curr_rel || '')));
    for (const v of ms.all_versions || []) {
      const row = el('div', 'row ver' + (v.is_current ? ' cur' : ''));
      row.append(el('span', 'ver-tag', v.version_label || v.name || ''));
      row.append(el('span', 'name', v.title || v.display_label || v.name || ''));
      row.title = v.rel_path || '';
      if (v.is_current) {
        row.append(el('span', 'badge', '当前'));
      } else {
        const btn = el('button', 'ghost ver-restore', '恢复…');
        btn.title = '生成恢复命令（不直接改项目文件）';
        btn.onclick = e => {
          e.stopPropagation();
          state.restore = {
            label: (v.version_label || v.name || '') + ' → ' + (ms.curr_name || ms.curr_rel || ''),
            command: restoreCommand(ms, v),
          };
          renderVersions();
          setHint('已生成恢复命令：复制后自行在终端执行，应用不会写项目文件');
        };
        row.append(btn);
      }
      row.onclick = () => previewRel(v.rel_path);
      group.append(row);
    }
    box.append(group);
  }

  if (timeline.length) {
    const group = el('div', 'ver-group');
    group.append(el('div', 'ver-head', '历代脉络'));
    for (const t of timeline) {
      const row = el('div', 'row ver');
      row.append(el('span', 'ver-tag', t.version || ''));
      row.append(el('span', 'name', (t.date ? t.date + ' · ' : '') + (t.title || t.summary || '')));
      row.title = [t.summary, t.comparison && t.comparison.pair_label].filter(Boolean).join(' · ');
      const to = t.comparison && t.comparison.to_rel;
      if (to) row.onclick = () => previewRel(to);
      group.append(row);
    }
    box.append(group);
  }

  if (archives.length) {
    const group = el('div', 'ver-group');
    group.append(el('div', 'ver-head', '归档建议（应用不动这些文件）'));
    for (const a of archives) {
      const row = el('div', 'row ver');
      row.append(el('span', 'name', a.rel_path || a.name || ''));
      row.append(el('span', 'size', [a.category, a.size].filter(Boolean).join(' · ')));
      row.title = a.rel_path || '';
      if (isTextRel(a.rel_path || a.name || '')) row.onclick = () => previewRel(a.rel_path || a.name);
      group.append(row);
    }
    box.append(group);
  }
}

// ---------------------------------------------------------------- agent

async function refreshAgents() {
  try {
    const s = await invoke('agents');
    state.agents = { list: s.agents, selected: s.selected, session: s.session };
    const sel = $('agent');
    sel.textContent = '';
    for (const a of s.agents) {
      const miss = (a.missing && a.missing.length) ? a.missing.join('、') : '';
      const o = el('option', '', a.name + (a.available ? '' : '（缺 ' + (miss || '命令') + '）'));
      o.value = a.name;
      o.disabled = !a.available;
      if (a.name === s.selected) o.selected = true;
      sel.append(o);
    }
    const chosen = s.agents.find(a => a.name === s.selected);
    sel.title = chosen ? chosen.command + (chosen.note ? ' · ' + chosen.note : '') : '';
    $('agentDot').className = 'dot ' + (chosen && chosen.available ? (s.session ? 'ok' : '') : 'bad');
    const miss = chosen && chosen.missing && chosen.missing.length ? chosen.missing.join('、') : '';
    $('agentState').textContent = s.session ? '会话已建立'
      : chosen && chosen.available ? (chosen.note || '点发送时连接')
      : '缺 ' + (miss || '命令行工具');
  } catch {
    $('agentState').textContent = '检查失败';
    $('agentDot').className = 'dot bad';
  }
  render();
}

function bubble(cls, text) {
  const b = el('div', 'msg ' + cls, text);
  $('messages').append(b);
  $('messages').scrollTop = 1e9;
  return b;
}

// A long message (a handed-off checklist, a full report) should not push the
// composer off screen: fold it after a few lines and let the reader open it in place.
function fillBubble(b, text) {
  b.append(el('div', 'body', text));
  if (text.length > 600 || text.split('\n').length > 14) {
    b.classList.add('long');
    const more = el('button', 'ghost more', '展开全文');
    more.onclick = () => {
      const open = b.classList.toggle('open');
      more.textContent = open ? '收起' : '展开全文';
    };
    b.append(more);
  }
}

async function sendAsk() {
  const text = $('ask').value.trim();
  if (!text || !state.root || state.asking) return;
  const seq = ++state.opSeq;
  $('ask').value = '';
  fillBubble(bubble('user', ''), text);
  state.asking = true;
  render();
  const pending = bubble('sys', 'agent 正在工作…');
  try {
    const r = await invoke('ask', { text });
    pending.remove();
    if (seq !== state.opSeq) return;
    if (r.ok) {
      const reply = r.text || '(没有文字回复)';
      const b = bubble('agent', '');
      fillBubble(b, reply);
      if (r.tools && r.tools.length) {
        const tools = [...new Set(r.tools)];
        const box = el('div', 'tools');
        box.append(el('div', 'muted', '本次用到：'));
        for (const t of tools.slice(0, 12)) box.append(el('div', '', '· ' + t));
        if (tools.length > 12) box.append(el('div', 'muted', `… 另有 ${tools.length - 12} 项`));
        b.append(box);
      }
      if (r.tools && r.tools.some(t => t.startsWith('edit:'))) {
        state.hint = 'agent 已改稿 · 点“重新生成”查看批注回执';
        state.hintBad = false;
      }
      const copy = el('button', 'ghost copy', '复制');
      copy.onclick = async () => {
        try {
          await navigator.clipboard.writeText(reply);
          copy.textContent = '已复制';
        } catch {
          copy.textContent = '复制失败';
        }
        setTimeout(() => { copy.textContent = '复制'; }, 1200);
      };
      b.append(copy);
      $('messages').scrollTop = 1e9;
    } else {
      bubble('err', '失败：' + r.error);
    }
  } catch (e) {
    pending.remove();
    if (seq !== state.opSeq) return;
    bubble('err', '失败：' + errText(e));
  }
  state.asking = false;
  refreshAgents();
  render();
}

function fillComposer(markdown, count) {
  if (!count) {
    setHint('没有待处理批注：先在审阅页划词或整段写批注', true);
    return;
  }
  const ask = $('ask');
  ask.value = markdown;
  ask.focus();
  ask.scrollTop = 0;
  state.hint = `已把 ${count} 条待处理批注放进对话框，检查后点发送`;
  state.hintBad = false;
  render();
}

// Pulls the pending annotations out of the review page (same-origin iframe) and
// puts them in the composer; the reader still decides when to send.
function handoff() {
  const frame = $('preview');
  let data = null;
  try {
    data = frame.contentWindow && frame.contentWindow.__spv ? frame.contentWindow.__spv.handoff() : null;
  } catch {}
  if (!data) {
    setHint('审阅页还没准备好，稍等或重新生成', true);
    return;
  }
  if (!data.count) {
    setHint(data.total ? '待处理批注为 0：已应用的批注会跳过' : '还没有批注：先在审阅页划词或整段写批注', true);
    return;
  }
  fillComposer(data.markdown, data.count);
}

async function cancelAll() {
  state.opSeq++;
  state.scanning = false;
  state.asking = false;
  render();
  await invoke('cancel_op').catch(() => {});
  setHint('已取消');
  refreshAgents();
}

// ---------------------------------------------------------------- wiring

async function pickFolder() {
  const picked = await invoke('pick_folder');
  if (!picked) return;
  try {
    resetProject(await invoke('load_folder', { path: picked }));
  } catch (e) {
    setHint(errText(e), true);
  }
}

async function onScanClick() {
  if (state.review && state.view !== 'review') {
    showReview();
    return;
  }
  await buildReview();
}

$('pick').onclick = pickFolder;
$('scan').onclick = onScanClick;
$('stop').onclick = cancelAll;
$('cancelAsk').onclick = cancelAll;
$('refreshAgents').onclick = refreshAgents;
$('expand').onclick = () => {
  // Reading mode inside the same window: side panes step aside, no other program.
  state.wide = !state.wide;
  render();
};
$('refreshTree').onclick = async () => {
  // Re-reads the file list only; the review page and the conversation stay put.
  if (!state.root) return;
  try {
    const loaded = await invoke('load_folder', { path: state.root });
    state.tree = loaded.children.map(item => ({ item }));
    state.selected = null;
    renderTree();
    render();
    setHint('已重新读取文件列表');
  } catch (e) {
    setHint(errText(e), true);
  }
};
$('placeholderPick').onclick = pickFolder;
$('clearChat').onclick = () => {
  if (state.asking) return;
  resetChat();
};
$('handoff').onclick = handoff;
$('chipNotes').onclick = handoff;
$('guide').onclick = () => $('guideDlg').showModal();
$('guideClose').onclick = () => $('guideDlg').close();
for (const tab of document.querySelectorAll('.tab')) {
  tab.onclick = () => { if (!tab.disabled) selectPane(tab.dataset.pane); };
}
window.addEventListener('message', ev => {
  const frame = $('preview');
  if (!frame.contentWindow || ev.source !== frame.contentWindow) return;
  const m = ev.data;
  if (!m || m.source !== 'spv') return;
  if (m.type === 'comments') {
    state.notes = { pending: m.pending || 0, total: m.total || 0 };
    render();
  } else if (m.type === 'handoff') {
    fillComposer(m.markdown, m.count);
  }
});
$('agent').onchange = async e => {
  await invoke('select_agent', { name: e.target.value });
  refreshAgents();
};
$('send').onclick = sendAsk;
$('ask').oninput = render;
$('ask').onkeydown = e => {
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    sendAsk();
  }
};
for (const chip of document.querySelectorAll('.chip[data-fill]')) {
  chip.onclick = () => {
    const ask = $('ask');
    const fill = chip.dataset.fill;
    const current = ask.value.trim();
    // A chip replaces an empty box or its own text; typed words are kept and the
    // prompt is added on a new line so nothing the reader wrote is lost.
    const own = [...document.querySelectorAll('.chip')].some(c => c.dataset.fill === current);
    if (!current || own) ask.value = fill;
    else ask.value = ask.value.replace(/\s+$/, '') + '\n' + fill;
    ask.focus();
    render();
  };
}

document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && (state.scanning || state.asking)) cancelAll();
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'o') {
    e.preventDefault();
    pickFolder();
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'r') {
    e.preventDefault();
    buildReview();
  }
});

// The callback runs on the drag-drop thread, where calling invoke would wait on a
// message loop this thread never runs; hand the work back to the page thread.
getCurrentWebview().onDragDropEvent(event => {
  const drop = $('drop');
  if (event.payload.type === 'over') {
    drop.classList.add('over');
    return;
  }
  drop.classList.remove('over');
  if (event.payload.type !== 'drop' || !event.payload.paths.length) return;
  setTimeout(() => invoke('load_folder', { path: event.payload.paths[0] })
    .then(resetProject)
    .catch(e => setHint(errText(e), true)), 0);
});

const GUIDE_KEY = 'ppv_guide_seen_v1';

async function boot() {
  render();
  refreshAgents();
  const initial = await invoke('initial_folder').catch(() => null);
  if (initial) resetProject(initial);
  // Wait a beat so the window is shown and focused; a modal opened while the
  // window is still being placed can be dismissed by the activation change.
  try {
    if (!localStorage.getItem(GUIDE_KEY)) {
      setTimeout(() => {
        if (localStorage.getItem(GUIDE_KEY)) return;
        $('guideDlg').showModal();
        localStorage.setItem(GUIDE_KEY, '1');
      }, 600);
    }
  } catch {}
}

boot();
