---
trigger: model_decision
description: EduPusula 6. ve 8. sınıf LGS/MEB kazanımlarına uygun, görsel destekli (SVG/PNG) ve Python ile doğrulanmış matematik soru paketi (paket.json, cikti.json, kontrol_raporu.json, onizleme.html) üretim kuralları.
---

# EduPusula Matematik Soru Paketi Üretim Kuralları

Bu kural, 6. ve 8. sınıf LGS/MEB kazanımlarına uygun, görsel destekli, Python ile doğrulanmış ve doğrudan EduPusula soru havuzuna aktarılabilecek soru paketleri üretmek için kullanılır.

## 1. Klasör ve Dosya Yapısı

Her üretim isteğinde proje/kuyruk dizini altında `paket_YYYYAAGG_SSDDSS/` klasörü oluşturulur ve içinde şu dosyalar eksiksiz yer alır:

- `paket.json`: Paket metaverisi ve soru görev listesi
- `cikti.json`: Üretilen sorular, şıklar, çözümler ve gömülü `ozgun_svg` kodları
- `kontrol_raporu.json`: Doğrulama sonuçları ve şık dağılımı
- `onizleme.html`: Tüm soruların, görsellerin, açılır çözümlerin ve cevap anahtarının yer aldığı tarayıcı önizlemesi
- `onizleme/soru-01.svg` ... `soru-NN.svg`: Her sorunun ayrı SVG dosyası
- `onizleme/soru-01.png` ... `soru-NN.png`: Her SVG'nin `820x460` boyutunda PNG çıktısı

## 2. Zorunlu JSON Şemaları

### `paket.json`
```json
{
  "paket_id": "paket_YYYYAAGG_SSDDSS",
  "olusturma": "ISO-8601 UTC zaman damgası",
  "mod": "benzer",
  "gorsel_tercihi": "otomatik",
  "ek_yonerge": "Kazanım, zorluk dağılımı ve özgünlük özeti",
  "tur": "soru",
  "sorular": [
    {
      "sira": 1,
      "orijinal_question_id": null,
      "orijinal_display_id": null,
      "gorsel_dosya": null,
      "ocr_text": "Kaynak: X. sınıf özgün soru – <kazanim_adi> (<zorluk>)",
      "ders_kisaltma": "MAT",
      "ders": "Matematik",
      "sinif_duzeyi": 6,
      "konu_id": "6.K06",
      "konu_adi": "Konu Adı",
      "kazanim_kodu": "MAT.6.1.7",
      "kazanim_adi": "Kazanım tam metni",
      "zorluk_derecesi": "Kolay | Orta | Zor",
      "dogru_cevap": null
    }
  ]
}
```

### `cikti.json`
```json
{
  "paket_id": "paket_YYYYAAGG_SSDDSS",
  "motor": "cli:antigravity",
  "sorular": [
    {
      "sira": 1,
      "orijinal_question_id": null,
      "govde": "Soru bağlamı...\n\n**Buna göre ...?**",
      "secenekler": { "A": "...", "B": "...", "C": "...", "D": "..." },
      "dogru_cevap": "A | B | C | D",
      "cozum": "Adım adım LaTeX destekli net çözüm.",
      "zorluk_derecesi": "Kolay | Orta | Zor",
      "sekil": {
        "var": true,
        "tur": "sahne",
        "tarif": "Görselin kısa betimlemesi",
        "veri": {
          "tur": "ozgun_svg",
          "baslik": "",
          "svg_kodu": "<svg ...>...</svg>"
        },
        "svg": null
      },
      "gorsel_sayim": {},
      "donusum_yontemi": "gunluk_hayat",
      "sahne": "kisa_snake_case_sahne_adi",
      "gorsel_aciklama": "Çeldiricilerin hangi öğrenci hatalarından türetildiğinin açıklaması.",
      "kalite_puani": 92,
      "kontrol_sonucu": "Cevap bağımsız çözüm + Python ile doğrulandı; görsel–metin tutarlı."
    }
  ]
}
```

