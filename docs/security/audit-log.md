# Denetim günlüğü (audit log)

İşletmede **kimin, ne zaman, neyi** değiştirdiğinin yalnızca eklemeye açık kaydı.
Sahip ve yönetici okuyabilir; çalışan ve izleyici 403 alır.

Kod: `backend/app/modules/audit/` · Migration: `faz16_audit_logs` (`a0b1c2d3e4f5`) ·
Testler: `backend/tests/test_audit_log.py`

## Ne kaydedilir

| İşlem (`action`) | Ne zaman |
|---|---|
| `create` / `update` / `delete` / `restore` | İşletme verisinde ORM üzerinden yapılan her değişiklik (yumuşak silme `delete`, geri alma `restore`) |
| `approve` / `reject` | Yapay zekâ taslağının (`agent_action`) onayı / reddi |
| `login_success` / `login_failure` | Parola ve Google ile giriş |
| `access_denied` | İşletme rotasında 403 (kullanıcı + rota başına dakikada en fazla bir kayıt) ; üye olmayan birinin denemesi kimliği olmadan, `subject_hash` + `meta.non_member` ile |
| `purge` | Saklama görevinin kaç kayıt sildiği |

Kaydedilen varlıklar: işletme ayarları, üyelik ve rol, davet, şube, çalışma saatleri,
takvim blokları, müşteri (WhatsApp izni dahil), etiket, hizmet, personel ve
hizmetleri / çizelgesi, randevu, fatura, gider ve kategorisi, kasa, ürün ve satış,
paket / müşteri paketi / seans / taksit, sadakat kuralı ve puan hareketi,
hatırlatma ayarı, anket tanımı, yorum, belge, yapay zekâ taslağı.

Kaynak (`source`): `api` (panel), `ai_agent` (taslak oluşturma ve onaylanan
taslağın yazdıkları), `public` (çevrimiçi randevu, anket, yorum), `celery`
(zamanlanmış görevler), `system` (bağlamsız betikler).

**Kaydedilmeyenler** (gerekçesi `policy.py` → `NOT_AUDITED`): sohbet geçmişi,
belge parçaları ve embedding'ler, AI içgörüleri, bildirimler, `reminder_logs`
(zaten bir teslim günlüğü), stok hareketi ve sadakat cüzdanı bakiyesi (türetilmiş),
müşteri anket cevapları, kullanıcı hesabı (giriş olayları ayrıca kaydedilir).
Okuma işlemleri kaydedilmez.

## Alanlar

`occurred_at` (UTC) · `business_id` · `actor_user_id` + `actor_role` (o anki rol) ·
`source` · `action` · `entity_type` + `entity_id` · `changes` (önce → sonra) ·
`meta` (ör. `agent_action_id`) · `request_id` · `ip_prefix` · `client` ·
`subject_hash` (yalnızca başarısız girişte).

## Mekanizma

- **Bağlam:** ASGI middleware her istekte tek bir değiştirilebilir `AuditContext`
  nesnesini contextvar'a koyar; `get_current_user` kullanıcıyı,
  `get_business_membership` işletmeyi ve rolü bu nesneye yazar. (FastAPI senkron
  bağımlılıkları iş parçacığı havuzunda bağlamın kopyasıyla çalıştırır; ayrı
  contextvar'lar endpoint'e ulaşmaz, ortak nesnenin alanları ulaşır.)
- **Otomatik kayıt:** tüm `Session`'lar için tek bir `after_flush` dinleyicisi;
  denetlenen tablolardaki yeni / değişen / silinen nesnelerin farkını çıkarır ve
  aynı bağlantı üzerinden ekler. **Aynı transaction:** iş işlemi geri alınırsa
  kayıt da silinir; kayıt yazılamazsa iş işlemi de geri alınır (fail-closed).
- **Bağımsız yazmalar:** başarısız giriş ve 403 ayrı kısa bir oturumda yazılır;
  hata yalnızca uygulama log'una gider (fail-open), yanıtı değiştirmez.
- **Kaçırdıkları:** Core / `text()` SQL ifadeleri (hatırlatma teslimi, seed
  sıfırlama, değerlendirme temizliği), okumalar, veritabanı dışı yan etkiler
  (e-posta, WhatsApp gönderimi).

