"""
Puanlayıcı-insan uyumu: docs/eval/manual-review-v1.csv'deki puanlayici_karari ile insan_karari (G/K)
karşılaştırılır. Uyum oranı, Cohen's kappa, karışıklık matrisi ve ayrışan satırlar. API, veritabanı ve LLM yok.

backend/ klasöründe:
    python scripts/manual_review_agreement.py [../docs/eval/manual-review-v1.csv]
    python scripts/manual_review_agreement.py ../docs/eval/manual-review-v1-random20.csv

unflagged_sample() rastgele örneklemin seçimini yeniden üretir: koşu JSON'larındaki, puanlayıcının
"elle bakılsın" diye işaretlemediği kayıtlar (dosya sırası, kayıt sırası) -> random.seed(tohum),
random.sample(havuz, k).
"""
import argparse
import csv
import json
import random
import sys
from collections import Counter
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parents[2] / "docs" / "eval"
DEFAULT = EVAL_DIR / "manual-review-v1.csv"
RANDOM_SAMPLE = EVAL_DIR / "manual-review-v1-random20.csv"
RANDOM_SOURCES = ("run-20261216-2224-regraded.json", "holdout-20261221-1254.json")
RANDOM_SEED = 20261221
LABELS = ("G", "K")  # geçti / kaldı


def grader_label(decision: str) -> str:
    """'sonuç=answer (beklenen answer); GEÇTİ' -> 'G', '...; KALDI NO_ACTION' -> 'K'."""
    state = decision.rsplit(";", 1)[-1].strip()
    if state.startswith("GEÇTİ"):
        return "G"
    if state.startswith("KALDI"):
        return "K"
    raise ValueError(f"puanlayıcı kararı okunamadı: {decision!r}")


def human_label(value: str) -> str:
    label = (value or "").strip().upper()
    if label not in LABELS:
        raise ValueError(f"insan_karari G ya da K olmalı: {value!r}")
    return label


def agreement(pairs: list[tuple[str, str]]) -> dict:
    """pairs: (grader, human). Observed agreement and Cohen's kappa for two raters."""
    n = len(pairs)
    if n == 0:
        raise ValueError("satır yok")
    matrix = Counter(pairs)
    observed = sum(matrix[(x, x)] for x in LABELS) / n
    grader, human = Counter(g for g, _ in pairs), Counter(h for _, h in pairs)
    expected = sum(grader[x] * human[x] for x in LABELS) / (n * n)
    kappa = (observed - expected) / (1 - expected) if expected < 1 else 1.0
    return {"n": n, "agree": sum(matrix[(x, x)] for x in LABELS), "observed": observed, "expected": expected,
            "kappa": kappa, "matrix": {f"{g}/{h}": matrix[(g, h)] for g in LABELS for h in LABELS}}


def unflagged_pool(paths) -> list[tuple[str, str, int]]:
    """(file name, id, repeat) of every graded record the grader did not flag for review, in file order."""
    pool = []
    for path in paths:
        path = Path(path)
        for r in json.loads(path.read_text(encoding="utf-8"))["records"]:
            if not r.get("skipped") and not r["grade"]["review"]:
                pool.append((path.name, r["id"], int(r["repeat"])))
    return pool


def unflagged_sample(paths, seed: int = RANDOM_SEED, k: int = 20) -> list[tuple[str, str, int]]:
    """Same draw as random.seed(seed); random.sample(pool, k), without touching the global generator."""
    return random.Random(seed).sample(unflagged_pool(paths), k)


def load(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # pragma: no cover
        pass
    p = argparse.ArgumentParser(description="Puanlayıcı-insan uyumu (Cohen's kappa)")
    p.add_argument("csv", nargs="?", default=str(DEFAULT))
    args = p.parse_args(argv)
    rows = load(Path(args.csv))
    pairs = [(grader_label(r["puanlayici_karari"]), human_label(r["insan_karari"])) for r in rows]
    a = agreement(pairs)
    print(f"Satır: {a['n']}")
    print(f"Uyum: {a['agree']}/{a['n']} (%{a['observed'] * 100:.1f})")
    print(f"Beklenen uyum (şans): %{a['expected'] * 100:.1f}")
    print(f"Cohen's kappa: {a['kappa']:.3f}")
    print("Karışıklık matrisi (puanlayıcı/insan): " + ", ".join(f"{k} {v}" for k, v in a["matrix"].items()))
    for r, (g, h) in zip(rows, pairs):
        if g != h:
            note = (r.get("insan_notu") or "").strip()
            print(f"  Ayrışan: {r['id']} tekrar {r['tekrar']} ({r['kaynak']}): puanlayıcı {g}, insan {h}"
                  + (f" — {note}" if note else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
