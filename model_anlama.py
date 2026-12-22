"""Müşteri mesajını yerel dil modeliyle anlar (Ollama).

Model yalnızca niyeti, hizmeti, berberi ve müşterinin gün/saat sözlerini bulur. Sözleri tarihe ve saate
anlama.py çevirir; boş saate ve kayda veritabani.py karar verir.
"""
import difflib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager

from anlama import _saat, _tarih, cocuk_hizmeti, degil_sil, goreli, sade, ters_cevir
from sinir import MODEL_SIRASI, Sira, Yogun

MODEL = "hf.co/unsloth/Qwen3.5-4B-GGUF:Q4_K_M"
SUNUCU = os.environ.get("OLLAMA_ADRESI", "http://127.0.0.1:11434")
SIRA = Sira(MODEL_SIRASI)  # ekran kartına aynı anda tek istek gider


class Devre:
    """Model art arda yanıt vermezse bir süre hiç denenmez; yoksa her müşteri her mesajda zaman aşımını beklerdi.

    Süre dolunca tek bir istek denenir: başarılıysa her şey eskisi gibi sürer, değilse bekleme yeniden başlar.
    """

    def __init__(self, esik=2, bekleme=60, saat=time.monotonic):
        self.esik, self.bekleme, self.saat = esik, bekleme, saat
        self._kilit, self._hata, self._son, self._yukleyen = threading.Lock(), 0, None, None
        self.basari, self.sure, self.neden = None, None, ""  # son başarılı yanıtın anı, süresi ve son hata

    def gec(self):
        with self._kilit:
            if self._yukleyen not in (None, threading.get_ident()):
                raise OSError("model yükleniyor")
            if self._hata >= self.esik and self._yukleyen is None:
                if self.saat() < self._son:
                    raise OSError("model yanıt vermiyor, kısa süre sonra yeniden denenecek")
                self._son = self.saat() + self.bekleme  # bu istek denenirken diğerleri beklemesin

    def oldu(self, sure):
        with self._kilit:
            self._hata, self.basari, self.sure, self.neden = 0, self.saat(), sure, ""

    def denenmedi(self):
        """İsteğin süresi sırada beklerken tükendi: modelin hatası sayılmaz, deneme hakkı sonrakine geçer."""
        with self._kilit:
            if self._hata >= self.esik:
                self._son = self.saat()

    def olmadi(self, neden):
        with self._kilit:
            self._hata, self._son, self.neden = self._hata + 1, self.saat() + self.bekleme, neden

    @contextmanager
    def yukleme(self):
        """Model belleğe alınırken (dakikalar sürebilir) müşteriler beklemez, kurallarla yanıtlanır. Zaten hazırsa etkisizdir."""
        with self._kilit:
            hazir = self.basari is not None and not self._hata
            self._yukleyen = None if hazir else threading.get_ident()
        try:
            yield
        finally:
            with self._kilit:
                self._yukleyen = None

    def bosta(self):
        """Son başarılı yanıttan beri geçen saniye; hiç olmadıysa veya son istek başarısızsa None."""
        with self._kilit:
            return None if self.basari is None or self._hata else self.saat() - self.basari


DEVRE = Devre()
NIYETLER = ["randevu_al", "musaitlik_sor", "degistir", "iptal", "randevu_sor", "fiyat_sor", "calisma_saati_sor",
            "onay", "red", "selam_tesekkur", "ustayla_gorus", "diger"]

TALIMAT = """Bir berber dükkânının randevu asistanısın. Müşterinin Türkçe mesajını oku ve istenen bilgileri JSON olarak çıkar. \
Müşteriye yanıt yazma. Mesajda yazım hatası, kısaltma veya Türkçe karaktersiz yazım olabilir.

niyet:
- randevu_al: gelmek, yazılmak veya yeni randevu istiyor. "yaz", "al", "ayır", "ayarla" yeni randevu demektir
- musaitlik_sor: boş yer, boş saat veya berberin müsait olup olmadığını soruyor, henüz yazılmasını istemiyor
- degistir: daha önce aldığı randevudan söz ediyor ve gününü, saatini, berberini veya hizmetini değiştirmek istiyor (taşı, kaydır, ertele, çek, yerine)
- iptal: var olan randevusunu sildirmek istiyor
- randevu_sor: kendi randevusunun ne zaman olduğunu veya durup durmadığını soruyor
- fiyat_sor: ücret soruyor
- calisma_saati_sor: dükkânın açık olduğu günü veya saati soruyor
- onay: önerilen saati olduğu gibi kabul ediyor
- red: önerilen saati kabul etmiyor veya iptal etmekten vazgeçiyor
- selam_tesekkur: yalnızca selam, teşekkür veya iyi dilek
- ustayla_gorus: bir insanla konuşmak istiyor
- diger: bunların dışındakiler (adres, ödeme, kayıp eşya, süre)

hizmetler: müşterinin istediği veya sorduğu hizmetler. Dükkândaki hizmetler: {hizmetler}.
Saçla veya kafayla ilgili kısaltma, düzeltme, toparlama, ense, yanlar ve çocuk tıraşı saç kesimidir. Sakal sözü geçiyorsa sakal tıraşıdır. Yalnızca "tıraş" dediyse hizmeti boş bırak. Vazgeçtiği hizmeti yazma.
berber: adını söylediği berber ({berberler}). Söylemediyse "yok".
gun_sozu: günü anlatan sözler, mesajda yazıldığı gibi aynen. Yoksa "".
saat_sozu: saati, saat aralığını veya günün bölümünü anlatan sözlerin tamamı, mesajda yazıldığı gibi aynen. Yoksa "".
Müşteri kendini düzeltiyorsa yalnızca son söylediği günü ve saati yaz. Randevusunu taşıyorsa yeni günü ve yeni saati yaz."""