## KVKK: veri en aza indirme

- Parola hash'i, token, API anahtarı, embedding hiçbir zaman yazılmaz (alan adı
  deseniyle ayrıca engellenir).
- Telefon: `+90 *** *** ** 12` · E-posta: `a***@e***.com`.
- Serbest metin (müşteri notu, açıklama, ret gerekçesi, personel biyografisi):
  yalnızca `{"changed": true}`; içerik saklanmaz (özel nitelikli veri, md. 6).
- IP: IPv4 /24, IPv6 /48 (`203.0.113.0`). Tarayıcı: yalnızca "Chrome 131 / Android".
- Üye olmayanın 403'ü: kullanıcı kimliği o işletmenin yöneticisine gösterilmez (üçüncü kişiye açılmış
  olurdu); `actor_user_id` boş, kimlik `subject_hash` (HMAC), `meta.non_member=true`. Panelde
  "Üye olmayan bir kullanıcı" yazar.
- Başarısız giriş: e-posta açık yazılmaz; sunucu anahtarıyla HMAC-SHA256
  (`AUDIT_HMAC_KEY`, boşsa `SECRET_KEY`'den türetilir). Aynı hesaba tekrarlanan
  denemeler gruplanabilir, adres geri okunamaz.
- Yeni bir model ya da kişisel veri olabilecek bir sütun sınıflandırılmadan
  eklenirse test kırılır.

## Değiştirilemezlik

- API'de yalnızca `GET /businesses/{business_id}/audit-logs` vardır.
- Veritabanı trigger'ı UPDATE ve TRUNCATE'i her zaman, DELETE'i ise transaction
  `app.audit_purge = 'on'` ayarlamadıkça reddeder (yalnızca saklama görevi ve
  demo seed sıfırlaması ayarlar).
- Sınır: veritabanı yöneticisi trigger'ı kapatabilir; bu koruma uygulama
  hatalarına ve kazara SQL'e karşıdır.

## Saklama süresi

| Kayıt | Ayar | Varsayılan |
|---|---|---|
| Veri değişiklikleri | `AUDIT_RETENTION_DAYS` | 365 gün |
| Güvenlik olayları (giriş, 403) | `AUDIT_SECURITY_RETENTION_DAYS` | 180 gün |

> **Not:** Varsayılan süreler öneridir; kesin süreler **hukukçu görüşüyle netleşecek**.

Celery beat her gün 03:30'da `audit.purge_expired` görevini çalıştırır; süresi
dolan kayıtları 5000'lik partilerle siler ve silinen sayıları bir `purge`
kaydıyla bırakır.

## Demo ve değerlendirme

- `seed_demo.py` üretilen binlerce kaydı otomatik denetim kapalıyken yazar,
  ardından ekran görüntüsü için ~13 gerçekçi, geriye tarihli örnek kayıt ekler.
  `--reset` demo işletmenin denetim kayıtlarını da siler.
- Değerlendirme koşucusuna (v1.0, donuk) dokunulmadı. Koşular demo işletmede
  taslak oluşturduğu için günlükte iz bırakır; bu gürültü kabul edildi,
  `--reset` temizler.

## Gelecek çalışma

- **Hash zinciri:** her kayıt bir öncekinin özetini taşısın; kurcalama tespit
  edilebilsin (eşzamanlı yazmalarda sıralama çözülmeli).
- **Ayrı veritabanı rolü:** uygulama rolüne `audit_logs` üzerinde yalnızca
  INSERT / SELECT; silme yetkisi yalnızca saklama görevinin rolünde.
- **Okuma kayıtları:** kişisel veri içeren kayıtların kimin tarafından
  görüntülendiği.
- **Platform görünümü:** bilinmeyen e-postalarla yapılan başarısız girişler
  hiçbir işletmeye ait değildir; bunları platform yöneticisi görebilmeli.
- **KVKK bulgusu – `reminder_logs`:** hatırlatma teslim günlüğü alıcının
  telefonunu ve e-postasını açık metin olarak saklıyor ve bir saklama süresi
  yok. Maskeleme / süreli silme gerekiyor (tezde bulgu olarak yer alacak).
