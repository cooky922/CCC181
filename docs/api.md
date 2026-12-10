# PaprintCo API Documentation

Base URL: `http://127.0.0.1:5000/api/v1`

## Endpoints

| Method and path | Purpose | Success | Errors | Requirement |
| --- | --- | --- | --- | --- |
| `GET /api/v1/services` | List active services in name order with `id`, `name`, and `active` | 200 | | FR-01 |
| `GET /api/v1/tickets?status=waiting&service_id=1&limit=20&offset=0` | List tickets with the requester's full `name` and queue position. Defaults to `waiting`, `limit=20`, and `offset=0`. `service_id` is optional and the maximum limit is 100. | 200 | 400 | FR-06, FR-08, FR-27 |
| `POST /api/v1/tickets` | Submit the requester's full `name`, print settings, `file_name`, and a Base64 PDF as `file_base64` in JSON. The server detects page count and allows up to 16 MB decoded. Returns the waiting ticket with a `Location` header. | 201 | 400, 413, 422 | FR-01, FR-02, FR-15, FR-26, FR-27 |
| `GET /api/v1/tickets/{id}` | One ticket with the requester's full `name`, queue position when waiting, and printing estimate when available | 200 | 404 | FR-03, FR-04, FR-27 |
| `PATCH /api/v1/tickets/{id}` | Change status (start printing, ready, done, cancel). After marking a ticket done or cancelled, remove its PDF. | 200 | 404, 409, 422 | FR-05, FR-09, FR-10, FR-12 |
| `DELETE /api/v1/tickets/{id}` | Permanently remove a request and its associated PDF. | 204 | 404 | FR-13 |
| `POST /api/v1/services/{id}/print-next` | Print next starts the oldest waiting request in one transaction. Return 409 for an inactive or busy service, an empty queue, or a locked queue head. | 200 | 404, 409 | FR-07, FR-17 |
| `GET /api/v1/services/all` | List every service, including inactive ones, with a ticket count (staff view) | 200 | | FR-14 |
| `POST /api/v1/services` | Add a service by `name` with optional Boolean `active` (defaults to true). | 201 | 400, 409, 422 | FR-14 |
| `PATCH /api/v1/services/{id}` | Update `name`, `active`, or both without changing existing tickets. | 200 | 404, 409, 422 | FR-14 |
| `DELETE /api/v1/services/{id}` | Delete a service that has no tickets | 204 | 404, 409 | FR-14 |
| `GET /api/v1/reports/daily-requests` | Daily counts and numeric completion rates for up to seven dates with requests, overall totals for those dates, and today's counts and average wait in seconds by service | 200 | | FR-22 |
| `GET /api/v1/reports/paper-usage` | Totals and breakdown for ready or done requests on up to seven recent matching completion dates. Optional filters are `service_id`, `paper_type`, `paper_size` and `color_mode`. | 200 | 400 | FR-23 |
| `GET /api/v1/reports/average-times` | Average waiting and printing times in seconds across all services, overall and today | 200 | | FR-24 |

JSON requests use `Content-Type: application/json`. JSON responses, including errors, use `application/json`. Each error has `title` and `status`, with `errors` for field validation when available.

The examples come from local Postman CLI runs with synthetic data. I edited example names and dates for presentation.

---

### GET /api/v1/services

List active services by name. Each service has `id`, `name`, and `active`.

**Parameters:** none

**200 OK** (`GET /api/v1/services`)

**Response JSON**

```json
[
  {
    "active": true,
    "id": 3,
    "name": "Deferred Printing"
  },
  {
    "active": true,
    "id": 1,
    "name": "Printing"
  },
  {
    "active": true,
    "id": 2,
    "name": "Rush Printing"
  }
]
```

**405 Method Not Allowed** (`PUT /api/v1/services`)

**Response JSON**

```json
{
  "status": 405,
  "title": "Method Not Allowed"
}
```

---

