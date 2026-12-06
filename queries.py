"""Database queries and transactions for the printing queue."""
from typing import NamedTuple

from sqlalchemy import bindparam, func, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from models import Service, Ticket, User, db
from utils import TicketStatus, remove_pdf, save_pdf, summarize_daily_requests, summarize_paper_usage

SERVICES = text("""
    SELECT id, name, active
    FROM services
    WHERE NOT :active_only OR active
    ORDER BY name, id
""")

SERVICES_WITH_TICKET_COUNTS = text("""
    SELECT s.id, s.name, s.active, COUNT(t.id) AS ticket_count
    FROM services AS s
    LEFT JOIN tickets AS t ON t.service_id = s.id
    GROUP BY s.id
    ORDER BY s.name, s.id
""")

def get_services(*, active_only=False):
    """List services in name order, optionally showing only active services."""
    return db.session.execute(SERVICES, {"active_only": active_only}).mappings().all()

def get_services_with_ticket_counts():
    """List all services with their ticket counts, including empty services."""
    return db.session.execute(SERVICES_WITH_TICKET_COUNTS).mappings().all()

def get_service(service_id, *, for_update=False):
    """Read a service and optionally take its write lock and refresh its state."""
    return db.session.get(
        Service, service_id, with_for_update=for_update, populate_existing=for_update,
    )

def _constraint_name(error):
    """Return the PostgreSQL constraint that raised an integrity error."""
    return getattr(getattr(error.orig, "diag", None), "constraint_name", None)

def _commit_service(service):
    """Save a service and report a duplicate name as a conflict."""
    try:
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        if _constraint_name(error) == "services_name_key":
            return "duplicate", None
        raise
    except Exception:
        db.session.rollback()
        raise
    return "saved", service

def create_service(name, active=True):
    """Insert a service using its validated name and availability."""
    service = Service(name=name, active=active)
    db.session.add(service)
    return _commit_service(service)

def update_service(service_id, changes):
    """Update only the supplied service fields under the service lock."""
    service = get_service(service_id, for_update=True)
    if service is None:
        db.session.rollback()
        return "missing", None
    for field, value in changes.items():
        setattr(service, field, value)
    return _commit_service(service)

def delete_service(service_id):
    """Delete an empty service while preventing concurrent ticket creation."""
    try:
        service = get_service(service_id, for_update=True)
        if service is None:
            db.session.rollback()
            return "missing", None
        name = service.name
        has_tickets = db.session.scalar(
            db.select(db.select(Ticket.id).filter_by(service_id=service_id).exists())
        )
        if has_tickets:
            db.session.rollback()
            return "has_tickets", name
        db.session.delete(service)
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        if _constraint_name(error) == "tickets_service_id_fkey":
            return "has_tickets", name
        raise
    except Exception:
        db.session.rollback()
        raise
    return "deleted", name

def get_or_create_user(name):
    """Reuse the existing user for a normalized name, including concurrent inserts."""
    name_key = func.lower(User.name)
    lookup = db.select(User).where(name_key == func.lower(name))
    user = db.session.scalar(lookup)
    if user is not None:
        return user

    create_user = (
        insert(User)
        .values(name=name)
        .on_conflict_do_nothing(index_elements=[name_key])
        .returning(User)
    )
    user = db.session.scalar(create_user)
    if user is not None:
        return user

    return db.session.execute(lookup).scalar_one()

def create_ticket(name, service_id, settings, *, upload=None):
    """Create the requester and waiting ticket while holding the service lock."""
    new_pdf = None
    try:
        service = get_service(service_id, for_update=True)
        if service is None or not service.active:
            db.session.rollback()
            return None
        if upload is not None:
            new_pdf = save_pdf(upload)
            settings = {**settings, "stored_name": new_pdf}
        ticket = Ticket(user=get_or_create_user(name), service=service, **settings)
        db.session.add(ticket)
        db.session.flush()
        ticket_id = ticket.id
        db.session.commit()
    except Exception:
        db.session.rollback()
        remove_pdf(new_pdf)
        raise
    return ticket_id

