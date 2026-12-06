# Week 6 Plan: Queries and API

*NOTE:* Statuses used below: `waiting`, `printing`, `ready`, `done`, `cancelled`. Times are stored in UTC and grouped by Philippine date (`Asia/Manila`). The reports count **requests**, **copies**, **pages**, and **sheets**.

## 1a. The questions my app asks

| # | Question | Who asks | Requirement | Kind of query |
| --- | --- | --- | --- | --- |
| Q1 | Who is waiting, with their full name, service and print settings, in the order they arrived? | Staff (Renebel) | FR-06 | JOIN of three tables (`tickets`, `users`, `services`) using `users.name` |
| Q2 | What number am I, out of how many waiting? | Requester (Pia) | FR-03, FR-04 | Window function (`ROW_NUMBER` / `COUNT OVER`) |
| Q3 | How many requests joined, were picked up, or were cancelled on up to seven recent dates with requests? What share was picked up? | Staff (Renebel) | FR-22 | Group by local request date, count current statuses with `FILTER`, and apply `LIMIT 7`. The Overall row sums those counts and divides total done by total joined. |
| Q4 | How many requests did each service receive today, and how long did customers wait? | Staff (Renebel) | FR-22 | `LEFT JOIN` keeps services with zero requests. The interval average uses ready and done requests. |
| Q5 | Which waiting requests exceed the overall average waiting time? | Staff (Renebel) | FR-25 | A scalar subquery averages waiting time for ready and done requests. |
| Q6 | What is the average waiting time across all services, overall and today? | Staff (Renebel) | FR-24 | `waiting time = ready_at - created_at`. Today's average uses the local request date. |
| Q7 | What is the average printing time across all services, overall and today? | Staff (Renebel) | FR-24 | `printing time = ready_at - printing_at`. Today's average uses the local ready date. |
| Q8 | **Staff report:** how many requests, copies, pages and sheets are in the selected Paper Usage totals? | Staff (Renebel) | FR-23 | SQL selects up to seven completion dates after applying the service, paper type, paper size and color mode filters. Python calculates the Totals tab. |
| Q9 | **Staff report:** how do the filtered totals break down by paper type, size and color? | Staff (Renebel) | FR-23 | The Breakdown tab groups the same records in Python. Each tab displays one table. |
| Q10 | Who is next to print for a service, and how do we keep one request printing at a time? | Staff (Renebel) | FR-07, FR-17 | Lock the service, check for a printing request, then lock its oldest waiting ticket with `FOR UPDATE SKIP LOCKED` and start it in the same transaction. The partial unique index limits printing to one request per service. |
| Q11 | Which requests have a given status (waiting, printing, ready, done, cancelled)? | Staff (Renebel) | FR-08 | Filtered query with an index |
| Q12 | How many selected pages are in each copy, and how many sheets will all copies use, before or after joining? | Requester (Pia), staff (Renebel) | FR-27 | Shared Python estimate from the saved or preview settings, with duplex rounding per copy. The Join form requests a preview through `POST /join/printing-estimate`. |

## 1b. My API endpoints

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

Rules for the status changes (`PATCH /tickets/{id}`):

| From | Allowed to |
| --- | --- |
| `waiting` | `printing`, `cancelled` |
| `printing` | `ready` |
| `ready` | `done` |
| `done`, `cancelled` | nothing (409) |