# EduPusula

Ortaokul (5–8. sınıf, LGS) deneme ve ödev takip sitesi. Canlı: edupusula.com.

## Dal akışı

- İlk değişiklikten önce `git branch --show-current` ile dalı kontrol et.
- `develop`'tan `feature/*` veya `fix/*` aç. `main` üzerinde doğrudan çalışma.
- Sıra: yerel test → `develop` → staging → kullanıcı onayı → `main` → production.
- Acil hata: `main`'den `hotfix/*` aç; düzeltmeyi `main` ve `develop`'a al.
- Dikkat: her commit, `main` dahil, hook ile otomatik push edilir.

## Deploy

- Staging: `deploy_staging.bat` (`develop`, staging.edupusula.com). Servis kapalıysa elle başlat.
- Production: `deploy_vm.bat` (`main`). Yalnızca kullanıcı onayıyla çalıştır.
- Cloudflare tünelini yerel bilgisayarda çalıştırma.

## Büyük işler

- Mimari veya çok aşamalı işte sıra: analiz → rapor → plan → onay → kod.
- Küçük düzeltmede bu süreç gerekmez.

## Kod kuralları

- `.gitignore` tüm `*.py` dosyalarını dışlar. Yeni backend dosyasını ve testini beyaz listeye ekle.
- Yeni js/css bağlantısına elle `?v=` koyma; `server.py` kendisi ekler.
- Rol bazlı menü kısıtlamasını hem `.nav-item` hem `.mobile-nav-item` için yap.
- Kapsam yalnızca ortaokul. Lise, TYT ve AYT ekleme.

## Veri güvenliği

- Admin verisi tarayıcıdan (IndexedDB) sunucuya senkronlanır; boş cihaz veriyi silebilir.
- `/api/admin/sync` güvenlik kilidini kaldırma ve `force` ile aşma.
- Veritabanı, anahtar dosyaları ve öğrenci verisi (`*.csv`, `uploads/`) commit edilmez.

## Soru üretimi

- Tek geçerli kaynak `edupusula-soru-donusturme` skill'idir.
- `.agents/` altındaki kurallarla çelişirse skill geçerlidir.
