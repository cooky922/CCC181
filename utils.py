from collections import defaultdict
from dataclasses import dataclass
import re

PAGE_RANGE_MAX_LENGTH = 150
PAGE_RANGE_PATTERN = re.compile(
    r"^[1-9][0-9]*(?:\s*-\s*[1-9][0-9]*)?(?:\s*,\s*[1-9][0-9]*(?:\s*-\s*[1-9][0-9]*)?)*$"
)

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