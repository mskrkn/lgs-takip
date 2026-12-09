"""Ödev Takip testleri (geçici SQLite, gerçek veritabanına dokunmaz):
- durum kuralları: tam / kısmi / yapmadı / bekliyor / muaf, geç teslim, son tarihsiz ödev
- ödev yapma oranı (kısmi yarım, muaf ve bekliyor sayılmaz)
- kâğıttan girilen cevap geç sayılmaz; öğrencinin cevabı düzeltilince ilk gönderim zamanı korunur
- akıllı modda öğrencinin KENDİ soru sayısı esas alınır (veli paneli + öğrenci özeti hatası)
- çizelge ucu: hücreler, özet, dikkat listesi, başka öğretmenin ödevi görünmez
- muaf işaretleme ucu
- kontrol listesi ödevi (Faz 3): oluşturma, toplu işaretleme, çizelge, öğrenci/veli/sınıf özeti
- Faz 4: veli ödev özeti, karne ödev satırları, kokpit ODEV_UYUM_DUSUK
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import odev_takip  # noqa: E402


class DurumKurallari(unittest.TestCase):
    BUGUN = date(2026, 12, 9)

    def d(self, **kw):
        arg = dict(soru=10, cevaplanan=0, dogru=0, ilk_ogrenci_cevap=None, ogretmen_girisi=False,
                   due_date="2026-12-05", created_at="2026-12-01T10:00:00", bugun=self.BUGUN)
        arg.update(kw)
        return odev_takip.durum_hesapla(**arg)

    def test_temel_durumlar(self):
        self.assertEqual(self.d(cevaplanan=10, dogru=7)["durum"], "tam")
        self.assertEqual(self.d(cevaplanan=10, dogru=7)["basari"], 70)
        self.assertEqual(self.d(cevaplanan=4)["durum"], "kismi")
        self.assertEqual(self.d()["durum"], "yapmadi")
        self.assertEqual(self.d(due_date="2026-12-09")["durum"], "bekliyor")  # son gün bugün
        self.assertEqual(self.d(muaf=True, cevaplanan=10)["durum"], "muaf")

    def test_gec_teslim(self):
        self.assertTrue(self.d(cevaplanan=10, ilk_ogrenci_cevap="2026-12-06T08:00:00")["gec"])
        self.assertFalse(self.d(cevaplanan=10, ilk_ogrenci_cevap="2026-12-05T23:59:00")["gec"])
        # öğretmen kâğıttan girdiyse geç sayılmaz
        self.assertFalse(self.d(cevaplanan=10, ilk_ogrenci_cevap="2026-12-07", ogretmen_girisi=True)["gec"])
        # entered_by bilinmeyen eski kayıt (ilk_ogrenci_cevap None) geç sayılmaz
        self.assertFalse(self.d(cevaplanan=10)["gec"])

    def test_son_tarihsiz(self):
        # 2026-12-01 + 7 gün = 2026-12-08; 9'unda yapmadı, 8'inde bekliyor
        self.assertEqual(self.d(due_date=None)["durum"], "yapmadi")
        self.assertEqual(self.d(due_date=None, bugun=date(2026, 12, 8))["durum"], "bekliyor")
        self.assertFalse(self.d(due_date=None, cevaplanan=10, ilk_ogrenci_cevap="2026-12-30")["gec"])

    def test_oran(self):
        self.assertEqual(odev_takip.oran(["tam", "kismi", "yapmadi", "muaf", "bekliyor"]), 50)
        self.assertIsNone(odev_takip.oran(["muaf", "bekliyor"]))
        self.assertEqual(odev_takip.oran(["tam", "tam"]), 100)


class OdevTakipUclari(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fd, cls.tmp_db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        cls._prev_env = os.environ.get("EDUPUSULA_DB_PATH")
        os.environ["EDUPUSULA_DB_PATH"] = cls.tmp_db
        import server  # noqa: E402
        import soru_havuzu_drive  # noqa: E402
        cls.server = server
        cls.drive = soru_havuzu_drive
        cls._prev_server_db = server.DB_PATH
        server.DB_PATH = cls.tmp_db
        server.init_db()
        cls._prev_get_all = soru_havuzu_drive.get_all_questions
        soru_havuzu_drive.get_all_questions = lambda force_refresh=False: []

        c = sqlite3.connect(cls.tmp_db)
        c.row_factory = sqlite3.Row
        c.execute("INSERT INTO organizations (id, name, slug, status, created_at, updated_at) VALUES (10, 'Test Ortaokulu', 'test', 'active', '2026-09-01', '2026-09-01')")
        for uid, ad in ((101, "mat_ogr"), (102, "fen_ogr")):
            c.execute(
                "INSERT INTO users (id, username, password_hash, role, display_name, class_name, subject, active, organization_id, created_at) "
                "VALUES (?, ?, 'x', 'teacher', ?, '7-A', 'Matematik', 1, 10, '2026-09-01')", (uid, ad, ad))
        for sid, no, ad in ((201, "1", "Ali"), (202, "2", "Ayşe"), (203, "3", "Can")):
            c.execute("INSERT INTO students (id, school_number, first_name, last_name, class_name, organization_id) "
                      "VALUES (?, ?, ?, 'Test', '7-A', 10)", (sid, no, ad))
        c.execute("INSERT INTO users (id, username, password_hash, role, display_name, active, organization_id, student_id, created_at) "
                  "VALUES (301, 'ali', 'x', 'student', 'Ali Test', 1, 10, 201, '2026-09-01')")
        c.execute("INSERT INTO users (id, username, password_hash, role, display_name, active, organization_id, created_at) "
                  "VALUES (401, 'ali_veli', 'x', 'parent', 'Ali Veli', 1, 10, '2026-09-01')")
        c.execute("INSERT INTO parent_students (parent_user_id, student_id) VALUES (401, 201)")
        row = c.execute("SELECT id FROM subjects WHERE lower(name)='matematik' ORDER BY id LIMIT 1").fetchone()
        subj = row[0] if row else c.execute("INSERT INTO subjects (name, code) VALUES ('Matematik', 'TEST_MAT')").lastrowid
        for qid, cevap in ((501, "A"), (503, "D")):
            c.execute(
                "INSERT INTO question_bank (id, organization_id, display_code, subject_id, grade_level, image_path, "
                "question_type, correct_answer, status, created_at, updated_at) VALUES (?,10,?,?, '7','x.png','coktan_secmeli',?,'published','2026-09-01','2026-09-01')",
                (qid, f"N-{qid}", subj, cevap))

        def odev(aid, teacher, title, created, due, tip="manual"):
            c.execute("INSERT INTO assignments (id, organization_id, teacher_id, class_name, title, due_date, status, "
                      "assignment_type, created_at, updated_at) VALUES (?,10,?,'7-A',?,?,'active',?,?,?)",
                      (aid, teacher, title, due, tip, created, created))

        def soru(aid, qid, sid=None, i=0):
            c.execute("INSERT INTO assignment_questions (assignment_id, question_bank_id, order_index, student_id, soru_kaynagi) "
                      "VALUES (?,?,?,?,'native_db')", (aid, qid, i, sid))

        odev(900, 101, "Ö0", "2026-01-01T09:00:00", "2026-01-03")
        soru(900, 501)
        odev(901, 101, "Ö1", "2026-01-05T09:00:00", "2026-01-10")
        soru(901, 501, i=0)
        soru(901, 503, i=1)
        odev(902, 101, "Ö2 akıllı", "2026-01-12T09:00:00", "2026-01-15", tip="smart")
        soru(902, 501, sid=201)
        soru(902, 501, sid=202, i=0)
        soru(902, 503, sid=202, i=1)
        soru(902, 503, sid=203)
        odev(903, 101, "Ö3 açık", "2026-01-20T09:00:00", "2099-01-01")
        soru(903, 501)
        odev(904, 102, "Fen ödevi", "2026-01-06T09:00:00", "2026-01-09")
        soru(904, 501)
        server._sync_user_roles_and_profiles(c, 10)
        c.commit()
        c.close()

        ogr = cls.ogretmen()
        st = cls.ogrenci()
        # Ö0: Ali kâğıttan (öğretmen girdi); Ayşe muaf; Can yapmadı
        assert ogr.post("/api/teacher/assignments/900/answers", json={"entries": [
            {"studentId": 201, "value": "native:501", "answer": "A"}]}).status_code == 200
        assert ogr.post("/api/teacher/assignments/900/student-status", json={"studentId": 202, "status": "muaf"}).status_code == 200
        # Ö1: Ali ekrandan, son tarihten sonra (bugün) -> tam + geç; Ayşe kâğıttan tek soru -> kısmi
        assert st.post("/api/student/assignments/901/submit", json={"answers": [
            {"questionBankId": 501, "driveReferansId": None, "answer": "A"},
            {"questionBankId": 503, "driveReferansId": None, "answer": "B"}]}).status_code == 200
        assert ogr.post("/api/teacher/assignments/901/answers", json={"entries": [
            {"studentId": 202, "value": "native:501", "answer": "C"}]}).status_code == 200
        # Ö2 akıllı: Ali kendi tek sorusunu cevaplar -> tam
        assert st.post("/api/student/assignments/902/submit", json={"answers": [
            {"questionBankId": 501, "driveReferansId": None, "answer": "A"}]}).status_code == 200

    @classmethod
    def tearDownClass(cls):
        cls.drive.get_all_questions = cls._prev_get_all
        cls.server.DB_PATH = cls._prev_server_db
        if cls._prev_env is None:
            os.environ.pop("EDUPUSULA_DB_PATH", None)
        else:
            os.environ["EDUPUSULA_DB_PATH"] = cls._prev_env
        for ext in ("", "-wal", "-shm"):
            try:
                os.remove(cls.tmp_db + ext)
            except OSError:
                pass

    @classmethod
    def _client(cls, **sess):
        cl = cls.server.app.test_client()
        with cl.session_transaction() as s:
            s.update(sess)
        return cl

    @classmethod
    def ogretmen(cls, uid=101):
        return cls._client(user_id=uid, role="teacher", class_name="7-A", homeroom_class_name=None)

    @classmethod
    def ogrenci(cls):
        return cls._client(user_id=301, role="student", student_id=201)

    def takip(self, uid=101):
        r = self.ogretmen(uid).get("/api/teacher/assignments/tracking?class=7-A")
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def hucreler(self, d):
        ids = [a["id"] for a in d["assignments"]]
        return {(s["name"].split()[0], ids[i]): c for s in d["students"] for i, c in enumerate(s["cells"])}

    def test_cizelge_hucreleri(self):
        d = self.takip()
        self.assertEqual([a["id"] for a in d["assignments"]], [900, 901, 902, 903])  # 904 başka öğretmenin
        h = self.hucreler(d)
        self.assertEqual((h[("Ali", 900)]["d"], h[("Ali", 900)]["g"]), ("T", 0))  # kâğıttan: geç değil
        self.assertEqual((h[("Ali", 901)]["d"], h[("Ali", 901)]["g"], h[("Ali", 901)]["b"]), ("T", 1, 50))
        self.assertEqual((h[("Ali", 902)]["d"], h[("Ali", 902)]["s"], h[("Ali", 902)]["g"]), ("T", 1, 1))  # akıllı: kendi 1 sorusu
        self.assertEqual(h[("Ayşe", 900)]["d"], "M")
        self.assertEqual((h[("Ayşe", 901)]["d"], h[("Ayşe", 901)]["b"]), ("K", 0))
        self.assertEqual(h[("Ayşe", 902)]["d"], "Y")
        self.assertEqual([h[("Can", a)]["d"] for a in (900, 901, 902, 903)], ["Y", "Y", "Y", "B"])

    def test_ozet_ve_dikkat(self):
        d = self.takip()
        oz = d["summary"]
        # sayılan: T=3 (Ali), K=1, Y=4 -> (3 + 0.5) / 8 = %44
        self.assertEqual((oz["tam"], oz["kismi"], oz["yapmadi"], oz["muaf"], oz["bekliyor"]), (3, 1, 4, 1, 3))
        self.assertEqual(oz["oran"], 44)
        self.assertEqual(oz["gec"], 2)  # Ali Ö1 ve Ö2'yi son tarihten sonra ekrandan çözdü
        self.assertEqual(oz["zamaninda"], 50)  # 4 teslimin 2'si zamanında
        ogr = {s["name"].split()[0]: s for s in d["students"]}
        self.assertEqual((ogr["Ali"]["oran"], ogr["Ayşe"]["oran"], ogr["Can"]["oran"]), (100, 25, 0))
        self.assertTrue(ogr["Can"]["son3"])
        # Ayşe'nin oranı düşük ama sayılan ödevi 3'ten az -> listede yok
        self.assertEqual([x["name"].split()[0] for x in d["attention"]], ["Can"])
        self.assertEqual(d["classes"], [{"name": "7-A", "count": 4}])

    def test_baska_ogretmen_kendi_odevini_gorur(self):
        d = self.takip(uid=102)
        self.assertEqual([a["id"] for a in d["assignments"]], [904])

    def test_tarih_filtresi(self):
        r = self.ogretmen().get("/api/teacher/assignments/tracking?class=7-A&from=2026-01-05&to=2026-01-12")
        self.assertEqual([a["id"] for a in r.get_json()["assignments"]], [901, 902])

    def test_duzeltme_ilk_gonderimi_korur(self):
        # Öğretmen Ali'nin ekrandan verdiği yanlış cevabı düzeltir; geç bayrağı kalmalı
        ogr = self.ogretmen()
        r = ogr.post("/api/teacher/assignments/901/answers", json={"entries": [
            {"studentId": 201, "value": "native:503", "answer": "D"}]})
        self.assertEqual(r.get_json()["saved"], 1)
        c = sqlite3.connect(self.tmp_db)
        eb = c.execute("SELECT entered_by FROM assignment_submissions WHERE assignment_id=901 AND student_id=201 "
                       "AND question_bank_id=503").fetchone()[0]
        c.close()
        self.assertEqual(eb, "student")
        h = self.hucreler(self.takip())
        self.assertEqual((h[("Ali", 901)]["g"], h[("Ali", 901)]["b"]), (1, 100))
        # geri al: diğer testler başlangıç durumunu bekliyor
        ogr.post("/api/teacher/assignments/901/answers", json={"entries": [
            {"studentId": 201, "value": "native:503", "answer": "B"}]})

    def test_muaf_ucu(self):
        ogr = self.ogretmen()
        self.assertEqual(ogr.post("/api/teacher/assignments/902/student-status",
                                  json={"studentId": 203, "status": "muaf"}).status_code, 200)
        self.assertEqual(self.hucreler(self.takip())[("Can", 902)]["d"], "M")
        ogr.post("/api/teacher/assignments/902/student-status", json={"studentId": 203, "status": None})
        self.assertEqual(self.hucreler(self.takip())[("Can", 902)]["d"], "Y")
        # geçersiz durum / başka öğretmen
        self.assertEqual(ogr.post("/api/teacher/assignments/902/student-status",
                                  json={"studentId": 203, "status": "tam"}).status_code, 400)
        self.assertEqual(self.ogretmen(102).post("/api/teacher/assignments/902/student-status",
                                                 json={"studentId": 203, "status": "muaf"}).status_code, 403)

    def test_veli_akilli_odev_tamamlandi(self):
        r = self._client(user_id=401, role="parent").get("/api/parent/assignments")
        self.assertEqual(r.status_code, 200, r.get_json())
        by = {a["assignmentId"]: a for a in r.get_json()}
        self.assertEqual((by[902]["totalQuestions"], by[902]["durum"], by[902]["completed"]), (1, "tam", True))
        self.assertTrue(by[901]["gec"])
        self.assertEqual(by[903]["durum"], "bekliyor")

    def test_ogrenci_ozeti(self):
        with self.server.app.app_context():
            db = self.server.get_db()
            st = db.execute("SELECT * FROM students WHERE id = 202").fetchone()
            oz = self.server._student_assignment_summary(db, 202, st)
        # Ayşe (şubedeki TÜM öğretmenlerin ödevleri): Ö0 muaf (sayılmaz), Ö1 kısmi,
        # Ö2 yapmadı, Ö3 bekliyor, Fen yapmadı -> 0.5 / 3 = %17
        self.assertEqual((oz["total"], oz["submitted"], oz["completionRate"]), (4, 1, 17))
        durum = {x["id"]: x["status"] for x in oz["recent"]}
        self.assertEqual((durum[901], durum[902], durum[903]), ("partial", "pending", "pending"))


class KontrolListesiKurali(unittest.TestCase):
    def test_kontrol_durumu(self):
        self.assertEqual(odev_takip.kontrol_durumu("tam", "3 test")["durum"], "tam")
        self.assertEqual(odev_takip.kontrol_durumu("tam", "3 test")["not"], "3 test")
        # işaretlenmemiş: son tarih geçse de "bekliyor" (kontrol edilmedi), orana katılmaz
        d = odev_takip.kontrol_durumu(None)
        self.assertEqual((d["durum"], d["basari"], d["gec"]), ("bekliyor", None, False))
        self.assertEqual(odev_takip.kontrol_durumu("bozuk")["durum"], "bekliyor")
        self.assertEqual(odev_takip.oran(["tam", "kismi", "yapmadi", "bekliyor"]), 50)


class KontrolListesiUclari(unittest.TestCase):
    """Faz 3: soru havuzu dışındaki ödevler (assignment_type='checklist')."""

    @classmethod
    def setUpClass(cls):
        fd, cls.tmp_db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        cls._prev_env = os.environ.get("EDUPUSULA_DB_PATH")
        os.environ["EDUPUSULA_DB_PATH"] = cls.tmp_db
        import server  # noqa: E402
        import soru_havuzu_drive  # noqa: E402
        cls.server = server
        cls.drive = soru_havuzu_drive
        cls._prev_server_db = server.DB_PATH
        server.DB_PATH = cls.tmp_db
        server.init_db()
        cls._prev_get_all = soru_havuzu_drive.get_all_questions
        soru_havuzu_drive.get_all_questions = lambda force_refresh=False: []
        c = sqlite3.connect(cls.tmp_db)
        c.row_factory = sqlite3.Row
        c.execute("INSERT INTO organizations (id, name, slug, status, created_at, updated_at) VALUES (10, 'Test Ortaokulu', 'test', 'active', '2026-09-01', '2026-09-01')")
        for uid, ad in ((101, "mat_ogr"), (102, "fen_ogr")):
            c.execute(
                "INSERT INTO users (id, username, password_hash, role, display_name, class_name, subject, active, organization_id, created_at) "
                "VALUES (?, ?, 'x', 'teacher', ?, '7-A', 'Matematik', 1, 10, '2026-09-01')", (uid, ad, ad))
        for sid, no, ad in ((201, "1", "Ali"), (202, "2", "Ayşe"), (203, "3", "Can")):
            c.execute("INSERT INTO students (id, school_number, first_name, last_name, class_name, organization_id) "
                      "VALUES (?, ?, ?, 'Test', '7-A', 10)", (sid, no, ad))
        c.execute("INSERT INTO users (id, username, password_hash, role, display_name, active, organization_id, student_id, created_at) "
                  "VALUES (301, 'ali', 'x', 'student', 'Ali Test', 1, 10, 201, '2026-09-01')")
        c.execute("INSERT INTO users (id, username, password_hash, role, display_name, active, organization_id, created_at) "
                  "VALUES (401, 'ali_veli', 'x', 'parent', 'Ali Veli', 1, 10, '2026-09-01')")
        c.execute("INSERT INTO parent_students (parent_user_id, student_id) VALUES (401, 201)")
        row = c.execute("SELECT id FROM subjects WHERE lower(name)='matematik' ORDER BY id LIMIT 1").fetchone()
        subj = row[0] if row else c.execute("INSERT INTO subjects (name, code) VALUES ('Matematik', 'TEST_MAT')").lastrowid
        c.execute(
            "INSERT INTO question_bank (id, organization_id, display_code, subject_id, grade_level, image_path, "
            "question_type, correct_answer, status, created_at, updated_at) VALUES (501,10,'N-501',?, '7','x.png','coktan_secmeli','A','published','2026-09-01','2026-09-01')",
            (subj,))
        server._sync_user_roles_and_profiles(c, 10)
        c.commit()
        c.close()

        ogr = cls.ogretmen()
        r = ogr.post("/api/teacher/assignments", json={
            "mode": "checklist", "className": "7-A", "title": "Kitap s.40-45", "dueDate": "2026-01-10",
            "subjectName": "Matematik", "description": "Test 1-3"})
        assert r.status_code == 200, r.get_json()
        cls.aid = r.get_json()["id"]
        r = ogr.post("/api/teacher/assignments", json={
            "mode": "manual", "className": "7-A", "title": "Soru ödevi", "questionValues": ["native:501"]})
        assert r.status_code == 200, r.get_json()
        cls.soru_aid = r.get_json()["id"]

    @classmethod
    def tearDownClass(cls):
        cls.drive.get_all_questions = cls._prev_get_all
        cls.server.DB_PATH = cls._prev_server_db
        if cls._prev_env is None:
            os.environ.pop("EDUPUSULA_DB_PATH", None)
        else:
            os.environ["EDUPUSULA_DB_PATH"] = cls._prev_env
        for ext in ("", "-wal", "-shm"):
            try:
                os.remove(cls.tmp_db + ext)
            except OSError:
                pass

    @classmethod
    def _client(cls, **sess):
        cl = cls.server.app.test_client()
        with cl.session_transaction() as s:
            s.update(sess)
        return cl

    @classmethod
    def ogretmen(cls, uid=101):
        return cls._client(user_id=uid, role="teacher", class_name="7-A", homeroom_class_name="7-A")

    def setUp(self):
        # her test başlangıçta: Ali tam (notlu), Ayşe kısmi, Can işaretlenmemiş
        r = self.ogretmen().post(f"/api/teacher/assignments/{self.aid}/checks", json={"entries": [
            {"studentId": 201, "status": "tam", "note": "Hepsi yapılmış"},
            {"studentId": 202, "status": "kismi", "note": "Test 3 eksik"},
            {"studentId": 203, "status": None}]})
        self.assertEqual(r.status_code, 200, r.get_json())

    def test_olusturma(self):
        c = sqlite3.connect(self.tmp_db)
        tip, recipe = c.execute("SELECT assignment_type, recipe_json FROM assignments WHERE id=?", (self.aid,)).fetchone()
        n = c.execute("SELECT COUNT(*) FROM assignment_questions WHERE assignment_id=?", (self.aid,)).fetchone()[0]
        c.close()
        self.assertEqual((tip, n), ("checklist", 0))
        self.assertIn("Matematik", recipe)
        lst = {a["id"]: a for a in self.ogretmen().get("/api/teacher/assignments").get_json()}
        self.assertEqual((lst[self.aid]["submittedStudents"], lst[self.aid]["recipe"], lst[self.aid]["subjectName"]),
                         (2, None, "Matematik"))

    def test_cizelge(self):
        d = self.ogretmen().get("/api/teacher/assignments/tracking?class=7-A").get_json()
        ai = [a["id"] for a in d["assignments"]].index(self.aid)
        a = d["assignments"][ai]
        self.assertEqual((a["type"], a["subject"], a["kontrolBekleyen"]), ("checklist", "Matematik", 1))
        hucre = {s["name"].split()[0]: s["cells"][ai] for s in d["students"]}
        self.assertEqual((hucre["Ali"]["d"], hucre["Ali"]["n"]), ("T", "Hepsi yapılmış"))
        self.assertEqual((hucre["Ayşe"]["d"], hucre["Can"]["d"]), ("K", "B"))
        # kontrol listesi başarı/zamanında oranına girmez; oran = (1 + 0.5) / 2
        self.assertEqual(a["oran"], 75)
        self.assertIsNone(a["basari"])
        self.assertIsNone(a["zamaninda"])

    def test_gecersiz_ve_yetki(self):
        ogr = self.ogretmen()
        r = ogr.post(f"/api/teacher/assignments/{self.aid}/checks", json={"entries": [
            {"studentId": 201, "status": "yapmadi"}, {"studentId": 202, "status": "gec"}]})
        self.assertEqual(r.status_code, 400)
        # hepsi ya da hiçbiri: Ali hâlâ tam
        d = ogr.get(f"/api/teacher/assignments/{self.aid}/results").get_json()
        self.assertEqual(d["checks"]["201"]["status"], "tam")
        self.assertEqual(d["assignment"]["type"], "checklist")
        # soru ödevinde yalnızca muaf işaretlenebilir
        self.assertEqual(ogr.post(f"/api/teacher/assignments/{self.soru_aid}/student-status",
                                  json={"studentId": 201, "status": "tam"}).status_code, 400)
        self.assertEqual(self.ogretmen(102).post(f"/api/teacher/assignments/{self.aid}/checks",
                                                 json={"entries": [{"studentId": 201, "status": "yapmadi"}]}).status_code, 403)
        self.assertEqual(ogr.post(f"/api/teacher/assignments/{self.aid}/checks",
                                  json={"entries": [{"studentId": 999, "status": "tam"}]}).status_code, 404)

    def test_tekli_uc_notu_korur(self):
        ogr = self.ogretmen()
        ogr.post(f"/api/teacher/assignments/{self.aid}/student-status",
                 json={"studentId": 202, "status": "tam", "note": "Test 3 eksik"})
        d = ogr.get(f"/api/teacher/assignments/{self.aid}/results").get_json()
        self.assertEqual(d["checks"]["202"], {"status": "tam", "note": "Test 3 eksik"})

    def test_ogrenci_ve_veli(self):
        st = self._client(user_id=301, role="student", student_id=201)
        lst = {a["id"]: a for a in st.get("/api/student/assignments").get_json()}
        self.assertEqual((lst[self.aid]["type"], lst[self.aid]["durum"], lst[self.aid]["completed"]), ("checklist", "tam", True))
        det = st.get(f"/api/student/assignments/{self.aid}").get_json()
        self.assertEqual(det["kontrol"], {"durum": "tam", "not": "Hepsi yapılmış"})
        self.assertEqual(det["questions"], [])
        # ekrandan cevap gönderilemez
        r = st.post(f"/api/student/assignments/{self.aid}/submit", json={"answers": [
            {"questionBankId": 501, "driveReferansId": None, "answer": "A"}]})
        self.assertEqual(r.get_json().get("saved", 0), 0)
        veli = {a["assignmentId"]: a for a in self._client(user_id=401, role="parent").get("/api/parent/assignments").get_json()}
        self.assertEqual(veli[self.aid]["durum"], "tam")

    def test_sinif_ozeti_ve_ogrenci_ozeti(self):
        r = self.ogretmen().get("/api/teacher/homeroom/overview?class_name=7-A")
        self.assertEqual(r.status_code, 200, r.get_json())
        yapilan = {s["name"].split()[0]: s["assignmentsSubmitted"] for s in r.get_json()["students"]}
        # kontrol listesi tam/kısmi sayılır; soru ödevini kimse yapmadı
        self.assertEqual((yapilan["Ali"], yapilan["Ayşe"], yapilan["Can"]), (1, 1, 0))
        with self.server.app.app_context():
            db = self.server.get_db()
            st = db.execute("SELECT * FROM students WHERE id = 202").fetchone()
            oz = self.server._student_assignment_summary(db, 202, st)
        self.assertEqual(oz["submitted"], 1)
        self.assertEqual({x["id"]: x["status"] for x in oz["recent"]}[self.aid], "partial")

    # ---- Faz 4: veli özeti, karne, kokpit ödev uyumu
    def _gecmis_odevler(self):
        """7-A'ya son günü geçmiş iki kontrol listesi ödevi ekler; temizleyiciyi döner."""
        c = sqlite3.connect(self.tmp_db)
        for aid in (951, 952):
            c.execute("INSERT INTO assignments (id, organization_id, teacher_id, class_name, title, due_date, status, "
                      "assignment_type, created_at, updated_at) VALUES (?,10,101,'7-A',?, '2026-02-01','active','checklist',"
                      "'2026-01-20','2026-01-20')", (aid, f"Geçmiş {aid}"))
        for aid, sid, d in ((951, 201, "yapmadi"), (951, 202, "yapmadi"), (951, 203, "kismi"),
                            (952, 201, "yapmadi"), (952, 202, "tam"), (952, 203, "yapmadi")):
            c.execute("INSERT INTO assignment_student_status (assignment_id, student_id, status, updated_by, updated_at) "
                      "VALUES (?,?,?,101,'2026-02-02')", (aid, sid, d))
        c.commit()
        c.close()

        def temizle():
            c2 = sqlite3.connect(self.tmp_db)
            c2.execute("DELETE FROM assignment_student_status WHERE assignment_id IN (951, 952)")
            c2.execute("DELETE FROM assignments WHERE id IN (951, 952)")
            c2.commit()
            c2.close()
        return temizle

    def test_veli_ozet(self):
        d = self._client(user_id=401, role="parent").get("/api/parent/assignments?ozet=1").get_json()
        oz = d["ozet"]["201"]
        # kontrol listesi tam; soru ödevinin süresi sürüyor (bekliyor, orana girmez)
        self.assertEqual((oz["oran"], oz["tam"], oz["bekliyor"], oz["toplam"]), (100, 1, 1, 2))
        a = {x["assignmentId"]: x for x in d["odevler"]}[self.aid]
        self.assertEqual((a["type"], a["note"], a["subject"], a["durum"]), ("checklist", "Hepsi yapılmış", "Matematik", "tam"))
        # eski istemciler için düz liste
        self.assertIsInstance(self._client(user_id=401, role="parent").get("/api/parent/assignments").get_json(), list)

    def test_karne_odev_satirlari(self):
        with self.server.app.app_context():
            k = self.server._build_karne(self.server.get_db(), 10, 201)
        self.assertIsNotNone(k)
        ozet = dict((r[0], r[1]) for r in k["sections"][0]["rows"])
        self.assertEqual(ozet["Ödev yapma oranı %"], 100)
        odev = next(s for s in k["sections"] if s["heading"] == "📝 Ödevler")
        satir = next(r for r in odev["rows"] if r[1] == "Kitap s.40-45")
        self.assertEqual(satir, ["10.01.2026", "Kitap s.40-45", "Matematik", "Tam", "-", "Hepsi yapılmış"])

    def test_sube_uyumu_ve_kokpit_uyarisi(self):
        import kokpit
        import kokpit_hesap as K
        temizle = self._gecmis_odevler()
        try:
            with self.server.app.app_context():
                db = self.server.get_db()
                u = odev_takip.sube_uyumlari(db, 10, ["7-A"], "2025-09-01", "2026-08-31")["7-A"]
                # Ali T,Y,Y · Ayşe K,Y,T · Can (kontrol edilmedi),K,Y -> (2 + 2/2) / 8
                self.assertEqual((u["odev"], u["sayilan"], u["tam"], u["kismi"], u["yapmadi"], u["oran"]),
                                 (3, 8, 2, 2, 4, 38))
                self.assertEqual(u["ogrenciOranlari"], [33, 50, 25])
                veri = {"kayitli": [{"class_name": "7-A"}]}
                donem = {"secili": {"bas": "2025-09-01", "bit": "2026-08-31", "etiket": "Tüm dönem"}}
                ayar = K.ayarlari_birlestir({})
                # 8 hücre: en az 10 hücre kuralı yüzünden uyarı yok
                self.assertEqual(kokpit._odev_uyarilari(db, 10, veri, donem, ayar, "tum"), [])
                eski = K.ODEV_UYARI_EN_AZ_HUCRE
                K.ODEV_UYARI_EN_AZ_HUCRE = 5
                try:
                    uy = kokpit._odev_uyarilari(db, 10, veri, donem, ayar, "tum")
                    self.assertEqual(len(uy), 1)
                    self.assertEqual((uy[0]["kod"], uy[0]["hedef"], uy[0]["veri"]["dusukOgrenci"], uy[0]["aksiyon"]["tur"]),
                                     ("ODEV_UYUM_DUSUK", {"sube": "7-A"}, 3, "ogretmen_bildirim"))
                    self.assertIn("%38", uy[0]["baslik"])
                    # eşik ayarı: %30 eşikte şube eşiğin üstünde
                    self.assertEqual(kokpit._odev_uyarilari(db, 10, veri, donem, K.ayarlari_birlestir({"odevUyumEsigi": 30}), "tum"), [])
                    # dönem dışı (ödevlerin son günü aralıkta değil)
                    self.assertEqual(kokpit._odev_uyarilari(db, 10, veri, {"secili": {"bas": "2026-09-01", "bit": "2027-08-31"}}, ayar, "tum"), [])
                finally:
                    K.ODEV_UYARI_EN_AZ_HUCRE = eski
        finally:
            temizle()


