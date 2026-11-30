"""Öğretmen ödev verme akışı testleri (geçici SQLite, gerçek veritabanına dokunmaz):
- Otomatik mod yalnızca şubenin sınıf düzeyindeki soruları seçer (native + Drive)
- Drive soruları onaylı listede ders kimliği (subjectId) ve sınıf düzeyiyle gelir
- Manuel modda tekrarlanan soru bir kez eklenir
- Gönderilen cevap kilitlenir, yeniden gönderimle değiştirilemez
- "A)", "a", "A şıkkı" gibi yazımlar doğru harfle eşleşir
- AI ile Hazırla zorluk adetlerine ve sınıf düzeyine uyar; önizlenen set aynen yayınlanır
"""
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DRIVE_SORULARI = [
    {"soru_id": "d7-1", "display_id": "MAT-7-000001", "durum": "Aktif", "sinif_duzeyi": "7", "ders": "Matematik",
     "konu_adi": "Tam Sayılar", "zorluk_derecesi": "Kolay", "soru_turu": "Coktan Secmeli", "dogru_cevap": "B",
     "drive_file_id": "https://gorsel.edupusula.xyz/questions/7/MAT/MAT-7-000001.webp"},
    {"soru_id": "d7-2", "display_id": "MAT-7-000002", "durum": "Aktif", "sinif_duzeyi": "7", "ders": "Matematik",
     "konu_adi": "Tam Sayılar", "zorluk_derecesi": "Kolay", "soru_turu": "Coktan Secmeli", "dogru_cevap": "C) -11",
     "drive_file_id": "drivefile0000002"},
    {"soru_id": "d8-1", "display_id": "MAT-8-000001", "durum": "Aktif", "sinif_duzeyi": "8", "ders": "Matematik",
     "konu_adi": "Üslü İfadeler", "zorluk_derecesi": "Kolay", "soru_turu": "Coktan Secmeli", "dogru_cevap": "A",
     "drive_file_id": "drivefile0000003"},
    {"soru_id": "d7-pasif", "display_id": "MAT-7-000003", "durum": "Pasif", "sinif_duzeyi": "7", "ders": "Matematik",
     "konu_adi": "Tam Sayılar", "zorluk_derecesi": "Kolay", "soru_turu": "Coktan Secmeli", "dogru_cevap": "A",
     "drive_file_id": "drivefile0000004"},
]


