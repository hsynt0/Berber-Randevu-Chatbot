"""Berberin yönetim özellikleri: izin, mola, kurallar, gecikme haberi, rapor ve sürüm geçişi."""
import sqlite3
import tempfile
import threading
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

import model_anlama
from anlama import anla
from asistan import Asistan
from sekreter import Sekreter
from sohbet import Sohbet
from veritabani import SEMA, SEMA3, SEMA4, SURUM, Dolu, Gec, Veritabani

SIMDI = datetime(2026, 12, 15, 10, 0)  # Salı
BUGUN, YARIN = SIMDI.date(), date(2026, 12, 16)


class Temel(unittest.TestCase):
    def setUp(self):
        self.dizin = tempfile.TemporaryDirectory()
        self.addCleanup(self.dizin.cleanup)
        self.vt = Veritabani(Path(self.dizin.name) / "t.db")
        self.sac, self.sakal, self.fon = self.vt.hizmetler()
        self.sohbet, self.sekreter = Sohbet(self.vt), Sekreter(self.vt)

    def al(self, kim, an, hizmet=None, ad=None, simdi=SIMDI):
        return self.vt.randevu_olustur(kim, ad or kim.title(), None, [hizmet or self.sac], an, simdi)["id"]

    def de(self, m, simdi=SIMDI):
        return self.sekreter.cevapla(7, m, simdi)

    def haberler(self, kim, simdi=SIMDI):
        return self.vt.bildirim_al(kim, simdi)


class Izin(Temel):
    def test_izinde_saat_onerilmez_ve_randevular_bildirilir(self):
        self.al("can", datetime(2026, 12, 16, 11))
        etkilenen = self.vt.izin_ekle(1, YARIN, YARIN + timedelta(days=1), "Bayram", SIMDI)
        self.assertEqual([r["ad"] for r in etkilenen], ["Can"])
        self.assertEqual(self.vt.bos_saatler(YARIN, 30, SIMDI), [])
        self.assertEqual(self.vt.ilk_bos_gun(YARIN, 30, SIMDI)[0], date(2026, 12, 18))
        self.assertIn("kapalıyız. En yakın boş yerimiz: 18 Aralık Cuma", self.sohbet.cevapla("naz", "yarın saç", SIMDI))
        self.assertEqual(self.vt.gun_tablosu(YARIN, 1)["izin"], "Bayram")
        with self.assertRaises(Dolu):
            self.al("naz", datetime(2026, 12, 16, 15))
        self.assertIn("16 Aralık Çarşamba - 17 Aralık Perşembe", self.sohbet.cevapla("naz", "kaçta açıyorsunuz", SIMDI))
        self.assertTrue(self.vt.izin_sil(self.vt.izinler(SIMDI)[0]["id"]))
        self.assertTrue(self.vt.bos_saatler(YARIN, 30, SIMDI))

    def test_bir_berber_izinliyken_digeri_calisir(self):
        ali = self.vt.berber_kaydet("Ali")
        self.vt.izin_ekle(ali, YARIN, YARIN, "", SIMDI)
        self.assertTrue(self.vt.bos_saatler(YARIN, 30, SIMDI))
        self.assertEqual(self.vt.bos_saatler(YARIN, 30, SIMDI, None, ali), [])
        self.assertEqual(self.vt.kapali_gunler(SIMDI), [])  # dükkân açık

    def test_gecersiz_izin(self):
        for ilk, son in ((YARIN, BUGUN), (BUGUN - timedelta(days=3), BUGUN - timedelta(days=1)), (BUGUN, BUGUN + timedelta(days=400))):
            with self.assertRaises(ValueError):
                self.vt.izin_ekle(1, ilk, son, "", SIMDI)

    def test_mesajla_izin(self):
        for m, ilk, son in (("25-28 aralık izinliyim", "2026-12-25", "2026-12-28"), ("30 aralıktan 2 ocağa kadar yokum", "2026-12-30", "2027-01-02"),
                            ("30 aralık 2 ocak arası kapalıyız", "2026-12-30", "2027-01-02"), ("haftaya tatildeyim", "2026-12-21", "2026-12-27"),
                            ("1 ocak tatiliz", "2027-01-01", "2027-01-01")):
            with self.subTest(m):
                y = self.de(m)
                self.assertIn("izin yazılacak", y)
                self.assertEqual(self.vt.izinler(SIMDI), [])  # onaydan önce yazılmaz
                self.assertIn("yazdım", self.de("evet"))
                i = self.vt.izinler(SIMDI)[0]
                self.assertEqual((i["ilk"], i["son"]), (ilk, son))
                self.vt.izin_sil(i["id"])
        for m in ("cuma 14-16 arasını kapat", "izinli miyim yarın", "25 aralık 14-16 arasını kapat"):
            self.de(m)
            self.de("evet")
            self.assertEqual(self.vt.izinler(SIMDI), [], m)

    def test_izin_onayindan_vazgecme_ve_konu_degisimi(self):
        self.de("25-28 aralık izinliyim")
        self.assertIn("vazgeçtim", self.de("hayır"))
        self.de("25-28 aralık izinliyim")
        self.de("yarın kimler var")
        self.de("evet")
        self.assertEqual(self.vt.izinler(SIMDI), [])


