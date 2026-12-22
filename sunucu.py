"""Yerel sunucu: müşteri sohbeti http://127.0.0.1:8000 , berber ekranı http://127.0.0.1:8000/berber

Varsayılan olarak yalnızca bu bilgisayardan açılır.
  python sunucu.py --ag              telefondan, aynı Wi-Fi ağından da açılır (önce şifre belirlenmiş olmalı)
  python sunucu.py --sifre-sifirla   unutulan berber şifresini siler
"""
import argparse
import csv
import hashlib
import html
import importlib.util
import io
import ipaddress
import json
import re
import socket
import sys
import threading
import time as saat
from datetime import date, datetime
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from giris import SURE, Bekle, Giris
from model_anlama import DEVRE, MODEL, isit
from sekreter import Sekreter
from asistan import Asistan
from ses import MODEL as SES_MODELI
from ses import Ses
from sinir import ADRES_KATI, DUGME_KATI, ENGEL, SES_YOGUN, HizSiniri, Yogun, uyari
from sohbet import EskiDugme, Sohbet
from veritabani import Dolu, Veritabani

KOK = Path(__file__).parent
WEB = KOK / "web"
EN_BUYUK_SES = 2_000_000  # bayt
SICAK_TUT = 20 * 60  # saniye: dükkân açıkken bu kadar kullanılmayan model yeniden ısıtılır; Ollama 30 dakikada bellekten atar
# Sayfaların dışarıdan hiçbir şey yüklemesine ve dışarıya hiçbir şey göndermesine izin verilmez
GUVENLIK = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "camera=(), geolocation=()",
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                       "connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"}
STATIK = {"/ortak.css": "text/css", "/sohbet.css": "text/css", "/berber.css": "text/css", "/sohbet.js": "text/javascript",
          "/berber.js": "text/javascript", "/giris.js": "text/javascript", "/simge.svg": "image/svg+xml"}
KOMUTLAR = ("bossaatler", "randevum", "fiyatlar", "yardim")


def gizlilik_metni(vt):
    return (KOK / "gizlilik.txt").read_text(encoding="utf-8").format(
        isletme=vt.ayar("isletme", "Örnek Berber"), iletisim=vt.ayar("iletisim") or "dükkânın telefonu")


def qr(adres):
    """Adresin SVG karekodu; segno kurulu değilse boş."""
    try:
        import segno
    except ImportError:
        return ""
    return segno.make(adres, error="m").svg_inline(scale=5, border=2)


class Dosya:
    """JSON yerine indirilecek dosya döndüren işlemler için."""

    def __init__(self, ad, tur, veri):
        self.ad, self.tur, self.veri = ad, tur, veri


def tablo_hucresi(x):
    """Müşterinin yazdığı ad "=..." ile başlıyorsa tablo programı onu formül sanmasın."""
    return "'" + x if isinstance(x, str) and x[:1] in "=+-@\t\r" and x else x


class Cok(Exception):
    """Kişi mesaj sınırını aştı veya dükkân tarafından engellendi."""


