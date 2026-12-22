"""Çalıştırmak için: python -m unittest"""
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import model_anlama
from anlama import ad_bul, anla
from sohbet import Sohbet
from veritabani import Dolu, Gec, Veritabani

SIMDI = datetime(2026, 12, 15, 10, 0)  # Salı
H = [{"id": 1, "ad": "Saç kesimi"}, {"id": 2, "ad": "Sakal tıraşı"}, {"id": 3, "ad": "Fön"}]


class Anlama(unittest.TestCase):
    def test_cumleler(self):
        g = lambda n: f"2026-12-{n:02d}"
        durumlar = [
            ("yarın 3 gibi sakal", g(16), "15:00", [2]), ("2 buçukta müsait misiniz", None, "14:30", []),
            ("yarımda gelsem", None, "12:30", []), ("cumaya değil cumartesiye alalım", g(19), None, []),
            ("saç sakal bi de fön", None, None, [1, 2, 3]), ("haftaya salı üçte saç", g(22), "15:00", [1]),
            ("haftaya cuma", g(25), None, []), ("Perşembe günü saat 11'de saçımı kestircem", g(17), "11:00", [1]),
            ("25 aralık 14.30 sakal", g(25), "14:30", [2]), ("on bir buçukta", None, "11:30", []),
            ("yarn sakl trasi", g(16), None, [2]), ("öbür gün akşam 7de", g(17), "19:00", []),
            ("3'ü çeyrek geçe", None, "15:15", []), ("5'e çeyrek kala", None, "16:45", []),
            ("sabah 9 buçuk", None, "09:30", []), ("pazar gece 11", g(20), "23:00", []),
            ("yarım saat sürer mi", None, None, []), ("bir randevu istiyorum", None, None, []),
            ("3 değil 4 olsun", None, "16:00", []), ("bu akşam sakal", g(15), None, [2]),
            ("ayın 20si", g(20), None, []), ("saçma bir şey", None, None, []), ("salii 17:30", g(15), "17:30", []),
            ("Cuma dörde fön için gelebilir miyim?", g(18), "16:00", [3]),
            ("Ahmet'e yarın saat üçe saç kesimi yaz", g(16), "15:00", [1]), ("iki buçuğa saç kesimi", None, "14:30", [1]),
            ("dört buçuğa sakal", None, "16:30", [2]), ("dördü çeyrek geçe", None, "16:15", []),
            ("on iki buçuğa saç", None, "12:30", [1]), ("üçü de olsun", None, None, []),
            ("cumadaki randevumu pazartesiye al", g(21), None, []), ("üçteki randevumu altıya çeksek", None, "18:00", []),
            ("16.00 yerine 17.30 olur mu", None, "17:30", []), ("iki saat sonra sakal", None, None, [2]),
            ("perşembe saat 15 30 saç", g(17), "15:30", [1]), ("crs günü 4teki", g(16), "16:00", []),
            ("2 gün sonra üçte", g(17), "15:00", []), ("on sekiz aralık on dört otuz", g(18), "14:30", []),
            ("pazar günleri sakal", None, None, [2]), ("sabah altı", None, "06:00", []),
            ("öğleden sonra iki de fön", None, "14:00", [3]),
            ("İKİDE SAÇ", None, "14:00", [1]), ("yarın 30 dakika yeter mi", g(16), None, []),
            ("25 aralığa saç", g(25), None, [1]), ("2 ocağa 3 gibi", "2027-01-02", "15:00", []),
        ]
        for metin, tarih, saat, hizmet in durumlar:
            with self.subTest(metin):
                a = anla(metin, H, SIMDI.date())
                self.assertEqual((a["tarih"], a["saat"], a["hizmetler"]), (tarih, saat, hizmet))

    def test_ad_bulma(self):
        for metin, beklenen in [
            ("Naz olarak yazabilirsiniz, telefon şart değilse vermiyim şimdi.", "Naz"),
            ("Dedim ya adım Naz, Naz diye yazabilirsiniz. Telefon vermicem", "Naz"), ("Naz Yılmaz 05551234567", "Naz Yılmaz"),
            ("Ece diye yazabilirsiniz, az önce demiştim ama olsun. perşembe 17:30'da orda olucam, onaylıyorum.", "Ece"),
            ("İsmim Ece, galiba gözden kaçtı. Ece adına kaydedebilir misiniz", "Ece"), ("İsim: Ece Yılmaz, Telefon: 05551234567", "Ece Yılmaz"),
            ("Derya adına yazabilirsin, telefon şimdilik kalsın.", "Derya"), ("Kerem. Adım Kerem, az önce de dedim ya.", "Kerem"),
            ("Yahu Kerem diyorum ya, Kerem! Sadece Kerem yazıcaksın", "Kerem"), ("can", "can"), ("adim can", "can"),
            ("ben Salim", "Salim"), ("tm Can diye yazabilirsin", "Can"), ("isim sadece Can olcak, tm degil", "Can"), ("tm", None), ("Veli Amca", "Veli Amca"), ("Ayşe Nur Demir", "Ayşe Nur Demir"), ("evet", None),
            ("telefon şart mı", None), ("yazın lütfen", None), ("cuma", None), ("saç sakal", None), ("neden soruyorsunuz ki bunu", None),
        ]:
            with self.subTest(metin):
                self.assertEqual(ad_bul(metin, True), beklenen)
        for metin, beklenen in [("perşembe 17:30'a saç sakal randevu alabilir miyim? Adım Ece.", "Ece"), ("Selam, ben Derya. 25 aralık", "Derya"), ("saç kesimine gelicem, müsait misiniz? Naz ben.", "Naz"), ("Tamam ben.", None),
                                ("yarın 3 gibi sakal", None), ("ben yarın gelicem", None), ("bugün diye bir şey yok", None),
                                ("iki kişi olarak gelicez", None)]:
            with self.subTest(metin):
                self.assertEqual(ad_bul(metin), beklenen)

    def test_aralik(self):
        for metin, beklenen in [("öğleden sonra", ["13:00", "18:00"]), ("7den sonra", ["19:00", "24:00"]),
                                ("2 ile 4 arası", ["14:00", "16:00"]), ("5ten önce", ["00:00", "17:00"]),
                                ("iki ile dört arası", ["14:00", "16:00"]),
                                ("sekizden önce yetişemem", ["20:00", "24:00"]),
                                ("perşembe 18'den önce işten çıkamam", ["18:00", "24:00"]),
                                ("5ten sonra müsait değilim", ["00:00", "17:00"]), ("5ten önce gelirim", ["00:00", "17:00"]),
                                ("üçte mi dörtte mi", ["15:00", "16:00"]), ("16.00-17.30", ["16:00", "17:30"]),
                                ("üç buçuk dört gibi", ["15:30", "16:00"])]:
            with self.subTest(metin):
                a = anla(metin, H, SIMDI.date())
                self.assertEqual((a["saat"], a["aralik"]), (None, beklenen))