class BerberSilme(Temel):
    def test_randevusuz_berber_silinir(self):
        ali = self.vt.berber_kaydet("Ali")
        self.assertEqual(self.vt.berber_sil(ali, SIMDI), {"silindi": False, "gelecek": 0})  # sayı onaylanmadan silinmez
        self.assertTrue(self.vt.berber_sil(ali, SIMDI, 0)["silindi"])
        self.assertEqual([b["ad"] for b in self.vt.berberler(True)], ["Usta"])
        with self.assertRaises(ValueError):
            self.vt.berber_sil(1, SIMDI, 0)  # son berber
        self.assertEqual(len(self.vt.calisma(self.vt.berber_kaydet("Ali"))), 7)  # aynı adla yeniden eklenebilir

    def test_yarim_konusma_silinen_berberde_kalmaz(self):
        ali = self.vt.berber_kaydet("Ali")
        for m in ("yarın 15:00 saç Ali ustaya", "Can"):
            y = self.sohbet.cevapla("can", m, SIMDI)
        self.assertIn("Berber: Ali", y)
        self.vt.berber_sil(ali, SIMDI, 0)
        self.assertIn("Onaylıyor musunuz", self.sohbet.cevapla("can", "evet", SIMDI))  # başka berbere sessizce yazılmaz
        self.assertEqual(self.vt.randevularim("can", SIMDI), [])
        self.assertIn("kaydedildi", self.sohbet.cevapla("can", "evet", SIMDI))
        self.assertEqual(self.vt.randevularim("can", SIMDI)[0]["berber"], 1)

    def test_gelecek_randevular_iptal_edilir_gecmis_kalir(self):
        ali = self.vt.berber_kaydet("Ali")
        al = lambda kim, an, simdi=SIMDI: self.vt.randevu_olustur(kim, kim.title(), None, [self.sac], an, simdi, berber=ali)["id"]
        eski = al("eda", datetime(2026, 12, 14, 11), SIMDI - timedelta(days=2))
        al("can", datetime(2026, 12, 16, 11))
        self.vt.ayar_yaz("once_sor", "1")
        al("naz", datetime(2026, 12, 16, 12))
        self.vt.izin_ekle(ali, date(2026, 12, 20), date(2026, 12, 20), "", SIMDI)
        self.assertEqual(self.vt.berber_sil(ali, SIMDI, 1), {"silindi": False, "gelecek": 2})  # arada yeni randevu gelmiş
        self.assertEqual(self.vt.bildirim_al("can", SIMDI), [])
        self.assertTrue(self.vt.berber_sil(ali, SIMDI, 2)["silindi"])
        self.assertIn("randevunuz (Saç kesimi) dükkân tarafından iptal", self.vt.bildirim_al("can", SIMDI)[0])
        self.assertIn("randevu isteğiniz", self.vt.bildirim_al("naz", SIMDI)[-1])
        self.assertEqual(self.vt.izinler(SIMDI), [])
        self.assertEqual(len(self.vt.berberler(True)), 1)
        with self.vt.baglan() as b:
            self.assertEqual(b.execute("SELECT durum FROM randevu WHERE id=?", (eski,)).fetchone()[0], "aktif")
        self.assertEqual(self.vt.randevu_olustur("oya", "Oya", None, [self.sac], datetime(2026, 12, 16, 11), SIMDI)["berber"], 1)
        with self.assertRaises(Dolu):
            self.vt.randevu_olustur("ela", "Ela", None, [self.sac], datetime(2026, 12, 17, 11), SIMDI, berber=ali)


