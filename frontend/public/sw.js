// PRAANA service worker: keeps the emergency card and app shell available offline (TST-064).
// Pages are NETWORK FIRST. v1 was cache-first and never cleared, so returning browsers kept running old releases.
const CACHE = "praana-v2";
const SHELL = ["/", "/emergency/", "/patient/", "/manifest.json", "/icon-192.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL.map((u) => new Request(u, { cache: "reload" })))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    const old = (await caches.keys()).filter((k) => k.startsWith("praana-") && k !== CACHE);
    await Promise.all(old.map((k) => caches.delete(k)));
    await self.clients.claim();
    if (old.length) {
      // One-time move off the stale release: reload tabs that are still running it. Not awaited – the navigation
      // itself needs this worker to finish activating.
      const tabs = await self.clients.matchAll({ type: "window" });
      tabs.forEach((t) => { t.navigate(t.url).catch(() => {}); });
    }
  })());
});

const store = (req, res) => { if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(req, copy)); } return res; };

self.addEventListener("fetch", (e) => {
  const req = e.request;
  const url = new URL(req.url);
  if (req.method !== "GET") return;
  if (url.pathname.endsWith("/public/emergency")) {
    e.respondWith(fetch(req).then((r) => store(req, r)).catch(async () => (await caches.match(req)) || Response.error()));
    return;
  }
  if (url.origin !== location.origin || url.pathname.includes("/api/")) return; // never cache authenticated API data
  if (url.pathname.startsWith("/_next/static/")) {
    // File names contain a content hash, so a cached copy can never be out of date
    e.respondWith(caches.match(req).then((hit) => hit || fetch(req).then((r) => store(req, r))));
    return;
  }
  e.respondWith(fetch(req).then((r) => store(req, r)).catch(async () =>
    (await caches.match(req)) || (req.mode === "navigate" ? await caches.match("/emergency/") : undefined) || Response.error()));
});
