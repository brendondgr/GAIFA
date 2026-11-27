// Settings → General → Network → Your phone, from anywhere (plan phone-access 1.4): let your Tailscale network in,
// the address to open on the phone, and each check that keeps GAIFA reachable (the tailnet's switches, the
// certificate, the firewall, starting after a reboot, staying awake), with the command that fixes it. GAIFA runs
// none of them. Shown inside NetworkCard on this machine only. `tailscaleSummary` and `checkMark` are pure
// (settings-lan.test.mjs). Written by us (web/PATCHES.md).

import { h, T, MONO } from '../chat/chat-ui.js';
import { Toggle } from './rows.js';

const R = () => globalThis.React;

/** One line for where the tailnet stands. */
export function tailscaleSummary(r) {
  if (!r) return 'Reading Tailscale…';
  const t = r.tailnet || {};
  if (!t.up) return t.problem ? `Tailscale: ${t.problem}` : 'Tailscale isn’t running on this machine';
  if (!r.tailscale) return t.name ? `Off: this machine is ${t.name} on your tailnet` : 'Off';
  if (!r.on) return 'On: GAIFA isn’t listening on the network yet';
  const bad = (r.checks || []).filter(c => c.ok === false).length;
  return bad ? `On · ${bad} thing${bad === 1 ? '' : 's'} to fix` : 'On · reachable from anywhere on your tailnet';
}

/** ✓, ! or ? for a check. */
export const checkMark = ok => (ok === true ? '✓' : ok === false ? '!' : '?');

const btn = (o = {}) => ({ height: 28, padding: '0 10px', borderRadius: 6, border: '1px solid ' + T.bds, background: T.inset, color: T.tx, font: 'inherit', fontSize: 12.5, cursor: 'pointer', ...o });

export function TailscaleGroup({ ctx, st, onSaved, copy }) {
  const React = R(), api = ctx.api;
  const [r, setR] = React.useState(null), [busy, setBusy] = React.useState(false), [err, setErr] = React.useState(null);
  const load = () => api.getLanTailscale().then(setR, setErr);
  React.useEffect(() => { load(); }, [st?.enabled, st?.listening]);
  const act = async fn => {
    setBusy(true); setErr(null);
    try { setR(await fn()); onSaved?.(); } catch (e) { setErr(e); }
    setBusy(false);
  };
  const toggle = v => act(async () => {
    await api.saveLan({ tailscale: v });
    return v ? api.checkLanTailscale() : api.getLanTailscale();
  });
  const t = r?.tailnet || {};
  return h('div', { role: 'group', 'aria-label': 'Your phone, from anywhere', style: { display: 'flex', flexDirection: 'column', gap: 8, paddingTop: 10, borderTop: '1px solid ' + T.bd } },
    h('div', { style: { display: 'flex', alignItems: 'center', gap: 10 } },
      h('div', { style: { flex: 1 } },
        h('div', { style: { fontSize: 13, fontWeight: 600 } }, 'Your phone, from anywhere'),
        h('div', { style: { fontSize: 12.5, color: T.mut } }, tailscaleSummary(r))),
      h(Toggle, { on: !!r?.tailscale, label: 'Let your Tailscale network in', disabled: busy || !t.up || (!r?.tailscale && !st?.has_password),
        onChange: toggle })),
    h('div', { style: { fontSize: 12.5, color: T.mut } }, 'With Tailscale on this computer and on your phone, the phone reaches GAIFA on mobile data or any Wi-Fi, ',
      'by this machine’s tailnet name, and signs in with the same password. Nothing is opened to the internet. Turning it on opens GAIFA to your network too.'),
    err ? h('div', { role: 'alert', style: { fontSize: 13, color: T.rd } }, err.detail || String(err.message || err)) : null,
    r?.on && r.url ? h('div', { style: { display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' } },
      h('span', { style: { fontSize: 12.5, fontWeight: 600 } }, 'On the phone, open'),
      h('code', { style: { fontFamily: MONO, fontSize: 12, padding: '6px 8px', borderRadius: 6, background: T.inset, overflowWrap: 'anywhere', flex: '1 1 220px' } }, r.url),
      h('button', { type: 'button', style: btn(), onClick: () => copy(r.url) }, 'Copy')) : null,
    r && (r.tailscale || !t.up) ? h('ul', { 'aria-label': 'What keeps GAIFA reachable', style: { listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 6 } },
      ...(r.checks || []).map(c => h('li', { key: c.id, style: { display: 'flex', flexDirection: 'column', gap: 4, padding: '6px 10px', borderRadius: 7, background: T.inset } },
        h('div', { style: { display: 'flex', gap: 8, fontSize: 13 } },
          h('span', { 'aria-hidden': true, style: { width: 14, color: c.ok === false ? T.rd : c.ok ? T.gn || T.tx : T.mut, fontWeight: 700 } }, checkMark(c.ok)),
          h('span', { style: { flex: 1 } }, c.title, c.detail ? h('span', { style: { color: T.mut } }, ' · ' + c.detail) : null)),
        c.fix ? h('div', { style: { display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', paddingLeft: 22 } },
          h('code', { style: { fontFamily: MONO, fontSize: 12, overflowWrap: 'anywhere', flex: '1 1 220px' } }, c.fix),
          h('button', { type: 'button', style: btn(), onClick: () => copy(c.fix) }, 'Copy')) : null))) : null,
    r?.tailscale ? h('button', { type: 'button', disabled: busy, style: btn({ alignSelf: 'flex-start' }), onClick: () => act(() => api.checkLanTailscale()) },
      busy ? 'Checking…' : 'Check again') : null,
    h('div', { style: { fontSize: 12.5, color: T.mut } }, 'How Chat looks on your phone: ',   // phone-access 3.1
      h('a', { href: '/lab', target: '_blank', rel: 'noopener', style: { color: T.acc } }, 'the phone layout lab'), '.'));
}
