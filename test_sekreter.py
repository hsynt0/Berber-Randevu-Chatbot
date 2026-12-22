"""Berberin mesajla verdiği komutlar."""
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from sekreter import Sekreter
from veritabani import Dolu, Veritabani

SIMDI = datetime(2026, 12, 15, 10, 0)  # Salı
YARIN = date(2026, 12, 16)
CUMA = date(2026, 12, 18)


class Komutlar(unittest.TestCase):
    def setUp(self):
        self.dizin = tempfile.TemporaryDirectory()
        self.addCleanup(self.dizin.cleanup)
        self.vt = Veritabani(Path(self.dizin.name) / "t.db")
        self.s = Sekreter(self.vt)
        self.h = {h["ad"]: h for h in self.vt.hizmetler()}

    def de(self, *mesajlar, simdi=SIMDI):
        for m in mesajlar:
            son = self.s.cevapla(7, m, simdi)
        return son

    def gun(self, g):
        return [(r["baslangic"][11:], r["ad"], r["hizmetler"]) for r in self.vt.ozet(g)["randevular"]]

    def kutu(self, g, berber=1):
        return {k["saat"]: k["durum"] for k in self.vt.gun_tablosu(g, berber)["kutular"]}

    def test_videodaki_komut(self):
        c = self.de("Ahmet'e yarın saat üçe saç kesimi yaz")
        self.assertIn("Ahmet (yeni müşteri)\nYarın (16 Aralık Çarşamba) 15:00, Saç kesimi", c)
        self.assertEqual(self.gun(YARIN), [])  # onaydan önce yazılmaz
        self.assertIn("Yazdım", self.de("evet"))
        self.assertEqual(self.gun(YARIN), [("15:00", "Ahmet", "Saç kesimi")])
        self.assertIn("Şunları", self.de("evet"))  # ikinci evet bir şey yapmaz
        self.assertNotIn("yeni müşteri", self.de("Ahmet'e cuma 11:00 sakal yaz"))

    def test_eksikleri_sorar(self):
        self.assertIn("Hangi gün", self.de("Veli Kaya'ya randevu yaz"))
        self.assertIn("Hangi gün", self.de("sakal"))  # işlem sorulmaz ama söylenirse alınır
        self.assertIn("Saat kaçta", self.de("cuma"))
        self.assertIn("Veli Kaya", self.de("dörde"))
        self.de("evet")
        self.assertEqual(self.gun(CUMA), [("16:00", "Veli Kaya", "Sakal tıraşı")])

    def test_saat_araligi(self):
        self.assertIn("Yasin (yeni müşteri)\nYarın (16 Aralık Çarşamba) 16:00-17:00, işlem belirtilmedi", self.de("Yasine yarın 16-17 arası yaz"))
        self.de("evet")
        self.assertEqual(self.vt.ozet(YARIN)["randevular"][0]["bitis"][11:], "17:00")
        self.assertIn("13:00, Fön", self.de("Ece'ye yarın öğleden sonra fön yaz"))

    def test_ayni_adli_iki_musteri(self):
        for ad, tel in (("Ahmet Kaya", "05321112233"), ("Ahmet Demir", "05324445566")):
            self.vt.esnaf_randevu(1, [self.h["Fön"]], datetime(2026, 12, 15, 12 if "Kaya" in ad else 13), SIMDI, ad, tel)
        c = self.de("Ahmet'e yarın 15:00 saç yaz")
        self.assertIn("Birden fazla müşteri", c)
        sira = next(x[0] for x in c.split("\n") if "Demir" in x)
        self.assertIn("Ahmet Demir\n", self.de(sira))
        self.de("evet")
        self.assertEqual(self.gun(YARIN)[0][1], "Ahmet Demir")
        self.assertIn("Ahmet Kaya\n", self.de("Ahmet Kaya'ya yarın 17:00 saç yaz"))

    def test_dolu_saate_yazmaz(self):
        self.vt.esnaf_randevu(1, [self.h["Saç kesimi"]], datetime(2026, 12, 16, 15), SIMDI, "Can")
        self.assertIn("15:00 dolu", self.de("Ece'ye yarın üçe fön yaz"))
        self.de("16:00", "evet")
        self.assertEqual(len(self.gun(YARIN)), 2)

    def test_aralik_kapatma_ve_acma(self):
        self.vt.esnaf_randevu(1, [self.h["Saç kesimi"]], datetime(2026, 12, 18, 15), SIMDI, "Can")
        c = self.de("Cuma 14-16 arasını kapat")
        self.assertIn("14:00-16:00", c)
        self.assertIn("• 15:00 Can", c)
        self.assertEqual(self.kutu(CUMA)["14:00"], "bos")
        self.de("evet")
        k = self.kutu(CUMA)
        self.assertEqual([k[s] for s in ("13:30", "14:00", "15:00", "15:30", "16:00")], ["bos", "dolu", "randevu", "dolu", "bos"])
        self.de("cuma 14-16 arasını aç", "evet")
        self.assertEqual(self.kutu(CUMA)["14:00"], "bos")

    def test_kapatma_soyleyisleri(self):
        for m, kapali, acik in [("yarını komple kapat", "09:00", None), ("yarın 5ten sonra müsait değilim", "17:00", "16:30"),
                                ("yarın öğleden sonra yokum", "13:00", "12:30"), ("yarın 11i kapat", "11:00", "11:30")]:
            with self.subTest(m):
                self.de(m, "evet")
                self.assertEqual(self.kutu(YARIN)[kapali], "dolu")
                if acik:
                    self.assertEqual(self.kutu(YARIN)[acik], "bos")
                self.de("yarını aç", "evet")
                self.assertEqual(self.kutu(YARIN)[kapali], "bos")

    def test_iki_berberde_kimin_takvimi(self):
        self.vt.berber_kaydet("Mehmet", id=1)
        ali = self.vt.berber_kaydet("Ali")
        self.assertIn("Hangi berberin", self.de("cuma 14-16 kapat"))
        self.de("cuma 14-16 Ali kapat", "evet")
        self.assertEqual((self.kutu(CUMA, 1)["14:00"], self.kutu(CUMA, ali)["14:00"]), ("bos", "dolu"))
        self.de("cuma dükkânı kapat", "evet")
        self.assertEqual(self.kutu(CUMA, 1)["09:00"], "dolu")
        self.assertIn("Mehmet", self.de("Can'a yarın 15:00 Mehmet ustaya saç yaz"))

    def test_iptal(self):
        self.vt.randevu_olustur("tg-5", "Can", None, [self.h["Fön"]], datetime(2026, 12, 18, 11), SIMDI)
        self.assertIn("İptal edeyim mi", self.de("Can'ın cuma randevusunu iptal et"))
        self.assertIn("duruyor", self.de("hayır"))
        self.assertEqual(len(self.gun(CUMA)), 1)
        self.assertIn("haber gidecek", self.de("cuma 11 iptal", "evet"))
        self.assertEqual(self.gun(CUMA), [])

    def test_iptal_onayinin_soylenisleri(self):
        for m, silinir in [("İptal et", True), ("Et", True), ("iptal", True), ("evet iptal et", True), ("sil", True), ("eder misin", True),
                           ("tamam", True), ("iptal etme", False), ("etme", False), ("hayır", False), ("vazgeçtim", False), ("kalsın", False)]:
            with self.subTest(m):
                self.vt.esnaf_randevu(1, [self.h["Fön"]], datetime(2026, 12, 16, 15), SIMDI, "Hasan")
                self.assertIn("İptal edeyim mi", self.de("Yarın saat 3:00 için Hasan’ı iptal et"))
                self.assertIn("İptal ettim" if silinir else "randevu duruyor", self.de(m))
                self.assertEqual(len(self.gun(YARIN)), 0 if silinir else 1)
                if not silinir:
                    self.de("Hasan'ı iptal et", "evet")

    def test_onayda_belirsiz_yanit(self):
        self.vt.esnaf_randevu(1, [self.h["Fön"]], datetime(2026, 12, 16, 15), SIMDI, "Hasan")
        self.assertIn("Tam anlayamadım", self.de("Hasan'ı iptal et", "hmm"))
        self.assertIn("İptal ettim", self.de("evet, yarın 3'teki Hasan'ı iptal et"))
        self.de("Ece'ye cuma 11:00 fön yaz")
        self.assertIn("Bir şey değişmedi", self.de("iptal et"))  # yazma sorusunda "iptal et" vazgeçmektir
        self.assertEqual(self.gun(CUMA), [])
        self.assertIn("Yazdım", self.de("Ece'ye cuma 11:00 fön yaz", "yaz"))
        self.assertIn("kapattım", self.de("cuma 14-16 arasını kapat", "kapat"))

    def test_baska_saate_alma(self):
        self.vt.esnaf_randevu(1, [self.h["Fön"]], datetime(2026, 12, 16, 15), SIMDI, "Ozan")
        self.vt.esnaf_randevu(1, [self.h["Fön"]], datetime(2026, 12, 18, 15), SIMDI, "Ece")
        self.assertIn("Yeni: Yarın (16 Aralık Çarşamba) 16:00\nAlayım mı", self.de("Ozan'ı bir saat sonraya al"))
        self.assertEqual(self.gun(YARIN)[0][0], "15:00")
        self.assertIn("vazgeçtim", self.de("hayır"))
        self.assertIn("16:00\nAlayım mı", self.de("ozanı bi saat sonraya alalım"))
        self.assertIn("13:30\nAlayım mı", self.de("hayır", "ozanı bi buçuk saat öne al"))
        self.de("hayır")
        self.assertIn("15:00 dolu", self.de("Ozan'ı cumaya al"))  # saat söylenmezse eski saat
        self.assertIn("18 Aralık Cuma 16:00", self.de("dörde"))
        self.assertIn("Aldım", self.de("al"))
        self.assertEqual((self.gun(YARIN), [x[:2] for x in self.gun(CUMA)]), ([], [("15:00", "Ece"), ("16:00", "Ozan")]))
        self.assertIn("Hangi gün ve saate", self.de("Ozan'ın randevusunu ertele"))
        self.assertIn("vazgeçtim", self.de("boşver"))
        self.assertIn("bulamadım", self.de("Kadir'i cumaya kaydır"))

    def test_tasinan_randevu_musteriye_haber_verilir(self):
        r = self.vt.randevu_olustur("tg-5", "Naz", None, [self.h["Fön"]], datetime(2026, 12, 16, 15), SIMDI)
        with self.assertRaises(Dolu):
            self.vt.esnaf_randevu(1, [self.h["Fön"]], datetime(2026, 12, 16, 15), SIMDI, "Can")
        self.assertIn("Müşteriye haber gidecek", self.de("Naz'ı yarın 17:00'ye al", "evet"))
        self.assertEqual(self.vt.randevu(r["id"])["durum"], "iptal")
        self.assertIn("17:00 saatine alındı", self.vt.bildirim_al("tg-5", SIMDI)[0])
        self.assertEqual([x["baslangic"] for x in self.vt.randevularim("tg-5", SIMDI)], ["2026-12-16T17:00"])
        self.assertFalse(self.vt.esnaf_tasi(r["id"], datetime(2026, 12, 16, 18), SIMDI))

    def test_soru_sorulunca_takilmaz(self):
        self.assertIn("Saat kaçta", self.de("Veli Kaya'ya yarın fön yaz"))
        self.assertIn("vazgeçtim", self.de("hayır"))
        self.assertIn("Saat kaçta", self.de("Veli Kaya'ya yarın fön yaz", "asdf"))
        c = self.de("yarın kimler var")
        self.assertIn("randevu yok", c)
        self.assertIn("Saat kaçta", c)  # listeyi gösterir, yarım işi unutmaz
        self.assertIn("Yazayım mı", self.de("15:00"))
        self.assertIn("kapatılacak", self.de("cuma 14-16 arasını kapat"))

    def test_listeden_secme(self):
        for saat in (15, 16):
            self.vt.esnaf_randevu(1, [self.h["Fön"]], datetime(2026, 12, 16, saat), SIMDI, "Can")
        self.assertIn("16:00", self.de("Can'ı iptal et", "ikincisi"))
        self.de("et")
        self.assertEqual([x[0] for x in self.gun(YARIN)], ["15:00"])

    def test_liste_ve_eski_onay(self):
        self.assertIn("randevu yok", self.de("yarın kimler var"))
        self.de("Ahmet'e yarın saat üçe saç kesimi yaz")
        self.de("evet", simdi=SIMDI + timedelta(minutes=11))  # unutulmuş özete geç gelen onay
        self.assertEqual(self.gun(YARIN), [])
        self.de("Ahmet'e yarın saat üçe saç kesimi yaz", "evet")
        self.assertIn("• 15:00 Ahmet, Saç kesimi", self.de("yarın kimler var"))
        self.assertIn("Şunları", self.de("naber"))


if __name__ == "__main__":
    unittest.main()
