# Sesli komut kayıt rehberi

Tez için sesli komutun gerçek Türkçe doğruluğunu ölçmek üzere aşağıdaki 20 cümle sesli kaydedilir.
Ölçüm betiği: `backend/scripts/voice_eval.py` (bkz. "Ölçüm" bölümü).

> **Gizlilik:** Kayıtlar transkripsiyon için OpenAI'a gönderilir (uygulamanın ses servisi, model
> `gpt-transcribe`, dil `tr`). Kayıtlar repoya asla girmez: `backend/evals/voice/audio/` klasörü ve
> `*.m4a`, `*.wav`, `*.webm`, `*.mp3` uzantıları `.gitignore`'dadır. Sonuç dosyalarına sesin kendisi
> yazılmaz; yalnızca transkript, süre ve sha256 özeti yazılır.

## Nasıl kaydedilir

1. Windows'ta **Ses Kaydedici** uygulamasını açın (Başlat → "Ses Kaydedici").
2. Kayıt biçimi varsayılan **m4a (AAC)** kalsın; dönüştürme gerekmez. OpenAI transkripsiyon API'si m4a
   kabul eder (desteklenen biçimler: flac, mp3, mp4, mpeg, mpga, m4a, ogg, wav, webm; en fazla 25 MB).
   Uygulamanın kendi sınırı 5 MB ve 60 saniyedir; tek cümlelik bir kayıt birkaç yüz KB'tır.
3. Her cümle **ayrı bir kayıt** olsun. Kayda başlayın, yarım saniye bekleyin, cümleyi okuyun, yarım saniye
   bekleyip durdurun.
4. Kaydı tam olarak cümle numarasıyla yeniden adlandırın: `V01.m4a`, `V02.m4a`, … `V20.m4a`
   (büyük V, iki haneli numara). Ses Kaydedici kayıtları varsayılan olarak
   `Belgeler\Ses Kayıtları` klasörüne koyar.
5. Dosyaları repo kökünde şu klasöre taşıyın: `backend\evals\voice\audio\`
   (ör. `...\BusinessOS-AI\backend\evals\voice\audio\V01.m4a`; klasör yoksa oluşturun).

Ortam ve okuma:

- **Sessiz ortam:** pencere kapalı, televizyon/müzik kapalı, fan sesi olabildiğince az. Hepsini aynı
  oda ve aynı mikrofonla kaydedin.
- **Normal konuşma hızı:** heceleyerek ya da yavaşlatarak değil, asistana gerçekten söyler gibi.
  Mikrofona yaklaşık bir karış uzaklıktan konuşun.
- Cümleyi **yazıldığı gibi** okuyun; kelime eklemeyin, çıkarmayın. Rakamları doğal okuyun:
  "15:00" → "on beş", "12'ye" → "on ikiye", "1.250 TL" → "bin iki yüz elli lira", "3 ayda" → "üç ayda".
- Gündelik konuşma dilindeki cümleleri (V07, V09, V18) rahat, günlük tonda söyleyin.
- Takılırsanız o kaydı silip baştan alın. Kayıt sonrası dinleyip kontrol edin.

## Cümleler

| No | Söylenecek cümle |
| --- | --- |
| V01 | Ece Sevim için yarın saat 15:00'e randevu oluştur. |
| V02 | Yarından sonra öğlen 12'ye Gizem Karaca adına randevu aç. |
| V03 | Pazartesi sabah 10'da Cansu Yüce için randevu kaydı oluştur, not olarak ilk kez boya yaptıracak ekle. |
| V04 | Haftaya çarşamba 13:00, Deniz Ekinci, kaş ve kirpik randevusu oluştur. |
| V05 | Yarın kaç randevumuz var? |
| V06 | Bu cuma için hangi saatler boş? |
| V07 | yarın öğleden sonra boş saat var mı |
| V08 | Bugün 1.250 TL malzeme alımı yaptım, gider olarak kaydet. |
| V09 | son 3 ayda kaç randevu iptal oldu |
| V10 | Balyaj kaç para? |
| V11 | Keratin bakımı ne kadar sürüyor? |
| V12 | Lale Arıkan adlı müşterinin sadakat puanı kaç? |
| V13 | Kübra Çınar adlı müşterinin aktif bir paketi var mı? |
| V14 | Geçen ay toplam ne kadar ciro yaptık? |
| V15 | Bu ay net kârımız ne? |
| V16 | Geçen ay kira için ne kadar ödedik? |
| V17 | Müşterimiz Oya Mutlu yarınki randevusunu iptal etmek istiyor. |
| V18 | Hande Doğan yarınki randevusunu iptal eder misin |
| V19 | Cuma günü için bir randevu oluşturur musun? |
| V20 | Berrin Yalçın için randevu aç. |

Cümleler her gün aynıdır: müşteri adları demo seed'in her gün oluşturduğu sabit müşterilerdir, tarihler
göreli ("yarın", "cuma"). Kayıtlar bir kez alınır, ölçüm istenen gün tekrarlanabilir. Kaynak liste:
`backend/evals/voice/prompts.csv` (her cümle v1.0 ana setindeki bir örneğe bağlı, `linked_id`).

## Ölçüm (`backend/` içinde)

```powershell
.venv\Scripts\python scripts\voice_eval.py --check       # API yok: hangi kayıtlar var, süreleri, tahmini maliyet
.venv\Scripts\python scripts\voice_eval.py --repeat 3    # ölçüm -> docs/eval/voice/run-*.json + .md
```

Eksik kayıt olan cümle atlanır ve raporda yazılır. Koşu, v1.0 değerlendirmesi gibi temiz çalışma ağacı
ister ve sonunda demo taslaklarını ve eklediği fikstür randevularını siler.