class Uygulama:
    """Adreslerin karşılığı olan işlemler. HTTP ayrıntıları Istek sınıfındadır."""

    def __init__(self, vt, model=None, ses=None):
        self.vt, self.sohbet, self.giris, self.ses = vt, Sohbet(vt, model=model), Giris(vt), ses
        self.hiz, self.telegram_acik = HizSiniri(), lambda: False
        # Aynı müşterinin iki mesajı birbirinin durumunu ezmesin; başka müşteriler birbirini beklemesin
        self.kilitler = [threading.Lock() for _ in range(64)]

    # --- herkese açık ---
    @staticmethod
    def _oturum(v):
        oturum = str(v["oturum"])
        # Telegram müşterilerinin (tg-), esnafın ve berber asistanının oturumu web üzerinden kullanılamaz
        if not re.fullmatch(r"[\w-]{8,64}", oturum) or oturum.startswith(("tg-", "esnaf", "asistan")):
            raise ValueError("Oturum geçersiz.")
        return oturum

    def _kapi(self, oturum, adres, ses=False):
        """Engel ve mesaj sınırı. Oturum numarası tarayıcıda değiştirilebildiği için cihazın adresi de sayılır."""
        if self.vt.engelli_mi(oturum):
            raise Cok(ENGEL)
        asim = self.hiz.dene(f"adres:{adres}", ses, kat=ADRES_KATI) or self.hiz.dene(oturum, ses, "Web ziyaretçisi")
        if asim:
            raise Cok(uyari(asim[0], asim[1], self.sohbet.iletisim_sozu()))

    def _cevapla(self, oturum, mesaj):
        with self.kilitler[hash(oturum) % len(self.kilitler)]:
            metin, dugmeler = self.sohbet.yanitla(oturum, mesaj)
            return {"cevap": metin, "dugmeler": dugmeler}

    def mesaj(self, v, adres=""):
        oturum, mesaj = self._oturum(v), str(v["mesaj"]).strip()
        if not 1 <= len(mesaj) <= 500:
            raise ValueError("Mesaj boş veya çok uzun.")
        self._kapi(oturum, adres)
        return self._cevapla(oturum, mesaj)

    def _dugme_kapisi(self, v, adres):
        """Düğme ve menü istekleri: yapay zekâyı çalıştırmadıkları için sınırları daha geniştir."""
        oturum = self._oturum(v)
        if self.vt.engelli_mi(oturum):
            raise Cok(ENGEL)
        for kim, kat in ((f"adres:{adres}-dugme", DUGME_KATI * ADRES_KATI), (f"{oturum}-dugme", DUGME_KATI)):
            if asim := self.hiz.dene(kim, kat=kat):
                raise Cok(uyari(asim[0], asim[1], self.sohbet.iletisim_sozu()))
        return oturum

    def komut(self, v, adres=""):
        """Sohbetin altındaki hazır düğmeler; Telegram menüsündekilerle aynı yanıtları verir."""
        if v["ad"] not in KOMUTLAR:
            raise ValueError("Komut bulunamadı.")
        oturum = self._dugme_kapisi(v, adres)
        with self.kilitler[hash(oturum) % len(self.kilitler)]:
            metin, dugmeler = self.sohbet.komut(oturum, v["ad"])
        return {"cevap": metin, "dugmeler": dugmeler}

    def randevularim(self, v, adres=""):
        """Müşterinin kendi randevuları; "Takvime ekle" düğmesi bunlardan dosya oluşturur."""
        oturum = self._dugme_kapisi(v, adres)
        return {"isletme": self.sohbet.isletme, "randevular": [
            {k: r[k] for k in ("id", "baslangic", "bitis", "hizmetler", "durum")} for r in self.vt.randevularim(oturum, datetime.now())]}

    def veri_sil(self, v, adres=""):
        """Silme hakkı engelliyken ve mesaj sınırı dolmuşken de geçerlidir."""
        oturum = self._oturum(v)
        if self.hiz.dene(f"adres:{adres}-sil", kat=ADRES_KATI) or self.hiz.dene(f"{oturum}-sil"):
            raise Cok("Çok sık denediniz. Biraz sonra yeniden deneyin.")
        with self.kilitler[hash(oturum) % len(self.kilitler)]:
            silindi, metin = self.sohbet.veri_sil(oturum)
        return {"silindi": silindi, "cevap": metin}

    def dokun(self, v, adres=""):
        """Sohbetteki bir düğmeye dokunulması. secim None ise yalnızca gösterilen gün değişmiştir."""
        oturum = self._dugme_kapisi(v, adres)
        with self.kilitler[hash(oturum) % len(self.kilitler)]:
            try:
                metin, dugmeler, secim = self.sohbet.dokun(oturum, str(v["veri"]))
            except EskiDugme as e:
                return {"cevap": str(e), "dugmeler": [], "secim": ""}
        return {"cevap": metin, "dugmeler": dugmeler, "secim": secim}

    def sesli(self, oturum, veri, adres=""):
        """Web sohbetinden gelen ses. Önce yazıya çevrilir, sonra normal mesaj gibi işlenir."""
        oturum = self._oturum({"oturum": oturum})
        if not self.ses:
            raise ValueError("Sesli mesaj şu an kapalı.")
        self._kapi(oturum, adres, True)
        try:
            metin = self.ses.yaziya_cevir(veri)[:500]
        except Yogun:
            return {"metin": "", "cevap": SES_YOGUN}
        if not metin:
            return {"metin": "", "cevap": "Sesi anlayamadım. Biraz daha yakından konuşur veya yazar mısınız?"}
        return {"metin": metin, **self._cevapla(oturum, metin)}

    def bildirimler(self, v, adres=""):
        return {"mesajlar": self.vt.bildirim_al(self._oturum(v), datetime.now())}

    # --- berber ekranı: okuma ---
    def ozet(self, s):
        self.vt.suresi_dolanlar(datetime.now())
        return {**self.vt.ozet(date.fromisoformat(s["tarih"])), "berberler": self.vt.berberler(),
                "hizmetler": self.vt.hizmetler(), "bekleme": self.vt.bekleme_listesi(datetime.now())}

    def gun(self, s):
        return self.vt.gun_tablosu(date.fromisoformat(s["tarih"]), int(s["berber"]))

    def ayarlar(self, s):
        berberler = self.vt.berberler(True)
        return {"hizmetler": self.vt.hizmetler(True), "berberler": berberler, "once_sor": self.vt.ayar("once_sor") == "1",
                "isletme": self.vt.ayar("isletme", "Örnek Berber"), "iletisim": self.vt.ayar("iletisim", ""),
                "bilgiler": self.vt.bilgiler(), "ek_bilgi": self.vt.ayar("ek_bilgi", ""),
                "kurallar": self.vt.kurallar(), "izinler": self.vt.izinler(datetime.now()),
                "calisma": {u["id"]: self.vt.calisma(u["id"]) for u in berberler}}

    def gunler(self, s):
        return {"gunler": self.vt.gunler(date.fromisoformat(s["ilk"]), min(max(int(s.get("adet", 14)), 1), 42),
                                         int(s["berber"]) if s.get("berber") else None)}

    def rapor(self, s):
        return self.vt.rapor(date.fromisoformat(s["ilk"]), date.fromisoformat(s["son"]))

    def disa_aktar(self, s):
        """Excel'in Türkçe sürümünde çift tıklayınca doğru açılan tablo: noktalı virgül ve BOM."""
        ilk, son = date.fromisoformat(s["ilk"]), date.fromisoformat(s["son"])
        if not 0 <= (son - ilk).days <= 366:
            raise ValueError("En fazla bir yıllık kayıt indirilebilir.")
        cikti = io.StringIO()
        csv.writer(cikti, delimiter=";", lineterminator="\r\n").writerows(
            [tablo_hucresi(x) for x in satir] for satir in self.vt.disa_aktar(ilk, son))
        return Dosya(f"randevular-{ilk}-{son}.csv", "text/csv; charset=utf-8", b"\xef\xbb\xbf" + cikti.getvalue().encode())

    def gecikme_plani(self, s):
        return {"plan": self.vt.gecikme_plani(int(s["berber"]), int(s["dk"]), datetime.now())}

    def saglik(self, s):
        """Ayarlar'daki sistem durumu. Hiçbir satır kişisel bilgi içermez."""
        yol = Path(self.vt.yol)
        yedekler = sorted((yol.parent / "yedek" / yol.stem).glob("randevu-????-??-??.db"))
        bosta = DEVRE.bosta()
        return {"model": {"acik": bool(self.sohbet.model), "hazir": bosta is not None, "sure": DEVRE.sure and round(DEVRE.sure, 1),
                          "neden": DEVRE.neden},
                "ses": {"acik": bool(self.ses), "hazir": bool(getattr(self.ses, "model", None)), "neden": getattr(self.ses, "hata", None) or ""},
                "telegram": {"kurulu": bool(self.vt.ayar("telegram_bot")), "hazir": bool(self.telegram_acik())},
                "yedek": yedekler[-1].stem[-10:] if yedekler else None, "yedek_sayisi": len(yedekler),
                "boyut": yol.stat().st_size if yol.exists() else 0}

    def telegram(self, s):
        bot = self.vt.ayar("telegram_bot")
        return {"bot": bot, "hesaplar": self.vt.esnaf_hesaplari(), "qr": qr(f"https://t.me/{bot}") if bot else ""}

    def musteriler(self, s):
        engelli = self.vt.engelliler()
        asan = [a for a in self.hiz.asanlar() if not a["oturum"].startswith("adres:") and not a["oturum"].endswith(("-sil", "-dugme"))
                and a["oturum"] not in {e["oturum"] for e in engelli}]
        return {"musteriler": self.vt.musteriler(s.get("ara", "")[:60]), "engelliler": engelli, "asanlar": asan}

    def gecmis(self, s):
        return {"gecmis": self.vt.musteri_gecmisi(int(s["id"]))}

    # --- berber ekranı: değiştirme ---
    def saat(self, v):
        if not isinstance(v["saatler"], list) or len(v["saatler"]) > 48:
            raise ValueError("Saat listesi geçersiz.")
        self.vt.saat_isaretle(date.fromisoformat(v["tarih"]), v["saatler"], bool(v["dolu"]), int(v["berber"]),
                              datetime.now())
        return {"tamam": True}

    def karar(self, v):
        return {"tamam": self.vt.karar_ver(int(v["id"]), v["onay"] is True, datetime.now())}

    def iptal(self, v):
        return {"tamam": self.vt.esnaf_iptal(int(v["id"]), datetime.now())}

    def toplu_iptal(self, v):
        """İzin günlerine denk gelen randevular gibi, birden fazla randevunun tek seferde iptali."""
        if not isinstance(v["idler"], list) or len(v["idler"]) > 200:
            raise ValueError("Randevu listesi geçersiz.")
        simdi, sayi = datetime.now(), 0
        with self.vt.toplu() as t:
            for id in {int(i) for i in v["idler"]}:
                sayi += self.vt.esnaf_iptal(id, simdi) or self.vt.karar_ver(id, False, simdi)
            t.kaydet()
        return {"sayi": sayi}

    def tasi(self, v):
        bas = datetime.fromisoformat(f"{v['tarih']}T{v['saat']}")
        if bas.tzinfo:
            raise ValueError("Saat geçersiz.")
        return {"tamam": self.vt.esnaf_tasi(int(v["id"]), bas, datetime.now())}

    def gecikme(self, v):
        plan = self.vt.gecikme_plani(int(v["berber"]), int(v["dk"]), datetime.now(), True)
        return {"haber": sum(r["haber"] for r in plan), "botsuz": [{k: r[k] for k in ("ad", "telefon", "yeni_saat")} for r in plan if r["botsuz"]]}

    def durum(self, v):
        return {"tamam": self.vt.durum_isaretle(int(v["id"]), v["durum"], datetime.now())}

    def randevu(self, v):
        simdi = datetime.now().replace(second=0, microsecond=0)
        kapi = v["kaynak"] == "kapi"
        bas = simdi if kapi else datetime.fromisoformat(f"{v['tarih']}T{v['saat']}")
        if bas.tzinfo:
            raise ValueError("Saat geçersiz.")
        secilen = {int(i) for i in v["hizmetler"]}
        hizmetler = [h for h in self.vt.hizmetler() if h["id"] in secilen]
        musteri = int(v["musteri"]) if v.get("musteri") else None
        return {"id": self.vt.esnaf_randevu(int(v["berber"]), hizmetler, bas, simdi, v.get("ad"), v.get("telefon"),
                                            musteri, "kapi" if kapi else "esnaf")}

    def hizmet(self, v):
        self.vt.hizmet_kaydet(v["ad"], v["sure"], v["fiyat"], v.get("aktif", True), v.get("id"))
        return {"tamam": True}

    def calisma(self, v):
        self.vt.calisma_kaydet(v["berber"], v["gun"], v["acik"], v["acilis"], v["kapanis"],
                               str(v.get("mola_bas") or ""), str(v.get("mola_bit") or ""))
        return {"tamam": True}

    def kurallar(self, v):
        self.vt.kurallar_kaydet(v)
        return {"tamam": True}

    def izin(self, v):
        return {"etkilenen": self.vt.izin_ekle(int(v["berber"]) if v.get("berber") else None, date.fromisoformat(v["ilk"]),
                                               date.fromisoformat(v["son"]), v.get("aciklama"), datetime.now())}

    def izin_sil(self, v):
        return {"tamam": self.vt.izin_sil(int(v["id"]))}

    def berber(self, v):
        id = int(v["id"]) if v.get("id") else None
        return {"id": self.vt.berber_kaydet(v["ad"], v.get("aktif", True), id)}

    def berber_sil(self, v):
        gelecek = v.get("gelecek")
        return self.vt.berber_sil(int(v["id"]), datetime.now(), None if gelecek is None else int(gelecek))

    def once_sor(self, v):
        self.vt.ayar_yaz("once_sor", "1" if v["acik"] is True else "0")
        return {"tamam": True}

    def isletme(self, v):
        ad, iletisim = str(v["ad"]).strip(), str(v.get("iletisim", "")).strip()
        if not 2 <= len(ad) <= 60 or len(iletisim) > 120:
            raise ValueError("Dükkân adı 2-60 harf olmalı.")
        self.vt.ayar_yaz("isletme", ad)
        self.vt.ayar_yaz("iletisim", iletisim)
        return {"tamam": True}

    def bilgiler(self, v):
        with self.vt.toplu() as t:
            self.vt.bilgiler_kaydet(v["liste"])
            self.vt.ek_bilgi_kaydet(v.get("ek", ""))
            t.kaydet()
        return {"tamam": True}

    def telegram_esle(self, v):
        bot = self.vt.ayar("telegram_bot")
        if not bot:
            raise ValueError("Telegram henüz bağlı değil.")
        from telegram_bot import esleme_kodu
        adres = f"https://t.me/{bot}?start={esleme_kodu(self.vt, datetime.now())}"
        return {"adres": adres, "qr": qr(adres)}

    def telegram_sil(self, v):
        return {"tamam": self.vt.esnaf_hesap_sil(int(v["telegram"]))}

    def engel(self, v):
        oturum = str(v["oturum"])
        if not re.fullmatch(r"[\w-]{1,64}", oturum):
            raise ValueError("Sohbet bulunamadı.")
        if v["engel"] is True:
            self.vt.engelle(oturum, v.get("ad") or "", datetime.now())
            return {"tamam": True}
        return {"tamam": self.vt.engel_kaldir(oturum)}

    def musteri_sil(self, v):
        return {"tamam": self.vt.musteri_sil(int(v["id"]), datetime.now())}

    def musteri_duzelt(self, v):
        return {"tamam": self.vt.musteri_duzelt(int(v["id"]), v["ad"], v.get("telefon"), datetime.now())}

    def musteri(self, v):
        self.vt.musteri_notu(int(v["id"]), v["notu"])
        return {"tamam": True}


