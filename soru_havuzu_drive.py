"""
Drive Soru Havuzu entegrasyonu (2. Adim - edupusula-drive-entegrasyon-prompt.md).

EduPusula Soru Merkezi (ayri, local masaustu uygulamasi - bkz. 1. Adim,
edupusula-soru-merkezi-prompt.md) ogretmenlerin kestigi/etiketledigi sorulari
ortak bir Google Sheets index + Drive gorsel havuzuna YAZAR. Bu modul o
havuzu SADECE OKUR - hicbir yazma islemi yapmaz.

Servis hesabi anahtari repo'ya COMMIT EDILMEZ (bkz. .gitignore) - sunucuda
proje kokunde soru-havuzu-service-account.json olarak beklenir (ayni
firebase-adminsdk-key.json deseni). Yoksa (orn. yerel gelistirme veya henuz
kurulmamis) Drive havuzu sessizce devre disi kalir, sadece native question_bank
sorulari kullanilir (bkz. bolum 7 - hata/kullanilabilirlik senaryolari).
"""

import json
import os
import sys
import threading
import time

SHEET_ID = os.environ.get("SORU_HAVUZU_SHEET_ID")
CACHE_TTL_SECONDS = int(os.environ.get("SORU_HAVUZU_CACHE_TTL_SECONDS", "300"))
# Sheets okunamazsa son basarili liste en fazla bu kadar kullanilir. Daha
# eskiyse havuz BOS doner (yerel sorular calismaya devam eder): silinen ya da
# Pasif yapilan sorular saatlerce ogretmene gorunmesin.
MAX_STALE_SECONDS = int(os.environ.get("SORU_HAVUZU_MAX_STALE_SECONDS", "10800"))
# Sheets/Drive cagrilari icin ag zaman asimi: asili kalan bir istek _cache_lock'u
# tutup tum havuz isteklerini kilitlemesin.
HTTP_TIMEOUT_SECONDS = int(os.environ.get("SORU_HAVUZU_HTTP_TIMEOUT_SECONDS", "30"))
# Servis baslatma hatasi kalici degil: bu sure sonra yeniden denenir.
INIT_RETRY_SECONDS = 300


def _log(msg):
    """Gunicorn/systemd altinda stdout tamponlanir ve print() mesajlari
    gunluge hic dusmeyebilir (2026-11-30: havuz saatlerce eski listeyi
    gosterdi, hata gorunmedi). stderr + flush ile journalctl'de hemen gorunur."""
    print(f"[soru-havuzu-drive] {msg}", file=sys.stderr, flush=True)
SERVICE_ACCOUNT_KEY_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "soru-havuzu-service-account.json"
)
# Sartname bolum 17 (edupusula-soru-merkezi-prompt.md) - Sheets'teki gercek
# kolon sirasiyla BIREBIR eslesmeli.
SHEET_RANGE = "Sorular!A:Q"
# Soru Merkezi'nin baski kartlari (JSON). R:W (buyuk soru_json) okunmasin diye
# ayri aralik; sutun henuz yoksa havuz baski karti olmadan calisir.
BASKI_RANGE = "Sorular!X:X"
SHEET_COLUMNS = [
    "soru_id", "display_id", "durum", "sinif_duzeyi", "ders",
    "konu_id", "konu_adi", "kazanim_kodu", "kazanim_adi",
    "zorluk_derecesi", "soru_turu", "dogru_cevap", "ocr_motoru",
    "drive_file_id", "yuklenme_tarihi", "yukleyen", "kaynak_pdf",
]

_sheets_service = None
_drive_service = None
# Sheets ve Drive icin AYRI basarisizlik bayraklari - biri coksa digeri
# gereksiz yere devre disi kalmasin (orn. Sheets kotasi dolsa bile gorsel
# proxy calismaya devam edebilmeli).
_sheets_init_failed = False
_drive_init_failed = False
_sheets_init_failed_at = 0.0
_drive_init_failed_at = 0.0
_cache_lock = threading.Lock()
_cache = {"data": None, "fetched_at": 0.0, "last_error": None, "last_error_at": None, "failures": 0}


def is_configured():
    """Servis hesabi anahtari VE Sheet ID ikisi de tanimliysa True - bkz.
    bolum 15.1 (Soru Merkezi tarafinda tanimlanan) tek seferlik on kosul."""
    return bool(SHEET_ID) and os.path.exists(SERVICE_ACCOUNT_KEY_PATH)


def _get_credentials():
    from google.oauth2 import service_account

    return service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_KEY_PATH,
        scopes=[
            "https://www.googleapis.com/auth/spreadsheets.readonly",
            "https://www.googleapis.com/auth/drive.readonly",
        ],
    )


