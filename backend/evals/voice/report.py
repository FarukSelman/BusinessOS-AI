"""Voice evaluation summary: ASR error rates and text vs voice end-to-end success. Pure functions."""
from __future__ import annotations

from collections import defaultdict

from evals.assistant.report import proportion
from evals.voice.metrics import corpus_rates


def _passed(record: dict) -> bool:
    return bool(record.get("grade", {}).get("passed")) and not record.get("skipped")


def summarize(result: dict, rows: list[dict]) -> dict:
    records = [r for r in result["records"] if not r.get("skipped")]
    asr_ok = [a for a in result["asr"] if a.get("transcript") is not None]
    by_cond = {c: [r for r in records if r["condition"] == c] for c in ("text", "voice")}
    text_e2e = proportion([_passed(r) for r in by_cond["text"]])
    voice_e2e = proportion([_passed(r) for r in by_cond["voice"]])
    drop = (text_e2e["rate"] - voice_e2e["rate"]
            if text_e2e["rate"] is not None and voice_e2e["rate"] is not None else None)

    # Paired by sentence and repeat: where does voice change the outcome?
    pairs = defaultdict(dict)
    for r in records:
        pairs[(r["voice_id"], r["repeat"])][r["condition"]] = _passed(r)
    paired = {"both": 0, "text_only": 0, "voice_only": 0, "neither": 0}
    for p in pairs.values():
        if "text" in p and "voice" in p:
            key = ("both" if p["text"] and p["voice"] else "text_only" if p["text"]
                   else "voice_only" if p["voice"] else "neither")
            paired[key] += 1

    category = {r["id"]: r["category"] for r in rows}
    per_sentence = []
    for row in rows:
        sid = row["id"]
        a = next((x for x in result["asr"] if x["id"] == sid), None)
        mine = [r for r in records if r["voice_id"] == sid]
        per_sentence.append({
            "id": sid, "linked_id": row["linked_id"], "category": row["category"], "reference": row["text"],
            "transcript": a.get("transcript") if a else None, "error": a.get("error") if a else None,
            "wer": (a["word_edits"] / a["ref_words"]) if a and a.get("ref_words") else None,
            "cer": (a["char_edits"] / a["ref_chars"]) if a and a.get("ref_chars") else None,
            "duration_s": a.get("duration_s") if a else None,
            "text_passed": sum(_passed(r) for r in mine if r["condition"] == "text"),
            "voice_passed": sum(_passed(r) for r in mine if r["condition"] == "voice"),
            "repeats": len([r for r in mine if r["condition"] == "text"]),
            "skipped": result["skipped"].get(sid),
        })

    by_category = {}
    for cat in sorted({row["category"] for row in rows}):
        recs = [r for r in records if category.get(r["voice_id"]) == cat]
        by_category[cat] = {
            "asr": corpus_rates([a for a in asr_ok if category.get(a["id"]) == cat]),
            "text": proportion([_passed(r) for r in recs if r["condition"] == "text"]),
            "voice": proportion([_passed(r) for r in recs if r["condition"] == "voice"]),
        }

    seconds = sum(a.get("duration_s") or 0 for a in result["asr"])
    asr_cost = [a.get("cost_usd") for a in result["asr"]]
    assistant_cost = [r.get("cost_usd") for r in records]
    return {
        "asr": {**corpus_rates(asr_ok), "transcription_errors": len(result["asr"]) - len(asr_ok),
                "audio_seconds": round(seconds, 1)},
        "end_to_end": {"text": text_e2e, "voice": voice_e2e, "voice_drop": drop, "paired": paired},
        "by_category": by_category,
        "per_sentence": per_sentence,
        "skipped": result["skipped"],
        "cost_usd": {
            "transcription": None if any(c is None for c in asr_cost) else round(sum(asr_cost), 6),
            "assistant": None if any(c is None for c in assistant_cost) else round(sum(assistant_cost), 6),
        },
    }


def _pct(p: dict) -> str:
    if p["rate"] is None:
        return "—"
    ci = p.get("ci95")
    band = f" [%{ci[0] * 100:.0f}–%{ci[1] * 100:.0f}]" if ci else ""
    return f"%{p['rate'] * 100:.1f} ({p['k']}/{p['n']}){band}"


def _rate(x) -> str:
    return "—" if x is None else f"%{x * 100:.1f}"


def _cell(text) -> str:
    return "—" if text is None else str(text).replace("|", "/").replace("\n", " ")


