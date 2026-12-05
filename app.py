"""Flask application for the PaprintCo printing queue."""

import os

from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_migrate import Migrate
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DataError, IntegrityError
from werkzeug.exceptions import RequestEntityTooLarge

from models import Service, Ticket, db
from queries import (
    get_average_times,
    get_daily_request_summary,
    get_daily_service_report,
    get_or_create_user,
    get_printed_requests,
    get_queue_position,
    get_ticket_counts_by_status,
    get_ticket_for_update,
    get_ticket_list,
    get_waiting_heads,
    print_next,
)
from utils import (
    CHIP_STYLE,
    COLOR_MODES,
    DOUBLE_SIDED_PAPER_TYPES,
    MAX_ID,
    PAPER_SIZES,
    PAPER_TYPES,
    SIDE_MODES,
    STAFF_FILTERS,
    STATUS_TEMPLATE_CONTEXT,
    UPLOAD_DIR,
    calculate_print_estimate,
    chosen_filter,
    clean_name,
    clock,
    count_saved_pdf_pages,
    delete_pdf,
    describe_ticket,
    estimate_ticket_printing,
    local_time,
    normalize_page_range,
    read_pdf_page_count,
    report_duration,
    save_pdf,
    saved_pdf,
    summarize_paper_usage,
    validate_pdf_upload,
)


# Application configuration
load_dotenv()
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(__name__)
app.secret_key = "dev-only-change-me"  # Week 11 moves this into an environment variable
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # Max of 16 MB per upload
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ["DATABASE_URL"]
app.config["SQLALCHEMY_ECHO"] = os.environ.get("SQLALCHEMY_ECHO") == "1"

db.init_app(app)
migrate = Migrate(app, db)

# Template filters and context
app.add_template_filter(estimate_ticket_printing, "print_estimate")
app.add_template_filter(local_time, "local")
app.add_template_filter(report_duration, "duration")

@app.context_processor
def inject_status_words():
    return STATUS_TEMPLATE_CONTEXT

# Request helpers
def all_services():
    return db.session.scalars(db.select(Service).order_by(Service.name)).all()

def active_services():
    stmt = db.select(Service).filter_by(active=True).order_by(Service.name)
    return db.session.scalars(stmt).all()

def form_context(form, errors, pending=None):
    return dict(
        form=form,
        errors=errors,
        services=active_services(),
        pending=pending,
        color_modes=COLOR_MODES,
        paper_types=PAPER_TYPES,
        paper_sizes=PAPER_SIZES,
        side_modes=SIDE_MODES,
        double_sided_paper_types=DOUBLE_SIDED_PAPER_TYPES,
    )

def back_to_dashboard():
    return redirect(url_for(
        "staff_dashboard",
        status=chosen_filter(request.form.get("view")),
        service_id=request.form.get("selected_service_id", type=int),
    ))

def start_printing(service_id=None, ticket_id=None):
    if service_id is not None and not 0 < service_id <= MAX_ID:
        flash("Choose an available service.", "warning")
        return
    if ticket_id is not None and not 0 < ticket_id <= MAX_ID:
        flash("That request is no longer waiting. Check the queue and try again.", "warning")
        return

    try:
        outcome, number = print_next(service_id=service_id, expected_ticket_id=ticket_id)
    except IntegrityError as error:
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) != "uq_tickets_one_printing":
            raise
        flash("Another request for this service is already printing.", "warning")
        return

    messages = {
        "started": (f"Ticket #{number} is now printing.", "info"),
        "busy": (f"Ticket #{number} is still printing. Mark it as ready first.", "warning"),
        "empty": ("No one is waiting for that service.", "info"),
        "unavailable": ("That service is unavailable.", "warning"),
        "stale": (f"Ticket #{number} is no longer waiting for this service. Check the queue.", "warning"),
        "not_first": (f"First come, first served. Ticket #{number} goes first.", "warning"),
        "retry": (f"Ticket #{number} is being updated. Check the queue and try again.", "warning"),
    }
    flash(*messages[outcome])

# Home and join routes
@app.route("/")
def index():
    return render_template("index.html")

@app.get("/join")
def join_form():
    return render_template("join.html", **form_context({}, {}))

