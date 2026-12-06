// Anaphylaxis Sentinel Service Worker (PWA App Shell + Offline Emergency + Web Push)
const CACHE_NAME = 'sentinel-pwa-v2';
const OFFLINE_EMERGENCY_URL = '/offline-emergency.html';

const PRECACHE_URLS = [
  '/',
  OFFLINE_EMERGENCY_URL,
  '/manifest.webmanifest?v=2',
  '/static/css/main.css',
  '/static/css/auth.css',
  '/static/js/api.js',
  '/static/js/auth.js',
  '/static/js/app.js',
  '/static/js/timer.js',
  '/static/js/meals.js',
  '/static/js/memo.js',
  '/static/js/report.js',
  '/static/js/system.js',
  '/static/js/admin.js',
  '/static/js/pwa.js',
  '/static/icons/icon-192.png?v=2',
  '/static/icons/icon-512.png?v=2',
  '/static/icons/badge-96.png?v=2',
  '/apple-touch-icon.png?v=2'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(PRECACHE_URLS))
      .then(() => self.skipWaiting())
      .catch(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k !== CACHE_NAME)
            .map((k) => caches.delete(k))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // API requests are strictly network-only (never cache private medical/auth responses)
  if (url.pathname.startsWith('/api/')) return;

  // Navigation requests: network-first, fallback to offline emergency guide when offline
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(req, copy)).catch(() => {});
          }
          return res;
        })
        .catch(async () => {
          const cachedEmergency = await caches.match(OFFLINE_EMERGENCY_URL);
          if (cachedEmergency) return cachedEmergency;
          const cachedHome = await caches.match('/');
          return cachedHome || new Response('오프라인 상태입니다.', { status: 503, headers: { 'Content-Type': 'text/plain; charset=utf-8' } });
        })
    );
    return;
  }

  // Static assets: network-first with cache fallback so updates apply immediately
  event.respondWith(
    fetch(req)
      .then((res) => {
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, copy)).catch(() => {});
        }
        return res;
      })
      .catch(() => caches.match(req))
  );
});

// Web Push Notification handler (iOS Safari 16.4+ PWA & Android/Desktop)
self.addEventListener('push', (event) => {
  let data = {
    title: '아나필락시스 센티넬 알림',
    body: '식후 안전 타이머 상태를 확인해 주세요.',
    tag: 'sentinel-timer',
    url: '/'
  };
  if (event.data) {
    try {
      const parsed = event.data.json();
      data = Object.assign(data, parsed || {});
    } catch (_e) {
      data.body = event.data.text() || data.body;
    }
  }

  const options = {
    body: data.body,
    icon: '/static/icons/icon-192.png?v=2',
    badge: '/static/icons/badge-96.png?v=2',
    tag: data.tag || 'sentinel-timer',
    renotify: true,
    vibrate: [200, 100, 200],
    data: {
      url: data.url || '/',
      kind: data.kind || 'timer'
    }
  };

  event.waitUntil(self.registration.showNotification(data.title, options));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const targetUrl = (event.notification.data && event.notification.data.url) ? event.notification.data.url : '/';

  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if ('focus' in client) {
          if (client.url.includes(self.location.origin)) {
            return client.focus();
          }
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
      return undefined;
    })
  );
});
