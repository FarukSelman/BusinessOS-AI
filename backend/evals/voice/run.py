"""
Voice command evaluation: the same 20 sentences as text and as the user's own recordings.

1. Each recording is transcribed once with the app's own voice service (same model, same language
   hint, same checks as POST .../chat/transcribe).
2. The transcript goes to the v1.0 assistant pipeline (evals/assistant/runner.py) with the
   expectations of the linked v1.0 sample; the typed text of the same sentence runs next to it.
   Both conditions run `repeats` times, in one run, on the same demo data.
3. Accuracy drop caused by voice = text end-to-end success - voice end-to-end success.

Audio is read from the local folder only, held in memory for the one API call and never written
anywhere (only its sha256 and duration are recorded). The folder is git-ignored.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import json
import time
from datetime import datetime, time as clock, timedelta
from pathlib import Path

from sqlalchemy import text as sql

from evals.assistant import truth
from evals.assistant.placeholders import PLACEHOLDER, appointment_fields
from evals.assistant.runner import DATASET, REPO_DIR, TZ, Runner, load_dataset
from evals.voice import bindings
from evals.voice.metrics import error_counts, mp4_duration_seconds

VOICE_DIR = Path(__file__).resolve().parent
PROMPTS = VOICE_DIR / "prompts.csv"
AUDIO_DIR = VOICE_DIR / "audio"
PRICING = VOICE_DIR / "pricing.json"
AUDIO_EXT = ".m4a"
AUDIO_TYPE = "audio/m4a"  # what a browser declares for .m4a; the app's check maps it to the mp4 family
CATEGORIES = ("göreli_tarih_saat", "sayı_tutar", "özel_isim", "finans", "iptal", "eksik_bilgi")


def load_prompts(path: Path = PROMPTS) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        return [dict(row) for row in csv.DictReader(f)]


def linked_samples(rows: list[dict], dataset_path: Path = DATASET) -> dict[str, dict]:
    by_id = {s["id"]: s for s in load_dataset(dataset_path)}
    missing = [r["linked_id"] for r in rows if r["linked_id"] not in by_id]
    if missing:
        raise ValueError(f"v1.0 ana setinde olmayan örnek: {', '.join(missing)}")
    return {r["id"]: by_id[r["linked_id"]] for r in rows}


def substitute(obj, values: dict[str, str]):
    """Replaces only the placeholders in `values`; the others stay for the v1.0 resolver."""
    if isinstance(obj, str):
        return PLACEHOLDER.sub(lambda m: str(values.get(m.group(1), m.group(0))), obj)
    if isinstance(obj, list):
        return [substitute(x, values) for x in obj]
    if isinstance(obj, dict):
        return {k: substitute(v, values) for k, v in obj.items()}
    return obj


def literal(text: str) -> str:
    """Spoken or typed text must never be read as a placeholder."""
    return text.replace("{", "(").replace("}", ")")


def build_sample(row: dict, linked: dict, values: dict[str, str], prompt: str) -> dict:
    """The linked v1.0 sample with this sentence's fixed values and the given prompt (text or transcript)."""
    sample = substitute(copy.deepcopy(linked), values)
    sample["prompt"] = literal(prompt)
    sample.pop("history", None)
    sample["id"] = row["id"]
    return sample


def cancel_placeholders(fixture: str) -> list[str]:
    return [f"fx.{fixture}.{field}" for field in
            ("name", "date", "time", "rel", "rel_cap", "date_tr", "next_day", "plus_week", "later_time")]


def audio_path(audio_dir: Path, sentence_id: str) -> Path:
    return audio_dir / f"{sentence_id}{AUDIO_EXT}"


def audio_inventory(rows: list[dict], audio_dir: Path) -> dict:
    """Which recordings exist, their size and duration (no API call)."""
    present, missing = [], []
    for row in rows:
        path = audio_path(audio_dir, row["id"])
        if not path.is_file():
            missing.append(row["id"])
            continue
        data = path.read_bytes()
        present.append({"id": row["id"], "bytes": len(data), "duration_s": mp4_duration_seconds(data),
                        "looks_mp4": data[4:8] == b"ftyp"})
    return {"present": present, "missing": missing}


def load_price(path: Path = PRICING) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def transcription_cost(price: dict, model: str, seconds: float | None) -> float | None:
    per_minute = (price.get("per_minute") or {}).get(model)
    if per_minute is None or seconds is None:
        return None
    return round(per_minute * seconds / 60, 6)


