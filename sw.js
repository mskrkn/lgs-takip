// ============================================
// LGS Deneme Takip - Service Worker (PWA Offline Support)
// ============================================

const CACHE_NAME = 'lgs-takip-v2.6';
const ASSETS_TO_CACHE = [
  './manifest.json',
  './css/style.css',
  './css/kokpit/kokpit.css',
  './css/kokpit/panel-kabuk.css',
  './css/teacher/ogretmen.css',
  './js/okulMenu.js',
  './js/kokpit/kokpit.js',
  './js/kokpit/ekranlar.js',
  './js/kokpit/genel.js',
  './js/kokpit/aksiyon.js',
  './js/kokpit/rapor.js',
  './js/navHistory.js',
  './css/platform.css',
  './js/pwa.js',
  './js/pwGuard.js',
  './js/studentAccounts.js',
  './js/teacher/ogretmen.js',
  './js/teacher/omrDefine.js',
  './js/teacher/omrScan.js',
  './js/teacher/omrWorker.js',
  './js/teacher/omrWorkerCore.js',
  './js/teacher/omrGeometry.js',
  './js/vendor/jsQR.js',
  './js/subjectSets.js',
  './js/db.js',
  './js/ui.js',
  './js/analysis.js',
  './js/optikProfiles.js',
  './js/importCore.js',
  './js/importManual.js',
  './js/importExcel.js',
  './js/importPdf.js',
  './js/importOptical.js',
  './js/import.js',
  './js/export.js',
  './js/sync.js',
  './js/app.js',
  './icons/icon.svg',
  './icons/icon-192.png',
  './icons/icon-512.png',
  './js/vendor/chart.umd.min.js',
  'https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@300;400;500;600;700;800;900&family=JetBrains+Mono:wght@400;500;600;700&display=swap',
  'https://cdn.jsdelivr.net/npm/dexie@3.2.7/dist/dexie.min.js',
  'https://cdn.jsdelivr.net/npm/chart.js@4.4.4/dist/chart.umd.min.js',
  'https://cdn.jsdelivr.net/npm/xlsx@0.18.5/dist/xlsx.full.min.js',
  'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js',
  'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js',
  'https://cdnjs.cloudflare.com/ajax/libs/jspdf/2.5.1/jspdf.umd.min.js'
];

// Install Event
self.addEventListener('install', (event) => {
  self.skipWaiting();
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      return cache.addAll(ASSETS_TO_CACHE).catch((err) => {
        console.warn('Some CDN assets could not be pre-cached, will cache on fetch:', err);
      });
    })
  );
});

// Activate Event
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys.map((key) => {
          if (key !== CACHE_NAME) {
            return caches.delete(key);
          }
        })
      );
    }).then(() => self.clients.claim())
  );
});

// Fetch Event (Network first, fall back to cache for freshness, cache on go)
self.addEventListener('fetch', (event) => {
  // Only cache GET requests
  if (event.request.method !== 'GET') return;
  
  // Skip chrome-extension requests or non-http
  if (!event.request.url.startsWith('http')) return;

  // For Firebase API requests, do network only
  if (event.request.url.includes('firestore.googleapis.com') || event.request.url.includes('firebaseio.com')) {
    return;
  }

  // KRITIK: /api/* asla cache'lenmemeli - bunlar oturuma/okula (organization_id)
  // gore degisen dinamik yanitlar (/api/me, /api/admin/students, vb.). Bu SW
  // her GET'i "network first, ag basarisiz olursa cache'e dus" ile ele aliyor,
  // ama araci Cache Storage'a bu yanitlari YAZMASI bile riskli - aynı
  // tarayicida farkli bir okul hesabina gecildiginde (ag gecici olarak
  // kesilirse) bir ONCEKI okulun API yanitlari servis edilebilirdi. API
  // istekleri bu SW'nin tamamen disinda birakilir, tarayici onlari normal
  // (cache'siz) sekilde halleder.
  const reqUrl = new URL(event.request.url);
  if (reqUrl.pathname.startsWith('/api/')) {
    return;
  }

  // HTML navigasyon istekleri (/, /index.html, /okul-kokpiti.html vb.) oturuma ve
  // role göre sunucuda dinamik yönlendirilir veya kabuk (okul-kabuk) enjekte edilir.
  // Bu yüzden HTML sayfaları Cache Storage'a YAZILMAZ; her zaman doğrudan sunucudan alınır.
  const isHtmlNav = event.request.mode === 'navigate' ||
    reqUrl.pathname === '/' ||
    reqUrl.pathname.endsWith('.html') ||
    (event.request.headers.get('accept') || '').includes('text/html');
  if (isHtmlNav) {
    return;
  }

  event.respondWith(
    fetch(event.request)
      .then((networkResponse) => {
        if (networkResponse && networkResponse.status === 200) {
          const responseToCache = networkResponse.clone();
          caches.open(CACHE_NAME).then((cache) => {
            cache.put(event.request, responseToCache);
          });
        }
        return networkResponse;
      })
      .catch(() => {
        return caches.match(event.request).then((cachedResponse) => {
          if (cachedResponse) {
            return cachedResponse;
          }
          if (event.request.headers.get('accept')?.includes('text/html')) {
            return caches.match('./index.html');
          }
        });
      })
  );
});
