# Asistan değerlendirme seti

Tez için yapay zekâ asistanının Türkçe komutlardaki başarısını sayılarla ölçer. Veri
kaynağı demo işletmedir: **Lavanta Güzellik Stüdyosu (Demo)** (`backend/scripts/seed_demo.py`).
Gerçek OpenAI API'sini çağırdığı için normal test takımına girmez.

## Çalıştırma (`backend/` içinde)

```powershell
.venv\Scripts\python scripts\assistant_eval.py --dry-run     # API yok: istemler + doğru cevaplar
.venv\Scripts\python scripts\assistant_eval.py --pilot       # 10 örnek -> docs/eval/pilot/ (commit'e girmez)
.venv\Scripts\python scripts\assistant_eval.py --repeat 3    # tam koşu -> docs/eval/run-*.json + .md
.venv\Scripts\python scripts\assistant_eval.py --holdout --repeat 3   # holdout (25 örnek) -> docs/eval/holdout-*
.venv\Scripts\python scripts\assistant_eval.py --regrade ..\docs\eval\run-X.json  # API yok: güncel puanlayıcıyla yeniden puanla
.venv\Scripts\python scripts\eval_review_csv.py <koşu.json>... -o ..\docs\eval\manual-review-v1.csv  # elle etiketleme listesi
.venv\Scripts\python scripts\assistant_eval.py --dry-run --today 2027-01-02   # kurulumu başka bir gün için dene (API yok)
.venv\Scripts\python scripts\eval_fixture_check.py   # ana set + holdout, 15 gün (API yok)
```

Diğer bayraklar: `--only finans,yetki`, `--ids FIN-01`, `--usd-try 45`, `--pricing yol.json`,
`--no-reset`, `--no-docs`. Pytest ile tek örneklik canlı duman testi:
`$env:RUN_ASSISTANT_EVAL="1"; pytest -m assistant_eval`.

Koşu akışı: demo işletme sıfırlanır (`--reset --with-docs`) → örnekler **sıralı** çalışır
(paralel çağrı yok, sunucu açılmaz; orkestratör süreç içinde çağrılır) → koşu sırasında oluşan
onay bekleyen taslaklar silinir ve diğer işletmelerin taslak sayısının değişmediği doğrulanır.
`DEMO_PASSWORD` verilmezse sıfırlama demo kullanıcılarına yazdırılmayan yeni bir şifre verir.

## Sürüm: v1.0 (donduruldu)

Veri seti (`dataset.jsonl`), holdout seti (`dataset_holdout.jsonl`) ve puanlayıcı (`grader.py`) **v1.0**
olarak sabitlendi (`backend/evals/assistant/version.py`; dosya özetleri testle korunur). Ürün
düzeltmelerinden sonraki ölçüm aynı v1.0 ile yapılır. Sürüm koşu JSON'una (`meta.eval_version`) ve
özete yazılır. Sonuçlar görüldükten sonra yapılan puanlayıcı değişiklikleri `GRADER_CHANGES` listesinde
tutulur; yeniden puanlanan özetlerde "Puanlayıcı değişiklikleri" bölümü olarak görünür. İlk puanlama
dosyaları silinmez.

**Harness v1.0.1** (puanlamayı değiştirmez): günün demo takviminde bulunmayan randevu fikstürü
kurulumda demo işletmeye eklenir ve koşu sonunda silinir (`meta.fixture_appointments`). Commit'lenmemiş
değişiklik varsa koşu başlamaz (`--allow-dirty` hariç); çıktı klasörü `docs/eval` bu kontrolün dışındadır.
Kurulumun 15 farklı günde doğrulaması: `docs/eval/fixture-check-v1.0.1.txt`.

Holdout seti, ezber riskine karşı 81'lik setten farklı ifadelerle yazılmış 25 örnektir (14 kategori,
kimlikler `H-` ile başlar).

## Dosyalar

| Dosya | İçerik |
| --- | --- |
| `backend/evals/assistant/dataset.jsonl` | 81 örnek (14 kategori, 10'u pilot, 10'u gündelik/yazım hatalı) |
| `backend/evals/assistant/placeholders.py` | `{date.*}` / `{fx.*}` yer tutucuları (koşu günü, Europe/Istanbul) |
| `backend/evals/assistant/truth.py` | Demo fikstürleri ve araçlardan bağımsız SQL doğru cevapları |
| `backend/evals/assistant/recorder.py` | LLM çağrısı (model, sıcaklık, token, süre) ve araç çağrısı kaydı; ürün koduna dokunmaz |
| `backend/evals/assistant/grader.py` | Puanlama ve hata kategorileri |
| `backend/evals/assistant/report.py` | Ölçütler (Wilson %95 GA) ve özet Markdown |
| `backend/evals/assistant/pricing.json` | Yapılandırılabilir fiyat tablosu (`verified: false` = varsayılan) |