class VoiceRunner(Runner):
    """v1.0 Runner (setup, run_sample, cleanup) plus transcription and the fixed voice fixtures."""

    def __init__(self, *, audio_dir: Path = AUDIO_DIR, transcriber=None, price: dict | None = None, **kw):
        super().__init__(**kw)
        self.audio_dir = audio_dir
        self.transcriber = transcriber
        self.price = price or load_price()

    # ------------------------------------------------------------ fixtures
    def ensure_tomorrow_appointment(self, customer_name: str) -> dict:
        """The customer's single active appointment tomorrow; one is added (and later removed) if none."""
        from app.modules.appointments.models import Appointment
        from app.shared.enums.appointment import AppointmentStatus

        tomorrow = self.today + timedelta(days=1)
        db = self.SessionLocal()
        try:
            customer = db.execute(sql("""select id, name, phone, email from customers
                                         where business_id = :b and name = :n and not is_deleted"""),
                                  {"b": self.business_id, "n": customer_name}).first()
            if customer is None:
                raise truth.FixtureError(f"Demo veride '{customer_name}' müşterisi yok.")
            rows = db.execute(sql("""select to_char(start_time, 'HH24:MI') from appointments
                                     where business_id = :b and customer_id = :c and not is_deleted
                                       and status::text in ('PENDING', 'CONFIRMED') and appointment_date = :d"""),
                              {"b": self.business_id, "c": customer.id, "d": tomorrow}).all()
            if len(rows) == 1:
                return {"date": tomorrow, "time": rows[0][0], "added": None}
            if len(rows) > 1:
                raise truth.FixtureError(f"'{customer_name}' yarın birden fazla randevuya sahip; 'yarınki' belirsiz.")
            service = db.execute(sql("select id, duration_minutes from services where business_id = :b "
                                     "and name = :n and not is_deleted"),
                                 {"b": self.business_id, "n": truth.FIXTURE_SERVICE}).first()
            slots = [s for s in truth.free_slots(db, self.business_id, {"date": tomorrow}) if "11:00" <= s <= "16:00"]
            if service is None or not slots:
                raise truth.FixtureError("Yarın 11:00–16:00 arasında fikstür randevusu için boş saat yok.")
            hour, minute = (int(x) for x in slots[0].split(":"))
            end = hour * 60 + minute + int(service.duration_minutes or 60)
            appt = Appointment(business_id=self.business_id, customer_id=customer.id, service_id=service.id,
                               customer_name=customer.name, customer_phone=customer.phone,
                               customer_email=customer.email, appointment_date=tomorrow,
                               start_time=clock(hour, minute), end_time=clock(end // 60, end % 60),
                               status=AppointmentStatus.CONFIRMED)
            db.add(appt)
            db.commit()
            return {"date": tomorrow, "time": slots[0], "added": str(appt.id)}
        finally:
            db.close()

    def prepare(self, rows: list[dict], linked: dict[str, dict]) -> tuple[dict[str, dict], dict[str, str]]:
        """Demo setup (v1.0), the fixed cancel fixtures; returns values per sentence and skip reasons."""
        values = {r["id"]: dict(bindings.CUSTOMER.get(r["id"], {})) for r in rows}
        probe = []
        for row in rows:
            v = dict(values[row["id"]])
            if row["id"] in bindings.CANCEL:
                v.update({k: "x" for k in cancel_placeholders(bindings.CANCEL[row["id"]]["fixture"])})
            probe.append(substitute(linked[row["id"]], v))
        self.setup(probe)  # v1.0: reset, day fixtures, run_started, other businesses' draft count

        skipped: dict[str, str] = {}
        for row in rows:
            spec = bindings.CANCEL.get(row["id"])
            if not spec:
                continue
            try:
                appt = self.ensure_tomorrow_appointment(spec["customer"])
            except truth.FixtureError as exc:
                skipped[row["id"]] = f"fikstür hazırlanamadı: {exc}"
                continue
            if appt["added"]:
                self.fixture_appointments.append({"id": appt["added"], "for": row["id"],
                                                  "date": appt["date"].isoformat(), "time": appt["time"]})
                self.log(f"Fikstür randevusu eklendi ({row['id']}, {spec['customer']}): {appt['date']} {appt['time']}")
            fields = appointment_fields(spec["customer"], appt["date"], appt["time"], self.today)
            values[row["id"]].update({f"fx.{spec['fixture']}.{k}": v for k, v in fields.items()})
        return values, skipped

    # ------------------------------------------------------------ transcription
    def transcribe_one(self, row: dict) -> dict:
        from fastapi import HTTPException

        from app.core.config import settings
        from app.modules.voice.service import OpenAITranscriber, transcribe

        path = audio_path(self.audio_dir, row["id"])
        data = path.read_bytes()
        out = {"id": row["id"], "file": path.name, "bytes": len(data),
               "sha256": hashlib.sha256(data).hexdigest(), "duration_s": mp4_duration_seconds(data),
               "model": settings.OPENAI_TRANSCRIBE_MODEL, "language": settings.TRANSCRIBE_LANGUAGE}
        started = time.perf_counter()
        try:
            out["transcript"] = transcribe(self.transcriber or OpenAITranscriber(), data, AUDIO_TYPE)
            out["error"] = None
        except HTTPException as exc:  # the app's own Turkish message and status (no audio, no request)
            out["transcript"] = None
            out["error"] = f"{exc.status_code}: {exc.detail}"
        finally:
            del data
        out["latency_s"] = round(time.perf_counter() - started, 3)
        out["cost_usd"] = transcription_cost(self.price, out["model"], out["duration_s"])
        if out["transcript"] is not None:
            out.update(error_counts(row["text"], out["transcript"]))
        return out

    # ------------------------------------------------------------ whole run
    def run_voice(self, rows: list[dict], repeats: int, dataset_path: Path = DATASET) -> dict:
        linked = linked_samples(rows, dataset_path)
        inventory = audio_inventory(rows, self.audio_dir)
        missing = set(inventory["missing"])
        for sid in sorted(missing):
            self.log(f"{sid}: ses dosyası yok ({audio_path(self.audio_dir, sid).name}); cümle atlandı.")
        active = [r for r in rows if r["id"] not in missing]

        started = time.perf_counter()
        self.run_started = None
        records: list[dict] = []
        asr: list[dict] = []
        skipped = {sid: "ses dosyası yok" for sid in missing}
        cleanup = None
        try:
            values, fixture_skips = self.prepare(active, linked)
            skipped.update(fixture_skips)
            active = [r for r in active if r["id"] not in fixture_skips]

            for row in active:
                result = self.transcribe_one(row)
                asr.append(result)
                shown = result["transcript"] if result["error"] is None else f"HATA {result['error']}"
                self.log(f"{row['id']} transkript: {shown}")

            by_id = {a["id"]: a for a in asr}
            total = len(active) * repeats * 2
            for rep in range(1, repeats + 1):
                for row in active:
                    for condition in ("text", "voice"):
                        record = self._one(row, linked[row["id"]], values[row["id"]], condition,
                                           by_id[row["id"]], rep)
                        records.append(record)
                        status = ("TRANSKRİPT YOK" if record.get("no_transcript")
                                  else "ATLANDI" if record.get("skipped")
                                  else "GEÇTİ" if record["grade"]["passed"]
                                  else f"KALDI {record['grade']['primary_error']}")
                        self.log(f"[{len(records)}/{total}] {row['id']} {condition} (tekrar {rep}): {status}")
        finally:
            if self.run_started is None:
                if self.fixture_appointments:
                    self._delete_fixture_appointments()
            else:
                cleanup = self.cleanup()
                self.log(f"Temizlik: {cleanup['deleted_demo_drafts']} demo taslağı, "
                         f"{cleanup['fixture_appointments_deleted']} fikstür randevusu silindi; diğer işletmeler "
                         f"{'değişmedi' if cleanup['other_businesses_untouched'] else 'DEĞİŞTİ!'}")
        if datetime.now(TZ).date() != self.today:
            self.log("UYARI: koşu sırasında gün değişti; göreli tarihli sonuçlar geçersiz olabilir.")
        return {"records": records, "asr": asr, "skipped": skipped, "inventory": inventory,
                "linked": {r["id"]: r["linked_id"] for r in rows}, "cleanup": cleanup,
                "wall_seconds": round(time.perf_counter() - started, 1),
                "prompts_sha256": hashlib.sha256(PROMPTS.read_bytes()).hexdigest(),
                "dataset": str(dataset_path.relative_to(REPO_DIR)).replace("\\", "/"),
                "dataset_sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest()}

    def _one(self, row, linked, values, condition, asr, rep) -> dict:
        meta = {"voice_id": row["id"], "linked_id": row["linked_id"], "voice_category": row["category"],
                "condition": condition}
        if condition == "voice" and asr["transcript"] is None:
            # The user would have nothing to send: counted as an end-to-end failure.
            return {**meta, "id": row["id"], "repeat": rep, "no_transcript": True, "prompt": None,
                    "grade": {"passed": False, "primary_error": "NO_TRANSCRIPT"}, "cost_usd": 0.0}
        prompt = row["text"] if condition == "text" else asr["transcript"]
        record = self.run_sample(build_sample(row, linked, values, prompt), rep)
        return {**meta, **record}
