"""Ödev Takip: bir öğrencinin bir ödevdeki durumunu TEK kuralla hesaplar.

Öğretmen Ödev Takip çizelgesi, öğrenci detayı (assignmentSummary) ve veli
paneli aynı fonksiyonu kullanır; böylece ekranlar arasında farklı sonuç
çıkmaz.

Durumlar:
  tam       öğrencinin KENDİ sorularının hepsi cevaplanmış
  kismi     en az bir soru cevaplanmış, hepsi değil
  yapmadi   hiç cevap yok ve son tarih geçmiş
  bekliyor  hiç cevap yok, son tarih henüz gelmemiş
  muaf      öğretmen işaretlemiş (raporlu, devamsız...)
Ek bayrak:
  gec       ilk ÇEVRİMİÇİ cevap son tarihten sonra gelmiş. Öğretmenin
            kâğıttan girdiği cevaplar (entered_by='teacher') ve bu özellikten
            önceki kayıtlar (entered_by NULL) zamanında sayılır: kayıt tarihleri
            kâğıdın çözüldüğü günü değil, girişin yapıldığı günü gösterir.

Son tarih girilmemiş ödevde "yapmadı" sayılmak için oluşturulmadan itibaren
SON_TARIHSIZ_GUN gün beklenir; böyle ödevde geç teslim yoktur.

Ödev yapma oranı = (tam + kismi/2) / (tam + kismi + yapmadi); muaf ve
bekliyor orana katılmaz.

Kontrol listesi ödevleri (assignment_type='checklist'): soru yoktur; durum
öğretmenin assignment_student_status'a yazdığı işaretten gelir (tam / kismi /
yapmadi / muaf). İşaretlenmemiş öğrenci "bekliyor" sayılır (kontrol
edilmedi) - son tarih geçse de "yapmadı"ya dönmez, öğretmen unuttuğu için
öğrenci cezalandırılmasın. Kontrol listesinde geç teslim ve başarı yoktur.
"""
from datetime import date, datetime, timedelta

SON_TARIHSIZ_GUN = 7
SAYILAN = ("tam", "kismi", "yapmadi")
KONTROL_DURUMLARI = ("tam", "kismi", "yapmadi", "muaf")
KONTROL_TURU = "checklist"


def _gun(s):
    """'2026-12-09', '2026-12-09T10:00:00' -> date; boş/bozuksa None."""
    if not s:
        return None
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def son_gun(due_date, created_at):
    """Ödevin 'yapmadı' sayılmaya başladığı günden bir önceki gün."""
    d = _gun(due_date)
    if d:
        return d
    c = _gun(created_at)
    return c + timedelta(days=SON_TARIHSIZ_GUN) if c else None


def durum_hesapla(soru, cevaplanan, dogru, ilk_ogrenci_cevap, ogretmen_girisi,
                  due_date, created_at, muaf=False, bugun=None):
    """Tek öğrenci × tek ödev. Dönüş: {durum, gec, cevaplanan, soru, dogru, basari}."""
    bugun = bugun or date.today()
    cevaplanan = max(0, int(cevaplanan or 0))
    soru = max(0, int(soru or 0))
    if soru:
        cevaplanan = min(cevaplanan, soru)
    dogru = min(max(0, int(dogru or 0)), cevaplanan)
    basari = round(100 * dogru / cevaplanan) if cevaplanan else None
    gec = False
    if muaf:
        durum = "muaf"
    elif cevaplanan == 0:
        sg = son_gun(due_date, created_at)
        durum = "yapmadi" if (sg and bugun > sg) else "bekliyor"
    else:
        durum = "tam" if (soru == 0 or cevaplanan >= soru) else "kismi"
        due = _gun(due_date)
        ilk = _gun(ilk_ogrenci_cevap)
        gec = bool(due and ilk and not ogretmen_girisi and ilk > due)
    return {"durum": durum, "gec": gec, "cevaplanan": cevaplanan, "soru": soru,
            "dogru": dogru, "basari": basari}


def kontrol_durumu(isaret, notu=None):
    """Kontrol listesi ödevi: öğretmenin işareti (None = kontrol edilmedi)."""
    durum = isaret if isaret in KONTROL_DURUMLARI else "bekliyor"
    return {"durum": durum, "gec": False, "cevaplanan": 0, "soru": 0, "dogru": 0,
            "basari": None, "kontrol": True, "not": notu or None}


def tur(odev):
    """assignments satırının türü ('manual', 'auto', 'smart', 'checklist')."""
    try:
        return odev["assignment_type"] or "manual"
    except (KeyError, IndexError):
        return "manual"


def oran(durumlar):
    """Ödev yapma oranı (%); sayılan ödev yoksa None."""
    tam = sum(1 for d in durumlar if d == "tam")
    kismi = sum(1 for d in durumlar if d == "kismi")
    paydasi = sum(1 for d in durumlar if d in SAYILAN)
    return round(100 * (tam + kismi / 2) / paydasi) if paydasi else None


