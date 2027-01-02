// App-shell cache so the app opens with no network. API calls are never cached here:
// health data stays out of the browser cache (the app keeps its own offline copy in IndexedDB,
// which is wiped on sign-out).
const CACHE = "asha-saathi-v36";
const SHELL = ["/", "/index.html", "/manifest.webmanifest", "/css/app.css", "/icons/icon-192.png", "/icons/icon-512.png",
  "/audio/low.wav", "/audio/watch.wav", "/audio/high.wav", "/audio/uncertain.wav",
  "/i18n/en.json", "/i18n/mr.json", "/i18n/hi.json",
  "/js/app.js", "/js/api.js", "/js/crypto.js", "/js/crypto-worker.js", "/js/db.js", "/js/face.js", "/js/webauthn.js", "/js/push.js", "/js/sync.js", "/js/risk.js", "/js/nlu.js", "/js/qr.js", "/js/i18n.js", "/js/ui.js", "/js/tour.js",
  "/js/views-asha.js", "/js/views-officer.js", "/js/views-public.js"];

self.addEventListener("install", (e) => { e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api") || url.pathname === "/healthz" || url.pathname === "/readyz" || url.pathname === "/metrics") return;
  // Network-first with fast 1.5s fallback to cache: fresh CSS/JS when online, instant offline open.
  e.respondWith(caches.open(CACHE).then(async (cache) => {
    const fallback = async () => (await cache.match(e.request, { ignoreSearch: true })) || (e.request.mode === "navigate" ? await cache.match("/index.html") : null);
    try {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), 4000);
      const res = await fetch(e.request, { cache: "no-cache", signal: ctl.signal });
      clearTimeout(timer);
      if (res && res.ok) cache.put(e.request, res.clone());
      return res;
    } catch {
      const hit = await fallback();
      return hit || Response.error();
    }
  }));
});

function idbReq(req) {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function backgroundDrainQueue() {
  const clients = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  clients.forEach((c) => c.postMessage({ type: "ASHA_SYNC_NOW" }));
  if (clients.length > 0) return;

  const db = await idbReq(indexedDB.open("asha-saathi", 1)).catch(() => null);
  if (!db) return;
  try {
    const kvTx = db.transaction("kv", "readonly");
    const sess = await idbReq(kvTx.objectStore("kv").get("session"));
    const pinHash = await idbReq(kvTx.objectStore("kv").get("vault_pin_hash"));
    if (!sess?.token || pinHash) return; // never sync locked/encrypted vault without user PIN

    const qTx = db.transaction("queue", "readonly");
    const items = (await idbReq(qTx.objectStore("queue").getAll())) || [];
    const pending = items.filter((i) => i && !i.ct && i.status === "pending" && i.op).sort((a, b) => a.seq - b.seq).slice(0, 200);
    if (!pending.length) return;

    const res = await fetch("/api/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: "Bearer " + sess.token },
      body: JSON.stringify({ ops: pending.map((i) => i.op) }),
    });
    if (!res.ok) return;
    const data = await res.json();
    const ackIds = new Set((data.results || []).filter((r) => r.status === "ok" || r.status === "duplicate").map((r) => r.client_uuid));
    if (ackIds.size) {
      const wTx = db.transaction("queue", "readwrite");
      const st = wTx.objectStore("queue");
      ackIds.forEach((id) => st.delete(id));
      await new Promise((r) => { wTx.oncomplete = r; wTx.onerror = r; });
    }
  } finally {
    db.close();
  }
}

self.addEventListener("sync", (e) => {
  if (e.tag === "asha-sync-queue") {
    e.waitUntil(backgroundDrainQueue());
  }
});

self.addEventListener("push", (e) => {
  let payload = {};
  try { payload = e.data ? e.data.json() : {}; } catch { payload = { body: e.data?.text() || "" }; }
  const title = payload.title || "ASHA Saathi";
  const opts = {
    body: payload.body || "Update available.",
    tag: payload.tag || "asha-push",
    icon: "/icons/icon-192.png",
    data: { url: payload.url || "/#/queue" },
  };
  e.waitUntil(self.registration.showNotification(title, opts));
});

self.addEventListener("notificationclick", (e) => {
  const targetUrl = e.notification?.data?.url || "/#/queue";
  e.notification.close();
  e.waitUntil((async () => {
    const clients = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const c of clients) {
      if ("focus" in c) {
        await c.focus();
        c.postMessage({ type: "ASHA_OPEN_QUEUE" });
        return;
      }
    }
    if (self.clients.openWindow) await self.clients.openWindow(targetUrl);
  })());
});
