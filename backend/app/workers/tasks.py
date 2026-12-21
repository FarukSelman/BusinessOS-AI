from app.workers.celery_app import celery_app


@celery_app.task(name="reminders.send_due_reminders")
def send_due_reminders_task() -> dict:
    """Periodic task (Celery beat): sends every reminder that is due now."""
    import app.db.base  # noqa: F401  - registers all models before querying
    from app.db.session import SessionLocal
    from app.modules.reminders.delivery import send_due_reminders

    db = SessionLocal()
    try:
        return send_due_reminders(db).as_dict()
    finally:
        db.close()


@celery_app.task(name="insights.generate_all")
def generate_business_insights_task() -> dict:
    """Nightly task (Celery beat, 03:00): AI insights for every active business."""
    import app.db.base  # noqa: F401  - registers all models before querying
    from app.db.session import SessionLocal
    from app.modules.insights.service import generate_for_all_businesses

    db = SessionLocal()
    try:
        return generate_for_all_businesses(db)
    finally:
        db.close()



@celery_app.task(name="audit.purge_expired")
def purge_expired_audit_logs_task() -> dict:
    """Daily task (Celery beat, 03:30): deletes audit rows past their retention period."""
    import app.db.base  # noqa: F401  - registers all models before querying
    from app.db.session import SessionLocal
    from app.modules.audit.context import audit_scope
    from app.modules.audit.retention import purge_expired

    db = SessionLocal()
    try:
        with audit_scope(source="celery"):
            return purge_expired(db)
    finally:
        db.close()
