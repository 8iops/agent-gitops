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
let app = null, comb = null, opened = '', loading = false, flat = false;
// What is on screen. The first letter says what follows: `c:` a hosted agent, `n:` an agent
// on another computer, `s:AGENT:ID` a conversation on this Mac, `t:` a task that has none
// yet, `new:AGENT` an empty one, `w:` a coordinated run and `swarm` the form for a new run.
// Empty is the comb.
let chosen = null;
const after = (text, mark) => text.startsWith(mark) ? text.slice(mark.length) : '';

const tasksOf = id => app.tasks.filter(t => t.agent === id);
const open = t => !(t.state in results);
const runs = id => app.agents.find(a => a.id === id);
const ready = () => ['online', 'offline', 'suspended'].includes(app.phase);
const sessionOf = key => { const [, agent, id] = key.split(':'); return {agent, id}; };
const keyOf = (agent, id) => 's:' + agent + ':' + id;
const kept = (agent, id) => app.sessions[agent]?.items.find(s => s.id === id);
const folderName = path => path.split('/').filter(Boolean).pop() || '';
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

const hosted = () => remote().filter(r => !r.local);

// The App Store build talks to hosted agents only and has no pairing.
const HOSTED_ONLY = '这个版本可以使用云端 agent 和导入的聊天。';
function fitStore() {
  for (const e of [$('newSwarm'), $('sources'), $('phase'), ...document.querySelectorAll('.local')]) e.hidden = true;
  for (const e of document.querySelectorAll('.store')) e.hidden = false;
  $('legend').textContent = '每个图标是一个云端 agent，外圈颜色是它的状态。下方薄片是它未完成的任务（最多画 5 片）。';
}
function renderWelcome() {
  const {state, message} = app.account, failed = app.phase === 'failed', waiting = state === 'waiting', restoring = state === 'restoring';
  $('welcomeTitle').textContent = waiting ? '请在登录窗口中完成登录' : restoring ? '正在恢复登录' : '登录 8i';
  $('welcomeText').textContent = waiting ? '完成后会自动回到这里。' : restoring ? '网络恢复后会自动继续。' : '登录后可以和你的云端 agent 对话。' + (app.keeps ? '登录保存在这台 Mac 的钥匙串里。' : '');
  $('welcomeError').textContent = failed ? app.reason : message;
  $('welcomeError').hidden = !$('welcomeError').textContent;
  $('welcomeSignIn').hidden = restoring;
  $('welcomeSignIn').disabled = app.phase === 'starting';
  $('welcomeSignIn').textContent = failed ? '重试' : waiting ? '回到登录窗口' : '登录';
  $('welcomeSignIn').onclick = () => tell({do: failed ? 'start' : 'cloudSignIn'});
  $('welcomeCancel').hidden = !waiting;
}

// The app calls this with its whole state after every change.
function show(state) {
  const first = !app || app.phase !== state.phase;
  app = state;
  if (app.store) fitStore();
  if (chosen === null) chosen = app.opened;
  const joining = ['setup', 'expired', 'pairing'].includes(app.phase);
  if (joining) chosen = '';
  // Without a pairing the sign-in comes first. What was open returns after it.
  const welcome = app.store && (app.account.state !== 'signedIn' || app.phase === 'failed');
  // A task that has a conversation by now is shown in it.
  const task = app.tasks.find(t => 't:' + t.id === chosen);
  if (task?.session) go(keyOf(task.agent, task.session));
  // Around stays empty until the service answered, so only a filled one can miss an agent.
  if (chosen.startsWith('c:') && (app.around.agents.length || app.store && app.listed) && !hosted().some(r => 'c:' + r.ref === chosen)) go('');
  if (chosen.startsWith('w:') && ready() && !swarm()) go('');

  // The node program follows one hosted conversation: the one on screen.
  // The app refuses one that the service has not listed yet, so after a start wait for the list.
  const wanted = after(chosen, 'c:'), follow = app.account.state === 'signedIn' && hosted().some(r => r.ref === wanted) ? wanted : '';
  if (follow !== opened) { opened = follow; tell({do: 'cloudOpen', id: follow}); }
  if (chosen.startsWith('s:')) {
    const {agent, id} = sessionOf(chosen);
    if (kept(agent, id) && (app.reading?.agent !== agent || app.reading.id !== id)) tell({do: 'session', id, text: agent});
  }

  $('join').hidden = !joining;
  $('welcome').hidden = !welcome;
  $('side').hidden = joining || welcome;
  $('work').hidden = joining || welcome || !!chosen;
  $('openSettings').hidden = joining;
  $('panel').hidden = welcome || !chosen;
  if (joining && $('settings').open) $('settings').close();
  for (const b of document.querySelectorAll('[data-do=folder]')) {
    b.textContent = app.folderLabel;
    b.disabled = app.tasks.some(t => ['approved', 'working'].includes(t.state)) || app.swarms.some(moving);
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
    return;
  }
  renderSettings();
  if (welcome) { renderWelcome(); return; }
  renderSide();
  if (chosen) renderThread();
  else { renderStage(); renderScene(); }
}
// Change what is on screen and let the app remember it for the next start.
function go(key) {
  chosen = key;
  const lasting = /^(s:|c:|w:)/.test(key) ? key : '';
  if (lasting !== app.opened) tell({do: 'opened', text: lasting});
  app.opened = lasting;
}
function choose(key) {
  go(key);
  if (!key.startsWith('s:') && app.reading) tell({do: 'closeSession'});
  show(app);
  if (!$('composer').hidden && matchMedia('(pointer:fine)').matches) $('body').focus();
}

