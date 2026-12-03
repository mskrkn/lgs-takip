// Ödev yazdırma / PDF sayfası: /odev-yazdir.html?id=<ödev id>
// Veri: GET /api/teacher/assignments/<id>/print. Öğrenci kâğıdı, cevap
// tablosu ve cevap anahtarı üretir; A/B kitapçığında B aynı soruların
// ödeve özgü sabit (tohumlu) karışık sırasıdır, yani her yazdırmada aynı çıkar.
(function () {
  'use strict';

  const DIFF = { kolay: 'Kolay', orta: 'Orta', zor: 'Zor' };
  const MODE = { manual: 'Manuel', auto: 'Otomatik', smart: 'Kişiye özel' };
  let DATA = null;

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function trDate(iso) {
    if (!iso) return '';
    const d = new Date(iso.length <= 10 ? iso + 'T00:00:00' : iso);
    return isNaN(d) ? iso : d.toLocaleDateString('tr-TR', { day: '2-digit', month: 'long', year: 'numeric' });
  }

  // Ödeve özgü sabit karıştırma (mulberry32): B kitapçığı her yazdırmada aynı.
  function seededShuffle(arr, seed) {
    let t = seed >>> 0;
    const rnd = () => {
      t += 0x6D2B79F5;
      let r = Math.imul(t ^ (t >>> 15), 1 | t);
      r ^= r + Math.imul(r ^ (r >>> 7), 61 | r);
      return ((r ^ (r >>> 14)) >>> 0) / 4294967296;
    };
    const out = arr.slice();
    for (let i = out.length - 1; i > 0; i--) {
      const j = Math.floor(rnd() * (i + 1));
      [out[i], out[j]] = [out[j], out[i]];
    }
    return out;
  }

  // B kitapçığı: hiçbir soru A'daki yerinde kalmasın ve A'daki ardışık soru
  // çiftleri olabildiğince bozulsun (yan yana oturan öğrenci için). Uygun sıra
  // bulunana kadar tohum ilerletilir; yine sabit olduğundan her baskıda aynıdır.
  function bookletOrder(arr, seed) {
    if (arr.length < 2) return arr.slice();
    const pairs = new Set(arr.slice(1).map((q, i) => arr[i].value + '>' + q.value));
    let best = null;
    let bestScore = Infinity;
    for (let k = 0; k < 400; k++) {
      const cand = seededShuffle(arr, seed + k * 101);
      const fixed = cand.filter((q, i) => q === arr[i]).length;
      const kept = cand.slice(1).filter((q, i) => pairs.has(cand[i].value + '>' + q.value)).length;
      const score = fixed * 10 + kept;
      if (score < bestScore) { best = cand; bestScore = score; }
      if (score === 0) break;
    }
    return best;
  }

  function opts() {
    return {
      cols: document.getElementById('opt-cols').value,
      size: document.getElementById('opt-size').value,
      booklet: document.getElementById('opt-booklet').value,
      grid: document.getElementById('opt-grid').checked,
      key: document.getElementById('opt-key').checked,
      meta: document.getElementById('opt-meta').checked,
      qr: document.getElementById('opt-qr').checked,
    };
  }

  function headerHtml(sheetLabel, studentName, schoolNumber) {
    const a = DATA.assignment;
    const sc = DATA.school;
    const logo = sc.logoUrl ? `<img class="pr-logo" src="${esc(sc.logoUrl)}" alt="" onerror="this.remove()">` : '';
    const meta = [
      `<span><b>Sınıf:</b> ${esc(a.className)}</span>`,
      `<span><b>Tarih:</b> ${esc(trDate(a.createdAt))}</span>`,
      a.dueDate ? `<span><b>Son teslim:</b> ${esc(trDate(a.dueDate))}</span>` : '',
      DATA.teacherName ? `<span><b>Öğretmen:</b> ${esc(DATA.teacherName)}</span>` : '',
      sheetLabel ? `<span class="pr-booklet">${esc(sheetLabel)}</span>` : '',
    ].filter(Boolean).join('');
    const who = studentName
      ? `<div class="pr-student"><span><b>Ad Soyad:</b> ${esc(studentName)}</span><span><b>No:</b> ${esc(schoolNumber || '')}</span></div>`
      : `<div class="pr-student"><span><b>Ad Soyad:</b> <i class="pr-line"></i></span><span><b>No:</b> <i class="pr-line pr-line-short"></i></span></div>`;
    return `
      <header class="pr-head">
        <div class="pr-head-top">
          ${logo}
          <div class="pr-head-text">
            <div class="pr-school">${esc(sc.name)}</div>
            <h1 class="pr-title">${esc(a.title)}</h1>
          </div>
          ${opts().qr ? `<div class="pr-qr"><img src="/api/teacher/assignments/${a.id}/qr.svg" alt="" onerror="this.parentNode.remove()"><span>Cevaplarını telefondan gir</span></div>` : ''}
        </div>
        <div class="pr-meta">${meta}</div>
        ${who}
        ${a.description ? `<p class="pr-desc">${esc(a.description)}</p>` : ''}
      </header>`;
  }

  // Baskı kartının kâğıt genişliği sabittir (yazı puntosu bundan çıkar), bu yüzden
  // sütuna yalnızca dar kart, sayfa genişliğine yalnızca geniş kart konur.
  function questionHtml(q, no, o, wide) {
    const card = q.print && (wide ? q.print.genis : q.print.dar);
    let body;
    if (card) {
      // Kart yüklenemezse normal görsele düşülür.
      const eski = q.imageUrl ? ` data-fallback="${esc(q.imageUrl)}"` : '';
      body = `<img class="pr-q-card" src="${esc(card.url)}" width="${card.w}" height="${card.h}" alt="Soru ${no}" loading="eager" data-wait="1"${eski}>`;
    } else if (q.imageUrl) {
      body = `<img class="pr-q-img" src="${esc(q.imageUrl)}" alt="Soru ${no}" loading="eager" data-wait="1">`;
    } else if (q.questionText) {
      body = `<div class="pr-q-text">${esc(q.questionText)}</div>`;
    } else {
      body = `<div class="pr-q-missing">Bu soru artık havuzda değil (${esc(q.displayCode)}).</div>`;
    }
    const meta = o.meta && (q.kazanimKodu || q.topicName)
      ? `<div class="pr-q-meta">${esc(q.kazanimKodu || '')}${q.kazanimAdi ? ' ' + esc(q.kazanimAdi) : (q.topicName ? ' ' + esc(q.topicName) : '')}</div>` : '';
    return `<li class="pr-q${wide ? ' pr-q-wide' : ''}"><span class="pr-q-no">${no}</span><div class="pr-q-body">${body}${meta}</div></li>`;
  }

  // Soru SIRASI korunur (öğrencinin ekranı, QR ve öğretmenin cevap tablosu aynı
  // sırayı kullanır). Art arda iki dar soru yan yana, geniş soru tek başına satır
  // olur; yanına eş bulamayan dar soru boş yarım sütun bırakmamak için geniş basılır.
  function questionsHtml(questions, o) {
    if (o.cols === '1') {
      return `<ol class="pr-questions">${questions.map((q, i) => questionHtml(q, i + 1, o, true)).join('')}</ol>`;
    }
    const narrow = q => (q.print ? !!q.print.dar : true);
    let html = '';
    for (let i = 0; i < questions.length; i++) {
      const q = questions[i];
      const next = questions[i + 1];
      if (narrow(q) && next && narrow(next)) {
        html += `<li class="pr-row"><ol class="pr-pair">${questionHtml(q, i + 1, o, false)}${questionHtml(next, i + 2, o, false)}</ol></li>`;
        i++;
      } else {
        html += questionHtml(q, i + 1, o, true);
      }
    }
    return `<ol class="pr-questions">${html}</ol>`;
  }

  function gridHtml(questions) {
    const letters = questions.some(q => q.correct === 'E') ? ['A', 'B', 'C', 'D', 'E'] : ['A', 'B', 'C', 'D'];
    const cells = questions.map((q, i) => `
      <div class="pr-grid-cell">
        <b>${i + 1}</b>
        ${q.multipleChoice ? letters.map(l => `<span class="pr-bubble">${l}</span>`).join('') : '<i class="pr-line"></i>'}
      </div>`).join('');
    return `<section class="pr-grid"><div class="pr-grid-title">Cevaplarınızı işaretleyin</div><div class="pr-grid-cells">${cells}</div></section>`;
  }

  function sheetHtml(questions, label, o, student) {
    return `
      <section class="pr-sheet">
        ${headerHtml(label, student && student.name, student && student.schoolNumber)}
        ${questionsHtml(questions, o)}
        ${o.grid ? gridHtml(questions) : ''}
        <footer class="pr-foot">${esc(DATA.school.shortName || DATA.school.name)} · ${esc(DATA.assignment.title)}${label ? ' · ' + esc(label) : ''}</footer>
      </section>`;
  }

  function keyTableHtml(questions, label) {
    const rows = questions.map((q, i) => `
      <tr><td>${i + 1}</td><td class="pr-key-ans">${esc(q.correct || '—')}</td>
        <td>${esc(DIFF[q.difficulty] || '')}</td>
        <td>${esc(q.kazanimKodu || q.topicName || '')}</td><td class="pr-muted">${esc(q.displayCode)}</td></tr>`).join('');
    return `
      <div class="pr-key-block">
        ${label ? `<h3>${esc(label)}</h3>` : ''}
        <table class="pr-key"><thead><tr><th>No</th><th>Cevap</th><th>Zorluk</th><th>Kazanım</th><th>Soru kodu</th></tr></thead><tbody>${rows}</tbody></table>
      </div>`;
  }

  function render() {
    const o = opts();
    const root = document.getElementById('pr-root');
    document.body.dataset.cols = o.cols;
    document.body.dataset.size = o.size;
    const a = DATA.assignment;
    let sheets = '';
    let key = '';
    if (DATA.students) {
      // Kişiye özel ödev: her öğrencinin kendi kâğıdı, adı basılı.
      sheets = DATA.students.map(s => sheetHtml(s.questions, '', o, s)).join('');
      key = `<div class="pr-key-compact">${DATA.students.map(s =>
        `<div class="pr-key-row"><b>${esc(s.name)}</b> ${s.questions.map((q, i) => `<span>${i + 1}-${esc(q.correct || '?')}</span>`).join('')}</div>`).join('')}</div>`;
    } else if (o.booklet === 'ab') {
      const A = DATA.shared;
      const B = bookletOrder(A, a.id * 7919 + 17);
      sheets = sheetHtml(A, 'A Kitapçığı', o) + sheetHtml(B, 'B Kitapçığı', o);
      key = keyTableHtml(A, 'A Kitapçığı') + keyTableHtml(B, 'B Kitapçığı');
    } else {
      sheets = sheetHtml(DATA.shared, '', o);
      key = keyTableHtml(DATA.shared, '');
    }
    root.innerHTML = sheets + (o.key ? `
      <section class="pr-sheet pr-key-sheet">
        <header class="pr-key-head">
          <div class="pr-school">${esc(DATA.school.name)}</div>
          <h2>Cevap Anahtarı · ${esc(a.title)}</h2>
          <div class="pr-meta"><span><b>Sınıf:</b> ${esc(a.className)}</span><span class="pr-booklet">Öğretmen nüshası</span></div>
        </header>
        ${key}
      </section>` : '');
    waitForImages();
  }

  // Yazdırma penceresi görseller yüklenmeden açılmasın.
  function waitForImages() {
    const btn = document.getElementById('pr-print');
    const status = document.getElementById('pr-status');
    const imgs = [...document.querySelectorAll('img[data-wait]')];
    let done = 0;
    const update = () => {
      done = imgs.filter(im => im.complete).length;
      if (done >= imgs.length) {
        btn.disabled = false;
        const broken = imgs.filter(im => im.complete && !im.naturalWidth).length;
        status.textContent = broken ? `⚠️ ${broken} görsel yüklenemedi` : `${imgs.length} soru hazır`;
      } else {
        btn.disabled = true;
        status.textContent = `Görseller yükleniyor ${done}/${imgs.length}…`;
      }
    };
    imgs.forEach(im => {
      if (!im.complete) {
        im.addEventListener('load', update, { once: true });
        im.addEventListener('error', () => {
          if (im.dataset.fallback) {
            const alt = document.createElement('img');
            alt.className = 'pr-q-img';
            alt.dataset.wait = '1';
            alt.alt = im.alt;
            alt.src = im.dataset.fallback;
            im.replaceWith(alt);
            waitForImages();
            return;
          }
          im.outerHTML = '<div class="pr-q-missing">Görsel yüklenemedi.</div>';
          update();
        }, { once: true });
      }
    });
    update();
  }

  window.printAssignment = function () {
    window.print();
  };

  async function init() {
    const root = document.getElementById('pr-root');
    const id = Number(new URLSearchParams(location.search).get('id'));
    if (!id) { root.innerHTML = '<p class="pr-msg">Ödev seçilmedi.</p>'; return; }
    try {
      const r = await fetch(`/api/teacher/assignments/${id}/print`);
      if (r.status === 401) { location.href = '/login.html'; return; }
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || 'Ödev yüklenemedi.');
      DATA = data;
    } catch (e) {
      root.innerHTML = `<p class="pr-msg">❌ ${esc(e.message)}</p>`;
      return;
    }
    const a = DATA.assignment;
    document.title = `${a.title} · ${a.className} · Yazdır`;
    const n = DATA.students ? `${DATA.students.length} öğrenciye ayrı kâğıt` : `${DATA.shared.length} soru`;
    document.getElementById('pr-toolbar-sub').textContent = `${a.title} · ${a.className} · ${MODE[a.mode] || ''} · ${n}`;
    // Kişiye özel ödevde kitapçık seçeneği anlamsız: herkesin kâğıdı zaten farklı.
    if (DATA.students) document.getElementById('opt-booklet-wrap').style.display = 'none';
    ['opt-cols', 'opt-size', 'opt-booklet', 'opt-grid', 'opt-key', 'opt-meta', 'opt-qr'].forEach(idOpt =>
      document.getElementById(idOpt).addEventListener('change', render));
    render();
    if (new URLSearchParams(location.search).get('yazdir') === '1') {
      // "Yayınla ve yazdır": görseller yüklenince pencereyi kendiliğinden aç.
      const t = setInterval(() => {
        if (!document.getElementById('pr-print').disabled) { clearInterval(t); window.print(); }
      }, 300);
      setTimeout(() => clearInterval(t), 30000);
    }
  }

  init();
})();
