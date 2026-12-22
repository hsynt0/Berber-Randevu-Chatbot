"""Müşterinin Türkçe mesajından niyet, işlem, gün ve saati çıkarır.

Şimdilik kurallarla çalışır. Yerel dil modeli eklenince aynı sözlüğü o da doldurabilir;
sohbet.py'nin değişmesi gerekmez.
"""
import difflib
import re
from datetime import date, timedelta

_KATLA = str.maketrans("ıİIşŞğĞüÜöÖçÇâÂîÎûÛ", "iiissgguuooccaaiiuu")
GUNLER = ["pazartesi", "sali", "carsamba", "persembe", "cuma", "cumartesi", "pazar"]
AYLAR = ["ocak", "subat", "mart", "nisan", "mayis", "haziran", "temmuz", "agustos", "eylul", "ekim",
         "kasim", "aralik"]
AY_SOZ = "(" + "|".join(a[:-1] + "[kg]" if a[-1] == "k" else a for a in AYLAR) + ")"  # "2 ocağa", "25 aralığa"
SAYILAR = {"bir": 1, "iki": 2, "uc": 3, "dort": 4, "dord": 4, "bes": 5, "alti": 6, "yedi": 7, "sekiz": 8,
           "dokuz": 9, "on": 10, "onbir": 11, "oniki": 12, "onuc": 13, "ondort": 14, "onbes": 15, "onalti": 16,
           "onyedi": 17, "onsekiz": 18, "ondokuz": 19}
GUN_KISA = {"pzt": 0, "pzts": 0, "sal": 1, "crs": 2, "carsmb": 2, "prs": 3, "cum": 4, "cmt": 5, "cmts": 5, "cts": 5,
            "pzr": 6}
_GUN_BOLUMU = ("saat", "sabah", "aksam", "gece", "oglen", "ogle", "sonra")
_GUN_EK = r"(?:ya|ye|yi|yu|da|de|dan|den|nin|ni|si|i|ii|a|e|ki)?"
_TELEFON = re.compile(r"(?<!\d)(?:\+?90|0)?[\s-]*(5\d{2})[\s-]*(\d{3})[\s-]*(\d{2})[\s-]*(\d{2})(?!\d)")


# "16-18 aralığını", "2 ile 4 aralığında" ay adı değil saat aralığıdır. "25 aralığa", "15-17 aralık" ay olarak kalır.
_SAAT_ARALIGI = re.compile(r"\b((?:\d{1,2}(?:[.:]\d\d)?|[a-z]+) (?:ile |ve )?(?:\d{1,2}(?:[.:]\d\d)?|[a-z]+)) aralig(?:i|in(?:[iae]|d[ae]|d[ae]n|d[ae]ki)\w*)\b")


def sade(metin):
    """Küçük harf, Türkçe karaktersiz, noktalamasız metin."""
    s = re.sub(r"['’`´]", "", metin.translate(_KATLA).lower())
    s = re.sub(r"(?<=\d)\s*[-–]\s*(?=\d)", " ile ", s)
    s = re.sub(r"(?<!\d)[.:/]|[.:/](?!\d)", " ", s)
    s = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9.:/ ]", " ", s)).strip()
    return _SAAT_ARALIGI.sub(lambda m: f"{m[1]} arasinda" if _iki_saat(m[1]) else m[0], s) if "aralig" in s else s


def _iki_saat(soz):
    return all(k[0].isdigit() or k in SAYILAR for k in soz.split() if k not in ("ile", "ve"))


def ay_no(soz):
    return next(i for i, a in enumerate(AYLAR, 1) if a[:3] == soz[:3])


def _sayi(soz):
    """1-31 arası sayı: '18', 'on sekiz', 'yirmi ikisi'. Sayı değilse None."""
    if soz.isdigit():
        return int(soz)
    toplam, k = 0, soz.split()
    for kelime, deger in (("yirmi", 20), ("otuz", 30)):
        if k and k[0] == kelime:
            toplam, k = deger, k[1:]
    if k:
        birim = next((v for a, v in sorted(SAYILAR.items(), key=lambda x: -len(x[0]))
                      if re.fullmatch(a + r"(s?[iu]|y?[iu]|n[iu]n)?", "".join(k))), None)
        if birim is None or (toplam and birim > 9):
            return None
        toplam += birim
    return toplam or None


