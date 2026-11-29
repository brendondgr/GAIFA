// web/desktop-presence.js and web/settings/blocks-desktop.js (plan desktop-notifications 2.2, 4.1): what a page tells
// the hub about itself, when; the Notifications group's words; its rows in the schema.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const P = await import(pathToFileURL(path.join(root, 'web/desktop-presence.js')).href);
const B = await import(pathToFileURL(path.join(root, 'web/settings/blocks-desktop.js')).href).catch(e => ({ skip: e }));
const S = await import(pathToFileURL(path.join(root, 'web/settings/schema.js')).href).catch(e => ({ skip: e }));

function fakeDom() {
  const ls = {};
  const target = () => ({ addEventListener: (k, f) => { (ls[k] ||= []).push(f); }, removeEventListener: (k, f) => { ls[k] = (ls[k] || []).filter(x => x !== f); } });
  const doc = { ...target(), visibilityState: 'visible', focused: true, hasFocus() { return this.focused; } };
  const win = target();
  return { doc, win, fire: k => (ls[k] || []).forEach(f => f()), ls };
}

test('reports on start, on focus changes and when the chats change; only what changed', async () => {
  const { doc, win, fire, ls } = fakeDom(), sent = [];
  const p = P.createPresence({ doc, win, every: 1e8, id: 'p_test' });
  await p.start({ desktopPresence: async s => { sent.push(s); return { counted: true }; } });
  assert.deepEqual(sent, [{ client: 'p_test', visible: true, focused: true, threads: [], can_notify: false }]);   // Node has no Notification
  await p.setChats(['t_1', null, 't_2', 't_1']);
  assert.deepEqual(sent.at(-1).threads, ['t_1', 't_2']);
  doc.focused = false; fire('blur');
  assert.equal(sent.at(-1).focused, false);
  fire('blur');                                             // nothing changed: nothing sent
  assert.equal(sent.length, 3);
  doc.visibilityState = 'hidden'; fire('visibilitychange');
  assert.equal(sent.at(-1).visible, false);
  p.stop();
  assert.equal((ls.blur || []).length + (ls.focus || []).length + (ls.visibilitychange || []).length, 0);
  await p.setChats([]);                                     // stopped: nothing sent
  assert.equal(sent.length, 4);
});

test('a hub that refuses is tried again next time', async () => {
  const { doc, win } = fakeDom(); let n = 0;
  const p = P.createPresence({ doc, win, every: 1e8 });
  await p.start({ desktopPresence: async () => { n++; throw new Error('404'); } });
  await p.setChats([]);                                     // the same state, but the last one failed
  assert.equal(n, 2);
  p.stop();
});

function FakeNote(title, opts) { FakeNote.made.push(this); Object.assign(this, { title, opts, closed: false }); }
FakeNote.made = []; FakeNote.permission = 'granted';
FakeNote.prototype.close = function () { this.closed = true; };
FakeNote.requestPermission = async () => { FakeNote.permission = 'granted'; return 'granted'; };

test('5.3: this tab shows its notes; a click brings it forward and goes to the route', async () => {
  const { doc, win } = fakeDom(), sent = [], events = [];
  win.location = { hash: '#/chat' }; win.focus = () => { win.focused = true; };
  const p = P.createPresence({ doc, win, every: 1e8, id: 'p_me', N: FakeNote });
  await p.start({ desktopPresence: async s => { sent.push(s); }, desktopNoteEvent: async (ref, b) => { events.push([ref, b]); } });
  assert.equal(sent[0].can_notify, true);
  assert.equal(p.show({ type: 'desktop_note', client: 'p_other', ref: 'r0' }), null);            // another tab's
  const n = await p.onEvent({ type: 'desktop_note', client: 'p_me', ref: 'r1', title: 'Your day', body: 'Today', route: '#/calendar', tag: 'startup', sticky: true, seconds: 0 });
  assert.deepEqual(events, [['r1', { event: 'shown' }]]);
  assert.equal(n.opts.requireInteraction, true); assert.equal(n.opts.silent, true); assert.equal(n.opts.tag, 'startup');
  n.onclick();
  assert.equal(win.focused, true); assert.equal(win.location.hash, '#/calendar'); assert.equal(n.closed, true);
  FakeNote.permission = 'default';
  assert.equal(p.show({ type: 'desktop_note', client: 'p_me', ref: 'r2' }), null);              // not allowed: the hub falls back
  assert.equal(await p.allow(), 'granted'); assert.equal(sent.at(-1).can_notify, true);
  p.stop();
});

test('the Notifications group: summary, status words, rows', { skip: (B.skip || S.skip) && 'needs the page modules' }, () => {
  const d = { enabled: true, chats: true, failed: true, finished: 'long', finished_after_s: 30, mod_alerts: true, startup: true, seconds: 10, sound: 'message-new-instant', when_watching: false };
  assert.equal(B.desktopSummary({ desktop: d }), 'On: chats that need you, long turns, reminders, the day at startup');
  assert.equal(B.desktopSummary({ desktop: { ...d, enabled: false } }), 'Off');
  assert.equal(B.desktopSummary({ desktop: { ...d, sound: 'off', finished: 'all', startup: false } }), 'On: chats that need you, every finished turn, reminders · silent');
  assert.equal(B.statusLine({ off: 'turned off in Settings' }), 'Not sending: turned off in Settings.');
  assert.equal(B.statusLine({ available: false, problem: 'no notification server' }), "Can't reach the desktop: no notification server.");
  assert.equal(B.statusLine({ available: true, server: 'Plasma 6.8.3', sound_player: 'pw-play' }), 'Sent to Plasma 6.8.3, sound by pw-play.');
  const secs = S.sections({ draft: { desktop: d } });
  const g = secs.find(s => s.id === 'general').groups.find(x => x.id === 'notifications');
  const keys = g.rows.map(r => r.key).filter(Boolean);
  assert.deepEqual(keys, ['desktop.enabled', 'desktop.chats', 'desktop.failed', 'desktop.finished', 'desktop.finished_after_s', 'desktop.mod_alerts',
    'desktop.startup', 'desktop.seconds', 'desktop.sound', 'desktop.when_watching']);
  const after = g.rows.find(r => r.key === 'desktop.finished_after_s');
  assert.equal(after.when(), true);
  const off = S.sections({ draft: { desktop: { ...d, enabled: false } } }).find(s => s.id === 'general').groups.find(x => x.id === 'notifications');
  assert.equal(off.rows.find(r => r.key === 'desktop.sound').when(), false);
  assert.equal(after.validate?.(9999), 'Between 0 and 3600 seconds');
  assert.match(B.tabLine('granted'), /brings it to the front/); assert.match(B.tabLine('denied'), /blocks/); assert.match(B.tabLine('default'), /Let this tab/);
});
