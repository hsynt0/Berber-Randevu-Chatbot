"""Takvim, randevu ve müşteri kayıtları. Boş saat hesabı ve çakışma kontrolü yalnızca burada yapılır."""
import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

from anlama import sade

SURUM = 4
ADIM = 30  # dakika: önerilen saatlerin ve berber ekranındaki kutuların aralığı
UFUK = 30  # en fazla kaç gün sonrasına randevu verilir
IPTAL_SINIRI = 60  # dakika: müşteri bundan geç iptal edemez ve değiştiremez
ONAY_SURESI = 60  # dakika: berber isteği çalışma saatleri içinde bu sürede yanıtlamazsa istek düşer
EN_COK_ISTEK = 2  # bir müşterinin aynı anda onay bekleyen isteği
EN_COK_RANDEVU = 4  # bir müşterinin gelecekteki toplam randevusu
TEKLIF_SURESI = 10  # dakika: boşalan saat bekleme listesindeki kişi için bu kadar tutulur
TEKLIF_EN_AZ = 30  # dakika: randevuya bundan az kaldıysa bekleme listesine teklif yapılmaz
SESSIZ = ("22:00", "08:30")  # bu saatlerde kendiliğinden mesaj gönderilmez
BILDIRIM_OMRU = 12  # saat: bu kadar beklemiş bir haber artık gönderilmez
YEDEK_SAYISI = 14
SAKLAMA_GUN = 365  # son randevudan bu kadar sonra müşterinin kişisel bilgisi silinir (gizlilik.txt)

GUN = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
AY = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]

SEMA = [
    """CREATE TABLE berber(
      id INTEGER PRIMARY KEY, ad TEXT NOT NULL, aktif INTEGER NOT NULL DEFAULT 1)""",
    """CREATE TABLE musteri(
      id INTEGER PRIMARY KEY, ad TEXT NOT NULL, telefon TEXT, oturum TEXT UNIQUE, notu TEXT NOT NULL DEFAULT '')""",
    """CREATE TABLE hizmet(
      id INTEGER PRIMARY KEY, ad TEXT NOT NULL, sure INTEGER NOT NULL, fiyat INTEGER NOT NULL,
      aktif INTEGER NOT NULL DEFAULT 1)""",
    """CREATE TABLE calisma(
      berber INTEGER NOT NULL REFERENCES berber(id), gun INTEGER NOT NULL, acik INTEGER NOT NULL,
      acilis TEXT NOT NULL, kapanis TEXT NOT NULL, PRIMARY KEY(berber, gun))""",
    """CREATE TABLE kapali(
      id INTEGER PRIMARY KEY, berber INTEGER NOT NULL REFERENCES berber(id),
      baslangic TEXT NOT NULL, bitis TEXT NOT NULL, UNIQUE(berber, baslangic))""",
    """CREATE TABLE randevu(
      id INTEGER PRIMARY KEY, berber INTEGER NOT NULL REFERENCES berber(id),
      musteri INTEGER REFERENCES musteri(id), oturum TEXT, ad TEXT NOT NULL, telefon TEXT,
      hizmetler TEXT NOT NULL, fiyat INTEGER NOT NULL, baslangic TEXT NOT NULL, bitis TEXT NOT NULL,
      durum TEXT NOT NULL CHECK(durum IN ('bekliyor','aktif','tamam','gelmedi','iptal','reddedildi')),
      kaynak TEXT NOT NULL CHECK(kaynak IN ('bot','esnaf','kapi')),
      eski INTEGER REFERENCES randevu(id), son_onay TEXT)""",
    "CREATE INDEX randevu_zaman ON randevu(berber, durum, baslangic)",
    "CREATE TABLE ayar(anahtar TEXT PRIMARY KEY, deger TEXT NOT NULL)",
    """CREATE TABLE bildirim(
      id INTEGER PRIMARY KEY, oturum TEXT NOT NULL, randevu INTEGER NOT NULL REFERENCES randevu(id),
      tur TEXT NOT NULL, metin TEXT NOT NULL, gonderildi INTEGER NOT NULL DEFAULT 0, UNIQUE(randevu, tur))""",
    "CREATE TABLE konusma(oturum TEXT PRIMARY KEY, durum TEXT NOT NULL)",
]
SEMA3 = [
    "ALTER TABLE randevu ADD COLUMN olusturma TEXT",
    # oturum: müşterinin sohbeti, "esnaf" ise berbere gidecek haber. anahtar aynı haberin iki kez yazılmasını önler.
    """CREATE TABLE bildirim3(
      id INTEGER PRIMARY KEY, oturum TEXT NOT NULL, anahtar TEXT NOT NULL UNIQUE, metin TEXT NOT NULL,
      randevu INTEGER REFERENCES randevu(id), olusturma TEXT NOT NULL, son TEXT NOT NULL,
      gonderildi INTEGER NOT NULL DEFAULT 0)""",
    """INSERT INTO bildirim3(id,oturum,anahtar,metin,randevu,olusturma,son,gonderildi)
      SELECT id,oturum,randevu||':'||tur,metin,randevu,'2026-01-01T00:00','9999-12-31T00:00',gonderildi FROM bildirim""",
    "DROP TABLE bildirim",
    "ALTER TABLE bildirim3 RENAME TO bildirim",
    "CREATE INDEX bildirim_sira ON bildirim(gonderildi, oturum)",
    """CREATE TABLE bekleme(
      id INTEGER PRIMARY KEY, oturum TEXT NOT NULL, ad TEXT NOT NULL, telefon TEXT, hizmetler TEXT NOT NULL,
      berber INTEGER REFERENCES berber(id), gun TEXT NOT NULL, en_erken TEXT NOT NULL, en_gec TEXT NOT NULL,
      durum TEXT NOT NULL DEFAULT 'sirada' CHECK(durum IN ('sirada','teklif','alindi','vazgecti','bitti')),
      teklif_berber INTEGER, teklif_bas TEXT, teklif_bit TEXT, teklif_son TEXT, gecilen TEXT NOT NULL DEFAULT '')""",
    "CREATE INDEX bekleme_sira ON bekleme(durum, gun)",
    "CREATE TABLE esnaf_hesap(telegram INTEGER PRIMARY KEY, ad TEXT NOT NULL)",
]
SEMA4 = ["CREATE TABLE engel(oturum TEXT PRIMARY KEY, ad TEXT NOT NULL, zaman TEXT NOT NULL)"]
ISLEMSIZ = "İşlem belirtilmedi"
DOLDURAN = "('aktif','bekliyor','tamam')"  # bu durumlardaki randevular saati tutar


class Dolu(Exception):
    """İstenen saat artık boş değil."""


class Sinir(Exception):
    """Müşteri aynı anda alabileceği randevu veya istek sayısını doldurdu."""


class Gec(Exception):
    """Müşterinin iptal veya değişiklik süresi geçti."""


def yaz(an):
    return an.strftime("%Y-%m-%dT%H:%M")


def oku(metin):
    return datetime.strptime(metin, "%Y-%m-%dT%H:%M")


def acik_tarih(metin):
    """Sonradan okunacak mesajlar için 'yarın' gibi göreli söz içermeyen tarih."""
    an = oku(metin)
    return f"{an.day} {AY[an.month - 1]} {GUN[an.weekday()]} {an:%H:%M}"


def telefon_duzelt(metin):
    rakam = re.sub(r"\D", "", str(metin or ""))
    if not rakam:
        return None
    rakam = re.sub(r"^(0090|90)(?=\d{10}$)", "", rakam)
    rakam = rakam if rakam.startswith("0") else "0" + rakam
    if not re.fullmatch(r"0\d{10}", rakam):
        raise ValueError("Telefon numarası geçersiz.")
    return rakam