### GET /api/v1/services/all

List active and inactive services. Each service also has a `ticket_count` across all ticket statuses, including zero.

**Parameters:** none

**200 OK** (`GET /api/v1/services/all`)

**Response JSON**

```json
[
  {
    "active": true,
    "id": 3,
    "name": "Deferred Printing",
    "ticket_count": 0
  },
  {
    "active": false,
    "id": 4,
    "name": "Paprintco API Test (RE)",
    "ticket_count": 3
  },
  {
    "active": true,
    "id": 1,
    "name": "Printing",
    "ticket_count": 0
  },
  {
    "active": true,
    "id": 2,
    "name": "Rush Printing",
    "ticket_count": 0
  }
]
```

**405 Method Not Allowed** (`POST /api/v1/services/all`)

**Response JSON**

```json
{
  "status": 405,
  "title": "Method Not Allowed"
}
```

---

### POST /api/v1/services

Create a service and return its `id`, `name`, and `active`.

**Body**

| Field | Rules |
| --- | --- |
| `name` | Required nonblank string, up to 100 characters after whitespace normalization. Unique with case-sensitive comparison. |
| `active` | Optional boolean. Defaults to `true`. |

A malformed or non-object body gives `400`. Invalid fields give `422`.

**201 Created** (`POST /api/v1/services`)

The request omits `active`, so it defaults to `true` in the response.

**Request JSON**

```json
{
  "name": "Paprintco API Test"
}
```

**Response JSON**

```json
{
  "active": true,
  "id": 4,
  "name": "Paprintco API Test"
}
```

**409 Conflict** (`POST /api/v1/services`)

**Request JSON**

```json
{
  "name": "Paprintco API Test"
}
```

**Response JSON**

```json
{
  "status": 409,
  "title": "A service with this name already exists."
}
```

---

### PATCH /api/v1/services/{id}

Update `name`, `active`, or both. Deactivation blocks new requests and printing starts. Existing tickets stay linked to the service, and staff can finish tickets already printing or ready.

**Path parameters:** `id` (service ID)

A duplicate name gives `409`.

**200 OK** (rename only, `PATCH /api/v1/services/4`)

**Request JSON**

```json
{
  "name": "Paprintco API Test (RE)"
}
```

**Response JSON**

```json
{
  "active": true,
  "id": 4,
  "name": "Paprintco API Test (RE)"
}
```

**200 OK** (deactivate, `PATCH /api/v1/services/4`)

**Request JSON**

```json
{
  "active": false,
  "name": "Paprintco API Test (RE)"
}
```

**Response JSON**

```json
{
  "active": false,
  "id": 4,
  "name": "Paprintco API Test (RE)"
}
```

**422 Unprocessable Entity** (`PATCH /api/v1/services/4`)

**Request JSON**

```json
{
  "active": "yes"
}
```

**Response JSON**

```json
{
  "errors": {
    "active": "Enter true or false."
  },
  "status": 422,
  "title": "Invalid change."
}
```

**404 Not Found** (`PATCH /api/v1/services/4`)

**Request JSON**

```json
{
  "active": true
}
```

**Response JSON**

```json
{
  "status": 404,
  "title": "Not Found"
}
```

---

### DELETE /api/v1/services/{id}

Delete an empty service. Tickets in any status, including Done and Cancelled, prevent deletion.

**Path parameters:** `id` (service ID)

**204 No Content** (`DELETE /api/v1/services/4`)

*Empty response body.*

**409 Conflict** (`DELETE /api/v1/services/4`)

**Response JSON**

```json
{
  "status": 409,
  "title": "This service has tickets and cannot be deleted. Deactivate it instead."
}
```

**404 Not Found** (`DELETE /api/v1/services/4`)

**Response JSON**

```json
{
  "status": 404,
  "title": "Not Found"
}
```

---

### GET /api/v1/tickets

