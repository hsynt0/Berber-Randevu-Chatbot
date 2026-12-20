"""Berber ekranının şifresi ve açık oturumları."""
import hashlib
import hmac
import secrets
import threading
import time

SURE = 12 * 3600  # saniye: açık kalan giriş bu kadar sonra düşer
DENEME = 5  # bu kadar yanlıştan sonra bekleme başlar
EN_AZ = 8


class Bekle(Exception):
    """Çok fazla yanlış deneme yapıldı."""


def ozetle(sifre, tuz):
    return hashlib.scrypt(sifre.encode(), salt=tuz, n=2**14, r=8, p=1).hex()


class Giris:
    def __init__(self, vt, saat=time.monotonic):
        self.vt, self.saat = vt, saat
        self.kilit = threading.Lock()
        self.oturumlar = {}  # anahtarın özeti -> bitiş
        self.yanlis = {}  # adres -> (sayı, yeniden denenebilecek an)

    def kurulu(self):
        return self.vt.ayar("sifre") is not None

    def belirle(self, sifre):
        if not isinstance(sifre, str) or not EN_AZ <= len(sifre) <= 200:
            raise ValueError(f"Şifre en az {EN_AZ} karakter olmalı.")
        tuz = secrets.token_bytes(16)
        self.vt.ayar_yaz("sifre", tuz.hex() + ":" + ozetle(sifre, tuz))
        with self.kilit:
            self.oturumlar.clear()

    def gir(self, sifre, adres):
        """Şifre doğruysa yeni oturum anahtarı, yanlışsa None."""
        with self.kilit:
            sayi, zaman = self.yanlis.get(adres, (0, 0))
            if self.saat() < zaman:
                raise Bekle
            # Sonuç beklenmeden sayılır; aynı anda gelen denemeler sınırı aşamaz
            sayi += 1
            bekleme = min(30 * 2 ** (sayi - DENEME), 3600) if sayi >= DENEME else 0
            self.yanlis[adres] = (sayi, self.saat() + bekleme)
        tuz, ozet = (self.vt.ayar("sifre") or "00:").split(":")
        if not hmac.compare_digest(ozetle(str(sifre)[:200], bytes.fromhex(tuz)), ozet):
            return None
        anahtar = secrets.token_urlsafe(32)
        with self.kilit:
            self.yanlis.pop(adres, None)
            self.oturumlar = {k: v for k, v in self.oturumlar.items() if v > self.saat()}
            self.oturumlar[self._ozet(anahtar)] = self.saat() + SURE
        return anahtar

    @staticmethod
    def _ozet(anahtar):
        return hashlib.sha256(anahtar.encode()).hexdigest()

    def gecerli(self, anahtar):
        with self.kilit:
            return bool(anahtar) and self.oturumlar.get(self._ozet(anahtar), 0) > self.saat()

    def cik(self, anahtar):
        with self.kilit:
            self.oturumlar.pop(self._ozet(anahtar or ""), None)
