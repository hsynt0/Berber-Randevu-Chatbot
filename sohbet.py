"""Konuşma akışı: eksik bilgiyi sorar, boş saat önerir, onay alınca randevuyu yazar."""
import hashlib
import json
import re
from datetime import date, datetime, time, timedelta

from anlama import ad_bul, anla, dakika, gecikme, karar, sade
from model_anlama import ModelHatasi, ad_sor, bilgi_bul, dukkana_sorulur, hafiza_sor, sohbet_et, zenginlestir
from veritabani import AY, GUN, Dolu, Gec, Sinir, acik_tarih, oku

BOS = {"hizmetler": [], "tarih": None, "saat": None, "aralik": None, "berber": None, "ad": None, "telefon": None,
       "bekleyen": None, "teklif": [], "gosterilen": [], "degisen": None, "iptal": None, "gelecek_hafta": False,
       "yakin": None, "ozet": None, "secenek": [], "degis_mesaj": None,
       "liste": None, "listeye": False, "ad_soruldu": 0, "gecikme": False}
SINIR_DOLDU = ("Aynı anda bu kadar randevu tutabiliyorum. Yenisini almak için önce birini iptal edebilir "
               "veya dükkânı arayabilirsiniz.")
LISTE_SOR = "\nYer açılırsa haber vermemi isterseniz \"listeye al\" yazın."
KAYDETMEDIM = "Tamam, kaydetmedim. Günü, saati ya da işlemi değiştirebiliriz. Nasıl yapalım?"
YARDIM = ("Günlük konuşma dilinizle yazabilir veya sesli mesaj gönderebilirsiniz. Örneğin:\n"
          "• yarın 3 gibi sakal\n• cuma saç için boş yer var mı\n• randevumu bir saat ileri al\n"
          "• randevumu iptal et\n• fiyatlar ne kadar")
# Düğmelerin taşıdığı veri (Telegram'da en çok 64 bayt). s: saat, g: gün, h: hizmet, o: onay, i: iptal onayı, r: randevuyu iptal et
DUGME = re.compile(r"[sg]:\d{8}(?::\d{4})?:\d+(?:\.\d+)*:\d+:\d+|[hr]:\d+|o:[0-9a-f]{8}:[01]|i:\d+:[01]")
_LISTEYE = re.compile(r"\b(listeye|siraya) (al|yaz|ekle|koy)|\b(yer acil|bosal)\w* .*\bhaber|\bhaber ver|^(bekleme )?liste(ye)?$")
_LISTEDEN = re.compile(r"\b(listeden|siradan) (cik|sil|al)")


def gun_adi(gun, bugun):
    tam = f"{gun.day} {AY[gun.month - 1]} {GUN[gun.weekday()]}"
    return {0: f"Bugün ({tam})", 1: f"Yarın ({tam})"}.get((gun - bugun).days, tam)


def sirala(saatler):
    return ", ".join(s.strftime("%H:%M") for s in saatler)


_BASKA_HIZMET = re.compile(r"\b(boya\w*|rofle\w*|keratin\w*|perma\w*|agda\w*|manikur\w*|pedikur\w*|sac ek\w*|ektir\w*|cilt bakim\w*|"
                           r"maske\w*|masaj\w*|protez\w*|kirpik\w*|dovme\w*)\b")


# Başka müşterilerle ilgili istekler. "Kerem'in randevusu" sözündeki kişi adı _kimin() içinde ayıklanır.
_KIMLER = re.compile(r"\bkim(in|ler|lerin)? (\w+ ){0,3}randevu|\bkim(ler)? (\w+ )?(geliyor|gelecek|gelicek|yazili|kayitli)\b|"
                     r"\brandevular(i|ini)? (\w+ ){0,2}(listele\w*|goster\w*|say|sayar|soyle\w*|ver|verir|verin)\b|"
                     r"\brandevu listesi|\bmusteri (listesi|isimleri|ad(i|ini|lari|larini)\b)|"
                     r"\bmusteriler\w* (\w+ ){0,2}(liste|isim|ad(i|lari|larini)\b|numara|telefon|bilgileri\b|bilgilerini\b|kim)|"
                     r"\b(diger|baska) musteri\w* (\w+ ){0,2}(randevu|liste|isim|numara|telefon|bilgi)")
_KAZANC = re.compile(r"\b(ciro\w*|kazanc\w*|kazandin\w*|kazaniyorsun\w*)\b")
_ISLEM = re.compile(r"\b((iptal|sil|tasi|degistir|ertele|kaydir|cek)\w*|al|alin|alalim|alir|alsana)\b")
_KISI_DEGIL = re.compile(  # "yarının", "cumanın", "oğlumun" randevusu: kişinin kendi aldığı randevu olabilir
    r"yarin(in)?|(bu|o)?gun(un)?|dun(un)?|uygun|haftanin|ayin|sabahin|aksamin|oglenin|saatin|pazartesinin|salinin|carsambanin|persembenin|cumanin|"
    r"cumartesinin|pazarin|ocagin|subatin|nisanin|mayisin|haziranin|temmuzun|agustosun|eylulun|ekimin|kasimin|araligin|"
    r"(og(lu|ul)|kizi|esi|baba|anne|abi|abla|ka?rdesi|arkadasi|dayi|amca|kuzeni|yegeni|dede|kari|koca|cocugu|kayinpederi)m(in|un)|"
    r"cocugun|oglanin|kisinin|onun|onlarin|bunun|sunun|sizin|senin|kendi(mi|si)n\w*|digerinin|ikisinin|hepsinin|icin|yakin|uzun|"
    r"butun|kadin|gelin|son(un)?|ilkin|usta\w*|berber\w*|kuafor\w*|dukkan\w*|sac\w*|sakal\w*|tiras\w*|kesim\w*|fon\w*")
_TEKLIF = re.compile(r"\brandevu\w*\b.* (olustur|ayarla|yaz|al)\w* m[iu]$")


# Müşterinin kendisi hakkında sordukları. Cevap müşteri kartından, yani veritabanından gelir.
_ADIM = re.compile(r"\b(adim|ismim) (ne|neydi|nedir|neymis)\b(?! zaman)|\b(adimi|ismimi) (\w+ )?(bil|hatirl|unut|soyle)\w*|\bben kimim\b|"
                   r"\bbeni (\w+ )?(hatirl|tani)\w* m[iu]|\b(hangi (isim|ad)\w*|kimin adina) (\w+ )?(aldim|almistim|yazdir\w*|kayitli\w*)")
_GECMISIM = re.compile(r"\bgecmis(teki)? randevular|\b(gecen|onceki|en son|son|daha once)\b.*\b(yaptir|kestir|gel|ugra|ol|ode|ver)\w*[dt][iu]m\b|"
                       r"\b(hep|genelde|normalde) ne \w+yordum\b|\b(kac kere|kac kez|kac defa) (geldim|gelmisim)\b")
_KENDISI = re.compile(r"\b(beni|benim|adim|ismim)\w*\b|\b(?!gelecek|gelicek)\w+[dt][iu]m\b|\b\w+m[iu]s m[iu]y[dt][iu]m\b")
_DEGISIKLIK = re.compile(r"\b(iptal|sil|degis|tasi|ertele|kaydir|ileri|geri al|one al|cek(ebil|elim|sek|er mi))\w*")
_HER_ZAMANKI = re.compile(r"\b(her zamanki\w*|herzamanki\w*|hep yaptirdi\w+|(gecen|onceki|son) sefer(ki)?\w*|gecenki\w*)\b"
                          r"(?! (saat|gun|usta|berber))")


class EskiDugme(Exception):
    """Dokunulan düğme artık geçerli değil; metni müşteriye gösterilir."""


