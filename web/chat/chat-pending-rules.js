// The pure rules of Needs you (plan phone-access 3.2), shared by the page (chat-pending.js) and the mock: which cards one
// tap may decide, a row's line, the count's words, and the rows by when. The same rules as the agent's
// services/agent/agent/pending.py. Written by us (web/PATCHES.md).

/** Approve once is one tap only for these risks; Deny is always one tap (the plan's §2). */
export const ONE_TAP = new Set(['read', 'write', 'generate', 'network']);
const DETAIL = ['command', 'path', 'url', 'query', 'title', 'prompt', 'text', 'id'];

export const oneTap = row => row?.kind === 'approval' && ONE_TAP.has(row.risk);

const line = (s, n = 200) => { const t = String(s ?? '').replace(/\s+/g, ' ').trim(); return t.length <= n ? t : t.slice(0, n - 1).trimEnd() + '…'; };

/** One line for a card: what the tool would act on, or the first question. */
export function summaryOf(card) {
  if (card?.kind === 'question') {
    const qs = card.questions?.length ? card.questions : [{}];
    return line((qs[0].question || 'A question') + (qs.length > 1 ? ` (and ${qs.length - 1} more)` : ''));
  }
  const a = card?.arguments && typeof card.arguments === 'object' ? card.arguments : {};
  const k = DETAIL.find(x => a[x]);
  return line(`Wants to run ${card?.tool || 'a tool'}` + (k ? `: ${a[k]}` : card?.why ? ` (${card.why})` : ''));
}

/** "Nothing waiting", "1 waiting", "3 waiting". */
export const countLabel = n => (n > 0 ? `${n} waiting` : 'Nothing waiting');

/** The badge: nothing for 0, "9+" past nine. */
export const badgeOf = n => (n > 0 ? (n > 9 ? '9+' : String(n)) : null);

/** Rows grouped under the chat they're in (a chat with three cards shows once, its cards under it), newest chat first. */
export function byChat(rows) {
  const out = new Map();
  for (const r of rows || []) {
    const g = out.get(r.thread) || { thread: r.thread, title: r.title, scheduled: r.scheduled, created: 0, rows: [] };
    g.rows.push(r); g.created = Math.max(g.created, r.created || 0);
    out.set(r.thread, g);
  }
  return [...out.values()].sort((a, b) => b.created - a.created);
}

/** "now", "4 min", "2 h", "3 d" since `ts` (seconds). */
export function ago(ts, nowS = Date.now() / 1000) {
  const s = Math.max(0, nowS - (ts || 0));
  if (s < 60) return 'now';
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  if (s < 86400) return `${Math.floor(s / 3600)} h`;
  return `${Math.floor(s / 86400)} d`;
}

/** The risk's words on a row. */
export const RISK_WORDS = { read: 'reads', write: 'changes files', generate: 'makes something', network: 'uses the web', execute: 'runs code', destructive: 'deletes', change: 'changes things' };
