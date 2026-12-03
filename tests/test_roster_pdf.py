"""e-Okul sınıf listesi PDF ayrıştırma testleri (sentetik PDF, veritabanı yok).
server.py'den yalnızca ayrıştırıcı bölümü yüklenir, gerçek veritabanına dokunulmaz."""
import os
import re
import sys
import unittest
from types import SimpleNamespace

import pymupdf

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(KOK, "server.py"), encoding="utf-8") as f:
    _src = f.read()
_src = _src[_src.index("_ROSTER_HEADER_RE ="):_src.index('@app.route("/api/admin/students/parse-roster-pdf"')]
_ns = {"re": re, "pdf_question_extractor": SimpleNamespace(fitz=pymupdf)}
exec(_src, _ns)

FONT = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "arial.ttf")
X = {"sno": 20, "no": 96, "ad": 209, "soyad": 360, "cinsiyet": 512}


def _pdf(sayfalar):
    """sayfalar: (sube | None, cinsiyet başlığı, [sıra no'ları])"""
    doc = pymupdf.open()
    for sube, cins, snolar in sayfalar:
        page = doc.new_page()

        def yaz(x, y, t):
            page.insert_text((x, y), t, fontsize=9, fontname="F0", fontfile=FONT)
        if sube:
            yaz(256, 74, f"8. Sınıf / {sube} Şubesi Sınıf Listesi")
            for k, t in (("sno", "S.No"), ("no", "Öğrenci No"), ("ad", "Adı"), ("soyad", "Soyadı"), ("cinsiyet", cins)):
                yaz(X[k], 140, t)
        for i, sno in enumerate(snolar):
            y = (160 if sube else 30) + i * 13
            yaz(35, y - 2, str(sno))
            for k, t in (("no", str(100 + sno)), ("ad", "ALİ"), ("soyad", "ER"), ("cinsiyet", "Erkek")):
                yaz(X[k], y, t)
        yaz(58, 789, "Kız Öğrenci Sayısı : 18")
        yaz(360, 789, "22")
    return doc.tobytes()


@unittest.skipUnless(os.path.exists(FONT), "Arial yok")
class RosterPdf(unittest.TestCase):
    def oku(self, *s):
        r = _ns["_parse_student_roster_pdf"](_pdf(s))["classes"]
        return [(c["className"], len(c["students"]), c["subeGuessed"], c["expectedCount"]) for c in r]

    def test_standart(self):
        self.assertEqual(self.oku(("A", "Cinsiyeti", [1, 2]), ("B", "Cinsiyeti", [1])),
                         [("8/A", 2, False, 2), ("8/B", 1, False, 1)])

    def test_kesik_baslik_ve_basliksiz_sayfalar(self):
        self.assertEqual(self.oku(("A", "Cinsiyet", [1, 2]), (None, "", [1, 2, 3]), (None, "", [1]), (None, "", [])),
                         [("8/A", 2, False, 2), ("8/B", 3, True, 3), ("8/C", 1, True, 1)])

    def test_basliksiz_devam_sayfasi(self):
        self.assertEqual(self.oku(("A", "Cinsiyeti", [1, 2]), (None, "", [3, 4])), [("8/A", 4, False, 4)])

    def test_tahmin_gercek_subeyle_birlesmez(self):
        self.assertEqual(self.oku(("A", "Cinsiyeti", [1]), (None, "", [1]), ("B", "Cinsiyeti", [1])),
                         [("8/A", 1, False, 1), ("8/B", 1, True, 1), ("8/B", 1, False, 1)])

    def test_liste_olmayan(self):
        self.assertEqual(self.oku((None, "", [1, 2])), [])


if __name__ == "__main__":
    unittest.main()
