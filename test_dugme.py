"""Sohbetteki düğmeler ve hazır komutlar. Düğmeler yazmakla aynı kurallardan geçer."""
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from sohbet import DUGME, EskiDugme, Sohbet
from veritabani import Veritabani

SIMDI = datetime(2026, 12, 15, 10, 0)  # Salı
CUMA = date(2026, 12, 18)
BEN, BASKA = "musteri-1111", "musteri-2222"


class Dugme(unittest.TestCase):
    def setUp(self):
        self.dizin = tempfile.TemporaryDirectory()
        self.addCleanup(self.dizin.cleanup)
        self.vt = Veritabani(Path(self.dizin.name) / "t.db")
        self.s = Sohbet(self.vt)

    def yaz(self, *mesajlar, kim=BEN, an=SIMDI):
        for m in mesajlar:
            self.metin, self.satirlar = self.s.yanitla(kim, m, an)
        return self.metin

    def bas(self, yazi, kim=BEN, an=SIMDI):
        self.metin, self.satirlar, self.secim = self.s.dokun(kim, self.veri(yazi), an)
        return self.metin

    def veri(self, yazi):
        return next(x["veri"] for x in self.hepsi() if x["yazi"] == yazi)

    def hepsi(self):
        return [x for satir in self.satirlar for x in satir]

    def saatler(self):
        return [x["yazi"] for x in self.hepsi() if x["veri"].startswith("s:")]

    def test_bastan_sona_dokunarak(self):
        self.assertIn("boş saatler aşağıda", self.yaz("cuma saç için boş yer var mı"))
        sure = self.vt.hizmetler()[0]["sure"]
        self.assertEqual(self.saatler(), [f"{b:%H:%M}" for b in self.vt.bos_saatler(CUMA, sure, SIMDI)])
        self.assertTrue(all(len(s) <= 4 for s in self.satirlar))
        self.assertIn("hangi isimle", self.bas("14:30"))
        self.assertEqual(self.secim, "18 Aralık Cuma 14:30")
        self.assertIn("Onaylıyor musunuz", self.yaz("Can"))
        self.assertEqual(self.vt.randevularim(BEN, SIMDI), [])  # onaya dokunmadan kayıt yok
        self.assertIn("kaydedildi", self.bas("Onayla"))
        self.assertEqual([r["baslangic"][:16] for r in self.vt.randevularim(BEN, SIMDI)], ["2026-12-18T14:30"])

    def test_yazi_yaniti_degismez(self):
        self.assertRegex(self.s.cevapla(BEN, "cuma saç için boş yer var mı", SIMDI), r"bazıları: \d\d:\d\d, ")

    def test_islem_bilinmeden_saat_dugmesi_cikmaz(self):
        self.yaz("cuma boş yer var mı")
        self.assertEqual([x["yazi"] for x in self.hepsi()], [h["ad"] for h in self.vt.hizmetler()])
        self.bas(self.vt.hizmetler()[0]["ad"])
        self.assertIn("18 Aralık Cuma", self.metin)
        self.assertTrue(self.saatler())

    def test_gun_degistirme(self):
        self.yaz("bugün saç için boş yer var mı")
        self.assertFalse([x for x in self.hepsi() if x["yazi"].startswith("←")])  # dünden randevu olmaz
        kapali = next(c["gun"] for c in self.vt.calisma() if not c["acik"]) if any(not c["acik"] for c in self.vt.calisma()) else None
        gorulen = [SIMDI.date()]
        while ileri := next((x for x in self.hepsi() if x["yazi"].endswith("→")), None):
            self.metin, self.satirlar, secim = self.s.dokun(BEN, ileri["veri"], SIMDI)
            self.assertIsNone(secim)
            gorulen.append(date.fromisoformat(f"{ileri['veri'][2:6]}-{ileri['veri'][6:8]}-{ileri['veri'][8:10]}"))
            self.assertTrue(self.saatler())
        self.assertEqual(gorulen, sorted(set(gorulen)))
        self.assertLessEqual(gorulen[-1], SIMDI.date() + timedelta(days=30))
        if kapali is not None:
            self.assertNotIn(kapali, {g.weekday() for g in gorulen})

    def test_dolan_ve_gecen_saat(self):
        self.yaz("cuma saç için boş yer var mı")
        eski = self.satirlar
        self.vt.randevu_olustur(BASKA, "Ece", None, self.vt.hizmetler()[:1], datetime(2026, 12, 18, 14, 30), SIMDI)
        self.assertIn("14:30 dolu", self.bas("14:30"))
        self.assertNotIn("14:30", self.saatler())
        self.satirlar = eski
        self.assertIn("geçti", self.bas("15:00", an=datetime(2026, 12, 18, 16, 0)))
        self.satirlar = eski
        self.assertIn("O gün geçti", self.bas("15:00", an=datetime(2026, 12, 19, 10, 0)))

    def test_onaydan_hemen_once_dolarsa(self):
        self.yaz("cuma 14:30 saç", "Can")
        self.vt.randevu_olustur(BASKA, "Ece", None, self.vt.hizmetler()[:1], datetime(2026, 12, 18, 14, 30), SIMDI)
        self.assertIn("az önce doldu", self.bas("Onayla"))
        self.assertEqual(self.vt.randevularim(BEN, SIMDI), [])

    def test_eski_onay_dugmesi_yeni_ozeti_onaylamaz(self):
        self.yaz("cuma 14:30 saç", "Can")
        eski = self.veri("Onayla")
        self.yaz("16:00 olsun")
        with self.assertRaises(EskiDugme):
            self.s.dokun(BEN, eski, SIMDI)
        self.assertIn("kaydedildi", self.bas("Onayla"))
        self.assertEqual([r["baslangic"][11:16] for r in self.vt.randevularim(BEN, SIMDI)], ["16:00"])
        with self.assertRaises(EskiDugme):  # ikinci dokunuş ikinci randevuyu yazmaz
            self.s.dokun(BEN, eski, SIMDI)

    def test_yeniden_sorulan_onayda_dugme_durur(self):
        self.yaz("cuma 14:30 saç", "Can", "şey")
        self.assertIn("kaydedildi", self.bas("Onayla"))
        self.yaz("randevumu iptal et", "şey")
        self.assertIn("iptal edildi", self.bas("Evet, iptal et"))

    def test_vazgec(self):
        self.yaz("cuma 14:30 saç", "Can")
        self.assertIn("kaydetmedim", self.bas("Vazgeç"))
        self.assertEqual(self.vt.randevularim(BEN, SIMDI), [])

    def test_randevu_tasima_dugmeyle(self):
        self.yaz("cuma 14:30 saç", "Can", "evet", "randevumu değiştir", "cumartesi")
        self.bas(self.saatler()[0])
        self.assertIn("Yeni randevunuz", self.metin)
        self.bas("Onayla")
        self.assertEqual([r["baslangic"][:10] for r in self.vt.randevularim(BEN, SIMDI)], ["2026-12-19"])

    def test_randevum_ve_iptal(self):
        self.yaz("cuma 14:30 saç", "Can", "evet")
        self.metin, self.satirlar = self.s.komut(BEN, "randevum", SIMDI)
        iptal = self.hepsi()[0]["veri"]
        for kotu in (iptal, "i:1:1"):  # başkası bu düğmenin verisini elle gönderse de
            with self.assertRaises(EskiDugme):
                self.s.dokun(BASKA, kotu, SIMDI)
        self.metin, self.satirlar, _ = self.s.dokun(BEN, iptal, SIMDI)
        self.assertIn("duruyor", self.bas("Hayır, kalsın"))
        self.assertEqual(len(self.vt.randevularim(BEN, SIMDI)), 1)
        self.metin, self.satirlar, _ = self.s.dokun(BEN, iptal, SIMDI)
        self.assertIn("iptal edildi", self.bas("Evet, iptal et"))
        self.assertEqual(self.vt.randevularim(BEN, SIMDI), [])

    def test_bozuk_veri(self):
        self.yaz("cuma saç için boş yer var mı")
        for v in ("", "s:20261218:1430", "s:20261318:1430:1:0:0", "s:20261218:2599:1:0:0", "s:20261218:1430:999:0:0",
                  "s:20261218:1430:1:7:0", "s:20261218:1430:1:0:99", "g:20261218:1:0:99", "h:999", "x:1", "r:1"):
            with self.subTest(v), self.assertRaises(EskiDugme):
                self.s.dokun(BEN, v, SIMDI)

    def test_komutlar(self):
        metin, satirlar = self.s.komut(BEN, "bossaatler", SIMDI)
        self.assertIn("Hangi işlem", metin)
        self.metin, self.satirlar, _ = self.s.dokun(BEN, satirlar[0][0]["veri"], SIMDI)
        self.assertTrue(self.saatler())
        self.assertIn("TL", self.s.komut(BEN, "fiyatlar", SIMDI)[0])
        self.assertIn("görünmüyor", self.s.komut(BEN, "randevum", SIMDI)[0])

    def test_veri_telegram_sinirina_sigar(self):
        for i in range(6):
            self.vt.hizmet_kaydet(f"İşlem {'abcdef'[i]}", 10, 100)
        self.vt.berber_kaydet("Murat")
        self.yaz("cuma boş yer var mı")
        kuyruk = ".".join(str(h["id"]) for h in self.vt.hizmetler())
        self.s.dokun(BEN, f"g:20261218:{kuyruk}:0:2", SIMDI)
        for x in self.hepsi():
            self.assertLessEqual(len(x["veri"].encode()), 64)
            self.assertTrue(DUGME.fullmatch(x["veri"]))


if __name__ == "__main__":
    unittest.main()