List tickets by creation time, then ID. The response contains `items`, `limit`, `offset`, and `total`. The total counts all matches before pagination. Each waiting ticket's position covers its full service queue.

**Query parameters**

| Name | Default | Notes |
| --- | --- | --- |
| `status` | `waiting` | Also accepts `printing`, `ready`, `done`, and `cancelled`. |
| `service_id` | none | Positive integer. Omit to include all services. |
| `limit` | `20` | Integer clamped to 1–100. |
| `offset` | `0` | Integer. Negative values are clamped to 0. |

**200 OK** (`GET /api/v1/tickets?status=waiting&service_id=4&limit=1&offset=1`)

**Response JSON**

```json
{
  "items": [
    {
      "color_mode": "Grayscale",
      "copies": 1,
      "created_at": "2026-12-08T02:37:01.720184+00:00",
      "file_name": "paprintco-test.pdf",
      "finished_at": null,
      "id": 2,
      "in_line": 3,
      "name": "Jose Mari Chan",
      "notes": null,
      "page_count": 3,
      "page_range": "1, 3",
      "paper_size": "A4",
      "paper_type": "Bond Paper",
      "position": 2,
      "printing_at": null,
      "printing_estimate": {
        "pages_per_copy": 2,
        "total_printed_pages": 2,
        "total_sheets": 2
      },
      "ready_at": null,
      "service": "Paprintco API Test (RE)",
      "service_id": 4,
      "side_mode": "single",
      "status": "waiting",
      "user_id": 1
    }
  ],
  "limit": 1,
  "offset": 1,
  "total": 3
}
```

**400 Bad Request** (`GET /api/v1/tickets?status=invalid&limit=many&offset=1.5`)

**Response JSON**

```json
{
  "errors": {
    "limit": "Enter an integer.",
    "offset": "Enter an integer.",
    "status": "Unknown ticket status."
  },
  "status": 400,
  "title": "Invalid request."
}
```

---

### POST /api/v1/tickets

Submit a PDF and create a `waiting` ticket. The API trims and collapses name whitespace, then reuses a requester with the same name case-insensitively. It detects the page count from the PDF.

**Body**

| Field | Rules |
| --- | --- |
| `name` | Required nonblank string, up to 150 characters after normalization. |
| `service_id` | Required integer for an active service. |
| `file_name` | Required filename ending in `.pdf`, up to 255 characters after sanitization. |
| `file_base64` | Required Base64 of a readable PDF that opens without a password. Maximum 16 MiB decoded. |
| `color_mode` | Required. `Grayscale` or `Colored`. |
| `copies` | Required integer from 1 to 100. |
| `paper_type` | Required. `Bond Paper`, `Photo Paper`, `Sticker Paper`, `Vellum Paper`, or `Cardstock`. |
| `paper_size` | Required. `Short`, `A4`, or `Long`. |
| `side_mode` | Optional. Defaults to `single`. Use `double` for Bond Paper, Vellum Paper, or Cardstock. |
| `page_range` | Optional string such as `1-3, 5`. Defaults to all pages. Ranges must fit the PDF and cannot overlap or repeat. |
| `notes` | Optional string up to 300 characters after trimming, or `null`. |

The JSON request limit is 22,435,160 bytes. The [Postman collection](week6/Paprintco%20API.postman_collection.json) contains the complete, executable PDF payload. A malformed or non-object body gives `400`. Oversized uploads give `413`.

**201 Created** (`POST /api/v1/tickets`)

**Request JSON** (Base64 abbreviated)

```json
{
  "name": "Jose Mari Chan",
  "service_id": 4,
  "file_name": "paprintco-test.pdf",
  "file_base64": "JVBERi0xLjMKJeLjz9MKMSAw...",
  "color_mode": "Grayscale",
  "copies": 2,
  "paper_type": "Bond Paper",
  "paper_size": "A4",
  "side_mode": "double",
  "page_range": "1-3"
}
```

