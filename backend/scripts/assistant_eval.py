"""
Yapay zekâ asistanı değerlendirme seti (tez). Gerçek OpenAI API'sini çağırır:
normal test takımında çalışmaz.

backend/ klasöründe, sanal ortamla:

    python scripts/assistant_eval.py --dry-run            # API çağrısı yok: istemleri ve doğru cevapları göster
    python scripts/assistant_eval.py --pilot              # 10 örneklik pilot -> docs/eval/pilot/ (commit'e girmez)
    python scripts/assistant_eval.py --repeat 3           # tam koşu -> docs/eval/
    python scripts/assistant_eval.py --ids FIN-01,YTK-03  # belirli örnekler (pilot klasörüne yazar)
    python scripts/assistant_eval.py --holdout --repeat 3 # holdout seti (25 örnek) -> docs/eval/holdout-*

Varsayılan olarak önce demo işletmeyi sıfırlar (seed_demo --reset --with-docs; bilgi tabanı
için küçük bir embedding maliyeti) ve sonda koşu sırasında oluşan onay bekleyen taslakları
siler. Yalnızca demo işletmeye dokunur. Koşular sıralıdır, paralel çağrı yapılmaz.

DEMO_PASSWORD verilmezse --reset demo kullanıcılarına yeni rastgele bir şifre verir ve
şifreyi yazdırmaz; arayüzden girmek için seed_demo.py'yi DEMO_PASSWORD ile yeniden çalıştırın.
"""
import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

import os  # noqa: E402

os.chdir(BACKEND_DIR)  # .env and storage/ are relative to backend/

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # pragma: no cover
    pass

from evals.assistant.pricing import load_pricing  # noqa: E402
from evals.assistant.version import DATA_VERSION, EVAL_VERSION, GRADER_CHANGES, HARNESS_CHANGES  # noqa: E402
from evals.assistant.report import markdown, summarize  # noqa: E402
from evals.assistant.runner import DATASET, DATASET_HOLDOUT, Runner, git_info, load_dataset, regrade, select  # noqa: E402