ACIK = {f"/api/{ad}": ad for ad in ("mesaj", "dokun", "bildirimler", "komut", "randevularim", "veri_sil")}
OKUMA = {f"/api/panel/{ad}": ad for ad in ("ozet", "gun", "ayarlar", "musteriler", "gecmis", "telegram", "gunler", "rapor",
                                           "disa_aktar", "gecikme_plani", "saglik")}
YAZMA = {f"/api/panel/{ad}": ad for ad in ("saat", "karar", "iptal", "durum", "randevu", "hizmet", "calisma", "berber", "berber_sil",
                                           "once_sor", "musteri", "musteri_sil", "isletme", "bilgiler", "telegram_esle",
                                           "telegram_sil", "engel", "toplu_iptal", "tasi", "gecikme", "kurallar", "izin",
                                           "izin_sil", "musteri_duzelt")}


class Istek(BaseHTTPRequestHandler):
    uygulama = None  # sunucu_kur doldurur

    def _gonder(self, kod, veri, tur="application/json; charset=utf-8", cerez=None, ek=None):
        govde = veri if isinstance(veri, bytes) else json.dumps(veri, ensure_ascii=False).encode()
        self.send_response(kod)
        self.send_header("Content-Type", tur)
        self.send_header("Content-Length", str(len(govde)))
        for ad, deger in {"Cache-Control": "no-store", **GUVENLIK, **(ek or {})}.items():
            self.send_header(ad, deger)
        if cerez is not None:
            omur = SURE if cerez else 0
            self.send_header("Set-Cookie", f"panel={cerez}; HttpOnly; SameSite=Strict; Path=/; Max-Age={omur}")
        self.end_headers()
        self.wfile.write(govde)

    def _statik(self, yol):
        """Sayfaların biçim ve betik dosyaları. Tarayıcı saklar ama her açılışta değişip değişmediğini sorar."""
        veri = (WEB / yol[1:]).read_bytes()
        iz = f'"{hashlib.sha256(veri).hexdigest()[:16]}"'
        ek = {"Cache-Control": "no-cache", "ETag": iz}
        if self.headers.get("If-None-Match") == iz:
            return self._gonder(304, b"", STATIK[yol], ek=ek)
        self._gonder(200, veri, STATIK[yol] + ("" if yol.endswith(".svg") else "; charset=utf-8"), ek=ek)

    def _tanitim(self, berber):
        """Telefonun ana ekranına eklenince görünecek ad ve simge."""
        ad = self.uygulama.sohbet.isletme
        self._gonder(200, {"name": ad + (" berber ekranı" if berber else ""), "short_name": "Berber ekranı" if berber else ad[:20],
                           "start_url": "/berber" if berber else "/", "display": "standalone", "lang": "tr",
                           "background_color": "#f6f3ee", "theme_color": "#1f3a3d",
                           "icons": [{"src": "/simge.svg", "sizes": "any", "type": "image/svg+xml"}]},
                     "application/manifest+json; charset=utf-8")

    def _adres_uygun(self):
        """Yalnızca localhost veya doğrudan IP. Başka bir alan adı bu bilgisayara yönlendirilerek kullanılamaz."""
        ad = self.headers.get("Host", "").rsplit(":", 1)[0]
        try:
            return ad == "localhost" or bool(ipaddress.ip_address(ad))
        except ValueError:
            return False

    def _anahtar(self):
        try:
            c = SimpleCookie(self.headers.get("Cookie", "")).get("panel")
            return c.value if c else None
        except CookieError:
            return None

    def _bu_bilgisayar(self):
        return ipaddress.ip_address(self.client_address[0]).is_loopback

    def _calistir(self, is_):
        try:
            sonuc = is_()
            if isinstance(sonuc, Dosya):
                return self._gonder(200, sonuc.veri, sonuc.tur, ek={"Content-Disposition": f'attachment; filename="{sonuc.ad}"'})
            self._gonder(200, sonuc)
        except Cok as e:
            self._gonder(429, {"hata": str(e)})
        except Dolu:
            self._gonder(409, {"hata": "Bu saatte başka bir randevu veya dolu işareti var."})
        except LookupError:
            self._gonder(400, {"hata": "Eksik bilgi."})
        except (ValueError, TypeError, AttributeError, OverflowError) as e:
            self._gonder(400, {"hata": str(e) if re.search(r"[.]$", str(e)) else "Geçersiz bilgi."})

    def do_GET(self):
        if not self._adres_uygun():
            return self._gonder(403, {"hata": "Bu adresten açılmaz."})
        u, g = urlparse(self.path), self.uygulama.giris
        if u.path in STATIK:
            return self._statik(u.path)
        if u.path in ("/uygulama.webmanifest", "/berber.webmanifest"):
            return self._tanitim(u.path.startswith("/berber"))
        if u.path == "/api/dukkan":
            return self._calistir(lambda: {"isletme": self.uygulama.sohbet.isletme, **self.uygulama.vt.dukkan_durumu(datetime.now())})
        if u.path == "/":
            ad = html.escape(self.uygulama.sohbet.isletme).encode()
            sayfa = (WEB / "sohbet.html").read_bytes().replace(b"__ISLETME__", ad)
            return self._gonder(200, sayfa.replace(b"__SES__", b"true" if self.uygulama.ses else b"false"),
                                "text/html; charset=utf-8")
        if u.path == "/gizlilik":
            metin = html.escape(gizlilik_metni(self.uygulama.vt)).encode()
            return self._gonder(200, (WEB / "gizlilik.html").read_bytes().replace(b"__METIN__", metin), "text/html; charset=utf-8")
        girisli = g.gecerli(self._anahtar())
        if u.path == "/berber":
            sayfa = "berber.html" if girisli else "giris.html"
            govde = (WEB / sayfa).read_bytes()
            if not girisli:
                govde = govde.replace(b"__KURULU__", b"true" if g.kurulu() else b"false")
            return self._gonder(200, govde, "text/html; charset=utf-8")
        if u.path in OKUMA:
            if not girisli:
                return self._gonder(401, {"hata": "Önce giriş yapın."})
            sorgu = {k: v[0] for k, v in parse_qs(u.query).items()}
            return self._calistir(lambda: getattr(self.uygulama, OKUMA[u.path])(sorgu))
        self._gonder(404, {"hata": "Bulunamadı."})

    def do_POST(self):
        # Gövde, istek reddedilecek olsa da okunur; yoksa Windows bağlantıyı yanıt ulaşmadan keser
        try:
            boy = int(self.headers.get("Content-Length", 0))
        except ValueError:
            boy = 0
        ses_mi = urlparse(self.path).path == "/api/ses"
        govde = self.rfile.read(min(max(boy, 0), EN_BUYUK_SES if ses_mi else 20_001))
        # audio/* da JSON gibi başka bir siteden izinsiz gönderilemeyen bir türdür
        if ses_mi and self._adres_uygun() and self.headers.get("Content-Type", "").startswith("audio/"):
            if not 0 < boy <= EN_BUYUK_SES:
                return self._gonder(413, {"hata": "Ses kaydı çok uzun."})
            return self._calistir(lambda: self.uygulama.sesli(self.headers.get("X-Oturum", ""), govde, self.client_address[0]))
        # JSON şartı, başka bir sitenin tarayıcı üzerinden form göndermesini engeller
        if not self._adres_uygun() or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self._gonder(403, {"hata": "İzin yok."})
        yol, g = urlparse(self.path).path, self.uygulama.giris
        if yol in YAZMA and not g.gecerli(self._anahtar()):
            return self._gonder(401, {"hata": "Önce giriş yapın."})
        try:
            if not 0 < boy <= 20_000:
                raise ValueError
            v = json.loads(govde)
            if not isinstance(v, dict):
                raise ValueError
        except ValueError:
            return self._gonder(400, {"hata": "Geçersiz istek."})
        if yol in ACIK:
            return self._calistir(lambda: getattr(self.uygulama, ACIK[yol])(v, self.client_address[0]))
        if yol in YAZMA:
            return self._calistir(lambda: getattr(self.uygulama, YAZMA[yol])(v))
        if yol in ("/api/giris", "/api/sifre"):
            return self._giris(yol, v, g)
        if yol == "/api/cikis":
            g.cik(self._anahtar())
            return self._gonder(200, {"tamam": True}, cerez="")
        self._gonder(404, {"hata": "Bulunamadı."})

    def _giris(self, yol, v, g):
        adres, sifre = self.client_address[0], v.get("sifre", "")
        try:
            if yol == "/api/sifre":  # ilk şifreyi belirleme veya değiştirme
                if not g.kurulu():
                    if not self._bu_bilgisayar():
                        return self._gonder(403, {"hata": "İlk şifre yalnızca bu bilgisayardan belirlenir."})
                elif not g.gecerli(self._anahtar()) or not g.gir(v.get("eski", ""), adres):
                    return self._gonder(403, {"hata": "Şu anki şifre yanlış."})
                g.belirle(sifre)
            anahtar = g.gir(sifre, adres) if g.kurulu() else None
        except Bekle:
            return self._gonder(429, {"hata": "Çok fazla yanlış deneme. Biraz bekleyip yeniden deneyin."})
        except ValueError as e:
            return self._gonder(400, {"hata": str(e)})
        if not anahtar:
            return self._gonder(403, {"hata": "Şifre yanlış."})
        self._gonder(200, {"tamam": True}, cerez=anahtar)

    def log_message(self, *a):
        pass  # müşteri mesajlarını ve adreslerini konsola yazma


