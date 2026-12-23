declare const self: ServiceWorkerGlobalScope;

const CACHE_NAME = "sm-sefer-v2";

const APP_SHELL_URLS: readonly string[] = [
  "/",
  "/index.html",
  "/fonts/SBL_Hbrw.ttf",
  "/site.webmanifest",
  "/favicon.svg",
  "/favicon.ico",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
];

async function putAndPruneStaleDataVersions(
  cache: Cache,
  request: Request,
  response: Response,
): Promise<void> {
  await cache.put(request, response);
  const reqUrl = new URL(request.url);
  if (!reqUrl.pathname.startsWith("/data/") || reqUrl.search === "") {
    return;
  }
  const keys = await cache.keys(request, { ignoreSearch: true });
  await Promise.all(
    keys
      .filter((k) => k.url !== request.url)
      .map((staleReq) => cache.delete(staleReq)),
  );
}

self.addEventListener("install", (event: ExtendableEvent) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll([...APP_SHELL_URLS]).catch(() => undefined)),
  );
  void self.skipWaiting();
});

self.addEventListener("activate", (event: ExtendableEvent) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))),
  );
  void self.clients.claim();
});

self.addEventListener("fetch", (event: FetchEvent) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // SPA navigation fallback to cached index.html when offline
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request)
        .then((res) => {
          if (res.ok) {
            const clone = res.clone();
            void caches.open(CACHE_NAME).then((c) => c.put("/index.html", clone));
          }
          return res;
        })
        .catch(async () => (await caches.match("/index.html")) ?? Response.error()),
    );
    return;
  }

  // Network-first with offline cache fallback for unversioned `/data/asset_manifest.json`
  if (url.pathname === "/data/asset_manifest.json") {
    event.respondWith(
      fetch(request)
        .then((res) => {
          if (res.ok) {
            const clone = res.clone();
            void caches.open(CACHE_NAME).then((c) => c.put(request, clone));
          }
          return res;
        })
        .catch(async () => (await caches.match(request)) ?? Response.error()),
    );
    return;
  }

  // Cache-first for static & content-versioned (`?v=<sha8>`) assets, pruning older `?v=` versions
  event.respondWith(
    caches.match(request).then((cached) => {
      if (cached !== undefined) return cached;
      return fetch(request)
        .then((res) => {
          if (res.ok) {
            const clone = res.clone();
            void caches
              .open(CACHE_NAME)
              .then((c) => putAndPruneStaleDataVersions(c, request, clone));
          }
          return res;
        })
        .catch(async () => {
          if (url.pathname.startsWith("/data/")) {
            const anyVersion = await caches.match(request, { ignoreSearch: true });
            if (anyVersion !== undefined) return anyVersion;
          }
          return Response.error();
        });
    }),
  );
});

export {};
