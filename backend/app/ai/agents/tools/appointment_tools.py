from datetime import date, time, datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.agents.tools.base import BaseTool, ToolResult

# Used when the request names no service (or the service has no duration).
DEFAULT_DURATION_MINUTES = 60


def resolve_service(db: Session, business_id: UUID, service_name: str | None):
    """
    (service | None, error | None) for an optional service name. No name -> (None, None).
    Several matches are an error unless one has exactly that name.
    """
    from app.ai.agents.tools.service_tools import find_services, fold_tr

    if not (service_name or "").strip():
        return None, None
    matches = find_services(db, business_id, service_name)
    if not matches:
        return None, unknown_service_message(db, business_id, service_name)
    exact = [m for m in matches if fold_tr(m.name) == fold_tr(service_name)]
    if len(exact) == 1 or len(matches) == 1:
        return (exact or matches)[0], None
    names = ", ".join(m.name for m in matches)
    return None, f"'{service_name}' için birden fazla hizmet var: {names}. Hangisi olduğunu kullanıcıya sor."


MAX_LISTED_SERVICES = 40


def active_service_names(db: Session, business_id: UUID) -> list[str]:
    from app.modules.services.models import Service
    from app.shared.enums.service import ServiceStatus

    rows = db.query(Service.name).filter(
        Service.business_id == business_id,
        Service.status == ServiceStatus.ACTIVE,
        Service.is_deleted.is_(False),
    ).order_by(Service.name).limit(MAX_LISTED_SERVICES + 1).all()
    return [r[0] for r in rows]


def unknown_service_message(db: Session, business_id: UUID, service_name: str) -> str:
    """No draft: the name matches no active service. Lists the valid names instead."""
    names = active_service_names(db, business_id)
    listed = ", ".join(names[:MAX_LISTED_SERVICES]) + (" …" if len(names) > MAX_LISTED_SERVICES else "")
    return (
        f"HİZMET BULUNAMADI: '{service_name}' bu işletmenin aktif hizmetlerinden biri değil; taslak "
        f"oluşturulmadı. Geçerli hizmetler: {listed or '(aktif hizmet yok)'}. Kullanıcı bunlardan birini "
        "açıkça söylediyse o adla tekrar dene; söylemediyse service_name vermeden dene ya da hangi hizmet "
        "olduğunu kullanıcıya sor. Hizmet adı uydurma."
    )


def service_duration(service) -> int:
    return int(getattr(service, "duration_minutes", None) or DEFAULT_DURATION_MINUTES)


class GetAvailableSlotsTool(BaseTool):
    """
    Gets available appointment slots for a date.
    """

    def __init__(
        self,
        db: Session,
        business_id: UUID,
    ):
        self.db = db
        self.business_id = business_id

    @property
    def name(self) -> str:
        return "get_available_slots"

    @property
    def description(self) -> str:
        return (
            "Belirtilen tarih için müsait randevu saatlerini getirir. "
            "İşletmenin tanımlı çalışma saatlerini, kapatmaları ve mevcut randevuları dikkate alır. "
            "Hizmet belliyse service_name ver: süre hizmetin süresinden alınır."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "date": {
                    "type": "string",
                    "description": "Tarih (YYYY-MM-DD formatında)",
                },
                "service_name": {
                    "type": "string",
                    "description": "Hizmet adı (opsiyonel; yalnızca kullanıcı bir hizmet söylediyse, o adla; verilirse süre hizmetten alınır)",
                },
                "duration_minutes": {
                    "type": "integer",
                    "description": "Randevu süresi (dakika; hizmet verilmezse, varsayılan: 60)",
                    "default": 60,
                },
            },
            "required": ["date"],
        }

    def execute(self, **kwargs) -> ToolResult:

        from app.modules.appointments.dependencies import build_appointment_service

        try:

            date_str = kwargs.get("date", "")
            service, error = resolve_service(self.db, self.business_id, kwargs.get("service_name"))
            if error:
                return ToolResult(success=False, output=error, data={"invalid_service": True})
            duration = service_duration(service) if service else int(
                kwargs.get("duration_minutes") or DEFAULT_DURATION_MINUTES)

            try:
                target_date = date.fromisoformat(date_str)
            except ValueError:
                return ToolResult(
                    success=False,
                    output="Geçersiz tarih formatı. YYYY-MM-DD kullanın.",
                )

            # Same calculation as the API and the approval step:
            # business/branch hours, schedule blocks and existing appointments.
            available = build_appointment_service(self.db).get_available_slots(
                self.business_id,
                target_date,
                duration_minutes=duration,
            )

            length = f"{duration} dk" + (f", {service.name}" if service else "")
            if not available:
                return ToolResult(
                    success=True,
                    output=f"{target_date} tarihinde müsait randevu saati bulunamadı ({length}).",
                )

            return ToolResult(
                success=True,
                output=(
                    f"{target_date} tarihinde müsait saatler ({length}):\n"
                    + ", ".join(available)
                ),
            )

        except Exception as e:
            return ToolResult(
                success=False,
                output=f"Hata: {str(e)}",
            )