def toplu_durumlar(db, odevler, ogrenci_idleri, bugun=None):
    """odevler: assignments satırları (id, due_date, created_at). Dönüş:
    {(assignment_id, student_id): durum_hesapla(...)} - verilen her ödev ×
    öğrenci çifti için. Sorgular ödev listesi kadar değil, sabit sayıda."""
    sonuc = {}
    if not odevler or not ogrenci_idleri:
        return sonuc
    aids = [a["id"] for a in odevler]
    ph = ",".join("?" * len(aids))

    paylasimli = {aid: 0 for aid in aids}
    kisisel = {}
    for r in db.execute(
        f"SELECT assignment_id, student_id, COUNT(*) c FROM assignment_questions "
        f"WHERE assignment_id IN ({ph}) GROUP BY assignment_id, student_id", aids,
    ).fetchall():
        if r["student_id"] is None:
            paylasimli[r["assignment_id"]] = r["c"]
        else:
            kisisel[(r["assignment_id"], r["student_id"])] = r["c"]

    gonderim = {}
    for r in db.execute(
        f"SELECT assignment_id, student_id, COUNT(*) c, "
        f"SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END) d, "
        f"MIN(CASE WHEN entered_by = 'student' THEN submitted_at END) ilk, "
        f"MAX(CASE WHEN entered_by = 'teacher' THEN 1 ELSE 0 END) ogr "
        f"FROM assignment_submissions WHERE assignment_id IN ({ph}) "
        f"GROUP BY assignment_id, student_id", aids,
    ).fetchall():
        gonderim[(r["assignment_id"], r["student_id"])] = r

    isaretler = {(r["assignment_id"], r["student_id"]): (r["status"], r["note"]) for r in db.execute(
        f"SELECT assignment_id, student_id, status, note FROM assignment_student_status "
        f"WHERE assignment_id IN ({ph})", aids,
    ).fetchall()}

    for a in odevler:
        kontrol = tur(a) == KONTROL_TURU
        for sid in ogrenci_idleri:
            k = (a["id"], sid)
            isaret, notu = isaretler.get(k, (None, None))
            if kontrol:
                sonuc[k] = kontrol_durumu(isaret, notu)
                continue
            g = gonderim.get(k)
            sonuc[k] = durum_hesapla(
                paylasimli[a["id"]] + kisisel.get(k, 0),
                g["c"] if g else 0, (g["d"] or 0) if g else 0,
                g["ilk"] if g else None, bool(g and g["ogr"]),
                a["due_date"], a["created_at"], muaf=isaret == "muaf", bugun=bugun,
            )
    return sonuc


def sube_uyumlari(db, org_id, subeler, bas, bit, bugun=None):
    """Okul Kokpiti 'ödev uyumu' için şube başına ödev yapma oranı.
    Son günü [bas, bit] aralığında olan aktif ödevler; Ödev Takip çizelgesiyle
    aynı kural: süresi dolmamış ödevde yapmayanlar 'bekliyor' sayılır ve orana
    girmez, yapanlar girer. Dönüş:
    {sube: {oran, odev, sayilan, tam, kismi, yapmadi, ogrenciOranlari}}."""
    subeler = [s for s in subeler if s]
    if not subeler:
        return {}
    bugun = bugun or date.today()
    ph = ",".join("?" * len(subeler))
    ogr = {}
    for r in db.execute(f"SELECT id, class_name FROM students WHERE organization_id = ? AND class_name IN ({ph})",
                        (org_id, *subeler)).fetchall():
        ogr.setdefault(r["class_name"], []).append(r["id"])
    b, e = _gun(bas), _gun(bit)
    odevler = {}
    for a in db.execute(f"SELECT * FROM assignments WHERE organization_id = ? AND status = 'active' "
                        f"AND class_name IN ({ph})", (org_id, *subeler)).fetchall():
        son = son_gun(a["due_date"], a["created_at"])
        if son and (not b or son >= b) and (not e or son <= e):
            odevler.setdefault(a["class_name"], []).append(a)
    out = {}
    for sube, rows in odevler.items():
        sids = ogr.get(sube) or []
        if not sids:
            continue
        durumlar = toplu_durumlar(db, rows, sids, bugun=bugun)
        hepsi = [d["durum"] for d in durumlar.values()]
        out[sube] = {
            "oran": oran(hepsi), "odev": len(rows),
            "sayilan": sum(1 for d in hepsi if d in SAYILAN),
            "tam": hepsi.count("tam"), "kismi": hepsi.count("kismi"), "yapmadi": hepsi.count("yapmadi"),
            "ogrenciOranlari": [oran([durumlar[(a["id"], sid)]["durum"] for a in rows]) for sid in sids],
        }
    return out


def hafta_basi(gun):
    """Pazartesi."""
    return gun - timedelta(days=gun.weekday())
