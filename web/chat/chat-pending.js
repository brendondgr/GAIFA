// Needs you (plan phone-access 3.2): everything waiting on you across chats, from the agent's /v1/pending. The page
// (`#/chat/pending`) lists the cards under their chats, newest first; a row opens its chat (the card is docked there),
// and Approve once and Deny sit on rows one tap may decide (chat-pending-rules.js; Approve once only for read, write,
// generate and network, never a remembered grant). The sidebar's Needs you row and the header's bell show the count.
// `usePending` loads the list once for the page and follows the `pending` event. Written by us (web/PATCHES.md).

import { h, T, Icon, Btn, Badge, useWidth } from './chat-ui.js';
import { byChat, badgeOf, countLabel, oneTap, ago, RISK_WORDS } from './chat-pending-rules.js';

const R = () => globalThis.React;
const enc = encodeURIComponent;
export const BELL = 'M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 20a2 2 0 0 0 4 0';

/** {rows, count, reload}: the list, loaded once and again on each `pending` event (and when the page comes back). */
export function usePending(c) {
  const React = R(), [rows, setRows] = React.useState(null);
  const load = React.useCallback(() => (c.pending ? c.pending().then(r => setRows(r.items || []), () => setRows(x => x || [])) : Promise.resolve()), [c]);
  React.useEffect(() => {
    if (!c.pending) return undefined;
    load();
    const w = c.watchPending?.(() => load());
    const vis = () => { if (document.visibilityState === 'visible') load(); };
    document.addEventListener('visibilitychange', vis);
    return () => { w?.close(); document.removeEventListener('visibilitychange', vis); };
  }, [c]);
  return { rows, count: rows ? rows.length : 0, reload: load };
}

const countBadge = (n, o = {}) => {
  const b = badgeOf(n);
  return b ? h('span', { 'aria-hidden': true, style: { minWidth: 18, height: 18, padding: '0 5px', borderRadius: 99, background: T.acc, color: '#1A1200', fontSize: 11, fontWeight: 700,
    display: 'inline-grid', placeItems: 'center', lineHeight: 1, ...o } }, b) : null;
};

/** The sidebar's row, under New chat. */
export function NeedsYouEntry({ count, active = false, onGo = () => {} }) {
  return h('div', { style: { padding: '0 10px 4px 8px', marginTop: -4 } },
    h('a', { href: '#/chat/pending', onClick: () => onGo(), 'aria-current': active ? 'page' : undefined, className: 'aichat-newbar',
      'aria-label': count ? `Needs you, ${count} waiting` : 'Needs you',
      style: { display: 'flex', alignItems: 'center', gap: 9, height: 28, padding: '0 6px', borderRadius: 7, color: T.tx, fontSize: 13, textDecoration: 'none',
        background: active ? T.hov : 'transparent' } },
      h('span', { style: { width: 20, height: 20, display: 'grid', placeItems: 'center', color: count ? T.acc : T.mut, flex: 'none' } }, h(Icon, { d: BELL, size: 14 })),
      h('span', { style: { flex: 1 } }, 'Needs you'), countBadge(count)));
}

/** The header's bell (on a phone), with the count. */
export function NeedsYouBell({ count, onGo = () => {} }) {
  return h('a', { href: '#/chat/pending', onClick: () => onGo(), title: countLabel(count), 'aria-label': count ? `Needs you, ${count} waiting` : 'Needs you',
    style: { position: 'relative', width: 34, height: 34, display: 'grid', placeItems: 'center', borderRadius: 8, color: count ? T.acc : T.mut, flex: 'none', textDecoration: 'none' } },
    h(Icon, { d: BELL, size: 17 }), count ? countBadge(count, { position: 'absolute', top: 1, right: 0, minWidth: 16, height: 16, fontSize: 10 }) : null);
}

