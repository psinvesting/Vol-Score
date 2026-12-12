// Vol Score — network first (fresh page and data.json whenever online), the saved copy when offline
const C = 'vol-score-v32';
const FILES = ['./', './index.html', './manifest.webmanifest', './icon-192.png', './icon-512.png', './apple-touch-icon.png', './screenshot.js', './holidays.json'];
self.addEventListener('install', e => { e.waitUntil(caches.open(C).then(c => c.addAll(FILES))); self.skipWaiting() });
self.addEventListener('activate', e => { e.waitUntil(caches.keys().then(k => Promise.all(k.filter(x => x !== C).map(x => caches.delete(x))))); self.clients.claim() });
self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  // one saved copy per file: the ?t=... cache-buster is dropped from the key (10-Dec-2026)
  const key = new Request(e.request.url.split('?')[0]);
  e.respondWith(fetch(e.request).then(r => { if (r && r.ok) { const cp = r.clone(); caches.open(C).then(c => c.put(key, cp)) } return r })
    .catch(() => caches.match(e.request, { ignoreSearch: true })));
});