_SAYI_SOZ = r"(\d{1,2}|(?:(?:on|yirmi|otuz) ?)?(?:bir|iki|uc|dort|bes|alti|yedi|sekiz|dokuz|on|yirmi|otuz)(?:s?[iu])?)"


def _gun_no(kelime):
    if kelime in GUN_KISA:
        return GUN_KISA[kelime]
    for i in (5, 0, 1, 2, 3, 4, 6):
        if re.fullmatch(GUNLER[i] + _GUN_EK, kelime):
            return i
    if len(kelime) >= 6:
        yakin = difflib.get_close_matches(kelime, [GUNLER[i] for i in (0, 2, 3, 5)], 1, 0.8)
        if yakin:
            return GUNLER.index(yakin[0])
    return None


def _tarih(s, bugun, gelecek_hafta):
    """(tarih, gelecek hafta mı, kalan metin)"""
    def kur(gun, ay, yil=None):
        try:
            t = date(yil or bugun.year, ay, gun)
            return t if yil or t >= bugun else date(bugun.year + 1, ay, gun)
        except ValueError:
            return None

    m = re.search(r"\b" + _SAYI_SOZ + " ?" + AY_SOZ + r"\w*", s)
    if m and _sayi(m[1]) and (t := kur(_sayi(m[1]), ay_no(m[2]))):
        return t, False, s.replace(m[0], " ")
    m = re.search(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{4}))?(?!\d)", s)
    if m and (t := kur(int(m[1]), int(m[2]), m[3] and int(m[3]))):
        return t, False, s.replace(m[0], " ")
    m = re.search(r"\bayin " + _SAYI_SOZ + r"\w*", s)
    if m and (gun := _sayi(m[1])):
        ay, yil = (bugun.month, bugun.year) if gun >= bugun.day else \
            (bugun.month % 12 + 1, bugun.year + bugun.month // 12)
        if t := kur(gun, ay, yil):
            return t, False, s.replace(m[0], " ")

    m = re.search(r"\b" + _SAYI_SOZ + r" (gun|hafta) sonra\w*", s)
    if m and _sayi(m[1]):
        return bugun + timedelta(days=_sayi(m[1]) * (7 if m[2] == "hafta" else 1)), False, s.replace(m[0], " ", 1)

    hafta = re.search(r"\b(haftaya|(gelecek|onumuzdeki|oteki|obur) hafta\w*)\b", s)
    if hafta:
        s, gelecek_hafta = s.replace(hafta[0], " "), True
    s = re.sub(r"\b\w+ gunleri\b", " ", s)
    gunler = [k for k in s.split() if _gun_no(k) is not None]
    hedef = [k for k in gunler if k not in GUNLER and re.search(r"(ya|ye|[^ktd]e|ine)$", k)]
    for kelime in (hedef[-1:] if len(gunler) > 1 and hedef else gunler[:1]):
        g = _gun_no(kelime)
        if g is not None:
            kalan = re.sub(r"\b%s\b( gun\w*)?" % kelime, " ", s)
            if gelecek_hafta:
                return bugun + timedelta(days=7 - bugun.weekday() + g), False, kalan
            fark = (g - bugun.weekday()) % 7
            if not fark and re.search(r"\b(onumuzdeki|gelecek)\b", s):
                fark = 7
            return bugun + timedelta(days=fark), False, kalan
    for desen, fark in ((r"\b(yarindan sonra\w*|obur ?gun\w*)\b", 2),
                        (r"\b(yarin(i|a|n|ki\w*)?|yarn|yrn)\b", 1),
                        (r"\b(bugun\w*|bugn|bgn)\b", 0), (r"\bbu (?=sabah|ogle|aksam|gece)", 0)):
        if m := re.search(desen, s):
            return bugun + timedelta(days=fark + (7 if hafta else 0)), False, s.replace(m[0], " ", 1)
    return None, gelecek_hafta, s


def _sayiya_cevir(s):
    """'iki buçuk', 'üçte', 'on birde' -> '2 buçuk', '3te', '11de'"""
    s = re.sub(r"\bon (?=(bir|iki|uc|dor[td]|bes|alti|yedi|sekiz|dokuz)([dt][ea]\w*|y?[ea])?\b)", "on", s)
    s = re.sub(r"\bkirk ?bes\b", "45", re.sub(r"\b(\w+) otuz\b", r"\1 30", s))
    tek = len(s.split()) == 1

    def degis(m):
        kelime, ek = m[1], m[2] or ""
        once, sonra = s[:m.start()].split()[-1:], s[m.end():].split()[:1]
        baglam = (once and once[0] in _GUN_BOLUMU) or (sonra and re.match(
            r"gibi|bucu[kg]|civar|ceyrek|olsun|olur|uygun|musait|iyi|ile|30$|45$|[dt][ea]$", sonra[0]))
        # "üçü çeyrek geçe" saattir, "üçü de olsun" değildir
        if ek in ("i", "u", "yi", "yu") and not (sonra and sonra[0].startswith("ceyrek")):
            return m[0]
        if kelime == "on" and ek not in ("", "da", "dan"):
            return m[0]
        if kelime == "bir" and not ek and not (once == ["saat"] or (sonra and re.match("gibi|bucu[kg]|ile", sonra[0]))):
            return m[0]
        return f"{SAYILAR[kelime]}{ek}" if ek or baglam or tek or "aras" in s else m[0]

    adlar = "|".join(sorted(SAYILAR, key=len, reverse=True))
    s = s.replace("dord", "dort").replace("ondord", "ondort")
    return re.sub(rf"\b({adlar})([dt][ea]ki\w*|den|dan|ten|tan|de|da|te|ta|ye|ya|yi|yu|e|a|i|u)?\b", degis, s)


def _saat(s):
    """(saat 'HH:MM', aralık ['HH:MM','HH:MM'])"""
    s = re.sub(r"\b(\d+ ?(dakika|dk|tl|lira|kisi)\w*|(yarim|bir) saat(lik)?)\b", " ", s)
    s = _sayiya_cevir(s)
    sabah = re.search(r"\bsabah\w*|\bogleden once", s)
    aksam = re.search(r"\b(aksam|gece)\w*", s)

    def hhmm(sa, dk=0):
        sa = int(sa)
        if sabah is None and (1 <= sa <= 8 or (aksam and 9 <= sa <= 11)):
            sa += 12
        toplam = sa * 60 + int(dk or 0)
        return "%02d:%02d" % divmod(toplam, 60) if 0 <= toplam < 1440 else None

    if m := re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?(?:den|dan|ten|tan)? (?:ile|ve|veya) (\d{1,2})(?:[:.](\d{2}))?\w* ?aras", s):
        return None, [hhmm(m[1], m[2]), hhmm(m[3], m[4])]
    # "üçte mi dörtte mi", "16.00-17.30", "üç buçuk dört gibi", "yedi sekiz gibi"
    if m := (re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?(?:[dt][ea])? (?:m[iu]|veya|ya da) (\d{1,2})(?:[:.](\d{2}))?", s)
             or re.search(r"\b(\d{1,2})(?:[:.](\d{2}))? ile (\d{1,2})(?:[:.](\d{2}))?(?!\d)", s)):
        return None, [hhmm(m[1], m[2]), hhmm(m[3], m[4])]
    if (m := re.search(r"\b(\d{1,2}) (bucu[kg] )?(\d{1,2})(?= (gibi|sular|civar|arasi|olur)|$)", s)) \
            and int(m[3]) == int(m[1]) + 1:
        return None, [hhmm(m[1], 30 if m[2] else 0), hhmm(m[3])]
    if m := re.search(r"\b(\d{1,2})(?:[:.](\d{2}))? ?(?:den|dan|ten|tan) (sonra|once)", s):
        an = hhmm(m[1], m[2])
        return None, [an, "24:00"] if m[3] == "sonra" else ["00:00", an]
    if m := re.search(r"\b(\d{1,2})[:.]([0-5]\d)(?!\d)", s):
        return hhmm(m[1], m[2]), None
    if m := re.search(r"\b(\d{1,2})(?:y?[eaiu])? ceyrek (gec|kala|var)", s):
        an = hhmm(m[1])
        toplam = int(an[:2]) * 60 + (15 if m[2] == "gec" else -15)
        return "%02d:%02d" % divmod(toplam, 60), None
    if m := re.search(r"\b(\d{1,2}) ?bucu[kg]", s):
        return hhmm(m[1], 30), None
    # "saat 15 30": arada nokta olmadan yazılan dakika
    if m := re.search(r"(?<![\d:.])([01]?\d|2[0-3]) ([0-5][05])(?![\d:.])", s):
        return hhmm(m[1], m[2]), None
    if re.search(r"\byarim(da|a|gibi)?\b", s):
        return "12:30", None
    if m := re.search(r"(?<![\d:.])([01]\d|2[0-3])([0-5]\d)(?:de|da|te|ta)?\b", s):
        return hhmm(m[1], m[2]), None
    adaylar = [m for m in re.finditer(r"(?<![\d:.])(\d{1,2})([dt][ea]ki\w*|de|da|te|ta|ye|ya|e|a|yi|i|u)?(?![\d:.\w])", s)
               if int(m[1]) <= 23]
    if adaylar:
        # "üçteki randevumu altıya": -ki ekli saat eski randevunun saatidir
        adaylar = [m for m in adaylar if not re.match(r"[dt][ea]ki", m[2] or "")] or adaylar
        m = next((m for m in adaylar if m[2] or s[:m.start()].endswith("saat ")), adaylar[0])
        return hhmm(m[1]), None
    for desen, aralik in ((r"\bogleden once", ["00:00", "12:00"]), (r"\bogleden sonra", ["13:00", "18:00"]),
                          (r"\bsabah", ["00:00", "12:00"]), (r"\bogle", ["12:00", "14:00"]),
                          (r"\bikindi", ["15:00", "17:30"]), (r"\baksamustu", ["16:00", "19:00"]),
                          (r"\baksam", ["17:00", "24:00"])):
        if re.search(desen, s):
            return None, aralik
    return None, None


def net_aralik(aralik, metin):
    """"16-17 arası" -> ("16:00", 60): o aralık kişiye ayrılır. "Öğleden sonra", "üç dört gibi" ve uzun aralıklar yalnızca penceredir: None."""
    if not aralik or None in aralik or "24:00" in aralik:
        return None
    s = _sayiya_cevir(sade(metin))
    if len(re.findall(r"\d{1,2}(?:[:.]\d{2})?", s)) < 2 or not re.search(r"\baras|\d\s*[-–]\s*\d", f"{s} {metin}"):
        return None
    bas, son = (int(x[:2]) * 60 + int(x[3:]) for x in aralik)
    return (aralik[0], son - bas) if 0 < son - bas <= 120 else None


# Kendisi "e" veya "a" ile biten adlar. "Yasine", "Merte" gibi sözlerde ise bu harf "-e" ekidir.
_E_A_BITEN = set("""mustafa musa riza tuna kaya taha berke seda sema suna nida nisa mina rana sude buse hale jale lale cemile emine hatice
melike feride fadime halime saliha zeliha zuleyha meliha makbule sabiha naime nazife serife ruya maya sena dila mira tuba hira ilke melisa bora
koza cuma doga kara koca usta hoca baba dede yusa zekeriya ziya pasa sila huma deha mete rahime sule nese hediye huriye saniye safiye sureyya
mahide meva liva boga""".split())


def yalin_ad(ad, kayitli=()):
    """"yasine yaz" sözündeki ad: "yasin". kayitli: müşterilerin ilk adları, sade yazımla; defterdeki ada dokunulmaz."""
    s = sade(ad).split()[-1] if sade(ad) else ""
    if not re.search(r"[ea]$", s) or s in kayitli or s in _E_A_BITEN:
        return ad
    if len(s) > 4 and re.search(r"[aeiou]y[ea]$", s):  # "emreye", "aliye"
        return ad[:-2]
    kok = s[:-1]
    return ad[:-1] if kok in kayitli or (len(kok) > 2 and re.search(r"([aeiou][^aeiou\W]|rt|rk|nk|lp|nt|lk|st)$", kok)) else ad


_COCUK = re.compile(r"\b(cocu[kg]\w*|ufakli[kg]\w*|bebe[kg]\w*|ogl(um|an)\w*)\b")


def cocuk_mu(s):
    """"oğlumun saçı", "3 yaşında": çocuk için mi soruluyor? Söylenen yaş 12'den büyükse değildir."""
    yas = re.search(rf"\b(\d+|{_SAYI_SOZ}) yas(i|ini|ina|inda\w*)?\b", s)
    yas = yas and _sayi(yas[1])
    return yas <= 12 if yas else bool(_COCUK.search(s))


def cocuk_hizmeti(idler, hizmetler, cocuk):
    """Dükkânda ayrı bir çocuk hizmeti varsa saç kesimi yerine o seçilir; çocuktan söz edilmediyse seçilmez."""
    ozel = [h["id"] for h in hizmetler if sade(h["ad"]).startswith("cocuk")]
    if not ozel:
        return idler
    if not cocuk:
        return [i for i in idler if i not in ozel]
    sac = [h["id"] for h in hizmetler if sade(h["ad"]).startswith("sac")]
    return [i for i in idler if i not in sac + ozel] + ozel[:1]


def gecikme(metin):
    """Müşteri geç kalacağını haber veriyor mu? "Geç kalırsam sorun olur mu" yalnızca sorudur."""
    s = sade(metin)
    return bool(re.search(r"\b(gec (kal|gelic|gelec|gelir|gelcem)\w*|gecik\w*|rotar\w*)", s)
                and not re.search(r"\b(kalir|gecikir|gelir)s[ae]m\b|\bdaha gec\b|\bgec kalma\w*|\bgecikme(m|yec|z)\w*", s))


def dakika(metin):
    """Söylenen süre, dakika olarak: "10 dk", "yarım saat", yalnızca "15"; yoksa None."""
    s = sade(metin)
    if re.search(r"\bceyrek saat", s):
        return 15
    if m := re.search(r"\b(yarim|bir bucuk|bir|iki) saat", s):
        return {"yarim": 30, "bir bucuk": 90, "bir": 60, "iki": 120}[m[1]]
    m = re.search(rf"\b(\d{{1,3}}|{_SAYI_SOZ}) ?(dk|dakika|dakka)", s) or re.fullmatch(rf"(\d{{1,3}}|{_SAYI_SOZ})", s)
    return (int(m[1]) if m[1].isdigit() else _sayi(m[1])) if m else None


def _hizmetler(s, hizmetler):
    kelimeler, gruplar = s.split(), {}
    for h in hizmetler:
        parcalar = sade(h["ad"]).split()
        if parcalar:
            gruplar.setdefault(parcalar[0], []).append((h, parcalar[1:]))

    def gecer(anahtar):
        for k in kelimeler:
            if re.fullmatch(re.escape(anahtar) + r"[a-z]{0,5}", k) and not k.startswith("sacma"):
                return True
            if len(anahtar) >= 5 and len(k) >= 4 and difflib.SequenceMatcher(None, anahtar, k).ratio() >= 0.8:
                return True
        return False

    bulunan = []
    for anahtar, grup in gruplar.items():
        if gecer(anahtar):
            secilen = next((h for h, diger in grup if any(gecer(d) for d in diger)), grup[0][0])
            bulunan.append(secilen["id"])
    return bulunan


def _berber(s, berberler):
    """(berber id, kesin mi). 'Mehmet usta' kesindir; yalın 'Mehmet' müşterinin kendi adı da olabilir."""
    for b in berberler:
        ad = [k for k in sade(b["ad"]).split() if k not in ("usta", "abi", "bey", "hanim")]
        if not ad:
            continue
        m = re.search(rf"(\b\w+ )?\b{re.escape(ad[0])}(ye|ya|yi|den|dan|de|da|in|un|nin|nun|e|a|i|u)?\b"
                      r"( (usta|abi|bey|hanim)\w*)?", s)
        if m and (m[1] or "").strip() not in ("adim", "ismim", "ben", "benim"):
            return b["id"], bool(m[3])
    return None, False


NIYETLER = [
    ("iptal", r"\bip?tal|\biptl|\bvazgec|\bgelemi|\bgelemey|\bgelemem"),
    ("degistir", r"\bdegis|\bertele|\bkaydir"),
    ("randevularim", r"\brandevu(m|larim)\b.*\b(var|ne zaman|kacta|hangi|goster)|\brandevularim"),
    ("usta", r"\b(usta|berber|insan|yetkili|sahib)\w* ?(yla|ile|la)? ?(konus|gorus|bagla)|\bara(sin|yin) beni"),
    ("fiyat", r"\bfiyat|\bucret|\bne kadar|\bkac (para|tl|lira)|\bkaca\b(?! kadar)"),
    ("mesai", r"\bkacta (ac|kapa)|\bkaca kadar|\bcalisma saat|\bacik mi|\bhangi gunler"),
    ("baska", r"^baska\b|\bbaska (bir )?(saat|gun|zaman|vakit|yer)|\bdaha (gec|erken|fazla)|\bdiger saat|\bfarkli saat"),
    ("musaitlik", r"\bmusait|\bbos (saat|yer|vakit|zaman|var|mu)|\byer(iniz)? var|\bne zaman|\bbossun|\bhangi saat"),
    ("tesekkur", r"\btesekkur|\bsag ?ol|\beyvallah|\btsk"),
    ("randevu", r"\brand[ae]?vu|\brezervasyon|\bkestir|\btiras|\bgelmek ist|\bgelebilir"),
    ("selam", r"\b(merhaba|selam\w*|slm|mrb|iyi gunler|iyi aksamlar|gunaydin|kolay gelsin)\b"),
]


# Ad sorulunca yanıtta sık geçen ama ad olmayan sözler
_AD_DEGIL = set("""ad adi adim adina adiyla isim ismim ismi ismine soyad soyadim soyisim ben benim bana olarak diye evet hayir
tamam tamamdir olur merhaba selam selamlar yaz yazin yazar yazabilirsin yazabilirsiniz yazsin kaydet kaydedin kaydeder
kaydedebilirsin kaydedebilirsiniz lutfen sadece yalnizca telefon telefonum numara numaram no tel yok var sart gerek gerekli
gerekmiyor degil degilse simdi simdilik kalsin vermeyeyim vermiyim vermem vermicem istemiyorum ya yahu abi hocam usta kardesim
iste artik az once zaten dedim demistim soyledim randevu randevuyu saat icin bir bi de da ki mi ne bu su o hadi neyse galiba
herhalde belki pardon ay of sey tesekkurler sagol sagolun peki bos onayliyorum anlamadi basit boyle soyle yine ayni
gelicem gelecegim yani kisi kisilik cocuk oglum esim kizim ilk son sonra once abla hanim bey efendim kolay gelsin iyi gunler aksamlar tm tmm ok olcak olacak olsun lazim tabi tabii""".split())
_AD = r"([^\W\d_]{2,20}(?: [^\W\d_]{2,20}){0,2})"
_AD_KALIP = [re.compile(rf"\b(?:ad[ıi]m|[iİ]smim|[iİ]sim|[aA]d[ıi]?)\b\s*[:=-]?\s*(?:sadece |yaln[ıi]zca )?{_AD}", re.I),
             re.compile(rf"{_AD}\s+(?:ad[ıi]na|ismine|ad[ıi]yla|olarak|diye)\b", re.I)]
_BUYUK = r"([A-ZÇĞİÖŞÜ][a-zçğıöşü]+(?: [A-ZÇĞİÖŞÜ][a-zçğıöşü]+)?)"
_AD_BEN = re.compile(rf"\b[Bb]en {_BUYUK}\b|(?:^|[.,!?])\s*{_BUYUK} ben\s*(?:[.,!]|$)")


def _ad_sec(soz, sondan=False):
    """Aday sözden art arda gelen, ad olabilecek en çok üç kelime."""
    kelimeler = soz.split()
    uygun = [sade(k) not in _AD_DEGIL and not _gunluk_soz(k) for k in kelimeler]
    if sondan:  # "telefon yok Naz | olarak": kalıba bitişik olan ad sondadır
        i = len(kelimeler)
        while i and uygun[i - 1]:
            i -= 1
        sec = kelimeler[i:]
    else:
        n = next((i for i, u in enumerate(uygun) if not u), len(uygun))
        sec = kelimeler[:n]
    if sec and sec[0][0].isupper():  # "Ece galiba gözden": büyük harfle başlayanlar addır
        n = next((i for i, k in enumerate(sec) if not k[0].isupper()), len(sec))
        sec = sec[:n]
    elif sec and sondan:  # "peki Can | diye": sondaki büyük harfli sözler addır
        n = next((i for i, k in enumerate(sec) if k[0].isupper()), max(len(sec) - 2, 0))
        sec = sec[n:]
    return " ".join(sec[:3])


def _gunluk_soz(k):
    s = sade(k)
    return bool(_gun_no(s) is not None or s in AYLAR or s in SAYILAR
                or re.match(r"(sac|sakal|fon|tiras|kes|sabah|ogle|aksam|yarin|bugun|hafta|bucuk|ceyrek|gibi)", s))


def ad_bul(mesaj, soruldu=False):
    """Müşterinin mesajında söylediği adı; yoksa None. soruldu: bot az önce adını sordu."""
    metin = _TELEFON.sub(" , ", mesaj)
    metin = re.sub(r"\+?\d[\d ]{6,}", " , ", metin)
    for i, kalip in enumerate(_AD_KALIP):
        for m in kalip.finditer(metin):
            if ad := _ad_sec(m[1], sondan=i == 1):
                return ad
    if m := _AD_BEN.search(metin):
        if ad := _ad_sec(m[1] or m[2]):
            return ad
    if soruldu and not re.search(r"\bm[iu](yim|yiz|sin|siniz|sunuz)?\b", sade(mesaj)):  # "kart geçiyor mu" ad değildir
        for parca in re.split(r"[.,!?;:\n()]+|\.\.\.", metin):
            parca = parca.strip()
            if parca and len(parca.split()) <= 3 and not re.search(r"\d", parca) and _ad_sec(parca) == parca:
                return parca
    return None


def degil_sil(s):
    """'cumaya değil cumartesiye': değil'den önceki söz sayılmaz."""
    s = re.sub(r"\b\S+( (gibi|gun\w*|saat\w*))? yerine\b", " ", s)
    return re.sub(r"\b\S+( (gibi|gun\w*|saat\w*))? degil\b( de\b)?", " ", s)


_YAPAMAZ = (r"(?:yetise|cika|gele|varama|ugraya|ayrila|ula[s]a)m\w*|musait degil\w*|musait olma\w*|uygun degil\w*|"
            r"isim var|dersim var|calisiyorum|mesaim var")


def ters_cevir(s):
    """'sekizden önce yetişemem' aslında 'sekizden sonra' demektir; tersi de böyledir."""
    def degis(m):
        return m[1] + ("sonra" if m[2] == "once" else "once") + m[3]
    return re.sub(rf"(\S*\d\S* ?(?:den|dan|ten|tan)? |\w+[dt][ea]n )(once|sonra)((?: \w+){{0,3}} (?:{_YAPAMAZ}))", degis, s)


_GORELI = re.compile(r"\b(yarim|bir? bucuk|bir?|iki|uc|\d{1,3}) (saat|dakika|dk)\w* (?:daha )?(ileri|sonra|gec|once|erken|geri|one)"
                     r"\w*(?! kal)")


def goreli(s):
    """(dakika farkı, kalan metin): 'bir saat ileri' 60, 'yarım saat erken' -30"""
    m = _GORELI.search(s)
    if not m:
        return None, s
    sayi = {"yarim": 0.5, "bir bucuk": 1.5, "bi bucuk": 1.5, "bi": 1}.get(m[1]) or _sayi(m[1])
    dk = int(sayi * (60 if m[2] == "saat" else 1))
    return (dk if m[3] in ("ileri", "sonra", "gec") else -dk), s.replace(m[0], " ", 1)


_OLUMLU = re.compile(r"\b(evet|evt|ok|okey|tamam\w*|tmm|onayl\w+|aynen|olur|tabi\w*|dogru|uygun)\b")
_OLUMSUZ = re.compile(r"\b(hayir|vazgec\w*|olmaz|bosver|dursun|kalsin|dur|yok|gerek yok|istemi\w+)\b"
                      r"|\b(et|yap|yaz|ekle|sil|kapat|ac|kaydet)m[ea]((y[ie]n|yelim|yalim|sin|sana|sene)\w*)?\b")
_EYLEM = {"iptal": r"\b(et|edin\w*|edelim|ediver\w*|eder mis\w+|edebilirsin\w*|sil|silin|siliver|silebilirsin\w*)\b|^iptal( lutfen)?$",
          "ekle": r"\b(yaz|yazin|yazalim|yaziver\w*|yazar mis\w+|yazabilirsin\w*|ekle\w*|kaydet\w*|koy|yap)\b",
          "tasi": r"\b(al|alin|alalim|aliver\w*|alabilirsin\w*|tasi|tasiyalim|kaydir|ertele|degistir|yap)\b",
          "kapat": r"\b(kapat|kapatin|kapatalim|kapativer\w*|kapatabilirsin\w*|yap)\b",
          "gonder": r"\b(yap|gonder|bildir|ilet|isle|haber ver)\w*|^(yaz|kaydet|ekle)\w{0,6}$",
          "ac": r"\b(ac|acin|acalim|aciver\w*|acabilirsin\w*|yap)\b"}


def karar(metin, eylem):
    """Botun "... edeyim mi?" sorusunun yanıtı: True evet, False hayır, None belli değil.

    "İptal et", iptal sorulduğunda evet; başka bir iş sorulduğunda o işten vazgeçmektir.
    """
    s = sade(metin)
    if _OLUMSUZ.search(s) or (eylem != "iptal" and re.search(r"\biptal\b", s)):
        return False
    return True if _OLUMLU.search(s) or re.search(_EYLEM[eylem], s) else None


def anla(metin, hizmetler, bugun, gelecek_hafta=False, berberler=(), esnaf=False):
    """esnaf: "ikiden sonra müsait değilim" berberin ağzından kapatılacak saati anlatır, ters çevrilmez."""
    tel = _TELEFON.search(metin)
    s = sade(_TELEFON.sub(" ", metin))
    cocuk = cocuk_mu(s)
    s = re.sub(rf"\b(\d+|{_SAYI_SOZ}) yas(i|ini|ina|inda\w*)?\b", " ", s)  # "oğlum 2 yaşında" saat değildir
    tam = s
    s = re.sub(r"\b(musait|uygun) degil\w*", " ", s) if esnaf else s
    s = degil_sil(s) if esnaf else ters_cevir(degil_sil(s))
    olumsuz = s != tam and not s.strip()
    soru = re.sub(r"\b(olur|uygun|tamam|musait)\w* m[iu]\w*", " ", s)
    tarih, hafta, kalan = _tarih(s, bugun, gelecek_hafta)
    kisi = re.search(r"\b(\d+|iki|uc|dort|bes) ?kisi", s)
    fark, kalan = goreli(kalan)
    saat, aralik = _saat(kalan)
    berber, berber_kesin = _berber(s, berberler)
    return {
        "niyetler": [ad for ad, desen in NIYETLER if re.search(desen, s)],
        "hizmetler": cocuk_hizmeti(_hizmetler(s, hizmetler), hizmetler, cocuk),
        "cocuk": cocuk,
        "berber": berber,
        "berber_kesin": berber_kesin,
        "ekle": bool(re.search(r"\b(bi|bir) ?de\b|\bekle|\bayrica|\byaninda", s)),
        "tarih": tarih.isoformat() if tarih else None,
        "acik_tarih": bool(tarih and re.search(r"\b" + _SAYI_SOZ + " ?" + AY_SOZ, s)),
        "gelecek_hafta": hafta,
        "saat": saat,
        "aralik": aralik,
        "goreli": fark,
        "ilk": bool(re.search(r"\b(ilk\w*|en erken|fark ?etmez|birincisi|hangisi olursa)\b", s)),
        "onay": bool(re.search(r"\b(evet|evt|olur|tamam\w*|tmm|tmam|onayl\w+|aynen|uygun\w*|tabi\w*|olsun|ok|okey|"
                               r"dogru|kabul)\b", soru)),
        "red": olumsuz or bool(re.search(r"\b(hayir|yok|olmaz|istemi\w+|uymaz|uymuyor)\b", s)),
        "kisi": (int(kisi[1]) if kisi[1].isdigit() else SAYILAR[kisi[1]]) if kisi else 1,
        "telefon": "0" + "".join(tel.groups()) if tel else None,
    }
