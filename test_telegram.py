"""Telegram botu. İnternete çıkmaz: Telegram'ın yerine istekleri kaydeden sahte bir oturum konur."""
import asyncio
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from aiogram import Bot, Dispatcher
    from aiogram.client.session.base import BaseSession
    from aiogram.exceptions import TelegramForbiddenError
    from aiogram.methods import (AnswerCallbackQuery, DeleteMyCommands, EditMessageReplyMarkup, EditMessageText, SendMessage,
                                 SetMyCommands)
    from aiogram.types import Chat, Message, Update, User

    from telegram_bot import TelegramBotu, anahtar_oku, esle, esleme_kodu
    VAR = True
except ImportError:
    VAR = False
    BaseSession = object

from asistan import Asistan
from sekreter import Sekreter
from sinir import ENGEL, MESAJ_SINIRI, HizSiniri
from sohbet import Sohbet
from veritabani import Veritabani

SIMDI = datetime(2026, 12, 15, 10, 0)
ESNAF, MUSTERI, YABANCI = 900, 100, 200


class SahteTelegram(BaseSession):
    def __init__(self):
        super().__init__()
        self.giden, self.engelleyen = [], set()

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, SendMessage) and method.chat_id in self.engelleyen:
            raise TelegramForbiddenError(method=method, message="bot was blocked by the user")
        self.giden.append(method)
        if isinstance(method, (SendMessage, EditMessageText)):
            return Message(message_id=len(self.giden), date=datetime.now(timezone.utc), text=method.text,
                           chat=Chat(id=method.chat_id, type="private"))
        return True

    async def stream_content(self, *a, **k):
        yield b"ses"

    async def close(self):
        pass


class SahteSes:
    metin = "yarın saat üçte sakal"

    def yaziya_cevir(self, veri, oncelik=False):
        self.gelen = veri
        return self.metin


