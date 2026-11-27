// phone-access 3.1: Chat's phone layout as decisions: the [ui.phone] choices in force (the lab's over config.toml's over
// the defaults, anything not allowed dropped), the lab's choices from a frame's address, the width it switches at, the
// Needs you route, and the /lab page's own pure parts.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const P = await import(pathToFileURL(path.join(root, 'web/phone-prefs.js')).href);
const L = await import(pathToFileURL(path.join(root, 'web/lab.js')).href);
const C = await import(pathToFileURL(path.join(root, 'web/chat/chat.js')).href).catch(e => ({ skip: e }));

test('the choices in force: the lab over config.toml over the defaults', () => {
  assert.deepEqual(P.phonePrefs(null, null), P.DEFAULTS);
  assert.deepEqual(P.phonePrefs({ dock: 'stacked', text: 17 }, null), { ...P.DEFAULTS, dock: 'stacked', text: 17 });
  assert.deepEqual(P.phonePrefs({ dock: 'stacked' }, { dock: 'row', home: 'list' }), { ...P.DEFAULTS, dock: 'row', home: 'list' });
  assert.deepEqual(P.phonePrefs({ width: 500, buttons: '48', swipe: 'yes', extra: 1 }, 'nonsense'), P.DEFAULTS, 'not one of its choices: dropped');
  for (const [k, v] of Object.entries(P.DEFAULTS)) assert.ok(P.CHOICES[k].includes(v), k);
});

test('the lab’s choices from a frame’s address', () => {
  assert.equal(P.labFrom(''), null);
  assert.equal(P.labFrom('?mock'), null);
  assert.equal(P.labFrom('?lab=%7Bbroken'), null);
  assert.deepEqual(P.labFrom('?mock&lab=' + encodeURIComponent(JSON.stringify({ home: 'list', drawer: true }))), { home: 'list', drawer: true });
});

test('the phone layout below the chosen width', () => {
  assert.equal(P.isPhone(390, P.DEFAULTS), true);
  assert.equal(P.isPhone(759, { width: 760 }), true);
  assert.equal(P.isPhone(760, { width: 760 }), false);
  assert.equal(P.isPhone(673, { width: 600 }), false, 'a foldable opened flat, with the smallest width');
  assert.equal(P.isPhone(673, { width: 700 }), true);
  assert.equal(P.isPhone(0, P.DEFAULTS), false, 'not measured yet');
});

test('the Needs you route is a page of its own', { skip: C.skip && 'needs the page modules' }, () => {
  assert.deepEqual(C.subPage({ parts: ['chat', 'pending'] }), { page: 'pending' });
  assert.equal(C.subPage({ parts: ['chat', 't_abc'] }), null);
});

test('the lab: every choice shown once, the frames’ addresses, what changed', () => {
  assert.deepEqual(L.GROUPS.map(g => g.key).sort(), Object.keys(P.CHOICES).sort());
  for (const g of L.GROUPS) for (const v of P.CHOICES[g.key]) assert.ok(g.labels[String(v)], `${g.key}: ${v} has words`);
  const url = L.frameUrl({ ...P.DEFAULTS, home: 'list' }, L.SCENES.find(s => s.key === 'list'));
  assert.match(url, /^\/\?mock&lab=/);
  assert.ok(url.endsWith('#/chat'));
  assert.deepEqual(P.labFrom(url.slice(1, url.indexOf('#'))), { ...P.DEFAULTS, home: 'list', drawer: true });
  assert.ok(L.frameUrl(P.DEFAULTS, L.SCENES[0]).endsWith('#/chat/t_demo_fox'));
  assert.equal(L.diffCount(P.DEFAULTS, P.DEFAULTS), 0);
  assert.equal(L.diffCount(P.DEFAULTS, { ...P.DEFAULTS, dock: 'stacked', text: 15 }), 2);
  assert.ok(L.RELOAD.has('home') && L.SIZES.some(s => s.w > 600 && s.w < 760), 'a screen between the widths');
});