def nearest_slots(available: list[str], wanted: str, n: int = 4) -> list[str]:
    """The n free 'HH:MM' slots closest to `wanted`, in time order."""
    def minutes(hhmm: str) -> int:
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)

    target = minutes(wanted)
    closest = sorted(available, key=lambda s: (abs(minutes(s) - target), minutes(s)))[:n]
    return sorted(closest, key=minutes)


class CreateAppointmentTool(BaseTool):
    """
    Creates a new appointment draft.

    Code-level rules (not left to the model):
    - the requested time must be free; otherwise no draft is stored and the
      nearest free times come back so the assistant can ask the user;
    - if the user's message names a clock time, a draft for any other time
      is refused until the user has been asked (no silent substitution).
    """

    action_type = "CREATE_APPOINTMENT"
    requested_times: frozenset[str] = frozenset()

    def bind_turn(self, question: str) -> None:
        """Called by the agent loop with the user's current message."""
        from app.ai.agents.dates import requested_clock_times

        self.requested_times = frozenset(requested_clock_times(question))

    def available_slots(self, appt_date: date, duration: int = DEFAULT_DURATION_MINUTES) -> list[str]:
        from app.modules.appointments.dependencies import build_appointment_service

        return build_appointment_service(self.db).get_available_slots(
            self.business_id, appt_date, duration_minutes=duration,
        )

    def __init__(
        self,
        db: Session,
        business_id: UUID,
        requested_by: UUID,
        role=None,
    ):
        self.db = db
        self.business_id = business_id
        self.requested_by = requested_by
        self.role = role  # server-side membership role; checked by BaseTool before execute

    @property
    def name(self) -> str:
        return "create_appointment"

    @property
    def description(self) -> str:
        return (
            "Yönetici onayı bekleyen bir randevu taslağı oluşturur (kayıt onaydan sonra oluşur). "
            "Müşteri adı (CRM'deki kayıtlı ad), tarih ve saat gereklidir; paket gerekmez. "
            "Hizmet belliyse service_name ver: randevu süresi hizmetin süresidir (yoksa 60 dk)."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "customer_name": {
                    "type": "string",
                    "description": "Müşteri adı",
                },
                "appointment_date": {
                    "type": "string",
                    "description": "Randevu tarihi (YYYY-MM-DD)",
                },
                "start_time": {
                    "type": "string",
                    "description": "Başlangıç saati (HH:MM)",
                },
                "service_name": {
                    "type": "string",
                    "description": "Hizmet adı (opsiyonel; yalnızca kullanıcı bir hizmet söylediyse, o adla; süre hizmetten alınır)",
                },
                "customer_phone": {
                    "type": "string",
                    "description": "Müşteri telefonu (opsiyonel)",
                },
                "customer_email": {
                    "type": "string",
                    "description": "Müşteri e-postası (opsiyonel)",
                },
                "notes": {
                    "type": "string",
                    "description": "Randevu notu (opsiyonel)",
                },
            },
            "required": [
                "customer_name",
                "appointment_date",
                "start_time",
            ],
        }

    def execute(self, **kwargs) -> ToolResult:

        from app.modules.agent_actions.models import AgentAction
        from app.modules.customers.models import Customer
        from app.shared.enums.customer import CustomerStatus

        try:

            appt_date = date.fromisoformat(
                kwargs["appointment_date"]
            )

            parts = kwargs["start_time"].split(":")
            start = time(int(parts[0]), int(parts[1]))

            service, error = resolve_service(self.db, self.business_id, kwargs.get("service_name"))
            if error:
                return ToolResult(success=False, output=error, data={"invalid_service": True})
            duration = service_duration(service) if service else DEFAULT_DURATION_MINUTES
            end_at = datetime.combine(appt_date, start) + timedelta(minutes=duration)
            if end_at.date() != appt_date:
                return ToolResult(success=False, output="Randevu gün içinde bitmeli; daha erken bir saat seçin.")
            end = end_at.time()

            customer_name = kwargs["customer_name"].strip()
            customers = (
                self.db.query(Customer)
                .filter(
                    Customer.business_id == self.business_id,
                    Customer.name.ilike(customer_name),
                    Customer.status == CustomerStatus.ACTIVE,
                    Customer.is_deleted.is_(False),
                )
                .all()
            )

            if not customers:
                return ToolResult(
                    success=False,
                    output=(
                        f"'{customer_name}' adında aktif bir müşteri kaydı bulunamadı. "
                        "Randevu oluşturmak için önce müşteriyi CRM'e ekleyin veya kayıtlı adı kullanın."
                    ),
                )

            if len(customers) > 1:
                return ToolResult(
                    success=False,
                    output=(
                        f"'{customer_name}' adına ait birden fazla aktif müşteri kaydı var. "
                        "Lütfen müşteriyi ayırt etmek için telefon numarasını belirtin."
                    ),
                )

            customer = customers[0]

            requested = start.strftime("%H:%M")
            if self.requested_times and requested not in self.requested_times:
                asked = ", ".join(sorted(self.requested_times))
                return ToolResult(
                    success=False,
                    output=(
                        f"SORMADAN SAAT DEĞİŞTİRİLEMEZ: kullanıcı {asked} istedi, taslak {requested} için "
                        "oluşturulmadı. Kullanıcıya bu saati isteyip istemediğini sor; onay verirse oluştur."
                    ),
                    data={"unasked_time": True},
                )

            available = self.available_slots(appt_date, duration)
            if requested not in available:
                alternatives = nearest_slots(available, requested)
                if alternatives:
                    options = ", ".join(alternatives)
                    hint = f"En yakın müsait saatler: {options}."
                else:
                    hint = "O gün müsait saat yok."
                return ToolResult(
                    success=False,
                    output=(
                        f"SAAT DOLU: {appt_date.isoformat()} {requested} müsait değil; taslak oluşturulmadı. {hint} "
                        "Kullanıcıya bu saatlerden birini isteyip istemediğini sor; kullanıcı seçmeden başka "
                        "saate taslak oluşturma."
                    ),
                    data={"slot_taken": True, "alternatives": alternatives},
                )

            payload = {
                "customer_id": str(customer.id),
                "customer_name": customer.name,
                "customer_phone": customer.phone,
                "customer_email": customer.email,
                "appointment_date": appt_date.isoformat(),
                "start_time": start.isoformat(),
                "end_time": end.isoformat(),
                "service_id": str(service.id) if service else None,
                "service_name": service.name if service else None,
                "duration_minutes": duration,
                "notes": kwargs.get("notes"),
            }
            action = AgentAction(
                business_id=self.business_id,
                requested_by=self.requested_by,
                action_type="CREATE_APPOINTMENT",
                status="PENDING",
                payload=payload,
            )

            self.db.add(action)
            self.db.commit()
            self.db.refresh(action)

            return ToolResult(
                success=True,
                output=(
                    f"Randevu taslağı oluşturuldu; yönetici onayı bekleniyor.\n"
                    f"Müşteri: {payload['customer_name']}\n"
                    f"Tarih: {payload['appointment_date']}\n"
                    f"Saat: {start.strftime('%H:%M')} - "
                    f"{end.strftime('%H:%M')} ({duration} dk)\n"
                    + (f"Hizmet: {service.name}\n" if service else "")
                    + "Durum: Onay bekliyor"
                ),
                data={"action_id": str(action.id), "action_type": action.action_type, "payload": payload},
            )

        except Exception as e:
            self.db.rollback()
            return ToolResult(
                success=False,
                output=f"Randevu oluşturma hatası: {str(e)}",
            )