// ---- The list of every conversation ----

let from = '';
const day = 86400000;
function items() {
  const all = [];
  const local = agent => ({agent, face: agentMarks[agent], where: agentName(agent), local: true});
  const threads = new Map();
  for (const agent of Object.keys(app.sessions)) for (const s of app.sessions[agent].items) {
    threads.set(keyOf(agent, s.id), {...local(agent), key: keyOf(agent, s.id), title: sessionName(s), folder: s.folder, at: s.updated});
  }
  for (const t of app.tasks) {
    const key = t.session ? keyOf(t.agent, t.session) : 't:' + t.id, known = threads.get(key);
    const state = t.state === 'waiting' ? 'waiting' : open(t) ? 'work' : '';
    // One that ended without a conversation stays only while the app runs.
    const it = known || {...local(t.agent), key, title: t.body, folder: t.folder, at: 0};
    it.at = Math.max(it.at, t.updated);
    it.state = [it.state, state].includes('waiting') ? 'waiting' : it.state || state;
    threads.set(key, it);
  }
  // A step of a coordinated run shows in that run, unless the person went on with it alone.
  const own = new Set(app.tasks.map(t => keyOf(t.agent, t.session)));
  for (const w of app.swarms) for (const s of w.steps) for (const id of s.sessions || []) {
    const key = keyOf(s.agent, id);
    if (!own.has(key) && key !== chosen) threads.delete(key);
  }
  all.push(...threads.values());
  for (const w of app.swarms) all.push({key: 'w:' + w.id, title: w.goal, where: '协调 · ' + w.members.map(m => m.name).join('、'), sign: '⑂', at: w.updated, local: true,
    cloud: w.members.some(m => m.id.startsWith('cloud:')), state: w.state === 'planned' ? 'waiting' : moving(w) ? 'work' : ''});
  for (const r of hosted()) all.push({key: 'c:' + r.ref, title: r.name, where: '云端 · ' + r.stateLabel, face: r.face, sign: r.name[0], pinned: true, cloud: true, state: r.open ? 'work' : ''});
  return all;
}
function renderSide() {
  for (const [id, key] of [['newTalk', 'new:'], ['newSwarm', 'swarm'], ['home', '']]) $(id).setAttribute('aria-pressed', String(key.length > 1 ? chosen.startsWith(key) : chosen === key));
  document.querySelectorAll('[data-from]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.from === from)));
  const words = $('search').value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const found = items().filter(i => !from || i[from]).filter(i => {
    const text = (i.title + ' ' + i.where + ' ' + (i.folder || '')).toLowerCase();
    return words.every(w => text.includes(w));
  });
  const today = new Date().setHours(0, 0, 0, 0);
  const group = i => i.state === 'waiting' ? '等你批准' : i.pinned ? '云端 agent' : i.at >= today ? '今天' : i.at >= today - day ? '昨天' : i.at >= today - 7 * day ? '过去 7 天' : '更早';
  const order = ['等你批准', '云端 agent', '今天', '昨天', '过去 7 天', '更早'];
  found.sort((a, b) => order.indexOf(group(a)) - order.indexOf(group(b)) || (b.at || 0) - (a.at || 0) || a.title.localeCompare(b.title));
  const errors = from === 'cloud' ? [] : Object.entries(app.sessions).filter(([, s]) => s.error).map(([id]) => agentName(id));
  const reading = app.stores.some(id => !app.sessions[id]);
  const box = $('talks'), shown = JSON.stringify([chosen, found, errors, reading, today]);
  if (box.dataset.shown === shown) return;
  box.dataset.shown = shown;
  const place = box.scrollTop, focused = box.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  const rows = [];
  let last = '';
  for (const i of found) {
    if (group(i) !== last) rows.push(el('h2', '', last = group(i)));
    const b = el('button', 'talk'), face = el(i.face ? 'img' : 'span', 'face', i.face ? undefined : i.sign || '?'), words = el('div');
    if (i.face) { face.src = i.face; face.alt = ''; }
    const place = i.folder ? folderName(i.folder) : '';
    words.append(el('b', '', i.title.split('\n')[0].slice(0, 120)), el('small', '', i.where + (place ? ' · ' + place : '')));
    b.append(face, words);
    if (i.state) b.append(el('span', 'state work', i.state === 'waiting' ? '待批准' : '进行中'));
    else if (i.at) b.append(el('time', '', shortTime(i.at, today)));
    b.dataset.key = i.key;
    b.title = i.title.slice(0, 300) + (i.folder ? '\n' + i.folder : '');
    if (i.key === chosen) b.setAttribute('aria-current', 'true');
    b.onclick = () => choose(i.key);
    rows.push(b);
  }
  if (!found.length) rows.push(el('p', 'note', reading ? '正在读取这台 Mac 上的会话。' : words.length ? '没有匹配的对话。' : '还没有对话。'));
  if (errors.length) rows.push(el('p', 'note', '读不出这些应用的会话：' + errors.join('、')));
  box.replaceChildren(...rows);
  box.scrollTop = place;
  if (focused) [...box.children].find(b => b.dataset.key === focused)?.focus();
}
const shortTime = (at, today) => new Date(at).toLocaleString('zh-CN', at >= today ? {hour: '2-digit', minute: '2-digit'} : {month: 'numeric', day: 'numeric'});

function renderStage() {
  $('mac').textContent = app.store ? '云端 agent' : app.name;
  $('phase').className = 'state ' + app.tone;
  $('phase').textContent = app.title;
  $('resume').hidden = !['paused', 'failed'].includes(app.phase);
  $('resume').textContent = app.phase === 'paused' ? '继续收取' : '立即重试';
  const reason = app.reason || app.store && app.account.message || '';
  $('reason').hidden = !reason;
  $('reason').textContent = reason;
  const elsewhere = [...app.tasks.filter(t => t.state === 'waiting').map(t => 't:' + t.id), ...app.swarms.filter(w => w.state === 'planned').map(w => 'w:' + w.id)];
  $('ask').hidden = !elsewhere.length;
  $('ask').textContent = elsewhere.length + ' 项等你批准 ›';
  $('ask').onclick = () => choose(elsewhere[0]);
}
function renderSettings() {
  $('account').textContent = {signedIn: '退出登录', waiting: '等浏览器中登录', restoring: '正在恢复登录', signedOut: '登录'}[app.account.state];
  $('account').title = app.keeps ? '登录保存在这台 Mac 的钥匙串里' : '这个版本没有正式签名，登录只保留到退出 8i';
  $('account').onclick = () => tell({do: app.account.state === 'signedIn' ? 'cloudSignOut' : 'cloudSignIn'});
  $('askEach').checked = app.ask;
  $('login').checked = app.login;
  document.querySelectorAll('[data-theme-choice]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.themeChoice === app.theme)));
  $('pause').textContent = app.phase === 'paused' ? '继续' : '暂停';
  $('pause').dataset.do = app.phase === 'paused' ? 'start' : 'pause';
}

// A cell of the comb leads to the conversation with that agent.
function pick(ref) {
  const r = remote().find(r => r.ref === ref);
  if (r) choose((r.local ? 'n:' : 'c:') + ref);
  else if (runs(ref)) choose('new:' + ref);
  else { $('search').value = agentName(ref); from = 'local'; renderSide(); }
}
const noHosted = () => app.listed ? ['还没有云端 agent', '这个账号还不能给任何云端 agent 发消息。' + HOSTED_ONLY] : ['正在读取云端 agent', ''];
async function renderScene() {
  const box = $('scene');
  if (!locals().length && !remote().length) {
    comb?.dispose(); comb = null;
    box.replaceChildren();
    if (app.phase === 'starting') explain(box, '正在连接', '8i 正在查找这台 Mac 上的 agent。');
    else if (app.store) explain(box, ...noHosted());
    else explain(box, '没有找到 agent', '请先安装并登录 ChatGPT 或 Claude 桌面版，或者 Codex、Claude Code、Antigravity 的 CLI。');
    return;
  }
  const cells = locals().map(a => {
    const tasks = tasksOf(a.id), [state, stateLabel] = status(a);
    return {ref: a.id, name: agentName(a.id), face: agentMarks[a.id], state, stateLabel, memory: tasks.length, open: tasks.some(open),
      linked: app.phase === 'online' && !a.only, local: true, pass: true, active: false};
  });
  // Without an agent of its own this Mac still has a place, so its owner sees what is missing.
  const groups = new Map(cells.length ? [['', {label: app.name, cells}]] : []);
  for (const r of remote()) {
    const key = r.key || r.group;
    if (!groups.has(key)) groups.set(key, {label: r.group, cells: []});
    groups.get(key).cells.push({ref: r.ref, name: r.name, face: r.face, state: r.state, stateLabel: r.stateLabel, memory: r.memory, open: r.open > 0,
      linked: r.state !== '', local: !!r.local, pass: true, active: false});
  }
  if (flat) {
    const list = el('div', 'flat');
    for (const c of [...groups.values()].flatMap(g => g.cells)) {
      const b = el('button', '', c.name);
      b.setAttribute('aria-pressed', String(c.active));
      b.append(el('span', 'state ' + c.state, c.stateLabel));
      b.onclick = () => pick(c.ref);
      list.append(b);
    }
    box.replaceChildren(list);
    return;
  }
  if (comb) { comb.update([...groups.values()]); return; }
  if (loading) return;
  loading = true;
  // Without WebGL the same agents stay reachable as plain buttons.
  try { comb = (await import('/hive/comb.js')).mount(box, pick); } catch (e) { flat = true; tell({do: 'failed', text: '3D: ' + e}); }
  loading = false;
  if (!$('work').hidden) renderScene();
}

// An agent that runs elsewhere. A hosted one talks here, one on another computer in Hive.
function renderRemote(r) {
  const f = $('feed');
  heading(r.face, r.name, r.where, [r.state, r.stateLabel]);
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
  if (account.state === 'restoring') { explain(f, '正在恢复登录', '网络恢复后会自动继续。'); return; }
  const waiting = account.state === 'waiting';
  explain(f, waiting ? '请在浏览器中完成登录' : '登录后就能在这里对话',
    waiting ? '完成后会自动回到这里。' : [account.message, r.memory ? r.memory + ' 个任务，' + r.open + ' 个未完成' : '', seen, '用你在 Hive 中的账号登录。' + (app.keeps ? '登录保存在这台 Mac 的钥匙串里，下次打开不用再登录。' : '这个版本没有正式签名，退出 8i 后要重新登录。')].filter(Boolean).join('。').replaceAll('。。', '。'));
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


// One input for every conversation. A draft stays with it, and new state never touches it.
const drafts = new Map();
let writing = '';
function keepDraft() { if (writing) drafts.set(writing, $('body').value); }
function compose(on, name, hint, notice) {
  $('composer').hidden = !on;
  $('notice').textContent = notice;
  if (!on || writing !== chosen) keepDraft();
  if (!on) { writing = ''; return; }
  $('hint').textContent = hint;
  $('hint').title = hint;
  $('body').placeholder = name;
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
// The page of the app is not a secure context for WebKit, so `randomUUID` can be missing.
const fresh = () => [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, '0')).join('');
function send() {
  const text = $('body').value.trim(), to = after(chosen, 'c:'), id = fresh();
  if (!text || $('composer').hidden) return;
  if (to && new TextEncoder().encode(text).length > 8192) { $('notice').textContent = '消息超过 8192 字节'; return; }
  // The text stays in the field until the person agrees.
  if (to && app.store && !app.agreed) { $('consent').showModal(); return; }
  if (chosen === 'swarm' && !(picks.lead && picks.members.size)) { $('notice').textContent = '请先选一个主持的 agent 和至少一个成员'; return; }
  $('body').value = '';
  drafts.delete(chosen);
  growBody();
  if (to) tell({do: 'cloudSend', id: to, text});
  else if (chosen === 'swarm') {
    tell({do: 'swarmPlan', id, text, lead: picks.lead, members: [...picks.members]});
    begun = id;
    choose('w:' + id);
  } else if (chosen.startsWith('new:')) {
    tell({do: 'say', id: starter(), text, task: id});
    choose('t:here-' + id);
  } else {
    const {agent, id: session} = sessionOf(chosen);
    tell({do: 'say', id: agent, text, session, task: id});
  }
  $('feed').scrollTop = $('feed').scrollHeight;
}

// ---- The conversation on screen ----

function heading(face, name, small, state, tip = '') {
  const title = el('div'), mark = el(face ? 'img' : 'span', 'face', face ? undefined : name[0]);
  if (face) { mark.src = face; mark.alt = ''; } else mark.setAttribute('aria-hidden', 'true');
  title.append(el('h1', '', name), el('small', '', small));
  title.title = tip;
  $('who').replaceChildren(mark, title, ...(state ? [el('span', 'state ' + state[0], state[1])] : []));
}
// Draw only when something changed: a new drawing drops the reader's text selection.
function draw(content, nodes) {
  const f = $('feed'), shown = JSON.stringify([chosen, content]);
  if (f.dataset.shown === shown) return;
  const settle = keepPlace(f, chosen);
  f.dataset.shown = shown;
  f.replaceChildren();
  nodes(f);
  settle();
}
function renderThread() {
  for (const id of ['inHive', 'inApp', 'signIn', 'fresh']) $(id).hidden = true;
  const ref = after(chosen, 'c:') || after(chosen, 'n:');
  if (ref) {
    const r = remote().find(r => r.ref === ref);
    if (r) { renderRemote(r); return; }
    heading('', '…', '', null);
    compose(false, '', '', '');
    draw('', f => explain(f, '正在连接', ''));
  } else if (chosen.startsWith('s:')) renderSession();
  else if (chosen.startsWith('t:')) renderTask();
  else if (chosen.startsWith('w:')) renderSwarm();
  else if (chosen === 'swarm') renderSwarmForm();
  else renderNew();
}
const when = ms => new Date(ms).toLocaleString('zh-CN', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'});
// Some requests hold nothing but markup. Their folder still tells them apart.
const sessionName = s => s?.title || (folderName(s?.folder || '') || '未知文件夹') + ' 中的会话';

// A conversation that an app keeps on this Mac, with what 8i runs in it right now. The
// text is read for this window only.
function renderSession() {
  const {agent, id} = sessionOf(chosen), s = kept(agent, id), a = runs(agent);
  const reading = app.reading?.agent === agent && app.reading.id === id ? app.reading : null;
  const mine = app.tasks.filter(t => t.agent === agent && t.session === id);
  const folder = s?.folder || mine[0]?.folder || '';
  heading(agentMarks[agent], s ? sessionName(s) : mine[0]?.body.split('\n')[0].slice(0, 80) || '对话', agentName(agent) + (folder ? ' · ' + folder.replace(app.home, '~') : ''),
    mine.some(open) ? ['work', '处理中'] : null, folder);
  $('inApp').hidden = !(reading && app.readingOpens);
  $('signIn').hidden = a?.signedIn !== false;
  $('signIn').onclick = () => tell({do: 'signIn', id: agent});
  const why = !a ? agentName(agent) + ' 在这台 Mac 上没有可以调用的 CLI，这里只能查看。'
    : !folder || folder === app.home ? '这个对话不在一个具体的项目文件夹里，请在它自己的应用里继续。' : !ready() ? '连接后才能继续这个对话。' : '';
  compose(!why, '继续这个对话', '在 ' + folder.replace(app.home, '~') + ' 中运行，不经过 Hive', why);
  // A task that ended before the last reading is part of the text already.
  const live = mine.filter(t => open(t) || t.state !== 'completed' || !reading?.messages || t.updated > reading.at);
  draw([reading?.messages, reading?.error, live, !!s, !!app.sessions[agent]], f => {
    if (reading?.error) explain(f, '读不出这个会话', reading.error);
    else if (reading && !reading.messages || !reading && !mine.length && !app.sessions[agent]) explain(f, '正在读取', '');
    else if (!reading && !live.length) explain(f, '找不到这个会话', '它可能已被删除或归档。');
    const said = new Set();
    for (const m of reading?.messages || []) {
      const box = el('section', 'turn');
      box.append(m.role === 'user' ? el('div', 'bubble', m.text) : prose(m.text));
      if (m.role === 'user') said.add(m.text.trim());
      f.append(box);
    }
    for (const t of live) f.append(turn(t, !open(t) && said.has(t.body.trim())));
  });
}
// A task that has no conversation yet: it waits, it just started, or it never got one.
function renderTask() {
  const t = app.tasks.find(t => 't:' + t.id === chosen);
  heading(agentMarks[t?.agent], t ? agentName(t.agent) : '新对话', t ? (t.here ? '' : '来自 Hive · ') + t.folder.replace(app.home, '~') : '', null);
  compose(false, '', '', '');
  draw(t, f => { if (t) f.append(turn(t)); else explain(f, '正在开始', ''); });
}
// The agent for a new conversation: the one that was picked, or the first that can work.
const starter = () => after(chosen, 'new:') || (app.agents.find(a => a.signedIn !== false) || app.agents[0])?.id || '';
function renderNew() {
  const id = starter(), a = runs(id);
  heading(agentMarks[id], '新对话', a ? agentName(id) + ' ' + a.version : '', a ? status(a) : null, a?.path || '');
  $('signIn').hidden = a?.signedIn !== false;
  $('signIn').onclick = () => tell({do: 'signIn', id});
  $('fresh').hidden = !a;
  $('fresh').onclick = () => {
    tell({do: 'fresh', id});
    $('fresh').textContent = '下个任务是新对话';
    setTimeout(() => { $('fresh').textContent = 'Hive 任务另起对话'; }, 2500);
  };
  compose(!!a && ready(), '给 ' + agentName(id) + ' 发消息', '在 ' + app.folderLabel + ' 中运行，不经过 Hive', a && !ready() ? '连接后就能在这里开始。' : '');
  draw([id, app.agents, hosted(), app.listed], f => {
    const blank = app.store ? explain(f, ...(hosted().length ? ['和谁聊？', ''] : noHosted()))
      : explain(f, a ? '和谁聊？' : '没有可以调用的 CLI', a ? '' : '请先安装并登录 ChatGPT 或 Claude 桌面版，或者 Codex、Claude Code、Antigravity 的 CLI。');
    const box = el('div', 'picks');
    const add = (key, face, name, note, on) => {
      const b = el('button', 'pick'), mark = el(face ? 'img' : 'span', 'face', face ? undefined : name[0]);
      if (face) { mark.src = face; mark.alt = ''; }
      b.append(mark, el('b', '', name), el('small', '', note));
      b.setAttribute('aria-pressed', String(on));
      b.onclick = () => choose(key);
      box.append(b);
    };
    for (const x of app.agents) add('new:' + x.id, agentMarks[x.id], agentName(x.id), x.signedIn === false ? '本机 · 未登录' : '本机', x.id === id);
    for (const r of hosted()) add('c:' + r.ref, r.face, r.name, '云端 · ' + r.stateLabel, false);
    blank.append(box);
  });
}

// ---- One goal, several agents ----

const moving = w => ['planning', 'running', 'summing'].includes(w.state);
const swarmStates = {planning: '正在拆分计划，还没有改动任何东西', planned: '计划等你批准，还没有运行', running: '正在运行', summing: '正在汇总结果', completed: '已完成', failed: '没有完成', stopped: '你已停止', interrupted: '8i 退出时中断了，不会自动重跑'};
const stepStates = {'': '等前面的步骤', queued: '排队中', working: '正在处理', completed: '已完成', failed: '未完成', declined: '被拒绝', interrupted: '已中断', cancelled: '已取消', expired: '已过期', skipped: '已跳过，前面的步骤没有完成'};
const picks = {lead: '', members: new Set(), touched: false};
let begun = '';
const swarm = () => app.swarms.find(w => 'w:' + w.id === chosen) || (chosen === 'w:' + begun ? {id: begun, goal: '', members: [], steps: [], state: 'planning', error: '', summary: ''} : null);
const edits = new Map(), unfolded = new Set();

function renderSwarmForm() {
  const leads = app.agents.filter(a => ['codex', 'claude'].includes(a.id)), signedIn = app.account.state === 'signedIn';
  if (!picks.touched) {
    picks.lead = (leads.find(a => a.signedIn !== false) || leads[0])?.id || '';
    // Every further member spends that agent's quota, so the person adds them.
    picks.members = new Set(picks.lead ? [picks.lead] : []);
  }
  const all = [...app.agents.map(a => ({id: a.id, name: agentName(a.id), face: agentMarks[a.id], note: a.signedIn === false ? '本机 · 未登录' : '本机'})),
    ...hosted().map(r => ({id: 'cloud:' + r.ref, name: r.name, face: r.face, note: signedIn ? '云端 · ' + r.stateLabel : '云端 · 先登录', off: !signedIn}))];
  for (const id of picks.members) if (!all.some(m => m.id === id && !m.off)) picks.members.delete(id);
  heading('', '协调多个 agent', '', null);
  compose(ready() && !!leads.length, '写下你要达成的目标', '先出计划，你批准后才会运行 · ' + app.folderLabel, '');
  draw([all, leads.map(a => a.id), app.account.state, picks.lead, [...picks.members]], f => {
    const blank = explain(f, '一个目标，几个 agent 一起做', leads.length ? '主持的 agent 先把目标拆成步骤。你可以改计划，批准后没有先后关系的步骤会同时运行，最后汇总结果。' : '主持需要这台 Mac 上有 Codex 或 Claude Code。');
    blank.classList.add('wide');
    if (!leads.length) return;
    const group = (title, list, on, press) => {
      const box = el('div', 'picks');
      for (const m of list) {
        const b = el('button', 'pick'), mark = el(m.face ? 'img' : 'span', 'face', m.face ? undefined : m.name[0]);
        if (m.face) { mark.src = m.face; mark.alt = ''; }
        b.append(mark, el('b', '', m.name), el('small', '', m.note));
        b.disabled = !!m.off;
        b.setAttribute('aria-pressed', String(on(m.id)));
        b.onclick = () => { picks.touched = true; press(m.id); show(app); };
        box.append(b);
      }
      blank.append(el('h3', '', title), box);
    };
    group('主持', all.filter(m => leads.some(a => a.id === m.id)), id => picks.lead === id, id => { picks.lead = id; });
    group('成员', all, id => picks.members.has(id), id => { if (!picks.members.delete(id)) picks.members.add(id); });
    if (!signedIn && hosted().length) {
      const b = el('button', 'quiet', app.account.state === 'waiting' ? '请在浏览器中完成登录' : '登录后加入云端 agent');
      b.onclick = () => tell({do: 'cloudSignIn'});
      blank.append(b);
    }
  });
}
function renderSwarm() {
  const w = swarm();
  const names = new Map((w?.members || []).map(m => [m.id, m.name]));
  heading('', '协调', w ? [...names.values()].join('、') : '', w && moving(w) ? ['work', '进行中'] : null);
  compose(false, '', '', '');
  if (!w) { draw('', f => explain(f, '正在读取', '')); return; }
  const plan = w.state === 'planned';
  if (plan && !edits.has(w.id)) edits.set(w.id, w.steps.map(s => ({title: s.title, agent: s.agent, prompt: s.prompt, after: [...s.after]})));
  if (!plan) edits.delete(w.id);
  const steps = plan ? edits.get(w.id) : w.steps, signedIn = app.account.state === 'signedIn';
  const cloudOpen = steps.some(s => s.agent.startsWith('cloud:') && s.state !== 'completed') && !signedIn;
  draw([w, steps.length, cloudOpen], f => {
    const box = el('section', 'turn');
    if (w.goal) box.append(el('div', 'bubble', w.goal));
    box.append(el('p', 'activity' + (moving(w) ? ' live' : ''), swarmStates[w.state] || w.state));
    if (w.error) box.append(el('p', 'detail', w.error));
    if (w.summary) box.append(prose(w.summary));
    const links = githubLinks([w.summary, ...w.steps.map(s => s.reply)].join('\n'));
    if (links.size) box.append(outputCard(links));
    steps.forEach((s, i) => box.append(stepCard(w, s, i, names, plan)));
    if (cloudOpen && !moving(w)) box.append(el('p', 'activity', '计划里有云端步骤，运行前请先登录云端账号。'));
    if (cloudOpen && w.state === 'running') box.append(el('p', 'activity', '云端登录已失效。登录后会继续查看云端步骤的结果。'));
    const row = el('div', 'choices');
    if (cloudOpen) row.append(button('quiet', '登录云端账号', {do: 'cloudSignIn'}));
    if (plan) {
      const b = el('button', 'gold', '批准并运行');
      b.disabled = !steps.length || cloudOpen || !ready();
      b.onclick = () => { b.disabled = true; tell({do: 'swarmRun', id: w.id, steps}); };
      row.append(b);
    }
    if (moving(w)) row.append(button('quiet', '停止', {do: 'swarmStop', id: w.id}));
    if (['failed', 'stopped', 'interrupted'].includes(w.state)) {
      const b = button('gold', w.steps.length ? '继续没完成的步骤' : '重新拆分', {do: 'swarmRun', id: w.id});
      b.disabled = cloudOpen;
      row.append(b);
    }
    if (!moving(w)) row.append(button('quiet', '删除', {do: 'swarmForget', id: w.id}));
    if (w.state === 'stopped' && w.steps.some(s => s.agent.startsWith('cloud:') && s.state === 'interrupted')) row.append(el('small', '', '已经发到云端的步骤收不回来，云端可能仍会完成它。'));
    box.append(row);
    if (w.summary) box.append(foot(w.summary, w.updated));
    f.append(box);
  });
}
function stepCard(w, s, i, names, plan) {
  const card = el('article', 'part'), head = el('header'), local = !s.agent.startsWith('cloud:');
  const face = local ? agentMarks[s.agent] : portraits[names.get(s.agent)];
  const mark = el(face ? 'img' : 'span', 'face', face ? undefined : (names.get(s.agent) || '?')[0]);
  if (face) { mark.src = face; mark.alt = ''; }
  const cls = {completed: 'on', working: 'work', queued: 'work', failed: 'late'}[s.state] || '';
  head.append(mark, el('b', '', (i + 1) + '. ' + s.title), el('small', '', (names.get(s.agent) || s.agent) + (local ? '' : ' · 云端')), el('span', 'grow'));
  if (!plan) head.append(el('span', 'state ' + cls, stepStates[s.state] + (s.steps ? ' · ' + s.steps + ' 个步骤' : '')));
  card.append(head);
  if (s.after.length) card.append(el('p', 'note', (local ? '带上步骤 ' : '会把步骤 ') + s.after.map(n => n + 1).join('、') + (local ? ' 的结果' : ' 的结果发到云端')));
  if (plan) {
    const text = el('textarea');
    text.value = s.prompt;
    text.rows = Math.min(10, Math.max(2, Math.ceil(s.prompt.length / 45)));
    text.setAttribute('aria-label', '步骤 ' + (i + 1) + ' 的内容');
    text.oninput = () => { s.prompt = text.value; };
    const drop = el('button', 'quiet', '去掉');
    drop.onclick = () => {
      const kept = edits.get(w.id);
      kept.splice(i, 1);
      // The numbers name positions, so they move with the list.
      for (const k of kept) k.after = k.after.filter(n => n !== i).map(n => n > i ? n - 1 : n);
      show(app);
    };
    head.append(drop);
    card.append(text);
    return card;
  }
  const fold = (name, body) => {
    const d = el('details'), key = [w.id, i, name].join();
    d.open = unfolded.has(key);
    d.ontoggle = () => { if (d.open) unfolded.add(key); else unfolded.delete(key); };
    d.append(el('summary', '', name), body);
    card.append(d);
  };
  fold('内容', el('p', 'detail', s.prompt));
  if (s.reply) fold('回复', s.state === 'failed' ? el('p', 'detail', s.reply) : prose(s.reply));
  return card;
}

function button(cls, text, message) {
  const b = el('button', cls, text);
  b.onclick = () => { b.disabled = true; tell(message); };
  return b;
}
function turn(t, said = false) {
  // The whole text is shown, because this is what the person approves.
  const box = el('section', 'turn'), choices = el('div', 'choices');
  if (!said) box.append(el('div', 'bubble', t.body));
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
document.querySelectorAll('[data-from]').forEach(b => { b.onclick = () => { from = b.dataset.from; renderSide(); }; });
$('search').oninput = renderSide;
$('newTalk').onclick = () => choose('new:');
$('newSwarm').onclick = () => choose('swarm');
$('home').onclick = () => choose('');
$('inApp').onclick = () => tell({do: 'openSession'});
addEventListener('keydown', e => {
  if (!e.metaKey || !app || $('side').hidden) return;
  if (e.key === 'n') { e.preventDefault(); choose('new:'); }
  if (e.key === 'f' || e.key === 'k') { e.preventDefault(); $('search').select(); }
});
document.querySelectorAll('[data-zoom]').forEach(b => { b.onclick = () => comb?.zoom(Number(b.dataset.zoom)); });
document.querySelectorAll('[data-theme-choice]').forEach(b => { b.onclick = () => tell({do: 'theme', text: b.dataset.themeChoice}); });
$('setup').onsubmit = e => { e.preventDefault(); tell({do: 'start', text: $('name').value}); };
$('copyCode').onclick = () => {
  tell({do: 'copy', text: app.code});
  $('copyCode').textContent = '已复制';
  setTimeout(() => { $('copyCode').textContent = '复制代码'; }, 1500);
};
$('send').onclick = send;
$('refuse').onclick = () => $('consent').close();
$('agree').onclick = () => { $('consent').close(); tell({do: 'cloudAgree'}); app.agreed = true; send(); };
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