`Location: /api/v1/tickets/1`

The PDF has three pages. The request's `"1-3"` selection covers all pages, so the response stores `page_range` as `null`. The omitted `notes` field also comes back as `null`.

**Response JSON**

```json
{
  "color_mode": "Grayscale",
  "copies": 2,
  "created_at": "2026-12-08T02:37:01.151596+00:00",
  "file_name": "paprintco-test.pdf",
  "finished_at": null,
  "id": 1,
  "in_line": 1,
  "name": "Jose Mari Chan",
  "notes": null,
  "page_count": 3,
  "page_range": null,
  "paper_size": "A4",
  "paper_type": "Bond Paper",
  "position": 1,
  "printing_at": null,
  "printing_estimate": {
    "pages_per_copy": 3,
    "total_printed_pages": 6,
    "total_sheets": 4
  },
  "ready_at": null,
  "service": "Paprintco API Test (RE)",
  "service_id": 4,
  "side_mode": "double",
  "status": "waiting",
  "user_id": 1
}
```

**422 Unprocessable Entity** (`POST /api/v1/tickets`)

**Request JSON** (Base64 abbreviated)

```json
{
  "name": "Jose Mari Chan",
  "service_id": 0,
  "file_name": "paprintco-test.pdf",
  "file_base64": "JVBERi0xLjMKJeLjz9MKMSAw...",
  "color_mode": "Grayscale",
  "copies": 0,
  "paper_type": "Photo Paper",
  "paper_size": "A4",
  "side_mode": "double",
  "page_range": "4"
}
```

**Response JSON**

```json
{
  "errors": {
    "copies": "Enter a number of copies from 1 to 100.",
    "page_range": "Page 4 exceeds this PDF's 3 pages.",
    "service_id": "Choose an available service.",
    "side_mode": "Photo Paper does not support double-sided printing. Choose single-sided printing instead."
  },
  "status": 422,
  "title": "Invalid ticket."
}
```

---

### GET /api/v1/tickets/{id}

Return one ticket with its requester, service, print settings, and status. The PDF filename is available as `file_name`.

- `position` and `in_line` are the position and waiting count for that service. Both are `null` outside `waiting`.
- `page_range` is `null` for all pages. `page_count` may be `null` for older tickets.
- `printing_estimate` contains `pages_per_copy`, `total_printed_pages`, and `total_sheets`, or is `null` when unavailable. Duplex sheets round up per copy.
- Dates are ISO 8601 strings with an offset. `printing_at`, `ready_at`, and `finished_at` are `null` before those events.

**Path parameters:** `id` (ticket ID)

**200 OK** (`GET /api/v1/tickets/1`)

**Response JSON**

```json
{
  "color_mode": "Grayscale",
  "copies": 2,
  "created_at": "2026-12-08T02:37:01.151596+00:00",
  "file_name": "paprintco-test.pdf",
  "finished_at": null,
  "id": 1,
  "in_line": 3,
  "name": "Jose Mari Chan",
  "notes": null,
  "page_count": 3,
  "page_range": null,
  "paper_size": "A4",
  "paper_type": "Bond Paper",
  "position": 1,
  "printing_at": null,
  "printing_estimate": {
    "pages_per_copy": 3,
    "total_printed_pages": 6,
    "total_sheets": 4
  },
  "ready_at": null,
  "service": "Paprintco API Test (RE)",
  "service_id": 4,
  "side_mode": "double",
  "status": "waiting",
  "user_id": 1
}
```

**404 Not Found** (`GET /api/v1/tickets/1`)

**Response JSON**

```json
{
  "status": 404,
  "title": "Not Found"
}
```

---

### PATCH /api/v1/tickets/{id}

Change a ticket's status and set the corresponding timestamp. Done and Cancelled remove the PDF after the change commits. Starting a ticket requires an active service, a free printing slot, and the oldest waiting ticket.

