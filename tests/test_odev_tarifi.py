"""Ödev tarifi testleri (geçici SQLite, gerçek veritabanına dokunmaz):
- Tarif doğrulama: ders ve en az bir soru zorunlu, sayılar 0-50 arasına çekilir
- Seçim kazanım/konu kapsamına ve kolay/orta/zor adetlerine uyar, kolaydan zora sıralanır
- "esit" yayılım soruları seçilen kazanımlara eşit dağıtır, "zayif" zayıf kazanımı öne alır
- Bir zorlukta soru yetmezse yakın zorluktan tamamlanır (fill=komsu) ya da eksik raporlanır
- Şubeye daha önce verilen sorular atlanır
- Önizleme tarif raporu döner; tarif ödevle saklanır; kayıtlı tarifler eklenir/güncellenir/silinir
- Yazdırma verisi okul adını, soru sırasını, doğru cevabı ve kişiye özel setleri taşır
"""
import os
import random
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _soru(sid, kaz, zorluk, sinif="7", konu="Tam Sayılar"):
    return {"soru_id": sid, "display_id": sid.upper(), "durum": "Aktif", "sinif_duzeyi": sinif,
            "ders": "Matematik", "konu_adi": konu, "kazanim_kodu": kaz, "kazanim_adi": f"{kaz} adı",
            "zorluk_derecesi": zorluk, "soru_turu": "Coktan Secmeli", "dogru_cevap": "A",
            "drive_file_id": f"file-{sid}"}


DRIVE_SORULARI = (
    [_soru(f"k1-kolay-{i}", "M.7.1.1", "Kolay") for i in range(4)]
    + [_soru(f"k1-orta-{i}", "M.7.1.1", "Orta") for i in range(3)]
    + [_soru("k1-zor-0", "M.7.1.1", "Zor")]
    + [_soru(f"k2-kolay-{i}", "M.7.1.2", "Kolay") for i in range(4)]
    + [_soru(f"k3-orta-{i}", "M.7.2.1", "Orta", konu="Kesirler") for i in range(2)]
    + [_soru("k8-kolay-0", "M.8.1.1", "Kolay", sinif="8", konu="Üslü İfadeler")]
)


def _havuz(values):
    """_recipe_select için sentetik havuz öğeleri: (value, kazanım, zorluk)."""
    return [{"value": v, "kazanimKodu": k, "difficulty": d, "subjectName": "Matematik",
             "gradeLevel": "7", "topicName": "T"} for v, k, d in values]


