// Tarayıcı/Android "geri" tuşu desteği: uygulama içi sayfa geçişlerini
// history'ye yazar, geri tuşu bir önceki uygulama sayfasına döner
// (önceden tüm sayfa geçişleri tek girişte kaldığı için geri tuşu doğrudan
// giriş sayfasına atıyordu).
window.NavHistory = (function () {
  let showFn = null;
  let popping = false;
  let seq = 0;
  const dataById = new Map();

  function buildUrl(page, data) {
    try {
      const u = new URL(window.location.href);
      if (!u.pathname.endsWith('/index.html') && u.pathname !== '/') return '';
      u.searchParams.delete('islem');
      if (page === 'kokpit') {
        u.searchParams.delete('page');
        u.searchParams.delete('studentId');
        u.searchParams.delete('examId');
        u.searchParams.delete('className');
        ['okul', 'seviye', 'donem', 'bas', 'bit', 'sube'].forEach((k) => {
          if (data && data[k] != null && data[k] !== '') u.searchParams.set(k, String(data[k]));
          else if (data && Object.prototype.hasOwnProperty.call(data, k)) u.searchParams.delete(k);
        });
        const h = (data && data.kokpitHash != null) ? String(data.kokpitHash).replace(/^#\/?/, '') : u.hash.replace(/^#\/?/, '');
        u.hash = h ? '#' + h : '';
        return u.pathname + u.search + u.hash;
      }
      // Yönetim paneli SPA sayfalarında kokpit filtrelerini ve hash'ini temizle
      ['okul', 'seviye', 'donem', 'bas', 'bit', 'sube'].forEach((k) => u.searchParams.delete(k));
      u.hash = '';
      if (page && page !== 'dashboard') u.searchParams.set('page', page);
      else u.searchParams.delete('page');
      if (page === 'student-profile' && data && data.studentId) u.searchParams.set('studentId', String(data.studentId));
      else u.searchParams.delete('studentId');
      if (page === 'exam-detail' && data && data.examId) u.searchParams.set('examId', String(data.examId));
      else u.searchParams.delete('examId');
      if (page === 'class-detail' && data && data.className) u.searchParams.set('className', String(data.className));
      else u.searchParams.delete('className');
      return u.pathname + u.search;
    } catch (e) {
      return '';
    }
  }

  function record(page, data) {
    if (popping || !page) return;
    const id = ++seq;
    dataById.set(id, data || {});
    const cur = history.state;
    const viewKey = page === 'kokpit' ? `kokpit:${(data && data.kokpitHash) || ''}:${(data && data.seviye) || ''}` : page;
    const state = { eduPage: page, viewKey, id };
    const url = buildUrl(page, data);
    try {
      if (!cur || !cur.eduPage || cur.viewKey === viewKey) history.replaceState(state, '', url || undefined);
      else history.pushState(state, '', url || undefined);
    } catch (e) { /* history erişilemezse sessizce geç */ }
  }

  function init(fn, rootPage) {
    showFn = fn;
    if (rootPage) record(rootPage);
    window.addEventListener('popstate', (ev) => {
      const st = ev.state;
      if (!st || !st.eduPage || !showFn) return;
      popping = true;
      Promise.resolve(showFn(st.eduPage, dataById.get(st.id) || {}))
        .catch(() => {})
        .finally(() => { popping = false; });
    });
  }

  return { record, init };
})();