class Veritabani:
    def __init__(self, yol="randevu.db"):
        self.yol = str(Path(yol))
        self._yerel = threading.local()
        with self.baglan(True) as b:
            surum = b.execute("PRAGMA user_version").fetchone()[0]
            if surum > SURUM:
                raise RuntimeError("Veritabanı daha yeni bir sürümle oluşturulmuş.")
            if surum < 2:
                self._kur(b)
            if surum < 3:
                for komut in SEMA3:
                    b.execute(komut)
            if surum < 4:
                for komut in SEMA4:
                    b.execute(komut)
            b.execute(f"PRAGMA user_version={SURUM}")

    @staticmethod
    def _kur(b):
        """Boş dosyayı kurar veya tek berberli eski düzeni tek işlemde yenisine taşır."""
        eski = [r[0] for r in b.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        tasinan = [t for t in ("hizmet", "calisma", "kapali", "randevu", "konusma") if t in eski]
        for t in tasinan:
            b.execute(f"ALTER TABLE {t} RENAME TO eski_{t}")
        b.execute("DROP INDEX IF EXISTS randevu_zaman")
        for komut in SEMA:
            b.execute(komut)
        b.execute("INSERT INTO berber(id,ad) VALUES(1,'Usta')")
        if tasinan:
            b.execute("INSERT INTO hizmet SELECT id,ad,sure,fiyat,aktif FROM eski_hizmet")
            b.execute("INSERT INTO calisma SELECT 1,gun,acik,acilis,kapanis FROM eski_calisma")
            b.execute("INSERT INTO kapali(berber,baslangic,bitis) SELECT 1,baslangic,bitis FROM eski_kapali")
            # Aynı oturumun son adı ve telefonu müşteri defterine geçer
            b.execute("""INSERT INTO musteri(ad,telefon,oturum) SELECT ad,telefon,oturum FROM eski_randevu
                         WHERE id IN (SELECT MAX(id) FROM eski_randevu GROUP BY oturum)""")
            b.execute("""INSERT INTO randevu(id,berber,musteri,oturum,ad,telefon,hizmetler,fiyat,baslangic,bitis,durum,kaynak)
                         SELECT e.id,1,m.id,e.oturum,e.ad,e.telefon,e.hizmetler,e.fiyat,e.baslangic,e.bitis,e.durum,'bot'
                         FROM eski_randevu e JOIN musteri m ON m.oturum=e.oturum""")
            b.execute("INSERT INTO konusma SELECT oturum,durum FROM eski_konusma")
            for t in tasinan:
                b.execute(f"DROP TABLE eski_{t}")
        else:
            b.executemany("INSERT INTO calisma VALUES(1,?,?,?,?)", [(g, int(g != 6), "09:00", "20:00") for g in range(7)])
            b.executemany("INSERT INTO hizmet(ad,sure,fiyat) VALUES(?,?,?)",
                          [("Saç kesimi", 30, 400), ("Sakal tıraşı", 20, 200), ("Fön", 20, 150)])

    @contextmanager
    def baglan(self, kilitle=False):
        ortak = getattr(self._yerel, "b", None)
        if ortak:  # toplu() içindeyiz: her iş ayrı bir kayıt noktasıdır
            ortak.execute("SAVEPOINT tek_is")
            try:
                yield ortak
            except BaseException:
                ortak.execute("ROLLBACK TO tek_is")
                raise
            finally:
                ortak.execute("RELEASE tek_is")
            return
        b = sqlite3.connect(self.yol, timeout=10, isolation_level=None)
        b.row_factory = sqlite3.Row
        try:
            # IMMEDIATE: kontrol ile kayıt arasına başka bir kayıt giremez.
            b.execute("BEGIN IMMEDIATE" if kilitle else "BEGIN")
            yield b
            if b.in_transaction:
                b.execute("COMMIT")
        except BaseException:
            if b.in_transaction:
                b.execute("ROLLBACK")
            raise
        finally:
            b.close()

    @contextmanager
    def toplu(self):
        """Birden fazla işi tek işlemde yapar. kaydet() çağrılmazsa hepsi geri alınır; işler böylece önceden denenebilir."""
        with self.baglan(True) as b:
            kalici = []
            self._yerel.b = b
            try:
                yield SimpleNamespace(kaydet=lambda: kalici.append(True))
            finally:
                self._yerel.b = None
            if not kalici:
                b.execute("ROLLBACK")

    # --- ayarlar ---
    @staticmethod
    def _ayar(b, anahtar, varsayilan=None):
        r = b.execute("SELECT deger FROM ayar WHERE anahtar=?", (anahtar,)).fetchone()
        return r[0] if r else varsayilan

    def ayar(self, anahtar, varsayilan=None):
        with self.baglan() as b:
            return self._ayar(b, anahtar, varsayilan)

    def ayar_yaz(self, anahtar, deger):
        with self.baglan(True) as b:
            b.execute("INSERT INTO ayar VALUES(?,?) ON CONFLICT(anahtar) DO UPDATE SET deger=excluded.deger",
                      (anahtar, str(deger)))

    def bilgiler(self):
        """Berberin müşteri soruları için yazdığı hazır cevaplar: [{"konu", "cevap"}]"""
        return json.loads(self.ayar("bilgiler") or "[]")

    def bilgiler_kaydet(self, liste):
        if not isinstance(liste, list) or len(liste) > 40:
            raise ValueError("En fazla 40 hazır cevap yazılabilir.")
        temiz = [{k: " ".join(str(x.get(k, "")).split()) for k in ("konu", "cevap")} for x in liste]
        temiz = [x for x in temiz if x["cevap"]]
        if any(not 2 <= len(x["konu"]) <= 60 or len(x["cevap"]) > 300 for x in temiz):
            raise ValueError("Konu 2-60 harf, cevap en fazla 300 harf olmalı.")
        self.ayar_yaz("bilgiler", json.dumps(temiz, ensure_ascii=False))

    def ek_bilgi_kaydet(self, metin):
        """Berberin serbestçe yazdığı bilgiler; her satır botun müşteriye verebileceği ayrı bir cevaptır."""
        satirlar = [" ".join(x.split()) for x in str(metin).splitlines() if x.strip()]
        if len(satirlar) > 30 or any(len(x) > 300 for x in satirlar):
            raise ValueError("Ek bilgiler en fazla 30 satır, her satır en fazla 300 harf olabilir.")
        self.ayar_yaz("ek_bilgi", "\n".join(satirlar))

    def ayar_sil(self, anahtar):
        with self.baglan(True) as b:
            b.execute("DELETE FROM ayar WHERE anahtar=?", (anahtar,))

    # --- berberler ---
    @staticmethod
    def _berberler(b, hepsi=False):
        return b.execute("SELECT * FROM berber" + ("" if hepsi else " WHERE aktif=1") + " ORDER BY id").fetchall()

    def berberler(self, hepsi=False):
        with self.baglan() as b:
            return [dict(r) for r in self._berberler(b, hepsi)]

    def berber_kaydet(self, ad, aktif=True, id=None, simdi=None):
        ad = str(ad).strip()
        if not 2 <= len(ad) <= 40:
            raise ValueError("Berber adı 2-40 harf olmalı.")
        with self.baglan(True) as b:
            if any(sade(r["ad"]) == sade(ad) and r["id"] != id for r in self._berberler(b, True)):
                raise ValueError("Bu adda bir berber zaten var.")
            if id is None:
                id = b.execute("INSERT INTO berber(ad) VALUES(?)", (ad,)).lastrowid
                b.execute("INSERT INTO calisma SELECT ?,gun,acik,acilis,kapanis FROM calisma"
                          " WHERE berber=(SELECT MIN(id) FROM berber)", (id,))
                return id
            if not aktif:
                if not [r for r in self._berberler(b) if r["id"] != id]:
                    raise ValueError("En az bir berber açık olmalı.")
                if b.execute("SELECT 1 FROM randevu WHERE berber=? AND durum IN ('aktif','bekliyor') AND bitis>?",
                             (id, yaz(simdi or datetime.now()))).fetchone():
                    raise ValueError("Bu berberin gelecek randevuları var. Önce onları iptal edin.")
            b.execute("UPDATE berber SET ad=?,aktif=? WHERE id=?", (ad, int(bool(aktif)), id))
            return id

    # --- hizmet ve çalışma saatleri ---
    def hizmetler(self, hepsi=False):
        with self.baglan() as b:
            return [dict(r) for r in b.execute(
                "SELECT * FROM hizmet" + ("" if hepsi else " WHERE aktif=1") + " ORDER BY id")]

    def hizmet_kaydet(self, ad, sure, fiyat, aktif=True, id=None):
        ad = str(ad).strip()
        sure, fiyat = int(sure), int(fiyat)
        if not 1 <= len(ad) <= 40 or not 5 <= sure <= 480 or not 0 <= fiyat <= 1_000_000:
            raise ValueError("Hizmet adı, süresi veya fiyatı geçersiz.")
        with self.baglan(True) as b:
            if id is None:
                b.execute("INSERT INTO hizmet(ad,sure,fiyat,aktif) VALUES(?,?,?,?)", (ad, sure, fiyat, int(bool(aktif))))
            else:
                b.execute("UPDATE hizmet SET ad=?,sure=?,fiyat=?,aktif=? WHERE id=?",
                          (ad, sure, fiyat, int(bool(aktif)), int(id)))

    def calisma(self, berber=None):
        """Bir berberin saatleri; berber verilmezse dükkânın genel açılış ve kapanışı."""
        with self.baglan() as b:
            if berber is not None:
                return [dict(r) for r in b.execute("SELECT * FROM calisma WHERE berber=? ORDER BY gun", (berber,))]
            sonuc = []
            for g in range(7):
                s = b.execute("SELECT c.* FROM calisma c JOIN berber u ON u.id=c.berber"
                              " WHERE u.aktif=1 AND c.gun=? AND c.acik=1", (g,)).fetchall()
                sonuc.append({"gun": g, "acik": int(bool(s)), "acilis": min((r["acilis"] for r in s), default=""),
                              "kapanis": max((r["kapanis"] for r in s), default="")})
            return sonuc

    def calisma_kaydet(self, berber, gun, acik, acilis, kapanis):
        a, k = time.fromisoformat(acilis), time.fromisoformat(kapanis)
        if not 0 <= int(gun) <= 6 or a >= k:
            raise ValueError("Kapanış saati açılıştan sonra olmalı.")
        with self.baglan(True) as b:
            b.execute("UPDATE calisma SET acik=?,acilis=?,kapanis=? WHERE berber=? AND gun=?",
                      (int(bool(acik)), a.strftime("%H:%M"), k.strftime("%H:%M"), int(berber), int(gun)))

    @staticmethod
    def _mesai(b, gun, berber):
        r = b.execute("SELECT * FROM calisma WHERE berber=? AND gun=?", (berber, gun.weekday())).fetchone()
        if not r or not r["acik"]:
            return None
        return (datetime.combine(gun, time.fromisoformat(r["acilis"])),
                datetime.combine(gun, time.fromisoformat(r["kapanis"])))

    def _adaylar(self, b, berber=None):
        return [r["id"] for r in self._berberler(b) if berber is None or r["id"] == berber]

    def acik_mi(self, gun, berber=None):
        with self.baglan() as b:
            return any(self._mesai(b, gun, u) for u in self._adaylar(b, berber))

    # --- müsaitlik ---
    @staticmethod
    def _grup(b, id):
        """Değiştirilen randevu, aslı ve onay bekleyen değişiklikleri birbirine engel sayılmaz."""
        if id is None:
            return []
        r = b.execute("SELECT id,eski FROM randevu WHERE id=?", (id,)).fetchone()
        asil = (r["eski"] or r["id"]) if r else id
        return [x[0] for x in b.execute("SELECT id FROM randevu WHERE id IN (?,?) OR eski=?", (id, asil, asil))]

    def _cakisan(self, b, berber, bas, bit, haric=None, teklif=None):
        """teklif: bekleme listesinde bu kaydın tuttuğu saat engel sayılmaz."""
        p = (berber, yaz(bit), yaz(bas))
        grup = self._grup(b, haric)
        r = b.execute(f"SELECT 1 FROM randevu WHERE berber=? AND durum IN {DOLDURAN} AND baslangic<? AND bitis>?"
                      f" AND id NOT IN ({','.join('?' * len(grup))})", (*p, *grup)).fetchone()
        return bool(r or b.execute("SELECT 1 FROM kapali WHERE berber=? AND baslangic<? AND bitis>?", p).fetchone()
                    or b.execute("SELECT 1 FROM bekleme WHERE durum='teklif' AND teklif_berber=? AND teklif_bas<?"
                                 " AND teklif_bit>? AND id IS NOT ?", (*p, teklif)).fetchone())

    def _neden(self, b, berber, bas, sure, simdi, haric=None):
        """Saat bu berberde uygunsa None, değilse nedeni."""
        bit = bas + timedelta(minutes=sure)
        if bas <= simdi:
            return "gecmis"
        if bas.date() > simdi.date() + timedelta(days=UFUK):
            return "uzak"
        m = self._mesai(b, bas.date(), berber)
        if not m:
            return "kapali_gun"
        if bas < m[0] or bit > m[1]:
            return "mesai_disi"
        return "dolu" if self._cakisan(b, berber, bas, bit, haric) else None

    def _uygun_berber(self, b, bas, sure, simdi, haric=None, berber=None):
        """(boş ilk berber, None) veya (None, neden)"""
        nedenler = []
        for u in self._adaylar(b, berber):
            neden = self._neden(b, u, bas, sure, simdi, haric)
            if neden is None:
                return u, None
            nedenler.append(neden)
        return None, next((n for n in ("dolu", "mesai_disi", "gecmis", "uzak") if n in nedenler), "kapali_gun")

    def uygun_berber(self, bas, sure, simdi, haric=None, berber=None):
        with self.baglan() as b:
            return self._uygun_berber(b, bas, sure, simdi, haric, berber)

    def bos_saatler(self, gun, sure, simdi, haric=None, berber=None):
        with self.baglan() as b:
            sonuc = set()
            for u in self._adaylar(b, berber):
                m = self._mesai(b, gun, u)
                an = m and m[0]
                while m and an < m[1]:
                    if an not in sonuc and self._neden(b, u, an, sure, simdi, haric) is None:
                        sonuc.add(an)
                    an += timedelta(minutes=ADIM)
            return sorted(sonuc)

    # --- müşteri defteri ---
    @staticmethod
    def _musteri(b, ad, telefon, oturum=None, id=None):
        if id is not None:
            if not b.execute("SELECT 1 FROM musteri WHERE id=?", (id,)).fetchone():
                raise ValueError("Müşteri bulunamadı.")
            return id
        if oturum:
            r = b.execute("SELECT id FROM musteri WHERE oturum=?", (oturum,)).fetchone()
            if r:
                b.execute("UPDATE musteri SET telefon=COALESCE(?,telefon) WHERE id=?", (telefon, r["id"]))
                return r["id"]
            # Sohbette yazılan telefon doğrulanmış değil; mevcut bir müşteriyle kendiliğinden birleştirilmez.
        elif telefon:
            r = b.execute("SELECT id FROM musteri WHERE telefon=? ORDER BY id", (telefon,)).fetchone()
            if r:
                return r["id"]
        return b.execute("INSERT INTO musteri(ad,telefon,oturum) VALUES(?,?,?)", (ad, telefon, oturum)).lastrowid

    def musteriler(self, ara=""):
        with self.baglan() as b:
            liste = [dict(r) for r in b.execute(
                "SELECT m.id,m.ad,m.telefon,m.notu,m.oturum,EXISTS(SELECT 1 FROM engel e WHERE e.oturum=m.oturum) engelli,COUNT(CASE WHEN r.durum IN ('aktif','tamam') THEN 1 END) randevu,"
                " COUNT(CASE WHEN r.durum='gelmedi' THEN 1 END) gelmedi"
                " FROM musteri m LEFT JOIN randevu r ON r.musteri=m.id GROUP BY m.id")]
        aranan, rakam = sade(str(ara)), re.sub(r"\D", "", str(ara))
        return sorted((m for m in liste if aranan in sade(m["ad"]) or (rakam and rakam in (m["telefon"] or ""))),
                      key=lambda m: sade(m["ad"]))[:100]

    def musteri_bul(self, oturum):
        with self.baglan() as b:
            r = b.execute("SELECT id FROM musteri WHERE oturum=?", (oturum,)).fetchone()
            return r and r["id"]

    def oturum_sil(self, oturum):
        """Randevu almamış birinin yarım konuşmasını ve sıradaki kayıtlarını siler."""
        with self.baglan(True) as b:
            for tablo in ("bildirim", "bekleme", "konusma"):
                b.execute(f"DELETE FROM {tablo} WHERE oturum=?", (oturum,))
            self._engel_adsiz(b, oturum)

    # --- engelleme ---
    @staticmethod
    def _engel_adsiz(b, oturum):
        """Bilgisi silinen kişinin engeli kalır, adı silinir. Yoksa "verilerimi sil" demek engeli kaldırırdı."""
        b.execute("UPDATE engel SET ad='Silinmiş müşteri' WHERE oturum=?", (oturum,))

    def engelle(self, oturum, ad, simdi):
        """Kişinin mesajlarını kapatır ve bekleme listesinden çıkarır. Var olan randevusuna dokunmaz."""
        with self.baglan(True) as b:
            if any(oturum == f"tg-{r['telegram']}" for r in b.execute("SELECT telegram FROM esnaf_hesap")):
                raise ValueError("Bu hesap dükkâna bağlı, engellenemez.")
            b.execute("INSERT INTO engel VALUES(?,?,?) ON CONFLICT(oturum) DO NOTHING",
                      (oturum, " ".join(str(ad).split())[:60] or "Adı bilinmiyor", yaz(simdi)))
            b.execute("UPDATE bekleme SET durum='vazgecti' WHERE oturum=? AND durum IN ('sirada','teklif')", (oturum,))

    def engel_kaldir(self, oturum):
        with self.baglan(True) as b:
            return b.execute("DELETE FROM engel WHERE oturum=?", (oturum,)).rowcount == 1

    def engelli_mi(self, oturum):
        with self.baglan() as b:
            return b.execute("SELECT 1 FROM engel WHERE oturum=?", (oturum,)).fetchone() is not None

    def engelliler(self):
        with self.baglan() as b:
            return [dict(r) for r in b.execute("SELECT * FROM engel ORDER BY zaman DESC")]

    def musteri_gecmisi(self, id):
        with self.baglan() as b:
            return [dict(r) for r in b.execute(
                "SELECT r.id,r.hizmetler,r.fiyat,r.baslangic,r.durum,u.ad berber_adi FROM randevu r"
                " JOIN berber u ON u.id=r.berber WHERE r.musteri=? ORDER BY r.baslangic DESC LIMIT 50", (id,))]

    def musteri_notu(self, id, notu):
        with self.baglan(True) as b:
            b.execute("UPDATE musteri SET notu=? WHERE id=?", (str(notu).strip()[:500], id))

    # --- randevu ---
    @staticmethod
    def _ekle(b, **alan):
        return b.execute(f"INSERT INTO randevu({','.join(alan)}) VALUES({','.join('?' * len(alan))})",
                         tuple(alan.values())).lastrowid

    @staticmethod
    def _ozet(hizmetler):
        return {"hizmetler": " + ".join(h["ad"] for h in hizmetler) or ISLEMSIZ, "fiyat": sum(h["fiyat"] for h in hizmetler)}

    @staticmethod
    def _bildir(b, oturum, anahtar, metin, simdi, randevu=None, son=None):
        """Gidecek mesajı, onu doğuran değişiklikle aynı işlemde sıraya koyar."""
        if oturum:
            b.execute("INSERT OR IGNORE INTO bildirim(oturum,anahtar,metin,randevu,olusturma,son) VALUES(?,?,?,?,?,?)",
                      (oturum, anahtar, metin, randevu, yaz(simdi),
                       son or yaz(simdi + timedelta(hours=BILDIRIM_OMRU if oturum == "esnaf" else 24 * 7))))

    def _onay_sonu(self, b, berber, bas, simdi):
        """Süre yalnızca berberin çalıştığı saatlerde işler; gece gelen istek sabah da yanıtlanabilir."""
        for g in range(UFUK + 1):
            m = self._mesai(b, simdi.date() + timedelta(days=g), berber)
            if m and simdi < m[1]:
                return yaz(min(max(simdi, m[0]) + timedelta(minutes=ONAY_SURESI), bas))
        return yaz(bas)

    def randevu_olustur(self, oturum, ad, telefon, hizmetler, bas, simdi, degisen=None, berber=None):
        """Müşterinin onayladığı randevuyu yazar. degisen verilirse o randevunun yerine geçer."""
        with self.baglan(True) as b:
            return self._randevu_olustur(b, oturum, ad, telefon, hizmetler, bas, simdi, degisen, berber)

    def _randevu_olustur(self, b, oturum, ad, telefon, hizmetler, bas, simdi, degisen, berber):
        sure = sum(h["sure"] for h in hizmetler)
        eski = None
        if degisen is not None:
            eski = b.execute("SELECT * FROM randevu WHERE id=? AND oturum=? AND durum IN ('aktif','bekliyor')",
                             (degisen, oturum)).fetchone()
            if not eski:
                raise Dolu
        # Onay bekleyen bir değişiklik yeniden değiştirilirse asıl randevu korunur
        asil = eski and (eski["eski"] or (eski["id"] if eski["durum"] == "aktif" else None))
        if asil:
            r = b.execute("SELECT * FROM randevu WHERE id=?", (asil,)).fetchone()
            if self.gec_mi(r, simdi):
                raise Gec
        secilen, neden = self._uygun_berber(b, bas, sure, simdi, degisen, berber)
        if neden:
            raise Dolu
        onayli = self._ayar(b, "once_sor", "0") == "1"
        if not eski:
            sayi = dict(b.execute("SELECT durum,COUNT(*) FROM randevu WHERE oturum=? AND baslangic>?"
                                  " AND durum IN ('aktif','bekliyor') GROUP BY durum", (oturum, yaz(simdi))).fetchall())
            if sum(sayi.values()) >= EN_COK_RANDEVU or (onayli and sayi.get("bekliyor", 0) >= EN_COK_ISTEK):
                raise Sinir
        else:
            b.execute("UPDATE randevu SET durum='iptal' WHERE durum='bekliyor' AND (id=? OR eski=?)",
                      (eski["id"], asil or eski["id"]))
            if asil and not onayli:
                b.execute("UPDATE randevu SET durum='iptal' WHERE id=? AND durum='aktif'", (asil,))
        durum = "bekliyor" if onayli else "aktif"
        id = self._ekle(
            b, berber=secilen, musteri=self._musteri(b, ad, telefon, oturum), oturum=oturum, ad=ad,
            telefon=telefon, **self._ozet(hizmetler), baslangic=yaz(bas),
            bitis=yaz(bas + timedelta(minutes=sure)), durum=durum, kaynak="bot",
            eski=asil if onayli else None, olusturma=yaz(simdi),
            son_onay=self._onay_sonu(b, secilen, bas, simdi) if onayli else None)
        berber_adi = b.execute("SELECT ad FROM berber WHERE id=?", (secilen,)).fetchone()[0]
        self._bildir(b, "esnaf", f"{id}:yeni", ("Onayınızı bekliyor" if onayli else "Randevu değişti" if eski
                     else "Yeni randevu") + f": {acik_tarih(yaz(bas))}, {ad}, {self._ozet(hizmetler)['hizmetler']}, "
                     f"{berber_adi}" + (f", {telefon}" if telefon else ""), simdi, id)
        return {"id": id, "berber": secilen, "durum": durum}

    def esnaf_randevu(self, berber, hizmetler, bas, simdi, ad="", telefon=None, musteri=None, kaynak="esnaf", sure=0):
        """Berberin elle eklediği randevu. Çalışma saati aranmaz ama çakışmaya izin verilmez.

        sure: ayrılacak en az dakika; verilmişse işlem belirtilmeden de yazılır (fiyatı 0 olur).
        """
        ad, telefon = str(ad or "").strip()[:40], telefon_duzelt(telefon)
        if not hizmetler and not sure:
            raise ValueError("En az bir hizmet seçin.")
        if not simdi.date() <= bas.date() <= simdi.date() + timedelta(days=365):
            raise ValueError("Geçmiş bir güne randevu eklenemez.")
        if kaynak == "esnaf" and not ad and musteri is None:
            raise ValueError("Müşterinin adını yazın.")
        bit = bas + timedelta(minutes=max(sure, sum(h["sure"] for h in hizmetler)))
        with self.baglan(True) as b:
            if berber not in self._adaylar(b):
                raise ValueError("Berber bulunamadı.")
            self._teklifi_dusur(b, berber, bas, bit, simdi)
            if self._cakisan(b, berber, bas, bit):
                raise Dolu
            if musteri is not None or ad or telefon:
                musteri = self._musteri(b, ad or "İsimsiz", telefon, id=musteri)
                kayit = b.execute("SELECT * FROM musteri WHERE id=?", (musteri,)).fetchone()
                ad, telefon = ad or kayit["ad"], telefon or kayit["telefon"]
            return self._ekle(b, berber=berber, musteri=musteri, ad=ad or "Kapıdan gelen", telefon=telefon,
                              **self._ozet(hizmetler), baslangic=yaz(bas), bitis=yaz(bit), durum="aktif", kaynak=kaynak,
                              olusturma=yaz(simdi))

    def karar_ver(self, id, onay, simdi):
        """Bekleyen isteği onaylar veya reddeder. Zaten karara bağlandıysa False döner."""
        with self.baglan(True) as b:
            return self._karar(b, id, onay, simdi)

    def _karar(self, b, id, onay, simdi, sure_doldu=False):
        r = b.execute("SELECT * FROM randevu WHERE id=? AND durum='bekliyor'", (id,)).fetchone()
        if not r or (onay and r["baslangic"] <= yaz(simdi)):
            return False
        b.execute("UPDATE randevu SET durum=? WHERE id=?", ("aktif" if onay else "reddedildi", id))
        zaman = f"{acik_tarih(r['baslangic'])}, {r['hizmetler']}"
        if onay:
            if r["eski"]:
                b.execute("UPDATE randevu SET durum='iptal' WHERE id=? AND durum='aktif'", (r["eski"],))
            self._bildir(b, r["oturum"], f"{id}:onay", f"Randevunuz onaylandı: {zaman}. Görüşmek üzere.", simdi, id)
            return True
        eski_duruyor = r["eski"] and b.execute("SELECT 1 FROM randevu WHERE id=? AND durum='aktif'", (r["eski"],)).fetchone()
        metin = (f"{zaman} isteğinize zamanında yanıt gelmedi, bu yüzden kapattım." if sure_doldu
                 else f"{zaman} isteğiniz dükkâna uymadı.")
        self._bildir(b, r["oturum"], f"{id}:red", metin + (
            " Önceki randevunuz olduğu gibi duruyor." if eski_duruyor
            else " Başka bir saat isterseniz yazmanız yeterli."), simdi, id)
        return True

    def suresi_dolanlar(self, simdi):
        """Berberin zamanında yanıtlamadığı istekleri kapatır ve saatlerini açar."""
        with self.baglan(True) as b:
            idler = [r["id"] for r in b.execute(
                "SELECT id FROM randevu WHERE durum='bekliyor' AND son_onay<=?", (yaz(simdi),))]
            return sum(self._karar(b, i, False, simdi, True) for i in idler)

    def randevu(self, id):
        with self.baglan() as b:
            r = b.execute("SELECT * FROM randevu WHERE id=?", (id,)).fetchone()
            return r and dict(r)

    def randevularim(self, oturum, simdi):
        with self.baglan() as b:
            return [dict(r) for r in b.execute(
                "SELECT r.*,u.ad berber_adi FROM randevu r JOIN berber u ON u.id=r.berber"
                " WHERE r.oturum=? AND r.durum IN ('aktif','bekliyor') AND r.baslangic>? ORDER BY r.baslangic,r.id",
                (oturum, yaz(simdi)))]

    def musteri_karti(self, oturum, simdi):
        """Müşterinin adı ve geçmiş randevuları, yeniden eskiye. Yalnızca bu hesaptan alınanlar; berberin notu verilmez."""
        with self.baglan() as b:
            m = b.execute("SELECT ad FROM musteri WHERE oturum=?", (oturum,)).fetchone()
            return {"ad": m and m["ad"], "gecmis": [dict(r) for r in b.execute(
                "SELECT r.*,u.ad berber_adi FROM randevu r JOIN berber u ON u.id=r.berber"
                " WHERE r.oturum=? AND r.durum IN ('aktif','tamam') AND r.baslangic<=? ORDER BY r.baslangic DESC LIMIT 30",
                (oturum, yaz(simdi)))]}

    @staticmethod
    def gec_mi(r, simdi):
        """Onaylanmış randevuya çok az kaldıysa müşteri artık değiştiremez."""
        return r["durum"] == "aktif" and oku(r["baslangic"]) - simdi < timedelta(minutes=IPTAL_SINIRI)

    def gecikme_bildir(self, oturum, mesaj, dk, simdi):
        """Müşterinin bugünkü randevusuna geç kalacağını esnafa iletir; randevusu yoksa None döner."""
        with self.baglan(True) as b:
            r = b.execute("SELECT * FROM randevu WHERE oturum=? AND durum IN ('aktif','bekliyor') AND bitis>? AND baslangic<?"
                          " ORDER BY baslangic", (oturum, yaz(simdi), yaz(datetime.combine(simdi.date() + timedelta(days=1), time())))).fetchone()
            if not r:
                return None
            onceki = b.execute("SELECT COUNT(*) FROM bildirim WHERE randevu=? AND anahtar LIKE ?", (r["id"], "%:gecikme:%")).fetchone()[0]
            if onceki < 6:  # art arda yazan biri esnafı mesaja boğmasın
                self._bildir(b, "esnaf", f"{r['id']}:gecikme:{onceki}",
                             f"{r['ad']}, bugün {r['baslangic'][11:]} randevusuna " + (f"yaklaşık {dk} dakika" if dk else "")
                             + f"{' ' if dk else ''}geç kalacak ({r['hizmetler']})." + (f" Telefon: {r['telefon']}." if r["telefon"] else "")
                             + f"\nMüşterinin yazdığı: \"{mesaj[:200]}\"" + ("" if dk else "\nKaç dakika olduğunu soruyorum."), simdi, r["id"])
            return dict(r)

    def musteri_iptal(self, id, oturum, simdi):
        with self.baglan(True) as b:
            r = b.execute("SELECT * FROM randevu WHERE id=? AND oturum=? AND durum IN ('aktif','bekliyor')",
                          (id, oturum)).fetchone()
            if not r:
                return False
            if self.gec_mi(r, simdi):
                raise Gec
            b.execute("UPDATE randevu SET durum='iptal' WHERE id=? OR (eski=? AND durum='bekliyor')", (id, id))
            self._bildir(b, "esnaf", f"{id}:musteri_iptal", f"Müşteri iptal etti: {acik_tarih(r['baslangic'])}, {r['ad']}, "
                         f"{r['hizmetler']}", simdi, id)
            return True

    def esnaf_iptal(self, id, simdi):
        with self.baglan(True) as b:
            r = b.execute("SELECT * FROM randevu WHERE id=? AND durum='aktif'", (id,)).fetchone()
            if not r:
                return False
            b.execute("UPDATE randevu SET durum='iptal' WHERE id=?", (id,))
            self._bildir(b, r["oturum"], f"{id}:esnaf_iptal", f"Üzgünüz, {acik_tarih(r['baslangic'])} randevunuz "
                         f"({r['hizmetler']}) dükkân tarafından iptal edildi. Yeni bir saat için yazabilirsiniz.", simdi, id)
            return True

    def esnaf_geri_al(self, idler, simdi):
        """Berberin az önce yazdırdığı randevuları kaldırır; biri bile değişmişse hiçbirine dokunmaz. Kalkanların adlarını döner.

        Kayıt silinmez, iptal olur: silinen numara yeniden kullanılır, eski "Geri al" düğmesi başka randevuya denk gelebilirdi.
        """
        with self.baglan(True) as b:
            liste = [b.execute("SELECT * FROM randevu WHERE id=? AND durum='aktif' AND kaynak='esnaf' AND oturum IS NULL AND baslangic>?",
                               (id, yaz(simdi))).fetchone() for id in idler]
            if not liste or None in liste:
                return []
            for r in liste:
                b.execute("UPDATE randevu SET durum='iptal' WHERE id=?", (r["id"],))
                # Bu randevuyla açılmış, başka kaydı olmayan müşteri de defterden çıkar ("Yasine" gibi yanlış bir ad kalmasın)
                if b.execute("SELECT 1 FROM musteri m WHERE id=? AND oturum IS NULL AND telefon IS NULL AND notu='' AND NOT EXISTS"
                             " (SELECT 1 FROM randevu WHERE musteri=m.id AND id<>?)", (r["musteri"], r["id"])).fetchone():
                    b.execute("UPDATE randevu SET musteri=NULL,ad='Geri alınan' WHERE id=?", (r["id"],))
                    b.execute("DELETE FROM musteri WHERE id=?", (r["musteri"],))
            return [r["ad"] for r in liste]

    def esnaf_islem_yaz(self, id, hizmetler, simdi):
        """İşlemi belirtilmeden yazılan randevuya işlemi ekler. Süre yetmezse uzar; arkası doluysa Dolu."""
        with self.baglan(True) as b:
            r = b.execute("SELECT * FROM randevu WHERE id=? AND durum='aktif' AND hizmetler=?", (id, ISLEMSIZ)).fetchone()
            if not r:
                return None
            bas = oku(r["baslangic"])
            bit = max(oku(r["bitis"]), bas + timedelta(minutes=sum(h["sure"] for h in hizmetler)))
            if bit > oku(r["bitis"]):
                self._teklifi_dusur(b, r["berber"], bas, bit, simdi)
            if self._cakisan(b, r["berber"], bas, bit, id):
                raise Dolu
            o = self._ozet(hizmetler)
            b.execute("UPDATE randevu SET hizmetler=?,fiyat=?,bitis=? WHERE id=?", (o["hizmetler"], o["fiyat"], yaz(bit), id))
            return {**dict(r), **o, "bitis": yaz(bit)}

    def esnaf_tasi(self, id, bas, simdi):
        """Berberin başka saate aldığı randevu. Eskisi iptal olur, yenisi aynı işlemde yazılır; müşteriye haber gider."""
        if not simdi < bas <= simdi + timedelta(days=365):
            raise ValueError("Geçmiş bir saate alınamaz.")
        with self.baglan(True) as b:
            r = b.execute("SELECT * FROM randevu WHERE id=? AND durum='aktif'", (id,)).fetchone()
            if not r:
                return False
            bit = bas + (oku(r["bitis"]) - oku(r["baslangic"]))
            self._teklifi_dusur(b, r["berber"], bas, bit, simdi)
            if self._cakisan(b, r["berber"], bas, bit, id):
                raise Dolu
            b.execute("UPDATE randevu SET durum='iptal' WHERE id=? OR (eski=? AND durum='bekliyor')", (id, id))
            alan = {k: r[k] for k in r.keys() if k not in ("id", "eski", "son_onay")}
            yeni = self._ekle(b, **{**alan, "baslangic": yaz(bas), "bitis": yaz(bit), "olusturma": yaz(simdi)})
            self._bildir(b, r["oturum"], f"{yeni}:esnaf_tasi", f"{acik_tarih(r['baslangic'])} randevunuz ({r['hizmetler']}) dükkân "
                         f"tarafından {acik_tarih(yaz(bas))} saatine alındı. Uymuyorsa buradan değiştirebilirsiniz.", simdi, yeni)
            return True

    def durum_isaretle(self, id, durum, simdi):
        """Randevuyu geldi/gelmedi diye işaretler veya işareti geri alır."""
        if durum not in ("aktif", "tamam", "gelmedi"):
            raise ValueError("Durum geçersiz.")
        with self.baglan(True) as b:
            r = b.execute("SELECT * FROM randevu WHERE id=? AND durum IN ('aktif','tamam','gelmedi')", (id,)).fetchone()
            if not r:
                return False
            if oku(r["baslangic"]).date() > simdi.date():
                raise ValueError("Henüz günü gelmemiş bir randevu işaretlenemez.")
            if r["durum"] == "gelmedi" and durum != "gelmedi" and \
                    self._cakisan(b, r["berber"], oku(r["baslangic"]), oku(r["bitis"]), id):
                raise Dolu
            b.execute("UPDATE randevu SET durum=? WHERE id=?", (durum, id))
            return True

    # --- müşteriye giden mesajlar ---
    def bildirim_al(self, oturum, simdi):
        """Web sohbetinin bekleyen mesajlarını verir ve gönderildi sayar. Vakti geçmiş olanlar verilmez."""
        with self.baglan(True) as b:
            liste = b.execute("SELECT id,metin FROM bildirim WHERE oturum=? AND gonderildi=0 AND son>? ORDER BY id",
                              (oturum, yaz(simdi))).fetchall()
            b.executemany("UPDATE bildirim SET gonderildi=1 WHERE id=?", [(r["id"],) for r in liste])
            return [r["metin"] for r in liste]

    def bildirim_bekleyen(self, simdi):
        """Telegram'dan gönderilecek mesajlar: müşteriler (tg-...) ve esnaf."""
        with self.baglan() as b:
            return [dict(r) for r in b.execute(
                "SELECT n.*,r.durum randevu_durumu FROM bildirim n LEFT JOIN randevu r ON r.id=n.randevu"
                " WHERE n.gonderildi=0 AND n.son>? AND (n.oturum LIKE 'tg-%' OR n.oturum='esnaf') ORDER BY n.id LIMIT 50",
                (yaz(simdi),))]

    def bildirim_bitti(self, id):
        with self.baglan(True) as b:
            b.execute("UPDATE bildirim SET gonderildi=1 WHERE id=?", (id,))

    @staticmethod
    def _sessiz(simdi):
        s = simdi.strftime("%H:%M")
        return s >= SESSIZ[0] or s < SESSIZ[1]

    def hatirlatma_uret(self, simdi):
        """Randevudan 24 ve 1 saat önce haber. Bilgisayar kapalıyken vakti geçen hatırlatma üretilmez."""
        with self.baglan(True) as b:
            for saat, pencere, soz in ((24, 4 * 60, "yarın"), (1, 30, "yaklaşık bir saat sonra")):
                if saat == 24 and self._sessiz(simdi):
                    continue
                for r in b.execute(
                        "SELECT * FROM randevu WHERE durum='aktif' AND oturum IS NOT NULL AND baslangic<=? AND baslangic>?",
                        (yaz(simdi + timedelta(hours=saat)),
                         yaz(simdi + timedelta(hours=saat, minutes=-pencere)))).fetchall():
                    # Randevu zaten bu süreden daha yakına alınmışsa hemen hatırlatmanın anlamı yok
                    if (r["olusturma"] or "") > yaz(oku(r["baslangic"]) - timedelta(hours=saat)):
                        continue
                    self._bildir(b, r["oturum"], f"{r['id']}:hatirlat{saat}",
                                 f"Hatırlatma: {soz} randevunuz var. {acik_tarih(r['baslangic'])}, {r['hizmetler']}."
                                 + (" Gelemeyecekseniz \"iptal\" yazmanız yeterli." if saat == 24 else ""),
                                 simdi, r["id"], r["baslangic"])

    # --- bekleme listesi ---
    def _teklifi_dusur(self, b, berber, bas, bit, simdi):
        """Berber saati kendisi kullanmak isterse teklif geri alınır, müşteri sırasını korur."""
        for t in b.execute("SELECT * FROM bekleme WHERE durum='teklif' AND teklif_berber=? AND teklif_bas<? AND teklif_bit>?",
                           (berber, yaz(bit), yaz(bas))).fetchall():
            self._bildir(b, t["oturum"], f"bekleme{t['id']}:geri:{t['teklif_bas']}",
                         f"Üzgünüm, {acik_tarih(t['teklif_bas'])} dükkân tarafından kapatıldı. Sıranız duruyor.", simdi)
            b.execute("UPDATE bekleme SET durum='sirada',gecilen=gecilen||?||' ' WHERE id=?", (t["teklif_bas"], t["id"]))

    def beklemeye_al(self, oturum, ad, telefon, hizmetler, gun, en_erken, en_gec, berber=None):
        """Aynı gün için yeni istek eskisinin yerine geçer. en_erken ve en_gec başlangıç saatleridir."""
        with self.baglan(True) as b:
            b.execute("UPDATE bekleme SET durum='vazgecti' WHERE oturum=? AND gun=? AND durum IN ('sirada','teklif')",
                      (oturum, gun.isoformat()))
            if b.execute("SELECT COUNT(*) FROM bekleme WHERE oturum=? AND durum IN ('sirada','teklif')",
                         (oturum,)).fetchone()[0] >= EN_COK_ISTEK:
                raise Sinir
            b.execute("INSERT INTO bekleme(oturum,ad,telefon,hizmetler,berber,gun,en_erken,en_gec) VALUES(?,?,?,?,?,?,?,?)",
                      (oturum, ad, telefon, json.dumps([h["id"] for h in hizmetler]), berber, gun.isoformat(),
                       en_erken, en_gec))

    def beklemeden_cik(self, oturum):
        with self.baglan(True) as b:
            return b.execute("UPDATE bekleme SET durum='vazgecti' WHERE oturum=? AND durum IN ('sirada','teklif')",
                             (oturum,)).rowcount

    def bekleme_listesi(self, simdi):
        with self.baglan() as b:
            hizmet = {r["id"]: r["ad"] for r in b.execute("SELECT * FROM hizmet")}
            return [{**dict(r), "hizmetler": " + ".join(hizmet.get(i, "?") for i in json.loads(r["hizmetler"]))}
                    for r in b.execute("SELECT w.*,u.ad berber_adi FROM bekleme w LEFT JOIN berber u ON u.id=w.berber"
                                       " WHERE w.durum IN ('sirada','teklif') AND w.gun>=? ORDER BY w.gun,w.id",
                                       (simdi.date().isoformat(),))]

    def bekleme_isle(self, simdi):
        """Süresi dolan teklifleri kapatır, boşalan saatleri sıradaki uygun kişiye teklif eder."""
        with self.baglan(True) as b:
            for t in b.execute("SELECT * FROM bekleme WHERE durum='teklif' AND teklif_son<=?", (yaz(simdi),)).fetchall():
                b.execute("UPDATE bekleme SET durum='bitti' WHERE id=?", (t["id"],))
                self._bildir(b, t["oturum"], f"bekleme{t['id']}:bitti", f"{acik_tarih(t['teklif_bas'])} için yanıt "
                             "alamadım, saati sıradakine verdim. Hâlâ isterseniz yazmanız yeterli.", simdi)
            b.execute("UPDATE bekleme SET durum='bitti' WHERE durum='sirada' AND gun||'T'||en_gec<?", (yaz(simdi),))
            if self._sessiz(simdi):
                return
            hizmet = {r["id"]: dict(r) for r in b.execute("SELECT * FROM hizmet WHERE aktif=1")}
            for w in b.execute("SELECT * FROM bekleme WHERE durum='sirada' ORDER BY id").fetchall():
                secilen = [hizmet[i] for i in json.loads(w["hizmetler"]) if i in hizmet]
                if not secilen or b.execute("SELECT 1 FROM randevu WHERE oturum=? AND durum IN ('aktif','bekliyor')"
                                            " AND substr(baslangic,1,10)=?", (w["oturum"], w["gun"])).fetchone():
                    b.execute("UPDATE bekleme SET durum='bitti' WHERE id=?", (w["id"],))  # o gün zaten geliyor
                    continue
                if b.execute("SELECT 1 FROM bekleme WHERE oturum=? AND durum='teklif'", (w["oturum"],)).fetchone() \
                        or self._mesgul(b, w["oturum"]):
                    continue
                self._teklif_et(b, w, secilen, simdi)

    @staticmethod
    def _mesgul(b, oturum):
        """Müşteri o an başka bir soruya yanıt veriyorsa "evet"i karışmasın diye teklif bekletilir."""
        r = b.execute("SELECT durum FROM konusma WHERE oturum=?", (oturum,)).fetchone()
        return bool(r) and json.loads(r["durum"]).get("bekleyen") in ("onay", "ad", "iptal_onay", "iptal_sec", "degis_sec")

    def _teklif_et(self, b, w, hizmetler, simdi):
        sure = sum(h["sure"] for h in hizmetler)
        gun, gecilen = datetime.fromisoformat(w["gun"]).date(), w["gecilen"].split()
        for u in self._adaylar(b, w["berber"]):
            m = self._mesai(b, gun, u)
            an = m and m[0]
            while m and an < m[1]:
                if w["en_erken"] <= an.strftime("%H:%M") <= w["en_gec"] and yaz(an) not in gecilen \
                        and an - simdi >= timedelta(minutes=TEKLIF_EN_AZ) and self._neden(b, u, an, sure, simdi) is None:
                    son = simdi + timedelta(minutes=TEKLIF_SURESI)
                    b.execute("UPDATE bekleme SET durum='teklif',teklif_berber=?,teklif_bas=?,teklif_bit=?,teklif_son=?"
                              " WHERE id=?", (u, yaz(an), yaz(an + timedelta(minutes=sure)), yaz(son), w["id"]))
                    adlar = f"{self._ozet(hizmetler)['hizmetler']}, {self._ozet(hizmetler)['fiyat']} TL"
                    self._bildir(b, w["oturum"], f"bekleme{w['id']}:teklif:{yaz(an)}",
                                 f"Beklediğiniz yer açıldı: {acik_tarih(yaz(an))}, {adlar}. Saat {son:%H:%M}'e kadar sizin "
                                 "için tutuyorum. İstiyorsanız \"evet\", istemiyorsanız \"hayır\" yazın.", simdi, son=yaz(son))
                    return
                an += timedelta(minutes=ADIM)

    def teklif(self, oturum, simdi):
        """Müşterinin geçerli teklifi; yoksa son iki saatte süresi dolmuş olanı."""
        with self.baglan() as b:
            r = b.execute("SELECT * FROM bekleme WHERE oturum=? AND ((durum='teklif' AND teklif_son>?) OR"
                          " (durum IN ('teklif','bitti') AND teklif_son>? )) ORDER BY durum='teklif' DESC,id DESC",
                          (oturum, yaz(simdi), yaz(simdi - timedelta(hours=2)))).fetchone()
            return r and {**dict(r), "gecerli": r["durum"] == "teklif" and r["teklif_son"] > yaz(simdi)}

    def teklif_yanitla(self, id, oturum, kabul, simdi):
        """Kabulde randevuyu yazar ve sonucunu döndürür. Teklif artık geçerli değilse Dolu."""
        with self.baglan(True) as b:
            t = b.execute("SELECT * FROM bekleme WHERE id=? AND oturum=? AND durum='teklif' AND teklif_son>?",
                          (id, oturum, yaz(simdi))).fetchone()
            if not t:
                raise Dolu
            if not kabul:
                b.execute("UPDATE bekleme SET durum='sirada',gecilen=gecilen||?||' ' WHERE id=?", (t["teklif_bas"], id))
                return None
            secilen = [dict(h) for h in b.execute("SELECT * FROM hizmet") if h["id"] in json.loads(t["hizmetler"])]
            b.execute("UPDATE bekleme SET durum='alindi' WHERE id=?", (id,))  # tuttuğu saat kendi randevusunu engellemesin
            return self._randevu_olustur(b, oturum, t["ad"], t["telefon"], secilen, oku(t["teklif_bas"]), simdi, None,
                                         t["teklif_berber"])

    # --- esnafın Telegram hesabı ---
    def esnaf_hesaplari(self):
        with self.baglan() as b:
            return [dict(r) for r in b.execute("SELECT * FROM esnaf_hesap ORDER BY telegram")]

    def esnaf_hesap_ekle(self, telegram, ad):
        with self.baglan(True) as b:
            b.execute("INSERT INTO esnaf_hesap VALUES(?,?) ON CONFLICT(telegram) DO UPDATE SET ad=excluded.ad", (telegram, ad))

    def esnaf_hesap_sil(self, telegram):
        with self.baglan(True) as b:
            return b.execute("DELETE FROM esnaf_hesap WHERE telegram=?", (telegram,)).rowcount == 1

    # --- gizlilik ve yedek ---
    def musteri_sil(self, id, simdi):
        """Kişisel bilgiyi siler; geçmiş randevu adsız kalır ki günlük toplamlar bozulmasın."""
        with self.baglan(True) as b:
            m = b.execute("SELECT * FROM musteri WHERE id=?", (id,)).fetchone()
            if not m:
                return False
            if b.execute("SELECT 1 FROM randevu WHERE musteri=? AND durum IN ('aktif','bekliyor') AND baslangic>?",
                         (id, yaz(simdi))).fetchone():
                raise ValueError("Müşterinin gelecek randevusu var. Önce onu iptal edin.")
            b.execute("DELETE FROM bildirim WHERE randevu IN (SELECT id FROM randevu WHERE musteri=?)", (id,))
            b.execute("UPDATE randevu SET ad='Silinmiş müşteri',telefon=NULL,oturum=NULL,musteri=NULL WHERE musteri=?", (id,))
            if m["oturum"]:
                for tablo in ("bildirim", "bekleme", "konusma"):
                    b.execute(f"DELETE FROM {tablo} WHERE oturum=?", (m["oturum"],))
                self._engel_adsiz(b, m["oturum"])
            b.execute("DELETE FROM musteri WHERE id=?", (id,))
            return True

    def temizle(self, simdi):
        """Bir aydan eski haberleri ve kapanmış bekleme kayıtlarını siler."""
        eski = yaz(simdi - timedelta(days=30))
        with self.baglan(True) as b:
            b.execute("DELETE FROM bildirim WHERE son<? OR (gonderildi=1 AND olusturma<?)", (eski, eski))
            b.execute("DELETE FROM bekleme WHERE gun<?", (eski[:10],))
            unutulan = [r["id"] for r in b.execute(
                "SELECT m.id FROM musteri m JOIN randevu r ON r.musteri=m.id GROUP BY m.id HAVING MAX(r.baslangic)<?",
                (yaz(simdi - timedelta(days=SAKLAMA_GUN)),))]
        for id in unutulan:
            self.musteri_sil(id, simdi)

    def yedekle(self, klasor, simdi):
        """Günde bir yedek alır, eskileri siler. O günün yedeği varsa dokunmaz."""
        klasor = Path(klasor)
        klasor.mkdir(parents=True, exist_ok=True)
        hedef = klasor / f"randevu-{simdi:%Y-%m-%d}.db"
        if hedef.exists():
            return None
        gecici = hedef.with_suffix(".yarim")
        gecici.unlink(missing_ok=True)
        kaynak, kopya = sqlite3.connect(self.yol), sqlite3.connect(gecici)
        try:
            kaynak.backup(kopya)
            if kopya.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("yedek bozuk")
        finally:
            kaynak.close()
            kopya.close()
        gecici.replace(hedef)
        for e in sorted(klasor.glob("randevu-????-??-??.db"))[:-YEDEK_SAYISI]:
            e.unlink()
        return hedef

    # --- berber ekranı ---
    def ozet(self, gun):
        """Bugün ekranı: günün randevuları, tüm bekleyen istekler ve günün toplamı."""
        sorgu = ("SELECT r.id,r.berber,u.ad berber_adi,r.ad,r.telefon,r.hizmetler,r.fiyat,r.baslangic,r.bitis,r.durum,"
                 "r.musteri,r.kaynak,r.eski,r.son_onay,(SELECT baslangic FROM randevu WHERE id=r.eski) eski_baslangic FROM randevu r JOIN berber u ON u.id=r.berber WHERE ")
        bas, son = yaz(datetime.combine(gun, time())), yaz(datetime.combine(gun + timedelta(days=1), time()))
        with self.baglan() as b:
            randevular = [dict(r) for r in b.execute(
                sorgu + "r.durum IN ('aktif','tamam','gelmedi') AND r.baslangic>=? AND r.baslangic<?"
                        " ORDER BY r.baslangic,r.berber", (bas, son))]
            bekleyen = [dict(r) for r in b.execute(sorgu + "r.durum='bekliyor' ORDER BY r.baslangic")]
        return {"randevular": randevular, "bekleyen": bekleyen,
                "toplam": sum(r["fiyat"] for r in randevular if r["durum"] in ("aktif", "tamam"))}

    def gun_tablosu(self, gun, berber):
        with self.baglan() as b:
            m = self._mesai(b, gun, berber)
            bas, son = yaz(datetime.combine(gun, time())), yaz(datetime.combine(gun + timedelta(days=1), time()))
            randevular = b.execute(f"SELECT ad,durum,baslangic,bitis FROM randevu WHERE berber=? AND durum IN {DOLDURAN}"
                                   " AND baslangic<? AND bitis>? ORDER BY baslangic", (berber, son, bas)).fetchall()
            kapali = b.execute("SELECT * FROM kapali WHERE berber=? AND baslangic<? AND bitis>?",
                               (berber, son, bas)).fetchall()
            kutular, an = [], m and m[0]
            while m and an < m[1]:
                a, z = yaz(an), yaz(an + timedelta(minutes=ADIM))
                r = next((r for r in randevular if r["baslangic"] < z and r["bitis"] > a), None)
                k = any(x["baslangic"] < z and x["bitis"] > a for x in kapali)
                durum = ("bekliyor" if r["durum"] == "bekliyor" else "randevu") if r else "dolu" if k else "bos"
                kutular.append({"saat": a[11:], "durum": durum, "ad": r["ad"] if r else None})
                an += timedelta(minutes=ADIM)
            return {"acik": bool(m), "kutular": kutular}

    def araliktaki_randevular(self, berber, bas, bit):
        with self.baglan() as b:
            return [dict(r) for r in b.execute(
                "SELECT * FROM randevu WHERE berber=? AND durum IN ('aktif','bekliyor') AND baslangic<? AND bitis>?"
                " ORDER BY baslangic", (berber, yaz(bit), yaz(bas)))]

    def saat_isaretle(self, gun, saatler, dolu, berber, simdi):
        """Berberin seçtiği kutuları dolu veya boş yapar. Randevulu kutulara dokunmaz."""
        with self.baglan(True) as b:
            if berber not in self._adaylar(b):
                raise ValueError("Berber bulunamadı.")
            for s in saatler:
                bas = datetime.combine(gun, time.fromisoformat(s))
                bit = bas + timedelta(minutes=ADIM)
                b.execute("DELETE FROM kapali WHERE berber=? AND baslangic<? AND bitis>?", (berber, yaz(bit), yaz(bas)))
                if dolu:
                    self._teklifi_dusur(b, berber, bas, bit, simdi)
                if dolu and not self._cakisan(b, berber, bas, bit):
                    b.execute("INSERT INTO kapali(berber,baslangic,bitis) VALUES(?,?,?)", (berber, yaz(bas), yaz(bit)))

    # --- konuşma durumu ---
    def durum_oku(self, oturum):
        with self.baglan() as b:
            r = b.execute("SELECT durum FROM konusma WHERE oturum=?", (oturum,)).fetchone()
            return r and r["durum"]

    def durum_yaz(self, oturum, metin):
        with self.baglan(True) as b:
            b.execute("INSERT INTO konusma VALUES(?,?) ON CONFLICT(oturum) DO UPDATE SET durum=excluded.durum",
                      (oturum, metin))