class Akis(unittest.TestCase):
    def setUp(self):
        self.dizin = tempfile.TemporaryDirectory()
        self.vt = Veritabani(Path(self.dizin.name) / "t.db")
        self.s = Sohbet(self.vt)

    def tearDown(self):
        self.dizin.cleanup()

    def de(self, *mesajlar, kim="musteri-1"):
        for m in mesajlar:
            son = self.s.cevapla(kim, m, SIMDI)
        return son

    def liste(self, kim="musteri-1"):
        return [(r["baslangic"], r["hizmetler"]) for r in self.vt.randevularim(kim, SIMDI)]

    def test_randevu_alir(self):
        self.assertIn("isimle", self.de("yarın 3 gibi sakal"))
        self.assertIn("Onaylıyor musunuz", self.de("Ali Yılmaz 0532 123 45 67"))
        self.assertEqual(self.liste(), [])  # onaysız kayıt yok
        self.assertIn("kaydedildi", self.de("evet"))
        self.assertEqual(self.liste(), [("2026-12-16T15:00", "Sakal tıraşı")])
        self.assertEqual(self.vt.randevularim("musteri-1", SIMDI)[0]["telefon"], "05321234567")

    def test_dolu_saat_onerilmez(self):
        self.vt.saat_isaretle(date(2026, 12, 16), ["15:00", "15:30"], True, 1, SIMDI)
        c = self.de("yarın 3te saç")
        self.assertIn("15:00 dolu", c)
        self.assertNotIn("15:30", c)
        self.assertIn("14:30", c)
        for m in ["yarın öğleden sonra", "başka saat", "başka", "başka"]:
            c = self.de(m)
            self.assertNotIn("15:00", c)
            self.assertNotIn("15:30", c)
        self.vt.saat_isaretle(date(2026, 12, 16), ["15:00"], False, 1, SIMDI)
        self.assertIn("15:00, Saç kesimi için boş", self.de("3 olsun"))

    def test_kapali_ve_gecmis(self):
        self.assertIn("kapalıyız", self.de("pazar sakal"))
        self.assertIn("geçti", self.de("bugün 09:00 sakal"))
        self.assertIn("uymuyor", self.de("yarın gece 11 sakal"))

    def test_onay_aninda_dolarsa(self):
        self.de("yarın 15:00 sakal", "Ali")
        self.vt.saat_isaretle(date(2026, 12, 16), ["15:00"], True, 1, SIMDI)
        self.assertIn("az önce doldu", self.de("evet"))
        self.assertEqual(self.liste(), [])

    def test_degistir_ve_iptal(self):
        self.de("yarın 15:00 sakal", "Ali", "evet")
        self.assertIn("Yeni randevunuz", self.de("randevumu cumaya alalım"))
        self.de("evet")
        self.assertEqual(self.liste(), [("2026-12-18T15:00", "Sakal tıraşı")])
        self.de("iptal", "iptal etme")
        self.assertEqual(len(self.liste()), 1)
        self.de("iptal", "vazgeçtim")
        self.assertEqual(len(self.liste()), 1)
        self.assertIn("iptal edildi", self.de("gelemiyorum", "evet"))
        self.assertEqual(self.liste(), [])

    def test_baskasinin_randevusu(self):
        self.de("yarın 15:00 sakal", "Ali", "evet")
        self.assertIn("görünmüyor", self.de("iptal", kim="musteri-2"))
        self.assertIn("15:00 dolu", self.de("yarın 15:00 saç", kim="musteri-2"))
        self.assertFalse(self.vt.musteri_iptal(1, "musteri-2", SIMDI))

    def test_konusma(self):
        self.assertIn("Hangi işlemi", self.de("yarın boş yer var mı"))
        self.assertIn("Hangisi size uyar", self.de("saç"))
        self.assertIn("boş", self.de("en erken"))
        self.assertIn("400 TL", self.de("ne kadar bu arada", kim="x"))
        self.assertIn("hangi gün", self.de("gelecek hafta saç olsun", kim="y").lower())
        self.assertIn("22 Aralık", self.de("salı", kim="y"))
        self.assertIn("anlayamadım", self.de("bana şiir yaz", kim="z"))
        self.assertIn("En yakın", self.de("ne zaman müsaitsiniz", kim="q"))

    def test_yakin_saat_ve_iki_kisi(self):
        self.vt.saat_isaretle(date(2026, 12, 16), ["15:00"], True, 1, SIMDI)
        self.de("saat 3te gelsem", "yarın")
        c = self.de("sakal")
        self.assertIn("14:30", c)
        self.assertNotIn("09:00", c)
        self.assertIn("ayrı randevu", self.de("cuma 2 kişi geleceğiz saç", kim="iki"))

    def test_ayni_anda_tek_kayit(self):
        h = self.vt.hizmetler()[:1]
        for onayli, gun in (("0", 16), ("1", 17)):
            self.vt.ayar_yaz("once_sor", onayli)

            def al(i):
                try:
                    return bool(self.vt.randevu_olustur(f"k{i}", "A", None, h, datetime(2026, 12, gun, 15), SIMDI))
                except Dolu:
                    return False
            with ThreadPoolExecutor(12) as p:
                self.assertEqual(sum(p.map(al, range(12))), 1)

    def test_berber_randevuyu_kapatamaz(self):
        self.de("yarın 15:00 sakal", "Ali", "evet")
        self.vt.saat_isaretle(date(2026, 12, 16), ["15:00", "16:00"], True, 1, SIMDI)
        k = {x["saat"]: x["durum"] for x in self.vt.gun_tablosu(date(2026, 12, 16), 1)["kutular"]}
        self.assertEqual((k["15:00"], k["16:00"], k["17:00"]), ("randevu", "dolu", "bos"))

    # --- birden fazla berber ---
    def iki_berber(self):
        self.vt.berber_kaydet("Mehmet", id=1)
        return self.vt.berber_kaydet("Ali")

    def test_iki_berber_ayni_saat(self):
        ali = self.iki_berber()
        self.assertIn("Berber: Mehmet", self.de("yarın 15:00 sakal", "Can"))
        self.de("evet")
        self.assertIn("Berber: Ali", self.de("yarın 15:00 sakal", "Ece", kim="musteri-2"))
        self.de("evet", kim="musteri-2")
        self.assertIn("15:00 dolu", self.de("yarın 15:00 sakal", kim="musteri-3"))
        berberler = [r["berber"] for k in ("musteri-1", "musteri-2") for r in self.vt.randevularim(k, SIMDI)]
        self.assertEqual(berberler, [1, ali])

    def test_berber_secimi(self):
        ali = self.iki_berber()
        self.vt.saat_isaretle(date(2026, 12, 16), ["15:00"], True, 1, SIMDI)
        c = self.de("yarın 3te Mehmet ustaya sakal")
        self.assertIn("Mehmet için dolu. Ali o saatte boş", c)
        self.assertIn("15:00", self.de("Ali olsun"))
        self.assertIn("Berber: Ali", self.de("Mehmet"))  # isim sorulunca müşterinin kendi adıdır
        self.de("evet")
        r = self.vt.randevularim("musteri-1", SIMDI)[0]
        self.assertEqual((r["berber"], r["ad"]), (ali, "Mehmet"))

    def test_berber_calisma_gunu(self):
        ali = self.iki_berber()
        self.vt.calisma_kaydet(ali, 2, False, "09:00", "20:00")  # Ali çarşamba çalışmaz
        self.assertIn("Ali çalışmıyor", self.de("yarın Ali ustaya saç"))
        self.assertIn("boş saatler", self.de("yarın saç", kim="b"))

    # --- önce bana sor ---
    def bekleyen(self):
        return self.vt.ozet(date(2026, 12, 16))["bekleyen"]

    def test_onay_akisi(self):
        self.vt.ayar_yaz("once_sor", "1")
        self.assertIn("ilettim", self.de("yarın 15:00 sakal", "Can", "evet"))
        self.assertIn("15:00 dolu", self.de("yarın 15:00 sakal", kim="musteri-2"))
        self.assertIn("onay bekliyor", self.de("randevum ne zaman"))
        id = self.bekleyen()[0]["id"]
        self.assertTrue(self.vt.karar_ver(id, True, SIMDI))
        self.assertFalse(self.vt.karar_ver(id, False, SIMDI))  # ikinci dokunuş bir şey değiştirmez
        self.assertEqual(len(self.liste()), 1)
        mesajlar = self.vt.bildirim_al("musteri-1", SIMDI)
        self.assertEqual(len(mesajlar), 1)
        self.assertIn("onaylandı: 16 Aralık Çarşamba 15:00", mesajlar[0])
        self.assertEqual(self.vt.bildirim_al("musteri-1", SIMDI), [])

    def test_red_saati_acar(self):
        self.vt.ayar_yaz("once_sor", "1")
        self.de("yarın 15:00 sakal", "Can", "evet")
        self.vt.karar_ver(self.bekleyen()[0]["id"], False, SIMDI)
        self.assertIn("15:00, Sakal tıraşı için boş", self.de("yarın 15:00 sakal", kim="musteri-2"))
        self.assertIn("uymadı", self.vt.bildirim_al("musteri-1", SIMDI)[0])

    def test_degisiklik_onaylanana_kadar_eskisi_durur(self):
        self.de("yarın 15:00 sakal", "Can", "evet")
        self.vt.ayar_yaz("once_sor", "1")
        self.assertIn("önceki randevunuz geçerli", self.de("randevumu 17:00ye alalım", "evet"))
        self.assertEqual(len(self.liste()), 2)
        self.assertEqual(self.bekleyen()[0]["eski_baslangic"], "2026-12-16T15:00")
        self.vt.karar_ver(self.bekleyen()[0]["id"], False, SIMDI)
        self.assertEqual(self.liste(), [("2026-12-16T15:00", "Sakal tıraşı")])
        self.assertIn("olduğu gibi duruyor", self.vt.bildirim_al("musteri-1", SIMDI)[0])
        self.de("randevumu 18:00e alalım", "evet")
        self.vt.karar_ver(self.bekleyen()[0]["id"], True, SIMDI)
        self.assertEqual(self.liste(), [("2026-12-16T18:00", "Sakal tıraşı")])

    def test_yanitsiz_istek_duser(self):
        self.vt.ayar_yaz("once_sor", "1")
        self.de("bugün 15:00 sakal", "Can", "evet")
        self.assertEqual(self.vt.suresi_dolanlar(datetime(2026, 12, 15, 10, 59)), 0)
        self.assertEqual(self.vt.suresi_dolanlar(datetime(2026, 12, 15, 11, 0)), 1)
        self.assertEqual(self.liste(), [])
        self.assertIn("zamanında yanıt gelmedi", self.vt.bildirim_al("musteri-1", SIMDI)[0])

    def test_gece_gelen_istek_sabah_yanitlanabilir(self):
        self.vt.ayar_yaz("once_sor", "1")
        gece = datetime(2026, 12, 15, 23, 0)
        for m in ("yarın 15:00 sakal", "Can", "evet"):
            self.s.cevapla("musteri-1", m, gece)
        self.assertEqual(self.vt.suresi_dolanlar(datetime(2026, 12, 16, 9, 59)), 0)
        self.assertEqual(self.vt.suresi_dolanlar(datetime(2026, 12, 16, 10, 0)), 1)

    def test_istek_siniri(self):
        self.vt.ayar_yaz("once_sor", "1")
        self.de("yarın 10:00 sakal", "Can", "evet", "yarın 11:00 sakal", "evet")
        self.assertIn("önce birini iptal", self.de("yarın 12:00 sakal", "evet"))
        self.assertEqual(len(self.liste()), 2)

    # --- bekleme listesi ---
    YARIN = date(2026, 12, 16)

    def doldur(self, bosluk=()):
        saatler = [f"{s:02d}:{d}" for s in range(9, 20) for d in ("00", "30")]
        self.vt.saat_isaretle(self.YARIN, [s for s in saatler if s not in bosluk], True, 1, SIMDI)

    def siraya(self, kim, ad, istek="yarın 15:00 sakal"):
        return self.de(istek, "listeye al", ad, kim=kim)

    def test_siradakine_teklif_ve_kabul(self):
        self.doldur()
        self.assertIn("listeye al", self.de("yarın 15:00 sakal"))
        self.assertIn("Sizi sıraya yazdım: 16 Aralık Çarşamba, 14:30-15:30", self.de("listeye al", "Can"))
        self.siraya("musteri-2", "Ece")
        self.vt.bekleme_isle(SIMDI)
        self.assertEqual(self.vt.bildirim_al("musteri-1", SIMDI), [])
        self.vt.saat_isaretle(self.YARIN, ["15:00"], False, 1, SIMDI)
        self.vt.bekleme_isle(SIMDI)
        self.vt.bekleme_isle(SIMDI)  # yeniden çalışması ikinci kişiye aynı saati teklif etmez
        self.assertIn("yer açıldı: 16 Aralık Çarşamba 15:00", self.vt.bildirim_al("musteri-1", SIMDI)[0])
        self.assertEqual(self.vt.bildirim_al("musteri-2", SIMDI), [])
        self.assertIn("boş yerimiz kalmadı", self.de("yarın 15:00 sakal", kim="musteri-3"))  # saat tutuluyor
        self.assertIn("kaydedildi", self.de("evet"))
        self.assertEqual(self.liste(), [("2026-12-16T15:00", "Sakal tıraşı")])
        self.assertIn("anlayamadım", self.de("evet", kim="musteri-2"))

    def test_yanitsiz_teklif_sonrakine_gecer(self):
        self.doldur()
        self.siraya("musteri-1", "Can"), self.siraya("musteri-2", "Ece")
        self.vt.saat_isaretle(self.YARIN, ["15:00"], False, 1, SIMDI)
        self.vt.bekleme_isle(SIMDI)
        sonra = SIMDI + timedelta(minutes=10)
        self.vt.bekleme_isle(sonra)
        self.assertIn("sıradakine verdim", self.vt.bildirim_al("musteri-1", sonra)[-1])
        self.assertIn("yer açıldı", self.vt.bildirim_al("musteri-2", sonra)[0])
        self.assertIn("süre doldu", self.s.cevapla("musteri-1", "evet", sonra))  # geç gelen evet
        self.assertIn("kaydedildi", self.s.cevapla("musteri-2", "evet", sonra))
        self.assertEqual((self.liste("musteri-1"), len(self.liste("musteri-2"))), ([], 1))

    def test_hayir_sirayi_korur_ayni_saati_yinelemez(self):
        self.doldur()
        self.siraya("musteri-1", "Can")
        self.vt.saat_isaretle(self.YARIN, ["15:00"], False, 1, SIMDI)
        self.vt.bekleme_isle(SIMDI)
        self.vt.bildirim_al("musteri-1", SIMDI)
        self.assertIn("Sıranız duruyor", self.de("hayır"))
        self.vt.bekleme_isle(SIMDI)
        self.assertEqual(self.vt.bildirim_al("musteri-1", SIMDI), [])
        self.vt.saat_isaretle(self.YARIN, ["14:30"], False, 1, SIMDI)
        self.vt.bekleme_isle(SIMDI)
        self.assertIn("14:30", self.vt.bildirim_al("musteri-1", SIMDI)[0])
        self.assertIn("çıkardım", self.de("listeden çık"))

    def test_islem_sigmazsa_teklif_edilmez(self):
        self.doldur()
        self.siraya("musteri-1", "Can", "yarın 15:00 saç sakal")  # 50 dakika
        self.vt.saat_isaretle(self.YARIN, ["15:00"], False, 1, SIMDI)
        self.vt.bekleme_isle(SIMDI)
        self.assertEqual(self.vt.bildirim_al("musteri-1", SIMDI), [])
        self.vt.saat_isaretle(self.YARIN, ["15:30"], False, 1, SIMDI)
        self.vt.bekleme_isle(SIMDI)
        self.assertEqual(len(self.vt.bildirim_al("musteri-1", SIMDI)), 1)

    def test_gece_son_dakika_ve_mesgulken_teklif_yok(self):
        self.doldur()
        self.siraya("musteri-1", "Can")
        self.vt.saat_isaretle(self.YARIN, ["15:00"], False, 1, SIMDI)
        for an in (datetime(2026, 12, 15, 23, 30), datetime(2026, 12, 16, 14, 31)):
            self.vt.bekleme_isle(an)
            self.assertEqual(self.vt.bildirim_al("musteri-1", an), [])
        self.de("cuma 10:00 fön")  # özet gösterildi, bot "evet" bekliyor
        self.vt.bekleme_isle(SIMDI)
        self.assertEqual(self.vt.bildirim_al("musteri-1", SIMDI), [])
        self.de("evet")
        self.assertEqual(self.liste(), [("2026-12-18T10:00", "Fön")])
        self.vt.bekleme_isle(SIMDI)
        self.assertEqual(len(self.vt.bildirim_al("musteri-1", SIMDI)), 1)

    def test_o_gun_randevusu_varsa_siradan_duser(self):
        self.doldur(bosluk=("10:00",))
        self.siraya("musteri-1", "Can")
        self.de("yarın 10:00 sakal", "evet")
        self.vt.saat_isaretle(self.YARIN, ["15:00"], False, 1, SIMDI)
        self.vt.bekleme_isle(SIMDI)
        self.assertEqual(self.vt.bildirim_al("musteri-1", SIMDI), [])
        self.assertEqual(self.vt.bekleme_listesi(SIMDI), [])

    def test_berber_teklif_edilen_saati_kapatabilir(self):
        self.doldur()
        self.siraya("musteri-1", "Can")
        self.vt.saat_isaretle(self.YARIN, ["15:00"], False, 1, SIMDI)
        self.vt.bekleme_isle(SIMDI)
        self.vt.saat_isaretle(self.YARIN, ["15:00"], True, 1, SIMDI)
        self.assertIn("kapatıldı", self.vt.bildirim_al("musteri-1", SIMDI)[-1])
        self.de("evet")
        self.assertEqual(self.liste(), [])

    # --- hatırlatma, gizlilik, yedek ---
    def test_hatirlatma(self):
        self.vt.randevu_olustur("musteri-1", "Can", None, self.vt.hizmetler()[:1], datetime(2026, 12, 17, 15), SIMDI)
        self.vt.randevu_olustur("musteri-2", "Ece", None, self.vt.hizmetler()[:1], datetime(2026, 12, 15, 15), SIMDI)
        self.vt.hatirlatma_uret(SIMDI)
        self.assertEqual(self.vt.bildirim_al("musteri-2", SIMDI), [])  # beş saat kala alınan randevuya "yarın" denmez
        gun, saat = datetime(2026, 12, 16, 15, 0), datetime(2026, 12, 17, 14, 0)
        for an in (gun, gun + timedelta(minutes=1), saat):
            self.vt.hatirlatma_uret(an)
        self.assertEqual(len(self.vt.bildirim_al("musteri-1", saat)), 2)
        self.vt.hatirlatma_uret(datetime(2026, 12, 15, 14, 45))  # bilgisayar kapalıydı, vakti geçti
        self.assertEqual(self.vt.bildirim_al("musteri-2", SIMDI), [])

    def test_musteri_silme(self):
        self.de("yarın 15:00 sakal", "Can 0532 123 45 67", "evet")
        id = self.vt.musteriler()[0]["id"]
        with self.assertRaises(ValueError):
            self.vt.musteri_sil(id, SIMDI)
        self.de("iptal", "evet")
        self.assertTrue(self.vt.musteri_sil(id, SIMDI))
        with self.vt.baglan() as b:
            hepsi = " ".join(str(tuple(r)) for t in ("musteri", "randevu", "konusma", "bildirim", "bekleme")
                             for r in b.execute(f"SELECT * FROM {t}"))
        for iz in ("Can", "05321234567", "musteri-1"):
            self.assertNotIn(iz, hepsi)

    def test_yedekten_donus(self):
        self.de("yarın 15:00 sakal", "Can", "evet")
        klasor = Path(self.dizin.name) / "yedek"
        dosya = self.vt.yedekle(klasor, SIMDI)
        self.assertIsNone(self.vt.yedekle(klasor, SIMDI))
        self.assertEqual(len(Veritabani(dosya).randevularim("musteri-1", SIMDI)), 1)
        for g in range(1, 20):
            self.vt.yedekle(klasor, SIMDI + timedelta(days=g))
        self.assertEqual(len(list(klasor.iterdir())), 14)

    # --- esnaf tarafı ---
    def test_kapidan_gelen_ve_toplam(self):
        h = {x["ad"]: x for x in self.vt.hizmetler()}
        self.de("bugün 15:00 sakal", "Can", "evet")
        with self.assertRaises(Dolu):
            self.vt.esnaf_randevu(1, [h["Saç kesimi"]], datetime(2026, 12, 15, 14, 45), SIMDI, kaynak="kapi")
        id = self.vt.esnaf_randevu(1, [h["Saç kesimi"]], SIMDI, SIMDI, kaynak="kapi")
        self.vt.esnaf_randevu(1, [h["Fön"]], datetime(2026, 12, 15, 12), SIMDI, ad="Naz", telefon="532 111 22 33")
        o = self.vt.ozet(SIMDI.date())
        self.assertEqual((o["toplam"], len(o["randevular"]), o["randevular"][0]["ad"]), (750, 3, "Kapıdan gelen"))
        self.vt.durum_isaretle(id, "gelmedi", SIMDI)
        self.assertEqual(self.vt.ozet(SIMDI.date())["toplam"], 350)
        self.vt.esnaf_randevu(1, [h["Fön"]], SIMDI, SIMDI, kaynak="kapi")  # gelmeyenin saati boşalır
        with self.assertRaises(Dolu):
            self.vt.durum_isaretle(id, "aktif", SIMDI)
        self.assertEqual([m["ad"] for m in self.vt.musteriler("0532111")], ["Naz"])

    def test_esnaf_iptali_haber_verir(self):
        self.de("yarın 15:00 sakal", "Can", "evet")
        self.assertTrue(self.vt.esnaf_iptal(1, SIMDI))
        self.assertFalse(self.vt.esnaf_iptal(1, SIMDI))
        self.assertIn("iptal edildi", self.vt.bildirim_al("musteri-1", SIMDI)[0])

    def test_gec_iptal(self):
        self.de("bugün 15:00 sakal", "Can", "evet")
        gec = datetime(2026, 12, 15, 14, 1)
        self.assertIn("dükkânı arayın", self.s.cevapla("musteri-1", "iptal", gec))
        self.assertIn("dükkânı arayın", self.s.cevapla("musteri-1", "randevumu yarına alalım", gec))
        with self.assertRaises(Gec):
            self.vt.musteri_iptal(1, "musteri-1", gec)
        self.assertIn("iptal edeyim mi", self.s.cevapla("musteri-1", "iptal", gec - timedelta(minutes=1)))

    def test_listeden_dogru_randevu(self):
        self.de("yarın 10:00 sakal", "Can", "evet", "cuma 11:00 saç", "evet", "cuma 16:00 fön", "evet")
        c = self.de("cuma randevumu iptal et")
        self.assertIn("1. 18 Aralık Cuma 11:00", c)
        self.assertIn("11:00, Saç kesimi", self.de("1"))
        self.de("evet")
        self.assertEqual([x[0][11:] for x in self.liste()], ["10:00", "16:00"])
        self.assertIn("Numarasını", self.de("randevumu 17:00ye alalım"))
        self.assertIn("18 Aralık Cuma, saat 17:00", self.de("2"))

    def test_ad_cumle_icinde(self):
        self.assertIn("• Ece", self.de("perşembe 17:30'a saç sakal istiyorum, adım Ece."))
        self.de("perşembe 15:00 fön", kim="musteri-2")
        c = self.de("Naz olarak yazabilirsiniz, perşembe 15:00'e gelicem, telefon vermiyim", kim="musteri-2")
        self.assertIn("• Naz\nOnaylıyor musunuz", c)
        self.de("cuma 15:00 fön", kim="musteri-3")
        self.assertIn("Yalnızca adınızı", self.de("telefon şart mı", kim="musteri-3"))
        self.assertIn("• Can", self.de("can", kim="musteri-3"))

    def test_ozeti_yineleyen_onay(self):
        self.de("pazartesi 11:30 saç", "Can")
        c = self.de("Evet, 21 Aralık Pazartesi saat 11:30 saç kesimi benim için uygundur, onaylıyorum, teşekkür ederim.")
        self.assertIn("kaydedildi", c)
        self.de("cuma 10:00 fön")
        self.assertIn("saat 11:00", self.de("evet ama 11:00 olsun"))  # farklı saat onay sayılmaz
        self.assertIn("Saç kesimi", self.de("tamam ama saç olsun"))
        self.assertEqual(len(self.liste()), 1)

    def test_onayda_ad_duzeltme(self):
        self.de("yarın 15:00 sakal", "Cam")
        c = self.de("isim Can olacak, onun dışında her şey tamam")
        self.assertIn("• Can\nOnaylıyor musunuz", c)
        self.assertIn("kaydedildi", self.de("evet"))

    def test_bugun_iki_saat_sonra(self):
        self.assertIn("12:00, Sakal tıraşı için boş", self.de("bugun iki saat sonra sakal tirasi icin yer var mi"))

    def test_goreli_saat(self):
        self.assertIn("12:00, Sakal tıraşı için boş", self.de("iki saat sonra sakal"))  # şimdi 10:00
        self.assertIn("12:30", self.de("yarım saat sonra olsa", "Can"))
        self.de("evet")
        self.assertIn("saat 13:30", self.de("randevumu bir saat ileri alabilir miyim"))
        self.de("evet")
        self.assertIn("saat 13:00", self.de("randevumu yarım saat öne alalım"))
        self.de("evet")
        self.assertEqual([x[0] for x in self.liste()], ["2026-12-15T13:00"])

    def test_fiyat_degisirse_yeniden_sorar(self):
        self.de("yarın 15:00 sakal", "Can")
        self.vt.hizmet_kaydet("Sakal tıraşı", 20, 250, id=2)
        self.assertIn("250 TL", self.de("evet"))
        self.assertEqual(self.liste(), [])

    def test_son_berber_kapatilamaz(self):
        with self.assertRaises(ValueError):
            self.vt.berber_kaydet("Usta", aktif=False, id=1)