def sunucu_kur(vt, adres="127.0.0.1", port=8000, model=None, ses=None):
    istek = type("BagliIstek", (Istek,), {"uygulama": Uygulama(vt, model, ses)})
    return ThreadingHTTPServer((adres, port), istek)


def zamanlayici(vt, yedek_klasoru):
    """Süresi dolan istekler, bekleme listesi, hatırlatmalar ve günlük yedek. Ekranlar kapalıyken de çalışır."""
    while True:
        simdi = datetime.now()
        for is_ in (lambda: vt.suresi_dolanlar(simdi), lambda: vt.bekleme_isle(simdi), lambda: vt.hatirlatma_uret(simdi),
                    lambda: vt.sabah_ozeti(simdi),
                    lambda: vt.yedekle(yedek_klasoru, simdi) and vt.temizle(simdi)):
            try:
                is_()
            except Exception as e:  # bir işin hatası diğerlerini durdurmasın
                print(f"Zamanlayıcı hatası: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        saat.sleep(20)


def modeli_hazirla(vt, model):
    """Modeli belleğe yükler ve dükkân açıkken orada tutar. Ollama sonradan açılırsa program yeniden başlatılmadan bağlanır."""
    onceki = None  # yalnızca durum değişince yazılır
    while True:
        try:
            bosta = DEVRE.bosta()
            if bosta is None or (bosta > SICAK_TUT and vt.dukkan_durumu(datetime.now())["acik"]):
                hata = isit(model)
                if bool(hata) != onceki:
                    onceki = bool(hata)
                    print(f"Yapay zekâ hazır: {model}" if not hata else
                          f"Yapay zekâ kullanılamıyor, bot kurallarla çalışıyor. Neden: {hata}", flush=True)
        except Exception as e:  # veritabanı o an meşgulse sonraki turda yeniden bakılır
            print(f"Model hazırlama hatası: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        saat.sleep(60)


def sesi_hazirla(ses):
    hata = ses.hazirla()
    print("Sesli mesaj hazır." if not hata else f"Sesli mesaj kullanılamıyor. Neden: {hata}", flush=True)


def telegrami_baslat(vt, sohbet, ses, hiz):
    try:
        from telegram_bot import TelegramBotu, anahtar_oku, baslat
    except ImportError:
        return print("Telegram kapalı: aiogram kurulu değil (.venv ortamıyla başlatın).", flush=True)
    anahtar = anahtar_oku(KOK / ".env")
    esnaf = Asistan(vt, sohbet.model, Sekreter(vt)) if sohbet.model else Sekreter(vt)
    if not anahtar:
        return print("Telegram kapalı: .env dosyasında TELEGRAM_ANAHTARI yok.", flush=True)
    botu = TelegramBotu(vt, sohbet, esnaf, gizlilik_metni(vt), ses, hiz=hiz)
    threading.Thread(target=baslat, args=(botu, anahtar), daemon=True).start()
    return botu


def ag_adresi():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # paket göndermez, yalnızca kullanılacak yerel adresi öğrenir
            return s.getsockname()[0]
        except OSError:
            return None


def main():
    a = argparse.ArgumentParser(description="Berber randevu sunucusu")
    a.add_argument("--port", type=int, default=8000)
    a.add_argument("--veritabani", default=str(Path(__file__).parent / "randevu.db"))
    a.add_argument("--ag", action="store_true", help="aynı Wi-Fi ağındaki telefonlardan da açılsın")
    a.add_argument("--model", default=MODEL, help="Ollama'daki model adı")
    a.add_argument("--modelsiz", action="store_true", help="yapay zekâ olmadan, yalnızca kurallarla çalış")
    a.add_argument("--ses-modeli", default=SES_MODELI, help="turbo (doğru, yavaş) veya small (hızlı, daha çok yanılır)")
    a.add_argument("--ses-yok", action="store_true", help="sesli mesajı kapat")
    a.add_argument("--telegram-yok", action="store_true", help="anahtar olsa da Telegram'a bağlanma")
    a.add_argument("--sifre-sifirla", action="store_true", help="berber şifresini siler ve çıkar")
    s = a.parse_args()
    vt = Veritabani(s.veritabani)
    if s.sifre_sifirla:
        vt.ayar_sil("sifre")
        return print("Şifre silindi. Sunucuyu açıp berber ekranından yenisini belirleyin.")
    if s.ag and not Giris(vt).kurulu():
        sys.exit("Önce --ag olmadan açıp berber ekranından şifre belirleyin.")
    threading.Thread(target=zamanlayici, args=(vt, Path(s.veritabani).parent / "yedek" / Path(s.veritabani).stem),
                     daemon=True).start()
    model = None if s.modelsiz else s.model
    ses = None if s.ses_yok or not importlib.util.find_spec("faster_whisper") else Ses(vt, s.ses_modeli)
    sunucu = sunucu_kur(vt, "0.0.0.0" if s.ag else "127.0.0.1", s.port, model, ses)
    if ses:
        threading.Thread(target=sesi_hazirla, args=(ses,), daemon=True).start()
    if not s.telegram_yok:
        uygulama = sunucu.RequestHandlerClass.uygulama
        if botu := telegrami_baslat(vt, uygulama.sohbet, ses, uygulama.hiz):
            uygulama.telegram_acik = lambda: botu.bagli
    if model:
        threading.Thread(target=modeli_hazirla, args=(vt, model), daemon=True).start()
    for ad in ["127.0.0.1"] + ([ag_adresi()] if s.ag and ag_adresi() else []):
        print(f"Müşteri sohbeti: http://{ad}:{s.port}   Berber ekranı: http://{ad}:{s.port}/berber", flush=True)
    sunucu.serve_forever()


if __name__ == "__main__":
    main()