| From | To |
| --- | --- |
| `waiting` | `printing`, `cancelled` |
| `printing` | `ready` |
| `ready` | `done` |
| `done`, `cancelled` | None (final) |

**Path parameters:** `id` (ticket ID)

A missing ticket gives `404`. A missing or invalid status gives `422`.

**200 OK** (ready for pickup, `PATCH /api/v1/tickets/1`)

**Request JSON**

```json
{
  "status": "ready"
}
```

**Response JSON**

```json
{
  "color_mode": "Grayscale",
  "copies": 2,
  "created_at": "2026-12-08T02:37:01.151596+00:00",
  "file_name": "paprintco-test.pdf",
  "finished_at": null,
  "id": 1,
  "in_line": null,
  "name": "Jose Mari Chan",
  "notes": null,
  "page_count": 3,
  "page_range": null,
  "paper_size": "A4",
  "paper_type": "Bond Paper",
  "position": null,
  "printing_at": "2026-12-08T02:37:02.966179+00:00",
  "printing_estimate": {
    "pages_per_copy": 3,
    "total_printed_pages": 6,
    "total_sheets": 4
  },
  "ready_at": "2026-12-08T02:37:03.257605+00:00",
  "service": "Paprintco API Test (RE)",
  "service_id": 4,
  "side_mode": "double",
  "status": "ready",
  "user_id": 1
}
```

**200 OK** (start printing the next waiting ticket, `PATCH /api/v1/tickets/2`)

**Request JSON**

```json
{
  "status": "printing"
}
```

**Response JSON**

```json
{
  "color_mode": "Grayscale",
  "copies": 1,
  "created_at": "2026-12-08T03:00:20.204927+00:00",
  "file_name": "paprintco-test.pdf",
  "finished_at": null,
  "id": 2,
  "in_line": null,
  "name": "Jose Mari Chan",
  "notes": null,
  "page_count": 3,
  "page_range": "1, 3",
  "paper_size": "A4",
  "paper_type": "Bond Paper",
  "position": null,
  "printing_at": "2026-12-08T03:00:21.868279+00:00",
  "printing_estimate": {
    "pages_per_copy": 2,
    "total_printed_pages": 2,
    "total_sheets": 2
  },
  "ready_at": null,
  "service": "Paprintco API Test (RE)",
  "service_id": 4,
  "side_mode": "single",
  "status": "printing",
  "user_id": 1
}
```

**200 OK** (mark a ready ticket done, `PATCH /api/v1/tickets/1`)

**Request JSON**

```json
{
  "status": "done"
}
```

**Response JSON**

```json
{
  "color_mode": "Grayscale",
  "copies": 2,
  "created_at": "2026-12-08T03:00:18.774535+00:00",
  "file_name": "paprintco-test.pdf",
  "finished_at": "2026-12-08T03:00:22.447740+00:00",
  "id": 1,
  "in_line": null,
  "name": "Jose Mari Chan",
  "notes": null,
  "page_count": 3,
  "page_range": null,
  "paper_size": "A4",
  "paper_type": "Bond Paper",
  "position": null,
  "printing_at": "2026-12-08T03:00:21.370468+00:00",
  "printing_estimate": {
    "pages_per_copy": 3,
    "total_printed_pages": 6,
    "total_sheets": 4
  },
  "ready_at": "2026-12-08T03:00:21.651045+00:00",
  "service": "Paprintco API Test (RE)",
  "service_id": 4,
  "side_mode": "double",
  "status": "done",
  "user_id": 1
}
```

**200 OK** (cancel a waiting ticket, `PATCH /api/v1/tickets/3`)

**Request JSON**

```json
{
  "status": "cancelled"
}
```

**Response JSON**

