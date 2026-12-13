from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
import logging
import os
import re
import uuid

from pypdf import PdfReader
from werkzeug.utils import secure_filename

# Paths and validation limits
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
SAVED_PDF = re.compile(r"^[0-9a-f]{32}\.pdf$")
MAX_ID = 2147483647  # PostgreSQL's largest signed integer
MAX_PDF_BYTES = 16 * 1024 * 1024
PAGE_RANGE_MAX_LENGTH = 150
PAGE_RANGE_PATTERN = re.compile(
    r"^[1-9][0-9]*(?:\s*-\s*[1-9][0-9]*)?(?:\s*,\s*[1-9][0-9]*(?:\s*-\s*[1-9][0-9]*)?)*$"
)
PH_TIME = timezone(timedelta(hours=8))  # Philippine time has no daylight saving

# Print settings
COLOR_MODES = ["Grayscale", "Colored"]
PAPER_TYPES = ["Bond Paper", "Photo Paper", "Sticker Paper", "Vellum Paper", "Cardstock"]
PAPER_SIZES = ["Short", "A4", "Long"]
DOUBLE_SIDED_PAPER_TYPES = {"Bond Paper", "Cardstock", "Vellum Paper"}
PAPER_USAGE_CHOICES = {
    "paper_size": PAPER_SIZES,
    "paper_type": PAPER_TYPES,
    "color_mode": COLOR_MODES,
}
SIDE_MODES = [
    ("single", "Single-sided"),
    ("double", "Double-sided (back-to-back)"),
]
SIDE_MODE_VALUES = frozenset(value for value, _ in SIDE_MODES)

# Ticket display and staff filters
class TicketStatus(StrEnum):
    WAITING = ("waiting", "Waiting", "warning", "Your place in the queue is being updated.")
    PRINTING = ("printing", "Printing", "primary", "Your request is being printed.")
    READY = ("ready", "Ready for pickup", "success", "Ready! Please pick it up at the printing station.")
    DONE = ("done", "Done", "dark", "Completed. Thank you!")
    CANCELLED = ("cancelled", "Cancelled", "danger", "This request was cancelled.")

    def __new__(cls, value, label, theme, message):
        """Attach display metadata to a status with a stable string value."""
        status = str.__new__(cls, value)
        status._value_ = value
        status.label = label
        status.badge = f"text-bg-{theme}"
        status.color = f"text-{theme}-emphasis"
        status.message = message
        return status

STATUS_TEMPLATE_CONTEXT = {
    "STATUS_LABELS": {status.value: status.label for status in TicketStatus},
    "STATUS_BADGE": {status.value: status.badge for status in TicketStatus},
    "STATUS_COLOR": {status.value: status.color for status in TicketStatus},
}

STAFF_FILTERS = {
    TicketStatus.WAITING.value: TicketStatus.WAITING.label,
    TicketStatus.READY.value: "Ready",
    TicketStatus.DONE.value: TicketStatus.DONE.label,
    TicketStatus.CANCELLED.value: TicketStatus.CANCELLED.label,
    "all": "All requests",
}
CHIP_STYLE = {status: f"chip-{status}" for status in STAFF_FILTERS}

def clamp(value: int, lower: int, upper: int | None = None) -> int:
    """Keep an integer at or above lower and, when supplied, at or below upper."""
    bounded = max(value, lower)
    return min(bounded, upper) if upper is not None else bounded

def chosen_filter(value):
    """Use Waiting when the requested dashboard filter is missing or invalid."""
    return value if value in STAFF_FILTERS else TicketStatus.WAITING.value

def describe_ticket(ticket, position=None, in_line=None):
    """Build the status information shown on the requester's My Place page."""
    status = TicketStatus(ticket.status)
    message = status.message
    if status is TicketStatus.WAITING:
        if position == 1:
            message = "You're next!"
        elif position is not None and in_line is not None:
            message = f"You are number {position} of {in_line} in line"

    return {
        "status": status.value,
        "label": status.label,
        "badge": status.badge,
        "color": status.color,
        "position": position,
        "in_line": in_line,
        "message": message,
    }

def clean_name(name: str | None) -> str:
    """Trim and collapse Unicode whitespace while preserving capitalization."""
    return " ".join(name.split()) if name else ""

def valid_text(value):
    """Check that text can be stored in a PostgreSQL UTF-8 column."""
    if not isinstance(value, str) or "\0" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True

def validate_service_name(value):
    """Normalize a service name and enforce its database length limit."""
    name = clean_name(value) if valid_text(value) else ""
    if not name or len(name) > 100:
        raise ValueError("Enter a service name (up to 100 characters).")
    return name

