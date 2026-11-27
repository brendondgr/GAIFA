// The phone layout lab (plan phone-access 3.1), at /lab: each `[ui.phone]` choice with what it means, and Chat drawn in
// phone-sized frames as you choose. The frames run the scripted demo (`?mock`: no real chats, nothing reaches the agent)
// and take the unsaved choices through `?lab=` and `gaifa:lab` messages (phone-prefs.js). Save writes `[ui.phone]` to
// config.toml (`PUT /api/settings` with its base, so another page's change to other keys stays). `diffCount` and
// `frameUrl` are pure (lab.test.mjs). Written by us (web/PATCHES.md).

import { CHOICES, DEFAULTS, phonePrefs } from './phone-prefs.js';

/** What the lab shows for each choice, in the order it shows them. */
export const GROUPS = [
  { key: 'home', title: 'Chat opens on', help: 'The last chat, with the list a tap or a swipe away; or the list of chats, with a chat opening over it and Back returning.',
    labels: { chat: 'The last chat', list: 'The chat list' } },
  { key: 'swipe', title: 'Swipe from the left edge', help: 'Opens the chat list. Android’s back gesture also starts at the edge: turn it off if the two get in each other’s way.',
    labels: { true: 'Opens the list', false: 'Off' } },
  { key: 'needs_you', title: 'Needs you', help: 'Every approval and question waiting on you, across chats: a row in the chat list, a bell in the chat’s header, or both.',
    labels: { sidebar: 'Row in the list', header: 'Bell in the header', both: 'Both' } },
  { key: 'one_tap', title: 'Decide from Needs you', help: 'Approve once and Deny right on the list, for cards that only read, change files, make something or use the web. Others always open the chat.',
    labels: { true: 'Buttons on the rows', false: 'Always open the chat' } },
  { key: 'dock', title: 'A waiting card’s buttons', help: 'Side by side, or one per line across the whole width (easier with a thumb).',
    labels: { row: 'Side by side', stacked: 'One per line' } },
  { key: 'buttons', title: 'Button height', help: 'The height of a waiting card’s buttons and options. 48 px is Android’s own size for a tap.',
    labels: { 44: '44 px', 48: '48 px', 56: '56 px' } },
  { key: 'menus', title: 'Menus', help: 'The model menu, the mode picker and Chat’s other menus: a sheet that slides up from the bottom, or a small menu by its button.',
    labels: { sheet: 'Sheet from the bottom', dropdown: 'Dropdown' } },
  { key: 'text', title: 'Text size', help: 'The size of messages on a phone. The box you type in stays at 16 px so Android doesn’t zoom in on it.',
    labels: { 15: '15 px', 16: '16 px', 17: '17 px' } },
  { key: 'width', title: 'Phone layout below', help: 'Chat switches to this layout when its window is narrower than this. 760 also covers a foldable opened flat (try the Foldable screen).',
    labels: { 600: '600 px', 700: '700 px', 760: '760 px' } },
];

/** Choices a page reads only as it opens (where Chat starts): the frames load again for them. */
export const RELOAD = new Set(['home']);

export const SIZES = [
  { key: 'small', label: 'Small', w: 360, h: 780 },
  { key: 'phone', label: 'Phone', w: 390, h: 844 },
  { key: 'large', label: 'Large', w: 412, h: 915 },
  { key: 'fold', label: 'Foldable', w: 673, h: 841 },
];
export const SCENES = [
  { key: 'chat', title: 'A chat with a card waiting', hash: '#/chat/t_demo_fox' },
  { key: 'list', title: 'The chat list', hash: '#/chat', drawer: true },
  { key: 'pending', title: 'Needs you', hash: '#/chat/pending' },
];

/** How many choices differ between two sets. */
export const diffCount = (a, b) => Object.keys(CHOICES).filter(k => a[k] !== b[k]).length;

/** A frame's address: the demo, with the lab's choices and the scene's start. */
export function frameUrl(prefs, scene) {
  const lab = { ...prefs, ...(scene.drawer ? { drawer: true } : {}) };
  return `/?mock&lab=${encodeURIComponent(JSON.stringify(lab))}${scene.hash}`;
}

const $ = id => document.getElementById(id);
const el = (tag, attrs = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'on') for (const [ev, f] of Object.entries(v)) n.addEventListener(ev, f);
    else if (v != null && v !== false) n.setAttribute(k, v === true ? '' : v);
  }
  for (const c of kids.flat()) if (c != null) n.append(c);
  return n;
};

