# Demo verisi

Sunum ve yapay zekâ değerlendirme seti için tek komutla kurulan kurgusal bir
işletme: **Lavanta Güzellik Stüdyosu (Demo)** (sektör: güzellik salonu).

## Çalıştırma

```bash
cd backend
.venv/Scripts/python scripts/seed_demo.py              # kurar; varsa hiçbir şey yapmaz
.venv/Scripts/python scripts/seed_demo.py --reset      # yalnızca demo işletmeyi silip yeniden kurar
.venv/Scripts/python scripts/seed_demo.py --with-docs  # bilgi tabanına 2 demo belge de ekler
```

| Bayrak | Ne yapar |
| --- | --- |
| `--reset` | Demo işletmeye ait tüm satırları ve başka işletmesi olmayan demo kullanıcıları siler, sonra yeniden kurar. Başka işletmelere dokunmaz. |
| `--with-docs` | Hizmet menüsü ve salon kuralları belgelerini ekleyip indeksler. `EMBEDDING_PROVIDER=openai` ise **embedding API maliyeti** doğar; bu yüzden varsayılan olarak kapalı. |

Ortam `production` ise (`ENVIRONMENT`, `APP_ENV` veya `ENV`; ortam değişkeni ya da
`backend/.env`) script çalışmayı reddeder.

## Giriş bilgileri

| E-posta | Rol |
| --- | --- |
| `demo.sahip@example.com` | Sahip (OWNER) |
| `demo.yonetici@example.com` | Yönetici (ADMIN) |
| `demo.calisan@example.com` | Çalışan (EMPLOYEE) |
| `demo.izleyici@example.com` | İzleyici (VIEWER) |

Şifre repoda yoktur. `DEMO_PASSWORD` ortam değişkeni verilirse dört kullanıcı da onu
kullanır; verilmezse rastgele bir şifre üretilir ve **yalnızca kurulum sırasında
terminale bir kez** yazdırılır. Demo zaten kuruluysa `DEMO_PASSWORD` ile çalıştırmak
şifreleri bu değere günceller; unutulan rastgele şifre için `--reset` kullanın.

```powershell
$env:DEMO_PASSWORD = "<sunum-sifresi>"; .venv\Scripts\python scripts\seed_demo.py
```

## İçerik

- 11 hizmet (süre ve fiyatıyla), 4 çalışan, çalışma saatleri (Pzt–Cmt 10–20, Paz 11–18; her çalışanın bir izin günü).
- 80 müşteri: 15 sadık, 30 ara sıra gelen, 35 tek seferlik / henüz gelmemiş.
- Randevular: bugünden 91 gün geri, 14 gün ileri (Europe/Istanbul). Tarihler script'in
  çalıştığı güne göre hesaplanır. Hafta sonu ve akşam saatleri yoğun; geçmişte ~%7 iptal,
  ~%6 gelmeme; gelecekte onaylı/bekleyen. Aylık hacim hafifçe artar.
- Finans: her tamamlanan randevu için hizmet fiyatında ödenmiş bir fatura (`DEMO-LVN-00001` …);
  giderler: kira, maaşlar, elektrik/su, internet, reklam ve tamamlanan randevu gelirinin
  ~%9'u kadar haftalık malzeme alımı. Aralığın başındaki kısmi ayın sabit giderleri
  kapsanan gün oranında yazılır.
- Hatırlatmalar: 24 saat önce WhatsApp kuralı ve son 3 haftanın **simüle** gönderim kayıtları.
  Müşterilerin ~%60'ında onay alanları dolu. Gerçek WhatsApp hesabı tanımlıysa
  (`WHATSAPP_ACCESS_TOKEN` + `WHATSAPP_PHONE_NUMBER_ID`) kural **pasif** oluşturulur;
  e-posta hatırlatma kuralı oluşturulmaz.

## Kişisel veri

İsimler uydurmadır; telefonlar `0500 000 xx xx` aralığındadır (bilinen bir operatör
öneki değildir; Türkiye'de resmî bir "kurgusal numara" aralığı yoktur), e-postalar `@example.com`. Gerçek kişi veya işletme verisi yoktur.

## Belirlenimcilik

Rastgele tohum sabittir (id'ler dahil): aynı gün iki kez `--reset` ile kurulan demo
aynı veriyi üretir. Farklı günde çalıştırınca tarihler kayar, desen aynı kalır.
