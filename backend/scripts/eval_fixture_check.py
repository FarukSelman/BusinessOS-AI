"""
Fikstür kurulum denetimi (v1.0.1): ana set ve holdout için --dry-run kurulumunu, API çağırmadan, birçok
"bugün" tarihinde dener. Her tarihte demo işletme o güne göre yeniden kurulur (belgesiz), eksik randevu
fikstürleri eklenir ve silindiği doğrulanır. Sonda demo bugünün tarihiyle (belgesiz) yeniden kurulur;
bilgi tabanı belgeleri bir sonraki gerçek koşunun --reset'iyle eklenir. Yalnızca demo işletmeye dokunur.

backend/ klasöründe:  python scripts/eval_fixture_check.py
"""
import json
import os
import sys
from datetime import date
from pathlib import Path

backend = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(backend))
os.chdir(backend)
from sqlalchemy import text  # noqa: E402

from evals.assistant.runner import DATASET, DATASET_HOLDOUT, Runner, load_dataset  # noqa: E402

DAYS = ["2026-12-19", "2026-12-20", "2026-12-21", "2026-12-23", "2026-12-25", "2026-12-31", "2027-01-01",
        "2027-01-02", "2027-01-03", "2027-02-01", "2027-02-28", "2027-03-01", "2027-03-14", "2027-06-01",
        "2027-07-04"]
SETS = {"ana": load_dataset(DATASET), "holdout": load_dataset(DATASET_HOLDOUT)}
quiet = lambda *a, **k: None  # noqa: E731
results = []
other_before = None
for day in DAYS:
    for name, samples in SETS.items():
        r = Runner(pricing={}, usd_try=0, reset=True, with_docs=False, log=quiet, today=date.fromisoformat(day))
        row = {"day": day, "weekday": date.fromisoformat(day).strftime("%a"), "set": name}
        try:
            rows = r.dry_run(samples)
            db = r.SessionLocal()
            try:
                if other_before is None:
                    other_before = db.execute(text(
                        "select (select count(*) from agent_actions where business_id <> :b),"
                        " (select count(*) from appointments where business_id <> :b)"), {"b": r.business_id}).one()
                ids = [a["id"] for a in r.fixture_appointments]
                left = db.execute(text("select count(*) from appointments where id = any(cast(:ids as uuid[]))"),
                                  {"ids": ids}).scalar() if ids else 0
            finally:
                db.close()
            unresolved = [x["id"] for x in rows if "{" in x["prompt"]]
            row.update(ok=not unresolved and left == 0, samples=len(rows), unresolved=unresolved,
                       added=[f"{a['for']}@{a['date']} {a['time']}" for a in r.fixture_appointments],
                       left_after=left, slot_false=sum(1 for x in rows if x["precondition"] and
                                                       not x["precondition"]["holds"]))
        except Exception as exc:  # noqa: BLE001
            row.update(ok=False, error=f"{type(exc).__name__}: {exc}"[:300])
        results.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)

# restore the demo as of the real today (no documents: no embedding call; the next real run adds them)
r = Runner(pricing={}, usd_try=0, reset=True, with_docs=False, log=quiet)
r.setup(None)
r._delete_fixture_appointments()
db = r.SessionLocal()
other_after = db.execute(text("select (select count(*) from agent_actions where business_id <> :b),"
                              " (select count(*) from appointments where business_id <> :b)"),
                         {"b": r.business_id}).one()
db.close()
print("OTHER BUSINESSES actions/appointments before", tuple(other_before), "after", tuple(other_after))
print("ALL OK" if all(x["ok"] for x in results) else "FAILURES: " + str([(x["day"], x["set"]) for x in results if not x["ok"]]))
