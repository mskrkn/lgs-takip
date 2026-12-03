"""Soru havuzu (Sheets) önbelleği:
- Okuma hatasında eski liste en fazla MAX_STALE_SECONDS kullanılır, sonra havuz boş döner
- Hata sonrası Google istemcisi sıfırlanır (bozuk bağlantı kalıcı olmaz)
- Durum ucu listenin yaşını, hata sayısını ve süresinin dolduğunu bildirir
- Servis başlatma hatası kalıcı değil, INIT_RETRY_SECONDS sonra yeniden denenir
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import soru_havuzu_drive as d  # noqa: E402


class SoruHavuzuOnbellekTestleri(unittest.TestCase):
    def setUp(self):
        self.now = [1_000_000.0]
        self.fetch = mock.Mock(return_value=[{"soru_id": "a", "display_id": "MAT-5-000001"}])
        self.patches = [
            mock.patch.object(d, "is_configured", return_value=True),
            mock.patch.object(d, "_fetch_all_from_sheets", self.fetch),
            mock.patch.object(d.time, "time", lambda: self.now[0]),
            mock.patch.object(d, "_log"),
        ]
        for p in self.patches:
            p.start()
        d._cache.update({"data": None, "fetched_at": 0.0, "last_error": None, "last_error_at": None, "failures": 0})
        d._sheets_service = None

    def tearDown(self):
        for p in self.patches:
            p.stop()
        d._cache.update({"data": None, "fetched_at": 0.0, "last_error": None, "last_error_at": None, "failures": 0})
        d._sheets_service = None
        d._sheets_init_failed = False

    def test_hata_sonrasi_eski_liste_sinirli_sure(self):
        self.assertEqual(len(d.get_all_questions()), 1)
        self.fetch.side_effect = OSError("baglanti koptu")
        d._sheets_service = object()

        self.now[0] += d.CACHE_TTL_SECONDS + 1
        self.assertEqual(len(d.get_all_questions()), 1)  # eski liste hâlâ kullanılır
        self.assertIsNone(d._sheets_service)  # istemci sıfırlandı
        st = d.get_status()
        self.assertTrue(st["stale"])
        self.assertFalse(st["expired"])
        self.assertEqual(st["failures"], 1)

        self.now[0] += d.MAX_STALE_SECONDS
        self.assertEqual(d.get_all_questions(), [])  # süresi doldu, havuz boş
        st = d.get_status()
        self.assertTrue(st["expired"])
        self.assertEqual(st["failures"], 2)

        self.fetch.side_effect = None
        self.assertEqual(len(d.get_all_questions()), 1)  # düzelince toparlanır
        st = d.get_status()
        self.assertFalse(st["stale"])
        self.assertEqual(st["failures"], 0)
        self.assertEqual(st["age_seconds"], 0)

    def test_ttl_icinde_tekrar_okumaz(self):
        d.get_all_questions()
        self.now[0] += d.CACHE_TTL_SECONDS - 1
        d.get_all_questions()
        self.assertEqual(self.fetch.call_count, 1)
        self.now[0] += 2
        d.get_all_questions()
        self.assertEqual(self.fetch.call_count, 2)

    def test_hic_liste_yokken_hata_bos_doner(self):
        self.fetch.side_effect = RuntimeError("yetki yok")
        self.assertEqual(d.get_all_questions(), [])
        self.assertTrue(d.get_status()["expired"])

    def test_baslatma_hatasi_yeniden_denenir(self):
        with mock.patch.object(d, "_build_service", side_effect=ValueError("anahtar bozuk")) as b:
            self.assertIsNone(d._init_sheets_service())
            self.assertIsNone(d._init_sheets_service())  # bekleme süresi dolmadan denemez
            self.assertEqual(b.call_count, 1)
            self.now[0] += d.INIT_RETRY_SECONDS + 1
            self.assertIsNone(d._init_sheets_service())
            self.assertEqual(b.call_count, 2)
        with mock.patch.object(d, "_build_service", return_value="istemci"):
            self.now[0] += d.INIT_RETRY_SECONDS + 1
            self.assertEqual(d._init_sheets_service(), "istemci")


class BaskiSutunuTestleri(unittest.TestCase):
    KART = '{"h":"1:x","g":["https://g/a.webp",1120,500],"d":["https://g/b.webp",540,300]}'

    def _servis(self, batch, tek=None):
        s = mock.MagicMock()
        v = s.spreadsheets.return_value.values.return_value
        if isinstance(batch, Exception):
            v.batchGet.return_value.execute.side_effect = batch
        else:
            v.batchGet.return_value.execute.return_value = {"valueRanges": [{"values": b} for b in batch]}
        v.get.return_value.execute.return_value = {"values": tek or []}
        return mock.patch.object(d, "_init_sheets_service", return_value=s)

    def test_kart_dogru_satira_baglanir(self):
        with self._servis([[["soru_id"], ["a"], ["b"]], [["baski"], [], [self.KART]]]):
            a, b = d._fetch_all_from_sheets()
        self.assertIsNone(a["baski"])
        self.assertEqual(b["baski"]["dar"], {"url": "https://g/b.webp", "w": 540, "h": 300})

    def test_sutun_yoksa_havuz_yine_okunur(self):
        hata = Exception("exceeds grid limits")
        hata.resp = mock.Mock(status=400)
        with self._servis(hata, [["soru_id"], ["a"]]):
            self.assertEqual([x["soru_id"] for x in d._fetch_all_from_sheets()], ["a"])

    def test_bozuk_kart_yok_sayilir(self):
        for x in (None, "", "{", "[]", '{"g":["javascript:1",1,1]}', '{"g":["https://a",0,1]}', '{"g":null}'):
            self.assertIsNone(d._parse_baski(x))


if __name__ == "__main__":
    unittest.main()