@app.post("/join")
def join():
    form = request.form
    name = clean_name(form.get("name", ""))
    service_id = form.get("service_id", type=int)
    service = db.session.get(Service, service_id) if service_id and 0 < service_id <= MAX_ID else None
    color_mode = form.get("color_mode", "")
    copies = form.get("copies", type=int)
    paper_type = form.get("paper_type", "")
    paper_size = form.get("paper_size", "")
    page_range = form.get("page_range", "").strip()
    side_mode = form.get("side_mode", "single")
    notes = form.get("notes", "").strip()
    upload = request.files.get("file")
    kept_name = saved_pdf(form.get("pending_file", ""))
    stored_name = kept_name
    file_label = form.get("pending_label", "")[:120] if kept_name else ""

    errors = {}
    if not name:
        errors["name"] = "Enter your full name."
    elif len(name) > 150:
        errors["name"] = "Keep your full name to 150 characters or fewer."
    if not active_services():
        errors["service_id"] = "No service is active right now. Please try again later."
    elif service is None:
        errors["service_id"] = "Choose a service."
    elif not service.active:
        errors["service_id"] = "That service is not available anymore. Choose another one."

    # Check whether the user selected a NEW file.
    # An empty filename means no new file was selected.
    has_new_upload = upload is not None and bool(upload.filename)

    if has_new_upload:
        try:
            validate_pdf_upload(upload, joining=True)
        except ValueError as error:
            errors["file"] = str(error)
        else:
            # Keep a valid PDF available if another field has an error.
            stored_name, file_label = save_pdf(upload, replaces=kept_name)

    elif not kept_name:
        # No new file was selected and no previously uploaded PDF exists.
        errors["file"] = "Attach the PDF you want to be printed."

    page_count = None
    if stored_name:
        try:
            page_count = count_saved_pdf_pages(stored_name)
        except (OSError, ValueError) as exception:
            errors["file"] = str(exception) or "We could not read this PDF."

    try:
        normalized_page_range = normalize_page_range(page_range, page_count)
    except ValueError as exception:
        errors["page_range"] = str(exception)
        normalized_page_range = None

    if color_mode not in COLOR_MODES:
        errors["color_mode"] = "Choose Grayscale or Colored."
    if copies is None or not 1 <= copies <= 100:
        errors["copies"] = "Enter a number of copies from 1 to 100."
    if paper_type not in PAPER_TYPES:
        errors["paper_type"] = "Choose a paper type."
    if paper_size not in PAPER_SIZES:
        errors["paper_size"] = "Choose a paper size."
    if side_mode not in {value for value, _label in SIDE_MODES}:
        errors["side_mode"] = "Choose single-sided or double-sided printing."
    elif side_mode == "double" and paper_type not in DOUBLE_SIDED_PAPER_TYPES:
        errors["side_mode"] = (
            f"{paper_type or 'This paper type'} does not support double-sided printing. "
            "Choose single-sided printing instead."
        )
    if len(notes) > 300:
        errors["notes"] = "Keep additional instructions under 300 characters."

    pending = {"file": stored_name, "label": file_label, "page_count": page_count} if stored_name else None

    if errors:
        if active_services():
            flash("Please fix the highlighted fields.", "danger")
        else:
            flash("No service is available right now. Come back later.", "danger")
        return render_template("join.html", **form_context(form, errors, pending)), 400

    try:
        ticket = Ticket(
            user=get_or_create_user(name),
            service=service,
            file_name=file_label,
            stored_name=stored_name,
            color_mode=color_mode,
            copies=copies,
            page_count=page_count,
            paper_type=paper_type,
            paper_size=paper_size,
            page_range=normalized_page_range,
            side_mode=side_mode,
            notes=notes or None,
        )
        db.session.add(ticket)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("Something went wrong saving your request. Please try again.", "danger")
        return render_template("join.html", **form_context(form, {}, pending)), 409

    flash(f"Request submitted. Your ticket is #{ticket.id}.", "success")
    return redirect(url_for("ticket", ticket_id=ticket.id))

@app.get("/services.json")
def services_json():
    """The services people can choose right now. The join page asks for this every 10 seconds."""
    return jsonify([{"id": s.id, "name": s.name} for s in active_services()])

@app.get("/join/pdf/pending-upload/<name>")
def pending_upload(name):
    """Return a previously saved PDF so the browser can display it in the file input."""
    stored_name = saved_pdf(name)

    if stored_name is None:
        abort(404)

    response = send_from_directory(
        UPLOAD_DIR,
        stored_name,
        mimetype="application/pdf",
        as_attachment=False
    )

    response.headers["Cache-Control"] = "no-store"
    return response

@app.post("/join/pdf/page-count")
def pdf_page_count_preview():
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return jsonify(error="Choose a PDF file first."), 400
    try:
        validate_pdf_upload(upload)
        count = read_pdf_page_count(upload.stream)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400

    return jsonify(page_count=count)

