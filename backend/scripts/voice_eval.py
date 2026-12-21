"""
Sesli komut Türkçe doğruluk ölçümü (tez). Gerçek OpenAI API'sini çağırır: normal test takımında çalışmaz.

backend/ klasöründe, sanal ortamla:

    python scripts/voice_eval.py --check        # API ve veritabanı yok: hangi kayıtlar var, süre, tahmini maliyet
    python scripts/voice_eval.py --repeat 3     # ölçüm -> docs/eval/voice/run-*.json + .md

Kayıtlar: backend/evals/voice/audio/V01.m4a … V20.m4a (git'e girmez). Eksik kayıt atlanır ve raporda yazılır.
Her kayıt bir kez, uygulamanın ses servisiyle (aynı model ve dil) metne çevrilir; transkript ve aynı cümlenin
yazılı hâli v1.0 asistan hattında, bağlı örneğin beklentileriyle, --repeat kez çalışır. Kurulum ve temizlik
v1.0 ile aynıdır (demo sıfırlanır, taslaklar ve fikstür randevuları silinir, diğer işletmeler doğrulanır).
"""
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
os.chdir(BACKEND_DIR)  # .env and storage/ are relative to backend/

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # pragma: no cover
    pass

from evals.assistant.pricing import load_pricing  # noqa: E402
from evals.assistant.runner import MODEL_REQUESTED, git_info  # noqa: E402
from evals.assistant.version import EVAL_VERSION  # noqa: E402
from evals.voice.report import markdown, summarize  # noqa: E402
from evals.voice.run import AUDIO_DIR, VoiceRunner, audio_inventory, load_price, load_prompts  # noqa: E402

EVAL_DIR = BACKEND_DIR.parent / "docs" / "eval"
OUT_DIR = EVAL_DIR / "voice"
# Rough per-sample assistant cost from the v1.0 runs (iteration 2, main set): $0.00063.
ASSISTANT_COST_PER_SAMPLE = 0.00063


