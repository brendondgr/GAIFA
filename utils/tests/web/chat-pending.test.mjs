// phone-access 3.2: Needs you: the one-tap rule, a row's line, rows under their chats, the count's words, the client's
// calls, and the mock's three waiting chats (deciding one takes it off the list; the listeners hear it).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const R = await import(pathToFileURL(path.join(root, 'web/chat/chat-pending-rules.js')).href);
const capi = await import(pathToFileURL(path.join(root, 'web/chat/chat-api.js')).href);
const cmock = await import(pathToFileURL(path.join(root, 'web/chat/chat-mock.js')).href);

test('one tap: Approve once only for read, write, generate and network', () => {
  for (const risk of ['read', 'write', 'generate', 'network']) assert.equal(R.oneTap({ kind: 'approval', risk }), true, risk);
  for (const risk of ['execute', 'destructive', 'change', null]) assert.equal(R.oneTap({ kind: 'approval', risk }), false, String(risk));
  assert.equal(R.oneTap({ kind: 'question', risk: 'read' }), false);
});

test('a row’s line, the same as the agent’s', () => {
  assert.equal(R.summaryOf({ kind: 'approval', tool: 'workspace_shell', arguments: { command: 'rm -rf build' } }), 'Wants to run workspace_shell: rm -rf build');
  assert.equal(R.summaryOf({ kind: 'approval', tool: 'web_fetch', arguments: {}, why: 'a new site' }), 'Wants to run web_fetch (a new site)');
  assert.equal(R.summaryOf({ kind: 'question', questions: [{ question: 'Which style?' }, { question: 'Which size?' }] }), 'Which style? (and 1 more)');
  assert.equal(R.summaryOf({ kind: 'approval', tool: 'x', arguments: { text: 'y'.repeat(500) } }).length, 200);
});

test('rows under their chats, newest chat first; the count; the time', () => {
  const g = R.byChat([{ thread: 'a', title: 'A', created: 10, id: '1' }, { thread: 'b', title: 'B', created: 30, id: '2' }, { thread: 'a', title: 'A', created: 40, id: '3' }]);
  assert.deepEqual(g.map(x => [x.thread, x.rows.map(r => r.id)]), [['a', ['1', '3']], ['b', ['2']]]);
  assert.equal(R.countLabel(0), 'Nothing waiting');
  assert.equal(R.countLabel(3), '3 waiting');
  assert.deepEqual([R.badgeOf(0), R.badgeOf(4), R.badgeOf(12)], [null, '4', '9+']);
  assert.deepEqual([R.ago(100, 130), R.ago(100, 400), R.ago(0, 7300), R.ago(0, 200000)], ['now', '5 min', '2 h', '2 d']);
});

test('the client asks the agent for the list and hears the event on its one watch connection', async () => {
  const seen = [];
  const live = capi.createLiveClient({ base: 'http://h', fetch: async url => { seen.push(url); return new Response('{"items": [], "count": 0}', { status: 200, headers: { 'content-type': 'application/json' } }); } });
  assert.deepEqual(await live.pending(), { items: [], count: 0 });
  assert.match(seen[0], /\/v1\/pending$/);
  const opened = [], es = [];
  class ES { constructor(u) { opened.push(u); es.push(this); } close() {} }
  const w = capi.sharedWatch(p => 'http://h' + p, ES);
  const heard = [];
  const calls = capi.pendingCalls(() => null, w);
  const sub = calls.watchPending(ev => heard.push(ev));
  es[0].onmessage({ data: JSON.stringify({ type: 'task', id: 'k' }) });
  es[0].onmessage({ data: JSON.stringify({ type: 'pending', count: 2 }) });
  assert.deepEqual(heard, [{ type: 'pending', count: 2 }]);
  assert.match(opened[0], /watch=projects,tasks,workflows,pending$/);
  sub.close();
});

test('the mock: three chats wait on you; deciding one takes it off', async () => {
  const m = cmock.createMockClient({}, { speed: 1000, history: false });
  const p = await m.pending();
  assert.equal(p.count, 3);
  assert.deepEqual(p.items.map(r => [r.thread, r.kind, r.one_tap]), [['t_demo_poster', 'question', false], ['t_demo_fox', 'approval', true], ['t_demo_tidy', 'approval', false]]);
  assert.equal(p.items[2].risk, 'destructive');
  const heard = [];
  const w = m.watchPending(ev => heard.push(ev));
  await m.approval('t_demo_fox', { approval_id: p.items[1].approval_id, approve: false });
  assert.deepEqual((await m.pending()).items.map(r => r.thread), ['t_demo_poster', 't_demo_tidy']);
  for (let i = 0; i < 40 && !heard.length; i++) await new Promise(r => setTimeout(r, 50));
  assert.equal(heard[0]?.count, 2);
  w.close();
});
