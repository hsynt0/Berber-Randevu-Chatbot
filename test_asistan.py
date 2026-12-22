"""Berberle konuşan asistan. Model taklit edilir; asıl sınanan, modelin yanıldığı yerde takvimin korunmasıdır."""
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

import model_anlama
from anlama import anla
from asistan import Asistan
from sekreter import Sekreter
from sohbet import Sohbet
from veritabani import Dolu, Veritabani

SIMDI = datetime(2026, 12, 15, 14, 0)  # Salı
YARIN, CUMA = date(2026, 12, 16), date(2026, 12, 18)


def is_(ad, no=0, kim="", hizmetler=(), gun="", saat=""):
    return {"is": ad, "no": no, "ad": kim, "hizmetler": list(hizmetler), "berber": "yok", "gun_sozu": gun, "saat_sozu": saat}


class Temel(unittest.TestCase):
    def setUp(self):
        self.dizin = tempfile.TemporaryDirectory()
        self.addCleanup(self.dizin.cleanup)
        self.vt = Veritabani(Path(self.dizin.name) / "t.db")
        self.h = {h["ad"]: h for h in self.vt.hizmetler()}

    def yaz(self, ad, an, *hizmetler, oturum=None):
        hizmetler = [self.h[x] for x in hizmetler or ("Fön",)]
        if oturum:
            return self.vt.randevu_olustur(oturum, ad, None, hizmetler, an, SIMDI)["id"]
        return self.vt.esnaf_randevu(1, hizmetler, an, SIMDI, ad)

    def gun(self, g):
        return [(r["baslangic"][11:], r["ad"]) for r in self.vt.ozet(g)["randevular"]]


