// GAIFA's service worker (plan phone-access 2.2): it makes the page installable as an app and shows a page of its own
// when GAIFA can't be reached. It caches nothing else: the API, the streams, outputs and pages always come from the
// hub, so nothing stale or private is kept on the phone. Push and notification clicks are Phase 4.
// Tested in utils/tests/web/sw.test.mjs (run in a vm with a fake `self`). Written by us (web/PATCHES.md).

const VERSION = 'gaifa-1';
const OFFLINE = '/offline.html';

self.addEventListener('install', e => {
  e.waitUntil(caches.open(VERSION).then(c => c.add(OFFLINE)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== VERSION).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});

self.addEventListener('fetch', e => {
  if (e.request.mode !== 'navigate') return;          // everything but a page load: the browser's own request, never cached
  e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE).then(r => r || Response.error())));
});
