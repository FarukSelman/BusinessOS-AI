<div align="center">
  <h1>🤖 BusinessOS AI</h1>
  <p><strong>Küçük ve orta ölçekli işletmeler için yapay zekâ destekli çok ajanlı işletme yönetim platformu</strong></p>
  
  <p>
    <img src="https://img.shields.io/badge/Python-3.12+-blue.svg" alt="Python" />
    <img src="https://img.shields.io/badge/TypeScript-5.0-blue.svg" alt="TypeScript" />
    <img src="https://img.shields.io/badge/FastAPI-0.168-green.svg" alt="FastAPI" />
    <img src="https://img.shields.io/badge/Next.js-16-black.svg" alt="Next.js" />
    <img src="https://img.shields.io/badge/PostgreSQL-pgvector-blue.svg" alt="PostgreSQL" />
    <img src="https://img.shields.io/badge/OpenAI-gpt--4o--mini-orange.svg" alt="OpenAI" />
  </p>
</div>

---

## 📋 1. Proje Hakkında

**BusinessOS AI**, küçük ve orta ölçekli işletmelerin (KOBİ) dijital dönüşümünü hızlandırmak için geliştirilmiş, **Çok Ajanlı (Multi-Agent) Yapay Zekâ** mimarisine sahip yeni nesil bir işletme yönetim (ERP/CRM) platformudur. Bu proje, üniversite bitirme tezi kapsamında geliştirilmiştir.

**Çözdüğü Problem:** Geleneksel işletme yazılımlarının karmaşık ve pahalı yapısına karşı; doğal dilde komut alabilen, işletme verilerini (RAG - Retrieval-Augmented Generation ile) okuyarak anında çözüm üretebilen akıllı bir sistem sunar.

**Temel İnovasyon:** **Multi-Agent AI + RAG (Gelişmiş Bilgi Getirimi)**. İşletme verileriniz kendi veritabanınızda vektörleştirilir ve her biri kendi alanında uzmanlaşmış yapay zekâ ajanları tarafından ortaklaşa kullanılır.

---

## ✨ 2. Özellikler

### 🧠 Yapay Zekâ Ajanları (Multi-Agent Sistemi)
Sistem, bir orkestratör ve ona bağlı 6 uzman ajandan (toplam 7 ajan yapısı) oluşur:
1. **Yönlendirici (Orchestrator) Ajan:** Kullanıcı taleplerini analiz ederek (Intent Classification) soruyu en doğru uzman ajana yönlendirir.
2. **Müşteri Destek Ajanı:** İşletmenin bilgi tabanını (RAG) kullanarak SSS, çalışma saatleri, iadeler ve genel müşteri sorularını yanıtlar.
3. **Randevu Ajanı:** Takvim müsaitliğini kontrol eder, yeni randevu oluşturur, iptal eder ve randevuları listeler.
4. **Satış ve Öneri Ajanı:** Mevcut ürün ve hizmetleri tarar, müşterinin ihtiyacına en uygun paketi ve fiyatlandırmayı önerir.
5. **Analiz Ajanı:** Randevu ve müşteri istatistikleri, popüler hizmetler, personel performansı, anket sonuçları ve yorum puanlarını raporlar.
6. **Pazarlama Ajanı:** Hedef kitleye özel kampanya fikirleri, promosyon stratejileri ve sosyal medya içerikleri üretir.
7. **Finans Ajanı:** Gelir, gider, net kâr, kasa durumu, geciken taksitler ve faturalarla ilgili soruları yanıtlar.