```json
{
  "color_mode": "Grayscale",
  "copies": 1,
  "created_at": "2026-12-08T03:00:20.511771+00:00",
  "file_name": "paprintco-test.pdf",
  "finished_at": "2026-12-08T03:00:23.401540+00:00",
  "id": 3,
  "in_line": null,
  "name": "Jose Mari Chan",
  "notes": null,
  "page_count": 3,
  "page_range": null,
  "paper_size": "A4",
  "paper_type": "Bond Paper",
  "position": null,
  "printing_at": null,
  "printing_estimate": {
    "pages_per_copy": 3,
    "total_printed_pages": 3,
    "total_sheets": 3
  },
  "ready_at": null,
  "service": "Paprintco API Test (RE)",
  "service_id": 4,
  "side_mode": "single",
  "status": "cancelled",
  "user_id": 1
}
```

**409 Conflict** (mark a waiting ticket done, `PATCH /api/v1/tickets/1`)

**Request JSON**

```json
{
  "status": "done"
}
```

**Response JSON**

```json
{
  "status": 409,
  "title": "Only a ready request can be marked done."
}
```

---

### DELETE /api/v1/tickets/{id}

Permanently delete a ticket and its PDF, when present. The requester and service records stay.

**Path parameters:** `id` (ticket ID)

**204 No Content** (`DELETE /api/v1/tickets/1`)

*Empty response body.*

**404 Not Found** (`DELETE /api/v1/tickets/1`)

**Response JSON**

```json
{
  "status": 404,
  "title": "Not Found"
}
```

---

### POST /api/v1/services/{id}/print-next

Start the oldest waiting ticket for one service and return it with status `printing`. Each service can have one printing ticket at a time. No request body.

**Path parameters:** `id` (service ID)

A locked oldest waiting ticket also gives `409`.

**200 OK** (`POST /api/v1/services/4/print-next`)

**Response JSON**

```json
{
  "color_mode": "Grayscale",
  "copies": 2,
  "created_at": "2026-12-08T02:37:01.151596+00:00",
  "file_name": "paprintco-test.pdf",
  "finished_at": null,
  "id": 1,
  "in_line": null,
  "name": "Jose Mari Chan",
  "notes": null,
  "page_count": 3,
  "page_range": null,
  "paper_size": "A4",
  "paper_type": "Bond Paper",
  "position": null,
  "printing_at": "2026-12-08T02:37:02.966179+00:00",
  "printing_estimate": {
    "pages_per_copy": 3,
    "total_printed_pages": 6,
    "total_sheets": 4
  },
  "ready_at": null,
  "service": "Paprintco API Test (RE)",
  "service_id": 4,
  "side_mode": "double",
  "status": "printing",
  "user_id": 1
}
```

**409 Conflict** (`POST /api/v1/services/4/print-next`)

**Response JSON**

```json
{
  "status": 409,
  "title": "Another request for this service is already printing."
}
```

**409 Conflict** (`POST /api/v1/services/4/print-next`)

**Response JSON**

```json
{
  "status": 409,
  "title": "No one is waiting for this service."
}
```

**409 Conflict** (`POST /api/v1/services/4/print-next`)

**Response JSON**

```json
{
  "status": 409,
  "title": "This service is inactive."
}
```

**404 Not Found** (`POST /api/v1/services/4/print-next`)

**Response JSON**

```json
{
  "status": 404,
  "title": "Not Found"
}
```

---

### GET /api/v1/reports/daily-requests

Report dates use the `Asia/Manila` time zone. `daily` returns counts for up to seven request dates with tickets, newest first. `joined` counts all tickets requested that day. `done` and `cancelled` count tickets by their current status. `done_pct` is a percentage. `overall` sums the displayed dates and recalculates the percentage, or returns `null` for the percentage when there are no tickets. `services_today` counts requests of every status and includes services with zero requests. Its `avg_wait_seconds` measures the average from request time to ready time for today's tickets with a recorded ready time, or is `null`.

**Parameters:** none

**200 OK** (`GET /api/v1/reports/daily-requests`)

**Response JSON**