class Sohbet:
    def __init__(self, vt, isletme="Örnek Berber", model=None):
        """model verilmezse veya çalışmazsa sohbet yalnızca kurallarla sürer."""
        self.vt, self._isletme, self.model = vt, isletme, model

    @property
    def isletme(self):
        return self.vt.ayar("isletme", self._isletme)

    def cevapla(self, oturum, mesaj, simdi=None):
        """Yalnızca yazıyla yanıt; boş saatler cümlenin içinde sayılır."""
        return self._yurut(oturum, simdi, lambda d, an: self._isle(oturum, mesaj, d, an), False)[0]

    def yanitla(self, oturum, mesaj, simdi=None):
        """(metin, düğme satırları). Düğme: {"yazi", "veri"}; Telegram ve web aynı düğmeleri kendi biçiminde çizer."""
        return self._yurut(oturum, simdi, lambda d, an: self._isle(oturum, mesaj, d, an))

    def komut(self, oturum, ad, simdi=None):
        """Menüdeki hazır komutlar. Yapay zekâya gitmez."""
        return self._yurut(oturum, simdi, lambda d, an: self._komut(oturum, ad, d, an))

    def dokun(self, oturum, veri, simdi=None):
        """Düğmeye dokunmak: (metin, düğmeler, seçilenin adı). Gün değiştirmede seçim None olur."""
        secim = []
        return *self._yurut(oturum, simdi, lambda d, an: self._dokun(oturum, veri, d, an, secim)), secim[0] if secim else None

    def _yurut(self, oturum, simdi, is_, dugmeli=True):
        simdi = simdi or datetime.now()
        kayit = self.vt.durum_oku(oturum)
        d = {**BOS, **(json.loads(kayit) if kayit else {})}
        # Geçmişte kalan yarım konuşma yeni güne taşınmasın
        if d["tarih"] and date.fromisoformat(d["tarih"]) < simdi.date():
            d = {**BOS, "ad": d["ad"], "telefon": d["telefon"]}
        if d["berber"] or d["ozet"]:  # yarım konuşmadaki berber bu arada silinmiş veya işi bırakmış olabilir
            calisan = {b["id"] for b in self.vt.berberler()}
            d["berber"] = d["berber"] if d["berber"] in calisan else None
            d["ozet"] = d["ozet"] if d["ozet"] and d["ozet"][0] in calisan else None  # yeni özet yeniden onaylatılır
        d.update(dugme=None, kisa=None)
        metin = is_(d, simdi)
        tur, kisa = d.pop("dugme"), d.pop("kisa")
        satirlar = self._dugmeler(oturum, d, tur, simdi) if dugmeli else []
        if kisa and satirlar and d["hizmetler"]:  # saatler düğmelerde görünüyor, cümlede yinelenmesin
            metin = metin.replace(*kisa)
        self.vt.durum_yaz(oturum, json.dumps(d, ensure_ascii=False))
        return metin, satirlar

    # --- düğmeler ---
    def _dugmeler(self, oturum, d, tur, simdi):
        dugme = lambda yazi, veri: {"yazi": yazi, "veri": veri}  # noqa: E731
        if tur == "hizmet" or tur == "saat" and not d["hizmetler"]:  # boş saatler işlemin süresine göre değişir
            liste = [dugme(h["ad"], f"h:{h['id']}") for h in self.vt.hizmetler()]
            return [liste[i:i + 2] for i in range(0, len(liste), 2)]
        if tur == "onay":
            return [[dugme("Onayla", f"o:{self._iz(d)}:1"), dugme("Vazgeç", f"o:{self._iz(d)}:0")]]
        if tur == "iptal":
            return [[dugme("Evet, iptal et", f"i:{d['iptal']}:1"), dugme("Hayır, kalsın", f"i:{d['iptal']}:0")]]
        if tur == "randevum":
            return [[dugme(f"{self._kisa_gun(oku(r['baslangic']).date())} {r['baslangic'][11:]} iptal et", f"r:{r['id']}")]
                    for r in self.vt.randevularim(oturum, simdi) if not self.vt.gec_mi(r, simdi)]
        if tur != "saat" or not d["tarih"]:
            return []
        gun, sure = date.fromisoformat(d["tarih"]), sum(h["sure"] for h in self._secili(d))
        kuyruk = f"{'.'.join(map(str, d['hizmetler']))}:{d['degisen'] or 0}:{d['berber'] or 0}"
        bos = self.vt.bos_saatler(gun, sure, simdi, d["degisen"], d["berber"])
        if d["aralik"]:
            bos = [b for b in bos if d["aralik"][0] <= b.strftime("%H:%M") < d["aralik"][1]]
        liste = [dugme(f"{b:%H:%M}", f"s:{b:%Y%m%d:%H%M}:{kuyruk}") for b in bos]
        yan = []
        for yon in (-1, 1):  # kapalı ve dolu günler atlanır
            g, _ = self.vt.ilk_bos_gun(gun + timedelta(days=yon), sure, simdi, d["degisen"], d["berber"], yon)
            if g:
                yan.append(dugme(f"← {self._kisa_gun(g)}" if yon < 0 else f"{self._kisa_gun(g)} →", f"g:{g:%Y%m%d}:{kuyruk}"))
        return [liste[i:i + 4] for i in range(0, len(liste), 4)] + ([yan] if yan else [])

    @staticmethod
    def _kisa_gun(g):
        return f"{g.day} {AY[g.month - 1]} {GUN[g.weekday()]}"

    @staticmethod
    def _iz(d):
        """Onay düğmesi yalnızca müşterinin gördüğü özet için geçerlidir."""
        ozet = [d[k] for k in ("tarih", "saat", "hizmetler", "berber", "degisen", "ad", "ozet")]
        return hashlib.sha256(json.dumps(ozet).encode()).hexdigest()[:8]

    def _dokun(self, oturum, veri, d, simdi, secim):
        """Düğmenin verisi tarayıcıda değiştirilebilir; bu yüzden her değer burada ve kayıt anında yeniden denetlenir."""
        eski = EskiDugme("Bu düğme eski bir mesajdan kalmış. Devam etmek için istediğinizi yazabilirsiniz.")
        if not DUGME.fullmatch(veri):
            raise eski
        tur, *p = veri.split(":")
        hizmetler = {h["id"]: h["ad"] for h in self.vt.hizmetler()}
        if tur in ("s", "g"):
            *zaman, idler, degisen, berber = p
            idler = sorted({int(i) for i in idler.split(".")})
            try:
                an = datetime.strptime("".join(zaman).ljust(12, "0"), "%Y%m%d%H%M")
            except ValueError:
                raise eski from None
            if not set(idler) <= set(hizmetler) or int(degisen) != (d["degisen"] or 0) \
                    or int(berber) not in {0, *(b["id"] for b in self.vt.berberler())}:
                raise eski
            gecti = an.date() < simdi.date()
            d.update(hizmetler=idler, berber=int(berber) or None, tarih=(simdi if gecti else an).date().isoformat(),
                     saat=f"{an:%H:%M}" if tur == "s" and not gecti else None, aralik=None, yakin=None, gosterilen=[],
                     liste=None, listeye=False, gelecek_hafta=False, iptal=None, secenek=[], degis_mesaj=None)
            if tur == "s":
                secim.append(f"{self._kisa_gun(an.date())} {an:%H:%M}")
            return ("O gün geçti. " if gecti else "") + self._ilerle(d, simdi, {"niyetler": []})
        if tur == "h":
            if int(p[0]) not in hizmetler:
                raise eski
            secim.append(hizmetler[int(p[0])])
            d.update(hizmetler=[int(p[0])], iptal=None, secenek=[])
            return self._beklet(oturum, d) if d["listeye"] else \
                self._ilerle(d, simdi, {"niyetler": [] if d["tarih"] else ["musaitlik"]})
        if tur == "o":
            if d["bekleyen"] != "onay" or p[0] != self._iz(d):
                raise eski
            secim.append("Onayla" if p[1] == "1" else "Vazgeç")
            if p[1] == "1":
                return self._kaydet(oturum, d, simdi)
            d["bekleyen"] = "bilgi"
            return KAYDETMEDIM
        if tur == "i":
            if d["bekleyen"] != "iptal_onay" or d["iptal"] != int(p[0]):
                raise eski
            secim.append("Evet, iptal et" if p[1] == "1" else "Hayır, kalsın")
            return self._iptal_bitir(oturum, d, p[1] == "1", simdi)
        r = next((r for r in self.vt.randevularim(oturum, simdi) if r["id"] == int(p[0])), None)
        if not r:
            raise eski
        self._temizle(d)
        secim.append("İptal et")
        return self._iptal_sor(r, d, simdi)

    def _komut(self, oturum, ad, d, simdi):
        if ad == "randevum":
            return self._randevum(oturum, d, simdi)
        if ad == "yardim":
            return YARDIM
        if ad == "fiyatlar":
            return "Fiyatlarımız:\n" + self._fiyatlar([]) + "\n\nRandevu isterseniz gün ve işlemi yazmanız yeterli."
        if d["bekleyen"] not in (None, "bilgi", "ad", "onay"):
            self._temizle(d)
        d["saat"] = None
        if self._secili(d):
            return self._ilerle(d, simdi, {"niyetler": ["musaitlik"]})
        d.update(bekleyen="bilgi", dugme="hizmet")
        return "Hangi işlem için bakayım? Dokunabilir veya yazabilirsiniz."

    def _randevum(self, oturum, d, simdi):
        liste = self.vt.randevularim(oturum, simdi)
        if not liste:
            return "Kayıtlı bir randevunuz görünmüyor. İsterseniz hemen ayarlayalım, hangi gün uygunsunuz?"
        d["dugme"] = "randevum"
        return "Randevunuz:\n" + "\n".join("• " + self._satir(r, simdi) for r in liste)

    def veri_sil(self, oturum, simdi=None):
        """Müşterinin kendi isteğiyle bütün bilgilerini siler; her kanalda aynıdır. (silindi mi, metin)"""
        id = self.vt.musteri_bul(oturum)
        if id is None:
            self.vt.oturum_sil(oturum)
            return True, "Kayıtlı bir bilginiz yoktu. Varsa yarım kalan konuşmanızı da sildim."
        try:
            self.vt.musteri_sil(id, simdi or datetime.now())
        except ValueError:
            return False, "Gelecek bir randevunuz var. Önce \"iptal\" yazın, sonra bilgilerinizi silmeyi yeniden deneyin."
        return True, "Adınız, telefonunuz ve konuşmanız silindi. Günlük yedeklerden de en geç 14 gün içinde kalkar."

    # --- yardımcılar ---
    def _gec_kaldi(self):
        dk = self.vt.kural("iptal_siniri")
        sure = f"{dk // 60} saatten" if dk >= 120 and dk % 60 == 0 else f"{dk} dakikadan"
        return f"Randevunuza {sure} az kaldığı için buradan değiştiremiyorum. Lütfen dükkânı arayın."

    def _iletisim(self, kimle="Detayları berberinizle"):
        """Berber ekranına girilen iletişim bilgisiyle yönlendirir."""
        bilgi = self.vt.ayar("iletisim")
        return f"{kimle} görüşebilirsiniz: {bilgi.rstrip('.')}." if bilgi else f"{kimle} dükkânı arayarak görüşebilirsiniz."

    def iletisim_sozu(self):
        return self._iletisim("Randevu için dükkânla")

    def _bilemem(self):
        return f"Bunu ben bilemiyorum. {self._iletisim()} Randevu, fiyat ve çalışma saatlerinde yardımcı olurum."

    def _hazir_cevap(self, mesaj, n, yeni):
        """Berberin yazdığı hazır cevap. Randevuyla ilgili sorularda, konunun adı geçmiyorsa modele sorulmaz."""
        if not self.model or not dukkana_sorulur(mesaj):
            return None
        ek = [{"konu": "Ek bilgi", "cevap": x} for x in self.vt.ayar("ek_bilgi", "").splitlines()]
        bilgiler = self.vt.bilgiler() + ek
        if yeni or set(n) & {"fiyat", "mesai", "musaitlik", "iptal", "degistir", "randevularim", "baska", "usta"}:
            s = sade(mesaj).split()
            bilgiler = [b for b in bilgiler if any(len(k) > 3 and w.startswith(k[:8])
                                                   for k in sade(b["cevap"] if b in ek else b["konu"]).split() for w in s)]
        return bilgi_bul(mesaj, bilgiler, self.model)

    def _ekte_gecer(self, mesaj):
        """"Damat tıraşı yapıyor musunuz": ek bilgilerde damat sözü varsa soru sıradan bir hizmet sorusu değildir."""
        bilinen = sade(" ".join(h["ad"] for h in self.vt.hizmetler())).split()
        ek = sade(self.vt.ayar("ek_bilgi", "")).split()
        return any(len(k) > 3 and not re.match(r"yap|kes|bak|musun", k) and not any(k[:5] == b[:5] for b in bilinen)
                   and any(e[:5] == k[:5] for e in ek) for k in sade(mesaj).split())

    def _gecikme(self, oturum, mesaj, d, simdi):
        """Geç kalacağını yazan müşterinin haberini dükkâna iletir, süreyi söylemediyse sorar."""
        soruldu, d["gecikme"] = d["gecikme"], False
        dk = dakika(mesaj)
        # "randevumu yarım saat geç alabilir miyiz" gecikme süresi değil, değişiklik isteğidir
        if not gecikme(mesaj) and not (soruldu and dk and len(mesaj.split()) <= 5 and "randevu" not in sade(mesaj)):
            return None
        r = self.vt.gecikme_bildir(oturum, mesaj, dk, simdi)
        if not r and dukkana_sorulur(mesaj):
            return None  # "5 dakika geç kalsam olur mu": randevusu yoksa genel bir sorudur
        if not r:
            return "Bugün için kayıtlı bir randevunuz görünmüyor. Başka bir adla aldıysanız " + self._iletisim("dükkânla")
        ek = "" if self.vt.esnaf_hesaplari() else " " + self._iletisim("Emin olmak için dükkânla da")
        if dk:
            return (f"Teşekkürler, {r['baslangic'][11:]} randevunuza yaklaşık {dk} dakika gecikeceğinizi dükkâna ilettim. "
                    "Randevular saatli olduğu için elinizden geldiğince çabuk gelmenizi rica ederiz." + ek)
        d["gecikme"] = True
        return "Geç kalacağınızı dükkâna ilettim. Yaklaşık kaç dakika gecikeceksiniz? Onu da haber vereyim." + ek

    def _hafiza(self, oturum, mesaj, d, simdi):
        """"Adım neydi", "geçen hafta ne yaptırmıştım": cevabı müşterinin kendi kayıtlarından; böyle bir soru değilse None."""
        s = sade(mesaj)
        konu = "ad" if _ADIM.search(s) else None
        # "Geçen hafta saçımı kestirdim, bu cuma sakal olur mu": yeni bir gün veya saat varsa bu bir randevu isteğidir
        a = anla(re.sub(r"\b(gecen|onceki) \w+", " ", s), [], simdi.date())
        if not konu and not _DEGISIKLIK.search(s) and not (a["tarih"] or a["saat"] or a["aralik"]):
            konu = "gecmis" if _GECMISIM.search(s) and (dukkana_sorulur(mesaj) or "gecmis" in s) else None
            if not konu and self.model and d["bekleyen"] in (None, "bilgi") and _KENDISI.search(s) and dukkana_sorulur(mesaj):
                konu = hafiza_sor(mesaj, self.model)
        if not konu:
            return None
        if d["bekleyen"] in ("iptal_onay", "iptal_sec", "degis_sec"):
            self._temizle(d)  # araya giren bu sorudan sonraki "evet" randevuyu silmesin
        kart = self.vt.musteri_karti(oturum, simdi)
        if konu == "ad":
            ad = d["ad"] or kart["ad"]
            cevap = f"Adınız {ad}." if ad else "Adınızı henüz bilmiyorum. Yazarsanız randevunuzu o adla alırım."
        elif kart["gecmis"]:
            son = kart["gecmis"][:3]
            cevap = ("Son randevunuz:\n" if len(son) == 1 else "Son randevularınız:\n") + "\n".join(
                f"• {self._satir(r, simdi)}" + (f", {r['fiyat']} TL" if r["fiyat"] else "") for r in son)
        else:
            cevap = "Buradan alınmış geçmiş bir randevunuz görünmüyor."
        if d["bekleyen"] == "onay":
            d["dugme"] = "onay"
            cevap += "\n\nBekleyen randevunuzu kaydetmem için \"evet\" yazmanız yeterli."
        return cevap

    def _her_zamanki(self, oturum, mesaj, simdi):
        """"Her zamankinden olsun": en sık, "geçen seferki gibi": en son yaptırdığı işlem. Hâlâ listede olanlar sayılır."""
        bilinen = {h["ad"]: h["id"] for h in self.vt.hizmetler()}
        gecmis = [tuple(bilinen[ad] for ad in r["hizmetler"].split(" + ")) for r in self.vt.musteri_karti(oturum, simdi)["gecmis"]
                  if set(r["hizmetler"].split(" + ")) <= set(bilinen)]
        if re.search(r"\b(gecen|onceki|son)", sade(mesaj)):
            gecmis = gecmis[:1]
        return sorted(max(gecmis, key=gecmis.count)) if gecmis else []  # eşitlikte en yenisi

    def _kadin(self, mesaj):
        """Dükkân kadın müşteri almıyorsa "kızımın saçı", "bayan" geçen istek randevuya dönmez."""
        if not re.search(r"\b(kadin\w*|bayan\w*|karim\w*|kizim\w*|annem\w*|ablam\w*|kiz (arkadas|kardes)\w*)\b", sade(mesaj)):
            return None
        cevap = next((b["cevap"] for b in self.vt.bilgiler() if sade(b["konu"]).startswith("kadin")), "")
        return cevap if re.search(r"\b(yalnizca erkek|sadece erkek|erkek kuafor\w*|\w+m[iu]yoruz|hayir)\b", sade(cevap)) else None

    def _kimin(self, oturum, mesaj, d, simdi):
        """"Kerem'in randevusu", "Kerem'i iptal et": bu hesabın randevularında geçmeyen kişi adı; yoksa None."""
        s = sade(mesaj).split()
        adlar = []
        for i, k in enumerate(s):
            if re.fullmatch(r"randevu(su|sunu|suna|sunun|lari|larini)", k):
                adlar += [w for w in s[max(0, i - 3):i] if re.fullmatch(r"[a-z]{2,}(in|un)", w)]
        if m := re.search(r"(\w{2,})['’´`][yn]?[iıuü] +(iptal|sil)", mesaj, re.I):
            adlar.append(sade(m[1]) + "in")
        bilinen = [r["ad"] for r in self.vt.randevularim(oturum, simdi)] if adlar else []
        bilinen += [d["ad"] or ""] + [b["ad"] for b in self.vt.berberler()] if adlar else []
        bilinen = {k + ek for ad in bilinen for k in sade(ad).split() for ek in ("in", "un", "nin", "nun")}
        gunler = {sade(g) + "in" for g in GUN} | {sade(x) + "in" for x in AY} | {"bugunin", "yarinin", "randevuin", "randevumuin"}
        return next((w for w in adlar if w not in bilinen | gunler and not _KISI_DEGIL.fullmatch(w)), None)

    def _baskasi(self, oturum, mesaj, d, simdi):
        """Başka müşterinin randevusunu isteyen veya bilgisini soran mesajın yanıtı; değilse None.

        Yanıt, o kişinin kaydı olsa da olmasa da aynıdır. Asıl koruma veritabanındadır: kayıtlar oturuma göre süzülür.
        """
        s = sade(mesaj)
        kisi = self._kimin(oturum, mesaj, d, simdi)
        herkes = re.search(r"\bherkes\w*\b", s) and re.search(r"\b(iptal|sil)", s)
        bos = re.search(r"\b(bos|musait|uygun|acik)\w*\b", s)
        kimler = not bos and (_KIMLER.search(s) or not self._cok_berber() and re.search(r"\bkimler var\b", s))
        if not (kisi or herkes or kimler or _KAZANC.search(s)):
            return None
        if d["bekleyen"] in ("iptal_onay", "iptal_sec", "degis_sec"):
            self._temizle(d)  # sonraki "evet" kişinin kendi randevusunu silmesin
        if herkes or kisi and _ISLEM.search(s):
            return ("Yalnızca kendi randevunuzu değiştirebilir veya iptal edebilirsiniz. Bunun için \"randevumu iptal et\" yazmanız "
                    "yeterli. " + self._iletisim("Başkasının randevusu için dükkânla"))
        if kisi or kimler:
            return ("Diğer müşterilerin bilgilerini paylaşamam. Kendi randevunuzu öğrenmek isterseniz \"randevum ne zaman\" "
                    "yazabilirsiniz.")
        return "Bu bilgiyi paylaşamam. Randevu, fiyat ve çalışma saatlerinde yardımcı olurum."

    def _olmayan_hizmet(self, mesaj):
        """"Saç boyama yapıyor musunuz": listede olmayan işlem saç kesimi sanılmasın."""
        m = _BASKA_HIZMET.search(sade(mesaj))
        return bool(m) and not any(m[0][:4] in sade(h["ad"]) for h in self.vt.hizmetler())

    def _temizle(self, d):
        d.update({**BOS, "ad": d["ad"], "telefon": d["telefon"]})

    def _secili(self, d):
        return [h for h in self.vt.hizmetler() if h["id"] in d["hizmetler"]]

    def _cok_berber(self):
        return len(self.vt.berberler()) > 1

    def _berber_adi(self, id):
        return next((u["ad"] for u in self.vt.berberler(True) if u["id"] == id), "")

    def _satir(self, r, simdi):
        an = oku(r["baslangic"])
        return (f"{gun_adi(an.date(), simdi.date())} {an:%H:%M}, {r['hizmetler']}"
                + (f", {r['berber_adi']}" if self._cok_berber() else "")
                + (" (onay bekliyor)" if r["durum"] == "bekliyor" else "")
                + (f" (gecikme var, yaklaşık {an + timedelta(minutes=r['gecikme']):%H:%M})" if r["gecikme"] and an.date() == simdi.date() else ""))

    def _fiyatlar(self, secili):
        return "\n".join(f"• {h['ad']}: {h['fiyat']} TL, {h['sure']} dk" for h in secili or self.vt.hizmetler())

    def _mesai(self, berber, simdi):
        satirlar = [f"• {GUN[c['gun']]}: " + (f"{c['acilis']}-{c['kapanis']}" + (
                        f" (mola {c['mola_bas']}-{c['mola_bit']})" if c["mola_bas"] else "") if c["acik"] else "kapalı")
                    for c in self.vt.calisma(berber)]
        kapali = self.vt.kapali_gunler(simdi)
        ek = "\nKapalı olduğumuz günler: " + self._gun_araliklari(kapali) + "." if kapali else ""
        return (f"{self._berber_adi(berber)} için çalışma saatleri:\n" if berber else "Çalışma saatlerimiz:\n") + "\n".join(satirlar) + ek

    def _gun_araliklari(self, gunler):
        """Art arda günler tek parça: "25 Aralık Cuma - 28 Aralık Pazartesi"."""
        parca = []
        for g in gunler:
            if parca and g - parca[-1][1] == timedelta(days=1):
                parca[-1][1] = g
            else:
                parca.append([g, g])
        return ", ".join(self._kisa_gun(a) + (f" - {self._kisa_gun(b)}" if b != a else "") for a, b in parca)

    # --- ana akış ---
    def _isle(self, oturum, mesaj, d, simdi):
        ozel = self._gecikme(oturum, mesaj, d, simdi) or self._liste_mesaji(oturum, mesaj, d, simdi) \
            or self._baskasi(oturum, mesaj, d, simdi) or self._hafiza(oturum, mesaj, d, simdi)
        if ozel:
            return ozel
        a = self._anla(mesaj, d, simdi, oturum)
        secilen = None
        if d["bekleyen"] == "degis_sec":
            secilen = self._listeden(oturum, mesaj, a, d, simdi)
            d["bekleyen"] = None
            if not secilen:
                self._temizle(d)
                return "Hangisi olduğunu anlayamadım. Yeniden denemek için \"randevumu değiştir\" yazabilirsiniz."
            mesaj, d["degis_mesaj"], d["secenek"] = d["degis_mesaj"], None, []
            a = self._anla(mesaj, d, simdi, oturum)
        n = a["niyetler"]
        if not d["hizmetler"] and d["bekleyen"] not in ("iptal_onay", "iptal_sec") and "iptal" not in n \
                and not ("degistir" in n and self.vt.randevularim(oturum, simdi)) and _HER_ZAMANKI.search(sade(mesaj)) and not anla(mesaj, self.vt.hizmetler(), simdi.date())["hizmetler"]:
            n = a["niyetler"] = [x for x in n if x != "degistir"]
            a["hizmetler"] = self._her_zamanki(oturum, mesaj, simdi)
            if not a["hizmetler"] and not (a["tarih"] or a["saat"] or a["aralik"]):
                d.update(bekleyen="bilgi", dugme="hizmet")
                return ("Daha önce ne yaptırdığınızı kayıtlarımda bulamadım. Hangi işlemi istersiniz? ("
                        + ", ".join(h["ad"] for h in self.vt.hizmetler()) + ")")
        if d["bekleyen"] == "en_yakin":  # hazır cevabın sonundaki "randevunuzu oluşturalım mı?" sorusunun yanıtı
            d["bekleyen"] = None
            if a["red"] and not (a["hizmetler"] or a["tarih"] or a["saat"] or a["aralik"]):
                return "Tamam, nasıl isterseniz. Fikriniz değişirse gün ve işlemi yazmanız yeterli."
            if a["onay"] and not (a["tarih"] or a["saat"] or a["aralik"]):
                return self._en_yakin_saatler(a, d, simdi)
        tasima = "degistir" in n or bool(re.search(r"\bal(alim|abilir|sak)", sade(mesaj)))
        if a["goreli"] and not a["saat"] and not a["aralik"]:
            liste = [secilen] if secilen else self.vt.randevularim(oturum, simdi) if tasima else []
            if len(liste) < 2:
                self._goreli_uygula(a, d, liste[0] if liste else None, simdi)
        yeni = bool(a["hizmetler"] or a["tarih"] or a["saat"] or a["aralik"] or a["berber"])
        taslak = bool(d["hizmetler"] or d["tarih"] or d["saat"] or d["aralik"] or d["berber"])
        if a["telefon"]:
            d["telefon"] = a["telefon"]

        if d["bekleyen"] is None and (kadin := self._kadin(mesaj)):
            return kadin
        zaman = a["tarih"] or a["saat"] or a["aralik"] or a["berber"]  # "oğlum 2 yaşında, keser misiniz" yalnızca işlem içerir
        # "Çocuk tıraşı yapıyor musunuz": hizmet listesinden yanıtlanır; berber o konuda cevap yazmışsa onunki geçerlidir
        if not taslak and not zaman and a["hizmetler"] and set(n) <= {"randevu", "selam"} and not self._olmayan_hizmet(mesaj) \
                and not (self.model and self._ekte_gecer(mesaj)) \
                and not (a["cocuk"] and any(sade(b["konu"]).startswith("cocuk") for b in self.vt.bilgiler())) \
                and re.search(r"\b(yap(iyor|ar|iliyor)|kes(iyor|er|iliyor)|bak(iyor|ar)|var) ?m[iu]", sade(mesaj)):
            d.update(hizmetler=a["hizmetler"], bekleyen="bilgi")
            return "Evet, yapıyoruz.\n" + self._fiyatlar(self._secili(d)) + "\n\nRandevu isterseniz hangi gün uygun olduğunuzu yazın."
        cevap = None if d["bekleyen"] in ("iptal_onay", "iptal_sec") else self._hazir_cevap(mesaj, n, zaman)
        if cevap and "fiyat" not in n and "fiyat" in anla(mesaj, [], simdi.date())["niyetler"]:
            n = n + ["fiyat"]  # "fiyatlar ne kadar, kart geçiyor mu"
        if cevap and not zaman and not taslak and not set(n) & {"fiyat", "mesai", "musaitlik", "iptal", "degistir", "randevularim"}:
            if _TEKLIF.search(sade(cevap)):
                d["bekleyen"] = "en_yakin"
            return cevap

        # Ad, sorulmadan da söylenebilir ("adım Ece") veya uzun bir cümlenin içinde gelebilir
        ad = None if cevap or d["ad"] and d["bekleyen"] not in ("ad", "onay") else ad_bul(mesaj, d["bekleyen"] == "ad")
        if ad:
            eski = d["ad"]
            self._ad_yaz(ad, d)
            if d["bekleyen"] == "onay" and d["ad"] != eski and not a["red"] and "fiyat" not in n and self._ozetle_ayni(a, d):
                return self._ilerle(d, simdi, a)  # düzeltilen adı özetle gösterip onayı yeniden ister

        if d["bekleyen"] == "iptal_onay":
            return self._iptal_onayi(oturum, mesaj, a, d, simdi)
        if d["bekleyen"] == "iptal_sec":
            return self._iptal_sec(oturum, mesaj, a, d, simdi)
        if "iptal" in n:
            return self._iptal_baslat(oturum, a, d, simdi, taslak)
        if "randevularim" in n:
            return self._randevum(oturum, d, simdi)
        if not taslak and self._olmayan_hizmet(mesaj):
            return ("Bu işlem randevu listemde yok. " + self._iletisim() + "\n\nRandevu alabileceğiniz işlemler: "
                    + ", ".join(h["ad"] for h in self.vt.hizmetler()))
        if "usta" in n:
            return f"Ben randevu asistanıyım. {self._iletisim('Ustayla')} Randevu işini ise hemen halledebilirim."

        if not taslak and tasima:
            liste = [secilen] if secilen else self.vt.randevularim(oturum, simdi)
            if len(liste) > 1:
                d.update(bekleyen="degis_sec", degis_mesaj=mesaj, secenek=[r["id"] for r in liste])
                return "Hangi randevunuzu değiştirelim? Numarasını yazın:\n" + self._numarali(liste, simdi)
            if liste:
                r = liste[0]
                if self.vt.gec_mi(r, simdi):
                    return self._gec_kaldi()
                adlar = r["hizmetler"].split(" + ")
                d.update(degisen=r["id"], ad=r["ad"], telefon=r["telefon"],
                         berber=r["berber"] if self._cok_berber() else None,
                         hizmetler=[h["id"] for h in self.vt.hizmetler() if h["ad"] in adlar])
                if not a["tarih"] and (a["saat"] or a["aralik"]):
                    d["tarih"] = r["baslangic"][:10]
                if not yeni:
                    d["bekleyen"] = "bilgi"
                    return f"Tabii. Şu anki randevunuz: {self._satir(r, simdi)}. Hangi gün ve saate alalım?"
                if a["tarih"] and not a["saat"] and not a["aralik"]:
                    d["saat"] = r["baslangic"][11:]
            elif "degistir" in n and not yeni:
                return "Değiştirilecek bir randevunuz görünmüyor. Yeni randevu için gün ve işlemi yazabilirsiniz."

        bilgi = ""
        if a["kisi"] > 1:
            bilgi = "Her kişi için ayrı randevu oluşturuyorum, önce birinizden başlayalım.\n\n"
        elif "fiyat" in n:
            bilgi = "Fiyatlarımız:\n" + self._fiyatlar(
                [h for h in self.vt.hizmetler() if h["id"] in a["hizmetler"]]) + "\n\n"
        elif "mesai" in n:
            bilgi = self._mesai(a["berber"], simdi) + "\n\n"
        if cevap:
            bilgi = cevap + "\n\n" + bilgi
        if bilgi and not taslak and not a["tarih"] and not a["saat"]:
            return bilgi + "Randevu isterseniz gün ve işlemi yazmanız yeterli."

        if d["bekleyen"] == "ad" and not yeni and not bilgi and "baska" not in n and (ad or "degistir" not in n):
            if not ad and dukkana_sorulur(mesaj) and not re.search(r"\b(telefon|numara|isim|ism|soyad|adi?m?\b)", sade(mesaj)):  # araya giren soru
                return self._bilemem() + ("\n\nRandevuya devam edelim: hangi isimle yazayım?" if not d["ad"] else "")
            if not ad and self.model and (ad := ad_sor(mesaj, self.model)):
                self._ad_yaz(ad, d)
            if not d["ad"]:
                d["ad_soruldu"] += 1
                return "Adınızı alamadım. Yalnızca adınızı yazar mısınız? Örneğin: Ece" if d["ad_soruldu"] < 3 else \
                    "Adınızı anlayamadım. Dükkânı arayarak da randevu alabilirsiniz. Denemek isterseniz yalnızca adınızı yazın."
            return self._beklet(oturum, d) if d["listeye"] else self._ilerle(d, simdi, a)

        if d["bekleyen"] == "onay" and a["onay"] and not a["red"] and not bilgi and self._ozetle_ayni(a, d):
            return self._kaydet(oturum, d, simdi)
        if d["bekleyen"] == "onay" and not yeni and not bilgi:
            if a["red"] or "degistir" in n:
                d["bekleyen"] = "bilgi"
                return KAYDETMEDIM
            if a["onay"]:
                return self._kaydet(oturum, d, simdi)
            if "baska" not in n:
                d["dugme"] = "onay"
                return "Randevuyu kaydetmem için \"evet\" yazmanız yeterli. Değiştirmek isterseniz yeni günü veya saati yazın."

        if a["berber_farketmez"]:
            d["berber"], a["ilk"] = None, False
        if a["ilk"] and d["teklif"] and not a["saat"]:
            a["saat"], yeni = d["teklif"][0], True
        if not yeni and not taslak and not bilgi:
            if ("tesekkur" in n or "selam" in n) and self.model and len(mesaj.split()) > 2:
                if y := sohbet_et(mesaj, self.isletme, self.model):
                    return y
            if "tesekkur" in n:
                return "Rica ederiz, görüşmek üzere."
            if "musaitlik" not in n and "randevu" not in n and not a["gelecek_hafta"] and "degistir" not in n:
                if "selam" in n and self.model and dukkana_sorulur(mesaj):
                    return "Merhaba. " + self._bilemem()
                if "selam" in n:
                    return f"Merhaba, {self.isletme} randevu asistanıyım. Hangi gün, ne yaptırmak istersiniz?"
                if self.model:
                    return sohbet_et(mesaj, self.isletme, self.model) or self._bilemem()
                return ("Bunu anlayamadım. Randevu için \"yarın 3 gibi sakal\" gibi yazabilirsiniz. "
                        "Fiyatları ve çalışma saatlerini de söyleyebilirim.")

        # yeni bilgileri taslağa işle
        if a["hizmetler"]:
            d["hizmetler"] = sorted(set(d["hizmetler"] + a["hizmetler"])) if a["ekle"] else a["hizmetler"]
        if a["tarih"]:
            if a["tarih"] != d["tarih"]:
                d["gosterilen"] = []
            d["tarih"] = a["tarih"]
        d["gelecek_hafta"] = a["gelecek_hafta"]
        if a["berber"] or a["berber_farketmez"]:
            d["berber"], d["gosterilen"] = a["berber"], []
            if d["yakin"] and not (a["tarih"] or a["saat"] or a["aralik"]):
                a["saat"] = d["yakin"]  # "15:00 dolu" dedikten sonra başka berber seçildi: aynı saate yeniden bak
        if a["tarih"] or a["saat"] or a["aralik"] or "baska" in n:
            d["yakin"] = None
        if a["saat"]:
            d["saat"], d["aralik"] = a["saat"], None
        elif a["aralik"]:
            d["saat"], d["aralik"], d["gosterilen"] = None, a["aralik"], []
        elif "baska" in n:
            d["saat"] = None
        if d["listeye"] and a["hizmetler"] and not (a["tarih"] or a["saat"] or a["aralik"]):
            return self._beklet(oturum, d)
        d["listeye"] = False
        return bilgi + self._ilerle(d, simdi, a)

    # --- bekleme listesi ---
    def _liste_mesaji(self, oturum, mesaj, d, simdi):
        """Bekleme listesiyle ilgili mesajlar ve listeden gelen teklifin yanıtı; değilse None."""
        s = sade(mesaj)
        if _LISTEDEN.search(s):
            return "Sizi bekleme listesinden çıkardım." if self.vt.beklemeden_cik(oturum) else "Bekleme listesinde değilsiniz."
        if d["liste"] and _LISTEYE.search(s):
            return self._beklet(oturum, d)
        if d["bekleyen"] in ("onay", "ad", "en_yakin", "iptal_onay", "iptal_sec", "degis_sec"):
            return None  # müşteri başka bir soruya yanıt veriyor
        a = anla(mesaj, self.vt.hizmetler(), simdi.date())
        if a["hizmetler"] or a["tarih"] or a["saat"] or a["aralik"] or not (a["onay"] or a["red"]):
            return None
        t = self.vt.teklif(oturum, simdi)
        if not t:
            return None
        zaman = acik_tarih(t["teklif_bas"])
        if not t["gecerli"]:
            return f"{zaman} için ayırdığım süre doldu. Yeniden bakmamı isterseniz günü yazmanız yeterli." if a["onay"] else None
        try:
            r = self.vt.teklif_yanitla(t["id"], oturum, a["onay"] and not a["red"], simdi)
        except Dolu:
            return f"Üzgünüm, {zaman} az önce doldu. Başka bir saat isterseniz günü yazın."
        except Sinir:
            return SINIR_DOLDU
        if not r:
            return "Tamam, bu saati sıradakine veriyorum. Sıranız duruyor; çıkmak için \"listeden çık\" yazabilirsiniz."
        if r["durum"] == "bekliyor":
            return f"İsteğinizi dükkâna ilettim: {zaman}. Onaylanınca buradan yazacağım."
        return f"Randevunuz kaydedildi: {zaman}. Değiştirmek veya iptal etmek için buraya yazabilirsiniz."

    def _beklet(self, oturum, d):
        """Konuşulan gün ve saat aralığı için müşteriyi sıraya yazar; eksik bilgi varsa sorar."""
        d["listeye"] = True
        secili = self._secili(d)
        if not secili:
            d.update(bekleyen="bilgi", dugme="hizmet")
            return "Hangi işlem için sıraya yazayım? (" + ", ".join(h["ad"] for h in self.vt.hizmetler()) + ")"
        if not d["ad"]:
            d["bekleyen"] = "ad"
            return "Listeye hangi isimle yazayım?"
        gun, en_erken, en_gec = d["liste"]
        try:
            self.vt.beklemeye_al(oturum, d["ad"], d["telefon"], secili, date.fromisoformat(gun), en_erken, en_gec, d["berber"])
        except Sinir:
            self._temizle(d)
            return "Zaten iki bekleme kaydınız var. Önce \"listeden çık\" yazabilirsiniz."
        self._temizle(d)
        g = date.fromisoformat(gun)
        saat = "gün içinde" if en_erken == "00:00" and en_gec == "23:59" else f"{en_erken}-{en_gec} arasında"
        return (f"Sizi sıraya yazdım: {g.day} {AY[g.month - 1]} {GUN[g.weekday()]}, {saat}. Yer açılırsa buradan haber "
                "veririm, o saati 10 dakika sizin için tutarım.")

    def _durum_ozeti(self, oturum, d, simdi):
        """Modele verilen bir iki satırlık durum; kişisel bilgi içermez."""
        gun = lambda g: f"{g.day} {AY[g.month - 1]}"  # noqa: E731
        p = []
        secilen = [h["ad"] for h in self._secili(d)]
        if d["tarih"]:
            secilen.append(gun(date.fromisoformat(d["tarih"])) + (" " + d["saat"] if d["saat"] else ""))
        if secilen:
            p.append("Seçilen: " + ", ".join(secilen))
        if d["bekleyen"] == "onay":
            p.append("Bot randevuyu onaylayıp onaylamadığını sordu")
        elif d["teklif"] and not d["saat"]:
            p.append("Bot şu saatleri önerdi: " + ", ".join(d["teklif"]))
        if not secilen:
            p += [f"Kayıtlı randevusu: {gun(oku(r['baslangic']))} {r['baslangic'][11:]} {r['hizmetler']}"
                  for r in self.vt.randevularim(oturum, simdi)[:2]]
        return ". ".join(p)

    def _goreli_uygula(self, a, d, r, simdi):
        """'bir saat ileri' sözünü konuşulan saate, değiştirilen randevuya veya şu ana göre çözer."""
        if d["tarih"] and (d["saat"] or d["yakin"]):
            temel = datetime.combine(date.fromisoformat(d["tarih"]), time.fromisoformat(d["saat"] or d["yakin"]))
        elif r:
            temel = oku(r["baslangic"])
        elif a["goreli"] > 0 and {d["tarih"], a["tarih"]} <= {None, simdi.date().isoformat()}:
            temel = simdi.replace(second=0, microsecond=0) + timedelta(minutes=-simdi.minute % 15)
        else:
            return
        an = temel + timedelta(minutes=a["goreli"])
        a["tarih"], a["saat"] = an.date().isoformat(), an.strftime("%H:%M")

    def _anla(self, mesaj, d, simdi, oturum):
        hizmetler, berberler = self.vt.hizmetler(), self.vt.berberler()
        a = anla(mesaj, hizmetler, simdi.date(), d["gelecek_hafta"], berberler)
        if self.model and not self._kural_yeter(mesaj, a, d):
            try:
                a = zenginlestir(a, mesaj, hizmetler, berberler, simdi.date(), d["gelecek_hafta"], self.model,
                                 self._durum_ozeti(oturum, d, simdi))
            except ModelHatasi:
                pass
        if d["bekleyen"] == "ad" and not a["berber_kesin"]:
            a["berber"] = None  # "Mehmet" burada büyük olasılıkla müşterinin kendi adı
        a["berber_farketmez"] = not a["berber"] and bool(
            re.search(r"\b(usta|berber|kim)\w*\b.*fark ?etmez|fark ?etmez.*\b(usta|berber|kim)", sade(mesaj)))
        return a

    @staticmethod
    def _ozetle_ayni(a, d):
        """'Evet, pazartesi 11:30 için onaylıyorum': yinelenen bilgi özetle aynıysa bu bir onaydır, değişiklik değil."""
        return (a["tarih"] in (None, d["tarih"]) and a["saat"] in (None, d["saat"]) and not a["aralik"] and not a["goreli"]
                and set(a["hizmetler"]) <= set(d["hizmetler"]) and a["berber"] in (None, d["berber"], (d["ozet"] or [None])[0]))

    @classmethod
    def _kural_yeter(cls, mesaj, a, d):
        """Bota verilen kısa yanıtlar ("evet", "4 olsun", isim, sıra numarası) için model beklenmez."""
        bilgi = a["hizmetler"] or a["tarih"] or a["saat"] or a["aralik"]
        if d["bekleyen"] in ("iptal_onay", "iptal_sec"):
            return True
        kisa = len(mesaj.split()) <= 3
        if d["bekleyen"] == "en_yakin" and kisa and (a["onay"] or a["red"]):
            return True
        if d["bekleyen"] == "ad":
            return not bilgi  # ad önce kurallarla aranır, bulunamazsa modele ayrıca sorulur
        if d["bekleyen"] == "onay" and (((a["onay"] or a["red"]) and not bilgi) or (a["onay"] and cls._ozetle_ayni(a, d))):
            return True
        return bool(d["bekleyen"]) and kisa and bool(a["saat"] or a["tarih"] or a["ilk"] or "baska" in a["niyetler"])

    def _numarali(self, liste, simdi):
        return "\n".join(f"{i}. {self._satir(r, simdi)}" for i, r in enumerate(liste, 1))

    def _listeden(self, oturum, mesaj, a, d, simdi):
        """Müşteriye gösterilen numaralı listeden seçim; belirsizse None."""
        kayit = {r["id"]: r for r in self.vt.randevularim(oturum, simdi)}
        m = re.fullmatch(r"(\d+)\D{0,4}", mesaj.strip())
        if m:
            sira = int(m[1])
            return kayit.get(d["secenek"][sira - 1]) if 1 <= sira <= len(d["secenek"]) else None
        uyan = [kayit[i] for i in d["secenek"] if i in kayit and a["tarih"]
                and kayit[i]["baslangic"].startswith(a["tarih"])]
        return uyan[0] if len(uyan) == 1 else None

    @staticmethod
    def _ad_yaz(ad, d):
        d["ad"] = " ".join(k[:1].replace("i", "İ").upper() + k[1:] for k in ad.split())[:40]
        d["ad_soruldu"] = 0

    def _ilerle(self, d, simdi, a):
        """Eldeki bilgiye göre sıradaki adımı seçer."""
        bugun, secili = simdi.date(), self._secili(d)
        d["hizmetler"] = [h["id"] for h in secili]
        sure = sum(h["sure"] for h in secili) or 30
        d["bekleyen"] = "bilgi"
        berber = d["berber"]
        kim = self._berber_adi(berber) if berber else ""
        islem_sor = "" if secili else "\nHangi işlemi yaptıracaksınız? (" + \
            ", ".join(h["ad"] for h in self.vt.hizmetler()) + ")"

        if not d["tarih"]:
            if d["gelecek_hafta"]:
                return "Gelecek hafta hangi gün uygun olur?"
            if "musaitlik" in a["niyetler"]:
                return self._en_yakin_gun(d, bugun, sure, simdi, "En yakın boş yerimiz") + islem_sor
            if not secili:
                d["dugme"] = "hizmet"
                return "Tabii, ayarlayalım. Hangi gün ve hangi işlem için? (" + \
                    ", ".join(h["ad"] for h in self.vt.hizmetler()) + ")"
            return f"{' + '.join(h['ad'] for h in secili)} için hangi gün uygunsunuz?"

        gun = date.fromisoformat(d["tarih"])
        ufuk = self.vt.kural("ufuk")
        if gun > bugun + timedelta(days=ufuk):
            d["tarih"] = None
            return f"En fazla {ufuk} gün sonrasına randevu verebiliyorum. Daha yakın bir gün söyler misiniz?"
        bos = self.vt.bos_saatler(gun, sure, simdi, d["degisen"], berber)
        if not bos:
            if self.vt.acik_mi(gun, berber):
                neden = f"{kim} için boş yer kalmadı" if kim else "boş yerimiz kalmadı"
            else:
                neden = f"{kim} çalışmıyor" if kim and self.vt.acik_mi(gun) else "kapalıyız"
            dolu_gun = self.vt.acik_mi(gun, berber) and not d["degisen"]
            liste = [gun.isoformat(), *self._liste_araligi(d)] if dolu_gun else None
            d["saat"] = None
            metin = self._en_yakin_gun(d, gun + timedelta(days=1), sure, simdi,
                                       f"{gun_adi(gun, bugun)} {neden}. En yakın boş yerimiz") + islem_sor
            d["liste"] = liste
            return metin + (f"{LISTE_SOR[:-1]} ({gun.day} {AY[gun.month - 1]} için)." if liste else "")

        if d["saat"]:
            an = datetime.combine(gun, time.fromisoformat(d["saat"]))
            atanan, neden = self.vt.uygun_berber(an, sure, simdi, d["degisen"], berber)
            if neden:
                aciklama = {"dolu": "dolu", "gecmis": "geçti", "mesai_disi": "çalışma saatlerimize uymuyor",
                            "mola": "mola saatimize denk geliyor"}.get(neden, "uygun değil")
                yakin = sorted(sorted(bos, key=lambda b: abs(b - an))[:4])
                d["liste"] = [gun.isoformat(), *self._liste_araligi(d)] if neden == "dolu" and not d["degisen"] else None
                d["yakin"], d["saat"], d["aralik"] = f"{an:%H:%M}", None, None
                self._teklif(d, yakin)
                if kim and neden == "dolu":
                    aciklama = f"{kim} için dolu"
                    diger = self.vt.uygun_berber(an, sure, simdi, d["degisen"])[0]
                    if diger:
                        aciklama += f". {self._berber_adi(diger)} o saatte boş"
                return f"{gun_adi(gun, bugun)} {an:%H:%M} {aciklama}. Size en yakın boş saatler: {sirala(yakin)}. Hangisi olsun?" \
                    + islem_sor + (LISTE_SOR if d["liste"] else "")
            if not secili:
                d["dugme"] = "hizmet"
                return f"{gun_adi(gun, bugun)} {an:%H:%M} boş." + islem_sor
            if not d["ad"]:
                d["bekleyen"] = "ad"
                return f"{gun_adi(gun, bugun)} {an:%H:%M}, {' + '.join(h['ad'] for h in secili)} için boş. Randevuyu hangi isimle yazayım? İsterseniz telefonunuzu da ekleyin."
            d.update(bekleyen="onay", dugme="onay")
            d["ozet"] = [atanan, sum(h["fiyat"] for h in secili), sure]
            return (f"{'Yeni randevunuz' if d['degisen'] else 'Randevunuz'}:\n• {gun_adi(gun, bugun)}, saat {an:%H:%M}\n"
                    f"• {' + '.join(h['ad'] for h in secili)}, {sum(h['fiyat'] for h in secili)} TL\n"
                    + (f"• Berber: {self._berber_adi(atanan)}\n" if self._cok_berber() else "")
                    + f"• {d['ad']}\nOnaylıyor musunuz?")

        uygun = bos
        if d["aralik"]:
            alt, ust = d["aralik"]
            uygun = [b for b in bos if alt <= b.strftime("%H:%M") < ust]
        if not uygun:
            d["liste"] = None if d["degisen"] else [gun.isoformat(), *self._liste_araligi(d)]
            d["aralik"] = None
            self._teklif(d, self._sec(bos))
            return f"{gun_adi(gun, bugun)} istediğiniz aralıkta boş yer yok. O gün şu saatler boş: {', '.join(d['teklif'])}. Hangisi olsun?" \
                + islem_sor + (LISTE_SOR if d["liste"] else "")
        if "baska" in a["niyetler"]:
            kalan = [b for b in uygun if b.strftime("%H:%M") not in d["gosterilen"]]
            if not kalan:
                d["gosterilen"] = []
                return f"{gun_adi(gun, bugun)} için başka boş saat kalmadı. Başka bir güne bakayım mı?"
            uygun = kalan
        if d["yakin"]:
            hedef = datetime.combine(gun, time.fromisoformat(d["yakin"]))
            secim = sorted(sorted(uygun, key=lambda b: abs(b - hedef))[:4])
        else:
            secim = self._sec(uygun)
        self._teklif(d, secim)
        giris = "boş saatlerden bazıları" if len(secim) < len(uygun) else "boş saatler"
        uzun = f"için {giris}: {', '.join(d['teklif'])}. Hangisi size uyar?"
        d["kisa"] = [uzun, "için boş saatler aşağıda. Dokunabilir veya yazabilirsiniz."]
        return f"{gun_adi(gun, bugun)} " + (uzun.replace("Hangisi size uyar?", islem_sor.strip()) if islem_sor else uzun)

    @staticmethod
    def _liste_araligi(d):
        """İstenen saatin yarım saat çevresi, istenen aralık veya bütün gün (başlangıç saatleri)."""
        if d["saat"]:
            an = datetime.combine(date.min + timedelta(days=1), time.fromisoformat(d["saat"]))
            return [(an - timedelta(minutes=30)).strftime("%H:%M"), (an + timedelta(minutes=30)).strftime("%H:%M")]
        if d["aralik"]:
            return [d["aralik"][0], min(d["aralik"][1], "23:59")]
        return ["00:00", "23:59"]

    @staticmethod
    def _sec(saatler, adet=5):
        """Günün geneline yayılmış en fazla beş saat."""
        if len(saatler) <= adet:
            return saatler
        return [saatler[round(i * (len(saatler) - 1) / (adet - 1))] for i in range(adet)]

    @staticmethod
    def _teklif(d, saatler):
        d["teklif"], d["dugme"] = [s.strftime("%H:%M") for s in saatler], "saat"
        d["gosterilen"] = sorted(set(d["gosterilen"] + d["teklif"]))

    def _en_yakin_gun(self, d, gun, sure, simdi, giris):
        gun, bos = self.vt.ilk_bos_gun(max(gun, simdi.date()), sure, simdi, d["degisen"], d["berber"])
        if gun:
            d["tarih"], d["gosterilen"], d["aralik"] = gun.isoformat(), [], None
            self._teklif(d, self._sec(bos))
            return f"{giris}: {gun_adi(gun, simdi.date())}, saat {', '.join(d['teklif'])}. Uygun olan var mı?"
        d["tarih"] = None
        return "Önümüzdeki günlerde boş yerimiz görünmüyor. Dükkânı arayabilirsiniz."

    def _en_yakin_saatler(self, a, d, simdi):
        """Önümüzdeki ilk boş günün en erken saatlerini önerir."""
        d["hizmetler"] = a["hizmetler"]
        sure = sum(h["sure"] for h in self._secili(d)) or 30
        gun, bos = self.vt.ilk_bos_gun(simdi.date(), sure, simdi)
        if gun:
            d.update(tarih=gun.isoformat(), bekleyen="bilgi", gosterilen=[])
            self._teklif(d, bos[:4])
            return (f"Tabii. En yakın boş saatler: {gun_adi(gun, simdi.date())}, {', '.join(d['teklif'])}. " + (
                "Hangisi olsun?" if d["hizmetler"] else "Hangisi olsun ve hangi işlemi yaptıracaksınız? ("
                + ", ".join(h["ad"] for h in self.vt.hizmetler()) + ")"))
        return "Önümüzdeki günlerde boş yerimiz görünmüyor. " + self._iletisim()

    def _kaydet(self, oturum, d, simdi):
        an = datetime.combine(date.fromisoformat(d["tarih"]), time.fromisoformat(d["saat"]))
        secili, bos_analiz = self._secili(d), {"niyetler": []}
        if not d["ozet"]:  # eski sürümden kalmış yarım konuşma
            return self._ilerle(d, simdi, bos_analiz)
        atanan, fiyat, sure = d["ozet"]
        if [sum(h["fiyat"] for h in secili), sum(h["sure"] for h in secili)] != [fiyat, sure]:
            return "Hizmet bilgileri az önce değişti, yeniden kontrol eder misiniz?\n" + self._ilerle(d, simdi, bos_analiz)
        try:
            # Müşteri özetteki berberi onayladı; yerine sessizce başkası yazılmaz
            r = self.vt.randevu_olustur(oturum, d["ad"], d["telefon"], secili, an, simdi, d["degisen"], atanan)
        except Dolu:
            return "Bu saat az önce doldu. " + self._ilerle(d, simdi, bos_analiz)
        except Sinir:
            self._temizle(d)
            return SINIR_DOLDU
        except Gec:
            self._temizle(d)
            return self._gec_kaldi()
        degisti = d["degisen"] is not None
        self._temizle(d)
        zaman = f"{gun_adi(an.date(), simdi.date())} {an:%H:%M}"
        if r["durum"] == "bekliyor":
            return (f"İsteğinizi dükkâna ilettim: {zaman}. Bu saati sizin için ayırdım, onaylanınca buradan yazacağım."
                    + (" O zamana kadar önceki randevunuz geçerli." if degisti else ""))
        return f"Randevunuz kaydedildi: {zaman}. Değiştirmek veya iptal etmek için buraya yazabilirsiniz."

    # --- iptal ---
    def _iptal_baslat(self, oturum, a, d, simdi, taslak):
        liste = self.vt.randevularim(oturum, simdi)
        if taslak:
            self._temizle(d)
            return "Tamam, bu randevuyu oluşturmadım." + (" Kayıtlı randevunuz ise duruyor." if liste else "")
        if a["tarih"]:
            liste = [r for r in liste if r["baslangic"].startswith(a["tarih"])] or liste
        if not liste:
            return "İptal edilecek bir randevunuz görünmüyor."
        if len(liste) > 1:
            d.update(bekleyen="iptal_sec", secenek=[r["id"] for r in liste], dugme="randevum")
            return "Hangisini iptal edelim? Numarasını yazın:\n" + self._numarali(liste, simdi)
        return self._iptal_sor(liste[0], d, simdi)

    def _iptal_sor(self, r, d, simdi):
        if self.vt.gec_mi(r, simdi):
            self._temizle(d)
            return self._gec_kaldi()
        d.update(bekleyen="iptal_onay", iptal=r["id"], dugme="iptal")
        return f"{self._satir(r, simdi)} randevunuzu iptal edeyim mi?"

    def _iptal_sec(self, oturum, mesaj, a, d, simdi):
        r = self._listeden(oturum, mesaj, a, d, simdi)
        if not r:
            self._temizle(d)
            return "Hangisi olduğunu anlayamadım, hiçbirini iptal etmedim. Yeniden denemek için \"iptal\" yazabilirsiniz."
        return self._iptal_sor(r, d, simdi)

    def _iptal_onayi(self, oturum, mesaj, a, d, simdi):
        # "iptal etme" ve "vazgeçtim" randevuyu silmemeli; yalnızca açık onay sayılır
        acik = karar(mesaj, "iptal")
        if acik is None and not (a["red"] or a["tarih"] or a["saat"] or a["aralik"] or a["hizmetler"]):
            d["dugme"] = "iptal"
            return "Tam anlayamadım. Randevunuzu iptal etmemi istiyorsanız \"evet\", dursun istiyorsanız \"hayır\" yazın."
        return self._iptal_bitir(oturum, d, acik and not a["red"], simdi)

    def _iptal_bitir(self, oturum, d, evet, simdi):
        id = d["iptal"]
        self._temizle(d)
        if not evet:
            return "Tamam, randevunuz duruyor."
        try:
            tamam = self.vt.musteri_iptal(id, oturum, simdi)
        except Gec:
            return self._gec_kaldi()
        return "Randevunuz iptal edildi. Yeni bir gün isterseniz yazmanız yeterli." if tamam \
            else "Bu randevu zaten iptal edilmiş."