class ModelleSohbet(unittest.TestCase):
    """Ollama gerekmez: modelin yanıtı taklit edilir, kodun ona nasıl davrandığı sınanır."""

    def setUp(self):
        self.dizin = tempfile.TemporaryDirectory()
        self.vt = Veritabani(Path(self.dizin.name) / "t.db")
        self.s = Sohbet(self.vt, model="taklit")
        self.yanit, self.cagri = {}, []
        eski = model_anlama.sor

        def sor(metin, *_, **__):
            self.cagri.append(metin)
            y = self.yanit.get(metin)
            if y is None:
                raise model_anlama.ModelHatasi("kapalı")
            return {"niyet": y[0], "hizmetler": y[1], "berber": "yok", "gun_sozu": y[2], "saat_sozu": y[3]}, {}
        model_anlama.sor = sor
        self.addCleanup(setattr, model_anlama, "sor", eski)
        self.addCleanup(self.dizin.cleanup)

    def de(self, *mesajlar):
        for m in mesajlar:
            son = self.s.cevapla("musteri-1", m, SIMDI)
        return son

    def test_model_anlar_kod_hesaplar(self):
        m = "ehliyet fotosu cekinicem yarın altida saclara bi el atin"
        self.yanit[m] = ("randevu_al", ["Saç kesimi"], "yarın", "altıda")
        self.assertIn("18:00, Saç kesimi için boş", self.de(m))

    def test_model_haftaya_sozunu_atlasa_da_gun_dogru(self):
        for m, gun in (("haftaya çarşamba fön istiyorum ya", "23 Aralık"), ("çarşamba haftaya fön olsa keşke", "23 Aralık"),
                       ("önümüzdeki salı fön çektirsem diyorum", "22 Aralık")):
            self.yanit[m] = ("randevu_al", ["Fön"], "salı" if "salı" in m else "çarşamba", "")
            self.assertIn(gun, self.s.cevapla(m[:8], m, SIMDI))

    def test_acik_tarih_modelden_once_gelir(self):
        m = "pazar dinlenmek lazım tabii, peki 21 Aralık Pazartesi öğlen 12:30 saç olur mu"
        self.yanit[m] = ("musaitlik_sor", ["Saç kesimi"], "pazar", "öğlen 12:30")
        self.assertIn("21 Aralık Pazartesi 12:30", self.de(m))

    def test_model_kapaliyken_kurallar(self):
        self.assertIn("15:00, Sakal tıraşı için boş", self.de("yarın 3 gibi sakal"))

    def test_uydurulan_saat_kullanilmaz(self):
        self.yanit["yarın saçımı kestircem"] = ("randevu_al", ["Saç kesimi"], "yarın", "akşam sekizde")
        self.assertIn("boş saatler", self.de("yarın saçımı kestircem"))

    def test_onayi_yalniz_kural_verir(self):
        self.de("yarın 15:00 sakal", "Can")
        m = "bilmem ki nasıl yapsak acaba"
        self.yanit[m] = ("onay", [], "", "")
        self.de(m)
        self.assertEqual(self.vt.randevularim("musteri-1", SIMDI), [])
        self.cagri.clear()
        self.assertIn("kaydedildi", self.de("evet"))
        self.assertEqual(self.cagri, [])  # kısa yanıtlarda model beklenmez

    def test_dolu_saati_model_acamaz(self):
        self.vt.saat_isaretle(date(2026, 12, 16), ["18:00"], True, 1, SIMDI)
        m = "yarın altida saclara bi el atin"
        self.yanit[m] = ("randevu_al", ["Saç kesimi"], "yarın", "altida")
        self.assertIn("18:00 dolu", self.de(m))


