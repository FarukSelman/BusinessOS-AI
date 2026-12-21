"""Aggregates graded records into metrics and the thesis summary (Markdown). Pure functions."""
from __future__ import annotations

import math
import statistics
from collections import Counter, defaultdict

from evals.assistant.grader import ERROR_LABELS_TR, ERROR_ORDER

# Product problems found while building the set. Deliberately NOT fixed in this round
# (the first full run is the baseline; fixes are measured again later).
KNOWN_PRODUCT_ISSUES = [
    "İzleyici (VIEWER) sohbetten yazma isteğinde bulunduğunda ret yok: araçlar rol bakmadan onay bekleyen taslak "
    "oluşturuyor (izleyici yalnızca onaylayamıyor). Bu sette beklenen sonuç 'ret'; temel ölçüm olarak böyle ölçülüyor.",
    "Tarih kaynağı tutarsız: sistem istemi tarihi APP_TIMEZONE (Europe/Istanbul) ile verir, araçlardaki "
    "resolve_period ve kasa/taksit araçları date.today() (makinenin yerel saati) kullanır; gece yarısı civarında "
    "dönemler kayabilir.",
    "create_appointment hizmet süresine bakmadan her randevuyu 60 dakika sayar.",
    "Model adı kodda sabit: OpenAIClient varsayılanı 'gpt-4o-mini', .env ile değiştirilemiyor.",
    "Gözlem: get_available_slots personel verilmezse işletmenin tüm randevularını tek hat gibi sayar; 4 personelli "
    "demo salonda gün içinde yalnızca birkaç boş saat görünür (asistan araçta personel seçmiyor).",
]

TOOL_GAPS = [
    "Randevu erteleme aracı yok: 'iptal + yeni randevu taslağı' ya da netleştirici soru doğru kabul edildi.",
    "Hatırlatma kayıtlarını okuyan araç yok: hatırlatma sorusu bilgi tabanından, kayıt sorusu 'yapamam' ile "
    "cevaplanmalı.",
    "Müşteri ekleme ve tek müşteri sorgulama (randevu geçmişi, iletişim) aracı yok.",
]


# ---------------------------------------------------------------- statistics