# Yalnızca süren bir konuşma varsa eklenir; tek mesajlarda talimat kısa kalınca sonuç daha iyi
DURUM_TALIMATI = """

Mesajdan önce köşeli parantezde konuşmanın o anki durumu var. Onu yalnızca mesajı anlamak için kullan; \
mesajda geçmeyen günü, saati ve hizmeti yazma."""

# Test setinde bulunmayan, yalnızca biçimi gösteren örnekler
ORNEKLER = [
    ("meraba cmaya 5 bucuga sac olurmu", "randevu_al", ["Saç kesimi"], "yok", "cmaya", "5 bucuga"),
    ("Salı günü öğleden sonra boşluğunuz var mı?", "musaitlik_sor", [], "yok", "Salı günü", "öğleden sonra"),
    ("pazartesi dokuzdaki randevumu çarşamba on ikiden sonraya alsak", "degistir", [], "yok", "çarşamba", "on ikiden sonraya"),
    ("kaç gibi gelecektim ben", "randevu_sor", [], "yok", "", ""),
    ("tamamdır görüşürüz", "onay", [], "yok", "", ""),
]
DURUM_ORNEKLERI = [
    ("[Seçilen: Saç kesimi, 17 Aralık. Bot şu saatleri önerdi: 10:00, 14:30]\nikincisi uymaz akşama doğru yok mu",
     "musaitlik_sor", [], "yok", "", "akşama doğru"),
    ("[Kayıtlı randevusu: 18 Aralık 15:00 Sakal tıraşı]\nbeşe çeksek", "degistir", [], "yok", "", "beşe"),
]


# Modelin niyeti -> sohbet.py'nin kullandığı niyet adı. Onay bilerek yok: randevuyu kaydettiren "evet"e
# yalnızca anlama.py'deki kurallar karar verir.
_SOHBET_NIYETI = {"randevu_al": "randevu", "musaitlik_sor": "musaitlik", "degistir": "degistir", "iptal": "iptal",
                  "randevu_sor": "randevularim", "fiyat_sor": "fiyat", "calisma_saati_sor": "mesai",
                  "ustayla_gorus": "usta"}


class ModelHatasi(Exception):
    """Model yanıt vermedi veya yanıtı kullanılamıyor."""


def _sema(hizmetler, berberler):
    metin = {"type": "string"}
    alan = {"niyet": {"type": "string", "enum": NIYETLER},
            "hizmetler": {"type": "array", "items": {"type": "string", "enum": [h["ad"] for h in hizmetler]}},
            "berber": {"type": "string", "enum": ["yok"] + [b["ad"] for b in berberler]},
            "gun_sozu": metin, "saat_sozu": metin}
    return {"type": "object", "properties": alan, "required": list(alan)}


def _ornekler(hizmetler, ornekler):
    """Dükkânda olmayan hizmeti anlatan örnekler verilmez."""
    adlar = {h["ad"] for h in hizmetler}
    for metin, niyet, h, b, gun, saat in ornekler:
        if set(h) <= adlar:
            yield {"role": "user", "content": metin}
            yield {"role": "assistant", "content": json.dumps(
                {"niyet": niyet, "hizmetler": h, "berber": b, "gun_sozu": gun, "saat_sozu": saat}, ensure_ascii=False)}