TICKET_COLUMNS = """
           t.id,
           t.user_id,
           t.service_id,
           t.file_name,
           t.stored_name,
           t.color_mode,
           t.copies,
           t.page_count,
           t.page_range,
           t.paper_type,
           t.paper_size,
           t.side_mode,
           t.notes,
           t.status,
           t.created_at,
           t.printing_at,
           t.ready_at,
           t.finished_at,
           u.name AS requester_name,
           s.name AS service_name
"""
TICKET_JOINS = """
    FROM tickets AS t
    JOIN users AS u ON u.id = t.user_id
    JOIN services AS s ON s.id = t.service_id
"""
TICKET_FILTERS = """
    WHERE (CAST(:status AS VARCHAR(20)) IS NULL OR t.status = :status)
      AND (CAST(:service_id AS INTEGER) IS NULL OR t.service_id = :service_id)
"""
TICKET_ORDER = " ORDER BY t.created_at, t.id"

TICKET_DETAIL = text("SELECT " + TICKET_COLUMNS + TICKET_JOINS + " WHERE t.id = :ticket_id")
TICKET_LIST_COUNT = text("SELECT COUNT(*) FROM tickets AS t " + TICKET_FILTERS)
PAGINATED_TICKETS = text(
    "SELECT " + TICKET_COLUMNS + TICKET_JOINS + TICKET_FILTERS + TICKET_ORDER
    + " LIMIT :limit OFFSET :offset"
)
STAFF_TICKET_LIST = text("""
    SELECT t.id,
           t.user_id,
           t.service_id,
           t.file_name,
           t.stored_name,
           t.color_mode,
           t.copies,
           t.page_count,
           t.page_range,
           t.paper_type,
           t.paper_size,
           t.side_mode,
           t.notes,
           t.status,
           t.created_at,
           t.printing_at,
           t.ready_at,
           t.finished_at,
           t.status = 'waiting' AND COALESCE(
               now() - t.created_at > (
                   SELECT AVG(ready_at - created_at)
                   FROM tickets
                   WHERE status IN ('ready', 'done') AND ready_at IS NOT NULL
               ),
               false
           ) AS waiting_long,
           u.name       AS requester_name,
           s.name       AS service_name
    FROM tickets AS t
    JOIN users AS u
      ON u.id = t.user_id
    JOIN services AS s
      ON s.id = t.service_id
    WHERE (CAST(:status AS VARCHAR(20)) IS NULL OR t.status = :status)
      AND (CAST(:service_id AS INTEGER) IS NULL OR t.service_id = :service_id)
    ORDER BY t.created_at, t.id
""")

def get_paginated_tickets(status, service_id, limit, offset):
    """Return matching tickets and the total before pagination."""
    filters = {"status": status, "service_id": service_id}
    total = db.session.scalar(TICKET_LIST_COUNT, filters)
    if offset >= total:
        return [], total
    rows = db.session.execute(PAGINATED_TICKETS, {**filters, "limit": limit, "offset": offset})
    return rows.mappings().all(), total

def get_ticket_detail(ticket_id):
    """Read a ticket with its requester and service names."""
    return db.session.execute(TICKET_DETAIL, {"ticket_id": ticket_id}).mappings().one_or_none()

def get_ticket_list(status=None, service_id=None):
    """List staff tickets with requester names and the long-wait flag."""
    result = db.session.execute(
        STAFF_TICKET_LIST,
        {
            "status": status,
            "service_id": service_id,
        },
    )
    return result.mappings().all()

STAFF_TICKET_COUNTS = text("""
    SELECT
        COUNT(*) FILTER (WHERE status = 'waiting') AS waiting,
        COUNT(*) FILTER (WHERE status = 'printing') AS printing,
        COUNT(*) FILTER (WHERE status = 'ready') AS ready,
        COUNT(*) FILTER (WHERE status = 'done') AS done,
        COUNT(*) FILTER (WHERE status = 'cancelled') AS cancelled,
        COUNT(*) AS total
    FROM tickets
    WHERE (
        CAST(:service_id AS INTEGER) IS NULL
        OR service_id = :service_id
    )
""")

def get_ticket_counts_by_status(service_id=None):
    """Count all tickets and each status for the selected service."""
    result = db.session.execute(
        STAFF_TICKET_COUNTS,
        {
            "service_id": service_id,
        },
    )
    return result.mappings().first()

WAITING_HEADS = text("""
    SELECT DISTINCT ON (service_id) service_id, id
    FROM tickets
    WHERE status = 'waiting'
      AND (CAST(:service_id AS INTEGER) IS NULL OR service_id = :service_id)
    ORDER BY service_id, created_at, id
""")

def get_waiting_heads(service_id=None):
    """Find the oldest waiting ticket ID for each selected service."""
    return dict(db.session.execute(WAITING_HEADS, {"service_id": service_id}).all())

