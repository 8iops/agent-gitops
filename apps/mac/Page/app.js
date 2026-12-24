'use strict';
// Draws what the app sends and passes on what the person decides. It keeps no rules:
// the node program does, and the app asks again before one is relaxed.
const $ = id => document.getElementById(id);
const tell = message => webkit.messageHandlers.app.postMessage(message);
addEventListener('error', e => tell({do: 'failed', text: String(e.message)}));
addEventListener('unhandledrejection', e => tell({do: 'failed', text: String(e.reason)}));

const results = {completed: '已处理', failed: '未完成', declined: '你已拒绝，没有运行', interrupted: '已中断，不会自动重跑', cancelled: '已在 Hive 中取消'};
const cloudStates = {sending: '正在发送', unsent: '没有发出去', queued: '已排队，约 5 分钟内收取', received: '已收取，等待开始', deferred: '等待重试', working: '正在处理', completed: '已回复', failed: '未完成', declined: '已拒绝', interrupted: '已中断', cancelled: '已取消', expired: '已过期'};
let portraits = {};
let app = null, chosen = '', view = 'tasks', asked = new Set(), comb = null, opened = '', loading = false, flat = false;

const tasksOf = id => app.tasks.filter(t => t.agent === id);
const open = t => !(t.state in results);
// An app can keep conversations here without a CLI that 8i could run.
const locals = () => [...app.agents, ...app.stores.filter(id => !app.agents.some(a => a.id === id)).map(id => ({id, only: true}))];
// Hosted agents and the person's other computers, as Hive shows them. They run elsewhere,
// so this window needs the person's own sign-in to talk to the hosted ones.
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
  if (a.only) return ['on', '可查看会话'];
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
  if (fresh && !chosen) { chosen = fresh.agent; view = 'tasks'; }
  if (joining || !locals().some(a => a.id === chosen) && !tasksOf(chosen).length && !remote().some(r => r.ref === chosen)) chosen = '';

  // The node program follows one hosted conversation: the one on screen.
  const follow = app.account.state === 'signedIn' && app.around.agents.some(a => a.agentRef === chosen) ? chosen : '';
  if (follow !== opened) { opened = follow; tell({do: 'cloudOpen', id: follow}); }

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
  $('ask').onclick = () => choose(elsewhere[0].agent, 'tasks');
}
function renderSettings() {
  $('account').textContent = {signedIn: '退出登录', waiting: '等浏览器中登录', signedOut: '登录'}[app.account.state];
  $('account').onclick = () => tell({do: app.account.state === 'signedIn' ? 'cloudSignOut' : 'cloudSignIn'});
  $('askEach').checked = app.ask;
  $('login').checked = app.login;
  document.querySelectorAll('[data-theme-choice]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.themeChoice === app.theme)));
  $('pause').textContent = app.phase === 'paused' ? '继续' : '暂停';
  $('pause').dataset.do = app.phase === 'paused' ? 'start' : 'pause';
}

function choose(id, wanted) {
  chosen = id;
  const a = app && locals().find(x => x.id === id);
  view = wanted || (a?.only ? 'sessions' : 'tasks');
  if (app.reading) tell({do: 'closeSession'});
  if (a && view === 'sessions') tell({do: 'sessions', id});
  show(app);
}
async function renderScene() {
  const box = $('scene');
  if (!locals().length && !remote().length) {
    comb?.dispose(); comb = null;
    box.replaceChildren();
    if (app.phase === 'starting') explain(box, '正在连接', '8i 正在查找这台 Mac 上的 agent。');
    else explain(box, '没有找到 agent', '请先安装并登录 ChatGPT 或 Claude 桌面版，或者 Codex、Claude Code、Antigravity 的 CLI。');
    return;
  }
  const cells = locals().map(a => {
    const tasks = tasksOf(a.id), [state, stateLabel] = status(a);
    return {ref: a.id, name: agentName(a.id), face: agentMarks[a.id], state, stateLabel, memory: tasks.length, open: tasks.some(open),
      linked: app.phase === 'online' && !a.only, local: true, pass: true, active: a.id === chosen};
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

// An agent that runs elsewhere. A hosted one talks here, one on another computer in Hive.
function renderRemote(r) {
  const title = el('div'), face = el(r.face ? 'img' : 'span', 'face', r.face ? '' : r.name[0]), f = $('feed');
  if (r.face) { face.src = r.face; face.alt = ''; }
  title.append(el('h1', '', r.name), el('small', '', r.where));
  title.title = '';
  $('who').replaceChildren(face, title, el('span', 'state ' + r.state, r.stateLabel));
  const account = app.account, talk = app.talks[r.ref], signedIn = account.state === 'signedIn';
  $('inHive').hidden = false;
  $('inHive').onclick = () => tell({do: 'hive', id: r.ref});
  compose(!r.local && signedIn, r.name, r.state === 'on' || r.state === 'work' ? '约 5 分钟内收取' : '它现在没有签到，上线后才会收取', talk?.error || '');
  const seen = r.seenAt ? '上次签到 ' + new Date(r.seenAt).toLocaleString('zh-CN', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'}) : '';
  const talking = !r.local && signedIn;
  const shown = JSON.stringify(talking ? [r.ref, talk?.messages] : [r, seen, account]);
  if (f.dataset.shown === shown) return;
  const settle = keepPlace(f, r.ref);
  f.dataset.shown = shown;
  if (talking) {
    f.replaceChildren(...(talk?.messages || []).map(cloudTurn));
    if (!talk) explain(f, '正在读取', '');
    else if (!talk.messages.length) explain(f, '还没有对话', '在下面给 ' + r.name + ' 发第一条消息。它在云端运行，看不到这台 Mac 上的文件。');
    settle();
    return;
  }
  f.replaceChildren();
  if (r.local) { explain(f, '在另一台电脑上', '给它派任务请在 Hive 中进行。'); return; }
  const waiting = account.state === 'waiting';
  explain(f, waiting ? '请在浏览器中完成登录' : '登录后就能在这里对话',
    waiting ? '完成后会自动回到这里。' : [account.message, r.memory ? r.memory + ' 个任务，' + r.open + ' 个未完成' : '', seen, '用你在 Hive 中的账号登录。登录只保存在内存里，每次打开 8i 登录一次。'].filter(Boolean).join('。').replaceAll('。。', '。'));
  const b = el('button', waiting ? 'quiet' : 'gold', waiting ? '重新打开登录页' : '在浏览器中登录');
  b.onclick = () => tell({do: 'cloudSignIn'});
  f.firstElementChild.append(b);
  if (!waiting) return;
  const copy = el('button', 'quiet', '复制登录链接');
  copy.title = '在另一个浏览器里登录时用';
  copy.onclick = () => { tell({do: 'copySignIn'}); copy.textContent = '已复制'; };
  f.firstElementChild.append(' ', copy);
}
// Keep the reader's place when a conversation grows, and follow it at its end.
function keepPlace(f, id) {
  const same = f.dataset.agent === id, bottom = f.scrollHeight - f.scrollTop - f.clientHeight < 36, old = f.scrollTop;
  f.dataset.agent = id;
  return () => { f.scrollTop = same && !bottom ? old : f.scrollHeight; };
}
function cloudTurn(m) {
  const box = el('section', 'turn'), live = ['sending', 'working'].includes(m.state);
  box.append(el('div', 'bubble', m.body));
  if (m.state !== 'completed') box.append(el('p', 'activity' + (live ? ' live' : ''), cloudStates[m.state] || m.state));
  if (m.reply) box.append(prose(m.reply));
  const links = githubLinks(m.reply);
  if (links.size) box.append(outputCard(links));
  if (m.state === 'unsent') {
    const choices = el('div', 'choices');
    choices.append(button('gold', '重试', {do: 'cloudRetry', id: m.id}), button('quiet', '不发了', {do: 'cloudDrop', id: m.id}));
    box.append(choices);
  }
  if (m.reply) box.append(foot(m.reply, Date.parse(m.at)));
  return box;
}

// One input for every agent. A draft stays with its agent, and new state never touches it.
const drafts = new Map();
let writing = '';
function keepDraft() { if (writing) drafts.set(writing, $('body').value); }
function compose(on, name, hint, notice) {
  $('composer').hidden = !on;
  $('notice').textContent = on ? notice : '';
  if (!on || writing !== chosen) keepDraft();
  if (!on) { writing = ''; return; }
  $('hint').textContent = hint;
  $('hint').title = hint;
  $('body').placeholder = '给 ' + name + ' 发消息';
  if (writing === chosen) return;
  writing = chosen;
  $('body').value = drafts.get(chosen) || '';
  growBody();
}
function growBody() {
  const body = $('body');
  $('send').disabled = !body.value.trim();
  body.style.height = 'auto';
  body.style.height = Math.min(body.scrollHeight, 220) + 'px';
}
function send() {
  const text = $('body').value.trim(), hosted = app.around.agents.some(a => a.agentRef === chosen);
  if (!text || $('composer').hidden) return;
  if (new TextEncoder().encode(text).length > 8192) { $('notice').textContent = '消息超过 8192 字节'; return; }
  tell({do: hosted ? 'cloudSend' : 'say', id: chosen, text});
  $('body').value = '';
  drafts.delete(chosen);
  $('feed').scrollTop = $('feed').scrollHeight;
  growBody();
}
function renderThread() {
  const away = remote().find(r => r.ref === chosen);
  $('fresh').hidden = !!away || view === 'sessions';
  $('inHive').hidden = !away;
  $('tabs').hidden = !!away;
  if (away) { $('signIn').hidden = true; renderRemote(away); return; }
  const a = locals().find(x => x.id === chosen) || {id: chosen}, [cls, label] = status(a);
  for (const b of document.querySelectorAll('[data-view]')) {
    b.setAttribute('aria-pressed', String(b.dataset.view === view));
    b.hidden = b.dataset.view === 'tasks' ? !!a.only : !app.stores.includes(a.id);
  }
  const title = el('div'), face = el(agentMarks[a.id] ? 'img' : 'span', 'face', agentMarks[a.id] ? '' : agentName(a.id)[0]);
  if (agentMarks[a.id]) { face.src = agentMarks[a.id]; face.alt = ''; }
  face.setAttribute('aria-hidden', 'true');
  title.append(el('h1', '', agentName(a.id)), el('small', '', a.version || ''));
  title.title = a.path || '';
  $('who').replaceChildren(face, title, el('span', 'state ' + cls, label));
  $('signIn').hidden = a.signedIn !== false || view === 'sessions';
  $('signIn').onclick = () => tell({do: 'signIn', id: a.id});
  $('fresh').onclick = () => {
    tell({do: 'fresh', id: a.id});
    $('fresh').textContent = '下个任务是新对话';
    setTimeout(() => { $('fresh').textContent = '开始新对话'; }, 2500);
  };
  const ready = ['online', 'offline', 'suspended'].includes(app.phase) && app.agents.some(x => x.id === a.id);
  compose(ready && view === 'tasks', agentName(a.id), '直接在这台 Mac 上运行，不经过 Hive · ' + app.folderLabel, '');

  if (view === 'sessions') { renderSessions(a.id); return; }
  const f = $('feed'), tasks = tasksOf(a.id), shown = JSON.stringify([chosen, tasks]);
  // Redrawing an unchanged thread would drop the reader's text selection.
  if (f.dataset.shown === shown) return;
  const settle = keepPlace(f, chosen);
  f.dataset.shown = shown;
  f.replaceChildren(...tasks.map(turn));
  if (!tasks.length) explain(f, '还没有任务', ready ? '在下面直接给 ' + agentName(a.id) + ' 发消息，或在 Hive 中派给它。' : '连接后就能在这里给它发消息。');
  settle();
}

// Conversations of the app itself, read from this Mac for this window only.
const when = ms => new Date(ms).toLocaleString('zh-CN', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'});
// Some requests hold nothing but markup. Their folder still tells them apart.
const sessionName = s => s?.title || (s?.folder.split('/').filter(Boolean).pop() || '未知文件夹') + ' 中的会话';
function renderSessions(id) {
  const f = $('feed'), kept = app.sessions[id], open = app.reading?.agent === id ? app.reading : null;
  const shown = JSON.stringify([id, 'sessions', kept, open]);
  if (f.dataset.shown === shown) return;
  f.dataset.shown = shown;
  f.dataset.agent = id;
  if (open) {
    const bar = el('div', 'sessionbar'), back = el('button', 'quiet', '‹ 会话');
    back.onclick = () => tell({do: 'closeSession'});
    bar.append(back, el('b', '', sessionName(kept?.items.find(s => s.id === open.id))));
    if (app.readingOpens) {
      const go = el('button', 'quiet', '在桌面版中打开');
      go.onclick = () => tell({do: 'openSession'});
      bar.append(go);
    }
    f.replaceChildren(bar);
    if (!open.messages) explain(f, '正在读取', '');
    else if (open.error || !open.messages.length) explain(f, '读不出这个会话', open.error || '里面没有可以显示的文字。');
    else for (const m of open.messages) {
      const box = el('section', 'turn');
      box.append(m.role === 'user' ? el('div', 'bubble', m.text) : prose(m.text));
      f.append(box);
    }
    f.scrollTop = f.scrollHeight;
    return;
  }
  f.replaceChildren();
  if (!kept) { explain(f, '正在读取', '8i 正在查看这台 Mac 上的会话。'); return; }
  if (kept.error) { explain(f, '读不出会话列表', kept.error); return; }
  if (!kept.items.length) { explain(f, '还没有会话', '这里显示 ' + agentName(id) + ' 在这台 Mac 上的会话。内容只在这个窗口里显示，不会上传。'); return; }
  for (const s of kept.items) {
    const b = el('button', 'session');
    b.append(el('b', '', sessionName(s)), el('small', '', when(s.updated)), el('small', '', s.folder));
    b.onclick = () => tell({do: 'session', id: s.id, text: id});
    f.append(b);
  }
  f.scrollTop = 0;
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
  const label = t.here && {approved: '排队中，等待前一项结束', cancelled: '已取消'}[t.state] || results[t.state] || {waiting: '等你批准，还没有运行', approved: '已批准，等待前一项结束', working: '正在处理'}[t.state] || t.state;
  box.append(el('p', 'activity' + (live ? ' live' : ''), label + (t.steps ? ' · ' + t.steps + ' 个步骤' : '')));
  if (t.state === 'waiting') choices.append(button('gold', '运行', {do: 'approve', id: t.id}), button('quiet', '拒绝', {do: 'decline', id: t.id}));
  if (live || t.here && t.state === 'approved') choices.append(button('quiet', '停止', {do: 'stop', id: t.id}));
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
  box.append(foot(t.reply, t.updated));
  return box;
}
function foot(reply, at) {
  const row = el('div', 'foot');
  if (reply) {
    const copy = el('button', '', '复制');
    copy.onclick = () => {
      tell({do: 'copy', text: reply});
      copy.textContent = '已复制';
      setTimeout(() => { copy.textContent = '复制'; }, 1500);
    };
    row.append(copy);
  }
  if (at) row.append(el('small', '', when(at)));
  return row;
}

document.addEventListener('click', e => {
  const b = e.target.closest('[data-do]');
  if (b) tell({do: b.dataset.do});
});
document.querySelectorAll('[data-view]').forEach(b => { b.onclick = () => choose(chosen, b.dataset.view); });
document.querySelectorAll('[data-zoom]').forEach(b => { b.onclick = () => comb?.zoom(Number(b.dataset.zoom)); });
document.querySelectorAll('[data-theme-choice]').forEach(b => { b.onclick = () => tell({do: 'theme', text: b.dataset.themeChoice}); });
$('setup').onsubmit = e => { e.preventDefault(); tell({do: 'start', text: $('name').value}); };
$('copyCode').onclick = () => {
  tell({do: 'copy', text: app.code});
  $('copyCode').textContent = '已复制';
  setTimeout(() => { $('copyCode').textContent = '复制代码'; }, 1500);
};
$('send').onclick = send;
$('body').oninput = growBody;
$('body').onkeydown = e => {
  // Enter also confirms an input method candidate, which must never send.
  if (e.key !== 'Enter' || e.isComposing || e.keyCode === 229 || e.shiftKey) return;
  e.preventDefault();
  send();
};
$('back').onclick = () => choose('');
$('openSettings').onclick = () => $('settings').showModal();
$('closeSettings').onclick = () => $('settings').close();
// The app decides and sends its state back, so a refused change returns to what it was.
$('askEach').onchange = e => { const on = e.target.checked; e.target.checked = app.ask; tell({do: 'ask', on}); };
$('login').onchange = e => { const on = e.target.checked; e.target.checked = app.login; tell({do: 'login', on}); };
fetch('/hive/portraits.json').then(r => r.json()).then(p => { portraits = p; if (app) show(app); }).catch(() => {});
tell({do: 'ready'});
