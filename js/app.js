// ============================================
// LGS Deneme Takip - Main Application
// ============================================

const App = {
  currentPage: 'dashboard',
  currentStudentId: null,
  deferredPwaPrompt: null,
  currentUser: null,
  _currentPageData: {},
  _navHistory: [], // { page, data } yığını - bkz. navigateTo/goBack

  // super_admin/Admin Yardımcısı bir okula "girdiginde" {id,name} olur
  // (bkz. js/schools.js enterSchool / header'daki Aktif Okul seçici) -
  // okula özel ekranların (Kullanıcılar/Öğrenciler/Denemeler) hangi okulu
  // göstereceğini belirler. sessionStorage'da tutulur ki sayfa yenilense
  // bile kaybolmasın (eskiden salt bellekteydi, her F5'te sıfırlanıyordu) -
  // ama tarayıcı kapanınca/farklı bir sekmede sıfırlanır (oturuma özel).
  _ACTING_SCHOOL_KEY: 'lgs_acting_school',
  _actingSchoolCache: undefined, // undefined = henüz sessionStorage'dan okunmadı
  get actingSchool() {
    if (this._actingSchoolCache === undefined) {
      try {
        const raw = sessionStorage.getItem(this._ACTING_SCHOOL_KEY);
        this._actingSchoolCache = raw ? JSON.parse(raw) : null;
      } catch (_) {
        this._actingSchoolCache = null;
      }
    }
    return this._actingSchoolCache;
  },
  set actingSchool(value) {
    this._actingSchoolCache = value || null;
    try {
      if (value) sessionStorage.setItem(this._ACTING_SCHOOL_KEY, JSON.stringify(value));
      else sessionStorage.removeItem(this._ACTING_SCHOOL_KEY);
    } catch (_) { /* gizli sekme/depolama kapalı - sadece bu sekmenin ömrü boyunca bellekte kalır */ }
  },

  // Pure platform hesapları (Süper Admin, Admin Yardımcısı - kendi okulu
  // YOK) bir okul seçmeden okula-özel ekranlara girerse ne göstereceğini
  // bilemez (bkz. showSchoolRequiredPrompt). Kendi okulu olan hibrit
  // platform-sahibi admin bunun dışında - school_id verilmezse zaten kendi
  // okuluna düşer (bkz. server.py _effective_org_id).
  needsActiveSchool() {
    return !!(this.currentUser?.actsAsSuperAdmin && !this.currentUser?.organizationId && !this.actingSchool);
  },

  // Kaydedilmemiş form verisi takibi - okul değiştirmeden/okuldan çıkmadan
  // önce kullanıcıya sormak için (bkz. setActingSchoolWithGuard). Bir form
  // kendi anahtarıyla markDirty/clearDirty çağırır (ör. 'sv-student').
  _dirtyForms: new Set(),
  markDirty(key) { this._dirtyForms.add(key); },
  clearDirty(key) { this._dirtyForms.delete(key); },

  // Okul-özel bir ekranın kendi "önce okul seç" istemi (bkz.
  // showSchoolRequiredPrompt) VE Okullar tablosundaki "Okula Gir" butonundan
  // (js/schools.js) çağrılan TEK ortak yol - ikisi asla birbirinden
  // sapmasın diye. Kirli form varsa onay ister. NAVİGASYONU KENDİSİ
  // YAPMAZ - çağıran taraf (submitSchoolRequiredPrompt/enterSchool) kendi
  // tek bir navigateTo çağrısını yapar; burada da yapılsaydı aynı sayfa
  // art arda İKİ KEZ render edilip bir anlık "yanıp sönme" oluyordu
  // (bkz. proje notu - gerçek bir kullanıcı şikayetiyle bulundu).
  async setActingSchoolWithGuard(school) {
    if (this._dirtyForms.size > 0) {
      const ok = await UI.confirm(
        'Kaydedilmemiş değişiklikler var, okul değiştirilsin mi? Kaydedilmemiş veriler kaybolur.',
        '⚠️ Okul Değiştir'
      );
      if (!ok) return false;
      this._dirtyForms.clear();
    }
    this.actingSchool = school;
    return true;
  },

  // ---- Initialize ----
  async init() {
    let boot = null;
    const bootEl = document.getElementById('okul-boot-json');
    if (bootEl) {
      try {
        boot = JSON.parse(bootEl.textContent || 'null');
        window.__OKUL_BOOT__ = boot;
      } catch (e) {
        boot = null;
      }
    }

    // Karşılama başlığı için giriş yapan admin bilgisi (bkz. renderDashboard)
    if (boot && boot.me) {
      this.currentUser = boot.me;
      this.currentUser.actsAsSuperAdmin = this.currentUser.role === 'super_admin' || !!this.currentUser.canManageSchools;
    } else {
      try {
        this.currentUser = await fetch('/api/me').then(r => r.json());
        if (this.currentUser) {
          this.currentUser.actsAsSuperAdmin = this.currentUser.role === 'super_admin' || !!this.currentUser.canManageSchools;
        }
      } catch (e) {
        this.currentUser = null;
      }
    }

    // Guvenlik: sessionStorage bu SEKMEYE ozel ama HESABA ozel degil - ayni
    // sekmede cikis yapip baska (okula-bagli, actsAsSuperAdmin OLMAYAN) bir
    // hesapla giris yapilirsa onceki hesabin actingSchool'u sessizce miras
    // kalmasin diye, bu hesap icin anlamsizsa hemen temizlenir.
    if (!this.currentUser?.actsAsSuperAdmin && this.actingSchool) {
      this.actingSchool = null;
    }

    if (this.currentUser?.organizationId) {
      localStorage.setItem('lgs_sync_key', `edupusula-org-${this.currentUser.organizationId}`);
    } else {
      localStorage.removeItem('lgs_sync_key');
    }

    // Yerel IndexedDB hazirligi: Okul Admini dogrudan Okul Geneli kokpitiyle
    // acildiginda arayuzu HIC bloklamadan arka planda calisir; yerel Dexie
    // gerektiren bir sekmeye (Ogrenciler/Denemeler vb.) gecildiginde beklenir.
    this._localDbReady = this._initLocalDb();
    const params = new URLSearchParams(window.location.search);
    const hasDeepPage = !!params.get('page') || !!params.get('share');
    if (!this._okulGeneliAnasayfa() || hasDeepPage) {
      await this._localDbReady;
    }

    this.renderRoleBadge();
    this._loadSwitcherSchools();
    if (this.currentUser?.canManageSchools) this.initNotifications();

    const syncBadge = document.getElementById('sync-status-badge');
    if (syncBadge) syncBadge.style.display = 'none';

    // PWA Install Prompt Listener
    window.addEventListener('beforeinstallprompt', (e) => {
      e.preventDefault();
      this.deferredPwaPrompt = e;
      const installBtn = document.getElementById('pwa-install-btn');
      if (installBtn) installBtn.style.display = 'flex';
    });

    window.addEventListener('appinstalled', () => {
      this.deferredPwaPrompt = null;
      const installBtn = document.getElementById('pwa-install-btn');
      if (installBtn) installBtn.style.display = 'none';
      if (typeof UI !== 'undefined') UI.toast('Uygulama başarıyla yüklendi!', 'success');
    });

    // Check for shared view
    const shareData = params.get('share');
    if (shareData) {
      try {
        const data = JSON.parse(decodeURIComponent(escape(atob(shareData))));
        document.getElementById('app-layout').innerHTML = ExportModule.renderSharedView(data);
        return;
      } catch (e) {
        console.error('Invalid share data');
      }
    }

    // Okul Admini: panelin menusu/gorunumu Okul Geneli ile ayni (ortak kabuk).
    // setupNavigation'dan ONCE kurulur ki yeni menu ogeleri tiklama olayini alsin.
    if (this._okulGeneliAnasayfa()) this._okulKabuguKur();
    else document.body.classList.remove('okul-kabuk');  // sunucu kabuklu gonderdiyse ama rol degistiyse
    this.setupNavigation();
    this.setupSidebar();

    // Super admin VE kendi okulu olmayan platform sahibi (canManageSchools=true
    // ama organizationId=null - admin'in kendi okulu kaldirildiginda bu hale
    // gelir): kendi okulu yok ama her ekranın kendi "önce okul seç" istemi
    // ile (bkz. showSchoolRequiredPrompt, needsActiveSchool) HERHANGİ bir
    // okula girip Kullanıcılar/Öğrenciler/
    // Denemeler/Veri Girişi'ni yönetebilir - bu yüzden bu sayfalar ARTIK
    // nav'da GÖRÜNÜR kalıyor (eskiden tamamen gizlenip sadece Okullar
    // açılıyordu - o dönem "Aktif Okul" özelliği yoktu, bkz. proje notu
    // [[edupusula_aktif_okul_context_switcher]]). Okul seçilmeden bu
    // sayfalardan birine girilirse zaten showSchoolRequiredPrompt devreye
    // girer - nav'da görünmeleri güvenlik açığı değil, sadece erişilebilirlik.
    const isPurePlatformAccount = this.currentUser?.role === 'super_admin' ||
      (this.currentUser?.canManageSchools && !this.currentUser?.organizationId);
    // "Kazanım Testleri" bağlantısı (Öğretmen Paneli - kendi okulunun Optik
    // Okuma'sı): okulsuz saf platform hesabı ve sadece Kullanıcılar'ı gören
    // delege hesaplar için anlamsız/yetkisiz, gizlenir.
    const kazanimNav = document.getElementById('nav-kazanim-testleri');
    if (kazanimNav && (isPurePlatformAccount || this.currentUser?.isDelegateAdmin)) kazanimNav.style.display = 'none';
    // Okul Kokpiti yalnizca admin/super_admin'e acik (yetki devredilmis ogretmen goremez)
    const kokpitNav = document.getElementById('nav-okul-kokpiti');
    if (kokpitNav && this.currentUser?.isDelegateAdmin) kokpitNav.style.display = 'none';
    // Kendi okulunun Okul Admini: "Anasayfa" artik Okul Geneli (okul-kokpiti.html).
    // Masaustu menu ve mobil alt cubuk AYRI yapilar - ikisi de degistirilir.
    if (this._okulGeneliAnasayfa()) {
      if (kokpitNav) kokpitNav.style.display = 'none';
      document.querySelectorAll('.nav-item[data-page="dashboard"], .mobile-nav-item[data-page="dashboard"]').forEach((el) => {
        const ikon = el.querySelector('.nav-icon, .mobile-nav-icon');
        const ad = el.querySelector('span:not(.nav-icon):not(.mobile-nav-icon)');
        if (ikon) ikon.textContent = '🧭';
        if (ad) ad.textContent = el.classList.contains('mobile-nav-item') ? 'Okul' : 'Okul Geneli';
      });
    }
    if (isPurePlatformAccount) {
      const visiblePages = ['dashboard', 'schools', 'system-logs', 'users', 'students', 'exams', 'import', 'question-bank', 'reports'];
      if (this.currentUser?.canManageAdmins) visiblePages.push('admins');
      document.querySelectorAll('.nav-item[data-page]').forEach(item => {
        item.style.display = visiblePages.includes(item.dataset.page) ? '' : 'none';
      });
      // Mobil alt navigasyon çubuğu (Anasayfa/Öğrenciler/Denemeler/Giriş/
      // Ayarlar) - "Aktif Okul" ile bu hesap da Öğrenciler/Denemeler/Giriş'i
      // kullanabildiği için artık gösteriliyor (eskiden tamamen gizliydi).
      const mobileBar = document.getElementById('mobile-bottom-nav');
      if (mobileBar) mobileBar.style.display = '';
      await this.navigateTo('schools');
      return;
    }

    // Yetki devredilmiş (delege) bir öğretmen: sadece hesap ekleme/listeleme
    // için buraya (admin SPA) yönlendirildi - okulun diğer verilerine
    // (Öğrenciler/Denemeler/Soru Havuzu/Ayarlar) erişimi yok, o yüzden
    // sadece "Kullanıcılar" sayfası gösterilir.
    if (this.currentUser?.isDelegateAdmin) {
      document.querySelectorAll('.nav-item[data-page]').forEach(item => {
        item.style.display = item.dataset.page === 'users' ? '' : 'none';
      });
      // "Kullanıcılar" mobil alt çubukta hiç yok - aynı sızıntıyı burada da
      // engellemek için tüm çubuğu gizle (yukarıdaki isPurePlatformAccount
      // ile aynı gerekçe).
      const mobileBar = document.getElementById('mobile-bottom-nav');
      if (mobileBar) mobileBar.style.display = 'none';
      await this.navigateTo('users');
      return;
    }

    // Platform sahibi bir admin (legacy role='admin' kalir, ek olarak
    // "organization.manage" izni verilmis - bkz. grant_platform_admin.py):
    // normal admin panelinin TAMAMINI (kendi okulu, senkron, soru bankası,
    // vs.) bugünküyle birebir aynı şekilde kullanmaya devam eder. Faz I
    // ONCESI "Okullar" ayrı bir sekme olarak da görünürdü - kullanıcı
    // geri bildiriminde "Anasayfa'da kendi okulumun öğrenci detaylarını
    // değil, platform kontrol panelini görmek istiyorum" dediği için artık
    // AYRI bir "Okullar" sekmesi YOK: o içerik "Anasayfa"nın kendisi oldu
    // (bkz. navigateTo() 'dashboard'/'schools' case'leri) - burada
    // 'nav-schools' BİLEREK gösterilmiyor, aksi halde aynı içerik iki
    // sekmede tekrar ederdi.
    const demoNav = document.getElementById('nav-demo-talepleri');
    if (this.currentUser?.canManageSchools) {
      const platformNavIds = ['nav-system-logs'];
      if (this.currentUser?.canManageAdmins) platformNavIds.push('nav-admins');
      platformNavIds.forEach(id => {
        const el = document.getElementById(id);
        if (el) el.style.display = '';
      });
    } else if (demoNav) {
      // "Demo Talepleri" artık platform geneli (potansiyel okul adayları) bir
      // liste - okul adminlerinin işi değil, sadece platform sahibine görünür.
      demoNav.style.display = 'none';
    }

    // Derin baglanti (Okul Kokpiti menusu + detay ekranlari):
    // /index.html?page=exams, ?page=student-profile&studentId=..., ?page=exam-detail&examId=...
    const deepParams = new URLSearchParams(window.location.search);
    const deepPage = deepParams.get('page');
    const deepData = {};
    if (deepParams.get('studentId')) deepData.studentId = Number(deepParams.get('studentId'));
    if (deepParams.get('examId')) deepData.examId = Number(deepParams.get('examId'));
    if (deepParams.get('className')) deepData.className = deepParams.get('className');
    const deepSubPages = ['student-profile', 'exam-detail', 'class-detail'];
    const deepNav = deepPage && document.querySelector(`.nav-item[data-page="${CSS.escape(deepPage)}"]`);
    const deepOk = (deepNav && deepNav.style.display !== 'none') ||
      (deepSubPages.includes(deepPage) && !this.currentUser?.isDelegateAdmin);
    if (!deepOk && this._okulGeneliAnasayfa()) {
      const initHash = decodeURIComponent(window.location.hash.replace(/^#\/?/, ''));
      await this.navigateTo('kokpit', {
        kokpitHash: initHash,
        okul: deepParams.get('okul') || this.currentUser?.organizationId,
        seviye: deepParams.get('seviye'),
        donem: deepParams.get('donem'),
        bas: deepParams.get('bas'),
        bit: deepParams.get('bit'),
        sube: deepParams.get('sube'),
      });
    } else {
      await this.navigateTo(deepOk ? deepPage : 'dashboard', deepData);
    }
    // Okul Geneli > Hızlı işlemler: ilgili pencereyi doğrudan aç
    const islem = deepOk ? deepParams.get('islem') : null;
    if (islem === 'ogrenci-ekle' && deepPage === 'students') this.showAddStudentModal();
    if (islem === 'deneme-ekle' && deepPage === 'exams') this.showAddExamModal();
  },

  // Hesap turu rozeti: "Platform Sahibi" (bu okulun normal admini + baska
  // okullari da yonetebilen), "Okul Admini" (sadece kendi okulu) ya da
  // (nadiren, ayri bir hesap uzerinden) saf "Platform" gorunumu - hangisi
  // oldugu HER ZAMAN header'da gorunur olsun diye (bkz. kullanicinin
  // "roller karisik" geri bildirimi - iki farkli "en ust" hesap turunun
  // UI'da ayirt edilememesi kafa karistiriyordu).
  renderRoleBadge() {
    const el = document.getElementById('role-badge');
    if (!el || !this.currentUser?.authenticated) return;
    let label, title;
    const isPureplatform = this.currentUser.role === 'super_admin' || (this.currentUser.canManageSchools && !this.currentUser.organizationId);
    if (isPureplatform && !this.currentUser.canManageAdmins) {
      label = '🧭 Admin Yardımcısı';
      title = 'Süper Admin ile aynı yetkilere sahipsiniz, admin oluşturma/silme HARİÇ.';
    } else if (isPureplatform) {
      label = '🧭 Platform (Saf)';
      title = 'Bu hesabın kendi okulu yok - sadece Okullar/Sistem Logları/Adminler yönetir.';
    } else if (this.currentUser.canManageSchools && !this.currentUser.canManageAdmins) {
      label = '🧭 Admin Yardımcısı';
      title = 'Kendi okulunuzun tüm yetkilerine ek olarak diğer okulları da görüntüleyebilirsiniz, admin oluşturma/silme HARİÇ.';
    } else if (this.currentUser.canManageSchools) {
      label = '🧭 Platform Sahibi';
      title = 'Kendi okulunuzun tüm yetkilerine ek olarak diğer okulları da görüntüleyebilirsiniz.';
    } else if (this.currentUser.dataEntryOnly) {
      label = '📥 Veri Giriş Admini';
      title = 'Sadece öğrenci kaydı ve deneme sonucu girişi yaparsınız - okul ayarlarına erişiminiz yok.';
    } else {
      label = '🏫 Okul Admini';
      title = 'Sadece kendi okulunuzun verilerini yönetirsiniz.';
    }
    // İkon + yazı ayrı: dar ekranda yazı gizlenir, sadece ikon kalır (bkz. style.css "mobil üst bar")
    const sp = label.indexOf(' ');
    el.innerHTML = `<span class="rb-ic">${label.slice(0, sp)}</span><span class="rb-tx">${label.slice(sp + 1)}</span>`;
    el.title = title;
    el.style.cssText = 'display:inline-flex;cursor:default;background:rgba(139,92,246,0.12);border:1px solid rgba(139,92,246,0.3);color:#c4b5fd';
  },

  // Okul listesini sessizce (herhangi bir header UI'ı OLMADAN) önbekler -
  // her okula-özel ekranın kendi "önce okul seç" istemi (bkz.
  // showSchoolRequiredPrompt) bu listeyi kullanır. Eskiden burada kalıcı
  // bir header dropdown'ı vardı ("Aktif Okul") ama okul değiştirdiğinde
  // her zaman Kullanıcılar sayfasına zıplayıp o an açık olan ekranın bir
  // anlığına değişmesine (çift render) yol açıyordu - gerçek kullanıcı
  // şikayeti üzerine kaldırıldı, artık TEK giriş noktası her ekranın
  // kendi içindeki seçim istemi.
  async _loadSwitcherSchools() {
    if (!this.currentUser?.actsAsSuperAdmin) return;
    try {
      const schools = await fetch('/api/superadmin/organizations').then(r => r.json());
      this._switcherSchools = Array.isArray(schools) ? schools : [];
    } catch (_) {
      this._switcherSchools = [];
    }
  },

  _escapeHtmlAttr(text) {
    const div = document.createElement('div');
    div.textContent = text == null ? '' : String(text);
    return div.innerHTML;
  },

  // Okula-özel bir ekrana (users/students/exams/...) okul seçmeden giren
  // saf platform hesabına (bkz. needsActiveSchool) sessizce başka bir
  // sayfaya yönlendirmek yerine İÇERİĞİ BLOKE EDEN bir seçim istemi
  // gösterir - kullanıcı olduğu ekranda kalır.
  showSchoolRequiredPrompt(containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;
    const options = (this._switcherSchools || [])
      .map(s => `<option value="${s.id}">${this._escapeHtmlAttr(s.name)}</option>`).join('');
    container.innerHTML = `
      <div class="card" style="max-width:480px;margin:40px auto;text-align:center;padding:32px 24px">
        <div style="font-size:32px;margin-bottom:8px">🏫</div>
        <h3 style="margin:0 0 8px">Devam etmek için bir okul seçin</h3>
        <p class="text-muted" style="font-size:13px;margin-bottom:16px">Bu ekran belirli bir okula bağlıdır - önce hangi okul için işlem yapacağınızı seçin.</p>
        <select class="form-select" id="school-required-prompt-select" style="margin-bottom:12px">
          <option value="">-- Okul Seçin --</option>
          ${options}
        </select>
        <button class="btn btn-primary" onclick="App.submitSchoolRequiredPrompt()">Devam Et</button>
      </div>`;
  },

  // Okul seçildikten sonra AYNI ekranı (aynı sayfa, sadece artık okul
  // bilgisiyle) yeniden çizer - başka bir sayfaya ASLA zıplamaz, nav'ı da
  // daraltmaz (bu hesap için zaten init()'te tüm ilgili sayfalar görünür
  // kalıyor - bkz. isPurePlatformAccount - okul seçmek "admin paneli
  // gibi" davranışı KISITLAMAMALI, sadece o ekranın içeriğini açmalı).
  async submitSchoolRequiredPrompt() {
    const sel = document.getElementById('school-required-prompt-select');
    const raw = sel?.value;
    if (!raw) return;
    const school = (this._switcherSchools || []).find(s => String(s.id) === raw);
    if (!school) return;
    await this.setActingSchoolWithGuard({ id: school.id, name: school.name });
    this.navigateTo(this.currentPage, this._currentPageData);
  },

  // Bildirim Merkezi (Ana Sayfa Geliştirme Önerileri madde 9) - Dikkat
  // Gerekenler ile aynı veri kümesinden türer (bkz. server.py
  // _sync_notifications), okundu/okunmadı/arşivlendi kalıcı durumla.
  initNotifications() {
    const wrap = document.getElementById('notification-bell-wrap');
    const btn = document.getElementById('notification-bell-btn');
    const panel = document.getElementById('notification-panel');
    if (!wrap || !btn || !panel) return;
    wrap.style.display = '';
    this.loadNotifications();
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const isOpen = panel.style.display !== 'none';
      panel.style.display = isOpen ? 'none' : '';
      if (!isOpen) this.loadNotifications();
    });
    document.addEventListener('click', (e) => {
      if (!wrap.contains(e.target)) panel.style.display = 'none';
    });
  },

  async loadNotifications() {
    const badge = document.getElementById('notification-badge');
    const panel = document.getElementById('notification-panel');
    try {
      const data = await fetch('/api/superadmin/notifications').then(r => r.json());
      if (badge) {
        if (data.unreadCount > 0) { badge.style.display = 'flex'; badge.textContent = data.unreadCount; }
        else badge.style.display = 'none';
      }
      if (!panel) return;
      if (!data.notifications.length) {
        panel.innerHTML = '<p style="color:var(--text-muted);font-size:13px;padding:10px;margin:0">Bildirim yok.</p>';
        return;
      }
      const severityColor = { critical: '#fb7185', warning: '#fbbf24', info: '#60a5fa' };
      panel.innerHTML = data.notifications.map(n => `
        <div style="padding:8px;border-radius:8px;margin-bottom:4px;background:${n.status === 'unread' ? 'rgba(255,255,255,0.04)' : 'transparent'};border-left:3px solid ${severityColor[n.severity] || '#60a5fa'}">
          <div style="font-size:13px;cursor:pointer" onclick="App.navigateTo('${n.page}');App.markNotificationRead(${n.id})">${n.text}</div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:4px">
            <span style="color:var(--text-muted);font-size:11px">${(n.createdAt || '').replace('T', ' ').slice(0, 16)}</span>
            <span style="display:flex;gap:8px">
              ${n.status === 'unread' ? `<a href="#" style="font-size:11px;color:#60a5fa" onclick="event.preventDefault();App.markNotificationRead(${n.id})">Okundu işaretle</a>` : ''}
              <a href="#" style="font-size:11px;color:var(--text-muted)" onclick="event.preventDefault();App.archiveNotification(${n.id})">Arşivle</a>
            </span>
          </div>
        </div>
      `).join('');
    } catch (e) {
      if (panel) panel.innerHTML = '<p style="color:var(--text-muted);font-size:13px;padding:10px;margin:0">❌ Bildirimler yüklenemedi.</p>';
    }
  },

  async markNotificationRead(id) {
    await fetch(`/api/superadmin/notifications/${id}/read`, { method: 'POST' });
    this.loadNotifications();
  },

  async archiveNotification(id) {
    await fetch(`/api/superadmin/notifications/${id}/archive`, { method: 'POST' });
    this.loadNotifications();
  },

  // Trigger PWA installation dialog
  async triggerPwaInstall() {
    if (this.deferredPwaPrompt) {
      this.deferredPwaPrompt.prompt();
      const choiceResult = await this.deferredPwaPrompt.userChoice;
      if (choiceResult.outcome === 'accepted') {
        const installBtn = document.getElementById('pwa-install-btn');
        if (installBtn) installBtn.style.display = 'none';
      }
      this.deferredPwaPrompt = null;
    } else {
      UI.toast('Tarayıcı menüsünden "Ana Ekrana Ekle" veya "Uygulamayı Yükle" seçeneğini kullanabilirsiniz.', 'info');
    }
  },

  // ---- Navigation ----
  setupNavigation() {
    // Android/tarayıcı geri tuşu: önceki uygulama sayfasına dön
    if (window.NavHistory) {
      NavHistory.init((page, data) => {
        if (this._navHistory.length && this._navHistory[this._navHistory.length - 1].page === page) this._navHistory.pop();
        return this.navigateTo(page, data, true);
      });
    }
    // Sidebar items
    document.querySelectorAll('.nav-item[data-page]').forEach(item => {
      item.addEventListener('click', () => {
        const page = item.dataset.page;
        this.navigateTo(page);
      });
    });

    // Mobile bottom navigation items
    document.querySelectorAll('.mobile-nav-item[data-page]').forEach(item => {
      item.addEventListener('click', () => {
        const page = item.dataset.page;
        this.navigateTo(page);
      });
    });
  },

  async _initLocalDb() {
    const orgId = this.currentUser?.organizationId || null;
    await db.switchToOrg(orgId);
    db.setUserLimit(this.currentUser?.userLimit ?? null);
    let degisti = false;
    let sunucuyaGonderildi = false;
    if (orgId && this.currentUser?.role === 'admin') {
      const rec = await this.reconcileWithServer();
      if (rec && rec.degisti) degisti = true;
      if (rec && rec.gonderildi) sunucuyaGonderildi = true;
    }
    if (orgId) {
      try {
        const paKey = `edupusula_pa_surum_org${orgId}`;
        let oncekiPa = null;
        try { oncekiPa = JSON.parse(localStorage.getItem(paKey) || 'null'); } catch (e) { oncekiPa = null; }
        const toplamYerel = (await db.getStudentCount()) + (await db.getExamCount()) + (await db.getResultCount());
        let paQ = '';
        if (oncekiPa && oncekiPa.surum != null && (oncekiPa.bos || toplamYerel > 0)) {
          paQ = `?surum=${encodeURIComponent(oncekiPa.surum)}`;
        }
        const paRes = await fetch('/api/teacher/platform-admin-data' + paQ);
        if (paRes.ok) {
          const paData = await paRes.json();
          if (!paData.degismedi) {
            await db.syncPlatformAdminData(paData);
            degisti = true;
            const paToplam = (paData.students?.length || 0) + (paData.exams?.length || 0) + (paData.results?.length || 0);
            if (paData.surum != null) {
              try { localStorage.setItem(paKey, JSON.stringify({ surum: paData.surum, bos: paToplam === 0 })); } catch (e) { /* yoksay */ }
            }
          }
        }
      } catch (e) { /* offline: sessizce yerel onbellekle devam */ }
    }
    const repKey = orgId ? `edupusula_repaired_org${orgId}` : null;
    if (degisti || (repKey && !localStorage.getItem(repKey))) {
      db.repairAndLinkStudents().then(() => {
        if (repKey) { try { localStorage.setItem(repKey, '1'); } catch (e) { /* yoksay */ } }
      }).catch(console.error);
    }
    if (sunucuyaGonderildi && window.Kokpit && typeof window.Kokpit.bellekTemizle === 'function') {
      window.Kokpit.bellekTemizle();
    }
  },

  // 5A: Gönderilmemiş yerel değişiklik VARSA önce o gönderilir (sunucu
  // güvenlik kilidi hâlâ geçerli); YOKSA yerel veri sunucudakiyle değiştirilir.
  async reconcileWithServer() {
    try {
      let gonderildi = false;
      const pending = (await db.readOutbox()).ops.length > 0 || (db.getPendingSync && db.getPendingSync());
      if (pending) {
        const st = (typeof AdminUsers !== 'undefined' && AdminUsers.syncToServer) ? await AdminUsers.syncToServer(true) : 'error';
        if (st !== 'ok') return { degisti: false, gonderildi: false };
        gonderildi = true;
      }
      const orgId = this.currentUser?.organizationId;
      const surumKey = orgId ? `edupusula_snapshot_surum_org${orgId}` : null;
      const sayim = async () => ({ s: await db.getStudentCount(), e: await db.getExamCount(), r: await db.getResultCount() });
      let onceki = null;
      try { onceki = surumKey ? JSON.parse(localStorage.getItem(surumKey) || 'null') : null; } catch (e) { onceki = null; }
      let q = '';
      if (onceki && onceki.surum != null) {
        const simdi = await sayim();
        if (simdi.s === onceki.s && simdi.e === onceki.e && simdi.r === onceki.r && (onceki.bos || (simdi.s + simdi.e + simdi.r) > 0)) {
          q = `?surum=${encodeURIComponent(onceki.surum)}`;
        }
      }
      const res = await fetch('/api/admin/snapshot' + q);
      if (!res.ok) return { degisti: false, gonderildi };
      const snap = await res.json();
      if (snap.degismedi) return { degisti: false, gonderildi };
      const r = await db.replaceOwnDataFromServer(snap);
      if (surumKey && snap.surum != null) {
        const sonSayim = await sayim();
        const bos = (sonSayim.s + sonSayim.e + sonSayim.r) === 0;
        try { localStorage.setItem(surumKey, JSON.stringify(Object.assign({ surum: snap.surum, bos }, sonSayim))); } catch (e) { /* yoksay */ }
      }
      const degisti = !!(r && (r.before.students !== r.after.students || r.before.exams !== r.after.exams || r.before.results !== r.after.results));
      if (degisti) {
        console.info('Yerel veri sunucuyla eşlendi:', r);
        if (r.before.students + r.before.exams + r.before.results > 0) {
          UI.toast(`Bu cihazdaki veri sunucuyla eşlendi (${r.after.students} öğrenci, ${r.after.exams} deneme, ${r.after.results} sonuç).`, 'info', 6000);
        }
      }
      return { degisti, gonderildi };
    } catch (e) {
      console.warn('Sunucuyla eşleme yapılamadı (yerel veriyle devam):', e);
      return { degisti: false, gonderildi: false };
    }
  },

  // Bu cihazdaki gönderilmemiş değişiklikleri atıp sunucudaki veriyi yükler
  // (5B kaçış yolu: ör. onaylanmamış toplu silme bu cihazda takılı kaldıysa).
  async reloadFromServer() {
    const pending = (await db.readOutbox()).ops.length;
    const ok = await UI.confirm(
      pending
        ? `Bu cihazda sunucuya gönderilmemiş <b>${pending}</b> değişiklik var; bunlar <b>atılacak</b> ve sunucudaki veri yüklenecek. Devam edilsin mi?`
        : 'Sunucudaki güncel veri bu cihaza yeniden yüklenecek. Devam edilsin mi?',
      'Sunucudaki veriyi yeniden yükle');
    if (!ok) return;
    await db.discardOutbox();
    window.location.reload();
  },

  async navigateTo(page, data = {}, _isBack = false) {
    if (page === 'dashboard' && this._okulGeneliAnasayfa()) {
      return this.navigateTo('kokpit', { kokpitHash: '' }, _isBack);
    }
    // Öğrenci profilinden çıkınca ders adı bağlamı sıfırlanır (bkz. setSubjectGradeContext)
    if (page !== 'student-profile' && typeof setSubjectGradeContext === 'function') setSubjectGradeContext(null);
    // "Geri" ile gelinmiyorsa ve gerçekten farklı bir sayfaya (veya kokpit alt görünümüne) geçiliyorsa,
    // ayrıldığımız sayfayı (ve verisini) geçmiş yığınına ekle - bkz. goBack().
    const curKey = this.currentPage === 'kokpit' ? `kokpit:${(this._currentPageData && this._currentPageData.kokpitHash) || ''}` : this.currentPage;
    const nextKey = page === 'kokpit' ? `kokpit:${(data && data.kokpitHash) || ''}` : page;
    if (!_isBack && this.currentPage && curKey !== nextKey) {
      this._navHistory.push({ page: this.currentPage, data: Object.assign({}, this._currentPageData || {}) });
    }
    this._currentPageData = data;
    if (window.NavHistory) NavHistory.record(page, data);

    document.body.classList.toggle('okul-kokpit-aktif', page === 'kokpit');

    // Update active nav in sidebar and mobile bottom nav (alt sayfalar ana menü öğesini aktif tutar)
    const activeNavPage = { 'student-profile': 'students', 'exam-detail': 'exams', 'class-detail': 'students' }[page] || page;
    document.querySelectorAll('.nav-item[data-page]').forEach(item => {
      item.classList.toggle('active', page !== 'kokpit' && item.dataset.page === activeNavPage);
    });
    document.querySelectorAll('.mobile-nav-item[data-page]').forEach(item => {
      item.classList.toggle('active', item.dataset.page === (page === 'kokpit' ? 'dashboard' : activeNavPage));
    });
    if (page !== 'kokpit') {
      document.querySelectorAll('.nav-item[data-kokpit]').forEach(item => item.classList.remove('active'));
      document.querySelectorAll('.mobile-nav-item[data-kokpit-alt]').forEach(item => item.classList.remove('active'));
    }

    // Hide all sections, show target
    document.querySelectorAll('.page-section').forEach(s => s.classList.remove('active'));
    const section = document.getElementById(`page-${page}`);
    if (section) {
      section.classList.add('active');
    }

    // Update header title
    const titles = {
      kokpit: ['Okul Geneli', ''],
      dashboard: ['Anasayfa', 'Genel Bakış'],
      students: ['Öğrenciler', 'Tüm Öğrenciler'],
      'student-profile': ['Öğrenci Profili', ''],
      exams: ['Denemeler', 'Tüm Denemeler'],
      'exam-detail': ['Deneme Detayı', ''],
      'class-detail': [data.className ? `${data.className} Sınıfı` : 'Sınıf Detayı', ''],
      import: ['Veri Girişi', 'Manuel & Dosya İle'],
      'question-bank': ['Soru Girişi', 'PDF Yükle & Havuza Ekle'],
      reports: ['Raporlar', 'Dışa Aktarma & Paylaşım'],
      settings: ['Ayarlar', 'Veri Yönetimi'],
      users: ['Kullanıcılar', 'Öğretmen & Veli Hesapları'],
      'demo-talepleri': ['Demo Talepleri', 'EduPusula Tanıtım Sayfası'],
      schools: ['Okullar', 'Okul Yönetimi'],
      admins: ['Adminler', 'Admin Hesapları Yönetimi'],
      'system-logs': ['Sistem Logları', 'Denetim Kaydı'],
    };

    const [title, subtitle] = titles[page] || [page, ''];
    document.getElementById('page-title').innerHTML = `${title} <span>${subtitle}</span>`;

    this.currentPage = page;
    Analysis.destroyAllCharts();

    // Yerel IndexedDB kullanan sayfalara gecildiginde arka plan hazirligi henuz bitmediyse bekle
    if (page !== 'kokpit' && this._localDbReady) {
      await this._localDbReady;
    }

    // Render page content
    switch (page) {
      case 'kokpit':
        if (window.Kokpit && typeof window.Kokpit.spaAc === 'function') {
          const rAd = ((data && data.kokpitHash) || '').split('/')[0] || 'ana';
          this._okulMenuGuncelle(rAd);
          await window.Kokpit.spaAc({ okulId: this.currentUser?.organizationId });
        }
        break;
      case 'dashboard':
        // Faz I: Platform Sahibi/Admin Yardımcısı için "Anasayfa" artık
        // kendi okulunun öğrenci/sınıf detaylı eski panosu DEĞİL, platform
        // kontrol paneli (Okullar sayfasıyla aynı içerik) - bkz. yukarısı
        // 'nav-schools' yorumu. Kendi okullarının öğrenci/sınıf detayına
        // ulaşmak isterlerse Okullar tablosundan "Okula Gir" kullanırlar,
        // tıpkı başka bir okula girdikleri gibi.
        if (this.currentUser?.canManageSchools) {
          await Schools.render('page-dashboard');
        } else if (this.currentUser?.dataEntryOnly) {
          // Bölüm 2: Veri Giriş Admini operasyon odaklı kendi Anasayfa'sını
          // görür (öğrenci/sınıf karşılaştırma detayları DEĞİL).
          await this.renderDataAdminDashboard();
        } else if (this._okulGeneliAnasayfa()) {
          await this.navigateTo('kokpit', { kokpitHash: '' }, _isBack);
          return;
        } else {
          await this.renderDashboard();
        }
        break;
      case 'students':
        // Kendi okulu olmayan (saf) platform hesabı bir okul seçmeden
        // buraya düşerse yerel IndexedDB'si zaten boş olur - eskiden bu
        // sessizce boş bir liste gösterirdi, artık net bir seçim istemi
        // çıkar (bkz. showSchoolRequiredPrompt).
        if (this.needsActiveSchool()) {
          this.showSchoolRequiredPrompt('page-students');
        } else if (this.currentUser?.actsAsSuperAdmin && this.actingSchool) {
          // Bir okula "girmişken" bu sayfa tarayıcının yerel verisini
          // DEĞİL, o okulun sunucudaki verisini gösterir (bkz. schoolView.js).
          await SchoolView.renderStudents();
        } else {
          await this.renderStudents();
        }
        break;
      case 'student-profile':
        if (this.needsActiveSchool()) {
          this.showSchoolRequiredPrompt('page-student-profile');
        } else if (this.currentUser?.actsAsSuperAdmin && this.actingSchool) {
          await SchoolView.renderStudentProfile(data.studentId, data.examId);
        } else {
          await this.renderStudentProfile(data.studentId);
        }
        break;
      case 'exams':
        if (this.needsActiveSchool()) {
          this.showSchoolRequiredPrompt('page-exams');
        } else if (this.currentUser?.actsAsSuperAdmin && this.actingSchool) {
          await SchoolView.renderExams();
        } else {
          await this.renderExams();
        }
        break;
      case 'exam-detail':
        if (this.needsActiveSchool()) {
          this.showSchoolRequiredPrompt('page-exam-detail');
        } else if (this.currentUser?.actsAsSuperAdmin && this.actingSchool) {
          await SchoolView.renderExamDetail(data.examId);
        } else {
          await this.renderExamDetail(data.examId);
        }
        break;
      case 'class-detail':
        await this.renderClassDetail(data.className, data.examId);
        break;
      case 'import':
        // Veri Girişi (İçe Aktar) de okula-özel bir ekran - okulsuz platform
        // hesabı önce okul seçmeli (bkz. ImportModule.commitExam/commitStudent/
        // commitBatchResults, js/importCore.js - seçili okul varsa içe
        // aktarım sunucudaki o okulun verisine yazar, yoksa bu ekran hiç
        // açılmaz).
        if (this.needsActiveSchool()) {
          this.showSchoolRequiredPrompt('page-import');
        } else {
          await this.renderImport();
        }
        break;
      case 'question-bank':
        await this.renderQuestionBank();
        break;
      case 'reports':
        // Okulun kendi admini: renderReports() yerel IndexedDB'yi okur (5A ile
        // girişte sunucuyla eşlenmiş). Platform hesabı bir okula girmişken
        // ise yereli o okulun bayat kopyası olabilir - SchoolView.renderReports
        // sunucudan çalışır (2026-11-11: silinen denemeler görünüyor, yeniler
        // görünmüyordu).
        if (this.needsActiveSchool()) {
          this.showSchoolRequiredPrompt('page-reports');
        } else if (this.currentUser?.actsAsSuperAdmin && this.actingSchool) {
          // Okula girmişken yerel (bayat olabilen) kopya değil, sunucu verisi.
          await SchoolView.renderReports();
        } else {
          await this.renderReports();
        }
        break;
      case 'settings':
        await this.renderSettings();
        break;
      case 'users':
        await AdminUsers.render();
        break;
      case 'demo-talepleri':
        await DemoRequests.render();
        break;
      case 'schools':
        // Faz I: Platform Sahibi/Admin Yardımcısı (kendi okulu VAR) için
        // 'schools' artık ayrı bir sayfa değil, 'dashboard'un takma adı -
        // aynı içeriği İKİ farklı container'a (page-schools + page-dashboard)
        // basıp aynı id'leri (örn. #new-school-card) tekrarlamamak için
        // buraya düşen eski çağrılar (bkz. js/adminUsers.js) 'dashboard'a
        // yönlendirilir. Saf platform hesabı (kendi okulu YOK) için
        // değişmedi - onlar hâlâ doğrudan 'page-schools'a render eder.
        if (this.currentUser?.canManageSchools && this.currentUser?.organizationId) {
          await this.navigateTo('dashboard');
        } else {
          await Schools.render();
        }
        break;
      case 'admins':
        await Admins.render();
        break;
      case 'system-logs':
        await SystemLogs.render();
        break;
    }

    // Close mobile sidebar
    document.querySelector('.sidebar')?.classList.remove('open');
    document.querySelector('.sidebar-overlay')?.classList.remove('active');

    this._updateBackButton();
  },

  // Geçmiş yığınındaki bir önceki sayfaya döner (bkz. navigateTo); yığın boşsa ve
  // Okul Admini kabuğundaysak doğrudan Okul Geneli kokpitine döner.
  goBack() {
    const prev = this._navHistory.pop();
    if (!prev) {
      if (this._okulGeneliAnasayfa()) {
        this.navigateTo('kokpit', { kokpitHash: '' }, true);
      }
      return;
    }
    this.navigateTo(prev.page, prev.data, true);
  },

  _updateBackButton() {
    const btn = document.getElementById('nav-back-btn');
    if (!btn) return;
    const isSubPage = ['student-profile', 'exam-detail', 'class-detail'].includes(this.currentPage);
    btn.style.display = (this._navHistory.length > 0 || (this._okulGeneliAnasayfa() && isSubPage)) ? '' : 'none';
  },

  refreshCurrentPage() {
    this.navigateTo(this.currentPage, { studentId: this.currentStudentId });
  },

  // ---- Mobile Sidebar ----
  setupSidebar() {
    const toggle = document.getElementById('menu-toggle');
    const sidebar = document.querySelector('.sidebar');
    const overlay = document.querySelector('.sidebar-overlay');

    if (toggle) {
      toggle.addEventListener('click', () => {
        sidebar?.classList.toggle('open');
        overlay?.classList.toggle('active');
      });
    }

    if (overlay) {
      overlay.addEventListener('click', () => {
        sidebar?.classList.remove('open');
        overlay?.classList.remove('active');
      });
    }
  },

  // ========================================
  // PAGE RENDERERS
  // ========================================

  // ---- Dashboard ----
  // Öğretmen panelindeki /api/teacher/insights ile aynı mantık, burada
  // Dexie üzerinden okul geneli (tüm sınıflar) için istemci tarafında
  // hesaplanır - ayrı bir sunucu uç noktasına ihtiyaç yok.
  async buildDashboardInsights() {
    const [students, exams, allResults] = await Promise.all([
      db.getAllStudents(),
      db.getAllExams(),
      db.db.results.toArray(),
    ]);
    if (students.length === 0 || exams.length === 0) return null;

    const examMap = {};
    exams.forEach(e => { examMap[e.id] = e; });
    const studentMap = {};
    students.forEach(s => { studentMap[s.id] = s; });

    const byStudent = {};
    allResults.forEach(r => {
      const exam = examMap[r.examId];
      if (!exam) return;
      (byStudent[r.studentId] = byStudent[r.studentId] || []).push({
        examId: r.examId, examName: exam.name, examDate: exam.date,
        totalNet: db.calcTotalNet(r), subjects: r.subjects || {},
      });
    });
    Object.values(byStudent).forEach(list => list.sort((a, b) => new Date(a.examDate) - new Date(b.examDate)));

    // ---- 1) Son 3 denemede düşüşe geçen ders ----
    const declineCounts = {};
    Object.entries(byStudent).forEach(([sid, results]) => {
      if (results.length < 3) return;
      const last3 = results.slice(-3);
      const keys = new Set();
      last3.forEach(r => Object.keys(r.subjects).forEach(k => keys.add(k)));
      keys.forEach(key => {
        const nets = last3.map(r => r.subjects[key]?.net);
        if (nets.some(n => n == null)) return;
        if (nets[0] > nets[1] && nets[1] > nets[2]) {
          (declineCounts[key] = declineCounts[key] || []).push(Number(sid));
        }
      });
    });
    let decline = null;
    const declineEntries = Object.entries(declineCounts).sort((a, b) => b[1].length - a[1].length);
    if (declineEntries.length) {
      const [key, ids] = declineEntries[0];
      decline = { subjectKey: key, count: ids.length, students: ids.map(id => ({ id, firstName: studentMap[id].firstName, lastName: studentMap[id].lastName })) };
    }

    // ---- 2) Kişisel rekor kıran öğrenciler ----
    const personalRecords = [];
    Object.entries(byStudent).forEach(([sid, results]) => {
      if (results.length < 2) return;
      const nets = results.map(r => r.totalNet);
      const last = nets[nets.length - 1];
      const prevMax = Math.max(...nets.slice(0, -1));
      if (last >= prevMax && last > nets[nets.length - 2]) {
        const s = studentMap[sid];
        personalRecords.push({ id: Number(sid), firstName: s.firstName, lastName: s.lastName, totalNet: last, examName: results[results.length - 1].examName });
      }
    });

    // ---- 3) Okul geneli net trendi (son 10 deneme) ----
    const sortedExams = [...exams].sort((a, b) => new Date(a.date) - new Date(b.date));
    const averagesMap = await db.getAllExamsAverages();
    const trendExams = sortedExams
      .filter(e => averagesMap[e.id])
      .slice(-10)
      .map(e => ({ examId: e.id, examName: e.name, avgNet: averagesMap[e.id].totalNet }));
    let growthPct = null;
    if (trendExams.length >= 2 && trendExams[0].avgNet) {
      growthPct = Math.round((trendExams[trendExams.length - 1].avgNet - trendExams[0].avgNet) / trendExams[0].avgNet * 1000) / 10;
    }

    // ---- 4) Konu başarı haritası: cevap anahtarlı en güncel deneme ----
    let topicHeatmap = null, aiComment = null, belowAvgTopic = null;
    for (let i = sortedExams.length - 1; i >= 0; i--) {
      const analysis = await db.getExamTopicAnalysis(sortedExams[i].id);
      if (analysis && analysis.hasData) {
        topicHeatmap = analysis.topicStats.slice(0, 8);
        break;
      }
    }
    if (topicHeatmap && topicHeatmap.length) {
      const weakest = topicHeatmap[0];
      aiComment = `Öğrencilerin en çok zorlandığı alan ${weakest.kazanim} (%${weakest.successRate} başarı). Önümüzdeki hafta kısa bir tekrar yapılması öneriliyor.`;
      const overallAvg = topicHeatmap.reduce((s, t) => s + t.successRate, 0) / topicHeatmap.length;
      const weak = topicHeatmap.filter(t => t.successRate < overallAvg);
      if (weak.length) belowAvgTopic = weak.reduce((min, t) => t.successRate < min.successRate ? t : min, weak[0]);
    }

    // ---- 5) Öğrenci radarı ----
    const rising = [], attention = [], fluctuating = [];
    Object.entries(byStudent).forEach(([sid, results]) => {
      if (results.length < 2) return;
      const window = results.length >= 3 ? results.slice(-3) : results.slice(-2);
      const nets = window.map(r => r.totalNet);
      const s = studentMap[sid];
      const info = { id: Number(sid), firstName: s.firstName, lastName: s.lastName };
      let increasing = true, decreasing = true;
      for (let i = 0; i < nets.length - 1; i++) {
        if (!(nets[i] < nets[i + 1])) increasing = false;
        if (!(nets[i] > nets[i + 1])) decreasing = false;
      }
      if (increasing) rising.push(info);
      else if (decreasing) attention.push(info);
      else fluctuating.push(info);
    });

    return {
      priority: { decline, belowAvgTopic, personalRecords },
      trend: { exams: trendExams, growthPct },
      topicHeatmap, aiComment,
      radar: { rising, attention, fluctuating },
    };
  },

  openDeclineModal() {
    if (!this._insights?.priority?.decline) return;
    const d = this._insights.priority.decline;
    this._openInsightListModal(`${SUBJECT_LOOKUP[d.subjectKey]?.name || d.subjectKey} - Düşüş Gösteren Öğrenciler`,
      d.students.map(s => ({ ...s, onClick: () => this.navigateTo('student-profile', { studentId: s.id }) })));
  },

  _openInsightListModal(title, items) {
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay active';
    overlay.innerHTML = `
      <div class="modal">
        <div class="modal-header"><h2>${title}</h2><button class="modal-close" data-close>✕</button></div>
        <div class="modal-body" id="insight-list-modal-body"></div>
      </div>`;
    document.body.appendChild(overlay);
    document.body.style.overflow = 'hidden';
    const close = () => { overlay.remove(); document.body.style.overflow = ''; };
    overlay.addEventListener('click', (e) => { if (e.target === overlay || e.target.closest('[data-close]')) close(); });
    const body = overlay.querySelector('#insight-list-modal-body');
    items.forEach(item => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'radar-item';
      btn.style.padding = '12px';
      btn.textContent = `👤 ${item.firstName} ${item.lastName}`;
      btn.onclick = () => { close(); item.onClick(); };
      body.appendChild(btn);
    });
    if (!items.length) body.innerHTML = '<p class="text-muted">Kayıt bulunamadı.</p>';
  },

  openCongratsModal() {
    const records = (this._insights && this._insights.priority && this._insights.priority.personalRecords) || [];
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay active';
    overlay.innerHTML = `
      <div class="modal">
        <div class="modal-header"><h2>Tebrik Mesajları</h2><button class="modal-close" data-close>✕</button></div>
        <div class="modal-body">${records.length ? records.map((s, i) => {
          const msg = `Tebrikler ${s.firstName}! ${s.examName} denemesinde ${s.totalNet} net ile kişisel rekorunu kırdın. Bu tempoyla devam! 🎉`;
          return `<div class="summary-tile" style="margin-bottom:10px">
            <div class="stat-label">${s.firstName} ${s.lastName}</div>
            <p style="font-size:13.5px;margin-top:6px">${msg}</p>
            <button type="button" class="btn btn-primary btn-sm mt-2" data-send-congrats data-student-id="${s.id}" data-message="${msg.replace(/"/g, '&quot;')}">📨 Öğrenciye Gönder</button>
          </div>`;
        }).join('') : '<p class="text-muted">Henüz kişisel rekor kıran öğrenci yok.</p>'}</div>
      </div>`;
    document.body.appendChild(overlay);
    document.body.style.overflow = 'hidden';
    const close = () => { overlay.remove(); document.body.style.overflow = ''; };
    overlay.addEventListener('click', (e) => {
      if (e.target === overlay || e.target.closest('[data-close]')) { close(); return; }
      const sendBtn = e.target.closest('[data-send-congrats]');
      if (sendBtn) App.sendCongratsMessage(Number(sendBtn.dataset.studentId), sendBtn.dataset.message, sendBtn);
    });
  },

  async sendCongratsMessage(studentId, message, btn) {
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
      UI.toast('Mesaj öğrenciye gönderildi.', 'success');
    } catch (err) {
      btn.disabled = false;
      btn.textContent = '📨 Öğrenciye Gönder';
      UI.toast('Mesaj gönderilemedi: ' + err.message, 'danger');
    }
  },

  renderInsightSections(insights) {
    const priorityEl = document.getElementById('priority-cards');
    const heatEl = document.getElementById('heatmap-list');
    const aiEl = document.getElementById('ai-comment-text');
    const radarEl = document.getElementById('radar-columns');
    const growthEl = document.getElementById('dashboard-growth-caption');
    if (!priorityEl) return;

    if (!insights) {
      priorityEl.innerHTML = '<p class="text-muted">Yeterli veri birikince öneriler burada görünecek.</p>';
      heatEl.innerHTML = '<p class="text-muted">Henüz veri yok.</p>';
      radarEl.innerHTML = '<p class="text-muted">Henüz veri yok.</p>';
      return;
    }
    this._insights = insights;

    const cards = [];
    if (insights.priority.decline) {
      const d = insights.priority.decline;
      cards.push(`<div class="priority-card priority-critical">
        <span class="priority-label">🔴 Öncelikli</span>
        <p>${d.count} öğrencinin ${SUBJECT_LOOKUP[d.subjectKey]?.name || d.subjectKey} performansı son 3 denemede düşüş gösteriyor.</p>
        <button class="priority-action" onclick="App.openDeclineModal()">Öğrencileri Gör →</button>
      </div>`);
    }
    if (insights.priority.belowAvgTopic) {
      const t = insights.priority.belowAvgTopic;
      cards.push(`<div class="priority-card priority-warning">
        <span class="priority-label">🟠 Dikkat</span>
        <p>Okul genelinde <b>${t.kazanim}</b> konusu ortalamanın altında (%${t.successRate}).</p>
        <button class="priority-action" onclick="document.getElementById('dashboard-heatmap-card').scrollIntoView({behavior:'smooth'})">Konu Analizine Git →</button>
      </div>`);
    }
    if (insights.priority.personalRecords.length) {
      cards.push(`<div class="priority-card priority-success">
        <span class="priority-label">🟢 Başarı</span>
        <p>${insights.priority.personalRecords.length} öğrenci son denemede kişisel rekorunu kırdı! 🎉</p>
        <button class="priority-action" onclick="App.openCongratsModal()">Tebrik Mesajı Oluştur →</button>
      </div>`);
    }
    priorityEl.innerHTML = cards.length ? cards.join('') : '<p class="text-muted">Şu an öne çıkan bir durum yok - her şey yolunda görünüyor 🎉</p>';

    if (insights.topicHeatmap && insights.topicHeatmap.length) {
      heatEl.innerHTML = insights.topicHeatmap.map(t => {
        const cls = t.successRate < 50 ? 'hm-red' : t.successRate < 70 ? 'hm-yellow' : 'hm-green';
        const icon = t.successRate < 50 ? '🔴' : t.successRate < 70 ? '🟡' : '🟢';
        return `<div class="heatmap-row"><span class="heatmap-topic">${t.subjectName ? t.subjectName + ' - ' : ''}${t.kazanim}</span><span class="heatmap-score ${cls}">${icon} %${t.successRate}</span></div>`;
      }).join('');
    } else {
      heatEl.innerHTML = '<p class="text-muted">Cevap anahtarlı (optik) bir deneme olmadığı için konu haritası henüz oluşturulamıyor.</p>';
    }
    if (aiEl) aiEl.textContent = insights.aiComment || 'Henüz yeterli veri yok.';

    const col = (title, icon, items) => `
      <div class="radar-column">
        <h4>${icon} ${title}</h4>
        ${items.length ? items.map(s => `<button type="button" class="radar-item" onclick="App.navigateTo('student-profile', {studentId: ${s.id}})">${s.firstName} ${s.lastName}</button>`).join('') : '<p class="text-muted" style="font-size:12.5px">Yok</p>'}
      </div>`;
    radarEl.innerHTML = col('Yükselişte', '🚀', insights.radar.rising) + col('Takip Gerekli', '⚠️', insights.radar.attention) + col('Dalgalı Performans', '〰️', insights.radar.fluctuating);

    if (growthEl) {
      if (insights.trend.growthPct != null) {
        const dir = insights.trend.growthPct >= 0 ? 'gelişim' : 'gerileme';
        growthEl.textContent = `📈 Okul genelinde son ${insights.trend.exams.length} denemede %${Math.abs(insights.trend.growthPct)} ${dir} gözlemlendi.`;
      } else {
        growthEl.textContent = '';
      }
    }
  },

  _userLimitReached(currentCount) {
    const limit = this.currentUser?.userLimit;
    return !!limit && currentCount >= limit;
  },

  // Okul kullanıcı (öğrenci koltuğu) limiti uyarısı - admin-panel-prompt.md
  // bölüm 3 "limite %80-90 yaklaşıldığında uyarı rengi ve 'X kullanıcı
  // hakkınız kaldı' mesajı". Limit yoksa (sınırsız) hiçbir şey göstermez.
  _renderUserLimitBanner(studentCount) {
    const limit = this.currentUser?.userLimit;
    if (!limit) return '';
    const remaining = limit - studentCount;
    if (remaining <= 0) {
      return `<div class="card mt-2" style="border:1px solid rgba(244,63,94,0.4);background:rgba(244,63,94,0.08)">
        <p style="margin:0;color:#fb7185">🚫 Kullanıcı limitinize ulaştınız (${studentCount}/${limit}). Yeni öğrenci eklemek için platform yöneticinizle iletişime geçin.</p>
      </div>`;
    }
    if (remaining / limit <= 0.2) {
      return `<div class="card mt-2" style="border:1px solid rgba(251,191,36,0.4);background:rgba(251,191,36,0.08)">
        <p style="margin:0;color:#fbbf24">⚠️ ${remaining} kullanıcı hakkınız kaldı (${studentCount}/${limit}).</p>
      </div>`;
    }
    return '';
  },

  // Ana Sayfa Geliştirme Önerileri madde 10 (Hızlı İşlemler) - okul
  // seviyesindeki (Okul Admini/Veri Girişi Admini) dashboard için. Bugün
  // itibarıyla iki rol arasında UI seviyesinde bir ayrım yok (bkz. bu
  // oturumdaki daha önceki bulgu: DATA_ADMIN henüz frontend'de
  // kısıtlanmıyor) - bu yüzden tüm okul-seviyesi hesaplara aynı, tam set gösterilir.
  // Okul Admini kabugu: sol menu, logo ve alt kisim js/okulMenu.js'teki ORTAK
  // tanimdan kurulur (Okul Geneli sayfasiyla birebir ayni basliklar/sira).
  // Panel sayfalari (data-page) eskisi gibi sayfa yenilemeden acilir; Okul
  // Geneli/Subeler/Veri Durumu okul-kokpiti.html'e gider. Gorunum
  // css/kokpit/panel-kabuk.css'te (body.okul-kabuk altinda).
  openKokpitHref(rawHref) {
    try {
      const baz = new URL(window.location.href);
      const tam = new URL(rawHref || '#', baz.origin + baz.pathname);
      const cur = new URLSearchParams(window.location.search);
      const hash = decodeURIComponent(tam.hash.replace(/^#\/?/, ''));
      const isGenel = !hash;
      const pick = (k) => {
        if (tam.searchParams.has(k)) return tam.searchParams.get(k);
        if (rawHref && rawHref.startsWith('#')) return cur.get(k);
        return null;
      };
      const ctx = window.OkulMenu ? OkulMenu.okuCtx() : {};
      const seviye = isGenel ? null : (pick('seviye') || ctx.seviye || null);
      this.navigateTo('kokpit', {
        kokpitHash: hash,
        okul: pick('okul') || this.currentUser?.organizationId || ctx.okulId || null,
        seviye,
        donem: isGenel ? null : pick('donem'),
        bas: isGenel ? null : pick('bas'),
        bit: isGenel ? null : pick('bit'),
        sube: isGenel ? null : pick('sube'),
      });
    } catch (e) {
      this.navigateTo('kokpit', { kokpitHash: '' });
    }
  },

  _okulMenuGuncelle(aktifKokpitRota) {
    if (!window.OkulMenu || !this._okulGeneliAnasayfa()) return;
    const okulId = this.currentUser?.organizationId;
    const ogeler = OkulMenu.ogeler({ okulId });
    const nav = document.querySelector('.sidebar-nav');
    if (!nav) return;
    ogeler.forEach((o) => {
      if (o.baslik) return;
      const el = nav.querySelector(`[data-anahtar="${o.anahtar}"]`);
      if (!el) return;
      const lbl = el.querySelector('.nav-label');
      if (lbl) lbl.textContent = o.ad;
      if (o.kokpit != null) el.setAttribute('href', o.url);
      let rozetEl = el.querySelector('.okul-nav-rozet');
      if (o.rozet) {
        if (!rozetEl) {
          rozetEl = document.createElement('span');
          rozetEl.className = 'okul-nav-rozet';
          el.appendChild(rozetEl);
        }
        rozetEl.textContent = String(o.rozet);
        rozetEl.title = `${o.rozet} dikkat gerektiren durum`;
      } else if (rozetEl) {
        rozetEl.remove();
      }
    });
    if (aktifKokpitRota && this.currentPage === 'kokpit') {
      const esle = {
        ana: 'genel', kademe: 'kademe', uyarilar: 'kademe', ders: 'kademe',
        subeler: 'subeler', sube: 'subeler', veri: 'veri', ayarlar: 'kokpit-ayarlar',
      };
      const hedefAnahtar = esle[aktifKokpitRota] || 'genel';
      nav.querySelectorAll('.nav-item').forEach((el) => {
        el.classList.toggle('active', el.dataset.anahtar === hedefAnahtar);
      });
      const mBar = document.getElementById('mobile-bottom-nav');
      if (mBar) {
        const kademeOge = ogeler.find((x) => x.anahtar === 'kademe');
        const kLbl = mBar.querySelector('[data-anahtar="kademe"] .mobile-nav-label');
        if (kLbl && kademeOge) {
          const ctx = OkulMenu.okuCtx();
          kLbl.textContent = ctx.seviye ? `${ctx.seviye}. Sınıf` : 'Kademe';
        }
        mBar.querySelectorAll('.mobile-nav-item').forEach((el) => {
          if (el.dataset.menuAc) { el.classList.remove('active'); return; }
          const altEsle = { ana: 'genel', kademe: 'kademe', uyarilar: 'kademe', ders: 'kademe', subeler: 'kademe', sube: 'kademe' };
          el.classList.toggle('active', el.dataset.anahtar === (altEsle[aktifKokpitRota] || ''));
        });
      }
    }
  },

  _okulKabuguKur() {
    if (!window.OkulMenu) { document.body.classList.remove('okul-kabuk'); return; }
    document.body.classList.add('okul-kabuk');
    // Okul Geneli yalnizca aydinlik; secimi kalici degistirmeden aydinlik goster
    document.documentElement.setAttribute('data-theme', 'light');
    const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
    const okulId = this.currentUser.organizationId;
    const kapatCekmece = () => {
      document.querySelector('.sidebar')?.classList.remove('open');
      document.querySelector('.sidebar-overlay')?.classList.remove('active');
    };
    const nav = document.querySelector('.sidebar-nav');
    if (nav) {
      nav.innerHTML = OkulMenu.ogeler({ okulId }).map((o) => {
        if (o.baslik) return `<div class="nav-section-title${o.ilk ? ' okul-ilk-baslik' : ''}">${esc(o.baslik)}</div>`;
        const ikon = o.ikon ? `<span class="nav-icon" aria-hidden="true">${o.ikon}</span>` : '';
        const rozet = o.rozet ? `<span class="okul-nav-rozet" title="${o.rozet} dikkat gerektiren durum">${o.rozet}</span>` : '';
        if (o.spa) {
          return `<div class="nav-item" data-page="${o.spa}" data-anahtar="${o.anahtar}" role="link" tabindex="0">${ikon}<span class="nav-label">${esc(o.ad)}</span></div>`;
        }
        return `<a class="nav-item" data-kokpit="${esc(o.kokpit)}" data-anahtar="${o.anahtar}" href="${esc(o.url)}">${ikon}<span class="nav-label">${esc(o.ad)}</span>${rozet}</a>`;
      }).join('');
      nav.querySelectorAll('.nav-item[data-page]').forEach((el) => el.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') { e.preventDefault(); el.click(); }
      }));
      nav.querySelectorAll('.nav-item[data-kokpit]').forEach((el) => el.addEventListener('click', (e) => {
        if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        kapatCekmece();
        this.openKokpitHref(el.getAttribute('href'));
      }));
    }
    const head = document.querySelector('.sidebar-header');
    if (head) {
      head.innerHTML = `<div class="okul-kabuk-ust-satir"><a class="okul-kabuk-marka" href="/okul-kokpiti.html?okul=${encodeURIComponent(okulId)}#">
        <span class="okul-kabuk-isaret" aria-hidden="true"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M15.5 8.5 13 13l-4.5 2.5L11 11z"/></svg></span>
        <span>EduPusula</span></a>
        <button type="button" class="okul-kabuk-kapat" aria-label="Menüyü kapat">✕</button></div>`;
      const marka = head.querySelector('.okul-kabuk-marka');
      if (marka) {
        marka.addEventListener('click', (e) => {
          if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
          e.preventDefault();
          kapatCekmece();
          this.openKokpitHref(marka.getAttribute('href'));
        });
      }
      const kapatBtn = head.querySelector('.okul-kabuk-kapat');
      if (kapatBtn) kapatBtn.addEventListener('click', kapatCekmece);
    }
    const foot = document.querySelector('.sidebar-footer');
    if (foot) {
      const bootAd = (window.__OKUL_BOOT__ && window.__OKUL_BOOT__.okulAd) || '';
      foot.innerHTML = `<div class="okul-kabuk-alt"><div class="okul-kabuk-alt-kimlik"><strong>Okul Admini</strong><span id="okul-kabuk-okul">${esc(bootAd)}</span></div>
        <button type="button" class="okul-kabuk-cikis" onclick="AdminUsers.logout()">Çıkış yap</button></div>`;
      if (!bootAd) {
        fetch('/api/kokpit/okullar', { credentials: 'same-origin' }).then((r) => (r.ok ? r.json() : null)).then((d) => {
          const o = d && d.okullar && d.okullar.find((x) => x.id === okulId);
          const el = document.getElementById('okul-kabuk-okul');
          if (o && el) el.textContent = o.ad;
        }).catch(() => {});
      }
    }
    // Dikey telefonda basparmak erisimi icin kurumsal 5'li alt cubuk (yatayda CSS ile gizlenir)
    const mBar = document.getElementById('mobile-bottom-nav');
    if (mBar && OkulMenu.ikonlar) {
      const ik = OkulMenu.ikonlar;
      const ctx = OkulMenu.okuCtx();
      const kademeEtiket = ctx.seviye ? `${ctx.seviye}. Sınıf` : 'Kademe';
      const menuSvg = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="4" y1="6" x2="20" y2="6"/><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="18" x2="20" y2="18"/></svg>';
      mBar.innerHTML = `
        <button type="button" class="mobile-nav-item active" data-kokpit-alt="" data-anahtar="genel">
          <span class="mobile-nav-icon" aria-hidden="true">${ik.genel}</span>
          <span class="mobile-nav-label">Genel</span>
        </button>
        <button type="button" class="mobile-nav-item" data-kokpit-alt="kademe" data-anahtar="kademe">
          <span class="mobile-nav-icon" aria-hidden="true">${ik.kademe}</span>
          <span class="mobile-nav-label">${esc(kademeEtiket)}</span>
        </button>
        <button type="button" class="mobile-nav-item" data-page="exams" data-anahtar="denemeler">
          <span class="mobile-nav-icon" aria-hidden="true">${ik.denemeler}</span>
          <span class="mobile-nav-label">Denemeler</span>
        </button>
        <button type="button" class="mobile-nav-item" data-page="students" data-anahtar="ogrenciler">
          <span class="mobile-nav-icon" aria-hidden="true">${ik.ogrenciler}</span>
          <span class="mobile-nav-label">Öğrenciler</span>
        </button>
        <button type="button" class="mobile-nav-item" data-menu-ac="1">
          <span class="mobile-nav-icon" aria-hidden="true">${menuSvg}</span>
          <span class="mobile-nav-label">Menü</span>
        </button>`;
      mBar.querySelectorAll('[data-kokpit-alt]').forEach((btn) => btn.addEventListener('click', () => {
        kapatCekmece();
        const h = btn.dataset.kokpitAlt || '';
        this.openKokpitHref(h ? `#${h}` : '#');
      }));
      const menuBtn = mBar.querySelector('[data-menu-ac]');
      if (menuBtn) {
        menuBtn.addEventListener('click', () => {
          const sb = document.querySelector('.sidebar');
          const ov = document.querySelector('.sidebar-overlay');
          const acik = sb?.classList.toggle('open');
          ov?.classList.toggle('active', !!acik);
        });
      }
    }
    document.body.classList.add('okul-kabuk-hazir');
  },

  // Kendi okulu olan, platform/veri giris/delege OLMAYAN okul admini mi?
  // (server: kokpit.varsayilan_acilis ile ayni kural)
  _okulGeneliAnasayfa() {
    const u = this.currentUser || {};
    return u.role === 'admin' && !!u.organizationId && !u.canManageSchools && !u.dataEntryOnly && !u.isDelegateAdmin;
  },

  _renderQuickActions() {
    return `
      <div class="card mt-2">
        <div class="card-header"><h3 class="card-title"><span class="card-icon">⚡</span> Hızlı İşlemler</h3></div>
        <div style="display:flex;flex-wrap:wrap;gap:10px">
          <button class="btn btn-secondary btn-sm" onclick="App.showAddStudentModal()">➕ Öğrenci Ekle</button>
          <button class="btn btn-secondary btn-sm" onclick="App.navigateTo('users')">👤 Kullanıcı Ekle</button>
          <button class="btn btn-secondary btn-sm" onclick="App.showAddExamModal()">📝 Yeni Deneme</button>
          <button class="btn btn-secondary btn-sm" onclick="App.navigateTo('import')">📥 Veri Girişi</button>
          <button class="btn btn-secondary btn-sm" onclick="App.navigateTo('question-bank')">📝 Soru Girişi</button>
          <button class="btn btn-secondary btn-sm" onclick="App.navigateTo('reports')">📊 Rapor Oluştur</button>
        </div>
      </div>
    `;
  },

  // Bölüm 2 (yeni master prompt): Veri Giriş Admini'nin operasyon odaklı
  // Anasayfa'sı. /api/data-admin/dashboard'daki 4 sinyali gösterir - master
  // prompt'un istediği "bekleyen dosya/hatalı dosya/işleme başarı oranı"
  // backend'de karşılığı olmadığı için buraya alınmadı (bkz. o ucun
  // docstring'i - Veri Girişi sayfası tamamen tarayıcı-içi, kuyruk/durum
  // takibi hiç yok).
  async renderDataAdminDashboard() {
    const container = document.getElementById('page-dashboard');
    const greetingName = this.currentUser?.displayName || 'Yöneticim';
    const todayStr = new Date().toLocaleDateString('tr-TR', { day: 'numeric', month: 'long', year: 'numeric' });

    container.innerHTML = `<p class="text-muted">Yükleniyor...</p>`;
    let data = null;
    try {
      const res = await fetch('/api/data-admin/dashboard');
      if (!res.ok) throw new Error((await res.json()).error || 'Veriler yüklenemedi.');
      data = await res.json();
    } catch (err) {
      container.innerHTML = `<p class="text-muted">❌ ${err.message}</p>`;
      return;
    }

    const lastSyncText = data.lastSync
      ? `${new Date(data.lastSync.at).toLocaleString('tr-TR')} · ${data.lastSync.totalRecords} kayıt`
      : 'Henüz senkronizasyon yapılmadı';

    container.innerHTML = `
      <div class="greeting-header">
        <div>
          <div class="greeting-title">👋 Hoş Geldiniz, ${greetingName}! 📥</div>
          <p class="greeting-sub">Öğrenci kayıtlarını ve deneme sonuçlarını güncel tutun.</p>
        </div>
        <div class="greeting-date">📅 ${todayStr}</div>
      </div>

      <div class="card mt-2">
        <div class="card-header"><h3 class="card-title"><span class="card-icon">⚡</span> Hızlı İşlemler</h3></div>
        <div style="display:flex;flex-wrap:wrap;gap:10px">
          <button class="btn btn-secondary btn-sm" onclick="App.showAddStudentModal()">➕ Öğrenci Ekle</button>
          <button class="btn btn-secondary btn-sm" onclick="App.navigateTo('import')">📥 Veri Girişi</button>
          <button class="btn btn-secondary btn-sm" onclick="App.navigateTo('students')">⚠️ Hataları Görüntüle</button>
        </div>
      </div>

      <div class="stats-grid stats-grid-compact mt-2">
        <div class="stat-card stat-card-link" onclick="App.navigateTo('students')" title="Öğrenciler sayfasına git">
          <div class="stat-icon purple">👥</div>
          <div class="stat-value">${data.totalStudents}</div>
          <div class="stat-label">Toplam Öğrenci</div>
        </div>
        <div class="stat-card stat-card-link" onclick="App.navigateTo('students')" title="Sınıfı eksik öğrencileri gör">
          <div class="stat-icon orange">⚠️</div>
          <div class="stat-value">${data.missingClassCount}</div>
          <div class="stat-label">Sınıfı Atanmamış Öğrenci</div>
        </div>
        <div class="stat-card">
          <div class="stat-icon blue">🔄</div>
          <div class="stat-value" style="font-size:14px">${lastSyncText}</div>
          <div class="stat-label">Son Senkronizasyon</div>
        </div>
        <div class="stat-card ${data.latestExam ? 'stat-card-link' : ''}" ${data.latestExam ? `onclick="App.navigateTo('exam-detail', {examId: ${data.latestExam.id}})"` : ''}>
          <div class="stat-icon green">📝</div>
          <div class="stat-value">${data.latestExam ? data.latestExam.missingResultsCount : '-'}</div>
          <div class="stat-label">${data.latestExam ? `"${data.latestExam.name}" - Sonucu Eksik` : 'Deneme Yok'}</div>
        </div>
      </div>
    `;
  },

  async renderDashboard() {
    const container = document.getElementById('page-dashboard');
    const studentCount = await db.getStudentCount();
    const examCount = await db.getExamCount();
    const resultCount = await db.getResultCount();

    // Get latest exam info
    const exams = await db.getAllExams();
    let latestExam = exams[0];
    let latestAvg = latestExam ? await db.getExamAverages(latestExam.id) : null;

    // Get alerts
    const alerts = await db.getAllAlerts();
    const criticalAlerts = alerts.filter(a => a.type === 'critical');
    const warningAlerts = alerts.filter(a => a.type === 'warning');

    const greetingName = this.currentUser?.displayName || 'Yöneticim';
    const todayStr = new Date().toLocaleDateString('tr-TR', { day: 'numeric', month: 'long', year: 'numeric' });

    container.innerHTML = `
      <div class="greeting-header">
        <div>
          <div class="greeting-title">👋 Hoş Geldiniz, ${greetingName}! 🧭</div>
          <p class="greeting-sub">Okulunuzun gelişimini takip edin, sorunları erken fark edin ve doğru yönlendirmeler yapın.</p>
        </div>
        <div class="greeting-date">📅 ${todayStr}</div>
      </div>

      ${this._renderUserLimitBanner(studentCount)}
      ${this._renderQuickActions()}

      <!-- Stats (küçük/sıkışık) -->
      <div class="stats-grid stats-grid-compact">
        <div class="stat-card">
          <div class="stat-icon purple">👥</div>
          <div class="stat-value">${studentCount}</div>
          <div class="stat-label">Toplam Öğrenci</div>
        </div>
        <div class="stat-card stat-card-link" onclick="App.navigateTo('exams')" title="Denemeler sayfasına git">
          <div class="stat-icon blue">📝</div>
          <div class="stat-value">${examCount}</div>
          <div class="stat-label">Toplam Deneme</div>
        </div>
        <div class="stat-card">
          <div class="stat-icon green">📊</div>
          <div class="stat-value">${latestAvg ? latestAvg.totalNet.toFixed(1) : '-'}</div>
          <div class="stat-label">Son Deneme Ort. Net</div>
          ${latestExam ? `<div class="stat-change up">${latestExam.name}</div>` : ''}
        </div>
        <div class="stat-card">
          <div class="stat-icon orange">⚠️</div>
          <div class="stat-value">${criticalAlerts.length + warningAlerts.length}</div>
          <div class="stat-label">Dikkat Gerektiren</div>
          ${criticalAlerts.length > 0 ? `<div class="stat-change down">${criticalAlerts.length} kritik</div>` : ''}
        </div>
      </div>

      <!-- EduPusula Öneriyor -->
      <div class="card mt-2">
        <div class="card-header"><h3 class="card-title"><span class="card-icon">🧭</span> EduPusula Öneriyor</h3></div>
        <div id="priority-cards" class="priority-cards"><p class="text-muted">Yükleniyor...</p></div>
      </div>

      <!-- Büyük Öğrenci Arama -->
      <div class="card dashboard-search-card mt-2">
        <h3>🔍 Öğrenci Bul</h3>
        <p class="text-muted">İsim veya okul numarası yazarak bir öğrencinin profiline anında ulaşın</p>
        <div class="dashboard-search-wrap">
          <span class="dashboard-search-icon">🔍</span>
          <input type="text" id="dashboard-student-search" class="dashboard-search-input" placeholder="Öğrenci adı veya okul numarası yazın...">
        </div>
        <div id="dashboard-search-results" class="dashboard-search-results"></div>
      </div>

      <!-- Sınıf Karşılaştırma -->
      <div class="card mt-2">
        <div class="card-header">
          <h3 class="card-title"><span class="card-icon">🏫</span> Sınıf Karşılaştırma</h3>
        </div>
        <div class="class-compare-filters">
          <div class="form-group" style="margin-bottom:0">
            <label class="form-label">Deneme</label>
            <select class="form-select" id="dash-class-exam-select" onchange="App.onDashboardClassExamChange()">
              ${exams.map(e => `<option value="${e.id}">[${EXAM_TYPE_LABELS[e.examType] || 'LGS'}] ${e.name}</option>`).join('')}
            </select>
          </div>
          <div class="form-group" style="margin-bottom:0">
            <label class="form-label">Kademe</label>
            <select class="form-select" id="dash-class-grade-select" onchange="App.onDashboardClassGradeChange()"></select>
          </div>
          <div class="form-group" style="margin-bottom:0">
            <label class="form-label">Şube</label>
            <select class="form-select" id="dash-class-section-select" onchange="App.onDashboardClassSectionSelected()"></select>
          </div>
        </div>
        <div id="dash-class-comparison-body"></div>
      </div>

      <div class="grid-2 mt-2">
        <!-- School Average Trend -->
        <div class="card">
          <div class="card-header">
            <h3 class="card-title"><span class="card-icon">📈</span> Okul Ortalama Trendi</h3>
          </div>
          <div class="chart-container" style="height:300px">
            <canvas id="dashboard-school-trend"></canvas>
          </div>
          <p class="text-muted" id="dashboard-growth-caption" style="margin-top:6px;font-size:13px"></p>
        </div>

        <!-- Alerts -->
        <div class="card">
          <div class="card-header">
            <h3 class="card-title"><span class="card-icon">🔔</span> Uyarılar</h3>
            <span class="badge badge-danger">${alerts.length}</span>
          </div>
          <div id="dashboard-alerts" style="max-height:300px;overflow-y:auto">
            ${alerts.length === 0 ? '<div class="empty-state" style="padding:30px"><p class="text-muted">Henüz uyarı yok. En az 2 deneme sonucu girdikten sonra uyarılar burada görünecek.</p></div>' : ''}
            ${alerts.slice(0, 15).map(alert => `
              <div class="alert-card alert-${alert.type === 'critical' ? 'critical' : alert.type === 'warning' ? 'warning' : 'success'}"
                   onclick="App.navigateTo('student-profile', { studentId: ${alert.student.id} })" style="cursor:pointer">
                <div class="alert-icon">${alert.type === 'critical' ? '🔴' : alert.type === 'warning' ? '🟠' : '🟢'}</div>
                <div class="alert-content">
                  <h4>${alert.student.firstName} ${alert.student.lastName}</h4>
                  <p>${alert.subject.name}: ${alert.diff > 0 ? '+' : ''}${alert.diff.toFixed(2)} net (${alert.examName})</p>
                </div>
              </div>
            `).join('')}
          </div>
        </div>
      </div>

      <!-- Latest Exam Subject Averages -->
      ${latestExam && latestAvg ? `
      <div class="card mt-2">
        <div class="card-header">
          <h3 class="card-title"><span class="card-icon">📊</span> ${latestExam.name} - Ders Ortalamaları</h3>
          <button class="btn btn-secondary btn-sm" onclick="App.navigateTo('exam-detail', { examId: ${latestExam.id} })">Detay →</button>
        </div>
        <div class="chart-container" style="height:250px">
          <canvas id="dashboard-latest-subjects"></canvas>
        </div>
      </div>
      ` : ''}

      <!-- Konu Başarı Haritası -->
      <div class="card mt-2" id="dashboard-heatmap-card">
        <div class="card-header"><h3 class="card-title"><span class="card-icon">🔥</span> Konu Başarı Haritası</h3></div>
        <div class="heatmap-grid">
          <div id="heatmap-list"><p class="text-muted">Yükleniyor...</p></div>
          <div class="ai-comment-box">
            <span class="ai-comment-label">🤖 Edu AI</span>
            <span id="ai-comment-text">Henüz yeterli veri yok.</span>
          </div>
        </div>
      </div>

      <!-- Öğrenci Radarı -->
      <div class="card mt-2">
        <div class="card-header"><h3 class="card-title"><span class="card-icon">🎯</span> Öğrenci Durumları</h3></div>
        <div id="radar-columns" class="radar-columns"><p class="text-muted">Yükleniyor...</p></div>
      </div>
    `;

    // Render charts
    if (examCount > 0) {
      await Analysis.renderSchoolAverageTrendChart('dashboard-school-trend');
    }
    if (latestExam && latestAvg) {
      Analysis.renderExamSubjectBarsChart('dashboard-latest-subjects', latestAvg, latestExam.examType);
    }

    this.setupDashboardSearch();
    if (exams.length > 0) {
      await this.onDashboardClassGradeChange(true);
    } else {
      document.getElementById('dash-class-comparison-body').innerHTML =
        '<div class="empty-state" style="padding:24px"><p class="text-muted">Karşılaştırma için önce bir deneme ve sonuç girilmeli.</p></div>';
    }

    // EduPusula Öneriyor / Konu Haritası / Öğrenci Radarı
    this.buildDashboardInsights().then(insights => this.renderInsightSections(insights));
  },

  // ---- Anasayfa: Büyük Öğrenci Arama ----
  setupDashboardSearch() {
    const input = document.getElementById('dashboard-student-search');
    const results = document.getElementById('dashboard-search-results');
    if (!input || !results) return;

    let timeout;
    input.addEventListener('input', () => {
      clearTimeout(timeout);
      timeout = setTimeout(async () => {
        const query = input.value.trim();
        if (query.length < 1) {
          results.innerHTML = '';
          return;
        }
        const students = await db.searchStudents(query);
        if (students.length === 0) {
          results.innerHTML = '<div class="search-result-item"><p class="text-muted">Sonuç bulunamadı</p></div>';
          return;
        }
        results.innerHTML = students.map(s => `
          <div class="search-result-item" onclick="App.navigateTo('student-profile', { studentId: ${s.id} })">
            <div class="result-avatar">${UI.avatar()}</div>
            <div class="result-info">
              <h4>${s.firstName} ${s.lastName}</h4>
              <p>${s.schoolNumber} • ${s.className || '-'}</p>
            </div>
          </div>
        `).join('');
      }, 250);
    });
  },

  // ---- Anasayfa: Sınıf Karşılaştırma ----
  // "5/A", "7/C" gibi normalize edilmiş sınıf adını { grade: '5', section: 'A' } olarak ayırır.
  parseClassName(className) {
    if (!className) return { grade: null, section: null };
    const parts = String(className).split('/');
    if (parts.length === 2 && parts[0] && parts[1]) return { grade: parts[0], section: parts[1] };
    return { grade: null, section: null };
  },

  async onDashboardClassExamChange() {
    await this.onDashboardClassGradeChange(true);
  },

  // Deneme değiştiğinde (veya ilk yüklemede) kademe listesini o denemedeki
  // sonuçlardan yeniden kurar; keepSelection=true iken mevcut kademe seçimi
  // (varsa) korunmaya çalışılır.
  async onDashboardClassGradeChange(rebuildGrades = false) {
    const examId = parseInt(document.getElementById('dash-class-exam-select')?.value);
    const gradeSelect = document.getElementById('dash-class-grade-select');
    if (!examId || !gradeSelect) return;

    if (rebuildGrades) {
      const rankings = await db.getExamRankings(examId);
      const grades = new Set();
      rankings.forEach(r => {
        const { grade } = this.parseClassName(r.student?.className);
        if (grade) grades.add(grade);
      });
      const sortedGrades = [...grades].sort((a, b) => parseFloat(a) - parseFloat(b));
      const prevValue = gradeSelect.value;
      gradeSelect.innerHTML =
        `<option value="">Tüm Kademeler</option>` +
        sortedGrades.map(g => `<option value="${g}">${g}. Sınıflar</option>`).join('');
      if (sortedGrades.includes(prevValue)) gradeSelect.value = prevValue;
    }

    await this.refreshDashboardSectionOptions();
  },

  async refreshDashboardSectionOptions() {
    const examId = parseInt(document.getElementById('dash-class-exam-select')?.value);
    const grade = document.getElementById('dash-class-grade-select')?.value || '';
    const sectionSelect = document.getElementById('dash-class-section-select');
    if (!examId || !sectionSelect) return;

    const rankings = await db.getExamRankings(examId);
    const sections = new Set();
    rankings.forEach(r => {
      const parsed = this.parseClassName(r.student?.className);
      if (!parsed.grade) return;
      if (grade && parsed.grade !== grade) return;
      sections.add(`${parsed.grade}/${parsed.section}`);
    });
    const sortedSections = [...sections].sort();
    sectionSelect.innerHTML =
      `<option value="">Bir şube seçin (sınıf sayfasına gider)</option>` +
      sortedSections.map(s => `<option value="${s}">${s} Şubesi</option>`).join('');

    await this.renderDashboardClassComparison();
  },

  // Şube açılır menüsünden bir şube seçilince doğrudan o sınıfın kendi
  // sayfasına gidilir (öğrenci bazlı karşılaştırma artık orada).
  onDashboardClassSectionSelected() {
    const section = document.getElementById('dash-class-section-select')?.value;
    const examId = parseInt(document.getElementById('dash-class-exam-select')?.value);
    if (section) {
      this.navigateTo('class-detail', { className: section, examId });
    }
  },

  async renderDashboardClassComparison() {
    const body = document.getElementById('dash-class-comparison-body');
    const examId = parseInt(document.getElementById('dash-class-exam-select')?.value);
    const grade = document.getElementById('dash-class-grade-select')?.value || '';
    if (!body || !examId) return;

    const rankings = await db.getExamRankings(examId);

    // Şubeler her zaman sadece ORTALAMA net ile karşılaştırılır — başka
    // şubeler sadece ORTALAMA net ile karşılaştırılır — başka sınıfların
    // öğrenci bazlı verisi gösterilmez.
    const byClass = {};
    rankings.forEach(r => {
      const parsed = this.parseClassName(r.student?.className);
      if (!parsed.grade) return;
      if (grade && parsed.grade !== grade) return;
      const key = `${parsed.grade}/${parsed.section}`;
      if (!byClass[key]) byClass[key] = [];
      byClass[key].push(r.totalNet);
    });

    const classAverages = Object.entries(byClass)
      .map(([cls, nets]) => ({ cls, avg: nets.reduce((a, b) => a + b, 0) / nets.length, count: nets.length }))
      .sort((a, b) => b.avg - a.avg);

    if (classAverages.length === 0) {
      body.innerHTML = '<div class="empty-state" style="padding:20px"><p class="text-muted">Seçilen kademede sınıf bilgisi girilmiş sonuç bulunamadı</p></div>';
      return;
    }

    const maxAvg = classAverages[0].avg || 1;
    body.innerHTML = `
      <h4 style="font-size:13px;font-weight:700;margin-bottom:10px;color:var(--text-muted)">${grade ? grade + '. Sınıflar Arası' : 'Tüm Kademeler'} Ortalama Net Karşılaştırması</h4>
      ${classAverages.map((c, i) => `
        <div class="class-compare-row" onclick="App.navigateTo('class-detail', { className: '${c.cls}', examId: ${examId} })">
          <div class="rank-badge">${i + 1}</div>
          <div style="flex:1;min-width:0">
            <div style="font-weight:700;font-size:13.5px">${c.cls} <span class="text-muted" style="font-weight:400;font-size:12px">(${c.count} öğrenci)</span></div>
            <div class="class-compare-bar-track" style="margin-top:4px"><div class="class-compare-bar-fill" style="width:${Math.max(4, (c.avg / maxAvg) * 100)}%"></div></div>
          </div>
          <div class="font-mono font-bold" style="min-width:52px;text-align:right">${UI.formatNet(c.avg)}</div>
        </div>
      `).join('')}
      <p class="text-muted" style="font-size:12px;margin-top:8px">💡 Bir satıra tıklayarak o şubenin kendi sayfasına gidebilirsiniz.</p>
    `;
  },

  // ---- Sınıf Detay Sayfası ----
  // Anasayfa'daki sınıf karşılaştırmasından bir şube seçilince buraya gelinir.
  // Sol: sınıfın sıralaması. Sağ: sadece bu sınıfa ait dikkat edilmesi
  // gereken öğrenciler. Alt: seçili denemeye göre ders bazlı ortalamalar ve
  // tüm denemelerdeki sınıf net trendi. Anasayfa'ya dönüş sol menüdeki
  // "Anasayfa" öğesiyle yapılır.
  async renderClassDetail(className, examId) {
    const container = document.getElementById('page-class-detail');
    if (!className) {
      container.innerHTML = '<div class="card"><div class="empty-state"><h3>Sınıf seçilmedi</h3><p class="text-muted">Anasayfa\'daki Sınıf Karşılaştırma bölümünden bir şube seçin.</p></div></div>';
      return;
    }

    const allExams = await db.getAllExams();
    const selectedExamId = (examId && allExams.some(e => e.id === examId)) ? examId : (allExams[0]?.id || null);

    container.innerHTML = `
      <div class="card">
        <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px">
          <h3 class="card-title"><span class="card-icon">🏫</span> ${className} Sınıfı</h3>
          <div style="display:flex;gap:8px;align-items:center">
            <label class="form-label" style="margin:0;white-space:nowrap">Deneme:</label>
            <select class="form-select" id="class-detail-exam-select" style="width:auto" onchange="App.onClassDetailExamChange('${className}')">
              ${allExams.map(e => `<option value="${e.id}" ${selectedExamId === e.id ? 'selected' : ''}>[${EXAM_TYPE_LABELS[e.examType] || 'LGS'}] ${e.name}</option>`).join('')}
            </select>
          </div>
        </div>
      </div>

      <div class="grid-2 mt-2">
        <div class="card">
          <div class="card-header"><h3 class="card-title"><span class="card-icon">📋</span> Sınıf Sıralaması</h3></div>
          <div id="class-detail-ranking"></div>
        </div>
        <div class="card">
          <div class="card-header"><h3 class="card-title"><span class="card-icon">🔔</span> Dikkat Edilmesi Gerekenler</h3></div>
          <div id="class-detail-alerts"></div>
        </div>
      </div>

      <div class="card mt-2">
        <div class="card-header"><h3 class="card-title"><span class="card-icon">📊</span> Ders Bazlı Ortalamalar <span class="text-muted" style="font-weight:400;font-size:12px">(seçili deneme)</span></h3></div>
        <div class="chart-container" style="height:280px"><canvas id="class-detail-subject-chart"></canvas></div>
      </div>

      <div class="card mt-2">
        <div class="card-header"><h3 class="card-title"><span class="card-icon">📈</span> Sınıf Net Trendi <span class="text-muted" style="font-weight:400;font-size:12px">(tüm denemeler)</span></h3></div>
        <div class="chart-container" style="height:280px"><canvas id="class-detail-trend-chart"></canvas></div>
      </div>
    `;

    if (!selectedExamId) {
      document.getElementById('class-detail-ranking').innerHTML = '<div class="empty-state" style="padding:24px"><p class="text-muted">Henüz deneme sonucu yok</p></div>';
      return;
    }
    await this.renderClassDetailBody(className, selectedExamId);
  },

  async onClassDetailExamChange(className) {
    const examId = parseInt(document.getElementById('class-detail-exam-select')?.value);
    await this.renderClassDetailBody(className, examId);
  },

  async renderClassDetailBody(className, examId) {
    const rankingEl = document.getElementById('class-detail-ranking');
    const alertsEl = document.getElementById('class-detail-alerts');
    if (!rankingEl || !alertsEl || !examId) return;

    const [rankings, exam, allAlerts] = await Promise.all([
      db.getExamRankings(examId),
      db.getExam(examId),
      db.getAllAlerts(),
    ]);

    const classRows = rankings
      .filter(r => r.student?.className === className)
      .sort((a, b) => b.totalNet - a.totalNet);

    // ---- Sol: sınıf sıralaması ----
    if (classRows.length === 0) {
      rankingEl.innerHTML = '<div class="empty-state" style="padding:24px"><p class="text-muted">Bu sınıfın seçilen denemede sonucu yok</p></div>';
    } else {
      const maxNet = classRows[0].totalNet || 1;
      rankingEl.innerHTML = classRows.map((r, i) => `
        <div class="class-compare-row" onclick="App.navigateTo('student-profile', { studentId: ${r.studentId} })">
          <div class="rank-badge">${i + 1}</div>
          <div style="flex:1;min-width:0">
            <div style="font-weight:600;font-size:13.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${r.student?.firstName || ''} ${r.student?.lastName || ''}</div>
            <div class="class-compare-bar-track" style="margin-top:4px"><div class="class-compare-bar-fill" style="width:${Math.max(4, (r.totalNet / maxNet) * 100)}%"></div></div>
          </div>
          <div class="font-mono font-bold" style="min-width:52px;text-align:right">${UI.formatNet(r.totalNet)}</div>
        </div>
      `).join('');
    }

    // ---- Sağ: sadece bu sınıfa ait uyarılar ----
    const classAlerts = allAlerts.filter(a => a.student?.className === className);
    if (classAlerts.length === 0) {
      alertsEl.innerHTML = '<div class="empty-state" style="padding:24px"><p class="text-muted">Bu sınıfta dikkat edilmesi gereken bir durum yok</p></div>';
    } else {
      alertsEl.innerHTML = classAlerts.slice(0, 15).map(alert => `
        <div class="alert-card alert-${alert.type === 'critical' ? 'critical' : alert.type === 'warning' ? 'warning' : 'success'}"
             onclick="App.navigateTo('student-profile', { studentId: ${alert.student.id} })" style="cursor:pointer">
          <div class="alert-icon">${alert.type === 'critical' ? '🔴' : alert.type === 'warning' ? '🟠' : '🟢'}</div>
          <div class="alert-content">
            <h4>${alert.student.firstName} ${alert.student.lastName}</h4>
            <p>${alert.subject.name}: ${alert.diff > 0 ? '+' : ''}${alert.diff.toFixed(2)} net (${alert.examName})</p>
          </div>
        </div>
      `).join('');
    }

    // ---- Alt: seçili denemeye göre ders bazlı sınıf ortalamaları ----
    Analysis.destroyChart('class-detail-subject-chart');
    const subjectCanvas = document.getElementById('class-detail-subject-chart');
    if (subjectCanvas && classRows.length > 0) {
      const subjects = getSubjectsForExam(exam);
      const averages = {};
      subjects.forEach(sub => {
        const vals = classRows.map(r => r.subjects?.[sub.key]?.net).filter(v => v != null);
        averages[sub.key] = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : 0;
      });
      Analysis.renderExamSubjectBarsChart('class-detail-subject-chart', averages, exam.examType);
    }

    // ---- Alt: tüm denemelerde (aynı türden) sınıf net trendi ----
    await this.renderClassTrendChart(className, exam?.examType || 'LGS');
  },

  async renderClassTrendChart(className, examType) {
    Analysis.destroyChart('class-detail-trend-chart');
    const canvas = document.getElementById('class-detail-trend-chart');
    if (!canvas) return;

    const allExams = await db.getAllExams();
    const matchingExams = [...allExams]
      .filter(e => (e.examType || 'LGS') === examType)
      .sort((a, b) => new Date(a.date) - new Date(b.date));

    const points = [];
    for (const e of matchingExams) {
      const rankings = await db.getExamRankings(e.id);
      const classRows = rankings.filter(r => r.student?.className === className);
      if (classRows.length > 0) {
        const avg = classRows.reduce((s, r) => s + r.totalNet, 0) / classRows.length;
        points.push({ name: e.name, avg: parseFloat(avg.toFixed(2)) });
      }
    }

    if (points.length === 0) {
      canvas.closest('.chart-container').innerHTML = '<div class="empty-state" style="padding:24px"><p class="text-muted">Bu sınıf için yeterli veri yok</p></div>';
      return;
    }

    Analysis.chartInstances['class-detail-trend-chart'] = new Chart(canvas, {
      type: 'line',
      data: {
        labels: points.map(p => p.name),
        datasets: [{
          label: `${className} Ortalama Net`,
          data: points.map(p => p.avg),
          borderColor: '#0D9488',
          backgroundColor: 'rgba(20,184,166, 0.12)',
          borderWidth: 3,
          fill: true,
          tension: 0.4,
          pointRadius: 5,
          pointHoverRadius: 7,
          pointBackgroundColor: '#0D9488',
        }],
      },
      options: Analysis.getChartDefaults(),
    });
  },

  // ---- Students List ----
  async renderStudents() {
    const container = document.getElementById('page-students');
    const students = await db.getAllStudents();

    if (students.length === 0) {
      container.innerHTML = `
        <div class="card">
          <div class="empty-state">
            <div class="empty-icon">👥</div>
            <h3>Henüz öğrenci eklenmedi</h3>
            <p>Veri girişi sayfasından öğrenci ekleyebilir veya Excel/PDF dosyası yükleyebilirsiniz.</p>
            <div style="display:flex;gap:8px;justify-content:center;flex-wrap:wrap">
              <button class="btn btn-primary" onclick="App.navigateTo('import')">➕ Veri Girişi</button>
              <button class="btn btn-secondary" onclick="RosterImport.openModal({mode:'local', onDone: () => App.renderStudents()})">📋 Sınıf Listesi PDF Yükle</button>
            </div>
          </div>
        </div>
      `;
      return;
    }

    this._allStudentsCache = students;

    const grades = [...new Set(students.map(s => this.parseClassName(s.className).grade).filter(Boolean))]
      .sort((a, b) => Number(a) - Number(b));
    const branches = [...new Set(students.map(s => this.parseClassName(s.className).branch).filter(Boolean))].sort();

    container.innerHTML = `
      <div class="card">
        <div class="student-search-hero">
          <div class="student-search-hero-icon">🧭</div>
          <h2>Öğrenci Ara</h2>
          <p>İsim veya okul numarasıyla arayın, ya da sınıf kademesi ve şubeye göre daraltın.</p>
          <div class="student-search-box">
            <span class="search-icon-inline">🔍</span>
            <input type="text" class="form-input" id="students-filter" placeholder="İsim veya okul no ile ara..." oninput="App.filterStudentsManual()">
          </div>
          <div class="student-search-manual">
            <select class="filter-select" id="students-grade-filter" onchange="App.filterStudentsManual()">
              <option value="">Sınıf Kademesi</option>
              ${grades.map(g => `<option value="${g}">${g}. Sınıf</option>`).join('')}
            </select>
            <select class="filter-select" id="students-branch-filter" onchange="App.filterStudentsManual()">
              <option value="">Şube</option>
              ${branches.map(b => `<option value="${b}">${b} Şubesi</option>`).join('')}
            </select>
          </div>
        </div>

        <div class="controls-bar" style="border-top:1px solid var(--bg-glass-border);padding-top:16px;margin-top:4px">
          <div class="controls-left">
            <span class="text-muted">${students.length} öğrenci</span>
          </div>
          <div class="controls-right">
            ${this._userLimitReached(students.length)
              ? `<button class="btn btn-secondary btn-sm" disabled title="Kullanıcı limitinize ulaştınız (${students.length}/${this.currentUser.userLimit})">➕ Öğrenci Ekle</button>`
              : `<button class="btn btn-secondary btn-sm" onclick="App.showAddStudentModal()">➕ Öğrenci Ekle</button>`}
            <button class="btn btn-secondary btn-sm" onclick="RosterImport.openModal({mode:'local', onDone: () => App.renderStudents()})">📋 Sınıf Listesi PDF Yükle</button>
            <button class="btn btn-danger btn-sm" onclick="App.clearAllStudents()" title="Tüm kayıtlı öğrencileri ve sonuçlarını sil">🗑️ Tümünü Sil</button>
          </div>
        </div>

        <div id="students-table-container">
          ${this._renderGradeCards(students)}
        </div>
      </div>
    `;
  },

  // admin-panel-prompt.md bölüm 5: Okul → Kademe → Sınıf hiyerarşisi, her
  // seviyede öğrenci sayısı görünür. Süper Admin'in kendi okulu YOK (yerel
  // IndexedDB'si boş), bu yüzden "Okul seç" adımı burada gerekmiyor - bu
  // sayfaya hiç ulaşamaz (bkz. js/schoolView.js - okul seçilene kadar
  // App.actingSchool boş, "Okula Gir"e basmadan Öğrenciler sekmesi görünmez).
  _renderGradeCards(students) {
    const counts = {};
    students.forEach(s => {
      const grade = this.parseClassName(s.className).grade;
      const key = grade || '__none__';
      counts[key] = (counts[key] || 0) + 1;
    });
    const grades = Object.keys(counts).filter(k => k !== '__none__').sort((a, b) => Number(a) - Number(b));

    const cards = grades.map(g => `
      <div class="stat-card" style="cursor:pointer" onclick="App.drillIntoGrade('${g}')">
        <div class="stat-icon purple">📚</div>
        <div class="stat-value">${counts[g]}</div>
        <div class="stat-label">${g}. Sınıf</div>
      </div>
    `).join('');
    const noneCard = counts.__none__ ? `
      <div class="stat-card" style="cursor:pointer" onclick="App.drillIntoGrade('')">
        <div class="stat-icon orange">❔</div>
        <div class="stat-value">${counts.__none__}</div>
        <div class="stat-label">Sınıfı Belirsiz</div>
      </div>` : '';

    return `
      <p class="text-muted" style="margin-bottom:12px">Listelemek için bir sınıf kademesi seçin, ya da yukarıdan arayın.</p>
      <div class="stats-grid">${cards}${noneCard}</div>
    `;
  },

  _renderBranchCards(grade) {
    const students = (this._allStudentsCache || []).filter(s => this.parseClassName(s.className).grade === grade);
    const counts = {};
    students.forEach(s => {
      const branch = this.parseClassName(s.className).branch;
      const key = branch || '__none__';
      counts[key] = (counts[key] || 0) + 1;
    });
    const branches = Object.keys(counts).filter(k => k !== '__none__').sort();

    const cards = branches.map(b => `
      <div class="stat-card" style="cursor:pointer" onclick="App.drillIntoBranch('${grade}', '${b}')">
        <div class="stat-icon blue">🏷️</div>
        <div class="stat-value">${counts[b]}</div>
        <div class="stat-label">${grade}/${b}</div>
      </div>
    `).join('');
    const noneCard = counts.__none__ ? `
      <div class="stat-card" style="cursor:pointer" onclick="App.drillIntoBranch('${grade}', '')">
        <div class="stat-icon orange">❔</div>
        <div class="stat-value">${counts.__none__}</div>
        <div class="stat-label">Şubesi Belirsiz</div>
      </div>` : '';

    return `
      <button class="btn btn-secondary btn-sm mb-2" onclick="App.resetStudentsHierarchy()">◀ Kademelere Dön</button>
      <p class="text-muted" style="margin-bottom:12px">${grade}. Sınıf - bir şube seçin.</p>
      <div class="stats-grid">${cards}${noneCard}</div>
    `;
  },

  drillIntoGrade(grade) {
    document.getElementById('students-table-container').innerHTML = this._renderBranchCards(grade);
  },

  async drillIntoBranch(grade, branch) {
    const gradeFilter = document.getElementById('students-grade-filter');
    const branchFilter = document.getElementById('students-branch-filter');
    if (gradeFilter) gradeFilter.value = grade;
    if (branchFilter) branchFilter.value = branch;
    this._cameFromHierarchy = true;
    await this.filterStudentsManual();
  },

  resetStudentsHierarchy() {
    const searchInput = document.getElementById('students-filter');
    const gradeFilter = document.getElementById('students-grade-filter');
    const branchFilter = document.getElementById('students-branch-filter');
    if (searchInput) searchInput.value = '';
    if (gradeFilter) gradeFilter.value = '';
    if (branchFilter) branchFilter.value = '';
    this._cameFromHierarchy = false;
    document.getElementById('students-table-container').innerHTML = this._renderGradeCards(this._allStudentsCache || []);
  },

  // '5/A', '8-C' gibi sınıf adlarını kademe ('5','8') ve şube ('A','C') olarak ayırır.
  parseClassName(className) {
    const m = String(className || '').trim().match(/^(\d+)\s*[\/\-]\s*(.+)$/);
    if (!m) return { grade: null, branch: null };
    return { grade: m[1], branch: m[2].trim().toLocaleUpperCase('tr-TR') };
  },

  buildStudentsTable(students, rankMap, latestExam) {
    const columns = [
      { label: '<input type="checkbox" title="Görünenlerin hepsini seç" onclick="event.stopPropagation(); App.toggleAllStudentSelection(this.checked)">',
        align: 'center', render: (row) => row.source === 'platform_admin'
          ? ''
          : `<input type="checkbox" class="student-select-cb" data-id="${row.id}" ${this._selStudents.has(row.id) ? 'checked' : ''} onclick="event.stopPropagation(); App.toggleStudentSelection(${row.id}, this.checked)">` },
      { label: '#', render: (row, idx) => idx + 1, align: 'center' },
      { label: 'Okul No', key: 'schoolNumber' },
      { label: 'Ad Soyad', render: (row) => `
        <div style="display:flex;align-items:center;gap:10px">
          <div class="result-avatar" style="width:32px;height:32px;font-size:11px;border-radius:8px">${UI.avatar()}</div>
          <span style="font-weight:600">${row.firstName} ${row.lastName}</span>
          ${row.source === 'platform_admin' ? '<span title="Platform tarafından eklendi" style="font-size:12px">🧭</span>' : ''}
        </div>
      `},
      { label: 'Sınıf', key: 'className' },
    ];

    if (latestExam) {
      columns.push(
        { label: `${latestExam.name} Net`, align: 'center', render: (row) => {
          const r = rankMap[row.id];
          return r ? UI.formatNet(r.totalNet) : '<span class="text-muted" style="font-size:12px">Sonuç yok</span>';
        }},
        { label: 'Sıralama', align: 'center', render: (row) => {
          const r = rankMap[row.id];
          return r ? UI.formatRank(r.rank, r.totalStudents) : '-';
        }},
      );
    }

    columns.push({
      label: 'İşlemler', align: 'center', render: (row) => `
        <div style="display:flex;gap:4px;justify-content:center;align-items:center">
          <button class="btn btn-primary btn-sm" onclick="event.stopPropagation(); App.showAddStudentResultModal(${row.id})" title="Bu öğrenciye deneme sonucu gir">➕ Sonuç Gir</button>
          <button class="btn btn-secondary btn-sm" onclick="event.stopPropagation(); App.navigateTo('student-profile', { studentId: ${row.id} })">Profil</button>
          ${row.source === 'platform_admin' ? '' : `<button class="btn btn-secondary btn-sm" onclick="event.stopPropagation(); App.showEditStudentModal(${row.id})" title="Sınıfı / bilgileri düzenle">✏️</button>`}
          ${row.source === 'platform_admin' ? '' : `<button class="btn btn-danger btn-sm" onclick="event.stopPropagation(); App.deleteStudent(${row.id})" title="Öğrenciyi Sil">🗑</button>`}
        </div>
      `
    });

    return UI.buildTable(columns, students.map(s => ({ ...s, _id: s.id })), {
      rowClick: 'App.goToStudentProfile',
    });
  },

  // Serbest metin arama + sınıf kademesi + şube filtrelerini birlikte
  // uygular, sonuçları isim sırasına göre listeler.
  async filterStudentsManual() {
    this._selStudents = new Set();
    const query = (document.getElementById('students-filter')?.value || '').trim();
    const grade = document.getElementById('students-grade-filter')?.value || '';
    const branch = document.getElementById('students-branch-filter')?.value || '';
    const container = document.getElementById('students-table-container');

    if (!query && !grade && !branch) {
      this._cameFromHierarchy = false;
      container.innerHTML = this._renderGradeCards(this._allStudentsCache || await db.getAllStudents());
      return;
    }

    let students = query ? await db.searchStudents(query) : (this._allStudentsCache || await db.getAllStudents());
    if (grade || branch) {
      students = students.filter(s => {
        const p = this.parseClassName(s.className);
        return (!grade || p.grade === grade) && (!branch || p.branch === branch);
      });
    }
    students = [...students].sort((a, b) =>
      (a.firstName + ' ' + a.lastName).localeCompare(b.firstName + ' ' + b.lastName, 'tr'));

    const exams = await db.getAllExams();
    const latestExam = exams[0];
    let rankings = [];
    if (latestExam) rankings = await db.getExamRankings(latestExam.id);
    const rankMap = {};
    rankings.forEach(r => { rankMap[r.studentId] = r; });

    const backBtn = this._cameFromHierarchy ? `<button class="btn btn-secondary btn-sm mb-2" onclick="App.resetStudentsHierarchy()">◀ Kademelere Dön</button>` : '';
    container.innerHTML = backBtn + (students.length
      ? '<div id="students-bulk-bar"></div>' + this.buildStudentsTable(students, rankMap, latestExam)
      : '<p class="text-muted" style="text-align:center;padding:20px 0">Eşleşen öğrenci bulunamadı.</p>');
  },

  goToStudentProfile(studentId) {
    App.navigateTo('student-profile', { studentId });
  },

  // ---- Sınıf yönetimi: düzenle / toplu sınıfa taşı / toplu sil ----
  _selStudents: new Set(),

  toggleStudentSelection(id, checked) {
    if (checked) this._selStudents.add(Number(id)); else this._selStudents.delete(Number(id));
    this._renderStudentBulkBar();
  },

  toggleAllStudentSelection(checked) {
    document.querySelectorAll('.student-select-cb').forEach(cb => {
      cb.checked = checked;
      const id = Number(cb.dataset.id);
      if (checked) this._selStudents.add(id); else this._selStudents.delete(id);
    });
    this._renderStudentBulkBar();
  },

  _renderStudentBulkBar() {
    const bar = document.getElementById('students-bulk-bar');
    if (!bar) return;
    const n = this._selStudents.size;
    bar.innerHTML = n ? `
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:10px 12px;margin-bottom:10px;border-radius:10px;background:rgba(99,102,241,0.12);border:1px solid rgba(99,102,241,0.35)">
        <strong>${n} öğrenci seçildi</strong>
        <button class="btn btn-primary btn-sm" onclick="App.showMoveStudentsModal()">🔀 Sınıfa Taşı</button>
        <button class="btn btn-danger btn-sm" onclick="App.deleteSelectedStudents()">🗑 Seçilenleri Sil</button>
        <button class="btn btn-ghost btn-sm" onclick="App.toggleAllStudentSelection(false)">Seçimi Temizle</button>
      </div>` : '';
  },

  _classOptionsHtml(selected = '') {
    const classes = [...new Set((this._allStudentsCache || []).map(s => s.className).filter(Boolean))]
      .sort((a, b) => a.localeCompare(b, 'tr', { numeric: true }));
    return classes.map(c => `<option value="${c}" ${c === selected ? 'selected' : ''}>${c}</option>`).join('');
  },

  showEditStudentModal(id) {
    const s = (this._allStudentsCache || []).find(x => x.id === Number(id));
    if (!s) return;
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay active';
    overlay.id = 'edit-student-modal';
    overlay.innerHTML = `
      <div class="modal">
        <div class="modal-header">
          <h2>✏️ Öğrenciyi Düzenle</h2>
          <button class="modal-close" onclick="document.getElementById('edit-student-modal')?.remove()">✕</button>
        </div>
        <div class="modal-body">
          <div class="form-row">
            <div class="form-group"><label class="form-label">Okul No</label>
              <input type="text" class="form-input" id="edit-student-number" value="${(s.schoolNumber || '').replace(/"/g, '&quot;')}"></div>
            <div class="form-group"><label class="form-label">Sınıf</label>
              <input type="text" class="form-input" id="edit-student-class" list="edit-student-class-list" value="${(s.className || '').replace(/"/g, '&quot;')}" placeholder="Örn: 8/A">
              <datalist id="edit-student-class-list">${this._classOptionsHtml()}</datalist></div>
          </div>
          <div class="form-row">
            <div class="form-group"><label class="form-label">Ad</label>
              <input type="text" class="form-input" id="edit-student-firstname" value="${(s.firstName || '').replace(/"/g, '&quot;')}"></div>
            <div class="form-group"><label class="form-label">Soyad</label>
              <input type="text" class="form-input" id="edit-student-lastname" value="${(s.lastName || '').replace(/"/g, '&quot;')}"></div>
          </div>
          <p class="text-muted" style="font-size:12.5px">Sınıf değiştirmek öğrencinin geçmiş deneme sonuçlarını korur; yalnızca sınıfı güncellenir.</p>
        </div>
        <div class="modal-footer" style="display:flex;justify-content:space-between">
          <button class="btn btn-ghost" onclick="document.getElementById('edit-student-modal')?.remove()">İptal</button>
          <button class="btn btn-primary" onclick="App.saveEditedStudent(${s.id})">💾 Kaydet</button>
        </div>
      </div>`;
    document.body.appendChild(overlay);
  },

  async saveEditedStudent(id) {
    const schoolNumber = document.getElementById('edit-student-number')?.value?.trim();
    const firstName = document.getElementById('edit-student-firstname')?.value?.trim();
    const lastName = document.getElementById('edit-student-lastname')?.value?.trim();
    const className = document.getElementById('edit-student-class')?.value?.trim();
    if (!schoolNumber || !firstName || !lastName) {
      UI.toast('Okul no, ad ve soyad zorunludur', 'warning');
      return;
    }
    const dup = (this._allStudentsCache || []).find(x => x.id !== Number(id) && String(x.schoolNumber) === schoolNumber);
    if (dup) {
      UI.toast(`Bu okul numarası başka bir öğrencide var (${dup.firstName} ${dup.lastName}).`, 'warning');
      return;
    }
    await db.updateStudent(id, { schoolNumber, firstName, lastName, className });
    document.getElementById('edit-student-modal')?.remove();
    UI.toast('Öğrenci güncellendi', 'success');
    await this._refreshStudentsKeepFilters();
  },

  showMoveStudentsModal() {
    const n = this._selStudents.size;
    if (!n) return;
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay active';
    overlay.id = 'move-students-modal';
    overlay.innerHTML = `
      <div class="modal">
        <div class="modal-header">
          <h2>🔀 ${n} Öğrenciyi Sınıfa Taşı</h2>
          <button class="modal-close" onclick="document.getElementById('move-students-modal')?.remove()">✕</button>
        </div>
        <div class="modal-body">
          <div class="form-group"><label class="form-label">Hedef sınıf</label>
            <input type="text" class="form-input" id="move-target-class" list="move-target-class-list" placeholder="Listeden seçin ya da yeni yazın (örn: 8/C)">
            <datalist id="move-target-class-list">${this._classOptionsHtml()}</datalist></div>
          <p class="text-muted" style="font-size:12.5px">Öğrencilerin geçmiş deneme sonuçları korunur; yalnızca sınıfları değişir.</p>
        </div>
        <div class="modal-footer" style="display:flex;justify-content:space-between">
          <button class="btn btn-ghost" onclick="document.getElementById('move-students-modal')?.remove()">İptal</button>
          <button class="btn btn-primary" onclick="App.applyMoveStudents()">Taşı</button>
        </div>
      </div>`;
    document.body.appendChild(overlay);
  },

  async applyMoveStudents() {
    const target = document.getElementById('move-target-class')?.value?.trim();
    if (!target) { UI.toast('Hedef sınıfı yazın veya seçin', 'warning'); return; }
    let moved = 0;
    for (const id of this._selStudents) {
      const s = (this._allStudentsCache || []).find(x => x.id === id);
      if (!s || s.source === 'platform_admin') continue;
      await db.updateStudent(id, { className: target });
      moved++;
    }
    document.getElementById('move-students-modal')?.remove();
    UI.toast(`${moved} öğrenci ${target} sınıfına taşındı`, 'success');
    await this._refreshStudentsKeepFilters();
  },

  async deleteSelectedStudents() {
    const ids = [...this._selStudents];
    if (!ids.length) return;
    const ok = await UI.confirm(`${ids.length} öğrenci ve TÜM deneme sonuçları silinecek. Bu işlem geri alınamaz. Emin misiniz?\n(Sınıf değiştiren öğrenciler için silmek yerine "Sınıfa Taşı"yı kullanın.)`);
    if (!ok) return;
    for (const id of ids) {
      const s = (this._allStudentsCache || []).find(x => x.id === id);
      if (s && s.source === 'platform_admin') continue;
      await db.deleteStudent(id);
    }
    UI.toast(`${ids.length} öğrenci silindi`, 'success');
    await this._refreshStudentsKeepFilters();
  },

  async _refreshStudentsKeepFilters() {
    const q = document.getElementById('students-filter')?.value || '';
    const g = document.getElementById('students-grade-filter')?.value || '';
    const b = document.getElementById('students-branch-filter')?.value || '';
    await this.renderStudents();
    const qi = document.getElementById('students-filter'); if (qi) qi.value = q;
    const gi = document.getElementById('students-grade-filter'); if (gi) gi.value = g;
    const bi = document.getElementById('students-branch-filter'); if (bi) bi.value = b;
    if (q || g || b) await this.filterStudentsManual();
  },

  async deleteStudent(id) {
    const student = await db.getStudent(id);
    if (student?.source === 'platform_admin') {
      UI.toast('Bu kayıt platform tarafından eklendi, buradan silinemez.', 'warning');
      return;
    }
    const ok = await UI.confirm('Bu öğrenciyi ve tüm sonuçlarını silmek istediğinize emin misiniz?');
    if (!ok) return;
    await db.deleteStudent(id);
    UI.toast('Öğrenci silindi', 'success');
    this.renderStudents();
  },

  showAddStudentModal() {
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay active';
    overlay.id = 'add-student-modal';
    overlay.innerHTML = `
      <div class="modal">
        <div class="modal-header">
          <h2>➕ Yeni Öğrenci Ekle</h2>
          <button class="modal-close" onclick="UI.closeAllModals(); document.getElementById('add-student-modal')?.remove()">✕</button>
        </div>
        <div class="modal-body">
          <div class="form-row">
            <div class="form-group">
              <label class="form-label">Okul No <span style="color:var(--danger)">*</span></label>
              <input type="text" class="form-input" id="new-student-number" placeholder="Örn: 1001">
            </div>
            <div class="form-group">
              <label class="form-label">Sınıf</label>
              <input type="text" class="form-input" id="new-student-class" placeholder="Örn: 8/A">
            </div>
          </div>
          <div class="form-row">
            <div class="form-group">
              <label class="form-label">Ad <span style="color:var(--danger)">*</span></label>
              <input type="text" class="form-input" id="new-student-firstname" placeholder="Ad">
            </div>
            <div class="form-group">
              <label class="form-label">Soyad <span style="color:var(--danger)">*</span></label>
              <input type="text" class="form-input" id="new-student-lastname" placeholder="Soyad">
            </div>
          </div>
        </div>
        <div class="modal-footer" style="display:flex;justify-content:space-between;align-items:center">
          <button class="btn btn-ghost" onclick="document.getElementById('add-student-modal')?.remove()">İptal</button>
          <div style="display:flex;gap:8px">
            <button class="btn btn-secondary" onclick="App.addNewStudent(false)">Kaydet</button>
            <button class="btn btn-primary" onclick="App.addNewStudent(true)">Kaydet ve Sonuç Gir 🚀</button>
          </div>
        </div>
      </div>
    `;
    document.body.appendChild(overlay);
  },

  async addNewStudent(enterResultAfter = false) {
    const schoolNumber = document.getElementById('new-student-number')?.value?.trim();
    const firstName = document.getElementById('new-student-firstname')?.value?.trim();
    const lastName = document.getElementById('new-student-lastname')?.value?.trim();
    const className = document.getElementById('new-student-class')?.value?.trim();

    if (!schoolNumber || !firstName || !lastName) {
      UI.toast('Okul no, ad ve soyad zorunludur', 'warning');
      return;
    }

    let studentId;
    try {
      studentId = await db.addStudent({ schoolNumber, firstName, lastName, className });
    } catch (err) {
      UI.toast(err.message || 'Öğrenci eklenemedi.', 'danger');
      return;
    }
    UI.toast('Öğrenci eklendi!', 'success');
    document.getElementById('add-student-modal')?.remove();
    await this.renderStudents();

    if (enterResultAfter && studentId) {
      this.showAddStudentResultModal(studentId);
    }
  },

  // ---- Student Profile ----
  async renderStudentProfile(studentId) {
    const container = document.getElementById('page-student-profile');
    this.currentStudentId = Number(studentId);

    if (!studentId) {
      container.innerHTML = '<div class="card"><div class="empty-state"><h3>Öğrenci seçilmedi</h3></div></div>';
      return;
    }

    const student = await db.getStudent(studentId);
    if (typeof setSubjectGradeContext === 'function') setSubjectGradeContext(student ? student.className : null); // 5-7: Sosyal Bilgiler
    if (!student) {
      container.innerHTML = '<div class="card"><div class="empty-state"><h3>Öğrenci bulunamadı</h3></div></div>';
      return;
    }

    const trend = await db.getStudentTrend(studentId);
    const alerts = await db.getStudentAlerts(studentId);
    const exams = await db.getAllExams();

    // Update page title
    document.getElementById('page-title').innerHTML = `Öğrenci Profili <span>${student.firstName} ${student.lastName}</span>`;

    const hasResults = trend && trend.length > 0;

    container.innerHTML = `
      <!-- Profile Header -->
      <div class="card">
        <div class="profile-header">
          <div class="profile-avatar">${UI.avatar()}</div>
          <div class="profile-info">
            <h2>${student.firstName} ${student.lastName}</h2>
            <p>Okul No: ${student.schoolNumber}</p>
            <div class="profile-meta">
              <div class="meta-item">📚 Sınıf: <strong>${student.className || '-'}</strong></div>
              <div class="meta-item">📝 Toplam: <strong>${trend.length} Deneme</strong></div>
              ${hasResults ? `<div class="meta-item">📊 Son Net: <strong>${trend[trend.length - 1].totalNet.toFixed(2)}</strong></div>` : ''}
            </div>
          </div>
          <div style="margin-left:auto;display:flex;gap:8px;flex-wrap:wrap;align-items:center">
            <button class="btn btn-primary" onclick="App.showAddStudentResultModal(${studentId})">➕ Deneme Sonucu Ekle</button>
            <button class="btn btn-secondary btn-sm" onclick="ExportModule.generateStudentReport(${studentId})">📄 PDF İndir</button>
            <button class="btn btn-secondary btn-sm" onclick="ExportModule.generateShareableLink(${studentId})">🔗 Paylaş</button>
          </div>
        </div>
      </div>

      <!-- No Results Notice (if empty) -->
      ${!hasResults ? `
      <div class="card mt-2" style="background:linear-gradient(135deg, rgba(20,184,166,0.08), rgba(15,118,110,0.04));border:1px solid rgba(20,184,166,0.25);padding:32px 24px;text-align:center;">
        <div style="font-size:40px;margin-bottom:12px">📊</div>
        <h3 style="font-size:18px;font-weight:700;margin-bottom:8px">Bu Öğrenci İçin Henüz Deneme Sonucu Bulunmuyor</h3>
        <p class="text-muted" style="max-width:540px;margin:0 auto 20px;font-size:14px;line-height:1.6">
          Öğrenci kaydı başarıyla oluşturuldu. Netleri, ders analizi, genel sıralaması ve başarı grafiklerinin görünmesi için hemen bir deneme sınavı sonucu ekleyin.
        </p>
        <div style="display:flex;gap:12px;justify-content:center;flex-wrap:wrap">
          <button class="btn btn-primary btn-lg" onclick="App.showAddStudentResultModal(${studentId})">➕ Bu Öğrenciye İlk Deneme Sonucunu Ekle</button>
          <button class="btn btn-secondary btn-lg" onclick="App.navigateTo('import')">📥 Excel / PDF İle Toplu Yükle</button>
        </div>
      </div>
      ` : ''}

      <!-- Alerts -->
      ${alerts.length > 0 ? `
      <div class="card mt-2">
        <div class="card-header">
          <h3 class="card-title"><span class="card-icon">🔔</span> Uyarılar & Gelişim Bildirimleri</h3>
        </div>
        ${alerts.map(alert => `
          <div class="alert-card alert-${alert.type === 'critical' ? 'critical' : alert.type === 'warning' ? 'warning' : 'success'}">
            <div class="alert-icon">${alert.type === 'critical' ? '🔴' : alert.type === 'warning' ? '🟠' : '🟢'}</div>
            <div class="alert-content">
              <h4>${alert.subject.name}</h4>
              <p>${alert.diff > 0 ? '+' : ''}${alert.diff.toFixed(2)} net değişim (${alert.prevNet.toFixed(2)} → ${alert.currNet.toFixed(2)}) - ${alert.examName}</p>
            </div>
            ${UI.alertBadge(alert.type)}
          </div>
        `).join('')}
      </div>
      ` : ''}

      <!-- Exam Selector & Results -->
      <div class="grid-2 mt-2">
        <div class="card">
          <div class="card-header" style="display:flex;justify-content:space-between;align-items:center">
            <h3 class="card-title"><span class="card-icon">📝</span> Deneme Sonuçları</h3>
            <button class="btn btn-primary btn-sm" onclick="App.showAddStudentResultModal(${studentId})">➕ Sonuç Gir</button>
          </div>
          <div class="form-group">
            <label class="form-label">Deneme Seçin</label>
            <select class="form-select" id="profile-exam-select" onchange="App.onProfileExamChange(${studentId})">
              <option value="">-- Tüm Denemelerin Özeti --</option>
              ${exams.map(e => `<option value="${e.id}">[${EXAM_TYPE_LABELS[e.examType] || 'LGS'}] ${e.name} (${UI.formatDate(e.date)})</option>`).join('')}
            </select>
          </div>
          <div id="profile-exam-detail">
            ${this.buildProfileAllExamsTable(trend)}
          </div>
        </div>

        <div class="card">
          <div class="card-header">
            <h3 class="card-title"><span class="card-icon">📊</span> Performans Grafiği</h3>
          </div>
          <div id="profile-chart-container">
            ${hasResults ? `
              <div class="chart-container" style="height:300px">
                <canvas id="profile-radar-chart"></canvas>
              </div>
            ` : '<div class="empty-state" style="padding:40px"><div style="font-size:32px;margin-bottom:8px">📈</div><p class="text-muted">Grafik için en az 1 deneme sonucu gereklidir.</p></div>'}
          </div>
        </div>
      </div>

      <!-- Subject Trend -->
      ${hasResults ? `
      <div class="card mt-2">
        <div class="card-header">
          <h3 class="card-title"><span class="card-icon">📈</span> Ders Bazlı Trend Analizi</h3>
          <select class="filter-select" id="profile-subject-select" onchange="App.onProfileSubjectChange(${studentId})">
            <option value="all">Tüm Dersler</option>
            ${getSubjectsForExam(trend[trend.length - 1].exam).map(s => `<option value="${s.key}">${s.name}</option>`).join('')}
          </select>
        </div>
        <div class="chart-container" style="height:350px">
          <canvas id="profile-subject-trend"></canvas>
        </div>
        ${trend.length >= 2 ? this.buildSubjectComparisonTable(trend) : ''}
      </div>
      ` : ''}
    `;

    // Render charts
    if (hasResults) {
      const lastResult = trend[trend.length - 1];
      const lastExamAvg = await db.getExamAverages(lastResult.examId);
      Analysis.renderRadarChart('profile-radar-chart', lastResult, lastExamAvg, lastResult.exam);
      Analysis.renderAllSubjectsTrendChart('profile-subject-trend', trend);
    }
  },

  buildProfileAllExamsTable(trend) {
    if (!trend || trend.length === 0) return '<div class="empty-state" style="padding:30px"><p class="text-muted">Henüz kayıtlı deneme sonucu yok</p></div>';

    // Farklı sınav türlerinin (LGS/TYT/AYT...) ders setleri karşılaştırılamaz
    // ölçeklerde olduğu için tek tabloda birleştirilmez; her tür kendi mini
    // tablosunda, en son deneme en üstte olacak şekilde gösterilir.
    const groups = new Map(); // examType -> rows
    trend.forEach(row => {
      const type = row.exam.examType || 'LGS';
      if (!groups.has(type)) groups.set(type, []);
      groups.get(type).push(row);
    });

    // Grupları, o türdeki en son denemenin tarihine göre en yeniden en eskiye sırala
    const orderedTypes = [...groups.keys()].sort((a, b) => {
      const lastA = groups.get(a)[groups.get(a).length - 1];
      const lastB = groups.get(b)[groups.get(b).length - 1];
      return new Date(lastB.exam.date) - new Date(lastA.exam.date);
    });

    return orderedTypes.map(type => {
      const rows = groups.get(type);
      const subjects = getSubjectsForExam(type);
      const columns = [
        { label: 'Deneme', render: (row) => `<strong>${row.exam.name}</strong>` },
        ...subjects.map(sub => ({
          label: sub.name.substring(0, 6),
          align: 'center',
          render: (row) => UI.formatNet(row.subjects?.[sub.key]?.net),
        })),
        { label: 'Toplam', align: 'center', render: (row) => `<strong>${UI.formatNet(row.totalNet)}</strong>` },
        { label: 'İşlem', align: 'center', render: (row) => `
          <button class="btn btn-secondary btn-sm" onclick="event.stopPropagation(); App.showAddStudentResultModal(${row.studentId}, ${row.examId})" title="Sonucu Düzenle">✏️</button>
        `}
      ];
      return `
        ${groups.size > 1 ? `<h4 style="font-size:13px;font-weight:700;margin:14px 0 8px;color:var(--text-muted)">${EXAM_TYPE_LABELS[type] || type} Denemeleri (${rows.length})</h4>` : ''}
        ${UI.buildTable(columns, [...rows].reverse())}
      `;
    }).join('');
  },

  buildSubjectComparisonTable(trend) {
    if (trend.length < 2) return '';

    const latest = trend[trend.length - 1];
    // Aynı sınav türünden en yakın önceki sonucu bul (ör. LGS'yi TYT ile karşılaştırma)
    const prev = [...trend].reverse().slice(1).find(t => (t.exam.examType || 'LGS') === (latest.exam.examType || 'LGS'));
    if (!prev) {
      return `
        <div class="mt-2">
          <h4 style="font-size:14px;font-weight:600;margin-bottom:12px">Son İki Deneme Karşılaştırma</h4>
          <div class="empty-state" style="padding:20px"><p class="text-muted">Bu sınav türü (${EXAM_TYPE_LABELS[latest.exam.examType] || 'LGS'}) için karşılaştırmalı yeterli veri yok</p></div>
        </div>
      `;
    }

    let rows = getSubjectsForExam(latest.exam).map(sub => {
      const currNet = latest.subjects?.[sub.key]?.net || 0;
      const prevNet = prev.subjects?.[sub.key]?.net || 0;
      const diff = currNet - prevNet;
      return { subject: sub, currNet, prevNet, diff };
    });

    const columns = [
      { label: 'Ders', render: (row) => UI.subjectBadge(row.subject.key) },
      { label: 'Önceki Net', align: 'center', render: (row) => UI.formatNet(row.prevNet) },
      { label: 'Son Net', align: 'center', render: (row) => UI.formatNet(row.currNet) },
      { label: 'Değişim', align: 'center', render: (row) => UI.formatTrend(row.diff) },
      { label: 'Durum', align: 'center', render: (row) => {
        if (row.diff <= -3) return UI.alertBadge('critical');
        if (row.diff < -1) return UI.alertBadge('warning');
        if (row.diff >= 2) return UI.alertBadge('success');
        return UI.alertBadge('info');
      }},
    ];

    return `
      <div class="mt-2">
        <h4 style="font-size:14px;font-weight:600;margin-bottom:12px">Son İki Deneme Karşılaştırma</h4>
        ${UI.buildTable(columns, rows)}
      </div>
    `;
  },

  async onProfileExamChange(studentId) {
    const examId = parseInt(document.getElementById('profile-exam-select')?.value);
    const detailContainer = document.getElementById('profile-exam-detail');
    const chartContainer = document.getElementById('profile-chart-container');

    if (!examId) {
      // Show all exams
      const trend = await db.getStudentTrend(studentId);
      detailContainer.innerHTML = this.buildProfileAllExamsTable(trend);
      if (trend.length > 0) {
        const lastResult = trend[trend.length - 1];
        const lastExamAvg = await db.getExamAverages(lastResult.examId);
        chartContainer.innerHTML = '<div class="chart-container" style="height:300px"><canvas id="profile-radar-chart"></canvas></div>';
        Analysis.renderRadarChart('profile-radar-chart', lastResult, lastExamAvg, lastResult.exam);
      } else {
        chartContainer.innerHTML = '<div class="empty-state" style="padding:40px"><div style="font-size:32px;margin-bottom:8px">📈</div><p class="text-muted">Grafik için en az 1 deneme sonucu gereklidir.</p></div>';
      }
      return;
    }

    const result = await db.getResult(studentId, examId);
    const selectedExam = await db.getExam(examId);
    const examName = selectedExam ? selectedExam.name : 'Bu Deneme';

    if (!result) {
      detailContainer.innerHTML = `
        <div style="padding:24px;text-align:center;background:rgba(255,255,255,0.02);border-radius:12px;border:1px dashed var(--bg-glass-border);margin-top:8px">
          <p class="text-muted" style="margin-bottom:12px;font-size:14px">Öğrencinin <strong>${examName}</strong> için kayıtlı sonucu bulunmuyor.</p>
          <button class="btn btn-primary btn-sm" onclick="App.showAddStudentResultModal(${studentId}, ${examId})">➕ ${examName} Sonucunu Gir</button>
        </div>
      `;
      chartContainer.innerHTML = `<div class="empty-state" style="padding:40px"><p class="text-muted">${examName} için sonuç bulunamadı.</p></div>`;
      return;
    }

    const rankings = await db.getExamRankings(examId);
    const myRank = rankings.find(r => r.studentId === studentId);
    const averages = await db.getExamAverages(examId);

    // Build detail table
    const columns = [
      { label: 'Ders', render: (row) => UI.subjectBadge(row.key) },
      { label: 'Doğru', align: 'center', render: (row) => `<span class="text-success font-mono">${row.correct}</span>` },
      { label: 'Yanlış', align: 'center', render: (row) => `<span class="text-danger font-mono">${row.wrong}</span>` },
      { label: 'Boş', align: 'center', render: (row) => `<span class="text-muted font-mono">${row.blank}</span>` },
      { label: 'Net', align: 'center', render: (row) => UI.formatNet(row.net) },
      { label: 'Ort.', align: 'center', render: (row) => `<span class="text-muted font-mono">${(averages?.[row.key] || 0).toFixed(2)}</span>` },
    ];

    const rows = getSubjectsForExam(selectedExam).map(sub => ({
      key: sub.key,
      ...result.subjects[sub.key],
    }));

    detailContainer.innerHTML = `
      <div style="display:flex;gap:12px;margin-bottom:16px;flex-wrap:wrap;align-items:center;justify-content:space-between">
        <div style="display:flex;gap:10px;flex-wrap:wrap">
          <div class="badge badge-purple" style="font-size:14px;padding:8px 14px">
            🏆 Sıralama: <strong>${myRank ? `${myRank.rank} / ${myRank.totalStudents}` : '-'}</strong>
          </div>
          <div class="badge badge-info" style="font-size:14px;padding:8px 14px">
            📊 Toplam Net: <strong>${UI.formatNet(db.calcTotalNet(result))}</strong>
          </div>
        </div>
        <div style="display:flex;gap:6px;align-items:center">
          ${result.source === 'platform_admin' ? `
            <span class="badge badge-info" style="font-size:12px" title="Platform tarafından eklendi">🧭 Platform kaydı - salt okunur</span>
          ` : `
            <button class="btn btn-secondary btn-sm" onclick="App.showAddStudentResultModal(${studentId}, ${examId})">✏️ Düzenle</button>
            <button class="btn btn-danger btn-sm" onclick="App.deleteStudentResult(${studentId}, ${examId})">🗑️ Sil</button>
          `}
        </div>
      </div>
      ${UI.buildTable(columns, rows)}
      <div id="profile-topic-analysis-container"></div>
    `;

    // Update radar chart
    chartContainer.innerHTML = '<div class="chart-container" style="height:300px"><canvas id="profile-radar-chart"></canvas></div>';
    Analysis.renderRadarChart('profile-radar-chart', result, averages, selectedExam);

    // Konu analizi: bu denemenin cevap anahtarı Excel'den yüklenmişse
    // (bkz. db.getStudentTopicAnalysis), öğrencinin bu denemede zayıf olduğu
    // konuları gösterir - haritası yoksa hiçbir şey gösterilmez.
    const studentTopicAnalysis = await db.getStudentTopicAnalysis(studentId, examId);
    const topicContainer = document.getElementById('profile-topic-analysis-container');
    if (topicContainer && studentTopicAnalysis?.hasData) {
      const weakTopics = studentTopicAnalysis.topicStats.filter(t => t.wrong + t.blank > 0).slice(0, 8);
      topicContainer.innerHTML = weakTopics.length > 0 ? `
        <div class="mt-2">
          <h4 style="font-size:13px;margin-bottom:8px;font-weight:700">🎯 Bu Denemede Zayıf Olduğu Konular</h4>
          ${this.renderTopicStatsTable(weakTopics)}
        </div>
      ` : `<p class="text-muted mt-2" style="font-size:13px">🎉 Bu öğrenci, konu haritası tanımlı sorularda hiç yanlış/boş yapmamış.</p>`;
    }
  },

  async deleteStudentResult(studentId, examId) {
    const result = await db.getResult(studentId, examId);
    if (result?.source === 'platform_admin') {
      UI.toast('Bu sonuç platform tarafından eklendi, buradan silinemez.', 'warning');
      return;
    }
    const ok = await UI.confirm('Bu deneme sonucunu silmek istediğinize emin misiniz?');
    if (!ok) return;
    await db.deleteResultByStudentAndExam(studentId, examId);
    UI.toast('Deneme sonucu silindi', 'success');
    this.renderStudentProfile(studentId);
  },

  // ---- Modal for Entering/Editing Student Result ----
  async showAddStudentResultModal(studentId, defaultExamId = null) {
    const student = await db.getStudent(studentId);
    if (!student) {
      UI.toast('Öğrenci bulunamadı', 'danger');
      return;
    }

    const exams = await db.getAllExams();
    let selectedExamId = defaultExamId || (exams.length > 0 ? exams[0].id : null);
    let existingResult = selectedExamId ? await db.getResult(studentId, selectedExamId) : null;
    const selectedExam = selectedExamId ? exams.find(e => e.id === selectedExamId) : null;
    this._modalActiveExamType = selectedExam || 'LGS'; // exam nesnesi: denemeye özel soru sayıları (questionCounts) korunur

    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay active';
    overlay.id = 'add-student-result-modal';

    const subjectInputsHtml = this.buildModalSubjectInputsHtml(this._modalActiveExamType, existingResult);

    overlay.innerHTML = `
      <div class="modal" style="max-width:740px;max-height:90vh;overflow-y:auto">
        <div class="modal-header">
          <div>
            <h2 style="font-size:18px">📝 Deneme Sonucu Girişi</h2>
            <p class="text-muted" style="font-size:13px;margin-top:2px">
              Öğrenci: <strong style="color:var(--text-primary)">${student.firstName} ${student.lastName}</strong> (${student.schoolNumber} • ${student.className || '-'})
            </p>
          </div>
          <button class="modal-close" onclick="document.getElementById('add-student-result-modal')?.remove()">✕</button>
        </div>
        <div class="modal-body" style="padding-top:10px">
          <div class="form-row" style="margin-bottom:16px">
            <div class="form-group" style="flex:2">
              <label class="form-label">Deneme Sınavı <span style="color:var(--danger)">*</span></label>
              <select class="form-select" id="modal-result-exam-select" onchange="App.onModalExamSelectChange(${studentId})">
                <option value="">-- Deneme Seçin --</option>
                ${exams.map(e => `<option value="${e.id}" ${selectedExamId === e.id ? 'selected' : ''}>${e.name} (${UI.formatDate(e.date)})</option>`).join('')}
                <option value="__new__">➕ + Yeni Deneme Sınavı Oluştur...</option>
              </select>
            </div>
            <div class="form-group" id="modal-new-exam-group" style="flex:2;display:none">
              <label class="form-label">Yeni Deneme Adı <span style="color:var(--danger)">*</span></label>
              <input type="text" class="form-input" id="modal-new-exam-name" placeholder="Örn: 1. Deneme">
            </div>
          </div>
          <div class="form-row" id="modal-new-exam-type-row" style="margin-bottom:16px;display:none">
            <div class="form-group" style="flex:2">
              <label class="form-label">Yeni Denemenin Sınav Türü</label>
              <select class="form-select" id="modal-new-exam-type" onchange="App.onModalNewExamTypeChange(${studentId})">
                ${Object.keys(EXAM_TYPE_LABELS).map(t => `<option value="${t}">${EXAM_TYPE_LABELS[t]}</option>`).join('')}
              </select>
            </div>
          </div>

          <div id="modal-subject-inputs-container" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px">
            ${subjectInputsHtml}
          </div>

          <div style="margin-top:16px;padding:14px 18px;background:rgba(20,184,166,0.08);border-radius:12px;border:1px solid rgba(20,184,166,0.2);display:flex;align-items:center;justify-content:space-between">
            <span style="font-weight:600;font-size:14px">Toplam Net:</span>
            <span class="font-mono font-bold" id="modal-result-total-net" style="font-size:22px;color:var(--accent-primary-light)">0.00</span>
          </div>
        </div>
        <div class="modal-footer">
          <button class="btn btn-ghost" onclick="document.getElementById('add-student-result-modal')?.remove()">İptal</button>
          <button class="btn btn-primary btn-lg" onclick="App.saveStudentResultFromModal(${studentId})">💾 Sonucu Kaydet</button>
        </div>
      </div>
    `;

    document.body.appendChild(overlay);
    this.calcModalResultNets();
  },

  // Ders kartlarını (Doğru/Yanlış/Net giriş grupları) verilen sınav türü ve
  // (varsa) mevcut sonuca göre üretir. Sonuç ekleme/düzenleme modalı, exam
  // seçimi değiştiğinde bu HTML'i komple yeniden oluşturur (değer doldurmak
  // yerine), çünkü farklı türlerin ders sayısı/isimleri tamamen farklıdır.
  buildModalSubjectInputsHtml(examType, existingResult) {
    return getSubjectsForExam(examType).map(sub => {
      const subRes = existingResult?.subjects?.[sub.key] || {};
      const c = subRes.correct ?? 0;
      const w = subRes.wrong ?? 0;
      const n = subRes.net ?? 0;
      return `
        <div class="card" style="padding:14px;background:rgba(255,255,255,0.03);margin-bottom:0;border:1px solid var(--bg-glass-border)">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px">
            ${UI.subjectBadge(sub.key)}
            <span class="text-muted" style="font-size:11px">${sub.questions} Soru</span>
          </div>
          <div class="form-row" style="grid-template-columns:1fr 1fr 1fr;gap:8px">
            <div class="form-group" style="margin-bottom:0">
              <label class="form-label" style="font-size:12px">Doğru</label>
              <input type="number" class="form-input modal-sub-correct" id="modal-sub-${sub.key}-correct" min="0" max="${sub.questions}" value="${c}" oninput="App.calcModalResultNets()">
            </div>
            <div class="form-group" style="margin-bottom:0">
              <label class="form-label" style="font-size:12px">Yanlış</label>
              <input type="number" class="form-input modal-sub-wrong" id="modal-sub-${sub.key}-wrong" min="0" max="${sub.questions}" value="${w}" oninput="App.calcModalResultNets()">
            </div>
            <div class="form-group" style="margin-bottom:0">
              <label class="form-label" style="font-size:12px">Net</label>
              <input type="text" class="form-input font-mono" id="modal-sub-${sub.key}-net" value="${Number(n).toFixed(2)}" readonly style="background:rgba(20,184,166,0.08);color:var(--accent-primary-light);font-weight:600">
            </div>
          </div>
        </div>
      `;
    }).join('');
  },

  async onModalExamSelectChange(studentId) {
    const sel = document.getElementById('modal-result-exam-select');
    const newGroup = document.getElementById('modal-new-exam-group');
    const newTypeRow = document.getElementById('modal-new-exam-type-row');
    const inputsContainer = document.getElementById('modal-subject-inputs-container');
    if (!sel) return;

    if (sel.value === '__new__') {
      if (newGroup) newGroup.style.display = '';
      if (newTypeRow) newTypeRow.style.display = '';
      this._modalActiveExamType = document.getElementById('modal-new-exam-type')?.value || 'LGS';
      if (inputsContainer) inputsContainer.innerHTML = this.buildModalSubjectInputsHtml(this._modalActiveExamType, null);
      this.calcModalResultNets();
      return;
    }
    if (newGroup) newGroup.style.display = 'none';
    if (newTypeRow) newTypeRow.style.display = 'none';

    const examId = parseInt(sel.value);
    if (examId) {
      const [existing, exam] = await Promise.all([
        db.getResult(studentId, examId),
        db.getExam(examId),
      ]);
      this._modalActiveExamType = exam || 'LGS';
      if (inputsContainer) inputsContainer.innerHTML = this.buildModalSubjectInputsHtml(this._modalActiveExamType, existing);
      this.calcModalResultNets();
    }
  },

  // Yeni deneme oluşturma akışında kullanıcı tür seçimini değiştirdiğinde
  // ders kartlarını o türe göre yeniden oluşturur.
  onModalNewExamTypeChange() {
    this._modalActiveExamType = document.getElementById('modal-new-exam-type')?.value || 'LGS';
    const inputsContainer = document.getElementById('modal-subject-inputs-container');
    if (inputsContainer) inputsContainer.innerHTML = this.buildModalSubjectInputsHtml(this._modalActiveExamType, null);
    this.calcModalResultNets();
  },

  calcModalResultNets() {
    let totalNet = 0;
    getSubjectsForExam(this._modalActiveExamType).forEach(sub => {
      const c = parseInt(document.getElementById(`modal-sub-${sub.key}-correct`)?.value) || 0;
      const w = parseInt(document.getElementById(`modal-sub-${sub.key}-wrong`)?.value) || 0;
      const net = c - w / 3;
      const netEl = document.getElementById(`modal-sub-${sub.key}-net`);
      if (netEl) netEl.value = net.toFixed(2);
      totalNet += net;
    });
    const totalEl = document.getElementById('modal-result-total-net');
    if (totalEl) totalEl.textContent = totalNet.toFixed(2);
  },

  async saveStudentResultFromModal(studentId) {
    const sel = document.getElementById('modal-result-exam-select');
    if (!sel) return;

    let examId = sel.value;
    if (!examId) {
      UI.toast('Lütfen bir deneme seçin veya oluşturun', 'warning');
      return;
    }

    if (examId === '__new__') {
      const newName = document.getElementById('modal-new-exam-name')?.value?.trim();
      if (!newName) {
        UI.toast('Lütfen yeni deneme adını girin', 'warning');
        return;
      }
      const examType = document.getElementById('modal-new-exam-type')?.value || 'LGS';
      examId = await db.addExam({
        name: newName,
        date: new Date().toISOString().split('T')[0],
        examType,
      });
    }

    const subjects = {};
    getSubjectsForExam(this._modalActiveExamType).forEach(sub => {
      subjects[sub.key] = {
        correct: parseInt(document.getElementById(`modal-sub-${sub.key}-correct`)?.value) || 0,
        wrong: parseInt(document.getElementById(`modal-sub-${sub.key}-wrong`)?.value) || 0,
      };
    });

    await db.addResult({
      studentId: Number(studentId),
      examId: Number(examId),
      subjects,
    });

    UI.toast('Deneme sonucu başarıyla kaydedildi!', 'success');
    document.getElementById('add-student-result-modal')?.remove();

    if (this.currentPage === 'student-profile') {
      await this.renderStudentProfile(studentId);
    } else if (this.currentPage === 'students') {
      await this.renderStudents();
    } else {
      this.refreshCurrentPage();
    }
  },

  async onProfileSubjectChange(studentId) {
    const subjectKey = document.getElementById('profile-subject-select')?.value;
    const trend = await db.getStudentTrend(studentId);

    Analysis.destroyChart('profile-subject-trend');

    if (subjectKey === 'all') {
      Analysis.renderAllSubjectsTrendChart('profile-subject-trend', trend);
    } else {
      // Sadece bu dersin gerçekten var olduğu (aynı sınav türünden) denemeleri çiz
      const sameSubjectTrend = trend.filter(t => t.subjects && Object.prototype.hasOwnProperty.call(t.subjects, subjectKey));
      Analysis.renderSubjectTrendChart('profile-subject-trend', sameSubjectTrend, subjectKey);
    }
  },

  // ---- Exams List ----
  async renderExams() {
    const container = document.getElementById('page-exams');
    const [exams, averagesMap] = await Promise.all([
      db.getAllExams(),
      db.getAllExamsAverages()
    ]);

    if (exams.length === 0) {
      container.innerHTML = `
        <div class="card">
          <div class="empty-state">
            <div class="empty-icon">📝</div>
            <h3>Henüz deneme eklenmedi</h3>
            <p>Veri girişi sayfasından deneme ekleyebilirsiniz.</p>
            <button class="btn btn-primary" onclick="App.navigateTo('import')">➕ Veri Girişi</button>
          </div>
        </div>
      `;
      return;
    }

    // admin-panel-prompt.md bölüm 7: kademeye göre gruplu liste. Kademesi
    // (katılımcılarının çoğunluğundan) belirlenemeyen denemeler "Diğer/Karışık"
    // grubunda toplanır - bkz. db.getAllExamsAverages'taki dominantGrade.
    const groups = {};
    exams.forEach(exam => {
      const avg = averagesMap[exam.id];
      const grade = avg?.dominantGrade || null;
      const key = grade || '__other__';
      if (!groups[key]) groups[key] = { grade, exams: [] };
      groups[key].exams.push(exam);
    });
    const sortedKeys = Object.keys(groups).sort((a, b) => {
      if (a === '__other__') return 1;
      if (b === '__other__') return -1;
      return Number(a) - Number(b);
    });

    const examCardHtml = (exam) => {
      const avg = averagesMap[exam.id];
      return `
        <div class="stat-card" style="cursor:pointer" onclick="App.navigateTo('exam-detail', { examId: ${exam.id} })">
          <div style="display:flex;justify-content:space-between;align-items:start">
            <div>
              <h3 style="font-size:16px;font-weight:700">${exam.name} ${exam.source === 'platform_admin' ? '<span title="Platform tarafından eklendi" style="font-size:12px">🧭</span>' : ''}</h3>
              <p class="text-muted" style="font-size:13px">${UI.formatDate(exam.date)} · <span class="badge badge-info" style="font-size:10px;padding:1px 6px">${EXAM_TYPE_LABELS[exam.examType] || 'LGS'}</span></p>
            </div>
            ${exam.source === 'platform_admin' ? '' : `<button class="btn btn-danger btn-sm" onclick="event.stopPropagation(); App.deleteExam(${exam.id})" title="Sil">🗑</button>`}
          </div>
          ${avg ? `
            <div style="margin-top:12px;display:flex;gap:12px;flex-wrap:wrap">
              <div>
                <span class="text-muted" style="font-size:11px">Öğrenci</span>
                <div style="font-size:18px;font-weight:700">${avg.studentCount}</div>
              </div>
              <div>
                <span class="text-muted" style="font-size:11px">Ort. Net</span>
                <div style="font-size:18px;font-weight:700">${avg.totalNet.toFixed(1)}</div>
              </div>
              <div>
                <span class="text-muted" style="font-size:11px">En Yüksek</span>
                <div style="font-size:18px;font-weight:700;color:#4ade80">${avg.highestNet.toFixed(1)}</div>
              </div>
              <div>
                <span class="text-muted" style="font-size:11px">En Düşük</span>
                <div style="font-size:18px;font-weight:700;color:#fb7185">${avg.lowestNet.toFixed(1)}</div>
              </div>
            </div>
          ` : '<p class="text-muted mt-1" style="font-size:12px">Sonuç yok</p>'}
        </div>
      `;
    };

    const groupsHtml = sortedKeys.map(key => {
      const g = groups[key];
      const title = g.grade ? `${g.grade}. Sınıf Denemeleri` : 'Diğer / Karışık Denemeler';
      return `
        <div class="mt-2">
          <h4 style="font-size:14px;font-weight:600;color:var(--text-muted);margin-bottom:8px">${title} (${g.exams.length})</h4>
          <div class="stats-grid">${g.exams.map(examCardHtml).join('')}</div>
        </div>
      `;
    }).join('');

    // Veri Girişi Admini "+ Yeni Deneme" butonunu görmez (admin-panel-prompt.md
    // bölüm 7) - NOT: bu sadece UI'da gizler, backend'te henüz ayrıca
    // kısıtlanmıyor (bkz. server.py /api/me dataEntryOnly yorumu).
    const canCreateExam = !this.currentUser?.dataEntryOnly;

    container.innerHTML = `
      <div class="controls-bar">
        <h3 style="font-size:16px;font-weight:600">Tüm Denemeler</h3>
        ${canCreateExam ? `<button class="btn btn-primary btn-sm" onclick="App.showAddExamModal()">➕ Yeni Deneme</button>` : ''}
      </div>
      ${groupsHtml}
    `;
  },

  async deleteExam(id) {
    const exam = await db.getExam(id);
    if (exam?.source === 'platform_admin') {
      UI.toast('Bu deneme platform tarafından eklendi, buradan silinemez.', 'warning');
      return;
    }
    const ok = await UI.confirm('Bu denemeyi ve tüm sonuçlarını silmek istediğinize emin misiniz?');
    if (!ok) return;
    await db.deleteExam(id);
    UI.toast('Deneme silindi', 'success');
    this.renderExams();
  },

  showAddExamModal() {
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay active';
    overlay.id = 'add-exam-modal';
    overlay.innerHTML = `
      <div class="modal" style="max-width:480px">
        <div class="modal-header">
          <h2>📝 Yeni Deneme Oluştur</h2>
          <button class="modal-close" onclick="document.getElementById('add-exam-modal')?.remove()">✕</button>
        </div>
        <div class="modal-body">
          <div class="form-group">
            <label class="form-label">Deneme Adı <span style="color:var(--danger)">*</span></label>
            <input type="text" class="form-input" id="new-exam-name" placeholder="Örn: 1. Deneme">
          </div>
          <div class="form-group">
            <label class="form-label">Sınav Türü</label>
            <select class="form-select" id="new-exam-type">
              ${Object.keys(EXAM_TYPE_LABELS).map(t => `<option value="${t}">${EXAM_TYPE_LABELS[t]}</option>`).join('')}
            </select>
          </div>
          <div class="form-group">
            <label class="form-label">Tarih</label>
            <input type="date" class="form-input" id="new-exam-date" value="${new Date().toISOString().split('T')[0]}">
          </div>
          <div class="form-group">
            <label class="form-label">Açıklama (Opsiyonel)</label>
            <input type="text" class="form-input" id="new-exam-desc" placeholder="Açıklama...">
          </div>
        </div>
        <div class="modal-footer">
          <button class="btn btn-ghost" onclick="document.getElementById('add-exam-modal')?.remove()">İptal</button>
          <button class="btn btn-primary" onclick="App.addNewExam()">Oluştur</button>
        </div>
      </div>
    `;
    document.body.appendChild(overlay);
  },

  async addNewExam() {
    const name = document.getElementById('new-exam-name')?.value?.trim();
    const date = document.getElementById('new-exam-date')?.value;
    const description = document.getElementById('new-exam-desc')?.value?.trim();
    const examType = document.getElementById('new-exam-type')?.value || 'LGS';

    if (!name) {
      UI.toast('Deneme adı zorunludur', 'warning');
      return;
    }

    // Cift tiklama/dokunma ile ayni sinavin iki kez olusturulmasini engelle
    // (db.addExam zaten ayni isim+tarih+turu tespit ediyor, bu sadece butona
    // hizli art arda basildiginda ikinci istegin gitmesini onler - bkz. audit).
    const btn = document.querySelector('#add-exam-modal .btn-primary');
    if (btn) btn.disabled = true;
    try {
      await db.addExam({ name, date: date || new Date().toISOString().split('T')[0], description, examType });
      UI.toast('Deneme oluşturuldu!', 'success');
      document.getElementById('add-exam-modal')?.remove();
      this.renderExams();
    } finally {
      if (btn) btn.disabled = false;
    }
  },

  // ---- Exam Detail ----
  async renderExamDetail(examId) {
    const container = document.getElementById('page-exam-detail');

    if (!examId) {
      container.innerHTML = '<div class="card"><div class="empty-state"><h3>Deneme seçilmedi</h3></div></div>';
      return;
    }

    const exam = await db.getExam(examId);
    if (!exam) {
      container.innerHTML = '<div class="card"><div class="empty-state"><h3>Deneme bulunamadı</h3></div></div>';
      return;
    }

    const rankings = await db.getExamRankings(examId);
    const averages = await db.getExamAverages(examId);

    document.getElementById('page-title').innerHTML = `Deneme Detayı <span>${exam.name}</span>`;

    container.innerHTML = `
      <!-- Exam Stats -->
      <div class="stats-grid">
        <div class="stat-card">
          <div class="stat-icon purple">📝</div>
          <div class="stat-value">${rankings.length}</div>
          <div class="stat-label">Öğrenci Sayısı</div>
        </div>
        <div class="stat-card">
          <div class="stat-icon green">📊</div>
          <div class="stat-value">${averages ? averages.totalNet.toFixed(1) : '-'}</div>
          <div class="stat-label">Ortalama Net</div>
        </div>
        <div class="stat-card">
          <div class="stat-icon blue">🏆</div>
          <div class="stat-value">${rankings.length > 0 ? rankings[0].totalNet.toFixed(1) : '-'}</div>
          <div class="stat-label">En Yüksek Net</div>
        </div>
        <div class="stat-card">
          <div class="stat-icon orange">📅</div>
          <div class="stat-value" style="font-size:20px">${UI.formatDate(exam.date)}</div>
          <div class="stat-label">Deneme Tarihi</div>
        </div>
      </div>

      <div class="grid-2">
        <!-- Subject Averages Chart -->
        <div class="card">
          <div class="card-header">
            <h3 class="card-title"><span class="card-icon">📊</span> Ders Ortalamaları</h3>
          </div>
          <div class="chart-container" style="height:280px">
            <canvas id="exam-subject-chart"></canvas>
          </div>
        </div>

        <!-- Subject Stats -->
        <div class="card">
          <div class="card-header">
            <h3 class="card-title"><span class="card-icon">📋</span> Ders Bazlı İstatistik</h3>
          </div>
          <p class="text-muted" style="font-size:11px;margin:-4px 0 8px">Bir derse tıklayarak o dersin Soru & Konu Analizi'ni popup olarak görebilirsin.</p>
          <div id="exam-subject-stats-container"></div>
        </div>
      </div>

      <!-- Rankings Table -->
      <div class="card mt-2">
        <div class="card-header">
          <h3 class="card-title"><span class="card-icon">🏆</span> Sıralama</h3>
          <button class="btn btn-secondary btn-sm" onclick="ExportModule.generateExamReport(${examId})">📄 PDF İndir</button>
        </div>
        ${this.buildExamRankingsTable(rankings, exam)}
      </div>

      <!-- Soru & Konu (Kazanım) Analizi -->
      <div id="exam-topic-analysis-container"></div>
    `;

    // Render chart
    if (averages) {
      Analysis.renderExamSubjectBarsChart('exam-subject-chart', averages, exam.examType);
    }

    // Soru/konu analizi: sadece cevap anahtarı Excel'den yüklenip bir konu
    // haritası (topicMap) kaydedilmişse gösterilir - bkz. ImportOptical.loadAnswerKeyExcel
    const topicAnalysis = await db.getExamTopicAnalysis(examId);
    this._examTopicAnalysisCache = { examId, exam, averages, topicAnalysis };
    const statsContainer = document.getElementById('exam-subject-stats-container');
    if (statsContainer) statsContainer.innerHTML = this.buildSubjectStatsTable(exam, averages);

    const topicContainer = document.getElementById('exam-topic-analysis-container');
    if (topicContainer) topicContainer.innerHTML = this.buildTopicAnalysisCard(topicAnalysis);
  },

  // "Ders Bazlı İstatistik" tablosu - bir derse tıklamak o dersin Soru & Konu
  // Analizi'ni doğrudan bir modal (popup) içinde açar (bkz. showSubjectTopicModal)
  buildSubjectStatsTable(exam, averages) {
    return `
      <div class="table-wrapper">
        <table>
          <thead>
            <tr><th>Ders</th><th style="text-align:center">Ort. Net</th><th style="text-align:center">Soru</th></tr>
          </thead>
          <tbody>
            ${getSubjectsForExam(exam).map(sub => `
              <tr style="cursor:pointer" onclick="App.showSubjectTopicModal(${exam.id}, '${sub.key}')" title="${sub.name} için Soru & Konu Analizi'ni göster">
                <td>${UI.subjectBadge(sub.key)}</td>
                <td style="text-align:center">${UI.formatNet(averages?.[sub.key])}</td>
                <td style="text-align:center" class="text-muted">${sub.questions}</td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
    `;
  },

  // Ders Bazlı İstatistik'te bir derse tıklandığında çağrılır - sayfada aşağı
  // kaydırmak yerine o dersin soru/konu analizini doğrudan bir popup'ta açar.
  // _examTopicAnalysisCache üzerinden çalışır, DB'ye tekrar gitmez.
  showSubjectTopicModal(examId, subjectKey) {
    const cache = this._examTopicAnalysisCache;
    const sub = SUBJECT_LOOKUP[subjectKey];
    if (!cache || cache.examId !== examId || !sub) return;

    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay active';
    overlay.innerHTML = `
      <div class="modal modal-lg">
        <div class="modal-header">
          <h2>${sub.name} — Soru & Konu Analizi</h2>
          <button class="modal-close" data-action="close">✕</button>
        </div>
        <div class="modal-body">
          ${this.buildTopicAnalysisBody(cache.topicAnalysis, subjectKey)}
        </div>
      </div>
    `;
    overlay.addEventListener('click', (e) => {
      if (e.target === overlay || e.target.dataset.action === 'close') {
        overlay.remove();
        document.body.style.overflow = '';
      }
    });
    document.body.appendChild(overlay);
    document.body.style.overflow = 'hidden';
  },

  // Soru & Konu Analizi içeriği (başlıksız). subjectKey verilirse (bkz.
  // showSubjectTopicModal) sadece o derse filtrelenir, yoksa sınıf/deneme
  // genelinde en çok zorlanılan ilk 10 soru/8 konu gösterilir.
  buildTopicAnalysisBody(topicAnalysis, subjectKey) {
    if (!topicAnalysis) {
      return `<p class="text-muted" style="font-size:13px">Bu deneme için henüz bir konu (kazanım) haritası yüklenmemiş. Optik/TXT sekmesinde "Cevap Anahtarını Excel'den Yükle" ile yükleyip yeniden değerlendirirsen bu analiz burada görünür.</p>`;
    }
    if (!topicAnalysis.hasData) {
      return `<p class="text-muted" style="font-size:13px">Bu deneme için konu (kazanım) haritası yüklü, ancak henüz soru bazlı sonuç bulunmuyor. Bu analiz yalnızca Optik/TXT sekmesinden, cevap anahtarı Excel dosyasıyla birlikte değerlendirilen sonuçlarda oluşur.</p>`;
    }

    const sub = subjectKey ? SUBJECT_LOOKUP[subjectKey] : null;
    const questionStats = sub ? topicAnalysis.questionStats.filter(q => q.subjectKey === subjectKey) : topicAnalysis.questionStats;
    const topicStats = sub ? topicAnalysis.topicStats.filter(t => t.subjectKey === subjectKey) : topicAnalysis.topicStats;

    if (sub && questionStats.length === 0) {
      return `<p class="text-muted" style="font-size:13px">${sub.name} dersi için konu (kazanım) haritasında veri bulunamadı.</p>`;
    }

    // Sınıf geneli görünümde en zorlanılan ilk 10 soru/8 konu gösterilir;
    // bir ders seçiliyken (modal) zaten az sayıda soru kaldığından tamamı gösterilir.
    const worstQuestions = sub ? questionStats : questionStats.slice(0, 10);
    const worstTopics = sub ? topicStats : topicStats.slice(0, 8);
    const introText = sub
      ? `Bu dersin tüm sorularının ve konularının başarı analizi.`
      : `Cevap anahtarı Excel'inden yüklenen konu (kazanım) haritasına göre, sınıf genelinde en çok zorlanılan sorular ve konular. Belirli bir dersi görmek için "Ders Bazlı İstatistik" tablosundan bir derse tıkla.`;

    return `
      <p class="text-muted" style="font-size:13px;margin-bottom:14px">${introText}</p>
      <h4 style="font-size:13px;margin:4px 0 8px;font-weight:700">📉 En Çok Yanlış/Boş Yapılan Sorular</h4>
      ${this.renderQuestionStatsTable(worstQuestions)}
      <h4 style="font-size:13px;margin:20px 0 8px;font-weight:700">📚 Konu Bazlı Başarı (en zayıftan güçlüye)</h4>
      ${this.renderTopicStatsTable(worstTopics)}
    `;
  },

  // Deneme geneli "Soru & Konu Analizi" kartı (sınıfın tamamı, ilk 10 soru/8
  // konu). topicAnalysis null ise bu deneme için hiç konu haritası
  // yüklenmemiştir (Optik/TXT sekmesinde cevap anahtarı Excel'den yüklenmedi)
  // - kart hiç gösterilmez.
  buildTopicAnalysisCard(topicAnalysis) {
    if (!topicAnalysis) return '';
    return `
      <div class="card mt-2">
        <div class="card-header"><h3 class="card-title"><span class="card-icon">🎯</span> Soru & Konu Analizi</h3></div>
        ${this.buildTopicAnalysisBody(topicAnalysis, null)}
      </div>
    `;
  },

  // Başarı oranına göre renk/etiket - hem soru hem konu tablolarında kullanılır
  _topicSuccessLabel(rate) {
    if (rate < 40) return { color: '#ef4444', text: '🔴 Zayıf' };
    if (rate < 65) return { color: '#f59e0b', text: '🟡 Orta' };
    return { color: '#10b981', text: '🟢 İyi' };
  },

  renderQuestionStatsTable(questionStats) {
    return `
      <div class="table-wrapper">
        <table>
          <thead><tr><th>Ders</th><th style="text-align:center">Soru No</th><th>Konu (Kazanım)</th><th style="text-align:center">D/Y/B</th><th style="text-align:center">Başarı</th></tr></thead>
          <tbody>
            ${questionStats.map(q => {
              const label = this._topicSuccessLabel(q.successRate);
              return `
                <tr>
                  <td>${UI.subjectBadge(q.subjectKey)}</td>
                  <td style="text-align:center" class="font-mono">${q.dizilim}</td>
                  <td style="font-size:13px">${q.kazanim}</td>
                  <td style="text-align:center" class="font-mono"><span class="text-success">${q.correct}</span>/<span class="text-danger">${q.wrong}</span>/<span class="text-muted">${q.blank}</span></td>
                  <td style="text-align:center;font-weight:700;color:${label.color}">${q.successRate}%</td>
                </tr>
              `;
            }).join('')}
          </tbody>
        </table>
      </div>
    `;
  },

  renderTopicStatsTable(topicStats) {
    return `
      <div class="table-wrapper">
        <table>
          <thead><tr><th>Ders</th><th>Konu (Kazanım)</th><th style="text-align:center">Soru</th><th style="text-align:center">D/Y/B</th><th style="text-align:center">Başarı</th><th>Durum</th></tr></thead>
          <tbody>
            ${topicStats.map(t => {
              const label = this._topicSuccessLabel(t.successRate);
              return `
                <tr>
                  <td>${UI.subjectBadge(t.subjectKey)}</td>
                  <td style="font-size:13px">${t.kazanim}</td>
                  <td style="text-align:center" class="text-muted">${t.questionCount}</td>
                  <td style="text-align:center" class="font-mono"><span class="text-success">${t.correct}</span>/<span class="text-danger">${t.wrong}</span>/<span class="text-muted">${t.blank}</span></td>
                  <td style="text-align:center;font-weight:700">${t.successRate}%</td>
                  <td style="color:${label.color};font-weight:600">${label.text}</td>
                </tr>
              `;
            }).join('')}
          </tbody>
        </table>
      </div>
    `;
  },

  buildExamRankingsTable(rankings, exam) {
    const columns = [
      { label: 'Sıra', align: 'center', render: (row) => {
        const medal = row.rank === 1 ? '🥇' : row.rank === 2 ? '🥈' : row.rank === 3 ? '🥉' : '';
        return `${medal} ${row.rank}`;
      }},
      { label: 'Okul No', render: (row) => row.student?.schoolNumber || '-' },
      { label: 'Ad Soyad', render: (row) => `
        <div style="display:flex;align-items:center;gap:8px">
          <div class="result-avatar" style="width:28px;height:28px;font-size:10px;border-radius:6px">${UI.avatar()}</div>
          <strong>${row.student?.firstName || ''} ${row.student?.lastName || ''}</strong>
        </div>
      `},
      { label: 'Sınıf', render: (row) => row.student?.className || '-' },
      ...getSubjectsForExam(exam).map(sub => ({
        label: sub.name.substring(0, 6),
        align: 'center',
        render: (row) => UI.formatNet(row.subjects?.[sub.key]?.net),
      })),
      { label: 'Toplam', align: 'center', render: (row) => `<strong>${UI.formatNet(row.totalNet)}</strong>` },
      { label: '', align: 'center', render: (row) => `
        <button class="btn btn-secondary btn-sm" onclick="event.stopPropagation(); App.navigateTo('student-profile', { studentId: ${row.studentId} })">Profil</button>
      `},
    ];

    return UI.buildTable(columns, rankings);
  },

  // ---- Import Page ----
  async renderImport() {
    const container = document.getElementById('page-import');
    container.innerHTML = ImportModule.render();
    ImportModule.init();
  },

  // ---- Soru Girişi (Soru Havuzu - PDF yükleme & otomatik kırpma tespiti) ----
  // PDF -> /api/admin/question-bank/upload -> pdf_question_extractor otomatik
  // sınırları tespit eder -> her soru question_bank'e "pending_review"
  // durumuyla kırpılmış görüntüsüyle yazılır. Buradaki ızgaradan bir soruya
  // tıklayınca _qbOpenReview açılır: tam boyut önizleme + elle kırpma
  // düzeltme + konu/kazanım/zorluk girme + onayla/hariç tut.
  async renderQuestionBank() {
    // Sayfadan ayrılıp geri dönüldüğünde eski liste-yenileme döngüsü hâlâ
    // çalışıyorsa (bkz. loadQuestionBankBatches) iki döngünün üst üste
    // binmemesi için durdur - loadQuestionBankBatches zaten kendi eski
    // timer'ını temizler, bu sadece ekstra güvence.
    if (this._qbListPollTimer) { clearTimeout(this._qbListPollTimer); this._qbListPollTimer = null; }
    const container = document.getElementById('page-question-bank');
    const subjectOptionsHtml = Object.keys(SUBJECT_SETS).map(examType => {
      const opts = SUBJECT_SETS[examType]
        .map(s => `<option value="${s.key}">${s.name}</option>`).join('');
      return `<optgroup label="${EXAM_TYPE_LABELS[examType] || examType}">${opts}</optgroup>`;
    }).join('');

    container.innerHTML = `
      <div class="card" style="margin-top:0">
        <div class="card-header">
          <h3 class="card-title"><span class="card-icon">📝</span> Soru Havuzu — PDF'den Soru Girişi</h3>
        </div>
        <p class="text-muted" style="margin-bottom:16px">
          Bir test PDF'i yükleyin; sistem soruları otomatik olarak sınırlarına göre keser
          ve havuza "onay bekliyor" durumunda ekler. Yüklendikten sonra her soruya tıklayıp
          tam boyutta inceleyebilir, gerekirse kırpma sınırını elle düzeltip konu/kazanım/
          zorluk/doğru cevap girerek onaylayabilirsiniz.
        </p>
        <div style="display:flex;gap:16px;flex-wrap:wrap;margin-bottom:16px">
          <div class="form-group" style="max-width:320px;margin-bottom:0">
            <label class="form-label">Ders</label>
            <select class="form-select" id="qb-subject-select">${subjectOptionsHtml}</select>
          </div>
          <div class="form-group" style="max-width:140px;margin-bottom:0">
            <label class="form-label">Kitapçık</label>
            <select class="form-select" id="qb-booklet-select">
              ${['A', 'B', 'C', 'D', 'E'].map(c => `<option value="${c}">${c}</option>`).join('')}
            </select>
          </div>
          <div class="form-group" style="max-width:160px;margin-bottom:0">
            <label class="form-label">Sınıf Seviyesi <span class="text-muted" style="font-weight:400">(ops.)</span></label>
            <select class="form-select" id="qb-grade-select"><option value="">— Seçilmedi —</option></select>
          </div>
        </div>
        <div class="drop-zone" id="qb-drop-zone">
          <div class="drop-icon">📄</div>
          <h3>Test PDF'ini sürükleyip bırakın</h3>
          <p>veya dosya seçmek için tıklayın (.pdf)</p>
          <input type="file" id="qb-file-input" accept=".pdf" style="display:none">
        </div>
        <div id="qb-status" style="margin-top:14px"></div>
        <div id="qb-results"></div>
        <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:14px">
          <button class="btn btn-primary btn-sm" onclick="App.tryAiGenerateQuestion('ai')">🤖 AI ile Hızlı Soru Üret</button>
          <button class="btn btn-secondary btn-sm" onclick="App.tryAiGenerateQuestion('manual')">✍️ Hızlı Soru Yaz (Editör)</button>
        </div>
        <div id="qb-ai-note" class="text-muted" style="margin-top:8px;font-size:13px"></div>
      </div>
      <div class="card mt-2">
        <div class="card-header" style="justify-content:space-between">
          <h3 class="card-title"><span class="card-icon">🗂️</span> Yüklenen Setler</h3>
          <button class="btn btn-secondary btn-sm" onclick="App.exportApprovedQuestions()">⬇️ Onaylanmış Soruları İndir (ZIP)</button>
        </div>
        <div id="qb-batch-list"><p class="text-muted">Yükleniyor...</p></div>
      </div>
      <div class="card mt-2">
        <div class="card-header"><h3 class="card-title"><span class="card-icon">🧠</span> Beceriler (Skill)</h3></div>
        <p class="text-muted" style="margin-bottom:12px">
          Sorular beceriyle etiketlenir (konu değil, "Ortak Payda Bulma" gibi ölçülebilir bir yetenek).
          Yeni bir beceri önerebilirsiniz - onay için başka bir yetkili incelemeli (dört göz ilkesi,
          kendi önerdiğinizi siz onaylayamazsınız).
        </p>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px">
          <input type="text" class="form-control" id="skill-new-name" style="max-width:240px" placeholder="Beceri adı (örn. Ortak Payda Bulma)">
          <input type="text" class="form-control" id="skill-new-description" style="max-width:320px" placeholder="Açıklama (opsiyonel)">
          <button class="btn btn-secondary btn-sm" onclick="App.proposeSkill()">➕ Beceri Öner</button>
        </div>
        <div style="display:flex;gap:8px;margin-bottom:10px">
          <select class="form-select" id="skill-status-filter" style="max-width:200px" onchange="App.loadSkills()">
            <option value="">Tüm Durumlar</option>
            <option value="pending_review" selected>İncelemede</option>
            <option value="active">Aktif</option>
            <option value="rejected">Reddedildi</option>
          </select>
        </div>
        <div id="skill-list"><p class="text-muted">Yükleniyor...</p></div>
      </div>`;

    ImportModule.setupDropZone('qb-drop-zone', 'qb-file-input', (file) => this.uploadQuestionBankPdf(file));
    this.loadQuestionBankBatches();
    this.loadSkills();
    this._loadQbGradeLevels();
  },

  async _loadQbGradeLevels() {
    const sel = document.getElementById('qb-grade-select');
    if (!sel) return;
    try {
      const res = await fetch('/api/admin/question-bank/grade-levels');
      const data = await res.json();
      if (!res.ok) return;
      sel.innerHTML = `<option value="">— Seçilmedi —</option>` +
        (data.gradeLevels || []).map(g => `<option value="${g.id}">${g.name}. Sınıf</option>`).join('');
    } catch (_) { /* opsiyonel alan - sessizce vazgeç */ }
  },

  async proposeSkill() {
    const nameEl = document.getElementById('skill-new-name');
    const descEl = document.getElementById('skill-new-description');
    const name = nameEl.value.trim();
    if (!name) { UI.toast('Beceri adı gerekli.', 'warning'); return; }
    try {
      const res = await fetch('/api/admin/question-bank/skills', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, description: descEl.value.trim() || null }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Beceri önerilemedi.');
      UI.toast('Beceri önerildi - onay bekliyor.', 'success');
      nameEl.value = ''; descEl.value = '';
      this.loadSkills();
    } catch (err) {
      UI.toast(err.message, 'danger');
    }
  },

  async loadSkills() {
    const listEl = document.getElementById('skill-list');
    const status = document.getElementById('skill-status-filter')?.value || '';
    try {
      const res = await fetch(`/api/admin/question-bank/skills${status ? '?status=' + status : ''}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Beceriler yüklenemedi.');
      this._renderSkillList(data.skills || []);
    } catch (err) {
      listEl.innerHTML = `<p class="text-muted">❌ ${err.message}</p>`;
    }
  },

  _renderSkillList(skills) {
    const listEl = document.getElementById('skill-list');
    if (!skills.length) { listEl.innerHTML = '<p class="text-muted">Bu durumda beceri yok.</p>'; return; }
    const statusLabels = {
      pending_review: ['⏳ İncelemede', 'var(--warning)'],
      active: ['✅ Aktif', 'var(--success)'],
      rejected: ['🚫 Reddedildi', 'var(--danger)'],
    };
    listEl.innerHTML = `<div class="table-wrapper"><table style="width:100%;border-collapse:collapse">
      <tr style="text-align:left;color:var(--text-muted);font-size:13px">
        <th style="padding:8px">Beceri</th><th style="padding:8px">Öneren</th>
        <th style="padding:8px">Durum</th><th style="padding:8px"></th>
      </tr>
      ${skills.map(s => {
        const [label, color] = statusLabels[s.status] || statusLabels.pending_review;
        const reasonHtml = s.status === 'rejected' && s.rejection_reason
          ? `<div class="text-muted" style="font-size:11px">Gerekçe: ${s.rejection_reason}</div>` : '';
        const actionsHtml = s.status === 'pending_review'
          ? (s.is_own
              ? `<span class="text-muted" style="font-size:11.5px">👤 Kendi öneriniz - başkası onaylamalı</span>`
              : `<button class="btn btn-primary btn-sm" onclick="App.reviewSkill(${s.id}, 'active')">✅ Onayla</button>
                 <button class="btn btn-danger btn-sm" onclick="App.reviewSkill(${s.id}, 'rejected')">🚫 Reddet</button>`)
          : '';
        return `<tr style="border-top:1px solid var(--bg-glass-border);font-size:13px">
          <td style="padding:8px">${s.name}${s.description ? `<div class="text-muted" style="font-size:11px">${s.description}</div>` : ''}</td>
          <td style="padding:8px">${s.created_by_name || '-'}</td>
          <td style="padding:8px"><span style="color:${color}">${label}</span>${reasonHtml}</td>
          <td style="padding:8px;text-align:right;white-space:nowrap">${actionsHtml}</td>
        </tr>`;
      }).join('')}
    </table></div>`;
  },

  async reviewSkill(skillId, status) {
    let rejectionReason = null;
    if (status === 'rejected') {
      rejectionReason = await this._qbTextPromptModal('Reddetme Gerekçesi', 'Zorunlu');
      if (!rejectionReason) { UI.toast('Gerekçe girilmeden reddedilemez.', 'warning'); return; }
    }
    try {
      const res = await fetch(`/api/admin/question-bank/skills/${skillId}`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status, rejectionReason }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Güncellenemedi.');
      UI.toast(status === 'active' ? 'Beceri onaylandı ✅' : 'Beceri reddedildi', 'success');
      this.loadSkills();
    } catch (err) {
      UI.toast(err.message, 'danger');
    }
  },

  exportApprovedQuestions() {
    const subjectSelect = document.getElementById('qb-subject-select');
    const subjectCode = subjectSelect ? subjectSelect.value : '';
    const url = '/api/admin/question-bank/export' + (subjectCode ? `?subject_code=${encodeURIComponent(subjectCode)}` : '');
    window.location.href = url;
  },

  _qbAiGenState: null,

  async tryAiGenerateQuestion(initialMode = 'ai') {
    const subjectSelect = document.getElementById('qb-subject-select');
    const gradeSelect = document.getElementById('qb-grade-select');
    const defaultSubjectCode = subjectSelect ? subjectSelect.value : 'matematik';
    const defaultGradeId = gradeSelect ? gradeSelect.value : '';

    let gradeLevels = [];
    try {
      const res = await fetch('/api/admin/question-bank/grade-levels');
      const data = await res.json();
      if (res.ok) gradeLevels = data.gradeLevels || [];
    } catch (_) {}

    const subjectOptionsHtml = Object.keys(SUBJECT_SETS).map(examType => {
      const opts = SUBJECT_SETS[examType]
        .map(s => `<option value="${s.key}" ${s.key === defaultSubjectCode ? 'selected' : ''}>${s.name}</option>`).join('');
      return `<optgroup label="${EXAM_TYPE_LABELS[examType] || examType}">${opts}</optgroup>`;
    }).join('');

    this._qbAiGenState = {
      curriculumTree: [],
      questions: initialMode === 'manual' ? [{
        stem: '',
        options: { A: '', B: '', C: '', D: '' },
        correctAnswer: 'A',
        explanation: '',
        difficulty: 'orta',
        questionPattern: 'yeni_nesil_soru',
        tags: [],
      }] : [],
    };

    let overlay = document.getElementById('qb-aigen-overlay');
    if (overlay) overlay.remove();
    overlay = document.createElement('div');
    overlay.id = 'qb-aigen-overlay';
    overlay.className = 'modal-overlay active';
    overlay.style.zIndex = '1150';
    overlay.addEventListener('mousedown', (e) => {
      if (e.target === overlay) this._qbCloseAiGenModal();
    });

    overlay.innerHTML = `
      <div class="modal modal-lg" style="max-width:1080px;max-height:92vh;display:flex;flex-direction:column">
        <div class="modal-header">
          <h2>🤖 Hızlı Soru Üretim & Yazım Stüdyosu</h2>
          <button class="modal-close" onclick="App._qbCloseAiGenModal()">✕</button>
        </div>
        <div class="modal-body" style="overflow-y:auto;flex:1">
          <div class="card" style="margin-top:0;padding:16px;background:rgba(20,184,166,0.04);border:1px solid rgba(20,184,166,0.2)">
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px">
              <div class="form-group" style="margin-bottom:0">
                <label class="form-label">Ders</label>
                <select class="form-select" id="qbaig-subject" onchange="App._qbAiGenLoadCurriculum()">${subjectOptionsHtml}</select>
              </div>
              <div class="form-group" style="margin-bottom:0">
                <label class="form-label">Sınıf Seviyesi</label>
                <select class="form-select" id="qbaig-grade" onchange="App._qbAiGenLoadCurriculum()">
                  ${gradeLevels.map(g => `<option value="${g.id}" data-grade-name="${g.name}" ${String(g.id) === String(defaultGradeId) || (!defaultGradeId && g.name === '8') ? 'selected' : ''}>${g.name}. Sınıf</option>`).join('')}
                </select>
              </div>
              <div class="form-group" style="margin-bottom:0">
                <label class="form-label">Zorluk</label>
                <select class="form-select" id="qbaig-difficulty">
                  <option value="kolay">Kolay</option>
                  <option value="orta" selected>Orta</option>
                  <option value="zor">Zor</option>
                </select>
              </div>
              <div class="form-group" style="margin-bottom:0">
                <label class="form-label">Soru Kalıbı / Tarzı</label>
                <select class="form-select" id="qbaig-pattern">
                  <option value="yeni_nesil_soru" selected>Yeni Nesil (Beceri Temelli)</option>
                  <option value="problem_sorusu">Problem Sorusu</option>
                  <option value="yorum_sorusu">Yorum & Çıkarım Sorusu</option>
                  <option value="islem_sorusu">Kazanım / İşlem Sorusu</option>
                </select>
              </div>
              <div class="form-group" style="margin-bottom:0">
                <label class="form-label">Üretilecek Soru Adedi</label>
                <select class="form-select" id="qbaig-count">
                  ${[1, 2, 3, 5, 10].map(n => `<option value="${n}" ${n === 3 ? 'selected' : ''}>${n} Soru</option>`).join('')}
                </select>
              </div>
            </div>

            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin-top:12px">
              <div class="form-group" style="margin-bottom:0">
                <label class="form-label">Ünite / Tema <span class="text-muted" style="font-weight:400">(MEB Müfredatı)</span></label>
                <select class="form-select" id="qbaig-tema" onchange="App._qbAiGenOnTemaChange()"></select>
              </div>
              <div class="form-group" style="margin-bottom:0">
                <label class="form-label">Alt Konu</label>
                <select class="form-select" id="qbaig-konu" onchange="App._qbAiGenOnKonuChange()"></select>
              </div>
              <div class="form-group" style="margin-bottom:0">
                <label class="form-label">MEB Kazanımı</label>
                <select class="form-select" id="qbaig-kazanim"></select>
              </div>
            </div>

            <div style="display:grid;grid-template-columns:1fr auto;gap:12px;margin-top:12px;align-items:end">
              <div class="form-group" style="margin-bottom:0">
                <label class="form-label">Özel Konu / Yönerge <span class="text-muted" style="font-weight:400">(opsiyonel — örn: "Günlük hayattan tablo yorumlama içersin", "Tuzak şıkta işaret hatası olsun")</span></label>
                <input type="text" class="form-control" id="qbaig-prompt" placeholder="Özel bir senaryo, bağlam veya dikkat edilmesini istediğiniz noktayı yazın...">
              </div>
              <div style="display:flex;gap:8px">
                <button class="btn btn-secondary" onclick="App._qbAiGenAddEmptyQuestion()">➕ Boş Soru Kartı Ekle</button>
                <button class="btn btn-primary" id="qbaig-generate-btn" onclick="App._qbAiGenRunPreview()">✨ AI ile Soru Üret</button>
              </div>
            </div>
          </div>

          <div id="qbaig-status" style="margin-top:12px"></div>
          <div id="qbaig-questions-wrap" style="margin-top:12px"></div>
        </div>
        <div class="modal-footer" style="justify-content:space-between;align-items:center">
          <div style="display:flex;gap:10px;align-items:center;flex:1;max-width:460px">
            <label class="text-muted" style="font-size:12.5px;white-space:nowrap">Set Adı:</label>
            <input type="text" class="form-control" id="qbaig-batch-title" placeholder="Otomatik adlandırılır (isteğe bağlı)">
          </div>
          <div style="display:flex;gap:8px">
            <button class="btn btn-ghost" onclick="App._qbCloseAiGenModal()">Kapat</button>
            <button class="btn btn-primary" id="qbaig-save-btn" onclick="App._qbAiGenSaveToBank()">💾 Soruları Havuza Kaydet</button>
          </div>
        </div>
      </div>`;

    document.body.appendChild(overlay);
    document.body.style.overflow = 'hidden';
    await this._qbAiGenLoadCurriculum();
    this._qbAiGenRenderQuestions();
  },

  _qbCloseAiGenModal() {
    const overlay = document.getElementById('qb-aigen-overlay');
    if (overlay) overlay.remove();
    document.body.style.overflow = '';
    this._qbAiGenState = null;
  },

  async _qbAiGenLoadCurriculum() {
    const s = this._qbAiGenState;
    if (!s) return;
    const subjectCode = document.getElementById('qbaig-subject')?.value || '';
    const gradeSel = document.getElementById('qbaig-grade');
    const gradeName = gradeSel?.selectedOptions[0]?.dataset.gradeName || '';
    try {
      const res = await fetch(`/api/admin/question-bank/curriculum?subject_code=${encodeURIComponent(subjectCode)}&grade_level=${encodeURIComponent(gradeName)}`);
      const data = await res.json();
      s.curriculumTree = res.ok ? (data.curriculum || []) : [];
    } catch (_) {
      s.curriculumTree = [];
    }
    const temaSel = document.getElementById('qbaig-tema');
    if (!temaSel) return;
    if (!s.curriculumTree.length) {
      temaSel.innerHTML = `<option value="">— Müfredat kaydı yok (serbest yönerge kullanın) —</option>`;
    } else {
      temaSel.innerHTML = `<option value="">— Tüm Üniteler / Serbest —</option>` +
        s.curriculumTree.map(t => `<option value="${t.id}">${t.name}</option>`).join('');
    }
    this._qbAiGenOnTemaChange();
  },

  _qbAiGenOnTemaChange() {
    const s = this._qbAiGenState;
    const temaSel = document.getElementById('qbaig-tema');
    const konuSel = document.getElementById('qbaig-konu');
    if (!s || !temaSel || !konuSel) return;
    const tema = (s.curriculumTree || []).find(t => String(t.id) === temaSel.value);
    const konular = tema ? (tema.children || []) : [];
    konuSel.innerHTML = konular.length
      ? `<option value="">— Tüm Alt Konular —</option>` + konular.map(k => `<option value="${k.id}">${k.name}</option>`).join('')
      : `<option value="">—</option>`;
    this._qbAiGenOnKonuChange();
  },

  _qbAiGenOnKonuChange() {
    const s = this._qbAiGenState;
    const temaSel = document.getElementById('qbaig-tema');
    const konuSel = document.getElementById('qbaig-konu');
    const kazSel = document.getElementById('qbaig-kazanim');
    if (!s || !temaSel || !konuSel || !kazSel) return;
    const tema = (s.curriculumTree || []).find(t => String(t.id) === temaSel.value);
    const konu = tema ? (tema.children || []).find(k => String(k.id) === konuSel.value) : null;
    const kazanimlar = konu ? (konu.children || []) : [];
    kazSel.innerHTML = kazanimlar.length
      ? kazanimlar.map(k => `<option value="${k.id}">${k.code} — ${k.name}</option>`).join('')
      : `<option value="">—</option>`;
  },

  _qbAiGenSyncDomToState() {
    const s = this._qbAiGenState;
    if (!s || !s.questions) return;
    const cards = document.querySelectorAll('.qbaig-q-card');
    cards.forEach((card) => {
      const idx = parseInt(card.dataset.qIndex, 10);
      const q = s.questions[idx];
      if (!q) return;
      q.stem = card.querySelector('.qbaig-q-stem')?.value || '';
      q.options = {
        A: card.querySelector('.qbaig-q-opt-A')?.value || '',
        B: card.querySelector('.qbaig-q-opt-B')?.value || '',
        C: card.querySelector('.qbaig-q-opt-C')?.value || '',
        D: card.querySelector('.qbaig-q-opt-D')?.value || '',
      };
      q.correctAnswer = card.querySelector('.qbaig-q-ans')?.value || 'A';
      q.explanation = card.querySelector('.qbaig-q-expl')?.value || '';
      q.difficulty = card.querySelector('.qbaig-q-diff')?.value || 'orta';
      q.questionPattern = card.querySelector('.qbaig-q-pat')?.value || 'yeni_nesil_soru';
    });
  },

  _qbAiGenAddEmptyQuestion() {
    const s = this._qbAiGenState;
    if (!s) return;
    this._qbAiGenSyncDomToState();
    const diff = document.getElementById('qbaig-difficulty')?.value || 'orta';
    const pat = document.getElementById('qbaig-pattern')?.value || 'yeni_nesil_soru';
    s.questions.push({
      stem: '',
      options: { A: '', B: '', C: '', D: '' },
      correctAnswer: 'A',
      explanation: '',
      difficulty: diff,
      questionPattern: pat,
      tags: [],
    });
    this._qbAiGenRenderQuestions();
  },

  _qbAiGenRemoveQuestion(index) {
    const s = this._qbAiGenState;
    if (!s) return;
    this._qbAiGenSyncDomToState();
    s.questions.splice(index, 1);
    this._qbAiGenRenderQuestions();
  },

  _qbAiGenRenderQuestions() {
    const s = this._qbAiGenState;
    const wrap = document.getElementById('qbaig-questions-wrap');
    const saveBtn = document.getElementById('qbaig-save-btn');
    if (!s || !wrap) return;
    if (saveBtn) saveBtn.disabled = !s.questions.length;
    if (!s.questions.length) {
      wrap.innerHTML = `
        <div style="text-align:center;padding:28px;border:1px dashed var(--bg-glass-border);border-radius:12px;color:var(--text-muted)">
          Yukarıdan ders, kazanım, zorluk ve soru kalıbını seçip <b>"✨ AI ile Soru Üret"</b> butonuna basın veya <b>"➕ Boş Soru Kartı Ekle"</b> ile doğrudan kendiniz yazın.
        </div>`;
      return;
    }
    const esc = (v) => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    wrap.innerHTML = s.questions.map((q, i) => `
      <div class="card qbaig-q-card" data-q-index="${i}" style="margin-top:12px;padding:16px;border:1px solid var(--bg-glass-border)">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;gap:10px;flex-wrap:wrap">
          <div style="font-weight:700;font-size:15px">📝 Soru ${i + 1}</div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
            <label style="font-size:12px;color:var(--text-muted)">Doğru Cevap:</label>
            <select class="form-select qbaig-q-ans" style="width:74px;padding:4px 8px">
              ${['A', 'B', 'C', 'D'].map(k => `<option value="${k}" ${q.correctAnswer === k ? 'selected' : ''}>${k}</option>`).join('')}
            </select>
            <select class="form-select qbaig-q-diff" style="width:95px;padding:4px 8px">
              <option value="kolay" ${q.difficulty === 'kolay' ? 'selected' : ''}>Kolay</option>
              <option value="orta" ${q.difficulty === 'orta' ? 'selected' : ''}>Orta</option>
              <option value="zor" ${q.difficulty === 'zor' ? 'selected' : ''}>Zor</option>
            </select>
            <select class="form-select qbaig-q-pat" style="width:150px;padding:4px 8px">
              <option value="yeni_nesil_soru" ${q.questionPattern === 'yeni_nesil_soru' ? 'selected' : ''}>Yeni Nesil</option>
              <option value="problem_sorusu" ${q.questionPattern === 'problem_sorusu' ? 'selected' : ''}>Problem</option>
              <option value="yorum_sorusu" ${q.questionPattern === 'yorum_sorusu' ? 'selected' : ''}>Yorum</option>
              <option value="islem_sorusu" ${q.questionPattern === 'islem_sorusu' ? 'selected' : ''}>İşlem</option>
            </select>
            <button class="btn btn-danger btn-sm" onclick="App._qbAiGenRemoveQuestion(${i})" title="Bu soruyu kaldır">🗑️</button>
          </div>
        </div>
        <div class="form-group" style="margin-bottom:10px">
          <label class="form-label" style="font-size:12px">Soru Kökü & Öncüller (Hızlıca düzenleyebilirsiniz)</label>
          <textarea class="form-control qbaig-q-stem" rows="4" placeholder="Soru metnini buraya yazın...">${esc(q.stem)}</textarea>
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-bottom:10px">
          ${['A', 'B', 'C', 'D'].map(k => `
            <div style="display:flex;align-items:center;gap:6px">
              <span style="font-weight:700;min-width:22px;color:var(--accent-primary)">${k})</span>
              <input type="text" class="form-control qbaig-q-opt-${k}" value="${esc((q.options || {})[k] || '')}" placeholder="${k} seçeneği...">
            </div>
          `).join('')}
        </div>
        <div class="form-group" style="margin-bottom:0">
          <label class="form-label" style="font-size:12px">Çözüm / Açıklama <span class="text-muted" style="font-weight:400">(Öğrenci pratik modunda zorlandığında ipucu olarak gösterilir)</span></label>
          <textarea class="form-control qbaig-q-expl" rows="2" placeholder="Adım adım çözüm...">${esc(q.explanation)}</textarea>
        </div>
      </div>`).join('');
  },

  async _qbAiGenRunPreview() {
    const s = this._qbAiGenState;
    if (!s) return;
    this._qbAiGenSyncDomToState();

    const btn = document.getElementById('qbaig-generate-btn');
    const statusEl = document.getElementById('qbaig-status');
    const subjectCode = document.getElementById('qbaig-subject')?.value || '';
    const gradeSel = document.getElementById('qbaig-grade');
    const gradeLevelId = parseInt(gradeSel?.value, 10) || null;
    const gradeLevel = gradeSel?.selectedOptions[0]?.dataset.gradeName || '8';
    const difficulty = document.getElementById('qbaig-difficulty')?.value || 'orta';
    const questionPattern = document.getElementById('qbaig-pattern')?.value || 'yeni_nesil_soru';
    const count = parseInt(document.getElementById('qbaig-count')?.value, 10) || 3;
    const customPrompt = document.getElementById('qbaig-prompt')?.value.trim() || '';

    const temaSel = document.getElementById('qbaig-tema');
    const konuSel = document.getElementById('qbaig-konu');
    const kazSel = document.getElementById('qbaig-kazanim');
    const curriculumNodeId = parseInt(kazSel?.value, 10) || null;
    const topicName = (konuSel?.value && konuSel.selectedOptions[0]?.textContent)
      || (temaSel?.value && temaSel.selectedOptions[0]?.textContent)
      || '';
    const kazanimText = (kazSel?.value && kazSel.selectedOptions[0]?.textContent) || '';

    btn.disabled = true;
    const origText = btn.textContent;
    btn.textContent = '⏳ AI Soruları Yazıyor...';
    statusEl.innerHTML = `<p class="text-muted">🤖 Gemini MEB kazanımlarına uygun ${count} adet özgün soru hazırlıyor, lütfen birkaç saniye bekleyin...</p>`;

    try {
      const res = await fetch('/api/admin/question-bank/ai-generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action: 'preview',
          subjectCode,
          gradeLevelId,
          gradeLevel,
          curriculumNodeId,
          topicName,
          kazanimText,
          difficulty,
          questionPattern,
          count,
          customPrompt,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Soru üretilemedi.');
      const newQuestions = data.questions || [];
      // Mevcut dolu sorular varsa altına ekle, sadece boş şablon varsa değiştir
      const existingNonEmpty = s.questions.filter(q => q.stem.trim() || Object.values(q.options || {}).some(v => v.trim()));
      s.questions = [...existingNonEmpty, ...newQuestions];
      this._qbAiGenRenderQuestions();
      statusEl.innerHTML = `<p style="color:var(--success)">✅ ${newQuestions.length} yeni soru üretildi! Metinleri ve şıkları aşağıdan inceleyip düzenleyebilir veya doğrudan havuza kaydedebilirsiniz.</p>`;
    } catch (err) {
      statusEl.innerHTML = `<p style="color:var(--danger)">❌ ${err.message}</p>`;
    } finally {
      btn.disabled = false;
      btn.textContent = origText;
    }
  },

  async _qbAiGenSaveToBank() {
    const s = this._qbAiGenState;
    if (!s) return;
    this._qbAiGenSyncDomToState();

    const validQuestions = s.questions.filter(q => q.stem.trim() && Object.values(q.options || {}).filter(v => v.trim()).length >= 2);
    if (!validQuestions.length) {
      UI.toast('Kaydetmek için en az bir sorunun soru kökünü ve şıklarını doldurun.', 'warning');
      return;
    }

    const saveBtn = document.getElementById('qbaig-save-btn');
    const statusEl = document.getElementById('qbaig-status');
    const subjectCode = document.getElementById('qbaig-subject')?.value || '';
    const gradeSel = document.getElementById('qbaig-grade');
    const gradeLevelId = parseInt(gradeSel?.value, 10) || null;
    const gradeLevel = gradeSel?.selectedOptions[0]?.dataset.gradeName || '8';
    const difficulty = document.getElementById('qbaig-difficulty')?.value || 'orta';
    const questionPattern = document.getElementById('qbaig-pattern')?.value || 'yeni_nesil_soru';
    const batchTitle = document.getElementById('qbaig-batch-title')?.value.trim() || '';

    const temaSel = document.getElementById('qbaig-tema');
    const konuSel = document.getElementById('qbaig-konu');
    const kazSel = document.getElementById('qbaig-kazanim');
    const curriculumNodeId = parseInt(kazSel?.value, 10) || null;
    const topicName = (konuSel?.value && konuSel.selectedOptions[0]?.textContent)
      || (temaSel?.value && temaSel.selectedOptions[0]?.textContent)
      || '';

    saveBtn.disabled = true;
    const origText = saveBtn.textContent;
    saveBtn.textContent = '💾 Kaydediliyor...';

    try {
      const res = await fetch('/api/admin/question-bank/ai-generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action: 'save',
          subjectCode,
          gradeLevelId,
          gradeLevel,
          curriculumNodeId,
          topicName,
          difficulty,
          questionPattern,
          batchTitle,
          questions: validQuestions,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Sorular kaydedilemedi.');
      UI.toast(`✅ ${data.savedCount} soru yüksek çözünürlüklü kart olarak Soru Havuzu'na eklendi!`, 'success');
      this._qbCloseAiGenModal();
      await this.loadQuestionBankBatches();
      if (data.batchId) {
        this._qbShowBatchGrid(data.batchId);
      }
    } catch (err) {
      if (statusEl) statusEl.innerHTML = `<p style="color:var(--danger)">❌ ${err.message}</p>`;
      UI.toast(err.message, 'danger');
    } finally {
      if (saveBtn) {
        saveBtn.disabled = false;
        saveBtn.textContent = origText;
      }
    }
  },

  // Yükleme artık asenkron (bkz. uploadQuestionBankPdf): POST istek hemen
  // batchId ile döner, gerçek OCR arka planda çalışır. İlerleme (gerçek
  // sayfa sayısı, hem de iptal) bu LİSTE üzerinden takip edilir - ayrı bir
  // sayfa-içi poll döngüsü değil, çünkü kalıcılığı DB sağlıyor (bkz.
  // server.py pages_processed/cancel_requested): sekme kapatılıp saatler
  // sonra bu sayfaya dönülse bile, hâlâ 'processing' bir set varsa liste
  // kendini otomatik yeniler - kullanıcının "az önce ben mi yükledim" olup
  // olmadığına bakmaz, DB'deki gerçek duruma bakar.
  _qbListPollTimer: null,
  _qbListPollCount: 0,
  _qbJustUploadedBatchId: null,

  async loadQuestionBankBatches() {
    const listEl = document.getElementById('qb-batch-list');
    if (this._qbListPollTimer) { clearTimeout(this._qbListPollTimer); this._qbListPollTimer = null; }
    if (!listEl) return; // sayfadan ayrılınmış - döngüyü burada durdur
    try {
      const res = await fetch('/api/admin/question-bank/batches');
      const data = await res.json();
      const batches = data.batches || [];
      if (!batches.length) {
        listEl.innerHTML = `<p class="text-muted">Henüz PDF yüklenmemiş.</p>`;
      } else {
        listEl.innerHTML = batches.map(b => this._qbRenderBatchRow(b)).join('');
      }

      // Az önce BU sekmeden yüklenen batch bitti mi? (toast + otomatik inceleme)
      // 'queued' de HENÜZ BİTMEMİŞ sayılır (bkz. proje notu - basit DB
      // kuyruğu) - aksi halde kuyrukta bekleyen bir iş "bitti" sanılıp
      // _qbJustUploadedBatchId erkenden sıfırlanır, iş gerçekten bitince
      // toast/otomatik inceleme açma hiç tetiklenmez.
      if (this._qbJustUploadedBatchId) {
        const mine = batches.find(b => b.id === this._qbJustUploadedBatchId);
        if (mine && mine.status !== 'processing' && mine.status !== 'queued') {
          if (mine.status === 'ready_for_review') {
            UI.toast(`✅ ${mine.source_filename}: ${mine.question_count} soru tespit edildi.`, 'success');
            this._qbShowBatchGrid(mine.id);
          } else if (mine.status === 'cancelled') {
            UI.toast('İşlem iptal edildi.', 'warning');
          } else if (mine.status === 'failed') {
            UI.toast('İşlem başarısız: ' + (mine.error_message || 'bilinmeyen hata'), 'danger');
          }
          this._qbJustUploadedBatchId = null;
        }
      }

      const anyProcessing = batches.some(b => b.status === 'processing' || b.status === 'queued');
      if (anyProcessing) {
        this._qbListPollCount++;
        // ~30dk üst sınır (3s * 600) - sunucu tarafında worker çökse bile
        // sekme sonsuza dek ağ trafiği üretmesin (çok nadir bir durum,
        // normalde her batch er ya da geç 'ready_for_review'/'failed'/
        // 'cancelled' olur).
        if (this._qbListPollCount < 600) {
          this._qbListPollTimer = setTimeout(() => this.loadQuestionBankBatches(), 3000);
        }
      } else {
        this._qbListPollCount = 0;
      }
    } catch (err) {
      if (listEl) listEl.innerHTML = `<p style="color:var(--danger)">Set listesi yüklenemedi: ${err.message}</p>`;
    }
  },

  _qbRenderBatchRow(b) {
    const bookletLabel = `<span class="text-muted" style="font-weight:400;font-size:12px">— Kitapçık ${b.booklet_code || 'A'}</span>`;
    if (b.status === 'queued') {
      // Basit DB-tabanli kuyruk (bkz. proje notu): eskiden bu durum hic
      // yoktu, ikinci bir yukleme 240s sonra duz bir hataya dusuyordu.
      const ahead = b.queue_position || 0;
      const aheadText = ahead > 0 ? `önünüzde ${ahead} iş var` : 'sırada, az sonra başlayacak';
      return `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;padding:10px 0;border-bottom:1px solid var(--bg-glass-border)">
          <div>
            <div style="font-weight:700">${b.source_filename} ${bookletLabel}</div>
            <div class="text-muted" style="font-size:12.5px">🕒 Kuyrukta — ${aheadText} • ${UI.formatDate(b.created_at)}</div>
          </div>
          <button class="btn btn-danger btn-sm" onclick="App._qbCancelUpload(${b.id})">✖ İptal Et</button>
        </div>`;
    }
    if (b.status === 'processing') {
      const total = b.page_count;
      const done = b.pages_processed || 0;
      const pct = total ? Math.min(100, Math.round((done / total) * 100)) : 0;
      const progressText = total ? `Sayfa ${done} / ${total} işlendi` : 'Başlıyor...';
      const cancelling = !!b.cancel_requested;
      return `
        <div style="padding:10px 0;border-bottom:1px solid var(--bg-glass-border)">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:12px">
            <div style="flex:1;min-width:0">
              <div style="font-weight:700">${b.source_filename} ${bookletLabel}</div>
              <div class="text-muted" style="font-size:12.5px">
                ${cancelling ? '✖ İptal ediliyor...' : '⏳ ' + progressText} • ${UI.formatDate(b.created_at)}
              </div>
              <div style="background:rgba(255,255,255,0.08);border-radius:4px;height:6px;margin-top:6px;overflow:hidden">
                <div style="background:var(${cancelling ? '--warning' : '--accent-primary'});height:100%;width:${pct}%;transition:width .3s"></div>
              </div>
            </div>
            <button class="btn btn-danger btn-sm" ${cancelling ? 'disabled' : ''} onclick="App._qbCancelUpload(${b.id})">✖ İptal Et</button>
          </div>
        </div>`;
    }
    if (b.status === 'failed') {
      return `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;padding:10px 0;border-bottom:1px solid var(--bg-glass-border)">
          <div>
            <div style="font-weight:700">${b.source_filename} ${bookletLabel}</div>
            <div style="font-size:12.5px;color:var(--danger)">❌ ${b.error_message || 'Yükleme başarısız'} • ${UI.formatDate(b.created_at)}</div>
          </div>
          <button class="btn btn-danger btn-sm" onclick="App.deleteQuestionBankBatch(${b.id}, 0, 0)" title="Bu seti sil">🗑️</button>
        </div>`;
    }
    if (b.status === 'cancelled') {
      return `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;padding:10px 0;border-bottom:1px solid var(--bg-glass-border)">
          <div>
            <div style="font-weight:700">${b.source_filename} ${bookletLabel}</div>
            <div class="text-muted" style="font-size:12.5px">✖ İptal edildi • ${UI.formatDate(b.created_at)}</div>
          </div>
          <button class="btn btn-danger btn-sm" onclick="App.deleteQuestionBankBatch(${b.id}, 0, 0)" title="Bu seti sil">🗑️</button>
        </div>`;
    }
    return `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;padding:10px 0;border-bottom:1px solid var(--bg-glass-border)">
          <div>
            <div style="font-weight:700">${b.source_filename} ${bookletLabel}</div>
            <div class="text-muted" style="font-size:12.5px">
              ${b.question_count} soru • ${UI.formatDate(b.created_at)}
              ${b.pending_count > 0 ? ` • <span style="color:var(--warning)">${b.pending_count} onay bekliyor</span>` : ' • tümü incelendi'}
            </div>
          </div>
          <div style="display:flex;gap:8px;align-items:center">
            <label class="btn btn-ghost btn-sm" style="cursor:pointer;margin-bottom:0" title="Kitapçık eşleme CSV veya JSON dosyası yükle">
              📎 Eşle (CSV/JSON)
              <input type="file" accept=".csv,.json" style="display:none" onchange="App.importBookletMap(${b.id}, this.files[0]); this.value='';">
            </label>
            <button class="btn btn-secondary btn-sm" onclick="App._qbShowBatchGrid(${b.id})">🔍 İncele</button>
            <button class="btn btn-danger btn-sm" onclick="App.deleteQuestionBankBatch(${b.id}, ${b.question_count}, ${b.approved_count || 0})" title="Bu seti sil">🗑️</button>
          </div>
        </div>`;
  },

  async deleteQuestionBankBatch(batchId, questionCount, approvedCount) {
    const message = approvedCount > 0
      ? `Bu sette ${questionCount} soru var, ${approvedCount} tanesi zaten ONAYLANMIŞ ve havuzda kullanılıyor olabilir. Seti ve TÜM sorularını (onaylananlar dahil) kalıcı olarak silmek istediğinize emin misiniz?`
      : `Bu seti ve içindeki ${questionCount} soruyu kalıcı olarak silmek istediğinize emin misiniz?`;
    const ok = await UI.confirm(message, '🗑️ Seti Sil');
    if (!ok) return;
    try {
      const res = await fetch(`/api/admin/question-bank/batches/${batchId}`, { method: 'DELETE' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Silinemedi.');
      UI.toast('Set silindi.', 'success');
      this.loadQuestionBankBatches();
    } catch (err) {
      UI.toast(err.message, 'danger');
    }
  },

  async importBookletMap(batchId, file) {
    if (!file) return;
    const formData = new FormData();
    formData.append('file', file);
    try {
      const res = await fetch(`/api/admin/question-bank/batches/${batchId}/import-booklet-map`, {
        method: 'POST', body: formData,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Eşleme yüklenemedi.');
      UI.toast(`Eşlendi: ${data.mapped}, atlandı: ${data.skipped}`, 'success');
    } catch (err) {
      UI.toast(err.message, 'danger');
    }
  },

  async uploadQuestionBankPdf(file) {
    const statusEl = document.getElementById('qb-status');
    const resultsEl = document.getElementById('qb-results');

    // İstek artık HEMEN döner (batch 'processing' ya da meşgulse 'queued'
    // durumunda oluşturulup gerçek OCR - hemen ya da sırası gelince - arka
    // planda başlar) - bu kısa süreli kilit sadece aynı dosyanın çift
    // tıklama/çift drop ile iki kez POST edilmesini önler, eşzamanlılık
    // sınırını (aynı anda en fazla 2 "processing"+"queued" batch) zaten
    // sunucu (429) uyguluyor.
    if (this._qbUploadInProgress) return;
    resultsEl.innerHTML = '';

    if (!file || !file.name.toLowerCase().endsWith('.pdf')) {
      statusEl.innerHTML = `<p style="color:var(--danger)">Lütfen bir PDF dosyası seçin.</p>`;
      return;
    }
    const subjectCode = document.getElementById('qb-subject-select').value;
    const bookletCode = document.getElementById('qb-booklet-select').value;
    const gradeLevelId = document.getElementById('qb-grade-select')?.value || '';
    this._qbUploadInProgress = true;
    statusEl.innerHTML = `<p class="text-muted">⏳ Yükleniyor...</p>`;

    const formData = new FormData();
    formData.append('file', file);
    formData.append('subject_code', subjectCode);
    formData.append('booklet_code', bookletCode);
    if (gradeLevelId) formData.append('grade_level_id', gradeLevelId);

    try {
      const res = await fetch('/api/admin/question-bank/upload', { method: 'POST', body: formData });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Yükleme başlatılamadı.');
      this._qbJustUploadedBatchId = data.batchId;
      statusEl.innerHTML = `<p class="text-muted">⏳ İşleme alındı - ilerlemeyi aşağıdaki "Yüklenen Setler" listesinden takip edebilirsiniz.</p>`;
      this.loadQuestionBankBatches(); // hemen listeye ekle, otomatik yenileme başlasın
    } catch (err) {
      statusEl.innerHTML = `<p style="color:var(--danger)">❌ ${err.message}</p>`;
    } finally {
      this._qbUploadInProgress = false;
    }
  },

  async _qbCancelUpload(batchId) {
    try {
      const res = await fetch(`/api/admin/question-bank/batches/${batchId}/cancel`, { method: 'POST' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'İptal edilemedi.');
      // Sunucu ANINDA durmaz - bir sonraki sayfa kontrol noktasında
      // kendini durdurur (bkz. server.py). Liste bunu birkaç saniye
      // içinde "✖ İptal ediliyor..." / sonra "✖ İptal edildi" olarak
      // gösterecek, zaten otomatik yenileniyor.
      this.loadQuestionBankBatches();
    } catch (err) {
      UI.toast('İptal edilemedi: ' + err.message, 'danger');
    }
  },

  // ==== Toplu İnceleme Izgarası (bir sette birden çok soruyu tek tek
  // modalı açmadan seçip onaylama/hariç tutma) ====
  _qbGridState: null,

  async _qbShowBatchGrid(batchId) {
    try {
      const res = await fetch(`/api/admin/question-bank/batches/${batchId}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Set yüklenemedi.');
      if (!data.questions.length) {
        UI.toast('Bu sette soru bulunamadı.', 'warning');
        return;
      }
      const prevSelected = (this._qbGridState && this._qbGridState.batchId === batchId) ? this._qbGridState.selected : new Set();
      this._qbGridState = { batchId, questions: data.questions, selected: prevSelected };
      this._qbMountGrid();
    } catch (err) {
      UI.toast('İnceleme açılamadı: ' + err.message, 'danger');
    }
  },

  _qbMountGrid() {
    const s = this._qbGridState;
    if (!s) return;
    let overlay = document.getElementById('qb-grid-overlay');
    if (!overlay) {
      overlay = document.createElement('div');
      overlay.id = 'qb-grid-overlay';
      overlay.className = 'modal-overlay active';
      overlay.addEventListener('mousedown', (e) => {
        if (e.target === overlay) this._qbCloseGrid();
      });
      document.body.appendChild(overlay);
      document.body.style.overflow = 'hidden';
    }
    const statusLabels = {
      pending_review: ['⏳ Onay Bekliyor', 'var(--warning)'],
      reviewed: ['👁️ İncelendi', 'var(--text-muted)'],
      approved: ['✅ Onaylandı', 'var(--success)'],
      excluded: ['🚫 Hariç Tutuldu', 'var(--danger)'],
      published: ['📤 Yayınlandı', 'var(--success)'],
      archived: ['🗄️ Arşivlendi', 'var(--text-muted)'],
    };
    overlay.innerHTML = `
      <div class="modal modal-lg" style="max-width:1180px">
        <div class="modal-header">
          <h2>Soru Seti — Toplu İnceleme</h2>
          <button class="modal-close" onclick="App._qbCloseGrid()">✕</button>
        </div>
        <div class="modal-body">
          <div style="display:flex;gap:8px;margin-bottom:12px;flex-wrap:wrap;align-items:center">
            <button class="btn btn-secondary btn-sm" onclick="App._qbGridSelectAll()">Tümünü Seç</button>
            <button class="btn btn-ghost btn-sm" onclick="App._qbGridSelectNone()">Seçimi Temizle</button>
            <span class="text-muted" style="font-size:12.5px">${s.selected.size} seçili</span>
            <span style="flex:1"></span>
            <button class="btn btn-secondary btn-sm" onclick="App._qbGridShowBulkTag()">🏷️ Toplu Etiketle</button>
            <button class="btn btn-primary btn-sm" onclick="App._qbGridBulk('approved')">✅ Seçilenleri Onayla</button>
            <button class="btn btn-danger btn-sm" onclick="App._qbGridBulk('excluded')">🚫 Seçilenleri Hariç Tut</button>
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;max-height:60vh;overflow:auto">
            ${s.questions.map((q, i) => {
              const [label, color] = statusLabels[q.status] || statusLabels.pending_review;
              return `
              <div class="card qb-thumb" style="padding:8px;text-align:center;margin-top:0;position:relative">
                <input type="checkbox" ${s.selected.has(q.id) ? 'checked' : ''}
                  onclick="event.stopPropagation();App._qbGridToggle(${q.id})"
                  style="position:absolute;top:10px;left:10px;width:18px;height:18px;z-index:2">
                <div style="width:100%;height:140px;border-radius:8px;border:1px solid var(--bg-glass-border);background:rgba(255,255,255,0.03);display:flex;align-items:center;justify-content:center;overflow:hidden;cursor:pointer"
                  onclick="App._qbCloseGrid();App.openBatchReview(${s.batchId}, ${i})">
                  <img src="${q.imageUrl}" alt="Soru ${q.question_number ?? ''}" loading="lazy" style="max-width:100%;max-height:100%;object-fit:contain">
                </div>
                <div style="margin-top:6px;font-weight:700;font-size:13px">Soru ${q.question_number ?? ''}</div>
                <div style="font-size:11px;color:${color}">${label}</div>
              </div>`;
            }).join('')}
          </div>
        </div>
      </div>`;
  },

  _qbGridToggle(id) {
    const s = this._qbGridState;
    if (!s) return;
    if (s.selected.has(id)) s.selected.delete(id); else s.selected.add(id);
    this._qbMountGrid();
  },

  _qbGridSelectAll() {
    const s = this._qbGridState;
    if (!s) return;
    s.questions.forEach(q => s.selected.add(q.id));
    this._qbMountGrid();
  },

  _qbGridSelectNone() {
    const s = this._qbGridState;
    if (!s) return;
    s.selected.clear();
    this._qbMountGrid();
  },

  async _qbGridBulk(status) {
    const s = this._qbGridState;
    if (!s || !s.selected.size) { UI.toast('Önce soru seçin.', 'warning'); return; }
    let rejectionReason = null;
    if (status === 'excluded') {
      rejectionReason = await this._qbTextPromptModal('Reddetme Gerekçesi', 'Zorunlu');
      if (!rejectionReason) { UI.toast('Gerekçe girilmeden reddedilemez.', 'warning'); return; }
    }
    try {
      const res = await fetch('/api/admin/question-bank/questions/bulk-update', {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ questionIds: Array.from(s.selected), status, rejectionReason }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Güncellenemedi.');
      // Dört göz prensibi (bkz. server.py _check_four_eyes): kendi girdiğiniz
      // sorular toplu işlemden sessizce atlanır, burada admin'e bildirilir.
      const skipMsg = data.skippedOwn ? ` (${data.skippedOwn} soru kendi sorunuz olduğu için atlandı)` : '';
      UI.toast(`${data.updated} soru güncellendi.${skipMsg}`, 'success');
      s.selected.clear();
      await this._qbShowBatchGrid(s.batchId);
      this.loadQuestionBankBatches();
    } catch (err) {
      UI.toast(err.message, 'danger');
    }
  },

  // ---- Toplu Etiketleme (P0 madde 1, soru-havuzu-etiketleme-prompt.md) ----
  // Bir batch'teki sorular cogunlukla ayni ders+sinif+genelde ayni unite -
  // tek tek her soruda konu/sinif/zorluk secmek yerine secili sorulara TEK
  // seferde uygulanabilir. onlyIfEmpty checkbox'i (varsayilan isaretli)
  // zaten doldurulmus alanlarin uzerine SESSIZCE yazilmasini engeller -
  // bkz. api_question_bank_bulk_tag'deki ayni ilke.
  async _qbGridShowBulkTag() {
    const s = this._qbGridState;
    if (!s || !s.selected.size) { UI.toast('Önce soru seçin.', 'warning'); return; }
    const subjectId = s.questions[0]?.subject_id;
    const [topicsRes, gradesRes] = await Promise.all([
      fetch(`/api/admin/question-bank/topics?subject_id=${subjectId}`),
      fetch('/api/admin/question-bank/grade-levels'),
    ]);
    const topics = (await topicsRes.json()).topics || [];
    const gradeLevels = (await gradesRes.json()).gradeLevels || [];

    const overlay = document.createElement('div');
    overlay.id = 'qb-bulktag-overlay';
    overlay.className = 'modal-overlay active';
    overlay.style.zIndex = '1100';
    overlay.addEventListener('mousedown', (e) => { if (e.target === overlay) overlay.remove(); });
    overlay.innerHTML = `
      <div class="modal" style="max-width:420px">
        <div class="modal-header">
          <h2>🏷️ Toplu Etiketle <span class="text-muted" style="font-weight:400;font-size:13px">(${s.selected.size} soru)</span></h2>
          <button class="modal-close" onclick="document.getElementById('qb-bulktag-overlay').remove()">✕</button>
        </div>
        <div class="modal-body">
          <div class="form-group">
            <label class="form-label">Konu <span class="text-muted" style="font-weight:400">(boş bırakılırsa değiştirilmez)</span></label>
            <select class="form-select" id="qb-bulktag-topic">
              <option value="">— Değiştirme —</option>
              ${topics.map(t => `<option value="${t.id}">${t.name}</option>`).join('')}
            </select>
          </div>
          <div class="form-group">
            <label class="form-label">Sınıf Seviyesi</label>
            <select class="form-select" id="qb-bulktag-grade">
              <option value="">— Değiştirme —</option>
              ${gradeLevels.map(g => `<option value="${g.id}">${g.name}. Sınıf</option>`).join('')}
            </select>
          </div>
          <div class="form-group">
            <label class="form-label">Zorluk</label>
            <select class="form-select" id="qb-bulktag-difficulty">
              <option value="">— Değiştirme —</option>
              <option value="1">1 - Çok Kolay</option>
              <option value="2">2 - Kolay</option>
              <option value="3">3 - Orta</option>
              <option value="4">4 - Zor</option>
              <option value="5">5 - Çok Zor</option>
            </select>
          </div>
          <label style="display:flex;gap:8px;align-items:center;margin-top:8px;cursor:pointer">
            <input type="checkbox" id="qb-bulktag-only-empty" checked>
            <span style="font-size:13px">Sadece bu alanı BOŞ olan sorulara uygula (zaten girilmiş değerlerin üzerine yazma)</span>
          </label>
        </div>
        <div class="modal-footer">
          <button class="btn btn-ghost" onclick="document.getElementById('qb-bulktag-overlay').remove()">İptal</button>
          <button class="btn btn-primary" onclick="App._qbGridApplyBulkTag()">Uygula</button>
        </div>
      </div>`;
    document.body.appendChild(overlay);
  },

  async _qbGridApplyBulkTag() {
    const s = this._qbGridState;
    if (!s) return;
    const topicId = document.getElementById('qb-bulktag-topic').value;
    const gradeLevelId = document.getElementById('qb-bulktag-grade').value;
    const difficultyLevel = document.getElementById('qb-bulktag-difficulty').value;
    const onlyIfEmpty = document.getElementById('qb-bulktag-only-empty').checked;
    if (!topicId && !gradeLevelId && !difficultyLevel) {
      UI.toast('En az bir alan seçin.', 'warning');
      return;
    }
    // "Hepsinin üzerine yaz" bilerek seçildiğinde ekstra bir onay iste -
    // geri alınamaz bir toplu değişiklik, tek tıkla kazara tetiklenmesin.
    if (!onlyIfEmpty) {
      const ok = await UI.confirm(
        `Bu, seçili ${s.selected.size} sorunun ilgili alanlarını, ZATEN GİRİLMİŞ olsalar bile üzerine yazacak. Emin misiniz?`,
        '⚠️ Üzerine Yaz'
      );
      if (!ok) return;
    }
    const body = { questionIds: Array.from(s.selected), onlyIfEmpty };
    if (topicId) body.topicId = parseInt(topicId);
    if (gradeLevelId) body.gradeLevelId = parseInt(gradeLevelId);
    if (difficultyLevel) body.difficultyLevel = parseInt(difficultyLevel);
    try {
      const res = await fetch('/api/admin/question-bank/questions/bulk-tag', {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Uygulanamadı.');
      const skipMsg = data.skippedFilled ? ` (${data.skippedFilled} soru hiçbir alanı uygun olmadığı için atlandı)` : '';
      UI.toast(`${data.updated} soru güncellendi.${skipMsg}`, 'success');
      document.getElementById('qb-bulktag-overlay')?.remove();
      await this._qbShowBatchGrid(s.batchId);
    } catch (err) {
      UI.toast(err.message, 'danger');
    }
  },

  _qbCloseGrid() {
    const overlay = document.getElementById('qb-grid-overlay');
    if (overlay) overlay.remove();
    document.body.style.overflow = '';
    this._qbGridState = null;
  },

  // ==== Soru İnceleme Modalı ====
  // Tek bir global _qbState nesnesinde tutulur (aynı anda tek inceleme
  // oturumu olur) - modal HTML'i her açılışta document.body'e eklenir,
  // kapatılınca kaldırılır (bkz. UI.confirm ile aynı yaklaşım).
  _qbState: null,

  async openBatchReview(batchId, startIndex = 0) {
    try {
      const res = await fetch(`/api/admin/question-bank/batches/${batchId}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Set yüklenemedi.');
      if (!data.questions.length) {
        UI.toast('Bu sette soru bulunamadı.', 'warning');
        return;
      }
      this._qbState = {
        batchId, questions: data.questions, index: Math.min(startIndex, data.questions.length - 1),
        contextUrl: null, pageWidthPt: 0, pageHeightPt: 0, cropRect: null, cropDrag: null,
        topicsCache: {}, outcomesCache: {}, bookletRows: [],
        curriculumTreeCache: {}, curriculumTree: [], curriculumTagsState: {},
        gradeLevelsCache: null,
      };
      this._qbMount();
      await this._qbShowCurrent();
    } catch (err) {
      UI.toast('İnceleme açılamadı: ' + err.message, 'danger');
    }
  },

  _qbMount() {
    if (document.getElementById('qb-review-overlay')) return;
    const overlay = document.createElement('div');
    overlay.id = 'qb-review-overlay';
    overlay.className = 'modal-overlay active';
    overlay.innerHTML = `
      <div class="modal modal-lg" style="max-width:1180px">
        <div class="modal-header">
          <h2 id="qbr-title">Soru İnceleme</h2>
          <button class="modal-close" onclick="App._qbClose()">✕</button>
        </div>
        <div class="modal-body">
          <div style="display:grid;grid-template-columns:minmax(0,1.3fr) minmax(280px,1fr);gap:20px">
            <div>
              <div id="qbr-image-wrap" style="position:relative;width:100%;background:#000;border-radius:10px;overflow:hidden;user-select:none">
                <img id="qbr-page-img" style="display:block;width:100%;height:auto" draggable="false">
                <div id="qbr-crop-box" style="position:absolute;border:2px solid #14b8a6;background:rgba(20,184,166,0.15);cursor:move">
                  <div class="qbr-handle" data-mode="nw" style="position:absolute;left:-6px;top:-6px;width:14px;height:14px;background:#14b8a6;border-radius:3px;cursor:nwse-resize"></div>
                  <div class="qbr-handle" data-mode="ne" style="position:absolute;right:-6px;top:-6px;width:14px;height:14px;background:#14b8a6;border-radius:3px;cursor:nesw-resize"></div>
                  <div class="qbr-handle" data-mode="sw" style="position:absolute;left:-6px;bottom:-6px;width:14px;height:14px;background:#14b8a6;border-radius:3px;cursor:nesw-resize"></div>
                  <div class="qbr-handle" data-mode="se" style="position:absolute;right:-6px;bottom:-6px;width:14px;height:14px;background:#14b8a6;border-radius:3px;cursor:nwse-resize"></div>
                </div>
              </div>
              <div style="display:flex;gap:10px;margin-top:10px;flex-wrap:wrap">
                <button class="btn btn-secondary btn-sm" onclick="App._qbResetCrop()">↺ Kırpmayı Sıfırla</button>
                <button class="btn btn-primary btn-sm" onclick="App._qbSaveCrop()">✂️ Kırpmayı Kaydet</button>
                <span class="text-muted" style="font-size:12px;align-self:center">Köşelerden sürükleyip yeniden boyutlandırın, içinden sürükleyip taşıyın.</span>
              </div>
            </div>
            <div>
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
                <span id="qbr-counter" class="text-muted" style="font-size:13px"></span>
                <span id="qbr-status-badge"></span>
              </div>
              <div class="form-group">
                <label class="form-label">Konu</label>
                <div style="display:flex;gap:6px">
                  <select class="form-select" id="qbr-topic-select" style="flex:1"></select>
                  <button class="btn btn-secondary btn-sm" onclick="App._qbAddTopic()" title="Yeni konu ekle">➕</button>
                </div>
              </div>
              <div class="form-group">
                <label class="form-label">Kazanım</label>
                <div style="display:flex;gap:6px">
                  <select class="form-select" id="qbr-outcome-select" style="flex:1"></select>
                  <button class="btn btn-secondary btn-sm" onclick="App._qbAddOutcome()" title="Yeni kazanım ekle">➕</button>
                </div>
              </div>
              <div class="form-group">
                <label class="form-label">Sınıf Seviyesi</label>
                <select class="form-select" id="qbr-grade-select"><option value="">— Seçilmedi —</option></select>
              </div>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">
                <div class="form-group">
                  <label class="form-label">Zorluk</label>
                  <select class="form-select" id="qbr-difficulty-select">
                    <option value="">—</option>
                    <option value="1">1 - Çok Kolay</option>
                    <option value="2">2 - Kolay</option>
                    <option value="3">3 - Orta</option>
                    <option value="4">4 - Zor</option>
                    <option value="5">5 - Çok Zor</option>
                  </select>
                </div>
                <div class="form-group">
                  <label class="form-label">Doğru Cevap</label>
                  <select class="form-select" id="qbr-answer-select">
                    ${['', 'A', 'B', 'C', 'D', 'E'].map(a => `<option value="${a}">${a || '—'}</option>`).join('')}
                  </select>
                </div>
              </div>
              <div class="form-group">
                <label class="form-label">Soru Tipi</label>
                <select class="form-select" id="qbr-type-select">
                  <option value="">—</option>
                  <option value="multiple_choice">Çoktan Seçmeli</option>
                  <option value="true_false">Doğru / Yanlış</option>
                  <option value="open_ended">Açık Uçlu</option>
                </select>
              </div>
              <div class="form-group">
                <label class="form-label">Açıklama / Çözüm (opsiyonel)</label>
                <textarea class="form-control" id="qbr-explanation" rows="3"></textarea>
              </div>
              <div class="form-group" style="border-top:1px solid var(--bg-glass-border);padding-top:12px">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
                  <label class="form-label" style="margin:0">🤖 AI Sınıflandırma</label>
                  <button class="btn btn-secondary btn-sm" id="qbr-ai-classify-btn" onclick="App._qbAiClassify()">Bu Soruyu AI ile Sınıflandır</button>
                </div>
                <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">
                  <div class="form-group" style="margin-bottom:0">
                    <label class="form-label">Zorluk</label>
                    <select class="form-select" id="qbr-ai-difficulty-select">
                      <option value="">—</option>
                      <option value="kolay">Kolay</option>
                      <option value="orta">Orta</option>
                      <option value="zor">Zor</option>
                    </select>
                    <span id="qbr-conf-zorluk" class="text-muted" style="font-size:11px"></span>
                  </div>
                  <div class="form-group" style="margin-bottom:0">
                    <label class="form-label">Soru Kalıbı</label>
                    <select class="form-select" id="qbr-pattern-select">
                      <option value="">—</option>
                      <option value="islem_sorusu">İşlem Sorusu</option>
                      <option value="problem_sorusu">Problem Sorusu</option>
                      <option value="yorum_sorusu">Yorum Sorusu</option>
                      <option value="yeni_nesil_soru">Yeni Nesil Soru</option>
                    </select>
                  </div>
                </div>
                <div class="form-group" style="margin-bottom:0;margin-top:10px">
                  <label class="form-label">Etiketler <span class="text-muted" style="font-weight:400">(virgülle ayırın, örn. #çok_adımlı, #negatif)</span></label>
                  <input type="text" class="form-control" id="qbr-tags-input" placeholder="#etiket1, #etiket2">
                </div>
                <div id="qbr-ai-taxonomy-hint" class="text-muted mt-1" style="font-size:12px"></div>
              </div>
              <div class="form-group" style="border-top:1px solid var(--bg-glass-border);padding-top:12px">
                <label class="form-label">🧭 MEB Kazanımları <span class="text-muted" style="font-weight:400">(ağırlıklar toplamı 1.00 olmalı, bir tanesi birincil)</span></label>
                <div style="display:flex;gap:6px;margin-bottom:6px">
                  <select class="form-select" id="qbr-curr-tema-select" style="flex:1"></select>
                  <select class="form-select" id="qbr-curr-konu-select" style="flex:1"></select>
                </div>
                <div id="qbr-curr-kazanim-list" style="display:flex;flex-direction:column;gap:4px;max-height:140px;overflow-y:auto;margin-bottom:8px;border:1px solid var(--bg-glass-border);border-radius:6px;padding:6px"></div>
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
                  <span class="text-muted" style="font-size:12px">Etiketli kazanımlar:</span>
                  <button class="btn btn-ghost btn-sm" onclick="App._qbAutoBalanceCurriculumWeights()">⚖️ Otomatik Dengele</button>
                </div>
                <div id="qbr-curr-tagged-rows" style="display:flex;flex-direction:column;gap:6px;margin-bottom:8px"></div>
                <div style="display:flex;gap:6px;align-items:center">
                  <span id="qbr-curr-total" class="text-muted" style="font-size:12px"></span>
                  <button class="btn btn-secondary btn-sm" onclick="App._qbSaveCurriculumTags()">💾 Kazanımları Kaydet</button>
                </div>
              </div>
              <div class="form-group">
                <label class="form-label">Kitapçık Eşlemeleri <span class="text-muted" id="qbr-native-booklet" style="font-weight:400"></span></label>
                <div id="qbr-booklet-rows" style="display:flex;flex-direction:column;gap:6px;margin-bottom:8px"></div>
                <div style="display:flex;gap:6px">
                  <button class="btn btn-secondary btn-sm" onclick="App._qbAddBookletRow()">➕ Kitapçık ekle</button>
                  <button class="btn btn-secondary btn-sm" onclick="App._qbSaveBookletNumbers()">💾 Eşlemeleri Kaydet</button>
                </div>
              </div>
            </div>
          </div>
        </div>
        <div class="modal-footer" style="justify-content:space-between">
          <div style="display:flex;gap:8px;align-items:center">
            <button class="btn btn-ghost btn-sm" onclick="App._qbNav(-1)">⟵ Önceki</button>
            <button class="btn btn-ghost btn-sm" onclick="App._qbNav(1)">Sonraki ⟶</button>
            <span class="text-muted" style="font-size:11.5px">A: onayla, X: hariç tut</span>
          </div>
          <div style="display:flex;gap:8px">
            <button class="btn btn-secondary" onclick="App._qbSaveFields()">💾 Kaydet</button>
            <button class="btn btn-danger" id="qbr-reject-btn" onclick="App._qbSaveFields('excluded')">🚫 Hariç Tut</button>
            <button class="btn btn-primary" id="qbr-approve-btn" onclick="App._qbSaveFields('approved')">✅ Onayla</button>
            <button class="btn btn-secondary" onclick="App._qbSaveFields('published')" title="Sadece onaylanmış sorular yayınlanabilir - ödevlerde kullanılabilir hale gelir">📤 Yayınla</button>
            <button class="btn btn-ghost" onclick="App._qbSaveFields('archived')" title="Soru arşivlenir, silinmez">🗄️ Arşivle</button>
          </div>
        </div>
      </div>`;
    overlay.addEventListener('mousedown', (e) => {
      if (e.target === overlay) this._qbClose();
    });
    document.body.appendChild(overlay);
    document.body.style.overflow = 'hidden';
    this._qbKeyHandler = this._qbKeyHandler.bind(this);
    document.addEventListener('keydown', this._qbKeyHandler);
    this._qbRenderCropOverlay = this._qbRenderCropOverlay.bind(this);
    window.addEventListener('resize', this._qbRenderCropOverlay);

    const box = document.getElementById('qbr-crop-box');
    box.addEventListener('mousedown', (e) => {
      if (e.target.closest('.qbr-handle')) return;
      this._qbStartDrag(e, 'move');
    });
    box.querySelectorAll('.qbr-handle').forEach(h => {
      h.addEventListener('mousedown', (e) => this._qbStartDrag(e, h.dataset.mode));
    });
  },

  _qbClose() {
    const overlay = document.getElementById('qb-review-overlay');
    if (overlay) overlay.remove();
    document.body.style.overflow = '';
    document.removeEventListener('keydown', this._qbKeyHandler);
    window.removeEventListener('resize', this._qbRenderCropOverlay);
    if (this._qbState && this._qbState.contextUrl) URL.revokeObjectURL(this._qbState.contextUrl);
    this._qbState = null;
    this.loadQuestionBankBatches();
  },

  _qbKeyHandler(e) {
    if (!this._qbState) return;
    const tag = document.activeElement && document.activeElement.tagName;
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(tag)) return;
    if (e.key === 'Escape') this._qbClose();
    else if (e.key === 'ArrowLeft') this._qbNav(-1);
    else if (e.key === 'ArrowRight') this._qbNav(1);
    else if (e.key === 'a' || e.key === 'A') this._qbSaveFields('approved');
    else if (e.key === 'x' || e.key === 'X') this._qbSaveFields('excluded');
  },

  _qbNav(delta) {
    const s = this._qbState;
    if (!s) return;
    const next = s.index + delta;
    if (next < 0 || next >= s.questions.length) return;
    s.index = next;
    this._qbShowCurrent();
  },

  get _qbCurrentQuestion() {
    const s = this._qbState;
    return s ? s.questions[s.index] : null;
  },

  async _qbShowCurrent() {
    const s = this._qbState;
    const q = this._qbCurrentQuestion;
    if (!s || !q) return;

    document.getElementById('qbr-title').textContent = `Soru ${q.question_number ?? ''}`.trim() || 'Soru İnceleme';
    document.getElementById('qbr-counter').textContent = `${s.index + 1} / ${s.questions.length}`;
    const statusLabels = {
      pending_review: ['⏳ Onay Bekliyor', 'var(--warning)'],
      reviewed: ['👁️ İncelendi', 'var(--text-muted)'],
      approved: ['✅ Onaylandı', 'var(--success)'],
      excluded: ['🚫 Hariç Tutuldu', 'var(--danger)'],
      published: ['📤 Yayınlandı', 'var(--success)'],
      archived: ['🗄️ Arşivlendi', 'var(--text-muted)'],
    };
    const [label, color] = statusLabels[q.status] || statusLabels.pending_review;
    // admin-panel-soru-havuzu-2 bölüm 8 (dört göz): reddedilmişse gerekçe
    // burada görünür ("girene bildirim gider" - ayrı bir bildirim kanalı
    // yok, ama soruyu giren bunu her açtığında hemen görür).
    const reasonHtml = (q.status === 'excluded' && q.rejection_reason)
      ? `<div class="text-muted mt-1" style="font-size:12px">Gerekçe: ${q.rejection_reason}</div>` : '';
    const ownHtml = q.isOwn ? `<div style="color:var(--warning);font-size:11px;margin-top:2px">👤 Bu soruyu siz girdiniz - kendi sorunuzu onaylayamaz/reddedemezsiniz</div>` : '';
    document.getElementById('qbr-status-badge').innerHTML =
      `<span style="color:${color};font-weight:700;font-size:12.5px">${label}</span>${reasonHtml}${ownHtml}`;

    const approveBtn = document.getElementById('qbr-approve-btn');
    const rejectBtn = document.getElementById('qbr-reject-btn');
    if (approveBtn) { approveBtn.disabled = !!q.isOwn; approveBtn.title = q.isOwn ? 'Kendi sorunuzu onaylayamazsınız - başka bir yetkili incelemeli.' : ''; }
    if (rejectBtn) { rejectBtn.disabled = !!q.isOwn; rejectBtn.title = q.isOwn ? 'Kendi sorunuzu reddedemezsiniz - başka bir yetkili incelemeli.' : ''; }

    await this._qbLoadGradeLevels();
    document.getElementById('qbr-grade-select').value = q.grade_level_id || '';
    document.getElementById('qbr-difficulty-select').value = q.difficulty_level || '';
    document.getElementById('qbr-answer-select').value = q.correct_answer || '';
    document.getElementById('qbr-type-select').value = q.question_type || '';
    document.getElementById('qbr-explanation').value = q.explanation || '';
    document.getElementById('qbr-ai-difficulty-select').value = q.difficulty || '';
    document.getElementById('qbr-pattern-select').value = q.question_pattern || '';
    document.getElementById('qbr-tags-input').value = q.tags || '';
    this._qbRenderAiHints(q);

    await this._qbLoadTopics(q.subject_id, q.topic_id);
    await this._qbLoadOutcomes(q.topic_id, q.learning_outcome_id);
    document.getElementById('qbr-topic-select').onchange = (e) => {
      this._qbLoadOutcomes(parseInt(e.target.value) || null, null);
    };

    s.cropRect = { x: q.crop_x, y: q.crop_y, width: q.crop_width, height: q.crop_height };
    await this._qbLoadContextImage(q.id);
    await this._qbLoadBookletNumbers(q.id);
    await this._qbLoadCurriculumForQuestion(q);
  },

  // admin-panel-soru-havuzu-1.md tasarım önerisi #2: tek genel skor yerine
  // alan bazlı güven - sadece <0.6 olan alanlar vurgulanır, admin her alanı
  // tek tek kontrol etmek zorunda kalmaz.
  _qbRenderAiHints(q) {
    const confEl = document.getElementById('qbr-conf-zorluk');
    const hintEl = document.getElementById('qbr-ai-taxonomy-hint');
    const conf = q.ai_confidence || {};
    if (confEl) {
      const c = conf.zorluk;
      confEl.textContent = (typeof c === 'number') ? `AI güveni: ${(c * 100).toFixed(0)}%${c < 0.6 ? ' ⚠️ düşük, kontrol edin' : ''}` : '';
      confEl.style.color = (typeof c === 'number' && c < 0.6) ? 'var(--danger)' : '';
    }
    if (hintEl) {
      const s = q.ai_suggested_json;
      if (!s) { hintEl.innerHTML = ''; return; }
      // NOT: "beceri" alanı burada AI sınıflandırıcının JSON çıktısındaki
      // tarihsel isim - gerçekte bir KAZANIM (learning_outcome) önerisidir,
      // question_skills tablosundaki gerçek "beceri" (Problem Çözme gibi
      // ders-kesişen yetenek) kavramıyla KARIŞTIRILMAMALI. API sözleşmesini
      // kırmamak için JSON alan adı "beceri" olarak bırakıldı, sadece
      // UI etiketi düzeltildi.
      //
      // topic_id/learning_outcome_id (q.topic_id/q.learning_outcome_id)
      // artık kullanılmıyor - gerçek etiketleme question_curriculum_tags
      // üzerinden çoklu/ağırlıklı (bkz. _qbLoadCurriculumForQuestion). Bu
      // yüzden "zaten etiketlenmiş mi" kontrolü o state'e (curriculumTagsState)
      // bakar, hep-null olan eski kolonlara değil.
      const currentTags = (this._qbState && this._qbState.curriculumTagsState) || {};
      const alreadyTagged = (name) => Object.values(currentTags).some(
        t => _qbNormalizeCurriculumName(t.name) === _qbNormalizeCurriculumName(name)
      );
      // data-* + &quot; kaçışı (JSON.stringify DEĞİL) - onclick="..." zaten
      // çift tırnakla sınırlı bir HTML attribute'u, JSON.stringify'ın
      // ÜRETTİĞİ çift tırnaklar bu attribute'u erken kapatıp geri kalan
      // metni HTML olarak sızdırıyordu (buton hiç görünmüyordu - gerçek
      // olayla doğrulandı). Aynı desen zaten _qbRenderCurriculumKazanimList'te
      // (data-name="...".replace(/"/g,'&quot;')) kullanılıyor, burada da
      // aynısı uygulandı.
      const esc = (t) => (t || '').replace(/"/g, '&quot;');
      const lines = [];
      if (s.unite) lines.push(`Ünite önerisi: <b>${s.unite}</b> <button class="btn btn-ghost btn-sm" style="padding:1px 8px" data-level="tema" data-suggestion="${esc(s.unite)}" onclick="App._qbUseAiCurriculumSuggestion(this.dataset.level, this.dataset.suggestion)">Kullan</button>`);
      if (s.konu && !alreadyTagged(s.konu)) {
        lines.push(`Konu önerisi: <b>${s.konu}</b> <button class="btn btn-ghost btn-sm" style="padding:1px 8px" data-level="konu" data-suggestion="${esc(s.konu)}" onclick="App._qbUseAiCurriculumSuggestion(this.dataset.level, this.dataset.suggestion)">Kullan</button>`);
      }
      if (s.beceri && !alreadyTagged(s.beceri)) {
        lines.push(`Kazanım önerisi: <b>${s.beceri}</b> <button class="btn btn-ghost btn-sm" style="padding:1px 8px" data-level="kazanim" data-suggestion="${esc(s.beceri)}" onclick="App._qbUseAiCurriculumSuggestion(this.dataset.level, this.dataset.suggestion)">Kullan</button>`);
      }
      hintEl.innerHTML = lines.length ? lines.map(l => `<div>💡 ${l}</div>`).join('') : '';
    }
  },

  // AI'nin önerdiği konu/kazanım METNİNİ, o soru için zaten yüklenmiş
  // müfredat ağacında (bkz. _qbLoadCurriculumForQuestion) arayıp eşleşeni
  // bulur - bulursa tema/konu select'lerini oraya götürür ve (kazanım
  // için) ilgili kutucuğu işaretler. Otomatik/sessiz YAZMA yok - admin
  // hâlâ "Kullan" butonuna tıklamalı (AI hiçbir zaman sessizce taksonomi
  // atamaz ilkesiyle tutarlı).
  _qbUseAiCurriculumSuggestion(level, suggestionText) {
    const s = this._qbState;
    if (!s) return;
    const target = _qbNormalizeCurriculumName(suggestionText);
    const tree = s.curriculumTree || [];
    if (level === 'tema') {
      const match = tree.find(tema => _qbNormalizeCurriculumName(tema.name) === target);
      if (match) {
        this._qbSelectCurriculumPath(match.id);
        return;
      }
      UI.toast('Müfredat ağacında eşleşen bir kayıt bulunamadı - elle seçebilirsiniz.', 'warning');
      return;
    }
    for (const tema of tree) {
      for (const konu of (tema.children || [])) {
        if (level === 'konu' && _qbNormalizeCurriculumName(konu.name) === target) {
          this._qbSelectCurriculumPath(tema.id, konu.id);
          return;
        }
        if (level === 'kazanim') {
          const match = (konu.children || []).find(k => _qbNormalizeCurriculumName(k.name) === target);
          if (match) {
            this._qbSelectCurriculumPath(tema.id, konu.id);
            // Select'ler değişince liste yeniden çizilir - kutucuğun
            // DOM'a gelmesini bir sonraki tick'e bırakıp öyle işaretliyoruz.
            setTimeout(() => {
              const checkbox = document.querySelector(`#qbr-curr-kazanim-list input[data-node-id="${match.id}"]`);
              if (checkbox && !checkbox.checked) { checkbox.checked = true; this._qbToggleCurriculumTag(checkbox); }
            }, 0);
            return;
          }
        }
      }
    }
    UI.toast('Müfredat ağacında eşleşen bir kayıt bulunamadı - elle seçebilirsiniz.', 'warning');
  },

  // konuId opsiyonel - sadece unite (tema) seviyesinde bir AI onerisi
  // "Kullan"landiginda (bkz. _qbUseAiCurriculumSuggestion, level==='tema')
  // henuz hangi konunun dogru oldugu bilinmiyor, sadece tema secilir ve
  // konu/kazanim listeleri normal varsayilanlariyla (ilk secenek/bos)
  // yeniden cizilir - admin devamini kendisi secer.
  _qbSelectCurriculumPath(temaId, konuId) {
    const temaSelect = document.getElementById('qbr-curr-tema-select');
    const konuSelect = document.getElementById('qbr-curr-konu-select');
    if (!temaSelect) return;
    temaSelect.value = String(temaId);
    this._qbRenderCurriculumKonuSelect();
    if (konuSelect && konuId != null) {
      konuSelect.value = String(konuId);
      this._qbRenderCurriculumKazanimList();
    }
  },

  async _qbAiClassify() {
    const q = this._qbCurrentQuestion;
    if (!q) return;
    const btn = document.getElementById('qbr-ai-classify-btn');
    const originalText = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Sınıflandırılıyor...';
    try {
      const res = await fetch(`/api/admin/question-bank/questions/${q.id}/ai-classify`, { method: 'POST' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'AI sınıflandırma başarısız.');
      // Sunucu sadece BOŞ alanları doldurur (mevcut admin girdisinin üzerine
      // yazmaz) - bu yüzden güncel soruyu yeniden çekip formu tazelemek
      // gerekiyor, sadece response'daki öneriyi körü körüne yazmak yerine.
      const batchRes = await fetch(`/api/admin/question-bank/batches/${this._qbState.batchId}`);
      const batchData = await batchRes.json();
      const updated = (batchData.questions || []).find(item => item.id === q.id);
      if (updated) {
        this._qbState.questions[this._qbState.index] = updated;
        await this._qbShowCurrent();
      }
      UI.toast('AI sınıflandırma tamamlandı - düşük güvenli alanları kontrol edin.', 'success');
    } catch (err) {
      UI.toast(err.message, 'danger');
    } finally {
      btn.disabled = false;
      btn.textContent = originalText;
    }
  },

  // ---- Kitapçık Eşlemeleri (A kitapçığı 1.soru = B kitapçığı 5.soru gibi) ----
  async _qbLoadBookletNumbers(questionId) {
    const s = this._qbState;
    try {
      const res = await fetch(`/api/admin/question-bank/questions/${questionId}/booklet-numbers`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Kitapçık eşlemeleri yüklenemedi.');
      s.bookletRows = (data.numbers || []).map(n => ({ code: n.bookletCode, number: n.questionNumber }));
      const nativeEl = document.getElementById('qbr-native-booklet');
      if (nativeEl) {
        nativeEl.textContent = data.nativeBookletCode
          ? `(bu set: kitapçık ${data.nativeBookletCode}, soru ${data.nativeQuestionNumber ?? '?'})`
          : '';
      }
    } catch (err) {
      s.bookletRows = [];
      UI.toast(err.message, 'danger');
    }
    this._qbRenderBookletRows();
  },

  _qbRenderBookletRows() {
    const s = this._qbState;
    const wrap = document.getElementById('qbr-booklet-rows');
    if (!s || !wrap) return;
    if (!s.bookletRows.length) {
      wrap.innerHTML = `<span class="text-muted" style="font-size:12px">Henüz başka kitapçık eşlemesi yok.</span>`;
      return;
    }
    wrap.innerHTML = s.bookletRows.map((r, i) => `
      <div style="display:flex;gap:6px;align-items:center">
        <input class="form-control" style="width:60px;text-transform:uppercase" maxlength="1" value="${r.code}"
          onchange="App._qbUpdateBookletRow(${i}, 'code', this.value)" placeholder="B">
        <input class="form-control" type="number" style="width:90px" value="${r.number}"
          onchange="App._qbUpdateBookletRow(${i}, 'number', this.value)" placeholder="Soru no">
        <button class="btn btn-ghost btn-sm" onclick="App._qbRemoveBookletRow(${i})" title="Kaldır">🗑️</button>
      </div>`).join('');
  },

  _qbAddBookletRow() {
    const s = this._qbState;
    if (!s) return;
    s.bookletRows.push({ code: '', number: '' });
    this._qbRenderBookletRows();
  },

  _qbUpdateBookletRow(index, field, value) {
    const s = this._qbState;
    if (!s || !s.bookletRows[index]) return;
    s.bookletRows[index][field] = field === 'code' ? value.trim().toUpperCase().slice(0, 1) : value;
  },

  _qbRemoveBookletRow(index) {
    const s = this._qbState;
    if (!s) return;
    s.bookletRows.splice(index, 1);
    this._qbRenderBookletRows();
  },

  // ---- MEB Kazanımları (curriculum_nodes / question_curriculum_tags) ----
  async _qbLoadCurriculumForQuestion(q) {
    const s = this._qbState;
    if (!s) return;
    const gradeLevel = (q.grade_level ?? '').toString();
    const cacheKey = `${q.subject_id}_${gradeLevel}`;
    if (!(cacheKey in s.curriculumTreeCache)) {
      const res = await fetch(`/api/admin/question-bank/curriculum?subject_id=${q.subject_id}&grade_level=${encodeURIComponent(gradeLevel)}`);
      const data = await res.json();
      s.curriculumTreeCache[cacheKey] = res.ok ? (data.curriculum || []) : [];
    }
    s.curriculumTree = s.curriculumTreeCache[cacheKey];

    const res = await fetch(`/api/admin/question-bank/questions/${q.id}/curriculum-tags`);
    const data = await res.json();
    s.curriculumTagsState = {};
    (res.ok ? data.tags || [] : []).forEach(t => {
      s.curriculumTagsState[t.curriculum_node_id] = { weight: t.weight, isPrimary: t.is_primary, code: t.code, name: t.name };
    });

    this._qbRenderCurriculumTemaSelect();
    this._qbRenderCurriculumTaggedRows();
  },

  _qbRenderCurriculumTemaSelect() {
    const s = this._qbState;
    const temaSelect = document.getElementById('qbr-curr-tema-select');
    if (!s || !temaSelect) return;
    const tree = s.curriculumTree || [];
    // Soru grade_level'siz geldiyse (bkz. api_question_bank_curriculum'daki
    // fallback) agac BIRDEN FAZLA sinif seviyesini birden iceriyor olabilir -
    // ayni isimli temalar (orn. "Sayilar ve Nicelikler" her sinifta var)
    // birbirinden ayirt edilemez hale gelmesin diye bu durumda sinif
    // etiketini de gosteriyoruz (tek sinif varsa gereksiz kalabalik olmasin
    // diye eklemiyoruz).
    const grades = new Set(tree.map(t => t.grade_level).filter(Boolean));
    const showGrade = grades.size > 1;
    temaSelect.innerHTML = tree.length
      ? tree.map(t => `<option value="${t.id}">${showGrade ? `${t.grade_level}. Sınıf — ` : ''}${t.name}</option>`).join('')
      : `<option value="">— Bu sınıf/ders için müfredat yok —</option>`;
    temaSelect.onchange = () => this._qbRenderCurriculumKonuSelect();
    this._qbRenderCurriculumKonuSelect();
  },

  _qbRenderCurriculumKonuSelect() {
    const s = this._qbState;
    const temaSelect = document.getElementById('qbr-curr-tema-select');
    const konuSelect = document.getElementById('qbr-curr-konu-select');
    if (!s || !temaSelect || !konuSelect) return;
    const tema = (s.curriculumTree || []).find(t => String(t.id) === temaSelect.value);
    const konular = tema ? (tema.children || []) : [];
    konuSelect.innerHTML = konular.length
      ? konular.map(k => `<option value="${k.id}">${k.name}</option>`).join('')
      : `<option value="">—</option>`;
    konuSelect.onchange = () => this._qbRenderCurriculumKazanimList();
    this._qbRenderCurriculumKazanimList();
  },

  _qbRenderCurriculumKazanimList() {
    const s = this._qbState;
    const temaSelect = document.getElementById('qbr-curr-tema-select');
    const konuSelect = document.getElementById('qbr-curr-konu-select');
    const wrap = document.getElementById('qbr-curr-kazanim-list');
    if (!s || !wrap) return;
    const tema = (s.curriculumTree || []).find(t => String(t.id) === temaSelect.value);
    const konu = tema ? (tema.children || []).find(k => String(k.id) === konuSelect.value) : null;
    const kazanimlar = konu ? (konu.children || []) : [];
    if (!kazanimlar.length) {
      wrap.innerHTML = `<span class="text-muted" style="font-size:12px">Bu konuda kazanım yok.</span>`;
      return;
    }
    wrap.innerHTML = kazanimlar.map(k => {
      const checked = k.id in s.curriculumTagsState;
      return `<label style="display:flex;align-items:flex-start;gap:6px;font-size:12.5px;cursor:pointer">
        <input type="checkbox" class="qbr-curr-check" data-node-id="${k.id}" data-code="${k.code}"
               data-name="${k.name.replace(/"/g, '&quot;')}" ${checked ? 'checked' : ''} onchange="App._qbToggleCurriculumTag(this)">
        <span>${k.name}</span>
      </label>`;
    }).join('');
  },

  _qbToggleCurriculumTag(checkbox) {
    const s = this._qbState;
    if (!s) return;
    const nodeId = parseInt(checkbox.dataset.nodeId);
    if (checkbox.checked) {
      const hasPrimary = Object.values(s.curriculumTagsState).some(t => t.isPrimary);
      s.curriculumTagsState[nodeId] = { weight: 0, isPrimary: !hasPrimary, code: checkbox.dataset.code, name: checkbox.dataset.name };
    } else {
      delete s.curriculumTagsState[nodeId];
      const remaining = Object.keys(s.curriculumTagsState);
      if (remaining.length && !Object.values(s.curriculumTagsState).some(t => t.isPrimary)) {
        s.curriculumTagsState[remaining[0]].isPrimary = true;
      }
    }
    this._qbAutoBalanceCurriculumWeights();
  },

  _qbAutoBalanceCurriculumWeights() {
    const s = this._qbState;
    if (!s) return;
    const ids = Object.keys(s.curriculumTagsState);
    if (ids.length) {
      const even = Math.floor((1 / ids.length) * 100) / 100;
      const remainder = Math.round((1 - even * (ids.length - 1)) * 100) / 100;
      ids.forEach((id, i) => {
        s.curriculumTagsState[id].weight = i === ids.length - 1 ? remainder : even;
      });
    }
    this._qbRenderCurriculumTaggedRows();
  },

  _qbRenderCurriculumTaggedRows() {
    const s = this._qbState;
    const wrap = document.getElementById('qbr-curr-tagged-rows');
    if (!s || !wrap) return;
    const entries = Object.entries(s.curriculumTagsState);
    wrap.innerHTML = entries.length
      ? entries.map(([id, t]) => `
        <div style="display:flex;gap:6px;align-items:center;font-size:12px">
          <input type="radio" name="qbr-curr-primary" ${t.isPrimary ? 'checked' : ''} onchange="App._qbSetCurriculumPrimary(${id})" title="Birincil kazanım">
          <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${t.name}">${t.code}</span>
          <input type="number" class="form-control qbr-curr-weight" data-node-id="${id}" style="width:70px" min="0.01" max="1" step="0.01"
                 value="${t.weight}" oninput="App._qbUpdateCurriculumWeight(${id}, this.value)">
          <button class="btn btn-ghost btn-sm" onclick="App._qbRemoveCurriculumTag(${id})" title="Kaldır">🗑️</button>
        </div>`).join('')
      : `<span class="text-muted" style="font-size:12px">Henüz kazanım etiketlenmedi.</span>`;
    this._qbUpdateCurriculumTotal();
  },

  _qbUpdateCurriculumTotal() {
    const s = this._qbState;
    const totalEl = document.getElementById('qbr-curr-total');
    if (!s || !totalEl) return;
    const total = Object.values(s.curriculumTagsState).reduce((sum, t) => sum + (parseFloat(t.weight) || 0), 0);
    totalEl.textContent = `Toplam: ${total.toFixed(2)}`;
    totalEl.style.color = Math.abs(total - 1) < 0.01 ? 'var(--success)' : (total === 0 ? '' : 'var(--danger)');
  },

  _qbSetCurriculumPrimary(nodeId) {
    const s = this._qbState;
    if (!s) return;
    Object.keys(s.curriculumTagsState).forEach(id => { s.curriculumTagsState[id].isPrimary = (id == nodeId); });
    this._qbRenderCurriculumTaggedRows();
  },

  _qbUpdateCurriculumWeight(nodeId, value) {
    const s = this._qbState;
    if (!s || !s.curriculumTagsState[nodeId]) return;
    s.curriculumTagsState[nodeId].weight = parseFloat(value) || 0;
    this._qbUpdateCurriculumTotal();
  },

  _qbRemoveCurriculumTag(nodeId) {
    const s = this._qbState;
    if (!s) return;
    delete s.curriculumTagsState[nodeId];
    const remaining = Object.keys(s.curriculumTagsState);
    if (remaining.length && !Object.values(s.curriculumTagsState).some(t => t.isPrimary)) {
      s.curriculumTagsState[remaining[0]].isPrimary = true;
    }
    this._qbRenderCurriculumKazanimList();
    this._qbRenderCurriculumTaggedRows();
  },

  async _qbSaveCurriculumTags() {
    const s = this._qbState;
    const q = this._qbCurrentQuestion;
    if (!s || !q) return;
    const tags = Object.entries(s.curriculumTagsState).map(([id, t]) => ({
      curriculumNodeId: parseInt(id), weight: parseFloat(t.weight) || 0, isPrimary: !!t.isPrimary,
    }));
    try {
      const res = await fetch(`/api/admin/question-bank/questions/${q.id}/curriculum-tags`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tags }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Kaydedilemedi.');
      UI.toast('Kazanımlar kaydedildi 💾', 'success');
    } catch (err) {
      UI.toast(err.message, 'danger');
    }
  },

  async _qbSaveBookletNumbers() {
    const s = this._qbState;
    const q = this._qbCurrentQuestion;
    if (!s || !q) return;
    const numbers = {};
    for (const r of s.bookletRows) {
      if (r.code && r.number !== '' && r.number != null) numbers[r.code] = parseInt(r.number);
    }
    try {
      const res = await fetch(`/api/admin/question-bank/questions/${q.id}/booklet-numbers`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ numbers }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Kaydedilemedi.');
      UI.toast('Kitapçık eşlemeleri kaydedildi.', 'success');
    } catch (err) {
      UI.toast(err.message, 'danger');
    }
  },

  async _qbLoadContextImage(questionId) {
    const s = this._qbState;
    const img = document.getElementById('qbr-page-img');
    if (s.contextUrl) URL.revokeObjectURL(s.contextUrl);
    img.style.opacity = '0.3';
    try {
      const res = await fetch(`/api/admin/question-bank/questions/${questionId}/context-image`);
      if (!res.ok) throw new Error((await res.json()).error || 'Sayfa görüntüsü yüklenemedi.');
      s.pageWidthPt = parseFloat(res.headers.get('X-Page-Width-Pt'));
      s.pageHeightPt = parseFloat(res.headers.get('X-Page-Height-Pt'));
      const blob = await res.blob();
      s.contextUrl = URL.createObjectURL(blob);
      img.onload = () => { img.style.opacity = '1'; this._qbRenderCropOverlay(); };
      img.src = s.contextUrl;
    } catch (err) {
      img.style.opacity = '1';
      UI.toast(err.message, 'danger');
    }
  },

  _qbRenderCropOverlay() {
    const s = this._qbState;
    const img = document.getElementById('qbr-page-img');
    const box = document.getElementById('qbr-crop-box');
    if (!s || !s.cropRect || !img.clientWidth || !s.pageWidthPt) return;
    const scale = img.clientWidth / s.pageWidthPt;
    box.style.left = (s.cropRect.x * scale) + 'px';
    box.style.top = (s.cropRect.y * scale) + 'px';
    box.style.width = (s.cropRect.width * scale) + 'px';
    box.style.height = (s.cropRect.height * scale) + 'px';
  },

  _qbStartDrag(e, mode) {
    e.preventDefault();
    const s = this._qbState;
    if (!s) return;
    s.cropDrag = { mode, startClientX: e.clientX, startClientY: e.clientY, startRect: { ...s.cropRect } };
    this._qbOnDrag = this._qbOnDrag.bind(this);
    this._qbEndDrag = this._qbEndDrag.bind(this);
    document.addEventListener('mousemove', this._qbOnDrag);
    document.addEventListener('mouseup', this._qbEndDrag);
  },

  _qbOnDrag(e) {
    const s = this._qbState;
    const drag = s && s.cropDrag;
    if (!drag) return;
    const img = document.getElementById('qbr-page-img');
    const scale = img.clientWidth / s.pageWidthPt;
    const dx = (e.clientX - drag.startClientX) / scale;
    const dy = (e.clientY - drag.startClientY) / scale;
    let { x, y, width, height } = drag.startRect;

    if (drag.mode === 'move') {
      x += dx; y += dy;
    } else {
      if (drag.mode.includes('w')) { x += dx; width -= dx; }
      if (drag.mode.includes('e')) { width += dx; }
      if (drag.mode.includes('n')) { y += dy; height -= dy; }
      if (drag.mode.includes('s')) { height += dy; }
    }
    width = Math.max(15, width);
    height = Math.max(15, height);
    x = Math.max(0, Math.min(x, s.pageWidthPt - width));
    y = Math.max(0, Math.min(y, s.pageHeightPt - height));

    s.cropRect = { x, y, width, height };
    this._qbRenderCropOverlay();
  },

  _qbEndDrag() {
    document.removeEventListener('mousemove', this._qbOnDrag);
    document.removeEventListener('mouseup', this._qbEndDrag);
    if (this._qbState) this._qbState.cropDrag = null;
  },

  _qbResetCrop() {
    const q = this._qbCurrentQuestion;
    if (!q || !this._qbState) return;
    this._qbState.cropRect = { x: q.crop_x, y: q.crop_y, width: q.crop_width, height: q.crop_height };
    this._qbRenderCropOverlay();
  },

  async _qbSaveCrop() {
    const s = this._qbState;
    const q = this._qbCurrentQuestion;
    if (!s || !q) return;
    try {
      const res = await fetch(`/api/admin/question-bank/questions/${q.id}/recrop`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(s.cropRect),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Kırpma kaydedilemedi.');
      q.crop_x = data.cropX; q.crop_y = data.cropY; q.crop_width = data.cropWidth; q.crop_height = data.cropHeight;
      UI.toast('Kırpma güncellendi.', 'success');
    } catch (err) {
      UI.toast(err.message, 'danger');
    }
  },

  async _qbLoadGradeLevels() {
    const s = this._qbState;
    const select = document.getElementById('qbr-grade-select');
    if (!s || !select) return;
    if (!s.gradeLevelsCache) {
      const res = await fetch('/api/admin/question-bank/grade-levels');
      const data = await res.json();
      s.gradeLevelsCache = res.ok ? (data.gradeLevels || []) : [];
    }
    select.innerHTML = `<option value="">— Seçilmedi —</option>` +
      s.gradeLevelsCache.map(g => `<option value="${g.id}">${g.name}. Sınıf</option>`).join('');
  },

  async _qbLoadTopics(subjectId, selectedId) {
    const s = this._qbState;
    const select = document.getElementById('qbr-topic-select');
    if (!s.topicsCache[subjectId]) {
      const res = await fetch(`/api/admin/question-bank/topics?subject_id=${subjectId}`);
      const data = await res.json();
      s.topicsCache[subjectId] = data.topics || [];
    }
    const topics = s.topicsCache[subjectId];
    select.innerHTML = `<option value="">— Konu seçilmedi —</option>` +
      topics.map(t => `<option value="${t.id}">${t.name}</option>`).join('');
    select.value = selectedId || '';
  },

  // Tarayicinin yerlesik prompt()'u yerine kendi modalimiz - bazi
  // tarayicilar/ortamlar (Chrome dahil) bir sayfadaki prompt/alert/confirm
  // cagrilarini, kullanicinin "bir daha gosterme" secenegini isaretlemesi
  // (ya da baska bir ic mekanizma) sonrasi SESSIZCE (konsolda hata OLMADAN,
  // hicbir gorsel gostergesi OLMADAN) engelleyebiliyor - gercek bir olayla
  // dogrulandi ("+" butonuna basinca hicbir sey olmuyordu). Kendi modalimiz
  // bu riski tamamen ortadan kaldirir.
  _qbTextPromptModal(title, placeholder = '') {
    return new Promise((resolve) => {
      const overlay = document.createElement('div');
      overlay.className = 'modal-overlay active';
      overlay.innerHTML = `
        <div class="modal" style="max-width:420px">
          <div class="modal-header">
            <h2>${title}</h2>
            <button class="modal-close" id="qb-text-prompt-x">✕</button>
          </div>
          <div class="modal-body">
            <input type="text" class="form-input" id="qb-text-prompt-input" placeholder="${placeholder}">
          </div>
          <div class="modal-footer">
            <button class="btn btn-ghost" id="qb-text-prompt-cancel">İptal</button>
            <button class="btn btn-primary" id="qb-text-prompt-ok">Ekle</button>
          </div>
        </div>`;
      document.body.appendChild(overlay);
      const input = overlay.querySelector('#qb-text-prompt-input');
      input.focus();
      const cleanup = (value) => { overlay.remove(); resolve(value); };
      overlay.querySelector('#qb-text-prompt-ok').onclick = () => cleanup(input.value.trim() || null);
      overlay.querySelector('#qb-text-prompt-cancel').onclick = () => cleanup(null);
      overlay.querySelector('#qb-text-prompt-x').onclick = () => cleanup(null);
      input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') cleanup(input.value.trim() || null);
        if (e.key === 'Escape') cleanup(null);
      });
    });
  },

  async _qbAddTopic() {
    const q = this._qbCurrentQuestion;
    const s = this._qbState;
    if (!q) return;
    // Konu bir derse bağlıdır - dersi belirlenmemiş soruda sunucu "subjectId
    // gerekli" (400) dönüyordu; kullanıcıya anlaşılır uyarı verilir.
    if (!q.subject_id) { UI.toast('Bu sorunun dersi belirlenmemiş - konu eklemeden önce sorunun dersini belirleyin.', 'warning'); return; }
    const name = await this._qbTextPromptModal('Yeni Konu Adı', 'Örn: Kesirler');
    if (!name) return;
    try {
      const res = await fetch('/api/admin/question-bank/topics', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ subjectId: q.subject_id, name: name.trim() }),
      });
      const topic = await res.json();
      if (!res.ok) throw new Error(topic.error || 'Konu eklenemedi.');
      delete s.topicsCache[q.subject_id];
      await this._qbLoadTopics(q.subject_id, topic.id);
    } catch (err) {
      UI.toast(err.message, 'danger');
    }
  },

  async _qbLoadOutcomes(topicId, selectedId) {
    const s = this._qbState;
    const select = document.getElementById('qbr-outcome-select');
    if (!topicId) {
      select.innerHTML = `<option value="">— Önce konu seçin —</option>`;
      return;
    }
    if (!s.outcomesCache[topicId]) {
      const res = await fetch(`/api/admin/question-bank/learning-outcomes?topic_id=${topicId}`);
      const data = await res.json();
      s.outcomesCache[topicId] = data.learningOutcomes || [];
    }
    const outcomes = s.outcomesCache[topicId];
    select.innerHTML = `<option value="">— Kazanım seçilmedi —</option>` +
      outcomes.map(o => `<option value="${o.id}">${o.name}</option>`).join('');
    select.value = selectedId || '';
  },

  async _qbAddOutcome() {
    const s = this._qbState;
    const topicId = parseInt(document.getElementById('qbr-topic-select').value);
    if (!topicId) { UI.toast('Önce bir konu seçin.', 'warning'); return; }
    const name = await this._qbTextPromptModal('Yeni Kazanım Adı', 'Örn: Kesirlerde toplama işlemi yapar');
    if (!name) return;
    try {
      const res = await fetch('/api/admin/question-bank/learning-outcomes', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ topicId, name: name.trim() }),
      });
      const outcome = await res.json();
      if (!res.ok) throw new Error(outcome.error || 'Kazanım eklenemedi.');
      delete s.outcomesCache[topicId];
      await this._qbLoadOutcomes(topicId, outcome.id);
    } catch (err) {
      UI.toast(err.message, 'danger');
    }
  },

  async _qbSaveFields(status) {
    const s = this._qbState;
    const q = this._qbCurrentQuestion;
    if (!s || !q) return;

    // Dört göz prensibi (bkz. server.py _check_four_eyes) - sunucu zaten
    // 403 döner, ama isteği hiç göndermeden erken/net bir uyarı vermek
    // daha iyi bir kullanıcı deneyimi.
    if ((status === 'approved' || status === 'excluded') && q.isOwn) {
      UI.toast('Kendi girdiğiniz soruyu onaylayamaz/reddedemezsiniz - başka bir yetkili incelemeli.', 'warning');
      return;
    }
    let rejectionReason;
    if (status === 'excluded') {
      rejectionReason = await this._qbTextPromptModal('Reddetme Gerekçesi', 'Zorunlu');
      if (!rejectionReason) { UI.toast('Gerekçe girilmeden reddedilemez.', 'warning'); return; }
    }

    const payload = {
      topicId: parseInt(document.getElementById('qbr-topic-select').value) || null,
      learningOutcomeId: parseInt(document.getElementById('qbr-outcome-select').value) || null,
      gradeLevelId: parseInt(document.getElementById('qbr-grade-select').value) || null,
      difficultyLevel: parseInt(document.getElementById('qbr-difficulty-select').value) || null,
      questionType: document.getElementById('qbr-type-select').value || null,
      correctAnswer: document.getElementById('qbr-answer-select').value || null,
      explanation: document.getElementById('qbr-explanation').value || null,
      difficulty: document.getElementById('qbr-ai-difficulty-select').value || null,
      questionPattern: document.getElementById('qbr-pattern-select').value || null,
      tags: document.getElementById('qbr-tags-input').value || null,
    };
    if (status) payload.status = status;
    if (status === 'excluded') payload.rejectionReason = rejectionReason.trim();

    try {
      const res = await fetch(`/api/admin/question-bank/questions/${q.id}`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Kaydedilemedi.');

      const selectedGradeName = document.getElementById('qbr-grade-select').selectedOptions[0]?.textContent.replace('. Sınıf', '') || null;
      Object.assign(q, {
        topic_id: payload.topicId, learning_outcome_id: payload.learningOutcomeId,
        grade_level_id: payload.gradeLevelId, grade_level: payload.gradeLevelId ? selectedGradeName : null,
        difficulty_level: payload.difficultyLevel, question_type: payload.questionType,
        correct_answer: payload.correctAnswer, explanation: payload.explanation,
        difficulty: payload.difficulty, question_pattern: payload.questionPattern, tags: payload.tags,
      });
      if (status) {
        q.status = status;
        q.rejection_reason = status === 'excluded' ? payload.rejectionReason : null;
      }

      const statusToasts = {
        approved: 'Soru onaylandı ✅', excluded: 'Soru hariç tutuldu',
        published: 'Soru yayınlandı 📤 - artık ödevlerde kullanılabilir', archived: 'Soru arşivlendi 🗄️',
      };
      UI.toast(statusToasts[status] || 'Kaydedildi 💾', 'success');

      if (status && s.index < s.questions.length - 1) {
        this._qbNav(1);
      } else if (status) {
        this._qbShowCurrent();
      }
    } catch (err) {
      UI.toast(err.message, 'danger');
    }
  },

  // ---- Reports Page ----
  async renderReports() {
    const container = document.getElementById('page-reports');
    const exams = await db.getAllExams();
    const students = await db.getAllStudents();

    container.innerHTML = `
      <div class="grid-2">
        <div class="card">
          <div class="card-header">
            <h3 class="card-title"><span class="card-icon">📄</span> Öğrenci Raporu</h3>
          </div>
          <p class="text-muted mb-2" style="font-size:13px">Bir öğrenci seçerek detaylı PDF rapor oluşturabilirsiniz.</p>
          <div class="form-group">
            <label class="form-label">Öğrenci Ara</label>
            <input type="text" class="form-input" id="report-student-search" placeholder="Ad, soyad veya okul no...">
          </div>
          <div id="report-student-results"></div>
        </div>

        <div class="card">
          <div class="card-header">
            <h3 class="card-title"><span class="card-icon">📊</span> Deneme Raporu</h3>
          </div>
          <p class="text-muted mb-2" style="font-size:13px">Bir deneme seçerek sınıf geneli sonuç raporunu PDF olarak indirebilirsiniz.</p>
          <div class="form-group">
            <label class="form-label">Deneme Seçin</label>
            <select class="form-select" id="report-exam-select">
              <option value="">-- Seçin --</option>
              ${exams.map(e => `<option value="${e.id}">${e.name} (${UI.formatDate(e.date)})</option>`).join('')}
            </select>
          </div>
          <button class="btn btn-primary mt-1" onclick="App.downloadExamReport()">📄 PDF İndir</button>
        </div>
      </div>

      <div class="grid-2 mt-2">
        <div class="card">
          <div class="card-header">
            <h3 class="card-title"><span class="card-icon">💾</span> Veri Yedekleme</h3>
          </div>
          <p class="text-muted mb-2" style="font-size:13px">Tüm verilerinizi JSON formatında dışa aktararak yedekleyin.</p>
          <button class="btn btn-secondary" onclick="ExportModule.exportAllData()">📥 JSON Olarak İndir</button>
        </div>

        <div class="card">
          <div class="card-header">
            <h3 class="card-title"><span class="card-icon">📤</span> Veri Geri Yükleme</h3>
          </div>
          <p class="text-muted mb-2" style="font-size:13px">Daha önce dışa aktardığınız JSON dosyasından verileri geri yükleyin.</p>
          <input type="file" id="import-json-input" accept=".json" style="display:none" onchange="App.importJSONFile(event)">
          <button class="btn btn-secondary" onclick="document.getElementById('import-json-input').click()">📤 JSON Dosyası Yükle</button>
        </div>
      </div>
    `;

    // Student report search
    const searchInput = document.getElementById('report-student-search');
    if (searchInput) {
      let timeout;
      searchInput.addEventListener('input', () => {
        clearTimeout(timeout);
        timeout = setTimeout(async () => {
          const query = searchInput.value.trim();
          const resultsDiv = document.getElementById('report-student-results');
          if (query.length < 1) { resultsDiv.innerHTML = ''; return; }

          const found = await db.searchStudents(query);
          resultsDiv.innerHTML = found.map(s => `
            <div class="search-result-item" onclick="ExportModule.generateStudentReport(${s.id})" style="border-radius:8px;margin-bottom:4px;border:1px solid var(--bg-glass-border);cursor:pointer">
              <div class="result-avatar">${UI.avatar()}</div>
              <div class="result-info">
                <h4>${s.firstName} ${s.lastName}</h4>
                <p>${s.schoolNumber}</p>
              </div>
              <span class="btn btn-secondary btn-sm">📄 PDF</span>
            </div>
          `).join('');
        }, 300);
      });
    }
  },

  async downloadExamReport() {
    const examId = parseInt(document.getElementById('report-exam-select')?.value);
    if (!examId) { UI.toast('Lütfen bir deneme seçin', 'warning'); return; }
    await ExportModule.generateExamReport(examId);
  },

  async importJSONFile(event) {
    const file = event.target.files[0];
    if (file) await ExportModule.importFromJSON(file);
  },

  // ---- Settings Page ----
  async renderSettings() {
    const container = document.getElementById('page-settings');
    const studentCount = await db.getStudentCount();
    const examCount = await db.getExamCount();
    const resultCount = await db.getResultCount();


    container.innerHTML = `
      <!-- Yetkilendirme / Kullanıcı Yönetimi Kısayolu -->
      <div class="card" style="border: 1px solid rgba(16,185,129,0.3);background:rgba(15,23,42,0.75)">
        <div class="card-header">
          <h3 class="card-title"><span class="card-icon">🔐</span> Öğretmen & Veli Erişimi</h3>
        </div>
        <p class="text-muted mb-2">
          Öğretmen ve veliler kendi hesaplarıyla giriş yaparak yalnızca yetkili oldukları verileri
          görebilir (öğretmen kendi sınıfını, veli kendi çocuğunu + genel ortalamaları).
          Hesap oluşturmak ve veriyi sunucuya göndermek için Kullanıcılar sayfasına gidin.
        </p>
        <button class="btn btn-primary" onclick="App.navigateTo('users')">🔐 Kullanıcılar Sayfasına Git</button>
      </div>

      <!-- Çoklu Cihaz: sunucu üzerinden eşitleme (5A/5B) -->
      <div class="card mt-2" style="border: 1px solid rgba(20,184,166,0.3);background:rgba(15,23,42,0.75)">
        <div class="card-header">
          <h3 class="card-title"><span class="card-icon">🔄</span> Çoklu Cihaz & Sunucu Eşitlemesi</h3>
        </div>
        <p class="text-muted" style="font-size:13px;line-height:1.6">
          Verileriniz sunucuda tutulur. Yaptığınız her değişiklik (öğrenci, deneme, sonuç) birkaç saniye
          içinde otomatik olarak sunucuya gönderilir; bağlantı yoksa bu cihazda bekletilir ve bağlantı
          gelince gönderilir. Paneli başka bir bilgisayarda ya da telefonda açtığınızda en güncel veri
          sunucudan yüklenir - ek bir ayar ya da eşitleme anahtarı gerekmez.
        </p>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn btn-secondary btn-sm" onclick="AdminUsers.syncToServer()">📤 Bekleyen değişiklikleri şimdi gönder</button>
          <button class="btn btn-secondary btn-sm" onclick="App.reloadFromServer()">⬇️ Sunucudaki veriyi yeniden yükle</button>
        </div>
      </div>

      <!-- Mobile & Another PC Usage Guide -->
      <div class="card mt-2">
        <div class="card-header">
          <h3 class="card-title"><span class="card-icon">📱</span> Mobil & Başka PC'de Kullanım Kılavuzu</h3>
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit, minmax(280px, 1fr));gap:16px">
          <div style="padding:14px;background:rgba(20,184,166,0.06);border-radius:10px">
            <h4 style="font-weight:700;font-size:14px;margin-bottom:6px">1. Cep Telefonuna Yükleme (PWA)</h4>
            <p class="text-muted" style="font-size:13px">
              Telefonunuzun tarayıcısında (Safari / Chrome) siteyi açtığınızda <b>"Paylaş > Ana Ekrana Ekle"</b> veya <b>"Uygulamayı Yükle"</b> diyerek tıpkı App Store / Play Store'dan yüklenmiş bir mobil uygulama gibi kullanabilirsiniz.
            </p>
          </div>
          <div style="padding:14px;background:rgba(16,185,129,0.06);border-radius:10px">
            <h4 style="font-weight:700;font-size:14px;margin-bottom:6px">2. Aynı Wi-Fi Ağında Açma</h4>
            <p class="text-muted" style="font-size:13px">
              Bilgisayarınızdaki <code>baslat.bat</code> dosyasını çalıştırarak evdeki veya okuldaki telefon ve bilgisayarlardan yerel IP adresiyle anında bağlanabilirsiniz.
            </p>
          </div>
          <div style="padding:14px;background:rgba(59,130,246,0.06);border-radius:10px">
            <h4 style="font-weight:700;font-size:14px;margin-bottom:6px">3. Birden Fazla Bilgisayar</h4>
            <p class="text-muted" style="font-size:13px">
              Diğer bilgisayarda aynı hesapla giriş yapmanız yeterli - veriler sunucudan otomatik yüklenir.
            </p>
          </div>
        </div>
      </div>

      <!-- Database Stats Card -->
      <div class="card mt-2">
        <div class="card-header">
          <h3 class="card-title"><span class="card-icon">📊</span> Veritabanı Durumu</h3>
        </div>
        <div class="stats-grid" style="margin-bottom:0">
          <div style="padding:16px;background:rgba(20,184,166,0.05);border-radius:12px;text-align:center">
            <div style="font-size:24px;font-weight:800">${studentCount}</div>
            <div class="text-muted" style="font-size:13px">Öğrenci</div>
          </div>
          <div style="padding:16px;background:rgba(59,130,246,0.05);border-radius:12px;text-align:center">
            <div style="font-size:24px;font-weight:800">${examCount}</div>
            <div class="text-muted" style="font-size:13px">Deneme</div>
          </div>
          <div style="padding:16px;background:rgba(16,185,129,0.05);border-radius:12px;text-align:center">
            <div style="font-size:24px;font-weight:800">${resultCount}</div>
            <div class="text-muted" style="font-size:13px">Sonuç Kaydı</div>
          </div>
        </div>
      </div>

      <!-- Maintenance -->
      <div class="card mt-2">
        <div class="card-header">
          <h3 class="card-title"><span class="card-icon">🛠️</span> Veri Bakımı & Eşleştirme</h3>
        </div>
        <p class="text-muted mb-2">Öğrenci isimlerindeki mükerrer kayıtları temizler, girilen tüm deneme sonuçlarını doğru öğrencilerle otomatik olarak yeniden eşleştirir.</p>
        <button class="btn btn-primary" onclick="App.repairDatabase()">🔄 Öğrenci & Deneme Eşleştirmelerini Onar</button>
      </div>

      <!-- Danger Zone -->
      <div class="card mt-2">
        <div class="card-header">
          <h3 class="card-title" style="color:var(--danger-light)"><span class="card-icon">⚠️</span> Veri Temizleme & Sıfırlama</h3>
        </div>
        <p class="text-muted mb-2">Aşağıdaki seçeneklerle yalnızca öğrencileri silebilir veya tüm sistemi tamamen sıfırlayabilirsiniz.</p>
        <div style="display:flex;gap:12px;flex-wrap:wrap">
          <button class="btn btn-danger" onclick="App.clearAllStudents()">🗑️ Yalnızca Tüm Öğrencileri Sil</button>
          <button class="btn btn-danger" style="background:rgba(239,68,68,0.25);border:1px solid var(--danger)" onclick="App.clearAllData()">💥 Tüm Veritabanını Sıfırla (Her Şeyi Sil)</button>
        </div>
      </div>
    `;
  },

  async syncPush() {
    await SyncModule.pushLocalToCloud(false);
    this.renderSettings();
  },

  async syncPull() {
    await SyncModule.pullCloudToLocal(false);
    this.renderSettings();
  },

  toggleFirebaseConfigModal() {
    const box = document.getElementById('firebase-config-box');
    if (box) {
      box.style.display = box.style.display === 'none' ? 'block' : 'none';
    }
  },

  async saveFirebaseConfig() {
    const raw = document.getElementById('setting-firebase-config')?.value.trim();
    if (!raw) {
      UI.toast('Lütfen Firebase yapılandırma metnini girin.', 'warning');
      return;
    }

    try {
      const config = this._parseFirebaseConfig(raw);
      const res = await SyncModule.connectFirebase(config, true);
      if (res.success) {
        SyncModule.setAutoSync(true);
        await SyncModule.pushLocalToCloud(true);
        this.renderSettings();
      }
    } catch (e) {
      UI.toast('Yapılandırma metni okunamadı! Firebase konsolundan kopyaladığınız "firebaseConfig" bloğunun tamamını yapıştırdığınızdan emin olun.', 'danger');
    }
  },

  // Firebase konsolu "const firebaseConfig = { apiKey: '...', ... };" şeklinde
  // saf JSON olmayan bir JS nesnesi verir (tırnaksız anahtarlar, başında
  // değişken tanımı, sonunda noktalı virgül). Kullanıcının bunu olduğu gibi
  // kopyalayıp yapıştırabilmesi için önce JSON olarak, olmazsa JS nesne
  // literali olarak ayrıştırmayı dener.
  _parseFirebaseConfig(raw) {
    try {
      return JSON.parse(raw);
    } catch (_) {
      // new Function()/eval() ile ayristirmak, admin'in kendi oturumunda
      // (cerezleriyle) keyfi JS calistirilmasina acik bir kapiydi - "buraya
      // optimize edilmis config'i yapistir" tarzi bir sosyal muhendislikle
      // istismar edilebilirdi (bkz. audit). Bunun yerine JS nesne
      // literalini (tirnaksiz anahtarlar, tek tirnakli degerler, sondaki
      // virgul) KOD CALISTIRMADAN gecerli JSON'a cevirip JSON.parse ediyoruz.
      const objectLiteral = raw.slice(raw.indexOf('{'), raw.lastIndexOf('}') + 1);
      const jsonish = objectLiteral
        .replace(/([{,]\s*)([A-Za-z_$][A-Za-z0-9_$]*)\s*:/g, '$1"$2":')
        .replace(/'((?:[^'\\]|\\.)*)'/g, (_m, s) => JSON.stringify(s.replace(/\\'/g, "'")))
        .replace(/,(\s*[}\]])/g, '$1');
      return JSON.parse(jsonish);
    }
  },

  disconnectFirebase() {
    SyncModule.disconnect();
    this.renderSettings();
  },

  async repairDatabase() {
    const res = await db.repairAndLinkStudents();
    UI.toast(`Onarım tamamlandı! (${res.mergedCount} mükerrer kayıt birleştirildi, ${res.fixedNamesCount} isim düzeltildi)`, 'success');
    this.renderSettings();
  },

  async clearAllStudents() {
    const ok = await UI.confirm('Kayıtlı TÜM ÖĞRENCİLER ve onlara ait tüm deneme sonuçları silinecek. Emin misiniz?', '⚠️ Öğrencileri Sil');
    if (!ok) return;
    const ok2 = await UI.confirm('Son kez onaylayın: Tüm öğrenci profilleri kalıcı olarak silinecektir.', '⚠️ Son Onay');
    if (!ok2) return;

    await db.clearAllStudents();
    UI.toast('Tüm öğrenciler ve sonuçları silindi', 'success');
    if (this.currentPage === 'students') {
      await this.renderStudents();
    } else {
      this.refreshCurrentPage();
    }
  },

  async clearAllData() {
    const ok = await UI.confirm('TÜM VERİLER SİLİNECEK! Bu işlem geri alınamaz. Emin misiniz?', '⚠️ Uyarı');
    if (!ok) return;
    const ok2 = await UI.confirm('Son kez onaylayın: Tüm öğrenciler, denemeler ve sonuçlar kalıcı olarak silinecek.', '⚠️ Son Onay');
    if (!ok2) return;

    await db.clearAllData();
    UI.toast('Tüm veriler silindi', 'success');
    this.navigateTo('dashboard');
  },
};

// AI önerisi metnini müfredat ağacındaki isimlerle karşılaştırmak için -
// tam eşleşme aramıyoruz (AI'nin ifadesi MEB metniyle birebir aynı
// olmayabilir) ama en azından büyük/küçük harf, baş/son boşluk ve İ/i
// farklarını (Türkçe locale) göz ardı ediyoruz (bkz. App._qbUseAiCurriculumSuggestion).
function _qbNormalizeCurriculumName(text) {
  return (text || '').toString().trim().toLocaleLowerCase('tr');
}

// ---- Boot ----
document.addEventListener('DOMContentLoaded', () => {
  App.init();
});
