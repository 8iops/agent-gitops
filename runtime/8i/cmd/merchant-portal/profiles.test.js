import {test} from 'node:test';
import assert from 'node:assert/strict';
import {profileMenu, switchInPlace} from './profiles.js';

const labels = ['wed2c:a','meta:a','ebay:a','ebay:b','chrome:agent001','owner:codex',
                'wed2c:legacy-a','ebay:legacy-a'];
test('A starts at Meta and preserves an allowed choice on reload', () => {
  const menu = profileMenu(labels);
  assert.equal(menu.initial, 'meta:a');
  assert.deepEqual(menu.accounts.get('a'), ['wed2c', 'meta', 'ebay']);
  assert.deepEqual(menu.accounts.get('legacy-a'), ['wed2c', 'ebay']);
  assert.equal(profileMenu(labels, 'ebay:a').initial, 'ebay:a');
  assert.equal(profileMenu(labels, 'amazon:a').initial, 'meta:a');
  assert.equal(profileMenu([]).initial, undefined);
});
test('only aliases of one shared desktop can switch platforms in place', () => {
  const menu = profileMenu(labels);
  assert.ok(switchInPlace(menu, 'meta:a', 'wed2c:a'));
  assert.ok(switchInPlace(menu, 'wed2c:a', 'ebay:a'));
  for (const item of ['ebay:b','wed2c:legacy-a','chrome:agent001','owner:codex','amazon:a']) {
    assert.ok(!switchInPlace(menu, 'meta:a', item));
    assert.ok(!switchInPlace(menu, item, 'meta:a'));
  }
  assert.ok(!switchInPlace(menu, 'wed2c:legacy-a', 'ebay:legacy-a'));
  assert.ok(!switchInPlace(profileMenu(['ebay:a','meta:a']), 'meta:a', 'ebay:a'));
});
test('virtual shortcuts reuse only account A without legacy profiles',()=>{
  const virtual=['x','linkedin','threads','shopify','tiktokshop','etsy','walmart','1688','pdd',
    'pinterest','googlemerchant','googleads','ga4','searchconsole','impact','awin'];
  const menu=profileMenu([...labels,...virtual.map(name=>name+':a')]);
  for(const name of virtual){
    assert.ok(switchInPlace(menu,'meta:a',name+':a'));
    assert.ok(!switchInPlace(menu,'meta:a',name+':legacy-a'));
  }
});
