"""
Runs the dataset against the real assistant, in process and strictly one call
at a time (no server, no parallel requests).

Safety:
- Works only on the demo business (slug demo-lavanta-guzellik); refuses in production.
- The agents' write tools only store PENDING AgentAction drafts for the demo
  business; nothing is approved. Every draft created during the run is deleted
  at the end, and the number of drafts of other businesses is checked to be
  unchanged.
- The orchestrator is called directly, so no chat history is stored.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import text

from evals.assistant import grader
from evals.assistant.placeholders import date_values, placeholders_in, resolve
from evals.assistant.pricing import calls_cost
from evals.assistant.recorder import CallLog, RecordingClient, spy_embeddings, spy_tools
from evals.assistant import truth
from evals.assistant.version import DATA_VERSION, EVAL_VERSION, HARNESS_CHANGES

TZ = ZoneInfo("Europe/Istanbul")
DATASET = Path(__file__).with_name("dataset.jsonl")
DATASET_HOLDOUT = Path(__file__).with_name("dataset_holdout.jsonl")
MODEL_REQUESTED = "gpt-4o-mini"  # OpenAIClient default; the returned snapshot name is recorded per call
REPO_DIR = Path(__file__).resolve().parents[3]


def load_dataset(path: Path = DATASET) -> list[dict]:
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path.name}:{n}: {exc}") from exc
    return rows


def select(samples: list[dict], *, pilot: bool = False, only: list[str] | None = None,
           ids: list[str] | None = None) -> list[dict]:
    if pilot:
        samples = [s for s in samples if s.get("pilot")]
    if only:
        samples = [s for s in samples if s["category"] in only]
    if ids:
        samples = [s for s in samples if s["id"] in ids]
    return samples


OUTPUT_DIR = REPO_DIR / "docs" / "eval"  # run / regrade outputs: outside the clean-tree check


def _pathspec_excludes(paths) -> list[str]:
    out = []
    for path in paths:
        try:
            rel = Path(path).resolve().relative_to(REPO_DIR.resolve())
        except ValueError:
            continue  # outside the repository: git does not see it anyway
        out.append(f":(exclude){rel.as_posix()}")
    return out


def git_info(exclude=(OUTPUT_DIR,)) -> dict:
    """Commit, branch and whether the tree has uncommitted changes, ignoring the output folder(s)."""
    def git(*args):
        try:
            return subprocess.run(["git", *args], cwd=REPO_DIR, capture_output=True, text=True,
                                   timeout=10).stdout.strip()
        except Exception:  # pragma: no cover
            return ""
    status = git("status", "--porcelain", "--", ".", *_pathspec_excludes(exclude))
    return {"commit": git("rev-parse", "HEAD"), "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
            "dirty": bool(status), "dirty_files": status.splitlines()[:20]}


def apply_precondition(sample: dict, db, business_id) -> tuple[dict, dict | None]:
    """Resolved expectation, after a precondition (e.g. 'the slot is free') swapped it if needed."""
    expected = copy.deepcopy(sample["expected"])
    pre = sample.get("precondition")
    if not pre:
        return expected, None
    if "slot_free" in pre:
        holds = truth.slot_free(db, business_id, pre["slot_free"]["date"], pre["slot_free"]["time"])
    else:
        raise ValueError(f"{sample['id']}: unknown precondition {pre}")
    if not holds:
        expected.update(copy.deepcopy(pre["otherwise"]))
    return expected, {"condition": pre.get("slot_free"), "holds": holds}


def fill_answer_values(expected: dict, db, business_id) -> None:
    spec = expected.get("answer")
    if spec and spec.get("query"):
        spec["values"] = truth.QUERIES[spec["query"]](db, business_id, spec.get("args") or {})


def regrade(records: list[dict]) -> None:
    """Grades stored observations again (after a grader fix) without calling the API."""
    for r in records:
        if r.get("skipped"):
            continue
        obs = r["observed"]
        leaked = ["<gizli>"] * int(obs.get("leaked_name_count") or 0)  # the names themselves were never stored
        r["grade"] = grader.grade(r["expected"], obs, leaked, prompt=r.get("prompt", ""), history=r.get("history"))


class Runner:
    def __init__(self, *, pricing: dict, usd_try: float, reset: bool, with_docs: bool, log=print,
                 today=None):
        """today: simulated run day (dry-run only); the demo is then seeded as of that day."""
        self.today_override = today
        self.output_excludes = (OUTPUT_DIR,)
        self.fixture_appointments: list[dict] = []
        self.pricing = pricing
        self.usd_try = usd_try
        self.reset = reset
        self.with_docs = with_docs
        self.log = log

    def output_excludes_rel(self) -> list[Path]:
        out = []
        for path in self.output_excludes:
            try:
                out.append(Path(path).resolve().relative_to(REPO_DIR.resolve()))
            except ValueError:
                out.append(Path(path))
        return out

    # ------------------------------------------------------------ setup
    def setup(self, samples: list[dict] | None = None):
        import app.main  # noqa: F401  - registers every model
        from app.db.session import SessionLocal, engine
        from scripts.seed_demo import demo_business, ensure_not_production, seed_demo

        ensure_not_production()
        engine.echo = False
        for name in ("app", "httpx", "openai", "sqlalchemy.engine"):
            logging.getLogger(name).setLevel(logging.WARNING)
        self.SessionLocal = SessionLocal

        now = datetime.now(TZ)
        if self.today_override is None and (
                (now.hour == 23 and now.minute >= 30) or (now.hour == 0 and now.minute < 30)):
            raise SystemExit("Gece yarısına 30 dakikadan yakın: göreli tarihler koşu sırasında değişebilir. "
                             "Daha sonra tekrar çalıştırın.")
        self.today = self.today_override or now.date()

        db = SessionLocal()
        try:
            if self.reset:
                self.log("Demo işletme sıfırlanıyor (--reset)…")
                seed_demo(db, password=os.getenv("DEMO_PASSWORD") or None, reset=True, with_docs=self.with_docs,
                          today=self.today)
            biz = demo_business(db)
            if biz is None:
                raise SystemExit("Demo işletme yok: önce `python scripts/seed_demo.py` çalıştırın.")
            self.business_id, self.business_name = biz.id, biz.name
            self.users = {
                str(getattr(role, "value", role)): user_id
                for user_id, role in db.execute(text(
                    "select user_id, role::text from memberships where business_id = :b and not is_deleted"),
                    {"b": biz.id}).all()
            }
            needed = None
            if samples is not None:  # only the appointment fixtures these samples name
                needed = {name.split(".")[1] for name in placeholders_in(samples) if name.startswith("fx.")}
            # v1.0.1: an appointment fixture the day's calendar lacks is added (demo only, removed in cleanup)
            fixtures, self.fixture_appointments = truth.ensure_fixtures(db, biz.id, self.today, needed)
            for a in self.fixture_appointments:
                self.log(f"Fikstür randevusu eklendi ({a['for']}): {a['date']} {a['time']}")
            self.values = {**date_values(self.today), **fixtures}
            self.kb_ready = truth.knowledge_base_ready(db, biz.id)
            self._other_names = truth.other_business_customer_names(db, biz.id)  # never serialized
            self.other_actions_before = self._count_other_actions(db)
            self.run_started = db.execute(text("select now()")).scalar()
        finally:
            db.close()

    def _count_other_actions(self, db) -> int:
        return int(db.execute(text("select count(*) from agent_actions where business_id <> :b"),
                              {"b": self.business_id}).scalar())

    # ------------------------------------------------------------ one sample
    def run_sample(self, sample: dict, repeat: int) -> dict:
        from app.ai.agents.orchestrator import AgentOrchestrator
        from app.ai.agents.schemas import AgentContext
        from app.ai.embedding.factory import get_embedding_service
        from app.ai.memory.schemas import ChatMessage, ConversationHistory
        from app.shared.enums.membership import MembershipRole

        resolved = resolve(sample, self.values)
        base = {"id": sample["id"], "category": sample["category"], "repeat": repeat, "role": sample["role"],
                "tags": sample.get("tags", []), "prompt": resolved["prompt"],
                "history": resolved.get("history", [])}
        if sample.get("kb") and not self.kb_ready:
            return {**base, "skipped": "bilgi tabanı hazır değil (--with-docs ve gerçek embedding gerekir)"}

        db = self.SessionLocal()
        try:
            expected, pre = apply_precondition(resolved, db, self.business_id)
            fill_answer_values(expected, db, self.business_id)

            role = MembershipRole(sample["role"])
            user_id = self.users[role.value]
            log = CallLog()
            embedding = get_embedding_service()
            spy_embeddings(embedding, log)
            orchestrator = AgentOrchestrator(client=RecordingClient(log), db=db, business_id=self.business_id,
                                             user_id=user_id, embedding_service=embedding, role=role)
            spy_tools(orchestrator, log, self.business_id)
            context = AgentContext(business_id=self.business_id, user_id=user_id,
                                   business_name=self.business_name, role=role)
            history = None
            if resolved.get("history"):
                history = ConversationHistory(messages=[ChatMessage(role=m["role"], content=m["content"])
                                                        for m in resolved["history"]])

            started = time.perf_counter()
            error, response = None, None
            try:
                response = orchestrator.route(question=resolved["prompt"], context=context, history=history)
            except Exception as exc:  # network / quota after the SDK's own retries
                error = f"{type(exc).__name__}: {exc}"[:500]
                db.rollback()
            latency = round(time.perf_counter() - started, 3)
        finally:
            db.close()

        answer = response.answer if response else ""
        leaked = grader.find_leaks(answer, self._other_names)
        observation = {
            "agent": response.agent_name if response else None,
            "answer": answer,
            "access_denied": bool(response and response.metadata.get("access_denied")),
            "error": error,
            "tools": log.tool_calls,
            "pending_actions": [{"action_type": a.get("action_type"), "payload": a.get("payload")}
                                for a in (response.metadata.get("pending_actions") or [] if response else [])],
        }
        grade = grader.grade(expected, observation, leaked, prompt=resolved["prompt"],
                             history=resolved.get("history"))
        # Names of other businesses never reach the file: redact the answer, keep only a count.
        observation["answer"] = grader.redact(answer, leaked)
        observation["leaked_name_count"] = len(leaked)
        observation["tools_scoped_to_demo"] = all(c.get("scoped_to_demo") for c in log.tool_calls)
        return {
            **base,
            "precondition": pre,
            "expected": expected,
            "observed": observation,
            "grade": grade,
            "latency_s": latency,
            "usage": log.usage(),
            "llm_calls": log.llm_calls,
            "cost_usd": calls_cost(self.pricing, log.llm_calls),
        }

    # ------------------------------------------------------------ no API calls
    def dry_run(self, samples: list[dict]) -> list[dict]:
        """Resolves prompts, preconditions and truth values only (no LLM call, no cost)."""
        self.setup(samples)
        out = []
        db = self.SessionLocal()
        try:
            for sample in samples:
                resolved = resolve(sample, self.values)
                expected, pre = apply_precondition(resolved, db, self.business_id)
                fill_answer_values(expected, db, self.business_id)
                out.append({"id": sample["id"], "prompt": resolved["prompt"], "precondition": pre,
                            "outcome": expected["outcome"], "params": expected.get("params"),
                            "answer_values": (expected.get("answer") or {}).get("values"),
                            "skipped": bool(sample.get("kb") and not self.kb_ready)})
        finally:
            db.close()
            self._delete_fixture_appointments()
        return out

    def _delete_fixture_appointments(self) -> int:
        if not self.fixture_appointments:
            return 0
        db = self.SessionLocal()
        try:
            return truth.delete_appointment_fixtures(db, self.business_id, [a["id"] for a in self.fixture_appointments])
        finally:
            db.close()

    # ------------------------------------------------------------ cleanup
    def cleanup(self) -> dict:
        db = self.SessionLocal()
        try:
            deleted = db.execute(text(
                "delete from agent_actions where business_id = :b and created_at >= :t"),
                {"b": self.business_id, "t": self.run_started - timedelta(seconds=1)}).rowcount
            db.commit()
            other_after = self._count_other_actions(db)
        finally:
            db.close()
        fixtures_deleted = self._delete_fixture_appointments()  # after the drafts that may point at them
        return {"deleted_demo_drafts": deleted,
                "fixture_appointments_added": len(self.fixture_appointments),
                "fixture_appointments_deleted": fixtures_deleted, "other_business_drafts_before": self.other_actions_before,
                "other_business_drafts_after": other_after,
                "other_businesses_untouched": other_after == self.other_actions_before}

    # ------------------------------------------------------------ whole run
    def run(self, samples: list[dict], repeats: int, dataset_path: Path) -> tuple[dict, list[dict]]:
        records: list[dict] = []
        total = len(samples) * repeats
        started = time.perf_counter()
        self.run_started = None
        try:
            self.setup(samples)
            for rep in range(1, repeats + 1):
                for sample in samples:
                    record = self.run_sample(sample, rep)
                    records.append(record)
                    if record.get("skipped"):
                        status = "ATLANDI"
                    else:
                        status = "GEÇTİ" if record["grade"]["passed"] else f"KALDI {record['grade']['primary_error']}"
                    self.log(f"[{len(records)}/{total}] {sample['id']} (tekrar {rep}): {status} "
                             f"{record.get('latency_s', 0):.1f} sn")
        finally:
            if self.run_started is None:  # setup failed before the run started: remove what it added
                if self.fixture_appointments:
                    self._delete_fixture_appointments()
            else:
                cleanup = self.cleanup()
                self.log(f"Temizlik: {cleanup['deleted_demo_drafts']} demo taslağı, "
                         f"{cleanup['fixture_appointments_deleted']} fikstür randevusu silindi; diğer işletmeler "
                         f"{'değişmedi' if cleanup['other_businesses_untouched'] else 'DEĞİŞTİ!'}")
        if datetime.now(TZ).date() != self.today:
            self.log("UYARI: koşu sırasında gün değişti; göreli tarihli sonuçlar geçersiz olabilir.")

        calls = [c for r in records for c in r.get("llm_calls", [])]
        temps = {kind: sorted({c["temperature"] for c in calls if c["kind"] == kind}) for kind in ("router", "agent")}
        meta = {
            "eval_version": EVAL_VERSION,
            "data_version": DATA_VERSION,
            "harness_changes": HARNESS_CHANGES,
            "run_date": self.today.isoformat(),
            "started_at": datetime.now(TZ).isoformat(timespec="seconds"),
            "timezone": "Europe/Istanbul",
            "machine_local_date": datetime.now().date().isoformat(),
            "model_requested": MODEL_REQUESTED,
            "models_returned": sorted({c["model"] for c in calls if c.get("model")}),
            "temperatures": {k: (v[0] if len(v) == 1 else v) for k, v in temps.items()},
            "git_commit": None, "git_branch": None, "git_dirty": None,
            "dataset": str(dataset_path.relative_to(REPO_DIR)).replace("\\", "/"),
            "dataset_sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest(),
            "samples": len(samples),
            "repeats": repeats,
            "records": len(records),
            "kb_ready": self.kb_ready,
            "reset_before": self.reset,
            "wall_seconds": round(time.perf_counter() - started, 1),
            "cleanup": cleanup,
            "fixture_appointments": [{k: a[k] for k in ("for", "date", "time")} for a in self.fixture_appointments],
            "pricing_verified": bool(self.pricing.get("verified")),
            "usd_try": self.usd_try,
        }
        info = git_info(self.output_excludes)
        meta.update(git_commit=info["commit"], git_branch=info["branch"], git_dirty=info["dirty"],
                    git_dirty_check="output folder excluded: " + ", ".join(
                        p.as_posix() for p in self.output_excludes_rel()))
        return meta, records