def markdown(meta: dict, summary: dict) -> str:
    a, e = summary["asr"], summary["end_to_end"]
    drop = e["voice_drop"]
    lines = [
        f"# Sesli komut Türkçe doğruluk ölçümü — {meta['run_date']}",
        "",
        f"- Transkripsiyon: `{meta['transcribe_model']}`, dil `{meta['transcribe_language']}` (uygulamanın ses servisi)",
        f"- Asistan: v{meta['eval_version']} değerlendirme hattı, model `{meta['model_requested']}`, "
        f"{meta['repeats']} tekrar (metin ve ses aynı koşuda)",
        f"- Commit `{(meta.get('git_commit') or '')[:7]}` ({meta.get('git_branch')}), "
        f"çalışma ağacı {'kirli' if meta.get('git_dirty') else 'temiz'}",
        f"- Cümle: {meta['sentences']} (ölçülen {meta['measured']}), ses süresi toplam {a['audio_seconds']} sn",
        "",
        "## Özet",
        "",
        "| Ölçüt | Değer |",
        "| --- | --- |",
        f"| Toplam WER | {_rate(a['wer'])} ({a['ref_words']} referans kelime) |",
        f"| Toplam CER | {_rate(a['cer'])} ({a['ref_chars']} referans karakter) |",
        f"| Birebir doğru transkript | {a['exact_sentences']}/{a['sentences']} |",
        f"| Transkripsiyon hatası | {a['transcription_errors']} |",
        f"| Uçtan uca başarı — metin | {_pct(e['text'])} |",
        f"| Uçtan uca başarı — ses | {_pct(e['voice'])} |",
        f"| **Ses kaynaklı düşüş** | **{'—' if drop is None else f'{drop * 100:.1f} puan'}** |",
        "",
        "Ses kaynaklı düşüş = metin başarısı − ses başarısı (aynı cümleler, aynı tekrar sayısı). "
        "WER/CER normalleştirilmiş metinde hesaplanır (Türkçe küçük harf, noktalama yok, "
        "\"3'te\" = \"üçte\", \"1.250 TL\" = \"bin iki yüz elli lira\"); toplam değerler tüm düzeltmelerin "
        "toplam referansa oranıdır.",
        "",
        "Eşleştirilmiş sonuçlar (cümle × tekrar): "
        f"ikisi de geçti {e['paired']['both']}, yalnız metin {e['paired']['text_only']}, "
        f"yalnız ses {e['paired']['voice_only']}, ikisi de kaldı {e['paired']['neither']}.",
        "",
        "## Cümle bazında",
        "",
        "| No | Kategori | Referans | Transkript | WER | CER | Metin | Ses |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s in summary["per_sentence"]:
        if s["skipped"]:
            lines.append(f"| {s['id']} | {s['category']} | {_cell(s['reference'])} | atlandı: {_cell(s['skipped'])} "
                         f"| — | — | — | — |")
            continue
        transcript = s["transcript"] if s["error"] is None else f"HATA: {s['error']}"
        lines.append(f"| {s['id']} | {s['category']} | {_cell(s['reference'])} | {_cell(transcript)} | "
                     f"{_rate(s['wer'])} | {_rate(s['cer'])} | {s['text_passed']}/{s['repeats']} | "
                     f"{s['voice_passed']}/{s['repeats']} |")
    lines += ["", "## Kategori bazında", "", "| Kategori | WER | CER | Metin | Ses |", "| --- | --- | --- | --- | --- |"]
    for cat, c in summary["by_category"].items():
        lines.append(f"| {cat} | {_rate(c['asr']['wer'])} | {_rate(c['asr']['cer'])} | {_pct(c['text'])} | "
                     f"{_pct(c['voice'])} |")
    if summary["skipped"]:
        lines += ["", "## Atlanan cümleler", ""]
        lines += [f"- {sid}: {why}" for sid, why in sorted(summary["skipped"].items())]
    cost = summary["cost_usd"]
    cl = meta.get("cleanup") or {}
    lines += [
        "", "## Maliyet ve temizlik", "",
        f"- Transkripsiyon: ${_cell(cost['transcription'])}, asistan: ${_cell(cost['assistant'])}",
        f"- Temizlik: {cl.get('deleted_demo_drafts', '—')} demo taslağı, "
        f"{cl.get('fixture_appointments_deleted', '—')} fikstür randevusu silindi; diğer işletmeler "
        f"{'değişmedi' if cl.get('other_businesses_untouched') else 'DEĞİŞTİ veya kontrol edilemedi'}",
        "- Ses kayıtları repoya girmez; yalnızca sha256 ve süre kaydedilir. Kayıtlar transkripsiyon için "
        "OpenAI'a gönderildi.",
    ]
    return "\n".join(lines) + "\n"