class KokpitOdevUyarisiKurali(unittest.TestCase):
    def test_kural(self):
        import kokpit_hesap as K
        ayar = K.ayarlari_birlestir({})
        temel = {"oran": 45, "odev": 4, "sayilan": 60, "tam": 20, "kismi": 14, "yapmadi": 26,
                 "ogrenciOranlari": [10, 50, 70, None]}
        uy = K.odev_uyarilari({"8-B": temel, "8-A": dict(temel, oran=75), "8-C": dict(temel, odev=1)}, ayar, "2026-12", "Aralık")
        self.assertEqual([u["hedef"]["sube"] for u in uy], ["8-B"])
        self.assertEqual(uy[0]["anahtar"], "ODEV_UYUM_DUSUK:8-B:2026-12")
        self.assertEqual(uy[0]["veri"]["dusukOgrenci"], 2)
        self.assertTrue(uy[0]["detay"].startswith("Aralık: 4 ödevde"))
        # sıralama: deneme uyarılarından sonra, katılımdan önce
        sirali = K.uyari_sirala([{"kod": "KATILIM_DUSUK", "etki": 50}, uy[0], {"kod": "SUBE_ACIK", "etki": 1}])
        self.assertEqual([u["kod"] for u in sirali], ["SUBE_ACIK", "ODEV_UYUM_DUSUK", "KATILIM_DUSUK"])
        self.assertIn("odevUyumEsigi", K.VARSAYILAN_AYARLAR)


if __name__ == "__main__":
    unittest.main()
