// Run with Node, playwright-core and Google Chrome. All requests use local fixtures.
// Reporting an AI reply happens inside the page, and is offered only on 8i.fyi.
const path = require('node:path'),
  fs = require('node:fs');
const { chromium } = require('playwright-core'),
  assert = require('node:assert');
// The runtime serves the page on both addresses, so its own policy decides what may be sent.
const policy = fs.readFileSync(path.join(__dirname, '../cmd/8i/hive.go'), 'utf8').match(/"Content-Security-Policy", "([^"]+)"/)[1];
const types = { html: 'text/html', js: 'text/javascript', css: 'text/css', json: 'application/json', svg: 'image/svg+xml', png: 'image/png' };
(async () => {
  const browser = await chromium.launch({ channel: 'chrome', args: ['--enable-unsafe-swiftshader'] });
  try {
    const route = { label: 'Aurora', agentRef: 'centurion-aurora', routeRef: 'direct:centurion-aurora', seenAt: new Date().toISOString(), expiresAt: '2099-01-01' };
    const api = {
      context: { organizationRef: 'demo', routes: [route], messages: [{ routeRef: route.routeRef, messageRef: 'm1', body: '你好', reply: '长'.repeat(4000), state: 'completed', createdAt: new Date().toISOString(), updatedAt: new Date().toISOString(), tools: [] }] },
      directory: { organizationRef: 'demo', agents: [{ agentRef: route.agentRef, displayName: 'Aurora', roleTitle: 'Coordinator' }] },
    };
    const sent = [];
    let status = 503;
    const open = async (home) => {
      const p = await browser.newPage({ viewport: { width: 390, height: 840 } });
      await p.route('**/*', (r) => {
        const u = new URL(r.request().url()), k = u.pathname.split('/').pop();
        if (u.host === 're8ch.com') {
          sent.push({ url: u.href, body: new URLSearchParams(r.request().postData()) });
          return r.fulfill({ status, headers: { 'Access-Control-Allow-Origin': home } });
        }
        if (u.origin !== home) return r.abort();
        if (u.pathname === '/auth/session') return r.fulfill({ json: { defaultSource: 're8ch' } });
        if (u.pathname.startsWith('/hive/api/')) return api[k] ? r.fulfill({ json: { result: api[k] } }) : r.fulfill({ status: 404 });
        const file = k || 'index.html';
        return r.fulfill({
          path: path.join(__dirname, '../cmd/8i/hive', file),
          headers: { 'Content-Type': types[file.split('.').pop()] || 'text/plain', 'Content-Security-Policy': policy, 'Referrer-Policy': 'no-referrer' },
        });
      });
      p.setDefaultTimeout(8000);
      await p.goto(home + '/hive/');
      await p.click('[data-view=team]');
      await p.click('#roster button');
      await p.waitForSelector('.foot button');
      return p;
    };

    const p = await open('https://8i.fyi');
    await p.click('.foot button:has-text("举报")');
    // Nothing leaves the page without a reason, an address and consent.
    await p.click('#reportGo');
    assert.equal(sent.length, 0);
    await p.selectOption('#reportReason', '虚假或误导信息');
    await p.fill('#reportNote', '事实不对');
    await p.fill('#reportEmail', 're8ch-qa-hive@example.com');
    await p.click('#reportGo');
    assert.equal(sent.length, 0);
    await p.check('#reportConsent');
    await p.click('#reportGo');
    await p.waitForSelector('#reportNotice:has-text("没有提交成功")');
    assert.equal(await p.inputValue('#reportNote'), '事实不对');
    status = 204;
    await p.click('#reportGo');
    await p.waitForSelector('#reportNotice:has-text("已收到举报")');
    assert.equal(await p.locator('#reportFields').isVisible(), false);
    const { url, body } = sent.at(-1);
    assert.equal(url, 'https://re8ch.com/inquire?card=1&page=/&site=8i.fyi');
    assert.deepEqual([body.get('topic'), body.get('consent'), body.get('email')], ['feedback', 'yes', 're8ch-qa-hive@example.com']);
    // The desk refuses more than 3000 characters, its own prefix included.
    assert.ok(body.get('message').length <= 2900);
    assert.match(body.get('message'), /虚假或误导信息[\s\S]*Aurora[\s\S]*m1[\s\S]*事实不对/);
    await p.click('#reportCancel');
    assert.equal(new URL(p.url()).origin, 'https://8i.fyi');

    const own = await open('https://eighti.service.re8ch.com');
    assert.equal(await own.locator('.foot button:has-text("举报")').count(), 0);
    console.log('passed');
  } finally {
    await browser.close();
  }
})();
