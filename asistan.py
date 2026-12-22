"""Berberle konuşan asistan.

1. Yerel model mesajdaki işleri listeler (bir mesajda birden fazla iş olabilir).
2. Kod bu işleri takvimde sırayla dener ve geri alır. Saat dolu mu, kim var, ne eksik buradan bilinir.
3. Model bu sonuca bakarak durumu kendi cümleleriyle anlatır. Yanıttaki saat, gün ve adlar sonuçla karşılaştırılır.
Adı, günü ve saati belli randevu sorulmadan yazılır, "Geri al" ile kalkar. İptal, taşıma ve saat kapatma berber onaylayınca, bütün
işler tek seferde yapılır. Model çalışmazsa sekreter.py'deki kurallar yanıtlar.
"""
import difflib
import json
import re
from datetime import date, datetime, time, timedelta

from anlama import anla, goreli, karar, net_aralik, sade, yalin_ad
from model_anlama import anlat, coz, planla
from sohbet import GUN, gun_adi
from veritabani import ADIM, ISLEMSIZ, Dolu, oku

UNUTMA = timedelta(minutes=30)  # bu kadar ara verilince konuşma baştan başlar
ONAY_OMRU = timedelta(minutes=10)
GORUNEN_GUN = 31
SIRA = {"iptal": 0, "tasi": 1, "ac": 2, "ekle": 3, "kapat": 4}  # önce yer açan işler
# "yazdım", "iptal edildi", "geldi": yalnızca kod yaptığı işi söyleyebilir. "yazamadım", "söylemedim" serbesttir.
_YAPTIM = re.compile(r"\b(?!yardim\b|adim\b|anladim\b|kendi)(\w+(?<!ma)(?<!me)[dt][iu]m|\w+(il|ul|in|un|an|len|lan|en)di[kr]?)\b")
_GELDI = re.compile(r"\b(geldi|gelmedi|gitti)\b")
_HAFTA = re.compile(r"\b(hafta\w*|kac para|kazan\w*|ciro\w*|toplam\w*|ne kadar)\b")
BILMIYORUM = "Bunu size doğru anlatamadım, yanlış bilgi vermek istemem. Randevu, iptal, taşıma ve saat kapatma için buradayım; " \
    "ayrıntılar berber ekranında."
# Randevu yazıldıktan hemen sonra gelen kısa sözler
_GERI_AL = re.compile(r"(hayir )?(onu |bunu |sonuncuyu |son randevuyu )?geri al\w*( lutfen)?")
_OLMADI = re.compile(r"hayir|yanlis( oldu| yazdin\w*| anladin\w*)?|hayir yanlis\w*|vazgectim|iptal( et)?|sil|yazma|olmadi")
_TAMAM = re.compile(r"(evet|tamam(dir)?|onayliyorum|olur|aynen|ok|okey|super|guzel)( (tesekkur\w*|sag ?ol\w*|eyvallah))?")
_ISLEM_EKI = {"ve", "ile", "bir", "de", "da", "yapacagim", "yapacagiz", "yapilacak", "yaptiracak", "olacak", "olsun", "islem", "islemi"}
_OLDU = {"yazılacak": "yazıldı", "iptal edilecek": "iptal edildi", "alınacak": "alındı", "açılacak": "açıldı", "kapatılacak": "kapatıldı"}


class Sorun(Exception):
    """İşin yapılamama nedeni; berbere anlatılır. eksik: yeniden sorulacak alan. soru: yalnızca bilgi eksikse sorulacak söz."""
    def __init__(self, metin, eksik=None, soru=None):
        super().__init__(metin)
        self.eksik, self.soru = eksik, soru