def get_ticket_for_update(ticket_id):
    """Lock a ticket and reload its current state before changing it."""
    return db.session.scalar(
        db.select(Ticket).where(Ticket.id == ticket_id).with_for_update()
        .execution_options(populate_existing=True)
    )

STATUS_PREDECESSORS = {
    TicketStatus.READY: TicketStatus.PRINTING,
    TicketStatus.DONE: TicketStatus.READY,
    TicketStatus.CANCELLED: TicketStatus.WAITING,
}

def change_ticket_status(ticket_id, target):
    """Apply a ready, done, or cancel transition under a ticket lock."""
    stored_name = None
    try:
        required_status = STATUS_PREDECESSORS[target]
        ticket = get_ticket_for_update(ticket_id)
        if ticket is None or ticket.status != required_status:
            db.session.rollback()
            return "missing" if ticket is None else "invalid"

        ticket.status = target.value
        if target is TicketStatus.READY:
            ticket.ready_at = func.statement_timestamp()
        else:
            ticket.finished_at = func.statement_timestamp()
            stored_name = ticket.stored_name
            ticket.stored_name = None
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    remove_pdf(stored_name)
    return "updated"

def delete_ticket(ticket_id, *, expected_status=None):
    """Hard-delete a locked ticket and clean up its PDF after commit."""
    try:
        ticket = get_ticket_for_update(ticket_id)
        if ticket is None or (expected_status is not None and ticket.status != expected_status):
            db.session.rollback()
            return "missing" if ticket is None else "stale"
        stored_name = ticket.stored_name
        db.session.delete(ticket)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    remove_pdf(stored_name)
    return "deleted"

def print_next(service_id=None, expected_ticket_id=None):
    """Start the oldest waiting request, checking the displayed ticket when supplied."""
    session = db.session()
    try:
        # 1. Find the service when staff selected a ticket directly.
        if service_id is None:
            service_id = session.scalar(
                db.select(Ticket.service_id).where(Ticket.id == expected_ticket_id)
            )
            if service_id is None:
                return "missing_ticket", expected_ticket_id

        # 2. Lock the service and check that its printing slot is free.
        active = session.scalar(
            db.select(Service.active).where(Service.id == service_id).with_for_update()
        )
        if active is None:
            return "missing_service", None
        if not active:
            return "unavailable", None

        printing_id = session.scalar(
            db.select(Ticket.id).filter_by(service_id=service_id, status=TicketStatus.PRINTING.value)
        )
        if printing_id is not None:
            return "busy", printing_id

        # 3. Find the head in arrival order and check the ticket staff last saw.
        waiting = db.select(Ticket.id).filter_by(
            service_id=service_id, status=TicketStatus.WAITING.value
        )
        head_id = session.scalar(waiting.order_by(Ticket.created_at, Ticket.id).limit(1))
        if expected_ticket_id is not None and expected_ticket_id != head_id:
            still_waiting = session.scalar(waiting.where(Ticket.id == expected_ticket_id))
            return ("not_first", head_id) if still_waiting is not None else ("stale", expected_ticket_id)
        if head_id is None:
            return "empty", None

        # 4. Try to lock only the head so a locked ticket cannot be overtaken.
        ticket = session.scalar(
            waiting.with_only_columns(Ticket).where(Ticket.id == head_id)
            .with_for_update(skip_locked=True).execution_options(populate_existing=True)
        )
        if ticket is None:
            return "retry", head_id

        # 5. Start the ticket and commit while both locks are held.
        ticket.status = TicketStatus.PRINTING.value
        ticket.printing_at = func.statement_timestamp()
        session.commit()
        return "started", head_id
    except IntegrityError as error:
        if _constraint_name(error) == "uq_tickets_one_printing":
            return "busy", None
        raise
    finally:
        # Release locks on every outcome that exits before commit.
        if session.in_transaction():
            session.rollback()

## My Place queries
POSITION = text("""
    WITH line AS (
        SELECT id,
               ROW_NUMBER() OVER (
                   PARTITION BY service_id
                   ORDER BY created_at, id
               ) AS position,
               COUNT(*) OVER (
                   PARTITION BY service_id
               ) AS in_line
        FROM tickets
        WHERE status = 'waiting'
    )
    SELECT id, position, in_line
    FROM line
    WHERE id IN :ticket_ids
""").bindparams(bindparam("ticket_ids", expanding=True))

def get_queue_positions(ticket_ids):
    """Map waiting ticket IDs to their position and service queue size."""
    if not ticket_ids:
        return {}
    rows = db.session.execute(POSITION, {"ticket_ids": ticket_ids})
    return {row.id: (row.position, row.in_line) for row in rows}

