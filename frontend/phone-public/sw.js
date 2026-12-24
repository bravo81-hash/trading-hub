// Offline shell for Hub Phone: the app's own files are cached; data always comes fresh from GitHub (never cached here,
// it is kept encrypted by the app itself).
const CACHE = "hub-phone-v7";
self.addEventListener("install", (e) => { self.skipWaiting(); e.waitUntil(caches.open(CACHE).then((c) => c.addAll(["./", "./index.html", "./manifest.webmanifest", "./icon-192.png"]))); });
self.addEventListener("activate", (e) => e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin || u.pathname.endsWith("/version.json")) return; // GitHub API calls go straight to the network
  // The page itself is never taken from the browser's own store: that one may keep an old version for a while.
  e.respondWith((e.request.mode === "navigate" ? fetch(u.href, { cache: "no-store" }) : fetch(e.request)).then((r) => { if (r.ok) { const c = r.clone(); caches.open(CACHE).then((x) => x.put(e.request, c)); } return r; }).catch(() => caches.match(e.request).then((m) => m || caches.match("./index.html"))));
});
// Alerts from the hub (24 Dec 2026). The browser has already unsealed the message; it is shown as it is, and a tap opens the trade.
self.addEventListener("push", (e) => {
  let m = {};
  try { m = e.data.json(); } catch { m = { title: "The hub", body: "Something needs you. Open the app." }; }
  e.waitUntil(self.registration.showNotification(m.title || "The hub", { body: m.body || "", tag: m.tag, renotify: !!m.tag, icon: "./icon-192.png", badge: "./icon-192.png", timestamp: Date.now(), data: { trade: m.trade || null } }));
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const id = e.notification.data && e.notification.data.trade;
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((cs) => {
    const c = cs.find((x) => x.url.startsWith(self.registration.scope));
    if (!c) return self.clients.openWindow(id ? `./#trade=${encodeURIComponent(id)}` : "./");
    c.postMessage({ trade: id });
    return c.focus();
  }));
});
