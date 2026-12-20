"""Sesli mesajı bu bilgisayarda yazıya çevirir (Whisper). Ses diske yazılmaz ve saklanmaz."""
import io
import re
import sys
import threading

from sinir import SES_SIRASI, Sira

MODEL = "turbo"
EN_UZUN = 60  # saniye
GUNLER = "pazartesi salı çarşamba perşembe cuma cumartesi pazar"


# Whisper'ın Türkçe saat ve gün sözlerinde düzenli yaptığı yazım yanlışları
_DUZELT = [
    (re.compile(r"\b(\d{1,2})[ -]?(?:0|sıfır)[ -](?:0|sıfır)\b", re.I), r"\1:00"),  # "on beş sıfır sıfır"
    (re.compile(r"\b(\d{1,2})[ -](\d)-(\d)\b"), r"\1:\2\3"),  # "14-3-0"
    (re.compile(r"\b([Öö])l(e|en|ene|eden|enden)\b(?= (?:sonra|önce|doğru|arası|gibi)|\b)"), r"\1ğl\2"),
]


def duzelt(metin):
    for desen, yeni in _DUZELT:
        metin = desen.sub(yeni, metin)
    return metin


class Ses:
    def __init__(self, vt=None, model=MODEL, aygit="cpu"):
        self.vt, self.ad, self.aygit = vt, model, aygit
        self.model, self.hata = None, None
        self.kilit = threading.Lock()
        self.sira = Sira(SES_SIRASI)  # aynı anda tek çeviri; işlemci paylaşılınca ikisi de yavaşlıyor

    def hazirla(self):
        """Modeli yükler, ilk seferde indirir. Sorun varsa nedenini döndürür."""
        with self.kilit:
            if self.model is None and self.hata is None:
                try:
                    from faster_whisper import WhisperModel
                    self.model = WhisperModel(self.ad, device=self.aygit, cpu_threads=4,
                                              compute_type="int8" if self.aygit == "cpu" else "int8_float16")
                except Exception as e:  # paket yok, internet yok, disk dolu...
                    self.hata = f"{type(e).__name__}: {e}"
        return self.hata

    def ipuclari(self):
        """Dükkâna özgü sözler; model bunları duyunca daha doğru yazar."""
        adlar = []
        if self.vt:
            adlar = [h["ad"] for h in self.vt.hizmetler()] + [b["ad"] + " usta" for b in self.vt.berberler()]
        return " ".join(adlar + ["randevu saç sakal fön", GUNLER, "yarın öğleden sonra buçuk çeyrek"])

    def yaziya_cevir(self, veri, oncelik=False):
        """Sesin metni; konuşma yoksa veya çevrilemezse boş. Sıra doluysa Yogun hatası verir."""
        if self.hazirla():
            return ""
        with self.sira.gir(120, oncelik):
            try:
                parcalar, bilgi = self.model.transcribe(
                    io.BytesIO(veri), language="tr", beam_size=5, vad_filter=True, condition_on_previous_text=False,
                    hotwords=self.ipuclari(), temperature=0)
                if bilgi.duration > EN_UZUN + 5:
                    return ""
                # Sessizlikte uydurulan sözler atılır
                return duzelt(" ".join(p.text.strip() for p in parcalar
                                       if p.no_speech_prob < 0.8 and p.avg_logprob > -1.2).strip())
            except Exception as e:  # bozuk dosya
                print(f"Ses çevrilemedi: {type(e).__name__}", file=sys.stderr, flush=True)
                return ""
