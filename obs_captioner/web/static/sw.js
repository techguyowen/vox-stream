const CACHE_NAME = 'voxstream-cache-v18';
const PRECACHE_ASSETS = [
  '/display',
  '/dashboard',
  '/operator',
  '/bible',
  '/manifest.json',
  '/manifest-display.json',
  '/manifest-dashboard.json',
  '/favicon.ico',
  '/static/favicon.ico',
  '/static/favicon-16x16.png',
  '/static/favicon-32x32.png',
  '/static/apple-touch-icon.png',
  '/static/icon.svg',
  '/static/icon-192.png',
  '/static/icon-512.png',
  '/static/icon-display.svg',
  '/static/icon-display-192.png',
  '/static/icon-display-512.png',
  '/static/apple-touch-icon-display.png',
  '/static/dashboard.css',
  '/static/dashboard.js',
  '/static/style.css',
  '/static/overlay.js',
  '/static/display.css',
  '/static/display-state.js',
  '/static/display-i18n.js',
  '/static/display-renderer.js',
  '/static/display-features.js',
  '/static/display-settings.js',
  '/static/display-ws.js',
  '/static/fonts/OpenDyslexic-Regular.woff',
  '/static/fonts/OpenDyslexic-Bold.woff',
  '/static/fonts/OpenDyslexic-Italic.woff',
  'https://fonts.googleapis.com/css2?family=Bebas+Neue&family=Inter:wght@400;600;700;800;900&family=JetBrains+Mono:wght@400;700&family=Lora:ital,wght@0,600;0,700;1,400&family=Montserrat:wght@600;700;800;900&family=Open+Sans:wght@400;600;700;800&family=Oswald:wght@500;600;700&family=Poppins:wght@600;700;800&family=Roboto:wght@400;500;700;900&display=swap'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      return Promise.allSettled(
        PRECACHE_ASSETS.map((asset) =>
          cache.add(asset).catch((err) => {
            console.warn(`PWA Precache failed for ${asset}:`, err);
          })
        )
      );
    }).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key))
      );
    }).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') return;

  const url = new URL(event.request.url);

  // Always bypass cache for WebSockets and live REST API data
  if (url.pathname.startsWith('/ws') || url.pathname.startsWith('/api/')) {
    return;
  }

  // Network-First with Cache Fallback for pages and static assets
  // Same-origin requests always revalidate with the server so updated
  // static JS/CSS never serve from stale HTTP heuristic cache.
  const fetchOptions = url.origin === self.location.origin ? { cache: 'no-cache' } : {};
  event.respondWith(
    fetch(event.request, fetchOptions)
      .then((response) => {
        if (response.status === 200 && event.request.method === 'GET') {
          const resClone = response.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(event.request, resClone));
        }
        return response;
      })
      .catch(() => caches.match(event.request).then((cached) => cached || caches.match(event.request, { ignoreSearch: true })))
  );
});