class Konusma(Temel):
    def setUp(self):
        super().setUp()
        self.plan, self.sozler, self.bilgi = [], [], ""
        self.s = Asistan(self.vt, "taklit", Sekreter(self.vt))

        def anlat(mesaj, bilgi, *a):
            self.bilgi = bilgi
            return self.sozler.pop(0) if self.sozler else None
        for ad, f in (("planla", lambda *a: self.plan), ("anlat", anlat)):
            p = mock.patch("asistan." + ad, f)
            p.start()
            self.addCleanup(p.stop)

    def de(self, mesaj, plan=(), *sozler, simdi=SIMDI):
        self.plan, self.sozler = None if plan is None else list(plan), list(sozler)
        return self.s.cevapla(7, mesaj, simdi)

    def test_iki_is_birlikte(self):
        self.yaz("Hasan", datetime(2026, 12, 16, 15), "Saç kesimi", "Sakal tıraşı", oturum="tg-5")
        c = self.de("yarın saat 3'teki randevuyu 1 saat sonraya aktar saat 3'e de Ahmet'i koy",
                    [is_("ekle", kim="Ahmet", saat="saat 3'e"), is_("tasi", 1, gun="yarın", saat="1 saat sonraya")])
        self.assertIn("işlem belirtilmedi yazılacak", c)
        self.assertEqual(self.gun(YARIN), [("15:00", "Hasan")])
        c = self.de("saç kesimi")
        self.assertIn("1. Hasan: Yarın (16 Aralık Çarşamba) 15:00 randevusu 16:00", c)  # yer açan iş önce
        self.assertIn("Hasan için haberi ben", c)
        self.assertEqual(self.gun(YARIN), [("15:00", "Hasan")])  # onaydan önce takvim değişmez
        self.assertEqual(self.vt.bildirim_al("tg-5", SIMDI), [])
        self.assertIn("alındı", self.de("tamam yap"))
        self.assertEqual(self.gun(YARIN), [("15:00", "Ahmet"), ("16:00", "Hasan")])
        self.assertIn("16:00 saatine alındı", self.vt.bildirim_al("tg-5", SIMDI)[0])

    def test_hepsi_veya_hicbiri(self):
        self.yaz("Can", datetime(2026, 12, 16, 15))
        self.de("can'ı iptal et yarın 11'e ece fön", [is_("iptal", 1, "can"), is_("ekle", 0, "ece", ["Fön"], "yarın", "11'e")])
        self.yaz("Araya Giren", datetime(2026, 12, 16, 11))
        self.assertIn("hiçbirini yapmadım", self.de("evet"))
        self.assertEqual(self.gun(YARIN), [("11:00", "Araya Giren"), ("15:00", "Can")])

    def test_gunun_tum_randevulari(self):
        self.yaz("Ece", datetime(2026, 12, 16, 11))
        self.yaz("Hasan", datetime(2026, 12, 16, 15), oturum="tg-5")
        self.yaz("Ozan", datetime(2026, 12, 18, 12))
        c = self.de("yarın için tüm randevuları sil iptal olanlara mesaj gönder", [is_("iptal", gun="yarın")])
        self.assertIn("1. Ece", c)
        self.assertIn("2. Hasan", c)
        self.assertIn("Ece bota hiç yazmadığı için", self.de("et"))
        self.assertEqual((self.gun(YARIN), len(self.gun(CUMA))), ([], 1))
        self.assertIn("iptal edildi", self.vt.bildirim_al("tg-5", SIMDI)[0])

    def test_bugunu_sil_yarina_dokunmaz(self):
        self.yaz("Ece", datetime(2026, 12, 16, 11))
        c = self.de("bugün için tüm randevuları sil", [is_("iptal"), is_("iptal", 1)])  # model yarınkini seçti
        self.assertIn("iptal edilecek randevu yok", c)
        self.de("evet")
        self.assertEqual(len(self.gun(YARIN)), 1)

    def test_ad_ekten_ayrilir(self):
        for saat, (m, model_adi, ad) in enumerate((("veliyi", "veliy", "Veli"), ("korayı", "koray", "Koray"), ("ayşeyi", "ayşey", "Ayşe"), ("Can'ı", "Can", "Can"),
                                                ("yasine", "yasine", "Yasin"), ("emreye", "emreye", "Emre"), ("emre", "emre", "Emre"), ("merte", "merte", "Mert"),
                                                ("mustafa", "mustafa", "Mustafa")), 10):
            with self.subTest(m):
                c = self.de(f"yarın {saat}:00 {m} yaz fön", [is_("ekle", 0, model_adi, ["Fön"], "yarın", f"{saat}:00")])
                self.assertRegex(c, rf"^Yazdım. {ad}( \(yeni müşteri\))?:")

    def test_yalnizca_kapanan_saatteki_randevular_tasinir(self):
        self.yaz("Ece", datetime(2026, 12, 16, 11))
        self.yaz("Can", datetime(2026, 12, 16, 15))
        c = self.de("yarın öğleden sonra yokum randevuları cumaya al", [
            is_("kapat", gun="yarın", saat="öğleden sonra"), is_("tasi", 1, gun="cumaya"), is_("tasi", 2, gun="cumaya")])
        self.assertNotIn("Ece", c)
        self.de("evet")
        self.assertEqual((self.gun(YARIN), self.gun(CUMA)), ([("11:00", "Ece")], [("15:00", "Can")]))

    def test_vazgecme_ve_eski_onay(self):
        self.yaz("Can", datetime(2026, 12, 16, 15))
        plan = [is_("iptal", 1, "can")]
        for soz in ("iptal etme", "hayır", "vazgeçtim"):
            self.de("can'ı iptal et", plan)
            self.assertIn("vazgeçtim", self.de(soz))
        self.de("can'ı iptal et", plan)
        self.de("evet", simdi=SIMDI + timedelta(minutes=11))
        self.assertEqual(len(self.gun(YARIN)), 1)

    def test_model_yanlis_numara_secerse_ad_gecerlidir(self):
        self.yaz("Ece", datetime(2026, 12, 16, 11))
        self.yaz("Can", datetime(2026, 12, 16, 15))
        self.assertIn("Can:", self.de("can gelmiyor", [is_("iptal", 1, "can")]))
        self.assertIn("Can:", self.de("yarın 3'teki gelmiyor", [is_("iptal", 1, gun="yarın", saat="3'teki")]))

    def test_uydurulan_yanit_gosterilmez(self):
        self.yaz("Ece", datetime(2026, 12, 16, 11))
        self.yaz("Can", datetime(2026, 12, 16, 15))
        soru = [is_("bilgi", gun="yarın")]
        for kotu in ("Yarın 17:00'de Can var.", "Yarın 11:00'de Can var.", "Yarını kapattım.", "Can'ın randevusu iptal edildi.",
                     "Ozan cuma geldi.", "Bunu berberinize sorun."):
            with self.subTest(kotu):
                c = self.de("yarın kim var", soru, kotu, kotu)
                self.assertNotIn(kotu, c)
                self.assertIn("• 15:00 Can", c)
        iyi = "Yarın iki kişi var, 11:00'de Ece ve 15:00'te Can geliyor."
        self.assertEqual(self.de("yarın kim var", soru, "Yarın 17:00'de Can var.", iyi), iyi)  # ikinci deneme

    def test_dolu_saatte_kimin_oldugunu_soyler(self):
        self.yaz("Can", datetime(2026, 12, 16, 15))
        c = self.de("yarın 3'e ece fön", [is_("ekle", 0, "ece", ["Fön"], "yarın", "3'e")], "Yarın 15:00 boş.", "Yarın 15:00 boş.")
        self.assertIn("o saatte Can var", c)
        self.assertIn("Yazdım. Ece (yeni müşteri): Yarın (16 Aralık Çarşamba) 16:00, Fön", self.de("dörde"))

    def test_onceki_soze_gonderme(self):
        self.yaz("Ece", datetime(2026, 12, 16, 11))
        self.yaz("Can", datetime(2026, 12, 16, 15))
        self.de("yarın 3'te kim var", [is_("bilgi", gun="yarın", saat="3'te")], "15:00'te Can var.")
        self.assertIn("Can:", self.de("o randevuyu 1 saat sonraya al", [is_("tasi", 1, saat="1 saat sonraya")]))  # model Ece'yi seçti
        self.de("hayır")
        c = self.de("yarın en erken kaçta boşum", [is_("bilgi", gun="yarın")], "Yarın en erken 11:30 boş.", "İlk boş saatiniz 09:00, sonra 11:30.")
        self.assertEqual(c, "İlk boş saatiniz 09:00, sonra 11:30.")
        c = self.de("o saate kadiri yaz fön", [is_("ekle", 0, "Kadri", ["Fön"], "", "")])
        self.assertIn("Kadir (yeni müşteri): Yarın (16 Aralık Çarşamba) 09:00", c)

    def test_neden_sorusu_son_engeli_gorur(self):
        self.assertIn("Ece için saat kaç olsun?", self.de("yarına ece", [is_("ekle", 0, "ece", [], "yarın")], "Hangi işlem olacak?"))
        self.de("neden yapmadın", [])
        self.assertIn("saat söylenmedi", self.bilgi)

    def test_saat_araligi_sorulmadan_yazilir(self):
        """Kullanıcının gönderdiği konuşma: "16-17 arası" denince bot saati yeniden soruyordu."""
        c = self.de("yarın saat 16-17  arasını yasin için ayır", [is_("ekle", kim="yasin", saat="16-17 arasını")])
        self.assertIn("Yasin (yeni müşteri): Yarın (16 Aralık Çarşamba) 16:00-17:00, işlem belirtilmedi", c)
        self.assertNotIn("?", c)
        r = self.vt.ozet(YARIN)
        self.assertEqual([(x["baslangic"][11:], x["bitis"][11:], x["fiyat"]) for x in r["randevular"]], [("16:00", "17:00", 0)])
        self.assertIn("16:00-17:10, Saç kesimi + Sakal tıraşı + Fön", self.de("Saç sakal fön"))
        r = self.vt.ozet(YARIN)
        self.assertEqual((len(r["randevular"]), r["randevular"][0]["bitis"][11:], r["toplam"]), (1, "17:10", 750))
        self.assertIn("kalktı", self.de("geri al"))
        self.assertEqual((self.gun(YARIN), self.vt.musteriler()), ([], []))
        c = self.de("yarın 16-17 arası yasine saç sakal fön", [is_("ekle", 0, "yasine", list(self.h), "yarın", "16-17 arası")])
        self.assertIn("işlemler 70 dakika, 17:00 yerine 17:10 bitiyor", c)

    def test_genis_aralikta_ilk_bos_saat(self):
        self.yaz("Can", datetime(2026, 12, 16, 13), "Saç kesimi")
        self.assertIn("13:30, Fön", self.de("yarın öğleden sonra ece fön", [is_("ekle", 0, "ece", ["Fön"], "yarın", "öğleden sonra")]))
        self.assertEqual(self.vt.ozet(YARIN)["randevular"][1]["bitis"][11:], "13:50")

    def test_arkasi_doluysa_yazmaz_islem_eklemez(self):
        self.yaz("Can", datetime(2026, 12, 16, 17))
        plan = is_("ekle", 0, "yasin", [], "yarın", "16-17 arası")
        c = self.de("yarın 16-17 arası yasin hepsi", [{**plan, "hizmetler": list(self.h)}])
        self.assertIn("o saatte Can var (17:00-17:20). Söylenen işlemler 70 dakika.", c)
        self.de("vazgeç")
        self.de("yarın 16-17 arası yasin", [plan])
        self.assertIn("işlemsiz duruyor", self.de("saç sakal fön"))
        self.assertEqual(self.gun(YARIN), [("16:00", "Yasin"), ("17:00", "Can")])

    def test_geri_al(self):
        plan = [is_("ekle", 0, "ece", ["Fön"], "yarın", "11'e")]

        def yazdir():
            self.plan = plan
            return self.s.yanitla(7, "yarın 11'e ece fön", SIMDI)[1][0][0]["veri"]
        id = int(yazdir()[2:])
        self.assertEqual(self.s.yanitla(7, "tamam", SIMDI), ("Tamam, randevu yazılı.", []))
        self.assertEqual(len(self.gun(YARIN)), 1)
        self.assertTrue(self.s.geri_al(7, [id], SIMDI)[0])
        self.assertFalse(self.s.geri_al(7, [id], SIMDI)[0])
        self.assertNotEqual(int(yazdir()[2:]), id)  # eski düğme yeni randevuya denk gelmez
        self.assertIn("Geri aldım", self.de("yanlış oldu"))
        self.de("yarın 11'e ece fön", plan)
        self.de("başka bir şey yok sağ ol", [], "Rica ederim, kolay gelsin.")
        self.assertEqual(len(self.gun(YARIN)), 1)
        r = self.vt.randevu_olustur("tg-5", "Naz", None, [self.h["Fön"]], datetime(2026, 12, 16, 15), SIMDI)
        self.assertFalse(self.s.geri_al(7, [r["id"]], SIMDI)[0])  # müşterinin aldığı randevu böyle kalkmaz

    def test_iki_kiside_gun_bir_kez_soylenir(self):
        c = self.de("yarın 3e mert saç 4e ali sakal", [is_("ekle", 0, "mert", ["Saç kesimi"], "", "3e"), is_("ekle", 0, "ali", ["Sakal tıraşı"], "", "4e")])
        self.assertTrue(c.startswith("Yazdım:"), c)
        self.assertEqual(self.gun(YARIN), [("15:00", "Mert"), ("16:00", "Ali")])
        self.assertIn("Mert, Ali", self.de("geri al"))
        self.assertEqual(self.gun(YARIN), [])
        self.assertIn("Kimin adına", self.de("yarın 3e yaz", [is_("ekle", gun="yarın", saat="3e")]))
        self.assertIn("Mert (yeni müşteri)", self.de("mert"))

    def test_iptal_ve_tasima_yine_sorulur(self):
        self.yaz("Can", datetime(2026, 12, 16, 15))
        for p in (is_("iptal", 1, "can"), is_("tasi", 1, "can", saat="dörde"), is_("kapat", gun="yarın")):
            with self.subTest(p["is"]):
                self.assertIn("Onaylıyor musunuz?", self.de("can " + p["saat_sozu"], [p]))
                self.assertEqual(self.gun(YARIN), [("15:00", "Can")])
                self.de("hayır")

    def test_model_kapaliysa_kurallar_calisir(self):
        self.assertIn("Yazayım mı", self.de("Ahmet'e yarın saat üçe saç kesimi yaz", None))
        self.assertIn("Yazdım", self.de("evet", None))
        self.assertEqual(self.gun(YARIN), [("15:00", "Ahmet")])

    def test_toplu_islem(self):
        with self.vt.toplu():
            self.yaz("Can", datetime(2026, 12, 16, 15))
            with self.assertRaises(Dolu):
                self.yaz("Ece", datetime(2026, 12, 16, 15))
            self.assertEqual(len(self.gun(YARIN)), 1)
        self.assertEqual(self.gun(YARIN), [])
        with self.vt.toplu() as t:
            self.yaz("Can", datetime(2026, 12, 16, 15))
            t.kaydet()
        self.assertEqual(len(self.gun(YARIN)), 1)


