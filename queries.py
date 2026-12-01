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
