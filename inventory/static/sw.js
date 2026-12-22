const CACHE_NAME = 'vyaparsetu-pwa-v4';
const ASSETS_TO_CACHE = [
  '/',
  '/pos/',
  '/static/vendor/bootstrap.min.css',
  '/static/vendor/bootstrap.bundle.min.js',
  '/static/vendor/bootstrap-icons.css',
  '/static/vendor/fonts/bootstrap-icons.woff2',
  '/static/vendor/html5-qrcode.min.js',
  '/static/images/vyaparsetu_icon.png',
  '/static/images/vyaparsetu_icon_192.png',
  '/static/images/bms_logo.png',
  '/static/images/bms_icon.svg',
  '/static/js/i18n.js',
  '/static/js/ai_tutorial.js',
  '/static/js/offline_sync.js',
  '/static/js/camera_scanner.js'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      return Promise.allSettled(
        ASSETS_TO_CACHE.map((url) => cache.add(url).catch(() => null))
      );
    })
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keyList) => {
      return Promise.all(
        keyList.map((key) => {
          if (key !== CACHE_NAME) {
            return caches.delete(key);
          }
        })
      );
    })
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') return;

  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;

  event.respondWith(
    fetch(event.request)
      .then((response) => {
        if (response && response.status === 200) {
          const responseClone = response.clone();
          caches.open(CACHE_NAME).then((cache) => {
            cache.put(event.request, responseClone);
          });
        }
        return response;
      })
      .catch(() => {
        return caches.match(event.request).then((cachedResponse) => {
          if (cachedResponse) return cachedResponse;
          const accept = event.request.headers.get('accept') || '';
          if (accept.includes('text/html')) {
            return caches.match('/pos/') || caches.match('/');
          }
          return new Response(JSON.stringify({ offline: true, error: 'Offline' }), {
            status: 503,
            headers: { 'Content-Type': 'application/json' },
          });
        });
      })
  );
});