### 🏢 Temel Modüller
- **Kimlik ve Çoklu Kiracı Yönetimi (Auth & Multi-tenant):** Her işletme kendi izole veri alanında çalışır. Ekip üyeleri yönetimi ve davet sistemi.
- **Müşteri Yönetimi (CRM):** Müşteri kayıtları, geçmiş işlemler ve iletişim bilgileri.
- **Randevu Sistemi:** Liste ve takvim (gün / hafta / ay) görünümü, uygun saat hesaplama, online randevu sayfası ve e-posta / WhatsApp (simülasyon) hatırlatmaları.
- **Fatura ve Finans:** Fatura kesme, ödeme takibi ve gelir/gider analizi.
- **Bilgi Tabanı (Document & RAG):** İşletmeye ait PDF, TXT ve Word (DOC/DOCX) belgelerinin yüklenip pgvector ile indekslenmesi.
- **Bildirimler:** Uygulama içi bildirimler üst menüdeki zil simgesinde gösterilir (ör. online randevu geldiğinde sahip ve yöneticilere); panel bildirimleri 30 saniyede bir yeniler.

---

## 🏗️ 3. Mimari (Architecture)

Proje tek bir FastAPI uygulaması olarak, katmanlı ve modüler bir yapıda tasarlanmıştır: her iş alanı `backend/app/modules/` altında kendi router, servis ve model dosyalarıyla ayrı bir modüldür; yapay zekâ katmanı `backend/app/ai/` altındadır. Arka plan işleri (hatırlatmalar, zamanlanmış temizlik) Celery ile ayrı bir süreçte çalışır.

```mermaid
graph TD
    Client["Web İstemcisi (Next.js)"] -->|"REST API (JSON)"| API["FastAPI Backend"]

    subgraph AI["Yapay Zekâ Katmanı"]
        Orchestrator["Orkestratör Ajan"]
        S1["Müşteri Destek Ajanı"]
        S2["Randevu Ajanı"]
        S3["Satış Ajanı"]
        S4["Analiz Ajanı"]
        S5["Pazarlama Ajanı"]
        S6["Finans Ajanı"]
        Orchestrator -->|"Niyet sınıflandırma"| S1
        Orchestrator --> S2
        Orchestrator --> S3
        Orchestrator --> S4
        Orchestrator --> S5
        Orchestrator --> S6
    end

    subgraph DATA["Veri Katmanı"]
        RAG["RAG / Embedding Modülü"]
        DB[("PostgreSQL + pgvector")]
    end

    subgraph JOBS["Arka Plan İşleri"]
        Redis["Redis"]
        Celery["Celery worker + beat"]
    end

    API --> Orchestrator
    S1 -.->|"Vektör arama"| RAG
    S3 -.->|"Vektör arama"| RAG
    S5 -.->|"Vektör arama"| RAG
    RAG --> DB
    API -->|"SQLAlchemy"| DB
    AI -->|"Araç çağrıları"| DB
    AI --> OpenAI["OpenAI API (gpt-4o-mini)"]
    Celery --> Redis
    Celery --> DB
```

**Çalışma Akışı:** Kullanıcı sohbet ekranından bir komut girdiğinde, **Orkestratör Ajan** niyeti bir LLM sınıflandırıcısıyla belirler (model erişilemezse anahtar kelime yedeği devreye girer) ve ilgili **Uzman Ajanı** çağırır. Uzman ajan OpenAI'nin araç çağırma (function calling) özelliğiyle kendi araçlarını kullanarak veritabanından güncel bilgileri ve gerekirse bilgi tabanından (RAG) ilgili parçaları alır, sonucu doğal dilde döndürür. Kayıt oluşturan ya da değiştiren işlemler (randevu, iptal, fatura, gider vb.) doğrudan uygulanmaz; yönetici onayı bekleyen bir taslak olarak oluşturulur.

---

## 🛠️ 4. Teknoloji Yığını (Tech Stack)