class Mola(Temel):
    def setUp(self):
        super().setUp()
        self.vt.calisma_kaydet(1, 2, True, "09:00", "20:00", "13:00", "14:00")

    def test_molaya_tasan_saat_onerilmez(self):
        bos = {f"{b:%H:%M}" for b in self.vt.bos_saatler(YARIN, 60, SIMDI)}
        self.assertIn("12:00", bos)
        self.assertFalse(bos & {"12:30", "13:00", "13:30"})
        self.assertIn("14:00", bos)
        self.assertIn("mola saatimize", self.sohbet.cevapla("can", "yarın 13:00 saç", SIMDI))
        self.assertIn("(mola 13:00-14:00)", self.sohbet.cevapla("naz", "çalışma saatleri", SIMDI))
        self.assertEqual({k["saat"]: k["durum"] for k in self.vt.gun_tablosu(YARIN, 1)["kutular"]}["13:30"], "mola")

    def test_berber_molasina_kendisi_yazabilir(self):
        self.assertIn("Mola saatinde", self.de("Ahmet'e yarın 13:00 saç yaz"))
        self.de("evet")
        self.assertEqual(self.vt.ozet(YARIN)["randevular"][0]["ad"], "Ahmet")

    def test_gecersiz_mola(self):
        for bas, bit in (("08:00", "10:00"), ("14:00", "13:00"), ("13:00", "")):
            with self.assertRaises(ValueError):
                self.vt.calisma_kaydet(1, 2, True, "09:00", "20:00", bas, bit)

    def test_yeni_berber_molayi_da_alir(self):
        self.assertEqual(self.vt.calisma(self.vt.berber_kaydet("Ali"))[2]["mola_bas"], "13:00")


class Kurallar(Temel):
    def test_iptal_siniri_ve_ufuk(self):
        self.vt.kurallar_kaydet({"iptal_siniri": 180, "ufuk": 5})
        id = self.al("can", datetime(2026, 12, 15, 12))
        with self.assertRaises(Gec):
            self.vt.musteri_iptal(id, "can", SIMDI)
        self.assertIn("3 saatten az", self.sohbet.cevapla("can", "randevumu iptal et", SIMDI))
        self.assertIn("En fazla 5 gün", self.sohbet.cevapla("naz", "25 aralık saç", SIMDI))
        self.assertIsNone(self.vt.ilk_bos_gun(date(2026, 12, 21), 30, SIMDI)[0])

    def test_gecersiz_kural_hicbirini_degistirmez(self):
        with self.assertRaises(ValueError):
            self.vt.kurallar_kaydet({"iptal_siniri": 30, "ufuk": 900})
        self.assertEqual(self.vt.kural("iptal_siniri"), 60)

    def test_sik_gelmeyen_onaya_duser(self):
        for g in (10, 11):
            an = datetime(2026, 12, g, 12)
            self.vt.durum_isaretle(self.al("can", an, simdi=an - timedelta(days=1)), "gelmedi", an)
        self.vt.kurallar_kaydet({"gelmeyen_siniri": 2})
        self.assertEqual(self.vt.randevu(self.al("can", datetime(2026, 12, 16, 11)))["durum"], "bekliyor")
        self.assertEqual(self.vt.randevu(self.al("naz", datetime(2026, 12, 16, 12)))["durum"], "aktif")
        self.assertEqual(self.vt.ozet(YARIN)["bekleyen"][0]["gelmedi"], 2)

    def test_hatirlatma_kapatilabilir(self):
        self.vt.kurallar_kaydet({"hatirlat_24": 0})
        self.al("can", datetime(2026, 12, 17, 11))
        self.vt.hatirlatma_uret(datetime(2026, 12, 16, 11))
        self.assertEqual(self.haberler("can"), [])
        self.vt.hatirlatma_uret(datetime(2026, 12, 17, 10))
        self.assertEqual(len(self.haberler("can")), 1)

    def test_sabah_ozeti(self):
        self.al("can", datetime(2026, 12, 16, 11))
        sabah = datetime(2026, 12, 16, 8, 40)
        self.vt.sabah_ozeti(sabah)
        self.assertNotIn("Günaydın", str(self.vt.bildirim_bekleyen(sabah)))
        self.vt.kurallar_kaydet({"sabah_ozeti": 1})
        for an in (datetime(2026, 12, 16, 7), sabah, sabah + timedelta(minutes=5), datetime(2026, 12, 16, 15)):
            self.vt.sabah_ozeti(an)
        ozet = [n["metin"] for n in self.vt.bildirim_bekleyen(sabah) if "Günaydın" in n["metin"]]
        self.assertEqual(ozet, ["Günaydın. Bugün 1 randevu var, toplam 400 TL. İlk müşteri: 11:00 Can, Saç kesimi."])


