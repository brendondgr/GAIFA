// GAIFA as an app on the phone (plan phone-access 2.2–2.3): the service worker's registration, and `wake`, which
// tells the page it came back after the phone put it away (the screen locked, another app in front, the network
// changed), so its streams reconnect at once and catch up instead of waiting for a retry timer. Android closes a
// background page's connections without always firing their error. Nothing runs at import: `wake` starts listening
// on its first `on()`. Tested in utils/tests/web/pwa.test.mjs. Written by us (web/PATCHES.md).

const LOCAL = new Set(['localhost', '127.0.0.1', '[::1]', '::1']);

/** Registers `/sw.js` where a service worker may run (HTTPS, or this machine); resolves to the registration or null. */
export function registerServiceWorker(nav = globalThis.navigator, loc = globalThis.location) {
  if (!nav?.serviceWorker || !loc) return Promise.resolve(null);
  if (loc.protocol !== 'https:' && !LOCAL.has(loc.hostname)) return Promise.resolve(null);
  return nav.serviceWorker.register('/sw.js', { scope: '/' }).catch(e => { console.warn('[GAIFA] service worker:', e?.message || e); return null; });
}

/**
 * A watcher that calls its listeners when the page comes back: visible again after at least `hiddenMs` hidden, a page
 * restored from the back/forward cache, or the device back online; at most once per `minGapMs`.
 */
export function createWake({ doc = globalThis.document, win = globalThis.window, now = () => Date.now(), hiddenMs = 5000, minGapMs = 2000 } = {}) {
  const fns = new Set();
  let hiddenAt = doc?.hidden ? now() : null, last = -Infinity, started = false;
  const fire = why => {
    const t = now();
    if (t - last < minGapMs) return;
    last = t;
    for (const f of [...fns]) { try { f(why); } catch (e) { console.error('[GAIFA] wake:', e); } }
  };
  const onVisibility = () => {
    if (doc.hidden) { hiddenAt = now(); return; }
    const away = hiddenAt == null ? 0 : now() - hiddenAt;
    hiddenAt = null;
    if (away >= hiddenMs) fire('visible');
  };
  const onShow = e => { if (e?.persisted) fire('pageshow'); };
  const onOnline = () => fire('online');
  const start = () => {
    if (started || !doc || !win) return;
    started = true;
    doc.addEventListener('visibilitychange', onVisibility);
    win.addEventListener('pageshow', onShow);
    win.addEventListener('online', onOnline);
  };
  return {
    on(fn) { fns.add(fn); start(); return () => fns.delete(fn); },
    off(fn) { fns.delete(fn); },
    fire,
  };
}

let shared = null;
/** The page's one watcher. */
export const wake = {
  on(fn) { shared = shared || createWake(); return shared.on(fn); },
  off(fn) { shared?.off(fn); },
};