def _build_service(api, version):
    """Zaman asimli HTTP ile Google istemcisi. google-auth-httplib2,
    google-api-python-client'in kendi bagimliligidir."""
    from googleapiclient.discovery import build

    try:
        import google_auth_httplib2
        import httplib2

        http = google_auth_httplib2.AuthorizedHttp(_get_credentials(), http=httplib2.Http(timeout=HTTP_TIMEOUT_SECONDS))
        return build(api, version, http=http, cache_discovery=False)
    except ImportError:
        return build(api, version, credentials=_get_credentials(), cache_discovery=False)


def _init_sheets_service():
    global _sheets_service, _sheets_init_failed, _sheets_init_failed_at
    if _sheets_service is not None:
        return _sheets_service
    if not is_configured():
        return None
    if _sheets_init_failed and time.time() - _sheets_init_failed_at < INIT_RETRY_SECONDS:
        return None
    try:
        _sheets_service = _build_service("sheets", "v4")
        _sheets_init_failed = False
        return _sheets_service
    except Exception as exc:
        _sheets_init_failed = True
        _sheets_init_failed_at = time.time()
        _log(f"Sheets servisi baslatilamadi ({INIT_RETRY_SECONDS} sn sonra yeniden denenecek): {exc!r}")
        return None


def _init_drive_service():
    global _drive_service, _drive_init_failed, _drive_init_failed_at
    if _drive_service is not None:
        return _drive_service
    if not is_configured():
        return None
    if _drive_init_failed and time.time() - _drive_init_failed_at < INIT_RETRY_SECONDS:
        return None
    try:
        _drive_service = _build_service("drive", "v3")
        _drive_init_failed = False
        return _drive_service
    except Exception as exc:
        _drive_init_failed = True
        _drive_init_failed_at = time.time()
        _log(f"Drive servisi baslatilamadi ({INIT_RETRY_SECONDS} sn sonra yeniden denenecek): {exc!r}")
        return None


def fetch_drive_image_bytes(file_id):
    """Bolum 4: bir sorunun gorselini service account ile Drive'dan indirir.
    Donen deger: (bytes, mime_type) ya da dosya yoksa/erisilemezse None -
    cagiran taraf (server.py'deki proxy endpoint) None durumunda 404
    dondurmeli. Bu fonksiyon HICBIR onbellekleme YAPMAZ - disk cache
    server.py tarafinda (bolum 4: 'performans icin backend'de de
    cache'lenir') yonetilir, boylece cache dizini/TTL'i backend'in genel
    dosya sunma konvansiyonuyla (UPLOADS_DIR) tutarli kalir."""
    service = _init_drive_service()
    if service is None:
        return None
    try:
        import io as _io

        from googleapiclient.http import MediaIoBaseDownload

        meta = service.files().get(fileId=file_id, fields="mimeType,name").execute()
        mime_type = meta.get("mimeType") or "application/octet-stream"

        buffer = _io.BytesIO()
        request = service.files().get_media(fileId=file_id)
        downloader = MediaIoBaseDownload(buffer, request)
        done = False
        while not done:
            _status, done = downloader.next_chunk()
        return buffer.getvalue(), mime_type
    except Exception as exc:
        global _drive_service
        _drive_service = None  # bozulmus baglanti bir sonraki istekte yeniden kurulsun
        _log(f"Gorsel indirilemedi (file_id={file_id}): {exc!r}")
        return None


def _row_to_dict(row):
    padded = list(row) + [""] * (len(SHEET_COLUMNS) - len(row))
    return {col: (val if val != "" else None) for col, val in zip(SHEET_COLUMNS, padded)}


def _fetch_all_from_sheets():
    service = _init_sheets_service()
    if service is None:
        raise RuntimeError("Sheets servisi kullanilamiyor (baslatma hatasi)")
    values = service.spreadsheets().values()
    baski = []
    try:
        result = values.batchGet(spreadsheetId=SHEET_ID, ranges=[SHEET_RANGE, BASKI_RANGE]).execute(num_retries=2)
        ranges = result.get("valueRanges", [])
        rows = ranges[0].get("values", []) if ranges else []
        baski = ranges[1].get("values", []) if len(ranges) > 1 else []
    except Exception as exc:
        # 400: X sutunu sayfada yok. Diger hatalar (ag, kota) eskisi gibi yukari gider.
        if getattr(getattr(exc, "resp", None), "status", None) not in (400, "400"):
            raise
        rows = values.get(spreadsheetId=SHEET_ID, range=SHEET_RANGE).execute(num_retries=2).get("values", [])
    out = []
    for i, r in enumerate(rows):
        if i == 0 or not r:  # ilk satir baslik
            continue
        item = _row_to_dict(r)
        item["baski"] = _parse_baski(baski[i][0] if i < len(baski) and baski[i] else None)
        out.append(item)
    return out


