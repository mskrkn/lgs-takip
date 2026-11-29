// ============================================================
// Okul yöneticisi menüsü - TEK tanım. Hem Okul Geneli (okul-kokpiti.html,
// js/kokpit/kokpit.js) hem yönetim paneli (index.html, js/app.js -> Okul
// Admini kabuğu) menüyü buradan üretir; başlıklar ve sıra iki yerde hep aynı
// kalsın diye. Bir başlık eklenecek/değişecekse yalnızca burası değişir.
//
// Her öğe: { anahtar, ad, spa: panel sayfası (index.html data-page) | null,
//            kokpit: okul-kokpiti.html hash'i | null, href: diğer adres | null }
// ya da { baslik: 'Yönetim' } bölüm başlığı.
// ============================================================
(function () {
  'use strict';
  var IKONLAR = {
    genel: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></svg>',
    kademe: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="M7 16l4-5 4 3 5-7"/></svg>',
    subeler: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="8" height="7" rx="1.5"/><rect x="13" y="4" width="8" height="7" rx="1.5"/><rect x="3" y="13" width="8" height="7" rx="1.5"/><rect x="13" y="13" width="8" height="7" rx="1.5"/></svg>',
    veri: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg>',
    'kokpit-ayarlar': '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="2" y1="14" x2="6" y2="14"/><line x1="10" y1="8" x2="14" y2="8"/><line x1="18" y1="16" x2="22" y2="16"/></svg>',
    denemeler: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>',
    ogrenciler: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    raporlar: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21.21 15.89A10 10 0 1 1 8 2.83"/><path d="M22 12A10 10 0 0 0 12 2v10z"/></svg>',
    kullanicilar: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="8.5" cy="7" r="4"/><polyline points="17 11 19 13 23 9"/></svg>',
    'veri-girisi': '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>',
    'soru-girisi': '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/><line x1="12" y1="7" x2="12" y2="13"/><line x1="9" y1="10" x2="15" y2="10"/></svg>',
    'panel-ayarlar': '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>',
  };

  var OGELER = [
    { baslik: 'Analiz & Kokpit', ilk: true },
    { anahtar: 'genel', ad: 'Okul Geneli', kokpit: '' },
    { anahtar: 'kademe', ad: 'Kademe ayrıntısı', kokpit: 'kademe' },
    { anahtar: 'subeler', ad: 'Şubeler', kokpit: 'subeler' },
    { anahtar: 'veri', ad: 'Veri Durumu', kokpit: 'veri' },
    { anahtar: 'kokpit-ayarlar', ad: 'Kokpit ayarları', kokpit: 'ayarlar' },
    { baslik: 'Akademik' },
    { anahtar: 'denemeler', ad: 'Denemeler', spa: 'exams' },
    { anahtar: 'ogrenciler', ad: 'Öğrenciler', spa: 'students' },
    { anahtar: 'raporlar', ad: 'Raporlar', spa: 'reports' },
    { baslik: 'Yönetim' },
    { anahtar: 'kullanicilar', ad: 'Kullanıcılar', spa: 'users' },
    { anahtar: 'veri-girisi', ad: 'Veri Girişi', spa: 'import' },
    { anahtar: 'soru-girisi', ad: 'Soru Girişi', spa: 'question-bank' },
    { anahtar: 'panel-ayarlar', ad: 'Panel ayarları', spa: 'settings' },
  ];

  var CTX_KEY = 'edupusula_kokpit_ctx';

  function kaydetCtx(ctx) {
    if (!ctx) return;
    try {
      var prev = okuCtx();
      var next = {
        okulId: ctx.okulId != null ? ctx.okulId : prev.okulId,
        seviye: ctx.seviye !== undefined ? ctx.seviye : prev.seviye,
        kokpitQs: ctx.kokpitQs !== undefined ? ctx.kokpitQs : prev.kokpitQs,
        uyariSayisi: ctx.uyariSayisi !== undefined ? ctx.uyariSayisi : prev.uyariSayisi,
      };
      sessionStorage.setItem(CTX_KEY, JSON.stringify(next));
    } catch (e) { /* yoksay */ }
  }

  function okuCtx() {
    try {
      return JSON.parse(sessionStorage.getItem(CTX_KEY) || '{}') || {};
    } catch (e) {
      return {};
    }
  }

  // ctx: { okulId, kokpitQs: okul-kokpiti için sorgu ('?okul=2&seviye=8'),
  //        seviye: kademe öğesinin adı için (ör. '8'), uyariSayisi }
  function ogeler(ctx) {
    ctx = ctx || {};
    var kayitli = okuCtx();
    var okulId = ctx.okulId != null ? ctx.okulId : kayitli.okulId;
    var seviye = ctx.seviye != null ? ctx.seviye : (kayitli.okulId == okulId ? kayitli.seviye : null);
    var uyariSayisi = ctx.uyariSayisi != null ? ctx.uyariSayisi : (kayitli.okulId == okulId ? kayitli.uyariSayisi : null);
    var qs = ctx.kokpitQs || (kayitli.okulId == okulId && kayitli.kokpitQs) || (okulId ? '?okul=' + encodeURIComponent(okulId) + (seviye ? '&seviye=' + encodeURIComponent(seviye) : '') : '');
    if (ctx.okulId != null || ctx.seviye != null || ctx.kokpitQs != null || ctx.uyariSayisi != null) {
      kaydetCtx({ okulId: okulId, seviye: seviye, kokpitQs: qs, uyariSayisi: uyariSayisi });
    }
    return OGELER.map(function (o) {
      if (o.baslik) return o;
      var x = {};
      for (var k in o) x[k] = o[k];
      x.ikon = IKONLAR[o.anahtar] || '';
      if (o.anahtar === 'kademe' && seviye) x.ad = seviye + '. sınıflar';
      if (o.anahtar === 'genel' && uyariSayisi > 0) x.rozet = uyariSayisi;
      if (o.kokpit != null) {
        // "Okul Geneli" kademe/dönem filtresi taşımaz
        var q = o.anahtar === 'genel' ? (okulId ? '?okul=' + encodeURIComponent(okulId) : '') : qs;
        x.url = '/okul-kokpiti.html' + q + '#' + o.kokpit;
      } else if (o.spa) {
        x.url = '/index.html?page=' + o.spa;
      } else {
        x.url = o.href;
      }
      return x;
    });
  }

  window.OkulMenu = { ogeler: ogeler, kaydetCtx: kaydetCtx, okuCtx: okuCtx, ikonlar: IKONLAR };
})();
