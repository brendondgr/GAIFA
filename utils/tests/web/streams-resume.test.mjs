// phone-access 2.3: back after the phone slept: the chat pool reopens at once from each chat's last seq, and nothing
// shows twice; the wake watcher fires only after the page was away.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const { createStreamPool } = await import(pathToFileURL(path.join(root, 'web/chat/chat-streams.js')).href);
const { createWake, registerServiceWorker } = await import(pathToFileURL(path.join(root, 'web/pwa.js')).href);

function fakeES() {
  const made = [];
  class ES {
    constructor(url) { this.url = url; this.closed = false; made.push(this); }
    close() { this.closed = true; }
    send(ev) { this.onmessage?.({ data: JSON.stringify(ev) }); }
  }
  return { ES, made, live: () => made.filter(e => !e.closed) };
}
const wait = ms => new Promise(r => setTimeout(r, ms));

test('wake reopens the shared stream from each chat’s last seq, without repeats', async () => {
  const es = fakeES(), got = [];
  const p = createStreamPool({ streamsUrl: spec => `/s?threads=${spec}`, single: () => { throw new Error('no single'); }, EventSource: es.ES, delay: 1 });
  p.stream('t_a', 0, { onEvent: e => got.push(e.seq) });
  await wait(10);
  es.live()[0].send({ thread_id: 't_a', seq: 1, type: 'user' });
  es.live()[0].send({ thread_id: 't_a', seq: 2, type: 'assistant' });
  p.wake();                                                          // the old connection may be dead: a new one now
  assert.equal(es.made.length, 2);
  assert.equal(es.live().length, 1);
  assert.equal(es.live()[0].url, '/s?threads=t_a:2');
  es.live()[0].send({ thread_id: 't_a', seq: 2, type: 'assistant' });   // replayed by the agent: skipped
  es.live()[0].send({ thread_id: 't_a', seq: 3, type: 'state' });
  assert.deepEqual(got, [1, 2, 3]);
});

test('wake with nothing open does nothing', () => {
  const es = fakeES();
  const p = createStreamPool({ streamsUrl: s => s, single: () => ({}), EventSource: es.ES, delay: 1 });
  p.wake();
  assert.equal(es.made.length, 0);
});

function fakePage() {
  const on = {}, doc = { hidden: false, addEventListener: (t, f) => { on[t] = f; } }, win = { addEventListener: (t, f) => { on[t] = f; } };
  return { doc, win, on };
}

test('the wake watcher fires after the page was away, and when the device is back online', () => {
  let t = 0;
  const page = fakePage(), seen = [];
  const w = createWake({ doc: page.doc, win: page.win, now: () => t, hiddenMs: 5000, minGapMs: 2000 });
  w.on(why => seen.push(why));
  page.doc.hidden = true; page.on.visibilitychange();
  t = 1000; page.doc.hidden = false; page.on.visibilitychange();       // a moment away: nothing
  assert.deepEqual(seen, []);
  page.doc.hidden = true; page.on.visibilitychange();
  t = 9000; page.doc.hidden = false; page.on.visibilitychange();       // eight seconds away
  assert.deepEqual(seen, ['visible']);
  t = 9500; page.on.online();                                          // too soon after: once is enough
  assert.deepEqual(seen, ['visible']);
  t = 20000; page.on.online();
  page.on.pageshow({ persisted: false });
  t = 30000; page.on.pageshow({ persisted: true });
  assert.deepEqual(seen, ['visible', 'online', 'pageshow']);
});

test('the service worker registers on HTTPS and on this machine only', async () => {
  const calls = [];
  const nav = { serviceWorker: { register: (u, o) => { calls.push([u, o.scope]); return Promise.resolve({ ok: 1 }); } } };
  assert.deepEqual(await registerServiceWorker(nav, { protocol: 'https:', hostname: 'box.tail1234.ts.net' }), { ok: 1 });
  assert.deepEqual(await registerServiceWorker(nav, { protocol: 'http:', hostname: '127.0.0.1' }), { ok: 1 });
  assert.equal(await registerServiceWorker(nav, { protocol: 'http:', hostname: '192.168.1.19' }), null);   // plain HTTP on the network
  assert.equal(await registerServiceWorker({}, { protocol: 'https:', hostname: 'x' }), null);
  assert.deepEqual(calls, [['/sw.js', '/'], ['/sw.js', '/']]);
});
