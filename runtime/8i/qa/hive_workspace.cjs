// Run with Node, playwright-core and Google Chrome. All requests use local fixtures.
const path = require('node:path');
const { chromium } = require('playwright-core'),
  assert = require('node:assert');
(async () => {
  const browser = await chromium.launch({ channel: 'chrome', args: ['--enable-unsafe-swiftshader'] });
  try {
    const p = await browser.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: 'dark' });
    let historyReads = 0;
    const errors = [];
    p.on('pageerror', (e) => {
      console.log(e);
      errors.push(e);
    });
    const routes = 'Aurora Eclipse Magnetar Nebula Pulsar Quasar Redshift Solaris Supernova Zenith'
      .split(' ')
      .map((label, i) => ({
        label,
        agentRef: 'centurion-' + label.toLowerCase(),
        routeRef: 'direct:centurion-' + label.toLowerCase(),
        seenAt: new Date(Date.now() - i * 35000).toISOString(),
        expiresAt: '2099-01-01',
      }));
    const messages = routes.slice(0, 6).map(({ routeRef }, i) => ({
      routeRef,
      messageRef: 'm' + i,
      body: [
        '检查登录授权流程',
        '审查移动端样式',
        '同步交付记录',
        '检查消息队列',
        '核对存储告警',
        '更新接口说明',
      ][i],
      state: ['working', 'deferred', 'queued', 'completed', 'completed', 'completed'][i],
      createdAt: new Date(Date.now() - i * 95000).toISOString(),
      tools: [],
    }));
    const organizationRef = 'RE8CH';
    const api = {
      logout: {},
      nodes: {
        nodes: [
          {
            nodeRef: 'mac',
            name: 'MacBook',
            online: true,
            seenAt: new Date().toISOString(),
            agents: [{ id: 'codex' }, { id: 'agy' }],
          },
        ],
        tasks: [],
      },
      context: {
        organizationRef,
        routes,
        messages,
        channels: [
          { from: routes[0].agentRef, to: routes[1].agentRef, protocol: 'Mailbox' },
          { from: routes[0].agentRef, to: 'local:mac:codex', protocol: 'Plugin' },
          { from: routes[2].agentRef, to: routes[3].agentRef, protocol: 'A2A' },
          { from: 'hidden', to: routes[1].agentRef, protocol: 'Mailbox' },
        ],
      },
      directory: {
        organizationRef,
        agents: routes.map((r) => ({
          agentRef: r.agentRef,
          displayName: r.label,
          roleTitle: r.label === 'Aurora' ? 'Coordinator' : 'Implementation',
        })),
      },
    };
    await p.route('**/*', (r) => {
      const u = new URL(r.request().url()),
        k = u.pathname.split('/').pop();
      if (k === 'agents') return r.fulfill({ json: { agents: [] } });
      if (k === 'history') historyReads++;
      if (u.host !== 'localhost') return r.abort();
      if (u.pathname.startsWith('/hive/api/'))
        return api[k] ? r.fulfill({ json: { result: api[k] } }) : r.fulfill({ status: 404 });
      return r.fulfill({ path: path.join(__dirname, '../cmd/8i/hive', k || 'index.html') });
    });
    p.setDefaultTimeout(4000);
    await p.goto('http://localhost/hive/');
    await p.waitForSelector('#roster button');

    await p.waitForSelector('.tag.group.local');
    const positions = () =>
      p.locator('.tag.cell').evaluateAll((rows) => rows.map((row) => row.style.transform));
    assert.equal(await p.locator('.tag.hub').count(), 0);
    assert.equal(
      await p
        .locator('.tag.cell .mark')
        .first()
        .evaluate((e) => getComputedStyle(e).boxShadow),
      'none',
    );
    for (const protocol of ['Plugin', 'Mailbox', 'A2A']) {
      await p.selectOption('#channel', protocol);
      assert.ok((await p.innerText('#channelNote')).startsWith(protocol + ' · '));
    }
    await p.selectOption('#channel', '');
    await p.selectOption('#deviceScope', 'local:mac');
    assert.equal((await positions()).length, 2);
    assert.equal(await p.locator('#channelNote').isVisible(), false);
    await p.selectOption('#deviceScope', '');
    const before = await positions();
    assert.equal(before.length, 12);
    const canvas = await p.locator('#scene canvas').boundingBox();
    await p.mouse.move(canvas.x + 20, canvas.y + 30);
    await p.mouse.down();
    await p.mouse.move(canvas.x + 100, canvas.y + 50, { steps: 5 });
    await p.mouse.up();
    await p.waitForFunction(
      (home) => document.querySelector('.tag.cell').style.transform !== home,
      before[0],
    );
    await p.click('[data-zoom="0"]');
    await p.waitForFunction(
      (home) => document.querySelector('.tag.cell').style.transform === home,
      before[0],
    );
    assert.deepEqual(await positions(), before);
    await p.click('[data-pass=open]');
    assert.deepEqual(await positions(), before);
    await p.click('[data-pass=all]');
    for (const [option, theme] of [
      ['light', 'light'],
      ['dark', 'dark'],
      ['auto', 'dark'],
    ]) {
      await p.selectOption('#appearance', option);
      assert.equal(await p.getAttribute('html', 'data-theme'), theme);
      assert.equal(await p.locator('.tag.group').count(), 2);
    }
    await p.click('[data-stream=issues]');
    assert.equal(await p.locator('#eventsList button').count(), 1);
    await p.click('#eventsList button');
    await p.waitForSelector('#feed .turn:focus');
    assert.match(await p.innerText('#pulse'), /等待重试/);
    await p.waitForSelector('#feed .turn:has-text("执行细节读取失败")');
    assert.equal(historyReads, 1);
    await p.click('#back');
    await p.keyboard.press('Control+k');
    await p.fill('#query', '存储');
    await p.keyboard.press('Enter');
    await p.waitForSelector('#feed .turn:focus');
    await p.click('#back');
    await p.click('#multi');
    await p.click('#roster button');
    assert.match(await p.innerText('#picked'), /已选 1/);
    await p.click('#multi');
    await p.setViewportSize({ width: 390, height: 840 });
    await p.emulateMedia({ colorScheme: 'light', reducedMotion: 'reduce' });
    await p.waitForSelector('html[data-theme=light]');
    await p.click('[data-view=team]');
    await p.click('#roster button');
    await p.click('#back');
    await p.click('[data-view=map]');
    await p.click('[data-view=updates]');
    await p.click('#eventsList button');
    await p.click('#back');
    await p.click('#jump');
    await p.fill('#query', 'Aurora');
    await p.keyboard.press('ArrowDown');
    await p.keyboard.press('Enter');
    await p.waitForSelector('#panel');
    await p.click('#toggleSummary');
    await p.waitForSelector('#summary');
    await p.click('#back');
    await p.click('#logout');
    await p.waitForSelector('#signin');
    assert.equal(await p.locator('#eventsList button,#roster button,#matches button').count(), 0);
    assert.equal(errors.length, 0);
    console.log('passed');
  } finally {
    await browser.close();
  }
})();