class ListAppointmentsTool(BaseTool):
    """
    Lists appointments for a business.
    """

    def __init__(
        self,
        db: Session,
        business_id: UUID,
    ):
        self.db = db
        self.business_id = business_id

    @property
    def name(self) -> str:
        return "list_appointments"

    @property
    def description(self) -> str:
        return (
            "Randevuları listeler ve toplam sayısını verir. Tek gün için date; birden çok gün için "
            "(ör. bu hafta) date_from ve date_to kullan. Duruma göre filtrelenebilir."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "date": {
                    "type": "string",
                    "description": "Filtrelenecek tek gün (YYYY-MM-DD, opsiyonel)",
                },
                "date_from": {
                    "type": "string",
                    "description": "Aralık başlangıcı (YYYY-MM-DD, dahil, opsiyonel)",
                },
                "date_to": {
                    "type": "string",
                    "description": "Aralık sonu (YYYY-MM-DD, dahil, opsiyonel)",
                },
                "status": {
                    "type": "string",
                    "description": "Filtrelenecek durum: PENDING, CONFIRMED, CANCELLED, COMPLETED",
                },
            },
        }

    def execute(self, **kwargs) -> ToolResult:

        from app.modules.appointments.models import Appointment
        from app.shared.enums.appointment import AppointmentStatus

        try:

            query = (
                self.db.query(Appointment)
                .filter(
                    Appointment.business_id == self.business_id,
                    Appointment.is_deleted.is_(False),
                )
            )

            date_str = kwargs.get("date")
            if date_str:
                target_date = date.fromisoformat(date_str)
                query = query.filter(
                    Appointment.appointment_date == target_date,
                )
            if kwargs.get("date_from"):
                query = query.filter(Appointment.appointment_date >= date.fromisoformat(kwargs["date_from"]))
            if kwargs.get("date_to"):
                query = query.filter(Appointment.appointment_date <= date.fromisoformat(kwargs["date_to"]))

            status = kwargs.get("status")
            if status:
                query = query.filter(
                    Appointment.status == AppointmentStatus(status),
                )

            total = query.count()
            appointments = query.order_by(
                Appointment.appointment_date.desc(),
                Appointment.start_time.asc(),
            ).limit(20).all()

            if not appointments:
                return ToolResult(
                    success=True,
                    output="Randevu bulunamadı.",
                )

            lines = []
            for a in appointments:
                line = (
                    f"- {a.customer_name} | "
                    f"{a.appointment_date} "
                    f"{a.start_time.strftime('%H:%M')} | "
                    f"Durum: {a.status.value}"
                )
                if a.notes:
                    line += f" | Not: {a.notes}"
                lines.append(line)

            header = f"Randevular (toplam {total})"
            if total > len(appointments):
                header += f"; ilk {len(appointments)} gösteriliyor, sayı için toplamı kullan"
            return ToolResult(
                success=True,
                output=header + ":\n" + "\n".join(lines),
            )

        except Exception as e:
            return ToolResult(
                success=False,
                output=f"Hata: {str(e)}",
            )


