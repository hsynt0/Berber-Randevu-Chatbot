"""Aşırı kullanıma karşı sınırlar: kişi başına mesaj sayısı ve yapay zekâ önündeki sıra.

Sayaçlar yalnızca bellektedir; program yeniden başlayınca sıfırlanır.
"""
import threading
import time
from collections import OrderedDict, deque
from contextlib import contextmanager

DAKIKA, GUN = 60, 86400  # saniye
MESAJ_SINIRI = ((DAKIKA, 10), (GUN, 100))  # (süre, en çok mesaj)
SES_SINIRI = ((DAKIKA, 2),)
ADRES_KATI = 3  # aynı cihazdan açılan web sohbetlerinin toplamı, tek kişinin sınırının en çok bu kadar katı olur
DUGME_KATI = 3  # düğmeye dokunmak yapay zekâyı çalıştırmaz; kişi yazabileceğinin bu kadar katı dokunabilir
MODEL_SIRASI = 8  # yapay zekâyı bekleyen en çok müşteri isteği; fazlası kurallarla yanıtlanır
SES_SIRASI = 3  # yazıya çevrilmeyi bekleyen en çok müşteri sesi
EN_COK_KISI = 5000  # bellekte sayacı tutulan kişi


class Yogun(Exception):
    """Sıra dolu veya sıra zamanında gelmedi."""


class Sira:
    """Aynı anda tek iş yapılır. Berberin işi, bekleyen bütün müşterilerin önüne geçer."""

    def __init__(self, en_cok):
        self.en_cok = en_cok
        self._durum = threading.Condition()
        self._mesgul, self._berber, self._musteri = False, deque(), deque()

    def bekleyen(self):
        with self._durum:
            return len(self._berber) + len(self._musteri)

    @contextmanager
    def gir(self, sure, oncelik=False):
        bilet, kuyruk = object(), self._berber if oncelik else self._musteri
        with self._durum:
            if not oncelik and len(kuyruk) >= self.en_cok:
                raise Yogun
            kuyruk.append(bilet)
            try:
                if not self._durum.wait_for(lambda: not self._mesgul and (self._berber or self._musteri)[0] is bilet, sure):
                    raise Yogun
                self._mesgul = True
            finally:
                kuyruk.remove(bilet)
                self._durum.notify_all()
        try:
            yield
        finally:
            with self._durum:
                self._mesgul = False
                self._durum.notify_all()


class HizSiniri:
    """Kişi başına mesaj sayar. Sınırdan dönen mesaj sayılmaz, yani süre dolunca kişi yeniden yazabilir."""

    def __init__(self, saat=time.monotonic):
        self.saat, self._kilit = saat, threading.Lock()
        self._kisiler, self._asan = OrderedDict(), OrderedDict()

    @staticmethod
    def _kalan(zamanlar, sinirlar, an):
        """Sınır doluysa yeniden yazabilmesi için geçecek saniye, değilse 0."""
        return max((zamanlar[-n] + sure - an for sure, n in sinirlar if len(zamanlar) >= n), default=0)

    def dene(self, kim, ses=False, ad="", kat=1):
        """Mesaj geçebiliyorsa None. Geçemiyorsa (tur, kalan saniye, ilk uyarı mı); tur "ses", "dakika" veya "gun"."""
        with self._kilit:
            an = self.saat()
            k = self._kisiler.setdefault(kim, {"mesaj": deque(), "ses": deque(), "uyarildi": set()})
            self._kisiler.move_to_end(kim)
            while len(self._kisiler) > EN_COK_KISI:
                self._kisiler.popitem(last=False)
            while k["mesaj"] and k["mesaj"][0] <= an - GUN:
                k["mesaj"].popleft()
            while k["ses"] and k["ses"][0] <= an - DAKIKA:
                k["ses"].popleft()
            carp = lambda s: [(sure, n * kat) for sure, n in s]  # noqa: E731
            tur, kalan = None, self._kalan(k["mesaj"], carp(MESAJ_SINIRI), an)
            if kalan > 0:
                tur = "dakika" if kalan <= DAKIKA else "gun"
            elif ses and (kalan := self._kalan(k["ses"], carp(SES_SINIRI), an)) > 0:
                tur = "ses"
            if tur:
                ilk = tur not in k["uyarildi"]
                k["uyarildi"].add(tur)
                self._asan[kim] = {"ad": ad or self._asan.get(kim, {}).get("ad", ""), "an": an,
                                   "sayi": self._asan.get(kim, {}).get("sayi", 0) + 1}
                self._asan.move_to_end(kim)
                while len(self._asan) > 50:
                    self._asan.popitem(last=False)
                return tur, int(kalan) + 1, ilk
            k["uyarildi"].clear()
            k["mesaj"].append(an)
            if ses:
                k["ses"].append(an)
            return None

    def asanlar(self):
        """Son bir günde sınırı aşanlar, en yenisi başta. sayi: yanıtsız bırakılan mesaj."""
        with self._kilit:
            an = self.saat()
            return [{"oturum": k, "ad": v["ad"], "sayi": v["sayi"]} for k, v in reversed(self._asan.items())
                    if an - v["an"] < GUN]


def uyari(tur, kalan, iletisim):
    if tur == "ses":
        return f"Dakikada en çok {SES_SINIRI[0][1]} sesli mesaj dinleyebiliyorum. Yazarak devam edebilirsiniz."
    if tur == "dakika":
        return f"Çok hızlı yazıyorsunuz. Yaklaşık {kalan} saniye sonra yeniden yazabilirsiniz."
    return f"Bir gün içinde yazabileceğiniz mesaj sayısı doldu. {iletisim}"


ENGEL = "Bu sohbet dükkân tarafından kapatıldı."
SES_YOGUN = "Şu an çok sayıda sesli mesaj var. Yazarsanız hemen yardımcı olabilirim."
