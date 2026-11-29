// ============================================================
// Okul Geneli - yönetim panelinin açılış sayfası (okul-kokpiti.html#)
// ------------------------------------------------------------
// Okul geneli göstergeler, tüm kademelerden en önemli uyarılar, veri
// kalitesi, her sınıf kademesi için özet kartı ve Öğrenci Bul. Kademe
// kartına tıklayınca o kademenin ayrıntılı ekranı (#kademe?seviye=8) açılır.
// ============================================================
(function () {
  'use strict';
  const K = window.Kokpit;
  if (!K) return;
  const { esc, fmt, isaretli, yuzde, trTarih, api, okulYolu, ST } = K;
  const $ = (s, r) => (r || document).querySelector(s);
  const sayi = (n) => (n == null ? '–' : Number(n).toLocaleString('tr-TR'));

  // Yönetim panelindeki işlemler: /index.html?page=...&islem=... (js/app.js derin bağlantı)
  const HIZLI = [
    ['Öğrenci ekle', '/index.html?page=students&islem=ogrenci-ekle'],
    ['Kullanıcı ekle', '/index.html?page=users'],
    ['Yeni deneme', '/index.html?page=exams&islem=deneme-ekle'],
    ['Veri girişi', '/index.html?page=import'],
    ['Soru girişi', '/index.html?page=question-bank'],
    ['Rapor oluştur', '/index.html?page=reports'],
  ];
  K.hizliIslemler = function () {
    if (!(ST.kapsam === 'okul' || ST.kapsam === 'platform')) {
      return '<a class="kp-btn" href="/index.html?page=import">Veri girişi</a>';
    }
    return `<details class="kp-hizli"><summary class="kp-btn kp-btn-accent">Hızlı işlemler</summary>
      <ul role="list">${HIZLI.map(([ad, href]) => `<li><a href="${href}">${esc(ad)}</a></li>`).join('')}</ul></details>`;
  };
  document.addEventListener('click', (e) => {
    document.querySelectorAll('details.kp-hizli[open]').forEach((d) => { if (!d.contains(e.target)) d.removeAttribute('open'); });
  });

  function kademeLink(sev, hash) {
    const p = new URLSearchParams();
    p.set('okul', ST.okulId);
    p.set('seviye', sev);
    return `?${p.toString()}#${hash || 'kademe'}`;
  }

  function kademeSparkline(k) {
    const pts = (k.trend || []).filter((t) => t.net != null);
    if (pts.length < 2) {
      return pts.length === 1
        ? `<div class="kp-spark-kutu"><div class="kp-spark-ust"><span>Deneme seyri</span><span>İlk sınav: ${fmt(pts[0].net, 1)} net</span></div></div>`
        : '';
    }
    const W = 200, H = 34, P = 4;
    const vals = pts.map((t) => t.net);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    if (hi - lo < 1) { hi += 0.5; lo -= 0.5; }
    const x = (i) => P + (i * (W - 2 * P)) / (pts.length - 1);
    const y = (v) => H - P - ((v - lo) / (hi - lo)) * (H - 2 * P);
    const cizgi = pts.map((t, i) => `${x(i).toFixed(1)},${y(t.net).toFixed(1)}`).join(' ');
    const alan = `${x(0).toFixed(1)},${H} ${cizgi} ${x(pts.length - 1).toFixed(1)},${H}`;
    const fark = pts[pts.length - 1].net - pts[0].net;
    const renk = fark < -0.5 ? '#F7A21B' : '#2563EB';
    const sonX = x(pts.length - 1).toFixed(1), sonY = y(pts[pts.length - 1].net).toFixed(1);
    const gradId = `kp-sp-${k.seviye}`;
    return `<div class="kp-spark-kutu" aria-label="Son ${pts.length} deneme net seyri">
      <div class="kp-spark-ust">
        <span>Deneme seyri (${pts.length} sınav)</span>
        <span class="${fark < -0.3 ? 'kp-down' : 'kp-up'}">${isaretli(fark, 1)} net</span>
      </div>
      <svg class="kp-spark-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">
        <defs><linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${renk}" stop-opacity="0.22"/>
          <stop offset="100%" stop-color="${renk}" stop-opacity="0.0"/>
        </linearGradient></defs>
        <polygon points="${alan}" fill="url(#${gradId})"/>
        <polyline points="${cizgi}" fill="none" stroke="${renk}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
        <circle cx="${sonX}" cy="${sonY}" r="3.2" fill="${renk}"/>
      </svg>
    </div>`;
  }

  function kademeKarti(k, yetki) {
    const baslik = `<div class="kp-kademe-ust"><h3>${esc(k.seviye)}. sınıflar</h3>
      ${k.uyariSayisi ? `<span class="kp-tag kp-tag-uyari">${k.uyariSayisi} uyarı</span>` : ''}</div>
      <p class="kp-card-sub">${sayi(k.kayitli)} öğrenci${k.subeSayisi != null ? ` · ${k.subeSayisi} şube` : ''} · ${k.degerlendirilen} deneme${k.sonDeneme ? ` · son ${trTarih(k.sonDeneme.tarih)}` : ''}</p>`;
    if (!yetki.analiz) {
      return `<a class="kp-card kp-kademe" href="${kademeLink(k.seviye, 'veri')}">${baslik}
        <p class="kp-kademe-satir">${k.veriDurumu.yuklenmemis ? `<span class="kp-badge-bad">${k.veriDurumu.yuklenmemis} deneme yüklenmemiş</span>` : '<span class="kp-badge-ok">Yüklenmemiş deneme yok</span>'}</p></a>`;
    }
    if (!k.degerlendirilen) {
      return `<a class="kp-card kp-kademe" href="${kademeLink(k.seviye)}">${baslik}<p class="kp-empty">Bu yıl değerlendirilmiş deneme yok.</p></a>`;
    }
    const dersler = (k.dersler || []).map((d) => `<span class="kp-mini" title="${esc(d.kisa)} %${Math.round((d.oran || 0) * 100)}">
        <span class="kp-mini-ad">${esc(d.kisa)}</span><span class="kp-mini-bar"><span class="${d.esikAlti ? 'kp-low' : ''}" style="width:${Math.max(0, Math.min(100, (d.oran || 0) * 100))}%"></span></span>
        <span class="kp-mini-v">%${Math.round((d.oran || 0) * 100)}</span></span>`).join('');
    return `<a class="kp-card kp-kademe" href="${kademeLink(k.seviye)}" aria-label="${esc(k.seviye)}. sınıflar ayrıntısını aç">
      ${baslik}
      <div class="kp-kademe-kpi">
        <div><small>Toplam net</small><b>${fmt(k.toplamNet, 1)}<small> / ${fmt(k.soru, 0)}</small></b></div>
        <div><small>${k.lgs ? 'LGS puanı' : 'Başarı'}</small><b>${k.lgs ? fmt(k.puan, 1) : yuzde(k.oran)}</b>
          ${k.lgs && k.puanFark != null ? `<small class="${k.puanFark < 0 ? 'kp-down' : 'kp-up'}">${esc(k.sonraEtiket || '')} ${isaretli(k.puanFark, 1)}</small>` : ''}</div>
        <div><small>Son katılım</small><b>${yuzde(k.katilim)}</b></div>
      </div>
      ${kademeSparkline(k)}
      <div class="kp-mini-liste" aria-label="Ders başarı oranları">${dersler}</div>
      <p class="kp-kademe-satir">${k.enIyiSube ? `En iyi şube <b>${esc(k.enIyiSube.sube)}</b> (${fmt(k.enIyiSube.toplamNet, 1)})` : ''}${k.enZayifSube ? ` · en geride <b>${esc(k.enZayifSube.sube)}</b> (${fmt(k.enZayifSube.toplamNet, 1)})` : ''}</p>
      ${k.kaldirac ? `<p class="kp-kademe-satir">En büyük kaldıraç: <b>${esc(k.kaldirac.ad)}</b> (${yuzde(k.kaldirac.oran)})</p>` : ''}
      <span class="kp-kademe-git">Ayrıntıyı aç →</span></a>`;
  }

  function uyariSatiri(u, yetki) {
    const detay = u.detayLink && u.detayLink.tip === 'sube'
      ? `<a class="kp-btn kp-btn-sm" href="${kademeLink(u.seviye, `sube/${encodeURIComponent(u.detayLink.id)}`)}">Detaya git</a>`
      : `<a class="kp-btn kp-btn-sm" href="${kademeLink(u.seviye)}">Detaya git</a>`;
    const gecmis = u.gecmis ? `<div class="kp-alert-note">Bu uyarı için ${trTarih(u.gecmis.tarih)} tarihinde ${esc(K.turAd(u.gecmis.tur))} gönderildi.</div>` : '';
    const aksiyon = yetki.aksiyon && u.aksiyon.tur !== 'veri_girisi'
      ? `<button type="button" class="kp-btn kp-btn-sm kp-btn-accent" data-genel-aksiyon="${esc(u.anahtar)}">${esc(u.aksiyon.etiket)}</button>` : '';
    return `<li class="kp-alert" data-kod="${esc(u.kod)}"><span class="kp-alert-dot" aria-hidden="true"></span>
      <div><h3><span class="kp-tag">${esc(u.seviye)}. sınıf</span> ${esc(u.baslik)}</h3><p>${esc(u.detay)}</p>${gecmis}</div>
      <div class="kp-alert-actions">${detay}${aksiyon}</div></li>`;
  }

  function veriKalitesiKarti(d) {
    const q = d.veriKalitesi;
    const yuklenmemis = d.kademeler.reduce((a, k) => a + (k.veriDurumu.yuklenmemis || 0), 0);
    const eksik = d.kademeler.reduce((a, k) => a + (k.veriDurumu.eksikSonuc || 0), 0);
    const li = (sinif, baslik, acik) => `<li class="${sinif}"><div><strong>${baslik}</strong><span>${acik}</span></div></li>`;
    return `<article class="kp-card"><h2>Veri durumu</h2><p class="kp-card-sub">Kayıt ve deneme verisinin eksikleri</p>
      <ul class="kp-data-list">
        ${li(yuklenmemis ? 'kp-bad' : '', yuklenmemis ? `${yuklenmemis} deneme yüklenmemiş` : 'Yüklenmemiş deneme yok', 'Kayıtlı ama sonucu girilmemiş denemeler.')}
        ${li(eksik ? 'kp-warn' : '', eksik ? `${eksik} sonuçta ders bilgisi eksik` : 'Eksik sonuç yok', 'Bir dersin doğru/yanlış bilgisi olmayan sonuçlar.')}
        ${li(q.subesiz ? 'kp-warn' : '', q.subesiz ? `${sayi(q.subesiz)} öğrencinin şubesi yok` : 'Şubesiz öğrenci yok', 'Şubesi olmayan öğrenci kademe ve şube analizlerine girmez.')}
        ${li(q.velisiz ? 'kp-warn' : '', `${sayi(q.velisiz)} / ${sayi(q.ogrenci)} öğrencinin bağlı velisi yok`, 'Veli bildirimleri yalnızca hesabı bağlı velilere gider.')}
      </ul>
      <a class="kp-btn kp-btn-sm" href="/index.html?page=import">Veri girişine git</a>
      <a class="kp-btn kp-btn-sm" href="?okul=${ST.okulId}#veri" style="margin-left:6px">Veri Durumu ekranı</a></article>`;
  }

  function okulKpiSeridi(d) {
    const t = d.toplam || {};
    const son = d.sonDeneme;
    const katOran = son && son.katilim != null ? yuzde(son.katilim) : '–';
    const katAlt = son && son.katilan != null
      ? `${sayi(son.katilan)} / ${sayi(son.kayitli)} öğrenci · ${esc(son.seviye)}. sınıf`
      : 'Henüz katılım kaydı yok';
    const uyariSay = (d.uyarilar || []).length;
    return `<section class="kp-grid-kpi" aria-label="Okul geneli özet göstergeler">
      <article class="kp-card">
        <div class="kp-kpi-ust"><p class="kp-kpi-label">Kayıtlı öğrenci</p>
          <span class="kp-kpi-ikon kp-ik-navy" aria-hidden="true"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg></span>
        </div>
        <p class="kp-kpi-value">${sayi(t.ogrenci)}</p>
        <p class="kp-kpi-foot">${sayi(t.kademe)} kademe · ${sayi(t.sube)} aktif şube</p>
      </article>
      <article class="kp-card">
        <div class="kp-kpi-ust"><p class="kp-kpi-label">Değerlendirilen deneme</p>
          <span class="kp-kpi-ikon" aria-hidden="true"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg></span>
        </div>
        <p class="kp-kpi-value">${sayi(t.degerlendirilen)}</p>
        <p class="kp-kpi-foot">${son ? `Son: ${esc(son.ad)} (${trTarih(son.tarih)})` : 'Bu yıl henüz deneme değerlendirilmedi'}</p>
      </article>
      <article class="kp-card">
        <div class="kp-kpi-ust"><p class="kp-kpi-label">Son deneme katılımı</p>
          <span class="kp-kpi-ikon kp-ik-teal" aria-hidden="true"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg></span>
        </div>
        <p class="kp-kpi-value">${katOran}</p>
        <p class="kp-kpi-foot">${katAlt}</p>
      </article>
      <article class="kp-card">
        <div class="kp-kpi-ust"><p class="kp-kpi-label">Dikkat gerektiren durum</p>
          <span class="kp-kpi-ikon ${uyariSay ? 'kp-ik-amber' : 'kp-ik-teal'}" aria-hidden="true"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg></span>
        </div>
        <p class="kp-kpi-value">${sayi(uyariSay)}</p>
        <p class="kp-kpi-foot">${uyariSay ? 'Şube ve ders bazlı aksiyon önerileri hazır' : 'Tüm kademelerde göstergeler dengeli'}</p>
      </article>
    </section>`;
  }

  function kullanimOzetiKarti(d) {
    const u = d.kullanimOzeti;
    if (!u || !u.roller) return '';
    const r = u.roller;
    const toplamOgr = u.kayitliOgrenci || 0;
    const ogrYuzde = toplamOgr ? Math.min(100, Math.round((u.hesapliOgrenci / toplamOgr) * 100)) : 0;
    const veliYuzde = toplamOgr ? Math.min(100, Math.round((u.veliliOgrenci / toplamOgr) * 100)) : 0;
    const altMetin = (x) => u.sonGirisDestegi
      ? (x.son7Gun ? `Son 7 gün: ${sayi(x.son7Gun)} aktif` : (x.girisYapan ? `${sayi(x.girisYapan)} giriş yaptı` : 'Henüz giriş yok'))
      : 'Aktif hesap';
    return `<article class="kp-card">
      <h2>Okul kullanım ve hesap özeti</h2>
      <p class="kp-card-sub">Aktif öğretmen, öğrenci ve veli hesapları ile son giriş hareketliliği</p>
      <div class="kp-kullanim-roller">
        <div class="kp-rol-kutu"><small>Öğretmen</small><b>${sayi(r.ogretmen.aktif)}</b><span>${altMetin(r.ogretmen)}</span></div>
        <div class="kp-rol-kutu"><small>Öğrenci</small><b>${sayi(r.ogrenci.aktif)}</b><span>${altMetin(r.ogrenci)}</span></div>
        <div class="kp-rol-kutu"><small>Veli</small><b>${sayi(r.veli.aktif)}</b><span>${altMetin(r.veli)}</span></div>
      </div>
      <div class="kp-kapsam-satir">
        <div class="kp-kapsam-ust"><span>Öğrenci hesabı kapsaması</span><span>${sayi(u.hesapliOgrenci)} / ${sayi(toplamOgr)} (%${ogrYuzde})</span></div>
        <div class="kp-kapsam-cubuk"><span style="width:${ogrYuzde}%"></span></div>
      </div>
      <div class="kp-kapsam-satir" style="margin-bottom:14px">
        <div class="kp-kapsam-ust"><span>Veli bağlantısı kapsaması</span><span>${sayi(u.veliliOgrenci)} / ${sayi(toplamOgr)} (%${veliYuzde})</span></div>
        <div class="kp-kapsam-cubuk"><span class="kp-teal-fill" style="width:${veliYuzde}%"></span></div>
      </div>
      <a class="kp-btn kp-btn-sm kp-btn-primary" href="/index.html?page=users">Kullanıcıları yönet</a>
      <a class="kp-btn kp-btn-sm" href="/index.html?page=students" style="margin-left:6px">Öğrenci listesi</a>
    </article>`;
  }

  function ustAramaKutusu() {
    return `<div class="kp-ust-ara-wrap">
      <label class="kp-sr" for="kp-ara">Öğrenci ara</label>
      <span class="kp-ust-ara-ic" aria-hidden="true"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg></span>
      <input id="kp-ara" class="kp-ust-ara" type="search" placeholder="Öğrenci adı veya numarasıyla hızlı ara…" autocomplete="off">
      <div id="kp-ara-sonuc" class="kp-ara-acilir" aria-live="polite"></div>
    </div>`;
  }

  function aramaBagla() {
    const inp = $('#kp-ara');
    const kut = $('#kp-ara-sonuc');
    if (!inp || !kut) return;
    let t = null;
    let sira = 0;
    inp.addEventListener('input', () => {
      clearTimeout(t);
      t = setTimeout(async () => {
        const q = inp.value.trim();
        if (q.length < 2) { kut.innerHTML = ''; return; }
        const benim = ++sira;
        try {
          const r = await api(okulYolu(`/ogrenci-ara?q=${encodeURIComponent(q)}`));
          if (benim !== sira) return;
          kut.innerHTML = r.ogrenciler.length ? `<ul class="kp-ara-liste">${r.ogrenciler.map((o) => `<li>
              <div><strong><a href="/index.html?page=student-profile&studentId=${encodeURIComponent(o.id)}" style="color:inherit;text-decoration:underline">${esc(o.ad)}</a></strong><span>${esc(o.numara || '–')} · ${esc(o.sube || 'şubesiz')}</span></div>
              <div class="kp-ara-net">${o.denemeSayisi ? `son ${fmt(o.sonNet, 1)} net · ort. ${fmt(o.ortNet, 1)}` : 'sonuç yok'}</div>
              <div style="display:flex;gap:6px"><a class="kp-btn kp-btn-sm" href="/index.html?page=student-profile&studentId=${encodeURIComponent(o.id)}">Profili</a>${o.seviye && o.sube ? `<a class="kp-btn kp-btn-sm" href="${kademeLink(o.seviye, `sube/${encodeURIComponent(o.sube)}`)}">Şubesi</a>` : ''}</div></li>`).join('')}</ul>`
            : '<p class="kp-empty">Eşleşen öğrenci yok.</p>';
        } catch (e) { kut.innerHTML = `<p class="kp-info">${esc(e.message)}</p>`; }
      }, 220);
    });
    inp.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { kut.innerHTML = ''; inp.blur(); }
    });
    document.addEventListener('click', (e) => {
      const wrap = inp.closest('.kp-ust-ara-wrap');
      if (wrap && !wrap.contains(e.target)) kut.innerHTML = '';
    });
  }

  K.EKRANLAR.ana = async function () {
    const genelYol = okulYolu('/genel');
    if (!K.onbellekVar || !K.onbellekVar(genelYol)) K.iskelet();
    let d;
    try { d = await (K.apiHizli ? K.apiHizli(genelYol) : api(genelYol)); } catch (e) { K.hataCiz(e); return; }
    ST.kapsam = d.kapsam;
    ST.genel = d;
    const ilkSeviye = d.kademeler && d.kademeler[0] && d.kademeler[0].seviye;
    if (ilkSeviye && window.OkulMenu) {
      OkulMenu.kaydetCtx({ okulId: ST.okulId, seviye: ilkSeviye });
    }
    K.menuCiz();
    const t = d.toplam;
    const alt = `${sayi(t.ogrenci)} öğrenci · ${t.kademe} kademe · ${sayi(t.sube)} şube · ${t.degerlendirilen} deneme değerlendirildi`
      + (d.sonDeneme ? ` · son deneme ${esc(d.sonDeneme.ad)} (${esc(d.sonDeneme.seviye)}. sınıf, ${trTarih(d.sonDeneme.tarih)})` : '');
    const yetki = d.yetki;
    const uyarilar = yetki.analiz ? `<article class="kp-card"><h2>Dikkat gerektirenler${d.uyarilar.length ? ` <span class="kp-tag">${d.uyarilar.length}</span>` : ''}</h2>
        <p class="kp-card-sub">Tüm kademelerden en önemlileri · her kademenin tam listesi kendi ekranında</p>
        ${d.uyarilar.length ? `<ul class="kp-alerts">${d.uyarilar.slice(0, 6).map((u) => uyariSatiri(u, yetki)).join('')}</ul>` : '<p class="kp-empty">Bu yıl dikkat gerektiren bir durum yok.</p>'}</article>` : '';
    $('#kp-view').innerHTML = `<div class="kp-container">
      <header class="kp-head"><div>
        <p class="kp-eyebrow">${esc(d.okul.ad)} · ${esc(d.egitimYili)}</p>
        <h1>Okul Geneli</h1><p class="kp-sub">${alt}</p></div>
        <div class="kp-filters">${yetki.analiz ? ustAramaKutusu() : ''}${K.hizliIslemler()}</div></header>
      ${okulKpiSeridi(d)}
      ${d.kademeler.length ? '' : '<div class="kp-card kp-state"><h2>Henüz öğrenci ya da deneme yok</h2><p>Öğrenci ve deneme sonuçları eklendikçe bu sayfa kendiliğinden dolar.</p></div>'}
      <section aria-label="Sınıf kademeleri"><div class="kp-kademeler">${d.kademeler.map((k) => kademeKarti(k, yetki)).join('')}</div></section>
      <div class="kp-grid-2">${uyarilar || ''}<div style="display:flex;flex-direction:column;gap:16px">${kullanimOzetiKarti(d)}${veriKalitesiKarti(d)}</div></div>
      ${yetki.analiz ? '<p class="kp-note">LGS puanı katsayılı yaklaşık hesaptır ve yalnızca LGS türü denemelerde gösterilir.</p>' : ''}
    </div>`;
    document.title = `Okul Geneli · ${d.okul.ad}`;
    const mt = document.getElementById('kp-mobile-title');
    if (mt) mt.textContent = 'Okul Geneli';
    if (!K.IS_STANDALONE && window.App && document.getElementById('page-title')) {
      document.getElementById('page-title').innerHTML = `Okul Geneli <span>${esc(d.okul.ad)}</span>`;
    }
    aramaBagla();
    $('#kp-view').querySelectorAll('[data-genel-aksiyon]').forEach((b) => b.addEventListener('click', () => {
      const u = d.uyarilar.find((x) => x.anahtar === b.dataset.genelAksiyon);
      if (u && typeof window.KokpitAksiyon === 'function') window.KokpitAksiyon(u);
    }));
    // Arka planda varsayılan kademe ve şube verisini sessizce ısıt (8. sınıflar / Şubeler tıklanınca 0ms açılsın)
    if (K.apiHizli && K.onbellekVar && ST.okulId && d.kademeler && d.kademeler.length) {
      setTimeout(() => {
        const kademeYol = okulYolu(K.filtreQS());
        if (!K.onbellekVar(kademeYol)) {
          K.apiHizli(kademeYol).then((kd) => {
            if (kd && !ST.veri) {
              ST.veri = kd;
              ST.veriAnahtar = `${ST.okulId}${K.filtreQS()}`;
              K.menuCiz();
            }
          }).catch(() => { });
        }
      }, 90);
    }
  };
})();
