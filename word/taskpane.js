import {updateWord} from './bridge.js';

const $ = id => document.getElementById(id);
const query = $('query'), style = $('style'), results = $('results');
const collection = $('collection'), tag = $('tag'), includeUrl = $('includeUrl');
const replace = $('replace');
const modeKey = 'pixnix.word.citeMode';
let mode;
let papers = [];
let limit = 40;
let busy = false;
let wordReady = false;
let hint = '正在连接 Word…';

async function api(path, data) {
  const headers = {'X-Pixnix': '1'};
  if (data) headers['Content-Type'] = 'application/json';
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 30000);
  try {
    const response = await fetch(path, {
      mode: 'same-origin', redirect: 'error', cache: 'no-store', headers,
      method: data ? 'POST' : 'GET', body: data && JSON.stringify(data), signal: controller.signal,
    });
    const result = await response.json();
    if (!response.ok) {
      throw Error(typeof result.detail === 'string' ? result.detail : '请检查本机文献库与引用样式。');
    }
    return result;
  } catch (err) {
    if (err instanceof TypeError || err instanceof SyntaxError || err.name === 'AbortError') {
      throw Error('无法读取本机数据，请检查 Pixnix 服务和证书，然后刷新文献库。');
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

function status(text, error = false) {
  $('status').textContent = text;
  $('status').classList.toggle('error', error);
}

function enable() {
  const disabled = busy || !wordReady || !style.value;
  $('reload').disabled = busy;
  style.disabled = busy || !style.options.length;
  $('refresh').disabled = disabled;
  replace.disabled = disabled;
  for (const button of results.querySelectorAll('button')) button.disabled = disabled;
}

function showMode(value) {
  mode = value === 'list' ? 'list' : 'library';
  $('filters').hidden = mode === 'list';
  results.classList.toggle('compact', mode === 'list');
  for (const key of ['library', 'list']) $(key).setAttribute('aria-pressed', String(mode === key));
  search();
}

function fillFilter(select, label, values) {
  const previous = select.value;
  const options = [...values].sort((a, b) => a.localeCompare(b, 'zh-CN'));
  select.replaceChildren(new Option(label, ''), ...options.map(v => new Option(v, v)));
  if (values.has(previous)) select.value = previous;
}

function search() {
  limit = 40;
  results.parentElement.scrollTop = 0;
  render();
}

function render() {
  const terms = query.value.trim().toLowerCase().split(/\s+/);
  const path = mode === 'library' && collection.value;
  const label = mode === 'library' && tag.value;
  const matches = papers.filter(p => (!path || p.collection === path || p.collection.startsWith(path + '/')) &&
    (!label || p.tags.includes(label)) && terms.every(t => p.index.includes(t)));
  $('count').textContent = `${matches.length} 篇`;
  $('empty').hidden = matches.length > 0;
  $('empty').textContent = papers.length ? '没有找到文献，请调整关键词或筛选条件。' : '请先在 Pixnix 中添加文献，再刷新文献库。';
  $('more').hidden = matches.length <= limit;
  results.replaceChildren();
  for (const p of matches.slice(0, limit)) {
    const row = document.createElement('li');
    const info = document.createElement('div');
    const title = document.createElement('strong');
    title.textContent = p.title;
    const details = document.createElement('span');
    details.textContent = [p.year, p.authors, p.journal].filter(Boolean).join(' · ') || p.doi;
    info.title = [p.title, details.textContent, p.doi].filter(Boolean).join('\n');
    info.append(title, details);
    const insert = document.createElement('button');
    insert.type = 'button';
    insert.textContent = replace.checked ? '替换' : '插入';
    insert.setAttribute('aria-label', `${insert.textContent}引用：${p.title}`);
    insert.addEventListener('click', () => update(p.id));
    row.append(info, insert);
    results.append(row);
  }
  enable();
}

async function run(action) {
  if (busy) return;
  busy = true;
  enable();
  try {
    await action();
  } catch (err) {
    const message = /[\u4e00-\u9fff]/.test(err.message) ? err.message : '无法更新 Word，请确认文档可编辑，并将光标移到正文。';
    status(message, true);
  } finally {
    busy = false;
    enable();
  }
}

function loadLibrary() {
  return run(async () => {
    status('正在读取本机文献库…');
    const [items, styles, prefs] = await Promise.all([
      api('/api/papers'), api('/api/styles'), api('/api/preferences').catch(() => ({})),
    ]);
    const chosen = style.value || prefs.style;
    style.replaceChildren(...Object.entries(styles).map(([key, label]) => new Option(label, key)));
    if (Object.hasOwn(styles, chosen)) style.value = chosen;
    else if (Object.hasOwn(styles, 'ieee')) style.value = 'ieee';
    let initial = prefs.citeMode;
    includeUrl.checked = prefs.includeUrl === true;
    if (!mode && initial === 'last') {
      try { initial = localStorage.getItem(modeKey); } catch { /* Storage may be disabled in Word. */ }
    }
    const paths = new Set(), labels = new Set();
    papers = items.map(({id, title, authors, year, journal, doi, collection = '', tags = []}) => {
      let path = '';
      for (const part of collection.split('/').filter(Boolean)) {
        path = path ? `${path}/${part}` : part;
        paths.add(path);
      }
      for (const label of tags) labels.add(label);
      const index = [title, authors, year, journal, doi, collection, ...tags].join(' ').toLowerCase();
      return {id, title, authors, year, journal, doi, collection, tags, index};
    });
    fillFilter(collection, '全部分类', paths);
    fillFilter(tag, '全部标签', labels);
    showMode(mode || initial);
    status(hint);
  });
}

function update(id = null, refreshOnly = false) {
  if (!wordReady || !style.value) return;
  return run(async () => {
    status('正在更新文档…');
    const editing = id !== null && replace.checked;
    const format = ids => api('/api/citations', {ids, style: style.value, includeUrl: includeUrl.checked});
    const {count, hasList} = await updateWord(window.Word, format, id, {replace: editing, refreshOnly});
    if (!count) return status('已选择引用格式。请在正文中插入第一条引用。');
    if (editing) {
      replace.checked = false;
      render();
    }
    const done = editing ? '已替换引用。' : id ? '已插入引用。' : '已更新引用。';
    status(done + (hasList ? `已更新参考文献，共 ${count} 篇。` : '可用下方按钮在文末生成书目。'));
  });
}

for (const key of ['library', 'list']) {
  $(key).addEventListener('click', () => {
    try { localStorage.setItem(modeKey, key); } catch { /* The current pane still works. */ }
    showMode(key);
    query.focus();
  });
}
for (const select of [collection, tag]) select.addEventListener('change', search);
query.addEventListener('input', search);
query.addEventListener('keydown', event => {
  if (event.isComposing || event.repeat) return;
  const first = results.querySelector('button');
  if (event.key === 'ArrowDown' && first) {
    event.preventDefault();
    first.focus();
  } else if (event.key === 'Enter' && query.value.trim() && first) {
    event.preventDefault();
    first.click();
  }
});
results.addEventListener('keydown', event => {
  if (!['ArrowUp', 'ArrowDown'].includes(event.key)) return;
  event.preventDefault();
  const row = event.target.closest('li');
  const next = event.key === 'ArrowUp' ? row.previousElementSibling : row.nextElementSibling;
  if (next) next.querySelector('button').focus();
  else if (event.key === 'ArrowUp') query.focus();
});
replace.addEventListener('change', () => {
  render();
  status(replace.checked ? '在 Word 中选中一条 Pixnix 引用，再选择要换入的文献。' : hint);
});
$('more').addEventListener('click', () => { limit += 40; render(); });
$('reload').addEventListener('click', loadLibrary);
$('refresh').addEventListener('click', () => update());
style.addEventListener('change', () => update(null, true));

function hostReady(info) {
  wordReady = Boolean(info && info.host === Office.HostType.Word && window.Word &&
    Office.context.requirements.isSetSupported('WordApi', '1.3'));
  hint = wordReady ? '在正文定位光标。搜索后按回车插入首条，按 ↓ 选择其他文献。' : '仅可检索。请在支持 WordApi 1.3 的 Word 中打开加载项。';
  if (!busy && !$('status').classList.contains('error')) status(hint);
  enable();
}

loadLibrary();
if (window.Office?.onReady) {
  const timeout = setTimeout(() => hostReady(null), 10000);
  Office.onReady().then(info => { clearTimeout(timeout); hostReady(info); })
    .catch(() => { clearTimeout(timeout); hostReady(null); });
} else {
  hostReady(null);
}