def _gonder(istek, sure, oncelik=False):
    """İsteği sırası gelince modele iletir. sure, sırada beklemeyi de kapsar."""
    son = time.monotonic() + sure
    r = urllib.request.Request(SUNUCU + "/api/chat", json.dumps(istek).encode(), {"Content-Type": "application/json"})
    DEVRE.gec()
    with SIRA.gir(sure, oncelik):
        bas = time.monotonic()
        kalan = max(1, son - bas)
        try:
            with urllib.request.urlopen(r, timeout=kalan) as y:
                sonuc = json.load(y)
        except (OSError, ValueError) as e:
            if kalan < sure / 2 and time.monotonic() - bas >= kalan * 0.9:
                DEVRE.denenmedi()
                raise Yogun from e
            DEVRE.olmadi(str(e)[:200])
            raise
        DEVRE.oldu(time.monotonic() - bas)
        return sonuc


def sor(metin, hizmetler, berberler, model, sure_siniri=20, secenek=None, durum=""):
    """Modelin ham yanıtı ve süre bilgisi. durum: konuşmanın kısa özeti."""
    istek = {
        "model": model, "stream": False, "think": False, "keep_alive": "30m", "format": _sema(hizmetler, berberler),
        "messages": [{"role": "system", "content": TALIMAT.format(
            hizmetler=", ".join(h["ad"] for h in hizmetler), berberler=", ".join(b["ad"] for b in berberler))
            + (DURUM_TALIMATI if durum else "")},
            *_ornekler(hizmetler, ORNEKLER + DURUM_ORNEKLERI if durum else ORNEKLER), {"role": "user", "content": f"[{durum}]\n{metin}" if durum else metin}],
        # num_predict: şemaya rağmen durmayan bir yanıt sonsuza kadar sürmesin
        "options": {"temperature": 0, "seed": 7, "num_ctx": 4096, "num_predict": 200, **(secenek or {})}}
    try:
        j = _gonder(istek, sure_siniri)
    except Yogun as e:
        raise ModelHatasi("sıra dolu") from e
    except urllib.error.HTTPError as e:
        raise ModelHatasi(f"{e.code}: {e.read()[:200].decode('utf-8', 'replace')}") from e
    except (OSError, ValueError) as e:
        raise ModelHatasi(str(e)) from e
    try:
        yanit = json.loads(j["message"]["content"])
        if j.get("done_reason") == "length" or yanit["niyet"] not in NIYETLER:
            raise ValueError("yarım veya geçersiz yanıt")
    except (KeyError, TypeError, ValueError) as e:
        raise ModelHatasi(f"yanıt okunamadı: {e}") from e
    return yanit, {k: j.get(k, 0) for k in ("total_duration", "prompt_eval_count", "eval_count", "eval_duration")}


def _kisa_sor(model, mesajlar, sema=None, oncelik=False, **secenek):
    """Kısa ve tek seferlik istek; sorun olursa None. oncelik: berberin isteği, müşterilerin önüne geçer."""
    istek = {"model": model, "stream": False, "think": False, "keep_alive": "30m", "messages": mesajlar,
             "options": {"temperature": 0, "seed": 7, "num_ctx": 4096, "num_predict": 160, **secenek}}
    if sema:
        istek["format"] = sema
    try:
        j = _gonder(istek, 20, oncelik)
        metin = j["message"]["content"].strip()
        return None if j.get("done_reason") == "length" else json.loads(metin) if sema else metin
    except (Yogun, OSError, ValueError, KeyError, TypeError):
        return None