@app.post("/join/printing-estimate")
def printing_estimate_preview():
    settings = request.get_json(silent=True)
    if not isinstance(settings, dict):
        return jsonify(error="Provide printing settings."), 400

    page_count = settings.get("page_count")
    if type(page_count) is not int or not 1 <= page_count <= MAX_ID:
        return jsonify(error="Upload a readable PDF to estimate printing."), 400
    page_range = settings.get("page_range", "")
    if not isinstance(page_range, str):
        return jsonify(error="Enter a page range or leave it blank for all pages."), 400
    try:
        estimate = calculate_print_estimate(
            page_count, page_range, settings.get("copies"), settings.get("side_mode")
        )
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(pages_per_copy=estimate.pages_per_copy, total_sheets=estimate.total_sheets)

# Requester ticket routes
@app.get("/queue/<int:ticket_id>")
def ticket(ticket_id):
    t = db.get_or_404(Ticket, ticket_id)
    position, in_line = get_queue_position(t.id)
    return render_template("ticket.html",
                           ticket=t,
                           service=t.service,
                           info=describe_ticket(t, position, in_line),
                           name=t.user.name,
                           updated=clock())

@app.get("/queue/<int:ticket_id>/status.json")
def ticket_status(ticket_id):
    t = db.get_or_404(Ticket, ticket_id)
    position, in_line = get_queue_position(t.id)
    return jsonify({**describe_ticket(t, position, in_line), "updated": clock()})

@app.post("/queue/<int:ticket_id>/leave")
def leave(ticket_id):
    t = get_ticket_for_update(ticket_id)
    if t is None:
        abort(404)
    if t.status != "waiting":
        db.session.rollback()
        flash("Only a request that is still waiting can be cancelled.", "warning")
        return redirect(url_for("ticket", ticket_id=ticket_id))
    t.status = "cancelled"  # soft delete: the row stays for reports
    t.finished_at = func.statement_timestamp()
    delete_pdf(t)
    db.session.commit()
    flash(f"Request #{ticket_id} was cancelled. You can send a new request anytime.", "info")
    return redirect(url_for("index"))

# Staff queue and reports routes
@app.get("/staff")
def staff_dashboard():
    view = chosen_filter(request.args.get("status"))
    services = {service.id: service for service in all_services()}
    service_id = request.args.get("service_id", type=int)
    if service_id not in services:
        service_id = None
    rows = get_ticket_list(status=None if view == "all" else view, service_id=service_id)
    counts = get_ticket_counts_by_status(service_id)
    printing = {
        ticket.service_id: ticket for ticket in get_ticket_list("printing", service_id)
    }
    return render_template(
        "staff.html",
        printing=printing,
        rows=rows,
        chip_style=CHIP_STYLE,
        filters=STAFF_FILTERS.items(),
        view=view,
        view_label=STAFF_FILTERS[view],
        waiting_heads=get_waiting_heads(service_id),
        c=counts,
        services=services,
        selected=service_id,
    )

@app.get("/staff/reports")
def staff_reports():
    filter_options = (
        ("service_id", "Service", {service.id: service.name for service in all_services()}),
        ("paper_size", "Paper size", {size: size for size in PAPER_SIZES}),
        ("paper_type", "Paper type", {paper_type: paper_type for paper_type in PAPER_TYPES}),
        ("color_mode", "Color mode", {color: color for color in COLOR_MODES}),
    )
    selected_filters = {}
    for name, _label, options in filter_options:
        value = request.args.get(name, type=int if name == "service_id" else str)
        selected_filters[name] = value if value in options else None

    days = get_daily_request_summary()
    paper, paper_totals = summarize_paper_usage(get_printed_requests(selected_filters))

    joined = sum(day.joined for day in days)
    done = sum(day.done for day in days)
    return render_template(
        "reports.html",
        days=days,
        joined=joined,
        done=done,
        cancelled=sum(day.cancelled for day in days),
        done_pct=100 * done / joined if joined else None,
        services=get_daily_service_report(),
        filter_options=filter_options,
        selected_filters=selected_filters,
        paper=paper,
        paper_totals=paper_totals,
        average_times=get_average_times(),
    )

@app.post("/staff/call-next")
def staff_call_next():
    service_id = request.form.get("service_id", type=int)
    if service_id is None:
        flash("Choose a service to print next.", "warning")
    else:
        start_printing(service_id=service_id, ticket_id=request.form.get("ticket_id", type=int))
    return back_to_dashboard()

