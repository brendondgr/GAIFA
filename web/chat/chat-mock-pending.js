// The chat mock's Needs you (plan phone-access 3.2, `?mock`): `pending()` as the agent's /v1/pending, from the mock's
// own waiting chats (`t.pending`), and three chats that wait on you from the start: Bake sale poster (a question),
// Animate the fox (a generate card, one tap) and Tidy the Downloads folder (a delete card, opened to decide), with fixed
// ids (`t_demo_poster`, `t_demo_fox`, `t_demo_tidy`) so the /lab page's frames can open them.
// `watchPending` tells its listeners when the list changed. `k` is chat-mock.js's helpers.

import { oneTap, summaryOf } from './chat-pending-rules.js';

export function createPendingMocks({ threads, newThread, emit, now, rid, questions }) {
  const watchers = new Set();
  let last = null, timer = null;

  function rows() {
    const out = [];
    for (const t of threads.values()) {
      const s = t.thread.settings || {};
      if (!t.pending || t.thread.archived || s.dry_run || s.harness != null || s.spawn) continue;
      const ev = [...t.events].reverse().find(e => e.type === t.pending.kind && e.payload.id === t.pending.id);
      if (!ev) continue;
      const p = ev.payload, row = { thread: t.thread.id, title: t.thread.title, kind: t.pending.kind, id: p.id, approval_id: p.approval_id || null,
        decide_in: t.thread.id, tool: p.tool || null, risk: p.risk || null, summary: summaryOf({ kind: t.pending.kind, ...p }), created: ev.ts,
        scheduled: !!(s.unattended || s.task) };
      out.push({ ...row, one_tap: oneTap(row) });
    }
    return out.sort((a, b) => b.created - a.created);
  }
  const key = () => rows().map(r => r.decide_in + ':' + r.id).join(',');
  function look() {
    const k = key();
    if (k === last) return;
    last = k;
    const n = rows().length;
    watchers.forEach(f => { try { f({ type: 'pending', thread_id: null, seq: null, count: n }); } catch { /* a listener's own error */ } });
  }

  function waitOn(t, kind, id, extra = {}) { t.pending = { kind, id, ...extra }; t.thread.state = 'waiting'; }
  function named(id, title) {
    const t = newThread({ title });
    threads.delete(t.thread.id); t.thread.id = id; threads.set(id, t);
    return t;
  }

  return {
    seed() {
      const poster = named('t_demo_poster', 'Bake sale poster'), qid = rid('tc_'), q = questions.slice(0, 2);
      emit(poster, 'user', { text: 'Make a poster for Saturday’s bake sale' });
      emit(poster, 'assistant', { text: 'Happy to. Two quick choices first:', step: rid('s_'), model: 'skynet' });
      emit(poster, 'tool_call', { id: qid, name: 'ask_user', arguments: { questions: q }, step: rid('s_'), by: 'model' });
      emit(poster, 'question', { id: qid, questions: q });
      waitOn(poster, 'question', qid, { prompt: 'a poster for a bake sale on Saturday' });
      poster.thread.updated = now() - 240;

      const fox = named('t_demo_fox', 'Animate the fox'), cid = rid('tc_');
      const args = { prompt: 'the fox turns its head toward the camera, snow falling', seconds: 4, workflow: 'wan-i2v' };
      emit(fox, 'user', { text: 'Animate the fox picture: it turns its head' });
      emit(fox, 'assistant', { text: 'Here are the settings for a 4-second clip. Change anything, then **Run**.', step: rid('s_'), model: 'skynet' });
      emit(fox, 'tool_call', { id: cid, name: 'comfy_generate_video', arguments: args, step: rid('s_'), by: 'model' });
      emit(fox, 'approval', { id: cid, approval_id: rid('ap_'), tool: 'comfy_generate_video', arguments: args, ask_fields: ['workflow', 'seconds'],
        schema: { type: 'object', properties: { prompt: { type: 'string' }, seconds: { type: 'integer', minimum: 1, maximum: 10 }, workflow: { type: 'string', enum: ['wan-i2v', 'ltx-i2v'] } } },
        risk: 'generate', description: 'Make a short video from a picture.' });
      waitOn(fox, 'approval', cid);
      fox.thread.updated = now() - 900;

      const tidy = named('t_demo_tidy', 'Tidy the Downloads folder'), did = rid('tc_');
      const dargs = { path: '~/Downloads/old-installers', recursive: true };
      emit(tidy, 'user', { text: 'Clear out the old installers in Downloads' });
      emit(tidy, 'assistant', { text: 'I found 14 installers from last year (3.2 GB). I’ll delete the folder.', step: rid('s_'), model: 'skynet' });
      emit(tidy, 'tool_call', { id: did, name: 'workspace_delete', arguments: dargs, step: rid('s_'), by: 'model' });
      emit(tidy, 'approval', { id: did, approval_id: rid('ap_'), tool: 'workspace_delete', arguments: dargs, ask_fields: [],
        schema: { type: 'object', properties: { path: { type: 'string' }, recursive: { type: 'boolean' } } }, risk: 'destructive', description: 'Delete a file or folder.' });
      waitOn(tidy, 'approval', did);
      tidy.thread.updated = now() - 3000;
      last = key();
    },
    async pending() { const items = rows(); return { items, count: items.length }; },
    watchPending(on) {
      watchers.add(on);
      if (!timer) timer = setInterval(look, 700);
      return { close() { watchers.delete(on); if (!watchers.size) { clearInterval(timer); timer = null; } } };
    },
  };
}
