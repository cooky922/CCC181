"""SQL queries for the queue, written with text() and named parameters."""
from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert
from models import Service, Ticket, User, db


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

## Staff queries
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

def get_ticket_list(status=None, service_id=None):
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
    return dict(db.session.execute(WAITING_HEADS, {"service_id": service_id}).all())


def get_ticket_for_update(ticket_id):
    return db.session.scalar(
        db.select(Ticket).where(Ticket.id == ticket_id).with_for_update()
    )


def print_next(service_id=None, expected_ticket_id=None):
    """Start the oldest waiting request, checking the displayed ticket when supplied."""
    session = db.session()
    try:
        if service_id is None:
            service_id = session.scalar(
                db.select(Ticket.service_id).where(Ticket.id == expected_ticket_id)
            )
            if service_id is None:
                return "stale", expected_ticket_id

        # Serialize starts for a service by locking its row before any ticket.
        active = session.scalar(
            db.select(Service.active).where(Service.id == service_id).with_for_update()
        )
        if not active:
            return "unavailable", None

        printing_id = session.scalar(
            db.select(Ticket.id).filter_by(service_id=service_id, status="printing")
        )
        if printing_id is not None:
            return "busy", printing_id

        waiting = (
            db.select(Ticket)
            .filter_by(service_id=service_id, status="waiting")
            .order_by(Ticket.created_at, Ticket.id)
            .limit(1)
        )
        head_id = session.scalar(waiting.with_only_columns(Ticket.id))
        if expected_ticket_id is not None and expected_ticket_id != head_id:
            still_waiting = session.scalar(
                db.select(Ticket.id).filter_by(
                    id=expected_ticket_id, service_id=service_id, status="waiting"
                )
            )
            return ("not_first", head_id) if still_waiting is not None else ("stale", expected_ticket_id)
        if head_id is None:
            return "empty", None

        # Limit SKIP LOCKED to the queue head so a locked ticket cannot be overtaken.
        ticket = session.scalar(waiting.where(Ticket.id == head_id).with_for_update(skip_locked=True))
        if ticket is None:
            return "retry", head_id

        ticket.status = "printing"
        ticket.printing_at = func.now()
        session.commit()
        return "started", head_id
    finally:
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
    SELECT position, in_line
    FROM line
    WHERE id = :ticket_id
""")

def get_queue_position(ticket_id):
    """
    Return (position, in_line) for a waiting ticket.
    Return (None, None) if the ticket is no longer waiting.
    """
    row = db.session.execute(
        POSITION,
        {"ticket_id": ticket_id}
    ).first()

    return (row.position, row.in_line) if row else (None, None)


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


def get_daily_request_summary():
    return db.session.execute(DAILY_SUMMARY).mappings().all()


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


def get_daily_service_report():
    return db.session.execute(SERVICES_TODAY).mappings().all()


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
""").bindparams(service_id=None)


def get_printed_requests(filters):
    return db.session.execute(PRINTED_REQUESTS, filters).mappings().all()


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
    return db.session.execute(AVERAGE_TIMES).mappings().one()