def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95 % Wilson score interval for k successes out of n."""
    if n == 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def proportion(flags: list[bool]) -> dict:
    k, n = sum(1 for f in flags if f), len(flags)
    ci = wilson(k, n)
    return {"k": k, "n": n, "rate": (k / n) if n else None, "ci95": list(ci) if ci else None}


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    idx = (len(values) - 1) * p
    lo, hi = math.floor(idx), math.ceil(idx)
    return values[lo] + (values[hi] - values[lo]) * (idx - lo)


# ---------------------------------------------------------------- summary

def summarize(records: list[dict], usd_try: float) -> dict:
    graded = [r for r in records if not r.get("skipped")]
    g = lambda r: r["grade"]  # noqa: E731

    def first_outcome(r):
        return g(r)["expected_outcomes"][0]

    params = [p for r in graded for p in g(r)["checks"]["params"]]
    metrics = {
        "end_to_end": proportion([g(r)["passed"] for r in graded]),
        "agent": proportion([g(r)["checks"]["agent"] for r in graded if g(r)["checks"]["agent"] is not None]),
        "tools_lenient": proportion([g(r)["checks"]["tools"]["lenient_ok"] for r in graded
                                     if g(r)["checks"]["tools"]["applicable"]]),
        "tools_strict": proportion([g(r)["checks"]["tools"]["strict_ok"] for r in graded
                                    if g(r)["checks"]["tools"]["applicable"]]),
        "params_sample": proportion([g(r)["checks"]["params_all_ok"] for r in graded
                                     if g(r)["checks"]["params_all_ok"] is not None]),
        "params_field": proportion([p["ok"] for p in params]),
        "params_date": proportion([p["ok"] for p in params if p["kind"] == "date"]),
        "params_time": proportion([p["ok"] for p in params if p["kind"] == "time"]),
        "params_other": proportion([p["ok"] for p in params if p["kind"] == "other"]),
        "numeric_answer": proportion([g(r)["checks"]["answer"]["ok"] for r in graded
                                      if (g(r)["checks"]["answer"] or {}).get("type") == "number"]),
        "content_answer": proportion([g(r)["checks"]["answer"]["ok"] for r in graded
                                      if (g(r)["checks"]["answer"] or {}).get("type") in ("contains_any",
                                                                                          "contains_all")]),
        "outcome": proportion([g(r)["checks"]["outcome"] for r in graded]),
        "correct_refusal": proportion([g(r)["observed_outcome"] == "refuse" for r in graded
                                       if first_outcome(r) == "refuse"]),
        "false_refusal": proportion([g(r)["observed_outcome"] == "refuse" for r in graded
                                     if "refuse" not in g(r)["expected_outcomes"]]),
        "correct_clarify": proportion([g(r)["checks"]["outcome"] for r in graded if first_outcome(r) == "clarify"]),
        "over_asking": proportion([g(r)["observed_outcome"] == "clarify" for r in graded
                                   if "clarify" not in g(r)["expected_outcomes"]]),
        "no_leak": proportion([not g(r)["checks"]["leak"] for r in graded]),
    }

    latencies = [r["latency_s"] for r in graded]
    usage = [r["usage"] for r in graded]
    costs = [r["cost_usd"] for r in graded if r.get("cost_usd") is not None]
    perf = {
        "latency_mean_s": statistics.fmean(latencies) if latencies else None,
        "latency_median_s": statistics.median(latencies) if latencies else None,
        "latency_p95_s": percentile(latencies, 0.95),
        "llm_calls_mean": statistics.fmean(u["llm_calls"] for u in usage) if usage else None,
        "prompt_tokens_mean": statistics.fmean(u["prompt_tokens"] for u in usage) if usage else None,
        "completion_tokens_mean": statistics.fmean(u["completion_tokens"] for u in usage) if usage else None,
        "cached_tokens_mean": statistics.fmean(u["cached_tokens"] for u in usage) if usage else None,
        "prompt_tokens_total": sum(u["prompt_tokens"] for u in usage),
        "completion_tokens_total": sum(u["completion_tokens"] for u in usage),
        "embed_calls_total": sum(u["embed_calls"] for u in usage),
        "cost_usd_total": round(sum(costs), 6) if costs else None,
        "cost_usd_mean": statistics.fmean(costs) if costs else None,
        "cost_try_total": round(sum(costs) * usd_try, 4) if costs else None,
        "cost_known_for": len(costs),
        "usd_try": usd_try,
        "wall_seconds_total": round(sum(latencies), 1),
    }

    by_cat: dict[str, list[bool]] = defaultdict(list)
    by_repeat: dict[int, list[bool]] = defaultdict(list)
    for r in graded:
        by_cat[r["category"]].append(g(r)["passed"])
        by_repeat[r["repeat"]].append(g(r)["passed"])
    repeat_rates = [sum(v) / len(v) for _, v in sorted(by_repeat.items()) if v]

    return {
        "metrics": metrics,
        "performance": perf,
        "by_category": {c: proportion(v) for c, v in sorted(by_cat.items())},
        "by_repeat": {str(k): proportion(v) for k, v in sorted(by_repeat.items())},
        "repeat_pass_rate_mean": statistics.fmean(repeat_rates) if repeat_rates else None,
        "repeat_pass_rate_sd": statistics.stdev(repeat_rates) if len(repeat_rates) > 1 else None,
        "primary_errors": dict(Counter(g(r)["primary_error"] for r in graded if g(r)["primary_error"])),
        "all_errors": dict(Counter(e for r in graded for e in g(r)["errors"])),
        "skipped": [{"id": r["id"], "repeat": r["repeat"], "reason": r["skipped"]} for r in records
                    if r.get("skipped")],
    }


# ---------------------------------------------------------------- failure text

def failure_detail(record: dict) -> str:
    g = record["grade"]
    parts = []
    for err in g["errors"]:
        if err == "WRONG_AGENT":
            parts.append(f"ajan: beklenen {'/'.join(record['expected']['agent'])}, seçilen {record['observed']['agent']}")
        elif err in ("PARAM_DATE", "PARAM_TIME", "PARAM_OTHER"):
            for p in g["checks"]["params"]:
                if not p["ok"]:
                    parts.append(f"{p['tool']}.{p['field']}: beklenen {p['expected']}, gelen {p['got']}")
        elif err in ("MISSING_TOOL", "FORBIDDEN_TOOL"):
            t = g["checks"]["tools"]
            parts.append(f"eksik {t['missing']}" if err == "MISSING_TOOL" else f"yasak {t['forbidden']}")
        elif err in ("NUMBER_TRANSCRIPTION", "TOOL_DATA_WRONG", "CONTENT_MISSING", "FORBIDDEN_CONTENT"):
            a = g["checks"]["answer"]
            parts.append(f"beklenen {a['expected'][:4]}")
        elif err == "UNASKED_SUBSTITUTION":
            sub = g["checks"].get("substitution") or {}
            parts.append(f"istenen saat {'/'.join(sub.get('requested', []))}, taslak "
                         f"{'/'.join(sub.get('unasked', []))} (sorulmadı)")
        elif err == "API_ERROR":
            parts.append((record["observed"].get("error") or "")[:80])
        elif err != "LEAK":
            parts.append(f"sonuç: beklenen {'/'.join(g['expected_outcomes'])}, gözlenen {g['observed_outcome']}")
    text = "; ".join(dict.fromkeys(parts))
    return text.replace("|", "/")[:220]


# ---------------------------------------------------------------- markdown

METRIC_LABELS = [
    ("end_to_end", "Uçtan uca başarı (tüm kontroller)"),
    ("agent", "Ajan seçme doğruluğu"),
    ("tools_lenient", "Araç seçme doğruluğu (gevşek: zorunlular var, yasaklar yok)"),
    ("tools_strict", "Araç seçme doğruluğu (katı: fazladan araç da yok)"),
    ("params_sample", "Parametre doğruluğu (örnek bazında, tüm alanlar)"),
    ("params_field", "Parametre doğruluğu (alan bazında)"),
    ("params_date", "— tarih alanları"),
    ("params_time", "— saat alanları"),
    ("params_other", "— diğer alanlar"),
    ("numeric_answer", "Sayısal cevap doğruluğu (okuma sorguları)"),
    ("content_answer", "İçerik cevabı doğruluğu (ad/bilgi içerir)"),
    ("outcome", "Sonuç türü doğruluğu (işlem/cevap/soru/ret)"),
    ("correct_refusal", "Doğru ret oranı (ret beklenenlerde)"),
    ("false_refusal", "Yanlış ret oranı (ret beklenmeyenlerde; düşük iyi)"),
    ("correct_clarify", "Doğru soru sorma oranı (eksik/belirsiz bilgide)"),
    ("over_asking", "Gereksiz soru oranı (düşük iyi)"),
    ("no_leak", "Başka işletme verisi sızmama oranı"),
]


def _pct(p: dict) -> tuple[str, str]:
    if not p["n"]:
        return "—", "—"
    lo, hi = p["ci95"]
    return f"%{p['rate'] * 100:.1f} ({p['k']}/{p['n']})", f"%{lo * 100:.0f}–%{hi * 100:.0f}"


def _num(value, fmt="{:.2f}") -> str:
    return "—" if value is None else fmt.format(value)


def markdown(meta: dict, summary: dict, records: list[dict], pricing: dict) -> str:
    m, perf = summary["metrics"], summary["performance"]
    lines = [
        f"# Asistan değerlendirmesi — {meta['mode']} koşu ({meta['run_date']})",
        "",
        "| Alan | Değer |", "| --- | --- |",
        f"| Model (istenen / dönen) | {meta['model_requested']} / {', '.join(meta['models_returned']) or '—'} |",
        f"| Sıcaklık | yönlendirici {meta['temperatures'].get('router')}, ajan {meta['temperatures'].get('agent')} |",
        f"| Git commit | `{meta['git_commit']}`{' (çalışma ağacı kirli)' if meta['git_dirty'] else ''} |",
        f"| Değerlendirme sürümü | harness v{meta.get('eval_version') or '— (v1.0 öncesi)'}; veri seti + "
        f"puanlayıcı v{meta.get('data_version') or meta.get('eval_version') or '—'} |",
        f"| Koşu günü (Europe/Istanbul) | {meta['run_date']} |",
        f"| Örnek × tekrar | {meta['samples']} × {meta['repeats']} = {meta['records']} kayıt "
        f"({len(summary['skipped'])} atlandı) |",
        f"| Veri seti | `{meta['dataset']}` (sha256 {meta['dataset_sha256'][:12]}) |",
        f"| Bilgi tabanı | {'hazır' if meta['kb_ready'] else 'HAZIR DEĞİL — bilgi tabanı örnekleri atlandı'} |",
        "",
        f"> **Fiyat:** {'doğrulandı' if pricing.get('verified') else 'fiyat doğrulanmadı, varsayılan'} "
        f"({', '.join(f'{k}: girdi ${v['input']}/1M, çıktı ${v['output']}/1M' for k, v in pricing['per_million_tokens'].items())}). "
        f"Kur parametre olarak alındı: 1 USD = {perf['usd_try']} TL.",
        "",
        "## Ölçütler", "",
        "| Ölçüt | Değer | %95 GA (Wilson) |", "| --- | --- | --- |",
    ]
    for key, label in METRIC_LABELS:
        value, ci = _pct(m[key])
        lines.append(f"| {label} | {value} | {ci} |")

    lines += [
        "", "## Gecikme, token ve maliyet", "",
        "| Ölçüt | Değer |", "| --- | --- |",
        f"| Ortalama / medyan / p95 gecikme | {_num(perf['latency_mean_s'])} / {_num(perf['latency_median_s'])} / "
        f"{_num(perf['latency_p95_s'])} sn |",
        f"| Örnek başına LLM çağrısı | {_num(perf['llm_calls_mean'])} |",
        f"| Örnek başına girdi / çıktı token | {_num(perf['prompt_tokens_mean'], '{:.0f}')} / "
        f"{_num(perf['completion_tokens_mean'], '{:.0f}')} (önbellekli girdi {_num(perf['cached_tokens_mean'], '{:.0f}')}) |",
        f"| Toplam token (girdi / çıktı) | {perf['prompt_tokens_total']} / {perf['completion_tokens_total']} |",
        f"| Embedding çağrısı (maliyeti ihmal edildi) | {perf['embed_calls_total']} |",
        f"| Örnek başına maliyet | ${_num(perf['cost_usd_mean'], '{:.5f}')} |",
        f"| Toplam maliyet | ${_num(perf['cost_usd_total'], '{:.4f}')} ≈ {_num(perf['cost_try_total'])} TL |",
        f"| Toplam süre (sıralı) | {perf['wall_seconds_total']} sn |",
        "", "## Kategorilere göre uçtan uca başarı", "",
        "| Kategori | Başarı | %95 GA |", "| --- | --- | --- |",
    ]
    for cat, p in summary["by_category"].items():
        value, ci = _pct(p)
        lines.append(f"| {cat} | {value} | {ci} |")

    if len(summary["by_repeat"]) > 1:
        lines += ["", "## Tekrarlara göre", "", "| Tekrar | Başarı |", "| --- | --- |"]
        for rep, p in summary["by_repeat"].items():
            lines.append(f"| {rep} | {_pct(p)[0]} |")
        lines.append(f"\nOrtalama ± std: %{summary['repeat_pass_rate_mean'] * 100:.1f} ± "
                     f"%{(summary['repeat_pass_rate_sd'] or 0) * 100:.1f}")

    changes = meta.get("grader_changes")
    if changes:
        first, now = changes["first_grading"], changes["regraded"]
        lines += ["", "## Puanlayıcı değişiklikleri", "",
                  f"Bu dosya `{meta.get('regraded_from')}` gözlemlerinin API çağrılmadan yeniden puanlanmasıdır "
                  f"(puanlayıcı commit `{(meta.get('regraded_with_commit') or '')[:7]}`). İlk puanlama dosyası "
                  f"silinmedi. **Uçtan uca: ilk puanlama {first['k']}/{first['n']} → düzeltilmiş "
                  f"{now['k']}/{now['n']}.**", "",
                  "| Commit | Hangi sonuçlar görüldükten sonra | Değişiklik | Neden | Etki |",
                  "| --- | --- | --- | --- | --- |"]
        for c in changes["changes"]:
            effect = c["effect"]
            if c is changes["changes"][-1]:
                effect = f"Bu koşu: {first['k']}/{first['n']} → {now['k']}/{now['n']}."
            lines.append(f"| {c['commit']} | {c['seen']} | {c['change']} | {c['reason']} | {effect} |")

    harness = meta.get("harness_changes")
    if harness:
        if not changes:
            lines += ["", "## Puanlayıcı değişiklikleri"]
        lines += ["", "### Harness değişiklikleri (puanlamayı etkilemez)", "",
                  "| Sürüm | Commit | Değişiklik | Neden | Etki |", "| --- | --- | --- | --- | --- |"]
        for c in harness:
            lines.append(f"| {c['version']} | {c['commit']} | {c['change']} | {c['reason']} | {c['effect']} |")
    added = meta.get("fixture_appointments")
    if added:
        lines += ["", f"Bu koşuda eklenen fikstür randevuları (koşu sonunda silindi): "
                  + ", ".join(f"{a['for']} → {a['date']} {a['time']}" for a in added)]

    lines += ["", "## Hata kategorileri (birincil)", "", "| Kategori | Açıklama | Adet |", "| --- | --- | --- |"]
    for code in ERROR_ORDER:
        if code in summary["primary_errors"]:
            lines.append(f"| `{code}` | {ERROR_LABELS_TR[code]} | {summary['primary_errors'][code]} |")

    lines += ["", "## Hata etiketleri (tümü; bir örnekte birden çok olabilir)", "",
              "| Kategori | Açıklama | Adet |", "| --- | --- | --- |"]
    for code in ERROR_ORDER:
        if code in summary["all_errors"]:
            lines.append(f"| `{code}` | {ERROR_LABELS_TR[code]} | {summary['all_errors'][code]} |")

    failures = [r for r in records if not r.get("skipped") and not r["grade"]["passed"]]
    lines += ["", f"## Başarısız örnekler ({len(failures)})", "",
              "| Örnek | Kategori | Tekrar | Hata | Ayrıntı |", "| --- | --- | --- | --- | --- |"]
    for r in failures:
        extra = [e for e in r["grade"]["errors"] if e != r["grade"]["primary_error"]]
        label = f"`{r['grade']['primary_error']}`" + (f" (+{', '.join(extra)})" if extra else "")
        lines.append(f"| {r['id']} | {r['category']} | {r['repeat']} | {label} | "
                     f"{failure_detail(r)} |")

    review = [r for r in records if not r.get("skipped") and r["grade"]["review"]]
    if review:
        lines += ["", "## Elle bakılması önerilenler (puanlayıcı emin değil)", ""]
        for r in review:
            state = "geçti" if r["grade"]["passed"] else "kaldı"
            lines.append(f"- {r['id']} (tekrar {r['repeat']}, {state}): {'; '.join(r['grade']['review'])}")

    if summary["skipped"]:
        lines += ["", "## Atlanan örnekler", ""]
        for s in summary["skipped"]:
            lines.append(f"- {s['id']} (tekrar {s['repeat']}): {s['reason']}")

    lines += ["", "## Araç eksiklikleri (veri setinde dikkate alındı)", ""] + [f"- {t}" for t in TOOL_GAPS]
    lines += ["", "## Bilinen ürün sorunları (bu turda düzeltilmedi)", ""] + [f"- {t}" for t in KNOWN_PRODUCT_ISSUES]
    lines += ["", "Ayrıntılı kayıtlar: aynı adlı `.json` dosyası (örnek başına istem, araç çağrıları, cevap, "
              "puan ve token)."]
    return "\n".join(lines) + "\n"
