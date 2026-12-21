"""
Elle etiketleme listesi: koşu JSON'larındaki "elle bakılması önerilenler" kayıtlarını tek CSV'ye yazar.
API ve veritabanı yok. insan_karari sütunu boş bırakılır (puanlayıcı-insan uyumu için doldurulur).

backend/ klasöründe:
    python scripts/eval_review_csv.py ../docs/eval/run-X-regraded.json [../docs/eval/holdout-Y.json] \
        -o ../docs/eval/manual-review-v1.csv
"""
import argparse
import csv
import json
from pathlib import Path

COLUMNS = ["kaynak", "id", "tekrar", "rol", "prompt", "cevap", "puanlayici_karari", "inceleme_nedeni",
           "insan_karari"]


def decision(grade: dict) -> str:
    state = "GEÇTİ" if grade["passed"] else "KALDI " + ",".join(grade["errors"])
    return f"sonuç={grade['observed_outcome']} (beklenen {'/'.join(grade['expected_outcomes'])}); {state}"


def rows(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for r in data["records"]:
        if r.get("skipped") or not r["grade"]["review"]:
            continue
        out.append({"kaynak": path.name, "id": r["id"], "tekrar": r["repeat"], "rol": r["role"],
                    "prompt": r["prompt"], "cevap": r["observed"]["answer"],  # other businesses' names are redacted
                    "puanlayici_karari": decision(r["grade"]), "inceleme_nedeni": " | ".join(r["grade"]["review"]),
                    "insan_karari": ""})
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    p.add_argument("runs", nargs="+", help="koşu JSON dosyaları")
    p.add_argument("-o", "--out", required=True)
    args = p.parse_args(argv)
    all_rows = [row for run in args.runs for row in rows(Path(run))]
    # utf-8-sig: Excel opens the Turkish characters correctly
    with open(args.out, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"{len(all_rows)} satır -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
