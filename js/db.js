// ============================================
// LGS Deneme Takip - Database Layer (Dexie.js)
// ============================================

const DB_NAME = 'LGSDenemetakipDB';
const DB_VERSION = 3;

// Ders/sınav türü tanımları artık js/subjectSets.js içinde (SUBJECT_SETS,
// getSubjectsForExam, LGS_SUBJECTS/TOTAL_QUESTIONS takma adları dahil).
// index.html'de subjectSets.js, db.js'den ÖNCE yüklenmelidir.

// Helper to normalize Turkish text for matching
function normalizeTrText(text) {
  if (!text) return '';
  return String(text)
    .toLocaleLowerCase('tr-TR')
    .replace(/[.,\/#!$%\^&\*;:{}=\-_`~()?"'’]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

// Helper to normalize school numbers (strips decimal .0, leading zeros, whitespace)
function normalizeSchoolNo(num) {
  if (!num) return '';
  let s = String(num).trim();
  if (s.endsWith('.0')) s = s.slice(0, -2);
  // remove leading zeros only if digits
  if (/^\d+$/.test(s)) {
    const parsed = parseInt(s, 10);
    return isNaN(parsed) ? s : String(parsed);
  }
  return s;
}

// Tek harfli şube kodunu Türkçe büyük harfe çevirir (i->İ, ı->I gibi özel durumlar dahil)
function _formatBranchLetter(branch) {
  if (branch === 'i' || branch === 'İ') return 'İ';
  if (branch === 'ı' || branch === 'I') return 'I';
  return branch.toLocaleUpperCase('tr-TR');
}

// Helper to normalize class names (e.g. '5/A', '5-A', '5A', '5 A', '5.A', '5_A', '6G', '6/G', '6-G' -> '5/A', '6/G')
function normalizeClassName(className) {
  if (!className) return '';
  const str = String(className).trim();

  // Kompakt biçim: '5/A', '5-A', '5A', '5 A', '5.A', '5_A' vb.
  const compact = str.match(/^([0-9]{1,2})\s*[\/\-\.\_\s]?\s*([a-zA-ZğüşıöçĞÜŞİÖÇ])$/i);
  if (compact) {
    return `${compact[1]}/${_formatBranchLetter(compact[2])}`;
  }

  // Betimleyici biçim (ör. OptikOkuma'nın "Sınıf/Şube" dışa aktarım sütunu):
  // '12. Sınıf / A Şubesi', '8. Sınıf - B', '9 Sınıf/C Şubesi'
  const verbose = str.match(/^([0-9]{1,2})\s*\.?\s*s[ıi]n[ıi]f\s*[\/\-]\s*([a-zA-ZğüşıöçĞÜŞİÖÇ0-9]+)\s*(?:şubesi)?\s*$/i);
  if (verbose) {
    const branchRaw = verbose[2];
    const branch = branchRaw.length === 1 ? _formatBranchLetter(branchRaw) : branchRaw.toLocaleUpperCase('tr-TR');
    return `${verbose[1]}/${branch}`;
  }

  return str.replace(/\s+/g, ' ');
}

class Database {
  constructor() {
    // KRITIK: burada HENUZ acmiyoruz - hangi okulun verisini acacagimizi
    // bilmeden (session'daki organizationId gelmeden) sabit isimli tek bir
    // veritabani acmak, AYNI tarayicida farkli okul hesaplarinin (ornegin
    // ayni bilgisayardan sirayla iki farkli okulun adminine giris yapmak)
    // BIRBIRININ yerel Ogrenciler/Denemeler verisini gormesine yol acardi -
    // bkz. switchToOrg. App.init() /api/me'den organizationId'yi alir almaz
    // switchToOrg'u cagirir, tum diger db.* kullanimlari (kullanici
    // etkilesimiyle tetiklenen sayfa/islem kodu) bundan SONRA calisir.
    this.db = null;
    this._openOrgId = undefined;
    // Okulun kullanıcı (öğrenci koltuğu) limiti - bkz. admin-panel-prompt.md
    // bölüm 3. null = sınırsız. App.init() /api/me'den okunca setUserLimit
    // ile burada set edilir; addStudent/batchImportResults YENİ bir öğrenci
    // eklerken buna bakar (mevcut öğrenciyi güncellemek/eşleştirmek
    // ETKİLENMEZ - sadece gerçekten yeni bir koltuk dolduran işlemler).
    this._userLimit = null;
  }

  setUserLimit(limit) {
    this._userLimit = (limit === null || limit === undefined) ? null : Number(limit);
  }

  _defineSchema(dexieInstance) {
    // v1: orijinal şema (LGS-only, exam'lerde tür bilgisi yok).
    dexieInstance.version(1).stores({
      students: '++id, schoolNumber, firstName, lastName, className',
      exams: '++id, name, date',
      results: '++id, studentId, examId, [studentId+examId]',
    });

    // v2: çoklu sınav türü desteği. exams.examType eklendi, optikProfiles tablosu
    // eklendi. Var olan exam kayıtları examType alanı olmadan geldiği için
    // upgrade adımında hepsi 'LGS' ile geriye dönük olarak işaretlenir.
    dexieInstance.version(2).stores({
      students: '++id, schoolNumber, firstName, lastName, className',
      exams: '++id, name, date, examType',
      results: '++id, studentId, examId, [studentId+examId]',
      optikProfiles: '++id, examType, kind, builtIn',
    }).upgrade(tx => {
      return tx.table('exams').toCollection().modify(exam => {
        if (!exam.examType) exam.examType = 'LGS';
      });
    });

    // v3: Excel/CSV/PDF içe aktarımı için sütun eşleştirme şablonları. Bir
    // eşleştirme bir kez kaydedilince, aynı başlıklara sahip sonraki dosyalarda
    // otomatik uygulanır (optikProfiles'ın Excel/PDF tarafındaki karşılığı).
    dexieInstance.version(3).stores({
      students: '++id, schoolNumber, firstName, lastName, className',
      exams: '++id, name, date, examType',
      results: '++id, studentId, examId, [studentId+examId]',
      optikProfiles: '++id, examType, kind, builtIn',
      columnMappingProfiles: '++id, examType, signature',
    });
  }

  // Bu tarayicida etkin okulu (organizationId) degistirir/acar. Her okulun
  // KENDI adlandirilmis IndexedDB'sini kullanmasini saglar
  // ('LGSDenemetakipDB_org<id>') - eskiden TEK, sabit isimli bir veritabani
  // ('LGSDenemetakipDB') TUM okullar tarafindan (ayni tarayicida farkli
  // hesaplara giris yapildiginda) PAYLASILIYORDU, bu da bir okulun Ogrenci/
  // Deneme eklemesinin baska bir okulun panelinde gorunmesine yol aciyordu.
  // organizationId yoksa (kendi okulu olmayan saf platform hesabi) eski
  // paylasimli isim kullanilir - bu hesaplarin zaten kendi Ogrenciler/
  // Denemeler sekmesi yok, o yuzden zararsiz/kullanilmiyor.
  async switchToOrg(orgId) {
    if (this.db && this._openOrgId === (orgId || null)) return;
    if (this.db) {
      this.db.close();
    }
    const targetName = orgId ? `${DB_NAME}_org${orgId}` : DB_NAME;
    this.db = new Dexie(targetName);
    this._defineSchema(this.db);
    this._installOutboxHooks(this.db);
    await this.db.open();
    this._openOrgId = orgId || null;
    // 5B: kalıcı giden kutusu (sunucuya henüz gitmemiş değişiklikler) - okul bazında
    if (this._outbox) { try { this._outbox.close(); } catch (e) { /* zaten kapalı */ } }
    this._outbox = new Dexie(`edupusula_outbox_org${orgId || 0}`);
    this._outbox.version(1).stores({ ops: '++seq' });
    await this._outbox.open();
    if (orgId) {
      await this._migrateLegacyDbIfNeeded(orgId);
    }
  }

  // Bir kerelik gecis: bu FIZIKSEL tarayicida daha once (org-adlandirmasi
  // olmadan) biriken eski paylasimli veri varsa VE bu okulun kendi
  // adlandirilmis veritabani hala TAMAMEN BOSSA, eskiyi buraya kopyalar -
  // boylece bu ozellik once mevcut gercek admin hesaplarinin verisini
  // KAYBETMEZ. Sadece bir kez calisir (localStorage bayragi).
  async _migrateLegacyDbIfNeeded(orgId) {
    const migKey = `lgs_db_legacy_migrated_${orgId}`;
    if (localStorage.getItem(migKey)) return;
    try {
      const ownCounts = await Promise.all(
        ['students', 'exams', 'results'].map(t => this.db.table(t).count())
      );
      if (ownCounts.some(c => c > 0)) {
        localStorage.setItem(migKey, '1');
        return;
      }
      const legacyExists = await Dexie.exists(DB_NAME);
      if (!legacyExists) {
        localStorage.setItem(migKey, '1');
        return;
      }
      const legacy = new Dexie(DB_NAME);
      this._defineSchema(legacy);
      await legacy.open();
      for (const table of ['students', 'exams', 'results', 'optikProfiles', 'columnMappingProfiles']) {
        const rows = await legacy.table(table).toArray();
        if (rows.length) await this.db.table(table).bulkAdd(rows);
      }
      legacy.close();
      localStorage.setItem(migKey, '1');
    } catch (e) {
      console.warn('Eski yerel veritabanindan gecis atlandi:', e);
    }
  }

  // ---- Students ----
  // enforceLimit=false SADECE veri geri yükleme/senkron (importData) gibi
  // "bu öğrenci zaten var olmalıydı" senaryolarında kullanılır - aksi halde
  // limit sonradan düşürülürse ya da bir yedek geri yüklenirse cihazlar
  // arasında sessizce farklı öğrenci kümeleri oluşurdu.
  async addStudent(student, { enforceLimit = true, overwriteClassName = false, overwriteName = false } = {}) {
    return await this.findOrMatchStudent(student, { enforceLimit, overwriteClassName, overwriteName });
  }

  // Smart student matcher: checks school number first, then normalized full name
  async findOrMatchStudent(student, { enforceLimit = true, overwriteClassName = false, overwriteName = false } = {}) {
    const rawSNum = String(student.schoolNumber || '').trim();
    const cleanSNum = normalizeSchoolNo(rawSNum);
    const isAutoSNum = !rawSNum || rawSNum.startsWith('AUTO-');

    const fn = String(student.firstName || '').trim();
    const ln = String(student.lastName || '').trim();
    const cleanName = normalizeTrText(`${fn} ${ln}`);

    const allStudents = await this.db.students.toArray();

    // 1. Match by school number (if not auto/empty)
    if (!isAutoSNum && cleanSNum) {
      const matchByNo = allStudents.find(s => {
        const sCleanNo = normalizeSchoolNo(s.schoolNumber);
        return sCleanNo && sCleanNo === cleanSNum;
      });

      if (matchByNo) {
        // Update missing class name or name if helpful
        const updates = {};
        if (student.className && (overwriteClassName ? matchByNo.className !== normalizeClassName(student.className) : !matchByNo.className)) {
          updates.className = normalizeClassName(student.className);
        }
        if (fn && (overwriteName
          ? (matchByNo.firstName !== fn || matchByNo.lastName !== ln)
          : (!matchByNo.firstName || matchByNo.firstName.startsWith('AUTO-') || matchByNo.firstName === 'Bilinmeyen'))) {
          updates.firstName = fn;
          updates.lastName = ln;
        }
        if (Object.keys(updates).length > 0) {
          await this.updateStudent(matchByNo.id, updates);
        }
        return matchByNo.id;
      }
    }

    // 2. Match by full name - SADECE gelen kayıtta güvenilir bir okul no'su
    // YOKSA (aksi halde aynı okulda aynı ada sahip İKİ FARKLI gerçek öğrenci
    // - büyük bir okulda kaçınılmaz - yanlışlıkla TEK KAYITTA birleşir;
    // bkz. server.py api_import_roster'daki aynı düzeltme/yorum).
    if (isAutoSNum && cleanName.length >= 2) {
      const matchByName = allStudents.find(s => {
        const sFullName = normalizeTrText(`${s.firstName} ${s.lastName}`);
        return sFullName === cleanName;
      });

      if (matchByName) {
        const updates = {};
        // If existing has AUTO or empty number, but new import has a real school number, assign it!
        if (!isAutoSNum && cleanSNum && (!matchByName.schoolNumber || matchByName.schoolNumber.startsWith('AUTO-'))) {
          updates.schoolNumber = rawSNum;
        }
        if (student.className && !matchByName.className) {
          updates.className = normalizeClassName(student.className);
        }
        if (Object.keys(updates).length > 0) {
          await this.updateStudent(matchByName.id, updates);
        }
        return matchByName.id;
      }
    }

    // 3. No match found -> Add new student
    if (enforceLimit && this._userLimit != null && allStudents.length >= this._userLimit) {
      const err = new Error(`Kullanıcı limitinize ulaştınız (${this._userLimit}/${this._userLimit}). Yeni öğrenci eklemek için limitinizi artırmanız gerekir.`);
      err.code = 'USER_LIMIT_REACHED';
      throw err;
    }
    const finalSchoolNo = rawSNum || `AUTO-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    const newId = await this.db.students.add({
      schoolNumber: finalSchoolNo,
      firstName: fn || 'Öğrenci',
      lastName: ln || '',
      className: normalizeClassName(student.className),
    });
    this._notifyChange();
    return newId;
  }

  // ---- 5B: değişiklik (fark) senkronu ----
  // students/exams/results tablolarındaki HER ekleme/güncelleme/silme, hangi
  // db.* fonksiyonundan gelirse gelsin, Dexie kancalarıyla yakalanır ve işlem
  // (transaction) BAŞARIYLA tamamlanınca kalıcı giden kutusuna yazılır.
  // AdminUsers.syncToServer giden kutusunu /api/admin/sync-delta'ya gönderir.
  // Sunucudan gelen veri uygulanırken (5A geri yükleme, platform verisi, id
  // yeniden numaralama) _suppressOutbox ile kancalar susturulur.
  _installOutboxHooks(dexieDb) {
    const self = this;
    this._transOps = this._transOps || new WeakMap();
    ['students', 'exams', 'results'].forEach(name => {
      const t = dexieDb.table(name);
      t.hook('creating', function (primKey, obj, trans) {
        if (self._suppressOutbox || (obj && obj.source === 'platform_admin')) return;
        const isNew = primKey === undefined; // id'yi Dexie verdiyse gerçekten yeni kayıt
        this.onsuccess = (key) => self._queueOp(trans, { table: name, op: 'put', id: key, obj: { ...obj, id: key }, isNew });
      });
      t.hook('updating', function (mods, primKey, obj, trans) {
        if (self._suppressOutbox || (obj && obj.source === 'platform_admin')) return;
        this.onsuccess = (updated) => self._queueOp(trans, { table: name, op: 'put', id: primKey, obj: updated });
      });
      t.hook('deleting', function (primKey, obj, trans) {
        if (self._suppressOutbox || (obj && obj.source === 'platform_admin')) return;
        const mass = !!self._massDelete;
        this.onsuccess = () => self._queueOp(trans, { table: name, op: 'delete', id: primKey, mass });
      });
    });
  }

  _queueOp(trans, op) {
    let list = this._transOps.get(trans);
    if (!list) {
      list = [];
      this._transOps.set(trans, list);
      trans.on('complete', () => {
        this._transOps.delete(trans);
        if (!this._outbox) return;
        const at = Date.now();
        // Bekleme durumu eşzamanlı işaretlenir - sekme hemen kapatılırsa
        // beforeunload uyarısı (bkz. aşağısı) bunu görür.
        this.markPendingSync();
        this._outboxWritesInFlight = (this._outboxWritesInFlight || 0) + 1;
        this._outbox.ops.bulkAdd(list.map(o => ({ ...o, at })))
          .catch(e => console.warn('Giden kutusuna yazılamadı:', e))
          .finally(() => { this._outboxWritesInFlight--; });
      });
    }
    list.push(op);
  }

  // Giden kutusundaki işlemleri sadeleştirir: aynı kayda ait işlemlerden
  // sonuncusu kalır (ilk işlem "yeni" ise yenilik korunur; yeni açılıp
  // sunucuya gitmeden silinen kayıt hiç gönderilmez).
  async readOutbox() {
    if (!this._outbox) return { ops: [], maxSeq: 0 };
    const rows = await this._outbox.ops.orderBy('seq').toArray();
    const byKey = new Map();
    rows.forEach(r => {
      const k = `${r.table}:${r.id}`;
      const prev = byKey.get(k);
      if (!prev) { byKey.set(k, { ...r }); return; }
      if (r.op === 'delete' && prev.isNew) { byKey.delete(k); return; }
      byKey.set(k, { ...r, isNew: !!prev.isNew && r.op === 'put', mass: !!(r.mass || prev.mass) });
    });
    const ops = [...byKey.values()].map(r => { const o = { ...r }; delete o.seq; delete o.at; return o; });
    return { ops, maxSeq: rows.length ? rows[rows.length - 1].seq : 0 };
  }

  // Bu cihazdaki gönderilmemiş değişiklikleri atar (Ayarlar > "Sunucudaki
  // veriyi yeniden yükle") - ardından sayfa yenilenince 5A sunucudan yükler.
  async discardOutbox() {
    if (this._outbox) await this._outbox.ops.clear();
    this.clearPendingSync();
  }

  async removeOutboxUpTo(maxSeq) {
    if (this._outbox && maxSeq) await this._outbox.ops.where('seq').belowOrEqual(maxSeq).delete();
    return this._outbox ? await this._outbox.ops.count() : 0;
  }

  // Sunucunun çakışma yüzünden verdiği yeni id'leri yerelde uygular (kayıt
  // yeniden numaralanır, sonuçların öğrenci/deneme bağları güncellenir,
  // giden kutusunda bekleyen işlemler de yeni id'ye çevrilir).
  async applyIdMap(idMap) {
    if (!idMap) return;
    const maps = { students: idMap.students || {}, exams: idMap.exams || {}, results: idMap.results || {} };
    if (!Object.values(maps).some(m => Object.keys(m).length)) return;
    this._suppressOutbox = true;
    try {
      await this.db.transaction('rw', this.db.students, this.db.exams, this.db.results, async () => {
        for (const name of ['students', 'exams', 'results']) {
          for (const [oldId, newId] of Object.entries(maps[name])) {
            const obj = await this.db.table(name).get(Number(oldId));
            if (!obj) continue;
            await this.db.table(name).delete(Number(oldId));
            await this.db.table(name).put({ ...obj, id: Number(newId) });
          }
        }
        for (const [oldId, newId] of Object.entries(maps.students)) {
          await this.db.results.where('studentId').equals(Number(oldId)).modify({ studentId: Number(newId) });
        }
        for (const [oldId, newId] of Object.entries(maps.exams)) {
          await this.db.results.where('examId').equals(Number(oldId)).modify({ examId: Number(newId) });
        }
      });
    } finally {
      this._suppressOutbox = false;
    }
    if (this._outbox) {
      await this._outbox.ops.toCollection().modify(op => {
        const m = maps[op.table] || {};
        if (m[op.id] != null) { op.id = Number(m[op.id]); if (op.obj) op.obj.id = op.id; }
        if (op.obj && op.table === 'results') {
          if (maps.students[op.obj.studentId] != null) op.obj.studentId = Number(maps.students[op.obj.studentId]);
          if (maps.exams[op.obj.examId] != null) op.obj.examId = Number(maps.exams[op.obj.examId]);
        }
      });
    }
  }

  // ---- 5A: sunucudan geri yükleme ----
  // "Gönderilmemiş yerel değişiklik var" bayrağı (okul bazında). Her yerel
  // değişiklikte konur, sunucuya başarılı gönderimde kaldırılır (bkz.
  // AdminUsers.syncToServer). Admin paneli açılırken bayrak YOKSA yerel veri
  // sunucudakiyle değiştirilir; VARSA önce yerel değişiklik gönderilir.
  _pendingSyncKey() {
    return this._openOrgId ? `edupusula_pending_sync_org${this._openOrgId}` : null;
  }
  markPendingSync() {
    const k = this._pendingSyncKey();
    try { if (k) localStorage.setItem(k, String(Date.now())); } catch (e) { /* depolama kapalı */ }
  }
  getPendingSync() {
    const k = this._pendingSyncKey();
    try { return k ? Number(localStorage.getItem(k) || 0) : 0; } catch (e) { return 0; }
  }
  clearPendingSync(ifNotNewerThan) {
    const k = this._pendingSyncKey();
    try {
      if (!k) return;
      const v = Number(localStorage.getItem(k) || 0);
      if (!ifNotNewerThan || v <= ifNotNewerThan) localStorage.removeItem(k);
    } catch (e) { /* depolama kapalı */ }
  }

  // Yerel (okulun kendi, platform_admin OLMAYAN) öğrenci/deneme/sonuç verisini
  // sunucudaki kopyayla değiştirir. Değiştirmeden önce eski yerel veri ayrı bir
  // yedek veritabanına konur (yanlışlıkla kayıp ihtimaline karşı). _notifyChange
  // ÇAĞRILMAZ - bu sunucudan gelen veri, geri gönderilmemeli.
  async replaceOwnDataFromServer(snap) {
    if (!snap || !Array.isArray(snap.students)) return null;
    const before = await this.exportData();
    try {
      const bk = new Dexie(`edupusula_yerel_yedek_org${this._openOrgId || 0}`);
      bk.version(1).stores({ snapshots: 'id' });
      await bk.open();
      await bk.snapshots.put({ id: 'son', savedAt: new Date().toISOString(), data: before });
      bk.close();
    } catch (e) { console.warn('Yerel yedek alınamadı:', e); }
    const own = (r) => r.source !== 'platform_admin';
    this._suppressOutbox = true; // sunucudan gelen veri - giden kutusuna yazılmaz
    try {
    await this.db.transaction('rw', this.db.students, this.db.exams, this.db.results, async () => {
      for (const t of [this.db.students, this.db.exams, this.db.results]) {
        const ids = await t.filter(own).primaryKeys();
        if (ids.length) await t.bulkDelete(ids);
      }
      if (snap.students.length) await this.db.students.bulkPut(snap.students);
      if (snap.exams.length) await this.db.exams.bulkPut(snap.exams.map(e => ({ ...e, examType: e.examType || 'LGS' })));
      if (snap.results.length) await this.db.results.bulkPut(snap.results);
    });
    } finally {
      this._suppressOutbox = false;
    }
    if (this._outbox) await this._outbox.ops.clear(); // sunucuyla eşlendi: bekleyen fark kalmadı
    return {
      before: { students: before.students.length, exams: before.exams.length, results: before.results.length },
      after: { students: snap.students.length, exams: snap.exams.length, results: snap.results.length },
    };
  }

  _notifyChange() {
    this.markPendingSync();
    if (typeof SyncModule !== 'undefined' && SyncModule.notifyLocalChange) {
      SyncModule.notifyLocalChange();
    }
    if (typeof AdminUsers !== 'undefined' && AdminUsers.scheduleAutoSync) {
      AdminUsers.scheduleAutoSync();
    }
  }

  async updateStudent(id, data) {
    if (data && data.className !== undefined) {
      data.className = normalizeClassName(data.className);
    }
    const res = await this.db.students.update(Number(id), data);
    this._notifyChange();
    return res;
  }

  async deleteStudent(id) {
    const nid = Number(id);
    await this.db.results.where('studentId').equals(nid).delete();
    await this.db.students.delete(nid);
    this._notifyChange();
  }

  async getStudent(id) {
    return await this.db.students.get(Number(id));
  }

  async getStudentBySchoolNumber(schoolNumber) {
    const clean = normalizeSchoolNo(schoolNumber);
    const all = await this.db.students.toArray();
    return all.find(s => normalizeSchoolNo(s.schoolNumber) === clean);
  }

  async getAllStudents() {
    return await this.db.students.toArray();
  }

  async searchStudents(query) {
    if (!query || query.length < 1) return [];
    const q = normalizeTrText(query);
    const qCleanNo = normalizeSchoolNo(query);
    const all = await this.db.students.toArray();

    return all.filter(s => {
      const fn = normalizeTrText(s.firstName);
      const ln = normalizeTrText(s.lastName);
      const fullName = `${fn} ${ln}`.trim();
      const sn = normalizeSchoolNo(s.schoolNumber);
      const cn = normalizeTrText(s.className);
      return fn.includes(q) || ln.includes(q) || fullName.includes(q) || (sn && sn === qCleanNo) || (sn && sn.includes(q)) || cn.includes(q);
    }).slice(0, 30);
  }

  async getStudentCount() {
    return await this.db.students.count();
  }

  async bulkAddStudents(students) {
    const results = [];
    for (const s of students) {
      const id = await this.addStudent(s);
      results.push(id);
    }
    this._notifyChange();
    return results;
  }

  // ---- Exams ----
  async addExam(exam) {
    const name = String(exam.name || '').trim();
    const date = exam.date || new Date().toISOString().split('T')[0];
    const examType = exam.examType && SUBJECT_SETS[exam.examType] ? exam.examType : 'LGS';

    // Ayni isim+tarih+turde bir sinav zaten varsa onu kullan - "Yeni Sinav"
    // butonuna cift tiklama veya optik/PDF import akisinda "yeni sinav
    // olustur" secilip import iki kez tetiklenmesi duplike sinav kaydi
    // olusturmasin, sonuclar iki ayri sinava bolunmesin (bkz. audit).
    const nameLower = name.toLowerCase();
    const existing = await this.db.exams
      .where('date').equals(date)
      .filter((e) => e.examType === examType && String(e.name || '').trim().toLowerCase() === nameLower)
      .first();
    if (existing) return existing.id;

    const id = await this.db.exams.add({
      name,
      date,
      description: String(exam.description || '').trim(),
      examType,
    });
    this._notifyChange();
    return id;
  }

  async updateExam(id, data) {
    const res = await this.db.exams.update(Number(id), data);
    this._notifyChange();
    return res;
  }

  async deleteExam(id) {
    const nid = Number(id);
    await this.db.results.where('examId').equals(nid).delete();
    await this.db.exams.delete(nid);
    this._notifyChange();
  }

  async getExam(id) {
    return await this.db.exams.get(Number(id));
  }

  async getAllExams() {
    return await this.db.exams.orderBy('date').reverse().toArray();
  }

  async getExamCount() {
    return await this.db.exams.count();
  }

  async getExamByName(name) {
    const all = await this.db.exams.toArray();
    const qName = normalizeTrText(name);
    return all.find(e => normalizeTrText(e.name) === qName);
  }

  // ---- Results ----
  async addResult(result) {
    const studentId = Number(result.studentId);
    const examId = Number(result.examId);

    const [existing, exam] = await Promise.all([
      this.db.results.where('[studentId+examId]').equals([studentId, examId]).first(),
      this.getExam(examId),
    ]);

    const data = {
      studentId,
      examId,
      subjects: {},
    };

    getSubjectsForExam(exam).forEach(sub => {
      const s = result.subjects?.[sub.key] || {};
      const correct = parseInt(s.correct) || 0;
      const wrong = parseInt(s.wrong) || 0;
      const blank = sub.questions - correct - wrong;
      const net = parseFloat((correct - wrong / 3).toFixed(2));
      data.subjects[sub.key] = { correct, wrong, blank: Math.max(0, blank), net };
      if (s.answers) data.subjects[sub.key].answers = s.answers;
      if (s.marks) data.subjects[sub.key].marks = s.marks;
    });

    let resId;
    if (existing) {
      await this.db.results.update(existing.id, data);
      resId = existing.id;
    } else {
      resId = await this.db.results.add(data);
    }
    this._notifyChange();
    return resId;
  }

  async getResult(studentId, examId) {
    const sid = Number(studentId);
    const eid = Number(examId);
    return await this.db.results
      .where('[studentId+examId]')
      .equals([sid, eid])
      .first();
  }

  async getStudentResults(studentId) {
    const sid = Number(studentId);
    return await this.db.results.where('studentId').equals(sid).toArray();
  }

  async getExamResults(examId) {
    const eid = Number(examId);
    return await this.db.results.where('examId').equals(eid).toArray();
  }

  async getResultCount() {
    return await this.db.results.count();
  }

  async deleteResult(id) {
    return await this.db.results.delete(Number(id));
  }

  async deleteResultByStudentAndExam(studentId, examId) {
    const res = await this.getResult(studentId, examId);
    if (res) {
      await this.db.results.delete(res.id);
      return true;
    }
    return false;
  }

  // High-performance batch import for Excel/PDF
  async batchImportResults(examId, rows) {
    const eid = Number(examId);
    const [allStudents, exam] = await Promise.all([
      this.db.students.toArray(),
      this.getExam(eid),
    ]);
    const examSubjects = getSubjectsForExam(exam);

    // In-memory indexing for lightning fast lookups
    const schoolNoMap = new Map();
    const fullNameMap = new Map();

    allStudents.forEach(s => {
      const cNo = normalizeSchoolNo(s.schoolNumber);
      if (cNo && !cNo.startsWith('AUTO-')) schoolNoMap.set(cNo, s);
      const fn = normalizeTrText(`${s.firstName} ${s.lastName}`);
      if (fn) fullNameMap.set(fn, s);
    });

    let imported = 0;
    let errors = 0;
    let skippedForLimit = 0;
    // allStudents.length'ten baslayip her YENI ogrenci olusturulunca artan
    // canli sayac - bkz. setUserLimit/findOrMatchStudent'taki ayni kontrol.
    let liveStudentCount = allStudents.length;

    await this.db.transaction('rw', [this.db.students, this.db.results], async () => {
      // 1. First pass: find or prepare all students
      for (const item of rows) {
        try {
          const { studentData, subjects } = item;
          const rawSNum = String(studentData.schoolNumber || '').trim();
          const cleanSNum = normalizeSchoolNo(rawSNum);
          const isAuto = !rawSNum || rawSNum.startsWith('AUTO-');

          const fn = String(studentData.firstName || '').trim();
          const ln = String(studentData.lastName || '').trim();
          const cleanName = normalizeTrText(`${fn} ${ln}`);

          let matchedStudent = null;

          // Eşleştirme incelemesinde (importCore.reviewImportMatches) kullanıcının
          // onayladığı öğrenci: sınıf/ad/numara ÜZERİNE YAZILMAZ.
          if (item.matchedStudentId != null) {
            const forced = allStudents.find(s => s.id === Number(item.matchedStudentId));
            if (forced) {
              matchedStudent = forced;
              item._forced = true;
            }
          }

          // Match by school number
          if (!matchedStudent && !item.createNew && !isAuto && cleanSNum && schoolNoMap.has(cleanSNum)) {
            matchedStudent = schoolNoMap.get(cleanSNum);
          } else if (!matchedStudent && !item.createNew && cleanName && fullNameMap.has(cleanName)) {
            // Match by full name
            matchedStudent = fullNameMap.get(cleanName);
          }

          let studentId;
          if (matchedStudent && item._forced) {
            studentId = matchedStudent.id;
          } else if (matchedStudent) {
            studentId = matchedStudent.id;
            const updates = {};
            if (!isAuto && cleanSNum && (!matchedStudent.schoolNumber || matchedStudent.schoolNumber.startsWith('AUTO-'))) {
              updates.schoolNumber = rawSNum;
              matchedStudent.schoolNumber = rawSNum;
              schoolNoMap.set(cleanSNum, matchedStudent);
            }
            if (studentData.className && (!matchedStudent.className || matchedStudent.className !== studentData.className.trim())) {
              updates.className = studentData.className.trim();
              matchedStudent.className = updates.className;
            }
            if (Object.keys(updates).length > 0) {
              await this.db.students.update(studentId, updates);
            }
          } else {
            // Create new student - once limite tabi (bkz. setUserLimit)
            if (this._userLimit != null && liveStudentCount >= this._userLimit) {
              skippedForLimit++;
              continue;
            }
            const newStudent = {
              schoolNumber: rawSNum || `AUTO-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
              firstName: fn || 'Öğrenci',
              lastName: ln || '',
              className: String(studentData.className || '').trim(),
            };
            studentId = await this.db.students.add(newStudent);
            liveStudentCount++;
            newStudent.id = studentId;
            if (!isAuto && cleanSNum) schoolNoMap.set(cleanSNum, newStudent);
            if (cleanName) fullNameMap.set(cleanName, newStudent);
          }

          // Build result payload
          const resultPayload = {
            studentId,
            examId: eid,
            subjects: {},
          };

          examSubjects.forEach(sub => {
            const s = subjects?.[sub.key] || {};
            const correct = parseInt(s.correct) || 0;
            const wrong = parseInt(s.wrong) || 0;
            const blank = sub.questions - correct - wrong;
            const net = parseFloat((correct - wrong / 3).toFixed(2));
            resultPayload.subjects[sub.key] = { correct, wrong, blank: Math.max(0, blank), net };
            // Soru bazlı D/Y/B dizisi (yalnızca Optik/TXT içe aktarımından gelir) -
            // varsa saklanır, konu (kazanım) analizinde kullanılır (bkz. getExamTopicAnalysis)
            if (s.answers) resultPayload.subjects[sub.key].answers = s.answers;
          });

          // Update or add result
          const existingRes = await this.db.results
            .where('[studentId+examId]')
            .equals([studentId, eid])
            .first();

          if (existingRes) {
            await this.db.results.update(existingRes.id, resultPayload);
          } else {
            await this.db.results.add(resultPayload);
          }

          imported++;
        } catch (err) {
          console.error('Batch import item error:', err);
          errors++;
        }
      }
    });

    this._notifyChange();
    return { imported, errors, skippedForLimit };
  }

  // Automatic Data Repair & Deduplication Utility
  async repairAndLinkStudents() {
    const allStudents = await this.db.students.toArray();
    const allResults = await this.db.results.toArray();

    let mergedCount = 0;
    let fixedNamesCount = 0;

    // 1. Fix duplicated names (e.g. "Ahmet Yılmaz Ahmet Yılmaz" -> "Ahmet Yılmaz")
    for (const student of allStudents) {
      let changed = false;
      let fn = student.firstName || '';
      let ln = student.lastName || '';

      if (fn.trim() === ln.trim() && fn.includes(' ')) {
        const parts = fn.trim().split(/\s+/);
        fn = parts.slice(0, -1).join(' ');
        ln = parts[parts.length - 1];
        changed = true;
      }

      if (changed) {
        await this.db.students.update(student.id, { firstName: fn, lastName: ln });
        student.firstName = fn;
        student.lastName = ln;
        fixedNamesCount++;
      }
    }

    // 2. Find and merge duplicates by normalized name
    const nameGroups = new Map();
    allStudents.forEach(s => {
      const key = normalizeTrText(`${s.firstName} ${s.lastName}`);
      if (!nameGroups.has(key)) nameGroups.set(key, []);
      nameGroups.get(key).push(s);
    });

    for (const [key, group] of nameGroups.entries()) {
      if (group.length > 1 && key.length > 1) {
        // Find best primary student: prefer the one with a non-AUTO schoolNumber or most results
        const primary = group.find(s => s.schoolNumber && !s.schoolNumber.startsWith('AUTO-')) || group[0];
        // GÜVENLİK: aynı ad soyadlı İKİ GERÇEK öğrenci (farklı okul no / farklı
        // sınıf) asla birleştirilmez - büyük okulda kaçınılmaz (ör. iki "Ali
        // Yılmaz"); eskiden biri silinip sonuçları diğerine yazılıyordu.
        // Yalnızca otomatik üretilmiş (AUTO-/boş numaralı) ya da aynı numaralı
        // kopyalar, sınıfları da çelişmiyorsa birleştirilir.
        const secondaryList = group.filter(s => {
          if (s.id === primary.id) return false;
          const secNo = normalizeSchoolNo(s.schoolNumber);
          const priNo = normalizeSchoolNo(primary.schoolNumber);
          const secAuto = !secNo || String(s.schoolNumber).startsWith('AUTO-');
          const sameNo = secNo && priNo && secNo === priNo;
          const sc = normalizeClassName(s.className || '');
          const pc = normalizeClassName(primary.className || '');
          const classOk = !sc || !pc || sc === pc;
          return (secAuto || sameNo) && classOk;
        });

        for (const sec of secondaryList) {
          // Re-link all results of secondary to primary
          const secResults = allResults.filter(r => r.studentId === sec.id);
          for (const r of secResults) {
            // Check if primary already has result for this exam
            const primaryHas = allResults.some(pr => pr.studentId === primary.id && pr.examId === r.examId);
            if (!primaryHas) {
              await this.db.results.update(r.id, { studentId: primary.id });
              r.studentId = primary.id;
            } else {
              await this.db.results.delete(r.id);
            }
          }
          // Delete duplicate student
          await this.db.students.delete(sec.id);
          mergedCount++;
        }
      }
    }

    return { mergedCount, fixedNamesCount };
  }

  // ---- Analytics (Optimized for High Performance) ----

  calcTotalNet(result) {
    const totalNet = Object.values(result.subjects || {}).reduce((sum, s) => sum + (s?.net || 0), 0);
    return parseFloat(totalNet.toFixed(2));
  }

  async getExamRankings(examId) {
    const [results, students] = await Promise.all([
      this.getExamResults(examId),
      this.getAllStudents()
    ]);

    const studentMap = {};
    students.forEach(s => { studentMap[s.id] = s; });

    const ranked = results.map(r => ({
      ...r,
      student: studentMap[r.studentId],
      totalNet: this.calcTotalNet(r),
    }));

    ranked.sort((a, b) => b.totalNet - a.totalNet);

    ranked.forEach((item, index) => {
      item.rank = index + 1;
      item.totalStudents = ranked.length;
    });

    return ranked;
  }

  async getStudentTrend(studentId) {
    const [results, exams] = await Promise.all([
      this.getStudentResults(studentId),
      this.getAllExams()
    ]);

    const examMap = {};
    exams.forEach(e => { examMap[e.id] = e; });

    return results
      .filter(r => examMap[r.examId])
      .map(r => ({
        ...r,
        exam: examMap[r.examId],
        totalNet: this.calcTotalNet(r),
      }))
      .sort((a, b) => new Date(a.exam.date) - new Date(b.exam.date));
  }

  async getStudentAlerts(studentId) {
    const trend = await this.getStudentTrend(studentId);
    if (trend.length < 2) return [];

    const alerts = [];
    const latest = trend[trend.length - 1];
    // Aynı sınav türünden en yakın önceki sonucu bul (LGS'yi TYT ile karşılaştırmamak için)
    const prev = [...trend].reverse().slice(1).find(t => t.exam.examType === latest.exam.examType);
    if (!prev) return [];

    getSubjectsForExam(latest.exam).forEach(sub => {
      const currNet = latest.subjects?.[sub.key]?.net || 0;
      const prevNet = prev.subjects?.[sub.key]?.net || 0;
      const diff = parseFloat((currNet - prevNet).toFixed(2));

      if (diff <= -3) {
        alerts.push({ type: 'critical', subject: sub, diff, currNet, prevNet, examName: latest.exam.name });
      } else if (diff < -1) {
        alerts.push({ type: 'warning', subject: sub, diff, currNet, prevNet, examName: latest.exam.name });
      } else if (diff >= 2) {
        alerts.push({ type: 'success', subject: sub, diff, currNet, prevNet, examName: latest.exam.name });
      }
    });

    const totalDiff = parseFloat((latest.totalNet - prev.totalNet).toFixed(2));
    if (totalDiff <= -5) {
      alerts.push({ type: 'critical', subject: { key: 'total', name: 'Toplam Net' }, diff: totalDiff, currNet: latest.totalNet, prevNet: prev.totalNet, examName: latest.exam.name });
    } else if (totalDiff >= 5) {
      alerts.push({ type: 'success', subject: { key: 'total', name: 'Toplam Net' }, diff: totalDiff, currNet: latest.totalNet, prevNet: prev.totalNet, examName: latest.exam.name });
    }

    return alerts;
  }

  // Blazing fast single-batch alerts computation for all students
  async getAllAlerts() {
    const [students, exams, results] = await Promise.all([
      this.getAllStudents(),
      this.getAllExams(),
      this.db.results.toArray()
    ]);

    if (students.length === 0 || exams.length < 2 || results.length === 0) return [];

    const examMap = {};
    exams.forEach(e => { examMap[e.id] = e; });

    const studentResultsMap = {};
    results.forEach(r => {
      if (!studentResultsMap[r.studentId]) studentResultsMap[r.studentId] = [];
      if (examMap[r.examId]) {
        studentResultsMap[r.studentId].push({
          ...r,
          exam: examMap[r.examId],
          totalNet: this.calcTotalNet(r)
        });
      }
    });

    const allAlerts = [];
    for (const student of students) {
      const trend = studentResultsMap[student.id];
      if (!trend || trend.length < 2) continue;

      trend.sort((a, b) => new Date(a.exam.date) - new Date(b.exam.date));

      const latest = trend[trend.length - 1];
      const prev = [...trend].reverse().slice(1).find(t => t.exam.examType === latest.exam.examType);
      if (!prev) continue;

      getSubjectsForExam(latest.exam).forEach(sub => {
        const currNet = latest.subjects?.[sub.key]?.net || 0;
        const prevNet = prev.subjects?.[sub.key]?.net || 0;
        const diff = parseFloat((currNet - prevNet).toFixed(2));

        if (diff <= -3) {
          allAlerts.push({ type: 'critical', subject: sub, diff, currNet, prevNet, examName: latest.exam.name, student });
        } else if (diff < -1) {
          allAlerts.push({ type: 'warning', subject: sub, diff, currNet, prevNet, examName: latest.exam.name, student });
        } else if (diff >= 2) {
          allAlerts.push({ type: 'success', subject: sub, diff, currNet, prevNet, examName: latest.exam.name, student });
        }
      });

      const totalDiff = parseFloat((latest.totalNet - prev.totalNet).toFixed(2));
      if (totalDiff <= -5) {
        allAlerts.push({ type: 'critical', subject: { key: 'total', name: 'Toplam Net' }, diff: totalDiff, currNet: latest.totalNet, prevNet: prev.totalNet, examName: latest.exam.name, student });
      } else if (totalDiff >= 5) {
        allAlerts.push({ type: 'success', subject: { key: 'total', name: 'Toplam Net' }, diff: totalDiff, currNet: latest.totalNet, prevNet: prev.totalNet, examName: latest.exam.name, student });
      }
    }

    const priority = { critical: 0, warning: 1, success: 2 };
    allAlerts.sort((a, b) => priority[a.type] - priority[b.type]);
    return allAlerts;
  }

  async getExamAverages(examId) {
    const [results, exam] = await Promise.all([
      this.getExamResults(examId),
      this.getExam(examId),
    ]);
    if (results.length === 0) return null;

    const averages = {};
    let totalNetSum = 0;

    getSubjectsForExam(exam).forEach(sub => {
      let sum = 0;
      let count = 0;
      results.forEach(r => {
        if (r.subjects?.[sub.key]) {
          sum += r.subjects[sub.key].net;
          count++;
        }
      });
      averages[sub.key] = count > 0 ? parseFloat((sum / count).toFixed(2)) : 0;
    });

    results.forEach(r => {
      totalNetSum += this.calcTotalNet(r);
    });

    averages.totalNet = parseFloat((totalNetSum / results.length).toFixed(2));
    averages.studentCount = results.length;

    return averages;
  }

  async getAllExamsAverages() {
    const [exams, results, students] = await Promise.all([
      this.getAllExams(),
      this.db.results.toArray(),
      this.db.students.toArray(),
    ]);

    // '9/A' -> '9' gibi kademeyi çıkarır (bkz. App.parseClassName - burada
    // App'e bağımlı olmamak için aynı mantık küçük bir yardımcıya kopyalandı).
    const gradeOf = (className) => {
      const m = String(className || '').trim().match(/^(\d+)/);
      return m ? m[1] : null;
    };
    const studentGradeMap = new Map(students.map(s => [s.id, gradeOf(s.className)]));

    const examResultsMap = {};
    results.forEach(r => {
      if (!examResultsMap[r.examId]) examResultsMap[r.examId] = [];
      examResultsMap[r.examId].push(r);
    });

    const averagesMap = {};
    exams.forEach(exam => {
      const eResults = examResultsMap[exam.id] || [];
      if (eResults.length === 0) {
        averagesMap[exam.id] = null;
        return;
      }

      const averages = {};
      let totalNetSum = 0;

      getSubjectsForExam(exam).forEach(sub => {
        let sum = 0;
        let count = 0;
        eResults.forEach(r => {
          if (r.subjects?.[sub.key]) {
            sum += r.subjects[sub.key].net;
            count++;
          }
        });
        averages[sub.key] = count > 0 ? parseFloat((sum / count).toFixed(2)) : 0;
      });

      let highestNet = -Infinity, lowestNet = Infinity;
      eResults.forEach(r => {
        const net = this.calcTotalNet(r);
        totalNetSum += net;
        if (net > highestNet) highestNet = net;
        if (net < lowestNet) lowestNet = net;
      });

      averages.totalNet = parseFloat((totalNetSum / eResults.length).toFixed(2));
      averages.studentCount = eResults.length;
      averages.highestNet = parseFloat(highestNet.toFixed(2));
      averages.lowestNet = parseFloat(lowestNet.toFixed(2));

      // Bir denemenin "kademesi" diye ayrı bir alanı yok - katılımcıların
      // sınıflarından (baskın kademe, >=%60) TÜRETİLİR. Katılımcılar birden
      // fazla kademeye dağılmışsa (baskın çoğunluk yoksa) null - çağıran
      // taraf bunu "Diğer/Karışık" grubunda toplar (bkz. admin-panel-prompt.md
      // bölüm 7 - kademeye göre gruplu deneme listesi).
      const gradeCounts = {};
      eResults.forEach(r => {
        const grade = studentGradeMap.get(r.studentId);
        if (grade) gradeCounts[grade] = (gradeCounts[grade] || 0) + 1;
      });
      const gradeEntries = Object.entries(gradeCounts).sort((a, b) => b[1] - a[1]);
      averages.dominantGrade = (gradeEntries.length && gradeEntries[0][1] / eResults.length >= 0.6)
        ? gradeEntries[0][0] : null;

      averagesMap[exam.id] = averages;
    });

    return averagesMap;
  }

  // ---- Konu (Kazanım) Analizi ----
  // exam.topicMap (bkz. ImportOptical.loadAnswerKeyExcel) her ders için dizilim
  // sırasına göre [{dizilim, soruId, kazanim}, ...] tutar; sonuçlardaki
  // subjects[key].answers (yalnızca Optik/TXT içe aktarımından gelir - bkz.
  // batchImportResults) ise AYNI SIRADA ['D','Y','B',...] tutar. İkisi index'e
  // göre eşleştirilerek soru/konu bazlı başarı oranı hesaplanır. topicMap ya
  // da answers yoksa (Excel/PDF/manuel sonuç girişi, ya da cevap anahtarı hiç
  // Excel'den yüklenmemiş) analiz yapılamaz - null/hasData:false döner.
  _buildQuestionStats(exam, results) {
    const topicMap = exam?.topicMap;
    if (!topicMap || Object.keys(topicMap).length === 0) return null;

    const questionStats = [];
    Object.entries(topicMap).forEach(([subjectKey, entries]) => {
      const sub = SUBJECT_LOOKUP[subjectKey];
      (entries || []).forEach((entry, idx) => {
        let correct = 0, wrong = 0, blank = 0, total = 0;
        results.forEach(r => {
          const answers = r.subjects?.[subjectKey]?.answers;
          if (!answers || answers[idx] == null) return;
          total++;
          if (answers[idx] === 'D') correct++;
          else if (answers[idx] === 'Y') wrong++;
          else if (answers[idx] === 'B') blank++;
        });
        if (total === 0) return;
        questionStats.push({
          subjectKey,
          subjectName: sub?.name || subjectKey,
          subjectColor: sub?.color || '#0D9488',
          dizilim: entry.dizilim,
          soruId: entry.soruId,
          kazanim: entry.kazanim || '(Kazanım belirtilmemiş)',
          correct, wrong, blank, total,
          successRate: parseFloat((correct / total * 100).toFixed(1)),
        });
      });
    });
    return questionStats;
  }

  _buildTopicStats(questionStats) {
    const byTopic = new Map();
    questionStats.forEach(q => {
      const key = `${q.subjectKey}::${q.kazanim}`;
      if (!byTopic.has(key)) {
        byTopic.set(key, { subjectKey: q.subjectKey, subjectName: q.subjectName, subjectColor: q.subjectColor, kazanim: q.kazanim, correct: 0, wrong: 0, blank: 0, total: 0, questionCount: 0 });
      }
      const t = byTopic.get(key);
      t.correct += q.correct; t.wrong += q.wrong; t.blank += q.blank; t.total += q.total; t.questionCount++;
    });

    return [...byTopic.values()]
      .map(t => ({ ...t, successRate: parseFloat((t.correct / t.total * 100).toFixed(1)) }))
      .sort((a, b) => a.successRate - b.successRate);
  }

  // Sınıf/deneme geneli: bu denemede hangi soru en çok yanlış/boş yapılmış,
  // hangi konu en az anlaşılmış (bkz. app.js renderExamDetail)
  async getExamTopicAnalysis(examId) {
    const [exam, results] = await Promise.all([
      this.getExam(examId),
      this.getExamResults(examId),
    ]);
    const questionStats = this._buildQuestionStats(exam, results);
    if (!questionStats) return null;
    if (questionStats.length === 0) return { hasData: false, questionStats: [], topicStats: [] };

    return {
      hasData: true,
      questionStats: [...questionStats].sort((a, b) => a.successRate - b.successRate),
      topicStats: this._buildTopicStats(questionStats),
    };
  }

  // Tek öğrenci + tek deneme: bu öğrencinin bu denemede zayıf olduğu konular
  // (bkz. app.js renderStudentProfile / onProfileExamChange)
  async getStudentTopicAnalysis(studentId, examId) {
    if (!examId) return null;
    const [exam, result] = await Promise.all([
      this.getExam(examId),
      this.getResult(studentId, examId),
    ]);
    if (!result) return null;
    const questionStats = this._buildQuestionStats(exam, [result]);
    if (!questionStats) return null;
    if (questionStats.length === 0) return { hasData: false, topicStats: [] };

    // Öğrenci bazında yalnızca tek kişilik veri olduğu için soru listesi yerine
    // doğrudan konu bazlı özet (en zayıftan güçlüye) daha anlamlı
    return { hasData: true, topicStats: this._buildTopicStats(questionStats) };
  }

  // Export all data as JSON
  async exportData() {
    const [students, exams, results] = await Promise.all([
      this.getAllStudents(),
      this.getAllExams(),
      this.db.results.toArray()
    ]);
    // source==='platform_admin' satirlar (bkz. syncPlatformAdminData) BULUT
    // SENKRONUNA (api/admin/sync) ASLA gonderilmemeli - sunucu bu id'leri
    // _org_scoped_id ile ayni okulun kendi id blogunda gercek platform_admin
    // satiriyla CAKISTIRIR (id ayni kalir), push'u INSERT hatasiyla bozar.
    const ownOnly = (arr) => arr.filter(r => r.source !== 'platform_admin');
    return {
      students: ownOnly(students), exams: ownOnly(exams), results: ownOnly(results),
      exportDate: new Date().toISOString(),
    };
  }

  // Platform admin'in (Aktif Okul uzerinden) bu okula DOGRUDAN ekledigi
  // ogrenci/deneme/sonuclari (source='platform_admin') yerel Dexie'ye
  // salt-okunur olarak isler - "replace by source": gelen sette olmayan
  // eski platform_admin satirlari (platform tarafinda silinmis/degismis
  // olabilir) once temizlenir, sonra gelenler upsert edilir. importData'nin
  // aksine (o hic silme yapmaz, bkz. js/sync.js) burada silme GEREKLI -
  // aksi halde platform admin bir kaydi Aktif Okul'dan silince okulun
  // yerelinde yetim kalirdi.
  async syncPlatformAdminData(payload) {
    if (!payload) return;
    this._suppressOutbox = true; // platform verisi sunucuya geri gönderilmez
    try {
    // Sınıf öğretmeninin sildiği öğrenciler (sunucu mezar taşları) yerelde de silinir.
    if (Array.isArray(payload.removedStudentIds) && payload.removedStudentIds.length) {
      for (const sid of payload.removedStudentIds) {
        await this.db.results.where('studentId').equals(Number(sid)).delete();
        await this.db.students.delete(Number(sid));
      }
    }
    const tables = [
      { table: this.db.students, incoming: payload.students },
      { table: this.db.exams, incoming: payload.exams },
      { table: this.db.results, incoming: payload.results },
    ];
    for (const { table, incoming } of tables) {
      const rows = Array.isArray(incoming) ? incoming : [];
      const incomingIds = new Set(rows.map(inc => inc.id));
      const staleIds = await table
        .filter(r => r.source === 'platform_admin' && !incomingIds.has(r.id))
        .primaryKeys();
      if (staleIds.length) await table.bulkDelete(staleIds);
      if (rows.length) {
        await table.bulkPut(rows.map(r => ({ ...r, source: 'platform_admin' })));
      }
    }
    } finally {
      this._suppressOutbox = false;
    }
    // _notifyChange BİLEREK çağrılmaz: platform_admin satırları sunucuya hiç
    // gönderilmez (exportData onları ayıklar) - eskiden her açılışta gereksiz
    // bir TAM gönderim tetikleniyor, bayat bir tarayıcının verisini sunucuya
    // geri yazıyordu (bkz. 5A, replaceOwnDataFromServer).
  }

  // Import data from JSON
  // Import data from JSON or Cloud Sync
  async importData(data) {
    if (!data) return;

    // 1. Students
    if (data.students && Array.isArray(data.students)) {
      for (const s of data.students) {
        if (s && s.id) {
          await this.db.students.put(s);
        } else if (s) {
          await this.addStudent(s, { enforceLimit: false });
        }
      }
    }

    // 2. Exams
    if (data.exams && Array.isArray(data.exams)) {
      for (const e of data.exams) {
        if (e && e.id) {
          await this.db.exams.put(e);
        } else if (e) {
          const existing = await this.getExamByName(e.name);
          if (!existing) await this.addExam(e);
        }
      }
    }

    // 3. Results
    if (data.results && Array.isArray(data.results)) {
      for (const r of data.results) {
        if (r) {
          await this.db.results.put(r);
        }
      }
    }

    this._notifyChange();
  }

  // Clear only all students and their results (keeps exams intact)
  async clearAllStudents() {
    // clear() Dexie kancalarını tetiklemez - silme sunucuya ulaşsın diye kayıt
    // bazında silinir; kullanıcı arayüzde onayladığı için "toplu silme" işaretli.
    await this._deleteOwnRows(['results', 'students']);
    this._notifyChange();
  }

  async _deleteOwnRows(tables) {
    this._massDelete = true;
    try {
      for (const name of tables) {
        const ids = await this.db.table(name).filter(r => r.source !== 'platform_admin').primaryKeys();
        if (ids.length) await this.db.table(name).bulkDelete(ids);
      }
    } finally {
      this._massDelete = false;
    }
  }

  // ---- Optik Format Profilleri (kullanıcı tarafından kalibre edilmiş, kalıcı) ----
  async addOptikProfile(profile) {
    const id = await this.db.optikProfiles.add({
      ...profile,
      builtIn: false,
      createdAt: new Date().toISOString(),
    });
    this._notifyChange();
    return id;
  }

  async getCustomOptikProfiles() {
    return await this.db.optikProfiles.toArray();
  }

  async updateOptikProfile(id, data) {
    const res = await this.db.optikProfiles.update(Number(id), data);
    this._notifyChange();
    return res;
  }

  async deleteOptikProfile(id) {
    await this.db.optikProfiles.delete(Number(id));
    this._notifyChange();
  }

  // ---- Sütun Eşleştirme Şablonları (Excel/CSV/PDF içe aktarımı için) ----
  async addColumnMappingProfile(profile) {
    const id = await this.db.columnMappingProfiles.add({
      ...profile,
      createdAt: new Date().toISOString(),
    });
    this._notifyChange();
    return id;
  }

  async getColumnMappingProfiles(examType) {
    const all = await this.db.columnMappingProfiles.toArray();
    return examType ? all.filter(p => p.examType === examType) : all;
  }

  async deleteColumnMappingProfile(id) {
    await this.db.columnMappingProfiles.delete(Number(id));
    this._notifyChange();
  }

  // Clear all data
  async clearAllData() {
    await this._deleteOwnRows(['results', 'exams', 'students']);
    this._notifyChange();
  }
}

// Singleton
const db = new Database();

// 5B: sunucuya henüz gitmemiş değişiklik varken (ya da giden kutusuna yazma
// sürerken) sekme kapatılırsa tarayıcının standart "ayrılmak istiyor musunuz"
// uyarısı gösterilir - değişiklik bu cihazda bekler, sessizce kaybolmaz.
window.addEventListener('beforeunload', (e) => {
  try {
    if ((db._outboxWritesInFlight || 0) > 0 || db.getPendingSync()) {
      e.preventDefault();
      e.returnValue = '';
    }
  } catch (err) { /* depolama kapalı */ }
});
