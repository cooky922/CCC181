from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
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
PAGE_RANGE_MAX_LENGTH = 150
PAGE_RANGE_PATTERN = re.compile(
    r"^[1-9][0-9]*(?:\s*-\s*[1-9][0-9]*)?(?:\s*,\s*[1-9][0-9]*(?:\s*-\s*[1-9][0-9]*)?)*$"
)


# Print settings
COLOR_MODES = ["Grayscale", "Colored"]
PAPER_TYPES = ["Bond Paper", "Photo Paper", "Sticker Paper", "Vellum Paper", "Cardstock"]
PAPER_SIZES = ["Short", "A4", "Long"]
DOUBLE_SIDED_PAPER_TYPES = {"Bond Paper", "Cardstock", "Vellum Paper"}
SIDE_MODES = [
    ("single", "Single-sided"),
    ("double", "Double-sided (back-to-back)"),
]


# Ticket display and staff filters
STATUS_DISPLAY = {
    "waiting": {
        "label": "Waiting",
        "badge": "text-bg-warning",
        "color": "text-warning-emphasis",
    },
    "printing": {
        "label": "Printing",
        "badge": "text-bg-primary",
        "color": "text-primary-emphasis",
    },
    "ready": {
        "label": "Ready for pickup",
        "badge": "text-bg-success",
        "color": "text-success-emphasis",
    },
    "done": {
        "label": "Done",
        "badge": "text-bg-dark",
        "color": "text-dark-emphasis",
    },
    "cancelled": {
        "label": "Cancelled",
        "badge": "text-bg-danger",
        "color": "text-danger-emphasis",
    },
}

STATUS_TEMPLATE_CONTEXT = {
    "STATUS_LABELS": {status: display["label"] for status, display in STATUS_DISPLAY.items()},
    "STATUS_BADGE": {status: display["badge"] for status, display in STATUS_DISPLAY.items()},
    "STATUS_COLOR": {status: display["color"] for status, display in STATUS_DISPLAY.items()},
}

STAFF_FILTERS = {
    "waiting": "Waiting",
    "ready": "Ready",
    "done": "Done",
    "cancelled": "Cancelled",
    "all": "All requests",
}
CHIP_STYLE = {status: f"chip-{status}" for status in STAFF_FILTERS}


def chosen_filter(value):
    return value if value in STAFF_FILTERS else "waiting"


def describe_ticket(ticket, position=None, in_line=None):
    """Build the status information shown on the requester's My Place page."""
    status = ticket.status
    match status:
        case "waiting":
            if position == 1:
                message = "You're next!"
            elif position is not None and in_line is not None:
                message = f"You are number {position} of {in_line} in line"
            else:
                message = "Your place in the queue is being updated."
        case "printing":
            message = "Your request is being printed."
        case "ready":
            message = "Ready! Please pick it up at the printing station."
        case "done":
            message = "Completed. Thank you!"
        case _:
            message = "This request was cancelled."

    return {
        "status": status,
        **STATUS_DISPLAY[status],
        "position": position,
        "in_line": in_line,
        "message": message,
    }


# Text and time formatting
PH_TIME = timezone(timedelta(hours=8))  # Philippine time has no daylight saving


def clean_name(text):
    """Collapse whitespace while preserving capitalization."""
    return " ".join(text.split())


def clock():
    return datetime.now().strftime("%I:%M %p").lstrip("0")


def local_time(value):
    """Show a database time in Philippine time, e.g. Nov 16, 08:01 AM."""
    return value.astimezone(PH_TIME).strftime("%b %d, %I:%M %p") if value else ""


def report_duration(value):
    if value is None:
        return "—"
    minutes, seconds = divmod(round(value.total_seconds()), 60)
    return f"{minutes} min {seconds:02d} sec" if minutes else f"{seconds} sec"


# PDF validation and storage
def validate_pdf_upload(upload, *, joining=False):
    if not upload.filename.lower().endswith(".pdf"):
        message = "Only PDF files are accepted."
        if joining:
            message += " Save or export your file as a PDF first."
        raise ValueError(message)
    if joining and len(secure_filename(upload.filename)) > 255:
        raise ValueError("That file name is too long. Rename it to under 255 characters.")
    if upload.stream.read(5) != b"%PDF-":
        raise ValueError("That file does not look like a valid PDF.")


def read_pdf_page_count(stream):
    stream.seek(0)
    try:
        reader = PdfReader(stream, strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError(
                "Password-protected PDFs are not supported. Upload an unlocked PDF."
            )
        count = len(reader.pages)
    except Exception as exc:
        if isinstance(exc, ValueError) and str(exc).startswith("Password-protected"):
            raise
        raise ValueError(
            "We could not read this PDF. Please export it again as a valid, unlocked PDF."
        ) from exc
    finally:
        stream.seek(0)

    if count < 1:
        raise ValueError("The uploaded PDF must contain at least one page.")
    return count


def saved_pdf(name):
    """Return the name of a safe, previously saved PDF still on disk."""
    if SAVED_PDF.match(name or "") and os.path.exists(os.path.join(UPLOAD_DIR, name)):
        return name
    return None


def count_saved_pdf_pages(stored_name):
    with open(os.path.join(UPLOAD_DIR, stored_name), "rb") as pdf_file:
        return read_pdf_page_count(pdf_file)


def _remove_saved_pdf(stored_name):
    path = os.path.join(UPLOAD_DIR, stored_name)
    if os.path.exists(path):
        os.remove(path)


def save_pdf(upload, *, replaces=None):
    """Save a validated upload and replace its previous pending PDF, if any."""
    upload.stream.seek(0)
    stored_name = f"{uuid.uuid4().hex}.pdf"
    upload.save(os.path.join(UPLOAD_DIR, stored_name))
    if replaces:
        _remove_saved_pdf(replaces)
    return stored_name, secure_filename(upload.filename) or "document.pdf"


def delete_pdf(ticket):
    """Delete the ticket's PDF from the server and forget its name (FR-12)."""
    if ticket.stored_name:
        _remove_saved_pdf(ticket.stored_name)
        ticket.stored_name = None


# Page selection, print estimates, and paper usage
def _parse_page_range(value, page_count):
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
    return sum(end - start + 1 for start, end in ranges)


def normalize_page_range(value, page_count):
    """Return a normalized selection, or None for all pages."""
    ranges = _parse_page_range(value, page_count)
    if not ranges or _count_selected_pages(ranges) == page_count:
        return None
    return ", ".join(str(start) if start == end else f"{start}-{end}" for start, end in ranges)


@dataclass(frozen=True)
class PrintEstimate:
    pages_per_copy: int
    total_printed_pages: int
    total_sheets: int
    paper_savings: int


def calculate_print_estimate(page_count, page_range, copies, side_mode):
    if page_count is None or page_count < 1:
        raise ValueError("Upload a readable PDF to estimate printing.")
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
    return PrintEstimate(pages, printed_pages, sheets, printed_pages - sheets)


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
        self.requests += 1
        self.copies += ticket.copies
        if estimate is None:
            self.unknown_pages += 1
            return
        self.printed_pages = (self.printed_pages or 0) + estimate.total_printed_pages
        self.sheets_used = (self.sheets_used or 0) + estimate.total_sheets


def summarize_paper_usage(tickets):
    groups = defaultdict(PaperUsage)
    totals = PaperUsage()
    for ticket in tickets:
        estimate = estimate_ticket_printing(ticket)
        groups[ticket.paper_type, ticket.paper_size, ticket.color_mode].add(ticket, estimate)
        totals.add(ticket, estimate)
    return dict(groups), totals