function start() {
  let saved = { ...DEFAULTS }, cur = { ...DEFAULTS }, size = SIZES[1], saving = false;
  const frames = [];

  const status = () => {
    const n = diffCount(cur, saved), s = $('status');
    s.textContent = saving ? 'Saving…' : n ? `${n} change${n === 1 ? '' : 's'} not saved` : 'Saved in config.toml';
    s.classList.toggle('changed', n > 0);
    $('save').disabled = saving || !n; $('undo').disabled = saving || !n;
    $('defaults').disabled = saving || !diffCount(cur, DEFAULTS);
  };
  const tell = () => frames.forEach(f => f.contentWindow?.postMessage({ type: 'gaifa:lab', prefs: { ...cur, ...(f.dataset.drawer ? { drawer: true } : {}) } }, location.origin));

  function drawChoices() {
    const box = $('choices'); box.replaceChildren();
    for (const g of GROUPS) {
      const id = 'g-' + g.key;
      box.append(el('div', { class: 'group' + (cur[g.key] !== saved[g.key] ? ' changed' : '') },
        el('div', { class: 'head', id }, el('span', { class: 'dot', 'aria-hidden': 'true' }), g.title),
        el('p', {}, g.help),
        el('div', { class: 'seg', role: 'radiogroup', 'aria-labelledby': id },
          CHOICES[g.key].map(v => el('button', { type: 'button', role: 'radio', 'aria-checked': String(cur[g.key] === v),
            on: { click: () => { cur = { ...cur, [g.key]: v }; drawChoices(); status(); if (RELOAD.has(g.key)) drawFrames(); else tell(); } } },
            g.labels[String(v)] || String(v), v === DEFAULTS[g.key] ? el('span', { class: 'def' }, 'default') : null)))));
    }
  }

  function drawSizes() {
    const box = $('sizes'); box.replaceChildren();
    for (const s of SIZES) {
      box.append(el('button', { type: 'button', role: 'radio', 'aria-checked': String(s === size), title: `${s.w} × ${s.h}`,
        on: { click: () => { size = s; drawSizes(); drawFrames(); } } }, `${s.label} · ${s.w}`));
    }
  }

  function drawFrames() {
    const box = $('frames'); box.replaceChildren(); frames.length = 0;
    const avail = Math.max(320, box.clientWidth - 32 - 20), gap = 20, pad = 18;   // 20: room for the scrollbar that may come
    const n = SCENES.length, scale = Math.max(0.42, Math.min(1, (avail - gap * (n - 1) - pad * n) / (n * size.w)));
    for (const sc of SCENES) {
      const f = el('iframe', { src: frameUrl(cur, sc), title: `${sc.title}, at ${size.w} × ${size.h}`, width: size.w, height: size.h, loading: 'lazy',
        style: `width:${size.w}px;height:${size.h}px;transform:scale(${scale})` });
      if (sc.drawer) f.dataset.drawer = '1';
      f.addEventListener('load', () => tell());
      frames.push(f);
      box.append(el('figure', {},
        el('div', { class: 'phone' }, el('div', { class: 'clip', style: `width:${Math.round(size.w * scale)}px;height:${Math.round(size.h * scale)}px` }, f)),
        el('figcaption', {}, el('b', {}, sc.title), ' · ', el('a', { href: frameUrl(cur, sc), target: '_blank', rel: 'noopener' }, 'open alone'))));
    }
  }

  async function save() {
    saving = true; status();
    try {
      const r = await fetch('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ui: { phone: cur }, base: { ui: { phone: saved } } }) });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body?.detail?.detail || body?.detail || `The hub answered ${r.status}`);
      saved = phonePrefs(body?.settings?.ui?.phone || cur);
      cur = { ...saved };
    } catch (e) {
      saving = false; status();
      $('status').textContent = `Not saved: ${e.message || e}`; $('status').classList.add('changed');
      return;
    }
    saving = false; drawChoices(); status();
  }

  $('save').addEventListener('click', save);
  $('undo').addEventListener('click', () => { cur = { ...saved }; drawChoices(); status(); drawFrames(); });
  $('defaults').addEventListener('click', () => { cur = { ...DEFAULTS }; drawChoices(); status(); drawFrames(); });
  $('reload').addEventListener('click', drawFrames);
  let rz = null;
  window.addEventListener('resize', () => { clearTimeout(rz); rz = setTimeout(drawFrames, 150); });

  fetch('/api/settings').then(r => (r.ok ? r.json() : Promise.reject(new Error(String(r.status))))).then(st => {
    saved = phonePrefs(st?.ui?.phone); cur = { ...saved };
    if (st?.ui?.theme === 'light' || st?.ui?.theme === 'dark') document.documentElement.dataset.theme = st.ui.theme;
    return true;
  }, () => false).then(ok => {
    drawChoices(); drawSizes(); drawFrames(); status();
    if (!ok) $('status').textContent = 'Couldn’t read the saved choices: showing the defaults';
  });
}

if (typeof document !== 'undefined' && document.getElementById('choices')) start();