class Gecikme(Temel):
    def setUp(self):
        super().setUp()
        once = SIMDI - timedelta(hours=1)
        self.a = self.al("ali", datetime(2026, 12, 15, 11), simdi=once)
        self.b = self.al("banu", datetime(2026, 12, 15, 11, 30), simdi=once)
        self.c = self.vt.esnaf_randevu(1, [self.sac], datetime(2026, 12, 15, 12), once, "Cem", "05551112233")
        self.d = self.al("deniz", datetime(2026, 12, 15, 15), simdi=once)

    def kayma(self, dk, simdi=SIMDI, uygula=False):
        return {r["ad"]: r["kayma"] for r in self.vt.gecikme_plani(1, dk, simdi, uygula)}

    def test_gecikme_bosluklarda_erir(self):
        self.assertEqual(self.kayma(20), {"Ali": 20, "Banu": 20, "Cem": 20})  # 15:00'e kadar kapanır
        self.assertEqual(self.vt.randevu(self.a)["gecikme"], 0)  # önizleme bir şey yazmaz
        # 11:10'da Ali koltukta: kendisine haber gitmez, sonrakiler kayar
        self.assertEqual(self.kayma(20, datetime(2026, 12, 15, 11, 10)), {"Banu": 20, "Cem": 20})
        self.assertEqual(self.kayma(4), {})

    def test_haber_bir_kez_gider_guncellenir_ve_kapanir(self):
        self.kayma(20, uygula=True)
        m = self.haberler("banu")
        self.assertEqual(len(m), 1)
        self.assertIn("11:30 randevunuz yaklaşık 11:50", m[0])
        self.assertEqual(self.haberler("deniz"), [])
        self.kayma(20, uygula=True)
        self.assertEqual(self.haberler("banu"), [])
        self.kayma(40, SIMDI + timedelta(minutes=1), True)
        self.assertIn("12:10", self.haberler("banu")[0])
        self.kayma(0, SIMDI + timedelta(minutes=2), True)
        self.assertIn("saatinde", self.haberler("banu")[0])
        self.assertEqual(self.vt.randevu(self.b)["gecikme"], 0)

    def test_geciken_randevu_gec_de_iptal_edilebilir(self):
        an = datetime(2026, 12, 15, 11, 5)
        with self.assertRaises(Gec):
            self.vt.musteri_iptal(self.b, "banu", an)
        self.kayma(60, an, True)
        self.assertEqual(len(self.vt.randevularim("banu", datetime(2026, 12, 15, 11, 45))), 1)  # saati geçti ama henüz başlamadı
        self.assertIn("yaklaşık 12:30", self.sohbet.cevapla("banu", "randevum ne zaman", an))
        self.assertTrue(self.vt.musteri_iptal(self.b, "banu", an))

    def test_mesajla(self):
        y = self.de("20 dakika gecikiyorum")
        self.assertIn("• 11:30 Banu: yaklaşık 11:50", y)
        self.assertIn("12:00 Cem: yaklaşık 12:20 (bota yazmamış)", y)
        self.assertIn("2 müşteriye haber göndereyim mi", y)
        self.assertEqual(self.haberler("banu"), [])
        y = self.de("gönder")
        self.assertIn("Ali, Banu", y)
        self.assertIn("Cem (05551112233)", y)
        self.assertEqual(len(self.haberler("banu")), 1)
        self.assertIn("yeniden saatinde", self.de("yetiştim"))
        self.de("evet")
        self.assertIn("saatinde", self.haberler("banu")[0])

    def test_eksik_dakika_ve_vazgecme(self):
        self.assertIn("kaç dakika", self.de("bugün gecikiyorum"))
        self.assertIn("Banu", self.de("yarım saat"))
        self.assertIn("vazgeçtim", self.de("gönderme"))
        self.assertEqual(self.haberler("banu"), [])

    def test_musterinin_gecikmesi_karismaz(self):
        self.assertNotIn("göndereyim mi", self.de("Banu 20 dakika gecikecekmiş"))

    def test_iki_berberde_hangisi_sorulur(self):
        self.vt.berber_kaydet("Mehmet")
        self.assertIn("Hangi berber", self.de("20 dakika gecikiyorum"))
        self.assertIn("Banu", self.de("Usta"))
        self.assertIn("yansımıyor", self.de("Mehmet 20 dakika gecikiyor"))

    def test_asistan_modele_sormadan_yurutur(self):
        a = Asistan(self.vt, "model", self.sekreter)
        with mock.patch("asistan.planla", side_effect=AssertionError("modele gidilmemeli")):
            self.assertIn("haber göndereyim mi", a.cevapla(7, "20 dakika gecikiyorum", SIMDI))
            self.assertIn("Haber gidiyor", a.cevapla(7, "evet", SIMDI))
        a.cevapla(7, "20 dakika gecikiyorum", SIMDI + timedelta(minutes=1))
        with mock.patch("asistan.planla", return_value=[]), mock.patch("asistan.anlat", return_value="Buyurun."):
            a.cevapla(7, "bugün hava nasıl olur acaba", SIMDI)
            self.assertNotIn("Haber gidiyor", a.cevapla(7, "evet", SIMDI))  # araya başka söz girdi