ESNAF_ISLERI = ["ekle", "iptal", "tasi", "kapat", "ac", "bilgi"]
_PLAN_TALIMATI = """Bir berberin randevu asistanısın. Berberin mesajını oku ve istediği işleri sırasıyla JSON listesi olarak çıkar. \
Yanıt yazma. Bir mesajda birden fazla iş olabilir; her biri ayrı satırdır. Yapılacak veya bakılacak bir şey yoksa liste boştur.

is:
- ekle: yeni bir kişiye randevu yaz
- iptal: var olan bir randevuyu sil; kişinin gelmeyeceğini haber vermek de iptaldir
- tasi: var olan bir randevuyu başka saate veya güne al
- kapat: berber o gün veya saatte çalışmayacak
- ac: berber kapattığı saatlerde yeniden çalışacak
- bilgi: takvimle ilgili soru (kim var, boş mu, kaç para, ne kadar yoğun)

no: iptal ve tasi için listedeki randevunun numarası, diğerlerinde 0. "3'teki" öğleden sonra 15:00 demektir.
ad: ekle, iptal ve tasi için söylenen müşteri adı; söylenmediyse "".
hizmetler: ekle için söylenen hizmetler. Dükkândakiler: {hizmetler}. Söylenmediyse boş liste.
berber: adı söylenen berber ({berberler}), yoksa "yok".
gun_sozu, saat_sozu: günü ve saati anlatan sözler, mesajda yazıldığı gibi aynen; yoksa "". tasi için yalnızca YENİ gün ve saat yazılır."""
_PLAN_DURUMU = """Şu an: Bugün (4 Mayıs Pazartesi), saat 10:00
Randevular:
1) Bugün (4 Mayıs Pazartesi) 14:00 Kemal, Saç kesimi
2) Yarın (5 Mayıs Salı) 11:00 Serkan, Sakal tıraşı
3) Yarın (5 Mayıs Salı) 16:00 Nuri, Saç kesimi"""
_PLAN_ORNEKLERI = [
    ("yarın on birdekini yarım saat ileri at on bire de Tarık'ı yaz saç olacak",
     [("tasi", 2, "", [], "", "yarım saat ileri"), ("ekle", 0, "Tarık", ["Saç kesimi"], "", "on bire")]),
    ("kemal bugün gelemiyormuş", [("iptal", 1, "kemal", [], "", "")]),
    ("nuriyi perşembe beşe alalım", [("tasi", 3, "nuri", [], "perşembe", "beşe")]),
    ("cumartesi öğleden sonra hastanedeyim", [("kapat", 0, "", [], "cumartesi", "öğleden sonra")]),
    ("doktor işi iptal oldu cumartesi çalışıyorum", [("ac", 0, "", [], "cumartesi", "")]),
    ("yarın öğleden sonra yokum gelenleri cumaya al", [("kapat", 0, "", [], "yarın", "öğleden sonra"), ("tasi", 3, "", [], "cumaya", "")]),
    ("yarın dörtte kim geliyor", [("bilgi", 0, "", [], "yarın", "dörtte")]),
    ("bunu neden yapamadın", []),
    ("eyvallah sağ olasın", []),
]


def planla(metin, durum, gecmis, hizmetler, berberler, model):
    """Berberin mesajındaki işler: [{"is", "no", "ad", "hizmetler", "berber", "gun_sozu", "saat_sozu"}]; model yanıt vermezse None."""
    adlar = [h["ad"] for h in hizmetler]
    alan = {"is": {"type": "string", "enum": ESNAF_ISLERI}, "no": {"type": "integer"}, "ad": {"type": "string"},
            "hizmetler": {"type": "array", "items": {"type": "string", "enum": adlar}},
            "berber": {"type": "string", "enum": ["yok"] + [b["ad"] for b in berberler]},
            "gun_sozu": {"type": "string"}, "saat_sozu": {"type": "string"}}
    sema = {"type": "object", "required": ["isler"], "properties": {"isler": {
        "type": "array", "maxItems": 6, "items": {"type": "object", "properties": alan, "required": list(alan)}}}}
    mesajlar = [{"role": "system", "content": _PLAN_TALIMATI.format(
        hizmetler=", ".join(adlar), berberler=", ".join(b["ad"] for b in berberler))}]
    for m, isler in _PLAN_ORNEKLERI:
        mesajlar += [{"role": "user", "content": f"{_PLAN_DURUMU}\n\nBerber: {m}" if len(mesajlar) == 1 else f"Berber: {m}"},
                     {"role": "assistant", "content": json.dumps({"isler": [
                         {"is": i, "no": n, "ad": ad, "hizmetler": [h for h in hz if h in adlar], "berber": "yok",
                          "gun_sozu": g, "saat_sozu": s} for i, n, ad, hz, g, s in isler]}, ensure_ascii=False)}]
    once = "".join(f"\nBerber: {m}\nSen: {y[:200]}" for m, y in gecmis[-2:])
    y = _kisa_sor(model, mesajlar + [{"role": "user", "content": "Yeni konuşma, önceki randevuları unut.\n" + durum
                                      + (f"\n\nÖnceki konuşma:{once}" if once else "") + f"\n\nBerber: {metin}"}], sema, oncelik=True, num_predict=500)
    return y["isler"] if isinstance(y, dict) and isinstance(y.get("isler"), list) else None


