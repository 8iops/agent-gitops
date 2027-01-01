'use strict';
const $ = id => document.getElementById(id);
const origin = 'https://eighti.service.re8ch.com';
// 8i.fyi signs people in itself, where that service is in place. Without it, the page
// moves to the runtime's own address, which has its own sign-in.
const site = location.origin !== origin && location.protocol === 'https:';
if (site) {
  const signIn = '/auth/start?source=re8ch&return_to=/hive/';
  $('login').href = signIn;
  $('navigator').setAttribute('account-href', signIn);
  $('navigator').render?.();
}
const ready = !site ? Promise.resolve(true) : fetch('/auth/session', {cache:'no-store', signal:AbortSignal.timeout(20000)})
  .then(r => r.ok && r.json()).then(s => !!s.defaultSource).catch(() => false)
  .then(ok => { if (!ok) location.replace(origin + '/hive/' + location.hash); return ok; });

// An idle agent checks in about every 5 minutes and one turn may take 500 seconds.
const FRESH = 600000;
const messageStates = {working:'处理中',deferred:'等待重试',queued:'已排队',received:'已收取',completed:'已回复',failed:'未完成',declined:'本机已拒绝',interrupted:'已中断',cancelled:'已取消',expired:'已过期'};
const settled = x => !['working','deferred','queued','received'].includes(x.state);
const roles = {Coordinator:'协调',Research:'研究',Planning:'规划',Implementation:'实现',Review:'评审',Testing:'测试',Security:'安全',Release:'发布',Operations:'运维',Reporting:'汇报'};
let workspace = history.state?.hiveWorkspace || '';
let portraits = {}, nodes = null, data = null, directory = null, catalog = null;
let members = [], visitors = [], selected = new Set(), multi = false, panelOpen = false, tab = 'talk';
let busy = false, sending = false, epoch = 0;
const drafts = new Map();
const touch = matchMedia('(pointer: coarse)'), wide = matchMedia('(min-width: 1700px)');

const stamp = v => v ? new Date(v).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'}) : '—';
const fullTime = t => new Date(t).toLocaleString('zh-CN',{hour12:false});
const age = v => Date.now() - Date.parse(v);
function ago(v) {
  const minutes = Math.floor(age(v) / 60000);
  return minutes < 1 ? '刚刚' : minutes < 60 ? minutes + ' 分钟前' : stamp(v);
}

// Membership comes from the inbox routes the server granted and the organization
// directory. The page keeps no list of its own.
function buildMembers() {
  const listed = new Map((directory?.agents || []).map(a => [a.agentRef, a]));
  members = data.routes.filter(r => r.routeRef === 'direct:' + r.agentRef).map(r => {
    const entry = listed.get(r.agentRef);
    listed.delete(r.agentRef);
    return {ref:r.agentRef, name:entry?.displayName || r.label, role:entry?.roleTitle || '', avatar:entry?.avatarUrl, route:r, entry};
  });
  for (const a of listed.values()) members.push({ref:a.agentRef, name:a.displayName || a.agentRef, role:a.roleTitle || '', avatar:a.avatarUrl, entry:a});
  // Agents on the caller's own computers. The server lists them to nobody else.
  for (const n of nodes?.nodes || []) for (const a of n.agents.length ? n.agents : [{id:''}]) {
    const ref = 'local:' + n.nodeRef + ':' + a.id;
    const short = localAgents[a.id] || (n.seenAt ? '未上报 CLI' : '正在连接');
    members.push({ref, short, name:short + ' · ' + n.name, role:'', local:n, cli:a,
      route:{routeRef:ref, seenAt:n.seenAt, expiresAt:a.id ? '9999-12-31T00:00:00Z' : 0}});
  }
  for (const ref of selected) if (!member(ref)) selected.delete(ref);
}
const member = ref => members.find(m => m.ref === ref || m.route?.routeRef === ref);
const enabled = m => !!m?.route && m.cli?.signedIn !== false && Date.parse(m.route.expiresAt) > Date.now();
const localTasks = m => nodes.tasks.filter(t => t.nodeRef === m.local.nodeRef && t.agent === m.cli.id).map(t => ({...t, messageRef:t.taskRef}));
const messagesFor = m => m.local ? localTasks(m) : m.route ? data.messages.filter(x => x.routeRef === m.route.routeRef) : [];
const picked = () => [...selected].map(member);

// Check-in, task and permission stay separate: one dot must not stand for all three.
// The directory heartbeat is used only for agents without an inbox route.
function checkin(m) {
  if (m.local) return m.local.online ? '在线' : m.local.seenAt ? '离线，上次连接 ' + ago(m.local.seenAt) : '还没有连接';
  if (!m.route) return m.entry.heartbeatAt ? (age(m.entry.heartbeatAt) < FRESH ? '目录心跳 ' : '目录心跳停在 ') + ago(m.entry.heartbeatAt) : '没有心跳记录';
  if (!m.route.seenAt) return '从未签到';
  return ago(m.route.seenAt) + (age(m.route.seenAt) < FRESH ? '签到' : '，之后没有签到');
}
function task(m) {
  if (!m.route) return '无法查看';
  const messages = messagesFor(m);
  const open = messages.filter(x => !settled(x));
  const active = open.find(x => x.state === 'working') || open.at(-1);
  if (!active) return messages.length ? (m.local ? '任务都已结束' : '你的任务都已回复') : '你还没有派发任务';
  return messageStates[active.state] + (open.length > 1 ? '，共 ' + open.length + ' 项未完成' : '');
}
function status(m) {
  // A closed laptop is normal, so an offline computer turns grey and is not a fault.
  if (m.local) {
    if (!m.local.online) return ['', m.local.seenAt ? '离线' : '正在连接'];
    if (!m.cli.id) return ['late', '待检查'];
    if (messagesFor(m).some(x => x.state === 'working')) return ['work', '处理中'];
    if (m.cli.signedIn === false) return ['late', '待登录'];
    return ['on', m.cli.signedIn === true ? '可派发' : '登录未确认'];
  }
  const seen = m.route ? m.route.seenAt : m.entry.heartbeatAt;
  const fresh = seen && age(seen) < FRESH;
  if (fresh && m.ref.startsWith('centurion-')) {
    if (m.entry?.state === 'degraded') return ['late', '回复延迟'];
    if (m.entry?.state === 'working') return ['work', '处理中'];
  }
  if (fresh && messagesFor(m).some(x => x.state === 'working')) return ['work', '处理中'];
  if (fresh) return ['on', m.route ? '可用' : '在线'];
  // The directory heartbeat can stop while the agent runs, so it never proves an outage.
  if (!m.route) return m.ref.startsWith('centurion-') ? ['late', seen ? '签到过期' : '未签到'] : ['', '状态未知'];
  return seen ? ['late', '失联'] : ['', '未签到'];
}

const portrait = m => m.local ? agentMarks[m.cli.id] : portraits[m.name];
function face(m) {
  const source = portrait(m) || (m.avatar?.startsWith('data:image/') ? m.avatar : '');
  const node = el(source ? 'img' : 'span', 'face', source ? undefined : [...m.name][0]);
  if (source) { node.src = source; node.alt = ''; } else node.setAttribute('aria-hidden', 'true');
  return node;
}
function renderOutputs(m) {
  const box = $('outputs'), links = m ? githubLinks(messagesFor(m).map(x => x.reply).join('\n')) : new Map();
  box.replaceChildren(links.size ? outputCard(links) : el('small', '', '回复里还没有 GitHub 链接'));
}

function updateWorkspace() {
  const nav = $('navigator'), fallback = $('workspace'), orgs = data?.organizations || [];
  const ready = typeof nav.setWorkspaceDirectory === 'function';
  if (ready) nav.setWorkspaceDirectory(data ? {selected:data.organizationRef,organizations:orgs} : null);
  fallback.hidden = !orgs.length || (ready && !matchMedia('(max-width:820px)').matches);
  fallback.replaceChildren(...orgs.map(o => new Option(o.label || o.ref, o.ref, false, o.ref === data.organizationRef)));
}
function chooseWorkspace(ref) {
  if (!data?.organizations?.some(o => o.ref === ref) || ref === data.organizationRef || sending) return;
  keepDraft();
  if ([...drafts.values()].some(Boolean) && !confirm('切换本页组织会清空未发送的草稿，继续吗？')) { updateWorkspace(); return; }
  workspace = ref;
  history.replaceState({...history.state,hiveWorkspace:ref}, '', location.pathname);
  clear();
  refresh();
}
$('navigator').addEventListener('re8ch-workspace-change', e => chooseWorkspace(e.detail.ref));
$('workspace').onchange = e => chooseWorkspace(e.target.value);
customElements.whenDefined('re8ch-navigator').then(updateWorkspace);
matchMedia('(max-width:820px)').addEventListener('change', updateWorkspace);

// A draft belongs to its recipients, so changing agent never redirects it.
const draftKey = () => [...selected].sort().join();
function keepDraft() { drafts.set(draftKey(), $('body').value); }
function select(change) {
  keepDraft();
  change();
  $('body').value = drafts.get(draftKey()) || '';
  $('notice').textContent = '';
}
function choose(ref) {
  if (sending) return;
  // A visitor has no inbox, so the only next step is to sign in.
  if (!data) { $('login').focus(); return; }
  if (multi && !enabled(member(ref))) return;
  if ($('deviceScope').value && member(ref) && deviceOf(member(ref)) !== $('deviceScope').value) $('deviceScope').value = '';
  chosenRun = '';
  select(() => {
    if (!multi) selected = new Set([ref]);
    else if (!selected.delete(ref)) selected.add(ref);
  });
  if (!multi) { panelOpen = true; if (tab === 'history') openHistory(); }
  render();
}
function closePanel() {
  if (sending) return;
  panelOpen = false;
  if (!multi) select(() => { selected = new Set(); });
  tab = 'talk'; resetHistory(); render();
}

