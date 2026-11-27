// Settings → General → Network → Add a phone (plan phone-access 2.4): a one-time link that signs a phone in without
// typing the password, good for 5 minutes, once. Shown as a QR code when the vendored encoder is there
// (web/vendor/qrcode.js, `qrSvg(text)`), and always as the link with Copy. This machine only. `pairLeft` is pure
// (settings-lan.test.mjs). Written by us (web/PATCHES.md).

import { h, T, MONO } from '../chat/chat-ui.js';

const R = () => globalThis.React;

/** "4:12 left", or null once it has run out. */
export function pairLeft(expires, nowS = Date.now() / 1000) {
  const s = Math.floor((expires || 0) - nowS);
  if (s <= 0) return null;
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')} left`;
}

let qr = null;
const loadQr = () => (qr = qr || import(new URL('../vendor/qrcode.js', import.meta.url).href).then(m => m.qrSvg || null, () => null));

const btn = (o = {}) => ({ height: 28, padding: '0 10px', borderRadius: 6, border: '1px solid ' + T.bds, background: T.inset, color: T.tx, font: 'inherit', fontSize: 12.5, cursor: 'pointer', ...o });

export function PairPhone({ ctx, st, copy }) {
  const React = R(), api = ctx.api;
  const [code, setCode] = React.useState(null), [svg, setSvg] = React.useState(null), [err, setErr] = React.useState(null), [, tick] = React.useState(0);
  React.useEffect(() => {
    if (!code) return undefined;
    const t = setInterval(() => tick(n => n + 1), 1000);
    return () => clearInterval(t);
  }, [code]);
  const make = async () => {
    setErr(null); setSvg(null);
    try {
      const c = await api.lanPairCode();
      setCode(c);
      const enc = await loadQr();
      if (enc) setSvg(enc(c.url));
    } catch (e) { setErr(e); }
  };
  const left = code ? pairLeft(code.expires) : null;
  if (!st?.enabled || !st?.listening || !st?.has_password) return null;
  return h('div', { role: 'group', 'aria-label': 'Add a phone', style: { display: 'flex', flexDirection: 'column', gap: 8 } },
    h('div', { style: { display: 'flex', alignItems: 'center', gap: 10 } },
      h('div', { style: { flex: 1 } },
        h('div', { style: { fontSize: 12.5, fontWeight: 600 } }, 'Add a phone'),
        h('div', { style: { fontSize: 12.5, color: T.mut } }, 'A one-time link that signs a phone in without typing the password: good for 5 minutes, once.')),
      h('button', { type: 'button', style: btn(), onClick: make }, code && left ? 'New link' : 'Add a phone')),
    err ? h('div', { role: 'alert', style: { fontSize: 13, color: T.rd } }, err.detail || String(err.message || err)) : null,
    code && left ? h('div', { style: { display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap', padding: 10, borderRadius: 8, background: T.inset } },
      svg ? h('div', { role: 'img', 'aria-label': 'QR code of the pairing link', style: { flex: '0 0 168px', width: 168, height: 168, boxSizing: 'border-box', background: '#fff', padding: 8, borderRadius: 6 },
        dangerouslySetInnerHTML: { __html: svg } }) : null,
      h('div', { style: { display: 'flex', flexDirection: 'column', gap: 6, flex: '1 1 220px', minWidth: 0 } },
        h('div', { style: { fontSize: 12.5 } }, svg ? 'Scan it with the phone’s camera, or open this link on it:' : 'Open this link on the phone:'),
        h('code', { style: { fontFamily: MONO, fontSize: 12, overflowWrap: 'anywhere' } }, code.url),
        h('div', { style: { display: 'flex', gap: 8, alignItems: 'center' } },
          h('button', { type: 'button', style: btn(), onClick: () => copy(code.url) }, 'Copy'),
          h('span', { style: { fontSize: 12, color: T.mut } }, left)))) : code ? h('div', { style: { fontSize: 12.5, color: T.mut } }, 'That link ran out. Make a new one.') : null);
}