function Row({ r, buttons, busy, onDecide }) {
  const tap = buttons && oneTap(r), deny = buttons && r.kind === 'approval';
  const big = { minHeight: 'var(--tap, 36px)', padding: '0 14px', fontSize: 13 };
  return h('div', { role: 'listitem', style: { display: 'flex', flexDirection: 'column', gap: 8, padding: '10px 12px', borderTop: '1px solid ' + T.bd } },
    h('a', { href: '#/chat/' + enc(r.thread), style: { display: 'flex', gap: 10, alignItems: 'flex-start', color: T.tx, textDecoration: 'none', minWidth: 0 } },
      h('span', { style: { width: 26, height: 26, borderRadius: 7, display: 'grid', placeItems: 'center', flex: 'none', background: r.kind === 'question' ? T.tpu : r.one_tap ? T.tacc : T.trd,
        color: r.kind === 'question' ? T.pu : r.one_tap ? T.acc : T.rd } }, h(Icon, { d: r.kind === 'question' ? 'chat' : r.one_tap ? 'tool' : 'shield', size: 14 })),
      h('span', { style: { flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 3 } },
        h('span', { style: { fontSize: 13.5, overflowWrap: 'anywhere' } }, r.summary),
        h('span', { style: { fontSize: 11.5, color: T.mut, display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' } },
          r.kind === 'question' ? 'A question' : RISK_WORDS[r.risk] || r.risk || 'Approval',
          r.label ? h('span', null, `· from the sub-agent ${r.label}`) : null,
          h('span', null, '· ' + ago(r.created))))),
    tap || deny ? h('div', { style: { display: 'flex', gap: 8, flexWrap: 'wrap', paddingLeft: 36 } },
      tap ? h(Btn, { kind: 'pri', sm: true, icon: 'check', label: 'Approve once', disabled: busy, onClick: () => onDecide(r, true), style: big }) : null,
      deny ? h(Btn, { sm: true, icon: 'x', label: 'Deny', disabled: busy, onClick: () => onDecide(r, false), style: big }) : null,
      !tap ? h('a', { href: '#/chat/' + enc(r.thread), style: { alignSelf: 'center', fontSize: 12.5, color: T.mut } }, 'Open to approve') : null) : null);
}

/** `#/chat/pending`: the cards under their chats. `buttons`: show Approve once and Deny (`[ui.phone] one_tap`). */
export function PendingPage({ shared, pending, buttons = true }) {
  const React = R(), { c, toast } = shared, [busy, setBusy] = React.useState({});
  const [ref, width] = useWidth(900), narrow = width < 640;
  const rows = pending.rows, groups = byChat(rows || []);
  const decide = async (r, approve) => {
    setBusy(b => ({ ...b, [r.id]: true }));
    try {
      await c.approval(r.decide_in, { approval_id: r.approval_id, approve, remember: 'once', ...(approve ? {} : { reason: 'Denied from Needs you' }) });
      toast(approve ? 'Approved once' : 'Denied', 'success');
    } catch (e) { toast(e?.detail || String(e?.message || e), 'error'); }
    setBusy(b => { const n = { ...b }; delete n[r.id]; return n; });
    pending.reload();
  };
  return h('div', { ref, style: { flex: 1, minWidth: 0, minHeight: 0, overflowY: 'auto', background: T.bg } },
    h('div', { style: { maxWidth: 760, margin: '0 auto', padding: narrow ? '12px 12px 28px' : '28px 28px 40px', display: 'flex', flexDirection: 'column', gap: 14 } },
      h('div', { style: { display: 'flex', alignItems: 'center', gap: 10 } },
        shared.onMenu ? h(Btn, { kind: 'ghost', sm: true, icon: 'menu', title: 'Chats', onClick: shared.onMenu }) : null,
        h('h1', { style: { margin: 0, fontSize: 22, fontWeight: 600, letterSpacing: '-.01em', flex: 1 } }, 'Needs you'),
        rows ? h('span', { style: { fontSize: 12.5, color: T.mut } }, countLabel(rows.length)) : null),
      rows == null ? h('div', { style: { color: T.mut, padding: 20 } }, 'Loading…') :
      !rows.length ? h('div', { style: { display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 10, padding: '56px 0', color: T.mut, textAlign: 'center' } },
        h('span', { style: { width: 44, height: 44, borderRadius: 99, display: 'grid', placeItems: 'center', background: T.tgr, color: T.gr } }, h(Icon, { d: 'check', size: 22 })),
        h('span', { style: { fontSize: 14, color: T.tx } }, 'Nothing is waiting on you.'),
        h('span', { style: { fontSize: 12.5 } }, 'Approvals and questions from every chat show up here.')) :
      h('div', { style: { display: 'flex', flexDirection: 'column', gap: 10 } },
        groups.map(g => h('section', { key: g.thread, 'aria-label': g.title || 'A chat', style: { border: '1px solid ' + T.bd, borderRadius: 10, background: T.card, overflow: 'hidden' } },
          h('a', { href: '#/chat/' + enc(g.thread), style: { display: 'flex', alignItems: 'center', gap: 8, padding: '10px 12px', color: T.tx, textDecoration: 'none' } },
            h('span', { style: { flex: 1, minWidth: 0, fontWeight: 600, fontSize: 14, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } }, g.title || 'New chat'),
            g.scheduled ? h(Badge, { tone: 'cyan' }, 'Scheduled') : null,
            h('span', { style: { color: T.mut, display: 'flex' } }, h(Icon, { d: 'chevR', size: 14 }))),
          h('div', { role: 'list' }, g.rows.map(r => h(Row, { key: r.decide_in + r.id, r, buttons, busy: !!busy[r.id], onDecide: decide }))))))));
}