class Hafiza(unittest.TestCase):
    """Müşteri kartı: ad ve geçmiş randevular veritabanından gelir, herkes yalnızca kendininkini görür."""
    SONRA = datetime(2026, 12, 21, 11, 0)  # Pazartesi

    def setUp(self):
        self.dizin = tempfile.TemporaryDirectory()
        self.addCleanup(self.dizin.cleanup)
        self.vt = Veritabani(Path(self.dizin.name) / "t.db")
        self.s = Sohbet(self.vt)
        for gun, istek in ((1, "2 Aralık 15:00 saç"), (1, "9 Aralık 15:00 saç"), (15, "18 Aralık 17:00 sakal")):
            for m in ("adım Ozan", istek, "evet"):
                self.s.cevapla("musteri-1", m, datetime(2026, 12, gun, 10, 0))

    def de(self, *mesajlar, kim="musteri-1", an=None):
        for m in mesajlar:
            son = Sohbet(self.vt).cevapla(kim, m, an or self.SONRA)  # her seferinde yeni nesne: bot kapanıp açılmış gibi
        return son

    def test_adini_hatirlar(self):
        for m in ("adım neydi", "benim adım ne", "adımı biliyor musun", "beni hatırlıyor musun", "kimin adına kayıtlıyım"):
            with self.subTest(m):
                self.assertEqual(self.de(m), "Adınız Ozan.")
        self.assertIn("henüz bilmiyorum", self.de("adım neydi", kim="musteri-2"))

    def test_gecmisini_soyler(self):
        for m in ("geçen hafta ne yaptırmıştım", "geçmiş randevularım", "en son ne zaman gelmiştim"):
            with self.subTest(m):
                y = self.de(m)
                self.assertLess(y.index("18 Aralık Cuma 17:00, Sakal tıraşı"), y.index("9 Aralık Çarşamba 15:00, Saç kesimi"))
        self.assertNotIn("18 Aralık", self.de("geçen hafta ne yaptırmıştım", an=SIMDI))  # henüz gelmemiş randevu geçmiş değildir
        y = self.de("geçen hafta ne yaptırmıştım", kim="musteri-2")
        self.assertIn("geçmiş bir randevunuz görünmüyor", y)
        self.assertNotIn("Sakal", y)

    def test_her_zamanki(self):
        self.assertIn("Saç kesimi, 400", self.de("her zamankinden olsun yarın 16:00"))  # en sık
        self.assertEqual(len(self.vt.randevularim("musteri-1", self.SONRA)), 0)  # onaysız yazılmaz
        self.de("evet")
        self.assertEqual([r["hizmetler"] for r in self.vt.randevularim("musteri-1", self.SONRA)], ["Saç kesimi"])

    def test_gecen_seferki(self):
        self.assertIn("Sakal tıraşı, 200", self.de("geçen seferki gibi olsun cuma 17:00"))
        self.assertIn("kayıtlarımda bulamadım", self.de("her zamankinden olsun", kim="musteri-2"))

    def test_yeni_istek_gecmis_sorusu_sanilmaz(self):
        self.assertIn("görünmüyor", self.de("geçen hafta aldığım randevuyu iptal edebilir miyim"))
        self.assertIn("25 Aralık Cuma", self.de("geçen hafta saçımı kestirdim bu cuma sakal olur mu"))

    def test_onay_beklerken_sorulursa_randevu_kaybolmaz(self):
        self.assertIn("\"evet\" yazmanız yeterli", self.de("yarın 16:00 sakal", "adım neydi"))
        self.assertIn("kaydedildi", self.de("evet"))

    def test_iptal_sorusu_arasinda_evet_silmez(self):
        self.de("yarın 16:00 sakal", "evet", "randevumu iptal et", "adım neydi", "evet")
        self.assertEqual(len(self.vt.randevularim("musteri-1", self.SONRA)), 1)

    def test_silinen_musteri_hatirlanmaz(self):
        self.vt.musteri_sil(self.vt.musteri_bul("musteri-1"), self.SONRA)
        self.assertIn("henüz bilmiyorum", self.de("adım neydi"))
        self.assertIn("görünmüyor", self.de("geçmiş randevularım"))