class CancelAppointmentTool(BaseTool):
    """
    Cancels an existing appointment.
    """

    action_type = "CANCEL_APPOINTMENT"

    def __init__(
        self,
        db: Session,
        business_id: UUID,
        requested_by: UUID,
        role=None,
    ):
        self.db = db
        self.business_id = business_id
        self.requested_by = requested_by
        self.role = role  # server-side membership role; checked by BaseTool before execute

    @property
    def name(self) -> str:
        return "cancel_appointment"

    @property
    def description(self) -> str:
        return (
            "Mevcut bir randevu için yönetici onayı bekleyen bir iptal talebi oluşturur "
            "(randevu onaydan sonra iptal edilir). Randevuyu müşteri adı ve tarihe göre bulur."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "customer_name": {
                    "type": "string",
                    "description": "İptal edilecek randevunun müşteri adı",
                },
                "appointment_date": {
                    "type": "string",
                    "description": "Randevu tarihi (YYYY-MM-DD)",
                },
            },
            "required": ["customer_name", "appointment_date"],
        }

    def execute(self, **kwargs) -> ToolResult:

        from app.modules.agent_actions.models import AgentAction
        from app.modules.appointments.models import Appointment
        from app.shared.enums.appointment import AppointmentStatus

        try:

            target_date = date.fromisoformat(
                kwargs["appointment_date"]
            )

            appointment = (
                self.db.query(Appointment)
                .filter(
                    Appointment.business_id == self.business_id,
                    Appointment.customer_name.ilike(
                        f"%{kwargs['customer_name']}%"
                    ),
                    Appointment.appointment_date == target_date,
                    Appointment.status.in_([
                        AppointmentStatus.PENDING,
                        AppointmentStatus.CONFIRMED,
                    ]),
                    Appointment.is_deleted.is_(False),
                )
                .first()
            )

            if not appointment:
                return ToolResult(
                    success=False,
                    output="Belirtilen randevu bulunamadı.",
                )

            action = AgentAction(
                business_id=self.business_id,
                requested_by=self.requested_by,
                action_type="CANCEL_APPOINTMENT",
                status="PENDING",
                payload={
                    "appointment_id": str(appointment.id),
                    # Display-only fields for the approval card; approval uses appointment_id.
                    "customer_name": appointment.customer_name,
                    "appointment_date": appointment.appointment_date.isoformat(),
                    "start_time": appointment.start_time.strftime("%H:%M"),
                },
            )
            self.db.add(action)
            self.db.commit()
            self.db.refresh(action)

            return ToolResult(
                success=True,
                output=(
                    f"Randevu iptal taslağı oluşturuldu; yönetici onayı bekleniyor.\n"
                    f"Müşteri: {appointment.customer_name}\n"
                    f"Tarih: {appointment.appointment_date}\n"
                    f"Saat: {appointment.start_time.strftime('%H:%M')}"
                ),
                data={"action_id": str(action.id), "action_type": action.action_type, "payload": action.payload},
            )

        except Exception as e:
            self.db.rollback()
            return ToolResult(
                success=False,
                output=f"İptal hatası: {str(e)}",
            )