| Teknoloji | Kullanım Amacı | Sürüm |
| :--- | :--- | :--- |
| **Python** | Backend dili | 3.12+ |
| **FastAPI** | REST API | 0.168 |
| **SQLAlchemy & Alembic** | ORM ve Veritabanı Migrasyonları | 2.0+ |
| **OpenAI API** | Sohbet / ajanlar (`OPENAI_CHAT_MODEL`) | `gpt-4o-mini` (varsayılan) |
| **OpenAI API** | Sesli komut transkripsiyonu (`OPENAI_TRANSCRIBE_MODEL`) | `gpt-transcribe` |
| **OpenAI API** | RAG embedding (`EMBEDDING_MODEL`) | `text-embedding-3-small` |
| **Next.js** | Frontend Framework | 16.x |
| **TypeScript** | Frontend Tip Güvenliği | 5.x |
| **Tailwind CSS** | Modern ve hızlı arayüz tasarımı | 4.x |
| **Recharts & Lucide** | Veri görselleştirme ve ikonlar | Son Sürüm |
| **PostgreSQL & pgvector** | İlişkisel ve Vektörel Veritabanı (RAG için) | 18 (`pgvector/pgvector:pg18`) |
| **Redis & Celery** | Arka plan işleri (randevu hatırlatmaları, günlük temizlik) | Redis 7 |
| **Docker & Compose** | Konteynerizasyon ve Altyapı | Son Sürüm |

Model adları `backend/app/core/config.py` içindeki varsayılanlardır ve `.env` ile değiştirilebilir. Tezdeki değerlendirme `gpt-4o-mini` ile ölçülmüştür.

---

## 📁 5. Proje Yapısı (Project Structure)

```text
BusinessOS-AI/
├── backend/                  # Python FastAPI Sunucusu
│   ├── app/
│   │   ├── ai/               # AI Ajanları ve Orchestrator (base, specialists, openai, rag)
│   │   ├── api/              # API Router (Tüm modüllerin rotaları)
│   │   ├── core/             # Ayarlar (Config) ve Güvenlik (Security)
│   │   ├── db/               # PostgreSQL Bağlantısı ve Session (pgvector)
│   │   └── modules/          # İş mantığı modülleri (auth, business, customers, vb.)
│   │   └── main.py           # FastAPI başlangıç dosyası
│   ├── migrations/           # Alembic migrasyonları
│   ├── scripts/              # Demo verisi ve değerlendirme betikleri
│   └── requirements.txt      # Backend bağımlılıkları
│
├── frontend/                 # Next.js 16 Web Uygulaması
│   ├── app/
│   │   ├── (dashboard)/      # Kontrol Paneli Sayfaları (customers, invoices, vb.)
│   │   └── layout.tsx
│   ├── components/           # Tekrar kullanılabilir UI (Sidebar, Butonlar)
│   └── package.json          # Frontend bağımlılıkları
│
└── infrastructure/           # Dağıtım ve Altyapı
    └── docker-compose.yml    # Veritabanı ve servis orkestrasyonu
```

---

## 🚀 6. Kurulum (Installation)