def get_queue_position(ticket_id):
    """Return the waiting ticket's position and queue size, if available."""
    return get_queue_positions([ticket_id]).get(ticket_id, (None, None))

# Staff reports use Philippine calendar dates for submission and print completion.
DAILY_SUMMARY = text("""
    WITH daily AS (
        SELECT (created_at AT TIME ZONE 'Asia/Manila')::date AS day,
               COUNT(*) AS joined,
               COUNT(*) FILTER (WHERE status = 'done') AS done,
               COUNT(*) FILTER (WHERE status = 'cancelled') AS cancelled
        FROM tickets
        GROUP BY 1
    )
    SELECT day, joined, done, cancelled,
           ROUND(100.0 * done / joined, 1) AS done_pct
    FROM daily
    WHERE day <= (now() AT TIME ZONE 'Asia/Manila')::date
    ORDER BY day DESC
    LIMIT 7
""")

SERVICES_TODAY = text("""
    SELECT s.name,
           COUNT(t.id) AS requests,
           AVG(t.ready_at - t.created_at)
               FILTER (WHERE t.status IN ('ready', 'done')) AS avg_wait
    FROM services AS s
    LEFT JOIN tickets AS t
      ON t.service_id = s.id
     AND (t.created_at AT TIME ZONE 'Asia/Manila')::date
         = (now() AT TIME ZONE 'Asia/Manila')::date
    GROUP BY s.name
    ORDER BY requests DESC, s.name
""")

class DailyRequestReport(NamedTuple):
    days: list
    overall: dict
    services_today: list

def get_daily_requests_report():
    """Assemble recent daily counts and today's per-service activity."""
    days = db.session.execute(DAILY_SUMMARY).mappings().all()
    services_today = db.session.execute(SERVICES_TODAY).mappings().all()
    return DailyRequestReport(days, summarize_daily_requests(days), services_today)

PRINTED_REQUESTS = text("""
    WITH printed AS (
        SELECT paper_type, paper_size, color_mode, copies, page_count, page_range, side_mode,
               (ready_at AT TIME ZONE 'Asia/Manila')::date AS day
        FROM tickets
        WHERE status IN ('ready', 'done') AND ready_at IS NOT NULL
          AND service_id = COALESCE(:service_id, service_id)
          AND paper_size = COALESCE(:paper_size, paper_size)
          AND paper_type = COALESCE(:paper_type, paper_type)
          AND color_mode = COALESCE(:color_mode, color_mode)
    )
    SELECT paper_type, paper_size, color_mode, copies, page_count, page_range, side_mode
    FROM printed
    WHERE day IN (
        SELECT DISTINCT day
        FROM printed
        WHERE day <= (now() AT TIME ZONE 'Asia/Manila')::date
        ORDER BY day DESC
        LIMIT 7
    )
    ORDER BY paper_type, paper_size, color_mode
""").bindparams(service_id=None, paper_size=None, paper_type=None, color_mode=None)

def get_paper_usage_report(filters=None):
    """Summarize paper usage for the seven most recent matching completion dates."""
    tickets = db.session.execute(PRINTED_REQUESTS, filters).mappings().all()
    return summarize_paper_usage(tickets)

AVERAGE_TIMES = text("""
    WITH completed AS (
        SELECT (created_at AT TIME ZONE 'Asia/Manila')::date AS request_day,
               (ready_at AT TIME ZONE 'Asia/Manila')::date AS ready_day,
               ready_at - created_at AS waiting_time,
               CASE WHEN ready_at >= printing_at
                    THEN ready_at - printing_at END AS printing_time
        FROM tickets
        WHERE status IN ('ready', 'done') AND ready_at IS NOT NULL
    )
    SELECT (now() AT TIME ZONE 'Asia/Manila')::date AS today,
           AVG(waiting_time) AS waiting_overall,
           AVG(printing_time) AS printing_overall,
           AVG(waiting_time) FILTER (
               WHERE request_day = (now() AT TIME ZONE 'Asia/Manila')::date
           ) AS waiting_today,
           AVG(printing_time) FILTER (
               WHERE ready_day = (now() AT TIME ZONE 'Asia/Manila')::date
           ) AS printing_today
    FROM completed
""")

def get_average_times():
    """Return today's and overall average waiting and printing times."""
    return db.session.execute(AVERAGE_TIMES).mappings().one()