class Denetim(Temel):
    """Bağımsız incelemede bulunan hatalar."""

    def izin(self, m):
        self.de(m)
        self.de("evet")
        i = self.vt.izinler(SIMDI)
        for x in i:
            self.vt.izin_sil(x["id"])
        return [(x["ilk"][5:], x["son"][5:]) for x in i]

    def test_saat_araligi_aralik_ayi_degildir(self):
        for m, gun, aralik in (("yarın 15-17 aralığında boş saat", "2026-12-16", ["15:00", "17:00"]), ("yarın 2 ile 4 aralığında saç", "2026-12-16", ["14:00", "16:00"]),
                               ("cuma iki ile dört aralığında", "2026-12-18", ["14:00", "16:00"]), ("cuma 14:00-16:00 aralığında", "2026-12-18", ["14:00", "16:00"])):
            a = anla(m, [], BUGUN)
            self.assertEqual((a["tarih"], list(a["aralik"])), (gun, aralik), m)
        for m, gun in (("25 aralığa saç", "2026-12-25"), ("25 aralık", "2026-12-25"), ("aralığın 25'i", None)):
            self.assertEqual(anla(m, [], BUGUN)["tarih"], gun, m)
        self.assertIn("16:00-18:00", self.de("Cuma 16-18 aralığını kapat"))
        self.assertEqual(self.izin("Cuma 14-16 aralığını kapat"), [])

    def test_bekleyen_soruyu_baska_is_onaylamaz(self):
        self.al("ali", datetime(2026, 12, 15, 11), simdi=SIMDI - timedelta(hours=1))
        for m in ("Ahmet 3'e yaz", "Mehmet'i ekle", "tamam yarın yazarım", "Ali'yi iptal et", "tamam ali 5e"):
            self.de("20 dakika gecikiyorum")
            self.de(m)
            self.assertEqual(self.haberler("ali"), [], m)
            self.assertEqual(self.vt.randevu(1)["gecikme"], 0, m)
        self.de("25-28 aralık izinliyim")
        self.de("Mehmet'i ekle")
        self.assertEqual(self.vt.izinler(SIMDI), [])
        for m in ("yaz", "tamam", "onaylıyorum", "evet yaz"):
            self.de("25-28 aralık izinliyim")
            self.de(m)
            self.assertEqual(len(self.vt.izinler(SIMDI)), 1, m)
            self.vt.izin_sil(self.vt.izinler(SIMDI)[0]["id"])

    def test_izin_sanilan_sozler(self):
        self.al("ahmet", datetime(2026, 12, 16, 11))
        for m in ("Ahmet yarın izinliymiş, onu cumartesiye al", "haftaya kapalı saatleri aç", "Ahmet yarın izinli", "yarın 2den 4e kadar izinliyim"):
            self.assertEqual(self.izin(m), [], m)

    def test_kadar_ile_izin(self):
        for m, gunler in (("yarından cumaya kadar izinliyim", ("12-16", "12-18")), ("25 aralıktan 28'ine kadar izinliyim", ("12-25", "12-28")),
                          ("cumaya kadar izinliyim", ("12-15", "12-18")), ("cumadan salıya kadar izinliyim", ("12-18", "12-22")),
                          ("haftaya salıdan cumaya kadar izinliyim", ("12-22", "12-25")), ("25 aralıktan 28 aralığa kadar yokum", ("12-25", "12-28"))):
            self.assertEqual(self.izin(m), [gunler], m)

    def test_uzayan_son_musteri_bosluga_ragmen_kimseyi_kaydirmaz(self):
        once = SIMDI - timedelta(hours=1)
        self.al("can", datetime(2026, 12, 15, 12), simdi=once)
        self.al("naz", datetime(2026, 12, 15, 15), simdi=once)
        for dk in (29, 31, 50):
            self.assertEqual(self.vt.gecikme_plani(1, 20, datetime(2026, 12, 15, 12, dk)), [], dk)
        # Öğleden sonra işe geç dönen berber: bekleyen müşteri kayar
        self.assertEqual(self.vt.gecikme_plani(1, 20, datetime(2026, 12, 15, 14, 50))[0]["kayma"], 20)

    def test_yetistim_saati_gecmis_bekleyene_de_haber_verir(self):
        self.al("banu", datetime(2026, 12, 15, 10, 30), simdi=SIMDI - timedelta(hours=1))
        self.vt.gecikme_plani(1, 40, SIMDI, True)
        self.haberler("banu")
        an = datetime(2026, 12, 15, 10, 35)
        self.vt.gecikme_plani(1, 0, an, True)
        self.assertIn("sıra size geldi", self.haberler("banu", an)[0])
        self.assertEqual(self.vt.randevu(1)["gecikme"], 0)

    def test_hatirlatma_yeni_tahmine_gore(self):
        self.al("can", datetime(2026, 12, 15, 15), simdi=SIMDI - timedelta(hours=1))
        self.vt.gecikme_plani(1, 90, SIMDI, True)
        self.haberler("can")
        an = datetime(2026, 12, 15, 14, 1)
        self.vt.hatirlatma_uret(an)
        self.assertEqual(self.haberler("can", an), [])
        an = datetime(2026, 12, 15, 15, 31)
        self.vt.hatirlatma_uret(an)
        self.assertIn("yaklaşık 16:30", self.haberler("can", an)[0])

    def test_ayni_dakikada_degisen_gecikmenin_sonuncusu_gider(self):
        self.al("can", datetime(2026, 12, 15, 11), simdi=SIMDI - timedelta(hours=1))
        for dk in (20, 0, 20):
            self.vt.gecikme_plani(1, dk, SIMDI, True)
        self.assertEqual([("11:20" in m) for m in self.haberler("can")], [True])

    def test_hafta_ozeti_baska_seyi_yutmaz(self):
        self.assertIn("Ahmet", self.de("Ahmet'e haftalık sakal yaz yarın 3"))
        self.de("hayır")
        self.assertIn("Geçen hafta", self.de("geçen haftanın özeti"))
        self.assertIn("Gelecek hafta", self.de("haftaya nasıl"))
        self.assertIn("16 Aralık", self.de("Kusura bakma geç kaldım, Ahmet'e yarın 3'e saç yaz"))

    def test_erken_acan_dukkanin_sabah_ozeti(self):
        self.vt.calisma_kaydet(1, 2, True, "07:00", "15:00")
        self.vt.kurallar_kaydet({"sabah_ozeti": 1})
        an = datetime(2026, 12, 16, 6, 15)
        self.vt.sabah_ozeti(an)
        self.assertIn("Günaydın", str(self.vt.bildirim_bekleyen(an)))