def validate_print_settings(name, color_mode, copies, paper_type, paper_size, side_mode, notes):
    """Collect validation errors shared by the Join form and ticket API."""
    errors = {}
    if not name or not valid_text(name):
        errors["name"] = "Enter your full name."
    elif len(name) > 150:
        errors["name"] = "Keep your full name to 150 characters or fewer."
    if color_mode not in COLOR_MODES:
        errors["color_mode"] = "Choose Grayscale or Colored."
    if type(copies) is not int or not 1 <= copies <= 100:
        errors["copies"] = "Enter a number of copies from 1 to 100."
    if paper_type not in PAPER_TYPES:
        errors["paper_type"] = "Choose a paper type."
    if paper_size not in PAPER_SIZES:
        errors["paper_size"] = "Choose a paper size."
    if not isinstance(side_mode, str) or side_mode not in SIDE_MODE_VALUES:
        errors["side_mode"] = "Choose single-sided or double-sided printing."
    elif side_mode == "double" and (
        not isinstance(paper_type, str) or paper_type not in DOUBLE_SIDED_PAPER_TYPES
    ):
        paper = paper_type if isinstance(paper_type, str) and paper_type else "This paper type"
        errors["side_mode"] = (
            f"{paper} does not support double-sided printing. "
            "Choose single-sided printing instead."
        )
    if not valid_text(notes):
        errors["notes"] = "Enter additional instructions as text."
    elif len(notes) > 300:
        errors["notes"] = "Keep additional instructions under 300 characters."
    return errors

# Time and date formatting
def clock():
    """Format the current server time for a ticket refresh label."""
    return datetime.now().strftime("%I:%M %p").lstrip("0")

def local_time(value):
    """Show a database time in Philippine time, e.g. Nov 16, 08:01 AM."""
    return value.astimezone(PH_TIME).strftime("%b %d, %I:%M %p") if value else ""

def report_duration(value):
    """Format a report interval as minutes and seconds."""
    if value is None:
        return "—"
    minutes, seconds = divmod(round(value.total_seconds()), 60)
    return f"{minutes} min {seconds:02d} sec" if minutes else f"{seconds} sec"

# PDF validation and storage
def validate_pdf_filename(filename, *, joining=False):
    """Validate the extension and return the sanitized PDF label."""
    if not isinstance(filename, str) or not filename.lower().endswith(".pdf"):
        message = "Only PDF files are accepted."
        if joining:
            message += " Save or export your file as a PDF first."
        raise ValueError(message)
    label = secure_filename(filename) or "document.pdf"
    if joining and len(label) > 255:
        raise ValueError("That file name is too long. Rename it to under 255 characters.")
    return label

def inspect_pdf_upload(upload, *, joining=False):
    """Return the sanitized filename and page count of a validated upload."""
    return validate_pdf_filename(upload.filename, joining=joining), read_pdf_page_count(upload.stream)

def read_pdf_page_count(stream):
    """Check the PDF header, count readable pages, and rewind the stream."""
    stream.seek(0)
    try:
        if stream.read(5) != b"%PDF-":
            raise ValueError("That file does not look like a valid PDF.")
        stream.seek(0)
        try:
            reader = PdfReader(stream, strict=False)
            locked = reader.is_encrypted and not reader.decrypt("")
            count = 0 if locked else len(reader.pages)
        except Exception as exc:
            raise ValueError(
                "We could not read this PDF. Please export it again as a valid, unlocked PDF."
            ) from exc
        if locked:
            raise ValueError("Password-protected PDFs are not supported. Upload an unlocked PDF.")
        if count < 1:
            raise ValueError("The uploaded PDF must contain at least one page.")
        return count
    finally:
        stream.seek(0)

def saved_pdf(name):
    """Return the name of a safe, previously saved PDF still on disk."""
    if SAVED_PDF.fullmatch(name or "") and os.path.isfile(os.path.join(UPLOAD_DIR, name)):
        return name
    return None

def count_saved_pdf_pages(stored_name):
    """Read the page count when a previously uploaded file is reused."""
    with open(os.path.join(UPLOAD_DIR, stored_name), "rb") as pdf_file:
        return read_pdf_page_count(pdf_file)

def _remove_saved_pdf(stored_name):
    """Remove a stored PDF and tolerate a file that is already absent."""
    path = os.path.join(UPLOAD_DIR, stored_name)
    try:
        os.remove(path)
    except FileNotFoundError:
        pass

def save_pdf(upload, *, replaces=None):
    """Save a validated upload and replace its previous pending PDF, if any."""
    upload.stream.seek(0)
    stored_name = f"{uuid.uuid4().hex}.pdf"
    try:
        upload.save(os.path.join(UPLOAD_DIR, stored_name))
        if replaces:
            _remove_saved_pdf(replaces)
    except Exception:
        remove_pdf(stored_name)
        raise
    return stored_name

