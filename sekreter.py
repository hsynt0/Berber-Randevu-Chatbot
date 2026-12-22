"""Berberin mesajla verdiği komutlar: randevu yazma, saat kapatma ve açma, iptal, günün listesi.

Yalnızca eşleştirilmiş esnaf hesabından çağrılır. Takvimi değiştiren her iş önce özetlenir, "evet" ile yapılır.
"""
import json
import re
from datetime import date, datetime, time, timedelta

from anlama import AY_SOZ, GUNLER, anla, ay_no, dakika, karar, net_aralik, sade, yalin_ad
from sohbet import gun_adi
from veritabani import ADIM, AY, GUN, Dolu, oku

YARDIM = ("Şunları yazabilirsiniz:\n"
          "• Ahmet'e yarın saat üçe saç kesimi yaz\n"
          "• Cuma 14-16 arasını kapat\n"
          "• Cuma 14-16 arasını aç\n"
          "• Yarın kimler var\n"
          "• Ahmet'i cuma beşe al\n"
          "• Ahmet'in cuma randevusunu iptal et\n"
          "• 20 dakika gecikiyorum (bugünkü müşterilere haber veririm)\n"
          "• 25-28 aralık izinliyim\n"
          "• Bu haftanın özeti\n"
          "Yanlış yazarsam \"geri al\" deyin.")
_KAPAT = r"\bkapat\w*|\bkapali\w*|\bdolu (yap|isaretle)\w*|\bmusait degil\w*|\byok(um|uz)\b|\bcalismiyor(um|uz)\b"
_AC = r"\bac(ar|alim|iver|abilir)?\b|\bbosalt\w*|\bmusait yap\w*"
_LISTE = r"\bkim(ler)?\b|\brandevular\w*|\bprogram\w*|\bliste\w*|^(bugun|yarin)$|\bkac (kisi|randevu)"
_YAZ = r"\b(yaz|ekle|koy|ayarla|al|kaydet|olustur)(iver|ar|sana|ir)?\w{0,3}\b"
_TASI = r"\bertele\w*|\btasi\w*|\bkaydir\w*|\b(ileri|geri|one|sonraya|oncesine) (al|at|cek)\w*|\b(cekelim|ceker|cekiver)\b"
_IPTAL = r"\biptal(?! ol)|\bsil\b"
_HAYIR = r"\b(hayir|vazgec\w*|yok|olmaz|bosver|hicbiri)\b"
# Berberin kendi gecikmesi. "Ahmet gecikecekmiş" müşterinin gecikmesidir, buraya girmez.
_GECIKTIM = re.compile(r"\bgecik(tim|tik|iyorum|iyoruz|ecegim|ecegiz|icem|ecem|icez|cem)\b|\bgec kal(dim|dik|iyorum|iyoruz|acagim|acagiz|icam|cam|icaz)\b|"
                       r"\bprogram\w* (\w+ )?(sarkti|sarkiyor|gecikti|gecikiyor|kaydi|kayiyor)\b|\bgeride(yim|yiz| kal(dim|dik|iyorum))\b|\brotar\w*")
_YETISTIM = re.compile(r"\b(yetistim|toparladim|yetistik|toparladik)\b|\bgecikme\w* (bitti|kapandi|kalmadi|yok)\b")
_IZIN = re.compile(r"\b(izin\w*|izne|tatil\w*)\b")
_YOKUM = re.compile(r"\b(yokum|yokuz|kapaliy(im|iz)|kapali|kapat\w*|calismiyor\w*|calismayacag\w*)\b")
_HAFTA_OZETI = re.compile(r"\bhafta\w* (ozet\w*|rapor\w*|toplam\w*|ciro\w*|kazanc\w*|nasil\b)")
_SIRA = {"ilk": 1, "birinci": 1, "ikinci": 2, "ucuncu": 3, "dorduncu": 4, "besinci": 5}
_TEK_IS = {"ekle": ("ad", "tarih", "saat", "hizmetler", "berber"), "iptal": ("id",), "tasi": ("id", "bas"), "saat": ("ac", "gun", "isler")}
_DEGIL_AD = {"bugun", "yarin", "saat", "haftaya", "randevu", "lutfen", "bana", "musteri", "bir", "ogleden", "sabah", "aksam",
             "usta", "ustaya", "abi", "abiye", "hanim", "bey", "beye", "dukkan"}