class Rapor(Temel):
    def test_toplamlar(self):
        gun = lambda g, s: datetime(2026, 12, g, s)  # noqa: E731
        once = datetime(2026, 12, 1, 9)
        self.al("can", gun(2, 11), simdi=once)
        self.al("can", gun(9, 11), self.sakal, simdi=once)
        self.vt.durum_isaretle(self.al("naz", gun(9, 12), simdi=once), "gelmedi", gun(9, 13))
        self.vt.musteri_iptal(self.al("ece", gun(10, 12), simdi=once), "ece", once)
        self.vt.esnaf_tasi(self.al("efe", gun(10, 14), simdi=once), gun(11, 14), once)
        r = self.vt.rapor(date(2026, 12, 7), date(2026, 12, 13))
        self.assertEqual((r["ciro"], r["sayi"], r["gelmeyen"], r["gelmeyen_tutar"]), (600, 2, 1, 400))
        self.assertEqual((r["iptal_musteri"], r["iptal_esnaf"]), (1, 0))  # taşınan randevu iptal sayılmaz
        self.assertEqual((r["yeni_musteri"], r["eski_musteri"]), (1, 1))
        self.assertEqual(len(r["gunluk"]), 7)
        self.assertEqual(r["gunluk"][2], {"tarih": "2026-12-09", "ciro": 200, "sayi": 1})
        self.assertEqual(r["saatler"], [{"gun": 2, "saat": 11, "sayi": 1}, {"gun": 4, "saat": 14, "sayi": 1}])
        self.assertEqual(r["doluluk"], round(100 * 50 / (6 * 660)))
        satirlar = self.vt.disa_aktar(date(2026, 12, 7), date(2026, 12, 13))
        self.assertEqual([s[3] for s in satirlar[1:]], ["Can", "Naz", "Ece", "Efe"])
        with self.assertRaises(ValueError):
            self.vt.rapor(date(2025, 1, 1), date(2026, 12, 1))

    def test_doluluk_izin_ve_kapali_saati_saymaz(self):
        self.vt.izin_ekle(1, YARIN, YARIN, "", SIMDI)
        self.assertIsNone(self.vt.rapor(YARIN, YARIN)["doluluk"])

    def test_hafta_ozeti(self):
        self.assertIn("henüz randevu yok", self.de("bu haftanın özeti"))
        self.al("can", datetime(2026, 12, 16, 11))
        self.assertIn("1 randevu, 400 TL", self.de("haftalık özet"))


