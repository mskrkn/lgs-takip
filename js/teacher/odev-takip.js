// Ödev Takip: öğrenci × ödev çizelgesi, özet kartları, dikkat listesi,
// haftalık ödev yapma oranı, PDF/Excel. Veri: GET /api/teacher/assignments/tracking
// (durum kuralları sunucuda, odev_takip.py). Ödev Merkezi'nin "📈 Ödev Takip"
// sekmesi OdevTakip.render(container) ile açar.
(function () {
  'use strict';

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const DURUM = {
    T: { ad: 'Tam', simge: '✓', cls: 'is-tam' },
    K: { ad: 'Kısmi', simge: '◐', cls: 'is-kismi' },
    Y: { ad: 'Yapmadı', simge: '✗', cls: 'is-yapmadi' },
    B: { ad: 'Bekliyor', simge: '⏳', cls: 'is-bekliyor' },
    M: { ad: 'Muaf', simge: '–', cls: 'is-muaf' },
  };

  let host = null;
  let data = null;
  const filtre = { cls: '', donem: 'donem', from: '', to: '', subject: '' };

  function iso(d) {
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  }
  function trTarih(s) {
    if (!s) return '';
    const [y, m, d] = String(s).slice(0, 10).split('-');
    return d && m ? `${d}.${m}` : '';
  }
  // Bu dönem: Eylül-Ocak 1. dönem, Şubat-Ağustos 2. dönem.
  function donemAraligi(tip) {
    const bugun = new Date();
    const y = bugun.getFullYear();
    const m = bugun.getMonth() + 1;
    if (tip === 'ay') return [iso(new Date(y, m - 1, 1)), iso(bugun)];
    if (tip === 'donem') {
      if (m >= 9) return [`${y}-09-01`, iso(bugun)];
      if (m === 1) return [`${y - 1}-09-01`, iso(bugun)];
      return [`${y}-02-01`, iso(bugun)];
    }
    if (tip === 'yil') return [m >= 9 ? `${y}-09-01` : `${y - 1}-09-01`, iso(bugun)];
    if (tip === 'ozel') return [filtre.from, filtre.to];
    return ['', ''];
  }
  function tone(p) {
    return p == null ? '' : p >= 70 ? 'is-good' : p >= 50 ? 'is-mid' : 'is-low';
  }
  function yuzde(p) {
    return p == null ? '–' : `%${p}`;
  }

  async function yukle() {
    const [from, to] = donemAraligi(filtre.donem);
    const q = new URLSearchParams();
    if (filtre.cls) q.set('class', filtre.cls);
    if (from) q.set('from', from);
    if (to) q.set('to', to);
    if (filtre.subject) q.set('subject', filtre.subject);
    const govde = host.querySelector('#ot-govde');
    if (govde) govde.innerHTML = '<div class="card"><p class="text-muted">Yükleniyor...</p></div>';
    try {
      const res = await fetch('/api/teacher/assignments/tracking?' + q.toString());
      const d = await res.json();
      if (!res.ok) throw new Error(d.error || 'Yüklenemedi.');
      data = d;
      filtre.cls = d.className || '';
      if (filtre.subject && !(d.subjects || []).includes(filtre.subject)) filtre.subject = '';
    } catch (e) {
      data = null;
      if (govde) govde.innerHTML = `<div class="card"><p class="text-muted">❌ ${esc(e.message)}</p></div>`;
      return;
    }
    ciz();
  }

  function filtreHtml() {
    const d = data || { classes: [], subjects: [] };
    const pill = (v, l) => `<button type="button" class="filter-pill ${filtre.donem === v ? 'active' : ''}" data-ot-donem="${v}">${l}</button>`;
    return `
      <div class="card ot-filtre">
        <div class="card-header ot-head">
          <h3 class="card-title"><span class="card-icon">📈</span> Ödev Takip</h3>
          <div class="ot-actions">
            <button type="button" class="btn btn-secondary btn-sm" data-ot-excel ${data && data.assignments.length ? '' : 'disabled'}>⬇️ Excel</button>
            <button type="button" class="btn btn-secondary btn-sm" data-ot-pdf ${data && data.assignments.length ? '' : 'disabled'}>⬇️ PDF</button>
          </div>
        </div>
        <div class="ot-filtre-satir">
          <label class="ot-alan"><span>Şube</span>
            <select class="form-control" data-ot-sinif>
              ${d.classes.length ? d.classes.map(c => `<option value="${esc(c.name)}" ${c.name === filtre.cls ? 'selected' : ''}>${esc(c.name)} (${c.count} ödev)</option>`).join('') : '<option value="">Ödev verilmiş şube yok</option>'}
            </select>
          </label>
          <label class="ot-alan"><span>Ders</span>
            <select class="form-control" data-ot-ders>
              <option value="">Tüm dersler</option>
              ${(d.subjects || []).map(s => `<option value="${esc(s)}" ${s === filtre.subject ? 'selected' : ''}>${esc(s)}</option>`).join('')}
            </select>
          </label>
          <div class="ot-alan"><span>Dönem</span>
            <div class="ot-pills">${pill('ay', 'Bu ay')}${pill('donem', 'Bu dönem')}${pill('yil', 'Bu yıl')}${pill('tumu', 'Tümü')}${pill('ozel', 'Özel')}</div>
          </div>
          ${filtre.donem === 'ozel' ? `
          <label class="ot-alan"><span>Başlangıç</span><input type="date" class="form-control" data-ot-from value="${esc(filtre.from)}"></label>
          <label class="ot-alan"><span>Bitiş</span><input type="date" class="form-control" data-ot-to value="${esc(filtre.to)}"></label>` : ''}
        </div>
      </div>`;
  }

  function kartlarHtml(oz) {
    const kart = (baslik, deger, alt, t) => `
      <div class="ot-kart">
        <div class="ot-kart-baslik">${baslik}</div>
        <div class="ot-kart-deger ${t || ''}">${deger}</div>
        <div class="ot-kart-alt">${alt}</div>
      </div>`;
    const teslim = oz.tam + oz.kismi;
    return `<div class="ot-kartlar">
      ${kart('Ödev yapma oranı', yuzde(oz.oran), `${oz.tam} tam · ${oz.kismi} kısmi · ${oz.yapmadi} yapmadı`, tone(oz.oran))}
      ${kart('Zamanında teslim', yuzde(oz.zamaninda), teslim ? `${teslim - oz.gec}/${teslim} teslim zamanında` : 'Henüz teslim yok', tone(oz.zamaninda))}
      ${kart('Ortalama başarı', yuzde(oz.basari), 'Cevaplanan sorularda doğru oranı', tone(oz.basari))}
      ${kart('Verilen ödev', String(oz.odevSayisi), `${oz.ogrenciSayisi} öğrenci${oz.bekliyor ? ` · ${oz.bekliyor} bekleyen` : ''}${oz.muaf ? ` · ${oz.muaf} muaf` : ''}`)}
    </div>`;
  }

  function dikkatHtml(list) {
    const ic = list.length ? `
      <div class="ot-dikkat-liste">
        ${list.map(s => `
          <div class="ot-dikkat">
            <div>
              <b>${esc(s.name)}</b> <span class="text-muted">${esc(s.no || '')}</span>
              <div class="ot-dikkat-neden">${s.nedenler.map(esc).join(' · ')}</div>
            </div>
            <button type="button" class="btn btn-secondary btn-sm" data-ot-veli="${s.id}" title="Mesaj sayfasını açar: öğrenciye mesaj, velisine bildirim (göndermeden önce düzenleyebilirsiniz)">✉️ Öğrenci + veliye bildir</button>
          </div>`).join('')}
      </div>
      ${list.length > 1 ? `<button type="button" class="btn btn-secondary btn-sm ot-hepsi" data-ot-veli-hepsi>✉️ Hepsine bildir (${list.length} öğrenci + velileri)</button>` : ''}`
      : '<p class="text-muted ot-bos">Son 3 ödevi yapmayan ya da ödev yapma oranı %50\'nin altında olan öğrenci yok. 👏</p>';
    return `
      <div class="card ot-yari">
        <div class="card-header"><h4 class="card-title">⚠️ Dikkat edilmesi gerekenler</h4></div>
        ${ic}
      </div>`;
  }

  // Haftalık ödev yapma oranı: tek seri, tek renk; çubuğun üstünde değer,
  // fareyle üzerine gelince hafta + oran. Haftalar ödevin son teslim haftası.
  function haftalikHtml(weekly) {
    let ic;
    if (!weekly.length) {
      ic = '<p class="text-muted ot-bos">Son tarihi geçmiş ödev olunca haftalık oran burada görünür.</p>';
    } else {
      const son = weekly.slice(-12);
      ic = `
        <div class="ot-grafik ${son.length > 6 ? 'is-sik' : ''}" role="img" aria-label="Haftalara göre ödev yapma oranı">
          ${[100, 50, 0].map(v => `<div class="ot-izgara" style="bottom:${v}%"><span>%${v}</span></div>`).join('')}
          <div class="ot-cubuklar">
            ${son.map(w => `
              <div class="ot-cubuk-sutun" title="${esc(trTarih(w.hafta))} haftası: %${w.oran}">
                <div class="ot-cubuk-deger">%${w.oran}</div>
                <div class="ot-cubuk" style="height:${Math.max(2, w.oran)}%"></div>
                <div class="ot-cubuk-etiket">${esc(trTarih(w.hafta))}</div>
              </div>`).join('')}
          </div>
        </div>
        <details class="ot-tablo-gorunum"><summary>Tablo olarak göster</summary>
          <table class="ot-mini"><tr><th>Hafta (pazartesi)</th><th>Ödev yapma oranı</th></tr>
            ${son.map(w => `<tr><td>${esc(trTarih(w.hafta))}</td><td>%${w.oran}</td></tr>`).join('')}
          </table>
        </details>`;
    }
    return `
      <div class="card ot-yari">
        <div class="card-header"><h4 class="card-title">📅 Haftalara göre ödev yapma oranı</h4></div>
        ${ic}
      </div>`;
  }

  function hucreHtml(c, si, ai) {
    const d = DURUM[c.d];
    const kontrol = data.assignments[ai].type === 'checklist';
    // Tam: o ödevdeki başarı; kısmi: kaç sorunun cevaplandığı (başarı ipucunda).
    // Kontrol listesinde soru/başarı yok: yalnız simge.
    const metin = kontrol ? d.simge : c.d === 'T' ? (c.b == null ? d.simge : `%${c.b}`) : c.d === 'K' ? `${c.c}/${c.s}` : d.simge;
    const ad = kontrol && c.d === 'B' ? 'Kontrol edilmedi' : d.ad;
    const ipucu = `${ad}${c.g ? ' · geç teslim' : ''}${c.s ? ` · ${c.c}/${c.s} soru` : ''}${c.b != null ? ` · başarı %${c.b}` : ''}${c.n ? ` · not: ${c.n}` : ''}`;
    return `<td class="ot-hucre ${d.cls}${c.g ? ' is-gec' : ''}" data-ot-hucre="${si}:${ai}" title="${esc(ipucu)}" tabindex="0">
      <span class="ot-simge" aria-hidden="true">${!kontrol && (c.d === 'T' || c.d === 'K') ? d.simge : ''}</span>${esc(metin)}${c.g ? '<span class="ot-gec" aria-label="geç">⏰</span>' : ''}${c.n ? '<span class="ot-gec" aria-label="not var">✎</span>' : ''}</td>`;
  }

  function cizelgeHtml() {
    const A = data.assignments;
    const S = data.students;
    const tipAd = { manual: 'Manuel', auto: 'Otomatik', smart: 'Akıllı', checklist: 'Kontrol listesi' };
    return `
      <div class="card ot-cizelge-kart">
        <div class="card-header ot-head">
          <h4 class="card-title">🗂️ Öğrenci × ödev çizelgesi</h4>
          <div class="ot-lejant">
            ${['T', 'K', 'Y', 'B', 'M'].map(k => `<span class="ot-lejant-oge"><span class="ot-lejant-kutu ${DURUM[k].cls}">${DURUM[k].simge}</span>${DURUM[k].ad}</span>`).join('')}
            <span class="ot-lejant-oge">⏰ Geç</span>
          </div>
        </div>
        ${data.truncated ? '<p class="text-muted ot-not">Seçili aralıkta çok ödev var; en yeni 60 ödev gösteriliyor. Dönemi daraltabilirsiniz.</p>' : ''}
        <p class="text-muted ot-not">Hücreye tıklayarak sonuçları açabilir ya da öğrenciyi o ödevden muaf tutabilirsiniz. Tam hücrelerde o ödevdeki başarı, kısmi hücrelerde cevaplanan soru sayısı yazar.</p>
        <div class="ot-cizelge-kaydir">
          <table class="ot-cizelge">
            <thead><tr>
              <th class="ot-yapis ot-no">No</th><th class="ot-yapis ot-ad">Öğrenci</th>
              ${A.map(a => `<th class="ot-odev-bas" title="${esc(a.title)}${a.subject ? ' · ' + esc(a.subject) : ''} · ${esc(tipAd[a.type] || '')}${a.dueDate ? ' · son tarih ' + esc(trTarih(a.dueDate)) : ''}">
                <div class="ot-odev-ad">${a.type === 'checklist' ? '✅ ' : ''}${esc(a.title)}</div><div class="ot-odev-tarih">${esc(trTarih(a.dueDate || a.createdAt))}${a.acik ? ' · açık' : ''}</div>${a.kontrolBekleyen ? `<div class="ot-kontrol-bekliyor" title="Son tarihi geçti, ${a.kontrolBekleyen} öğrenci henüz işaretlenmedi">${a.kontrolBekleyen} kontrol bekliyor</div>` : ''}</th>`).join('')}
              <th class="ot-ozet-bas">Yapma</th><th class="ot-ozet-bas">Başarı</th>
            </tr></thead>
            <tbody>
              ${S.map((s, si) => `<tr class="${s.son3 ? 'is-uyari' : ''}">
                <td class="ot-yapis ot-no">${esc(s.no || '')}</td>
                <td class="ot-yapis ot-ad" title="${esc(s.name)}">${esc(s.name)}</td>
                ${s.cells.map((c, ai) => hucreHtml(c, si, ai)).join('')}
                <td class="ot-ozet"><span class="ar-pct ${tone(s.oran)}">${yuzde(s.oran)}</span></td>
                <td class="ot-ozet">${yuzde(s.basari)}</td>
              </tr>`).join('')}
            </tbody>
            <tfoot><tr>
              <th class="ot-yapis ot-no"></th><th class="ot-yapis ot-ad">Ödev yapma</th>
              ${A.map(a => `<td class="ot-ozet" title="${a.tam} tam · ${a.kismi} kısmi · ${a.yapmadi} yapmadı${a.bekliyor ? ` · ${a.bekliyor} bekliyor` : ''}${a.muaf ? ` · ${a.muaf} muaf` : ''}">${a.oran == null ? '<span class="text-muted">–</span>' : `<span class="ar-pct ${tone(a.oran)}">%${a.oran}</span>`}</td>`).join('')}
              <td class="ot-ozet"><b>${yuzde(data.summary.oran)}</b></td><td class="ot-ozet"><b>${yuzde(data.summary.basari)}</b></td>
            </tr></tfoot>
          </table>
        </div>
      </div>`;
  }

  function ciz() {
    host.innerHTML = filtreHtml() + '<div id="ot-govde"></div>';
    const govde = host.querySelector('#ot-govde');
    if (!data || !data.classes.length) {
      govde.innerHTML = '<div class="card"><p class="text-muted">Henüz yayınlanmış ödeviniz yok. Ödev verdikçe takip çizelgesi burada oluşur.</p></div>';
      return;
    }
    if (!data.assignments.length) {
      govde.innerHTML = '<div class="card"><p class="text-muted">Bu şubede seçili dönem ve derste ödev yok. Dönemi "Tümü" yapmayı deneyin.</p></div>';
      return;
    }
    govde.innerHTML = kartlarHtml(data.summary)
      + `<div class="ot-ikili">${dikkatHtml(data.attention)}${haftalikHtml(data.weekly)}</div>`
      + cizelgeHtml();
  }

  // ---------- Hücre menüsü: sonuçları aç / muaf ----------
  function menuKapat() {
    const m = document.getElementById('ot-menu');
    if (m) m.remove();
  }
  function menuAc(td) {
    menuKapat();
    const [si, ai] = td.dataset.otHucre.split(':').map(Number);
    const s = data.students[si];
    const a = data.assignments[ai];
    const c = s.cells[ai];
    const m = document.createElement('div');
    m.id = 'ot-menu';
    m.className = 'ot-menu';
    const kontrol = a.type === 'checklist';
    const isaret = { T: 'tam', K: 'kismi', Y: 'yapmadi', M: 'muaf' }[c.d] || null;
    const durumAd = kontrol && c.d === 'B' ? 'Kontrol edilmedi' : DURUM[c.d].ad;
    m.innerHTML = `
      <div class="ot-menu-bas"><b>${esc(s.name)}</b><br><span class="text-muted">${esc(a.title)}</span></div>
      <div class="ot-menu-durum">${DURUM[c.d].simge} ${durumAd}${c.g ? ' · ⏰ geç' : ''}${c.s ? ` · ${c.c}/${c.s} soru` : ''}${c.n ? `<br>✎ ${esc(c.n)}` : ''}</div>
      ${kontrol
        ? `${[['tam', '✓ Tam'], ['kismi', '◐ Kısmi'], ['yapmadi', '✗ Yapmadı'], ['muaf', '– Muaf']].filter(([v]) => v !== isaret)
          .map(([v, l]) => `<button type="button" data-ot-isaret="${a.id}:${s.id}:${v}">${l} olarak işaretle</button>`).join('')}
           ${isaret ? `<button type="button" data-ot-isaret="${a.id}:${s.id}:">↩️ İşareti kaldır</button>` : ''}
           <button type="button" data-ot-sonuc="${a.id}">✅ Kontrol listesini aç</button>`
        : `<button type="button" data-ot-sonuc="${a.id}">📊 Ödevin sonuçlarını aç</button>
           ${c.d === 'M'
          ? `<button type="button" data-ot-muaf="${a.id}:${s.id}:0">↩️ Muafı kaldır</button>`
          : `<button type="button" data-ot-muaf="${a.id}:${s.id}:1">➖ Bu ödevden muaf tut</button>`}`}`;
    document.body.appendChild(m);
    const r = td.getBoundingClientRect();
    const w = m.offsetWidth;
    m.style.top = `${window.scrollY + r.bottom + 4}px`;
    m.style.left = `${Math.max(8, Math.min(window.scrollX + r.left, window.scrollX + document.documentElement.clientWidth - w - 8))}px`;
  }

  async function muafAyarla(aid, sid, muaf, btn) {
    return isaretle(aid, sid, muaf ? 'muaf' : null, btn);
  }
  // Kontrol listesinde notu korumak için mevcut not da gönderilir.
  async function isaretle(aid, sid, status, btn) {
    btn.disabled = true;
    const si = data.students.findIndex(s => s.id === sid);
    const ai = data.assignments.findIndex(a => a.id === aid);
    const notu = si >= 0 && ai >= 0 ? (data.students[si].cells[ai].n || '') : '';
    try {
      const res = await fetch(`/api/teacher/assignments/${aid}/student-status`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ studentId: sid, status, note: notu }),
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.error || 'Kaydedilemedi.');
      menuKapat();
      await yukle();
    } catch (e) {
      btn.disabled = false;
      alert(e.message);
    }
  }

  function sonuclariAc(aid) {
    menuKapat();
    if (typeof window.switchAssignmentsTab === 'function') window.switchAssignmentsTab('list');
    if (typeof window.viewAssignmentResults === 'function') window.viewAssignmentResults(aid);
  }

  function veliyeBildir(ids) {
    if (typeof window.openTargetedMessageForStudents !== 'function') return;
    window.openTargetedMessageForStudents({
      className: data.className,
      studentIds: ids,
      notifyParents: true,
      text: 'Merhaba, ödev takibinde son ödevlerini yapmadığını görüyorum. Ödevlerini düzenli ve zamanında yapmanı bekliyorum; takıldığın sorular olursa derste birlikte çözebiliriz. (Bu mesaj velinize de iletilmiştir.)',
    });
  }

  // ---------- Dışa aktarma ----------
  function tabloSatirlari() {
    const A = data.assignments;
    const kol = ['No', 'Öğrenci', ...A.map(a => `${a.title} (${trTarih(a.dueDate || a.createdAt)})`), 'Ödev yapma', 'Başarı'];
    const hucre = (c, ai) => {
      const d = DURUM[c.d];
      if (A[ai].type === 'checklist') return c.d === 'B' ? 'Kontrol edilmedi' : `${d.ad}${c.n ? ' (' + c.n + ')' : ''}`;
      const b = c.d === 'T' && c.b != null ? ` %${c.b}` : c.d === 'K' ? ` ${c.c}/${c.s}` : '';
      return `${d.ad}${b}${c.g ? ' (geç)' : ''}`;
    };
    const satir = data.students.map(s => [s.no || '', s.name, ...s.cells.map(hucre), yuzde(s.oran), yuzde(s.basari)]);
    satir.push(['', 'Ödev yapma', ...A.map(a => yuzde(a.oran)), yuzde(data.summary.oran), yuzde(data.summary.basari)]);
    return { kol, satir };
  }
  function baslik() {
    const [from, to] = donemAraligi(filtre.donem);
    const tam = (s) => (s ? `${trTarih(s)}.${String(s).slice(0, 4)}` : '…');
    const aralik = from || to ? `${tam(from)} – ${tam(to)}` : 'Tüm zamanlar';
    return { title: `${data.className} Ödev Takip`, subtitle: `${aralik}${filtre.subject ? ' · ' + filtre.subject : ''}` };
  }
  function dosyaAdi(uz) {
    return `odev-takip-${data.className}-${iso(new Date())}.${uz}`.replace(/[\\/:*?"<>|\s]+/g, '-');
  }
  function excelIndir() {
    const { kol, satir } = tabloSatirlari();
    const b = baslik();
    const rows = [[b.title], [b.subtitle], [], kol, ...satir];
    const body = rows.map(r => r.map(v => {
      const s = v == null ? '' : String(v);
      return /[";\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    }).join(';')).join('\r\n');
    const blob = new Blob(['﻿' + body], { type: 'text/csv;charset=utf-8' });
    indir(blob, dosyaAdi('csv'));
  }
  async function pdfIndir(btn) {
    let { kol, satir } = tabloSatirlari();
    const notes = [];
    // PDF en fazla 40 sütun: 2 kimlik + 2 özet + 36 ödev.
    if (kol.length > 40) {
      const fazla = kol.length - 40;
      kol = [kol[0], kol[1], ...kol.slice(2 + fazla)];
      satir = satir.map(r => [r[0], r[1], ...r.slice(2 + fazla)]);
      notes.push(`Sayfaya sığması için en eski ${fazla} ödev PDF'e alınmadı; Excel çıktısında hepsi var.`);
    }
    const oz = data.summary;
    notes.push(`Ödev yapma oranı ${yuzde(oz.oran)} · zamanında teslim ${yuzde(oz.zamaninda)} · ortalama başarı ${yuzde(oz.basari)}.`);
    notes.push('Ödev yapma oranı: (tam + kısmi/2) / (tam + kısmi + yapmadı). Muaf ve son tarihi gelmemiş ödevler sayılmaz.');
    const etiket = btn.textContent;
    btn.disabled = true;
    btn.textContent = '⏳ Hazırlanıyor...';
    try {
      const res = await fetch('/api/teacher/table-pdf', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...baslik(), columns: kol, rows: satir, notes }),
      });
      if (!res.ok) {
        let msg = 'PDF oluşturulamadı.';
        try { msg = (await res.json()).error || msg; } catch (_) { /* json değil */ }
        throw new Error(msg);
      }
      indir(await res.blob(), dosyaAdi('pdf'));
    } catch (e) {
      alert(e.message);
    } finally {
      btn.disabled = false;
      btn.textContent = etiket;
    }
  }
  function indir(blob, ad) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = ad;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  // ---------- Olaylar ----------
  function bagla() {
    host.addEventListener('change', (e) => {
      const t = e.target;
      if (t.matches('[data-ot-sinif]')) { filtre.cls = t.value; filtre.subject = ''; yukle(); }
      else if (t.matches('[data-ot-ders]')) { filtre.subject = t.value; yukle(); }
      else if (t.matches('[data-ot-from]')) { filtre.from = t.value; yukle(); }
      else if (t.matches('[data-ot-to]')) { filtre.to = t.value; yukle(); }
    });
    host.addEventListener('click', (e) => {
      const t = e.target.closest('button, [data-ot-hucre]');
      if (!t) return;
      if (t.dataset.otDonem) {
        filtre.donem = t.dataset.otDonem;
        if (filtre.donem === 'ozel' && !filtre.from) [filtre.from, filtre.to] = donemAraligi('donem');
        yukle();
      } else if (t.dataset.otHucre) {
        e.stopPropagation();
        menuAc(t);
      } else if (t.dataset.otVeli) {
        veliyeBildir([Number(t.dataset.otVeli)]);
      } else if (t.hasAttribute('data-ot-veli-hepsi')) {
        veliyeBildir(data.attention.map(x => x.id));
      } else if (t.hasAttribute('data-ot-excel')) {
        excelIndir();
      } else if (t.hasAttribute('data-ot-pdf')) {
        pdfIndir(t);
      }
    });
    host.addEventListener('keydown', (e) => {
      if ((e.key === 'Enter' || e.key === ' ') && e.target.dataset && e.target.dataset.otHucre) {
        e.preventDefault();
        menuAc(e.target);
      }
    });
  }

  document.addEventListener('click', (e) => {
    const m = document.getElementById('ot-menu');
    if (!m) return;
    const b = e.target.closest('#ot-menu button');
    if (b && b.dataset.otSonuc) { sonuclariAc(Number(b.dataset.otSonuc)); return; }
    if (b && b.dataset.otMuaf) {
      const [aid, sid, on] = b.dataset.otMuaf.split(':').map(Number);
      muafAyarla(aid, sid, on === 1, b);
      return;
    }
    if (b && 'otIsaret' in b.dataset) {
      const [aid, sid, v] = b.dataset.otIsaret.split(':');
      isaretle(Number(aid), Number(sid), v || null, b);
      return;
    }
    if (!e.target.closest('#ot-menu')) menuKapat();
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') menuKapat(); });
  window.addEventListener('resize', menuKapat);

  window.OdevTakip = {
    render(container) {
      if (host !== container) {
        host = container;
        bagla();
      }
      yukle();
    },
  };
})();
