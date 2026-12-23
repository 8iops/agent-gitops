'use strict';
// Draws what the app sends and passes on what the person decides. It keeps no rules:
// the node program does, and the app asks again before one is relaxed.
const $ = id => document.getElementById(id);
const tell = message => webkit.messageHandlers.app.postMessage(message);
addEventListener('error', e => tell({do: 'failed', text: String(e.message)}));
addEventListener('unhandledrejection', e => tell({do: 'failed', text: String(e.reason)}));

const results = {completed: '已处理', failed: '未完成', declined: '你已拒绝，没有运行', interrupted: '已中断，不会自动重跑', cancelled: '已在 Hive 中取消'};
let portraits = {};
let app = null, chosen = '', asked = new Set(), comb = null, loading = false, flat = false;

const tasksOf = id => app.tasks.filter(t => t.agent === id);
const open = t => !(t.state in results);
// Hosted agents and the person's other computers, as Hive shows them. They run elsewhere,
// so this window shows their state and opens Hive for the rest.
const FRESH = 600000;
const remote = () => [
  ...app.around.agents.map(a => {
    const fresh = a.seenAt && Date.now() - a.seenAt < FRESH;
    const [state, stateLabel] = !a.seenAt ? ['', '未签到'] : !fresh ? ['late', '失联'] : a.working ? ['work', '处理中'] : ['on', '可用'];
    return {ref: a.agentRef, name: a.name, face: portraits[a.name], group: '云端', where: '托管在云端', state, stateLabel, memory: a.tasks, open: a.open, seenAt: a.seenAt};
  }),
  ...app.around.nodes.flatMap(n => n.agents.map(id => ({ref: 'local:' + n.nodeRef + ':' + id, name: agentName(id), face: agentMarks[id], group: n.name, key: n.nodeRef,
    where: n.name, state: n.online ? 'on' : '', stateLabel: n.online ? '在线' : '离线', memory: 0, open: 0, local: true}))),
];
const agentName = id => localAgents[id] || id;
function status(a) {
  if (app.phase !== 'online') return ['', app.title];
  const tasks = tasksOf(a.id);
  if (tasks.some(t => t.state === 'waiting')) return ['work', '等你批准'];
  if (tasks.some(open)) return ['work', '处理中'];
  return a.signedIn === false ? ['late', '未登录'] : ['on', '可用'];
}

// The app calls this with its whole state after every change.
function show(state) {
  const first = !app || app.phase !== state.phase;
  app = state;
  const joining = ['setup', 'expired', 'pairing'].includes(app.phase);
  // A new task opens its own agent, but never replaces a conversation being read.
  const waiting = app.tasks.filter(t => t.state === 'waiting'), fresh = waiting.find(t => !asked.has(t.id));
  asked = new Set(waiting.map(t => t.id));
  if (fresh && !chosen) chosen = fresh.agent;
  if (joining || !app.agents.some(a => a.id === chosen) && !tasksOf(chosen).length && !remote().some(r => r.ref === chosen)) chosen = '';

  $('join').hidden = !joining;
  $('work').hidden = joining;
  $('openSettings').hidden = joining;
  $('panel').hidden = !chosen;
  if (joining && $('settings').open) $('settings').close();
  for (const b of document.querySelectorAll('[data-do=folder]')) {
    b.textContent = app.folderLabel;
    b.disabled = app.tasks.some(t => ['approved', 'working'].includes(t.state));
    b.title = b.disabled ? '任务结束后才能更换' : app.folder;
  }
  if (joining) {
    $('setup').hidden = app.phase === 'pairing';
    $('pairing').hidden = app.phase !== 'pairing';
    $('expired').hidden = app.phase !== 'expired';
    // Later states must not overwrite a name that is being typed.
    if (first) $('name').value = app.name;
    $('code').textContent = app.code;
    $('code').setAttribute('aria-label', [...app.code].join(' '));
  } else {
    renderStage(waiting);
    renderSettings();
    renderScene();
    if (chosen) renderThread();
  }
}