class Defter(Temel):
    def test_ad_ve_telefon_duzeltme(self):
        id = self.al("can", datetime(2026, 12, 16, 11))
        m = self.vt.musteriler()[0]
        self.assertEqual((m["harcama"], m["son"]), (400, "2026-12-16T11:00"))
        self.assertTrue(self.vt.musteri_duzelt(m["id"], "Can Demir", "0555 111 22 33", SIMDI))
        r = self.vt.randevu(id)
        self.assertEqual((r["ad"], r["telefon"]), ("Can Demir", "05551112233"))
        for ad, tel in (("x", None), ("Can", "123")):
            with self.assertRaises(ValueError):
                self.vt.musteri_duzelt(m["id"], ad, tel, SIMDI)

    def test_dukkan_durumu(self):
        self.assertEqual(self.vt.dukkan_durumu(SIMDI), {"acik": True, "metin": "Şu an açık, kapanış 20:00"})
        self.assertEqual(self.vt.dukkan_durumu(datetime(2026, 12, 15, 21))["metin"], "Şu an kapalı, açılış yarın 09:00")
        self.assertEqual(self.vt.dukkan_durumu(datetime(2026, 12, 19, 21))["metin"], "Şu an kapalı, açılış Pazartesi 09:00")

    def test_gunler_seridi(self):
        self.al("can", datetime(2026, 12, 16, 11))
        g = self.vt.gunler(BUGUN, 7)
        self.assertEqual([x["sayi"] for x in g], [0, 1, 0, 0, 0, 0, 0])
        self.assertEqual([x["acik"] for x in g], [True] * 5 + [False, True])