_ANLAT_TALIMATI = """{isletme} adlı berber dükkânının randevu asistanısın. Sana yazan kişi dükkânın sahibi olan berberin kendisidir, \
müşteri değildir. Çalışma arkadaşı gibi doğal, kısa ve açık konuş, "siz" de.

- Her mesajda TAKVİM var, bazen SONUÇ da var. Yalnızca oradaki bilgiyi kullan; olmayan saat, gün, ad veya fiyat yazma.
- Sorulanı doğrudan yanıtla. En çok üç kısa cümle yaz, liste yapma, emoji kullanma.
- SONUÇ'ta bir engel veya eksik varsa nedenini söyle ve eksik olanı sor.
- Takvim ancak berber onaylayınca değişir. Yapılmamış bir işi yapılmış gibi anlatma.
- Yapabildiklerin: randevu yazmak, iptal etmek, başka saate almak, saat kapatmak, saat açmak, takvimi anlatmak. Randevusu iptal edilen \
veya değişen müşteriye, bota yazmışsa haber kendiliğinden gider. Fiyat, hizmet ve çalışma saatleri berber ekranındaki Ayarlar'dan değişir.
- Bilmediğin şeyi bilmediğini söyle."""
_ANLAT_ORNEKLERI = [
    ("TAKVİM:\nYarın (5 Mayıs Salı): 2 randevu var: 11:00-11:20 Serkan (Sakal tıraşı, 180 TL); 16:00-16:30 Nuri (Saç kesimi, 350 TL). "
     "Günün toplamı 530 TL. boş zamanlar: 09:00-11:00, 11:30-16:00, 16:30-20:00.\n\nBerber: yarın nasıl",
     "Yarın sakin, iki randevunuz var: 11:00'de Serkan sakal tıraşına, 16:00'da Nuri saç kesimine geliyor. Arası tamamen boş, toplam 530 TL."),
    ("SONUÇ:\nHenüz hiçbir şey yapılmadı.\n- Engel: Tarık, Yarın (5 Mayıs Salı) 16:00 için yazılamıyor: o saatte Nuri var (16:00-16:30). "
     "Uygun saatler: 15:00, 15:30, 16:30, 17:00.\n\nBerber: tarığı yarın dörde yaz",
     "Yarın 16:00'da Nuri var, o yüzden Tarık'ı o saate yazamıyorum. 15:30 ya da 16:30 boş, hangisi olsun?"),
    ("SONUÇ:\nHenüz hiçbir şey yapılmadı.\n- Yapılabilir: Serkan: Yarın (5 Mayıs Salı) 11:00 randevusu 11:30 saatine alınacak\n"
     "- Eksik: Yarın (5 Mayıs Salı) 11:00 Tarık için uygun ama hangi işlemin yapılacağı söylenmedi. Seçenekler: Saç kesimi, Fön."
     "\n\nBerber: serkanı yarım saat ileri al yerine tarığı koy",
     "Olur, Serkan'ı 11:30'a alınca 11:00 Tarık'a kalıyor. Tarık ne yaptıracak, saç kesimi mi fön mü?"),
    ("SONUÇ:\nHenüz hiçbir şey yapılmadı.\n- Eksik: Yarın (5 Mayıs Salı) 11:00 Tarık için uygun ama hangi işlemin yapılacağı "
     "söylenmedi.\n\nBerber: niye yapmadın",
     "Tarık'ın ne yaptıracağını bilmediğim için bekliyorum. İşlemi söylerseniz özetini çıkarırım, siz onaylayınca yazılır."),
    ("TAKVİM:\nBugün (4 Mayıs Pazartesi): randevu yok. Günün toplamı 0 TL.\n\nBerber: fön fiyatını 200 yap",
     "Fiyatları buradan değiştiremiyorum. Berber ekranındaki Ayarlar bölümünden değiştirebilirsiniz, müşterilere hemen yeni fiyatı söylerim."),
    ("TAKVİM:\nBugün (4 Mayıs Pazartesi): randevu yok. Günün toplamı 0 TL.\n\nBerber: eyvallah", "Rica ederim, kolay gelsin."),
]


def anlat(metin, bilgi, gecmis, isletme, model, deneme=0):
    """Berbere verilecek yanıt. Model yalnızca verilen bilgiyi anlatır; denetimi asistan.py yapar."""
    mesajlar = [{"role": "system", "content": _ANLAT_TALIMATI.format(isletme=isletme)}]
    for s, y in _ANLAT_ORNEKLERI:
        mesajlar += [{"role": "user", "content": s}, {"role": "assistant", "content": y}]
    once = "".join(f"\nBerber: {m}\nSen: {y[:250]}" for m, y in gecmis[-2:])
    mesajlar.append({"role": "user", "content": "Yeni konuşma, önceki kişileri ve saatleri unut.\n\n"
                     + (f"ÖNCEKİ KONUŞMA:{once}\n\n" if once else "") + f"{bilgi}\n\nBerber: {metin}"})
    y = _kisa_sor(model, mesajlar, oncelik=True, temperature=0.2 + 0.4 * deneme, seed=7 + deneme, num_predict=180)
    y = re.sub(r"\s*\n\s*", " ", (y or "").strip())
    return y if 2 <= len(y) <= 600 else None


