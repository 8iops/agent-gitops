'use strict';
// The endpoint returns only fields approved for publication; see runtime/8i/README.md.
const source = 'https://eighti.service.re8ch.com/public/agents';
const words = document.documentElement.lang === 'zh-CN'
  ? { on: '可用', off: '暂不可用', unknown: '暂时无法读取状态' }
  : { on: 'Available', off: 'Not available', unknown: 'Status unavailable' };

function show(node, state) {
  node.dataset.state = state;
  node.firstElementChild.textContent = words[state];
}

function listWork(section, work) {
  const rows = [];
  for (const item of Array.isArray(work) ? work : []) {
    if (!/^[\w.-]+\/[\w.-]+$/.test(item.repository) || !Number.isSafeInteger(item.number) || item.number < 1) continue;
    const row = document.createElement('li');
    const link = document.createElement('a');
    link.href = `https://github.com/${item.repository}/pull/${item.number}`;
    link.textContent = `${item.repository}#${item.number}`;
    row.append(link);
    const when = new Date(item.at);
    if (!Number.isNaN(when.getTime())) {
      const time = document.createElement('time');
      time.dateTime = item.at;
      time.textContent = when.toLocaleDateString(document.documentElement.lang, { dateStyle: 'medium' });
      row.append(' ', time);
    }
    rows.push(row);
  }
  section.querySelector('ul').replaceChildren(...rows);
  section.hidden = rows.length === 0;
}

async function refresh() {
  let agents = null;
  try {
    const response = await fetch(source, { credentials: 'omit', signal: AbortSignal.timeout(10000) });
    if (!response.ok) throw new Error(String(response.status));
    const body = await response.json();
    agents = new Map(body.agents.map((agent) => [agent.agentRef, agent]));
  } catch {
    // A failed read is unknown. It says nothing about whether an agent is running.
  }
  const find = (name) => agents?.get('centurion-' + name.toLowerCase());
  for (const node of document.querySelectorAll('[data-status]')) {
    const agent = find(node.dataset.status);
    show(node, typeof agent?.available === 'boolean' ? (agent.available ? 'on' : 'off') : 'unknown');
  }
  for (const section of document.querySelectorAll('[data-work]')) {
    listWork(section, find(section.dataset.work)?.work);
  }
}

refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 60000);
