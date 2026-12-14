// Run in an isolated test profile with playwright-core and Chrome installed.
const { chromium } = require('playwright-core');
const { pathToFileURL } = require('node:url');
const path = require('node:path');
const assert = require('node:assert/strict');

async function check() {
  const browser = await chromium.launch({channel:'chrome', headless:true, chromiumSandbox:true});
  try {
    const page = await browser.newPage({offline:true});
    page.setDefaultTimeout(8000);
    await page.goto(pathToFileURL(path.join(__dirname,'collaboration.html')).href);
    const code = await page.locator('strong').innerText();
    assert.match(code,/^[a-f0-9]{8}$/);
    const input = page.getByRole('textbox');
    const verify = page.getByRole('button');
    await input.fill('wrong');
    await verify.click();
    assert.equal(await page.locator('output').innerText(),'Try again');
    await input.click();
    await input.press('End');
    await input.clear();
    await page.keyboard.type(code);
    await verify.click();
    assert.equal(await page.locator('output').innerText(),'Accepted '+code);
    assert.ok(await verify.isDisabled());
    assert.ok((await page.screenshot()).length > 0);
    console.log('Local browser fixture passed');
  } finally {
    await browser.close();
  }
}
check().catch(error => {console.error(error.message);process.exitCode=1;});