class Asistan:
    def __init__(self, vt, model, kurallar):
        self.vt, self.model, self.kurallar = vt, model, kurallar

    def cevapla(self, hesap, mesaj, simdi):
        if re.fullmatch(r"\W*(yardim|komutlar)\W*", sade(mesaj)):
            return self.kurallar.cevapla(hesap, mesaj, simdi)
        oturum = f"asistan-{hesap}"
        d = json.loads(self.vt.durum_oku(oturum) or "{}")
        if self.kurallar.ustlenir(hesap, mesaj, simdi):
            if d.get("isler") or d.get("taze"):  # sonraki "evet" yalnızca yeni soruya yanıt olsun
                self.vt.durum_yaz(oturum, json.dumps({**d, "isler": [], "taze": False}, ensure_ascii=False))
            return self.kurallar.cevapla(hesap, mesaj, simdi)
        if d and datetime.fromisoformat(d["zaman"]) < simdi - UNUTMA:
            d = {}
        if d and datetime.fromisoformat(d["zaman"]) < simdi - ONAY_OMRU:
            d["isler"] = []
        taze = d.pop("taze", False)  # son yanıtta randevu yazıldı mı
        yanit = self._yazilan(mesaj, d, taze, simdi) or self._isle(mesaj, d, simdi)
        if yanit is None:  # model kapalı
            return self.kurallar.cevapla(hesap, mesaj, simdi)
        d["gecmis"] = (d.get("gecmis", []) + [[mesaj[:300], yanit[:500]]])[-4:]
        d["zaman"] = simdi.isoformat()
        self.vt.durum_yaz(oturum, json.dumps(d, ensure_ascii=False))
        return yanit

    def yanitla(self, hesap, mesaj, simdi):
        """(metin, düğmeler): sorulmadan yazılan randevunun altında "Geri al" durur."""
        metin = self.cevapla(hesap, mesaj, simdi)
        d = json.loads(self.vt.durum_oku(f"asistan-{hesap}") or "{}")
        if not d.get("taze") or d["gecmis"][-1][1] != metin[:500]:
            return metin, []
        return metin, [[{"yazi": "Geri al", "veri": "e:" + ",".join(map(str, d["geri"]))}]]

    def geri_al(self, hesap, idler, simdi):
        """"Geri al" düğmesi: (kalktı mı, metin)"""
        oldu, metin = self.kurallar.geri_al(hesap, idler, simdi)
        oturum = f"asistan-{hesap}"
        d = json.loads(self.vt.durum_oku(oturum) or "{}")
        if oldu and d:  # konuşma, kalkan randevuyu yazılmış sanmasın
            d = {k: v for k, v in d.items() if k not in ("taze", "geri", "islemsiz", "son")}
            d["gecmis"] = (d.get("gecmis", []) + [["geri al", metin]])[-4:]
            self.vt.durum_yaz(oturum, json.dumps(d, ensure_ascii=False))
        return oldu, metin

    # --- akış ---
    def _yazilan(self, mesaj, d, taze, simdi):
        """Az önce sorulmadan yazılan randevuyla ilgili kısa söz: "geri al", "tamam", "saç sakal". Değilse None."""
        s, geri = sade(mesaj).strip(" .!"), d.get("geri")
        if not geri:
            return None
        if _GERI_AL.fullmatch(s) or (taze and _OLMADI.fullmatch(s)):
            for k in ("geri", "islemsiz", "son"):
                d.pop(k, None)
            return self.kurallar.geri_al(None, geri, simdi)[1]
        if taze and _TAMAM.fullmatch(s):
            return "Tamam, randevu yazılı."
        hizmetler = self.vt.hizmetler()
        if taze and d.get("islemsiz") and all(k in _ISLEM_EKI or any(k in sade(h["ad"]).split() for h in hizmetler)
                                              or anla(k, hizmetler, simdi.date())["hizmetler"] for k in s.replace(",", " ").split()):
            idler = anla(mesaj, hizmetler, simdi.date())["hizmetler"]
            secilen = [h for h in hizmetler if h["id"] in idler]
            if not secilen:
                return None
            try:
                r = self.vt.esnaf_islem_yaz(d["islemsiz"], secilen, simdi)
            except Dolu:
                d["taze"] = True
                return "Bu işlemler " + str(sum(h["sure"] for h in secilen)) + " dakika sürüyor ama arkasındaki saat dolu. Randevu işlemsiz duruyor."
            if r:
                d["taze"] = d.pop("islemsiz") and True
                bas, bit = oku(r["baslangic"]), oku(r["bitis"])
                return f"Ekledim: {r['ad']}, {self._an(bas, simdi)}-{bit:%H:%M}, {r['hizmetler']}."
        return None

    def _isle(self, mesaj, d, simdi):
        isler, s, kisa = d.get("isler") or [], sade(mesaj), len(mesaj.split()) <= 5
        a = anla(mesaj, self.vt.hizmetler(), simdi.date(), berberler=self.vt.berberler(), esnaf=True)
        if isler and kisa and not (a["tarih"] or a["saat"] or a["aralik"] or a["goreli"] or a["hizmetler"]):
            k = karar(mesaj, isler[0]["is"])
            if re.search(r"\biptal\b", s) and any(x["is"] != "iptal" for x in isler):
                k = False
            if k is False:
                d["isler"] = []
                return "Tamam, vazgeçtim. Takvimde bir şey değişmedi."
            if k:
                return self._uygula(d, isler, simdi) if d.get("hazir") else "Önce eksik kalanı tamamlayalım. " + d.get("soru", "")
        if isler and self._eksigi_tamamla(mesaj, a, isler):
            return self._oner(mesaj, d, isler, simdi)

        if isler and kisa and re.match(r"(niye|neden|nicin|nasil yani|olmadi mi)\b", s):
            return self._anlat(mesaj, d, simdi, d.get("durum", []), "\n".join(d.get("durum", [])), None)

        randevular = self._randevular(simdi)
        y = planla(mesaj, self._durum(randevular, isler, simdi), d.get("gecmis", []), self.vt.hizmetler(), self.vt.berberler(),
                   self.model)
        if y is None:
            return None
        yeni, sorulan = [], []
        for x in y:
            x = self._coz(x, mesaj, a if len(y) == 1 else None, randevular, d, simdi)
            (sorulan if x["is"] == "bilgi" else yeni).append(x)
        # "yarın 3'tekini kaydır, 3'e de Ahmet'i koy": söylenmeyen gün aynı mesajdaki diğer işten, yoksa konuşulan günden gelir
        ortak = next((x.get("gun") or x["tarih"] for x in yeni + sorulan if x.get("gun") or x["tarih"]), None) \
            or a["tarih"] or d.get("gun")
        for x in yeni + sorulan:
            if x["is"] not in ("iptal", "tasi"):
                x["tarih"] = x["tarih"] or ortak
        for x in yeni:  # "o saate yaz": son konuşulan tek saat
            if x["is"] == "ekle" and not x["saat"] and re.search(r"\bo saat", s) and d.get("gecmis"):
                son = set(re.findall(r"\b\d\d:\d\d\b", d["gecmis"][-1][1]))
                x["saat"] = d.get("ilk_bos") or (son.pop() if len(son) == 1 else None)
        d["ilk_bos"] = None
        yeni = self._hepsi(s, yeni, randevular, a["tarih"])
        self._son_konusulan(yeni + sorulan, mesaj, randevular, d)
        for x in yeni + sorulan:
            d["gun"] = x.get("tarih") or x.get("gun") or d.get("gun")
        if yeni:
            if re.search(r"\b(bir de|bi de|ayrica)\b", s) and len(y) == 1:
                yeni = isler + yeni
            return self._oner(mesaj, d, yeni, simdi)
        if isler and not sorulan:  # "neden yapmadın": son takılan işin nedeni
            return self._anlat(mesaj, d, simdi, d.get("durum", []), "\n".join(d.get("durum", [])), None)
        return self._anlat(mesaj, d, simdi, self._bekleyen(isler), None, [x["tarih"] for x in sorulan if x["tarih"]])

    @staticmethod
    def _son_konusulan(isler, mesaj, randevular, d):
        """Sonraki mesajdaki "o randevu", "onu" sözünün kimi anlattığı."""
        for x in isler:
            uyan = [r["id"] for r in randevular if r["id"] == x.get("id") or (x["is"] == "bilgi" and (
                (x["saat"] and r["baslangic"] == f"{x['tarih']}T{x['saat']}")
                or re.search(rf"\b{re.escape(sade(r['ad']).split()[0])}", sade(mesaj))))]
            if len(uyan) == 1:
                d["son"] = uyan[0]

    @staticmethod
    def _hepsi(s, isler, randevular, gun=None):
        """"Yarınki bütün randevuları sil": günün (ve söylenmişse saat aralığının) her randevusu ayrı bir iş olur."""
        kapali = next((x for x in isler if x["is"] == "kapat" and x["tarih"] and x["aralik"]), None)
        if kapali:  # "yarın öğleden sonra yokum, randevuları cumaya al": sabahki randevular yerinde kalır
            kalan = {r["id"] for r in randevular if r["baslangic"][:10] == kapali["tarih"]
                     and not (kapali["aralik"][0] <= r["baslangic"][11:] < kapali["aralik"][1])}
            isler = [y for y in isler if y["is"] not in ("tasi", "iptal") or y["ad"] or y.get("id") not in kalan]
        # Söylenen günü model değil kural belirler: "bugünküleri sil" yarınki randevuya dokunamaz
        x = next(({**x, "tarih": gun or x["tarih"]} for x in isler if x["is"] == "iptal" and (gun or x["tarih"]) and not x["ad"]), None)
        if not x or not re.search(r"\b(tum|butun|hepsi\w*|hepsini|herkes\w*|komple)\b", s):
            return isler
        alt, ust = x["aralik"] or ("00:00", "24:00")
        hedef = [r for r in randevular if r["baslangic"][:10] == x["tarih"] and alt <= r["baslangic"][11:] < ust]
        return [y for y in isler if y["is"] != "iptal"] + [
            {**x, "id": r["id"], "aday": [], "gun": x["tarih"]} for r in hedef] + ([] if hedef else [{**x, "id": None, "aday": []}])

    def _eksigi_tamamla(self, mesaj, a, isler):
        """Bot tek bir bilgi sormuşken gelen kısa yanıt: "saç kesimi", "dörde", "Ali". Modele gerek kalmaz."""
        x = next((x for x in isler if x.get("eksik")), None)
        if len(mesaj.split()) > 4 or re.search(r"\?|\b(iptal|kim|kimler|neden|niye|nicin|kapat|sil|m[iu])\b", sade(mesaj)):
            return False
        if a["hizmetler"] and not (a["tarih"] or a["saat"]):  # saat konuşulurken "sakal" demek işlemi eksik olanı tamamlar
            hedef = next((y for y in isler if y["is"] == "ekle" and not y["hizmetler"]), None)
            if hedef:
                hedef["hizmetler"] = a["hizmetler"]
                return True
        if not x:
            return False
        alan = x["eksik"]
        if alan == "ad":
            if a["tarih"] or a["saat"] or a["hizmetler"] or len(mesaj.split()) > 2:
                return False
            x["ad"] = self._buyuk(mesaj.strip(" .!")[:40])
        elif not (a[alan] or (alan == "saat" and (a["tarih"] or a["aralik"]))):
            return False
        for k in ("tarih", "saat", "hizmetler"):
            if a[k] and (k == alan or not x.get(k) or alan == "saat" and k == "tarih"):
                x[k] = a[k]
        if a["aralik"] and x["is"] == "ekle" and (alan == "saat" or not x.get("saat")):
            self._aralik_yaz(x, a["aralik"], mesaj)
        x["fark"] = None
        return True

    def _oner(self, mesaj, d, isler, simdi):
        """İşleri dener. Hepsi olabiliyorsa onay ister, olmayan varsa nedenini anlatır."""
        isler = sorted(isler, key=lambda x: SIRA[x["is"]])
        sormadan = all(x["is"] == "ekle" for x in isler)  # iptal ve taşımada müşteriye haber gider, onlar sorulur
        satirlar, sorunlar = self._dene(isler, simdi, sormadan)
        if sormadan and not sorunlar:
            return self._yazdim(d, isler, satirlar)
        d["isler"], d["hazir"] = isler, not sorunlar
        if not sorunlar:
            liste = satirlar[0] + "." if len(satirlar) == 1 else \
                "Şunları yapacağım:\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(satirlar, 1))
            d["durum"] = ["Hazır ama henüz yapılmadı, berberin onayı bekleniyor:"] + [f"- {s}" for s in satirlar]
            yazan = self._haber(isler)[0]
            return liste + (f"\n\nOnaylarsanız {yazan} için haberi ben gönderirim." if yazan else "") + "\n\nOnaylıyor musunuz?"
        durum = ["Henüz hiçbir şey yapılmadı."] + [f"- Yapılabilir: {s}" for s in satirlar] + [
            f"- {'Eksik' if 'söylenmedi' in s else 'Engel'}: {s}" for s in sorunlar]
        d["durum"], d["soru"] = durum, "\n".join(sorunlar)
        if all(x.get("soru") for x in isler if x.get("takildi")):  # yalnızca bilgi eksik: soruyu kod sorar, model başka şey sormasın
            d["soru"] = "\n".join(x["soru"] for x in isler if x.get("takildi"))
            return ("Yapabileceklerim:\n" + "\n".join(f"• {s}" for s in satirlar) + "\n\n" if satirlar else "") + d["soru"]
        yedek = ("Yapabileceklerim:\n" + "\n".join(f"• {s}" for s in satirlar) + "\n\n" if satirlar else "") + "\n".join(sorunlar)
        return self._anlat(mesaj, d, simdi, durum, yedek, None)

    @staticmethod
    def _yazdim(d, isler, satirlar):
        idler = [x["yeni"] for x in isler]
        d.update(isler=[], durum=["Yazıldı:"] + [f"- {s}" for s in satirlar], geri=idler, taze=True, son=idler[-1])
        d["islemsiz"] = idler[0] if len(idler) == 1 and not isler[0]["hizmetler"] else None
        satirlar = [s.replace(" yazılacak", "") for s in satirlar]
        return ("Yazdım. " + satirlar[0] + "." if len(satirlar) == 1 else "Yazdım:\n" + "\n".join(f"• {s}" for s in satirlar)) \
            + ("\nİşlemi söylerseniz eklerim." if d["islemsiz"] else "")

    @staticmethod
    def _haber(isler):
        """İptal edilen veya taşınan müşteriler: (botun haber vereceği adlar, berberin haber vereceği adlar)"""
        degisen = [x for x in isler if x["is"] in ("iptal", "tasi")]
        return [" ve ".join(", ".join(dict.fromkeys(x["musteri_adi"] for x in degisen if bool(x["oturum"]) == bot)).rsplit(", ", 1))
                for bot in (True, False)]

    def _uygula(self, d, isler, simdi):
        satirlar, sorunlar = self._dene(isler, simdi, True)
        d["isler"] = []
        if sorunlar:
            return "Takvim az önce değişmiş, hiçbirini yapmadım.\n" + "\n".join(sorunlar)
        for k, v in _OLDU.items():
            satirlar = [s.replace(k, v) for s in satirlar]
        yazan, diger = self._haber(isler)
        return ("Tamamdır. " + satirlar[0] + "." if len(satirlar) == 1 else "Tamamdır:\n" + "\n".join(f"• {s}" for s in satirlar)) \
            + (f"\n\n{yazan} için haberi ben gönderiyorum." if yazan else "") \
            + (f"\n\n{diger} bota hiç yazmadığı için haberi sizin vermeniz gerekiyor." if diger else "")

    def _dene(self, isler, simdi, kalici=False):
        """(olan işlerin satırları, sorunlar). kalici değilse takvim eski hâline döner; kalıcıysa ya hepsi ya hiçbiri yazılır."""
        satirlar, sorunlar = [], []
        with self.vt.toplu() as t:
            for x in isler:
                for k in ("eksik", "soru", "takildi"):
                    x.pop(k, None)
                try:
                    satirlar.append(getattr(self, "_" + x["is"])(x, simdi))
                except Sorun as e:
                    if e.eksik:
                        x["eksik"] = e.eksik
                    x["soru"], x["takildi"] = e.soru, True
                    sorunlar.append(str(e))
                except (Dolu, ValueError) as e:
                    x["takildi"] = True
                    sorunlar.append(str(e) or "Bu saat dolu.")
            if kalici and not sorunlar:
                t.kaydet()
        return satirlar, sorunlar

    # --- modelin söylediğini takvime çevirme ---
    def _coz(self, x, mesaj, a, randevular, d, simdi):
        c = coz(x, mesaj, simdi.date())
        fark = goreli(sade(x["saat_sozu"]))[0]
        if a:  # tek iş varsa kuralların bulduğu gün ve saat de geçerlidir
            c["tarih"] = a["tarih"] if a["acik_tarih"] else c["tarih"] or a["tarih"]
            if not (c["saat"] or c["aralik"]):
                c["saat"], c["aralik"] = a["saat"], a["aralik"]
            fark = fark or a["goreli"]
        gecmis = " ".join(m for m, _ in d.get("gecmis", []))
        ad = x["ad"].strip()[:40]
        if ad and not re.search(rf"\b{re.escape(sade(ad))}", sade(f"{mesaj} {gecmis}")):
            # Model adı değiştirmiş olabilir ("kadiri" -> "Kadri"); mesajdaki yazım geçerlidir
            yakin = difflib.get_close_matches(sade(ad), sade(mesaj).split(), 1, 0.75)
            ad = re.sub(r"(?<=\w{4})[iu]$", "", yakin[0]) if yakin else ""
        ad = self._yalin(ad, mesaj)
        ad = self._buyuk(ad)
        y = {"is": x["is"], "tarih": c["tarih"], "saat": c["saat"], "aralik": c["aralik"], "ad": ad,
             "hizmetler": [h["id"] for h in self.vt.hizmetler() if h["ad"] in x["hizmetler"]],
             "berber": next((b["id"] for b in self.vt.berberler() if b["ad"] == x["berber"]), None)}
        if x["is"] == "ekle":
            y["ad"] = yalin_ad(ad, {sade(m["ad"]).split()[0] for m in self.vt.musteriler() if sade(m["ad"])})
            if c["aralik"] and not c["saat"]:
                self._aralik_yaz(y, c["aralik"], x["saat_sozu"] or mesaj)
        if x["is"] in ("iptal", "tasi"):
            r = randevular[x["no"] - 1] if 1 <= x["no"] <= len(randevular) else None
            son = next((r for r in randevular if r["id"] == d.get("son")), None)
            if not ad and son and re.search(r"\b((o|bu|su) (randevu|kisi|musteri)\w*|onu|onun\w*|bunu)\b", sade(mesaj)):
                r, uyan = son, [son]
            elif ad:
                uyan = [r for r in randevular if sade(r["ad"]).startswith(sade(ad))]
            elif x["is"] == "iptal" and (c["tarih"] or c["saat"]):
                uyan = [r for r in randevular if (not c["tarih"] or r["baslangic"][:10] == c["tarih"])
                        and (not c["saat"] or r["baslangic"][11:] == c["saat"])]
            else:
                uyan = [r] if r else []
            if r not in uyan:  # model numarayı yanlış seçtiyse söylenen ad ve saat geçerlidir
                r = uyan[0] if len(uyan) == 1 else None
                y["aday"] = [u["id"] for u in uyan][:6]
            y["id"], y["fark"] = r and r["id"], fark
            y["gun"] = r and r["baslangic"][:10]
            if r and fark and (y["saat"] is None or y["saat"] == r["baslangic"][11:]):
                y["saat"] = y["tarih"] = None  # "3'tekini bir saat sonraya": 3 eski saattir
        return y

    @staticmethod
    def _buyuk(ad):
        return " ".join(k[:1].replace("i", "İ").upper() + k[1:] for k in ad.split())

    @staticmethod
    def _aralik_yaz(x, aralik, metin):
        """"16-17 arası" o süreyi ayırır. "Öğleden sonra" ise içinden ilk boş saatin seçileceği penceredir."""
        x["saat"], x["sure"] = net_aralik(aralik, metin) or (None, 0)
        x["aralik"] = None if x["saat"] else aralik

    @staticmethod
    def _yalin(ad, mesaj):
        """"veliyi yaz" mesajından "Veli": model bazen adı "veliy" diye keser. Koray gibi adlar olduğu gibi kalır."""
        s = sade(ad)
        if s.endswith("y") and re.search(rf"\b{re.escape(s)}[iu]\b", sade(mesaj)) and not re.search(rf"{re.escape(ad)}['’]", mesaj, re.I) \
                and not re.search(r"(or|ug|kt|un|ur|lc|ok|rk|rg|lk|lt|en|ul|in)ay$", s):
            return ad[:-1]
        return ad

    # --- işler: her biri takvimi değiştirir ve ne yaptığını tek satırda söyler ---
    def _ekle(self, x, simdi):
        ad, kim = x["ad"], x["ad"] or "Yeni randevu"
        if not x["tarih"]:
            raise Sorun(f"{kim} için gün söylenmedi.", "tarih", f"{kim} için hangi gün" + (
                "?" if x["saat"] or x["aralik"] else ", saat kaç olsun?"))
        if x["aralik"] and not x["saat"]:
            alt, ust = x["aralik"]
            x["saat"] = next((f"{b:%H:%M}" for b in self._bos(x, simdi) if alt <= f"{b:%H:%M}" < ust), None)
            x["aralik"] = None
            if not x["saat"]:
                raise Sorun(f"{kim} için o aralıkta uygun yer yok. {self._bos_metni(x, simdi)}", "saat")
        if not x["saat"]:
            raise Sorun(f"{kim} için saat söylenmedi. {self._bos_metni(x, simdi)}", "saat",
                        f"{kim} için saat kaç olsun? {self._bos_metni(x, simdi)}")
        an = datetime.combine(date.fromisoformat(x["tarih"]), time.fromisoformat(x["saat"]))
        secilen = [h for h in self.vt.hizmetler() if h["id"] in x["hizmetler"]]
        ayrilan, islem = x.get("sure") or 0, sum(h["sure"] for h in secilen)
        sure = max(ayrilan, islem) or ADIM
        berber, neden = self.vt.uygun_berber(an, sure, simdi, None, x["berber"])
        if neden in ("dolu", "gecmis"):
            raise Sorun(f"{kim}, {self._an(an, simdi)} için yazılamıyor: " + (
                self._kim_var(an, sure) + (f" Söylenen işlemler {islem} dakika." if islem > ayrilan > 0 else "")
                if neden == "dolu" else "o saat geçti.") + " " + self._bos_metni(x, simdi, an), "saat")
        if not ad:
            raise Sorun(f"{self._an(an, simdi)} uygun ama kimin adına yazılacağı söylenmedi.", "ad",
                        f"{self._an(an, simdi)} uygun. Kimin adına yazayım?")
        musteriler = self.vt.musteriler()
        kayitli = [m for m in musteriler if sade(m["ad"]) == sade(ad)] or [m for m in musteriler if sade(m["ad"]).split()[:1] == [sade(ad)]]
        if len(kayitli) > 1:
            liste = ", ".join(m["ad"] + (f" ({m['telefon']})" if m["telefon"] else "") for m in kayitli[:6])
            raise Sorun(f"{ad} adında birden fazla müşteri var: {liste}. Hangisi olduğu soyadıyla söylenmeli.", "ad",
                        f"{ad} adında birden fazla müşteri var: {liste}. Hangisi? Soyadıyla yazın.")
        m = kayitli[0] if kayitli else None
        berber = berber or x["berber"] or self.vt.berberler()[0]["id"]
        x["yeni"] = self.vt.esnaf_randevu(berber, secilen, an, simdi, m["ad"] if m else ad, None, m["id"] if m else None,
                                          sure=ayrilan or (0 if secilen else ADIM))
        uyari = {"mesai_disi": " (çalışma saati dışında)", "kapali_gun": " (o gün kapalı görünüyor)",
                 "mola": " (mola saatinde)"}.get(neden, "")
        bitis = f"-{an + timedelta(minutes=sure):%H:%M}" if ayrilan else ""
        if islem > ayrilan > 0:
            uyari += f" (işlemler {islem} dakika, {an + timedelta(minutes=ayrilan):%H:%M} yerine {an + timedelta(minutes=islem):%H:%M} bitiyor)"
        return (f"{m['ad'] if m else ad}{'' if m else ' (yeni müşteri)'}: {self._an(an, simdi)}{bitis}, "
                + (" + ".join(h["ad"] for h in secilen) or "işlem belirtilmedi")
                + (f", {self._berber_adi(berber)}" if len(self.vt.berberler()) > 1 else "") + " yazılacak" + uyari)

    def _secili(self, x, simdi):
        r = self.vt.randevu(x["id"]) if x.get("id") else None
        if r and r["durum"] == "aktif":
            x["musteri_adi"], x["oturum"] = r["ad"], r["oturum"]
            return r
        liste = [r for r in self._randevular(simdi) if r["id"] in x.get("aday", [])]
        if liste:
            raise Sorun("Birden fazla randevu uyuyor: " + "; ".join(self._satir(r, simdi) for r in liste) + ". Hangisi olduğu belli değil.")
        if x["ad"]:
            raise Sorun(f"{x['ad']} adına önümüzdeki günlerde randevu yok.")
        if x["tarih"] and x["is"] == "iptal":
            raise Sorun(f"{gun_adi(date.fromisoformat(x['tarih']), simdi.date())} için iptal edilecek randevu yok.")
        raise Sorun("Hangi randevudan söz edildiği anlaşılmadı.")

    def _iptal(self, x, simdi):
        r = self._secili(x, simdi)
        self.vt.esnaf_iptal(r["id"], simdi)
        return f"{r['ad']}: {self._an(oku(r['baslangic']), simdi)}{'' if r['hizmetler'] == ISLEMSIZ else ', ' + r['hizmetler']} randevusu iptal edilecek"

    def _tasi(self, x, simdi):
        r = self._secili(x, simdi)
        eski = oku(r["baslangic"])
        if not (x["tarih"] or x["saat"] or x.get("fark")):
            raise Sorun(f"{r['ad']} için yeni gün veya saat söylenmedi. Şu anki randevusu: {self._an(eski, simdi)}.", "saat")
        if x.get("fark") and not x["saat"]:
            an = eski + timedelta(minutes=x["fark"])
        else:
            an = datetime.combine(date.fromisoformat(x["tarih"]) if x["tarih"] else eski.date(),
                                  time.fromisoformat(x["saat"]) if x["saat"] else eski.time())
        sure = int((oku(r["bitis"]) - eski).total_seconds() // 60)
        neden = self.vt.uygun_berber(an, sure, simdi, r["id"], r["berber"])[1]
        if neden in ("dolu", "gecmis"):
            x["tarih"], x["fark"] = an.date().isoformat(), None
            raise Sorun(f"{r['ad']}, {self._an(an, simdi)} saatine alınamıyor: " + (
                self._kim_var(an, sure, r["id"]) if neden == "dolu" else "o saat geçti.") + " " + self._bos_metni(
                {"tarih": x["tarih"], "berber": r["berber"]}, simdi, an, sure, r["id"]), "saat")
        self.vt.esnaf_tasi(r["id"], an, simdi)
        uyari = {"mesai_disi": " (çalışma saati dışında)", "kapali_gun": " (o gün kapalı görünüyor)",
                 "mola": " (mola saatinde)"}.get(neden, "")
        yeni = f"{an:%H:%M}" if an.date() == eski.date() else self._an(an, simdi)
        return f"{r['ad']}: {self._an(eski, simdi)} randevusu {yeni} saatine alınacak{uyari}"

    def _kapat(self, x, simdi, ac=False):
        if not x["tarih"]:
            raise Sorun(f"Hangi günün {'açılacağı' if ac else 'kapatılacağı'} söylenmedi.", "tarih")
        berberler = self.vt.berberler()
        if not x["berber"] and len(berberler) > 1:
            raise Sorun("Hangi berberin takvimi olduğu söylenmedi: " + ", ".join(b["ad"] for b in berberler) + ".")
        gun, berber = date.fromisoformat(x["tarih"]), x["berber"] or berberler[0]["id"]
        alt, ust = x["aralik"] or (x["saat"] or "00:00", None if x["saat"] else "24:00")
        ust = ust or (datetime.combine(gun, time.fromisoformat(alt)) + timedelta(minutes=ADIM)).strftime("%H:%M")
        kutular = [k["saat"] for k in self.vt.gun_tablosu(gun, berber)["kutular"] if self.kurallar._degiyor(k["saat"], alt, ust)]
        if not kutular:
            raise Sorun(f"{gun_adi(gun, simdi.date())} o saatlerde zaten çalışma saati yok.")
        bas, son = (datetime.combine(gun, time.fromisoformat(k)) for k in (kutular[0], kutular[-1]))
        son += timedelta(minutes=ADIM)
        dolu = [] if ac else self.vt.araliktaki_randevular(berber, bas, son)
        self.vt.saat_isaretle(gun, kutular, not ac, berber, simdi)
        return (f"{gun_adi(gun, simdi.date())} {bas:%H:%M}-{son:%H:%M} arası {'açılacak' if ac else 'kapatılacak'}"
                + (". Bu aralıktaki randevular duruyor: " + ", ".join(f"{r['baslangic'][11:]} {r['ad']}" for r in dolu) if dolu else ""))

    def _ac(self, x, simdi):
        return self._kapat(x, simdi, True)

    # --- modele verilen bilgiler ---
    def _randevular(self, simdi):
        return self.vt.gelecek(simdi, GORUNEN_GUN)[:30]

    def _durum(self, randevular, isler, simdi):
        return "\n".join([f"Şu an: {gun_adi(simdi.date(), simdi.date())}, saat {simdi:%H:%M}", "Randevular:"]
                         + ([f"{i}) {self._satir(r, simdi)}" for i, r in enumerate(randevular, 1)] or ["(hiç yok)"])
                         + self._bekleyen(isler))

    def _bekleyen(self, isler):
        if not isler:
            return []
        h = {h["id"]: h["ad"] for h in self.vt.hizmetler()}
        return ["Konuşulan ama henüz yapılmayan işler:"] + ["- " + ", ".join(str(v) for v in (
            x["is"], x.get("musteri_adi") or x["ad"], x["tarih"], x["saat"], " + ".join(h.get(i, "") for i in x["hizmetler"])) if v)
            for x in isler]

    def _gun_bilgisi(self, gun, simdi):
        o = self.vt.ozet(gun)
        bekleyen = [r for r in o["bekleyen"] if r["baslangic"].startswith(gun.isoformat())]
        satir = [f"{r['baslangic'][11:]}-{r['bitis'][11:]} {r['ad']} ({r['hizmetler']}, {r['fiyat']} TL"
                 + {"bekliyor": ", onay bekliyor", "gelmedi": ", gelmedi", "tamam": ", geldi"}.get(r["durum"], "") + ")"
                 for r in sorted(o["randevular"] + bekleyen, key=lambda r: r["baslangic"])]
        berberler = self.vt.berberler()
        bos = [(b["ad"] + " için " if len(berberler) > 1 else "", self._bos_araliklar(gun, b["id"], simdi)) for b in berberler]
        return (f"{gun_adi(gun, simdi.date())}: " + (f"{len(satir)} randevu var: " + "; ".join(satir) if satir else "randevu yok")
                + f". Günün toplamı {o['toplam']} TL. " + " ".join(f"{ad}boş zamanlar: {x}. {ad}ilk boş saat: {x[:5]}." if x else f"{ad}boş yer yok." for ad, x in bos))

    def _bos_araliklar(self, gun, berber, simdi):
        sonuc = []
        for k in self.vt.gun_tablosu(gun, berber)["kutular"]:
            bas = datetime.combine(gun, time.fromisoformat(k["saat"]))
            if k["durum"] != "bos" or bas < simdi:
                continue
            if sonuc and sonuc[-1][1] == bas:
                sonuc[-1][1] = bas + timedelta(minutes=ADIM)
            else:
                sonuc.append([bas, bas + timedelta(minutes=ADIM)])
        return ", ".join(f"{a:%H:%M}-{b:%H:%M}" for a, b in sonuc)

    def _anlat(self, mesaj, d, simdi, durum, yedek, gunler=()):
        bugun, gunler_gizli = simdi.date(), gunler is None
        sorulan = {g for g in gunler or () if g}
        secili = {g for g in (*(gunler or ()), d.get("gun")) if g and g >= bugun.isoformat()}
        gunler = sorted(secili | {bugun.isoformat(), (bugun + timedelta(days=1)).isoformat()})
        diger = [self._satir(r, simdi) for r in self._randevular(simdi) if r["baslangic"][:10] not in gunler]
        if gunler_gizli:  # yapılacak iş konuşuluyor: yalnızca sonuç yeter, takvim modeli şaşırtıyor
            bilgi = "\n".join(["SONUÇ:"] + durum)
        else:
            bilgi = "\n".join([f"TAKVİM:\nŞu an saat {simdi:%H:%M}."] + [self._gun_bilgisi(date.fromisoformat(g), simdi) for g in gunler]
                          + (["Sonraki günlerin randevuları: " + "; ".join(diger)] if diger else [])
                          + ([self._hafta(simdi)] if _HAFTA.search(sade(mesaj)) else [])
                          + ["Hizmetler: " + ", ".join(f"{h['ad']} {h['sure']} dakika {h['fiyat']} TL" for h in self.vt.hizmetler()) + "."]
                          + (["SONUÇ:"] + durum if durum else []))
        gecmis = d.get("gecmis", [])
        # Saat doluysa yanıt kimin yüzünden dolu olduğunu söylemeli
        engel = re.findall(r"o saatte ([^\W\d_]+)", "\n".join(durum)) if gunler_gizli else []
        if sorulan and re.search(r"\b(en erken|ilk bos\w*)\b", sade(mesaj)) and len(self.vt.berberler()) == 1:
            engel = [x[:5] for g in sorulan if (x := self._bos_araliklar(date.fromisoformat(g), self.vt.berberler()[0]["id"], simdi))]
            d["ilk_bos"] = engel[0] if len(engel) == 1 else None
        for deneme in range(2):
            y = anlat(mesaj, bilgi, gecmis, self.vt.ayar("isletme", "Örnek Berber"), self.model, deneme)
            if y is None:
                break
            if sade(y) == sade(mesaj) or (gunler_gizli and any("- Eksik" in x or "- Engel" in x for x in durum) and "?" not in y):
                continue  # soruyu yineleyen veya eksik olanı sormayan yanıt
            if self._guvenilir(y, "\n".join([bilgi, mesaj, *(" ".join(g) for g in gecmis)])) and self._eslesiyor(y, bilgi) \
                    and (not engel or any(e in y for e in engel)):
                return y
        if yedek or gunler_gizli:
            return yedek or BILMIYORUM
        return "\n\n".join(self._gun_listesi(date.fromisoformat(g), simdi) for g in sorted(sorulan)) if sorulan else BILMIYORUM

    def _hafta(self, simdi):
        bas = simdi.date() - timedelta(days=simdi.weekday())
        gunler = [bas + timedelta(days=i) for i in range(7)]
        ozet = [(g, self.vt.ozet(g)) for g in gunler]
        return f"Bu haftanın toplamı (pazartesiden pazara): {sum(o['toplam'] for _, o in ozet)} TL, {sum(len(o['randevular']) for _, o in ozet)} randevu. " \
            + ", ".join(f"{GUN[g.weekday()]} {o['toplam']} TL" for g, o in ozet if o["randevular"]) + "."

    def _gun_listesi(self, gun, simdi):
        o = self.vt.ozet(gun)
        bos = [self._bos_araliklar(gun, b["id"], simdi) for b in self.vt.berberler()]
        return (f"{gun_adi(gun, simdi.date())}:\n" + ("\n".join(f"• {r['baslangic'][11:]} {r['ad']}, {r['hizmetler']}"
                for r in o["randevular"]) + f"\nToplam: {o['toplam']} TL" if o["randevular"] else "Randevu yok.")
                + (f"\nBoş: {bos[0] or 'yok'}" if len(bos) == 1 else ""))

    def _eslesiyor(self, yanit, bilgi):
        """Bir cümlecikte tek müşteri adı ve saat varsa, o saat bilgide de o müşteriyle birlikte geçmeli."""
        adlar = {sade(m["ad"]).split()[0] for m in self.vt.musteriler() if len(m["ad"]) > 2}
        parcalar = [sade(p) for p in re.split(r"[;\n]|\. ", bilgi)]
        for c in re.split(r"[.!?]\s|,\s|;", yanit):
            gecen = [ad for ad in adlar if re.search(rf"\b{re.escape(ad)}", sade(c))]
            saatler = set(re.findall(r"\b\d{1,2}:\d\d\b", c))
            if len(gecen) == 1 and saatler and not any(
                    re.search(rf"\b{re.escape(gecen[0])}", p) and saatler <= set(re.findall(r"\d{1,2}:\d\d", p)) for p in
                    [re.sub(r"(\d{1,2})[.: ](\d\d)\b", r"\1:\2", p) for p in parcalar]):
                return False
        return True

    def _guvenilir(self, yanit, kaynak):
        """Yanıttaki sayı, gün ve müşteri adları verilen bilgide geçmeli; yapılmamış iş yapılmış gibi anlatılmamalı."""
        s, k = sade(yanit), sade(kaynak)

        def sayi(t):
            return {x.lstrip("0") or "0" for x in re.findall(r"\d+", t)}
        if not sayi(s) <= sayi(k) | {"1", "2", "3"} or _YAPTIM.search(s) or (_GELDI.search(s) and not _GELDI.search(k)) or re.search(r"\bberberiniz|\bdukkan(a|i) sor", s):
            return False
        soz = [sade(g) for g in GUN] + [sade(m["ad"]).split()[0] for m in self.vt.musteriler() if len(m["ad"]) > 2]
        return all(not re.search(rf"\b{re.escape(x)}", s) or re.search(rf"\b{re.escape(x)}", k) for x in soz)

    # --- küçük metinler ---
    @staticmethod
    def _an(an, simdi):
        return f"{gun_adi(an.date(), simdi.date())} {an:%H:%M}"

    def _satir(self, r, simdi):
        return f"{self._an(oku(r['baslangic']), simdi)} {r['ad']}, {r['hizmetler']}"

    def _berber_adi(self, id):
        return next((b["ad"] for b in self.vt.berberler(True) if b["id"] == id), "")

    def _kim_var(self, an, sure, haric=None):
        bit = an + timedelta(minutes=sure)
        liste = [r for b in self.vt.berberler() for r in self.vt.araliktaki_randevular(b["id"], an, bit) if r["id"] != haric]
        return "o saatte " + ", ".join(f"{r['ad']} var ({r['baslangic'][11:]}-{r['bitis'][11:]})" for r in liste) + "." if liste \
            else "o saat kapalı olarak işaretli."

    def _bos(self, x, simdi, sure=ADIM, haric=None):
        if x.get("hizmetler") or x.get("sure"):
            sure = max(x.get("sure") or 0, sum(h["sure"] for h in self.vt.hizmetler() if h["id"] in x.get("hizmetler", [])))
        return self.vt.bos_saatler(date.fromisoformat(x["tarih"]), sure, simdi, haric, x["berber"])

    def _bos_metni(self, x, simdi, an=None, sure=ADIM, haric=None):
        if not x["tarih"]:
            return ""
        bos = self._bos(x, simdi, sure, haric)
        yakin = sorted(sorted(bos, key=lambda b: abs(b - an))[:4]) if an else bos[:6]
        return "Uygun saatler: " + ", ".join(f"{b:%H:%M}" for b in yakin) + "." if yakin else "O gün uygun yer yok."