```json
{
  "daily": [
    {
      "cancelled": 1,
      "day": "2026-12-08",
      "done": 2,
      "done_pct": 66.7,
      "joined": 3
    }
  ],
  "overall": {
    "cancelled": 1,
    "done": 2,
    "done_pct": 66.66666666666667,
    "joined": 3
  },
  "services_today": [
    {
      "avg_wait_seconds": 1.970769,
      "name": "Paprintco API Test (RE)",
      "requests": 3
    },
    {
      "avg_wait_seconds": null,
      "name": "Deferred Printing",
      "requests": 0
    },
    {
      "avg_wait_seconds": null,
      "name": "Printing",
      "requests": 0
    },
    {
      "avg_wait_seconds": null,
      "name": "Rush Printing",
      "requests": 0
    }
  ]
}
```

**405 Method Not Allowed** (`POST /api/v1/reports/daily-requests`)

**Response JSON**

```json
{
  "status": 405,
  "title": "Method Not Allowed"
}
```

---

### GET /api/v1/reports/paper-usage

Return `filters`, `totals`, and a `breakdown` by paper type, size, and color. Counts cover ready and done tickets across up to seven recent ready dates matching the filters. Totals include requests, copies, estimated printed pages and sheets, and `unknown_pages` for tickets without estimates. Page and sheet totals are `null` when no estimates are available.

**Query parameters:** optional `service_id`, `paper_type`, `paper_size`, and `color_mode`. Use the same values as ticket creation. Omitted filters use all values.

**200 OK** (`GET /api/v1/reports/paper-usage?service_id=4&paper_type=Bond%20Paper&paper_size=A4&color_mode=Grayscale`)

**Response JSON**

```json
{
  "breakdown": [
    {
      "color_mode": "Grayscale",
      "copies": 3,
      "paper_size": "A4",
      "paper_type": "Bond Paper",
      "printed_pages": 8,
      "requests": 2,
      "sheets_used": 6,
      "unknown_pages": 0
    }
  ],
  "filters": {
    "color_mode": "Grayscale",
    "paper_size": "A4",
    "paper_type": "Bond Paper",
    "service_id": 4
  },
  "totals": {
    "copies": 3,
    "printed_pages": 8,
    "requests": 2,
    "sheets_used": 6,
    "unknown_pages": 0
  }
}
```

**200 OK** (`GET /api/v1/reports/paper-usage?service_id=4&paper_type=Bond%20Paper&paper_size=A4&color_mode=Colored`)

**Response JSON**

```json
{
  "breakdown": [],
  "filters": {
    "color_mode": "Colored",
    "paper_size": "A4",
    "paper_type": "Bond Paper",
    "service_id": 4
  },
  "totals": {
    "copies": 0,
    "printed_pages": null,
    "requests": 0,
    "sheets_used": null,
    "unknown_pages": 0
  }
}
```

**400 Bad Request** (`GET /api/v1/reports/paper-usage?paper_size=Legal`)

**Response JSON**

```json
{
  "errors": {
    "paper_size": "Unknown filter value."
  },
  "status": 400,
  "title": "Invalid request."
}
```

---

### GET /api/v1/reports/average-times

Return the date `today` and overall and daily waiting and printing averages in seconds. Waiting time runs from request to ready. Printing time runs from print start to ready. Today's waiting average uses the request date, and today's printing average uses the ready date. A missing average is `null`.

**Parameters:** none

**200 OK** (`GET /api/v1/reports/average-times`)

**Response JSON**

```json
{
  "printing_overall_seconds": 0.204672,
  "printing_today_seconds": 0.204672,
  "today": "2026-12-08",
  "waiting_overall_seconds": 1.970769,
  "waiting_today_seconds": 1.970769
}
```

**405 Method Not Allowed** (`POST /api/v1/reports/average-times`)

**Response JSON**

```json
{
  "status": 405,
  "title": "Method Not Allowed"
}
```
