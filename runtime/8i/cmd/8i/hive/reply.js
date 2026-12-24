'use strict';
// Shared by the Hive page and the Mac app: build nodes and show an agent's reply.
const el = (tag, cls, value) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (value !== undefined) node.textContent = value;
  return node;
};

// Agents deliver through GitHub, so surface those links instead of leaving them in prose.
function githubLinks(text) {
  const links = new Map();
  for (const [url, repo, kind, number] of (text || '').matchAll(/https:\/\/github\.com\/([\w.-]+\/[\w.-]+)\/(pull|issues)\/(\d+)/g)) {
    links.set(repo + '#' + number, {url, kind: kind === 'pull' ? 'Pull Request' : 'Issue'});
  }
  return links;
}
function outputCard(links) {
  const box = el('div', 'results');
  for (const [label, {url, kind}] of links) {
    const a = el('a');
    a.href = url; a.target = '_blank'; a.rel = 'noopener';
    a.append(el('b', '', label), el('small', '', kind), el('span', '', '↗'));
    box.append(a);
  }
  return box;
}

// Replies are untrusted text. Build nodes only, and link only https addresses.
function inline(parent, text) {
  let at = 0;
  for (const match of text.matchAll(/`([^`\n]+)`|\*\*([^*\n]+)\*\*|\[([^\]\n]+)\]\((https:\/\/[^\s)]+)\)|https:\/\/[^\s<>"'`，。；、）)]+/g)) {
    parent.append(text.slice(at, match.index));
    if (match[1]) parent.append(el('code', '', match[1]));
    else if (match[2]) parent.append(el('strong', '', match[2]));
    else {
      const a = el('a', 'textLink', match[3] || match[0]);
      a.href = match[4] || match[0]; a.target = '_blank'; a.rel = 'noopener';
      parent.append(a);
    }
    at = match.index + match[0].length;
  }
  parent.append(text.slice(at));
}
function prose(text) {
  const box = el('div', 'prose');
  text.split(/^```[^\n]*\n([\s\S]*?)(?:^```[ \t]*$|$(?![\s\S]))/m).forEach((part, i) => {
    if (i % 2) { box.append(el('pre', '', part.replace(/\n$/, ''))); return; }
    let list = null, table = null;
    const lines = part.split('\n'), cells = l => l.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map(c => c.trim().replaceAll('\\|', '|'));
    const rule = l => /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$/.test(l || '');
    for (const [n, block] of lines.entries()) {
      // A table starts with its heads above a line of dashes and ends with its last bar.
      if (table ? block.includes('|') : block.includes('|') && rule(lines[n + 1])) {
        if (table && n === table.rule) continue;
        const row = el('tr'), kind = table ? 'td' : 'th';
        if (!table) {
          const frame = el('div', 'table');
          table = {body: el('table'), rule: n + 1};
          frame.append(table.body); box.append(frame); list = null;
        }
        for (const c of cells(block)) { const cell = el(kind); inline(cell, c); row.append(cell); }
        table.body.append(row);
        continue;
      }
      table = null;
      const item = block.match(/^\s*(?:([-*•])|(\d+)[.)])\s+(.+)/), head = block.match(/^#{1,4}\s+(.+)/);
      if (item) {
        const tag = item[1] ? 'UL' : 'OL';
        if (list?.tagName !== tag) { list = el(tag); if (item[2]) list.start = Number(item[2]); box.append(list); }
        const row = el('li'); inline(row, item[3]); list.append(row);
        continue;
      }
      if (!block.trim()) continue;
      list = null;
      const row = el(head ? 'h3' : 'p');
      inline(row, head ? head[1] : block);
      box.append(row);
    }
  });
  return box;
}
function explain(parent, heading, text) {
  const blank = el('div', 'empty');
  blank.append(el('strong', '', heading), el('div', '', text));
  parent.append(blank);
  return blank;
}