### Ön Koşullar
- [Node.js](https://nodejs.org/) (v20+)
- [Python](https://www.python.org/) (3.12+)
- [Docker](https://www.docker.com/) ve Docker Compose
- OpenAI API Anahtarı

### Adım Adım Kurulum

**1. Repoyu Klonlayın**
```bash
git clone https://github.com/FarukSelman/BusinessOS-AI.git
cd BusinessOS-AI
```

**2. Altyapı (Docker)**
PostgreSQL (pgvector) ve Redis'i başlatmak için (`infrastructure/docker-compose.yml`):
```bash
cd infrastructure
docker compose up -d
```

**3. Backend Kurulumu**
```bash
cd ../backend
python -m venv .venv
source .venv/bin/activate  # Windows için: .venv\Scripts\activate
pip install -r requirements.txt

# .env dosyasını şablondan oluşturun ve değerleri doldurun
cp .env.example .env       # Windows için: copy .env.example .env

# Veritabanı migrasyonlarını çalıştırın (backend/alembic.ini, backend/migrations/)
alembic upgrade head

# Backend sunucusunu başlatın
uvicorn app.main:app --reload --port 8000
```

Randevu hatırlatmaları ve zamanlanmış işler için ayrı terminallerde (`backend/` içinde):
```bash
celery -A app.workers.celery_app worker --pool=solo --loglevel=info
celery -A app.workers.celery_app beat --loglevel=info
```

**4. Frontend Kurulumu**
```bash
cd ../frontend
cp .env.local.example .env.local   # NEXT_PUBLIC_API_URL=http://localhost:8000
npm install
npm run dev
```

Uygulama `http://localhost:3000` adresinde çalışır; API belgeleri `http://localhost:8000/docs` adresindedir.
Windows'ta `start-dev.ps1` Docker, migrasyon, Celery ve backend adımlarını tek komutta başlatır (yerel Windows PostgreSQL servisini durdurur); frontend için `frontend-baslat.bat` kullanılır.

**5. Demo verisi (isteğe bağlı)**
```bash
cd backend
DEMO_PASSWORD="<sunum-sifresi>" python scripts/seed_demo.py   # PowerShell: $env:DEMO_PASSWORD = "<sunum-sifresi>"; python scripts\seed_demo.py
```
`DEMO_PASSWORD` verilmezse rastgele bir şifre üretilir ve terminale bir kez yazdırılır; şifre repoda tutulmaz.
`--reset` yalnızca demo işletmeyi silip yeniden kurar, `--with-docs` bilgi tabanına iki belge ekler (embedding maliyeti vardır).
Ayrıntılar: [docs/demo-data.md](docs/demo-data.md).

### `.env` ayarları (Backend)
Tam liste `backend/.env.example` dosyasındadır. Veritabanı bağlantısı `POSTGRES_SERVER`, `POSTGRES_PORT`,
`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` ile verilir (Docker'daki değerlerle eşleşmeli); ayrıca
`SECRET_KEY`, `ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES` zorunludur. Yapay zekâ için:

```env
OPENAI_API_KEY=            # kendi anahtarınız; repoya koymayın
OPENAI_CHAT_MODEL=gpt-4o-mini
LLM_PROVIDER=openai        # varsayılan "mock": gerçek modele bağlanmaz
EMBEDDING_PROVIDER=openai  # varsayılan "mock"
```

`WHATSAPP_ACCESS_TOKEN` ve `WHATSAPP_PHONE_NUMBER_ID` boşsa WhatsApp hatırlatmaları simülasyon modunda çalışır: hiçbir mesaj gönderilmez, gönderilecek olan kaydedilip sayfada gösterilir.

---

## 📡 7. API Endpoints

Aşağıda temel API endpoint'lerinin bir özeti bulunmaktadır (Swagger UI üzerinden tamamına erişilebilir):

| Modül | Metot | Endpoint | Açıklama |
| :--- | :--- | :--- | :--- |
| **Auth** | `POST` | `/api/v1/auth/login` | Kullanıcı girişi ve JWT token üretimi |
| **Business** | `GET` | `/api/v1/businesses` | Kullanıcının üyesi olduğu işletmeleri listeler |
| **Customers**| `GET` | `/api/v1/businesses/{business_id}/customers` | Müşteri listesini getirir |
| **Customers**| `POST` | `/api/v1/businesses/{business_id}/customers` | Yeni müşteri ekler |
| **Appointments**| `POST` | `/api/v1/businesses/{business_id}/appointments` | Yeni randevu oluşturur |
| **Appointments**| `GET` | `/api/v1/businesses/{business_id}/appointments/available-slots` | Uygun saatleri hesaplar |
| **Invoices** | `POST` | `/api/v1/businesses/{business_id}/invoices` | Yeni fatura oluşturur |
| **Documents**| `POST` | `/api/v1/businesses/{business_id}/documents` | RAG için belge yükler (PDF, TXT, DOC/DOCX) |
| **Chat (AI)**| `POST` | `/api/v1/businesses/{business_id}/chat` | Ajanlara doğal dilde komut gönderir |
| **Notifications**| `GET` | `/api/v1/businesses/{business_id}/notifications` | Uygulama içi bildirimleri listeler |
| **Admin** | `GET` | `/api/v1/admin/businesses` | Tüm işletmeleri listeler (yalnızca platform yöneticisi) |
| **Audit** | `GET` | `/api/v1/businesses/{business_id}/audit-logs` | Denetim günlüğü (yalnızca sahip ve yönetici; salt okunur) |

---

## 🧪 8. Testler

Proje kod kalitesini artırmak için birim (unit) testler ve entegrasyon testleri barındırır.

**Backend Testlerini Çalıştırmak İçin:**
```bash
cd backend
pytest -v
```
(`pytest-cov` bağımlılıklarda yok; kapsam raporu için ayrıca kurulmalıdır.)
*Kapsam: RAG vektör aramaları, Ajan yönlendirme (Orchestrator) doğruluğu, API uç noktalarının güvenlik doğrulukları.*

**Demo verisi:** `cd backend && python scripts/seed_demo.py` tek komutla kurgusal bir güzellik salonu kurar
(`--reset`, `--with-docs`). Giriş bilgileri ve ayrıntılar: [docs/demo-data.md](docs/demo-data.md).

**Denetim günlüğü ve değerlendirme:** Değerlendirme koşuları (`scripts/assistant_eval.py`) demo işletmede yapay zekâ taslakları oluşturduğu için denetim günlüğünde iz bırakır; bu gürültü bilinçli olarak kabul edildi ve `python scripts/seed_demo.py --reset` ile temizlenir. Ayrıntılar: [docs/security/audit-log.md](docs/security/audit-log.md).

---

## 📸 9. Ekran Görüntüleri

Görüntüler kurgusal demo işletme (**Lavanta Güzellik Stüdyosu**, `scripts/seed_demo.py`) üzerinde alınmıştır.

**Genel bakış paneli:** müşteri, randevu, gelir-gider özetleri, online randevu bağlantısı ve yapay zekâ içgörüleri.
![Genel bakış paneli](docs/screenshots/04-panel-dashboard.png)

**Randevu listesi:** seçilen günün randevuları; saat, durum (onaylandı, beklemede, iptal edildi), müşteri, personel ve uygun boş saatler. Onaylama, iptal ve düzenleme düğmeleriyle.
![Randevu listesi](docs/screenshots/05-randevu-liste.png)

**Randevu takvimi:** haftalık takvim görünümü (gün / hafta / ay seçimi); personele göre filtreleme ve iptalleri gizleme seçeneğiyle.
![Randevu takvimi](docs/screenshots/05-randevu-takvim.png)

**Finans raporları:** önceki dönemle karşılaştırmalı gelir, gider ve net kâr; gelir-gider trend grafiği ve CSV dışa aktarımı.
![Finans raporları](docs/screenshots/09-finans-raporlari.png)

**Yapay zekâ randevu taslağı:** doğal dilde verilen komutla oluşturulan, yönetici onayı bekleyen randevu taslağı.
![Yapay zekâ randevu taslağı](docs/screenshots/12-randevu-taslagi.png)

**Online randevu sayfası (masaüstü):** müşterinin giriş yapmadan randevu aldığı herkese açık sayfa; beş adımlı akışın son adımı olan randevu özeti (hizmet, personel, tarih, saat, süre, ücret).
![Online randevu sayfası](docs/screenshots/22-book-online-randevu.png)

**Denetim günlüğü:** kimin, ne zaman, neyi değiştirdiğini gösteren değiştirilemez kayıt; tarih, kullanıcı, işlem ve varlık türüne göre filtreleme. Girişler, yetkisiz denemeler ve yapay zekâ taslaklarının onay/ret kayıtları görünür; kişisel veriler maskelenir. Yalnızca sahip ve yönetici erişebilir.
![Denetim günlüğü](docs/screenshots/28-denetim-gunlugu.png)

---

## 🗺️ 10. Yol Haritası (Roadmap)

### Tamamlananlar
- [x] Temel veritabanı şemaları ve çoklu kiracı (multi-tenant) yapısı
- [x] FastAPI ve Next.js kurulumları
- [x] RAG sistemi ve pgvector entegrasyonu
- [x] Orkestratör ve 6 uzman ajanın entegrasyonu
- [x] Müşteri, randevu ve fatura modülleri
- [x] Rol yetkileri (sahip, yönetici, çalışan, izleyici)
- [x] Finans grafik raporları
- [x] Sesli komut (konuşmadan metne)
- [x] WhatsApp randevu hatırlatması (simülasyon modu)
- [x] Hizmetler sayfası
- [x] Denetim günlüğü
- [x] Demo verisi (`scripts/seed_demo.py`)
- [x] Değerlendirme seti (ana set, holdout, sesli komut ölçümü)
- [x] Güvenlik yükseltmeleri

### Gelecek çalışmalar
- [ ] Sesli komutta müşteri adları için isim ipucu
- [ ] Gerçek WhatsApp hesabı ile gönderim ve teslim bildirimleri
- [ ] Kullanıcı testi
- [ ] Üretim dağıtımı: `cryptography` yükseltmesi, üretim ortamı ayarları, yük testi
- [ ] Hatırlatma kayıtlarında kişisel verinin maskelenmesi ve saklama süresi

---

## 📊 11. Değerlendirme Sonuçları

Yapay zekâ asistanı, demo işletme üzerinde donmuş v1.0 veri seti ve puanlayıcıyla, model `gpt-4o-mini` kullanılarak ölçülmüştür.

| Ölçüt | Sonuç |
| :--- | :--- |
| Uçtan uca başarı, ana set (aynı gün ölçüm, temel → son iterasyon) | %65,4 → %88,5 |
| Uçtan uca başarı, holdout (aynı gün ölçüm, temel → son iterasyon) | %74,7 → %90,7 |
| Sesli komut transkripsiyonu, kelime hata oranı (WER) | %4,8 |
| Puanlayıcı–insan uyumu (işaretli 60 kayıt, kör etiketleme) | %96,7 |

Ayrıntılar, koşu dosyaları ve yeniden hesaplama adımları: [docs/eval/](docs/eval/) (özellikle [README](docs/eval/README.md), [aynı gün karşılaştırması](docs/eval/comparison-sameday-20261221.md) ve [sesli komut ölçümü](docs/eval/voice/run-20261221-1708.md)).

---

## 🤝 12. Yapay Zekâ Kullanımı

Yazılım geliştirmede Anthropic'in Claude Code aracı kod, test ve teknik dokümantasyon üretiminde kullanılmıştır. Gereksinimler, mimari ve tasarım kararları, kodun incelenip onaylanması, değerlendirme yönteminin belirlenmesi ve sonuçların doğrulanması yazar tarafından yapılmıştır. Uygulamanın kendisi ise sohbet, sesli komut ve bilgi tabanı araması için OpenAI modellerini (`gpt-4o-mini`, `gpt-transcribe`, `text-embedding-3-small`) kullanır.

---

## 👨‍💻 13. Geliştirici

**Faruk SELMAN**  
*Burdur Mehmet Akif Ersoy Üniversitesi - Bucak Bilgisayar ve Bilişim Fakültesi / Yazılım Mühendisliği Bölümü*  

Burdur Mehmet Akif Ersoy Üniversitesi, Yazılım Mühendisliği Bölümü, Bitirme Projesi, Ocak 2027 — Danışman: Prof. Dr. Serkan BALLI

---
> 💡 *Bu proje, KOBİ'lerin yapay zekâ devriminden en yüksek verimle faydalanması amacıyla akademik bir çalışma olarak geliştirilmiştir.*
