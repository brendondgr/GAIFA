// Chat on a phone (plan phone-access 3.1): the layout's choices, kept in config.toml's `[ui.phone]` (ui-prefs.js) and
// chosen on the /lab page (web/lab.html). Inside the lab's phone frames the page also takes the lab's unsaved choices:
// `?lab=<json>` at load and `{type: 'gaifa:lab', prefs}` messages from the lab (same origin only) after that, so a
// choice shows at once without saving. `phonePrefs` and `labFrom` are pure (phone-prefs.test.mjs). Written by us
// (web/PATCHES.md).

import { useUiPref } from './ui-prefs.js';

/** Each choice and what it may be; the first is not always the default (DEFAULTS, the same as utils/config.py). */
export const CHOICES = {
  width: [600, 700, 760],
  home: ['chat', 'list'],
  swipe: [true, false],
  menus: ['sheet', 'dropdown'],
  buttons: [44, 48, 56],
  dock: ['row', 'stacked'],
  needs_you: ['sidebar', 'header', 'both'],
  one_tap: [true, false],
  text: [15, 16, 17],
};
export const DEFAULTS = { width: 760, home: 'list', swipe: true, menus: 'dropdown', buttons: 44, dock: 'stacked', needs_you: 'both', one_tap: true, text: 16 };   // the user's picks on /lab, 2026-12-03

/** The choices in force: `over` (the lab's) over `saved` (config.toml's) over DEFAULTS; anything not allowed is dropped. */
export function phonePrefs(saved, over) {
  const out = { ...DEFAULTS };
  for (const src of [saved, over]) {
    if (!src || typeof src !== 'object') continue;
    for (const [k, ok] of Object.entries(CHOICES)) if (ok.includes(src[k])) out[k] = src[k];
  }
  return out;
}

/** The lab's choices from a page address's query (`?lab=<json>`), else null. */
export function labFrom(search) {
  try {
    const raw = new URLSearchParams(search || '').get('lab');
    if (!raw) return null;
    const v = JSON.parse(raw);
    return v && typeof v === 'object' ? v : null;
  } catch { return null; }
}

/** Whether Chat takes its phone layout at this width. */
export const isPhone = (width, p) => width > 0 && width < (p?.width || DEFAULTS.width);

let over = typeof location !== 'undefined' ? labFrom(location.search) : null;
const subs = new Set();
if (typeof window !== 'undefined' && over && window.parent !== window) {
  window.addEventListener('message', e => {
    if (e.origin !== location.origin || e.data?.type !== 'gaifa:lab' || !e.data.prefs) return;
    over = e.data.prefs;
    subs.forEach(f => { try { f(over); } catch { /* a listener */ } });
  });
}
/** The lab's choices in force on this page (null outside the lab). */
export const labOverride = () => over;
/** Called with the lab's new choices; returns the unsubscribe. */
export function onLab(f) { subs.add(f); return () => subs.delete(f); }

/** The phone choices for a component, redrawn when config.toml or the lab changes them. */
export function usePhonePrefs() {
  const React = globalThis.React, [, setN] = React.useState(0);
  const [saved] = useUiPref('phone', null);
  React.useEffect(() => onLab(() => setN(n => n + 1)), []);
  return phonePrefs(saved, over);
}