OUT_DIR = BACKEND_DIR.parent / "docs" / "eval"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Asistan değerlendirme seti")
    p.add_argument("--pilot", action="store_true", help="yalnızca pilot işaretli örnekler (docs/eval/pilot/)")
    p.add_argument("--only", help="virgülle kategori listesi")
    p.add_argument("--ids", help="virgülle örnek kimlikleri")
    p.add_argument("--repeat", type=int, default=1, help="tekrar sayısı (tam koşu için 3)")
    p.add_argument("--dataset", default=str(DATASET))
    p.add_argument("--holdout", action="store_true", help="holdout veri seti (dataset_holdout.jsonl)")
    p.add_argument("--pricing", help="fiyat tablosu JSON (varsayılan evals/assistant/pricing.json)")
    p.add_argument("--usd-try", type=float, help="1 USD kaç TL (varsayılan fiyat tablosundaki değer)")
    p.add_argument("--no-reset", action="store_true", help="demo işletmeyi sıfırlamadan çalıştır")
    p.add_argument("--no-docs", action="store_true", help="sıfırlarken bilgi tabanı belgelerini ekleme")
    p.add_argument("--dry-run", action="store_true", help="API çağırmadan istemleri ve doğru cevapları yazdır")
    p.add_argument("--out-dir", help="çıktı klasörü")
    p.add_argument("--regrade", metavar="JSON", help="kayıtlı bir koşuyu API çağırmadan yeniden puanla")
    p.add_argument("--allow-dirty", action="store_true",
                   help="commit'lenmemiş değişiklik varken de koş (çıktı klasörü zaten sayılmaz)")
    p.add_argument("--today", type=date.fromisoformat, metavar="YYYY-AA-GG",
                   help="yalnızca --dry-run ile: koşu gününü taklit et; demo o güne göre yeniden kurulur "
                        "(belgesiz, embedding çağrısı yok)")
    args = p.parse_args(argv)
    if args.today and not args.dry_run:
        p.error("--today yalnızca --dry-run ile kullanılabilir (gerçek koşu her zaman bugünün tarihiyle yapılır)")

    pricing = load_pricing(args.pricing)
    usd_try = args.usd_try or pricing.get("default_usd_try") or 0

    if args.regrade:
        return regrade_file(Path(args.regrade))
    dataset_path = (DATASET_HOLDOUT if args.holdout else Path(args.dataset)).resolve()
    samples = select(load_dataset(dataset_path), pilot=args.pilot,
                     only=args.only.split(",") if args.only else None,
                     ids=args.ids.split(",") if args.ids else None)
    if not samples:
        print("Seçime uyan örnek yok.")
        return 2

    partial = args.pilot or args.only or args.ids
    out_dir = Path(args.out_dir) if args.out_dir else (OUT_DIR / "pilot" if partial else OUT_DIR)
    excludes = (OUT_DIR, out_dir)
    if not args.dry_run:
        info = git_info(excludes)
        if info["dirty"] and not args.allow_dirty:
            print("Çalışma ağacında commit'lenmemiş değişiklik var (çıktı klasörü sayılmadı); koşu başlamadı. "
                  "Önce commit'leyin ya da --allow-dirty verin:")
            for line in info["dirty_files"]:
                print("  " + line)
            return 3

    runner = Runner(pricing=pricing, usd_try=usd_try,
                    reset=(not args.no_reset and not args.dry_run) or bool(args.today),
                    with_docs=not args.no_docs and not args.today, today=args.today)
    runner.output_excludes = excludes
    if args.dry_run:
        for row in runner.dry_run(samples):
            print(json.dumps(row, ensure_ascii=False, default=str))
        return 0

    meta, records = runner.run(samples, args.repeat, dataset_path)
    meta["allow_dirty"] = bool(args.allow_dirty)
    meta["mode"] = "pilot" if args.pilot else ("kısmi" if partial else ("holdout" if args.holdout else "tam"))
    summary = summarize(records, usd_try)

    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(ZoneInfo("Europe/Istanbul")).strftime("%Y%m%d-%H%M")
    prefix = "pilot" if args.pilot else ("partial" if partial else ("holdout" if args.holdout else "run"))
    json_path = out_dir / f"{prefix}-{stamp}.json"
    md_path = out_dir / f"{prefix}-{stamp}.md"
    json_path.write_text(json.dumps({"meta": meta, "pricing": pricing, "summary": summary, "records": records},
                                    ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    md_path.write_text(markdown(meta, summary, records, pricing), encoding="utf-8")

    m = summary["metrics"]
    rate = m["end_to_end"]["rate"]
    print(f"\nUçtan uca başarı: {m['end_to_end']['k']}/{m['end_to_end']['n']}"
          + (f" (%{rate * 100:.1f})" if rate is not None else ""))
    print(f"Maliyet: ${summary['performance']['cost_usd_total']} | süre {meta['wall_seconds']} sn")
    print(f"Yazıldı: {json_path}\n         {md_path}")
    return 0 if meta["cleanup"]["other_businesses_untouched"] else 1


def regrade_file(path: Path) -> int:
    """Same observations, current grader: writes <name>-regraded.json/.md next to the original."""
    data = json.loads(path.read_text(encoding="utf-8"))
    meta, records = data["meta"], data["records"]
    first = data["summary"]["metrics"]["end_to_end"]
    regrade(records)
    meta["regraded_from"] = path.name
    meta["regraded_with_commit"] = git_info()["commit"]
    meta["eval_version"] = EVAL_VERSION
    meta["data_version"] = DATA_VERSION
    meta["harness_changes"] = HARNESS_CHANGES
    summary = summarize(records, meta["usd_try"])
    meta["grader_changes"] = {"changes": GRADER_CHANGES, "first_grading": {"k": first["k"], "n": first["n"]},
                              "regraded": {"k": summary["metrics"]["end_to_end"]["k"],
                                           "n": summary["metrics"]["end_to_end"]["n"]}}
    out = path.with_name(path.stem + "-regraded")
    out.with_suffix(".json").write_text(json.dumps({**data, "meta": meta, "summary": summary}, ensure_ascii=False,
                                                   indent=1, default=str), encoding="utf-8")
    out.with_suffix(".md").write_text(markdown(meta, summary, records, data["pricing"]), encoding="utf-8")
    e2e = summary["metrics"]["end_to_end"]
    print(f"Yeniden puanlandı: {e2e['k']}/{e2e['n']} -> {out.with_suffix('.md')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
