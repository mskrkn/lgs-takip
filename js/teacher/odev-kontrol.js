// Kontrol listesi ödevi işaretleme ekranı (Ödev Takip Faz 3). Ödev Merkezi'nde
// "✅ Kontrol et" -> viewAssignmentResults (ogretmen.js) sonuç verisi gelince
// ödev türü 'checklist' ise OdevKontrol.render(card, data) çağrılır.
// Kayıt: POST /api/teacher/assignments/<id>/checks (yalnız değişenler).
(function () {
  'use strict';

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const SECENEK = [
    ['tam', '✓', 'Tam'],
    ['kismi', '◐', 'Kısmi'],
    ['yapmadi', '✗', 'Yapmadı'],
    ['muaf', '–', 'Muaf'],
  ];
  const AD = { tam: 'Tam', kismi: 'Kısmi', yapmadi: 'Yapmadı', muaf: 'Muaf' };

  let st = null; // {id, data, card, durum:{sid:{status,note}}, ilk:{sid:{status,note}}}

  function anahtar(sid) { return String(sid); }

  function render(card, data, id) {
    // Ödev Takip çizelgesiyle aynı sıra: okul numarası
    const no = (s) => { const n = parseInt(s.schoolNumber, 10); return Number.isNaN(n) ? Infinity : n; };
    data.students.sort((a, b) => no(a) - no(b) || String(a.schoolNumber || '').localeCompare(String(b.schoolNumber || ''), 'tr'));
    const durum = {};
    const ilk = {};
    data.students.forEach(s => {
      const c = (data.checks || {})[anahtar(s.studentId)] || { status: null, note: '' };
      durum[anahtar(s.studentId)] = { status: c.status || null, note: c.note || '' };
      ilk[anahtar(s.studentId)] = { status: c.status || null, note: c.note || '' };
    });
    st = { id, data, card, durum, ilk };
    ciz();
  }

  function degisenler() {
    return Object.keys(st.durum).filter(k => st.durum[k].status !== st.ilk[k].status
      || (st.durum[k].status && st.durum[k].note.trim() !== st.ilk[k].note.trim()));
  }

  function ozetHtml() {
    const say = { tam: 0, kismi: 0, yapmadi: 0, muaf: 0, yok: 0 };
    Object.values(st.durum).forEach(d => { say[d.status || 'yok']++; });
    const toplam = st.data.students.length;
    return `<span><b>${toplam - say.yok}/${toplam}</b> öğrenci işaretlendi</span>
      <span class="text-muted">✓ ${say.tam} tam · ◐ ${say.kismi} kısmi · ✗ ${say.yapmadi} yapmadı · – ${say.muaf} muaf</span>`;
  }

  function satirHtml(s) {
    const k = anahtar(s.studentId);
    const d = st.durum[k];
    const deg = degisenler().includes(k);
    return `
      <tr data-ok-sid="${k}" class="${deg ? 'is-changed' : ''}">
        <td class="ok-no">${esc(s.schoolNumber || '')}</td>
        <td class="ok-ad">${esc(s.firstName + ' ' + s.lastName)}</td>
        <td>
          <div class="ok-secim" role="radiogroup" aria-label="${esc(s.firstName + ' ' + s.lastName)} durumu">
            ${SECENEK.map(([v, simge, ad]) => `<button type="button" role="radio" aria-checked="${d.status === v}" class="ok-btn ok-${v} ${d.status === v ? 'active' : ''}" data-ok-durum="${v}" title="${ad}${d.status === v ? ' (kaldırmak için tekrar tıklayın)' : ''}"><span aria-hidden="true">${simge}</span> ${ad}</button>`).join('')}
          </div>
        </td>
        <td><input type="text" class="form-control ok-not" maxlength="200" placeholder="${d.status ? 'Not (öğrenci ve veli görür)' : 'Önce durum seçin'}" value="${esc(d.note)}" ${d.status ? '' : 'disabled'}></td>
      </tr>`;
  }

  function ciz() {
    const a = st.data.assignment;
    st.card.innerHTML = `
      <div class="card mt-2 ok-kart" id="ok-card">
        <div class="card-header ar-head">
          <h3 class="card-title"><span class="card-icon">✅</span> "${esc(a.title)}" Kontrol Listesi</h3>
          <div class="ar-actions">
            <button type="button" class="btn btn-secondary btn-sm" data-ok-kalan="tam" title="Henüz işaretlenmemiş öğrencileri Tam yapar">✓ Kalanları Tam yap</button>
            <button type="button" class="btn btn-secondary btn-sm" data-ok-kalan="yapmadi" title="Henüz işaretlenmemiş öğrencileri Yapmadı yapar">✗ Kalanları Yapmadı yap</button>
          </div>
        </div>
        ${a.description ? `<p class="text-muted ok-aciklama">${esc(a.description)}</p>` : ''}
        <div class="ar-summary" id="ok-ozet">${ozetHtml()}</div>
        <div class="table-wrapper"><table class="ok-tablo">
          <tr><th>No</th><th>Öğrenci</th><th>Durum</th><th>Not</th></tr>
          ${st.data.students.map(satirHtml).join('')}
        </table></div>
        <div class="ok-alt">
          <span id="ok-status" class="text-muted"></span>
          <button type="button" class="btn btn-primary btn-sm" data-ok-kaydet>💾 Kaydet</button>
        </div>
      </div>`;
    bagla();
    durumYaz();
  }

  function durumYaz(msg) {
    const n = degisenler().length;
    const el = st.card.querySelector('#ok-status');
    if (el) el.textContent = msg || (n ? `${n} öğrencide kaydedilmemiş değişiklik var` : '');
    const oz = st.card.querySelector('#ok-ozet');
    if (oz) oz.innerHTML = ozetHtml();
  }

  function satirYenile(k) {
    const s = st.data.students.find(x => anahtar(x.studentId) === k);
    const tr = st.card.querySelector(`tr[data-ok-sid="${k}"]`);
    if (!s || !tr) return;
    const tmp = document.createElement('tbody');
    tmp.innerHTML = satirHtml(s);
    tr.replaceWith(tmp.firstElementChild);
  }

  function bagla() {
    const kart = st.card.querySelector('#ok-card');
    kart.addEventListener('click', (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      if (b.dataset.okDurum) {
        const k = b.closest('tr').dataset.okSid;
        const d = st.durum[k];
        d.status = d.status === b.dataset.okDurum ? null : b.dataset.okDurum;
        satirYenile(k);
        durumYaz();
      } else if (b.dataset.okKalan) {
        Object.keys(st.durum).forEach(k => {
          if (!st.durum[k].status) { st.durum[k].status = b.dataset.okKalan; satirYenile(k); }
        });
        durumYaz();
      } else if (b.hasAttribute('data-ok-kaydet')) {
        kaydet(b);
      }
    });
    kart.addEventListener('input', (e) => {
      if (!e.target.classList.contains('ok-not')) return;
      const k = e.target.closest('tr').dataset.okSid;
      st.durum[k].note = e.target.value;
      e.target.closest('tr').classList.toggle('is-changed', degisenler().includes(k));
      durumYaz();
    });
  }

  async function kaydet(btn) {
    const ks = degisenler();
    if (!ks.length) { durumYaz('Değişiklik yok.'); return; }
    btn.disabled = true;
    durumYaz('Kaydediliyor…');
    try {
      const res = await fetch(`/api/teacher/assignments/${st.id}/checks`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ entries: ks.map(k => ({ studentId: Number(k), status: st.durum[k].status, note: st.durum[k].status ? st.durum[k].note : '' })) }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || 'Kaydedilemedi.');
      ks.forEach(k => { st.ilk[k] = { status: st.durum[k].status, note: st.durum[k].status ? st.durum[k].note : '' }; });
      ks.forEach(satirYenile);
      durumYaz(`✅ ${ks.length} öğrencinin durumu kaydedildi.`);
    } catch (err) {
      durumYaz('❌ ' + err.message);
    } finally {
      btn.disabled = false;
    }
  }

  // Sayfadan ayrılırken kaydedilmemiş işaret uyarısı
  window.addEventListener('beforeunload', (e) => {
    if (st && document.body.contains(st.card) && st.card.querySelector('#ok-card') && degisenler().length) {
      e.preventDefault();
      e.returnValue = '';
    }
  });

  window.OdevKontrol = { render, AD };
})();