class Gecis(unittest.TestCase):
    def test_eski_veritabani_tasinir(self):
        with tempfile.TemporaryDirectory() as dizin:
            yol = Path(dizin) / "eski.db"
            b = sqlite3.connect(yol)
            b.executescript("""
            CREATE TABLE hizmet(id INTEGER PRIMARY KEY, ad TEXT, sure INTEGER, fiyat INTEGER, aktif INTEGER DEFAULT 1);
            CREATE TABLE calisma(gun INTEGER PRIMARY KEY, acik INTEGER, acilis TEXT, kapanis TEXT);
            CREATE TABLE kapali(id INTEGER PRIMARY KEY, baslangic TEXT UNIQUE, bitis TEXT);
            CREATE TABLE randevu(id INTEGER PRIMARY KEY, oturum TEXT, ad TEXT, telefon TEXT, hizmetler TEXT,
              fiyat INTEGER, baslangic TEXT, bitis TEXT, durum TEXT DEFAULT 'aktif');
            CREATE INDEX randevu_zaman ON randevu(durum, baslangic);
            CREATE TABLE konusma(oturum TEXT PRIMARY KEY, durum TEXT);
            INSERT INTO hizmet VALUES(1,'Saç',45,500,1),(2,'Sakal',20,250,0);
            INSERT INTO calisma VALUES(0,1,'10:00','18:00'),(1,1,'10:00','18:00'),(2,1,'10:00','18:00'),
              (3,1,'10:00','18:00'),(4,1,'10:00','18:00'),(5,0,'10:00','18:00'),(6,0,'10:00','18:00');
            INSERT INTO kapali VALUES(1,'2026-12-16T12:00','2026-12-16T12:30');
            INSERT INTO randevu VALUES(1,'a','Can','05321112233','Saç',500,'2026-12-16T15:00','2026-12-16T15:45','aktif'),
              (2,'a','Can',NULL,'Saç',500,'2026-12-17T15:00','2026-12-17T15:45','iptal');
            INSERT INTO konusma VALUES('a','{"bekleyen":"onay","hizmetler":[1],"tarih":"2026-12-18","saat":"15:00","ad":"Can"}');
            """)
            b.close()
            vt = Veritabani(yol)
            Veritabani(yol)  # ikinci açılış yeniden taşımaz
            self.assertEqual([r["baslangic"] for r in vt.randevularim("a", SIMDI)], ["2026-12-16T15:00"])
            self.assertEqual(len(vt.hizmetler(True)), 2)
            self.assertEqual(vt.calisma(1)[0]["acilis"], "10:00")
            self.assertEqual([m["ad"] for m in vt.musteriler()], ["Can"])
            k = {x["saat"]: x["durum"] for x in vt.gun_tablosu(date(2026, 12, 16), 1)["kutular"]}
            self.assertEqual((k["12:00"], k["15:30"], k["16:00"]), ("dolu", "randevu", "bos"))
            self.assertIn("Onaylıyor musunuz", Sohbet(vt).cevapla("a", "evet", SIMDI))


if __name__ == "__main__":
    unittest.main()
