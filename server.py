"""
LGS Deneme Takip Sistemi - Yetkilendirmeli Sunucu
====================================================
Bu dosya eski basit statik dosya sunucusunun yerine geçer.

Ne değişti?
  - Artık gerçek bir giriş (kullanıcı adı + şifre) sistemi var.
  - 3 rol tanımlı: admin, teacher (öğretmen), parent (veli/öğrenci).
  - Öğretmen ve veli/öğrenci hesapları SADECE kendilerine ait veriyi
    görebilir; bu filtreleme SUNUCU tarafında yapılır (tarayıcı
    konsolundan bile aşılamaz).
  - Admin (siz) mevcut uygulamayı (index.html) aynen kullanmaya devam
    eder; verileriniz yine tarayıcınızda (IndexedDB) tutulur, ama
    "Ayarlar" sayfasındaki yeni "Sunucuya Yükle" butonuyla verinizi
    öğretmen/veli erişimi için sunucudaki veritabanına gönderirsiniz.

İlk çalıştırmada otomatik olarak "admin" / "admin123" hesabı oluşturulur.
Giriş yaptıktan sonra Ayarlar > Kullanıcılar bölümünden şifrenizi
değiştirebilir ve öğretmen / veli hesapları oluşturabilirsiniz.
"""

import os
import re
import sys
import io
import csv
import glob
import json
import time
import random
import socket
import sqlite3
import secrets
import base64
import zipfile
import difflib
import mimetypes
import traceback
import threading
import webbrowser
from datetime import datetime, timedelta
import collections
import deneme_sihirbazi
import odev_takip
from functools import wraps

# Konsolun kod sayfası UTF-8 olmayabilir (örn. Windows'ta chcp 65001
# çalıştırılmadan başlatılırsa); banner/log mesajlarındaki emoji ve Türkçe
# karakterler bu durumda print() sırasında UnicodeEncodeError ile sunucuyu
# başlamadan çökertebilir. Mümkünse stdout/stderr'i UTF-8'e zorla.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

try:
    from flask import Flask, request, jsonify, session, send_from_directory, redirect, g, Response
except ImportError:
    print("\n❌ 'flask' kütüphanesi kurulu değil.")
    print("   Lütfen şu komutu çalıştırıp tekrar deneyin:")
    print("   pip install flask\n")
    sys.exit(1)

from werkzeug.security import check_password_hash
from werkzeug.utils import secure_filename

try:
    from argon2 import PasswordHasher
    from argon2.exceptions import VerifyMismatchError, InvalidHash
except ImportError:
    print("\n❌ 'argon2-cffi' kütüphanesi kurulu değil.")
    print("   Lütfen şu komutu çalıştırıp tekrar deneyin:")
    print("   pip install argon2-cffi\n")
    sys.exit(1)

try:
    import pdf_question_extractor
except ImportError as exc:
    print(f"\n❌ Soru Havuzu PDF girişi için gerekli bir kütüphane kurulu değil ({exc}).")
    print("   Lütfen şu komutu çalıştırıp tekrar deneyin:")
    print("   pip install -r requirements.txt")
    print("   (Taranmış PDF'lerde OCR için ayrıca Tesseract-OCR programının da kurulu olması gerekir.)\n")
    sys.exit(1)

# AI destekli soru sınıflandırma (admin-panel-soru-havuzu-1.md) OPSİYONEL bir
# özellik - paket kurulu değilse ya da GEMINI_API_KEY ayarlanmamışsa sunucu
# ÇÖKMEMELİ, sadece o tek özellik (🤖 AI ile Sınıflandır butonu) devre dışı
# kalmalı. Bu yüzden pdf_question_extractor'ın aksine burada sys.exit YOK.
# Not (2026-09): Anthropic'ten Gemini'ye geçildi - Anthropic'te bakiye
# bitince özellik hiç fark edilmeden sessizce durmuştu (gerçek bir
# ücretsiz katmanı yoktu); Gemini'nin ücretsiz katmanı bu riski ortadan
# kaldırıyor.
try:
    from google import genai as gemini_sdk
    from google.genai import types as gemini_types
    from google.genai import errors as gemini_errors
    GEMINI_SDK_AVAILABLE = True
except ImportError:
    gemini_sdk = None
    gemini_types = None
    gemini_errors = None
    GEMINI_SDK_AVAILABLE = False

# Kamera OMR modulunun form (PDF+QR) ureteci - Gemini gibi opsiyonel: kurulu
# degilse sunucunun geri kalani calismaya devam eder, sadece
# /api/teacher/omr/* uclari acik bir hata doner (bkz. asagidaki route'lar).
try:
    import omr_form
    OMR_FORM_AVAILABLE = True
except ImportError:
    omr_form = None
    OMR_FORM_AVAILABLE = False
# OMR raporlari + PDF/Excel/CSV/TXT disa aktarma (omr_reports.py) da reportlab
# gerektirir - kurulu degilse sadece rapor ucu 503 doner, sunucu calisir.
try:
    import omr_reports
except ImportError:
    omr_reports = None
# omr_form yuklenemese bile (opsiyonel) test-tanimlama validasyonu (PDF
# uretimine ihtiyac duymuyor) calismaya devam etsin diye ayrica tutulur -
# tek gercek kaynak yine de omr_form.QUESTION_COUNT_MIN/MAX'tir.
OMR_QUESTION_COUNT_MIN = getattr(omr_form, "QUESTION_COUNT_MIN", 1)
OMR_QUESTION_COUNT_MAX = getattr(omr_form, "QUESTION_COUNT_MAX", 100)

# Kamera OMR goruntu isleme pipeline'i - opencv-python-headless/numpy zaten
# ZORUNLU bagimlilik (Soru Havuzu PDF kirpma icin de kullaniliyor), bu yuzden
# omr_form'un aksine burada opsiyonel-import YOK, pdf_question_extractor gibi
# dogrudan/zorunlu import edilir.
import omr_pipeline

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("EDUPUSULA_DB_PATH") or os.path.join(BASE_DIR, "yetki_veritabani.db")
SECRET_PATH = os.path.join(BASE_DIR, ".flask_secret_key")
UPLOADS_DIR = os.path.join(BASE_DIR, "uploads")
QUESTION_IMAGES_DIR = os.path.join(UPLOADS_DIR, "questions")
# Bolum 4: Drive'dan cekilen soru gorselleri burada onbekleklenir - ayni
# gorsele ikinci istekte artik Drive'a GIDILMEZ (bkz. api_drive_havuzu_image).
DRIVE_HAVUZU_CACHE_DIR = os.path.join(UPLOADS_DIR, "drive_havuzu_cache")
# Kamera OMR: ogretmenin telefonla cektigi ham form fotograflari - Faz 3'teki
# goruntu isleme pipeline'i bunlari isleyecek, o zamana kadar sadece saklanir.
OMR_SCANS_DIR = os.path.join(UPLOADS_DIR, "omr_scans")
PORT = int(os.environ.get("PORT", 8080))
_SERVER_STARTED_AT = datetime.now()

# development / staging / production - her checkout kendi ortamini
# EDUPUSULA_ENV ortam degiskeniyle bildirir (systemd servis dosyasinda
# Environment= ile ayarlanir). production disindaki ortamlarda karisikligi
# onlemek icin sayfalarin basina goze carpan bir seritli banner enjekte
# edilir - kodda dallanma yok, sadece gorsel isaret.
APP_ENV = os.environ.get("EDUPUSULA_ENV", "production")

app = Flask(__name__, static_folder=None)


# Cloudflare tarayici onbellek suresini (Browser Cache TTL) origin basligindan
# bagimsiz olarak ~4 saate cikariyor: yeni bir deploy'dan sonra kullanicilar
# saatlerce ESKI js/css dosyalarini goruyordu ("sert yenileme" bile yetmiyordu).
# HTML yanitlarinda js/css baglantilarina surec-baslangic surumu eklenir
# (?v=...) - her deploy/yeniden baslatmada URL degisir, eski onbellek atlanir.
_ASSET_VERSION = str(int(time.time()))
_ASSET_LINK_RE = re.compile(r'((?:src|href)=")((?:\./)?(?:js|css)/[^"?#]+\.(?:js|css))(")')


@app.after_request
def _version_static_assets(resp):
    try:
        if resp.status_code == 200 and resp.content_type and resp.content_type.startswith("text/html"):
            resp.direct_passthrough = False
            body = resp.get_data(as_text=True)
            new_body = _ASSET_LINK_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}?v={_ASSET_VERSION}{m.group(3)}", body)
            if new_body != body:
                resp.set_data(new_body)
    except Exception:
        pass
    return resp


_PW_CHANGE_ALLOWED = ("/api/login", "/api/logout", "/api/me", "/api/me/credentials", "/api/meta")


@app.before_request
def _enforce_password_change():
    # Gecici sifreyle (ogrenci hesaplari) giris yapmis kullanici sifresini
    # degistirmeden HICBIR veri ucunu kullanamaz - kontrol ON YUZE degil
    # sunucuya konur (frontend gizlemesine guvenilmez).
    if session.get("must_change_password") and request.path.startswith("/api/") \
            and request.path not in _PW_CHANGE_ALLOWED and not request.path.startswith("/api/register/"):
        return jsonify({"error": "Devam etmeden önce şifrenizi değiştirmeniz gerekiyor.",
                        "passwordChangeRequired": True}), 403


@app.after_request
def _inject_env_banner(resp):
    # KRITIK: /api/* yanitlari HICBIR sekilde (tarayici HTTP cache'i, PWA
    # service worker'i, aradaki bir proxy) cache'lenmemeli - hepsi oturuma/
    # okula (organization_id) gore degisir. Bir tarayicida art arda farkli
    # okul hesaplariyla giris yapildiginda (bkz. sw.js'deki ayni gerekce)
    # onceki hesabin yaniti servis edilebilirdi. Bu, o sinif hatanin ikinci,
    # sunucu tarafli savunma katmani.
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resp.headers["Pragma"] = "no-cache"
    if APP_ENV == "production":
        return resp
    if resp.content_type and resp.content_type.startswith("text/html"):
        banner = (
            f'<div id="edu-env-banner" style="position:fixed;top:0;left:0;right:0;z-index:999999;'
            f'background:#f59e0b;color:#1a1a1a;font:700 13px system-ui;'
            f'text-align:center;padding:4px 0;letter-spacing:.05em">'
            f'⚠️ {APP_ENV.upper()} ORTAMI — gercek veri degil</div>'
        )
        resp.direct_passthrough = False
        body = resp.get_data(as_text=True)
        if "<body" in body:
            resp.set_data(_insert_after_body_open(body, banner))
    return resp


def _insert_after_body_open(html, banner):
    idx = html.find("<body")
    if idx == -1:
        return html
    close_idx = html.find(">", idx)
    if close_idx == -1:
        return html
    insert_at = close_idx + 1
    return html[:insert_at] + banner + html[insert_at:]


@app.route("/api/meta")
def api_meta():
    return jsonify({"env": APP_ENV})


# ============================================================
# Şifre güvenliği: Argon2 (yeni) + eski werkzeug/pbkdf2 hash'lerine geriye
# dönük destek. Var olan kullanıcılar şifrelerini kaybetmez; bir sonraki
# başarılı girişlerinde hash'leri sessizce Argon2'ye yükseltilir.
# ============================================================

# 2026-11-10: varsayilan (m=64MiB, t=3, p=4) VM'de (e2-small, 2 vCPU) ~194ms/hash
# idi - bir sinif ayni anda giris/ilk sifre degistirme yapinca kuyruk olusuyordu.
# OWASP'in Argon2id onerisi (m=19MiB, t=2, p=1). Eski hash'ler kendi
# parametreleriyle dogrulanmaya devam eder (parametre hash'in icinde).
_argon2_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)


def hash_password(password):
    return _argon2_hasher.hash(password)


# Gecici (4 haneli okul numarasi) sifreler icin HAFIF Argon2 (~4ms, varsayilan
# ~30-100ms). Gecici sifre zaten numaranin kendisi - agir parametre guvenlik
# kazandirmaz, yalniz toplu hesap acmayi/sifirlamayi dakikalarca surduruyordu
# (2026-11-10). verify_password her parametreyle dogrular; ogrenci ilk giriste
# sifresini degistirmek zorunda oldugundan kalici sifresi varsayilanla saklanir.
_argon2_temp_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)


def hash_temp_password(password):
    return _argon2_temp_hasher.hash(password)


def verify_password(stored_hash, password):
    """(doğru_mu, yeniden_hash_gerekli_mi) döner. Eski pbkdf2 hash'i doğru
    şifreyle eşleşirse ikinci değer True olur - çağıran taraf hash'i
    Argon2 ile güncelleyip veritabanına yazmalıdır."""
    if stored_hash.startswith("$argon2"):
        try:
            _argon2_hasher.verify(stored_hash, password)
        except (VerifyMismatchError, InvalidHash):
            return False, False
        # Eski (agir) ya da gecici (hafif) parametreli hash -> girişte guncel
        # parametrelerle yeniden yazilir (bkz. api_login'deki needs_rehash yolu).
        try:
            return True, _argon2_hasher.check_needs_rehash(stored_hash)
        except InvalidHash:
            return True, False
    if check_password_hash(stored_hash, password):
        return True, True
    return False, False


def get_secret_key():
    if os.path.exists(SECRET_PATH):
        with open(SECRET_PATH, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(SECRET_PATH, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app.secret_key = get_secret_key()
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024  # Soru Havuzu PDF yükleme - kötüye kullanımı sınırlar


# ============================================================
# Firebase Admin SDK - bulut senkronizasyonu (js/sync.js) icin kimlik
# dogrulamali ozel token uretir (bkz. /api/firebase-token). Eskiden bu
# senkron Firestore'a HICBIR kimlik dogrulama olmadan, sadece tahmin
# edilebilir bir oda adiyla (organization_id) baglaniyordu - internetteki
# herkes baska bir okulun ogrenci verisini okuyup UZERINE YAZABILIYORDU.
# Servis hesabi anahtari repo'ya COMMIT EDILMEZ (bkz. .gitignore); sadece
# sunucuda proje kokunde firebase-adminsdk-key.json olarak beklenir. Yoksa
# (orn. yerel gelistirme) bulut senkronizasyonu sessizce devre disi kalir,
# uygulamanin geri kalani etkilenmez.
FIREBASE_ADMIN_KEY_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "firebase-adminsdk-key.json"
)
firebase_auth = None
if os.path.exists(FIREBASE_ADMIN_KEY_PATH):
    try:
        import firebase_admin
        from firebase_admin import credentials as _fb_credentials, auth as firebase_auth
        firebase_admin.initialize_app(_fb_credentials.Certificate(FIREBASE_ADMIN_KEY_PATH))
    except Exception as _fb_exc:
        print(f"[firebase-admin] baslatilamadi, bulut senkronizasyonu devre disi: {_fb_exc}")
        firebase_auth = None
else:
    print("[firebase-admin] firebase-adminsdk-key.json bulunamadi, bulut senkronizasyonu devre disi.")


# ============================================================
# Drive Soru Havuzu (2. Adim - edupusula-drive-entegrasyon-prompt.md)
# EduPusula Soru Merkezi'nin (ayri, local masaustu uygulamasi) yazdigi
# ortak Google Sheets/Drive soru havuzunu okur. Servis hesabi anahtari
# yoksa (bkz. soru_havuzu_drive.is_configured()) sessizce devre disi
# kalir, native question_bank sorulari etkilenmez.
import soru_havuzu_drive
import soru_havuzu_merge

if soru_havuzu_drive.is_configured():
    print("[soru-havuzu-drive] Yapilandirildi - Drive havuzu sorulari kullanilabilir.")
else:
    print("[soru-havuzu-drive] soru-havuzu-service-account.json veya SORU_HAVUZU_SHEET_ID eksik, Drive havuzu devre disi.")


# ============================================================
# Veritabanı
# ============================================================

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        # WAL: yazma islemleri okuyuculari kilitlemez (varsayilan 'delete'
        # modda TEK bir yazma tum okuma/yazmalari bloke ediyordu - 500
        # ogrenci + 10 admin eszamanli kullanimda "database is locked"
        # hatasina dogrudan yol aciyordu). WAL bir kez ayarlaninca DB
        # dosyasinda kalici olur (baglanti ozelligi degil), ama her
        # baglantida tekrar istemek zararsiz/idempotent.
        g.db.execute("PRAGMA journal_mode=WAL")
        # busy_timeout: WAL'da bile es zamanli iki YAZMA ayni anda olursa
        # (SQLite'ta tek yazici kurali hala gecerli) sqlite3 varsayilan
        # olarak ANINDA "database is locked" hatasi firlatirdi - bunun
        # yerine baglanti 5 saniyeye kadar diger yazicinin bitmesini bekler.
        g.db.execute("PRAGMA busy_timeout=5000")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _migrate_users_table(conn):
    """Var olan (önceki sürümden kalma) 'users' tablosunu veri kaybetmeden
    yeni sütun/CHECK ile uyumlu hale getirir. ÖNEMLİ: bu, parent_students gibi
    users'a FK ile bağlı başka tablolar oluşturulmadan ÖNCE çağrılmalıdır -
    aksi halde SQLite'ın "ALTER TABLE ... RENAME" sırasında bağımlı tablonun
    FK tanımını otomatik olarak geçici isme (users_old) güncellemesi, o
    geçici tablo silindiğinde kalıcı/kırık bir referans bırakır."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
    if "active" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN active INTEGER NOT NULL DEFAULT 1")
    if "email" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN email TEXT")
    if "phone" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN phone TEXT")
    if "last_login" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN last_login TEXT")
    if "subject" not in cols:
        # Ogretmenin branşı (admin-panel-prompt.md bölüm 6 filtreleri icin) -
        # diger roller icin anlamsiz, NULL kalir.
        conn.execute("ALTER TABLE users ADD COLUMN subject TEXT")
    if "homeroom_class_name" not in cols:
        # "Sınıf öğretmeni" (homeroom) - admin tarafından atanır, o sınıfın
        # TÜM Optik Okuma testlerini (branşı ne olursa olsun) görebilsin diye
        # (bkz. Faz 2 planı). class_name (CSV/normal branş erişimi) ile
        # KARIŞTIRILMAMALI - ayrı, dar bir görünürlük kuralı için kullanılır
        # (bkz. teacher_effective_classes). Bir öğretmen en fazla bir sınıfın
        # sınıf öğretmeni olur, tek değer yeterli.
        conn.execute("ALTER TABLE users ADD COLUMN homeroom_class_name TEXT")
    if "must_change_password" not in cols:
        # Toplu acilan ogrenci hesaplari (gecici sifre = 4 haneli okul no) ilk
        # giriste sifre degistirmek ZORUNDA - bkz. _enforce_password_change.
        conn.execute("ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0")

    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='users'"
    ).fetchone()
    if row and "'student'" not in row[0]:
        conn.executescript(
            """
            ALTER TABLE users RENAME TO users_old;
            CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin','teacher','parent','student')),
                display_name TEXT,
                class_name TEXT,
                student_id INTEGER,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT
            );
            INSERT INTO users (id, username, password_hash, role, display_name,
                                class_name, student_id, active, created_at)
                SELECT id, username, password_hash, role, display_name,
                       class_name, student_id, active, created_at FROM users_old;
            DROP TABLE users_old;
            """
        )
    conn.commit()

    # 'super_admin' rolu icin CHECK genisletmesi - coklu okul (organizations)
    # ozelliginin bir parcasi. organization_id sutunu bu noktada zaten var
    # olabilir (bu fonksiyon var olan bir kurulumda IKINCI kez, v2 migration
    # organization_id'yi ekledikten SONRAKI bir surumde calisirsa) - hardcoded
    # sutun listesi kullanirsak organization_id'yi SESSIZCE kaybederiz, bu
    # yuzden PRAGMA table_info ile var olup olmadigini kontrol edip koruyoruz.
    #
    # ONEMLI: "ALTER TABLE users RENAME TO users_old" KULLANMIYORUZ - bu
    # noktada user_roles/teacher_profiles/parent_profiles gibi v2 tablolari
    # zaten "REFERENCES users(id)" ile var olabilir, ve SQLite bir tabloyu
    # yeniden adlandirinca ona referans veren BASKA tablolarin FK metnini
    # otomatik olarak yeni isme (users_old) gunceller; DROP TABLE users_old
    # sonrasi bu tablolar kalici olarak kirik bir referansta ("no such
    # table: users_old") kalir - _fix_parent_students_fk'nin duzelttigi
    # sorunun ta kendisi, farkli bir tabloda. Bunun yerine "users" adini
    # HIC yeniden adlandirmadan (yeni tabloyu gecici bir adla olusturup,
    # eskisini SILIP, sonra gecici olani "users"a yeniden adlandirarak)
    # bu tuzaktan tamamen kaciniyoruz.
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='users'"
    ).fetchone()
    if row and "'super_admin'" not in row[0]:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
        has_org = "organization_id" in cols
        has_contact = "email" in cols and "phone" in cols
        has_subject = "subject" in cols
        org_col_def = ",\n                organization_id INTEGER REFERENCES organizations(id)" if has_org else ""
        org_col_name = ", organization_id" if has_org else ""
        contact_col_def = ",\n                email TEXT,\n                phone TEXT" if has_contact else ""
        contact_col_name = ", email, phone" if has_contact else ""
        subject_col_def = ",\n                subject TEXT" if has_subject else ""
        subject_col_name = ", subject" if has_subject else ""
        conn.executescript(
            f"""
            CREATE TABLE users_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('super_admin','admin','teacher','parent','student')),
                display_name TEXT,
                class_name TEXT,
                student_id INTEGER,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT{org_col_def}{contact_col_def}{subject_col_def}
            );
            INSERT INTO users_new (id, username, password_hash, role, display_name,
                                    class_name, student_id, active, created_at{org_col_name}{contact_col_name}{subject_col_name})
                SELECT id, username, password_hash, role, display_name,
                       class_name, student_id, active, created_at{org_col_name}{contact_col_name}{subject_col_name} FROM users;
            DROP TABLE users;
            ALTER TABLE users_new RENAME TO users;
            """
        )
        conn.commit()


def _fix_parent_students_fk(conn):
    """Yukarıdaki users yeniden-adlandırma adımı geçmişte parent_students
    oluşturulduktan SONRA çalıştıysa, parent_students.parent_user_id'nin FK
    tanımı SQLite tarafından otomatik olarak 'users_old' üzerine
    güncellenmiş ve o tablo silinince sahipsiz kalmış olabilir (örn:
    "no such table: main.users_old" hatası). Böyle bozuk bir referans
    tespit edilirse tabloyu veri kaybı olmadan doğru referansla yeniden kurar."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='parent_students'"
    ).fetchone()
    if row and "users_old" in row[0]:
        conn.executescript(
            """
            ALTER TABLE parent_students RENAME TO parent_students_broken;
            CREATE TABLE parent_students (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                parent_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                UNIQUE(parent_user_id, student_id)
            );
            INSERT INTO parent_students (id, parent_user_id, student_id)
                SELECT id, parent_user_id, student_id FROM parent_students_broken;
            DROP TABLE parent_students_broken;
            """
        )
        conn.commit()


def _backfill_parent_students(conn):
    """Eski tekli veli->öğrenci bağlantısını (users.student_id) yeni
    çoklu-çocuk tablosuna (parent_students) geriye dönük uyumlu aktarır."""
    parents = conn.execute(
        "SELECT id, student_id FROM users WHERE role = 'parent' AND student_id IS NOT NULL"
    ).fetchall()
    for user_id, student_id in parents:
        conn.execute(
            "INSERT OR IGNORE INTO parent_students (parent_user_id, student_id) VALUES (?,?)",
            (user_id, student_id),
        )
    conn.commit()


# ============================================================
# EduPusula v2: Çok-kurumlu / RBAC / normalize edilmiş veri modeli
# ============================================================
# ÖNEMLİ MİMARİ KARAR: users/students/exams/results tabloları hâlâ asıl
# "kaynak" (source of truth) olarak kalır - hiçbir satır silinmez/anlamı
# değişmez, /api/admin/sync hâlâ aynı şekilde çalışır. Aşağıdaki tablolar
# bunlardan TÜRETİLEN (derived) bir katmandır: her sunucu başlangıcında ve
# her admin senkronundan sonra yeniden hesaplanır. Böylece iki taraf hep
# tutarlı kalır ve ham veri hiçbir zaman tek kopyada yaşamaz.
#
# İstisna: student_enrollments (sınıf geçmişi) - bu, bilinçli olarak
# türetilmiş-ama-append-only bir tablodur: bir öğrencinin sınıfı değişince
# eski kaydı SİLİNMEZ, "completed" olarak kapatılır ve yeni bir "active"
# kayıt açılır. Bu, spesifikasyonun "sınıf geçmişi kaybolmamalı" gereksinimini
# doğrudan karşılar.

SUBJECT_SEED = [
    ("turkce", "Türkçe"), ("inkilap", "T.C. İnkılap Tarihi"), ("din", "Din Kültürü"),
    ("ingilizce", "İngilizce"), ("matematik", "Matematik"), ("fen", "Fen Bilimleri"),
    # 5-7. sinif Sosyal Bilgiler - "tyt_sosyal" (lise, Sosyal Bilimler) ile
    # KARISTIRILMAMALI, ayri bir ders (bkz. Optik Okuma konu/kazanim JSON'lari).
    ("sosyal_bilgiler", "Sosyal Bilgiler"),
    ("tyt_turkce", "Türkçe"), ("tyt_sosyal", "Sosyal Bilimler"),
    ("tyt_matematik", "Temel Matematik"), ("tyt_fen", "Fen Bilimleri"),
    ("ayt_matematik", "Matematik"), ("ayt_fizik", "Fizik"), ("ayt_kimya", "Kimya"),
    ("ayt_biyoloji", "Biyoloji"), ("ayt_edebiyat_sos1", "Türk Dili ve Edebiyatı - Sosyal Bilimler 1"),
    ("ayt_tarih1", "Tarih-1"), ("ayt_cografya1", "Coğrafya-1"), ("ayt_tarih2", "Tarih-2"),
    ("ayt_cografya2", "Coğrafya-2"), ("ayt_felsefe", "Felsefe Grubu"), ("ayt_din", "Din Kültürü (Seçmeli)"),
]

# seeds/curriculum_seed.json'daki kısa ders etiketini (ör. "MAT") subjects.code'a
# eşler - seed dosyasını her ders için ayrıca yeniden kodlamamak için.
CURRICULUM_SEED_SUBJECT_MAP = {"MAT": "matematik"}


def _load_curriculum_seed(conn):
    """seeds/curriculum_seed.json içindeki MEB müfredat ağacını (tema/konu/
    kazanım) curriculum_nodes'a idempotent şekilde yükler. Dosya sort_order'a
    göre üst düğüm alt düğümden önce geldiğinden, tek geçişte code->id
    haritası kurarak parent_id çözülür."""
    seed_path = os.path.join(BASE_DIR, "seeds", "curriculum_seed.json")
    if not os.path.exists(seed_path):
        return
    with open(seed_path, encoding="utf-8") as f:
        entries = json.load(f)

    subject_ids = {code: row["id"] for code, row in (
        (code, conn.execute("SELECT id FROM subjects WHERE code=?", (code,)).fetchone())
        for code in set(CURRICULUM_SEED_SUBJECT_MAP.values())
    ) if row}

    now = datetime.now().isoformat()
    code_to_id = {}
    seen_codes = set()
    touched_subject_ids = set()
    for entry in entries:
        subject_code = CURRICULUM_SEED_SUBJECT_MAP.get(entry["subject"], entry["subject"])
        subject_id = subject_ids.get(subject_code)
        if not subject_id:
            continue
        touched_subject_ids.add(subject_id)
        seen_codes.add(entry["code"])
        parent_id = code_to_id.get(entry["parent_code"]) if entry["parent_code"] else None
        conn.execute(
            "INSERT INTO curriculum_nodes (code, parent_id, level, subject_id, grade_level, name, sort_order, created_at) "
            "VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(code) DO UPDATE SET parent_id=excluded.parent_id, level=excluded.level, "
            "subject_id=excluded.subject_id, grade_level=excluded.grade_level, name=excluded.name, "
            "sort_order=excluded.sort_order",
            (entry["code"], parent_id, entry["level"], subject_id, str(entry["grade"]), entry["name"],
             entry["sort_order"], now),
        )
        row = conn.execute("SELECT id FROM curriculum_nodes WHERE code=?", (entry["code"],)).fetchone()
        code_to_id[entry["code"]] = row["id"]

    # Mufredat guncellemesinde (2026-09-10: MAT 5-8 mufredati tamamen
    # degistirildi) seed dosyasindan ARTIK cikarilmis eski kodlar - bunlari
    # silmezsek her guncellemede eski/yanlis kazanimlar sonsuza kadar
    # birikir, "gecerli mufredat" listesi kirlenir. curriculum_nodes'a
    # question_curriculum_tags REFERENCES ON DELETE RESTRICT ile bagli, AMA
    # bu fonksiyon init_db()'nin foreign_keys=OFF actigi baglantida calisiyor
    # (bkz. bu tablonun ustundeki yorum) - yani RESTRICT burada TETIKLENMEZ,
    # FK'ye guvenmek sessizce sarkan bir referans (dangling FK) birakirdi.
    # Bunun yerine ACIKCA kontrol ediyoruz: gercekten bir soruya etiketlenmis
    # (question_curriculum_tags'te kaydi olan) bir kod ASLA silinmez, sadece
    # artik seed'de olmayan ve HICBIR soruya bagli olmayan kodlar temizlenir.
    for subject_id in touched_subject_ids:
        existing = conn.execute(
            "SELECT id, code FROM curriculum_nodes WHERE subject_id=?", (subject_id,)
        ).fetchall()
        for row in existing:
            if row["code"] in seen_codes:
                continue
            in_use = conn.execute(
                "SELECT 1 FROM question_curriculum_tags WHERE curriculum_node_id=? LIMIT 1", (row["id"],)
            ).fetchone()
            if in_use:
                continue
            conn.execute("DELETE FROM curriculum_nodes WHERE id=?", (row["id"],))


ROLE_SEED = ["SUPER_ADMIN", "PLATFORM_ADMIN", "ASSISTANT_ADMIN", "INSTITUTION_ADMIN",
             "SCHOOL_ADMIN_DELEGATE", "DATA_ADMIN", "COORDINATOR", "TEACHER", "PARENT", "STUDENT"]

PERMISSION_SEED = [
    "students.view", "students.create", "students.update", "students.delete",
    "students.archive", "students.view_academic_data",
    "classes.view", "classes.create", "classes.update", "classes.delete", "classes.archive",
    "exams.view", "exams.create", "exams.update", "exams.delete",
    "exams.import", "exams.view_results",
    "results.view", "results.create", "analytics.view", "organization.manage", "users.manage",
    "users.view", "users.create", "users.update", "users.deactivate", "users.assign_role",
    "admins.manage",
    "organizations.view", "organizations.create", "organizations.update", "organizations.archive",
    "teachers.view", "teachers.create", "teachers.update", "teachers.manage_assignments",
    "questions.view", "questions.create", "questions.update", "questions.delete",
    "questions.submit_review", "questions.approve", "questions.publish", "questions.view_assigned",
    "assignments.view", "assignments.create", "assignments.update", "assignments.cancel",
    "assignments.view_results", "assignments.complete",
    "analytics.student", "analytics.class", "analytics.school", "analytics.global",
    "ai.analyze", "ai.generate_question", "ai.generate_assignment", "ai.manage", "ai.analyze_self",
    "system.settings", "system.logs", "system.manage",
]

# Platform (okul-ustu) duzeyi izinler - hicbir okul admininin KENDI okuluyla
# ilgisi yok, ROLE_PERMISSIONS_SEED'de INSTITUTION_ADMIN'den bilerek
# cikarilir (bkz. asagisi). organization.manage = "baska bir okulun
# VERISINI goruntule/yonet" (_effective_org_id'nin ?school_id= override
# gate'i). organizations.* = "organizations TABLOSUNUN kendisini (ad/
# iletisim/durum) yonet". analytics.global/system.*/ai.manage = platform
# geneli, tek bir okulla sinirli olmayan yetkiler. admins.manage = admin
# hesabi olusturma/duzenleme/pasiflestirme (bkz. ASSIGNABLE_ADMIN_SUBROLES) -
# KRITIK: bu listede olmasi sart, aksi halde INSTITUTION_ADMIN'in izin kumesi
# (= PERMISSION_SEED - PLATFORM_ONLY_PERMISSIONS) admins.manage'i SESSIZCE
# icerir ve herhangi bir okul admini baska admin hesaplari olusturabilir/
# silebilir hale gelir (IDOR/yetki yukseltme). Hepsi SUPER_ADMIN/PLATFORM_ADMIN'de;
# admins.manage HARIC hepsi ayrica ASSISTANT_ADMIN'de de (bkz. asagisi).
PLATFORM_ONLY_PERMISSIONS = [
    "organization.manage", "organizations.view", "organizations.create",
    "organizations.update", "organizations.archive", "admins.manage",
    "analytics.global", "system.settings", "system.logs", "system.manage", "ai.manage",
]

ROLE_PERMISSIONS_SEED = {
    "SUPER_ADMIN": PERMISSION_SEED,
    "PLATFORM_ADMIN": PERMISSION_SEED,
    # Platform sahibi bir admin'e PLATFORM_ONLY_PERMISSIONS ozel olarak
    # PLATFORM_ADMIN v2 rolu EK OLARAK atanarak verilir (bkz.
    # grant_platform_admin.py) - legacy role='admin' degismez. Aksi halde
    # (bu liste PERMISSION_SEED'in tamami olsaydi) her okul admini bir
    # digerinin school_id'sini enjekte edip/organizations ucuna erisip
    # baska okulun verisine ulasabilirdi (IDOR).
    #
    # Admin Yardimcisi (admin-panel-prompt.md bolum 1) - PLATFORM_ADMIN ile
    # AYNI kapsam (tum okullar, sistem loglari, vs.) ama "admins.manage"
    # HARIC: yeni admin hesabi olusturamaz/silemez/duzenleyemez. PLATFORM_ADMIN
    # bilerek degistirilmedi (bugunku platform sahibi hesabi zaten o v2 rolu
    # tasiyor, admins.manage'i PERMISSION_SEED'e eklemek ona otomatik gecti);
    # bu yuzden ayri, katilimci bir rol.
    "ASSISTANT_ADMIN": [p for p in PERMISSION_SEED if p != "admins.manage"],
    "INSTITUTION_ADMIN": [p for p in PERMISSION_SEED if p not in PLATFORM_ONLY_PERMISSIONS],
    # Veri girisi personeli (Excel/optik/PDF aktarimi, ogrenci kaydi) -
    # organizasyon ayarlarina/kullanici yetkilerine dokunamaz. NOT: legacy
    # role='admin' uzerine ek v2 rol olarak verilecekse (grant_data_admin.py),
    # bugun admin panelinin cogu ucu SADECE role="admin" kontrol ediyor,
    # permission= DEGIL - bu yuzden DATA_ADMIN'e bu rolu vermek onu GERCEKTEN
    # daraltmaz (hala tam admin gibi davranir), ta ki o uclar tek tek
    # permission= ile de korunana kadar (ayri, gelecekteki bir is). Bu liste
    # simdilik SADECE has_permission() kontrollerinin dogru calismasi icin var.
    "DATA_ADMIN": ["students.view", "students.create", "students.update",
                   "exams.view", "exams.import", "exams.update"],
    # Ogrenci gelisimini/sinif-okul analizini izleyen, veri GIRMEYEN rol.
    # Legacy role='teacher' uzerine ek v2 rol olarak verilir (grant_coordinator.py) -
    # ogretmen paneli/oturumu degismez, sadece org-genelinde salt-okunur
    # analiz gorunurlugu ekler.
    "COORDINATOR": ["students.view", "analytics.student", "analytics.class",
                    "analytics.school", "assignments.view"],
    "TEACHER": [
        "students.view", "students.view_academic_data",
        "classes.view", "exams.view", "results.view", "results.create", "analytics.view",
        "questions.view", "questions.create", "questions.update",
        "assignments.view", "assignments.create", "assignments.update",
        "assignments.cancel", "assignments.view_results",
        "analytics.student", "analytics.class",
        "ai.analyze", "ai.generate_question", "ai.generate_assignment",
    ],
    "PARENT": ["results.view", "analytics.view", "students.view",
               "assignments.view", "analytics.student"],
    "STUDENT": ["results.view", "analytics.view", "assignments.view", "assignments.complete",
                "analytics.student", "questions.view_assigned", "ai.analyze_self"],
    # Okul admini kendi ogretmenlerinden birine "hesap ekleme" yetkisi
    # devredebilir - bkz. /api/admin/users/<id>/delegate. Legacy role hala
    # 'teacher' kalir (ogretmen paneli/oturumu degismez), bu SADECE ek bir
    # v2 rol atamasidir (LEGACY_ROLE_TO_NEW_ROLE'a EKLENMEZ - otomatik
    # atanmaz, sadece admin'in acikca verdigi bir yetki).
    "SCHOOL_ADMIN_DELEGATE": ["users.manage", "students.create", "students.view"],
}

LEGACY_ROLE_TO_NEW_ROLE = {
    "super_admin": "SUPER_ADMIN",
    "admin": "INSTITUTION_ADMIN", "teacher": "TEACHER", "parent": "PARENT", "student": "STUDENT",
}


def _create_v2_tables(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS organizations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            short_name TEXT,
            type TEXT,
            slug TEXT UNIQUE NOT NULL,
            logo_url TEXT, email TEXT, phone TEXT, address TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            archived_at TEXT
        );

        CREATE TABLE IF NOT EXISTS roles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            description TEXT
        );

        CREATE TABLE IF NOT EXISTS permissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            description TEXT
        );

        CREATE TABLE IF NOT EXISTS role_permissions (
            role_id INTEGER NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
            permission_id INTEGER NOT NULL REFERENCES permissions(id) ON DELETE CASCADE,
            PRIMARY KEY (role_id, permission_id)
        );

        CREATE TABLE IF NOT EXISTS user_roles (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role_id INTEGER NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
            PRIMARY KEY (user_id, role_id)
        );

        CREATE TABLE IF NOT EXISTS academic_years (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            start_date TEXT, end_date TEXT,
            is_active INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS classes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            grade_level TEXT,
            academic_year_id INTEGER REFERENCES academic_years(id) ON DELETE SET NULL,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE(organization_id, name, academic_year_id)
        );

        CREATE TABLE IF NOT EXISTS teacher_profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            employee_number TEXT, specialization TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS student_profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            legacy_student_id INTEGER UNIQUE REFERENCES students(id) ON DELETE CASCADE,
            student_number TEXT, first_name TEXT NOT NULL, last_name TEXT NOT NULL,
            birth_date TEXT, status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS parent_profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );

        -- subject_id: Yetki Matrisi Faz 4 - "hangi ogretmen hangi dersi hangi
        -- sinifa okutuyor" (TEACHER_ASSIGNMENTS) icin rezerve edilmis kolon.
        -- Su an HICBIR kod yolu bunu yazmiyor/okumuyor (bkz. asagidaki NOT) -
        -- bu tabloyu zaten dolduran sync_derived_tables() sadece class_name
        -- string'inden turetiyor, ders bilgisi hic yok. Gercek kullanim icin
        -- once bir ogretmene ders atama UI'i gerekir (ayri, gelecekteki is).
        CREATE TABLE IF NOT EXISTS teacher_classes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            academic_year_id INTEGER REFERENCES academic_years(id) ON DELETE SET NULL,
            subject_id INTEGER REFERENCES subjects(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            UNIQUE(teacher_id, class_id, academic_year_id)
        );

        CREATE TABLE IF NOT EXISTS student_enrollments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
            class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            academic_year_id INTEGER REFERENCES academic_years(id) ON DELETE SET NULL,
            start_date TEXT, end_date TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS subjects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            code TEXT UNIQUE NOT NULL
        );

        CREATE TABLE IF NOT EXISTS exam_subjects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exam_id INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
            subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
            question_count INTEGER,
            UNIQUE(exam_id, subject_id)
        );

        CREATE TABLE IF NOT EXISTS exam_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exam_id INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            total_correct REAL, total_wrong REAL, total_blank REAL, total_net REAL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE(exam_id, student_id)
        );

        CREATE TABLE IF NOT EXISTS exam_subject_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exam_result_id INTEGER NOT NULL REFERENCES exam_results(id) ON DELETE CASCADE,
            subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
            correct REAL, wrong REAL, blank REAL, net REAL,
            UNIQUE(exam_result_id, subject_id)
        );

        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exam_id INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
            subject_id INTEGER REFERENCES subjects(id) ON DELETE SET NULL,
            question_number INTEGER, topic TEXT, difficulty TEXT
        );

        CREATE TABLE IF NOT EXISTS student_question_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
            answer TEXT, is_correct INTEGER,
            created_at TEXT NOT NULL,
            UNIQUE(student_id, question_id)
        );

        CREATE TABLE IF NOT EXISTS imports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            uploaded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            file_name TEXT, file_type TEXT, file_path TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            total_records INTEGER DEFAULT 0, success_records INTEGER DEFAULT 0, failed_records INTEGER DEFAULT 0,
            created_at TEXT NOT NULL, completed_at TEXT
        );

        CREATE TABLE IF NOT EXISTS import_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            import_id INTEGER NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
            row_number INTEGER, raw_data TEXT, status TEXT, error_message TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS performance_insights (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            subject_id INTEGER REFERENCES subjects(id) ON DELETE SET NULL,
            topic TEXT, insight_type TEXT NOT NULL,
            confidence_level REAL, based_on_exam_count INTEGER,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );

        -- Odev (assignment) modulu: icerik kaynagi question_bank (status='approved'
        -- olanlar) - eski/olu 'questions' tablosuna KASITLI OLARAK dokunulmuyor,
        -- o her sync'te silinip yeniden kuruluyor. class_name TEXT (classes.id
        -- DEGIL) - ogretmen erisimi zaten class_name string'ine dayanan
        -- teacher_class_list() ile calisiyor (bkz. get_allowed_student_ids),
        -- ayni deseni tekrar kullanmak yeni bir id-cozumleme katmani eklemekten
        -- daha az riskli.
        CREATE TABLE IF NOT EXISTS assignments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            class_name TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            due_date TEXT,
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','cancelled')),
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS assignment_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
            question_bank_id INTEGER NOT NULL REFERENCES question_bank(id) ON DELETE CASCADE,
            order_index INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS assignment_submissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            question_bank_id INTEGER NOT NULL REFERENCES question_bank(id) ON DELETE CASCADE,
            answer TEXT,
            is_correct INTEGER,
            submitted_at TEXT NOT NULL,
            UNIQUE(assignment_id, student_id, question_bank_id)
        );

        CREATE TABLE IF NOT EXISTS ai_conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            student_id INTEGER REFERENCES students(id) ON DELETE CASCADE,
            conversation_type TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ai_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL REFERENCES ai_conversations(id) ON DELETE CASCADE,
            role TEXT NOT NULL, content TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER REFERENCES organizations(id) ON DELETE SET NULL,
            user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            action TEXT NOT NULL, resource_type TEXT, resource_id INTEGER,
            ip_address TEXT, metadata TEXT, created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            type TEXT NOT NULL, title TEXT NOT NULL, message TEXT,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """
    )
    for table in ("users", "students", "exams", "results"):
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
        if "organization_id" not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN organization_id INTEGER REFERENCES organizations(id)")
    # Kritik #8 (500 ogrenci + 10 admin olcek analizi): organization_id/
    # student_id/exam_id SQLite'ta FK oldugu icin OTOMATIK indekslenmiyor -
    # bu sutunlara filtreleyen HER sorgu (dashboard'lar, "kendi okulunun
    # ogrencileri" listeleri, sonuc/karsilastirma raporlari) tam tablo
    # taramasi yapiyordu. Veri hacmi arttikca yavaslamayi onceden onlemek
    # icin - IF NOT EXISTS oldugu icin zararsiz/tekrar calistirilabilir.
    for table in ("users", "students", "exams", "results"):
        conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_org ON {table}(organization_id)")
    # Sinif ogretmeninin sildigi (okulun tarayici senkronundan gelen) ogrenciler:
    # api_admin_sync bu id'leri yeniden eklemez (yoksa admin'in tarayicisindaki
    # eski kopya bir sonraki senkronda silinen ogrenciyi geri getirirdi).
    conn.execute(
        "CREATE TABLE IF NOT EXISTS student_tombstones ("
        "organization_id INTEGER NOT NULL, student_id INTEGER NOT NULL, "
        "deleted_by INTEGER, deleted_at TEXT, PRIMARY KEY (organization_id, student_id))"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_results_student ON results(student_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_results_exam ON results(exam_id)")
    # students/exams/results.source: bu satir okulun kendi tarayici senkronundan
    # mi ('browser_sync', varsayilan - mevcut TUM veri bu sekilde damgalanir)
    # yoksa platform sahibinin dogrudan girdisinden mi ('platform_admin') geldi.
    # api_admin_sync'in DELETE'leri SADECE 'browser_sync' satirlarini siler,
    # yani platform sahibinin ekledigi kayitlar bir okulun kendi senkronuyla
    # asla silinmez (bkz. _platform_admin_next_id).
    for table in ("students", "exams", "results"):
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
        if "source" not in cols:
            conn.execute(
                f"ALTER TABLE {table} ADD COLUMN source TEXT NOT NULL DEFAULT 'browser_sync'"
            )
    org_cols = [r[1] for r in conn.execute("PRAGMA table_info(organizations)").fetchall()]
    if "teacher_invite_code" not in org_cols:
        # SQLite "ALTER TABLE ... ADD COLUMN" bir UNIQUE kisitiyla dogrudan
        # calismiyor ("Cannot add a UNIQUE column") - once duz sutunu ekleyip
        # ayri bir UNIQUE INDEX ile benzersizligi sagliyoruz (NULL degerler
        # bu index'te birbirinden farkli sayilir, yani kod atanmamis okullar
        # cakismaz).
        conn.execute("ALTER TABLE organizations ADD COLUMN teacher_invite_code TEXT")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_org_teacher_invite_code "
            "ON organizations(teacher_invite_code)"
        )
    conn.commit()


def _create_invite_tables(conn):
    """Veli/ogrenci kendi kendine kayit icin ogrenciye ozel davet token'lari.
    Ogretmen daveti (okul geneli tek kod) organizations.teacher_invite_code'da
    tutulur (yukarida _create_v2_tables) - ogretmen belirli bir students
    satirina bagli olmadigi icin ayri bir tabloya gerek yok."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS student_invite_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            token TEXT UNIQUE NOT NULL,
            created_at TEXT NOT NULL,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            revoked_at TEXT
        );
        """
    )
    conn.commit()


def _create_optical_templates_table(conn):
    """Optik Okuyucu'nun 'Kalibratör'de tanımlanan özel şablonları - eskiden
    sadece tarayıcının kendi IndexedDB'sinde (js/db.js optikProfiles tablosu)
    tutuluyordu, bu yüzden bir okul admininin başka bir cihazında/tarayıcısında
    hiç görünmüyordu. Buraya taşınınca okul içinde paylaşılır. id sunucuda
    AUTOINCREMENT ile üretilir (istemciden id gelmez) - students/exams/results
    senkronunda yaşanan çapraz-organizasyon id çakışmasının aynısı bu tabloda
    yapısal olarak mümkün değil."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS optical_templates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            label TEXT NOT NULL,
            exam_type TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('fixedWidth','delimited')),
            definition_json TEXT NOT NULL,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.commit()


def _create_omr_tables(conn):
    """Kamera ile Optik Okuma (OMR) modulu - edupusula-optik-okuma-prompt.md.
    Mevcut 'Optik Okuyucu' (js/importOptical.js, optical_templates tablosu)
    fiziksel tarayici cihazlarinin TXT ciktisini ayristirir; bu ise
    ogretmenin telefon kamerasiyla cektigi kagit formu isler - ayri, yeni
    bir veri modeli. id'ler optical_templates'teki gibi sunucuda
    AUTOINCREMENT uretilir (students/exams/results'taki gibi istemciden
    gelen id cakismasi riski burada yapisal olarak yok)."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS omr_exam_definitions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            subject_id INTEGER REFERENCES subjects(id) ON DELETE SET NULL,
            grade_level TEXT,
            topic TEXT,
            title TEXT NOT NULL,
            question_count INTEGER NOT NULL CHECK(question_count BETWEEN 1 AND 100),
            answer_key_json TEXT NOT NULL,
            curriculum_range_json TEXT,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS omr_papers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exam_definition_id INTEGER NOT NULL REFERENCES omr_exam_definitions(id) ON DELETE CASCADE,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            student_id INTEGER REFERENCES students(id) ON DELETE SET NULL,
            paper_token TEXT UNIQUE NOT NULL,
            class_name TEXT,
            printed_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS omr_scans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            paper_id INTEGER REFERENCES omr_papers(id) ON DELETE SET NULL,
            exam_definition_id INTEGER NOT NULL REFERENCES omr_exam_definitions(id) ON DELETE CASCADE,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            student_id INTEGER REFERENCES students(id) ON DELETE SET NULL,
            match_status TEXT NOT NULL DEFAULT 'pending',
            image_path TEXT NOT NULL,
            per_question_json TEXT,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK(status IN ('pending','processing','needs_review','approved','rejected')),
            reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_omr_papers_token ON omr_papers(paper_token);
        CREATE INDEX IF NOT EXISTS idx_omr_papers_exam ON omr_papers(exam_definition_id);
        CREATE INDEX IF NOT EXISTS idx_omr_scans_exam ON omr_scans(exam_definition_id);

        -- Faz 2: bir test tanımının hangi sınıf(lar)a RESMİ OLARAK uygulandığının
        -- kaydı - api_teacher_omr_generate_papers (kağıt üretimi, zaten TEK bir
        -- sınıfa göre öğrenci seçtiriyor) her çağrıldığında bir satır ekler.
        -- Öğretmen boyutlu rapor (Faz 3) ve "bu test hangi sınıflara verildi"
        -- göstergesi bunu kullanır. Aynı test+sınıf tekrar kağıt basılırsa
        -- UNIQUE + INSERT OR IGNORE ile çoğalmaz.
        CREATE TABLE IF NOT EXISTS omr_exam_applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exam_definition_id INTEGER NOT NULL REFERENCES omr_exam_definitions(id) ON DELETE CASCADE,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            class_name TEXT NOT NULL,
            applied_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            applied_at TEXT NOT NULL,
            UNIQUE(exam_definition_id, class_name)
        );
        """
    )
    # Faz 4: onaylanan taramalarin sonucunu mevcut results/exams altyapisina
    # yazabilmek icin her omr_exam_definitions satirinin kendi 'exams' satirini
    # (exam_type='optik_kamera') tutmasi gerekiyor - CREATE TABLE IF NOT EXISTS
    # zaten var olan (Faz 1'de olusturulmus) tabloya yeni sutun eklemez, bu
    # yuzden ayri bir ALTER TABLE migrasyonu gerekiyor (bkz. benzer desen
    # organizations.teacher_invite_code icin yukarida).
    omr_exam_def_cols = [r[1] for r in conn.execute("PRAGMA table_info(omr_exam_definitions)").fetchall()]
    if "exam_id" not in omr_exam_def_cols:
        conn.execute("ALTER TABLE omr_exam_definitions ADD COLUMN exam_id INTEGER REFERENCES exams(id)")
    # Konu/Kazanim artik serbest metin degil, seeds/omr_konu_kazanim/*.json'dan
    # secilen sabit bir kod+ad cifti (bkz. api_teacher_omr_curriculum_topics) -
    # 'topic' sutunu geriye donuk uyumluluk icin konu ADINI tutmaya devam eder.
    if "kazanim_kodu" not in omr_exam_def_cols:
        conn.execute("ALTER TABLE omr_exam_definitions ADD COLUMN kazanim_kodu TEXT")
    if "kazanim_adi" not in omr_exam_def_cols:
        conn.execute("ALTER TABLE omr_exam_definitions ADD COLUMN kazanim_adi TEXT")
    # Hangi FIZIKSEL sablonla (bkz. omr_form.FormTemplate) basildigi -
    # OLUSTURMA aninda omr_form.select_template(question_count).id ile
    # belirlenip kalici olarak saklanir, okuma sirasinda BIR DAHA ASLA
    # question_count'tan yeniden turetilmez (kullanici isteğiyle 2026-09-17:
    # 50/100 soruluk ek sablonlar, bkz. omr_form.py modul docstring'i).
    if "form_template" not in omr_exam_def_cols:
        conn.execute(
            "ALTER TABLE omr_exam_definitions ADD COLUMN form_template TEXT NOT NULL DEFAULT 'compact'")
    conn.commit()


def _migrate_omr_question_count_range(conn):
    """question_count CHECK kisiti (15,20) -> (10,15,20,25) (kullanici
    isteğiyle 2026-09-16: soru sayisi esnekligi, bkz. omrDefine.js'teki
    #omr-f-count secenekleri ve omr_form.py'deki QUESTION_COUNT_MAX). SQLite
    CHECK kisitini ALTER TABLE ile degistiremedigi icin
    _migrate_assignment_drive_source ile AYNI kanitlanmis desen kullanilir:
    yeni semali gecici tablo olusturulup veri kopyalanir, eski tablo
    silinip gecici yeniden adlandirilir."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='omr_exam_definitions'"
    ).fetchone()
    if not row or "IN (15, 20)" not in row["sql"]:
        return  # tablo yok (ilk kurulum, yeni CHECK'le zaten olusuyor) ya da zaten migrate edilmis

    conn.execute("PRAGMA foreign_keys = OFF")

    cols = [r[1] for r in conn.execute("PRAGMA table_info(omr_exam_definitions)").fetchall()]
    col_list = ", ".join(cols)

    conn.executescript(
        f"""
        CREATE TABLE omr_exam_definitions_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            subject_id INTEGER REFERENCES subjects(id) ON DELETE SET NULL,
            grade_level TEXT,
            topic TEXT,
            title TEXT NOT NULL,
            question_count INTEGER NOT NULL CHECK(question_count IN (10, 15, 20, 25)),
            answer_key_json TEXT NOT NULL,
            curriculum_range_json TEXT,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            exam_id INTEGER REFERENCES exams(id),
            kazanim_kodu TEXT,
            kazanim_adi TEXT
        );
        INSERT INTO omr_exam_definitions_new ({col_list})
            SELECT {col_list} FROM omr_exam_definitions;
        DROP TABLE omr_exam_definitions;
        ALTER TABLE omr_exam_definitions_new RENAME TO omr_exam_definitions;
        """
    )
    conn.commit()


def _migrate_omr_question_count_free_range(conn):
    """question_count CHECK kisiti (10,15,20,25) -> BETWEEN 1 AND 25
    (kullanici isteğiyle 2026-09-17: ogretmen artik sabit secenekler yerine
    soru sayisini serbestce giriyor, bkz. omrDefine.js #omr-f-count). AYNI
    tablo-yeniden-olusturma deseni (bkz. _migrate_omr_question_count_range)
    - burada da tek fark hedef CHECK ifadesi."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='omr_exam_definitions'"
    ).fetchone()
    if not row or "IN (10, 15, 20, 25)" not in row["sql"]:
        return  # tablo yok (ilk kurulum, yeni CHECK'le zaten olusuyor) ya da zaten migrate edilmis

    conn.execute("PRAGMA foreign_keys = OFF")

    cols = [r[1] for r in conn.execute("PRAGMA table_info(omr_exam_definitions)").fetchall()]
    col_list = ", ".join(cols)

    conn.executescript(
        f"""
        CREATE TABLE omr_exam_definitions_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            subject_id INTEGER REFERENCES subjects(id) ON DELETE SET NULL,
            grade_level TEXT,
            topic TEXT,
            title TEXT NOT NULL,
            question_count INTEGER NOT NULL CHECK(question_count BETWEEN 1 AND 25),
            answer_key_json TEXT NOT NULL,
            curriculum_range_json TEXT,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            exam_id INTEGER REFERENCES exams(id),
            kazanim_kodu TEXT,
            kazanim_adi TEXT
        );
        INSERT INTO omr_exam_definitions_new ({col_list})
            SELECT {col_list} FROM omr_exam_definitions;
        DROP TABLE omr_exam_definitions;
        ALTER TABLE omr_exam_definitions_new RENAME TO omr_exam_definitions;
        """
    )
    conn.commit()


def _migrate_omr_question_count_max_100(conn):
    """question_count CHECK kisiti BETWEEN 1 AND 25 -> BETWEEN 1 AND 100
    (kullanici isteğiyle 2026-09-17: ceyrek-A4 quarter50/quarter100
    sablonlari eklendi, bkz. omr_form.py TEMPLATES). AYNI tablo-yeniden-
    olusturma deseni (bkz. _migrate_omr_question_count_range). form_template
    sutunu bu noktada zaten additive ALTER ile eklenmis olmali (bkz.
    _create_omr_tables), col_list onu da otomatik tasir."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='omr_exam_definitions'"
    ).fetchone()
    if not row or "BETWEEN 1 AND 25" not in row["sql"]:
        return  # tablo yok (ilk kurulum, yeni CHECK'le zaten olusuyor) ya da zaten migrate edilmis

    conn.execute("PRAGMA foreign_keys = OFF")

    cols = [r[1] for r in conn.execute("PRAGMA table_info(omr_exam_definitions)").fetchall()]
    col_list = ", ".join(cols)

    conn.executescript(
        f"""
        CREATE TABLE omr_exam_definitions_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            subject_id INTEGER REFERENCES subjects(id) ON DELETE SET NULL,
            grade_level TEXT,
            topic TEXT,
            title TEXT NOT NULL,
            question_count INTEGER NOT NULL CHECK(question_count BETWEEN 1 AND 100),
            answer_key_json TEXT NOT NULL,
            curriculum_range_json TEXT,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            exam_id INTEGER REFERENCES exams(id),
            kazanim_kodu TEXT,
            kazanim_adi TEXT,
            form_template TEXT NOT NULL DEFAULT 'compact'
        );
        INSERT INTO omr_exam_definitions_new ({col_list})
            SELECT {col_list} FROM omr_exam_definitions;
        DROP TABLE omr_exam_definitions;
        ALTER TABLE omr_exam_definitions_new RENAME TO omr_exam_definitions;
        """
    )
    conn.commit()


# ============================================================
# Soru Havuzu (EduPusula Adaptif Öğrenme Motoru - Aşama 1)
# ============================================================
# ÖNEMLİ: Bu tablolar questions/student_question_results'tan TAMAMEN
# BAĞIMSIZDIR ve kasıtlı olarak farklı isimlendirilmiştir. questions ve
# student_question_results, sync_derived_tables() içinde her sunucu
# başlangıcında ve her /api/admin/sync çağrısında SİLİNİP YENİDEN KURULUR
# (bkz. yukarısı, satır ~628) - buraya gerçek soru verisi yazsaydık her
# yeniden başlatmada sessizce kaybolurdu. question_bank ve ilişkili
# tablolar bu döngünün tamamen dışında durur; hiçbir yerde DELETE FROM
# question_bank / question_import_batches / topics / learning_outcomes
# çağrısı YAPILMAMALIDIR.
def _create_question_bank_tables(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS grade_levels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS units (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(subject_id, name)
        );

        -- admin-panel-soru-havuzu-2 bolum 10.3: beceri (skill) sistemi.
        -- organization_id BILEREK YOK - merkezi soru bankasi gibi TUM
        -- okullarda ortak/paylasilan bir kaynak. Ogretmenler de yeni beceri
        -- ONERebilir (created_by bir ogretmen olabilir), ama onay hala
        -- ayni "dort goz" mantigiyla bir admin tarafindan verilir (bkz.
        -- _check_four_eyes ile ayni desen, questions.approve izniyle).
        CREATE TABLE IF NOT EXISTS skills (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT,
            status TEXT NOT NULL DEFAULT 'pending_review'
                CHECK(status IN ('pending_review','active','rejected')),
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            approved_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            rejection_reason TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        -- Bir soru birden fazla beceri olcebilir; agirliklar (weight, 0-100)
        -- toplami %100 olmali - bu VERITABANI seviyesinde degil, yazma
        -- ucunda (api_question_bank_set_skills) dogrulanir (SQLite CHECK
        -- birden fazla satir arasi toplami kontrol edemez).
        CREATE TABLE IF NOT EXISTS question_skills (
            question_id INTEGER NOT NULL REFERENCES question_bank(id) ON DELETE CASCADE,
            skill_id INTEGER NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
            weight REAL NOT NULL,
            PRIMARY KEY (question_id, skill_id)
        );

        -- admin-panel-soru-havuzu-2 bolum 10.6: HER anlamli ogrenci cozumu
        -- (su an icin sadece odev cevaplari - bkz. api_student_submit_assignment)
        -- burada EKLENIR, assignment_submissions gibi UZERINE YAZILMAZ - mastery
        -- hesabi tam deneme GECMISINE ihtiyac duyar. difficulty/pattern
        -- ATTEMPT ANINDAKI degeri ile DENORMALIZE edilir (question_bank.difficulty
        -- sonradan degisirse gecmis mastery hesaplari kaymasin diye).
        CREATE TABLE IF NOT EXISTS student_question_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            question_id INTEGER NOT NULL REFERENCES question_bank(id) ON DELETE CASCADE,
            assignment_id INTEGER REFERENCES assignments(id) ON DELETE SET NULL,
            exam_id INTEGER,
            answer TEXT,
            is_correct INTEGER,
            score REAL,
            difficulty_at_attempt TEXT,
            question_pattern_at_attempt TEXT,
            started_at TEXT,
            answered_at TEXT NOT NULL,
            duration_seconds INTEGER,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_sqa_student_question
            ON student_question_attempts(student_id, question_id);
        CREATE INDEX IF NOT EXISTS idx_sqa_student_answered
            ON student_question_attempts(student_id, answered_at);

        -- Beceri basina onbelleklenmis mastery - her attempt sonrasi
        -- _recompute_student_skill_mastery ile yeniden hesaplanir, boylece
        -- mastery sorgulari (ogretmen paneli, gelecekteki adaptif motor)
        -- her seferinde tum attempt gecmisini taramak zorunda kalmaz.
        CREATE TABLE IF NOT EXISTS student_skills (
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            skill_id INTEGER NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
            mastery_percentage REAL NOT NULL DEFAULT 0,
            attempts_count INTEGER NOT NULL DEFAULT 0,
            distinct_patterns_count INTEGER NOT NULL DEFAULT 0,
            mastery_confirmed INTEGER NOT NULL DEFAULT 0,
            confirmed_at TEXT,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (student_id, skill_id)
        );

        CREATE TABLE IF NOT EXISTS topics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(subject_id, name)
        );

        CREATE TABLE IF NOT EXISTS learning_outcomes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(topic_id, name)
        );

        -- MEB müfredat ağacı (tema/konu/kazanım) - topics/learning_outcomes'ın
        -- (yukarıda, hâlâ boş) yerini alan asıl taksonomi. seeds/curriculum_seed.json
        -- içinden _load_curriculum_seed() ile idempotent şekilde doldurulur.
        CREATE TABLE IF NOT EXISTS curriculum_nodes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL UNIQUE,
            parent_id INTEGER REFERENCES curriculum_nodes(id) ON DELETE CASCADE,
            level TEXT NOT NULL CHECK(level IN ('tema','konu','kazanim')),
            subject_id INTEGER NOT NULL REFERENCES subjects(id),
            grade_level TEXT NOT NULL,
            name TEXT NOT NULL,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_curriculum_nodes_parent ON curriculum_nodes(parent_id);
        CREATE INDEX IF NOT EXISTS idx_curriculum_nodes_subject_grade ON curriculum_nodes(subject_id, grade_level);

        -- Bir sorunun birden çok kazanıma (ağırlıklı) etiketlenmesi -
        -- question_bank.topic_id/learning_outcome_id (tekli, hep NULL) yerine.
        CREATE TABLE IF NOT EXISTS question_curriculum_tags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question_id INTEGER NOT NULL REFERENCES question_bank(id) ON DELETE CASCADE,
            curriculum_node_id INTEGER NOT NULL REFERENCES curriculum_nodes(id) ON DELETE RESTRICT,
            weight REAL NOT NULL DEFAULT 1.0 CHECK(weight > 0 AND weight <= 1),
            is_primary INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            UNIQUE(question_id, curriculum_node_id)
        );

        CREATE INDEX IF NOT EXISTS idx_qct_question ON question_curriculum_tags(question_id);
        CREATE INDEX IF NOT EXISTS idx_qct_node ON question_curriculum_tags(curriculum_node_id);
        -- Soru başına en fazla bir birincil (is_primary=1) etiket.
        CREATE UNIQUE INDEX IF NOT EXISTS idx_qct_one_primary
            ON question_curriculum_tags(question_id) WHERE is_primary = 1;

        CREATE TABLE IF NOT EXISTS question_import_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            uploaded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            source_filename TEXT NOT NULL,
            page_count INTEGER,
            pages_processed INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'processing'
                CHECK(status IN ('queued','processing','ready_for_review','completed','failed','cancelled')),
            error_message TEXT,
            cancel_requested INTEGER NOT NULL DEFAULT 0,
            booklet_code TEXT NOT NULL DEFAULT 'A',
            deleted_at TEXT,
            deleted_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            subject_id INTEGER REFERENCES subjects(id),
            grade_level TEXT,
            grade_level_id INTEGER REFERENCES grade_levels(id),
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS question_booklet_numbers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question_id INTEGER NOT NULL REFERENCES question_bank(id) ON DELETE CASCADE,
            booklet_code TEXT NOT NULL,
            question_number INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(question_id, booklet_code)
        );

        CREATE TABLE IF NOT EXISTS question_bank (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            batch_id INTEGER REFERENCES question_import_batches(id) ON DELETE SET NULL,
            display_code TEXT UNIQUE,

            subject_id INTEGER NOT NULL REFERENCES subjects(id),
            grade_level TEXT,
            topic_id INTEGER REFERENCES topics(id) ON DELETE SET NULL,
            learning_outcome_id INTEGER REFERENCES learning_outcomes(id) ON DELETE SET NULL,

            question_type TEXT,
            difficulty_level INTEGER,
            tags TEXT,

            image_path TEXT NOT NULL,
            source_page_number INTEGER,
            crop_x REAL, crop_y REAL, crop_width REAL, crop_height REAL,
            question_text TEXT,

            correct_answer TEXT,
            correct_answer_source TEXT CHECK(correct_answer_source IN ('answer_key','manual','edited')),
            explanation TEXT,

            status TEXT NOT NULL DEFAULT 'pending_review'
                CHECK(status IN ('pending_review','reviewed','excluded','approved','published','archived')),
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            reviewed_at TEXT,
            published_at TEXT,
            archived_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    # Var olan kurulumlarda (question_number sütunu eklenmeden önce
    # oluşturulmuş question_bank tablosu) veri kaybetmeden sütunu ekler -
    # bu sütun olmadan "Soru 12" gibi orijinal numara PNG dosya adından
    # başka hiçbir yerde tutulmuyordu.
    qb_cols = [r[1] for r in conn.execute("PRAGMA table_info(question_bank)").fetchall()]
    if qb_cols and "question_number" not in qb_cols:
        conn.execute("ALTER TABLE question_bank ADD COLUMN question_number INTEGER")

    # admin-panel-soru-havuzu-1.md: ünite seviyesi (konu'nun üstünde, ders'in
    # altında) + AI destekli otomatik etiketleme icin yeni alanlar. Hepsi
    # NULL-varsayilanli/opsiyonel - var olan sorular hicbir sey kaybetmez,
    # sadece yeni bir soru AI ile siniflandirildiginda doldurulur.
    if qb_cols:
        for col, decl in (
            ("difficulty", "TEXT"),  # 'kolay' | 'orta' | 'zor' - eski difficulty_level (INTEGER,
                                      # hicbir yerde okunmuyor) BİLEREK degistirilmedi/silinmedi.
            ("question_pattern", "TEXT"),  # 'islem_sorusu' | 'problem_sorusu' | 'yorum_sorusu' | 'yeni_nesil_soru'
            ("source", "TEXT"),  # 'pdf_import' | 'teacher' | 'ai_generated' - bugun tek yol pdf_import
            ("ai_confidence", "TEXT"),  # JSON: {"zorluk": 0.9, "konu": 0.4, ...} - alan bazli guven
            ("ai_suggested_json", "TEXT"),  # AI'nin HAM onerisi (taksonomiye henuz eslenmemis
                                             # unite/konu/beceri isimleri dahil) - admin inceleme ekraninda gosterilir
            ("ai_classified_at", "TEXT"),
            # admin-panel-soru-havuzu-2 bolum 8: "dort goz" onay sureci -
            # reddedilirken gerekce ZORUNLU, girene gosterilir. Yeniden
            # incelemeye/onaya girildiginde (status pending_review/approved)
            # temizlenir - bkz. _apply_question_status.
            ("rejection_reason", "TEXT"),
        ):
            if col not in qb_cols:
                conn.execute(f"ALTER TABLE question_bank ADD COLUMN {col} {decl}")

    # grade_level (TEXT, ör. "8") hiç yazılmıyordu - bkz. api_question_bank_upload/
    # api_question_bank_update. Tam bir FK'ye geçmek (units.grade_level_id ile aynı
    # desen) yerine TEXT sütun DURUYOR - _smart_select_questions_for_student/
    # _find_similar_question class_name.split("/")[0] ile üretilen serbest metinle
    # bu sütunu karşılaştırıyor, INTEGER FK bu eşleşmeyi bozardı. grade_level_id
    # sadece taksonomi/units bağlantısı (ör. gelecekte ünite listesini sınıfa göre
    # filtrelemek) için EK bir sütun - ikisi UI'da her zaman birlikte set edilir.
    if qb_cols and "grade_level_id" not in qb_cols:
        conn.execute("ALTER TABLE question_bank ADD COLUMN grade_level_id INTEGER REFERENCES grade_levels(id) ON DELETE SET NULL")

    topics_cols = [r[1] for r in conn.execute("PRAGMA table_info(topics)").fetchall()]
    if topics_cols and "unit_id" not in topics_cols:
        conn.execute("ALTER TABLE topics ADD COLUMN unit_id INTEGER REFERENCES units(id) ON DELETE SET NULL")

    units_cols = [r[1] for r in conn.execute("PRAGMA table_info(units)").fetchall()]
    if units_cols and "grade_level_id" not in units_cols:
        conn.execute("ALTER TABLE units ADD COLUMN grade_level_id INTEGER REFERENCES grade_levels(id) ON DELETE SET NULL")

    # 5-8 (SADECE ortaokul) varsayilan kademe listesi - 2026-09-15'te
    # kullanici istegiyle liseye (9-12) daraltildi, admin panelinden
    # sonradan duzenlenebilir/genisletilebilir, burasi sadece ilk kurulum.
    # NOT: bu sadece SIFIR kurulumlarda calisir - zaten kurulmus (staging/
    # prod) veritabanlarinda 9-12 satirlari varsa asagidaki okuma
    # sorgularindaki filtre bunlari gizler (satirlar SILINMEZ, geri
    # donusturulebilir).
    if not conn.execute("SELECT 1 FROM grade_levels LIMIT 1").fetchone():
        now_gl = datetime.now().isoformat()
        for grade_name in ("5", "6", "7", "8"):
            conn.execute("INSERT OR IGNORE INTO grade_levels (name, created_at) VALUES (?,?)", (grade_name, now_gl))

    # Var olan kurulumlarda booklet_code sütunu eklenmeden önce oluşturulmuş
    # question_import_batches tablosuna, çoklu kitapçık eşleştirmesinin
    # dayandığı "bu batch hangi kitapçık" bilgisini kaybetmeden ekler.
    batch_cols = [r[1] for r in conn.execute("PRAGMA table_info(question_import_batches)").fetchall()]
    if batch_cols and "booklet_code" not in batch_cols:
        conn.execute("ALTER TABLE question_import_batches ADD COLUMN booklet_code TEXT NOT NULL DEFAULT 'A'")
    # "Set silme" eskiden question_bank + question_import_batches satirlarini
    # (onaylanmis/yayinlanmis sorular dahil) KALICI olarak DELETE ediyordu -
    # bir olayda hangi setin ne zaman silindigini gormenin imkansiz oldugu
    # ortaya cikti (bkz. api_question_bank_delete_batch yorumu). Artik sadece
    # bu sutun ile isaretleniyor (question_bank.status='archived' zaten var
    # olan tekil soru arsivleme mekanizmasiyla ayni sekilde) - fiziksel satir
    # hicbir zaman silinmiyor, /batches listesi sadece deleted_at IS NULL
    # olanlari gosteriyor.
    if batch_cols and "deleted_at" not in batch_cols:
        conn.execute("ALTER TABLE question_import_batches ADD COLUMN deleted_at TEXT")
        conn.execute("ALTER TABLE question_import_batches ADD COLUMN deleted_by INTEGER REFERENCES users(id) ON DELETE SET NULL")

    # Performans (bkz. proje notu): question_bank/question_import_batches'te
    # organization_id/status/batch_id/subject_id gibi SIK filtrelenen
    # sutunlarda hic index yoktu - her sorgu tam tablo taramasi (SCAN)
    # yapiyordu. EXPLAIN QUERY PLAN ile once/sonra dogrulandi.
    conn.execute("CREATE INDEX IF NOT EXISTS idx_qb_org_status ON question_bank(organization_id, status)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_qb_batch ON question_bank(batch_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_qb_subject_status ON question_bank(subject_id, status)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_qib_org_status ON question_import_batches(organization_id, status)")
    conn.commit()

    _migrate_question_bank_lifecycle(conn)
    _migrate_question_import_batches_progress(conn)
    _migrate_assignment_drive_source(conn)
    _migrate_assignment_submissions_drive_source(conn)
    _migrate_question_import_batches_queue(conn)

    # Ödev Takip (odev_takip.py): cevabı kimin girdiği - 'student' (ekrandan)
    # ya da 'teacher' (kâğıttan cevap girişi). Geç teslim yalnızca öğrencinin
    # kendi gönderdiği cevaplardan hesaplanır; eski satırlar NULL kalır ve
    # zamanında sayılır. assignment_student_status: öğretmenin öğrenci bazında
    # işaretlediği durum (şimdilik yalnız 'muaf').
    as_cols = [r[1] for r in conn.execute("PRAGMA table_info(assignment_submissions)").fetchall()]
    if as_cols and "entered_by" not in as_cols:
        conn.execute("ALTER TABLE assignment_submissions ADD COLUMN entered_by TEXT")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS assignment_student_status ("
        "assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE, "
        "student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE, "
        "status TEXT NOT NULL, note TEXT, updated_by INTEGER, updated_at TEXT NOT NULL, "
        "PRIMARY KEY (assignment_id, student_id))"
    )
    conn.commit()

    tc_cols = [r[1] for r in conn.execute("PRAGMA table_info(teacher_classes)").fetchall()]
    if tc_cols and "subject_id" not in tc_cols:
        conn.execute("ALTER TABLE teacher_classes ADD COLUMN subject_id INTEGER REFERENCES subjects(id)")
        conn.commit()

    org_extra_cols = [r[1] for r in conn.execute("PRAGMA table_info(organizations)").fetchall()]
    # user_limit: NULL = sinirsiz (bkz. admin-panel-prompt.md bolum 3) - o
    # okulun students tablosundaki KAYITLI ogrenci sayisina uygulanir,
    # ogretmen/veli/admin hesaplarini ETKILEMEZ (bkz. Admins/ogretmen paneli).
    # trial_ends_at: NULL degilse ve gecmisteyse okul otomatik pasif sayilir
    # (bkz. _is_org_effectively_active) - status kolonu ayrica 'trial'
    # degerini de alabilir (CHECK kisiti yok, TEXT NOT NULL DEFAULT 'active').
    for col, decl in (("short_name", "TEXT"), ("type", "TEXT"), ("archived_at", "TEXT"),
                       ("user_limit", "INTEGER"), ("trial_ends_at", "TEXT")):
        if col not in org_extra_cols:
            conn.execute(f"ALTER TABLE organizations ADD COLUMN {col} {decl}")
    conn.commit()

    audit_cols = [r[1] for r in conn.execute("PRAGMA table_info(audit_logs)").fetchall()]
    if audit_cols and "metadata" not in audit_cols:
        conn.execute("ALTER TABLE audit_logs ADD COLUMN metadata TEXT")
        conn.commit()

    # admin-panel-soru-havuzu-2 bolum 10.7 (ogretmen odev sistemi: manuel/
    # otomatik/akilli). assignment_type: eski satirlar NULL kalir (mevcut
    # davranis zaten "manuel" ile ozdes, geriye donuk kod NULL/'manual'
    # ayrimini yapmiyor). assignment_questions.student_id: NULL = paylasimli
    # (manuel/otomatik - tum sinif AYNI sorulari gorur), dolu = akilli modda
    # SADECE o ogrenciye ozel soru (bkz. api_teacher_create_assignment).
    assignments_cols = [r[1] for r in conn.execute("PRAGMA table_info(assignments)").fetchall()]
    if assignments_cols and "assignment_type" not in assignments_cols:
        conn.execute("ALTER TABLE assignments ADD COLUMN assignment_type TEXT NOT NULL DEFAULT 'manual'")
        conn.commit()
    # Ödev tarifi (konu/kazanım + zorluk dağılımı) ödevle birlikte saklanır;
    # öğretmenin adla kaydettiği tarifler ayrı tabloda.
    if assignments_cols and "recipe_json" not in assignments_cols:
        conn.execute("ALTER TABLE assignments ADD COLUMN recipe_json TEXT")
        conn.commit()
    conn.execute(
        "CREATE TABLE IF NOT EXISTS assignment_recipes ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE, "
        "teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
        "name TEXT NOT NULL, recipe_json TEXT NOT NULL, created_at TEXT NOT NULL)"
    )
    conn.commit()
    aq_cols = [r[1] for r in conn.execute("PRAGMA table_info(assignment_questions)").fetchall()]
    if aq_cols and "student_id" not in aq_cols:
        conn.execute("ALTER TABLE assignment_questions ADD COLUMN student_id INTEGER REFERENCES students(id) ON DELETE CASCADE")
        conn.commit()

    # admin-panel-soru-havuzu-2 bolum 10.10: deneme analizi -> kisisel calisma
    # plani. matched_kazanim: eski deneme sisteminin serbest-metin kazanim
    # stringi (bkz. _match_kazanim_to_topic) - hangi zayif alandan geldigini
    # SEFFAF tutmak icin saklanir, iki ayri taksonomi arasinda tam id
    # eslesmesi olmadigindan (bkz. o fonksiyonun yorumu) sorgulanabilir bir
    # iz birakmak onemli.
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS personal_study_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            exam_id INTEGER,
            created_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','completed','archived')),
            generated_from TEXT NOT NULL DEFAULT 'EXAM_ANALYSIS'
        );
        CREATE TABLE IF NOT EXISTS personal_study_plan_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id INTEGER NOT NULL REFERENCES personal_study_plans(id) ON DELETE CASCADE,
            question_id INTEGER NOT NULL REFERENCES question_bank(id) ON DELETE CASCADE,
            skill_id INTEGER REFERENCES skills(id) ON DELETE SET NULL,
            matched_kazanim TEXT,
            order_index INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_psp_student ON personal_study_plans(student_id, created_at);

        -- Ana Sayfa Geliştirme Önerileri madde 9 (Bildirim Merkezi). notif_key
        -- SABİT bir tanımlayıcı (bkz. _compute_attention_items'taki 'key'
        -- alanı) - aynı olayı (ör. 'near_limit') tekrar tekrar YENİ bildirim
        -- olarak oluşturmamak için UNIQUE(user_id, notif_key). 'archived'
        -- durumundaki bir bildirim BİLİNÇLİ OLARAK bir daha güncellenmez
        -- (kullanıcı kapattı, tekrar tekrar geri gelmesin).
        CREATE TABLE IF NOT EXISTS platform_notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            notif_key TEXT NOT NULL,
            text TEXT NOT NULL,
            severity TEXT NOT NULL DEFAULT 'info',
            page TEXT,
            status TEXT NOT NULL DEFAULT 'unread' CHECK(status IN ('unread','read','archived')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(user_id, notif_key)
        );
        """
    )
    conn.commit()


def _migrate_question_bank_lifecycle(conn):
    """question_bank.status'un CHECK kisitina 'published'/'archived' ekler
    (Yetki Matrisi Faz 4 - onaylanmis bir soruyu fiilen KULLANILABILIR
    yapan ayri bir 'yayinlama' adimi + hard delete yerine arsivleme).
    SQLite CHECK kisitini dogrudan ALTER edemedigi icin _migrate_users_table
    ile AYNI kanitlanmis desen kullanilir: yeni semali bir tabloyu GECICI
    adla olustur, veriyi kopyala, ESKI TABLOYU (yeniden adlandirmadan) SIL,
    sonra geciciyi gercek isme yeniden adlandir. 'question_bank' adini
    ASLA gecici bir isme (orn. question_bank_old) YENIDEN ADLANDIRMIYORUZ -
    aksi halde ona REFERENCES question_bank(id) ile bagli
    question_booklet_numbers/assignment_questions tablolarinin FK metni
    SQLite tarafindan o gecici isme guncellenir ve tablo silinince kalici
    olarak kirilir (_migrate_users_table'daki users_old hatasinin ayni
    tuzagi, bkz. oradaki yorum)."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='question_bank'"
    ).fetchone()
    if not row or "'published'" in row["sql"]:
        return  # tablo yok (ilk kurulum, asagidaki CREATE zaten dogru) ya da zaten migrate edilmis

    cols = [r[1] for r in conn.execute("PRAGMA table_info(question_bank)").fetchall()]
    has_question_number = "question_number" in cols

    conn.executescript(
        f"""
        CREATE TABLE question_bank_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            batch_id INTEGER REFERENCES question_import_batches(id) ON DELETE SET NULL,
            display_code TEXT UNIQUE,

            subject_id INTEGER NOT NULL REFERENCES subjects(id),
            grade_level TEXT,
            topic_id INTEGER REFERENCES topics(id) ON DELETE SET NULL,
            learning_outcome_id INTEGER REFERENCES learning_outcomes(id) ON DELETE SET NULL,

            question_type TEXT,
            difficulty_level INTEGER,
            tags TEXT,
            {"question_number INTEGER," if has_question_number else ""}

            image_path TEXT NOT NULL,
            source_page_number INTEGER,
            crop_x REAL, crop_y REAL, crop_width REAL, crop_height REAL,
            question_text TEXT,

            correct_answer TEXT,
            correct_answer_source TEXT CHECK(correct_answer_source IN ('answer_key','manual','edited')),
            explanation TEXT,

            status TEXT NOT NULL DEFAULT 'pending_review'
                CHECK(status IN ('pending_review','reviewed','excluded','approved','published','archived')),
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            reviewed_at TEXT,
            published_at TEXT,
            archived_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO question_bank_new ({", ".join(cols)})
            SELECT {", ".join(cols)} FROM question_bank;
        DROP TABLE question_bank;
        ALTER TABLE question_bank_new RENAME TO question_bank;
        """
    )
    conn.commit()


def _migrate_assignment_drive_source(conn):
    """Faz 6 (edupusula-drive-entegrasyon-prompt.md bolum 5): assignment_
    questions.question_bank_id NOT NULL'du - Drive Soru Havuzu'ndan (native
    question_bank'te HICBIR satiri olmayan) bir soru bir odeve eklenemiyordu.
    SQLite NOT NULL/CHECK kisitini dogrudan ALTER edemedigi icin
    _migrate_question_bank_lifecycle ile AYNI kanitlanmis desen kullanilir:
    assignment_questions adini ASLA gecici bir isme cevirmiyoruz (baskasi
    buna REFERENCES ile baglanmadigi dogrulandi, ama yine de ayni guvenli
    desen tekrarlaniyor - bkz. o fonksiyondaki uzun yorum), once yeni semali
    gecici tabloyu olusturup veriyi kopyaliyoruz, sonra ESKI TABLOYU SILIP
    geciciyi asil isme yeniden adlandiriyoruz.

    soru_kaynagi='native_db' -> question_bank_id dolu, drive_* NULL (mevcut
    TUM satirlar bu haldeydi zaten, kopyalama sirasinda oyle isaretlenir).
    soru_kaynagi='drive_havuzu' -> question_bank_id NULL, drive_soru_
    referans_id (Sheets'teki soru_id UUID'si) dolu."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='assignment_questions'"
    ).fetchone()
    if not row or "soru_kaynagi" in row["sql"]:
        return  # tablo yok (ilk kurulum) ya da zaten migrate edilmis

    conn.execute("PRAGMA foreign_keys = OFF")

    aq_cols = [r[1] for r in conn.execute("PRAGMA table_info(assignment_questions)").fetchall()]
    has_student_id = "student_id" in aq_cols
    student_col_sql = "student_id INTEGER REFERENCES students(id) ON DELETE CASCADE," if has_student_id else ""
    student_copy_sql = ", student_id" if has_student_id else ""

    conn.executescript(
        f"""
        CREATE TABLE assignment_questions_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
            question_bank_id INTEGER REFERENCES question_bank(id) ON DELETE CASCADE,
            order_index INTEGER NOT NULL DEFAULT 0,
            {student_col_sql}
            soru_kaynagi TEXT NOT NULL DEFAULT 'native_db' CHECK(soru_kaynagi IN ('native_db','drive_havuzu')),
            drive_soru_referans_id TEXT,
            drive_file_id TEXT,
            CHECK (
                (soru_kaynagi = 'native_db' AND question_bank_id IS NOT NULL AND drive_soru_referans_id IS NULL)
                OR
                (soru_kaynagi = 'drive_havuzu' AND question_bank_id IS NULL AND drive_soru_referans_id IS NOT NULL)
            )
        );
        INSERT INTO assignment_questions_new (id, assignment_id, question_bank_id, order_index{student_copy_sql}, soru_kaynagi)
            SELECT id, assignment_id, question_bank_id, order_index{student_copy_sql}, 'native_db' FROM assignment_questions;
        DROP TABLE assignment_questions;
        ALTER TABLE assignment_questions_new RENAME TO assignment_questions;
        """
    )
    conn.commit()


def _migrate_assignment_submissions_drive_source(conn):
    """assignment_submissions icin AYNI gerekce/desen (bkz.
    _migrate_assignment_drive_source) - bir ogrenci Drive havuzundan gelen
    bir soruya cevap verdiginde bu tabloya da yazilabilmeli.

    Orijinal UNIQUE(assignment_id, student_id, question_bank_id) dogrudan
    tasinamiyor: question_bank_id artik drive_havuzu satirlarinda HER ZAMAN
    NULL olacak, ve SQL'de bir UNIQUE kisitinda NULL hicbir seyle (bir baska
    NULL ile bile) 'esit' sayilmadigindan boyle bir kisit ayni ogrencinin
    ayni Drive sorusuna birden fazla cevap kaydetmesini ENGELLEMEZ. Bunun
    yerine iki AYRI kismi (partial) unique index kullanilir - proje zaten
    question_curriculum_tags.idx_qct_one_primary'de ayni WHERE'li-unique-
    index desenini kullaniyor."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='assignment_submissions'"
    ).fetchone()
    if not row or "soru_kaynagi" in row["sql"]:
        return

    conn.execute("PRAGMA foreign_keys = OFF")

    conn.executescript(
        """
        CREATE TABLE assignment_submissions_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            question_bank_id INTEGER REFERENCES question_bank(id) ON DELETE CASCADE,
            answer TEXT,
            is_correct INTEGER,
            submitted_at TEXT NOT NULL,
            soru_kaynagi TEXT NOT NULL DEFAULT 'native_db' CHECK(soru_kaynagi IN ('native_db','drive_havuzu')),
            drive_soru_referans_id TEXT,
            CHECK (
                (soru_kaynagi = 'native_db' AND question_bank_id IS NOT NULL AND drive_soru_referans_id IS NULL)
                OR
                (soru_kaynagi = 'drive_havuzu' AND question_bank_id IS NULL AND drive_soru_referans_id IS NOT NULL)
            )
        );
        INSERT INTO assignment_submissions_new (id, assignment_id, student_id, question_bank_id, answer, is_correct, submitted_at, soru_kaynagi)
            SELECT id, assignment_id, student_id, question_bank_id, answer, is_correct, submitted_at, 'native_db' FROM assignment_submissions;
        DROP TABLE assignment_submissions;
        ALTER TABLE assignment_submissions_new RENAME TO assignment_submissions;
        CREATE UNIQUE INDEX idx_as_native_unique ON assignment_submissions(assignment_id, student_id, question_bank_id)
            WHERE soru_kaynagi = 'native_db';
        CREATE UNIQUE INDEX idx_as_drive_unique ON assignment_submissions(assignment_id, student_id, drive_soru_referans_id)
            WHERE soru_kaynagi = 'drive_havuzu';
        """
    )
    conn.commit()


def _migrate_question_import_batches_progress(conn):
    """question_import_batches'e sayfa-bazlı gerçek ilerleme
    (pages_processed) ve kalıcı/DB-tabanlı iptal bayrağı (cancel_requested)
    ekler, status CHECK kısıtına 'cancelled' ekler (ayrı, dürüst bir durum -
    öncesinde iptal 'failed' ile karıştırılıyordu). SQLite CHECK kısıtını
    doğrudan ALTER edemediği için _migrate_question_bank_lifecycle ile AYNI
    kanıtlanmış desen kullanılır: question_import_batches'i ASLA geçici bir
    isme yeniden adlandırmıyoruz - aksi halde ona REFERENCES
    question_import_batches(id) ile bağlı question_bank'in FK metni SQLite
    tarafından o geçici isme güncellenir ve tablo silinince kalıcı olarak
    kırılır (bkz. _migrate_question_bank_lifecycle'daki aynı yorum)."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='question_import_batches'"
    ).fetchone()
    if not row or "'cancelled'" in row["sql"]:
        return  # tablo yok (ilk kurulum, yukarıdaki CREATE zaten doğru) ya da zaten migrate edilmiş

    # booklet_code bu fonksiyondan HEMEN önce (yukarıdaki ALTER bloğunda)
    # garanti ediliyor, bu yüzden burada koşulsuz var sayılabilir.
    # error_message ise ya YOK (prod, henüz bu satıra hiç gelmedi) ya da
    # ÖNCEKİ bir sürümün ALTER'ıyla zaten eklenmiş (staging) - iki
    # durumu da tek kod yoluyla doğru kopyalamak için dinamik kontrol edilir.
    cols = [r[1] for r in conn.execute("PRAGMA table_info(question_import_batches)").fetchall()]
    select_cols = ["id", "organization_id", "uploaded_by", "source_filename", "page_count",
                   "status", "booklet_code", "created_at"]
    if "error_message" in cols:
        select_cols.append("error_message")

    # KRİTİK: SQLite, foreign_keys AÇIKKEN bir tabloyu DROP ederken, ona
    # REFERENCES ile bağlı satırların ON DELETE aksiyonunu (burada
    # question_bank.batch_id için SET NULL) TÜM satırlar siliniyormuş GİBİ
    # tetikler - yani DROP TABLE question_import_batches, 72 sorunun
    # batch_id'sini SESSİZCE NULL'a çevirebilirdi (gerçek bir DB kopyası
    # üzerinde test edilirken yakalandı). init_db()'nin bağlantısı zaten
    # foreign_keys=OFF ile açılıyor (bkz. init_db, get_db'nin aksine) ama
    # buna ÖRTÜK olarak güvenmek yerine burada AÇIKÇA kapatıyoruz - bu
    # migration'ın doğruluğu çağıranın pragma durumuna bağlı kalmasın.
    conn.execute("PRAGMA foreign_keys = OFF")

    conn.executescript(
        f"""
        CREATE TABLE question_import_batches_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            uploaded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            source_filename TEXT NOT NULL,
            page_count INTEGER,
            pages_processed INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'processing'
                CHECK(status IN ('processing','ready_for_review','completed','failed','cancelled')),
            error_message TEXT,
            cancel_requested INTEGER NOT NULL DEFAULT 0,
            booklet_code TEXT NOT NULL DEFAULT 'A',
            created_at TEXT NOT NULL
        );
        INSERT INTO question_import_batches_new ({", ".join(select_cols)})
            SELECT {", ".join(select_cols)} FROM question_import_batches;
        DROP TABLE question_import_batches;
        ALTER TABLE question_import_batches_new RENAME TO question_import_batches;
        """
    )
    conn.commit()


def _migrate_question_import_batches_queue(conn):
    """question_import_batches.status CHECK kısıtına 'queued' ekler ve
    kuyruğa alınmış bir işi DAHA SONRA (isteğin kendi HTTP çağrısı çoktan
    bitmiş, hatta sunucu yeniden başlamış olabilir) yeniden başlatabilmek
    için gereken subject_id/grade_level/grade_level_id sütunlarını ekler -
    bunlar eskiden sadece api_question_bank_upload'ın kendi yerel
    değişkenleriydi, hiçbir yerde saklanmıyordu.

    Redis/Celery gibi ayrı bir iş kuyruğu servisi KURULMUYOR - proje zaten
    SQLite+WAL'i (bkz. cancel_requested/pages_processed deseni) durum
    deposu olarak kullanıyor, 'queued' de aynı deponun bir değeri; sadece
    _try_start_next_queued_batch bunu okuyup bir sonraki işi başlatıyor.

    Aynı kanıtlanmış tablo-yeniden-kurma deseni (bkz.
    _migrate_question_import_batches_progress'teki uzun yorum - question_bank
    tablosunun buna REFERENCES ile bağlı olması yüzden bu tabloyu ASLA geçici
    bir isme yeniden adlandırmıyoruz)."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='question_import_batches'"
    ).fetchone()
    if not row or "'queued'" in row["sql"]:
        return  # tablo yok ya da zaten migrate edilmiş

    cols = [r[1] for r in conn.execute("PRAGMA table_info(question_import_batches)").fetchall()]
    select_cols = [c for c in cols if c not in ("subject_id", "grade_level", "grade_level_id")]

    conn.execute("PRAGMA foreign_keys = OFF")
    conn.executescript(
        f"""
        CREATE TABLE question_import_batches_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            uploaded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            source_filename TEXT NOT NULL,
            page_count INTEGER,
            pages_processed INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'processing'
                CHECK(status IN ('queued','processing','ready_for_review','completed','failed','cancelled')),
            error_message TEXT,
            cancel_requested INTEGER NOT NULL DEFAULT 0,
            booklet_code TEXT NOT NULL DEFAULT 'A',
            deleted_at TEXT,
            deleted_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            subject_id INTEGER REFERENCES subjects(id),
            grade_level TEXT,
            grade_level_id INTEGER REFERENCES grade_levels(id),
            created_at TEXT NOT NULL
        );
        INSERT INTO question_import_batches_new ({", ".join(select_cols)})
            SELECT {", ".join(select_cols)} FROM question_import_batches;
        DROP TABLE question_import_batches;
        ALTER TABLE question_import_batches_new RENAME TO question_import_batches;
        CREATE INDEX IF NOT EXISTS idx_qib_org_status ON question_import_batches(organization_id, status);
        """
    )
    conn.commit()


def _get_default_org_id(conn):
    row = conn.execute("SELECT id FROM organizations LIMIT 1").fetchone()
    if row:
        return row["id"]
    now = datetime.now().isoformat()
    conn.execute(
        "INSERT INTO organizations (name, slug, status, created_at, updated_at) VALUES (?,?,?,?,?)",
        ("EduPusula Okulu", "edupusula-okulu", "active", now, now),
    )
    conn.commit()
    return conn.execute("SELECT id FROM organizations LIMIT 1").fetchone()["id"]


def _current_org_id(db):
    """Oturumdaki kullanıcının kurum id'si; yoksa varsayılan kuruma düşer
    (tek-kurumlu kurulumlar için)."""
    org_row = db.execute(
        "SELECT organization_id FROM users WHERE id=?", (session["user_id"],)
    ).fetchone()
    if org_row and org_row["organization_id"]:
        return org_row["organization_id"]
    if has_permission(db, session["user_id"], "organization.manage"):
        raw = request.args.get("school_id")
        if raw:
            try:
                org_id = int(raw)
            except (TypeError, ValueError):
                return None
            exists = db.execute("SELECT 1 FROM organizations WHERE id = ?", (org_id,)).fetchone()
            if exists:
                return org_id
        return _get_default_org_id(db)
    return _get_default_org_id(db)


def _effective_org_id(db):
    """Bir Kullanicilar/Ogrenciler/Denemeler ucunun ISLEM YAPACAGI okulu cozer.

    - "organization.manage" iznine sahip kullanicilar (her zaman super_admin;
      ayrica platform sahibi oldugu icin bu izin EK OLARAK verilmis, legacy
      role='admin' kalan bir "hibrit" okul admini de) ?school_id= query
      param'i ile ACIKCA baska bir okulu secebilir.
    - school_id verilmemisse: bu izne sahip olsa bile kendi organization_id'sine
      (varsa) doner - saf platform hesabinin (organization_id NULL) kendi
      okulu yoktur, None doner (cagiran taraf bunu 400 olarak islemeli).
    - bu izne sahip OLMAYAN her rol (normal admin/teacher-delege): query
      param'i TAMAMEN YOK SAYILIR - kendi organization_id'sine sabittir.
      Aksi halde bir okul admini/delegesi URL'e baska bir school_id
      yapistirip baska okulun hesaplarini yonetebilirdi (okul-arasi IDOR)."""
    if has_permission(db, session["user_id"], "organization.manage"):
        raw = request.args.get("school_id")
        if raw:
            try:
                org_id = int(raw)
            except (TypeError, ValueError):
                return None
            exists = db.execute("SELECT 1 FROM organizations WHERE id = ?", (org_id,)).fetchone()
            return org_id if exists else None
        own_row = db.execute(
            "SELECT organization_id FROM users WHERE id=?", (session["user_id"],)
        ).fetchone()
        return own_row["organization_id"] if own_row else None
    return _current_org_id(db)


# ============================================================
# Coklu okul: client (tarayici IndexedDB) tarafinda uretilen
# students/exams/results id'lerinin okullar arasi CAKISMAMASI
# ============================================================
# students.id/exams.id/results.id sunucuda degil, adminin tarayicisindaki
# Dexie/IndexedDB otomatik-artan sayaclarindan gelir (bkz. api_admin_sync).
# Her okulun kendi tarayicisi 1'den baslar - ikinci bir okul senkron olunca
# "ogrenci #1"i ilk okulun "ogrenci #1"iyle ayni PRIMARY KEY'e carpar.
#
# Bunu, PRIMARY KEY'i bilesik (organization_id, id) yapip her foreign key'i
# (ozellikle parent_students.student_id REFERENCES students(id), tekil
# sutunun UNIQUE olmasina dayanir) yeniden kurmak yerine, her okula devasa
# bir id "bloku" ayirarak cozuyoruz: id'ler artik sunucuda
# `client_id + (organization_id-1) * ORG_ID_BLOCK_SIZE` olarak saklanir.
# Bu sayede id GERCEKTEN global olarak benzersiz olur, mevcut tekil-sutunlu
# PRIMARY KEY/FOREIGN KEY tanimlarinin HICBIRINE dokunmaya gerek kalmaz.
# 1. okul (mevcut gercek veri) icin offset SIFIRDIR - id'ler bugunku gibi
# aynen kalir, hicbir gocun/veri donusumunun gerekmedigi anlamina gelir.
ORG_ID_BLOCK_SIZE = 10_000_000


def _org_scoped_id(org_id, client_id):
    """Bir okulun tarayicisindan gelen ham id'yi (client_id) o okula ayrilmis
    global-benzersiz id blogu icine tasir. client_id None/0 ise (beklenmez
    ama savunmaci) oldugu gibi dondurur."""
    if not client_id:
        return client_id
    return int(client_id) + (int(org_id) - 1) * ORG_ID_BLOCK_SIZE


# Platform sahibinin bir okula DOGRUDAN (o okulun kendi tarayicisi disinda)
# ekledigi ogrenci/deneme/sonuc kayitlari icin, o okulun ID blogunun EN UST
# 1 milyonluk alt-araligi rezerve edilir. Bir okulun tarayici sayaci
# (Dexie auto-increment) buraya pratikte asla ulasmaz (milyonlarca kayit
# gerekir), bu yuzden browser_sync ve platform_admin kaynakli id'ler
# CAKISMAZ - ayrica bkz. yukaridaki ORG_ID_BLOCK_SIZE yorumu.
PLATFORM_ADMIN_ID_RESERVE_START = 9_000_000


def _platform_admin_next_id(db, table, org_id):
    """table icin, org_id'ye ayrilmis rezerve id alt-araliginda bir sonraki
    (kullanilmamis) global-benzersiz id'yi dondurur."""
    org_id = int(org_id)
    # MAX(id)+1 okuma-sonra-yazma: iki es zamanli istek ayni id'yi alip
    # birinin "UNIQUE constraint failed" ile 500 vermesini engellemek icin
    # yazma kilidini simdi al (commit'e kadar tutulur, busy_timeout bekler).
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    range_start = _org_scoped_id(org_id, PLATFORM_ADMIN_ID_RESERVE_START)
    range_end = _org_scoped_id(org_id, ORG_ID_BLOCK_SIZE - 1)
    row = db.execute(
        f"SELECT MAX(id) FROM {table} WHERE id >= ? AND id <= ?",
        (range_start, range_end),
    ).fetchone()
    current_max = row[0]
    next_id = (current_max + 1) if current_max else range_start
    if next_id > range_end:
        raise ValueError(f"{table} icin platform-admin id rezervi doldu (org {org_id})")
    return next_id


def _seed_reference_data(conn):
    """Statik referans veriler: kurum, roller, izinler, dersler, eğitim yılı.
    Hepsi INSERT OR IGNORE ile idempotent - tekrar tekrar çağrılması güvenli."""
    now = datetime.now().isoformat()
    org_id = _get_default_org_id(conn)

    # super_admin hicbir okula ait degildir (organization_id = NULL kalmali) -
    # aksi halde her sunucu yeniden baslatmasinda yanlislikla varsayilan
    # okula atanir ve _current_org_id o okula sabitlenmis gibi davranir. Ayni
    # istisna, "organization.manage" iznine sahip (platform sahibi) ama
    # BILEREK kendi okulu olmayan hesaplar icin de gecerli (bkz. admin'in
    # kendi okulunun kaldirilmasi) - bunlar da super_admin gibi her zaman
    # NULL kalmali, aksi halde her yeniden baslatmada arsivlenmis/varsayilan
    # okula sessizce geri baglanirlardi.
    conn.execute(
        "UPDATE users SET organization_id = ? WHERE organization_id IS NULL AND role != 'super_admin' "
        "AND id NOT IN ("
        "  SELECT ur.user_id FROM user_roles ur "
        "  JOIN role_permissions rp ON rp.role_id = ur.role_id "
        "  JOIN permissions p ON p.id = rp.permission_id "
        "  WHERE p.name = 'organization.manage'"
        ")",
        (org_id,),
    )
    conn.execute("UPDATE students SET organization_id = ? WHERE organization_id IS NULL", (org_id,))
    conn.execute("UPDATE exams SET organization_id = ? WHERE organization_id IS NULL", (org_id,))
    conn.execute("UPDATE results SET organization_id = ? WHERE organization_id IS NULL", (org_id,))

    for role_name in ROLE_SEED:
        conn.execute("INSERT OR IGNORE INTO roles (name) VALUES (?)", (role_name,))
    for perm_name in PERMISSION_SEED:
        conn.execute("INSERT OR IGNORE INTO permissions (name) VALUES (?)", (perm_name,))
    for role_name, perms in ROLE_PERMISSIONS_SEED.items():
        role_row = conn.execute("SELECT id FROM roles WHERE name=?", (role_name,)).fetchone()
        for perm_name in perms:
            perm_row = conn.execute("SELECT id FROM permissions WHERE name=?", (perm_name,)).fetchone()
            conn.execute(
                "INSERT OR IGNORE INTO role_permissions (role_id, permission_id) VALUES (?,?)",
                (role_row["id"], perm_row["id"]),
            )

    # Gecmiste INSTITUTION_ADMIN'e yanlislikla verilmis "organization.manage"
    # iznini var olan veritabanlarindan temizle (yukaridaki INSERT OR IGNORE
    # bunu bir daha eklemez ama zaten var olan satiri silmez de). Idempotent -
    # satir yoksa no-op.
    conn.execute(
        "DELETE FROM role_permissions WHERE role_id = (SELECT id FROM roles WHERE name='INSTITUTION_ADMIN') "
        "AND permission_id = (SELECT id FROM permissions WHERE name='organization.manage')"
    )
    # Ayni sekilde: "admins.manage" ilk eklendiginde PLATFORM_ONLY_PERMISSIONS'a
    # dahil edilmemis olabilir (yukaridaki INSERT OR IGNORE bu satiri o zaman
    # eklemis olabilir) - okul adminlerinin baska admin hesabi olusturabilmesi
    # gibi bir yetki yukselmesine yol acmamasi icin idempotent temizlik.
    conn.execute(
        "DELETE FROM role_permissions WHERE role_id = (SELECT id FROM roles WHERE name='INSTITUTION_ADMIN') "
        "AND permission_id = (SELECT id FROM permissions WHERE name='admins.manage')"
    )

    for code, name in SUBJECT_SEED:
        conn.execute("INSERT OR IGNORE INTO subjects (code, name) VALUES (?,?)", (code, name))

    _load_curriculum_seed(conn)

    if not conn.execute("SELECT id FROM academic_years WHERE is_active = 1 LIMIT 1").fetchone():
        conn.execute(
            "INSERT INTO academic_years (organization_id, name, is_active, created_at, updated_at) VALUES (?,?,?,?,?)",
            (org_id, "2025-2026", 1, now, now),
        )
    conn.commit()
    return org_id


def _sync_user_roles_and_profiles(conn, org_id):
    now = datetime.now().isoformat()
    for u in conn.execute("SELECT id, role FROM users").fetchall():
        new_role = LEGACY_ROLE_TO_NEW_ROLE.get(u["role"])
        if not new_role:
            continue
        role_row = conn.execute("SELECT id FROM roles WHERE name=?", (new_role,)).fetchone()
        conn.execute("INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?,?)", (u["id"], role_row["id"]))
        if u["role"] == "teacher":
            conn.execute(
                "INSERT OR IGNORE INTO teacher_profiles (user_id, organization_id, created_at, updated_at) VALUES (?,?,?,?)",
                (u["id"], org_id, now, now),
            )
        elif u["role"] == "parent":
            conn.execute(
                "INSERT OR IGNORE INTO parent_profiles (user_id, organization_id, created_at, updated_at) VALUES (?,?,?,?)",
                (u["id"], org_id, now, now),
            )
    conn.commit()


def _sync_new_users(conn, user_ids):
    """Yeni acilan kullanici(lar) icin run_v2_migration'in YALNIZCA o
    kullanicilara dokunan kismi: user_roles, ogretmen/veli profili, ogretmenin
    sinif baglantisi (teacher_classes), ogrenci hesabinin student_profiles'a
    baglanmasi. 2026-11-10: kayit/hesap acma uclari tum okullari yeniden kuran
    run_v2_migration'i cagiriyordu (VM'de ~30-40 s yazma kilidi) - ayni anda
    giris yapan ogrencilerin yazmalari "database is locked" ile dusuyor, kayit
    istekleri zaman asimina ugruyordu. Turetilmis sinav tablolari bir sonraki
    okul senkronunda zaten yeniden kurulur."""
    ids = [int(u) for u in (user_ids or []) if u]
    if not ids:
        return
    conn.row_factory = sqlite3.Row
    now = datetime.now().isoformat()
    ay = conn.execute("SELECT id FROM academic_years WHERE is_active = 1 LIMIT 1").fetchone()
    placeholders = ",".join("?" * len(ids))
    for u in conn.execute(
        f"SELECT id, role, organization_id, class_name, student_id FROM users WHERE id IN ({placeholders})", ids
    ).fetchall():
        new_role = LEGACY_ROLE_TO_NEW_ROLE.get(u["role"])
        if new_role:
            role_row = conn.execute("SELECT id FROM roles WHERE name=?", (new_role,)).fetchone()
            if role_row:
                conn.execute("INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?,?)", (u["id"], role_row["id"]))
        org = u["organization_id"] or _get_default_org_id(conn)
        if u["role"] == "teacher":
            conn.execute(
                "INSERT OR IGNORE INTO teacher_profiles (user_id, organization_id, created_at, updated_at) VALUES (?,?,?,?)",
                (u["id"], org, now, now),
            )
            if ay and u["class_name"]:
                for cn in [c.strip() for c in str(u["class_name"]).split(",") if c.strip()] or [u["class_name"]]:
                    cls = conn.execute(
                        "SELECT id FROM classes WHERE name=? AND academic_year_id=? LIMIT 1", (cn, ay["id"])
                    ).fetchone()
                    if cls:
                        conn.execute(
                            "INSERT OR IGNORE INTO teacher_classes (teacher_id, class_id, academic_year_id, created_at) VALUES (?,?,?,?)",
                            (u["id"], cls["id"], ay["id"], now),
                        )
        elif u["role"] == "parent":
            conn.execute(
                "INSERT OR IGNORE INTO parent_profiles (user_id, organization_id, created_at, updated_at) VALUES (?,?,?,?)",
                (u["id"], org, now, now),
            )
        elif u["role"] == "student" and u["student_id"]:
            conn.execute("UPDATE student_profiles SET user_id=?, updated_at=? WHERE legacy_student_id=?",
                         (u["id"], now, u["student_id"]))
    conn.commit()


def sync_derived_tables(conn, org_id):
    """students/exams/results (asıl kaynak) verisinden normalize edilmiş
    tabloları yeniden kurar. init_db()'de VE her /api/admin/sync sonrasında
    çağrılır - böylece iki katman hep tutarlı kalır."""
    now = datetime.now().isoformat()
    ay = conn.execute("SELECT id FROM academic_years WHERE is_active = 1 LIMIT 1").fetchone()
    ay_id = ay["id"]

    # --- classes: öğrenci + öğretmen class_name alanlarından türet ---
    class_names = set()
    for r in conn.execute("SELECT DISTINCT class_name FROM students WHERE class_name IS NOT NULL AND class_name != ''"):
        class_names.add(r["class_name"])
    for r in conn.execute("SELECT DISTINCT class_name FROM users WHERE role='teacher' AND class_name IS NOT NULL AND class_name != ''"):
        class_names.add(r["class_name"])
    for cn in class_names:
        conn.execute(
            "INSERT OR IGNORE INTO classes (organization_id, name, academic_year_id, status, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?)",
            (org_id, cn, ay_id, "active", now, now),
        )

    def class_id_for(name):
        if not name:
            return None
        row = conn.execute(
            "SELECT id FROM classes WHERE organization_id=? AND name=? AND academic_year_id=?", (org_id, name, ay_id)
        ).fetchone()
        return row["id"] if row else None

    def subject_id_for(code):
        row = conn.execute("SELECT id FROM subjects WHERE code=?", (code,)).fetchone()
        if row:
            return row["id"]
        conn.execute("INSERT INTO subjects (code, name) VALUES (?,?)", (code, code))
        return conn.execute("SELECT id FROM subjects WHERE code=?", (code,)).fetchone()["id"]

    # --- teacher_classes: tamamen türetilmiş, güvenle yeniden kurulur ---
    conn.execute("DELETE FROM teacher_classes WHERE academic_year_id = ?", (ay_id,))
    for r in conn.execute("SELECT id, class_name FROM users WHERE role='teacher' AND class_name IS NOT NULL AND class_name != ''"):
        cid = class_id_for(r["class_name"])
        if cid:
            conn.execute(
                "INSERT OR IGNORE INTO teacher_classes (teacher_id, class_id, academic_year_id, created_at) VALUES (?,?,?,?)",
                (r["id"], cid, ay_id, now),
            )

    # --- student_profiles (upsert) + student_enrollments (geçmiş korunur) ---
    for s in conn.execute("SELECT id, school_number, first_name, last_name, class_name FROM students").fetchall():
        user_row = conn.execute("SELECT id FROM users WHERE role='student' AND student_id=?", (s["id"],)).fetchone()
        user_id = user_row["id"] if user_row else None
        existing = conn.execute("SELECT id FROM student_profiles WHERE legacy_student_id=?", (s["id"],)).fetchone()
        if existing:
            profile_id = existing["id"]
            conn.execute(
                "UPDATE student_profiles SET first_name=?, last_name=?, student_number=?, user_id=?, "
                "organization_id=?, updated_at=? WHERE id=?",
                (s["first_name"], s["last_name"], s["school_number"], user_id, org_id, now, profile_id),
            )
        else:
            conn.execute(
                "INSERT INTO student_profiles (user_id, organization_id, legacy_student_id, student_number, "
                "first_name, last_name, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (user_id, org_id, s["id"], s["school_number"], s["first_name"], s["last_name"], "active", now, now),
            )
            profile_id = conn.execute("SELECT id FROM student_profiles WHERE legacy_student_id=?", (s["id"],)).fetchone()["id"]

        cid = class_id_for(s["class_name"])
        if cid:
            active_enr = conn.execute(
                "SELECT id, class_id FROM student_enrollments WHERE student_id=? AND status='active'", (profile_id,)
            ).fetchone()
            if not active_enr or active_enr["class_id"] != cid:
                if active_enr:
                    conn.execute(
                        "UPDATE student_enrollments SET status='completed', end_date=? WHERE id=?",
                        (now, active_enr["id"]),
                    )
                conn.execute(
                    "INSERT INTO student_enrollments (student_id, class_id, academic_year_id, start_date, status, created_at) "
                    "VALUES (?,?,?,?,?,?)",
                    (profile_id, cid, ay_id, now, "active", now),
                )

    # --- exam_subjects / exam_results / exam_subject_results / questions /
    #     student_question_results: tamamen türetilmiş -> her seferinde yeniden kur ---
    conn.execute("DELETE FROM exam_subject_results")
    conn.execute("DELETE FROM exam_results")
    conn.execute("DELETE FROM student_question_results")
    conn.execute("DELETE FROM questions")
    conn.execute("DELETE FROM exam_subjects")

    exam_rows = conn.execute("SELECT id, data_json FROM exams").fetchall()
    # Ogrencisi olmayan (yetim) sonuclar atlanir: exam_results.student_id ->
    # students FK'si yuzunden tek bir yetim sonuc butun yeniden kurulumu
    # (ve o okulun her senkronunu) "FOREIGN KEY constraint failed" ile
    # dusuruyordu (or. admin, platform sonucu olan bir ogrenciyi sildiginde).
    result_rows_all = conn.execute(
        "SELECT r.id, r.student_id, r.exam_id, r.data_json FROM results r "
        "JOIN students s ON s.id = r.student_id"
    ).fetchall()

    for exam in exam_rows:
        exam_data = json.loads(exam["data_json"]) if exam["data_json"] else {}
        topic_map = exam_data.get("topicMap") or {}
        exam_results_for_exam = [r for r in result_rows_all if r["exam_id"] == exam["id"]]

        subject_keys = set()
        for r in exam_results_for_exam:
            rdata = json.loads(r["data_json"]) if r["data_json"] else {}
            subject_keys.update((rdata.get("subjects") or {}).keys())

        question_id_by_subject_idx = {}
        for skey in subject_keys:
            sid = subject_id_for(skey)
            entries = topic_map.get(skey) or []
            conn.execute(
                "INSERT OR IGNORE INTO exam_subjects (exam_id, subject_id, question_count) VALUES (?,?,?)",
                (exam["id"], sid, len(entries) or None),
            )
            for idx, tinfo in enumerate(entries):
                conn.execute(
                    "INSERT INTO questions (exam_id, subject_id, question_number, topic) VALUES (?,?,?,?)",
                    (exam["id"], sid, tinfo.get("dizilim") or (idx + 1), tinfo.get("kazanim")),
                )
                question_id_by_subject_idx[(skey, idx)] = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

        for r in exam_results_for_exam:
            rdata = json.loads(r["data_json"]) if r["data_json"] else {}
            subjects = rdata.get("subjects") or {}
            total_net = calc_total_net(subjects)
            tc = sum((v or {}).get("correct") or 0 for v in subjects.values())
            tw = sum((v or {}).get("wrong") or 0 for v in subjects.values())
            tb = sum((v or {}).get("blank") or 0 for v in subjects.values())
            conn.execute(
                "INSERT OR IGNORE INTO exam_results (exam_id, student_id, total_correct, total_wrong, total_blank, "
                "total_net, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (exam["id"], r["student_id"], tc, tw, tb, total_net, now, now),
            )
            exam_result_id = conn.execute(
                "SELECT id FROM exam_results WHERE exam_id=? AND student_id=?", (exam["id"], r["student_id"])
            ).fetchone()["id"]
            for skey, sdata in subjects.items():
                sid = subject_id_for(skey)
                sdata = sdata or {}
                conn.execute(
                    "INSERT OR IGNORE INTO exam_subject_results (exam_result_id, subject_id, correct, wrong, blank, net) "
                    "VALUES (?,?,?,?,?,?)",
                    (exam_result_id, sid, sdata.get("correct"), sdata.get("wrong"), sdata.get("blank"), sdata.get("net")),
                )
                for idx, ans in enumerate(sdata.get("answers") or []):
                    qid = question_id_by_subject_idx.get((skey, idx))
                    if qid and ans:
                        conn.execute(
                            "INSERT OR IGNORE INTO student_question_results (student_id, question_id, answer, "
                            "is_correct, created_at) VALUES (?,?,?,?,?)",
                            (r["student_id"], qid, ans, 1 if ans == "D" else 0, now),
                        )

    # --- performance_insights (Başarı Pusulası) - mevcut _build_compass mantığı yeniden kullanılır ---
    conn.execute("DELETE FROM performance_insights")
    insight_type_map = {"strong": "STRONG", "developing": "IMPROVING", "attention": "WATCH", "priority": "PRIORITY"}
    for s in conn.execute("SELECT id FROM students").fetchall():
        report = _build_student_report(conn, s["id"], with_ranks=False)
        if not report:
            continue
        exam_count = len(report.get("results") or [])
        compass = report.get("compass") or {}
        for bucket, insight_type in insight_type_map.items():
            for item in compass.get(bucket, []):
                subject_id = subject_id_for(item["subjectKey"]) if item.get("subjectKey") else None
                if bucket == "developing":
                    confidence = min(1.0, (item.get("delta") or 0) / 10)
                else:
                    confidence = (item.get("successRate") or 0) / 100
                conn.execute(
                    "INSERT INTO performance_insights (student_id, subject_id, topic, insight_type, "
                    "confidence_level, based_on_exam_count, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                    (s["id"], subject_id, item.get("kazanim"), insight_type, round(confidence, 2), exam_count, now, now),
                )
    conn.commit()


def run_v2_migration(conn):
    """Tek giriş noktası: yeni tabloları oluştur, referans veriyi doldur,
    kullanıcı rollerini/profillerini eşitle, türetilmiş tabloları yeniden kur.
    init_db() ve /api/admin/sync tarafından çağrılır - tamamen idempotent."""
    conn.row_factory = sqlite3.Row
    _create_v2_tables(conn)
    _create_question_bank_tables(conn)
    _create_invite_tables(conn)
    _create_optical_templates_table(conn)
    _create_omr_tables(conn)
    _migrate_omr_question_count_range(conn)
    _migrate_omr_question_count_free_range(conn)
    _migrate_omr_question_count_max_100(conn)
    org_id = _seed_reference_data(conn)
    _sync_user_roles_and_profiles(conn, org_id)
    sync_derived_tables(conn, org_id)
    return org_id


def log_audit(db, action, resource_type=None, resource_id=None, user_id=None):
    """Kritik işlemleri denetim kaydına yazar. Asla asıl işlemi bozmamalıdır -
    bu yüzden herhangi bir hata sessizce yutulur (audit logging best-effort)."""
    try:
        acting_user_id = user_id or session.get("user_id")
        org_row = db.execute(
            "SELECT organization_id FROM users WHERE id=?", (acting_user_id,)
        ).fetchone() if acting_user_id else None
        # super_admin'in organization_id'si NULL'dur - bu dogru/beklenen bir
        # deger (bir okula ait olmayan islem), varsayilan okula duselerek
        # gizlenmemeli.
        org_id = org_row["organization_id"] if org_row else None
        db.execute(
            "INSERT INTO audit_logs (organization_id, user_id, action, resource_type, resource_id, ip_address, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (org_id, acting_user_id, action, resource_type, resource_id,
             _client_ip(), datetime.now().isoformat()),
        )
        db.commit()
    except Exception:
        pass


# Trial suresi dolan/dolmak uzere olan okullar icin ayri bir zamanlanmis is
# (cron/scheduler) bu projede yok (bkz. server infra notlari) - bu yuzden
# platform sahibinin okullari GORDUGU/bir okulun kullanicisinin GIRIS YAPMAYA
# CALISTIGI her an bu kontrolu tetikleriz (bkz. cagiran yerler: api_login,
# api_superadmin_list_organizations).
TRIAL_EXPIRY_WARNING_DAYS = 3


def _process_trial_lifecycle(db):
    """1) Suresi gecmis 'trial' okullari otomatik 'inactive' yapar (bolum 4 -
    o okulun kullanicilari bir sonraki giris denemesinde/zaten aktif
    session'lari organization status kontrolunden gecemeyip engellenir).
    2) Suresi TRIAL_EXPIRY_WARNING_DAYS gun icinde dolacak okullar icin log
    akisina bir uyari dusurur - ayni okul icin 24 saatte bir defadan fazla
    tekrar etmesini (her sayfa yenilemesinde spam) onlemek icin son 24 saatte
    ayni uyari zaten atilmis mi diye once kontrol eder."""
    now = datetime.now()
    now_iso = now.isoformat()

    expired = db.execute(
        "SELECT id FROM organizations WHERE status = 'trial' AND trial_ends_at IS NOT NULL AND trial_ends_at < ?",
        (now_iso,),
    ).fetchall()
    for row in expired:
        db.execute(
            "UPDATE organizations SET status = 'inactive', updated_at = ? WHERE id = ?",
            (now_iso, row["id"]),
        )
        log_audit(db, "ORGANIZATION_TRIAL_EXPIRED", resource_type="organization", resource_id=row["id"])

    soon_cutoff = (now + timedelta(days=TRIAL_EXPIRY_WARNING_DAYS)).isoformat()
    warn_since = (now - timedelta(hours=24)).isoformat()
    soon = db.execute(
        "SELECT id FROM organizations WHERE status = 'trial' AND trial_ends_at IS NOT NULL "
        "AND trial_ends_at >= ? AND trial_ends_at <= ?",
        (now_iso, soon_cutoff),
    ).fetchall()
    for row in soon:
        already_warned = db.execute(
            "SELECT 1 FROM audit_logs WHERE action = 'ORGANIZATION_TRIAL_EXPIRING_SOON' "
            "AND resource_type = 'organization' AND resource_id = ? AND created_at > ? LIMIT 1",
            (row["id"], warn_since),
        ).fetchone()
        if not already_warned:
            log_audit(db, "ORGANIZATION_TRIAL_EXPIRING_SOON", resource_type="organization", resource_id=row["id"])
    db.commit()


def _org_student_count(db, org_id):
    return db.execute(
        "SELECT COUNT(*) AS c FROM students WHERE organization_id = ?", (org_id,)
    ).fetchone()["c"]


def init_db():
    os.makedirs(QUESTION_IMAGES_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")  # bkz. get_db() - dosya genelinde kalici bir ayar

    # 1) Önce 'users' tablosunu oluştur/düzelt - diğer tablolar buna FK ile
    #    bağlı olacağı için bu adım kesinlikle önce tamamlanmalı.
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('super_admin','admin','teacher','parent','student')),
            display_name TEXT,
            class_name TEXT,
            student_id INTEGER,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT
        );
        """
    )
    _migrate_users_table(conn)

    # 2) Şimdi geri kalan tabloları oluştur (users artık kararlı/final halinde).
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY,
            school_number TEXT,
            first_name TEXT,
            last_name TEXT,
            class_name TEXT
        );

        CREATE TABLE IF NOT EXISTS exams (
            id INTEGER PRIMARY KEY,
            name TEXT,
            date TEXT,
            exam_type TEXT,
            data_json TEXT
        );

        CREATE TABLE IF NOT EXISTS results (
            id INTEGER PRIMARY KEY,
            student_id INTEGER,
            exam_id INTEGER,
            data_json TEXT
        );

        CREATE TABLE IF NOT EXISTS parent_students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            parent_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            UNIQUE(parent_user_id, student_id)
        );

        CREATE TABLE IF NOT EXISTS demo_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            okul TEXT NOT NULL,
            yetkili_ad TEXT NOT NULL,
            telefon TEXT,
            eposta TEXT NOT NULL,
            ogrenci_sayisi TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS teacher_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            teacher_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL,
            read_at TEXT
        );

        CREATE TABLE IF NOT EXISTS teacher_student_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER,
            student_id INTEGER NOT NULL,
            teacher_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            category TEXT NOT NULL DEFAULT 'genel',
            note TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_teacher_student_notes_sid ON teacher_student_notes(student_id);
        """
    )
    _fix_parent_students_fk(conn)
    _backfill_parent_students(conn)

    # Var olan kurulumlarda (read_at sütunu eklenmeden önce oluşturulmuş
    # teacher_messages tablosu) veri kaybetmeden sütunu ekler.
    tm_cols = [r[1] for r in conn.execute("PRAGMA table_info(teacher_messages)").fetchall()]
    if tm_cols and "read_at" not in tm_cols:
        conn.execute("ALTER TABLE teacher_messages ADD COLUMN read_at TEXT")

    cur = conn.execute("SELECT COUNT(*) FROM users")
    if cur.fetchone()[0] == 0:
        conn.execute(
            "INSERT INTO users (username, password_hash, role, display_name, created_at) "
            "VALUES (?,?,?,?,?)",
            ("admin", hash_password("admin123"), "admin", "Yönetici",
             datetime.now().isoformat()),
        )
        print("\n" + "=" * 60)
        print("  İLK KURULUM: varsayılan admin hesabı oluşturuldu")
        print("  Kullanıcı adı : admin")
        print("  Şifre         : admin123")
        print("  ⚠️  Giriş yaptıktan sonra şifrenizi mutlaka değiştirin!")
        print("=" * 60 + "\n")
    conn.commit()

    # v2: çok-kurumlu / RBAC / normalize edilmiş veri modeli (bkz. yukarıdaki
    # run_v2_migration tanımı) - mevcut veriye dokunmadan ek katman kurar.
    run_v2_migration(conn)

    _cleanup_stale_question_bank_uploads(conn)

    conn.close()

    # Sunucu yeniden basladiginda kuyrukta ('queued') kalan bir is varsa
    # otomatik baslat - aksi halde hicbir yeni yukleme/is-bitisi gelmezse
    # sonsuza kadar kuyrukta bekler (bkz. _try_advance_question_bank_queue).
    _try_advance_question_bank_queue()


def _cleanup_stale_question_bank_uploads(conn):
    """Sunucu, PDF işleme sırasında (crash/SIGKILL/deploy restart) durursa iki
    tür iz kalabilir: 1) 'processing' durumunda SONSUZA KADAR takılı kalan
    batch'ler (hiçbir worker artık onları işlemiyor, kullanıcı arayüzde
    sonsuz "işleniyor" görür) ve varsa altlarında yarım kalmış question_bank
    satırları; 2) source_pdfs/ altında hiçbir batch satırına hiç bağlanamamış
    _pending_*.pdf geçici dosyaları (1.1 fix'indeki "hayalet set" ilkesiyle
    aynı mantık - bkz. api_question_bank_upload). Bu fonksiyon, init_db() ile
    AYNI dosya-kilitli tek-worker noktasında (bkz. bu dosyanın en altı) HER
    başlangıçta çalışır, bu yüzden birden fazla gunicorn worker'ının aynı anda
    aynı batch'i temizlemeye çalışıp yarışması söz konusu değil."""
    stale = conn.execute(
        "SELECT id FROM question_import_batches WHERE status='processing'"
    ).fetchall()
    if stale:
        for row in stale:
            batch_id = row[0]
            conn.execute("DELETE FROM question_bank WHERE batch_id=?", (batch_id,))
            conn.execute(
                "UPDATE question_import_batches SET status='failed', error_message=? WHERE id=?",
                ("Sunucu yeniden başlatıldığı için işlem yarıda kaldı, lütfen tekrar yükleyin.", batch_id),
            )
        conn.commit()

    source_dir = os.path.join(UPLOADS_DIR, "source_pdfs")
    if os.path.isdir(source_dir):
        cutoff = time.time() - 3600  # 1 saat
        for name in os.listdir(source_dir):
            if not name.startswith("_pending_"):
                continue
            path = os.path.join(source_dir, name)
            try:
                if os.path.getmtime(path) < cutoff:
                    os.remove(path)
            except OSError:
                pass


# ============================================================
# Yardımcılar: net hesaplama / konu analizi (js/db.js ile birebir aynı mantık)
# ============================================================

def calc_total_net(subjects):
    total = 0.0
    for s in (subjects or {}).values():
        total += (s or {}).get("net") or 0
    return round(total, 2)


def _is_mastery_exam_type(exam_type):
    """'Kazanım Denemesi' (Optik Okuma/Kamera OMR kaynaklı) mi, yoksa 'Genel
    Deneme' mi? exam_type='optik_kamera' bunun TEK ve güvenilir işareti -
    başka hiçbir yol bu değeri yazmıyor (bkz. api_teacher_omr_create_exam).
    Genel ortalama/trend/sıralama hesaplarının Kazanım Denemesi netleriyle
    KARIŞMAMASI için tek noktadan kontrol edilir."""
    return exam_type == "optik_kamera"


def build_question_stats(exam_data, results_rows):
    """exam_data: exams.data_json (dict, 'topicMap' içerir).
    results_rows: [{'subjects': {...}}] listesi."""
    topic_map = (exam_data or {}).get("topicMap")
    if not topic_map:
        return None
    stats = []
    for subject_key, entries in topic_map.items():
        for idx, entry in enumerate(entries or []):
            correct = wrong = blank = total = 0
            for r in results_rows:
                answers = ((r.get("subjects") or {}).get(subject_key) or {}).get("answers")
                if not answers or idx >= len(answers) or answers[idx] is None:
                    continue
                total += 1
                if answers[idx] == "D":
                    correct += 1
                elif answers[idx] == "Y":
                    wrong += 1
                elif answers[idx] == "B":
                    blank += 1
            if total == 0:
                continue
            stats.append({
                "subjectKey": subject_key,
                "dizilim": entry.get("dizilim"),
                "soruId": entry.get("soruId"),
                "kazanim": entry.get("kazanim") or "(Kazanım belirtilmemiş)",
                "correct": correct, "wrong": wrong, "blank": blank, "total": total,
                "successRate": round(correct / total * 100, 1),
            })
    return stats


def build_topic_stats(question_stats):
    by_topic = {}
    for q in question_stats:
        key = f"{q['subjectKey']}::{q['kazanim']}"
        t = by_topic.setdefault(key, {
            "subjectKey": q["subjectKey"], "kazanim": q["kazanim"],
            "correct": 0, "wrong": 0, "blank": 0, "total": 0, "questionCount": 0,
        })
        t["correct"] += q["correct"]; t["wrong"] += q["wrong"]
        t["blank"] += q["blank"]; t["total"] += q["total"]; t["questionCount"] += 1
    out = []
    for t in by_topic.values():
        t["successRate"] = round(t["correct"] / t["total"] * 100, 1) if t["total"] else 0
        out.append(t)
    out.sort(key=lambda x: x["successRate"])
    return out


# ============================================================
# Basit kotuye kullanim korumasi (public /api/register/* icin)
# ============================================================
# Kod tabaninda hic emsali yok (login/demo-talebi de dahil hicbir ucta hiz
# sinirlama yoktur) - bellek-ici, surec omru boyunca yeterli, kucuk olcekli
# bir uygulama icin bagimsizliksiz minimum bir katman. Token/kodlarin
# kendisi zaten (secrets.token_urlsafe) kaba kuvvetle tahmin edilemez.
_REGISTER_ATTEMPTS = {}
_REGISTER_WINDOW_SECONDS = 60
_REGISTER_MAX_ATTEMPTS = 10


def _register_rate_limited(ip):
    now = datetime.now().timestamp()
    attempts = [t for t in _REGISTER_ATTEMPTS.get(ip, []) if now - t < _REGISTER_WINDOW_SECONDS]
    _REGISTER_ATTEMPTS[ip] = attempts
    return len(attempts) >= _REGISTER_MAX_ATTEMPTS


# Kritik #7 (500 ogrenci + 10 admin olcek analizi): /api/login'de HICBIR
# hiz sinirlama yoktu - kaba kuvvet saldirisina tamamen acikti. Yukaridaki
# register limiteri TUM denemeleri sayar (kayit zaten tek seferlik), ama
# burada SADECE BASARISIZ denemeler sayilir - aksi halde bir ogretmen gunde
# birden fazla kez normal giris yaptiginda yanlislikla kilitlenebilirdi.
_LOGIN_FAILED_ATTEMPTS = {}
_LOGIN_WINDOW_SECONDS = 300
_LOGIN_MAX_ATTEMPTS = 8          # ayni IP + ayni kullanici adi
_LOGIN_MAX_ATTEMPTS_PER_IP = 60  # ayni IP'den (okul aginin NAT'i olabilir) tum kullanicilar


def _client_ip():
    """Gercek istemci IP'si. Uretimde uygulama Cloudflare Tunnel (cloudflared)
    arkasinda calisiyor: request.remote_addr HER ZAMAN 127.0.0.1 olur, yani
    onceki hiz siniri TUM kullanicilari tek bir "IP" sayiyordu - okuldaki
    herhangi biri 8 yanlis sifre girince 1300 ogrenci + 60 ogretmen 5 dakika
    kilitleniyordu. Baslik yalnizca istek yerel (loopback) proxy'den geldiyse
    guvenilir sayilir; disaridan dogrudan gelen istek baslik uyduramaz."""
    remote = request.remote_addr
    if remote in ("127.0.0.1", "::1"):
        fwd = request.headers.get("CF-Connecting-IP") or (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if fwd:
            return fwd
    return remote


def _login_keys(ip, username):
    return (f"ip:{ip}", f"u:{ip}|{(username or '').strip().lower()}")


def _login_count(key, now):
    attempts = [t for t in _LOGIN_FAILED_ATTEMPTS.get(key, []) if now - t < _LOGIN_WINDOW_SECONDS]
    if attempts:
        _LOGIN_FAILED_ATTEMPTS[key] = attempts
    else:
        _LOGIN_FAILED_ATTEMPTS.pop(key, None)
    return len(attempts)


def _login_rate_limited(ip, username=""):
    now = datetime.now().timestamp()
    k_ip, k_user = _login_keys(ip, username)
    return (_login_count(k_ip, now) >= _LOGIN_MAX_ATTEMPTS_PER_IP
            or _login_count(k_user, now) >= _LOGIN_MAX_ATTEMPTS)


def _login_record_failure(ip, username=""):
    now = datetime.now().timestamp()
    for k in _login_keys(ip, username):
        _LOGIN_FAILED_ATTEMPTS.setdefault(k, []).append(now)


def _login_clear_failures(ip, username=""):
    # Yalnizca o kullanicinin sayaci sifirlanir; IP sayaci (kaba kuvvet
    # korumasi) basarili bir giris ile silinemez.
    _LOGIN_FAILED_ATTEMPTS.pop(_login_keys(ip, username)[1], None)


def _register_record_attempt(ip):
    _REGISTER_ATTEMPTS.setdefault(ip, []).append(datetime.now().timestamp())


# ============================================================
# Kimlik doğrulama yardımcıları
# ============================================================

def has_permission(db, user_id, permission_name):
    """RBAC: kullanıcının rol(ler)i, verilen izne sahip mi? (user_roles ->
    role_permissions -> permissions). Bu, mevcut role= kontrolünün YERİNE
    değil, ONA EK bir katmandır - çok katmanlı yetkilendirmenin bir parçası."""
    row = db.execute(
        "SELECT 1 FROM user_roles ur "
        "JOIN role_permissions rp ON rp.role_id = ur.role_id "
        "JOIN permissions p ON p.id = rp.permission_id "
        "WHERE ur.user_id = ? AND p.name = ? LIMIT 1",
        (user_id, permission_name),
    ).fetchone()
    return row is not None


def login_required(role=None, permission=None):
    # role: tek bir rol stringi ("admin") ya da izin verilen birden fazla rolun
    # tuple/list'i (("admin","teacher")) olabilir - okul bazli yetki devrinde
    # bir ucun hem gercek admin'e hem yetki devredilmis bir ogretmene acik
    # olmasi gerekiyor (bkz. permission= ile ek kisitlama, asagida).
    allowed_roles = None
    if role:
        allowed_roles = tuple(role) if isinstance(role, (list, tuple, set)) else (role,)

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                return jsonify({"error": "Giriş yapmanız gerekiyor."}), 401
            if allowed_roles and session.get("role") not in allowed_roles:
                return jsonify({"error": "Bu işlem için yetkiniz yok."}), 403
            if permission and not has_permission(get_db(), session["user_id"], permission):
                return jsonify({"error": "Bu işlem için yetkiniz yok."}), 403
            return fn(*args, **kwargs)
        return wrapper
    return decorator


# ============================================================
# Merkezi yetki kontrolü: "kim hangi öğrenciyi görebilir"
# ============================================================
# Öğrenciye özel veri döndüren HER endpoint, doğrudan session'a güvenmek yerine
# bu fonksiyonlardan geçmelidir. Böylece yeni bir endpoint eklendiğinde bile
# başka bir öğrencinin ID'sini URL/parametre olarak verip veri çekmeye çalışmak
# (IDOR) otomatik olarak engellenmiş olur.

def teacher_class_list(class_name_raw):
    """Öğretmen hesabının 'class_name' alanını yorumlar:
    - '*'                => None döner (okul müdürü gibi TÜM sınıflara sınırsız erişim)
    - 'A,B,C'             => ['A','B','C'] (birden fazla sınıfa erişim)
    - 'A' (eski, tekil)   => ['A'] (geriye dönük uyumluluk)
    """
    raw = (class_name_raw or "").strip()
    if raw == "*":
        return None
    return [c.strip() for c in raw.split(",") if c.strip()]


def teacher_class_display(class_name_raw):
    """teacher_class_list'in sonucunu ekranda gösterime uygun bir metne çevirir
    ('*' -> 'Tüm Sınıflar', 'A,B' -> 'A, B'). Öğretmen dışındaki roller için
    class_name zaten boş olduğundan zararsızca None döner."""
    classes = teacher_class_list(class_name_raw)
    if classes is None:
        return "Tüm Sınıflar"
    return ", ".join(classes) if classes else None


def teacher_effective_classes(class_name_raw, homeroom_class_name=None):
    """teacher_class_list'in "sınıf öğretmenliği" (homeroom) ile
    genişletilmiş hali - bir öğretmenin branşı için erişebildiği sınıflara
    (class_name CSV/'*') EK OLARAK, admin tarafından "sınıf öğretmeni"
    atandığı sınıfı da erişilebilir sayar (bkz. Faz 2 planı). '*' zaten
    sınırsız olduğu için homeroom eklemeye gerek yok. SADECE genel öğrenci/
    veri erişimi (get_allowed_student_ids, ödevler, api_teacher_overview)
    için kullanılır - OMR test tanımı GÖRÜNÜRLÜĞÜ bunun DIŞINDA, ayrı ve
    daha dar bir kuraldır (bkz. api_teacher_omr_list_exams)."""
    classes = teacher_class_list(class_name_raw)
    if classes is None:
        return None
    if homeroom_class_name and homeroom_class_name not in classes:
        classes = [*classes, homeroom_class_name]
    return classes


def get_allowed_student_ids(db):
    """None => sınırsız erişim (admin / tüm sınıflara yetkili öğretmen).
    Aksi halde izinli öğrenci id'lerinin kümesi."""
    role = session.get("role")
    if role == "admin":
        return None
    if role == "super_admin":
        # admin'in aksine "None = sinirsiz" DEGIL - super_admin'in sabit bir
        # organization_id'si yok (NULL), bu yuzden ?school_id= ile ACIKCA
        # hangi okulu goruntuledigini belirtmek zorunda (bkz. _effective_org_id).
        # Belirtmezse/gecersizse HICBIR ogrenciyi gormemeli (bos kume) -
        # None donmek yanlislikla "tum okullarin tum ogrencileri" anlamina
        # gelirdi ki bu ciddi bir okul-arasi veri sizintisi olurdu.
        org_id = _effective_org_id(db)
        if org_id is None:
            return set()
        rows = db.execute("SELECT id FROM students WHERE organization_id = ?", (org_id,)).fetchall()
        return {r["id"] for r in rows}
    if role == "teacher":
        org_id = _current_org_id(db)
        classes = teacher_effective_classes(session.get("class_name"), session.get("homeroom_class_name"))
        if classes is None:
            rows = db.execute("SELECT id FROM students WHERE organization_id = ?", (org_id,)).fetchall()
        elif classes:
            placeholders = ",".join("?" * len(classes))
            rows = db.execute(
                f"SELECT id FROM students WHERE organization_id = ? AND class_name IN ({placeholders})",
                (org_id, *classes),
            ).fetchall()
        else:
            rows = []
        return {r["id"] for r in rows}
    if role == "parent":
        rows = db.execute(
            "SELECT student_id FROM parent_students WHERE parent_user_id = ?",
            (session.get("user_id"),),
        ).fetchall()
        return {r["student_id"] for r in rows}
    if role == "student":
        sid = session.get("student_id")
        return {sid} if sid else set()
    return set()


def can_view_student(db, student_id):
    allowed = get_allowed_student_ids(db)
    return allowed is None or student_id in allowed


def _has_v2_role(db, user_id, role_name):
    if not user_id:
        return False
    return db.execute(
        "SELECT 1 FROM user_roles ur JOIN roles r ON r.id = ur.role_id WHERE ur.user_id = ? AND r.name = ?",
        (user_id, role_name),
    ).fetchone() is not None


def is_coordinator(db):
    """Ogretmen hesabina ek v2 COORDINATOR rolu verilmis mi (mudur/mudur yrd./
    rehber ogretmen - bkz. grant_coordinator.py, /api/admin/users/<id>/coordinator)."""
    return session.get("role") == "teacher" and _has_v2_role(db, session.get("user_id"), "COORDINATOR")


def is_school_wide_viewer(db):
    """Okulun TUM siniflarini (salt okunur) gorebilen kisi mi: okul admini /
    okula girmis super_admin, tum siniflara yetkili ('*') ogretmen ya da
    koordinator. Sinif Ozeti/Okul Geneli bu kapsami kullanir."""
    role = session.get("role")
    if role in ("admin", "super_admin"):
        return True
    if role != "teacher":
        return False
    if teacher_class_list(session.get("class_name")) is None:
        return True
    return is_coordinator(db)


def get_viewable_student_ids(db):
    """get_allowed_student_ids'in SADECE OKUMA uclari icin genisletilmis hali:
    koordinator ogretmen okulun tum ogrencilerini gorur. Yazma/islem uclari
    (mesaj, odev, sinif ogretmeni islemleri, AI) BILEREK get_allowed_student_ids
    kullanmaya devam eder - koordinatorluk gorme yetkisini genisletir, islem
    yetkisini degil."""
    if is_coordinator(db):
        org_id = _current_org_id(db)
        return {r["id"] for r in db.execute("SELECT id FROM students WHERE organization_id = ?", (org_id,)).fetchall()}
    return get_allowed_student_ids(db)


def can_view_student_readonly(db, student_id):
    allowed = get_viewable_student_ids(db)
    return allowed is None or student_id in allowed


# ============================================================
# Ogretmen bransi (Faz 2) - users.subject serbest metin olarak tutuluyordu
# ("Turkce", "türkçe", bos...). Admin artik sabit listeden secer; eski
# serbest metinler branch_subject_key ile LGS ders anahtarina eslenir.
# ============================================================
TEACHER_BRANCHES = [
    "Türkçe", "Matematik", "Fen Bilimleri", "Sosyal Bilgiler", "T.C. İnkılap Tarihi",
    "Din Kültürü ve Ahlak Bilgisi", "İngilizce", "Rehberlik", "Diğer",
]
_TR_FOLD = str.maketrans("ıİşŞçÇğĞöÖüÜâÂîÎûÛ", "iissccggoouuaaiiuu")


def branch_subject_key(branch):
    """Brans metni -> LGS ders anahtari (turkce/matematik/fen/inkilap/din/
    ingilizce) ya da None (rehberlik, diger, bos). Sosyal Bilgiler (5-7) ve
    Inkilap Tarihi (8) ayni 'inkilap' anahtarini paylasir."""
    t = (branch or "").translate(_TR_FOLD).lower()
    if not t.strip():
        return None
    if "turk" in t and "tarih" not in t:
        return "turkce"
    if "mat" in t:
        return "matematik"
    if "fen" in t:
        return "fen"
    if "sosyal" in t or "inkilap" in t or "tarih" in t:
        return "inkilap"
    if "din" in t:
        return "din"
    if "ingiliz" in t or "english" in t:
        return "ingilizce"
    return None


def _session_teacher_subject_key(db):
    if session.get("role") != "teacher":
        return None
    row = db.execute("SELECT subject FROM users WHERE id = ?", (session.get("user_id"),)).fetchone()
    return branch_subject_key(row["subject"]) if row else None


@app.before_request
def _refresh_teacher_scope():
    """Ogretmenin sinif listesi/sinif ogretmenligi giriste oturuma yaziliyordu;
    admin degistirse de (ya da bir sinifi geri alsa da) ogretmen yeniden giris
    yapana kadar ESKI kapsamla calisiyordu. API isteklerinde DB'den tazelenir."""
    if session.get("role") != "teacher" or not session.get("user_id") or not request.path.startswith("/api/"):
        return None
    row = get_db().execute(
        "SELECT class_name, homeroom_class_name FROM users WHERE id = ?", (session["user_id"],)
    ).fetchone()
    if not row:
        return None
    if session.get("class_name") != row["class_name"]:
        session["class_name"] = row["class_name"]
    if session.get("homeroom_class_name") != row["homeroom_class_name"]:
        session["homeroom_class_name"] = row["homeroom_class_name"]
    return None


# ============================================================
# /api/ istekleri için JSON hata sayfaları
# ============================================================
# Flask'ın varsayılan 404/405/500 sayfaları HTML döner. Ön yüzdeki tüm kod
# `res.json()` beklediği için, beklenmeyen bir durumda (yanlış adres, kapanan
# oturum, sunucu hatası) HTML gelmesi "Unexpected token '<' is not valid
# JSON" gibi anlaşılmaz bir hataya yol açıyordu. /api/ altındaki tüm hata
# sayfalarını JSON'a çeviriyoruz; statik dosya sunumu bundan etkilenmez.

def _json_error(message, status):
    return jsonify({"error": message}), status


@app.errorhandler(404)
def handle_404(e):
    if request.path.startswith("/api/"):
        return _json_error("İstenen adres bulunamadı.", 404)
    return e


@app.errorhandler(405)
def handle_405(e):
    if request.path.startswith("/api/"):
        return _json_error("Bu işlem için uygun olmayan bir istek yöntemi kullanıldı.", 405)
    return e


@app.errorhandler(500)
def handle_500(e):
    if request.path.startswith("/api/"):
        return _json_error("Sunucuda beklenmeyen bir hata oluştu. Lütfen tekrar deneyin.", 500)
    return e


# ============================================================
# Statik dosya sunumu (index.html sadece admin'e açık)
# ============================================================

BLOCKED_TOP_LEVEL = {".git", "__pycache__", "agentler", "node_modules"}
BLOCKED_EXTENSIONS = (".db", ".py", ".bat", ".md", ".pyc")


def _safe_send(filename):
    top = filename.split("/")[0]
    if top in BLOCKED_TOP_LEVEL or filename.startswith("."):
        return ("Erişim engellendi.", 403)
    if filename.lower().endswith(BLOCKED_EXTENSIONS):
        return ("Erişim engellendi.", 403)
    full_path = os.path.join(BASE_DIR, filename)
    if not os.path.abspath(full_path).startswith(BASE_DIR):
        return ("Erişim engellendi.", 403)
    if not os.path.isfile(full_path):
        return ("Bulunamadı.", 404)
    resp = send_from_directory(BASE_DIR, filename)
    # Kritik (500 ogrenci + 10 admin olcek analizi): eskiden HER statik
    # dosyaya (css/js/resim dahil) "no-cache" konuyordu - bu, tarayicinin VE
    # Cloudflare'in edge cache'inin bu dosyalari HIC tutmamasina, yani ayni
    # css/js dosyasinin her sayfa yuklemesinde tekrar tekrar Flask'a (bu kucuk
    # VM'ye) istek dusmesine yol aciyordu. HTML sayfalari icin "no-cache"
    # hala DOGRU (oturum bazli, ortam banner'i enjekte ediliyor) - ama
    # statik varliklar icin kisa/orta sureli bir cache, ozellikle "cok
    # sayida ogrenci ayni anda giris yapiyor" gibi yuk anlarinda VM'ye
    # gereksiz tekrar istek dusmesini onemli olcude azaltir. 1 saat -
    # deploy sonrasi eski dosyanin gorulme penceresi kucuk tutuluyor
    # (icerik-hash'li dosya adi yok, o yuzden cok uzun bir sure guvenli
    # olmazdi).
    if filename.lower().endswith((
        ".css", ".js", ".png", ".jpg", ".jpeg", ".svg", ".ico",
        ".woff", ".woff2", ".gif", ".webp",
    )):
        resp.headers["Cache-Control"] = "public, max-age=3600"
    else:
        resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/")
def root():
    role = session.get("role")
    if role in ("admin", "super_admin"):
        # Okul Kokpiti (okul yoneticisi bolumu): kendi okulu olan Okul Admini
        # girince kokpit acilir. Veri Giris Admini ve platform hesaplari eskisi
        # gibi yonetim paneline duser; panel her zaman /index.html'de.
        if kokpit.varsayilan_acilis(get_db()):
            return kokpit.okul_kabugu_index(get_db()) or _safe_send("index.html")
        return _safe_send("index.html")
    if role == "teacher":
        # Yetki devredilmis (delege) bir ogretmense hesap ekleme/listeleme
        # icin admin SPA'sina yonlendirilir; kendi ders panelini gormek
        # isterse /ogretmen.html'i dogrudan ziyaret edebilir.
        if has_permission(get_db(), session["user_id"], "users.manage"):
            return _safe_send("index.html")
        return redirect("/ogretmen.html")
    if role == "parent":
        return redirect("/veli.html")
    if role == "student":
        return redirect("/ogrenci.html")
    return _safe_send("landing.html")


@app.route("/index.html")
def index_html():
    role = session.get("role")
    if role in ("admin", "super_admin"):
        # Okul Admini: panel ilk boyamadan Okul Geneli gorunumuyle gelir (kokpit.py)
        return kokpit.okul_kabugu_index(get_db()) or _safe_send("index.html")
    if role == "teacher" and has_permission(get_db(), session.get("user_id"), "users.manage"):
        return _safe_send("index.html")
    return redirect("/login.html")


@app.route("/<path:filename>")
def static_files(filename):
    if filename == "index.html":
        return index_html()
    return _safe_send(filename)


# ============================================================
# API: Kimlik doğrulama
# ============================================================

@app.route("/api/login", methods=["POST"])
def api_login():
    ip = _client_ip()
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    if _login_rate_limited(ip, username):
        return jsonify({"error": "Çok fazla başarısız deneme yapıldı. Lütfen birkaç dakika sonra tekrar deneyin."}), 429
    password = data.get("password") or ""
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if not user:
        _login_record_failure(ip, username)
        return jsonify({"error": "Kullanıcı adı veya şifre hatalı."}), 401
    ok, needs_rehash = verify_password(user["password_hash"], password)
    if not ok:
        _login_record_failure(ip, username)
        return jsonify({"error": "Kullanıcı adı veya şifre hatalı."}), 401
    _login_clear_failures(ip, username)
    if not user["active"]:
        return jsonify({"error": "Bu hesap pasifleştirilmiş. Yöneticinizle iletişime geçin."}), 403
    # Okulun kendisi pasiflestirilmisse (bkz. api_superadmin_toggle_organization_status)
    # o okula bagli KIMSE giris yapamaz - platform sahibinin organization_id'si
    # NULL oldugu icin bu kontrolden hic etkilenmez.
    if user["organization_id"]:
        # 'trial' de giris icin ACTIVE ile ESDEGER (suresi henuz dolmamis bir
        # deneme kullanicilari engellemez) - once ONCEKI durumu yakala (mesaj
        # icin), SONRA suresi gecmis trial'lari pasife cek, SONRA guncel
        # duruma bak.
        org_before = db.execute(
            "SELECT status FROM organizations WHERE id = ?", (user["organization_id"],)
        ).fetchone()
        was_trial = bool(org_before) and org_before["status"] == "trial"
        _process_trial_lifecycle(db)
        org = db.execute(
            "SELECT status FROM organizations WHERE id = ?", (user["organization_id"],)
        ).fetchone()
        if org and org["status"] not in ("active", "trial"):
            msg = ("Bu okulun deneme süresi sona ermiş. Platform yöneticinizle iletişime geçin."
                   if was_trial
                   else "Bu okulun hesabı pasifleştirilmiş. Platform yöneticinizle iletişime geçin.")
            return jsonify({"error": msg}), 403
    if needs_rehash:
        db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), user["id"]))
        db.commit()

    # Komuta Merkezi (Ana Sayfa Geliştirme Önerileri) faz A: "son giriş"
    # okul sağlığı skorunun ve "30 gündür giriş yok" uyarısının temel girdisi -
    # her başarılı girişte güncellenir.
    db.execute("UPDATE users SET last_login = ? WHERE id = ?", (datetime.now().isoformat(), user["id"]))
    db.commit()

    session.clear()
    session["user_id"] = user["id"]
    session["role"] = user["role"]
    session["display_name"] = user["display_name"]
    session["class_name"] = user["class_name"]
    session["homeroom_class_name"] = user["homeroom_class_name"]
    session["student_id"] = user["student_id"]
    session["must_change_password"] = bool(user["must_change_password"])
    session.permanent = True

    log_audit(db, "LOGIN_SUCCESS", resource_type="user", resource_id=user["id"], user_id=user["id"])

    # Yetki devredilmis (delege) bir ogretmen mi? login.html bu bayrağa göre
    # admin SPA'sina mi yoksa normal /ogretmen.html'e mi yonlendirecegine
    # karar veriyor - /api/me'deki ayni mantik (bkz. orada).
    is_delegate = user["role"] == "teacher" and has_permission(db, user["id"], "users.manage")
    # Platform sahibi bir admin mi (bkz. scripts/grant_platform_admin.py) -
    # legacy role='admin' kalir, sadece EK bir "organization.manage" izni
    # verilmis olabilir. /api/me'deki ayni mantik (bkz. orada).
    can_manage_schools = has_permission(db, user["id"], "organization.manage")
    can_manage_admins = has_permission(db, user["id"], "admins.manage")
    user_limit = None
    if user["organization_id"]:
        org_row = db.execute(
            "SELECT user_limit FROM organizations WHERE id = ?", (user["organization_id"],)
        ).fetchone()
        user_limit = org_row["user_limit"] if org_row else None
    # Veri Girişi Admini mi? (admin-panel-prompt.md bölüm 7: "+ Yeni Deneme"
    # butonunu göremez.) NOT: bu SADECE frontend'te butonu gizler - backend
    # tarafında exams.create'i GERÇEKTEN kısıtlamaz (bkz. _admin_subrole
    # yorumu, DATA_ADMIN'in yanında otomatik INSTITUTION_ADMIN de taşınır).
    data_entry_only = user["role"] == "admin" and _admin_subrole(db, user["id"], user["role"]) == "DATA_ADMIN"

    return jsonify({
        "ok": True, "role": user["role"], "displayName": user["display_name"],
        "className": teacher_class_display(user["class_name"]) if user["role"] == "teacher" else user["class_name"],
        "homeroomClassName": user["homeroom_class_name"] if user["role"] == "teacher" else None,
        "studentId": user["student_id"],
        "isDelegateAdmin": is_delegate,
        "canManageSchools": can_manage_schools,
        "canManageAdmins": can_manage_admins,
        "organizationId": user["organization_id"],
        "userLimit": user_limit,
        "dataEntryOnly": data_entry_only,
        "mustChangePassword": bool(user["must_change_password"]),
    })


@app.route("/api/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"ok": True})


@app.route("/api/me")
def api_me():
    if "user_id" not in session:
        return jsonify({"authenticated": False})
    # Yetki devredilmis bir ogretmen mi? (legacy role hala 'teacher' -
    # bkz. /api/admin/users/<id>/delegate) - frontend'in "Kullanicilar"
    # sayfasinda hangi butonlari (sil/pasiflestir/sifre sifirla DEGIL,
    # sadece ekleme/listeleme) gosterecegine karar vermesi icin.
    db = get_db()
    is_delegate = (
        session.get("role") == "teacher"
        and has_permission(db, session["user_id"], "users.manage")
    )
    # Platform sahibi bir admin mi (bkz. scripts/grant_platform_admin.py) -
    # legacy role='admin' kalir, sadece EK bir "organization.manage" izni
    # verilmis olabilir - bu durumda normal admin panelinin YANI SIRA
    # "Okullar" sekmesini de gorur (bkz. js/app.js init()).
    can_manage_schools = has_permission(db, session["user_id"], "organization.manage")
    can_manage_admins = has_permission(db, session["user_id"], "admins.manage")
    own_org_row = db.execute(
        "SELECT organization_id FROM users WHERE id = ?", (session["user_id"],)
    ).fetchone()
    own_org_id = own_org_row["organization_id"] if own_org_row else None
    user_limit = None
    if own_org_id:
        limit_row = db.execute("SELECT user_limit FROM organizations WHERE id = ?", (own_org_id,)).fetchone()
        user_limit = limit_row["user_limit"] if limit_row else None
    data_entry_only = (
        session.get("role") == "admin"
        and _admin_subrole(db, session["user_id"], session.get("role")) == "DATA_ADMIN"
    )
    return jsonify({
        "authenticated": True, "role": session.get("role"),
        "displayName": session.get("display_name"),
        "className": teacher_class_display(session.get("class_name")) if session.get("role") == "teacher" else session.get("class_name"),
        "homeroomClassName": session.get("homeroom_class_name") if session.get("role") == "teacher" else None,
        "studentId": session.get("student_id"),
        "isDelegateAdmin": is_delegate,
        # Ogretmen paneli: "Okul Geneli" sayfasi ve sinif ozeti kapsami (bkz. is_school_wide_viewer)
        "isCoordinator": is_coordinator(db),
        "isSchoolWideViewer": is_school_wide_viewer(db),
        "canManageSchools": can_manage_schools,
        "canManageAdmins": can_manage_admins,
        "organizationId": own_org_id,
        "userLimit": user_limit,
        "dataEntryOnly": data_entry_only,
        "mustChangePassword": bool(session.get("must_change_password")),
        "username": (db.execute("SELECT username FROM users WHERE id = ?", (session["user_id"],)).fetchone() or {"username": None})["username"],
    })


@app.route("/api/data-admin/dashboard")
@login_required(role=("admin", "super_admin"), permission="students.view")
def api_data_admin_dashboard():
    """Komuta Merkezi (yeni master prompt, Bölüm 2): Veri Giriş Admini'nin
    operasyon odaklı Anasayfa'sı. NOT: master prompt "bekleyen dosyalar /
    hatalı dosyalar / işleme başarı oranı" istiyor ama bunun karşılığı
    backend'de YOK - Veri Girişi sayfasındaki Manuel/Excel/Optik/PDF
    akışlarının hepsi tarayıcının yerel IndexedDB'sinde çalışır, sunucuya
    sadece /api/admin/sync push'unda (tamamlanmış, tek satır) uğrar; ayrı
    dosyalar için kuyruk/durum takibi hiç tutulmuyor (question_bank'in PDF
    içe aktarma hattının aksine). Bu yüzden burada GERÇEKTEN var olan ve
    aksiyon alınabilir 4 sinyal kullanılıyor: öğrenci sayısı, son senkron,
    sınıfı/şubesi atanmamış öğrenciler (gerçek bir veri kalitesi sorunu -
    bkz. js/app.js Sınıf Karşılaştırma'daki "5/undefined" hatasının kökeni
    de bu), ve en son denemede sonucu eksik öğrenciler."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    total_students = db.execute(
        "SELECT COUNT(*) c FROM students WHERE organization_id=?", (org_id,)
    ).fetchone()["c"]

    missing_class = db.execute(
        "SELECT COUNT(*) c FROM students WHERE organization_id=? "
        "AND (class_name IS NULL OR TRIM(class_name)='')", (org_id,)
    ).fetchone()["c"]

    last_sync = db.execute(
        "SELECT created_at, total_records FROM imports "
        "WHERE organization_id=? AND file_type='admin_sync' "
        "ORDER BY id DESC LIMIT 1", (org_id,)
    ).fetchone()

    latest_exam = db.execute(
        "SELECT id, name, date FROM exams WHERE organization_id=? "
        "ORDER BY date DESC, id DESC LIMIT 1", (org_id,)
    ).fetchone()
    missing_results = None
    if latest_exam:
        results_count = db.execute(
            "SELECT COUNT(DISTINCT student_id) c FROM results WHERE exam_id=?", (latest_exam["id"],)
        ).fetchone()["c"]
        missing_results = max(total_students - results_count, 0)

    return jsonify({
        "totalStudents": total_students,
        "missingClassCount": missing_class,
        "lastSync": {"at": last_sync["created_at"], "totalRecords": last_sync["total_records"]} if last_sync else None,
        "latestExam": {
            "id": latest_exam["id"], "name": latest_exam["name"], "date": latest_exam["date"],
            "missingResultsCount": missing_results,
        } if latest_exam else None,
    })


@app.route("/api/firebase-token")
@login_required(role=("admin", "super_admin"))
def api_firebase_token():
    """Bulut senkronizasyonu (js/sync.js) icin Firebase custom token uretir.
    Token'a organization_id claim'i gomulur; Firestore kurallari bu claim'i
    oda adiyla (edupusula-org-<id>) karsilastirip baska bir okulun senkron
    odasina erisimi engeller (bkz. FIREBASE_ADMIN_KEY_PATH yorumu)."""
    if firebase_auth is None:
        return jsonify({"error": "Bulut senkronizasyonu sunucuda yapılandırılmamış."}), 503
    db = get_db()
    own_org_row = db.execute(
        "SELECT organization_id FROM users WHERE id = ?", (session["user_id"],)
    ).fetchone()
    org_id = own_org_row["organization_id"] if own_org_row else None
    if not org_id:
        return jsonify({"error": "Bu hesabın senkronize edeceği bir okulu yok."}), 400
    try:
        token = firebase_auth.create_custom_token(f"user-{session['user_id']}", {"org_id": org_id})
    except Exception as exc:
        print(f"[firebase-token] özel token üretilemedi: {exc}")
        return jsonify({"error": "Bulut kimlik doğrulama tokeni üretilemedi."}), 500
    return jsonify({"token": token.decode("utf-8") if isinstance(token, bytes) else token})


# ============================================================
# API: Süper admin - okul (organization) yönetimi
# ============================================================
# Faz 1 kapsami: sadece okul listeleme/olusturma. Super admin'in baska
# hicbir role="admin" ucuna erisimi YOK - bir okulun verisine "girip
# bakma" bilincli olarak bu fazda yok (bkz. proje plani).

_TR_SLUG_MAP = str.maketrans({
    "ş": "s", "Ş": "s", "ç": "c", "Ç": "c", "ğ": "g", "Ğ": "g",
    "ü": "u", "Ü": "u", "ö": "o", "Ö": "o", "ı": "i", "İ": "i",
})


def _slugify(text):
    text = (text or "").translate(_TR_SLUG_MAP).lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or "okul"


def _external_base_url():
    """request.host_url, Cloudflare Tunnel arkasinda HER ZAMAN http:// doner
    (TLS Cloudflare'de sonlanir, cloudflared'a duz HTTP ile gelir) - davet
    linkleri bu yuzden yanlislikla http:// ile uretilirdi. Cloudflare/cogu
    ters proxy X-Forwarded-Proto basligini gercek semayla dolduruyor;
    yoksa (yerel gelistirme) request.scheme'e (http) duser."""
    scheme = request.headers.get("X-Forwarded-Proto", request.scheme)
    return f"{scheme}://{request.host}"


def _compute_school_health(db, org_id):
    """Komuta Merkezi (Ana Sayfa Geliştirme Önerileri, madde 3/6/7) - bir
    okulun platformu ne kadar aktif/verimli kullandığını 0-100 arası tek bir
    skora indirger. Ağırlıklar kasıtlı basit/açıklanabilir (uydurma bir "AI
    skoru" değil):
      - Son giriş yakınlığı (30p): 7 gün içinde=30, 30 gün içinde=15, sonrası/hiç=0
      - Deneme yükleme sıklığı (25p): son 30 günde >=5 deneme=25, >=1=15, 0=0
      - Aktif öğretmen oranı (20p): son 30 günde giriş yapan öğretmen / toplam öğretmen
      - Aktif öğrenci oranı (15p): son 30 günde sonucu olan öğrenci / toplam öğrenci
      - Veri kalitesi (10p): question_import_batches'te başarısız oran düşükse tam puan
    Öğretmen/öğrenci/batch hiç yoksa o bileşen için tam puan verilir (henüz
    veri üretme fırsatı olmamış yeni bir okulu cezalandırmamak için)."""
    now = datetime.now()
    d7 = (now - timedelta(days=7)).isoformat()
    d30 = (now - timedelta(days=30)).isoformat()

    last_login_row = db.execute(
        "SELECT MAX(last_login) AS ml FROM users WHERE organization_id=?", (org_id,)
    ).fetchone()
    last_login = last_login_row["ml"] if last_login_row else None
    if last_login and last_login >= d7:
        login_score = 30
    elif last_login and last_login >= d30:
        login_score = 15
    else:
        login_score = 0

    exam_count_30d = db.execute(
        "SELECT COUNT(*) c FROM exams WHERE organization_id=? AND date >= ?", (org_id, d30[:10])
    ).fetchone()["c"]
    exam_score = 25 if exam_count_30d >= 5 else (15 if exam_count_30d >= 1 else 0)

    teacher_total = db.execute(
        "SELECT COUNT(*) c FROM users WHERE organization_id=? AND role='teacher'", (org_id,)
    ).fetchone()["c"]
    teacher_active = db.execute(
        "SELECT COUNT(*) c FROM users WHERE organization_id=? AND role='teacher' AND last_login >= ?",
        (org_id, d30),
    ).fetchone()["c"]
    teacher_score = 20 if teacher_total == 0 else round((teacher_active / teacher_total) * 20, 1)

    student_total = db.execute(
        "SELECT COUNT(*) c FROM students WHERE organization_id=?", (org_id,)
    ).fetchone()["c"]
    student_active = db.execute(
        "SELECT COUNT(DISTINCT r.student_id) c FROM results r JOIN exams e ON e.id=r.exam_id "
        "WHERE r.organization_id=? AND e.date >= ?", (org_id, d30[:10]),
    ).fetchone()["c"]
    student_score = 15 if student_total == 0 else round(min(student_active / student_total, 1.0) * 15, 1)

    batch_total = db.execute(
        "SELECT COUNT(*) c FROM question_import_batches WHERE organization_id=?", (org_id,)
    ).fetchone()["c"]
    batch_failed = db.execute(
        "SELECT COUNT(*) c FROM question_import_batches WHERE organization_id=? AND status='failed'", (org_id,)
    ).fetchone()["c"]
    quality_score = 10 if batch_total == 0 else round((1 - batch_failed / batch_total) * 10, 1)

    total = round(login_score + exam_score + teacher_score + student_score + quality_score, 1)
    band = "healthy" if total >= 70 else ("warning" if total >= 40 else "risky")
    return {
        "score": total, "band": band,
        "breakdown": {
            "loginRecency": login_score, "examActivity": exam_score,
            "teacherActivity": teacher_score, "studentActivity": student_score,
            "dataQuality": quality_score,
        },
    }


@app.route("/api/superadmin/dashboard")
@login_required(role=("admin", "super_admin"), permission="organizations.view")
def api_superadmin_dashboard():
    """Platform geneli ozet (admin-panel-prompt.md bolum 2) - okul durum
    kirilimi, toplam ogrenci, limite yaklasan okul sayisi, bugun/bu hafta
    yapilan deneme sayisi, son denemeler + zaman icindeki deneme grafigi,
    ve TUM okullari kapsayan bir aktivite akisi.

    Aktivite akisi icin BILEREK /api/superadmin/audit-logs'u (ve onun
    _effective_org_id filtresini) yeniden KULLANMIYORUZ - o uc "bu okulun
    KENDI personelinin yaptigi islemler" anlamina gelir ve saf platform
    hesaplari (organization_id NULL, ?school_id= verilmemis) icin 400 doner
    (bkz. _effective_org_id yorumu). Platform ozetinin amaci tam tersi:
    TUM okullari kapsayan tek bir akis - bu yuzden burada ayri, filtresiz
    bir sorgu kullaniyoruz."""
    db = get_db()
    _process_trial_lifecycle(db)

    status_rows = db.execute("SELECT status, COUNT(*) AS c FROM organizations GROUP BY status").fetchall()
    school_counts = {"active": 0, "trial": 0, "inactive": 0}
    for r in status_rows:
        if r["status"] in school_counts:
            school_counts[r["status"]] = r["c"]
    school_counts["total"] = sum(school_counts.values())

    total_students = db.execute("SELECT COUNT(*) AS c FROM students").fetchone()["c"]

    # Komuta Merkezi (Ana Sayfa Geliştirme Önerileri madde 1): KPI kartlarına
    # "son 30 günde +N okul" gibi bir trend eklemek için.
    trend_cutoff = (datetime.now() - timedelta(days=30)).isoformat()
    schools_added_30d = db.execute(
        "SELECT COUNT(*) c FROM organizations WHERE created_at >= ?", (trend_cutoff,)
    ).fetchone()["c"]

    # Madde 1: KPI kartındaki toplam kullanıcı sayısının rol dağılımı
    # (tooltip/modal için) - 4 kategori: öğrenci/öğretmen/okul yöneticisi
    # (kendi okuluna atanmış admin)/platform admin (organization_id NULL).
    role_breakdown = {
        "students": total_students,
        "teachers": db.execute("SELECT COUNT(*) c FROM users WHERE role='teacher'").fetchone()["c"],
        "schoolAdmins": db.execute(
            "SELECT COUNT(*) c FROM users WHERE role IN ('admin','super_admin') AND organization_id IS NOT NULL"
        ).fetchone()["c"],
        "platformAdmins": db.execute(
            "SELECT COUNT(*) c FROM users WHERE role IN ('admin','super_admin') AND organization_id IS NULL"
        ).fetchone()["c"],
    }

    schools_near_limit = db.execute(
        "SELECT COUNT(*) AS c FROM organizations o WHERE o.user_limit IS NOT NULL "
        "AND (SELECT COUNT(*) FROM students s WHERE s.organization_id = o.id) >= o.user_limit * 0.8"
    ).fetchone()["c"]

    # Komuta Merkezi (yeni master prompt, Bölüm 5): "Kullanıcı" KPI kartı için
    # platform çapında kota kullanımı - SADECE user_limit'i olan okullar dahil
    # edilir (sınırsız okulların öğrencisi payda/pay'a girmez, aksi halde
    # kota yüzdesi yapay şekilde düşük görünürdü).
    quota_row = db.execute(
        "SELECT COALESCE(SUM(o.user_limit), 0) AS limit_sum, "
        "COALESCE(SUM((SELECT COUNT(*) FROM students s WHERE s.organization_id = o.id)), 0) AS used_sum "
        "FROM organizations o WHERE o.user_limit IS NOT NULL"
    ).fetchone()
    user_quota = None
    if quota_row["limit_sum"] > 0:
        user_quota = {
            "used": quota_row["used_sum"], "limit": quota_row["limit_sum"],
            "pct": round(quota_row["used_sum"] / quota_row["limit_sum"] * 100),
        }

    # Bölüm 7: "Abonelik" KPI kartı - trial'ların ne kadarı yakında bitiyor
    # (_compute_attention_items'taki 'expiring_trial' ile aynı 7 günlük pencere).
    soon_cutoff = (datetime.now() + timedelta(days=7)).isoformat()
    expiring_trial_count = db.execute(
        "SELECT COUNT(*) c FROM organizations WHERE status='trial' "
        "AND trial_ends_at IS NOT NULL AND trial_ends_at <= ?", (soon_cutoff,)
    ).fetchone()["c"]

    today = datetime.now().strftime("%Y-%m-%d")
    week_ago = (datetime.now() - timedelta(days=6)).strftime("%Y-%m-%d")
    prev_week_start = (datetime.now() - timedelta(days=13)).strftime("%Y-%m-%d")
    month_ago = (datetime.now() - timedelta(days=29)).strftime("%Y-%m-%d")
    exams_today = db.execute("SELECT COUNT(*) AS c FROM exams WHERE date = ?", (today,)).fetchone()["c"]
    exams_this_week = db.execute("SELECT COUNT(*) AS c FROM exams WHERE date >= ?", (week_ago,)).fetchone()["c"]
    exams_this_month = db.execute("SELECT COUNT(*) AS c FROM exams WHERE date >= ?", (month_ago,)).fetchone()["c"]
    exams_prev_week = db.execute(
        "SELECT COUNT(*) AS c FROM exams WHERE date >= ? AND date < ?", (prev_week_start, week_ago)
    ).fetchone()["c"]
    exams_week_change_pct = round((exams_this_week - exams_prev_week) / exams_prev_week * 100) if exams_prev_week else None

    recent_exams = db.execute(
        "SELECT e.id, e.name, e.date, o.name AS org_name, "
        "(SELECT COUNT(DISTINCT r.student_id) FROM results r WHERE r.exam_id = e.id) AS participant_count "
        "FROM exams e LEFT JOIN organizations o ON o.id = e.organization_id "
        "ORDER BY e.date DESC, e.id DESC LIMIT 10"
    ).fetchall()

    chart_start = (datetime.now() - timedelta(days=13)).strftime("%Y-%m-%d")
    chart_rows = db.execute(
        "SELECT date, COUNT(*) AS c FROM exams WHERE date >= ? AND date <= ? GROUP BY date ORDER BY date",
        (chart_start, today),
    ).fetchall()

    # audit_logs.organization_id ISLEMI YAPAN kisinin okulunu tutar, ETKILENEN
    # kaynagin okulunu DEGIL (bkz. api_superadmin_audit_logs yorumu) - platform
    # sahibi baska bir okulu duzenlediginde/o okula admin eklediginde bu satir
    # olmadan HER ZAMAN platform sahibinin KENDI okulunun adi gorunurdu. Bu
    # yuzden resource_type'a gore GERCEKTEN etkilenen okulu coz: 'organization'
    # ise resource_id DOGRUDAN bir organizations.id'dir; 'user' ise resource_id
    # bir users.id'dir, o kullanicinin organization_id'sinden okula ulasilir.
    # Diger resource_type'lar (student/exam/result/admin_sync - hepsi
    # platform-admin dogrudan yazma ya da senkron kaynakli) icin bu coz ume
    # yapilmiyor, actor'un kendi okulu fallback olarak kalir (bkz. asagisi -
    # ayri, gelecekteki bir is: bu id'ler ORG_ID_BLOCK_SIZE ile kodlanmis,
    # coz mek ayri bir yardimci fonksiyon gerektirir).
    activity_rows = db.execute(
        "SELECT al.id, al.action, al.resource_type, al.resource_id, al.created_at, "
        "u.username, u.display_name, "
        "COALESCE(res_org.name, target_user_org.name, actor_org.name) AS org_name "
        "FROM audit_logs al "
        "LEFT JOIN users u ON u.id = al.user_id "
        "LEFT JOIN organizations actor_org ON actor_org.id = al.organization_id "
        "LEFT JOIN organizations res_org ON al.resource_type = 'organization' AND res_org.id = al.resource_id "
        "LEFT JOIN users target_user ON al.resource_type = 'user' AND target_user.id = al.resource_id "
        "LEFT JOIN organizations target_user_org ON target_user_org.id = target_user.organization_id "
        "WHERE al.action != 'LOGIN_SUCCESS' "
        "ORDER BY al.id DESC LIMIT 20"
    ).fetchall()

    return jsonify({
        "schoolCounts": school_counts,
        "schoolsAdded30d": schools_added_30d,
        "totalStudents": total_students,
        "userRoleBreakdown": role_breakdown,
        "schoolsNearLimit": schools_near_limit,
        "userQuota": user_quota,
        "expiringTrialCount": expiring_trial_count,
        "examsToday": exams_today,
        "examsThisWeek": exams_this_week,
        "examsThisMonth": exams_this_month,
        "examsWeekChangePct": exams_week_change_pct,
        "recentExams": [{
            "id": r["id"], "name": r["name"], "date": r["date"],
            "organizationName": r["org_name"], "participantCount": r["participant_count"],
        } for r in recent_exams],
        "examChart": [{"date": r["date"], "count": r["c"]} for r in chart_rows],
        "recentActivity": [{
            "id": r["id"], "action": r["action"], "resourceType": r["resource_type"],
            "resourceId": r["resource_id"], "createdAt": r["created_at"],
            "actorDisplayName": r["display_name"] or r["username"],
            "organizationName": r["org_name"],
        } for r in activity_rows],
    })


@app.route("/api/superadmin/growth-chart")
@login_required(role=("admin", "super_admin"), permission="organizations.view")
def api_superadmin_growth_chart():
    """Komuta Merkezi (Ana Sayfa Geliştirme Önerileri madde 4): tek grafiğin
    zaman aralığı ve metriği sorgu parametreleriyle değişir - ayrı bir uç,
    çünkü filtre her değiştiğinde ana dashboard'un tamamını yeniden çekmeye
    gerek yok. 1y'de günlük 365 nokta yerine aya göre gruplanır (okunabilirlik)."""
    db = get_db()
    range_key = request.args.get("range", "30d")
    metric = request.args.get("metric", "exams")
    range_days = {"7d": 7, "30d": 30, "3m": 90, "1y": 365}.get(range_key, 30)
    by_month = range_key == "1y"
    now = datetime.now()
    start = (now - timedelta(days=range_days - 1)).strftime("%Y-%m-%d")
    end = now.strftime("%Y-%m-%d")
    date_expr = "substr(date, 1, 7)" if by_month else "date"

    if metric == "exams":
        rows = db.execute(
            f"SELECT {date_expr} AS bucket, COUNT(*) AS c FROM exams "
            "WHERE date >= ? AND date <= ? GROUP BY bucket ORDER BY bucket",
            (start, end),
        ).fetchall()
    elif metric == "activeStudents":
        rows = db.execute(
            f"SELECT {date_expr.replace('date', 'e.date')} AS bucket, COUNT(DISTINCT r.student_id) AS c "
            "FROM results r JOIN exams e ON e.id = r.exam_id "
            "WHERE e.date >= ? AND e.date <= ? GROUP BY bucket ORDER BY bucket",
            (start, end),
        ).fetchall()
    elif metric == "newUsers":
        date_expr_created = "substr(created_at, 1, 7)" if by_month else "substr(created_at, 1, 10)"
        rows = db.execute(
            f"SELECT {date_expr_created} AS bucket, COUNT(*) AS c FROM users "
            "WHERE created_at >= ? AND created_at <= ? GROUP BY bucket ORDER BY bucket",
            (start, end + "T23:59:59"),
        ).fetchall()
    else:
        return jsonify({"error": "Geçersiz metrik."}), 400

    return jsonify([{"date": r["bucket"], "value": r["c"]} for r in rows])


@app.route("/api/superadmin/school-rankings")
@login_required(role=("admin", "super_admin"), permission="organizations.view")
def api_superadmin_school_rankings():
    """Komuta Merkezi (Ana Sayfa Geliştirme Önerileri madde 6+7): 'En Aktif
    Okullar' (bu haftaki deneme sayısına göre) ve 'Aktivitesi Düşen Okullar'
    (bu hafta vs geçen hafta - SaaS'ta 'churn risk monitoring') - ikisi de
    aynı iki haftalık pencereden türetildiği için tek uçta birleştirildi."""
    db = get_db()
    now = datetime.now()
    this_week_start = (now - timedelta(days=6)).strftime("%Y-%m-%d")
    last_week_start = (now - timedelta(days=13)).strftime("%Y-%m-%d")
    last_week_end = (now - timedelta(days=7)).strftime("%Y-%m-%d")

    this_week_counts = {r["organization_id"]: r["c"] for r in db.execute(
        "SELECT organization_id, COUNT(*) c FROM exams WHERE date >= ? GROUP BY organization_id",
        (this_week_start,),
    ).fetchall()}
    last_week_counts = {r["organization_id"]: r["c"] for r in db.execute(
        "SELECT organization_id, COUNT(*) c FROM exams WHERE date >= ? AND date < ? GROUP BY organization_id",
        (last_week_start, last_week_end),
    ).fetchall()}
    schools = {r["id"]: r["name"] for r in db.execute(
        "SELECT id, name FROM organizations WHERE status != 'inactive'"
    ).fetchall()}

    top_active = sorted(
        [{"id": oid, "name": schools[oid], "examCount": c} for oid, c in this_week_counts.items() if oid in schools and c > 0],
        key=lambda x: x["examCount"], reverse=True,
    )[:5]

    declining = []
    for oid, name in schools.items():
        cur_c = this_week_counts.get(oid, 0)
        prev_c = last_week_counts.get(oid, 0)
        if prev_c >= 3 and cur_c < prev_c:
            drop_pct = round((1 - cur_c / prev_c) * 100)
            if drop_pct >= 30:
                declining.append({"id": oid, "name": name, "dropPercent": drop_pct, "thisWeek": cur_c, "lastWeek": prev_c})
    declining.sort(key=lambda x: x["dropPercent"], reverse=True)

    return jsonify({"topActive": top_active, "declining": declining[:5]})


@app.route("/api/superadmin/pusi-insights")
@login_required(role=("admin", "super_admin"), permission="organizations.view")
def api_superadmin_pusi_insights():
    """Komuta Merkezi (Ana Sayfa Geliştirme Önerileri madde 5; yeni master
    prompt Bölüm 12): 'Pusi'nin Günlük Analizi' - KURAL TABANLI (gerçek bir
    LLM çağrısı YOK, bkz. server.py'deki mevcut AI-STUB yorumu,
    ai.analyze/generate_* ile aynı yaklaşım). Faz A-D'nin ürettiği verilerin
    üzerine ek bir sorgu katmanı değil, çoğunlukla onların BASİT bir yeniden
    özetlemesi. Her içgörü artık düz metin değil, {category, text, anchor}
    - category rozet rengini/ikonunu belirler (Fırsat/Risk/Öneri/Başarı/
    Analiz), anchor (varsa) frontend'de o DOM id'sine scroll eder (bkz.
    js/schools.js - Pusi ile aynı sayfada oldukları için ayrı bir sayfaya
    YÖNLENDİRME yok, sadece sayfa içi kaydırma)."""
    db = get_db()
    now = datetime.now()
    this_week_start = (now - timedelta(days=6)).strftime("%Y-%m-%d")
    last_week_start = (now - timedelta(days=13)).strftime("%Y-%m-%d")
    last_week_end = (now - timedelta(days=7)).strftime("%Y-%m-%d")
    insights = []

    exams_this_week = db.execute(
        "SELECT COUNT(*) c FROM exams WHERE date >= ?", (this_week_start,)
    ).fetchone()["c"]
    exams_last_week = db.execute(
        "SELECT COUNT(*) c FROM exams WHERE date >= ? AND date < ?", (last_week_start, last_week_end)
    ).fetchone()["c"]
    if exams_last_week > 0:
        change_pct = round((exams_this_week - exams_last_week) / exams_last_week * 100)
        if change_pct > 0:
            insights.append({"category": "Fırsat", "anchor": "schools-growth-card",
                              "text": f"Bu hafta platform kullanımı geçen haftaya göre %{change_pct} arttı."})
        elif change_pct < 0:
            insights.append({"category": "Risk", "anchor": "schools-growth-card",
                              "text": f"Bu hafta platform kullanımı geçen haftaya göre %{abs(change_pct)} azaldı."})

    declining_count = db.execute(
        "SELECT COUNT(*) c FROM ("
        "  SELECT e.organization_id, "
        "  SUM(CASE WHEN e.date >= ? THEN 1 ELSE 0 END) AS cur_c, "
        "  SUM(CASE WHEN e.date >= ? AND e.date < ? THEN 1 ELSE 0 END) AS prev_c "
        "  FROM exams e GROUP BY e.organization_id"
        ") t WHERE t.prev_c >= 3 AND t.cur_c < t.prev_c * 0.7",
        (this_week_start, last_week_start, last_week_end),
    ).fetchone()["c"]
    if declining_count > 0:
        insights.append({"category": "Risk", "anchor": "schools-rankings-card",
                          "text": f"{declining_count} okulda deneme girişleri geçen haftaya göre ciddi şekilde azaldı."})

    new_school_cutoff = (now - timedelta(days=30)).isoformat()
    new_schools = db.execute(
        "SELECT COUNT(*) c FROM organizations WHERE created_at >= ?", (new_school_cutoff,)
    ).fetchone()["c"]
    new_schools_with_exam = db.execute(
        "SELECT COUNT(DISTINCT o.id) c FROM organizations o JOIN exams e ON e.organization_id = o.id "
        "WHERE o.created_at >= ?", (new_school_cutoff,)
    ).fetchone()["c"]
    if new_schools > 0:
        completion_pct = round(new_schools_with_exam / new_schools * 100)
        insights.append({"category": "Başarı" if completion_pct >= 50 else "Analiz", "anchor": "schools-table-card",
                          "text": f"Son 30 günde kayıt olan okulların %{completion_pct}'i ilk denemesini tamamladı."})

    near_limit_count = db.execute(
        "SELECT COUNT(*) c FROM organizations o WHERE o.user_limit IS NOT NULL "
        "AND (SELECT COUNT(*) FROM students s WHERE s.organization_id=o.id) >= o.user_limit * 0.9 "
        "AND o.status != 'inactive'"
    ).fetchone()["c"]
    if near_limit_count > 0:
        insights.append({"category": "Öneri", "anchor": "schools-table-card",
                          "text": f"{near_limit_count} okulun kullanıcı limiti dolmak üzere - paket yükseltme önerisi yapılabilir."})

    if not insights:
        insights.append({"category": "Analiz", "anchor": None,
                          "text": "Platform genelinde dikkat çeken bir değişiklik yok, her şey yolunda görünüyor."})

    return jsonify(insights)


def _compute_attention_items(db):
    """Komuta Merkezi (Ana Sayfa Geliştirme Önerileri, madde 2): 'şu an
    ilgilenmem gereken ne var' sorusunu tek bir listede cevaplar. Her satır
    zaten var olan bir sinyalin (limit/trial/inceleme/giriş/hatalı dosya)
    üzerine kurulu - burada YENİ bir hesaplama yok, sadece toplama +
    önceliklendirme (severity). 'key' alanı SABİT (madde 9 - Bildirim
    Merkezi'nin bu listeyi bildirime çevirirken tekrar tekrar aynı olayı
    YENİ bildirim olarak oluşturmaması için, bkz. _sync_notifications)."""
    _process_trial_lifecycle(db)
    items = []

    near_limit_schools = db.execute(
        "SELECT o.id, o.name, o.user_limit, (SELECT COUNT(*) FROM students s WHERE s.organization_id=o.id) AS c "
        "FROM organizations o WHERE o.user_limit IS NOT NULL "
        "AND (SELECT COUNT(*) FROM students s WHERE s.organization_id=o.id) >= o.user_limit * 0.9 "
        "AND o.status != 'inactive'"
    ).fetchall()
    if near_limit_schools:
        items.append({
            "key": "near_limit", "severity": "critical", "icon": "🔴",
            "text": f"{len(near_limit_schools)} okulun kullanıcı limiti %90'a ulaştı",
            "page": "schools", "count": len(near_limit_schools),
            "detail": [{"id": r["id"], "name": r["name"], "usage": f"{r['c']}/{r['user_limit']}"} for r in near_limit_schools],
        })

    soon_cutoff = (datetime.now() + timedelta(days=7)).isoformat()
    expiring_trials = db.execute(
        "SELECT id, name, trial_ends_at FROM organizations "
        "WHERE status='trial' AND trial_ends_at IS NOT NULL AND trial_ends_at <= ?",
        (soon_cutoff,),
    ).fetchall()
    if expiring_trials:
        items.append({
            "key": "expiring_trial", "severity": "warning", "icon": "🟡",
            "text": f"{len(expiring_trials)} okulun aboneliği 7 gün içinde bitecek",
            "page": "schools", "count": len(expiring_trials),
            "detail": [{"id": r["id"], "name": r["name"], "trialEndsAt": r["trial_ends_at"]} for r in expiring_trials],
        })

    pending_questions = db.execute(
        "SELECT COUNT(*) c FROM question_bank WHERE status IN ('pending_review','reviewed')"
    ).fetchone()["c"]
    if pending_questions:
        items.append({
            "key": "pending_questions", "severity": "info", "icon": "🟠",
            "text": f"{pending_questions} soru incelenmeyi bekliyor",
            "page": "question-bank", "count": pending_questions,
        })

    # created_at < 30 gun kosulu: yeni olusturulmus (henuz giris yapma
    # firsati olmamis) bir okulu yanlislikla "hareketsiz" diye isaretlememek icin.
    inactive_cutoff = (datetime.now() - timedelta(days=30)).isoformat()
    dormant_schools = db.execute(
        "SELECT o.id, o.name FROM organizations o WHERE o.status != 'inactive' AND o.created_at < ? "
        "AND NOT EXISTS (SELECT 1 FROM users u WHERE u.organization_id=o.id AND u.last_login >= ?)",
        (inactive_cutoff, inactive_cutoff),
    ).fetchall()
    if dormant_schools:
        items.append({
            "key": "dormant_schools", "severity": "critical", "icon": "🔴",
            "text": f"{len(dormant_schools)} okul son 30 gündür sisteme giriş yapmadı",
            "page": "schools", "count": len(dormant_schools),
            "detail": [{"id": r["id"], "name": r["name"]} for r in dormant_schools],
        })

    failed_batches = db.execute(
        "SELECT COUNT(*) c FROM question_import_batches WHERE status='failed'"
    ).fetchone()["c"]
    if failed_batches:
        items.append({
            "key": "failed_batches", "severity": "warning", "icon": "🟡",
            "text": f"{failed_batches} dosya hatalı format nedeniyle işlenemedi",
            "page": "question-bank", "count": failed_batches,
        })

    severity_order = {"critical": 0, "warning": 1, "info": 2}
    items.sort(key=lambda it: severity_order.get(it["severity"], 3))
    return items


@app.route("/api/superadmin/attention-items")
@login_required(role=("admin", "super_admin"), permission="organizations.view")
def api_superadmin_attention_items():
    return jsonify(_compute_attention_items(get_db()))


@app.route("/api/superadmin/system-health")
@login_required(role=("admin", "super_admin"), permission="organizations.view")
def api_superadmin_system_health():
    """Komuta Merkezi (Ana Sayfa Geliştirme Önerileri, Faz H): basitleştirilmiş
    sistem sağlığı sinyali - gerçek altyapı izleme (CPU/RAM/ağ) DEĞİL, zaten
    var olan DB üzerinden ölçülebilen üç sinyal: bağlantı gecikmesi, dosya
    boyutu, ve son 24 saatteki başarısız soru-havuzu içe aktarmaları (bkz.
    _compute_attention_items'taki 'failed_batches' ile aynı kaynak, burada
    platform genelinde ve zaman pencereli)."""
    db = get_db()

    db_start = datetime.now()
    db.execute("SELECT 1").fetchone()
    db_latency_ms = round((datetime.now() - db_start).total_seconds() * 1000, 1)

    page_count = db.execute("PRAGMA page_count").fetchone()[0]
    page_size = db.execute("PRAGMA page_size").fetchone()[0]
    db_size_mb = round(page_count * page_size / (1024 * 1024), 1)

    cutoff_24h = (datetime.now() - timedelta(hours=24)).isoformat()
    failed_24h = db.execute(
        "SELECT COUNT(*) c FROM question_import_batches WHERE status='failed' AND created_at >= ?",
        (cutoff_24h,),
    ).fetchone()["c"]

    uptime_seconds = int((datetime.now() - _SERVER_STARTED_AT).total_seconds())

    if db_latency_ms > 200 or failed_24h >= 5:
        status = "critical"
    elif db_latency_ms > 50 or failed_24h > 0:
        status = "warning"
    else:
        status = "ok"

    return jsonify({
        "status": status,
        "dbLatencyMs": db_latency_ms,
        "dbSizeMb": db_size_mb,
        "failedImportsLast24h": failed_24h,
        "uptimeSeconds": uptime_seconds,
    })


def _sync_notifications(db, user_id):
    """Dikkat Gerekenler listesini (_compute_attention_items) bu adminin
    bildirimlerine yansıtır. 'archived' bir bildirime DOKUNULMAZ (kullanıcı
    kapattı - aynı olay devam ediyor diye tekrar tekrar geri gelmesin).
    'unread'/'read' bir bildirimin METNİ güncellenir (ör. sayı değişmişse)
    ama durumu KORUNUR. Artık gerçekleşmeyen (attention-items'ta olmayan)
    unread/read bildirimler otomatik 'read' yapılır - sorun kendiliğinden
    çözülmüş demektir, bildirim merkezinde eski/yanıltıcı kalmasın."""
    now = datetime.now().isoformat()
    items = _compute_attention_items(db)
    active_keys = set()
    for item in items:
        active_keys.add(item["key"])
        existing = db.execute(
            "SELECT id, status FROM platform_notifications WHERE user_id=? AND notif_key=?",
            (user_id, item["key"]),
        ).fetchone()
        if existing and existing["status"] == "archived":
            continue
        if existing:
            db.execute(
                "UPDATE platform_notifications SET text=?, severity=?, page=?, updated_at=? WHERE id=?",
                (item["text"], item["severity"], item["page"], now, existing["id"]),
            )
        else:
            db.execute(
                "INSERT INTO platform_notifications (user_id, notif_key, text, severity, page, status, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (user_id, item["key"], item["text"], item["severity"], item["page"], "unread", now, now),
            )
    # artik gecerli olmayan (cozulmus) unread/read bildirimleri sessizce 'read' yap
    stale = db.execute(
        "SELECT id, notif_key FROM platform_notifications WHERE user_id=? AND status != 'archived'", (user_id,)
    ).fetchall()
    for row in stale:
        if row["notif_key"] not in active_keys:
            db.execute("UPDATE platform_notifications SET status='read', updated_at=? WHERE id=?", (now, row["id"]))
    db.commit()


@app.route("/api/superadmin/notifications")
@login_required(role=("admin", "super_admin"), permission="organizations.view")
def api_superadmin_list_notifications():
    db = get_db()
    _sync_notifications(db, session["user_id"])
    rows = db.execute(
        "SELECT * FROM platform_notifications WHERE user_id=? AND status != 'archived' ORDER BY "
        "CASE status WHEN 'unread' THEN 0 ELSE 1 END, created_at DESC",
        (session["user_id"],),
    ).fetchall()
    unread_count = sum(1 for r in rows if r["status"] == "unread")
    return jsonify({
        "unreadCount": unread_count,
        "notifications": [{
            "id": r["id"], "text": r["text"], "severity": r["severity"], "page": r["page"],
            "status": r["status"], "createdAt": r["created_at"],
        } for r in rows],
    })


@app.route("/api/superadmin/notifications/<int:notif_id>/read", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="organizations.view")
def api_superadmin_read_notification(notif_id):
    db = get_db()
    db.execute(
        "UPDATE platform_notifications SET status='read', updated_at=? WHERE id=? AND user_id=?",
        (datetime.now().isoformat(), notif_id, session["user_id"]),
    )
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/superadmin/notifications/<int:notif_id>/archive", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="organizations.view")
def api_superadmin_archive_notification(notif_id):
    db = get_db()
    db.execute(
        "UPDATE platform_notifications SET status='archived', updated_at=? WHERE id=? AND user_id=?",
        (datetime.now().isoformat(), notif_id, session["user_id"]),
    )
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/superadmin/organizations", methods=["GET"])
@login_required(role=("admin", "super_admin"), permission="organizations.view")
def api_superadmin_list_organizations():
    db = get_db()
    _process_trial_lifecycle(db)  # bu listeyi her goruntuleyen, suresi gecmis trial'lari da tetikler
    rows = db.execute(
        "SELECT o.id, o.name, o.slug, o.email, o.phone, o.address, o.status, o.created_at, "
        "o.user_limit, o.trial_ends_at, "
        "(SELECT COUNT(*) FROM users WHERE organization_id=o.id AND role='admin') AS admin_count, "
        "(SELECT COUNT(*) FROM students WHERE organization_id=o.id) AS student_count, "
        "(SELECT MAX(last_login) FROM users WHERE organization_id=o.id) AS last_activity "
        "FROM organizations o ORDER BY o.created_at DESC"
    ).fetchall()
    # Ana Sayfa Geliştirme Önerileri madde 3: okul listesine "Sistem Sağlığı"
    # skoru eklenir - okul sayısı bu ölçekte küçük olduğu için (N sorgu x
    # okul sayısı) burada kabul edilebilir, mevcut admin_count/student_count
    # alt sorguları da zaten aynı desende.
    return jsonify([{
        "id": r["id"], "name": r["name"], "slug": r["slug"], "email": r["email"],
        "phone": r["phone"], "address": r["address"], "status": r["status"],
        "createdAt": r["created_at"], "adminCount": r["admin_count"], "studentCount": r["student_count"],
        "userLimit": r["user_limit"], "trialEndsAt": r["trial_ends_at"], "lastActivity": r["last_activity"],
        "health": _compute_school_health(db, r["id"]),
    } for r in rows])


@app.route("/api/superadmin/organizations", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="organizations.create")
def api_superadmin_create_organization():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    admin_username = (data.get("adminUsername") or "").strip()
    admin_password = data.get("adminPassword") or ""
    admin_display_name = (data.get("adminDisplayName") or "").strip() or admin_username
    email = (data.get("email") or "").strip() or None
    phone = (data.get("phone") or "").strip() or None
    address = (data.get("address") or "").strip() or None
    user_limit = data.get("userLimit")
    user_limit = int(user_limit) if user_limit not in (None, "") else None
    if user_limit is not None and user_limit < 1:
        return jsonify({"error": "Kullanıcı limiti en az 1 olmalı."}), 400
    trial_ends_at = (data.get("trialEndsAt") or "").strip() or None
    status = "trial" if trial_ends_at else "active"

    if not name or not admin_username or not admin_password:
        return jsonify({"error": "Okul adı, yönetici kullanıcı adı ve şifresi gerekli."}), 400
    if len(admin_password) < 4:
        return jsonify({"error": "Şifre en az 4 karakter olmalı."}), 400

    db = get_db()
    if db.execute("SELECT id FROM users WHERE username = ?", (admin_username,)).fetchone():
        return jsonify({"error": "Bu kullanıcı adı zaten kullanılıyor."}), 400

    base_slug = _slugify(name)
    slug = base_slug
    suffix = 2
    while db.execute("SELECT id FROM organizations WHERE slug = ?", (slug,)).fetchone():
        slug = f"{base_slug}-{suffix}"
        suffix += 1

    now = datetime.now().isoformat()
    cur = db.execute(
        "INSERT INTO organizations (name, slug, email, phone, address, status, user_limit, trial_ends_at, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (name, slug, email, phone, address, status, user_limit, trial_ends_at, now, now),
    )
    org_id = cur.lastrowid
    admin_cur = db.execute(
        "INSERT INTO users (username, password_hash, role, display_name, organization_id, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (admin_username, hash_password(admin_password), "admin", admin_display_name, org_id, now),
    )
    db.commit()
    # Yeni admin'in user_roles (INSTITUTION_ADMIN) kaydini almasi icin -
    # aksi halde has_permission() kontrolleri (login_required(permission=...))
    # bu yeni hesap icin hep basarisiz olurdu.
    run_v2_migration(db)
    log_audit(db, "ORGANIZATION_CREATED", resource_type="organization", resource_id=org_id)
    return jsonify({
        "ok": True,
        "organization": {"id": org_id, "name": name, "slug": slug},
        "admin": {"id": admin_cur.lastrowid, "username": admin_username},
    })


@app.route("/api/superadmin/organizations/<int:org_id>", methods=["PATCH"])
@login_required(role=("admin", "super_admin"), permission="organizations.update")
def api_superadmin_update_organization(org_id):
    """Bir okulun ad/iletisim bilgilerini kismi gunceller - status (aktif/
    pasif) BURADAN degil, ayri toggle-status ucundan degistirilir (bkz.
    asagisi) - iki farkli niyet (metadata duzenleme vs. erisimi kesme)
    tek bir PATCH gövdesinde karışmasın."""
    db = get_db()
    org = db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone()
    if not org:
        return jsonify({"error": "Okul bulunamadı."}), 404

    data = request.get_json(silent=True) or {}
    fields, values = [], []
    if "name" in data:
        name = (data.get("name") or "").strip()
        if not name:
            return jsonify({"error": "Okul adı boş olamaz."}), 400
        fields.append("name = ?")
        values.append(name)
    if "email" in data:
        fields.append("email = ?")
        values.append((data.get("email") or "").strip() or None)
    if "phone" in data:
        fields.append("phone = ?")
        values.append((data.get("phone") or "").strip() or None)
    if "address" in data:
        fields.append("address = ?")
        values.append((data.get("address") or "").strip() or None)
    if "userLimit" in data:
        user_limit = data.get("userLimit")
        user_limit = int(user_limit) if user_limit not in (None, "") else None
        if user_limit is not None and user_limit < 1:
            return jsonify({"error": "Kullanıcı limiti en az 1 olmalı."}), 400
        fields.append("user_limit = ?")
        values.append(user_limit)

    if not fields:
        return jsonify({"error": "Güncellenecek bir alan gönderilmedi."}), 400

    fields.append("updated_at = ?")
    values.append(datetime.now().isoformat())
    values.append(org_id)
    db.execute(f"UPDATE organizations SET {', '.join(fields)} WHERE id = ?", values)
    db.commit()
    log_audit(db, "ORGANIZATION_UPDATED", resource_type="organization", resource_id=org_id)
    return jsonify({"ok": True})


@app.route("/api/superadmin/organizations/<int:org_id>/toggle-status", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="organizations.archive")
def api_superadmin_toggle_organization_status(org_id):
    """Bir okulu aktif/pasif yapar (soft archive - hard delete YOK, bkz. plan
    context). Pasif bir okulun kullanicilari giris yapamaz (bkz. api_login),
    ama platform sahibi ?school_id= ile o okulu goruntulemeye/yeniden aktive
    etmeye devam edebilir - _effective_org_id'ye kasitli olarak dokunulmadi."""
    db = get_db()
    org = db.execute("SELECT status FROM organizations WHERE id = ?", (org_id,)).fetchone()
    if not org:
        return jsonify({"error": "Okul bulunamadı."}), 404
    # 'trial' de "erisimi acik" sayilir - manuel Pasiflestir bir trial okulu
    # da kapatabilmeli (bkz. buton: her iki durumda da tek bir "Pasiflestir"
    # aksiyonu var, ayri bir "trial'i iptal et" UI'i yok). trial_ends_at
    # BILEREK temizlenmiyor - Aktiflestir'e basilirsa okul yeniden trial'a
    # DONMEZ (dogrudan 'active' olur), bu yuzden eski tarih ortada kalmasi
    # zararsiz (bkz. _process_trial_lifecycle: sadece status='trial' iken bakar).
    new_status = "inactive" if org["status"] in ("active", "trial") else "active"
    db.execute(
        "UPDATE organizations SET status = ?, updated_at = ? WHERE id = ?",
        (new_status, datetime.now().isoformat(), org_id),
    )
    db.commit()
    log_audit(db, "ORGANIZATION_STATUS_CHANGED", resource_type="organization", resource_id=org_id)
    return jsonify({"ok": True, "status": new_status})


@app.route("/api/superadmin/organizations/<int:org_id>/extend-trial", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="organizations.archive")
def api_superadmin_extend_trial(org_id):
    """Trial bitis tarihini manuel olarak degistirir (bolum 4: 'Super Admin
    manuel olarak trial suresini uzatabilir'). Suresi zaten dolup 'inactive'e
    dusmus bir okulu da (yeni bir gelecek tarih verilerek) trial'a GERI
    DONDURUR - aksi halde bir okulu kurtarmanin tek yolu status'u dogrudan
    'active' yapmak olurdu ki bu trial baglamini tamamen kaybederdi."""
    db = get_db()
    org = db.execute("SELECT id, status FROM organizations WHERE id = ?", (org_id,)).fetchone()
    if not org:
        return jsonify({"error": "Okul bulunamadı."}), 404

    data = request.get_json(silent=True) or {}
    trial_ends_at = (data.get("trialEndsAt") or "").strip()
    if not trial_ends_at:
        return jsonify({"error": "Yeni trial bitiş tarihi gerekli."}), 400
    if trial_ends_at <= datetime.now().isoformat():
        return jsonify({"error": "Trial bitiş tarihi gelecekte olmalı."}), 400

    db.execute(
        "UPDATE organizations SET status = 'trial', trial_ends_at = ?, updated_at = ? WHERE id = ?",
        (trial_ends_at, datetime.now().isoformat(), org_id),
    )
    db.commit()
    log_audit(db, "ORGANIZATION_TRIAL_EXTENDED", resource_type="organization", resource_id=org_id)
    return jsonify({"ok": True, "status": "trial", "trialEndsAt": trial_ends_at})


# ============================================================
# API: Süper admin - admin hesapları yönetimi (admin-panel-prompt.md bölüm 1)
# ============================================================
# "Admin oluşturma/silme" SADECE admins.manage iznine sahip hesaplara açık
# (bugün: PLATFORM_ADMIN - platform sahibi). ASSISTANT_ADMIN (Admin
# Yardımcısı) kasıtlı olarak bu izne sahip DEĞİL - PERMISSION_SEED'in geri
# kalanının tamamına sahip olsa da bu uçlara giremez (bkz. ROLE_PERMISSIONS_SEED).
ADMIN_SUBROLES = {
    "PLATFORM_ADMIN": {"label": "Süper Admin", "requiresOrg": False},
    "ASSISTANT_ADMIN": {"label": "Admin Yardımcısı", "requiresOrg": False},
    "INSTITUTION_ADMIN": {"label": "Okul Admini", "requiresOrg": True},
    "DATA_ADMIN": {"label": "Veri Giriş Admini", "requiresOrg": True},
}
# Bu ekrandan doğrudan oluşturulabilen/atanabilen roller - PLATFORM_ADMIN
# (Süper Admin) kasıtlı olarak dışarıda: platform sahipliği kadar hassas bir
# atama bugün sadece grant_platform_admin.py script'i (doğrudan sunucu
# erişimi) üzerinden yapılabilir.
ASSIGNABLE_ADMIN_SUBROLES = ("ASSISTANT_ADMIN", "INSTITUTION_ADMIN", "DATA_ADMIN")


def _admin_subrole(db, user_id, legacy_role):
    """role IN ('admin','super_admin') olan bir kullanıcının v2 rollerinden
    admin-panel-prompt.md'deki 4 rolden hangisine karşılık geldiğini türetir.
    NOT: DATA_ADMIN, legacy role='admin' + organization_id üzerine EK bir v2
    rol olarak verilir - ama organization_id'si olan her 'admin' otomatik
    olarak INSTITUTION_ADMIN'i de taşır (bkz. LEGACY_ROLE_TO_NEW_ROLE), bu
    yüzden DATA_ADMIN önce kontrol edilir (varsa "Veri Giriş Admini" olarak
    gösterilir) ama bugün itibarıyla bu hesap fiilen INSTITUTION_ADMIN'in tüm
    izinlerini de taşımaya devam eder - has_permission() OR mantığıyla
    çalıştığı için (bkz. exams.create ile ilgili yorum, admin-panel-prompt.md
    bölüm 7 - ayrı, gelecekteki bir iş)."""
    if legacy_role == "super_admin":
        return "PLATFORM_ADMIN"
    names = {r["name"] for r in db.execute(
        "SELECT r.name FROM user_roles ur JOIN roles r ON r.id = ur.role_id WHERE ur.user_id = ?",
        (user_id,),
    ).fetchall()}
    if "PLATFORM_ADMIN" in names:
        return "PLATFORM_ADMIN"
    if "DATA_ADMIN" in names:
        return "DATA_ADMIN"
    if "ASSISTANT_ADMIN" in names:
        return "ASSISTANT_ADMIN"
    return "INSTITUTION_ADMIN"


@app.route("/api/superadmin/admins", methods=["GET"])
@login_required(role=("admin", "super_admin"), permission="admins.manage")
def api_superadmin_list_admins():
    db = get_db()
    rows = db.execute(
        "SELECT u.id, u.username, u.display_name, u.email, u.phone, u.role, "
        "u.organization_id, u.active, u.created_at, o.name AS org_name "
        "FROM users u LEFT JOIN organizations o ON o.id = u.organization_id "
        "WHERE u.role IN ('admin', 'super_admin') ORDER BY u.created_at DESC"
    ).fetchall()
    result = []
    for r in rows:
        sub_role = _admin_subrole(db, r["id"], r["role"])
        result.append({
            "id": r["id"], "username": r["username"], "displayName": r["display_name"],
            "email": r["email"], "phone": r["phone"], "active": bool(r["active"]),
            "createdAt": r["created_at"], "organizationId": r["organization_id"],
            "organizationName": r["org_name"], "subRole": sub_role,
            "subRoleLabel": ADMIN_SUBROLES[sub_role]["label"],
            "isSelf": r["id"] == session["user_id"],
        })
    return jsonify(result)


@app.route("/api/superadmin/admins", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="admins.manage")
def api_superadmin_create_admin():
    """Yeni bir admin-katmanı hesabı oluşturur - Admin Yardımcısı / Okul
    Admini / Veri Girişi Admini (bkz. ASSIGNABLE_ADMIN_SUBROLES)."""
    data = request.get_json(silent=True) or {}
    sub_role = (data.get("subRole") or "").strip().upper()
    if sub_role not in ASSIGNABLE_ADMIN_SUBROLES:
        return jsonify({"error": "Geçersiz rol."}), 400

    display_name = (data.get("displayName") or "").strip()
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    email = (data.get("email") or "").strip() or None
    phone = (data.get("phone") or "").strip() or None

    if not display_name or not username or not password:
        return jsonify({"error": "Ad soyad, kullanıcı adı ve şifre gerekli."}), 400
    if len(password) < 4:
        return jsonify({"error": "Şifre en az 4 karakter olmalı."}), 400

    db = get_db()
    requires_org = ADMIN_SUBROLES[sub_role]["requiresOrg"]
    org_id = None
    if requires_org:
        org_id = data.get("organizationId")
        if not org_id:
            return jsonify({"error": "Bu rol için bir okul seçilmeli."}), 400
        org_id = int(org_id)
        if not db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone():
            return jsonify({"error": "Okul bulunamadı."}), 404

    if db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone():
        return jsonify({"error": "Bu kullanıcı adı zaten kullanılıyor."}), 400

    now = datetime.now().isoformat()
    cur = db.execute(
        "INSERT INTO users (username, password_hash, role, display_name, email, phone, organization_id, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (username, hash_password(password), "admin", display_name, email, phone, org_id, now),
    )
    user_id = cur.lastrowid
    db.commit()
    # ONEMLI SIRA: ASSISTANT_ADMIN/DATA_ADMIN'in ek v2 rolu run_v2_migration'dan
    # ONCE atanmali. run_v2_migration -> _seed_reference_data, organization_id
    # NULL olan ve "organization.manage" izni VERMEYEN her admin'i varsayilan
    # okula geri baglar (bkz. o fonksiyondaki NOT IN alt sorgusu) - eger once
    # migration calisip SONRA rol verilseydi, org_id=NULL kalmasi gereken bir
    # Admin Yardimcisi bu backfill tarafindan yanlislikla varsayilan okula
    # atanirdi (grant_platform_admin.py'nin de zaten bu sirayla calismasinin
    # nedeni ayni).
    if sub_role in ("ASSISTANT_ADMIN", "DATA_ADMIN"):
        role_row = db.execute("SELECT id FROM roles WHERE name = ?", (sub_role,)).fetchone()
        db.execute("INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)", (user_id, role_row["id"]))
        db.commit()
    # legacy role='admin' -> organization_id varsa INSTITUTION_ADMIN'i otomatik eşitler.
    run_v2_migration(db)
    log_audit(db, "ADMIN_CREATED", resource_type="user", resource_id=user_id)
    return jsonify({"ok": True, "id": user_id, "username": username})


@app.route("/api/superadmin/admins/<int:user_id>", methods=["PATCH"])
@login_required(role=("admin", "super_admin"), permission="admins.manage")
def api_superadmin_update_admin(user_id):
    db = get_db()
    user = db.execute(
        "SELECT id FROM users WHERE id = ? AND role IN ('admin','super_admin')", (user_id,)
    ).fetchone()
    if not user:
        return jsonify({"error": "Admin bulunamadı."}), 404

    data = request.get_json(silent=True) or {}
    fields, values = [], []
    if "displayName" in data:
        display_name = (data.get("displayName") or "").strip()
        if not display_name:
            return jsonify({"error": "Ad soyad boş olamaz."}), 400
        fields.append("display_name = ?")
        values.append(display_name)
    if "email" in data:
        fields.append("email = ?")
        values.append((data.get("email") or "").strip() or None)
    if "phone" in data:
        fields.append("phone = ?")
        values.append((data.get("phone") or "").strip() or None)

    if "subRole" in data:
        if user_id == session["user_id"]:
            return jsonify({"error": "Kendi rolünüzü değiştiremezsiniz."}), 400
        sub_role = (data.get("subRole") or "").strip().upper()
        if sub_role not in ASSIGNABLE_ADMIN_SUBROLES:
            return jsonify({"error": "Geçersiz rol."}), 400
        requires_org = ADMIN_SUBROLES[sub_role]["requiresOrg"]
        org_id = None
        if requires_org:
            org_id = data.get("organizationId")
            if not org_id:
                return jsonify({"error": "Bu rol için bir okul seçilmeli."}), 400
            org_id = int(org_id)
            if not db.execute("SELECT id FROM organizations WHERE id = ?", (org_id,)).fetchone():
                return jsonify({"error": "Okul bulunamadı."}), 404
        fields.append("organization_id = ?")
        values.append(org_id)
        # eski ASSISTANT_ADMIN/DATA_ADMIN ek v2 rolünü temizleyip yenisini ver
        # (INSTITUTION_ADMIN kasıtlı olarak silinmiyor - kaldırılsa bile
        # ASSISTANT_ADMIN/PLATFORM_ADMIN'in izin kümesi zaten onu kapsıyor,
        # bkz. _admin_subrole yorumu).
        for extra in ("ASSISTANT_ADMIN", "DATA_ADMIN"):
            role_row = db.execute("SELECT id FROM roles WHERE name = ?", (extra,)).fetchone()
            db.execute("DELETE FROM user_roles WHERE user_id = ? AND role_id = ?", (user_id, role_row["id"]))
        if sub_role in ("ASSISTANT_ADMIN", "DATA_ADMIN"):
            role_row = db.execute("SELECT id FROM roles WHERE name = ?", (sub_role,)).fetchone()
            db.execute("INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)", (user_id, role_row["id"]))

    if not fields:
        return jsonify({"error": "Güncellenecek bir alan gönderilmedi."}), 400

    fields_sql = ", ".join(fields)
    db.execute(f"UPDATE users SET {fields_sql} WHERE id = ?", values + [user_id])
    db.commit()
    log_audit(db, "ADMIN_UPDATED", resource_type="user", resource_id=user_id)
    return jsonify({"ok": True})


@app.route("/api/superadmin/admins/<int:user_id>/toggle-status", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="admins.manage")
def api_superadmin_toggle_admin_status(user_id):
    if user_id == session["user_id"]:
        return jsonify({"error": "Kendi hesabınızı pasifleştiremezsiniz."}), 400
    db = get_db()
    user = db.execute(
        "SELECT id, active FROM users WHERE id = ? AND role IN ('admin','super_admin')", (user_id,)
    ).fetchone()
    if not user:
        return jsonify({"error": "Admin bulunamadı."}), 404

    new_active = 0 if user["active"] else 1
    if not new_active:
        # Platformun kilitlenmemesi icin en az bir aktif admins.manage
        # sahibi (Süper Admin) her zaman kalmali.
        others = db.execute(
            "SELECT COUNT(*) AS c FROM users u "
            "JOIN user_roles ur ON ur.user_id = u.id "
            "JOIN role_permissions rp ON rp.role_id = ur.role_id "
            "JOIN permissions p ON p.id = rp.permission_id "
            "WHERE p.name = 'admins.manage' AND u.active = 1 AND u.id != ?",
            (user_id,),
        ).fetchone()["c"]
        if others == 0:
            return jsonify({"error": "Son aktif Süper Admin hesabı pasifleştirilemez."}), 400

    db.execute("UPDATE users SET active = ? WHERE id = ?", (new_active, user_id))
    db.commit()
    log_audit(db, "ADMIN_STATUS_CHANGED", resource_type="user", resource_id=user_id)
    return jsonify({"ok": True, "active": bool(new_active)})


@app.route("/api/superadmin/audit-logs")
@login_required(role=("admin", "super_admin"), permission="system.logs")
def api_superadmin_audit_logs():
    """Denetim kaydi goruntuleyici. audit_logs.organization_id, ISLEMI YAPAN
    kullanicinin okulunu tutar (bkz. log_audit) - yani filtre "bu okulun
    KENDI personelinin yaptigi islemler" anlamina gelir, "bu okulu etkileyen
    islemler" degil (ornegin platform sahibinin baska bir okulu duzenlemesi
    kendi okulunun logunda gorunur, duzenlenen okulun degil - mevcut
    log_audit tasarimi boyle, burada degistirilmiyor).
    organization.manage izni olmayan (normal okul admini/delege) sadece
    kendi okulunun loglarini gorur, ?school_id= YOK SAYILIR (_effective_org_id
    ile ayni IDOR-guvenli desen)."""
    db = get_db()
    # 2026-11-11: saf platform hesabinin (organization_id NULL) kendi okulu
    # yok - eskiden bu uc her zaman 400 "Okul secilmedi" donuyordu. Platform
    # yetkilisi okul secmezse TUM platformun loglarini gorur (okulsuz,
    # platform islemleri dahil); ?school_id= ile tek okula suzer.
    platform_wide = (has_permission(db, session["user_id"], "organization.manage")
                     and not request.args.get("school_id")
                     and _effective_org_id(db) is None)
    org_id = None if platform_wide else _effective_org_id(db)
    if org_id is None and not platform_wide:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    limit = min(request.args.get("limit", 50, type=int) or 50, 200)
    before_id = request.args.get("before_id", type=int)
    query = (
        "SELECT al.id, al.action, al.resource_type, al.resource_id, al.ip_address, al.created_at, "
        "al.organization_id, o.name AS org_name, u.username, u.display_name "
        "FROM audit_logs al LEFT JOIN users u ON u.id = al.user_id "
        "LEFT JOIN organizations o ON o.id = al.organization_id WHERE 1=1"
    )
    params = []
    if not platform_wide:
        query += " AND al.organization_id = ?"
        params.append(org_id)
    if before_id:
        query += " AND al.id < ?"
        params.append(before_id)
    query += " ORDER BY al.id DESC LIMIT ?"
    params.append(limit)
    rows = db.execute(query, params).fetchall()
    return jsonify([{
        "id": r["id"], "action": r["action"], "resourceType": r["resource_type"],
        "resourceId": r["resource_id"], "ipAddress": r["ip_address"], "createdAt": r["created_at"],
        "actorUsername": r["username"], "actorDisplayName": r["display_name"],
        "organizationId": r["organization_id"], "organizationName": r["org_name"],
    } for r in rows])


# ============================================================
# API: Okul kodu / davet linkiyle kendi kendine kayıt
# ============================================================
# Iki ayri mekanizma: ogretmen okul-geneli TEK koda (organizations.
# teacher_invite_code) baglanir - belirli bir ogrenci kaydina bagli
# olmadigi icin. Veli/ogrenci ise MUTLAKA var olan bir students satirina
# baglanmali - school_number guvenilir bir kanit alani olmadigi icin
# (UNIQUE/NOT NULL degil), bunun yerine ogrenciye ozel, tahmin edilemez
# bir token (student_invite_tokens) kullanilir.

@app.route("/api/admin/teacher-invite", methods=["GET"])
@login_required(role=("admin", "teacher", "super_admin"), permission="users.manage")
def api_admin_get_teacher_invite():
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    org = db.execute("SELECT teacher_invite_code FROM organizations WHERE id = ?", (org_id,)).fetchone()
    code = org["teacher_invite_code"] if org else None
    if not code:
        code = secrets.token_urlsafe(9)
        db.execute("UPDATE organizations SET teacher_invite_code = ? WHERE id = ?", (code, org_id))
        db.commit()
    url = f"{_external_base_url()}/kayit-ogretmen.html?kod={code}"
    return jsonify({"code": code, "url": url})


@app.route("/api/admin/teacher-invite/regenerate", methods=["POST"])
@login_required(role=("admin", "super_admin"))
def api_admin_regenerate_teacher_invite():
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    code = secrets.token_urlsafe(9)
    db.execute("UPDATE organizations SET teacher_invite_code = ? WHERE id = ?", (code, org_id))
    db.commit()
    log_audit(db, "TEACHER_INVITE_REGENERATED", resource_type="organization", resource_id=org_id)
    url = f"{_external_base_url()}/kayit-ogretmen.html?kod={code}"
    return jsonify({"code": code, "url": url})


@app.route("/api/register/teacher/<code>")
def api_register_teacher_lookup(code):
    if _register_rate_limited(_client_ip()):
        return jsonify({"error": "Çok fazla deneme yapıldı. Lütfen biraz sonra tekrar deneyin."}), 429
    db = get_db()
    org = db.execute(
        "SELECT id, name FROM organizations WHERE teacher_invite_code = ? AND status IN ('active','trial')", (code,)
    ).fetchone()
    if not org:
        _register_record_attempt(_client_ip())
        return jsonify({"error": "Geçersiz veya süresi dolmuş davet kodu."}), 404
    class_names = [r["class_name"] for r in db.execute(
        "SELECT DISTINCT class_name FROM students WHERE organization_id = ? "
        "AND class_name IS NOT NULL AND class_name != '' ORDER BY class_name",
        (org["id"],),
    ).fetchall()]
    return jsonify({"organizationName": org["name"], "classNames": class_names})


@app.route("/api/register/teacher", methods=["POST"])
def api_register_teacher():
    if _register_rate_limited(_client_ip()):
        return jsonify({"error": "Çok fazla deneme yapıldı. Lütfen biraz sonra tekrar deneyin."}), 429
    data = request.get_json(silent=True) or {}
    code = (data.get("code") or "").strip()
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    display_name = (data.get("displayName") or "").strip() or username
    # Coklu sinif: "classNames" listesi; eski istemciler icin tek "className".
    raw_classes = data.get("classNames")
    if not isinstance(raw_classes, list):
        raw_classes = [data.get("className") or ""]
    selected_classes = []
    for c in raw_classes:
        c = str(c or "").strip()
        if c and c not in selected_classes:
            selected_classes.append(c)
    class_name = ",".join(selected_classes)
    homeroom_class = (data.get("homeroomClass") or "").strip()

    db = get_db()
    org = db.execute(
        "SELECT id FROM organizations WHERE teacher_invite_code = ? AND status IN ('active','trial')", (code,)
    ).fetchone()
    if not org:
        _register_record_attempt(_client_ip())
        return jsonify({"error": "Geçersiz veya süresi dolmuş davet kodu."}), 404
    if not username or not password or not class_name:
        return jsonify({"error": "Kullanıcı adı, şifre ve sınıf gerekli."}), 400
    if len(password) < 4:
        return jsonify({"error": "Şifre en az 4 karakter olmalı."}), 400
    if db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone():
        return jsonify({"error": "Bu kullanıcı adı zaten kullanılıyor."}), 400

    # Guvenlik: className frontend'deki acilir listeden geldigi VARSAYILIYORDU,
    # ama bu uc dogrudan cagrilirsa (davet kodu tek basina yeterli, admin
    # onayi yok) hicbir dogrulama yoktu - "*" (teacher_class_list() bunu TUM
    # siniflara sinirsiz erisim olarak yorumluyor) veya virgullu coklu sinif
    # listesi gonderilerek bir okulun butun ogrenci/sinav/sonuc verisine
    # okul-ici yetki yukseltmesi yapilabiliyordu (bkz. audit). Self-kayit
    # SADECE o okulda GERCEKTEN var olan TEK bir sinifa izin vermeli; coklu
    # sinif/"*" erisimi yalnizca admin'in bilerek verdigi bir yetki devri
    # olabilir (bkz. /api/admin/users/<id>/delegate), self-servis degil.
    # Guvenlik: "*" (tum siniflar) self-servis VERILEMEZ; secilen her sinif o
    # okulda GERCEKTEN var olmali. Sinif ogretmenligi (homeroom) secilen
    # siniflardan biri olmak zorunda. Tum siniflara erisim yalnizca admin'in
    # bilerek verdigi yetki devri (bkz. /api/admin/users/<id>/delegate).
    if any("*" in c or "," in c for c in selected_classes):
        return jsonify({"error": "Geçersiz sınıf adı."}), 400
    valid_classes = {r["class_name"] for r in db.execute(
        "SELECT DISTINCT class_name FROM students WHERE organization_id = ? "
        "AND class_name IS NOT NULL AND class_name != ''",
        (org["id"],),
    ).fetchall()}
    if any(c not in valid_classes for c in selected_classes):
        return jsonify({"error": "Geçersiz sınıf. Lütfen listeden sınıf seçin."}), 400
    if homeroom_class and homeroom_class not in selected_classes:
        return jsonify({"error": "Sınıf öğretmenliği, seçtiğiniz sınıflardan biri olmalı."}), 400

    cur = db.execute(
        "INSERT INTO users (username, password_hash, role, display_name, class_name, "
        "organization_id, created_at, homeroom_class_name) VALUES (?,?,?,?,?,?,?,?)",
        (username, hash_password(password), "teacher", display_name, class_name,
         org["id"], datetime.now().isoformat(), homeroom_class or None),
    )
    db.commit()
    _sync_new_users(db, [cur.lastrowid])
    log_audit(db, "TEACHER_SELF_REGISTERED", resource_type="user", resource_id=cur.lastrowid)
    return jsonify({"ok": True})


@app.route("/api/admin/students/<int:student_id>/invite", methods=["POST"])
@login_required(role=("admin", "teacher", "super_admin"), permission="users.manage")
def api_admin_get_student_invite(student_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    student = db.execute(
        "SELECT id FROM students WHERE id = ? AND organization_id = ?", (student_id, org_id)
    ).fetchone()
    if not student:
        return jsonify({"error": "Öğrenci bulunamadı."}), 404

    existing = db.execute(
        "SELECT token FROM student_invite_tokens WHERE student_id = ? AND organization_id = ? "
        "AND revoked_at IS NULL ORDER BY id DESC LIMIT 1",
        (student_id, org_id),
    ).fetchone()
    if existing:
        token = existing["token"]
    else:
        token = secrets.token_urlsafe(16)
        db.execute(
            "INSERT INTO student_invite_tokens (student_id, organization_id, token, created_at, created_by) "
            "VALUES (?,?,?,?,?)",
            (student_id, org_id, token, datetime.now().isoformat(), session.get("user_id")),
        )
        db.commit()
    url = f"{_external_base_url()}/kayit-ogrenci.html?token={token}"
    return jsonify({"token": token, "url": url})


@app.route("/api/admin/students/<int:student_id>/invite/revoke", methods=["POST"])
@login_required(role=("admin", "super_admin"))
def api_admin_revoke_student_invite(student_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    db.execute(
        "UPDATE student_invite_tokens SET revoked_at = ? "
        "WHERE student_id = ? AND organization_id = ? AND revoked_at IS NULL",
        (datetime.now().isoformat(), student_id, org_id),
    )
    db.commit()
    log_audit(db, "STUDENT_INVITE_REVOKED", resource_type="student", resource_id=student_id)
    return jsonify({"ok": True})


@app.route("/api/register/student/<token>")
def api_register_student_lookup(token):
    if _register_rate_limited(_client_ip()):
        return jsonify({"error": "Çok fazla deneme yapıldı. Lütfen biraz sonra tekrar deneyin."}), 429
    db = get_db()
    row = db.execute(
        "SELECT sit.student_id, o.name AS org_name, s.first_name, s.last_name "
        "FROM student_invite_tokens sit "
        "JOIN organizations o ON o.id = sit.organization_id "
        "JOIN students s ON s.id = sit.student_id "
        "WHERE sit.token = ? AND sit.revoked_at IS NULL",
        (token,),
    ).fetchone()
    if not row:
        _register_record_attempt(_client_ip())
        return jsonify({"error": "Geçersiz veya iptal edilmiş davet linki."}), 404
    last_initial = (row["last_name"] or "").strip()[:1]
    masked_name = f"{row['first_name']} {last_initial}." if last_initial else row["first_name"]
    has_student_account = bool(db.execute(
        "SELECT 1 FROM users WHERE role = 'student' AND student_id = ?", (row["student_id"],)
    ).fetchone())
    return jsonify({
        "organizationName": row["org_name"],
        "studentName": masked_name,
        "studentAccountTaken": has_student_account,
    })


@app.route("/api/register/student", methods=["POST"])
def api_register_student():
    if _register_rate_limited(_client_ip()):
        return jsonify({"error": "Çok fazla deneme yapıldı. Lütfen biraz sonra tekrar deneyin."}), 429
    data = request.get_json(silent=True) or {}
    token = (data.get("token") or "").strip()
    role = data.get("role")
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    display_name = (data.get("displayName") or "").strip() or username

    if role not in ("parent", "student"):
        return jsonify({"error": "Geçersiz rol."}), 400
    db = get_db()
    row = db.execute(
        "SELECT sit.student_id, sit.organization_id FROM student_invite_tokens sit "
        "WHERE sit.token = ? AND sit.revoked_at IS NULL",
        (token,),
    ).fetchone()
    if not row:
        _register_record_attempt(_client_ip())
        return jsonify({"error": "Geçersiz veya iptal edilmiş davet linki."}), 404
    if not username or not password:
        return jsonify({"error": "Kullanıcı adı ve şifre gerekli."}), 400
    if len(password) < 4:
        return jsonify({"error": "Şifre en az 4 karakter olmalı."}), 400
    if db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone():
        return jsonify({"error": "Bu kullanıcı adı zaten kullanılıyor."}), 400

    student_id, org_id = row["student_id"], row["organization_id"]
    if role == "student":
        existing_student_acc = db.execute(
            "SELECT 1 FROM users WHERE role = 'student' AND student_id = ?", (student_id,)
        ).fetchone()
        if existing_student_acc:
            return jsonify({"error": "Bu öğrenci için zaten bir hesap var."}), 400
        cur = db.execute(
            "INSERT INTO users (username, password_hash, role, student_id, display_name, "
            "organization_id, created_at) VALUES (?,?,?,?,?,?,?)",
            (username, hash_password(password), "student", student_id, display_name,
             org_id, datetime.now().isoformat()),
        )
    else:
        cur = db.execute(
            "INSERT INTO users (username, password_hash, role, display_name, "
            "organization_id, created_at) VALUES (?,?,?,?,?,?)",
            (username, hash_password(password), "parent", display_name,
             org_id, datetime.now().isoformat()),
        )
        db.execute(
            "INSERT OR IGNORE INTO parent_students (parent_user_id, student_id) VALUES (?,?)",
            (cur.lastrowid, student_id),
        )
    db.commit()
    _sync_new_users(db, [cur.lastrowid])
    log_audit(db, "STUDENT_SELF_REGISTERED" if role == "student" else "PARENT_SELF_REGISTERED",
              resource_type="user", resource_id=cur.lastrowid)
    return jsonify({"ok": True})


# ============================================================
# API: Admin - veri senkronizasyonu (tarayıcıdaki IndexedDB -> sunucu)
# ============================================================

@app.route("/api/admin/snapshot")
@login_required(role="admin")
def api_admin_snapshot():
    """Okulun kendi (source='browser_sync') ogrenci/deneme/sonuc verisi,
    TARAYICININ id'leriyle (bkz. _org_scoped_id'nin tersi). Admin paneli
    acilirken bunu ceker ve - gonderilmemis yerel degisikligi yoksa - yerel
    IndexedDB'yi sunucudakiyle degistirir (5A: "sunucudan geri yukleme").
    Boylece: yeni bir cihaz bos acilmaz, bayat bir tarayici acildigi anda
    eski verisini sunucuya geri yazamaz, sunucu tarafli degisiklikler (sinif
    listesi aktarimi, sinif ogretmeni islemleri) tarayiciya yansir."""
    db = get_db()
    org_id = _current_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    # Panel hizlandirma: tarayici elindeki surumu soyler; veri o surumden beri
    # degismediyse tum veri yeniden gonderilmez. Surum, veri okunmadan ONCE
    # alinir: okuma sirasinda bir yazma olursa tarayici bir sonraki acilista
    # yine tam veri alir (eksik degil, fazla indirme yonunde hata).
    surum = kokpit.veri_surumu(db, org_id)
    if request.args.get("surum") == str(surum):
        return jsonify({"organizationId": org_id, "degismedi": True, "surum": surum})
    offset = (int(org_id) - 1) * ORG_ID_BLOCK_SIZE
    cid = lambda server_id: (int(server_id) - offset) if server_id is not None else None

    students = [{
        "id": cid(r["id"]), "schoolNumber": r["school_number"], "firstName": r["first_name"],
        "lastName": r["last_name"], "className": r["class_name"],
    } for r in db.execute(
        "SELECT id, school_number, first_name, last_name, class_name FROM students "
        "WHERE organization_id=? AND source='browser_sync' ORDER BY id", (org_id,)
    ).fetchall()]

    exams = []
    for r in db.execute(
        "SELECT id, name, date, exam_type, data_json FROM exams WHERE organization_id=? AND source='browser_sync' ORDER BY id",
        (org_id,),
    ).fetchall():
        e = json.loads(r["data_json"]) if r["data_json"] else {}
        e.update({"id": cid(r["id"]), "name": r["name"], "date": r["date"], "examType": r["exam_type"] or e.get("examType")})
        exams.append(e)

    results = []
    for r in db.execute(
        "SELECT id, student_id, exam_id, data_json FROM results WHERE organization_id=? AND source='browser_sync' ORDER BY id",
        (org_id,),
    ).fetchall():
        d = json.loads(r["data_json"]) if r["data_json"] else {}
        d.update({"id": cid(r["id"]), "studentId": cid(r["student_id"]), "examId": cid(r["exam_id"])})
        results.append(d)

    return jsonify({
        "organizationId": org_id,
        "students": students, "exams": exams, "results": results,
        "counts": {"students": len(students), "exams": len(exams), "results": len(results)},
        "generatedAt": datetime.now().isoformat(), "surum": surum,
    })


# ============================================================
# Deneme Yukleme Sihirbazi (yayinevi TXT + kazanim Excel'i) - bkz. deneme_sihirbazi.py
# ============================================================
# Onizleme -> (kullanici satir satir duzeltir) -> Kaydet. Onizleme ve kayit
# AYNI hesaplamayi (build_plan) kullanir; onizlemenin ayristirilmis girdisi
# sunucuda gecici bir JSON'da (uploads/sihirbaz/<token>.json) tutulur.
# Yazilan deneme/sonuc/yeni ogrenciler source='platform_admin' (sunucunun
# sahip oldugu kayitlar): okulun senkronu bunlara asla dokunmaz; admin
# panelinde salt okunur gorunur, sihirbaz sekmesinden silinebilir.
WIZARD_DIR = os.path.join(UPLOADS_DIR, "sihirbaz")


def _wizard_path(token):
    if not re.fullmatch(r"[a-f0-9]{32}", token or ""):
        return None
    return os.path.join(WIZARD_DIR, f"{token}.json")


def _wizard_cleanup():
    try:
        now = time.time()
        for f in glob.glob(os.path.join(WIZARD_DIR, "*.json")):
            if now - os.path.getmtime(f) > 24 * 3600:
                os.remove(f)
    except OSError:
        pass


def _wizard_roster(db, org_id):
    return deneme_sihirbazi.prepare_roster(db.execute(
        "SELECT id, school_number, first_name, last_name, class_name FROM students WHERE organization_id=?", (org_id,)
    ).fetchall())


def _wizard_review(plan, recs):
    """Onizleme icin: kullanicinin bakmasi gereken satirlar (kesin olmayan
    eslesmeler, farkli kademe, eslesmeyen, kopya/cakisma)."""
    by_key = {r["key"]: r for r in recs}
    st_of_line = {}
    for s in plan["students"]:
        for k in s["lines"]:
            st_of_line[k] = s
        for k in s["duplicateLines"]:
            st_of_line.setdefault(k, s)
        for k in s["conflictLines"]:
            st_of_line.setdefault(k, s)
    rows = []
    for key, info in plan["lines"].items():
        r = by_key[key]
        s = st_of_line.get(key)
        reasons = []
        if info["status"] == "eslesmedi":
            reasons.append("eşleşmedi")
        elif info["status"] in ("isim", "numara"):
            reasons.append("sadece isimle" if info["status"] == "isim" else "sadece numarayla")
        if info["best"] and info["best"]["crossGrade"] and info["status"] not in ("elle", "atlandi"):
            reasons.append("farklı kademe dosyasında")
        if s and key in s["duplicateLines"]:
            reasons.append("kopya okutma (atlanacak)")
        if s and key in s["conflictLines"]:
            reasons.append("aynı öğrencide ikinci kağıt (kullanılmayacak)")
        if s and key in s["bookletGuessed"]:
            reasons.append("kitapçık boş - netten seçildi")
        if not reasons or info["status"] in ("elle", "atlandi", "yeni") and not reasons:
            continue
        rows.append({
            "key": key, "file": r["file"], "line": r["line"], "name": r["name"], "num": r["rawNum"],
            "classOnSheet": f"{r['grade'] or '?'}{r['sube']}", "kind": r["kind"], "booklet": r["booklet"],
            "status": info["status"], "reasons": reasons,
            "target": info["target"] if not isinstance(info["target"], str) else "new",
            "targetLabel": s["label"] if s else None, "totalNet": s["totalNet"] if s else None,
            "candidates": info["candidates"],
        })
    return rows


@app.route("/api/admin/wizard/preview", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="exams.create")
def api_admin_wizard_preview():
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    name = (request.form.get("name") or "").strip()
    date = (request.form.get("date") or "").strip()
    if not name or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        return jsonify({"error": "Deneme adı ve tarihi gerekli."}), 400
    txt_files = request.files.getlist("txt")
    key_files = request.files.getlist("keys")
    if not txt_files or not key_files:
        return jsonify({"error": "En az bir optik TXT dosyası ve bir kazanım/cevap anahtarı Excel'i seçin."}), 400

    errors, keys = [], {}
    for f in key_files:
        try:
            k = deneme_sihirbazi.parse_answer_key(f.read(), f.filename or "")
        except ValueError as e:
            errors.append(str(e)); continue
        if not k["grade"]:
            errors.append(f"{f.filename}: hangi sınıf seviyesine ait olduğu anlaşılamadı (başlıkta ya da dosya adında '8.SINIF' gibi bir ifade olmalı).")
            continue
        if k["grade"] in keys:
            errors.append(f"{f.filename}: {k['grade']}. sınıf için ikinci bir anahtar dosyası - biri yeterli.")
            continue
        keys[k["grade"]] = k
    recs, rejected = [], []
    for f in txt_files:
        r, rej = deneme_sihirbazi.parse_txt(f.read(), f.filename or "")
        recs += r
        rejected += rej
    if not recs:
        errors.append("Optik dosyalarında okunabilir satır bulunamadı (desteklenen biçim: 280 karakterlik Mozaik/Datasis çıktısı).")
    if errors and (not keys or not recs):
        return jsonify({"error": "Dosyalar okunamadı.", "details": errors}), 400

    roster = _wizard_roster(db, org_id)
    plan = deneme_sihirbazi.build_plan(recs, keys, roster)
    existing = {r[0] for r in db.execute("SELECT name FROM exams WHERE organization_id=?", (org_id,)).fetchall()}
    grades = []
    for g in sorted(keys, key=int):
        sts = [s for s in plan["students"] if s["grade"] == g]
        exam_name = f"{name} - {g}. Sınıf"
        grades.append({
            "grade": g, "examName": exam_name, "exists": exam_name in existing, "file": keys[g]["file"],
            "questionCounts": {k: v["n"] for k, v in keys[g]["keys"].items()},
            "bOrder": all(v["bpos"] for v in keys[g]["keys"].values()),
            "students": len(sts), "avgNet": round(sum(s["totalNet"] for s in sts) / len(sts), 2) if sts else None,
            "rosterCount": sum(1 for s in roster if s["grade"] == g),
            "unknownSubjects": keys[g]["unknownSubjects"],
        })

    os.makedirs(WIZARD_DIR, exist_ok=True)
    _wizard_cleanup()
    token = secrets.token_hex(16)
    with open(_wizard_path(token), "w", encoding="utf-8") as fh:
        json.dump({"orgId": org_id, "userId": session.get("user_id"), "name": name, "date": date,
                   "recs": recs, "keys": keys}, fh, ensure_ascii=False)
    status_counts = collections.Counter(v["status"] for v in plan["lines"].values())
    return jsonify({
        "token": token, "grades": grades, "errors": errors, "rejected": rejected[:50], "rejectedCount": len(rejected),
        "lineCount": len(recs), "statusCounts": status_counts, "warnings": plan["warnings"],
        "studentCount": len(plan["students"]), "review": _wizard_review(plan, recs),
    })


@app.route("/api/admin/wizard/commit", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="exams.create")
def api_admin_wizard_commit():
    db = get_db()
    org_id = _effective_org_id(db)
    data = request.get_json(silent=True) or {}
    path = _wizard_path(data.get("token"))
    if org_id is None or not path or not os.path.exists(path):
        return jsonify({"error": "Önizleme bulunamadı ya da süresi doldu - dosyaları yeniden yükleyin."}), 400
    with open(path, encoding="utf-8") as fh:
        state = json.load(fh)
    if state["orgId"] != org_id:
        return jsonify({"error": "Bu önizleme başka bir okula ait."}), 403
    assignments = {k: v for k, v in (data.get("assignments") or {}).items() if isinstance(k, str)}
    roster = _wizard_roster(db, org_id)
    valid_ids = {s["id"] for s in roster}
    for k, v in assignments.items():
        if v not in ("skip", "new", "auto", "", None) and not (str(v).isdigit() and int(v) in valid_ids):
            return jsonify({"error": f"Geçersiz öğrenci seçimi: {k}"}), 400
    plan = deneme_sihirbazi.build_plan(state["recs"], state["keys"], roster, assignments)
    grades = sorted({s["grade"] for s in plan["students"]}, key=int)
    names = {g: f"{state['name']} - {g}. Sınıf" for g in grades}
    clash = [n for n in names.values() if db.execute(
        "SELECT 1 FROM exams WHERE organization_id=? AND name=?", (org_id, n)).fetchone()]
    if clash:
        return jsonify({"error": "Bu adla bir deneme zaten var: " + ", ".join(clash) + " - farklı bir ad verin."}), 409

    backup = f"{DB_PATH}.bak-before-sihirbaz-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    try:
        src = sqlite3.connect(DB_PATH); dst = sqlite3.connect(backup); src.backup(dst); dst.close(); src.close()
    except Exception as e:  # yedek alinamazsa yazma yapilmaz
        return jsonify({"error": f"Yazmadan önce yedek alınamadı: {e}"}), 500

    created = {"exams": {}, "results": 0, "newStudents": 0}
    try:
        new_ids = {}
        for ns in plan["newStudents"]:
            sid = _platform_admin_next_id(db, "students", org_id)
            db.execute(
                "INSERT INTO students (id, organization_id, school_number, first_name, last_name, class_name, source) "
                "VALUES (?,?,?,?,?,?,'platform_admin')",
                (sid, org_id, ns["schoolNumber"], ns["firstName"], ns["lastName"], ns["className"]),
            )
            new_ids[ns["key"]] = sid
            created["newStudents"] += 1
        for g in grades:
            eid = _platform_admin_next_id(db, "exams", org_id)
            payload = deneme_sihirbazi.exam_payload(state["name"], state["date"], g, state["keys"][g])
            payload["id"] = eid
            db.execute(
                "INSERT INTO exams (id, organization_id, name, date, exam_type, data_json, source) VALUES (?,?,?,?,?,?,'platform_admin')",
                (eid, org_id, payload["name"], payload["date"], "LGS", json.dumps(payload, ensure_ascii=False)),
            )
            n = 0
            for s in plan["students"]:
                if s["grade"] != g:
                    continue
                stid = s["studentId"] if s["studentId"] else new_ids[s["target"]]
                rid = _platform_admin_next_id(db, "results", org_id)
                rp = {"studentId": stid, "examId": eid, "subjects": s["subjects"], "booklet": s["booklet"], "id": rid}
                db.execute(
                    "INSERT INTO results (id, organization_id, student_id, exam_id, data_json, source) VALUES (?,?,?,?,?,'platform_admin')",
                    (rid, org_id, stid, eid, json.dumps(rp, ensure_ascii=False)),
                )
                n += 1
            created["exams"][g] = {"id": eid, "name": payload["name"], "results": n}
            created["results"] += n
        db.commit()
    except Exception:
        db.rollback()
        raise
    run_v2_migration(db)
    db.commit()
    log_audit(db, "WIZARD_EXAM_IMPORTED", resource_type="organization", resource_id=org_id)
    try:
        os.remove(path)
    except OSError:
        pass
    return jsonify({"ok": True, "created": created, "backup": os.path.basename(backup)})


@app.route("/api/admin/wizard/exams")
@login_required(role=("admin", "super_admin"), permission="exams.create")
def api_admin_wizard_exams():
    """Sihirbazla yuklenmis (silinebilir) denemeler."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    out = []
    for r in db.execute(
        "SELECT e.id, e.name, e.date, e.data_json, (SELECT COUNT(*) FROM results r WHERE r.exam_id=e.id) AS n "
        "FROM exams e WHERE e.organization_id=? AND e.source='platform_admin' ORDER BY e.date DESC, e.id DESC", (org_id,)
    ).fetchall():
        d = json.loads(r["data_json"]) if r["data_json"] else {}
        if "Sihirbaz" not in (d.get("description") or ""):
            continue
        out.append({"id": r["id"], "name": r["name"], "date": r["date"], "results": r["n"]})
    return jsonify({"exams": out})


@app.route("/api/admin/sync-delta", methods=["POST"])
@login_required(role="admin")
def api_admin_sync_delta():
    """5B: admin tarayicisindaki DEGISIKLIKLERI (tam veri degil) uygular.
    ops: [{table: students|exams|results, op: put|delete, id: <tarayici id>,
    obj: {...}, isNew: bool, mass: bool}]. Bos/bayat bir cihazin gonderecek
    islemi olmadigi icin hicbir seyi silemez - silme yalnizca kullanici bir
    kaydi gercekten sildiginde gelir. Yalnizca source='browser_sync'
    satirlara dokunur (platform_admin / omr_scan etkilenmez).
    isNew + sunucuda ayni id dolu (iki cihaz ayni anda yeni kayit actiysa) ->
    sunucu yeni id verir, idMap ile doner; tarayici yerel kaydi yeniden numaralar."""
    payload = request.get_json(silent=True) or {}
    ops = [o for o in (payload.get("ops") or []) if isinstance(o, dict)]
    db = get_db()
    org_id = _current_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    tables = ("students", "exams", "results")
    ops = [o for o in ops if o.get("table") in tables and o.get("op") in ("put", "delete") and o.get("id")]
    # Her senkron sonrasi run_v2_migration yazma kilidini birkac saniye tutar;
    # es zamanli ikinci bir senkron varsayilan 5 sn'de "database is locked"
    # verip duseceğine onu bekler.
    db.execute("PRAGMA busy_timeout=20000")
    offset = (int(org_id) - 1) * ORG_ID_BLOCK_SIZE

    def sid(cid):
        return _org_scoped_id(org_id, int(cid))

    # Toplu silme kilidi: tek gonderimde bir tablonun yarisindan fazlasini
    # silmek ancak kullanicinin onayladigi bir islemden (Tumunu Sil) gelirse.
    for t in tables:
        dels = [o for o in ops if o["table"] == t and o["op"] == "delete"]
        if not dels:
            continue
        current = db.execute(
            f"SELECT COUNT(*) FROM {t} WHERE organization_id=? AND source='browser_sync'", (org_id,)
        ).fetchone()[0]
        if current >= 10 and len(dels) > current * 0.5 and not all(o.get("mass") for o in dels):
            return jsonify({
                "error": f"Güvenlik: bu gönderim {t} tablosundaki {current} kaydın {len(dels)} tanesini siliyor. "
                         f"Toplu silme yalnızca 'Tümünü Sil' gibi onaylı bir işlemle yapılabilir.",
                "requiresConfirm": True,
            }), 409

    tomb_ids = {r[0] for r in db.execute(
        "SELECT student_id FROM student_tombstones WHERE organization_id=?", (org_id,)).fetchall()}
    reserve = _org_scoped_id(org_id, PLATFORM_ADMIN_ID_RESERVE_START)  # tarayici id'leri bunun altinda kalir

    def next_client_id(t):
        # Okulun kendi (browser_sync) satirlarindaki en buyuk id + 1; bos oldugu
        # dogrulanir ve platform rezervinin altinda kalir.
        row = db.execute(f"SELECT MAX(id) FROM {t} WHERE organization_id=? AND source='browser_sync'", (org_id,)).fetchone()
        cand = ((row[0] or offset) - offset) + 1
        while db.execute(f"SELECT 1 FROM {t} WHERE id=?", (sid(cand),)).fetchone():
            cand += 1
        if sid(cand) >= reserve:
            raise ValueError(f"{t} icin tarayici id araligi doldu (org {org_id})")
        return cand

    id_map = {t: {} for t in tables}
    skipped = []
    applied = 0

    def put_students(o):
        nonlocal applied
        cid = int(o["id"])
        obj = o.get("obj") or {}
        if sid(cid) in tomb_ids:
            skipped.append({"table": "students", "id": cid, "reason": "sınıf öğretmeni tarafından silinmiş"})
            return
        existing = db.execute("SELECT source FROM students WHERE id=?", (sid(cid),)).fetchone()
        if existing and (o.get("isNew") or existing["source"] != "browser_sync"):
            new = next_client_id("students")
            id_map["students"][str(cid)] = new
            cid = new
        db.execute(
            "INSERT INTO students (id, organization_id, school_number, first_name, last_name, class_name, source) "
            "VALUES (?,?,?,?,?,?,'browser_sync') ON CONFLICT(id) DO UPDATE SET school_number=excluded.school_number, "
            "first_name=excluded.first_name, last_name=excluded.last_name, class_name=excluded.class_name",
            (sid(cid), org_id, obj.get("schoolNumber"), obj.get("firstName"), obj.get("lastName"), obj.get("className")),
        )
        applied += 1

    def put_exams(o):
        nonlocal applied
        cid = int(o["id"])
        obj = dict(o.get("obj") or {})
        existing = db.execute("SELECT source FROM exams WHERE id=?", (sid(cid),)).fetchone()
        if existing and (o.get("isNew") or existing["source"] != "browser_sync"):
            new = next_client_id("exams")
            id_map["exams"][str(cid)] = new
            cid = new
        obj["id"] = cid
        db.execute(
            "INSERT INTO exams (id, organization_id, name, date, exam_type, data_json, source) "
            "VALUES (?,?,?,?,?,?,'browser_sync') ON CONFLICT(id) DO UPDATE SET name=excluded.name, date=excluded.date, "
            "exam_type=excluded.exam_type, data_json=excluded.data_json",
            (sid(cid), org_id, obj.get("name"), obj.get("date"), obj.get("examType"), json.dumps(obj)),
        )
        applied += 1

    def put_results(o):
        nonlocal applied
        cid = int(o["id"])
        obj = dict(o.get("obj") or {})
        st = id_map["students"].get(str(obj.get("studentId")), obj.get("studentId"))
        ex = id_map["exams"].get(str(obj.get("examId")), obj.get("examId"))
        if st is None or ex is None:
            skipped.append({"table": "results", "id": cid, "reason": "öğrenci/deneme yok"})
            return
        if sid(st) in tomb_ids:
            skipped.append({"table": "results", "id": cid, "reason": "öğrenci silinmiş"})
            return
        existing = db.execute("SELECT source FROM results WHERE id=?", (sid(cid),)).fetchone()
        if existing and (o.get("isNew") or existing["source"] != "browser_sync"):
            new = next_client_id("results")
            id_map["results"][str(cid)] = new
            cid = new
        obj.update({"id": cid, "studentId": st, "examId": ex})
        db.execute(
            "INSERT INTO results (id, organization_id, student_id, exam_id, data_json, source) "
            "VALUES (?,?,?,?,?,'browser_sync') ON CONFLICT(id) DO UPDATE SET student_id=excluded.student_id, "
            "exam_id=excluded.exam_id, data_json=excluded.data_json",
            (sid(cid), org_id, sid(st), sid(ex), json.dumps(obj)),
        )
        applied += 1

    def delete(o):
        nonlocal applied
        t, cid = o["table"], int(o["id"])
        cur = db.execute(f"DELETE FROM {t} WHERE id=? AND organization_id=? AND source='browser_sync'", (sid(cid), org_id))
        if cur.rowcount and t == "students":
            # Ogrenci silindiyse sonuclari da (platform kaynakli olanlar dahil) silinir -
            # ogrencisi olmayan sonuc hem anlamsiz hem de turetilmis tablolari bozar.
            db.execute("DELETE FROM results WHERE student_id=? AND organization_id=?", (sid(cid), org_id))
        elif cur.rowcount and t == "exams":
            db.execute("DELETE FROM results WHERE exam_id=? AND organization_id=? AND source='browser_sync'", (sid(cid), org_id))
        applied += cur.rowcount

    # Sira: once ogrenci/deneme eklemeleri (sonuclarin baglanacagi id'ler
    # netlesir), sonra sonuclar, en son silmeler (sonuc -> deneme -> ogrenci).
    puts = {"students": put_students, "exams": put_exams, "results": put_results}
    try:
        for t in tables:
            for o in ops:
                if o["table"] == t and o["op"] == "put":
                    puts[t](o)
        for t in ("results", "exams", "students"):
            for o in ops:
                if o["table"] == t and o["op"] == "delete":
                    delete(o)
        db.commit()
    except Exception:
        db.rollback()
        raise
    if applied:
        # 2026-11-10: run_v2_migration KALDIRILDI - turetilmis tablolari (exam_results,
        # student_question_results, performance_insights...) hicbir ekran okumuyor;
        # her fark senkronunda tum okullari yeniden kurmak VM'de ~30-40 s yazma
        # kilidi tutup ayni anda giris/kayit yapanlari "database is locked" ile
        # dusuruyordu. Tam senkron (/api/admin/sync) hala yeniden kurar.
        now = datetime.now().isoformat()
        # 'Son senkron' gostergesi (bkz. admin ozeti lastSync) fark senkronunu da gorsun
        db.execute(
            "INSERT INTO imports (organization_id, uploaded_by, file_type, status, total_records, "
            "success_records, failed_records, created_at, completed_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (org_id, session.get("user_id"), "admin_sync", "completed", applied, applied, len(skipped), now, now),
        )
        db.commit()
    log_audit(db, "DATA_DELTA_SYNCED", resource_type="admin_sync")
    return jsonify({"ok": True, "applied": applied, "idMap": id_map, "skipped": skipped})


@app.route("/api/admin/sync", methods=["POST"])
@login_required(role="admin")
def api_admin_sync():
    payload = request.get_json(silent=True) or {}
    students = payload.get("students") or []
    exams = payload.get("exams") or []
    results = payload.get("results") or []
    force = bool(payload.get("force"))

    db = get_db()
    org_id = _current_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    # GUVENLIK KILIDI: bu uc nokta gonderilen veriyle BU OKULUN sunucudaki
    # verisinin (students/exams/results) yerini alir - bu, hicbir yerel
    # verisi olmayan (or: ilk kez acilan bir telefon/tarayici) bir cihazdan
    # yanlislikla gelen BOS bir senkronun, gercek veriyle dolu sunucuyu
    # sessizce sifirlamasina yol acabilir (2026-09-04'te tam olarak bu
    # yasandi - bir telefonda ilk kez acilan bos admin paneli otomatik
    # senkronla tum ogrenci/deneme/sonuc verisini sildi). Gelen veri, var
    # olan veriye kiyasla anlamli sekilde daha azsa (ve var olan veri bossa
    # degil) islemi reddet; admin bilerek/istemli bosaltmak isterse client
    # "force" gonderebilir. Sayimlar SADECE bu okula ait - baska bir okulun
    # veri hacmi bu okulun senkronunu asla etkilemez.
    if not force:
        # Sadece bu senkronun DEGISTIRECEGI satirlar (source='browser_sync')
        # sayilir - platform sahibinin ekledigi (platform_admin) ya da kamera
        # OMR (omr_scan) satirlari senkrondan etkilenmez; onlari da saymak,
        # platform verisi olan bir okulun KENDI admininin her gonderimini
        # (tek bir ogrenci eklese bile) reddettiriyordu.
        current_counts = {
            "students": db.execute(
                "SELECT COUNT(*) FROM students WHERE organization_id=? AND source='browser_sync'", (org_id,)).fetchone()[0],
            "exams": db.execute(
                "SELECT COUNT(*) FROM exams WHERE organization_id=? AND source='browser_sync'", (org_id,)).fetchone()[0],
            "results": db.execute(
                "SELECT COUNT(*) FROM results WHERE organization_id=? AND source='browser_sync'", (org_id,)).fetchone()[0],
        }
        incoming_counts = {"students": len(students), "exams": len(exams), "results": len(results)}
        for key, current in current_counts.items():
            incoming = incoming_counts[key]
            if current >= 3 and incoming < current * 0.5:
                return jsonify({
                    "error": (
                        f"Güvenlik: gönderilen veri sunucudakinden çok daha az "
                        f"({key}: sunucuda {current}, gönderilen {incoming}). Bu genelde "
                        f"boş/yeni bir cihazdan yanlışlıkla gönderim anlamına gelir ve "
                        f"gerçek veriyi silebilir. Gerçekten bu veriyle değiştirmek "
                        f"istediğinizden eminseniz tekrar deneyip onaylayın."
                    ),
                    "requiresForce": True,
                    "currentCounts": current_counts,
                    "incomingCounts": incoming_counts,
                }), 409

    # students/exams/results.id istemcinin (tarayici IndexedDB) kendi
    # sayacindan gelir - farkli okullarin ayni id'yi kullanmasi olasi/
    # kacinilmaz. Sunucuda gercekten benzersiz olsun diye her okula ayrilmis
    # id blogu icine tasiriz (bkz. _org_scoped_id) - 1. okul icin bu bir
    # NO-OP'tur (offset 0), yani mevcut gercek veri hicbir sekilde degismez.
    def sid(client_id):
        return _org_scoped_id(org_id, client_id)

    # Sinif ogretmeninin sildigi ogrenciler (student_tombstones) tekrar
    # eklenmez - ogrencileri ve sonuclarini gelen veriden ayikla.
    tomb_ids = {r[0] for r in db.execute(
        "SELECT student_id FROM student_tombstones WHERE organization_id=?", (org_id,)).fetchall()}
    if tomb_ids:
        students = [s for s in students if sid(s.get("id")) not in tomb_ids]
        results = [r for r in results if sid(r.get("studentId")) not in tomb_ids]

    # parent_students.student_id -> students(id) ON DELETE CASCADE tanimli;
    # asagidaki DELETE FROM students bu yuzden BU OKULUN veli-ogrenci
    # baglantilarini da siler. Ayni id'yle geri gelen ogrenciler icin bu
    # baglantilari geri kurabilmek icin once yedekliyoruz (bkz. asagidaki
    # geri yukleme) - sadece bu okulun ogrencilerine ait baglantilar.
    existing_parent_links = db.execute(
        "SELECT ps.parent_user_id, ps.student_id FROM parent_students ps "
        "JOIN students s ON s.id = ps.student_id WHERE s.organization_id = ?",
        (org_id,),
    ).fetchall()

    # SADECE bu okulun kendi tarayicisindan gelen ('browser_sync') satirlar
    # silinir - platform sahibinin dogrudan ekledigi ('platform_admin')
    # kayitlar (bkz. _platform_admin_next_id) bu okulun kendi senkronundan
    # HICBIR ZAMAN etkilenmez.
    db.execute("DELETE FROM students WHERE organization_id=? AND source='browser_sync'", (org_id,))
    db.execute("DELETE FROM exams WHERE organization_id=? AND source='browser_sync'", (org_id,))
    db.execute("DELETE FROM results WHERE organization_id=? AND source='browser_sync'", (org_id,))

    # Kritik (500 ogrenci + 10 admin olcek analizi): tek tek db.execute()
    # yerine executemany() - satir basina Python<->SQLite gidis-gelisini
    # ortadan kaldirir, bu YAZMA transaction'ini (WAL altinda bile diger
    # YAZICILARI busy_timeout suresince bekletebilen) mumkun oldugunca
    # kisaltir.
    if students:
        db.executemany(
            "INSERT INTO students (id, organization_id, school_number, first_name, last_name, class_name, source) "
            "VALUES (?,?,?,?,?,?,'browser_sync')",
            [(sid(s.get("id")), org_id, s.get("schoolNumber"), s.get("firstName"), s.get("lastName"),
              s.get("className")) for s in students],
        )
    if exams:
        db.executemany(
            "INSERT INTO exams (id, organization_id, name, date, exam_type, data_json, source) "
            "VALUES (?,?,?,?,?,?,'browser_sync')",
            [(sid(e.get("id")), org_id, e.get("name"), e.get("date"), e.get("examType"), json.dumps(e))
             for e in exams],
        )
    if results:
        db.executemany(
            "INSERT INTO results (id, organization_id, student_id, exam_id, data_json, source) "
            "VALUES (?,?,?,?,?,'browser_sync')",
            [(sid(r.get("id")), org_id, sid(r.get("studentId")), sid(r.get("examId")), json.dumps(r))
             for r in results],
        )

    new_student_ids = {sid(s.get("id")) for s in students}
    for link in existing_parent_links:
        if link["student_id"] in new_student_ids:
            db.execute(
                "INSERT OR IGNORE INTO parent_students (parent_user_id, student_id) VALUES (?,?)",
                (link["parent_user_id"], link["student_id"]),
            )
    db.commit()

    # v2: normalize edilmiş tabloları (sınıflar, kayıtlar, sınav sonuçları,
    # Başarı Pusulası içgörüleri) yeni veriyle eşitle.
    run_v2_migration(db)
    db.execute(
        "INSERT INTO imports (organization_id, uploaded_by, file_type, status, total_records, "
        "success_records, failed_records, created_at, completed_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (org_id, session.get("user_id"), "admin_sync", "completed",
         len(students) + len(exams) + len(results), len(students) + len(exams) + len(results), 0,
         datetime.now().isoformat(), datetime.now().isoformat()),
    )
    db.commit()
    log_audit(db, "DATA_SYNCED", resource_type="admin_sync")

    return jsonify({
        "ok": True,
        "counts": {"students": len(students), "exams": len(exams), "results": len(results)},
    })


# ============================================================
# API: Platform sahibinin bir okula DOGRUDAN veri girisi
# ============================================================
# Bu uc noktalar, platform sahibinin (legacy role='admin'/'super_admin')
# "Okula Gir" ile baktigi HERHANGI BIR okula ogrenci/deneme/sonuc
# eklemesini saglar - okulun kendi admininin tarayicisindan BAGIMSIZ olarak.
# Yazilan satirlar source='platform_admin' ile damgalanir ve
# _platform_admin_next_id ile rezerve bir id araligindan numaralanir, boylece
# o okulun kendi /api/admin/sync'i (SADECE source='browser_sync' satirlarini
# siler) bu kayitlari ASLA silmez/ezmez. Ayni uclar, platform sahibi
# OLMAYAN normal bir okul admininin KENDI okuluna veri girmesi icin de
# calisir (org_id = _effective_org_id(db) kendi sabit organization_id'sine
# duser) - IDOR korumasi tamamen _effective_org_id'ye devredilmistir.

@app.route("/api/teacher/students", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="students.create")
def api_platform_add_student():
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    data = request.get_json(silent=True) or {}
    first_name = (data.get("firstName") or "").strip()
    last_name = (data.get("lastName") or "").strip()
    school_number = (data.get("schoolNumber") or "").strip() or None
    class_name = (data.get("className") or "").strip() or None
    if not first_name or not last_name:
        return jsonify({"error": "Ad ve soyad gerekli."}), 400

    new_id = _platform_admin_next_id(db, "students", org_id)
    db.execute(
        "INSERT INTO students (id, organization_id, school_number, first_name, last_name, class_name, source) "
        "VALUES (?,?,?,?,?,?,'platform_admin')",
        (new_id, org_id, school_number, first_name, last_name, class_name),
    )
    db.commit()
    log_audit(db, "STUDENT_CREATED_BY_PLATFORM", resource_type="student", resource_id=new_id)
    return jsonify({"ok": True, "id": new_id})


def _get_owned_platform_admin_row(db, table, row_id, org_id):
    """Duzenleme/silme icin sahiplik + kaynak kontrolu - SADECE bu okulun
    kendi tarayicisindan gelen ('browser_sync') degil, platform admin
    tarafindan eklenen ('platform_admin') satirlar bu uctan degistirilebilir.
    Aksi halde okulun kendi senkronu (api_admin_sync, sadece browser_sync
    satirlarini siler/yeniden yazar) bir sonraki push'ta bu degisikligi
    sessizce ezer - kullaniciya kalici gorunen ama aslinda kalici olmayan
    bir duzenleme yaptirmamak icin bu kisitlama bilincli."""
    return db.execute(
        f"SELECT id FROM {table} WHERE id=? AND organization_id=? AND source='platform_admin'",
        (row_id, org_id),
    ).fetchone()


@app.route("/api/teacher/students/<int:student_id>", methods=["PUT"])
@login_required(role=("admin", "super_admin"), permission="students.create")
def api_platform_update_student(student_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    if not _get_owned_platform_admin_row(db, "students", student_id, org_id):
        return jsonify({"error": "Öğrenci bulunamadı ya da bu ekrandan düzenlenemez "
                                  "(okulun kendi eklediği bir kayıt olabilir)."}), 404

    data = request.get_json(silent=True) or {}
    first_name = (data.get("firstName") or "").strip()
    last_name = (data.get("lastName") or "").strip()
    school_number = (data.get("schoolNumber") or "").strip() or None
    class_name = (data.get("className") or "").strip() or None
    if not first_name or not last_name:
        return jsonify({"error": "Ad ve soyad gerekli."}), 400

    db.execute(
        "UPDATE students SET first_name=?, last_name=?, school_number=?, class_name=? "
        "WHERE id=? AND organization_id=?",
        (first_name, last_name, school_number, class_name, student_id, org_id),
    )
    db.commit()
    log_audit(db, "STUDENT_UPDATED_BY_PLATFORM", resource_type="student", resource_id=student_id)
    return jsonify({"ok": True})


@app.route("/api/teacher/students/<int:student_id>", methods=["DELETE"])
@login_required(role=("admin", "super_admin"), permission="students.create")
def api_platform_delete_student(student_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    if not _get_owned_platform_admin_row(db, "students", student_id, org_id):
        return jsonify({"error": "Öğrenci bulunamadı ya da bu ekrandan silinemez "
                                  "(okulun kendi eklediği bir kayıt olabilir)."}), 404

    # results.student_id icin FK/CASCADE tanimli degil (bkz. proje notu) -
    # sessizce yetim kalmasin diye elle temizleniyor. parent_students zaten
    # ON DELETE CASCADE.
    db.execute("DELETE FROM results WHERE student_id=?", (student_id,))
    db.execute("DELETE FROM students WHERE id=? AND organization_id=?", (student_id, org_id))
    db.commit()
    log_audit(db, "STUDENT_DELETED_BY_PLATFORM", resource_type="student", resource_id=student_id)
    return jsonify({"ok": True})


# ============================================================
# e-Okul "Sınıf Listesi" PDF'inden toplu öğrenci içe aktarma
# ============================================================
# MEB e-Okul'un okul/kademe bazında ürettiği resmi sınıf listesi PDF'i
# (S.No/Öğrenci No/Adı/Soyadı/Cinsiyeti sütunlu, her şube ayrı bir
# başlıkla) - bir okulun TÜM sınıf ve öğrencilerini tek PDF yüklemeyle
# eklemek/güncellemek için. İki adımlı: (1) parse-roster-pdf sadece
# ayrıştırır, HİÇBİR ŞEY YAZMAZ (admin önizlemeyi görüp onaylar - AI
# taksonomi önerileri gibi "asla sessizce yazma" ilkesiyle tutarlı);
# (2) import-roster onaylanan listeyi gerçekten yazar.

def _tr_lower(s):
    """Python'un str.lower()'ı Türkçe İ/I harflerini yanlış çevirir (İ->'i̇',
    I->'i') - eşleştirme için tr-TR doğru küçük harfe çevirme."""
    return s.replace("İ", "i").replace("I", "ı").lower()


def _normalize_tr_text(text):
    """js/db.js normalizeTrText'in Python karşılığı - aynı öğrenciyi farklı
    yazımlarla (büyük/küçük harf, noktalama) eşleştirebilmek için."""
    if not text:
        return ""
    s = _tr_lower(str(text))
    s = re.sub(r"[.,/#!$%^&*;:{}=\-_`~()?\"']", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _normalize_school_no_py(num):
    """js/db.js normalizeSchoolNo'nun Python karşılığı - baştaki sıfırları
    ve ondalık kalıntısını temizler (ör. '00557' ve '557' aynı öğrenci)."""
    if not num:
        return ""
    s = str(num).strip()
    if s.endswith(".0"):
        s = s[:-2]
    if s.isdigit():
        return str(int(s))
    return s


_ROSTER_HEADER_RE = re.compile(
    r"(\d{1,2})\.\s*Sınıf(?:-[^/]+)?\s*/\s*([A-ZÇĞİÖŞÜ])\s*Şubesi\s*Sınıf\s*Listesi",
    re.IGNORECASE,
)
_ROSTER_COL_LABELS = {"S.No": "sno", "Öğrenci No": "no", "Adı": "ad", "Soyadı": "soyad", "Cinsiyeti": "cinsiyet"}
_ROSTER_COL_TOLERANCE_PT = 8.0
_ROSTER_SUBE_SIRASI = "ABCDEFGHIJKLMNOPRSTUVYZ"


def _roster_next_sube(sube):
    """Başlıksız şube sayfası için sıradaki harf ÖNERİSİ (admin önizlemede
    onaylar/düzeltir). Bilinmeyen ya da son harften sonra boş döner."""
    if sube == "Ç":
        return "D"
    i = _ROSTER_SUBE_SIRASI.find(sube) if sube else -1
    return _ROSTER_SUBE_SIRASI[i + 1:i + 2] if i >= 0 else ""


def _parse_student_roster_pdf(pdf_bytes):
    """e-Okul sınıf listesi PDF'ini ayrıştırır. Sütun x-konumları HER
    SAYFANIN KENDİ başlık satırından okunur (sabit kodlanmaz) - farklı okul/
    kenar boşluğu varyasyonlarına dayanıklı olsun diye. Satırlar y0'a göre
    kümelenir (S.No hücresi diğer 4 sütuna göre ~1-2pt kaymış olabiliyor,
    bu yüzden tolerans payı kullanılır). Bir satır kümesinde no/ad/soyad/
    cinsiyet alanlarının HEPSİ net bir sütuna oturmuyorsa (ör. alt bilgi
    satırı "Kız Öğrenci Sayısı: ...") o küme sessizce atlanır - ayrı bir
    "alt bilgiyi tanı" kuralına gerek kalmadan doğal bir güvenlik filtresi.

    Liste Excel'den PDF'e çevrilmişse "Cinsiyeti" başlığı sayfaya sığmayıp
    kesilebilir, şube/sütun başlıkları da yalnızca ilk sayfada kalabilir.
    Başlıksız sayfa önceki sayfanın sütunlarıyla okunur: S.No 1'den
    başlıyorsa YENİ şubedir (harf tahmini, subeGuessed=True), kaldığı yerden
    sürüyorsa önceki şubenin devamıdır."""
    doc = pdf_question_extractor.fitz.open(stream=pdf_bytes, filetype="pdf")
    classes = []
    school_name_guess = None
    last_col_x = None   # başlıksız sayfalar için son görülen sütun konumları
    last_class = None

    for pno in range(doc.page_count):
        page = doc[pno]
        raw_lines = []
        for block in page.get_text("dict").get("blocks", []):
            for line in block.get("lines", []):
                text = "".join(s.get("text", "") for s in line.get("spans", [])).replace(" ", " ").strip()
                if not text:
                    continue
                bbox = line["bbox"]
                raw_lines.append((bbox[1], bbox[0], text))  # y0, x0, text

        header_match = None
        col_x = {}
        col_header_y0 = None  # sütun başlık satırının (S.No/Öğrenci No/...) y0'ı - başlık kendisi veri satırı sayılmasın diye
        for y0, x0, text in raw_lines:
            if header_match is None:
                m = _ROSTER_HEADER_RE.search(text)
                if m:
                    header_match = m
            key = _ROSTER_COL_LABELS.get(text.strip())
            if not key and len(text) >= 3 and "Cinsiyeti".startswith(text):
                key = "cinsiyet"  # sayfa kenarında kesilmiş başlık
            if key:
                col_x[key] = x0
                col_header_y0 = y0 if col_header_y0 is None else max(col_header_y0, y0)
        headerless = not header_match and not col_x and last_col_x is not None
        if headerless:
            col_x, col_header_y0 = last_col_x, -10.0
        elif not header_match or len(col_x) < 5:
            # bu sayfa tanınan bir sınıf listesi sayfası değil; ardından gelen
            # başlıksız sayfalar da önceki şubeye bağlanamaz
            if header_match or len(col_x) > 1:
                last_col_x = last_class = None
            continue

        if school_name_guess is None:
            for _y0, _x0, text in raw_lines:
                if "Müdürlüğü" in text:
                    school_name_guess = text
                    break

        data_lines = [(y0, x0, text) for y0, x0, text in raw_lines if y0 > col_header_y0 + 3]
        data_lines.sort()

        rows = []  # her biri {"y0": ref_y0, "no":.., "ad":.., "soyad":.., "cinsiyet":..}
        for y0, x0, text in data_lines:
            best_key, best_dist = None, _ROSTER_COL_TOLERANCE_PT
            for key, kx in col_x.items():
                dist = abs(kx - x0)
                if dist < best_dist:
                    best_key, best_dist = key, dist
            if not best_key:
                continue
            row = next((r for r in rows if abs(r["_y0"] - y0) <= 3.0), None)
            if not row:
                row = {"_y0": y0}
                rows.append(row)
            row[best_key] = text.strip()

        students = []
        for row in rows:
            if not all(k in row for k in ("no", "ad", "soyad", "cinsiyet")):
                continue  # eksik alanlı küme (ör. alt bilgi satırı) - atla
            if headerless and (not row["no"].isdigit() or row["cinsiyet"] not in ("Kız", "Erkek")):
                continue  # başlıkla doğrulanmamış sayfada daha sıkı filtre
            students.append({
                "schoolNumber": row["no"],
                "firstName": row["ad"],
                "lastName": row["soyad"],
                "gender": row["cinsiyet"],
            })
        if not students:
            continue

        # S.No değerleri (başlığına göre ortalı, o yüzden sütun toleransıyla
        # değil "Öğrenci No sütununun solunda" diye aranır)
        snos = [int(t) for _y, x, t in data_lines if x < col_x["no"] - 15 and t.isdigit()]
        max_sno = max(snos, default=0)

        if headerless:
            first_sno = min(snos, default=1)
            if first_sno > 1 and last_class:
                last_class["students"].extend(students)
                last_class["expectedCount"] = max(last_class["expectedCount"], max_sno)
                continue
            if not last_class:
                continue
            grade = last_class["grade"]
            sube = _roster_next_sube(last_class["sube"])
            last_class = {
                "grade": grade, "sube": sube, "className": f"{grade}/{sube}",
                "label": f"PDF sayfa {pno + 1}", "students": students,
                "subeGuessed": True, "page": pno + 1, "expectedCount": max_sno,
            }
            classes.append(last_class)
            continue

        grade = int(header_match.group(1))
        sube = header_match.group(2).upper()
        last_col_x = col_x

        # Kalabalık bir şube (ör. 57 öğrenci) e-Okul dışa aktarımında BİRDEN
        # FAZLA sayfaya (her sayfa kendi başlığını tekrarlayarak) yayılabilir
        # - aynı (grade, sube) ile daha önce görülmüş bir sınıf varsa yeni
        # sayfa AYRI bir sınıf değil, o sınıfın DEVAMI sayılıp birleştirilir.
        existing_class = next((c for c in classes if c["grade"] == grade and c["sube"] == sube
                               and not c["subeGuessed"]), None)
        if existing_class:
            existing_class["students"].extend(students)
            existing_class["expectedCount"] = max(existing_class["expectedCount"], max_sno)
            last_class = existing_class
        else:
            last_class = {
                "grade": grade, "sube": sube, "className": f"{grade}/{sube}",
                "label": header_match.group(0), "students": students,
                "subeGuessed": False, "page": pno + 1, "expectedCount": max_sno,
            }
            classes.append(last_class)

    doc.close()
    return {"schoolNameGuess": school_name_guess, "classes": classes}


@app.route("/api/admin/students/parse-roster-pdf", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="students.create")
def api_parse_roster_pdf():
    file = request.files.get("file")
    if not file or not (file.filename or "").lower().endswith(".pdf"):
        return jsonify({"error": "Geçerli bir PDF dosyası seçin."}), 400
    try:
        result = _parse_student_roster_pdf(file.read())
    except Exception as exc:
        return jsonify({"error": f"PDF ayrıştırılamadı: {exc}"}), 400
    if not result["classes"]:
        return jsonify({"error": "Bu PDF'te tanınan bir sınıf listesi bulunamadı (beklenen format: e-Okul 'Sınıf Listesi')."}), 400
    total_students = sum(len(c["students"]) for c in result["classes"])
    return jsonify({
        "schoolNameGuess": result["schoolNameGuess"],
        "classes": result["classes"],
        "totalClasses": len(result["classes"]),
        "totalStudents": total_students,
    })


@app.route("/api/admin/students/import-roster", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="students.create")
def api_import_roster():
    """parse-roster-pdf'in döndürdüğü (admin panelinde önizlenip onaylanan)
    öğrenci listesini gerçekten yazar. Eşleştirme js/db.js
    findOrMatchStudent ile AYNI iki aşamalı mantığı izler (okul no, sonra
    ad-soyad) - farkı: burada eşleşen bir kayıt bulunduğunda sınıf VE isim
    HER ZAMAN PDF'teki (resmi e-Okul) değerine güncellenir, sadece boşsa
    doldurulmaz - admin panelinde bu davranış açıkça onaylanmadan
    çağrılmaz."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    data = request.get_json(silent=True) or {}
    incoming = data.get("students")
    if not isinstance(incoming, list) or not incoming:
        return jsonify({"error": "students (liste) gerekli."}), 400

    existing = db.execute(
        "SELECT id, school_number, first_name, last_name, class_name FROM students WHERE organization_id=?",
        (org_id,),
    ).fetchall()
    by_school_no = {}
    by_name = {}
    for r in existing:
        no_key = _normalize_school_no_py(r["school_number"])
        if no_key:
            by_school_no[no_key] = r
        name_key = _normalize_tr_text(f"{r['first_name']} {r['last_name']}")
        if name_key:
            by_name[name_key] = r

    next_id = _platform_admin_next_id(db, "students", org_id)
    created, updated, unchanged = 0, 0, 0
    now = datetime.now().isoformat()

    for s in incoming:
        first_name = (s.get("firstName") or "").strip()
        last_name = (s.get("lastName") or "").strip()
        school_number = (s.get("schoolNumber") or "").strip()
        class_name = (s.get("className") or "").strip()
        if not first_name or not last_name:
            continue

        no_key = _normalize_school_no_py(school_number)
        name_key = _normalize_tr_text(f"{first_name} {last_name}")
        match = by_school_no.get(no_key) if no_key else None
        # Ada göre eşleştirme SADECE gelen satırda güvenilir bir okul no'su
        # YOKSA denenir (js/db.js findOrMatchStudent'taki isAutoSNum kontrolüyle
        # aynı ilke) - aksi halde aynı okulda aynı ada sahip İKİ FARKLI gerçek
        # öğrenci (büyük bir okulda kaçınılmaz) yanlışlıkla TEK KAYITTA
        # birleştirilir. e-Okul listesinde her satırın gerçek bir okul no'su
        # olduğu için bu yol pratikte hemen hiç tetiklenmez - sadece savunma.
        if not match and not no_key:
            match = by_name.get(name_key)

        if match:
            fields, params = [], []
            if class_name and match["class_name"] != class_name:
                fields.append("class_name=?"); params.append(class_name)
            if match["first_name"] != first_name or match["last_name"] != last_name:
                fields.append("first_name=?"); params.append(first_name)
                fields.append("last_name=?"); params.append(last_name)
            if school_number and _normalize_school_no_py(match["school_number"]) != no_key:
                fields.append("school_number=?"); params.append(school_number)
            if fields:
                params.append(match["id"])
                db.execute(f"UPDATE students SET {', '.join(fields)} WHERE id=?", params)
                updated += 1
            else:
                unchanged += 1
            continue

        db.execute(
            "INSERT INTO students (id, organization_id, school_number, first_name, last_name, class_name, source) "
            "VALUES (?,?,?,?,?,?,'platform_admin')",
            (next_id, org_id, school_number or None, first_name, last_name, class_name or None),
        )
        # yeni eklenen ogrenci de sonraki eslesmeler icin (ayni PDF icinde
        # tekrar gecmez ama tutarlilik icin) arama tablolarina eklenir
        new_row = {"id": next_id, "school_number": school_number, "first_name": first_name,
                   "last_name": last_name, "class_name": class_name}
        if no_key:
            by_school_no[no_key] = new_row
        if name_key:
            by_name[name_key] = new_row
        next_id += 1
        created += 1

    db.commit()
    log_audit(db, "STUDENT_ROSTER_IMPORTED", resource_type="organization", resource_id=org_id)
    return jsonify({"ok": True, "created": created, "updated": updated, "unchanged": unchanged})


# Okul bazinda yedek - platform sahibi "Okula Gir" ile Sinif Listesi PDF
# yuklemeden once indirir (okulun kendi admini ise tarayicidaki IndexedDB'yi
# ExportModule.exportAllData() ile yedekler, bkz. js/rosterImport.js).
# users tablosu (sifre hash'leri) bilerek DAHIL EDILMEZ.
_ORG_BACKUP_TABLES = (
    "students", "exams", "results",
    "omr_exam_definitions", "omr_exam_applications", "omr_papers", "omr_scans",
)


@app.route("/api/admin/school-backup")
@login_required(role=("admin", "super_admin"), permission="students.create")
def api_school_backup():
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    org = db.execute("SELECT name FROM organizations WHERE id=?", (org_id,)).fetchone()
    payload = {
        "organizationId": org_id,
        "organizationName": org["name"] if org else None,
        "exportedAt": datetime.now().isoformat(),
        "tables": {},
    }
    for table in _ORG_BACKUP_TABLES:
        rows = db.execute(f"SELECT * FROM {table} WHERE organization_id=?", (org_id,)).fetchall()
        payload["tables"][table] = [dict(r) for r in rows]

    log_audit(db, "SCHOOL_BACKUP_EXPORTED", resource_type="organization", resource_id=org_id)
    filename = f"edupusula_okul{org_id}_yedek_{datetime.now().strftime('%Y-%m-%d')}.json"
    return Response(
        json.dumps(payload, ensure_ascii=False, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.route("/api/teacher/exams", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="exams.create")
def api_platform_add_exam():
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    date = (data.get("date") or "").strip()
    exam_type = (data.get("examType") or "").strip() or "LGS"
    if not name or not date:
        return jsonify({"error": "Deneme adı ve tarihi gerekli."}), 400

    new_id = _platform_admin_next_id(db, "exams", org_id)
    exam_payload = {**data, "id": new_id}
    db.execute(
        "INSERT INTO exams (id, organization_id, name, date, exam_type, data_json, source) "
        "VALUES (?,?,?,?,?,?,'platform_admin')",
        (new_id, org_id, name, date, exam_type, json.dumps(exam_payload)),
    )
    db.commit()
    log_audit(db, "EXAM_CREATED_BY_PLATFORM", resource_type="exam", resource_id=new_id)
    return jsonify({"ok": True, "id": new_id})


@app.route("/api/teacher/exams/<int:exam_id>", methods=["PUT"])
@login_required(role=("admin", "super_admin"), permission="exams.create")
def api_platform_update_exam(exam_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    if not _get_owned_platform_admin_row(db, "exams", exam_id, org_id):
        return jsonify({"error": "Deneme bulunamadı ya da bu ekrandan düzenlenemez "
                                  "(okulun kendi eklediği bir kayıt olabilir)."}), 404

    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    date = (data.get("date") or "").strip()
    exam_type = (data.get("examType") or "").strip() or "LGS"
    if not name or not date:
        return jsonify({"error": "Deneme adı ve tarihi gerekli."}), 400

    exam_payload = {**data, "id": exam_id}
    db.execute(
        "UPDATE exams SET name=?, date=?, exam_type=?, data_json=? WHERE id=? AND organization_id=?",
        (name, date, exam_type, json.dumps(exam_payload), exam_id, org_id),
    )
    db.commit()
    log_audit(db, "EXAM_UPDATED_BY_PLATFORM", resource_type="exam", resource_id=exam_id)
    return jsonify({"ok": True})


@app.route("/api/teacher/exams/<int:exam_id>", methods=["DELETE"])
@login_required(role=("admin", "super_admin"), permission="exams.create")
def api_platform_delete_exam(exam_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    if not _get_owned_platform_admin_row(db, "exams", exam_id, org_id):
        return jsonify({"error": "Deneme bulunamadı ya da bu ekrandan silinemez "
                                  "(okulun kendi eklediği bir kayıt olabilir)."}), 404

    db.execute("DELETE FROM results WHERE exam_id=?", (exam_id,))
    db.execute("DELETE FROM exams WHERE id=? AND organization_id=?", (exam_id, org_id))
    db.commit()
    log_audit(db, "EXAM_DELETED_BY_PLATFORM", resource_type="exam", resource_id=exam_id)
    return jsonify({"ok": True})


@app.route("/api/teacher/results", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="results.create")
def api_platform_add_result():
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    data = request.get_json(silent=True) or {}
    student_id = data.get("studentId")
    exam_id = data.get("examId")
    subjects = data.get("subjects")
    if not student_id or not exam_id or not isinstance(subjects, dict):
        return jsonify({"error": "Öğrenci, deneme ve sonuçlar gerekli."}), 400

    # student_id/exam_id istemciden AYNEN geldigi haliyle (offsetsiz) kullanilir -
    # bunlar zaten sunucudaki gercek satir id'leridir (browser_sync veya
    # platform_admin kaynakli), IDOR karsiligi asagida DOGRUDAN dogrulanir:
    # baska bir okulun ogrencisine/denemesine sonuc yazilamaz.
    student = db.execute(
        "SELECT id FROM students WHERE id = ? AND organization_id = ?", (student_id, org_id)
    ).fetchone()
    exam = db.execute(
        "SELECT id FROM exams WHERE id = ? AND organization_id = ?", (exam_id, org_id)
    ).fetchone()
    if not student or not exam:
        return jsonify({"error": "Öğrenci ya da deneme bu okula ait değil."}), 400

    # Kapsam bilerek "yeni kayit ekleme" ile sinirli (bkz. plan) - var olan bir
    # sonucu DUZENLEMEK bu turda yok. browser_sync kaynakli bir sonuc varsa
    # dokunulmaz (bir sonraki gercek okul senkronuyla CAKISABILIRDI); daha
    # once platform_admin tarafindan eklenmis kendi kaydini guncellemeye izin
    # verilir (o zaten senkrondan bagimsizdir, cakisma riski yok).
    existing = db.execute(
        "SELECT id, source FROM results WHERE student_id = ? AND exam_id = ?", (student_id, exam_id)
    ).fetchone()
    if existing and existing["source"] == "browser_sync":
        return jsonify({
            "error": "Bu öğrenci/deneme için zaten bir sonuç var (okulun kendi verisinden). "
                     "Bu turda var olan sonuçların düzenlenmesi desteklenmiyor.",
        }), 409

    result_payload = {"studentId": student_id, "examId": exam_id, "subjects": subjects}
    if existing:
        new_id = existing["id"]
        result_payload["id"] = new_id
        db.execute(
            "UPDATE results SET data_json = ? WHERE id = ?",
            (json.dumps(result_payload), new_id),
        )
    else:
        new_id = _platform_admin_next_id(db, "results", org_id)
        result_payload["id"] = new_id
        db.execute(
            "INSERT INTO results (id, organization_id, student_id, exam_id, data_json, source) "
            "VALUES (?,?,?,?,?,'platform_admin')",
            (new_id, org_id, student_id, exam_id, json.dumps(result_payload)),
        )
    db.commit()
    log_audit(db, "RESULT_CREATED_BY_PLATFORM", resource_type="result", resource_id=new_id)
    return jsonify({"ok": True, "id": new_id})


@app.route("/api/teacher/platform-admin-data")
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_platform_admin_data():
    """Bu okula platform admin'in (Aktif Okul üzerinden) DOĞRUDAN eklediği
    source='platform_admin' öğrenci/deneme/sonuçları döner."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    surum = kokpit.veri_surumu(db, org_id)
    if request.args.get("surum") == str(surum):
        return jsonify({"organizationId": org_id, "degismedi": True, "surum": surum})

    student_rows = db.execute(
        "SELECT id, school_number, first_name, last_name, class_name FROM students "
        "WHERE organization_id=? AND source='platform_admin'", (org_id,),
    ).fetchall()
    exam_rows = db.execute(
        "SELECT id, data_json FROM exams WHERE organization_id=? AND source='platform_admin'",
        (org_id,),
    ).fetchall()
    result_rows = db.execute(
        "SELECT id, data_json FROM results WHERE organization_id=? AND source='platform_admin'",
        (org_id,),
    ).fetchall()

    students = [{
        "id": r["id"], "schoolNumber": r["school_number"], "firstName": r["first_name"],
        "lastName": r["last_name"], "className": r["class_name"],
    } for r in student_rows]
    exams = [{**json.loads(r["data_json"]), "id": r["id"]} for r in exam_rows if r["data_json"]]
    results = [{**json.loads(r["data_json"]), "id": r["id"]} for r in result_rows if r["data_json"]]

    offset = (int(org_id) - 1) * ORG_ID_BLOCK_SIZE
    removed = [r[0] - offset for r in db.execute(
        "SELECT student_id FROM student_tombstones WHERE organization_id=?", (org_id,)).fetchall()]
    return jsonify({"students": students, "exams": exams, "results": results,
                    "removedStudentIds": removed, "surum": surum})


# ============================================================
# API: Admin - Optik Okuyucu şablonları (okul içinde paylaşılan)
# ============================================================
# Eskiden bu şablonlar sadece tarayıcının kendi IndexedDB'sinde
# tutuluyordu (js/db.js optikProfiles) - bir okul admininin başka bir
# cihazında/tarayıcısında hiç görünmüyordu. Burada okula (organization_id)
# bağlı, sunucu tarafında AUTOINCREMENT id'li bir kayıt olarak tutulur;
# hazır (built-in) profiller js/optikProfiles.js'de sabit kalmaya devam
# eder, sadece kullanıcı tarafından Kalibratör ile tanımlanan ÖZEL
# şablonlar buraya taşınır (bkz. js/importOptical.js saveCalibratedProfile).

@app.route("/api/admin/optical-templates", methods=["GET"])
@login_required(role=("admin", "teacher", "super_admin"), permission="results.create")
def api_admin_list_optical_templates():
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    rows = db.execute(
        "SELECT id, label, exam_type, kind, definition_json, created_at, updated_at "
        "FROM optical_templates WHERE organization_id = ? ORDER BY label",
        (org_id,),
    ).fetchall()
    templates = []
    for r in rows:
        definition = json.loads(r["definition_json"]) if r["definition_json"] else {}
        templates.append({
            "id": r["id"], "label": r["label"], "examType": r["exam_type"], "kind": r["kind"],
            "createdAt": r["created_at"], "updatedAt": r["updated_at"], **definition,
        })
    return jsonify({"templates": templates})


@app.route("/api/admin/optical-templates", methods=["POST"])
@login_required(role=("admin", "teacher", "super_admin"), permission="results.create")
def api_admin_create_optical_template():
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    data = request.get_json(silent=True) or {}
    label = (data.get("label") or "").strip()
    exam_type = (data.get("examType") or "").strip()
    kind = data.get("kind")
    if not label:
        return jsonify({"error": "Şablon adı gerekli."}), 400
    if kind not in ("fixedWidth", "delimited"):
        return jsonify({"error": "Geçersiz şablon türü."}), 400
    if not data.get("fields"):
        return jsonify({"error": "En az bir alan tanımlanmalı."}), 400
    definition = {k: v for k, v in data.items() if k not in ("label", "examType", "kind", "id", "createdAt", "updatedAt")}
    now = datetime.now().isoformat()
    cur = db.execute(
        "INSERT INTO optical_templates (organization_id, label, exam_type, kind, definition_json, "
        "created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        (org_id, label, exam_type or "LGS", kind, json.dumps(definition, ensure_ascii=False),
         session["user_id"], now, now),
    )
    db.commit()
    log_audit(db, "OPTICAL_TEMPLATE_CREATED", resource_type="optical_template", resource_id=cur.lastrowid)
    return jsonify({"ok": True, "id": cur.lastrowid})


def _get_owned_optical_template(db, template_id, org_id):
    return db.execute(
        "SELECT id FROM optical_templates WHERE id = ? AND organization_id = ?",
        (template_id, org_id),
    ).fetchone()


@app.route("/api/admin/optical-templates/<int:template_id>", methods=["PUT"])
@login_required(role=("admin", "teacher", "super_admin"), permission="results.create")
def api_admin_update_optical_template(template_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    # Sahiplik kontrolü: baska bir okulun sablonu asla ne gorunur ne
    # duzenlenebilir olmali (bkz. bugunku students.id cakismasi olayi -
    # ayni yanlisi burada da yapmamak icin okul id'si her adimda dogrulanir).
    if not _get_owned_optical_template(db, template_id, org_id):
        return jsonify({"error": "Şablon bulunamadı."}), 404
    data = request.get_json(silent=True) or {}
    label = (data.get("label") or "").strip()
    exam_type = (data.get("examType") or "").strip()
    kind = data.get("kind")
    if not label:
        return jsonify({"error": "Şablon adı gerekli."}), 400
    if kind not in ("fixedWidth", "delimited"):
        return jsonify({"error": "Geçersiz şablon türü."}), 400
    definition = {k: v for k, v in data.items() if k not in ("label", "examType", "kind", "id", "createdAt", "updatedAt")}
    now = datetime.now().isoformat()
    db.execute(
        "UPDATE optical_templates SET label=?, exam_type=?, kind=?, definition_json=?, updated_at=? "
        "WHERE id=? AND organization_id=?",
        (label, exam_type or "LGS", kind, json.dumps(definition, ensure_ascii=False), now, template_id, org_id),
    )
    db.commit()
    log_audit(db, "OPTICAL_TEMPLATE_UPDATED", resource_type="optical_template", resource_id=template_id)
    return jsonify({"ok": True})


@app.route("/api/admin/optical-templates/<int:template_id>", methods=["DELETE"])
@login_required(role=("admin", "teacher", "super_admin"), permission="results.create")
def api_admin_delete_optical_template(template_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    if not _get_owned_optical_template(db, template_id, org_id):
        return jsonify({"error": "Şablon bulunamadı."}), 404
    db.execute("DELETE FROM optical_templates WHERE id=? AND organization_id=?", (template_id, org_id))
    db.commit()
    log_audit(db, "OPTICAL_TEMPLATE_DELETED", resource_type="optical_template", resource_id=template_id)
    return jsonify({"ok": True})


# ============================================================
# API: Öğretmen - Optik Okuma (Kamera OMR) - Faz 1: test tanımlama +
# basılı form üretimi. Kamera/CV pipeline sonraki fazlarda buraya bağlanır
# (bkz. edupusula-optik-okuma-prompt.md). js/importOptical.js'deki mevcut
# "Optik Okuyucu" ile İLGİSİZ - o fiziksel tarayıcı cihazlarının TXT
# çıktısını okur, bu ise telefon kamerasıyla çekilen kağıdı.
# ============================================================

def _require_omr_form():
    if not OMR_FORM_AVAILABLE:
        return jsonify({"error": "Optik form üretici sunucuda kurulu değil "
                                  "(reportlab/qrcode eksik). Lütfen sunucu "
                                  "yöneticisine bildirin."}), 503
    return None


@app.route("/api/teacher/omr/meta")
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_meta():
    db = get_db()
    # Site sadece ortaokulu (5-8) hedefliyor (2026-09-15, kullanici istegi) -
    # lise/TYT/AYT dersleri (subjects.code 'tyt_'/'ayt_' ile baslar) ve 9-12.
    # sinif SATIRLARI SILINMEDI, sadece bu ve benzeri listeleme uclarindan
    # gizlendi (bkz. api_question_bank_grade_levels'taki ayni desen).
    subjects = db.execute(
        "SELECT id, name, code FROM subjects "
        "WHERE code NOT LIKE 'tyt_%' AND code NOT LIKE 'ayt_%' ORDER BY name"
    ).fetchall()
    grade_levels = db.execute(
        "SELECT id, name FROM grade_levels WHERE CAST(name AS INTEGER) <= 8 "
        "ORDER BY CAST(name AS INTEGER)"
    ).fetchall()
    return jsonify({
        "subjects": [dict(r) for r in subjects],
        "gradeLevels": [dict(r) for r in grade_levels],
    })


# Optik Okuma "Konu/Kazanım" secimi - Soru Havuzu'nun curriculum_nodes DB
# agacindan BAGIMSIZ, kullanicinin verdigi statik JSON dosyalarindan okunur
# (bkz. seeds/omr_konu_kazanim/). subjects.code -> dosya adi eslemesi.
_OMR_CURRICULUM_FILES = {
    "matematik": "soru_etiketleri_matematik.json",
    "fen": "soru_etiketleri_fen_bilimleri.json",
    "sosyal_bilgiler": "soru_etiketleri_sosyal_bilgiler.json",
    "inkilap": "soru_etiketleri_tc_inkilap_tarihi.json",
    "turkce": "soru_etiketleri_turkce.json",
}
_OMR_CURRICULUM_CACHE = {}


def _load_omr_curriculum(subject_code):
    if subject_code not in _OMR_CURRICULUM_FILES:
        return None
    if subject_code in _OMR_CURRICULUM_CACHE:
        return _OMR_CURRICULUM_CACHE[subject_code]
    path = os.path.join(BASE_DIR, "seeds", "omr_konu_kazanim", _OMR_CURRICULUM_FILES[subject_code])
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    _OMR_CURRICULUM_CACHE[subject_code] = data
    return data


@app.route("/api/teacher/omr/curriculum-topics")
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_curriculum_topics():
    """Ders+sinifa gore konu listesini (her konunun kendi kazanimlariyla
    birlikte) doner - ogretmen konu secince kazanim secenekleri ayri bir
    istek atmadan (bkz. js/teacher/omrDefine.js) client-side filtrelenir."""
    db = get_db()
    subject_id = request.args.get("subjectId", type=int)
    grade_level = request.args.get("gradeLevel")
    if not subject_id or not grade_level:
        return jsonify({"error": "Ders ve sınıf seviyesi gerekli."}), 400
    subject_row = db.execute("SELECT code FROM subjects WHERE id = ?", (subject_id,)).fetchone()
    if not subject_row:
        return jsonify({"error": "Geçersiz ders."}), 400
    data = _load_omr_curriculum(subject_row["code"])
    if not data:
        return jsonify({"konular": []})
    grade_data = (data.get("siniflar") or {}).get(str(grade_level))
    return jsonify({"konular": (grade_data or {}).get("konular") or []})


def _omr_visibility_filter():
    """Oturumdaki kullanicinin GOREBILECEGI OMR test tanimlarini sinirlayan SQL
    parcasi ('e' = omr_exam_definitions takma adi) + parametreleri. Admin/
    super_admin hepsini gorur; brans ogretmeni SADECE kendi olusturdugunu;
    sinif ogretmeni ek olarak kendi sinifina uygulanmis (omr_papers) testleri
    (bkz. Faz 2 plani, madde C). Liste ucu ve raporlar AYNI kurali kullanir."""
    if session.get("role") in ("admin", "super_admin"):
        return "", ()
    uid = session.get("user_id")
    homeroom = session.get("homeroom_class_name")
    if homeroom:
        return (" AND (e.created_by = ? OR EXISTS (SELECT 1 FROM omr_papers p "
                "WHERE p.exam_definition_id = e.id AND p.class_name = ?))", (uid, homeroom))
    return " AND e.created_by = ?", (uid,)


def _omr_exam_visible(db, org_id, exam_def_id):
    frag, params = _omr_visibility_filter()
    return db.execute(
        "SELECT e.id FROM omr_exam_definitions e WHERE e.id = ? AND e.organization_id = ?" + frag,
        (exam_def_id, org_id, *params),
    ).fetchone() is not None


@app.route("/api/teacher/omr/exams", methods=["GET"])
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_list_exams():
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    base_query = (
        "SELECT e.id, e.title, e.topic, e.kazanim_adi, e.grade_level, e.question_count, e.created_at, "
        "e.created_by, u.display_name AS created_by_name, s.name AS subject_name "
        "FROM omr_exam_definitions e "
        "LEFT JOIN subjects s ON s.id = e.subject_id "
        "LEFT JOIN users u ON u.id = e.created_by "
        "WHERE e.organization_id = ?"
    )
    frag, frag_params = _omr_visibility_filter()
    rows = db.execute(base_query + frag + " ORDER BY e.created_at DESC", (org_id, *frag_params)).fetchall()

    exams = []
    for r in rows:
        d = dict(r)
        # Kendi testinde etiket gösterilmez - sadece "bu neden burada?"
        # sorusuna cevap olan (sınıf öğretmenliği sayesinde görünen) testlerde.
        d["createdByName"] = d.pop("created_by_name") if d["created_by"] != session.get("user_id") else None
        exams.append(d)
    return jsonify({"exams": exams})


@app.route("/api/teacher/omr/exams/<int:exam_def_id>", methods=["GET"])
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_get_exam(exam_def_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    row = db.execute(
        "SELECT * FROM omr_exam_definitions WHERE id = ? AND organization_id = ?",
        (exam_def_id, org_id),
    ).fetchone()
    if not row:
        return jsonify({"error": "Test tanımı bulunamadı."}), 404
    result = dict(row)
    result["answerKey"] = json.loads(result.pop("answer_key_json") or "{}")
    result["curriculumRange"] = json.loads(result.pop("curriculum_range_json") or "null")
    return jsonify(result)


def _omr_regrade_exam(db, exam_def, org_id, new_answer_key):
    """Cevap anahtari degistiginde, bu teste ait TUM taramalari (needs_review
    ve approved) yeni anahtarla yeniden degerlendirir. Onayli olanlarin sonucu
    (results tablosu) da guncellenir - aksi halde ogretmen hatayi duzeltse
    bile ogrenciler eski/yanlis notu gormeye devam ederdi. Rejected taramalara
    dokunulmaz (zaten sayilmiyorlar). Doner: (regraded_count, results_updated)."""
    scans = db.execute(
        "SELECT * FROM omr_scans WHERE exam_definition_id = ? AND organization_id = ? "
        "AND status IN ('needs_review','approved') AND per_question_json IS NOT NULL",
        (exam_def["id"], org_id),
    ).fetchall()
    if not scans:
        return 0, 0

    subject_row = db.execute("SELECT code FROM subjects WHERE id = ?", (exam_def["subject_id"],)).fetchone()
    subject_key = subject_row["code"] if subject_row else "optik_genel"
    _outcome_to_code = {"correct": "D", "wrong": "Y", "blank": "B", "multi": "B", "ambiguous": "B"}

    results_updated = 0
    for scan in scans:
        payload = json.loads(scan["per_question_json"])
        graded, summary = _grade_omr_questions(payload["questions"], new_answer_key)
        payload["questions"] = graded
        payload["summary"] = summary
        db.execute(
            "UPDATE omr_scans SET per_question_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(payload, ensure_ascii=False), datetime.now().isoformat(), scan["id"]),
        )
        if scan["status"] == "approved" and scan["student_id"] and exam_def["exam_id"]:
            correct, wrong = summary["correct"], summary["wrong"]
            blank = summary["blank"] + summary["flagged"]
            net = _omr_net(correct, wrong)
            answers = [_outcome_to_code[q["outcome"]] for q in graded]
            existing = db.execute(
                "SELECT id, source, data_json FROM results WHERE student_id = ? AND exam_id = ?",
                (scan["student_id"], exam_def["exam_id"]),
            ).fetchone()
            # Yalnizca bu taramanin kendi yazdigi ('omr_scan') sonuc guncellenir -
            # okulun kendi senkronundan (browser_sync) gelen bir kayda asla
            # dokunulmaz (bkz. api_teacher_omr_approve_scan'daki ayni koruma).
            if existing and existing["source"] == "omr_scan":
                result_payload = json.loads(existing["data_json"] or "{}")
                result_payload.setdefault("subjects", {})[subject_key] = {
                    "correct": correct, "wrong": wrong, "blank": blank, "net": net, "answers": answers,
                }
                db.execute("UPDATE results SET data_json = ? WHERE id = ?",
                           (json.dumps(result_payload, ensure_ascii=False), existing["id"]))
                results_updated += 1
    return len(scans), results_updated


@app.route("/api/teacher/omr/exams/<int:exam_def_id>", methods=["PUT"])
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_update_exam(exam_def_id):
    """Kaydedilmis bir Kazanim Testi tanimi UZERINDE duzeltme - ozellikle
    yanlis girilmis cevap anahtarinin duzeltilmesi (bkz. kullanici bildirimi:
    'test olusturduktan sonra hatalar duzeltilemiyordu'). Soru sayisi ve ders
    BILEREK degistirilemez - fiziksel form (omr_form.py) ve zaten yazilmis
    Konu/Kazanim analiz anahtarlari (topicMap) bu ikisine sabitlenmis; sinav
    bicimi degismesi gerekiyorsa yeni bir test tanimlanmali."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    exam_def = db.execute(
        "SELECT * FROM omr_exam_definitions WHERE id = ? AND organization_id = ?",
        (exam_def_id, org_id),
    ).fetchone()
    if not exam_def:
        return jsonify({"error": "Test tanımı bulunamadı."}), 404
    is_admin = session.get("role") in ("admin", "super_admin")
    if not is_admin and exam_def["created_by"] != session.get("user_id"):
        return jsonify({"error": "Bu testi yalnızca oluşturan öğretmen ya da yönetici düzenleyebilir."}), 403

    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    if not title:
        return jsonify({"error": "Test adı gerekli."}), 400
    question_count = exam_def["question_count"]
    answer_key = data.get("answerKey")
    if not isinstance(answer_key, dict) or not answer_key:
        return jsonify({"error": "Cevap anahtarı gerekli."}), 400
    for q_no in range(1, question_count + 1):
        ans = answer_key.get(str(q_no))
        if ans not in ("A", "B", "C", "D"):
            return jsonify({"error": f"{q_no}. sorunun cevabı eksik ya da geçersiz."}), 400
    grade_level = (data.get("gradeLevel") or "").strip() or None
    topic = (data.get("topic") or "").strip() or None
    kazanim_kodu = (data.get("kazanimKodu") or "").strip() or None
    kazanim_adi = (data.get("kazanimAdi") or "").strip() or None
    curriculum_range = data.get("curriculumRange")
    if curriculum_range is not None and not isinstance(curriculum_range, list):
        return jsonify({"error": "Geçersiz kazanım aralığı."}), 400

    old_answer_key = json.loads(exam_def["answer_key_json"] or "{}")
    answer_key_changed = old_answer_key != answer_key

    db.execute(
        "UPDATE omr_exam_definitions SET title=?, grade_level=?, topic=?, kazanim_kodu=?, kazanim_adi=?, "
        "answer_key_json=?, curriculum_range_json=? WHERE id=?",
        (title, grade_level, topic, kazanim_kodu, kazanim_adi, json.dumps(answer_key, ensure_ascii=False),
         json.dumps(curriculum_range, ensure_ascii=False) if curriculum_range is not None else None, exam_def_id),
    )
    # exams.data_json.topicMap'teki kazanim etiketi de guncellensin (ogrenci
    # detayindaki Konu & Kazanim Analizi bu etiketi gosterir) - subject_id
    # sabit oldugu icin anahtar (ders kodu) degismiyor, sadece etiket metni.
    if exam_def["exam_id"]:
        exam_row = db.execute("SELECT data_json FROM exams WHERE id = ?", (exam_def["exam_id"],)).fetchone()
        if exam_row and exam_row["data_json"]:
            exam_data = json.loads(exam_row["data_json"])
            kazanim_label = kazanim_adi or topic or title
            for entries in (exam_data.get("topicMap") or {}).values():
                for entry in entries:
                    entry["kazanim"] = kazanim_label
            exam_data["name"] = title
            db.execute("UPDATE exams SET name=?, data_json=? WHERE id=?",
                       (title, json.dumps(exam_data, ensure_ascii=False), exam_def["exam_id"]))

    regraded, results_updated = (0, 0)
    if answer_key_changed:
        exam_def = db.execute("SELECT * FROM omr_exam_definitions WHERE id = ?", (exam_def_id,)).fetchone()
        regraded, results_updated = _omr_regrade_exam(db, exam_def, org_id, answer_key)

    db.commit()
    log_audit(db, "OMR_EXAM_DEFINITION_UPDATED", resource_type="omr_exam_definition", resource_id=exam_def_id)
    return jsonify({"ok": True, "answerKeyChanged": answer_key_changed,
                    "regradedScans": regraded, "updatedResults": results_updated})


@app.route("/api/teacher/omr/exams/<int:exam_def_id>", methods=["DELETE"])
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_delete_exam(exam_def_id):
    """Ogretmenin yanlislikla/deneme amacli olusturdugu bir Kazanim Testi
    tanimini TAMAMEN siler: taramalar (fotograf dosyalari dahil), basilan
    kagit kayitlari, ve onaylanmis olanlarin sonuc (results) satirlari.
    Yalnizca testi olusturan ogretmen ya da admin silebilir (edit ucuyla
    AYNI yetki kurali) - sinif ogretmenligi sayesinde goren baska bir
    ogretmen silemez."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    exam_def = db.execute(
        "SELECT * FROM omr_exam_definitions WHERE id = ? AND organization_id = ?",
        (exam_def_id, org_id),
    ).fetchone()
    if not exam_def:
        return jsonify({"error": "Test tanımı bulunamadı."}), 404
    is_admin = session.get("role") in ("admin", "super_admin")
    if not is_admin and exam_def["created_by"] != session.get("user_id"):
        return jsonify({"error": "Bu testi yalnızca oluşturan öğretmen ya da yönetici silebilir."}), 403

    # Taramalarin gorsel dosyalarini (varsa - istemci-tarafi motoruyla
    # okunan yuksek guvenli sonuclarda gorsel hic olmayabilir) diskten sil;
    # DB satirlari asagida omr_exam_definitions silinince FK CASCADE ile
    # (omr_scans/omr_papers) otomatik temizlenir.
    image_paths = [r["image_path"] for r in db.execute(
        "SELECT image_path FROM omr_scans WHERE exam_definition_id = ? AND organization_id = ? "
        "AND image_path IS NOT NULL AND image_path != ''",
        (exam_def_id, org_id),
    ).fetchall()]
    for fname in image_paths:
        try:
            os.remove(os.path.join(OMR_SCANS_DIR, fname))
        except OSError:
            pass

    scan_count = db.execute(
        "SELECT COUNT(*) FROM omr_scans WHERE exam_definition_id = ? AND organization_id = ?",
        (exam_def_id, org_id),
    ).fetchone()[0]
    result_count = 0
    if exam_def["exam_id"]:
        result_count = db.execute(
            "SELECT COUNT(*) FROM results WHERE exam_id = ? AND organization_id = ?",
            (exam_def["exam_id"], org_id),
        ).fetchone()[0]
        db.execute("DELETE FROM results WHERE exam_id = ? AND organization_id = ?", (exam_def["exam_id"], org_id))
    # omr_exam_definitions.exam_id -> exams(id) CASCADE'siz bir FK (bkz. sema) -
    # exams satirini silmeden ONCE bu satiri silmek gerekir, aksi halde
    # "FOREIGN KEY constraint failed" alinir. omr_scans/omr_papers ON DELETE
    # CASCADE oldugu icin bu satirla birlikte kendiliginden temizlenir.
    db.execute("DELETE FROM omr_exam_definitions WHERE id = ? AND organization_id = ?", (exam_def_id, org_id))
    if exam_def["exam_id"]:
        db.execute("DELETE FROM exams WHERE id = ? AND organization_id = ?", (exam_def["exam_id"], org_id))
    db.commit()
    log_audit(db, "OMR_EXAM_DEFINITION_DELETED", resource_type="omr_exam_definition", resource_id=exam_def_id)
    return jsonify({"ok": True, "deletedScans": scan_count, "deletedResults": result_count})


@app.route("/api/teacher/omr/exams", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_create_exam():
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    question_count = data.get("questionCount")
    answer_key = data.get("answerKey")
    subject_id = data.get("subjectId")
    grade_level = (data.get("gradeLevel") or "").strip() or None
    topic = (data.get("topic") or "").strip() or None
    kazanim_kodu = (data.get("kazanimKodu") or "").strip() or None
    kazanim_adi = (data.get("kazanimAdi") or "").strip() or None
    curriculum_range = data.get("curriculumRange")

    if not title:
        return jsonify({"error": "Test adı gerekli."}), 400
    if not isinstance(question_count, int) or not (OMR_QUESTION_COUNT_MIN <= question_count <= OMR_QUESTION_COUNT_MAX):
        return jsonify({
            "error": f"Soru sayısı {OMR_QUESTION_COUNT_MIN}-{OMR_QUESTION_COUNT_MAX} arasında olmalı."
        }), 400
    if not isinstance(answer_key, dict) or not answer_key:
        return jsonify({"error": "Cevap anahtarı gerekli."}), 400
    for q_no in range(1, question_count + 1):
        ans = answer_key.get(str(q_no))
        if ans not in ("A", "B", "C", "D"):
            return jsonify({"error": f"{q_no}. sorunun cevabı eksik ya da geçersiz."}), 400
    subject_code = None
    if subject_id is not None:
        subject_row = db.execute("SELECT id, code FROM subjects WHERE id = ?", (subject_id,)).fetchone()
        if not subject_row:
            return jsonify({"error": "Geçersiz ders."}), 400
        subject_code = subject_row["code"]
    if curriculum_range is not None and not isinstance(curriculum_range, list):
        return jsonify({"error": "Geçersiz kazanım aralığı."}), 400

    now = datetime.now().isoformat()

    # Onaylanan taramalarin sonucunu mevcut Raporlar/analiz ekranlarinda
    # gosterebilmek icin (bkz. Faz 4) her OMR test tanimi kendi 'exams'
    # satirina baglanir - boylece api_teacher_omr_approve_scan sonucu
    # DOGRUDAN mevcut results tablosuna, sanki sıradan bir deneme gibi
    # yazabilir.
    #
    # data_json'a GERCEK bir topicMap yaziliyor (BOS {} DEGIL): mevcut
    # build_question_stats/build_topic_stats/_build_compass/
    # _build_error_memory (server.py) - ogrenci detay modalinin Konu &
    # Kazanim Analizi / Basari Pusulasi / Hata Hafizasi sekmeleri - HER
    # ZAMAN bu sekli (exams.data_json.topicMap[ders] = [{dizilim, soruId,
    # kazanim}, ...] + results.data_json.subjects[ders].answers D/Y/B
    # dizisi) bekliyor; bu SADECE eski fiziksel-tarayici Optik Okuyucu
    # ile dolduruluyordu. Kamera OMR'i AYNI sekle sokmak, o zaten var olan
    # zengin analiz ekranlarini (yeni UI kodu YAZMADAN) otomatik calistirir
    # - bkz. proje plani "Optik Okuma Sonuclarini Ogrenci Sayfasinda
    # Gosterme". V1'de bir OMR testinin TUM sorulari AYNI kazanima
    # etiketlenir (bir test = bir kazanim/konu).
    kazanim_label = kazanim_adi or topic or title
    topic_map = {
        (subject_code or "optik_genel"): [
            {"dizilim": i, "soruId": None, "kazanim": kazanim_label}
            for i in range(1, question_count + 1)
        ]
    }
    exam_data_json = json.dumps({"topicMap": topic_map}, ensure_ascii=False)

    exam_id = _platform_admin_next_id(db, "exams", org_id)
    db.execute(
        "INSERT INTO exams (id, organization_id, name, date, exam_type, data_json, source) VALUES (?,?,?,?,?,?,?)",
        (exam_id, org_id, title, now[:10], "optik_kamera", exam_data_json, "omr_scan"),
    )

    # Hangi fiziksel sablonla basilacagi SADECE burada, olusturma aninda
    # belirlenip kalici olarak saklanir - okuma sirasinda bir daha asla
    # question_count'tan yeniden turetilmez (bkz. omr_form.py modul
    # docstring'i, select_template()).
    form_template = omr_form.select_template(question_count).id if OMR_FORM_AVAILABLE else "compact"

    cur = db.execute(
        "INSERT INTO omr_exam_definitions (organization_id, subject_id, grade_level, topic, title, "
        "question_count, answer_key_json, curriculum_range_json, created_by, created_at, exam_id, "
        "kazanim_kodu, kazanim_adi, form_template) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (org_id, subject_id, grade_level, topic, title, question_count,
         json.dumps(answer_key, ensure_ascii=False),
         json.dumps(curriculum_range, ensure_ascii=False) if curriculum_range is not None else None,
         session["user_id"], now, exam_id, kazanim_kodu, kazanim_adi, form_template),
    )
    db.commit()
    log_audit(db, "OMR_EXAM_DEFINITION_CREATED", resource_type="omr_exam_definition", resource_id=cur.lastrowid)
    return jsonify({"ok": True, "id": cur.lastrowid})


@app.route("/api/teacher/omr/exams/<int:exam_def_id>/papers", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_generate_papers(exam_def_id):
    unavailable = _require_omr_form()
    if unavailable:
        return unavailable

    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    exam_def = db.execute(
        "SELECT id, title, form_template FROM omr_exam_definitions WHERE id = ? AND organization_id = ?",
        (exam_def_id, org_id),
    ).fetchone()
    if not exam_def:
        return jsonify({"error": "Test tanımı bulunamadı."}), 404

    data = request.get_json(silent=True) or {}
    student_ids = data.get("studentIds")
    if not isinstance(student_ids, list) or not student_ids:
        return jsonify({"error": "En az bir öğrenci seçilmeli."}), 400

    # Ogretmenin SADECE kendi erisebildigi ogrenciler icin form uretebilmesi
    # gerekir (bkz. get_allowed_student_ids) - aksi halde baska bir sinifin/
    # okulun ogrencisine kagit atanabilirdi.
    allowed_ids = get_allowed_student_ids(db)
    if allowed_ids is not None:
        student_ids = [sid for sid in student_ids if sid in allowed_ids]
    if not student_ids:
        return jsonify({"error": "Seçilen öğrencilere erişiminiz yok."}), 403

    placeholders = ",".join("?" * len(student_ids))
    students = db.execute(
        f"SELECT id, first_name, last_name, class_name FROM students "
        f"WHERE id IN ({placeholders}) AND organization_id = ?",
        (*student_ids, org_id),
    ).fetchall()
    if not students:
        return jsonify({"error": "Öğrenci bulunamadı."}), 404

    now = datetime.now().isoformat()
    papers_for_pdf = []
    for s in students:
        token = secrets.token_urlsafe(12)
        db.execute(
            "INSERT INTO omr_papers (exam_definition_id, organization_id, student_id, paper_token, "
            "class_name, printed_at) VALUES (?,?,?,?,?,?)",
            (exam_def_id, org_id, s["id"], token, s["class_name"], now),
        )
        papers_for_pdf.append({
            "paper_token": token,
            "student_name": f"{s['first_name'] or ''} {s['last_name'] or ''}".strip(),
            "class_name": s["class_name"] or "",
        })
    # Faz 2: bu testin hangi sınıf(lar)a resmen uygulandığını kaydet - normalde
    # tek bir sınıf (dialog tek şubeye göre filtreliyor) ama birden fazla
    # şubeden öğrenci seçilmiş olabilir ihtimaline karşı HER BENZERSİZ sınıf
    # için ayrı satır (UNIQUE + OR IGNORE, tekrar basımda çoğalmaz).
    for cls in {s["class_name"] for s in students if s["class_name"]}:
        db.execute(
            "INSERT OR IGNORE INTO omr_exam_applications "
            "(exam_definition_id, organization_id, class_name, applied_by, applied_at) "
            "VALUES (?,?,?,?,?)",
            (exam_def_id, org_id, cls, session.get("user_id"), now),
        )
    db.commit()
    log_audit(db, "OMR_PAPERS_GENERATED", resource_type="omr_exam_definition", resource_id=exam_def_id)

    template = omr_form.TEMPLATES.get(exam_def["form_template"], omr_form.TEMPLATE_COMPACT)
    pdf_bytes = omr_form.generate_omr_pdf(papers_for_pdf, exam_def["title"], template)
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="optik-form-{exam_def_id}.pdf"'},
    )


@app.route("/api/teacher/omr/student-cards", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_student_cards():
    """Kalici ogrenci karekodlu (her denemede yeniden kullanilabilir) standart
    optik form PDF'i uretir. QR icinde 'EPS1:<student_id>:<template_id>'
    tasiyan bu kagitlar donem basinda bir kez basilip fotokopiyle cogaltilir;
    ogretmen her denemede sadece tarama ekraninda aktif denemeyi secip
    okutur (bkz. _omr_match_student)."""
    unavailable = _require_omr_form()
    if unavailable:
        return unavailable

    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    data = request.get_json(silent=True) or {}
    student_ids = data.get("studentIds")
    class_name = (data.get("className") or "").strip() or None
    template_id = (data.get("formTemplate") or "compact20").strip()
    if template_id not in ("compact20", "quarter50", "quarter100"):
        template_id = "compact20"
    header_text = (data.get("headerText") or "").strip() or "Deneme: ___________________"

    allowed_ids = get_allowed_student_ids(db)
    if isinstance(student_ids, list) and student_ids:
        if allowed_ids is not None:
            student_ids = [sid for sid in student_ids if sid in allowed_ids]
        if not student_ids:
            return jsonify({"error": "Seçilen öğrencilere erişiminiz yok."}), 403
        placeholders = ",".join("?" * len(student_ids))
        students = db.execute(
            f"SELECT id, first_name, last_name, class_name FROM students "
            f"WHERE id IN ({placeholders}) AND organization_id = ? "
            f"ORDER BY class_name, first_name, last_name",
            (*student_ids, org_id),
        ).fetchall()
    else:
        query = "SELECT id, first_name, last_name, class_name FROM students WHERE organization_id = ?"
        params = [org_id]
        if class_name:
            query += " AND class_name = ?"
            params.append(class_name)
        if allowed_ids is not None:
            if not allowed_ids:
                return jsonify({"error": "Erişebileceğiniz öğrenci bulunamadı."}), 403
            placeholders = ",".join("?" * len(allowed_ids))
            query += f" AND id IN ({placeholders})"
            params.extend(list(allowed_ids))
        query += " ORDER BY class_name, first_name, last_name"
        students = db.execute(query, params).fetchall()

    if not students:
        return jsonify({"error": "Seçime uyan öğrenci bulunamadı."}), 404

    template = omr_form.TEMPLATES.get(template_id, omr_form.TEMPLATE_COMPACT20)
    papers_for_pdf = [
        {
            "paper_token": f"EPS1:{s['id']}:{template.id}",
            "student_name": f"{s['first_name'] or ''} {s['last_name'] or ''}".strip(),
            "class_name": s["class_name"] or "",
        }
        for s in students
    ]
    log_audit(db, "OMR_PERMANENT_STUDENT_CARDS_GENERATED", resource_type="organization", resource_id=org_id)
    pdf_bytes = omr_form.generate_omr_pdf(papers_for_pdf, header_text, template)
    safe_cls = secure_filename(class_name or "tum-siniflar") or "sinif"
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="kalici-optik-{safe_cls}-{template.id}.pdf"'},
    )


@app.route("/api/teacher/omr/exams/<int:exam_def_id>/applications")
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_exam_applications(exam_def_id):
    """Bu test tanımının resmen hangi sınıf(lar)a uygulandığı (bkz.
    omr_exam_applications, Faz 2) - "bu test kime verildi" göstergesi ve
    öğretmen boyutlu rapor (Faz 3) için."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    exam_def = db.execute(
        "SELECT id FROM omr_exam_definitions WHERE id = ? AND organization_id = ?",
        (exam_def_id, org_id),
    ).fetchone()
    if not exam_def:
        return jsonify({"error": "Test tanımı bulunamadı."}), 404
    rows = db.execute(
        "SELECT class_name, applied_at FROM omr_exam_applications "
        "WHERE exam_definition_id = ? ORDER BY class_name",
        (exam_def_id,),
    ).fetchall()
    return jsonify({"applications": [dict(r) for r in rows]})


@app.route("/api/teacher/omr/exams/<int:exam_def_id>/question-stats")
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_question_stats(exam_def_id):
    """Faz 3: per-soru zorluk raporu - bu test tanımının TÜM onaylanmış
    taramaları (sınıf/tarih farketmeksizin) üzerinden soru numarasına göre
    (kazanıma göre DEĞİL) doğru/yanlış/boş/şüpheli sayıları."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    exam_def = db.execute(
        "SELECT id FROM omr_exam_definitions WHERE id = ? AND organization_id = ?",
        (exam_def_id, org_id),
    ).fetchone()
    if not exam_def:
        return jsonify({"error": "Test tanımı bulunamadı."}), 404

    scans = db.execute(
        "SELECT per_question_json FROM omr_scans "
        "WHERE exam_definition_id = ? AND organization_id = ? AND status = 'approved' "
        "AND per_question_json IS NOT NULL",
        (exam_def_id, org_id),
    ).fetchall()

    by_question = {}
    for scan in scans:
        payload = json.loads(scan["per_question_json"])
        for q in payload.get("questions", []):
            no = q["question"]
            stat = by_question.setdefault(no, {"question": no, "correct": 0, "wrong": 0, "blank": 0, "flagged": 0})
            outcome = q.get("outcome")
            if outcome == "correct":
                stat["correct"] += 1
            elif outcome == "wrong":
                stat["wrong"] += 1
            elif outcome == "blank":
                stat["blank"] += 1
            else:  # multi / ambiguous
                stat["flagged"] += 1

    report = []
    for no in sorted(by_question):
        stat = by_question[no]
        total = stat["correct"] + stat["wrong"] + stat["blank"] + stat["flagged"]
        stat["successRate"] = round(stat["correct"] / total * 100) if total else None
        report.append(stat)
    return jsonify({"scanCount": len(scans), "questions": report})


@app.route("/api/teacher/omr/class-report")
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_class_report():
    """Faz 3: öğretmen boyutlu karşılaştırma tablosu (spesifikasyon bölüm
    4/8) - bir sınıfa RESMEN uygulanmış (omr_exam_applications) her Kazanım
    Denemesi için ders/öğretmen/katılım/ortalama satırı."""
    class_name = (request.args.get("className") or "").strip()
    if not class_name:
        return jsonify({"error": "className gerekli."}), 400

    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    if session.get("role") == "teacher" and not _teacher_can_use_class(class_name):
        return jsonify({"error": "Bu sınıfa erişiminiz yok."}), 403

    total_students = db.execute(
        "SELECT COUNT(*) c FROM students WHERE organization_id = ? AND class_name = ?",
        (org_id, class_name),
    ).fetchone()["c"]

    applications = db.execute(
        "SELECT oed.id, oed.title, oed.exam_id, s.name AS subject_name, "
        "u.display_name AS teacher_name "
        "FROM omr_exam_applications oea "
        "JOIN omr_exam_definitions oed ON oed.id = oea.exam_definition_id "
        "LEFT JOIN subjects s ON s.id = oed.subject_id "
        "LEFT JOIN users u ON u.id = oed.created_by "
        "WHERE oea.class_name = ? AND oea.organization_id = ? "
        "ORDER BY oed.created_at DESC",
        (class_name, org_id),
    ).fetchall()

    report = []
    for a in applications:
        if not a["exam_id"]:
            continue
        result_rows = db.execute(
            "SELECT r.data_json FROM results r JOIN students st ON st.id = r.student_id "
            "WHERE r.exam_id = ? AND st.class_name = ? AND st.organization_id = ?",
            (a["exam_id"], class_name, org_id),
        ).fetchall()
        nets = [calc_total_net(json.loads(r["data_json"]).get("subjects")) for r in result_rows]
        report.append({
            "examTitle": a["title"], "subjectName": a["subject_name"] or "-",
            "teacherName": a["teacher_name"] or "-",
            "participation": f"{len(nets)}/{total_students}",
            "avgNet": round(sum(nets) / len(nets), 2) if nets else None,
        })
    return jsonify({"className": class_name, "totalStudents": total_students, "report": report})


_KARNE_SUBJECT_NAMES = {
    "turkce": "Türkçe", "matematik": "Matematik", "fen": "Fen Bilimleri",
    "inkilap": "T.C. İnkılap Tarihi", "din": "Din Kültürü", "ingilizce": "İngilizce",
}


def _karne_general_sections(db, student_id, general, subj):
    """Karnedeki "Genel Denemeler" bölümü (2026-11-09, öğretmen ekranındaki
    "Tüm Deneme Geçmişi" ile aynı düzen): dersler SATIRDA, denemeler SÜTUNDA
    (en yeni en solda). Üstte Tarih, Toplam Net, Sınıf ve Okul (kademe)
    sırası; her ders "net (D/Y)". Okunaklı kalsın diye tablo başına en fazla
    8 deneme - fazlası ayrı bir devam tablosuna geçer."""
    exams = general.get("generalResults") or []  # yeni -> eski
    if not exams:
        return [{"heading": "📘 Genel Denemeler", "columns": ["Ders"], "rows": []}]
    st = db.execute("SELECT class_name, organization_id FROM students WHERE id = ?", (student_id,)).fetchone()
    grade = _grade_of(st["class_name"]) if st else None
    ranks = {r["examId"]: _exam_ranks(db, r["examId"], st, r["totalNet"]) for r in exams} if st else {}

    def name(key):
        if key == "inkilap" and grade and grade < 8:
            return "Sosyal Bilgiler"
        return subj(key)

    order = ["turkce", "inkilap", "sosyal", "din", "ingilizce", "matematik", "fen"]
    keys = sorted({k for r in exams for k in (r.get("subjects") or {})},
                  key=lambda k: (order.index(k) if k in order else 99, k))

    def rank_txt(rk):
        return f"{rk['rank']} / {rk['size']}" if rk else "-"

    def num(v):
        v = round(float(v or 0), 2)
        return str(int(v)) if v == int(v) else f"{v:g}"

    chunk = 8
    out = []
    for start in range(0, len(exams), chunk):
        part = exams[start:start + chunk]
        rows = [["Tarih"] + [r.get("examDate") or "-" for r in part],
                ["Toplam Net"] + [num(r.get("totalNet")) for r in part],
                ["Sınıf sırası"] + [rank_txt((ranks.get(r["examId"]) or {}).get("class")) for r in part],
                [f"Okul sırası ({grade}. sınıflar)" if grade else "Okul sırası"]
                + [rank_txt((ranks.get(r["examId"]) or {}).get("school")) for r in part]]
        for k in keys:
            row = [name(k)]
            for r in part:
                d = (r.get("subjects") or {}).get(k)
                row.append(f"{num(d.get('net'))} ({d.get('correct') or 0}/{d.get('wrong') or 0})" if d else "-")
            rows.append(row)
        heading = "📘 Genel Denemeler"
        if len(exams) > chunk:
            heading += f" ({start + 1}-{start + len(part)}. deneme, en yeni solda)"
        out.append({"heading": heading, "columns": ["Ders / Deneme"] + [r["examName"] for r in part], "rows": rows})
    return out


def _tr_tarih(iso):
    """'2026-12-09' -> '09.12.2026' (boşsa '-')."""
    if not iso:
        return "-"
    s = str(iso)[:10]
    return f"{s[8:10]}.{s[5:7]}.{s[:4]}" if len(s) == 10 and s[4] == "-" else s


def _build_karne(db, org_id, student_id):
    """Öğrenci Karnesi: TEK belgede Genel Denemeler (ortalama/trend özeti) ve
    Kazanım Testleri (liste + kazanım gelişimi) - ikisi ayrı bölümlerdir,
    net/ortalamalar ASLA tek sayıda birleştirilmez (bkz. Faz 1 ilkesi).
    Çok bölümlü omr_reports rapor şekli (sections) döner."""
    general = _build_student_report(db, student_id)
    kazanim = omr_reports.build_student(db, org_id, student_id)
    if not general or not kazanim:
        return None
    student = general["student"]

    def subj(key):
        return _KARNE_SUBJECT_NAMES.get(key, key.title()) if key else "-"

    rank = general.get("classRank")
    school_rank = (general.get("latestRanks") or {}).get("school")
    general_results = list(reversed(general.get("generalResults", [])))  # eski -> yeni
    kazanim_rows = [r for r in kazanim["rows"] if r[1] != "ORTALAMA"]
    kazanim_avg = round(sum(r[8] for r in kazanim_rows) / len(kazanim_rows)) if kazanim_rows else None

    summary = [
        ["Genel deneme sayısı", len(general_results)],
        ["Genel deneme ortalama net", general.get("averageNet") if general.get("averageNet") is not None else "-"],
        ["Genel deneme en iyi net", general.get("bestNet") if general.get("bestNet") is not None else "-"],
        ["En güçlü ders", subj(general.get("strongestSubject"))],
        ["Geliştirilmesi gereken ders", subj(general.get("weakestSubject"))],
        ["Sınıf sırası (son genel deneme)", f"{rank['rank']} / {rank['classSize']}" if rank else "-"],
        ["Okul sırası (son genel deneme, kademe içinde)",
         f"{school_rank['rank']} / {school_rank['size']}" if school_rank else "-"],
        ["Kazanım testi sayısı", len(kazanim_rows)],
        ["Kazanım testleri ortalama başarı %", kazanim_avg if kazanim_avg is not None else "-"],
    ]
    st_row = db.execute("SELECT id, organization_id, class_name FROM students WHERE id = ?", (student_id,)).fetchone()
    odevler, odev_ozet = _ogrenci_odevleri(db, st_row)
    if odev_ozet:
        summary.append(["Ödev yapma oranı %", odev_ozet["oran"] if odev_ozet["oran"] is not None else "-"])
        summary.append(["Ödevler (tam / kısmi / yapmadı)",
                        f"{odev_ozet['tam']} / {odev_ozet['kismi']} / {odev_ozet['yapmadi']}"
                        + (f" · {odev_ozet['gec']} geç" if odev_ozet["gec"] else "")])
    sections = [
        {"heading": "Özet", "columns": ["Gösterge", "Değer"], "rows": summary},
    ]
    sections += _karne_general_sections(db, student_id, general, subj)
    if odevler:
        ad = {"tam": "Tam", "kismi": "Kısmi", "yapmadi": "Yapmadı", "muaf": "Muaf", "bekliyor": "Bekliyor"}

        def odev_durum(o):
            if o["type"] == odev_takip.KONTROL_TURU and o["durum"] == "bekliyor":
                return "Kontrol edilmedi"
            if o["durum"] == "kismi" and o["soru"]:
                return f"Kısmi ({o['cevaplanan']}/{o['soru']})"
            return ad.get(o["durum"], o["durum"]) + (" (geç)" if o["gec"] else "")

        sections.append({
            "heading": "📝 Ödevler",
            "columns": ["Son tarih", "Ödev", "Ders", "Durum", "Başarı %", "Öğretmen notu"],
            "rows": [[_tr_tarih(o["sonGun"]), o["title"], o["ders"] or "-", odev_durum(o),
                      o["basari"] if o["basari"] is not None else "-", o["not"] or ""] for o in odevler[:40]],
        })
    sections += [
        {"heading": "🎯 Kazanım Testleri",
         "columns": ["Tarih", "Test", "Ders", "Kazanım", "D/Y/B", "Net", "Başarı %", "Sınıf Ort. %"],
         "rows": [[r[0], r[1], r[2], r[3], f"{r[4]}/{r[5]}/{r[6]}" if r[1] != "ORTALAMA" else "", r[7], r[8], r[9]]
                  for r in kazanim["rows"]]},
    ]
    trend_rows = []
    for g in _build_mastery_trend(db, student_id):
        pts = g["points"]
        trend_rows.append([g["subjectName"], g["kazanimAdi"], len(pts), pts[0]["successRate"],
                           pts[-1]["successRate"], pts[-1]["successRate"] - pts[0]["successRate"]])
    if trend_rows:
        sections.append({"heading": "📈 Kazanım Gelişimi",
                         "columns": ["Ders", "Kazanım", "Test Sayısı", "İlk %", "Son %", "Değişim (puan)"],
                         "rows": trend_rows})
    return {
        "title": "Öğrenci Karnesi",
        "subtitle": f"{student['firstName']} {student['lastName']} · No {student['schoolNumber'] or '-'} · {student['className'] or '-'}",
        "sections": sections,
        "notes": ["Genel Denemeler tablosunda ders hücreleri: net (doğru/yanlış). Sıralar: sınıf içinde ve okulda aynı kademe (ör. tüm 8. sınıflar) içinde.",
                  "Genel Deneme ve Kazanım Testi netleri farklı ölçeklerdedir; bu yüzden ayrı bölümlerde ve birleştirilmeden gösterilir."]
        + (["Ödev yapma oranı: tam ödev 1, kısmi ödev yarım sayılır; muaf ve süresi dolmamış ödevler orana katılmaz."]
           if odev_ozet else []),
    }


def _omr_result_success(data_json):
    """Bir onaylı OMR sonucunun (results.data_json) (net, başarı %)."""
    subjects = json.loads(data_json).get("subjects", {})
    correct = sum((v or {}).get("correct", 0) for v in subjects.values())
    wrong = sum((v or {}).get("wrong", 0) for v in subjects.values())
    blank = sum((v or {}).get("blank", 0) for v in subjects.values())
    total = correct + wrong + blank
    return _omr_net(correct, wrong), (round(correct / total * 100) if total else 0)


@app.route("/api/teacher/omr/summary")
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_summary():
    """Öğretmen Anasayfası'ndaki "🎯 Kazanım Testleri" kartı: onay bekleyen
    tarama sayısı, son testler (onaylı/bekleyen sayı + ort. net) ve en zayıf
    kazanımlar. Kapsam, liste ucuyla AYNI görünürlük kuralına (_omr_visibility_
    filter) ve öğrenci erişimine (get_allowed_student_ids) tabidir."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    frag, fparams = _omr_visibility_filter()
    allowed = get_allowed_student_ids(db)

    pending = db.execute(
        "SELECT COUNT(*) c FROM omr_scans sc JOIN omr_exam_definitions e ON e.id = sc.exam_definition_id "
        "WHERE sc.organization_id = ? AND sc.status = 'needs_review'" + frag,
        (org_id, *fparams),
    ).fetchone()["c"]

    exams = db.execute(
        "SELECT e.id, e.title, e.created_at, e.exam_id, s.name AS subject_name "
        "FROM omr_exam_definitions e LEFT JOIN subjects s ON s.id = e.subject_id "
        "WHERE e.organization_id = ?" + frag + " ORDER BY e.created_at DESC LIMIT 5",
        (org_id, *fparams),
    ).fetchall()
    recent = []
    for e in exams:
        counts = {r["status"]: r["c"] for r in db.execute(
            "SELECT status, COUNT(*) c FROM omr_scans WHERE exam_definition_id = ? GROUP BY status", (e["id"],)
        ).fetchall()}
        nets = []
        if e["exam_id"]:
            for r in db.execute("SELECT student_id, data_json FROM results WHERE exam_id = ? AND organization_id = ?",
                                (e["exam_id"], org_id)).fetchall():
                if allowed is None or r["student_id"] in allowed:
                    nets.append(_omr_result_success(r["data_json"])[0])
        recent.append({
            "id": e["id"], "title": e["title"], "subjectName": e["subject_name"], "createdAt": e["created_at"],
            "approved": counts.get("approved", 0), "pending": counts.get("needs_review", 0),
            "avgNet": round(sum(nets) / len(nets), 2) if nets else None,
        })

    groups = {}
    for r in db.execute(
        "SELECT r.student_id, r.data_json, e.kazanim_kodu, e.kazanim_adi, s.name AS subject_name "
        "FROM results r JOIN omr_exam_definitions e ON e.exam_id = r.exam_id "
        "LEFT JOIN subjects s ON s.id = e.subject_id "
        "WHERE r.organization_id = ? AND r.source = 'omr_scan' AND e.kazanim_kodu IS NOT NULL" + frag,
        (org_id, *fparams),
    ).fetchall():
        if allowed is not None and r["student_id"] not in allowed:
            continue
        g = groups.setdefault(r["kazanim_kodu"], {
            "kazanim": r["kazanim_adi"] or r["kazanim_kodu"], "subject": r["subject_name"] or "-",
            "succ": [], "students": set(),
        })
        g["succ"].append(_omr_result_success(r["data_json"])[1])
        g["students"].add(r["student_id"])
    weak = sorted(
        ({"kazanim": g["kazanim"], "subject": g["subject"],
          "avgSuccess": round(sum(g["succ"]) / len(g["succ"])), "students": len(g["students"])}
         for g in groups.values()),
        key=lambda x: x["avgSuccess"])[:3]

    return jsonify({"pendingScans": pending, "recentExams": recent, "weakKazanim": weak})


@app.route("/api/teacher/omr/reports/<kind>")
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_report(kind):
    """Aşama B: Optik Okuma raporları (basic|detailed|class_compare|question|
    answer_dist: test bazlı `examId`; kazanim|subject|class_tests: sınıf bazlı
    `className`; student|karne: `studentId`) - `format`=json
    (ekranda göstermek için, varsayılan) ya da pdf|xlsx|csv|txt (indirme).
    Bkz. omr_reports.py. Test bazlı raporlarda test, liste ucuyla AYNI
    görünürlük kuralına (_omr_exam_visible) tabidir ve öğretmen için satırlar
    get_allowed_student_ids ile süzülür (sınıf öğretmeni başka sınıfın
    satırını görmez)."""
    if omr_reports is None:
        return jsonify({"error": "Rapor modülü kullanılamıyor (reportlab kurulu değil)."}), 503
    if kind not in omr_reports.REPORT_KINDS:
        return jsonify({"error": "Geçersiz rapor türü."}), 400
    fmt = (request.args.get("format") or "json").lower()
    if fmt not in omr_reports.FORMATS:
        return jsonify({"error": "Geçersiz biçim."}), 400

    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    resource_id = None
    if kind in ("kazanim", "subject", "class_tests"):
        # Sınıf bazlı raporlar: className
        class_name = (request.args.get("className") or "").strip()
        if not class_name:
            return jsonify({"error": "className gerekli."}), 400
        if session.get("role") == "teacher" and not _teacher_can_use_class(class_name):
            return jsonify({"error": "Bu sınıfa erişiminiz yok."}), 403
        builder = {"kazanim": omr_reports.build_kazanim, "subject": omr_reports.build_subject,
                   "class_tests": omr_reports.build_class_tests}[kind]
        report = builder(db, org_id, class_name)
    elif kind in ("student", "karne"):
        # Öğrenci bazlı rapor / Karne: studentId (erişim can_view_student ile -
        # öğretmen sadece kendi sınıf(lar)ındaki öğrenciyi görür)
        student_id = request.args.get("studentId", type=int)
        if not student_id or not can_view_student(db, student_id):
            return jsonify({"error": "Öğrenci bulunamadı."}), 404
        if kind == "karne":
            report = _build_karne(db, org_id, student_id)
        else:
            report = omr_reports.build_student(db, org_id, student_id)
        if report is None:
            return jsonify({"error": "Öğrenci bulunamadı."}), 404
        resource_id = student_id
    else:
        exam_id = request.args.get("examId", type=int)
        if not exam_id or not _omr_exam_visible(db, org_id, exam_id):
            return jsonify({"error": "Test tanımı bulunamadı."}), 404
        resource_id = exam_id
        builder = {
            "basic": omr_reports.build_basic, "detailed": omr_reports.build_detailed,
            "class_compare": omr_reports.build_class_compare, "question": omr_reports.build_question,
            "answer_dist": omr_reports.build_answer_dist,
        }[kind]
        report = builder(db, org_id, exam_id, get_allowed_student_ids(db))

    if fmt == "json":
        return jsonify(report)
    data, mime, ext = omr_reports.render(report, fmt)
    log_audit(db, "OMR_REPORT_EXPORTED", resource_type="omr_exam_definition", resource_id=resource_id)
    return Response(
        data, mimetype=mime,
        headers={"Content-Disposition": f'attachment; filename="optik-{kind}-{datetime.now():%Y%m%d}.{ext}"'},
    )


@app.route("/api/teacher/table-pdf", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_teacher_table_pdf():
    """Ekranda gösterilen bir tabloyu (ör. Sınıf Detayı > sınıf sıralaması,
    seçili sıralama ölçütüyle) PDF'e çevirir - optik raporlarla AYNI PDF
    üreticisi (omr_reports.to_pdf: Türkçe font, 9+ sütunda yatay sayfa).
    Sunucu veri OKUMAZ; yalnızca istemcinin zaten gördüğü tabloyu biçimler.
    Gövde: {title, subtitle?, columns:[...], rows:[[...]], notes?:[...]}"""
    data = request.get_json(silent=True) or {}
    title = str(data.get("title") or "Rapor")[:200]
    subtitle = str(data.get("subtitle") or "")[:300]
    columns = data.get("columns")
    rows = data.get("rows")
    if not isinstance(columns, list) or not isinstance(rows, list) or not columns:
        return jsonify({"error": "Geçersiz tablo."}), 400
    if len(columns) > 40 or len(rows) > 3000 or any(not isinstance(r, list) or len(r) > 40 for r in rows):
        return jsonify({"error": "Tablo çok büyük."}), 400
    clean = lambda v: "" if v is None else str(v)[:300]
    report = {
        "title": title, "subtitle": subtitle,
        "columns": [clean(c) for c in columns],
        "rows": [[clean(v) for v in r] for r in rows],
        "notes": [clean(n) for n in (data.get("notes") or [])[:10]],
    }
    pdf, mime, _ = omr_reports.render(report, "pdf")
    log_audit(get_db(), "TABLE_PDF_EXPORTED", resource_type="report", resource_id=None)
    return Response(pdf, mimetype=mime,
                    headers={"Content-Disposition": f'attachment; filename="rapor-{datetime.now():%Y%m%d}.pdf"'})


_OMR_SCAN_ALLOWED_EXT = (".jpg", ".jpeg", ".png", ".webp")


def _grade_omr_questions(questions, answer_key):
    """omr_pipeline'in ham okumasini (her soru icin isaretlenen sik + durum)
    cevap anahtariyla karsilastirip dogru/yanlis/bos/cift-isaret/belirsiz
    hesaplar. answer_key: {'1':'A', '2':'C', ...}."""
    graded = []
    correct = wrong = blank = flagged = 0
    for q in questions:
        q_no = q["question"]
        key_ans = answer_key.get(str(q_no))
        if q["status"] == "blank":
            outcome = "blank"
            blank += 1
        elif q["status"] in ("multi", "ambiguous"):
            outcome = q["status"]
            flagged += 1
        elif q["answer"] == key_ans:
            outcome = "correct"
            correct += 1
        else:
            outcome = "wrong"
            wrong += 1
        graded.append({**q, "keyAnswer": key_ans, "outcome": outcome})
    return graded, {"correct": correct, "wrong": wrong, "blank": blank, "flagged": flagged}


def _omr_net(correct, wrong):
    """Net = dogru - yanlis/3 (alt sinir 0) - mevcut js/optikProfiles.js
    formuluyle AYNI. Onay ucu ve kamera sonuc karti ayni sayiyi gostersin
    diye tek yerde tutulur."""
    return max(0, round(correct - wrong / 3, 2))


def _render_pdf_page_to_png(pdf_bytes, page_no):
    """PDF'in page_no. sayfasini (1'den baslar) 200 dpi PNG'ye cevirir.
    Doner: (png_bytes, toplam_sayfa). Gecersiz sayfa -> ValueError."""
    try:
        import pymupdf as fitz_mod
    except ImportError:
        import fitz as fitz_mod
    doc = fitz_mod.open(stream=pdf_bytes, filetype="pdf")
    try:
        total = doc.page_count
        if total < 1:
            raise ValueError("PDF'de sayfa bulunamadı.")
        if total > 500:
            raise ValueError("PDF çok büyük (en fazla 500 sayfa).")
        if page_no < 1 or page_no > total:
            raise ValueError("Geçersiz PDF sayfası.")
        pix = doc.load_page(page_no - 1).get_pixmap(dpi=200)
        return pix.tobytes("png"), total
    finally:
        doc.close()


def _omr_scan_card(db, scan, warnings, duplicate, processing_ms=None):
    """Kamera ekranindaki anlik sonuc karti icin bir omr_scans satirinin ozeti
    (ogrenci adi/no/sinif, D/Y/B, net, durum). Yukleme yaniti ve 'zaten
    okundu' (duplicate) yaniti AYNI sekli doner."""
    student = None
    if scan["student_id"]:
        student = db.execute(
            "SELECT first_name, last_name, school_number, class_name FROM students WHERE id = ?",
            (scan["student_id"],),
        ).fetchone()
    summary, corners_uncertain = None, False
    if scan["per_question_json"]:
        pqd = json.loads(scan["per_question_json"])
        summary = pqd.get("summary")
        corners_uncertain = bool(pqd.get("cornersUncertain"))
    return {
        "ok": True, "id": scan["id"], "scanId": scan["id"], "status": scan["status"],
        "matchStatus": scan["match_status"], "studentId": scan["student_id"],
        "studentName": f"{student['first_name'] or ''} {student['last_name'] or ''}".strip() if student else None,
        "schoolNumber": student["school_number"] if student else None,
        "className": student["class_name"] if student else None,
        "summary": summary,
        "net": _omr_net(summary["correct"], summary["wrong"]) if summary else None,
        "readable": summary is not None,
        "duplicate": duplicate, "warnings": warnings, "processingMs": processing_ms,
        "cornersUncertain": corners_uncertain,
    }


def _omr_match_student(db, org_id, exam_def_id, match_status, paper_token):
    """omr_pipeline/istemci-tarafi motorunun coz(du)gu QR paper_token'dan
    ogrenci/kagit eslestirir. Hem multipart yukleme
    (api_teacher_omr_upload_scan) hem istemci-tarafi JSON sonuc ucu
    (api_teacher_omr_client_decoded_scan) AYNI bu fonksiyonu kullanir -
    eslestirme mantigi TEK YERDE, iki uc birbirinden sapmaz.
    Iki QR formati desteklenir:
      1) Sinava ozel paper_token (mevcut): omr_papers tablosunda birebir eslesir.
      2) Kalici ogrenci karekodu ('EPS1:<student_id>' veya 'EPS1:<student_id>:<template_id>'):
         ogrenciyi organizasyon icinde dogrular, secili deneme icin otomatik
         omr_papers + omr_exam_applications kaydi olusturur/baglar.
    Doner: (student_id, paper_id, match_status, warnings)."""
    student_id, paper_id = None, None
    warnings = []
    if match_status == "matched_qr" and paper_token:
        if paper_token.startswith("EPS1:"):
            parts = paper_token.split(":")
            try:
                parsed_sid = int(parts[1])
            except (IndexError, ValueError):
                parsed_sid = None
            qr_template = parts[2] if len(parts) >= 3 and parts[2] else None
            if parsed_sid:
                allowed_ids = get_allowed_student_ids(db)
                st = db.execute(
                    "SELECT id, class_name FROM students WHERE id = ? AND organization_id = ?",
                    (parsed_sid, org_id),
                ).fetchone()
                if st and (allowed_ids is None or st["id"] in allowed_ids):
                    student_id = st["id"]
                    exam_row = db.execute(
                        "SELECT form_template, question_count FROM omr_exam_definitions WHERE id = ? AND organization_id = ?",
                        (exam_def_id, org_id),
                    ).fetchone()
                    exam_qcount = (exam_row["question_count"] if exam_row else 0) or 0
                    if qr_template and qr_template in omr_form.TEMPLATES:
                        card_cap = omr_form.TEMPLATES[qr_template].question_count_max
                        if exam_qcount > card_cap:
                            warnings.append(
                                f"Dikkat: Sabit öğrenci kağıdı en fazla {card_cap} soruluk ({qr_template}), ancak bu test {exam_qcount} soruluk."
                            )
                    existing_paper = db.execute(
                        "SELECT id FROM omr_papers WHERE exam_definition_id = ? AND organization_id = ? AND student_id = ? "
                        "ORDER BY id DESC LIMIT 1",
                        (exam_def_id, org_id, student_id),
                    ).fetchone()
                    now = datetime.now().isoformat()
                    if existing_paper:
                        paper_id = existing_paper["id"]
                    else:
                        auto_token = f"EPS1:{student_id}:E{exam_def_id}:{secrets.token_hex(4)}"
                        cur = db.execute(
                            "INSERT INTO omr_papers (exam_definition_id, organization_id, student_id, paper_token, "
                            "class_name, printed_at) VALUES (?,?,?,?,?,?)",
                            (exam_def_id, org_id, student_id, auto_token, st["class_name"], now),
                        )
                        paper_id = cur.lastrowid
                    if st["class_name"]:
                        db.execute(
                            "INSERT OR IGNORE INTO omr_exam_applications "
                            "(exam_definition_id, organization_id, class_name, applied_by, applied_at) "
                            "VALUES (?,?,?,?,?)",
                            (exam_def_id, org_id, st["class_name"], session.get("user_id"), now),
                        )
                    db.commit()
                else:
                    warnings.append("Sabit öğrenci karekodu okundu ama bu okul/sınıfta erişilebilir bir öğrenciyle eşleşmedi.")
                    match_status = "unmatched"
            else:
                warnings.append("Sabit öğrenci karekodu biçimi geçersiz.")
                match_status = "unmatched"
        else:
            paper = db.execute(
                "SELECT id, student_id FROM omr_papers WHERE paper_token = ? "
                "AND exam_definition_id = ? AND organization_id = ?",
                (paper_token, exam_def_id, org_id),
            ).fetchone()
            if paper:
                paper_id, student_id = paper["id"], paper["student_id"]
            else:
                warnings.append("QR okundu ama bu teste ait bilinen bir kağıtla eşleşmedi.")
                match_status = "unmatched"
    else:
        match_status = "unmatched"
    return student_id, paper_id, match_status, warnings


def _omr_sanitize_diag(raw):
    """Kamera istemcisinin tani bilgisi (kac denemede, hangi nedenlerle
    okunamadigi - 2026-11-06). Sadece bilinen, kucuk, sayisal alanlar."""
    if not isinstance(raw, dict):
        return None

    def num(v, lo, hi):
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else None

    out = {
        "attempts": num(raw.get("attempts"), 0, 10000),
        "streakMs": num(raw.get("streakMs"), 0, 3_600_000),
        "qrErrMm": num(raw.get("qrErrMm"), 0, 100),
        "wide": bool(raw.get("wide")),
        "engine": str(raw.get("engine"))[:16] if raw.get("engine") else None,
    }
    fails = raw.get("fails")
    if isinstance(fails, dict):
        out["fails"] = {k: int(v) for k, v in fails.items()
                        if k in ("qr", "corners", "glare", "lowconf", "other") and num(v, 0, 10000) is not None}
    return {k: v for k, v in out.items() if v is not None}


def _omr_duplicate_card(db, org_id, paper_id, image_path_to_cleanup, pipeline_ms, pdf_page_count=None):
    """paper_id zaten (reddedilmemis) bir taramaya bagliysa o taramanin
    kartini dondurur, YENI kayit ACMAZ (bkz. api_teacher_omr_upload_scan
    yorumu - kamera/istemci ayni kagidi ust uste gonderebiliyor)."""
    if not paper_id:
        return None
    existing_scan = db.execute(
        "SELECT * FROM omr_scans WHERE paper_id = ? AND organization_id = ? AND status != 'rejected' "
        "ORDER BY id DESC LIMIT 1",
        (paper_id, org_id),
    ).fetchone()
    if not existing_scan:
        return None
    if image_path_to_cleanup:
        try:
            os.remove(image_path_to_cleanup)
        except OSError:
            pass
    card = _omr_scan_card(db, existing_scan, [], duplicate=True, processing_ms=pipeline_ms)
    if pdf_page_count:
        card["pageCount"] = pdf_page_count
    return card


@app.route("/api/teacher/omr/scans", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_upload_scan():
    """Kamera ile cekilen ham form fotografini kabul edip gercek OMR
    pipeline'iyla (omr_pipeline.py) isler: perspektif duzeltme, QR ile
    kimlik cozumu, bubble okuma, cevap anahtariyla notlandirma. Sonuc
    HER ZAMAN 'needs_review' olarak kaydedilir - ogretmen onayi (Faz 4)
    olmadan hicbir sonuc kalici sayilmaz. Mobil taraftaki offline kuyruk,
    baglanti gelince bu ucu tekrar tekrar deneyerek bosaltilir (bkz.
    js/teacher/omrScan.js)."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    exam_def_id = request.form.get("examDefinitionId", type=int)
    if not exam_def_id:
        return jsonify({"error": "Test tanımı belirtilmedi."}), 400
    exam_def = db.execute(
        "SELECT id, question_count, answer_key_json, form_template FROM omr_exam_definitions "
        "WHERE id = ? AND organization_id = ?",
        (exam_def_id, org_id),
    ).fetchone()
    if not exam_def:
        return jsonify({"error": "Test tanımı bulunamadı."}), 404

    image = request.files.get("image")
    if not image or not image.filename:
        return jsonify({"error": "Görüntü eksik."}), 400
    ext = os.path.splitext(secure_filename(image.filename))[1].lower()
    if ext not in _OMR_SCAN_ALLOWED_EXT:
        ext = ".jpg"

    os.makedirs(OMR_SCANS_DIR, exist_ok=True)
    image_bytes = image.read()
    pdf_page_count = None
    # Masaustu/dosya yukleme yolu: PDF ise secilen sayfa gorsele cevrilir
    # (form 'page' alani, 1'den baslar); istemci pageCount ile diger sayfalari
    # sirayla gonderir. Dosya turu UZANTIYA DEGIL icerige (magic bytes) bakilarak
    # dogrulanir.
    if image_bytes[:5] == b"%PDF-":
        try:
            image_bytes, pdf_page_count = _render_pdf_page_to_png(image_bytes, request.form.get("page", 1, type=int) or 1)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception:
            traceback.print_exc()
            return jsonify({"error": "PDF dosyası okunamadı. Dosya bozuk ya da şifreli olabilir."}), 400
        ext = ".png"
    elif not (image_bytes[:3] == b"\xff\xd8\xff" or image_bytes[:8] == b"\x89PNG\r\n\x1a\n"
              or (image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP")):
        return jsonify({"error": "Desteklenmeyen dosya türü. JPEG, PNG veya PDF yükleyin."}), 400
    filename = f"{secrets.token_hex(16)}{ext}"
    image_path = os.path.join(OMR_SCANS_DIR, filename)
    with open(image_path, "wb") as f:
        f.write(image_bytes)

    match_status = "unmatched"
    student_id = None
    paper_id = None
    per_question_payload = None
    warnings = []

    t_pipeline = time.perf_counter()
    try:
        result = omr_pipeline.process_scan_image(
            image_bytes, exam_def["question_count"], exam_def["form_template"])
    except omr_pipeline.OmrReadError as exc:
        warnings.append(str(exc))
        result = None
    except Exception:
        traceback.print_exc()
        warnings.append("Görüntü işlenirken beklenmeyen bir hata oluştu.")
        result = None

    if result:
        warnings.extend(result["warnings"])
        answer_key = json.loads(exam_def["answer_key_json"] or "{}")
        graded_questions, summary = _grade_omr_questions(result["questions"], answer_key)

        student_id, paper_id, match_status, match_warnings = _omr_match_student(
            db, org_id, exam_def_id, result["match_status"], result["paper_token"])
        warnings.extend(match_warnings)

        pq = {"questions": graded_questions, "summary": summary}
        if not result.get("fiducials_ok", True):
            # kose kareleri dogrulanamadi - okuma egik olabilir; toplu/otomatik
            # onaya girmez (bkz. _omr_scan_is_clean)
            pq["cornersUncertain"] = True
        per_question_payload = json.dumps(pq, ensure_ascii=False)

    pipeline_ms = round((time.perf_counter() - t_pipeline) * 1000)

    # Ayni kagit (QR ile taninan paper_id) zaten okunmus ve reddedilmemisse
    # yeni kayit ACILMAZ - kamera ayni kagidi kadrajda tutarken art arda
    # cekim yapabiliyor (2026-09-19'da staging'de 1-2 sn icinde 4 kayit).
    # Reddedilmis (Sil) tarama varsa yeniden okumaya izin verilir.
    dup_card = _omr_duplicate_card(db, org_id, paper_id, image_path, pipeline_ms, pdf_page_count)
    if dup_card:
        return jsonify(dup_card), 200

    now = datetime.now().isoformat()
    cur = db.execute(
        "INSERT INTO omr_scans (paper_id, exam_definition_id, organization_id, student_id, match_status, "
        "image_path, per_question_json, status, created_by, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (paper_id, exam_def_id, org_id, student_id, match_status, filename, per_question_payload,
         "needs_review", session["user_id"], now, now),
    )
    db.commit()
    log_audit(db, "OMR_SCAN_UPLOADED", resource_type="omr_scan", resource_id=cur.lastrowid)
    new_scan = db.execute("SELECT * FROM omr_scans WHERE id = ?", (cur.lastrowid,)).fetchone()
    card = _omr_scan_card(db, new_scan, warnings, duplicate=False, processing_ms=pipeline_ms)
    if pdf_page_count:
        card["pageCount"] = pdf_page_count
    return jsonify(card), 201


# ============================================================
# API: Öğretmen - Optik Okuma (Faz 4: inceleme/onay)
# ============================================================

def _get_owned_omr_scan(db, scan_id, org_id):
    return db.execute(
        "SELECT * FROM omr_scans WHERE id = ? AND organization_id = ?", (scan_id, org_id)
    ).fetchone()


@app.route("/api/teacher/omr/exams/<int:exam_def_id>/scans")
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_list_scans(exam_def_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    exam_def = db.execute(
        "SELECT id FROM omr_exam_definitions WHERE id = ? AND organization_id = ?",
        (exam_def_id, org_id),
    ).fetchone()
    if not exam_def:
        return jsonify({"error": "Test tanımı bulunamadı."}), 404

    rows = db.execute(
        "SELECT sc.id, sc.match_status, sc.status, sc.student_id, sc.created_at, sc.per_question_json, "
        "st.first_name, st.last_name, st.school_number, st.class_name "
        "FROM omr_scans sc LEFT JOIN students st ON st.id = sc.student_id "
        "WHERE sc.exam_definition_id = ? AND sc.organization_id = ? ORDER BY sc.created_at DESC",
        (exam_def_id, org_id),
    ).fetchall()
    printed_count = db.execute(
        "SELECT COUNT(*) c FROM omr_papers WHERE exam_definition_id = ? AND organization_id = ?",
        (exam_def_id, org_id),
    ).fetchone()["c"]
    scans = []
    for r in rows:
        d = dict(r)
        pq = d.pop("per_question_json", None)
        d["flagged"], d["cornersUncertain"] = None, False
        try:
            if pq:
                pqd = json.loads(pq)
                d["flagged"] = (pqd.get("summary") or {}).get("flagged")
                d["cornersUncertain"] = bool(pqd.get("cornersUncertain"))
        except (ValueError, TypeError):
            pass
        scans.append(d)
    return jsonify({"scans": scans, "printedCount": printed_count})


@app.route("/api/teacher/omr/scans/<int:scan_id>")
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_get_scan(scan_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    scan = _get_owned_omr_scan(db, scan_id, org_id)
    if not scan:
        return jsonify({"error": "Tarama bulunamadı."}), 404
    exam_def = db.execute(
        "SELECT title, question_count, answer_key_json, form_template FROM omr_exam_definitions WHERE id = ?",
        (scan["exam_definition_id"],),
    ).fetchone()
    student = None
    if scan["student_id"]:
        srow = db.execute(
            "SELECT id, first_name, last_name, school_number, class_name FROM students WHERE id = ?",
            (scan["student_id"],),
        ).fetchone()
        student = dict(srow) if srow else None
    result = dict(scan)
    result["perQuestion"] = json.loads(result.pop("per_question_json") or "null")
    result["examTitle"] = exam_def["title"] if exam_def else None
    # "Duzenle" ekrani cevaplari kagidin kendi yerlesimi uzerinde cizer
    # (js/teacher/omrGeometry.js sablonu). imageKind: istemci-tarafi motorun
    # gonderdigi onizleme (.png) DUZELTILMIS tam kagittir - sablon
    # koordinatlariyla birebir ortusur, cevaplar ustune cizilebilir; eski
    # sunucu-tarafi yuklemelerin (.jpg/.pdf) ham fotografi ortusmez.
    result["formTemplate"] = (exam_def["form_template"] if exam_def else None) or "compact"
    result["questionCount"] = exam_def["question_count"] if exam_def else None
    image_path = scan["image_path"] or ""
    result["imageKind"] = "rectified" if image_path.endswith(".png") else ("photo" if image_path else None)
    result["student"] = student
    # Kamera ekranindaki sonuc karti (js/teacher/omrScan.js) "Duzenle"den
    # donunce kartini yukleme yanitiyla AYNI sekilde bu alandan yeniler.
    result["card"] = _omr_scan_card(db, scan, [], False)
    return jsonify(result)


_OMR_VALID_ANSWERS = ("A", "B", "C", "D", None)
_OMR_VALID_STATUSES = ("single", "blank", "multi", "ambiguous")


@app.route("/api/teacher/omr/scans/client-decoded", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_client_decoded_scan():
    """edupusula-omr-motoru-prompt.md mimarisi: perspektif duzeltme, QR
    cozme ve balon okumanin TAMAMI artik tarayicida (OpenCV.js/WASM, bkz.
    js/teacher/omrWorker.js) yapiliyor - bu uc yalnizca istemcinin HAM
    okumasini (hangi sikkin isaretlendigi/bos/cift oldugu) kabul eder.
    NOT (guvenlik): istemciden 'dogru/yanlis' (grading) ASLA kabul edilmez -
    notlandirma HER ZAMAN sunucudaki answer_key_json ile, ayni
    _grade_omr_questions() fonksiyonuyla yeniden hesaplanir (multipart
    yukleme uc noktasiyla BIREBIR ayni guven modeli). Ham fotograf bu ucun
    govdesinde YOKTUR - yalnizca dusuk guvenli/supheli sonuclarda istemci
    kucuk bir onizleme (previewImage, base64) ekleyebilir, o da opsiyoneldir."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    data = request.get_json(silent=True) or {}
    exam_def_id = data.get("examDefinitionId")
    if not isinstance(exam_def_id, int):
        return jsonify({"error": "Test tanımı belirtilmedi."}), 400
    exam_def = db.execute(
        "SELECT id, question_count, answer_key_json FROM omr_exam_definitions "
        "WHERE id = ? AND organization_id = ?",
        (exam_def_id, org_id),
    ).fetchone()
    if not exam_def:
        return jsonify({"error": "Test tanımı bulunamadı."}), 404

    client_questions = data.get("questions")
    if not isinstance(client_questions, list) or not client_questions:
        return jsonify({"error": "Okuma verisi eksik."}), 400
    raw_questions = []
    seen_numbers = set()
    for q in client_questions:
        if not isinstance(q, dict):
            return jsonify({"error": "Geçersiz okuma verisi."}), 400
        q_no = q.get("question")
        answer = q.get("answer")
        status = q.get("status")
        if (not isinstance(q_no, int) or not (1 <= q_no <= exam_def["question_count"])
                or answer not in _OMR_VALID_ANSWERS or status not in _OMR_VALID_STATUSES
                or q_no in seen_numbers):
            return jsonify({"error": "Geçersiz okuma verisi."}), 400
        seen_numbers.add(q_no)
        raw_questions.append({"question": q_no, "answer": answer, "status": status})
    if len(raw_questions) != exam_def["question_count"]:
        return jsonify({"error": "Tüm soruların okuma verisi gönderilmeli."}), 400

    match_status = data.get("matchStatus") if data.get("matchStatus") == "matched_qr" else "unmatched"
    paper_token = (data.get("paperToken") or "").strip() or None
    client_warnings = data.get("warnings") if isinstance(data.get("warnings"), list) else []
    warnings = [str(w) for w in client_warnings][:10]

    student_id, paper_id, match_status, match_warnings = _omr_match_student(
        db, org_id, exam_def_id, match_status, paper_token)
    warnings.extend(match_warnings)

    answer_key = json.loads(exam_def["answer_key_json"] or "{}")
    graded_questions, summary = _grade_omr_questions(raw_questions, answer_key)
    pq = {"questions": graded_questions, "summary": summary}
    diag = _omr_sanitize_diag(data.get("diag"))
    if diag:
        pq["diag"] = diag
    per_question_payload = json.dumps(pq, ensure_ascii=False)

    t0 = time.perf_counter()
    dup_card = _omr_duplicate_card(db, org_id, paper_id, None, 0)
    if dup_card:
        return jsonify(dup_card), 200

    # Onizleme goruntusu opsiyonel - yalnizca supheli/dusuk guvenli sonuclar
    # icin istemci gonderirse kaydedilir (bkz. fonksiyon docstring'i).
    filename = ""
    preview_b64 = data.get("previewImage")
    if preview_b64 and isinstance(preview_b64, str):
        try:
            if "," in preview_b64:
                preview_b64 = preview_b64.split(",", 1)[1]
            preview_bytes = base64.b64decode(preview_b64, validate=True)
            if len(preview_bytes) <= 2 * 1024 * 1024 and preview_bytes[:8] == b"\x89PNG\r\n\x1a\n":
                os.makedirs(OMR_SCANS_DIR, exist_ok=True)
                filename = f"{secrets.token_hex(16)}.png"
                with open(os.path.join(OMR_SCANS_DIR, filename), "wb") as f:
                    f.write(preview_bytes)
        except Exception:
            filename = ""

    now = datetime.now().isoformat()
    cur = db.execute(
        "INSERT INTO omr_scans (paper_id, exam_definition_id, organization_id, student_id, match_status, "
        "image_path, per_question_json, status, created_by, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (paper_id, exam_def_id, org_id, student_id, match_status, filename, per_question_payload,
         "needs_review", session["user_id"], now, now),
    )
    db.commit()
    log_audit(db, "OMR_SCAN_UPLOADED", resource_type="omr_scan", resource_id=cur.lastrowid)
    new_scan = db.execute("SELECT * FROM omr_scans WHERE id = ?", (cur.lastrowid,)).fetchone()
    pipeline_ms = round((time.perf_counter() - t0) * 1000)
    card = _omr_scan_card(db, new_scan, warnings, duplicate=False, processing_ms=pipeline_ms)
    return jsonify(card), 201


@app.route("/api/teacher/omr/scans/<int:scan_id>/image")
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_scan_image(scan_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    scan = _get_owned_omr_scan(db, scan_id, org_id)
    if not scan:
        return jsonify({"error": "Tarama bulunamadı."}), 404
    if not scan["image_path"]:
        # Istemci tarafinda (WASM/tarayici) degerlendirilmis, guvenli-net bir
        # sonuc - ham goruntu sunucuya hic gonderilmedi (bkz.
        # edupusula-omr-motoru-prompt.md: "ham goruntu sunucuya gitmiyor").
        return jsonify({"error": "Bu tarama tarayıcıda değerlendirildi; sunucuda görüntüsü yok."}), 404
    return send_from_directory(OMR_SCANS_DIR, scan["image_path"])


@app.route("/api/teacher/omr/scans/<int:scan_id>/assign", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_assign_scan(scan_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    scan = _get_owned_omr_scan(db, scan_id, org_id)
    if not scan:
        return jsonify({"error": "Tarama bulunamadı."}), 404
    if scan["status"] != "needs_review":
        return jsonify({"error": "Bu tarama zaten onaylanmış/reddedilmiş."}), 409

    data = request.get_json(silent=True) or {}
    student_id = data.get("studentId")
    student = db.execute(
        "SELECT id FROM students WHERE id = ? AND organization_id = ?", (student_id, org_id)
    ).fetchone()
    if not student:
        return jsonify({"error": "Öğrenci bulunamadı."}), 404

    db.execute(
        "UPDATE omr_scans SET student_id = ?, match_status = 'manual', updated_at = ? WHERE id = ?",
        (student_id, datetime.now().isoformat(), scan_id),
    )
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/teacher/omr/scans/<int:scan_id>/corrections", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_correct_scan(scan_id):
    """Supheli (cift-isaret/belirsiz) ya da yanlis okunmus tek tek sorulari
    ogretmenin elle duzeltmesi icin - bkz. spesifikasyon bolum 4.8."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    scan = _get_owned_omr_scan(db, scan_id, org_id)
    if not scan:
        return jsonify({"error": "Tarama bulunamadı."}), 404
    if scan["status"] != "needs_review":
        return jsonify({"error": "Bu tarama zaten onaylanmış/reddedilmiş."}), 409
    if not scan["per_question_json"]:
        return jsonify({"error": "Bu tarama için okunmuş soru verisi yok."}), 400

    data = request.get_json(silent=True) or {}
    corrections = data.get("corrections")
    if not isinstance(corrections, dict):
        return jsonify({"error": "Geçersiz düzeltme verisi."}), 400

    exam_def = db.execute(
        "SELECT answer_key_json FROM omr_exam_definitions WHERE id = ?",
        (scan["exam_definition_id"],),
    ).fetchone()
    answer_key = json.loads(exam_def["answer_key_json"] or "{}")

    payload = json.loads(scan["per_question_json"])
    by_number = {str(q["question"]): q for q in payload["questions"]}
    for q_no, ans in corrections.items():
        if ans not in ("A", "B", "C", "D", None):
            return jsonify({"error": f"{q_no}. soru için geçersiz cevap."}), 400
        q = by_number.get(str(q_no))
        if not q:
            continue
        q["answer"] = ans
        q["status"] = "single" if ans else "blank"
        q["outcome"] = "blank" if not ans else ("correct" if ans == answer_key.get(str(q_no)) else "wrong")

    correct = sum(1 for q in payload["questions"] if q["outcome"] == "correct")
    wrong = sum(1 for q in payload["questions"] if q["outcome"] == "wrong")
    blank = sum(1 for q in payload["questions"] if q["outcome"] == "blank")
    flagged = sum(1 for q in payload["questions"] if q["outcome"] in ("multi", "ambiguous"))
    payload["summary"] = {"correct": correct, "wrong": wrong, "blank": blank, "flagged": flagged}

    db.execute(
        "UPDATE omr_scans SET per_question_json = ?, updated_at = ? WHERE id = ?",
        (json.dumps(payload, ensure_ascii=False), datetime.now().isoformat(), scan_id),
    )
    db.commit()
    return jsonify({"ok": True, "summary": payload["summary"]})


@app.route("/api/teacher/omr/scans/<int:scan_id>/reject", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_reject_scan(scan_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    scan = _get_owned_omr_scan(db, scan_id, org_id)
    if not scan:
        return jsonify({"error": "Tarama bulunamadı."}), 404
    if scan["status"] != "needs_review":
        return jsonify({"error": "Bu tarama zaten onaylanmış/reddedilmiş."}), 409
    db.execute(
        "UPDATE omr_scans SET status = 'rejected', reviewed_by = ?, updated_at = ? WHERE id = ?",
        (session["user_id"], datetime.now().isoformat(), scan_id),
    )
    db.commit()
    log_audit(db, "OMR_SCAN_REJECTED", resource_type="omr_scan", resource_id=scan_id)
    return jsonify({"ok": True})


class _OmrApproveError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message, self.status = message, status


def _omr_approve_scan_core(db, scan, org_id):
    """Tek bir needs_review taramayi onaylar: ozet dogru/yanlis/bos/net mevcut
    results tablosuna (sanki siradan bir deneme sonucuymus gibi) yazilir -
    boylece mevcut Raporlar/analiz ekranlari bunu otomatik gosterir.
    per_question_json (soru-bazli detay) omr_scans'te kalir. COMMIT ETMEZ.
    Doner (result_id, net); onaylanamazsa _OmrApproveError."""
    if scan["status"] != "needs_review":
        raise _OmrApproveError("Bu tarama zaten onaylanmış/reddedilmiş.", 409)
    if not scan["student_id"]:
        raise _OmrApproveError("Onaylamadan önce bir öğrenci atayın.")
    if not scan["per_question_json"]:
        raise _OmrApproveError("Bu tarama için okunmuş soru verisi yok.")

    exam_def = db.execute(
        "SELECT exam_id, subject_id FROM omr_exam_definitions WHERE id = ?",
        (scan["exam_definition_id"],),
    ).fetchone()
    if not exam_def or not exam_def["exam_id"]:
        raise _OmrApproveError("Bu teste bağlı bir deneme kaydı bulunamadı.", 500)

    subject_row = db.execute("SELECT code FROM subjects WHERE id = ?", (exam_def["subject_id"],)).fetchone()
    # "optik_genel" fallback'i api_teacher_omr_create_exam'daki topicMap
    # anahtariyla BIREBIR AYNI olmali (subject_id secilmemis testler icin) -
    # aksi halde build_question_stats bu dersi topicMap'te hic bulamaz ve
    # Konu & Kazanim Analizi sekmesi sessizce bos kalir.
    subject_key = subject_row["code"] if subject_row else "optik_genel"

    payload = json.loads(scan["per_question_json"])
    summary = payload["summary"]
    correct, wrong, blank = summary["correct"], summary["wrong"], summary["blank"] + summary["flagged"]
    net = _omr_net(correct, wrong)

    # Ogrenci detay modalinin Konu & Kazanim Analizi / Basari Pusulasi /
    # Hata Hafizasi sekmelerinin (server.py build_question_stats vb.)
    # okudugu D/Y/B kodlu soru-soru cevap dizisi - "multi"/"ambiguous"
    # yukaridaki aggregate blank hesabiyla TUTARLI olacak sekilde "B"ye
    # esleniyor.
    _outcome_to_code = {"correct": "D", "wrong": "Y", "blank": "B", "multi": "B", "ambiguous": "B"}
    answers = [_outcome_to_code[q["outcome"]] for q in payload["questions"]]

    exam_id = exam_def["exam_id"]
    existing = db.execute(
        "SELECT id, source FROM results WHERE student_id = ? AND exam_id = ?",
        (scan["student_id"], exam_id),
    ).fetchone()
    if existing and existing["source"] == "browser_sync":
        raise _OmrApproveError("Bu öğrenci/deneme için okulun kendi verisinden zaten bir sonuç var.", 409)

    subjects_payload = {subject_key: {"correct": correct, "wrong": wrong, "blank": blank, "net": net, "answers": answers}}
    result_payload = {"studentId": scan["student_id"], "examId": exam_id, "subjects": subjects_payload}
    if existing:
        result_id = existing["id"]
        result_payload["id"] = result_id
        db.execute("UPDATE results SET data_json = ? WHERE id = ?",
                   (json.dumps(result_payload, ensure_ascii=False), result_id))
    else:
        result_id = _platform_admin_next_id(db, "results", org_id)
        result_payload["id"] = result_id
        db.execute(
            "INSERT INTO results (id, organization_id, student_id, exam_id, data_json, source) "
            "VALUES (?,?,?,?,?,'omr_scan')",
            (result_id, org_id, scan["student_id"], exam_id, json.dumps(result_payload, ensure_ascii=False)),
        )

    db.execute(
        "UPDATE omr_scans SET status = 'approved', reviewed_by = ?, updated_at = ? WHERE id = ?",
        (session["user_id"], datetime.now().isoformat(), scan["id"]),
    )
    return result_id, net


def _omr_scan_is_clean(scan):
    """Toplu/otomatik onaya uygun mu: ogrenci atanmis, okunmus, supheli
    (cift isaret/belirsiz) sorusu YOK."""
    if scan["status"] != "needs_review" or not scan["student_id"] or not scan["per_question_json"]:
        return False
    try:
        payload = json.loads(scan["per_question_json"])
    except (ValueError, TypeError):
        return False
    if payload.get("cornersUncertain"):
        return False
    return (payload.get("summary") or {}).get("flagged", 1) == 0


@app.route("/api/teacher/omr/scans/<int:scan_id>/approve", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_approve_scan(scan_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    scan = _get_owned_omr_scan(db, scan_id, org_id)
    if not scan:
        return jsonify({"error": "Tarama bulunamadı."}), 404
    try:
        result_id, net = _omr_approve_scan_core(db, scan, org_id)
    except _OmrApproveError as e:
        return jsonify({"error": e.message}), e.status
    db.commit()
    log_audit(db, "OMR_SCAN_APPROVED", resource_type="omr_scan", resource_id=scan_id)
    return jsonify({"ok": True, "resultId": result_id, "net": net})


@app.route("/api/teacher/omr/exams/<int:exam_def_id>/approve-clean", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="results.create")
def api_teacher_omr_approve_clean(exam_def_id):
    """Toplu onay (2026-11-06 ogretmen geri bildirimi: "onaylari sonradan
    verirken cok ugrasiyorsun"): bu testin ogrencisi atanmis ve supheli
    sorusu OLMAYAN tum bekleyen taramalarini tek seferde onaylar. Supheli/
    eslesmemis olanlar dokunulmadan kalir. Govde opsiyonel {scanIds:[...]} -
    verilirse sadece o taramalar (ör. kamera otomatik onayi tek tarama icin)."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    exam_def = db.execute(
        "SELECT id FROM omr_exam_definitions WHERE id = ? AND organization_id = ?",
        (exam_def_id, org_id),
    ).fetchone()
    if not exam_def:
        return jsonify({"error": "Test tanımı bulunamadı."}), 404
    data = request.get_json(silent=True) or {}
    only_ids = data.get("scanIds")
    only = {i for i in only_ids if isinstance(i, int)} if isinstance(only_ids, list) else None

    rows = db.execute(
        "SELECT * FROM omr_scans WHERE exam_definition_id = ? AND organization_id = ? "
        "AND status = 'needs_review' ORDER BY id",
        (exam_def_id, org_id),
    ).fetchall()
    approved, errors = [], []
    skipped = {"flagged": 0, "noStudent": 0, "error": 0}
    for scan in rows:
        if only is not None and scan["id"] not in only:
            continue
        if not _omr_scan_is_clean(scan):
            skipped["noStudent" if not scan["student_id"] else "flagged"] += 1
            continue
        try:
            _rid, net = _omr_approve_scan_core(db, scan, org_id)
            approved.append({"scanId": scan["id"], "net": net})
        except _OmrApproveError as e:
            skipped["error"] += 1
            errors.append({"scanId": scan["id"], "error": e.message})
    db.commit()
    for a in approved:
        log_audit(db, "OMR_SCAN_APPROVED", resource_type="omr_scan", resource_id=a["scanId"])
    return jsonify({"ok": True, "approved": approved, "skipped": skipped, "errors": errors[:20]})


# ============================================================
# API: Admin - kullanıcı (öğretmen/veli) yönetimi
# ============================================================

@app.route("/api/admin/users", methods=["GET"])
@login_required(role=("admin", "teacher", "super_admin"), permission="users.manage")
def api_admin_list_users():
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    rows = db.execute(
        "SELECT id, username, role, display_name, class_name, student_id, active, subject, "
        "homeroom_class_name FROM users "
        "WHERE role NOT IN ('admin', 'super_admin') AND organization_id = ? ORDER BY role, username",
        (org_id,),
    ).fetchall()
    # 2026-11-10: 1200+ ogrenci hesapli okulda satir basina sorgu yerine
    # ogrenci/veli adlari tek seferde alinir.
    name_by_sid = {
        s["id"]: f'{s["first_name"] or ""} {s["last_name"] or ""}'.strip()
        for s in db.execute("SELECT id, first_name, last_name FROM students WHERE organization_id = ?", (org_id,))
    }
    children_by_parent = {}
    for ps in db.execute(
        "SELECT ps.parent_user_id, s.first_name, s.last_name FROM parent_students ps "
        "JOIN students s ON s.id = ps.student_id JOIN users u ON u.id = ps.parent_user_id "
        "WHERE u.organization_id = ? ORDER BY s.last_name, s.first_name",
        (org_id,),
    ):
        children_by_parent.setdefault(ps["parent_user_id"], []).append(
            f'{ps["first_name"] or ""} {ps["last_name"] or ""}'.strip())
    out = []
    for r in rows:
        student_names = []
        if r["role"] == "student" and r["student_id"]:
            if r["student_id"] in name_by_sid:
                student_names = [name_by_sid[r["student_id"]]]
            else:  # baska okulda kayitli eski bir baglanti olabilir
                st = db.execute("SELECT first_name, last_name FROM students WHERE id = ?",
                                (r["student_id"],)).fetchone()
                if st:
                    student_names = [f'{st["first_name"]} {st["last_name"]}'.strip()]
        elif r["role"] == "parent":
            student_names = children_by_parent.get(r["id"], [])
        out.append({
            "id": r["id"], "username": r["username"], "role": r["role"],
            "displayName": r["display_name"],
            "className": teacher_class_display(r["class_name"]) if r["role"] == "teacher" else r["class_name"],
            "studentId": r["student_id"], "studentName": ", ".join(student_names) or None,
            "active": bool(r["active"]),
            "isDelegate": r["role"] == "teacher" and has_permission(db, r["id"], "users.manage"),
            "isCoordinator": r["role"] == "teacher" and _has_v2_role(db, r["id"], "COORDINATOR"),
            "subject": r["subject"] if r["role"] == "teacher" else None,
            "classList": (teacher_class_list(r["class_name"]) if teacher_class_list(r["class_name"]) is not None else "*") if r["role"] == "teacher" else None,
            "subjectKey": branch_subject_key(r["subject"]) if r["role"] == "teacher" else None,
            "homeroomClassName": r["homeroom_class_name"] if r["role"] == "teacher" else None,
        })
    return jsonify(out)


@app.route("/api/admin/students", methods=["GET"])
# İzin bilerek "students.view" değil "users.manage" - TEACHER v2 rolünde
# zaten students.view var (kendi paneli için), o izni burada da kabul
# etseydik yetki devri olmayan HER öğretmen bu admin listesine erişirdi.
# Bu uç sadece js/adminUsers.js'in hesap-oluşturma dropdown'ı için var.
@login_required(role=("admin", "teacher", "super_admin"), permission="users.manage")
def api_admin_students_list():
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    rows = db.execute(
        "SELECT id, first_name, last_name, class_name, school_number FROM students "
        "WHERE organization_id = ? ORDER BY class_name, last_name",
        (org_id,),
    ).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/admin/users", methods=["POST"])
@login_required(role=("admin", "teacher", "super_admin"), permission="users.manage")
def api_admin_create_user():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    role = data.get("role")
    display_name = (data.get("displayName") or "").strip() or username
    class_name = (data.get("className") or "").strip() or None
    student_id = data.get("studentId") or None
    student_ids = [int(x) for x in (data.get("studentIds") or []) if x]
    subject = (data.get("subject") or "").strip() or None
    homeroom_class_name = (data.get("homeroomClassName") or "").strip() or None

    if not username or not password or role not in ("teacher", "parent", "student"):
        return jsonify({"error": "Kullanıcı adı, şifre ve geçerli bir rol (teacher/parent/student) gerekli."}), 400
    if role == "teacher" and not class_name:
        return jsonify({"error": "Öğretmen hesabı için sınıf adı gerekli (örn: 8/A)."}), 400
    if role == "parent" and not student_ids:
        return jsonify({"error": "Veli hesabı için en az bir öğrenci seçilmeli."}), 400
    if role == "student" and not student_id:
        return jsonify({"error": "Öğrenci hesabı için bir öğrenci kaydı seçilmeli."}), 400

    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    existing = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    if existing:
        return jsonify({"error": "Bu kullanıcı adı zaten kullanılıyor."}), 400

    # IDOR koruması: secilen ogrenci kayitlarinin gercekten bu okula ait
    # oldugunu dogrula - aksi halde bir admin (id'yi tahmin ederek) baska
    # bir okulun ogrencisine veli/ogrenci hesabi baglayabilirdi.
    ids_to_check = list(student_ids) + ([student_id] if student_id else [])
    if ids_to_check:
        placeholders = ",".join("?" * len(ids_to_check))
        owned_count = db.execute(
            f"SELECT COUNT(*) FROM students WHERE id IN ({placeholders}) AND organization_id = ?",
            (*ids_to_check, org_id),
        ).fetchone()[0]
        if owned_count != len(set(ids_to_check)):
            return jsonify({"error": "Seçilen öğrenci kaydı bulunamadı."}), 400

    cur = db.execute(
        "INSERT INTO users (username, password_hash, role, display_name, class_name, "
        "student_id, organization_id, subject, homeroom_class_name, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (username, hash_password(password), role, display_name,
         class_name, student_id if role == "student" else None, org_id,
         subject if role == "teacher" else None,
         homeroom_class_name if role == "teacher" else None, datetime.now().isoformat()),
    )
    if role == "parent":
        new_user_id = cur.lastrowid
        for sid in student_ids:
            db.execute(
                "INSERT OR IGNORE INTO parent_students (parent_user_id, student_id) VALUES (?,?)",
                (new_user_id, sid),
            )
    else:
        new_user_id = cur.lastrowid
    db.commit()
    _sync_new_users(db, [new_user_id])
    log_audit(db, "USER_CREATED", resource_type="user", resource_id=new_user_id)
    return jsonify({"ok": True})


@app.route("/api/admin/users/<int:user_id>", methods=["DELETE"])
@login_required(role=("admin", "super_admin"), permission="users.manage")
def api_admin_delete_user(user_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    db.execute(
        "DELETE FROM users WHERE id = ? AND role NOT IN ('admin', 'super_admin') AND organization_id = ?",
        (user_id, org_id),
    )
    db.commit()
    log_audit(db, "USER_DELETED", resource_type="user", resource_id=user_id)
    return jsonify({"ok": True})


@app.route("/api/admin/users/<int:user_id>/toggle-active", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="users.manage")
def api_admin_toggle_active(user_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    user = db.execute(
        "SELECT active FROM users WHERE id = ? AND role NOT IN ('admin', 'super_admin') AND organization_id = ?",
        (user_id, org_id),
    ).fetchone()
    if not user:
        return jsonify({"error": "Kullanıcı bulunamadı."}), 404
    new_active = 0 if user["active"] else 1
    db.execute("UPDATE users SET active = ? WHERE id = ?", (new_active, user_id))
    db.commit()
    log_audit(db, "USER_STATUS_CHANGED", resource_type="user", resource_id=user_id)
    return jsonify({"ok": True, "active": bool(new_active)})


@app.route("/api/admin/users/<int:user_id>/password", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="users.manage")
def api_admin_reset_password(user_id):
    data = request.get_json(silent=True) or {}
    new_password = data.get("password") or ""
    if len(new_password) < 4:
        return jsonify({"error": "Şifre en az 4 karakter olmalı."}), 400
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ? AND role NOT IN ('admin', 'super_admin') AND organization_id = ?",
        (hash_password(new_password), user_id, org_id),
    )
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/admin/users/<int:user_id>/delegate", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="users.manage")
def api_admin_set_delegate(user_id):
    """Okul admini (ya da bir okula girmis super_admin) kendi
    ogretmenlerinden birine hesap ekleme/listeleme yetkisi verir/geri alir -
    bir delege kendini/baskasini yetkilendiremez (role listesi delege'nin
    kendi 'teacher' rolunu icermiyor)."""
    data = request.get_json(silent=True) or {}
    grant = bool(data.get("grant"))

    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    target = db.execute(
        "SELECT id FROM users WHERE id = ? AND role = 'teacher' AND organization_id = ?",
        (user_id, org_id),
    ).fetchone()
    if not target:
        return jsonify({"error": "Öğretmen bulunamadı."}), 404

    role_row = db.execute("SELECT id FROM roles WHERE name = 'SCHOOL_ADMIN_DELEGATE'").fetchone()
    if not role_row:
        # run_v2_migration henuz hic calismamis olabilir (cok erken bir
        # cagiri) - once onu calistirip rolun var oldugundan emin ol.
        run_v2_migration(db)
        role_row = db.execute("SELECT id FROM roles WHERE name = 'SCHOOL_ADMIN_DELEGATE'").fetchone()

    if grant:
        db.execute(
            "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?,?)",
            (user_id, role_row["id"]),
        )
    else:
        db.execute(
            "DELETE FROM user_roles WHERE user_id = ? AND role_id = ?",
            (user_id, role_row["id"]),
        )
    db.commit()
    log_audit(db, "DELEGATE_GRANTED" if grant else "DELEGATE_REVOKED",
              resource_type="user", resource_id=user_id)
    return jsonify({"ok": True, "isDelegate": grant})


@app.route("/api/admin/users/<int:user_id>/coordinator", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="users.manage")
def api_admin_set_coordinator(user_id):
    """Okul admini bir ogretmeni Koordinator yapar/kaldirir (mudur, mudur yrd.,
    rehber ogretmen): okulun TUM siniflarini SALT OKUNUR gorur - ogretmen
    paneline "Okul Geneli" sayfasi eklenir. Islem yetkileri (odev/mesaj)
    kendi atanmis siniflariyla sinirli kalir (bkz. get_viewable_student_ids)."""
    data = request.get_json(silent=True) or {}
    grant = bool(data.get("grant"))
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    target = db.execute(
        "SELECT id FROM users WHERE id = ? AND role = 'teacher' AND organization_id = ?",
        (user_id, org_id),
    ).fetchone()
    if not target:
        return jsonify({"error": "Öğretmen bulunamadı."}), 404
    role_row = db.execute("SELECT id FROM roles WHERE name = 'COORDINATOR'").fetchone()
    if not role_row:
        run_v2_migration(db)
        role_row = db.execute("SELECT id FROM roles WHERE name = 'COORDINATOR'").fetchone()
    if grant:
        db.execute("INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?,?)", (user_id, role_row["id"]))
    else:
        db.execute("DELETE FROM user_roles WHERE user_id = ? AND role_id = ?", (user_id, role_row["id"]))
    db.commit()
    log_audit(db, "COORDINATOR_GRANTED" if grant else "COORDINATOR_REVOKED", resource_type="user", resource_id=user_id)
    return jsonify({"ok": True, "isCoordinator": grant})


@app.route("/api/admin/class-names", methods=["GET"])
@login_required(role=("admin", "super_admin"), permission="users.manage")
def api_admin_class_names():
    """Okulun ogrenci listesindeki sinif adlari + brans secenekleri (ogretmen
    'Brans / Siniflar' duzenleme penceresi icin)."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    names = sorted({r[0] for r in db.execute(
        "SELECT DISTINCT class_name FROM students WHERE organization_id = ? AND class_name IS NOT NULL AND TRIM(class_name) != ''",
        (org_id,),
    )}, key=_class_sort_key)
    return jsonify({"classNames": names, "branches": TEACHER_BRANCHES})


@app.route("/api/admin/users/<int:user_id>/teaching", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="users.manage")
def api_admin_set_teaching(user_id):
    """Ogretmenin bransini ve girdigi siniflari duzenler (Faz 2). Daha once
    ikisi de yalnizca hesap acilirken girilebiliyordu. classes: sinif adlari
    listesi ya da "*" (tum siniflar). Degisiklik ogretmenin bir sonraki API
    isteginde gecerli olur (bkz. _refresh_teacher_scope)."""
    data = request.get_json(silent=True) or {}
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    target = db.execute(
        "SELECT id FROM users WHERE id = ? AND role = 'teacher' AND organization_id = ?", (user_id, org_id)
    ).fetchone()
    if not target:
        return jsonify({"error": "Öğretmen bulunamadı."}), 404

    subject = (data.get("subject") or "").strip()
    if subject and subject not in TEACHER_BRANCHES:
        return jsonify({"error": "Geçersiz branş."}), 400
    classes = data.get("classes")
    if classes == "*":
        class_value = "*"
    elif isinstance(classes, list):
        valid = {r[0] for r in db.execute(
            "SELECT DISTINCT class_name FROM students WHERE organization_id = ?", (org_id,)
        )}
        cleaned = []
        for c in classes:
            c = (c or "").strip()
            if not c:
                continue
            if c not in valid:
                return jsonify({"error": f"'{c}' bu okulun sınıf listesinde yok."}), 400
            if c not in cleaned:
                cleaned.append(c)
        if not cleaned:
            return jsonify({"error": "En az bir sınıf seçin (ya da tüm sınıflar)."}), 400
        class_value = ",".join(sorted(cleaned, key=_class_sort_key))
    else:
        return jsonify({"error": "Sınıflar gerekli."}), 400

    db.execute("UPDATE users SET subject = ?, class_name = ? WHERE id = ?", (subject or None, class_value, user_id))
    db.commit()
    log_audit(db, "TEACHER_TEACHING_UPDATED", resource_type="user", resource_id=user_id)
    return jsonify({"ok": True, "subject": subject or None, "className": teacher_class_display(class_value)})


@app.route("/api/admin/users/<int:user_id>/homeroom", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="users.manage")
def api_admin_set_homeroom(user_id):
    """Bir öğretmeni bir sınıfın "sınıf öğretmeni" (homeroom) yapar/kaldırır
    (bkz. Faz 2 planı, users.homeroom_class_name). className boş/None
    gönderilirse sınıf öğretmenliği kaldırılır (idempotent)."""
    data = request.get_json(silent=True) or {}
    class_name = (data.get("className") or "").strip() or None

    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    target = db.execute(
        "SELECT id FROM users WHERE id = ? AND role = 'teacher' AND organization_id = ?",
        (user_id, org_id),
    ).fetchone()
    if not target:
        return jsonify({"error": "Öğretmen bulunamadı."}), 404

    db.execute("UPDATE users SET homeroom_class_name = ? WHERE id = ?", (class_name, user_id))
    db.commit()
    log_audit(db, "HOMEROOM_CLASS_SET" if class_name else "HOMEROOM_CLASS_CLEARED",
              resource_type="user", resource_id=user_id)
    return jsonify({"ok": True, "homeroomClassName": class_name})


import re as _re

_USERNAME_RE = _re.compile(r"^[A-Za-z0-9._-]{3,30}$")


@app.route("/api/me/credentials", methods=["POST"])
@login_required()
def api_change_own_credentials():
    """Sifre (ve istege bagli kullanici adi) degistirme - gecici sifreyle giren
    ogrencinin ilk giris adimi. Basarili olunca zorunlu-degistirme bayragi kalkar."""
    data = request.get_json(silent=True) or {}
    current = data.get("currentPassword") or ""
    new_password = data.get("newPassword") or ""
    new_username = (data.get("newUsername") or "").strip()
    if len(new_password) < 6:
        return jsonify({"error": "Yeni şifre en az 6 karakter olmalı."}), 400
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    if not user:
        return jsonify({"error": "Giriş yapmanız gerekiyor."}), 401
    # Zorunlu degistirme adiminda gecici sifre tekrar SORULMAZ: kullanici az
    # once onunla giris yapti (oturum bunu kanitliyor). Tekrar sormak tarayicinin
    # kutuyu kayitli BASKA bir sifreyle otomatik doldurmasina yol aciyordu.
    if not session.get("must_change_password") and not verify_password(user["password_hash"], current)[0]:
        return jsonify({"error": "Mevcut (geçici) şifre yanlış."}), 400
    if verify_password(user["password_hash"], new_password)[0]:
        return jsonify({"error": "Yeni şifre geçici şifreyle aynı olamaz."}), 400
    username = user["username"]
    if new_username and new_username != username:
        if not _USERNAME_RE.match(new_username):
            return jsonify({"error": "Kullanıcı adı 3-30 karakter olmalı; harf, rakam, nokta, tire ve alt çizgi kullanılabilir."}), 400
        clash = db.execute(
            "SELECT id FROM users WHERE lower(username) = lower(?) AND id != ?", (new_username, user["id"])
        ).fetchone()
        if clash:
            return jsonify({"error": "Bu kullanıcı adı başka bir hesapta kullanılıyor. Lütfen farklı bir ad seçin."}), 409
        username = new_username
    db.execute(
        "UPDATE users SET password_hash = ?, username = ?, must_change_password = 0 WHERE id = ?",
        (hash_password(new_password), username, user["id"]),
    )
    db.commit()
    session["must_change_password"] = False
    log_audit(db, "CREDENTIALS_CHANGED", resource_type="user", resource_id=user["id"])
    return jsonify({"ok": True, "username": username})


# ============================================================
# API: Ogrenci hesaplarini toplu ac (kullanici adi = onek + okul no,
# gecici sifre = 4 haneli okul no, ilk giriste zorunlu degistirme)
# ============================================================

def _student_account_credentials(prefix, school_number):
    """(username, temp_password) ya da None (numara rakamdan olusmuyorsa)."""
    raw = str(school_number or "").strip()
    if not raw or raw.upper().startswith("AUTO-"):
        return None
    if raw.endswith(".0"):
        raw = raw[:-2]
    if not raw.isdigit():
        return None
    n = int(raw)
    if n <= 0:
        return None
    return f"{prefix}{n}", f"{n:04d}"


def _clean_prefix(value):
    p = _re.sub(r"[^a-z0-9]", "", (value or "").lower())
    return p if 2 <= len(p) <= 10 else None


@app.route("/api/admin/student-accounts", methods=["GET"])
@login_required(role=("admin", "teacher", "super_admin"), permission="users.manage")
def api_admin_student_accounts_summary():
    """Ozet + hala gecici sifresi gecerli olan hesaplarin giris listesi."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    total_students = db.execute("SELECT COUNT(*) FROM students WHERE organization_id=?", (org_id,)).fetchone()[0]
    accounts = db.execute(
        "SELECT COUNT(*) FROM users WHERE organization_id=? AND role='student'", (org_id,)).fetchone()[0]
    rows = db.execute(
        "SELECT u.username, u.display_name, s.class_name, s.school_number FROM users u "
        "JOIN students s ON s.id = u.student_id "
        "WHERE u.organization_id=? AND u.role='student' AND u.must_change_password=1 "
        "ORDER BY s.class_name, s.school_number+0", (org_id,)).fetchall()
    sheet = []
    for r in rows:
        creds = _student_account_credentials("", r["school_number"])
        sheet.append({
            "className": r["class_name"], "name": r["display_name"], "username": r["username"],
            "tempPassword": creds[1] if creds else "",
        })
    # Hesabi olan ogrencilerin siniflari - "Tum okulu sifirla" bunlari sirayla
    # /student-accounts/reset {className} ile sifirlar (tek dev istek yerine).
    account_classes = [
        {"className": r["class_name"], "count": r["n"]}
        for r in db.execute(
            "SELECT s.class_name, COUNT(*) AS n FROM users u JOIN students s ON s.id = u.student_id "
            "WHERE u.organization_id=? AND u.role='student' GROUP BY s.class_name ORDER BY s.class_name",
            (org_id,)).fetchall()
    ]
    return jsonify({"totalStudents": total_students, "accounts": accounts,
                    "pendingFirstLogin": len(sheet), "sheet": sheet, "accountClasses": account_classes})


@app.route("/api/admin/student-accounts/generate", methods=["POST"])
@login_required(role=("admin", "teacher", "super_admin"), permission="users.manage")
def api_admin_student_accounts_generate():
    """Hesabi olmayan ogrenciler icin hesap acar. dryRun=true ise yalniz
    on izleme dondurur. 2026-11-10: gecici sifreler hafif Argon2 ile
    (hash_temp_password, ~4ms) - butun okul TEK istekte acilir (limit en
    fazla 3000); istemci yine de `remaining` 0 olana kadar tekrar cagirir."""
    data = request.get_json(silent=True) or {}
    prefix = _clean_prefix(data.get("prefix"))
    if not prefix:
        return jsonify({"error": "Okul kodu 2-10 karakter (harf/rakam) olmalı, örn: dho"}), 400
    dry_run = bool(data.get("dryRun"))
    limit = max(1, min(int(data.get("limit") or 3000), 3000))
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    students = db.execute(
        "SELECT id, school_number, first_name, last_name, class_name FROM students "
        "WHERE organization_id=? ORDER BY id", (org_id,)).fetchall()
    has_account = {r[0] for r in db.execute(
        "SELECT student_id FROM users WHERE organization_id=? AND role='student' AND student_id IS NOT NULL",
        (org_id,)).fetchall()}
    taken = {r[0].lower() for r in db.execute("SELECT username FROM users").fetchall()}

    pending, no_number, conflicts = [], [], []
    seen_new = set()
    for s in students:
        if s["id"] in has_account:
            continue
        creds = _student_account_credentials(prefix, s["school_number"])
        label = f'{s["first_name"] or ""} {s["last_name"] or ""}'.strip()
        if not creds:
            no_number.append({"id": s["id"], "name": label, "className": s["class_name"], "schoolNumber": s["school_number"]})
            continue
        uname = creds[0]
        if uname.lower() in taken or uname.lower() in seen_new:
            conflicts.append({"id": s["id"], "name": label, "className": s["class_name"], "username": uname})
            continue
        seen_new.add(uname.lower())
        pending.append((s, uname, creds[1], label))

    # Ayni ad soyadli ogrenciler (uyari amacli - kullanici adlari numaradan geldigi icin cakismaz)
    by_name = {}
    for s in students:
        k = f'{(s["first_name"] or "").strip().lower()} {(s["last_name"] or "").strip().lower()}'.strip()
        if k:
            by_name.setdefault(k, []).append(s)
    same_names = [[{"name": f'{x["first_name"]} {x["last_name"]}', "className": x["class_name"],
                    "schoolNumber": x["school_number"]} for x in grp]
                  for grp in by_name.values() if len(grp) > 1]

    result = {
        "willCreate": len(pending), "alreadyHaveAccount": len(has_account & {s["id"] for s in students}),
        "noValidNumber": no_number, "usernameConflicts": conflicts, "sameNameGroups": same_names,
    }
    if dry_run:
        return jsonify({"ok": True, "dryRun": True, **result})

    batch = pending[:limit]
    created = []
    now = datetime.now().isoformat()
    new_ids = []
    for s, uname, temp_pw, label in batch:
        cur = db.execute(
            "INSERT INTO users (username, password_hash, role, display_name, class_name, student_id, "
            "organization_id, must_change_password, created_at) VALUES (?,?,?,?,?,?,?,1,?)",
            (uname, hash_temp_password(temp_pw), "student", label, s["class_name"], s["id"], org_id, now),
        )
        new_ids.append(cur.lastrowid)
        created.append({"className": s["class_name"], "name": label, "username": uname, "tempPassword": temp_pw})
    db.commit()
    if created:
        _sync_new_users(db, new_ids)
        log_audit(db, "STUDENT_ACCOUNTS_GENERATED", resource_type="organization", resource_id=org_id)
    return jsonify({"ok": True, "created": created, "createdCount": len(created),
                    "remaining": len(pending) - len(batch), **result})


@app.route("/api/admin/student-accounts/reset", methods=["POST"])
@login_required(role=("admin", "teacher", "super_admin"), permission="users.manage")
def api_admin_student_accounts_reset():
    """Sifreyi 4 haneli okul numarasina dondurur ve ilk giriste degistirmeyi
    zorunlu kilar. Body: {userId} ya da {className}."""
    data = request.get_json(silent=True) or {}
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    if data.get("userId"):
        rows = db.execute(
            "SELECT u.id, s.school_number FROM users u JOIN students s ON s.id=u.student_id "
            "WHERE u.id=? AND u.organization_id=? AND u.role='student'", (int(data["userId"]), org_id)).fetchall()
    elif data.get("className"):
        rows = db.execute(
            "SELECT u.id, s.school_number FROM users u JOIN students s ON s.id=u.student_id "
            "WHERE s.class_name=? AND u.organization_id=? AND u.role='student'",
            (str(data["className"]), org_id)).fetchall()
    else:
        return jsonify({"error": "userId ya da className gerekli."}), 400
    done, skipped = 0, 0
    for r in rows[:300]:
        creds = _student_account_credentials("", r["school_number"])
        if not creds:
            skipped += 1
            continue
        db.execute("UPDATE users SET password_hash=?, must_change_password=1 WHERE id=?",
                   (hash_temp_password(creds[1]), r["id"]))
        done += 1
    db.commit()
    log_audit(db, "STUDENT_PASSWORDS_RESET", resource_type="organization", resource_id=org_id)
    return jsonify({"ok": True, "reset": done, "skipped": skipped})


# ============================================================
# API: Sinif ogretmeni - kendi sinifi icin ogrenci ekle / sil
# ============================================================

def _homeroom_class_for_session(db):
    """Oturumdaki ogretmenin (DB'den taze okunan) sinif ogretmenligi sinifi."""
    if session.get("role") != "teacher":
        return None
    row = db.execute("SELECT homeroom_class_name FROM users WHERE id=?", (session.get("user_id"),)).fetchone()
    return ((row["homeroom_class_name"] if row else None) or "").strip() or None


@app.route("/api/teacher/homeroom/students", methods=["POST"])
@login_required(role="teacher")
def api_homeroom_add_student():
    db = get_db()
    hc = _homeroom_class_for_session(db)
    if not hc:
        return jsonify({"error": "Sınıf öğretmeni olarak atanmadığınız için öğrenci ekleyemezsiniz."}), 403
    org_id = _current_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul bulunamadı."}), 400
    data = request.get_json(silent=True) or {}
    school_number = str(data.get("schoolNumber") or "").strip()
    first_name = (data.get("firstName") or "").strip()
    last_name = (data.get("lastName") or "").strip()
    if not school_number or not first_name or not last_name:
        return jsonify({"error": "Okul no, ad ve soyad zorunlu."}), 400
    wanted = school_number.lstrip("0") or "0"
    for r in db.execute("SELECT school_number FROM students WHERE organization_id=?", (org_id,)).fetchall():
        have = str(r[0] or "").strip()
        if have and (have.lstrip("0") or "0") == wanted:
            return jsonify({"error": "Bu okul numarası okulda zaten kayıtlı."}), 409
    new_id = _platform_admin_next_id(db, "students", org_id)
    db.execute(
        "INSERT INTO students (id, organization_id, school_number, first_name, last_name, class_name, source) "
        "VALUES (?,?,?,?,?,?,'platform_admin')",
        (new_id, org_id, school_number, first_name, last_name, hc),
    )
    db.commit()
    log_audit(db, "STUDENT_ADDED_BY_HOMEROOM", resource_type="student", resource_id=new_id)
    return jsonify({"ok": True, "id": new_id, "className": hc})


@app.route("/api/teacher/homeroom/students/<int:student_id>", methods=["DELETE"])
@login_required(role="teacher")
def api_homeroom_delete_student(student_id):
    db = get_db()
    hc = _homeroom_class_for_session(db)
    if not hc:
        return jsonify({"error": "Sınıf öğretmeni olarak atanmadığınız için öğrenci silemezsiniz."}), 403
    org_id = _current_org_id(db)
    row = db.execute(
        "SELECT id, class_name, source FROM students WHERE id=? AND organization_id=?", (student_id, org_id)
    ).fetchone()
    if not row:
        return jsonify({"error": "Öğrenci bulunamadı."}), 404
    if (row["class_name"] or "").strip() != hc:
        return jsonify({"error": "Yalnızca kendi sınıfınızdaki öğrencileri silebilirsiniz."}), 403
    db.execute("DELETE FROM results WHERE student_id=?", (student_id,))
    db.execute("DELETE FROM users WHERE student_id=? AND role='student' AND organization_id=?", (student_id, org_id))
    if row["source"] == "browser_sync":
        db.execute(
            "INSERT OR IGNORE INTO student_tombstones (organization_id, student_id, deleted_by, deleted_at) "
            "VALUES (?,?,?,?)", (org_id, student_id, session.get("user_id"), datetime.now().isoformat()))
    db.execute("DELETE FROM students WHERE id=?", (student_id,))
    db.commit()
    log_audit(db, "STUDENT_DELETED_BY_HOMEROOM", resource_type="student", resource_id=student_id)
    return jsonify({"ok": True})


@app.route("/api/me/password", methods=["POST"])
@login_required()
def api_change_own_password():
    data = request.get_json(silent=True) or {}
    current = data.get("currentPassword") or ""
    new_password = data.get("newPassword") or ""
    if len(new_password) < 4:
        return jsonify({"error": "Yeni şifre en az 4 karakter olmalı."}), 400
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    if not user or not verify_password(user["password_hash"], current)[0]:
        return jsonify({"error": "Mevcut şifre yanlış."}), 400
    db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
               (hash_password(new_password), user["id"]))
    db.commit()
    return jsonify({"ok": True})


# ============================================================
# API: Öğretmen - yalnızca kendi sınıfı + genel istatistikler
# ============================================================

def _all_class_averages(db, org_id, exam_id=None):
    """Tüm sınıfların (isim vermeden) ortalama net karşılaştırması - SADECE
    verilen okula ait. class_name tek başına okul-güvenli değil (iki okul
    aynı "8/A" adını paylaşabilir), bu yüzden organization_id filtresi
    zorunlu - yoksa iki okulun aynı isimli sınıfları tek grupta karışır."""
    # exam_id verilmemişse (genel/tüm-zamanlar sınıf ortalaması) Kazanım
    # Denemesi (OMR) hariç tutulur - aksi halde tek derslik OMR netleri
    # çok derslik Genel Deneme ortalamasına karışırdı (bkz. Faz 1 planı).
    # exam_id VERİLMİŞSE (tek bir denemenin kendi sınıf karşılaştırması)
    # tür farketmez - o zaten tek tip bir denemenin kendi verisidir.
    exam_filter = "AND r.exam_id = ?" if exam_id else "AND e.exam_type != 'optik_kamera'"
    params = (org_id, exam_id) if exam_id else (org_id,)
    rows = db.execute(
        f"SELECT r.data_json, r.student_id, s.class_name FROM results r "
        f"JOIN students s ON s.id = r.student_id "
        f"JOIN exams e ON e.id = r.exam_id "
        f"WHERE s.organization_id = ? {exam_filter}", params
    ).fetchall()
    by_class = {}
    students_by_class = {}
    for r in rows:
        data = json.loads(r["data_json"])
        cls = r["class_name"] or "Bilinmiyor"
        by_class.setdefault(cls, []).append(calc_total_net(data.get("subjects")))
        # Bir öğrencinin birden fazla denemesi olabilir - "öğrenci sayısı" sonuç
        # SATIRI sayısı değil, DISTINCT öğrenci sayısı olmalı (aksi halde 3
        # deneme giren 50 kişilik bir sınıf "150 öğrenci" gösterir).
        students_by_class.setdefault(cls, set()).add(r["student_id"])
    out = []
    for cls, nets in sorted(by_class.items()):
        out.append({
            "className": cls,
            "studentCount": len(students_by_class[cls]),
            "avgNet": round(sum(nets) / len(nets), 2) if nets else 0,
        })
    return out


def _build_teacher_insights(db, student_ids):
    """Öğretmenin 'Bugün Ne Yapmalıyım?' ana sayfası için sınıf geneli
    öngörüler: son 3 denemede düşüşe geçen ders, kişisel rekorlar, sınıf net
    trendi, konu başarı haritası ve öğrenci radarı (yükselişte/takip
    gerekli/dalgalı). Tamamı gerçek verilerden hesaplanır - şablon metinler
    yalnızca hesaplanan sayıları/isimleri cümleye yerleştirir, üretken bir
    yapay zekâ çağrısı yoktur. student_ids: öğretmenin erişebildiği (tek ya da
    birden fazla sınıf/tüm okul) öğrenci id listesi - bkz. get_allowed_student_ids."""
    if not student_ids:
        return None
    placeholders0 = ",".join("?" * len(student_ids))
    students = db.execute(
        f"SELECT id, first_name, last_name FROM students WHERE id IN ({placeholders0})", tuple(student_ids)
    ).fetchall()
    student_ids = [s["id"] for s in students]
    if not student_ids:
        return None
    student_map = {s["id"]: s for s in students}

    placeholders = ",".join("?" * len(student_ids))
    result_rows = db.execute(
        f"SELECT r.student_id, r.data_json, e.id as exam_id, e.name as exam_name, "
        f"e.date as exam_date, e.exam_type FROM results r JOIN exams e ON e.id = r.exam_id "
        f"WHERE r.student_id IN ({placeholders}) ORDER BY e.date ASC",
        tuple(student_ids),
    ).fetchall()

    by_student = {}
    for r in result_rows:
        data = json.loads(r["data_json"])
        by_student.setdefault(r["student_id"], []).append({
            "examId": r["exam_id"], "examName": r["exam_name"], "examDate": r["exam_date"],
            "examType": r["exam_type"],
            "totalNet": calc_total_net(data.get("subjects")),
            "subjects": data.get("subjects", {}),
        })

    # general_by_student: sadece Genel Deneme (Kazanım Denemesi/OMR hariç) -
    # düşüş uyarısı/kişisel rekor/sınıf net trendi/en başarılı öğrenci
    # hesapları OMR netiyle karışmasın diye (bkz. Faz 1 planı). Konu başarı
    # haritası (aşağıda) BİLEREK tam `by_student`'ı kullanmaya devam eder -
    # o zaten sadece topicMap'i olan (mastery) denemelerden veri çeker.
    general_by_student = {}
    for sid, rs in by_student.items():
        filtered = [r for r in rs if not _is_mastery_exam_type(r["examType"])]
        if filtered:
            general_by_student[sid] = filtered

    # ---- 1) Son 3 denemede düşüşe geçen ders (öncelikli uyarı) ----
    decline_counts = {}
    for sid, results in general_by_student.items():
        if len(results) < 3:
            continue
        last3 = results[-3:]
        keys = set()
        for r in last3:
            keys.update(r["subjects"].keys())
        for key in keys:
            nets = [r["subjects"].get(key, {}).get("net") for r in last3]
            if any(n is None for n in nets):
                continue
            if nets[0] > nets[1] > nets[2]:
                decline_counts.setdefault(key, []).append(sid)
    decline = None
    if decline_counts:
        key, ids = max(decline_counts.items(), key=lambda kv: len(kv[1]))
        decline = {
            "subjectKey": key, "count": len(ids),
            "students": [{"id": sid, "firstName": student_map[sid]["first_name"],
                          "lastName": student_map[sid]["last_name"]} for sid in ids],
        }

    # ---- 2) Kişisel rekor kıran öğrenciler (başarı) ----
    personal_records = []
    for sid, results in general_by_student.items():
        if len(results) < 2:
            continue
        nets = [r["totalNet"] for r in results]
        if nets[-1] >= max(nets[:-1]) and nets[-1] > nets[-2]:
            personal_records.append({
                "id": sid, "firstName": student_map[sid]["first_name"], "lastName": student_map[sid]["last_name"],
                "totalNet": nets[-1], "examName": results[-1]["examName"],
            })

    # ---- 3) Sınıf net trendi (son 10 deneme) + en başarılı öğrenci ----
    st_org_row = db.execute("SELECT organization_id FROM students WHERE id = ?", (student_ids[0],)).fetchone()
    st_org_id = st_org_row["organization_id"] if st_org_row else None
    if st_org_id is not None:
        exam_order = db.execute(
            "SELECT id, name, date FROM exams WHERE organization_id = ? ORDER BY date ASC",
            (st_org_id,),
        ).fetchall()
    else:
        exam_order = db.execute("SELECT id, name, date FROM exams ORDER BY date ASC").fetchall()
    trend_exams = []
    for e in exam_order:
        nets = [r["totalNet"] for results in general_by_student.values() for r in results if r["examId"] == e["id"]]
        if nets:
            trend_exams.append({"examId": e["id"], "examName": e["name"], "avgNet": round(sum(nets) / len(nets), 2)})
    trend_exams = trend_exams[-10:]

    best_student_id, best_avg = None, -999
    for sid, results in general_by_student.items():
        avg = sum(r["totalNet"] for r in results) / len(results)
        if avg > best_avg:
            best_avg, best_student_id = avg, sid

    best_student_trend = []
    if best_student_id is not None:
        wanted = {t["examId"] for t in trend_exams}
        best_student_trend = [{"examId": r["examId"], "totalNet": r["totalNet"]}
                               for r in general_by_student[best_student_id] if r["examId"] in wanted]

    growth_pct = None
    if len(trend_exams) >= 2 and trend_exams[0]["avgNet"]:
        growth_pct = round((trend_exams[-1]["avgNet"] - trend_exams[0]["avgNet"]) / trend_exams[0]["avgNet"] * 100, 1)

    # ---- 4) Konu başarı haritası: cevap anahtarı olan en güncel deneme ----
    topic_heatmap, ai_comment = None, None
    for e in reversed(exam_order):
        exam_row = db.execute("SELECT data_json FROM exams WHERE id = ?", (e["id"],)).fetchone()
        exam_data = json.loads(exam_row["data_json"]) if exam_row["data_json"] else {}
        if not exam_data.get("topicMap"):
            continue
        class_raw = [{"subjects": r["subjects"]} for results in by_student.values() for r in results if r["examId"] == e["id"]]
        if not class_raw:
            continue
        qs = build_question_stats(exam_data, class_raw)
        if qs:
            topic_heatmap = build_topic_stats(qs)[:8]
            if topic_heatmap:
                weakest = topic_heatmap[0]
                ai_comment = (f"Öğrencilerin en çok zorlandığı alan {weakest['kazanim']} "
                               f"(%{weakest['successRate']} başarı). Önümüzdeki hafta kısa bir tekrar yapılması öneriliyor.")
            break

    below_avg_topic = None
    if topic_heatmap:
        overall_avg = sum(t["successRate"] for t in topic_heatmap) / len(topic_heatmap)
        weak = [t for t in topic_heatmap if t["successRate"] < overall_avg]
        if weak:
            below_avg_topic = min(weak, key=lambda t: t["successRate"])

    # ---- 5) Öğrenci Radarı: son 2-3 denemedeki net yönü ----
    # delta/latestNet, Risk Haritası (scatter) için eksen değerleri olarak da kullanılır.
    rising, attention, fluctuating = [], [], []
    for sid, results in by_student.items():
        if len(results) < 2:
            continue
        window = results[-3:] if len(results) >= 3 else results[-2:]
        nets = [r["totalNet"] for r in window]
        info = {
            "id": sid, "firstName": student_map[sid]["first_name"], "lastName": student_map[sid]["last_name"],
            "delta": round(nets[-1] - nets[0], 2), "latestNet": nets[-1],
        }
        if all(nets[i] < nets[i + 1] for i in range(len(nets) - 1)):
            rising.append(info)
        elif all(nets[i] > nets[i + 1] for i in range(len(nets) - 1)):
            attention.append(info)
        else:
            fluctuating.append(info)

    # ---- 6) Mini trend (sparkline): son 5 denemenin net değerleri ----
    sparklines = {
        sid: [r["totalNet"] for r in results[-5:]]
        for sid, results in by_student.items() if len(results) >= 2
    }

    return {
        "priority": {
            "decline": decline,
            "belowAvgTopic": below_avg_topic,
            "personalRecords": personal_records,
        },
        "trend": {
            "exams": trend_exams,
            "bestStudent": ({"id": best_student_id, "firstName": student_map[best_student_id]["first_name"],
                              "lastName": student_map[best_student_id]["last_name"], "data": best_student_trend}
                             if best_student_id is not None else None),
            "growthPct": growth_pct,
        },
        "topicHeatmap": topic_heatmap,
        "aiComment": ai_comment,
        "radar": {"rising": rising, "attention": attention, "fluctuating": fluctuating},
        "sparklines": sparklines,
    }


@app.route("/api/teacher/insights")
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_teacher_insights():
    db = get_db()
    org_id = _effective_org_id(db)
    allowed_ids = get_viewable_student_ids(db)
    class_filter = (request.args.get("class_name") or "").strip()
    if allowed_ids is None:
        if class_filter and class_filter != "__all__":
            rows = db.execute(
                "SELECT id FROM students WHERE organization_id = ? AND class_name = ?",
                (org_id, class_filter),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT id FROM students WHERE organization_id = ?",
                (org_id,),
            ).fetchall()
        target_ids = [r["id"] for r in rows]
    elif not allowed_ids:
        target_ids = []
    else:
        if class_filter and class_filter != "__all__":
            ph = ",".join("?" * len(allowed_ids))
            rows = db.execute(
                f"SELECT id FROM students WHERE id IN ({ph}) AND class_name = ?",
                (*allowed_ids, class_filter),
            ).fetchall()
            target_ids = [r["id"] for r in rows]
        else:
            target_ids = list(allowed_ids)
    insights = _build_teacher_insights(db, target_ids)
    if not insights:
        return jsonify({"error": "Seçili kapsamda kayıtlı öğrenci bulunamadı."}), 404
    return jsonify(insights)


@app.route("/api/teacher/overview")
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_teacher_overview():
    db = get_db()
    org_id = _effective_org_id(db)
    classes = None if (session.get("role") in ("admin", "super_admin") or is_coordinator(db)) else teacher_effective_classes(session.get("class_name"), session.get("homeroom_class_name"))
    my_class = "Tüm Sınıflar" if classes is None else ", ".join(classes)

    allowed_ids = get_viewable_student_ids(db)
    # None => sinirsiz (admin/class_name='*' degil, sadece admin - bkz.
    # get_allowed_student_ids) - okulun TUM ogrencileri. `if not allowed_ids`
    # ile bunu bos kumeyle KARISTIRMAMAK kritik, aksi halde admin kendi
    # okulunun ogrencilerini hic goremezdi.
    if allowed_ids is None:
        students = db.execute(
            "SELECT * FROM students WHERE organization_id = ? ORDER BY last_name, first_name",
            (org_id,)
        ).fetchall()
    elif not allowed_ids:
        students = []
    else:
        placeholders = ",".join("?" * len(allowed_ids))
        students = db.execute(
            f"SELECT * FROM students WHERE id IN ({placeholders}) ORDER BY last_name, first_name",
            tuple(allowed_ids)
        ).fetchall()
    # DUZELTME: bu sorgu daha once organization_id filtresi icermiyordu -
    # herhangi bir ogretmen TUM okullarin deneme listesini goruyordu (isim/
    # tarih). Ikinci gercek okul eklenince bu bir sizinti olurdu.
    exams = db.execute(
        # Genel Denemeler listesi: Kazanım Testleri (Optik Okuma) burada
        # KARIŞMAZ - onlar Optik Okuma sekmesinde/Kazanım kartında görünür.
        "SELECT id, name, date, exam_type FROM exams WHERE organization_id = ? "
        "AND (exam_type IS NULL OR exam_type != 'optik_kamera') ORDER BY date DESC",
        (org_id,),
    ).fetchall()

    # admin-panel-prompt.md bolum 7: kademeye gore gruplu liste + katilimci/
    # ortalama/en yuksek/en dusuk. Denemenin kendi bir "kademe" alani yok -
    # katilimcilarinin sinif adlarindan (bkz. js/app.js parseClassName ile
    # AYNI mantik) baskin kademe (>=%60) turetilir.
    exam_stats = {}
    for e in exams:
        rows = db.execute(
            "SELECT r.data_json, s.class_name FROM results r "
            "JOIN students s ON s.id = r.student_id WHERE r.exam_id = ?",
            (e["id"],),
        ).fetchall()
        if not rows:
            exam_stats[e["id"]] = None
            continue
        nets = []
        grade_counts = {}
        for r in rows:
            data = json.loads(r["data_json"]) if r["data_json"] else {}
            nets.append(calc_total_net(data.get("subjects", {})))
            m = re.match(r"^(\d+)", (r["class_name"] or "").strip())
            if m:
                grade_counts[m.group(1)] = grade_counts.get(m.group(1), 0) + 1
        dominant_grade = None
        if grade_counts:
            top_grade, top_count = max(grade_counts.items(), key=lambda kv: kv[1])
            if top_count / len(rows) >= 0.6:
                dominant_grade = top_grade
        exam_stats[e["id"]] = {
            "studentCount": len(nets),
            "totalNet": round(sum(nets) / len(nets), 2),
            "highestNet": round(max(nets), 2),
            "lowestNet": round(min(nets), 2),
            "dominantGrade": dominant_grade,
        }

    student_list = []
    for s in students:
        s_dict = dict(s)
        res_rows = db.execute(
            "SELECT r.exam_id, r.data_json, e.name as exam_name, e.date as exam_date, e.exam_type "
            "FROM results r JOIN exams e ON e.id = r.exam_id "
            "WHERE r.student_id = ? ORDER BY e.date ASC",
            (s["id"],)
        ).fetchall()

        # nets: sadece Genel Deneme - Kazanım Denemesi (OMR) netleri buradaki
        # ortalama/en son/en iyi net özetine karışmasın (bkz. Faz 1 planı).
        nets = []
        for r in res_rows:
            if _is_mastery_exam_type(r["exam_type"]):
                continue
            data = json.loads(r["data_json"]) if r["data_json"] else {}
            subj = data.get("subjects", {})
            total_net = calc_total_net(subj)
            nets.append(total_net)

        s_dict["examCount"] = len(nets)
        s_dict["latestNet"] = nets[-1] if nets else None
        s_dict["prevNet"] = nets[-2] if len(nets) >= 2 else None
        s_dict["netChange"] = round(nets[-1] - nets[-2], 2) if len(nets) >= 2 else None
        s_dict["avgNet"] = round(sum(nets) / len(nets), 2) if nets else None
        s_dict["bestNet"] = max(nets) if nets else None
        s_dict["sparkline"] = nets[-5:] if len(nets) >= 2 else nets

        if len(nets) >= 2:
            window = nets[-3:] if len(nets) >= 3 else nets[-2:]
            if all(window[i] < window[i + 1] for i in range(len(window) - 1)):
                s_dict["status"] = "rising"
            elif all(window[i] > window[i + 1] for i in range(len(window) - 1)):
                s_dict["status"] = "attention"
            elif max(window) - min(window) >= 5:
                s_dict["status"] = "fluctuating"
            else:
                s_dict["status"] = "stable"
        else:
            s_dict["status"] = "new"

        student_list.append(s_dict)

    sorted_by_net = sorted(
        student_list,
        key=lambda x: (x["latestNet"] is not None, x["latestNet"] or 0, x["avgNet"] or 0),
        reverse=True
    )
    # Sira, ogrencinin KENDI sinifi icinde hesaplanir (ogretmen birden fazla
    # sinifa giriyorsa sinif sinif liste gosterilir).
    _rank_counter = {}
    for s_item in sorted_by_net:
        _cls = s_item.get("class_name") or ""
        _rank_counter[_cls] = _rank_counter.get(_cls, 0) + 1
        s_item["rank"] = _rank_counter[_cls] if s_item["latestNet"] is not None else None

    exams_with_stats = []
    for e in exams:
        e_dict = dict(e)
        e_dict["stats"] = exam_stats.get(e["id"])
        exams_with_stats.append(e_dict)

    return jsonify({
        "className": my_class,
        "students": student_list,
        "exams": exams_with_stats,
        "classAverages": _all_class_averages(db, org_id),
    })


# ============================================================
# Sinif Ozeti / Sinif Detayi / Okul Geneli (ogretmen paneli Faz 1 + 1b)
# ============================================================
# Ogretmenin girdigi siniflari KADEMEYE gore gruplu, secili denemede
# katilim / ortalama / kademe ortalamasina gore fark / kademe ici sira ile
# ozetler. Kademe ortalamalari okulun TUM ogrencilerinden hesaplanir ama
# yalnizca TOPLAM rakam olarak doner - baska siniflarin ogrenci isimleri
# sadece okul geneli goruntuleyicilere (is_school_wide_viewer) acilir.
# Sadece Genel Deneme (Kazanim Denemesi/OMR haric, bkz. _is_mastery_exam_type).

def _grade_of_class(class_name):
    m = re.match(r"^\s*(\d+)", class_name or "")
    return m.group(1) if m else None


def _class_sort_key(class_name):
    g = _grade_of_class(class_name)
    return (int(g) if g else 99, class_name or "")


def _summary_scope(db):
    """(org_id, own_classes(list|None), school_wide(bool))."""
    org_id = _effective_org_id(db)
    school_wide = is_school_wide_viewer(db)
    own = None
    if session.get("role") == "teacher":
        own = teacher_effective_classes(session.get("class_name"), session.get("homeroom_class_name"))
    return org_id, own, school_wide


def _load_general_exam_data(db, org_id):
    """Okulun Genel Denemeleri + sonuclari tek seferde: (exams, results_by_exam,
    students, student_by_id). exams: yeniden eskiye, her birinde grade."""
    students = db.execute(
        "SELECT id, school_number, first_name, last_name, class_name FROM students WHERE organization_id = ?",
        (org_id,),
    ).fetchall()
    student_by_id = {s["id"]: s for s in students}
    exam_rows = db.execute(
        "SELECT id, name, date, data_json FROM exams WHERE organization_id = ? "
        "AND (exam_type IS NULL OR exam_type != 'optik_kamera') ORDER BY date DESC, id DESC",
        (org_id,),
    ).fetchall()
    results_by_exam = {}
    for r in db.execute(
        "SELECT r.exam_id, r.student_id, r.data_json FROM results r JOIN exams e ON e.id = r.exam_id "
        "WHERE e.organization_id = ? AND (e.exam_type IS NULL OR e.exam_type != 'optik_kamera')",
        (org_id,),
    ).fetchall():
        if r["student_id"] not in student_by_id:
            continue
        data = json.loads(r["data_json"]) if r["data_json"] else {}
        results_by_exam.setdefault(r["exam_id"], {})[r["student_id"]] = data.get("subjects") or {}
    exams = []
    for e in exam_rows:
        data = json.loads(e["data_json"]) if e["data_json"] else {}
        part = results_by_exam.get(e["id"], {})
        grade_counts = {}
        for sid in part:
            g = _grade_of_class(student_by_id[sid]["class_name"])
            if g:
                grade_counts[g] = grade_counts.get(g, 0) + 1
        grade = str(data.get("gradeLevel")) if data.get("gradeLevel") else None
        if not grade and grade_counts:
            top, cnt = max(grade_counts.items(), key=lambda kv: kv[1])
            if cnt / max(1, len(part)) >= 0.6:
                grade = top
        exams.append({
            "id": e["id"], "name": e["name"], "date": e["date"], "grade": grade,
            "gradeCounts": grade_counts, "questionCounts": data.get("questionCounts"),
            "topicMap": data.get("topicMap") or {},
        })
    return exams, results_by_exam, students, student_by_id


def _exams_for_grade(exams, grade):
    """Bu kademeye ait ve bu kademeden katilimcisi olan denemeler (yeniden
    eskiye): kademesi bu olanlar ya da kademesi belirsiz olanlar."""
    return [e for e in exams
            if e["gradeCounts"].get(grade) and (e["grade"] == grade or e["grade"] is None)]


def _agg(subject_maps):
    """Katilimcilarin toplam ve ders net ortalamalari."""
    n = len(subject_maps)
    if not n:
        return None, {}
    totals = [calc_total_net(s) for s in subject_maps]
    keys = []
    for s in subject_maps:
        for k in s:
            if k not in keys:
                keys.append(k)
    subj = {k: round(sum(((s.get(k) or {}).get("net") or 0) for s in subject_maps) / n, 2) for k in keys}
    return round(sum(totals) / n, 2), subj


def _exam_meta(e, keys=("id", "name", "date", "questionCounts")):
    return {k: e.get(k) for k in keys} if e else None


def _grade_block(grade, exam, prev_exam, results_by_exam, students, visible_classes, own_classes, focus_key=None):
    """Tek kademe + tek deneme: kademe istatistigi ve gorunur siniflarin kartlari."""
    grade_students = [s for s in students if _grade_of_class(s["class_name"]) == grade]
    by_class = {}
    for s in grade_students:
        by_class.setdefault(s["class_name"], []).append(s)
    res = results_by_exam.get(exam["id"], {}) if exam else {}
    prev_res = results_by_exam.get(prev_exam["id"], {}) if prev_exam else {}

    def stats_of(lst, rmap):
        maps = [rmap[s["id"]] for s in lst if s["id"] in rmap]
        avg, subj = _agg(maps)
        return len(lst), len(maps), avg, subj

    g_enrolled, g_part, g_avg, g_subj = stats_of(grade_students, res)
    ranked, stats = [], {}
    for cls, lst in by_class.items():
        enrolled, part, avg, subj = stats_of(lst, res)
        prev = stats_of(lst, prev_res) if prev_exam else (0, 0, None, {})
        prev_avg, prev_subj = prev[2], prev[3]
        stats[cls] = (enrolled, part, avg, subj, prev_avg, prev_subj)
        if part:
            ranked.append((avg, cls))
    ranked.sort(key=lambda t: -t[0])
    rank_of = {cls: i + 1 for i, (_, cls) in enumerate(ranked)}
    # Ogretmenin kendi dersine gore (Faz 2) sube sirasi
    focus_rank_of, focus_ranked = {}, []
    if focus_key:
        focus_ranked = sorted(((st[3][focus_key], cls) for cls, st in stats.items()
                               if st[1] and st[3].get(focus_key) is not None), key=lambda t: -t[0])
        focus_rank_of = {cls: i + 1 for i, (_, cls) in enumerate(focus_ranked)}

    cards = []
    for cls in sorted(visible_classes, key=_class_sort_key):
        if _grade_of_class(cls) != grade:
            continue
        enrolled, part, avg, subj, prev_avg, prev_subj = stats.get(cls, (0, 0, None, {}, None, {}))
        focus = None
        if focus_key and subj.get(focus_key) is not None:
            f_avg, g_f = subj[focus_key], g_subj.get(focus_key)
            p_f = prev_subj.get(focus_key) if prev_subj else None
            focus = {
                "key": focus_key, "avgNet": f_avg, "gradeAvgNet": g_f,
                "diffFromGrade": round(f_avg - g_f, 2) if g_f is not None else None,
                "rank": focus_rank_of.get(cls), "rankOf": len(focus_ranked),
                "changeFromPrev": round(f_avg - p_f, 2) if p_f is not None else None,
            }
        cards.append({
            "focus": focus,
            "className": cls,
            "enrolled": enrolled,
            "participated": part,
            "absent": enrolled - part,
            "avgNet": avg,
            "subjects": subj,
            "diffFromGrade": round(avg - g_avg, 2) if avg is not None and g_avg is not None else None,
            "rank": rank_of.get(cls),
            "rankOf": len(ranked),
            "prevAvgNet": prev_avg,
            "changeFromPrev": round(avg - prev_avg, 2) if avg is not None and prev_avg is not None else None,
            "isMine": own_classes is None or cls in own_classes,
        })
    return {
        "grade": grade,
        "exam": _exam_meta(exam),
        "prevExam": _exam_meta(prev_exam, ("id", "name", "date")),
        "gradeStats": {
            "enrolled": g_enrolled, "participated": g_part,
            "avgNet": g_avg, "subjects": g_subj, "classCount": len(by_class),
        },
        "classes": cards,
    }


def _pick_exam(grade_exams, exam_id):
    """Secili (yoksa en yeni) deneme + ondan bir onceki (ayni kademe)."""
    if not grade_exams:
        return None, None
    idx = 0
    if exam_id:
        for i, e in enumerate(grade_exams):
            if e["id"] == exam_id:
                idx = i
                break
    return grade_exams[idx], (grade_exams[idx + 1] if idx + 1 < len(grade_exams) else None)


def _kazanim_stats(exam, results_by_exam, class_ids, grade_ids):
    """Denemenin kazanim haritasi (topicMap, A kitapcigi sirasinda) + sonuclarin
    soru bazli D/Y/B dizileri (answers) -> her kazanim icin sinif ve kademe
    basari yuzdesi. answers'i olmayan sonuc (ör. B sirasi bilinmeyen eski
    optik) o derste sayilmaz."""
    tmap = (exam or {}).get("topicMap") or {}
    if not tmap:
        return []
    res = results_by_exam.get(exam["id"], {})
    out = {}
    for skey, entries in tmap.items():
        for idx, entry in enumerate(entries or []):
            label = (entry or {}).get("kazanim") or "(Kazanım belirtilmemiş)"
            row = out.setdefault((skey, label), {"subject": skey, "kazanim": label, "questions": [],
                                                 "class": [0, 0, 0], "grade": [0, 0, 0], "per": {}})
            qno = (entry or {}).get("dizilim") or idx + 1
            row["questions"].append(qno)
            # 2026-11-10: sinifta bu kazanimin sorularini kim kacirdi (Sinif
            # Detayi > Kazanim Analizi satirina tiklayinca acilan liste)
            for sid in class_ids:
                ans = ((res.get(sid) or {}).get(skey) or {}).get("answers")
                if not ans or idx >= len(ans) or ans[idx] not in ("D", "Y", "B"):
                    continue
                st = row["per"].setdefault(sid, {"id": sid, "correct": 0, "total": 0, "wrong": [], "blank": []})
                st["total"] += 1
                if ans[idx] == "D":
                    st["correct"] += 1
                elif ans[idx] == "Y":
                    st["wrong"].append(qno)
                else:
                    st["blank"].append(qno)
            for scope, ids in (("class", class_ids), ("grade", grade_ids)):
                agg = row[scope]
                for sid in ids:
                    ans = ((res.get(sid) or {}).get(skey) or {}).get("answers")
                    if not ans or idx >= len(ans) or ans[idx] not in ("D", "Y", "B"):
                        continue
                    agg[0] += ans[idx] == "D"
                    agg[1] += ans[idx] == "Y"
                    agg[2] += 1
    rows = []
    for r in out.values():
        c, g = r["class"], r["grade"]
        if not c[2]:
            continue
        rows.append({
            "subject": r["subject"], "kazanim": r["kazanim"], "questions": r["questions"],
            "classRate": round(c[0] / c[2] * 100, 1), "gradeRate": round(g[0] / g[2] * 100, 1) if g[2] else None,
            "classAnswers": c[2], "classWrongRate": round(c[1] / c[2] * 100, 1),
            "classStudents": len(r["per"]),
            "missed": sorted((m for m in r["per"].values() if m["wrong"] or m["blank"]),
                             key=lambda m: (m["correct"] / m["total"], -len(m["wrong"]) - len(m["blank"]))),
        })
    rows.sort(key=lambda r: (r["classRate"], r["kazanim"]))
    return rows


def _num_str(s):
    n = (s["school_number"] or "").strip()
    return str(int(n)) if n.isdigit() else (n or None)


@app.route("/api/teacher/class-summary")
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_teacher_class_summary():
    """Sinif Ozeti. ?grade=7&exam_id=X verilirse sadece o kademe o denemeyle
    doner (kartlardaki deneme secicisi icin), verilmezse tum kademeler en
    yeni denemeleriyle."""
    db = get_db()
    org_id, own, school_wide = _summary_scope(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    exams, results_by_exam, students, _ = _load_general_exam_data(db, org_id)
    all_classes = sorted({s["class_name"] for s in students if s["class_name"]}, key=_class_sort_key)
    visible = all_classes if school_wide else [c for c in (own or []) if c]
    only_grade = (request.args.get("grade") or "").strip() or None
    exam_id = request.args.get("exam_id", type=int)
    my_subject = _session_teacher_subject_key(db)

    grades = []
    for g in sorted({_grade_of_class(c) for c in visible if _grade_of_class(c)}, key=int):
        if only_grade and g != only_grade:
            continue
        g_exams = _exams_for_grade(exams, g)
        exam, prev = _pick_exam(g_exams, exam_id if only_grade else None)
        block = _grade_block(g, exam, prev, results_by_exam, students, visible, own, focus_key=my_subject)
        block["exams"] = [_exam_meta(e, ("id", "name", "date")) for e in g_exams]
        # Sube kartlarinda son 6 denemenin mini trend grafigi (sparkline) icin
        chrono_exams = list(reversed(g_exams[:6]))
        if len(chrono_exams) >= 2:
            cls_students = {}
            for s in students:
                if _grade_of_class(s["class_name"]) == g:
                    cls_students.setdefault(s["class_name"], []).append(s["id"])
            for c_card in block["classes"]:
                sids = cls_students.get(c_card["className"], [])
                pts = []
                for ce in chrono_exams:
                    rmap = results_by_exam.get(ce["id"], {})
                    maps = [rmap[sid] for sid in sids if sid in rmap]
                    if not maps:
                        continue
                    c_avg, c_subj = _agg(maps)
                    val = c_subj.get(my_subject) if (my_subject and c_subj.get(my_subject) is not None) else c_avg
                    if val is not None:
                        pts.append({"exam": ce["name"], "net": val})
                c_card["sparkline"] = pts
        grades.append(block)
    return jsonify({
        "mySubject": my_subject,
        "scope": "school" if school_wide else "own",
        "isCoordinator": is_coordinator(db),
        "myClasses": own,
        "grades": grades,
    })


def _can_view_class(own, school_wide, class_name):
    return school_wide or (own is not None and class_name in own)


@app.route("/api/teacher/class-detail")
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_teacher_class_detail():
    """Tek sinif + tek deneme: ders ders sinif vs kademe, sinif ici sira
    (kademe sirasiyla birlikte), girmeyenler."""
    db = get_db()
    org_id, own, school_wide = _summary_scope(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    class_name = (request.args.get("class_name") or "").strip()
    if not class_name or not _can_view_class(own, school_wide, class_name):
        return jsonify({"error": "Bu sınıfa erişim yetkiniz yok."}), 403
    grade = _grade_of_class(class_name)
    exams, results_by_exam, students, student_by_id = _load_general_exam_data(db, org_id)
    g_exams = _exams_for_grade(exams, grade) if grade else []
    exam, prev = _pick_exam(g_exams, request.args.get("exam_id", type=int))
    my_subject = _session_teacher_subject_key(db)
    block = _grade_block(grade, exam, prev, results_by_exam, students, [class_name], own, focus_key=my_subject) if grade else None

    roster = sorted([s for s in students if s["class_name"] == class_name],
                    key=lambda s: ((s["last_name"] or ""), (s["first_name"] or "")))
    res = results_by_exam.get(exam["id"], {}) if exam else {}
    grade_nets = [calc_total_net(subj) for sid, subj in res.items()
                  if _grade_of_class(student_by_id[sid]["class_name"]) == grade]

    participants, absent = [], []
    for s in roster:
        base = {"id": s["id"], "schoolNumber": _num_str(s), "firstName": s["first_name"], "lastName": s["last_name"]}
        if s["id"] in res:
            subj = res[s["id"]]
            total = calc_total_net(subj)
            participants.append({
                **base, "totalNet": total,
                "subjects": {k: {"correct": (v or {}).get("correct"), "wrong": (v or {}).get("wrong"), "net": (v or {}).get("net")}
                             for k, v in subj.items()},
                "gradeRank": 1 + sum(1 for x in grade_nets if x > total),
            })
        else:
            absent.append(base)
    participants.sort(key=lambda p: -p["totalNet"])
    for p in participants:
        p["classRank"] = 1 + sum(1 for q in participants if q["totalNet"] > p["totalNet"])
    return jsonify({
        "className": class_name,
        "grade": grade,
        "summary": block,
        "exams": [_exam_meta(e, ("id", "name", "date")) for e in g_exams],
        "gradeParticipants": len(grade_nets),
        "participants": participants,
        "absent": absent,
        "isMine": own is None or class_name in (own or []),
        "mySubject": my_subject,
        "kazanim": _kazanim_stats(
            exam, results_by_exam,
            [s["id"] for s in roster],
            [sid for sid in res if _grade_of_class(student_by_id[sid]["class_name"]) == grade],
        ) if exam else [],
    })


@app.route("/api/teacher/absent-report")
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_teacher_absent_report():
    """Okul Geneli: bir kademenin secili denemesine girmeyenler, subeye gore
    gruplu. Sadece okul geneli goruntuleyiciler (admin, '*' ogretmen, koordinator)."""
    db = get_db()
    org_id, own, school_wide = _summary_scope(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    if not school_wide:
        return jsonify({"error": "Bu rapor yalnızca okul geneli yetkisi olan hesaplar içindir."}), 403
    grade = (request.args.get("grade") or "").strip()
    exams, results_by_exam, students, _ = _load_general_exam_data(db, org_id)
    exam, _ = _pick_exam(_exams_for_grade(exams, grade), request.args.get("exam_id", type=int))
    if not exam:
        return jsonify({"grade": grade, "exam": None, "classes": []})
    res = results_by_exam.get(exam["id"], {})
    by_class = {}
    for s in students:
        if _grade_of_class(s["class_name"]) == grade and s["id"] not in res:
            by_class.setdefault(s["class_name"], []).append({
                "id": s["id"], "schoolNumber": _num_str(s), "firstName": s["first_name"], "lastName": s["last_name"],
            })
    return jsonify({
        "grade": grade,
        "exam": _exam_meta(exam, ("id", "name", "date")),
        "classes": [{"className": c, "students": sorted(v, key=lambda x: (x["lastName"] or "", x["firstName"] or ""))}
                    for c, v in sorted(by_class.items(), key=lambda kv: _class_sort_key(kv[0]))],
    })


@app.route("/api/teacher/subject-report")
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_teacher_subject_report():
    """Okul Geneli > Brans Gorunumu (Faz 2): secili dersin her kademede sube
    ortalamalari, kademe ortalamasina fark, o dersin o subedeki ogretmen(ler)i
    ve ogretmen bazinda ozet. Sadece okul geneli goruntuleyiciler.
    ?subject=matematik [&grade=7&exam_id=X: tek kademenin denemesini degistir]"""
    db = get_db()
    org_id, own, school_wide = _summary_scope(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    if not school_wide:
        return jsonify({"error": "Bu rapor yalnızca okul geneli yetkisi olan hesaplar içindir."}), 403
    subject = (request.args.get("subject") or "").strip()
    if subject not in ("turkce", "inkilap", "din", "ingilizce", "matematik", "fen"):
        return jsonify({"error": "Geçersiz ders."}), 400
    only_grade = (request.args.get("grade") or "").strip() or None
    exam_id = request.args.get("exam_id", type=int)

    # bu dersin ogretmenleri ve siniflari ('*' ogretmenler bir subeye atanamaz)
    teachers = []
    for t in db.execute(
        "SELECT id, display_name, username, subject, class_name FROM users "
        "WHERE organization_id = ? AND role = 'teacher' AND active = 1", (org_id,)
    ).fetchall():
        if branch_subject_key(t["subject"]) != subject:
            continue
        cls = teacher_class_list(t["class_name"])
        teachers.append({"id": t["id"], "name": t["display_name"] or t["username"],
                         "classes": cls if cls is not None else [], "allClasses": cls is None})
    teachers_of = {}
    for t in teachers:
        for c in t["classes"]:
            teachers_of.setdefault(c, []).append(t["name"])

    exams, results_by_exam, students, _ = _load_general_exam_data(db, org_id)
    all_classes = sorted({s["class_name"] for s in students if s["class_name"]}, key=_class_sort_key)
    grades = []
    for g in sorted({_grade_of_class(c) for c in all_classes if _grade_of_class(c)}, key=int):
        if only_grade and g != only_grade:
            continue
        g_exams = _exams_for_grade(exams, g)
        exam, prev = _pick_exam(g_exams, exam_id if only_grade else None)
        block = _grade_block(g, exam, prev, results_by_exam, students, all_classes, None, focus_key=subject)
        rows = []
        for c in block["classes"]:
            f = c.get("focus")
            rows.append({
                "className": c["className"], "participated": c["participated"], "enrolled": c["enrolled"],
                "avgNet": f and f["avgNet"], "diffFromGrade": f and f["diffFromGrade"],
                "rank": f and f["rank"], "rankOf": f and f["rankOf"], "changeFromPrev": f and f["changeFromPrev"],
                "teachers": teachers_of.get(c["className"], []),
            })
        grades.append({
            "grade": g, "exam": block["exam"], "prevExam": block["prevExam"],
            "exams": [_exam_meta(e, ("id", "name", "date")) for e in g_exams],
            "gradeAvgNet": block["gradeStats"]["subjects"].get(subject),
            "classes": rows,
        })

    # ogretmen ozeti: siniflarinin bu dersteki ortalama farki (katilimci agirlikli)
    summary = []
    for t in teachers:
        diffs, n = 0.0, 0
        cls_rows = []
        for gb in grades:
            for r in gb["classes"]:
                if r["className"] in t["classes"]:
                    cls_rows.append(r["className"])
                    if r["diffFromGrade"] is not None and r["participated"]:
                        diffs += r["diffFromGrade"] * r["participated"]
                        n += r["participated"]
        summary.append({"name": t["name"], "classes": t["classes"], "allClasses": t["allClasses"],
                        "students": n, "avgDiffFromGrade": round(diffs / n, 2) if n else None})
    summary.sort(key=lambda x: (x["avgDiffFromGrade"] is None, -(x["avgDiffFromGrade"] or 0)))
    return jsonify({
        "subject": subject,
        "teachers": summary,
        "unassigned": [r["className"] for gb in grades for r in gb["classes"] if not r["teachers"]],
        "grades": grades,
    })


@app.route("/api/teacher/exam/<int:exam_id>")
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_teacher_exam_detail(exam_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    classes = None if session.get("role") in ("admin", "super_admin") else teacher_effective_classes(session.get("class_name"), session.get("homeroom_class_name"))
    my_class = "Tüm Sınıflar" if classes is None else ", ".join(classes)

    exam_row = db.execute(
        "SELECT * FROM exams WHERE id = ? AND organization_id = ?", (exam_id, org_id)
    ).fetchone()
    if not exam_row:
        return jsonify({"error": "Deneme bulunamadı."}), 404
    exam_data = json.loads(exam_row["data_json"])

    # None => sinirsiz (admin) - okulun TUM ogrencileri. `or set()` bunu bos
    # kumeyle karistirip admin'in kendi "siralama" tablosunu hep bos
    # dondururdu (bkz. api_teacher_overview'deki ayni sinif hata).
    _allowed = get_viewable_student_ids(db)
    if _allowed is None:
        my_student_ids = {r["id"] for r in db.execute(
            "SELECT id FROM students WHERE organization_id = ?", (org_id,)
        ).fetchall()}
    else:
        my_student_ids = _allowed
    if my_student_ids:
        placeholders_s = ",".join("?" * len(my_student_ids))
        my_students = db.execute(
            f"SELECT id, first_name, last_name, school_number, class_name FROM students WHERE id IN ({placeholders_s})",
            tuple(my_student_ids)
        ).fetchall()
    else:
        my_students = []

    # Okul sıralaması için bu denemeye ait TÜM okulun sonuçları gerekiyor,
    # sınıf sıralaması için ise yalnızca kendi sınıfının sonuçları.
    all_result_rows = db.execute(
        "SELECT r.student_id, r.data_json FROM results r WHERE r.exam_id = ? AND r.organization_id = ?",
        (exam_id, org_id),
    ).fetchall()

    all_totals = []
    my_results = []
    my_results_raw = []
    for r in all_result_rows:
        data = json.loads(r["data_json"])
        total_net = calc_total_net(data.get("subjects"))
        all_totals.append(total_net)
        if r["student_id"] in my_student_ids:
            student = next(s for s in my_students if s["id"] == r["student_id"])
            my_results.append({
                "studentId": r["student_id"],
                "studentName": f'{student["first_name"]} {student["last_name"]}'.strip(),
                "schoolNumber": student["school_number"],
                "className": student["class_name"],
                "subjects": data.get("subjects", {}),
                "totalNet": total_net,
            })
            my_results_raw.append(data)

    school_size = len(all_totals)
    class_size = len(my_results)

    # Bir önceki deneme netleri (bu denemeden önceki en yakın tarihli deneme) -
    # artış/azalış göstergesi için. Tarihe göre sıralayıp her öğrencinin en
    # son (en yakın) önceki sonucunu alıyoruz.
    prev_net_by_student = {}
    if my_student_ids and exam_row["date"]:
        placeholders = ",".join("?" * len(my_student_ids))
        # AYNI turdeki (Genel Deneme <-> Genel Deneme, Kazanim Denemesi <->
        # Kazanim Denemesi) bir onceki denemeyle kiyaslanir - aksi halde
        # tek derslik bir OMR testinin neti, cok derslik bir LGS denemesiyle
        # kiyaslanip anlamsiz bir artis/azalis oku gosterebilirdi.
        prev_rows = db.execute(
            f"SELECT r.student_id, r.data_json FROM results r "
            f"JOIN exams e ON e.id = r.exam_id "
            f"WHERE r.student_id IN ({placeholders}) AND r.organization_id = ? "
            f"AND e.date < ? AND e.id != ? AND e.exam_type IS ? "
            f"ORDER BY e.date DESC",
            (*my_student_ids, org_id, exam_row["date"], exam_id, exam_row["exam_type"]),
        ).fetchall()
        for r in prev_rows:
            if r["student_id"] in prev_net_by_student:
                continue
            prev_data = json.loads(r["data_json"])
            prev_net_by_student[r["student_id"]] = calc_total_net(prev_data.get("subjects"))

    for item in my_results:
        # Eşitlik durumunda aynı sırayı paylaşırlar (kendinden yüksek net
        # sayısı + 1) - _build_student_report'taki class_rank ile aynı yöntem.
        item["classRank"] = sum(1 for t in (x["totalNet"] for x in my_results) if t > item["totalNet"]) + 1
        item["classSize"] = class_size
        item["schoolRank"] = sum(1 for t in all_totals if t > item["totalNet"]) + 1
        item["schoolSize"] = school_size
        prev_net = prev_net_by_student.get(item["studentId"])
        item["prevNet"] = prev_net
        item["netChange"] = round(item["totalNet"] - prev_net, 2) if prev_net is not None else None

    question_stats = build_question_stats(exam_data, my_results_raw)
    topic_stats = build_topic_stats(question_stats) if question_stats else None

    # classes is None => sinirsiz goruntuleyici (class_name='*' ogretmen ya da
    # super_admin) - "kendi sinifim" diye bir sey yok, o yuzden HICBIR sinif
    # haric tutulmadan TUM sinif ortalamalari donuyor. Daha once bu durumda
    # (classes is None oldugunda) liste her zaman BOS donuyordu - duzeltildi.
    all_class_averages = _all_class_averages(db, org_id, exam_id)
    other_class_averages = all_class_averages if classes is None else [
        c for c in all_class_averages if c["className"] not in classes
    ]

    return jsonify({
        "exam": {"id": exam_row["id"], "name": exam_row["name"], "date": exam_row["date"],
                 "examType": exam_row["exam_type"]},
        "myClassResults": sorted(my_results, key=lambda x: -x["totalNet"]),
        "otherClassAverages": other_class_averages,
        "topicStats": topic_stats,
        "questionStats": question_stats,
    })


def _ensure_teacher_notes_table(db):
    db.execute(
        """CREATE TABLE IF NOT EXISTS teacher_student_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER,
            student_id INTEGER NOT NULL,
            teacher_user_id INTEGER NOT NULL,
            category TEXT NOT NULL DEFAULT 'genel',
            note TEXT NOT NULL,
            due_date TEXT,
            status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL
        )"""
    )
    cols = {r["name"] for r in db.execute("PRAGMA table_info(teacher_student_notes)").fetchall()}
    if "due_date" not in cols:
        db.execute("ALTER TABLE teacher_student_notes ADD COLUMN due_date TEXT")
    if "status" not in cols:
        db.execute("ALTER TABLE teacher_student_notes ADD COLUMN status TEXT NOT NULL DEFAULT 'open'")


def _student_teacher_notes(db, student_id, st_row):
    _ensure_teacher_notes_table(db)
    uid = session.get("user_id")
    role = session.get("role")
    cls_name = st_row["class_name"] if st_row else None
    is_homeroom = role == "teacher" and session.get("homeroom_class_name") and session.get("homeroom_class_name") == cls_name
    can_see_all = role in ("admin", "super_admin") or is_homeroom
    if can_see_all:
        rows = db.execute(
            "SELECT n.id, n.category, n.note, n.due_date, COALESCE(n.status, 'open') AS status, "
            "n.created_at, n.teacher_user_id, u.display_name, u.subject "
            "FROM teacher_student_notes n LEFT JOIN users u ON u.id = n.teacher_user_id "
            "WHERE n.student_id = ? ORDER BY CASE WHEN COALESCE(n.status, 'open') = 'open' THEN 0 ELSE 1 END, n.id DESC LIMIT 50",
            (student_id,),
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT n.id, n.category, n.note, n.due_date, COALESCE(n.status, 'open') AS status, "
            "n.created_at, n.teacher_user_id, u.display_name, u.subject "
            "FROM teacher_student_notes n LEFT JOIN users u ON u.id = n.teacher_user_id "
            "WHERE n.student_id = ? AND n.teacher_user_id = ? "
            "ORDER BY CASE WHEN COALESCE(n.status, 'open') = 'open' THEN 0 ELSE 1 END, n.id DESC LIMIT 50",
            (student_id, uid),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "category": r["category"] or "genel",
            "note": r["note"],
            "dueDate": r["due_date"],
            "status": r["status"] if r["status"] in ("open", "done") else "open",
            "createdAt": r["created_at"],
            "teacherName": r["display_name"] or "Öğretmen",
            "teacherSubject": r["subject"] or "",
            "canDelete": role in ("admin", "super_admin") or r["teacher_user_id"] == uid,
            "canToggle": role in ("admin", "super_admin") or is_homeroom or r["teacher_user_id"] == uid,
        }
        for r in rows
    ]


def _student_parent_status(db, student_id):
    """Öğrenciye bağlı aktif veli hesabı durumu."""
    rows = db.execute(
        "SELECT u.display_name FROM parent_students ps "
        "JOIN users u ON u.id = ps.parent_user_id "
        "WHERE ps.student_id = ? AND COALESCE(u.active, 1) = 1 "
        "ORDER BY u.id ASC",
        (student_id,),
    ).fetchall()
    names = [r["display_name"] for r in rows if r["display_name"]]
    return {"linked": len(rows) > 0, "count": len(rows), "names": names}


def _student_assignment_summary(db, student_id, st):
    """Öğrencinin sınıfına atanmış aktif ödevlerdeki teslim ve başarı özeti.
    Durumlar Ödev Takip ile AYNI kuraldan gelir (odev_takip.py): akıllı
    modda öğrencinin kendi soru sayısı esas alınır, muaf ödevler sayılmaz.
    completionRate = ödev yapma oranı (tam + kısmi/2, son tarihi gelmemiş
    ödevler hariç)."""
    bos = {"total": 0, "submitted": 0, "pending": 0, "completionRate": None, "avgAccuracy": None, "recent": []}
    if not st or not st["class_name"]:
        return bos
    active = db.execute(
        "SELECT a.id, a.title, a.due_date, a.created_at, a.assignment_type FROM assignments a "
        "WHERE a.organization_id = ? AND a.class_name = ? AND a.status = 'active' "
        "ORDER BY a.created_at DESC, a.id DESC",
        (st["organization_id"], st["class_name"]),
    ).fetchall()
    if not active:
        return bos
    durumlar = odev_takip.toplu_durumlar(db, active, [student_id])
    eski_ad = {"tam": "done", "kismi": "partial"}
    total = submitted_cnt = 0
    accs, recent, liste = [], [], []
    for a in active:
        d = durumlar[(a["id"], student_id)]
        if d["durum"] == "muaf":
            continue
        total += 1
        liste.append(d["durum"])
        if d["durum"] in ("tam", "kismi"):
            submitted_cnt += 1
        if d["basari"] is not None:
            accs.append(d["basari"])
        if len(recent) < 5:
            recent.append({
                "id": a["id"],
                "title": a["title"],
                "dueDate": a["due_date"],
                "status": eski_ad.get(d["durum"], "pending"),
                "durum": d["durum"],
                "gec": d["gec"],
                "answered": d["cevaplanan"],
                "questionCount": d["soru"],
                "accuracy": d["basari"],
            })
    if not total:
        return bos
    oran = odev_takip.oran(liste)
    return {
        "total": total,
        "submitted": submitted_cnt,
        "pending": max(0, total - submitted_cnt),
        "completionRate": oran if oran is not None else round(submitted_cnt / total * 100),
        "avgAccuracy": round(sum(accs) / len(accs)) if accs else None,
        "recent": recent,
    }


def _student_exam_strategy(general_results, error_memory):
    """Boş/Yanlış dengesi, yanlışların götürdüğü net ve net istikrarı (volatilite)."""
    if not general_results:
        return None
    # general_results en yeni önde geliyor
    latest = general_results[0]
    etype = (latest.get("examType") or "LGS").upper()
    divisor = 4.0 if any(k in etype for k in ("TYT", "AYT", "YKS", "KPSS")) else 3.0

    def _agg(res_list):
        c = w = b = 0
        for r in res_list:
            for s in (r.get("subjects") or {}).values():
                if not s:
                    continue
                c += int(s.get("correct") or 0)
                w += int(s.get("wrong") or 0)
                b += int(s.get("blank") or 0)
        return c, w, b

    lc, lw, lb = _agg([latest])
    ltot = lc + lw + lb
    lost_net = round(lw / divisor, 2) if lw else 0.0
    dikkat_cnt = ((error_memory or {}).get("counts") or {}).get("Dikkat Hataları", 0)
    dikkat_gain = round(dikkat_cnt * (1.0 + 1.0 / divisor), 2) if dikkat_cnt else 0.0

    if lw >= 8 and lw >= lb * 2:
        profile, label = "risky", "Acele / Tahmin Eğilimli"
        note = (
            f"Son denemede {lw} yanlış, {lb} boş var. Yanlışlar tek başına -{lost_net} net götürdü; "
            "emin olunmayan sorularda boş bırakma ve soru kökü kontrolü neti hızla yükseltir."
        )
    elif lb >= 10 and lb >= lw * 1.5:
        profile, label = "cautious", "Süre / Çekingen Strateji"
        note = (
            f"Son denemede {lb} boş, {lw} yanlış var. Bildiği sorularda tutarlı; "
            "süre yönetimi ve turlama tekniğiyle boşların bir kısmı doğruya çevrilebilir."
        )
    else:
        profile, label = "balanced", "Dengeli Sınav Stratejisi"
        note = (
            f"Son denemede {lc} doğru, {lw} yanlış, {lb} boş ile dengeli bir dağılım var "
            f"(yanlışların nete etkisi: -{lost_net} net)."
        )

    oc, ow, ob = _agg(general_results)
    stability = None
    if len(general_results) >= 3:
        nets = [float(r.get("totalNet") or 0) for r in general_results]
        mean = sum(nets) / len(nets)
        sd = (sum((x - mean) ** 2 for x in nets) / len(nets)) ** 0.5
        sd_r = round(sd, 2)
        if sd_r <= 3.0:
            s_level, s_label = "high", "Çok İstikrarlı"
        elif sd_r <= 6.5:
            s_level, s_label = "mid", "Dengeli"
        else:
            s_level, s_label = "low", "Dalgalı Performans"
        stability = {"stdDev": sd_r, "level": s_level, "label": s_label, "examCount": len(nets)}

    return {
        "penaltyDivisor": int(divisor),
        "latest": {
            "examName": latest.get("examName"),
            "correct": lc, "wrong": lw, "blank": lb, "total": ltot,
            "lostNetByWrong": lost_net,
            "dikkatCount": dikkat_cnt,
            "dikkatGainIfCorrect": dikkat_gain,
            "profile": profile,
            "profileLabel": label,
            "profileNote": note,
        },
        "overall": {
            "correct": oc, "wrong": ow, "blank": ob,
            "lostNetByWrong": round(ow / divisor, 2) if ow else 0.0,
        },
        "stability": stability,
    }


def _student_exam_benchmarks(db, st, general_results):
    """Her Genel Deneme için sınıf ve aynı kademe (okul) ortalamaları (toplam + ders bazlı)."""
    if not st or not general_results:
        return {}
    exam_ids = [r["examId"] for r in general_results]
    ph = ",".join("?" * len(exam_ids))
    rows = db.execute(
        f"SELECT r.exam_id, s.class_name, r.data_json FROM results r "
        f"JOIN students s ON s.id = r.student_id "
        f"WHERE r.exam_id IN ({ph}) AND s.organization_id = ?",
        (*exam_ids, st["organization_id"]),
    ).fetchall()
    my_class = st["class_name"]
    my_grade = _grade_of(my_class)

    acc = {}
    for row in rows:
        eid = row["exam_id"]
        subjs = json.loads(row["data_json"] or "{}").get("subjects", {})
        tot = calc_total_net(subjs)
        bucket = acc.setdefault(eid, {"cls": [], "sch": [], "cls_s": {}, "sch_s": {}})
        if row["class_name"] == my_class:
            bucket["cls"].append(tot)
            for k, v in subjs.items():
                bucket["cls_s"].setdefault(k, []).append(float((v or {}).get("net") or 0))
        if my_grade is not None and _grade_of(row["class_name"]) == my_grade:
            bucket["sch"].append(tot)
            for k, v in subjs.items():
                bucket["sch_s"].setdefault(k, []).append(float((v or {}).get("net") or 0))

    out = {}
    for eid in exam_ids:
        b = acc.get(eid)
        if not b:
            continue
        out[str(eid)] = {
            "classAvgNet": round(sum(b["cls"]) / len(b["cls"]), 2) if b["cls"] else None,
            "schoolAvgNet": round(sum(b["sch"]) / len(b["sch"]), 2) if b["sch"] else None,
            "classSubjectAvgs": {k: round(sum(vs) / len(vs), 2) for k, vs in b["cls_s"].items() if vs},
            "schoolSubjectAvgs": {k: round(sum(vs) / len(vs), 2) for k, vs in b["sch_s"].items() if vs},
        }
    return out


def _student_cumulative_topics(db, student_id):
    """Öğrencinin tüm denemelerindeki kazanım performansını kümülatif birleştirir:
    - chronic: 2+ denemede arka arkaya <%50 kalan kronik zayıf kazanımlar
    - resolved: daha önce <%60 iken son denemede >=%80'e çıkan kapanan açıklar
    - all: tüm kazanımların dönemlik özeti ve trendi."""
    rows = db.execute(
        "SELECT r.exam_id, r.data_json, e.name AS exam_name, e.date AS exam_date, e.data_json AS exam_json "
        "FROM results r JOIN exams e ON e.id = r.exam_id "
        "WHERE r.student_id = ? ORDER BY e.date ASC, e.id ASC",
        (student_id,),
    ).fetchall()
    by_key = {}
    for row in rows:
        exam_data = json.loads(row["exam_json"] or "{}")
        res_data = json.loads(row["data_json"] or "{}")
        qs = build_question_stats(exam_data, [res_data])
        if not qs:
            continue
        ts = build_topic_stats(qs)
        for t in ts:
            key = (t["subjectKey"], t["kazanim"])
            entry = by_key.setdefault(key, {
                "subjectKey": t["subjectKey"],
                "kazanim": t["kazanim"],
                "correct": 0, "wrong": 0, "blank": 0, "total": 0,
                "history": [],
            })
            entry["correct"] += t["correct"]
            entry["wrong"] += t["wrong"]
            entry["blank"] += t["blank"]
            entry["total"] += t["total"]
            entry["history"].append({
                "examId": row["exam_id"],
                "examName": row["exam_name"],
                "examDate": row["exam_date"],
                "rate": t["successRate"],
            })

    if not by_key:
        return {"chronic": [], "resolved": [], "all": []}

    all_items, chronic, resolved = [], [], []
    for entry in by_key.values():
        hist = entry["history"]
        overall = round(entry["correct"] / entry["total"] * 100, 1) if entry["total"] else 0.0
        first_rate = hist[0]["rate"]
        latest_rate = hist[-1]["rate"]
        delta = round(latest_rate - first_rate, 1) if len(hist) >= 2 else 0.0
        consec_weak = 0
        for h in reversed(hist):
            if h["rate"] < 50:
                consec_weak += 1
            else:
                break
        had_weak_before = any(h["rate"] < 60 for h in hist[:-1])
        if len(hist) >= 2 and (consec_weak >= 2 or (overall < 50 and latest_rate < 50)):
            status = "chronic"
        elif len(hist) >= 2 and had_weak_before and latest_rate >= 80:
            status = "resolved"
        elif len(hist) >= 2 and delta >= 15:
            status = "improving"
        elif len(hist) >= 2 and delta <= -15:
            status = "declining"
        else:
            status = "stable"

        item = {
            "subjectKey": entry["subjectKey"],
            "kazanim": entry["kazanim"],
            "examCount": len(hist),
            "correct": entry["correct"],
            "wrong": entry["wrong"],
            "blank": entry["blank"],
            "total": entry["total"],
            "overallRate": overall,
            "firstRate": first_rate,
            "latestRate": latest_rate,
            "delta": delta,
            "consecutiveWeak": consec_weak,
            "status": status,
        }
        all_items.append(item)
        if status == "chronic":
            chronic.append(item)
        elif status == "resolved":
            resolved.append(item)

    chronic.sort(key=lambda x: (x["overallRate"], -x["examCount"]))
    resolved.sort(key=lambda x: -x["delta"])
    all_items.sort(key=lambda x: (0 if x["status"] == "chronic" else 1, x["overallRate"], -x["examCount"]))
    return {"chronic": chronic[:12], "resolved": resolved[:10], "all": all_items[:60]}


def _student_class_latest_nets(db, st, general_results):
    """Hedef Simülatörü için en son Genel Denemedeki sınıf net dağılımı (anonim sayılar)."""
    if not st or not st["class_name"] or not general_results:
        return []
    latest_exam_id = general_results[0]["examId"]
    rows = db.execute(
        "SELECT r.data_json FROM results r JOIN students s ON s.id = r.student_id "
        "WHERE r.exam_id = ? AND s.organization_id = ? AND s.class_name = ?",
        (latest_exam_id, st["organization_id"], st["class_name"]),
    ).fetchall()
    nets = [calc_total_net(json.loads(r["data_json"] or "{}").get("subjects", {})) for r in rows]
    nets.sort(reverse=True)
    return nets


def _student_skills_and_practice(db, student_id):
    """Öğrencinin beceri ustalık haritası (student_skills) ve pratik soru çözümü özeti."""
    skills_list = []
    try:
        rows = db.execute(
            "SELECT ss.skill_id, sk.name, ss.mastery_percentage, ss.attempts_count, "
            "ss.distinct_patterns_count, ss.mastery_confirmed, ss.confirmed_at, ss.updated_at "
            "FROM student_skills ss JOIN skills sk ON sk.id = ss.skill_id "
            "WHERE ss.student_id = ? ORDER BY ss.mastery_percentage ASC, ss.attempts_count DESC LIMIT 30",
            (student_id,),
        ).fetchall()
        for r in rows:
            skills_list.append({
                "skillId": r["skill_id"],
                "name": r["name"],
                "masteryPercentage": round(float(r["mastery_percentage"] or 0), 1),
                "attemptsCount": r["attempts_count"] or 0,
                "distinctPatternsCount": r["distinct_patterns_count"] or 0,
                "masteryConfirmed": bool(r["mastery_confirmed"]),
                "updatedAt": r["updated_at"],
            })
    except sqlite3.OperationalError:
        skills_list = []

    confirmed_cnt = sum(1 for x in skills_list if x["masteryConfirmed"])
    avg_mastery = round(sum(x["masteryPercentage"] for x in skills_list) / len(skills_list), 1) if skills_list else None
    skills_summary = {
        "totalSkills": len(skills_list),
        "confirmedCount": confirmed_cnt,
        "avgMastery": avg_mastery,
        "skills": skills_list,
    }

    practice_summary = {"totalAttempts": 0, "correctCount": 0, "accuracyRate": None, "lastAttemptAt": None}
    try:
        prow = db.execute(
            "SELECT COUNT(*) AS total, SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END) AS cor, "
            "MAX(answered_at) AS last_at FROM student_question_attempts WHERE student_id = ?",
            (student_id,),
        ).fetchone()
        if prow and (prow["total"] or 0) > 0:
            tot = int(prow["total"])
            cor = int(prow["cor"] or 0)
            practice_summary = {
                "totalAttempts": tot,
                "correctCount": cor,
                "accuracyRate": round(cor / tot * 100),
                "lastAttemptAt": prow["last_at"],
            }
    except sqlite3.OperationalError:
        pass
    return skills_summary, practice_summary


@app.route("/api/teacher/student/<int:student_id>")
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_teacher_student_detail(student_id):
    """Öğretmenin kendi sınıfındaki tek bir öğrencinin ayrıntılı raporu."""
    db = get_db()
    if not can_view_student_readonly(db, student_id):
        return jsonify({"error": "Bu öğrenciye erişim yetkiniz yok."}), 403
    exam_id = request.args.get("exam_id", type=int)
    report = _build_student_report(db, student_id, exam_id=exam_id)
    if not report:
        return jsonify({"error": "Öğrenci kaydı bulunamadı."}), 404
    report["masteryTrend"] = _build_mastery_trend(db, student_id)
    st = db.execute("SELECT class_name, organization_id FROM students WHERE id = ?", (student_id,)).fetchone()
    gen = report.get("generalResults") or []
    report["examRanks"] = {
        str(r["examId"]): _exam_ranks(db, r["examId"], st, r["totalNet"])
        for r in gen
    } if st else {}
    report["mySubject"] = _session_teacher_subject_key(db)
    report["teacherNotes"] = _student_teacher_notes(db, student_id, st)
    report["parentStatus"] = _student_parent_status(db, student_id)
    report["assignmentSummary"] = _student_assignment_summary(db, student_id, st)
    report["examStrategy"] = _student_exam_strategy(gen, report.get("errorMemory"))
    report["examBenchmarks"] = _student_exam_benchmarks(db, st, gen)
    report["cumulativeTopics"] = _student_cumulative_topics(db, student_id)
    report["classLatestNets"] = _student_class_latest_nets(db, st, gen)
    skills_sum, practice_sum = _student_skills_and_practice(db, student_id)
    report["skillsSummary"] = skills_sum
    report["practiceSummary"] = practice_sum
    return jsonify(report)


@app.route("/api/teacher/student/<int:student_id>/exam/<int:exam_id>/questions")
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_teacher_student_exam_questions(student_id, exam_id):
    """Bir öğrencinin seçili denemedeki soru-soru D/Y/B haritası ve
    sınıf doğru yapılma oranına göre 'Kolay Soru Kaybı' analizi."""
    db = get_db()
    if not can_view_student_readonly(db, student_id):
        return jsonify({"error": "Bu öğrenciye erişim yetkiniz yok."}), 403
    st = db.execute("SELECT id, class_name, organization_id FROM students WHERE id = ?", (student_id,)).fetchone()
    if not st:
        return jsonify({"error": "Öğrenci bulunamadı."}), 404
    row = db.execute(
        "SELECT r.data_json, e.name AS exam_name, e.date AS exam_date, e.data_json AS exam_json "
        "FROM results r JOIN exams e ON e.id = r.exam_id "
        "WHERE r.student_id = ? AND r.exam_id = ?",
        (student_id, exam_id),
    ).fetchone()
    if not row:
        return jsonify({"error": "Bu deneme için öğrenci sonucu bulunamadı."}), 404

    res_subjs = json.loads(row["data_json"] or "{}").get("subjects", {})
    exam_data = json.loads(row["exam_json"] or "{}")
    topic_map = exam_data.get("topicMap") or {}

    # Sınıf arkadaşlarının aynı denemedeki cevapları (soru bazlı sınıf başarı % için)
    cls_rows = db.execute(
        "SELECT r.data_json FROM results r JOIN students s ON s.id = r.student_id "
        "WHERE r.exam_id = ? AND s.organization_id = ? AND s.class_name = ?",
        (exam_id, st["organization_id"], st["class_name"]),
    ).fetchall()
    cls_subjs_list = [json.loads(cr["data_json"] or "{}").get("subjects", {}) for cr in cls_rows]

    order = ["turkce", "inkilap", "sosyal", "din", "ingilizce", "matematik", "fen"]
    subj_keys = sorted(
        {k for k, v in res_subjs.items() if (v or {}).get("answers")},
        key=lambda k: (order.index(k) if k in order else 99, k),
    )

    subjects_out = []
    tot_q = c_cnt = w_cnt = b_cnt = easy_loss_cnt = 0
    for sk in subj_keys:
        answers = (res_subjs.get(sk) or {}).get("answers") or []
        t_entries = topic_map.get(sk) or []
        q_list = []
        for idx, ans in enumerate(answers):
            if ans not in ("D", "Y", "B"):
                continue
            tot_q += 1
            if ans == "D":
                c_cnt += 1
            elif ans == "Y":
                w_cnt += 1
            else:
                b_cnt += 1

            cls_c = cls_t = 0
            for cs in cls_subjs_list:
                ca = (cs.get(sk) or {}).get("answers")
                if ca and idx < len(ca) and ca[idx] in ("D", "Y", "B"):
                    cls_t += 1
                    if ca[idx] == "D":
                        cls_c += 1
            cls_rate = round(cls_c / cls_t * 100) if cls_t >= 2 else None
            easy_loss = bool(ans in ("Y", "B") and cls_rate is not None and cls_rate >= 70)
            if easy_loss:
                easy_loss_cnt += 1

            t_entry = t_entries[idx] if idx < len(t_entries) and isinstance(t_entries[idx], dict) else {}
            q_list.append({
                "no": t_entry.get("dizilim") or (idx + 1),
                "status": ans,
                "kazanim": t_entry.get("kazanim") or None,
                "classCorrectRate": cls_rate,
                "easyLoss": easy_loss,
            })
        if q_list:
            subjects_out.append({"subjectKey": sk, "questions": q_list})

    return jsonify({
        "examId": exam_id,
        "examName": row["exam_name"],
        "examDate": row["exam_date"],
        "hasAnswers": tot_q > 0,
        "totalQuestions": tot_q,
        "correctCount": c_cnt,
        "wrongCount": w_cnt,
        "blankCount": b_cnt,
        "easyLossCount": easy_loss_cnt,
        "subjects": subjects_out,
    })


@app.route("/api/teacher/student/<int:student_id>/notes", methods=["GET", "POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_teacher_student_notes(student_id):
    db = get_db()
    if not can_view_student_readonly(db, student_id):
        return jsonify({"error": "Bu öğrenciye erişim yetkiniz yok."}), 403
    st = db.execute("SELECT class_name, organization_id FROM students WHERE id = ?", (student_id,)).fetchone()
    if not st:
        return jsonify({"error": "Öğrenci bulunamadı."}), 404
    if request.method == "GET":
        return jsonify({"notes": _student_teacher_notes(db, student_id, st)})
    data = request.get_json(silent=True) or {}
    note = (data.get("note") or "").strip()[:1000]
    category = (data.get("category") or "genel").strip()[:40]
    raw_due = (data.get("dueDate") or "").strip()[:10]
    due_date = raw_due if re.match(r"^\d{4}-\d{2}-\d{2}$", raw_due) else None
    if not note:
        return jsonify({"error": "Not metni boş olamaz."}), 400
    _ensure_teacher_notes_table(db)
    db.execute(
        "INSERT INTO teacher_student_notes (organization_id, student_id, teacher_user_id, category, note, due_date, status, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (st["organization_id"], student_id, session["user_id"], category, note, due_date, "open", datetime.now().isoformat(timespec="seconds")),
    )
    db.commit()
    return jsonify({"ok": True, "notes": _student_teacher_notes(db, student_id, st)})


@app.route("/api/teacher/student/<int:student_id>/notes/<int:note_id>", methods=["PATCH", "DELETE"])
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_teacher_delete_student_note(student_id, note_id):
    db = get_db()
    if not can_view_student_readonly(db, student_id):
        return jsonify({"error": "Bu öğrenciye erişim yetkiniz yok."}), 403
    st = db.execute("SELECT class_name, organization_id FROM students WHERE id = ?", (student_id,)).fetchone()
    _ensure_teacher_notes_table(db)
    row = db.execute("SELECT teacher_user_id, COALESCE(status, 'open') AS status FROM teacher_student_notes WHERE id = ? AND student_id = ?", (note_id, student_id)).fetchone()
    if not row:
        return jsonify({"error": "Not bulunamadı."}), 404
    is_homeroom = session.get("role") == "teacher" and st and session.get("homeroom_class_name") == st["class_name"]
    if request.method == "PATCH":
        if session.get("role") not in ("admin", "super_admin") and not is_homeroom and row["teacher_user_id"] != session.get("user_id"):
            return jsonify({"error": "Bu hedefin durumunu güncelleme yetkiniz yok."}), 403
        data = request.get_json(silent=True) or {}
        new_status = data.get("status")
        if new_status not in ("open", "done"):
            new_status = "done" if row["status"] == "open" else "open"
        db.execute("UPDATE teacher_student_notes SET status = ? WHERE id = ?", (new_status, note_id))
        db.commit()
        return jsonify({"ok": True, "notes": _student_teacher_notes(db, student_id, st)})
    if session.get("role") not in ("admin", "super_admin") and row["teacher_user_id"] != session.get("user_id"):
        return jsonify({"error": "Yalnızca kendi eklediğiniz notu silebilirsiniz."}), 403
    db.execute("DELETE FROM teacher_student_notes WHERE id = ?", (note_id,))
    db.commit()
    return jsonify({"ok": True, "notes": _student_teacher_notes(db, student_id, st)})


@app.route("/api/teacher/homeroom/overview")
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_teacher_homeroom_overview():
    """Sınıf rehber öğretmeninin (veya yöneticinin) tek bir sınıf için bütünsel
    katılım, net, ödev tamamlama ve veli bağlantı özeti."""
    db = get_db()
    org_id, own, school_wide = _summary_scope(db)
    req_cls = (request.args.get("class_name") or "").strip()
    homeroom = session.get("homeroom_class_name") if session.get("role") == "teacher" else None
    cls_name = req_cls or homeroom or (own[0] if own else None)
    if not cls_name or not _can_view_class(own, school_wide, cls_name):
        return jsonify({"error": "Rehber sınıf bulunamadı veya erişim yetkiniz yok."}), 403
    students = db.execute(
        "SELECT id, school_number, first_name, last_name, class_name FROM students "
        "WHERE organization_id = ? AND class_name = ? ORDER BY last_name, first_name",
        (org_id, cls_name),
    ).fetchall()
    grade = _grade_of_class(cls_name)
    exams, results_by_exam, _, _ = _load_general_exam_data(db, org_id)
    g_exams = _exams_for_grade(exams, grade) if grade else []
    parent_linked = {
        r[0] for r in db.execute(
            "SELECT DISTINCT ps.student_id FROM parent_students ps "
            "JOIN students s ON s.id = ps.student_id "
            "JOIN users u ON u.id = ps.parent_user_id "
            "WHERE s.organization_id = ? AND s.class_name = ? AND COALESCE(u.active, 1) = 1",
            (org_id, cls_name),
        ).fetchall()
    }
    active_rows = db.execute(
        "SELECT id, due_date, created_at, assignment_type FROM assignments "
        "WHERE organization_id = ? AND class_name = ? AND status = 'active'",
        (org_id, cls_name),
    ).fetchall()
    active_assignments = [r["id"] for r in active_rows]
    # "Yaptığı ödev" = tam ya da kısmi (Ödev Takip ile aynı kural; kontrol
    # listesi ödevlerinde öğretmenin işareti).
    sub_counts = collections.Counter(
        sid for (_aid, sid), d in odev_takip.toplu_durumlar(db, active_rows, [s["id"] for s in students]).items()
        if d["durum"] in ("tam", "kismi")
    )
    _ensure_teacher_notes_table(db)
    note_counts = {
        r["student_id"]: r["cnt"]
        for r in db.execute(
            "SELECT student_id, COUNT(*) cnt FROM teacher_student_notes WHERE organization_id = ? GROUP BY student_id",
            (org_id,),
        ).fetchall()
    }
    out_students = []
    for s in students:
        sid = s["id"]
        entered_nets = []
        for ge in reversed(g_exams):
            rmap = results_by_exam.get(ge["id"], {})
            if sid in rmap:
                entered_nets.append(calc_total_net(rmap[sid]))
        out_students.append({
            "id": sid,
            "schoolNumber": s["school_number"] or "",
            "name": f"{s['first_name'] or ''} {s['last_name'] or ''}".strip(),
            "enteredExams": len(entered_nets),
            "totalExams": len(g_exams),
            "missedExams": max(0, len(g_exams) - len(entered_nets)),
            "latestNet": entered_nets[-1] if entered_nets else None,
            "avgNet": round(sum(entered_nets) / len(entered_nets), 2) if entered_nets else None,
            "assignmentsSubmitted": sub_counts.get(sid, 0),
            "assignmentsTotal": len(active_assignments),
            "hasParent": sid in parent_linked,
            "notesCount": note_counts.get(sid, 0),
        })
    return jsonify({
        "className": cls_name,
        "isHomeroom": bool(homeroom and homeroom == cls_name),
        "totalExams": len(g_exams),
        "totalAssignments": len(active_assignments),
        "parentLinkedCount": sum(1 for x in out_students if x["hasParent"]),
        "students": out_students,
    })


@app.route("/api/teacher/student/<int:student_id>/skills")
@login_required(role=("teacher", "admin", "super_admin"), permission="students.view")
def api_teacher_student_skills(student_id):
    """admin-panel-soru-havuzu-2 bölüm 10.6: bir öğrencinin beceri bazlı
    mastery durumu - aynı can_view_student ile IDOR korumalı (bkz.
    api_teacher_student_detail ile aynı desen). Henüz bir dashboard'a
    bağlanmadı (bölüm 10.13/10.14, ayrı bir iş) - bu, veri katmanının
    (10.6) test edilebilir/erişilebilir olması için minimal bir okuma ucu."""
    db = get_db()
    if not can_view_student_readonly(db, student_id):
        return jsonify({"error": "Bu öğrenciye erişim yetkiniz yok."}), 403
    rows = db.execute(
        "SELECT ss.skill_id, sk.name, ss.mastery_percentage, ss.attempts_count, "
        "ss.distinct_patterns_count, ss.mastery_confirmed, ss.confirmed_at, ss.updated_at "
        "FROM student_skills ss JOIN skills sk ON sk.id = ss.skill_id "
        "WHERE ss.student_id = ? ORDER BY ss.mastery_percentage ASC",
        (student_id,),
    ).fetchall()
    return jsonify({"skills": [dict(r) | {"mastery_confirmed": bool(r["mastery_confirmed"])} for r in rows]})


@app.route("/api/teacher/message", methods=["POST"])
@login_required()
def api_teacher_send_message():
    """Öğretmenin tek öğrenciye, seçili şubeye veya hedef öğrenci grubuna mesaj
    göndermesi; isteğe bağlı olarak bağlı veli hesaplarına da bildirim düşürür."""
    if session.get("role") not in ("teacher", "admin", "super_admin"):
        return jsonify({"error": "Bu işlem için yetkiniz yok."}), 403
    db = get_db()
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()[:500]
    if not message:
        return jsonify({"error": "Mesaj metni gerekli."}), 400

    raw_ids = []
    if data.get("studentId"):
        raw_ids = [int(data["studentId"])]
    elif isinstance(data.get("studentIds"), list) and data["studentIds"]:
        raw_ids = [int(x) for x in data["studentIds"] if str(x).isdigit()]
    elif data.get("className"):
        org_id = _effective_org_id(db)
        cls_rows = db.execute(
            "SELECT id FROM students WHERE organization_id = ? AND class_name = ?",
            (org_id, str(data["className"]).strip()),
        ).fetchall()
        raw_ids = [r["id"] for r in cls_rows]

    target_ids = []
    seen = set()
    for sid in raw_ids:
        if sid not in seen and can_view_student(db, sid):
            seen.add(sid)
            target_ids.append(sid)

    if not target_ids:
        return jsonify({"error": "Mesaj gönderilecek yetkili öğrenci bulunamadı."}), 400

    now_iso = datetime.now().isoformat(timespec="seconds")
    uid = session["user_id"]
    db.executemany(
        "INSERT INTO teacher_messages (student_id, teacher_user_id, message, created_at) VALUES (?,?,?,?)",
        [(sid, uid, message, now_iso) for sid in target_ids],
    )

    parent_count = 0
    if data.get("notifyParents"):
        u_row = db.execute("SELECT display_name FROM users WHERE id = ?", (uid,)).fetchone()
        t_name = (u_row["display_name"] if u_row else None) or "Öğretmen"
        notif_cols = {r[1] for r in db.execute("PRAGMA table_info(notifications)").fetchall()}
        has_link = "link" in notif_cols
        ph = ",".join("?" * len(target_ids))
        p_rows = db.execute(
            f"SELECT DISTINCT ps.parent_user_id, s.first_name, s.last_name "
            f"FROM parent_students ps JOIN students s ON s.id = ps.student_id "
            f"JOIN users u ON u.id = ps.parent_user_id "
            f"WHERE ps.student_id IN ({ph}) AND COALESCE(u.active, 1) = 1",
            tuple(target_ids),
        ).fetchall()
        by_parent = {}
        for pr in p_rows:
            by_parent.setdefault(pr["parent_user_id"], []).append(f"{pr['first_name'] or ''} {pr['last_name'] or ''}".strip())
        for pid, s_names in by_parent.items():
            title = f"{t_name} öğretmeninden mesaj ({', '.join(s_names)})"
            if has_link:
                db.execute(
                    "INSERT INTO notifications (user_id, type, title, message, is_read, created_at, link) VALUES (?,?,?,?,0,?,?)",
                    (pid, "veli_bildirim", title, message, now_iso, "/veli.html"),
                )
            else:
                db.execute(
                    "INSERT INTO notifications (user_id, type, title, message, is_read, created_at) VALUES (?,?,?,?,0,?)",
                    (pid, "veli_bildirim", title, message, now_iso),
                )
            parent_count += 1

    db.commit()
    return jsonify({"ok": True, "sentCount": len(target_ids), "parentCount": parent_count})


# ============================================================
# API: Ödev (Assignment) modülü
# ============================================================
# Icerik kaynagi HER ZAMAN question_bank (status='approved') - bkz.
# assignments tablosunun yorumu. Scope: TEACHER=ASSIGNED (sadece kendi
# class_name'i - teacher_class_list ile ayni desen), SCHOOL_ADMIN/
# SUPER_ADMIN=ORGANIZATION (org icindeki HERHANGI bir sinif).

@app.route("/api/teacher/question-bank/approved")
@login_required(role=("teacher", "admin", "super_admin"), permission="questions.view")
def api_teacher_approved_questions():
    """Ogretmenin odev olustururken secebilecegi sorularin sade listesi -
    tam admin soru bankasi ekranindan FARKLI, kasitli olarak basit bir
    secim listesi. Iki kaynagi birlestirir (edupusula-drive-entegrasyon-
    prompt.md bolum 5): native_db (published, eskisi gibi) + drive_havuzu
    (Aktif durumundaki Drive Soru Havuzu sorulari, bkz. soru_havuzu_merge).
    Drive sorulari SADECE bu uc icin eklendi - auto/otomatik ve
    smart/akilli mod dropdown'lari (populateAssignmentSubjectSelects)
    bilerek degistirilmedi, onlar hala sadece native_db'yi kullaniyor
    (Faz 7/8'in kapsami)."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    return jsonify(_teacher_question_pool(db, org_id))


def _norm_difficulty(value):
    """'Kolay' / 'kolay' / ' ORTA ' -> 'kolay' | 'orta' | 'zor'; tanınmayan -> None."""
    v = (str(value or "")).strip().lower()
    return v if v in ("kolay", "orta", "zor") else None


def _teacher_question_pool(db, org_id):
    """Öğretmenin ödevde kullanabileceği soruların birleşik listesi (native
    published + Drive havuzu 'Aktif'). Her öğe kart/önizleme için gereken
    her şeyi taşır: value ("native:ID" | "drive:REF"), imageUrl, zorluk
    (kolay/orta/zor ya da None), kazanım kodu/adı. Ödev ekranı, AI ile
    hazırlama ve yayın öncesi önizleme aynı listeyi kullanır."""
    rows = db.execute(
        "SELECT qb.id, qb.display_code, qb.question_text, qb.image_path, qb.subject_id, "
        "qb.topic_id, qb.difficulty, qb.grade_level, s.name as subject_name, t.name as topic_name "
        "FROM question_bank qb LEFT JOIN subjects s ON s.id = qb.subject_id "
        "LEFT JOIN topics t ON t.id = qb.topic_id "
        "WHERE qb.organization_id = ? AND qb.status = 'published' "
        "ORDER BY s.name, qb.display_code",
        (org_id,),
    ).fetchall()
    # Native soruların kazanım etiketleri (birincil etiket önce).
    native_kazanim = {}
    try:
        for t in db.execute(
            "SELECT qct.question_id, n.code, n.name FROM question_curriculum_tags qct "
            "JOIN curriculum_nodes n ON n.id = qct.curriculum_node_id "
            "JOIN question_bank qb ON qb.id = qct.question_id "
            "WHERE qb.organization_id = ? AND qb.status = 'published' AND n.level = 'kazanim' "
            "ORDER BY qct.is_primary DESC, qct.weight DESC",
            (org_id,),
        ).fetchall():
            native_kazanim.setdefault(t["question_id"], (t["code"], t["name"]))
    except sqlite3.Error:
        native_kazanim = {}

    native_items = []
    for r in rows:
        kod, ad = native_kazanim.get(r["id"], (None, None))
        native_items.append({
            "kaynak": "native_db", "value": f"native:{r['id']}",
            "id": r["id"], "driveReferansId": None, "driveFileId": None,
            "displayCode": r["display_code"],
            "questionText": r["question_text"], "hasImage": bool(r["image_path"]),
            "imageUrl": f"/api/teacher/question-image/{r['id']}" if r["image_path"] else None,
            "subjectId": r["subject_id"], "subjectName": r["subject_name"],
            "topicId": r["topic_id"], "topicName": r["topic_name"],
            "difficulty": _norm_difficulty(r["difficulty"]),
            "kazanimKodu": kod, "kazanimAdi": ad,
            "gradeLevel": (str(r["grade_level"]).strip() or None) if r["grade_level"] is not None else None,
        })

    # Drive sorularinin dersi metin olarak gelir ("Matematik"); otomatik/akilli
    # mod ders listesi subjectId ile calistigi icin ayni adli native derse
    # eslenir. Eslesme yoksa subjectId None kalir (sadece manuel secimde gorunur).
    subject_ids_by_name = {}
    for srow in db.execute("SELECT id, name FROM subjects ORDER BY id").fetchall():
        key = (srow["name"] or "").strip().lower()
        if key and key not in subject_ids_by_name:
            subject_ids_by_name[key] = srow["id"]

    drive_items = []
    for d in soru_havuzu_merge.fetch_drive_questions_as_dto():
        sinif = d.get("sinif_duzeyi")
        drive_items.append({
            "kaynak": "drive_havuzu", "value": f"drive:{d['soru_referans_id']}",
            "id": None, "driveReferansId": d["soru_referans_id"], "driveFileId": d["drive_file_id"],
            "displayCode": d["display_id"], "questionText": None, "hasImage": bool(d["drive_file_id"]),
            "imageUrl": d.get("gorsel_url"),
            "subjectId": subject_ids_by_name.get((d["ders"] or "").strip().lower()), "subjectName": d["ders"],
            "topicId": None, "topicName": d["konu_adi"],
            "difficulty": _norm_difficulty(d["zorluk_derecesi"]),
            "kazanimKodu": d.get("kazanim_kodu"), "kazanimAdi": d.get("kazanim_adi"),
            "gradeLevel": (str(sinif).strip() or None) if sinif is not None else None,
        })

    return native_items + drive_items


@app.route("/api/teacher/question-image/<int:question_id>")
@login_required(role=("teacher", "admin", "super_admin"), permission="questions.view")
def api_teacher_question_image(question_id):
    """Ödev ekranındaki soru kartı/önizleme görseli. Admin ucu
    (/api/admin/question-bank/image) öğretmene 403 verdiği için ayrı uç;
    yalnızca kendi okulunun YAYINLANMIŞ sorularını sunar."""
    db = get_db()
    org_id = _effective_org_id(db)
    row = db.execute(
        "SELECT image_path, organization_id, status FROM question_bank WHERE id=?", (question_id,)
    ).fetchone()
    if (not row or org_id is None or row["organization_id"] != org_id
            or row["status"] != "published" or not row["image_path"]):
        return jsonify({"error": "Bulunamadı."}), 404
    resp = send_from_directory(QUESTION_IMAGES_DIR, os.path.basename(row["image_path"]))
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


def _teacher_can_use_class(class_name):
    """Oturumdaki kullanici (teacher/admin/super_admin) verilen sinifa odev
    verebilir mi? Admin/super_admin icin sinir yok (ORGANIZATION scope -
    org filtresi zaten cagiran tarafta uygulaniyor); teacher icin
    get_allowed_student_ids ile AYNI teacher_class_list mantigi (ASSIGNED scope)."""
    if session.get("role") in ("admin", "super_admin"):
        return True
    allowed = teacher_effective_classes(session.get("class_name"), session.get("homeroom_class_name"))
    return allowed is None or class_name in allowed


def _class_grade(class_name):
    """Sube adindan sinif duzeyini cikarir: "7/A", "7-A", "7A", "7. Sınıf A" -> "7".
    Bulamazsa None (cagiran taraf sinif filtresini uygulamaz)."""
    m = re.match(r"\s*(\d{1,2})", class_name or "")
    return m.group(1) if m else None


# Coktan secmeli cevaplarin harf olarak karsilastirilmasi: "A", "a", "A)",
# "(A)", "A şıkkı", "C) -11" hepsi ayni harfe indirgenir. Harf olmayan
# cevaplar (acik uclu) eskisi gibi buyuk/kucuk harf duyarsiz tam esitlikle
# karsilastirilir.
_CEVAP_HARF_RE = re.compile(r"^\(?\s*([A-Ea-e])\s*(?:[\)\.\-:]|\s|$)")


def _cevap_esit(verilen, dogru):
    v = (verilen or "").strip()
    d = (dogru or "").strip()
    if not v or not d:
        return False
    mv = _CEVAP_HARF_RE.match(v)
    md = _CEVAP_HARF_RE.match(d)
    if mv and md:
        return mv.group(1).upper() == md.group(1).upper()
    return v.lower() == d.lower()


def _auto_select_drive_questions(subject_name, topic_name, difficulty, exclude_ids=None, grade_level=None):
    """Faz 7 (edupusula-drive-entegrasyon-prompt.md bölüm 6): otomatik ödev
    modunun Drive Soru Havuzu tarafı. subject_id/topic_id native'in
    INTEGER FK'leri olduğu için, çağıran taraf bunları ÖNCE isme çözümleyip
    buraya subject_name/topic_name (string) olarak vermeli - iki kaynağın
    kod şemaları eşleşmediğinden (bkz. soru_havuzu_merge.py'deki keşif notu)
    eşleştirme İSİM bazlı yapılıyor. count LIMIT'i burada UYGULANMIYOR -
    çağıran taraf native ile Drive adaylarını BİRLEŞTİRİP karıştırdıktan
    sonra kendi kesiyor (bkz. api_teacher_create_assignment 'auto' dalı)."""
    exclude_ids = exclude_ids or set()
    items = soru_havuzu_merge.fetch_drive_questions_as_dto(sinif_duzeyi=grade_level, ders=subject_name)
    if topic_name:
        items = [i for i in items if (i.get("konu_adi") or "").strip().lower() == topic_name.strip().lower()]
    if difficulty:
        items = [i for i in items if (i.get("zorluk_derecesi") or "").strip().lower() == difficulty.strip().lower()]
    return [i for i in items if i["soru_referans_id"] not in exclude_ids]


def _auto_select_questions(db, org_id, subject_id, topic_id, difficulty, count, exclude_ids=None, grade_level=None):
    """admin-panel-soru-havuzu-2 bölüm 10.7 (Otomatik ödev): öğretmenin
    verdiği filtrelere uyan `count` kadar yayınlanmış soru seçer. Yeterli
    soru yoksa BULUNAN kadarıyla döner (çağıran taraf sayıyı kontrol eder) -
    sessizce eksik bir ödev oluşturmak yerine."""
    exclude_ids = exclude_ids or set()
    query = "SELECT id FROM question_bank WHERE organization_id=? AND status='published' "
    params = [org_id]
    if subject_id:
        query += "AND subject_id=? "
        params.append(subject_id)
    if topic_id:
        query += "AND topic_id=? "
        params.append(topic_id)
    if difficulty:
        query += "AND difficulty=? "
        params.append(difficulty)
    if grade_level:
        # grade_level eski kayitlarda hic yazilmamis olabilir (bkz. init_db
        # notu) - sinifi bilinmeyen sorular disarida birakilmaz, sadece
        # BASKA bir sinifa ait oldugu bilinenler elenir.
        query += "AND (grade_level=? OR grade_level IS NULL OR grade_level='') "
        params.append(str(grade_level))
    if exclude_ids:
        query += f"AND id NOT IN ({','.join('?' * len(exclude_ids))}) "
        params += list(exclude_ids)
    query += "ORDER BY RANDOM() LIMIT ?"
    params.append(count)
    return [r["id"] for r in db.execute(query, params).fetchall()]


def _find_similar_drive_question(subject_name, grade_level, skill_name, difficulty, exclude_ids=None):
    """Faz 8 (edupusula-drive-entegrasyon-prompt.md bölüm 6): akıllı atamanın
    Drive tarafı. skill_name (native skills.name) ile Drive'ın kazanim_adi/
    konu_adi alanları BİREBİR metin eşitliğiyle karşılaştırılır - iki
    taksonomi BAĞIMSIZ yazıldığı için (bkz. soru_havuzu_merge.py'deki keşif
    notu) bu eşleşme SIK ÇALIŞMAYABİLİR; bulunamazsa None döner ve çağıran
    taraf (aşağıdaki _smart_select_questions_for_student) sadece o soruyu
    atlar, hiçbir şey UYDURULMAZ. Genel bir ders/sınıf bazlı Drive
    tamamlaması ayrı bir 'filler' aşamasında (aynı fonksiyonun sonunda)
    yapılır."""
    exclude_ids = exclude_ids or set()
    items = soru_havuzu_merge.fetch_drive_questions_as_dto(sinif_duzeyi=grade_level, ders=subject_name)
    if skill_name:
        name_lower = skill_name.strip().lower()
        matches = [
            i for i in items
            if (i.get("kazanim_adi") or "").strip().lower() == name_lower
            or (i.get("konu_adi") or "").strip().lower() == name_lower
        ]
        if not matches:
            return None
        items = matches
    if difficulty:
        filtered = [i for i in items if (i.get("zorluk_derecesi") or "").strip().lower() == difficulty.strip().lower()]
        if filtered:
            items = filtered
    items = [i for i in items if i["soru_referans_id"] not in exclude_ids]
    return items[0] if items else None


def _smart_select_questions_for_student(db, org_id, student_id, subject_id, grade_level, count):
    """admin-panel-soru-havuzu-2 bölüm 10.7 (Akıllı ödev): bu öğrencinin
    (varsa) en zayıf becerilerinden başlayarak, her biri için bölüm 10.8'in
    aynı gevşeme algoritmasıyla bir soru seçer - mastery verisi olmayan bir
    öğrenci için (henüz hiç çözüm geçmişi yok) rastgele/filtre gevşetilmiş
    seçime düşer (bkz. _auto_select_questions çağrısı en sonda).

    Faz 8 (bölüm 6): native'de o zayıf beceriye uygun soru YOKSA, Drive
    havuzunda AYNI beceri adına (best-effort isim eşleşmesi) sahip bir soru
    denenir; o da yoksa filler aşamasında native + Drive'ın genel (beceri
    bağımsız) ders/sınıf havuzundan tamamlanır. Dönüş artık ham question_bank
    id listesi değil, {"kaynak":..., ...} sözlük listesi (bkz.
    api_teacher_create_assignment'taki birleşik insert döngüsü)."""
    weak_skills = db.execute(
        "SELECT ss.skill_id FROM student_skills ss "
        "JOIN question_skills qs ON qs.skill_id = ss.skill_id "
        "JOIN question_bank qb ON qb.id = qs.question_id AND qb.subject_id = ? AND qb.organization_id = ? "
        "WHERE ss.student_id = ? GROUP BY ss.skill_id ORDER BY ss.mastery_percentage ASC LIMIT ?",
        (subject_id, org_id, student_id, count),
    ).fetchall()

    subject_row = db.execute("SELECT name FROM subjects WHERE id=?", (subject_id,)).fetchone()
    subject_name = subject_row["name"] if subject_row else None

    selected = []
    seen_native = set()
    seen_drive = set()
    for row in weak_skills:
        qid = _find_similar_question(
            db, org_id, subject_id, grade_level, None, row["skill_id"], "orta", exclude_ids=seen_native,
        )
        if qid:
            selected.append({"kaynak": "native_db", "question_bank_id": qid})
            seen_native.add(qid)
            continue
        if subject_name:
            skill_row = db.execute("SELECT name FROM skills WHERE id=?", (row["skill_id"],)).fetchone()
            drive_match = _find_similar_drive_question(
                subject_name, grade_level, skill_row["name"] if skill_row else None, "orta", exclude_ids=seen_drive,
            )
            if drive_match:
                selected.append({
                    "kaynak": "drive_havuzu",
                    "drive_soru_referans_id": drive_match["soru_referans_id"],
                    "drive_file_id": drive_match["drive_file_id"],
                })
                seen_drive.add(drive_match["soru_referans_id"])

    if len(selected) < count:
        filler = _auto_select_questions(
            db, org_id, subject_id, None, None, count - len(selected), exclude_ids=seen_native,
            grade_level=grade_level,
        )
        selected.extend({"kaynak": "native_db", "question_bank_id": qid} for qid in filler)

    if len(selected) < count and subject_name:
        remaining = count - len(selected)
        drive_filler = _auto_select_drive_questions(subject_name, None, None, exclude_ids=seen_drive)
        drive_filler = [d for d in drive_filler if str(d.get("sinif_duzeyi")) == str(grade_level)]
        selected.extend({
            "kaynak": "drive_havuzu",
            "drive_soru_referans_id": d["soru_referans_id"],
            "drive_file_id": d["drive_file_id"],
        } for d in drive_filler[:remaining])

    return selected


def _explicit_items(db, org_id, values):
    """Öğretmenin (ya da önizlemenin) açıkça verdiği sıralı soru listesini
    ("native:ID" / "drive:REF") doğrular ve ödev öğelerine çevirir. Sıra
    korunur, tekrarlar ayıklanır. Dönüş: (items, None) ya da (None, hata)."""
    values = list(dict.fromkeys(str(v) for v in (values or [])))
    question_ids, drive_question_ids = [], []
    for v in values:
        kind, _, ref = v.partition(':')
        if kind == 'native' and ref.isdigit():
            question_ids.append(int(ref))
        elif kind == 'drive' and ref:
            drive_question_ids.append(ref)
        else:
            return None, (jsonify({"error": f"Geçersiz soru: {v}"}), 400)
    if not values:
        return None, (jsonify({"error": "En az bir soru seçilmeli."}), 400)
    items = []
    if question_ids:
        placeholders = ",".join("?" * len(question_ids))
        valid_rows = db.execute(
            f"SELECT id FROM question_bank WHERE id IN ({placeholders}) AND organization_id = ? AND status = 'published'",
            (*question_ids, org_id),
        ).fetchall()
        if len({r["id"] for r in valid_rows}) != len(set(question_ids)):
            return None, (jsonify({"error": "Seçilen sorulardan biri veya birden fazlası bulunamadı ya da henüz yayınlanmamış."}), 400)
        items.extend({"kaynak": "native_db", "question_bank_id": qid} for qid in question_ids)

    if drive_question_ids:
        # Bolum 7: Drive havuzuna erisilemiyorsa (cache bos/hata) net bir
        # hata donuyoruz - sessizce "bulunamadi" gibi yanlis bir mesaj
        # yerine ogretmen gercek nedeni gorsun.
        drive_status = soru_havuzu_drive.get_status()
        if not drive_status["configured"]:
            return None, (jsonify({"error": "Drive Soru Havuzu yapılandırılmamış."}), 400)
        drive_by_id = {
            d["soru_id"]: d for d in soru_havuzu_drive.get_all_questions()
            if (d.get("durum") or "").strip().lower() == "aktif"
        }
        missing = [rid for rid in drive_question_ids if rid not in drive_by_id]
        if missing:
            return None, (jsonify({"error": f"Drive havuzunda bulunamayan/aktif olmayan soru(lar): {', '.join(missing)}"}), 400)
        for rid in drive_question_ids:
            d = drive_by_id[rid]
            items.append({
                "kaynak": "drive_havuzu",
                "drive_soru_referans_id": rid,
                "drive_file_id": d.get("drive_file_id"),
            })
    by_value = {_item_value(i): i for i in items}
    return [by_value[v] for v in values], None


def _item_value(item):
    """Ödev öğesinin istemcideki kimliği: "native:ID" | "drive:REF"."""
    if item["kaynak"] == "native_db":
        return f"native:{item['question_bank_id']}"
    return f"drive:{item['drive_soru_referans_id']}"


# --- Ödev tarifi --------------------------------------------------------
# Öğretmen kapsamı (ders + konular/kazanımlar) ve zorluk dağılımını
# ("4 kolay, 4 orta, 2 zor") bir kez girer; otomatik, AI ve akıllı mod aynı
# tarifle seçer. Seçim saf bir fonksiyondur (_recipe_select): havuz listesi
# + tarif + zayıf kazanımlar -> sıralı soru listesi ve eksik raporu.

_ZORLUKLAR = ("kolay", "orta", "zor")
# Bir zorlukta soru yetmezse önce en yakın zorluktan tamamlanır.
_KOMSU_ZORLUK = {"kolay": ("orta", "zor"), "orta": ("kolay", "zor"), "zor": ("orta", "kolay")}
_YAYILIM = ("esit", "havuz", "zayif")
_TAMAMLAMA = ("komsu", "yok")


def _parse_recipe(raw):
    """İstemcinin gönderdiği tarifi doğrular ve sadeleştirir.
    Dönüş: (recipe, None) ya da (None, hata_metni)."""
    if not isinstance(raw, dict):
        return None, "Ödev tarifi okunamadı."
    subject = str(raw.get("subjectName") or "").strip()
    if not subject:
        return None, "Ders seçin."

    def _liste(key, limit):
        vals = raw.get(key) or []
        if not isinstance(vals, list):
            return []
        out = []
        for v in vals:
            s = str(v or "").strip()
            if s and s not in out:
                out.append(s[:200])
        return out[:limit]

    counts = {}
    for d in _ZORLUKLAR:
        try:
            counts[d] = max(0, min(50, int((raw.get("counts") or {}).get(d) or 0)))
        except (TypeError, ValueError, AttributeError):
            counts[d] = 0
    if sum(counts.values()) < 1:
        return None, "En az bir soru sayısı girin."
    spread = str(raw.get("spread") or "esit").strip().lower()
    fill = str(raw.get("fill") or "komsu").strip().lower()
    return {
        "subjectName": subject,
        "topics": _liste("topics", 30),
        "kazanimlar": _liste("kazanimlar", 60),
        "counts": counts,
        "spread": spread if spread in _YAYILIM else "esit",
        "fill": fill if fill in _TAMAMLAMA else "komsu",
        "skipUsed": raw.get("skipUsed", True) is not False,
        "includeUnknownGrade": bool(raw.get("includeUnknownGrade")),
    }, None


def _recipe_scope(pool, recipe, grade):
    """Havuzdan tarifin kapsamına giren sorular: ders, şubenin sınıf düzeyi,
    seçilen kazanımlar (verildiyse) ya da seçilen konular (verildiyse)."""
    subject = recipe["subjectName"].lower()
    kazanimlar = set(recipe["kazanimlar"])
    topics = {t.lower() for t in recipe["topics"]}
    out = []
    for q in pool:
        if (q.get("subjectName") or "").strip().lower() != subject:
            continue
        if grade and q.get("gradeLevel") != grade:
            if q.get("gradeLevel") or not recipe["includeUnknownGrade"]:
                continue
        if kazanimlar:
            if (q.get("kazanimKodu") or "").strip() not in kazanimlar:
                continue
        elif topics and (q.get("topicName") or "").strip().lower() not in topics:
            continue
        out.append(q)
    return out


def _weak_match(kod, weak):
    """Soru kazanımı zayıf kazanımlardan biriyle (ya da onun alt/üst koduyla) eşleşiyor mu."""
    kod = (kod or "").strip()
    if not kod:
        return None
    for w in weak or []:
        if kod == w["kod"] or kod.startswith(w["kod"] + ".") or w["kod"].startswith(kod + "."):
            return w
    return None


def _recipe_select(scope, recipe, weak=None, used=None, rng=None):
    """Tarife göre soru seçer. scope: _recipe_scope çıktısı (havuz öğeleri),
    weak: [{kod, ad, dogruYuzde}], used: bu şubeye daha önce verilen value'lar.
    Kazanımlara yayılım:
      esit  - her seferinde o ana kadar en az soru alan kazanımdan seçilir
      havuz - kapsamdan rastgele (çok sorulu kazanım doğal olarak daha çok gelir)
      zayif - önce zayıf kazanımlar, sonra eşit yayılım
    Bir zorlukta soru yetmezse (fill=komsu) en yakın zorluktan, sonra
    zorluğu girilmemiş sorulardan tamamlanır; bunlar "filledFrom" ile işaretlenir.
    Dönüş: {"selected": [{value, difficulty, kazanimKodu, reason, filledFor}],
            "missing": {zorluk: adet}, "skippedUsed": adet}."""
    rng = rng or random
    used = used or set()
    if recipe["skipUsed"]:
        cands = [q for q in scope if q["value"] not in used]
        skipped = len(scope) - len(cands)
    else:
        cands, skipped = list(scope), 0
    rng.shuffle(cands)  # eşitlikte rastgele, ama aynı rng ile tekrarlanabilir

    taken = set()
    per_kaz = collections.Counter()

    def _pick(pool_for, need):
        out = []
        while len(out) < need:
            avail = [q for q in pool_for if q["value"] not in taken]
            if not avail:
                break
            if recipe["spread"] == "havuz":
                q = avail[0]
            else:
                if recipe["spread"] == "zayif" and weak:
                    weak_avail = [q for q in avail if _weak_match(q.get("kazanimKodu"), weak)]
                    avail = weak_avail or avail
                # min() ilk eşleşeni döndürür; cands karıştırıldığı için eşitlikte rastgele.
                q = min(avail, key=lambda x: per_kaz[(x.get("kazanimKodu") or "").strip()])
            taken.add(q["value"])
            per_kaz[(q.get("kazanimKodu") or "").strip()] += 1
            out.append(q)
        return out

    def _reason(q):
        w = _weak_match(q.get("kazanimKodu"), weak)
        if w:
            return f"Zayıf kazanım: {w['kod']} (%{round(w['dogruYuzde'])} doğru)"
        return ""  # kazanım zaten soru satırında görünür; gerekçe yalnızca özel durumlar için

    picked = {d: [] for d in _ZORLUKLAR}
    filled = {d: [] for d in _ZORLUKLAR}
    for d in _ZORLUKLAR:
        if recipe["counts"][d]:
            picked[d] = _pick([q for q in cands if q.get("difficulty") == d], recipe["counts"][d])

    missing = {}
    for d in _ZORLUKLAR:
        need = recipe["counts"][d] - len(picked[d])
        if need <= 0:
            continue
        if recipe["fill"] == "komsu":
            for alt in _KOMSU_ZORLUK[d]:
                if need <= 0:
                    break
                got = _pick([q for q in cands if q.get("difficulty") == alt], need)
                filled[d].extend(got)
                need -= len(got)
            if need > 0:
                got = _pick([q for q in cands if not q.get("difficulty")], need)
                filled[d].extend(got)
                need -= len(got)
        if need > 0:
            missing[d] = need

    selected = []
    for d in _ZORLUKLAR:  # kolaydan zora sıralı
        for q in picked[d]:
            selected.append({"value": q["value"], "difficulty": q.get("difficulty"),
                             "kazanimKodu": q.get("kazanimKodu"), "reason": _reason(q), "filledFor": None})
        for q in filled[d]:
            yerine = q.get("difficulty") or "zorluğu belirsiz"
            selected.append({"value": q["value"], "difficulty": q.get("difficulty"),
                             "kazanimKodu": q.get("kazanimKodu"),
                             "reason": f"{d.capitalize()} yetmedi, {yerine} soruyla tamamlandı",
                             "filledFor": d})
    return {"selected": selected, "missing": missing, "skippedUsed": skipped}


def _pool_item_to_assignment_item(q):
    """Havuz öğesini (value'lu) ödev öğesine çevirir."""
    if q["value"].startswith("native:"):
        return {"kaynak": "native_db", "question_bank_id": int(q["value"].split(":", 1)[1])}
    return {"kaynak": "drive_havuzu", "drive_soru_referans_id": q["value"].split(":", 1)[1],
            "drive_file_id": q.get("driveFileId")}


def _class_used_values(db, org_id, class_name):
    """Bu şubeye (iptal edilmemiş ödevlerde) daha önce verilen sorular."""
    used = set()
    for r in db.execute(
        "SELECT aq.question_bank_id, aq.drive_soru_referans_id FROM assignment_questions aq "
        "JOIN assignments a ON a.id = aq.assignment_id "
        "WHERE a.organization_id = ? AND a.class_name = ? AND a.status != 'cancelled'",
        (org_id, class_name),
    ).fetchall():
        used.add(f"native:{r['question_bank_id']}" if r["question_bank_id"] else f"drive:{r['drive_soru_referans_id']}")
    return used


def _student_weak_kazanimlar(db, student_id, pool_by_value, limit=6):
    """Öğrencinin ödevlerde yanlış yaptığı kazanımlar (en az 2 cevap, %70 altı).
    Kazanım bilgisi havuz listesinden okunur. Dönüş: [{kod, ad, dogruYuzde}]."""
    stats = {}
    for r in db.execute(
        "SELECT question_bank_id, drive_soru_referans_id, is_correct FROM assignment_submissions WHERE student_id = ?",
        (student_id,),
    ).fetchall():
        value = f"native:{r['question_bank_id']}" if r["question_bank_id"] else f"drive:{r['drive_soru_referans_id']}"
        q = pool_by_value.get(value)
        kod = (q.get("kazanimKodu") or "").strip() if q else ""
        if not kod:
            continue
        s = stats.setdefault(kod, {"ad": q.get("kazanimAdi") or kod, "n": 0, "d": 0})
        s["n"] += 1
        s["d"] += 1 if r["is_correct"] else 0
    out = [{"kod": k, "ad": s["ad"], "dogruYuzde": 100.0 * s["d"] / s["n"]}
           for k, s in stats.items() if s["n"] >= 2 and 100.0 * s["d"] / s["n"] < 70]
    out.sort(key=lambda w: w["dogruYuzde"])
    return out[:limit]


def _recipe_note(result, weak, recipe):
    parts = [f"{len(result['selected'])} soru seçildi"]
    if recipe["spread"] == "zayif":
        if weak:
            parts.append("zayıf kazanımlara öncelik verildi: " + ", ".join(w["kod"] for w in weak[:4]))
        else:
            parts.append("zayıf kazanım verisi bulunamadı, kazanımlara eşit dağıtıldı")
    n_filled = sum(1 for s in result["selected"] if s["filledFor"])
    if n_filled:
        parts.append(f"{n_filled} soru yakın zorluktan tamamlandı")
    if result["missing"]:
        parts.append("eksik kalan: " + ", ".join(f"{n} {d}" for d, n in result["missing"].items()))
    if result["skippedUsed"]:
        parts.append(f"bu şubeye daha önce verilen {result['skippedUsed']} soru atlandı")
    return "; ".join(parts) + "."


def _run_recipe(db, org_id, class_name, recipe, per_student=False, rng=None):
    """Tarifi şube için çalıştırır. per_student=False: tek ortak set.
    True: her öğrenciye ayrı set (öğrencinin ödevlerdeki zayıf kazanımları,
    yoksa şubenin deneme zayıflıkları öne alınır).
    Dönüş: {"shared": result | None, "students": [{id, name, result, weak}] | None,
            "weak": [...], "scopeSize": n, "note": str}"""
    pool = _teacher_question_pool(db, org_id)
    grade = _class_grade(class_name)
    scope = _recipe_scope(pool, recipe, grade)
    used = _class_used_values(db, org_id, class_name)
    class_weak = (_class_weak_kazanimlar(db, org_id, class_name, recipe["subjectName"])
                  if recipe["spread"] == "zayif" else [])
    if not per_student:
        result = _recipe_select(scope, recipe, class_weak, used, rng)
        return {"shared": result, "students": None, "weak": class_weak, "scopeSize": len(scope),
                "note": _recipe_note(result, class_weak, recipe), "byValue": {q["value"]: q for q in scope}}
    by_value = {q["value"]: q for q in pool}
    students = []
    for s in db.execute(
        "SELECT id, first_name, last_name FROM students WHERE organization_id=? AND class_name=? "
        "ORDER BY first_name, last_name", (org_id, class_name),
    ).fetchall():
        weak = _student_weak_kazanimlar(db, s["id"], by_value) or class_weak
        students.append({"id": s["id"], "name": f"{s['first_name']} {s['last_name']}",
                         "result": _recipe_select(scope, recipe, weak, used, rng), "weak": weak})
    total_missing = collections.Counter()
    n_filled = n_short = 0
    for st in students:
        total_missing.update(st["result"]["missing"])
        if any(x["filledFor"] for x in st["result"]["selected"]):
            n_filled += 1
        if st["result"]["missing"]:
            n_short += 1
    note = f"{len(students)} öğrenciye ayrı set hazırlandı"
    if n_filled:
        note += f"; {n_filled} öğrencide istenen zorlukta soru yetmediği için yakın zorluktan tamamlandı"
    if n_short:
        note += f"; {n_short} öğrencinin setinde eksik var"
    skipped = students[0]["result"]["skippedUsed"] if students else 0
    if skipped:
        note += f"; bu şubeye daha önce verilen {skipped} soru atlandı"
    return {"shared": None, "students": students, "weak": class_weak, "scopeSize": len(scope), "note": note + ".",
            "byValue": {q["value"]: q for q in scope}}


def _build_assignment_sets(db, org_id, data, mode, class_name, report=None):
    """Ödev oluşturma ve yayın öncesi önizlemenin ORTAK soru seçimi.
    Dönüş: (sets, None) ya da (None, (jsonify(...), kod)). sets:
    [(student_id_or_None, [item, ...])] - api_teacher_create_assignment
    bunları olduğu gibi yazar, önizleme ucu ise sadece gösterir."""
    # (student_id, [item, ...]) - her item {"kaynak":"native_db","question_bank_id":id}
    # ya da {"kaynak":"drive_havuzu","drive_soru_referans_id":uuid,"drive_file_id":fid}.
    # manual/auto'da tum liste tek bir None student_id (paylasimli) tasir,
    # smart'ta ogrenci basina ayri liste.
    assignments_to_insert = []  # [(student_id_or_None, [item, ...])]

    if mode == "manual":
        values = data.get("questionValues")
        if values is None:
            # Eski istemci: ayri native/Drive listeleri (once native, sonra Drive).
            question_ids = data.get("questionIds") or []
            drive_question_ids = data.get("driveQuestionIds") or []
            if not isinstance(question_ids, list) or not isinstance(drive_question_ids, list):
                return None, (jsonify({"error": "En az bir soru seçilmeli."}), 400)
            values = [f"native:{q}" for q in question_ids] + [f"drive:{d}" for d in drive_question_ids]
        if not isinstance(values, list):
            return None, (jsonify({"error": "En az bir soru seçilmeli."}), 400)
        items, err = _explicit_items(db, org_id, values)
        if err:
            return None, err
        assignments_to_insert.append((None, items))

    elif mode == "auto" and isinstance(data.get("questionValues"), list):
        # Öğretmen önizlemede seti gördü (ve belki bazı soruları değiştirdi):
        # yeniden rastgele seçmek yerine TAM OLARAK o set yayınlanır.
        items, err = _explicit_items(db, org_id, data["questionValues"])
        if err:
            return None, err
        assignments_to_insert.append((None, items))

    elif mode == "smart" and isinstance(data.get("smartSets"), dict):
        # Önizlemede gösterilen öğrenci bazlı setler aynen yayınlanır.
        class_students = {r["id"] for r in db.execute(
            "SELECT id FROM students WHERE organization_id=? AND class_name=?", (org_id, class_name),
        ).fetchall()}
        for sid_raw, values in data["smartSets"].items():
            try:
                sid = int(sid_raw)
            except (TypeError, ValueError):
                return None, (jsonify({"error": "Geçersiz öğrenci."}), 400)
            if sid not in class_students:
                return None, (jsonify({"error": "Öğrenci bu şubede değil."}), 400)
            items, err = _explicit_items(db, org_id, values)
            if err:
                return None, err
            assignments_to_insert.append((sid, items))
        if not assignments_to_insert:
            return None, (jsonify({"error": "Bu ders için hiçbir öğrenciye uygun soru bulunamadı."}), 404)

    elif mode in ("auto", "smart") and isinstance(data.get("recipe"), dict):
        # Ödev tarifi: kapsam (konu/kazanım) + kolay/orta/zor adetleri.
        recipe, msg = _parse_recipe(data["recipe"])
        if msg:
            return None, (jsonify({"error": msg}), 400)
        run = _run_recipe(db, org_id, class_name, recipe, per_student=(mode == "smart"))
        by_value = run["byValue"]
        if mode == "auto":
            sets = [(None, run["shared"]["selected"])]
        else:
            sets = [(st["id"], st["result"]["selected"]) for st in run["students"]]
        for sid, selected in sets:
            if selected:
                assignments_to_insert.append(
                    (sid, [_pool_item_to_assignment_item(by_value[s["value"]]) for s in selected]))
        if not assignments_to_insert:
            return None, (jsonify({"error": "Bu tarife uyan soru bulunamadı. Kapsamı genişletin ya da sayıları azaltın."}), 404)
        if report is not None:
            report.update({
                "recipe": recipe, "note": run["note"], "scopeSize": run["scopeSize"], "weak": run["weak"],
                "shared": ({k: v for k, v in run["shared"].items()} if run["shared"] else None),
                "students": ([{"id": st["id"], "missing": st["result"]["missing"],
                               "selected": st["result"]["selected"]} for st in run["students"]]
                             if run["students"] is not None else None),
            })

    elif mode == "auto":
        subject_id = data.get("subjectId")
        topic_id = data.get("topicId")
        difficulty = (data.get("difficulty") or "").strip() or None
        try:
            count = int(data.get("questionCount") or 0)
        except (TypeError, ValueError):
            count = 0
        if not subject_id or count < 1:
            return None, (jsonify({"error": "Ders ve soru sayısı gerekli."}), 400)
        # Sube adindan sinif duzeyi ("7/A" -> "7"): 7. sinifa 5./8. sinif
        # sorusu gitmesin. Akilli mod bunu zaten ogrenci bazinda yapiyordu.
        grade_level = _class_grade(class_name)

        # Faz 7 (bölüm 6): önce native'den TÜM eşleşen adaylar (LIMIT YOK,
        # 10000 sadece kaçak/anormal veriye karşı güvenlik sınırı) + Drive
        # havuzundan aynı kritere uyan tüm adaylar tek bir havuzda birleşip
        # KARIŞTIRILIR, sonra `count` kadarı çekilir - "her iki kaynaktan da
        # rastgele seçim" (bölüm 6) sadece native tükenince Drive'a
        # düşülmesinden farklı, gerçekten karışık bir sonuç verir.
        native_ids = _auto_select_questions(db, org_id, subject_id, topic_id, difficulty, 10000, grade_level=grade_level)
        candidates = [{"kaynak": "native_db", "question_bank_id": qid} for qid in native_ids]

        subject_row = db.execute("SELECT name FROM subjects WHERE id=?", (subject_id,)).fetchone()
        topic_row = db.execute("SELECT name FROM topics WHERE id=?", (topic_id,)).fetchone() if topic_id else None
        subject_name = subject_row["name"] if subject_row else None
        if subject_name:
            drive_candidates = _auto_select_drive_questions(
                subject_name, topic_row["name"] if topic_row else None, difficulty, grade_level=grade_level
            )
            candidates.extend({
                "kaynak": "drive_havuzu",
                "drive_soru_referans_id": d["soru_referans_id"],
                "drive_file_id": d["drive_file_id"],
            } for d in drive_candidates)

        if not candidates:
            return None, (jsonify({"error": "Bu filtrelerle eşleşen yayınlanmış soru bulunamadı."}), 404)
        random.shuffle(candidates)
        assignments_to_insert.append((None, candidates[:count]))

    else:  # smart
        subject_id = data.get("subjectId")
        try:
            count = int(data.get("questionCount") or 0)
        except (TypeError, ValueError):
            count = 0
        if not subject_id or count < 1:
            return None, (jsonify({"error": "Ders ve soru sayısı gerekli."}), 400)
        students = db.execute(
            "SELECT id, class_name FROM students WHERE organization_id=? AND class_name=?",
            (org_id, class_name),
        ).fetchall()
        if not students:
            return None, (jsonify({"error": "Bu sınıfta öğrenci bulunamadı."}), 404)
        for s in students:
            grade_level = _class_grade(s["class_name"]) or (s["class_name"] or "").split("/")[0].strip()
            items = _smart_select_questions_for_student(db, org_id, s["id"], subject_id, grade_level, count)
            if items:
                assignments_to_insert.append((s["id"], items))
        if not assignments_to_insert:
            return None, (jsonify({"error": "Bu ders için hiçbir öğrenciye uygun soru bulunamadı."}), 404)
    return assignments_to_insert, None


@app.route("/api/teacher/assignments/preview", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="assignments.create")
def api_teacher_preview_assignment():
    """Yayınlamadan önce hangi soruların gideceğini gösterir - oluşturma
    ucuyla AYNI seçim (_build_assignment_sets), ama hiçbir şey yazılmaz.
    Dönüş: {"mode", "shared": [value...] | None, "students": [{id, name,
    values}] | None}. Soru ayrıntıları istemcideki havuz listesinden okunur."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    data = request.get_json(silent=True) or {}
    mode = (data.get("mode") or "manual").strip().lower()
    if mode not in ("manual", "auto", "smart"):
        return jsonify({"error": "Geçersiz ödev modu."}), 400
    class_name = (data.get("className") or "").strip()
    if not class_name:
        return jsonify({"error": "Şube seçin."}), 400
    if not _teacher_can_use_class(class_name):
        return jsonify({"error": "Bu sınıfa ödev verme yetkiniz yok."}), 403
    report = {}
    sets, err = _build_assignment_sets(db, org_id, data, mode, class_name, report=report)
    if err:
        return err
    report = report or None  # tarif kullanılmadıysa None
    if mode != "smart":
        return jsonify({"mode": mode, "shared": [_item_value(i) for i in sets[0][1]], "students": None,
                        "recipeReport": report})
    names = {r["id"]: f"{r['first_name']} {r['last_name']}" for r in db.execute(
        "SELECT id, first_name, last_name FROM students WHERE organization_id=? AND class_name=?",
        (org_id, class_name),
    ).fetchall()}
    students = [{"id": sid, "name": names.get(sid, str(sid)), "values": [_item_value(i) for i in items]}
                for sid, items in sets]
    students.sort(key=lambda s: s["name"])
    return jsonify({"mode": mode, "shared": None, "students": students, "recipeReport": report})


@app.route("/api/teacher/assignments", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="assignments.create")
def api_teacher_create_assignment():
    """Üç mod (bölüm 10.7, 'hepsi aynı anda' geliştirilir):
    - manual: öğretmen questionIds (native) ve/veya driveQuestionIds (Drive
      Soru Havuzu, edupusula-drive-entegrasyon-prompt.md bölüm 5) ile
      soruları tek tek seçer - tüm sınıf AYNI soruları görür (student_id NULL).
    - auto: öğretmen filtre (subjectId/topicId/difficulty) + questionCount
      verir, sistem _auto_select_questions ile seçer - yine sınıf geneli
      PAYLAŞIMLI tek bir set (student_id NULL). Şimdilik SADECE native_db
      (bkz. bölüm 8'in "Faz 7" notu - Drive entegrasyonu ileride).
    - smart: öğretmen sadece subjectId + questionCount verir, sistem HER
      öğrenci için AYRI, kişiselleştirilmiş bir set üretir (assignment_
      questions.student_id = o öğrenci) - bkz. _smart_select_questions_for_student.
      Şimdilik SADECE native_db (bölüm 8, Faz 8'in kapsamı)."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    data = request.get_json(silent=True) or {}
    mode = (data.get("mode") or "manual").strip().lower()
    if mode not in ("manual", "auto", "smart", odev_takip.KONTROL_TURU):
        return jsonify({"error": "Geçersiz ödev modu."}), 400
    class_name = (data.get("className") or "").strip()
    title = (data.get("title") or "").strip()
    description = (data.get("description") or "").strip() or None
    due_date = (data.get("dueDate") or "").strip() or None

    if not class_name or not title:
        return jsonify({"error": "Sınıf ve başlık gerekli."}), 400
    if not _teacher_can_use_class(class_name):
        return jsonify({"error": "Bu sınıfa ödev verme yetkiniz yok."}), 403

    # Kontrol listesi (Ödev Takip Faz 3): soru yok - kitap/defter/proje gibi
    # ödevler; öğretmen öğrenci bazında tam/kısmi/yapmadı/muaf işaretler
    # (POST .../checks). Ders yalnızca Ödev Takip ders filtresi için saklanır.
    recipe_json = None
    if mode == odev_takip.KONTROL_TURU:
        assignments_to_insert = []
        ders = str(data.get("subjectName") or "").strip()[:80]
        if ders:
            recipe_json = json.dumps({"subjectName": ders}, ensure_ascii=False)
    else:
        assignments_to_insert, err = _build_assignment_sets(db, org_id, data, mode, class_name)
        if err:
            return err
    # Tarif ödevle saklanır: sonuç ekranı ve "aynı tarifle yeni ödev" için.
    if mode != odev_takip.KONTROL_TURU and isinstance(data.get("recipe"), dict):
        recipe, _msg = _parse_recipe(data["recipe"])
        if recipe:
            recipe_json = json.dumps(recipe, ensure_ascii=False)

    now = datetime.now().isoformat()
    cur = db.execute(
        "INSERT INTO assignments (organization_id, teacher_id, class_name, title, description, due_date, "
        "status, assignment_type, recipe_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (org_id, session["user_id"], class_name, title, description, due_date, "active", mode, recipe_json, now, now),
    )
    assignment_id = cur.lastrowid
    for student_id, items in assignments_to_insert:
        for i, item in enumerate(items):
            if item["kaynak"] == "native_db":
                db.execute(
                    "INSERT INTO assignment_questions (assignment_id, question_bank_id, order_index, student_id, soru_kaynagi) "
                    "VALUES (?,?,?,?,'native_db')",
                    (assignment_id, item["question_bank_id"], i, student_id),
                )
            else:
                db.execute(
                    "INSERT INTO assignment_questions (assignment_id, question_bank_id, order_index, student_id, "
                    "soru_kaynagi, drive_soru_referans_id, drive_file_id) VALUES (?,NULL,?,?,'drive_havuzu',?,?)",
                    (assignment_id, i, student_id, item["drive_soru_referans_id"], item["drive_file_id"]),
                )
    db.commit()
    log_audit(db, "ASSIGNMENT_CREATED", resource_type="assignment", resource_id=assignment_id)
    return jsonify({"ok": True, "id": assignment_id})


@app.route("/api/teacher/assignments")
@login_required(role=("teacher", "admin", "super_admin"), permission="assignments.view")
def api_teacher_list_assignments():
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400

    query = "SELECT * FROM assignments WHERE organization_id = ?"
    params = [org_id]
    if session.get("role") == "teacher":
        query += " AND teacher_id = ?"
        params.append(session["user_id"])
    query += " ORDER BY created_at DESC"
    rows = db.execute(query, params).fetchall()

    out = []
    for a in rows:
        total_students = db.execute(
            "SELECT COUNT(*) c FROM students WHERE organization_id = ? AND class_name = ?",
            (org_id, a["class_name"]),
        ).fetchone()["c"]
        # Akilli modda her ogrencinin soru sayisi farkli olabilir (bkz.
        # _smart_select_questions_for_student) - liste gorunumu icin "ogrenci
        # basina ortalama" gosterilir, manuel/otomatikte zaten tek bir
        # paylasimli (student_id IS NULL) set oldugu icin bu ortalama = tam sayi.
        if a["assignment_type"] == "smart":
            avg_row = db.execute(
                "SELECT CAST(COUNT(*) AS REAL) / COUNT(DISTINCT student_id) c FROM assignment_questions "
                "WHERE assignment_id=? AND student_id IS NOT NULL", (a["id"],),
            ).fetchone()
            total_questions = round(avg_row["c"], 1) if avg_row["c"] else 0
        else:
            total_questions = db.execute(
                "SELECT COUNT(*) c FROM assignment_questions WHERE assignment_id = ?", (a["id"],)
            ).fetchone()["c"]
        if a["assignment_type"] == odev_takip.KONTROL_TURU:
            # Kontrol listesi: "tamamlanma" = öğretmenin işaretlediği öğrenci sayısı.
            total_questions = 0
            submitted_students = db.execute(
                "SELECT COUNT(*) c FROM assignment_student_status WHERE assignment_id = ?", (a["id"],)
            ).fetchone()["c"]
        else:
            submitted_students = db.execute(
                "SELECT COUNT(DISTINCT student_id) c FROM assignment_submissions WHERE assignment_id = ?", (a["id"],)
            ).fetchone()["c"]
        out.append({
            "id": a["id"], "className": a["class_name"], "title": a["title"],
            "description": a["description"], "dueDate": a["due_date"], "status": a["status"],
            "createdAt": a["created_at"], "totalStudents": total_students,
            "totalQuestions": total_questions, "submittedStudents": submitted_students,
            "assignmentType": a["assignment_type"],
            "recipe": (json.loads(a["recipe_json"]) if a["recipe_json"] else None)
            if a["assignment_type"] != odev_takip.KONTROL_TURU else None,
            "subjectName": ((json.loads(a["recipe_json"]) or {}).get("subjectName") if a["recipe_json"] else None),
        })
    return jsonify(out)


@app.route("/api/teacher/assignments/<int:assignment_id>/results")
@login_required(role=("teacher", "admin", "super_admin"), permission="assignments.view_results")
def api_teacher_assignment_results(assignment_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    assignment = db.execute(
        "SELECT * FROM assignments WHERE id = ? AND organization_id = ?", (assignment_id, org_id)
    ).fetchone()
    if not assignment:
        return jsonify({"error": "Ödev bulunamadı."}), 404
    if session.get("role") == "teacher" and assignment["teacher_id"] != session["user_id"]:
        return jsonify({"error": "Bu ödeve erişim yetkiniz yok."}), 403

    # student_id IS NULL: paylasimli sorular (manuel/otomatik - HERKESE ait).
    # dolu: akilli moddaki kisisellestirilmis sorular (SADECE o ogrenciye ait) -
    # bkz. api_teacher_create_assignment. Asagida her ogrenci icin kendi
    # gecerli soru kumesi (paylasimli + varsa kendine ozel) ayri hesaplanir.
    #
    # LEFT JOIN (bolum 5/6): drive_havuzu satirlarinin question_bank_id'si
    # NULL - eskiden buradaki INNER JOIN bu sorulari SESSIZCE listeden
    # dusuruyordu (bkz. Faz 5 kesif notu). Goruntulenecek metin/kod artik
    # ya question_bank'ten (native) ya da drive_lookup'tan (drive) geliyor.
    all_questions = db.execute(
        "SELECT aq.student_id, aq.question_bank_id, aq.soru_kaynagi, aq.drive_soru_referans_id, "
        "qb.display_code, qb.question_text, qb.correct_answer "
        "FROM assignment_questions aq LEFT JOIN question_bank qb ON qb.id = aq.question_bank_id "
        "WHERE aq.assignment_id = ? ORDER BY aq.order_index",
        (assignment_id,),
    ).fetchall()
    drive_lookup = {d["soru_id"]: d for d in soru_havuzu_drive.get_all_questions()}

    def _q_identity(q):
        return ("drive_havuzu", q["drive_soru_referans_id"]) if q["soru_kaynagi"] == "drive_havuzu" else ("native_db", q["question_bank_id"])

    def _q_display(q):
        if q["soru_kaynagi"] == "drive_havuzu":
            d = drive_lookup.get(q["drive_soru_referans_id"]) or {}
            return d.get("display_id") or q["drive_soru_referans_id"]
        return q["display_code"]

    shared_questions = [q for q in all_questions if q["student_id"] is None]
    personal_questions = {}
    for q in all_questions:
        if q["student_id"] is not None:
            personal_questions.setdefault(q["student_id"], []).append(q)

    students = db.execute(
        "SELECT id, first_name, last_name, school_number FROM students "
        "WHERE organization_id = ? AND class_name = ? ORDER BY last_name, first_name",
        (org_id, assignment["class_name"]),
    ).fetchall()
    submissions = db.execute(
        "SELECT student_id, question_bank_id, soru_kaynagi, drive_soru_referans_id, answer, is_correct "
        "FROM assignment_submissions WHERE assignment_id = ?",
        (assignment_id,),
    ).fetchall()
    sub_map = {}
    for sub in submissions:
        key_kind = "drive_havuzu" if sub["soru_kaynagi"] == "drive_havuzu" else "native_db"
        key_ref = sub["drive_soru_referans_id"] if key_kind == "drive_havuzu" else sub["question_bank_id"]
        sub_map[(sub["student_id"], key_kind, key_ref)] = sub

    student_results = []
    for s in students:
        questions = shared_questions + personal_questions.get(s["id"], [])
        answers = []
        correct_count = 0
        submitted = False
        for q in questions:
            kind, ref = _q_identity(q)
            sub = sub_map.get((s["id"], kind, ref))
            if sub:
                submitted = True
                if sub["is_correct"]:
                    correct_count += 1
            answers.append({
                "questionBankId": q["question_bank_id"], "driveReferansId": q["drive_soru_referans_id"],
                "kaynak": q["soru_kaynagi"], "displayCode": _q_display(q),
                "answer": sub["answer"] if sub else None,
                "isCorrect": bool(sub["is_correct"]) if sub else None,
            })
        student_results.append({
            "studentId": s["id"], "firstName": s["first_name"], "lastName": s["last_name"],
            "schoolNumber": s["school_number"], "submitted": submitted,
            "correctCount": correct_count, "totalQuestions": len(questions), "answers": answers,
        })

    checks = {}
    for r in db.execute(
        "SELECT student_id, status, note FROM assignment_student_status WHERE assignment_id = ?", (assignment_id,),
    ).fetchall():
        checks[str(r["student_id"])] = {"status": r["status"], "note": r["note"] or ""}
    return jsonify({
        "assignment": {
            "id": assignment["id"], "title": assignment["title"], "className": assignment["class_name"],
            "description": assignment["description"], "dueDate": assignment["due_date"],
            "status": assignment["status"], "type": assignment["assignment_type"] or "manual",
        },
        "students": student_results,
        "checks": checks,
    })


@app.route("/api/teacher/assignments/<int:assignment_id>/print")
@login_required(role=("teacher", "admin", "super_admin"), permission="assignments.view")
def api_teacher_assignment_print(assignment_id):
    """Yazdırma / PDF sayfası (odev-yazdir.html) için ödevin tamamı: okul adı
    ve logosu, sorular (görsel, kod, zorluk, kazanım) ve doğru cevaplar.
    Paylaşımlı ödevde tek set ("shared"), akıllı ödevde öğrenci başına set
    ("students"). A/B kitapçık karıştırması sayfada yapılır."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    a = db.execute("SELECT * FROM assignments WHERE id = ? AND organization_id = ?", (assignment_id, org_id)).fetchone()
    if not a:
        return jsonify({"error": "Ödev bulunamadı."}), 404
    if session.get("role") == "teacher" and a["teacher_id"] != session["user_id"]:
        return jsonify({"error": "Bu ödeve erişim yetkiniz yok."}), 403

    org = db.execute("SELECT name, short_name, logo_url FROM organizations WHERE id = ?", (org_id,)).fetchone()
    teacher = db.execute("SELECT display_name FROM users WHERE id = ?", (a["teacher_id"],)).fetchone()
    rows = db.execute(
        "SELECT aq.student_id, aq.question_bank_id, aq.soru_kaynagi, aq.drive_soru_referans_id, "
        "qb.display_code, qb.question_text, qb.correct_answer, qb.question_type "
        "FROM assignment_questions aq LEFT JOIN question_bank qb ON qb.id = aq.question_bank_id "
        "WHERE aq.assignment_id = ? ORDER BY aq.order_index, aq.id",
        (assignment_id,),
    ).fetchall()
    pool = {q["value"]: q for q in _teacher_question_pool(db, org_id)}
    drive_lookup = {d["soru_id"]: d for d in soru_havuzu_drive.get_all_questions()}

    def _q(r):
        if r["soru_kaynagi"] == "drive_havuzu":
            value = f"drive:{r['drive_soru_referans_id']}"
            d = drive_lookup.get(r["drive_soru_referans_id"]) or {}
            dogru, kod, tur = d.get("dogru_cevap"), d.get("display_id"), d.get("soru_turu")
            text = None
        else:
            d = {}
            value = f"native:{r['question_bank_id']}"
            dogru, kod, tur, text = r["correct_answer"], r["display_code"], r["question_type"], r["question_text"]
        p = pool.get(value) or {}
        harf = _CEVAP_HARF_RE.match((dogru or "").strip())
        return {
            "value": value, "displayCode": p.get("displayCode") or kod or value,
            "imageUrl": p.get("imageUrl"), "questionText": p.get("questionText") or text,
            "difficulty": p.get("difficulty"), "kazanimKodu": p.get("kazanimKodu"), "kazanimAdi": p.get("kazanimAdi"),
            "topicName": p.get("topicName"),
            "correct": harf.group(1).upper() if harf else ((dogru or "").strip() or None),
            "multipleChoice": bool(harf) or "coktan" in (tur or "").lower(),
            "available": bool(p),
            # Kağıda göre dizilmiş soru görseli (Soru Merkezi). Yoksa imageUrl basılır.
            "print": d.get("baski") if p else None,
        }

    shared = [_q(r) for r in rows if r["student_id"] is None]
    personal = {}
    for r in rows:
        if r["student_id"] is not None:
            personal.setdefault(r["student_id"], []).append(_q(r))
    students = None
    if personal:
        students = []
        for s in db.execute(
            "SELECT id, first_name, last_name, school_number FROM students "
            "WHERE organization_id = ? AND class_name = ? ORDER BY first_name, last_name",
            (org_id, a["class_name"]),
        ).fetchall():
            if s["id"] in personal:
                students.append({"id": s["id"], "name": f"{s['first_name']} {s['last_name']}",
                                 "schoolNumber": s["school_number"], "questions": shared + personal[s["id"]]})
    return jsonify({
        "assignment": {
            "id": a["id"], "title": a["title"], "className": a["class_name"], "description": a["description"],
            "dueDate": a["due_date"], "createdAt": a["created_at"], "mode": a["assignment_type"] or "manual",
            "status": a["status"],
        },
        "school": {"name": (org["name"] if org else "") or "", "shortName": org["short_name"] if org else None,
                   "logoUrl": org["logo_url"] if org else None},
        "teacherName": teacher["display_name"] if teacher else None,
        "shared": None if students is not None else shared,
        "students": students,
    })


@app.route("/api/teacher/assignments/<int:assignment_id>/answers", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="assignments.view_results")
def api_teacher_enter_answers(assignment_id):
    """Kâğıtta çözülen ödevin cevaplarını öğretmen girer (hızlı cevap tablosu).
    Gövde: {"entries": [{"studentId", "value": "native:ID"|"drive:REF", "answer": "B"|""}]}.
    Boş cevap kaydı siler. Öğretmen, öğrencinin ekrandan verdiği cevabı da
    düzeltebilir (öğrenci kilidi öğretmeni bağlamaz). Doğru/yanlış, öğrenci
    gönderimiyle aynı kuralla (_cevap_esit) hesaplanır.
    Yeni satırlar entered_by='teacher' olur. Öğrencinin ekrandan verdiği bir
    cevap düzeltilirken submitted_at/entered_by KORUNUR: Ödev Takip geç
    teslimi öğrencinin ilk gönderim zamanından hesaplar (odev_takip.py)."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    a = db.execute("SELECT * FROM assignments WHERE id = ? AND organization_id = ?", (assignment_id, org_id)).fetchone()
    if not a:
        return jsonify({"error": "Ödev bulunamadı."}), 404
    if session.get("role") == "teacher" and a["teacher_id"] != session["user_id"]:
        return jsonify({"error": "Bu ödeve erişim yetkiniz yok."}), 403
    entries = (request.get_json(silent=True) or {}).get("entries")
    if not isinstance(entries, list) or not entries:
        return jsonify({"error": "Kaydedilecek cevap yok."}), 400
    if len(entries) > 5000:
        return jsonify({"error": "Tek seferde en fazla 5000 cevap kaydedilebilir."}), 400

    students = {r["id"] for r in db.execute(
        "SELECT id FROM students WHERE organization_id = ? AND class_name = ?", (org_id, a["class_name"]),
    ).fetchall()}

    def _val(r):
        if r["soru_kaynagi"] == "drive_havuzu":
            return f"drive:{r['drive_soru_referans_id']}"
        return f"native:{r['question_bank_id']}"

    shared, personal = set(), {}
    for r in db.execute(
        "SELECT student_id, question_bank_id, soru_kaynagi, drive_soru_referans_id FROM assignment_questions "
        "WHERE assignment_id = ?", (assignment_id,),
    ).fetchall():
        if r["student_id"] is None:
            shared.add(_val(r))
        else:
            personal.setdefault(r["student_id"], set()).add(_val(r))
    existing = {}
    for r in db.execute(
        "SELECT student_id, question_bank_id, soru_kaynagi, drive_soru_referans_id, answer FROM assignment_submissions "
        "WHERE assignment_id = ?", (assignment_id,),
    ).fetchall():
        existing[(r["student_id"], _val(r))] = r["answer"]

    drive_lookup = None
    native_correct = {}
    now = datetime.now().isoformat()
    saved = cleared = skipped = 0
    for e in entries:
        try:
            sid = int(e.get("studentId"))
        except (TypeError, ValueError, AttributeError):
            skipped += 1
            continue
        value = str(e.get("value") or "")
        if sid not in students or value not in (shared | personal.get(sid, set())):
            skipped += 1
            continue
        answer = str(e.get("answer") or "").strip()[:50]
        kind, _, ref = value.partition(":")
        if not answer:
            if (sid, value) in existing:
                if kind == "drive":
                    db.execute("DELETE FROM assignment_submissions WHERE assignment_id=? AND student_id=? "
                               "AND soru_kaynagi='drive_havuzu' AND drive_soru_referans_id=?", (assignment_id, sid, ref))
                else:
                    db.execute("DELETE FROM assignment_submissions WHERE assignment_id=? AND student_id=? "
                               "AND soru_kaynagi='native_db' AND question_bank_id=?", (assignment_id, sid, int(ref)))
                cleared += 1
            continue
        if existing.get((sid, value)) == answer:
            continue  # değişmedi
        if kind == "drive":
            if drive_lookup is None:
                drive_lookup = {d["soru_id"]: d for d in soru_havuzu_drive.get_all_questions()}
            correct = ((drive_lookup.get(ref) or {}).get("dogru_cevap") or "").strip()
            db.execute(
                "INSERT INTO assignment_submissions (assignment_id, student_id, question_bank_id, "
                "soru_kaynagi, drive_soru_referans_id, answer, is_correct, submitted_at, entered_by) "
                "VALUES (?,?,NULL,'drive_havuzu',?,?,?,?,'teacher') "
                "ON CONFLICT(assignment_id, student_id, drive_soru_referans_id) WHERE soru_kaynagi='drive_havuzu' "
                "DO UPDATE SET answer=excluded.answer, is_correct=excluded.is_correct",
                (assignment_id, sid, ref, answer, 1 if _cevap_esit(answer, correct) else 0, now),
            )
        else:
            qid = int(ref)
            if qid not in native_correct:
                row = db.execute("SELECT correct_answer FROM question_bank WHERE id = ?", (qid,)).fetchone()
                native_correct[qid] = (row["correct_answer"] or "").strip() if row else ""
            correct = native_correct[qid]
            ok = bool(correct) and _cevap_esit(answer, correct)
            db.execute(
                "INSERT INTO assignment_submissions (assignment_id, student_id, question_bank_id, answer, "
                "is_correct, submitted_at, entered_by) VALUES (?,?,?,?,?,?,'teacher') "
                "ON CONFLICT(assignment_id, student_id, question_bank_id) WHERE soru_kaynagi='native_db' DO UPDATE SET "
                "answer=excluded.answer, is_correct=excluded.is_correct",
                (assignment_id, sid, qid, answer, 1 if ok else 0, now),
            )
            _record_attempt(db, sid, qid, assignment_id=assignment_id, answer=answer,
                            is_correct=ok if correct else None)
        saved += 1
    db.commit()
    log_audit(db, "ASSIGNMENT_ANSWERS_ENTERED", resource_type="assignment", resource_id=assignment_id)
    return jsonify({"ok": True, "saved": saved, "cleared": cleared, "skipped": skipped})


@app.route("/api/teacher/assignments/<int:assignment_id>/qr.svg")
@login_required(role=("teacher", "admin", "super_admin"), permission="assignments.view")
def api_teacher_assignment_qr(assignment_id):
    """Kâğıttaki QR: öğrenci telefonla okutunca ödev kendi hesabında açılır
    ve cevaplarını oradan girer (öğretmen elle girmez)."""
    import qrcode
    import qrcode.image.svg
    db = get_db()
    org_id = _effective_org_id(db)
    a = db.execute("SELECT id, teacher_id FROM assignments WHERE id = ? AND organization_id = ?",
                   (assignment_id, org_id)).fetchone()
    if not a:
        return ("Bulunamadı.", 404)
    if session.get("role") == "teacher" and a["teacher_id"] != session["user_id"]:
        return ("Yetkisiz.", 403)
    url = f"{_external_base_url()}/ogrenci.html?odev={assignment_id}"
    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, border=1, box_size=10)
    buf = io.BytesIO()
    img.save(buf)
    resp = app.response_class(buf.getvalue(), mimetype="image/svg+xml")
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


@app.route("/api/teacher/assignments/<int:assignment_id>/cancel", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="assignments.cancel")
def api_teacher_cancel_assignment(assignment_id):
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    assignment = db.execute(
        "SELECT teacher_id FROM assignments WHERE id = ? AND organization_id = ?", (assignment_id, org_id)
    ).fetchone()
    if not assignment:
        return jsonify({"error": "Ödev bulunamadı."}), 404
    if session.get("role") == "teacher" and assignment["teacher_id"] != session["user_id"]:
        return jsonify({"error": "Bu ödeve erişim yetkiniz yok."}), 403
    db.execute(
        "UPDATE assignments SET status = 'cancelled', updated_at = ? WHERE id = ?",
        (datetime.now().isoformat(), assignment_id),
    )
    db.commit()
    log_audit(db, "ASSIGNMENT_CANCELLED", resource_type="assignment", resource_id=assignment_id)
    return jsonify({"ok": True})


# ---- Ödev Takip: öğrenci × ödev çizelgesi (durum kuralları: odev_takip.py) ----
ODEV_TAKIP_EN_FAZLA = 60


def _odev_dersleri(db, odevler):
    """{assignment_id: ders adı}. Önce ödev tarifindeki ders, yoksa
    sorularının çoğunluğunun dersi (native: subjects, Drive: 'ders')."""
    out, eksik = {}, []
    for a in odevler:
        ad = None
        if a["recipe_json"]:
            try:
                ad = (json.loads(a["recipe_json"]) or {}).get("subjectName")
            except (ValueError, TypeError, AttributeError):
                ad = None
        if ad:
            out[a["id"]] = str(ad).strip()
        else:
            eksik.append(a["id"])
    if not eksik:
        return out
    ph = ",".join("?" * len(eksik))
    sayim = {}
    for r in db.execute(
        f"SELECT aq.assignment_id, s.name ad, COUNT(*) c FROM assignment_questions aq "
        f"JOIN question_bank qb ON qb.id = aq.question_bank_id JOIN subjects s ON s.id = qb.subject_id "
        f"WHERE aq.assignment_id IN ({ph}) GROUP BY aq.assignment_id, s.name", eksik,
    ).fetchall():
        sayim.setdefault(r["assignment_id"], collections.Counter())[r["ad"]] += r["c"]
    drive = db.execute(
        f"SELECT assignment_id, drive_soru_referans_id ref FROM assignment_questions "
        f"WHERE soru_kaynagi = 'drive_havuzu' AND assignment_id IN ({ph})", eksik,
    ).fetchall()
    if drive:
        lookup = {d["soru_id"]: d for d in soru_havuzu_drive.get_all_questions()}
        for r in drive:
            ad = ((lookup.get(r["ref"]) or {}).get("ders") or "").strip()
            if ad:
                sayim.setdefault(r["assignment_id"], collections.Counter())[ad] += 1
    for aid in eksik:
        if sayim.get(aid):
            out[aid] = sayim[aid].most_common(1)[0][0]
    return out


@app.route("/api/teacher/assignments/tracking")
@login_required(role=("teacher", "admin", "super_admin"), permission="assignments.view_results")
def api_teacher_assignment_tracking():
    """Ödev Takip ekranı: seçili şubede, tarih aralığında verilen aktif
    ödevler × şubenin öğrencileri. Öğretmen yalnızca kendi ödevlerini görür.
    Sorgu: class, from, to (YYYY-MM-DD, ödevin verildiği gün), subject."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    q = "SELECT * FROM assignments WHERE organization_id = ? AND status = 'active'"
    params = [org_id]
    if session.get("role") == "teacher":
        q += " AND teacher_id = ?"
        params.append(session["user_id"])
    hepsi = db.execute(q + " ORDER BY created_at, id", params).fetchall()

    sinif_sayim = collections.Counter(a["class_name"] for a in hepsi)
    siniflar = sorted(sinif_sayim, key=lambda c: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", c or "")])
    sinif = (request.args.get("class") or "").strip()
    if sinif not in sinif_sayim:
        sinif = hepsi[-1]["class_name"] if hepsi else ""
    bos_yanit = {"classes": [{"name": c, "count": sinif_sayim[c]} for c in siniflar], "className": sinif,
                 "subjects": [], "assignments": [], "students": [], "summary": None, "weekly": [], "attention": [],
                 "truncated": False}
    if not sinif:
        return jsonify(bos_yanit)

    odevler = [a for a in hepsi if a["class_name"] == sinif]
    ders = _odev_dersleri(db, odevler)
    bos_yanit["subjects"] = sorted({d for d in ders.values() if d}, key=lambda x: x.casefold())
    bas = odev_takip._gun(request.args.get("from"))
    bit = odev_takip._gun(request.args.get("to"))
    secili_ders = (request.args.get("subject") or "").strip()
    odevler = [a for a in odevler
               if (not bas or (odev_takip._gun(a["created_at"]) or bas) >= bas)
               and (not bit or (odev_takip._gun(a["created_at"]) or bit) <= bit)
               and (not secili_ders or ders.get(a["id"]) == secili_ders)]
    truncated = len(odevler) > ODEV_TAKIP_EN_FAZLA
    odevler = odevler[-ODEV_TAKIP_EN_FAZLA:]
    bos_yanit["truncated"] = truncated

    ogrenciler = db.execute(
        "SELECT id, first_name, last_name, school_number FROM students WHERE organization_id = ? AND class_name = ? "
        "ORDER BY CAST(school_number AS INTEGER), school_number, last_name, first_name",
        (org_id, sinif),
    ).fetchall()
    if not odevler or not ogrenciler:
        return jsonify(bos_yanit)

    bugun = datetime.now().date()
    durumlar = odev_takip.toplu_durumlar(db, odevler, [s["id"] for s in ogrenciler], bugun=bugun)
    kisa = {"tam": "T", "kismi": "K", "yapmadi": "Y", "bekliyor": "B", "muaf": "M"}

    def _ozet(liste):
        say = collections.Counter(d["durum"] for d in liste)
        teslim = [d for d in liste if d["durum"] in ("tam", "kismi")]
        # Kontrol listesinde teslim zamanı bilinmez: zamanında oranına katılmaz.
        zamanli = [d for d in teslim if not d.get("kontrol")]
        cevap = sum(d["cevaplanan"] for d in teslim)
        return {
            "oran": odev_takip.oran([d["durum"] for d in liste]),
            "tam": say["tam"], "kismi": say["kismi"], "yapmadi": say["yapmadi"],
            "bekliyor": say["bekliyor"], "muaf": say["muaf"],
            "gec": sum(1 for d in zamanli if d["gec"]),
            "zamaninda": round(100 * sum(1 for d in zamanli if not d["gec"]) / len(zamanli)) if zamanli else None,
            "basari": round(100 * sum(d["dogru"] for d in teslim) / cevap) if cevap else None,
        }

    odev_out = []
    for a in odevler:
        liste = [durumlar[(a["id"], s["id"])] for s in ogrenciler]
        son = odev_takip.son_gun(a["due_date"], a["created_at"])
        odev_out.append({
            "id": a["id"], "title": a["title"], "dueDate": a["due_date"], "createdAt": a["created_at"],
            "type": a["assignment_type"] or "manual", "subject": ders.get(a["id"]),
            "acik": bool(son and bugun <= son), **_ozet(liste),
            # kontrol listesi: son tarihi geçmiş ama öğretmenin henüz işaretlemediği öğrenci sayısı
            "kontrolBekleyen": sum(1 for d in liste if d["durum"] == "bekliyor")
            if a["assignment_type"] == odev_takip.KONTROL_TURU and son and bugun > son else 0,
        })

    ogr_out, dikkat = [], []
    for s in ogrenciler:
        liste = [durumlar[(a["id"], s["id"])] for a in odevler]
        oz = _ozet(liste)
        sayilan = [d["durum"] for d in liste if d["durum"] in odev_takip.SAYILAN]
        son3 = len(sayilan) >= 3 and all(d == "yapmadi" for d in sayilan[-3:])
        ad = f'{s["first_name"]} {s["last_name"]}'.strip()
        ogr_out.append({
            "id": s["id"], "name": ad, "no": s["school_number"], **oz,
            "son3": son3,
            "cells": [{"d": kisa[d["durum"]], "g": 1 if d["gec"] else 0, "b": d["basari"],
                       "c": d["cevaplanan"], "s": d["soru"], "n": d.get("not")} for d in liste],
        })
        nedenler = []
        if son3:
            nedenler.append("Son 3 ödevi yapmadı")
        if len(sayilan) >= 3 and oz["oran"] is not None and oz["oran"] < 50:
            nedenler.append(f"Ödev yapma oranı %{oz['oran']}")
        if nedenler:
            dikkat.append({"id": s["id"], "name": ad, "no": s["school_number"], "oran": oz["oran"], "nedenler": nedenler})
    dikkat.sort(key=lambda x: (x["oran"] if x["oran"] is not None else 101))

    haftalar = {}
    for a in odevler:
        son = odev_takip.son_gun(a["due_date"], a["created_at"])
        if not son:
            continue
        hafta = odev_takip.hafta_basi(son).isoformat()
        haftalar.setdefault(hafta, []).extend(durumlar[(a["id"], s["id"])]["durum"] for s in ogrenciler)
    weekly = [{"hafta": h, "oran": odev_takip.oran(v)} for h, v in sorted(haftalar.items())]
    weekly = [w for w in weekly if w["oran"] is not None]

    tum = [durumlar[k] for k in durumlar]
    ozet = _ozet(tum)
    ozet["odevSayisi"] = len(odevler)
    ozet["ogrenciSayisi"] = len(ogrenciler)
    return jsonify({**bos_yanit, "assignments": odev_out, "students": ogr_out, "summary": ozet,
                    "weekly": weekly, "attention": dikkat})


@app.route("/api/teacher/assignments/<int:assignment_id>/student-status", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="assignments.view_results")
def api_teacher_assignment_student_status(assignment_id):
    """Tek öğrencinin bu ödevdeki işareti. Soru ödevinde yalnızca muaf;
    kontrol listesinde tam / kismi / yapmadi / muaf.
    Gövde: {"studentId": 12, "status": "muaf" | ... | null, "note"?: "..."}."""
    data = request.get_json(silent=True) or {}
    return _odev_isaretlerini_yaz(assignment_id, [data])


@app.route("/api/teacher/assignments/<int:assignment_id>/checks", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="assignments.view_results")
def api_teacher_assignment_checks(assignment_id):
    """Kontrol listesi toplu kayıt. Gövde: {"entries": [{studentId, status, note}]}.
    status null = işareti kaldır (öğrenci yeniden "kontrol edilmedi" olur)."""
    entries = (request.get_json(silent=True) or {}).get("entries")
    if not isinstance(entries, list) or not entries:
        return jsonify({"error": "Kaydedilecek işaret yok."}), 400
    if len(entries) > 2000:
        return jsonify({"error": "Tek seferde en fazla 2000 öğrenci işaretlenebilir."}), 400
    return _odev_isaretlerini_yaz(assignment_id, entries)


def _odev_isaretlerini_yaz(assignment_id, entries):
    """assignment_student_status yazımı (tek + toplu uç ortak). Hepsi geçerliyse
    yazar; bir tanesi bile geçersizse hiçbirini yazmaz."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    a = db.execute("SELECT id, teacher_id, class_name, assignment_type FROM assignments "
                   "WHERE id = ? AND organization_id = ?", (assignment_id, org_id)).fetchone()
    if not a:
        return jsonify({"error": "Ödev bulunamadı."}), 404
    if session.get("role") == "teacher" and a["teacher_id"] != session["user_id"]:
        return jsonify({"error": "Bu ödeve erişim yetkiniz yok."}), 403
    kontrol = a["assignment_type"] == odev_takip.KONTROL_TURU
    izinli = odev_takip.KONTROL_DURUMLARI if kontrol else ("muaf",)
    sinif = {r["id"] for r in db.execute(
        "SELECT id FROM students WHERE organization_id = ? AND class_name = ?", (org_id, a["class_name"]),
    ).fetchall()}
    temiz = []
    for e in entries:
        if not isinstance(e, dict):
            return jsonify({"error": "Geçersiz kayıt."}), 400
        try:
            sid = int(e.get("studentId"))
        except (TypeError, ValueError):
            return jsonify({"error": "Öğrenci seçilmedi."}), 400
        if sid not in sinif:
            return jsonify({"error": "Öğrenci bu şubede değil."}), 404
        status = e.get("status")
        if status is not None and status not in izinli:
            return jsonify({"error": "Geçersiz durum."}), 400
        note = str(e.get("note") or "").strip()[:200] or None
        temiz.append((sid, status, note))
    now = datetime.now().isoformat(timespec="seconds")
    kaydedilen = silinen = 0
    for sid, status, note in temiz:
        if status:
            db.execute(
                "INSERT INTO assignment_student_status (assignment_id, student_id, status, note, updated_by, updated_at) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT(assignment_id, student_id) DO UPDATE SET "
                "status=excluded.status, note=excluded.note, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                (assignment_id, sid, status, note, session.get("user_id"), now),
            )
            kaydedilen += 1
        else:
            silinen += db.execute("DELETE FROM assignment_student_status WHERE assignment_id = ? AND student_id = ?",
                                  (assignment_id, sid)).rowcount
    db.commit()
    log_audit(db, "ASSIGNMENT_CHECKS_SAVED" if kontrol else
              ("ASSIGNMENT_STUDENT_EXEMPT" if kaydedilen else "ASSIGNMENT_STUDENT_UNEXEMPT"),
              resource_type="assignment", resource_id=assignment_id)
    return jsonify({"ok": True, "saved": kaydedilen, "cleared": silinen})


@app.route("/api/student/assignments")
@login_required(role="student", permission="assignments.view")
def api_student_list_assignments():
    student_id = session.get("student_id")
    if not student_id:
        return jsonify([])
    db = get_db()
    student = db.execute(
        "SELECT organization_id, class_name FROM students WHERE id = ?", (student_id,)
    ).fetchone()
    if not student or not student["class_name"]:
        return jsonify([])
    rows = db.execute(
        "SELECT * FROM assignments WHERE organization_id = ? AND class_name = ? AND status = 'active' "
        "ORDER BY created_at DESC",
        (student["organization_id"], student["class_name"]),
    ).fetchall()
    durumlar = odev_takip.toplu_durumlar(db, rows, [student_id])
    out = []
    for a in rows:
        d = durumlar[(a["id"], student_id)]
        out.append({
            "id": a["id"], "title": a["title"], "description": a["description"],
            "dueDate": a["due_date"], "totalQuestions": d["soru"],
            "type": odev_takip.tur(a), "durum": d["durum"],
            "completed": d["durum"] == "tam",
        })
    return jsonify(out)


@app.route("/api/student/assignments/<int:assignment_id>")
@login_required(role="student", permission="assignments.view")
def api_student_assignment_detail(assignment_id):
    student_id = session.get("student_id")
    db = get_db()
    student = db.execute("SELECT organization_id, class_name FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        return jsonify({"error": "Öğrenci bulunamadı."}), 404
    assignment = db.execute(
        "SELECT * FROM assignments WHERE id = ? AND organization_id = ? AND class_name = ?",
        (assignment_id, student["organization_id"], student["class_name"]),
    ).fetchone()
    if not assignment:
        return jsonify({"error": "Ödev bulunamadı."}), 404

    # student_id IS NULL: paylasimli (manuel/otomatik) - herkes ayni soruyu
    # gorur. dolu: akilli moddaki KISISELLESTIRILMIS set - SADECE o ogrenciye
    # ait olanlar (bkz. api_teacher_create_assignment mode='smart').
    #
    # LEFT JOIN (bolum 5/6): eskiden buradaki INNER JOIN, drive_havuzu'ndan
    # (question_bank_id NULL) secilmis sorulari ogrenciye HIC GOSTERMEZDI -
    # bkz. Faz 5 kesif notu. Gorsel de artik /api/drive-havuzu/image
    # proxy'sinden (Faz 4) gelebiliyor.
    questions = db.execute(
        "SELECT aq.question_bank_id, aq.soru_kaynagi, aq.drive_soru_referans_id, aq.drive_file_id, "
        "qb.display_code, qb.question_text, qb.image_path, qb.question_type "
        "FROM assignment_questions aq LEFT JOIN question_bank qb ON qb.id = aq.question_bank_id "
        "WHERE aq.assignment_id = ? AND (aq.student_id IS NULL OR aq.student_id = ?) ORDER BY aq.order_index",
        (assignment_id, student_id),
    ).fetchall()
    drive_lookup = {d["soru_id"]: d for d in soru_havuzu_drive.get_all_questions()}

    my_submissions = {}
    for r in db.execute(
        "SELECT question_bank_id, soru_kaynagi, drive_soru_referans_id, answer, is_correct FROM assignment_submissions "
        "WHERE assignment_id = ? AND student_id = ?", (assignment_id, student_id),
    ).fetchall():
        key = ("drive_havuzu", r["drive_soru_referans_id"]) if r["soru_kaynagi"] == "drive_havuzu" else ("native_db", r["question_bank_id"])
        my_submissions[key] = dict(r)

    out_questions = []
    for q in questions:
        if q["soru_kaynagi"] == "drive_havuzu":
            key = ("drive_havuzu", q["drive_soru_referans_id"])
            d = drive_lookup.get(q["drive_soru_referans_id"]) or {}
            display_code = d.get("display_id") or q["drive_soru_referans_id"]
            has_image = bool(q["drive_file_id"])
            image_url = soru_havuzu_merge.drive_gorsel_url(q["drive_file_id"])
            question_text = None
            question_type = d.get("soru_turu")
        else:
            key = ("native_db", q["question_bank_id"])
            display_code = q["display_code"]
            has_image = bool(q["image_path"])
            image_url = f"/api/student/question-image/{q['question_bank_id']}" if has_image else None
            question_text = q["question_text"]
            question_type = q["question_type"]
        sub = my_submissions.get(key) or {}
        out_questions.append({
            "questionBankId": q["question_bank_id"], "driveReferansId": q["drive_soru_referans_id"],
            "kaynak": q["soru_kaynagi"], "displayCode": display_code,
            "questionText": question_text, "questionType": question_type,
            "hasImage": has_image, "imageUrl": image_url,
            "myAnswer": sub.get("answer"), "isCorrect": sub.get("is_correct"),
        })

    kontrol = None
    if odev_takip.tur(assignment) == odev_takip.KONTROL_TURU:
        r = db.execute("SELECT status, note FROM assignment_student_status WHERE assignment_id = ? AND student_id = ?",
                       (assignment_id, student_id)).fetchone()
        d = odev_takip.kontrol_durumu(r["status"] if r else None, r["note"] if r else None)
        kontrol = {"durum": d["durum"], "not": d["not"]}
    return jsonify({
        "id": assignment["id"], "title": assignment["title"], "description": assignment["description"],
        "dueDate": assignment["due_date"], "status": assignment["status"],
        "type": odev_takip.tur(assignment), "kontrol": kontrol,
        "questions": out_questions,
    })


_DIFFICULTY_POINTS = {"kolay": 1, "orta": 2, "zor": 3}
MASTERY_MIN_ATTEMPTS = 3
MASTERY_MIN_PATTERNS = 2
MASTERY_THRESHOLD = 75.0


def _record_attempt(db, student_id, question_id, assignment_id=None, exam_id=None,
                     answer=None, is_correct=None, score=None, started_at=None, duration_seconds=None):
    """admin-panel-soru-havuzu-2 bölüm 10.6: HER anlamlı çözümü kalıcı,
    APPEND-ONLY olarak kaydeder (assignment_submissions'ın aksine üzerine
    yazmaz - bkz. tablo yorumu) ve etkilenen becerilerin mastery'sini
    yeniden hesaplar. question_bank.difficulty/question_pattern o ANKİ
    değeriyle denormalize edilir."""
    q = db.execute(
        "SELECT difficulty, question_pattern FROM question_bank WHERE id = ?", (question_id,)
    ).fetchone()
    now = datetime.now().isoformat()
    db.execute(
        "INSERT INTO student_question_attempts (student_id, question_id, assignment_id, exam_id, answer, "
        "is_correct, score, difficulty_at_attempt, question_pattern_at_attempt, started_at, answered_at, "
        "duration_seconds, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (student_id, question_id, assignment_id, exam_id, answer,
         None if is_correct is None else (1 if is_correct else 0), score,
         q["difficulty"] if q else None, q["question_pattern"] if q else None,
         started_at, now, duration_seconds, now),
    )
    skill_ids = [r["skill_id"] for r in db.execute(
        "SELECT skill_id FROM question_skills WHERE question_id = ?", (question_id,)
    ).fetchall()]
    for skill_id in skill_ids:
        _recompute_student_skill_mastery(db, student_id, skill_id)
    db.commit()


def _recompute_student_skill_mastery(db, student_id, skill_id):
    """Bir (öğrenci, beceri) çiftinin mastery_percentage'ını TÜM geçmiş
    çözümlerden (student_question_attempts) yeniden hesaplar. Formül (bölüm
    10.6): Kolay doğru=1p, Orta=2p, Zor=3p, yanlış=0p; bir soru birden fazla
    beceri ölçüyorsa (question_skills.weight) bu puana o oranda katkı verir.
    Henüz notlandırılmamış (is_correct IS NULL - örn. açık uçlu, manuel
    değerlendirme bekleyen) denemeler sayılmaz."""
    rows = db.execute(
        "SELECT sqa.is_correct, sqa.difficulty_at_attempt, sqa.question_pattern_at_attempt, qs.weight "
        "FROM student_question_attempts sqa "
        "JOIN question_skills qs ON qs.question_id = sqa.question_id AND qs.skill_id = ? "
        "WHERE sqa.student_id = ? AND sqa.is_correct IS NOT NULL",
        (skill_id, student_id),
    ).fetchall()
    now = datetime.now().isoformat()
    if not rows:
        db.execute("DELETE FROM student_skills WHERE student_id=? AND skill_id=?", (student_id, skill_id))
        return

    earned = possible = 0.0
    patterns = set()
    for r in rows:
        points = _DIFFICULTY_POINTS.get(r["difficulty_at_attempt"], 2)  # bilinmeyen zorluk -> 'orta' varsay
        weight_frac = (r["weight"] or 100) / 100.0
        possible += points * weight_frac
        if r["is_correct"]:
            earned += points * weight_frac
        if r["question_pattern_at_attempt"]:
            patterns.add(r["question_pattern_at_attempt"])

    mastery_pct = round((earned / possible * 100), 2) if possible > 0 else 0.0
    attempts_count = len(rows)
    distinct_patterns = len(patterns)
    is_confirmed_now = (
        attempts_count >= MASTERY_MIN_ATTEMPTS
        and distinct_patterns >= MASTERY_MIN_PATTERNS
        and mastery_pct >= MASTERY_THRESHOLD
    )

    existing = db.execute(
        "SELECT mastery_confirmed, confirmed_at FROM student_skills WHERE student_id=? AND skill_id=?",
        (student_id, skill_id),
    ).fetchone()
    if is_confirmed_now:
        # Ilk onaylandigi tarihi koru (tekrar tekrar "simdi onaylandi" gibi
        # gorunmesin) - zaten onayliysa eski confirmed_at'i tasi.
        confirmed_at = existing["confirmed_at"] if (existing and existing["mastery_confirmed"] and existing["confirmed_at"]) else now
    else:
        confirmed_at = None

    db.execute(
        "INSERT INTO student_skills (student_id, skill_id, mastery_percentage, attempts_count, "
        "distinct_patterns_count, mastery_confirmed, confirmed_at, updated_at) VALUES (?,?,?,?,?,?,?,?) "
        "ON CONFLICT(student_id, skill_id) DO UPDATE SET "
        "mastery_percentage=excluded.mastery_percentage, attempts_count=excluded.attempts_count, "
        "distinct_patterns_count=excluded.distinct_patterns_count, mastery_confirmed=excluded.mastery_confirmed, "
        "confirmed_at=excluded.confirmed_at, updated_at=excluded.updated_at",
        (student_id, skill_id, mastery_pct, attempts_count, distinct_patterns,
         int(is_confirmed_now), confirmed_at, now),
    )


_DIFFICULTY_ORDER = ["kolay", "orta", "zor"]


def _next_difficulty(current_difficulty, recent_is_correct_desc):
    """admin-panel-soru-havuzu-2 bölüm 10.5 (zorluk otomatik ayarlama).
    recent_is_correct_desc: en YENİDEN en ESKİYE sıralı, en az son 3 denemenin
    doğru/yanlış (bool) listesi. Sadece 2 ardışık yanlış / 3 ardışık yanlış /
    3 ardışık doğru zorluğu DEĞİŞTİRİR - 1 yanlış, 1 doğru, 2 doğru aynı
    zorlukta kalır (sadece farklı soru kalıbı önerilir, bkz. çağıran yer).
    Tavanda/tabanda taşma yok. Döner: (yeni_zorluk, destek_gerekiyor_mu)."""
    idx = _DIFFICULTY_ORDER.index(current_difficulty) if current_difficulty in _DIFFICULTY_ORDER else 1
    if not recent_is_correct_desc:
        return _DIFFICULTY_ORDER[idx], False

    consecutive_wrong = 0
    for correct in recent_is_correct_desc:
        if correct is False:
            consecutive_wrong += 1
        else:
            break
    consecutive_right = 0
    for correct in recent_is_correct_desc:
        if correct is True:
            consecutive_right += 1
        else:
            break

    if consecutive_wrong >= 3:
        return _DIFFICULTY_ORDER[0], True
    if consecutive_wrong == 2:
        return _DIFFICULTY_ORDER[max(0, idx - 1)], False
    if consecutive_right >= 3:
        return _DIFFICULTY_ORDER[min(len(_DIFFICULTY_ORDER) - 1, idx + 1)], False
    return _DIFFICULTY_ORDER[idx], False


def _find_similar_question(db, org_id, subject_id, grade_level, topic_id, skill_id,
                            difficulty, exclude_ids=None, exclude_pattern=None):
    """admin-panel-soru-havuzu-2 bölüm 10.8 (benzer soru bulma). Sıralı
    gevşetme: bulunamazsa EN SONDAKİ (en az önemli) kısıtlamadan başlayarak
    düşürülür - Ders/Sınıf (organization_id/subject_id/grade_level) HİÇBİR
    AŞAMADA gevşetilmez. 'Farklı soru kalıbı' bir filtre değil ÖNCELİKtir -
    her aşamada bulunan aday kümesi içinde varsa tercih edilir, yoksa
    aday kümesinin ilk sorusuna düşülür."""
    exclude_ids = exclude_ids or set()
    stages = [
        {"topic": True,  "skill": True,  "difficulty": True,  "avoid_recent": True},
        {"topic": True,  "skill": True,  "difficulty": True,  "avoid_recent": False},
        {"topic": True,  "skill": True,  "difficulty": False, "avoid_recent": False},
        {"topic": True,  "skill": False, "difficulty": False, "avoid_recent": False},
        {"topic": False, "skill": False, "difficulty": False, "avoid_recent": False},
    ]
    for stage in stages:
        query = "SELECT DISTINCT qb.id, qb.question_pattern FROM question_bank qb "
        params = []
        if stage["skill"] and skill_id:
            query += "JOIN question_skills qs ON qs.question_id = qb.id AND qs.skill_id = ? "
            params.append(skill_id)
        query += "WHERE qb.organization_id=? AND qb.status='published' AND qb.subject_id=? AND qb.grade_level=? "
        params += [org_id, subject_id, grade_level]
        if stage["topic"] and topic_id:
            query += "AND qb.topic_id=? "
            params.append(topic_id)
        if stage["difficulty"] and difficulty:
            query += "AND qb.difficulty=? "
            params.append(difficulty)
        if stage["avoid_recent"] and exclude_ids:
            query += f"AND qb.id NOT IN ({','.join('?' * len(exclude_ids))}) "
            params += list(exclude_ids)
        rows = db.execute(query, params).fetchall()
        if not rows:
            continue
        if exclude_pattern:
            preferred = [r for r in rows if r["question_pattern"] != exclude_pattern]
            if preferred:
                return preferred[0]["id"]
        return rows[0]["id"]
    return None


def _compute_next_recommendation(db, org_id, student_id, question_id):
    """admin-panel-soru-havuzu-2 bölüm 10.5+10.8'i birleştirir: öğrenci
    question_id'yi çözdükten SONRA, performansına göre önerilen bir sonraki
    soruyu hesaplar. Hem GET /next-question (ödev bağlamında) hem POST
    /practice/answer (bölüm 10.7 öncesi minimal pratik modu) tarafından
    kullanılan tek ortak çekirdek - iki uç aynı mantığı KOPYALAMASIN diye."""
    q = db.execute(
        "SELECT subject_id, grade_level, topic_id, difficulty, question_pattern, explanation "
        "FROM question_bank WHERE id=? AND organization_id=?",
        (question_id, org_id),
    ).fetchone()
    if not q:
        return None

    skill_row = db.execute(
        "SELECT skill_id FROM question_skills WHERE question_id=? ORDER BY weight DESC LIMIT 1",
        (question_id,),
    ).fetchone()
    skill_id = skill_row["skill_id"] if skill_row else None

    recent_rows = db.execute(
        "SELECT is_correct FROM student_question_attempts "
        "WHERE student_id=? AND question_id=? AND is_correct IS NOT NULL "
        "ORDER BY answered_at DESC LIMIT 5",
        (student_id, question_id),
    ).fetchall()
    recent_is_correct = [bool(r["is_correct"]) for r in recent_rows]

    next_difficulty, needs_support = _next_difficulty(q["difficulty"], recent_is_correct)

    recent_solved_ids = {
        r["question_id"] for r in db.execute(
            "SELECT DISTINCT question_id FROM student_question_attempts "
            "WHERE student_id=? AND answered_at >= ?",
            (student_id, (datetime.now() - timedelta(days=7)).isoformat()),
        ).fetchall()
    }
    recent_solved_ids.add(question_id)

    next_id = _find_similar_question(
        db, org_id, q["subject_id"], q["grade_level"], q["topic_id"], skill_id,
        next_difficulty, exclude_ids=recent_solved_ids, exclude_pattern=q["question_pattern"],
    )

    return {
        "recommendedDifficulty": next_difficulty,
        "needsSupport": needs_support,
        "supportExplanation": q["explanation"] if needs_support else None,
        "nextQuestionId": next_id,
        "nextQuestionImageUrl": f"/api/student/question-image/{next_id}" if next_id else None,
    }


@app.route("/api/student/next-question/<int:question_id>")
@login_required(role="student", permission="assignments.view")
def api_student_next_question(question_id):
    """Yetkilendirme: bu öğrencinin bu soru için GERÇEKTEN en az bir
    denemesi olması şart (student_question_attempts) - aksi halde rastgele
    question_id deneyerek başka konulara/becerilere ait soru/zorluk bilgisi
    sızdırılabilirdi (IDOR)."""
    student_id = session.get("student_id")
    if not student_id:
        return jsonify({"error": "Öğrenci hesabı bulunamadı."}), 400
    db = get_db()
    student = db.execute("SELECT organization_id FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        return jsonify({"error": "Öğrenci bulunamadı."}), 404

    attempt = db.execute(
        "SELECT 1 FROM student_question_attempts WHERE student_id=? AND question_id=? LIMIT 1",
        (student_id, question_id),
    ).fetchone()
    if not attempt:
        return jsonify({"error": "Bu soruya ait bir çözüm kaydınız yok."}), 404

    result = _compute_next_recommendation(db, student["organization_id"], student_id, question_id)
    if result is None:
        return jsonify({"error": "Soru bulunamadı."}), 404
    return jsonify(result)


@app.route("/api/student/practice/subjects")
@login_required(role="student", permission="assignments.view")
def api_student_practice_subjects():
    """Pratik modu (bölüm 10.5+10.8'in öğrenci tarafında kullanılabilir
    hale gelmesi) - öğrencinin kendi sınıf seviyesinde (class_name'den
    türetilen grade_level) yayınlanmış sorusu bulunan dersleri listeler."""
    student_id = session.get("student_id")
    if not student_id:
        return jsonify({"error": "Öğrenci hesabı bulunamadı."}), 400
    db = get_db()
    student = db.execute("SELECT organization_id, class_name FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        return jsonify({"error": "Öğrenci bulunamadı."}), 404
    grade_level = (student["class_name"] or "").split("/")[0].strip()

    rows = db.execute(
        "SELECT DISTINCT s.id, s.name FROM subjects s "
        "JOIN question_bank qb ON qb.subject_id = s.id "
        "WHERE qb.organization_id=? AND qb.status='published' AND qb.grade_level=? "
        "ORDER BY s.name",
        (student["organization_id"], grade_level),
    ).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/student/practice/start")
@login_required(role="student", permission="assignments.view")
def api_student_practice_start():
    """Pratik moduna 'soğuk başlangıç' - bir önceki soru olmadığı için
    _compute_next_recommendation kullanılamaz. Konu seçimi: bu öğrencinin bu
    dersteki (varsa) EN ZAYIF becerisine bağlı konu öncelikli - hiç veri
    yoksa/eşit sıradaysa ilk uygun konuya düşülür (COALESCE(...,0) ile hiç
    denenmemiş beceriler 0 mastery gibi davranıp doğal olarak öne çıkar).
    Başlangıç zorluğu 'orta' - bilinmeyen seviye için makul, aşırı kolay/zor
    başlayıp gereksiz sallanmayı önleyen standart bir varsayılan."""
    student_id = session.get("student_id")
    if not student_id:
        return jsonify({"error": "Öğrenci hesabı bulunamadı."}), 400
    subject_id = request.args.get("subjectId", type=int)
    if not subject_id:
        return jsonify({"error": "subjectId gerekli."}), 400
    db = get_db()
    student = db.execute("SELECT organization_id, class_name FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        return jsonify({"error": "Öğrenci bulunamadı."}), 404
    grade_level = (student["class_name"] or "").split("/")[0].strip()
    org_id = student["organization_id"]

    topic_row = db.execute(
        "SELECT qb.topic_id, MIN(COALESCE(ss.mastery_percentage, 0)) AS min_mastery "
        "FROM question_bank qb "
        "LEFT JOIN question_skills qs ON qs.question_id = qb.id "
        "LEFT JOIN student_skills ss ON ss.skill_id = qs.skill_id AND ss.student_id = ? "
        "WHERE qb.organization_id=? AND qb.subject_id=? AND qb.grade_level=? "
        "AND qb.status='published' AND qb.topic_id IS NOT NULL "
        "GROUP BY qb.topic_id ORDER BY min_mastery ASC LIMIT 1",
        (student_id, org_id, subject_id, grade_level),
    ).fetchone()
    topic_id = topic_row["topic_id"] if topic_row else None

    question_id = _find_similar_question(
        db, org_id, subject_id, grade_level, topic_id, None, "orta", exclude_ids=set(),
    )
    if not question_id:
        return jsonify({"error": "Bu ders/sınıf seviyesinde uygun soru bulunamadı."}), 404
    return jsonify({
        "questionId": question_id,
        "questionImageUrl": f"/api/student/question-image/{question_id}",
    })


@app.route("/api/student/practice/answer", methods=["POST"])
@login_required(role="student", permission="assignments.complete")
def api_student_practice_answer():
    """Pratik modunda (herhangi bir ödeve bağlı OLMAYAN) tek bir cevabı
    kaydeder ve aynı anda bir sonraki öneriyi döner - tek round-trip'te hem
    _record_attempt hem _compute_next_recommendation çalışır."""
    student_id = session.get("student_id")
    if not student_id:
        return jsonify({"error": "Öğrenci hesabı bulunamadı."}), 400
    data = request.get_json(silent=True) or {}
    question_id = data.get("questionId")
    answer_text = (data.get("answer") or "").strip()
    if not question_id or not answer_text:
        return jsonify({"error": "questionId ve answer gerekli."}), 400

    db = get_db()
    student = db.execute("SELECT organization_id FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        return jsonify({"error": "Öğrenci bulunamadı."}), 404
    org_id = student["organization_id"]

    q = db.execute(
        "SELECT correct_answer FROM question_bank WHERE id=? AND organization_id=? AND status='published'",
        (question_id, org_id),
    ).fetchone()
    if not q:
        return jsonify({"error": "Soru bulunamadı."}), 404

    is_correct_tristate = None
    if q["correct_answer"]:
        is_correct_tristate = answer_text.lower() == q["correct_answer"].strip().lower()
    _record_attempt(db, student_id, question_id, answer=answer_text, is_correct=is_correct_tristate)

    result = _compute_next_recommendation(db, org_id, student_id, question_id) or {}
    result["isCorrect"] = is_correct_tristate
    return jsonify(result)


@app.route("/api/student/study-plan/generate", methods=["POST"])
@login_required(role="student", permission="assignments.view")
def api_student_generate_study_plan():
    """admin-panel-soru-havuzu-2 bölüm 10.10: 'Deneme biter -> zayıf
    kazanımlar -> kişisel çalışma planı' zincirini ON-DEMAND (öğrenci
    butona bastığında) tetikler - senkron (bkz. api_admin_sync) gibi zaten
    kırılgan/kritik bir yola OTOMATİK kanca takmak yerine (bkz. tasarım
    kararı: bu entegrasyon isteğe bağlı bir eylem olarak başlatılıyor,
    sync pipeline'ına dokunulmuyor)."""
    student_id = session.get("student_id")
    if not student_id:
        return jsonify({"error": "Öğrenci hesabı bulunamadı."}), 400
    db = get_db()
    student = db.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        return jsonify({"error": "Öğrenci bulunamadı."}), 404
    data = request.get_json(silent=True) or {}
    exam_id = data.get("examId")

    plan_id, error = _generate_study_plan(db, student, exam_id)
    if error:
        return jsonify({"error": error}), 404
    return jsonify({"ok": True, "planId": plan_id})


@app.route("/api/student/study-plan/latest")
@login_required(role="student", permission="assignments.view")
def api_student_latest_study_plan():
    student_id = session.get("student_id")
    if not student_id:
        return jsonify({"error": "Öğrenci hesabı bulunamadı."}), 400
    db = get_db()
    plan = db.execute(
        "SELECT * FROM personal_study_plans WHERE student_id=? AND status='active' ORDER BY created_at DESC LIMIT 1",
        (student_id,),
    ).fetchone()
    if not plan:
        return jsonify(None)

    rows = db.execute(
        "SELECT pq.question_id, pq.matched_kazanim, pq.order_index "
        "FROM personal_study_plan_questions pq WHERE pq.plan_id=? ORDER BY pq.order_index",
        (plan["id"],),
    ).fetchall()
    attempted = {
        r["question_id"] for r in db.execute(
            "SELECT DISTINCT question_id FROM student_question_attempts "
            "WHERE student_id=? AND question_id IN ({})".format(",".join("?" * len(rows)) or "NULL"),
            (student_id, *[r["question_id"] for r in rows]),
        ).fetchall()
    } if rows else set()

    return jsonify({
        "planId": plan["id"], "createdAt": plan["created_at"],
        "questions": [{
            "questionId": r["question_id"],
            "questionImageUrl": f"/api/student/question-image/{r['question_id']}",
            "matchedKazanim": r["matched_kazanim"],
            "solved": r["question_id"] in attempted,
        } for r in rows],
    })


@app.route("/api/student/assignments/<int:assignment_id>/submit", methods=["POST"])
@login_required(role="student", permission="assignments.complete")
def api_student_submit_assignment(assignment_id):
    student_id = session.get("student_id")
    if not student_id:
        return jsonify({"error": "Öğrenci hesabı bulunamadı."}), 400
    db = get_db()
    student = db.execute("SELECT organization_id, class_name FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        return jsonify({"error": "Öğrenci bulunamadı."}), 404
    assignment = db.execute(
        "SELECT * FROM assignments WHERE id = ? AND organization_id = ? AND class_name = ?",
        (assignment_id, student["organization_id"], student["class_name"]),
    ).fetchone()
    if not assignment:
        return jsonify({"error": "Ödev bulunamadı."}), 404
    if assignment["status"] != "active":
        return jsonify({"error": "Bu ödev artık aktif değil."}), 400

    data = request.get_json(silent=True) or {}
    answers = data.get("answers") or []
    if not isinstance(answers, list) or not answers:
        return jsonify({"error": "En az bir cevap gerekli."}), 400

    # Akilli modda (bkz. api_teacher_create_assignment) her ogrencinin
    # KENDINE ozel bir soru seti vardir - student_id filtresi olmadan bu
    # ogrenci, ayni odevdeki BASKA bir ogrenciye ozel bir soruyu da
    # cevaplayabilir/kaydedebilirdi.
    #
    # Bolum 5/6: gecerli soru kumesi artik iki ayri kimlik uzayindan olusuyor
    # (native question_bank_id VE drive_soru_referans_id) - eskiden burada
    # sadece question_bank_id kontrol ediliyordu, bir drive sorusuna cevap
    # HICBIR ZAMAN kaydedilemiyordu (valid_question_ids'te hic yer almiyordu).
    aq_rows = db.execute(
        "SELECT question_bank_id, soru_kaynagi, drive_soru_referans_id FROM assignment_questions "
        "WHERE assignment_id = ? AND (student_id IS NULL OR student_id = ?)",
        (assignment_id, student_id),
    ).fetchall()
    valid_question_ids = {r["question_bank_id"] for r in aq_rows if r["soru_kaynagi"] != "drive_havuzu"}
    valid_drive_ids = {r["drive_soru_referans_id"] for r in aq_rows if r["soru_kaynagi"] == "drive_havuzu"}
    drive_lookup = {d["soru_id"]: d for d in soru_havuzu_drive.get_all_questions()} if valid_drive_ids else {}

    # Gonderilen cevap KILITLENIR: ogrenci gonderdikten hemen sonra dogru/
    # yanlis isaretini gordugu icin, cevabi degistirip yeniden gondermeye
    # izin vermek dort sikli bir soruda en fazla 4 denemede dogruyu bulmak
    # demekti (ogretmenin gordugu sonuc anlamsizlasiyordu). Cevaplanmamis
    # sorular sonradan cevaplanabilir; cevaplanmis olanlar atlanir.
    already_answered = set()
    for r in db.execute(
        "SELECT question_bank_id, soru_kaynagi, drive_soru_referans_id FROM assignment_submissions "
        "WHERE assignment_id = ? AND student_id = ?", (assignment_id, student_id),
    ).fetchall():
        if r["soru_kaynagi"] == "drive_havuzu":
            already_answered.add(("drive_havuzu", r["drive_soru_referans_id"]))
        else:
            already_answered.add(("native_db", r["question_bank_id"]))

    now = datetime.now().isoformat()
    saved = 0
    locked = 0
    for a in answers:
        qid = a.get("questionBankId")
        drive_ref_id = a.get("driveReferansId")
        answer_text = (a.get("answer") or "").strip()
        if not answer_text:
            continue

        if drive_ref_id is not None:
            if drive_ref_id not in valid_drive_ids:
                continue
            if ("drive_havuzu", drive_ref_id) in already_answered:
                locked += 1
                continue
            d = drive_lookup.get(drive_ref_id) or {}
            correct = (d.get("dogru_cevap") or "").strip()
            is_correct = _cevap_esit(answer_text, correct)
            db.execute(
                "INSERT INTO assignment_submissions (assignment_id, student_id, question_bank_id, "
                "soru_kaynagi, drive_soru_referans_id, answer, is_correct, submitted_at, entered_by) "
                "VALUES (?,?,NULL,'drive_havuzu',?,?,?,?,'student') "
                "ON CONFLICT(assignment_id, student_id, drive_soru_referans_id) WHERE soru_kaynagi='drive_havuzu' "
                "DO UPDATE SET answer=excluded.answer, is_correct=excluded.is_correct, submitted_at=excluded.submitted_at",
                (assignment_id, student_id, drive_ref_id, answer_text, 1 if is_correct else 0, now),
            )
            # Bolum 5/6 kesif notu: Drive havuzu sorulari bu platformun
            # beceri/mastery agacina (question_skills) hic etiketlenmemis -
            # _record_attempt/mastery guncellemesi BILEREK atlaniyor, native
            # olmayan bir soru icin sahte/anlamsiz bir beceri eslesmesi
            # uydurmaktansa bu kaydin mastery sistemine hic girmemesi tercih
            # edildi.
            saved += 1
            continue

        if qid not in valid_question_ids:
            continue
        if ("native_db", qid) in already_answered:
            locked += 1
            continue
        correct_answer = db.execute(
            "SELECT correct_answer FROM question_bank WHERE id = ?", (qid,)
        ).fetchone()
        is_correct = bool(
            correct_answer and correct_answer["correct_answer"]
            and _cevap_esit(answer_text, correct_answer["correct_answer"])
        )
        db.execute(
            "INSERT INTO assignment_submissions (assignment_id, student_id, question_bank_id, answer, "
            "is_correct, submitted_at, entered_by) VALUES (?,?,?,?,?,?,'student') "
            "ON CONFLICT(assignment_id, student_id, question_bank_id) WHERE soru_kaynagi='native_db' DO UPDATE SET "
            "answer=excluded.answer, is_correct=excluded.is_correct, submitted_at=excluded.submitted_at",
            (assignment_id, student_id, qid, answer_text, 1 if is_correct else 0, now),
        )
        # bölüm 10.6: aynı cevap AYRICA kalıcı deneme geçmişine (append-only)
        # yazılır ve etkilenen becerilerin mastery'si güncellenir - has_correct_answer
        # yoksa (örn. açık uçlu/cevap anahtarsız soru) is_correct BİLEREK None
        # (yukarıdaki assignment_submissions'tan farklı olarak "yanlış" ile
        # "henüz notlandırılmadı" karıştırılmasın diye, bkz. _recompute_student_skill_mastery).
        is_correct_tristate = bool(is_correct) if (correct_answer and correct_answer["correct_answer"]) else None
        _record_attempt(db, student_id, qid, assignment_id=assignment_id,
                         answer=answer_text, is_correct=is_correct_tristate)
        saved += 1
    db.commit()
    return jsonify({"ok": True, "saved": saved, "locked": locked})


@app.route("/api/student/question-image/<int:question_id>")
@login_required(role="student", permission="assignments.view")
def api_student_question_image(question_id):
    """Bir ödev sorusunun kırpılmış görselini öğrenciye sunar. Admin'in
    /api/admin/question-bank/image ucunun ogrenci-guvenli esdegeri - o uc
    role='admin' ister ve bu yuzden ogrenciler icin her zaman 403 dondururdu
    (bkz. js/student/ogrenci.js'teki "(Görsel soru - öğretmeninize danışın)"
    yer tutucusu - gorsel sorular ODEV SISTEMININ ANA icerik turu oldugu icin
    bu ogrenciler icin odevleri fiilen kullanilmaz kiliyordu).

    IDOR korumasi: ID tahmin ederek BASKA bir sorunun (ya da baska bir
    okulun/sinifin) gorselini gormeyi engellemek icin, sorunun GERCEKTEN bu
    ogrencinin kendi okulundaki, kendi sinifini hedefleyen bir odevin
    parcasi olmasi sart - assignment_questions -> assignments uzerinden
    dogrulanir (bkz. api_student_assignment_detail'deki ayni desen).

    Bolum 10.5+10.8 (adaptif motor, bkz. api_student_next_question) BUNA EK
    olarak, herhangi bir odevin parcasi OLMAYAN (adaptif olarak onerilen)
    'published' bir soruyu da - SADECE kendi okuluna ait olmak sartiyla -
    gosterebilir. 'published' zaten dort-goz onayindan gecmis, okul-genelinde
    (herhangi bir sinifin herhangi bir odevinde) her an kullanilabilir nihai
    durum oldugu icin bu, sinif-bazli gizliligi BOZMAZ - sadece odeve
    eklenmeden ONCE de erisilebilir kilar."""
    student_id = session.get("student_id")
    if not student_id:
        return jsonify({"error": "Öğrenci hesabı bulunamadı."}), 400
    db = get_db()
    student = db.execute("SELECT organization_id, class_name FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        return jsonify({"error": "Öğrenci bulunamadı."}), 404

    row = db.execute(
        "SELECT qb.image_path FROM question_bank qb "
        "JOIN assignment_questions aq ON aq.question_bank_id = qb.id "
        "JOIN assignments a ON a.id = aq.assignment_id "
        "WHERE qb.id = ? AND a.organization_id = ? AND a.class_name = ? LIMIT 1",
        (question_id, student["organization_id"], student["class_name"]),
    ).fetchone()
    if not row:
        row = db.execute(
            "SELECT image_path FROM question_bank WHERE id = ? AND organization_id = ? AND status = 'published'",
            (question_id, student["organization_id"]),
        ).fetchone()
    if not row or not row["image_path"]:
        return jsonify({"error": "Bulunamadı."}), 404
    filename = os.path.basename(row["image_path"])
    resp = send_from_directory(QUESTION_IMAGES_DIR, filename)
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/api/parent/assignments")
@login_required(role="parent", permission="assignments.view")
def api_parent_list_assignments():
    db = get_db()
    allowed_ids = get_allowed_student_ids(db)
    if not allowed_ids:
        return jsonify([])
    placeholders = ",".join("?" * len(allowed_ids))
    children = db.execute(
        f"SELECT id, first_name, last_name, organization_id, class_name FROM students WHERE id IN ({placeholders})",
        tuple(allowed_ids),
    ).fetchall()
    out, ozetler = [], {}
    for child in children:
        # Soru sayısı öğrencinin KENDİ setinden (akıllı modda paylaşımlı +
        # kendine özel); eskiden ödevin bütün soruları sayılıyordu ve akıllı
        # ödevi tam yapan öğrenci velisine "Bekliyor" görünüyordu.
        liste, ozet = _ogrenci_odevleri(db, child)
        if ozet:
            ozetler[str(child["id"])] = ozet
        for o in liste:
            out.append({
                "assignmentId": o["id"], "title": o["title"], "dueDate": o["dueDate"],
                "studentId": child["id"],
                "studentName": f'{child["first_name"]} {child["last_name"]}'.strip(),
                "totalQuestions": o["soru"], "answered": o["cevaplanan"],
                "durum": o["durum"], "gec": o["gec"], "type": o["type"], "subject": o["ders"],
                "accuracy": o["basari"], "note": o["not"], "sonGun": o["sonGun"],
                "completed": o["durum"] == "tam",
            })
    # ?ozet=1: veli paneli öğrenci başına ödev yapma oranını da ister (eski
    # istemciler düz liste bekler).
    if request.args.get("ozet") == "1":
        return jsonify({"odevler": out, "ozet": ozetler})
    return jsonify(out)


def _ogrenci_odevleri(db, st, bugun=None):
    """Öğrencinin sınıfındaki aktif ödevler, Ödev Takip kuralıyla (odev_takip.py).
    Veli paneli ve karne ortak kullanır. st: id, organization_id, class_name.
    Dönüş: (liste [son tarihi en yeni önde], özet | None)."""
    if not st or not st["class_name"]:
        return [], None
    rows = db.execute(
        "SELECT * FROM assignments WHERE organization_id = ? AND class_name = ? AND status = 'active' "
        "ORDER BY created_at DESC, id DESC",
        (st["organization_id"], st["class_name"]),
    ).fetchall()
    if not rows:
        return [], None
    durumlar = odev_takip.toplu_durumlar(db, rows, [st["id"]], bugun=bugun)
    dersler = _odev_dersleri(db, rows)
    liste = []
    for a in rows:
        d = durumlar[(a["id"], st["id"])]
        son = odev_takip.son_gun(a["due_date"], a["created_at"])
        liste.append({
            "id": a["id"], "title": a["title"], "dueDate": a["due_date"],
            "sonGun": son.isoformat() if son else None,
            "type": odev_takip.tur(a), "ders": dersler.get(a["id"]),
            "durum": d["durum"], "gec": d["gec"], "cevaplanan": d["cevaplanan"], "soru": d["soru"],
            "basari": d["basari"], "not": d.get("not"),
        })
    liste.sort(key=lambda o: (o["sonGun"] or "", o["id"]), reverse=True)
    say = collections.Counter(o["durum"] for o in liste)
    basarilar = [o["basari"] for o in liste if o["basari"] is not None]
    ozet = {
        "oran": odev_takip.oran([o["durum"] for o in liste]),
        "toplam": len(liste), "tam": say["tam"], "kismi": say["kismi"], "yapmadi": say["yapmadi"],
        "bekliyor": say["bekliyor"], "muaf": say["muaf"],
        "gec": sum(1 for o in liste if o["gec"]),
        "basari": round(sum(basarilar) / len(basarilar)) if basarilar else None,
    }
    return liste, ozet


# ============================================================
# API: AI (STUB) - gercek bir LLM cagrisi YAPMAZ, mevcut veriden kural
# tabanli basit ciktilar uretir. "placeholder": true alani her zaman
# donuyor - ileride gercek entegrasyon eklenirse frontend bunu ayirt edebilsin.
# ============================================================

@app.route("/api/teacher/ai/analyze-student/<int:student_id>", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="ai.analyze")
def api_ai_analyze_student(student_id):
    db = get_db()
    if not can_view_student(db, student_id):
        return jsonify({"error": "Bu öğrenciye erişim yetkiniz yok."}), 403
    report = _build_student_report(db, student_id)
    if not report:
        return jsonify({"error": "Öğrenci kaydı bulunamadı."}), 404

    compass = report.get("compass") or {}
    strong = compass.get("strong") or []
    priority = compass.get("priority") or []
    lines = []
    if strong:
        lines.append(f"Güçlü olduğu konular: {', '.join(s['kazanim'] for s in strong[:3])}.")
    if priority:
        lines.append(f"Öncelikli çalışması gereken konular: {', '.join(p['kazanim'] for p in priority[:3])}.")
    if not lines:
        lines.append("Yeterli veri birikmedi - birkaç deneme daha girildikten sonra analiz daha anlamlı olacak.")
    return jsonify({"placeholder": True, "analysis": " ".join(lines)})


@app.route("/api/teacher/ai/generate-assignment", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="ai.generate_assignment")
def api_ai_generate_assignment():
    """"AI ile Hazırla": ödev tarifine (kapsam + kolay/orta/zor adetleri) göre
    havuzdan (native + Drive) şubenin sınıf düzeyine uygun sorular seçer.
    Varsayılan yayılım "zayif": şubenin denemelerdeki zayıf kazanımlarına
    etiketli sorular her zorlukta ÖNCE seçilir. İçerik ÜRETMEZ; var olan
    onaylı sorular arasından seçer. Eski istemci alanları (subjectName,
    topicName, counts, prioritizeWeak, skipUsed, includeUnknownGrade) da
    tarife çevrilerek kabul edilir."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    data = request.get_json(silent=True) or {}
    class_name = (data.get("className") or "").strip()
    if not class_name or not _teacher_can_use_class(class_name):
        return jsonify({"error": "Bu sınıf için öneri alma yetkiniz yok."}), 403
    raw = data.get("recipe")
    if not isinstance(raw, dict):
        topic = (data.get("topicName") or "").strip()
        raw = {
            "subjectName": data.get("subjectName"), "topics": [topic] if topic else [],
            "counts": data.get("counts") or {},
            "spread": "zayif" if data.get("prioritizeWeak", True) is not False else "esit",
            "skipUsed": data.get("skipUsed", True), "includeUnknownGrade": data.get("includeUnknownGrade"),
        }
    recipe, msg = _parse_recipe(raw)
    if msg:
        return jsonify({"error": msg}), 400
    run = _run_recipe(db, org_id, class_name, recipe)
    result = run["shared"]
    return jsonify({
        "selected": result["selected"],
        "weakKazanimlar": run["weak"],
        "missing": result["missing"],
        "poolSize": run["scopeSize"] - result["skippedUsed"],
        "note": run["note"],
        "recipe": recipe,
    })


@app.route("/api/teacher/assignment-recipes", methods=["GET", "POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="assignments.create")
def api_teacher_assignment_recipes():
    """Öğretmenin adla kaydettiği ödev tarifleri ("6. sınıf kesirler - haftalık")."""
    db = get_db()
    org_id = _effective_org_id(db)
    if org_id is None:
        return jsonify({"error": "Okul seçilmedi ya da bulunamadı."}), 400
    if request.method == "GET":
        rows = db.execute(
            "SELECT id, name, recipe_json, created_at FROM assignment_recipes "
            "WHERE organization_id=? AND teacher_id=? ORDER BY name COLLATE NOCASE",
            (org_id, session["user_id"]),
        ).fetchall()
        return jsonify([{"id": r["id"], "name": r["name"], "recipe": json.loads(r["recipe_json"]),
                         "createdAt": r["created_at"]} for r in rows])
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()[:80]
    if not name:
        return jsonify({"error": "Tarife bir ad verin."}), 400
    recipe, msg = _parse_recipe(data.get("recipe"))
    if msg:
        return jsonify({"error": msg}), 400
    recipe_json = json.dumps(recipe, ensure_ascii=False)
    existing = db.execute(
        "SELECT id FROM assignment_recipes WHERE organization_id=? AND teacher_id=? AND name=?",
        (org_id, session["user_id"], name),
    ).fetchone()
    if existing:  # aynı ad: üzerine yaz
        db.execute("UPDATE assignment_recipes SET recipe_json=? WHERE id=?", (recipe_json, existing["id"]))
        rid = existing["id"]
    else:
        rid = db.execute(
            "INSERT INTO assignment_recipes (organization_id, teacher_id, name, recipe_json, created_at) VALUES (?,?,?,?,?)",
            (org_id, session["user_id"], name, recipe_json, datetime.now().isoformat()),
        ).lastrowid
    db.commit()
    return jsonify({"ok": True, "id": rid})


@app.route("/api/teacher/assignment-recipes/<int:recipe_id>", methods=["DELETE"])
@login_required(role=("teacher", "admin", "super_admin"), permission="assignments.create")
def api_teacher_delete_assignment_recipe(recipe_id):
    db = get_db()
    org_id = _effective_org_id(db)
    cur = db.execute(
        "DELETE FROM assignment_recipes WHERE id=? AND organization_id=? AND teacher_id=?",
        (recipe_id, org_id, session["user_id"]),
    )
    db.commit()
    if not cur.rowcount:
        return jsonify({"error": "Tarif bulunamadı."}), 404
    return jsonify({"ok": True})


def _class_weak_kazanimlar(db, org_id, class_name, subject_name, limit=6):
    """Şubenin son denemelerinde doğru oranı %70'in altında kalan kazanımlar
    (kokpit.kazanim_kirilimi). Veri yoksa ya da hesap hata verirse boş liste -
    AI seçimi zorluğa göre devam eder. Dönüş: [{kod, ad, dogruYuzde}]."""
    try:
        import kokpit as _kp
        import kokpit_hesap as _kh
        grade = _class_grade(class_name)
        if not grade:
            return []
        key = subject_name.strip().lower()
        ders = None
        srow = db.execute("SELECT code FROM subjects WHERE lower(name) = ? ORDER BY id LIMIT 1", (key,)).fetchone()
        if srow and srow["code"] in _kh.DERS_AD:
            ders = srow["code"]
        if not ders:
            by_name = {v.lower(): k for k, v in _kh.DERS_AD.items()}
            by_name.update({"sosyal bilgiler": "inkilap", "fen": "fen", "t.c. inkılap tarihi ve atatürkçülük": "inkilap"})
            ders = by_name.get(key)
        if not ders:
            return []
        veri = _kp._okul_verisi(db, org_id, seviye=grade)
        if veri.get("seviye") != grade:
            return []
        denemeler = sorted(veri["denemeler"], key=lambda d: (d["tarih"] or "", d["exam_id"]))[-6:]
        rows = _kp.kazanim_kirilimi(db, org_id, grade, ders, [d["exam_id"] for d in denemeler], sube=class_name)
        out = []
        for r in rows:
            if r["etiketsiz"] or r["cevap"] < 5 or r["dogruYuzde"] >= 70:
                continue
            kod, _, ad = r["kazanim"].partition(" - ")
            out.append({"kod": kod.strip(), "ad": ad.strip() or kod.strip(), "dogruYuzde": r["dogruYuzde"]})
        return out[:limit]
    except Exception as exc:  # zayıf kazanım hesabı ödev hazırlamayı durdurmamalı
        app.logger.warning("Zayıf kazanım hesaplanamadı (%s / %s): %s", class_name, subject_name, exc)
        return []


_AI_QUESTION_GENERATOR_SYSTEM_PROMPT = """Sen MEB ortaokul (5-8. sınıf) ve LGS müfredatına hakim uzman bir soru yazarısın.
Kullanıcının verdiği ders, sınıf seviyesi, konu/kazanım, zorluk, soru kalıbı ve ek yönergelere göre özgün, pedagojik açıdan kusursuz, net ve hatasız çoktan seçmeli (A, B, C, D) sorular üretirsin.

Kurallar:
1. Sorular Türkçe dilbilgisi ve yazım kurallarına, MEB kazanımlarına ve seçilen sınıf seviyesine tam uygun olmalı.
2. Her soruda 4 seçenek (A, B, C, D) olmalı; yalnızca 1 tanesi kesin doğru olmalı, çeldiriciler mantıklı ve öğretici olmalı.
3. "soru_koku" alanında soru metnini (varsa öncül/paragraf/veri ve soru cümlesini) açık ve okunaklı biçimde yaz. Başında "1." gibi soru numarası YAZMA.
4. "secenekler" alanında A, B, C, D şıklarını başında "A)" olmadan sadece şık metni olarak ver.
5. "cozum" alanında doğru cevabın neden doğru olduğunu adım adım ve anlaşılır biçimde açıkla.
6. İstenen soru adedi ({count}) kadar soru üret.
7. Yanıtı SADECE aşağıdaki JSON şemasında ver, başka hiçbir açıklama veya markdown ekleme:

{{
  "questions": [
    {{
      "soru_koku": "Soru metni (öncüller ve soru kökü)...",
      "secenekler": {{
        "A": "A şıkkı metni",
        "B": "B şıkkı metni",
        "C": "C şıkkı metni",
        "D": "D şıkkı metni"
      }},
      "dogru_cevap": "A",
      "cozum": "Adım adım çözüm açıklaması...",
      "zorluk": "kolay" | "orta" | "zor",
      "soru_kalibi": "islem_sorusu" | "problem_sorusu" | "yorum_sorusu" | "yeni_nesil_soru",
      "etiketler": ["#etiket1", "#etiket2"]
    }}
  ]
}}
"""


def _render_question_card_png(question_number, stem_text, options_dict, out_path):
    """Metin tabanlı (AI üretimi veya manuel yazılmış) bir soruyu, Soru Havuzu,
    Ödevler ve Pratik Modu'ndaki görsel tabanlı soru kartlarıyla (%100 aynı
    imageUrl akışı) uyumlu olması için yüksek çözünürlüklü PNG kartına dönüştürür.
    (width_pt, height_pt) döndürür."""
    import html as _html

    doc = pdf_question_extractor.fitz.open()
    try:
        page_w, max_h = 480.0, 1400.0
        margin = 20.0
        page = doc.new_page(width=page_w, height=max_h)

        stem_html = _html.escape((stem_text or "").strip()).replace("\n", "<br>")
        opts_parts = []
        for opt_key in ("A", "B", "C", "D", "E"):
            val = (options_dict or {}).get(opt_key)
            if val is not None and str(val).strip():
                opt_html = _html.escape(str(val).strip()).replace("\n", "<br>")
                opts_parts.append(f'<div style="margin-top:6pt"><b>{opt_key})</b> {opt_html}</div>')

        num_prefix = f"<b>{int(question_number)}.</b> " if question_number else ""
        html_content = (
            f'<div style="font-family:sans-serif;font-size:11.5pt;line-height:1.45;color:#0f172a">'
            f'<div>{num_prefix}{stem_html}</div>'
            f'<div style="margin-top:8pt">{"".join(opts_parts)}</div>'
            f'</div>'
        )

        box = pdf_question_extractor.fitz.Rect(margin, margin, page_w - margin, max_h - margin)
        spare, _scale = page.insert_htmlbox(box, html_content)
        used_h = (max_h - margin) - max(0.0, spare) + margin
        final_h = max(110.0, min(max_h, used_h))

        clip = pdf_question_extractor.fitz.Rect(0, 0, page_w, final_h)
        pix = page.get_pixmap(clip=clip, dpi=200)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        pix.save(out_path)
        return page_w, final_h
    finally:
        doc.close()


def _generate_questions_with_ai(subject_name, grade_level, topic_name, kazanim_text,
                                difficulty, question_pattern, count, custom_prompt):
    if not GEMINI_SDK_AVAILABLE:
        raise AIClassificationError("AI soru üretimi için gerekli kütüphane (google-genai) sunucuda kurulu değil.")
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise AIClassificationError("AI soru üretimi yapılandırılmamış (GEMINI_API_KEY ayarlanmamış).")

    system_prompt = _AI_QUESTION_GENERATOR_SYSTEM_PROMPT.format(count=count)
    user_lines = [
        f"Ders: {subject_name}",
        f"Sınıf Seviyesi: {grade_level or '8'}. Sınıf",
        f"İstenen Soru Adedi: {count}",
        f"Zorluk Seviyesi: {difficulty or 'orta'}",
        f"Soru Kalıbı / Tarzı: {question_pattern or 'yeni_nesil_soru'}",
    ]
    if topic_name:
        user_lines.append(f"Konu / Ünite: {topic_name}")
    if kazanim_text:
        user_lines.append(f"MEB Kazanımı: {kazanim_text}")
    if custom_prompt:
        user_lines.append(f"Öğretmen Özel Yönergesi: {custom_prompt}")

    client = gemini_sdk.Client(api_key=api_key)
    try:
        response = client.models.generate_content(
            model="gemini-3.6-flash",
            contents=["\n".join(user_lines)],
            config=gemini_types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                max_output_tokens=8192,
            ),
        )
    except gemini_errors.ClientError as exc:
        if exc.code in (401, 403):
            raise AIClassificationError("AI soru üretimi yapılandırılmamış (GEMINI_API_KEY eksik veya geçersiz).")
        if exc.code == 429:
            raise AIClassificationError("AI servisi şu an yoğun (rate limit). Birazdan tekrar deneyin.")
        raise AIClassificationError(f"AI servisi hata döndü: {exc.message or exc}")
    except gemini_errors.ServerError as exc:
        raise AIClassificationError(f"AI servisi hata döndü: {exc.message or exc}")
    except gemini_errors.APIError as exc:
        raise AIClassificationError(f"AI servisi hata döndü: {exc.message or exc}")
    except Exception as exc:
        raise AIClassificationError(f"AI servisine bağlanılamadı: {exc}")

    text_content = (response.text or "").strip()
    try:
        payload = json.loads(text_content)
    except ValueError:
        raise AIClassificationError("AI yanıtı ayrıştırılamadı (beklenmeyen JSON formatı).")

    raw_list = payload.get("questions") if isinstance(payload, dict) else (payload if isinstance(payload, list) else None)
    if not isinstance(raw_list, list) or not raw_list:
        raise AIClassificationError("AI geçerli bir soru listesi döndürmedi.")

    cleaned = []
    for item in raw_list[:count]:
        if not isinstance(item, dict):
            continue
        stem = str(item.get("soru_koku") or "").strip()
        opts = item.get("secenekler") if isinstance(item.get("secenekler"), dict) else {}
        norm_opts = {k: str(opts.get(k) or "").strip() for k in ("A", "B", "C", "D") if str(opts.get(k) or "").strip()}
        if not stem or len(norm_opts) < 2:
            continue
        ans = str(item.get("dogru_cevap") or "A").strip().upper()[:1]
        if ans not in norm_opts:
            ans = next(iter(norm_opts.keys()), "A")
        diff = str(item.get("zorluk") or difficulty or "orta").strip().lower()
        if diff not in QUESTION_DIFFICULTIES:
            diff = difficulty if difficulty in QUESTION_DIFFICULTIES else "orta"
        pat = str(item.get("soru_kalibi") or question_pattern or "yeni_nesil_soru").strip().lower()
        if pat not in QUESTION_PATTERNS:
            pat = question_pattern if question_pattern in QUESTION_PATTERNS else "yeni_nesil_soru"
        raw_tags = item.get("etiketler") if isinstance(item.get("etiketler"), list) else []
        tags = [str(t).strip() for t in raw_tags if str(t).strip()]
        cleaned.append({
            "stem": stem,
            "options": norm_opts,
            "correctAnswer": ans,
            "explanation": str(item.get("cozum") or "").strip(),
            "difficulty": diff,
            "questionPattern": pat,
            "tags": tags,
        })
    if not cleaned:
        raise AIClassificationError("AI tarafından üretilen sorular eksik veya geçersiz formatta.")
    return cleaned


@app.route("/api/admin/question-bank/ai-generate", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="ai.generate_question")
def api_ai_generate_question():
    """Soru Havuzu için AI (Gemini) ile hızlı soru üretimi ve/veya düzenlenmiş
    soruları soru bankasına kaydetme ucu.
    action='preview' (varsayılan): Gemini ile soruları üretip önizleme/düzenleme
    için JSON döner (veritabanına henüz kaydetmez).
    action='save': Önizlemede onaylanan/düzenlenen (veya doğrudan yazılan) soruları
    PNG soru kartı + tam metin + kazanım/konu etiketleriyle yeni bir set (batch)
    olarak question_bank tablosuna kaydeder."""
    db = get_db()
    org_id = _current_org_id(db)
    user_id = session["user_id"]
    data = request.get_json(silent=True) or {}
    action = (data.get("action") or "preview").strip().lower()

    subject_code = (data.get("subjectCode") or "").strip()
    subject_id = data.get("subjectId")
    if subject_code:
        subject_row = db.execute("SELECT id, name, code FROM subjects WHERE code=?", (subject_code,)).fetchone()
    elif subject_id:
        subject_row = db.execute("SELECT id, name, code FROM subjects WHERE id=?", (subject_id,)).fetchone()
    else:
        subject_row = None
    if not subject_row:
        return jsonify({"error": "Geçerli bir ders seçin."}), 400

    subject_id = subject_row["id"]
    subject_name = subject_row["name"]

    grade_level_id = data.get("gradeLevelId")
    grade_level = (str(data.get("gradeLevel") or "").strip()) or None
    if grade_level_id:
        gl_row = db.execute("SELECT id, name FROM grade_levels WHERE id=?", (grade_level_id,)).fetchone()
        if gl_row:
            grade_level_id = gl_row["id"]
            grade_level = gl_row["name"]
        else:
            grade_level_id = None
    elif grade_level:
        gl_row = db.execute("SELECT id, name FROM grade_levels WHERE name=?", (grade_level,)).fetchone()
        if gl_row:
            grade_level_id = gl_row["id"]

    curriculum_node_id = data.get("curriculumNodeId")
    kazanim_node = None
    konu_name_from_curr = None
    if curriculum_node_id:
        kazanim_node = db.execute(
            "SELECT id, code, name, parent_id, level FROM curriculum_nodes WHERE id=? AND subject_id=?",
            (curriculum_node_id, subject_id),
        ).fetchone()
        if kazanim_node and kazanim_node["parent_id"]:
            parent_row = db.execute("SELECT name FROM curriculum_nodes WHERE id=?", (kazanim_node["parent_id"],)).fetchone()
            if parent_row:
                konu_name_from_curr = parent_row["name"]

    topic_name = (data.get("topicName") or konu_name_from_curr or "").strip() or None
    kazanim_text = (
        f"{kazanim_node['code']} - {kazanim_node['name']}" if kazanim_node else (data.get("kazanimText") or "").strip()
    ) or None
    difficulty = (data.get("difficulty") or "orta").strip().lower()
    if difficulty not in QUESTION_DIFFICULTIES:
        difficulty = "orta"
    question_pattern = (data.get("questionPattern") or "yeni_nesil_soru").strip().lower()
    if question_pattern not in QUESTION_PATTERNS:
        question_pattern = "yeni_nesil_soru"

    if action == "preview":
        try:
            count = max(1, min(10, int(data.get("count") or 3)))
        except (TypeError, ValueError):
            count = 3
        custom_prompt = (data.get("customPrompt") or "").strip()[:1000]
        try:
            generated = _generate_questions_with_ai(
                subject_name=subject_name,
                grade_level=grade_level,
                topic_name=topic_name,
                kazanim_text=kazanim_text,
                difficulty=difficulty,
                question_pattern=question_pattern,
                count=count,
                custom_prompt=custom_prompt,
            )
        except AIClassificationError as exc:
            return jsonify({"error": str(exc)}), 503
        return jsonify({"ok": True, "questions": generated})

    if action == "save":
        questions_in = data.get("questions")
        if not isinstance(questions_in, list) or not questions_in:
            return jsonify({"error": "Kaydedilecek en az bir soru gerekli."}), 400

        now = datetime.now().isoformat()
        topic_id = None
        if topic_name:
            existing_topic = db.execute(
                "SELECT id FROM topics WHERE subject_id=? AND LOWER(name)=LOWER(?)",
                (subject_id, topic_name),
            ).fetchone()
            if existing_topic:
                topic_id = existing_topic["id"]
            else:
                cur_t = db.execute(
                    "INSERT INTO topics (subject_id, name, created_at) VALUES (?,?,?)",
                    (subject_id, topic_name, now),
                )
                topic_id = cur_t.lastrowid

        batch_title = (data.get("batchTitle") or "").strip()
        if not batch_title:
            label_part = topic_name or (kazanim_node["code"] if kazanim_node else subject_name)
            batch_title = f"🤖 AI Soru Seti — {subject_name} ({label_part})"

        os.makedirs(QUESTION_IMAGES_DIR, exist_ok=True)
        cur_b = db.execute(
            "INSERT INTO question_import_batches (organization_id, uploaded_by, source_filename, page_count, "
            "pages_processed, status, booklet_code, subject_id, grade_level, grade_level_id, created_at) "
            "VALUES (?,?,?,?,?,'ready_for_review','A',?,?,?,?)",
            (org_id, user_id, batch_title[:180], len(questions_in), len(questions_in),
             subject_id, grade_level, grade_level_id, now),
        )
        batch_id = cur_b.lastrowid

        diff_level_map = {"kolay": 2, "orta": 3, "zor": 4}
        saved_ids = []
        for idx, q_in in enumerate(questions_in, start=1):
            if not isinstance(q_in, dict):
                continue
            stem = str(q_in.get("stem") or "").strip()
            opts = q_in.get("options") if isinstance(q_in.get("options"), dict) else {}
            norm_opts = {k: str(opts.get(k) or "").strip() for k in ("A", "B", "C", "D") if str(opts.get(k) or "").strip()}
            if not stem or len(norm_opts) < 2:
                continue
            ans = str(q_in.get("correctAnswer") or "A").strip().upper()[:1]
            if ans not in norm_opts:
                ans = next(iter(norm_opts.keys()), "A")
            expl = str(q_in.get("explanation") or "").strip() or None
            q_diff = str(q_in.get("difficulty") or difficulty).strip().lower()
            if q_diff not in QUESTION_DIFFICULTIES:
                q_diff = difficulty
            q_pat = str(q_in.get("questionPattern") or question_pattern).strip().lower()
            if q_pat not in QUESTION_PATTERNS:
                q_pat = question_pattern
            raw_tags = q_in.get("tags")
            if isinstance(raw_tags, list):
                tags_str = ",".join(str(t).strip() for t in raw_tags if str(t).strip()) or None
            else:
                tags_str = str(raw_tags or "").strip() or None

            full_text = stem + "\n" + "\n".join(f"{k}) {v}" for k, v in norm_opts.items())
            image_filename = f"{batch_id}_{idx}.png"
            image_out_path = os.path.join(QUESTION_IMAGES_DIR, image_filename)
            w_pt, h_pt = _render_question_card_png(idx, stem, norm_opts, image_out_path)

            cur_q = db.execute(
                "INSERT INTO question_bank (organization_id, batch_id, subject_id, grade_level, grade_level_id, "
                "topic_id, question_type, difficulty_level, difficulty, question_pattern, tags, "
                "image_path, question_number, source_page_number, crop_x, crop_y, crop_width, crop_height, "
                "question_text, correct_answer, correct_answer_source, explanation, status, source, "
                "created_by, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (org_id, batch_id, subject_id, grade_level, grade_level_id,
                 topic_id, "multiple_choice", diff_level_map.get(q_diff, 3), q_diff, q_pat, tags_str,
                 f"questions/{image_filename}", idx, idx, 0.0, 0.0, w_pt, h_pt,
                 full_text, ans, "manual", expl, "pending_review", "ai_generated",
                 user_id, now, now),
            )
            qid = cur_q.lastrowid
            saved_ids.append(qid)

            if kazanim_node and kazanim_node["level"] == "kazanim":
                db.execute(
                    "INSERT OR IGNORE INTO question_curriculum_tags (question_id, curriculum_node_id, weight, is_primary, created_at) "
                    "VALUES (?,?,1.0,1,?)",
                    (qid, kazanim_node["id"], now),
                )

        if not saved_ids:
            db.rollback()
            return jsonify({"error": "Geçerli soru verisi bulunamadı."}), 400

        db.commit()
        log_audit(db, "QUESTIONS_AI_GENERATED", resource_type="question_import_batch", resource_id=batch_id)
        return jsonify({"ok": True, "batchId": batch_id, "savedCount": len(saved_ids), "questionIds": saved_ids})

    return jsonify({"error": "Geçersiz işlem (action)."}), 400


# ============================================================
# API: Veli/Öğrenci - yalnızca kendi çocuğu/çocukları + genel istatistikler
# ============================================================

def _build_compass(subject_nets, topic_stats):
    """Başarı Pusulası: 4 kadranlı özet.
    subject_nets: {subjectKey: [net, net, ...]} kronolojik (eski->yeni) sıralı.
    topic_stats: en son denemenin konu/kazanım analizi (successRate artan sıralı) ya da None
    (optik dışı içe aktarmalarda konu analizi yoktur, bu durumda sadece 'developing' dolar)."""
    developing = []
    for key, nets in subject_nets.items():
        if len(nets) < 2:
            continue
        back = min(3, len(nets) - 1)
        delta = round(nets[-1] - nets[-1 - back], 2)
        if delta > 0:
            developing.append({"subjectKey": key, "delta": delta})
    developing.sort(key=lambda x: -x["delta"])

    strong, attention, priority = [], [], []
    if topic_stats:
        for t in topic_stats:
            item = {"subjectKey": t["subjectKey"], "kazanim": t["kazanim"], "successRate": t["successRate"]}
            if t["successRate"] >= 80:
                strong.append(item)
            elif t["successRate"] >= 50:
                attention.append(item)
            else:
                priority.append(item)
        strong.sort(key=lambda x: -x["successRate"])

    return {
        "strong": strong[:3],
        "developing": developing[:3],
        "attention": attention[:3],
        "priority": priority[:3],
    }


def _build_mastery_trend(db, student_id):
    """Faz 3: '🎯 Kazanım Gelişimi' - öğrencinin Kazanım Denemesi (OMR)
    sonuçlarını kazanım koduna göre gruplar, her grup için tarihe göre
    sıralı başarı yüzdesi dizisi döner (spesifikasyon bölüm 4: 'Matematik/
    Kesirler: 09-01 %55 → 09-08 %68 → 09-15 %78'). Bir test = bir kazanım
    (V1 sınırı, bkz. omr_exam_definitions) olduğu için test bazında tek bir
    başarı yüzdesi yeterli - per-soru build_question_stats'a gerek yok."""
    rows = db.execute(
        "SELECT r.data_json, e.date, e.name AS exam_name, oed.kazanim_kodu, oed.kazanim_adi, "
        "s.name AS subject_name "
        "FROM results r "
        "JOIN exams e ON e.id = r.exam_id "
        "JOIN omr_exam_definitions oed ON oed.exam_id = e.id "
        "LEFT JOIN subjects s ON s.id = oed.subject_id "
        "WHERE r.student_id = ? AND r.source = 'omr_scan' AND oed.kazanim_kodu IS NOT NULL "
        "ORDER BY e.date ASC",
        (student_id,),
    ).fetchall()
    groups = {}
    for r in rows:
        subjects = json.loads(r["data_json"]).get("subjects", {})
        correct = sum((s or {}).get("correct", 0) for s in subjects.values())
        wrong = sum((s or {}).get("wrong", 0) for s in subjects.values())
        blank = sum((s or {}).get("blank", 0) for s in subjects.values())
        total = correct + wrong + blank
        if not total:
            continue
        key = r["kazanim_kodu"]
        group = groups.setdefault(key, {
            "kazanimKodu": key, "kazanimAdi": r["kazanim_adi"] or key,
            "subjectName": r["subject_name"] or "-", "points": [],
        })
        group["points"].append({
            "examName": r["exam_name"], "date": r["date"],
            "successRate": round(correct / total * 100),
        })
    return list(groups.values())


def _rate_from_subjects(subjects):
    """results.data_json.subjects -> (dogru, yanlis, bos, cevaplar). Kazanim
    Denemesi tek derslik oldugu icin cevaplar ilk 'answers' dizisinden alinir."""
    correct = sum((s or {}).get("correct", 0) for s in subjects.values())
    wrong = sum((s or {}).get("wrong", 0) for s in subjects.values())
    blank = sum((s or {}).get("blank", 0) for s in subjects.values())
    answers = next(((s or {}).get("answers") for s in subjects.values() if (s or {}).get("answers")), None)
    return correct, wrong, blank, answers


# Sinif ortalamasi en az bu kadar ogrenci o denemeye girdiyse gosterilir -
# daha azinda ortalamadan tek bir arkadasin sonucu geri hesaplanabilir.
_MASTERY_CLASS_AVG_MIN = 3


def _build_student_mastery(db, student_id):
    """Ogrenci paneli '🎯 Kazanim Denemeleri' ekrani: ogrencinin her Kazanim
    Denemesi (OMR) sonucu - ders/konu/kazanim/D-Y-B/soru soru cevaplar + ayni
    denemenin SINIF ortalamasi (sadece ortalama, bireysel sonuc yok). Ders ->
    Konu -> Kazanim hiyerarsisi on yuzde kurulur (bir test = bir kazanim)."""
    student = db.execute("SELECT class_name, organization_id FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        return None
    rows = db.execute(
        "SELECT r.exam_id, r.data_json, e.date, e.name AS exam_name, oed.topic, oed.grade_level, "
        "oed.kazanim_kodu, oed.kazanim_adi, oed.question_count, s.name AS subject_name "
        "FROM results r "
        "JOIN exams e ON e.id = r.exam_id "
        "JOIN omr_exam_definitions oed ON oed.exam_id = e.id "
        "LEFT JOIN subjects s ON s.id = oed.subject_id "
        "WHERE r.student_id = ? AND e.exam_type = 'optik_kamera' "
        "ORDER BY e.date DESC, r.exam_id DESC",
        (student_id,),
    ).fetchall()

    class_avg = {}
    exam_ids = sorted({r["exam_id"] for r in rows})
    if exam_ids and student["class_name"]:
        placeholders = ",".join("?" * len(exam_ids))
        rates = {}
        for cr in db.execute(
            f"SELECT r.exam_id, r.data_json FROM results r JOIN students s ON s.id = r.student_id "
            f"WHERE r.exam_id IN ({placeholders}) AND s.organization_id = ? AND s.class_name = ?",
            (*exam_ids, student["organization_id"], student["class_name"]),
        ).fetchall():
            c, w, b, _ = _rate_from_subjects(json.loads(cr["data_json"]).get("subjects", {}))
            if c + w + b:
                rates.setdefault(cr["exam_id"], []).append(c / (c + w + b) * 100)
        for eid, vals in rates.items():
            if len(vals) >= _MASTERY_CLASS_AVG_MIN:
                class_avg[eid] = {"rate": round(sum(vals) / len(vals)), "count": len(vals)}

    exams = []
    for r in rows:
        correct, wrong, blank, answers = _rate_from_subjects(json.loads(r["data_json"]).get("subjects", {}))
        total = correct + wrong + blank
        if not total:
            continue
        avg = class_avg.get(r["exam_id"])
        exams.append({
            "examId": r["exam_id"], "examName": r["exam_name"], "date": r["date"],
            "subjectName": r["subject_name"] or "Diğer",
            "gradeLevel": r["grade_level"],
            "topic": r["topic"] or "Konu belirtilmemiş",
            "kazanimKodu": r["kazanim_kodu"] or f"exam-{r['exam_id']}",
            "kazanimAdi": r["kazanim_adi"] or r["topic"] or r["exam_name"],
            "correct": correct, "wrong": wrong, "blank": blank,
            "successRate": round(correct / total * 100),
            "answers": answers,
            "classAvgRate": avg["rate"] if avg else None,
            "classAvgCount": avg["count"] if avg else None,
        })
    return {"className": student["class_name"], "exams": exams}


def _build_error_memory(result_rows):
    """Hata Hafızası (Bölüm 10): öğrencinin en son denemesindeki yanlışlarını,
    o konudaki KENDİ geçmiş başarı oranına göre sınıflandırır - uydurma bir
    "hata türü" etiketi değil, gerçek geçmiş performanstan türetilen bir sınıflandırma:
      - Dikkat Hatası : yanlış yaptı ama o konuda geçmişte genelde başarılıydı (>=%70)
      - Konu Eksikliği: yanlış yaptı ve o konuda geçmişte de zayıftı (<%50)
      - İşlem Hatası  : ikisi arasında (%50-%69), ya da o konuda hiç geçmiş veri yoksa
    Yalnızca cevap anahtarlı (optik) denemeler için hesaplanabilir; hiç yoksa None döner."""
    exam_entries = []
    for row in result_rows:
        exam_data = json.loads(row["exam_json"]) if row["exam_json"] else {}
        topic_map = exam_data.get("topicMap")
        if not topic_map:
            continue
        subjects = json.loads(row["data_json"]).get("subjects", {})
        exam_entries.append((topic_map, subjects))

    if not exam_entries:
        return None

    latest_topic_map, latest_subjects = exam_entries[-1]
    history_entries = exam_entries[:-1] or exam_entries

    kazanim_history = {}
    for topic_map, subjects in history_entries:
        for subject_key, entries in topic_map.items():
            answers = (subjects.get(subject_key) or {}).get("answers")
            if not answers:
                continue
            for idx, entry in enumerate(entries or []):
                if idx >= len(answers) or answers[idx] is None:
                    continue
                kazanim = entry.get("kazanim") or "(Kazanım belirtilmemiş)"
                stat = kazanim_history.setdefault((subject_key, kazanim), [0, 0])
                stat[1] += 1
                if answers[idx] == "D":
                    stat[0] += 1

    dikkat, islem, konu = [], [], []
    for subject_key, entries in latest_topic_map.items():
        answers = (latest_subjects.get(subject_key) or {}).get("answers")
        if not answers:
            continue
        for idx, entry in enumerate(entries or []):
            if idx >= len(answers) or answers[idx] != "Y":
                continue
            kazanim = entry.get("kazanim") or "(Kazanım belirtilmemiş)"
            hist = kazanim_history.get((subject_key, kazanim))
            rate = round(hist[0] / hist[1] * 100, 1) if hist and hist[1] else None
            item = {"subjectKey": subject_key, "kazanim": kazanim, "historicalRate": rate}
            if rate is None or 50 <= rate < 70:
                islem.append(item)
            elif rate >= 70:
                dikkat.append(item)
            else:
                konu.append(item)

    if not (dikkat or islem or konu):
        return None

    counts = {"Dikkat Hataları": len(dikkat), "İşlem Hataları": len(islem), "Konu Eksikliği": len(konu)}
    top_type = max(counts, key=counts.get)
    ai_comment = None
    if counts[top_type] > 0:
        ai_comment = {
            "Konu Eksikliği": "Öğrencinin temel problemi konu eksikliği gibi görünüyor - bu konuların yeniden anlatılması faydalı olabilir.",
            "Dikkat Hataları": "Öğrencinin temel problemi konu eksikliğinden çok dikkat hataları gibi görünüyor - bildiği konularda dikkatsiz cevaplıyor olabilir.",
            "İşlem Hataları": "Öğrencinin temel problemi işlem/uygulama hataları gibi görünüyor - konuyu biliyor ama uygulamada hata yapıyor.",
        }[top_type]

    return {
        "counts": counts,
        "dikkatHatalari": dikkat[:10], "islemHatalari": islem[:10], "konuEksikligi": konu[:10],
        "aiComment": ai_comment,
    }


def _match_kazanim_to_topic(db, subject_id, kazanim_text):
    """admin-panel-soru-havuzu-2 bölüm 10.10: eski deneme sisteminin serbest-
    metin 'kazanım'ı (bkz. _build_error_memory) ile yeni soru havuzunun
    topics.name'i arasında BAĞIMSIZ, birbirinden habersiz iki taksonomi var
    - aralarında id eşlemesi yok. Bu, gerçek bir metin-benzerliği köprüsü
    (difflib) - kusursuz değil (isimler örtüşmezse eşleşme bulunamaz), bu
    yüzden çağıran taraf None dönerse konuyu gevşetip derse düşmeli (bkz.
    _find_similar_question zaten topic_id=None'ı destekliyor)."""
    topics = db.execute("SELECT id, name FROM topics WHERE subject_id=?", (subject_id,)).fetchall()
    if not topics or not kazanim_text:
        return None
    names = [t["name"] for t in topics]
    matches = difflib.get_close_matches(kazanim_text, names, n=1, cutoff=0.45)
    if not matches:
        return None
    return next(t["id"] for t in topics if t["name"] == matches[0])


def _generate_study_plan(db, student, exam_id, max_questions=8):
    """admin-panel-soru-havuzu-2 bölüm 10.10: en son (ya da belirtilen)
    denemenin hata hafızasından ('Konu Eksikliği' + 'İşlem Hataları' -
    'Dikkat Hataları' KASITLI OLARAK dışarıda: öğrenci konuyu zaten
    biliyor, pratik değil dikkat gerektiriyor) zayıf kazanımları alır, her
    birini bir konuya eşler (bulamazsa derse geri düşer) ve bölüm 10.8'in
    aynı algoritmasıyla 'kolay' zorlukta birer telafi sorusu seçer.
    student: sqlite3.Row (id, organization_id, class_name gerekli)."""
    student_id = student["id"]
    result_rows = db.execute(
        "SELECT r.*, e.name as exam_name, e.date as exam_date, e.exam_type, e.data_json as exam_json "
        "FROM results r JOIN exams e ON e.id = r.exam_id WHERE r.student_id = ? ORDER BY e.date ASC",
        (student_id,),
    ).fetchall()
    if not result_rows:
        return None, "Henüz bir deneme sonucunuz yok."

    error_memory = _build_error_memory(result_rows)
    if not error_memory:
        return None, "Bu deneme için kazanım bazlı analiz mevcut değil (cevap anahtarlı/optik deneme gerekli)."

    weak_items = error_memory["konuEksikligi"] + error_memory["islemHatalari"]
    if not weak_items:
        return None, "Şu an belirgin bir zayıf konu tespit edilmedi - harika gidiyorsunuz! 🎉"

    subject_by_code = {r["code"]: r["id"] for r in db.execute("SELECT id, code FROM subjects").fetchall()}
    grade_level = (student["class_name"] or "").split("/")[0].strip()

    plan_rows = []  # (question_id, skill_id, matched_kazanim)
    seen_qids = set()
    for item in weak_items[:max_questions]:
        subject_id = subject_by_code.get(item["subjectKey"])
        if not subject_id:
            continue
        topic_id = _match_kazanim_to_topic(db, subject_id, item["kazanim"])
        qid = _find_similar_question(
            db, student["organization_id"], subject_id, grade_level, topic_id, None,
            "kolay", exclude_ids=seen_qids,
        )
        if qid:
            skill_row = db.execute(
                "SELECT skill_id FROM question_skills WHERE question_id=? ORDER BY weight DESC LIMIT 1", (qid,)
            ).fetchone()
            plan_rows.append((qid, skill_row["skill_id"] if skill_row else None, item["kazanim"]))
            seen_qids.add(qid)

    if not plan_rows:
        return None, "Zayıf konularınız için soru havuzunda uygun soru bulunamadı."

    now = datetime.now().isoformat()
    target_exam_id = exam_id or result_rows[-1]["exam_id"]
    cur = db.execute(
        "INSERT INTO personal_study_plans (student_id, exam_id, created_at, status, generated_from) "
        "VALUES (?,?,?,?,?)",
        (student_id, target_exam_id, now, "active", "EXAM_ANALYSIS"),
    )
    plan_id = cur.lastrowid
    for i, (qid, skill_id, kazanim) in enumerate(plan_rows):
        db.execute(
            "INSERT INTO personal_study_plan_questions (plan_id, question_id, skill_id, matched_kazanim, order_index) "
            "VALUES (?,?,?,?,?)",
            (plan_id, qid, skill_id, kazanim, i),
        )
    db.commit()
    return plan_id, None


def _grade_of(class_name):
    """'8/A', '8-A', '8A' -> 8 (kademe). Tanınmazsa None."""
    m = re.match(r"\s*(\d{1,2})", class_name or "")
    return int(m.group(1)) if m else None


def _exam_ranks(db, exam_id, student, my_total):
    """Bir Genel Denemede öğrencinin SINIF ve OKUL-KADEME sıralaması.
    Okul sıralaması aynı okul (organization) + aynı kademe (8/A, 8/B... hepsi
    "8") içinde hesaplanır - 5. ile 8. sınıfı aynı sıraya koymak anlamsız.
    Sadece sıra ve kişi sayısı döner, başka öğrencinin hiçbir bilgisi dönmez."""
    rows = db.execute(
        "SELECT s.class_name, r.data_json FROM results r JOIN students s ON s.id = r.student_id "
        "WHERE r.exam_id = ? AND s.organization_id = ?",
        (exam_id, student["organization_id"]),
    ).fetchall()
    my_grade = _grade_of(student["class_name"])
    class_totals, grade_totals = [], []
    for row in rows:
        total = calc_total_net(json.loads(row["data_json"] or "{}").get("subjects", {}))
        if row["class_name"] == student["class_name"]:
            class_totals.append(total)
        if my_grade is not None and _grade_of(row["class_name"]) == my_grade:
            grade_totals.append(total)
    out = {"class": None, "school": None}
    if class_totals:
        out["class"] = {"rank": sum(1 for t in class_totals if t > my_total) + 1, "size": len(class_totals)}
    if grade_totals:
        out["school"] = {"rank": sum(1 for t in grade_totals if t > my_total) + 1,
                         "size": len(grade_totals), "grade": my_grade}
    return out


def _build_student_report(db, student_id, exam_id=None, with_ranks=True):
    """Tek bir öğrencinin deneme geçmişi + konu analizi + güçlü/zayıf ders özeti.
    /api/parent/child/<id> ve /api/student/overview tarafından ortak kullanılır.
    exam_id verilirse konu analizi EN SON deneme yerine o denemeye göre
    hesaplanır (admin panelinin öğrenci profilinde geçmiş bir deneme
    seçilebilmesi için, bkz. api_teacher_student_detail) - verilmezse (veli/
    öğrenci panelindeki gibi) davranış değişmez."""
    student = db.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        return None

    result_rows = db.execute(
        "SELECT r.*, e.name as exam_name, e.date as exam_date, e.exam_type, e.data_json as exam_json "
        "FROM results r JOIN exams e ON e.id = r.exam_id WHERE r.student_id = ? ORDER BY e.date ASC",
        (student_id,)
    ).fetchall()

    # Kazanım Denemesi (OMR) -> ders adı: öğrenci/veli/öğretmen ekranlarında
    # Kazanım Denemeleri ders bazında filtrelenebilsin diye (bir test = bir
    # ders, bkz. omr_exam_definitions.subject_id). Genel Denemede None kalır.
    mastery_exam_ids = sorted({r["exam_id"] for r in result_rows if _is_mastery_exam_type(r["exam_type"])})
    mastery_subject_names = {}
    if mastery_exam_ids:
        placeholders = ",".join("?" * len(mastery_exam_ids))
        for row in db.execute(
            f"SELECT oed.exam_id, s.name AS subject_name FROM omr_exam_definitions oed "
            f"LEFT JOIN subjects s ON s.id = oed.subject_id WHERE oed.exam_id IN ({placeholders})",
            tuple(mastery_exam_ids),
        ).fetchall():
            mastery_subject_names[row["exam_id"]] = row["subject_name"]

    results = []
    subject_nets = {}
    for r in result_rows:
        data = json.loads(r["data_json"])
        subjects = data.get("subjects", {})
        results.append({
            "examId": r["exam_id"], "examName": r["exam_name"], "examDate": r["exam_date"],
            "examType": r["exam_type"], "subjects": subjects,
            "totalNet": calc_total_net(subjects),
            "subjectName": mastery_subject_names.get(r["exam_id"]),
        })
        # subject_nets SADECE Genel Deneme'den beslenir - Kazanım Denemesi
        # (Optik Okuma) genelde tek derslik oluyor, genel ders ortalamasına/
        # "en güçlü-zayıf ders"e karışırsa yanıltıcı olur (bkz. _is_mastery_exam_type).
        if not _is_mastery_exam_type(r["exam_type"]):
            for key, s in subjects.items():
                subject_nets.setdefault(key, []).append((s or {}).get("net") or 0)

    # general_results: sadece Genel Deneme (Kazanım Denemesi/OMR hariç) -
    # ortalama/trend/sıralama/skor hesaplarının HİÇBİRİ Kazanım Denemesi
    # netiyle karışmasın diye (bkz. Faz 1 planı). `results` (her ikisi de)
    # SADECE dönüş değerindeki ham liste için ayrıca korunur.
    general_results = [r for r in results if not _is_mastery_exam_type(r["examType"])]

    topic_stats = None
    topic_stats_exam_id = None
    # Konu/kazanım analizi yapılabilen denemeler (topicMap + cevap dizisi var)
    # - öğretmen ekranındaki deneme seçici için, en yeniden eskiye.
    topic_exams = []
    stats_by_exam = {}
    for r in reversed(result_rows):
        qs = build_question_stats(json.loads(r["exam_json"] or "{}"), [json.loads(r["data_json"] or "{}")])
        if not qs:
            continue
        stats_by_exam[r["exam_id"]] = qs
        topic_exams.append({
            "examId": r["exam_id"], "examName": r["exam_name"], "examDate": r["exam_date"],
            "mastery": _is_mastery_exam_type(r["exam_type"]),
            "subjectName": mastery_subject_names.get(r["exam_id"]),
        })
    if topic_exams:
        target = None
        if exam_id and exam_id in stats_by_exam:
            target = exam_id
        if target is None:
            # 2026-11-10: varsayilan EN SON Genel Deneme (kazanim verisi olan).
            # Eskiden en son Kazanim Denemesi seciliyordu - o tek ders/tek
            # kazanim oldugu icin "Konu & Kazanim Analizi" tek satira
            # dusuyordu (6/F). Genel Denemede kazanim verisi yoksa yine en son
            # Kazanim Denemesine duser.
            general = [t for t in topic_exams if not t["mastery"]]
            target = (general or topic_exams)[0]["examId"]
        topic_stats_exam_id = target
        topic_stats = build_topic_stats(stats_by_exam[target])
    elif result_rows:
        topic_stats_exam_id = result_rows[-1]["exam_id"]

    subject_avgs = {k: round(sum(v) / len(v), 2) for k, v in subject_nets.items() if v}
    strongest = max(subject_avgs, key=subject_avgs.get) if subject_avgs else None
    weakest = min(subject_avgs, key=subject_avgs.get) if subject_avgs else None

    # Sınıf içi karşılaştırma (en son deneme): ders bazlı sınıf ortalaması (radar
    # grafiği için) ve sınıf sıralaması (skor kartı için) - "Türkiye geneli
    # yüzdelik dilim" gibi elimizde olmayan bir veri uydurmak yerine, gerçekten
    # sahip olduğumuz sınıf içi karşılaştırmayı kullanıyoruz.
    class_subject_averages, class_rank = None, None
    if general_results:
        latest_exam_id = general_results[-1]["examId"]
        # s.class_name tek basina okul-guvenli degil (iki okul ayni "8/A"
        # adini paylasabilir) - organization_id filtresi olmadan iki okulun
        # sinif ortalamasi/sirasi birbirine karisir.
        classmates = db.execute(
            "SELECT r.data_json FROM results r JOIN students s ON s.id = r.student_id "
            "WHERE r.exam_id = ? AND s.class_name = ? AND s.organization_id = ?",
            (latest_exam_id, student["class_name"], student["organization_id"]),
        ).fetchall()
        subject_sums, subject_counts, class_totals = {}, {}, []
        for cr in classmates:
            csubjects = json.loads(cr["data_json"]).get("subjects", {})
            for key, s in csubjects.items():
                net = (s or {}).get("net") or 0
                subject_sums[key] = subject_sums.get(key, 0) + net
                subject_counts[key] = subject_counts.get(key, 0) + 1
            class_totals.append(calc_total_net(csubjects))
        if subject_sums:
            class_subject_averages = {k: round(subject_sums[k] / subject_counts[k], 2) for k in subject_sums}
        if class_totals:
            my_total = general_results[-1]["totalNet"]
            rank = sum(1 for t in class_totals if t > my_total) + 1
            class_rank = {"rank": rank, "classSize": len(class_totals)}

    # ---- Genel Başarı Skoru (Bölüm 9): 4 eksen, hepsi gerçek veriden türetilir.
    # "Motivasyon" ve "Düzenlilik" gibi doğrudan ölçmediğimiz kavramlar için
    # makul, açıklanabilir vekil (proxy) ölçümler kullanılır - uydurma sayı yok:
    #   Akademik   = en son denemede mümkün olan maksimum net'e göre başarı yüzdesi
    #                (max = o denemede cevaplanan tüm soru sayısı: doğru+yanlış+boş)
    #   Motivasyon = son 5 denemedeki değişimlerin kaçının pozitif olduğu (gelişim ivmesi)
    #   Hedef      = en son denemede sınıfın o anki en yüksek netine göre yakınlık
    #   Düzenlilik = öğrencinin ilk denemesinden bu yana sınıfta yapılan denemelerin
    #                kaçına katıldığı (katılım tutarlılığı)
    score_breakdown, badges = None, []
    if general_results:
        latest = general_results[-1]
        subjects = latest["subjects"] or {}
        max_possible = sum((s or {}).get("correct", 0) + (s or {}).get("wrong", 0) + (s or {}).get("blank", 0)
                            for s in subjects.values())
        academic = round(max(0, min(100, latest["totalNet"] / max_possible * 100))) if max_possible else None

        recent = general_results[-5:]
        changes = [recent[i]["totalNet"] - recent[i - 1]["totalNet"] for i in range(1, len(recent))]
        motivation = round(sum(1 for c in changes if c > 0) / len(changes) * 100) if changes else None

        hedef = None
        if class_rank and class_totals and max(class_totals) > 0:
            hedef = round(max(0, min(100, latest["totalNet"] / max(class_totals) * 100)))

        regularity = None
        first_date = general_results[0]["examDate"]
        row = db.execute(
            "SELECT COUNT(DISTINCT r.exam_id) as cnt FROM results r "
            "JOIN students s ON s.id = r.student_id JOIN exams e ON e.id = r.exam_id "
            "WHERE s.class_name = ? AND e.date >= ? AND e.exam_type != 'optik_kamera'",
            (student["class_name"], first_date),
        ).fetchone()
        class_exam_count = row["cnt"] if row else 0
        if class_exam_count:
            regularity = round(min(100, len(general_results) / class_exam_count * 100))

        axes = {"academic": academic, "motivation": motivation, "hedef": hedef, "regularity": regularity}
        available = [v for v in axes.values() if v is not None]
        overall = round(sum(available) / len(available)) if available else None

        growth_delta = None
        if academic is not None and len(general_results) >= 2:
            back = min(3, len(general_results) - 1)
            prev_result = general_results[-1 - back]
            prev_subjects = prev_result["subjects"] or {}
            prev_max = sum((s or {}).get("correct", 0) + (s or {}).get("wrong", 0) + (s or {}).get("blank", 0)
                           for s in prev_subjects.values())
            if prev_max:
                growth_delta = academic - round(max(0, min(100, prev_result["totalNet"] / prev_max * 100)))

        score_breakdown = {"overall": overall, "growthDelta": growth_delta, "axes": axes}

        # ---- Başarı Rozetleri (Bölüm 14): öğrenciyi kendi geçmişiyle kıyaslar,
        # başka öğrencilerle değil - hepsi yukarıdaki gerçek verilerden.
        nets = [r["totalNet"] for r in general_results]
        if len(nets) >= 2 and nets[-1] >= max(nets[:-1]):
            badges.append({"icon": "📈", "label": "Kişisel Rekor"})
        if len(nets) >= 3 and nets[-3] < nets[-2] < nets[-1]:
            badges.append({"icon": "🔥", "label": "3 Deneme Üst Üste Yükseliş"})
        for i in range(1, len(nets)):
            if nets[i] - nets[i - 1] >= 5:
                badges.append({"icon": "🏅", "label": "İlk Büyük Gelişim"})
                break
        if (axes.get("hedef") or 0) >= 90:
            badges.append({"icon": "🎯", "label": "Hedefe Yaklaşıyor"})
        if (axes.get("regularity") or 0) >= 90:
            badges.append({"icon": "🧠", "label": "Düzenli Çalışan"})

    # Subject details across all exams (Genel Deneme - subject_nets zaten
    # sadece Genel Deneme'den besleniyor, burası da tutarlı olsun diye
    # general_results kullanır)
    subject_details = {}
    for key, nets in subject_nets.items():
        if not nets:
            continue
        c_tot = sum((r["subjects"].get(key) or {}).get("correct", 0) for r in general_results)
        w_tot = sum((r["subjects"].get(key) or {}).get("wrong", 0) for r in general_results)
        b_tot = sum((r["subjects"].get(key) or {}).get("blank", 0) for r in general_results)
        n_tot = sum((r["subjects"].get(key) or {}).get("net", 0) for r in general_results)
        count = len(general_results)
        q_tot = c_tot + w_tot + b_tot
        rate = round((c_tot / q_tot * 100), 1) if q_tot > 0 else 0
        subject_details[key] = {
            "avgNet": round(n_tot / count, 2) if count else 0,
            "latestNet": (general_results[-1]["subjects"].get(key) or {}).get("net", 0) if general_results else 0,
            "totalCorrect": c_tot,
            "totalWrong": w_tot,
            "totalBlank": b_tot,
            "accuracyRate": rate,
        }

    # Sınıf + okul (kademe) sıralaması: son ve bir önceki Genel Deneme -
    # öğrenci panelinde "geçen denemeye göre +N sıra" gösterebilmek için.
    latest_ranks, prev_ranks = None, None
    if general_results and with_ranks:
        latest_ranks = _exam_ranks(db, general_results[-1]["examId"], student, general_results[-1]["totalNet"])
        if len(general_results) >= 2:
            prev_ranks = _exam_ranks(db, general_results[-2]["examId"], student, general_results[-2]["totalNet"])

    all_nets = [r["totalNet"] for r in general_results]
    avg_total_net = round(sum(all_nets) / len(all_nets), 2) if all_nets else None
    best_total_net = max(all_nets) if all_nets else None

    return {
        "student": {
            "id": student["id"],
            "firstName": student["first_name"], "lastName": student["last_name"],
            "className": student["class_name"], "schoolNumber": student["school_number"],
        },
        "results": list(reversed(results)),
        # generalResults: sadece Genel Deneme, en yeni önde - "son deneme"
        # özet kartları/radar/ders ilerlemesi gibi widget'lar Kazanım
        # Denemesi (OMR) ile karışmasın diye frontend'in kullanması için
        # (bkz. Faz 1 planı, js/parent/veli.js ve js/student/ogrenci.js).
        "generalResults": list(reversed(general_results)),
        "netTrend": [{"examName": r["examName"], "examDate": r["examDate"], "totalNet": r["totalNet"]}
                     for r in general_results],
        "latestExamTopicStats": topic_stats,
        "topicStatsExamId": topic_stats_exam_id,
        "topicExams": topic_exams,
        "classSubjectAverages": class_subject_averages,
        "classRank": class_rank,
        "latestRanks": latest_ranks,
        "prevRanks": prev_ranks,
        "scoreBreakdown": score_breakdown,
        "badges": badges,
        "errorMemory": _build_error_memory(result_rows),
        "strongestSubject": strongest,
        "weakestSubject": weakest,
        "compass": _build_compass(subject_nets, topic_stats),
        "subjectDetails": subject_details,
        "averageNet": avg_total_net,
        "bestNet": best_total_net,
        "examCount": len(results),
    }


@app.route("/api/parent/overview")
@login_required(role="parent", permission="results.view")
def api_parent_overview():
    db = get_db()
    allowed_ids = get_allowed_student_ids(db)
    if not allowed_ids:
        return jsonify({
            "error": "Hesabınıza bağlı bir öğrenci bulunamadı. Lütfen okulunuzla iletişime geçin.",
            "children": [], "classAverages": [],
        }), 404

    placeholders = ",".join("?" * len(allowed_ids))
    rows = db.execute(
        f"SELECT id, first_name, last_name, class_name, school_number FROM students "
        f"WHERE id IN ({placeholders}) ORDER BY last_name, first_name",
        tuple(allowed_ids),
    ).fetchall()
    children = [{
        "id": r["id"], "firstName": r["first_name"], "lastName": r["last_name"],
        "className": r["class_name"], "schoolNumber": r["school_number"],
    } for r in rows]

    return jsonify({"children": children, "classAverages": _all_class_averages(db, _current_org_id(db))})


@app.route("/api/parent/child/<int:student_id>")
@login_required(role="parent", permission="results.view")
def api_parent_child_detail(student_id):
    db = get_db()
    if not can_view_student(db, student_id):
        return jsonify({"error": "Bu öğrenciye erişim yetkiniz yok."}), 403
    report = _build_student_report(db, student_id)
    if not report:
        return jsonify({"error": "Öğrenci kaydı bulunamadı."}), 404
    report["classAverages"] = _all_class_averages(db, _current_org_id(db))
    report["masteryTrend"] = _build_mastery_trend(db, student_id)
    return jsonify(report)


# ============================================================
# API: Öğrenci - yalnızca kendi verisi + genel istatistikler
# ============================================================

@app.route("/api/student/overview")
@login_required(role="student", permission="results.view")
def api_student_overview():
    db = get_db()
    student_id = session.get("student_id")
    report = _build_student_report(db, student_id) if student_id else None
    if not report:
        return jsonify({"error": "Hesabınıza bağlı bir öğrenci kaydı bulunamadı. Lütfen okulunuzla iletişime geçin."}), 404
    report["classAverages"] = _all_class_averages(db, _current_org_id(db))
    report["masteryTrend"] = _build_mastery_trend(db, student_id)
    # Ana sayfa "Kazanım Denemeleri" kartı için - istemci bunu önbelleğe alır,
    # Kazanım ekranı açılınca ikinci bir istek gerekmez.
    report["mastery"] = _build_student_mastery(db, student_id)
    message_rows = db.execute(
        "SELECT m.id, m.message, m.created_at, m.read_at, u.display_name FROM teacher_messages m "
        "JOIN users u ON u.id = m.teacher_user_id "
        "WHERE m.student_id = ? ORDER BY m.id DESC LIMIT 10",
        (student_id,),
    ).fetchall()
    report["messages"] = [
        {"id": r["id"], "message": r["message"], "createdAt": r["created_at"],
         "teacherName": r["display_name"], "isRead": r["read_at"] is not None}
        for r in message_rows
    ]
    report["unreadMessageCount"] = sum(1 for m in report["messages"] if not m["isRead"])
    return jsonify(report)


@app.route("/api/student/mastery")
@login_required(role="student", permission="results.view")
def api_student_mastery():
    db = get_db()
    student_id = session.get("student_id")
    data = _build_student_mastery(db, student_id) if student_id else None
    if data is None:
        return jsonify({"error": "Hesabınıza bağlı bir öğrenci kaydı bulunamadı."}), 404
    return jsonify(data)


def _build_student_question_map(db, student_id):
    """Öğrenci paneli: Genel Denemelerde soru soru D/Y/B + her sorunun kazanımı
    + (varsa) doğru cevap ve öğrencinin işaretlediği şık. Ders detayı ve
    Denemelerim > deneme detayı ekranları bu tek yanıttan beslenir.
    - s (durum) : results.subjects[k].answers ('D'/'Y'/'B', kitapçık A sırası)
    - k (kazanım): exams.topicMap[k][i].kazanim
    - c (doğru)  : exams.answerKey.A[k][i] (Deneme Sihirbazı / optik aktarım yazar)
    - m (işaret) : results.subjects[k].marks[i] (2026-11 sonrası aktarımlar)
    Eski/elle girilmiş denemelerde soru verisi yoksa 'q' None döner.
    Sınıf ortalaması yalnızca en az _MASTERY_CLASS_AVG_MIN kişi varsa."""
    student = db.execute("SELECT class_name, organization_id FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        return None
    rows = db.execute(
        "SELECT r.exam_id, r.data_json, e.name AS exam_name, e.date AS exam_date, e.exam_type, "
        "e.data_json AS exam_json FROM results r JOIN exams e ON e.id = r.exam_id "
        "WHERE r.student_id = ? ORDER BY e.date DESC, r.exam_id DESC",
        (student_id,),
    ).fetchall()
    rows = [r for r in rows if not _is_mastery_exam_type(r["exam_type"])]

    class_avg = {}
    exam_ids = [r["exam_id"] for r in rows]
    if exam_ids and student["class_name"]:
        placeholders = ",".join("?" * len(exam_ids))
        sums = {}
        for cr in db.execute(
            f"SELECT r.exam_id, r.data_json FROM results r JOIN students s ON s.id = r.student_id "
            f"WHERE r.exam_id IN ({placeholders}) AND s.organization_id = ? AND s.class_name = ?",
            (*exam_ids, student["organization_id"], student["class_name"]),
        ).fetchall():
            for key, sub in (json.loads(cr["data_json"] or "{}").get("subjects") or {}).items():
                acc = sums.setdefault((cr["exam_id"], key), [0.0, 0])
                acc[0] += (sub or {}).get("net") or 0
                acc[1] += 1
        for k, (tot, cnt) in sums.items():
            if cnt >= _MASTERY_CLASS_AVG_MIN:
                class_avg[k] = round(tot / cnt, 2)

    def _letter(v):
        return v.strip().upper() if isinstance(v, str) and v.strip() else None

    exams = []
    for r in rows:
        data = json.loads(r["data_json"] or "{}")
        exam = json.loads(r["exam_json"] or "{}")
        topic_map = exam.get("topicMap") or {}
        key_a = ((exam.get("answerKey") or {}).get("A")) or {}
        subjects_out = {}
        for key, sub in (data.get("subjects") or {}).items():
            sub = sub or {}
            answers = sub.get("answers")
            marks = sub.get("marks")
            entries = topic_map.get(key) or []
            ak = key_a.get(key)
            qlist = None
            if answers:
                qlist = []
                for i, a in enumerate(answers):
                    entry = entries[i] if i < len(entries) and isinstance(entries[i], dict) else {}
                    qlist.append({
                        "s": a if a in ("D", "Y", "B") else None,
                        "k": (entry.get("kazanim") or "").strip() or None,
                        "c": _letter(ak[i]) if ak and i < len(ak) else None,
                        "m": _letter(marks[i]) if marks and i < len(marks) else None,
                    })
            subjects_out[key] = {
                "net": sub.get("net") or 0, "correct": sub.get("correct") or 0,
                "wrong": sub.get("wrong") or 0, "blank": sub.get("blank") or 0,
                "questions": sub.get("questions") or (len(answers) if answers else None),
                "classAvgNet": class_avg.get((r["exam_id"], key)),
                "q": qlist,
            }
        exams.append({
            "examId": r["exam_id"], "examName": r["exam_name"], "examDate": r["exam_date"],
            "totalNet": calc_total_net(data.get("subjects") or {}),
            "subjects": subjects_out,
        })
    return {"exams": exams}


@app.route("/api/student/question-map")
@login_required(role="student", permission="results.view")
def api_student_question_map():
    db = get_db()
    student_id = session.get("student_id")
    data = _build_student_question_map(db, student_id) if student_id else None
    if data is None:
        return jsonify({"error": "Hesabınıza bağlı bir öğrenci kaydı bulunamadı."}), 404
    return jsonify(data)


@app.route("/api/student/messages/mark-read", methods=["POST"])
@login_required(role="student", permission="results.view")
def api_student_mark_messages_read():
    """Öğrenci mesaj kutusunu (zarf ikonunu) açtığında, kendisine ait tüm
    okunmamış mesajları okunmuş olarak işaretler."""
    db = get_db()
    student_id = session.get("student_id")
    if not student_id:
        return jsonify({"error": "Hesabınıza bağlı bir öğrenci kaydı bulunamadı."}), 404
    db.execute(
        "UPDATE teacher_messages SET read_at = ? WHERE student_id = ? AND read_at IS NULL",
        (datetime.now().isoformat(), student_id),
    )
    db.commit()
    return jsonify({"ok": True})


# ============================================================
# API: EduPusula tanıtım sayfası - demo talebi (marketing/index.html)
# ============================================================
# Bu iki endpoint giriş sistemine dokunmaz; sadece tanıtım sayfasındaki
# "Demo Talep Et" formunun kaydettiği talepleri saklar/listeler.

MAX_DEMO_FIELD_LEN = 300


@app.route("/api/demo-talebi", methods=["POST"])
def api_demo_talebi():
    data = request.get_json(silent=True) or {}
    okul = (data.get("okul") or "").strip()[:MAX_DEMO_FIELD_LEN]
    yetkili_ad = (data.get("ad") or "").strip()[:MAX_DEMO_FIELD_LEN]
    eposta = (data.get("eposta") or "").strip()[:MAX_DEMO_FIELD_LEN]
    telefon = (data.get("tel") or "").strip()[:MAX_DEMO_FIELD_LEN]
    ogrenci_sayisi = (data.get("ogrenci_sayisi") or "").strip()[:MAX_DEMO_FIELD_LEN]

    if not okul or not yetkili_ad or not eposta:
        return jsonify({"error": "Okul adı, yetkili adı ve e-posta zorunludur."}), 400
    if "@" not in eposta:
        return jsonify({"error": "Lütfen geçerli bir e-posta adresi girin."}), 400

    db = get_db()
    db.execute(
        "INSERT INTO demo_requests (okul, yetkili_ad, telefon, eposta, ogrenci_sayisi, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (okul, yetkili_ad, telefon, eposta, ogrenci_sayisi, datetime.now().isoformat()),
    )
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/admin/demo-talepleri")
@login_required(role="super_admin")
def api_admin_demo_talepleri():
    db = get_db()
    rows = db.execute(
        "SELECT id, okul, yetkili_ad, telefon, eposta, ogrenci_sayisi, created_at "
        "FROM demo_requests ORDER BY created_at DESC"
    ).fetchall()
    return jsonify([dict(r) for r in rows])


# ============================================================
# Soru Havuzu: PDF yükleme + otomatik kırpma tespiti
# ============================================================
# Akış: PDF yüklenir -> pdf_question_extractor ile soru sınırları ve varsa
# cevap anahtarı tespit edilir -> her soru question_bank'e "pending_review"
# durumuyla, kırpılmış görüntüsüyle birlikte yazılır. Hiçbir soru bu adımda
# "approved" olmaz - öğretmenin kırpma/konu/kazanım onayı ayrı bir adımdır
# (henüz yazılmadı, bkz. question_bank.status).

_MAX_PDF_PAGES = 60
# Kritik (500 ogrenci + 10 admin olcek analizi): pdf_question_extractor
# sayfa basina bir "tesseract" alt sureci baslatiyor (bkz. o dosyadaki
# _get_page_lines) - eskiden BIRDEN FAZLA istek ayni anda buraya dusunce
# (ornegin ayni admin coklu kitapcik yuklerken, ya da iki farkli admin ayni
# anda PDF yuklerken) her istek kendi tesseract sureclerini paralel
# baslatiyordu; bugun tam olarak bu yuzden (4 es zamanli tesseract sureci)
# VM'nin bellegi tukendi. Bu semaphore SURECe (worker'a) OZGU - ayni anda
# SADECE 1 PDF/OCR isi calisir, digerleri sirada bekler. gunicorn artik TEK
# worker calistirdigi icin (bkz. deploy notlari, bellek tasarrufu) bu artik
# PLATFORM GENELINDE tek bir OCR isi demek.
_OCR_SEMAPHORE = threading.Semaphore(1)
# ESKIDEN burada _OCR_SEMAPHORE_WAIT_SECONDS=240 ile bir istek meşgul
# semaphore'u 240s bekleyip sonra "başka bir PDF işleniyor" hatası
# veriyordu (taranmış gerçek sınav PDF'leri 3-4 dakika sürebiliyor, yani
# bu bekleme neredeyse HER ZAMAN başarısız oluyordu). Artık gerçek, DB-
# tabanlı bir kuyruk var (question_import_batches.status='queued', bkz.
# api_question_bank_upload ve _try_advance_question_bank_queue) - hiçbir
# istek semaphore için ASLA beklemez, ya hemen başlar ya da kuyruğa girip
# anında döner.

# Aynı organizasyonun kuyruğu tek başına doldurup diğer okulları
# bekletmesini engelleyen hafif bir üst sınır - bir organizasyonun aynı
# anda en fazla bu kadar batch'i 'processing'+'queued' durumunda olabilir.
_MAX_CONCURRENT_PROCESSING_BATCHES = 2

# İptal artık DB'de (question_import_batches.cancel_requested) tutulur,
# bellekte DEĞİL - ilerleme (pages_processed) zaten her sayfada DB'ye
# yazılıyor, aynı UPDATE'in yanında iptal bayrağını da DB'den okumak
# bedavaya yakın. Bellek-içi bir set'in aksine bu, worker yeniden
# başlasa bile kaybolmaz ve kullanıcı sekmeyi kapatıp saatler sonra geri
# dönse bile (bkz. frontend'deki liste-bazlı polling) doğru durumu
# okuyabilir.


@app.route("/api/admin/soru-havuzu-drive/status")
@login_required(role=("teacher", "admin", "super_admin"), permission="questions.view")
def api_soru_havuzu_drive_status():
    """Drive Soru Havuzu baglantisinin durumu (bolum 7/9: ogretmen ekraninda
    'Drive havuzuna su an ulasilamiyor' uyarisi gostermek icin kullanilacak
    ayni bilginin admin/debug gorunumu)."""
    return jsonify(soru_havuzu_drive.get_status())


@app.route("/api/admin/soru-havuzu-drive/refresh", methods=["POST"])
@login_required(role=("teacher", "admin", "super_admin"), permission="questions.view")
def api_soru_havuzu_drive_refresh():
    """'Drive Havuzunu Yenile' butonu (bolum 2) - onbellegi temizleyip
    hemen taze bir cekim dener, sonucunu (basarili/basarisiz) dondurur."""
    soru_havuzu_drive.invalidate_cache()
    questions = soru_havuzu_drive.get_all_questions(force_refresh=True)
    status = soru_havuzu_drive.get_status()
    return jsonify({"ok": status["last_error"] is None, "count": len(questions), **status})


@app.route("/api/drive-havuzu/image/<file_id>")
@login_required()
def api_drive_havuzu_image(file_id):
    """Bolum 4: Drive Soru Havuzu'ndaki bir sorunun gorselini servis hesabi
    ile ceker - ogrenciye/ogretmene DOGRUDAN Drive linki asla verilmez.
    Ilk cekimden sonra diskte onbeklenir (DRIVE_HAVUZU_CACHE_DIR); sonraki
    istekler Drive'a HIC gitmez, dogrudan diskten servis edilir."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,}", file_id or ""):
        return jsonify({"error": "Geçersiz dosya kimliği."}), 400

    os.makedirs(DRIVE_HAVUZU_CACHE_DIR, exist_ok=True)
    cached = glob.glob(os.path.join(DRIVE_HAVUZU_CACHE_DIR, f"{file_id}.*"))
    if cached:
        filename = os.path.basename(cached[0])
        resp = send_from_directory(DRIVE_HAVUZU_CACHE_DIR, filename)
        resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp

    result = soru_havuzu_drive.fetch_drive_image_bytes(file_id)
    if result is None:
        # Bolum 7: dosya silinmis/tasinmis olabilir - o soru listeden
        # filtrelenir ya da placeholder gosterilir (cagiran taraftaki iş),
        # burada sadece net bir 404 donuyoruz.
        return jsonify({"error": "Görsel bulunamadı."}), 404
    data, mime_type = result
    ext = mimetypes.guess_extension(mime_type) or ".bin"
    cache_path = os.path.join(DRIVE_HAVUZU_CACHE_DIR, f"{file_id}{ext}")
    with open(cache_path, "wb") as f:
        f.write(data)

    resp = send_from_directory(DRIVE_HAVUZU_CACHE_DIR, os.path.basename(cache_path))
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@app.route("/api/admin/question-bank/upload", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="questions.create")
def api_question_bank_upload():
    file = request.files.get("file")
    if not file or not (file.filename or "").lower().endswith(".pdf"):
        return jsonify({"error": "Geçerli bir PDF dosyası seçin."}), 400

    subject_code = (request.form.get("subject_code") or "").strip()
    if not subject_code:
        return jsonify({"error": "Ders seçimi gerekli."}), 400

    booklet_code = (request.form.get("booklet_code") or "A").strip().upper()[:1] or "A"

    db = get_db()
    subject_row = db.execute("SELECT id, name FROM subjects WHERE code=?", (subject_code,)).fetchone()
    if not subject_row:
        return jsonify({"error": "Geçersiz ders."}), 400
    subject_id = subject_row["id"]
    subject_name = subject_row["name"]
    user_id = session["user_id"]
    org_id = _current_org_id(db)

    active = db.execute(
        "SELECT COUNT(*) c FROM question_import_batches WHERE organization_id=? AND status IN ('processing','queued')",
        (org_id,),
    ).fetchone()["c"]
    if active >= _MAX_CONCURRENT_PROCESSING_BATCHES:
        return jsonify({"error": "Bu okul için aynı anda en fazla "
                                  f"{_MAX_CONCURRENT_PROCESSING_BATCHES} PDF işlenebilir/kuyrukta bekleyebilir. "
                                  "Lütfen biri tamamlanana kadar bekleyin."}), 429

    # 1.1(a): sınıf seviyesi ZORUNLU DEĞİL (mevcut PDF'ler zaten grade_level'sız
    # yüklendi, geriye dönük veri bozulmasın) - ama seçilirse tüm batch'e (bir
    # PDF neredeyse her zaman tek bir sınıf seviyesine ait olduğu için soru-soru
    # değil batch seviyesinde) aynı değer yazılır. grade_level_id'den TEXT
    # değeri sunucu tarafında çözülür - iki sütun asla desync olmasın diye
    # (bkz. 2.2, aynı desen api_question_bank_update'te de kullanılıyor).
    grade_level_id = request.form.get("grade_level_id", type=int)
    grade_level = None
    if grade_level_id:
        gl_row = db.execute("SELECT name FROM grade_levels WHERE id=?", (grade_level_id,)).fetchone()
        grade_level = gl_row["name"] if gl_row else None
        if not gl_row:
            grade_level_id = None

    now = datetime.now().isoformat()
    safe_name = secure_filename(file.filename) or "yuklenen.pdf"

    # 1.1 düzeltmesi: dosya önce GEÇİCİ bir ada kaydedilir, OCR kilidi
    # alınmadan question_import_batches satırı YAZILMAZ - eskiden kilit
    # açılmazsa (60s içinde) bile bir batch satırı zaten oluşmuş oluyordu,
    # bu da üretimde admin sayfayı yenileyip tekrar deneyince kalıcı, hiç
    # temizlenmeyen BOŞ ("hayalet") setler biriktiriyordu (gerçek olayla
    # doğrulandı, bkz. proje notu). Artık kilit alınamazsa hiçbir iz kalmaz.
    source_dir = os.path.join(UPLOADS_DIR, "source_pdfs")
    os.makedirs(source_dir, exist_ok=True)
    os.makedirs(QUESTION_IMAGES_DIR, exist_ok=True)
    temp_pdf_path = os.path.join(source_dir, f"_pending_{secrets.token_hex(8)}.pdf")
    file.save(temp_pdf_path)

    # ASENKRON: OCR taranmış sınav PDF'lerinde (30+ sayfa) 100 saniyeyi
    # kolayca aşıyor - prod'da Cloudflare Tunnel'ın önündeki edge proxy
    # sabit ~100s'de bağlantıyı kesip kendi HTML hata sayfasını
    # dönüyordu, tarayıcı da JSON bekleyen fetch().json() çağrısında
    # "Unexpected token '<'" ile patlıyordu (gerçek olayla doğrulandı).
    # Çözüm: bu istek batch satırını oluşturup HEMEN döner, gerçek
    # OCR/kırpma işi arka plan thread'inde çalışır; frontend batch'i
    # durumu 'processing' olmaktan çıkana kadar polling ile izler.
    #
    # Basit DB-tabanlı kuyruk (bkz. proje notu): eskiden burada worker
    # thread'i KOŞULSUZ başlatılıp OCR semaphore'unu 240s BEKLERDİ - başka
    # bir PDF hâlâ işleniyorsa kullanıcı uzun bir bekleme sonunda çıplak
    # bir hata alıyordu. Artık semaphore'u burada, BLOKLAMADAN denıyoruz:
    # müsaitse iş hemen 'processing' başlar (eskisi gibi); değilse 240s
    # beklemek yerine 'queued' olarak yazılıp ANINDA 202 dönülür - kuyruğa
    # alınan işin subject_id/grade_level(_id) bilgisi DB'ye yazılır çünkü
    # bu isteğin kendi yerel değişkenleri iş daha sonra (başka bir isteğin
    # bitişiyle, hatta sunucu yeniden başladıktan sonra) başlatılacağı için
    # o an artık mevcut olmayabilir (bkz. _try_advance_question_bank_queue).
    got_semaphore = _OCR_SEMAPHORE.acquire(blocking=False)
    initial_status = "processing" if got_semaphore else "queued"

    cur = db.execute(
        "INSERT INTO question_import_batches (organization_id, uploaded_by, source_filename, status, booklet_code, "
        "subject_id, grade_level, grade_level_id, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (org_id, user_id, safe_name, initial_status, booklet_code, subject_id, grade_level, grade_level_id, now),
    )
    batch_id = cur.lastrowid
    db.commit()
    pdf_path = os.path.join(source_dir, f"batch_{batch_id}.pdf")
    os.rename(temp_pdf_path, pdf_path)

    if got_semaphore:
        threading.Thread(
            target=_process_question_bank_upload_async,
            args=(batch_id, pdf_path, subject_id, subject_name, grade_level, grade_level_id,
                  booklet_code, org_id, user_id, now),
            daemon=True,
        ).start()

    return jsonify({"batchId": batch_id, "status": initial_status}), 202


def _process_question_bank_upload_async(batch_id, pdf_path, subject_id, subject_name,
                                         grade_level, grade_level_id, booklet_code,
                                         org_id, user_id, now):
    """api_question_bank_upload'ın arka planda çalışan kısmı - kendi sqlite
    bağlantısını açar çünkü Flask'ın istek-bazlı g.db'si bu thread'de yok.
    WAL zaten aktif (bkz. get_db) o yüzden ana thread'in eş zamanlı okuma/
    yazmalarıyla çakışmaz. İptal DB'de (cancel_requested) tutulur - bkz.
    api_question_bank_cancel_upload; bu sayede bellek-içi bir bayrağın
    aksine worker yeniden başlasa bile kaybolmaz."""
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout=5000")

    def _cancel_requested():
        row = conn.execute(
            "SELECT cancel_requested FROM question_import_batches WHERE id=?", (batch_id,)
        ).fetchone()
        return bool(row and row["cancel_requested"])

    def _on_page_done(done, total):
        # Toplam sayfa sayısı (fitz.open() ile ANINDA bilinir, OCR
        # gerekmez) ilk sayfa biter bitmez burada yazılır ki frontend
        # "X / Y" ilerlemesini en baştan gösterebilsin - page_count'un
        # SADECE extract_questions bitince yazıldığı eski davranışta
        # ilerleme çubuğunun paydası işlem bitene kadar hiç görünmüyordu.
        conn.execute(
            "UPDATE question_import_batches SET pages_processed=?, page_count=? WHERE id=?",
            (done, total, batch_id),
        )
        conn.commit()

    def _fail(message):
        # Başarısız batch'in kaynak PDF'i başka hiçbir yerde kullanılmaz
        # (sadece başarılı batch'lerin "recrop"/export özellikleri source_pdfs'e
        # bakar) - diskte iz bırakmamak için 1.1 fix'indeki "hayalet set"
        # ilkesiyle tutarlı şekilde siliyoruz.
        try:
            os.remove(pdf_path)
        except OSError:
            pass
        conn.execute(
            "UPDATE question_import_batches SET status='failed', error_message=? WHERE id=?",
            (message, batch_id),
        )
        conn.commit()

    def _cancel():
        # 'failed' değil, ayrı ve dürüst bir durum: kullanıcı BİLEREK
        # durdurdu, bir şey ters gitmedi.
        pdf_question_extractor.release_pdf_cache()
        try:
            os.remove(pdf_path)
        except OSError:
            pass
        conn.execute("UPDATE question_import_batches SET status='cancelled' WHERE id=?", (batch_id,))
        conn.commit()

    try:
        # ESKIDEN burada _OCR_SEMAPHORE.acquire(timeout=240) vardi - baska
        # bir PDF hala islenirken 240s BEKLEYIP sonra kullaniciya duz bir
        # hata veriyordu (bkz. proje notu, DB-tabanli kuyruk). Artik semaphore
        # BU FONKSIYON CAGRILMADAN ONCE caginan tarafca (api_question_bank_upload
        # ya da _try_advance_question_bank_queue) zaten alinmis durumda -
        # burada sadece kuyrukta beklerken iptal edilmis mi diye bakiyoruz.
        if _cancel_requested():
            _cancel()
            return
        try:
            result = pdf_question_extractor.extract_questions(
                pdf_path, subject_name=subject_name, booklet_code=booklet_code,
                cancel_check=_cancel_requested, on_page_done=_on_page_done,
            )
            if result["page_count"] > _MAX_PDF_PAGES:
                raise ValueError(f"PDF çok uzun ({result['page_count']} sayfa, sınır {_MAX_PDF_PAGES}).")
        except pdf_question_extractor.ExtractionCancelled:
            _cancel()
            return
        except Exception as exc:
            pdf_question_extractor.release_pdf_cache()
            _fail(f"PDF işlenemedi: {exc}")
            return

        if _cancel_requested():
            _cancel()
            return

        # Performans (bkz. proje notu): render_question_crop eskiden HER soru
        # icin kendi fitz.open(pdf_path)/close() cifti yapiyordu - 80 sorulu
        # bir PDF'te 80 kez ac/kapat, taranmis buyuk PDF'lerde kirpma
        # asamasini gereksiz yavaslatiyordu. Artik dosya bu donguye ozel
        # TEK BIR fitz.Document ile aciliyor, tum sorular ayni doc uzerinden
        # kirpiliyor, dongu bitince kapatiliyor.
        crop_doc = pdf_question_extractor.fitz.open(pdf_path)
        try:
            for q in result["questions"]:
                image_filename = f"{batch_id}_{q['number']}.png"
                pdf_question_extractor.render_question_crop(
                    pdf_path, q["page"], q["rect"], os.path.join(QUESTION_IMAGES_DIR, image_filename),
                    doc=crop_doc,
                )
                answer = result["answer_key"].get(q["number"])
                rect = q["rect"]
                conn.execute(
                    "INSERT INTO question_bank (organization_id, batch_id, subject_id, grade_level, grade_level_id, image_path, "
                    "question_number, source_page_number, crop_x, crop_y, crop_width, crop_height, "
                    "correct_answer, correct_answer_source, status, source, created_by, created_at, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (org_id, batch_id, subject_id, grade_level, grade_level_id, f"questions/{image_filename}",
                     q["number"], q["page"] + 1, rect.x0, rect.y0, rect.width, rect.height,
                     answer, "answer_key" if answer else None, "pending_review", "pdf_import", user_id, now, now),
                )
        finally:
            crop_doc.close()

        pdf_question_extractor.release_pdf_cache()
        # cancel_requested=0 koşulu: iptal tam bu satırlar arasındaki dar
        # pencerede (yukarıdaki kontrolden SONRA, buradan ÖNCE) geldiyse
        # - kırpma/insert döngüsünün kendi içinde ayrı bir kontrol noktası
        # yok çünkü OCR içermediği için zaten hızlı - status hâlâ
        # 'processing' olsa bile bunu 'ready_for_review' olarak
        # tamamlanmış saymayız. 0 satır etkilenirse az önce eklenen
        # sorular "iptal edilmiş" bir batch'in altında yetim kalmasın diye
        # geri alınır.
        cur = conn.execute(
            "UPDATE question_import_batches SET status='ready_for_review', page_count=? "
            "WHERE id=? AND status='processing' AND cancel_requested=0",
            (result["page_count"], batch_id),
        )
        if cur.rowcount == 0:
            conn.execute("DELETE FROM question_bank WHERE batch_id=?", (batch_id,))
            conn.commit()
            _cancel()
            return
        conn.commit()
    except Exception as exc:
        traceback.print_exc()
        try:
            # Sorulari donguye ekleme sirasinda (satir ~7038) bir hata cikarsa
            # bu conn'daki islenmemis (commit edilmemis) INSERT'ler hala
            # bekliyor olur - _fail()'in kendi commit()'i bunlari da "failed"
            # UPDATE'iyle BIRLIKTE kalici hale getirip yetim satirlar
            # birakiyordu (UI 'failed' batch'i "hicbir sey yok" sayiyor).
            # cancel_requested yarisi icin zaten var olan ayni temizlik
            # deseniyle (satir ~7070) tutarli: _fail'den ONCE bu batch'e ait
            # ne varsa geri al.
            conn.execute("DELETE FROM question_bank WHERE batch_id=?", (batch_id,))
            _fail(f"Beklenmeyen hata: {exc}")
        except Exception:
            pass
    finally:
        conn.close()
        # Basari/hata/iptal HANGI yoldan cikilirse cikilsin semaphore MUTLAKA
        # burada, TEK yerden serbest birakilir - sonra kuyrukta bekleyen bir
        # sonraki batch varsa (bkz. _try_advance_question_bank_queue) onu
        # baslatmayi dener. Bu cagri olmazsa semaphore serbest kalir ama
        # kuyruktaki isler ASLA otomatik baslamaz.
        _OCR_SEMAPHORE.release()
        _try_advance_question_bank_queue()


def _try_advance_question_bank_queue():
    """Basit, veritabanı-tabanlı iş kuyruğu (Redis/Celery DEĞİL - proje
    zaten SQLite+WAL'i cancel_requested/pages_processed ile aynı şekilde
    durum deposu olarak kullanıyor, 'queued' de bunun bir uzantısı, bkz.
    proje notu). Bir OCR işi bittiğinde (başarı/hata/iptal fark etmez, bkz.
    _process_question_bank_upload_async'in dış finally'si) VE yeni bir
    yükleme semaphore'u hemen alamadığında (bkz. api_question_bank_upload)
    çağrılır. Semaphore'u boşta bulursa DB'deki en eski 'queued' batch'i
    alıp başlatır; kullanıcı kuyrukta beklerken iptal ettiyse (cancel_requested)
    onu hiç başlatmadan 'cancelled' yapıp bir sonrakine bakar."""
    if not _OCR_SEMAPHORE.acquire(blocking=False):
        return  # hâlâ meşgul - o iş bitince kendi finally'si burayı tekrar çağıracak

    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout=5000")
    try:
        row = conn.execute(
            "SELECT * FROM question_import_batches WHERE status='queued' ORDER BY id LIMIT 1"
        ).fetchone()
        if not row:
            _OCR_SEMAPHORE.release()
            return
        if row["cancel_requested"]:
            conn.execute("UPDATE question_import_batches SET status='cancelled' WHERE id=?", (row["id"],))
            conn.commit()
            _OCR_SEMAPHORE.release()
            _try_advance_question_bank_queue()  # sırada başkası var mı diye bak
            return

        subject_row = conn.execute("SELECT name FROM subjects WHERE id=?", (row["subject_id"],)).fetchone()
        # WHERE status='queued' guard'i: (gunicorn TEK worker ile calisiyor,
        # bkz. _OCR_SEMAPHORE'un ustundeki proje notu, ama semaphore'un
        # kendisi SURECe ozgu oldugundan birden fazla worker olsaydi iki
        # surec de ayni satiri secip ikisi de baslatmaya kalkabilirdi) -
        # ucret bedavaya yakin bir ek guvenlik, mevcut cur.rowcount==0
        # desenleriyle tutarli.
        cur = conn.execute(
            "UPDATE question_import_batches SET status='processing' WHERE id=? AND status='queued'",
            (row["id"],),
        )
        conn.commit()
        if cur.rowcount == 0:
            _OCR_SEMAPHORE.release()
            return
    finally:
        conn.close()

    threading.Thread(
        target=_process_question_bank_upload_async,
        args=(row["id"], _source_pdf_path(row["id"]), row["subject_id"],
              subject_row["name"] if subject_row else None, row["grade_level"], row["grade_level_id"],
              row["booklet_code"], row["organization_id"], row["uploaded_by"], row["created_at"]),
        daemon=True,
    ).start()


@app.route("/api/admin/question-bank/batches/<int:batch_id>/cancel", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="questions.create")
def api_question_bank_cancel_upload(batch_id):
    """'queued' durumundaki bir yüklemeyi ANINDA iptal eder (henüz hiçbir
    thread ona dokunmuyor, doğrudan 'cancelled' yapmak güvenli) - 'processing'
    durumundaki bir yüklemeye ise sadece iptal İSTEĞİ bırakır, ANINDA durmaz
    (bkz. pdf_question_extractor._build_page_lines_cache): arka plan
    thread'i (_process_question_bank_upload_async) bunu bir sonraki sayfa
    kontrol noktasında görüp kendini durdurur ve status'u asıl 'cancelled'
    yapar. cancel_requested DB'de tutulur (bellekte DEĞİL) - worker yeniden
    başlasa ya da kullanıcı sekmeyi kapatıp geri dönse bile kaybolmaz."""
    db = get_db()
    org_id = _current_org_id(db)
    cur = db.execute(
        "UPDATE question_import_batches SET status='cancelled' "
        "WHERE id=? AND organization_id=? AND status='queued'",
        (batch_id, org_id),
    )
    db.commit()
    if cur.rowcount > 0:
        # Henuz hicbir worker baslamadigi icin dosya temizligini de
        # (_cancel()'in processing durumunda yaptigi gibi) burada biz
        # yapmak zorundayiz - aksi halde "hayalet" bir kaynak PDF kalir.
        try:
            os.remove(_source_pdf_path(batch_id))
        except OSError:
            pass
    if cur.rowcount == 0:
        cur = db.execute(
            "UPDATE question_import_batches SET cancel_requested=1 "
            "WHERE id=? AND organization_id=? AND status='processing'",
            (batch_id, org_id),
        )
        db.commit()
    if cur.rowcount == 0:
        row = db.execute(
            "SELECT id FROM question_import_batches WHERE id=? AND organization_id=?",
            (batch_id, org_id),
        ).fetchone()
        if not row:
            return jsonify({"error": "Bulunamadı."}), 404
        return jsonify({"error": "Bu yükleme zaten tamamlanmış ya da durdurulmuş."}), 409
    return jsonify({"ok": True})


@app.route("/api/admin/question-bank/batches")
@login_required(role=("admin", "super_admin"), permission="questions.view")
def api_question_bank_batches():
    db = get_db()
    org_id = _current_org_id(db)
    rows = db.execute(
        "SELECT b.id, b.source_filename, b.status, b.error_message, b.page_count, b.pages_processed, "
        "b.cancel_requested, b.booklet_code, b.created_at, "
        "COUNT(q.id) AS question_count, "
        "SUM(CASE WHEN q.status='pending_review' THEN 1 ELSE 0 END) AS pending_count, "
        "SUM(CASE WHEN q.status IN ('approved','published') THEN 1 ELSE 0 END) AS approved_count "
        "FROM question_import_batches b LEFT JOIN question_bank q ON q.batch_id = b.id "
        "WHERE b.organization_id=? AND b.deleted_at IS NULL GROUP BY b.id ORDER BY b.id DESC",
        (org_id,),
    ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        if d["status"] == "queued":
            # Kuyruk PLATFORM GENELINDE (bkz. _OCR_SEMAPHORE), sadece bu okula
            # ozgu degil - "onunuzde N is var" sayisi butun organizasyonlar
            # arasinda, bu batch'ten daha kucuk id'li ('processing' olan tek
            # is dahil, o her zaman en kucuk id'ye sahiptir) queued/processing
            # satir sayisidir.
            d["queue_position"] = db.execute(
                "SELECT COUNT(*) c FROM question_import_batches "
                "WHERE status IN ('processing','queued') AND id < ?",
                (d["id"],),
            ).fetchone()["c"]
        result.append(d)
    return jsonify({"batches": result})


@app.route("/api/admin/question-bank/batches/<int:batch_id>")
@login_required(role=("admin", "super_admin"), permission="questions.view")
def api_question_bank_batch(batch_id):
    db = get_db()
    org_id = _current_org_id(db)
    batch = db.execute(
        "SELECT * FROM question_import_batches WHERE id=? AND organization_id=? AND deleted_at IS NULL",
        (batch_id, org_id),
    ).fetchone()
    if not batch:
        return jsonify({"error": "Bulunamadı."}), 404
    rows = db.execute(
        "SELECT id, subject_id, grade_level, grade_level_id, question_number, source_page_number, crop_x, crop_y, "
        "crop_width, crop_height, correct_answer, correct_answer_source, explanation, "
        "status, topic_id, learning_outcome_id, difficulty_level, question_type, display_code, "
        "difficulty, question_pattern, tags, source, ai_confidence, ai_suggested_json, ai_classified_at, "
        "created_by, rejection_reason "
        "FROM question_bank WHERE batch_id=? ORDER BY question_number, id",
        (batch_id,),
    ).fetchall()
    questions = []
    for r in rows:
        item = dict(r)
        item["imageUrl"] = f"/api/admin/question-bank/image/{r['id']}"
        # admin-panel-soru-havuzu-2 bolum 8 (dort goz): frontend'in "Onayla/
        # Hariç Tut" butonlarını gizleyebilmesi için - ham created_by (başka
        # bir kullanıcının id'si) yerine sadece "bu SORU BENİM Mİ" bilgisi
        # gönderilir.
        item["isOwn"] = (item.pop("created_by", None) == session.get("user_id"))
        # ai_confidence/ai_suggested_json DB'de JSON-string olarak tutulur -
        # frontend'in tekrar parse etmesine gerek kalmasin diye burada coz.
        for json_field in ("ai_confidence", "ai_suggested_json"):
            if item.get(json_field):
                try:
                    item[json_field] = json.loads(item[json_field])
                except (TypeError, ValueError):
                    item[json_field] = None
        questions.append(item)
    return jsonify({"batch": dict(batch), "questions": questions})


def _get_owned_question(db, question_id, org_id):
    return db.execute(
        "SELECT * FROM question_bank WHERE id=? AND organization_id=?", (question_id, org_id)
    ).fetchone()


def _source_pdf_path(batch_id):
    return os.path.join(UPLOADS_DIR, "source_pdfs", f"batch_{batch_id}.pdf")


def _context_image_cache_paths(batch_id, page_number):
    """Inceleme ekraninin 'sonraki soru' tiklamasinda ayni sayfayi tekrar
    tekrar fitz.open() ile render etmemek icin (bkz. proje notu - bu uc
    onceden her tiklamada dosyayi yeniden aciyordu) sayfa PNG'sini ve
    puan cinsinden genislik/yuksekligini diske cache'ler. Bir sayfanin
    icerigi kaynak PDF degismedigi surece asla degismez (recrop tek bir
    sorunun kirpma dikdortgenini degistirir, TAM SAYFA goruntusunu degil)
    - o yuzden invalidation gerekmiyor."""
    base = os.path.join(QUESTION_IMAGES_DIR, f"_ctx_{batch_id}_{page_number}")
    return base + ".png", base + ".dims"


# ============================================================
# AI destekli soru sınıflandırma (admin-panel-soru-havuzu-1.md bölüm 3.3)
# ============================================================
# Tek çağrıda hem metin çıkarımı (OCR) hem sınıflandırma yapılır (hız/
# maliyet için tercih edildi - bkz. proje notu, doğruluk için iki adımlı
# alternatif (önce metin onayı, sonra sınıflandırma) daha sonra eklenebilir).
# "admin serbest girsin + AI önersin" kararı geregi: unite/konu/beceri
# SADECE mevcut taksonomiyle TAM eslesirse otomatik baglanir, aksi halde
# oneri ai_suggested_json'da kalir ve admin'e gösterilir - AI asla sessizce
# yeni bir taksonomi kaydı OLUŞTURMAZ.
QUESTION_DIFFICULTIES = ("kolay", "orta", "zor")
QUESTION_PATTERNS = ("islem_sorusu", "problem_sorusu", "yorum_sorusu", "yeni_nesil_soru")
QUESTION_TYPES = ("coktan_secmeli", "acik_uclu", "dogru_yanlis", "eslestirme")

# NOT: aşağıdaki prompt'taki "beceri" alanı bir KAZANIM (learning_outcome)
# önerisidir - question_skills tablosundaki gerçek "beceri" (ders-kesişen
# ölçülebilir yetenek, örn. "Ortak Payda Bulma") kavramıyla KARIŞTIRILMAMALI,
# sadece tarihsel isimlendirme, iki ayrı taksonomi. Frontend'de bu alan
# "Kazanım önerisi" olarak gösterilir (bkz. _qbRenderAiHints). JSON alan
# adı API sözleşmesini kırmamak için "beceri" olarak KALIYOR.
_AI_CLASSIFIER_SYSTEM_PROMPT = """Sen bir soru sınıflandırma asistanısın. Sana bir soru görseli verilecek.
Görseldeki soruyu analiz edip SADECE aşağıdaki JSON formatında yanıt ver, başka hiçbir açıklama ekleme:

{{
  "soru_metni": "görseldeki soru metninin tam transkripsiyonu",
  "zorluk": "kolay" | "orta" | "zor",
  "soru_tipi": "coktan_secmeli" | "acik_uclu" | "dogru_yanlis" | "eslestirme",
  "soru_kalibi": "islem_sorusu" | "problem_sorusu" | "yorum_sorusu" | "yeni_nesil_soru",
  "unite": "string (aşağıdaki mevcut ünite listesinden en yakın eşleşme, hiçbiri uymuyorsa yeni bir öneri)",
  "konu": "string (aşağıdaki mevcut konu listesinden en yakın eşleşme, hiçbiri uymuyorsa yeni bir öneri)",
  "beceri": "string (aşağıdaki mevcut beceri listesinden en yakın eşleşme, hiçbiri uymuyorsa yeni bir öneri)",
  "etiketler": ["#etiket1", "#etiket2"],
  "guven_skorlari": {{
    "soru_metni": 0.0-1.0, "zorluk": 0.0-1.0, "soru_tipi": 0.0-1.0, "soru_kalibi": 0.0-1.0,
    "unite": 0.0-1.0, "konu": 0.0-1.0, "beceri": 0.0-1.0
  }}
}}

Kurallar:
- "unite/konu/beceri" alanlarını verilen mevcut liste içinden seçmeye ÇALIŞ, emin değilsen
  en yakın tahmini yap ve o alanın güven skorunu düşük tut (<0.6).
- Mevcut listede hiçbir uygun seçenek yoksa yeni bir isim önerebilirsin (yine düşük güvenle).
- Ders: {subject_name}, Sınıf Seviyesi: {grade_level}
- Mevcut Üniteler: {units_list}
- Mevcut Konular: {topics_list}
- Mevcut Beceriler: {outcomes_list}
"""


class AIClassificationError(Exception):
    """AI sınıflandırma başarısız oldu - mesajı doğrudan kullanıcıya gösterilir."""


def _build_question_taxonomy_context(db, subject_id):
    units = [r["name"] for r in db.execute(
        "SELECT name FROM units WHERE subject_id=? ORDER BY name", (subject_id,)).fetchall()]
    topics = [r["name"] for r in db.execute(
        "SELECT name FROM topics WHERE subject_id=? ORDER BY name", (subject_id,)).fetchall()]
    outcomes = [r["name"] for r in db.execute(
        "SELECT DISTINCT lo.name FROM learning_outcomes lo JOIN topics t ON t.id=lo.topic_id "
        "WHERE t.subject_id=? ORDER BY lo.name", (subject_id,)).fetchall()]
    return units, topics, outcomes


def _classify_question_with_ai(db, question_row):
    if not GEMINI_SDK_AVAILABLE:
        raise AIClassificationError("AI sınıflandırma için gerekli kütüphane sunucuda kurulu değil.")
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise AIClassificationError("AI sınıflandırma yapılandırılmamış (GEMINI_API_KEY ayarlanmamış).")

    image_full_path = os.path.join(QUESTION_IMAGES_DIR, os.path.basename(question_row["image_path"]))
    if not os.path.isfile(image_full_path):
        raise AIClassificationError("Soru görseli bulunamadı.")
    with open(image_full_path, "rb") as f:
        image_bytes = f.read()

    subject_row = db.execute("SELECT name FROM subjects WHERE id=?", (question_row["subject_id"],)).fetchone()
    subject_name = subject_row["name"] if subject_row else "Bilinmiyor"
    units, topics, outcomes = _build_question_taxonomy_context(db, question_row["subject_id"])
    system_prompt = _AI_CLASSIFIER_SYSTEM_PROMPT.format(
        subject_name=subject_name,
        grade_level=question_row["grade_level"] or "belirtilmemiş",
        units_list=", ".join(units) or "(henüz yok)",
        topics_list=", ".join(topics) or "(henüz yok)",
        outcomes_list=", ".join(outcomes) or "(henüz yok)",
    )

    client = gemini_sdk.Client(api_key=api_key)
    try:
        response = client.models.generate_content(
            # 2.5-flash yeni kullanıcılara kapatılmış (gerçek API çağrısıyla
            # doğrulandı, 2026-09) - Google'ın kendi hata mesajının önerdiği
            # güncel model.
            model="gemini-3.6-flash",
            contents=[
                gemini_types.Part.from_bytes(data=image_bytes, mime_type="image/png"),
                "Bu soruyu analiz et ve JSON formatında sınıflandır.",
            ],
            config=gemini_types.GenerateContentConfig(
                system_instruction=system_prompt,
                # Gemini'nin yerleşik JSON modu - Anthropic sürümündeki
                # kırılgan "```json bloğunu ayıkla" mantığına gerek bırakmıyor,
                # yanıt zaten geçerli JSON garantili geliyor.
                response_mime_type="application/json",
                max_output_tokens=2048,
            ),
        )
    except gemini_errors.ClientError as exc:
        if exc.code in (401, 403):
            raise AIClassificationError("AI sınıflandırma yapılandırılmamış (GEMINI_API_KEY eksik veya geçersiz).")
        if exc.code == 429:
            raise AIClassificationError("AI servisi şu an yoğun (rate limit). Birazdan tekrar deneyin.")
        raise AIClassificationError(f"AI servisi hata döndü: {exc.message or exc}")
    except gemini_errors.ServerError as exc:
        raise AIClassificationError(f"AI servisi hata döndü: {exc.message or exc}")
    except gemini_errors.APIError as exc:
        raise AIClassificationError(f"AI servisi hata döndü: {exc.message or exc}")
    except Exception as exc:
        # DNS/timeout gibi baglanti hatalari SDK'nin kendi hata tiplerinin
        # disinda kalabiliyor - kullaniciya yine de anlasilir bir mesaj
        # dönmesi icin genel bir fallback.
        raise AIClassificationError(f"AI servisine bağlanılamadı: {exc}")

    text_content = (response.text or "").strip()
    try:
        return json.loads(text_content)
    except ValueError:
        raise AIClassificationError("AI yanıtı ayrıştırılamadı (beklenmeyen format).")


# ============================================================
# AI: Optik Okuyucu şablon önerisi (Kalibratör'ü ön-doldurmak için)
# ============================================================
# Yeni/tanınmayan bir optik format geldiğinde (bkz. OptikProfiles.detectBest
# güven eşiği %50'nin altındaysa, js/importOptical.js onOpticalContentChange)
# kullanıcı elle kalibre etmek yerine örnek satırları AI'ya gösterip bir
# başlangıç şablonu isteyebilir. Bu uç HİÇBİR ŞEY KAYDETMEZ - sadece
# js/importOptical.js'teki Kalibratör'ün alan listesini (_calibratorFields)
# ön-doldurmak için bir öneri döner; kalıcı kayıt kullanıcı "Profili
# Kaydet"e basınca zaten var olan POST /api/admin/optical-templates ile olur.
# Böylece production okuma (extractLine) hiçbir zaman AI'ya gitmez - AI
# sadece "bu dosya nasıl yapılandırılmış" sorusuna bir kere cevap verir.

_AI_OPTICAL_TEMPLATE_SYSTEM_PROMPT = """Sana bir optik okuyucudan alınan .txt dosyasının örnek satırları verilecek.
Her satır SABİT GENİŞLİKLİ (fixed-width) sütunlar içerir - yani her alan
satırda her zaman AYNI karakter pozisyonlarında durur.

Görevin: farklı satırlardaki isim uzunluklarına, kitapçık harflerine ve
cevap bloklarının konumuna dikkat ederek gerçek sütun sınırlarını
(0-tabanlı, Python/JavaScript slice mantığıyla - yani bir alan [start:end)
aralığını kapsar, end DAHİL DEĞİL) tespit et.

Her alana şu rollerden BİRİNİ ata (başka rol adı UYDURMA):
- schoolNumber: öğrenci/okul numarası
- fullName: ad ve soyad TEK alanda birleşik
- firstName / lastName: ad ve soyad AYRI alanlarda ise
- className: sınıf/şube
- booklet: kitapçık türü (genelde tek harf, A/B/C/D)
- tcNo: T.C. kimlik no (varsa)
- answerBlock: bir dersin cevap harfleri dizisi (her ders için AYRI bir
  alan) - "label" alanına dersin adını (ör. "Matematik", "Türkçe") yaz;
  hangi ders olduğundan EMİN DEĞİLSEN label'ı boş bırak, kullanıcı
  sonradan elle eşler
- ignore: yukarıdakilerin hiçbirine uymayan (kurum kodu, boşluk,
  kullanılmayan alan) bölgeler - satırdaki HER karakter bir role dahil
  olmalı, boşta bırakılan aralık OLMAMALI (alanlar arasında boşluk varsa
  onu da ayrı bir "ignore" alanı olarak tanımla)

Çıktıyı SADECE aşağıdaki JSON formatında ver, başka hiçbir açıklama,
markdown ya da metin ekleme:

{{
  "fields": [
    {{"role": "ignore", "start": 0, "end": 10}},
    {{"role": "schoolNumber", "start": 10, "end": 14}},
    {{"role": "fullName", "start": 29, "end": 51}},
    {{"role": "answerBlock", "start": 51, "end": 71, "label": "Matematik"}}
  ],
  "confidenceNotes": "Kitapçık alanı tek karakter varsayıldı, emin değilim; öğrenci no bazı satırlarda boşlukla dolu."
}}

Sınav türü: {exam_type}
"""

_OPTICAL_TEMPLATE_VALID_ROLES = {
    "schoolNumber", "fullName", "firstName", "lastName", "className",
    "booklet", "tcNo", "answerBlock", "ignore",
}


def _validate_optical_template_suggestion(data, max_line_len):
    """AI yanıtına asla körü körüne güvenilmez - burada özellikle önemli,
    çünkü yanlış bir start/end sessizce yanlış sütunları kesip öğrenci
    verisini (cevap anahtarı karşılaştırması dahil) bozabilir. Her alan
    tek tek yapısal olarak doğrulanır, herhangi biri şüpheliyse TÜM öneri
    reddedilir (kısmen bozuk bir şablonla Kalibratör'ü doldurmaktansa)."""
    if not isinstance(data, dict):
        raise AIClassificationError("AI yanıtı beklenmeyen formatta (obje değil).")
    fields = data.get("fields")
    if not isinstance(fields, list) or not fields:
        raise AIClassificationError("AI yanıtında geçerli bir 'fields' listesi yok.")
    cleaned = []
    for f in fields:
        if not isinstance(f, dict):
            raise AIClassificationError("AI yanıtındaki bir alan tanımı geçersiz.")
        role = f.get("role")
        start, end = f.get("start"), f.get("end")
        if role not in _OPTICAL_TEMPLATE_VALID_ROLES:
            raise AIClassificationError(f"AI bilinmeyen bir alan türü (\"{role}\") önerdi.")
        if not isinstance(start, int) or not isinstance(end, int) or isinstance(start, bool) or isinstance(end, bool):
            raise AIClassificationError("AI yanıtındaki alan pozisyonları sayısal değil.")
        if start < 0 or end <= start:
            raise AIClassificationError("AI yanıtındaki bir alanın başlangıç/bitiş değerleri geçersiz.")
        if max_line_len and end > max_line_len + 20:
            raise AIClassificationError("AI'nin önerdiği alan sınırları örnek satırların uzunluğunu aşıyor.")
        item = {"role": role, "start": start, "end": end}
        if f.get("label"):
            item["label"] = str(f["label"])[:100]
        cleaned.append(item)
    return {
        "fields": cleaned,
        "confidenceNotes": str(data.get("confidenceNotes") or "")[:500],
    }


def _suggest_optical_template_with_ai(sample_lines, exam_type):
    if not GEMINI_SDK_AVAILABLE:
        raise AIClassificationError("AI şablon önerisi için gerekli kütüphane sunucuda kurulu değil.")
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise AIClassificationError("AI şablon önerisi yapılandırılmamış (GEMINI_API_KEY ayarlanmamış).")
    sample_lines = sample_lines[:15]
    if not sample_lines:
        raise AIClassificationError("Örnek satır bulunamadı.")

    system_prompt = _AI_OPTICAL_TEMPLATE_SYSTEM_PROMPT.format(exam_type=exam_type or "LGS")
    sample_text = "\n".join(sample_lines)

    client = gemini_sdk.Client(api_key=api_key)
    try:
        response = client.models.generate_content(
            model="gemini-3.6-flash",
            contents=[sample_text],
            config=gemini_types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                # 2048 gercek bir dosyada (9 alan + confidenceNotes, pretty-
                # printed JSON) yaniti yariyor kesiyordu (bkz. proje notu -
                # gercek bir HARUNIYE txt'iyle test edilirken bulundu) - JSON
                # yarim kalinca _validate_optical_template_suggestion degil,
                # json.loads zaten patlayip "ayristirilamadi" hatasi veriyordu.
                max_output_tokens=8192,
            ),
        )
    except gemini_errors.ClientError as exc:
        if exc.code in (401, 403):
            raise AIClassificationError("AI şablon önerisi yapılandırılmamış (GEMINI_API_KEY eksik veya geçersiz).")
        if exc.code == 429:
            raise AIClassificationError("AI servisi şu an yoğun (rate limit). Birazdan tekrar deneyin.")
        raise AIClassificationError(f"AI servisi hata döndü: {exc.message or exc}")
    except gemini_errors.ServerError as exc:
        raise AIClassificationError(f"AI servisi hata döndü: {exc.message or exc}")
    except gemini_errors.APIError as exc:
        raise AIClassificationError(f"AI servisi hata döndü: {exc.message or exc}")
    except Exception as exc:
        raise AIClassificationError(f"AI servisine bağlanılamadı: {exc}")

    text_content = (response.text or "").strip()
    try:
        data = json.loads(text_content)
    except ValueError:
        raise AIClassificationError("AI yanıtı ayrıştırılamadı (beklenmeyen format).")

    max_len = max((len(l) for l in sample_lines), default=0)
    return _validate_optical_template_suggestion(data, max_len)


@app.route("/api/admin/optical-templates/suggest", methods=["POST"])
@login_required(role=("admin", "teacher", "super_admin"), permission="results.create")
def api_admin_suggest_optical_template():
    """Kalibratör'ü AI ile ön-doldurmak için bir şablon önerisi döner - hiçbir
    şey KAYDETMEZ (bkz. yukarısı). Kullanıcı Test Et ile doğrulayıp
    "Profili Kaydet"e basana kadar hiçbir kalıcı iz bırakmaz."""
    data = request.get_json(silent=True) or {}
    sample_lines = [str(l) for l in (data.get("sampleLines") or []) if str(l).strip()]
    exam_type = data.get("examType") or "LGS"
    try:
        suggestion = _suggest_optical_template_with_ai(sample_lines, exam_type)
    except AIClassificationError as exc:
        return jsonify({"error": str(exc)}), 503
    return jsonify(suggestion)


@app.route("/api/admin/question-bank/batches/<int:batch_id>", methods=["DELETE"])
@login_required(role=("admin", "super_admin"), permission="questions.delete")
def api_question_bank_delete_batch(batch_id):
    """Bir yukleme setini ve icindeki sorulari SOFT-DELETE yapar (bkz.
    question_import_batches.deleted_at migrasyonu). Eskiden bu uc
    question_bank/question_import_batches satirlarini (onaylanmis/
    yayinlanmis sorular dahil) KALICI olarak siliyordu; bir olayda hangi
    setin ne zaman/kim tarafindan silindigini gostermenin imkansiz oldugu
    ortaya cikti. Artik hicbir satir/dosya fiziksel olarak silinmiyor -
    sorular question_bank.status='archived' (tekil soru arsivlemeyle ayni
    mekanizma) yapilip batch deleted_at ile isaretleniyor, /batches listesi
    bunlari gostermiyor ama veri geri alinabilir kaliyor."""
    db = get_db()
    org_id = _current_org_id(db)
    batch = db.execute(
        "SELECT id FROM question_import_batches WHERE id=? AND organization_id=? AND deleted_at IS NULL",
        (batch_id, org_id),
    ).fetchone()
    if not batch:
        return jsonify({"error": "Bulunamadı."}), 404

    now = datetime.now().isoformat()
    db.execute(
        "UPDATE question_bank SET status='archived', archived_at=? WHERE batch_id=? AND status != 'archived'",
        (now, batch_id),
    )
    db.execute(
        "UPDATE question_import_batches SET deleted_at=?, deleted_by=? WHERE id=?",
        (now, session["user_id"], batch_id),
    )
    db.commit()
    log_audit(db, "QUESTION_BATCH_DELETED", resource_type="question_import_batch", resource_id=batch_id)

    return jsonify({"ok": True})


@app.route("/api/admin/question-bank/image/<int:question_id>")
@login_required(role=("admin", "super_admin"), permission="questions.view")
def api_question_bank_image(question_id):
    db = get_db()
    row = db.execute(
        "SELECT image_path, organization_id FROM question_bank WHERE id=?", (question_id,)
    ).fetchone()
    if not row or row["organization_id"] != _current_org_id(db):
        return jsonify({"error": "Bulunamadı."}), 404
    filename = os.path.basename(row["image_path"])
    resp = send_from_directory(QUESTION_IMAGES_DIR, filename)
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/api/admin/question-bank/questions/<int:question_id>/context-image")
@login_required(role=("admin", "super_admin"), permission="questions.view")
def api_question_bank_context_image(question_id):
    db = get_db()
    row = _get_owned_question(db, question_id, _current_org_id(db))
    if not row:
        return jsonify({"error": "Bulunamadı."}), 404
    cache_png, cache_dims = _context_image_cache_paths(row["batch_id"], row["source_page_number"])
    if os.path.isfile(cache_png) and os.path.isfile(cache_dims):
        with open(cache_png, "rb") as f:
            png_bytes = f.read()
        with open(cache_dims, "r", encoding="utf-8") as f:
            page_w, page_h = (float(v) for v in f.read().split(","))
        resp = Response(png_bytes, mimetype="image/png")
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["X-Page-Width-Pt"] = str(page_w)
        resp.headers["X-Page-Height-Pt"] = str(page_h)
        resp.headers["X-Dpi"] = str(pdf_question_extractor.CONTEXT_DPI)
        return resp

    pdf_path = _source_pdf_path(row["batch_id"])
    if not os.path.isfile(pdf_path):
        # AI üretimi veya doğrudan yazılmış sorularda kaynak PDF yoktur;
        # soru kartı PNG'sinin kendisini bağlam görüntüsü olarak döndürür.
        q_img_path = os.path.join(QUESTION_IMAGES_DIR, os.path.basename(row["image_path"] or ""))
        if os.path.isfile(q_img_path):
            with open(q_img_path, "rb") as f:
                png_bytes = f.read()
            w_pt = row["crop_width"] or 480.0
            h_pt = row["crop_height"] or 240.0
            resp = Response(png_bytes, mimetype="image/png")
            resp.headers["Cache-Control"] = "no-cache"
            resp.headers["X-Page-Width-Pt"] = str(w_pt)
            resp.headers["X-Page-Height-Pt"] = str(h_pt)
            resp.headers["X-Dpi"] = str(pdf_question_extractor.CONTEXT_DPI)
            return resp
        return jsonify({"error": "Kaynak PDF bulunamadı (silinmiş olabilir)."}), 404
    try:
        png_bytes, page_w, page_h = pdf_question_extractor.render_page_image_bytes(
            pdf_path, row["source_page_number"] - 1
        )
        with open(cache_png, "wb") as f:
            f.write(png_bytes)
        with open(cache_dims, "w", encoding="utf-8") as f:
            f.write(f"{page_w},{page_h}")
    except Exception as exc:
        return jsonify({"error": f"Sayfa görüntüsü oluşturulamadı: {exc}"}), 400
    resp = Response(png_bytes, mimetype="image/png")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["X-Page-Width-Pt"] = str(page_w)
    resp.headers["X-Page-Height-Pt"] = str(page_h)
    resp.headers["X-Dpi"] = str(pdf_question_extractor.CONTEXT_DPI)
    return resp


@app.route("/api/admin/question-bank/questions/<int:question_id>/recrop", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="questions.update")
def api_question_bank_recrop(question_id):
    db = get_db()
    row = _get_owned_question(db, question_id, _current_org_id(db))
    if not row:
        return jsonify({"error": "Bulunamadı."}), 404

    data = request.get_json(silent=True) or {}
    try:
        x, y, w, h = float(data["x"]), float(data["y"]), float(data["width"]), float(data["height"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "Geçersiz kırpma sınırları."}), 400
    if w <= 0 or h <= 0:
        return jsonify({"error": "Kırpma alanı geçersiz."}), 400

    pdf_path = _source_pdf_path(row["batch_id"])
    if not os.path.isfile(pdf_path):
        return jsonify({"error": "Bu soru PDF'ten kırpılmadığı (veya kaynak PDF silindiği) için yeniden kırpılamaz."}), 404

    out_path = os.path.join(QUESTION_IMAGES_DIR, os.path.basename(row["image_path"]))
    try:
        rect = pdf_question_extractor.render_question_crop_from_bounds(
            pdf_path, row["source_page_number"] - 1, x, y, x + w, y + h, out_path
        )
    except Exception as exc:
        return jsonify({"error": f"Yeniden kırpma başarısız: {exc}"}), 400

    now = datetime.now().isoformat()
    db.execute(
        "UPDATE question_bank SET crop_x=?, crop_y=?, crop_width=?, crop_height=?, updated_at=? WHERE id=?",
        (rect.x0, rect.y0, rect.width, rect.height, now, question_id),
    )
    db.commit()
    return jsonify({
        "cropX": rect.x0, "cropY": rect.y0, "cropWidth": rect.width, "cropHeight": rect.height,
        "imageUrl": f"/api/admin/question-bank/image/{question_id}?t={int(datetime.now().timestamp())}",
    })


@app.route("/api/admin/question-bank/questions/<int:question_id>/ai-classify", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="questions.update")
def api_question_bank_ai_classify(question_id):
    """Bir soru görselini AI'ya gönderip metin çıkarımı + metadata önerisi
    alır (bkz. yukarısı - _classify_question_with_ai). Taksonomiye (ünite/
    konu/beceri) sadece mevcut bir kayıtla TAM eşleşirse otomatik bağlanır;
    eşleşmeyen öneriler sadece ai_suggested_json'da saklanıp admin'e
    gösterilir - admin panelinde onaylanana/düzeltilene kadar hiçbir yeni
    taksonomi kaydı sessizce oluşturulmaz."""
    db = get_db()
    row = _get_owned_question(db, question_id, _current_org_id(db))
    if not row:
        return jsonify({"error": "Bulunamadı."}), 404

    try:
        suggestion = _classify_question_with_ai(db, row)
    except AIClassificationError as exc:
        return jsonify({"error": str(exc)}), 503

    def _match_id(table, name_col, where_col, where_val, suggested_name):
        if not suggested_name:
            return None
        r = db.execute(
            f"SELECT id FROM {table} WHERE {where_col}=? AND LOWER({name_col})=LOWER(?)",
            (where_val, suggested_name),
        ).fetchone()
        return r["id"] if r else None

    # 1.2: unite önerisi önceden hiç kullanılmıyordu - units eşleşirse, topic
    # aramasını sadece subject_id'ye göre değil o unit_id'ye göre de daraltır
    # (isim çakışması riskini azaltır). unit_id BULUNAMAZSA eski davranışa
    # (sadece subject_id) düşülür - geriye dönük kırılma olmaz. unit_id
    # question_bank'e YAZILMAZ (şemada doğrudan sütunu yok, topic_id ->
    # topics.unit_id üzerinden dolaylı geliyor) - sadece topic eşleşmesini
    # isabetli hale getirmek için ara adım.
    unit_id = _match_id("units", "name", "subject_id", row["subject_id"], suggestion.get("unite"))
    if unit_id:
        konu_name = suggestion.get("konu")
        topic_row = (
            db.execute(
                "SELECT id FROM topics WHERE subject_id=? AND unit_id=? AND LOWER(name)=LOWER(?)",
                (row["subject_id"], unit_id, konu_name),
            ).fetchone()
            if konu_name else None
        )
        topic_id = topic_row["id"] if topic_row else None
    else:
        topic_id = _match_id("topics", "name", "subject_id", row["subject_id"], suggestion.get("konu"))
    outcome_id = (
        _match_id("learning_outcomes", "name", "topic_id", topic_id, suggestion.get("beceri"))
        if topic_id else None
    )

    difficulty = suggestion.get("zorluk") if suggestion.get("zorluk") in QUESTION_DIFFICULTIES else None
    question_pattern = suggestion.get("soru_kalibi") if suggestion.get("soru_kalibi") in QUESTION_PATTERNS else None
    # 1.3: soru_tipi AI önerisinden geliyordu ama hiçbir zaman question_type
    # sütununa yazılmıyordu - difficulty/question_pattern ile AYNI "zaten
    # doluysa üzerine yazma" deseni korunur.
    question_type = suggestion.get("soru_tipi") if suggestion.get("soru_tipi") in QUESTION_TYPES else None
    tags = ",".join(suggestion.get("etiketler") or []) or None
    question_text = (suggestion.get("soru_metni") or "").strip() or None
    now = datetime.now().isoformat()

    fields = ["ai_confidence=?", "ai_suggested_json=?", "ai_classified_at=?", "updated_at=?"]
    params = [
        json.dumps(suggestion.get("guven_skorlari") or {}, ensure_ascii=False),
        json.dumps(suggestion, ensure_ascii=False), now, now,
    ]
    if difficulty and not row["difficulty"]:
        fields.append("difficulty=?"); params.append(difficulty)
    if question_pattern and not row["question_pattern"]:
        fields.append("question_pattern=?"); params.append(question_pattern)
    if question_type and not row["question_type"]:
        fields.append("question_type=?"); params.append(question_type)
    if tags and not row["tags"]:
        fields.append("tags=?"); params.append(tags)
    if question_text and not row["question_text"]:
        fields.append("question_text=?"); params.append(question_text)
    if topic_id and not row["topic_id"]:
        fields.append("topic_id=?"); params.append(topic_id)
    if outcome_id and not row["learning_outcome_id"]:
        fields.append("learning_outcome_id=?"); params.append(outcome_id)

    params.append(question_id)
    db.execute(f"UPDATE question_bank SET {', '.join(fields)} WHERE id=?", params)
    db.commit()
    log_audit(db, "QUESTION_AI_CLASSIFIED", resource_type="question", resource_id=question_id)

    return jsonify({
        "ok": True,
        "suggestion": suggestion,
        "matched": {"topicId": topic_id, "learningOutcomeId": outcome_id},
    })


_QUESTION_STATUSES = ("pending_review", "reviewed", "excluded", "approved", "published", "archived")


def _check_four_eyes(row, user_id, status):
    """'Dört göz prensibi' (admin-panel-soru-havuzu-2 bölüm 8): bir soruyu
    approved/excluded yapacak kişi, o soruyu GİREN kişiyle AYNI olamaz -
    başka bir yetkili incelemeli. Sadece nihai karar adımlarında (approved/
    excluded) uygulanır; pending_review/reviewed/published/archived bu
    kısıtın dışında (published zaten approved sonrası ayrı bir yetki
    istiyor, archived bir "silme" kararı, sahiplik burada önemsiz)."""
    if status in ("approved", "excluded") and row["created_by"] == user_id:
        return jsonify({"error": "Kendi girdiğiniz soruyu onaylayamaz/reddedemezsiniz - başka bir yetkili incelemeli."}), 403
    return None


def _apply_question_status(db, row, status, user_id, rejection_reason=None):
    """question_bank satırının durumunu değiştirir; 'approved' olduğunda
    henüz display_code atanmamışsa <DERS_KODU>-00001 kalıbıyla üretir.
    'published'/'archived' için ayrıca published_at/archived_at damgalanır -
    bunlar terminal, geri döndürülmesi beklenmeyen durumlar (arşivleme =
    yumuşak silme, hard delete YOK).
    Hem tekil PATCH hem toplu bulk-update endpoint'i bu fonksiyonu kullanır."""
    now = datetime.now().isoformat()
    db.execute(
        "UPDATE question_bank SET status=?, reviewed_by=?, reviewed_at=?, updated_at=? WHERE id=?",
        (status, user_id, now, now, row["id"]),
    )
    if status == "published":
        db.execute("UPDATE question_bank SET published_at=? WHERE id=?", (now, row["id"]))
    if status == "archived":
        db.execute("UPDATE question_bank SET archived_at=? WHERE id=?", (now, row["id"]))
    # Reddedilirken gerekce kaydedilir; onaylanirken (yeniden inceleme sonrasi
    # duzeltilip tekrar gonderilmis olabilir) bir onceki red gerekcesi artik
    # gecerli olmadigi icin temizlenir.
    if status == "excluded":
        db.execute("UPDATE question_bank SET rejection_reason=? WHERE id=?", (rejection_reason, row["id"]))
    elif status in ("approved", "pending_review"):
        db.execute("UPDATE question_bank SET rejection_reason=NULL WHERE id=?", (row["id"],))
    display_code = row["display_code"]
    if status == "approved" and not display_code:
        subject_row = db.execute("SELECT code FROM subjects WHERE id=?", (row["subject_id"],)).fetchone()
        subject_code = (subject_row["code"] if subject_row else "soru").upper()
        display_code = f"{subject_code}-{row['id']:05d}"
        db.execute("UPDATE question_bank SET display_code=? WHERE id=?", (display_code, row["id"]))
    return display_code


@app.route("/api/admin/question-bank/questions/<int:question_id>", methods=["PATCH"])
@login_required(role=("admin", "super_admin"), permission="questions.update")
def api_question_bank_update(question_id):
    db = get_db()
    row = _get_owned_question(db, question_id, _current_org_id(db))
    if not row:
        return jsonify({"error": "Bulunamadı."}), 404

    data = request.get_json(silent=True) or {}
    fields, params = [], []

    for key, column in (
        ("topicId", "topic_id"), ("learningOutcomeId", "learning_outcome_id"),
        ("difficultyLevel", "difficulty_level"), ("questionType", "question_type"),
        ("explanation", "explanation"),
        # admin-panel-soru-havuzu-1.md: admin AI önerisini burada düzeltebilir/
        # onaylayabilir - düzeltme, sonraki AI çağrılarının kalibrasyonu için
        # ayrıca loglanmıyor henüz (bkz. tasarım önerisi #3, ayrı bir iş).
        ("difficulty", "difficulty"), ("questionPattern", "question_pattern"),
    ):
        if key in data:
            fields.append(f"{column}=?")
            params.append(data[key] or None)

    if "tags" in data:
        tags_value = data["tags"]
        if isinstance(tags_value, list):
            tags_value = ",".join(t.strip() for t in tags_value if str(t).strip())
        fields.append("tags=?")
        params.append((tags_value or "").strip() or None)

    if "correctAnswer" in data:
        fields.append("correct_answer=?")
        params.append((data["correctAnswer"] or "").strip() or None)
        fields.append("correct_answer_source=?")
        params.append("edited")

    # 1.1(b) + 2.2: grade_level_id (FK) ve grade_level (TEXT, öğrenci eşleştirme
    # için - bkz. init_db()'deki sütun yorumu) TEK giriş noktasından, AYNI ANDA
    # set edilir ki iki sütun asla birbirinden kopmasın (correctAnswer/
    # correct_answer_source ile aynı çift-sütun deseni, yukarıda).
    if "gradeLevelId" in data:
        gl_id = data.get("gradeLevelId")
        gl_name = None
        if gl_id:
            gl_row = db.execute("SELECT name FROM grade_levels WHERE id=?", (gl_id,)).fetchone()
            gl_name = gl_row["name"] if gl_row else None
            if not gl_row:
                gl_id = None
        fields.append("grade_level_id=?")
        params.append(gl_id)
        fields.append("grade_level=?")
        params.append(gl_name)

    status = data.get("status")
    if status and status not in _QUESTION_STATUSES:
        return jsonify({"error": "Geçersiz durum."}), 400
    # Durum degisikligi, salt metadata duzenlemekten (questions.update, decorator'da
    # zaten kontrol edildi) ayri bir yetki gerektirir: incelemeye gonderme
    # (pending_review -> reviewed) vs. nihai karar (excluded/approved).
    if status == "reviewed" and not has_permission(db, session["user_id"], "questions.submit_review"):
        return jsonify({"error": "Bu işlem için yetkiniz yok."}), 403
    if status in ("excluded", "approved") and not has_permission(db, session["user_id"], "questions.approve"):
        return jsonify({"error": "Bu işlem için yetkiniz yok."}), 403
    if status == "published":
        if row["status"] != "approved":
            return jsonify({"error": "Sadece onaylanmış bir soru yayınlanabilir."}), 400
        if not has_permission(db, session["user_id"], "questions.publish"):
            return jsonify({"error": "Bu işlem için yetkiniz yok."}), 403
    if status == "archived" and not has_permission(db, session["user_id"], "questions.delete"):
        return jsonify({"error": "Bu işlem için yetkiniz yok."}), 403

    four_eyes_error = _check_four_eyes(row, session["user_id"], status) if status else None
    if four_eyes_error:
        return four_eyes_error

    rejection_reason = None
    if status == "excluded":
        rejection_reason = (data.get("rejectionReason") or "").strip()
        if not rejection_reason:
            return jsonify({"error": "Reddetme gerekçesi zorunlu."}), 400

    # 2.1: yayına almadan önce minimum etiket kontrolü - approved için değil
    # (hâlâ düzeltilebilir bir ara durum), SADECE published için hard-block
    # (öğrenciye görünür hale gelen nihai adım). Bu istekte AYNI ANDA
    # gönderilmiş olabilecek alan güncellemeleri (bkz. _qbSaveFields, admin
    # panelinde "Yayınla" butonu formdaki TÜM alanları status ile birlikte
    # tek PATCH'te gönderiyor) satırdaki eski değerin üzerine yazılacağı için,
    # kontrol `row`'un değil bu isteğin GEÇERLİ OLACAK değerlerine bakar.
    if status == "published":
        effective_topic_id = data["topicId"] if "topicId" in data else row["topic_id"]
        effective_difficulty = data["difficulty"] if "difficulty" in data else row["difficulty"]
        effective_grade_level = gl_name if "gradeLevelId" in data else row["grade_level"]
        missing = []
        if not effective_topic_id:
            missing.append("konu")
        if not effective_difficulty:
            missing.append("zorluk")
        if not effective_grade_level:
            missing.append("sınıf seviyesi")
        # 2.1: eski topic_id/difficulty/grade_level kontrolu, sorunun GERCEK
        # MEB kazanim etiketi (question_curriculum_tags - musteredat agaci
        # uzerinden, bkz. api_question_bank_question_curriculum_tags) olup
        # olmadigini hic sormuyordu - bu ucun HICBIR kazanima baglanmamis bir
        # soru bile ogrenciye "published" olarak gorunmesine izin veriyordu.
        # topic_id kontrolu KALDIRILMADI (ogrenci analizi/geriye donuk
        # uyumluluk hala ona bagli, bkz. P2 - kademeli gecis) - sadece artik
        # TEK BASINA yeterli degil.
        has_primary_tag = db.execute(
            "SELECT 1 FROM question_curriculum_tags WHERE question_id=? AND is_primary=1",
            (question_id,),
        ).fetchone()
        if not has_primary_tag:
            missing.append("MEB kazanımı")
        if missing:
            return jsonify({"error": f"Yayınlanmadan önce eksik alanlar tamamlanmalı: {', '.join(missing)}."}), 400

    if not fields and not status:
        return jsonify({"error": "Güncellenecek alan gönderilmedi."}), 400

    if fields:
        fields.append("updated_at=?")
        params.append(datetime.now().isoformat())
        params.append(question_id)
        db.execute(f"UPDATE question_bank SET {', '.join(fields)} WHERE id=?", params)

    display_code = row["display_code"]
    if status:
        display_code = _apply_question_status(db, row, status, session["user_id"], rejection_reason)

    db.commit()
    return jsonify({"ok": True, "displayCode": display_code})


@app.route("/api/admin/question-bank/questions/bulk-update", methods=["PATCH"])
@login_required(role=("admin", "super_admin"), permission="questions.approve")
def api_question_bank_bulk_update():
    """Onay ekranındaki ızgara görünümünden birden çok soruyu tek istekte
    onaylamak/hariç tutmak için - tek tek inceleme akışını değiştirmez,
    ona bir kısayol ekler."""
    data = request.get_json(silent=True) or {}
    question_ids = data.get("questionIds") or []
    status = data.get("status")
    if status not in ("approved", "excluded"):
        return jsonify({"error": "Geçersiz durum."}), 400
    if not isinstance(question_ids, list) or not question_ids:
        return jsonify({"error": "questionIds gerekli."}), 400
    rejection_reason = (data.get("rejectionReason") or "").strip()
    if status == "excluded" and not rejection_reason:
        return jsonify({"error": "Reddetme gerekçesi zorunlu."}), 400

    db = get_db()
    org_id = _current_org_id(db)
    user_id = session["user_id"]
    updated = 0
    skipped_own = 0
    for qid in question_ids:
        row = _get_owned_question(db, qid, org_id)
        if not row:
            continue
        # Dort goz: kendi sordugu sorulari toplu onay/red'den SESSIZCE
        # atlar - tek tek PATCH gibi 403 ile tum istegi durdurmaz, aksi
        # halde bir admin karisik bir secimde tek bir kendi sorusu yuzunden
        # butun toplu islemi kaybederdi.
        if status in ("approved", "excluded") and row["created_by"] == user_id:
            skipped_own += 1
            continue
        _apply_question_status(db, row, status, user_id, rejection_reason if status == "excluded" else None)
        updated += 1
    db.commit()
    return jsonify({"updated": updated, "skippedOwn": skipped_own})


@app.route("/api/admin/question-bank/questions/bulk-tag", methods=["PATCH"])
@login_required(role=("admin", "super_admin"), permission="questions.update")
def api_question_bank_bulk_tag():
    """Bir batch'teki sorular cogunlukla ayni ders+sinif+genelde ayni unite
    oldugu icin (bkz. proje notu) toplu METADATA atama - status/onay/red
    DEGIL (o ayri bulk-update ucunda, dort-goz kisitina tabi, bkz. yukarisi).
    onlyIfEmpty=true (varsayilan) iken bir soru icin bir alan zaten doluysa
    SESSIZCE ATLANIR - AI classify'nin 'sadece bos alani doldur' desenindeki
    gibi (bkz. api_question_bank_ai_classify), zaten girilmis bir admin
    degerinin uzerine toplu islemle yanlislikla yazilmasin. onlyIfEmpty=false
    ile bilerek hepsinin uzerine yazilabilir (frontend'de ayri, acik bir
    onay adimi olmali)."""
    data = request.get_json(silent=True) or {}
    question_ids = data.get("questionIds") or []
    if not isinstance(question_ids, list) or not question_ids:
        return jsonify({"error": "questionIds gerekli."}), 400
    only_if_empty = data.get("onlyIfEmpty", True) is not False

    simple_fields = {"subjectId": "subject_id", "topicId": "topic_id", "difficultyLevel": "difficulty_level"}
    updates = {column: (data[key] or None) for key, column in simple_fields.items() if key in data}

    set_grade = "gradeLevelId" in data
    grade_level_id, grade_level_name = None, None
    db = get_db()
    if set_grade:
        grade_level_id = data.get("gradeLevelId")
        if grade_level_id:
            gl_row = db.execute("SELECT name FROM grade_levels WHERE id=?", (grade_level_id,)).fetchone()
            grade_level_name = gl_row["name"] if gl_row else None
            if not gl_row:
                grade_level_id = None

    if not updates and not set_grade:
        return jsonify({"error": "Uygulanacak en az bir alan (subjectId/topicId/difficultyLevel/gradeLevelId) gerekli."}), 400

    org_id = _current_org_id(db)
    now = datetime.now().isoformat()
    updated = 0
    skipped_filled = 0
    for qid in question_ids:
        row = _get_owned_question(db, qid, org_id)
        if not row:
            continue
        fields, params = [], []
        for column, value in updates.items():
            if only_if_empty and row[column]:
                continue
            fields.append(f"{column}=?")
            params.append(value)
        if set_grade and not (only_if_empty and row["grade_level_id"]):
            fields.append("grade_level_id=?")
            params.append(grade_level_id)
            fields.append("grade_level=?")
            params.append(grade_level_name)
        if not fields:
            skipped_filled += 1
            continue
        fields.append("updated_at=?")
        params.append(now)
        params.append(qid)
        db.execute(f"UPDATE question_bank SET {', '.join(fields)} WHERE id=?", params)
        updated += 1
    db.commit()
    if updated:
        log_audit(db, "QUESTIONS_BULK_TAGGED", resource_type="question_bank")
    return jsonify({"updated": updated, "skippedFilled": skipped_filled})


@app.route("/api/admin/question-bank/grade-levels")
@login_required(role=("admin", "super_admin"), permission="questions.view")
def api_question_bank_grade_levels():
    db = get_db()
    # Site sadece ortaokulu (5-8) hedefliyor (2026-09-15, kullanici istegi) -
    # 9-12 satirlari SILINMEDI (geriye donusturulebilir), sadece bu listeleme
    # ucundan gizleniyor. SQLite'ta CAST(metin AS INTEGER) sayisal olmayan
    # bir deger icin 0 doner, bu yuzden elle eklenmis ozel (sayisal olmayan)
    # isimler <=8 kosuluna zaten takilmadan gecer.
    rows = db.execute(
        "SELECT id, name FROM grade_levels WHERE CAST(name AS INTEGER) <= 8 "
        "ORDER BY CAST(name AS INTEGER)"
    ).fetchall()
    return jsonify({"gradeLevels": [dict(r) for r in rows]})


@app.route("/api/admin/question-bank/grade-levels", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="questions.create")
def api_question_bank_create_grade_level():
    db = get_db()
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name gerekli."}), 400
    now = datetime.now().isoformat()
    db.execute("INSERT OR IGNORE INTO grade_levels (name, created_at) VALUES (?,?)", (name, now))
    db.commit()
    row = db.execute("SELECT id, name FROM grade_levels WHERE name=?", (name,)).fetchone()
    return jsonify(dict(row))


@app.route("/api/admin/question-bank/units")
@login_required(role=("admin", "super_admin"), permission="questions.view")
def api_question_bank_units():
    db = get_db()
    subject_id = request.args.get("subject_id", type=int)
    if not subject_id:
        return jsonify({"error": "subject_id gerekli."}), 400
    rows = db.execute(
        "SELECT id, name, grade_level_id FROM units WHERE subject_id=? ORDER BY name", (subject_id,)
    ).fetchall()
    return jsonify({"units": [dict(r) for r in rows]})


@app.route("/api/admin/question-bank/units", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="questions.create")
def api_question_bank_create_unit():
    db = get_db()
    data = request.get_json(silent=True) or {}
    subject_id = data.get("subjectId")
    grade_level_id = data.get("gradeLevelId") or None
    name = (data.get("name") or "").strip()
    if not subject_id or not name:
        return jsonify({"error": "subjectId ve name gerekli."}), 400
    now = datetime.now().isoformat()
    existing_unit = db.execute("SELECT id FROM units WHERE subject_id=? AND name=?", (subject_id, name)).fetchone()
    if existing_unit:
        if grade_level_id:
            db.execute("UPDATE units SET grade_level_id=? WHERE id=?", (grade_level_id, existing_unit["id"]))
            db.commit()
        row = db.execute("SELECT id, name, grade_level_id FROM units WHERE id=?", (existing_unit["id"],)).fetchone()
        return jsonify(dict(row))
    db.execute(
        "INSERT INTO units (subject_id, grade_level_id, name, created_at) VALUES (?,?,?,?)",
        (subject_id, grade_level_id, name, now),
    )
    db.commit()
    row = db.execute(
        "SELECT id, name, grade_level_id FROM units WHERE subject_id=? AND name=?", (subject_id, name)
    ).fetchone()
    return jsonify(dict(row))


@app.route("/api/admin/question-bank/topics")
@login_required(role=("admin", "super_admin"), permission="questions.view")
def api_question_bank_topics():
    db = get_db()
    subject_id = request.args.get("subject_id", type=int)
    unit_id = request.args.get("unit_id", type=int)
    if not subject_id:
        return jsonify({"error": "subject_id gerekli."}), 400
    # unit_id verilmemisse (unite henuz secilmemis/atanmamis sorular icin)
    # o dersin TUM konularini doner - unite alani opsiyonel oldugu icin
    # (bkz. admin-panel-soru-havuzu-1.md "admin serbest girsin") bu geriye
    # donuk uyumluluk icin de gerekli.
    if unit_id:
        rows = db.execute(
            "SELECT id, name, unit_id FROM topics WHERE subject_id=? AND unit_id=? ORDER BY name",
            (subject_id, unit_id),
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT id, name, unit_id FROM topics WHERE subject_id=? ORDER BY name", (subject_id,)
        ).fetchall()
    return jsonify({"topics": [dict(r) for r in rows]})


@app.route("/api/admin/question-bank/topics", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="questions.create")
def api_question_bank_create_topic():
    db = get_db()
    data = request.get_json(silent=True) or {}
    subject_id = data.get("subjectId")
    unit_id = data.get("unitId") or None
    name = (data.get("name") or "").strip()
    if not subject_id or not name:
        return jsonify({"error": "subjectId ve name gerekli."}), 400
    now = datetime.now().isoformat()
    existing = db.execute(
        "SELECT id FROM topics WHERE subject_id=? AND name=?", (subject_id, name)
    ).fetchone()
    if existing:
        if unit_id:
            db.execute("UPDATE topics SET unit_id=? WHERE id=?", (unit_id, existing["id"]))
            db.commit()
    else:
        db.execute(
            "INSERT INTO topics (subject_id, unit_id, name, created_at) VALUES (?,?,?,?)",
            (subject_id, unit_id, name, now),
        )
        db.commit()
    row = db.execute(
        "SELECT id, name, unit_id FROM topics WHERE subject_id=? AND name=?", (subject_id, name)
    ).fetchone()
    return jsonify(dict(row))


@app.route("/api/admin/question-bank/learning-outcomes")
@login_required(role=("admin", "super_admin"), permission="questions.view")
def api_question_bank_learning_outcomes():
    db = get_db()
    topic_id = request.args.get("topic_id", type=int)
    if not topic_id:
        return jsonify({"error": "topic_id gerekli."}), 400
    rows = db.execute(
        "SELECT id, name FROM learning_outcomes WHERE topic_id=? ORDER BY name", (topic_id,)
    ).fetchall()
    return jsonify({"learningOutcomes": [dict(r) for r in rows]})


@app.route("/api/admin/question-bank/learning-outcomes", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="questions.create")
def api_question_bank_create_learning_outcome():
    db = get_db()
    data = request.get_json(silent=True) or {}
    topic_id = data.get("topicId")
    name = (data.get("name") or "").strip()
    if not topic_id or not name:
        return jsonify({"error": "topicId ve name gerekli."}), 400
    now = datetime.now().isoformat()
    db.execute(
        "INSERT OR IGNORE INTO learning_outcomes (topic_id, name, created_at) VALUES (?,?,?)",
        (topic_id, name, now),
    )
    db.commit()
    row = db.execute(
        "SELECT id, name FROM learning_outcomes WHERE topic_id=? AND name=?", (topic_id, name)
    ).fetchone()
    return jsonify(dict(row))


# ============================================================
# MEB müfredat ağacı (curriculum_nodes) - topics/learning_outcomes'ın
# (yukarıda, hâlâ boş) yerini alan asıl taksonomi; seeds/curriculum_seed.json
# ile doldurulur (bkz. _load_curriculum_seed). Sadece 'kazanim' seviyesindeki
# düğümler bir soruya etiketlenebilir (bkz. api_question_bank_question_curriculum_tags).
# ============================================================

@app.route("/api/admin/question-bank/curriculum")
@login_required(role=("admin", "teacher", "super_admin"), permission="questions.view")
def api_question_bank_curriculum():
    db = get_db()
    subject_id = request.args.get("subject_id", type=int)
    subject_code = (request.args.get("subject_code") or "").strip()
    if not subject_id and subject_code:
        s_row = db.execute("SELECT id FROM subjects WHERE code=?", (subject_code,)).fetchone()
        subject_id = s_row["id"] if s_row else None
    grade_level = request.args.get("grade_level")
    if not subject_id:
        return jsonify({"error": "subject_id gerekli."}), 400
    if grade_level:
        rows = db.execute(
            "SELECT id, code, parent_id, level, name, sort_order, grade_level FROM curriculum_nodes "
            "WHERE subject_id=? AND grade_level=? ORDER BY sort_order",
            (subject_id, str(grade_level)),
        ).fetchall()
    else:
        # PDF importundan gelen sorularda sinif seviyesi ZORUNLU DEGIL (bkz.
        # api_question_bank_upload) - grade_level'i olmayan bir soru icin
        # burada 400 donup muftedat/AI-kazanim eslestirme ozelligini o soru
        # icin TAMAMEN kullanilmaz kilmak yerine (gercek olayla dogrulandi -
        # "Kullan" butonu HER ZAMAN "eslesme yok" diyordu, cunku agac hic
        # yuklenemiyordu), o dersin TUM sinif seviyelerindeki dugumlerini
        # gosteriyoruz; admin dogru sinifi kendisi secebilir. grade_level
        # SELECT'e dahil edilir ki frontend (bkz. _qbRenderCurriculumTemaSelect)
        # ayni isimli birden fazla sinifin temasini birbirinden ayirt edebilsin.
        rows = db.execute(
            "SELECT id, code, parent_id, level, name, sort_order, grade_level FROM curriculum_nodes "
            "WHERE subject_id=? ORDER BY grade_level, sort_order",
            (subject_id,),
        ).fetchall()
    nodes = {r["id"]: dict(r) | {"children": []} for r in rows}
    tree = []
    for r in rows:
        node = nodes[r["id"]]
        if r["parent_id"] and r["parent_id"] in nodes:
            nodes[r["parent_id"]]["children"].append(node)
        else:
            tree.append(node)
    return jsonify({"curriculum": tree})


# ============================================================
# Beceri (Skill) sistemi - admin-panel-soru-havuzu-2 bölüm 10.3
# ============================================================
# organization_id YOK: merkezi soru bankası gibi TÜM okullarda ortak/
# paylaşılan bir kaynak. Hem admin hem öğretmen yeni beceri ÖNERebilir
# (created_by), ama onay her zaman soru onayıyla AYNI "dört göz" ilkesiyle
# (_check_four_eyes) bir admin (questions.approve) tarafından verilir -
# öneren bir admin olsa bile KENDİ önerdiği beceriyi onaylayamaz.

def _propose_skill(db, name, description, user_id):
    name = (name or "").strip()
    if not name:
        return None, "Beceri adı gerekli."
    now = datetime.now().isoformat()
    existing = db.execute("SELECT id, status FROM skills WHERE LOWER(name)=LOWER(?)", (name,)).fetchone()
    if existing:
        return None, f"Bu isimde bir beceri zaten var (durum: {existing['status']})."
    cur = db.execute(
        "INSERT INTO skills (name, description, status, created_by, created_at, updated_at) "
        "VALUES (?,?,'pending_review',?,?,?)",
        (name, (description or "").strip() or None, user_id, now, now),
    )
    db.commit()
    return cur.lastrowid, None


@app.route("/api/admin/question-bank/skills")
@login_required(role=("admin", "super_admin"), permission="questions.view")
def api_question_bank_list_skills():
    db = get_db()
    status = request.args.get("status")
    # subject_id VERİLİRSE beceriler FİLTRELENMEZ (beceriler kasıtlı olarak
    # ders-kesişen/cross-cutting - "Problem Çözme" hem matematikte hem fende
    # geçerli olabilir, bkz. skills tablosunda subject_id sütunu YOK) -
    # sadece bu dersten en az bir kullanımı olanlar üste SIRALANIR.
    # usage_count_this_subject frontend'de "bu ders" / "diğer dersler"
    # ayrımı için, usage_count genel popülerlik ikinci sıralama anahtarı.
    subject_id = request.args.get("subject_id", type=int)
    query = (
        "SELECT sk.id, sk.name, sk.description, sk.status, sk.rejection_reason, sk.created_at, "
        "u.display_name AS created_by_name, sk.created_by = ? AS is_own, "
        "COUNT(DISTINCT qs.question_id) AS usage_count, "
        "COUNT(DISTINCT CASE WHEN qb.subject_id=? THEN qs.question_id END) AS usage_count_this_subject "
        "FROM skills sk "
        "LEFT JOIN users u ON u.id = sk.created_by "
        "LEFT JOIN question_skills qs ON qs.skill_id = sk.id "
        "LEFT JOIN question_bank qb ON qb.id = qs.question_id"
    )
    params = [session["user_id"], subject_id]
    if status:
        query += " WHERE sk.status = ?"
        params.append(status)
    query += " GROUP BY sk.id ORDER BY usage_count_this_subject DESC, usage_count DESC, sk.created_at DESC"
    rows = db.execute(query, params).fetchall()
    return jsonify({"skills": [dict(r) | {"is_own": bool(r["is_own"])} for r in rows]})


@app.route("/api/admin/question-bank/skills", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="questions.create")
def api_question_bank_create_skill():
    db = get_db()
    data = request.get_json(silent=True) or {}
    skill_id, error = _propose_skill(db, data.get("name"), data.get("description"), session["user_id"])
    if error:
        return jsonify({"error": error}), 400
    log_audit(db, "SKILL_PROPOSED", resource_type="skill", resource_id=skill_id)
    return jsonify({"ok": True, "id": skill_id})


@app.route("/api/teacher/skills", methods=["POST"])
@login_required(role="teacher", permission="questions.create")
def api_teacher_create_skill():
    """Öğretmenler de yeni beceri önerebilir (bölüm 10.3) - legacy role
    hala 'teacher', onay hâlâ bir admin'in questions.approve iznine
    bağlı (bkz. _check_four_eyes ile aynı desen aşağıda)."""
    db = get_db()
    data = request.get_json(silent=True) or {}
    skill_id, error = _propose_skill(db, data.get("name"), data.get("description"), session["user_id"])
    if error:
        return jsonify({"error": error}), 400
    log_audit(db, "SKILL_PROPOSED", resource_type="skill", resource_id=skill_id)
    return jsonify({"ok": True, "id": skill_id})


@app.route("/api/admin/question-bank/skills/<int:skill_id>", methods=["PATCH"])
@login_required(role=("admin", "super_admin"), permission="questions.approve")
def api_question_bank_review_skill(skill_id):
    db = get_db()
    row = db.execute("SELECT * FROM skills WHERE id=?", (skill_id,)).fetchone()
    if not row:
        return jsonify({"error": "Bulunamadı."}), 404
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    if status not in ("active", "rejected"):
        return jsonify({"error": "Geçersiz durum."}), 400
    # Aynı dört göz ilkesi (bkz. _check_four_eyes / server.py bölüm 8) -
    # burada question_bank değil skills satırı olduğu için ayrı, küçük bir
    # kontrol; ortak bir yardımcıya çıkarmak (created_by/status/user_id
    # imzası aynı olsa da) bu iki farklı tablo için gereksiz bir soyutlama
    # olurdu.
    if row["created_by"] == session["user_id"]:
        return jsonify({"error": "Kendi önerdiğiniz beceriyi onaylayamaz/reddedemezsiniz - başka bir yetkili incelemeli."}), 403
    rejection_reason = None
    if status == "rejected":
        rejection_reason = (data.get("rejectionReason") or "").strip()
        if not rejection_reason:
            return jsonify({"error": "Reddetme gerekçesi zorunlu."}), 400
    now = datetime.now().isoformat()
    db.execute(
        "UPDATE skills SET status=?, approved_by=?, rejection_reason=?, updated_at=? WHERE id=?",
        (status, session["user_id"], rejection_reason, now, skill_id),
    )
    db.commit()
    log_audit(db, "SKILL_APPROVED" if status == "active" else "SKILL_REJECTED", resource_type="skill", resource_id=skill_id)
    return jsonify({"ok": True, "status": status})


@app.route("/api/admin/question-bank/questions/<int:question_id>/curriculum-tags", methods=["GET", "PUT"])
@login_required(role=("admin", "super_admin"), permission="questions.update")
def api_question_bank_question_curriculum_tags(question_id):
    """Bir soruya bağlı kazanımları (ve ağırlıklarını) okur/günceller - bkz.
    question_skills sync deseni (yukarıda) ile aynı yaklaşım, farkla: ağırlık
    toplamı %100 değil 1.00 ve tam olarak bir kazanım is_primary olmalı
    (radio seçim - hangi kazanımın 'asıl' olduğunu netleştirir)."""
    db = get_db()
    row = _get_owned_question(db, question_id, _current_org_id(db))
    if not row:
        return jsonify({"error": "Bulunamadı."}), 404

    if request.method == "GET":
        rows = db.execute(
            "SELECT qct.curriculum_node_id, qct.weight, qct.is_primary, "
            "cn.code, cn.name, cn.level FROM question_curriculum_tags qct "
            "JOIN curriculum_nodes cn ON cn.id = qct.curriculum_node_id "
            "WHERE qct.question_id=? ORDER BY qct.is_primary DESC, qct.weight DESC",
            (question_id,),
        ).fetchall()
        return jsonify({"tags": [dict(r) | {"is_primary": bool(r["is_primary"])} for r in rows]})

    data = request.get_json(silent=True) or {}
    items = data.get("tags")
    if not isinstance(items, list):
        return jsonify({"error": "tags (liste) gerekli."}), 400
    total_weight = 0.0
    primary_count = 0
    clean_items = []
    for item in items:
        node_id = item.get("curriculumNodeId")
        weight = item.get("weight")
        is_primary = bool(item.get("isPrimary"))
        try:
            weight = float(weight)
        except (TypeError, ValueError):
            return jsonify({"error": "Geçersiz ağırlık değeri."}), 400
        if not node_id or not (0 < weight <= 1):
            return jsonify({"error": "Her etiket için geçerli bir kazanım id ve 0-1 arası ağırlık gerekli."}), 400
        node_row = db.execute("SELECT level FROM curriculum_nodes WHERE id=?", (node_id,)).fetchone()
        if not node_row or node_row["level"] != "kazanim":
            return jsonify({"error": "Sadece kazanım seviyesindeki düğümler bir soruya etiketlenebilir."}), 400
        clean_items.append((node_id, weight, is_primary))
        total_weight += weight
        if is_primary:
            primary_count += 1
    if clean_items and abs(total_weight - 1.0) > 0.01:
        return jsonify({"error": f"Ağırlıkların toplamı 1.00 olmalı (şu an: {total_weight:.2f})."}), 400
    if clean_items and primary_count != 1:
        return jsonify({"error": "Tam olarak bir kazanım birincil (isPrimary) olarak işaretlenmeli."}), 400

    db.execute("DELETE FROM question_curriculum_tags WHERE question_id=?", (question_id,))
    now = datetime.now().isoformat()
    for node_id, weight, is_primary in clean_items:
        db.execute(
            "INSERT INTO question_curriculum_tags (question_id, curriculum_node_id, weight, is_primary, created_at) "
            "VALUES (?,?,?,?,?)",
            (question_id, node_id, weight, int(is_primary), now),
        )
    db.commit()
    return jsonify({"ok": True, "count": len(clean_items)})


@app.route("/api/admin/question-bank/export")
@login_required(role=("admin", "super_admin"), permission="questions.publish")
def api_question_bank_export():
    """Yayınlanmış soruları (status='published') resim + manifest.csv olarak
    tek bir ZIP'te indirir - sadece onaylanmış (approved) ama henüz
    yayınlanmamış sorular DAHİL EDİLMEZ, questions.publish ile ayrıca
    yayınlanmaları gerekir (bkz. _migrate_question_bank_lifecycle)."""
    db = get_db()
    org_id = _current_org_id(db)
    subject_code = (request.args.get("subject_code") or "").strip()
    subject_id = None
    if subject_code:
        subject_row = db.execute("SELECT id FROM subjects WHERE code=?", (subject_code,)).fetchone()
        if not subject_row:
            return jsonify({"error": "Geçersiz ders."}), 400
        subject_id = subject_row["id"]

    query = (
        "SELECT q.id, q.display_code, q.question_number, q.image_path, q.difficulty_level, "
        "q.question_type, q.correct_answer, s.name AS subject_name, t.name AS topic_name, "
        "lo.name AS learning_outcome_name, b.source_filename, b.id AS batch_id "
        "FROM question_bank q "
        "JOIN subjects s ON s.id = q.subject_id "
        "LEFT JOIN topics t ON t.id = q.topic_id "
        "LEFT JOIN learning_outcomes lo ON lo.id = q.learning_outcome_id "
        "LEFT JOIN question_import_batches b ON b.id = q.batch_id "
        "WHERE q.organization_id=? AND q.status='published'"
    )
    params = [org_id]
    if subject_id:
        query += " AND q.subject_id=?"
        params.append(subject_id)
    query += " ORDER BY s.name, q.question_number, q.id"
    rows = db.execute(query, params).fetchall()

    if not rows:
        return jsonify({"error": "Dışa aktarılacak yayınlanmış soru bulunamadı."}), 404

    manifest_buf = io.StringIO()
    writer = csv.writer(manifest_buf)
    writer.writerow([
        "display_code", "question_number", "subject", "topic", "learning_outcome",
        "difficulty_level", "question_type", "correct_answer", "source_filename", "batch_id",
    ])

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for r in rows:
            src_path = os.path.join(QUESTION_IMAGES_DIR, os.path.basename(r["image_path"]))
            if not os.path.isfile(src_path):
                continue
            arcname = f"images/{r['display_code'] or r['id']}.png"
            zf.write(src_path, arcname)
            writer.writerow([
                r["display_code"] or "", r["question_number"] or "", r["subject_name"] or "",
                r["topic_name"] or "", r["learning_outcome_name"] or "", r["difficulty_level"] or "",
                r["question_type"] or "", r["correct_answer"] or "", r["source_filename"] or "",
                r["batch_id"] or "",
            ])
        zf.writestr("manifest.csv", manifest_buf.getvalue())

    resp = Response(zip_buf.getvalue(), mimetype="application/zip")
    resp.headers["Content-Disposition"] = "attachment; filename=soru-havuzu-export.zip"
    return resp


@app.route("/api/admin/question-bank/questions/<int:question_id>/booklet-numbers")
@login_required(role=("admin", "super_admin"), permission="questions.view")
def api_question_bank_get_booklet_numbers(question_id):
    db = get_db()
    row = _get_owned_question(db, question_id, _current_org_id(db))
    if not row:
        return jsonify({"error": "Bulunamadı."}), 404
    native_booklet = None
    if row["batch_id"]:
        batch = db.execute(
            "SELECT booklet_code FROM question_import_batches WHERE id=?", (row["batch_id"],)
        ).fetchone()
        native_booklet = batch["booklet_code"] if batch else None
    rows = db.execute(
        "SELECT booklet_code, question_number FROM question_booklet_numbers "
        "WHERE question_id=? ORDER BY booklet_code",
        (question_id,),
    ).fetchall()
    return jsonify({
        "nativeBookletCode": native_booklet,
        "nativeQuestionNumber": row["question_number"],
        "numbers": [{"bookletCode": r["booklet_code"], "questionNumber": r["question_number"]} for r in rows],
    })


@app.route("/api/admin/question-bank/questions/<int:question_id>/booklet-numbers", methods=["PUT"])
@login_required(role=("admin", "super_admin"), permission="questions.update")
def api_question_bank_set_booklet_numbers(question_id):
    """Bir sorunun DİĞER kitapçıklardaki numaralarını topluca değiştirir -
    body: {numbers: {"B": 5, "C": 12}}. Sorunun kendi (native) kitapçık
    kodu question_import_batches.booklet_code'da zaten var, question_number
    de question_bank'te - burada tekrar edilmez/kabul edilmez."""
    db = get_db()
    org_id = _current_org_id(db)
    row = _get_owned_question(db, question_id, org_id)
    if not row:
        return jsonify({"error": "Bulunamadı."}), 404

    native_booklet = None
    if row["batch_id"]:
        batch = db.execute(
            "SELECT booklet_code FROM question_import_batches WHERE id=?", (row["batch_id"],)
        ).fetchone()
        native_booklet = batch["booklet_code"] if batch else None

    data = request.get_json(silent=True) or {}
    numbers = data.get("numbers") or {}
    if not isinstance(numbers, dict):
        return jsonify({"error": "Geçersiz eşleme verisi."}), 400

    now = datetime.now().isoformat()
    db.execute("DELETE FROM question_booklet_numbers WHERE question_id=?", (question_id,))
    for booklet_code, number in numbers.items():
        code = (booklet_code or "").strip().upper()[:1]
        if not code or code == native_booklet:
            continue
        try:
            num = int(number)
        except (TypeError, ValueError):
            continue
        db.execute(
            "INSERT INTO question_booklet_numbers (question_id, booklet_code, question_number, created_at) "
            "VALUES (?,?,?,?)",
            (question_id, code, num, now),
        )
    db.commit()
    return jsonify({"ok": True})


def _parse_booklet_map_rows(file):
    """CSV VEYA JSON yükler (dosya uzantısına göre ayırt edilir), her satırı
    {KİTAPÇIK_KODU: numara} sözlüğüne normalize eder - böylece çağıran taraf
    kaynak formatla ilgilenmeden aynı eşleme mantığını uygulayabilir.

    CSV: başlık satırı kitapçık kodları (örn. A,B,C,D).
    JSON: {"mappings": [{"A": 1, "B": 5, ...}, ...]} veya doğrudan
    [{"A": 1, "B": 5, ...}, ...] - "question_id"/"exam_id" gibi tek harfli
    olmayan alanlar kitapçık kodu olarak yorumlanmaz, otomatik yok sayılır.
    """
    filename = (file.filename or "").lower()
    raw = file.read()

    if filename.endswith(".json"):
        try:
            payload = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"JSON ayrıştırılamadı: {exc}")
        entries = payload.get("mappings", []) if isinstance(payload, dict) else payload
        if not isinstance(entries, list):
            raise ValueError("JSON bir eşleme listesi ya da {'mappings': [...]} içermeli.")
        rows = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            rows.append({
                str(k).strip().upper(): v for k, v in entry.items()
                if len(str(k).strip()) == 1 and str(k).strip().isalpha()
            })
        return rows

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("CSV UTF-8 kodlamasında olmalı.")
    reader = csv.reader(io.StringIO(text))
    try:
        header = [h.strip().upper() for h in next(reader)]
    except StopIteration:
        raise ValueError("CSV boş.")
    rows = []
    for raw_row in reader:
        if not raw_row or all(not c.strip() for c in raw_row):
            continue
        rows.append({header[i]: raw_row[i].strip() for i in range(min(len(header), len(raw_row)))})
    return rows


@app.route("/api/admin/question-bank/batches/<int:batch_id>/import-booklet-map", methods=["POST"])
@login_required(role=("admin", "super_admin"), permission="questions.update")
def api_question_bank_import_booklet_map(batch_id):
    """CSV veya JSON yükler: her satır/kayıt bir mantıksal sorunun kitapçık
    başına numarası (bkz. _parse_booklet_map_rows). Bu batch'in kendi
    kitapçık kodu ÇAPA kabul edilir - o değer bu batch içindeki
    question_bank.question_number ile eşleştirilip question_id bulunur,
    satırdaki diğer kitapçık kodları o soru için question_booklet_numbers'a
    yazılır. Çapa numarası bu batch'te bulunamayan satırlar atlanır."""
    db = get_db()
    org_id = _current_org_id(db)
    batch = db.execute(
        "SELECT id, booklet_code FROM question_import_batches WHERE id=? AND organization_id=?",
        (batch_id, org_id),
    ).fetchone()
    if not batch:
        return jsonify({"error": "Bulunamadı."}), 404

    file = request.files.get("file")
    if not file:
        return jsonify({"error": "CSV veya JSON dosyası gerekli."}), 400
    try:
        rows = _parse_booklet_map_rows(file)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    anchor_code = batch["booklet_code"]
    if not any(anchor_code in row for row in rows):
        return jsonify({"error": f"Dosyada bu batch'in kitapçık kodu ({anchor_code}) hiçbir satırda yok."}), 400

    question_by_number = {
        r["question_number"]: r["id"]
        for r in db.execute(
            "SELECT id, question_number FROM question_bank WHERE batch_id=?", (batch_id,)
        ).fetchall()
    }

    now = datetime.now().isoformat()
    mapped, skipped = 0, 0
    for row in rows:
        try:
            anchor_num = int(str(row.get(anchor_code, "")).strip())
        except (TypeError, ValueError):
            skipped += 1
            continue
        question_id = question_by_number.get(anchor_num)
        if not question_id:
            skipped += 1
            continue
        for code, value in row.items():
            if code == anchor_code:
                continue
            try:
                num = int(str(value).strip())
            except (TypeError, ValueError):
                continue
            db.execute(
                "INSERT INTO question_booklet_numbers (question_id, booklet_code, question_number, created_at) "
                "VALUES (?,?,?,?) "
                "ON CONFLICT(question_id, booklet_code) DO UPDATE SET question_number=excluded.question_number",
                (question_id, code, num, now),
            )
        mapped += 1
    db.commit()
    return jsonify({"mapped": mapped, "skipped": skipped})


# ============================================================
# Başlatma
# ============================================================

def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 1))
        ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip


def print_banner(ip):
    local_url = f"http://localhost:{PORT}"
    network_url = f"http://{ip}:{PORT}"
    print("\n" + "=" * 65)
    print("   📊 LGS DENEME TAKIP SİSTEMİ - YETKİLENDİRMELİ SUNUCU 🔐")
    print("=" * 65)
    print(f"\n  💻 Bu Bilgisayardan (Admin):  {local_url}")
    print(f"  📱 Öğretmen/Veli Girişi     :  {network_url}/login.html")
    print("\n  Sunucuyu durdurmak için: Ctrl + C\n")
    print("=" * 65 + "\n")


def main():
    ip = get_local_ip()
    print_banner(ip)
    try:
        webbrowser.open(f"http://localhost:{PORT}")
    except Exception:
        pass
    app.run(host="0.0.0.0", port=PORT, debug=False)


# gunicorn "server:app" ile MODUL olarak import eder, __name__ != "__main__"
# olur - bu yuzden os.chdir/init_db() burada, kosulsuz, modul yuklenirken
# calisir. --preload olmadan HER worker sureci modulu kendi basina import
# eder (init_db() worker sayisi kadar calisir) - TEK TEK calistiginda
# zararsiz (CREATE TABLE IF NOT EXISTS / idempotent ALTER TABLE), ama AYNI
# ANDA calisirlarsa yarisiyorlar: "if col not in cols: ALTER TABLE" gibi
# check-then-act desenlerinde iki worker de sutunu "yok" gorup ikisi de
# eklemeye kalkinca "duplicate column name" / "database is locked" ile
# worker cokup gunicorn'un onu yeniden baslatmasina yol aciyordu (uretimde
# 2026-09-08'de uc ayri deploy'da gozlemlendi - systemd her seferinde
# otomatik toparladi, veri kaybi olmadi, ama birkac saniyelik kesinti
# riski var). Dosya kilidi (fcntl.flock, POSIX - uretim/staging Linux VM)
# init_db()'yi TEK SEFERDE bir worker'a kilitler; digerleri kilidi
# beklerken sema zaten guncellenmis olur, onlarin kendi init_db()
# cagrilari da idempotent kontroller sayesinde hizli birer no-op'a doner.
# Okul Kokpiti (okul yoneticisi bolumu) - rotalar/ozet tablo kokpit.py'de,
# hesaplar kokpit_hesap.py'de. Mevcut tablolardan yalnizca okur.
import kokpit
kokpit.register(app, sys.modules[__name__])

os.chdir(BASE_DIR)
try:
    import fcntl
    with open(os.path.join(BASE_DIR, ".init_db.lock"), "w") as _init_db_lock_file:
        fcntl.flock(_init_db_lock_file, fcntl.LOCK_EX)
        init_db()
        kokpit.init_schema(DB_PATH)
        fcntl.flock(_init_db_lock_file, fcntl.LOCK_UN)
except ImportError:
    # fcntl Windows'ta yok - yerel gelistirmede tek surec (python server.py)
    # calistigi icin zaten yaris riski olmuyor, kilide gerek yok.
    init_db()
    kokpit.init_schema(DB_PATH)

if __name__ == "__main__":
    main()
