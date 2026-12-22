"""Telegram bağlantısı. Yalnızca iletir: sohbeti sohbet.py, esnaf komutlarını sekreter.py yürütür.

Anahtar .env dosyasındaki TELEGRAM_ANAHTARI satırından okunur. Bot long polling ile çalışır, sunucu adresi gerekmez.
"""
import asyncio
import hashlib
import io
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import (TelegramAPIError, TelegramConflictError, TelegramForbiddenError, TelegramNetworkError,
                                TelegramRetryAfter, TelegramUnauthorizedError)
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (BotCommand, BotCommandScopeAllPrivateChats, BotCommandScopeChat, CallbackQuery,
                           InlineKeyboardButton, InlineKeyboardMarkup, Message)

from sekreter import YARDIM as ESNAF_YARDIM
from sinir import DUGME_KATI, ENGEL, SES_YOGUN, HizSiniri, Yogun, uyari
from sohbet import DUGME, EskiDugme, gun_adi
from veritabani import oku

ESKI_MESAJ = timedelta(minutes=10)  # bilgisayar kapalıyken gelen mesajda "yarın" artık başka bir gün olabilir
KOD_OMRU = timedelta(minutes=10)
EN_UZUN_SES = 60  # saniye
AYDINLATMA = ("Randevu için yazdıklarınızı, adınızı ve isterseniz telefonunuzu bu dükkân adına saklıyorum. Mesajlar Telegram "
              "üzerinden gelir; yapay zekâ dükkânın kendi bilgisayarında çalışır. Ayrıntı: /gizlilik  Silmek için: /verilerimisil")

# Menü yalnızca kısayoldur; randevu konuşarak alındığı için adım adım form dolduran bir komut yok
MUSTERI_MENU = {"bossaatler": "Boş saatleri göster", "randevum": "Randevumu göster", "fiyatlar": "Hizmetler ve fiyatlar",
                "yardim": "Neler yazabilirim?", "gizlilik": "Gizlilik metni", "verilerimisil": "Bilgilerimi sil"}
ESNAF_MENU = {"bugun": "Bugünün randevuları", "yarin": "Yarının randevuları", "bekleyenler": "Onay bekleyen istekler",
              "gecikme": "Geciktiğimi müşterilere bildir", "hafta": "Bu haftanın özeti", "yardim": "Neler yazabilirim?"}


def _komutlar(menu):
    return [BotCommand(command=k, description=v) for k, v in menu.items()]


def klavye(satirlar):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=x["yazi"], callback_data=x["veri"]) for x in s]
                                                 for s in satirlar]) if satirlar else None


def karar_dugmeleri(id):
    return klavye([[{"yazi": "Onayla", "veri": f"k:{id}:1"}, {"yazi": "Reddet", "veri": f"k:{id}:0"}]])


def gecikme_dugmesi(yazi, berber, dk, adim, simdi):
    """adim 0: etkilenenleri göster, 1: haber gönder, 2: vazgeç. Zaman, eski mesajdaki düğmenin başka gün iş yapmasını önler."""
    return {"yazi": yazi, "veri": f"w:{berber}:{dk}:{adim}:{simdi:%Y%m%d%H%M}"}


def sure_dugmeleri(berber, simdi):
    return klavye([[gecikme_dugmesi(f"{dk} dk", berber, dk, 0, simdi) for dk in sira] for sira in ((10, 15, 20), (30, 45, 60))]
                  + [[gecikme_dugmesi("Gecikme bitti", berber, 0, 0, simdi)]])


def anahtar_oku(dosya):
    """.env dosyasındaki anahtar; yoksa None. Değer hiçbir yere yazdırılmaz."""
    if not Path(dosya).exists():
        return None
    for satir in Path(dosya).read_text(encoding="utf-8-sig").splitlines():
        ad, _, deger = satir.partition("=")
        if ad.strip() == "TELEGRAM_ANAHTARI" and deger.strip().strip("\"'"):
            return deger.strip().strip("\"'")
    return None


def _ozet(kod):
    return hashlib.sha256(kod.encode()).hexdigest()


