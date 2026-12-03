"""SQL queries for the queue, written with text() and named parameters."""
from sqlalchemy import text
from models import db, Ticket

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
           u.first_name AS requester_first_name,
           u.last_name  AS requester_last_name,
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

def get_first_waiting_ticket():
    """The first request in the waiting queue, or None."""
    return db.session.scalar(
        db.select(Ticket)
        .where(Ticket.status == "waiting")
        .order_by(Ticket.created_at, Ticket.id)
        .limit(1)
    )

def get_printing_ticket():
    """The one request being printed right now, or None."""
    return db.session.scalar(db.select(Ticket).where(Ticket.status == "printing"))

def get_printing_ticket_details():
    """Return the joined printing ticket details expected by staff.html."""
    result = db.session.execute(
        STAFF_TICKET_LIST,
        {
            "status": "printing",
            "service_id": None,
        },
    )
    return result.mappings().first()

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