function render() {
  updateWorkspace();
  $('signin').hidden = !!data;
  $('panel').hidden = !data || !panelOpen;
  for (const id of ['openCatalog','logout','controls','multi']) $(id).hidden = !data;
  $('addNode').hidden = !nodes;
  $('devices').hidden = !data?.deviceReview;
  if (!data?.deviceReview && $('deviceReview').open) $('deviceReview').close();
  renderStage();
  renderScene();
  if (!data) return;
  if (panelOpen) renderDetail();
  address();
}
// The address names the open agent, so a reload or a shared link returns to it.
function address() {
  if (panelOpen && tab === 'history') return;
  const m = panelOpen && !multi ? picked()[0] : null, hash = enabled(m) ? '#thread/' + m.ref : viewHash();
  if (location.hash !== hash) {
    history.replaceState(history.state, '', location.pathname + location.search + hash);
  }
}
if (!/Mac|iPhone|iPad/.test(navigator.platform)) $('jump').querySelector('kbd').textContent = 'Ctrl K';
let stream = 'all';
const needsReview = x => ['deferred','failed','interrupted','expired','declined'].includes(x.state);
const roleName = m => m.local ? m.local.name : roles[m.role] || m.role || '成员';
const eventTime = x => x.updatedAt || x.ackedAt || x.createdAt;
function recentEvents() {
  return members.flatMap(m => messagesFor(m).map(x => ({m,x})))
    .sort((a,b) => Date.parse(eventTime(b.x)) - Date.parse(eventTime(a.x)));
}

function rowFor(m, x) {
  const b = el('button','person'), info = el('span','identity');
  b.dataset.ref = m.ref;
  b.append(face(m), info);
  const title = el('strong','',m.name);
  info.append(title);
  if (x) {
    const t = eventTime(x);
    b.dataset.message = x.messageRef;
    title.append(el('small','',ago(t)));
    title.lastChild.title = fullTime(t);
    info.append(el('span','subject',x.body),el('small',needsReview(x) ? 'alert' : x.state === 'working' ? 'running' : '',(x.protocol ? x.protocol + ' · ' : '') + (messageStates[x.state] || x.state)));
  } else {
    const [cls,label] = status(m);
    const open = openTasks(m);
    info.append(el('small','',roleName(m) + (open ? ' · ' + open + ' 项进行中' : '')));
    b.append(el('span','state '+(cls === 'work' ? 'on' : cls),['on','work'].includes(cls) ? '在线' : label));
    b.setAttribute('aria-pressed',selected.has(m.ref));
  }
  b.disabled = sending || (multi && (!enabled(m) || !!x));
  b.onclick = () => {
    if (sending || !member(m.ref)) return;
    $('finder').close();
    if (x) { tab = 'talk'; resetHistory(); summaryOpen = false; renderSummary(); }
    choose(m.ref);
    if (x) {
      const target = [...$('feed').children].find(n => n.dataset.message === x.messageRef);
      target?.scrollIntoView({block:'center'});
      target?.focus({preventScroll:true});
    }
  };
  return b;
}

