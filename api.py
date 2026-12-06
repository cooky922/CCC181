"""Read-only JSON API for PaprintCo."""

from dataclasses import asdict
import re

from flask import Blueprint, abort, current_app, request
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

from models import db
from queries import (
    get_average_times,
    get_daily_requests_report,
    get_paper_usage_report,
    get_queue_position,
    get_queue_positions,
    get_services,
    get_services_with_ticket_counts,
    get_ticket_detail,
    list_paginated_tickets,
)
from utils import (
    MAX_ID,
    PAPER_USAGE_CHOICES,
    TicketStatus,
    clamp,
    estimate_ticket_printing,
)

api = Blueprint("api", __name__, url_prefix="/api/v1")

# API errors and request arguments
def problem(status, title, errors=None):
    body = {"title": title, "status": status}
    if errors:
        body["errors"] = errors
    return body, status

def is_api_path():
    return request.path == api.url_prefix or request.path.startswith(api.url_prefix + "/")

@api.errorhandler(HTTPException)
@api.errorhandler(RequestEntityTooLarge)
def http_error(error):
    # Keep the original headers, including Allow for a method error.
    response = error.get_response()
    body, _ = problem(response.status_code, error.name)
    response.set_data(current_app.json.dumps(body))
    response.mimetype = "application/json"
    return response

@api.app_errorhandler(404)
@api.app_errorhandler(405)
def routing_error(error):
    return http_error(error) if is_api_path() else error

@api.errorhandler(Exception)
def server_error(error):
    current_app.logger.exception("Unexpected API error", exc_info=error)
    db.session.rollback()
    return problem(500, "Something went wrong.")

def integer_arg(name, errors, default=None, *, bounds=None):
    value = request.args.get(name)
    if value is None:
        return default
    try:
        if re.fullmatch(r"[+-]?[0-9]+", value) is None:
            raise ValueError
        number = int(value)
    except ValueError:
        errors[name] = "Enter an integer."
        return None
    if bounds and not bounds[0] <= number <= bounds[1]:
        errors[name] = f"Enter an integer from {bounds[0]} to {bounds[1]}."
        return None
    return number

# Serializers
def iso_timestamp(value):
    return value.isoformat() if value is not None else None

def duration_seconds(value):
    return value.total_seconds() if value is not None else None

def service_json(service):
    data = {"id": service.id, "name": service.name, "active": service.active}
    if "ticket_count" in service:
        data["ticket_count"] = service.ticket_count
    return data

def ticket_json(ticket, queue_position=(None, None)):
    position, in_line = queue_position
    estimate = estimate_ticket_printing(ticket)
    return {
        "id": ticket.id,
        "user_id": ticket.user_id,
        "name": ticket.requester_name,
        "service_id": ticket.service_id,
        "service": ticket.service_name,
        "file_name": ticket.file_name,
        "color_mode": ticket.color_mode,
        "copies": ticket.copies,
        "page_count": ticket.page_count,
        "page_range": ticket.page_range,
        "paper_type": ticket.paper_type,
        "paper_size": ticket.paper_size,
        "side_mode": ticket.side_mode,
        "notes": ticket.notes,
        "status": ticket.status,
        "position": position,
        "in_line": in_line,
        "created_at": iso_timestamp(ticket.created_at),
        "printing_at": iso_timestamp(ticket.printing_at),
        "ready_at": iso_timestamp(ticket.ready_at),
        "finished_at": iso_timestamp(ticket.finished_at),
        "printing_estimate": asdict(estimate) if estimate is not None else None,
    }

# Service and ticket routes
@api.get("/services")
def list_services():
    return [service_json(service) for service in get_services(active_only=True)]

@api.get("/services/all")
def list_all_services():
    return [service_json(service) for service in get_services_with_ticket_counts()]

@api.get("/tickets")
def list_tickets():
    errors = {}
    try:
        status = TicketStatus(request.args.get("status", TicketStatus.WAITING.value))
    except ValueError:
        errors["status"] = "Unknown ticket status."
    service_id = integer_arg("service_id", errors, bounds=(1, MAX_ID))
    limit = integer_arg("limit", errors, 20)
    offset = integer_arg("offset", errors, 0)
    if errors:
        return problem(400, "Invalid request.", errors)

    limit = clamp(limit, 1, 100)
    offset = clamp(offset, 0)
    tickets, total = list_paginated_tickets(status.value, service_id, limit, offset)
    positions = get_queue_positions([ticket.id for ticket in tickets if ticket.status == TicketStatus.WAITING])
    return {
        "items": [ticket_json(ticket, positions.get(ticket.id, (None, None))) for ticket in tickets],
        "total": total,
        "limit": limit,
        "offset": offset,
    }

@api.get("/tickets/<int:ticket_id>")
def get_ticket(ticket_id):
    if not 0 < ticket_id <= MAX_ID:
        abort(404)
    ticket = get_ticket_detail(ticket_id)
    if ticket is None:
        abort(404)
    if ticket.status == TicketStatus.WAITING:
        return ticket_json(ticket, get_queue_position(ticket.id))
    return ticket_json(ticket)

# Report routes
@api.get("/reports/daily-requests")
def daily_requests_report():
    report = get_daily_requests_report()
    return {
        "daily": [
            {
                "day": row.day.isoformat(),
                "joined": row.joined,
                "done": row.done,
                "cancelled": row.cancelled,
                "done_pct": float(row.done_pct),
            }
            for row in report.days
        ],
        "overall": report.overall,
        "services_today": [
            {
                "name": row.name,
                "requests": row.requests,
                "avg_wait_seconds": duration_seconds(row.avg_wait),
            }
            for row in report.services_today
        ],
    }

@api.get("/reports/paper-usage")
def paper_usage_report():
    errors = {}
    filters = {"service_id": integer_arg("service_id", errors, bounds=(1, MAX_ID))}
    for name, choices in PAPER_USAGE_CHOICES.items():
        value = request.args.get(name)
        if value is not None and value not in choices:
            errors[name] = "Unknown filter value."
        filters[name] = value
    if errors:
        return problem(400, "Invalid request.", errors)

    groups, totals = get_paper_usage_report(filters)
    return {
        "filters": filters,
        "totals": asdict(totals),
        "breakdown": [
            {
                "paper_type": paper_type,
                "paper_size": paper_size,
                "color_mode": color_mode,
                **asdict(usage),
            }
            for (paper_type, paper_size, color_mode), usage in groups.items()
        ],
    }

@api.get("/reports/average-times")
def average_times_report():
    averages = get_average_times()
    return {
        "today": averages.today.isoformat(),
        "waiting_overall_seconds": duration_seconds(averages.waiting_overall),
        "waiting_today_seconds": duration_seconds(averages.waiting_today),
        "printing_overall_seconds": duration_seconds(averages.printing_overall),
        "printing_today_seconds": duration_seconds(averages.printing_today),
    }