def check(rows, audio_dir: Path, repeats: int) -> int:
    from app.core.config import settings

    inv = audio_inventory(rows, audio_dir)
    price = load_price()
    model = settings.OPENAI_TRANSCRIBE_MODEL
    print(f"Kayıt klasörü: {audio_dir}")
    for p in inv["present"]:
        dur = "?" if p["duration_s"] is None else f"{p['duration_s']:.1f} sn"
        fmt = "" if p["looks_mp4"] else "  <- m4a/mp4 değil, uygulama reddeder"
        print(f"  {p['id']}: {p['bytes']} bayt, {dur}{fmt}")
    if inv["missing"]:
        print("Eksik (atlanacak): " + ", ".join(inv["missing"]))
    seconds = sum(p["duration_s"] or 0 for p in inv["present"])
    per_min = price["per_minute"].get(model)
    asr = per_min * seconds / 60 if per_min is not None else None
    assistant = len(inv["present"]) * repeats * 2 * ASSISTANT_COST_PER_SAMPLE
    print(f"Tahmini maliyet: transkripsiyon {'?' if asr is None else f'${asr:.4f}'} ({model}, {seconds:.0f} sn), "
          f"asistan ~${assistant:.3f} ({len(inv['present'])} cümle × {repeats} tekrar × 2 koşul)")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Sesli komut Türkçe doğruluk ölçümü")
    p.add_argument("--repeat", type=int, default=3, help="asistan tekrar sayısı (metin ve ses için ayrı ayrı)")
    p.add_argument("--ids", help="virgülle cümle kimlikleri (V01,V05); çıktı partial-*")
    p.add_argument("--audio-dir", default=str(AUDIO_DIR))
    p.add_argument("--check", action="store_true", help="API ve veritabanı olmadan kayıtları ve maliyeti göster")
    p.add_argument("--no-reset", action="store_true", help="demo işletmeyi sıfırlamadan çalıştır")
    p.add_argument("--no-docs", action="store_true", help="sıfırlarken bilgi tabanı belgelerini ekleme")
    p.add_argument("--out-dir", help="çıktı klasörü (varsayılan docs/eval/voice)")
    p.add_argument("--allow-dirty", action="store_true", help="commit'lenmemiş değişiklik varken de koş")
    args = p.parse_args(argv)

    rows = load_prompts()
    if args.ids:
        wanted = set(args.ids.split(","))
        rows = [r for r in rows if r["id"] in wanted]
    if not rows:
        print("Seçime uyan cümle yok.")
        return 2
    audio_dir = Path(args.audio_dir).resolve()
    if args.check:
        return check(rows, audio_dir, args.repeat)

    out_dir = Path(args.out_dir) if args.out_dir else OUT_DIR
    excludes = (EVAL_DIR, out_dir)
    info = git_info(excludes)
    if info["dirty"] and not args.allow_dirty:
        print("Çalışma ağacında commit'lenmemiş değişiklik var (çıktı klasörü sayılmadı); koşu başlamadı. "
              "Önce commit'leyin ya da --allow-dirty verin:")
        for line in info["dirty_files"]:
            print("  " + line)
        return 3

    from app.core.config import settings
    from app.modules.voice.service import voice_enabled

    if not voice_enabled():
        print("OPENAI_API_KEY yok: transkripsiyon yapılamaz.")
        return 2

    pricing = load_pricing()
    runner = VoiceRunner(audio_dir=audio_dir, pricing=pricing, usd_try=pricing.get("default_usd_try") or 0,
                         reset=not args.no_reset, with_docs=not args.no_docs)
    runner.output_excludes = excludes
    result = runner.run_voice(rows, args.repeat)
    summary = summarize(result, rows)

    info = git_info(excludes)
    meta = {
        "eval_version": EVAL_VERSION, "run_date": runner.today.isoformat(),
        "started_at": datetime.now(ZoneInfo("Europe/Istanbul")).isoformat(timespec="seconds"),
        "transcribe_model": settings.OPENAI_TRANSCRIBE_MODEL, "transcribe_language": settings.TRANSCRIBE_LANGUAGE,
        "model_requested": MODEL_REQUESTED,
        "models_returned": sorted({c["model"] for r in result["records"] for c in r.get("llm_calls", [])
                                   if c.get("model")}),
        "repeats": args.repeat, "sentences": len(rows),
        "measured": len(rows) - len(result["skipped"]),
        "git_commit": info["commit"], "git_branch": info["branch"], "git_dirty": info["dirty"],
        "allow_dirty": bool(args.allow_dirty), "reset_before": not args.no_reset,
        "kb_ready": runner.kb_ready, "cleanup": result["cleanup"], "wall_seconds": result["wall_seconds"],
        "prompts_sha256": result["prompts_sha256"], "dataset": result["dataset"],
        "dataset_sha256": result["dataset_sha256"], "linked": result["linked"],
        "fixture_appointments": [{k: a[k] for k in ("for", "date", "time")} for a in runner.fixture_appointments],
        "transcription_price": load_price(),
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(ZoneInfo("Europe/Istanbul")).strftime("%Y%m%d-%H%M")
    prefix = "partial" if args.ids else "run"
    json_path, md_path = out_dir / f"{prefix}-{stamp}.json", out_dir / f"{prefix}-{stamp}.md"
    json_path.write_text(json.dumps({"meta": meta, "summary": summary, "asr": result["asr"],
                                     "records": result["records"]}, ensure_ascii=False, indent=1, default=str),
                         encoding="utf-8")
    md_path.write_text(markdown(meta, summary), encoding="utf-8")

    e, a = summary["end_to_end"], summary["asr"]
    pct = lambda x: "—" if x is None else f"%{x * 100:.1f}"  # noqa: E731
    drop = "—" if e["voice_drop"] is None else f"{e['voice_drop'] * 100:.1f} puan"
    print(f"\nWER {pct(a['wer'])}, CER {pct(a['cer'])} | uçtan uca metin {pct(e['text']['rate'])}, "
          f"ses {pct(e['voice']['rate'])}, ses kaynaklı düşüş {drop}")
    print(f"Yazıldı: {json_path}\n         {md_path}")
    cleanup = result["cleanup"] or {}
    return 0 if cleanup.get("other_businesses_untouched") else 1


if __name__ == "__main__":
    raise SystemExit(main())