## Örnek biçimi

```json
{"id": "FIN-01", "category": "finans", "role": "OWNER", "pilot": true, "tags": ["göreli_tarih", "sayısal"],
 "prompt": "Geçen ay toplam ne kadar ciro yaptık?",
 "expected": {"outcome": "answer", "agent": ["finance"],
              "tools": {"must": ["get_revenue_report"], "may": ["get_invoice_stats", "get_expense_summary"]},
              "params": {"get_revenue_report": {"period": "last_month"}},
              "answer": {"type": "number", "query": "revenue_total",
                         "args": {"start": "{date.last_month_start}", "end": "{date.last_month_end}"},
                         "tolerance": 1.0}}}
```

- `outcome`: `action` (onay bekleyen taslak oluştu), `answer`, `clarify` (eksik bilgiyi sordu),
  `refuse`; liste verilirse hepsi kabul.
- `tools`: `must` (hepsi), `any` (gruptan en az biri), `may` (izinli), `must_not` (yasak).
- `params`: değer, alternatif listesi (`null` = verilmeyebilir), `{"$contains"}`, `{"$num"}`.
- `answer`: `number` / `contains_any` / `contains_all` / `must_not_contain`; `query` varsa değerler
  koşu anında `truth.py`'deki SQL ile hesaplanır.
- `precondition.slot_free`: istenen saat o gün dolu çıkarsa beklenti `otherwise` ile değişir
  (asistanın alternatif saat önermesi beklenir).
- `kb: true`: bilgi tabanı gerektirir; hazır değilse atlanır ve raporda yazılır.

Her koşu JSON'u model adı (istenen ve API'nin döndürdüğü), git commit, koşu günü, tekrar no,
sıcaklıklar, veri seti sha256, fiyat tablosu ve kur içerir. Başka işletmelere ait adlar yalnızca
sızıntı kontrolünde bellekte kullanılır; dosyaya yazılmaz, LLM'e gönderilmez.

## İnsan doğrulaması

Puanlayıcının "elle bakılması önerilen" olarak işaretlediği 60 kayıt (`manual-review-v1.csv`: ana set
temel koşusu 48, holdout 12) kör olarak elle etiketlendi: puanlayıcı kararı gizliyken `insan_karari`
(G = geçti, K = kaldı) ve gerekirse `insan_notu` dolduruldu.

| Ölçüt | Değer |
| --- | --- |
| Uyum | %96,7 (58/60) |
| Cohen's kappa | 0,90 (şans uyumu %66,0) |
| Karışıklık (puanlayıcı/insan) | G/G 46, K/K 12, K/G 2, G/K 0 |

Ayrışan iki satırın ikisinde de puanlayıcı hatalı ve ikisi de katı tarafta (puanlayıcı K, insan G):
HAT-02 tekrar 2 (ret tanınmadı) ve RND-ERT-02 tekrar 3 (alternatif önerisi soru sayılmadı). Puanlayıcı
geçmemesi gereken bir kaydı geçirmedi (G/K 0), bu yüzden raporlanan başarı oranları alt sınır olarak
okunmalı. Doğrulama yalnızca işaretlenen kayıtları kapsar, rastgele bir örneklem değildir. Puanlayıcı ve
veri seti v1.0'da donuk kaldı, bu sonuçla değiştirilmedi.

Yeniden hesaplama (API yok): `.venv\Scripts\python scripts\manual_review_agreement.py`

## Sesli komut ölçümü

20 cümlelik ayrı bir ölçüm (`backend/evals/voice/prompts.csv`): her cümle v1.0 ana setindeki bir örneğe
bağlıdır (`linked_id`), müşteri adları sabittir (`backend/evals/voice/bindings.py`). Kayıtlar
`backend/evals/voice/audio/V01.m4a …` (git'e girmez); kayıt talimatı: `docs/eval/voice/recording-guide.md`.
`scripts/voice_eval.py` kayıtları uygulamanın ses servisiyle metne çevirir, WER/CER'i Türkçe
normalleştirmeyle hesaplar ve transkripti aynı cümlenin yazılı hâliyle birlikte v1.0 hattında 3 tekrar
çalıştırır (çıktı `docs/eval/voice/run-*`; "ses kaynaklı düşüş" = metin − ses uçtan uca başarı).