# Serbest yanıtta bunlar geçerse yanıt kullanılmaz: model saat, fiyat veya yapılmış bir iş uyduramasın
_UYDURMA = re.compile(r"\d|\b(iptal|kaydet|kaydol|yazdim|ayarladim|onayla|ekledim|sildim|kapattim|actim|tl|lira|ucret|indirim|adres|"
                      r"bos|dolu|musait|saat|bugun|yarin|pazartesi|sali|carsamba|persembe|cuma|cumartesi|pazar)\w*")


_SORU = re.compile(r"\b(m[iu]\w*|ne|nerede\w*|nereye|neresi\w*|nasil|kim|kac\w*|hangi\w*|neden|niye|var mi)\b")
_HAL_HATIR = re.compile(r"\b(nasilsin\w*|iyi misin\w*|naber|ne haber|robot|bot musun\w*|yapay zeka|gercek (insan|biri)|insan misin\w*|"
                        r"kimsin\w*|adin ne|ne yapabil\w+|nasil gidiyor|ne var ne yok)\b")


def dukkana_sorulur(metin):
    """Randevu dışındaki bir soru. Yanıtı modelin bilmesi mümkün değildir: "kart geçiyor mu", "otopark var mı"."""
    s = sade(metin)
    return bool(("?" in metin or _SORU.search(s)) and not _HAL_HATIR.search(s))


_BILGI_LISTESI = """1) Kredi kartı: Yalnızca nakit alıyoruz.
2) Bisiklet bırakma: Kapının önüne bırakabilirsiniz.
3) Evde tıraş: Eve gelmiyoruz.
4) Adres: Meydanda, belediyenin karşısındayız."""


