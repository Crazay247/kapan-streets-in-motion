/* Kapan ABM service worker.
   The app shell, the map data and visited pages open offline; the simulation
   API is NEVER cached - a stale run shown as live would be dishonest.
   Strategy: network first, cache fallback. Online behaviour is unchanged
   (every request still goes to the server); offline serves the last copy and,
   for a navigation, the cached shell. The page then restores the last received
   state read-only (see the offline block in sim.js). */
/* Bump CACHE whenever the shell list below (or a cached asset's meaning)
   changes, in the same deploy - the activate handler drops every other cache.
   Online loads always go to the network first and refresh the cached copies,
   so this number only decides what a returning OFFLINE visitor opens. */
const CACHE = "kapan-shell-v10";
const SHELL = [
  "/",
  "/kapan",
  "/khusibu",
  "/khusibu/live",
  "/credits",
  "/manifest.webmanifest",
  "/static/favicon.svg",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
  "/static/icons/apple-touch-icon.png",
  "/static/css/home.css",
  "/static/css/khusibu.css",
  "/static/css/khusibu-live.css",
  "/static/css/sim.css",
  "/static/js/sim.js",
  "/static/js/khusibu-live.js",
  "/static/vendor/three.min.js",
];

self.addEventListener("install", ev => {
  ev.waitUntil(
    caches.open(CACHE)
      .then(c => c.addAll(SHELL))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", ev => {
  ev.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", ev => {
  const req = ev.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;      // tiles, Cesium CDN: not ours
  if (url.pathname.startsWith("/api/")) return;         // live data is never cached
  ev.respondWith((async () => {
    try {
      const res = await fetch(req);
      if (res && res.ok) {
        const copy = res.clone();
        caches.open(CACHE).then(c => c.put(req, copy)).catch(() => {});
      }
      return res;
    } catch (err) {
      const hit = await caches.match(req, {ignoreSearch: true});
      if (hit) return hit;
      if (req.mode === "navigate") {
        const shell = await caches.match("/");
        if (shell) return shell;
      }
      throw err;
    }
  })());
});