def _parse_baski(text):
    """X sutunu: {"g": [url, genislik, yukseklik], "d": [...] | null}. Bozuk ya da
    beklenmeyen deger yok sayilir (cikti normal gorselle alinir)."""
    if not text:
        return None
    try:
        data = json.loads(text)

        def kart(v):
            if v is None:
                return None
            url, w, h = v
            if not str(url).startswith("https://") or not (w > 0 and h > 0):
                raise ValueError("gecersiz kart")
            return {"url": url, "w": w, "h": h}

        genis = kart(data["g"])
        return {"genis": genis, "dar": kart(data.get("d"))} if genis else None
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def get_all_questions(force_refresh=False):
    """Sartname bolum 2: Sheets'in tamami TEK seferde cekilip kisa sureli
    (varsayilan 5 dakika, SORU_HAVUZU_CACHE_TTL_SECONDS ile ayarlanabilir)
    in-memory cache'de tutulur - sinif/konu/kazanim/zorluk filtrelemesi
    Sheets uzerinde degil, bu onbellek uzerinde cagiran kodda yapilir.
    Boylece akilli atama gibi tek istekte ogrenci basina ayri sorgu
    tetikleyen akislar (orn. 30 kisilik sinif) Sheets API kotasini
    doldurmaz - hepsi ayni 5 dakikalik pencerede TEK bir Sheets okumasini
    paylasir."""
    global _sheets_service
    if not is_configured():
        return []
    with _cache_lock:
        now = time.time()
        if not force_refresh and _cache["data"] is not None and (now - _cache["fetched_at"]) < CACHE_TTL_SECONDS:
            return _cache["data"]
        try:
            data = _fetch_all_from_sheets()
        except Exception as exc:
            # Bozulmus HTTP baglantisi tekrar tekrar ayni hatayi vermesin:
            # istemci bir sonraki denemede sifirdan kurulur.
            _sheets_service = None
            _cache["last_error"] = str(exc) or exc.__class__.__name__
            _cache["last_error_at"] = now
            _cache["failures"] += 1
            age = now - _cache["fetched_at"] if _cache["data"] is not None else None
            _log(f"Sheets okunamadi (ust uste {_cache['failures']}. hata, eldeki liste "
                 f"{'yok' if age is None else f'{int(age // 60)} dk once'}): {exc!r}")
            # Bolum 7: gecici bir erisim sorununda bir onceki basarili cekim
            # kullanilmaya devam edilir - ama en fazla MAX_STALE_SECONDS.
            # Daha eski bir liste silinmis/Pasif sorulari gostermeye devam
            # ederdi; o durumda havuz bos doner ve ogretmen uyari gorur.
            if age is not None and age <= MAX_STALE_SECONDS:
                return _cache["data"]
            return []
        if _cache["failures"]:
            _log(f"Sheets yeniden okunabildi ({_cache['failures']} hatadan sonra), {len(data)} soru")
        _cache["data"] = data
        _cache["fetched_at"] = now
        _cache["last_error"] = None
        _cache["last_error_at"] = None
        _cache["failures"] = 0
        return data


def get_status():
    """Bolum 7/9: cagiran kod (merge katmani), ogretmene 'Drive havuzuna su
    an ulasilamiyor' uyarisi gosterip gostermeyecegine bununla karar verir.
    age_seconds: kullanilan listenin yasi; stale: liste guncellenemiyor;
    expired: liste MAX_STALE_SECONDS'i astigi icin havuz bos donuyor."""
    with _cache_lock:
        now = time.time()
        has_data = _cache["data"] is not None
        age = int(now - _cache["fetched_at"]) if has_data else None
        stale = bool(_cache["last_error"])
        return {
            "configured": is_configured(),
            "last_fetch_at": _cache["fetched_at"] or None,
            "last_error": _cache["last_error"],
            "last_error_at": _cache["last_error_at"],
            "failures": _cache["failures"],
            "has_data": has_data,
            "age_seconds": age,
            "stale": stale,
            "expired": stale and (age is None or age > MAX_STALE_SECONDS),
            "max_stale_seconds": MAX_STALE_SECONDS,
        }


def invalidate_cache():
    """'Drive Havuzunu Yenile' butonu (bolum 2) - ogretmen az once Soru
    Merkezi'nden senkronize ettigi yeni sorulari hemen gormek isteyebilir."""
    global _sheets_service, _sheets_init_failed
    with _cache_lock:
        _cache["data"] = None
        _cache["fetched_at"] = 0.0
        _sheets_service = None
        _sheets_init_failed = False