class SurumGecisi(unittest.TestCase):
    def test_dorduncu_surum_once_yedeklenir(self):
        with tempfile.TemporaryDirectory() as k:
            yol = Path(k) / "randevu.db"
            b = sqlite3.connect(yol)
            for komut in (*SEMA, "INSERT INTO berber(id,ad) VALUES(1,'Usta')", *SEMA3, *SEMA4,
                          "INSERT INTO calisma VALUES(1,2,1,'09:00','20:00')",
                          "INSERT INTO randevu(berber,oturum,ad,hizmetler,fiyat,baslangic,bitis,durum,kaynak)"
                          " VALUES(1,'can','Can','Saç kesimi',400,'2026-12-16T11:00','2026-12-16T11:30','aktif','bot')", "PRAGMA user_version=4"):
                b.execute(komut)
            b.commit()
            b.close()
            vt = Veritabani(yol)
            self.assertEqual(vt.randevularim("can", SIMDI)[0]["ad"], "Can")
            self.assertEqual(len(vt.bos_saatler(YARIN, 30, SIMDI)), 21)
            y = sqlite3.connect(Path(k) / "yedek" / "randevu-surum4-oncesi.db")
            self.assertEqual((y.execute("PRAGMA user_version").fetchone()[0], y.execute("SELECT ad FROM randevu").fetchone()[0]), (4, "Can"))
            y.close()
            Veritabani(yol)
            b = sqlite3.connect(yol)
            self.assertEqual(b.execute("PRAGMA user_version").fetchone()[0], SURUM)
            b.close()


class DevreKesici(unittest.TestCase):
    def setUp(self):
        self.an = [0]
        self.d = model_anlama.Devre(saat=lambda: self.an[0])

    def test_art_arda_hatada_beklemeden_doner(self):
        self.d.olmadi("x")
        self.d.gec()
        self.d.olmadi("x")
        with self.assertRaises(OSError):
            self.d.gec()
        self.an[0] = 61
        self.d.gec()  # bir istek denenir
        with self.assertRaises(OSError):
            self.d.gec()  # o sürerken diğerleri beklemez
        self.d.oldu(1.0)
        self.d.gec()
        self.assertEqual(self.d.bosta(), 0)

    def test_yuklenirken_digerleri_beklemez(self):
        hata = []

        def baska():
            try:
                self.d.gec()
            except OSError:
                hata.append(1)
        with self.d.yukleme():
            self.d.gec()  # yükleyen kendi isteğine takılmaz
            t = threading.Thread(target=baska)
            t.start()
            t.join()
        self.assertEqual(hata, [1])
        self.d.gec()

    def test_sirada_tukenen_sure_model_hatasi_sayilmaz(self):
        def yavas(istek, timeout):
            time.sleep(timeout)
            raise TimeoutError("zaman aşımı")
        with mock.patch.object(model_anlama, "DEVRE", self.d), mock.patch("urllib.request.urlopen", side_effect=yavas), \
                mock.patch.object(model_anlama.time, "monotonic", side_effect=[0, 2.5, 3.6]):
            with self.assertRaises(model_anlama.Yogun):
                with mock.patch.object(model_anlama, "SIRA", mock.MagicMock()) as sira:
                    sira.gir.return_value.__exit__.return_value = False
                    model_anlama._gonder({}, 3)
        self.d.gec()
        self.assertEqual(self.d._hata, 0)

    def test_takilan_model_sohbeti_yavaslatmaz(self):
        with tempfile.TemporaryDirectory() as k, mock.patch.object(model_anlama, "DEVRE", self.d), \
                mock.patch("urllib.request.urlopen", side_effect=TimeoutError("zaman aşımı")) as ac:
            s = Sohbet(Veritabani(Path(k) / "t.db"), model="m")
            for i in range(5):
                self.assertIn("15:00", s.cevapla(f"kisi-{i}", "yarın 3 gibi sakal alabilir miyim", SIMDI))
            self.assertEqual(ac.call_count, 2)


if __name__ == "__main__":
    unittest.main()
