// Drive a real page through the environment's own MCP command, as an agent would.
const assert = require('node:assert');
const http = require('node:http');
const { spawn, execFileSync } = require('node:child_process');

const page = `<title>start</title><input autofocus oninput="document.title='typed '+this.value">
<button onclick="document.title='clicked'">确认</button>`;
const site = http.createServer((_, res) => res.setHeader('content-type', 'text/html; charset=utf-8').end(page));
const server = spawn('browser', { stdio: ['pipe', 'pipe', 'inherit'] });
const waiting = new Map();
let buffer = '', id = 0;
server.stdout.on('data', chunk => {
  const lines = (buffer += chunk).split('\n');
  buffer = lines.pop();
  for (const line of lines.filter(Boolean)) {
    const message = JSON.parse(line);
    waiting.get(message.id)?.(message);
  }
});
const send = message => server.stdin.write(JSON.stringify({ jsonrpc: '2.0', ...message }) + '\n');
const ask = (method, params) => new Promise(done => { waiting.set(++id, done); send({ id, method, params }); });
const call = async (name, args) => {
  const { result, error } = await ask('tools/call', { name, arguments: args });
  const text = result?.content.map(part => part.text ?? '').join('\n');
  assert(!error && !result.isError, error?.message ?? text);
  return text;
};
setTimeout(() => { console.error('timed out'); process.exit(1); }, 120000).unref();

(async () => {
  await new Promise(done => site.listen(0, '127.0.0.1', done));
  await ask('initialize', { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'check', version: '1' } });
  send({ method: 'notifications/initialized' });
  const shown = await call('browser_navigate', { url: `http://127.0.0.1:${site.address().port}/` });
  const snapshot = shown.includes('确认') ? shown : await call('browser_snapshot', {});
  const ref = snapshot.match(/button "确认".*?\[ref=(\w+)\]/)[1];
  // Click and type on the desktop, as a person would: a new window keeps the keyboard in its address bar.
  execFileSync('xdotool', ['search', '--sync', '--onlyvisible', '--class', 'chromium', 'windowactivate', '--sync']);
  const where = await call('browser_evaluate', { function: `() => {
    const box = document.querySelector('input').getBoundingClientRect();
    return 'at ' + Math.round(screenX + box.x + box.width / 2) + ' ' + Math.round(screenY + outerHeight - innerHeight + box.y + box.height / 2);
  }` });
  const [, x, y] = where.match(/at (\d+) (\d+)/);
  execFileSync('xdotool', ['mousemove', '--sync', x, y, 'click', '1']);
  execFileSync('xdotool', ['type', '--delay', '50', 'hello']);
  assert.match(await call('browser_evaluate', { function: '() => document.title' }), /typed hello/);
  console.log('desktop keys reached the page');
  await call('browser_click', { element: '确认', ref, target: ref });
  assert.match(await call('browser_evaluate', { function: '() => document.title' }), /clicked/);
  console.log('clicked through MCP');
  process.exit(0);
})().catch(error => { console.error(error); process.exit(1); });