@app.post("/staff/tickets/<int:ticket_id>/<action>")
def staff_action(ticket_id, action):
    # Data-changing actions use POST, and the server re-checks every rule.
    if action not in ("start", "ready", "done", "cancel"):
        abort(404)
    if action == "start":
        start_printing(ticket_id=ticket_id)
        return back_to_dashboard()

    t = get_ticket_for_update(ticket_id)
    if t is None:
        abort(404)
    status = t.status

    if action == "ready":
        if status != "printing":
            db.session.rollback()
            flash("Only the request that is printing can be marked ready.", "warning")
        else:
            t.status = "ready"
            t.ready_at = func.statement_timestamp()
            db.session.commit()
            flash(f"Ticket #{ticket_id} is ready for pickup.", "success")
    elif action == "done":
        if status != "ready":
            db.session.rollback()
            flash("Only a ready request can be marked done.", "warning")
        else:
            t.status = "done"
            t.finished_at = func.statement_timestamp()
            delete_pdf(t)
            db.session.commit()
            flash(f"Ticket #{ticket_id} is done.", "success")
    else:  # cancel
        if status != "waiting":
            db.session.rollback()
            flash("Only a waiting request can be cancelled.", "warning")
        else:
            t.status = "cancelled"
            t.finished_at = func.statement_timestamp()
            delete_pdf(t)
            db.session.commit()
            flash(f"Ticket #{ticket_id} was cancelled.", "info")
    return back_to_dashboard()

@app.post("/staff/tickets/<int:ticket_id>/delete")
def delete_ticket(ticket_id):
    """Hard delete: the PDF goes first, then the ticket row. The user row stays."""
    t = get_ticket_for_update(ticket_id)
    if t is None:
        abort(404)
    expected_status = request.form.get("expected_status")
    if expected_status is not None and t.status != expected_status:
        db.session.rollback()
        flash("This request's status changed. Check its details before deleting it.", "warning")
        return back_to_dashboard()
    delete_pdf(t)
    db.session.delete(t)
    db.session.commit()
    flash(f"Ticket #{ticket_id} was deleted.", "warning")
    return back_to_dashboard()

@app.get("/staff/tickets/<int:ticket_id>/file")
def staff_file(ticket_id):
    t = db.get_or_404(Ticket, ticket_id)
    if not saved_pdf(t.stored_name):
        abort(404)
    return send_from_directory(UPLOAD_DIR,
                               t.stored_name,
                               as_attachment=True,
                               download_name=t.file_name)

# Staff service management routes
@app.get("/staff/services")
def services_list():
    return render_template("services.html", services=all_services())

@app.post("/staff/services")
def service_create():
    name = clean_name(request.form.get("name", ""))
    if not name or len(name) > 100:
        flash("Enter a service name (up to 100 characters).", "danger")
        return redirect(url_for("services_list"))
    db.session.add(Service(name=name))
    try:
        db.session.commit()
        flash(f"Service \"{name}\" added.", "success")
    except IntegrityError:
        db.session.rollback()
        flash(f"A service named \"{name}\" already exists.", "danger")
    return redirect(url_for("services_list"))

@app.post("/staff/services/<int:service_id>/edit")
def service_edit(service_id):
    s = db.get_or_404(Service, service_id)
    name = clean_name(request.form.get("name", ""))
    if not name or len(name) > 100:
        flash("Enter a service name (up to 100 characters).", "danger")
        return redirect(url_for("services_list"))
    s.name = name
    s.active = request.form.get("active") == "on"  # an unticked box is not sent at all
    try:
        db.session.commit()
        flash(f"Service \"{name}\" updated.", "success")
    except IntegrityError:
        db.session.rollback()
        flash(f"A service named \"{name}\" already exists.", "danger")
    return redirect(url_for("services_list"))

@app.post("/staff/services/<int:service_id>/delete")
def service_delete(service_id):
    s = db.get_or_404(Service, service_id)
    name = s.name
    if s.tickets:
        flash(f"\"{name}\" has tickets, so it cannot be deleted. Turn it off instead.", "danger")
        return redirect(url_for("services_list"))
    db.session.delete(s)
    db.session.commit()
    flash(f"Service \"{name}\" deleted.", "warning")
    return redirect(url_for("services_list"))

# Error handlers
@app.errorhandler(RequestEntityTooLarge)
def too_large(_err):
    flash("That file is too large. The limit is 16 MB.", "danger")
    return render_template("join.html", **form_context({}, {"file": "Choose a PDF under 16 MB."})), 413

@app.errorhandler(DataError)
def value_out_of_range(_err):
    """A number too big for an integer column (for example /queue/99999999999) is just a missing page."""
    db.session.rollback()
    return render_template("404.html"), 404

@app.errorhandler(404)
def page_not_found(error):
    return render_template("404.html"), 404

# CLI commands
@app.cli.command("seed")
def seed():
    """Add the starting services if they are not there yet."""
    starting_services = [
        {"name": "Printing"},
        {"name": "Rush Printing"},
        {"name": "Deferred Printing"},
    ]
    statement = insert(Service).values(starting_services)
    db.session.execute(statement.on_conflict_do_nothing(index_elements=[Service.name]))
    db.session.commit()
    print("Services are ready.")

if __name__ == "__main__":
    app.run(debug=True)
