// ============================================
// LGS Deneme Takip - Import Module - PDF Sekmesi
// ============================================
// Bu nesne js/import.js içinde diğer parçalarla Object.assign edilerek
// tek bir ImportModule oluşturur - tüm parçalar aynı `this` durumunu
// (parsedData, columnMapping, _opticalProfiles vb.) paylaşır.

const ImportPDF = {

  // ---- PDF Import ----
  renderPDFImport() {
    return `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title"><span class="card-icon">📄</span> PDF Dosyasından Toplu Giriş</h3>
        </div>

        <div class="drop-zone" id="pdf-drop-zone">
          <div class="drop-icon">📄</div>
          <h3>Deneme sonuç PDF'ini sürükleyip bırakın</h3>
          <p>veya dosya seçmek için tıklayın (.pdf)</p>
          <input type="file" id="pdf-file-input" accept=".pdf" style="display:none">
        </div>

        <div class="form-row mt-2">
          <div class="form-group">
            <label class="form-label">Deneme Seçin veya Yeni Oluşturun</label>
            <select class="form-select" id="pdf-exam-select">
              <option value="">-- Deneme seçin --</option>
              <option value="__new__">+ Yeni Deneme Oluştur</option>
            </select>
          </div>
          <div class="form-group" id="pdf-new-exam-group" style="display:none">
            <label class="form-label">Yeni Deneme Adı</label>
            <div class="form-inline">
              <input type="text" class="form-input" id="pdf-new-exam-name" placeholder="Örn: Deneme 5">
              <input type="date" class="form-input" id="pdf-new-exam-date" style="width:180px">
            </div>
          </div>
        </div>
        <div class="form-row" id="pdf-new-exam-type-row" style="display:none">
          <div class="form-group">
            <label class="form-label">Yeni Denemenin Sınav Türü</label>
            <select class="form-select" id="pdf-new-exam-type" onchange="ImportModule.onImportExamSelectChange('pdf')">
              ${Object.keys(EXAM_TYPE_LABELS).map(t => `<option value="${t}">${EXAM_TYPE_LABELS[t]}</option>`).join('')}
            </select>
          </div>
        </div>

        <div id="pdf-processing" style="display:none" class="mt-2">
          <div style="text-align:center;padding:40px">
            <div class="loading-spinner" style="width:40px;height:40px;border-width:3px;margin:0 auto"></div>
            <p class="text-muted mt-2">PDF işleniyor, lütfen bekleyin...</p>
          </div>
        </div>

        <div id="pdf-preview-section" style="display:none" class="mt-2">
          <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
            <div style="display:flex;align-items:center;gap:8px">
              <h3 class="card-title"><span class="card-icon">👁️</span> PDF Önizleme & Ayıklanan Tablo</h3>
              <span class="badge badge-info" id="pdf-preview-count"></span>
            </div>
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
              <button type="button" class="btn btn-primary btn-sm" onclick="ImportModule.downloadPDFAsCSV()">📥 CSV Olarak İndir (.csv)</button>
              <button type="button" class="btn btn-secondary btn-sm" onclick="ImportModule.downloadPDFAsExcel()">📊 Excel (.xlsx) Olarak İndir</button>
            </div>
          </div>

          <div id="pdf-mapping-template-bar"></div>
          <div id="pdf-column-mapping" class="column-mapping mb-2"></div>

          <div id="pdf-preview-table" class="preview-table-container"></div>

          <div style="margin-top:16px;display:flex;gap:12px;justify-content:flex-end;align-items:center;">
            <span class="text-muted" id="pdf-error-count"></span>
            <button class="btn btn-ghost" onclick="ImportModule.clearPDFPreview()">İptal</button>
            <button class="btn btn-success btn-lg" onclick="ImportModule.importPDFData()">
              ✅ Verileri İçe Aktar
            </button>
          </div>
        </div>
      </div>
    `;
  },

  // ---- Process PDF File (Advanced Structure & Table Extraction) ----
  async processPDFFile(file) {
    try {
      document.getElementById('pdf-processing').style.display = '';
      document.getElementById('pdf-preview-section').style.display = 'none';

      await Kutuphane.yukle('pdf');
      const buffer = await file.arrayBuffer();
      const pdf = await pdfjsLib.getDocument({ data: buffer }).promise;

      // Extract raw text lines across all pages
      const rawPages = await this.extractPDFRawPages(pdf);

      // 1. Sütun konumlu liste (NO | OKUL | SINIF | ADI SOYADI | D Y NET x6 -
      //    ör. Deneme Kitap Merkezi "PUANI sıralı liste"). Boş hücreleri ve
      //    ayrı satırlara bölünmüş sözel/sayısal oturumları doğru işler.
      let extractedTable = this.parseColumnarDenemePDF(rawPages);
      if (extractedTable && extractedTable.mergedCount > 0) {
        UI.toast(`${extractedTable.mergedCount} öğrencinin ayrı satırlardaki sözel ve sayısal oturumları tek satırda birleştirildi.`, 'info');
      }

      // 2. Try specialized Deneme Result List Parser (e.g. Haruniye, Nartest, KDS, Karnemiz vb.)
      if (!extractedTable || extractedTable.rows.length === 0) {
        extractedTable = this.parseDenemeListPDF(rawPages);
      }

      // 3. If not a standard deneme list, fallback to generalized geometric table extraction
      if (!extractedTable || extractedTable.rows.length === 0) {
        extractedTable = await this.extractStructuredPDFTable(pdf, rawPages);
      }

      document.getElementById('pdf-processing').style.display = 'none';

      if (!extractedTable || extractedTable.rows.length === 0) {
        UI.toast('PDF dosyasında okunabilir tablo verisi bulunamadı', 'danger');
        return;
      }

      this.currentFile = file;
      this.headers = extractedTable.headers;
      this.parsedData = extractedTable.rows;

      await this.showPDFPreview(extractedTable.headers, extractedTable.rows);
    } catch (err) {
      console.error('PDF parse error:', err);
      document.getElementById('pdf-processing').style.display = 'none';
      UI.toast('PDF okunurken hata oluştu: ' + err.message, 'danger');
    }
  },

  // Extract raw text lines from PDF pages
  async extractPDFRawPages(pdf) {
    const rawPages = [];

    for (let pageNum = 1; pageNum <= pdf.numPages; pageNum++) {
      const page = await pdf.getPage(pageNum);
      const textContent = await page.getTextContent();

      const items = textContent.items
        .map(item => ({
          text: item.str.trim(),
          x: item.transform[4],
          y: item.transform[5],
          width: item.width || (item.str.length * 6),
          height: item.height || Math.abs(item.transform[0]) || 10,
        }))
        .filter(item => item.text.length > 0);

      if (items.length === 0) continue;

      items.sort((a, b) => b.y - a.y);

      const lines = [];
      let curLine = [items[0]];
      let curY = items[0].y;

      for (let i = 1; i < items.length; i++) {
        const it = items[i];
        if (Math.abs(it.y - curY) <= 5.0) {
          curLine.push(it);
        } else {
          curLine.sort((a, b) => a.x - b.x);
          lines.push(curLine);
          curLine = [it];
          curY = it.y;
        }
      }
      if (curLine.length > 0) {
        curLine.sort((a, b) => a.x - b.x);
        lines.push(curLine);
      }

      rawPages.push({ pageNum, lines });
    }

    return rawPages;
  },

  // ---- Sütun konumlu deneme listesi ----
  // Başlıktaki D/Y/NET hücrelerinin x konumlarından sütunları çıkarır ve her
  // değeri en yakın sütuna yerleştirir; böylece boş bırakılan hücreler (girilmeyen
  // oturum, gösterilmeyen net) sonraki değerleri kaydırmaz. Yalnızca sınıf sütunu
  // ad soyaddan ÖNCE gelen düzende devreye girer (eski ayrıştırıcının
  // okuyamadığı biçim); diğer biçimler parseDenemeListPDF'e kalır.
  // 7-8. sınıfta sözel ve sayısal oturum ayrı satırlarda gelebilir; aynı
  // öğrencinin tamamlayıcı satırları (okul no ya da benzer ad + aynı sınıf) birleştirilir.
  parseColumnarDenemePDF(rawPages) {
    const norm = (t) => normalizeTrText(t);
    const center = (it) => it.x + (it.width || 0) / 2;
    const SUBJECTS = [
      { key: 'turkce', kw: ['turkce', 'türkçe'] },
      { key: 'inkilap', kw: ['sosyal', 'inkilap', 'inkılap', 'tc ink', 't c ink'] },
      { key: 'din', kw: ['din'] },
      { key: 'ingilizce', kw: ['ingilizce', 'İngilizce', 'yabanc'] },
      { key: 'matematik', kw: ['matematik'] },
      { key: 'fen', kw: ['fen'] },
    ];
    const SOZEL = ['turkce', 'inkilap', 'din', 'ingilizce'];
    const SAYISAL = ['matematik', 'fen'];

    // Sayfadaki başlık geometrisini bulur (yoksa null)
    const findLayout = (page) => {
      const lines = page.lines;
      for (let li = 0; li < lines.length; li++) {
        const line = lines[li];
        const nets = line.filter(it => norm(it.text) === 'net');
        const ds = line.filter(it => norm(it.text) === 'd');
        if (nets.length < 6 || ds.length < 6) continue;
        const hy = line[0].y;
        // Başlık birkaç alt satıra dağılmış olabilir (NO/OKUL/SINIF biraz aşağıda)
        const near = [];
        lines.forEach(l => l.forEach(it => { if (Math.abs(it.y - hy) <= 8) near.push(it); }));
        const above = [];
        lines.forEach(l => l.forEach(it => { if (it.y > hy + 4 && it.y <= hy + 40) above.push(it); }));

        const sorted = near.slice().sort((a, b) => a.x - b.x);
        const triplets = [];
        sorted.forEach((it, i) => {
          if (norm(it.text) !== 'd') return;
          const y = sorted.slice(i + 1).find(o => norm(o.text) === 'y' && o.x > it.x && o.x - it.x < 40);
          if (!y) return;
          const n = sorted.find(o => norm(o.text) === 'net' && o.x > y.x && o.x - y.x < 40);
          if (!n) return;
          triplets.push({ d: center(it), y: center(y), n: center(n), left: it.x });
        });
        if (triplets.length < 6) continue;

        const findHdr = (pred) => near.find(it => pred(norm(it.text)));
        const nameH = findHdr(t => t.includes('adi soyadi') || t.includes('adı soyadı') || t.includes('ad soyad') || t === 'adı soyadı');
        const classH = findHdr(t => t === 'sinif' || t === 'sınıf' || t === 'şube' || t === 'sube' || t === 'sınıf şube');
        if (!nameH || !classH || center(classH) >= nameH.x) return null; // farklı düzen
        const noH = findHdr(t => t === 'no' || t === 'öğrenci no' || t === 'ogrenci no' || t === 'okul no');
        const okulH = findHdr(t => t === 'okul' || t === 'kurum');
        const siraH = findHdr(t => t === 'sıra' || t === 'sira');
        const puanH = near.concat(above).find(it => /^puan/.test(norm(it.text)) && it.x > triplets[triplets.length - 1].n);

        // Ders adlarını üstteki başlıktan eşleştir; bulunamazsa LGS sırası
        const order = ['turkce', 'inkilap', 'din', 'ingilizce', 'matematik', 'fen'];
        const cols = triplets.slice(0, 6).map((t, i) => {
          let best = null, bestDist = Infinity;
          above.forEach(lbl => {
            const lt = norm(lbl.text);
            const sub = SUBJECTS.find(s => s.kw.some(k => lt.includes(norm(k))));
            if (!sub) return;
            const dist = Math.abs(center(lbl) - t.y);
            if (dist < bestDist && dist < 35) { bestDist = dist; best = sub.key; }
          });
          return { ...t, key: best || order[i] };
        });
        if (new Set(cols.map(c => c.key)).size !== 6) cols.forEach((c, i) => { c.key = order[i]; });

        return {
          siraC: siraH ? center(siraH) : null,
          noC: noH ? center(noH) : null,
          okulC: okulH ? center(okulH) : null,
          classC: center(classH),
          subjectLeft: cols[0].left - 6,
          cols,
          puanC: puanH ? center(puanH) : null,
        };
      }
      return null;
    };

    let layout = null;
    const parsed = [];

    rawPages.forEach(page => {
      const pageLayout = findLayout(page);
      if (pageLayout === null && !layout) return;
      if (pageLayout) layout = pageLayout;
      const L = layout;
      const cells = [];
      L.cols.forEach(c => {
        cells.push({ key: c.key, f: 'd', c: c.d });
        cells.push({ key: c.key, f: 'y', c: c.y });
        cells.push({ key: c.key, f: 'n', c: c.n });
      });
      const lastNet = L.cols[L.cols.length - 1].n;

      page.lines.forEach(line => {
        // Hücre içinde boşlukla birleşik sayıları ayır (ör. "20 0")
        const items = [];
        line.forEach(it => {
          const parts = it.text.split(/\s+/).filter(Boolean);
          if (it.x >= L.subjectLeft && parts.length > 1 && parts.every(p => /^-?[\d.,]+$/.test(p))) {
            const cw = (it.width || it.text.length * 5) / it.text.length;
            let off = 0;
            parts.forEach(p => {
              const idx = it.text.indexOf(p, off);
              items.push({ ...it, text: p, x: it.x + idx * cw, width: p.length * cw });
              off = idx + p.length;
            });
          } else {
            items.push(it);
          }
        });
        items.sort((a, b) => a.x - b.x);
        if (!items.length || !/^\d{1,4}$/.test(items[0].text)) return;
        if (items[0].x >= L.subjectLeft) return;

        const sira = items[0].text;
        const front = items.slice(1).filter(it => it.x < L.subjectLeft);
        const back = items.filter(it => it.x >= L.subjectLeft);

        let no = '', okul = '', cls = '';
        const nameParts = [];
        front.forEach(it => {
          const t = it.text.trim();
          const isClass = /^(?:[5-9]|1[0-2])\s*[\/\-.]?\s*[A-Za-zÇĞİÖŞÜçğıöşü]$/.test(t);
          if (isClass && !cls && Math.abs(center(it) - L.classC) < 30) { cls = t; return; }
          if (/^[\d*\s]+$/.test(t)) {
            const dNo = L.noC != null ? Math.abs(center(it) - L.noC) : Infinity;
            const dOk = L.okulC != null ? Math.abs(center(it) - L.okulC) : Infinity;
            if (dOk < dNo) okul += t; else no += (no ? ' ' : '') + t;
            return;
          }
          if (/[A-Za-zÇĞİÖŞÜçğıöşü*]/.test(t)) nameParts.push(t);
        });
        const fullName = nameParts.join(' ').replace(/\s+/g, ' ').trim();
        if (!fullName) return;
        // OCR ile bozulmuş numara (yıldız / iç boşluk) yanlış eşleştirmeye yol açmasın
        if (/[*\s]/.test(no)) no = '';

        const vals = {};
        let puan = '';
        back.forEach(it => {
          const t = it.text.trim();
          if (!/^-?[\d.,]+$/.test(t)) return;
          const c = center(it);
          if (c > lastNet + 12) {
            if (L.puanC != null && Math.abs(c - L.puanC) < 25 && /,\d{2,}$|\.\d{2,}$/.test(t)) puan = t;
            return;
          }
          let best = null, bestDist = Infinity;
          cells.forEach(cell => {
            const dist = Math.abs(c - cell.c);
            if (dist < bestDist) { bestDist = dist; best = cell; }
          });
          if (!best || bestDist > 12) return;
          const k = `${best.key}_${best.f}`;
          if (vals[k] == null) vals[k] = t;
        });

        const subj = {};
        L.cols.forEach(c => {
          const d = vals[`${c.key}_d`], y = vals[`${c.key}_y`], n = vals[`${c.key}_n`];
          if (d == null && n == null) { subj[c.key] = null; return; } // oturuma girmemiş
          const di = parseInt(d, 10) || 0;
          const yi = parseInt(y, 10) || 0;
          const net = n != null ? n : (di - yi / 3).toFixed(2).replace('.', ',');
          subj[c.key] = { d: String(di), y: String(yi), n: net };
        });
        parsed.push({ sira, no, okul, cls, fullName, subj, puan });
      });
    });

    if (parsed.length < 2) return null;

    // ---- Ayrı satırlardaki sözel / sayısal oturumları birleştir ----
    const taken = (r, keys) => keys.some(k => r.subj[k] && (+r.subj[k].d > 0 || +r.subj[k].y > 0));
    const fold = (s) => this._foldTr ? this._foldTr(s).replace(/[^a-z]/g, '') : norm(s).replace(/[^a-zçğıöşü]/g, '');
    const sim = (a, b) => {
      if (!a || !b) return 0;
      const m = a.length, n = b.length;
      const dp = Array.from({ length: m + 1 }, (_, i) => [i, ...Array(n).fill(0)]);
      for (let j = 1; j <= n; j++) dp[0][j] = j;
      for (let i = 1; i <= m; i++) {
        for (let j = 1; j <= n; j++) {
          dp[i][j] = Math.min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
        }
      }
      return 1 - dp[m][n] / Math.max(m, n);
    };
    const nameQuality = (s) => [-(s.match(/\*/g) || []).length, -s.split(' ').filter(p => p.length === 1).length, s.length];
    // Eşitlikte okul numarası okunmuş satırın adı tercih edilir
    const better = (ra, rb) => {
      const qa = [...nameQuality(ra.fullName), ra.no ? 1 : 0];
      const qb = [...nameQuality(rb.fullName), rb.no ? 1 : 0];
      for (let i = 0; i < qa.length; i++) if (qa[i] !== qb[i]) return qa[i] > qb[i] ? ra.fullName : rb.fullName;
      return ra.fullName;
    };

    parsed.forEach(r => {
      r.hasSozel = taken(r, SOZEL);
      r.hasSayisal = taken(r, SAYISAL);
    });
    const used = new Set();
    let mergedCount = 0;
    const out = [];
    parsed.forEach((r, i) => {
      if (used.has(i)) return;
      let row = r;
      if (r.hasSozel !== r.hasSayisal) {
        const noA = normalizeSchoolNo(r.no);
        const fa = fold(r.fullName);
        const clsA = normalizeClassName(r.cls);
        let bestJ = -1, bestScore = 0;
        parsed.forEach((o, j) => {
          if (j === i || used.has(j) || o.hasSozel === o.hasSayisal || o.hasSozel === r.hasSozel) return;
          const clsB = normalizeClassName(o.cls);
          if (clsA && clsB && clsA !== clsB) return;
          const noB = normalizeSchoolNo(o.no);
          const s = sim(fa, fold(o.fullName));
          let score = 0;
          if (noA && noA === noB && s >= 0.5) score = 2 + s;
          else if (s === 1) score = 1.5;
          else if ((!noA || !noB) && s >= 0.8) score = s;
          if (score > bestScore) { bestScore = score; bestJ = j; }
        });
        if (bestJ >= 0) {
          const o = parsed[bestJ];
          used.add(bestJ);
          mergedCount++;
          const soz = r.hasSozel ? r : o;
          const say = r.hasSozel ? o : r;
          const subj = {};
          SOZEL.forEach(k => { subj[k] = soz.subj[k]; });
          SAYISAL.forEach(k => { subj[k] = say.subj[k]; });
          row = {
            sira: r.sira,
            no: r.no || o.no,
            okul: r.okul || o.okul,
            cls: r.cls || o.cls,
            fullName: better(r, o),
            subj,
            puan: '', // iki oturumun ayrı puanları birleşik puanı vermez
          };
        }
      }
      used.add(i);
      out.push(row);
    });

    const order = ['turkce', 'inkilap', 'din', 'ingilizce', 'matematik', 'fen'];
    const dataRows = out.map(r => {
      const row = [r.sira, r.no, r.fullName, normalizeClassName(r.cls)];
      order.forEach(k => {
        const s = r.subj[k];
        row.push(s ? s.d : '', s ? s.y : '', s ? s.n : '');
      });
      row.push(r.puan);
      return row;
    });

    return { headers: this._denemeListHeaders(), rows: dataRows, mergedCount };
  },

  _denemeListHeaders() {
    return [
      'sıra', 'Öğrenci OKUL NO', 'Ögrenci ve ad soyad', 'Ögrenci sınıfı',
      'TÜRKÇE doğru', 'TÜRKÇE Yanlış', 'TÜRKÇE Net',
      'SOSYAL BİLGİLER ve inkilap Doğru', 'SOSYAL BİLGİLER  ve inkilap Yanlış', 'SOSYAL BİLGİLER  ve inkilap Net',
      'DİN KÜLTÜRÜ AHL Doğru', 'DİN KÜLTÜRÜ AHL Yanlış', 'DİN KÜLTÜRÜ AHL net',
      'İNGİLİZCE Doğru', 'İNGİLİZCE Yanlış', 'İNGİLİZCE Net',
      'MATEMATİK Doğru', 'MATEMATİK Yanlış', 'MATEMATİK Net',
      'FEN BİLİMLERİ Doğru', 'FEN BİLİMLERİ Yanlış', 'FEN BİLİMLERİ net',
      'Puan',
    ];
  },

  // Specialized Parser for Deneme Result Lists (Net Listesi)
  parseDenemeListPDF(rawPages) {
    const dataRows = [];
    const ignoreKeywords = [
      'ortalamas', 'ortalama', 'okul net listesi', 'turkiye geneli', 'türkiye geneli',
      'nartest', 'sinav adi', 'sınav adı', 'ilce', 'ilçe', 'puan-1', 'sayfa', 'kodu',
      'haruniye ortaokulu', 'kurum', 'dereceler'
    ];

    rawPages.forEach(page => {
      page.lines.forEach(line => {
        const fullLineText = line.map(it => it.text).join(' ').trim();
        const normText = normalizeTrText(fullLineText);

        if (ignoreKeywords.some(kw => normText.includes(kw))) return;
        if (normText.startsWith('d y n') || normText.includes('turkce sosyal')) return;

        const tokens = fullLineText.split(/\s+/).filter(t => t.length > 0);
        if (tokens.length < 15) return;

        // Check if starts with row sequence number
        if (!/^\d{1,4}$/.test(tokens[0])) return;

        // Find the class token (e.g. 5/A, 5-A, 5A, 6A, 6/G, 6-G, 6, 7A, 8A, or 5..8)
        let classIdx = -1;
        for (let i = 1; i < tokens.length - 15; i++) {
          if (/^(?:[1-9]|1[0-2])[\/\-\.\_\s]?[A-Za-zĞÜŞİÖÇğüşiöç]?$/i.test(tokens[i])) {
            let isFollowedByNumbers = true;
            for (let j = i + 1; j <= Math.min(tokens.length - 1, i + 5); j++) {
              if (!/^[\d,.\-+]+$/.test(tokens[j])) {
                isFollowedByNumbers = false;
                break;
              }
            }
            if (isFollowedByNumbers) {
              classIdx = i;
              break;
            }
          }
        }

        if (classIdx === -1) {
          // If class index not found by pattern, attempt to find by backwards counting numbers
          let numCount = 0;
          for (let i = tokens.length - 1; i >= 1; i--) {
            if (/^[\d,.\-+]+$/.test(tokens[i])) {
              numCount++;
            } else {
              if (numCount >= 18) {
                classIdx = i;
              }
              break;
            }
          }
        }

        if (classIdx !== -1) {
          const sira = tokens[0];
          const frontTokens = tokens.slice(1, classIdx);
          const className = normalizeClassName(tokens[classIdx] || '');
          const scoreTokens = tokens.slice(classIdx + 1);

          if (scoreTokens.length >= 18) {
            let ogrNo = '';
            let nameTokens = [];

            if (frontTokens.length > 0) {
              if (/^\d+$/.test(frontTokens[0])) {
                if (frontTokens.length > 1 && /^\d+$/.test(frontTokens[1])) {
                  ogrNo = frontTokens[0] + frontTokens[1];
                  nameTokens = frontTokens.slice(2);
                } else {
                  ogrNo = frontTokens[0];
                  nameTokens = frontTokens.slice(1);
                }
              } else {
                ogrNo = '';
                nameTokens = frontTokens;
              }
            }

            let fullName = nameTokens.join(' ');
            // Clean OCR spacing & character joins
            fullName = fullName
              .replace(/YUSU\s+F/g, 'YUSUF')
              .replace(/ÇINAR\s+HALEPLİOĞL$/g, 'ÇINAR HALEPLİOĞLU')
              .replace(/BERRU\s+HALEPLİOĞL$/g, 'BERRU HALEPLİOĞLU')
              .replace(/ABDURRAHMA\s+N/g, 'ABDURRAHMAN')
              .replace(/FEVZİ\s+AKSA\s+Y/g, 'FEVZİ AKSAY')
              .replace(/MUSTAFARID/g, 'MUSTAFA RID')
              .replace(/RÜZG\s+AR/g, 'RÜZGAR')
              .replace(/ONAT\s+ÖZGÜ\s+M\s+RT/g, 'ONAT ÖZGÜMÜRT')
              .replace(/ALPEREN\s+KILIÇPARLA$/g, 'ALPEREN KILIÇPARLAR')
              .replace(/ELİFBM/g, 'ELİF')
              .replace(/MEHM\s+TAKİF/g, 'MEHMET AKİF')
              .replace(/BERKAY\s+DEMİPEİ/g, 'BERKAY DEMİREL')
              .replace(/ABDULLAH\s+SAN\s+AR/g, 'ABDULLAH SANCAR')
              .replace(/AHMET\s+BURA\s+K/g, 'AHMET BURAK')
              .replace(/BERKAY\s+YILDIRI\s+M/g, 'BERKAY YILDIRIM')
              .replace(/YAĞIZMEHME\s+SARIÇİÇEK/g, 'YAĞIZ MEHMET SARIÇİÇEK')
              .replace(/YAĞIZMEHME/g, 'YAĞIZ MEHMET')
              .replace(/İBRAHİ\s+EFE/g, 'İBRAHİM EFE')
              .replace(/İKRA\s+İZ\*İ/g, 'İKRA İZGİ');

            const turk_d = scoreTokens[0] || '0';
            const turk_y = scoreTokens[1] || '0';
            const turk_n = scoreTokens[2] || '0';

            const sos_d = scoreTokens[3] || '0';
            const sos_y = scoreTokens[4] || '0';
            const sos_n = scoreTokens[5] || '0';

            const din_d = scoreTokens[6] || '0';
            const din_y = scoreTokens[7] || '0';
            const din_n = scoreTokens[8] || '0';

            const ing_d = scoreTokens[9] || '0';
            const ing_y = scoreTokens[10] || '0';
            const ing_n = scoreTokens[11] || '0';

            const mat_d = scoreTokens[12] || '0';
            const mat_y = scoreTokens[13] || '0';
            const mat_n = scoreTokens[14] || '0';

            const fen_d = scoreTokens[15] || '0';
            const fen_y = scoreTokens[16] || '0';
            const fen_n = scoreTokens[17] || '0';

            let puan = '';
            if (scoreTokens.length >= 22) {
              puan = scoreTokens[21] || '';
            }

            dataRows.push([
              sira,
              ogrNo,
              fullName,
              className,
              turk_d,
              turk_y,
              turk_n,
              sos_d,
              sos_y,
              sos_n,
              din_d,
              din_y,
              din_n,
              ing_d,
              ing_y,
              ing_n,
              mat_d,
              mat_y,
              mat_n,
              fen_d,
              fen_y,
              fen_n,
              puan
            ]);
          }
        }
      });
    });

    if (dataRows.length >= 2) {
      return { headers: this._denemeListHeaders(), rows: dataRows };
    }

    return null;
  },

  async extractStructuredPDFTable(pdf, preExtractedPages) {
    const rawPages = preExtractedPages || await this.extractPDFRawPages(pdf);

    // Detect column anchors (X-binning) across candidate table lines
    const allTableLines = [];
    const xCoordinates = [];

    rawPages.forEach(p => {
      p.lines.forEach(line => {
        if (line.length >= 3) {
          allTableLines.push(line);
          line.forEach(item => {
            xCoordinates.push(item.x);
          });
        }
      });
    });

    if (xCoordinates.length === 0) return null;

    // Cluster X coordinates into distinct column positions (tolerance ~14px)
    xCoordinates.sort((a, b) => a - b);
    const colClusters = [];
    let curCluster = [xCoordinates[0]];

    for (let i = 1; i < xCoordinates.length; i++) {
      const x = xCoordinates[i];
      const clusterAvg = curCluster.reduce((sum, v) => sum + v, 0) / curCluster.length;
      if (Math.abs(x - clusterAvg) <= 14) {
        curCluster.push(x);
      } else {
        colClusters.push({
          xCenter: clusterAvg,
          count: curCluster.length,
        });
        curCluster = [x];
      }
    }
    if (curCluster.length > 0) {
      colClusters.push({
        xCenter: curCluster.reduce((sum, v) => sum + v, 0) / curCluster.length,
        count: curCluster.length,
      });
    }

    // Keep column clusters that have sufficient occurrences across rows
    const minOccurrences = Math.max(2, Math.floor(allTableLines.length * 0.05));
    const validColumns = colClusters
      .filter(c => c.count >= minOccurrences)
      .sort((a, b) => a.xCenter - b.xCenter);

    if (validColumns.length < 3) {
      validColumns.length = 0;
      colClusters.forEach(c => validColumns.push(c));
      validColumns.sort((a, b) => a.xCenter - b.xCenter);
    }

    // Find the Table Header Row(s)
    const headerKeywords = [
      'okul', 'no', 'ad', 'soyad', 'isim', 'sinif', 'sınıf', 'şube', 'sube',
      'turkce', 'türkçe', 'matematik', 'mat', 'fen', 'inkilap', 'inkılap',
      'din', 'ingilizce', 'ing', 'dogru', 'doğru', 'yanlis', 'yanlış',
      'net', 'toplam', 'puan', 'sira', 'sıra', 'd', 'y', 'n'
    ];

    let headerLineIndices = [];
    let bestHeaderScore = 0;

    const firstPageLines = rawPages[0].lines;
    firstPageLines.forEach((line, idx) => {
      const lineText = line.map(it => normalizeTrText(it.text)).join(' ');
      let score = 0;
      headerKeywords.forEach(kw => {
        if (lineText.includes(kw)) score++;
      });
      if (score >= 2 && score > bestHeaderScore) {
        bestHeaderScore = score;
        headerLineIndices = [idx];
        if (idx + 1 < firstPageLines.length) {
          const nextText = firstPageLines[idx + 1].map(it => normalizeTrText(it.text)).join(' ');
          let nextScore = 0;
          headerKeywords.forEach(kw => { if (nextText.includes(kw)) nextScore++; });
          if (nextScore >= 2) headerLineIndices.push(idx + 1);
        }
      }
    });

    // Helper to slot a line's items into columns
    function slotLineIntoColumns(line) {
      const row = Array(validColumns.length).fill('');
      line.forEach(item => {
        let bestCol = 0;
        let minDiff = Infinity;
        for (let c = 0; c < validColumns.length; c++) {
          const diff = Math.abs(item.x - validColumns[c].xCenter);
          if (diff < minDiff) {
            minDiff = diff;
            bestCol = c;
          }
        }
        if (row[bestCol]) {
          row[bestCol] += ' ' + item.text;
        } else {
          row[bestCol] = item.text;
        }
      });
      return row;
    }

    // Build Headers
    let headerRow = [];
    if (headerLineIndices.length === 1) {
      headerRow = slotLineIntoColumns(firstPageLines[headerLineIndices[0]]);
    } else if (headerLineIndices.length > 1) {
      const r1 = slotLineIntoColumns(firstPageLines[headerLineIndices[0]]);
      const r2 = slotLineIntoColumns(firstPageLines[headerLineIndices[1]]);

      let lastSubject = '';
      const filledR1 = r1.map(val => {
        const clean = normalizeTrText(val);
        if (clean && !['d', 'y', 'n', 'doğru', 'yanlış', 'net'].includes(clean)) {
          lastSubject = val;
        }
        return lastSubject || val;
      });

      headerRow = validColumns.map((_, i) => {
        const top = filledR1[i] || '';
        const bot = r2[i] || '';
        if (top && bot && top !== bot) {
          return `${top} ${bot}`.trim();
        }
        return (top || bot || `Sütun ${i + 1}`).trim();
      });
    } else {
      headerRow = validColumns.map((_, i) => `Sütun ${i + 1}`);
    }

    // Process all Student Data Rows
    const dataRows = [];

    rawPages.forEach(page => {
      page.lines.forEach((line, lIdx) => {
        if (page.pageNum === 1 && headerLineIndices.includes(lIdx)) return;

        const lineText = line.map(it => normalizeTrText(it.text)).join(' ');
        let hScore = 0;
        headerKeywords.forEach(kw => { if (lineText.includes(kw)) hScore++; });
        if (hScore >= 4) return; // Repeated header line

        if (line.length <= 2 && (lineText.includes('sayfa') || lineText.includes('rapor') || lineText.includes('tarih'))) return;

        const rowCells = slotLineIntoColumns(line);

        const filledCells = rowCells.filter(c => c.trim().length > 0);
        if (filledCells.length >= 2) {
          const hasData = rowCells.some(c => /\d/.test(c) || /[a-zA-ZğüşıöçĞÜŞİÖÇ]{3,}/.test(c));
          if (hasData) {
            dataRows.push(rowCells);
          }
        }
      });
    });

    return {
      headers: headerRow,
      rows: dataRows
    };
  },

  // ---- Show PDF Preview ----
  async showPDFPreview(headers, rows) {
    const examType = this.getSelectedExamType('pdf');
    this.parsedData = rows;

    await this.applyColumnMappingWithTemplates(headers, examType, 'pdf');

    this.renderPreviewTable(headers, rows, 'pdf');

    document.getElementById('pdf-preview-section').style.display = '';
    document.getElementById('pdf-preview-count').textContent = `${rows.length} satır bulundu`;
  },

  // ---- Download extracted PDF data as clean CSV file (semicolon delimited with UTF-8 BOM) ----
  downloadPDFAsCSV() {
    if (!this.parsedData || this.parsedData.length === 0) {
      UI.toast('İndirilecek veri bulunamadı', 'warning');
      return;
    }

    const headers = this.headers || (this.parsedData[0] ? this.parsedData[0].map((_, i) => `Sütun ${i + 1}`) : []);
    const rows = [headers, ...this.parsedData];

    const csvContent = rows.map(row =>
      row.map(val => {
        const str = String(val ?? '');
        if (str.includes(';') || str.includes('"') || str.includes('\n') || str.includes('\r')) {
          return `"${str.replace(/"/g, '""')}"`;
        }
        return str;
      }).join(';')
    ).join('\r\n');

    const baseName = (this.currentFile?.name?.replace(/\.[^/.]+$/, '') || 'deneme_sonuclari');
    UI.downloadFile('\uFEFF' + csvContent, `${baseName}.csv`, 'text/csv;charset=utf-8');
    UI.toast('Veriler CSV (.csv) formatında indirildi!', 'success');
  },

  // ---- Download extracted PDF data as clean Excel file ----
  async downloadPDFAsExcel() {
    if (!(await Kutuphane.dene('xlsx'))) return;
    if (!this.parsedData || this.parsedData.length === 0) {
      UI.toast('İndirilecek veri bulunamadı', 'warning');
      return;
    }

    const headers = this.headers || (this.parsedData[0] ? this.parsedData[0].map((_, i) => `Sütun ${i + 1}`) : []);
    const aoa = [headers, ...this.parsedData];
    const ws = XLSX.utils.aoa_to_sheet(aoa);
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, 'Deneme_Sonuclari');

    const baseName = (this.currentFile?.name?.replace(/\.[^/.]+$/, '') || 'pdf_deneme_sonuclari');
    XLSX.writeFile(wb, `${baseName}_ayiklanmis.xlsx`);
    UI.toast('Ayıklanan veriler Excel (.xlsx) olarak indirildi!', 'success');
  },

  // ---- Import PDF Data ----
  async importPDFData() {
    const examId = await this.getOrCreateExam('pdf');
    if (!examId) return;

    const mapping = this.columnMapping;
    if (mapping.schoolNumber == null && mapping.fullName == null && mapping.firstName == null) {
      UI.toast('Lütfen en azından Okul No veya Ad Soyad sütununu eşleştirin', 'warning');
      return;
    }

    const exam = await this.resolveExam(examId);
    const rowsToImport = this.buildRowsToImport(exam?.examType || 'LGS');
    if (rowsToImport.length === 0) {
      UI.toast('İçe aktarılacak geçerli satır bulunamadı', 'warning');
      return;
    }

    const res = await this.commitBatchResults(examId, rowsToImport);
    if (res.cancelled) return;
    if (!App.actingSchool) await db.repairAndLinkStudents();

    const extra = [
      res.errors > 0 ? `${res.errors} hata` : null,
      res.skippedForLimit > 0 ? `${res.skippedForLimit} öğrenci kullanıcı limiti nedeniyle eklenemedi` : null,
    ].filter(Boolean).join(', ');
    UI.toast(`${res.imported} sonuç başarıyla içe aktarıldı ve öğrencilerle eşleştirildi!${extra ? ` (${extra})` : ''}`, (res.errors > 0 || res.skippedForLimit > 0) ? 'warning' : 'success');
    this.clearPDFPreview();
    this.loadExamSelects();
    if (typeof App !== 'undefined') App.refreshCurrentPage();
  },

  clearPDFPreview() {
    document.getElementById('pdf-preview-section').style.display = 'none';
    document.getElementById('pdf-mapping-template-bar').innerHTML = '';
    document.getElementById('pdf-column-mapping').innerHTML = '';
    document.getElementById('pdf-preview-table').innerHTML = '';
    this.parsedData = [];
    this.headers = [];
    this.columnMapping = {};
    const input = document.getElementById('pdf-file-input');
    if (input) input.value = '';
  },
};
