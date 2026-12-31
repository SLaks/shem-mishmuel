declare const self: ServiceWorkerGlobalScope;
declare const __SM_SHELL_URLS__: readonly string[];

const CACHE_NAME = "sm-sefer-v2";

const VERSION_PARAM_RE = /^[0-9a-f]{8}$/;
const FINGERPRINTED_VITE_ASSET_RE = /^\/assets\/.+-[A-Za-z0-9_-]{6,}\.[a-z0-9]+$/i;

function isImmutableContentVersionedUrl(url: URL): boolean {
  const vParam = url.searchParams.get("v");
  if (vParam !== null && VERSION_PARAM_RE.test(vParam)) {
    return true;
  }
  return FINGERPRINTED_VITE_ASSET_RE.test(url.pathname);
}

async function putAndPruneStaleVersions(
  cache: Cache,
  request: Request,
  response: Response,
): Promise<void> {
  await cache.put(request, response);
  const reqUrl = new URL(request.url);
  if (reqUrl.search === "") {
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
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll([...__SM_SHELL_URLS__]).catch(() => undefined)),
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

  // SPA navigation: network-first (bypassing stale HTTP cache on reload) with offline cached index.html fallback
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request, { cache: "no-cache" })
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

  // Only content-versioned requests (`?v=<sha256_8>` or fingerprinted `/assets/*-<hash>.<ext>`) are served cache-first
  if (isImmutableContentVersionedUrl(url)) {
    event.respondWith(
      caches.match(request).then((cached) => {
        if (cached !== undefined) return cached;
        return fetch(request)
          .then((res) => {
            if (res.ok) {
              const clone = res.clone();
              void caches
                .open(CACHE_NAME)
                .then((c) => putAndPruneStaleVersions(c, request, clone));
            }
            return res;
          })
          .catch(async () => {
            const anyVersion = await caches.match(request, { ignoreSearch: true });
            return anyVersion ?? Response.error();
          });
      }),
    );
    return;
  }

  // Unversioned fallback requests: network-first so unversioned responses can never stick forever in CacheStorage
  event.respondWith(
    fetch(request)
      .then((res) => {
        if (res.ok) {
          const clone = res.clone();
          void caches.open(CACHE_NAME).then((c) => c.put(request, clone));
        }
        return res;
      })
      .catch(async () => {
        const exact = await caches.match(request);
        if (exact !== undefined) return exact;
        const anyVersion = await caches.match(request, { ignoreSearch: true });
        return anyVersion ?? Response.error();
      }),
  );
});

export {};