### `kontrol_raporu.json`
```json
{
  "paket_id": "paket_YYYYAAGG_SSDDSS",
  "cevap_dagilimi": { "A": 5, "B": 5, "C": 5, "D": 5 },
  "not": "Tüm sorular Python ile bağımsız olarak doğrulandı.",
  "sorular": [
    {
      "sira": 1,
      "durum": "TAMAM",
      "hatalar": [],
      "uyarilar": [],
      "govde_kelime": 28
    }
  ]
}
```

## 3. Pedagojik ve Matematiksel Kalite Kuralları

- **Tam Özgünlük:** Telifli kaynaklardan kopya çekme; her soruyu farklı bir gerçek yaşam senaryosuyla (alışveriş, ulaşım, bütçe, tarım, enerji, spor, teknoloji vb.) kurgula.
- **Zorluk Dengesi:** Aksi belirtilmedikçe soruları `Kolay` / `Orta` / `Zor` seviyelerine dengeli dağıt (örneğin 20 soruda 7 Kolay, 7 Orta, 6 Zor).
- **Şık Dengesi:** Doğru cevaplar A, B, C, D şıklarına eşit (veya en fazla ±1 farkla) dağıtılmalıdır. Bir soruda aynı değere sahip iki şık bulunamaz.
- **Anlamlı Çeldiriciler:** Yanlış şıkları rastgele değil, öğrencilerin sık yaptığı gerçek işlem hatalarından (kalan yerine bütünü almak, yüzdeyi yanlış basamaklamak, birim çevirmeyi unutmak vb.) türet ve bunu `gorsel_aciklama` alanında belirt.
- **Soru Kökü Biçimi:** Soru kökü metinden boş bir satırla ayrılmalı ve kalın (`**Buna göre ...?**`) yazılmalıdır. Matematik ifadelerinde LaTeX (`$...$`) kullan.

## 4. SVG Görsel Tasarım Standartları

- **Boyut ve Çerçeve:** Tüm SVG'ler `viewBox="0 0 820 460" width="820" height="460"` ölçüsünde olmalı, beyaz dış zemin üzerine pastel tonlu yuvarlatılmış bir ana kart (`rx="24"`) içermelidir.
- **Font ve Okunabilirlik:** `font-family="DejaVu Sans, Segoe UI, Arial, sans-serif"` kullan. Türkçe karakterlerin (`ç, ğ, ı, İ, ö, ş, ü`) sorunsuz görünmesini sağla.
- **Taşma ve Çakışma Kontrolü:** Metinler kutu sınırlarından taşmamalı, yan yana etiketler üst üste binmemelidir. Her SVG'yi PNG'ye çevirdikten sonra görsel olarak kontrol et; taşma varsa font boyutunu veya kutu genişliğini düzelt.
- **Görsel–Metin Tutarlılığı:** Görseldeki her sayı, birim, kesir ve yüzde bilgisi soru gövdesindeki verilerle birebir örtüşmeli; ancak sorunun cevabını görselde açıkça vermemelidir (`?` ile göster).

## 5. Zorunlu Doğrulama ve Yerel İş Akışı

Dosyaları sonlandırmadan önce sırasıyla şu adımları çalıştır:

1. **Python Doğrulaması:** Her sorunun hesabını `fractions.Fraction` veya `decimal.Decimal` kullanarak bağımsız bir Python betiğiyle doğrula (`assert` ile kontrol et). `float` yuvarlama hatalarına izin verme.
2. **Şema ve Dağılım Kontrolü:** Şık benzersizliğini, cevap dağılımını, JSON geçerliliğini ve tüm SVG/PNG dosyalarının eksiksiz üretildiğini doğrula.
3. **Proje Doğrulayıcısı (Varsa):** Çalışma dizininde EduPusula doğrulayıcı betiği (ör. `shared/*.ts` veya yerel CLI doğrulama komutu) ve taksonomi dosyası bulunuyorsa bunları çalıştırıp `konu_id` ve `kazanim_kodu` alanlarını taksonomiyle eşleştir.
4. **Önizleme Üretimi:** `onizleme.html` dosyasını oluştur ve kullanıcıya özet rapor (soru sayısı, zorluk dağılımı, şık dağılımı, doğrulama durumu) sun.