function renderStage(waiting) {
  $('mac').textContent = app.name;
  $('phase').className = 'state ' + app.tone;
  $('phase').textContent = app.title;
  $('resume').hidden = !['paused', 'failed'].includes(app.phase);
  $('resume').textContent = app.phase === 'paused' ? '继续收取' : '立即重试';
  $('reason').hidden = !app.reason;
  $('reason').textContent = app.reason;
  const elsewhere = waiting.filter(t => t.agent !== chosen);
  $('ask').hidden = !elsewhere.length;
  $('ask').textContent = elsewhere.length + ' 个任务等你批准 ›';
  $('ask').onclick = () => choose(elsewhere[0].agent);
}
function renderSettings() {
  $('askEach').checked = app.ask;
  $('login').checked = app.login;
  document.querySelectorAll('[data-theme-choice]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.themeChoice === app.theme)));
  $('pause').textContent = app.phase === 'paused' ? '继续' : '暂停';
  $('pause').dataset.do = app.phase === 'paused' ? 'start' : 'pause';
}

function choose(id) { chosen = id; show(app); }
async function renderScene() {
  const box = $('scene');
  if (!app.agents.length && !remote().length) {
    comb?.dispose(); comb = null;
    box.replaceChildren();
    if (app.phase === 'starting') explain(box, '正在连接', '8i 正在查找这台 Mac 上的 agent。');
    else explain(box, '没有找到 agent', '请先安装并登录 ChatGPT 或 Claude 桌面版，或者 Codex、Claude Code、Antigravity 的 CLI。');
    return;
  }
  const cells = app.agents.map(a => {
    const tasks = tasksOf(a.id), [state, stateLabel] = status(a);
    return {ref: a.id, name: agentName(a.id), face: agentMarks[a.id], state, stateLabel, memory: tasks.length, open: tasks.some(open),
      linked: app.phase === 'online', local: true, pass: true, active: a.id === chosen};
  });
  // Without an agent of its own this Mac still has a place, so its owner sees what is missing.
  const groups = new Map(cells.length ? [['', {label: app.name, cells}]] : []);
  for (const r of remote()) {
    const key = r.key || r.group;
    if (!groups.has(key)) groups.set(key, {label: r.group, cells: []});
    groups.get(key).cells.push({ref: r.ref, name: r.name, face: r.face, state: r.state, stateLabel: r.stateLabel, memory: r.memory, open: r.open > 0,
      linked: r.state !== '', local: !!r.local, pass: true, active: r.ref === chosen});
  }
  if (flat) {
    const list = el('div', 'flat');
    for (const c of [...groups.values()].flatMap(g => g.cells)) {
      const b = el('button', '', c.name);
      b.setAttribute('aria-pressed', String(c.active));
      b.append(el('span', 'state ' + c.state, c.stateLabel));
      b.onclick = () => choose(c.ref);
      list.append(b);
    }
    box.replaceChildren(list);
    return;
  }
  if (comb) { comb.update([...groups.values()]); return; }
  if (loading) return;
  loading = true;
  // Without WebGL the same agents stay reachable as plain buttons.
  try { comb = (await import('/hive/comb.js')).mount(box, choose); } catch (e) { flat = true; tell({do: 'failed', text: '3D: ' + e}); }
  loading = false;
  if (!$('work').hidden) renderScene();
}

// An agent that runs elsewhere: its state here, its conversation in Hive.
function renderRemote(r) {
  const title = el('div'), face = el(r.face ? 'img' : 'span', 'face', r.face ? '' : r.name[0]), f = $('feed');
  if (r.face) { face.src = r.face; face.alt = ''; }
  title.append(el('h1', '', r.name), el('small', '', r.where));
  title.title = '';
  $('who').replaceChildren(face, title, el('span', 'state ' + r.state, r.stateLabel));
  $('hint').textContent = '';
  const seen = r.seenAt ? '上次签到 ' + new Date(r.seenAt).toLocaleString('zh-CN', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'}) : '';
  const shown = JSON.stringify([r, seen]);
  if (f.dataset.shown === shown) return;
  f.dataset.shown = shown;
  f.dataset.agent = r.ref;
  f.replaceChildren();
  explain(f, r.local ? '在另一台电脑上' : r.memory ? r.memory + ' 个任务，' + r.open + ' 个未完成' : '你还没有派发任务',
    [seen, '对话和派发在 Hive 中进行，这台 Mac 只显示状态。'].filter(Boolean).join('。'));
  const b = el('button', 'gold', '在 Hive 中打开 ↗');
  b.onclick = () => tell({do: 'hive', id: r.ref});
  f.firstElementChild.append(b);
}
function renderThread() {
  const away = remote().find(r => r.ref === chosen);
  $('fresh').hidden = $('dispatch').hidden = !!away;
  if (away) { $('signIn').hidden = true; renderRemote(away); return; }
  const a = app.agents.find(x => x.id === chosen) || {id: chosen}, [cls, label] = status(a);
  const title = el('div'), face = el(agentMarks[a.id] ? 'img' : 'span', 'face', agentMarks[a.id] ? '' : agentName(a.id)[0]);
  if (agentMarks[a.id]) { face.src = agentMarks[a.id]; face.alt = ''; }
  face.setAttribute('aria-hidden', 'true');
  title.append(el('h1', '', agentName(a.id)), el('small', '', a.version || ''));
  title.title = a.path || '';
  $('who').replaceChildren(face, title, el('span', 'state ' + cls, label));
  $('signIn').hidden = a.signedIn !== false;
  $('signIn').onclick = () => tell({do: 'signIn', id: a.id});
  $('fresh').onclick = () => {
    tell({do: 'fresh', id: a.id});
    $('fresh').textContent = '下个任务是新对话';
    setTimeout(() => { $('fresh').textContent = '开始新对话'; }, 2500);
  };
  $('hint').textContent = app.ask ? '每个任务都会先在这里问你。' : '从 Hive 派来的任务会直接运行。Claude 插件派来的仍会先问你。';

  const f = $('feed'), tasks = tasksOf(a.id), shown = JSON.stringify([chosen, tasks]);
  // Redrawing an unchanged thread would drop the reader's text selection.
  if (f.dataset.shown === shown) return;
  const same = f.dataset.agent === chosen, bottom = f.scrollHeight - f.scrollTop - f.clientHeight < 36, old = f.scrollTop;
  f.dataset.shown = shown;
  f.dataset.agent = chosen;
  f.replaceChildren(...tasks.map(turn));
  if (!tasks.length) explain(f, '还没有任务', '在 Hive 中选择 ' + agentName(a.id) + ' · ' + app.name + '，给它派一个。');
  f.scrollTop = same && !bottom ? old : f.scrollHeight;
}

function button(cls, text, message) {
  const b = el('button', cls, text);
  b.onclick = () => { b.disabled = true; tell(message); };
  return b;
}
function turn(t) {
  // The whole text is shown, because this is what the person approves.
  const box = el('section', 'turn'), choices = el('div', 'choices');
  box.append(el('div', 'bubble', t.body));
  const live = t.state === 'working';
  const label = results[t.state] || {waiting: '等你批准，还没有运行', approved: '已批准，等待前一项结束', working: '正在处理'}[t.state] || t.state;
  box.append(el('p', 'activity' + (live ? ' live' : ''), label + (t.steps ? ' · ' + t.steps + ' 个步骤' : '')));
  if (t.state === 'waiting') choices.append(button('gold', '运行', {do: 'approve', id: t.id}), button('quiet', '拒绝', {do: 'decline', id: t.id}));
  if (live) choices.append(button('quiet', '停止', {do: 'stop', id: t.id}));
  if (t.reply) box.append(t.state === 'failed' ? el('p', 'detail', t.reply) : prose(t.reply));
  const links = githubLinks(t.reply);
  if (links.size) box.append(outputCard(links));
  if (t.openable) {
    const b = el('button', 'quiet', '在桌面版中打开');
    b.onclick = () => tell({do: 'open', id: t.id});
    choices.append(b, el('small', '', '在桌面版里接着聊，会按桌面版自己的权限运行，不再经过 8i 批准。'));
  }
  if (choices.children.length) box.append(choices);
  if (open(t)) return box;
  const foot = el('div', 'foot');
  if (t.reply) {
    const copy = el('button', '', '复制');
    copy.onclick = () => {
      tell({do: 'copy', text: t.reply});
      copy.textContent = '已复制';
      setTimeout(() => { copy.textContent = '复制'; }, 1500);
    };
    foot.append(copy);
  }
  foot.append(el('small', '', new Date(t.updated).toLocaleString('zh-CN', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'})));
  box.append(foot);
  return box;
}

document.addEventListener('click', e => {
  const b = e.target.closest('[data-do]');
  if (b) tell({do: b.dataset.do});
});
document.querySelectorAll('[data-zoom]').forEach(b => { b.onclick = () => comb?.zoom(Number(b.dataset.zoom)); });
document.querySelectorAll('[data-theme-choice]').forEach(b => { b.onclick = () => tell({do: 'theme', text: b.dataset.themeChoice}); });
$('setup').onsubmit = e => { e.preventDefault(); tell({do: 'start', text: $('name').value}); };
$('copyCode').onclick = () => {
  tell({do: 'copy', text: app.code});
  $('copyCode').textContent = '已复制';
  setTimeout(() => { $('copyCode').textContent = '复制代码'; }, 1500);
};
$('back').onclick = () => choose('');
$('openSettings').onclick = () => $('settings').showModal();
$('closeSettings').onclick = () => $('settings').close();
// The app decides and sends its state back, so a refused change returns to what it was.
$('askEach').onchange = e => { const on = e.target.checked; e.target.checked = app.ask; tell({do: 'ask', on}); };
$('login').onchange = e => { const on = e.target.checked; e.target.checked = app.login; tell({do: 'login', on}); };
fetch('/hive/portraits.json').then(r => r.json()).then(p => { portraits = p; if (app) show(app); }).catch(() => {});
tell({do: 'ready'});
