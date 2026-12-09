    let currentExamId = null;
    let studentTrendChart = null;
    let studentRankChart = null;
    let studentTrendSubject = 'ALL';
    let studentMasteryChart = null, studentMasteryTrend = [], studentMasteryKazanim = null;
    let studentMasteryResults = [], studentMasterySubject = 'ALL'; // Kazanım Denemeleri sekmesi + ders filtresi
    let studentScoreRadarChart = null;
    let studentSubjectChart = null;
    let classTrendChart = null;
    let classBarChart = null;
    let riskScatterChart = null;
    let sparklineCharts = [];
    let modalSparklineCharts = [];
    let overviewData = null;
    let insightsData = null;
    let currentMe = null;
    let currentInsightClass = '__all__';
    let pendingDraftsCache = [];
    let pendingOmrScansCount = 0;
    let messageTargetMode = 'single';
    let customTargetStudentIds = [];
    let pendingAssignmentPreset = null;
    let omrMetaCache = null;

    // Öğrenci Roster Durumu
    let allStudents = [];
    let currentStudentFilter = 'all';
    let currentStudentSort = 'rank-asc';
    let currentStudentSearch = '';
    let currentStudentView = (window.matchMedia && window.matchMedia('(max-width: 768px)').matches) ? 'cards' : 'table';
    let homeroomClass = null; // sınıf öğretmeninin kendi sınıfı (yoksa null)
    let currentStudentClass = null; // null = henüz seçilmedi, '__all__' = tüm sınıflar
    let currentStudentDetailData = null;
    let studentDetailReturnPage = 'students'; // öğrenci detayının açıldığı sayfa ("← Geri" buraya döner)
    let studentDetailRequestSeq = 0; // eski isteğin yanıtı yeni öğrencinin üzerine yazmasın

    // ---- "Tüm Deneme Geçmişi" (2026-11-09): dersler SATIRDA (sol sütun
    // sabit), denemeler SÜTUNDA (en yeni en solda) - telefonda yana kaydırınca
    // ders adı kaybolmaz. Üstte Toplam Net + sınıf/okul (kademe) sırası.
    const EH_SUBJECT_ORDER = ['turkce', 'inkilap', 'sosyal', 'din', 'ingilizce', 'matematik', 'fen'];
    function renderExamHistoryTable(generalResults, examRanks) {
      const exams = generalResults || [];
      const keys = [...new Set(exams.flatMap(r => Object.keys(r.subjects || {})))]
        .sort((a, b) => {
          const ia = EH_SUBJECT_ORDER.indexOf(a), ib = EH_SUBJECT_ORDER.indexOf(b);
          return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
        });
      const fmtD = (d) => {
        const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(d || '');
        return m ? new Date(+m[1], +m[2] - 1, +m[3]).toLocaleDateString('tr-TR', { day: 'numeric', month: 'short', year: '2-digit' }) : (d || '-');
      };
      const rankCell = (rk) => rk ? `<b>${rk.rank}</b><small>/${rk.size}</small>` : '<span class="text-muted">-</span>';
      const anyRanks = exams.some(r => examRanks[String(r.examId)]);
      const grade = (() => { for (const r of exams) { const x = examRanks[String(r.examId)]; if (x && x.school && x.school.grade) return x.school.grade; } return null; })();

      const head = exams.map(r => `
        <th class="eh-exam" title="${escapeHtml(r.examName)}">
          <div class="eh-exam-head">
            <span class="eh-exam-name">${escapeHtml(r.examName)}</span>
            <span class="eh-exam-date">${fmtD(r.examDate)}</span>
            <button type="button" class="sd-mini-act tc-no-print" onclick="openStudentExamQuestionMap(currentStudentDetailData && currentStudentDetailData.student && currentStudentDetailData.student.id, ${r.examId})" title="Soru-soru cevap haritası ve kolay soru kayıpları">🔍 Sorular</button>
          </div>
        </th>`).join('');
      const totalRow = exams.map((r, i) => {
        const older = exams[i + 1];
        const d = older ? Math.round((r.totalNet - older.totalNet) * 100) / 100 : null;
        const dHtml = d == null ? '' : d > 0 ? `<span class="eh-delta is-up">▲ +${d}</span>` : d < 0 ? `<span class="eh-delta is-down">▼ ${Math.abs(d)}</span>` : '<span class="eh-delta is-flat">＝ 0</span>';
        return `<td class="eh-total"><div class="eh-cell-stack"><span class="eh-total-val">${r.totalNet} <small>net</small></span>${dHtml}</div></td>`;
      }).join('');
      const classRow = exams.map(r => `<td class="eh-rank">${rankCell((examRanks[String(r.examId)] || {}).class)}</td>`).join('');
      const schoolRow = exams.map(r => `<td class="eh-rank">${rankCell((examRanks[String(r.examId)] || {}).school)}</td>`).join('');
      const subjRows = keys.map(k => `
        <tr>
          <th class="eh-sticky" scope="row">${typeof subjectPillHtml === 'function' ? subjectPillHtml(k) : escapeHtml(subjectName(k))}</th>
          ${exams.map(r => {
            const d = (r.subjects || {})[k];
            if (!d) return '<td class="eh-sub"><span class="text-muted">-</span></td>';
            const cor = d.correct || 0, wrg = d.wrong || 0, blk = d.blank || 0;
            return `<td class="eh-sub">
              <div class="eh-cell-stack">
                <span class="eh-net-val">${d.net || 0} <small>net</small></span>
                <span class="eh-dyb">
                  <span class="eh-d">${cor}D</span>
                  <span class="eh-y">${wrg}Y</span>
                  ${blk > 0 ? `<span class="eh-b">${blk}B</span>` : ''}
                </span>
              </div>
            </td>`;
          }).join('')}
        </tr>`).join('');

      return `
        ${exams.length > 2 ? '<p class="eh-hint">👉 Eski denemeler için tabloyu sola kaydırın — ders adları sabit kalır.</p>' : ''}
        <div class="eh-wrap">
          <table class="eh-table">
            <thead><tr><th class="eh-sticky eh-corner">Ders \\ Deneme</th>${head}</tr></thead>
            <tbody>
              <tr class="eh-row-total"><th class="eh-sticky" scope="row">Toplam Net</th>${totalRow}</tr>
              ${anyRanks ? `
              <tr class="eh-row-rank"><th class="eh-sticky" scope="row">🏫 Sınıf sırası</th>${classRow}</tr>
              <tr class="eh-row-rank"><th class="eh-sticky" scope="row">🏆 Okul sırası${grade ? `<small> (${grade}. sınıflar)</small>` : ''}</th>${schoolRow}</tr>` : ''}
              ${subjRows}
            </tbody>
          </table>
        </div>`;
    }

    function subjectName(key) {
      if (typeof subjectDisplayName === 'function') return subjectDisplayName(key);
      return (typeof SUBJECT_LOOKUP !== 'undefined' && SUBJECT_LOOKUP[key]) ? SUBJECT_LOOKUP[key].name : key;
    }

    function escapeHtml(str) {
      return String(str === null || str === undefined ? '' : str).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    }

    function getInitials(firstName, lastName) {
      const f = (firstName || '').trim().charAt(0).toUpperCase();
      const l = (lastName || '').trim().charAt(0).toUpperCase();
      return (f + l) || 'Ö';
    }

    function getAvatarGradient(id) {
      const gradients = [
        'linear-gradient(135deg, #14B8A6, #3B82F6)',
        'linear-gradient(135deg, #3b82f6, #06b6d4)',
        'linear-gradient(135deg, #10b981, #14b8a6)',
        'linear-gradient(135deg, #f59e0b, #ea580c)',
        'linear-gradient(135deg, #EF4444, #F59E0B)',
        'linear-gradient(135deg, #0F766E, #2DD4BF)',
      ];
      return gradients[(id || 0) % gradients.length];
    }

    function comingSoon(label) {
      alert(`${label} çok yakında burada olacak! 🚀`);
    }

    // ---- Sayfa Geçişleri ----
    const PAGE_TITLES = {
      dashboard: ['Genel Bakış', 'Günlük Kokpit'],
      'class-detail': ['Sınıf Detayı', ''],
      school: ['Okul Geneli', 'Kademe × Şube Görünümü'],
      analytics: ['Deneme & Kazanım', 'Şube Karşılaştırma & Kazanım Analizi'],
      students: ['Öğrencilerim', 'Sıralı Öğrenci Listesi & Detaylı İnceleme'],
      exams: ['Deneme & Kazanım', 'Deneme Sonuçları, Karşılaştırma & Müfredat'],
      omr: ['Optik Okuma', 'QR Optik Form & Kamera Tarama Merkezi'],
      message: ['İletişim & Rehberlik', 'Öğrenci / Veli Mesajları & Sınıf Takibi'],
      assignments: ['Ödev Merkezi', 'Taslak Ödevler, Yeni Atama & Sonuçlar'],
      topics: ['Deneme & Kazanım', 'Müfredat & Konu Takibi'],
      ai: ['Edu AI Asistan', 'Pedagojik Veri Analizi'],
      settings: ['Hesap Ayarları', 'Profil & Güvenlik'],
    };

    function activePageKey() {
      const section = document.querySelector('.page-section.active');
      return section ? section.id.replace(/^page-/, '') : 'dashboard';
    }

    function handleHeaderBack() {
      const cur = activePageKey();
      if (cur === 'student-detail') closeStudentDetail();
      else if (cur === 'class-detail') showPage('dashboard');
    }

    // navData: geri/ileri tuşunda sayfayı yeniden kurmak için history'ye
    // yazılan ek bilgi (bkz. NavHistory, öğrenci detayı için {studentId, studentName}).
    function showPage(page, navData) {
      if (page === 'analytics') {
        showPage('exams', navData);
        switchExamsHubTab('compare');
        return;
      }
      if (page === 'topics') {
        showPage('exams', navData);
        switchExamsHubTab('curriculum');
        return;
      }
      if (window.NavHistory) NavHistory.record(page, navData);
      const navKey = page === 'student-detail' ? studentDetailReturnPage : (page === 'class-detail' ? 'dashboard' : page);
      document.querySelectorAll('.nav-item[data-page]').forEach(item => {
        item.classList.toggle('active', item.dataset.page === navKey);
      });
      document.querySelectorAll('.mobile-nav-item[data-page]').forEach(item => {
        item.classList.toggle('active', item.dataset.page === navKey);
      });
      if (page !== 'student-detail' && typeof setSubjectGradeContext === 'function') setSubjectGradeContext(null);
      if (page !== 'student-detail' && document.body.classList.contains('student-detail-open')) {
        document.body.classList.remove('student-detail-open');
        destroyStudentCharts();
      }
      document.querySelectorAll('.page-section').forEach(s => s.classList.remove('active'));
      const section = document.getElementById(`page-${page}`);
      if (section) section.classList.add('active');

      const backBtn = document.getElementById('header-back-btn');
      if (backBtn) backBtn.style.display = (page === 'student-detail' || page === 'class-detail') ? '' : 'none';

      const [title, subtitle] = page === 'student-detail'
        ? ['Öğrenci Karnesi', (navData && navData.studentName) || '']
        : (PAGE_TITLES[page] || [page, '']);
      document.getElementById('page-title').firstChild.textContent = title + ' ';
      document.getElementById('page-subtitle').textContent = subtitle;

      const sidebarEl = document.querySelector('.sidebar');
      const overlayEl = document.querySelector('.sidebar-overlay');
      if (sidebarEl) sidebarEl.classList.remove('open');
      if (overlayEl) overlayEl.classList.remove('active');
    }

    function activatePageLoader(p) {
      if (p === 'assignments') renderAssignmentsPage();
      if (p === 'omr') renderOmrDefinePage();
    }

    function setupNav() {
      if (window.NavHistory) NavHistory.init((p, d) => {
        if (p === 'student-detail') {
          if (d && d.studentId) openStudentDetail(d.studentId, d.studentName);
          else showPage(studentDetailReturnPage);
          return;
        }
        showPage(p);
        activatePageLoader(p);
      }, 'dashboard');
      document.querySelectorAll('.nav-item[data-page]').forEach(item => {
        item.addEventListener('click', () => {
          showPage(item.dataset.page);
          activatePageLoader(item.dataset.page);
        });
        item.addEventListener('keydown', (e) => {
          if (e.key === 'Enter') { e.preventDefault(); item.click(); }
        });
      });
      document.querySelectorAll('.mobile-nav-item[data-page]').forEach(item => {
        item.addEventListener('click', () => {
          showPage(item.dataset.page);
          activatePageLoader(item.dataset.page);
        });
      });
      const toggle = document.getElementById('menu-toggle');
      const sidebar = document.querySelector('.sidebar');
      const overlay = document.querySelector('.sidebar-overlay');
      if (toggle) toggle.addEventListener('click', () => {
        if (sidebar) sidebar.classList.toggle('open');
        if (overlay) overlay.classList.toggle('active');
      });
      if (overlay) overlay.addEventListener('click', () => {
        if (sidebar) sidebar.classList.remove('open');
        overlay.classList.remove('active');
      });

      // Delege edilmiş öğrenci detay tıklama dinleyicisi
      document.body.addEventListener('click', (e) => {
        const trigger = e.target.closest('[data-open-student]');
        if (!trigger) return;
        closeListModal();
        openStudentDetail(Number(trigger.dataset.studentId), trigger.dataset.studentName || '');
      });

      // Öğrenci detay modalındaki sekme butonları da innerHTML ile sonradan
      // eklendiği için aynı delege edilmiş dinleyici yaklaşımı kullanılır.
      document.body.addEventListener('click', (e) => {
        const tabBtn = e.target.closest('[data-tab-switch]');
        if (!tabBtn) return;
        switchStudentModalTab(tabBtn.dataset.tabSwitch, tabBtn);
      });

      // Konu & Kazanım Analizi: deneme seçici
      document.body.addEventListener('change', (e) => {
        const sel = e.target.closest('[data-topic-exam]');
        if (sel) changeTopicExam(Number(sel.value));
      });

      // Tebrik mesajını öğrenciye gönder butonu.
      document.body.addEventListener('click', (e) => {
        const sendBtn = e.target.closest('[data-send-message]');
        if (!sendBtn) return;
        sendMessageToStudent(Number(sendBtn.dataset.studentId), sendBtn.dataset.message, sendBtn);
      });

      // Kazanımdan tek tıkla ödeve yönlendirme (Isı Haritası / Seçili Deneme Kazanımları / Müfredat)
      document.body.addEventListener('click', (e) => {
        const kazBtn = e.target.closest('[data-assign-kazanim]');
        if (!kazBtn) return;
        openTargetedAssignmentFromKazanim({
          className: kazBtn.dataset.assignClass || (currentInsightClass !== '__all__' ? currentInsightClass : ''),
          subjectKey: kazBtn.dataset.assignSubject || '',
          subjectId: kazBtn.dataset.assignSubjectId ? Number(kazBtn.dataset.assignSubjectId) : null,
          kazanim: kazBtn.dataset.assignKazanim || '',
        });
      });

      setupQuickSearch();
    }

    // ---- Üst Hızlı Öğrenci & Şube Arama (Faz 1) ----
    function setupQuickSearch() {
      const inp = document.getElementById('tc-quick-search');
      const drop = document.getElementById('tc-search-dropdown');
      if (!inp || !drop) return;
      inp.addEventListener('input', () => {
        const q = (inp.value || '').trim().toLocaleLowerCase('tr');
        if (q.length < 1) { drop.innerHTML = ''; return; }
        const classes = [...new Set((allStudents || []).map(s => s.class_name).filter(Boolean))]
          .filter(c => c.toLocaleLowerCase('tr').includes(q))
          .slice(0, 4);
        const stMatches = q.length >= 2
          ? (allStudents || []).filter(s => {
              const fn = `${s.first_name || ''} ${s.last_name || ''}`.toLocaleLowerCase('tr');
              const no = String(s.school_number || '');
              return fn.includes(q) || no.includes(q);
            }).slice(0, 8)
          : [];
        let html = '';
        classes.forEach(c => {
          html += `<button type="button" class="tc-search-item" data-qs-class="${escapeHtml(c)}">
            <div><strong>🏫 ${escapeHtml(c)} Şubesi</strong><small>Sınıf detayı ve kazanım analizini aç</small></div>
            <span style="font-size:12px;font-weight:700;color:var(--tc-blue-text)">Şubeye git →</span>
          </button>`;
        });
        stMatches.forEach(s => {
          const full = `${s.first_name || ''} ${s.last_name || ''}`.trim();
          html += `<button type="button" class="tc-search-item" data-qs-student="${s.id}" data-qs-name="${escapeHtml(full)}">
            <div><strong>${escapeHtml(full)}</strong><small>No: ${escapeHtml(s.school_number || '-')} · ${escapeHtml(s.class_name || '-')}</small></div>
            <span style="font-size:12px;font-weight:700;color:var(--tc-navy)">${s.latestNet != null ? s.latestNet + ' net' : 'Karne →'}</span>
          </button>`;
        });
        drop.innerHTML = html || (q.length >= 2 ? '<div style="padding:12px;font-size:13px;color:var(--tc-muted);text-align:center">Eşleşen öğrenci veya şube bulunamadı.</div>' : '');
      });
      drop.addEventListener('click', (e) => {
        const clsBtn = e.target.closest('[data-qs-class]');
        if (clsBtn) {
          drop.innerHTML = ''; inp.value = '';
          if (typeof Siniflarim !== 'undefined' && Siniflarim.openClass) Siniflarim.openClass(clsBtn.dataset.qsClass);
          return;
        }
        const stBtn = e.target.closest('[data-qs-student]');
        if (stBtn) {
          drop.innerHTML = ''; inp.value = '';
          openStudentDetail(Number(stBtn.dataset.qsStudent), stBtn.dataset.qsName);
        }
      });
      inp.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') { drop.innerHTML = ''; inp.blur(); }
      });
      document.addEventListener('click', (e) => {
        const wrap = document.getElementById('tc-quick-search-wrap');
        if (wrap && !wrap.contains(e.target)) drop.innerHTML = '';
      });
    }

    // ---- Panel İçi Bildirim & Taslak Ödev Çekmecesi (Faz 1 & Faz 3) ----
    async function toggleNotifDrawer() {
      const dr = document.getElementById('tc-notif-drawer');
      const ov = document.getElementById('tc-notif-overlay');
      if (!dr) return;
      const willOpen = !dr.classList.contains('open');
      dr.classList.toggle('open', willOpen);
      if (ov) ov.classList.toggle('active', willOpen);
      if (willOpen) await loadNotifDrawerContent();
    }

    function closeNotifDrawer() {
      const dr = document.getElementById('tc-notif-drawer');
      const ov = document.getElementById('tc-notif-overlay');
      if (dr) dr.classList.remove('open');
      if (ov) ov.classList.remove('active');
    }

    async function loadNotifDrawerContent() {
      const body = document.getElementById('tc-notif-body');
      if (!body) return;
      body.innerHTML = '<p class="text-muted">Yükleniyor…</p>';
      try {
        const [notifRes, draftRes] = await Promise.all([
          fetch('/api/bildirimler').then(r => r.ok ? r.json() : { bildirimler: [] }),
          fetch('/api/kokpit/taslaklar').then(r => r.ok ? r.json() : { taslaklar: [] }),
        ]);
        pendingDraftsCache = (draftRes.taslaklar || []).filter(t => t.durum === 'taslak');
        updateActionBadges();
        let html = '';
        if (pendingDraftsCache.length) {
          html += `<div style="margin-bottom:4px"><strong style="font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:#B45309">📋 Onay Bekleyen Taslak Ödevler (${pendingDraftsCache.length})</strong></div>`;
          pendingDraftsCache.forEach(t => {
            html += `<div class="tc-draft-card">
              <div>
                <h4>${escapeHtml(t.baslik)}</h4>
                <p>${escapeHtml(t.sube)} · ${escapeHtml(t.dersAd)} · ${t.soruSayisi || 0} soru</p>
              </div>
              <button type="button" class="btn btn-primary btn-sm" onclick="closeNotifDrawer();showPage('assignments');renderAssignmentsPage(${t.id})">İncele &amp; Yayınla</button>
            </div>`;
          });
        }
        const list = notifRes.bildirimler || [];
        html += `<div style="margin-top:6px"><strong style="font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--tc-muted)">🔔 Gelen Bildirimler</strong></div>`;
        if (!list.length) {
          html += '<p class="text-muted" style="font-size:13px;padding:12px 0">Henüz bildiriminiz yok.</p>';
        } else {
          list.forEach(b => {
            html += `<div class="tc-notif-card ${b.okundu ? '' : 'unread'}">
              <div style="display:flex;justify-content:space-between;gap:8px;align-items:flex-start">
                <h4>${escapeHtml(b.baslik)}</h4>
                ${b.okundu ? '' : `<button type="button" class="tc-link-btn" style="font-size:11.5px;white-space:nowrap" onclick="markSingleNotifRead(${b.id})">Okundu</button>`}
              </div>
              <p>${escapeHtml(b.metin || '')}</p>
              <small style="color:var(--tc-muted);font-size:11px;display:block;margin-top:6px">${escapeHtml((b.tarih || '').replace('T', ' ').slice(0, 16))}</small>
            </div>`;
          });
        }
        body.innerHTML = html;
      } catch (e) {
        body.innerHTML = `<p class="text-muted">Bildirimler yüklenemedi.</p>`;
      }
    }

    async function markSingleNotifRead(bid) {
      try { await fetch(`/api/bildirimler/${bid}/okundu`, { method: 'POST' }); } catch (_) {}
      if (window.yenileBildirimRozeti) window.yenileBildirimRozeti();
      loadNotifDrawerContent();
    }

    async function markAllTeacherNotifsRead() {
      try { await fetch('/api/bildirimler/tumunu-oku', { method: 'POST' }); } catch (_) {}
      if (window.yenileBildirimRozeti) window.yenileBildirimRozeti();
      loadNotifDrawerContent();
    }

    function updateActionBadges() {
      const dCount = pendingDraftsCache.length;
      const oCount = pendingOmrScansCount || 0;
      const total = dCount + oCount;
      const bAss = document.getElementById('nav-badge-assignments');
      const bOmr = document.getElementById('nav-badge-omr');
      const bDash = document.getElementById('nav-badge-dash');
      if (bAss) { bAss.textContent = String(dCount); bAss.style.display = dCount > 0 ? '' : 'none'; }
      if (bOmr) { bOmr.textContent = String(oCount); bOmr.style.display = oCount > 0 ? '' : 'none'; }
      if (bDash) { bDash.textContent = String(total); bDash.style.display = total > 0 ? '' : 'none'; }

      const strip = document.getElementById('dash-pending-strip');
      if (!strip) return;
      const banners = [];
      if (dCount > 0) {
        banners.push(`<div class="tc-pending-banner">
          <div><strong>📋 Okul yönetiminden ${dCount} yeni taslak ödev önerisi var.</strong> <span>Soruları inceleyip onayladığınızda öğrencilerinize yayınlanır.</span></div>
          <button type="button" class="btn btn-primary btn-sm" onclick="showPage('assignments');renderAssignmentsPage()">Taslakları İncele →</button>
        </div>`);
      }
      if (oCount > 0) {
        banners.push(`<div class="tc-pending-banner tc-pb-blue">
          <div><strong>📷 Optik Okuma'da onay bekleyen ${oCount} öğrenci kağıdı var.</strong> <span>Kontrol edip onayladığınızda kazanım analizlerine eklenir.</span></div>
          <button type="button" class="btn btn-secondary btn-sm" onclick="showPage('omr');renderOmrDefinePage()">Taramaları Onayla →</button>
        </div>`);
      }
      strip.innerHTML = banners.join('');
      strip.style.display = banners.length ? 'flex' : 'none';
    }

    async function boot() {
      setupNav();

      const me = await fetch('/api/me').then(r => r.json());
      // Eskiden SADECE role==='teacher' kabul edilirdi - admin/super_admin
      // buraya hic giremiyordu (Optik Okuma dahil butun Ogretmen Paneli).
      // Backend uclari (/api/teacher/overview vb.) zaten admin/super_admin'i
      // destekliyordu (bkz. api_teacher_overview'daki role ayrimi) - sadece
      // bu on-yuz kapisi gereksiz yere dardi.
      if (!me.authenticated || !['teacher', 'admin', 'super_admin'].includes(me.role)) {
        window.location.href = '/login.html';
        return;
      }

      // Yönetim panelinden (Kazanım Testleri bağlantısıyla) gelen admin/okul
      // yöneticisi aynı sekmede geri dönebilsin.
      if (me.role === 'admin' || me.role === 'super_admin' || me.isDelegateAdmin) {
        const back = document.getElementById('nav-back-admin');
        if (back) back.style.display = '';
      }

      currentMe = me;
      homeroomClass = me.role === 'teacher' ? (me.homeroomClassName || null) : null;
      const greetingName = me.displayName || 'Öğretmenim';
      const branchLabel = me.subject ? `${me.subject} Öğretmeni` : (me.role === 'teacher' ? 'Öğretmen' : 'Yönetici Görünümü');

      const idName = document.getElementById('tc-id-name');
      const idRole = document.getElementById('tc-id-role');
      const idHome = document.getElementById('tc-id-homeroom');
      if (idName) idName.textContent = greetingName;
      if (idRole) idRole.textContent = branchLabel;
      if (idHome && homeroomClass) {
        idHome.textContent = `🏫 ${homeroomClass} Rehber Öğretmeni`;
        idHome.style.display = '';
      }

      document.getElementById('settings-name').textContent = me.displayName || '-';
      document.getElementById('settings-class').textContent = me.className || '-';
      const setSubj = document.getElementById('settings-subject');
      const setHome = document.getElementById('settings-homeroom');
      if (setSubj) setSubj.textContent = me.subject || 'Belirtilmemiş';
      if (setHome) setHome.textContent = homeroomClass || '-';

      document.getElementById('greeting-title').textContent = `Hoş geldiniz, ${greetingName}`;
      document.getElementById('greeting-date').textContent = new Date().toLocaleDateString('tr-TR', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });

      // Sınıflarım / Sınıf Detayı / Okul Geneli (js/teacher/siniflarim.js)
      window.onSiniflarimLoaded = (sum) => {
        if (!sum || !sum.grades) return;
        const mineClasses = sum.grades.flatMap(g => g.classes.filter(c => c.isMine));
        const clsFoot = document.getElementById('stat-class-count');
        if (clsFoot) clsFoot.textContent = `${mineClasses.length} aktif şube · ${sum.grades.length} kademe`;
        const withData = mineClasses.filter(c => c.participated > 0);
        if (withData.length) {
          const avgLbl = document.getElementById('stat-avg-label');
          const avgVal = document.getElementById('stat-avg-val');
          const avgFoot = document.getElementById('stat-avg-foot');
          if (sum.mySubject && withData[0].focus) {
            const fAvg = withData.reduce((a, c) => a + ((c.focus && c.focus.avgNet) || 0), 0) / withData.length;
            if (avgLbl) avgLbl.textContent = `${subjectName(sum.mySubject)} Ort.`;
            if (avgVal) avgVal.textContent = fAvg.toFixed(2);
            if (avgFoot) avgFoot.textContent = `${withData.length} şube son deneme ders ortalaması`;
          } else {
            const tAvg = withData.reduce((a, c) => a + (c.avgNet || 0), 0) / withData.length;
            if (avgVal) avgVal.textContent = tAvg.toFixed(1);
            if (avgFoot) avgFoot.textContent = `${withData.length} şube son deneme toplam neti`;
          }
        }
      };
      if (typeof Siniflarim !== 'undefined') Siniflarim.init(me);

      const [overview, insights, draftResp] = await Promise.all([
        fetch('/api/teacher/overview').then(r => r.json()),
        fetch('/api/teacher/insights').then(r => r.ok ? r.json() : null),
        fetch('/api/kokpit/taslaklar').then(r => r.ok ? r.json() : { taslaklar: [] }).catch(() => ({ taslaklar: [] })),
      ]);
      overviewData = overview;
      insightsData = insights;
      allStudents = overview.students || [];
      pendingDraftsCache = (draftResp.taslaklar || []).filter(t => t.durum === 'taslak');
      updateActionBadges();

      const stBadge = document.getElementById('nav-badge-students');
      if (stBadge && allStudents.length) { stBadge.textContent = String(allStudents.length); stBadge.style.display = ''; }

      renderMessagePage(overview.students, overview.className);
      renderInsightClassPills();

      document.getElementById('my-class-name').textContent = overview.className || '-';
      document.getElementById('my-class-name-2').textContent = overview.className || '-';

      const select = document.getElementById('exam-select');
      overview.exams.forEach(exam => {
        const opt = document.createElement('option');
        opt.value = exam.id;
        opt.textContent = `${exam.name} (${exam.date || '-'})`;
        select.appendChild(opt);
      });

      renderClassAverages(overview.classAverages, 'other-class-averages', null);
      renderStudentRosterEnhanced();
      renderDashboardInsights(overview, insights);
      renderDashboardTwoStreams(overview, insights);

      if (!overview.students.length) {
        document.getElementById('my-class-results').innerHTML =
          '<p class="text-muted">Sınıfınıza kayıtlı öğrenci bulunamadı. Admin ile iletişime geçin.</p>';
      }

      // Derin bağlantı: yönetim panelinden /ogretmen.html?page=omr gibi açılır.
      const pageParam = new URLSearchParams(window.location.search).get('page');
      if (pageParam && document.getElementById(`page-${pageParam}`)) {
        showPage(pageParam);
        if (pageParam === 'omr') renderOmrDefinePage();
        if (pageParam === 'assignments') renderAssignmentsPage();
      }
    }

    // Anasayfa: Genel Denemeler ve Kazanım Testleri YAN YANA ama ayrı kartlarda -
    // ortalamalar hiçbir yerde tek sayıda birleştirilmez (Faz 1 ilkesi).
    function renderDashboardTwoStreams(overview, insights) {
      const gen = document.getElementById('dash-general-body');
      const exams = overview.exams || [];   // sunucu Genel-only döner, tarihe göre yeni -> eski
      const lastExam = exams[0];
      if (gen) {
        const growth = insights && insights.trend && insights.trend.growthPct != null
          ? `${insights.trend.growthPct > 0 ? '+' : ''}${insights.trend.growthPct}%` : '-';
        const attention = insights && insights.radar ? insights.radar.attention.length : '-';
        gen.innerHTML = lastExam ? `
          <div style="font-weight:700">${escapeHtml(lastExam.name)}</div>
          <div class="text-muted" style="font-size:12px;margin-bottom:8px">${escapeHtml(lastExam.date || '-')} · ${exams.length} genel deneme</div>
          <div style="display:flex;gap:16px;flex-wrap:wrap;font-size:13px">
            <div><div class="text-muted" style="font-size:11px">Sınıf ort. net</div><strong>${lastExam.stats ? lastExam.stats.totalNet : '-'}</strong></div>
            <div><div class="text-muted" style="font-size:11px">En yüksek</div><strong>${lastExam.stats ? lastExam.stats.highestNet : '-'}</strong></div>
            <div><div class="text-muted" style="font-size:11px">Gelişim</div><strong>${growth}</strong></div>
            <div><div class="text-muted" style="font-size:11px">Dikkat</div><strong>${attention}</strong></div>
          </div>
          <div style="margin-top:10px"><button type="button" class="btn btn-sm" onclick="showPage('exams')">📝 Denemelere git</button></div>
        ` : '<p class="text-muted">Henüz genel deneme yüklenmemiş (Veri Girişi\'nden TXT/PDF/Excel ile yüklenir).</p>';
      }

      const kaz = document.getElementById('dash-kazanim-body');
      if (!kaz) return;
      fetch('/api/teacher/omr/summary').then(r => r.json()).then(sm => {
        if (sm.error) { kaz.innerHTML = `<p class="text-muted">${escapeHtml(sm.error)}</p>`; return; }
        pendingOmrScansCount = sm.pendingScans || 0;
        updateActionBadges();
        const goOmr = "showPage('omr');renderOmrDefinePage()";
        const pendingBadge = sm.pendingScans > 0
          ? `<div style="background:#FFFBEB;border:1px solid #FCD34D;color:#78350F;border-radius:10px;padding:8px 12px;margin-bottom:8px;font-size:13px;display:flex;justify-content:space-between;align-items:center"><span>⏳ <strong>${sm.pendingScans}</strong> tarama onay bekliyor</span>
              <button type="button" class="btn btn-secondary btn-sm" onclick="${goOmr}">İncele</button></div>`
          : '';
        const recent = (sm.recentExams || []).map(e => `
          <div style="display:flex;justify-content:space-between;gap:8px;font-size:13px;padding:5px 0;border-bottom:1px solid var(--tc-line)">
            <span style="font-weight:600">${escapeHtml(e.title)}${e.subjectName ? ` <span class="text-muted">· ${escapeHtml(e.subjectName)}</span>` : ''}</span>
            <span class="text-muted" style="white-space:nowrap">${e.approved} onaylı${e.pending ? ` · ${e.pending} bekliyor` : ''}${e.avgNet != null ? ` · ort ${e.avgNet}` : ''}</span>
          </div>`).join('');
        const weak = (sm.weakKazanim || []).map(k => `
          <div style="font-size:12.5px;padding:3px 0">⚠️ ${escapeHtml(k.kazanim)} <span class="text-muted">(${escapeHtml(k.subject)})</span> — <strong>%${k.avgSuccess}</strong></div>`).join('');
        kaz.innerHTML = `${pendingBadge}
          ${recent || '<p class="text-muted">Henüz Kazanım Testi tanımlanmamış.</p>'}
          ${weak ? `<div style="margin-top:8px"><div class="text-muted" style="font-size:11.5px;font-weight:700">En zayıf kazanımlar</div>${weak}</div>` : ''}
          <div style="margin-top:10px"><button type="button" class="btn btn-sm btn-primary" onclick="${goOmr}">📷 Optik Okuma'ya git</button></div>`;
      }).catch(() => { kaz.innerHTML = '<p class="text-muted">Kazanım özeti yüklenemedi.</p>'; });
    }

    // ---- Şube Seçicili Derin Analiz (Faz 2) ----
    function renderInsightClassPills() {
      const host = document.getElementById('dash-insight-class-pills');
      if (!host) return;
      const classes = [...new Set((allStudents || []).map(s => s.class_name).filter(Boolean))]
        .sort((a, b) => a.localeCompare(b, 'tr', { numeric: true }));
      if (classes.length <= 1) { host.innerHTML = ''; return; }
      const pill = (val, lbl) => `<button type="button" class="filter-pill ${currentInsightClass === val ? 'active' : ''}" data-ins-cls="${escapeHtml(val)}">${escapeHtml(lbl)}</button>`;
      host.innerHTML = pill('__all__', 'Tüm Şubelerim') + classes.map(c => pill(c, c)).join('');
      host.querySelectorAll('[data-ins-cls]').forEach(btn => {
        btn.addEventListener('click', () => selectInsightClass(btn.dataset.insCls));
      });
    }

    async function selectInsightClass(cls) {
      currentInsightClass = cls;
      renderInsightClassPills();
      const q = cls && cls !== '__all__' ? `?class_name=${encodeURIComponent(cls)}` : '';
      try {
        const ins = await fetch('/api/teacher/insights' + q).then(r => r.ok ? r.json() : null);
        insightsData = ins;
        const scopedCount = cls && cls !== '__all__' ? allStudents.filter(s => s.class_name === cls) : allStudents;
        renderDashboardInsights({ students: scopedCount, className: cls === '__all__' ? overviewData.className : cls }, ins);
      } catch (_) {}
    }

    function renderClassAverages(list, elId, myClass) {
      const el = document.getElementById(elId);
      if (!list || !list.length) { el.innerHTML = '<p class="text-muted">Henüz veri yok.</p>'; return; }
      let html = '<div class="table-wrapper"><table class="simple-table"><tr><th>Sınıf</th><th>Öğrenci Sayısı</th><th>Ortalama Net</th></tr>';
      list.forEach(c => {
        html += `<tr><td>${escapeHtml(c.className)}${c.className === myClass ? ' (Sizin Sınıfınız)' : ''}</td><td>${c.studentCount}</td><td class="badge-net">${c.avgNet}</td></tr>`;
      });
      html += '</table></div>';
      el.innerHTML = html;
    }

    // ---- Ana Sayfa: EduPusula Öneriyor + Grafik + Isı Haritası + Risk Haritası ----
    function renderDashboardInsights(overview, insights) {
      document.getElementById('stat-student-count').textContent = overview.students.length;

      if (!insights) {
        document.getElementById('priority-cards').innerHTML = '<p class="text-muted">Yeterli veri birikince öneriler burada görünecek.</p>';
        document.getElementById('heatmap-list').innerHTML = '<p class="text-muted">Henüz veri yok.</p>';
        document.getElementById('radar-columns').innerHTML = '<p class="text-muted">Henüz veri yok.</p>';
        const riskCanvas = document.getElementById('risk-scatter-chart');
        if (riskCanvas) riskCanvas.closest('.risk-chart-box').innerHTML = '<p class="text-muted">Yeterli veri birikince burada görünecek.</p>';
        document.getElementById('stat-growth').textContent = '-';
        document.getElementById('stat-attention').textContent = '-';
        return;
      }

      document.getElementById('stat-growth').textContent = insights.trend.growthPct != null ? `${insights.trend.growthPct > 0 ? '+' : ''}${insights.trend.growthPct}%` : '-';
      document.getElementById('stat-attention').textContent = insights.radar.attention.length;

      // ---- Öncelik Kartları ----
      const cards = [];
      if (insights.priority.decline) {
        const d = insights.priority.decline;
        cards.push(`
          <div class="priority-card priority-critical">
            <span class="priority-label">🔴 Öncelikli</span>
            <p>${d.count} öğrencinin ${subjectName(d.subjectKey)} performansı son 3 denemede düşüş gösteriyor.</p>
            <button type="button" class="priority-action" onclick="openDeclineModal()">Öğrencileri Gör →</button>
          </div>`);
      }
      if (insights.priority.belowAvgTopic) {
        const t = insights.priority.belowAvgTopic;
        cards.push(`
          <div class="priority-card priority-warning">
            <span class="priority-label">🟠 Dikkat</span>
            <p>${escapeHtml(overview.className || 'Sınıfınızda')} sınıfında <b>${escapeHtml(t.kazanim)}</b> konusu sınıf ortalamasının altında (%${t.successRate}).</p>
            <button type="button" class="priority-action" onclick="document.getElementById('heatmap-section').scrollIntoView({behavior:'smooth'})">Konu Analizine Git →</button>
          </div>`);
      }
      if (insights.priority.personalRecords.length) {
        cards.push(`
          <div class="priority-card priority-success">
            <span class="priority-label">🟢 Başarı</span>
            <p>${insights.priority.personalRecords.length} öğrenci son denemede kişisel rekorunu kırdı! 🎉</p>
            <button type="button" class="priority-action" onclick="openCongratsModal()">Tebrik Mesajı Oluştur →</button>
          </div>`);
      }
      document.getElementById('priority-cards').innerHTML = cards.length
        ? cards.join('')
        : '<p class="text-muted">Şu an öne çıkan bir durum yok - her şey yolunda görünüyor 🎉</p>';

      // ---- Sınıf Gelişim Grafiği ----
      const trendBox = document.getElementById('class-trend-box');
      if (classTrendChart) { classTrendChart.destroy(); classTrendChart = null; }
      if (trendBox && insights.trend.exams.length >= 2) {
        trendBox.innerHTML = '<canvas id="class-trend-chart"></canvas>';
        const trendCanvas = document.getElementById('class-trend-chart');
        const labels = insights.trend.exams.map(e => e.examName);
        const classAvgData = insights.trend.exams.map(e => e.avgNet);
        const bestMap = {};
        ((insights.trend.bestStudent && insights.trend.bestStudent.data) || []).forEach(d => { bestMap[d.examId] = d.totalNet; });
        const bestData = insights.trend.exams.map(e => bestMap[e.examId] != null ? bestMap[e.examId] : null);

        const datasets = [{
          label: 'Sınıf Ortalaması',
          data: classAvgData,
          borderColor: '#2563EB',
          backgroundColor: makeAreaGradient(trendCanvas, 'rgba(37, 99, 235, 0.24)', 'rgba(37, 99, 235, 0.01)'),
          borderWidth: 3, fill: true, tension: 0.35,
          pointRadius: 5, pointHoverRadius: 7, pointBackgroundColor: '#2563EB', pointBorderColor: '#fff', pointBorderWidth: 2,
        }];
        if (insights.trend.bestStudent) {
          datasets.push({
            label: `En Başarılı: ${insights.trend.bestStudent.firstName} ${insights.trend.bestStudent.lastName}`,
            data: bestData,
            borderColor: '#0F766E',
            borderWidth: 2, borderDash: [5, 5], tension: 0.35, spanGaps: true,
            pointRadius: 4, pointBackgroundColor: '#0F766E',
          });
        }

        classTrendChart = new Chart(trendCanvas, { type: 'line', data: { labels, datasets }, options: chartDefaults() });

        const capEl = document.getElementById('growth-caption');
        if (insights.trend.growthPct != null) {
          const dir = insights.trend.growthPct >= 0 ? 'gelişim' : 'gerileme';
          capEl.textContent = `📈 Seçili kapsamda son ${insights.trend.exams.length} denemede %${Math.abs(insights.trend.growthPct)} ${dir} gözlemlendi.`;
        } else {
          capEl.textContent = '';
        }
      } else if (trendBox) {
        trendBox.innerHTML = renderEmptyStateHtml({
          variant: 'chart',
          title: 'Gelişim Grafiği İçin Veri Bekleniyor',
          desc: 'Net gelişim eğrisinin çizilebilmesi için en az 2 genel deneme sonucu gereklidir.',
        });
      }

      // ---- Konu Başarı Haritası (Kazanımdan Ödeve Köprülü + Görsel Bar) ----
      const heatEl = document.getElementById('heatmap-list');
      if (insights.topicHeatmap && insights.topicHeatmap.length) {
        heatEl.innerHTML = insights.topicHeatmap.map(t => {
          const cls = t.successRate < 50 ? 'hm-red' : t.successRate < 70 ? 'hm-yellow' : 'hm-green';
          return `<div class="heatmap-row">
            <span class="heatmap-topic">${subjectPillHtml(t.subjectKey)} <span style="margin-left:4px">${escapeHtml(t.kazanim)}</span></span>
            <div class="heatmap-actions">
              <div class="hm-bar-wrap" title="Başarı oranı: %${t.successRate}">
                <div class="hm-bar"><div class="hm-bar-fill ${cls}" style="width:${Math.min(100, Math.max(4, t.successRate))}%"></div></div>
                <span class="heatmap-score ${cls}">%${t.successRate}</span>
              </div>
              <button type="button" class="btn btn-secondary btn-sm" data-assign-kazanim="${escapeHtml(t.kazanim)}" data-assign-subject="${escapeHtml(t.subjectKey)}">Ödev ver</button>
            </div>
          </div>`;
        }).join('');
      } else {
        heatEl.innerHTML = renderEmptyStateHtml({
          variant: 'omr',
          title: 'Kazanım Haritası Henüz Oluşmadı',
          desc: 'Cevap anahtarlı bir optik tarama yüklendiğinde zayıf kazanımlar burada otomatik listelenir.',
          ctaLabel: 'Optik Okumaya Git',
          ctaOnclick: "showPage('omr');renderOmrDefinePage()",
        });
      }
      document.getElementById('ai-comment-text').textContent = insights.aiComment || 'Henüz yeterli veri yok.';

      // ---- Risk Haritası (Başarı Yönü matrisi) ----
      if (riskScatterChart) { riskScatterChart.destroy(); riskScatterChart = null; }
      const scatterBox = document.getElementById('risk-scatter-box');
      const allRadarPoints = [...insights.radar.rising, ...insights.radar.attention, ...insights.radar.fluctuating];
      if (scatterBox && allRadarPoints.length) {
        scatterBox.innerHTML = '<canvas id="risk-scatter-chart"></canvas>';
        const scatterCanvas = document.getElementById('risk-scatter-chart');
        const toPoints = list => list.map(s => ({ x: s.delta, y: s.latestNet, name: `${s.firstName} ${s.lastName}`, id: s.id }));
        riskScatterChart = new Chart(scatterCanvas, {
          type: 'scatter',
          data: {
            datasets: [
              { label: '🚀 Yükselişte', data: toPoints(insights.radar.rising), backgroundColor: '#16A34A', pointRadius: 7, pointHoverRadius: 9 },
              { label: '⚠️ Takip Gerekli', data: toPoints(insights.radar.attention), backgroundColor: '#DC2626', pointRadius: 7, pointHoverRadius: 9 },
              { label: '〰️ Dalgalı', data: toPoints(insights.radar.fluctuating), backgroundColor: '#D97706', pointRadius: 7, pointHoverRadius: 9 },
            ],
          },
          options: {
            responsive: true, maintainAspectRatio: false,
            onClick: (evt, elements) => {
              if (!elements.length) return;
              const { datasetIndex, index } = elements[0];
              const point = riskScatterChart.data.datasets[datasetIndex].data[index];
              openStudentDetail(point.id, point.name);
            },
            plugins: {
              legend: { labels: { color: '#475569', usePointStyle: true, padding: 14, font: { weight: '600' } } },
              tooltip: {
                backgroundColor: '#0B1530', titleColor: '#fff', bodyColor: '#E2E8F0',
                padding: 12, cornerRadius: 10,
                callbacks: { label: (ctx) => `${ctx.raw.name}: net değişimi ${ctx.raw.x > 0 ? '+' : ''}${ctx.raw.x}, güncel net ${ctx.raw.y}` },
              },
            },
            scales: {
              x: { title: { display: true, text: 'Net Değişimi', color: '#475569', font: { weight: '700' } }, ticks: { color: '#64748B' }, grid: { color: '#E2E8F0' } },
              y: { title: { display: true, text: 'Güncel Net Seviyesi', color: '#475569', font: { weight: '700' } }, ticks: { color: '#64748B' }, grid: { color: '#E2E8F0' } },
            },
          },
        });
      } else if (scatterBox) {
        scatterBox.innerHTML = '<p class="text-muted" style="padding:20px;text-align:center">Yeterli veri birikince burada görünecek.</p>';
      }

      // ---- Öğrenci Radarı ----
      const radarEl = document.getElementById('radar-columns');
      const col = (title, icon, items) => `
        <div class="radar-column">
          <h4>${icon} ${title}</h4>
          ${items.length ? items.map(s => `<button type="button" class="radar-item" data-open-student data-student-id="${s.id}" data-student-name="${escapeHtml(s.firstName + ' ' + s.lastName)}">${s.firstName} ${s.lastName}</button>`).join('') : '<p class="text-muted" style="font-size:12.5px">Yok</p>'}
        </div>`;
      radarEl.innerHTML =
        col('Yükselişte', '🚀', insights.radar.rising) +
        col('Takip Gerekli', '⚠️', insights.radar.attention) +
        col('Dalgalı Performans', '〰️', insights.radar.fluctuating);
    }

    function openDeclineModal() {
      if (!insightsData || !insightsData.priority || !insightsData.priority.decline) return;
      const d = insightsData.priority.decline;
      document.getElementById('list-modal-title').textContent = `${subjectName(d.subjectKey)} - Düşüş Gösteren Öğrenciler`;
      document.getElementById('list-modal-body').innerHTML = d.students.map(s => `
        <button type="button" class="radar-item" style="padding:12px" data-open-student data-student-id="${s.id}" data-student-name="${escapeHtml(s.firstName + ' ' + s.lastName)}">👤 ${s.firstName} ${s.lastName}</button>
      `).join('');
      document.getElementById('list-modal-overlay').classList.add('active');
      document.body.style.overflow = 'hidden';
    }

    function openCongratsModal() {
      if (!insightsData || !insightsData.priority || !insightsData.priority.personalRecords) return;
      document.getElementById('list-modal-title').textContent = 'Tebrik Mesajları';
      document.getElementById('list-modal-body').innerHTML = insightsData.priority.personalRecords.map((s) => {
        const msg = `Tebrikler ${s.firstName}! ${s.examName} denemesinde ${s.totalNet} net ile kişisel rekorunu kırdın. Bu tempoyla devam! 🎉`;
        return `
        <div class="summary-tile" style="margin-bottom:10px">
          <div class="label">${escapeHtml(s.firstName + ' ' + s.lastName)}</div>
          <p style="font-size:13.5px;margin-top:6px">${escapeHtml(msg)}</p>
          <button type="button" class="btn btn-primary btn-sm mt-2" data-send-message data-student-id="${s.id}" data-message="${escapeHtml(msg)}">📨 Öğrenciye Gönder</button>
        </div>`;
      }).join('');
      document.getElementById('list-modal-overlay').classList.add('active');
      document.body.style.overflow = 'hidden';
    }

    async function sendMessageToStudent(studentId, message, btn) {
      btn.disabled = true;
      btn.textContent = 'Gönderiliyor...';
      try {
        const res = await fetch('/api/teacher/message', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ studentId, message }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || 'Gönderilemedi.');
        btn.textContent = '✅ Öğrenciye Gönderildi';
      } catch (err) {
        btn.disabled = false;
        btn.textContent = '📨 Öğrenciye Gönder';
        alert('Mesaj gönderilemedi: ' + err.message);
      }
    }

    // ============================================================
    // FAZ 2 & 4: ALT SEKMELER (Deneme/Müfredat & OMR)
    // ============================================================
    function switchExamsHubTab(tabKey) {
      document.querySelectorAll('[data-exam-tab]').forEach(b => b.classList.toggle('active', b.dataset.examTab === tabKey));
      const pRes = document.getElementById('exams-pane-results');
      const pCmp = document.getElementById('exams-pane-compare');
      const pCur = document.getElementById('exams-pane-curriculum');
      if (pRes) pRes.style.display = tabKey === 'results' ? '' : 'none';
      if (pCmp) pCmp.style.display = tabKey === 'compare' ? '' : 'none';
      if (pCur) pCur.style.display = tabKey === 'curriculum' ? '' : 'none';
      if (tabKey === 'curriculum') initCurriculumExplorer();
    }

    async function initCurriculumExplorer() {
      const subjSel = document.getElementById('curr-subject-select');
      const gradeSel = document.getElementById('curr-grade-select');
      if (!subjSel) return;
      if (!omrMetaCache) {
        try { omrMetaCache = await fetch('/api/teacher/omr/meta').then(r => r.json()); } catch (_) { omrMetaCache = { subjects: [] }; }
      }
      if (!subjSel.options.length) {
        const subs = omrMetaCache.subjects || [];
        subjSel.innerHTML = subs.map(s => `<option value="${s.id}" data-code="${escapeHtml(s.code || '')}">${escapeHtml(s.name)}</option>`).join('');
        // Öğretmenin kendi branşını varsayılan seç
        if (currentMe && currentMe.subject) {
          const q = currentMe.subject.toLocaleLowerCase('tr');
          const hit = subs.find(s => (s.name || '').toLocaleLowerCase('tr').includes(q.slice(0, 4)));
          if (hit) subjSel.value = String(hit.id);
        }
        // Öğretmenin sınıflarından baskın kademeyi seç
        const firstCls = (allStudents[0] && allStudents[0].class_name) || '';
        const gm = /^\s*(\d+)/.exec(firstCls);
        if (gm && gradeSel) gradeSel.value = gm[1];
      }
      await loadCurriculumExplorer();
    }

    async function loadCurriculumExplorer() {
      const subjSel = document.getElementById('curr-subject-select');
      const gradeSel = document.getElementById('curr-grade-select');
      const body = document.getElementById('curriculum-explorer-body');
      if (!subjSel || !gradeSel || !body) return;
      const subjectId = Number(subjSel.value);
      const subjectNameText = (subjSel.options[subjSel.selectedIndex] || {}).textContent || '';
      const gradeLevel = gradeSel.value;
      if (!subjectId) { body.innerHTML = '<p class="text-muted">Ders bulunamadı.</p>'; return; }
      body.innerHTML = '<p class="text-muted">Konu ve kazanımlar yükleniyor…</p>';
      try {
        const resp = await fetch(`/api/teacher/omr/curriculum-topics?subjectId=${subjectId}&gradeLevel=${encodeURIComponent(gradeLevel)}`).then(r => r.json());
        const konular = resp.konular || [];
        if (!konular.length) {
          body.innerHTML = '<p class="text-muted">Bu ders ve sınıf düzeyi için kayıtlı müfredat konusu bulunamadı.</p>';
          return;
        }
        body.innerHTML = konular.map(t => {
          const kazList = t.kazanimlar || [];
          return `<details class="card" style="margin-bottom:10px;padding:14px 16px" open>
            <summary style="cursor:pointer;font-weight:800;color:var(--tc-navy);display:flex;justify-content:space-between;align-items:center;gap:10px;list-style:none">
              <span>📘 ${escapeHtml(t.konu_adi)} <small style="color:var(--tc-muted);font-weight:600">(${kazList.length} kazanım)</small></span>
              <div style="display:flex;gap:6px;flex-wrap:wrap" onclick="event.stopPropagation()">
                <button type="button" class="btn btn-secondary btn-sm" onclick="startOmrFromCurriculum(${subjectId}, '${escapeHtml(gradeLevel)}', '${escapeHtml(t.konu_adi).replace(/'/g, '&#39;')}')">📷 Kazanım Testi Oluştur</button>
                <button type="button" class="btn btn-primary btn-sm" data-assign-kazanim="${escapeHtml(t.konu_adi)}" data-assign-subject-id="${subjectId}" data-assign-subject="${escapeHtml(subjectNameText)}">🎯 Ödev Ver</button>
              </div>
            </summary>
            ${kazList.length ? `<ul style="margin:10px 0 0;padding-left:18px;font-size:13px;color:var(--tc-text);display:flex;flex-direction:column;gap:6px">
              ${kazList.map(k => `<li><b>${escapeHtml(k.kazanim_kodu || '')}</b> ${escapeHtml(k.kazanim_adi || '')}</li>`).join('')}
            </ul>` : ''}
          </details>`;
        }).join('');
      } catch (e) {
        body.innerHTML = '<p class="text-muted">Müfredat bilgileri alınamadı.</p>';
      }
    }

    function startOmrFromCurriculum(subjectId, gradeLevel, topicName) {
      window._omrPendingPreset = { subjectId, gradeLevel, topicName, title: `${topicName} Kazanım Testi` };
      showPage('omr');
      renderOmrDefinePage();
    }

    function switchOmrTab(tab) {
      document.querySelectorAll('[data-omr-tab]').forEach(b => b.classList.toggle('active', b.dataset.omrTab === tab));
      const pList = document.getElementById('omr-pane-list');
      const pCreate = document.getElementById('omr-pane-create');
      if (pList) pList.style.display = tab === 'list' ? '' : 'none';
      if (pCreate) pCreate.style.display = tab === 'create' ? '' : 'none';
    }

    // ============================================================
    // FAZ 5: İLETİŞİM (Tekil / Toplu / Grup / Veli) & REHBER SINIFIM
    // ============================================================
    function switchMessageHubTab(tab) {
      document.querySelectorAll('[data-msg-tab]').forEach(b => b.classList.toggle('active', b.dataset.msgTab === tab));
      const pSend = document.getElementById('msg-pane-send');
      const pHome = document.getElementById('msg-pane-homeroom');
      if (pSend) pSend.style.display = tab === 'send' ? '' : 'none';
      if (pHome) pHome.style.display = tab === 'homeroom' ? '' : 'none';
      if (tab === 'homeroom') initHomeroomOverviewPane();
    }

    function setMessageTargetMode(mode, btn) {
      messageTargetMode = mode;
      if (mode !== 'custom') customTargetStudentIds = [];
      document.querySelectorAll('#msg-target-pills .filter-pill').forEach(b => b.classList.toggle('active', b === btn || b.dataset.target === mode));
      const singleWrap = document.getElementById('msg-single-student-wrap');
      if (singleWrap) singleWrap.style.display = mode === 'single' ? '' : 'none';
      updateMessageRecipientPreview();
    }

    function getStudentsForMessageScope() {
      const cls = (document.getElementById('message-class-select') || {}).value || '';
      const inCls = cls ? (allStudents || []).filter(s => s.class_name === cls) : (allStudents || []);
      if (messageTargetMode === 'custom') return (allStudents || []).filter(s => customTargetStudentIds.includes(s.id));
      if (messageTargetMode === 'class') return inCls;
      if (messageTargetMode === 'rising') return inCls.filter(s => s.status === 'rising');
      if (messageTargetMode === 'attention') return inCls.filter(s => s.status === 'attention');
      const sid = Number((document.getElementById('message-student-select') || {}).value || 0);
      return sid ? (allStudents || []).filter(s => s.id === sid) : [];
    }

    function updateMessageRecipientPreview() {
      const prev = document.getElementById('msg-recipient-preview');
      if (!prev) return;
      if (messageTargetMode === 'single') { prev.style.display = 'none'; return; }
      const list = getStudentsForMessageScope();
      prev.style.display = '';
      const names = list.slice(0, 5).map(s => `${s.first_name} ${s.last_name}`).join(', ');
      prev.textContent = list.length
        ? `👥 Seçili grupta ${list.length} öğrenciye gönderilecek: ${names}${list.length > 5 ? ` ve ${list.length - 5} öğrenci daha` : ''}.`
        : '⚠️ Seçili şubede bu ölçüte uyan öğrenci bulunmuyor.';
    }

    function onMessageClassChange() {
      const cls = (document.getElementById('message-class-select') || {}).value || '';
      const studentSelect = document.getElementById('message-student-select');
      if (!studentSelect) return;
      const scoped = cls ? (allStudents || []).filter(s => s.class_name === cls) : (allStudents || []);
      const sorted = [...scoped].sort((a, b) => (a.first_name + ' ' + a.last_name).localeCompare(b.first_name + ' ' + b.last_name, 'tr'));
      studentSelect.innerHTML = '<option value="">Bir öğrenci seçin...</option>' +
        sorted.map(s => `<option value="${s.id}">${escapeHtml(s.first_name + ' ' + s.last_name)} (${escapeHtml(s.school_number || '-')})</option>`).join('');
      updateMessageRecipientPreview();
    }

    function renderMessagePage(students, className) {
      const classSelect = document.getElementById('message-class-select');
      if (!classSelect) return;
      const classNames = [...new Set((students || []).map(s => s.class_name).filter(Boolean))]
        .sort((a, b) => a.localeCompare(b, 'tr', { numeric: true }));
      classSelect.disabled = classNames.length <= 1;
      classSelect.innerHTML = classNames.length
        ? classNames.map(c => `<option value="${escapeHtml(c)}"${homeroomClass && c === homeroomClass ? ' selected' : ''}>${escapeHtml(c)}</option>`).join('')
        : `<option value="">${escapeHtml(className || '-')}</option>`;
      onMessageClassChange();

      // Rehber Sınıfım sekmesi: sınıf seçici doldur
      const hrSel = document.getElementById('homeroom-overview-class');
      if (hrSel) {
        hrSel.innerHTML = classNames.map(c => `<option value="${escapeHtml(c)}"${homeroomClass && c === homeroomClass ? ' selected' : ''}>${escapeHtml(c)}${homeroomClass === c ? ' (Rehber Sınıfım)' : ''}</option>`).join('');
      }
    }

    function applyMessageTemplate(kind) {
      const ta = document.getElementById('message-text');
      if (!ta) return;
      const templates = {
        congrats: 'Son deneme sınavındaki güzel yükselişini ve gayretini tebrik ederim! Bu düzenli çalışma temposunu koruyarak çok daha iyi sonuçlara ulaşacağına inanıyorum. 👏',
        support: 'Son denemedeki sonuçlar moralini bozmasın; eksik kazanımları birlikte tespit ettik. Kısa konu tekrarı ve düzenli soru çözümüyle hızla toparlayacağız, sana güveniyorum! 💪',
        homework: 'Sistem üzerinden tanımlanan haftalık tekrar ödevini son teslim tarihinden önce tamamlamayı unutma. Takıldığın soruları derste birlikte çözebiliriz. 📋',
        exam: 'Son deneme sınavı sonuçların açıklandı. Yanlış ve boş bıraktığın soruları mutlaka inceleyip konu eksiklerini not almanı rica ediyorum. 📝',
      };
      ta.value = templates[kind] || '';
      ta.focus();
    }

    window.openTargetedMessageForStudents = function ({ className, studentIds, kazanim, text, notifyParents }) {
      showPage('message');
      switchMessageHubTab('send');
      const clsSel = document.getElementById('message-class-select');
      if (clsSel && className) { clsSel.value = className; onMessageClassChange(); }
      customTargetStudentIds = studentIds || [];
      messageTargetMode = 'custom';
      document.querySelectorAll('#msg-target-pills .filter-pill').forEach(b => b.classList.remove('active'));
      const singleWrap = document.getElementById('msg-single-student-wrap');
      if (singleWrap) singleWrap.style.display = 'none';
      updateMessageRecipientPreview();
      const ta = document.getElementById('message-text');
      if (ta && kazanim) {
        ta.value = `Merhaba, son sınavda "${kazanim}" kazanımında eksiklerimiz olduğunu fark ettim. Bu konuyu kısa bir tekrar edip ilgili soruları yeniden çözmeni öneriyorum.`;
      }
      if (ta && text) ta.value = text;
      const np = document.getElementById('message-notify-parents');
      if (np && notifyParents != null) np.checked = !!notifyParents;
      if (ta) ta.focus();
    };

    function openQuickMessageForCurrentStudent() {
      const s = currentStudentDetailData && currentStudentDetailData.student;
      if (!s) return;
      showPage('message');
      switchMessageHubTab('send');
      setMessageTargetMode('single');
      const clsSel = document.getElementById('message-class-select');
      const cls = s.className || s.class_name;
      if (clsSel && cls) { clsSel.value = cls; onMessageClassChange(); }
      const stSel = document.getElementById('message-student-select');
      if (stSel) stSel.value = String(s.id);
      const ta = document.getElementById('message-text');
      if (ta) ta.focus();
    }

    async function sendCustomMessage() {
      const text = document.getElementById('message-text').value.trim();
      const notifyParents = !!(document.getElementById('message-notify-parents') && document.getElementById('message-notify-parents').checked);
      const statusEl = document.getElementById('message-send-status');
      const btn = document.getElementById('btn-send-custom-msg');
      if (!text) { statusEl.textContent = '❌ Lütfen bir mesaj yazın.'; return; }

      const payload = { message: text, notifyParents };
      if (messageTargetMode === 'single') {
        const studentId = Number(document.getElementById('message-student-select').value);
        if (!studentId) { statusEl.textContent = '❌ Lütfen bir öğrenci seçin.'; return; }
        payload.studentId = studentId;
      } else {
        const targets = getStudentsForMessageScope();
        if (!targets.length) { statusEl.textContent = '❌ Seçili grupta öğrenci yok.'; return; }
        payload.studentIds = targets.map(s => s.id);
      }

      statusEl.textContent = 'Gönderiliyor…';
      if (btn) btn.disabled = true;
      try {
        const res = await fetch('/api/teacher/message', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || 'Gönderilemedi.');
        const pNote = data.parentCount ? ` (+ ${data.parentCount} veliye bildirim iletildi)` : '';
        statusEl.textContent = `✅ ${data.sentCount || 1} öğrenciye mesaj gönderildi${pNote}.`;
        document.getElementById('message-text').value = '';
      } catch (err) {
        statusEl.textContent = '❌ ' + err.message;
      } finally {
        if (btn) btn.disabled = false;
      }
    }

    async function initHomeroomOverviewPane() {
      const sel = document.getElementById('homeroom-overview-class');
      const cls = (sel && sel.value) || homeroomClass || ((allStudents[0] && allStudents[0].class_name) || '');
      await loadHomeroomOverview(cls);
    }

    async function loadHomeroomOverview(cls) {
      const body = document.getElementById('homeroom-overview-body');
      const addBtn = document.getElementById('homeroom-add-btn');
      if (!body) return;
      if (!cls) { body.innerHTML = '<p class="text-muted">Görüntülenecek şube bulunamadı.</p>'; return; }
      if (addBtn) addBtn.style.display = (homeroomClass && homeroomClass === cls) ? '' : 'none';
      body.innerHTML = '<p class="text-muted">Sınıf rehberlik verileri yükleniyor…</p>';
      try {
        const d = await fetch(`/api/teacher/homeroom/overview?class_name=${encodeURIComponent(cls)}`).then(r => r.json());
        if (d.error) throw new Error(d.error);
        const stList = d.students || [];
        const missedAny = stList.filter(s => s.missedExams > 0).length;
        let html = `
          <div class="summary-tile-grid" style="margin-bottom:14px">
            <div class="summary-tile"><div class="label">Şube Mevcudu</div><div class="value">${stList.length} öğrenci</div></div>
            <div class="summary-tile"><div class="label">Kademe Denemesi</div><div class="value">${d.totalExams} sınav · ${missedAny ? `<span style="color:#B45309">${missedAny} eksik katılımlı</span>` : 'Tam katılım'}</div></div>
            <div class="summary-tile"><div class="label">Aktif Ödevler</div><div class="value">${d.totalAssignments} ödev</div></div>
            <div class="summary-tile"><div class="label">Bağlı Veli Hesabı</div><div class="value">${d.parentLinkedCount} / ${stList.length}</div></div>
          </div>
          <div class="ranked-table-wrapper">
            <table class="ranked-table">
              <thead>
                <tr>
                  <th>No</th><th>Öğrenci</th><th>Deneme Katılımı</th><th>Son / Ort. Net</th>
                  <th>Ödev Tamamlama</th><th>Veli Hesabı</th><th>Gözlem Notu</th><th style="text-align:right">İşlem</th>
                </tr>
              </thead>
              <tbody>
                ${stList.map(s => `
                  <tr data-open-student data-student-id="${s.id}" data-student-name="${escapeHtml(s.name)}">
                    <td>${escapeHtml(s.schoolNumber || '-')}</td>
                    <td><strong style="color:var(--tc-navy)">${escapeHtml(s.name)}</strong></td>
                    <td>${s.enteredExams}/${s.totalExams} ${s.missedExams > 0 ? `<span class="status-badge fluctuating">${s.missedExams} girmedi</span>` : '<span class="status-badge rising">Tam</span>'}</td>
                    <td><b>${s.latestNet != null ? s.latestNet : '-'}</b> <span class="text-muted">/ ${s.avgNet != null ? s.avgNet : '-'}</span></td>
                    <td>${d.totalAssignments ? `${s.assignmentsSubmitted}/${s.assignmentsTotal}` : '<span class="text-muted">-</span>'}</td>
                    <td>${s.hasParent ? '<span class="status-badge rising">Bağlı</span>' : '<span class="status-badge attention">Yok</span>'}</td>
                    <td>${s.notesCount ? `<span class="tc-note-tag">${s.notesCount} not</span>` : '<span class="text-muted">-</span>'}</td>
                    <td style="text-align:right">
                      <button type="button" class="btn-detail-sm" data-open-student data-student-id="${s.id}" data-student-name="${escapeHtml(s.name)}">Karne &amp; Not →</button>
                    </td>
                  </tr>`).join('')}
              </tbody>
            </table>
          </div>`;
        body.innerHTML = html;
      } catch (e) {
        body.innerHTML = `<p class="text-muted">Rehber sınıf özeti alınamadı: ${escapeHtml(e.message)}</p>`;
      }
    }

    // ---- Ödev Merkezi (Faz 3: Kokpit Taslakları + Kazanımdan Tek Tıkla Ödev + Filtreli Seçici) ----
    let approvedQuestionsCache = null;

    function openQuickAssignmentCreator() {
      showPage('assignments');
      renderAssignmentsPage().then(() => {
        const card = document.getElementById('new-assignment-card');
        if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
    }

    window.openTargetedAssignmentFromKazanim = async function ({ className, subjectKey, subjectId, kazanim }) {
      pendingAssignmentPreset = { className, subjectKey, subjectId, kazanim };
      showPage('assignments');
      await renderAssignmentsPage();
    };

    // Ödev Merkezi alt sekmeleri: 'list' (taslaklar, yeni ödev, yayınlananlar) | 'takip' (odev-takip.js)
    var assignmentsTab = 'list';
    window.switchAssignmentsTab = function (tab) {
      assignmentsTab = tab === 'takip' ? 'takip' : 'list';
      document.querySelectorAll('[data-assign-tab]').forEach(b => b.classList.toggle('active', b.dataset.assignTab === assignmentsTab));
      const list = document.getElementById('assign-pane-list');
      const takip = document.getElementById('assign-pane-takip');
      if (list) list.style.display = assignmentsTab === 'list' ? '' : 'none';
      if (takip) takip.style.display = assignmentsTab === 'takip' ? '' : 'none';
      if (assignmentsTab === 'takip' && takip && window.OdevTakip) OdevTakip.render(takip);
    };

    async function renderAssignmentsPage(focusDraftId) {
      const container = document.getElementById('page-assignments');
      container.innerHTML = `<p class="text-muted">Yükleniyor...</p>`;
      let list = [], drafts = [];
      try {
        const [aRes, dRes] = await Promise.all([
          fetch('/api/teacher/assignments').then(r => r.json()),
          fetch('/api/kokpit/taslaklar').then(r => r.ok ? r.json() : { taslaklar: [] }).catch(() => ({ taslaklar: [] })),
        ]);
        list = Array.isArray(aRes) ? aRes : [];
        drafts = (dRes.taslaklar || []).filter(t => t.durum === 'taslak');
        pendingDraftsCache = drafts;
        updateActionBadges();
      } catch (e) {
        container.innerHTML = `<p class="text-muted">❌ Ödevler yüklenemedi.</p>`;
        return;
      }
      const classNames = [...new Set((allStudents || []).map(s => s.class_name).filter(Boolean))]
        .sort((a, b) => a.localeCompare(b, 'tr', { numeric: true }));

      const draftsHtml = drafts.length ? `
        <div class="card" style="margin-bottom:16px;border-color:#FCD34D !important;background:#FFFDF5 !important">
          <div class="card-header">
            <div>
              <h3 class="card-title"><span class="card-icon">🏫</span> Okul Yönetiminden Gelen Taslak Ödev Önerileri (${drafts.length})</h3>
              <p class="text-muted" style="font-size:13px;margin-top:2px">Yönetim kokpitinden şube kazanım uyarılarına göre önerildi. Siz onaylayana kadar öğrencilere görünmez.</p>
            </div>
          </div>
          <div id="kokpit-drafts-list">
            ${drafts.map(t => `
              <div class="tc-draft-card" id="draft-row-${t.id}" style="${focusDraftId === t.id ? 'box-shadow:0 0 0 3px rgba(247,162,27,.35)' : ''}">
                <div style="flex:1;min-width:220px">
                  <h4>${escapeHtml(t.baslik)}</h4>
                  <p><b>${escapeHtml(t.sube)}</b> · ${escapeHtml(t.dersAd)} · Önerilen: ${t.soruSayisi || 10} soru</p>
                  ${t.kazanimlar && t.kazanimlar.length ? `<p style="font-size:12px;margin-top:3px">🎯 Kazanım: ${t.kazanimlar.map(escapeHtml).join(', ')}</p>` : ''}
                </div>
                <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
                  <input type="date" id="draft-due-${t.id}" class="form-control" style="width:150px;font-size:12.5px" title="Son teslim tarihi (isteğe bağlı)">
                  <button type="button" class="btn btn-secondary btn-sm" onclick="previewKokpitDraft(${t.id})">👁️ Soruları Gör</button>
                  <button type="button" class="btn btn-primary btn-sm" onclick="publishKokpitDraft(${t.id}, this)">✅ Onayla &amp; Yayınla</button>
                  <button type="button" class="btn btn-secondary btn-sm" style="color:#B91C1C" onclick="rejectKokpitDraft(${t.id})">Reddet</button>
                </div>
              </div>`).join('')}
          </div>
        </div>` : '';

      if (focusDraftId) assignmentsTab = 'list';
      container.innerHTML = `
        <div class="tc-subtabs" role="tablist" aria-label="Ödev Merkezi görünümleri">
          <button type="button" class="tc-subtab ${assignmentsTab === 'list' ? 'active' : ''}" data-assign-tab="list" onclick="switchAssignmentsTab('list')">📋 Ödevler</button>
          <button type="button" class="tc-subtab ${assignmentsTab === 'takip' ? 'active' : ''}" data-assign-tab="takip" onclick="switchAssignmentsTab('takip')">📈 Ödev Takip</button>
        </div>
        <div id="assign-pane-takip" style="${assignmentsTab === 'takip' ? '' : 'display:none'}"></div>
        <div id="assign-pane-list" style="${assignmentsTab === 'list' ? '' : 'display:none'}">
        ${draftsHtml}
        <div class="card" id="new-assignment-card">
          <div class="card-header"><h3 class="card-title"><span class="card-icon">➕</span> Yeni Ödev Oluştur</h3></div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit, minmax(200px, 1fr));gap:14px">
            <div>
              <label class="form-label">Şube</label>
              <select id="assignment-class" class="form-control" onchange="onAssignmentClassChange()">
                ${classNames.map(c => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join('')}
              </select>
            </div>
            <div>
              <label class="form-label">Ödev Başlığı</label>
              <input type="text" id="assignment-title" class="form-control" placeholder="Örn: Üslü İfadeler Telafi Ödevi">
            </div>
            <div>
              <label class="form-label">Son Teslim Tarihi (opsiyonel)</label>
              <input type="date" id="assignment-due" class="form-control">
            </div>
          </div>
          <div class="mt-2">
            <label class="form-label">Açıklama / Öğrenciye Not (opsiyonel)</label>
            <textarea id="assignment-description" class="form-control" rows="2" placeholder="Örn: Yanlış yaptığınız soruların çözümlerini defterinize not alın."></textarea>
          </div>

          <div class="mt-2">
            <label class="form-label">Atama Modu</label>
            <select id="assignment-mode" class="form-control" onchange="onAssignmentModeChange()">
              <option value="manual">📝 Manuel — Soruları kendim seçeceğim (liste tarife göre süzülür)</option>
              <option value="auto">🎯 Otomatik — Sistem tarifi doldursun (tüm sınıfa aynı sorular)</option>
              <option value="smart">🧠 Akıllı — Tarif her öğrenciye ayrı uygulanır (kendi zayıf kazanımlarına göre)</option>
              <option value="checklist">✅ Kontrol listesi — Soru seçmeden (kitap, defter, proje…); yapıp yapmadığını ben işaretlerim</option>
            </select>
          </div>

          <div id="assignment-checklist-fields" class="mt-2" style="display:none">
            <div style="display:grid;grid-template-columns:repeat(auto-fit, minmax(200px, 1fr));gap:14px">
              <div>
                <label class="form-label">Ders (opsiyonel)</label>
                <input type="text" id="assignment-cl-subject" class="form-control" list="assignment-cl-subjects" maxlength="80" placeholder="Örn: Matematik">
                <datalist id="assignment-cl-subjects"></datalist>
              </div>
            </div>
            <p class="text-muted" style="font-size:12.5px;margin-top:8px">✅ Öğrenciler ödevi ekranda görür ama cevap girmez. Son tarihten sonra "📊 Sonuçlar"dan her öğrenciyi <b>Tam / Kısmi / Yapmadı / Muaf</b> olarak işaretlersiniz; Ödev Takip çizelgesine bu işaretler yansır. İşaretlenmeyen öğrenci "kontrol edilmedi" sayılır, orana katılmaz.</p>
          </div>

          <div id="assignment-recipe" class="qb-recipe mt-2">
            <div class="qb-recipe-head">
              <div>
                <b>🧾 Ödev Tarifi</b>
                <span class="text-muted">Konu/kazanım ve zorluk dağılımını seçin. Soru listesi ve otomatik seçim buna uyar.</span>
              </div>
              <div class="qb-recipe-saved">
                <select id="rc-saved" class="form-control" onchange="applySavedRecipe()" title="Kayıtlı tarifler"><option value="">Kayıtlı tarifler…</option></select>
                <button type="button" class="btn btn-secondary btn-sm" onclick="saveCurrentRecipe()" title="Bu tarifi adla kaydet">💾 Kaydet</button>
                <button type="button" class="btn btn-secondary btn-sm" id="rc-saved-del" onclick="deleteSavedRecipe()" title="Seçili kayıtlı tarifi sil" disabled>🗑</button>
              </div>
            </div>
            <div class="qb-recipe-grid">
              <div>
                <label class="form-label">Ders</label>
                <select id="rc-subject" class="form-control" onchange="onRecipeSubjectChange()"></select>
                <div class="qb-recipe-scope-label">
                  <span class="form-label" style="margin:0">Konu ve kazanımlar</span>
                  <span id="rc-scope-summary" class="text-muted"></span>
                </div>
                <div class="qb-recipe-scope-tools">
                  <input type="search" id="rc-scope-search" class="form-control" placeholder="Konu ya da kazanım ara…" oninput="filterRecipeScope()">
                  <button type="button" class="btn btn-secondary btn-sm" onclick="clearRecipeScope()">Temizle</button>
                </div>
                <div id="rc-scope" class="qb-recipe-scope"></div>
              </div>
              <div>
                <label class="form-label">Kaç soru, hangi zorlukta?</label>
                <div class="qb-ai-count-row">
                  <label class="qb-ai-count qb-diff-kolay">Kolay <input type="number" id="rc-cnt-kolay" class="form-control" min="0" max="50" value="4" oninput="updateRecipeInfo()"></label>
                  <label class="qb-ai-count qb-diff-orta">Orta <input type="number" id="rc-cnt-orta" class="form-control" min="0" max="50" value="4" oninput="updateRecipeInfo()"></label>
                  <label class="qb-ai-count qb-diff-zor">Zor <input type="number" id="rc-cnt-zor" class="form-control" min="0" max="50" value="2" oninput="updateRecipeInfo()"></label>
                  <span class="qb-ai-total">= <b id="rc-total">10</b> soru</span>
                </div>
                <div class="qb-recipe-presets">
                  <span class="text-muted">Hazır:</span>
                  <button type="button" class="btn btn-secondary btn-sm" onclick="setRecipeMix(4,4,2)">Dengeli 4-4-2</button>
                  <button type="button" class="btn btn-secondary btn-sm" onclick="setRecipeMix(5,4,1)">Kolay ağırlıklı 5-4-1</button>
                  <button type="button" class="btn btn-secondary btn-sm" onclick="setRecipeMix(2,5,3)">Sınav provası 2-5-3</button>
                </div>
                <div id="rc-availability" class="qb-recipe-avail"></div>
                <label class="form-label" style="margin-top:10px">Sorular kazanımlara nasıl yayılsın?</label>
                <select id="rc-spread" class="form-control" onchange="updateRecipeInfo()">
                  <option value="zayif">Önce zayıf kazanımlar</option>
                  <option value="esit">Kazanımlara eşit</option>
                  <option value="havuz">Rastgele (havuz oranında)</option>
                </select>
                <div class="qb-ai-opts">
                  <label><input type="checkbox" id="rc-fill" checked onchange="updateRecipeInfo()"> Bir zorlukta soru yetmezse yakın zorluktan tamamla</label>
                  <label><input type="checkbox" id="rc-skip-used" checked> Bu şubeye daha önce verilen soruları kullanma</label>
                  <label><input type="checkbox" id="rc-unknown" onchange="onRecipeUnknownChange()"> Sınıf düzeyi girilmemiş soruları da kullan</label>
                </div>
              </div>
            </div>
            <div id="rc-manual-actions" class="qb-recipe-actions">
              <button type="button" class="btn btn-primary btn-sm" onclick="runAiAssignment(this)">🤖 Tarife göre otomatik doldur</button>
              <span class="text-muted" style="font-size:12.5px">Seçimi sistem yapar; zayıf kazanımdan ya da başka zorluktan gelen soruları işaretler. Önizlemede değiştirebilirsiniz.</span>
              <span id="ai-status" class="text-muted" style="font-size:12.5px"></span>
            </div>
          </div>

          <div id="assignment-manual-fields" class="mt-2">
            <div class="qb-toolbar">
              <div class="qb-toolbar-title">
                <span class="form-label" style="margin:0">Soru Havuzu</span>
                <span id="qb-visible-count" class="text-muted"></span>
                <span class="qb-selected-pill"><b id="qb-selected-count">0</b> seçili</span>
                <span id="qb-quota" class="qb-quota"></span>
              </div>
              <div class="qb-toolbar-actions">
                <button type="button" class="btn btn-secondary btn-sm" onclick="clearAssignmentSelection()">Seçimi temizle</button>
              </div>
            </div>
            <div class="qb-filters">
              <label class="qb-check" title="Kapalıyken tarif dışındaki sorular da listelenir"><input type="checkbox" id="qb-filter-recipe" checked onchange="filterQuestionPicker()"> Tarife göre süz</label>
              <select id="qb-filter-grade" class="form-control" onchange="filterQuestionPicker()" title="Sınıf düzeyi - şube seçilince otomatik ayarlanır"><option value="">Tüm Sınıflar</option></select>
              <select id="qb-filter-subject" class="form-control" onchange="filterQuestionPicker()"><option value="">Tüm Dersler</option></select>
              <select id="qb-filter-diff" class="form-control" onchange="filterQuestionPicker()">
                <option value="">Tüm Zorluklar</option><option value="kolay">Kolay</option><option value="orta">Orta</option><option value="zor">Zor</option><option value="yok">Zorluk girilmemiş</option>
              </select>
              <input type="search" id="qb-filter-search" class="form-control" placeholder="Kod, konu, kazanım ara…" oninput="filterQuestionPicker()">
              <label class="qb-check"><input type="checkbox" id="qb-filter-unknown" onchange="filterQuestionPicker()"> Sınıfı belirsizleri de göster</label>
              <label class="qb-check"><input type="checkbox" id="qb-filter-selected" onchange="filterQuestionPicker()"> Yalnızca seçilenler</label>
            </div>
            <div id="assignment-question-picker" class="qb-grid">
              <p class="text-muted">Yükleniyor...</p>
            </div>
            <div id="assignment-ai-note" class="text-muted" style="margin-top:6px;font-size:12px"></div>
          </div>

          <p id="assignment-auto-fields" class="text-muted mt-2" style="display:none;font-size:12.5px">🎯 "Önizle ve Yayınla"ya bastığınızda sistem tarifi havuzdan rastgele doldurur; tüm sınıf aynı soruları görür. Önizlemede soruları değiştirebilirsiniz.</p>
          <p id="assignment-smart-fields" class="text-muted mt-2" style="display:none;font-size:12.5px">🧠 Tarif her öğrenciye ayrı uygulanır: önce öğrencinin ödevlerde yanlış yaptığı kazanımlar, yoksa şubenin denemelerdeki zayıf kazanımları öne alınır. Herkesin seti farklıdır.</p>

          <div style="display:flex;align-items:center;gap:12px;margin-top:14px">
            <button type="button" class="btn btn-primary" id="assignment-publish-btn" onclick="openAssignmentPreview()">👁️ Önizle ve Yayınla</button>
            <span id="assignment-create-status" class="text-muted" style="font-size:13px"></span>
          </div>
        </div>

        <div class="card mt-2">
          <div class="card-header">
            <h3 class="card-title"><span class="card-icon">📋</span> Yayınlanan Ödevlerim (${list.length})</h3>
          </div>
          ${renderAssignmentsTable(list)}
        </div>
        <div id="assignment-results-card"></div>
        </div>
      `;
      if (assignmentsTab === 'takip' && window.OdevTakip) OdevTakip.render(document.getElementById('assign-pane-takip'));

      await loadQuestionPicker();
      await loadSavedRecipes();
      onAssignmentModeChange();

      if (pendingAssignmentPreset) {
        const p = pendingAssignmentPreset;
        pendingAssignmentPreset = null;
        const clsSel = document.getElementById('assignment-class');
        if (clsSel && p.className && [...clsSel.options].some(o => o.value === p.className)) clsSel.value = p.className;
        const titleInp = document.getElementById('assignment-title');
        if (titleInp && p.kazanim) titleInp.value = `${p.kazanim} — Telafi Ödevi`;
        const descInp = document.getElementById('assignment-description');
        if (descInp && p.kazanim) descInp.value = `"${p.kazanim}" kazanımındaki eksikleri pekiştirmek için hazırlanan çalışma.`;
        const modeSel = document.getElementById('assignment-mode');
        if (modeSel) {
          modeSel.value = 'auto';
          onAssignmentClassChange();
          const subjSel = document.getElementById('rc-subject');
          if (subjSel) {
            const disp = (p.subjectKey ? subjectName(p.subjectKey) : '').toLocaleLowerCase('tr');
            const opt = disp && [...subjSel.options].find(o => o.textContent.toLocaleLowerCase('tr').includes(disp.slice(0, 4)));
            if (opt) { subjSel.value = opt.value; onRecipeSubjectChange(); }
          }
          if (p.kazanim) {
            // Uyarıdaki kazanım ("M.7.1.2.3 ..." ya da adı) tarifte işaretlenir.
            const key = p.kazanim.toLocaleLowerCase('tr');
            const kodu = key.split(/\s|-/)[0];
            rcScopeTopics.forEach(t => t.kazanimlar.forEach(k => {
              const kk = k.kod.toLocaleLowerCase('tr');
              if (kk === kodu || (k.ad && key.includes(k.ad.toLocaleLowerCase('tr').slice(0, 20)))) rcState.kaz.add(k.kod);
            }));
            renderRecipeScope();
          }
          onAssignmentModeChange();
        }
        const card = document.getElementById('new-assignment-card');
        if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    }

    async function previewKokpitDraft(tid) {
      try {
        const t = await fetch(`/api/kokpit/taslaklar/${tid}`).then(r => r.json());
        document.getElementById('list-modal-title').textContent = `${t.baslik} · Önizleme`;
        const qHtml = (t.sorular && t.sorular.length)
          ? `<ul style="padding-left:18px;font-size:13px;display:flex;flex-direction:column;gap:6px">${t.sorular.map(q => `<li><b>${escapeHtml(q.kod || '#' + q.id)}</b> — ${escapeHtml(q.metin || (q.gorsel ? '(Görselli soru)' : ''))}</li>`).join('')}</ul>`
          : `<p class="text-muted">Bu taslak otomatik modda ${t.soruSayisi || 10} soru seçecek şekilde hazırlandı.</p>`;
        document.getElementById('list-modal-body').innerHTML = `
          <p style="font-size:13.5px;white-space:pre-line">${escapeHtml(t.aciklama || '')}</p>
          ${t.kazanimlar && t.kazanimlar.length ? `<p style="font-size:13px"><b>Kazanımlar:</b> ${t.kazanimlar.map(escapeHtml).join('; ')}</p>` : ''}
          <div style="margin-top:10px">${qHtml}</div>`;
        document.getElementById('list-modal-overlay').classList.add('active');
      } catch (e) {
        alert('Taslak detayı alınamadı.');
      }
    }

    async function publishKokpitDraft(tid, btn) {
      if (btn) btn.disabled = true;
      try {
        const t = await fetch(`/api/kokpit/taslaklar/${tid}`).then(r => r.json());
        const dueInp = document.getElementById(`draft-due-${tid}`);
        const dueDate = dueInp && dueInp.value ? dueInp.value : null;
        const hasManual = t.sorular && t.sorular.length > 0;
        const payload = {
          mode: hasManual ? 'manual' : 'auto',
          className: t.sube,
          title: t.baslik,
          description: t.aciklama || '',
          dueDate,
        };
        if (hasManual) payload.questionIds = t.sorular.map(q => q.id);
        else { payload.subjectId = t.subjectId; payload.questionCount = t.soruSayisi || 10; }
        const r = await fetch('/api/teacher/assignments', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const data = await r.json();
        if (!r.ok) throw new Error(data.error || 'Yayınlanamadı.');
        await fetch(`/api/kokpit/taslaklar/${tid}/durum`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ durum: 'yayinlandi', odevId: data.id }),
        });
        await renderAssignmentsPage();
      } catch (e) {
        alert('Taslak yayınlanamadı: ' + e.message);
        if (btn) btn.disabled = false;
      }
    }

    async function rejectKokpitDraft(tid) {
      if (!confirm('Bu taslak ödev önerisini reddetmek istiyor musunuz?')) return;
      await fetch(`/api/kokpit/taslaklar/${tid}/durum`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ durum: 'reddedildi' }),
      });
      await renderAssignmentsPage();
    }

    function onAssignmentModeChange() {
      const mode = document.getElementById('assignment-mode').value;
      const kontrol = mode === 'checklist';
      document.getElementById('assignment-manual-fields').style.display = mode === 'manual' ? '' : 'none';
      document.getElementById('assignment-auto-fields').style.display = mode === 'auto' ? '' : 'none';
      document.getElementById('assignment-smart-fields').style.display = mode === 'smart' ? '' : 'none';
      const act = document.getElementById('rc-manual-actions');
      if (act) act.style.display = mode === 'manual' ? '' : 'none';
      const recipe = document.getElementById('assignment-recipe');
      if (recipe) recipe.style.display = kontrol ? 'none' : '';
      const cl = document.getElementById('assignment-checklist-fields');
      if (cl) cl.style.display = kontrol ? '' : 'none';
      const btn = document.getElementById('assignment-publish-btn');
      if (btn) btn.textContent = kontrol ? '✅ Yayınla' : '👁️ Önizle ve Yayınla';
      if (kontrol) {
        const dl = document.getElementById('assignment-cl-subjects');
        const subs = new Set([...(document.getElementById('rc-subject') || { options: [] }).options].map(o => o.value).filter(Boolean));
        if (currentMe && currentMe.subject) subs.add(currentMe.subject);
        if (dl) dl.innerHTML = [...subs].map(s => `<option value="${escapeHtml(s)}"></option>`).join('');
        const inp = document.getElementById('assignment-cl-subject');
        if (inp && !inp.value) inp.value = (currentMe && currentMe.subject) || (subs.size === 1 ? [...subs][0] : '');
      }
      updateRecipeInfo();
    }

    // Kontrol listesi ödevi: soru yok, önizleme yok - doğrudan yayınlanır.
    async function publishChecklistAssignment() {
      const statusEl = document.getElementById('assignment-create-status');
      const form = readAssignmentForm();
      if (!form.className) { statusEl.textContent = '❌ Şube seçin.'; return; }
      if (!form.title) { statusEl.textContent = '❌ Ödev başlığı girin.'; document.getElementById('assignment-title').focus(); return; }
      const btn = document.getElementById('assignment-publish-btn');
      if (btn) btn.disabled = true;
      statusEl.textContent = 'Yayınlanıyor…';
      try {
        const res = await fetch('/api/teacher/assignments', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            mode: 'checklist', className: form.className, title: form.title, description: form.description,
            dueDate: form.dueDate, subjectName: ((document.getElementById('assignment-cl-subject') || {}).value || '').trim(),
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || 'Ödev oluşturulamadı.');
        await renderAssignmentsPage();
        const st = document.getElementById('assignment-create-status');
        if (st) st.textContent = '✅ Kontrol listesi ödevi yayınlandı.';
      } catch (err) {
        statusEl.textContent = '❌ ' + err.message;
        if (btn) btn.disabled = false;
      }
    }

    // ---- Ödev tarifi: kapsam (konu/kazanım) + zorluk dağılımı ----
    // Tüm modlar aynı tarifi kullanır. Kapsam havuz önbelleğinden
    // (approvedQuestionsCache) şubenin sınıf düzeyine göre çıkarılır.
    const rcState = { kaz: new Set() };
    let rcScopeTopics = [];  // [{name, kazanimlar:[{kod, ad, c:{kolay,orta,zor,yok}}]}]
    let savedRecipesCache = [];
    let assignmentRecipeById = {};

    function rcNum(id) {
      return Math.max(0, Math.min(50, Number((document.getElementById(id) || {}).value) || 0));
    }

    function qbGradePool() {
      const g = qbClassGrade();
      const unknownToo = !!(document.getElementById('rc-unknown') || {}).checked;
      return (approvedQuestionsCache || []).filter(q => !g || String(q.gradeLevel || '') === g || (!q.gradeLevel && unknownToo));
    }

    function rcSubject() {
      return ((document.getElementById('rc-subject') || {}).value || '').trim();
    }

    // Tarifin kapsamındaki havuz soruları (daha önce verilenler hariç tutulmaz;
    // onu sunucu bilir ve önizlemede söyler).
    function rcScopePool() {
      const subj = rcSubject();
      if (!subj) return [];
      return qbGradePool().filter(q => q.subjectName === subj && (!rcState.kaz.size || rcState.kaz.has(q.kazanimKodu || '')));
    }

    function populateAiSubjects() {
      const sel = document.getElementById('rc-subject');
      if (!sel || !approvedQuestionsCache) return;
      const prev = sel.value;
      const subs = [...new Set(qbGradePool().map(q => q.subjectName).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'tr'));
      sel.innerHTML = subs.length
        ? subs.map(s => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join('')
        : '<option value="">Bu sınıf için soru yok</option>';
      if (subs.includes(prev)) sel.value = prev;
      onRecipeSubjectChange(subs.includes(prev));
    }

    function onRecipeSubjectChange(keepScope) {
      if (keepScope !== true) rcState.kaz.clear();
      const subj = rcSubject();
      const byTopic = new Map();
      qbGradePool().filter(q => q.subjectName === subj).forEach(q => {
        const tName = q.topicName || 'Konu belirtilmemiş';
        if (!byTopic.has(tName)) byTopic.set(tName, new Map());
        const kod = q.kazanimKodu || '';
        if (!kod) return;
        const kmap = byTopic.get(tName);
        if (!kmap.has(kod)) kmap.set(kod, { kod, ad: q.kazanimAdi || '', c: { kolay: 0, orta: 0, zor: 0, yok: 0 } });
        kmap.get(kod).c[q.difficulty || 'yok']++;
      });
      rcScopeTopics = [...byTopic.entries()]
        .map(([name, kmap]) => ({ name, kazanimlar: [...kmap.values()].sort((a, b) => a.kod.localeCompare(b.kod, 'tr', { numeric: true })) }))
        .filter(t => t.kazanimlar.length)
        .sort((a, b) => (a.kazanimlar[0].kod).localeCompare(b.kazanimlar[0].kod, 'tr', { numeric: true }));
      const known = new Set(rcScopeTopics.flatMap(t => t.kazanimlar.map(k => k.kod)));
      [...rcState.kaz].forEach(k => { if (!known.has(k)) rcState.kaz.delete(k); });
      renderRecipeScope();
      const subjFilter = document.getElementById('qb-filter-subject');
      if (subjFilter && subj && [...subjFilter.options].some(o => o.value === subj)) subjFilter.value = subj;
      updateRecipeInfo();
    }

    function onRecipeUnknownChange() {
      populateAiSubjects();
    }

    function rcCountsHtml(c) {
      return `<span class="qb-recipe-cnt" title="Kolay · Orta · Zor${c.yok ? ' · zorluğu belirsiz' : ''}">K${c.kolay} · O${c.orta} · Z${c.zor}${c.yok ? ` · ?${c.yok}` : ''}</span>`;
    }

    function renderRecipeScope() {
      const box = document.getElementById('rc-scope');
      if (!box) return;
      if (!rcScopeTopics.length) {
        box.innerHTML = '<p class="text-muted" style="margin:6px">Bu ders için kazanımı girilmiş soru yok.</p>';
        return;
      }
      box.innerHTML = rcScopeTopics.map((t, ti) => {
        const tc = { kolay: 0, orta: 0, zor: 0, yok: 0 };
        t.kazanimlar.forEach(k => { for (const d in tc) tc[d] += k.c[d]; });
        const nSel = t.kazanimlar.filter(k => rcState.kaz.has(k.kod)).length;
        return `
        <details class="qb-recipe-topic" data-topic="${ti}" ${nSel ? 'open' : ''}>
          <summary>
            <input type="checkbox" class="rc-topic-cb" data-topic="${ti}" ${nSel === t.kazanimlar.length ? 'checked' : ''} onclick="event.stopPropagation()" onchange="toggleRecipeTopic(${ti}, this.checked)">
            <span class="qb-recipe-topic-name">${escapeHtml(t.name)}</span>
            ${rcCountsHtml(tc)}
          </summary>
          ${t.kazanimlar.map(k => `
            <label class="qb-recipe-kaz" data-search="${escapeHtml((t.name + ' ' + k.kod + ' ' + k.ad).toLocaleLowerCase('tr'))}">
              <input type="checkbox" class="rc-kaz-cb" value="${escapeHtml(k.kod)}" ${rcState.kaz.has(k.kod) ? 'checked' : ''} onchange="toggleRecipeKaz(this)">
              <span><b>${escapeHtml(k.kod)}</b> ${escapeHtml(k.ad)}</span>
              ${rcCountsHtml(k.c)}
            </label>`).join('')}
        </details>`;
      }).join('');
      syncRecipeTopicBoxes();
      filterRecipeScope();
    }

    function syncRecipeTopicBoxes() {
      document.querySelectorAll('.rc-topic-cb').forEach(cb => {
        const t = rcScopeTopics[Number(cb.dataset.topic)];
        const n = t.kazanimlar.filter(k => rcState.kaz.has(k.kod)).length;
        cb.checked = n === t.kazanimlar.length;
        cb.indeterminate = n > 0 && n < t.kazanimlar.length;
      });
      const sum = document.getElementById('rc-scope-summary');
      if (sum) sum.textContent = rcState.kaz.size ? `${rcState.kaz.size} kazanım seçili` : '(hiçbiri seçilmezse dersin tümü)';
    }

    function toggleRecipeKaz(cb) {
      if (cb.checked) rcState.kaz.add(cb.value); else rcState.kaz.delete(cb.value);
      syncRecipeTopicBoxes();
      updateRecipeInfo();
    }

    function toggleRecipeTopic(ti, on) {
      rcScopeTopics[ti].kazanimlar.forEach(k => { if (on) rcState.kaz.add(k.kod); else rcState.kaz.delete(k.kod); });
      document.querySelectorAll(`.qb-recipe-topic[data-topic="${ti}"] .rc-kaz-cb`).forEach(cb => { cb.checked = on; });
      syncRecipeTopicBoxes();
      updateRecipeInfo();
    }

    function clearRecipeScope() {
      rcState.kaz.clear();
      document.querySelectorAll('.rc-kaz-cb').forEach(cb => { cb.checked = false; });
      syncRecipeTopicBoxes();
      updateRecipeInfo();
    }

    function filterRecipeScope() {
      const q = ((document.getElementById('rc-scope-search') || {}).value || '').trim().toLocaleLowerCase('tr');
      document.querySelectorAll('.qb-recipe-topic').forEach(det => {
        let any = false;
        det.querySelectorAll('.qb-recipe-kaz').forEach(row => {
          const vis = !q || row.dataset.search.includes(q);
          row.style.display = vis ? '' : 'none';
          if (vis) any = true;
        });
        det.style.display = any ? '' : 'none';
        if (q && any) det.open = true;
      });
    }

    function setRecipeMix(k, o, z) {
      document.getElementById('rc-cnt-kolay').value = k;
      document.getElementById('rc-cnt-orta').value = o;
      document.getElementById('rc-cnt-zor').value = z;
      updateRecipeInfo();
    }

    function readRecipe() {
      const kaz = [...rcState.kaz];
      const topics = rcScopeTopics.filter(t => t.kazanimlar.every(k => rcState.kaz.has(k.kod))).map(t => t.name);
      return {
        subjectName: rcSubject(),
        topics: kaz.length ? topics : [],
        kazanimlar: kaz,
        counts: { kolay: rcNum('rc-cnt-kolay'), orta: rcNum('rc-cnt-orta'), zor: rcNum('rc-cnt-zor') },
        spread: (document.getElementById('rc-spread') || {}).value || 'zayif',
        fill: (document.getElementById('rc-fill') || {}).checked ? 'komsu' : 'yok',
        skipUsed: !!(document.getElementById('rc-skip-used') || {}).checked,
        includeUnknownGrade: !!(document.getElementById('rc-unknown') || {}).checked,
      };
    }

    function applyRecipe(r) {
      if (!r) return;
      const unk = document.getElementById('rc-unknown');
      if (unk) unk.checked = !!r.includeUnknownGrade;
      const sel = document.getElementById('rc-subject');
      populateAiSubjects();
      if (sel && [...sel.options].some(o => o.value === r.subjectName)) sel.value = r.subjectName;
      rcState.kaz = new Set(r.kazanimlar || []);
      if (!rcState.kaz.size && (r.topics || []).length) {
        // Eski tarif yalnızca konu adı taşıyorsa: o konunun kazanımları
        onRecipeSubjectChange(true);
        rcScopeTopics.filter(t => r.topics.includes(t.name)).forEach(t => t.kazanimlar.forEach(k => rcState.kaz.add(k.kod)));
      }
      onRecipeSubjectChange(true);
      const c = r.counts || {};
      setRecipeMix(c.kolay || 0, c.orta || 0, c.zor || 0);
      const sp = document.getElementById('rc-spread');
      if (sp && r.spread) sp.value = r.spread;
      const fill = document.getElementById('rc-fill');
      if (fill) fill.checked = r.fill !== 'yok';
      const su = document.getElementById('rc-skip-used');
      if (su) su.checked = r.skipUsed !== false;
      updateRecipeInfo();
    }

    // Toplam, kapsamdaki uygunluk ("Zor: 2 istendi, 1 var") ve manuel moddaki kota.
    function updateRecipeInfo() {
      const want = { kolay: rcNum('rc-cnt-kolay'), orta: rcNum('rc-cnt-orta'), zor: rcNum('rc-cnt-zor') };
      const total = want.kolay + want.orta + want.zor;
      const totEl = document.getElementById('rc-total');
      if (totEl) totEl.textContent = String(total);
      const box = document.getElementById('rc-availability');
      if (box) {
        const pool = rcScopePool();
        const have = { kolay: 0, orta: 0, zor: 0, yok: 0 };
        pool.forEach(q => { have[q.difficulty || 'yok']++; });
        if (!rcSubject()) {
          box.innerHTML = '';
        } else {
          const parts = ['kolay', 'orta', 'zor'].map(d => {
            const short = want[d] > have[d];
            return `<span class="qb-recipe-av ${short ? 'is-short' : ''}">${qbDiffBadge(d)} ${want[d]} istendi · ${have[d]} var${short ? ' ⚠️' : ''}</span>`;
          }).join(' ');
          const shortBy = ['kolay', 'orta', 'zor'].reduce((s, d) => s + Math.max(0, want[d] - have[d]), 0);
          const spare = pool.length - total;
          const fill = !!(document.getElementById('rc-fill') || {}).checked;
          let msg = '';
          if (shortBy) {
            msg = (fill && spare >= 0)
              ? `Eksik ${shortBy} soru yakın zorluktan tamamlanacak.`
              : fill ? `Kapsamda toplam ${pool.length} soru var; ${total - pool.length} soru eksik kalacak. Kapsamı genişletin ya da sayıları azaltın.`
                : `${shortBy} soru eksik kalacak. "Yakın zorluktan tamamla"yı açabilir ya da kapsamı genişletebilirsiniz.`;
          }
          box.innerHTML = `<div>Kapsamda ${pool.length} soru${rcState.kaz.size ? ` (${rcState.kaz.size} kazanım)` : ''}:</div><div class="qb-recipe-av-row">${parts}</div>`
            + (msg ? `<div class="qb-recipe-av-msg">${msg}</div>` : '')
            + '<div class="text-muted" style="font-size:11.5px">Bu şubeye daha önce verilen sorular yayından önce ayrıca düşülür.</div>';
        }
      }
      updateRecipeQuota();
      filterQuestionPicker();
    }

    // Manuel mod: seçilen soruların zorluk dağılımı tarife göre ("Kolay 3/4").
    // Kotası dolan zorluktaki seçilmemiş kartlar soluklaşır (seçilebilir kalır).
    function updateRecipeQuota() {
      const el = document.getElementById('qb-quota');
      const mode = (document.getElementById('assignment-mode') || {}).value;
      const want = { kolay: rcNum('rc-cnt-kolay'), orta: rcNum('rc-cnt-orta'), zor: rcNum('rc-cnt-zor') };
      const got = { kolay: 0, orta: 0, zor: 0, yok: 0 };
      assignmentSelection.forEach(v => { const q = qbFind(v); got[(q && q.difficulty) || 'yok']++; });
      if (el) {
        el.innerHTML = mode === 'manual' && (want.kolay + want.orta + want.zor)
          ? ['kolay', 'orta', 'zor'].map(d => `<span class="qb-quota-item ${got[d] >= want[d] ? (got[d] > want[d] ? 'is-over' : 'is-full') : ''}">${QB_DIFF_LABEL[d]} ${got[d]}/${want[d]}</span>`).join('')
          : '';
      }
      const full = {};
      ['kolay', 'orta', 'zor'].forEach(d => { full[d] = mode === 'manual' && got[d] >= want[d]; });
      const sel = new Set(assignmentSelection);
      document.querySelectorAll('#assignment-question-picker .qb-card').forEach(card => {
        card.classList.toggle('qb-quota-full', !!full[card.dataset.diff] && !sel.has(card.dataset.value));
      });
    }

    // ---- Kayıtlı tarifler ----
    async function loadSavedRecipes() {
      try {
        const r = await fetch('/api/teacher/assignment-recipes');
        savedRecipesCache = r.ok ? await r.json() : [];
      } catch (_e) {
        savedRecipesCache = [];
      }
      const sel = document.getElementById('rc-saved');
      if (sel) {
        sel.innerHTML = '<option value="">Kayıtlı tarifler…</option>'
          + savedRecipesCache.map(x => `<option value="${x.id}">${escapeHtml(x.name)}</option>`).join('');
      }
      const del = document.getElementById('rc-saved-del');
      if (del) del.disabled = true;
    }

    function applySavedRecipe() {
      const sel = document.getElementById('rc-saved');
      const del = document.getElementById('rc-saved-del');
      const item = savedRecipesCache.find(x => String(x.id) === sel.value);
      if (del) del.disabled = !item;
      if (item) applyRecipe(item.recipe);
    }

    async function saveCurrentRecipe() {
      const recipe = readRecipe();
      if (!recipe.subjectName) { alert('Önce ders seçin.'); return; }
      if (!(recipe.counts.kolay + recipe.counts.orta + recipe.counts.zor)) { alert('En az bir soru sayısı girin.'); return; }
      const sel = document.getElementById('rc-saved');
      const cur = savedRecipesCache.find(x => String(x.id) === (sel || {}).value);
      const name = prompt('Tarif adı (örn. "6. sınıf kesirler – haftalık"):', cur ? cur.name : '');
      if (!name || !name.trim()) return;
      const r = await fetch('/api/teacher/assignment-recipes', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name.trim(), recipe }),
      });
      const data = await r.json();
      if (!r.ok) { alert(data.error || 'Tarif kaydedilemedi.'); return; }
      await loadSavedRecipes();
      if (sel) sel.value = String(data.id);
      const del = document.getElementById('rc-saved-del');
      if (del) del.disabled = false;
    }

    async function deleteSavedRecipe() {
      const sel = document.getElementById('rc-saved');
      const item = savedRecipesCache.find(x => String(x.id) === (sel || {}).value);
      if (!item || !confirm(`"${item.name}" tarifi silinsin mi?`)) return;
      const r = await fetch(`/api/teacher/assignment-recipes/${item.id}`, { method: 'DELETE' });
      if (!r.ok) { alert('Tarif silinemedi.'); return; }
      await loadSavedRecipes();
    }

    // Yayınlanmış bir ödevin tarifiyle yeni ödev: tarif panele yüklenir.
    function reuseAssignmentRecipe(id) {
      const a = assignmentRecipeById[id];
      if (!a) return;
      const clsSel = document.getElementById('assignment-class');
      if (clsSel && [...clsSel.options].some(o => o.value === a.className)) clsSel.value = a.className;
      const modeSel = document.getElementById('assignment-mode');
      if (modeSel) modeSel.value = a.mode === 'manual' ? 'auto' : a.mode;
      onAssignmentClassChange();
      applyRecipe(a.recipe);
      onAssignmentModeChange();
      const card = document.getElementById('new-assignment-card');
      if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    function renderAssignmentsTable(list) {
      if (!list.length) return '<p class="text-muted">Henüz ödev oluşturmadınız.</p>';
      let html = `<div class="table-wrapper"><table style="width:100%;border-collapse:collapse">
        <tr style="text-align:left;color:var(--text-muted);font-size:13px">
          <th style="padding:8px">Başlık</th><th style="padding:8px">Sınıf</th>
          <th style="padding:8px">Tamamlanma</th><th style="padding:8px">Durum</th><th style="padding:8px"></th>
        </tr>`;
      const modeLabels = { manual: '📝 Manuel', auto: '🎯 Otomatik', smart: '🧠 Akıllı', checklist: '✅ Kontrol listesi' };
      assignmentRecipeById = {};
      list.forEach(a => {
        if (a.recipe) assignmentRecipeById[a.id] = { recipe: a.recipe, className: a.className, mode: a.assignmentType || 'auto' };
        html += `<tr style="border-top:1px solid var(--bg-glass-border);font-size:13px">
          <td style="padding:8px">${escapeHtml(a.title)}<br><span style="color:var(--text-muted);font-size:11px">${modeLabels[a.assignmentType] || '📝 Manuel'}</span></td>
          <td style="padding:8px">${escapeHtml(a.className)}</td>
          <td style="padding:8px">${a.submittedStudents}/${a.totalStudents}${a.assignmentType === 'checklist' ? '<br><span style="color:var(--text-muted);font-size:11px">işaretlendi</span>' : ''}</td>
          <td style="padding:8px">${a.status === 'active' ? '<span style="color:#4ade80">● Aktif</span>' : '<span style="color:#fb7185">● İptal</span>'}</td>
          <td style="padding:8px;text-align:right;white-space:nowrap">
            ${a.assignmentType === 'checklist'
    ? `<button class="btn btn-secondary btn-sm" onclick="viewAssignmentResults(${a.id})">✅ Kontrol et</button>`
    : `<button class="btn btn-secondary btn-sm" onclick="viewAssignmentResults(${a.id})">📊 Sonuçlar</button>
            <button class="btn btn-secondary btn-sm" title="Öğrenci kâğıdı, cevap anahtarı, PDF" onclick="printAssignment(${a.id})">🖨️ Yazdır</button>`}
            ${a.recipe ? `<button class="btn btn-secondary btn-sm" title="Bu ödevin tarifiyle (konu, kazanım, zorluk) yeni ödev hazırla" onclick="reuseAssignmentRecipe(${a.id})">🔁 Aynı tarifle</button>` : ''}
            ${a.status === 'active' ? `<button class="btn btn-secondary btn-sm" onclick="cancelAssignment(${a.id})">🚫 İptal Et</button>` : ''}
          </td>
        </tr>`;
      });
      html += '</table></div>';
      return html;
    }

    // ---- Soru seçici: kartlar, filtreler, AI ile Hazırla ve yayın öncesi önizleme ----
    // assignmentSelection: seçilen soruların SIRALI listesi ("native:ID" | "drive:REF");
    // ödev bu sırayla yayınlanır. assignmentAiReasons: AI'nın her soru için gerekçesi.
    let assignmentSelection = [];
    let assignmentAiReasons = {};
    let assignmentPreviewState = null;
    const QB_DIFF_LABEL = { kolay: 'Kolay', orta: 'Orta', zor: 'Zor' };

    function qbValue(q) {
      return q.value || (q.kaynak === 'drive_havuzu' ? `drive:${q.driveReferansId}` : `native:${q.id}`);
    }
    function qbFind(value) {
      return (approvedQuestionsCache || []).find(q => qbValue(q) === value) || null;
    }
    function qbClassGrade() {
      const cls = (document.getElementById('assignment-class') || {}).value || '';
      const m = /^\s*(\d{1,2})/.exec(cls);
      return m ? m[1] : '';
    }
    function qbDiffBadge(d) {
      return `<span class="qb-diff qb-diff-${d || 'yok'}">${d ? QB_DIFF_LABEL[d] : 'Zorluk ?'}</span>`;
    }
    function qbMedia(q, big) {
      if (q && q.imageUrl) {
        return `<img src="${escapeHtml(q.imageUrl)}" loading="lazy" alt="${escapeHtml(q.displayCode || '')}" class="${big ? 'qb-prev-img' : 'qb-card-img'}" onerror="this.outerHTML='<div class=&quot;qb-noimg&quot;>Görsel yüklenemedi</div>'">`;
      }
      if (q && q.questionText) {
        const t = big ? q.questionText : q.questionText.slice(0, 220) + (q.questionText.length > 220 ? '…' : '');
        return `<div class="${big ? 'qb-prev-text' : 'qb-card-text'}">${escapeHtml(t)}</div>`;
      }
      return '<div class="qb-noimg">Önizleme yok</div>';
    }
    function qbTopicLine(q) {
      const parts = [];
      if (q.kazanimKodu) parts.push(`🎯 ${escapeHtml(q.kazanimKodu)}${q.kazanimAdi ? ' ' + escapeHtml(q.kazanimAdi) : ''}`);
      else if (q.topicName) parts.push(escapeHtml(q.topicName));
      return parts.join(' ');
    }

    async function loadQuestionPicker() {
      const picker = document.getElementById('assignment-question-picker');
      try {
        // Her açılışta taze liste: yeni onaylanan / pasife alınan sorular görünsün.
        approvedQuestionsCache = await fetch('/api/teacher/question-bank/approved').then(r => r.json());
        if (!Array.isArray(approvedQuestionsCache)) throw new Error('liste yok');
        // Bolum 7/9: Drive havuzu yapilandirilmis ama su an erisilemiyorsa
        // ogretmene sessizce eksik bir liste gostermek yerine acikca uyariyoruz.
        let driveWarningHtml = '';
        try {
          const driveStatus = await fetch('/api/admin/soru-havuzu-drive/status').then(r => r.json());
          if (driveStatus.configured && driveStatus.last_error) {
            const yenileBtn = '<button type="button" class="btn btn-secondary btn-sm" style="margin-left:8px" onclick="refreshQuestionPool(this)">↻ Havuzu yenile</button>';
            const dk = driveStatus.age_seconds != null ? Math.max(1, Math.round(driveStatus.age_seconds / 60)) : null;
            const msg = (driveStatus.expired || dk == null)
              ? 'Soru havuzuna şu an ulaşılamıyor; havuz soruları gösterilmiyor, yalnızca yerel sorular listede.'
              : `Soru havuzu ${dk} dakikadır güncellenemiyor; liste eski olabilir (silinen ya da pasif yapılan sorular hâlâ görünebilir).`;
            driveWarningHtml = `<p class="qb-grid-msg" style="color:#B45309">⚠️ ${msg}${yenileBtn}</p>`;
          }
        } catch (_e) {
          // durum kontrolu basarisiz olsa bile secim ekrani calismaya devam etmeli
        }

        if (!approvedQuestionsCache.length) {
          picker.innerHTML = driveWarningHtml + '<p class="qb-grid-msg text-muted">Henüz onaylanmış soru yok - önce yönetici soru bankasından soru onaylamalı.</p>';
          return;
        }
        const subjFilter = document.getElementById('qb-filter-subject');
        if (subjFilter) {
          const subs = [...new Set(approvedQuestionsCache.map(q => q.subjectName).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'tr'));
          subjFilter.innerHTML = '<option value="">Tüm Dersler</option>' + subs.map(s => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join('');
        }
        const gradeFilter = document.getElementById('qb-filter-grade');
        if (gradeFilter) {
          const grades = [...new Set(approvedQuestionsCache.map(q => q.gradeLevel).filter(Boolean).map(String))]
            .sort((a, b) => a.localeCompare(b, 'tr', { numeric: true }));
          gradeFilter.innerHTML = '<option value="">Tüm Sınıflar</option>' + grades.map(g => `<option value="${escapeHtml(g)}">${escapeHtml(g)}. sınıf</option>`).join('');
        }
        const known = new Set(approvedQuestionsCache.map(qbValue));
        assignmentSelection = assignmentSelection.filter(v => known.has(v));

        picker.innerHTML = driveWarningHtml + approvedQuestionsCache.map(q => {
          const value = qbValue(q);
          const searchBlob = `${q.displayCode || ''} ${q.subjectName || ''} ${q.topicName || ''} ${q.kazanimKodu || ''} ${q.kazanimAdi || ''} ${q.questionText || ''}`.toLocaleLowerCase('tr');
          const src = q.kaynak === 'drive_havuzu' ? '<span class="qb-tag" title="Soru Merkezi havuzu">☁️ Havuz</span>' : '';
          return `
          <div class="qb-card" data-value="${escapeHtml(value)}" data-subj="${escapeHtml(q.subjectName || '')}" data-grade="${escapeHtml(String(q.gradeLevel || ''))}" data-diff="${escapeHtml(q.difficulty || 'yok')}" data-kaz="${escapeHtml(q.kazanimKodu || '')}" data-q="${escapeHtml(searchBlob)}">
            <div class="qb-card-media" onclick="openQuestionPreview(this.closest('.qb-card').dataset.value)" title="Büyüt">${qbMedia(q, false)}</div>
            <label class="qb-card-body">
              <span class="qb-card-head">
                <input type="checkbox" value="${escapeHtml(value)}" class="assignment-question-checkbox" onchange="toggleAssignmentQuestion(this)">
                <b>${escapeHtml(q.displayCode || '-')}</b>
              </span>
              <span class="qb-card-tags">
                ${qbDiffBadge(q.difficulty)}
                <span class="qb-tag">${escapeHtml(q.subjectName || '-')}</span>
                <span class="qb-tag">${q.gradeLevel ? escapeHtml(String(q.gradeLevel)) + '. sınıf' : 'Sınıf ?'}</span>
                ${src}
              </span>
              <span class="qb-card-topic">${qbTopicLine(q)}</span>
            </label>
          </div>`;
        }).join('') + '<p id="qb-empty" class="qb-grid-msg text-muted" style="display:none"></p>';
        syncAssignmentCheckboxes();
        onAssignmentClassChange();
      } catch (e) {
        picker.innerHTML = '<p class="qb-grid-msg text-muted">❌ Sorular yüklenemedi.</p>';
      }
    }

    // Havuz önbelleğini sunucuda temizleyip yeniden okutur, sonra listeyi tazeler.
    async function refreshQuestionPool(btn) {
      if (btn) { btn.disabled = true; btn.textContent = 'Yenileniyor…'; }
      try {
        const r = await fetch('/api/admin/soru-havuzu-drive/refresh', { method: 'POST' }).then(x => x.json());
        if (!r.ok) alert('Soru havuzu hâlâ okunamıyor: ' + (r.last_error || 'bilinmeyen hata'));
      } catch (e) {
        alert('Soru havuzu yenilenemedi.');
      }
      await loadQuestionPicker();
    }

    // Şube seçilince ("7/A" -> 7) liste YALNIZCA o sınıf düzeyine süzülür. Havuzda
    // o düzeyde soru yoksa filtre "Tüm Sınıflar"a kaçmaz; boş liste ve açıklama görünür.
    function onAssignmentClassChange() {
      const g = qbClassGrade();
      const gradeSel = document.getElementById('qb-filter-grade');
      if (gradeSel) {
        if (g && ![...gradeSel.options].some(o => o.value === g)) {
          gradeSel.insertAdjacentHTML('beforeend', `<option value="${escapeHtml(g)}">${escapeHtml(g)}. sınıf (soru yok)</option>`);
        }
        gradeSel.value = g;
      }
      filterQuestionPicker();
      populateAiSubjects();
    }

    function syncAssignmentCheckboxes() {
      const sel = new Set(assignmentSelection);
      document.querySelectorAll('.assignment-question-checkbox').forEach(el => {
        el.checked = sel.has(el.value);
        const card = el.closest('.qb-card');
        if (card) card.classList.toggle('is-selected', el.checked);
      });
      updateSelectedQuestionCount();
    }

    function toggleAssignmentQuestion(cb) {
      if (cb.checked) {
        if (!assignmentSelection.includes(cb.value)) assignmentSelection.push(cb.value);
      } else {
        assignmentSelection = assignmentSelection.filter(v => v !== cb.value);
      }
      const card = cb.closest('.qb-card');
      if (card) card.classList.toggle('is-selected', cb.checked);
      updateSelectedQuestionCount();
    }

    function setAssignmentSelection(values) {
      assignmentSelection = [...new Set(values)];
      syncAssignmentCheckboxes();
      filterQuestionPicker();
    }

    function clearAssignmentSelection() {
      assignmentAiReasons = {};
      setAssignmentSelection([]);
      const note = document.getElementById('assignment-ai-note');
      if (note) note.textContent = '';
    }

    function updateSelectedQuestionCount() {
      const cntEl = document.getElementById('qb-selected-count');
      if (cntEl) cntEl.textContent = String(assignmentSelection.length);
      updateRecipeQuota();
    }

    function filterQuestionPicker() {
      const subj = ((document.getElementById('qb-filter-subject') || {}).value || '').trim();
      const grade = ((document.getElementById('qb-filter-grade') || {}).value || '').trim();
      const diff = ((document.getElementById('qb-filter-diff') || {}).value || '').trim();
      const unknownToo = !!(document.getElementById('qb-filter-unknown') || {}).checked;
      const onlySel = !!(document.getElementById('qb-filter-selected') || {}).checked;
      const q = ((document.getElementById('qb-filter-search') || {}).value || '').trim().toLocaleLowerCase('tr');
      const sel = new Set(assignmentSelection);
      // Tarife göre süz: tarifin dersi + seçilen kazanımlar (seçilen sorular her zaman görünür).
      const useRecipe = !!(document.getElementById('qb-filter-recipe') || {}).checked && rcSubject();
      const rSubj = rcSubject();
      let total = 0;
      let shown = 0;
      document.querySelectorAll('#assignment-question-picker .qb-card').forEach(row => {
        total++;
        const okSubj = !subj || row.dataset.subj === subj;
        const okGrade = !grade || row.dataset.grade === grade || (!row.dataset.grade && unknownToo);
        const okDiff = !diff || row.dataset.diff === diff;
        const okQ = !q || (row.dataset.q || '').includes(q);
        const okSel = !onlySel || sel.has(row.dataset.value);
        const okRecipe = !useRecipe || sel.has(row.dataset.value)
          || (row.dataset.subj === rSubj && (!rcState.kaz.size || rcState.kaz.has(row.dataset.kaz)));
        const vis = okSubj && okGrade && okDiff && okQ && okSel && okRecipe;
        row.style.display = vis ? '' : 'none';
        if (vis) shown++;
      });
      const cnt = document.getElementById('qb-visible-count');
      if (cnt) cnt.textContent = total ? `${shown} / ${total} soru gösteriliyor` : '';
      updateRecipeQuota();
      const empty = document.getElementById('qb-empty');
      if (empty) {
        empty.style.display = total && !shown ? '' : 'none';
        empty.textContent = grade && !approvedQuestionsCache.some(x => String(x.gradeLevel || '') === grade)
          ? `Havuzda ${grade}. sınıf düzeyinde onaylı soru yok. Sınıf filtresini değiştirebilir ya da "Sınıfı belirsizleri de göster"i açabilirsiniz.`
          : 'Bu filtrelere uyan soru yok.';
      }
    }

    function openQuestionPreview(value) {
      const q = qbFind(value);
      if (!q) return;
      const selected = assignmentSelection.includes(value);
      document.getElementById('list-modal-title').textContent = q.displayCode || 'Soru';
      document.getElementById('list-modal-body').innerHTML = `
        <div class="qb-prev-meta">${qbDiffBadge(q.difficulty)}
          <span class="qb-tag">${escapeHtml(q.subjectName || '-')}</span>
          <span class="qb-tag">${q.gradeLevel ? escapeHtml(String(q.gradeLevel)) + '. sınıf' : 'Sınıf ?'}</span>
        </div>
        ${q.topicName ? `<p style="font-size:13px;margin:6px 0 0"><b>Konu:</b> ${escapeHtml(q.topicName)}</p>` : ''}
        ${q.kazanimKodu ? `<p style="font-size:13px;margin:4px 0 0"><b>Kazanım:</b> ${escapeHtml(q.kazanimKodu)} ${escapeHtml(q.kazanimAdi || '')}</p>` : ''}
        <div class="qb-prev-box">${qbMedia(q, true)}</div>
        <div style="display:flex;justify-content:flex-end;margin-top:12px">
          <button type="button" class="btn ${selected ? 'btn-secondary' : 'btn-primary'} btn-sm" onclick="toggleQuestionFromPreview('${escapeHtml(value)}')">${selected ? 'Seçimden çıkar' : '✓ Ödeve ekle'}</button>
        </div>`;
      document.getElementById('list-modal-overlay').classList.add('active');
    }

    function toggleQuestionFromPreview(value) {
      if (assignmentSelection.includes(value)) assignmentSelection = assignmentSelection.filter(v => v !== value);
      else assignmentSelection.push(value);
      syncAssignmentCheckboxes();
      closeListModal();
    }

    // ---- Tarife göre otomatik doldur (manuel mod, gerekçeli) ----
    async function runAiAssignment(btn) {
      const status = document.getElementById('ai-status');
      const className = document.getElementById('assignment-class').value;
      const recipe = readRecipe();
      if (!className) { status.textContent = '❌ Önce şube seçin.'; return; }
      if (!recipe.subjectName) { status.textContent = '❌ Ders seçin.'; return; }
      if (!(recipe.counts.kolay + recipe.counts.orta + recipe.counts.zor)) { status.textContent = '❌ En az bir soru sayısı girin.'; return; }
      if (assignmentSelection.length && !confirm(`Şu an ${assignmentSelection.length} soru seçili. Otomatik seçim bunların yerine geçsin mi?`)) return;
      status.textContent = 'Sorular seçiliyor…';
      if (btn) btn.disabled = true;
      try {
        const res = await fetch('/api/teacher/ai/generate-assignment', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ className, recipe }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || 'Seçim yapılamadı.');
        if (!data.selected.length) throw new Error('Bu tarife uyan soru bulunamadı. Kapsamı genişletin ya da sayıları değiştirin.');
        assignmentAiReasons = {};
        data.selected.forEach(s => { assignmentAiReasons[s.value] = s.reason; });
        setAssignmentSelection(data.selected.map(s => s.value));
        status.textContent = '';
        document.getElementById('assignment-ai-note').textContent = '🤖 ' + data.note;
        const titleInp = document.getElementById('assignment-title');
        if (titleInp && !titleInp.value.trim()) titleInp.value = `${recipe.subjectName} Ödevi`;
        await openAssignmentPreview({ note: data.note, missing: data.missing });
      } catch (err) {
        status.textContent = '❌ ' + err.message;
      } finally {
        if (btn) btn.disabled = false;
      }
    }

    // ---- Yayın öncesi önizleme ----
    function readAssignmentForm() {
      const mode = document.getElementById('assignment-mode').value;
      const base = {
        className: document.getElementById('assignment-class').value,
        title: document.getElementById('assignment-title').value.trim(),
        description: document.getElementById('assignment-description').value.trim(),
        dueDate: document.getElementById('assignment-due').value,
        mode,
      };
      const recipe = readRecipe();
      // Tarif ödevle saklanır; otomatik/akıllı modda seçimi de o yapar.
      if (recipe.subjectName && (recipe.counts.kolay + recipe.counts.orta + recipe.counts.zor)) base.recipe = recipe;
      return base;
    }

    // aiReport: "Tarife göre otomatik doldur"dan gelen {note, missing} (manuel modda).
    async function openAssignmentPreview(aiReport) {
      const statusEl = document.getElementById('assignment-create-status');
      const form = readAssignmentForm();
      if (form.mode === 'checklist') { await publishChecklistAssignment(); return; }
      if (!form.className) { statusEl.textContent = '❌ Şube seçin.'; return; }
      if (form.mode === 'manual') {
        if (!assignmentSelection.length) { statusEl.textContent = '❌ En az bir soru seçin (ya da "Tarife göre otomatik doldur"u kullanın).'; return; }
        const rep = (aiReport && aiReport.note) ? { note: aiReport.note, missing: aiReport.missing || {} } : null;
        assignmentPreviewState = { form, shared: [...assignmentSelection], students: null, report: rep };
      } else {
        if (!form.recipe) { statusEl.textContent = '❌ Tarifte ders ve en az bir soru sayısı olmalı.'; return; }
        statusEl.textContent = 'Sorular hazırlanıyor…';
        try {
          const res = await fetch('/api/teacher/assignments/preview', {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(form),
          });
          const data = await res.json();
          if (!res.ok) throw new Error(data.error || 'Önizleme alınamadı.');
          const rr = data.recipeReport;
          assignmentAiReasons = {};
          const studentMissing = {};
          if (rr && rr.shared) rr.shared.selected.forEach(s => { assignmentAiReasons[s.value] = s.reason; });
          if (rr && rr.students) rr.students.forEach(s => { studentMissing[s.id] = s.missing; });
          assignmentPreviewState = {
            form, shared: data.shared, students: data.students, studentMissing,
            report: rr ? { note: rr.note, missing: (rr.shared && rr.shared.missing) || {} } : null,
          };
        } catch (err) {
          statusEl.textContent = '❌ ' + err.message;
          return;
        }
      }
      statusEl.textContent = '';
      renderAssignmentPreview();
    }

    function ensureAssignmentPreviewModal() {
      let ov = document.getElementById('assign-preview-overlay');
      if (ov) return ov;
      document.body.insertAdjacentHTML('beforeend', `
        <div class="modal-overlay" id="assign-preview-overlay">
          <div class="modal qb-preview-modal">
            <div class="modal-header">
              <h2 id="assign-preview-title">Ödev Önizleme</h2>
              <button type="button" class="modal-close" onclick="closeAssignmentPreview()">✕</button>
            </div>
            <div class="modal-body" id="assign-preview-body"></div>
            <div class="qb-preview-footer">
              <input type="text" id="assign-preview-name" class="form-control" placeholder="Ödev başlığı" oninput="document.getElementById('assignment-title').value=this.value">
              <span id="assign-preview-status" class="text-muted" style="font-size:12.5px"></span>
              <button type="button" class="btn btn-secondary" onclick="closeAssignmentPreview()">← Düzenlemeye dön</button>
              <button type="button" class="btn btn-secondary" title="Yayınlar ve kâğıt çıktısı / PDF sayfasını yeni sekmede açar" onclick="publishPreviewedAssignment(this, true)">🖨️ Yayınla ve Yazdır</button>
              <button type="button" class="btn btn-primary" id="assign-preview-publish" onclick="publishPreviewedAssignment(this)">✅ Onayla &amp; Yayınla</button>
            </div>
          </div>
        </div>`);
      ov = document.getElementById('assign-preview-overlay');
      ov.addEventListener('click', e => { if (e.target === ov) closeAssignmentPreview(); });
      return ov;
    }

    function closeAssignmentPreview() {
      const ov = document.getElementById('assign-preview-overlay');
      if (ov) ov.classList.remove('active');
    }

    function qbSummaryHtml(values) {
      const c = { kolay: 0, orta: 0, zor: 0, yok: 0 };
      const topics = {};
      values.forEach(v => {
        const q = qbFind(v) || {};
        c[q.difficulty || 'yok']++;
        const k = q.kazanimKodu || q.topicName || 'Konu belirtilmemiş';
        topics[k] = (topics[k] || 0) + 1;
      });
      const topicHtml = Object.entries(topics).sort((a, b) => b[1] - a[1])
        .map(([k, n]) => `<span class="qb-tag">${escapeHtml(k)} · ${n}</span>`).join(' ');
      return `
        <div class="qb-summary">
          <div class="qb-summary-row"><b>${values.length} soru</b>
            ${qbDiffBadge('kolay')} ${c.kolay} ${qbDiffBadge('orta')} ${c.orta} ${qbDiffBadge('zor')} ${c.zor}${c.yok ? ` ${qbDiffBadge(null)} ${c.yok}` : ''}
          </div>
          <div class="qb-summary-row qb-summary-topics">${topicHtml}</div>
        </div>`;
    }

    function renderAssignmentPreview() {
      const st = assignmentPreviewState;
      if (!st) return;
      ensureAssignmentPreviewModal();
      const modeName = { manual: 'Manuel', auto: 'Otomatik', smart: 'Akıllı (kişiye özel)' }[st.form.mode];
      document.getElementById('assign-preview-title').textContent = `Ödev Önizleme · ${st.form.className} · ${modeName}`;
      document.getElementById('assign-preview-name').value = st.form.title || '';
      document.getElementById('assign-preview-status').textContent = '';
      const body = document.getElementById('assign-preview-body');
      const rep = st.report;
      const missTxt = m => Object.entries(m || {}).map(([d, n]) => `${n} ${QB_DIFF_LABEL[d] || d}`).join(', ');
      const reportHtml = rep ? `
        <div class="qb-recipe-report ${Object.keys(rep.missing || {}).length ? 'is-short' : ''}">
          🧾 ${escapeHtml(rep.note || '')}
          ${Object.keys(rep.missing || {}).length ? `<div><b>⚠️ Tarif tam karşılanamadı:</b> ${escapeHtml(missTxt(rep.missing))} eksik. Kapsamı genişletip yeniden önizleyebilir ya da böyle yayınlayabilirsiniz.</div>` : ''}
        </div>` : '';
      if (st.shared) {
        body.innerHTML = reportHtml + qbSummaryHtml(st.shared) + (st.shared.length ? st.shared.map((v, i) => {
          const q = qbFind(v) || { displayCode: v };
          const reason = assignmentAiReasons[v];
          return `
          <div class="qb-prev-item">
            <div class="qb-prev-item-head">
              <span class="qb-prev-no">${i + 1}</span>
              <b>${escapeHtml(q.displayCode || v)}</b> ${qbDiffBadge(q.difficulty)}
              <span class="qb-card-topic">${qbTopicLine(q)}</span>
              <span class="qb-prev-actions">
                <button type="button" class="btn btn-secondary btn-sm" title="Yukarı" ${i === 0 ? 'disabled' : ''} onclick="movePreviewQuestion(${i},-1)">↑</button>
                <button type="button" class="btn btn-secondary btn-sm" title="Aşağı" ${i === st.shared.length - 1 ? 'disabled' : ''} onclick="movePreviewQuestion(${i},1)">↓</button>
                <button type="button" class="btn btn-secondary btn-sm" title="Aynı ders ve zorlukta başka bir soru getir" onclick="replacePreviewQuestion(${i})">↻ Değiştir</button>
                <button type="button" class="btn btn-secondary btn-sm" style="color:#B91C1C" title="Ödevden çıkar" onclick="removePreviewQuestion(${i})">✕</button>
              </span>
            </div>
            ${reason ? `<div class="qb-prev-reason">🤖 ${escapeHtml(reason)}</div>` : ''}
            <div class="qb-prev-box">${qbMedia(q, true)}</div>
          </div>`;
        }).join('') : '<p class="text-muted">Önizlemede soru kalmadı.</p>');
      } else {
        const all = st.students.flatMap(s => s.values);
        body.innerHTML = reportHtml + `<p class="text-muted" style="font-size:13px">Her öğrenciye kendi zayıf kazanımına göre farklı sorular gider. Aşağıdaki setler aynen yayınlanır.</p>`
          + qbSummaryHtml(all)
          + st.students.map(s => {
            const miss = missTxt((st.studentMissing || {})[s.id]);
            return `
            <details class="qb-student-set">
              <summary><b>${escapeHtml(s.name)}</b> · ${s.values.length} soru${miss ? ` <span class="qb-recipe-miss">⚠️ ${escapeHtml(miss)} eksik</span>` : ''}</summary>
              <div class="qb-student-grid">
                ${s.values.map(v => {
                  const q = qbFind(v) || { displayCode: v };
                  return `<div class="qb-mini" onclick="openQuestionPreview('${escapeHtml(v)}')">${qbMedia(q, false)}<span><b>${escapeHtml(q.displayCode || v)}</b> ${qbDiffBadge(q.difficulty)}</span></div>`;
                }).join('')}
              </div>
            </details>`;
          }).join('');
      }
      document.getElementById('assign-preview-overlay').classList.add('active');
    }

    function syncPreviewToSelection() {
      const st = assignmentPreviewState;
      if (st && st.form.mode === 'manual') setAssignmentSelection(st.shared);
    }

    function movePreviewQuestion(i, d) {
      const arr = assignmentPreviewState.shared;
      const j = i + d;
      if (j < 0 || j >= arr.length) return;
      [arr[i], arr[j]] = [arr[j], arr[i]];
      syncPreviewToSelection();
      renderAssignmentPreview();
    }

    function removePreviewQuestion(i) {
      assignmentPreviewState.shared.splice(i, 1);
      syncPreviewToSelection();
      renderAssignmentPreview();
    }

    // Aynı ders + aynı zorluk + şubenin sınıf düzeyinden, ödevde olmayan bir soru;
    // önce aynı kazanım, sonra aynı konu tercih edilir.
    function replacePreviewQuestion(i) {
      const arr = assignmentPreviewState.shared;
      const cur = qbFind(arr[i]);
      if (!cur) { alert('Bu sorunun bilgisi bulunamadı.'); return; }
      const g = qbClassGrade();
      const inSet = new Set(arr);
      const cands = (approvedQuestionsCache || []).filter(q =>
        !inSet.has(qbValue(q)) && q.subjectName === cur.subjectName && (q.difficulty || null) === (cur.difficulty || null)
        && (!g || String(q.gradeLevel || '') === g || (!q.gradeLevel && !cur.gradeLevel)));
      if (!cands.length) { alert('Aynı ders ve zorlukta başka uygun soru kalmadı.'); return; }
      const rank = q => (cur.kazanimKodu && q.kazanimKodu === cur.kazanimKodu) ? 0 : (cur.topicName && q.topicName === cur.topicName) ? 1 : 2;
      const best = Math.min(...cands.map(rank));
      const pool = cands.filter(q => rank(q) === best);
      const pick = pool[Math.floor(Math.random() * pool.length)];
      const nv = qbValue(pick);
      delete assignmentAiReasons[arr[i]];
      assignmentAiReasons[nv] = best === 0 ? 'Değiştirildi: aynı kazanım ve zorluk' : best === 1 ? 'Değiştirildi: aynı konu ve zorluk' : 'Değiştirildi: aynı ders ve zorluk';
      arr[i] = nv;
      syncPreviewToSelection();
      renderAssignmentPreview();
    }

    // andPrint: yayından sonra yazdırma sayfası yeni sekmede açılır. Sekme tıklama
    // anında açılır (açılır pencere engelleyicisi beklemeden sonraki açılışı keser).
    async function publishPreviewedAssignment(btn, andPrint) {
      const st = assignmentPreviewState;
      const statusEl = document.getElementById('assign-preview-status');
      const title = document.getElementById('assign-preview-name').value.trim();
      if (!title) { statusEl.textContent = '❌ Başlık girin.'; document.getElementById('assign-preview-name').focus(); return; }
      const payload = { ...readAssignmentForm(), mode: st.form.mode, className: st.form.className, title };
      if (st.shared) {
        if (!st.shared.length) { statusEl.textContent = '❌ Ödevde soru kalmadı.'; return; }
        payload.questionValues = st.shared;
        if (payload.mode === 'auto') payload.questionCount = st.shared.length;
      } else {
        payload.smartSets = Object.fromEntries(st.students.map(s => [String(s.id), s.values]));
      }
      const printWin = andPrint ? window.open('', '_blank') : null;
      if (btn) btn.disabled = true;
      statusEl.textContent = 'Yayınlanıyor…';
      try {
        const res = await fetch('/api/teacher/assignments', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || 'Ödev oluşturulamadı.');
        if (printWin) printWin.location.href = `/odev-yazdir.html?id=${data.id}&yazdir=1`;
        else if (andPrint) window.location.href = `/odev-yazdir.html?id=${data.id}`;
        closeAssignmentPreview();
        assignmentPreviewState = null;
        assignmentSelection = [];
        assignmentAiReasons = {};
        await renderAssignmentsPage();
      } catch (err) {
        if (printWin) printWin.close();
        statusEl.textContent = '❌ ' + err.message;
      } finally {
        if (btn) btn.disabled = false;
      }
    }

    function printAssignment(id) {
      window.open(`/odev-yazdir.html?id=${id}`, '_blank');
    }

    async function cancelAssignment(id) {
      if (!confirm('Bu ödevi iptal etmek istediğinize emin misiniz? Öğrenciler artık göremeyecek.')) return;
      const res = await fetch(`/api/teacher/assignments/${id}/cancel`, { method: 'POST' });
      const data = await res.json();
      if (!res.ok) { alert(data.error || 'İptal edilemedi.'); return; }
      await renderAssignmentsPage();
    }

    // ---- Ödev sonuçları: özet, kazanım × zorluk tablosu, kâğıttan cevap girişi, telafi ----
    // resultsState: {id, data (results), print (yazdırma verisi: doğru cevap/kazanım/zorluk)}
    let resultsState = null;

    function arValue(a) {
      return a.kaynak === 'drive_havuzu' ? `drive:${a.driveReferansId}` : `native:${a.questionBankId}`;
    }

    async function viewAssignmentResults(id) {
      const card = document.getElementById('assignment-results-card');
      card.innerHTML = `<div class="card mt-2"><p class="text-muted">Yükleniyor...</p></div>`;
      card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      const [res, pres] = await Promise.all([
        fetch(`/api/teacher/assignments/${id}/results`),
        fetch(`/api/teacher/assignments/${id}/print`),
      ]);
      const data = await res.json();
      if (!res.ok) { card.innerHTML = `<div class="card mt-2"><p class="text-muted">❌ ${escapeHtml(data.error || '')}</p></div>`; return; }
      if (data.assignment && data.assignment.type === 'checklist' && window.OdevKontrol) {
        resultsState = null;
        OdevKontrol.render(card, data, id);
        return;
      }
      const print = pres.ok ? await pres.json() : null;
      const qinfo = {};
      if (print) (print.shared || []).concat(...(print.students || []).map(s => s.questions)).forEach(q => { qinfo[q.value] = q; });
      resultsState = { id, data, qinfo, entryOpen: resultsState && resultsState.id === id && resultsState.entryOpen };
      renderAssignmentResults();
    }

    function renderAssignmentResults() {
      const { id, data } = resultsState;
      const card = document.getElementById('assignment-results-card');
      const st = data.students;
      const done = st.filter(s => s.submitted);
      const answered = done.reduce((n, s) => n + s.answers.filter(a => a.answer).length, 0);
      const correct = done.reduce((n, s) => n + s.correctCount, 0);
      const avg = answered ? Math.round(100 * correct / answered) : null;
      const rows = st.map(s => {
        const n = s.answers.filter(a => a.answer).length;
        const pct = n ? Math.round(100 * s.correctCount / n) : null;
        return `
        <tr>
          <td>${escapeHtml(s.firstName + ' ' + s.lastName)}</td>
          <td>${s.submitted ? `${s.correctCount}/${s.totalQuestions} doğru${n < s.totalQuestions ? ` <span class="text-muted">(${s.totalQuestions - n} boş)</span>` : ''}` : '<span class="text-muted">Yapılmadı</span>'}</td>
          <td>${pct == null ? '' : `<span class="ar-pct ${arTone(pct)}">%${pct}</span>`}</td>
        </tr>`;
      }).join('');
      card.innerHTML = `
        <div class="card mt-2" id="ar-card">
          <div class="card-header ar-head">
            <h3 class="card-title"><span class="card-icon">📊</span> "${escapeHtml(data.assignment.title)}" Sonuçları</h3>
            <div class="ar-actions">
              <button type="button" class="btn ${resultsState.entryOpen ? 'btn-secondary' : 'btn-primary'} btn-sm" onclick="toggleAnswerEntry()">✍️ ${resultsState.entryOpen ? 'Cevap girişini kapat' : 'Kâğıttan cevap gir'}</button>
              <button type="button" class="btn btn-secondary btn-sm" onclick="makeRemedialAssignment()" title="Sınıfın %70 altında kaldığı kazanımlardan, aynı zorluk dağılımıyla yeni ödev">🔁 Telafi ödevi</button>
              <button type="button" class="btn btn-secondary btn-sm" onclick="printAssignment(${id})">🖨️ Yazdır</button>
            </div>
          </div>
          <div class="ar-summary">
            <span><b>${done.length}/${st.length}</b> öğrenci yaptı</span>
            ${avg == null ? '' : `<span>Sınıf başarısı <b class="ar-pct ${arTone(avg)}">%${avg}</b> <span class="text-muted">(${correct}/${answered} cevap doğru)</span></span>`}
          </div>
          <div id="ar-entry">${resultsState.entryOpen ? answerEntryHtml() : ''}</div>
          ${kazanimMatrixHtml()}
          <div class="table-wrapper"><table class="ar-table">
            <tr><th>Öğrenci</th><th>Sonuç</th><th>Başarı</th></tr>
            ${rows}
          </table></div>
        </div>`;
      if (resultsState.entryOpen) focusFirstEmptyCell();
    }

    function arTone(pct) {
      return pct >= 70 ? 'is-good' : pct >= 50 ? 'is-mid' : 'is-low';
    }

    // Kazanım × zorluk: hangi kazanımda hangi zorlukta zorlanıldı (yalnız cevaplanan sorular).
    function kazanimMatrixHtml() {
      const { data, qinfo } = resultsState;
      const cells = {};  // kod -> {ad, kolay:{n,d}, orta, zor, yok, top}
      data.students.forEach(s => s.answers.forEach(a => {
        if (!a.answer) return;
        const q = qinfo[arValue(a)] || {};
        const kod = q.kazanimKodu || q.topicName || 'Kazanımı belirtilmemiş';
        const row = cells[kod] || (cells[kod] = { ad: q.kazanimAdi || '', kolay: { n: 0, d: 0 }, orta: { n: 0, d: 0 }, zor: { n: 0, d: 0 }, yok: { n: 0, d: 0 }, top: { n: 0, d: 0 } });
        const d = q.difficulty || 'yok';
        row[d].n++; row.top.n++;
        if (a.isCorrect) { row[d].d++; row.top.d++; }
      }));
      const kods = Object.keys(cells);
      if (!kods.length) return '<p class="text-muted ar-note">Henüz cevap yok. Kâğıtta çözüldüyse "Kâğıttan cevap gir" ile cevapları girebilirsiniz.</p>';
      kods.sort((x, y) => (cells[x].top.d / cells[x].top.n) - (cells[y].top.d / cells[y].top.n));
      const hasYok = kods.some(k => cells[k].yok.n);
      const cell = c => {
        if (!c.n) return '<td class="ar-cell is-empty">–</td>';
        const p = Math.round(100 * c.d / c.n);
        return `<td class="ar-cell ${arTone(p)}" title="${c.d}/${c.n} doğru">%${p}<small> ${c.d}/${c.n}</small></td>`;
      };
      return `
        <div class="ar-matrix-wrap">
          <div class="ar-matrix-title">Kazanım × zorluk başarısı <span class="text-muted">(en zayıf üstte)</span></div>
          <div class="table-wrapper"><table class="ar-matrix">
            <tr><th>Kazanım</th><th>Kolay</th><th>Orta</th><th>Zor</th>${hasYok ? '<th>?</th>' : ''}<th>Toplam</th></tr>
            ${kods.map(k => {
              const r = cells[k];
              return `<tr><td class="ar-kaz"><b>${escapeHtml(k)}</b>${r.ad ? `<span>${escapeHtml(r.ad)}</span>` : ''}</td>
                ${cell(r.kolay)}${cell(r.orta)}${cell(r.zor)}${hasYok ? cell(r.yok) : ''}${cell(r.top)}</tr>`;
            }).join('')}
          </table></div>
        </div>`;
    }

    // ---- Kâğıttan hızlı cevap girişi ----
    // Hücreye A-E (ya da 1-5) yazınca bir sonraki hücreye geçer; Backspace/Delete
    // siler, oklar gezdirir. Yalnızca değişen hücreler kaydedilir.
    function toggleAnswerEntry() {
      resultsState.entryOpen = !resultsState.entryOpen;
      renderAssignmentResults();
    }

    function answerEntryHtml() {
      const { data, qinfo } = resultsState;
      const maxQ = Math.max(0, ...data.students.map(s => s.answers.length));
      const shared = data.students.length && data.students.every(s => s.answers.length === maxQ
        && s.answers.every((a, i) => arValue(a) === arValue(data.students[0].answers[i])));
      const keyRow = shared
        ? `<tr class="ar-key-row"><th>Cevap anahtarı</th>${data.students[0].answers.map(a => `<th>${escapeHtml((qinfo[arValue(a)] || {}).correct || '?')}</th>`).join('')}</tr>` : '';
      const rows = data.students.map((s, si) => `
        <tr>
          <th class="ar-entry-name">${escapeHtml(s.firstName + ' ' + s.lastName)}</th>
          ${Array.from({ length: maxQ }, (_, qi) => {
            const a = s.answers[qi];
            if (!a) return '<td class="ar-entry-na"></td>';
            const val = (a.answer || '').trim();
            const tone = a.answer ? (a.isCorrect ? 'is-ok' : 'is-bad') : '';
            const corr = (qinfo[arValue(a)] || {}).correct || '';
            return `<td><input class="ar-in ${tone}" maxlength="2" autocomplete="off" autocapitalize="characters" value="${escapeHtml(val)}" data-s="${si}" data-q="${qi}" data-orig="${escapeHtml(val)}"
              title="${escapeHtml((a.displayCode || '') + (shared ? '' : ' · doğru: ' + corr))}" onkeydown="answerCellKey(event)" oninput="answerCellTyped(this)" onfocus="this.select()"></td>`;
          }).join('')}
        </tr>`).join('');
      return `
        <div class="ar-entry">
          <div class="ar-entry-help">
            Kâğıtlardaki cevapları yazın: <b>A–E</b> (ya da 1–5). Yazınca sonraki soruya geçer; <b>Backspace</b> siler, oklar gezdirir.
            Boş bırakılan soru "boş" sayılır. Öğrencinin ekrandan verdiği cevaplar da burada görünür ve düzeltilebilir.
          </div>
          <div class="table-wrapper ar-entry-scroll"><table class="ar-entry-table">
            <tr><th></th>${Array.from({ length: maxQ }, (_, i) => `<th>${i + 1}</th>`).join('')}</tr>
            ${keyRow}
            ${rows}
          </table></div>
          <div class="ar-entry-foot">
            <span id="ar-entry-status" class="text-muted"></span>
            <button type="button" class="btn btn-primary btn-sm" onclick="saveAnswerEntry(this)">💾 Cevapları kaydet</button>
          </div>
        </div>`;
    }

    function answerCells() {
      return [...document.querySelectorAll('#ar-entry .ar-in')];
    }

    function focusFirstEmptyCell() {
      const c = answerCells().find(x => !x.value);
      if (c) c.focus({ preventScroll: true });
    }

    function moveAnswerFocus(el, dRow, dCol) {
      const s = Number(el.dataset.s) + dRow;
      const q = Number(el.dataset.q) + dCol;
      let next = document.querySelector(`#ar-entry .ar-in[data-s="${s}"][data-q="${q}"]`);
      if (!next && dCol > 0 && dRow === 0) {
        // satır sonu: bir alttaki öğrencinin ilk sorusu
        next = document.querySelector(`#ar-entry .ar-in[data-s="${s + 1}"][data-q="0"]`);
      }
      if (next) { next.focus(); next.select(); }
    }

    // Harf girişi input olayından okunur: telefon klavyeleri keydown'da
    // tuşu bildirmez ("Unidentified"), yalnızca input olayı güvenilir.
    function answerCellTyped(el) {
      const map = { 1: 'A', 2: 'B', 3: 'C', 4: 'D', 5: 'E' };
      const ch = el.value.trim().slice(-1).toUpperCase();
      el.value = map[ch] || (/^[A-E]$/.test(ch) ? ch : '');
      answerCellInput(el);
      if (el.value) moveAnswerFocus(el, 0, 1);
    }

    function answerCellKey(ev) {
      const el = ev.target;
      const k = ev.key;
      if (k === 'Backspace' || k === 'Delete') {
        ev.preventDefault();
        el.value = '';
        answerCellInput(el);
        if (k === 'Backspace') moveAnswerFocus(el, 0, -1);
      } else if (k === 'ArrowRight' || (k === 'Tab' && !ev.shiftKey)) {
        ev.preventDefault(); moveAnswerFocus(el, 0, 1);
      } else if (k === 'ArrowLeft' || (k === 'Tab' && ev.shiftKey)) {
        ev.preventDefault(); moveAnswerFocus(el, 0, -1);
      } else if (k === 'ArrowDown' || k === 'Enter') {
        ev.preventDefault(); moveAnswerFocus(el, 1, 0);
      } else if (k === 'ArrowUp') {
        ev.preventDefault(); moveAnswerFocus(el, -1, 0);
      }
    }

    function answerCellInput(el) {
      el.value = el.value.trim().toUpperCase();
      el.classList.toggle('is-changed', el.value !== el.dataset.orig);
      el.classList.remove('is-ok', 'is-bad');
      const n = answerCells().filter(c => c.value !== c.dataset.orig).length;
      const st = document.getElementById('ar-entry-status');
      if (st) st.textContent = n ? `${n} değişiklik kaydedilmedi` : '';
    }

    async function saveAnswerEntry(btn) {
      const { id, data } = resultsState;
      const entries = answerCells().filter(c => c.value !== c.dataset.orig).map(c => {
        const s = data.students[Number(c.dataset.s)];
        return { studentId: s.studentId, value: arValue(s.answers[Number(c.dataset.q)]), answer: c.value };
      });
      const st = document.getElementById('ar-entry-status');
      if (!entries.length) { st.textContent = 'Değişiklik yok.'; return; }
      btn.disabled = true;
      st.textContent = 'Kaydediliyor…';
      try {
        const r = await fetch(`/api/teacher/assignments/${id}/answers`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ entries }),
        });
        const out = await r.json();
        if (!r.ok) throw new Error(out.error || 'Kaydedilemedi.');
        await viewAssignmentResults(id);
        const st2 = document.getElementById('ar-entry-status');
        if (st2) st2.textContent = `✅ ${out.saved} cevap kaydedildi${out.cleared ? `, ${out.cleared} silindi` : ''}.`;
      } catch (e) {
        st.textContent = '❌ ' + e.message;
        btn.disabled = false;
      }
    }

    // ---- Telafi ödevi: sınıfın %70 altında kaldığı kazanımlar, aynı zorluk dağılımı ----
    function makeRemedialAssignment() {
      const { data, qinfo } = resultsState;
      const stats = {};
      const counts = { kolay: 0, orta: 0, zor: 0 };
      let subject = '';
      const first = data.students.find(s => s.answers.length);
      (first ? first.answers : []).forEach(a => {
        const q = qinfo[arValue(a)] || {};
        if (counts[q.difficulty] != null) counts[q.difficulty]++;
      });
      data.students.forEach(s => s.answers.forEach(a => {
        const v = arValue(a);
        const pq = qbFind(v);
        if (!subject && pq && pq.subjectName) subject = pq.subjectName;
        if (!a.answer) return;
        const kod = (qinfo[v] || {}).kazanimKodu;
        if (!kod) return;
        const r = stats[kod] || (stats[kod] = { n: 0, d: 0 });
        r.n++;
        if (a.isCorrect) r.d++;
      }));
      const weak = Object.entries(stats).filter(([, r]) => r.n >= 3 && r.d / r.n < 0.7).map(([k]) => k);
      if (!Object.keys(stats).length) { alert('Henüz cevap yok; telafi için önce sonuçların girilmesi gerekiyor.'); return; }
      if (!weak.length) { alert('Sınıf bu ödevdeki tüm kazanımlarda %70 ve üzerinde. Telafi gerektiren kazanım yok.'); return; }
      if (!(counts.kolay + counts.orta + counts.zor)) counts.orta = Math.max(5, first ? first.answers.length : 5);
      const recipe = { subjectName: subject, kazanimlar: weak, counts, spread: 'esit', fill: 'komsu', skipUsed: true };
      const clsSel = document.getElementById('assignment-class');
      if (clsSel && [...clsSel.options].some(o => o.value === data.assignment.className)) clsSel.value = data.assignment.className;
      const modeSel = document.getElementById('assignment-mode');
      if (modeSel) modeSel.value = 'auto';
      onAssignmentClassChange();
      applyRecipe(recipe);
      onAssignmentModeChange();
      const t = document.getElementById('assignment-title');
      if (t) t.value = `${data.assignment.title} — Telafi`;
      const d = document.getElementById('assignment-description');
      if (d && !d.value) d.value = `Önceki ödevde zorlandığımız kazanımlar: ${weak.join(', ')}`;
      const card = document.getElementById('new-assignment-card');
      if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    async function analyzeSelectedStudent() {
      const studentId = Number(document.getElementById('message-student-select').value);
      const box = document.getElementById('ai-analysis-box');
      if (!studentId) { box.textContent = '❌ Lütfen bir öğrenci seçin.'; return; }
      box.textContent = 'Analiz ediliyor...';
      try {
        const res = await fetch(`/api/teacher/ai/analyze-student/${studentId}`, { method: 'POST' });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || 'Analiz alınamadı.');
        box.textContent = '🤖 ' + data.analysis;
      } catch (err) {
        box.textContent = '❌ ' + err.message;
      }
    }

    async function loadExamDetail(examId) {
      if (!examId) return;
      currentExamId = examId;
      const data = await fetch(`/api/teacher/exam/${examId}`).then(r => r.json());
      if (data.error) { alert(data.error); return; }

      if (classBarChart) { classBarChart.destroy(); classBarChart = null; }
      const barBox = document.getElementById('class-bar-chart-box');
      if (data.myClassResults.length) {
        barBox.innerHTML = '<canvas id="class-bar-chart"></canvas>';
        classBarChart = new Chart(document.getElementById('class-bar-chart'), {
          type: 'bar',
          data: {
            labels: data.myClassResults.map(r => r.studentName),
            datasets: [{
              label: 'Toplam Net', data: data.myClassResults.map(r => r.totalNet),
              backgroundColor: data.myClassResults.map(r => r.totalNet >= 0 ? 'rgba(20,184,166,0.7)' : 'rgba(239,68,68,0.7)'),
              borderColor: '#0D9488', borderWidth: 1, borderRadius: 6, maxBarThickness: 40,
            }],
          },
          options: {
            responsive: true, maintainAspectRatio: false,
            onClick: (evt, elements) => {
              if (!elements.length) return;
              const r = data.myClassResults[elements[0].index];
              openStudentDetail(r.studentId, r.studentName);
            },
            plugins: { legend: { display: false } },
            scales: {
              x: { ticks: { color: '#94a3b8', font: { size: 10 }, maxRotation: 45, minRotation: 45 }, grid: { display: false } },
              y: { ticks: { color: '#94a3b8' }, grid: { color: 'rgba(255,255,255,0.05)' } },
            },
          },
        });
      } else {
        barBox.innerHTML = '<p class="text-muted">Bu deneme için sınıfınızda sonuç bulunamadı.</p>';
      }

      let html = '<div class="table-wrapper"><table class="simple-table"><tr><th>Öğrenci</th><th>Okul No</th><th>Sınıf Sırası</th><th>Okul Sırası</th><th>Toplam Net</th><th>Değişim</th></tr>';
      data.myClassResults.forEach(r => {
        let changeHtml = '-';
        if (r.netChange != null) {
          changeHtml = r.netChange === 0 ? 'Değişim yok'
            : r.netChange > 0 ? `<span class="net-up">▲ +${r.netChange}</span>` : `<span class="net-down">▼ ${r.netChange}</span>`;
        }
        html += `<tr><td><button type="button" class="student-link" data-open-student data-student-id="${r.studentId}" data-student-name="${escapeHtml(r.studentName)}">${r.studentName}</button></td><td>${r.schoolNumber || '-'}</td><td>${r.classRank}/${r.classSize}</td><td>${r.schoolRank}/${r.schoolSize}</td><td class="badge-net">${r.totalNet}</td><td>${changeHtml}</td></tr>`;
      });
      html += '</table></div>';
      document.getElementById('my-class-results').innerHTML = data.myClassResults.length ? html :
        '<p class="text-muted">Bu deneme için sınıfınızda sonuç bulunamadı.</p>';

      renderClassAverages(data.otherClassAverages, 'other-class-averages', null);

      const topicCard = document.getElementById('topic-card');
      if (data.topicStats && data.topicStats.length) {
        topicCard.style.display = '';
        let th = '<div class="table-wrapper"><table class="simple-table"><tr><th>Konu / Kazanım</th><th>Başarı %</th><th>D/Y/B</th><th style="text-align:right">Aksiyon</th></tr>';
        data.topicStats.slice(0, 15).forEach(t => {
          th += `<tr><td>${escapeHtml(t.kazanim)}</td><td><b>%${t.successRate}</b></td><td>${t.correct}/${t.wrong}/${t.blank}</td><td style="text-align:right"><button type="button" class="btn btn-secondary btn-sm" data-assign-kazanim="${escapeHtml(t.kazanim)}" data-assign-subject="${escapeHtml(t.subjectKey || '')}">🎯 Ödev ver</button></td></tr>`;
        });
        th += '</table></div>';
        document.getElementById('topic-stats').innerHTML = th;
      } else {
        topicCard.style.display = 'none';
      }
    }

    // ============================================================
    // ÖĞRENCİLER SAYFASI: SIRALI TABLO, FİLTRE, ARAMA, KARTLAR
    // ============================================================

    function setStudentFilter(type, btn) {
      currentStudentFilter = type;
      document.querySelectorAll('#student-filter-pills .filter-pill').forEach(b => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
      renderStudentRosterEnhanced();
    }

    function handleStudentSearch(val) {
      currentStudentSearch = (val || '').trim().toLowerCase();
      renderStudentRosterEnhanced();
    }

    function handleStudentSort(val) {
      currentStudentSort = val;
      renderStudentRosterEnhanced();
    }

    function setStudentView(view) {
      currentStudentView = view;
      const tableBtnEl = document.getElementById('btn-view-table');
      const cardsBtnEl = document.getElementById('btn-view-cards');
      if (tableBtnEl) tableBtnEl.classList.toggle('active', view === 'table');
      if (cardsBtnEl) cardsBtnEl.classList.toggle('active', view === 'cards');
      renderStudentRosterEnhanced();
    }

    function setStudentClass(cls) {
      currentStudentClass = cls;
      renderStudentRosterEnhanced();
    }

    // Sınıf seçici: öğretmen birden fazla sınıfa giriyorsa sınıf sınıf liste gösterir.
    function renderStudentClassPicker() {
      const host = document.getElementById('student-class-picker');
      if (!host) return [];
      const classes = [...new Set(allStudents.map(s => s.class_name).filter(Boolean))]
        .sort((a, b) => a.localeCompare(b, 'tr', { numeric: true }));
      if (classes.length <= 1) {
        host.style.display = 'none';
        currentStudentClass = '__all__';
        return classes;
      }
      if (currentStudentClass !== '__all__' && !classes.includes(currentStudentClass)) {
        currentStudentClass = classes[0];
      }
      const chip = (val, label, count) =>
        `<button type="button" class="filter-pill ${currentStudentClass === val ? 'active' : ''}" data-cls="${escapeHtml(val)}">${escapeHtml(label)} (${count})</button>`;
      host.innerHTML = '<span class="text-muted" style="font-size:13px;font-weight:600;margin-right:6px">🏫 Sınıf:</span>' +
        classes.map(c => chip(c, c, allStudents.filter(s => s.class_name === c).length)).join('') +
        chip('__all__', 'Tüm Sınıflar', allStudents.length);
      host.style.display = 'flex';
      host.querySelectorAll('button[data-cls]').forEach(b => {
        b.addEventListener('click', () => setStudentClass(b.getAttribute('data-cls')));
      });
      return classes;
    }

    // ---- Sınıf öğretmeni: kendi sınıfına öğrenci ekle / sil ----
    function renderHomeroomActions() {
      const host = document.getElementById('homeroom-actions');
      if (!host) return;
      if (!homeroomClass) { host.style.display = 'none'; return; }
      host.style.display = '';
      host.innerHTML = `<button type="button" class="btn btn-primary btn-sm" onclick="openHomeroomAddStudent()">➕ ${escapeHtml(homeroomClass)} sınıfına öğrenci ekle</button>
        <span class="text-muted" style="font-size:12.5px;margin-left:8px">Sınıf öğretmeni olarak yalnızca ${escapeHtml(homeroomClass)} sınıfında ekleme/silme yapabilirsiniz.</span>`;
    }

    async function reloadOverviewAfterRosterChange() {
      const overview = await fetch('/api/teacher/overview').then(r => r.json());
      overviewData = overview;
      allStudents = overview.students || [];
      renderStudentRosterEnhanced();
    }

    function openHomeroomAddStudent() {
      const overlay = document.createElement('div');
      overlay.className = 'modal-overlay active';
      overlay.innerHTML = `
        <div class="modal" style="max-width:420px">
          <div class="modal-header"><h2>➕ ${escapeHtml(homeroomClass)} sınıfına öğrenci ekle</h2>
            <button class="modal-close" id="hr-close">✕</button></div>
          <div class="modal-body">
            <label class="form-label">Okul No</label><input class="form-input" id="hr-no" inputmode="numeric">
            <label class="form-label" style="margin-top:10px">Ad</label><input class="form-input" id="hr-first">
            <label class="form-label" style="margin-top:10px">Soyad</label><input class="form-input" id="hr-last">
            <div id="hr-err" style="color:#fb7185;font-size:13px;margin-top:8px"></div>
          </div>
          <div class="modal-footer" style="display:flex;justify-content:space-between">
            <button class="btn btn-ghost" id="hr-cancel">İptal</button>
            <button class="btn btn-primary" id="hr-save">Ekle</button>
          </div>
        </div>`;
      document.body.appendChild(overlay);
      const close = () => overlay.remove();
      overlay.querySelector('#hr-close').onclick = close;
      overlay.querySelector('#hr-cancel').onclick = close;
      overlay.querySelector('#hr-save').onclick = async () => {
        const err = overlay.querySelector('#hr-err');
        err.textContent = '';
        const body = {
          schoolNumber: overlay.querySelector('#hr-no').value.trim(),
          firstName: overlay.querySelector('#hr-first').value.trim(),
          lastName: overlay.querySelector('#hr-last').value.trim(),
        };
        if (!body.schoolNumber || !body.firstName || !body.lastName) { err.textContent = 'Okul no, ad ve soyad zorunlu.'; return; }
        const res = await fetch('/api/teacher/homeroom/students', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
        });
        const d = await res.json();
        if (!res.ok) { err.textContent = d.error || 'Eklenemedi.'; return; }
        close();
        await reloadOverviewAfterRosterChange();
      };
    }

    async function deleteHomeroomStudent(id, name) {
      if (!confirm(`${name} adlı öğrenci ve TÜM deneme sonuçları silinecek. Bu işlem geri alınamaz. Emin misiniz?\n(Sınıf değiştiren bir öğrenci için silmeyin; yöneticiden sınıf değişikliği isteyin.)`)) return;
      const res = await fetch(`/api/teacher/homeroom/students/${id}`, { method: 'DELETE' });
      const d = await res.json();
      if (!res.ok) { alert(d.error || 'Silinemedi.'); return; }
      await reloadOverviewAfterRosterChange();
    }

    function renderStudentRosterEnhanced() {
      const container = document.getElementById('student-roster-container');
      if (!container) return;
      renderHomeroomActions();
      const _tb = document.getElementById('btn-view-table'), _cb = document.getElementById('btn-view-cards');
      if (_tb) _tb.classList.toggle('active', currentStudentView === 'table');
      if (_cb) _cb.classList.toggle('active', currentStudentView === 'cards');

      renderStudentClassPicker();
      const rosterAll = allStudents;
      const scopedStudents = (currentStudentClass && currentStudentClass !== '__all__')
        ? rosterAll.filter(s => s.class_name === currentStudentClass)
        : rosterAll;
      const titleEl = document.getElementById('my-class-name-2');
      if (titleEl && currentStudentClass) {
        titleEl.textContent = currentStudentClass === '__all__' ? (overviewData?.className || 'Tüm Sınıflar') : currentStudentClass;
      }

      if (!scopedStudents.length) {
        container.innerHTML = '<p class="text-muted" style="padding:24px;text-align:center">Sınıfınıza kayıtlı öğrenci bulunamadı.</p>';
        return;
      }

      // 1) KPI Kartlarını Güncelle
      const totalCount = scopedStudents.length;
      const validNets = scopedStudents.filter(s => s.latestNet != null).map(s => s.latestNet);
      const classAvg = validNets.length ? (validNets.reduce((a, b) => a + b, 0) / validNets.length).toFixed(1) : '-';

      const topStudent = [...scopedStudents].sort((a, b) => ((b.latestNet || 0) - (a.latestNet || 0)))[0];
      const risingCount = scopedStudents.filter(s => s.status === 'rising').length;
      const attentionCount = scopedStudents.filter(s => s.status === 'attention').length;
      const fluctuatingCount = scopedStudents.filter(s => s.status === 'fluctuating').length;

      document.getElementById('kpi-total-students').textContent = totalCount;
      document.getElementById('kpi-class-avg-net').textContent = classAvg !== '-' ? `${classAvg} Net` : '-';
      document.getElementById('kpi-top-student-net').textContent = topStudent && topStudent.latestNet != null ? `${topStudent.latestNet} Net` : '-';
      document.getElementById('kpi-top-student-name').textContent = topStudent ? `🥇 ${topStudent.first_name} ${topStudent.last_name}` : 'Sınıf Birincisi';
      document.getElementById('kpi-rising-count').textContent = risingCount;
      document.getElementById('kpi-attention-count').textContent = attentionCount;

      // Filtre sayaçları
      document.getElementById('count-filter-all').textContent = totalCount;
      document.getElementById('count-filter-rising').textContent = risingCount;
      document.getElementById('count-filter-attention').textContent = attentionCount;
      document.getElementById('count-filter-fluctuating').textContent = fluctuatingCount;

      // 2) Filtrele
      let filtered = scopedStudents.filter(s => {
        if (currentStudentFilter === 'rising' && s.status !== 'rising') return false;
        if (currentStudentFilter === 'attention' && s.status !== 'attention') return false;
        if (currentStudentFilter === 'fluctuating' && s.status !== 'fluctuating') return false;
        if (currentStudentSearch) {
          const fullName = `${s.first_name || ''} ${s.last_name || ''}`.toLowerCase();
          const schoolNo = String(s.school_number || '').toLowerCase();
          if (!fullName.includes(currentStudentSearch) && !schoolNo.includes(currentStudentSearch)) {
            return false;
          }
        }
        return true;
      });

      // 3) Sırala
      filtered.sort((a, b) => {
        if (currentStudentSort === 'rank-asc') {
          // latestNet DESC, then avgNet DESC
          if (b.latestNet == null && a.latestNet != null) return -1;
          if (a.latestNet == null && b.latestNet != null) return 1;
          return (b.latestNet || 0) - (a.latestNet || 0) || (b.avgNet || 0) - (a.avgNet || 0);
        } else if (currentStudentSort === 'avg-desc') {
          return (b.avgNet || 0) - (a.avgNet || 0);
        } else if (currentStudentSort === 'name-asc') {
          return (a.first_name || '').localeCompare(b.first_name || '', 'tr');
        } else if (currentStudentSort === 'name-desc') {
          return (b.first_name || '').localeCompare(a.first_name || '', 'tr');
        } else if (currentStudentSort === 'number-asc') {
          const nA = parseInt(a.school_number, 10) || 999999;
          const nB = parseInt(b.school_number, 10) || 999999;
          return nA - nB;
        } else if (currentStudentSort === 'growth-desc') {
          return (b.netChange || -999) - (a.netChange || -999);
        }
        return 0;
      });

      if (!filtered.length) {
        container.innerHTML = '<p class="text-muted" style="padding:24px;text-align:center">Arama veya filtre kriterinize uyan öğrenci bulunamadı.</p>';
        return;
      }

      // Sparkline grafiklerini temizle
      sparklineCharts.forEach(c => c.destroy());
      sparklineCharts = [];

      // 4) Tablo ya da Kart Görünümü Oluştur
      if (currentStudentView === 'table') {
        let html = `
          <div class="ranked-table-wrapper">
            <table class="ranked-table">
              <thead>
                <tr>
                  <th style="width:60px;text-align:center">Sıra</th>
                  <th>Öğrenci Bilgisi</th>
                  <th style="text-align:center">Son Deneme Neti</th>
                  <th style="text-align:center">Ortalama Net</th>
                  <th style="text-align:center">Son Değişim</th>
                  <th style="text-align:center;width:80px">Trend</th>
                  <th style="text-align:center">Durum</th>
                  <th style="text-align:right">İşlem</th>
                </tr>
              </thead>
              <tbody>
        `;

        filtered.forEach((s, idx) => {
          const rank = s.rank || (idx + 1);
          let rankHtml = `<span class="rank-badge rank-other">${rank}</span>`;
          if (rank === 1) rankHtml = `<span class="rank-badge rank-1" title="Sınıf 1.si">🥇 1</span>`;
          else if (rank === 2) rankHtml = `<span class="rank-badge rank-2" title="Sınıf 2.si">🥈 2</span>`;
          else if (rank === 3) rankHtml = `<span class="rank-badge rank-3" title="Sınıf 3.sü">🥉 3</span>`;

          const initials = getInitials(s.first_name, s.last_name);
          const avatarGradient = getAvatarGradient(s.id);

          let changeHtml = '<span class="net-neutral">➖</span>';
          if (s.netChange != null) {
            if (s.netChange > 0) changeHtml = `<span class="net-up">▲ +${s.netChange}</span>`;
            else if (s.netChange < 0) changeHtml = `<span class="net-down">▼ ${s.netChange}</span>`;
            else changeHtml = `<span class="net-neutral">0.0</span>`;
          }

          let statusHtml = '<span class="status-badge new">✨ Yeni</span>';
          if (s.status === 'rising') statusHtml = '<span class="status-badge rising">🚀 Yükselişte</span>';
          else if (s.status === 'attention') statusHtml = '<span class="status-badge attention">⚠️ Takip</span>';
          else if (s.status === 'fluctuating') statusHtml = '<span class="status-badge fluctuating">〰️ Dalgalı</span>';
          else if (s.status === 'stable') statusHtml = '<span class="status-badge stable">🟢 Dengeli</span>';

          const hasSparkline = s.sparkline && s.sparkline.length >= 2;

          html += `
            <tr data-open-student data-student-id="${s.id}" data-student-name="${escapeHtml(s.first_name + ' ' + s.last_name)}">
              <td style="text-align:center">${rankHtml}</td>
              <td>
                <div class="student-info-cell">
                  <div class="student-avatar" style="background:${avatarGradient}">${initials}</div>
                  <div>
                    <div class="student-name-main">${escapeHtml(s.first_name + ' ' + s.last_name)}</div>
                    <div class="student-no-sub">No: ${s.school_number || '-'} • ${escapeHtml(s.class_name || (overviewData && overviewData.className) || '')}</div>
                  </div>
                </div>
              </td>
              <td style="text-align:center">
                <span class="net-cell-badge">${s.latestNet != null ? s.latestNet : '-'}</span>
              </td>
              <td style="text-align:center">
                <span style="font-weight:600;color:var(--text-secondary)">${s.avgNet != null ? s.avgNet : '-'}</span>
              </td>
              <td style="text-align:center">${changeHtml}</td>
              <td style="text-align:center">
                ${hasSparkline ? `<canvas class="sparkline-item" width="65" height="24" data-spark-id="${s.id}"></canvas>` : '<span class="text-muted" style="font-size:11px">-</span>'}
              </td>
              <td style="text-align:center">${statusHtml}</td>
              <td style="text-align:right">
                <button type="button" class="btn-detail-sm" data-open-student data-student-id="${s.id}" data-student-name="${escapeHtml(s.first_name + ' ' + s.last_name)}">Detaylar →</button>
                ${homeroomClass && s.class_name === homeroomClass ? `<button type="button" class="btn-detail-sm" style="color:#f43f5e" title="Öğrenciyi sınıftan sil" onclick="deleteHomeroomStudent(${s.id}, '${escapeHtml(s.first_name + ' ' + s.last_name).replace(/'/g, '&#39;')}')">🗑</button>` : ''}
              </td>
            </tr>
          `;
        });

        html += `</tbody></table></div>`;
        container.innerHTML = html;

      } else {
        // Kartlar Görünümü
        let html = '<div class="student-cards-grid">';
        filtered.forEach((s, idx) => {
          const rank = s.rank || (idx + 1);
          let rankBadge = `<span class="rank-badge rank-other">#${rank}</span>`;
          if (rank === 1) rankBadge = `<span class="rank-badge rank-1">🥇 #1</span>`;
          else if (rank === 2) rankBadge = `<span class="rank-badge rank-2">🥈 #2</span>`;
          else if (rank === 3) rankBadge = `<span class="rank-badge rank-3">🥉 #3</span>`;

          const initials = getInitials(s.first_name, s.last_name);
          const avatarGradient = getAvatarGradient(s.id);

          let changeHtml = '<span class="net-neutral">➖</span>';
          if (s.netChange != null) {
            if (s.netChange > 0) changeHtml = `<span class="net-up">▲ +${s.netChange}</span>`;
            else if (s.netChange < 0) changeHtml = `<span class="net-down">▼ ${s.netChange}</span>`;
          }

          let statusHtml = '<span class="status-badge new">✨ Yeni</span>';
          if (s.status === 'rising') statusHtml = '<span class="status-badge rising">🚀 Yükselişte</span>';
          else if (s.status === 'attention') statusHtml = '<span class="status-badge attention">⚠️ Takip</span>';
          else if (s.status === 'fluctuating') statusHtml = '<span class="status-badge fluctuating">〰️ Dalgalı</span>';
          else if (s.status === 'stable') statusHtml = '<span class="status-badge stable">🟢 Dengeli</span>';

          const hasSparkline = s.sparkline && s.sparkline.length >= 2;

          html += `
            <div class="student-grid-card" data-open-student data-student-id="${s.id}" data-student-name="${escapeHtml(s.first_name + ' ' + s.last_name)}">
              <div class="card-top-row">
                <div class="student-info-cell">
                  <div class="student-avatar" style="background:${avatarGradient}">${initials}</div>
                  <div>
                    <div class="student-name-main">${escapeHtml(s.first_name + ' ' + s.last_name)}</div>
                    <div class="student-no-sub">No: ${s.school_number || '-'}</div>
                  </div>
                </div>
                ${rankBadge}
              </div>

              <div class="card-stats-row">
                <div class="card-stat-item">
                  <div class="label">Son Deneme Neti</div>
                  <div class="val">${s.latestNet != null ? s.latestNet : '-'} <span style="font-size:12px">${changeHtml}</span></div>
                </div>
                <div class="card-stat-item">
                  <div class="label">Ortalama Net</div>
                  <div class="val">${s.avgNet != null ? s.avgNet : '-'}</div>
                </div>
              </div>

              <div style="display:flex;align-items:center;justify-content:space-between;margin-top:10px">
                <div>${statusHtml}</div>
                ${hasSparkline ? `<canvas class="sparkline-item" width="70" height="24" data-spark-id="${s.id}"></canvas>` : ''}
              </div>

              <button type="button" class="btn-detail-sm mt-2" style="width:100%;text-align:center;justify-content:center" data-open-student data-student-id="${s.id}" data-student-name="${escapeHtml(s.first_name + ' ' + s.last_name)}">
                🔍 Tüm Detayları İncele →
              </button>
            </div>
          `;
        });
        html += '</div>';
        container.innerHTML = html;
      }

      // Sparkline grafiklerini çiz
      container.querySelectorAll('canvas.sparkline-item').forEach(canvas => {
        const studentId = Number(canvas.dataset.sparkId);
        const student = allStudents.find(s => s.id === studentId);
        const nets = student ? student.sparkline : null;
        if (!nets || nets.length < 2) return;
        const rising = nets[nets.length - 1] >= nets[0];
        sparklineCharts.push(new Chart(canvas, {
          type: 'line',
          data: {
            labels: nets.map((_, i) => i),
            datasets: [{
              data: nets,
              borderColor: rising ? '#10b981' : '#EF4444',
              borderWidth: 1.8,
              pointRadius: 0,
              tension: 0.35,
              fill: false,
            }],
          },
          options: {
            responsive: false,
            maintainAspectRatio: false,
            plugins: { legend: { display: false }, tooltip: { enabled: false } },
            scales: { x: { display: false }, y: { display: false } },
            elements: { point: { radius: 0 } },
          },
        }));
      });
    }

    // ============================================================
    // ÖĞRENCİ TÜM DETAYLARI MODALI & GRAFİKLER & KARNE
    // ============================================================

    function renderCompass(compass) {
      if (!compass) return '<p class="text-muted">Henüz yeterli veri yok.</p>';
      const list = (items, emptyText, mapFn) => items.length
        ? `<ul class="q-tags">${items.map(mapFn).join('')}</ul>`
        : `<p class="text-muted" style="font-size:12px;margin-top:auto">${emptyText}</p>`;
      return `
        <div class="compass-grid">
          <div class="quadrant q-nw" style="--q: var(--ep-sky)">
            <span class="q-dir">KUZEY-BATI</span>
            <h4 class="q-heading">Gelişim Alanları</h4>
            ${list(compass.developing, 'Henüz belirgin bir yükseliş yok', d => `<li>${subjectName(d.subjectKey)} <b>+${d.delta} net</b></li>`)}
          </div>
          <div class="quadrant q-ne" style="--q: var(--ep-success)">
            <span class="q-dir">KUZEY-DOĞU</span>
            <h4 class="q-heading">Güçlü Yönler</h4>
            ${list(compass.strong, 'Optik okuma sonucu geldiğinde burada görünür', s => `<li>${escapeHtml(s.kazanim)} <b>%${s.successRate}</b></li>`)}
          </div>
          <div class="quadrant q-sw" style="--q: var(--ep-rose)">
            <span class="q-dir">GÜNEY-BATI</span>
            <h4 class="q-heading">Öncelikli Çalışma</h4>
            ${list(compass.priority, 'Acil öncelik yok', p => `<li style="display:flex;justify-content:space-between;align-items:center;gap:6px"><span>${escapeHtml(p.kazanim)} <b>%${p.successRate}</b></span><button type="button" class="sd-mini-act tc-no-print" data-assign-subj="${escapeHtml(p.subjectKey || '')}" data-assign-kaz="${escapeHtml(p.kazanim || '')}" onclick="assignKazanimFromBtn(this)" title="Bu kazanımdan ödev ata">📋 Ödev</button></li>`)}
          </div>
          <div class="quadrant q-se" style="--q: var(--ep-amber)">
            <span class="q-dir">GÜNEY-DOĞU</span>
            <h4 class="q-heading">Dikkat Gerekenler</h4>
            ${list(compass.attention, 'Dikkat gereken konu yok', a => `<li>${escapeHtml(a.kazanim)} <b>%${a.successRate}</b></li>`)}
          </div>
          <div class="compass-pivot" aria-hidden="true">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none">
              <circle cx="12" cy="12" r="9.5" stroke="rgba(255,255,255,0.3)" stroke-width="1.2"/>
              <path d="M12 4 L14 12 L12 20 L10 12 Z" fill="var(--ep-teal)"/>
            </svg>
          </div>
        </div>
      `;
    }

    // Soru sayilari sabit, makul bir oneri - konu secimi gercek veriden gelir.
    function generateStudyPlan(topicStats) {
      const weak = (topicStats || []).slice(0, 2);
      const t1 = (weak[0] && weak[0].kazanim) || 'Genel Tekrar';
      const t2 = (weak[1] && weak[1].kazanim) || (weak[0] && weak[0].kazanim) || 'Genel Tekrar';
      return [
        { day: 'Pazartesi', icon: '📚', text: `${t1} — 25 Soru` },
        { day: 'Salı', icon: '📐', text: `${t2} — Konu Tekrarı` },
        { day: 'Çarşamba', icon: '🧮', text: `${t1} — 25 Soru` },
        { day: 'Perşembe', icon: '📝', text: 'Deneme Analizi' },
        { day: 'Cuma', icon: '🔁', text: 'Yanlışların Tekrarı' },
      ];
    }

    function renderStudyPlan(plan) {
      return `<div class="table-wrapper"><table class="simple-table">${plan.map(p =>
        `<tr><td style="white-space:nowrap">${p.day}</td><td>${p.icon} ${escapeHtml(p.text)}</td></tr>`
      ).join('')}</table></div>`;
    }

    function askEduAI(type) {
      const el = document.getElementById('ai-answer');
      if (!insightsData) { el.innerHTML = '<p class="text-muted">Henüz yeterli veri yok.</p>'; return; }

      if (type === 'rising') {
        const list = [...insightsData.radar.rising].sort((a, b) => b.delta - a.delta);
        el.innerHTML = `<div class="card"><h4 class="card-title">🚀 En Çok Gelişen Öğrenciler</h4>${list.length ?
          list.map(s => `<button type="button" class="radar-item" style="padding:12px" data-open-student data-student-id="${s.id}" data-student-name="${escapeHtml(s.firstName + ' ' + s.lastName)}">${s.firstName} ${s.lastName} — net değişimi +${s.delta}</button>`).join('')
          : '<p class="text-muted">Şu an belirgin şekilde yükselişte öğrenci yok.</p>'}</div>`;
      } else if (type === 'risk') {
        const list = insightsData.radar.attention;
        el.innerHTML = `<div class="card"><h4 class="card-title">⚠️ Risk Altındaki Öğrenciler</h4>${list.length ?
          list.map(s => `<button type="button" class="radar-item" style="padding:12px" data-open-student data-student-id="${s.id}" data-student-name="${escapeHtml(s.firstName + ' ' + s.lastName)}">${s.firstName} ${s.lastName} — net değişimi ${s.delta}</button>`).join('')
          : '<p class="text-muted">Şu an risk altında görünen öğrenci yok 🎉</p>'}</div>`;
      } else if (type === 'topic') {
        const t = insightsData.topicHeatmap && insightsData.topicHeatmap[0];
        el.innerHTML = `<div class="card"><h4 class="card-title">🎯 Önerilen Tekrar Konusu</h4>${t
          ? `<p>${subjectName(t.subjectKey)} - <b>${escapeHtml(t.kazanim)}</b> (%${t.successRate} başarı)</p>`
          : '<p class="text-muted">Konu haritası için cevap anahtarlı (optik) bir deneme gerekir.</p>'}</div>`;
      } else if (type === 'plan') {
        const plan = generateStudyPlan(insightsData.topicHeatmap);
        el.innerHTML = `<div class="card"><h4 class="card-title">📅 Bu Haftaki Sınıf Rotası</h4>${renderStudyPlan(plan)}</div>`;
      }
    }

    function destroyStudentCharts() {
      if (studentTrendChart) { studentTrendChart.destroy(); studentTrendChart = null; }
      if (studentRankChart) { studentRankChart.destroy(); studentRankChart = null; }
      if (studentSubjectChart) { studentSubjectChart.destroy(); studentSubjectChart = null; }
      if (studentScoreRadarChart) { studentScoreRadarChart.destroy(); studentScoreRadarChart = null; }
      if (studentMasteryChart) { studentMasteryChart.destroy(); studentMasteryChart = null; }
    }

    function switchStudentModalTab(tabKey, btn) {
      document.querySelectorAll('.detail-tab-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('.detail-tab-pane').forEach(p => p.classList.remove('active'));

      // Tiklanan öğe sekme çubuğundaki bir buton değilse (ör. "Kazanım
      // Denemeleri sekmesine bakın" bağlantısı) gerçek sekme butonunu işaretle.
      const realBtn = (btn && btn.classList.contains('detail-tab-btn'))
        ? btn : document.querySelector(`.detail-tab-btn[data-tab-switch="${tabKey}"]`);
      if (realBtn) realBtn.classList.add('active');
      const pane = document.getElementById(`tab-pane-${tabKey}`);
      if (pane) pane.classList.add('active');

      // Sekme değiştiğinde Chart boyutlarını yeniden ayarla
      setTimeout(() => {
        if (studentTrendChart) studentTrendChart.resize();
        if (studentRankChart) studentRankChart.resize();
        if (studentSubjectChart) studentSubjectChart.resize();
        if (studentScoreRadarChart) studentScoreRadarChart.resize();
        if (studentMasteryChart) studentMasteryChart.resize();
      }, 50);
    }

    // Kazanım Gelişimi grafiği (öğrenci detayı, Kazanım Denemeleri sekmesi) -
    // veli/öğrenci portalındaki renderMasteryTrendChart ile aynı desen.
    // Kazanım Denemesinin ders adı (sunucu: results[].subjectName /
    // masteryTrend[].subjectName) - tanımsız ders "Diğer" altında toplanır.
    function masterySubject(x) {
      return (x && x.subjectName && x.subjectName !== '-') ? x.subjectName : 'Diğer';
    }

    function visibleStudentMasteryTrend() {
      return studentMasterySubject === 'ALL' ? studentMasteryTrend : studentMasteryTrend.filter(g => masterySubject(g) === studentMasterySubject);
    }

    // Öğrenci detayı "🎯 Kazanım Denemeleri" sekmesinin içeriği - ders
    // filtresi değişince sadece bu sekme yeniden çizilir (setStudentMasterySubject).
    function renderStudentMasteryPaneHtml() {
      const subjects = [...new Set(studentMasteryResults.map(masterySubject).concat(studentMasteryTrend.map(masterySubject)))].sort((a, b) => a.localeCompare(b, 'tr'));
      if (studentMasterySubject !== 'ALL' && !subjects.includes(studentMasterySubject)) studentMasterySubject = 'ALL';
      const rows = studentMasterySubject === 'ALL' ? studentMasteryResults : studentMasteryResults.filter(r => masterySubject(r) === studentMasterySubject);
      const trend = visibleStudentMasteryTrend();
      const subjectFilterHtml = subjects.length > 1 ? `
            <div style="display:flex;align-items:center;gap:8px;padding:0 16px;margin-top:8px">
              <label for="student-mastery-subject-select" style="font-weight:600;font-size:13px">Ders:</label>
              <select id="student-mastery-subject-select" class="form-control" style="max-width:220px" onchange="setStudentMasterySubject(this.value)">
                <option value="ALL"${studentMasterySubject === 'ALL' ? ' selected' : ''}>Tüm Dersler</option>
                ${subjects.map(s => `<option value="${escapeHtml(s)}"${s === studentMasterySubject ? ' selected' : ''}>${escapeHtml(s)}</option>`).join('')}
              </select>
            </div>` : '';
      return `
          <div class="card">
            <div class="card-header"><h4 class="card-title">🎯 Kazanım Denemeleri (Optik Okuma)</h4></div>
            <p class="text-muted" style="font-size:12px;padding:0 16px">Bu netler Genel Deneme ortalamasına KATILMAZ (farklı ölçek).</p>
            ${subjectFilterHtml}
            ${rows.length ? `
            <div class="table-wrapper" style="margin-top:10px">
              <table class="simple-table">
                <thead><tr><th>Test</th><th>Ders</th><th>Tarih</th><th>Doğru</th><th>Yanlış</th><th>Boş</th><th style="text-align:right">Net</th></tr></thead>
                <tbody>
                  ${rows.map(r => {
                    const subs = Object.values(r.subjects || {});
                    const sum = (k) => subs.reduce((a, x) => a + ((x && x[k]) || 0), 0);
                    return `<tr>
                      <td style="font-weight:700">${escapeHtml(r.examName)}</td>
                      <td>${escapeHtml(masterySubject(r))}</td>
                      <td style="color:var(--text-muted);font-size:12px">${r.examDate || '-'}</td>
                      <td>${sum('correct')}</td><td>${sum('wrong')}</td><td>${sum('blank')}</td>
                      <td style="text-align:right"><span class="badge-net" style="font-size:15px">${r.totalNet}</span></td>
                    </tr>`;
                  }).join('')}
                </tbody>
              </table>
            </div>` : `<p class="text-muted" style="padding:20px">${studentMasteryResults.length ? 'Bu derste Kazanım Denemesi yok.' : 'Bu öğrenci için henüz onaylanmış bir Kazanım Denemesi yok.'}</p>`}
          </div>
          ${trend.length ? `
          <div class="card mt-2">
            <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
              <h4 class="card-title">📈 Kazanım Gelişimi</h4>
              ${trend.length > 1 ? `
              <select class="form-control" style="max-width:260px" onchange="setStudentMasteryKazanim(this.value)">
                ${trend.map(g => `<option value="${escapeHtml(g.kazanimKodu)}"${g.kazanimKodu === studentMasteryKazanim ? ' selected' : ''}>${studentMasterySubject === 'ALL' ? escapeHtml(g.subjectName) + ' - ' : ''}${escapeHtml(g.kazanimAdi)}</option>`).join('')}
              </select>` : ''}
            </div>
            <div class="chart-box" style="height:240px"><canvas id="student-mastery-trend-chart"></canvas></div>
          </div>` : ''}`;
    }

    function setStudentMasterySubject(subject) {
      studentMasterySubject = subject;
      const pane = document.getElementById('tab-pane-mastery');
      if (!pane) return;
      pane.innerHTML = renderStudentMasteryPaneHtml();
      renderStudentMasteryChart();
    }

    function renderStudentMasteryChart() {
      const canvas = document.getElementById('student-mastery-trend-chart');
      const trend = visibleStudentMasteryTrend();
      if (!canvas || !trend.length) {
        if (studentMasteryChart) { studentMasteryChart.destroy(); studentMasteryChart = null; }
        return;
      }
      const group = trend.find(g => g.kazanimKodu === studentMasteryKazanim) || trend[0];
      studentMasteryKazanim = group.kazanimKodu;
      if (studentMasteryChart) { studentMasteryChart.destroy(); studentMasteryChart = null; }
      studentMasteryChart = new Chart(canvas, {
        type: 'line',
        data: {
          labels: group.points.map(p => p.date || p.examName),
          datasets: [{
            label: `${group.subjectName} - ${group.kazanimAdi}`, data: group.points.map(p => p.successRate),
            borderColor: '#7c3aed', backgroundColor: makeAreaGradient(canvas, 'rgba(124, 58, 237, 0.22)', 'rgba(124, 58, 237, 0.01)'), borderWidth: 3, fill: true, tension: 0.3, pointRadius: 4, pointBackgroundColor: '#7c3aed', pointBorderColor: '#fff', pointBorderWidth: 2,
          }],
        },
        options: { ...chartDefaults(), scales: { y: { min: 0, max: 100, ticks: { color: '#64748b', callback: v => v + '%' } } } },
      });
    }

    function setStudentMasteryKazanim(code) {
      studentMasteryKazanim = code;
      renderStudentMasteryChart();
    }

    // "4. Konu & Kazanım Analizi" kartı. 2026-11-10: varsayılan en son GENEL
    // Deneme (kazanım verisi olan); seçiciden başka bir deneme (genel ya da
    // kazanım) seçilebilir - yalnızca bu kart yeniden çizilir.
    function topicExamPicker(data) {
      const list = data.topicExams || [];
      if (!list.length) return '';
      const opt = (t) => `<option value="${t.examId}" ${t.examId === data.topicStatsExamId ? 'selected' : ''}>${escapeHtml(t.examName || '')}${t.subjectName ? ' · ' + escapeHtml(t.subjectName) : ''}${t.examDate ? ' (' + escapeHtml(String(t.examDate).slice(0, 10)) + ')' : ''}</option>`;
      const gen = list.filter(t => !t.mastery), mas = list.filter(t => t.mastery);
      return `<select class="form-control" data-topic-exam style="max-width:340px;font-size:13px">
        ${gen.length ? `<optgroup label="📘 Genel Denemeler">${gen.map(opt).join('')}</optgroup>` : ''}
        ${mas.length ? `<optgroup label="🎯 Kazanım Denemeleri">${mas.map(opt).join('')}</optgroup>` : ''}
      </select>`;
    }

    function topicsCardHtml(data) {
      const sid = data.student && data.student.id;
      const eid = data.topicStatsExamId;
      return `
          ${renderCumulativeTopicsHtml(data)}
          <div class="card${(data.cumulativeTopics && data.cumulativeTopics.all && data.cumulativeTopics.all.length) ? ' mt-2' : ''}">
            <div class="card-header" style="flex-wrap:wrap;gap:8px;display:flex;justify-content:space-between;align-items:center">
              <h4 class="card-title">🎯 Seçili Deneme: Kazanım ve Konu Başarıları</h4>
              <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
                ${topicExamPicker(data)}
                ${(sid && eid) ? `<button type="button" class="btn btn-secondary btn-sm tc-no-print" onclick="openStudentExamQuestionMap(${sid}, ${eid})">🔍 Soru-Soru İncele</button>` : ''}
              </div>
            </div>
            ${data.latestExamTopicStats && data.latestExamTopicStats.length ? `
            <div class="table-wrapper" style="margin-top:10px">
              <table class="simple-table">
                <thead>
                  <tr>
                    <th>Ders</th>
                    <th>Kazanım / Konu</th>
                    <th>Başarı Durumu</th>
                    <th>D / Y / B</th>
                    <th class="tc-no-print" style="text-align:right">Aksiyon</th>
                  </tr>
                </thead>
                <tbody>
                  ${data.latestExamTopicStats.map(t => {
                    const cls = t.successRate >= 80 ? 'net-up' : t.successRate >= 50 ? 'text-muted' : 'net-down';
                    const barColor = t.successRate >= 80 ? '#10b981' : t.successRate >= 50 ? '#f59e0b' : '#ef4444';
                    return `
                      <tr>
                        <td>${subjectPillHtml(t.subjectKey)}</td>
                        <td>${escapeHtml(t.kazanim)}</td>
                        <td>
                          <div style="display:flex;align-items:center;gap:10px">
                            <div style="width:100px;height:7px;background:rgba(255,255,255,0.08);border-radius:4px;overflow:hidden">
                              <div style="width:${t.successRate}%;height:100%;background:${barColor};border-radius:4px"></div>
                            </div>
                            <span class="${cls}" style="font-weight:700">%${t.successRate}</span>
                          </div>
                        </td>
                        <td>${t.correct} Doğru / ${t.wrong} Yanlış / ${t.blank} Boş</td>
                        <td class="tc-no-print" style="text-align:right">
                          ${t.successRate < 75 ? `<button type="button" class="sd-mini-act" data-assign-subj="${escapeHtml(t.subjectKey || '')}" data-assign-kaz="${escapeHtml(t.kazanim || '')}" onclick="assignKazanimFromBtn(this)">📋 Ödev Ata</button>` : '<span class="text-muted" style="font-size:11.5px">✓ İyi</span>'}
                        </td>
                      </tr>
                    `;
                  }).join('')}
                </tbody>
              </table>
            </div>` : '<p class="text-muted" style="padding:20px">Optik okuma / konu kazanım bilgisi içeren deneme bulunamadı.</p>'}
          </div>`;
    }

    async function changeTopicExam(examId) {
      const d = currentStudentDetailData;
      const host = document.getElementById('sd-topics-host');
      if (!d || !host || !d.student) return;
      host.style.opacity = '0.5';
      try {
        const res = await fetch(`/api/teacher/student/${d.student.id}?exam_id=${encodeURIComponent(examId)}`).then(r => r.json());
        if (res.error || currentStudentDetailData !== d) return;
        const view = { ...d, latestExamTopicStats: res.latestExamTopicStats, topicStatsExamId: res.topicStatsExamId, topicExams: res.topicExams };
        host.innerHTML = topicsCardHtml(view);
      } finally {
        host.style.opacity = '';
      }
    }

    // ---- Öğrenci Karnesi Faz 1 Yardımcıları ----
    function getNavigableStudents(className) {
      const list = Array.isArray(allStudents) ? allStudents : [];
      if (!list.length) return [];
      const sameClass = className ? list.filter(x => x.class_name === className) : [];
      const pool = sameClass.length ? sameClass : list;
      return [...pool].sort((a, b) => {
        const na = `${a.first_name || ''} ${a.last_name || ''}`.trim();
        const nb = `${b.first_name || ''} ${b.last_name || ''}`.trim();
        return na.localeCompare(nb, 'tr');
      });
    }

    function updateStudentPrevNextButtons(studentId, className) {
      const grp = document.getElementById('sd-prev-next-group');
      const prevBtn = document.getElementById('sd-prev-btn');
      const nextBtn = document.getElementById('sd-next-btn');
      const posEl = document.getElementById('sd-nav-pos');
      if (!grp || !prevBtn || !nextBtn || !posEl) return;
      const list = getNavigableStudents(className);
      const idx = list.findIndex(x => Number(x.id) === Number(studentId));
      if (idx < 0 || list.length < 2) {
        grp.style.display = 'none';
        return;
      }
      grp.style.display = 'inline-flex';
      prevBtn.disabled = idx <= 0;
      nextBtn.disabled = idx >= list.length - 1;
      posEl.textContent = `${idx + 1} / ${list.length}`;
    }

    function navigateRelativeStudent(delta) {
      const d = currentStudentDetailData;
      if (!d || !d.student) return;
      const list = getNavigableStudents(d.student.className);
      const idx = list.findIndex(x => Number(x.id) === Number(d.student.id));
      const target = list[idx + delta];
      if (!target) return;
      openStudentDetail(target.id, `${target.first_name || ''} ${target.last_name || ''}`.trim());
    }

    async function copyParentSummaryForCurrentStudent() {
      const d = currentStudentDetailData;
      if (!d || !d.student) return;
      const s = d.student;
      const gen = d.generalResults || [];
      const last = gen[0];
      const prev = gen[1];
      const lines = [
        `📊 EduPusula Öğrenci Gelişim Özeti — ${s.firstName} ${s.lastName} (${s.className || '-'})`,
      ];
      if (last) {
        const diff = prev ? Math.round((last.totalNet - prev.totalNet) * 100) / 100 : null;
        const diffTxt = diff == null ? '' : diff > 0 ? ` (+${diff} net yükseliş)` : diff < 0 ? ` (${diff} net değişim)` : ' (sabit)';
        lines.push(`• Son Deneme (${last.examName}): ${last.totalNet} Net${diffTxt}`);
      }
      if (d.averageNet != null) lines.push(`• Genel Ortalama: ${d.averageNet} Net (En yüksek: ${d.bestNet ?? '-'})`);
      if (d.strongestSubject) lines.push(`• Güçlü Ders: ${subjectName(d.strongestSubject)}`);
      if (d.weakestSubject) lines.push(`• Desteklenmesi Gereken Ders: ${subjectName(d.weakestSubject)}`);
      const weakTopic = (d.latestExamTopicStats || []).find(t => t.successRate < 60);
      if (weakTopic) lines.push(`• Bu Hafta Odak Kazanım: ${subjectName(weakTopic.subjectKey)} — ${weakTopic.kazanim} (%${weakTopic.successRate})`);
      if (d.assignmentSummary && d.assignmentSummary.total > 0) {
        lines.push(`• Ödev Takibi: ${d.assignmentSummary.submitted}/${d.assignmentSummary.total} ödev tamamlandı (%${d.assignmentSummary.completionRate}).`);
      }
      const text = lines.join('\n');
      try {
        await navigator.clipboard.writeText(text);
        if (typeof showToast === 'function') showToast('Veli özeti panoya kopyalandı.', 'success');
        else alert('Veli özeti panoya kopyalandı.');
      } catch (_) {
        prompt('Veli özetini kopyalayın:', text);
      }
    }

    function renderBranchSpotlightHtml(data) {
      const key = data.mySubject;
      if (!key || !data.subjectDetails || !data.subjectDetails[key]) return '';
      const stat = data.subjectDetails[key];
      const clsAvg = (data.classSubjectAverages && data.classSubjectAverages[key] != null) ? data.classSubjectAverages[key] : null;
      const diffCls = clsAvg != null ? Math.round((stat.latestNet - clsAvg) * 100) / 100 : null;
      const diffClsHtml = diffCls == null ? '-' : diffCls >= 0
        ? `<span class="net-up">+${diffCls} net</span>`
        : `<span class="net-down">${diffCls} net</span>`;
      const weakTopics = (data.latestExamTopicStats || [])
        .filter(t => t.subjectKey === key && t.successRate < 70)
        .slice(0, 2);
      return `
        <div class="sd-spotlight">
          <div class="sd-spotlight-head">
            <div class="sd-spotlight-title">📌 Sizin Dersiniz: ${escapeHtml(subjectName(key))}</div>
            <button type="button" class="tc-no-print btn btn-secondary btn-sm" onclick="switchStudentModalTab('growth'); setStudentTrendSubject('${escapeHtml(key)}');">📈 ${escapeHtml(subjectName(key))} Trendini Gör</button>
          </div>
          <div class="sd-spotlight-metrics">
            <div class="sd-sp-tile"><div class="l">Son Deneme Neti</div><div class="v">${stat.latestNet}</div></div>
            <div class="sd-sp-tile"><div class="l">Ders Ortalaması</div><div class="v">${stat.avgNet}</div></div>
            <div class="sd-sp-tile"><div class="l">Sınıf Ort. Farkı</div><div class="v">${diffClsHtml}</div></div>
            <div class="sd-sp-tile"><div class="l">Doğruluk Oranı</div><div class="v">%${stat.accuracyRate}</div></div>
          </div>
          ${weakTopics.length ? `
          <div class="sd-spotlight-weak">
            <strong>Öncelikli Kazanımlar:</strong>
            ${weakTopics.map(t => `<span class="sd-weak-chip">${escapeHtml(t.kazanim)} · %${t.successRate}</span>`).join('')}
          </div>` : ''}
        </div>`;
    }

    function renderAssignmentDisciplineHtml(data) {
      const a = data.assignmentSummary;
      if (!a || !a.total) {
        return `
          <div class="card mt-2">
            <div class="card-header"><h4 class="card-title">📋 Ödev &amp; Çalışma Disiplini</h4></div>
            <p class="text-muted" style="font-size:13px">Bu öğrencinin sınıfına atanmış aktif ödev bulunmuyor.</p>
          </div>`;
      }
      const gen = data.generalResults || [];
      const netDiff = (gen[0] && gen[1]) ? Math.round((gen[0].totalNet - gen[1].totalNet) * 100) / 100 : null;
      let corrHtml = '';
      if (a.pending >= 2 && netDiff != null && netDiff < -1) {
        corrHtml = `<div class="sd-corr-note">⚠️ Çaba-Sonuç Uyarısı: ${a.pending} bekleyen ödev var ve son denemede net ${netDiff} düştü. Ödev takibi önceliklendirilmeli.</div>`;
      } else if (a.completionRate >= 85 && (netDiff == null || netDiff >= 0)) {
        corrHtml = `<div class="sd-corr-note is-good">✅ Güçlü Disiplin: Ödev tamamlama %${a.completionRate}${a.avgAccuracy != null ? ` (ortalama ödev doğruluğu %${a.avgAccuracy})` : ''}.</div>`;
      }
      const statusBadge = (st) => st === 'done'
        ? '<span class="sd-status-pill is-done">✓ Tamamlandı</span>'
        : st === 'partial'
        ? '<span class="sd-status-pill is-partial">◐ Yarım</span>'
        : '<span class="sd-status-pill is-pending">⏳ Bekliyor</span>';

      return `
        <div class="card mt-2">
          <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
            <h4 class="card-title">📋 Ödev &amp; Çalışma Disiplini</h4>
            <span class="text-muted" style="font-size:12.5px">Tamamlanan: <b>${a.submitted}/${a.total}</b> (%${a.completionRate})${a.avgAccuracy != null ? ` · Ort. Doğruluk: <b>%${a.avgAccuracy}</b>` : ''}</span>
          </div>
          <div class="sd-assign-list">
            ${(a.recent || []).map(item => `
              <div class="sd-assign-row">
                <div>
                  <strong>${escapeHtml(item.title)}</strong>
                  <span class="text-muted" style="font-size:11.5px;margin-left:6px">${item.dueDate ? 'Son tarih: ' + escapeHtml(String(item.dueDate).slice(0, 10)) : ''}${item.questionCount ? ` · ${item.answered}/${item.questionCount} soru` : ''}</span>
                </div>
                <div style="display:flex;align-items:center;gap:8px">
                  ${item.accuracy != null ? `<span style="font-size:12px;font-weight:700;color:#0F766E">%${item.accuracy}</span>` : ''}
                  ${statusBadge(item.status)}
                </div>
              </div>
            `).join('')}
          </div>
          ${corrHtml}
        </div>`;
    }

    function renderExamStrategyHtml(data) {
      const st = data.examStrategy;
      if (!st || !st.latest) return '';
      const l = st.latest;
      const cls = l.profile === 'risky' ? 'is-risky' : l.profile === 'cautious' ? 'is-cautious' : 'is-balanced';
      const icon = l.profile === 'risky' ? '⚡' : l.profile === 'cautious' ? '⏱️' : '⚖️';
      return `
        <div class="card">
          <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
            <h4 class="card-title">🎯 Sınav Stratejisi &amp; Kayıp Net Analizi</h4>
            <span class="text-muted" style="font-size:12px">${escapeHtml(l.examName || 'Son Deneme')} (${st.penaltyDivisor} Yanlış = 1 Doğru)</span>
          </div>
          <div class="summary-tile-grid" style="margin-top:8px">
            <div class="summary-tile"><div class="label">Son Deneme D / Y / B</div><div class="value" style="font-size:17px">${l.correct}D · ${l.wrong}Y · ${l.blank}B</div></div>
            <div class="summary-tile"><div class="label">Yanlışların Götürdüğü Net</div><div class="value" style="color:#dc2626">-${l.lostNetByWrong} Net</div></div>
            <div class="summary-tile"><div class="label">Tüm Denemeler Kayıp Net</div><div class="value" style="color:#b91c1c">-${st.overall.lostNetByWrong} Net</div></div>
            ${l.dikkatCount > 0 ? `<div class="summary-tile"><div class="label">Dikkat Hataları Düzelse</div><div class="value" style="color:#16a34a">+${l.dikkatGainIfCorrect} Net</div></div>` : ''}
          </div>
          <div class="sd-strategy-banner ${cls}">
            <div><strong>${icon} ${escapeHtml(l.profileLabel)}:</strong> ${escapeHtml(l.profileNote)}</div>
          </div>
        </div>`;
    }

    function renderErrorMemoryDetailsHtml(em) {
      if (!em) return '';
      const cols = [
        { title: '🥇 Dikkat Hataları', color: '#b45309', items: em.dikkatHatalari || [], empty: 'Dikkat hatası grubunda kazanım yok.', canAssign: false },
        { title: '🥈 İşlem Hataları', color: '#1d4ed8', items: em.islemHatalari || [], empty: 'İşlem hatası grubunda kazanım yok.', canAssign: true },
        { title: '🥉 Konu Eksikliği', color: '#b91c1c', items: em.konuEksikligi || [], empty: 'Konu eksikliği grubunda kazanım yok.', canAssign: true },
      ];
      return `
        <div class="sd-err-groups">
          ${cols.map(col => `
            <div class="sd-err-col">
              <h5 style="color:${col.color}"><span>${col.title}</span><span>${col.items.length}</span></h5>
              ${col.items.length ? `
                <ul class="sd-err-list">
                  ${col.items.map(it => `
                    <li>
                      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:6px">
                        <span><strong>${escapeHtml(subjectName(it.subjectKey))}</strong> · ${escapeHtml(it.kazanim)}</span>
                        ${col.canAssign ? `<button type="button" class="sd-mini-act tc-no-print" data-assign-subj="${escapeHtml(it.subjectKey || '')}" data-assign-kaz="${escapeHtml(it.kazanim || '')}" onclick="assignKazanimFromBtn(this)">📋 Ödev</button>` : ''}
                      </div>
                      <div class="sd-err-meta">
                        <span>${it.historicalRate != null ? `Geçmiş başarı: %${it.historicalRate}` : 'İlk kez karşılaşıldı'}</span>
                        <span style="color:#dc2626;font-weight:700">Son: Yanlış</span>
                      </div>
                    </li>
                  `).join('')}
                </ul>` : `<p class="text-muted" style="font-size:12px;margin:0">${col.empty}</p>`}
            </div>
          `).join('')}
        </div>`;
    }

    // ---- Öğrenci Karnesi Faz 2: Tek Tık Ödev, Kümülatif Kazanım, Soru-Soru İnceleme, Hedef Simülatörü, Veli Rehberi ----
    function assignKazanimFromBtn(btn) {
      if (!btn) return;
      const subjectKey = btn.dataset.assignSubj || '';
      const kazanim = btn.dataset.assignKaz || '';
      const className = (currentStudentDetailData && currentStudentDetailData.student && currentStudentDetailData.student.className) || '';
      if (typeof window.openTargetedAssignmentFromKazanim === 'function') {
        closeListModal();
        window.openTargetedAssignmentFromKazanim({ className, subjectKey, kazanim });
      }
    }

    function renderCumulativeTopicsHtml(data) {
      const cum = data && data.cumulativeTopics;
      if (!cum || !cum.all || !cum.all.length) return '';
      const chronic = cum.chronic || [];
      const resolved = cum.resolved || [];
      const statusBadge = (st) => {
        if (st === 'chronic') return '<span class="sd-trend-tag is-chronic">🔴 Kronik</span>';
        if (st === 'resolved') return '<span class="sd-trend-tag is-resolved">🟢 Kapandı</span>';
        if (st === 'improving') return '<span class="sd-trend-tag is-improving">↗ Yükseliyor</span>';
        if (st === 'declining') return '<span class="sd-trend-tag is-declining">↘ Düşüyor</span>';
        return '<span class="sd-trend-tag is-stable">● Sabit</span>';
      };

      const topBoxes = (chronic.length || resolved.length) ? `
        <div class="sd-cum-grid">
          <div class="sd-cum-box is-chronic">
            <h5 style="color:#991B1B"><span>🔴 Kronik Zayıf Kazanımlar</span><span>${chronic.length}</span></h5>
            ${chronic.length ? chronic.slice(0, 5).map(c => `
              <div class="sd-cum-item">
                <div>
                  <strong>${escapeHtml(subjectName(c.subjectKey))}</strong> · ${escapeHtml(c.kazanim)}
                  <div class="text-muted" style="font-size:11px">${c.examCount} denemede genel %${c.overallRate} · Son: %${c.latestRate}</div>
                </div>
                <button type="button" class="sd-mini-act tc-no-print" data-assign-subj="${escapeHtml(c.subjectKey)}" data-assign-kaz="${escapeHtml(c.kazanim)}" onclick="assignKazanimFromBtn(this)">📋 Ödev</button>
              </div>
            `).join('') : '<p class="text-muted" style="font-size:12px;margin:0">Üst üste tekrarlayan kronik kazanım yok 🎉</p>'}
          </div>
          <div class="sd-cum-box is-resolved">
            <h5 style="color:#166534"><span>🟢 Kapanan Açıklar (Gelişim)</span><span>${resolved.length}</span></h5>
            ${resolved.length ? resolved.slice(0, 5).map(r => `
              <div class="sd-cum-item">
                <div>
                  <strong>${escapeHtml(subjectName(r.subjectKey))}</strong> · ${escapeHtml(r.kazanim)}
                  <div class="text-muted" style="font-size:11px">%${r.firstRate} → %${r.latestRate} (${r.examCount} deneme)</div>
                </div>
                <span class="sd-trend-tag is-resolved">+${r.delta} puan</span>
              </div>
            `).join('') : '<p class="text-muted" style="font-size:12px;margin:0">Birden fazla denemede zayıftan %80+ seviyesine çıkan kazanım olduğunda burada görünür.</p>'}
          </div>
        </div>` : '';

      const multiExam = cum.all.filter(x => x.examCount >= 2);
      const listToShow = multiExam.length ? multiExam.slice(0, 20) : cum.all.slice(0, 15);
      return `
        <div class="card">
          <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
            <h4 class="card-title">📊 Dönemlik Kümülatif Kazanım Matrisi</h4>
            <span class="text-muted" style="font-size:12px">${cum.all.length} kazanım izleniyor${multiExam.length ? ` · ${multiExam.length} kazanım 2+ denemede ölçüldü` : ''}</span>
          </div>
          ${topBoxes}
          <div class="table-wrapper">
            <table class="simple-table">
              <thead>
                <tr>
                  <th>Ders</th>
                  <th>Kazanım</th>
                  <th>Deneme</th>
                  <th>İlk → Son</th>
                  <th>Genel %</th>
                  <th>Durum</th>
                  <th class="tc-no-print" style="text-align:right">Aksiyon</th>
                </tr>
              </thead>
              <tbody>
                ${listToShow.map(item => `
                  <tr>
                    <td>${subjectPillHtml(item.subjectKey)}</td>
                    <td>${escapeHtml(item.kazanim)}</td>
                    <td>${item.examCount}</td>
                    <td style="white-space:nowrap">%${item.firstRate} → <b>%${item.latestRate}</b></td>
                    <td style="font-weight:700;color:${item.overallRate >= 80 ? '#16a34a' : item.overallRate >= 50 ? '#d97706' : '#dc2626'}">%${item.overallRate}</td>
                    <td>${statusBadge(item.status)}</td>
                    <td class="tc-no-print" style="text-align:right">
                      ${item.overallRate < 75 ? `<button type="button" class="sd-mini-act" data-assign-subj="${escapeHtml(item.subjectKey)}" data-assign-kaz="${escapeHtml(item.kazanim)}" onclick="assignKazanimFromBtn(this)">📋 Ödev Ata</button>` : '<span class="text-muted" style="font-size:11.5px">✓</span>'}
                    </td>
                  </tr>
                `).join('')}
              </tbody>
            </table>
          </div>
        </div>`;
    }

    let currentQuestionMapCache = null;

    async function openStudentExamQuestionMap(studentId, examId) {
      if (!studentId || !examId) return;
      const overlay = document.getElementById('list-modal-overlay');
      const titleEl = document.getElementById('list-modal-title');
      const bodyEl = document.getElementById('list-modal-body');
      if (!overlay || !titleEl || !bodyEl) return;
      const sName = (currentStudentDetailData && currentStudentDetailData.student)
        ? `${currentStudentDetailData.student.firstName} ${currentStudentDetailData.student.lastName}` : 'Öğrenci';
      titleEl.textContent = `🔍 Soru-Soru İnceleme · ${sName}`;
      bodyEl.innerHTML = '<p class="text-muted" style="padding:24px;text-align:center">Soru haritası yükleniyor...</p>';
      overlay.classList.add('active');
      document.body.style.overflow = 'hidden';
      try {
        const res = await fetch(`/api/teacher/student/${studentId}/exam/${examId}/questions`);
        const d = await res.json();
        if (!res.ok || d.error) {
          bodyEl.innerHTML = `<p class="text-muted" style="padding:20px">${escapeHtml(d.error || 'Soru verisi alınamadı.')}</p>`;
          return;
        }
        currentQuestionMapCache = d;
        titleEl.textContent = `🔍 ${d.examName} · Soru-Soru İnceleme`;
        renderQuestionMapModalBody(d, 'all');
      } catch (err) {
        bodyEl.innerHTML = `<p class="text-muted" style="padding:20px">Bağlantı hatası: ${escapeHtml(err.message || '')}</p>`;
      }
    }

    function renderQuestionMapModalBody(d, filterMode) {
      const bodyEl = document.getElementById('list-modal-body');
      if (!bodyEl || !d) return;
      if (!d.hasAnswers) {
        bodyEl.innerHTML = '<p class="text-muted" style="padding:24px;text-align:center">Bu deneme için soru bazlı optik cevap kaydı bulunmuyor (yalnızca toplam D/Y/B girilmiş).</p>';
        return;
      }
      const mode = filterMode || 'all';
      const easyLosses = [];
      (d.subjects || []).forEach(sub => {
        (sub.questions || []).forEach(q => {
          if (q.easyLoss) easyLosses.push({ subjectKey: sub.subjectKey, ...q });
        });
      });

      const subjHtml = (d.subjects || []).map(sub => {
        const qs = (sub.questions || []).filter(q => {
          if (mode === 'easy') return q.easyLoss;
          if (mode === 'miss') return q.status !== 'D';
          return true;
        });
        if (!qs.length) return '';
        return `
          <div class="sd-qmap-subj">
            <h5>${escapeHtml(subjectName(sub.subjectKey))} (${qs.length} soru)</h5>
            <div class="sd-qmap-cells">
              ${qs.map(q => {
                const tip = `${subjectName(sub.subjectKey)} Soru ${q.no}: ${q.status === 'D' ? 'Doğru' : q.status === 'Y' ? 'Yanlış' : 'Boş'}`
                  + (q.kazanim ? ` · ${q.kazanim}` : '')
                  + (q.classCorrectRate != null ? ` · Sınıf doğru: %${q.classCorrectRate}` : '');
                return `
                  <div class="sd-q-cell is-${q.status}${q.easyLoss ? ' is-easy-loss' : ''}" title="${escapeHtml(tip)}">
                    ${q.easyLoss ? '<span class="q-bolt" title="Kolay Soru Kaybı: Sınıfın %70+ doğru yaptığı soru">⚡</span>' : ''}
                    <span>${q.no}</span>
                    <small>${q.status}${q.classCorrectRate != null ? ` · %${q.classCorrectRate}` : ''}</small>
                  </div>`;
              }).join('')}
            </div>
          </div>`;
      }).filter(Boolean).join('');

      const lossListHtml = easyLosses.length ? `
        <div style="margin-top:14px;padding-top:12px;border-top:1px solid #E2E8F0">
          <h5 style="margin:0 0 8px;font-size:13.5px;color:#92400E">⚡ Kolay Soru Kayıpları (Sınıfın %70+ doğru yaptığı, öğrencinin kaçırdığı sorular)</h5>
          <div class="sd-q-loss-list">
            ${easyLosses.slice(0, 12).map(q => `
              <div class="sd-q-loss-item">
                <div>
                  <strong>${escapeHtml(subjectName(q.subjectKey))} · Soru ${q.no}</strong>
                  <span style="margin-left:6px;color:#B91C1C;font-weight:700">${q.status === 'Y' ? 'Yanlış' : 'Boş'}</span>
                  <span class="text-muted" style="margin-left:6px">Sınıf doğru: <b>%${q.classCorrectRate}</b></span>
                  ${q.kazanim ? `<div class="text-muted" style="font-size:11.5px;margin-top:2px">${escapeHtml(q.kazanim)}</div>` : ''}
                </div>
                ${q.kazanim ? `<button type="button" class="sd-mini-act" data-assign-subj="${escapeHtml(q.subjectKey)}" data-assign-kaz="${escapeHtml(q.kazanim)}" onclick="assignKazanimFromBtn(this)">📋 Ödev Ata</button>` : ''}
              </div>
            `).join('')}
          </div>
        </div>` : '';

      bodyEl.innerHTML = `
        <div class="sd-qmap-summary">
          <div class="sd-qmap-pills">
            <span class="sd-status-pill is-done">✓ ${d.correctCount} Doğru</span>
            <span class="sd-status-pill is-pending">✕ ${d.wrongCount} Yanlış</span>
            <span class="sd-trend-tag is-stable">○ ${d.blankCount} Boş</span>
            <span class="sd-status-pill is-partial">⚡ ${d.easyLossCount} Kolay Kayıp</span>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap">
            <button type="button" class="btn ${mode === 'all' ? 'btn-primary' : 'btn-secondary'} btn-sm" onclick="renderQuestionMapModalBody(currentQuestionMapCache, 'all')">Tümü</button>
            <button type="button" class="btn ${mode === 'miss' ? 'btn-primary' : 'btn-secondary'} btn-sm" onclick="renderQuestionMapModalBody(currentQuestionMapCache, 'miss')">Yanlış &amp; Boş</button>
            <button type="button" class="btn ${mode === 'easy' ? 'btn-primary' : 'btn-secondary'} btn-sm" onclick="renderQuestionMapModalBody(currentQuestionMapCache, 'easy')">⚡ Kolay Kayıplar (${d.easyLossCount})</button>
          </div>
        </div>
        ${subjHtml || '<p class="text-muted" style="padding:16px;text-align:center">Bu filtrede gösterilecek soru yok 🎉</p>'}
        ${lossListHtml}
      `;
    }

    const LGS_SIM_WEIGHTS = { turkce: 4, matematik: 4, fen: 4, inkilap: 1, sosyal: 1, din: 1, ingilizce: 1 };

    function renderGoalSimulatorHtml(data) {
      const gen = data && data.generalResults;
      const last = gen && gen[0];
      if (!last || !last.subjects || !Object.keys(last.subjects).length) return '';
      const keys = Object.keys(last.subjects).sort((a, b) => {
        const ia = EH_SUBJECT_ORDER.indexOf(a), ib = EH_SUBJECT_ORDER.indexOf(b);
        return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
      });
      const rows = keys.map(k => {
        const sub = last.subjects[k] || {};
        const curNet = Math.round((sub.net || 0) * 100) / 100;
        const maxQ = (sub.correct || 0) + (sub.wrong || 0) + (sub.blank || 0) || (['turkce', 'matematik', 'fen'].includes(k) ? 20 : 10);
        const maxAdd = Math.max(0, Math.floor((maxQ - curNet) * 2) / 2);
        return { key: k, curNet, maxQ, maxAdd };
      });
      return `
        <div class="card mt-2 tc-no-print">
          <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
            <h4 class="card-title">🎚️ Hedef &amp; "Ne Olursa?" Net Simülatörü</h4>
            <span class="text-muted" style="font-size:12px">Baz deneme: ${escapeHtml(last.examName)} (${last.totalNet} net)</span>
          </div>
          <p class="text-muted" style="font-size:12.5px;margin:4px 0 0">Veli görüşmesinde veya koçluk seansında ders bazlı net artışının toplam nete ve sınıf sırasına etkisini canlı görün.</p>
          <div class="sd-sim-presets">
            <button type="button" class="btn btn-secondary btn-sm" onclick="applyGoalSimPreset('plus3')">+3 Net Hedefi</button>
            <button type="button" class="btn btn-secondary btn-sm" onclick="applyGoalSimPreset('plus5')">+5 Net Hedefi</button>
            <button type="button" class="btn btn-secondary btn-sm" onclick="applyGoalSimPreset('beatClass')">Sınıf Ortalamasını Geç</button>
            <button type="button" class="btn btn-secondary btn-sm" onclick="applyGoalSimPreset('reset')">Sıfırla</button>
          </div>
          <div class="sd-sim-grid" id="sd-sim-sliders">
            ${rows.map(r => `
              <div class="sd-sim-row">
                <div class="sd-sim-row-head">
                  <span>${escapeHtml(subjectName(r.key))}</span>
                  <span id="sd-sim-val-${escapeHtml(r.key)}" style="color:#0F766E">${r.curNet} net (+0)</span>
                </div>
                <input type="range" min="0" max="${r.maxAdd}" step="0.5" value="0" data-sim-subj="${escapeHtml(r.key)}" data-sim-base="${r.curNet}" data-sim-max="${r.maxAdd}" oninput="updateGoalSimulator()">
              </div>
            `).join('')}
          </div>
          <div class="sd-sim-result" id="sd-sim-result"></div>
        </div>`;
    }

    function updateGoalSimulator() {
      const host = document.getElementById('sd-sim-sliders');
      const out = document.getElementById('sd-sim-result');
      const d = currentStudentDetailData;
      if (!host || !out || !d) return;
      const last = (d.generalResults || [])[0];
      if (!last) return;

      let baseTotal = Number(last.totalNet || 0);
      let addTotal = 0;
      let weightedGain = 0;
      host.querySelectorAll('input[data-sim-subj]').forEach(inp => {
        const k = inp.dataset.simSubj;
        const base = parseFloat(inp.dataset.simBase || '0');
        const add = parseFloat(inp.value || '0');
        addTotal += add;
        weightedGain += add * (LGS_SIM_WEIGHTS[k] || 2);
        const lbl = document.getElementById(`sd-sim-val-${k}`);
        if (lbl) lbl.textContent = `${Math.round((base + add) * 100) / 100} net (${add > 0 ? '+' + add : '+0'})`;
      });
      const simTotal = Math.round((baseTotal + addTotal) * 100) / 100;
      const addRound = Math.round(addTotal * 100) / 100;

      // Sınıf sırası simülasyonu
      const clsNets = Array.isArray(d.classLatestNets) ? d.classLatestNets : [];
      const curRank = d.classRank ? d.classRank.rank : null;
      let simRankHtml = '-';
      if (clsNets.length) {
        // Kendi eski netini çıkarıp simüle edilmiş netle sırala
        const others = [...clsNets];
        const selfIdx = others.findIndex(n => Math.abs(n - baseTotal) < 0.011);
        if (selfIdx >= 0) others.splice(selfIdx, 1);
        const simRank = others.filter(n => n > simTotal).length + 1;
        const jump = curRank != null ? (curRank - simRank) : 0;
        simRankHtml = `${simRank}. / ${clsNets.length}` + (jump > 0 ? ` <small style="color:#6EE7B7">(▲ ${jump} sıra)</small>` : '');
      }
      // Tahmini LGS puan etkisi (~1.35 * ağırlıklı net artışı, standart 270 ağırlık -> ~365 puan aralığı)
      const estLgsGain = Math.round(weightedGain * 1.35 * 10) / 10;

      out.innerHTML = `
        <div class="sd-sim-kpi"><div class="l">Simüle Toplam Net</div><div class="v">${simTotal} <small style="font-size:13px;color:#6EE7B7">${addRound > 0 ? '(+' + addRound + ')' : ''}</small></div></div>
        <div class="sd-sim-kpi"><div class="l">Tahmini Sınıf Sırası</div><div class="v">${simRankHtml}</div></div>
        <div class="sd-sim-kpi"><div class="l">Tahmini LGS Puan Etkisi</div><div class="v">${estLgsGain > 0 ? '+' + estLgsGain + ' puan' : '0 puan'}</div></div>
      `;
    }

    function applyGoalSimPreset(mode) {
      const host = document.getElementById('sd-sim-sliders');
      const d = currentStudentDetailData;
      if (!host || !d) return;
      const inputs = [...host.querySelectorAll('input[data-sim-subj]')];
      inputs.forEach(i => { i.value = 0; });
      if (mode === 'plus3' || mode === 'plus5') {
        let rem = mode === 'plus3' ? 3 : 5;
        // Ana derslerden başlayarak dağıt
        const ordered = [...inputs].sort((a, b) => (LGS_SIM_WEIGHTS[b.dataset.simSubj] || 1) - (LGS_SIM_WEIGHTS[a.dataset.simSubj] || 1));
        while (rem > 0.01) {
          let moved = false;
          for (const inp of ordered) {
            if (rem <= 0.01) break;
            const cur = parseFloat(inp.value), mx = parseFloat(inp.dataset.simMax || '0');
            if (cur + 0.5 <= mx) { inp.value = cur + 0.5; rem -= 0.5; moved = true; }
          }
          if (!moved) break;
        }
      } else if (mode === 'beatClass') {
        const avgs = d.classSubjectAverages || {};
        inputs.forEach(inp => {
          const k = inp.dataset.simSubj;
          const base = parseFloat(inp.dataset.simBase || '0');
          const mx = parseFloat(inp.dataset.simMax || '0');
          const target = avgs[k];
          if (target != null && target > base) {
            const need = Math.min(mx, Math.ceil((target - base) * 2) / 2);
            inp.value = need;
          }
        });
      }
      updateGoalSimulator();
    }

    function renderParentMeetingGuideHtml(data) {
      const gen = data.generalResults || [];
      const last = gen[0], prev = gen[1];
      const praise = [], focus = [], home = [];

      if (data.strongestSubject) praise.push(`<strong>${escapeHtml(subjectName(data.strongestSubject))}</strong> dersinde istikrarlı ve güçlü performans sergiliyor.`);
      if (last && prev && last.totalNet > prev.totalNet) {
        praise.push(`Son denemede netini <strong>+${Math.round((last.totalNet - prev.totalNet) * 100) / 100}</strong> artırarak ivme yakaladı.`);
      }
      const resolved = (data.cumulativeTopics && data.cumulativeTopics.resolved) || [];
      if (resolved.length) praise.push(`<strong>${escapeHtml(resolved[0].kazanim)}</strong> kazanımında açığını kapattı (%${resolved[0].firstRate} → %${resolved[0].latestRate}).`);
      if (data.assignmentSummary && data.assignmentSummary.completionRate >= 80) {
        praise.push(`Ödev tamamlama oranı <strong>%${data.assignmentSummary.completionRate}</strong> ile disiplinli ilerliyor.`);
      }
      if (!praise.length) praise.push('Denemelere düzenli katılım gösteriyor; temel çalışma rutini desteklenmeli.');

      const chronic = (data.cumulativeTopics && data.cumulativeTopics.chronic) || [];
      if (chronic.length) {
        chronic.slice(0, 2).forEach(c => focus.push(`<strong>${escapeHtml(subjectName(c.subjectKey))} — ${escapeHtml(c.kazanim)}</strong> (kronik açık: %${c.overallRate}).`));
      } else if (data.weakestSubject) {
        focus.push(`<strong>${escapeHtml(subjectName(data.weakestSubject))}</strong> dersinde temel konu pekiştirmesi öncelikli.`);
      }
      if (data.examStrategy && data.examStrategy.latest && data.examStrategy.latest.lostNetByWrong >= 2) {
        focus.push(`Yanlışlar son denemede <strong>-${data.examStrategy.latest.lostNetByWrong} net</strong> götürdü (${escapeHtml(data.examStrategy.latest.profileLabel)}).`);
      }
      if (data.assignmentSummary && data.assignmentSummary.pending >= 1) {
        focus.push(`Tamamlanmamış <strong>${data.assignmentSummary.pending} aktif ödev</strong> bulunuyor.`);
      }
      if (!focus.length) focus.push('Mevcut başarı seviyesini korumak için zorluk düzeyi yüksek yeni nesil sorulara geçilebilir.');

      if (data.examStrategy && data.examStrategy.latest && data.examStrategy.latest.profile === 'risky') {
        home.push('Evde test çözerken emin olmadığı soruları boş bırakıp sonra dönme alışkanlığı kazandırılabilir.');
      } else if (data.examStrategy && data.examStrategy.latest && data.examStrategy.latest.profile === 'cautious') {
        home.push('Süre tutarak (20 dk bloklar halinde) soru çözme pratiği hızını artıracaktır.');
      } else {
        home.push('Haftada en az 2 gün deneme yanlışlarını yeniden çözme (hata defteri) rutini önerilir.');
      }
      if (data.weakestSubject) {
        home.push(`Haftalık planda <strong>${escapeHtml(subjectName(data.weakestSubject))}</strong> için günde 15–20 soruluk sabit bir çalışma bloğu ayrılabilir.`);
      }

      return `
        <div class="card mt-2">
          <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
            <h4 class="card-title">🤝 Veli Görüşme Rehberi (30 Saniyelik Özet)</h4>
            <span class="text-muted" style="font-size:12px">A4 yazdırma modunda otomatik yer alır</span>
          </div>
          <div class="sd-guide-grid">
            <div class="sd-guide-col" style="border-top:3px solid #16A34A">
              <h5 style="color:#166534">🌟 Övgü &amp; Güçlü Yönler</h5>
              <ul>${praise.map(x => `<li>${x}</li>`).join('')}</ul>
            </div>
            <div class="sd-guide-col" style="border-top:3px solid #DC2626">
              <h5 style="color:#991B1B">🎯 Öncelikli Odak Alanları</h5>
              <ul>${focus.map(x => `<li>${x}</li>`).join('')}</ul>
            </div>
            <div class="sd-guide-col" style="border-top:3px solid #0284C7">
              <h5 style="color:#075985">🏠 Evde Destek Adımları</h5>
              <ul>${home.map(x => `<li>${x}</li>`).join('')}</ul>
            </div>
          </div>
        </div>`;
    }

    function setStudentTrendSubject(subjectKey) {
      studentTrendSubject = subjectKey || 'ALL';
      const sel = document.getElementById('sd-trend-subject-select');
      if (sel && sel.value !== studentTrendSubject) sel.value = studentTrendSubject;
      renderStudentTrendChart(studentTrendSubject);
    }

    function renderStudentTrendChart(subjectKey) {
      const data = currentStudentDetailData;
      const trendCanvas = document.getElementById('student-trend-chart');
      if (!trendCanvas || !data) return;
      if (studentTrendChart) { studentTrendChart.destroy(); studentTrendChart = null; }

      const genChrono = [...(data.generalResults || [])].reverse();
      if (!genChrono.length) {
        trendCanvas.closest('.chart-box').innerHTML = '<p class="text-muted" style="padding:20px;text-align:center">Grafik için en az 1 deneme sonucu gerekir.</p>';
        return;
      }

      const key = subjectKey || 'ALL';
      const benchmarks = data.examBenchmarks || {};
      const labels = genChrono.map(r => r.examName);
      const s = data.student || {};

      const studentSeries = genChrono.map(r => {
        if (key === 'ALL') return r.totalNet;
        const sub = (r.subjects || {})[key];
        return sub ? (sub.net ?? 0) : null;
      });
      const classSeries = genChrono.map(r => {
        const bm = benchmarks[String(r.examId)];
        if (!bm) return null;
        return key === 'ALL' ? bm.classAvgNet : (bm.classSubjectAvgs ? bm.classSubjectAvgs[key] ?? null : null);
      });
      const schoolSeries = genChrono.map(r => {
        const bm = benchmarks[String(r.examId)];
        if (!bm) return null;
        return key === 'ALL' ? bm.schoolAvgNet : (bm.schoolSubjectAvgs ? bm.schoolSubjectAvgs[key] ?? null : null);
      });

      const labelSuffix = key === 'ALL' ? 'Toplam Net' : `${subjectName(key)} Net`;
      const datasets = [{
        label: `${s.firstName || ''} ${s.lastName || ''} (${labelSuffix})`.trim(),
        data: studentSeries,
        borderColor: '#0D9488',
        backgroundColor: makeAreaGradient(trendCanvas, 'rgba(13, 148, 136, 0.24)', 'rgba(13, 148, 136, 0.01)'),
        borderWidth: 3,
        fill: true,
        tension: 0.35,
        spanGaps: true,
        pointRadius: 5,
        pointHoverRadius: 7,
        pointBackgroundColor: '#0D9488',
        pointBorderColor: '#fff',
        pointBorderWidth: 2,
      }];

      if (classSeries.some(v => v != null)) {
        datasets.push({
          label: 'Sınıf Ortalaması',
          data: classSeries,
          borderColor: '#38bdf8',
          borderWidth: 2,
          borderDash: [5, 5],
          tension: 0.35,
          spanGaps: true,
          pointRadius: 3,
          pointBackgroundColor: '#38bdf8',
        });
      }
      if (schoolSeries.some(v => v != null)) {
        datasets.push({
          label: 'Okul (Kademe) Ortalaması',
          data: schoolSeries,
          borderColor: '#a855f7',
          borderWidth: 2,
          borderDash: [2, 4],
          tension: 0.35,
          spanGaps: true,
          pointRadius: 3,
          pointBackgroundColor: '#a855f7',
        });
      }

      studentTrendChart = new Chart(trendCanvas, {
        type: 'line',
        data: { labels, datasets },
        options: chartDefaults(),
      });
    }

    function renderStudentRankChart(data) {
      const canvas = document.getElementById('student-rank-chart');
      if (!canvas || !data) return;
      if (studentRankChart) { studentRankChart.destroy(); studentRankChart = null; }
      const genChrono = [...(data.generalResults || [])].reverse();
      const ranks = data.examRanks || {};
      const classSeries = genChrono.map(r => (ranks[String(r.examId)] && ranks[String(r.examId)].class) ? ranks[String(r.examId)].class.rank : null);
      const schoolSeries = genChrono.map(r => (ranks[String(r.examId)] && ranks[String(r.examId)].school) ? ranks[String(r.examId)].school.rank : null);
      if (!classSeries.some(v => v != null) && !schoolSeries.some(v => v != null)) return;

      const datasets = [];
      if (classSeries.some(v => v != null)) {
        datasets.push({
          label: 'Sınıf Sırası',
          data: classSeries,
          borderColor: '#0F766E',
          backgroundColor: 'rgba(15,118,110,0.12)',
          borderWidth: 2.5,
          tension: 0.3,
          spanGaps: true,
          pointRadius: 4,
          pointBackgroundColor: '#0F766E',
        });
      }
      if (schoolSeries.some(v => v != null)) {
        datasets.push({
          label: 'Okul (Kademe) Sırası',
          data: schoolSeries,
          borderColor: '#f59e0b',
          borderWidth: 2,
          borderDash: [5, 4],
          tension: 0.3,
          spanGaps: true,
          pointRadius: 4,
          pointBackgroundColor: '#f59e0b',
        });
      }

      const defs = chartDefaults();
      studentRankChart = new Chart(canvas, {
        type: 'line',
        data: { labels: genChrono.map(r => r.examName), datasets },
        options: {
          ...defs,
          scales: {
            ...defs.scales,
            y: {
              ...defs.scales.y,
              reverse: true,
              min: 1,
              ticks: { color: '#64748B', stepSize: 1, callback: v => `${v}.` },
            },
          },
        },
      });
    }

    // Öğrenci detayı ayrı bir sayfa (#page-student-detail) - önceden modaldı,
    // telefon/tablette dar kaldığı için tam sayfaya taşındı. Geri tuşu
    // açıldığı sayfaya döner (NavHistory).
    async function openStudentDetail(studentId, studentName) {
      const current = activePageKey();
      if (current !== 'student-detail') studentDetailReturnPage = current;
      const returnTitle = (PAGE_TITLES[studentDetailReturnPage] || ['Geri'])[0];
      document.getElementById('student-detail-back').textContent = `← ${returnTitle}`;
      destroyStudentCharts();
      document.body.classList.add('student-detail-open');
      showPage('student-detail', { studentId, studentName: studentName || '' });
      window.scrollTo(0, 0);
      const body = document.getElementById('student-detail-body');
      body.innerHTML = '<p class="text-muted" style="padding:40px;text-align:center">Öğrenci detayları yükleniyor...</p>';

      const requestSeq = ++studentDetailRequestSeq;
      const data = await fetch(`/api/teacher/student/${studentId}`).then(r => r.json());
      // Bu arada başka öğrenci açıldıysa ya da sayfadan çıkıldıysa çizme
      if (requestSeq !== studentDetailRequestSeq || activePageKey() !== 'student-detail') return;
      if (data.error) {
        body.innerHTML = `<div class="card" style="padding:20px;text-align:center"><p class="text-muted">${escapeHtml(data.error)}</p></div>`;
        return;
      }

      currentStudentDetailData = data;
      const s = data.student;
      if (typeof setSubjectGradeContext === 'function') setSubjectGradeContext(s.className || s.class_name || null); // 5-7: Sosyal Bilgiler
      updateStudentPrevNextButtons(s.id, s.className);
      studentTrendSubject = 'ALL';
      const results = data.results || [];
      // Genel Deneme (Kazanım Denemesi/OMR HARİÇ) - özet kartları ve "Tüm
      // Deneme Geçmişi" tablosu karışmasın diye sunucunun ayrı döndürdüğü
      // generalResults kullanılır (bkz. Faz 1: Genel Deneme/Kazanım
      // Denemesi ayrımı). Kazanım Denemeleri Optik Okuma sekmesinden
      // incelenir.
      const generalResults = data.generalResults || results.filter(r => r.examType !== 'optik_kamera');
      const last = generalResults[0];
      const prev = generalResults[1];
      // Kazanım Denemeleri (Optik Okuma) - ayrı sekmede, Genel'le karışmaz
      const masteryResults = results.filter(r => r.examType === 'optik_kamera');
      studentMasteryResults = masteryResults;
      studentMasteryTrend = data.masteryTrend || [];
      studentMasteryKazanim = studentMasteryTrend.length ? studentMasteryTrend[0].kazanimKodu : null;
      studentMasterySubject = 'ALL';

      let changeHtml = '<span class="net-neutral">➖</span>';
      let heroDeltaHtml = '';
      if (last && prev) {
        const diff = Math.round((last.totalNet - prev.totalNet) * 100) / 100;
        changeHtml = diff === 0 ? 'Değişim yok'
          : diff > 0 ? `<span class="net-up">▲ +${diff} net</span>` : `<span class="net-down">▼ ${diff} net</span>`;
        heroDeltaHtml = diff === 0 ? '<div class="sd-hero-sub">Sabit</div>'
          : diff > 0 ? `<div class="sd-hero-sub" style="color:#6EE7B7">▲ +${diff} net</div>`
          : `<div class="sd-hero-sub" style="color:#FCA5A5">▼ ${diff} net</div>`;
      }

      const initials = getInitials(s.firstName, s.lastName);
      const avatarGradient = getAvatarGradient(s.id);

      let rankText = data.classRank ? `🏆 Sınıf ${data.classRank.rank}.sı (${data.classRank.classSize} Öğrenci Arasında)` : 'Kayıtlı Öğrenci';
      const parentSt = data.parentStatus || { linked: false, count: 0 };
      const parentPillHtml = parentSt.linked
        ? `<span class="sd-parent-pill is-linked" title="${escapeHtml((parentSt.names || []).join(', '))}">👨‍👩‍👦 Veli Bağlı</span>`
        : `<span class="sd-parent-pill is-missing">⚠️ Veli Kaydı Yok</span>`;
      const assignSum = data.assignmentSummary || { total: 0, submitted: 0, completionRate: null };
      const assignTileVal = assignSum.total > 0
        ? `%${assignSum.completionRate} <small style="font-size:12px;color:var(--tc-muted)">(${assignSum.submitted}/${assignSum.total})</small>`
        : '<span class="text-muted" style="font-size:13px">Ödev yok</span>';
      const stability = data.examStrategy && data.examStrategy.stability;
      const stabilityPillHtml = stability
        ? `<span class="sd-stab-pill is-${stability.level}" title="Son ${stability.examCount} denemenin net standart sapması: ±${stability.stdDev}">📊 ${escapeHtml(stability.label)} (±${stability.stdDev} net)</span>`
        : '';
      const trendSubjectKeys = [...new Set(generalResults.flatMap(r => Object.keys(r.subjects || {})))]
        .sort((a, b) => {
          const ia = EH_SUBJECT_ORDER.indexOf(a), ib = EH_SUBJECT_ORDER.indexOf(b);
          return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
        });
      const hasAnyRanks = generalResults.some(r => {
        const rk = (data.examRanks || {})[String(r.examId)];
        return rk && (rk.class || rk.school);
      });
      const todayStr = new Date().toLocaleDateString('tr-TR', { day: 'numeric', month: 'long', year: 'numeric' });
      const mySubjKey = data.mySubject || null;

      let html = `
        <!-- Yazdırma / A4 Veli Görüşme Raporu Üst Başlığı -->
        <div class="tc-print-header">
          <div>
            <strong style="font-size:18px;color:#0B1530">EduPusula · Veli Görüşme ve Öğrenci Gelişim Raporu</strong>
            <div style="font-size:12.5px;color:#475569;margin-top:2px">${escapeHtml(s.firstName + ' ' + s.lastName)} · Sınıf: ${escapeHtml(s.className || '-')} · No: ${escapeHtml(s.schoolNumber || '-')}</div>
          </div>
          <div style="text-align:right;font-size:12px;color:#475569">
            <div>Tarih: ${todayStr}</div>
            <div>Öğretmen: ${escapeHtml((currentMe && currentMe.displayName) || '')}</div>
          </div>
        </div>

        <!-- Öğrenci Üst Profil Bannerı -->
        <div class="modal-student-hero">
          <div class="hero-profile">
            <div class="hero-avatar">${initials}</div>
            <div class="hero-info">
              <h2>${escapeHtml(s.firstName + ' ' + s.lastName)}</h2>
              <div class="hero-meta">
                <span class="hero-badge-pill">No: ${s.schoolNumber || '-'}</span>
                <span>${escapeHtml(s.className || (overviewData && overviewData.className) || '')}</span>
                <span>•</span>
                <span style="color:#FDE68A;font-weight:700">${rankText}</span>
                ${parentPillHtml}
              </div>
            </div>
          </div>

          <div class="hero-metrics">
            <div class="hero-metric-tile">
              <div class="label">Son Deneme Neti</div>
              <div class="value">${last ? last.totalNet : '-'}</div>
              ${heroDeltaHtml}
            </div>
            <div class="hero-metric-tile">
              <div class="label">Ortalama Net</div>
              <div class="value">${data.averageNet != null ? data.averageNet : '-'}</div>
            </div>
            <div class="hero-metric-tile">
              <div class="label">En Yüksek Net</div>
              <div class="value">${data.bestNet != null ? data.bestNet : '-'}</div>
            </div>
            <div class="hero-metric-tile">
              <div class="label">Pusula Skoru</div>
              <div class="value">${(data.scoreBreakdown && data.scoreBreakdown.overall != null) ? data.scoreBreakdown.overall + '/100' : '-'}</div>
            </div>
          </div>
        </div>

        <div class="tc-no-print" style="display:flex;justify-content:flex-end;align-items:center;gap:6px;flex-wrap:wrap;margin:6px 0">
          <span class="text-muted" style="font-size:12px">📄 Öğrenci Karnesi İndir:</span>
          ${_omrDownloadLinks('karne', { studentId })}
        </div>

        <!-- Sekme Çubuğu -->
        <div class="detail-tabs-bar">
          <button type="button" class="detail-tab-btn active" data-tab-switch="overview">📊 1. Özet &amp; Pusula</button>
          <button type="button" class="detail-tab-btn" data-tab-switch="growth">📈 2. Gelişim &amp; Kıyas</button>
          <button type="button" class="detail-tab-btn" data-tab-switch="exams">📝 3. Denemeler (${generalResults.length})</button>
          <button type="button" class="detail-tab-btn" data-tab-switch="mastery">🎯 4. Kazanım Denemeleri (${masteryResults.length})</button>
          <button type="button" class="detail-tab-btn" data-tab-switch="topics">🧭 5. Konu &amp; Kazanım</button>
          <button type="button" class="detail-tab-btn" data-tab-switch="coaching">🧠 6. Strateji &amp; Koç</button>
        </div>

        <!-- ============ SEKME 1: ÖZET & PUSULA ============ -->
        <div class="detail-tab-pane active" id="tab-pane-overview">
          ${renderBranchSpotlightHtml(data)}

          <div class="summary-tile-grid">
            <div class="summary-tile"><div class="label">Son Değişim</div><div class="value">${changeHtml}</div></div>
            <div class="summary-tile"><div class="label">Ödev Tamamlama</div><div class="value">${assignTileVal}</div></div>
            <div class="summary-tile"><div class="label">En Güçlü Ders</div><div class="value" style="color:#34d399">${data.strongestSubject ? subjectName(data.strongestSubject) : '-'}</div></div>
            <div class="summary-tile"><div class="label">Geliştirilmesi Gereken Ders</div><div class="value" style="color:#fb7185">${data.weakestSubject ? subjectName(data.weakestSubject) : '-'}</div></div>
          </div>

          ${renderAssignmentDisciplineHtml(data)}

          ${renderParentMeetingGuideHtml(data)}

          <div class="card mt-2">
            <div class="card-header"><h4 class="card-title">🎯 Genel Başarı Skoru (Pusula Puanı)</h4></div>
            <div class="score-hero">
              <span class="score-number">${(data.scoreBreakdown && data.scoreBreakdown.overall != null) ? data.scoreBreakdown.overall : '-'}</span>
              <span class="score-sub">/ 100</span>
              ${(data.scoreBreakdown && data.scoreBreakdown.growthDelta != null) ? `<span class="score-growth ${data.scoreBreakdown.growthDelta >= 0 ? 'up' : 'down'}">${data.scoreBreakdown.growthDelta === 0 ? 'Değişim yok' : (data.scoreBreakdown.growthDelta > 0 ? '▲ +' : '▼ ') + data.scoreBreakdown.growthDelta + ' puan gelişim'}</span>` : ''}
            </div>
            <div class="chart-box" style="height:230px"><canvas id="student-score-radar-chart"></canvas></div>
            <div class="badges-row" style="margin-top:14px">
              ${data.badges && data.badges.length ? data.badges.map(b => renderMedalBadgeHtml(b)).join('') : '<p class="text-muted" style="font-size:12.5px">Henüz kazanılan rozet yok.</p>'}
            </div>
          </div>

          <div class="card mt-2">
            <div class="card-header"><h4 class="card-title">🧭 Başarı Pusulası (4 Kadran)</h4></div>
            ${renderCompass(data.compass)}
          </div>

          <!-- Faz 3: Bireysel Gelişim Planı (BGP) & Veli Görüşme Notları -->
          <div class="card mt-2">
            <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
              <h4 class="card-title">📝 Bireysel Gelişim Planı (BGP) &amp; Gözlem Notları</h4>
              <span id="student-notes-summary" class="text-muted" style="font-size:12px">${renderStudentNotesSummaryText(data.teacherNotes || [])}</span>
            </div>
            <div id="student-notes-list">${renderStudentNotesListHtml(data.teacherNotes || [], s.id)}</div>
            <div class="tc-no-print mt-2" style="display:grid;grid-template-columns:150px minmax(0,1fr) 140px auto;gap:8px;align-items:start">
              <select id="sd-note-category" class="form-control">
                <option value="Akademik">📚 Akademik</option>
                <option value="Ödev & Takip">📋 Ödev &amp; Takip</option>
                <option value="Motivasyon">💪 Motivasyon</option>
                <option value="Veli Görüşmesi">🤝 Veli Görüşmesi</option>
                <option value="Hedef & Aksiyon">🎯 Hedef &amp; Aksiyon</option>
              </select>
              <input type="text" id="sd-note-input" class="form-control" maxlength="500" placeholder="Gözlem, veli görüşme kararı veya takip edilecek hedef ekleyin…">
              <input type="date" id="sd-note-due" class="form-control" title="Hedef tarih (isteğe bağlı)">
              <button type="button" class="btn btn-primary" onclick="saveStudentTeacherNote(${s.id})">Ekle</button>
            </div>
          </div>
        </div>

        <!-- ============ SEKME 2: GELİŞİM & KIYAS ============ -->
        <div class="detail-tab-pane" id="tab-pane-growth">
          <div class="card">
            <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                <h4 class="card-title">📈 Net Gelişim Grafiği (Sınıf &amp; Okul Kıyaslı)</h4>
                ${stabilityPillHtml}
              </div>
              ${trendSubjectKeys.length ? `
              <select id="sd-trend-subject-select" class="form-control tc-no-print" style="max-width:240px;font-size:13px" onchange="setStudentTrendSubject(this.value)">
                <option value="ALL">Tüm Dersler (Toplam Net)</option>
                ${trendSubjectKeys.map(k => `<option value="${escapeHtml(k)}">${escapeHtml(subjectName(k))}${k === mySubjKey ? ' ★' : ''}</option>`).join('')}
              </select>` : ''}
            </div>
            <div class="chart-box" style="height:260px"><canvas id="student-trend-chart"></canvas></div>
          </div>

          ${hasAnyRanks && generalResults.length >= 2 ? `
          <div class="card mt-2">
            <div class="card-header"><h4 class="card-title">🏆 Sıralama Gelişimi (Sınıf &amp; Okul Kademesi)</h4></div>
            <div class="chart-box" style="height:220px"><canvas id="student-rank-chart"></canvas></div>
          </div>` : ''}

          ${last ? `
          <div class="card mt-2">
            <div class="card-header"><h4 class="card-title">📊 Son Deneme: Ders Bazlı Netler &amp; Sınıf Karşılaştırması (${escapeHtml(last.examName)})</h4></div>
            <div class="chart-box" style="height:260px"><canvas id="student-subject-chart"></canvas></div>
          </div>` : ''}

          ${data.subjectDetails && Object.keys(data.subjectDetails).length ? `
          <div class="card mt-2">
            <div class="card-header"><h4 class="card-title">📚 Tüm Denemelerin Ders Bazlı Genel Özeti</h4></div>
            <div class="table-wrapper">
              <table class="simple-table">
                <thead>
                  <tr>
                    <th>Ders</th>
                    <th>Ortalama Net</th>
                    <th>Son Deneme Neti</th>
                    <th>Toplam Doğru</th>
                    <th>Toplam Yanlış</th>
                    <th>Toplam Boş</th>
                    <th>Doğruluk Oranı</th>
                  </tr>
                </thead>
                <tbody>
                  ${Object.entries(data.subjectDetails)
                    .sort(([ka], [kb]) => (ka === mySubjKey ? -1 : kb === mySubjKey ? 1 : 0))
                    .map(([k, stat]) => `
                    <tr class="${k === mySubjKey ? 'sd-my-subj-row' : ''}">
                      <td>${subjectPillHtml(k)}${k === mySubjKey ? ' <span class="tc-note-tag" style="margin-left:4px">dersiniz</span>' : ''}</td>
                      <td class="badge-net">${stat.avgNet}</td>
                      <td style="font-weight:700;color:var(--tc-navy)">${stat.latestNet}</td>
                      <td style="color:#15803D;font-weight:700">${stat.totalCorrect}</td>
                      <td style="color:#B91C1C;font-weight:700">${stat.totalWrong}</td>
                      <td style="color:var(--tc-muted)">${stat.totalBlank}</td>
                      <td>
                        <div style="display:flex;align-items:center;gap:8px">
                          <div style="flex:1;height:6px;background:#E2E8F0;border-radius:3px;overflow:hidden">
                            <div style="width:${stat.accuracyRate}%;height:100%;background:${stat.accuracyRate >= 70 ? '#16A34A' : stat.accuracyRate >= 50 ? '#D97706' : '#DC2626'};border-radius:3px"></div>
                          </div>
                          <span style="font-size:12px;font-weight:700">%${stat.accuracyRate}</span>
                        </div>
                      </td>
                    </tr>
                  `).join('')}
                </tbody>
              </table>
            </div>
          </div>` : ''}
        </div>

        <!-- ============ SEKME 3: TÜM DENEME GEÇMİŞİ ============ -->
        <div class="detail-tab-pane" id="tab-pane-exams">
          <div class="card">
            <div class="card-header"><h4 class="card-title">📝 Katıldığı Tüm Denemeler ve Ders Dökümleri</h4></div>
            <p class="text-muted" style="font-size:12px;padding:0 16px">📘 Genel Denemeler. Kazanım testleri (Optik Okuma) için <a href="#" data-tab-switch="mastery" onclick="return false" style="color:#2dd4bf">🎯 Kazanım Denemeleri</a> sekmesine bakın.</p>
            ${generalResults.length ? `
            ${renderExamHistoryTable(generalResults, data.examRanks || {})}` : '<p class="text-muted" style="padding:20px">Henüz girilmiş bir deneme sonucu bulunmuyor.</p>'}
          </div>
        </div>

        <!-- ============ SEKME 4: KAZANIM DENEMELERİ (OPTİK OKUMA) ============ -->
        <div class="detail-tab-pane" id="tab-pane-mastery">
          ${renderStudentMasteryPaneHtml()}
        </div>

        <!-- ============ SEKME 5: KONU & KAZANIM ANALİZİ ============ -->
        <div class="detail-tab-pane" id="tab-pane-topics">
          <div id="sd-topics-host">${topicsCardHtml(data)}</div>
          ${renderSkillsAndPracticeHtml(data)}
        </div>

        <!-- ============ SEKME 6: STRATEJİ, HATA HAFIZASI & KOÇ ============ -->
        <div class="detail-tab-pane" id="tab-pane-coaching">
          ${renderExamStrategyHtml(data)}

          ${renderGoalSimulatorHtml(data)}

          ${data.errorMemory ? `
          <div class="card mt-2">
            <div class="card-header"><h4 class="card-title">🧠 Hata Hafızası ve Yanlış Analizi</h4></div>
            <p class="text-muted" style="font-size:13px">Son denemedeki yanlışlar, öğrencinin bu konulardaki geçmiş başarı oranlarına göre sınıflandırılmıştır.</p>
            <div class="summary-tile-grid" style="margin-top:12px">
              <div class="summary-tile"><div class="label">🥇 Dikkat Hataları</div><div class="value" style="color:#f59e0b">${data.errorMemory.counts['Dikkat Hataları']} Adet</div></div>
              <div class="summary-tile"><div class="label">🥈 İşlem Hataları</div><div class="value" style="color:#3b82f6">${data.errorMemory.counts['İşlem Hataları']} Adet</div></div>
              <div class="summary-tile"><div class="label">🥉 Konu Eksikliği</div><div class="value" style="color:#ef4444">${data.errorMemory.counts['Konu Eksikliği']} Adet</div></div>
            </div>
            <div class="ai-comment-box mt-2">
              <span class="ai-comment-label">🤖 Edu AI Öğretmen Tavsiyesi</span>
              <span style="font-size:13.5px;color:var(--text-primary)">${escapeHtml(data.errorMemory.aiComment || 'Henüz yeterli hata verisi oluşmadı.')}</span>
            </div>
            ${renderErrorMemoryDetailsHtml(data.errorMemory)}
          </div>` : ''}

          <div class="card mt-2">
            <div class="card-header"><h4 class="card-title">📅 Öğrenciye Özel Haftalık Ders Çalışma Rotası</h4></div>
            <p class="text-muted" style="font-size:13px">Öğrencinin en çok zorlandığı alanlara göre otomatik hazırlanan haftalık çalışma önerisi:</p>
            <div style="margin-top:10px">
              ${renderStudyPlan(generateStudyPlan(data.latestExamTopicStats))}
            </div>
          </div>
        </div>
      `;

      body.innerHTML = html;
      destroyStudentCharts();
      renderStudentMasteryChart();

      // Chart 1: Pusula Skoru Radarı
      const scoreRadarCanvas = document.getElementById('student-score-radar-chart');
      if (scoreRadarCanvas && data.scoreBreakdown) {
        const axes = data.scoreBreakdown.axes || {};
        studentScoreRadarChart = new Chart(scoreRadarCanvas, {
          type: 'radar',
          data: {
            labels: ['📚 Akademik', '🔥 Motivasyon', '🎯 Hedef', '🧩 Düzenlilik'],
            datasets: [{
              label: 'Skor',
              data: [axes.academic, axes.motivation, axes.hedef, axes.regularity].map(v => (v === null || v === undefined) ? 0 : v),
              borderColor: '#0F766E',
              backgroundColor: 'rgba(15,118,110,0.25)',
              borderWidth: 2.5,
              pointBackgroundColor: '#0F766E',
              pointRadius: 4,
            }],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: {
              r: {
                min: 0, max: 100,
                angleLines: { color: '#E2E8F0' },
                grid: { color: '#E2E8F0' },
                pointLabels: { color: '#1E293B', font: { size: 12, weight: '700' } },
                ticks: { color: '#64748B', backdropColor: 'transparent', stepSize: 25 },
              },
            },
          },
        });
      }

      // Chart 2: Net Trendi (Ders seçilebilir + Sınıf & Okul Kademe Ortalaması)
      renderStudentTrendChart('ALL');

      // Chart 2b: Sıralama Trendi (Sınıf & Okul Kademesi)
      renderStudentRankChart(data);

      // Hedef Simülatörü ilk hesaplama
      updateGoalSimulator();

      // Chart 3: Son Deneme - Ders Bazlı Net Karşılaştırması
      const subjectCanvas = document.getElementById('student-subject-chart');
      if (subjectCanvas && last) {
        const keys = Object.keys(last.subjects || {});
        const studentNets = keys.map(k => (last.subjects[k] && last.subjects[k].net) || 0);
        const classAvgNets = keys.map(k => (data.classSubjectAverages && data.classSubjectAverages[k]) || 0);

        studentSubjectChart = new Chart(subjectCanvas, {
          type: 'bar',
          data: {
            labels: keys.map(k => subjectName(k)),
            datasets: [
              {
                label: 'Öğrenci Neti',
                data: studentNets,
                backgroundColor: 'rgba(20,184,166, 0.85)',
                borderColor: '#0D9488',
                borderWidth: 1,
                borderRadius: 6,
                maxBarThickness: 35,
              },
              {
                label: 'Sınıf Ortalaması',
                data: classAvgNets,
                backgroundColor: 'rgba(56, 189, 248, 0.35)',
                borderColor: '#38bdf8',
                borderWidth: 1,
                borderRadius: 6,
                maxBarThickness: 35,
              },
            ],
          },
          options: {
            ...chartDefaults(),
            plugins: {
              ...chartDefaults().plugins,
              legend: { display: true, labels: { color: '#475569', usePointStyle: true } },
            },
          },
        });
      }
    }

    function renderSkillsAndPracticeHtml(data) {
      const sk = data && data.skillsSummary;
      const pr = data && data.practiceSummary;
      const hasSkills = sk && sk.totalSkills > 0;
      const hasPractice = pr && pr.totalAttempts > 0;
      if (!hasSkills && !hasPractice) {
        return `
          <div class="card mt-2">
            <div class="card-header"><h4 class="card-title">🧩 Beceri Ustalık Haritası &amp; Pratik Havuzu</h4></div>
            <p class="text-muted" style="font-size:13px">Öğrenci soru havuzundan pratik veya ödev sorusu çözdüğünde beceri bazlı ustalık haritası burada otomatik oluşur.</p>
          </div>`;
      }
      return `
        <div class="card mt-2">
          <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
            <h4 class="card-title">🧩 Beceri Ustalık Haritası &amp; Pratik Havuzu</h4>
            <span class="text-muted" style="font-size:12px">
              ${hasSkills ? `İzlenen Beceri: <b>${sk.totalSkills}</b> · Onaylı Ustalık: <b>${sk.confirmedCount}</b>` : ''}
              ${hasSkills && hasPractice ? ' · ' : ''}
              ${hasPractice ? `Pratik Soru: <b>${pr.totalAttempts}</b> (%${pr.accuracyRate} doğruluk)` : ''}
            </span>
          </div>
          ${hasSkills ? `
          <div class="sd-skill-grid">
            ${sk.skills.slice(0, 12).map(s => {
              const barColor = s.masteryConfirmed ? '#16A34A' : s.masteryPercentage >= 70 ? '#0D9488' : s.masteryPercentage >= 50 ? '#D97706' : '#DC2626';
              return `
                <div class="sd-skill-card">
                  <div class="sd-skill-head">
                    <span>${escapeHtml(s.name)}</span>
                    <span style="color:${barColor}">%${s.masteryPercentage}</span>
                  </div>
                  <div class="sd-skill-bar"><div style="width:${Math.min(100, s.masteryPercentage)}%;background:${barColor}"></div></div>
                  <div class="sd-skill-meta">
                    <span>${s.attemptsCount} deneme · ${s.distinctPatternsCount} kalıp</span>
                    <span>${s.masteryConfirmed ? '✅ Onaylı' : '⏳ Gelişiyor'}</span>
                  </div>
                </div>`;
            }).join('')}
          </div>` : ''}
        </div>`;
    }

    function renderStudentNotesSummaryText(notes) {
      if (!notes || !notes.length) return '';
      const done = notes.filter(n => n.status === 'done').length;
      const open = notes.length - done;
      return `Açık: ${open} · Tamamlanan: ${done}`;
    }

    function renderStudentNotesListHtml(notes, studentId) {
      if (!notes || !notes.length) {
        return '<p class="text-muted" style="font-size:13px">Bu öğrenci için henüz kayıtlı bir gözlem notu veya gelişim hedefi yok.</p>';
      }
      const todayIso = new Date().toISOString().slice(0, 10);
      return notes.map(n => {
        const isDone = n.status === 'done';
        const isOverdue = !isDone && n.dueDate && n.dueDate < todayIso;
        const dueHtml = n.dueDate
          ? `<span class="sd-due-pill${isOverdue ? ' is-overdue' : ''}">${isOverdue ? '⏰ Gecikti: ' : '📅 Hedef: '}${escapeHtml(n.dueDate)}</span>`
          : '';
        return `
        <div class="tc-note-item${isDone ? ' is-done' : ''}">
          <div style="display:flex;gap:10px;align-items:flex-start;flex:1;min-width:0">
            ${n.canToggle ? `<button type="button" class="sd-note-check tc-no-print${isDone ? ' is-done' : ''}" onclick="toggleStudentTeacherNote(${studentId}, ${n.id}, '${isDone ? 'open' : 'done'}')" title="${isDone ? 'Yeniden aç' : 'Tamamlandı olarak işaretle'}">${isDone ? '✓' : ''}</button>` : ''}
            <div style="min-width:0;flex:1">
              <div><span class="tc-note-tag">${escapeHtml(n.category || 'Genel')}</span> <strong style="font-size:12.5px;color:var(--tc-navy)">${escapeHtml(n.teacherName || '')}</strong> <small style="color:var(--tc-muted)">${escapeHtml((n.createdAt || '').replace('T', ' ').slice(0, 16))}</small>${dueHtml}</div>
              <div class="sd-note-text" style="font-size:13.5px;margin-top:4px;color:var(--tc-text)">${escapeHtml(n.note)}</div>
            </div>
          </div>
          ${n.canDelete ? `<button type="button" class="tc-no-print btn btn-secondary btn-sm" style="color:#B91C1C" onclick="deleteStudentTeacherNote(${studentId}, ${n.id})">Sil</button>` : ''}
        </div>`;
      }).join('');
    }

    function _refreshStudentNotesUI(notes, studentId) {
      if (currentStudentDetailData) currentStudentDetailData.teacherNotes = notes;
      const box = document.getElementById('student-notes-list');
      if (box) box.innerHTML = renderStudentNotesListHtml(notes, studentId);
      const sum = document.getElementById('student-notes-summary');
      if (sum) sum.textContent = renderStudentNotesSummaryText(notes);
    }

    async function saveStudentTeacherNote(studentId) {
      const cat = (document.getElementById('sd-note-category') || {}).value || 'Akademik';
      const inp = document.getElementById('sd-note-input');
      const dueInp = document.getElementById('sd-note-due');
      const note = (inp && inp.value || '').trim();
      const dueDate = (dueInp && dueInp.value || '').trim() || null;
      if (!note) return;
      const res = await fetch(`/api/teacher/student/${studentId}/notes`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ category: cat, note, dueDate }),
      });
      const d = await res.json();
      if (!res.ok) { alert(d.error || 'Not kaydedilemedi.'); return; }
      if (inp) inp.value = '';
      if (dueInp) dueInp.value = '';
      _refreshStudentNotesUI(d.notes, studentId);
    }

    async function toggleStudentTeacherNote(studentId, noteId, nextStatus) {
      const res = await fetch(`/api/teacher/student/${studentId}/notes/${noteId}`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: nextStatus }),
      });
      const d = await res.json();
      if (!res.ok) { alert(d.error || 'Durum güncellenemedi.'); return; }
      _refreshStudentNotesUI(d.notes, studentId);
    }

    async function deleteStudentTeacherNote(studentId, noteId) {
      if (!confirm('Bu gözlem notunu silmek istiyor musunuz?')) return;
      const res = await fetch(`/api/teacher/student/${studentId}/notes/${noteId}`, { method: 'DELETE' });
      const d = await res.json();
      if (!res.ok) { alert(d.error || 'Not silinemedi.'); return; }
      _refreshStudentNotesUI(d.notes, studentId);
    }

    function printParentMeetingReport() {
      window.print();
    }

    function makeAreaGradient(canvas, topColor, bottomColor) {
      try {
        const ctx = canvas && canvas.getContext && canvas.getContext('2d');
        if (!ctx) return topColor;
        const h = (canvas.parentElement && canvas.parentElement.clientHeight) || 240;
        const g = ctx.createLinearGradient(0, 0, 0, h);
        g.addColorStop(0, topColor);
        g.addColorStop(1, bottomColor);
        return g;
      } catch (_) {
        return topColor;
      }
    }

    const SUBJECT_SVG_ICONS = {
      matematik: '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="19" y1="5" x2="5" y2="19"/><circle cx="6.5" cy="6.5" r="2.5"/><circle cx="17.5" cy="17.5" r="2.5"/></svg>',
      turkce: '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/></svg>',
      fen: '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 3h6"/><path d="M10 3v6.5L4.5 19a2 2 0 0 0 1.7 3h11.6a2 2 0 0 0 1.7-3L14 9.5V3"/></svg>',
      inkilap: '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>',
      sosyal: '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>',
      din: '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>',
      ingilizce: '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>',
    };

    function subjectPillHtml(key) {
      const k = String(key || '').toLowerCase();
      const cls = SUBJECT_SVG_ICONS[k] ? `subj-${k}` : 'subj-default';
      const ic = SUBJECT_SVG_ICONS[k] || '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="12" cy="12" r="4"/></svg>';
      return `<span class="subj-pill ${cls}">${ic}<span>${escapeHtml(subjectName(key))}</span></span>`;
    }

    function renderMedalBadgeHtml(b) {
      const label = (b && b.label) || '';
      let tone = 'medal-gold', starColor = '#D97706';
      if (/Yükseliş|Gelişim/i.test(label)) { tone = 'medal-emerald'; starColor = '#059669'; }
      else if (/Hedef/i.test(label)) { tone = 'medal-sapphire'; starColor = '#2563EB'; }
      else if (/Düzenli/i.test(label)) { tone = 'medal-violet'; starColor = '#7C3AED'; }
      const svg = `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" aria-hidden="true">
        <circle cx="12" cy="9" r="6" fill="${starColor}" fill-opacity="0.18" stroke="${starColor}" stroke-width="1.8"/>
        <path d="M9.5 14.5 8 21l4-2 4 2-1.5-6.5" stroke="${starColor}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
        <path d="M12 6.5l.8 1.6 1.8.3-1.3 1.2.3 1.8-1.6-.8-1.6.8.3-1.8-1.3-1.2 1.8-.3z" fill="${starColor}"/>
      </svg>`;
      return `<div class="medal-badge ${tone}">${svg}<span>${escapeHtml(label)}</span></div>`;
    }

    function renderEmptyStateHtml({ variant, title, desc, ctaLabel, ctaOnclick } = {}) {
      const illusMap = {
        omr: `<svg class="tc-empty-illus" viewBox="0 0 96 72" fill="none" aria-hidden="true">
          <rect x="14" y="10" width="68" height="52" rx="12" fill="#FAF9F5" stroke="#CBD5E1" stroke-width="2"/>
          <rect x="24" y="20" width="22" height="32" rx="4" fill="#EEF2FF" stroke="#6366F1" stroke-width="1.6"/>
          <circle cx="31" cy="28" r="2.5" fill="#0D9488"/><circle cx="39" cy="28" r="2.5" fill="#CBD5E1"/>
          <circle cx="31" cy="36" r="2.5" fill="#CBD5E1"/><circle cx="39" cy="36" r="2.5" fill="#F59E0B"/>
          <circle cx="31" cy="44" r="2.5" fill="#0D9488"/><circle cx="39" cy="44" r="2.5" fill="#CBD5E1"/>
          <circle cx="64" cy="36" r="11" fill="#FEF3C7" stroke="#F59E0B" stroke-width="2"/>
          <circle cx="64" cy="36" r="4.5" fill="#0F1B33"/>
        </svg>`,
        chart: `<svg class="tc-empty-illus" viewBox="0 0 96 72" fill="none" aria-hidden="true">
          <rect x="12" y="10" width="72" height="52" rx="12" fill="#FAF9F5" stroke="#CBD5E1" stroke-width="2"/>
          <rect x="24" y="40" width="9" height="14" rx="3" fill="#CBD5E1"/>
          <rect x="38" y="32" width="9" height="22" rx="3" fill="#99F6E4"/>
          <rect x="52" y="24" width="9" height="30" rx="3" fill="#0D9488"/>
          <rect x="66" y="18" width="9" height="36" rx="3" fill="#F59E0B"/>
          <path d="M24 36 L42 26 L56 20 L70 14" stroke="#0F1B33" stroke-width="2" stroke-linecap="round" stroke-dasharray="3 3"/>
        </svg>`,
        default: `<svg class="tc-empty-illus" viewBox="0 0 96 72" fill="none" aria-hidden="true">
          <circle cx="48" cy="36" r="24" fill="#FAF9F5" stroke="#CBD5E1" stroke-width="2"/>
          <circle cx="48" cy="36" r="16" fill="#CCFBF1" fill-opacity="0.5"/>
          <polygon points="57,27 51,39 39,45 45,33" fill="#F59E0B" stroke="#0F1B33" stroke-width="1.6" stroke-linejoin="round"/>
        </svg>`,
      };
      const illus = illusMap[variant] || illusMap.default;
      return `
        <div class="tc-empty-state">
          ${illus}
          <h4>${escapeHtml(title || 'Veri Bulunamadı')}</h4>
          ${desc ? `<p>${escapeHtml(desc)}</p>` : ''}
          ${ctaLabel && ctaOnclick ? `<button type="button" class="btn btn-primary btn-sm" style="margin-top:4px" onclick="${ctaOnclick}">${escapeHtml(ctaLabel)}</button>` : ''}
        </div>`;
    }

    function toggleMobileQuickSearch(forceState) {
      const wrap = document.getElementById('tc-quick-search-wrap');
      const inp = document.getElementById('tc-quick-search');
      if (!wrap) return;
      const open = typeof forceState === 'boolean' ? forceState : !wrap.classList.contains('is-open');
      wrap.classList.toggle('is-open', open);
      if (open && inp) setTimeout(() => inp.focus(), 40);
    }

    document.addEventListener('click', function(e) {
      const wrap = document.getElementById('tc-quick-search-wrap');
      const btn = document.getElementById('tc-mobile-search-btn');
      if (wrap && wrap.classList.contains('is-open') && !wrap.contains(e.target) && !(btn && btn.contains(e.target))) {
        wrap.classList.remove('is-open');
      }
    });

    function chartDefaults() {
      return {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: '#475569', font: { family: "'Plus Jakarta Sans', sans-serif", size: 12, weight: '600' }, padding: 16, usePointStyle: true, boxWidth: 8 } },
          tooltip: { backgroundColor: '#0B1530', titleColor: '#fff', bodyColor: '#E2E8F0', borderColor: '#1E293B', borderWidth: 1, padding: 12, cornerRadius: 10 },
        },
        scales: {
          x: { ticks: { color: '#64748B', font: { size: 11 } }, grid: { color: 'rgba(148, 163, 184, 0.14)', drawBorder: false } },
          y: { ticks: { color: '#64748B', font: { size: 11 } }, grid: { color: 'rgba(148, 163, 184, 0.16)', drawBorder: false } },
        },
      };
    }

    // "← Geri" butonu - telefonun geri tuşuyla aynı davranış: history'de
    // öğrenci detayı kayıtlıysa bir adım geri (popstate açıldığı sayfayı
    // gösterir), değilse doğrudan açıldığı sayfaya dön.
    function closeStudentDetail() {
      if (window.NavHistory && history.state && history.state.eduPage === 'student-detail' && history.length > 1) {
        history.back();
      } else {
        showPage(studentDetailReturnPage);
      }
    }

    function closeListModal() {
      const overlay = document.getElementById('list-modal-overlay');
      if (overlay) overlay.classList.remove('active');
      document.body.style.overflow = '';
    }

    document.getElementById('list-modal-overlay').addEventListener('click', function(e) { if (e.target === this) closeListModal(); });
    document.addEventListener('keydown', function(e) {
      if (e.key !== 'Escape') return;
      const searchWrap = document.getElementById('tc-quick-search-wrap');
      if (searchWrap && searchWrap.classList.contains('is-open')) { searchWrap.classList.remove('is-open'); return; }
      const listOverlay = document.getElementById('list-modal-overlay');
      if (listOverlay && listOverlay.classList.contains('active')) closeListModal();
      else if (activePageKey() === 'student-detail') closeStudentDetail();
    });

    async function changePassword() {
      const current = document.getElementById('pw-current').value;
      const newPw = document.getElementById('pw-new').value;
      const status = document.getElementById('pw-status');
      status.textContent = 'Gönderiliyor...';
      try {
        const res = await fetch('/api/me/password', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ currentPassword: current, newPassword: newPw }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || 'Değiştirilemedi.');
        status.textContent = '✅ Şifreniz değiştirildi.';
        document.getElementById('pw-current').value = '';
        document.getElementById('pw-new').value = '';
      } catch (err) {
        status.textContent = '❌ ' + err.message;
      }
    }

    async function logout() {
      await fetch('/api/logout', { method: 'POST' });
      window.location.href = '/login.html';
    }

    boot();
