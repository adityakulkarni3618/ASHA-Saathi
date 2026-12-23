// App-shell cache so the app opens with no network. API calls are never cached here:
// health data stays out of the browser cache (the app keeps its own offline copy in IndexedDB,
// which is wiped on sign-out).
const CACHE = "asha-saathi-v10";
const SHELL = ["/", "/index.html", "/manifest.webmanifest", "/css/app.css", "/icons/icon-192.png", "/icons/icon-512.png",
  "/audio/low.wav", "/audio/watch.wav", "/audio/high.wav", "/audio/uncertain.wav",
  "/js/app.js", "/js/api.js", "/js/crypto.js", "/js/db.js", "/js/sync.js", "/js/risk.js", "/js/nlu.js", "/js/qr.js", "/js/i18n.js", "/js/ui.js",
  "/js/views-asha.js", "/js/views-officer.js", "/js/views-public.js"];

self.addEventListener("install", (e) => { e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api") || url.pathname === "/healthz" || url.pathname === "/readyz") return;
  // stale-while-revalidate: instant on a weak network, fresh on the next open
  e.respondWith(caches.open(CACHE).then(async (cache) => {
    const hit = await cache.match(e.request, { ignoreSearch: true }) || (e.request.mode === "navigate" ? await cache.match("/index.html") : null);
    const net = fetch(e.request).then((res) => { if (res.ok) cache.put(e.request, res.clone()); return res; }).catch(() => hit);
    return hit || net;
  }));
});
