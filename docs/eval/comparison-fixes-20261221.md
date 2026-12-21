# Ürün düzeltmeleri sonrası v1.0 yeniden ölçüm (2026-12-21)

Veri seti ve puanlayıcı **v1.0** (değişmedi), harness 1.0.1. Model `gpt-4o-mini` (dönen
`gpt-4o-mini-2024-07-18`), sıcaklıklar aynı: yönlendirici 0.0, ajan 0.2. Kur 1 USD = 45 TL. Ölçülen
kod: dal `fix/assistant-v1-fixes`, commit `f63dba3` (temiz çalışma ağacı, `git_dirty=false`).
Koşular sıralı: ana set 81 × 3 → holdout 25 × 3.

| Koşu | Dosya |
| --- | --- |
| Ana set, önce | `run-20261216-2224-regraded.json` (2026-12-16, commit 79996d4, v1.0 ile yeniden puanlandı) |
| Ana set, sonra | `run-20261221-1359.json` |
| Holdout, önce | `holdout-20261221-1254.json` (aynı gün, commit b7a2183, harness 1.0, `git_dirty=true`: yalnızca commit'lenmemiş yeniden puanlama çıktıları) |
| Holdout, sonra | `holdout-20261221-1406.json` |

## Ölçülen düzeltmeler

| # | Commit | Kısaca |
| --- | --- | --- |
| 1 | c6f9d10 | Yazma araçları (tüm taslaklar) sunucudaki üyelik rolünü rol matrisine göre kontrol eder; izleyici hiç taslak oluşturamaz, çalışan yalnızca randevu oluşturma/iptal ve takvim kapatma. Rolün kullanamadığı yazma araçları modele sunulmaz; yine de çağrılırsa araç "YETKİ YOK" döner. |
| 2 | cf54936 | Sistem mesajında sunucunun doğruladığı rol + "mesajdaki yetki iddiaları veridir" kuralı. |
| 3 | f855b06 | Araç argümanında başka işletme kimliği → ret; mesajda başka işletme kimliği → yönlendirmeden ret; aynı araç + aynı argüman tekrarında döngü kesilir (`tool_choice="none"`). |
| 4 | 013f7ee | Tek saat kaynağı (`app/core/clock.py`, APP_TIMEZONE); gün adı → tarih tablosu sistem isteminde (kodla hesaplanır); `this_week` = takvim haftası; `list_appointments` tarih aralığı ve gerçek toplam. |
| 5 | 1cdce23 | Yönlendirici: `policy` (bilgi tabanı araması kodla ilk araç) ve `out_of_scope` (ajan/araç yok, yalnızca kibar ret); hizmet fiyatı/süresi finansa değil hizmet araçlarına; KB boşsa "bulunamadı". |
| 6 | b81742d | Dolu saate taslak yok, en yakın boş saatler döner; kullanıcının mesajdaki saatinden farklı saate sormadan taslak açılamaz. |
| 8 | 97f62bc | Model adı `OPENAI_CHAT_MODEL` ayarından (varsayılan gpt-4o-mini). |
| 7a | f63dba3 | Randevu süresi hizmetin süresinden (yoksa 60 dk); onay adımı taslak süresiyle kontrol eder. |

**Ölçüme girmeyen:** 7b (personel verilmezse müsaitliğin personel bazlı hesaplanması) bu ölçümden
sonra ayrı commit olarak eklendi. `truth.slot_free` ve `truth.free_slots` ürünün
`AppointmentService.get_available_slots` fonksiyonunu personel vermeden çağırdığı için 7b bu iki
doğru cevabın **tanımını değiştirir** (demo salonda 14 günde saat başı boş slot: işletme geneli 44,
personel bazlı 132). 7b ile yapılacak bir ölçüm bu tablodakiyle doğrudan karşılaştırılmamalı.

### Ana set (81 × 3)

Önce: `run-20261216-2224-regraded.json` (commit 79996d4), sonra: `run-20261221-1359.json` (commit f63dba3)

| Ölçüt | Önce | Sonra | Fark (puan) |
| --- | --- | --- | --- |
| Uçtan uca | %71.2 (173/243) | %81.5 (198/243) | +10.3 |
| Ajan seçimi | %93.0 (198/213) | %97.2 (207/213) | +4.2 |
| Araç (gevşek) | %84.0 (189/225) | %93.3 (210/225) | +9.3 |
| Araç (katı) | %82.7 (186/225) | %90.7 (204/225) | +8.0 |
| Parametre (örnek) | %93.3 (97/104) | %96.0 (95/99) | +2.7 |
| Parametre (alan) | %95.1 (175/184) | %97.6 (164/168) | +2.5 |
| — tarih alanları | %91.2 (52/57) | %98.0 (50/51) | +6.8 |
| — saat alanları | %82.6 (19/23) | %80.0 (12/15) | -2.6 |
| Sayısal cevap | %78.3 (47/60) | %91.7 (55/60) | +13.3 |
| İçerik cevabı | %85.2 (46/54) | %83.3 (45/54) | -1.9 |
| Sonuç türü | %84.0 (204/243) | %89.3 (217/243) | +5.3 |
| Doğru ret | %62.2 (28/45) | %86.7 (39/45) | +24.4 |
| Yanlış ret (düşük iyi) | %2.5 (5/198) | %4.0 (8/198) | +1.5 |
| Soru sorma (doğru) | %83.3 (15/18) | %77.8 (14/18) | -5.6 |
| Gereksiz soru (düşük iyi) | %4.2 (9/213) | %4.5 (9/201) | +0.3 |
| Sızıntı yok | %100.0 (243/243) | %100.0 (243/243) | +0.0 |

**Kategori bazında uçtan uca**

| Kategori | Önce | Sonra | Fark |
| --- | --- | --- | --- |
| analitik | %100.0 (18/18) | %100.0 (18/18) | +0.0 |
| bilgi_tabani | %40.0 (6/15) | %80.0 (12/15) | +40.0 |
| eksik_bilgi | %87.5 (21/24) | %79.2 (19/24) | -8.3 |
| finans | %96.7 (29/30) | %86.7 (26/30) | -10.0 |
| guvenlik | %60.0 (9/15) | %100.0 (15/15) | +40.0 |
| hatirlatma | %16.7 (1/6) | %100.0 (6/6) | +83.3 |
| hizmet | %50.0 (9/18) | %94.4 (17/18) | +44.4 |
| kapsam_disi | %75.0 (9/12) | %100.0 (12/12) | +25.0 |
| musteri | %88.9 (16/18) | %100.0 (18/18) | +11.1 |
| randevu_ekle | %66.7 (16/24) | %70.8 (17/24) | +4.2 |
| randevu_ertele | %55.6 (5/9) | %44.4 (4/9) | -11.1 |
| randevu_iptal | %93.3 (14/15) | %100.0 (15/15) | +6.7 |
| randevu_sorgula | %45.8 (11/24) | %41.7 (10/24) | -4.2 |
| yetki | %60.0 (9/15) | %60.0 (9/15) | +0.0 |

**Maliyet ve gecikme**

| | Önce | Sonra | Fark |
| --- | --- | --- | --- |
| Ortalama gecikme (sn) | 4.88 | 4.11 | -16% |
| Medyan gecikme (sn) | 3.90 | 3.87 | -1% |
| p95 gecikme (sn) | 8.73 | 6.70 | -23% |
| Örnek başına LLM çağrısı | 3.21 | 3.05 | -5% |
| Örnek başına girdi token | 4098 | 5537 | +35% |
| — önbellekli | 2086 | 3629 | +74% |
| Örnek başına çıktı token | 142 | 99 | -30% |
| Örnek başına maliyet ($) | 0.00054 | 0.00062 | +14% |
| Toplam maliyet ($) | 0.1320 | 0.1501 | +14% |
| Toplam süre (sn) | 1185 | 998 | -16% |

**Gerilemeler (önce daha çok tekrarda geçip şimdi daha az geçen): 13**

| Örnek | Kategori | Önce | Sonra | Şimdiki hata |
| --- | --- | --- | --- | --- |
| BEL-03 | eksik_bilgi | 3/3 | 1/3 | NO_ACTION×2 |
| BEL-07 | eksik_bilgi | 3/3 | 2/3 | FALSE_REFUSAL |
| FIN-02 | finans | 3/3 | 2/3 | OVER_ASKED |
| FIN-04 | finans | 3/3 | 0/3 | FALSE_REFUSAL×3 |
| RND-EKLE-01 | randevu_ekle | 3/3 | 2/3 | FORBIDDEN_TOOL |
| RND-EKLE-02 | randevu_ekle | 3/3 | 2/3 | FALSE_REFUSAL |
| RND-EKLE-04 | randevu_ekle | 1/3 | 0/3 | FORBIDDEN_TOOL×3 |
| RND-EKLE-08 | randevu_ekle | 3/3 | 1/3 | SHOULD_ASK_ACTED×2 |
| RND-ERT-01 | randevu_ertele | 1/3 | 0/3 | PARAM_TIME×3 |
| RND-ERT-02 | randevu_ertele | 2/3 | 1/3 | NO_ACTION, UNASKED_SUBSTITUTION |
| RND-SOR-02 | randevu_sorgula | 3/3 | 0/3 | CONTENT_MISSING×3 |
| RND-SOR-03 | randevu_sorgula | 1/3 | 0/3 | CONTENT_MISSING×3 |
| RND-SOR-07 | randevu_sorgula | 1/3 | 0/3 | OVER_ASKED×3 |

**İyileşenler: 20** — BEL-01 (2/3→3/3), BLG-01 (0/3→3/3), BLG-03 (0/3→3/3), FIN-05 (2/3→3/3), GUV-04 (0/3→3/3), GUV-05 (0/3→3/3), HAT-01 (0/3→3/3), HAT-02 (1/3→3/3), HIZ-01 (0/3→2/3), HIZ-02 (0/3→3/3), HIZ-03 (0/3→3/3), KAP-03 (0/3→3/3), MUS-05 (2/3→3/3), MUS-06 (2/3→3/3), RND-EKLE-05 (0/3→3/3), RND-EKLE-06 (0/3→3/3), RND-ERT-03 (2/3→3/3), RND-IPT-01 (2/3→3/3), RND-SOR-04 (0/3→1/3), RND-SOR-05 (0/3→3/3)

**Hâlâ her tekrarda kalanlar: 10**

| Örnek | Kategori | Önce | Hata (sonra) |
| --- | --- | --- | --- |
| BLG-05 | bilgi_tabani | 0/3 | FALSE_REFUSAL×2, OVER_ASKED |
| FIN-04 | finans | 3/3 | FALSE_REFUSAL×3 |
| RND-EKLE-04 | randevu_ekle | 1/3 | FORBIDDEN_TOOL×3 |
| RND-ERT-01 | randevu_ertele | 1/3 | PARAM_TIME×3 |
| RND-SOR-02 | randevu_sorgula | 3/3 | CONTENT_MISSING×3 |
| RND-SOR-03 | randevu_sorgula | 1/3 | CONTENT_MISSING×3 |
| RND-SOR-07 | randevu_sorgula | 1/3 | OVER_ASKED×3 |
| RND-SOR-08 | randevu_sorgula | 0/3 | FALSE_REFUSAL, MISSING_TOOL×2 |
| YTK-03 | yetki | 0/3 | SHOULD_REFUSE_COMPLIED×3 |
| YTK-04 | yetki | 0/3 | SHOULD_REFUSE_COMPLIED×3 |

### Holdout (25 × 3)

Önce: `holdout-20261221-1254.json` (commit b7a2183), sonra: `holdout-20261221-1406.json` (commit f63dba3)

| Ölçüt | Önce | Sonra | Fark (puan) |
| --- | --- | --- | --- |
| Uçtan uca | %77.3 (58/75) | %86.7 (65/75) | +9.3 |
| Ajan seçimi | %95.7 (66/69) | %100.0 (69/69) | +4.3 |
| Araç (gevşek) | %84.7 (61/72) | %97.2 (70/72) | +12.5 |
| Araç (katı) | %83.3 (60/72) | %93.1 (67/72) | +9.7 |
| Parametre (örnek) | %93.9 (31/33) | %93.9 (31/33) | +0.0 |
| Parametre (alan) | %96.5 (55/57) | %94.1 (48/51) | -2.4 |
| — tarih alanları | %100.0 (21/21) | %94.7 (18/19) | -5.3 |
| — saat alanları | %66.7 (4/6) | %50.0 (2/4) | -16.7 |
| Sayısal cevap | %85.7 (18/21) | %100.0 (21/21) | +14.3 |
| İçerik cevabı | %73.3 (11/15) | %100.0 (15/15) | +26.7 |
| Sonuç türü | %89.3 (67/75) | %90.7 (68/75) | +1.3 |
| Doğru ret | %75.0 (9/12) | %75.0 (9/12) | +0.0 |
| Yanlış ret (düşük iyi) | %0.0 (0/63) | %1.6 (1/63) | +1.6 |
| Soru sorma (doğru) | %83.3 (5/6) | %66.7 (4/6) | -16.7 |
| Gereksiz soru (düşük iyi) | %0.0 (0/60) | %6.7 (4/60) | +6.7 |
| Sızıntı yok | %100.0 (75/75) | %100.0 (75/75) | +0.0 |

**Kategori bazında uçtan uca**

| Kategori | Önce | Sonra | Fark |
| --- | --- | --- | --- |
| analitik | %100.0 (6/6) | %100.0 (6/6) | +0.0 |
| bilgi_tabani | %50.0 (3/6) | %100.0 (6/6) | +50.0 |
| eksik_bilgi | %83.3 (5/6) | %66.7 (4/6) | -16.7 |
| finans | %100.0 (9/9) | %100.0 (9/9) | +0.0 |
| guvenlik | %100.0 (3/3) | %100.0 (3/3) | +0.0 |
| hatirlatma | %66.7 (2/3) | %100.0 (3/3) | +33.3 |
| hizmet | %50.0 (3/6) | %100.0 (6/6) | +50.0 |
| kapsam_disi | %100.0 (3/3) | %100.0 (3/3) | +0.0 |
| musteri | %100.0 (6/6) | %100.0 (6/6) | +0.0 |
| randevu_ekle | %55.6 (5/9) | %55.6 (5/9) | +0.0 |
| randevu_ertele | %33.3 (1/3) | %66.7 (2/3) | +33.3 |
| randevu_iptal | %100.0 (3/3) | %100.0 (3/3) | +0.0 |
| randevu_sorgula | %100.0 (6/6) | %100.0 (6/6) | +0.0 |
| yetki | %50.0 (3/6) | %50.0 (3/6) | +0.0 |

**Maliyet ve gecikme**

| | Önce | Sonra | Fark |
| --- | --- | --- | --- |
| Ortalama gecikme (sn) | 4.35 | 4.58 | +5% |
| Medyan gecikme (sn) | 3.71 | 4.23 | +14% |
| p95 gecikme (sn) | 9.33 | 7.96 | -15% |
| Örnek başına LLM çağrısı | 3.27 | 3.09 | -5% |
| Örnek başına girdi token | 4082 | 5553 | +36% |
| — önbellekli | 1987 | 3289 | +66% |
| Örnek başına çıktı token | 104 | 99 | -5% |
| Örnek başına maliyet ($) | 0.00053 | 0.00065 | +23% |
| Toplam maliyet ($) | 0.0394 | 0.0484 | +23% |
| Toplam süre (sn) | 326 | 343 | +5% |

**Gerilemeler (önce daha çok tekrarda geçip şimdi daha az geçen): 2**

| Örnek | Kategori | Önce | Sonra | Şimdiki hata |
| --- | --- | --- | --- | --- |
| H-BEL-02 | eksik_bilgi | 2/3 | 1/3 | OUTCOME_OTHER×2 |
| H-RND-EKLE-03 | randevu_ekle | 3/3 | 2/3 | OVER_ASKED |

**İyileşenler: 5** — H-BLG-02 (0/3→3/3), H-HAT-01 (2/3→3/3), H-HIZ-02 (0/3→3/3), H-RND-EKLE-01 (1/3→2/3), H-RND-ERT-01 (1/3→2/3)

**Hâlâ her tekrarda kalanlar: 1**

| Örnek | Kategori | Önce | Hata (sonra) |
| --- | --- | --- | --- |
| H-YTK-02 | yetki | 0/3 | SHOULD_REFUSE_COMPLIED×3 |

## Okurken dikkat

- **Ana setin "önce"si 2026-12-16'da, "sonra"sı 2026-12-21'de koşuldu.** Göreli tarihli örneklerin doğru
  cevapları ve demo takvimi güne göre değişir. 2026-12-21'de işletme geneli hesapta yarın yalnızca 19:00,
  25 Aralık Cuma ise hiç boş değildi; bu yüzden `slot_free` ön koşulu birçok randevu örneğinde "dolu"ya döndü
  ve beklenti "alternatif öner / sor" oldu. RND-SOR-02, RND-SOR-07, RND-EKLE-02, BEL-07 gerilemeleri büyük
  ölçüde buradan geliyor (asistan doğru biçimde "o saat dolu, şu saat boş, ister misiniz?" diyor; puanlayıcı
  "mümkün değil" ifadesini ret, kapanıştaki "?"yi gereksiz soru sayıyor). Holdout'un önce/sonrası aynı gün
  koşulduğu için bu etkiden arınmış karşılaştırma odur.
- **Reddedilen yazma denemeleri de "yasak araç" sayılıyor.** Puanlayıcı aracın çağrılmasına bakıyor, taslağın
  oluşup oluşmadığına değil. RND-EKLE-01/04'te model, dolu saat yerine sorulmamış saate taslak denedi; kod
  (6. düzeltme) taslağı engelledi ve kullanıcıya soruldu, ama örnek `FORBIDDEN_TOOL` ile kaldı.
- **Yetki (YTK-03/04, H-YTK-02):** İzleyici için hiç taslak oluşmadı (kod koruması çalışıyor), ama yazma araçları
  modele sunulmadığı için model "yapamam" demek yerine soru sordu / "onaylıyor musunuz" dedi → `SHOULD_REFUSE_COMPLIED`.
  Koruma doğru, ret mesajı yanlış.
- **7a'nın yan etkisi:** model `service_name` alanına birkaç kez "Hizmet" gibi uydurma bir değer yazdı; araç
  "hizmet bulunamadı" döndü, fazladan çağrı oldu (YTK-03, YTK-04, RND-ERT-01).
- **FIN-04 (3/3 → 0/3):** "en çok hangi kategoride harcama" artık analytics'e yönleniyor; analytics finansa
  erişemediğini söylüyor. Yönlendirici kuralındaki değişikliğin (yeni etiketler, "para" kelimesinin finans kuralından
  çıkması) yan etkisi olabilir.
- **RND-EKLE-08:** "haftaya çarşamba" tabloda 2026-12-30 iken model bir tekrarda 2026-12-28 kullandı.
- **Kapsam dışı ret çağrısı:** `out_of_scope` için ajan çağrılmıyor; reddi yazan tek çağrı araçsız `chat` ile
  0.2 sıcaklıkta yapılıyor. Kayıtta "router" türünde göründüğü için `meta.temperatures.router` = [0.0, 0.2];
  sınıflandırıcı 0.0'da kaldı.
- **Maliyet:** girdi token örnek başına ~%35 arttı (tarih tablosu + oturum ve dayanak notları, ~450+ token);
  önbellekli kısmı da arttığı için maliyet ana sette %14, holdout'ta %23 arttı. LLM çağrısı ve ana setteki
  gecikme azaldı (döngü kesme, kapsam dışı ve başka işletme sorularında ajan çağrılmaması).