@unittest.skipUnless(VAR, "aiogram kurulu değil")
class Bot_(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dizin = tempfile.TemporaryDirectory()
        self.addCleanup(self.dizin.cleanup)
        self.vt = Veritabani(Path(self.dizin.name) / "t.db")
        self.an = SIMDI
        self.ses = SahteSes()
        self.b = TelegramBotu(self.vt, Sohbet(self.vt), Sekreter(self.vt), "Gizlilik metni", self.ses, lambda: self.an)
        self.tg = SahteTelegram()
        self.bot = Bot("123456:TEST-anahtari-gercek-degil-aaaaaaaaaaaa", session=self.tg)
        self.d = Dispatcher()
        self.d.include_router(self.b.yonlendirici)
        self.sira = 0

    def govde(self, kim, yas=0, **alan):
        self.sira += 1
        return {"message_id": self.sira, "date": int((datetime.now(timezone.utc) - timedelta(minutes=yas)).timestamp()),
                "chat": {"id": kim, "type": "private"}, "from": {"id": kim, "is_bot": False, "first_name": f"Kişi{kim}"}, **alan}

    async def ver(self, **g):
        self.sira += 1
        self.tg.giden.clear()
        await self.d.feed_update(self.bot, Update.model_validate({"update_id": self.sira, **g}, context={"bot": self.bot}))
        return self.yazilar()

    def yazilar(self, kime=None):
        return [m.text for m in self.tg.giden if isinstance(m, SendMessage) and kime in (None, m.chat_id)]

    async def de(self, kim, *mesajlar, yas=0):
        for m in mesajlar:
            ek = {"entities": [{"type": "bot_command", "offset": 0, "length": len(m.split()[0])}]} if m[0] == "/" else {}
            son = await self.ver(message=self.govde(kim, yas, text=m, **ek))
        return son

    async def bas(self, kim, veri):
        return await self.ver(callback_query={
            "id": "1", "from": {"id": kim, "is_bot": False, "first_name": "x"}, "chat_instance": "1", "data": veri,
            "message": self.govde(kim, text="Onayınızı bekliyor")})

    async def esnafi_bagla(self):
        return await self.de(ESNAF, "/start " + esleme_kodu(self.vt, SIMDI))

    async def test_musteri_randevu_alir_esnafa_haber_gider(self):
        await self.esnafi_bagla()
        self.assertIn("/gizlilik", (await self.de(MUSTERI, "/start"))[0])
        await self.de(MUSTERI, "yarın 3 gibi sakal", "Can")
        self.assertIn("kaydedildi", (await self.de(MUSTERI, "evet"))[0])
        self.tg.giden.clear()
        await self.b.gonder(self.bot)
        await self.b.gonder(self.bot)  # ikinci tur aynı haberi yinelemez
        self.assertEqual(len(self.yazilar(ESNAF)), 1)
        self.assertIn("Yeni randevu: 16 Aralık Çarşamba 15:00, Can", self.yazilar(ESNAF)[0])
        self.assertIsNone(self.tg.giden[0].reply_markup)

    async def test_gecikme_dugmeleri(self):
        await self.esnafi_bagla()
        await self.de(MUSTERI, "bugün 15:00 sakal", "Can", "evet")
        self.assertIn("yalnızca dükkân", (await self.de(MUSTERI, "/gecikme"))[0])
        await self.de(ESNAF, "/gecikme")
        yirmi = self.tg.giden[-1].reply_markup.inline_keyboard[0][2]
        self.assertEqual(yirmi.text, "20 dk")
        await self.bas(YABANCI, yirmi.callback_data)
        self.assertFalse([m for m in self.tg.giden if isinstance(m, EditMessageText)])
        await self.bas(ESNAF, yirmi.callback_data)
        self.assertIn("15:00 Can: yaklaşık 15:20", self.tg.giden[-1].text)
        gonder = self.tg.giden[-1].reply_markup.inline_keyboard[0][0]
        self.an += timedelta(minutes=30)
        await self.bas(ESNAF, gonder.callback_data)  # eski düğme iş yapmaz
        self.assertEqual(self.vt.randevu(1)["gecikme"], 0)
        self.an = SIMDI
        await self.bas(ESNAF, gonder.callback_data)
        self.assertEqual(self.vt.randevu(1)["gecikme"], 20)
        self.tg.giden.clear()
        await self.b.gonder(self.bot)
        self.assertIn("yaklaşık 15:20", self.yazilar(MUSTERI)[0])
        self.assertIn("1 randevu", (await self.de(ESNAF, "/hafta"))[0])

    async def test_onay_dugmeleri(self):
        self.vt.ayar_yaz("once_sor", "1")
        await self.esnafi_bagla()
        await self.de(MUSTERI, "yarın 3 gibi sakal", "Can", "evet")
        self.tg.giden.clear()
        await self.b.gonder(self.bot)
        dugmeler = self.tg.giden[0].reply_markup.inline_keyboard[0]
        self.assertEqual([d.text for d in dugmeler], ["Onayla", "Reddet"])
        await self.bas(YABANCI, dugmeler[0].callback_data)  # başkası basarsa bir şey değişmez
        self.assertEqual(self.vt.randevu(1)["durum"], "bekliyor")
        await self.bas(ESNAF, dugmeler[0].callback_data)
        self.assertEqual(self.vt.randevu(1)["durum"], "aktif")
        await self.bas(ESNAF, dugmeler[1].callback_data)  # sonradan "Reddet"e dokunmak onayı bozmaz
        self.assertEqual(self.vt.randevu(1)["durum"], "aktif")
        self.assertIn("Zaten", next(m.text for m in self.tg.giden if isinstance(m, AnswerCallbackQuery)))
        self.tg.giden.clear()
        await self.b.gonder(self.bot)
        self.assertIn("onaylandı", self.yazilar(MUSTERI)[0])

    def dugmeler(self):
        k = [m.reply_markup for m in self.tg.giden if isinstance(m, (SendMessage, EditMessageText)) and m.reply_markup]
        return {d.text: d.callback_data for satir in (k[-1].inline_keyboard if k else []) for d in satir}

    async def test_saat_dugmeleri(self):
        await self.de(MUSTERI, "cuma saç için boş yer var mı")
        ilk = self.dugmeler()
        await self.bas(MUSTERI, next(v for k, v in ilk.items() if k.endswith("→")))
        self.assertEqual(self.yazilar(), [])  # gün değişince yeni mesaj gelmez, aynı mesaj yenilenir
        self.assertIn("19 Aralık", next(m.text for m in self.tg.giden if isinstance(m, EditMessageText)))
        y = await self.bas(MUSTERI, ilk["14:30"])
        self.assertIn("hangi isimle", y[0])
        self.assertIn("Seçiminiz: 18 Aralık Cuma 14:30", next(m.text for m in self.tg.giden if isinstance(m, EditMessageText)))
        await self.de(MUSTERI, "Can")
        onayla = self.dugmeler()["Onayla"]
        self.assertIn("kaydedildi", (await self.bas(MUSTERI, onayla))[0])
        self.assertEqual(await self.bas(MUSTERI, onayla), [])
        self.assertTrue(next(m.show_alert for m in self.tg.giden if isinstance(m, AnswerCallbackQuery)))
        self.assertEqual(len(self.vt.randevularim(f"tg-{MUSTERI}", SIMDI)), 1)

    async def test_yeni_yanit_eski_dugmeleri_kaldirir(self):
        await self.de(MUSTERI, "cuma saç için boş yer var mı", "14:30")
        self.assertEqual(sum(isinstance(m, EditMessageReplyMarkup) for m in self.tg.giden), 1)

    async def test_dugmede_engel_ve_sinir(self):
        await self.esnafi_bagla()
        await self.de(MUSTERI, "cuma saç için boş yer var mı")
        ileri = next(v for k, v in self.dugmeler().items() if k.endswith("→"))
        await self.bas(ESNAF, ileri)
        self.assertIn("müşteriler", self.tg.giden[0].text)
        for _ in range(MESAJ_SINIRI[0][1] * 3):
            await self.bas(MUSTERI, ileri)
        await self.bas(MUSTERI, ileri)
        self.assertIn("Çok hızlı", self.tg.giden[0].text)
        self.vt.engelle(f"tg-{MUSTERI}", "Can", SIMDI)
        await self.bas(MUSTERI, ileri)
        self.assertEqual(self.tg.giden[0].text, ENGEL)

    async def test_komutlar(self):
        self.vt.ayar_yaz("once_sor", "1")
        await self.esnafi_bagla()
        self.assertIn("yalnızca dükkân", (await self.de(MUSTERI, "/bugun"))[0])
        self.assertIn("Hangi işlem", (await self.de(MUSTERI, "/bossaatler"))[0])
        self.assertIn("yok", (await self.de(ESNAF, "/bekleyenler"))[0])
        await self.de(MUSTERI, "yarın 3 gibi sakal", "Can", "evet")
        self.assertIn("Can", (await self.de(ESNAF, "/yarin"))[0])
        self.assertIn("randevu yok", (await self.de(ESNAF, "/bugun"))[0])
        self.assertIn("Can", (await self.de(ESNAF, "/bekleyenler"))[0])
        await self.bas(ESNAF, self.dugmeler()["Onayla"])
        self.assertEqual(self.vt.randevu(1)["durum"], "aktif")
        self.assertIn("müşteriler için", (await self.de(ESNAF, "/randevum"))[0])
        self.assertIn("kapat", (await self.de(ESNAF, "/yardim"))[0])

    async def test_menuler(self):
        await self.b.menuleri_esitle(self.bot)
        self.assertEqual(len(self.tg.giden), 1)
        self.assertNotIn("bugun", [k.command for k in self.tg.giden[0].commands])
        await self.esnafi_bagla()
        self.tg.giden.clear()
        await self.b.menuleri_esitle(self.bot)
        await self.b.menuleri_esitle(self.bot)
        self.assertEqual([m.scope.chat_id for m in self.tg.giden if isinstance(m, SetMyCommands)], [ESNAF])
        self.vt.esnaf_hesap_sil(ESNAF)
        await self.b.menuleri_esitle(self.bot)
        self.assertIsInstance(self.tg.giden[-1], DeleteMyCommands)

    async def test_berber_yazilan_randevuyu_geri_alir(self):
        self.b.sekreter = Asistan(self.vt, "taklit", Sekreter(self.vt))
        await self.esnafi_bagla()
        plan = [{"is": "ekle", "no": 0, "ad": "yasin", "hizmetler": [], "berber": "yok", "gun_sozu": "yarın", "saat_sozu": "16-17 arasını"}]
        with mock.patch("asistan.planla", lambda *a: plan):
            self.assertIn("Yazdım. Yasin", (await self.de(ESNAF, "yarın 16-17 arasını yasin için ayır"))[0])
        veri = self.dugmeler()["Geri al"]
        await self.bas(YABANCI, veri)
        self.assertEqual(self.vt.randevu(1)["durum"], "aktif")
        await self.bas(ESNAF, veri)
        self.assertEqual(self.vt.randevu(1)["durum"], "iptal")
        self.assertIn("Geri aldım", next(m.text for m in self.tg.giden if isinstance(m, EditMessageText)))
        await self.bas(ESNAF, veri)  # ikinci dokunuş yalnızca uyarır
        self.assertIn("dokunmadım", next(m.text for m in self.tg.giden if isinstance(m, AnswerCallbackQuery)))

    async def test_yabanci_esnaf_komutu_veremez(self):
        await self.esnafi_bagla()
        await self.de(YABANCI, "yarın 14-16 arasını kapat", "evet")
        k = {x["saat"]: x["durum"] for x in self.vt.gun_tablosu(datetime(2026, 12, 16).date(), 1)["kutular"]}
        self.assertEqual(k["14:00"], "bos")
        await self.de(ESNAF, "yarın 14-16 arasını kapat", "evet")
        k = {x["saat"]: x["durum"] for x in self.vt.gun_tablosu(datetime(2026, 12, 16).date(), 1)["kutular"]}
        self.assertEqual(k["14:00"], "dolu")

    async def test_cok_yazan_bir_kez_uyarilir(self):
        await self.esnafi_bagla()
        self.vt.ayar_yaz("iletisim", "0272 000 00 00")
        an = [0]
        self.b.hiz.saat = lambda: an[0]
        for _ in range(MESAJ_SINIRI[0][1]):
            self.assertTrue(await self.de(MUSTERI, "fiyatlar ne kadar"))
        self.assertIn("Çok hızlı", (await self.de(MUSTERI, "fiyatlar ne kadar"))[0])
        self.assertEqual(await self.de(MUSTERI, "fiyatlar ne kadar"), [])
        self.assertTrue(await self.de(YABANCI, "fiyatlar ne kadar"))  # başkasını etkilemez
        for _ in range(MESAJ_SINIRI[0][1] + 2):
            self.assertTrue(await self.de(ESNAF, "bugün"))  # berbere sınır yok
        self.assertEqual([(a["oturum"], a["sayi"]) for a in self.b.hiz.asanlar()], [(f"tg-{MUSTERI}", 2)])
        an[0] = 61
        self.assertIn("Fiyat", (await self.de(MUSTERI, "fiyatlar ne kadar"))[0])

    async def test_sesli_mesaj_siniri(self):
        self.tg.make_request = self._dosyali(self.tg.make_request)
        ses = {"file_id": "a", "file_unique_id": "b", "duration": 4}
        for _ in range(2):
            await self.ver(message=self.govde(MUSTERI, voice=ses))
        self.assertIn("2 sesli", (await self.ver(message=self.govde(MUSTERI, voice=ses)))[0])
        self.assertTrue(await self.de(MUSTERI, "fiyatlar ne kadar"))  # yazmaya devam edebilir

    async def test_engellenen_yanit_alamaz(self):
        await self.esnafi_bagla()
        await self.de(MUSTERI, "yarın 3 gibi sakal", "Can", "evet")
        self.vt.engelle(f"tg-{MUSTERI}", "Can", SIMDI)
        self.assertEqual(await self.de(MUSTERI, "iptal"), [ENGEL])
        self.assertEqual(await self.de(MUSTERI, "iptal"), [])
        self.assertEqual(self.vt.randevu(1)["durum"], "aktif")  # randevusu durur
        self.assertTrue(self.vt.esnaf_iptal(1, SIMDI))
        self.assertIn("silindi", (await self.de(MUSTERI, "/verilerimisil"))[0])  # silme hakkı sürer, engel kalkmaz
        self.assertEqual([e["ad"] for e in self.vt.engelliler()], ["Silinmiş müşteri"])
        self.vt.engel_kaldir(f"tg-{MUSTERI}")
        self.assertIn("Fiyat", (await self.de(MUSTERI, "fiyatlar ne kadar"))[0])
        with self.assertRaises(ValueError):
            self.vt.engelle(f"tg-{ESNAF}", "Usta", SIMDI)

    async def test_esleme_kodu_tek_kullanimlik(self):
        kod = esleme_kodu(self.vt, SIMDI)
        self.assertLessEqual(len(kod), 64)
        self.assertRegex(kod, r"^[\w-]+$")
        self.assertNotIn(kod, self.vt.ayar("esleme"))
        self.assertFalse(esle(self.vt, "yanlis", 1, "x", SIMDI))
        self.assertTrue(esle(self.vt, kod, ESNAF, "x", SIMDI))
        self.assertFalse(esle(self.vt, kod, YABANCI, "x", SIMDI))
        kod = esleme_kodu(self.vt, SIMDI)
        self.assertFalse(esle(self.vt, kod, YABANCI, "x", SIMDI + timedelta(minutes=10)))

    async def test_eski_mesajdan_randevu_yazilmaz(self):
        self.assertIn("yeniden", (await self.de(MUSTERI, "yarın 3 gibi sakal", yas=30))[0])
        self.assertIsNone(self.vt.durum_oku(f"tg-{MUSTERI}"))

    async def test_sesli_mesaj(self):
        ses = {"file_id": "a", "file_unique_id": "b", "duration": 4}
        self.tg.make_request = self._dosyali(self.tg.make_request)
        y = await self.ver(message=self.govde(MUSTERI, voice=ses))
        self.assertIn("Anladığım: \"yarın saat üçte sakal\"", y[0])
        self.assertIn("15:00", y[1])
        self.assertEqual(self.ses.gelen, b"ses")
        self.assertIn("60 saniye", (await self.ver(message=self.govde(MUSTERI, voice={**ses, "duration": 61})))[0])
        self.ses.metin = ""
        self.b.hiz = HizSiniri()
        self.assertIn("anlayamadım", (await self.ver(message=self.govde(MUSTERI, voice=ses)))[0])

    @staticmethod
    def _dosyali(asil):
        from aiogram.methods import GetFile
        from aiogram.types import File

        async def istek(bot, method, timeout=None):
            if isinstance(method, GetFile):
                return File(file_id="a", file_unique_id="b", file_path="voice/a.oga")
            return await asil(bot, method, timeout)
        return istek

    async def test_engelleyene_yeniden_denenmez(self):
        self.vt.randevu_olustur(f"tg-{MUSTERI}", "Can", None, self.vt.hizmetler()[:1], datetime(2026, 12, 17, 15), SIMDI)
        self.vt.esnaf_iptal(1, SIMDI)
        self.tg.engelleyen.add(MUSTERI)
        await self.b.gonder(self.bot)
        self.assertEqual([n for n in self.vt.bildirim_bekleyen(SIMDI) if n["oturum"] != "esnaf"], [])

    async def test_hatirlatma_bir_kez_gider(self):
        await self.de(MUSTERI, "perşembe 15:00 sakal", "Can", "evet")
        self.an = datetime(2026, 12, 16, 15, 0)
        for _ in range(3):
            self.vt.hatirlatma_uret(self.an)
            await self.b.gonder(self.bot)
        self.assertEqual(sum("Hatırlatma" in (x or "") for x in self.yazilar(MUSTERI)), 1)

    async def test_verilerimi_sil(self):
        await self.de(MUSTERI, "yarın 15:00 sakal", "Can", "evet")
        self.assertIn("Önce", (await self.de(MUSTERI, "/verilerimisil"))[0])
        await self.de(MUSTERI, "iptal", "evet")
        self.assertIn("silindi", (await self.de(MUSTERI, "/verilerimisil"))[0])
        self.assertEqual(self.vt.musteriler(), [])
        self.assertIsNone(self.vt.durum_oku(f"tg-{MUSTERI}"))
        self.assertEqual((await self.de(MUSTERI, "/gizlilik"))[0], "Gizlilik metni")

    async def test_ayni_anda_iki_mesaj(self):
        await asyncio.gather(*(self.d.feed_update(self.bot, Update.model_validate(
            {"update_id": 500 + i, "message": self.govde(MUSTERI, text=m)}, context={"bot": self.bot}))
            for i, m in enumerate(["yarın sakal", "15:00"])))
        self.assertIn("15:00", self.vt.durum_oku(f"tg-{MUSTERI}"))

    def test_anahtar_okuma(self):
        p = Path(self.dizin.name) / ".env"
        self.assertIsNone(anahtar_oku(p))
        p.write_text("TELEGRAM_ANAHTARI=\n", encoding="utf-8")
        self.assertIsNone(anahtar_oku(p))
        p.write_text("# not\nTELEGRAM_ANAHTARI = \"1:a\"\n", encoding="utf-8-sig")
        self.assertEqual(anahtar_oku(p), "1:a")


if __name__ == "__main__":
    unittest.main()
