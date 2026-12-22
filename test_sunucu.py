"""Giriş, yetki ve sunucu adresleri. Ağ portu işletim sistemi tarafından seçilir, gerçek veritabanına dokunulmaz."""
import http.client
import json
import tempfile
import threading
import unittest
from datetime import date, datetime, time, timedelta
from pathlib import Path

from giris import Bekle, Giris
from sinir import ADRES_KATI, DUGME_KATI, ENGEL, MESAJ_SINIRI
from sunucu import OKUMA, STATIK, YAZMA, sunucu_kur
from veritabani import Veritabani


class Sunucu(unittest.TestCase):
    def setUp(self):
        self.dizin = tempfile.TemporaryDirectory()
        self.vt = Veritabani(Path(self.dizin.name) / "t.db")
        self.s = sunucu_kur(self.vt, port=0)
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.cerez = ""

    def tearDown(self):
        self.s.shutdown()
        self.s.server_close()
        self.dizin.cleanup()

    def iste(self, yol, govde=None, **baslik):
        b = http.client.HTTPConnection("127.0.0.1", self.s.server_port, timeout=10)
        h = {"Cookie": self.cerez, "Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in baslik.items()}}
        b.request("GET" if govde is None else "POST", yol, None if govde is None else json.dumps(govde), h)
        y = b.getresponse()
        metin = y.read().decode()
        if y.getheader("Set-Cookie"):
            self.cerez = y.getheader("Set-Cookie").split(";")[0]
            self.assertIn("HttpOnly; SameSite=Strict", y.getheader("Set-Cookie"))
        b.close()
        return y.status, json.loads(metin) if "json" in y.getheader("Content-Type") else metin

    def test_girissiz_hicbir_sey_gorunmez(self):
        self.assertIn("şifresi belirleyin", self.iste("/berber")[1])
        for yol in OKUMA:
            self.assertEqual(self.iste(yol + "?tarih=2026-12-16&berber=1&id=1")[0], 401, yol)
        for yol in YAZMA:
            self.assertEqual(self.iste(yol, {"id": 1})[0], 401, yol)

    def test_sifre_ve_cikis(self):
        self.assertEqual(self.iste("/api/giris", {"sifre": ""})[0], 403)
        self.assertEqual(self.iste("/api/sifre", {"sifre": "kısa"})[0], 400)
        self.assertEqual(self.iste("/api/sifre", {"sifre": "deneme-sifresi"})[0], 200)
        self.assertNotIn("deneme-sifresi", self.vt.ayar("sifre"))
        self.assertIn("Günün toplamı", self.iste("/berber")[1])
        eski, self.cerez = self.cerez, ""
        self.assertEqual(self.iste("/api/sifre", {"sifre": "baska-sifre-1"})[0], 403)  # giriş yapmadan değişmez
        self.assertEqual(self.iste("/api/giris", {"sifre": "yanlis-sifre"})[0], 403)
        self.cerez = eski
        self.assertEqual(self.iste("/api/sifre", {"eski": "yanlis", "sifre": "baska-sifre-1"})[0], 403)
        self.assertEqual(self.iste("/api/sifre", {"eski": "deneme-sifresi", "sifre": "baska-sifre-1"})[0], 200)
        yeni, self.cerez = self.cerez, eski
        self.assertEqual(self.iste("/api/panel/ayarlar")[0], 401)  # eski girişler düşer
        self.cerez = yeni
        self.assertEqual(self.iste("/api/panel/ayarlar")[0], 200)
        self.iste("/api/cikis", {})
        self.cerez = yeni
        self.assertEqual(self.iste("/api/panel/ayarlar")[0], 401)

    def test_mesaj_siniri_ve_engel(self):
        self.iste("/api/sifre", {"sifre": "deneme-sifresi"})
        de = lambda o, m="fiyatlar ne kadar": self.iste("/api/mesaj", {"oturum": o, "mesaj": m})
        for _ in range(MESAJ_SINIRI[0][1]):
            self.assertEqual(de("musteri-1")[0], 200)
        self.assertEqual(de("musteri-1")[0], 429)
        self.assertEqual(de("musteri-2")[0], 200)
        m = self.iste("/api/panel/musteriler")[1]
        self.assertEqual([a["oturum"] for a in m["asanlar"]], ["musteri-1"])
        # Oturum numarasını sürekli değiştiren de durur
        self.assertIn(429, [de(f"yeni-oturum-{i}")[0] for i in range(MESAJ_SINIRI[0][1] * ADRES_KATI)])

    def test_dugmeye_dokunma(self):
        v = self.iste("/api/mesaj", {"oturum": "musteri-1", "mesaj": "fiyatlar ne kadar"})[1]
        self.assertEqual(v["dugmeler"], [])
        v = self.iste("/api/mesaj", {"oturum": "musteri-1", "mesaj": "randevu almak istiyorum"})[1]
        kod, v = self.iste("/api/dokun", {"oturum": "musteri-1", "veri": v["dugmeler"][0][0]["veri"]})
        self.assertEqual((kod, v["secim"]), (200, "Saç kesimi"))
        saat = v["dugmeler"][0][0]
        self.assertRegex(saat["yazi"], r"^\d\d:\d\d$")
        self.assertIn("isimle", self.iste("/api/dokun", {"oturum": "musteri-1", "veri": saat["veri"]})[1]["cevap"])
        self.assertIn("eski", self.iste("/api/dokun", {"oturum": "musteri-1", "veri": "bozuk"})[1]["cevap"])
        self.assertEqual(self.iste("/api/dokun", {"oturum": "tg-100", "veri": saat["veri"]})[0], 400)
        self.assertIn(429, [self.iste("/api/dokun", {"oturum": "musteri-1", "veri": saat["veri"]})[0]
                            for _ in range(MESAJ_SINIRI[0][1] * DUGME_KATI)])

    def test_panelden_engelleme(self):
        self.iste("/api/sifre", {"sifre": "deneme-sifresi"})
        de = lambda: self.iste("/api/mesaj", {"oturum": "musteri-1", "mesaj": "fiyatlar ne kadar"})
        self.assertEqual(self.iste("/api/panel/engel", {"oturum": "musteri-1", "ad": "Can", "engel": True})[0], 200)
        self.assertEqual(de(), (429, {"hata": ENGEL}))
        self.assertEqual(self.iste("/api/panel/musteriler")[1]["engelliler"][0]["ad"], "Can")
        self.assertEqual(self.iste("/api/panel/engel", {"oturum": "musteri-1", "engel": False})[1], {"tamam": True})
        self.assertEqual(de()[0], 200)
        self.assertEqual(self.iste("/api/panel/engel", {"oturum": "a b'", "engel": True})[0], 400)

    def test_panelden_berber_silme(self):
        self.assertEqual(self.iste("/api/panel/berber_sil", {"id": 1})[0], 401)
        self.iste("/api/sifre", {"sifre": "deneme-sifresi"})
        ali = self.iste("/api/panel/berber", {"ad": "Ali"})[1]["id"]
        self.assertEqual(self.iste("/api/panel/berber_sil", {"id": ali})[1], {"silindi": False, "gelecek": 0})
        self.assertTrue(self.iste("/api/panel/berber_sil", {"id": ali, "gelecek": 0})[1]["silindi"])
        self.assertEqual([b["ad"] for b in self.iste("/api/panel/ayarlar")[1]["berberler"]], ["Usta"])
        self.assertEqual(self.iste("/api/panel/berber_sil", {"id": 1, "gelecek": 0})[0], 400)

    def test_yanlis_deneme_bekletir(self):
        an = [0]
        g = Giris(self.vt, saat=lambda: an[0])
        g.belirle("deneme-sifresi")
        for _ in range(5):
            self.assertIsNone(g.gir("yanlis", "a"))
        with self.assertRaises(Bekle):
            g.gir("deneme-sifresi", "a")
        an[0] = 31
        self.assertTrue(g.gecerli(g.gir("deneme-sifresi", "a")))

    def test_panel_ile_sohbet_birlikte(self):
        self.iste("/api/sifre", {"sifre": "deneme-sifresi"})
        gun = date.today() + timedelta(days=1)
        for g in range(7):
            self.assertEqual(self.iste("/api/panel/calisma", {"berber": 1, "gun": g, "acik": True, "acilis": "09:00", "kapanis": "20:00"})[0], 200)
        self.iste("/api/panel/once_sor", {"acik": True})
        self.iste("/api/panel/saat", {"tarih": gun.isoformat(), "berber": 1, "saatler": ["15:00"], "dolu": True})
        de = lambda m: self.iste("/api/mesaj", {"oturum": "musteri-1", "mesaj": m})[1]["cevap"]
        self.assertIn("15:00 dolu", de("yarın 15:00 sakal"))
        de("16:00"), de("Can"), de("evet")
        o = self.iste(f"/api/panel/ozet?tarih={gun}")[1]
        self.assertEqual((len(o["bekleyen"]), o["toplam"]), (1, 0))
        id = o["bekleyen"][0]["id"]
        self.assertTrue(self.iste("/api/panel/karar", {"id": id, "onay": True})[1]["tamam"])
        self.assertFalse(self.iste("/api/panel/karar", {"id": id, "onay": True})[1]["tamam"])
        self.assertIn("onaylandı", self.iste("/api/bildirimler", {"oturum": "musteri-1"})[1]["mesajlar"][0])
        r = {"kaynak": "esnaf", "berber": 1, "hizmetler": [1], "tarih": gun.isoformat(), "saat": "16:00", "ad": "Naz"}
        self.assertEqual(self.iste("/api/panel/randevu", r)[0], 409)
        self.assertEqual(self.iste("/api/panel/randevu", {**r, "saat": "17:00"})[0], 200)
        self.assertEqual(self.iste(f"/api/panel/ozet?tarih={gun}")[1]["toplam"], 600)

    def test_ses_gizlilik_ve_dukkan_adi(self):
        class SahteSes:
            def yaziya_cevir(self, veri):
                return "yarın on birde sakal" if veri == b"ses" else ""
        self.iste("/api/sifre", {"sifre": "deneme-sifresi"})
        self.iste("/api/panel/isletme", {"ad": "Ali <b>Usta</b>", "iletisim": "0212 000 00 00"})
        self.assertIn("Ali &lt;b&gt;Usta", self.iste("/")[1])
        liste = [{"konu": "Otopark", "cevap": "Var."}]
        self.assertEqual(self.iste("/api/panel/bilgiler", {"liste": liste, "ek": "Wi-Fi var."})[0], 200)
        self.assertEqual(self.iste("/api/panel/bilgiler", {"liste": [], "ek": "x" * 301})[0], 400)  # ikisi birden geri alınır
        self.assertEqual((self.vt.bilgiler(), self.vt.ayar("ek_bilgi")), (liste, "Wi-Fi var."))
        self.assertIn("0212 000 00 00", self.iste("/gizlilik")[1])
        self.assertIn("<main>", self.iste("/gizlilik")[1])

        def yolla(veri, tur="audio/webm", oturum="musteri-1"):
            b = http.client.HTTPConnection("127.0.0.1", self.s.server_port, timeout=10)
            b.request("POST", "/api/ses", veri, {"Content-Type": tur, "X-Oturum": oturum})
            y = b.getresponse()
            s = y.status, json.loads(y.read())
            b.close()
            return s
        self.assertEqual(yolla(b"ses")[0], 400)  # ses kapalı
        self.s.RequestHandlerClass.uygulama.ses = SahteSes()
        self.assertEqual(yolla(b"ses")[1]["metin"], "yarın on birde sakal")
        self.assertIn("anlayamadım", yolla(b"bozuk")[1]["cevap"])
        self.assertEqual(yolla(b"ses", "text/plain")[0], 403)
        self.assertEqual(yolla(b"ses", oturum="tg-123456")[0], 400)  # Telegram müşterisinin yerine geçilemez
        self.assertEqual(self.iste("/api/mesaj", {"oturum": "tg-123456", "mesaj": "iptal"})[0], 400)
        self.assertEqual(self.iste("/api/mesaj", {"oturum": "esnaf-123", "mesaj": "evet"})[0], 400)
        self.assertEqual(self.iste("/api/mesaj", {"oturum": "asistan-12", "mesaj": "evet"})[0], 400)

    def test_telegram_ayari(self):
        self.iste("/api/sifre", {"sifre": "deneme-sifresi"})
        self.assertIsNone(self.iste("/api/panel/telegram")[1]["bot"])
        self.assertEqual(self.iste("/api/panel/telegram_esle", {})[0], 400)
        self.vt.ayar_yaz("telegram_bot", "deneme_bot")
        self.assertEqual(self.iste("/api/panel/telegram")[1]["bot"], "deneme_bot")

    def test_hazir_komut_randevular_ve_veri_silme(self):
        o = {"oturum": "musteri-1"}
        self.assertIn("Fiyatlarımız", self.iste("/api/komut", {**o, "ad": "fiyatlar"})[1]["cevap"])
        self.assertEqual(self.iste("/api/komut", {**o, "ad": "ozet"})[0], 400)
        self.assertIn("açılış", self.iste("/api/dukkan")[1]["metin"] + "açılış")
        an = datetime.combine(date.today() + timedelta(days=2), time(12))
        for g in range(7):
            self.vt.calisma_kaydet(1, g, True, "09:00", "20:00")
        self.vt.randevu_olustur("musteri-1", "Can", None, self.vt.hizmetler()[:1], an, datetime.now())
        r = self.iste("/api/randevularim", o)[1]["randevular"]
        self.assertEqual([x["baslangic"][11:] for x in r], ["12:00"])
        self.assertEqual(self.iste("/api/randevularim", {"oturum": "musteri-2"})[1]["randevular"], [])
        self.assertFalse(self.iste("/api/veri_sil", o)[1]["silindi"])  # gelecek randevusu var
        self.vt.musteri_iptal(1, "musteri-1", datetime.now())
        self.assertTrue(self.iste("/api/veri_sil", o)[1]["silindi"])
        self.assertEqual(self.vt.musteriler(), [])
        self.assertEqual(self.iste("/api/veri_sil", {"oturum": "tg-1234567"})[0], 400)

    def test_yonetim_uclari(self):
        self.iste("/api/sifre", {"sifre": "deneme-sifresi"})
        gun = date.today() + timedelta(days=3)
        for g in range(7):
            self.assertEqual(self.iste("/api/panel/calisma", {"berber": 1, "gun": g, "acik": True, "acilis": "09:00", "kapanis": "20:00",
                                                              "mola_bas": "13:00", "mola_bit": "14:00"})[0], 200)
        r = {"kaynak": "esnaf", "berber": 1, "hizmetler": [1], "tarih": gun.isoformat(), "saat": "10:00", "ad": "=Naz"}
        id = self.iste("/api/panel/randevu", r)[1]["id"]
        self.assertTrue(self.iste("/api/panel/tasi", {"id": id, "tarih": gun.isoformat(), "saat": "11:00"})[1]["tamam"])
        yeni = self.iste(f"/api/panel/ozet?tarih={gun}")[1]["randevular"][0]
        self.assertEqual(yeni["baslangic"][11:], "11:00")
        y = self.iste("/api/panel/izin", {"ilk": gun.isoformat(), "son": gun.isoformat(), "aciklama": "Bayram"})[1]
        self.assertEqual([e["id"] for e in y["etkilenen"]], [yeni["id"]])
        self.assertEqual(self.iste("/api/panel/toplu_iptal", {"idler": [yeni["id"], 999]})[1], {"sayi": 1})
        a = self.iste("/api/panel/ayarlar")[1]
        self.assertEqual((a["izinler"][0]["aciklama"], a["kurallar"]["ufuk"]), ("Bayram", 30))
        self.assertEqual(self.iste("/api/panel/kurallar", {"ufuk": 0})[0], 400)
        self.assertEqual(self.iste("/api/panel/kurallar", {"ufuk": 14})[0], 200)
        self.assertEqual(len(self.iste(f"/api/panel/gunler?ilk={gun}&adet=7")[1]["gunler"]), 7)
        self.assertEqual(self.iste(f"/api/panel/rapor?ilk={gun}&son={gun}")[1]["iptal_esnaf"], 1)
        self.assertEqual(self.iste("/api/panel/gecikme_plani?berber=1&dk=20")[1], {"plan": []})
        self.assertFalse(self.iste("/api/panel/saglik")[1]["model"]["acik"])
        csv = self.iste(f"/api/panel/disa_aktar?ilk={gun}&son={gun}")[1]
        self.assertIn(";'=Naz;", csv)  # formül olarak çalışmaz
        self.assertEqual(self.iste("/api/panel/gecikme", {"berber": 1, "dk": 999})[0], 400)

    def test_guvenlik_basliklari_ve_statik(self):
        b = http.client.HTTPConnection("127.0.0.1", self.s.server_port, timeout=10)
        for yol in ("/", "/berber", "/gizlilik", *STATIK):
            b.request("GET", yol)
            y = b.getresponse()
            govde = y.read().decode()
            self.assertEqual(y.status, 200, yol)
            self.assertIn("script-src 'self';", y.getheader("Content-Security-Policy"))
            if "html" in y.getheader("Content-Type"):
                self.assertNotRegex(govde, r"<script(?! src=)| on[a-z]+=")  # politika satır içi betiği çalıştırmaz
                self.assertNotIn("__", govde)
        iz = y.getheader("ETag")
        b.request("GET", yol, headers={"If-None-Match": iz})
        self.assertEqual(b.getresponse().status, 304)
        b.close()

    def test_bozuk_istekler(self):
        self.iste("/api/sifre", {"sifre": "deneme-sifresi"})
        self.assertEqual(self.iste("/api/panel/ayarlar", Host="kotu.example")[0], 403)
        self.assertEqual(self.iste("/api/panel/iptal", {"id": 1}, Content_Type="text/plain")[0], 403)
        for yol, govde in [("/api/mesaj", []), ("/api/mesaj", {"oturum": "x"}), ("/api/panel/randevu", {"kaynak": "esnaf"}),
                           ("/api/panel/durum", {"id": 1, "durum": "bekliyor"}),
                           ("/api/panel/saat", {"tarih": "2026-12-16", "berber": 1, "saatler": ["99:00"], "dolu": True}),
                           ("/api/panel/saat", {"tarih": "2026-12-16", "berber": 9, "saatler": ["09:00"], "dolu": True})]:
            durum, v = self.iste(yol, govde)
            self.assertEqual(durum, 400, (yol, govde))
            self.assertRegex(v["hata"], r"[.]$")


if __name__ == "__main__":
    unittest.main()