def esleme_kodu(vt, simdi):
    """Berber ekranında üretilen tek kullanımlık kod. Veritabanında yalnızca özeti durur."""
    kod = secrets.token_urlsafe(24)
    vt.ayar_yaz("esleme", f"{_ozet(kod)} {(simdi + KOD_OMRU).isoformat()}")
    return kod


def esle(vt, kod, telegram, ad, simdi):
    kayit = vt.ayar("esleme")
    if not kayit:
        return False
    ozet, son = kayit.split(" ")
    if not secrets.compare_digest(ozet, _ozet(kod)) or simdi >= datetime.fromisoformat(son):
        return False
    vt.ayar_sil("esleme")
    vt.esnaf_hesap_ekle(telegram, ad)
    return True


class TelegramBotu:
    def __init__(self, vt, sohbet, sekreter, gizlilik, ses=None, saat=datetime.now, hiz=None):
        self.vt, self.sohbet, self.sekreter = vt, sohbet, sekreter
        self.gizlilik, self.ses, self.saat = gizlilik, ses, saat
        self.hiz = hiz or HizSiniri()
        self.kilitler, self.engel_soylendi = {}, set()
        self.acik_dugme, self.basilan = {}, {}  # sohbet -> düğmeleri duran son mesaj, seçim yapılmış son mesaj
        self.bagli = False  # Telegram ile bağlantı kurulmuş mu; berber ekranındaki sistem durumunda görünür
        self.menulu = None  # berber menüsü gösterilen hesaplar; None: müşteri menüsü henüz gönderilmedi
        y = Router()
        y.message.filter(F.chat.type == "private")
        y.message.middleware(self._kapi)
        y.message.register(self.basla, CommandStart())
        y.message.register(self.gizlilik_metni, Command("gizlilik"))
        y.message.register(self.veri_sil, Command("verilerimisil"))
        y.message.register(self.komut, Command(*MUSTERI_MENU, *ESNAF_MENU))
        y.message.register(self.sesli, F.voice)
        y.message.register(self.yazi, F.text)
        y.message.register(self.baska)
        y.callback_query.register(self.karar, F.data.regexp(r"^k:\d+:[01]$"))
        y.callback_query.register(self.geri_al, F.data.regexp(r"^e:\d+(,\d+)*$"))
        y.callback_query.register(self.gecikme, F.data.regexp(r"^w:\d+:(-1|\d{1,3}):[012]:\d{12}$"))
        y.callback_query.register(self.dokun, F.data.regexp(DUGME, mode="fullmatch"))
        self.yonlendirici = y

    def _kilit(self, sohbet):
        return self.kilitler.setdefault(sohbet, asyncio.Lock())

    def _esnaf_mi(self, telegram):
        return any(h["telegram"] == telegram for h in self.vt.esnaf_hesaplari())

    async def _kapi(self, isle, m, veri):
        """Her mesajdan önce çalışır. Engelli veya sınırı aşan kişiye bir kez söylenir, sonrakiler yanıtsız kalır."""
        if await asyncio.to_thread(self._esnaf_mi, m.from_user.id):
            return await isle(m, veri)
        kim = f"tg-{m.chat.id}"
        if (m.text or "").startswith("/verilerimisil"):  # silme hakkı engelliyken ve günlük sınırda da geçerli
            return None if self.hiz.dene(kim + "-sil") else await isle(m, veri)
        if await asyncio.to_thread(self.vt.engelli_mi, kim):
            if kim not in self.engel_soylendi:
                self.engel_soylendi.add(kim)
                await m.answer(ENGEL)
            return None
        self.engel_soylendi.discard(kim)
        if asim := self.hiz.dene(kim, bool(m.voice), m.from_user.full_name[:60]):
            tur, kalan, ilk = asim
            if ilk:
                await m.answer(uyari(tur, kalan, await asyncio.to_thread(self.sohbet.iletisim_sozu)))
            return None
        return await isle(m, veri)

    # --- gelen mesajlar ---
    async def basla(self, m: Message, command: CommandObject):
        if command.args:
            ad = m.from_user.full_name[:60]
            if await asyncio.to_thread(esle, self.vt, command.args, m.from_user.id, ad, self.saat()):
                return await m.answer("Bu hesap dükkâna bağlandı. Yeni randevular ve onay istekleri buraya gelecek.\n\n"
                                      + (await asyncio.to_thread(self.sekreter.cevapla, m.from_user.id, "yardım", self.saat())))
            return await m.answer("Bu bağlantının süresi dolmuş veya kullanılmış. Berber ekranından yenisini oluşturun.")
        await m.answer(f"Merhaba, {self.sohbet.isletme} randevu asistanıyım. Hangi gün, ne yaptırmak istersiniz?\n"
                       f"Örneğin: \"yarın 3 gibi sakal\"\n\n{AYDINLATMA}")

    async def gizlilik_metni(self, m: Message):
        await m.answer(self.gizlilik[:4000])

    async def veri_sil(self, m: Message):
        await m.answer((await asyncio.to_thread(self.sohbet.veri_sil, f"tg-{m.chat.id}", self.saat()))[1])

    async def komut(self, m: Message, command: CommandObject):
        """Menü komutları yapay zekâya gitmeden doğrudan takvimden yanıtlanır."""
        ad, esnaf = command.command, await asyncio.to_thread(self._esnaf_mi, m.from_user.id)
        if ad not in (ESNAF_MENU if esnaf else MUSTERI_MENU):
            return await m.answer("Bu komut müşteriler için. Yapabildiklerinizi görmek için /yardim yazın." if esnaf
                                  else "Bu komut yalnızca dükkân için. Yapabildiklerinizi görmek için /yardim yazın.")
        if not esnaf:
            async with self._kilit(m.chat.id):
                return await self._sohbete_yaz(m.bot, m.chat.id, *await asyncio.to_thread(
                    self.sohbet.komut, f"tg-{m.chat.id}", ad, self.saat()))
        if ad == "yardim":
            return await m.answer(ESNAF_YARDIM)
        simdi = self.saat()
        if ad == "bekleyenler":
            liste = (await asyncio.to_thread(self.vt.ozet, simdi.date()))["bekleyen"]
            for r in liste[:10]:
                an = oku(r["baslangic"])
                await m.answer(f"Onayınızı bekliyor: {gun_adi(an.date(), simdi.date())} {an:%H:%M}, {r['ad']}, {r['hizmetler']}",
                               reply_markup=karar_dugmeleri(r["id"]))
            if len(liste) != 0 and len(liste) <= 10:
                return
            return await m.answer(f"{len(liste) - 10} istek daha var. Hepsi berber ekranında." if liste
                                  else "Onay bekleyen istek yok.")
        kurallar = getattr(self.sekreter, "kurallar", self.sekreter)
        if ad == "hafta":
            return await m.answer(await asyncio.to_thread(kurallar.hafta_ozeti, simdi))
        if ad == "gecikme":
            berberler = await asyncio.to_thread(self.vt.berberler)
            if len(berberler) == 1:
                return await m.answer("Ne kadar geride kaldınız? Önce kimlerin etkilendiğini gösteririm.",
                                      reply_markup=sure_dugmeleri(berberler[0]["id"], simdi))
            return await m.answer("Hangi berber gecikiyor?", reply_markup=klavye(
                [[gecikme_dugmesi(b["ad"], b["id"], -1, 0, simdi)] for b in berberler]))
        await m.answer(await asyncio.to_thread(kurallar.gun_listesi, simdi.date() + timedelta(days=ad == "yarin"), simdi))

    async def baska(self, m: Message):
        await m.answer("Yazı veya sesli mesaj gönderebilirsiniz. Örneğin: \"yarın 3 gibi sakal\"")

    async def yazi(self, m: Message):
        if len(m.text) > 500:
            return await m.answer("Mesaj çok uzun oldu. Kısaca gün, saat ve işlemi yazar mısınız?")
        await self._yanitla(m, m.text)

    async def sesli(self, m: Message, bot: Bot):
        if not self.ses:
            return await m.answer("Sesli mesajları şu an dinleyemiyorum. Yazar mısınız?")
        if m.voice.duration > EN_UZUN_SES:
            return await m.answer(f"En fazla {EN_UZUN_SES} saniyelik sesli mesajı dinleyebiliyorum. Kısaca yazar mısınız?")
        if self._eski(m):
            return await self._yanitla(m, "")
        await bot.send_chat_action(m.chat.id, "typing")
        veri = io.BytesIO()  # ses yalnızca bellekte durur, diske yazılmaz
        await bot.download(m.voice, destination=veri)
        try:
            metin = await asyncio.to_thread(self.ses.yaziya_cevir, veri.getvalue(), self._esnaf_mi(m.from_user.id))
        except Yogun:
            return await m.answer(SES_YOGUN)
        if not metin:
            return await m.answer("Sesi anlayamadım. Biraz daha yakından konuşur veya yazar mısınız?")
        await m.answer(f"Anladığım: \"{metin}\"")
        await self._yanitla(m, metin[:500])

    def _eski(self, m):
        return datetime.now(timezone.utc) - m.date > ESKI_MESAJ

    async def _yanitla(self, m, metin):
        async with self._kilit(m.chat.id):
            if self._eski(m):
                return await m.answer("Mesajınız geldiğinde kapalıydım, şimdi gördüm. Yanlış güne yazmamak için yeniden "
                                      "yazar mısınız?")
            if self._esnaf_mi(m.from_user.id):
                metin, dugmeler = await asyncio.to_thread(self.sekreter.yanitla, m.from_user.id, metin, self.saat())
                return await m.answer(metin, reply_markup=klavye(dugmeler))
            await self._sohbete_yaz(m.bot, m.chat.id, *await asyncio.to_thread(
                self.sohbet.yanitla, f"tg-{m.chat.id}", metin, self.saat()))

    async def _sohbete_yaz(self, bot, sohbet, metin, dugmeler):
        """Yanıtı düğmeleriyle gönderir. Önceki mesajın düğmeleri kalkar ki eski saatlere dokunulmasın."""
        if eski := self.acik_dugme.pop(sohbet, None):
            try:
                await bot.edit_message_reply_markup(chat_id=sohbet, message_id=eski)
            except TelegramAPIError:
                pass  # mesaj silinmiş olabilir
        giden = await bot.send_message(sohbet, metin, reply_markup=klavye(dugmeler))
        if dugmeler:
            self.acik_dugme[sohbet] = giden.message_id

    @staticmethod
    async def _bildir(c, metin=None):
        """Telegram'daki bekleme işaretini kaldırır, varsa uyarı gösterir."""
        try:
            await c.answer(metin, show_alert=bool(metin))
        except TelegramAPIError:
            pass  # bot kapalıyken dokunulmuşsa Telegram yanıtı artık kabul etmez

    async def dokun(self, c: CallbackQuery):
        """Müşterinin dokunduğu düğme. Yazmakla aynı kurallardan geçer, yapay zekâya gitmez."""
        sohbet = c.from_user.id  # özel sohbette kişi ve sohbet numarası aynıdır
        kim, mesaj = f"tg-{sohbet}", c.message.message_id if c.message else None
        if await asyncio.to_thread(self._esnaf_mi, sohbet):
            return await self._bildir(c, "Bu düğme müşteriler için.")
        if await asyncio.to_thread(self.vt.engelli_mi, kim):
            return await self._bildir(c, ENGEL)
        if asim := self.hiz.dene(f"{kim}-dugme", kat=DUGME_KATI):
            return await self._bildir(c, uyari(asim[0], asim[1], await asyncio.to_thread(self.sohbet.iletisim_sozu)))
        async with self._kilit(sohbet):
            if mesaj and self.basilan.get(sohbet) == mesaj:
                return await self._bildir(c)  # çift dokunma
            try:
                metin, dugmeler, secim = await asyncio.to_thread(self.sohbet.dokun, kim, c.data, self.saat())
            except EskiDugme as e:
                return await self._bildir(c, str(e))
            await self._bildir(c)
            if isinstance(c.message, Message):
                try:
                    if secim is None:  # gün değişti: aynı mesaj yenilenir
                        await c.message.edit_text(metin, reply_markup=klavye(dugmeler))
                        self.acik_dugme[sohbet] = mesaj
                        return
                    self.basilan[sohbet] = mesaj
                    await c.message.edit_text(f"{c.message.text}\n\nSeçiminiz: {secim}")
                    if self.acik_dugme.get(sohbet) == mesaj:
                        del self.acik_dugme[sohbet]
                except TelegramAPIError:
                    pass
            await self._sohbete_yaz(c.bot, sohbet, metin, dugmeler)

    async def geri_al(self, c: CallbackQuery):
        """Berberin, sorulmadan yazılan randevuyu kaldırması."""
        hesap = c.from_user.id
        if not await asyncio.to_thread(self._esnaf_mi, hesap):
            return await self._bildir(c, "Bu düğme yalnızca dükkân için.")
        async with self._kilit(hesap):
            oldu, metin = await asyncio.to_thread(self.sekreter.geri_al, hesap, [int(x) for x in c.data[2:].split(",")], self.saat())
        await self._bildir(c, None if oldu else metin)
        if isinstance(c.message, Message):
            try:
                if oldu:
                    await c.message.edit_text(f"{c.message.text}\n\n{metin}")
                else:
                    await c.message.edit_reply_markup()
            except TelegramAPIError:
                pass  # ikinci dokunuşta düğme zaten kalkmıştır

    async def gecikme(self, c: CallbackQuery):
        """/gecikme düğmeleri: süreyi seçme, etkilenenleri görme ve haber gönderme."""
        if not await asyncio.to_thread(self._esnaf_mi, c.from_user.id):
            return await self._bildir(c, "Bu düğme yalnızca dükkân için.")
        _, berber, dk, adim, zaman = c.data.split(":")
        berber, dk, simdi = int(berber), int(dk), self.saat()
        if not timedelta(minutes=-1) <= simdi - datetime.strptime(zaman, "%Y%m%d%H%M") <= ESKI_MESAJ:
            return await self._bildir(c, "Bu düğme eskimiş. Menüden /gecikme komutunu yeniden seçin.")
        kurallar, dugmeler = getattr(self.sekreter, "kurallar", self.sekreter), None
        try:
            if adim == "2":
                metin = "Tamam, kimseye haber gitmedi."
            elif dk == -1:
                metin, dugmeler = "Ne kadar geride kaldınız?", sure_dugmeleri(berber, simdi)
            elif adim == "0":
                metin, var = await asyncio.to_thread(kurallar.gecikme_metni, berber, dk, simdi)
                if var:
                    dugmeler = klavye([[gecikme_dugmesi("Gönder", berber, dk, 1, simdi), gecikme_dugmesi("Vazgeç", berber, dk, 2, simdi)]])
            else:
                metin = await asyncio.to_thread(kurallar.gecikme_uygula, berber, dk, simdi)
        except ValueError as e:
            return await self._bildir(c, str(e))
        await self._bildir(c)
        if isinstance(c.message, Message):
            try:
                await c.message.edit_text(metin, reply_markup=dugmeler)
            except TelegramAPIError:
                pass  # çift dokunuşta metin zaten aynıdır

    async def karar(self, c: CallbackQuery):
        if not self._esnaf_mi(c.from_user.id):
            return await c.answer("Bu düğme yalnızca dükkân için.", show_alert=True)
        _, id, onay = c.data.split(":")
        oldu = await asyncio.to_thread(self.vt.karar_ver, int(id), onay == "1", self.saat())
        r = await asyncio.to_thread(self.vt.randevu, int(id))
        durum = {"aktif": "Onaylandı", "reddedildi": "Reddedildi", "iptal": "Müşteri vazgeçti", "bekliyor": "Bekliyor",
                 "tamam": "Geldi", "gelmedi": "Gelmedi"}.get(r["durum"] if r else "", "Bulunamadı")
        await c.answer("Tamam" if oldu else f"Zaten karara bağlanmış: {durum}")
        if isinstance(c.message, Message):
            try:
                await c.message.edit_text(f"{c.message.text}\n\n{durum}")
            except TelegramAPIError:
                pass  # ikinci dokunuşta metin zaten aynıdır

    # --- giden mesajlar ---
    async def gonder(self, bot):
        """Sıradaki haberleri gönderir. Geçici hatada haber sırada kalır, bir sonraki turda yeniden denenir."""
        for n in await asyncio.to_thread(self.vt.bildirim_bekleyen, self.saat()):
            if n["oturum"] == "esnaf":
                alicilar = [h["telegram"] for h in await asyncio.to_thread(self.vt.esnaf_hesaplari)]
                if not alicilar:
                    continue  # hesap bağlanana kadar sırada kalır, süresi geçince gönderilmez
            else:
                alicilar = [int(n["oturum"][3:])]
            dugme = None
            if n["oturum"] == "esnaf" and n["anahtar"].endswith(":yeni") and n["randevu_durumu"] == "bekliyor":
                dugme = karar_dugmeleri(n["randevu"])
            ulasti = False
            for a in alicilar:
                try:
                    await bot.send_message(a, n["metin"], reply_markup=dugme)
                    ulasti = True
                except TelegramRetryAfter as e:
                    return await asyncio.sleep(min(e.retry_after, 60))
                except TelegramForbiddenError:
                    ulasti = True  # kullanıcı botu engellemiş; yeniden denemenin anlamı yok
                except TelegramAPIError as e:
                    print(f"Telegram'a gönderilemedi: {type(e).__name__}", file=sys.stderr, flush=True)
            if ulasti:
                await asyncio.to_thread(self.vt.bildirim_bitti, n["id"])

    async def menuleri_esitle(self, bot):
        """Herkese müşteri menüsü, yalnızca bağlı berber hesaplarına berber menüsü. Bağlantı kalkınca menü de kalkar."""
        hesaplar = {h["telegram"] for h in await asyncio.to_thread(self.vt.esnaf_hesaplari)}
        if self.menulu is None:
            await bot.set_my_commands(_komutlar(MUSTERI_MENU), scope=BotCommandScopeAllPrivateChats())
            self.menulu = set()
        for h in hesaplar ^ self.menulu:
            yer = BotCommandScopeChat(chat_id=h)
            try:
                if h in hesaplar:
                    await bot.set_my_commands(_komutlar(ESNAF_MENU), scope=yer)
                else:
                    await bot.delete_my_commands(scope=yer)
            except (TelegramNetworkError, TelegramRetryAfter):
                return  # sonraki turda yeniden denenir
            except TelegramAPIError as e:
                print(f"Menü ayarlanamadı: {type(e).__name__}", file=sys.stderr, flush=True)
            self.menulu ^= {h}

    async def _gonderici(self, bot):
        while True:
            try:
                await self.gonder(bot)
                await self.menuleri_esitle(bot)
            except Exception as e:  # tek bir haber döngüyü durdurmasın
                print(f"Gönderici hatası: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            await asyncio.sleep(3)

    async def calistir(self, anahtar):
        bot, dagitici = Bot(anahtar), Dispatcher()
        dagitici.include_router(self.yonlendirici)
        try:
            ben = await bot.get_me()
            await asyncio.to_thread(self.vt.ayar_yaz, "telegram_bot", ben.username)
            print(f"Telegram hazır: https://t.me/{ben.username}", flush=True)
            self.bagli = True
            isci = asyncio.create_task(self._gonderici(bot))
            try:
                await dagitici.start_polling(bot, handle_signals=False)
            finally:
                isci.cancel()
        finally:
            self.bagli = False
            await bot.session.close()


def baslat(botu, anahtar):
    """Ayrı iş parçacığında çalışır. Telegram'ın sorunu web sohbetini ve berber ekranını etkilemez."""
    import time
    bekleme = 5
    while True:
        try:
            asyncio.run(botu.calistir(anahtar))
            return
        except TelegramUnauthorizedError:
            print("Telegram anahtarı geçersiz. .env dosyasını kontrol edin.", file=sys.stderr, flush=True)
            return
        except TelegramConflictError:
            print("Bu Telegram botu başka bir yerde de açık. Diğerini kapatın.", file=sys.stderr, flush=True)
        except Exception as e:  # internet kesilmesi gibi
            print(f"Telegram bağlantısı koptu ({type(e).__name__}), yeniden denenecek.", file=sys.stderr, flush=True)
        time.sleep(bekleme)
        bekleme = min(bekleme * 2, 300)