class OdevAkisiTestleri(unittest.TestCase):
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
        cls._prev_status = soru_havuzu_drive.get_status
        soru_havuzu_drive.get_all_questions = lambda force_refresh=False: [dict(d) for d in DRIVE_SORULARI]
        soru_havuzu_drive.get_status = lambda: {"configured": True, "last_fetch_at": 1, "last_error": None, "has_data": True}

        c = sqlite3.connect(cls.tmp_db)
        c.row_factory = sqlite3.Row
        c.execute("INSERT INTO organizations (id, name, slug, status, created_at, updated_at) VALUES (10, 'Test Ortaokulu', 'test', 'active', '2026-09-01', '2026-09-01')")
        c.execute(
            "INSERT INTO users (id, username, password_hash, role, display_name, class_name, subject, active, organization_id, created_at) "
            "VALUES (101, 'mat_ogr', 'x', 'teacher', 'Zeynep Öğretmen', '7-A', 'Matematik', 1, 10, '2026-09-01')"
        )
        c.execute("INSERT INTO students (id, school_number, first_name, last_name, class_name, organization_id) VALUES (201, '1', 'Ali', 'Kaya', '7-A', 10)")
        c.execute(
            "INSERT INTO users (id, username, password_hash, role, display_name, active, organization_id, student_id, created_at) "
            "VALUES (301, 'ali', 'x', 'student', 'Ali Kaya', 1, 10, 201, '2026-09-01')"
        )
        sid = c.execute("SELECT id FROM subjects WHERE lower(name)='matematik' ORDER BY id LIMIT 1").fetchone()
        if sid:
            cls.subject_id = sid[0]
        else:
            cur = c.execute("INSERT INTO subjects (name, code) VALUES ('Matematik', 'TEST_MAT')")
            cls.subject_id = cur.lastrowid
        now = "2026-09-01T00:00:00"
        for qid, grade, kod, cevap in ((501, "7", "N7-1", "A"), (502, "8", "N8-1", "B"), (503, None, "NX-1", "D")):
            c.execute(
                "INSERT INTO question_bank (id, organization_id, display_code, subject_id, grade_level, image_path, "
                "question_type, correct_answer, status, created_at, updated_at) VALUES (?,10,?,?,?,'x.png','coktan_secmeli',?,'published',?,?)",
                (qid, kod, cls.subject_id, grade, cevap, now, now),
            )
        server._sync_user_roles_and_profiles(c, 10)
        c.commit()
        c.close()

    @classmethod
    def tearDownClass(cls):
        cls.drive.get_all_questions = cls._prev_get_all
        cls.drive.get_status = cls._prev_status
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

    def ogretmen(self):
        cl = self.server.app.test_client()
        with cl.session_transaction() as s:
            s["user_id"] = 101
            s["role"] = "teacher"
            s["class_name"] = "7-A"
            s["homeroom_class_name"] = None
        return cl

    def ogrenci(self):
        cl = self.server.app.test_client()
        with cl.session_transaction() as s:
            s["user_id"] = 301
            s["role"] = "student"
            s["student_id"] = 201
        return cl

    def _odev_sorulari(self, assignment_id):
        c = sqlite3.connect(self.tmp_db)
        rows = c.execute(
            "SELECT question_bank_id, drive_soru_referans_id FROM assignment_questions WHERE assignment_id=? ORDER BY order_index",
            (assignment_id,),
        ).fetchall()
        c.close()
        return rows

    def test_cevap_karsilastirma(self):
        esit = self.server._cevap_esit
        self.assertTrue(esit("A", "A"))
        self.assertTrue(esit("a", "A"))
        self.assertTrue(esit("A)", "A"))
        self.assertTrue(esit("(c)", "C) -11"))
        self.assertTrue(esit("B şıkkı", "B"))
        self.assertFalse(esit("B", "A"))
        self.assertFalse(esit("", "A"))
        self.assertTrue(esit("12", "12"))
        self.assertFalse(esit("a+b", "a"))
        self.assertEqual(self.server._class_grade("7-A"), "7")
        self.assertEqual(self.server._class_grade("8/B"), "8")
        self.assertEqual(self.server._class_grade("Hazırlık"), None)

    def test_onayli_liste_drive_ders_ve_sinif(self):
        r = self.ogretmen().get("/api/teacher/question-bank/approved")
        self.assertEqual(r.status_code, 200)
        items = r.get_json()
        drive = {i["driveReferansId"]: i for i in items if i["kaynak"] == "drive_havuzu"}
        self.assertNotIn("d7-pasif", drive)
        self.assertEqual(drive["d7-1"]["subjectId"], self.subject_id)
        self.assertEqual(drive["d7-1"]["gradeLevel"], "7")
        native = {i["id"]: i for i in items if i["kaynak"] == "native_db"}
        self.assertEqual(native[502]["gradeLevel"], "8")

    def test_otomatik_mod_sinif_filtresi(self):
        r = self.ogretmen().post("/api/teacher/assignments", json={
            "mode": "auto", "className": "7-A", "title": "Oto", "subjectId": self.subject_id, "questionCount": 50,
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        rows = self._odev_sorulari(r.get_json()["id"])
        native = {q for q, _ in rows if q}
        drive = {d for _, d in rows if d}
        self.assertEqual(native, {501, 503})  # 8. sınıf sorusu (502) yok, sınıfı bilinmeyen (503) var
        self.assertEqual(drive, {"d7-1", "d7-2"})  # 8. sınıf ve Pasif Drive soruları yok

    def test_manuel_mod_tekrari_ayiklar(self):
        r = self.ogretmen().post("/api/teacher/assignments", json={
            "mode": "manual", "className": "7-A", "title": "Manuel",
            "questionIds": [501, 501], "driveQuestionIds": ["d7-1", "d7-1"],
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(len(self._odev_sorulari(r.get_json()["id"])), 2)

    def test_gonderilen_cevap_kilitlenir(self):
        r = self.ogretmen().post("/api/teacher/assignments", json={
            "mode": "manual", "className": "7-A", "title": "Kilit",
            "questionIds": [501], "driveQuestionIds": ["d7-1", "d7-2"],
        })
        aid = r.get_json()["id"]
        st = self.ogrenci()
        # İlk gönderim: native yanlış (B), drive d7-1 yanlış (A); d7-2 boş bırakıldı
        r1 = st.post(f"/api/student/assignments/{aid}/submit", json={"answers": [
            {"questionBankId": 501, "driveReferansId": None, "answer": "B"},
            {"questionBankId": None, "driveReferansId": "d7-1", "answer": "A"},
        ]})
        self.assertEqual(r1.status_code, 200, r1.get_json())
        self.assertEqual(r1.get_json()["saved"], 2)
        # Yeniden gönderim: doğru şıklarla değiştirmeye çalışır + boş kalanı "c)" ile cevaplar
        r2 = st.post(f"/api/student/assignments/{aid}/submit", json={"answers": [
            {"questionBankId": 501, "driveReferansId": None, "answer": "A"},
            {"questionBankId": None, "driveReferansId": "d7-1", "answer": "B"},
            {"questionBankId": None, "driveReferansId": "d7-2", "answer": "c)"},
        ]})
        self.assertEqual(r2.get_json()["saved"], 1)
        self.assertEqual(r2.get_json()["locked"], 2)

        detail = st.get(f"/api/student/assignments/{aid}").get_json()
        by_key = {(q["questionBankId"], q["driveReferansId"]): q for q in detail["questions"]}
        self.assertEqual(by_key[(501, None)]["myAnswer"], "B")
        self.assertFalse(by_key[(501, None)]["isCorrect"])
        self.assertEqual(by_key[(None, "d7-1")]["myAnswer"], "A")
        # Soru Merkezi'nin yazdığı bulut (R2) adresi olduğu gibi, eski Drive kimliği proxy üzerinden
        self.assertEqual(by_key[(None, "d7-1")]["imageUrl"], "https://gorsel.edupusula.xyz/questions/7/MAT/MAT-7-000001.webp")
        self.assertEqual(by_key[(None, "d7-2")]["imageUrl"], "/api/drive-havuzu/image/drivefile0000002")
        self.assertTrue(by_key[(None, "d7-2")]["isCorrect"])

        res = self.ogretmen().get(f"/api/teacher/assignments/{aid}/results").get_json()
        ali = res["students"][0]
        self.assertEqual((ali["correctCount"], ali["totalQuestions"]), (1, 3))

    def test_havuz_kart_alanlari(self):
        items = self.ogretmen().get("/api/teacher/question-bank/approved").get_json()
        by_val = {i["value"]: i for i in items}
        self.assertEqual(by_val["drive:d7-1"]["difficulty"], "kolay")
        self.assertEqual(by_val["drive:d7-1"]["imageUrl"], "https://gorsel.edupusula.xyz/questions/7/MAT/MAT-7-000001.webp")
        self.assertEqual(by_val["native:501"]["imageUrl"], "/api/teacher/question-image/501")

    def test_ai_ile_hazirla_zorluk_dagilimi(self):
        r = self.ogretmen().post("/api/teacher/ai/generate-assignment", json={
            "className": "7-A", "subjectName": "Matematik", "counts": {"kolay": 2, "orta": 1, "zor": 1},
            "skipUsed": False,
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        data = r.get_json()
        values = {s["value"] for s in data["selected"]}
        # 2 kolay Drive sorusu + zorluğu bilinmeyen 7. sınıf native sorusu orta yerine;
        # 8. sınıf (502) ve sınıfı belirsiz (503) soru seçilmez, zor eksik kalır.
        self.assertEqual(values, {"drive:d7-1", "drive:d7-2", "native:501"})
        self.assertEqual(data["missing"], {"zor": 1})
        r2 = self.ogretmen().post("/api/teacher/ai/generate-assignment", json={
            "className": "7-A", "subjectName": "Matematik", "counts": {"orta": 5},
            "skipUsed": False, "includeUnknownGrade": True,
        })
        self.assertIn("native:503", {s["value"] for s in r2.get_json()["selected"]})

    def test_onizleme_ve_aynen_yayinlama(self):
        cl = self.ogretmen()
        r = cl.post("/api/teacher/assignments/preview", json={
            "mode": "auto", "className": "7-A", "subjectId": self.subject_id, "questionCount": 2,
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(len(r.get_json()["shared"]), 2)
        r = cl.post("/api/teacher/assignments", json={
            "mode": "auto", "className": "7-A", "title": "Önizlenen", "subjectId": self.subject_id,
            "questionCount": 2, "questionValues": ["drive:d7-2", "native:501"],
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self._odev_sorulari(r.get_json()["id"]), [(None, "d7-2"), (501, None)])
        r = cl.post("/api/teacher/assignments/preview", json={
            "mode": "smart", "className": "7-A", "subjectId": self.subject_id, "questionCount": 2,
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        st = r.get_json()["students"]
        self.assertEqual(st[0]["id"], 201)
        r = cl.post("/api/teacher/assignments", json={
            "mode": "smart", "className": "7-A", "title": "Akıllı", "subjectId": self.subject_id,
            "questionCount": 2, "smartSets": {"201": ["native:501"]},
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self._odev_sorulari(r.get_json()["id"]), [(501, None)])


if __name__ == "__main__":
    unittest.main()
