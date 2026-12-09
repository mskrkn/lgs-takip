    let children = [];
    let activeChildId = null;
    let allAssignments = [];
    let assignmentSummaries = {};
    let assignmentsShowAll = false;
    let activeExamTab = 'GENERAL'; // 'GENERAL' | 'MASTERY' - bkz. renderExamResultsList
    let lastExamResults = [];
    let lastMasteryTrend = [];
    let masteryTrendChart = null;
    let activeMasteryKazanim = null;
    let activeMasterySubject = 'ALL'; // Kazanım Denemeleri ders filtresi

    // Genel Deneme / Kazanım Denemesi (Optik Okuma/OMR) ayrımı - "asla
    // karışmaz" ilkesi (bkz. Faz 1 planı). examType==='optik_kamera' TEK
    // güvenilir ayrım işareti (server.py _is_mastery_exam_type ile aynı).
    function isMasteryExam(exam) {
      return exam && exam.examType === 'optik_kamera';
    }

    // Kazanım Denemesinin ders adı (sunucu: results[].subjectName /
    // masteryTrend[].subjectName) - tanımsız ders "Diğer" altında toplanır.
    function masterySubject(x) {
      return (x && x.subjectName && x.subjectName !== '-') ? x.subjectName : 'Diğer';
    }

    // Ders filtresine uyan Kazanım Gelişimi grupları
    function visibleMasteryTrend() {
      return activeMasterySubject === 'ALL' ? lastMasteryTrend : lastMasteryTrend.filter(g => masterySubject(g) === activeMasterySubject);
    }

    function renderExamResultsList(results, masteryTrend) {
      lastExamResults = results || [];
      if (masteryTrend !== undefined) lastMasteryTrend = masteryTrend || [];
      let filtered = lastExamResults.filter(r => activeExamTab === 'MASTERY' ? isMasteryExam(r) : !isMasteryExam(r));
      const tabsHtml = `
        <div class="exam-type-tabs" style="display:flex;gap:8px;margin-bottom:10px">
          <button class="btn btn-sm ${activeExamTab === 'GENERAL' ? 'btn-primary' : 'btn-secondary'}" onclick="window._veliSetExamTab('GENERAL')">📘 Genel Denemeler</button>
          <button class="btn btn-sm ${activeExamTab === 'MASTERY' ? 'btn-primary' : 'btn-secondary'}" onclick="window._veliSetExamTab('MASTERY')">🎯 Kazanım Denemeleri</button>
        </div>`;
      // Ders seçici - Kazanım Denemeleri sekmesinde, birden fazla ders varsa.
      // Hem deneme tablosunu hem Kazanım Gelişimi grafiğini filtreler.
      let subjectFilterHtml = '';
      if (activeExamTab === 'MASTERY') {
        const subjects = [...new Set(filtered.map(masterySubject).concat(lastMasteryTrend.map(masterySubject)))].sort((a, b) => a.localeCompare(b, 'tr'));
        if (activeMasterySubject !== 'ALL' && !subjects.includes(activeMasterySubject)) activeMasterySubject = 'ALL';
        if (subjects.length > 1) {
          subjectFilterHtml = `
            <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px">
              <label for="mastery-subject-select" style="font-weight:600">Ders:</label>
              <select id="mastery-subject-select" class="form-control" style="max-width:220px" onchange="window._veliSetMasterySubject(this.value)">
                <option value="ALL"${activeMasterySubject === 'ALL' ? ' selected' : ''}>Tüm Dersler</option>
                ${subjects.map(s => `<option value="${escapeHtml(s)}"${s === activeMasterySubject ? ' selected' : ''}>${escapeHtml(s)}</option>`).join('')}
              </select>
            </div>`;
        }
        if (activeMasterySubject !== 'ALL') filtered = filtered.filter(r => masterySubject(r) === activeMasterySubject);
      }
      const trend = visibleMasteryTrend();
      // Kazanım Gelişimi grafiği (Faz 3) - sadece Kazanım Denemeleri
      // sekmesinde, kazanım koduna göre gruplanmış zaman-içi başarı yüzdesi.
      const masteryChartHtml = (activeExamTab === 'MASTERY' && trend.length) ? `
        <div class="card mt-1" style="margin-bottom:14px">
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
            <h4 style="margin:0">🎯 Kazanım Gelişimi</h4>
            ${trend.length > 1 ? `
              <select id="mastery-kazanim-select" class="form-control" style="max-width:260px" onchange="window._veliSetMasteryKazanim(this.value)">
                ${trend.map(g => `<option value="${escapeHtml(g.kazanimKodu)}"${g.kazanimKodu === activeMasteryKazanim ? ' selected' : ''}>${activeMasterySubject === 'ALL' ? escapeHtml(g.subjectName) + ' - ' : ''}${escapeHtml(g.kazanimAdi)}</option>`).join('')}
              </select>` : ''}
          </div>
          <div style="height:220px;margin-top:10px"><canvas id="mastery-trend-chart"></canvas></div>
        </div>` : '';
      if (!filtered.length) {
        document.getElementById('exam-results').innerHTML = tabsHtml + subjectFilterHtml + masteryChartHtml + '<p class="text-muted">Bu kategoride henüz deneme sonucu bulunmuyor.</p>';
        if (masteryChartHtml) renderMasteryTrendChart();
        return;
      }
      const isMastery = activeExamTab === 'MASTERY';
      let html = tabsHtml + subjectFilterHtml + masteryChartHtml + `<div class="table-wrapper"><table class="simple-table"><tr><th>Deneme</th>${isMastery ? '<th>Ders</th>' : ''}<th>Tarih</th><th>Toplam Net</th></tr>`;
      filtered.forEach(r => {
        html += `<tr><td>${escapeHtml(r.examName)}</td>${isMastery ? `<td>${escapeHtml(masterySubject(r))}</td>` : ''}<td>${r.examDate || '-'}</td><td class="badge-net">${r.totalNet}</td></tr>`;
      });
      html += '</table></div>';
      document.getElementById('exam-results').innerHTML = html;
      if (masteryChartHtml) renderMasteryTrendChart();
    }

    function renderMasteryTrendChart() {
      const canvas = document.getElementById('mastery-trend-chart');
      const trend = visibleMasteryTrend();
      if (!canvas || !trend.length) return;
      const group = trend.find(g => g.kazanimKodu === activeMasteryKazanim) || trend[0];
      activeMasteryKazanim = group.kazanimKodu;
      if (masteryTrendChart) { masteryTrendChart.destroy(); masteryTrendChart = null; }
      masteryTrendChart = new Chart(canvas, {
        type: 'line',
        data: {
          labels: group.points.map(p => p.date || p.examName),
          datasets: [{
            label: `${group.subjectName} - ${group.kazanimAdi}`,
            data: group.points.map(p => p.successRate),
            borderColor: '#8b5cf6', backgroundColor: 'rgba(139,92,246,0.15)',
            borderWidth: 3, fill: true, tension: 0.3, pointRadius: 4,
          }],
        },
        options: { ...chartDefaults(), scales: { y: { min: 0, max: 100, ticks: { color: '#64748b', callback: v => v + '%' } } } },
      });
    }

    window._veliSetMasteryKazanim = function (kazanimKodu) {
      activeMasteryKazanim = kazanimKodu;
      renderMasteryTrendChart();
    };

    window._veliSetMasterySubject = function (subject) {
      activeMasterySubject = subject;
      renderExamResultsList(lastExamResults);
    };

    window._veliSetExamTab = function (tab) {
      activeExamTab = tab;
      renderExamResultsList(lastExamResults);
    };

    function escapeHtml(str) {
      return String(str === null || str === undefined ? '' : str).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    }

    function subjectName(key) {
      if (typeof subjectDisplayName === 'function') return subjectDisplayName(key);
      return (typeof SUBJECT_LOOKUP !== 'undefined' && SUBJECT_LOOKUP[key]) ? SUBJECT_LOOKUP[key].name : key;
    }

    function comingSoon(label) { alert(`${label} çok yakında burada olacak! 🚀`); }

    function chartDefaults() {
      return {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: '#cbd5e1', font: { family: "'Plus Jakarta Sans', sans-serif", size: 12, weight: '600' }, padding: 16, usePointStyle: true, boxWidth: 8 } },
          tooltip: { backgroundColor: 'rgba(11, 16, 34, 0.95)', titleColor: '#fff', bodyColor: '#cbd5e1', borderColor: 'rgba(139, 92, 246, 0.4)', borderWidth: 1, padding: 14, cornerRadius: 12 },
        },
        scales: {
          x: { ticks: { color: '#94a3b8', font: { size: 11 } }, grid: { color: 'rgba(255,255,255,0.05)' } },
          y: { ticks: { color: '#94a3b8', font: { size: 11 } }, grid: { color: 'rgba(255,255,255,0.05)' } },
        },
      };
    }

    let radarChart = null, areaChart = null, scoreRadarChart = null;

    function renderScoreHero(scoreBreakdown) {
      const numEl = document.getElementById('score-number');
      const growthEl = document.getElementById('score-growth');
      if (!scoreBreakdown || scoreBreakdown.overall == null) { numEl.textContent = '-'; growthEl.textContent = ''; return; }
      numEl.textContent = scoreBreakdown.overall;
      if (scoreBreakdown.growthDelta != null) {
        const d = scoreBreakdown.growthDelta;
        growthEl.className = 'score-growth ' + (d >= 0 ? 'up' : 'down');
        growthEl.textContent = d === 0 ? 'Değişim yok' : `${d > 0 ? '▲ +' : '▼ '}${d} puan gelişim`;
      } else {
        growthEl.textContent = '';
      }
    }

    function renderScoreRadar(scoreBreakdown) {
      const canvas = document.getElementById('score-radar-chart');
      if (!canvas) return;
      if (scoreRadarChart) { scoreRadarChart.destroy(); scoreRadarChart = null; }
      canvas.closest('.chart-box').innerHTML = '<canvas id="score-radar-chart"></canvas>';
      const freshCanvas = document.getElementById('score-radar-chart');
      if (!scoreBreakdown) {
        freshCanvas.closest('.chart-box').innerHTML = '<p class="text-muted">Henüz yeterli veri yok.</p>';
        return;
      }
      const axes = scoreBreakdown.axes;
      scoreRadarChart = new Chart(freshCanvas, {
        type: 'radar',
        data: {
          labels: ['📚 Akademik', '🔥 Motivasyon', '🎯 Hedef', '🧩 Düzenlilik'],
          datasets: [{
            label: 'Skor', data: [axes.academic, axes.motivation, axes.hedef, axes.regularity].map(v => (v === null || v === undefined) ? 0 : v),
            borderColor: '#0F766E', backgroundColor: 'rgba(15,118,110,0.2)', borderWidth: 2, pointBackgroundColor: '#0F766E', pointRadius: 4,
          }],
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: { r: { min: 0, max: 100, angleLines: { color: 'rgba(255,255,255,0.08)' }, grid: { color: 'rgba(255,255,255,0.08)' }, pointLabels: { color: '#cbd5e1', font: { size: 12, weight: '600' } }, ticks: { color: '#64748b', backdropColor: 'transparent', stepSize: 25 } } },
        },
      });
    }

    function renderBadges(badges) {
      const el = document.getElementById('badges-row');
      if (!badges || !badges.length) { el.innerHTML = '<p class="text-muted" style="font-size:12.5px">Henüz rozet kazanılmadı.</p>'; return; }
      el.innerHTML = badges.map(b => `<div class="badge-pill">${b.icon} ${b.label}</div>`).join('');
    }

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

    function renderStudyPlanCard(topicStats) {
      const card = document.getElementById('study-plan-card');
      if (!topicStats || !topicStats.length) { card.style.display = 'none'; return; }
      card.style.display = '';
      const plan = generateStudyPlan(topicStats);
      document.getElementById('study-plan').innerHTML = `<div class="table-wrapper"><table class="simple-table">${plan.map(p =>
        `<tr><td style="white-space:nowrap">${p.day}</td><td>${p.icon} ${p.text}</td></tr>`
      ).join('')}</table></div>`;
    }

    function renderErrorMemory(errorMemory) {
      const card = document.getElementById('error-memory-card');
      if (!errorMemory) { card.style.display = 'none'; return; }
      card.style.display = '';
      document.getElementById('error-memory-list').innerHTML = `
        <div class="summary-tile-grid">
          <div class="summary-tile"><div class="label">🥇 Dikkat Hataları</div><div class="value">${errorMemory.counts['Dikkat Hataları']}</div></div>
          <div class="summary-tile"><div class="label">🥈 İşlem Hataları</div><div class="value">${errorMemory.counts['İşlem Hataları']}</div></div>
          <div class="summary-tile"><div class="label">🥉 Konu Eksikliği</div><div class="value">${errorMemory.counts['Konu Eksikliği']}</div></div>
        </div>
      `;
      document.getElementById('error-memory-comment').textContent = errorMemory.aiComment || 'Henüz yeterli veri yok.';
    }

    function renderScorecards(last, diffVal, classRank) {
      document.getElementById('scorecards').innerHTML = `
        <div class="stat-card">
          <div class="stat-icon purple">🎯</div>
          <div class="stat-value">${last ? last.totalNet : '-'}</div>
          <div class="stat-label">Toplam Net</div>
        </div>
        <div class="stat-card">
          <div class="stat-icon ${diffVal == null ? 'blue' : diffVal >= 0 ? 'green' : 'orange'}">${diffVal == null ? '➖' : diffVal >= 0 ? '📈' : '📉'}</div>
          <div class="stat-value">${diffVal == null ? '-' : (diffVal > 0 ? '+' : '') + diffVal}</div>
          <div class="stat-label">Son Deneme Artışı</div>
        </div>
        <div class="stat-card">
          <div class="stat-icon blue">🏆</div>
          <div class="stat-value">${classRank ? `${classRank.rank}/${classRank.classSize}` : '-'}</div>
          <div class="stat-label">Sınıf İçi Sıralama</div>
        </div>
      `;
    }

    function renderSubjectRadar(last, classAverages) {
      const canvas = document.getElementById('subject-radar-chart');
      if (!canvas) return;
      if (radarChart) { radarChart.destroy(); radarChart = null; }
      canvas.closest('.chart-box').innerHTML = '<canvas id="subject-radar-chart"></canvas>';
      const freshCanvas = document.getElementById('subject-radar-chart');
      if (!last || !last.subjects || Object.keys(last.subjects).length === 0) {
        freshCanvas.closest('.chart-box').innerHTML = '<p class="text-muted">Grafik için deneme sonucu gerekir.</p>';
        return;
      }
      const keys = Object.keys(last.subjects);
      radarChart = new Chart(freshCanvas, {
        type: 'radar',
        data: {
          labels: keys.map(k => subjectName(k)),
          datasets: [
            { label: 'Netleri', data: keys.map(k => (last.subjects[k] && last.subjects[k].net) || 0), borderColor: '#0D9488', backgroundColor: 'rgba(20,184,166,0.2)', borderWidth: 2, pointBackgroundColor: '#0D9488', pointRadius: 4 },
            { label: 'Sınıf Ortalaması', data: keys.map(k => (classAverages && classAverages[k] != null) ? classAverages[k] : 0), borderColor: '#F59E0B', backgroundColor: 'rgba(245,158,11,0.08)', borderWidth: 2, borderDash: [5, 5], pointBackgroundColor: '#F59E0B', pointRadius: 3 },
          ],
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          plugins: { legend: { labels: { color: '#94a3b8', usePointStyle: true, padding: 16 } } },
          scales: { r: { angleLines: { color: 'rgba(255,255,255,0.08)' }, grid: { color: 'rgba(255,255,255,0.08)' }, pointLabels: { color: '#94a3b8', font: { size: 11 } }, ticks: { color: '#64748b', backdropColor: 'transparent' }, suggestedMin: 0 } },
        },
      });
    }

    function renderNetAreaChart(netTrend) {
      const canvas = document.getElementById('net-area-chart');
      if (!canvas) return;
      if (areaChart) { areaChart.destroy(); areaChart = null; }
      canvas.closest('.chart-box').innerHTML = '<canvas id="net-area-chart"></canvas>';
      const freshCanvas = document.getElementById('net-area-chart');
      if (!netTrend || netTrend.length < 2) {
        freshCanvas.closest('.chart-box').innerHTML = '<p class="text-muted">Grafik için en az 2 deneme sonucu gerekir.</p>';
        return;
      }
      const ctx = freshCanvas.getContext('2d');
      const gradient = ctx.createLinearGradient(0, 0, 0, 260);
      gradient.addColorStop(0, 'rgba(20,184,166,0.4)');
      gradient.addColorStop(1, 'rgba(20,184,166,0.02)');
      areaChart = new Chart(freshCanvas, {
        type: 'line',
        data: {
          labels: netTrend.map(t => t.examName),
          datasets: [{
            label: 'Toplam Net', data: netTrend.map(t => t.totalNet),
            borderColor: '#0D9488', backgroundColor: gradient, borderWidth: 3, fill: true, tension: 0.4,
            pointRadius: 4, pointHoverRadius: 6, pointBackgroundColor: '#0D9488',
          }],
        },
        options: chartDefaults(),
      });
    }

    function renderSubjectProgress(last) {
      const el = document.getElementById('subject-progress');
      if (!last || !last.subjects || Object.keys(last.subjects).length === 0) {
        el.innerHTML = '<p class="text-muted">Henüz veri yok.</p>';
        return;
      }
      el.innerHTML = Object.entries(last.subjects).map(([key, s]) => {
        const q = (typeof getSubjectQuestionCount === 'function') ? getSubjectQuestionCount(key, s) : 20;
        const pct = Math.max(0, Math.min(100, Math.round(((s.net || 0) / q) * 100)));
        const color = pct < 50 ? '#EF4444' : pct < 70 ? '#F59E0B' : '#10b981';
        return `<div class="subject-progress-row">
          <span class="sp-name">${subjectName(key)}</span>
          <div class="sp-track"><div class="sp-fill" style="width:${pct}%;background:${color}"></div></div>
          <span class="sp-value">%${pct}</span>
        </div>`;
      }).join('');
    }

    function showPage(page) {
      if (window.NavHistory) NavHistory.record(page);
      document.querySelectorAll('.nav-item[data-page]').forEach(item => item.classList.toggle('active', item.dataset.page === page));
      document.querySelectorAll('.mobile-nav-item[data-page]').forEach(item => item.classList.toggle('active', item.dataset.page === page));
      document.querySelectorAll('.page-section').forEach(s => s.classList.remove('active'));
      const pageSectionEl = document.getElementById(`page-${page}`);
      if (pageSectionEl) pageSectionEl.classList.add('active');
      const titles = {
        dashboard: ['Ana Sayfa', 'Kontrol Merkezi'],
        analytics: ['Analizler', 'Konu Analizi & Sınıf Ortalamaları'],
        exams: ['Denemeler', 'Deneme Sonuçları'],
        settings: ['Ayarlar', 'Hesap & Güvenlik'],
      };
      const [title, subtitle] = titles[page] || [page, ''];
      document.getElementById('page-title').firstChild.textContent = title + ' ';
      document.getElementById('page-subtitle').textContent = subtitle;
      const sidebarEl = document.querySelector('.sidebar');
      const overlayEl = document.querySelector('.sidebar-overlay');
      if (sidebarEl) sidebarEl.classList.remove('open');
      if (overlayEl) overlayEl.classList.remove('active');
    }

    function setupNav() {
      if (window.NavHistory) NavHistory.init((p) => showPage(p), 'dashboard');
      document.querySelectorAll('.nav-item[data-page]').forEach(item => item.addEventListener('click', () => showPage(item.dataset.page)));
      document.querySelectorAll('.mobile-nav-item[data-page]').forEach(item => item.addEventListener('click', () => showPage(item.dataset.page)));
      const toggle = document.getElementById('menu-toggle');
      const sidebar = document.querySelector('.sidebar');
      const overlay = document.querySelector('.sidebar-overlay');
      if (toggle) toggle.addEventListener('click', () => { if (sidebar) sidebar.classList.toggle('open'); if (overlay) overlay.classList.toggle('active'); });
      if (overlay) overlay.addEventListener('click', () => { if (sidebar) sidebar.classList.remove('open'); overlay.classList.remove('active'); });

      // Çocuk sekmeleri innerHTML ile sonradan eklendiği için inline onclick
      // yerine delege edilmiş dinleyici kullanılır - bazı yönetilen/okul
      // tabletlerinin tarayıcısı, sonradan eklenen HTML'e gömülü onclick
      // niteliklerini güvenlik amacıyla sessizce çalıştırmıyor.
      document.body.addEventListener('click', (e) => {
        const trigger = e.target.closest('[data-child-id]');
        if (!trigger) return;
        loadChild(Number(trigger.dataset.childId));
      });
    }

    function renderCompass(compass) {
      const el = document.getElementById('compass');
      if (!compass) { el.innerHTML = '<p class="text-muted">Henüz yeterli veri yok.</p>'; return; }
      const list = (items, emptyText, mapFn) => items.length
        ? `<ul class="q-tags">${items.map(mapFn).join('')}</ul>`
        : `<p class="text-muted" style="font-size:12px;margin-top:auto">${emptyText}</p>`;
      el.innerHTML = `
        <div class="compass-grid">
          <div class="quadrant q-nw" style="--q: var(--ep-sky)">
            <span class="q-dir">KUZEY-BATI</span>
            <h4 class="q-heading">Gelişim Alanları</h4>
            ${list(compass.developing, 'Henüz belirgin bir yükseliş yok', d => `<li>${subjectName(d.subjectKey)} <b>+${d.delta} net</b></li>`)}
          </div>
          <div class="quadrant q-ne" style="--q: var(--ep-success)">
            <span class="q-dir">KUZEY-DOĞU</span>
            <h4 class="q-heading">Güçlü Yönler</h4>
            ${list(compass.strong, 'Optik okuma sonucu geldiğinde burada görünür', s => `<li>${s.kazanim} <b>%${s.successRate}</b></li>`)}
          </div>
          <div class="quadrant q-sw" style="--q: var(--ep-rose)">
            <span class="q-dir">GÜNEY-BATI</span>
            <h4 class="q-heading">Öncelikli Çalışma</h4>
            ${list(compass.priority, 'Acil öncelik yok', p => `<li>${p.kazanim} <b>%${p.successRate}</b></li>`)}
          </div>
          <div class="quadrant q-se" style="--q: var(--ep-amber)">
            <span class="q-dir">GÜNEY-DOĞU</span>
            <h4 class="q-heading">Dikkat Gerekenler</h4>
            ${list(compass.attention, 'Dikkat gereken konu yok', a => `<li>${a.kazanim} <b>%${a.successRate}</b></li>`)}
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

    async function boot() {
      setupNav();
      const me = await fetch('/api/me').then(r => r.json());
      if (!me.authenticated || me.role !== 'parent') {
        window.location.href = '/login.html';
        return;
      }
      document.getElementById('header-sub').innerHTML = `<span class="sync-dot"></span><span>${me.displayName || ''}</span>`;
      document.getElementById('greeting-title').textContent = `👋 Hoş Geldiniz, ${me.displayName || 'Veli'}! 🧭`;
      document.getElementById('greeting-date').textContent = '📅 ' + new Date().toLocaleDateString('tr-TR', { day: 'numeric', month: 'long', year: 'numeric' });

      const overview = await fetch('/api/parent/overview').then(r => r.json());
      if (overview.error && !(overview.children && overview.children.length)) {
        document.getElementById('greeting-title').textContent = overview.error;
        return;
      }

      children = overview.children;
      if (children.length > 1) {
        document.getElementById('children-card').style.display = '';
        renderChildTabs();
      }
      try {
        const od = await fetch('/api/parent/assignments?ozet=1').then(r => r.json());
        allAssignments = Array.isArray(od) ? od : (od.odevler || []);
        assignmentSummaries = (od && od.ozet) || {};
      } catch (e) {
        allAssignments = [];
        assignmentSummaries = {};
      }
      await loadChild(children[0].id);
    }

    // Ödev durumu Ödev Takip ile aynı kuraldan gelir (sunucu: odev_takip.py).
    const VELI_ODEV_DURUM = {
      tam: ['is-tam', '✓', 'Yaptı'],
      kismi: ['is-kismi', '◐', 'Eksik yaptı'],
      yapmadi: ['is-yapmadi', '✗', 'Yapmadı'],
      muaf: ['is-muaf', '–', 'Muaf'],
      bekliyor: ['is-bekliyor', '⏳', 'Süresi devam ediyor'],
    };

    function veliTarih(iso) {
      if (!iso) return '';
      const s = String(iso).slice(0, 10);
      return /^\d{4}-\d{2}-\d{2}$/.test(s) ? `${s.slice(8, 10)}.${s.slice(5, 7)}.${s.slice(0, 4)}` : s;
    }

    function veliOdevSatiri(a) {
      let [cls, simge, ad] = VELI_ODEV_DURUM[a.durum] || VELI_ODEV_DURUM.bekliyor;
      const kontrol = a.type === 'checklist';
      if (kontrol && a.durum === 'bekliyor') ad = 'Öğretmen kontrol edecek';
      const ayrinti = [];
      if (a.subject) ayrinti.push(escapeHtml(a.subject));
      const son = a.dueDate || a.sonGun;
      if (son) ayrinti.push(`${a.dueDate ? 'Son tarih' : 'Değerlendirme'}: ${escapeHtml(veliTarih(son))}`);
      if (!kontrol && a.totalQuestions) ayrinti.push(`${a.answered}/${a.totalQuestions} soru`);
      if (a.accuracy != null) ayrinti.push(`başarı %${a.accuracy}`);
      return `
        <div class="veli-odev">
          <div class="veli-odev-ad">
            <b>${escapeHtml(a.title)}</b>
            ${ayrinti.length ? `<div class="text-muted veli-odev-alt">${ayrinti.join(' · ')}</div>` : ''}
            ${a.note ? `<div class="veli-odev-not">✎ Öğretmen notu: ${escapeHtml(a.note)}</div>` : ''}
          </div>
          <span class="veli-odev-durum ${cls}"><span aria-hidden="true">${simge}</span> ${ad}${a.gec ? ' · ⏰ geç' : ''}</span>
        </div>`;
    }

    function renderAssignmentsSummary(studentId) {
      const el = document.getElementById('assignments-summary');
      if (!el) return;
      const mine = (allAssignments || []).filter(a => a.studentId === studentId);
      if (!mine.length) {
        el.innerHTML = '<p class="text-muted">Şu an aktif bir ödev yok.</p>';
        return;
      }
      const oz = assignmentSummaries[String(studentId)];
      const ust = oz ? `
        <div class="veli-odev-ozet">
          <div class="veli-odev-oran">
            <div class="text-muted" style="font-size:12px">Ödev yapma oranı</div>
            <div class="veli-odev-oran-deger">${oz.oran == null ? '–' : '%' + oz.oran}</div>
          </div>
          <div class="veli-odev-sayilar">
            <span class="veli-odev-durum is-tam">✓ ${oz.tam} yaptı</span>
            <span class="veli-odev-durum is-kismi">◐ ${oz.kismi} eksik</span>
            <span class="veli-odev-durum is-yapmadi">✗ ${oz.yapmadi} yapmadı</span>
            ${oz.gec ? `<span class="veli-odev-durum is-bekliyor">⏰ ${oz.gec} geç</span>` : ''}
            ${oz.bekliyor ? `<span class="veli-odev-durum is-bekliyor">⏳ ${oz.bekliyor} devam ediyor</span>` : ''}
          </div>
        </div>
        <p class="text-muted" style="font-size:11.5px;margin:6px 0 4px">Eksik yapılan ödev yarım sayılır; süresi dolmamış ve muaf ödevler orana katılmaz.${oz.basari != null ? ` Cevaplanan sorularda ortalama başarı %${oz.basari}.` : ''}</p>` : '';
      const LIMIT = 8;
      const gosterilen = assignmentsShowAll ? mine : mine.slice(0, LIMIT);
      el.innerHTML = ust + gosterilen.map(veliOdevSatiri).join('')
        + (mine.length > LIMIT ? `<button type="button" class="btn btn-secondary btn-sm" style="margin-top:8px" id="veli-odev-hepsi">${assignmentsShowAll ? 'Daha az göster' : `Tüm ödevleri göster (${mine.length})`}</button>` : '');
      const btn = document.getElementById('veli-odev-hepsi');
      if (btn) btn.addEventListener('click', () => { assignmentsShowAll = !assignmentsShowAll; renderAssignmentsSummary(studentId); });
    }

    function renderChildTabs() {
      const el = document.getElementById('child-tabs');
      el.innerHTML = children.map(c =>
        `<button class="child-tab${c.id === activeChildId ? ' active' : ''}" data-child-id="${c.id}">${c.firstName} ${c.lastName}</button>`
      ).join('');
    }

    async function loadChild(studentId) {
      activeChildId = studentId;
      if (children.length > 1) renderChildTabs();

      const data = await fetch(`/api/parent/child/${studentId}`).then(r => r.json());
      if (data.error) {
        document.getElementById('greeting-title').textContent = data.error;
        return;
      }

      const s = data.student;
      if (typeof setSubjectGradeContext === 'function') setSubjectGradeContext(s.className || s.class_name || null); // 5-7: Sosyal Bilgiler
      // Genel Deneme (Kazanım Denemesi/OMR HARİÇ) - özet kartları/radar/ders
      // ilerlemesi karışmasın diye sunucunun ayrı döndürdüğü generalResults
      // kullanılır (bkz. Faz 1: Genel Deneme/Kazanım Denemesi ayrımı).
      const generalResults = data.generalResults || data.results;
      const last = generalResults[0];
      const prev = generalResults[1];
      const diffVal = (last && prev) ? Math.round((last.totalNet - prev.totalNet) * 100) / 100 : null;
      renderScorecards(last, diffVal, data.classRank);

      document.getElementById('summary').innerHTML = `
        <div class="summary-tile"><div class="label">Ad Soyad</div><div class="value">${s.firstName} ${s.lastName}</div></div>
        <div class="summary-tile"><div class="label">Sınıf</div><div class="value">${s.className || '-'}</div></div>
        <div class="summary-tile"><div class="label">En Güçlü Ders</div><div class="value">${data.strongestSubject ? subjectName(data.strongestSubject) : '-'}</div></div>
        <div class="summary-tile"><div class="label">Geliştirilmesi Gereken Ders</div><div class="value">${data.weakestSubject ? subjectName(data.weakestSubject) : '-'}</div></div>
      `;

      renderAssignmentsSummary(studentId);
      renderCompass(data.compass);
      renderScoreHero(data.scoreBreakdown);
      renderScoreRadar(data.scoreBreakdown);
      renderBadges(data.badges);
      renderSubjectRadar(last, data.classSubjectAverages);
      renderNetAreaChart(data.netTrend);
      renderSubjectProgress(last);
      renderErrorMemory(data.errorMemory);
      renderStudyPlanCard(data.latestExamTopicStats);

      renderExamResultsList(data.results, data.masteryTrend);

      const topicCard = document.getElementById('topic-card');
      if (data.latestExamTopicStats && data.latestExamTopicStats.length) {
        topicCard.style.display = '';
        let th = '<div class="table-wrapper"><table class="simple-table"><tr><th>Konu</th><th>Başarı %</th><th>D/Y/B</th></tr>';
        data.latestExamTopicStats.slice(0, 10).forEach(t => {
          th += `<tr><td>${t.kazanim}</td><td>${t.successRate}%</td><td>${t.correct}/${t.wrong}/${t.blank}</td></tr>`;
        });
        th += '</table></div>';
        document.getElementById('topic-stats').innerHTML = th;
      } else {
        topicCard.style.display = 'none';
      }

      let cHtml = '<div class="table-wrapper"><table class="simple-table"><tr><th>Sınıf</th><th>Öğrenci Sayısı</th><th>Ortalama Net</th></tr>';
      data.classAverages.forEach(c => {
        cHtml += `<tr><td>${c.className}${c.className === s.className ? ' (Öğrencinizin Sınıfı)' : ''}</td><td>${c.studentCount}</td><td class="badge-net">${c.avgNet}</td></tr>`;
      });
      cHtml += '</table></div>';
      document.getElementById('class-averages').innerHTML = cHtml;
    }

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
