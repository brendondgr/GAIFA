// What this page shows, for the hub's desktop notifications (plan desktop-notifications 2.2): a chat open in a visible,
// focused GAIFA page on this machine doesn't notify. The shell starts it (`presence.start(api)`); the Chat page says
// which chats its panes hold (`presence.setChats(tids)`, [] when it closes). Reports on focus, blur, visibility changes,
// a change of chats, and every 30 s while visible (the hub forgets a page after 90 s). Written by us (web/PATCHES.md).

export function createPresence({ doc = globalThis.document, win = globalThis.window, every = 30000, id = null } = {}) {
  const client = id || 'p_' + Math.random().toString(36).slice(2, 12);
  let api = null, chats = [], last = '', timer = null;
  const state = () => ({ client, visible: doc ? doc.visibilityState === 'visible' : false,
    focused: doc && typeof doc.hasFocus === 'function' ? doc.hasFocus() : false, threads: chats.slice(0, 32) });
  const report = (force = false) => {
    if (!api?.desktopPresence) return null;
    const s = state(), key = JSON.stringify(s);
    if (!force && key === last) return null;
    last = key;
    return Promise.resolve(api.desktopPresence(s)).catch(() => { last = ''; });   // an older hub, or it's restarting
  };
  const on = () => report();
  return {
    client, state,
    setChats(tids) { chats = [...new Set((tids || []).filter(Boolean))]; return report(); },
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