class TarifSecimTestleri(unittest.TestCase):
    """Saf seçim fonksiyonu - veritabanı yok."""

    @classmethod
    def setUpClass(cls):
        import server  # noqa: E402
        cls.s = server

    def tarif(self, **kw):
        raw = {"subjectName": "Matematik", "counts": {"kolay": 0, "orta": 0, "zor": 0}, "skipUsed": True}
        raw.update(kw)
        recipe, err = self.s._parse_recipe(raw)
        self.assertIsNone(err)
        return recipe

    def test_tarif_dogrulama(self):
        self.assertEqual(self.s._parse_recipe({"counts": {"kolay": 2}})[1], "Ders seçin.")
        self.assertEqual(self.s._parse_recipe({"subjectName": "Matematik", "counts": {}})[1], "En az bir soru sayısı girin.")
        r, _ = self.s._parse_recipe({"subjectName": "Matematik", "counts": {"kolay": 99, "orta": "x", "zor": -3},
                                     "spread": "bilinmeyen", "fill": "?"})
        self.assertEqual(r["counts"], {"kolay": 50, "orta": 0, "zor": 0})
        self.assertEqual((r["spread"], r["fill"], r["skipUsed"]), ("esit", "komsu", True))

    def test_kapsam_kazanim_ve_sinif(self):
        pool = _havuz([("a", "K1", "kolay"), ("b", "K2", "kolay"), ("c", "K1", "orta")])
        pool.append({"value": "d", "kazanimKodu": "K1", "difficulty": "kolay", "subjectName": "Matematik", "gradeLevel": "8"})
        pool.append({"value": "e", "kazanimKodu": "K1", "difficulty": "kolay", "subjectName": "Türkçe", "gradeLevel": "7"})
        scope = self.s._recipe_scope(pool, self.tarif(kazanimlar=["K1"], counts={"kolay": 1}), "7")
        self.assertEqual({q["value"] for q in scope}, {"a", "c"})

    def test_adetler_ve_siralama(self):
        pool = _havuz([(f"z{i}", "K1", "zor") for i in range(3)] + [(f"k{i}", "K1", "kolay") for i in range(5)]
                      + [(f"o{i}", "K1", "orta") for i in range(5)])
        res = self.s._recipe_select(pool, self.tarif(counts={"kolay": 4, "orta": 4, "zor": 2}), rng=random.Random(1))
        diffs = [s["difficulty"] for s in res["selected"]]
        self.assertEqual(diffs, ["kolay"] * 4 + ["orta"] * 4 + ["zor"] * 2)
        self.assertEqual(res["missing"], {})

    def test_esit_yayilim(self):
        pool = _havuz([(f"a{i}", "K1", "kolay") for i in range(10)] + [(f"b{i}", "K2", "kolay") for i in range(2)])
        res = self.s._recipe_select(pool, self.tarif(counts={"kolay": 4}, spread="esit"), rng=random.Random(3))
        kaz = [s["kazanimKodu"] for s in res["selected"]]
        self.assertEqual((kaz.count("K1"), kaz.count("K2")), (2, 2))

    def test_zayif_kazanim_once(self):
        pool = _havuz([(f"a{i}", "K1", "orta") for i in range(5)] + [(f"b{i}", "K2.3", "orta") for i in range(3)])
        weak = [{"kod": "K2", "ad": "Zayıf", "dogruYuzde": 40.0}]
        res = self.s._recipe_select(pool, self.tarif(counts={"orta": 4}, spread="zayif"), weak, rng=random.Random(2))
        kaz = [s["kazanimKodu"] for s in res["selected"]]
        self.assertEqual(kaz.count("K2.3"), 3)  # alt kodu da zayıf sayılır, hepsi önce alınır
        self.assertTrue(res["selected"][0]["reason"].startswith("Zayıf kazanım: K2"))

    def test_yakin_zorluktan_tamamlama(self):
        pool = _havuz([("z0", "K1", "zor"), ("o0", "K1", "orta"), ("o1", "K1", "orta"), ("k0", "K1", "kolay"),
                       ("x0", "K1", None)])
        res = self.s._recipe_select(pool, self.tarif(counts={"zor": 3}), rng=random.Random(1))
        self.assertEqual([s["difficulty"] for s in res["selected"]], ["zor", "orta", "orta"])
        self.assertEqual([s["filledFor"] for s in res["selected"]], [None, "zor", "zor"])
        self.assertEqual(res["missing"], {})
        res = self.s._recipe_select(pool, self.tarif(counts={"zor": 3}, fill="yok"), rng=random.Random(1))
        self.assertEqual(len(res["selected"]), 1)
        self.assertEqual(res["missing"], {"zor": 2})

    def test_onceki_sorular_atlanir(self):
        pool = _havuz([("a", "K1", "kolay"), ("b", "K1", "kolay"), ("c", "K1", "kolay")])
        res = self.s._recipe_select(pool, self.tarif(counts={"kolay": 3}, fill="yok"), used={"a"}, rng=random.Random(1))
        self.assertEqual({s["value"] for s in res["selected"]}, {"b", "c"})
        self.assertEqual((res["missing"], res["skippedUsed"]), ({"kolay": 1}, 1))
        res = self.s._recipe_select(pool, self.tarif(counts={"kolay": 3}, skipUsed=False), used={"a"}, rng=random.Random(1))
        self.assertEqual(len(res["selected"]), 3)