class MusteriSorusu(Temel):
    """Dükkânla ilgili bilinmeyen soruda bot uydurmaz, numarayı verir."""
    def de(self, mesaj):
        with mock.patch("sohbet.zenginlestir", lambda a, *x, **y: a), \
                mock.patch("model_anlama._kisa_sor", lambda *a, **k: "Evet, tabii ki."):
            return Sohbet(self.vt, model="taklit").cevapla("w-" + mesaj, mesaj, SIMDI)

    def test_numaraya_yonlendirir(self):
        self.assertIn("dükkânı arayarak", self.de("kart geçiyor mu"))
        self.vt.ayar_yaz("iletisim", "0212 000 00 00")
        for m in ("kart geçiyor mu", "usta bekar mı", "otopark var mı", "merhaba yeriniz nerede", "ustayla görüşmek istiyorum",
                  "saç boyama yapıyor musunuz"):
            with self.subTest(m):
                c = self.de(m)
                self.assertIn("0212 000 00 00", c)
                self.assertNotIn("Evet", c)
        self.assertFalse(model_anlama.dukkana_sorulur("nasılsınız"))
        self.assertNotIn("0212", self.de("fiyatlar ne kadar"))

    def test_yas_saat_degildir(self):
        for m, saat in (("oğlum 2 yaşında yarın 3te saç", "15:00"), ("kızım on iki yaşında keser misiniz", None)):
            self.assertEqual(anla(m, [], SIMDI.date())["saat"], saat)

    def test_cocuk_tirasi_ayri_hizmettir(self):
        self.vt.hizmet_kaydet("Çocuk tıraşı", 30, 250)
        h = {x["id"]: x["ad"] for x in self.vt.hizmetler()}
        for m, ad in (("oğlumun saçını kestireceğim", ["Çocuk tıraşı"]), ("çocuk tıraşı", ["Çocuk tıraşı"]), ("3 yaşında saç", ["Çocuk tıraşı"]),
                      ("oğlum 17 yaşında saç", ["Saç kesimi"]), ("saç kesimi", ["Saç kesimi"]), ("çocuğa saç bana sakal", ["Sakal tıraşı", "Çocuk tıraşı"])):
            with self.subTest(m):
                self.assertEqual([h[i] for i in anla(m, self.vt.hizmetler(), SIMDI.date())["hizmetler"]], ad)
        s = Sohbet(self.vt)
        c = s.cevapla("w-1", "çocuk tıraşı yapıyor musunuz", SIMDI)
        self.assertIn("Evet", c)
        self.assertIn("250 TL", c)
        s.cevapla("w-1", "yarın 3te", SIMDI)
        self.assertIn("Çocuk tıraşı, 250 TL", s.cevapla("w-1", "Ece", SIMDI))

    def test_gecikme_dukkana_iletilir(self):
        s = Sohbet(self.vt)
        self.assertIn("görünmüyor", s.cevapla("tg-5", "10 dk geç kalacağım", SIMDI))
        self.yaz("Can", datetime(2026, 12, 15, 15), oturum="tg-5")

        def haber():
            return [m for m in self.vt.bildirim_al("esnaf", SIMDI) if "geç kalacak" in m]
        haber()
        self.assertIn("10 dakika gecikeceğinizi dükkâna ilettim", s.cevapla("tg-5", "10 dk geç kalacağım trafik var", SIMDI))
        h = haber()
        self.assertIn("Can, bugün 15:00 randevusuna yaklaşık 10 dakika geç kalacak", h[0])
        self.assertIn("trafik var", h[0])
        self.assertIn("kaç dakika", s.cevapla("tg-5", "biraz gecikeceğim", SIMDI))
        self.assertEqual(len(haber()), 1)  # süre söylenmeden de haber gider
        self.assertIn("30 dakika", s.cevapla("tg-5", "yarım saat", datetime(2026, 12, 15, 15, 5)))  # randevu saati geçmişken
        self.assertIn("yaklaşık 30 dakika", haber()[0])
        s.cevapla("tg-5", "gecikeceğim", SIMDI)
        haber()
        for m in ("randevumu yarım saat geç alabilir miyiz", "geç kalırsam sorun olur mu", "daha geç saat var mı", "gecikmem merak etmeyin"):
            s.cevapla("tg-5", m, SIMDI)
            self.assertEqual(haber(), [], m)
        self.assertEqual(len(self.gun(SIMDI.date())), 1)

    def test_kadin_musteri(self):
        s = Sohbet(self.vt)
        self.assertNotIn("erkek", s.cevapla("w-1", "kızımın saçı için yarın 3", SIMDI))
        self.vt.bilgiler_kaydet([{"konu": "Kadın müşteri", "cevap": "Yalnızca erkek müşterilere hizmet veriyoruz."}])
        self.assertIn("Yalnızca erkek", s.cevapla("w-2", "kızımın saçı için yarın 3", SIMDI))

    def test_randevusuz_gelene_bos_saat_onerilir(self):
        self.vt.bilgiler_kaydet([{"konu": "Randevusuz gelme", "cevap": "Gelebilirsiniz. Dilerseniz önümüzdeki boş bir zamana randevunuzu oluşturalım mı?"}])
        s = Sohbet(self.vt, model="taklit")
        with mock.patch("sohbet.zenginlestir", lambda a, *x, **y: a), mock.patch("sohbet.bilgi_bul", lambda m, b, model: b[0]["cevap"] if b else None):
            def de(*m):
                return [s.cevapla("w-" + "".join(m), x, SIMDI) for x in m][-1]
            soru = "randevusuz gelsem olur mu"
            self.assertIn("oluşturalım mı?", de(soru))
            c = de(soru, "evet")
            self.assertIn("En yakın boş saatler: Bugün", c)
            self.assertIn("Hangi", de(soru, "evet olur"))
            self.assertIn("Saç kesimi", de(soru, "evet", "ilki olsun saç kesimi", "Ece"))
            self.assertIn("nasıl isterseniz", de(soru, "hayır"))
            self.assertIn("Yarın", de(soru, "evet yarın 3te sakal"))
        self.assertEqual(self.vt.randevularim("w-x", SIMDI), [])

    def test_ek_bilgi(self):
        self.vt.ek_bilgi_kaydet("Wi-Fi var.\n\n  Çay   ikram ediyoruz. \n")
        self.assertEqual(self.vt.ayar("ek_bilgi"), "Wi-Fi var.\nÇay ikram ediyoruz.")
        s, gorulen = Sohbet(self.vt, model="taklit"), []
        with mock.patch("sohbet.zenginlestir", lambda a, *x, **y: a), \
                mock.patch("sohbet.bilgi_bul", lambda m, b, model: gorulen.append(b) or (b[-1]["cevap"] if b else None)):
            self.assertEqual(s.cevapla("w-1", "çay var mı", SIMDI), "Çay ikram ediyoruz.")
        self.assertEqual(len(gorulen[0]), 2)
        self.vt.ek_bilgi_kaydet("Damat tıraşı için dükkânı arayın.")
        self.assertTrue(s._ekte_gecer("damat tıraşı yapıyor musunuz"))
        self.assertFalse(s._ekte_gecer("sakal tıraşı yapıyor musunuz"))
        for kotu in ("x" * 301, "a\n" * 31):
            with self.assertRaises(ValueError):
                self.vt.ek_bilgi_kaydet(kotu)

    def test_hazir_cevap(self):
        self.vt.ayar_yaz("iletisim", "0212 000 00 00")
        self.vt.bilgiler_kaydet([{"konu": "Ödeme (kart, nakit)", "cevap": "Nakit ve kartla ödeyebilirsiniz."}, {"konu": "Otopark", "cevap": ""}])
        self.assertEqual(len(self.vt.bilgiler()), 1)
        s = Sohbet(self.vt, model="taklit")
        with mock.patch("sohbet.zenginlestir", lambda a, *x, **y: a), mock.patch("model_anlama._kisa_sor", lambda model, mesajlar, sema=None, **k: {
                "no": int("kart" in mesajlar[-1]["content"].split("Müşteri:")[1])} if sema and "no" in sema["properties"] else None):
            def de(*m):
                return [s.cevapla("w-" + m[0], x, SIMDI) for x in m][-1]
            self.assertEqual(de("kart geçiyor mu"), "Nakit ve kartla ödeyebilirsiniz.")
            self.assertIn("0212", de("otopark var mı"))
            c = de("yarın 3 gibi saç", "kart geçiyor mu")  # ad sorulmuşken araya giren soru
            self.assertTrue(c.startswith("Nakit ve kartla ödeyebilirsiniz."))
            self.assertIn("isimle", c)
            c = de("yarın 4 gibi saç", "Ece", "kart geçiyor mu")  # onay beklenirken
            self.assertIn("Nakit ve kartla", c)
            self.assertEqual(self.gun(YARIN), [])
        # Cevabı yazılmamış soru veya kapalı model: soru, müşterinin adı sanılmaz
        for model, soru in (("taklit", "otopark var mı"), (None, "kart geçiyor mu"), (None, "çay ikram ediyor musunuz")):
            s = Sohbet(self.vt, model=model)
            with mock.patch("sohbet.zenginlestir", lambda a, *x, **y: a), mock.patch("model_anlama._kisa_sor", return_value=None):
                kim = f"soru-{model}-{len(soru)}"
                s.cevapla(kim, "yarın 5 gibi saç", SIMDI)
                c = s.cevapla(kim, soru, SIMDI)
                self.assertIn("hangi isimle", c)
                self.assertIn("0212", c)
                self.assertIn("• Ece", s.cevapla(kim, "Ece", SIMDI))
        for kotu in ("metin", [{"konu": "", "cevap": "x"}], [{"konu": "Adres", "cevap": "x" * 301}]):
            with self.assertRaises(ValueError):
                self.vt.bilgiler_kaydet(kotu)


if __name__ == "__main__":
    unittest.main()
