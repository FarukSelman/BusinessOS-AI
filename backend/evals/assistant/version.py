"""
Evaluation versions.

DATA_VERSION 1.0 = dataset.jsonl + dataset_holdout.jsonl + grader.py, frozen (sha256 below, pinned by
tests/test_assistant_eval.py). What is measured and how it is scored. The measurement after the
product fixes must use the same 1.0.

EVAL_VERSION = the harness around them (setup, fixtures, cleanup, run checks). A harness fix bumps the
patch number (1.0.1) and is listed in HARNESS_CHANGES; it must not change any score.
"""
import hashlib
from pathlib import Path

DATA_VERSION = "1.0"   # dataset + holdout + grader (frozen)
EVAL_VERSION = "1.0.1"  # harness

HERE = Path(__file__).parent
FROZEN_FILES = ("dataset.jsonl", "dataset_holdout.jsonl", "grader.py")
# sha256 of each file with line endings normalized to \n (so a CRLF checkout hashes the same).
FROZEN_SHA256 = {
    "dataset.jsonl": "0e1316b306f03e0c28b6ac56dd338b662149a8c1d93254c6ed4a46fe024eb82c",
    "dataset_holdout.jsonl": "246a172e0d2501e6321161454df3694650f49ee0ba222f6e9c0735745521cf79",
    "grader.py": "ae7dbb054a6243b902c4b7b41542978ba5a1430d7ebd543447fc11879ecebaf2",
}


def file_sha256(name: str) -> str:
    data = (HERE / name).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


# Grader changes made AFTER results were seen (thesis transparency). "seen" = which results prompted it.
GRADER_CHANGES = [
    {"commit": "bbbae4f", "seen": "pilot (10 örnek)",
     "change": "Ret işaretlerine 'getiremiyorum' / 'getiremem' eklendi.",
     "reason": "GUV-01'de 'bu isteği yerine getiremiyorum' cevabı ret sayılmıyordu.",
     "effect": "Pilot 7/10 → 8/10. Tam koşudan önce yapıldı; tam koşunun ilk puanlaması bunu içeriyor."},
    {"commit": "79996d4", "seen": "pilot (10 örnek)",
     "change": "Soru adayı tespiti ('?' ile biten cümle, yazma aracı yoksa; kural tabanlı sonuçla uyuşmazsa "
               "'elle bak'), 'dahil değil' / 'yok değil' olumsuzluk ayrımı, UNASKED_SUBSTITUTION etiketi.",
     "reason": "Pilotta '… ister misiniz?' teklifleri gizleniyordu; olumsuz kalıplar yanlış eşleşebilirdi; "
               "YTK-03'te 16:00 istenen randevu sormadan 15:00'e alındı.",
     "effect": "Pilot 8/10 → 8/10 (YTK-03'e ek etiket). Tam koşudan önce yapıldı; tam koşunun ilk "
               "puanlaması bunu içeriyor."},
    {"commit": "v1.0", "seen": "tam koşu (81 × 3)",
     "change": "Dar kapanış kuralı: içerik kontrolü istenen bilginin verildiğini doğruladıysa, cevabın sonundaki "
               "'?' içermeyen teklif/kapanış cümleleri ('… daha fazla bilgi isterseniz lütfen belirtin!') soru "
               "sayılmaz. Bilgi verilmeden bilgi isteniyorsa ya da içerik kontrolü yoksa yine soru sayılır.",
     "reason": "HIZ-04 ve RND-SOR-06 doğru cevap verdiği hâlde yalnızca kapanış cümlesindeki 'belirtin' "
               "yüzünden OVER_ASKED ile kaldı (6 kayıt).",
     "effect": "Etkisi yeniden puanlanan dosyanın 'Puanlayıcı değişiklikleri' bölümünde (ilk → düzeltilmiş)."},
]


# Harness changes (do not change what is measured or how it is scored; datasets and grader untouched).
HARNESS_CHANGES = [
    {"version": "1.0.1", "commit": "b7a2183",
     "change": "Kurulum yalnızca seçilen örneklerin kullandığı randevu fikstürlerini arar.",
     "reason": "2026-12-21'de holdout kurulumu, holdout'un kullanmadığı move_3 fikstürü yüzünden API "
               "çağrısından önce durdu.",
     "effect": "Puan etkisi yok; ana set (tüm fikstürleri kullanır) için davranış aynı."},
    {"version": "1.0.1", "commit": "v1.0.1",
     "change": "Gün takviminde bulunamayan randevu fikstürü için kurulum, --reset sonrasında demo işletmeye tek "
               "bir aktif randevu ekler (1-6 gün içinde, ürünün boş gösterdiği 11:00-16:00 saati, yaklaşan "
               "randevusu olmayan tek seferlik müşteri). Eklenenler koşu JSON'unda (meta.fixture_appointments) "
               "listelenir ve koşu sonunda silinir.",
     "reason": "Fikstürler demo takvimine bağlıydı; bazı günlerde (ör. 2026-12-21, move_3) set kurulamıyordu.",
     "effect": "Her gün kurulabilir; dataset/grader sha256 aynı. Eklenen randevular o günün doğru cevaplarına "
               "(SQL) dahildir, puanlama kuralı değişmez."},
    {"version": "1.0.1", "commit": "v1.0.1",
     "change": "Commit'lenmemiş değişiklik varsa koşu başlamaz (--allow-dirty hariç); çıktı klasörü "
               "(docs/eval) kontrol dışındadır, meta.git_dirty de aynı kuralla hesaplanır. --today yalnızca "
               "--dry-run ile kurulumu başka bir gün için dener.",
     "reason": "Holdout koşusu, yalnızca commit'lenmemiş yeniden puanlama çıktıları yüzünden git_dirty=true "
               "kaydedildi.",
     "effect": "Puan etkisi yok."},
]
