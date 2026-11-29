// What this page shows, for the hub's desktop notifications (plan desktop-notifications 2.2, 5.3): a chat open in a
// visible, focused GAIFA page on this machine doesn't notify. The shell starts it (`presence.start(api)`) and hands it
// `desktop_note` events (`presence.onEvent(ev)`); the Chat page says which chats its panes hold (`presence.setChats(tids)`,
// [] when it closes). Reports on focus, blur, visibility changes, a change of chats, and every 30 s while visible (the
// hub forgets a page after 90 s).
//
// When the browser lets this tab show notifications (`can_notify`), the hub sends notes through it: the tab shows the
// note itself, so a click on it brings this tab forward (a browser lets a tab come to the front only from its own
// notification) and the tab goes to the note's route (#/calendar, #/chat/<id>). The hub plays the sound, so the
// browser's is off. `allow()` asks the browser (it must come from a click). Written by us (web/PATCHES.md).

export function createPresence({ doc = globalThis.document, win = globalThis.window, every = 30000, id = null, N = globalThis.Notification } = {}) {
  const client = id || 'p_' + Math.random().toString(36).slice(2, 12);
  let api = null, chats = [], last = '', timer = null;
  const permission = () => (N ? N.permission : 'unsupported');
  const state = () => ({ client, visible: doc ? doc.visibilityState === 'visible' : false,
    focused: doc && typeof doc.hasFocus === 'function' ? doc.hasFocus() : false, threads: chats.slice(0, 32), can_notify: permission() === 'granted' });
  const report = (force = false) => {
    if (!api?.desktopPresence) return null;
    const s = state(), key = JSON.stringify(s);
    if (!force && key === last) return null;
    last = key;
    return Promise.resolve(api.desktopPresence(s)).catch(() => { last = ''; });   // an older hub, or it's restarting
  };
  const on = () => report();
  /** Shows a `desktop_note` meant for this tab; a click brings the tab forward and goes to its route. */
  const show = ev => {
    if (!ev || ev.type !== 'desktop_note' || ev.client !== client || permission() !== 'granted') return null;
    const n = new N(ev.title, { body: ev.body || '', icon: 'favicon.svg', tag: ev.tag || ev.ref, requireInteraction: !!ev.sticky, silent: true });
    n.onclick = () => {
      try { win?.focus(); } catch { /* the browser decides */ }
      if (ev.route && win?.location) win.location.hash = ev.route;
      n.close();
    };
    if (!ev.sticky && ev.seconds > 0) setTimeout(() => n.close(), ev.seconds * 1000);
    return Promise.resolve(api?.desktopNoteEvent?.(ev.ref, { event: 'shown' })).catch(() => {}).then(() => n);
  };
  return {
    client, state, permission, show,
    onEvent: show,
    setChats(tids) { chats = [...new Set((tids || []).filter(Boolean))]; return report(); },
    /** Asks the browser to let this tab show notifications (call it from a click); reports the answer. */
    async allow() {
      if (!N?.requestPermission) return 'unsupported';
      const p = await N.requestPermission();
      await report(true);
      return p;
    },
    start(a) {
      api = a;
      if (win) { win.addEventListener('focus', on); win.addEventListener('blur', on); }
      if (doc) doc.addEventListener('visibilitychange', on);
      timer = setInterval(() => { if (doc?.visibilityState === 'visible') report(true); }, every);
      return report(true);
    },
    stop() {
      if (win) { win.removeEventListener('focus', on); win.removeEventListener('blur', on); }
      if (doc) doc.removeEventListener('visibilitychange', on);
      clearInterval(timer); api = null;
    },
  };
}

export const presence = createPresence();
