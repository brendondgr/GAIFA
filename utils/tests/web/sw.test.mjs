// web/sw.js (phone-access 2.2): the service worker caches only its offline page; API and stream requests and every
// other request go to the network untouched; a page load that fails shows the offline page; old caches are dropped.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import fs from 'node:fs';
import vm from 'node:vm';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const SRC = fs.readFileSync(path.join(root, 'web/sw.js'), 'utf8');

function load({ online = true } = {}) {
  const on = {}, store = new Map([['old-cache', new Map()]]), fetched = [];
  const caches = {
    open: async k => { if (!store.has(k)) store.set(k, new Map()); const c = store.get(k); return { add: async u => { c.set(u, `cached:${u}`); } }; },
    keys: async () => [...store.keys()],
    delete: async k => store.delete(k),
    match: async u => { for (const c of store.values()) if (c.has(u)) return c.get(u); return undefined; },
  };
  const self = { addEventListener: (t, f) => { on[t] = f; }, skipWaiting: () => { self.skipped = true; }, clients: { claim: () => { self.claimed = true; } } };
  const fetch = async req => { fetched.push(req.url); if (!online) throw new TypeError('offline'); return `net:${req.url}`; };
  vm.runInNewContext(SRC, { self, caches, fetch, Response: { error: () => 'error' }, console });
  const event = request => { const e = { request, waits: [], responded: null, waitUntil: p => e.waits.push(p), respondWith: p => { e.responded = p; } }; return e; };
  return { on, store, fetched, self, event };
}

test('install caches the offline page; activate drops old caches', async () => {
  const sw = load();
  const i = sw.event(null); sw.on.install(i); await Promise.all(i.waits);
  const a = sw.event(null); sw.on.activate(a); await Promise.all(a.waits);
  assert.deepEqual([...sw.store.keys()], ['gaifa-1']);
  assert.ok(sw.store.get('gaifa-1').has('/offline.html') && sw.self.skipped && sw.self.claimed);
});

test('API, streams and files are left to the browser', () => {
  const sw = load();
  for (const url of ['/api/events', '/api/s/agent/v1/streams?threads=t_a:3', '/api/outputs/o1/file', '/api.js']) {
    const e = sw.event({ url, mode: url.endsWith('.js') ? 'no-cors' : 'cors' });
    sw.on.fetch(e);
    assert.equal(e.responded, null, url);
  }
});

test('a page load goes to the network, and shows the offline page only when it fails', async () => {
  const up = load();
  const e = up.event({ url: '/', mode: 'navigate' }); up.on.fetch(e);
  assert.equal(await e.responded, 'net:/');
  const down = load({ online: false });
  const i = down.event(null); down.on.install(i); await Promise.all(i.waits);
  const f = down.event({ url: '/#/chat', mode: 'navigate' }); down.on.fetch(f);
  assert.equal(await f.responded, 'cached:/offline.html');
});
