"""
Frozen evaluation version. v1.0 = dataset.jsonl + dataset_holdout.jsonl + grader.py as committed with
this file; tests/test_assistant_eval.py fails if any of them changes without a new version. The
measurement after the product fixes must be taken with the same v1.0.
"""
import hashlib
from pathlib import Path

EVAL_VERSION = "1.0"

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