class Sekreter:
    def __init__(self, vt):
        self.vt = vt

    def yanitla(self, hesap, mesaj, simdi):
        """(metin, düğmeler)"""
        return self.cevapla(hesap, mesaj, simdi), []

    def geri_al(self, hesap, idler, simdi):
        """"Geri al" düğmesi: (kalktı mı, metin)"""
        adlar = self.vt.esnaf_geri_al(idler, simdi)
        return bool(adlar), (f"Geri aldım. {', '.join(adlar)} için yazdığım randevu takvimden kalktı." if adlar
                             else "Bu randevu sonradan değişmiş, kalkmış veya saati geçmiş. Takvime dokunmadım.")

    def cevapla(self, hesap, mesaj, simdi):
        oturum = f"esnaf-{hesap}"
        kayit = self.vt.durum_oku(oturum)
        d = json.loads(kayit) if kayit else {}
        if d.get("zaman") and datetime.fromisoformat(d["zaman"]) < simdi - timedelta(minutes=10):
            d = {}  # eski bir özete sonradan verilen "evet" bir şey yapmasın
        metin, yeni = self._isle(mesaj, d, simdi)
        self.vt.durum_yaz(oturum, json.dumps({**yeni, "zaman": simdi.isoformat()} if yeni else {}, ensure_ascii=False))
        return metin

    def ustlenir(self, hesap, mesaj, simdi):
        """Gecikme, izin ve hafta özeti model açıkken de kurallarla yürür. Başka bir söze geçildiyse bekleyen soru düşer."""
        oturum, s = f"esnaf-{hesap}", sade(mesaj)
        d = json.loads(self.vt.durum_oku(oturum) or "{}")
        if d.get("is") in ("gecikme", "izin"):
            if datetime.fromisoformat(d["zaman"]) >= simdi - timedelta(minutes=10) and self._soruya_yanit(mesaj, s, d):
                return True
            self.vt.durum_yaz(oturum, "{}")
        a = anla(mesaj, [], simdi.date(), berberler=self.vt.berberler(), esnaf=True)
        return bool(self._geciken(s, a) or _YETISTIM.search(s) or _HAFTA_OZETI.search(s) or self._izin_gunleri(mesaj, s, a, simdi))

    @staticmethod
    def _geciken(s, a):
        """"Gecikiyorum" veya dükkândaki bir berberin adıyla "Ali gecikiyor"."""
        if re.search(f"{_YAZ}|{_TASI}|{_IPTAL}|{_KAPAT}", s) and (a["tarih"] or a["saat"] or a["aralik"]):
            return False  # "kusura bakma geç kaldım, Ahmet'e yarın 3'e yaz": asıl iş randevu
        return bool(_GECIKTIM.search(s) or a["berber"] and re.search(r"\bgecik(iyor|ecek|ti)\b|\bgec (kaliyor|kalacak|kaldi)\b", s))

    def _soruya_yanit(self, mesaj, s, d):
        """Bekleyen gecikme veya izin sorusunun yanıtı mı? Gün, hizmet veya müşteri adı geçen söz yeni bir istektir."""
        a = anla(mesaj, self.vt.hizmetler(), date(2026, 1, 1), berberler=self.vt.berberler(), esnaf=True)
        if a["tarih"] or a["gelecek_hafta"] or a["hizmetler"] or re.search(r"\w['’]\w", mesaj) or (self._kisi(mesaj, None)[0] and not a["berber"]):
            return False
        k = self._gonder_karari(s)
        if d["adim"] == "onay":
            return len(s.split()) <= 4 and k is not None and not (a["saat"] or a["aralik"])
        if k is False:
            return True
        if re.search(f"{_YAZ}|{_TASI}|{_IPTAL}|{_KAPAT}|{_AC}", s):
            return False
        return dakika(mesaj) is not None if d["adim"] == "dk" else bool(self._hangi_berber(mesaj, s) or re.search(r"\b(hep\w*|dukkan\w*)\b", s))

    def _hangi_berber(self, mesaj, s):
        """"Hangi berber?" sorusunun yanıtı. Adı yalnızca "Usta" olan berber de seçilebilir."""
        berberler = self.vt.berberler()
        return next((b["id"] for b in berberler if sade(b["ad"]) == s), None) or anla(mesaj, [], date(2026, 1, 1), berberler=berberler)["berber"]

    @staticmethod
    def _gonder_karari(s):
        return False if re.search(r"\b(gonder|bildir|isle|haber ver)m[ea]\w*|\biletme\w*", s) else karar(s, "gonder")

    def _isle(self, mesaj, d, simdi):
        s = sade(mesaj)
        berberler = self.vt.berberler()
        a = anla(mesaj, self.vt.hizmetler(), simdi.date(), berberler=berberler, esnaf=True)
        if d.get("is") in ("gecikme", "izin"):
            if self._soruya_yanit(mesaj, s, d):
                return self._bekleyeni_yurut(mesaj, s, a, d, simdi)
            d = {}
        if d.get("adim") == "sec":
            m = re.fullmatch(r"(\d+)\D{0,4}(?: (?:numara\w*|olan\w*|iptal|et|sil|yaz|lutfen))*", s)
            sira = int(m[1]) if m else next((n for k, n in _SIRA.items() if re.match(rf"{k}(si|sini|yi|i|ki|kini)?\b", s)), 0)
            if 1 <= sira <= len(d["secenek"]):
                return self._secildi(d, d["secenek"][sira - 1], simdi)
            if re.search(_HAYIR, s):
                return "Tamam, bir şey yapmadım.", {}
        if d.get("adim") == "onay":
            k = karar(mesaj, {"saat": "ac" if d.get("ac") else "kapat"}.get(d["is"], d["is"]))
            # Gün, saat veya ad geçiyorsa bu yeni bir istek ya da düzeltme olabilir
            if not (a["tarih"] or a["saat"] or a["aralik"] or a["hizmetler"] or self._ad_geciyor(mesaj)):
                if k is False:
                    return ("Tamam, randevu duruyor." if d["is"] == "iptal" else "Tamam, vazgeçtim. Bir şey değişmedi."), {}
                if k:
                    return self._uygula(d, simdi), {}
                if not re.search(f"{_KAPAT}|{_LISTE}", s):
                    return "Tam anlayamadım. Onaylıyorsanız \"evet\", vazgeçtiyseniz \"hayır\" yazın.", d
            elif k and re.search(r"\b(evet|onayl\w+|aynen)\b", s):  # "evet, yarın 3'ü iptal et"
                metin, yeni = self._komut(mesaj, s, a, d, berberler, simdi)
                ayni = yeni.get("adim") == "onay" and yeni.get("is") == d["is"] and all(
                    yeni.get(x) == d.get(x) for x in _TEK_IS[d["is"]])
                return (self._uygula(d, simdi), {}) if ayni else (metin, yeni)
        if d.get("adim") == "hedef":  # "Hangi gün ve saate alayım?"
            if a["tarih"] or a["saat"] or a["goreli"]:
                return self._tasi_sor(d["id"], a, simdi, d.get("tarih"))
            return self._ara_soz(mesaj, s, a, d, berberler, simdi)
        if d.get("is") == "ekle" and d.get("soru") and d.get("adim") is None:
            yanit = a["tarih"] or a["saat"] or a["aralik"] or a["hizmetler"] or a["telefon"] or a["berber"]
            if re.search(f"{_IPTAL}|{_KAPAT}|{_TASI}|{_LISTE}", s) or not (yanit or d["soru"] == "ad"):
                return self._ara_soz(mesaj, s, a, d, berberler, simdi)
        return self._komut(mesaj, s, a, d, berberler, simdi)

    def _ara_soz(self, mesaj, s, a, d, berberler, simdi):
        """Bot eksik bilgi sormuşken gelen başka söz: vazgeçme, yeni komut veya sohbet."""
        if karar(mesaj, "tasi" if d["is"] == "tasi" else "ekle") is False and not (a["tarih"] or self._ad_geciyor(mesaj)):
            return "Tamam, vazgeçtim. Bir şey değişmedi.", {}
        metin, yeni = self._komut(mesaj, s, a, {}, berberler, simdi)
        if yeni:
            return metin, yeni
        return (d["soru_metni"] if metin == YARDIM else f"{metin}\n\n{d['soru_metni']}"), d

    def _ad_geciyor(self, mesaj):
        return bool(re.search(r"\w['’]\w", mesaj) or self._kisi(mesaj, None)[0])

    def _komut(self, mesaj, s, a, d, berberler, simdi):
        if _YETISTIM.search(s) or self._geciken(s, a):
            return self._gecikme({"is": "gecikme", "dk": 0 if _YETISTIM.search(s) else dakika(mesaj), "berber": a["berber"]}, simdi)
        if gunler := self._izin_gunleri(mesaj, s, a, simdi):
            hepsi = bool(re.search(r"\b(dukkan\w*|hep\w*|izinliyiz|tatiliz|tatildeyiz|yokuz|kapaliyiz|calismiyoruz|calismayacagiz)\b", s))
            return self._izin({"is": "izin", "ilk": gunler[0].isoformat(), "son": gunler[1].isoformat(), "berber": a["berber"], "hepsi": hepsi}, simdi)
        if _HAFTA_OZETI.search(s):
            return self.hafta_ozeti(simdi, -1 if re.search(r"\b(gecen|onceki|gectigimiz)\b", s) else
                                    1 if re.search(r"\bhaftaya\b|\b(gelecek|onumuzdeki) hafta", s) else 0), {}
        if re.search(_IPTAL, s):
            return self._iptal(mesaj, a, simdi)
        if re.search(_TASI, s) and not a["hizmetler"]:
            return self._tasi(mesaj, a, simdi)
        if re.search(_KAPAT, s) or (re.search(_AC, s) and not a["hizmetler"]):
            return self._saat(a, s, berberler, not re.search(_KAPAT, s), simdi)
        if re.search(r"\b(al|alalim|alir mis\w+)\b", s) and not a["hizmetler"] and d.get("is") != "ekle" \
                and len(self._randevulari(*self._kisi(mesaj, a), simdi)) == 1:
            return self._tasi(mesaj, a, simdi)  # randevusu olan birini "cumaya al" demek onu taşımaktır
        if re.search(_YAZ, s) or d.get("is") == "ekle":
            return self._ekle(mesaj, a, d if d.get("is") == "ekle" else {}, berberler, simdi)
        if re.search(_LISTE, s):
            return self._listele(a, simdi), {}
        return YARDIM, {}

    # --- gecikme ve izin ---
    def _bekleyeni_yurut(self, mesaj, s, a, d, simdi):
        """Gecikme veya izin sorulmuşken gelen yanıt."""
        if d["adim"] == "dk" and dakika(mesaj) is not None:
            return self._gecikme({**d, "dk": dakika(mesaj)}, simdi)
        berber = self._hangi_berber(mesaj, s)
        if d["adim"] == "berber" and (berber or re.search(r"\b(hep\w*|dukkan\w*)\b", s)):
            return getattr(self, "_" + d["is"])({**d, "berber": berber, "hepsi": not berber}, simdi)
        if not self._gonder_karari(s):
            return "Tamam, vazgeçtim. Bir şey değişmedi.", {}
        if d["is"] == "gecikme":
            return self.gecikme_uygula(d["berber"], d["dk"], simdi), {}
        self.vt.izin_ekle(None if d["hepsi"] else d["berber"], date.fromisoformat(d["ilk"]), date.fromisoformat(d["son"]), "", simdi)
        return "İzni yazdım, bot o günlere randevu vermeyecek. Kaldırmak için berber ekranında Ayarlar > İzin günleri bölümünü kullanın.", {}

    def _gecikme(self, d, simdi):
        berberler = self.vt.berberler()
        if d.get("hepsi"):  # her berberin programı ayrı kayar; ikisi birden tek haberle anlatılamaz
            return "Her berberin gecikmesini ayrı yazın, örneğin: \"" + berberler[0]["ad"] + " 20 dakika gecikiyor\".", {}
        if not d["berber"]:
            if len(berberler) > 1:
                return "Hangi berber? " + ", ".join(b["ad"] for b in berberler), {**d, "adim": "berber"}
            d["berber"] = berberler[0]["id"]
        if d["dk"] is None:
            return "Yaklaşık kaç dakika?", {**d, "adim": "dk"}
        if d["dk"] > 240:
            return "En fazla 240 dakikalık gecikmeyi yansıtabiliyorum. Daha uzunsa saatleri kapatmak daha doğru olur.", {}
        metin, var = self.gecikme_metni(d["berber"], d["dk"], simdi)
        return metin, {**d, "adim": "onay"} if var else {}

    def gecikme_metni(self, berber, dk, simdi):
        """(berbere gösterilen özet, yapılacak bir şey var mı)"""
        plan = self.vt.gecikme_plani(berber, dk, simdi)
        if not plan:
            return ("Bugün gecikme bildirilmiş bir randevu yok." if not dk else
                    f"{dk} dakikalık gecikme bugün başka bir randevuya yansımıyor, arada yeterince boşluk var."), False
        satir = "\n".join(f"• {r['saat']} {r['ad']}: " + (f"yaklaşık {r['yeni_saat']}" if r["kayma"] else "saatinde")
                          + (" (bota yazmamış)" if r["botsuz"] else "") for r in plan)
        haber = sum(r["haber"] for r in plan)
        return (f"{dk} dakikalık gecikme bugün şu randevulara yansıyor:\n" if dk else "Şu randevular yeniden saatinde:\n") + satir + "\n\n" + (
            f"{haber} müşteriye haber göndereyim mi?" if haber else "Bottan haber gidecek kimse yok. Takvime işleyeyim mi?"), True

    def gecikme_uygula(self, berber, dk, simdi):
        plan = self.vt.gecikme_plani(berber, dk, simdi, True)
        haber, botsuz = [r["ad"] for r in plan if r["haber"]], [r for r in plan if r["botsuz"]]
        return (f"Haber gidiyor: {', '.join(haber)}." if haber else "Takvime işledim.") + (
            "\nBota yazmadığı için sizin haber vermeniz gerekenler: " + ", ".join(
                r["ad"] + (f" ({r['telefon']})" if r["telefon"] else "") for r in botsuz) + "." if botsuz else "")

    def _izin_gunleri(self, mesaj, s, a, simdi):
        """"25-28 aralık izinliyim", "haftaya yokum": (ilk, son); izin sözü değilse veya günleri kesin anlaşılmıyorsa None."""
        izin = _IZIN.search(s)
        if not (izin or _YOKUM.search(s)) or "?" in mesaj or re.search(
                rf"\bm[iu](yim|yiz|sin|siniz|sun|sunuz|ydi|ydu)?\b|\bkaldir\w*|\b(izinli|yok)(ymis|mus|mis)|{_AC}|{_TASI}|{_IPTAL}|\bal(alim|iver|ir|sana)?\b", s):
            return None
        if self._kisi(mesaj, None)[0] and not a["berber"]:
            return None  # "Ahmet yarın izinli" müşteriyi anlatır
        bugun, saatli = simdi.date(), a["saat"] or a["aralik"]

        def gun(g, ad):
            try:
                t = date(simdi.year, ay_no(ad), int(g))
                return t if t >= bugun else t.replace(year=t.year + 1)
            except ValueError:
                return None

        def bul(soz):
            t = anla(re.sub(r"(d|t)[ae]n$", "", soz), [], bugun)["tarih"]
            return t and date.fromisoformat(t)
        ilk = son = None
        if m := re.search(rf"\b(\d{{1,2}}) {AY_SOZ}\w* (?:\w+ ){{0,2}}?(\d{{1,2}}) {AY_SOZ}", s):
            ilk, son = gun(m[1], m[2]), gun(m[3], m[4])
        elif m := re.search(rf"\b(\d{{1,2}})(?:den|dan|ten|tan)? (?:ile |ve )?(\d{{1,2}}) {AY_SOZ}", s):
            if izin or not re.search(r"\b(" + "|".join(GUNLER) + r")\b", s):  # "cuma 16-18 aralık kapat" büyük olasılıkla saattir
                ilk, son = gun(m[1], m[3]), gun(m[2], m[3])
        elif m := re.search(rf"\b(\d{{1,2}}) {AY_SOZ}\w* (\d{{1,2}})[a-z]* (?:kadar|dek)\b", s):  # "25 aralıktan 28'ine kadar"
            ilk, son = gun(m[1], m[2]), gun(m[3], m[2])
        elif re.search(r"\b(kadar|dek)\b", s):  # "yarından cumaya kadar", "cumaya kadar"
            m = re.search(r"^(?:(.*?\w[dt][ae]n) )?(.+?) (?:kadar|dek)\b", s)
            if izin and m and not saatli:
                ilk, son = bul(m[1]) if m[1] else bugun, bul(m[2])
                if ilk and son and son < ilk and (ilk - son).days <= 7:
                    son += timedelta(days=7)
        elif a["gelecek_hafta"] and not a["tarih"] and not saatli:
            ilk = bugun + timedelta(days=7 - simdi.weekday())
            son = ilk + timedelta(days=6)
        elif izin and a["tarih"] and not saatli:
            ilk = son = date.fromisoformat(a["tarih"])
        return (ilk, son) if ilk and son and ilk <= son and (son - ilk).days <= 366 else None

    def _izin(self, d, simdi):
        berberler = self.vt.berberler()
        if not d["berber"] and not d["hepsi"]:
            if len(berberler) > 1:
                return "Kim izinli? " + ", ".join(b["ad"] for b in berberler) + " veya hepsi", {**d, "adim": "berber"}
            d["hepsi"] = True
        ilk, son = date.fromisoformat(d["ilk"]), date.fromisoformat(d["son"])
        kisa = lambda g: f"{g.day} {AY[g.month - 1]} {GUN[g.weekday()]}"  # noqa: E731
        bas, bit = datetime.combine(ilk, time()), datetime.combine(son + timedelta(days=1), time())
        var = [r for b in berberler if d["hepsi"] or b["id"] == d["berber"] for r in self.vt.araliktaki_randevular(b["id"], max(bas, simdi), bit)]
        kim = "" if len(berberler) == 1 else ("Bütün dükkân, " if d["hepsi"] else self._berber_adi(d["berber"]) + ", ")
        metin = f"{kim}{kisa(ilk)}" + (f" - {kisa(son)} arası" if son != ilk else "") + " izin yazılacak."
        if var:
            metin += "\nO günlerde randevu var, onlara dokunmam:\n" + "\n".join(f"• {self._satir(r, simdi)}" for r in var[:10]) + (
                f"\n• ve {len(var) - 10} randevu daha" if len(var) > 10 else "")
        return metin + "\nOnaylıyor musunuz?", {**d, "adim": "onay"}

    def hafta_ozeti(self, simdi, kayma=0):
        """kayma: -1 geçen hafta, 1 gelecek hafta"""
        ilk, ad = simdi.date() - timedelta(days=simdi.weekday() - 7 * kayma), {-1: "Geçen hafta", 0: "Bu hafta", 1: "Gelecek hafta"}[kayma]
        r = self.vt.rapor(ilk, ilk + timedelta(days=6))
        if not r["sayi"]:
            return f"{ad} {'randevu yokmuş' if kayma < 0 else 'henüz randevu yok'}."
        en = max(r["gunluk"], key=lambda g: g["sayi"])
        return (f"{ad} (pazartesiden pazara): {r['sayi']} randevu, {r['ciro']} TL."
                + (f"\nDoluluk: %{r['doluluk']}" if r["doluluk"] is not None else "")
                + f"\nEn yoğun gün: {GUN[date.fromisoformat(en['tarih']).weekday()]}, {en['sayi']} randevu"
                + f"\nEn çok istenen: {r['hizmetler'][0]['ad']}, {r['hizmetler'][0]['sayi']} kez"
                + (f"\nGelmeyen: {r['gelmeyen']} kişi, {r['gelmeyen_tutar']} TL" if r["gelmeyen"] else ""))

    # --- müşteri adı ---
    def _kisi(self, mesaj, a):
        """(kayıtlı eşleşmeler, mesajda geçen ad)"""
        s = sade(mesaj)
        ek = r"(?:y?[ea]|n?[iu]n|y?[iu]|[dl]e|la|den|dan)?"
        bulunan = []
        for m in self.vt.musteriler():
            parca = sade(m["ad"]).split()
            if parca and parca[0] not in _DEGIL_AD and re.search(rf"\b{re.escape(parca[0])}{ek}\b", s):
                tam = len(parca) > 1 and re.search(rf"\b{re.escape(' '.join(parca))}{ek}\b", s)
                bulunan.append((bool(tam), m))
        tam = [m for t, m in bulunan if t]
        if tam or bulunan:
            return tam or [m for _, m in bulunan], None
        # Kayıtlı değilse: "Ahmet'e", "Ahmet Yılmaz'ın" veya büyük harfle başlayan ilk söz
        m = re.search(r"((?:[^\W\d_]+ )?[^\W\d_]+)['’]\w+", mesaj)
        adaylar = [m[1]] if m else re.findall(r"\b[A-ZÇĞİÖŞÜ][a-zçğıöşü]+\b", mesaj)
        hizmet = {p for h in self.vt.hizmetler() for p in sade(h["ad"]).split()}
        for ad in adaylar:
            kelimeler = [k for k in ad.split() if not self._zaman_mi(k) and sade(k) not in _DEGIL_AD | hizmet]
            if kelimeler:
                ad = " ".join(kelimeler)
                return [], ad if m else yalin_ad(ad)
        return [], None

    @staticmethod
    def _zaman_mi(kelime):
        b = anla(kelime, [], date(2026, 1, 1))
        return bool(b["tarih"] or b["saat"] or b["aralik"])

    # --- randevu ekleme ---
    def _ekle(self, mesaj, a, d, berberler, simdi, model_adi=""):
        d = {"is": "ekle", **d}
        kisiler, ad = self._kisi(mesaj, a)
        ad = (model_adi[:1].replace("i", "İ").upper() + model_adi[1:]) or ad
        if a["berber"] and (a["berber_kesin"] or kisiler or (ad and sade(ad) != sade(self._berber_adi(a["berber"])))):
            d["berber"] = a["berber"]
        for alan, deger in (("tarih", a["tarih"]), ("saat", a["saat"]), ("hizmetler", a["hizmetler"])):
            if deger:
                d[alan] = deger
        if a["aralik"] and not a["saat"]:
            d["saat"], d["sure"] = net_aralik(a["aralik"], mesaj) or (None, 0)
            d["aralik"] = None if d["saat"] else a["aralik"]
        if not d.get("ad"):
            if len(kisiler) > 1:
                d.update(adim="sec", ne="kisi", secenek=[m["id"] for m in kisiler[:9]])
                return "Birden fazla müşteri eşleşti. Numarasını yazın:\n" + "\n".join(
                    f"{i}. {m['ad']}" + (f" ({m['telefon']})" if m["telefon"] else "")
                    for i, m in enumerate(kisiler[:9], 1)), d
            if kisiler:
                d.update(ad=kisiler[0]["ad"], musteri=kisiler[0]["id"])
            elif ad:
                d.update(ad=ad, musteri=None)
            elif d.get("soru") == "ad" and 2 <= len(mesaj.strip()) <= 40:
                d.update(ad=mesaj.strip(), musteri=None)
        if a["telefon"]:
            d["telefon"] = a["telefon"]
        return self._ekle_sor(d, simdi)

    def _ekle_sor(self, d, simdi):
        d["adim"] = None
        secilen = [h for h in self.vt.hizmetler() if h["id"] in d.get("hizmetler", [])]
        sure = max(sum(h["sure"] for h in secilen), d.get("sure") or 0) or ADIM
        if d.get("tarih") and d.get("aralik") and not d.get("saat"):  # "öğleden sonra": o aralıktaki ilk boş saat
            alt, ust = d.pop("aralik")
            d["saat"] = next((f"{b:%H:%M}" for b in self.vt.bos_saatler(date.fromisoformat(d["tarih"]), sure, simdi, None, d.get("berber"))
                              if alt <= f"{b:%H:%M}" < ust), None)
        for alan, soru in (("ad", "Kimin adına yazayım?"), ("tarih", "Hangi gün?"), ("saat", "Saat kaçta?")):
            if not d.get(alan):
                d.update(soru=alan, soru_metni=soru)
                return soru, d
        an = datetime.combine(date.fromisoformat(d["tarih"]), time.fromisoformat(d["saat"]))
        berber, neden = self.vt.uygun_berber(an, sure, simdi, None, d.get("berber"))
        if neden == "dolu":
            bos = self.vt.bos_saatler(an.date(), sure, simdi, None, d.get("berber"))
            yakin = sorted(sorted(bos, key=lambda b: abs(b - an))[:4])
            d.update(saat=None, soru="saat")
            return (f"{gun_adi(an.date(), simdi.date())} {an:%H:%M} dolu. " + (
                "Boş saatler: " + ", ".join(b.strftime("%H:%M") for b in yakin) + ". Hangisine yazayım?"
                if yakin else "O gün boş yer yok. Hangi gün olsun?")), d
        if neden == "gecmis":
            d.update(saat=None, soru="saat")
            return f"{gun_adi(an.date(), simdi.date())} {an:%H:%M} geçti. Saat kaçta olsun?", d
        uyari = {"mesai_disi": "\n(Çalışma saatleri dışında.)", "kapali_gun": "\n(O gün kapalı görünüyor.)",
                 "mola": "\n(Mola saatinde.)"}.get(neden, "")
        d.update(adim="onay", berber=berber or d.get("berber") or self.vt.berberler()[0]["id"])
        return (f"{d['ad']}" + ("" if d.get("musteri") else " (yeni müşteri)") +
                f"\n{gun_adi(an.date(), simdi.date())} {an:%H:%M}" + (f"-{an + timedelta(minutes=sure):%H:%M}" if d.get("sure") else "")
                + f", {' + '.join(h['ad'] for h in secilen) or 'işlem belirtilmedi'}"
                + (f", {self._berber_adi(d['berber'])}" if len(self.vt.berberler()) > 1 else "")
                + uyari + "\nYazayım mı?"), d

    # --- saat kapatma ve açma ---
    def _saat(self, a, s, berberler, ac, simdi):
        if not a["tarih"]:
            return f"Hangi günü {'açayım' if ac else 'kapatayım'}? Örneğin: \"Cuma 14-16 arasını {'aç' if ac else 'kapat'}\"", {}
        gun = date.fromisoformat(a["tarih"])
        if a["berber"]:
            secilen = [a["berber"]]
        elif len(berberler) == 1 or re.search(r"\b(hep\w*|herkes\w*|dukkan\w*|tum\w*)\b", s):
            secilen = [b["id"] for b in berberler]
        else:
            return "Hangi berberin takvimi? Adını da yazın, hepsi için \"dükkânı\" deyin: " + \
                ", ".join(b["ad"] for b in berberler), {}
        alt, ust = a["aralik"] or (a["saat"], None) if a["aralik"] or a["saat"] else ("00:00", "24:00")
        if ust is None:
            ust = (datetime.combine(gun, time.fromisoformat(alt)) + timedelta(minutes=ADIM)).strftime("%H:%M")
        isler, ayrinti, dolu = [], [], []
        for b in secilen:
            kutular = [k["saat"] for k in self.vt.gun_tablosu(gun, b)["kutular"] if self._degiyor(k["saat"], alt, ust)]
            if not kutular:
                continue
            isler.append([b, kutular])
            son = datetime.combine(gun, time.fromisoformat(kutular[-1])) + timedelta(minutes=ADIM)
            ayrinti.append(f"{self._berber_adi(b)}: {kutular[0]}-{son:%H:%M}")
            if not ac:
                dolu += self.vt.araliktaki_randevular(b, datetime.combine(gun, time.fromisoformat(kutular[0])), son)
        if not isler:
            return f"{gun_adi(gun, simdi.date())} o saatlerde zaten çalışma saati yok.", {}
        metin = f"{gun_adi(gun, simdi.date())} {'açılacak' if ac else 'kapatılacak'}:\n" + "\n".join(ayrinti)
        if dolu:
            metin += "\nBu aralıkta randevu var, onlara dokunmam:\n" + "\n".join(
                f"• {r['baslangic'][11:]} {r['ad']}, {r['hizmetler']}" for r in dolu)
        return metin + "\nOnaylıyor musunuz?", {"is": "saat", "adim": "onay", "ac": ac, "gun": a["tarih"], "isler": isler}

    @staticmethod
    def _degiyor(saat, alt, ust):
        son = (datetime.combine(date(2026, 1, 1), time.fromisoformat(saat)) + timedelta(minutes=ADIM)).strftime("%H:%M")
        return saat < ust and (son > alt or son == "00:00")

    # --- başka saate alma ---
    def _randevulari(self, kisiler, ad, simdi):
        """Kişinin önümüzdeki kesin randevuları."""
        idler = {m["id"] for m in kisiler}
        if not (idler or ad):
            return []
        return [r for r in self.vt.gelecek(simdi)
                if r["musteri"] in idler or (ad and sade(r["ad"]).startswith(sade(ad)))]

    def _tasi(self, mesaj, a, simdi, model_adi=None):
        kisiler, ad = self._kisi(mesaj, a)
        ad = ad if model_adi is None else None if kisiler else model_adi
        if not (kisiler or ad):
            return "Kimin randevusunu alayım? Örneğin: \"Ahmet'i cuma üçe al\"", {}
        uyan = self._randevulari(kisiler, ad, simdi)
        if not uyan:
            return f"{kisiler[0]['ad'] if kisiler else ad} için önümüzdeki günlerde randevu bulamadım.", {}
        if len(uyan) > 1:
            return "Hangi randevu? Numarasını yazın:\n" + "\n".join(
                f"{i}. {self._satir(r, simdi)}" for i, r in enumerate(uyan[:9], 1)), \
                {"is": "tasi", "adim": "sec", "ne": "tasi", "secenek": [r["id"] for r in uyan[:9]],
                 "hedef": {k: a[k] for k in ("tarih", "saat", "goreli")}}
        return self._tasi_sor(uyan[0]["id"], a, simdi)

    def _tasi_sor(self, id, a, simdi, gun=None):
        """a: yeni gün, saat veya "bir saat ileri" farkı. Verilmeyen kısım eski randevudan alınır."""
        r = self.vt.randevu(id)
        if not r or r["durum"] != "aktif":
            return "Bu randevu az önce değişmiş, bir şey yapmadım.", {}
        eski, d = oku(r["baslangic"]), {"is": "tasi", "id": id}
        if not (a["tarih"] or a["saat"] or a["goreli"]):
            soru = f"{self._satir(r, simdi)}\nHangi gün ve saate alayım?"
            return soru, {**d, "adim": "hedef", "soru_metni": soru}
        if a["goreli"] and not a["saat"]:
            an = eski + timedelta(minutes=a["goreli"])
        else:
            an = datetime.combine(date.fromisoformat(a["tarih"] or gun or eski.date().isoformat()),
                                  time.fromisoformat(a["saat"]) if a["saat"] else eski.time())
        sure = int((oku(r["bitis"]) - eski).total_seconds() // 60)
        neden = self.vt.uygun_berber(an, sure, simdi, id, r["berber"])[1]
        if neden in ("dolu", "gecmis"):
            bos = self.vt.bos_saatler(an.date(), sure, simdi, id, r["berber"])
            yakin = sorted(sorted(bos, key=lambda b: abs(b - an))[:4])
            soru = (f"{gun_adi(an.date(), simdi.date())} {an:%H:%M} {'dolu' if neden == 'dolu' else 'geçti'}. " + (
                "Boş saatler: " + ", ".join(b.strftime("%H:%M") for b in yakin) + ". Hangisine alayım?"
                if yakin else "O gün boş yer yok. Hangi güne alayım?"))
            return soru, {**d, "adim": "hedef", "tarih": an.date().isoformat(), "soru_metni": soru}
        uyari = {"mesai_disi": "\n(Çalışma saatleri dışında.)", "kapali_gun": "\n(O gün kapalı görünüyor.)",
                 "mola": "\n(Mola saatinde.)"}.get(neden, "")
        return (f"{r['ad']}, {r['hizmetler']}\nEski: {gun_adi(eski.date(), simdi.date())} {eski:%H:%M}\n"
                f"Yeni: {gun_adi(an.date(), simdi.date())} {an:%H:%M}{uyari}\nAlayım mı?"), {**d, "adim": "onay", "bas": an.isoformat()}

    # --- iptal ---
    def _iptal(self, mesaj, a, simdi, model_adi=None):
        """model_adi verilmişse (boş da olsa) mesajdaki büyük harfli sözler ad sayılmaz."""
        kisiler, ad = self._kisi(mesaj, a)
        ad = ad if model_adi is None else None if kisiler else model_adi
        idler = {m["id"] for m in kisiler}
        uyan = [r for r in self.vt.gelecek(simdi)
                if (not a["tarih"] or r["baslangic"][:10] == a["tarih"]) and (not a["saat"] or r["baslangic"][11:] == a["saat"])
                and (not (idler or ad) or r["musteri"] in idler or (ad and sade(r["ad"]).startswith(sade(ad))))]
        if not (idler or ad or a["tarih"]):
            return "Hangi randevu? Adını veya gününü yazın: \"Ahmet'in cuma randevusunu iptal et\"", {}
        if not uyan:
            return "Eşleşen bir randevu bulamadım.", {}
        if len(uyan) > 1:
            return "Hangisi? Numarasını yazın:\n" + "\n".join(
                f"{i}. {self._satir(r, simdi)}" for i, r in enumerate(uyan[:9], 1)), \
                {"is": "iptal", "adim": "sec", "ne": "randevu", "secenek": [r["id"] for r in uyan[:9]],
                 "satir": [self._satir(r, simdi) for r in uyan[:9]]}
        return f"{self._satir(uyan[0], simdi)}\nİptal edeyim mi?", {"is": "iptal", "adim": "onay", "id": uyan[0]["id"]}

    def _secildi(self, d, secilen, simdi):
        if d["ne"] == "tasi":
            return self._tasi_sor(secilen, d["hedef"], simdi)
        if d["ne"] == "randevu":
            satir = d["satir"][d["secenek"].index(secilen)]
            return f"{satir}\nİptal edeyim mi?", {"is": "iptal", "adim": "onay", "id": secilen}
        m = next((m for m in self.vt.musteriler() if m["id"] == secilen), None)
        if not m:
            return "Bu müşteri artık kayıtlı değil.", {}
        d.update(ad=m["ad"], musteri=m["id"])
        return self._ekle_sor(d, simdi)

    # --- uygulama ---
    def _uygula(self, d, simdi):
        if d["is"] == "ekle":
            an = datetime.combine(date.fromisoformat(d["tarih"]), time.fromisoformat(d["saat"]))
            secilen = [h for h in self.vt.hizmetler() if h["id"] in d.get("hizmetler", [])]
            try:
                self.vt.esnaf_randevu(d["berber"], secilen, an, simdi, d["ad"], d.get("telefon"), d.get("musteri"),
                                      sure=d.get("sure") or (0 if secilen else ADIM))
            except Dolu:
                return "Bu saat az önce doldu, yazmadım."
            except ValueError as e:
                return str(e)
            return f"Yazdım: {gun_adi(an.date(), simdi.date())} {an:%H:%M}, {d['ad']}."
        if d["is"] == "saat":
            for berber, kutular in d["isler"]:
                self.vt.saat_isaretle(date.fromisoformat(d["gun"]), kutular, not d["ac"], berber, simdi)
            return "Saatleri açtım." if d["ac"] else "Saatleri kapattım, bot bu saatleri önermeyecek."
        kayit = self.vt.randevu(d["id"])
        if d["is"] == "tasi":
            an = datetime.fromisoformat(d["bas"])
            try:
                if not self.vt.esnaf_tasi(d["id"], an, simdi):
                    return "Bu randevu az önce değişmiş, bir şey yapmadım."
            except Dolu:
                return "Bu saat az önce doldu, randevuyu yerinde bıraktım."
            except ValueError as e:
                return str(e)
            return f"Aldım: {kayit['ad']}, {gun_adi(an.date(), simdi.date())} {an:%H:%M}. " + (
                "Müşteriye haber gidecek." if kayit["oturum"] else "Bu müşteri sohbetten gelmediği için haberi sizin vermeniz gerekiyor.")
        if not self.vt.esnaf_iptal(d["id"], simdi):
            return "Bu randevu az önce değişmiş, bir şey yapmadım."
        return "İptal ettim, müşteriye haber gidecek." if kayit["oturum"] else \
            "İptal ettim. Bu müşteri sohbetten gelmediği için haberi sizin vermeniz gerekiyor."

    # --- liste ---
    def _listele(self, a, simdi):
        return self.gun_listesi(date.fromisoformat(a["tarih"]) if a["tarih"] else simdi.date(), simdi)

    def gun_listesi(self, gun, simdi):
        o = self.vt.ozet(gun)
        bekleyen = [r for r in o["bekleyen"] if r["baslangic"].startswith(gun.isoformat())]
        if not o["randevular"] and not bekleyen:
            return f"{gun_adi(gun, simdi.date())} randevu yok."
        cok = len(self.vt.berberler()) > 1
        satirlar = [f"• {r['baslangic'][11:]} {r['ad']}, {r['hizmetler']}" + (f", {r['berber_adi']}" if cok else "")
                    + {"bekliyor": " (onay bekliyor)", "gelmedi": " (gelmedi)", "tamam": " (geldi)"}.get(r["durum"], "")
                    for r in sorted(o["randevular"] + bekleyen, key=lambda r: r["baslangic"])]
        return f"{gun_adi(gun, simdi.date())}:\n" + "\n".join(satirlar) + f"\nToplam: {o['toplam']} TL"

    def _berber_adi(self, id):
        return next((b["ad"] for b in self.vt.berberler(True) if b["id"] == id), "")

    def _satir(self, r, simdi):
        an = oku(r["baslangic"])
        return f"{gun_adi(an.date(), simdi.date())} {an:%H:%M}, {r['ad']}, {r['hizmetler']}"