// Keep keyboard focus and scroll position across periodic workspace refreshes.
function replaceRows(box, rows, empty) {
  const prior = document.activeElement;
  const restore = box.contains(prior);
  const top = box.scrollTop;
  box.replaceChildren(...(rows.length ? rows : [el('p','muted',empty)]));
  if (restore) rows.find(b => b.dataset.ref === prior.dataset.ref && b.dataset.message === prior.dataset.message)?.focus({preventScroll:true});
  box.scrollTop = top;
}
// Numbers an agent shared. The bar follows the first column, the title opens the same view on GitHub.
function dataTable({title, columns, rows, url}) {
  const table = el('table', 'numbers'), caption = el('caption'), open = el('a', '', title + ' ↗'), head = el('tr'), most = Math.max(...rows.map(r => r.values[0]), 1e-9);
  open.href = url; open.target = '_blank'; open.rel = 'noopener'; caption.append(open);
  head.append(el('th', '', ''), ...columns.map(c => el('th', '', c)));
  table.append(caption, head, ...rows.map(r => {
    const row = el('tr'), name = el('td', '', r.label), bar = el('i');
    bar.style.width = 100 * r.values[0] / most + '%'; name.append(bar);
    row.append(name, ...r.values.map(v => el('td', '', String(v))));
    return row;
  }));
  return table;
}
// What the agents say to each other, one conversation per GitHub topic or private pair.
const named = ref => ref[0].toUpperCase() + ref.slice(1);
function talkTopics() {
  const topics = new Map();
  for (const m of members) for (const t of m.route?.usage?.activity?.talks || []) {
    const direct = t.channel === 'direct', pair = [m.name, named(t.to)].sort().join(' 和 ');
    const key = direct ? 'direct/' + pair.replace(' 和 ', '+') : t.repository + '#' + t.number;
    if (!topics.has(key)) topics.set(key, {key, direct, repository:direct ? '' : t.repository, title:direct ? pair : '', lines:[],
      where:direct ? '私信' : (t.channel === 'discussion' ? '讨论区 · ' : '') + key,
      url:direct ? '' : 'https://github.com/' + t.repository + (t.channel === 'discussion' ? '/discussions/' : '/issues/') + t.number});
    const topic = topics.get(key);
    topic.title ||= t.title; topic.lines.push({m, t});
  }
  for (const topic of topics.values()) {
    topic.title ||= topic.key;
    topic.lines.sort((a, b) => a.t.at - b.t.at);
    topic.at = topic.lines.at(-1).t.at * 1000;
    topic.people = [...new Set(topic.lines.flatMap(({m, t}) => [m.name, named(t.to)]))];
  }
  return [...topics.values()].sort((a, b) => b.at - a.at);
}
function topicRow(topic) {
  const b = el('button', 'person'), info = el('span', 'identity'), title = el('strong', '', topic.title), last = topic.lines.at(-1);
  b.dataset.ref = b.dataset.message = topic.key;
  title.append(el('small', '', ago(new Date(topic.at).toISOString())));
  info.append(title, el('span', 'subject', last.m.name + '：' + last.t.text), el('small', '', topic.where + ' · ' + topic.lines.length + ' 条'));
  b.append(face(last.m), info);
  b.setAttribute('aria-pressed', !panelOpen && topic.key === openTopic);
  b.disabled = sending;
  b.onclick = () => { openTopic = topic.key; if (panelOpen) closePanel(); else render(); };
  return b;
}
function lineOf({m, t}) {
  const line = el('article', 'said'), body = el('div'), who = el('strong', '', m.name + ' → ' + named(t.to));
  who.append(el('small', '', ago(new Date(t.at * 1000).toISOString())));
  body.append(who, el('p', '', t.text));
  if (t.image) {
    const open = el('a', 'shown'), image = el('img');
    open.href = image.src = t.image; open.target = '_blank'; open.rel = 'noopener';
    image.alt = m.name + ' 附上的页面截图'; image.loading = 'lazy'; image.referrerPolicy = 'no-referrer';
    open.append(image); body.append(open);
  }
  if (t.data) body.append(dataTable(t.data));
  line.append(face(m), body);
  return line;
}
let view = 'map', openTopic = '';
const narrow = matchMedia('(max-width:820px)');
function renderReader(topics) {
  const topic = topics.find(t => t.key === openTopic), box = $('reader');
  box.hidden = !data || view !== 'chat' || panelOpen || (narrow.matches && !topic);
  if (box.hidden) return;
  // Redrawing an unchanged conversation would drop the reader's text selection.
  const shown = topic ? JSON.stringify([topic.key, topic.lines.map(({t}) => [t.at, t.text]), topic.people.map(name => enabled(members.find(m => m.name === name)))]) : 'none';
  if (box.dataset.shown === shown) return;
  const same = box.dataset.key === openTopic, top = $('lines').scrollTop;
  box.dataset.shown = shown; box.dataset.key = openTopic;
  $('topicLink').hidden = !topic?.url;
  $('join').hidden = !topic;
  if (!topic) { $('topic').replaceChildren(); $('lines').replaceChildren(el('p', 'muted', '还没有收到同事之间的对话。')); return; }
  $('topic').replaceChildren(el('h1', '', topic.title), el('small', '', topic.where));
  if (topic.url) $('topicLink').href = topic.url;
  $('lines').replaceChildren(...topic.lines.map(lineOf));
  $('lines').scrollTop = same ? top : 0;
  $('join').replaceChildren(el('span', '', '加入讨论，问'), ...topic.people.map(name => members.find(m => m.name === name)).filter(enabled).map(m => {
    const b = el('button'); b.append(face(m), m.name);
    b.onclick = () => {
      choose(m.ref);
      if (!$('body').value) $('body').value = '关于“' + topic.title + '”' + (topic.url ? ' ' + topic.url : '') + '：';
      renderDetail(); $('body').focus();
    };
    return b;
  }));
}
function setView(next, keep) {
  view = next;
  $('hive').dataset.view = next;
  for (const item of $('views').querySelectorAll('[data-view]')) item.setAttribute('aria-pressed', item.dataset.view === next);
  $('signinTitle').textContent = next === 'chat' ? '登录后查看 agent 之间的对话' : '登录后查看对话和派发任务';
  sessionStorage.setItem('hiveView', next);
  if (keep) return;
  if (narrow.matches) openTopic = ''; // The tab leads to the list, not to the last topic.
  if (multi && next !== 'map') $('multi').click();
  if (panelOpen) closePanel(); else render();
}
const viewHash = () => view === 'chat' ? '#chat' : '';
addEventListener('hashchange', () => { if (['#chat', '#map'].includes(location.hash)) setView(location.hash.slice(1)); });
narrow.addEventListener('change', render);
$('repository').onchange = () => renderStream();
$('closeTopic').onclick = () => { openTopic = ''; render(); };
function renderStream() {
  const topics = talkTopics(), picker = $('repository'), repositories = [...new Set(topics.map(t => t.repository).filter(Boolean))].sort();
  if (picker.dataset.options !== repositories.join()) {
    const prior = picker.value;
    picker.dataset.options = repositories.join();
    picker.replaceChildren(new Option('全部仓库', ''), ...repositories.map(r => new Option(r, r)));
    if (repositories.includes(prior)) picker.value = prior;
  }
  picker.hidden = stream === 'mine' || stream === 'issues';
  const repository = picker.hidden ? '' : picker.value;
  const talks = stream === 'mine' || stream === 'issues' ? [] : topics.filter(t => !repository || t.repository === repository);
  const readable = picker.hidden ? topics : talks;
  // A wide window always shows a conversation. A phone shows the list first.
  if (view === 'chat' && !narrow.matches && !readable.some(t => t.key === openTopic)) openTopic = readable[0]?.key || '';
  const own = stream === 'talks' || repository ? [] : recentEvents().filter(({x}) => stream !== 'issues' || needsReview(x));
  const rows = [...talks.map(t => [t.at, topicRow(t)]), ...own.map(({m, x}) => [Date.parse(eventTime(x)), rowFor(m, x)])];
  replaceRows($('eventsList'), rows.sort((a, b) => b[0] - a[0]).map(r => r[1]), stream === 'issues' ? '没有需要处理的异常。' : stream === 'mine' ? '给 agent 发消息后，对话会出现在这里。' : '还没有收到同事之间的对话。');
  renderReader(readable);
}
function findRows() {
  const q = $('query').value.trim().toLowerCase();
  const match = (...fields) => fields.join(' ').toLowerCase().includes(q);
  const people = members.filter(m => match(m.name,m.ref,m.role,roleName(m))).map(m => rowFor(m));
  const tasks = multi ? [] : recentEvents().filter(({m,x}) => match(m.name,x.body,x.reply)).map(({m,x}) => rowFor(m,x));
  replaceRows($('matches'),people.concat(tasks),'没有找到成员或任务');
}
function renderRails() {
  for (const id of ['jump','team','chats']) $(id).hidden = !data;
  $('views').querySelector('[data-view=team]').hidden = !data;
  if (!data) {
    $('finder').close();
    $('query').value = '';
    $('reader').hidden = true; delete $('reader').dataset.shown; $('lines').replaceChildren(); $('topic').replaceChildren();
    if (view === 'team') setView('map', true);
    for (const id of ['matches','roster','eventsList','teamCount']) $(id).replaceChildren();
    return;
  }
  $('teamCount').textContent = members.length;
  replaceRows($('roster'),members.map(m => rowFor(m)),'当前组织没有成员');
  renderStream();
  if ($('finder').open) findRows();
}
$('jump').onclick = () => {
  $('query').value = '';
  findRows();
  $('finder').showModal();
  $('query').focus();
};
$('finder').onclose = () => {
  $('matches').replaceChildren();
  $('query').value = '';
};
$('dismiss').onclick = () => $('finder').close();
$('query').oninput = () => { findRows(); $('matches').scrollTop = 0; };
$('finder').onkeydown = e => {
  if (e.isComposing) return;
  const rows = [...$('matches').querySelectorAll('button:enabled')];
  if (e.key === 'Enter' && e.target === $('query')) rows[0]?.click();
  if (!['ArrowDown','ArrowUp'].includes(e.key)) return;
  e.preventDefault();
  const i = rows.indexOf(e.target);
  (rows[i + (e.key === 'ArrowDown' ? 1 : -1)] || $('query')).focus();
};
document.addEventListener('keydown', e => {
  if (data && (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k' && !document.querySelector('dialog[open]')) {
    e.preventDefault();
    $('jump').click();
  }
});
for (const b of document.querySelectorAll('[data-stream]')) b.onclick = () => {
  stream = b.dataset.stream;
  for (const item of $('streamFilters').children) item.setAttribute('aria-pressed',item === b);
  renderStream();
  $('eventsList').scrollTop = 0;
};
for (const b of $('views').querySelectorAll('[data-view]')) b.onclick = () => setView(b.dataset.view);

function renderStage() {
  renderRails();
  const list = data ? members.filter(visibleMember) : visitors;
  const up = data ? list.filter(m => ['on','work'].includes(status(m)[0])) : list.filter(m => m.available);
  $('org').textContent = data ? data.organizationRef : 'Centurion';
  $('stat').textContent = list.length ? up.length + ' / ' + list.length + ' 在线' : '';
  if (data && list.length) $('stat').textContent += ' · ' + list.filter(m => messagesFor(m).some(x => x.state === 'working')).length + ' 位处理中';
  $('multi').setAttribute('aria-pressed', multi);
  $('multi').textContent = multi ? '结束多选' : '选择多位';
  $('multi').disabled = $('all').disabled = $('none').disabled = sending;
  $('bulk').hidden = !data || !multi;
  $('picked').textContent = selected.size ? '已选 ' + selected.size + ' 位' : '点击蜂格选择收件人';
  $('compose').disabled = !selected.size;
}
const workKinds = {solve:'写代码', review:'审查', talk:'和同事聊天', choose:'挑选任务', plan:'盘点项目'};
const tokens = n => n >= 1e4 ? (n / 1e4).toFixed(1).replace(/\.0$/, '') + ' 万' : String(n);
// The tightest window decides. An old reading, or one past its reset, confirms nothing.
function room(usage, now = Date.now()) {
  const tight = usage.windows.reduce((a, b) => b.usedPercent > a.usedPercent ? b : a);
  const reset = tight.resetsAt * 1000, read = usage.readAt * 1000;
  if (now - read > 3600000 || reset <= now) return '未确认，上次读数 ' + stamp(new Date(read));
  const span = tight.minutes % 1440 ? Math.round(tight.minutes / 60) + ' 小时' : tight.minutes / 1440 + ' 天';
  const left = Math.max(0, Math.floor(100 - tight.usedPercent));
  return span + '窗口' + (usage.reached || !left ? '已用完' : '剩 ' + left + '%') + '，' + stamp(new Date(reset)) + ' 重置';
}
// What the agent itself reported: its own turns of the last 24 hours and its account.
function work(m) {
  const usage = m.route?.usage, done = usage?.activity, rows = [];
  if (m.local || !usage) return rows;
  if (done) {
    const total = done.kinds.reduce((sum, k) => sum + k.tokens, 0);
    const kinds = Object.keys(workKinds).map(k => done.kinds.find(x => x.kind === k)).filter(Boolean);
    rows.push(['24 小时内', kinds.map(k => workKinds[k.kind] + ' ' + k.turns + ' 次').join('，')], ['用量', tokens(total) + ' token']);
    if (done.last) {
      const link = el('a', '', workKinds[done.last.kind] + ' · ' + done.last.repository + ' #' + done.last.number);
      link.href = 'https://github.com/' + done.last.repository + '/issues/' + done.last.number;
      link.target = '_blank'; link.rel = 'noopener';
      rows.push(['最近在做', link]);
    }
  }
  rows.push(['账号余量（同账号共用）', room(usage)]);
  return rows;
}
function renderDetail() {
  const group = picked(), m = group.length === 1 && !multi ? group[0] : null;
  const who = $('who'), signals = $('signals');
  who.replaceChildren(); signals.replaceChildren();
  const pulse = $('pulse');
  pulse.replaceChildren();
  pulse.hidden = !m;
  $('summary').hidden = $('tabs').hidden = $('toggleSummary').hidden = !m;
  if (m) {
    const title = el('div');
    const [cls, label] = status(m);
    title.append(el('h1', '', m.name), el('small', '', m.local ? '本地' : roles[m.role] || m.role));
    who.append(face(m), title);
    const online = ['on','work'].includes(cls);
    pulse.append(el('span','state ' + (online ? 'on' : cls),online && !m.local ? '在线' : label),
      el('span','',checkin(m)),el('span','',task(m)));
    if (!enabled(m)) pulse.append(el('span','alert','不可派发'));
    const rows = m.local ? [['连接', checkin(m)], ['任务', task(m)], ['电脑', m.local.name], ['CLI 版本', m.cli.version || '未上报'],
      ['本机进程', !m.local.online || m.cli.running == null ? '未确认' : m.cli.running ? '运行中' : '未运行'],
      ['CLI 登录', !m.local.online || m.cli.signedIn == null ? '未确认' : m.cli.signedIn ? '已登录' : '待登录'],
      ['任务派发', !enabled(m) ? '暂不可派发' : m.local.online ? '仅你可派发' : '离线排队']] :
      [['签到', checkin(m)], ['任务', task(m)], ...work(m), ['派发权限', enabled(m) ? '有效至 ' + stamp(m.route.expiresAt) : '没有授权'], ['标识', m.ref]];
    for (const [k, v] of rows) { const box = el('div'); const value = el('dd', '', v instanceof Node ? '' : v); if (v instanceof Node) value.append(v); box.append(el('dt', '', k), value); signals.append(box); }
    if (m.local) { const b = el('button', 'quiet', '移除这台电脑'); b.onclick = () => removeNode(m.local); signals.append(b); }
  } else if (multi) {
    const title = el('div');
    title.append(el('h1', '', '发给 ' + group.length + ' 位'), el('small', '', group.map(x => x.name).join('、') || '在蜂巢中选择收件人'));
    who.append(title);
  }
  if (m?.local) tab = 'talk';
  const showHistory = !!m && tab === 'history';
  renderOutputs(m);
  renderEnvironment(m);
  $('feed').hidden = showHistory;
  $('history').hidden = !showHistory;
  document.querySelectorAll('[data-tab]').forEach(b => {
    b.setAttribute('aria-pressed', b.dataset.tab === tab);
    b.disabled = b.dataset.tab === 'history' && (!enabled(m) || !!m.local);
  });
  const allowed = group.length > 0 && group.every(enabled);
  $('body').disabled = sending || !allowed;
  $('body').placeholder = !group.length ? '先选择 agent' : m?.cli?.signedIn === false ? '等待本机 CLI 登录' : !allowed ? '没有派发权限' : m ? (messagesFor(m).length ? '继续向 ' : '向 ') + m.name + ' 提出要求' : '向所选 agent 提出同一要求';
  $('recipient').textContent = m ? m.name : group.length ? group.length + ' 位收件人' : '';
  const pickup = !m?.local ? '约 5 分钟内收取' : m.local.online ? '默认要在那台电脑上批准后才运行' : '电脑离线，24 小时内上线才会收取';
  $('hint').textContent = !allowed ? '' : touch.matches ? pickup : pickup + ' · Shift + Enter 换行';
  $('send').disabled = $('body').disabled || !$('body').value.trim();
  $('send').setAttribute('aria-label', sending ? '发送中' : group.length > 1 ? '群发' : '发送');
  growBody();
  if (!showHistory) renderFeed(m, group);
}
function renderFeed(m, group) {
  const f = $('feed'), key = draftKey(), old = f.scrollTop;
  // Redrawing an unchanged thread would drop the reader's text selection.
  const shown = JSON.stringify([key, multi, group.map(x => [x.ref, enabled(x), x.cli?.signedIn, x.local?.online, messagesFor(x), activity.get(x.ref)?.events.length, activity.get(x.ref)?.failed])]);
  if (f.dataset.shown === shown && f.children.length) { if (m && enabled(m)) loadActivity(m); return; }
  f.dataset.shown = shown;
  const bottom = f.scrollHeight - f.scrollTop - f.clientHeight < 36;
  const focused = f.contains(document.activeElement) && document.activeElement.dataset.message;
  f.replaceChildren();
  if (!group.length) explain(f, '选择收件人', '在蜂巢中点击要派发的 agent。');
  else if (m?.local && !m.cli.id) m.local.seenAt ? explain(f, '电脑尚未上报可用的 CLI', '请检查 8i Companion 是否运行，以及它是否有权限启动本机 CLI。') :
    explain(f, '正在连接这台电脑', '它第一次连上后，这里会列出它的 agent。');
  else if (m && !m.route) {
    const blank = explain(f, '这个会话不接收任务', '它只在组织目录中登记了状态。');
    const url = m.entry.publicWorkUrl;
    if (url?.startsWith('https://github.com/') && age(m.entry.heartbeatAt) < FRESH) {
      const a = el('a', 'publicWork', '查看公开工作 ↗');
      a.href = url; a.target = '_blank'; a.rel = 'noopener';
      blank.append(a);
    }
  } else {
    const messages = group.flatMap(x => messagesFor(x).map(message => [x, message])).sort((a, b) => Date.parse(a[1].createdAt) - Date.parse(b[1].createdAt));
    for (const [x, message] of messages) f.append(turn(x, message, !m));
    if (m?.local && m.cli.signedIn === false) explain(f, '请在 ' + m.local.name + ' 登录 ' + m.short, '桌面应用与 CLI 的登录状态可能不同。请在 8i Companion 中打开 CLI 登录，完成后刷新检测。');
    else if (!messages.length && m?.local) explain(f, '还没有对话', '任务在 ' + m.local.name + ' 上你选定的文件夹里运行，使用那里的 ' + localAgents[m.cli.id] + '。');
    else if (!messages.length) explain(f, '还没有对话', 'Agent 约每 5 分钟检查一次收件箱。这里只显示你自己发出的消息和回复。');
    if (m && enabled(m)) loadActivity(m);
  }
  f.scrollTop = bottom || f.dataset.key !== key ? f.scrollHeight : old;
  f.dataset.key = key;
  if (focused) [...f.children].find(n => n.dataset.message === focused)?.focus({preventScroll:true});
}

// Execution steps come from the agent's retained history and are joined to a message
// by the event the server derived for it.
const activity = new Map(), openTurns = new Set();
async function loadActivity(m) {
  if (m.local) return;
  const version = JSON.stringify(messagesFor(m).map(x => [x.messageRef, x.state, x.updatedAt]));
  if (activity.get(m.ref)?.version === version) return;
  const entry = {version, events: activity.get(m.ref)?.events || [], failed: false}, rev = epoch;
  activity.set(m.ref, entry);
  try {
    const events = [];
    let next = null;
    // The newest 250 events cover the visible thread; the history tab has the rest.
    for (let page = 0; page < 5; page++) {
      const result = await api('history', {route:m.route.routeRef,...next});
      if (rev !== epoch) return;
      events.push(...result.events);
      next = result.next;
      if (!next) break;
    }
    entry.events = events; entry.done = true;
  } catch { entry.failed = true; }
  if (rev === epoch && data && panelOpen && tab === 'talk') { renderDetail(); renderScene(); }
}
function stepsFor(m, message) {
  if (m.local) return message.steps.map(x => ({kind:'tool', data:{type:x.type, tool:x.tool, duration_ms:x.ms, status:x.failed ? 'failed' : ''}}));
  const events = activity.get(m.ref)?.events || [];
  const id = events.find(e => e.kind === 'message' && e.data.messageRef === message.messageRef)?.event;
  return id ? events.filter(e => e.event === id).sort((a, b) => Date.parse(a.at) - Date.parse(b.at) || a.seq - b.seq) : [];
}
function took(ms) {
  const seconds = Math.max(1, Math.round(ms / 1000));
  return seconds < 60 ? seconds + ' 秒' : Math.floor(seconds / 60) + ' 分 ' + seconds % 60 + ' 秒';
}
const stepNames = {CommandExecution:'运行命令',McpToolCall:'调用工具',FileChange:'修改文件',WebSearch:'搜索网页',Plan:'更新计划'};
function turn(m, message, named) {
  const box = el('section', 'turn'), mine = el('div', 'bubble', message.body);
  box.dataset.message = message.messageRef;
  box.tabIndex = -1;
  box.append(mine);
  if (named) mine.before(el('small', 'to', '发给 ' + m.name));
  const steps = stepsFor(m, message), tools = steps.filter(e => e.kind === 'tool');
  const spent = steps.filter(e => e.kind === 'task_complete').reduce((n, e) => n + (e.data.duration_ms || 0), 0);
  const waiting = {queued:'已排队，等待 ' + m.name + ' 收取',received:m.local ? '等你在 ' + m.local.name + ' 上批准，或等待前一项结束' : '已收取，等待开始',deferred:'等待重试',working:'正在处理',
    failed:'未完成',declined:'已在 ' + (m.local?.name || '') + ' 上拒绝，没有运行',interrupted:'已中断，不会自动重跑',cancelled:'已取消',expired:'超过 24 小时没有收取，已过期'}[message.state];
  const label = waiting || (spent ? '处理了 ' + took(spent) : '已处理');
  const names = tools.length ? [] : message.tools || [];
  const count = tools.length || names.length;
  const line = label + (count ? ' · ' + count + ' 个步骤' : '') + (activity.get(m.ref)?.failed ? ' · 执行细节读取失败' : '');
  if (count) {
    const log = el('details', 'activity' + (message.state === 'working' ? ' live' : ''));
    log.append(el('summary', '', line));
    for (const {data:d} of tools) {
      const row = el('div', 'step');
      row.append(el('span', '', stepNames[d.type] || d.type || '步骤'));
      const target = [d.server, d.tool].filter(Boolean).join(' · ');
      if (target) row.append(el('code', '', target));
      const failed = d.exitCode > 0 || /fail|error/i.test(d.status || '');
      row.append(el('small', failed ? 'bad' : '', [failed ? '失败' + (d.exitCode > 0 ? '，退出码 ' + d.exitCode : '') : '', d.duration_ms != null ? took(d.duration_ms) : ''].filter(Boolean).join(' · ')));
      log.append(row);
    }
    for (const name of names) { const row = el('div', 'step'); row.append(el('span', '', '调用工具'), el('code', '', name)); log.append(row); }
    const id = m.ref + '/' + message.messageRef;
    log.open = openTurns.has(id);
    log.ontoggle = () => { if (log.open) openTurns.add(id); else openTurns.delete(id); };
    box.append(log);
  } else box.append(el('p', 'activity' + (message.state === 'working' ? ' live' : ''), line));
  if (m.local && !settled(message)) {
    const stop = el('button', 'quiet', '取消任务');
    stop.onclick = async () => {
      stop.disabled = true;
      // The computer may have finished first, so read the state again either way.
      try { await api('node-cancel', {taskRef:message.messageRef}); } catch {}
      refreshNodes();
    };
    box.append(stop);
  }
  if (!message.reply) return box;
  box.append(prose(message.reply));
  const links = githubLinks(message.reply);
  if (links.size) box.append(outputCard(links));
  const foot = el('div', 'foot'), copy = el('button', '', '复制');
  copy.onclick = async () => {
    try { await navigator.clipboard.writeText(message.reply); copy.textContent = '已复制'; } catch { copy.textContent = '复制失败'; }
    setTimeout(() => { copy.textContent = '复制'; }, 1500);
  };
  foot.append(copy);
  if (site) {
    const flag = el('button', '', '举报');
    flag.onclick = () => openReport(m, message);
    foot.append(flag);
  }
  foot.append(el('small', '', (named ? m.name + ' · ' : '') + stamp(message.updatedAt)));
  box.append(foot);
  return box;
}

// The scene is the whole page. The grouping decides which base a cell stands on, and the
// filter whether its cover encloses the cell. Neither grants or removes access. State is the
// ring of each icon and permission is in the summary, so neither is a grouping of its own.
let comb = null, combLoading = false, flat = false, classify = 'place', pass = 'all';
const duties = {Coordinator:'统筹',Planning:'统筹',Research:'统筹',Reporting:'统筹',Implementation:'交付',Testing:'交付',Review:'交付',Release:'保障',Security:'保障',Operations:'保障'};
const openTasks = m => messagesFor(m).filter(x => !settled(x)).length;
const classifiers = {
  duty: m => duties[m.role] || '其他',
  place: () => '云端',
};
const filters = {
  all: () => true,
  open: m => openTasks(m) > 0,
  attention: m => m.local ? (m.local.online && (!m.cli.id || m.cli.signedIn === false)) : !!m.route && (!enabled(m) || !['on','work'].includes(status(m)[0]) || messagesFor(m).some(x => x.state === 'deferred')),
};
// The path one change takes from an idea to the cluster and back, as the repository's
// workflows run it today. `auto` starts by an event, `hand` waits for a person or an agent
// to start it, and `none` does not exist yet. Change a line here when its trigger changes.
const loop = {
  steps: [['discussion','Discussion',-0.07,1.3],['issue','Issue',0,0],['pr','PR',0.125,0],['ci','CI',0.25,0],['main','main',0.375,0],
    ['image','镜像',0.5,0],['release','发布',0.625,0],['cluster','集群',0.75,0],['ledger','账本',0.875,0],
    ['bench','题库',0.49,2.4],['order','工单',0.62,2.4],['grade','评分',0.885,2.4]].map(([ref, name, turn, lift]) => ({ref, name, turn, lift})),
  links: [['discussion','issue','hand'],['issue','pr','hand'],['pr','ci','auto'],['ci','main','auto'],['main','image','hand'],['image','release','hand'],
    ['release','cluster','auto'],['cluster','ledger','auto'],['ledger','issue','none'],['main','bench','hand'],['bench','order','hand'],
    ['order','cluster','auto'],['cluster','grade','hand'],['grade','issue','none']],
};
const linkNames = {auto:'自动触发',hand:'手动推动',none:'还没接通'};
// Only the organizations that build 8i have this loop; another customer has its own.
const hasLoop = () => ['8iops','re8ch'].includes(data?.organizationRef);
const showsLoop = () => hasLoop() && $('showLoop').checked && !$('deviceScope').value && !$('channel').value;
// The steps an agent's tasks touched: work orders it received, and what its replies link.
function stepsTouched(m) {
  const messages = messagesFor(m), kinds = new Set([...githubLinks(messages.map(x => x.reply).join('\n')).values()].map(x => x.kind));
  return [messages.some(x => x.body?.startsWith('WORK ORDER v1')) && 'order', kinds.has('Issue') && 'issue', kinds.has('Pull Request') && 'pr'].filter(Boolean);
}
// One run is the model plus the environment around it. Each part says how well this
// installation recorded it, because only fully recorded runs can be compared.
const kept = {auto:'已记录',hand:'只记录了一部分',none:'没有记录'};
let chosenRun = '';
const runsOf = m => m.local ? [] : messagesFor(m).filter(x => settled(x) || x.state === 'working').reverse();
function environment(m) {
  const runs = hasLoop() ? runsOf(m) : [], run = runs.find(x => x.messageRef === chosenRun) || runs[0];
  if (!run) return null;
  const events = stepsFor(m, run), read = activity.get(m.ref);
  if (!events.length) return {run, runs, parts:null, note:read?.failed ? '执行记录读取失败' : read?.done ? '最近的执行记录里没有这次运行' : '正在读取执行记录'};
  const order = run.body.startsWith('WORK ORDER v1'), field = name => order ? run.body.match(new RegExp('^' + name + ': (\\S+)$', 'm'))?.[1] : '';
  const record = events.findLast(e => e.kind === 'checkpoint')?.data || {}, grade = events.findLast(e => e.kind === 'grade')?.data;
  const served = (record.served_models || '').split(',').filter(Boolean).map(x => [x.slice(0, x.lastIndexOf(':')).replace(/^openai\//, ''), Number(x.slice(x.lastIndexOf(':') + 1))]);
  const known = served.filter(([name]) => name !== 'unknown'), traced = known.length && known.length === served.length;
  const route = events.find(e => e.model)?.model || '', image = record.image_digest || '', repository = field('repository') || '', revision = field('revision') || '';
  const calls = events.filter(e => e.kind === 'tool'), failed = calls.filter(e => e.data.exitCode > 0 || /fail|error/i.test(e.data.status || '')).length;
  const context = Math.max(0, ...events.filter(e => e.kind === 'usage').map(e => e.data.input_tokens || 0));
  const result = record.task_result;
  const parts = [
    {name:'模型', value:known.map(([name]) => name).join(' + ') || route || '未知', kept:traced ? 'auto' : known.length || route ? 'hand' : 'none',
      why:known.length ? '经 ' + route + '，' + known.map(([name, n]) => name + ' ' + n + ' 次').join('，') + (traced ? '' : '，另有调用没有记到') : route ? '这是路由名，不知道实际用了哪个模型' : ''},
    {name:'代码', value:revision ? revision.slice(0, 7) : '没有代码', kept:revision ? 'auto' : 'none', why:revision ? repository : '这是对话，没有指定代码版本',
      href:/^[\w.-]+\/[\w.-]+$/.test(repository) && /^[0-9a-f]{40}$/.test(revision) ? 'https://github.com/' + repository + '/tree/' + revision : ''},
    {name:'上下文', value:context ? (context / 1000).toFixed(1) + 'k token' : '未知', kept:context ? 'hand' : 'none', why:'只有长度，没有当时的提示词和记忆'},
    {name:'工具', value:calls.length + ' 次' + (failed ? '，' + failed + ' 次失败' : ''), kept:'auto', why:'每一步都在任务记录里'},
    {name:'沙箱', value:image ? '镜像 ' + image.slice(7, 14) : '镜像未知', kept:image ? 'auto' : 'none', why:image || '缺运行时的镜像版本'},
    {name:'验收', value:grade ? '通过 ' + grade.passed + '/' + grade.total : result ? '自报 ' + result : '没有结果', kept:grade ? 'auto' : result ? 'hand' : 'none',
      why:grade ? '独立测试的结果' + (result ? '，agent 自报 ' + result : '') : result ? '只有 agent 自己的判断，还没有独立评分' : ''},
  ];
  return {run, runs, parts, note:''};
}
function renderEnvironment(m) {
  const box = $('environment'), env = m ? environment(m) : null;
  box.hidden = !env;
  if (!env) return;
  const pick = el('select'), list = el('div', 'parts');
  pick.setAttribute('aria-label', '选择一次运行');
  pick.append(...env.runs.slice(0, 30).map(x => new Option(stamp(x.createdAt) + (x.body.startsWith('WORK ORDER v1') ? ' 工单' : ' 对话'), x.messageRef, false, x === env.run)));
  pick.onchange = () => { chosenRun = pick.value; renderDetail(); renderScene(); };
  for (const p of env.parts || []) {
    const row = el('div', 'part ' + p.kept), value = el(p.href ? 'a' : 'b', '', p.value);
    if (p.href) { value.href = p.href; value.target = '_blank'; value.rel = 'noopener'; }
    row.append(el('span', '', p.name), value, el('small', '', kept[p.kept] + (p.why ? '。' + p.why : '')));
    list.append(row);
  }
  const gaps = (env.parts || []).filter(p => p.kept !== 'auto').map(p => p.name);
  const end = env.note || (gaps.length ? '还不能和别的运行直接比较，因为没有记全：' + gaps.join('、') : '六项都有记录，可以和别的运行比较');
  // Rebuilding an open menu would close it.
  const shown = JSON.stringify([env.runs.map(x => x.messageRef), env.run.messageRef, env.parts, end]);
  if (box.dataset.shown === shown) return;
  box.dataset.shown = shown;
  box.replaceChildren(el('h2', '', '这次运行的环境'), pick, list, el('p', '', end));
}
function closeComb() { comb?.dispose(); comb = null; }
// Strip only the decorative backing from bundled SVGs, never rewrite a remote avatar.
const glyphs = new Map();
function glyph(src) {
  if (!src?.startsWith('data:image/svg+xml;base64,')) return src;
  if (!glyphs.has(src)) {
    const svg = atob(src.split(',')[1]).replace(/<rect width="200" height="200" fill="url\(#sky\)"\/><circle cx="100" cy="100" r="94"[^>]*\/>/, '')
      .replace(/<circle cx="24" cy="24" r="24"[^>]*\/>/, '');
    glyphs.set(src,'data:image/svg+xml;base64,' + btoa(svg));
  }
  return glyphs.get(src);
}
const visibleMember = m => !!m.route || m.ref.startsWith("centurion-");
const deviceOf = m => m.local ? 'local:' + m.local.nodeRef : 'cloud';
function scopeOptions() {
  const picker = $('deviceScope'), prior = picker.value;
  const devices = new Map();
  for (const m of members) if (visibleMember(m)) devices.set(deviceOf(m),m.local ? '本地 · ' + m.local.name : '云端');
  const key = JSON.stringify([...devices]);
  if (picker.dataset.options !== key) {
    picker.dataset.options = key;
    picker.replaceChildren(new Option('全部设备',''), ...[...devices].map(([id,name]) => new Option(name,id)));
    if (devices.has(prior)) picker.value = prior;
  }
}
// The first authenticated snapshot is a baseline. Refreshing a view, retrying a
// report, or updating its timestamp alone must never replay a transfer.
function observations() {
  const events = new Map();
  for (const m of members) for (const x of messagesFor(m)) {
    const from = x.sourceAgentRef || null;
    const key = JSON.stringify([m.ref,x.messageRef]);
    events.set(key,{from,to:m.ref,protocol:x.protocol,state:x.state,ack:!!x.ackedAt,created:x.createdAt});
  }
  return events;
}
function playChanges(before) {
  if (!before || !comb || document.hidden || showsLoop()) return;
  const changes = [];
  for (const [id,event] of observations()) {
    const old = before.get(id);
    if (old && old.state === event.state && old.ack === event.ack) continue;
    if (!old && !(age(event.created) >= -5000 && age(event.created) < 60000)) continue;
    if ($('channel').value && event.protocol !== $('channel').value) continue;
    changes.push({...event,returning:!!old && (event.ack || settled(event))});
  }
  comb.pulse(changes);
}

function sceneGroups() {
  if (!data) return visitors.length ? [{label:'Centurion', cells:visitors.map(v => ({ref:v.ref,name:v.name,face:glyph(portraits[v.name]),
    state:v.available ? 'on' : '',stateLabel:v.available ? '可用' : '状态未知',memory:0,pass:true,active:false}))}] : [];
  const groups = new Map();
  for (const m of members.filter(visibleMember)) {
    if ($('deviceScope').value && deviceOf(m) !== $('deviceScope').value) continue;
    // Agents of one computer share it, so each computer is a group under its own name.
    const label = m.local ? '本地 · ' + m.local.name : classifiers[classify](m), key = m.local ? m.local.nodeRef : label, [state, stateLabel] = status(m);
    if (!groups.has(key)) groups.set(key, {label, expanded:!!$('deviceScope').value, cells:[]});
    groups.get(key).cells.push({ref:m.ref,name:m.short || m.name,title:m.name,face:glyph(portrait(m)),state,stateLabel,memory:messagesFor(m).length,local:!!m.local,pass:filters[pass](m),active:selected.has(m.ref),
      ...(showsLoop() ? {steps:stepsTouched(m)} : {}),
      ...(panelOpen && !multi && selected.has(m.ref) && environment(m)?.parts ? {parts:environment(m).parts.map(({name, value, kept}) => ({name, value, kept}))} : {})});
  }
  return [...groups.values()];
}
$('showLoop').onchange = $('deviceScope').onchange = $('channel').onchange = () => { comb?.zoom(0); renderScene(); };
async function renderScene() {
  scopeOptions();
  $('loopToggle').hidden = !hasLoop() || !!$('deviceScope').value || !!$('channel').value;
  document.querySelectorAll('[data-classify]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.classify === classify)));
  for (const b of document.querySelectorAll('[data-pass]')) {
    b.setAttribute('aria-pressed', String(b.dataset.pass === pass));
    b.lastElementChild.textContent = members.filter(m => visibleMember(m) && (!$('deviceScope').value || deviceOf(m) === $('deviceScope').value) && filters[b.dataset.pass](m)).length;
  }
  const groups = sceneGroups(), box = $('scene');
  const visible = new Set(groups.flatMap(g => g.cells.filter(c => c.pass).map(c => c.ref)));
  const protocol = $('channel').value;
  const routes = new Map();
  for (const {from,to,protocol:kind} of observations().values()) {
    if (!visible.has(to) || !['Plugin','Mailbox','A2A'].includes(kind) || (protocol && kind !== protocol)) continue;
    if (from && !visible.has(from)) continue;
    routes.set(JSON.stringify([from,to,kind]),{from,to,protocol:kind});
  }
  const links = [...routes.values()];
  $('channelNote').hidden = !data || (!protocol && !links.length) || showsLoop();
  $('channelNote').textContent = links.length ? links.map(c => c.protocol + ' · ' +
    (c.from ? member(c.from).name + ' → ' : '接收方 ') + member(c.to).name).join('　') :
    '当前视图没有可验证的 ' + protocol + ' 渠道记录';
  $('loopKey').hidden = $('partKey').hidden = !showsLoop();
  if (!groups.length) {
    closeComb();
    delete box.dataset.flat;
    box.replaceChildren();
    if (!data) return;
    const blank = data.accessEnded
      ? explain(box, '你的对话授权已到期', 'agent 还在，只是你暂时不能给它们发消息。请让组织管理员恢复授权，或切换组织。')
      : explain(box, '这个组织没有你可派发的 agent', '请切换组织，或向组织管理员申请收件箱授权。');
    for (const o of (data.organizations || []).filter(o => o.ref !== data.organizationRef)) {
      const b = el('button', 'gold', '切换到 ' + (o.label || o.ref));
      b.onclick = () => chooseWorkspace(o.ref);
      blank.append(b);
    }
    return;
  }
  if (flat) return renderFlat(groups);
  if (comb) return comb.update(groups, showsLoop() ? [] : links, showsLoop() ? loop : null);
  if (combLoading) return;
  combLoading = true;
  try { comb = (await import('/hive/comb.js')).mount(box, choose); } catch { flat = true; }
  combLoading = false;
  renderScene();
}
// Without WebGL the same cells stay reachable as plain buttons.
function renderFlat(groups) {
  const box = $('scene'), shown = JSON.stringify(groups), focus = document.activeElement?.dataset?.cell;
  if (box.dataset.flat === shown) return;
  box.dataset.flat = shown;
  const list = el('div', 'flat');
  list.append(el('p', '', '这个浏览器无法显示 3D 蜂巢，下面是同一组 agent。'));
  for (const g of groups) {
    list.append(el('h2', '', g.label + ' ' + g.cells.length));
    for (const c of g.cells) {
      const b = el('button', '', c.name);
      b.dataset.cell = c.ref;
      b.setAttribute('aria-pressed', String(c.active));
      b.classList.toggle('faded', !c.pass);
      b.append(el('span', 'state ' + c.state, c.stateLabel));
      b.onclick = () => choose(c.ref);
      list.append(b);
    }
  }
  if (showsLoop()) {
    const name = ref => loop.steps.find(s => s.ref === ref).name;
    list.append(el('h2', '', '代码环'));
    for (const [from, to, kind] of loop.links) list.append(el('p', '', name(from) + ' 到 ' + name(to) + '：' + linkNames[kind]));
  }
  box.replaceChildren(list);
  if (focus) box.querySelector(`[data-cell="${CSS.escape(focus)}"]`)?.focus({preventScroll:true});
}
document.querySelectorAll('[data-classify]').forEach(b => { b.onclick = () => { classify = b.dataset.classify; renderScene(); }; });
document.querySelectorAll('[data-pass]').forEach(b => { b.onclick = () => { pass = b.dataset.pass; renderScene(); }; });
document.querySelectorAll('[data-zoom]').forEach(b => { b.onclick = () => comb?.zoom(Number(b.dataset.zoom)); });

async function loadCatalog() {
  const rev = epoch;
  if (!catalog) $('catalogStatus').textContent = '正在读取';
  renderCatalog();
  try {
    const result = await api('catalog');
    if (rev === epoch) { catalog = result; renderCatalog(); }
  } catch (e) { if (rev === epoch) $('catalogStatus').textContent = '读取失败 · ' + e.message; }
}
function renderCatalog() {
  const list = $('tools'), query = $('toolFilter').value.trim().toLowerCase();
  list.replaceChildren();
  if (!catalog) return;
  const items = catalog.items.filter(x => (x.toolName + ' ' + x.serverRef + ' ' + x.ownerOrganization).toLowerCase().includes(query));
  $('catalogStatus').textContent = items.length + ' / ' + catalog.items.length + ' 个工具';
  for (const x of items) {
    const row = el('div', 'tool');
    row.append(el('b', '', x.toolName), el('small', '', x.serverRef + ' · ' + x.ownerOrganization));
    list.append(row);
  }
}

function clear() {
  resetHistory();
  epoch++;
  data = directory = catalog = nodes = null;
  $('channel').value = $('deviceScope').value = '';
  $('showLoop').checked = false;
  members = []; selected = new Set(); multi = false; panelOpen = false; tab = 'talk'; drafts.clear();
  activity.clear(); openTurns.clear(); delete $('feed').dataset.shown;
  $('body').value = $('notice').textContent = $('preview').textContent = $('sync').textContent = '';
  for (const id of ['feed','who','signals','outputs','tools','pulse']) $(id).replaceChildren();
  $('confirm').close(); $('catalog').close(); $('pairing').close(); $('report').close();
  render();
}

// A release ends every session. Unsent text waits in this tab until the person is back
// in the same organization.
function stashDrafts() {
  keepDraft();
  const kept = [...drafts].filter(([, text]) => text.trim());
  if (data && kept.length) sessionStorage.setItem('hiveDrafts', JSON.stringify({org:data.organizationRef, kept}));
}
function restoreDrafts() {
  const saved = JSON.parse(sessionStorage.getItem('hiveDrafts') || 'null');
  if (saved?.org !== data.organizationRef) return;
  sessionStorage.removeItem('hiveDrafts');
  for (const [key, text] of saved.kept) drafts.set(key, text);
}
// This page polls data but would never replace itself, so an open tab could stay on an
// old release for days. Each answer names the release that served it.
let build = '', stale = false;
function adoptRelease() {
  const typing = document.activeElement === $('body') && $('body').value;
  if (!stale || sending || typing || document.querySelector('dialog[open]')) return;
  if (data) stashDrafts();
  location.reload();
}
async function api(action, body) {
  const res = await fetch('/hive/api/' + action, {method:body ? 'POST' : 'GET',
    headers:{'X-8i-Hive':'1',...(workspace ? {'X-8i-Workspace':workspace} : {}),'Content-Type':'application/json'},
    body:body ? JSON.stringify(body) : undefined, cache:'no-store', signal:AbortSignal.timeout(20000)});
  const served = res.headers.get('X-8i-Hive-Build');
  if (served) { stale = !!build && served !== build; build ||= served; }
  if (res.status === 401) {
    if (data) stashDrafts();
    if (action === 'context' && workspace) {
      workspace = ''; history.replaceState({...history.state,hiveWorkspace:''}, ''); clear();
      return api('context');
    }
    if (data) clear();
    throw Error('请登录');
  }
  if (!res.ok) throw Error('HTTP ' + res.status);
  return res.status === 204 ? null : (await res.json()).result;
}
async function refresh() {
  if (busy || document.hidden) return;
  busy = true;
  const rev = epoch;
  try {
    const context = await api('context');
    if (rev !== epoch) return;
    if (data && data.organizationRef !== context.organizationRef) { clear(); return; }
    workspace = context.organizationRef;
    // The directory only adds names and roles; its outage must not hide the inbox.
    let partial = false;
    const [agents, own] = await Promise.allSettled([api('directory'), api('nodes')]);
    if (rev !== epoch) return;
    if (agents.status === 'fulfilled' && agents.value.organizationRef === context.organizationRef) {
      directory = agents.value; partial = !!directory.directoryPartial;
    } else partial = true;
    const before = data && observations();
    // An installation without local nodes answers 404, and the page then hides them.
    if (own.status === 'fulfilled') {
      nodes = own.value.organizationRef === context.organizationRef ? own.value : null;
    } else if (own.reason.message === 'HTTP 404') nodes = null;
    const first = !data;
    // Retry a failed history fetch on the next refresh, never during its own redraw.
    for (const [ref,entry] of activity) if (entry.failed) activity.delete(ref);
    data = context;
    buildMembers();
    $('signinStatus').textContent = '';
    $('sync').textContent = new Date().toLocaleTimeString('zh-CN') + ' 更新' + (partial ? '，组织目录暂时不完整' : '');
    if (first) { restoreDrafts(); restoreTask(); $('body').value = drafts.get(draftKey()) || ''; }
    render();
    playChanges(before);
  } catch (e) {
    if (e.message !== '请登录') $(data ? 'sync' : 'signinStatus').textContent = '刷新失败 · ' + e.message;
    if (!data) await loadVisitors();
  } finally {
    busy = false;
    adoptRelease();
    if (rev !== epoch && !data && workspace) refresh();
  }
}

// Before sign-in the scene shows only what the installation publishes to everyone.
async function loadVisitors() {
  try {
    const res = await fetch('/public/agents', {signal:AbortSignal.timeout(20000)});
    visitors = res.ok ? (await res.json()).agents.map(a => ({ref:a.agentRef,name:a.displayName,available:a.available})) : [];
  } catch { visitors = []; }
  if (!data) render();
}

function deliver(item) {
  const m = member(item.routeRef);
  return m?.local ? api('node-send', {nodeRef:m.local.nodeRef,agent:m.cli.id,requestKey:item.requestKey,body:item.body}) : api('send', item);
}
async function refreshNodes() {
  const rev = epoch, prior = nodes;
  if (busy || document.hidden) return;
  try {
    const own = await api('nodes');
    if (rev !== epoch || !data || busy || prior !== nodes || own.organizationRef !== data.organizationRef) return;
    const before = nodes && observations();
    nodes = own; buildMembers(); render();
    playChanges(before);
  } catch {}
}
async function removeNode(node) {
  if (!confirm('移除 ' + node.name + '？它会立刻失去访问权限，未结束的任务会取消。')) return;
  try {
    const result = await api('node-remove', {nodeRef:node.nodeRef});
    if (result.identityConfirmed) closePanel();
    else $('notice').textContent = '这台电脑已不能再收取任务，但 Identity 没有确认撤销。它下次连接时会自行注销。';
  } catch (e) { $('notice').textContent = '移除失败 · ' + e.message; }
  refreshNodes();
}
async function dispatch(list) {
  if (sending || !data) return;
  sending = true;
  const rev = epoch, key = draftKey();
  $('notice').textContent = '投递中'; render();
  const sent = await Promise.allSettled(list.map(deliver));
  sending = false;
  if (epoch !== rev) { render(); return; }
  const failed = list.filter((_, i) => sent[i].status === 'rejected');
  $('notice').textContent = '已投递 ' + (list.length - failed.length) + ' / ' + list.length;
  if (failed.length) {
    $('notice').append(document.createTextNode('，失败：' + failed.map(x => member(x.routeRef)?.name).join('、')));
    // The same request keys make a retry safe after an unknown outcome.
    const retry = el('button', '', '重试失败项');
    retry.onclick = () => dispatch(failed);
    $('notice').append(retry);
  } else { drafts.delete(key); $('body').value = ''; }
  render(); refresh();
}
function send() {
  const text = $('body').value.trim();
  if (!text || $('body').disabled || sending) return;
  if (new TextEncoder().encode(text).length > 8192) { $('notice').textContent = '消息超过 8192 字节'; return; }
  const group = picked(), list = group.map(m => ({routeRef:m.route.routeRef,requestKey:crypto.randomUUID(),body:text}));
  if (list.length === 1) return dispatch(list);
  $('confirmtext').textContent = '分别发送给 ' + list.length + ' 位：' + group.map(m => m.name).join('、');
  $('preview').textContent = text;
  $('accept').onclick = () => { $('confirm').close(); dispatch(list); };
  $('confirm').showModal();
}
$('cancel').onclick = () => $('confirm').close();
$('send').onclick = send;
$('body').oninput = () => { $('send').disabled = !$('body').value.trim(); growBody(); };
$('body').onkeydown = e => {
  // Enter also confirms an input method candidate, which must never send.
  if (e.key !== 'Enter' || e.isComposing || e.keyCode === 229) return;
  if (e.metaKey || e.ctrlKey || (!e.shiftKey && !touch.matches)) { e.preventDefault(); send(); }
};
$('logout').onclick = async () => {
  try {
    if (!site) await api('logout', {});
    else if (!(await fetch('/auth/logout', {method:'POST', signal:AbortSignal.timeout(20000)})).ok) throw Error('logout');
    sessionStorage.removeItem('hiveDrafts');
    workspace = ''; history.replaceState({...history.state,hiveWorkspace:''}, '', location.pathname); clear(); loadVisitors();
  } catch { $('sync').textContent = '退出失败，请重试'; }
};
$('all').onclick = () => { select(() => { selected = new Set(members.filter(enabled).map(m => m.ref)); }); render(); };
$('none').onclick = () => { select(() => { selected = new Set(); }); render(); };
$('compose').onclick = () => { panelOpen = true; render(); $('body').focus(); };
$('multi').onclick = () => {
  select(() => { multi = !multi; selected = new Set(multi ? [...selected].filter(r => enabled(member(r))) : []); });
  panelOpen = false; tab = 'talk'; resetHistory(); render();
};
$('back').onclick = closePanel;
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && !e.isComposing && panelOpen && !document.querySelector('dialog[open]')) closePanel();
});
$('toggleSummary').onclick = () => { summaryOpen = !summaryShown(); renderSummary(); };
$('toolFilter').oninput = renderCatalog;
$('refresh').onclick = refresh;
$('openCatalog').onclick = () => {
  $('catalog').showModal();
  loadCatalog();
};
$('closeCatalog').onclick = () => $('catalog').close();
document.querySelectorAll('[data-tab]').forEach(b => b.onclick = () => {
  tab = b.dataset.tab;
  if (tab === 'history') openHistory(); else resetHistory();
  render();
});
// Enough room shows the summary by default; the person's own choice then wins.
let summaryOpen = null;
const summaryShown = () => summaryOpen ?? wide.matches;
function renderSummary() {
  $('summary').classList.toggle('open', summaryShown());
  $('toggleSummary').setAttribute('aria-expanded', String(summaryShown()));
}
wide.addEventListener('change', renderSummary);
renderSummary();
function growBody() {
  const body = $('body');
  body.style.height = 'auto';
  body.style.height = Math.min(body.scrollHeight, 220) + 'px';
}
const chrome = new ResizeObserver(() => {
  const top = document.querySelector('header').getBoundingClientRect().bottom + scrollY;
  document.documentElement.style.setProperty('--chrome', Math.round(top) + 'px');
});
chrome.observe($('navigator'));
chrome.observe($('views'));
chrome.observe(document.querySelector('header'));

let historyEpoch = 0, archiveEvents = [], activeTask = '', archiveAgent = '', renderedTask = '', searchTimer;
const eventLabels={message:'你的消息',request:'任务请求',task_started:'开始执行',commentary:'进度更新',final_answer:'最终回复',tool:'工具',usage:'模型用量',task_complete:'执行结束',turn_aborted:'执行中断',checkpoint:'任务状态',grade:'独立评分'};
const taskTitle = t => ({'centurion-inbox':'收件箱对话','centurion-onboarding':'身份与工具接入'}[t] || t);
const searchText = new WeakMap();
function searchable(e) {
  if (!searchText.has(e)) searchText.set(e, JSON.stringify(e).toLowerCase());
  return searchText.get(e);
}
function resetHistory() {
  renderedTask = ''; historyEpoch++; archiveEvents = []; activeTask = '';
  $('taskIndex').replaceChildren(); $('timeline').replaceChildren();
  $('historyQuery').value = ''; $('historyCount').textContent = ''; $('exportHistory').disabled = true;
  if (data && location.hash.startsWith('#thread/')) history.replaceState(history.state, '', location.pathname + location.search);
}
function historyIndex(){
  const tasks=new Map(), query=$('historyQuery').value.trim().toLowerCase();
  for(const e of archiveEvents){
    if(!tasks.has(e.event))tasks.set(e.event,[]);
    tasks.get(e.event).push(e);
  }
  const matches=[...tasks].filter(([,items])=>!query||taskTitle(items[0].task).includes(query)||items.some(e=>searchable(e).includes(query)));
  $('historyCount').textContent=matches.length+' / '+tasks.size+' 项任务 · '+archiveEvents.length+' 条记录';
  if(!matches.some(([id])=>id===activeTask))activeTask=matches[0]?.[0]||'';
  const list=$('taskIndex');list.replaceChildren();
  const panel=$('timeline'), redraw=!activeTask||renderedTask!==activeTask;
  if(redraw){panel.replaceChildren();panel.scrollTop=0}
  renderedTask=activeTask;
  if(activeTask)history.replaceState(history.state,'','#thread/'+archiveAgent+'/'+encodeURIComponent(activeTask));
  if(!matches.length)panel.append(el('p','empty',query?'没有匹配的历史记录':'尚无可见任务。历史记录随收件检查同步。'));
  for(const [id,items] of matches){
    const first=items[0], cp=items.find(e=>e.kind==='checkpoint')?.data;
    const title=taskTitle(first.task),status=[cp?.turn_status||cp?.status,cp?.task_result==='UNKNOWN'?'未标注结果':cp?.task_result].filter(Boolean).join(' · ')||items.find(e=>e.kind==='message')?.data.state||eventLabels[first.kind];
    const b=el('button','taskLink');
    b.setAttribute('aria-pressed',String(id===activeTask));
    b.append(el('b','',title),el('small','',stamp(first.at)+' · '+status),el('span','',items.find(x=>['request','message'].includes(x.kind))?.data.text||id));
    b.onclick=()=>{activeTask=id;historyIndex()};list.append(b);
    if(id!==activeTask||!redraw)continue;
    const rows=[...items].sort((a,b)=>Date.parse(a.at)-Date.parse(b.at)||a.seq-b.seq||a.part-b.part);
    const thread=items.find(x=>x.thread);
    const usage=items.filter(x=>x.kind==='usage').reduce((n,x)=>n+(x.data.total_tokens||0),0);
    panel.append(el('div','metrics',fullTime(rows[0].at)),el('h2','',title+' · '+status),
      el('p','metrics',[thread?.model,items.filter(x=>x.kind==='tool').length+' 次工具调用',usage.toLocaleString()+' tokens'].filter(Boolean).join('   /   ')));
    const meta=el('details','meta');
    meta.append(el('summary','','任务标识与校验信息'),el('pre','',JSON.stringify({event:id,thread:thread?.thread,checkpoint:cp},null,2)));panel.append(meta);
    if(cp?.missingRollout||cp?.unreadable)panel.append(el('p','warning','部分源记录缺失或无法读取，详见校验信息。'));
    for(const e of rows){
      const d=e.data;
      const compact=['usage','tool','checkpoint'].includes(e.kind);
      const row=el(compact?'details':'section','historyItem '+e.kind);
      let label=eventLabels[e.kind]||e.kind;
      if(e.kind==='tool')label=[d.server,d.tool||d.type,d.status,d.exitCode!=null?'exit '+d.exitCode:'',d.duration_ms!=null?d.duration_ms+' ms':''].filter(Boolean).join(' · ');
      if(e.kind==='usage')label+=' · '+d.total_tokens+' tokens';
      if(e.kind==='checkpoint')label+=' · '+[d.status,d.task_result].filter(Boolean).join(' / ');
      if(e.kind==='grade')label+=' · 通过 '+d.passed+'/'+d.total;
      if(e.kind==='task_complete'&&d.duration_ms!=null)label+=' · '+(d.duration_ms/1000).toFixed(1)+' s';
      row.append(el(compact?'summary':'small','',fullTime(e.at)+'   '+label));
      if(compact){
        if(d.type==='Plan'&&d.text){row.append(el('p','',d.text));row.open=true}
        row.ontoggle=()=>{
          if(row.open&&!row.querySelector('pre'))row.append(el('pre','',JSON.stringify({turn:e.turn,...d},null,2)));
        };
      }
      else if(d.text)row.append(el('p','',d.text));
      if(e.kind==='message'&&d.reply&&!items.some(x=>x.kind==='final_answer'))row.append(el('p','',d.reply));
      panel.append(row);
    }
  }
}
async function loadHistory(target='',scroll=0){
  const ref=member(archiveAgent)?.route?.routeRef;
  if(!ref)return;
  resetHistory();
  activeTask=target;
  const version=historyEpoch;
  $('historyCount').textContent='正在读取';
  let next=null;
  try{
    do{
      const page=await api('history',{route:ref,...next});
      if(version!==historyEpoch)return;
      archiveEvents.push(...page.events);
      next=page.next;
      if(next&&!target&&!renderedTask&&archiveEvents.length)historyIndex();
      $('historyCount').textContent='已读取 '+archiveEvents.length+' 条记录';
    }while(next);
    if(target&&!archiveEvents.some(e=>e.event===target)){
      $('historyCount').textContent='当前工作空间中找不到该任务';
      $('timeline').append(el('p','warning','请检查链接或选择其他成员。'));
      return;
    }
    renderedTask='';
    const position=target?scroll:$('timeline').scrollTop;
    historyIndex();
    if(!target||target===activeTask)$('timeline').scrollTop=position;
    $('taskIndex').querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'});
    $('exportHistory').disabled=!archiveEvents.length;
  }catch(e){if(version===historyEpoch)$('historyCount').textContent='加载未完成，请刷新重试 · '+e.message}
}
function openHistory(target = '') {
  const m = picked()[0];
  if (!enabled(m) || m.local) { tab = 'talk'; resetHistory(); return; }
  archiveAgent = m.ref;
  loadHistory(target);
}
function restoreTask() {
  const [, agent, id] = location.hash.match(/^#thread\/([A-Za-z0-9:_-]+)(?:\/([^/]+))?$/) || [];
  if (!agent) return;
  // Links made before the workbench used the display name.
  const m = members.find(x => x.ref === agent || x.name === agent);
  if (!enabled(m)) return;
  // The public pages link to an agent without naming a task.
  if (!id || m.local) { selected = new Set([m.ref]); panelOpen = true; return; }
  let target;
  try { target = decodeURIComponent(id); } catch { return; }
  selected = new Set([m.ref]); tab = 'history';
  panelOpen = true; openHistory(target);
}
$('reloadHistory').onclick = () => loadHistory(activeTask, $('timeline').scrollTop);
$('historyQuery').oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(historyIndex, 150); };
$('exportHistory').onclick = () => {
  const file = new Blob([JSON.stringify({organization:data.organizationRef,agent:archiveAgent,exportedAt:new Date().toISOString(),events:archiveEvents}, null, 2)], {type:'application/json'});
  const a = el('a');
  a.href = URL.createObjectURL(file); a.download = archiveAgent + '-history.json'; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
};

const pairErrors = {'HTTP 400':'代码是 8 个字母，请核对。','HTTP 404':'代码不对，或已超过 10 分钟。请在电脑上重新获取。','HTTP 409':'最多连接 10 台电脑，请先移除一台。','HTTP 403':'你在当前组织里不能连接电脑，请切换组织再试。'};
let pairStep = 0;
function resetPair() {
  pairStep = 0;
  $('pairNotice').textContent = ''; $('pairFound').hidden = true;
  $('pairCode').disabled = $('pairGo').disabled = false; $('pairGo').textContent = '查找';
}
$('addNode').onclick = () => { $('pairCode').value = ''; resetPair(); $('pairing').showModal(); };
$('pairCode').oninput = resetPair;
$('pairCancel').onclick = () => $('pairing').close();
$('pairForm').onsubmit = async e => {
  e.preventDefault();
  const code = $('pairCode').value, approve = pairStep === 1, rev = epoch;
  $('pairGo').disabled = $('pairCode').disabled = true;
  try {
    const node = await api('node-pair', {code, approve});
    if (rev !== epoch) return;
    if (approve) { $('pairing').close(); await refreshNodes(); return; }
    $('pairName').textContent = node.name + ' · ' + ({macos:'Mac',linux:'Linux'}[node.platform] || node.platform);
    $('pairFound').hidden = false;
    pairStep = 1; $('pairGo').textContent = '这是我的电脑，连接';
    $('pairGo').disabled = $('pairCode').disabled = false;
    $('pairGo').focus();
  } catch (error) {
    if (rev !== epoch) return;
    resetPair();
    $('pairNotice').textContent = pairErrors[error.message] || '没有连上，请稍后重试 · ' + error.message;
  }
};

// A reply comes from a model, so anyone reading it can report it to a person without leaving
// the page. The RE8CH inquiry desk takes it. It knows 8i.fyi and not the runtime's own
// address, so the button is only there.
let reported = null;
const reportText = () => ['[AI 回复举报] ' + $('reportReason').value, 'agent: ' + reported.name, 'message: ' + reported.ref, 'time: ' + reported.at,
  $('reportNote').value.trim() && '说明: ' + $('reportNote').value.trim(), '回复: ' + reported.reply].filter(Boolean).join('\n').slice(0, 2900);
function openReport(m, message) {
  reported = {name:m.name, ref:message.messageRef, at:message.updatedAt, reply:message.reply};
  $('reportReason').value = ''; $('reportNote').value = ''; $('reportConsent').checked = false;
  $('reportNotice').textContent = ''; $('reportGo').disabled = false;
  $('reportFields').hidden = false; $('reportGo').hidden = false; $('reportCancel').textContent = '取消';
  $('report').showModal();
}
$('reportCancel').onclick = () => $('report').close();
$('reportForm').onsubmit = async e => {
  e.preventDefault();
  const mine = reported;
  $('reportGo').disabled = true; $('reportNotice').textContent = '正在提交…';
  let sent = false;
  try {
    const r = await fetch('https://re8ch.com/inquire?card=1&page=/&site=' + location.hostname, {method:'POST', credentials:'omit', referrerPolicy:'origin', redirect:'error', signal:AbortSignal.timeout(15000),
      body:new URLSearchParams({email:$('reportEmail').value.trim(), message:reportText(), consent:'yes', topic:'feedback'})});
    sent = r.status === 204;
  } catch {}
  if (mine !== reported) return;
  $('reportGo').disabled = false;
  $('reportNotice').textContent = sent ? '已收到举报。我们会查看，并通过邮件回复你。' : '没有提交成功，请稍后重试。';
  if (sent) { $('reportFields').hidden = $('reportGo').hidden = true; $('reportCancel').textContent = '关闭'; }
};

let reviewVersion=0;
const reviewDialog=$('deviceReview');
reviewDialog.onclose=()=>{
  reviewVersion++;
  $('deviceList').replaceChildren();
  $('deviceNotice').textContent='';
};
$('closeDevices').onclick=()=>reviewDialog.close();
$('devices').onclick=()=>{reviewDialog.showModal();loadDevices()};
$('reloadDevices').onclick=()=>loadDevices();
async function loadDevices(){
  const version=++reviewVersion, list=$('deviceList'), note=$('deviceNotice');
  list.replaceChildren();
  note.textContent='正在获取申请…';
  try{
    const entries=await api('devices',{});
    if(version!==reviewVersion||!reviewDialog.open)return;
    note.textContent=entries.length?'待核对 · '+entries.length:'暂无有效申请。申请提交后 15 分钟内可以批准。';
    for(const {route:ref,ref:digest,device:d} of entries){
      const card=el('article'), title=member(ref)?.name||ref;
      const button=el('button','gold','批准此设备');
      const status=el('p');
      status.setAttribute('role','status');
      card.append(el('h3','',title),el('p','','审批截止 '+fullTime(d.approveBefore)+' · 有效至 '+fullTime(d.validUntil)));
      for(const [label,value] of [['账号',d.subjectId],['运行实例',d.runtimeUID],['设备',d.keyId],['Ed25519 公钥',d.publicKey]]){
        card.append(el('small','',label),el('code','',value));
      }
      card.append(button,status);
      list.append(card);
      button.onclick=async()=>{
        if(!data?.deviceReview||version!==reviewVersion)return;
        if(Date.now()>=Date.parse(d.approveBefore)){
          button.disabled=true;status.textContent='申请已过期，请让 Agent 重新申请。';return;
        }
        if(!confirm('批准 '+title+' 的设备？\n公钥 '+d.publicKey+'\n有效至 '+fullTime(d.validUntil)))return;
        button.disabled=true;
        status.textContent='等待 UserHub 确认…';
        try{
          const result=await api('devices',{ref:digest});
          if(result.approved!==digest)throw Error();
          status.textContent='UserHub 已批准，等待 Agent 签名验证。';
          button.textContent='已批准';
        }catch(e){
          status.textContent=e.message==='HTTP 403'?'UserHub 未授权，请使用独立的组织所有者账号。':
            e.message==='HTTP 409'?'申请已变更或过期，请刷新。':'未确认审批结果，请先核对 UserHub 状态。';
        }
      };
    }
  }catch(e){if(version===reviewVersion)note.textContent='读取失败 · '+e.message}
}

// The sign-in page returns without the address fragment, so this tab remembers the view.
setView(location.hash === '#chat' || (!location.hash && sessionStorage.getItem('hiveView') === 'chat') ? 'chat' : 'map', true);
$('more').addEventListener('click', e => { if (e.target.closest('button,a')) $('more').open = false; });
document.addEventListener('click', e => { if (!$('more').contains(e.target)) $('more').open = false; });
fetch('/hive/portraits.json').then(r => r.json()).then(p => { portraits = p; }).catch(() => {}).finally(async () => {
  render();
  if (!await ready) return;
  refresh();
  setInterval(refresh, 20000);
  // A local task can finish in seconds, and a new computer connects in seconds, so follow both closely.
  setInterval(() => { if (data && !document.hidden && (nodes?.tasks.some(t => !settled(t)) || nodes?.nodes.some(n => !n.seenAt))) refreshNodes(); }, 3000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
});
