// Settings → General → Notifications (plan desktop-notifications 4.1): whether GAIFA can notify this computer and how
// (the desktop's notification server, the sound player), why not when it can't, Send a test and Show today's list now.
// `desktopSummary` is pure (settings-desktop.test.mjs). Written by us (web/PATCHES.md).

import { h, T } from '../chat/chat-ui.js';
import { label11 } from './rows.js';
import { presence } from '../desktop-presence.js';

const R = () => globalThis.React;

/** One line for the group: on or off, and what is on. */
export function desktopSummary(d) {
  const x = d?.desktop;
  if (!x) return 'Notifications on this computer';
  if (!x.enabled) return 'Off';
  const on = [x.chats && 'chats that need you', x.finished !== 'off' && (x.finished === 'all' ? 'every finished turn' : 'long turns'),
    x.mod_alerts && 'reminders', x.startup && 'the day at startup'].filter(Boolean);
  return on.length ? 'On: ' + on.join(', ') + (x.sound === 'off' ? ' · silent' : '') : 'On, but every kind is off';
}

/** The status in words: what sends them, or why nothing is sent. */
export function statusLine(st) {
  if (!st) return 'Checking…';
  if (st.off) return `Not sending: ${st.off}.`;
  if (!st.available) return `Can't reach the desktop: ${st.problem || 'no notification server'}.`;
  return `Sent to ${st.server || st.backend}` + (st.sound_player ? `, sound by ${st.sound_player}` : ', no sound player found') + '.';
}

/** The open-tab line (plan desktop-notifications 5.3): whether this tab shows the notes, so a click brings it forward. */
export function tabLine(permission) {
  if (permission === 'granted') return 'This tab shows them while it is open, so a click brings it to the front and goes to the chat or the calendar.';
  if (permission === 'denied') return 'This browser blocks GAIFA’s notifications: a click opens a new tab instead. Allow them in the site’s permissions (the icon left of the address).';
  if (permission === 'unsupported') return 'This browser can’t show them: a click opens a new tab.';
  return 'Let this tab show them, and a click brings this tab forward instead of opening a new one.';
}

const btn = { padding: '6px 12px', borderRadius: 7, border: '1px solid ' + T.bd, background: T.card, color: T.tx, fontSize: 12.5, cursor: 'pointer' };

export function DesktopCard({ ctx }) {
  const React = R(), api = ctx.api;
  const [st, setSt] = React.useState(null), [note, setNote] = React.useState(null), [busy, setBusy] = React.useState(false);
  const load = () => api.getDesktop?.().then(setSt, e => setNote(e.detail || String(e.message || e)));
  React.useEffect(() => { load(); }, [JSON.stringify(ctx.orig?.desktop || null)]);
  const run = async (fn, ok) => {
    setBusy(true); setNote(null);
    try { const r = await fn(); setNote(r.sent ? ok : `Not shown: ${r.why}.`); await load(); } catch (e) { setNote(e.detail || String(e.message || e)); }
    setBusy(false);
  };
  const [perm, setPerm] = React.useState(presence.permission());
  const allow = async () => { setPerm(await presence.allow()); load(); };
  const last = st?.startup?.ts ? new Date(st.startup.ts * 1000).toLocaleString() : null;
  return h('section', { 'aria-label': 'Desktop notifications', style: { background: T.card, border: '1px solid ' + T.bd, borderRadius: 10, padding: 16, display: 'flex', flexDirection: 'column', gap: 10 } },
    h('h2', { style: label11 }, 'This computer'),
    h('div', { style: { fontSize: 13, color: st && (st.off || !st.available) ? T.rd : T.tx } }, statusLine(st)),
    h('div', { style: { fontSize: 12, color: T.mut } }, 'The buttons use the saved settings. A test plays the sound; today’s list stays until you close it.'
      + (last ? ` The startup list last ran ${last}.` : '')),
    h('div', { style: { fontSize: 12.5, display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' } }, tabLine(perm),
      perm === 'default' ? h('button', { type: 'button', style: btn, onClick: allow }, 'Allow in this browser') : null),
    h('div', { style: { display: 'flex', gap: 8, flexWrap: 'wrap' } },
      h('button', { type: 'button', style: btn, disabled: busy, onClick: () => run(() => api.testDesktop(), 'Sent: look at the corner of your screen.') }, 'Send a test'),
      h('button', { type: 'button', style: btn, disabled: busy, onClick: () => run(() => api.showDesktopStartup(), 'Today’s list is on your screen until you close it.') }, 'Show today’s list now')),
    note ? h('div', { role: 'status', style: { fontSize: 12.5 } }, note) : null);
}

export const DESKTOP_BLOCKS = { DesktopCard };