def remove_pdf(stored_name):
    """Remove a stored PDF and log unexpected cleanup failures."""
    if not stored_name:
        return
    try:
        _remove_saved_pdf(stored_name)
    except OSError:
        logging.getLogger(__name__).exception("Could not remove stored PDF %s", stored_name)

# Page selection, print estimates, and paper usage
def _parse_page_range(value, page_count):
    """Validate the selection and return inclusive page intervals."""
    raw = (value or "").strip()
    if not raw or raw.lower() in {"all", "all pages"}:
        return []
    if len(raw) > PAGE_RANGE_MAX_LENGTH:
        raise ValueError("Page range is too long.")
    if not PAGE_RANGE_PATTERN.fullmatch(raw):
        raise ValueError(
            "Use page numbers and ranges like 1-3, 5, 8-10. "
            "Leave blank for all pages."
        )
    if page_count is None:
        raise ValueError("Upload a readable PDF before selecting pages.")

    ranges = []
    for part in raw.split(","):
        token = part.strip()
        first, separator, last = token.partition("-")
        start = int(first)
        end = int(last) if separator else start
        if start > end:
            raise ValueError(f"Page range '{token}' is backwards.")
        if end > page_count:
            raise ValueError(f"Page {end} exceeds this PDF's {page_count} pages.")
        if any(start <= old_end and end >= old_start for old_start, old_end in ranges):
            raise ValueError("Page ranges must not repeat or overlap.")
        ranges.append((start, end))
    return ranges

def _count_selected_pages(ranges):
    """Count the pages in validated, nonoverlapping ranges."""
    return sum(end - start + 1 for start, end in ranges)

def normalize_page_range(value, page_count):
    """Return a normalized selection, or None for all pages."""
    ranges = _parse_page_range(value, page_count)
    if not ranges or _count_selected_pages(ranges) == page_count:
        return None
    normalized = ", ".join(str(start) if start == end else f"{start}-{end}" for start, end in ranges)
    if len(normalized) > PAGE_RANGE_MAX_LENGTH:
        raise ValueError("Page range is too long.")
    return normalized

@dataclass(frozen=True)
class PrintEstimate:
    pages_per_copy: int
    total_printed_pages: int
    total_sheets: int

def calculate_print_estimate(page_count, page_range, copies, side_mode):
    """Calculate printed pages and sheets from the selected pages and copies."""
    if type(page_count) is not int or not 1 <= page_count <= MAX_ID:
        raise ValueError("Upload a readable PDF to estimate printing.")
    if page_range is not None and not isinstance(page_range, str):
        raise ValueError("Enter a page range or leave it blank for all pages.")
    if type(copies) is not int or not 1 <= copies <= 100:
        raise ValueError("Enter a number of copies from 1 to 100.")
    if side_mode not in ("single", "double"):
        raise ValueError("Choose single-sided or double-sided printing.")

    ranges = _parse_page_range(page_range, page_count)
    pages = _count_selected_pages(ranges) if ranges else page_count
    # Each double-sided copy starts on a new sheet.
    sheets_per_copy = (pages + 1) // 2 if side_mode == "double" else pages
    printed_pages = pages * copies
    sheets = sheets_per_copy * copies
    return PrintEstimate(pages, printed_pages, sheets)

def estimate_ticket_printing(ticket):
    """Return no estimate when historical printing data is missing or invalid."""
    try:
        return calculate_print_estimate(
            ticket.page_count, ticket.page_range, ticket.copies, ticket.side_mode
        )
    except ValueError:
        return None

@dataclass
class PaperUsage:
    requests: int = 0
    copies: int = 0
    printed_pages: int | None = None
    sheets_used: int | None = None
    unknown_pages: int = 0

    def add(self, ticket, estimate):
        """Add a ticket to the counts, with separate tracking for missing estimates."""
        self.requests += 1
        self.copies += ticket.copies
        if estimate is None:
            self.unknown_pages += 1
            return
        self.printed_pages = (self.printed_pages or 0) + estimate.total_printed_pages
        self.sheets_used = (self.sheets_used or 0) + estimate.total_sheets

def summarize_paper_usage(tickets):
    """Aggregate paper usage overall and by paper type, size, and color."""
    groups = defaultdict(PaperUsage)
    totals = PaperUsage()
    for ticket in tickets:
        estimate = estimate_ticket_printing(ticket)
        groups[ticket.paper_type, ticket.paper_size, ticket.color_mode].add(ticket, estimate)
        totals.add(ticket, estimate)
    return dict(groups), totals

def summarize_daily_requests(days):
    """Total the displayed dates and calculate the overall completion rate."""
    joined = sum(day.joined for day in days)
    done = sum(day.done for day in days)
    return {
        "joined": joined,
        "done": done,
        "cancelled": sum(day.cancelled for day in days),
        "done_pct": 100 * done / joined if joined else None,
    }