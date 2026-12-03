// ============================================
// LGS Deneme Takip - e-Okul "Sınıf Listesi" PDF'inden toplu öğrenci içe
// aktarma (bkz. server.py _parse_student_roster_pdf / api_import_roster).
// ============================================
// Hem App.renderStudents() (okulun kendi admini, IndexedDB) hem
// SchoolView.renderStudents() (platform sahibi "Okula Gir" ile, sunucu API'si)
// tarafından çağrılır - ikisi de bu TEK modülü kullanır, sadece
// import-roster çağrısına eklenecek `?school_id=` sorgu param'ı farklıdır
// (bkz. schoolQuery parametresi). Öğrenci ekleme/güncelleme HER ZAMAN
// sunucudaki /api/admin/students/import-roster üzerinden yapılır (okulun
// kendi admini için de) - bu uç zaten dört göz/eşleştirme mantığını
// merkezi olarak barındırıyor, IndexedDB'ye ayrıca yazmaya gerek yok
// (okulun sonraki senkronu zaten sunucudaki güncel veriyi geri çeker).

const RosterImport = {
  _parsed: null,
  _onDone: null,
  _mode: 'server',

  // mode: 'server' -> /api/admin/students/import-roster (platform sahibi
  // "Okula Gir" ile, o okulun kendi tarayıcısı/IndexedDB'si YOK - bkz.
  // SchoolView.js). 'local' -> okulun kendi admini, mevcut db.addStudent()
  // (IndexedDB) döngüsüyle yazar - böylece kendi ekranında ANINDA görünür,
  // sonraki senkronu sunucuya normal şekilde taşır (bkz. App.renderStudents).
  openModal({ mode = 'server', schoolQuery = '', onDone = null } = {}) {
    this._parsed = null;
    this._mode = mode;
    this._schoolQuery = schoolQuery;
    this._onDone = onDone;

    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay active';
    overlay.id = 'roster-import-modal';
    overlay.innerHTML = `
      <div class="modal" style="display:flex;flex-direction:column;overflow:hidden">
        <div class="modal-header">
          <h2>📋 Sınıf Listesi PDF ile Toplu Öğrenci Ekle</h2>
          <button class="modal-close" onclick="RosterImport.close()">✕</button>
        </div>
        <div class="modal-body" style="flex:1;min-height:0;overflow-y:auto">
          <p class="text-muted" style="font-size:13px;margin-bottom:12px">
            e-Okul'un ürettiği resmi "Sınıf Listesi" PDF'ini yükleyin (bir okulun tüm sınıf/şubelerini
            tek dosyada içerebilir). Okul numarasıyla eşleşen öğrenciler güncellenir, eşleşmeyenler
            yeni eklenir - hiçbir öğrenci silinmez veya çiftlenmez.
          </p>
          <div class="drop-zone" id="roster-drop-zone">
            <div class="drop-icon">📄</div>
            <h3>PDF'i sürükleyip bırakın</h3>
            <p>veya dosya seçmek için tıklayın (.pdf)</p>
            <input type="file" id="roster-file-input" accept=".pdf" style="display:none">
          </div>
          <div id="roster-import-status" style="margin-top:14px"></div>
          <div id="roster-import-preview"></div>
          <label style="display:flex;gap:8px;align-items:center;margin-top:12px;font-size:13px;cursor:pointer">
            <input type="checkbox" id="roster-backup-first" checked>
            İçe aktarmadan önce ${mode === 'local' ? 'tüm verilerin' : 'bu okulun verilerinin'} yedeğini indir (JSON)
          </label>
        </div>
        <div class="modal-footer" style="flex-direction:column;gap:10px;padding-top:14px;padding-bottom:16px">
          <div id="roster-footer-msg" role="alert" style="display:none;font-size:13px;font-weight:600"></div>
          <label id="roster-sube-check-row" style="display:none;gap:8px;align-items:center;font-size:13px;cursor:pointer">
            <input type="checkbox" id="roster-sube-checked" onchange="RosterImport._setPending()"> Şube harflerini kontrol ettim
          </label>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px">
            <button class="btn btn-ghost" onclick="RosterImport.close()">İptal</button>
            <button class="btn btn-primary" id="roster-confirm-btn" style="display:none" onclick="RosterImport.confirm()">
              ✅ Onayla ve İçe Aktar
            </button>
          </div>
        </div>
      </div>`;
    document.body.appendChild(overlay);

    const dz = document.getElementById('roster-drop-zone');
    const input = document.getElementById('roster-file-input');
    dz.addEventListener('click', () => input.click());
    dz.addEventListener('dragover', (e) => { e.preventDefault(); dz.classList.add('drag-over'); });
    dz.addEventListener('dragleave', () => dz.classList.remove('drag-over'));
    dz.addEventListener('drop', (e) => {
      e.preventDefault();
      dz.classList.remove('drag-over');
      if (e.dataTransfer.files[0]) this._handleFile(e.dataTransfer.files[0]);
    });
    input.addEventListener('change', () => {
      if (input.files[0]) this._handleFile(input.files[0]);
    });
  },

  close() {
    document.getElementById('roster-import-modal')?.remove();
    this._parsed = null;
  },

  async _handleFile(file) {
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      UI.toast('Lütfen bir PDF dosyası seçin.', 'warning');
      return;
    }
    const statusEl = document.getElementById('roster-import-status');
    const previewEl = document.getElementById('roster-import-preview');
    statusEl.innerHTML = `<p class="text-muted">⏳ PDF ayrıştırılıyor...</p>`;
    previewEl.innerHTML = '';
    document.getElementById('roster-confirm-btn').style.display = 'none';
    document.getElementById('roster-sube-check-row').style.display = 'none';
    document.getElementById('roster-sube-checked').checked = false;
    this._footerMsg('');
    this._parsed = null;

    const formData = new FormData();
    formData.append('file', file);
    try {
      const res = await fetch('/api/admin/students/parse-roster-pdf', { method: 'POST', body: formData });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'PDF ayrıştırılamadı.');
      this._parsed = data;
      statusEl.innerHTML = `<p style="color:var(--success)">✅ ${data.schoolNameGuess ? `<b>${data.schoolNameGuess}</b> - ` : ''}${data.totalClasses} şube, ${data.totalStudents} öğrenci bulundu.
        <a href="#" style="font-size:12px" onclick="event.preventDefault();document.getElementById('roster-file-input').click()">Başka dosya seç</a></p>`;
      // Önizleme ve onay düğmesi ilk bakışta görünsün diye yükleme alanı gizlenir
      document.getElementById('roster-drop-zone').style.display = 'none';
      previewEl.innerHTML = `
        <div class="table-wrapper" style="max-height:280px;overflow:auto;margin-top:8px">
          <table style="width:100%;border-collapse:collapse;font-size:12px">
            <tr style="text-align:left;color:var(--text-muted)"><th style="padding:6px">Sınıf</th><th style="padding:6px">Öğrenci Sayısı</th></tr>
            ${data.classes.map((c, i) => this._previewRow(c, i)).join('')}
          </table>
        </div>
        ${data.classes.some(c => c.subeGuessed) ? `
        <div style="margin-top:10px;padding:10px;border:1px solid var(--warning);border-radius:8px;font-size:13px">
          ⚠️ Bazı sayfalarda şube adı yazmıyor. Harfler <b>sırayla tahmin edildi</b>; ilk/son öğrenciye bakarak
          kontrol edin, yanlışsa kutudan düzeltin.
        </div>` : ''}`;
      document.getElementById('roster-confirm-btn').style.display = '';
      if (data.classes.some(c => c.subeGuessed)) document.getElementById('roster-sube-check-row').style.display = 'flex';
      this._setPending();
    } catch (err) {
      statusEl.innerHTML = `<p style="color:var(--danger)">❌ ${this._esc(err.message)}</p>`;
      document.getElementById('roster-drop-zone').style.display = '';
    }
  },

  // Pencerenin sabit alt alanındaki kalıcı mesaj (toast gibi kaybolmaz)
  _footerMsg(text, color = 'var(--danger)') {
    const el = document.getElementById('roster-footer-msg');
    if (!el) return;
    el.textContent = text;
    el.style.color = color;
    el.style.display = text ? 'block' : 'none';
  },

  _setPending() {
    if (!this._parsed) return;
    this._footerMsg(`⏳ ${this._parsed.totalStudents} öğrenci henüz kaydedilmedi. Kaydetmek için onaylayın.`, 'var(--warning)');
  },

  _esc(text) {
    return String(text ?? '').replace(/[&<>"']/g, ch => `&#${ch.charCodeAt(0)};`);
  },

  _previewRow(c, i) {
    const name = s => this._esc(`${s.schoolNumber} ${s.firstName} ${s.lastName}`);
    const sinif = c.subeGuessed
      ? `${c.grade}/<input type="text" class="roster-sube" data-index="${i}" value="${this._esc(c.sube)}" maxlength="1"
           aria-label="PDF sayfa ${c.page} şube harfi"
           style="width:34px;text-align:center;text-transform:uppercase;border:1px solid var(--warning);border-radius:6px;padding:3px">
         <span class="text-muted">sayfa ${c.page}</span>`
      : this._esc(c.className);
    const missing = c.expectedCount > c.students.length
      ? ` <span style="color:var(--danger)">⚠️ listede ${c.expectedCount} sıra var</span>` : '';
    return `<tr style="border-top:1px solid var(--bg-glass-border)">
      <td style="padding:6px;white-space:nowrap">${sinif}</td>
      <td style="padding:6px">${c.students.length}${missing}
        <div class="text-muted" style="font-size:11px">${name(c.students[0])} … ${name(c.students[c.students.length - 1])}</div></td></tr>`;
  },

  // Tahmini şube harflerini kutulardan okur; sorun varsa mesaj döndürür.
  _applySubeInputs() {
    const classes = this._parsed.classes;
    if (!classes.some(c => c.subeGuessed)) return null;
    for (const input of document.querySelectorAll('#roster-import-preview .roster-sube')) {
      const c = classes[Number(input.dataset.index)];
      const sube = input.value.trim().toLocaleUpperCase('tr-TR');
      if (!/^[A-ZÇĞİÖŞÜ]$/.test(sube)) return `PDF sayfa ${c.page} için geçerli bir şube harfi yazın.`;
      c.sube = sube;
      c.className = `${c.grade}/${sube}`;
    }
    const seen = new Set();
    for (const c of classes) {
      if (seen.has(c.className)) return `${c.className} birden fazla kez kullanılmış, şube harflerini düzeltin.`;
      seen.add(c.className);
    }
    if (!document.getElementById('roster-sube-checked')?.checked) {
      return 'Devam etmek için "Şube harflerini kontrol ettim" kutusunu işaretleyin.';
    }
    return null;
  },

  async confirm() {
    if (!this._parsed) return;
    const problem = this._applySubeInputs();
    if (problem) {
      this._footerMsg(`⚠️ ${problem}`);
      return;
    }
    const confirmBtn = document.getElementById('roster-confirm-btn');
    confirmBtn.disabled = true;
    this._footerMsg(`⏳ İçe aktarılıyor (${this._parsed.totalStudents} öğrenci)...`, 'var(--text-muted)');

    const students = [];
    this._parsed.classes.forEach(c => {
      c.students.forEach(s => students.push({ ...s, className: c.className }));
    });

    try {
      if (document.getElementById('roster-backup-first')?.checked) {
        this._footerMsg('⏳ Yedek indiriliyor...', 'var(--text-muted)');
        await this._downloadBackup();
      }
      if (this._mode === 'local') {
        await this._confirmLocal(students);
      } else {
        await this._confirmServer(students);
      }
      this.close();
      if (this._onDone) this._onDone();
    } catch (err) {
      this._footerMsg(`❌ Kaydedilmedi: ${err.message}`);
      confirmBtn.disabled = false;
    }
  },

  // İçe aktarmadan önce geri dönülebilir bir kopya indirir. 'local': okulun
  // verisi bu tarayıcının IndexedDB'sinde (Ayarlar > Veri Yedekleme ile aynı
  // JSON). 'server': platform sahibi - veri sunucuda, o okulun yedeği
  // /api/admin/school-backup'tan gelir. Yedek alınamazsa hata fırlatır,
  // içe aktarma başlamaz.
  async _downloadBackup() {
    if (this._mode === 'local') {
      await ExportModule.exportAllData();
      return;
    }
    const res = await fetch(`/api/admin/school-backup${this._schoolQuery}`);
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(`Yedek alınamadı, içe aktarma yapılmadı: ${data.error || res.status}`);
    }
    const match = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') || '');
    UI.downloadFile(await res.text(), match ? match[1] : 'okul_yedek.json', 'application/json');
  },

  async _confirmServer(students) {
    const res = await fetch(`/api/admin/students/import-roster${this._schoolQuery}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ students }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'İçe aktarılamadı.');
    UI.toast(`✅ ${data.created} yeni eklendi, ${data.updated} güncellendi, ${data.unchanged} zaten güncel.`, 'success');
  },

  // Okulun kendi admini için: sunucuya değil, mevcut db.addStudent()
  // (IndexedDB) akışına yazar - böylece Öğrenciler ekranında anında
  // görünür, sonraki normal senkron sunucuya taşır.
  async _confirmLocal(students) {
    let created = 0, updated = 0;
    for (let i = 0; i < students.length; i++) {
      const s = students[i];
      const before = await db.db.students.count();
      await db.addStudent(
        { schoolNumber: s.schoolNumber, firstName: s.firstName, lastName: s.lastName, className: s.className },
        { overwriteClassName: true, overwriteName: true, enforceLimit: false },
      );
      const after = await db.db.students.count();
      if (after > before) created++; else updated++;
      if (i % 100 === 0) {
        this._footerMsg(`⏳ İçe aktarılıyor... (${i + 1}/${students.length})`, 'var(--text-muted)');
      }
    }
    UI.toast(`✅ ${created} yeni eklendi, ${updated} güncellendi/eşleşti.`, 'success');
  },
};
