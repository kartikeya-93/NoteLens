const CACHE_PREFIX = "notelens-interface-";
const CACHE_NAME = `${CACHE_PREFIX}28`;
const INTERFACE = [
  "/",
  "/?v=18",
  "/?v=19",
  "/?v=20",
  "/?v=21",
  "/?v=22",
  "/?v=23",
  "/?v=24",
  "/?v=25",
  "/?v=26",
  "/?v=27",
  "/?v=28",
  "/manifest.webmanifest",
  "/assets/scan.css?v=28",
  "/assets/revision.css?v=27",
  "/assets/scan-recovery.js?v=28",
  "/assets/scan.js?v=28",
  "/assets/revision.js?v=27",
  "/assets/hide-recall.js?v=27",
  "/assets/document-draft.js?v=28",
  "/assets/restore-library.js",
  "/assets/batch-import.js",
  "/assets/pdf-selection.js?v=28",
  "/assets/camera.js?v=22",
  "/assets/install.js",
  "/assets/icon-192.png",
  "/assets/icon-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE_NAME)
    .then((cache) => cache.addAll(INTERFACE.map((path) => new Request(path, { cache: "reload" }))))
    .then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names.filter((name) => name.startsWith(CACHE_PREFIX) && name !== CACHE_NAME)
      .map((name) => caches.delete(name)));
    await self.clients.claim();
  })());
});

async function loadInterface(request) {
  const cache = await caches.open(CACHE_NAME);
  try {
    const response = await fetch(request, { cache: "no-cache" });
    if (response.ok) await cache.put(request, response.clone()).catch(() => {});
    return response;
  } catch {
    return await cache.match(request) || Response.error();
  }
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method === "GET" && url.origin === self.location.origin
      && INTERFACE.includes(url.pathname + url.search)) {
    event.respondWith(loadInterface(event.request));
  }
});