class TarifUcTestleri(unittest.TestCase):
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
        for sid, ad in ((201, "Ali"), (202, "Ayşe")):
            c.execute("INSERT INTO students (id, school_number, first_name, last_name, class_name, organization_id) "
                      "VALUES (?, ?, ?, 'Kaya', '7-A', 10)", (sid, str(sid), ad))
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

    TARIF = {"subjectName": "Matematik", "kazanimlar": ["M.7.1.1"], "counts": {"kolay": 2, "orta": 2, "zor": 2},
             "spread": "esit", "skipUsed": False}

    def test_onizleme_tarif_raporu_ve_saklama(self):
        cl = self.ogretmen()
        r = cl.post("/api/teacher/assignments/preview", json={"mode": "auto", "className": "7-A", "recipe": self.TARIF})
        self.assertEqual(r.status_code, 200, r.get_json())
        data = r.get_json()
        self.assertEqual(len(data["shared"]), 6)
        self.assertTrue(all(v.startswith("drive:k1-") for v in data["shared"]))  # yalnız seçilen kazanım
        rep = data["recipeReport"]
        self.assertEqual(rep["shared"]["missing"], {})
        self.assertEqual(sum(1 for s in rep["shared"]["selected"] if s["filledFor"] == "zor"), 1)  # 1 zor var, 1'i ortadan

        r = cl.post("/api/teacher/assignments", json={
            "mode": "auto", "className": "7-A", "title": "Tarifli", "recipe": self.TARIF,
            "questionValues": data["shared"],
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        liste = cl.get("/api/teacher/assignments").get_json()
        odev = next(a for a in liste if a["id"] == r.get_json()["id"])
        self.assertEqual(odev["recipe"]["kazanimlar"], ["M.7.1.1"])
        self.assertEqual(odev["recipe"]["counts"], {"kolay": 2, "orta": 2, "zor": 2})

    def test_tarifle_dogrudan_yayin_ve_sinif_duzeyi(self):
        tarif = {"subjectName": "Matematik", "counts": {"kolay": 20}, "fill": "yok", "skipUsed": False}
        r = self.ogretmen().post("/api/teacher/assignments", json={
            "mode": "auto", "className": "7-A", "title": "Tüm kolaylar", "recipe": tarif,
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        c = sqlite3.connect(self.tmp_db)
        refs = [x[0] for x in c.execute("SELECT drive_soru_referans_id FROM assignment_questions WHERE assignment_id=?",
                                        (r.get_json()["id"],)).fetchall()]
        c.close()
        self.assertEqual(len(refs), 8)  # 7. sınıfın 8 kolay sorusu; 8. sınıf sorusu gelmez
        self.assertNotIn("k8-kolay-0", refs)

    def test_akilli_mod_ogrenci_basina_set(self):
        r = self.ogretmen().post("/api/teacher/assignments/preview", json={
            "mode": "smart", "className": "7-A",
            "recipe": {"subjectName": "Matematik", "counts": {"kolay": 2, "orta": 1}, "skipUsed": False},
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        data = r.get_json()
        self.assertEqual(sorted(s["id"] for s in data["students"]), [201, 202])
        self.assertTrue(all(len(s["values"]) == 3 for s in data["students"]))
        self.assertEqual(len(data["recipeReport"]["students"]), 2)

    def test_ai_uc_tarifi_kullanir(self):
        r = self.ogretmen().post("/api/teacher/ai/generate-assignment", json={
            "className": "7-A",
            "recipe": {"subjectName": "Matematik", "kazanimlar": ["M.7.2.1"], "counts": {"orta": 3}, "fill": "yok",
                       "skipUsed": False},
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        data = r.get_json()
        self.assertEqual({s["value"] for s in data["selected"]}, {"drive:k3-orta-0", "drive:k3-orta-1"})
        self.assertEqual(data["missing"], {"orta": 1})
        self.assertEqual(data["recipe"]["kazanimlar"], ["M.7.2.1"])

    def test_kayitli_tarifler(self):
        cl = self.ogretmen()
        self.assertEqual(cl.post("/api/teacher/assignment-recipes", json={"name": "", "recipe": self.TARIF}).status_code, 400)
        r = cl.post("/api/teacher/assignment-recipes", json={"name": "Haftalık", "recipe": self.TARIF})
        self.assertEqual(r.status_code, 200, r.get_json())
        rid = r.get_json()["id"]
        yeni = dict(self.TARIF, counts={"kolay": 5})
        r2 = cl.post("/api/teacher/assignment-recipes", json={"name": "Haftalık", "recipe": yeni})
        self.assertEqual(r2.get_json()["id"], rid)  # aynı ad: üzerine yazar
        liste = cl.get("/api/teacher/assignment-recipes").get_json()
        self.assertEqual([(x["name"], x["recipe"]["counts"]["kolay"]) for x in liste], [("Haftalık", 5)])
        self.assertEqual(cl.delete(f"/api/teacher/assignment-recipes/{rid}").status_code, 200)
        self.assertEqual(cl.get("/api/teacher/assignment-recipes").get_json(), [])


    def test_yazdirma_verisi(self):
        cl = self.ogretmen()
        r = cl.post("/api/teacher/assignments", json={
            "mode": "manual", "className": "7-A", "title": "Kâğıt ödev",
            "questionValues": ["drive:k1-zor-0", "drive:k1-kolay-0"],
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        d = cl.get(f"/api/teacher/assignments/{r.get_json()['id']}/print").get_json()
        self.assertEqual(d["school"]["name"], "Test Ortaokulu")
        self.assertIsNone(d["students"])
        self.assertEqual([q["displayCode"] for q in d["shared"]], ["K1-ZOR-0", "K1-KOLAY-0"])  # sıra korunur
        q = d["shared"][0]
        self.assertEqual((q["correct"], q["multipleChoice"], q["difficulty"], q["kazanimKodu"]),
                         ("A", True, "zor", "M.7.1.1"))
        self.assertTrue(q["imageUrl"])

        r = cl.post("/api/teacher/assignments", json={
            "mode": "smart", "className": "7-A", "title": "Kişiye özel",
            "smartSets": {"201": ["drive:k2-kolay-0"], "202": ["drive:k2-kolay-1", "drive:k3-orta-0"]},
        })
        d = cl.get(f"/api/teacher/assignments/{r.get_json()['id']}/print").get_json()
        self.assertIsNone(d["shared"])
        by = {s["id"]: [q["value"] for q in s["questions"]] for s in d["students"]}
        self.assertEqual(by, {201: ["drive:k2-kolay-0"], 202: ["drive:k2-kolay-1", "drive:k3-orta-0"]})

        self.assertEqual(cl.get("/api/teacher/assignments/999999/print").status_code, 404)
        self.assertEqual(self.server.app.test_client().get("/odev-yazdir.html").status_code, 200)


    def test_kagittan_cevap_girisi(self):
        cl = self.ogretmen()
        r = cl.post("/api/teacher/assignments", json={
            "mode": "manual", "className": "7-A", "title": "Kâğıttan sonuç",
            "questionValues": ["drive:k1-kolay-0", "drive:k1-orta-0"],
        })
        aid = r.get_json()["id"]
        url = f"/api/teacher/assignments/{aid}/answers"
        r = cl.post(url, json={"entries": [
            {"studentId": 201, "value": "drive:k1-kolay-0", "answer": "A"},
            {"studentId": 201, "value": "drive:k1-orta-0", "answer": "c"},
            {"studentId": 202, "value": "drive:k1-kolay-0", "answer": "B"},
            {"studentId": 999, "value": "drive:k1-kolay-0", "answer": "A"},   # sınıfta yok
            {"studentId": 202, "value": "drive:k2-kolay-0", "answer": "A"},   # ödevde yok
        ]})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual((r.get_json()["saved"], r.get_json()["skipped"]), (3, 2))

        def sonuc():
            d = cl.get(f"/api/teacher/assignments/{aid}/results").get_json()
            return {s["studentId"]: (s["submitted"], s["correctCount"]) for s in d["students"]}
        self.assertEqual(sonuc(), {201: (True, 1), 202: (True, 0)})

        # düzelt + sil; değişmeyen cevap tekrar sayılmaz
        r = cl.post(url, json={"entries": [
            {"studentId": 202, "value": "drive:k1-kolay-0", "answer": "A"},
            {"studentId": 201, "value": "drive:k1-orta-0", "answer": ""},
            {"studentId": 201, "value": "drive:k1-kolay-0", "answer": "A"},
        ]}).get_json()
        self.assertEqual((r["saved"], r["cleared"]), (1, 1))
        self.assertEqual(sonuc(), {201: (True, 1), 202: (True, 1)})

        self.assertEqual(cl.post(url, json={"entries": []}).status_code, 400)
        self.assertEqual(cl.post("/api/teacher/assignments/999999/answers",
                                 json={"entries": [{"studentId": 201}]}).status_code, 404)

        q = cl.get(f"/api/teacher/assignments/{aid}/qr.svg")
        self.assertEqual(q.status_code, 200)
        self.assertEqual(q.mimetype, "image/svg+xml")
        self.assertIn(b"<svg", q.data[:300])
        self.assertEqual(self.server.app.test_client().get(f"/api/teacher/assignments/{aid}/qr.svg").status_code, 401)


if __name__ == "__main__":
    unittest.main()