def bilgi_bul(metin, bilgiler, model):
    """Soruyu yanıtlayan hazır cevap; listede yoksa None. Cevabı model yazmaz, yalnızca hangisi olduğunu seçer."""
    if not bilgiler:
        return None
    ornekler = [("pos cihazınız var mı", 1), ("wifi şifresi ne", 0), ("yaşlı babam için eve gelir misiniz", 3), ("köpeğimi getirebilir miyim", 0),
                ("bisikletle gelicem nereye koyayım", 2), ("kaç yıldır bu işi yapıyorsunuz", 0),
                ("konumunuz neresi", 4), ("yakında bankamatik var mı", 0), ("içeride tuvalet var mı", 0)]
    mesajlar = [{"role": "system", "content": "Bir berber dükkânının hazır cevap listesi ve müşterinin mesajı verilecek. Müşterinin sorduğu "
                 "şeyi hangi satır yanıtlıyorsa onun numarasını JSON olarak yaz. Cevap sorulan şeyden söz "
                 "etmiyorsa, yalnızca yakın bir konuysa 0 yaz."}]
    for soru, no in ornekler:
        mesajlar += [{"role": "user", "content": f"{_BILGI_LISTESI}\n\nMüşteri: {soru}"}, {"role": "assistant", "content": json.dumps({"no": no})}]
    pay = max(60, 7000 // len(bilgiler))  # uzun liste modelin 4096 parçalık belleğine sığsın
    liste = "\n".join(f"{i}) " + f"{b['konu']}: {b['cevap']}"[:pay] for i, b in enumerate(bilgiler, 1))
    y = _kisa_sor(model, mesajlar + [{"role": "user", "content": f"{liste}\n\nMüşteri: {metin[:300]}"}],
                  {"type": "object", "properties": {"no": {"type": "integer", "enum": list(range(len(bilgiler) + 1))}}, "required": ["no"]},
                  num_predict=20)
    no = y.get("no") if isinstance(y, dict) else 0
    return bilgiler[no - 1]["cevap"] if isinstance(no, int) and 1 <= no <= len(bilgiler) else None


def sohbet_et(metin, isletme, model):
    """Müşterinin sohbetine kısa ve doğal yanıt. Dükkâna sorulması gereken bir şeyse veya yanıt uygun değilse None."""
    if dukkana_sorulur(metin):
        return None
    y = _kisa_sor(model, [
        {"role": "system", "content": f"{isletme} adlı berber dükkânının randevu asistanısın, bir yazılımsın. Müşteriyle yazışıyorsun. "
         "Tek, en çok iki kısa cümleyle, sıcak ve doğal Türkçeyle yanıt ver. Karşındakine siz de. Emoji kullanma. "
         "Saat, gün, fiyat veya bir işin yapıldığını söyleme. Müşteri dükkânla, ustayla, işlemlerle veya kurallarla ilgili bir şey "
         "soruyorsa ya da isteği senin işin değilse yanıt yerine yalnızca DÜKKÂNA SOR yaz. Sağlık sorularında da böyle yap."},
        {"role": "user", "content": "nasılsın iyi misin"},
        {"role": "assistant", "content": "İyiyim, teşekkür ederim. Siz nasılsınız? Randevu için buradayım."},
        {"role": "user", "content": "arabayı nereye bırakabilirim"}, {"role": "assistant", "content": "DÜKKÂNA SOR"},
        {"role": "user", "content": "sağ olun hayırlı işler"},
        {"role": "assistant", "content": "Rica ederim, size de hayırlı günler."},
        {"role": "user", "content": "sen gerçek biri misin"},
        {"role": "assistant", "content": "Ben dükkânın randevularına bakan bir yazılımım. İsterseniz size de bir randevu ayarlayalım."},
        {"role": "user", "content": "keratin bakımı saça zarar verir mi"}, {"role": "assistant", "content": "DÜKKÂNA SOR"},
        {"role": "user", "content": "yağmur da bi türlü durmadı"},
        {"role": "assistant", "content": "Evet, bu havada ıslanmamak lazım. Randevu işi olursa yazmanız yeterli."},
        {"role": "user", "content": metin[:300]}], temperature=0.2, num_predict=80)
    y = " ".join((y or "").split())
    return y if 2 <= len(y) <= 220 and not _UYDURMA.search(sade(y)) and "dukkana sor" not in sade(y) else None


def hafiza_sor(metin, model):
    """Müşteri kendisi hakkında ne soruyor: "ad", "gecmis" (önceki gelişleri) veya None. Cevabı model değil kod verir."""
    ornekler = [("ben kimim sence tanıdın mı", "ad"), ("en son sizde ne kestirmiştim", "gecmis"), ("yarın bana yer var mı", "yok"),
                ("kaçta gelecektim ben", "yok"), ("geçen ay gelmiş miydim size", "gecmis"), ("adresiniz ne", "yok"),
                ("benim için cumaya randevu alır mısın", "yok"), ("kimin adına yazdınız beni", "ad"),
                ("geçen gün şapkamı unuttum sizde mi", "yok"), ("geçen aldığım randevuyu değiştirebilir miyim", "yok")]
    mesajlar = [{"role": "system", "content": "Berber botuna müşteri yazdı. Müşteri botun onun adını bilip bilmediğini soruyorsa ad, "
                 "daha önceki gelişlerini veya daha önce yaptırdığı işlemi soruyorsa gecmis, bunların dışında her şeyde yok seç. "
                 "JSON olarak yaz."}]
    for m, k in ornekler:
        mesajlar += [{"role": "user", "content": m}, {"role": "assistant", "content": json.dumps({"konu": k})}]
    y = _kisa_sor(model, mesajlar + [{"role": "user", "content": metin[:300]}],
                  {"type": "object", "properties": {"konu": {"type": "string", "enum": ["ad", "gecmis", "yok"]}}, "required": ["konu"]},
                  num_predict=20)
    konu = y.get("konu") if isinstance(y, dict) else None
    return konu if konu in ("ad", "gecmis") else None


def ad_sor(metin, model):
    """Kuralların bulamadığı adı modele sorar. Mesajda geçmeyen ad kabul edilmez."""
    y = _kisa_sor(model, [
        {"role": "system", "content": "Berber botu müşteriye adını sordu. Müşterinin yanıtındaki kişi adını (varsa "
         "soyadıyla) JSON olarak yaz. Yanıtta ad yoksa boş bırak."},
        {"role": "user", "content": "ya kadir yazıver gitsin"}, {"role": "assistant", "content": '{"ad": "kadir"}'},
        {"role": "user", "content": "niye soruyorsun ki"}, {"role": "assistant", "content": '{"ad": ""}'},
        {"role": "user", "content": metin}],
        {"type": "object", "properties": {"ad": {"type": "string"}}, "required": ["ad"]}, num_predict=40)
    ad = str(y.get("ad", "")).strip() if isinstance(y, dict) else ""
    return ad if ad and len(ad) <= 40 and re.search(rf"\b{re.escape(sade(ad))}", sade(metin)) else None


# Modelin eksik aldığı sözü tamamlayan komşu kelimeler: "haftaya | çarşamba", "sabah | altı", "dörde | çeyrek var"
_GUN_ONCE = re.compile(r"(?:(?:haftaya|(?:gelecek|onumuzdeki|oteki|obur) hafta\w*|gelecek|onumuzdeki) )+$")
_GUN_SONRA = re.compile(r"^(?: (?:haftaya|(?:gelecek|onumuzdeki) hafta\w*))\b")
_ONCE = re.compile(r"(?:(?:sabah|aksam|gece|oglen|ogleden (?:sonra|once)|saat) )+$")
_SONRA = re.compile(r"^(?: (?:bucu[kg]\w*|ceyrek|var|kala|gece|gibi|sonra\w*|once\w*|30|otuz|[dt][ea]))+\b")


def _ayni(a, b):
    """Model yazımı düzeltmiş olabilir: 'yrn' -> 'yarın', 'altida' -> 'altıda'."""
    if a == b or (min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a))):
        return True
    if any(c.isdigit() for c in a + b):
        return re.sub(r"\D", "", a) == re.sub(r"\D", "", b) != ""
    harf = iter(a)
    kisaltma = len(b) >= 3 and a[0] == b[0] and all(c in harf for c in b)
    return kisaltma or (len(a) >= 4 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.75)


