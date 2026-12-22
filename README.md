# Berber Randevu Asistanı

Berber dükkânları için Türkçe konuşarak randevu alan bir chatbot. Müşteri günlük diliyle yazar veya sesli mesaj gönderir ("yarın 3 gibi sakal olur mu?"). Bot boş saatleri önerir ve müşteri onaylayınca randevuyu berberin takvimine yazar. Mesajları anlayan yapay zekâ dükkânın kendi bilgisayarında çalışır, mesajlar bir yapay zekâ şirketine gönderilmez.

> **Durum:** Bu proje geliştirme aşamasındadır ve henüz yayına hazır bir ürün değildir. Gerçek bir dükkânda uzun süreli denenmedi. Gizlilik metni bir taslaktır ve hukuki kontrolden geçmedi. Gerçek müşterilerle kullanmadan önce aşağıdaki [Geliştirme durumu](#geliştirme-durumu) bölümüne göz atın.

## Neler yapabiliyor?

**Müşteri**
- Yazarak veya sesli mesajla randevu alma, değiştirme ve iptal etme
- Boş saatleri, fiyatları ve çalışma saatlerini sorma
- Dolu saat için bekleme listesine girme; yer açılınca haber alma
- Randevudan 24 saat ve 1 saat önce hatırlatma
- Saatleri, hizmetleri ve onayı düğmelerle seçebilme
- "Her zamankinden olsun", "geçen seferki gibi" gibi isteklerle önceki işlemi tekrar seçme
- Randevuyu kendi takvimine ekleme ve kayıtlı bilgilerini sohbetten silme

**Berber**
- Telefondan açılan berber ekranı: günün randevuları, onay bekleyenler ve günün toplamı
- Takvimde saat veya gün kapatma; kapalı saatler müşteriye önerilmez
- Birden fazla berber, her birine ayrı takvim ve çalışma saati
- "Önce bana sor" modu: her randevu berber onaylayınca kesinleşir
- Kapıdan gelen müşteriyi ve telefonla arayanı elle ekleme
- Müşteri defteri: ziyaret geçmişi, gelmeme sayısı ve berberin notu
- Sık sorulan sorulara berberin kendi yazdığı cevaplar
- Saat çizelgesi, izin günleri ve mola saatleri
- Gecikince yalnızca saati değişen müşterilere, berber onaylayınca haber gönderme
- Rapor: kazanç, doluluk, yoğun saatler ve gelmeyenler

**Berber, Telegram'dan yazarak**
- "Ahmet'e yarın saat üçe saç kesimi yaz"
- "Cuma 14-16 arasını kapat"
- "Yarın kimler var"
- "Ahmet'in cuma randevusunu iptal et"

## Nasıl çalışıyor?

```
Müşteri (web sohbeti veya Telegram)
        |
   sesli mesajsa: Whisper ile yazıya çevirme (yerel)
        |
   Anlama: Qwen3.5-4B (yerel) + Türkçe tarih ve saat kuralları
        |
   Randevu kodu: boş saat, çakışma, bekleme listesi
        |
   SQLite veritabanı  <->  berber ekranı ve bildirimler
```

Yapay zekâ yalnızca mesajı anlar: niyeti, işlemi, gün ve saat sözlerini bulur. "Haftaya salı" gibi sözleri gerçek tarihe kurallar çevirir. Saatin boş olup olmadığına ve randevunun yazılmasına kod karar verir. Böylece model hiçbir zaman olmayan bir boş saat uyduramaz. Aynı saate aynı anda gelen istekleri de veritabanı tek işlemde karşılar, çift randevu oluşmaz.

Yapay zekâ kapalıysa veya yanıt vermezse bot durmaz, yalnızca kurallarla çalışmaya devam eder.

Geliştirme sırasında yapay zekâyla üretilmiş Türkçe test cümlelerinde yerel model ve kurallar birlikte cümlelerin yaklaşık %82'sini bütün alanlarıyla doğru anladı. Yalnızca kurallarla bu oran %54 idi. Bot randevuyu kaydetmeden önce her zaman özet gösterip onay istediği için müşteri yanlış anlaşılan bilgiyi düzeltebilir.

## Gerekenler

- Windows ve Python 3.11
- [Ollama](https://ollama.com/download) ve Qwen3.5-4B modeli (yaklaşık 3 GB)
- Ekran kartı isteğe bağlıdır. Ekran kartıyla bir mesaj yaklaşık 1 saniyede, yalnızca işlemciyle 5-6 saniyede yanıtlanır.

## Kurulum

Proje klasöründe sırayla çalıştırın:

```powershell
python -m venv .venv
```

```powershell
.\.venv\Scripts\python -m pip install -r gereksinimler.txt
```

```powershell
ollama pull hf.co/unsloth/Qwen3.5-4B-GGUF:Q4_K_M
```

Sesli mesaj için kullanılan Whisper modeli ilk açılışta kendiliğinden indirilir.

## Çalıştırma

```powershell
.\.venv\Scripts\python sunucu.py
```

- Müşteri sohbeti: http://localhost:8000
- Berber ekranı: http://localhost:8000/berber

Berber ekranını ilk açışta bir şifre belirleyin. Kapatmak için pencerede Ctrl+C'ye basın. Randevular `randevu.db` dosyasında tutulur ve her gün `yedek/` klasörüne yedeklenir; son 14 yedek saklanır.

Yapay zekâ bilgisayar açıldıktan sonra ilk kez yüklenirken 2 dakikayı bulabilir. O sırada bot kurallarla yanıt verir.

## Telegram'ı bağlamak

1. Telegram'da **@BotFather** ile konuşma açın ve `/newbot` yazın.
2. Bota bir ad verin, sonra sonu `bot` ile biten bir kullanıcı adı seçin.
3. BotFather uzun bir anahtar verir. Bu anahtar şifre gibidir, kimseyle paylaşmayın.
4. `.env.ornek` dosyasının kopyasını `.env` adıyla oluşturun.
5. Anahtarı `TELEGRAM_ANAHTARI=` satırının sonuna yapıştırıp kaydedin.
6. Sunucuyu yeniden başlatın. "Telegram hazır" yazısını görmelisiniz.
7. Berber ekranında **Ayarlar > Telegram > Kendi Telegram hesabımı bağla** düğmesine basın ve çıkan bağlantıyı telefonunuzda açın.

Berber komutlarını yalnızca bu şekilde bağlanan hesap verebilir. Anahtar yanlışlıkla görünürse BotFather'da `/revoke` ile yenisini alın.

## Telefondan açmak (aynı Wi-Fi)

Önce berber ekranından şifre belirleyin, sonra:

```powershell
.\.venv\Scripts\python sunucu.py --ag
```

Ekranda yazan adresi telefonda açın. Windows güvenlik duvarı sorarsa yalnızca özel ağlara izin verin. Bu bağlantı şifreli değildir, yalnızca güvendiğiniz ağda kullanın. Bu yolda tarayıcılar mikrofona izin vermediği için sesli mesaj düğmesi çalışmaz.

## Seçenekler

| Durum | Komuta eklenecek |
|---|---|
| Berber şifresi unutuldu | `--sifre-sifirla` |
| Yapay zekâ olmadan çalışsın | `--modelsiz` |
| Sesli mesaj kapalı olsun | `--ses-yok` |
| Sesli mesaj daha hızlı olsun (daha çok yanılır) | `--ses-modeli small` |
| Telegram'a bağlanmasın | `--telegram-yok` |
| Başka bir port | `--port 8080` |

Eski bir güne dönmek için sunucuyu kapatın, `yedek/randevu/` içindeki dosyayı `randevu.db` adıyla kopyalayın.

## Testler

```powershell
.\.venv\Scripts\python -m unittest
```

206 otomatik test vardır. Testler geçici veritabanı kullanır, `randevu.db` dosyasına dokunmaz ve yapay zekânın açık olmasını gerektirmez.

## Geliştirme durumu

Uygulama çalışır durumda, ancak henüz bitmiş bir ürün değil:

- **Gizlilik metni taslaktır.** `gizlilik.txt` neyin saklandığını, ne kadar tutulduğunu ve nasıl silindiğini anlatır, ama bir hukukçu tarafından kontrol edilmedi. Gerçek müşteri verisiyle kullanmadan önce KVKK açısından kontrol ettirilmelidir.
- **Gerçek kullanım sınırlı.** Uygulama geliştirme sırasında denendi; gerçek bir dükkânda, gerçek müşterilerle uzun süreli kullanılmadı.
- **Telegram mesajları Telegram'dan geçer.** Yapay zekâ ve veritabanı yereldir, ama Telegram'dan yazılan mesajlar Telegram'ın sunucularından gelir.
- **İnternete açık kullanım için hazır değil.** Telefondan erişim yalnızca aynı Wi-Fi ağında ve şifresiz bağlantıyla çalışır.

Planlanan geliştirmeler arasında gerçek bir dükkânda deneme ve WhatsApp desteği var.

## Kişisel veriler

Müşterinin adı, isteğe bağlı telefonu ve randevu geçmişi saklanır. Ses kayıtları yazıya çevrildikten hemen sonra atılır. Müşteriler gizlilik metnini sohbet sayfasında ve Telegram'da `/gizlilik` ile görebilir, `/verilerimisil` ile bilgilerini silebilir. Web sohbetinde aynı işlem sağ üstteki menüdedir. Ayrıntılar `gizlilik.txt` dosyasındadır.
