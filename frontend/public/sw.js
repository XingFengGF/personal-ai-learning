/*
 * 手写 Service Worker（不依赖 workbox / vite-plugin-pwa）。
 *
 * 策略刻意保守：
 *   1. 只处理同源 GET；`/api/` 一律直连网络（作答证据、认知状态不允许缓存）。
 *   2. 页面导航：network-first，离线时回落到缓存的 index.html（SPA 的任意路径都能打开）。
 *   3. 静态资源（/assets/ 下带 hash、图标、manifest）：cache-first。
 *   4. 版本号变更时清掉旧缓存；新 worker 立即接管，避免用户卡在旧 bundle。
 */

const CACHE_VERSION = 'paigs-static-v1';
const APP_SHELL = ['/', '/manifest.webmanifest', '/icons/icon.svg', '/icons/icon-192.png'];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(CACHE_VERSION)
      .then((cache) => cache.addAll(APP_SHELL))
      .catch(() => undefined)
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((key) => key !== CACHE_VERSION).map((key) => caches.delete(key))),
      )
      .then(() => self.clients.claim()),
  );
});

/** 只缓存同源、GET、非 API 的请求。 */
function isCacheable(request, url) {
  if (request.method !== 'GET') return false;
  if (url.origin !== self.location.origin) return false;
  if (url.pathname.startsWith('/api/')) return false;
  return true;
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (!isCacheable(request, url)) return;

  // SPA 导航：拿最新的 HTML，断网才用缓存。
  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request)
        .then((response) => {
          const copy = response.clone();
          caches.open(CACHE_VERSION).then((cache) => cache.put('/', copy));
          return response;
        })
        .catch(async () => {
          const cached = await caches.match('/');
          return (
            cached ||
            new Response('<h1>离线</h1><p>当前网络不可用，且没有缓存页面。</p>', {
              status: 503,
              headers: { 'Content-Type': 'text/html; charset=utf-8' },
            })
          );
        }),
    );
    return;
  }

  // 静态资源：缓存优先，回源后写入缓存。
  event.respondWith(
    caches.match(request).then((cached) => {
      if (cached) return cached;
      return fetch(request).then((response) => {
        if (response.ok && response.type === 'basic') {
          const copy = response.clone();
          caches.open(CACHE_VERSION).then((cache) => cache.put(request, copy));
        }
        return response;
      });
    }),
  );
});