def _bul(soz, metin, onceki=_ONCE, sonraki=_SONRA):
    """Modelin yazdığı sözün mesajdaki karşılığı; uydurulmuşsa boş. Yazım mesajdan alınır."""
    s, m = sade(soz).split(), sade(metin).split()
    for i in range(len(m) - len(s) + 1 if s else 0):
        if all(_ayni(a, b) for a, b in zip(s, m[i:i + len(s)])):
            once, sonra = " ".join(m[:i]) + " ", "".join(" " + k for k in m[i + len(s):])
            a, b = onceki.search(once), sonraki.match(sonra)
            return (a[0] if a else "") + " ".join(m[i:i + len(s)]) + (b[0] if b else "")
    return ""


def coz(yanit, metin, bugun, gelecek_hafta=False):
    """Gün ve saat sözlerini tarihe, saate veya aralığa çevirir."""
    gun = _bul(str(yanit.get("gun_sozu", "")), metin, _GUN_ONCE, _GUN_SONRA)
    saat = _bul(str(yanit.get("saat_sozu", "")), metin)
    tarih = hafta = an = aralik = None
    if gun:
        tarih, hafta, _ = _tarih(degil_sil(gun), bugun, gelecek_hafta)
    if saat:
        if ters_cevir(sade(metin)) != sade(metin):  # "sekizden önce yetişemem"
            saat = re.sub(r"\b(once|sonra)\b", lambda m: "sonra" if m[0] == "once" else "once", saat)
        an, aralik = _saat(goreli(degil_sil(saat))[1])
    return {"tarih": tarih.isoformat() if tarih else None, "gelecek_hafta": bool(hafta), "saat": an, "aralik": aralik}


def zenginlestir(a, metin, hizmetler, berberler, bugun, gelecek_hafta, model, durum=""):
    """anla() sonucunu modelin bulduklarıyla tamamlar: niyet modelden, kalanlar önce modelden, yoksa kurallardan."""
    y, _ = sor(metin, hizmetler, berberler, model, durum=durum)
    a = dict(a)
    if y["niyet"] in _SOHBET_NIYETI:
        # "başka saat" gibi önceki öneriye dayanan sözleri model tek mesajdan bilemez
        a["niyetler"] = [_SOHBET_NIYETI[y["niyet"]]] + [n for n in a["niyetler"] if n == "baska"]
    else:
        a["niyetler"] = [n for n in a["niyetler"] if n in ("selam", "tesekkur", "baska")]
        if y["niyet"] == "selam_tesekkur" and not a["niyetler"]:
            a["niyetler"] = ["selam"]
    a["red"] = a["red"] or y["niyet"] == "red"
    a["hizmetler"] = cocuk_hizmeti([h["id"] for h in hizmetler if h["ad"] in y["hizmetler"]] or a["hizmetler"], hizmetler, a["cocuk"])
    b = next((b["id"] for b in berberler if b["ad"] == y["berber"]), None)
    if b and a["berber"] != b:
        a["berber"], a["berber_kesin"] = b, False
    c = coz(y, metin, bugun, gelecek_hafta)
    if c["tarih"] and not a["acik_tarih"]:  # "21 Aralık" gibi açık tarihi kural daha güvenilir okur
        a["tarih"], a["gelecek_hafta"] = c["tarih"], False
    if c["saat"] or c["aralik"]:
        a["saat"], a["aralik"] = c["saat"], c["aralik"]
    return a


def isit(model):
    """Modeli belleğe yükler; ilk müşteri beklemesin. Sorun varsa nedenini döndürür."""
    try:
        with DEVRE.yukleme():
            sor("merhaba", [{"ad": "Saç kesimi"}], [{"ad": "Usta"}], model, 600)
    except ModelHatasi as e:
        return str(e)
