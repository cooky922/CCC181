"""JSON API for PaprintCo tickets, services, and reports."""

import base64
from binascii import Error as Base64Error
from dataclasses import asdict
from io import BytesIO
import re

from flask import Blueprint, abort, current_app, request, url_for
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

from models import db
from queries import (
    STATUS_PREDECESSORS,
    change_ticket_status,
    create_service,
    create_ticket,
    delete_service,
    delete_ticket,
    get_average_times,
    get_daily_requests_report,
    get_paginated_tickets,
    get_paper_usage_report,
    get_queue_position,
    get_queue_positions,
    get_service,
    get_services,
    get_services_with_ticket_counts,
    get_ticket_detail,
    print_next,
    update_service,
)
from utils import (
    MAX_ID,
    MAX_PDF_BYTES,
    PAPER_USAGE_CHOICES,
    TicketStatus,
    clamp,
    clean_name,
    estimate_ticket_printing,
    normalize_page_range,
    read_pdf_page_count,
    validate_pdf_filename,
    validate_print_settings,
    validate_service_name,
)

api = Blueprint("api", __name__, url_prefix="/api/v1")

JSON_TICKET_LIMIT = 4 * ((MAX_PDF_BYTES + 2) // 3) + 64 * 1024
SERVICE_UNAVAILABLE = "Choose an available service."
TICKET_FIELDS = {
    "name", "service_id", "file_name", "file_base64", "color_mode", "copies",
    "paper_type", "paper_size", "side_mode", "page_range", "notes",
}
PRINT_CONFLICTS = {
    "busy": "Another request for this service is already printing.",
    "empty": "No one is waiting for this service.",
    "unavailable": "This service is inactive.",
    "stale": "This request is no longer waiting for this service.",
    "not_first": "The oldest waiting request must print first.",
    "retry": "The oldest waiting request is being updated. Try again.",
}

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

def decode_pdf(encoded):
    """Decode the JSON PDF field and enforce the decoded upload limit."""
    if not isinstance(encoded, str) or not encoded:
        raise ValueError("Provide a Base64-encoded PDF.")
    try:
        contents = base64.b64decode(encoded, validate=True)
    except (Base64Error, ValueError) as error:
        raise ValueError("Enter valid Base64-encoded PDF contents.") from error
    if len(contents) > MAX_PDF_BYTES:
        raise RequestEntityTooLarge()
    return BytesIO(contents)

def validate_ticket(data):
    """Validate the request fields and prepare an upload without writing to disk."""
    name = data.get("name")
    name = clean_name(name) if isinstance(name, str) else ""
    service_id = data.get("service_id")
    settings = {
        "color_mode": data.get("color_mode"),
        "copies": data.get("copies"),
        "paper_type": data.get("paper_type"),
        "paper_size": data.get("paper_size"),
        "side_mode": data.get("side_mode", "single"),
    }
    notes = data.get("notes")
    notes = notes.strip() if isinstance(notes, str) else notes
    errors = validate_print_settings(name, **settings, notes="" if notes is None else notes)
    errors.update(dict.fromkeys(data.keys() - TICKET_FIELDS, "Unsupported field."))

    try:
        label = validate_pdf_filename(data.get("file_name"), joining=True)
    except ValueError as error:
        errors["file_name"] = str(error)
        label = None

    stream = None
    page_count = None
    try:
        stream = decode_pdf(data.get("file_base64"))
        page_count = read_pdf_page_count(stream)
    except ValueError as error:
        errors["file_base64"] = str(error)

    page_range = data.get("page_range", "")
    normalized_range = None
    if not isinstance(page_range, str):
        errors["page_range"] = "Enter a page range or leave it blank for all pages."
    else:
        try:
            normalized_range = normalize_page_range(page_range, page_count)
        except ValueError as error:
            errors["page_range"] = str(error)

    service = get_service(service_id) if type(service_id) is int and 1 <= service_id <= MAX_ID else None
    if service is None or not service.active:
        errors["service_id"] = SERVICE_UNAVAILABLE
    if errors:
        if stream is not None:
            stream.close()
        return None, errors

    settings.update(file_name=label, page_count=page_count, page_range=normalized_range, notes=notes or None)
    return {
        "name": name,
        "service_id": service_id,
        "settings": settings,
        "upload": FileStorage(stream=stream, filename=label),
    }, errors

def validate_service(data, *, partial=False):
    """Validate a new service or the fields supplied for a partial update."""
    fields = {"name", "active"}
    errors = dict.fromkeys(data.keys() - fields, "Unsupported field.")
    changes = {}
    if not partial or "name" in data:
        try:
            changes["name"] = validate_service_name(data.get("name"))
        except ValueError as error:
            errors["name"] = str(error)
    if "active" in data:
        if type(data["active"]) is bool:
            changes["active"] = data["active"]
        else:
            errors["active"] = "Enter true or false."
    if partial and not data:
        errors["body"] = "Provide a name or active status."
    return changes, errors

# Serializers
def iso_timestamp(value):
    return value.isoformat() if value is not None else None

def duration_seconds(value):
    return value.total_seconds() if value is not None else None

def service_json(service):
    data = {"id": service.id, "name": service.name, "active": service.active}
    count = getattr(service, "ticket_count", None)
    if count is not None:
        data["ticket_count"] = count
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

def ticket_response(ticket_id):
    """Serialize the current ticket with its queue position if waiting."""
    if not 0 < ticket_id <= MAX_ID:
        abort(404)
    ticket = get_ticket_detail(ticket_id)
    if ticket is None:
        abort(404)
    if ticket.status == TicketStatus.WAITING:
        return ticket_json(ticket, get_queue_position(ticket.id))
    return ticket_json(ticket)

def print_response(outcome, ticket_id):
    """Return the ticket that started or explain the queue conflict."""
    if outcome == "started":
        return ticket_response(ticket_id)
    if outcome in {"missing_ticket", "missing_service"}:
        abort(404)
    return problem(409, PRINT_CONFLICTS[outcome])

# Service routes
@api.get("/services")
def list_services():
    return [service_json(service) for service in get_services(active_only=True)]

@api.get("/services/all")
def list_all_services():
    return [service_json(service) for service in get_services_with_ticket_counts()]

@api.post("/services")
def add_service():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return problem(400, "Body must be a JSON object.")
    changes, errors = validate_service(data)
    if errors:
        return problem(422, "Invalid service.", errors)
    outcome, service = create_service(**changes)
    if outcome == "duplicate":
        return problem(409, "A service with this name already exists.")
    return service_json(service), 201

@api.patch("/services/<int:service_id>")
def edit_service(service_id):
    if not 0 < service_id <= MAX_ID or get_service(service_id) is None:
        abort(404)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return problem(422, "Invalid change.", {"body": "Provide a JSON object."})
    changes, errors = validate_service(data, partial=True)
    if errors:
        return problem(422, "Invalid change.", errors)
    outcome, service = update_service(service_id, changes)
    if outcome == "missing":
        abort(404)
    if outcome == "duplicate":
        return problem(409, "A service with this name already exists.")
    return service_json(service)

@api.delete("/services/<int:service_id>")
def remove_service(service_id):
    if not 0 < service_id <= MAX_ID:
        abort(404)
    outcome, _ = delete_service(service_id)
    if outcome == "missing":
        abort(404)
    if outcome == "has_tickets":
        return problem(409, "This service has tickets and cannot be deleted. Deactivate it instead.")
    return "", 204

@api.post("/services/<int:service_id>/print-next")
def print_next_ticket(service_id):
    if not 0 < service_id <= MAX_ID:
        abort(404)
    return print_response(*print_next(service_id=service_id))

# Ticket routes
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
    tickets, total = get_paginated_tickets(status.value, service_id, limit, offset)
    positions = get_queue_positions([ticket.id for ticket in tickets if ticket.status == TicketStatus.WAITING])
    return {
        "items": [ticket_json(ticket, positions.get(ticket.id, (None, None))) for ticket in tickets],
        "total": total,
        "limit": limit,
        "offset": offset,
    }

@api.get("/tickets/<int:ticket_id>")
def get_ticket(ticket_id):
    return ticket_response(ticket_id)

@api.post("/tickets")
def add_ticket():
    request.max_content_length = JSON_TICKET_LIMIT
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return problem(400, "Body must be a JSON object.")
    submission, errors = validate_ticket(data)
    if errors:
        return problem(422, "Invalid ticket.", errors)
    try:
        ticket_id = create_ticket(**submission)
    finally:
        submission["upload"].close()
    if ticket_id is None:
        return problem(422, "Invalid ticket.", {"service_id": SERVICE_UNAVAILABLE})
    return ticket_response(ticket_id), 201, {"Location": url_for("api.get_ticket", ticket_id=ticket_id)}

@api.patch("/tickets/<int:ticket_id>")
def update_ticket(ticket_id):
    if not 0 < ticket_id <= MAX_ID or get_ticket_detail(ticket_id) is None:
        abort(404)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "status" not in data:
        return problem(422, "Invalid change.", {"status": "Required."})
    value = data["status"]
    try:
        target = TicketStatus(value) if isinstance(value, str) else None
    except ValueError:
        target = None
    if target is None:
        statuses = ", ".join(status.value for status in TicketStatus)
        return problem(422, "Invalid change.", {"status": f"Choose one of: {statuses}."})

    if target is TicketStatus.PRINTING:
        return print_response(*print_next(expected_ticket_id=ticket_id))
    if target not in STATUS_PREDECESSORS:
        return problem(409, "A ticket cannot be changed back to waiting.")

    outcome = change_ticket_status(ticket_id, target)
    if outcome == "missing":
        abort(404)
    if outcome == "invalid":
        return problem(409, f"Only a {STATUS_PREDECESSORS[target].value} request can be marked {target.value}.")
    return ticket_response(ticket_id)

@api.delete("/tickets/<int:ticket_id>")
def remove_ticket(ticket_id):
    if not 0 < ticket_id <= MAX_ID or delete_ticket(ticket_id) == "missing":
        abort(404)
    return "", 204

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