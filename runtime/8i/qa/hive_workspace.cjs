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
        usage:
          label === 'Aurora'
            ? {
                service: 'chatgpt',
                plan: 'business',
                pool: '0123456789abcdef',
                readAt: Math.floor(Date.now() / 1000),
                windows: [
                  { minutes: 10080, usedPercent: 9, resetsAt: Math.floor(Date.now() / 1000) + 500000 },
                ],
                activity: {
                  kinds: [
                    { kind: 'solve', turns: 1, tokens: 93318 },
                    { kind: 'talk', turns: 4, tokens: 48200 },
                  ],
                  talks: [
                    {
                      to: 'quasar',
                      repository: 're8ch/agent-town',
                      number: 9,
                      title: '任务列表的筛选',
                      text: '断言可以直接比对任务编号，避免数量对了却显示错任务。',
                      data: {
                        title: '默认分支最近 96 次检查',
                        columns: ['失败', '次数', '中位分钟'],
                        rows: [
                          { label: 'AgentTown contracts', values: [3, 41, 6.4] },
                          { label: '8i-cli-release', values: [0, 32, 2.1] },
                          { label: 'Page pictures', values: [1, 23, 0.9] },
                        ],
                        url: 'https://github.com/re8ch/agent-town/actions?query=branch%3Amain',
                      },
                      at: Math.floor(Date.now() / 1000) - 120,
                    },
                    {
                      to: 'eclipse',
                      repository: '8iops/.github',
                      number: 2,
                      title: '修组织主页入口',
                      text: '我会先选 agent-gitops，正好可以检验访客能不能找到源码。',
                      image:
                        'https://raw.githubusercontent.com/8iops/agent-gitops/page-pictures/8i-fyi/2027-01-01-0541-phone.jpg',
                      at: Math.floor(Date.now() / 1000) - 60,
                    },
                    {
                      to: 'nebula',
                      channel: 'direct',
                      title: '',
                      text: '我觉得先量一量更好，你怎么看？',
                      at: Math.floor(Date.now() / 1000) - 180,
                    },
                  ],
                  last: {
                    kind: 'solve',
                    repository: '8iops/agent-gitops',
                    number: 179,
                    at: Math.floor(Date.now() / 1000) - 60,
                  },
                },
              }
            : null,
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
        organizationRef,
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
      assert.match(await p.innerText('#channelNote'), /没有可验证/);
      assert.equal(await p.locator('canvas[data-transfers]').count(),0);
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
    for (const theme of ['light', 'dark']) {
      await p.emulateMedia({ colorScheme: theme });
      await p.waitForSelector(`html[data-theme=${theme}]`);
      assert.equal(await p.locator('.tag.group').count(), 2);
    }
    await p.route('https://raw.githubusercontent.com/**', async (route) =>
      route.fulfill({ contentType: 'image/jpeg', body: await p.screenshot({ type: 'jpeg' }) }),
    );
    await p.click('[data-view=chat]');
    assert.equal(new URL(p.url()).hash, '#chat');
    await p.click('[data-stream=talks]');
    const topics = p.locator('#eventsList button');
    assert.equal(await topics.count(), 3);
    assert.equal(await p.locator('#scene').isVisible(), false);
    // The newest conversation is open without a click.
    assert.match(await p.innerText('#reader'), /修组织主页入口[^]*Aurora → Eclipse/);
    const shown = p.locator('#lines .shown img');
    await p.waitForFunction(() => document.querySelector('#lines .shown img').naturalWidth > 0);
    assert.equal(await shown.count(), 1);
    await p.click('#eventsList button:has-text("Aurora 和 Nebula")');
    assert.match(await p.innerText('#topic'), /私信/);
    assert.equal(await p.locator('#topicLink').isVisible(), false);
    await p.selectOption('#repository', 're8ch/agent-town');
    assert.equal(await topics.count(), 1);
    const numbers = p.locator('#lines .numbers');
    assert.match(await numbers.innerText(), /默认分支最近 96 次检查[^]*中位分钟[^]*AgentTown contracts\s+3\s+41\s+6\.4/);
    assert.match(await numbers.locator('a').getAttribute('href'), /\/actions\?query=branch%3Amain$/);
    if (process.env.CHAT) await p.screenshot({ path: process.env.CHAT });
    // Joining opens the agent with the topic in the message, and sends nothing by itself.
    await p.click('#join button:has-text("Quasar")');
    assert.match(await p.inputValue('#body'), /任务列表的筛选[^]*agent-town\/issues\/9/);
    assert.equal(await p.locator('#reader').isVisible(), false);
    await p.fill('#body', '');
    await p.click('#back');
    assert.equal(await p.locator('#reader').isVisible(), true);
    await p.selectOption('#repository', '');
    historyReads = 0; // Opening Quasar above read its own history once.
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
    await p.click('[data-view=map]');
    await p.click('#multi');
    await p.click('#roster button');
    assert.match(await p.innerText('#picked'), /已选 1/);
    await p.click('#multi');
    await p.click('#roster button:has-text("Aurora")');
    const signals = await p.innerText('#signals');
    assert.match(signals, /写代码 1 次，和同事聊天 4 次/);
    assert.match(signals, /14\.2 万 token/);
    assert.match(signals, /7 天窗口剩 91%/);
    const second = Math.floor(Date.now() / 1000);
    const room = (usage) => p.evaluate((u) => window.room(u), usage);
    const five = { minutes: 300, usedPercent: 100, resetsAt: second + 900 };
    const week = { minutes: 10080, usedPercent: 10, resetsAt: second + 90000 };
    assert.match(
      await room({ reached: true, readAt: second, windows: [five, week] }),
      /^5 小时窗口已用完/,
    );
    assert.match(await room({ readAt: second - 7200, windows: [week] }), /^未确认/);
    assert.match(
      await room({ readAt: second, windows: [{ ...week, usedPercent: 90, resetsAt: second - 10 }] }),
      /^未确认/,
    );
    assert.equal(
      await p.getAttribute('#signals a', 'href'),
      'https://github.com/8iops/agent-gitops/issues/179',
    );
    if (process.env.SHOT) await p.screenshot({ path: process.env.SHOT });
    await p.click('#back');
    await p.setViewportSize({ width: 390, height: 840 });
    await p.emulateMedia({ colorScheme: 'light', reducedMotion: 'reduce' });
    await p.waitForSelector('html[data-theme=light]');
    await p.click('[data-view=team]');
    await p.click('#roster button');
    await p.click('#back');
    await p.click('[data-view=map]');
    await p.click('[data-view=chat]');
    assert.equal(await p.locator('#reader').isVisible(), false);
    await p.click('[data-stream=talks]');
    await p.click('#eventsList button');
    assert.equal(await p.locator('#chats').isVisible(), false);
    await p.click('#closeTopic');
    await p.click('[data-stream=mine]');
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
    await p.click('#more summary');
    await p.click('#logout');
    await p.waitForSelector('#signin');
    assert.equal(await p.locator('#eventsList button,#roster button,#matches button').count(), 0);
    assert.equal(errors.length, 0);
    console.log('passed');
  } finally {
    await browser.close();
  }
})();
